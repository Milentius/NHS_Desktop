"""Embedded terminal (§11 P7 window, §11 P11 screen).

This is what "Terminal" means in nhsd: an ordinary NHSD window — title bar, taskbar entry,
`ctrl+w`, WM geometry, the whole lifecycle — that talks to a real shell running on a real
pty. Selecting it never hands the user's terminal over, never suspends the desktop, and
cannot lose the way back: the desktop painted this window, and closing it returns to the
desktop because nothing else was ever left. That is the acceptance §11 P7 sets against
P5's 5a door, and P11 keeps every inch of it.

P11 adds the half §5's "real path" named and P10 built: with the model running, the pty
reader's bytes go to `nhsd.term.Parser`, rows are painted by **one** widget
(`surface.ScreenSurface` — rows are cells, never per-cell widgets), keys leave as the
classic bytes a real wire can carry, and a resize drives `TIOCSWINSZ` *and* the model's
own resize in one step. Colour passes through downgraded to the §6 tier detected for the
host's terminal, and the child's `TERM` is capped by the same tier: the window never
asks a program for colours it cannot show (§11 P11: nothing raw-RGB at `TERM=xterm`).

The P7 **line mode remains shipped as the fallback** — `terminal.mode = "line"` gives
exactly the old window: bounded log, escape filter, one line per enter, `TERM=dumb` for
the child. §11 P11 was owed a decision ("does 5b-lite stay shipped or become a config
path"): it stays shipped and honest, because the cooperative-program contract P7 proved
— a dumb-terminal world where full-screen clients cannot scribble over anything — still
needs a door when no model may run; what changed is that it is no longer the *only*
face the window has.

Like the P5 original, this file spawns nothing itself: the view only ever talks to
`LauncherService` (§1 rule 2: services own the outside world, argv executes in exactly
one place).
"""

from __future__ import annotations

import asyncio
import os
from typing import Optional

from rich.markup import escape
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Input, RichLog, Static

from nhsd.apps.terminal.surface import ScreenSurface
from nhsd.services.launcher import LauncherService, Launch, ProcessState
from nhsd.services.theme import Capability, detect_capability
from nhsd.settings import LauncherSettings, TERMINAL_MODES
from nhsd.term import TERM as MODEL_TERM
from nhsd.util.i18n import _

#: The line window's chrome rows around the log: note + input + status. The pty's size is
#: the log's, and this number is the only place that knows the layout's cost.
CHROME_ROWS = 3

#: The screen window's chrome rows: note + status. The keyboard belongs to the surface
#: itself (§11 P11), so the line window's input row is gone and the surface gets exactly
#: the rows the model is sized to.
SCREEN_CHROME_ROWS = 2

#: Both text lines must fit the DEFAULT window's content width — measured 40 cells at
#: `geometry.DEFAULT_SIZE` (48 minus borders and the Input's own padding), and neither a
#: one-row `Static` nor an `Input` renders a second wrapped line (§0 P7: the placeholder
#: that "never appeared on the real terminal" was this, not a routing bug).
INTRO = "[dim]" + _("real pty · one line per enter") + "[/dim]"
INTRO_SCREEN = "[dim]" + _("real pty · screen model") + "[/dim]"


def shell_argv() -> tuple[str, ...]:
    """The program the terminal starts: the user's own `$SHELL`, else `/bin/sh` (§9: argv, not a
    command string). The P5 picker's source of truth, reused — no second answer to "which shell"."""
    return (os.environ.get("SHELL") or "/bin/sh",)


def child_terminal(capability: Capability) -> tuple[str, dict[str, str]]:
    """What `TERM` (plus friends) the child is told, per the §6 tier of the *host*.

    §11 P10's recorded decision is that the model's claim ceiling is `xterm-256color`
    (the `nhsd.term.TERM` constant — an xterm-family subset); §11 P11's rule is that a
    tier is never advertised above what the renderer can show. The two compose exactly
    this way: at the 256 tier and above the child gets the model's claim; at the 8/16
    floor it gets `xterm` — a strict subset of the same family's claims (line-drawing,
    cursor addressing, the alternate screen: all still honoured by model and renderer),
    and `COLORTERM=truecolor` only when the host was *detected* truecolour. Nothing
    else claims a feature its tier cannot deliver.
    """
    if capability is Capability.TRUECOLOR:
        return MODEL_TERM, {"COLORTERM": "truecolor"}
    if capability is Capability.EIGHT_BIT:
        return MODEL_TERM, {}
    return "xterm", {}  # STANDARD / NONE: the honest 8/16-colour claim


