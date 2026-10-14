"""Captured output of a launched program, in a window (§5 capture path, §3 `ProcessWindow`).

This is the *capture* half of external programs: stdout and stderr arrive as text lines in a
bounded `RichLog`. The interactive half (htop, vim, a shell) shipped in P5 as the 5a suspend
path — it is not a widget at all, but the real terminal: see `apps/terminal`.

The view reads the launcher's buffers and subscribes to its signal; it never touches the process
object, and the launcher knows nothing about this widget — launching stays isolated from the window
manager (§11 P2).
"""

from __future__ import annotations

from typing import Optional

from rich.markup import escape
from textual.containers import Vertical
from textual.widgets import RichLog, Static

from nhsd.services.launcher import Launch, LauncherService, ProcessState
from nhsd.settings import LauncherSettings
from nhsd.util.i18n import _
from nhsd.util.text import fit


def process_status(launch: Launch) -> str:
    """One line of state under the output. Markup-escaped: argv is user data (§9)."""
    marker = {
        ProcessState.RUNNING: "[cyan]●[/cyan]",
        ProcessState.EXITED: "[green]✓[/green]",
        ProcessState.FAILED: "[red]✗[/red]",
        ProcessState.STOPPED: "[yellow]■[/yellow]",
    }[launch.state]
    captured = launch.produced_out + launch.produced_err
    # §11 P21: counts and titles are data; the words around them are marked templates.
    dropped = (
        _(" [dim]{count} more lines not shown[/dim]").format(count=launch.dropped)
        if launch.dropped
        else ""
    )
    tail = _(" [dim](stdin is closed: no interactive input)[/dim]") if launch.alive else ""
    return (
        f"{marker} [b]{escape(fit(launch.title, 24))}[/b] "
        f"[dim]{escape(launch.exit_text)}[/dim]"
        + _(" · {count} lines").format(count=captured)
        + dropped
        + tail
    )


class ProcessOutput(Vertical):
    DEFAULT_CSS = """
    ProcessOutput {
        width: 1fr;
        height: 1fr;
    }
    ProcessOutput > #process-status {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    ProcessOutput > RichLog {
        width: 1fr;
        height: 1fr;
    }
    """

    def __init__(
        self,
        launch: Launch,
        launcher: LauncherService,
        settings: Optional[LauncherSettings] = None,
    ) -> None:
        super().__init__()
        self._launch = launch
        self._launcher = launcher
        self._settings = settings or LauncherSettings()
        self._cursor_out = 0
        self._cursor_err = 0
        self._last_status = ""
        self.writes = 0

    def compose(self):
        status = Static(process_status(self._launch), id="process-status")
        log = RichLog(
            max_lines=max(10, self._settings.output_lines),
            min_width=10,
            markup=False,
            wrap=False,
            auto_scroll=True,
            id="process-log",
        )
        yield status
        yield log

    def on_mount(self) -> None:
        # §1 rule 2: the only sanctioned service → UI broadcast.
        self._launcher.processes_changed.subscribe(self, self._process_changed)
        self._flush()

    def on_unmount(self) -> None:
        self._launcher.processes_changed.unsubscribe(self)
        if not self._launch.alive:
            # Closing the window releases the captured output. A finished launch kept around for every
            # window someone ever closed is the unbounded growth §8 calls out.
            self._launcher.forget(self._launch.id)

    def _process_changed(self, launch: Launch) -> None:
        if launch is not self._launch:
            return
        self._flush()

    def _flush(self) -> None:
        log = self.query_one("#process-log", RichLog)
        for which, cursor in (("out", self._cursor_out), ("err", self._cursor_err)):
            lines, new_cursor = self._launch.tail(which, cursor)
            if not lines:
                continue
            prefix = "" if which == "out" else "[err] "
            for line in lines:
                # markup=False: captured output is data and must not be able to style itself (§9).
                log.write(f"{prefix}{line}")
            self.writes += len(lines)
            if which == "out":
                self._cursor_out = new_cursor
            else:
                self._cursor_err = new_cursor
        status = process_status(self._launch)
        if status != self._last_status:  # §8: unchanged text emits no bytes
            self._last_status = status
            self.query_one("#process-status", Static).update(status)

    @property
    def launch(self) -> Launch:
        return self._launch

    @property
    def window_title(self) -> str:
        # Named after the program, not the flags: the title bar is 12 cells wide at the minimum size.
        # The launch title is data (a command name or the menu's own label); the word is the template.
        return _("{title} output").format(title=self._launch.title)
