"""Filesystem service (§5: services/files.py).

stdlib `os.scandir`/`os.stat` and `pathlib` only — plus Textual's own polling `FileMonitor`, which is a
service dependency, not a widget one (§2: services may use `textual.signal`/`timer`/`file_monitor`).

Three jobs, all answering rather than raising:

* **enumeration** — `list_directory` for one bounded pass, `DirectoryScan` for the resumable, batched
  form the UI drives from a worker (§8: a 100k-entry directory is never one blocking call and never a
  widget list);
* **confinement** — §9's rule that nothing may be changed outside the boundary, that a symlink pointing
  out of it does not count as being inside it, and that `/`, `$HOME` and the boundary itself are never
  deletion targets;
* **the trash** — deletion means `os.rename` into `~/.local/share/nhsd/trash`, which cannot recurse by
  construction. There is no `shutil.rmtree` in this codebase, and a directory that is not empty is
  refused rather than quietly walked over.

A directory that vanished mid-scan, a symlink pointing at nothing, a name that is not valid UTF-8 and a
mount we may not read are all ordinary facts about a real Linux box, so each one comes back as data the
UI can render (§9: filenames are untrusted input).
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import os
import stat as stat_module
import tempfile
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional, Sequence, Union

from textual.file_monitor import FileMonitor

from nhsd.settings import FilesSettings
from nhsd.util import paths
from nhsd.util.text import safe_name

if TYPE_CHECKING:  # pragma: no cover - typing only: services stay UI-free at runtime (§2)
    from textual.dom import DOMNode

LOG = logging.getLogger("nhsd.files")

PathLike = Union[str, "os.PathLike[str]", Path]

#: The name of the manifest written next to each trashed item (§9: a trash you cannot restore from is
#: just a second place to lose a file).
TRASH_MANIFEST = "info.json"

#: The editor's hard read ceiling (§9: every `open()` on a user path is bounded). 32 MB is far above
#: anything a terminal editor should hold in a document model, and above the §11 P6 gate's 5 MB file;
#: past it `read_document` answers with an error rather than a half-loaded buffer.
MAX_DOCUMENT_BYTES = 32 * 1024 * 1024


class EntryKind(str, Enum):
    DIRECTORY = "dir"
    FILE = "file"
    LINK = "link"
    OTHER = "other"

    @property
    def marker(self) -> str:
        """Single-character type marker: colour-free and 8-colour safe (§14)."""
        return {
            EntryKind.DIRECTORY: "/",
            EntryKind.LINK: "@",
            EntryKind.OTHER: "|",
            EntryKind.FILE: "",
        }[self]


@dataclass(frozen=True)
class FileEntry:
    """One directory entry as observed. `name` is the truth; `display` is safe to render."""

    name: str
    display: str
    kind: EntryKind
    size: Optional[int] = None
    modified: Optional[float] = None
    mode: Optional[int] = None
    is_hidden: bool = False
    error: Optional[str] = None
    # A symlink whose target does not resolve. Listed anyway: hiding it would hide the problem.
    link_broken: bool = False

    @property
    def readable_size(self) -> str:
        return "?" if self.size is None else str(self.size)


@dataclass(frozen=True)
class DirectoryListing:
    path: str
    entries: tuple[FileEntry, ...] = ()
    # Entries seen before the cap stopped the scan, so the UI can say "showing 2000 of 31547".
    seen: int = 0
    truncated: bool = False
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def counts(self) -> tuple[int, int]:
        """(directories, non-directories) among the entries actually returned."""
        dirs = sum(1 for entry in self.entries if entry.kind is EntryKind.DIRECTORY)
        return dirs, len(self.entries) - dirs


@dataclass(frozen=True)
class TextPeek:
    """Bounded read of a text file: never an unbounded `open().read()` (§8, §9)."""

    path: str
    text: str = ""
    size: Optional[int] = None
    truncated: bool = False
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None


@dataclass(frozen=True)
class DocumentRead:
    """The editor's whole-file read (§11 P6). Data, never an exception; `exists=False` is a fact.

    A file that is not there yet is **not** an error: opening a name explicitly for creation is a
    supported flow (§11 P6), and the view decides whether "missing" means "new buffer" or "typo".
    """

    path: str
    text: str = ""
    size: Optional[int] = None
    exists: bool = True
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def new_file(self) -> bool:
        return self.error is None and not self.exists


def describe_error(error: OSError) -> str:
    """The kernel's own words, with the path that caused them (§9: report, do not crash)."""
    message = error.strerror or str(error)
    if error.filename:
        return f"{error.filename}: {message}"
    return message


def _sort_key(entry: FileEntry) -> tuple[int, str]:
    """Directories first, then everything else, each alphabetically and case-insensitively."""
    return (0 if entry.kind is EntryKind.DIRECTORY else 1, entry.display.casefold())


#: The fields the file manager cycles through with `s` (§11 P4: sorting by keyboard).
SORT_KEYS: tuple[str, ...] = ("name", "size", "modified", "type")


def _order_key(entry: FileEntry, key: str) -> object:
    if key == "size":
        # An unknown size sorts first rather than exploding the comparison: directories, fifos and
        # unreadable entries legitimately have none (§9).
        return entry.size if entry.size is not None else -1
    if key == "modified":
        return entry.modified if entry.modified is not None else 0.0
    if key == "type":
        return (entry.kind.value, entry.display.casefold())
    return entry.display.casefold()


def sort_entries(entries: Sequence[FileEntry], *, key: str = "name", reverse: bool = False) -> list[FileEntry]:
    """Sort a listing by one of `SORT_KEYS`, directories always ahead of files (§11 P4).

    The two groups are sorted separately so `reverse` flips the chosen field without turning the
    directory list upside down inside the file list — the one sorting rule a user notices when it is wrong.
    """
    chosen = key if key in SORT_KEYS else "name"
    directories = [entry for entry in entries if entry.kind is EntryKind.DIRECTORY]
    others = [entry for entry in entries if entry.kind is not EntryKind.DIRECTORY]
    return sorted(directories, key=lambda e: _order_key(e, chosen), reverse=reverse) + sorted(
        others, key=lambda e: _order_key(e, chosen), reverse=reverse
    )


def is_directory(path: Path) -> bool:
    """`Path.is_dir()` re-raises EACCES on 3.13 (measured), and a service must not.

    Swallowing the error answers "not a directory", which is what every caller here can live with: the
    operation that actually needs to know will ask the kernel and report the errno it gets back (§9).
    """
    try:
        return path.is_dir()
    except OSError:
        return False


def exists(path: Path) -> bool:
    """The same guard for `Path.exists()`, which raises for an unreadable parent in the same way."""
    try:
        return path.exists()
    except OSError:
        return False


def is_file(path: Path) -> bool:
    """And for `Path.is_file()`: same rule — an unreadable parent is an answer, not a crash."""
    try:
        return path.is_file()
    except OSError:
        return False


def classify_entry(raw: "os.DirEntry[str]") -> Optional[FileEntry]:
    """Classify one entry without ever following a symlink into a crash.

    Shared by the one-pass listing and the batched scan so the two can never disagree about what a
    broken link or an unreadable entry looks like.
    """
    try:
        name = raw.name
    except OSError as error:  # pragma: no cover - the entry vanished while listing
        LOG.debug("entry name unavailable: %s", error)
        return None
    hidden = name.startswith(".")
    kind = EntryKind.FILE
    link_broken = False
    size: Optional[int] = None
    modified: Optional[float] = None
    mode: Optional[int] = None
    error_text: Optional[str] = None

    try:
        is_link = raw.is_symlink()
        if is_link:
            kind = EntryKind.LINK
        elif raw.is_dir(follow_symlinks=False):
            kind = EntryKind.DIRECTORY
        elif raw.is_file(follow_symlinks=False):
            kind = EntryKind.FILE
        else:
            kind = EntryKind.OTHER
        info = raw.stat(follow_symlinks=False)
        mode = info.st_mode
        modified = info.st_mtime
        # Only regular files get a size: a directory's size is its inode record, not its content,
        # and a fifo or socket has no size at all.
        if stat_module.S_ISREG(mode) and not is_link:
            size = info.st_size
        if is_link:
            try:
                raw.stat(follow_symlinks=True)
            except OSError:
                link_broken = True
    except OSError as error:
        # Racing delete, or a permission wall on the entry itself.
        error_text = describe_error(error)
        if error.errno == errno.ENOENT:
            link_broken = True

    return FileEntry(
        name=name,
        display=safe_name(name),
        kind=kind,
        size=size,
        modified=modified,
        mode=mode,
        is_hidden=hidden,
        error=error_text,
        link_broken=link_broken,
    )