class TerminalView(Vertical):
    """A live shell session inside a desktop window — as a screen, or as lines."""

    window_title = _("Terminal")

    DEFAULT_CSS = """
    TerminalView {
        width: 1fr;
        height: 1fr;
    }
    TerminalView > #terminal-note {
        height: 1;
        padding: 0 1;
    }
    TerminalView > RichLog {
        width: 1fr;
        height: 1fr;
    }
    TerminalView > ScreenSurface {
        width: 1fr;
        height: 1fr;
    }
    TerminalView > Input {
        height: 1;
    }
    TerminalView > #terminal-status {
        height: 1;
        padding: 0 1;
    }
    """

    # `ctrl+w` is the WM's close chord and — exactly as in the P6 editor — the focused text
    # widget consumes it (Input: cut-word-right, measured against 8.2.8's `Input.BINDINGS`;
    # the surface never forwards it at all: it is on the desktop's owned list). Priority
    # reclaims it for the window close and posts the window's own message, so the
    # taskbar/x/ctrl+w/dialog all still pass through the single path (§1).
    BINDINGS = [
        Binding("ctrl+w", "close_window_request", _("Close"), priority=True),
    ]

    #: The note line: what this window is, at 1 row, at the 30-column minimum (§0 P4 lesson:
    #: every child of this view is height 1 or 1fr, or it silently pushes the row below off-frame).
    #: §11 P21: the app name stays as spelled; the descriptive tail is the marked label.
    NOTE = "[b]" + _("Terminal") + "[/b] [dim]" + _("· pty · line mode") + "[/dim]"
    NOTE_SCREEN = "[b]" + _("Terminal") + "[/b] [dim]" + _("· pty · screen model") + "[/dim]"

    def __init__(
        self,
        launcher: LauncherService,
        settings: Optional[LauncherSettings] = None,
        *,
        argv: Optional[tuple[str, ...]] = None,
        mode: str = "screen",
        capability: Optional[Capability] = None,
    ) -> None:
        super().__init__()
        self._launcher = launcher
        self._settings = settings or LauncherSettings()
        self._argv = tuple(argv) if argv is not None else shell_argv()
        self._mode = mode if mode in TERMINAL_MODES else "screen"
        if capability is None and self._mode == "screen":
            capability = detect_capability()  # §7: never trust `TERM` alone
        self._capability = capability or Capability.STANDARD
        self._launch: Optional[Launch] = None
        self._surface: Optional[ScreenSurface] = None
        self._session_claim: str = ""
        self._cursor_out = 0
        self._last_status = ""
        # Spawn survives a workspace switch (the task, not a widget worker), but *close* must not
        # leave a child that was born after its window died: this flag reaps that race (§11 P7).
        self._window_closed = False
        self._exit_seen = False
        self._model_note = ""  # set when the surface latches a model failure

    # -- structure --------------------------------------------------------------------

    @property
    def mode(self) -> str:
        return self._mode

    def child_environment(self) -> str:
        """§11 P13 / §9 audit hook: what *this window's pty child* is told about its terminal.

        The two faces make two different claims, and this reports each honestly — the spawn's
        own source, never a guess: the screen face passes `child_terminal`'s per-tier `TERM`
        (plus `COLORTERM` at truecolour) into `launch_pty`; the line face passes *nothing* and
        so gets the launcher's `PTY_TERM` — P7's `TERM=dumb`, the contract §0's P7 addendum
        keeps ("with no screen model we must not hand the child an environment that tells it a
        screen exists"). A new window after a settings change carries the *new* tier; this
        window's claim never drifts under it (§11 P11's note).
        """
        from nhsd.services.launcher import PTY_TERM  # local import: read-only, keeps module deps flat

        if self._mode == "screen":
            term, extra = child_terminal(self._capability)
            colorterm = extra.get("COLORTERM", "unset")
            return f"TERM={term} COLORTERM={colorterm} · {self._mode} · tier {self._capability.value}"
        return f"TERM={PTY_TERM} COLORTERM=unset · {self._mode} · no model, dumb per P7"

    def compose(self):
        yield Static(
            self.NOTE_SCREEN if self._mode == "screen" else self.NOTE, id="terminal-note"
        )
        if self._mode == "screen":
            # ONE widget for the whole screen (§8: rows are cells, never per-cell
            # widgets); its size is the model's size (§7: never assume — the view
            # measures it and drives both the ioctl and `Screen.resize`).
            surface = ScreenSurface(
                rows=1,
                cols=20,
                capability=self._capability,
                write=self._write_to_child,
                on_osc52=self._child_osc52,
                id="terminal-screen",
            )
            self._surface = surface
            yield surface
        else:
            yield RichLog(
                max_lines=max(10, self._settings.output_lines),
                min_width=10,
                markup=False,  # §9: a child's output is data; it cannot style itself into the desktop
                wrap=False,
                auto_scroll=True,
                id="terminal-log",
            )
            # 27 chars: it must fit the default window's input row, and the class matters more
            # than the length — Textual's `Input` is a height-3 box whose two-row `tall` border
            # swallows a `height: 1` override whole, leaving *zero* content rows (§0 P7).
            entry = Input(placeholder=_("enter sends · ctrl+w closes"), id="terminal-input")
            entry.add_class("-textual-compact")
            yield entry
        yield Static(INTRO_SCREEN if self._mode == "screen" else INTRO, id="terminal-status")

    def on_mount(self) -> None:
        self._launcher.processes_changed.subscribe(self, self._process_changed)
        if self._launch is None and not self._window_closed:
            # Not a worker: a Textual worker dies with the widget's pump, and the spawn must run to
            # its end even if the window closes while the child is being started — `_window_closed`
            # is what makes that race safe (the child it would orphan is reaped on the spot).
            asyncio.get_running_loop().create_task(self._spawn())
        self._flush()

    def on_unmount(self) -> None:
        self._launcher.processes_changed.unsubscribe(self)

    def initial_focus(self) -> Optional[object]:
        """The keyboard belongs to the session (§4 `Window.focus_content`). In screen mode
        that is the surface itself — keys leave as raw bytes, so there is no line-editor
        widget to focus; in line mode it is the command line."""
        if self._mode == "screen":
            return self._surface
        return self.query_one_optional("#terminal-input", Input)

    # -- session ----------------------------------------------------------------------

    @property
    def launch(self) -> Optional[Launch]:
        return self._launch

    @property
    def surface(self) -> Optional[ScreenSurface]:
        return self._surface

    def _initial_size(self) -> tuple[int, int]:
        """The size to hand the pty at spawn.

        The line face keeps P7's 1×20 placeholder — a log cannot lose a line to a late
        winsize. The screen face must not: on a one-row grid every newline the child
        prints *before the first layout pass* scrolls output off the model for good
        (measured in P11: a shell's opening line could vanish). The window's record
        already carries the geometry the layout will enforce (`open()` applies it before
        mounting), so the model starts at the size the user will actually see."""
        if self._mode == "screen":
            window = self._window()
            if window is not None:
                cols, rows = window.content_area()
                return max(1, rows - SCREEN_CHROME_ROWS), max(20, cols)
        return 1, 20

    async def _spawn(self) -> None:
        capability = self._capability
        term, env_extra = (None, None)
        if self._mode == "screen":
            term, env_extra = child_terminal(capability)
            # §7's capability surface lives where the session is honest: the desktop's
            # own debug command can name the tier, but the user sees it on the window
            # that the tier governs. Computed once per session (the settings row's
            # "new window" tag says exactly this).
            self._session_claim = child_terminal(capability)[0]
        rows, cols = self._initial_size()
        if self._mode == "screen":
            # The model takes the promised size *before* the pty exists: the first reader
            # hop runs as soon as the loop turns, and a one-row grid would scroll the
            # child's opening lines into the ring before `on_resize` ever lands.
            surface = self.surface
            if surface is not None:
                surface.set_size(rows, cols)
        launch = await self._launcher.launch_pty(
            self._argv,
            title=self.window_title,
            rows=rows,
            cols=cols,
            term=term,
            env_extra=env_extra,
            on_bytes=self._on_pty_bytes if self._mode == "screen" else None,
        )
        self._launch = launch
        if self._window_closed:
            # The window died mid-spawn: the child was born into a launcher table that already
            # promised the user it is empty. Reap it now rather than at the next shutdown.
            if launch.alive:
                self._launcher.close_pty(launch)
            return
        self._reclaim_size()
        self._flush()
        if launch.state is ProcessState.FAILED:
            # A session that never started stays visible: the error is the content of this
            # window until the user closes it (the notification service has said it too, §5).
            # A late-settled publish can have missed the view's first look — repaint here.
            self._paint_status()
            self._disable_input()
            return
        if launch.state is not ProcessState.RUNNING:
            self._finish_session()  # already gone (a `true`-class program): close through the path
            return
        focused = self.initial_focus()
        if focused is not None:
            focused.focus()

    def _disable_input(self) -> None:
        """The session cannot take keys: make the keyboard stop belonging to it (P7's
        `Input.disabled` lesson, done for the surface by flag instead of widget state — a
        disabled `can_focus` widget falls back to *no* focus and then swallows nothing at
        all; the flag refuses keys where they actually arrive)."""
        if self._mode == "screen":
            if self._surface is not None:
                self._surface.input_disabled = True
            return
        entry = self.query_one_optional("#terminal-input", Input)
        if entry is not None:
            entry.disabled = True

    def _reclaim_size(self) -> None:
        """Adopt the size the render area actually has. The record's geometry is the
        promise from `open()` onwards; the laid-out region is the truth once it lands —
        and a region that has not laid out yet (0×0) must never shrink the model to a
        scroll-away grid (§7: never assume a size)."""
        if self._mode == "screen":
            surface = self._surface
            if surface is None or not surface.is_mounted:
                return
            if surface.size.width > 0 and surface.size.height > SCREEN_CHROME_ROWS:
                self._apply_size(surface.size.width, surface.size.height - SCREEN_CHROME_ROWS)
            return
        log = self.query_one_optional("#terminal-log", RichLog)
        if log is None:
            return
        self._apply_size(log.size.width, log.size.height)

    def on_resize(self, event) -> None:
        if self._launch is not None and self._launch.alive:
            if self._mode == "screen":
                if event.size.width > 0 and event.size.height > SCREEN_CHROME_ROWS:
                    self._apply_size(
                        event.size.width, event.size.height - SCREEN_CHROME_ROWS
                    )
                return
            self._apply_size(event.size.width, event.size.height - CHROME_ROWS)

    def _apply_size(self, total_cols: int, area_rows: int) -> None:
        """Size the session: the pty's `TIOCSWINSZ` and, in screen mode, the model's own
        resize in the same step (§11 P11: resize → ioctl → model rules). The model moves
        first so a program that repaints on SIGWINCH lands on the grid it was promised;
        both happen inside one synchronous handler, so no reader chunk can interleave."""
        if self._launch is None:
            return
        cols = max(20, total_cols)
        rows = max(1, area_rows)
        if self._mode == "screen":
            if self._surface is not None:
                self._surface.set_size(rows, cols)
            self._launcher.resize_pty(self._launch, rows=rows, cols=cols)
            self._paint_status()
            return
        self._launcher.resize_pty(self._launch, rows=rows, cols=cols)

    # -- io ------------------------------------------------------------------------------

    def _on_pty_bytes(self, data: bytes) -> None:
        """The reader's raw chunks → the model (§11 P10: `parser.feed(bytes)` from the pty
        reader). Teardown-safe: the launcher drops the sink on close, and after the window
        is gone there is nothing here that may be written to."""
        if self._window_closed:
            return
        surface = self._surface
        if surface is not None:
            surface.feed_bytes(data)

    def _write_to_child(self, data: bytes) -> None:
        """The surface's byte sink: keys, bracketed paste, and the answers to the model's
        response queue. All pty writes go through the launcher — the view touches no fd
        itself (§1 rule 2, §9)."""
        if self._launch is None or self._window_closed:
            return
        self._launcher.write_pty_bytes(self._launch, data)

    def _child_osc52(self, text: str) -> None:
        """§11 P12: a child program's OSC 52 request, *already validated and decoded* by the
        surface, onto the desktop's one bounded clipboard seam. The surface decoded it (§9:
        untrusted child bytes never reach here malformed or oversized-and-unbounded — the parser
        capped the wire, `osc52.decode_request` refused the bad shapes); `copy_to_clipboard` then
        applies the 64 KiB cap and its refusal-by-size notification exactly as a user copy does —
        the child is data, the seam is the policy (§9). Nothing here re-encodes or bypasses it."""
        if self._window_closed:
            return  # a closing window must not hand the desktop a late clipboard write
        app = getattr(self, "app", None)
        copy = getattr(app, "copy_to_clipboard", None)
        if copy is not None:
            copy(text)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if self._launch is None or not self._launch.alive:
            self._paint_status(note=_("session ended — ctrl+w closes the window"))
            event.input.value = ""
            return
        text = event.value
        event.input.value = ""  # the line goes to the child; the widget keeps nothing
        if not self._launcher.write_pty(self._launch, text + "\n"):
            self._paint_status(note=_("the session is gone — ctrl+w closes the window"))

    # -- surface messages ----------------------------------------------------------------

    def on_screen_surface_title_changed(self, message: ScreenSurface.TitleChanged) -> None:
        """§11 P10 left the meaning of an OSC title to this phase: it *is* the window title,
        exactly as in every real terminal; an empty title restores the app's own. The
        record owns the field — the title bar and the taskbar both follow it (§1: models
        first, renders after)."""
        window = self._window()
        if window is None:
            return
        title = message.title.strip() or self.window_title
        manager = getattr(self.screen, "window_manager", None)
        if manager is not None:
            manager.set_title(window.record, title)

    def on_screen_surface_model_stopped(self, message: ScreenSurface.ModelStopped) -> None:
        """The §6 degrade path: the model latched, the window says so, the notification
        service has said it too (§5), and every lifecycle door still works."""
        self._model_note = _("model stopped ({reason})").format(reason=message.reason)
        self._disable_input()
        self._paint_status()
        notify = getattr(self.screen, "notify_service", None)
        if notify is not None:
            notify.push(
                self.window_title,
                _("the screen model stopped: {reason}").format(reason=message.reason),
                "error",
                source="terminal",
            )

    # -- session end -----------------------------------------------------------------------

    def _process_changed(self, launch: Launch) -> None:
        if launch is not self._launch:
            return
        self._flush()
        if launch.state in (ProcessState.EXITED, ProcessState.STOPPED):
            self._finish_session()

    def _finish_session(self) -> None:
        """The child is gone: paint the outcome once, then close through the single path (§1).

        A shell that exits is the session ending — the way off a terminal window is the window
        closing, exactly as in every real terminal. A *failed* launch never reaches this method:
        its window stays open so the error can be read.
        """
        if self._exit_seen:
            return
        self._exit_seen = True
        self._paint_status()
        window = self._window()
        if window is not None and not self._window_closed:
            self.post_message(window.CloseRequested(window))

    def _flush(self) -> None:
        if self._launch is None or self._torn_paint():
            return
        if self._mode == "screen":
            # The model repaints on its own pump; here only the *status* line catches
            # up (§8: unchanged text emits no bytes, so calling this per publish is free).
            self._paint_status()
            return
        log = self.query_one_optional("#terminal-log", RichLog)
        # §0 P4 lesson, extended: `is_mounted` is not a teardown guard, and neither is the parent
        # chain — a delivery queued just before the window began closing can run just after the
        # log's pump stopped. `is_running` is the only honest answer (§11 P7).
        if log is None or not log.is_running:
            return
        lines, self._cursor_out = self._launch.tail("out", self._cursor_out)
        for text in lines:
            log.write(text)
        self._paint_status()

    def _torn_paint(self) -> bool:
        # §0 P4 addendum: `is_mounted` is not a teardown guard; ask the parent chain.
        return self.parent is None

    # -- status --------------------------------------------------------------------------

    def _paint_status(self, note: str = "") -> None:
        if self._torn_paint():
            return
        status = self.query_one_optional("#terminal-status", Static)
        if status is None:
            return
        marker = "[cyan]●[/cyan]"
        detail = _("starting")
        run = self._launch
        if run is not None:
            marker = {
                ProcessState.RUNNING: "[cyan]●[/cyan]",
                ProcessState.EXITED: "[green]✓[/green]",
                ProcessState.FAILED: "[red]✗[/red]",
                ProcessState.STOPPED: "[yellow]■[/yellow]",
            }[run.state]
            detail = run.exit_text if run.state is not ProcessState.RUNNING else _("running")
            if run.state is ProcessState.RUNNING and self._mode == "screen":
                # The shape *is* the running state — size, claim, tier. Keeping the word
                # "running" alongside it pushed `xterm-256color→256` past the status row's
                # width and Rich wrapped the claim off-screen entirely (measured on the
                # wire); the ● marker already says running.
                detail = self._session_shape()
        if self._model_note and run is not None and run.alive:
            detail = f"{detail} · [red]{escape(self._model_note)}[/red]"
        text = (
            f"{marker} [b]{escape(run.title if run is not None else _('Terminal'))}[/b] "
            f"[dim]{detail}[/dim]"
        )
        if note:
            text += f" [yellow]{escape(note)}[/yellow]"
        if run is not None and run.dropped and self._mode == "line":
            text += " [dim]" + _("{count} lines dropped").format(count=run.dropped) + "[/dim]"
        if text != self._last_status:  # §8: unchanged text emits no bytes
            self._last_status = text
            status.update(text)

    def _session_shape(self) -> str:
        """What a running screen session *is*: size, claim, tier — §7's `capabilities`
        answer, surfaced where the user can see it instead of by guessing."""
        surface = self._surface
        capability = self._capability
        tier = {
            Capability.TRUECOLOR: _("truecolour"),
            Capability.EIGHT_BIT: "256",
            Capability.STANDARD: _("8-colour"),
            Capability.NONE: _("mono"),
        }[capability]
        if surface is None:
            return tier
        model = surface.model
        return f"{model.rows}×{model.cols} · {self._session_claim}→{tier}"

    # -- the single close path (§1) --------------------------------------------------------

    def action_close_window_request(self) -> None:
        window = self._window()
        if window is not None:
            self.post_message(window.CloseRequested(window))

    def on_app_close(self) -> None:
        """Lifecycle hook (§3): the desktop is closing *this window*, not hiding the workspace.

        The child must not outlive its window: there is no taskbar entry left to find it by, and
        §11 P7's gate is "no orphans, no zombies". `close_pty` signals the whole group and the
        launcher's watch task reaps it — this method is the only place the terminal's death is
        decided, and the shell calls it from the one close path. P11 changes nothing here: the
        byte sink is dropped by the launcher's own teardown path.
        """
        self._window_closed = True
        if self._launch is not None:
            if self._launch.alive:
                self._launcher.close_pty(self._launch)
            else:
                # A finished session's record still holds its captured output; a window nobody can
                # reopen must not pin it (§8, the same promise `ProcessOutput` makes).
                self._launcher.forget(self._launch.id)

    def _window(self):
        from nhsd.wm.window import Window  # local: the apps layer must not import the WM at scale

        return next((node for node in self.ancestors if isinstance(node, Window)), None)


__all__ = [
    "CHROME_ROWS",
    "INTRO",
    "INTRO_SCREEN",
    "SCREEN_CHROME_ROWS",
    "TerminalView",
    "child_terminal",
    "shell_argv",
]
