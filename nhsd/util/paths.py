"""XDG Base Directory resolution, and the path arithmetic the file manager runs on (§2, §6, §9).

Deliberately stdlib-only: ``textual`` + ``rich`` are the only declared dependencies (§10), so path
resolution does not come from ``platformdirs``.

Per the spec, an environment variable that is set but not an absolute path (including the empty string)
is invalid and must be ignored rather than used relative to the current directory.

``confine`` is §9's filesystem-safety rule as a pure function: normalise, resolve symlinks, compare —
and never let a link that points outside the boundary through it. It answers with a verdict rather than
raising, because the caller has to *show* the refusal to the user either way.
"""

from __future__ import annotations

import os
import pwd
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

APP_NAME = "nhsd"

CONFIG_FILE_NAME = "config.json"
SESSION_FILE_NAME = "session.json"
# §7 post-P23 containment: the startup identity record for the bounded orphan reap
# (services/instance.py) — state, like the session: safe to delete, never user data.
INSTANCE_FILE_NAME = "instance.json"
# P1 installer-wizard groundwork (2026-12-09): a preset batch the wizard leaves in nhsd's OWN
# state root (§6: transient, safe to delete) and the desktop consumes exactly once at boot —
# `presets.json` is atomically renamed to `presets.applied.json` BEFORE any pair is applied,
# the outcome lands in `presets-report.json`, and an unparsable batch keeps its bytes under
# `presets.corrupt.json` (never applied, never silently dropped). installer-plan.md D7 keeps
# the *installer* out of this directory; the desktop reading its own state root is normal.
# The whole discipline lives in services/presets.py.
PRESETS_FILE_NAME = "presets.json"
PRESETS_APPLIED_FILE_NAME = "presets.applied.json"
PRESETS_REPORT_FILE_NAME = "presets-report.json"
PRESETS_CORRUPT_FILE_NAME = "presets.corrupt.json"
LOG_FILE_NAME = "nhsd.log"
TRASH_DIR_NAME = "trash"
# §11 P15: the path index is cache (§6: disposable, wiping loses nothing user-visible), so it
# lives under the cache root and is never written to the config, state, or data directories.
SEARCH_DIR_NAME = "search"
SEARCH_INDEX_FILE_NAME = "index.sqlite3"

# Directory modes from §6/§9: the state dir and cache dir hold data other users must not read.
MODE_CONFIG_DIR = 0o755
MODE_PRIVATE_DIR = 0o700

PathLike = Union[str, "os.PathLike[str]", Path]

#: Why a mutation was refused. The file manager turns each into its own sentence (§9: report, don't crash).
OUTSIDE = "outside"
SYMLINK_ESCAPE = "symlink"
UNRESOLVABLE = "unresolvable"
IS_ROOT = "root"
IS_HOME = "home"
IS_SYSTEM = "system"


def home_dir() -> Path:
    """The user's home directory, tolerating a missing or invalid ``$HOME``.

    Cron jobs and some ``ssh -t`` paths run without ``$HOME`` set (§6).
    """
    raw = os.environ.get("HOME", "")
    if raw and os.path.isabs(raw):
        return Path(raw)
    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:  # pragma: no cover - the running uid always has a passwd entry
        return Path("/")


def _user_dir(env_var: str, default_relative: str) -> Path:
    """Resolve ``$env_var`` else ``home/default_relative``, then append the app subdirectory."""
    raw = os.environ.get(env_var, "")
    base = Path(raw) if raw and os.path.isabs(raw) else home_dir() / default_relative
    return base / APP_NAME


def user_config_dir() -> Path:
    """Preferences (§6: worth keeping)."""
    return _user_dir("XDG_CONFIG_HOME", ".config")


def user_state_dir() -> Path:
    """Transient desktop state (§6: safe to delete to recover a session)."""
    return _user_dir("XDG_STATE_HOME", os.path.join(".local", "state"))


def user_cache_dir() -> Path:
    """Disposable data, including logs (§6)."""
    return _user_dir("XDG_CACHE_HOME", ".cache")


