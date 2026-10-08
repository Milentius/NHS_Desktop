"""Embedded terminal (§11 P7: the window that keeps the desktop).

This is what "Terminal" means in nhsd: an ordinary NHSD window — title bar, taskbar entry, `ctrl+w`,
WM geometry, the whole lifecycle — that talks to a real shell running on a real pty. Selecting it
never hands the user's terminal over, never suspends the desktop, and cannot lose the way back: the
desktop painted this window, and closing it returns to the desktop because nothing else was ever
left. That is the acceptance §11 P7 sets against P5's 5a door.

What this deliberately is **not**: an xterm emulator. §5's "real path" named the full cost — a VT
screen model with cursor addressing, attributes and a scroll region — and P7 does not build one.
The service layer (`LauncherService.launch_pty`) gives the child a real pty, real winsize ioctls
and the same tracked-and-reaped process discipline as every other launch; this widget renders the
session as **lines**: escape sequences are filtered out, output appends to a bounded log, input is
one line at a time. The child is told `TERM=dumb`, so a cooperative shell prompt arrives undressed
and programs that insist on a real screen (htop, vim's full UI) answer in lines — measured on this
box: cell-diff blankness and a tilde screen — and either way they produce honest bounded nonsense, not
a lost screen — inside a window that always closes, versus P5's frozen desktop.
§0's P7 addendum records the measurements; the service's P5 interactive machinery survives as tested
machinery, but nothing in the desktop wires to it.

Lifecycle, concretely: opening spawns `$SHELL` (falling back to `/bin/sh` — the same source the
P5 picker read); the child's output lands in a capped `RichLog`; Enter sends one line; a resize
re-issues `TIOCSWINSZ`; the shell exiting closes the window through the single close path; closing
the window ends the whole process group before the widget goes (§5's "no orphans", §11's "no
zombies"); and every failure — no pty, no program, a dead child — arrives as a status line and a
notification, never an exception and never a lost screen.

Like the P5 original, this file spawns nothing itself: the view only ever talks to
`LauncherService` (§1 rule 2: services own the outside world, argv executes in exactly one place).
"""

from __future__ import annotations

import asyncio
import os
from typing import Optional

from rich.markup import escape
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Input, RichLog, Static

from nhsd.services.launcher import LauncherService, Launch, ProcessState
from nhsd.settings import LauncherSettings

#: The window's chrome rows around the log: note + input + status. The pty's size is the log's,
#: and this number is the only place that knows the layout's cost.
CHROME_ROWS = 3

#: Both text lines must fit the DEFAULT window's content width — measured 40 cells at
#: `geometry.DEFAULT_SIZE` (48 minus borders and the Input's own padding), and neither a
#: one-row `Static` nor an `Input` renders a second wrapped line (§0 P7: the placeholder
#: that "never appeared on the real terminal" was this, not a routing bug).
INTRO = "[dim]real pty · one line per enter[/dim]"


def shell_argv() -> tuple[str, ...]:
    """The program the terminal starts: the user's own `$SHELL`, else `/bin/sh` (§9: argv, not a
    command string). The P5 picker's source of truth, reused — no second answer to "which shell"."""
    return (os.environ.get("SHELL") or "/bin/sh",)