class FileService:
    def __init__(self, settings: Optional[FilesSettings] = None) -> None:
        self._settings = settings or FilesSettings()

    @property
    def settings(self) -> FilesSettings:
        return self._settings

    # -- paths ---------------------------------------------------------------------

    def expand(self, target: PathLike) -> Path:
        """`~` and relative paths become absolute, using the resolver's `$HOME` rules (§6)."""
        return paths.absolute(target)

    def display_path(self, target: PathLike) -> str:
        """Shorten the home prefix for display; never trust the text (§9: sanitize)."""
        return safe_name(paths.shorten(self.expand(target)))

    # -- the §9 boundary -------------------------------------------------------------

    @property
    def boundary(self) -> Path:
        """The directory mutations are confined to (§9): `files.root`, else `$HOME`.

        Deliberately *not* resolved. `paths.confine` compares the written form of a path against the
        written form of the boundary and the real form against the real form, and handing it an already
        resolved boundary would break the first of those two — a directory reached through a symlinked
        alias would then look like it was outside its own boundary.
        """
        configured = self._settings.root
        return paths.absolute(Path(configured) if configured else paths.home_dir())

    @property
    def boundary_real(self) -> Path:
        """The same boundary as the filesystem says it is. Used for display, never for checking."""
        return paths.resolve(self.boundary) or self.boundary

    @property
    def protected(self) -> tuple[Path, ...]:
        """Never a deletion target, however it is spelled (§9)."""
        return (Path("/"), paths.resolve(paths.home_dir()) or paths.home_dir())

    def guard(self, target: PathLike) -> paths.Confine:
        """Ask §9 whether `target` may be changed. Answers with a verdict, never an exception."""
        return paths.confine(target, self.boundary, protected=self.protected)

    # -- enumeration ---------------------------------------------------------------

    def list_directory(
        self, target: PathLike, *, include_hidden: bool = False, limit: Optional[int] = None
    ) -> DirectoryListing:
        """Read one directory, bounded by `files.max_entries`.

        Synchronous by design: callers that must not block the event loop use `scan()` (§8: any
        filesystem walk goes to a thread worker). It stops at the cap rather than counting the rest,
        because the one-pass form is for small directories; the file manager uses `open_scan()`.
        """
        scan = self.open_scan(
            target, include_hidden=include_hidden, limit=limit, count_rest=False
        )
        try:
            while not scan.exhausted:
                scan.next_batch(max(1, self._settings.scan_batch))
            return scan.listing()
        finally:
            scan.close()

    async def scan(
        self, target: PathLike, *, include_hidden: bool = False, limit: Optional[int] = None
    ) -> DirectoryListing:
        """`list_directory` off the event loop — the form the UI must call (§8)."""
        return await asyncio.to_thread(
            self.list_directory, target, include_hidden=include_hidden, limit=limit
        )

    def open_scan(
        self,
        target: PathLike,
        *,
        include_hidden: bool = False,
        limit: Optional[int] = None,
        count_rest: bool = True,
    ) -> "DirectoryScan":
        """A resumable enumeration of one directory, for a worker to drain in batches (§8)."""
        return DirectoryScan(
            self,
            target,
            include_hidden=include_hidden,
            limit=limit,
            count_rest=count_rest,
        )

    def _entry(self, raw: "os.DirEntry[str]") -> Optional[FileEntry]:
        """Classify one entry — kept as a method so the service's own surface is stable (§5)."""
        return classify_entry(raw)

    # -- reading -------------------------------------------------------------------

    def read_text(
        self, target: PathLike, *, max_bytes: Optional[int] = None, final_size: Optional[int] = None
    ) -> TextPeek:
        """Read at most `files.max_read_bytes` from the start of a file.

        The limit is enforced by the read, not by a size check first, because pseudo-files (`/proc/*`,
        `/sys/*`) report size 0 while producing unbounded data — the instant-OOM case §9 names. When the
        caller supplies `final_size` (from an earlier `stat`) the peek also reports whether the rest of
        the file was skipped.
        """
        path = self.expand(target)
        budget = max(0, max_bytes if max_bytes is not None else self._settings.max_read_bytes)
        try:
            with open(path, "rb") as handle:
                chunk = handle.read(budget + 1)
        except IsADirectoryError:
            return TextPeek(path=str(path), error=f"{path.name}: is a directory")
        except PermissionError:
            return TextPeek(path=str(path), error=f"{path.name}: permission denied")
        except FileNotFoundError:
            return TextPeek(path=str(path), error=f"{path.name}: no such file")
        except OSError as error:
            return TextPeek(path=str(path), error=describe_error(error))

        body = chunk[:budget]
        # Either the read overran the budget, or a caller-supplied size says there is more in the file
        # than we took (the pseudo-file case: it claims 0 bytes while producing endless output).
        truncated = len(chunk) > budget or (final_size is not None and len(body) < final_size)
        known_size = final_size if final_size is not None else (None if truncated else len(body))
        decoded = body.decode("utf-8", "replace")
        if truncated:
            decoded += "\n…"
        return TextPeek(path=str(path), text=decoded, size=known_size, truncated=truncated)

    def read_document(self, target: PathLike) -> "DocumentRead":
        """Read a whole text file for the editor (§11 P6), bounded by `MAX_DOCUMENT_BYTES`.

        The one read that is deliberately *not* capped by `files.max_read_bytes`: that budget belongs
        to the file manager's peek, and an editor that silently truncated a file on open would corrupt
        it on the first save. The hard cap stays (§9: unbounded reads are the instant-OOM case), and
        past it the answer is an error, never a partial buffer. UTF-8 is decoded strictly: a file that
        is not valid UTF-8 is refused here rather than mangled into the editor and written back broken.
        """
        path = self.expand(target)
        try:
            info = path.stat()
        except FileNotFoundError:
            # Not an error the view must fear: opening a name for *creation* is a supported flow.
            return DocumentRead(path=str(path), exists=False)
        except OSError as error:
            return DocumentRead(path=str(path), error=describe_error(error))
        if stat_module.S_ISDIR(info.st_mode):
            return DocumentRead(path=str(path), error=f"{path.name}: is a directory", size=info.st_size)
        if info.st_size > MAX_DOCUMENT_BYTES:
            return DocumentRead(
                path=str(path),
                size=info.st_size,
                error=(
                    f"{path.name}: {info.st_size:,} bytes exceeds the {MAX_DOCUMENT_BYTES:,} byte "
                    "editing limit"
                ),
            )
        try:
            data = path.read_bytes()
        except OSError as error:
            return DocumentRead(path=str(path), error=describe_error(error))
        if b"\x00" in data[:8192]:
            return DocumentRead(
                path=str(path), size=len(data), error=f"{path.name}: looks like a binary file, not text"
            )
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as error:
            return DocumentRead(
                path=str(path),
                size=len(data),
                error=f"{path.name}: not valid UTF-8 at byte {error.start} — refusing to edit",
            )
        return DocumentRead(path=str(path), text=text, size=len(data), exists=True)

    # -- changing the filesystem (§9) ------------------------------------------------

    @property
    def trash_dir(self) -> Path:
        """Where deletions put things (§6: the data dir, which is *not* the disposable cache dir)."""
        configured = self._settings.trash_dir
        return Path(configured) if configured else paths.trash_dir()

    def create_directory(self, parent: PathLike, name: str) -> OpResult:
        """Make a new folder inside the boundary (§11 P4 contextual action)."""
        if not valid_name(name):
            return OpResult(False, reason=BAD_NAME, error=f"{name!r} is not a usable directory name")
        target = self.expand(parent) / name
        verdict = self.guard(target)
        if not verdict:
            return OpResult(False, reason=verdict.reason, error=verdict.detail)
        if exists(target):
            return OpResult(False, reason=EXISTS, error=f"{name} already exists here")
        try:
            os.mkdir(target)
        except OSError as error:
            return OpResult(False, reason=OS_ERROR, error=describe_error(error))
        return OpResult(True, path=target)

    def rename_entry(self, target: PathLike, new_name: str) -> OpResult:
        """Rename in place. Both ends are checked, because a rename is a write to a *destination* (§9).

        An existing destination is still a refusal here — this method has no confirmation to
        act on. The confirmed overwrite is `rename_over` below; keeping the two apart is what
        lets the *unconfirmed* path (every other caller) stay exactly as P4 shipped it.
        """
        if not valid_name(new_name):
            return OpResult(False, reason=BAD_NAME, error=f"{new_name!r} is not a usable name")
        source = self.expand(target)
        verdict = self.guard(source)
        if not verdict:
            return OpResult(False, reason=verdict.reason, error=verdict.detail)
        destination = source.parent / new_name
        landing = self.guard(destination)
        if not landing:
            return OpResult(False, reason=landing.reason, error=landing.detail)
        if exists(destination):
            return OpResult(False, reason=EXISTS, error=f"{new_name} already exists here")
        try:
            os.rename(source, destination)
        except OSError as error:
            return OpResult(False, reason=OS_ERROR, error=describe_error(error))
        return OpResult(True, path=destination)











    def copy(self, source: PathLike, directory: PathLike) -> CopyResult:
        """Synchronous, bounded copy one entry into `directory` — `copy_into` by another door.

        Kept for service-level callers and tests; the file manager drives `open_job` in hops
        instead, so the UI never waits on a walk (§8)."""
        src = self.expand(source)
        parent = self.expand(directory)
        if os.path.lexists(parent / src.name):
            return self.copy_into(src, parent)
        return self._copy_to(src, parent / src.name)

    def _copy_to(self, source: PathLike, destination: PathLike) -> CopyResult:
        """Drive one copy job to exhaustion in a single thread (synchronous doors only)."""
        job = self.open_job("copy", source, destination, unique=False)
        if not job.ok:
            return job.result()
        while not job.exhausted:
            job.next_batch()
        return job.close()




    def copy_file(self, source: PathLike, destination: PathLike) -> CopyResult:
        """Synchronous one-entry copy to an exact landing path (tests, scripted callers).

        The UI drives `open_job` in hops instead. This door never overwrites: a taken
        destination is an `EXISTS` refusal carrying the collision facts, and the copy that
        does run publishes atomically via temp + `os.replace`. Replacing an existing name is
        `rename_over`'s confirmed act, and copying *into a folder* is `copy_into`.
        """
        src = self.expand(source)
        dst = self.expand(destination)
        job = self._open_copy_job(src, dst, merge=False, confirmed_to=None)
        if not job.ok:
            return job.result()
        while not job.exhausted:
            job.next_batch()
        return job.close()

    def copy_into(self, source: PathLike, directory: PathLike) -> CopyResult:
        """Copy one entry (file, or tree recursively) into `directory`.

        The naming rule lives in `open_job`: a directory argument means "land `<name>` here";
        a taken name gets the free ` (copy)` slot. A copy never overwrites and therefore never
        needs a confirmation — renaming onto a thing stays a *confirmed* act (`rename_over`).
        """
        job = self.open_job("copy", self.expand(source), self.expand(directory))
        if not job.ok:
            return job.result()
        while not job.exhausted:
            job.next_batch()
        return job.close()

    def open_job(
        self,
        mode: str,
        source: PathLike,
        destination: PathLike,
        *,
        merge: bool = False,
        confirmed_to: Optional[tuple] = None,
        batch_files: Optional[int] = None,
        batch_bytes: Optional[int] = None,
    ):
        """Build the resumable job for a copy or a move — every refusal decided in one place.

        The view's worker hops this until `exhausted`; each hop is one bounded `to_thread`
        call (§8). A refusal comes back as `_RefusedJob` — the same shape, `ok=False` — so the
        worker has one protocol and one error channel. Confinement: the *destination* is a
        change and is guarded (§9); the source of a copy is a read and is not, but a move's
        source end is (it disappears — the same treatment trash and rename give theirs).
        """
        src = self.expand(source)
        dst = self.expand(destination)
        if mode == "move":
            # "Move *into* a folder" means land under the source's own name, but only when the
            # folder is *named differently* from the entry. `mv a b` (b a different-named dir)
            # lands at `b/a`; `mv a b/a` (b/a the exact collision the user named) is a landing
            # path, so appending again would create `b/a/a` — the double-append this door must
            # never do. The confirmed replace in the view relies on the exact path surviving.
            if dst.is_dir() and dst.name != src.name:
                dst = dst / src.name
            return self._open_move_job(src, dst, confirmed_to=confirmed_to)
        # copy: a directory argument is the folder to land in (every file manager's copy
        # semantics); a taken landing name becomes the free ` (copy)` slot instead of asking.
        if dst.is_dir():
            candidate = dst / src.name
            if os.path.lexists(candidate):
                candidate = self.unique_destination(dst, src.name)
            dst = candidate
        return self._open_copy_job(src, dst, merge=merge, confirmed_to=confirmed_to,
                                   batch_files=batch_files, batch_bytes=batch_bytes)

    def _open_copy_job(self, src: Path, dst: Path, *, merge: bool, confirmed_to,
                       batch_files: Optional[int] = None, batch_bytes: Optional[int] = None):
        if not exists(src):
            return _RefusedJob(MISSING, f"{paths.shorten(src)}: no such file or directory",
                               source=src, destination=dst)
        source_is_dir = is_directory(src)
        if os.path.lexists(dst):
            landing = self.guard(dst)
            if not landing:
                return _RefusedJob(landing.reason, landing.detail, source=src, destination=dst)
            dest_is_dir = is_directory(dst)
            if source_is_dir != dest_is_dir:
                # Type mismatch is not a confirmable collision: replacing a directory with a
                # file (or the reverse) is the silent destruction this phase forbids.
                return _RefusedJob(
                    IS_DIRECTORY,
                    f"{paths.shorten(dst)} is already a "
                    f"{'directory' if dest_is_dir else 'file'} — a copy needs a different name",
                    source=src, destination=dst,
                )
            if not merge:
                return _RefusedJob(
                    EXISTS,
                    f"{paths.shorten(dst)} already exists — copy will not overwrite it",
                    source=src, destination=dst,
                    collision=self.collision_for(dst.parent, dst.name),
                )
            identity = destination_identity(dst)
            if confirmed_to is None:
                return _RefusedJob(
                    EXISTS,
                    f"{paths.shorten(dst)} already exists — merging needs a confirmation",
                    source=src, destination=dst,
                    collision=self.collision_for(dst.parent, dst.name),
                )
            if identity != confirmed_to:
                return _RefusedJob(
                    IDENTITY_CHANGED,
                    f"{paths.shorten(dst)} changed since confirmation — nothing was merged",
                    source=src, destination=dst,
                )
        elif not source_is_dir:
            landing = self.guard(dst)
            if not landing:
                return _RefusedJob(landing.reason, landing.detail, source=src, destination=dst)
        if not source_is_dir:
            return self._file_copy_job(src, dst, total_bytes=_size_of(src) or 0,
                                       confirmed_to=confirmed_to, batch_bytes=batch_bytes)
        if src == dst or src in dst.parents:
            # Both directions of "into itself": onto the source, or *inside* it — the walk
            # would list what it is writing and recurse forever (§6: refuse, never spin).
            return _RefusedJob(IS_DIRECTORY, "a directory cannot be copied into itself",
                               source=src, destination=dst)
        return self._tree_copy_job(src, dst, merge=merge, batch_files=batch_files,
                                   batch_bytes=batch_bytes)

    def _open_move_job(self, src: Path, dst: Path, *, confirmed_to, mode: str = "move"):
        verdict = self.guard(src)
        if not verdict:
            return _RefusedJob(verdict.reason, verdict.detail, source=src, destination=dst, mode=mode)
        landing = self.guard(dst)
        if not landing:
            return _RefusedJob(landing.reason, landing.detail, source=src, destination=dst, mode=mode)
        if not exists(src):
            return _RefusedJob(MISSING, f"{paths.shorten(src)}: no such file or directory",
                               destination=dst, mode=mode)
        if src == dst:
            return _RefusedJob(EXISTS, "that is already the current name", source=src, destination=dst,
                               mode=mode)
        if is_directory(src) and (src == dst or src in dst.parents):
            return _RefusedJob(IS_DIRECTORY, "a directory cannot be moved into itself",
                               source=src, destination=dst, mode=mode)
        if os.path.lexists(dst):
            dest_is_dir = is_directory(dst)
            if is_directory(src) != dest_is_dir:
                return _RefusedJob(
                    IS_DIRECTORY,
                    f"{paths.shorten(dst)} is already a "
                    f"{'directory' if dest_is_dir else 'file'} — a move needs a different name",
                    source=src, destination=dst, mode=mode,
                )
            if confirmed_to is None:
                return _RefusedJob(
                    EXISTS,
                    f"{paths.shorten(dst)} already exists — moving there needs a confirmation",
                    source=src, destination=dst, mode=mode,
                    collision=self.collision_for(dst.parent, dst.name),
                )
            if destination_identity(dst) != confirmed_to:
                return _RefusedJob(
                    IDENTITY_CHANGED,
                    f"{paths.shorten(dst)} changed since confirmation — the move was not run",
                    source=src, destination=dst, mode=mode,
                )
        return _MoveJob(self, src, dst)

    def _file_copy_job(self, src: Path, dst: Path, *, total_bytes: int,
                       confirmed_to: Optional[tuple] = None,
                       batch_bytes: Optional[int] = None) -> "_FileCopyJob":
        kwargs = {"batch_bytes": batch_bytes} if batch_bytes else {}
        return _FileCopyJob(self, src, dst, total_bytes=total_bytes,
                            confirmed_to=confirmed_to, **kwargs)

    def _tree_copy_job(self, src: Path, dst: Path, *, merge: bool = False,
                       batch_files: Optional[int] = None,
                       batch_bytes: Optional[int] = None) -> "_TreeCopyJob":
        kwargs = {}
        if batch_files:
            kwargs["batch_files"] = batch_files
        if batch_bytes:
            kwargs["batch_bytes"] = batch_bytes
        return _TreeCopyJob(self, src, dst, merge=merge, **kwargs)

    def move(self, source: PathLike, destination: PathLike, *,
             confirmed_to: Optional[tuple] = None) -> OpResult:
        """Move one entry. Same device: **one `os.rename`**. Cross device: **refused**.

        The refusal is P14's recorded policy, inherited from P4's EXDEV precedent
        (`architecture/14`): the convenient alternative — copy the tree, then trash the
        source — would be the desktop performing a *large destructive* operation the user
        asked for as a rename, with two more chances to lose data mid-way (half-copied tree,
        failed trash). `shutil.move` is banned by the deletion guard precisely because it
        hides exactly that sequence. So: source untouched, nothing copied, one sentence that
        says what happened and what to do instead (copy it, then trash by hand, both visible).
        """
        job = self.open_job("move", source, destination, confirmed_to=confirmed_to)
        if not job.ok:
            return job.move_result()
        job.next_batch()
        return job.move_result()

    def rename_over(
        self,
        target: PathLike,
        new_name: str,
        *,
        confirmed_to: Optional[tuple] = None,
    ) -> OpResult:
        """§11 P14: rename onto an existing name, **confirmed** — never a blind overwrite.

        `confirmed_to` is the destination identity the user was shown (`destination_identity`,
        captured with the dialog that named the path). Before `os.rename` runs, the current
        identity is re-checked: a destination replaced, recreated or removed since the
        confirmation is not the thing the user agreed to destroy, and this answers
        `IDENTITY_CHANGED`/`MISSING` and changes nothing. The rename itself is the one atomic
        POSIX call P4 already used — a replace is a replace, never a delete-then-write.
        """
        if not valid_name(new_name):
            return OpResult(False, reason=BAD_NAME, error=f"{new_name!r} is not a usable name")
        source = self.expand(target)
        verdict = self.guard(source)
        if not verdict:
            return OpResult(False, reason=verdict.reason, error=verdict.detail)
        destination = source.parent / new_name
        landing = self.guard(destination)
        if not landing:
            return OpResult(False, reason=landing.reason, error=landing.detail)
        if source == destination:
            return OpResult(False, reason=EXISTS, error="that is already the current name")
        if confirmed_to is None:
            # Refusing unconditionally is the P4 contract kept: this method only ever runs a
            # rename the user confirmed through `collision_for` + a ConfirmScreen.
            return OpResult(False, reason=EXISTS,
                            error=f"{new_name} already exists here — confirmation required")
        current = destination_identity(destination)
        if current is None:
            return OpResult(False, reason=MISSING,
                            error=f"{new_name} is no longer there — nothing was changed")
        if current != confirmed_to:
            return OpResult(
                False, reason=IDENTITY_CHANGED,
                error=f"{new_name} changed since it was named — refusing to overwrite an unconfirmed path",
            )
        try:
            os.rename(source, destination)
        except OSError as error:
            # A directory onto a non-empty directory, a file onto a directory: the kernel's
            # refusal, verbatim — this method never empties or deletes the destination first.
            return OpResult(False, reason=OS_ERROR, error=describe_error(error))
        return OpResult(True, path=destination)

    def destination_identity(self, target: PathLike) -> Optional[tuple]:
        """The facts that make a destination *the* thing the user saw (§9 revalidation input)."""
        return destination_identity(self.expand(target))

    def collision_for(self, target: PathLike, name: str) -> Optional[Collision]:
        """What (if anything) already sits at `<target dir>/<name>` — the confirmation's facts."""
        destination = self.expand(target) / name
        if not exists(destination):
            return None
        return Collision(
            destination=destination,
            is_dir=is_directory(destination),
            size=(None if is_directory(destination) else _size_of(destination)),
            modified=_modified_of(destination),
            identity=destination_identity(destination),
        )

    def unique_destination(self, target: PathLike, name: str) -> Path:
        """`<parent>/<name (copy)>`, walked until free — the copy's collision policy (§11 P14).

        A copy never overwrites, so a collision is answered with a new name rather than a
        question. The walk is `lexists` (a dangling link still occupies the name); the copy
        then creates its landing file `xb`, so if something wins the race after this check,
        the copy fails honestly instead of overwriting.
        """
        parent = self.expand(target)
        candidate = parent / name
        index = 1
        while os.path.lexists(candidate):
            stem, ext = split_name(name)
            suffix = COPY_SUFFIX if index == 1 else f"{COPY_SUFFIX} {index}"
            candidate = parent / f"{stem} ({suffix}){ext}"
            index += 1
        return candidate

    def _rollback_created(self, created_files: list, created_dirs: list):
        """Roll a cancelled copy's **own** output back through the trash — the only deletion
        mechanism this codebase has (§9), reused.

        The job hands over exactly the paths it created (files first, then its directories,
        deepest-first so the tree empties without walking anything pre-existing); they are
        renamed into one trash folder and recorded with a `rollback` manifest, so even a
        cancelled copy's debris is restorable and every failure path is reportable. Returns
        `(rolled_back_root, trash_folder)` — `(None, None)` when there was nothing to undo.
        """
        if not created_files and not created_dirs:
            return None, None
        roots = [d for d in created_dirs
                 if not any(d != other and d in other.parents for other in created_dirs)]
        root = roots[0] if roots else (created_files[0] if created_files else None)
        if root is None:
            return None, None
        folder = _trash_folder(self.trash_dir, root)
        if folder is None:
            return None, None
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None, None
        moved: list = []
        for path in list(reversed(created_files)) + list(reversed(created_dirs)):
            try:
                if not os.path.lexists(path):
                    continue
                os.rename(path, folder / path.name)
                moved.append(path)
            except OSError:
                break  # stop at the first thing that cannot move; the report names both sides
        manifest = {
            "name": folder.name,
            "original": str(root),
            "kind": "rollback",
            "trashed_at": time.time(),
            "entries": [str(p) for p in moved],
        }
        _write_manifest(folder, manifest)
        return root, folder

    def save_document(self, target: PathLike, text: str) -> "DocumentSave":
        """Write a whole file atomically (§11 P6: temp file in the same directory, then `os.replace`).

        The rule this obeys is §6's atomic-write rule and the editor brief's ban on
        `open(original, "w")`: truncating the original in place means a failed write *is* the data
        loss. Here the new bytes land in a fresh temp file in the destination directory, are fsynced,
        take the original file's permissions where there is one, and only then rename over the
        original — `os.replace` is atomic on POSIX, so a reader sees either the whole old file or
        the whole new one, and a crash mid-write costs the temp file, never the user's.

        The write is a change, so it is guarded exactly like the mutations in §9: outside
        `files.root`, a symlink that escapes, and the protected paths are refused before anything is
        opened. Creating a brand-new file is allowed (the directory must exist — this is an editor,
        not `mkdir -p`), and no shell is involved anywhere.
        """
        verdict = self.guard(target)
        if not verdict:
            return DocumentSave(False, reason=verdict.reason, error=verdict.detail, source=str(self.expand(target)))
        # Save through to the *resolved* path: replacing a link's target is what editing a file
        # reached through a link means; replacing the link itself would silently break the
        # indirection (rename in §9 moves links on purpose — a content write is a different act).
        path = verdict.resolved
        if not is_directory(path.parent):
            return DocumentSave(
                False,
                reason=MISSING,
                error=f"{paths.shorten(path.parent)} does not exist — the folder must exist first",
                source=str(path),
            )
        try:
            payload = text.encode("utf-8")
        except UnicodeEncodeError as error:
            return DocumentSave(
                False, reason=OS_ERROR, error=f"text cannot be saved as UTF-8 at offset {error.start}", source=str(path)
            )
        mode = _existing_mode(path)
        handle = None
        try:
            handle = tempfile.NamedTemporaryFile(
                dir=path.parent, prefix=".nhsd-save-", suffix=".tmp", delete=False
            )
            with handle as opened:
                opened.write(payload)
                opened.flush()
                os.fsync(opened.fileno())
            os.chmod(handle.name, mode)
            os.replace(handle.name, path)
        except OSError as error:
            if handle is not None:
                # Never leave the corpse of a half-write for the next boot to wonder about (§6).
                try:
                    os.unlink(handle.name)
                except OSError:
                    pass
            return DocumentSave(False, reason=OS_ERROR, error=describe_error(error), source=str(path))
        return DocumentSave(True, path=path, size=len(payload), source=str(path))

    def move_to_trash(self, target: PathLike) -> TrashResult:
        """Delete by renaming into the trash — the only deletion mechanism in this codebase (§9).

        `os.rename` cannot recurse, so a directory deletion is one link update and nothing else: the
        tree below it moves with it, entirely unexamined. A cross-filesystem move is **refused** rather
        than attempted, because the fallback every naive implementation reaches for (`shutil.move`) is a
        copy plus an recursive delete — exactly the unrestricted delete §11 P4 forbids.
        """
        verdict = self.guard(target)
        if not verdict:
            return TrashResult(False, reason=verdict.reason, error=verdict.detail, source=str(self.expand(target)))
        source = verdict.resolved
        trash = paths.resolve(self.trash_dir) or self.trash_dir
        if source == trash or trash in source.parents:
            return TrashResult(
                False, reason=IN_TRASH, error="already in the trash", source=str(source)
            )
        if not paths.ensure_dir(self.trash_dir, paths.MODE_PRIVATE_DIR):
            return TrashResult(
                False, reason=OS_ERROR, error=f"cannot create {paths.shorten(self.trash_dir)}", source=str(source)
            )
        folder = _trash_folder(self.trash_dir, source)
        if folder is None:
            return TrashResult(
                False,
                reason=OS_ERROR,
                error=f"cannot make a trash folder in {paths.shorten(self.trash_dir)}",
                source=str(source),
            )
        landing = folder / source.name
        try:
            os.rename(source, landing)
        except OSError as error:
            # EXDEV is the cross-device case: say so plainly instead of quietly copying.
            reason = CROSS_DEVICE if error.errno == errno.EXDEV else OS_ERROR
            text = describe_error(error)
            if reason == CROSS_DEVICE:
                text = f"{paths.shorten(source)} and the trash are on different filesystems: nothing was copied"
            _remove_empty_folder(folder)
            return TrashResult(False, reason=reason, error=text, source=str(source))
        # Classified from the copy we now hold rather than from `source`: after a successful rename the
        # original path is gone, so every question asked of it answers "no" — and §9 forbids guessing.
        kind = "dir" if is_directory(landing) else "file"
        manifest = {
            "name": source.name,
            "original": str(source),
            "kind": kind,
            "trashed_at": time.time(),
        }
        _write_manifest(folder, manifest)
        return TrashResult(True, path=landing, folder=folder, source=str(source), item=_manifest_entry(folder, manifest))

    def list_trash(self) -> tuple[TrashEntry, ...]:
        """The trash contents, newest first, bounded by `files.max_entries` like any other listing."""
        trash = self.trash_dir
        folders: list[TrashEntry] = []
        try:
            with os.scandir(trash) as iterator:
                for raw in iterator:
                    if len(folders) >= self._settings.max_entries:
                        break
                    try:
                        if not raw.is_dir(follow_symlinks=False):
                            continue
                        folder = Path(raw.path)
                        entry = _read_manifest(folder)
                    except OSError:
                        continue
                    if entry is not None:
                        folders.append(entry)
        except OSError as error:
            LOG.debug("trash %s: %s", trash, error)
            return ()
        folders.sort(key=lambda entry: entry.trashed_at, reverse=True)
        return tuple(folders)

    def restore_from_trash(self, entry: PathLike) -> TrashResult:
        """Put a trashed item back where it came from, if that place is still there and still allowed."""
        folder = self._trash_folder_for(entry)
        if folder is None:
            return TrashResult(False, reason=MISSING, error="that trash entry is gone")
        manifest = _read_manifest(folder)
        if manifest is None:
            return TrashResult(
                False, reason=NO_MANIFEST, error=f"{folder.name} has no record of where it came from"
            )
        original = Path(manifest.original)
        verdict = self.guard(original)
        if not verdict:
            return TrashResult(False, reason=verdict.reason, error=verdict.detail, source=str(original))
        if not is_directory(original.parent):
            return TrashResult(
                False, reason=MISSING, error=f"{paths.shorten(original.parent)} no longer exists", source=str(original)
            )
        if exists(original):
            return TrashResult(
                False, reason=EXISTS, error=f"{paths.shorten(original)} is in the way", source=str(original)
            )
        moved = folder / manifest.name
        if not exists(moved):
            return TrashResult(False, reason=MISSING, error="the trashed file itself is gone", source=str(original))
        try:
            os.rename(moved, original)
        except OSError as error:
            return TrashResult(False, reason=OS_ERROR, error=describe_error(error), source=str(original))
        _remove_empty_folder(folder)
        return TrashResult(True, path=original, source=str(original), item=manifest)

    def purge_trash_entry(self, entry: PathLike) -> TrashResult:
        """Throw away one trash item for real.

        Only a file (`os.unlink`) or an **empty** directory (`os.rmdir`). A directory with anything in it
        is refused: removing it would mean walking it, and that is the recursive delete §11 P4 forbids.
        """
        folder = self._trash_folder_for(entry)
        if folder is None:
            return TrashResult(False, reason=MISSING, error="that trash entry is gone")
        manifest = _read_manifest(folder)
        body = folder / manifest.name if manifest and manifest.name else None
        if body is None or not exists(body):
            return TrashResult(False, reason=MISSING, error="the trashed file itself is gone")
        if is_directory(body):
            try:
                os.rmdir(body)
            except OSError as error:
                if error.errno in (errno.ENOTEMPTY, errno.EEXIST):
                    return TrashResult(
                        False,
                        reason=NOT_EMPTY,
                        error=f"{body.name} still has things in it — nhsd never deletes a tree",
                    )
                return TrashResult(False, reason=OS_ERROR, error=describe_error(error))
        else:
            try:
                os.unlink(body)
            except OSError as error:
                return TrashResult(False, reason=OS_ERROR, error=describe_error(error))
        _remove_empty_folder(folder)
        return TrashResult(True, path=folder, item=manifest)

    def empty_trash(self) -> tuple[int, tuple[str, ...]]:
        """Purge every item that can be purged safely. Returns (removed, refusal messages)."""
        removed = 0
        refused: list[str] = []
        for entry in self.list_trash():
            result = self.purge_trash_entry(entry.folder)
            if result.ok:
                removed += 1
            else:
                refused.append(result.error or result.reason)
        return removed, tuple(refused)

    def _trash_folder_for(self, entry: PathLike) -> Optional[Path]:
        """Resolve a trash item back to its folder, refusing anything outside the trash (§9).

        A trash folder is a *direct child* of the trash holding a manifest, and nothing else. That is
        strict on purpose: a trashed directory that happens to contain an `info.json` of its own must not
        be mistaken for one, or a purge could be pointed at the wrong tree.
        """
        candidate = paths.resolve(self.expand(entry)) or self.expand(entry)
        trash = paths.resolve(self.trash_dir) or self.trash_dir
        if candidate == trash:
            return None
        if candidate.parent == trash:
            return candidate if is_file(candidate / TRASH_MANIFEST) else None
        if candidate.parent.parent == trash and is_file(candidate.parent / TRASH_MANIFEST):
            # The caller handed us the trashed item itself rather than the folder wrapping it.
            return candidate.parent
        return None


