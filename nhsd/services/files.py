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
        """Rename in place. Both ends are checked, because a rename is a write to a *destination* (§9)."""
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
