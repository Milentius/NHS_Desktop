"""The window view (§4: wm/window.py).

A `Window` is one absolutely-positioned widget inside `WindowLayer`. It owns chrome — title bar, close
button, border, corner grip area — and converts raw mouse events into *intent*. It never decides
policy and never reads the desktop area: every interaction is posted as a Message to
`WorkspaceScreen`, which asks the `WindowManager` (§1 communication rules).
"""

from __future__ import annotations

from typing import Optional

from rich.markup import escape
from textual.containers import Container, Horizontal
from textual.widget import Widget
from textual.message import Message
from textual.widgets import Static

from nhsd.wm.geometry import content_size, in_resize_zone
from nhsd.wm.record import WindowRecord

# How close to the bottom-right corner a click must land to start a resize.
GRIP_THICKNESS = 2


class WindowLayer(Container):
    """The stacking area. `position: relative` makes window offsets local to it (verified on 8.2.8)."""

    DEFAULT_CSS = """
    WindowLayer {
        width: 1fr;
        height: 1fr;
        position: relative;
    }
    """


class TitleBar(Static):
    DEFAULT_CSS = """
    TitleBar {
        width: 1fr;
        height: 1;
    }
    """


class CloseButton(Static):
    """A plain ASCII `x`, not `×`: it has to be legible on an 8-colour terminal (§14)."""

    DEFAULT_CSS = """
    CloseButton {
        width: 3;
        height: 1;
        content-align: center middle;
        text-style: bold;
        color: $error;
    }
    CloseButton:hover {
        background: $error;
        color: $text;
    }
    """

    def __init__(self) -> None:
        super().__init__("x")


class TitleRow(Horizontal):
    """Height-pinned so the window body actually gets the remaining rows."""

    DEFAULT_CSS = """
    TitleRow {
        width: 1fr;
        height: 1;
    }
    """

    def compose(self):
        yield TitleBar()
        yield CloseButton()