# -- bounded, resumable enumeration --------------------------------------------------


@dataclass(frozen=True)
class ScanBatch:
    """One chunk of a directory listing, as delivered to the UI between worker hops (§8)."""

    entries: tuple[FileEntry, ...] = ()
    seen: int = 0
    kept: int = 0
    exhausted: bool = False
    error: Optional[str] = None


class DirectoryScan:
    """A directory enumeration that can be advanced in batches and abandoned halfway (§8, §11 P4).

    `os.scandir` is already a lazy iterator; what it does not give you is a way to *stop for a moment*
    between two entries so the event loop can paint. This holds one open iterator and hands out fixed
    batches, so a 100,000-entry directory is 100 worker hops rather than one call that freezes the UI.

    Two bounds, deliberately separate:

    * `cap` (`files.max_entries`) limits what is **kept** as `FileEntry` objects — after that the walk
      only counts names, which costs one `readdir` and no `stat`, so the total is still truthful;
    * the batch size limits what is **handed over** at a time.

    The open iterator is an OS resource, so `close()` is mandatory; callers use `try/finally`.
    """

    def __init__(
        self,
        service: FileService,
        target: PathLike,
        *,
        include_hidden: bool = False,
        limit: Optional[int] = None,
        count_rest: bool = True,
    ) -> None:
        self._service = service
        self.path = service.expand(target)
        self.include_hidden = include_hidden
        self.cap = max(1, limit if limit is not None else service.settings.max_entries)
        self.count_rest = count_rest
        self.kept: list[FileEntry] = []
        self.seen = 0
        self.error: Optional[str] = None
        self.exhausted = False
        #: True once the cap was reached and the rest of the directory is only being counted.
        self.counting_only = False
        self._handle = None
        self._iterator = None

    def __repr__(self) -> str:  # keep it out of logs by accident
        return f"<DirectoryScan {self.path} kept={len(self.kept)} seen={self.seen}>"

    @property
    def truncated(self) -> bool:
        return len(self.kept) < self.seen

    def next_batch(self, size: int) -> ScanBatch:
        """Enumerate up to `size` more entries. Never raises: a failure is `ScanBatch.error` (§9).

        The open iterator stays open between calls — that is the whole point — and is released when the
        directory is exhausted or when the caller closes the scan.
        """
        if self.exhausted or size <= 0:
            return ScanBatch((), self.seen, len(self.kept), self.exhausted, self.error)
        if self._iterator is None and not self._open():
            return ScanBatch((), self.seen, len(self.kept), True, self.error)
        batch: list[FileEntry] = []
        for _ in range(size):
            raw = self._next_raw()
            if raw is _EXHAUSTED:
                self.exhausted = True
                break
            if len(self.kept) >= self.cap:
                if not self.count_rest:
                    # The one-pass rule, unchanged: the entry that proves truncation is counted, not kept.
                    self.seen += 1
                    self.exhausted = True
                    break
                # Past the cap the walk keeps going, but only *counting*: one readdir, no stat. The
                # total stays truthful without the listing growing (§8: bounded, and honest about it).
                if _is_hidden(raw) and not self.include_hidden:
                    continue
                self.seen += 1
                self.counting_only = True
                continue
            entry = classify_entry(raw)
            if entry is None:
                continue  # the name vanished between readdir and stat: skip it, keep the listing
            if entry.is_hidden and not self.include_hidden:
                continue
            self.seen += 1
            self.kept.append(entry)
            batch.append(entry)
        if self.exhausted:
            self._close_handle()
        return ScanBatch(tuple(batch), self.seen, len(self.kept), self.exhausted, self.error)

    def listing(self) -> DirectoryListing:
        """A sorted snapshot of what has been kept so far (§5: views hold frozen data, not live rows)."""
        return DirectoryListing(
            path=str(self.path),
            entries=tuple(sort_entries(self.kept)),
            seen=self.seen,
            truncated=self.truncated,
            error=self.error,
        )

    def close(self) -> None:
        """Release the open directory, whether or not the walk finished (§8: no fd leaks)."""
        self._close_handle()
        self.exhausted = True

    # -- internals -------------------------------------------------------------------

    def _open(self) -> bool:
        try:
            self._handle = os.scandir(self.path)
            self._iterator = self._handle.__enter__()
            return True
        except OSError as error:
            # A directory removed underneath us is not a desktop failure: report the path's state and
            # stop, so the batch loop cannot spin on a failure that will not fix itself (§9).
            LOG.debug("scandir %s: %s", self.path, error)
            self.error = describe_error(error)
            self._handle = None
            self._iterator = None
            self.exhausted = True
            return False

    def _next_raw(self):
        if self._iterator is None:
            return _EXHAUSTED
        try:
            return next(self._iterator)
        except StopIteration:
            return _EXHAUSTED
        except OSError as error:  # pragma: no cover - the directory went away mid-iteration
            LOG.debug("scandir step %s: %s", self.path, error)
            self.error = describe_error(error)
            return _EXHAUSTED

    def _close_handle(self) -> None:
        handle = self._handle
        self._handle = None
        self._iterator = None
        if handle is None:
            return
        try:
            handle.__exit__(None, None, None)
        except (OSError, AttributeError):  # pragma: no cover - closing a dead fd
            pass


