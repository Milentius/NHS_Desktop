"""§11 P15 — the global path index (services/search.py).

A **bounded, background, name/path-only** index over configured roots, stored as a disposable
SQLite cache under the §6 cache root. Four architectural promises shape this module:

* **the walk is P4's shape, the storage is `sqlite3`** (§10: stdlib, and used because this
  feature is exactly the "history/search demands an index" case §10 names): the build advances
  in resumable batches through the same open-iterator-and-drain discipline as `DirectoryScan`,
  so a 100,000-path tree is a few hundred worker hops — never one blocking walk, and never a
  list of the whole tree in memory (the scan accumulates a `kept` list because a *view* needs
  a listing; an index needs each row for exactly one hop, writes it, and forgets it);
* **confinement** (§9): roots are normalised and validated before anything walks them, `/` is
  never a root, the trash and nhsd's own cache — where this index lives — are never entered
  (indexing the index would be the recursion hazard §11 P15 names by hand), and symlinks are
  indexed as entries but never *descended*, which makes traversal loops unrepresentable
  rather than merely detected;
* **the cache is disposable** (§6): a missing file is an empty index, a corrupt or foreign-
  schema file is deleted-and-rebuilt by the service itself (it is nhsd's own cache file, never
  the user's data — `os.unlink` on the named files and their journals, nothing else), and an
  interrupted build leaves its root marked `building`, which the next plan re-queues instead
  of trusting as a completed index;
* **the query is bound before it is ranked** (§8): one parameterised `LIKE` subsequence scan
  against a case-folded path column, ordered through an expression index so the candidate
  ceiling stops the scan early, then `textual.fuzzy.FuzzySearch` (§10 B) scores a bounded
  candidate set in chunked hops. Content search/FTS is a recorded split, not an omission.

No SQLite connection outlives one hop: builds, deltas, queries and status reads each open a
connection, do their transaction, and close it — so no connection is ever shared between
worker threads, and no cancelled hop can leave a lock behind (§8's lifecycle rule, applied
to `sqlite3`).
"""

from __future__ import annotations

import errno
import logging
import os
import resource
import sqlite3
import stat as stat_module
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence, Union

from textual.fuzzy import FuzzySearch

from nhsd.services.files import FileService, classify_entry, describe_error, is_directory
from nhsd.settings import SearchSettings
from nhsd.util import paths
from nhsd.util.text import safe_name

LOG = logging.getLogger("nhsd.search")

PathLike = Union[str, "os.PathLike[str]", Path]

#: The schema this build understands. A file written by a *newer* or older version is treated
#: as disposable and rebuilt — the migration strategy for a cache is "rebuild, don't repair"
#: (§6), recorded here so the next schema bump is a deliberate decision, not a silent drift.
SCHEMA_VERSION = "1"

#: Roots an index may span. Each watched root costs one `os.stat` per watcher tick (§8:
#: watched dirs only); past this ceiling the overflow is refused with a warning rather than
#: quietly polling more directories than the phase promised.
MAX_SEARCH_ROOTS = 8

#: Seconds SQLite waits on a busy file before answering: a delta and a rebuild can collide;
#: serialisation is fine, an exception storm is not (§9: report, don't crash).
BUSY_TIMEOUT_SECONDS = 5.0

#: Candidates ranked per worker hop. Ranking is Python and holds the GIL, so the view yields
#: to the event loop between chunks exactly as the scan yields between `scan_batch` batches (§8).
RANK_CHUNK = 250

#: Frontier chunk for the parent-chain subtree delete: a directory delta removes its whole
#: subtree, and SQLite's parameter limit makes a chunked `IN (...)` the honest shape.
_DELETE_CHUNK = 500

# Root status values (the `roots.status` column). 'building' is what an interrupted walk
# leaves behind — which is exactly why `plan()` re-queues it instead of reading it as done.
PENDING = "pending"
BUILDING = "building"
READY = "ready"
TRUNCATED = "truncated"
MISSING = "missing"
ERROR = "error"

#: Why a configured root was refused (§6: every refusal is a warning line, never an exception).
REFUSE_RELATIVE = "relative path"
REFUSE_ROOT = "the whole filesystem is never indexed (§11 P15)"
REFUSE_UNRESOLVED = "it cannot be resolved"
REFUSE_NOTDIR = "it is not a readable directory"
REFUSE_EXCLUDED = "it is inside nhsd's cache or trash"
REFUSE_NESTED = "an outer root already covers it"
REFUSE_DUPLICATE = "duplicate root"
REFUSE_OVERFLOW = f"more than {MAX_SEARCH_ROOTS} roots (the watcher budget)"

# Meta keys (the `meta` table).
META_SCHEMA = "schema"
META_ENTRIES = "entries"
META_UPDATED = "updated"
META_BUILD_SECONDS = "build_seconds"
META_BUILD_RSS_KB = "build_rss_kb"

#: Index status values the view renders.
STATE_EMPTY = "empty"
STATE_NO_ROOTS = "no-roots"
STATE_PARTIAL = "partial"


# -- configuration: roots, validated before anything walks them ---------------------------------


@dataclass(frozen=True)
class RootRef:
    """One accepted search root: how it was written, and what the filesystem says it is.

    Both forms matter, for the two different §9 jobs: the written form is the boundary the
    walk and the stored paths live in (so `~` and an alias-mounted `$HOME` display and compare
    as the user typed them), the real form is what refuses an excluded subtree that is only
    reachable through an alias, and what deduplicates two spellings of one directory.
    """

    configured: str
    written: Path
    real: Path

    @property
    def written_str(self) -> str:
        return str(self.written)


@dataclass(frozen=True)
class RefusedRoot:
    """One rejected root entry, with the reason a notification can carry (§9)."""

    configured: str
    reason: str


@dataclass(frozen=True)
class NormalisedRoots:
    """The `search.roots` verdict: accepted roots and refused entries, as data (§5)."""

    accepted: tuple[RootRef, ...] = ()
    refused: tuple[RefusedRoot, ...] = ()

    @property
    def warnings(self) -> tuple[str, ...]:
        return tuple(
            f"search.roots: {item.configured!r} ignored — {item.reason}" for item in self.refused
        )


def _within_text(root: Path, candidate: Path) -> bool:
    """`paths.within` for absolute, normalised paths — pure text, no filesystem contact.

    `Path.is_relative_to` is component-wise, so `/home/un` is never within `/home/u`; a raw
    string prefix would be wrong here, and this is the same comparison §9 already relies on.
    """
    return paths.within(root, candidate)