def user_data_dir() -> Path:
    """Persistent app data, e.g. the trash directory (§6)."""
    return _user_dir("XDG_DATA_HOME", os.path.join(".local", "share"))


def system_config_dirs() -> list[Path]:
    """Read-only system drop-ins: ``$XDG_CONFIG_DIRS`` (colon separated) else ``/etc/xdg``.

    Note the spec default is ``/etc/xdg/<app>``, not ``/etc/<app>``.
    """
    raw = os.environ.get("XDG_CONFIG_DIRS", "")
    candidates = [part for part in raw.split(":") if part and os.path.isabs(part)]
    if not candidates:
        candidates = ["/etc/xdg"]
    return [Path(part) / APP_NAME for part in candidates]


def config_file() -> Path:
    return user_config_dir() / CONFIG_FILE_NAME


def system_config_files() -> list[Path]:
    return [directory / CONFIG_FILE_NAME for directory in system_config_dirs()]


def session_file() -> Path:
    return user_state_dir() / SESSION_FILE_NAME


def instance_file() -> Path:
    """§7 post-P23: the private startup identity record (see services/instance.py)."""
    return user_state_dir() / INSTANCE_FILE_NAME


def presets_file() -> Path:
    """P1: the pending installer-wizard preset batch — present means "apply once, at boot"."""
    return user_state_dir() / PRESETS_FILE_NAME


def presets_applied_file() -> Path:
    """The consumed marker: the pending batch is renamed here *before* applying (consume-once)."""
    return user_state_dir() / PRESETS_APPLIED_FILE_NAME


def presets_report_file() -> Path:
    """Per-pair outcome of the last consumed batch — the summary notification names this path."""
    return user_state_dir() / PRESETS_REPORT_FILE_NAME


def presets_corrupt_file() -> Path:
    """An unparsable batch, kept whole for a human to read; never applied, never deleted."""
    return user_state_dir() / PRESETS_CORRUPT_FILE_NAME


def log_dir() -> Path:
    return user_cache_dir() / "logs"


def log_file() -> Path:
    return log_dir() / LOG_FILE_NAME


def ensure_dir(path: Path, mode: int) -> bool:
    """Create ``path`` with ``mode``, returning True on success.

    Existing permissions are left alone: re-chmod-ing a directory the user set up deliberately is not
    our business. Failures are reported to the caller as a warning rather than raised, because a bad
    cache directory must not stop the desktop from starting (§6).
    """
    try:
        if path.is_dir():
            return True
        path.mkdir(parents=True, mode=mode)
        return True
    except OSError:
        return False


def trash_dir() -> Path:
    """Where deleted files go (§6: ``~/.local/share/nhsd/trash`` — persistent, never disposable)."""
    return user_data_dir() / TRASH_DIR_NAME


def search_index_dir() -> Path:
    """§11 P15: the search index's own home inside the cache root (disposable, §6)."""
    return user_cache_dir() / SEARCH_DIR_NAME


def search_index_file() -> Path:
    """The SQLite file holding the path index — cache, never config/state/data (§6)."""
    return search_index_dir() / SEARCH_INDEX_FILE_NAME


# -- path arithmetic (§2: expanduser, confine-to-root, relative display) ----------------


def absolute(target: PathLike) -> Path:
    """``~`` expansion plus anchoring at cwd, without touching the filesystem.

    ``os.path.abspath`` does the ``..``/``.`` normalisation that ``Path`` alone will not do lazily, and
    it is the form that must be compared *before* resolution: a symlink inside the boundary whose target
    is outside it has to be caught by the difference between these two paths (§9).
    """
    text = os.fspath(target)
    if text == "~":
        return home_dir()
    if text.startswith("~/"):
        text = str(home_dir() / text[2:])
    return Path(os.path.abspath(text))


