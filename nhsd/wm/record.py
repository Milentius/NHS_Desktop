"""The window model: state only, no widgets, no policy (§4 separation).

Geometry numbers here are raw. Clamping against the desktop area is the window manager's job, because
only the manager knows the usable area.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Optional

from nhsd.wm.geometry import DEFAULT_SIZE, MINIMUM_SIZE, content_size

if TYPE_CHECKING:  # pragma: no cover - typing only, keeps the model import-light
    from textual.widget import Widget
    from nhsd.wm.window import Window


class WindowState(str, Enum):
    NORMAL = "normal"
    MINIMISED = "minimised"
    MAXIMISED = "maximised"


@dataclass
class WindowRecord:
    """Everything the desktop needs to know about one window between frames."""

    id: str
    title: str
    x: int = 0
    y: int = 0
    cols: int = DEFAULT_SIZE[0]
    rows: int = DEFAULT_SIZE[1]
    min_cols: int = MINIMUM_SIZE[0]
    min_rows: int = MINIMUM_SIZE[1]
    state: WindowState = WindowState.NORMAL
    widget: Optional["Window"] = None
    content: Optional["Widget"] = None
    # Which workspace this window lives on (§4: `workspace: int` on the record, and the record — not
    # the mount — is the authority). P7 mounts only the current workspace's windows; a window parked
    # on another workspace keeps this field, its geometry, its state and its widget reference.
    workspace: int = 0
    # Which registered app owns this window (`AppSpec.id`), or None for a window that is not an app —
    # a launched command's output. §3's singleton semantics and P7's session file both key off this
    # instead of off a widget, because a minimised or unmounted app still has to be findable.
    app_id: Optional[str] = None
    # Geometry to return to when leaving MAXIMISED. Only maximise uses it, which is why it is
    # ``None`` in every other state rather than a general undo stack.
    restore_geometry: Optional[tuple[int, int, int, int]] = field(default=None, repr=False)
    # §11 P20: geometry to return to when the window's workspace leaves TILED — the field the tiler
    # writes the moment it first moves the window, and nothing else. The same single-purpose cache as
    # `restore_geometry` above (that one belongs to maximise, this one to the layout mode), which is
    # what makes tiled→floating an exact restoration rather than a fresh cascade. ``None`` in floating
    # mode, where there is nothing to come back from.
    floating_geometry: Optional[tuple[int, int, int, int]] = field(default=None, repr=False)
    # TASKMAN-1 (§4 model change, owner ruling 2027-01-01): the wall-clock second this window opened,
    # written once by `WindowManager.open` where the record is constructed. It exists because the task
    # manager has to answer "running since when?" and nothing in the model recorded it (recon E: the
    # only other `started_at` is `Launch.started_at`, which is per *subprocess*, and NHSD apps are
    # in-process widgets). Purely additive: the default is ``None`` — "no opening was recorded", which
    # is the honest state of a bare model instance and of every record built before this field — and it
    # costs no polling, because a timestamp written at open is read, never sampled.
    opened_at: Optional[float] = None

    @property
    def geometry(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.cols, self.rows

    @property
    def is_visible(self) -> bool:
        """Minimised windows stay mounted (§4) — they are merely not shown."""
        return self.state is not WindowState.MINIMISED

    @property
    def content_size(self) -> tuple[int, int]:
        return content_size(self.cols, self.rows)

    def set_geometry(self, x: int, y: int, cols: int, rows: int) -> None:
        """Store a geometry the caller has already validated."""
        self.x, self.y, self.cols, self.rows = x, y, cols, rows

    def minimise(self) -> bool:
        if self.state is WindowState.MINIMISED:
            return False
        self.state = WindowState.MINIMISED
        return True

    def maximise(self, area_cols: int, area_rows: int) -> bool:
        if self.state is WindowState.MAXIMISED:
            return False
        if self.state is WindowState.MINIMISED:
            self.state = WindowState.NORMAL
        self.restore_geometry = self.geometry
        self.x = self.y = 0
        self.cols, self.rows = area_cols, area_rows
        self.state = WindowState.MAXIMISED
        return True

    def restore(self) -> bool:
        """Come back from MINIMISED or MAXIMISED to NORMAL."""
        if self.state is WindowState.NORMAL:
            return False
        if self.state is WindowState.MAXIMISED and self.restore_geometry is not None:
            self.set_geometry(*self.restore_geometry)
            self.restore_geometry = None
        self.state = WindowState.NORMAL
        return True
