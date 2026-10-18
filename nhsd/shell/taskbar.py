"""Bottom strip (§2: taskbar.py).

P0 showed key hints only. P1 adds one button per managed window: which windows exist, which one is
active, and a click target to focus or restore it (§4). It is still a single row, still normal flow —
windows never overlap it (§4). P8 adds one non-window button to the row: `⏻ session`, the taskbar's
door to the session menu (restart / power, §11 P8) — the doc's "smallest thing that is discoverable".
P13 adds the second non-window button: the notification tray (`▲ n`), the visible half of §5's
"bounded history the shell can show in a tray panel". Its keyboard door is `ctrl+b`; the click is
the optional courtesy (§7: mouse stays optional).

Post-P23 enhancement (the categorised start menu): the row grows at both ends and keeps its middle.
`◆ start` leads at the bottom-left and `ClockChip` closes at the bottom-right —
`[ Start ] …window buttons… [ ⏻ session · hints · clock ]` — still one row, still normal flow, no
dock. The hint line became the strip's second `1fr` child so the clock can never be squeezed off by
its tail; everything else keeps its P13/P23 placement and floor (see `WindowButtons`).
"""

from __future__ import annotations

import time
from typing import Iterable, Optional

from rich.markup import escape
from textual.containers import Horizontal
from textual.message import Message
from textual.widgets import Static

from nhsd.util.i18n import _
from nhsd.util.text import fit
from nhsd.wm.record import WindowRecord, WindowState

# P3 turned the palette into the launcher (§11), so this names `ctrl+p` rather than the three app keys:
# one hint that reaches every app, and the direct keys stay documented in the `?` overlay. At the 80x24
# floor the row also carries the config path, so the hint line has to stay short (§7).
HINTS = _("[b]q[/] quit · [b]?[/] help · [b]ctrl+p[/] apps · [b]ctrl+r[/] run")
BUTTON_WIDTH = 14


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


class TaskbarHints(Static):
    DEFAULT_CSS = """
    TaskbarHints {
        /* Post-P23 enhancement: the second `1fr` child (measured on 8.2.8). While this row was
           `width: auto` its ~95-cell intrinsic tail ran past the screen edge, and any fixed chip
           placed after it — the clock — left the strip at 80 columns. As `1fr` it absorbs its
           share of slack and clips *inside its own box*: the window-button floor and the clock
           hold at every width, and the hint yields its tail exactly as before, one cell earlier. */
        width: 1fr;
        height: 1;
        overflow-x: hidden;
    }
    """

    def __init__(self) -> None:
        super().__init__(HINTS)
        self._source = ""
        self._debug = False
        # P7: which workspace is on screen. None until the shell says so — a single-workspace
        # desktop (the WM default, and every pre-P7 test) shows no indicator at all.
        self._workspace: Optional[tuple[int, int]] = None

    def set_context(self, *, source: str | None, debug: bool) -> None:
        """Show which config file is in force — the first thing to check when settings look ignored."""
        # The path in `source` is machine data (§9) and is escaped for display below; only the
        # fallback *word* is a fixed UI label.
        self._source = str(source) if source else _("defaults only")
        self._debug = debug
        self.refresh_text()

    def set_workspace(self, index: int, count: int) -> None:
        """Name the workspace the buttons belong to (§4: taskbar state follows the active one).

        §11 P20 tried adding a `· tiled` marker here and took it out again, measured: `#window-buttons`
        is the row's only `1fr` child, so every word appended to the auto-sized hint line is a cell
        taken from the window buttons — at 100 columns the strip already shows one truncated button,
        and the marker erased it. The arrangement is therefore said by the keys (`?`), by the
        notification when tiling is refused, and by the session file, not by this row; the squeeze the
        marker exposed was recorded for §11 P23's taskbar pass — P23 gave the button strip its
        two-button floor (`WindowButtons` CSS), which is what lets the hint keep yielding its tail.
        """
        self._workspace = (index, count) if count > 1 else None
        self.refresh_text()

    def build_text(self) -> str:
        marker = f" [yellow]{_('debug')}[/]" if self._debug else ""
        head = ""
        if self._workspace is not None:
            index, count = self._workspace
            head = _("[b]ws {current}/{total}[/b] · ").format(current=index + 1, total=count)
        return f"{head}{HINTS} · " + _("cfg:") + f"[dim]{escape(self._source)}[/dim]{marker}"

    def refresh_text(self) -> None:
        self.update(self.build_text())


class SessionButton(Static):
    """§11 P8: the taskbar's door to the session menu (restart / suspend / reboot / power off).

    One small button, because the actions behind it are *chosen in a menu and confirmed naming
    the machine* — the affordance only has to be discoverable. `ctrl+delete` opens the same menu
    without the mouse (§7: mouse optional), and `widgets/keyhelp.py` documents both.
    """

    DEFAULT_CSS = """
    SessionButton {
        width: auto;
        height: 1;
        padding: 0 1;
    }
    SessionButton:hover {
        background: $boost;
    }
    """

    LABEL = "⏻ " + _("session")

    class Clicked(Message):
        """Post up, never act sideways (§1): the screen owns menus, the strip owns clicks."""

    def __init__(self) -> None:
        super().__init__(self.LABEL)

    def on_mouse_down(self, event) -> None:
        self.post_message(SessionButton.Clicked())