_EXHAUSTED = object()


def _is_hidden(raw: "os.DirEntry[str]") -> bool:
    try:
        return raw.name.startswith(".")
    except OSError:  # pragma: no cover - the entry vanished while listing
        return False


# -- copy, move, and the collision rules (§11 P14) -------------------------------------

#: Reason constants P14 adds to P4's refusal vocabulary.
IS_DIRECTORY = "is-directory"          # a directory was where a file was expected, or vice versa
INVALID_NAME = "invalid-name"          # the ".txt" half of a suffix is still a checked name
IDENTITY_CHANGED = "identity-changed"  # the confirmed destination is not the one under us now
CANCELLED = "cancelled"                # a job whose worker stopped mid-flight (§11 P14)

#: Suffix `unique_destination` walks when a copy lands where something already is
#: (`a.txt` → `a (copy).txt` → `a (copy 2).txt` …). "copy", not "copy of": the name says
#: what the entry *is*, not what it was made from.
COPY_SUFFIX = "copy"

#: Default file cap for one copy hop. A hop is one `asyncio.to_thread` call; its cost is
#: bounded by this times (open + chunked read/write), so the loop regains the thread — and
#: the UI paints — between hops (§8: a filesystem walk is never one blocking call).
COPY_BATCH_FILES = 200