class TerminalView(Vertical):
    """A live shell session inside a desktop window."""

    window_title = "Terminal"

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
    TerminalView > Input {
        height: 1;
    }
    TerminalView > #terminal-status {
        height: 1;
        padding: 0 1;
    }
    """

    # `ctrl+w` is the WM's close chord and — exactly as in the P6 editor — the focused `Input`
    # consumes it (cut-word-right, measured against 8.2.8's `Input.BINDINGS`). Priority reclaims
    # it for the window close and posts the window's own message, so the taskbar/x/ctrl+w/dialog
    # all still pass through the single path (§1).
    BINDINGS = [
        Binding("ctrl+w", "close_window_request", "Close", priority=True),
    ]

    def __init__(
        self,
        launcher: LauncherService,
        settings: Optional[LauncherSettings] = None,
        *,
        argv: Optional[tuple[str, ...]] = None,
    ) -> None:
        super().__init__()
        self._launcher = launcher
        self._settings = settings or LauncherSettings()
        self._argv = tuple(argv) if argv is not None else shell_argv()
        self._launch: Optional[Launch] = None
        self._cursor_out = 0
        self._last_status = ""
        # Spawn survives a workspace switch (the task, not a widget worker), but *close* must not
        # leave a child that was born after its window died: this flag reaps that race (§11 P7).
        self._window_closed = False
        self._exit_seen = False

    # -- structure --------------------------------------------------------------------

    def compose(self):
        yield Static(self.NOTE, id="terminal-note")
        yield RichLog(
            max_lines=max(10, self._settings.output_lines),
            min_width=10,
            markup=False,  # §9: a child's output is data; it cannot style itself into the desktop
            wrap=False,
            auto_scroll=True,
            id="terminal-log",
        )
        # 27 chars: it must fit the default window's input row, and the class matters more than
        # the length — Textual's `Input` is a height-3 box whose two-row `tall` border swallows a
        # `height: 1` override whole, leaving *zero* content rows. The placeholder then never
        # paints on the real terminal (headless key routing works at zero height, which is why
        # only the pty harness caught it). `-textual-compact` is Textual's own no-border height-1
        # variant — the one shape this window's chrome arithmetic (`CHROME_ROWS`) can afford.
        # (And it must be added by `add_class`: 8.2.8's `Input.__init__` has no `classes`
        # parameter of its own — the kwarg is dropped silently, measured.)
        entry = Input(placeholder="enter sends · ctrl+w closes", id="terminal-input")
        entry.add_class("-textual-compact")
        yield entry
        yield Static(INTRO, id="terminal-status")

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

    def initial_focus(self) -> Optional[Input]:
        """The keyboard belongs to the command line (§4 `Window.focus_content`)."""
        return self.query_one_optional("#terminal-input", Input)

    #: The note line: what this window is, at 1 row, at the 30-column minimum (§0 P4 lesson:
    #: every child of this view is height 1 or 1fr, or it silently pushes the row below off-frame).
    NOTE = "[b]Terminal[/b] [dim]· pty · line mode[/dim]"

    # -- session ----------------------------------------------------------------------

    @property
    def launch(self) -> Optional[Launch]:
        return self._launch

    async def _spawn(self) -> None:
        launch = await self._launcher.launch_pty(
            self._argv, title=self.window_title, rows=1, cols=20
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
            entry = self.query_one_optional("#terminal-input", Input)
            if entry is not None:
                entry.disabled = True
            return
        if launch.state is not ProcessState.RUNNING:
            self._finish_session()  # already gone (a `true`-class program): close through the path
            return
        inp = self.query_one_optional("#terminal-input", Input)
        if inp is not None:
            inp.focus()

    def _reclaim_size(self) -> None:
        """Ask for the size the log actually has; the spawn used a 1x20 placeholder because the
        window is not laid out until it is mounted, and the pty must not claim a size it does not
        show (§7: never assume a size)."""
        log = self.query_one_optional("#terminal-log", RichLog)
        if log is None:
            return
        self._apply_size(log.size.width, log.size.height)

    def on_resize(self, event) -> None:
        if self._launch is not None and self._launch.alive:
            self._apply_size(event.size.width, event.size.height - CHROME_ROWS)

    def _apply_size(self, total_cols: int, log_rows_hint: int) -> None:
        if self._launch is None:
            return
        cols = max(20, total_cols)
        rows = max(1, log_rows_hint)
        self._launcher.resize_pty(self._launch, rows=rows, cols=cols)

    # -- io ---------------------------------------------------------------------------

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if self._launch is None or not self._launch.alive:
            self._paint_status(note="session ended — ctrl+w closes the window")
            event.input.value = ""
            return
        text = event.value
        event.input.value = ""  # the line goes to the child; the widget keeps nothing
        if not self._launcher.write_pty(self._launch, text + "\n"):
            self._paint_status(note="the session is gone — ctrl+w closes the window")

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

    # -- status ------------------------------------------------------------------------

    def _paint_status(self, note: str = "") -> None:
        if self._torn_paint():
            return
        status = self.query_one_optional("#terminal-status", Static)
        if status is None:
            return
        marker = "[cyan]●[/cyan]"
        detail = "starting"
        run = self._launch
        if run is not None:
            marker = {
                ProcessState.RUNNING: "[cyan]●[/cyan]",
                ProcessState.EXITED: "[green]✓[/green]",
                ProcessState.FAILED: "[red]✗[/red]",
                ProcessState.STOPPED: "[yellow]■[/yellow]",
            }[run.state]
            detail = run.exit_text if run.state is not ProcessState.RUNNING else "running"
        text = (
            f"{marker} [b]{escape(run.title if run is not None else 'Terminal')}[/b] "
            f"[dim]{escape(detail)}[/dim]"
        )
        if note:
            text += f" [yellow]{escape(note)}[/yellow]"
        if run is not None and run.dropped:
            text += f" [dim]{run.dropped} lines dropped[/dim]"
        if text != self._last_status:  # §8: unchanged text emits no bytes
            self._last_status = text
            status.update(text)

    # -- the single close path (§1) -----------------------------------------------------

    def action_close_window_request(self) -> None:
        window = self._window()
        if window is not None:
            self.post_message(window.CloseRequested(window))

    def on_app_close(self) -> None:
        """Lifecycle hook (§3): the desktop is closing *this window*, not hiding the workspace.

        The child must not outlive its window: there is no taskbar entry left to find it by, and
        §11 P7's gate is "no orphans, no zombies". `close_pty` signals the whole group and the
        launcher's watch task reaps it — this method is the only place the terminal's death is
        decided, and the shell calls it from the one close path.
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


__all__ = ["CHROME_ROWS", "TerminalView", "shell_argv"]