def normalise_roots(
    raw: str,
    *,
    excluded: Sequence[PathLike] = (),
    max_roots: int = MAX_SEARCH_ROOTS,
) -> NormalisedRoots:
    """Validate the `search.roots` setting into walkable roots (§9, §11 P15).

    The rules, applied in this order, each refusing with a reason and never raising:

    * an empty setting means `$HOME` — so no *default* can index the whole system;
    * a relative item is invalid and ignored, exactly the §6 rule for `files.root` and the XDG
      variables: a boundary measured against whatever cwd the desktop started in is not one;
    * `/` is never a root, spelled any way (§11 P15 names it before the filesystem is asked);
    * a root that cannot be resolved or opened — a symlink loop (whose `ELOOP` `resolve`
      hands back as the *written* path, per §0 P4's measured fact, so the check that actually
      catches it is a `stat` that follows it), an unreadable component, or a plain missing
      directory — is refused; §9 treats "cannot know the path" as a refusal, not an accident;
    * a file is not a directory is not a root;
    * a root at or inside nhsd's cache directory or the trash is refused: those subtrees are
      never indexed, so such a root would be one whose every entry is skipped;
    * nested roots collapse (the outer walk covers the inner — the *outer* survives
      regardless of listing order), duplicates collapse, and past `max_roots` the remainder
      is refused — the watcher cost per root is one stat per tick and the phase promised a
      bounded number of them (§8).
    """
    text = (raw or "").strip()
    items = [item.strip() for item in text.split(":")] if text else [""]
    blocked_written = [paths.absolute(item) for item in excluded]
    blocked_real = [paths.resolve(item) or paths.absolute(item) for item in excluded]

    accepted: list[RootRef] = []
    refused: list[RefusedRoot] = []
    for item in items:
        if not text:
            shown = str(paths.home_dir())
            base = paths.absolute(paths.home_dir())
        else:
            shown = item
            if not item.startswith("/"):
                refused.append(RefusedRoot(item or "(empty entry)", REFUSE_RELATIVE))
                continue
            base = paths.absolute(item)
        if str(base) == "/":
            refused.append(RefusedRoot(shown, REFUSE_ROOT))
            continue
        real = paths.resolve(base)
        if real is None:
            refused.append(RefusedRoot(shown, REFUSE_UNRESOLVED))
            continue
        try:
            # `stat` follows links: an ELOOP loop or a dangling alias raises here even though
            # `resolve(strict=False)` returned the written path, and a *file* cannot root a
            # directory walk (§9: refuse the path the filesystem will not answer for).
            info = os.stat(base)
        except OSError:
            refused.append(RefusedRoot(shown, REFUSE_UNRESOLVED))
            continue
        if not stat_module.S_ISDIR(info.st_mode):
            refused.append(RefusedRoot(shown, REFUSE_NOTDIR))
            continue
        if any(_within_text(blocked, base) for blocked in blocked_written) or any(
            _within_text(blocked, real) for blocked in blocked_real
        ):
            refused.append(RefusedRoot(shown, REFUSE_EXCLUDED))
            continue
        if any(existing.real == real for existing in accepted):
            refused.append(RefusedRoot(shown, REFUSE_DUPLICATE))
            continue
        if len(accepted) >= max_roots:
            refused.append(RefusedRoot(shown, REFUSE_OVERFLOW))
            continue
        accepted.append(RootRef(configured=shown, written=base, real=real))

    # Nesting collapses last and order-independently: a root covered by *any* accepted
    # outer root drops, so `inner:outer` and `outer:inner` mean the same walk (§8: one
    # path indexed once, and the watcher never duplicates it either).
    minimal: list[RootRef] = []
    for candidate in accepted:
        covering = [
            other for other in accepted
            if other is not candidate and other.real != candidate.real
            and _within_text(other.real, candidate.real)
        ]
        if covering:
            refused.append(RefusedRoot(candidate.configured, REFUSE_NESTED))
        else:
            minimal.append(candidate)
    return NormalisedRoots(accepted=tuple(minimal), refused=tuple(refused))


# -- results as data (§9: filenames are untrusted input; the view renders these fields) ---------


@dataclass(frozen=True)
class SearchRow:
    """One indexed path, ready to render: `display` is sanitised, `path` is the filesystem's."""

    path: str
    name: str
    display: str
    is_dir: bool
    is_link: bool
    score: float = 0.0
    missing: bool = False

    @property
    def marker(self) -> str:
        """/ on directories, @ on links — the file manager's own type vocabulary (P4)."""
        return "/" if self.is_dir else ("@" if self.is_link else "")


@dataclass(frozen=True)
class QueryBatch:
    """One hop of a query. The final batch carries the whole ranked list (bounded by
    `search.candidates`); the view slices a page from it (§8: page, never DOM)."""

    ranked: tuple[SearchRow, ...] = ()
    total_candidates: int = 0
    capped: bool = False  # more matches existed than the candidate ceiling
    done: bool = False
    error: Optional[str] = None
    fetch_ms: float = 0.0
    rank_ms: float = 0.0


@dataclass(frozen=True)
class BuildBatch:
    """One hop of the tree walk."""

    written: int = 0  # rows handed to the database by this hop
    seen: int = 0  # entries observed across all hops
    total: int = 0  # index-wide estimate (base + written) while the walk is running
    queued: int = 0  # directories still to walk
    exhausted: bool = False
    truncated: bool = False  # the max_entries ceiling stopped the walk, not the tree
    error: Optional[str] = None


@dataclass(frozen=True)
class DeltaResult:
    """The outcome of refreshing one directory level (§8: on notification, never periodic)."""

    added: int = 0
    removed: int = 0
    removed_descendants: int = 0
    truncated: bool = False  # directory too large for the budget: delta refused, rebuild asked
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None


@dataclass(frozen=True)
class RootState:
    """One root's index state as the status line reads it."""

    path: str
    status: str
    error: str = ""
    updated_at: float = 0.0

    @property
    def usable(self) -> bool:
        return self.status in (READY, TRUNCATED)


@dataclass(frozen=True)
class IndexStatus:
    """Everything the UI may know about the index in one frozen snapshot (§5: data, not rows)."""

    state: str  # empty | building | ready | truncated | partial | missing | error | no-roots
    entries: int = 0
    max_entries: int = 0
    roots: tuple[RootState, ...] = ()
    updated_at: float = 0.0
    last_error: str = ""
    build_seconds: float = 0.0
    build_rss_kb: int = 0

    @property
    def ready(self) -> bool:
        return self.state in (READY, TRUNCATED, STATE_PARTIAL)

    @property
    def capped(self) -> bool:
        return any(root.status == TRUNCATED for root in self.roots)


@dataclass(frozen=True)
class Plan:
    """What `plan()` decided the index owes: root builds to run, roots forgotten, status."""

    builds: tuple[RootRef, ...] = ()
    forgotten: tuple[str, ...] = ()
    status: Optional[IndexStatus] = None
    warnings: tuple[str, ...] = ()

    @property
    def needs_work(self) -> bool:
        return bool(self.builds)


# -- the store: schema, recovery, one connection per hop -----------------------------------------


