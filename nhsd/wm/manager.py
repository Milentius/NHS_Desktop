"""The window manager: policy and orchestration (§4: wm/manager.py).

Owns the record list, the desktop area, clamping, z-order, focus and minimise/maximise transitions.
It is the only place that touches both a `WindowRecord` (model) and its `Window` (view), so geometry
has exactly one authority. UI fan-out uses `textual.signal` — the single sanctioned broadcast
mechanism (§1); there is no event bus.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from textual.signal import Signal
from textual.widget import Widget

from nhsd.wm.geometry import (
    DEFAULT_SIZE,
    MINIMUM_SIZE,
    cascade,
    clamp_geometry,
    clamp_position,
    clamp_size,
)
from nhsd.wm.record import WindowRecord, WindowState
from nhsd.wm.window import Window, WindowLayer

if TYPE_CHECKING:  # pragma: no cover - typing only: the WM never imports the app layer at runtime
    from nhsd.apps import AppSpec
    from nhsd.shell.context import DesktopContext


class WindowManager:
    def __init__(self, layer: WindowLayer, workspaces: int = 1) -> None:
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
                record.workspace = last
        for index in list(self._workspace_active):
            if index > last:
                self._workspace_active.pop(index, None)
        if self._workspace > last:
            self.switch_workspace(last)
        else:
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
        )
        window = Window(record, content)
        record.widget = window
        record.content = content
        self._records[record.id] = record
        self._stack.append(record.id)

        await self._layer.mount(window)
        window.set_offscreen(target != self._workspace)
        self._apply(record, x, y, cols, rows)
        if target == self._workspace:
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
        default_cols, default_rows = spec.default_size or DEFAULT_SIZE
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
            self.focus_next_available()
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
        record.workspace = index
        window = record.widget
        if window is not None:
            window.set_offscreen(index != self._workspace)
        if was_active:
            self._active = None
            self.focus_next_available()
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
            # §4's promise is "the window under the click owns the keyboard" — measured on a real
            # pty, pressing the border of the window that is *already* active made Textual drop
            # focus (the border is not focusable) while this early branch skipped re-focusing, so
            # the keyboard went nowhere until the next activation. Re-assert it; `initial_focus`
            # on the widget that already has it is a no-op.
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
        """tab / shift-tab through the visible windows of *this* workspace (§4 keyboard)."""
        candidates = self._visible_here()
        if not candidates:
            return None
        if self._active not in candidates:
            self.focus(candidates[0])
            return candidates[0]
        index = candidates.index(self._active)
        target = candidates[(index + delta) % len(candidates)]
        self.focus(target)
        return target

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
        self._publish()
        return True

    def restore(self, record: WindowRecord) -> bool:
        """Come back from MINIMISED, or collapse from MAXIMISED."""
        if not record.restore():
            return False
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
        """
        area_cols, area_rows = self.area
        if not record.maximise(area_cols, area_rows):
            return False
        self._apply(record, record.x, record.y, record.cols, record.rows)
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
        """
        area_cols, area_rows = self.area
        changed = 0
        for record in self.z_order:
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
        if changed:
            self._publish()
        return changed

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