#: Default byte cap for one copy hop. Big files are copied in `COPY_CHUNK_BYTES` reads
#: *within* the hop, so what this bounds is the per-hop worst case: ~4 MiB of tmpfs copy
#: measured at 8 ms on the P4 box — comfortably inside Textual's 500 ms slow boundary.
COPY_BATCH_BYTES = 4 * 1024 * 1024

#: Streaming read/write quantum: one `read`/`write` pair never loads a whole file (§8's
#: cap-everything rule, the same shape `read_text` uses for previews).
COPY_CHUNK_BYTES = 256 * 1024

#: The first two style names `unique_name` walks; the third is the generic fallback.
_MERGE_SUFFIX_STYLES = ("merge", "into")








#: Suffixes `unique_destination` walks when a copy lands where something already is
#: (`a.txt` → `a (copy).txt` → `a (copy 2).txt` …). "copy", not "copy of": the name says
#: what the entry *is*, not what it was made from.
COPY_SUFFIX = "copy"

#: Default file cap for one copy hop. A hop is one `asyncio.to_thread` call; its cost is
#: bounded by this times (open + chunked read/write), so the loop regains the thread — and
#: the UI paints — between hops (§8: a filesystem walk is never one blocking call).
COPY_BATCH_FILES = 200

#: Default byte cap for one copy hop. Big files are copied in `COPY_CHUNK_BYTES` reads
#: *within* the hop, so what this bounds is the per-hop worst case: ~4 MiB of tmpfs copy
#: measured at 8 ms on the P4 box, comfortably inside Textual's 500 ms slow boundary.
COPY_BATCH_BYTES = 4 * 1024 * 1024

#: Streaming read/write quantum: one `read`/`write` pair never loads a whole file (§8's
#: cap-everything rule, the same shape `read_text` uses for previews).
COPY_CHUNK_BYTES = 256 * 1024

#: §9's vocabulary, extended for P14's two new answers.
IS_DIRECTORY = "is-directory"
CANCELLED = "cancelled"        # a directory was where a file was expected, or vice versa
INVALID_NAME = "invalid-name"        # the ".txt" half of a suffix is still a checked name
IDENTITY_CHANGED = "identity-changed"  # the confirmed destination is not the one under us now

_MERGE_SUFFIX_STYLES = ("merge", "into")  # a copy of a directory *onto* a directory


def split_name(name: str) -> tuple[str, str]:
    """The stem/suffix split `unique_name` walks, dotfile-aware.

    `.bashrc` has *no* suffix — the leading dot is part of the stem, so its copy is
    `.bashrc (copy)`, never `.bashrc(copy)` with a phantom `.rc` extension.
    """
    if name.startswith("."):
        return name, ""
    stem, dot, ext = name.rpartition(".")
    return (stem, f".{ext}") if dot else (name, "")


def unique_name(name: str, taken, *, style: str = COPY_SUFFIX) -> str:
    """The first `<stem> (<style>[ N])<suffix>` not in `taken`. Pure: no filesystem, testable.

    `taken` is a set of names; callers that want it off the disk pass `{p.name for p in
    parent.iterdir()}` — the uniqueness *check* is the service's (it touches the
    filesystem), this is only the naming.
    """
    stem, ext = split_name(name)
    candidate = f"{stem} ({style}){ext}"
    index = 2
    while candidate in taken:
        candidate = f"{stem} ({style} {index}){ext}"
        index += 1
    return candidate


def destination_identity(target: PathLike) -> Optional[tuple]:
    """What a path *is*, right now: (is_dir, dev, ino, mtime_ns, size) — or None if unreadable.

    The confirmation handshake for every destructive P14 action: the dialog states the facts
    behind this tuple, the service re-checks it at execution, and a mismatch is
    `IDENTITY_CHANGED` — a fresh inode behind the same name is a different file, however
    similar, and the user never agreed to destroy that one. `lstat`: a symlink's identity is
    the link, not its target (same rule as rename's).
    """
    path = Path(str(target))
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return (
        stat_module.S_ISDIR(info.st_mode),
        info.st_dev,
        info.st_ino,
        info.st_mtime_ns,
        info.st_size,
    )


def _size_of(path: Path) -> Optional[int]:
    try:
        return path.lstat().st_size
    except OSError:
        return None


def _modified_of(path: Path) -> Optional[float]:
    try:
        return path.lstat().st_mtime
    except OSError:
        return None


@dataclass(frozen=True)
class Collision:
    """One destination already in the way — the *facts* a confirmation dialog must state (§9)."""

    destination: Path
    is_dir: bool
    size: Optional[int] = None
    modified: Optional[float] = None
    identity: Optional[tuple] = None

    @property
    def kind(self) -> str:
        return "directory" if self.is_dir else "file"