class Window(Container):
    """One managed desktop window."""

    DEFAULT_CSS = """
    Window {
        position: absolute;
        width: 48;
        height: 12;
        border: round $panel;
    }
    Window.active {
        border: heavy $primary;
    }
    Window.minimised {
        display: none;
    }
    Window.offscreen {
        display: none;
    }
    Window > .window-content {
        width: 1fr;
        height: 1fr;
    }
    """

    class ActivateRequested(Message):
        """A click anywhere in the window makes it active (§4)."""

        def __init__(self, window: "Window") -> None:
            super().__init__()
            self.window = window

    class GeometryRequested(Message):
        """A drag asks for new geometry; the manager clamps it before anything is applied."""

        def __init__(self, window: "Window", x: int, y: int, cols: int, rows: int) -> None:
            super().__init__()
            self.window = window
            self.desired = (x, y, cols, rows)

    class CloseRequested(Message):
        def __init__(self, window: "Window") -> None:
            super().__init__()
            self.window = window

    def __init__(self, record: WindowRecord, content: Widget) -> None:
        super().__init__()
        self.record = record
        self._content = content
        self.can_focus = True
        # kind, anchor screen x/y, origin x/y, origin cols/rows — see _begin_drag.
        self._drag: Optional[tuple[str, int, int, int, int, int, int]] = None
        self.move_events = 0

    # -- composition ---------------------------------------------------------------

    def compose(self):
        self._content.add_class("window-content")
        yield TitleRow()
        yield self._content

    # -- view updates --------------------------------------------------------------

    def apply_geometry(self, x: int, y: int, cols: int, rows: int) -> None:
        """Push already-clamped model geometry into CSS."""
        self.record.set_geometry(x, y, cols, rows)
        self.offset = (x, y)
        self.styles.width = cols
        self.styles.height = rows
        self.refresh_title()

    def set_active(self, active: bool) -> None:
        """Active state carries three cues so it survives an 8-colour terminal: border colour,
        border weight, and the title marker."""
        self.set_class(bool(active), "active")
        self.refresh_title()

    def set_minimised(self, minimised: bool) -> None:
        self.set_class(bool(minimised), "minimised")

    def set_offscreen(self, offscreen: bool) -> None:
        """Hide a window that belongs to another workspace (P7, §4: same mechanism as minimise).

        Deliberately a class, not `display`: the minimised class may already hide this window for
        its own reason, and two CSS rules that each say `display: none` compose — the window is
        hidden while either is true, and visible only when neither is. An imperative `display`
        toggle would have to know about the other one; this never does.
        """
        self.set_class(bool(offscreen), "offscreen")

    def title_marker(self) -> str:
        """The single source for the active glyph, so the view and its tests agree."""
        return "●" if self.has_class("active") else "○"

    def refresh_title(self) -> None:
        try:
            title_bar = self.query_one(TitleBar)
        except Exception:
            return  # not composed yet; the next apply_geometry catches it up
        title_bar.update(f"{self.title_marker()} [b]{escape(self.record.title)}[/]")

    def content_area(self) -> tuple[int, int]:
        return content_size(self.record.cols, self.record.rows)

    def focus_content(self) -> bool:
        """Give the keyboard to whatever inside this window can take it. False when nothing can.

        P1 had no app that read a key from inside its window, so focusing a window meant focusing the
        `Window` itself. The file manager does (§11 P4: sorting, filtering, paging, trash), and binding
        resolution walks *up* from the focused widget — a window whose focus stops at the frame can
        never reach the bindings of its own content, which sits below it in the DOM.

        A body that cares which of its children gets the keys says so with `initial_focus()`; otherwise
        the first focusable descendant takes them, in DOM order. Bodies with nothing focusable (the
        placeholder used by the window-manager tests, About, System) fall through and the caller keeps
        focusing the frame, exactly as before.
        """
        content = self._content
        if content is None or not content.is_mounted:
            return False
        chooser = getattr(content, "initial_focus", None)
        target = chooser() if callable(chooser) else None
        if not isinstance(target, Widget) or not target.focusable:
            target = next(
                (child for child in content.walk_children() if isinstance(child, Widget) and child.focusable),
                None,
            )
        if target is None:
            return False
        target.focus(scroll_visible=False)
        return True

    # -- mouse: focus, move, resize, close ----------------------------------------

    def on_mouse_down(self, event) -> None:
        """Hit-test by **coordinates**, never by ``event.widget``.

        On a real terminal textual 8.2.8 delivers the initial ``MouseDown`` with ``widget=None``
        (measured over a pty), while ``Pilot.mouse_down`` fills it in — so a widget-identity test
        passes the suite and no drag ever starts for the user. Screen-coordinate containment
        cannot lie about either case.
        """
        self.post_message(Window.ActivateRequested(self))
        point = (event.screen_x, event.screen_y)
        region = self.region
        try:
            close_region = self.query_one(CloseButton).region
            title_region = self.query_one(TitleBar).region
        except Exception:
            return  # not composed yet
        if close_region.contains_point(point):
            self.post_message(Window.CloseRequested(self))
            return
        if title_region.contains_point(point):
            self._begin_drag("move", event)
            return
        local_x = event.screen_x - region.x
        local_y = event.screen_y - region.y
        if in_resize_zone(local_x, local_y, region.width, region.height, GRIP_THICKNESS):
            self._begin_drag("resize", event)

    def _begin_drag(self, kind: str, event) -> None:
        """Anchor on press.

        Deltas come from screen coordinates rather than ``event.delta_x``/``delta_y``: those fields
        are zero for synthesised mouse moves in textual 8.2.8 (verified), so a delta-based drag would
        pass its tests by accident and fail on a real terminal — or the reverse.
        """
        record = self.record
        self._drag = (
            kind,
            event.screen_x,
            event.screen_y,
            record.x,
            record.y,
            record.cols,
            record.rows,
        )
        self.capture_mouse(True)

    def on_mouse_move(self, event) -> None:
        if self._drag is None:
            return
        kind, anchor_x, anchor_y, origin_x, origin_y, origin_cols, origin_rows = self._drag
        dx = event.screen_x - anchor_x
        dy = event.screen_y - anchor_y
        self.move_events += 1
        if kind == "move":
            self.post_message(Window.GeometryRequested(self, origin_x + dx, origin_y + dy, origin_cols, origin_rows))
        else:
            self.post_message(Window.GeometryRequested(self, origin_x, origin_y, origin_cols + dx, origin_rows + dy))

    def on_mouse_up(self, event) -> None:
        if self._drag is not None:
            self._drag = None
            self.capture_mouse(False)
