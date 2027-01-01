"""The application shell (§1). Kept small on purpose — anything desktop-specific lives in shell/services/."""

from __future__ import annotations

import asyncio
import signal
from typing import Optional

from textual.app import App
from textual.binding import Binding
from textual.geometry import Size
from textual.screen import Screen

from nhsd.apps.registry import AppCommandProvider
from nhsd.driver import NhsdLinuxDriver
from nhsd.settings import Config, default_config
from nhsd.shell import keymap
from nhsd.shell.context import DesktopContext
from nhsd.shell.toosmall import TooSmallScreen
from nhsd.shell.workspace import ToastHistory, WorkspaceScreen
from nhsd.util import osc52
from nhsd.util.i18n import _


class NhsdApp(ToastHistory, App[None]):
    """nhsd's one and only Textual application; `ToastHistory` first so every popup is tray history."""

    TITLE = "nhsd"  # the product name: never marked, never translated
    SUB_TITLE = "P8 desktop"

    ENABLE_COMMAND_PALETTE = True  # P3: the palette is the launcher; C3: the action surface too
    # §14 item 4's pin, unchanged by C3 (ruling R8): this stays the ONE app-level provider —
    # keys and launcher read the same `APPS` list (§3). The palette's *action* half lives on the
    # workspace screen (`WorkspaceScreen.COMMANDS`), per the C3 row in `architecture/README.md`.
    COMMANDS = {AppCommandProvider}

    # §11 P8: the one restart flag. `main()` re-execs nhsd after a run that ends with this set
    # True; every other exit route leaves it False, so restart is the same single shutdown
    # path with a remembered answer at the process boundary — never a second exit mechanism.
    restart_requested: bool = False

    CSS = """
    Screen {
        background: $surface;
    }
    """

    BINDINGS = [
        Binding("q", "quit_desktop", _("Quit nhsd"), priority=True),
    ]

    def __init__(
        self,
        config: Optional[Config] = None,
        *,
        debug: bool = False,
        config_source: str = "",
        config_warnings: tuple[str, ...] = (),
    ) -> None:
        super().__init__(driver_class=NhsdLinuxDriver)  # §7 lifecycle seam (nhsd/driver.py)
        self.config = config if config is not None else default_config()
        self.debug_mode = debug
        self.config_source = config_source
        self.config_warnings = tuple(config_warnings)
        # §6/§11 P7: services `main()` hands down; absent (tests) means *no session at all*.
        self.config_service = None
        self.session_service = None
        # §11 P16: the same for `.desktop` discovery — absent means *no host scan at all*.
        self.applications_service = None
        # None until the first evaluation: only a threshold crossing may push or pop (§7).
        self._too_small: Optional[bool] = None
        self.size_actions: list[str] = []
        self._signal_handlers: list[int] = []
        # C2 R7: the clash edges already announced (see `handle_bindings_clash`).
        self._clash_edges: set[tuple[int, str]] = set()

    def get_default_screen(self) -> Screen:
        """Without screen switching: `switch_screen` is unsafe before the stack settles in
        8.2.8, so the too-small state pushes on top of what this returns."""
        return WorkspaceScreen(
            self.config,
            debug=self.debug_mode,
            config_source=self.config_source,
            config_service=self.config_service,
            session_service=self.session_service,
            applications=self.applications_service,
        )

    def on_mount(self) -> None:
        self._evaluate_size(self.size)
        self._install_signal_handlers()
        for warning in self.config_warnings:
            # markup=False: a path may contain "[", and the service-composed `warning` is data.
            self.notify(warning, title=_("Configuration"), severity="warning", markup=False)

    def _install_signal_handlers(self) -> None:
        """§7: without these the pty came back raw (measured P1); removed on unmount."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # pragma: no cover - no loop, nothing to attach to
            return
        for signal_name in ("SIGHUP", "SIGTERM"):
            signal_number = getattr(signal, signal_name, None)
            if signal_number is None:  # pragma: no cover - platform without the signal
                continue
            try:
                # `interactive=False`: a dead SSH link has nobody to answer a veto (§7).
                loop.add_signal_handler(signal_number, self.action_quit_desktop, False)
            except (NotImplementedError, RuntimeError, OSError):  # pragma: no cover - not main thread
                continue
            self._signal_handlers.append(signal_number)

    def _remove_signal_handlers(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        for signal_number in self._signal_handlers:
            try:
                loop.remove_signal_handler(signal_number)
            except (NotImplementedError, RuntimeError, OSError):  # pragma: no cover
                pass
        self._signal_handlers.clear()

    def on_unmount(self) -> None:
        self._remove_signal_handlers()

    def handle_bindings_clash(self, clashed_bindings, node) -> None:
        """C2 R7: one note per clashing edge, never per keypress (Textual calls this hook on
        every press through the clashing chain). Edge-triggered and bounded bookkeeping lives in
        `shell/keymap.py::clash_note` — the `_watch_tiling` pattern — and the note rides the
        notification service, the same surfaces config warnings use (§5/§6: loud, named)."""
        note = keymap.clash_note(self._clash_edges, clashed_bindings, node)
        if note is None:
            return
        context = DesktopContext.for_app(self)
        if context is not None:
            context.notify.push(_("Keymap"), note, "warning", source="keymap")
        else:  # standalone (no mounted desktop): the app's own surface
            self.notify(note, title=_("Keymap"), severity="warning", markup=False)

    def action_quit(self) -> None:
        """Textual's built-in `ctrl+q` routes through nhsd's one shutdown path, veto included."""
        self.action_quit_desktop()

    def on_resize(self, event) -> None:
        self._evaluate_size(event.size)

    def _evaluate_size(self, size: Size) -> str:
        """Single point where the 80x24 floor is enforced (§7); only a threshold crossing may
        push or pop, so a twenty-event drag costs nothing (§7 repaint-storm trap)."""
        terminal = self.config.terminal
        too_small = size.width < terminal.min_cols or size.height < terminal.min_rows
        if too_small == self._too_small:
            return "noop"
        self._too_small = too_small
        self.use_command_palette = not too_small  # §4: nothing can open below the floor
        if too_small:
            self.size_actions.append("push")
            self.push_screen(TooSmallScreen(terminal.min_cols, terminal.min_rows, actual=size))
            return "push"
        if isinstance(self.screen, TooSmallScreen):
            self.size_actions.append("pop")
            self.pop_screen()
            return "pop"
        return "noop"

    def action_quit_desktop(self, interactive: bool = True) -> None:
        """The one shutdown path (§11 P7): `q`/`ctrl+q`/signals end here. 'Logout' means exit
        nhsd and hand the terminal back (§7) — never tear down the SSH session. The screen gets
        one veto (dirty changes, §5); the session save lives on the single teardown path every
        exit reaches, so `App.exit()` here is the whole goodbye."""
        if interactive:
            for screen in self.screen_stack:
                veto = getattr(screen, "quit_veto", None)
                if callable(veto) and veto():
                    return  # the dialog owns the decision; it saves, then re-enters exit
        self.exit()

    def copy_to_clipboard(self, text: str) -> None:
        """§11 P9: the desktop's clipboard seam replaces 8.2.8's unbounded BEL sequence — every
        framework-originated copy (focused `TextArea`/`Input` `ctrl+c`, screen mouse-selection
        `copy_text`) lands here: capped, ST-terminated, reported by size and never by content (§9).
        Accepted text also enters Textual's in-memory paste register (`_clipboard`), the delivered
        widgets' own `ctrl+v` machinery; nothing goes to disk, the session, or a log. Oversized
        text is refused whole — and never stored, not even in memory."""
        outcome = osc52.emit(self, text)
        if outcome.status is osc52.Status.COPIED:
            self._clipboard = text
            self._report_clipboard(
                _("Copied {size} bytes to the terminal clipboard").format(size=f"{outcome.payload_bytes:,}"), "info")
        elif outcome.status is osc52.Status.TOO_LARGE:
            self._report_clipboard(
                _("Selection is {size} bytes; the clipboard carries at most {limit} — copy less text").format(
                    size=f"{outcome.payload_bytes:,}", limit=f"{osc52.MAX_CLIPBOARD_BYTES:,}"), "warning")
        # EMPTY (no real selection) is a silent no-op: copying nothing is not a clipboard write.

    def _report_clipboard(self, message: str, severity: str) -> None:
        """Clipboard facts reach the user through the notification service (§5/§10); the message
        is size and decision only — copied text is never echoed into a toast or the history."""
        context = DesktopContext.for_app(self)
        if context is not None:
            context.notify.push(_("Clipboard"), message, severity, source="clipboard")
        else:  # standalone (headless tests with no mounted desktop): the app's own surface
            self.notify(message, title=_("Clipboard"),
                        severity="information" if severity == "info" else severity, markup=False)

    @property
    def is_too_small(self) -> bool:
        return bool(self._too_small)