@dataclass(frozen=True)
class CopyReport:
    """Progress of a copy *as it lands*: counters the status line reads, nothing recomputed.

    `files` counts completed destinations (a file whose bytes all wrote, or a directory
    created); `pending` is the file whose bytes are streaming across batches — one per job,
    and `close()`/rollback knows it by name, never by guess.
    """

    files: int = 0
    bytes: int = 0
    total_files: int = 0
    total_bytes: int = 0
    pending: Optional[Path] = None

    @property
    def done(self) -> bool:
        return self.files >= self.total_files

    @property
    def last(self) -> bool:
        """True on the batch that finished the job — the status line paints those whole."""
        return self.files >= self.total_files


@dataclass(frozen=True)
class CopyResult:
    """The outcome of one copy — the job's whole story in one answer, never an exception (§9).

    `rolled_back`/`trash_folder` are set only when a cancelled or failed copy put its own
    partial tree into the trash: rollback *is* the trash mechanism, so no deletion primitive
    other than the established one ever touches a copy's output.
    """

    ok: bool
    destination: Optional[Path] = None
    reason: str = ""
    error: Optional[str] = None
    files: int = 0
    bytes: int = 0
    cancelled: bool = False
    collision: Optional[Collision] = None
    rolled_back: Optional[Path] = None
    trash_folder: Optional[Path] = None


@dataclass(frozen=True)
class MoveResult:
    """The outcome of one move. `renames` counts the `os.rename` calls the path used —
    1 for same-device, and for a refused cross-device move it says *why* nothing moved."""

    ok: bool
    destination: Optional[Path] = None
    reason: str = ""
    error: Optional[str] = None
    renames: int = 0


class _FileCopyJob:
    """A resumable single-file copy: bytes stream in chunks across batches (§8's shape).

    The destination is written as a sibling `.nhsd-copy-*.tmp` and only then
    `os.replace`d into place — a cancelled or failed hop leaves the real path exactly as it
    was, and "replace" never means "truncate first". `service.copy_file(..., confirmed_to=…)`
    is the same state machine run to exhaustion in one call, for small files.
    """

    def __init__(
        self,
        service: "FileService",
        source: Path,
        destination: Path,
        *,
        total_bytes: int,
        confirmed_to: Optional[tuple] = None,
        chunk_bytes: int = COPY_CHUNK_BYTES,
        batch_bytes: int = COPY_BATCH_BYTES,
    ) -> None:
        self.service = service
        self.source = source
        self.destination = destination
        self.mode = "copy"
        self.merge = False
        self.confirmed_to = confirmed_to
        self.chunk_bytes = max(1024, chunk_bytes)
        self.batch_bytes = max(self.chunk_bytes, batch_bytes)
        self.report = CopyReport(files=0, bytes=0, total_files=1, total_bytes=total_bytes)
        self.ok = True
        self.result_: Optional[CopyResult] = None
        self._src: Optional[object] = None
        self._tmp_path: Optional[Path] = None
        self._tmp: Optional[object] = None
        self._mode: Optional[int] = None
        self._landed = 0   # bytes already published into the report by earlier hops
        self._written_total = 0  # this file's own cumulative count, spanning every resumed hop
        self._done = False

    @property
    def exhausted(self) -> bool:
        return self._done

    @property
    def planned_files(self) -> int:
        return self.report.total_files

    @property
    def progress(self) -> CopyReport:
        return self.report

    def next_batch(self) -> ScanBatch:
        """Copy up to `batch_bytes`; the file lands (tmp → `os.replace`) inside this hop."""
        return self._batch(self.batch_bytes)

    def _batch(self, budget: int) -> ScanBatch:
        if self._done:
            return ScanBatch(entries=(), seen=0, exhausted=True)
        if self._src is None:
            # Open exactly once. A resumed hop keeps the same source offset and the same temp
            # handle (positioned where the last batch stopped); re-opening would abandon the
            # written-but-unlanded temp and recopy the file from byte zero — straddling a hop
            # boundary is the normal case on tmpfs, not a corner (15 orphaned .tmp files were
            # the proof, found by the P14 responsiveness gate).
            try:
                self._open()
            except OSError as error:
                self._fail_open(error)
                return ScanBatch(entries=(), seen=0, exhausted=True)
        written = 0
        try:
            while written < budget:
                chunk = self._src.read(min(self.chunk_bytes, budget - written))
                if not chunk:
                    self._land()
                    self._done = True  # this *file* is done; a tree owning it keeps walking
                    return ScanBatch(entries=(), seen=1, exhausted=True)
                self._tmp.write(chunk)
                written += len(chunk)
                self._written_total += len(chunk)  # cumulative ACROSS every hop this file spans
                self.report = CopyReport(
                    files=self.report.files, bytes=self._written_total,
                    total_files=self.report.total_files, total_bytes=self.report.total_bytes,
                    pending=self.destination,
                )
        except OSError as error:
            self._fail_copy(error)
            return ScanBatch(entries=(), seen=self.report.files, exhausted=True)
        return ScanBatch(entries=(), seen=self.report.files, exhausted=False)

    def _open(self) -> None:
        if os.path.lexists(self.destination) and self.confirmed_to is None:
            # Belt under the service's EXISTS refusal: a destination that appeared between the
            # check and this hop fails *here*, before any temp file opens — never a truncate.
            raise FileExistsError(17, "File exists", str(self.destination))
        self._src = open(self.source, "rb")
        info = os.fstat(self._src.fileno())
        self._mode = stat_module.S_IMODE(info.st_mode)
        self._tmp_path = self.destination.parent / (
            ".nhsd-copy-" + os.urandom(4).hex() + "-" + self.destination.name + ".tmp"
        )
        self._tmp = open(self._tmp_path, "xb")

    def _land(self) -> None:
        """Close both handles, keep the mode, publish the bytes atomically (§6's replace rule)."""
        try:
            self._tmp.flush()
            os.fsync(self._tmp.fileno())
        finally:
            self._tmp.close()
            self._src.close()
        if self._mode is not None:
            try:
                os.chmod(self._tmp_path, self._mode)  # best effort: a link's mode has no meaning
            except OSError:
                pass
        if self.confirmed_to is not None:
            # A confirmed replace re-reads the destination's identity at the publish instant:
            # the thing the user agreed to overwrite must be the thing being overwritten
            # (§11 P14 — a stale confirmation never destroys a substituted path).
            current = destination_identity(self.destination)
            if current != self.confirmed_to:
                self._discard_temp_file()
                raise FileExistsError(17, "File exists", str(self.destination))
        os.replace(self._tmp_path, self.destination)
        self._tmp_path = None
        self._landed = self.report.bytes
        self.report = CopyReport(
            files=1, bytes=self._landed,
            total_files=1, total_bytes=self._landed,
        )

    def _fail_open(self, error: OSError) -> None:
        # Nothing was published; drop whatever handles the open did create, then answer.
        self._cleanup_handles(keep_tmp=False)
        self.result_ = CopyResult(False, destination=self.destination, reason=OS_ERROR,
                                 error=describe_error(error))

    def _fail_copy(self, error: OSError) -> None:
        self._cleanup_handles(keep_tmp=False)
        self.result_ = CopyResult(False, destination=self.destination, reason=OS_ERROR,
                                 error=describe_error(error), files=self.report.files,
                                 bytes=self.report.bytes)

    def _discard_temp_file(self) -> None:
        """Drop this job's own temp file — the single unlink a copy job may perform.

        Named as its own method because the phase's deletion guard whitelists `unlink` only
        inside it: by construction it can only ever point at the `.nhsd-copy-*.tmp` file this
        job created in this run, never a user's path, never a tree. Everything else that
        vanishes goes through the trash, the codebase's only removal (§9)."""
        if self._tmp_path is None:
            return
        try:
            self._tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        self._tmp_path = None

    def _cleanup_handles(self, *, keep_tmp: bool) -> None:
        for handle in (self._tmp, self._src):
            if handle is not None:
                try:
                    handle.close()
                except Exception:  # noqa: BLE001 - a doomed handle must not mask the failure
                    pass
        self._tmp, self._src = None, None
        if not keep_tmp:
            self._discard_temp_file()

    def result(self) -> CopyResult:
        """The job's answer — the same object `close()` produces, idempotently."""
        return self.close()

    def close(self) -> CopyResult:
        """Finish exactly once: success already landed, failure/cancel rolled our temp away.

        Idempotent — a worker's `finally` and the view's own teardown can both call it, and
        the second call returns the same answer."""
        if self.result_ is not None:
            return self.result_
        if self._done:
            self.result_ = CopyResult(True, destination=self.destination,
                                     files=1, bytes=self.report.bytes)
            return self.result_
        self._cleanup_handles(keep_tmp=False)
        self._done = True
        self.result_ = CopyResult(False, destination=self.destination, reason=CANCELLED,
                                 error="the copy was cancelled", files=0,
                                 bytes=self.report.bytes, cancelled=True)
        return self.result_