def resolve(target: PathLike) -> Path:
    """The real path, symlinks followed; ``None`` when the filesystem cannot say what it is.

    ``strict=False`` is what lets a not-yet-existing target (a new folder, a name being typed) still be
    resolved through the parts that do exist. ELOOP, a dangling mount and a directory we cannot search
    all raise ``OSError`` here, and the caller must treat that as a refusal, not an accident (§9).
    """
    try:
        return absolute(target).resolve(strict=False)
    except OSError:
        return None  # type: ignore[return-value] - the caller checks for None


def shorten(target: PathLike, home: Optional[Path] = None) -> str:
    """Collapse the home prefix to ``~`` for display (§2: relative display).

    Purely cosmetic and lossy by design: nothing may parse this text back into a path.
    """
    path = absolute(target)
    base = home_dir() if home is None else home
    try:
        relative = path.relative_to(base)
    except ValueError:
        return str(path)
    if str(relative) == ".":
        return "~"
    return f"~/{relative}"


@dataclass(frozen=True)
class Confine:
    """The verdict on one path against one boundary (§9).

    ``requested`` is the normalised but *unresolved* path, ``resolved`` is what the filesystem says it
    really is. Keeping both is the point: the difference between them is the symlink escape.
    """

    requested: Path
    resolved: Optional[Path]
    root: Path
    allowed: bool
    reason: str = ""

    def __bool__(self) -> bool:
        return self.allowed

    @property
    def detail(self) -> str:
        """A sentence fragment naming the path, safe to put in a notification (§9)."""
        shown = shorten(self.requested)
        if self.reason == SYMLINK_ESCAPE and self.resolved is not None:
            return f"{shown} is a link to {shorten(self.resolved)}, outside {shorten(self.root)}"
        if self.reason == IS_ROOT:
            return f"{shown} is the protected boundary itself"
        if self.reason == IS_HOME:
            return f"{shown} is the home directory"
        if self.reason == IS_SYSTEM:
            return f"{shown} is the root of the filesystem"
        if self.reason == UNRESOLVABLE:
            return f"{shown} cannot be resolved"
        if self.reason == OUTSIDE:
            return f"{shown} is outside {shorten(self.root)}"
        return shown


def within(root: Path, path: Path) -> bool:
    """Is ``path`` the root itself or below it? ``Path.is_relative_to`` at the call site, wrapped here
    so the comparison is one place with one test."""
    return path == root or path.is_relative_to(root)


def confine(target: PathLike, root: PathLike, *, protected: tuple[Path, ...] = ()) -> Confine:
    """May ``target`` be changed, given that only ``root`` and below is fair game? (§9)

    Three checks, in this order, because each catches what the others cannot:

    1. the *normalised* path must sit inside the boundary as written — this is what refuses ``..``
       traversal, and it is checked unresolved so a link cannot launder its way in;
    2. the *real* path must sit inside the boundary as resolved — this is what refuses a symlink that
       leaves. The two forms are compared against their own version of the root on purpose: a root that
       is itself reached through a symlink (`/home` → `/data`) must not make every entry look like an
       escape;
    3. the path must not be a protected target (the boundary itself, ``$HOME``, ``/``), because being
       inside the boundary is not the same thing as being safe to delete.
    """
    requested = absolute(target)
    root_written = absolute(root)
    root_real = resolve(root) or root_written
    if not within(root_written, requested):
        return Confine(requested, None, root_real, False, OUTSIDE)
    resolved = resolve(target)
    if resolved is None:
        return Confine(requested, None, root_real, False, UNRESOLVABLE)
    if not within(root_real, resolved):
        return Confine(requested, resolved, root_real, False, SYMLINK_ESCAPE)
    if resolved in protected:
        # Checked before the boundary rule so that a boundary widened to `/` still calls deleting the
        # root of the filesystem what it is (§9 names `/` and `$HOME` in their own words).
        reason = IS_SYSTEM if str(resolved) == "/" else IS_HOME
        return Confine(requested, resolved, root_real, False, reason)
    if resolved == root_real:
        return Confine(requested, resolved, root_real, False, IS_ROOT)
    return Confine(requested, resolved, root_real, True)
