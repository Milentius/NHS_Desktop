"""Bottom strip (§2: taskbar.py).

P0 showed key hints only. P1 adds one button per managed window: which windows exist, which one is
active, and a click target to focus or restore it (§4). It is still a single row, still normal flow —
windows never overlap it (§4). P8 adds one non-window button to the row: `⏻ session`, the taskbar's
door to the session menu (restart / power, §11 P8) — the doc's "smallest thing that is discoverable".
P13 adds the second non-window button: the notification tray (`▲ n`), the visible half of §5's
"bounded history the shell can show in a tray panel". Since C2 ruling R3 it is the tray's door —
the `ctrl+b` chord is freed and a palette entry arrives with C3 (§7: mouse stays optional; here
the mouse is the shipped route).

The post-P23 enhancement opened the categorised start menu from this row: `◆ start` leads at the
bottom-left and `ClockChip` closes at the bottom-right. The layout refactor (owner's request,
2026-10-18) then moved the hint line up to the top bar's right section (`shell/panel.py:PanelHints`)
and rebalanced the row to `[ ◆ start · window buttons ⋯ · ⏻ session · ▲ n · clock ]`: Start stays
bottom-left, and the clock and the tray — notifications beside the clock — share the right end.
The 2026-12-01 enhancement added the workspace switcher to that right-end cluster, between the
tray and the clock: `[ ◆ start · window buttons ⋯ · ⏻ session · ▲ n · [ws] · clock ]`.
The 2026-12-03 relocation took `⏻ session` out of the row and up to the top panel's far right
(owner decision, recorded in `architecture/development-notes.md`: a machine-power door does not
belong one stray click from the window buttons): the row is
`[ ◆ start · window buttons ⋯ · ▲ n · [ws] · clock ]`, the affordance set of this file is exactly
those five, and the session's mouse door is now `shell/panel.py:SessionButton`.
`#window-buttons` is once again the row's only `1fr` child; everything fixed sits behind it, and
the right-hand chips together claim about 25–35 cells (the switcher's ten at the default two
entries, twenty at four — constant-width chips since 2026-12-04), so the window list — never a
chip — takes the squeeze at the §7 floor (see `WindowButtons`).
"""

from __future__ import annotations

import time
from typing import Iterable, Optional

from rich.markup import escape
from textual.containers import Horizontal
from textual.message import Message
from textual.widgets import Button, Static

from nhsd.settings import WorkspaceSettings
from nhsd.util.i18n import _
from nhsd.util.text import fit
from nhsd.wm.record import WindowRecord, WindowState

BUTTON_WIDTH = 14
# The key-hint line lived here from P0 until the layout refactor moved it to the top bar as
# `shell/panel.py:PanelHints`; the strip's right end now belongs to the tray and the clock.


class WindowButton(Static):
    """One window in the taskbar. Marker character carries state so it reads without colour."""

    DEFAULT_CSS = """
    WindowButton {
        width: auto;
        max-width: 14;
        height: 1;
        padding: 0 1;
    }
    WindowButton:hover {
        background: $boost;
    }
    WindowButton.active {
        background: $primary;
        color: $text;
        text-style: bold;
    }
    """

    class Clicked(Message):
        def __init__(self, record_id: str) -> None:
            super().__init__()
            self.record_id = record_id

    def __init__(self, record: WindowRecord) -> None:
        self.label = self._label_for(record, active=False)
        super().__init__(self.label)
        self.record_id = record.id

    def on_mouse_down(self, event) -> None:
        self.post_message(WindowButton.Clicked(self.record_id))

    # Deliberately not `_render`: Textual's Widget._render() is internal, and shadowing it with a
    # two-argument helper breaks every layout that touches this widget.
    @staticmethod
    def _label_for(record: WindowRecord, active: bool) -> str:
        if record.state is WindowState.MINIMISED:
            marker = "-"
        elif active:
            marker = "●"
        else:
            marker = "○"
        return f"{marker} {escape(fit(record.title, BUTTON_WIDTH - 2))}"

    def sync(self, record: WindowRecord, active: bool) -> None:
        self.set_class(active, "active")
        label = self._label_for(record, active)
        if label != self.label:  # §8: unchanged text emits no bytes over the wire
            self.label = label
            self.update(label)