class SearchService:
    """The index's whole service surface. Every method is synchronous and safe off-thread:
    each opens its own SQLite connection and closes it before returning, so the view may drive
    them from worker threads (§8) without any connection ever living in two threads at once."""

    def __init__(self, settings: Optional[SearchSettings] = None, files: Optional[FileService] = None):
        self._settings = settings or SearchSettings()
        self.files = files or FileService()
        #: Ranking engine — Textual's own (§10 B). Its internal LRU is this phase's speed,
        #: not a second search implementation.
        self.fuzzy = FuzzySearch()
        self.last_status: Optional[IndexStatus] = None
        # A one-shot note from the recovery path in `_connect`: the desktop rebuilt its own
        # cache and must say so once (§6: degrade *and* report, never hide, never brick).
        self._recovery_note: str = ""

    # -- paths and configuration -----------------------------------------------------------------

    @property
    def settings(self) -> SearchSettings:
        return self._settings

    @property
    def index_path(self) -> Path:
        return paths.search_index_file()

    @property
    def index_dir(self) -> Path:
        return paths.search_index_dir()

    def cache_exclusions(self) -> tuple[Path, ...]:
        """Subtrees the walk must never enter (§11 P15: the trash, and nhsd's own cache).
        The index file lives *inside* the cache directory, so excluding the directory excludes
        the database and its transient journal files as one unit — the recursion is cut where
        it starts."""
        return (paths.user_cache_dir(), self.files.trash_dir)

    def roots(self) -> NormalisedRoots:
        """The configured roots, validated against the filesystem as it is *now* (§6: degrade)."""
        return normalise_roots(self._settings.roots, excluded=self.cache_exclusions())

    def exclusion_pairs(self) -> tuple[tuple[Path, Path], ...]:
        """(written, real) per excluded subtree — resolved once so the walk never stats (§8)."""
        return tuple(
            (paths.absolute(item), paths.resolve(item) or paths.absolute(item))
            for item in self.cache_exclusions()
        )

    def is_excluded(self, directory: Path, pairs: Optional[Sequence[tuple[Path, Path]]] = None) -> bool:
        """May the walker enter this directory? Both §9 comparisons — written vs written,
        real vs real — against every excluded subtree. Walked directories are never symlinks
        (links are stored, never descended), so the written form is honest for the walked path;
        the real form catches an exclusion reached under an alias name."""
        for blocked_written, blocked_real in pairs if pairs is not None else self.exclusion_pairs():
            if _within_text(blocked_written, directory) or _within_text(blocked_real, directory):
                return True
        return False

    # -- the connection, and the schema it guarantees ----------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        """Open (creating if absent) the cache database and guarantee its schema.

        A file that is not a database, or a schema version this build does not understand, is
        *disposable*: nhsd deletes and rebuilds its own cache file (never user data — §6's
        definition), logs one line, and hands back a fresh store. The desktop must never crash
        over its own index (§11 P15 gate 3: corrupt index → clean slate, not a stack trace).
        """
        if not paths.ensure_dir(self.index_dir, paths.MODE_PRIVATE_DIR):
            raise sqlite3.OperationalError(f"cannot create the cache directory {self.index_dir}")
        conn = None
        try:
            conn = self._open(self.index_path)
            self._ensure_schema(conn)
            return conn
        except sqlite3.DatabaseError as error:
            LOG.warning("search index unusable (%s); rebuilding from scratch", error)
            _close(conn)
            # Say so: the desktop recovers *and* reports (§6: never fail on a bad cache file,
            # never hide that it happened). The note is one call deep and surfaces through
            # `status().last_error`; the next real snapshot replaces it.
            self._recovery_note = f"index was unusable ({error}); rebuilt from scratch"
            self._discard_index_files(self.index_path)
            conn = self._open(self.index_path)
            try:
                self._ensure_schema(conn, force=True)
            except sqlite3.DatabaseError:
                _close(conn)
                raise
            return conn

    def _open(self, target: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(target, timeout=BUSY_TIMEOUT_SECONDS)
        # synchronous=NORMAL: a *process* crash loses at most the uncommitted hop, and the
        # committed ones replay clean; a power loss may lose more — of a cache that is allowed.
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute(f"PRAGMA busy_timeout={int(BUSY_TIMEOUT_SECONDS * 1000)}")
        conn.execute("PRAGMA temp_store=MEMORY")
        return conn

    def _ensure_schema(self, conn: sqlite3.Connection, force: bool = False) -> None:
        if force:
            conn.executescript(_DROP_ALL)
            conn.executescript(_SCHEMA)
            conn.execute("INSERT INTO meta(key,value) VALUES(?,?)", (META_SCHEMA, SCHEMA_VERSION))
            conn.commit()
            return
        try:
            row = conn.execute("SELECT value FROM meta WHERE key=?", (META_SCHEMA,)).fetchone()
        except sqlite3.OperationalError:
            row = None  # no tables at all: a fresh, or half-created, file
        if row is None:
            conn.executescript(_SCHEMA)
            conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (META_SCHEMA, SCHEMA_VERSION))
            conn.commit()
            return
        if str(row[0]) != SCHEMA_VERSION:
            # Older *or newer* than this build understands: the cache contract says rebuild
            # (§6), and a downgrade must never half-read a future shape into the UI.
            raise sqlite3.DatabaseError(f"index schema {row[0]!r} is not schema {SCHEMA_VERSION}")

    def _discard_index_files(self, target: Path) -> None:
        """Delete the cache index and its transient journals — nhsd's own named files (§9:
        `os.unlink` on four names, no directory removal, nothing that could reach user data)."""
        for suffix in ("", "-journal", "-wal", "-shm"):
            try:
                os.unlink(Path(str(target) + suffix))
            except OSError:
                pass  # absent, or another worker won the race: either way it is not our data

    def reset(self) -> None:
        """The public clean-slate door: drop the whole index (tests; a user who wants one)."""
        self._discard_index_files(self.index_path)

    # -- status and planning -----------------------------------------------------------------------

    def status(self) -> IndexStatus:
        """Read-only snapshot for the view (§5: frozen data, never live rows)."""
        try:
            conn = self._connect()
        except sqlite3.DatabaseError as error:
            status = IndexStatus(
                state=ERROR,
                entries=0,
                max_entries=self._settings.max_entries,
                last_error=str(error),
            )
            self.last_status = status
            return status
        try:
            entries = _meta_int(conn, META_ENTRIES)
            updated = _meta_float(conn, META_UPDATED)
            roots = self._root_states(conn)
            build_seconds = _meta_float(conn, META_BUILD_SECONDS)
            build_rss = _meta_int(conn, META_BUILD_RSS_KB)
        except sqlite3.DatabaseError as error:  # pragma: no cover - the store died between hops
            status = IndexStatus(
                state=ERROR, entries=0, max_entries=self._settings.max_entries, last_error=str(error)
            )
            self.last_status = status
            return status
        finally:
            conn.close()
        status = IndexStatus(
            state=self._state_of(roots, entries),
            entries=entries,
            max_entries=self._settings.max_entries,
            roots=roots,
            updated_at=updated,
            last_error=self._take_recovery_note(),
            build_seconds=build_seconds,
            build_rss_kb=build_rss,
        )
        self.last_status = status
        return status

    def _take_recovery_note(self) -> str:
        """The corrupt/incompatible-schema note, surfaced exactly once (§6)."""
        note = self._recovery_note
        self._recovery_note = ""
        return note

    @staticmethod
    def _root_states(conn: sqlite3.Connection) -> tuple[RootState, ...]:
        rows = conn.execute("SELECT path,status,error,updated_at FROM roots ORDER BY path").fetchall()
        return tuple(RootState(str(r[0]), str(r[1]), str(r[2]), float(r[3])) for r in rows)

    def _state_of(self, roots: Sequence[RootState], entries: int) -> str:
        """One derived word for the whole index, and it never lies about a partial tree."""
        if not roots:
            return STATE_NO_ROOTS if not self.roots().accepted else STATE_EMPTY
        statuses = {root.status for root in roots}
        if statuses & {PENDING, BUILDING}:
            return BUILDING
        if statuses == {MISSING}:
            return MISSING
        if statuses & {ERROR, MISSING}:
            return STATE_PARTIAL
        if entries == 0:
            return STATE_EMPTY
        if statuses == {TRUNCATED}:
            return TRUNCATED
        return READY

    def plan(self) -> Plan:
        """Reconcile the roots table with the configuration and say which walks are owed.

        This is the *only* place that decides work, and it happens on a worker hop boundary;
        its filesystem contact is one `stat` per root, never a tree (§8). Writes are metadata
        only: pending rows for new roots, re-queues for interrupted ones, forgetting of roots
        that left the configuration — an index row outside every configured root would be a
        rule broken, not a performance choice (§11 P15: "never index paths outside roots").
        """
        normalised = self.roots()
        warnings = list(normalised.warnings)
        accepted = normalised.accepted
        forgotten: list[str] = []
        try:
            conn = self._connect()
        except sqlite3.DatabaseError as error:
            # Even the store cannot open (a dead cache mount): the honest answer is an error
            # snapshot, never an exception into a worker (§9: report, don't crash).
            status_obj = IndexStatus(
                state=ERROR, max_entries=self._settings.max_entries, last_error=str(error)
            )
            self.last_status = status_obj
            return Plan(status=status_obj, warnings=tuple(warnings))
        try:
            known = {
                str(row[0]): str(row[1])
                for row in conn.execute("SELECT path,status FROM roots").fetchall()
            }
            with conn:
                for root in accepted:
                    current = known.get(root.written_str)
                    if current is None:
                        conn.execute(
                            "INSERT INTO roots(path,status,error,updated_at) VALUES(?,?,?,?)",
                            (root.written_str, PENDING, "", 0.0),
                        )
                    elif current != READY and current != TRUNCATED:
                        # Re-queue interrupted/error/missing/pending builds. A `building` row is
                        # an interrupted worker: its count is not a fact and its tree is not a
                        # walk that finished (§8: an interrupted job is never a completed one).
                        conn.execute(
                            "UPDATE roots SET status=?,error='',updated_at=? WHERE path=?",
                            (PENDING, time.time(), root.written_str),
                        )
                for path in sorted(known):
                    if not any(root.written_str == path for root in accepted):
                        conn.execute("DELETE FROM entries WHERE root=?", (path,))
                        conn.execute("DELETE FROM roots WHERE path=?", (path,))
                        forgotten.append(path)
                # Orphan sweep: rows carrying a `root` value no configuration knows (the empty
                # string a race could write, a spelling the roots table never grew). An index
                # row outside every configured root is a broken rule, not a stale fact —
                # delete it here so the confinement is enforced, not hoped for (§11 P15).
                configured = {root.written_str for root in accepted}
                orphans = [
                    str(row[0])
                    for row in conn.execute("SELECT DISTINCT root FROM entries")
                    if str(row[0]) not in configured
                ]
                for value in orphans:
                    conn.execute("DELETE FROM entries WHERE root=?", (value,))
                if orphans:
                    forgotten.extend(orphans)
                if forgotten:
                    total = conn.execute("SELECT count(*) FROM entries").fetchone()[0]
                    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (META_ENTRIES, str(total)))
            # Existence: one stat per root (plus the forgotten-path cleanup above, metadata).
            builds: list[RootRef] = []
            for root in accepted:
                row = conn.execute("SELECT status FROM roots WHERE path=?", (root.written_str,)).fetchone()
                if row is None:
                    continue  # refused this run (or removed above): nothing to queue
                status = str(row[0])
                exists = is_directory(root.written) or is_directory(root.real)
                if status == PENDING and not exists:
                    with conn:
                        conn.execute(
                            "UPDATE roots SET status=?,error=?,updated_at=? WHERE path=?",
                            (MISSING, "directory not found", time.time(), root.written_str),
                        )
                    warnings.append(f"search.roots: {root.written_str} not found; marked missing")
                    continue
                if status in (READY, TRUNCATED) and not exists:
                    # A root that unmounted or was renamed: its rows describe a subtree nobody
                    # configured any more. Forget them; a remount re-queues the build on plan.
                    with conn:
                        conn.execute("DELETE FROM entries WHERE root=?", (root.written_str,))
                        conn.execute(
                            "UPDATE roots SET status=?,error=?,updated_at=? WHERE path=?",
                            (MISSING, "directory not found", time.time(), root.written_str),
                        )
                    forgotten.append(root.written_str)
                    warnings.append(f"search.roots: {root.written_str} vanished; its rows were dropped")
                    continue
                if status == PENDING:
                    builds.append(root)
            total = _meta_int(conn, META_ENTRIES)
            roots_state = self._root_states(conn)
        except sqlite3.DatabaseError as error:  # pragma: no cover - the store died mid-plan
            status_obj = IndexStatus(
                state=ERROR, max_entries=self._settings.max_entries, last_error=str(error)
            )
            self.last_status = status_obj
            return Plan(status=status_obj, warnings=tuple(warnings))
        finally:
            conn.close()
        status_obj = IndexStatus(
            state=self._state_of(roots_state, total),
            entries=total,
            max_entries=self._settings.max_entries,
            roots=roots_state,
            last_error=self._take_recovery_note(),
        )
        self.last_status = status_obj
        return Plan(builds=tuple(builds), forgotten=tuple(forgotten), status=status_obj, warnings=tuple(warnings))

    # -- the build (§8: resumable, bounded, never on the loop) --------------------------------------

    def start_build(self, root: RootRef) -> Optional["IndexBuild"]:
        """Mark a root as being walked and hand back its resumable walker, or `None` when even
        the cache cannot open (the view reports and moves on; nothing raises into a worker).

        'building' is written *before* the first hop: a process that dies mid-tree leaves that
        fact in the database, and `plan()` turns it into a re-queue rather than a lie about a
        completed index.
        """
        try:
            conn = self._connect()
        except sqlite3.DatabaseError:
            return None
        try:
            with conn:
                conn.execute(
                    "INSERT INTO roots(path,status,error,updated_at) VALUES(?,?,?,?)"
                    " ON CONFLICT(path) DO UPDATE SET status=excluded.status,"
                    " error='', updated_at=excluded.updated_at",
                    (root.written_str, BUILDING, "", time.time()),
                )
            base = _meta_int(conn, META_ENTRIES)
        finally:
            conn.close()
        return IndexBuild(self, root, base=base)

    def finish_build(self, root: RootRef, build: "IndexBuild") -> IndexStatus:
        """Record one build's settled state: counts the table truth, status the honest outcome.

        The entry counts come from `SELECT count(*)` here — once per build, not per hop — so
        the meta total is exactly the table, including rows an upsert rewrote.
        """
        now = time.time()
        try:
            conn = self._connect()
        except sqlite3.DatabaseError as error:
            return IndexStatus(
                state=ERROR, max_entries=self._settings.max_entries, last_error=str(error)
            )
        try:
            with conn:
                total = conn.execute("SELECT count(*) FROM entries").fetchone()[0]
                conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (META_ENTRIES, str(total)))
                status = ERROR if build.error else (TRUNCATED if build.truncated else READY)
                conn.execute(
                    "UPDATE roots SET status=?,error=?,updated_at=? WHERE path=?",
                    (status, build.error or "", now, root.written_str),
                )
                conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (META_UPDATED, str(now)))
                conn.execute(
                    "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                    (META_BUILD_SECONDS, f"{build.seconds:.3f}"),
                )
                rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (META_BUILD_RSS_KB, str(rss)))
            roots_state = self._root_states(conn)
        except sqlite3.DatabaseError as error:
            # The walk is done; only its *bookkeeping* failed. Report that honestly (the roots
            # row keeps saying `building`, so the next plan re-queues rather than trusting it).
            return IndexStatus(
                state=ERROR,
                entries=build.total,
                max_entries=self._settings.max_entries,
                last_error=str(error),
            )
        finally:
            conn.close()
        status_obj = IndexStatus(
            state=self._state_of(roots_state, total),
            entries=total,
            max_entries=self._settings.max_entries,
            roots=roots_state,
            updated_at=now,
            build_seconds=build.seconds,
            build_rss_kb=rss,
        )
        self.last_status = status_obj
        return status_obj

    # -- the delta (§8: on notification, never a rewalk) ----------------------------------------------

    def start_delta(self, directory: PathLike) -> "DeltaWalk":
        """Begin a bounded refresh of one directory *level* (see `DeltaWalk`)."""
        return DeltaWalk(self, paths.absolute(directory))

    def apply_delta(self, directory: PathLike) -> DeltaResult:
        """Drive one whole delta in a single call — service-level callers and tests. The view
        must hop `DeltaWalk.next_batch` on threads instead (§8: even a 100k-entry watched
        root must never become one blocking call)."""
        walk = self.start_delta(directory)
        try:
            while True:
                batch = walk.next_batch(self.files.settings.scan_batch)
                if batch.done or batch.error or batch.truncated:
                    return batch.result
        finally:
            walk.close()

    def forget_path(self, target: PathLike) -> int:
        """Drop one known-gone path (and its subtree, if it was a directory) from the index.

        Used when opening a result proves the filesystem moved on since indexing: the index
        catches up to the truth on contact instead of leaving a dead row to click (§9: report,
        don't crash)."""
        target = paths.absolute(target)
        text = str(target)
        try:
            conn = self._connect()
        except sqlite3.DatabaseError:
            return 0
        try:
            row = conn.execute("SELECT is_dir FROM entries WHERE path=?", (text,)).fetchone()
            if row is None:
                return 0
            with conn:
                removed = self._delete_subtree(conn, text, bool(row[0]))
                total = conn.execute("SELECT count(*) FROM entries").fetchone()[0]
                conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (META_ENTRIES, str(total)))
            return removed
        except sqlite3.DatabaseError as error:  # pragma: no cover - the cache died
            LOG.warning("forget_path(%s) failed: %s", text, error)
            return 0
        finally:
            conn.close()

    def _delete_subtree(self, conn: sqlite3.Connection, path: str, is_dir: bool) -> int:
        """Delete one row and, if it is a directory, every descendant — by the parent chain.

        There is no filesystem recursion here and no path-prefix trick: byte-range bounds on
        `dir/ … dir0` are wrong for Unicode names (a child may begin with any character below
        `0`), so the indexed `parent` column is walked breadth-first in chunks. The work is
        bounded by the rows that actually exist, and a guard at `max_entries` keeps a bad
        shape from looping (§8). Returns every row deleted, the given path included.
        """
        deleted = conn.execute("DELETE FROM entries WHERE path=?", (path,)).rowcount or 0
        if not is_dir:
            return deleted
        frontier = [path]
        guard = self._settings.max_entries + _DELETE_CHUNK
        while frontier and deleted < guard:
            chunk = frontier[:_DELETE_CHUNK]
            frontier = frontier[_DELETE_CHUNK:]
            marks = ",".join("?" * len(chunk))
            children = conn.execute(
                f"SELECT path, is_dir FROM entries WHERE parent IN ({marks})", chunk
            ).fetchall()
            if not children:
                continue
            child_paths = [str(child[0]) for child in children]
            child_marks = ",".join("?" * len(child_paths))
            deleted += conn.execute(
                f"DELETE FROM entries WHERE path IN ({child_marks})", child_paths
            ).rowcount or 0
            frontier.extend(child_paths[i] for i, child in enumerate(children) if child[1])
        return deleted

    def check_target(self, target: PathLike) -> tuple[bool, bool]:
        """(exists, is_dir) for one stored path — the open-time truth the view acts on.

        `lstat`, never `stat`: a dangling link is a fact about the entry, and following it
        here would answer "gone" for a link whose *directory* target moved between checks."""
        resolved = paths.absolute(target)
        try:
            info = os.lstat(resolved)
        except OSError:
            return False, False
        return True, stat_module.S_ISDIR(info.st_mode)

    # -- the query (§8: bound first, ranked second, never the whole table) -----------------------------

    def query(self, text: str, *, browse: Optional[PathLike] = None) -> "QueryWalk":
        """Start a bounded, resumable query. Empty text is *no query* — never a full scan."""
        return QueryWalk(self, text, browse=browse)

    def search_sync(self, text: str, *, browse: Optional[PathLike] = None) -> QueryBatch:
        """Drive one whole query in a single call — for service-level callers and tests.
        The *view* must hop `QueryWalk.next_batch` on threads instead (§8)."""
        walk = self.query(text, browse=browse)
        batch = QueryBatch()
        try:
            while True:
                batch = walk.next_batch()
                if batch.done or batch.error:
                    return batch
        finally:
            walk.close()

    def page_of(self, rows: Sequence[SearchRow], page: int, size: Optional[int] = None) -> tuple[SearchRow, ...]:
        """Slice one page from a ranked list — clamped, deterministic, bounded (§8)."""
        limit = max(1, size or self._settings.page_rows)
        pages = max(1, (len(rows) + limit - 1) // limit)
        index = min(max(0, page), pages - 1)
        return tuple(rows[index * limit : index * limit + limit])

    # -- internals --------------------------------------------------------------------------------------

    def _root_of(self, directory: Path) -> str:
        """Which configured root owns a directory being delta'd (the `entries.root` column).

        The view only ever watches directories the service accepted, so a directory outside
        every root means the configuration moved while a watcher was live: the row is written
        with an empty root, and the *next* plan forgets rows no longer under any root — the
        confinement is enforced by the reconciliation, not by hoping the delta is never asked."""
        pairs = [(root.written, root.written_str) for root in self.roots().accepted]
        for written, text in pairs:
            if _within_text(written, directory):
                return text
        for root in self.roots().accepted:
            if _within_text(root.real, paths.resolve(directory) or directory):
                return root.written_str
        return ""


def _close(conn: Optional[sqlite3.Connection]) -> None:
    if conn is not None:
        try:
            conn.close()
        except sqlite3.Error:  # pragma: no cover - a dying connection closing itself
            pass


def _meta_int(conn: sqlite3.Connection, key: str) -> int:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    try:
        return int(row[0]) if row else 0
    except (TypeError, ValueError):
        return 0


def _meta_float(conn: sqlite3.Connection, key: str) -> float:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    try:
        return float(row[0]) if row else 0.0
    except (TypeError, ValueError):
        return 0.0


_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS roots(
  path TEXT PRIMARY KEY,
  status TEXT NOT NULL,
  error TEXT NOT NULL DEFAULT '',
  updated_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS entries(
  id INTEGER PRIMARY KEY,
  path TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  display TEXT NOT NULL,
  parent TEXT NOT NULL,
  is_dir INTEGER NOT NULL DEFAULT 0,
  is_link INTEGER NOT NULL DEFAULT 0,
  path_lc TEXT NOT NULL,
  name_lc TEXT NOT NULL,
  root TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entries_parent ON entries(parent);
CREATE INDEX IF NOT EXISTS idx_entries_name_lc ON entries(name_lc);
CREATE INDEX IF NOT EXISTS idx_entries_rank ON entries(LENGTH(path_lc), path_lc);
"""

_DROP_ALL = """
DROP TABLE IF EXISTS entries;
DROP TABLE IF EXISTS roots;
DROP TABLE IF EXISTS meta;
"""

_INSERT_OR_UPDATE = (
    "INSERT INTO entries(path,name,display,parent,is_dir,is_link,path_lc,name_lc,root)"
    " VALUES(?,?,?,?,?,?,?,?,?)"
    " ON CONFLICT(path) DO UPDATE SET name=excluded.name, display=excluded.display,"
    " parent=excluded.parent, is_dir=excluded.is_dir, is_link=excluded.is_link,"
    " path_lc=excluded.path_lc, name_lc=excluded.name_lc, root=excluded.root"
)


def encode_ok(text: str) -> bool:
    """Can this name go into SQLite as UTF-8? Names that are not valid UTF-8 arrive from
    `os.scandir` carrying lone surrogates (`surrogateescape`), and no binding can hold them.
    Such entries are skipped and counted by the walker — browsing them stays possible in the
    file manager, the app that never needed a database (§9: an awkward fact, reported as data)."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _row_for(parent: Path, raw: "os.DirEntry[str]", entry, root: str) -> Optional[tuple]:
    """Build one insert row from a `DirEntry` and its classified `FileEntry`, or `None`."""
    try:
        path = raw.path
        name = raw.name
    except OSError:  # pragma: no cover - the entry vanished between readdir and here
        return None
    if not encode_ok(name) or not encode_ok(path):
        return None
    is_dir = entry.kind.value == "dir"
    is_link = entry.kind.value == "link"
    return (
        path,
        name,
        entry.display or safe_name(name),
        str(parent),
        1 if is_dir else 0,
        1 if is_link else 0,
        path.casefold(),
        name.casefold(),
        root,
    )


# -- the walk: resumable, drained per hop, capped by the settings ------------------------------------


class IndexBuild:
    """One root's tree walk, advanced in bounded batches — P4's `DirectoryScan` shape applied
    across directories instead of within one.

    What the scan holds between hops (one open `scandir` iterator) this holds too, at most one
    per walk plus a queue of directories to come; what the scan keeps (`kept` — a view needs a
    listing afterwards) this deliberately does **not**: each row is written inside the hop that
    enumerated it and dropped, so indexing a 100,000-path tree costs one batch of rows in
    memory at a time, never one list of the whole tree (§8's unbounded-memory failure,
    designed out rather than apologised for).

    Breadth-first, name-sorted per directory: shallow paths — the ones a user actually types —
    are indexed before deep ones, so even a capped walk leaves the useful top of the tree, and
    re-walking the same tree queues the same order regardless of filesystem readdir noise.

    Symlinks are classified, stored, and never descended: one rule makes traversal loops
    unrepresentable and never crosses §9's boundary through a link. Excluded subtrees (cache,
    trash) are checked before a directory is ever queued, so no handle of theirs is opened.
    """

    def __init__(self, service: SearchService, root: RootRef, base: int = 0):
        self.service = service
        self.root = root
        self.base = max(0, base)  # index-wide rows when this build started
        self.seen = 0
        self.written = 0
        self.hops = 0
        self.dirs_walked = 0
        self.skipped_depth = 0
        self.skipped_odd = 0
        self.exhausted = False
        self.truncated = False
        self.error: Optional[str] = None
        self._started = time.monotonic()
        self._budget = max(0, service.settings.max_entries - self.base)
        self._queue: deque[tuple[Path, int]] = deque([(root.written, 0)])
        self._handle: Optional[os.DirEntry] = None
        self._iterator = None
        self._directory: Optional[Path] = None
        self._depth = 0
        self._exclusions = service.exclusion_pairs()

    # -- hop loop ---------------------------------------------------------------

    def next_batch(self, size: int) -> BuildBatch:
        """Advance the walk by up to `size` *stored rows*. Never raises: a filesystem fact is
        data on the batch, and the walk stops where it cannot sensibly continue (§9)."""
        if self.exhausted or size <= 0:
            return BuildBatch(0, self.seen, self.total, len(self._queue), True, self.truncated, self.error)
        self.hops += 1
        written = 0
        while written < size:
            if self._budget <= 0:
                # The global ceiling stopped the walk. Say "capped", never pretend the tree
                # was this small (§8: bounded, and honest about it).
                self.truncated = True
                self.exhausted = True
                self._close_handle()
                break
            if self._iterator is None and not self._open_next():
                break  # the queue is empty, or an error ended the walk
            rows, exhausted, scan_error = self._collect(size - written)
            if rows and not self._write(rows):
                break  # `_write` recorded its own error; nothing after a failed hop
            written += len(rows)
            if scan_error:
                self.error = scan_error
                self.exhausted = True
                self._close_handle()
                break
            if exhausted:
                self._close_handle()
                continue
            break  # room filled: hand control back to the event loop between hops
        return BuildBatch(written, self.seen, self.total, len(self._queue), self.exhausted, self.truncated, self.error)

    def close(self) -> None:
        """Release the open directory handle; call from a `finally`, exactly like the scan's."""
        self._close_handle()
        self.exhausted = True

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

    @property
    def seconds(self) -> float:
        return max(0.0, time.monotonic() - self._started)

    @property
    def total(self) -> int:
        """Rows in the index *as this build's hops last committed them* — base + written.
        `finish_build` replaces it with the exact `count(*)` the table itself reports."""
        return self.base + self.written

    # -- internals ----------------------------------------------------------------

    def _open_next(self) -> bool:
        while self._queue:
            directory, depth = self._queue.popleft()
            self._directory = directory
            self._depth = depth
            try:
                self._handle = os.scandir(directory)
                self._iterator = self._handle.__enter__()
                self.dirs_walked += 1
                return True
            except OSError as error:
                # A directory that vanished or cannot be read between queueing and walking is
                # an ordinary fact about a live filesystem (§9): drop it, take the next one.
                LOG.debug("index: %s: %s", directory, describe_error(error))
                self._handle = None
                self._iterator = None
                continue
        self.exhausted = True
        return False

    def _collect(self, room: int) -> tuple[list[tuple], bool, Optional[str]]:
        rows: list[tuple] = []
        subdirs: list[tuple[str, Path]] = []
        root_text = self.root.written_str
        parent = self._directory
        while len(rows) < room and self._budget > 0:
            try:
                raw = next(self._iterator)  # type: ignore[union-attr]
            except StopIteration:
                self._queue_subdirs(subdirs)
                return rows, True, None
            except OSError as error:  # pragma: no cover - the directory went away mid-iteration
                self._queue_subdirs(subdirs)
                return rows, True, describe_error(error)
            entry = classify_entry(raw)
            if entry is None:
                continue  # vanished between readdir and stat: skip it, keep walking
            self.seen += 1
            row = _row_for(parent, raw, entry, root_text)
            if row is None:
                self.skipped_odd += 1
                continue
            rows.append(row)
            self._budget -= 1
            if entry.kind.value == "dir":
                child = Path(row[0])
                if self._depth + 1 < self.service.settings.max_depth and not self.service.is_excluded(child, self._exclusions):
                    subdirs.append((entry.display, child))
                elif self._depth + 1 >= self.service.settings.max_depth:
                    self.skipped_depth += 1
        self._queue_subdirs(subdirs)
        return rows, False, None

    def _queue_subdirs(self, subdirs: list[tuple[str, Path]]) -> None:
        # Deterministic queue order inside a directory: name-sorted, so a rebuild walks the
        # same sequence whatever readdir's current hash order happens to be (tmpfs vs ext4).
        if subdirs:
            subdirs.sort()
            self._queue.extend((path, self._depth + 1) for _name, path in subdirs)

    def _write(self, rows: list[tuple]) -> bool:
        """Insert this hop's rows in one transaction.

        The meta entry count is *not* bumped per hop: upserts rewrite existing rows on an
        interrupted build's re-walk, and a running total built from `len(rows)` would count
        those twice. The exact number comes from the table itself in `finish_build`; between
        those two moments `BuildBatch.total` is the view's honest running estimate.
        """
        try:
            conn = self.service._connect()
        except sqlite3.DatabaseError as error:  # pragma: no cover - the cache died
            self.error = str(error)
            self.exhausted = True
            return False
        try:
            with conn:
                conn.executemany(_INSERT_OR_UPDATE, rows)
            self.written += len(rows)
            return True
        except sqlite3.DatabaseError as error:
            # The hop rolls back with its transaction; the walk stops and `finish_build` marks
            # the root `error`, so nothing here can ever read as a completed index (§8).
            LOG.warning("index hop write failed: %s", error)
            self.error = str(error)
            self.exhausted = True
            return False
        finally:
            _close(conn)


# -- the delta walk: one directory level, refreshed in hops -------------------------------------------


@dataclass(frozen=True)
class DeltaBatch:
    """One hop of a directory-level refresh."""

    done: bool = False
    truncated: bool = False
    error: Optional[str] = None
    result: Optional[DeltaResult] = None


class DeltaWalk:
    """Refreshes one directory *level* against the index, in bounded resumable hops (§8).

    The watcher can say only "this directory's mtime moved" (§0 P4's `FileMonitor` facts:
    one `os.stat`, max-mtime compare), so the honest delta is: enumerate this one directory
    once, diff the observed children against the stored ones, and apply the difference. When
    a stored child was a directory that vanished, its subtree goes with it — deleted through
    the indexed `parent` chain, because nothing polls *that* directory's mtime any more.

    Why hops rather than one call: a watched root may itself be a 100,000-entry directory
    (the file manager's own gate fixture), and enumerating that inside a single
    `asyncio.to_thread` call would hold the GIL through Python-level classification for
    seconds — blocking the loop while "off-thread". Stages: *stored* (read the current
    children), *observe* (drain `scandir` in batches), *apply* (inserts, deletions, and
    subtree removals in row-sized chunks). Each stage yields to the event loop between hops.

    Limits, recorded honestly:
    * a directory larger than `search.max_entries` refuses (`truncated=True`) *before* writing
      anything: deleting rows the enumeration could not see would be the silent wrong answer,
      so the caller asks the user for an explicit rebuild instead;
    * a delta that would push the index total past the ceiling refuses the same way;
    * an ENOENT directory (deleted outright) drops its stored children and their subtrees —
      that *is* the delta, and it is not an error.
    """

    def __init__(self, service: SearchService, directory: Path):
        self.service = service
        self.directory = directory
        self.parent_text = str(directory)
        self.stored: dict[str, int] = {}
        self.observed: set[str] = set()
        self.rows: list[tuple] = []
        self.root_text = ""
        self.total_now = 0
        self.error: Optional[str] = None
        self.truncated = False
        self.done = False
        self.applied: Optional[DeltaResult] = None
        self.stage = "stored"
        self._handle = None
        self._iterator = None
        self._gone: list[str] = []
        self._insert_at = 0
        self._gone_at = 0
        self._descendants = 0

    def next_batch(self, size: int) -> DeltaBatch:
        if self.done or size <= 0:
            return self._finish_batch()
        try:
            if self.stage == "stored":
                self._read_stored()
            elif self.stage == "observe":
                self._observe(size)
            elif self.stage == "apply":
                self._apply(size)
        except sqlite3.DatabaseError as error:  # pragma: no cover - the cache died mid-walk
            self.error = str(error)
            self.done = True
        return self._finish_batch()

    def close(self) -> None:
        """Release the open `scandir`; the walk stops where it stands (§8: no fd leaks)."""
        if self._handle is not None:
            try:
                self._handle.__exit__(None, None, None)
            except (OSError, AttributeError):  # pragma: no cover - closing a dead handle
                pass
        self._handle = None
        self._iterator = None
        self.done = True

    # -- stages --------------------------------------------------------------------------

    def _read_stored(self) -> None:
        conn = self.service._connect()
        try:
            self.stored = {
                str(path): int(is_dir)
                for path, is_dir in conn.execute(
                    "SELECT path, is_dir FROM entries WHERE parent=?", (self.parent_text,)
                )
            }
            self.root_text = self.service._root_of(self.directory)
            self.total_now = conn.execute("SELECT count(*) FROM entries").fetchone()[0]
        finally:
            conn.close()
        try:
            self._handle = os.scandir(self.directory)
            self._iterator = self._handle.__enter__()
        except OSError as error:
            if error.errno in (errno.ENOENT, errno.ENOTDIR):
                # The watched directory itself is gone: every stored child went with it.
                # Nothing is observed; the diff below removes exactly that, subtrees included.
                self._iterator = None
                self.stage = "apply"
                self._gone = sorted(self.stored)
                return
            self.error = describe_error(error)
            self.done = True
            return
        self.stage = "observe"

    def _observe(self, size: int) -> None:
        limit = self.service.settings.max_entries
        count = 0
        for _ in range(size):
            try:
                raw = next(self._iterator)  # type: ignore[union-attr]
            except StopIteration:
                self._close_iterator()
                self._prepare_apply()
                return
            except OSError as error:  # pragma: no cover - the directory went away mid-read
                self.error = describe_error(error)
                self._close_iterator()
                self.done = True
                return
            entry = classify_entry(raw)
            if entry is None:
                continue
            count += 1
            row = _row_for(self.directory, raw, entry, self.root_text)
            if row is None:
                continue  # a name SQLite cannot carry (§9): skipped, never a crash
            if count > limit:
                self.truncated = True
                self.done = True
                self._close_iterator()
                return
            self.observed.add(row[0])
            if row[0] not in self.stored:
                self.rows.append(row)

    def _prepare_apply(self) -> None:
        self._gone = [path for path in self.stored if path not in self.observed]
        if self.rows and self.total_now + len(self.rows) - len(self._gone) > self.service.settings.max_entries:
            # Past the ceiling the delta refuses rather than half-applying a lie about bounds.
            self.truncated = True
            self.done = True
            return
        self.stage = "apply"

    def _apply(self, size: int) -> None:
        # Deletions and insertions share one transaction per hop. A cancel between hops leaves
        # a partial delta, but every hop committed whole rows — and the *next* delta or rebuild
        # re-diffs against truth, so a half-applied refresh converges rather than corrupting.
        insert_index = getattr(self, "_insert_at", 0)
        gone_index = getattr(self, "_gone_at", 0)
        descendants = getattr(self, "_descendants", 0)
        conn = self.service._connect()
        try:
            with conn:
                if insert_index < len(self.rows):
                    chunk = self.rows[insert_index : insert_index + size]
                    conn.executemany(_INSERT_OR_UPDATE, chunk)
                    insert_index += len(chunk)
                if gone_index < len(self._gone):
                    chunk = self._gone[gone_index : gone_index + size]
                    for path in chunk:
                        descendants += self.service._delete_subtree(conn, path, bool(self.stored[path]))
                    gone_index += len(chunk)
                finished = insert_index >= len(self.rows) and gone_index >= len(self._gone)
                if finished and (self.rows or self._gone):
                    # A delta that changed nothing must not restamp the index as if it did —
                    # "updated 10 seconds ago" would be invented freshness (§8: honest state).
                    total = conn.execute("SELECT count(*) FROM entries").fetchone()[0]
                    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (META_ENTRIES, str(total)))
                    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (META_UPDATED, str(time.time())))
        finally:
            _close(conn)
        self._insert_at = insert_index
        self._gone_at = gone_index
        self._descendants = descendants
        if finished:
            self.done = True
            self.applied = DeltaResult(
                added=insert_index,
                removed=gone_index,
                removed_descendants=max(0, descendants - gone_index),
            )

    def _close_iterator(self) -> None:
        if self._handle is not None:
            try:
                self._handle.__exit__(None, None, None)
            except (OSError, AttributeError):  # pragma: no cover
                pass
        self._handle = None
        self._iterator = None

    def _finish_batch(self) -> DeltaBatch:
        if self.applied is not None:
            return DeltaBatch(done=True, result=self.applied)
        if self.truncated:
            return DeltaBatch(truncated=True, done=True, result=DeltaResult(truncated=True))
        if self.error:
            return DeltaBatch(error=self.error, done=True, result=DeltaResult(error=self.error))
        return DeltaBatch(done=False)


# -- the query: one bounded scan, then chunked fuzzy ranking ------------------------------------------


def like_pattern(text: str) -> str:
    r"""A `LIKE` pattern admitting exactly the subsequence matches `FuzzySearch` can score.

    `%a%b%c%` matches strings containing a, then b, then c — the same necessary condition
    `FuzzySearch._match` requires — so no candidate reaches ranking that cannot score, and no
    matching path is ever filtered out by the pre-check. `%`, `_` and the escape character are
    escaped *character by character before joining* (joining an already-escaped string would
    split `\%` into `\` % `%` — a wrong pattern that measured as zero matches); the pattern is
    a *bound parameter*, never concatenated SQL (§9)."""
    if not text:
        return ""
    escaped = [
        {"\\": "\\\\", "%": "\\%", "_": "\\_"}.get(ch, ch) for ch in text
    ]
    return "%" + "%".join(escaped) + "%"


class QueryWalk:
    """A resumable query: one bounded candidate fetch, then ranking in `RANK_CHUNK` hops (§8).

    The candidate SQL uses the expression index `(LENGTH(path_lc), path_lc)` and asks for
    `search.candidates + 1` rows — the extra one is the honest "there were more" flag rather
    than a silent cut. Ranking is pure Python over the fetched tuples: it never re-touches the
    disk, and the view yields between chunks the way the scan yields between batches.
    """

    def __init__(self, service: SearchService, text: str, *, browse: Optional[PathLike] = None):
        self.service = service
        stripped = (text or "").strip()
        self.query_text = stripped
        self.folded = stripped.casefold()
        self.browse = paths.absolute(browse) if browse is not None else None
        self.candidates: list[tuple[str, str, str, int, int]] = []
        self.ranked: list[SearchRow] = []
        self.total_candidates = 0
        self.capped = False
        self.done = False
        self.error: Optional[str] = None
        self.fetch_ms = 0.0
        self.rank_ms = 0.0
        self._position = 0
        self._scored: list[tuple[float, str, tuple]] = []

    def next_batch(self) -> QueryBatch:
        if self.done:
            return self._batch(done=True)
        if not self.folded and self.browse is None:
            # An empty query is *no query*: not a full-table scan, not a crash, not a lie.
            self.done = True
            return self._batch(done=True)
        if self.fetch_ms == 0.0 and not self.candidates and self._position == 0:
            return self._fetch()
        if not self.candidates:
            self.done = True
            return self._batch(done=True)
        return self._rank()

    # -- hops ------------------------------------------------------------------------

    def _fetch(self) -> QueryBatch:
        limit = self.service.settings.candidates + 1
        started = time.perf_counter()
        try:
            conn = self.service._connect()
        except sqlite3.DatabaseError as error:
            self.error = str(error)
            self.done = True
            return self._batch(done=True, error=self.error)
        try:
            if self.browse is not None and not self.folded:
                cursor = conn.execute(
                    "SELECT path,name,display,is_dir,is_link FROM entries WHERE parent=?"
                    " ORDER BY name_lc LIMIT ?",
                    (str(self.browse), limit),
                )
            elif self.browse is not None:
                pattern = like_pattern(self.folded)
                cursor = conn.execute(
                    "SELECT path,name,display,is_dir,is_link FROM entries"
                    " WHERE parent=? AND name_lc LIKE ? ESCAPE '\\'"
                    " ORDER BY LENGTH(name_lc), name_lc LIMIT ?",
                    (str(self.browse), pattern, limit),
                )
            else:
                pattern = like_pattern(self.folded)
                cursor = conn.execute(
                    "SELECT path,name,display,is_dir,is_link FROM entries"
                    " WHERE path_lc LIKE ? ESCAPE '\\'"
                    " ORDER BY LENGTH(path_lc), path_lc LIMIT ?",
                    (pattern, limit),
                )
            self.candidates = cursor.fetchall()
        except sqlite3.OperationalError as error:
            self.error = str(error)
            self.done = True
            return self._batch(done=True, error=self.error)
        finally:
            conn.close()
        self.fetch_ms = (time.perf_counter() - started) * 1000.0
        self.total_candidates = len(self.candidates)
        if self.total_candidates > self.service.settings.candidates:
            self.capped = True
            self.candidates = self.candidates[: self.service.settings.candidates]
        if not self.candidates:
            self.done = True
        return self._batch(done=self.done)

    def _rank(self) -> QueryBatch:
        started = time.perf_counter()
        chunk = self.candidates[self._position : self._position + RANK_CHUNK]
        self._position += len(chunk)
        if not self.folded:
            # Browse with no filter text: SQL already ordered the list; keep it, score 1.0,
            # and never hand `FuzzySearch` the empty query it cannot answer (measured: an
            # empty query unpacks zero offsets — the engine refuses, so we must not ask).
            for path, name, display, is_dir, is_link in chunk:
                self._scored.append((1.0, path, (name, display, is_dir, is_link)))
        else:
            fuzzy = self.service.fuzzy
            for path, name, display, is_dir, is_link in chunk:
                # Search both names and useful path components: Textual's matcher sees the
                # name first (it is the whole answer to "where is that file?"), and the full
                # path second, discounted — a path-only match cannot outrank a name match of
                # the same quality, but it can still find `projects/nhs_desktop/README.md`.
                score = fuzzy.match(self.folded, name.casefold())[0]
                if not score:
                    score = fuzzy.match(self.folded, path.casefold())[0] * 0.9
                if score:
                    self._scored.append((score, path, (name, display, is_dir, is_link)))
        if self._position >= len(self.candidates):
            # Deterministic total order: score, then the shallower path (nearer the root —
            # the one a user more often means), then the path text itself. Two runs over the
            # same index cannot disagree about a tie, so paging is not a lottery (§8).
            self._scored.sort(key=lambda row: (-row[0], len(row[1]), row[1]))
            self.ranked = [
                SearchRow(path=path, name=extra[0], display=extra[1], is_dir=bool(extra[2]), is_link=bool(extra[3]), score=score)
                for score, path, extra in self._scored
            ]
            self.rank_ms = (time.perf_counter() - started) * 1000.0
            self.done = True
            return self._batch(done=True)
        return self._batch(done=False)

    def _batch(self, *, done: bool, error: Optional[str] = None) -> QueryBatch:
        return QueryBatch(
            ranked=tuple(self.ranked) if done else (),
            total_candidates=self.total_candidates,
            capped=self.capped,
            done=done,
            error=error,
            fetch_ms=self.fetch_ms,
            rank_ms=self.rank_ms,
        )

    def close(self) -> None:
        """Abandon the walk: no OS handle is held across hops, but the promise to stop scoring
        is kept here, not by luck."""
        self.candidates = []
        self._scored = []
        self.done = True


__all__ = [
    "BUILDING",
    "BuildBatch",
    "DeltaBatch",
    "DeltaResult",
    "DeltaWalk",
    "ERROR",
    "IndexBuild",
    "IndexStatus",
    "MAX_SEARCH_ROOTS",
    "MISSING",
    "NormalisedRoots",
    "PENDING",
    "Plan",
    "QueryBatch",
    "QueryWalk",
    "READY",
    "RANK_CHUNK",
    "RefusedRoot",
    "RootRef",
    "RootState",
    "SCHEMA_VERSION",
    "STATE_EMPTY",
    "STATE_NO_ROOTS",
    "STATE_PARTIAL",
    "SearchRow",
    "SearchService",
    "TRUNCATED",
    "like_pattern",
    "normalise_roots",
]
