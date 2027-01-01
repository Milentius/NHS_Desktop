"""The window manager: policy and orchestration (§4: wm/manager.py).

Owns the record list, the desktop area, clamping, z-order, focus and minimise/maximise transitions.
It is the only place that touches both a `WindowRecord` (model) and its `Window` (view), so geometry
has exactly one authority. UI fan-out uses `textual.signal` — the single sanctioned broadcast
mechanism (§1); there is no event bus.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Optional

from textual.signal import Signal
from textual.widget import Widget

from nhsd.wm.geometry import (
    DEFAULT_SIZE,
    FLOATING,
    LAYOUT_MODES,
    MAX_COLUMNS,
    MINIMUM_SIZE,
    TILED,
    cascade,
    clamp_geometry,
    clamp_position,
    clamp_size,
    grid_capacity,
    grid_columns,
    tile_grid,
)
from nhsd.wm.record import WindowRecord, WindowState
from nhsd.wm.window import Window, WindowLayer

if TYPE_CHECKING:  # pragma: no cover - typing only: the WM never imports the app layer at runtime
    from nhsd.apps import AppSpec
    from nhsd.shell.context import DesktopContext


def _size_from_config(context: "DesktopContext", app_id: str) -> Optional[tuple[int, int]]:
    """Read `window.sizes[app_id]`, or None. THE one consumer of the map (§4: single geometry authority).

    This is the minimal threading (§4): `DesktopContext.open_app` is the only production caller of
    `WindowManager.open_spec` and always hands in the live context, which owns `.config`; session
    restore reaches the same door with its saved geometry as the caller's explicit `cols`/`rows`, which
    therefore outrank this by precedence. A config that carries no `window` section, an id nobody sized,
    or a value that somehow fails to parse falls through to `AppSpec.default_size` rather than raising —
    §6's degrade-never-brick, applied defensively even though the schema already shape-checked the value.
    """
    config = getattr(context, "config", None)
    window = getattr(config, "window", None)
    sizes = getattr(window, "sizes", None)
    if not sizes:
        return None
    text = sizes.get(app_id)
    if not isinstance(text, str):
        return None
    cols_text, sep, rows_text = text.partition("x")
    if not sep or not cols_text.isascii() or not rows_text.isascii():
        return None
    if not cols_text.isdigit() or not rows_text.isdigit():
        return None
    cols, rows = int(cols_text), int(rows_text)
    if cols < 1 or rows < 1:
        return None
    return cols, rows


class WindowManager:
    def __init__(self, layer: WindowLayer, workspaces: int = 1, layout: str = FLOATING) -> None:
        self._layer = layer
        self._records: dict[str, WindowRecord] = {}
        self._active: Optional[WindowRecord] = None
        self._next_id = 0
        self._cascade_index = 0
        # §4: N workspaces, and *this* manager owns which one is shown ("per-workspace sets" is the
        # WM's row in §1's subsystem table). Windows belong to a workspace through `WindowRecord`;
        # off-workspace windows stay mounted but hidden (see `switch_workspace` — Textual 8.2.8's
        # unmount is not a pause), and the records are the authority either way. `workspaces: 1`
        # reproduces the whole pre-P7 desktop exactly: every window always on workspace 0, never
        # carrying the offscreen class.
        self._workspace_count = max(1, workspaces)
        self._workspace = 0
        # Bottom-first canonical z stack (§4: DOM order is the z stack *while mounted*; this list is
        # what survives an unmount, because a DOM order of unmounted widgets is nothing). Every
        # mutation here is paired with the `move_child` that keeps the mounted order identical.
        self._stack: list[str] = []
        # "Exactly one window is active per workspace" (§4) — remembered across switches, so a
        # workspace comes back with the focus it had when it was left.
        self._workspace_active: dict[int, Optional[WindowRecord]] = {}
        # §11 P20: the two layout modes a workspace can be in, and the tile order that decides where
        # each window lands in one. `layout` is the shipped default (`shell.layout`, §6) for every
        # workspace nobody has toggled; `_shapes` is the grid's pinned column count (`None` = the
        # automatic shape) — per workspace, because the mode is per workspace.
        self._default_layout = layout if layout in LAYOUT_MODES else FLOATING
        self._layouts: dict[int, str] = {}
        self._shapes: dict[int, Optional[int]] = {}
        # Tile order: every record id, oldest first, *independent of z-order* — raising a window for
        # focus must not reshuffle a grid, so `_stack` and this list answer different questions. The
        # tiler takes a workspace's slice of it, skips what it skips (see `tiled_windows`), and hands
        # the order to `geometry.tile_grid`.
        self._tile_order: list[str] = []
        # textual 8.2.8 constraint: `Signal.publish` inspects `owner.is_attached`, so the *owner*
        # must be a DOMNode — a plain service object cannot own a Signal. The layer is the node whose
        # contents changed, which is both correct and the smallest thing that works (§1 fan-out rule).
        self.windows_changed: Signal["WindowManager"] = Signal(layer, "windows-changed")

    # -- introspection -------------------------------------------------------------

    @property
    def layer(self) -> WindowLayer:
        return self._layer

    @property
    def area(self) -> tuple[int, int]:
        """The usable desktop area in cells. The layer sits between panel and taskbar, so its own
        size *is* the desktop — no manual row arithmetic to drift out of sync (§4)."""
        size = self._layer.size
        return max(1, size.width), max(1, size.height)

    @property
    def records(self) -> tuple[WindowRecord, ...]:
        return tuple(self._records.values())

    # -- workspaces (§4) ------------------------------------------------------------

    @property
    def workspace(self) -> int:
        return self._workspace

    @property
    def workspace_count(self) -> int:
        return self._workspace_count

    def set_workspace_count(self, count: int) -> None:
        """Re-size the desktop's workspace set (§6: `shell.workspaces` is live through this consumer).

        Windows on a vanished workspace move down onto the last one rather than being closed: a
        setting change is not a reason to lose a window (§4's switching rule extends to shrinking).
        """
        count = max(1, count)
        if count == self._workspace_count:
            return
        self._workspace_count = count
        last = count - 1
        for record in self._records.values():
            if record.workspace > last:
                # §11 P20: a window relocating out of a tiled workspace takes its floating geometry
                # with it, the same way `move_to_workspace` hands it back.
                if self.layout(record.workspace) == TILED:
                    self._release_record(record)
                record.workspace = last
        for index in list(self._workspace_active):
            if index > last:
                self._workspace_active.pop(index, None)
        for store in (self._layouts, self._shapes):
            for index in [key for key in store if key > last]:
                store.pop(index, None)
        if self._workspace > last:
            self.switch_workspace(last)
        else:
            self.retile()
            self._publish()

    def active_for(self, workspace: int) -> Optional[WindowRecord]:
        """The window this workspace will focus when it is next shown (§4's per-workspace focus)."""
        return self._workspace_active.get(workspace)

    def remember_active(self, workspace: int, record: Optional[WindowRecord]) -> None:
        """Seed a workspace's remembered focus without touching the visible desktop (§11 P7).

        Session restore uses this for workspaces it is not currently showing: `focus()` refuses
        windows off-workspace on purpose, and the file knows which window *had* the keyboard.
        """
        if record is None or self._records.get(record.id) is record:
            self._workspace_active[workspace] = record

    def windows_on(self, workspace: int) -> tuple[WindowRecord, ...]:
        """One workspace's windows, bottom-first. The session snapshot and the taskbar read this."""
        return tuple(record for record in self.z_order if record.workspace == workspace)

    def switch_workspace(self, index: int) -> bool:
        """Show another workspace: the current one's windows become visible, the rest do not.

        Invalid indexes are refused with False rather than clamped — the *caller* decides the
        sensible default (the screen clamps a restored or configured value; the keyboard just
        does nothing). Windows keep their records, widgets, geometry and app state throughout —
        that is the §11 P7 gate ("windows survive switching"), and it is why the mechanism is
        §4's minimise class and not an unmount: measured on 8.2.8, `remove()` is terminal (the
        prune tears the widget's composed children down and the re-mount path does not restore
        them), so a mount/unmount switch would not be switching at all, it would be destroying
        and re-creating. A hidden window participates in no layout pass and paints nothing, so
        the compositor cost of the other workspaces is the record dict and nothing else; the
        widgets stay mounted, which is what keeps an editor buffer, a running terminal or a
        directory watcher alive across the switch (§4's own minimise reasoning, applied to the
        whole workspace set at once).
        """
        if not 0 <= index < self._workspace_count:
            return False
        if index == self._workspace:
            return True
        self._workspace_active[self._workspace] = self._active
        self._workspace = index
        self._apply_visibility()
        target = self._workspace_active.get(index)
        if target is not None and self._records.get(target.id) is target:
            self.clamp_all_to_area()  # §4: clamping runs on a workspace switch too
            self.focus(target)
        else:
            self._active = None
            for record in self._records.values():
                if record.widget is not None and record.workspace == self._workspace:
                    record.widget.set_active(False)
            self._workspace_active[index] = None
            self.clamp_all_to_area()
            self._publish()
        return True

    def _apply_visibility(self) -> None:
        """Show this workspace's windows, hide every other workspace's (§4, §11 P7)."""
        for record in self._records.values():
            window = record.widget
            if window is not None:
                window.set_offscreen(record.workspace != self._workspace)

    # -- layout (§11 P20) -------------------------------------------------------------

    def layout(self, workspace: int | None = None) -> str:
        """Which arrangement a workspace uses: `floating` (P1) or `tiled` (§20)."""
        index = self._workspace if workspace is None else workspace
        return self._layouts.get(index, self._default_layout)

    def is_tiled(self, workspace: int | None = None) -> bool:
        return self.layout(workspace) == TILED

    def set_layout(self, mode: str, workspace: int | None = None) -> bool:
        """Switch a workspace between `floating` and `tiled`.

        The mode is *per workspace* (§20) and this manager owns it; the rectangles come from
        `wm/geometry.tile_grid` and are applied through `_apply`, which is the same door every other
        geometry change goes through — there is no second placement path.

        Leaving `tiled` replays `WindowRecord.floating_geometry` for every window of this workspace
        that the tiler moved: exact restoration of the pre-tiling rectangles, not a fresh cascade
        (§11 P20's gate 3). A window the tiler never moved has no cache and is left alone.

        A workspace that is not the one on screen still gets its *floating* geometry back when it
        leaves tiling (its windows are hidden, but their records are the authority), and nothing is
        laid out for it until it is shown: the visible set of a hidden workspace is nobody's screen.
        """
        if mode not in LAYOUT_MODES:
            return False
        index = self._workspace if workspace is None else workspace
        if not 0 <= index < self._workspace_count:
            return False
        if self.layout(index) == mode:
            return True
        if mode == TILED and not self.tiling_possible(index):
            return False  # refused whole: the mode, and every geometry, stays exactly as it was
        self._layouts[index] = mode
        if mode == TILED:
            changed = self.retile() if index == self._workspace else 0
        else:
            self._shapes.pop(index, None)  # the shape request belongs to the arrangement, not to the desktop
            changed = self._untile(index)
        if changed:
            self._publish()
        return True

    def toggle_layout(self, workspace: int | None = None) -> str:
        """Flip this workspace between the two arrangements and return the mode it landed in."""
        index = self._workspace if workspace is None else workspace
        mode = FLOATING if self.layout(index) == TILED else TILED
        self.set_layout(mode, index)
        return self.layout(index)

    def set_default_layout(self, mode: str) -> None:
        """§6: `shell.layout` is the mode a workspace boots in, and a live consumer re-seeds it here.

        Only workspaces nobody has toggled follow the change — a user who tiled workspace 2 by hand
        does not want a settings edit to quietly untile it, and a user who changed the *default*
        expects the workspaces they never touched to move with it.
        """
        if mode not in LAYOUT_MODES or mode == self._default_layout:
            return
        self._default_layout = mode
        for index in range(self._workspace_count):
            if index in self._layouts:
                continue  # toggled by hand, or restored from a session: that answer wins over the default
            if mode == TILED:
                # Only the workspace on screen can be laid out now; the others get their grid when
                # they are shown (`switch_workspace` → `clamp_all_to_area` → `retile`).
                if index == self._workspace and self.tiling_possible(index):
                    self.retile()
            else:
                self._untile(index)
        # Published whatever the walk applied: the mode changed as a fact even where a workspace
        # cannot honour it, and the shell's `tiling_possible()` check is what says so (§11 P20).
        self._publish()

    def layout_columns(self, workspace: int | None = None) -> Optional[int]:
        """The pinned column count for this workspace, or None when the shape is automatic."""
        index = self._workspace if workspace is None else workspace
        return self._shapes.get(index)

    def set_layout_columns(self, columns: Optional[int], workspace: int | None = None) -> bool:
        """Pin a workspace's grid shape; None restores the automatic shape (§11 P20).

        The value is a *request*: `geometry.grid_columns` moves it to the nearest count that keeps
        every cell at or above the floor, so neither a restored file nor a key press can produce an
        illegal layout, and the shape survives a resize that makes it temporarily unreachable.
        """
        index = self._workspace if workspace is None else workspace
        if not 0 <= index < self._workspace_count:
            return False
        if columns is not None:
            columns = max(1, min(int(columns), MAX_COLUMNS))
        if self._shapes.get(index) == columns:
            return True
        if columns is None:
            self._shapes.pop(index, None)
        else:
            self._shapes[index] = columns
        changed = self.retile() if index == self._workspace else 0
        if changed:
            self._publish()
        return True

    def tiled_windows(self, workspace: int | None = None) -> list[WindowRecord]:
        """The set the grid arranges: this workspace's windows, in tile order, that are *placed*.

        Skipped, and skipped without being touched — §20's "tiling only arranges the visible set":

        * windows on another workspace, which §7's `display: none` mechanism already hides (the DOM
          is never reorganised around them, P7 §4's amendment);
        * minimised windows, hidden by §4's own mechanism, which keep their slot in the tile order
          and so come back into the same place;
        * maximised windows, because §4 defines *their* geometry as "the whole layer": the tiler
          leaves that alone and arranges the rest of the set across the layer underneath it.
        """
        index = self._workspace if workspace is None else workspace
        placed: list[WindowRecord] = []
        for record_id in self._tile_order:
            record = self._records.get(record_id)
            if record is None or record.workspace != index:
                continue
            if not record.is_visible or record.state is WindowState.MAXIMISED:
                continue
            placed.append(record)
        return placed

    def tile_floor(self, workspace: int | None = None) -> tuple[int, int]:
        """The minimum cell this workspace's grid must give: the *largest* minimum in the placed set.

        One grid, one cell size, so the floor is whatever the most demanding window in it asks for —
        that way a `AppSpec.min_size` override on one app cannot be quietly violated by the tiling
        of the others. The default 32×8 (§14) answers for an empty set.
        """
        placed = self.tiled_windows(workspace)
        if not placed:
            return MINIMUM_SIZE
        return (
            max(record.min_cols for record in placed),
            max(record.min_rows for record in placed),
        )

    def tiling_fit(self, workspace: int | None = None) -> tuple[int, int]:
        """How many windows want tiling here, and how many this layer holds at their floor.

        Data, not prose: the shell turns a `wanted > fits` answer into a notification naming both
        numbers (§5/§6: report the limitation, never hide it, never invent geometry to paper over it).
        """
        placed = self.tiled_windows(workspace)
        area_cols, area_rows = self.area
        min_cols, min_rows = self.tile_floor(workspace)
        return len(placed), grid_capacity(area_cols, area_rows, min_cols, min_rows)

    def tiling_possible(self, workspace: int | None = None) -> bool:
        """Is there a legal grid for this workspace right now? The question `set_layout` asks first.

        Same arithmetic as `retile`, with nothing applied — which is what lets a toggle be refused
        *whole* rather than half-arranged, and what keeps "this workspace is tiled" meaning "the grid
        is in effect" everywhere the desktop reads the mode.

        An empty set is always possible: there is nothing to fail. That is not a loophole, it is the
        session-restore case — the mode is applied before the windows are reopened (and, on a cold
        boot, possibly before the layer has been laid out at all), and each window that arrives is
        then placed by the ordinary `open` path rather than refused by a check made against a desktop
        that does not exist yet.
        """
        placed = self.tiled_windows(workspace)
        if not placed:
            return True
        area_cols, area_rows = self.area
        min_cols, min_rows = self.tile_floor(workspace)
        return (
            tile_grid(len(placed), area_cols, area_rows, self.layout_columns(workspace), min_cols, min_rows)
            is not None
        )

    def effective_columns(self, workspace: int | None = None) -> int:
        """The column count the grid is using right now (0 when there is nothing to arrange)."""
        placed = self.tiled_windows(workspace)
        if not placed:
            return 0
        area_cols, area_rows = self.area
        min_cols, min_rows = self.tile_floor(workspace)
        columns = grid_columns(
            len(placed), area_cols, area_rows, self.layout_columns(workspace), min_cols, min_rows
        )
        return columns or 0

    def adjust_layout_columns(self, delta: int, workspace: int | None = None) -> bool:
        """The ratio operation: pin this workspace's grid one column wider or narrower.

        §20 lists "master/stack ratio ±" and "shrink/expand"; in a uniform grid those are one axis —
        the number of columns, which is the only shape a layout of identical cells has — and it is
        this one operation, bound twice. The request is clamped to 1..`MAX_COLUMNS` and then by
        `grid_columns` to the counts that keep every cell at or above the floor, so the key can
        reshape the grid but cannot break an invariant. False when the workspace is floating or
        holds nothing: there is no grid to reshape yet.
        """
        index = self._workspace if workspace is None else workspace
        if self.layout(index) != TILED:
            return False
        if not self.tiled_windows(index):
            return False
        # The walk is against the *request*, not the answer: at a shape the floor will not allow, the
        # request still moves, so a press is never swallowed by the clamp and the grid catches up the
        # moment a bigger terminal (or a closed window) makes the shape legal.
        base = self.layout_columns(index)
        if base is None:
            base = self.effective_columns(index)
        wanted = max(1, min(base + int(delta), MAX_COLUMNS))
        if wanted == base:
            return False  # already at the end of the range: nothing moves, nothing publishes
        return self.set_layout_columns(wanted, index)

    def tile_swap(self, delta: int = 1, record: WindowRecord | None = None) -> bool:
        """Exchange a window's tile with its neighbour in the placed set (§20's "cycle swap").

        The swap is a permutation of the *tile order*, so the set of rectangles is untouched — the
        windows trade cells, which is why bounds, overlap, coverage and the floor survive it by
        construction rather than by luck. Repeating the press cycles the window through the grid; at
        the edge of the set there is no neighbour, so nothing happens and False is returned (§20's
        keys move a window, they do not teleport it to the far side).
        """
        target = record if record is not None else self._active
        if target is None or target.id not in self._records:
            return False
        index = target.workspace
        if self.layout(index) != TILED:
            return False
        placed = self.tiled_windows(index)
        ids = [item.id for item in placed]
        if target.id not in ids or len(ids) < 2:
            return False
        position = ids.index(target.id)
        partner = position + int(delta)
        if not 0 <= partner < len(ids):
            return False
        ids[position], ids[partner] = ids[partner], ids[position]
        self._write_tiles(index, ids)
        changed = self.retile() if index == self._workspace else 0
        if changed:
            self._publish()
        return True

    def tile_cycle(self, delta: int = 1) -> bool:
        """Rotate every placed window's tile by `delta` cells, keeping focus where it is.

        The whole-set version of `tile_swap`: swapping the active window once and cycling the set
        N-1 times move it the same distance, but cycling re-homes *every* window at once, which is
        what makes a rotated arrangement cheap to read out. Also a permutation, so the invariants are
        the same argument.
        """
        index = self._workspace
        if self.layout(index) != TILED:
            return False
        placed = self.tiled_windows(index)
        ids = [item.id for item in placed]
        if len(ids) < 2:
            return False
        step = int(delta) % len(ids)
        if not step:
            return False
        self._write_tiles(index, ids[-step:] + ids[:-step])
        changed = self.retile()
        if changed:
            self._publish()
        return True

    def _write_tiles(self, workspace: int, ids: list[str]) -> None:
        """Write a placed set's new order back into the global tile order, in place.

        Only the slots this workspace's placed windows occupy are touched, so unplaced windows
        (minimised, off-workspace, maximised) keep their position in the list and their slot in the
        arrangement for whenever they are placed again.
        """
        placed = self.tiled_windows(workspace)
        slots = [self._tile_order.index(record.id) for record in placed]
        for slot, record_id in zip(slots, ids):
            self._tile_order[slot] = record_id

    def retile(self) -> int:
        """Re-run the grid on the workspace on screen. Returns how many windows moved (§8).

        The single placement path for tiling: every lifecycle door that can change the visible set or
        the desktop area calls it (open, close, minimise, restore, maximise, workspace switch,
        resize), the ratio and swap keys call it, and it never publishes, never mounts or unmounts,
        and cannot re-enter itself — `_apply` writes geometry and nothing else. A workspace that is
        not on screen is deliberately not arranged here: §4's visibility pass already keeps its
        windows out of layout, and `switch_workspace` re-tiles on the way in, so a hidden tiled
        workspace costs nothing until it is shown.

        The write is guarded per window — only a rectangle that differs from what the record already
        holds is applied — which is what lets the existing threshold-gated resize path keep its
        "twenty events cost twenty cheap comparisons" property (§7's repaint-storm trap) instead of
        turning every event into twenty layout writes.
        """
        index = self._workspace
        if self.layout(index) != TILED:
            return 0
        placed = self.tiled_windows(index)
        area_cols, area_rows = self.area
        min_cols, min_rows = self.tile_floor(index)
        changed = 0
        rectangles = tile_grid(
            len(placed), area_cols, area_rows, self.layout_columns(index), min_cols, min_rows
        )
        if rectangles is None:
            # §11 P20's explicit limitation, taken literally: this area cannot give every visible
            # window its minimum, so *nothing is moved*. The mode stays as the user set it, because
            # the refusal is about the arithmetic of this moment — close a window, grow the terminal,
            # and the next reflow tiles the whole set with no further gesture. `tiling_fit()` is how
            # the shell says both numbers out loud (§5/§6: report, never hide).
            return 0
        for record, rectangle in zip(placed, rectangles):
            if record.geometry == rectangle:
                continue
            if record.floating_geometry is None:
                # §4's maximise cache pattern, applied to the mode: remember what this window
                # looked like before the tiler touched it, once, and hand it back on the way out.
                record.floating_geometry = record.geometry
            self._apply(record, *rectangle)
            changed += 1
        # A maximised window on this workspace keeps §4's promise through the resize too: its geometry
        # *is* the layer, and the pre-P20 clamp path could not re-apply it (maximise refuses a window
        # that is already maximised). Under tiling the grid answers for that, and only here.
        for record in self.z_order:
            if record.workspace != index or record.state is not WindowState.MAXIMISED:
                continue
            rectangle = (0, 0, area_cols, area_rows)
            if record.geometry != rectangle:
                self._apply(record, *rectangle)
                changed += 1
        return changed

    def _untile(self, workspace: int) -> int:
        """Give this workspace's windows back the geometry they had before tiling moved them (§20).

        Exact, not approximate: `floating_geometry` is the rectangle the record held the moment the
        tiler first overrode it, and every entry is replayed and cleared here. A window maximised
        while tiled is the one case that must not be resized *out* of the layer it promised to fill,
        so its cached rectangle moves into `restore_geometry` instead — un-maximising it later lands
        on the floating geometry it would have come back to.
        """
        changed = 0
        for record in self.z_order:
            if record.workspace != workspace:
                continue
            if self._release_record(record):
                changed += 1
        return changed

    @property
    def z_order(self) -> list[WindowRecord]:
        """Bottom-first, from the manager's own stack (§4).

        The stack, not the DOM, is the authority from P7 on: off-workspace windows must still be
        ordered (the session file writes them, restore remounts nothing), and `_raise` pairs every
        stack move with the `move_child` that keeps the mounted order identical to this list — so
        the pre-P7 "DOM order *is* the z stack" invariant still holds wherever it is observable.
        Filtered against the registry: `close()` removes from both immediately, so a half-closed
        window must not appear here.
        """
        return [self._records[rid] for rid in self._stack if rid in self._records]


    @property
    def active(self) -> Optional[WindowRecord]:
        return self._active

    @property
    def count(self) -> int:
        return len(self._records)

    def record_for(self, window: Window) -> Optional[WindowRecord]:
        return self._records.get(window.record.id)

    def record(self, record_id: str) -> Optional[WindowRecord]:
        return self._records.get(record_id)

    def record_for_app(self, app_id: str) -> Optional[WindowRecord]:
        """The window already showing a registered app, oldest opening first (§3 singleton rule).

        Matched on the record rather than on the widget: a minimised app is still mounted-but-hidden, and
        a workspace-switched app (P7) is mounted-but-offscreen — both must still be findable by id.
        """
        for record in self._records.values():
            if record.app_id == app_id:
                return record
        return None

    # -- lifecycle -----------------------------------------------------------------

    async def open(
        self,
        content: Widget,
        title: str,
        *,
        cols: int | None = None,
        rows: int | None = None,
        min_cols: int | None = None,
        min_rows: int | None = None,
        app_id: str | None = None,
        workspace: int | None = None,
    ) -> WindowRecord:
        target = (
            self._workspace
            if workspace is None
            else min(max(0, workspace), self._workspace_count - 1)
        )
        area_cols, area_rows = self.area
        min_cols = min(min_cols or MINIMUM_SIZE[0], area_cols)
        min_rows = min(min_rows or MINIMUM_SIZE[1], area_rows)
        cols, rows = clamp_size(
            cols or DEFAULT_SIZE[0], rows or DEFAULT_SIZE[1], min_cols, min_rows, area_cols, area_rows
        )
        x, y = cascade(self._cascade_index, cols, rows, area_cols, area_rows)
        self._cascade_index += 1

        self._next_id += 1
        record = WindowRecord(
            id=f"win-{self._next_id}",
            title=title,
            cols=cols,
            rows=rows,
            min_cols=min_cols,
            min_rows=min_rows,
            app_id=app_id,
            workspace=target,
            # TASKMAN-1 (§4): the open moment is recorded ONCE, here, where the window comes into
            # existence — the one write site for `opened_at`. No interval reads a clock to produce
            # it, so §8's event-driven rule is untouched; a reader that wants "running since" takes
            # the difference at its own moment (the task manager's detail view, read at expand time).
            opened_at=time.time(),
        )
        window = Window(record, content)
        record.widget = window
        record.content = content
        self._records[record.id] = record
        self._stack.append(record.id)
        # §11 P20's insertion rule: a new window joins the *end* of the tile order, so it takes the
        # next cell and the windows already placed never move because of it. The cascade geometry
        # computed above still matters — under tiling it is what the window returns to when the
        # workspace goes back to floating (`floating_geometry` caches exactly it).
        self._tile_order.append(record.id)

        await self._layer.mount(window)
        window.set_offscreen(target != self._workspace)
        self._apply(record, x, y, cols, rows)
        if target == self._workspace:
            self.retile()  # before focus, so the one publish `focus` makes carries the grid
            self.focus(record)
        else:
            # Opened onto another workspace (§4 pinning): mounted, hidden, and deliberately not
            # focused — the visible desktop keeps its focus. A hidden window is composed and
            # live (its app works), only unseen; see `switch_workspace` for why this is not an
            # unmount.
            self._publish()
        return record

    async def open_spec(
        self,
        spec: "AppSpec",
        context: "DesktopContext",
        *,
        title: Optional[str] = None,
        cols: Optional[int] = None,
        rows: Optional[int] = None,
        workspace: Optional[int] = None,
    ) -> WindowRecord:
        """Instantiate a registered app and put it in a window (§3).

        Re-opening a `singleton` app focuses the window it already has rather than stacking a
        second copy; the geometry the caller asked for is ignored in that case, because the app's
        own window is the thing the user is coming back to. A singleton pinned to another workspace
        (§4) is *found* there — the unmounted record is still the registry's answer — and the
        desktop switches to it, because "focus the existing window" with the window invisible
        would look like nothing happened.

        `context` is a parameter rather than a manager field so the window manager keeps no reference to
        the shell: it is handed what it needs to build content and returns, which is what lets the WM
        tests stay free of the desktop (§11 P1).
        """
        if spec.singleton:
            existing = self.record_for_app(spec.id)
            if existing is not None:
                if existing.workspace != self._workspace:
                    self.switch_workspace(existing.workspace)
                self.focus(existing)
                return existing
        target = workspace if workspace is not None else spec.workspace
        if target is not None and target != self._workspace:
            self.switch_workspace(min(max(0, target), self._workspace_count - 1))
        # W1 (§4 sizing): the per-app default size is consulted at THE one seam, here, and it never
        # has a second source of truth. Precedence — explicit caller `cols`/`rows` (what session
        # restore's saved geometry becomes, `WorkspaceScreen._restore_one`) > `window.sizes[spec.id]`
        # (a shape-validated config value) > `AppSpec.default_size` > `DEFAULT_SIZE`. Nothing else in
        # the codebase reads the map, and the value is fitted like any other by `open`'s `clamp_size`:
        # a legal-but-tiny size floors at the app's own minimum on open, and an already-open window is
        # never resized retroactively — the change is live for the *next* window.
        default_cols, default_rows = spec.default_size or DEFAULT_SIZE
        sized = _size_from_config(context, spec.id)
        if sized is not None:
            default_cols, default_rows = sized
        min_cols, min_rows = spec.min_size or MINIMUM_SIZE
        return await self.open(
            spec.factory(context),
            title or spec.title,
            cols=cols or default_cols,
            rows=rows or default_rows,
            min_cols=min_cols,
            min_rows=min_rows,
            app_id=spec.id,
            workspace=target,
        )

    def set_title(self, record: WindowRecord, title: str) -> None:
        """Re-title an open window (§11 P11: the terminal child's OSC title passthrough).

        The title is the record's field — the window paints it, the taskbar copies it — so
        one method updates the model and the two renders: `refresh_title()` for the title
        bar, and the standing `windows_changed` publish so the taskbar button re-syncs.
        No new mechanism, no schema change: this is the field every window already has.
        """
        if record.title == title:
            return
        record.title = title
        if record.widget is not None:
            record.widget.refresh_title()
        self._publish()

    def close(self, record: WindowRecord) -> bool:
        """Unregister and remove a window.

        Synchronous on purpose: `ctrl+w`, the title-bar `x` and the taskbar all need the same path,
        and the registry must stop seeing the window *now* even though Textual removes the widget on
        a later frame. Nothing here touches the widget after `remove()` is requested.
        """
        window = record.widget
        if window is None or record.id not in self._records:
            return False
        del self._records[record.id]
        if record.id in self._stack:
            self._stack.remove(record.id)
        if record.id in self._tile_order:
            self._tile_order.remove(record.id)
        record.floating_geometry = None  # the cache dies with the window it cached
        was_active = record is self._active
        if self._workspace_active.get(record.workspace) is record:
            self._workspace_active[record.workspace] = None
        record.widget = None
        record.content = None
        window.remove()
        if not self._records:
            # §4's cascade staggers *successive* windows. Once the desktop has emptied, the
            # succession is over: the next window takes the first slot again. Measured on a real
            # pty (P7), the monotonically growing index had every window since the first land
            # further down-right than the geometry docs describe — and made the harness's corner
            # drag untestable against a moving target.
            self._cascade_index = 0
        if was_active:
            # Only an active window being closed may change the active pointer — closing a background
            # window must not leave the desktop with nothing focused.
            self._active = None
            for other in self._records.values():
                if other.widget is not None and other.workspace == self._workspace:
                    other.widget.set_active(False)
            self.retile()  # §11 P20: a closed window frees its cell
            self.focus_next_available()
        else:
            self.retile()
        self._publish()
        return True

    def move_to_workspace(self, record: WindowRecord, index: int) -> bool:
        """Send an existing window to another workspace (§11 P7: the session's saved assignment).

        Session restore opens everything on the current workspace and relocates in bulk. A window
        leaving loses only its visibility; if it was active, the workspace keeps its §4 one-active
        rule by handing focus to the next candidate.
        """
        if record.id not in self._records:
            return False
        if not 0 <= index < self._workspace_count:
            return False
        if index == record.workspace:
            return True
        was_active = record is self._active
        source = record.workspace
        # §11 P20: a window that leaves a tiled workspace takes its floating geometry with it. Its
        # cache is the rectangle the tiler first overrode, and on a workspace that does not tile,
        # that is simply where the window belongs.
        self._release_record(record)
        record.workspace = index
        window = record.widget
        if window is not None:
            window.set_offscreen(index != self._workspace)
        if was_active:
            self._active = None
            self.focus_next_available()
        self.retile()
        self._publish()
        return True

    def close_active(self) -> bool:
        """Close whichever window is active. False when the desktop is empty."""
        record = self._active
        if record is None:
            return False
        return self.close(record)

    # -- focus and stacking --------------------------------------------------------

    def focus(self, record: WindowRecord) -> bool:
        if record.id not in self._records:
            return False
        if record.workspace != self._workspace:
            # A window on another workspace is not focusable *from here*: switching is the caller's
            # deliberate act (`open_spec` pins, the keyboard jumps). §4: focus lives per workspace.
            return False
        if record.state is WindowState.MINIMISED:
            self.restore(record)
        if self._active is record:
            self._raise(record)
            self._workspace_active[self._workspace] = record
            # §4's promise is "the window under the click owns the keyboard". What this branch has to
            # decide is *who chose the current focus*, and the measured invariant is this (the §0e
            # bug, fixed 2026-12-03; pinned by `tests/test_wm.py::ActiveWindowFocusTest`):
            #
            # * Textual 8.2.8 focuses the clicked widget itself while it routes the press
            #   (`Screen._forward_event` → `get_focusable_widget_at`, which walks up from the widget
            #   under the point to the first focusable ancestor) — before this handler ever runs.
            # * So focus sitting on a focusable **descendant** of this window means the click *chose*
            #   that widget: a deliberate in-window decision, which the WM must not overrule. Doing
            #   exactly that is what made the AI chat prompt impossible to click back, and — the §0e
            #   control, with no panel anywhere near it — moved Files' tree focus to the table.
            # * **Chrome re-asserts**, which is what §4's P7 fix exists for: the border, the title bar
            #   and a non-focusable body region all resolve to the frame (`Window.can_focus`), and on
            #   a classic pty such a press can also leave focus at None. Neither is a choice, and a
            #   keyboard with no home stays dead until the next activation.
            #
            # `focused.ancestors` excludes the node itself, hence the separate `focused is not window`
            # — the frame is chrome, not a descendant that picked something.
            window = record.widget
            focused = window.app.focused if window is not None else None
            click_chose_target = (
                focused is not None and focused is not window and window in focused.ancestors
            )
            if not click_chose_target:
                self._keyboard_focus(record)
            self._publish()
            return True
        for other in self._records.values():
            if other.widget is not None and other.workspace == self._workspace:
                other.widget.set_active(other is record)
        self._active = record
        self._workspace_active[self._workspace] = record
        self._raise(record)
        self._keyboard_focus(record)
        self._publish()
        return True

    def _keyboard_focus(self, record: WindowRecord) -> None:
        """Give the keyboard to the record's window — or after its queued mount (§11 P7).

        A workspace switch queues `mount` messages; focusing before they are processed would
        silently focus nothing. `call_later` runs once the layer's queue drains — the widget is
        mounted by then — and a window closed in the meantime drops the attempt, because `close()`
        has already put `widget = None` on the record.
        """
        window = record.widget
        if window is None:
            return
        if not window.is_mounted:
            self._layer.call_later(self._keyboard_focus, record)
            return
        # The keyboard goes to the window's content when it can take it, and to the frame when it
        # cannot (§11 P4: an app's bindings live below the Window, so frame-only focus hides them).
        if not window.focus_content():
            window.focus(scroll_visible=False)

    def _raise(self, record: WindowRecord) -> None:
        if record.id in self._stack:
            self._stack.remove(record.id)
        self._stack.append(record.id)
        window = record.widget
        if window is None:
            return
        children = list(self._layer.children)
        if not children or window is children[-1]:
            # Empty right after a workspace switch: the mount is queued, and mount order already
            # put this window last. There is nothing to move after.
            return
        # move_child is keyword-only in textual 8.2.8 (§4).
        self._layer.move_child(window, after=children[-1])

    def cycle(self, delta: int) -> Optional[WindowRecord]:
        """tab / shift-tab through the visible windows of *this* workspace (§4 keyboard).

        §11 P23: the traversal order is the order of opening — the same stable list the
        taskbar promises ("click targets must not move", §4) — never `z_order`. Focus raises
        (§4), and raise rewrites the stack; walking the mutated stack made `shift+tab`
        ping-pong between the last two windows while every other window went unreachable
        backwards (`architecture/20` measured it, `architecture/23` carries it). Opening
        order is immune to raising, so both directions visit every eligible window exactly
        once per complete cycle, wraparound included. The stacking itself is untouched:
        `focus` still raises, the visible order still paints as before.
        """
        candidates = self._cycle_candidates()
        if not candidates:
            return None
        if self._active not in candidates:
            self.focus(candidates[0])
            return candidates[0]
        index = candidates.index(self._active)
        target = candidates[(index + delta) % len(candidates)]
        self.focus(target)
        return target

    def _cycle_candidates(self) -> list[WindowRecord]:
        """Cycle candidates in opening order: §11 P23's stable walk (see `cycle`)."""
        return [
            record
            for record in self._records.values()
            if record.is_visible and record.workspace == self._workspace
        ]

    def focus_next_available(self) -> Optional[WindowRecord]:
        candidates = self._visible_here()
        if not candidates:
            self._set_active_none()
            return None
        target = candidates[-1]
        self.focus(target)
        return target

    def _visible_here(self) -> list[WindowRecord]:
        """Visible, mounted-on-this-workspace candidates, bottom-first (§4 focus rules)."""
        return [
            record
            for record in self.z_order
            if record.is_visible and record.workspace == self._workspace
        ]

    def _set_active_none(self) -> None:
        self._active = None
        self._workspace_active[self._workspace] = None

    # -- state transitions ---------------------------------------------------------

    def minimise(self, record: WindowRecord) -> bool:
        if not record.minimise():
            return False
        self._sync(record)
        if record is self._active:
            self._active = None
            self._workspace_active[self._workspace] = None
            for other in self._records.values():
                if other.widget is not None and other.workspace == self._workspace:
                    other.widget.set_active(False)
            self.focus_next_available()
        # §11 P20: a hidden window leaves the arrangement, so the rest of the grid grows into the
        # cell it held. The record keeps its slot in the tile order, which is why `restore` below
        # puts it back rather than at the end.
        self.retile()
        self._publish()
        return True

    def restore(self, record: WindowRecord) -> bool:
        """Come back from MINIMISED, or collapse from MAXIMISED."""
        if not record.restore():
            return False
        if self.layout(record.workspace) == TILED:
            # The clamp below is floating geometry: in a tiled workspace the reflow is what decides
            # where this window goes, and it re-applies the record's own floating rectangle as the
            # cache it restores later, so running both would be two answers to one question.
            self.retile()
        else:
            area_cols, area_rows = self.area
            cols, rows = clamp_size(record.cols, record.rows, record.min_cols, record.min_rows, area_cols, area_rows)
            x, y = clamp_position(record.x, record.y, cols, rows, area_cols, area_rows)
            self._apply(record, x, y, cols, rows)
        self._sync(record)
        self._publish()
        return True

    def maximise(self, record: WindowRecord) -> bool:
        """Fill the desktop area, remembering where to come back to (§4).

        Still deliberately unbound by a key or gesture: §14's P7 decision stands — maximise exists
        for session restore (a saved MAXIMISED window comes back maximised) and for a future mouse
        gesture, and `test_architecture.py` keeps it free of bindings.

        Under tiling (§11 P20) this is the one transition the grid *skips*: a maximised window's
        geometry is the layer by definition, so it drops out of the placed set and the rest of the
        visible windows arrange across the whole layer underneath it. `record.maximise` has already
        cached the tile rectangle as what to come back to, and `WindowRecord.floating_geometry` —
        the pre-tiling rectangle — is left untouched, so collapsing the maximise lands in the grid
        slot and leaving tiling altogether still lands on the original floating geometry. Nothing
        here corrupts either cache.
        """
        area_cols, area_rows = self.area
        if not record.maximise(area_cols, area_rows):
            return False
        self._apply(record, record.x, record.y, record.cols, record.rows)
        self.retile()
        self._sync(record)
        self._publish()
        return True

    # -- geometry ------------------------------------------------------------------

    def apply_desired(self, record: WindowRecord, x: int, y: int, cols: int, rows: int) -> tuple[int, int, int, int]:
        """Clamp a drag's requested geometry and apply it. The only place drag becomes reality."""
        area_cols, area_rows = self.area
        clamped = clamp_geometry(
            x, y, cols, rows, record.min_cols, record.min_rows, area_cols, area_rows
        )
        self._apply(record, *clamped)
        return clamped

    def clamp_all_to_area(self) -> int:
        """Re-clamp every window after a terminal resize: shrink rather than orphan (§4).

        Returns how many windows moved, so callers can stay quiet when nothing changed (§8).

        §11 P20: on a *tiled* workspace the reflow is the clamp. The grid's rectangles are inside the
        new area, disjoint and covering by construction, and each cell is at least the floor, so the
        per-window clamp has nothing left to add there — and running it would fight the arrangement
        cell by cell. Every other workspace (this one when it floats, and all the hidden ones) keeps
        the P1 pass exactly as written, including the maximise branch.
        """
        area_cols, area_rows = self.area
        changed = 0
        for record in self.z_order:
            if record.workspace == self._workspace and self.is_tiled(record.workspace):
                continue
            if record.state is WindowState.MAXIMISED:
                filled = self.maximise(record)
                changed += int(filled)
                continue
            cols, rows = clamp_size(
                record.cols, record.rows, record.min_cols, record.min_rows, area_cols, area_rows
            )
            x, y = clamp_position(record.x, record.y, cols, rows, area_cols, area_rows)
            if (x, y, cols, rows) != record.geometry:
                changed += 1
            self._apply(record, x, y, cols, rows)
        changed += self.retile()
        if changed:
            self._publish()
        return changed

    def _release_record(self, record: WindowRecord) -> bool:
        """Hand one window back the geometry the tiler took, if the tiler ever took it (§11 P20)."""
        cached = record.floating_geometry
        if cached is None:
            return False
        record.floating_geometry = None
        if record.state is WindowState.MAXIMISED:
            record.restore_geometry = cached
            return False
        if record.geometry != cached:
            self._apply(record, *cached)
            return True
        return False

    def remember_floating_geometry(
        self, record: WindowRecord, x: int, y: int, cols: int, rows: int
    ) -> None:
        """Say what a window's floating rectangle *is*, for the case where no tiling invented it.

        Session restore is the only caller. A window that comes back onto a tiled workspace is
        cached by the reflow inside `open` — with the *cascade* slot the restore pass invented, not
        with the rectangle the file recorded. This overwrites that guess with the saved answer, so
        leaving tiling after a restart restores where the window really was, and the manager stays
        the only writer of window geometry (§4).
        """
        if record.id not in self._records or self.layout(record.workspace) != TILED:
            return
        record.floating_geometry = (max(0, x), max(0, y), max(1, cols), max(1, rows))

    def _apply(self, record: WindowRecord, x: int, y: int, cols: int, rows: int) -> None:
        record.set_geometry(x, y, cols, rows)
        window = record.widget
        if window is not None:
            window.apply_geometry(x, y, cols, rows)

    def _sync(self, record: WindowRecord) -> None:
        window = record.widget
        if window is not None:
            window.set_minimised(record.state is WindowState.MINIMISED)
            window.set_active(record is self._active)

    def _publish(self) -> None:
        self.windows_changed.publish(self)
