"""Session persistence (§5: services/session.py, §6: the state directory).

The desktop's *transient* state — which windows were open, where, on which workspace, which one
was focused, plus whatever small state an application chose to hand over — lives in exactly one
JSON file under `~/.local/state/nhsd` (§6's three roots: config is preferences, state is session,
cache is disposable; deleting this file is the documented recovery for a broken session, which is
why it is *not* in the config dir).

What this service owns is the **file discipline**, not the desktop model: the shell builds the
snapshot from `WindowRecord`s and application `save_state()` results, and this module writes it
atomically (§6's rule: temp file in the same directory, fsync, `os.replace` — a crash or a power
cut mid-write can never truncate a valid session) and reads it back with the §6 never-brick rule
(a malformed or oversized file degrades to an empty session plus warnings, never an exception,
because on a headless SBC the desktop is often the only UI and the only way in).

What it deliberately does *not* do: import widgets, know the registry, serialize anything by
reflection, or store secrets. The window list is plain JSON objects with fixed scalar fields;
`app_state` is an opaque dict that only the producing application reads back. No pickle, no
arbitrary objects — the schema check on load is what keeps it that way.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from nhsd.util import paths

LOG = logging.getLogger("nhsd.session")

#: The session file is a window list plus small per-app dicts. Anything larger is not a session
#: file (§6's read-size rule, same shape as the config cap): reading it unbounded is the OOM
#: failure mode §9 names.
MAX_SESSION_BYTES = 256 * 1024

#: The schema version this service writes. A *newer* version on disk is read with a warning and
#: partially restored (forward use over forward compatibility: an older nhsd must not brick a
#: desktop the user already set up), an unversioned or differently-shaped file is treated as
#: unknown and skipped.
#:
#: §11 P20 raises 1 → 2 for one added field: `layouts`, the per-workspace arrangement. The change is
#: additive and every reader of it is optional — a version-1 file (or a version-0 one with no
#: `version` key at all) still loads, still restores every window, and warns about nothing — so this
#: bump says what the writer produces rather than gating what a reader accepts.
SCHEMA_VERSION = 2

#: Per-window fields the loader accepts and coerces; everything else in an entry is dropped.
_GEOMETRY_KEYS = ("x", "y", "cols", "rows")
_STATES = ("normal", "minimised", "maximised")

#: §11 P20: the two layout modes, spelled as the file and `shell.layout` spell them. Declared here
#: rather than imported from `wm.geometry` for the same reason `_STATES` above is: the file is
#: untrusted input and the loader validates it against *this* module's own vocabulary (§0 P7).
LAYOUT_MODES: tuple[str, ...] = ("floating", "tiled")
FLOATING = "floating"


@dataclass
class SessionWindow:
    """One restored window: what it was, where it was, and the app's own opaque state."""

    app_id: str
    workspace: int = 0
    x: int = 0
    y: int = 0
    cols: int = 0
    rows: int = 0
    state: str = "normal"
    active: bool = False
    app_state: dict = field(default_factory=dict)

    @property
    def geometry(self) -> Optional[tuple[int, int, int, int]]:
        """`(x, y, cols, rows)` when the file carried usable numbers, else None (WM decides)."""
        if self.cols <= 0 or self.rows <= 0:
            return None
        return max(0, self.x), max(0, self.y), self.cols, self.rows


@dataclass
class SessionLayout:
    """One workspace's arrangement (§11 P20): the mode, and the grid shape if it was pinned.

    `columns` is None for "the automatic shape" — the file records a deviation, never a default, the
    same way `settings.overrides_of` keeps a config file to the keys the user actually changed.
    """

    workspace: int = 0
    mode: str = FLOATING
    columns: Optional[int] = None


