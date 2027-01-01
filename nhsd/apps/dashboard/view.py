"""The task manager window (§11 P19's app, repurposed by owner ruling 2027-01-01, chunk TASKMAN-1).

Two surfaces, two data sources, and neither of them this window polls:

* **The machine-stats strip** — `up`/`load`/`mem` as `MetricTile`s, reading the desktop's *existing*
  `SystemService` snapshot through the existing `system_changed` signal. This half is P19's, unchanged
  in hand and in lifecycle (subscribe on mount, unsubscribe on unmount, diff before every write), and
  it is what keeps `widgets/metric.py`'s two-consumer rule true **on merit** rather than on a token
  import (ruling 1: the `TYPE_CHECKING` dodge the recon identified is forbidden here).
* **The window list** — one row per OPEN APP WINDOW, enumerated from the window manager and joined
  through `WindowRecord.app_id` → `AppSpec` for identity (ruling 2). Its only update input is the
  manager's existing `windows_changed` signal. No new interval, timer, worker, thread, subprocess or
  service exists anywhere in this package (`tests/test_architecture.py`'s `ACQUISITION_CALLS` pin
  applies to this file unchanged, and `nhsd.services.system` stays the only service it names).

What a row shows is IDENTITY and STATE only — the app's glyph, the window's title, the state *word*,
the workspace number and the focused marker. Never geometry, never colour-only, never a number the
desktop does not have: per-app CPU, RAM and child-process counts are not sampled anywhere in NHSD
(recon E), so they are simply absent rather than estimated, and the P19 rule stands over everything
shown here — a value that is not there prints `?`, never a fabricated zero.

Interaction (rulings 3+4: *"the ui is not swapping randomly on the user, they have to initiate it"*):
a plain click or **enter** on a row toggles an inline detail `Section` under it, read at expand time;
`ctrl`+click (or **f** on the selected row) focuses that window. Every one of those doors also has a
keyboard route, so nothing here is mouse-only (§7), and the rows consume their own mouse presses so a
click inside this window never raises this window (recon C.1).

Data policy, stated exactly: `windows_changed` does **not** fire on a drag or a resize
(`apply_desired` publishes nothing — recon B.3, and ruling 4 leaves it that way), so geometry shown in
an open detail can be stale until the next focusing, closing, opening or title event. That staleness
is ACCEPTED by ruling; what is not accepted is a silent lie, so the detail reads the record at expand
time and the row never shows geometry at all.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Callable, Optional

from rich.markup import escape
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Collapsible, Static

from nhsd.services.system import SystemSnapshot
from nhsd.util.i18n import _
from nhsd.util.text import fit, human_bytes, strip_control
from nhsd.widgets.metric import MetricTile, format_uptime

if TYPE_CHECKING:  # pragma: no cover - typing only, keeps the app layer import-light
    from nhsd.apps import AppSpec
    from nhsd.services.system import SystemService
    from nhsd.shell.context import DesktopContext
    from nhsd.wm.record import WindowRecord
    from nhsd.wm.manager import WindowManager


# -- the stats strip (ruling 1) -------------------------------------------------------------

#: The strip's declaration: `(label, source-key)` in display order, in the order ruling 1 named —
#: uptime, load, memory. Compiled-in data, not a scripting surface (§11 P19's rule, kept verbatim);
#: adding a stat is one tuple entry plus one reader, both in this file.
STRIP: tuple[tuple[str, str], ...] = (
    (_("up"), "uptime"),
    (_("load"), "load"),
    (_("mem"), "memory"),
)


def _uptime_value(snapshot: SystemSnapshot) -> str:
    return format_uptime(snapshot.uptime_seconds)


def _load_value(snapshot: SystemSnapshot) -> str:
    if snapshot.load is None:
        return "?"
    # The 1-minute average carries the tile: the triple needs 20 columns and the cell is ~14 at the
    # minimum window width. Full triple stays in the System app — P19's documented width limit, kept.
    return f"{snapshot.load[0]:.2f}"


def _memory_value(snapshot: SystemSnapshot) -> str:
    if snapshot.memory_available is None or snapshot.memory_total is None:
        return "?"
    return f"{human_bytes(snapshot.memory_available)}/{human_bytes(snapshot.memory_total)}"


#: source-key → reader: a pure `(SystemSnapshot) -> value text`. A missing value is `?`, never a
#: fabricated zero (§11 P2's convention, preserved through P19 and through this repurpose).
_READERS: dict[str, Callable[[SystemSnapshot], str]] = {
    "uptime": _uptime_value,
    "load": _load_value,
    "memory": _memory_value,
}


def tile_value(key: str, snapshot: Optional[SystemSnapshot]) -> str:
    """The value one `(label, source-key)` tile shows for one cached snapshot.

    Module-level and pure (`snapshot in, text out`), so the mapping is asserted without a mounted
    widget — the reason P19 kept `format_metrics` a free function, and the reason the hostile-input
    escape tests never needed a screen.
    """
    if snapshot is None:
        return "?"
    return _READERS[key](snapshot)


# -- the window rows (ruling 2) -------------------------------------------------------------

#: The `Section` fold marks, copied with the class: the frame's state is a GLYPH, not a colour (§14:
#: every state carries a non-colour cue, so a monochrome terminal reads ► and ▼ the same as a colour
#: one). Textual's own defaults are `▶`/`▼`; bashrc's `►` is the lighter mark BM4 shipped and this is
#: BM4's copy (ruling 6b), so the mark travels with it.
FOLD_CLOSED = "►"
FOLD_OPEN = "▼"

#: Row markers, all of them characters rather than colours (the taskbar's `WindowButton` convention,
#: `shell/taskbar.py:78-88`: "Marker character carries state so it reads without colour").
SELECTED_MARK = ">"     # this row holds the keyboard's selection
UNSELECTED_MARK = " "
FOCUSED_MARK = "●"      # this window is the active one on its workspace
UNFOCUSED_MARK = "○"

#: The one app-local key that focuses a *named* window. Recon C.3 enumerated every keyboard door over
#: windows and found none that focuses by identity — `tab`/`shift+tab` only cycle — so this chunk adds
#: exactly one, app-local, resolved inside this window's own binding tree (BM2's recorded finding: the
#: shell layer binds no f-keys and every nhsd f-key is app-local). Checked against the desktop's own
#: chords first (`shell/actions.py` GLOBAL: `tab`, `shift+tab`, `ctrl+w`, `ctrl+n`, `ctrl+r`,
#: `ctrl+delete`, `ctrl+pageup`/`ctrl+pagedown`, the six `ctrl+shift`+navigation tiling chords,
#: `ctrl+t`, `question_mark`; `nhsd/app.py`: `q`/`ctrl+q`) — `f` is in none of them, so there is no
#: desktop-level collision, and it is not a `keys.map` remappable either (that table indexes GLOBAL).
FOCUS_KEY = "f"

#: Columns a row spends on everything except the title: the selection mark, `glyph + space`, the two
#: spaces before the state word, the longest state word (`minimised`, §4's three states), the two
#: spaces before the workspace, `wsN` (workspace count is bounded 1–4 by `shell.workspaces`, so N is
#: one digit) and the focus marker. Pinned equal to the real rendered line by
#: `tests/test_dashboard.py::test_the_row_budget_matches_the_rendered_line`, because a row whose state
#: fell off the right edge would be a silent lie about the desktop.
ROW_FIXED_COLS = 21

#: The narrowest a row's line ever gets, used before the first layout pass (when a widget has no box
#: to measure). It is the size audit's own floor arithmetic, not an assumption: the minimum window is
#: 32 columns (`wm/geometry.MINIMUM_SIZE`, §14 confirmed 2), the frame's border costs 2 → content 30,
#: this view's `padding: 0 1` costs 2 → 28, and the scroll's reserved gutter costs 2 —
#: `32 - 2 - 2 - 2 = 26`. `tests/test_dashboard.py` re-measures it against a live window clamped to its
#: floor (BM4-FIX's `CHANGES_MIN_COLS` pattern: the constant and the CSS must not drift).
MIN_ROW_COLS = 26

#: The title is never squeezed below this many columns; below that the line clips inside its own
#: height-1 row (P19's documented behaviour: "clipped, never reflowed, which is what keeps the row
#: layout valid") rather than pushing the state word off-screen.
ROW_TITLE_MIN_COLS = 4

#: What a row prints for an identity the registry cannot answer. `?`, never a guess (the strip's own
#: rule, applied to the join's output: `app_id` can name an app a later version removed).
UNKNOWN = "?"


def row_line(
    record: "WindowRecord",
    app_spec: Optional["AppSpec"],
    *,
    selected: bool,
    focused: bool,
    cols: int = MIN_ROW_COLS,
) -> str:
    """One row's whole displayed line: identity, then state. Pure, so it is testable without a screen.

    The title is `WindowRecord.title` — the live title the window manager owns (§4: the record is the
    authority, and `set_title` may have moved it on from the spec's). Everything else in the identity
    half comes from the `app_id` → `AppSpec` join: the expanded glyph, the form `registry.palette_label`
    uses for the same pair. The state half is three facts and no colour: the state *word*, the
    workspace number (1-based, the taskbar switcher's numbering) and the focused marker.

    §9 discipline on the title, because a title is *data*: an OSC title from a child program is
    control-stripped and markup-escaped before it reaches the screen, exactly as P19 escaped the disk
    mount name it was reading from the kernel.
    """
    glyph = app_spec.glyphs[1] if app_spec is not None else UNKNOWN
    state = record.state.value
    head = f"{SELECTED_MARK if selected else UNSELECTED_MARK}{glyph} "
    tail = f"  {state}  ws{record.workspace + 1} {FOCUSED_MARK if focused else UNFOCUSED_MARK}"
    budget = max(ROW_TITLE_MIN_COLS, cols - len(head) - len(tail))
    title = escape(fit(strip_control(record.title), budget))
    return f"{head}{title}{tail}"


def detail_lines(
    record: "WindowRecord", app_spec: Optional["AppSpec"], *, now: Optional[float] = None
) -> str:
    """The inline detail's text: geometry, state, workspace, running-since, and the app's category.

    Read at expand time (ruling 4) — never sampled on a schedule. `now` is a parameter for the same
    reason P19 made `tile_value` a free function: the arithmetic must be assertable against a fixed
    clock instead of the box's wall time.

    Running-since prints `?` when the record carries no open timestamp (`WindowRecord.opened_at` is
    `None` for any record built before this field existed), and the elapsed half uses the shared
    `format_uptime`, so the strip's `up` tile and this line say the same words for the same duration.
    """
    x, y, cols, rows = record.geometry
    clock = (
        "?"
        if record.opened_at is None
        else time.strftime("%H:%M:%S", time.localtime(record.opened_at))
    )
    elapsed = (
        "?"
        if record.opened_at is None
        else format_uptime(max(0.0, (now if now is not None else time.time()) - record.opened_at))
    )
    return "\n".join(
        (
            f"{_('geometry')}  x={x} y={y}  {cols}x{rows}",
            f"{_('state')}  {record.state.value}",
            f"{_('workspace')}  ws{record.workspace + 1}",
            f"{_('running')}  {clock} ({elapsed})",
            f"{_('kind')}  {app_spec.category if app_spec is not None else UNKNOWN}",
        )
    )


def _press_is_on_the_grip(widget: Static, event) -> bool:
    """Is this press inside the frame's own resize grip? Those rows do NOT consume.

    §4 gives a window's bottom-right corner to the WM's resize drag, and `Window.on_mouse_down`
    hit-tests it by screen coordinates. Consumption here is scoped to this app's widgets precisely so
    that promise survives; a corner press that reached the frame still resizes this window, and a
    press anywhere else in the body never raises it. The WM imports are local, the way every app view
    reaches `nhsd.wm` ("the apps layer must not import the WM at scale").
    """
    from nhsd.wm.geometry import in_resize_zone
    from nhsd.wm.window import GRIP_THICKNESS, Window

    window = next((node for node in widget.ancestors if isinstance(node, Window)), None)
    if window is None:
        return False
    region = window.region
    return in_resize_zone(
        event.screen_x - region.x,
        event.screen_y - region.y,
        region.width,
        region.height,
        GRIP_THICKNESS,
    )


#: The four doors of the list, declared ONCE and answered by two owners. `TaskRow` answers them for the
#: window under the cursor (its own bindings must be on the row: `ScrollableContainer` binds `up`/`down`
#: to `scroll_up`/`scroll_down` at `textual/containers.py:49-50`, and the scroll sits between a row and
#: the view in the binding chain, so a view-level arrow would lose). `DashboardView` answers them for the
#: SELECTED row, and — the reason it must declare them too — the Help app's "This window" tab reads
#: `actions.binding_lines(type(view))` (`apps/help/view.py:220`), so a key the view does not declare is a
#: key nobody documents, and BM2's rule is that the sheet may never advertise a chord the window does not
#: answer. One tuple, two `BINDINGS` lists, no way for them to drift.
ROW_KEYS: tuple[tuple[str, str, str], ...] = (
    ("up", "select_previous", _("Previous row")),
    ("down", "select_next", _("Next row")),
    ("enter", "toggle_row", _("Details")),
    (FOCUS_KEY, "focus_row", _("Focus window")),
)


class Section(Collapsible):
    """One inline detail frame: a ►/▼ title row over its own contents.

    COPIED app-locally from `nhsd/apps/bashrc/view.py:332-377` by owner ruling 6b (rule-of-three:
    promotion to `widgets/` is DEFERRED, and BM4's copy is the precedent that governs a second
    consumer — `architecture/README.md:231` records BM4 declining to extract a shared module for two
    call sites, and `:228` records that importing from `widgets/` would not have breached §2 either).
    Importing bashrc's class instead would breach §2 outright: no app package imports another app.

    Every BM4-FIX finding is kept intact, and each of them is load-bearing:

    * `border: none !important` — `Collapsible` ships `border-top: hkey $background`
      (`_collapsible.py:111`) AND `&:ansi { border-top: hkey ansi_blue; }` (`:123`). A plain
      `border: none` outranks only the first: a pseudo-class beats a type selector outright, so
      weight, not order, is the only durable answer (BM1a's `Button:ansi` finding, BM4-FIX's D2
      measurement — deleting `!important` fails 8 legs, all of them at the 8-colour tier, which is
      the tier `$TERM=xterm` gives and the only tier where the defect was ever visible). `hkey`
      draws U+2594 ▔ **and charges a layout row**, which is why the proof is a row count too.
    * `margin-top: 1` with `Section:first-child { margin-top: 0; }` — the deliberate, even separation
      between frames, costing no colour, no token and no theme branch, and none at the top of the
      scroll.
    * `padding: 0` kills the stock `padding-left: 1` (`:113`) and `padding-bottom: 1` (`:112`);
      `Section > Contents { height: auto; padding: 0 0 0 1; }` kills the stock `padding: 1 0 0 3`
      (`:170`) and, with it, the blank row above every body.
    * `height: auto` restates `Collapsible`'s own default because containers ship `height: 1fr` and a
      child that says nothing absorbs the column's slack (BM4-FIX D1).
    """

    DEFAULT_CSS = """
    Section {
        height: auto;
        padding: 0;
        border: none !important;
        margin-top: 1;
    }
    Section:first-child {
        margin-top: 0;
    }
    Section > Contents {
        height: auto;
        padding: 0 0 0 1;
    }
    """

    def __init__(self, *children, title: str, id: str, collapsed: bool = False) -> None:
        super().__init__(
            *children, title=title, id=id, collapsed=collapsed,
            collapsed_symbol=FOLD_CLOSED, expanded_symbol=FOLD_OPEN,
        )


class TaskRow(Static, can_focus=True):
    """One open window: identity and state on one line, and the doors that act on it.

    The row is presentation; it decides nothing. Every interaction posts a message up to the view,
    which owns the window manager hand (§1 rule 3: the widget reports, the owner acts — the taskbar's
    `WindowButton` and the BashRC menu bar both work this way).

    **It consumes its own mouse events**, which is the troll fix ruling 4 asked for: 8.2.8 delivers the
    press to the deepest widget first and `Window.on_mouse_down` posts `Window.ActivateRequested`
    regardless of modifiers, *before* any row action runs (recon C.1 measured the order). Stopping the
    press here is what keeps a click inside the task manager from raising the task manager's own
    window, and it is scoped to this app's widgets: `Window.on_mouse_down` and the shell's routing are
    untouched, so §4's "a click anywhere in a Window calls `wm.focus`" still holds for every other
    window on the desktop. The one exception is the frame's resize grip, deliberately not consumed
    (see `_press_is_on_the_grip`).

    The action is taken on **`MouseUp`**, not on `Click`: on the real wire Textual synthesises the
    `Click` from the `MouseUp` (`app.py:4110`, `events.py:692` copy its `ctrl`), and `Pilot.click`
    fakes the `Click` and bypasses that path entirely (recon C.2, harness caveat 5). Acting on the
    release means the modifier the handler reads is the one the SGR packet carried.
    """

    DEFAULT_CSS = """
    TaskRow {
        width: 1fr;
        height: auto;
        text-wrap: nowrap;
    }
    TaskRow:hover {
        background: $boost;
    }
    """

    class Toggled(Message):
        """A plain click, or **enter** on this row: show or hide its detail."""

        def __init__(self, record_id: str) -> None:
            super().__init__()
            self.record_id = record_id

    class FocusRequested(Message):
        """`ctrl`+click, or **f** on this row: focus the window it names.

        FUTURE ROW ACTIONS LIVE HERE, and one ruling governs them: an **Exit** must post
        `Window.CloseRequested` (the message `wm/window.py:154` defines, handled at
        `shell/workspace.py:1105-1108` and therefore routed through `WorkspaceScreen.close_window`,
        "the one way a window is closed") — **never** a raw `wm.close()`, which bypasses the body's
        `close_requested()` dirty-buffer guard (recon B.4). Exit and Kill are DEFERRED by the owner
        (ruling: no Exit/Kill buttons in v1; kill waits on the launcher-race decision), so no such
        action is built or promised in this chunk.
        """

        def __init__(self, record_id: str) -> None:
            super().__init__()
            self.record_id = record_id

    class MoveRequested(Message):
        """**up**/**down**: the view owns the selection, because it owns the row order."""

        def __init__(self, delta: int) -> None:
            super().__init__()
            self.delta = delta

    BINDINGS = [Binding(key, action, label, show=False) for key, action, label in ROW_KEYS]

    def __init__(self, record_id: str, line: str, *, id: Optional[str] = None) -> None:
        super().__init__(line, id=id)
        self.record_id = record_id
        self.line = line
        self.writes = 0

    def sync(self, line: str) -> bool:
        """Show a new line; True (and exactly one DOM write) only when the text moved (§8)."""
        if line == self.line:
            return False
        self.line = line
        self.writes += 1
        self.update(line)
        return True

    # -- mouse: consume, then report -------------------------------------------------------

    def on_mouse_down(self, event) -> None:
        if _press_is_on_the_grip(self, event):
            return  # the corner belongs to the WM's resize drag (§4), not to this row
        event.stop()

    def on_mouse_up(self, event) -> None:
        if _press_is_on_the_grip(self, event):
            return
        event.stop()
        if event.button != 1:
            return  # only the primary button acts; the rest are the terminal's
        if event.ctrl:
            self.post_message(TaskRow.FocusRequested(self.record_id))
        else:
            self.post_message(TaskRow.Toggled(self.record_id))

    def on_click(self, event) -> None:
        # Consumed, never acted on: one click is three events (down/up/click — recon C.1), and the
        # release already carried the decision. Handling both would toggle twice per click.
        event.stop()

    # -- keyboard (§7: every mouse door has a key) -----------------------------------------

    def action_select_previous(self) -> None:
        self.post_message(TaskRow.MoveRequested(-1))

    def action_select_next(self) -> None:
        self.post_message(TaskRow.MoveRequested(1))

    def action_toggle_row(self) -> None:
        self.post_message(TaskRow.Toggled(self.record_id))

    def action_focus_row(self) -> None:
        self.post_message(TaskRow.FocusRequested(self.record_id))


class DashboardView(Vertical):
    """The task manager: the machine-stats strip over one row per open app window.

    The class keeps its P19 name (ruling 1 changes the window's *title*, not its plumbing: the
    package directory, the registry id, the glyphs, the category and this module's filename all stay,
    because the session file and `window.sizes` key off `id="dashboard"`).
    """

    window_title = _("Task Manager")

    #: The same four doors, answered for the selected row. See `ROW_KEYS` for why both owners declare
    #: them; `show` stays default here because this is the list the Help sheet reads.
    BINDINGS = [Binding(key, action, label) for key, action, label in ROW_KEYS]

    DEFAULT_CSS = """
    DashboardView {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
    }
    DashboardView #stats-strip {
        width: 1fr;
        height: auto;
    }
    /* The scroll is the ONE 1fr child of this view: the strip is a fixed band of its own content
       height and the leftover belongs to the list, which is what a VerticalScroll is for (BM4-FIX
       D1's rule, applied from the other side — a 1fr defect is invisible to a floor-level presence
       check, so `tests/test_dashboard.py` pins which child is allowed to carry it).

       `scrollbar-gutter: stable` is here because the row line is sized to the box: without it the
       column reports its FULL width while the content fits, the vertical bar's 2 columns arrive the
       moment it does not, and every row line silently loses its right-hand end (the focused marker)
       or reflows. Reserving the gutter up front is BM4-FIX's measured rule — "reserve the scrollbar's
       columns before the bar exists" — expressed in the one CSS property Textual built for it, and
       `tests/test_dashboard.py::test_the_floor_holds_the_strip_and_the_rows_without_a_silent_clip`
       re-measures the result at the 32×8 floor. */
    DashboardView #task-rows {
        width: 1fr;
        height: 1fr;
        scrollbar-gutter: stable;
    }
    /* Every direct child of #task-rows states its own height: `TaskRow` and `Section` below, pinned
       per-child by `test_no_direct_child_of_the_rows_column_is_flexible`. A child that stated nothing
       would inherit `1fr` from `Container`/`Vertical`/`Horizontal` (`textual/containers.py:24`,
       `:127`, `:165`) and absorb the column's slack — the exact defect BM4-FIX measured at 1+1, 5+5
       and 8+8 rows. */
    DashboardView TaskRow {
        width: 1fr;
        height: auto;
    }
    DashboardView .task-detail {
        width: 1fr;
        height: auto;
        text-wrap: nowrap;
    }
    """

    def __init__(
        self, system: "SystemService", *, desktop: Optional["DesktopContext"] = None
    ) -> None:
        super().__init__()
        self._system = system
        # `desktop` is §3's whole hand, held for its `wm` and its one open/re-focus door. It is
        # optional for exactly one reason: the strip's data-lifecycle tests mount this view over a
        # synthetic `/proc` service with no desktop at all (P19's `ServiceHarness` shape), and a row
        # list with no window manager is an empty row list, not a crash. Every desktop case goes
        # through the real registry door, which always supplies it.
        self._desktop = desktop
        self.paints = 0
        self.tile_writes = 0
        self.row_writes = 0
        self.refreshes = 0
        self._selected_id: Optional[str] = None
        self._expanded: list[str] = []

    # -- the model's own view ------------------------------------------------------------

    def _manager(self) -> Optional["WindowManager"]:
        return None if self._desktop is None else self._desktop.wm

    def _spec(self, app_id: Optional[str]):
        """The `AppSpec` behind one window, or None when the registry cannot answer.

        The registry import is inside the function for the reason `apps/help/view.py:179` records:
        `apps/registry.py` imports every app package to build its list, so a module-top import here
        would be a cycle. The registry is also the ONLY way this view learns another app's identity —
        §3's single source, never a second inventory and never another app's internals (§2).
        """
        if app_id is None:
            return None
        from nhsd.apps import registry

        return registry.spec(app_id)

    def open_windows(self) -> tuple["WindowRecord", ...]:
        """Every open app window, in the order the window manager opened them.

        `WindowManager.records` is the whole set across workspaces in insertion order (recon B.2), and
        insertion order is opening order — the same stable walk §11 P23 chose for `cycle`, so rows do
        not reshuffle when a window is raised. A window whose `app_id` is `None` is run data, not an
        app (§3: a launched command or a discovered `.desktop` program), and ruling 2's rows are
        app windows joined to an `AppSpec`, so those windows get no row.
        """
        manager = self._manager()
        if manager is None:
            return ()
        return tuple(record for record in manager.records if record.app_id is not None)

    def _is_focused(self, record: "WindowRecord", manager: "WindowManager") -> bool:
        """Is this window the active one *on its own workspace*?

        `manager.active` answers that for the visible workspace only, and `focus()` refuses to raise
        across workspaces by design (§4, manager.py:834). Recon B.2/E: the cross-workspace answer is
        `active_for(workspace)` — the remembered focus, which is what the desktop will hand the
        keyboard back to when the user switches there. Both halves are read, so a parked window's row
        tells the truth about the workspace nobody is looking at.
        """
        if record.workspace == manager.workspace:
            return manager.active is record
        return manager.active_for(record.workspace) is record

    # -- presentation --------------------------------------------------------------------

    def compose(self):
        with Horizontal(id="stats-strip"):
            snapshot = self._system.snapshot
            for _label, key in STRIP:
                yield MetricTile(_label, tile_value(key, snapshot), id=f"dashboard-tile-{key}")
        yield VerticalScroll(id="task-rows")

    def _tile(self, key: str) -> MetricTile:
        return self.query_one(f"#dashboard-tile-{key}", MetricTile)

    def _column(self) -> VerticalScroll:
        return self.query_one("#task-rows", VerticalScroll)

    def _row(self, record_id: str) -> Optional[TaskRow]:
        return self.query_one_optional(f"#task-row-{record_id}", TaskRow)

    def _detail(self, record_id: str) -> Optional[Section]:
        return self.query_one_optional(f"#task-detail-{record_id}", Section)

    def _body(self, record_id: str) -> Optional[Static]:
        return self.query_one_optional(f"#task-detail-{record_id}-body", Static)

    def _row_cols(self) -> int:
        """The columns a row line really has: the scroll's content, minus the bar it reserves.

        Read from the box rather than assumed (AI-4's rule, `docs/ai-integration.md` §0n: a clip
        follows the widget's own box, never a hard-coded count), with `MIN_ROW_COLS` as the pre-layout
        fallback because a widget that has not been laid out reports width 0 — and 0 is not a width, it
        is the absence of one.

        The scrollbar allowance is BM4-FIX's measured finding, carried across: a child laid out while
        its content fits reports the FULL width, and the bar's 2 columns arrive later, so a line sized
        to that width reflows to two rows the moment the bar appears. Reserving them before the bar
        exists is what keeps one row one row tall at every size, which the floor leg of
        `tests/test_dashboard.py` re-measures.
        """
        column = self._column()
        width = column.content_region.width
        if width <= 0:
            return MIN_ROW_COLS
        return width - column.styles.scrollbar_size_vertical

    def refresh_rows(self) -> None:
        """Reconcile the row list with the model: add, sync, drop, and re-read any open detail.

        One pass over the records, diff-before-write on every line (§8). New rows append, which is
        already the right position: the model is in opening order and a new window is the newest one.
        A new detail mounts directly after its own row.
        """
        if self._desktop is None:
            return  # no window manager, so no rows: the strip-only mount the data tests use
        manager = self._manager()
        if manager is None:
            return
        records = self.open_windows()
        alive = {record.id for record in records}
        column = self._column()
        for child in list(column.children):
            owner = self._owner_of(child)
            if owner is not None and owner not in alive:
                child.remove()
                if owner in self._expanded:
                    self._expanded.remove(owner)
        if self._selected_id not in alive:
            self._selected_id = records[0].id if records else None
        cols = self._row_cols()
        for record in records:
            app_spec = self._spec(record.app_id)
            row = self._row(record.id)
            if row is None:
                row = TaskRow(
                    record.id,
                    "",
                    id=f"task-row-{record.id}",
                )
                column.mount(row)
            if row.sync(
                row_line(
                    record,
                    app_spec,
                    selected=record.id == self._selected_id,
                    focused=self._is_focused(record, manager),
                    cols=cols,
                )
            ):
                self.row_writes += 1
            if record.id in self._expanded:
                self._sync_detail(record, app_spec, row)

    def _sync_detail(self, record: "WindowRecord", app_spec, row: TaskRow) -> None:
        """Show the detail under `row`, reading the record now (ruling 4: geometry at expand time).

        The text is composed BEFORE the body widget is mounted, not after: a child handed to
        `Section(...)` is not in the DOM until the mount messages drain, so querying for it in this
        same pass would miss it and the first expansion would paint an empty frame (measured).
        """
        text = detail_lines(record, app_spec)
        section = self._detail(record.id)
        if section is None:
            section = Section(
                Static(text, classes="task-detail", id=f"task-detail-{record.id}-body"),
                title=_("Details {win_id}").format(win_id=record.id),
                id=f"task-detail-{record.id}",
                collapsed=False,
            )
            self._column().mount(section, after=row)
            return
        if section.collapsed:  # the frame is the state; a folded one is re-opened, not left ambiguous
            section.collapsed = False
        body = self._body(record.id)
        if body is not None and body.content != text:  # §8: an unchanged detail costs no DOM write
            body.update(text)

    def initial_focus(self) -> Optional[TaskRow]:
        """The keyboard belongs to a ROW, not to the scroll around it.

        `Window.focus_content` asks this hook before falling back to "first focusable descendant in
        DOM order" (`wm/window.py:230-248`), and the descendant it would find is the `VerticalScroll`
        itself — whose own `up`/`down` bindings are `scroll_up`/`scroll_down`
        (`textual/containers.py:49-50`). Measured on this tree: with the scroll focused, the arrow keys
        paged the list and no row was ever selected, which would leave §7's keyboard route dead at the
        front door. Answering with the selected row (or the first one) puts the keys where the bindings
        that move the selection live.
        """
        if self._selected_id is not None:
            row = self._row(self._selected_id)
            if row is not None:
                return row
        rows = list(self.query(TaskRow))
        return rows[0] if rows else None

    @staticmethod
    def _owner_of(child) -> Optional[str]:
        """Which window a column child belongs to, from its own id (rows and details share the key)."""
        if isinstance(child, TaskRow):
            return child.record_id
        if isinstance(child, Section) and child.id is not None:
            return child.id[len("task-detail-"):]
        return None

    # -- the doors -----------------------------------------------------------------------

    def move_selection(self, delta: int) -> None:
        """**up**/**down** over the rows, wrapping like `WindowManager.cycle` does."""
        records = self.open_windows()
        if not records:
            return
        ids = [record.id for record in records]
        if self._selected_id not in ids:
            self._selected_id = ids[0]
        else:
            self._selected_id = ids[(ids.index(self._selected_id) + delta) % len(ids)]
        self.refresh_rows()
        row = self._row(self._selected_id)
        if row is not None:
            row.focus()

    async def focus_window(self, record_id: str) -> None:
        """Focus the window one row names — through the door its workspace needs.

        Same workspace: `wm.focus(record)`, whose cross-workspace `False` return is a §4 decision this
        chunk leaves exactly as it is (ruling: do not add a raw cross-workspace focus into it).
        Parked on another workspace: the desktop's existing open/re-focus app door — the §3 singleton
        path the palette uses, `DesktopContext.open_app(app_id)` → `WindowManager.open_spec`, which
        switches to the window's workspace and focuses the SAME record in one call (recon B.4 measured
        it: workspace switched, `same record: True`). One deliberate act, not two, and no new door.
        """
        manager = self._manager()
        if manager is None or self._desktop is None:
            return
        record = self._record(record_id)
        if record is None:
            return
        if record.workspace == manager.workspace:
            manager.focus(record)
            return
        if record.app_id is not None:
            await self._desktop.open_app(record.app_id)

    def _record(self, record_id: str) -> Optional["WindowRecord"]:
        manager = self._manager()
        return None if manager is None else manager.record(record_id)

    # -- mouse consumption for the rest of the body ---------------------------------------

    def on_mouse_down(self, event) -> None:
        """The same rule as the rows, for the strip, the details and the empty space between.

        A press anywhere inside this window belongs to this window's widgets and must not reach the
        frame's `ActivateRequested`; the resize grip is the one press handed back to the WM (§4).
        """
        if _press_is_on_the_grip(self, event):
            return
        event.stop()

    def on_mouse_up(self, event) -> None:
        if _press_is_on_the_grip(self, event):
            return
        event.stop()

    # -- message handling (§1 rule 3) ----------------------------------------------------

    def toggle_detail(self, record_id: str) -> None:
        """Open or close one window's inline detail frame — the whole of a plain click's effect."""
        if record_id in self._expanded:
            self._expanded.remove(record_id)
            section = self._detail(record_id)
            if section is not None:
                section.remove()
        else:
            self._expanded.append(record_id)
        self._selected_id = record_id
        self.refresh_rows()

    def on_task_row_toggled(self, message: TaskRow.Toggled) -> None:
        self.toggle_detail(message.record_id)

    async def on_task_row_focus_requested(self, message: TaskRow.FocusRequested) -> None:
        self._selected_id = message.record_id
        self.refresh_rows()
        await self.focus_window(message.record_id)

    def on_task_row_move_requested(self, message: TaskRow.MoveRequested) -> None:
        self.move_selection(message.delta)

    # -- the same four doors, answered by the view for the selected row (see `ROW_KEYS`) -----

    def action_select_previous(self) -> None:
        self.move_selection(-1)

    def action_select_next(self) -> None:
        self.move_selection(1)

    def action_toggle_row(self) -> None:
        if self._selected_id is not None:
            self.toggle_detail(self._selected_id)

    async def action_focus_row(self) -> None:
        if self._selected_id is not None:
            await self.focus_window(self._selected_id)

    def on_collapsible_collapsed(self, event: Collapsible.Collapsed) -> None:
        """The title row's own ►/▼ door reaches the SAME state as a click on the row.

        `CollapsibleTitle` is focusable and answers **enter** and a click by folding its frame
        (`_collapsible.py:66-77`), an affordance that comes with the class BM4 shipped and that this
        copy keeps. If the list ignored it, the view would still believe the frame was open, keep
        re-rendering a hidden body on every publish, and the glyph would disagree with the state —
        §6's class of drift. One truth instead: a folded detail is no detail, so the frame goes.
        """
        record_id = self._owner_of(event.collapsible)
        if record_id is None:
            return
        if record_id in self._expanded:
            self._expanded.remove(record_id)
        section = self._detail(record_id)
        if section is not None:
            section.remove()

    def on_collapsible_expanded(self, event: Collapsible.Expanded) -> None:
        """Keep the record list in step with a frame that opened itself, and re-read it.

        The detail's numbers are an expand-time read (ruling 4), so an expansion — including the one
        this view causes when it mounts a frame — refreshes the body rather than trusting whatever was
        written last.
        """
        record_id = self._owner_of(event.collapsible)
        if record_id is None:
            return
        if record_id not in self._expanded:
            self._expanded.append(record_id)
        self.refresh_rows()

    def on_resize(self, event) -> None:
        """Re-derive every row line for the new width, so the state word never falls off the edge.

        There is no base handler to chain: 8.2.8 defines no `on_resize` on `Widget` (checked — the
        name appears nowhere in `textual/widget.py`), and Textual posts the event on the first real
        layout as well as on every later one, which is what makes `MIN_ROW_COLS` a placeholder rather
        than a guess.
        """
        self.refresh_rows()

    # -- lifecycle (§1 rule 2: the sanctioned service → UI broadcast) ----------------------

    def on_mount(self) -> None:
        self._system.system_changed.subscribe(self, self.refresh_view)
        manager = self._manager()
        if manager is not None:
            # The window list's only update input. `windows_changed` is the manager's one broadcast,
            # owned by the layer (§0 P1 addendum), and it publishes on open, close, focus, minimise,
            # restore, maximise, title change, workspace switch and move-to-workspace (recon B.3).
            manager.windows_changed.subscribe(self, self._windows_changed)
        self.refresh_rows()

    def on_unmount(self) -> None:
        self._system.system_changed.unsubscribe(self)
        manager = self._manager()
        if manager is not None:
            manager.windows_changed.unsubscribe(self)

    def _windows_changed(self, _manager: "WindowManager") -> None:
        """One refresh for every model change, never per widget (§8, and the screen's own rule)."""
        self.refreshes += 1
        self.refresh_rows()

    def refresh_view(self, _snapshot: SystemSnapshot) -> None:
        """Per-tile diff on the strip (§8): a delivery writes only the tiles whose shown text moved.

        The service already diffed before publishing, so an entirely unchanged tick never reaches
        here; when one does, each `MetricTile` diffs again on its own value. `paints` counts
        *this delivery* only if at least one widget wrote — the number the unchanged-sample and
        long-run tests assert on, carried over from P19 with its meaning intact.
        """
        snapshot = self._system.snapshot
        writes = 0
        for _label, key in STRIP:
            tile = self._tile(key)
            if tile.set_value(tile_value(key, snapshot)):
                writes += 1
        self.tile_writes += writes
        if writes:
            self.paints += 1


__all__ = [
    "FOCUS_KEY",
    "ROW_KEYS",
    "STRIP",
    "DashboardView",
    "MetricTile",
    "Section",
    "TaskRow",
    "detail_lines",
    "row_line",
    "tile_value",
]