class _TreeCopyJob:
    """A resumable recursive copy of a directory tree (§8: one bounded batch per hop).

    Precondition the service enforces at open: `destination` does not exist (it is created
    with the tree). Directories are created as they are reached; files stream through a
    per-file `_FileCopyJob`. On cancel or failure, everything *this job* made is rolled back
    **through the trash** — one `os.rename` plus an emptying walk of our own copies only —
    so a copy can never delete a pre-existing path and a cancelled tree never grows a
    recursive delete: there is none in this class to find.
    """

    def __init__(
        self,
        service: "FileService",
        source: Path,
        destination: Path,
        *,
        merge: bool = False,
        batch_files: int = COPY_BATCH_FILES,
        batch_bytes: int = COPY_BATCH_BYTES,
        include_hidden: bool = True,
    ) -> None:
        self.service = service
        self.source = source
        self.destination = destination
        self.mode = "copy"
        self.merge = merge
        self.confirmed_to = None
        self.include_hidden = include_hidden
        self.batch_files = max(1, batch_files)
        self.batch_bytes = max(COPY_CHUNK_BYTES, batch_bytes)
        self.report = CopyReport()
        self.result: Optional[CopyResult] = None
        self._stack: list = []
        self._planned: list = []
        self._created_files: list = []
        self._created_dirs: list = []
        self.ok = True  # a constructed job is go; the service sets ok=False on refusals
        self.result_: Optional[CopyResult] = None
        self._file: Optional[_FileCopyJob] = None
        self._pending_files: list = []
        self._done = False      # stopped early: failure, refusal or cancel
        self._finished = False  # the walk saw every entry through; close() verifies
        self._prepared = False
        self._total_files = 0
        self._total_bytes = 0

    def prepare(self) -> CopyResult | None:
        """The pre-copy hop: measure the source, then create the destination root.

        Walks the source once (read-only) so the progress line's totals are facts, then lands
        the root folder the tree grows from — the one side effect this method may have. A
        failed measurement creates nothing; a failed root creation answers a refusal so the
        cancel path has no partial tree to roll back. The service drives this off the loop
        before the first `next_batch` (same rule §8 gives the scan's first open)."""
        if self._prepared:
            return None
        try:
            files, total = self._measure(self.source)
        except OSError as error:
            self._done = True
            return CopyResult(False, destination=self.destination, reason=OS_ERROR,
                              error=describe_error(error))
        self._total_files, self._total_bytes = files, total
        self.report = CopyReport(files=0, bytes=0, total_files=files, total_bytes=total)
        if not self.merge:
            # A fresh destination folder is created here and owned by the rollback; a
            # confirmed merge lands children *inside* the existing directory, which stays
            # the user's and is never claimed as this job's output.
            try:
                os.mkdir(self.destination)
            except OSError as error:
                self._done = True
                return CopyResult(False, destination=self.destination, reason=OS_ERROR,
                                  error=describe_error(error))
            self._created_dirs.append(self.destination)
        # The root folder is not one of the planned *entries* — only its children are; the
        # report counts entries the walk produced, and the root exists to hold them.
        self._stack.append((self.source, self.destination))
        self._prepared = True
        return None

    def _measure(self, directory: Path) -> tuple[int, int]:
        files = total = 0
        with os.scandir(directory) as iterator:
            for raw in iterator:
                try:
                    if raw.is_dir(follow_symlinks=False):
                        sub_files, sub_bytes = self._measure(Path(raw.path))
                        files += sub_files
                        total += sub_bytes
                    elif raw.is_file(follow_symlinks=False):
                        files += 1
                        total += raw.stat(follow_symlinks=False).st_size
                except OSError:
                    files += 1  # count it, fail at copy time, report it — never guess
        return files, total

    @property
    def exhausted(self) -> bool:
        return self._done or self._finished

    @property
    def planned_files(self) -> int:
        return self._total_files

    @property
    def progress(self) -> CopyReport:
        return self.report

    def next_batch(self) -> ScanBatch:
        """Create/copy up to `batch_files` entries or `batch_bytes` of data, whichever ends
        first, and say how far the walk got in `seen`."""
        if self._done or self._finished:
            return ScanBatch(entries=(), seen=self.report.files, exhausted=True)
        if not self._prepared:
            refusal = self.prepare()
            if refusal is not None:
                # The measure/root-create hop failed: the refusal IS the answer, so close()
                # reports it instead of the nothing-it-copied "success" an empty walk would.
                self.result_ = refusal
                self._done = True
                return ScanBatch(entries=(), seen=0, exhausted=True)
        copied = 0
        payload = 0
        while not self._done and copied < self.batch_files and payload < self.batch_bytes:
            if self._file is not None:
                before = self._file.report.bytes
                batch = self._file._batch(self.batch_bytes - payload)
                payload += self._file.report.bytes - before
                if batch.exhausted:
                    landed = self._file.close()  # lands the file or hands the failure; idempotent
                    if not landed.ok:
                        self._adopt(landed)
                        return ScanBatch(entries=(), seen=self.report.files, exhausted=True)
                    # This file WAS the queue head — it straddled a hop boundary. The queue
                    # is authoritative, so the resumed landing must pop it too, or the drain
                    # below re-creates the job and the temp-publish belt refuses a file the
                    # walk itself just landed. (Measured: tmpfs readdir order makes this the
                    # normal case, not a corner — a copy is bounded by bytes, not names.)
                    if self._pending_files and self._pending_files[0][0] == self._file.source:
                        self._pending_files.pop(0)
                    self._created_files.append(self._file.destination)
                    self.report = CopyReport(
                        files=self.report.files + 1,
                        bytes=self.report.bytes + self._file.report.bytes,
                        total_files=self.report.total_files, total_bytes=self.report.total_bytes,
                    )
                    self._file = None
                    copied += 1  # a resumed landing spends the entry budget like any other
                else:
                    return ScanBatch(entries=(), seen=self.report.files, exhausted=False)
                continue
            if not self._stack and not self._pending_files:
                self._finished = True  # walked everything; close() still judges the plan
                return ScanBatch(entries=(), seen=self.report.files, exhausted=True)
            if self._stack:
                src_dir, dst_dir = self._stack.pop()
                dirs: list = []
                pending_files: list = []
                try:
                    with os.scandir(src_dir) as iterator:
                        for raw in iterator:
                            try:
                                if raw.is_dir(follow_symlinks=False):
                                    dirs.append(Path(raw.path))
                                elif raw.is_file(follow_symlinks=False):
                                    pending_files.append((Path(raw.path), self._size_or_zero(raw)))
                            except OSError:
                                continue
                except OSError as error:
                    self._fail(error)
                    return ScanBatch(entries=(), seen=self.report.files, exhausted=True)
                for child in dirs:
                    target = dst_dir / child.name
                    try:
                        os.mkdir(target)
                    except OSError as error:
                        self._fail(error)
                        return ScanBatch(entries=(), seen=self.report.files, exhausted=True)
                    self._created_dirs.append(target)
                    self._stack.append((child, target))
                    # A created directory spends batch budget but is not a *file*: `report.files`
                    # and `planned_files` stay in the same unit so the status line never says
                    # "4/3 files" (§8: the counters the UI prints are facts, not mixed kinds).
                    copied += 1
                # Queue the dir's files WITH their landing names: a hop that runs out of
                # budget mid-queue resumes the same entries on the next hop, never loses one.
                self._pending_files.extend(
                    (p, dst_dir / p.name, s) for p, s in pending_files
                )
            while self._pending_files and copied < self.batch_files and payload < self.batch_bytes:
                path, landing, size = self._pending_files[0]
                self._file = self.service._file_copy_job(path, landing, total_bytes=size)
                before = self._file.report.bytes
                batch = self._file._batch(self.batch_bytes - payload)
                payload += self._file.report.bytes - before
                if batch.exhausted:
                    landed = self._file.close()  # lands the file or hands the failure; idempotent
                    self._pending_files.pop(0)
                    if not landed.ok:
                        self._adopt(landed)
                        return ScanBatch(entries=(), seen=self.report.files, exhausted=True)
                    self._created_files.append(self._file.destination)
                    self.report = CopyReport(
                        files=self.report.files + 1,
                        bytes=self.report.bytes + self._file.report.bytes,
                        total_files=self.report.total_files, total_bytes=self.report.total_bytes,
                    )
                    self._file = None
                    copied += 1
                else:
                    return ScanBatch(entries=(), seen=self.report.files, exhausted=False)
        return ScanBatch(entries=(), seen=self.report.files, exhausted=self._done)

    @staticmethod
    def _size_or_zero(raw) -> int:
        try:
            return raw.stat(follow_symlinks=False).st_size
        except OSError:
            return 0

    def _adopt(self, result: CopyResult) -> None:
        self._done = True
        # A file job that failed mid-copy is this tree's partial output too: roll back through
        # the trash before answering, then keep the failure (the caller sees reason=OS_ERROR).
        rolled, folder = self._rollback_own()
        self.result_ = CopyResult(False, destination=result.destination or self.destination,
                                  reason=result.reason, error=result.error,
                                  files=self.report.files, bytes=self.report.bytes,
                                  rolled_back=rolled or self.destination, trash_folder=folder)

    def _fail(self, error: OSError) -> None:
        self._done = True
        rolled, folder = self._rollback_own()
        self.result_ = CopyResult(False, destination=self.destination, reason=OS_ERROR,
                                  error=describe_error(error), files=self.report.files,
                                  bytes=self.report.bytes, rolled_back=rolled, trash_folder=folder)

    def _rollback_own(self):
        """Roll back this job's created entries through the trash; answer (root, folder).

        The lists are *emptied* as they are handed over — one rollback per job, no matter how
        many paths (adopt, fail, cancel-close) reach for it."""
        if self._file is not None:
            self._file.close()  # drop the temp file before the tree rollback
        if not self._created_files and not self._created_dirs:
            return None, None
        files, dirs = list(self._created_files), list(self._created_dirs)
        self._created_files.clear()
        self._created_dirs.clear()
        return self.service._rollback_created(files, dirs)

    def result(self) -> CopyResult:
        """The job's answer — the same object `close()` produces, idempotently."""
        return self.close()

    def close(self) -> CopyResult:
        """Finish once. Success reports the totals; cancel/failure roll back *this job's*
        created entries through the trash, then answer `CANCELLED`/`OS_ERROR`.

        Success demands the walk reached its *natural* end (`_finished`): a worker that
        stopped feeding hops, or a queue left outstanding at the budget cut, is a partial
        copy — and a partial copy that answered ok would be the lie §9 exists to prevent."""
        if self.result_ is not None:
            return self.result_
        if self._finished and not self._pending_files and self.report.files >= self._total_files:
            self.result_ = CopyResult(True, destination=self.destination,
                                      files=self.report.files, bytes=self.report.bytes)
            return self.result_
        self._done = True
        rolled, folder = self._rollback_own()
        if self._finished:
            # The walk *thinks* it ended, yet the measure counted files it never landed:
            # entries vanished between the measure and the list. That is an incomplete
            # copy, reported as one — never an ok that quietly dropped a file (§9).
            short = self._total_files - self.report.files
            self.result_ = CopyResult(
                False, destination=self.destination, reason=MISSING,
                error=f"{short} file(s) vanished mid-copy; the partial output was rolled back",
                files=self.report.files, bytes=self.report.bytes,
                rolled_back=rolled, trash_folder=folder,
            )
            return self.result_
        self.result_ = CopyResult(
            False, destination=self.destination, reason=CANCELLED,
            error="the copy was cancelled; its partial output was rolled back",
            files=self.report.files, bytes=self.report.bytes, cancelled=True,
            rolled_back=rolled, trash_folder=folder,
        )
        return self.result_


class _RefusedJob:
    """A refusal shaped like a job: the worker hops zero times and reports one result (§9)."""

    ok = False
    exhausted = True

    def result(self) -> CopyResult:
        return self.error_result

    def __init__(self, reason: str, error: str, *, source: Optional[Path] = None,
                 destination: Optional[Path] = None, collision: Optional[Collision] = None,
                 mode: str = "copy") -> None:
        self.mode = mode
        self.source = source
        self.reason = reason
        self.error = error
        self.destination = destination
        self.collision = collision
        self.planned_files = 0
        self.progress = CopyReport()
        self.renames = 0  # a refusal moved nothing; the count says so
        self.error_result = CopyResult(False, destination=destination, reason=reason,
                                       error=error, collision=collision)

    def next_batch(self) -> ScanBatch:
        return ScanBatch(entries=(), seen=0, exhausted=True)

    def close(self) -> CopyResult:
        return self.error_result

    def move_result(self) -> OpResult:
        return OpResult(False, reason=self.reason, error=self.error)