@dataclass
class LoadedSession:
    """Result of a load: never raises, always usable — the same contract as `LoadedConfig`."""

    workspace: int = 0
    windows: list[SessionWindow] = field(default_factory=list)
    # §11 P20: the workspaces whose arrangement differs from the default. Absent (every session
    # written before this phase) is not a warning: it means all floating, which is what they were.
    layouts: list[SessionLayout] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def had_warnings(self) -> bool:
        return bool(self.warnings)


def _int_or(value: object, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value


def _window_entry(raw: object, warnings: list[str]) -> Optional[SessionWindow]:
    """Validate one list element. Returns None (plus a warning) for anything unusable (§6)."""
    if not isinstance(raw, dict):
        warnings.append(f"session window {raw!r} is not an object; skipped")
        return None
    app_id = raw.get("app")
    if not isinstance(app_id, str) or not app_id:
        warnings.append("session window without an app id; skipped")
        return None
    state = raw.get("state", "normal")
    if state not in _STATES:
        warnings.append(f"session window {app_id}: unknown state {state!r}; using normal")
        state = "normal"
    geometry = {key: raw.get(key) for key in _GEOMETRY_KEYS}
    numbers = {key: _int_or(value, 0) for key, value in geometry.items()}
    app_state = raw.get("app_state")
    if not isinstance(app_state, dict):
        if app_state is not None:
            warnings.append(f"session window {app_id}: app_state is not an object; ignored")
        app_state = {}
    return SessionWindow(
        app_id=app_id,
        workspace=_int_or(raw.get("workspace"), 0),
        cols=numbers["cols"],
        rows=numbers["rows"],
        x=numbers["x"],
        y=numbers["y"],
        state=str(state),
        active=bool(raw.get("active")),
        app_state=app_state,
    )


def _layout_entry(raw: object, warnings: list[str]) -> Optional[SessionLayout]:
    """Validate one `layouts` element (§11 P20). Bad element → warning, and it is skipped alone.

    An unknown *mode* is not a reason to drop the entry: it degrades to `floating` with a warning,
    exactly the way an unknown window `state` does above, because "workspaces start floating" is what
    every session before this phase meant. A workspace index that is not a usable number *is* a
    reason: there is no workspace to apply the answer to.
    """
    if not isinstance(raw, dict):
        warnings.append(f"session layout {raw!r} is not an object; skipped")
        return None
    workspace = raw.get("workspace")
    if isinstance(workspace, bool) or not isinstance(workspace, int) or not 0 <= workspace < 256:
        warnings.append(f"session layout with workspace {workspace!r}; skipped")
        return None
    mode = raw.get("mode", FLOATING)
    if mode not in LAYOUT_MODES:
        warnings.append(f"session layout for workspace {workspace}: unknown mode {mode!r}; using floating")
        mode = FLOATING
    columns = raw.get("columns")
    if columns is not None:
        if isinstance(columns, bool) or not isinstance(columns, int) or columns < 1:
            warnings.append(
                f"session layout for workspace {workspace}: columns {columns!r} is not a count; "
                "using the automatic shape"
            )
            columns = None
    return SessionLayout(workspace=workspace, mode=str(mode), columns=columns)


def _layouts(raw: object, warnings: list[str]) -> list[SessionLayout]:
    """The §11 P20 field, absent-by-default: no `layouts` key is not a warning.

    A session written before P20 has no such key, and gate 5 says that file boots warning-free with
    every workspace floating. A key that is there but is not a list is garbage like any other, so it
    warns and is ignored — and a list is validated element by element, so one bad entry cannot eat
    the rest (§0 P7's rule for the window list, applied to the new field).
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        warnings.append("session 'layouts' is not a list; ignored (every workspace starts floating)")
        return []
    entries: list[SessionLayout] = []
    seen: set[int] = set()
    for element in raw:
        layout = _layout_entry(element, warnings)
        if layout is None or layout.workspace in seen:
            continue
        seen.add(layout.workspace)
        entries.append(layout)
    return entries


class SessionService:
    """Read and write `session.json` (§5's row: sync on exit, cheap files, JSON in the state dir)."""

    def __init__(self, session_path: Optional[Path] = None) -> None:
        self._path = Path(session_path) if session_path else paths.session_file()

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> LoadedSession:
        """Parse the session file. Missing/bad/unreadable ⇒ an empty session plus warnings.

        This is the §6 rule applied to desktop state: a stray comma must never prevent a boot.
        The warnings are data; the shell decides how to show them (notification service).
        """
        warnings: list[str] = []
        try:
            size = self._path.stat().st_size
        except OSError:
            # Not there (first boot, or the user deleted it to recover) — not a problem.
            return LoadedSession(warnings=[])
        if size > MAX_SESSION_BYTES:
            warnings.append(
                f"{self._path}: {size} bytes exceeds the {MAX_SESSION_BYTES} byte limit — ignored"
            )
            LOG.warning("session: %s", warnings[-1])
            return LoadedSession(warnings=warnings)
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            warnings.append(f"{self._path}: not valid UTF-8 — starting with an empty desktop")
        except json.JSONDecodeError as error:
            warnings.append(
                f"{self._path}: invalid JSON at line {error.lineno} column {error.colno} "
                f"({error.msg}) — starting with an empty desktop"
            )
        except OSError as error:
            warnings.append(f"{self._path}: cannot read ({error.strerror}) — empty desktop")
        else:
            if not isinstance(raw, dict):
                warnings.append(
                    f"{self._path}: expected a JSON object, got {type(raw).__name__} — ignored"
                )
            else:
                return self._from_object(raw, warnings)
        LOG.warning("session: %s", warnings[-1])
        return LoadedSession(warnings=warnings)

    def _from_object(self, raw: dict, warnings: list[str]) -> LoadedSession:
        version = _int_or(raw.get("version"), 0)
        if version > SCHEMA_VERSION:
            warnings.append(
                f"session file version {version} is newer than {SCHEMA_VERSION}; restoring what I read"
            )
        windows_raw = raw.get("windows")
        windows: list[SessionWindow] = []
        if windows_raw is not None and not isinstance(windows_raw, list):
            warnings.append("session 'windows' is not a list; ignored")
        elif isinstance(windows_raw, list):
            for element in windows_raw:
                window = _window_entry(element, warnings)
                if window is not None:
                    windows.append(window)
        else:
            warnings.append("session file has no windows to restore")
        layouts = _layouts(raw.get("layouts"), warnings)
        for warning in warnings:
            LOG.warning("session: %s", warning)
        return LoadedSession(
            workspace=max(0, _int_or(raw.get("workspace"), 0)),
            windows=windows,
            layouts=layouts,
            warnings=warnings,
        )

    def save(self, state: dict) -> bool:
        """Write the snapshot atomically (§6: temp + fsync + `os.replace`, never truncate).

        The existing file is only ever *replaced*, once the new bytes are safely on disk; a failed
        write leaves the previous valid session exactly where it was. Mode 0600 (§9: the file names
        the user's paths and, where an app chose to keep it, buffer text — it is user data).
        """
        directory = self._path.parent
        if not paths.ensure_dir(directory, paths.MODE_PRIVATE_DIR):
            LOG.warning("session: cannot create %s — not saved", directory)
            return False
        try:
            text = json.dumps(
                state, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
            )
            handle = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=directory,
                prefix=".session-", suffix=".json", delete=False,
            )
            try:
                with handle:
                    handle.write(text + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(handle.name, 0o600)
                os.replace(handle.name, self._path)
            except BaseException:
                # Never leave a half-written temp file behind for the next boot to wonder about.
                try:
                    os.unlink(handle.name)
                except OSError:
                    pass
                raise
        except (OSError, TypeError, ValueError) as error:
            # ValueError covers the json serializer refusing NaN/Infinity and anything
            # non-JSON-serializable — a broken snapshot is a warning, not a crash (§6).
            LOG.warning("session: cannot save (%s)", error)
            return False
        return True