class TrayButton(Static):
    """§11 P13: the notification tray affordance — the unread count, always visible.

    The marker glyph carries state so the row reads without colour (the `WindowButton`
    convention, §6); the number carries the magnitude. `▲` means *something is waiting*, `△`
    means the history is read — a count of zero with no marker difference would make the
    affordance look dead when it is merely clean.

    It is deliberately *not* a timer: the shell pushes `set_unread` from the notify service's
    existing `notifications_changed` signal, and the diff inside `set_unread` is §8's
    diff-before-update applied to the strip — an unchanged count emits no bytes. Since C2 ruling
    R3 the click is its door (the `ctrl+b` chord is freed; the palette entry arrives with C3), and
    the palette stays the registry's app list (§14 P3: the tray is not an application).
    """

    DEFAULT_CSS = """
    TrayButton {
        width: auto;
        height: 1;
        padding: 0 1;
    }
    TrayButton:hover {
        background: $boost;
    }
    """

    class Clicked(Message):
        """Post up, never act sideways (§1): the screen owns the history view."""

    def __init__(self) -> None:
        self._unread: Optional[int] = None  # None = never synced; the first sync always paints
        super().__init__(self._label(0))

    @staticmethod
    def _label(unread: int) -> str:
        marker = "▲" if unread else "△"
        return f"{marker} {unread}"

    def set_unread(self, unread: int) -> None:
        if unread == self._unread:
            return  # §8: a signal that changed nothing writes nothing
        self._unread = unread
        self.update(self._label(unread))

    def on_mouse_down(self, event) -> None:
        self.post_message(TrayButton.Clicked())


class StartButton(Static):
    """Post-P23 enhancement: the taskbar's door to the categorised start menu.

    The same shape as the panel's `SessionButton` and for the same reason — the button is only the
    discoverable affordance; what it opens is chosen and keyed inside the menu (§1: the strip
    owns clicks, the screen owns menus). It leads the row at the bottom-left, and `ctrl+p`
    stays the keyboard's door to the same registry list (§14: confirmed decisions own the
    keyboard — no new chord is invented here).
    """

    DEFAULT_CSS = """
    StartButton {
        width: auto;
        height: 1;
        padding: 0 1;
    }
    StartButton:hover {
        background: $boost;
    }
    """

    LABEL = "◆ " + _("start")

    class Clicked(Message):
        """Post up, never act sideways (§1): the screen owns menus, the strip owns clicks."""

    def __init__(self) -> None:
        super().__init__(self.LABEL)

    def on_mouse_down(self, event) -> None:
        self.post_message(StartButton.Clicked())


class ClockChip(Static):
    """Post-P23 enhancement: the clock at the bottom-right of the strip.

    Moved from the top panel, not duplicated: `DesktopPanel` no longer paints a time. It keeps
    the panel's own discipline exactly — `time.strftime` behind a `build_text`, a stored last
    text so a tick that changed nothing writes nothing (§8), and an `updates` counter tests can
    read instead of watching the wall clock. And it holds no timer: `WorkspaceScreen`'s one
    existing `nhsd-clock` interval pushes `refresh_text` here, the `TrayButton.set_unread`
    convention — this file owning a `set_interval` would break §11 P13's two-interval rule.
    """

    DEFAULT_CSS = """
    ClockChip {
        width: auto;
        height: 1;
        padding: 0 1;
    }
    """

    def __init__(self) -> None:
        super().__init__("")
        self._last_text = ""
        self.updates = 0

    def build_text(self) -> str:
        return time.strftime("%H:%M:%S")

    def refresh_text(self) -> None:
        text = self.build_text()
        if text == self._last_text:
            return  # diff-before-update: a tick that changed nothing emits no bytes
        self._last_text = text
        self.updates += 1
        self.update(text)