class TrayButton(Static):
    """§11 P13: the notification tray affordance — the unread count, always visible.

    The marker glyph carries state so the row reads without colour (the `WindowButton`
    convention, §6); the number carries the magnitude. `▲` means *something is waiting*, `△`
    means the history is read — a count of zero with no marker difference would make the
    affordance look dead when it is merely clean.

    It is deliberately *not* a timer: the shell pushes `set_unread` from the notify service's
    existing `notifications_changed` signal, and the diff inside `set_unread` is §8's
    diff-before-update applied to the strip — an unchanged count emits no bytes. Its keyboard
    door is `ctrl+b` on the workspace screen, and the palette stays the registry's app list
    (§14 P3: the tray is not an application).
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

    The same shape as `SessionButton` and for the same reason — the button is only the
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


class WindowButtons(Horizontal):
    DEFAULT_CSS = """
    WindowButtons {
        width: 1fr;
        /* §11 P23: the floor the squeeze at 100 columns taught — and the post-P23 enhancement
           kept it, measured. `#window-buttons` was the strip's only `1fr` child while the tray
           chip, `⏻ session` and the hint line were `width: auto`, so with several windows open
           the hint's intrinsic width took the row down to one truncated button (measured: 1 cell
           at 80 columns, 11 at 100, five windows). P23's floor of two full buttons (2 ×
           BUTTON_WIDTH) still holds; the enhancement moved the yielding from the screen edge to
           `TaskbarHints`' own `1fr` box so the new clock chip keeps its reach, and with two `1fr`
           children the leftover divides evenly — measured 28/15 cells at the 80-column floor
           (the floor clamps, the hint absorbs), 51/52 at 140, 81/82 at 200. Slack still flows
           here, anything past the floor clips here in order of opening, and the keyboard cycle
           (`tab`) reaches every window whatever the strip can show. */
        min-width: 28;
        height: 1;
        overflow-x: hidden;
    }
    WindowButtons > Static {
        height: 1;
    }
    """


class Taskbar(Horizontal):
    """Container so window buttons and hints share one row without overlaying anything."""

    DEFAULT_CSS = """
    Taskbar {
        width: 1fr;
        height: 1;
        padding: 0 1;
        background: $panel;
        color: $foreground;
    }
    """

    def __init__(self, show_clock: bool = True) -> None:
        super().__init__()
        self.hints = TaskbarHints()
        self.buttons_area = WindowButtons(id="window-buttons")
        self.tray = TrayButton()
        # Post-P23 enhancement: `shell.show_clock` moved with the clock — the same key, the same
        # restart-only semantics, now gating the strip below instead of the panel above. The
        # default keeps every direct `Taskbar()` construction (tests, embedders) a whole desktop.
        self.clock = ClockChip() if show_clock else None
        self._buttons: dict[str, WindowButton] = {}
        # P7: a sync landing before `#window-buttons` truly exists — mid start-up, or after a
        # prune, where `mount()` raises on its own `is_attached` check and `is_mounted` is no
        # help because it stays stale-True (§0) — is remembered here and flushed by `on_mount`.
        self._pending_sync: tuple[tuple[WindowRecord, ...], str | None] | None = None

    def compose(self):
        # The post-P23 row: `[ ◆ start · ▲ n · window buttons ⋯ · ⏻ session · hints · clock ]`.
        # Start leads so the menu's door is the bottom-left corner; the fixed chips before the
        # `1fr` strips (`#window-buttons`, then the hint line) cannot be squeezed off-screen by
        # a long window list or a long config path (§7 floor), and the clock closes the row right.
        yield StartButton()
        yield self.tray
        yield self.buttons_area
        yield SessionButton()
        yield self.hints
        if self.clock is not None:
            yield self.clock

    def on_mount(self) -> None:
        if self._pending_sync is not None:
            records, active_id = self._pending_sync
            self._pending_sync = None
            self.sync_windows(records, active_id)

    # -- P0-compatible surface -----------------------------------------------------

    def set_context(self, *, source: Optional[str], debug: bool) -> None:
        self.hints.set_context(source=source, debug=debug)

    def set_workspace(self, index: int, count: int) -> None:
        """P7: which workspace the buttons below belong to (§4: taskbar follows the active one)."""
        self.hints.set_workspace(index, count)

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

    def build_text(self) -> str:
        """Kept from P0: the hint line, for tests and for a one-call snapshot of the strip."""
        return self.hints.build_text()

    def refresh_text(self) -> None:
        self.hints.refresh_text()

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