class _MoveJob:
    """A move is **one `os.rename`**, exactly once — and that is the entire class.

    Same-device moves are publish-by-rename; a taken destination answers `EXISTS` first (the
    service re-checks a *confirmed* identity before opening this job), so a move never silently
    replaces anything. `EXDEV` from the kernel is the cross-device **refusal** P14 records as
    policy (`architecture/14`): no copy, no delete, no partial state — the source provably
    stands, which the planted-zombie test proves by failing otherwise. `renames` counts the
    calls: tests read it instead of trusting a spy.
    """

    mode = "move"
    merge = False
    ok = True
    exhausted = True  # the work is one syscall; there is no next hop
    planned_files = 1

    def __init__(self, service: "FileService", source: Path, destination: Path) -> None:
        self.service = service
        self.source = source
        self.destination = destination
        self.renames = 0
        self.result: Optional[OpResult] = None
        self.cross_device = False

    def next_batch(self) -> ScanBatch:
        if self.result is None:
            try:
                os.rename(self.source, self.destination)
                self.renames = 1
                self.result = OpResult(True, path=self.destination)
            except OSError as error:
                if error.errno == errno.EXDEV:
                    self.cross_device = True
                    self.result = OpResult(
                        False, reason=CROSS_DEVICE,
                        error=(
                            f"{paths.shorten(self.source)} and {paths.shorten(self.destination)} "
                            "are on different filesystems — nhsd refuses to move across devices: "
                            "the safe fallback would copy, then remove the source, which is the "
                            "destructive step §9 reserves the trash to make. Nothing was changed; "
                            "copy it, then trash the original, if you mean it"
                        ),
                    )
                else:
                    self.result = OpResult(False, reason=OS_ERROR, error=describe_error(error))
        return ScanBatch(entries=(), seen=self.renames, exhausted=True)

    def close(self) -> CopyResult:
        """The move's answer in the copy's shape (one result type for the view to report)."""
        if self.result is None:
            self.next_batch()
        r = self.result
        return CopyResult(r.ok, destination=self.destination if r.ok else None,
                          reason=r.reason, error=r.error, files=1 if r.ok else 0)

    def move_result(self) -> OpResult:
        if self.result is None:
            self.next_batch()
        return self.result


# -- watching one directory (§8: `FileMonitor`, watched dirs only) --------------------


class DirectoryWatch:
    """Watches the mtime of **exactly one** directory (§5, §8, §11 P4).

    Textual's `FileMonitor` is the poller (§10: no inotify, no watchdog), and it takes a list of paths —
    which is precisely the way a "watcher" quietly becomes a tree walk. This wrapper therefore:

    * holds one path, and replaces the monitor rather than calling `add_paths`, because `add_paths` only
      ever *adds*: navigating a dozen directories would leave it stat-ing a dozen (the §8 rule "watched
      dirs only" would be technically true and practically a tree poll);
    * exposes `poll()` so a caller — or a test — can drive one check without waiting on a timer.

    What it notices is the directory's own mtime, which changes when an entry is created, removed or
    renamed. It deliberately does not notice a file's *contents* changing, and it costs one `os.stat`
    per tick either way.
    """

    def __init__(
        self,
        owner: "DOMNode",
        path: PathLike,
        callback: Callable[[], object],
        *,
        seconds: float = 1.5,
        name: str = "nhsd-watch",
    ) -> None:
        self._owner = owner
        self._callback = callback
        self._seconds = max(0.2, seconds)
        self._name = name
        self._timer = None
        self._monitor: Optional[FileMonitor] = None
        self.ticks = 0
        self.changes = 0
        self.set_path(path)

    def set_path(self, path: PathLike) -> None:
        """Watch one directory *instead of* the previous one — never in addition to it."""
        self._current = Path(str(path))
        self._monitor = FileMonitor([self._current], self._on_change)

    def rebase(self) -> None:
        """Accept the directory as it is now, without reporting the change to the callback.

        This is what the file manager does after *its own* mutation: the rename already triggered a
        refresh, and letting the watcher see the same mtime step would scan the directory a second time
        for information nobody changed (§8: no work without a change).
        """
        self.set_path(self._current)

    @property
    def path(self) -> Path:
        return self._current

    @property
    def watched(self) -> tuple[Path, ...]:
        """What the poller will actually `os.stat()` on its next tick.

        Read from `FileMonitor._paths` rather than from our own field on purpose: the §11 P4 gate is
        "watching does not poll the whole tree", and the only honest evidence is the set handed to the
        thing that does the stat-ing.
        """
        return tuple(self._monitor._paths) if self._monitor is not None else ()

    def start(self) -> None:
        """Begin polling on the owner's timer. Not started, nothing is ever stat-ed (§8)."""
        if self._timer is not None or self._monitor is None:
            return
        self._timer = self._owner.set_interval(self._seconds, self._monitor, name=self._name)

    def stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()
        self._timer = None

    @property
    def running(self) -> bool:
        return self._timer is not None

    def poll(self) -> bool:
        """One check, right now. Returns whether the directory changed since the last check."""
        if self._monitor is None:
            return False
        self.ticks += 1
        changed = self._monitor.check()
        if changed:
            self.changes += 1
            self._on_change()
        return changed

    def _on_change(self) -> None:
        self._callback()


# -- trash results -------------------------------------------------------------------

#: Why a change was refused. Each one has its own sentence in the file manager (§9: report it).
OS_ERROR = "error"
BAD_NAME = "bad-name"
EXISTS = "exists"
MISSING = "missing"
NO_MANIFEST = "no-manifest"
IN_TRASH = "in-trash"
CROSS_DEVICE = "cross-device"
NOT_EMPTY = "not-empty"


@dataclass(frozen=True)
class OpResult:
    """The outcome of `mkdir`/`rename`. Data, not an exception, so the UI can show it (§9)."""

    ok: bool
    path: Optional[Path] = None
    reason: str = ""
    error: Optional[str] = None


@dataclass(frozen=True)
class TrashEntry:
    """One item in the trash, as its manifest describes it."""

    folder: Path
    name: str
    original: str
    kind: str
    trashed_at: float

    @property
    def path(self) -> Path:
        return self.folder / self.name

    @property
    def display_when(self) -> str:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(self.trashed_at))


@dataclass(frozen=True)
class TrashResult:
    """What trashing, restoring or purging did — including the refusal, which is the point (§9)."""

    ok: bool
    path: Optional[Path] = None
    folder: Optional[Path] = None
    source: Optional[str] = None
    reason: str = ""
    error: Optional[str] = None
    item: Optional[TrashEntry] = None


@dataclass(frozen=True)
class DocumentSave:
    """What `save_document` did. A failed save says so and left the original alone — that is the
    whole point of the atomic path (§11 P6: "a failed write must not destroy the file")."""

    ok: bool
    path: Optional[Path] = None
    size: int = 0
    source: Optional[str] = None
    reason: str = ""
    error: Optional[str] = None


def valid_name(name: str) -> bool:
    """Is this a name a filesystem will accept and a human will not be fooled by? (§9 unusual names)

    `.`/`..` would escape by being appended, `/` would address a different directory, NUL cannot be
    encoded at all, and a leading/trailing space or a 4096-character blob is not worth a mystery.
    """
    if not stored_name(name):
        return False
    if name.strip() != name or len(name) > 255:
        return False
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        return False
    return True


def stored_name(name: str) -> bool:
    """The shape check only: is this one path component, and not `.`/`..`?

    Used for names that already exist on disk. `valid_name` is stricter, and belongs to *typed input*
    — a file whose real name contains a newline is unusual but perfectly real (§9), and rejecting it
    here would hide it in the trash with no way to restore it.
    """
    if not name or name in (".", ".."):
        return False
    return "/" not in name and os.sep not in name and "\x00" not in name


def _existing_mode(path: Path) -> int:
    """Permissions the saved file should end up with: the original's, or 0644 for a new one (§6).

    Read-only *directory* or unreadable file is not this helper's problem — the caller's `os.*`
    calls report the errno the kernel actually raised, which is the §9 rule (report, do not guess).
    """
    try:
        return stat_module.S_IMODE(path.stat().st_mode)
    except OSError:
        return 0o644


def _trash_folder(trash: Path, source: Path) -> Optional[Path]:
    """A unique folder per trashed item, so nothing depends on the name being free in the trash.

    None when the folder could not be made: a read-only or full data dir is a reported failure, not an
    exception on the way to the UI (§9).
    """
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    base = f"{stamp}-{len(source.name):03d}"
    candidate = trash / base
    index = 0
    while exists(candidate):
        index += 1
        candidate = trash / f"{base}-{index}"
    try:
        candidate.mkdir(parents=True, mode=paths.MODE_PRIVATE_DIR)
    except OSError as error:
        LOG.debug("trash folder %s: %s", candidate, error)
        return None
    return candidate


def _write_manifest(folder: Path, manifest: dict) -> None:
    """Write the record with §6's JSON rules; a failure here costs the origin, never the file."""
    try:
        temporary = folder / f".{TRASH_MANIFEST}.tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
            handle.write("\n")
        os.replace(temporary, folder / TRASH_MANIFEST)
    except (OSError, ValueError, TypeError) as error:  # pragma: no cover - a full disk, mostly
        LOG.debug("trash manifest %s: %s", folder, error)


def _read_manifest(folder: Path) -> Optional[TrashEntry]:
    """Read one trash record. Anything unreadable is a missing entry, not a crash (§9)."""
    try:
        with open(folder / TRASH_MANIFEST, "rb") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    original = raw.get("original")
    if not isinstance(name, str) or not isinstance(original, str) or not stored_name(name):
        return None
    when = raw.get("trashed_at")
    kind = raw.get("kind")
    return TrashEntry(
        folder=folder,
        name=name,
        original=original,
        kind=kind if kind in ("dir", "file") else "file",
        trashed_at=float(when) if isinstance(when, (int, float)) else 0.0,
    )


def _manifest_entry(folder: Path, manifest: dict) -> TrashEntry:
    return TrashEntry(
        folder=folder,
        name=str(manifest.get("name", folder.name)),
        original=str(manifest.get("original", "")),
        kind=str(manifest.get("kind", "file")),
        trashed_at=float(manifest.get("trashed_at", 0.0)),
    )


def _remove_empty_folder(folder: Path) -> None:
    """Remove the trash folder once its contents are gone. Empty-only by construction (§9)."""
    for stray in (folder / TRASH_MANIFEST,):
        try:
            stray.unlink()
        except OSError:
            pass
    try:
        os.rmdir(folder)
    except OSError:
        pass