class WorkspaceSwitcher(Horizontal):
    """Post-P23 enhancement (2026-12-01): the taskbar's workspace switcher — the discovery half
    of a feature that worked but was invisible.

    One entry per workspace (`shell.workspaces`, 1–4), each showing its number; the current one
    bracketed so the state reads *without colour* — the `WindowButton`/`TrayButton` marker
    convention (§6), and the fixed answer to NHSD painting into terminals nobody has seen: a
    colour-only marker can arrive unreadable with no feedback that it failed, a bracket cannot.
    Every entry occupies the *same three cells* (2026-12-04): the current workspace renders `[N]`,
    the others render `N` padded a space each side, so selecting a workspace moves the marker
    inside a fixed box and never the box — a bracketed chip used to be two columns wider than its
    bare siblings, and the row shifted horizontally on every switch (owner, live on solaris;
    `test_workspace.WorkspaceSwitcherTest.test_switching_workspaces_moves_no_chip`).
    Colours come from `workspace.ws<N>_bg`/`_fg` — defaults only, deliberately unchecked for
    contrast; the bracket keeps working through any pair the user chooses.

    A click posts `Switched` up to the screen (§1: the strip owns clicks, the screen owns state)
    and the screen runs *exactly* the action the keyboard bindings run
    (`WorkspaceScreen.action_switch_workspace`) — one mechanism, never two. An empty workspace's
    entry is still painted and still clickable: absence would read as "no workspace three", and
    that is a lie about state. With a single-workspace desktop the row shows exactly one bracketed
    `1` — there is no choice to offer, and clicking the current workspace is a no-op through the
    WM's own range/identity check, not a second rule here.

    Like every chip in this strip it holds no timer: `WorkspaceScreen._sync_taskbar` pushes
    `(current, count)` on the existing `windows_changed`/`config.changed` events, `display` follows
    `workspace.show_switcher` live, and the diff inside `sync` is §8's unchanged-text-emits-nothing
    applied to labels and colours. The entries are the framework `Button` (not a new widget class),
    collapsed to the strip's one row by the CSS below: 8.2.8's `Button` ships a `tall` top/bottom
    border on `-style-default`, which is what makes a bare Button three to five rows; `border:
    none !important` plus zero padding and `min-width: 0` land it at exactly one (measured — the
    `.-textual-compact` trick in Button's own stylesheet).
    """

    DEFAULT_CSS = """
    WorkspaceSwitcher {
        width: auto;
        height: 1;
    }
    WorkspaceSwitcher > Button {
        height: 1;
        min-height: 1;
        width: auto;
        min-width: 0;
        padding: 0 0;
        border: none !important;
    }
    """

    class Switched(Message):
        """Post up, never act sideways (§1): the screen owns the workspace switch."""

        def __init__(self, index: int) -> None:
            super().__init__()
            self.index = index

    def __init__(self) -> None:
        super().__init__()
        self._buttons: list[Button] = []
        # Diff-before-update memory (§8): one tuple per slot, plus the visibility gate.
        self._painted: list[tuple[str, str, str]] = []
        self._pending: Optional[tuple[int, int, WorkspaceSettings]] = None

    def on_mount(self) -> None:
        if self._pending is not None:
            current, count, settings = self._pending
            self._pending = None
            self.sync(current, count, settings)

    def sync(self, current: int, count: int, settings: WorkspaceSettings) -> None:
        """Paint `count` entries with `current` bracketed (all entries at the bracket's width),
        in the settings' colours. Event-driven only — the screen calls this from `_sync_taskbar`,
        never a timer (§11 P13's rule)."""
        self.display = settings.show_switcher
        if not self.is_attached:
            # The Taskbar's own start-up lesson (the §0 P7 measurement): a sync can land before
            # compose has mounted this widget; `is_mounted` lies, `is_attached` is the question
            # `mount()` will ask. Remember, flush in `on_mount`, last write wins.
            self._pending = (current, count, settings)
            return
        colours = [
            (settings.ws1_bg, settings.ws1_fg),
            (settings.ws2_bg, settings.ws2_fg),
            (settings.ws3_bg, settings.ws3_fg),
            (settings.ws4_bg, settings.ws4_fg),
        ]
        while len(self._buttons) > count:
            self._buttons.pop().remove()
            self._painted.pop()
        while len(self._buttons) < count:
            button = Button("", name=f"workspace-{len(self._buttons) + 1}")
            # The strip's chips are never keyboard stops (`WindowButton` here and the panel's
            # `SessionButton` are Statics; the WM's `tab` cycle and the app's chords own the
            # keyboard). 8.2.8 keeps
            # `can_focus` an instance attribute, so the framework Button honours the house rule
            # without a subclass: a click switches, focus stays where it was — pinned by
            # `test_workspace.WorkspaceSwitcherTest.test_a_click_leaves_the_keyboard_where_it_was`.
            button.can_focus = False
            self._buttons.append(button)
            self._painted.append(("", "", ""))
            self.mount(button)
        for index, button in enumerate(self._buttons):
            # 2026-12-04: constant width. The bracket marks the current chip; every other chip is
            # padded to the same 3 cells so no switch changes any chip's box and nothing re-layouts.
            label = f"[{index + 1}]" if index == current else f" {index + 1} "
            bg, fg = colours[index] if index < 4 else ("ansi_white", "ansi_black")
            painted = self._painted[index]
            if label != painted[0]:
                button.label = label
            if (bg, fg) != painted[1:]:
                button.styles.background = bg
                button.styles.color = fg
            self._painted[index] = (label, bg, fg)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        index = self._buttons.index(event.button)
        self.post_message(WorkspaceSwitcher.Switched(index))


class WindowButtons(Horizontal):
    DEFAULT_CSS = """
    WindowButtons {
        width: 1fr;
        /* §11 P23: the floor the squeeze at 100 columns taught, and the layout refactor kept it.
           The hint line — the row's long, intrinsically ~95-cell child — moved to the top bar, so
           every fixed thing left here is `◆ start` (9) plus the right-hand chips `▲ n` (5), the
           workspace switcher (10 at the two-workspace default, 20 at four — every chip is the
           bracket's width since the 2026-12-04 shift fix, so this no longer wobbles with the
           selection) and the clock (10), plus 4 cells of padding — the two-button floor fits
           with room to spare (re-measured 2026-12-04 with the fixed-width chips, five windows,
           default config: this area is 44 cells at the 80-column floor, 64 at
           100, 104 at 140, 164 at 200). P23's lesson stands: the window list, never a chip,
           takes the squeeze — slack still flows here, anything past the floor clips here in order
           of opening, and the keyboard cycle (`tab`) reaches every window whatever the strip can
           show. */
        min-width: 28;
        height: 1;
        overflow-x: hidden;
    }
    WindowButtons > Static {
        height: 1;
    }
    """


class Taskbar(Horizontal):
    """Container so window buttons and chips share one row without overlaying anything."""

    DEFAULT_CSS = """
    Taskbar {
        width: 1fr;
        height: 1;
        padding: 0 1;
        background: $panel;
        color: $foreground;
    }
    """

    def __init__(
        self,
        show_clock: bool = True,
        workspace_settings: Optional[WorkspaceSettings] = None,
    ) -> None:
        super().__init__()
        self.buttons_area = WindowButtons(id="window-buttons")
        self.tray = TrayButton()
        # Post-P23 enhancement: `shell.show_clock` moved with the clock — the same key, the same
        # restart-only semantics, now gating the strip below instead of the panel above. The
        # default keeps every direct `Taskbar()` construction (tests, embedders) a whole desktop.
        self.clock = ClockChip() if show_clock else None
        # Post-P23 enhancement (2026-12-01): the workspace switcher, always composed (so the
        # affordance set stays fixed and §4's compose-once rule holds), *visible* per
        # `workspace.show_switcher` — the display gate is what makes the setting LIVE where the
        # clock's compose gate made `show_clock` RESTART. The settings section object is the live
        # one (`Config` is mutated in place by the settings path, §6), so `sync` re-reads colours
        # and the gate on every event without a second copy.
        self.switcher = WorkspaceSwitcher()
        self._workspace_settings = workspace_settings or WorkspaceSettings()
        self._buttons: dict[str, WindowButton] = {}
        # P7: a sync landing before `#window-buttons` truly exists — mid start-up, or after a
        # prune, where `mount()` raises on its own `is_attached` check and `is_mounted` is no
        # help because it stays stale-True (§0) — is remembered here and flushed by `on_mount`.
        self._pending_sync: tuple[tuple[WindowRecord, ...], str | None] | None = None

    def compose(self):
        # The post-2026-12-03 row: `[ ◆ start · window buttons ⋯ · ▲ n · [ws chips] · clock ]`.
        # Start leads so the menu's door stays the bottom-left corner. The hint line left for
        # the top bar; everything fixed now sits behind the row's single `1fr` child
        # (`#window-buttons`), and the tray, the switcher and the clock claim the right end —
        # reachable at the §7 floor, with the window list taking the squeeze instead (§11 P23's
        # doctrine, see `WindowButtons`). The tray answers "notifications beside the clock":
        # `▲ n` sits left of the workspace chips, and the clock closes the row right (the
        # 2026-12-01 record in `architecture/development-notes.md` places the switcher between
        # them, inside the measured budget: `workspace.show_switcher` hides it by `display`,
        # which is why the compose set is constant). The `⏻ session` chip is gone from this
        # row by the 2026-12-03 relocation — the affordance set pinned in
        # `tests/test_architecture.py` is the five below, and the session door lives in
        # `shell/panel.py` at the screen's top-right corner.
        yield StartButton()
        yield self.buttons_area
        yield self.tray
        yield self.switcher
        if self.clock is not None:
            yield self.clock

    def on_mount(self) -> None:
        if self._pending_sync is not None:
            records, active_id = self._pending_sync
            self._pending_sync = None
            self.sync_windows(records, active_id)

    # -- the strip's own surface ------------------------------------------------------

    def sync_workspaces(self, current: int, count: int) -> None:
        """Post-P23 enhancement (2026-12-01): push the workspace state into the switcher.

        The same one-way hand as `set_unread`: the WM owns which workspace is shown and how many
        exist, the screen forwards the pair on every `windows_changed`/`config.changed`, and the
        switcher diffs. No timer, no poll, and the strip never asks the WM anything (§1).
        """
        self.switcher.sync(current, count, self._workspace_settings)

    def set_unread(self, unread: int) -> None:
        """P13: the shell's one-way hand of the notify service's unread count (§8: event-driven).

        Nothing here polls, counts, or remembers: the service owns the state, the workspace
        pushes the number on every `notifications_changed`, and `TrayButton` diffs it.
        """
        self.tray.set_unread(unread)

    def refresh_clock(self) -> None:
        """Post-P23 enhancement: the workspace's one existing clock tick lands here (§8).

        No timer lives in or under this strip: `WorkspaceScreen._on_tick` calls through, the
        chip diffs its own text, and a `show_clock=False` desktop has nothing to refresh.
        """
        if self.clock is not None:
            self.clock.refresh_text()

    # -- P1 window list ------------------------------------------------------------

    def sync_windows(self, records: Iterable[WindowRecord], active_id: str | None) -> None:
        """Add, update and remove buttons so the strip can never hold a stale window (§4).

        Order is order-of-opening and deliberately does *not* follow z-order: a taskbar that
        reshuffles every time focus moves makes click targets move under the cursor.
        """
        if not self.buttons_area.is_attached:
            # Called mid-start-up or mid-prune: `is_mounted` is not the guard — it stays stale-True
            # after a prune (the §0 P7 measurement), while `mount()` itself raises exactly when not
            # *attached*. So ask the question the mount will ask, keep the newest view, and flush
            # it when `on_mount` lands (§8's one-sync-per-change makes last-write-wins correct).
            self._pending_sync = (tuple(records), active_id)
            return
        seen: set[str] = set()
        for record in records:
            seen.add(record.id)
            button = self._buttons.get(record.id)
            if button is None:
                button = WindowButton(record)
                self._buttons[record.id] = button
                self.buttons_area.mount(button)
            button.sync(record, record.id == active_id)
        for record_id in list(self._buttons):
            if record_id not in seen:
                button = self._buttons.pop(record_id)
                button.remove()

    def window_count(self) -> int:
        return len(self._buttons)
