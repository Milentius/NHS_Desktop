"""Process launcher (§5: services/launcher.py).

The only place in nhsd that executes argv (§9), and the only place that may hold a child process.
Everything here is async: the desktop must never block on a subprocess, and a child must not be able to
stall the event loop (§8).

Deliberately **not** a shell (§9): `shell=True` is never used, and a user-typed line becomes an argv
list through `shlex`. So pipes, `;`, `*` and `>` are literal arguments, not syntax — `htop | less`
starts `htop` with two arguments, which is the honest failure mode for a desktop that owns the
terminal.

stdin is `DEVNULL` and both output pipes are captured, because leaving them attached to the tty would
hand a child the terminal Textual owns: it could read the user's keystrokes or scribble over the
desktop.

**P5 (5a) adds the interactive path** — `run_interactive`, the only synchronous `subprocess.run` in
the codebase. It is the exception that proves the rule: the program takes over the *real* terminal
inside an `App.suspend()` window handed in by the shell, and while it runs the desktop's event loop is
frozen on purpose (§11 P5, §0 P5 addendum). There is no pump, no ring buffer and no `RichLog`: the
program's screen *is* the terminal. One program at a time, enforced here, and nothing that raises is
allowed to escape the suspend window — textual 8.2.8's `App.suspend` has no `finally` around its
`yield`, so a propagating exception would leave the desktop never resumed.
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import errno
import fcntl
import logging
import os
import pty
import re
import shlex
import shutil
import signal
import struct
import subprocess
import termios
import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Callable, Optional, Sequence

from textual.signal import Signal

from nhsd.settings import LauncherSettings
from nhsd.util import paths
from nhsd.util.text import strip_control

if TYPE_CHECKING:  # pragma: no cover - typing only: services stay UI-free at runtime (§2)
    from contextlib import AbstractContextManager

    from textual.dom import DOMNode

    from nhsd.services.notify import NotifyService

LOG = logging.getLogger("nhsd.launcher")

# -- parent-death signal: kernel-guaranteed orphan containment (§7, post-P23 audit) ----------
#
# PR_SET_PDEATHSIG (prctl option 1) asks the kernel to deliver SIGKILL to this child when the
# thread that forked it exits. It sits on every spawn because the teardown methods below all
# need the desktop *alive* to run; a desktop that dies without running anything — SIGKILLed by
# a hand, OOM-killed, wedged mid-shutdown by a leaked driver thread (the 2026-11-28 incident,
# `architecture/development-notes.md`) — honoured none of them, and its children outlived it.
# The promise is per-child and kernel-enforced: no poll, no timer, no interval (§8).
#
# Honest limits, recorded here because the tests measure them:
# * it binds to the parent *thread* that forked, not to the process (prctl(2)). Both asyncio
#   sites fork on the event-loop (main) thread, and `run_interactive`'s worker thread cannot
#   exit before its child does (subprocess.run waits), so in practice this fires at whole-
#   process death — and `tests/test_orphan_containment.py` proves the thread semantics directly
#   rather than trusting them.
# * the setting is cleared in the child's own fork: grandchildren (a shell's jobs on the pty)
#   are not covered by it. What covers them is unchanged: group signalling while the desktop
#   runs, and pts destruction once it does not.
# * it is cleared on credential change. nhsd never elevates (§9, §14), so this branch is
#   unreachable here by construction.
#
# preexec_fn forces the fork+exec path (CPython skips posix_spawn when one is given — which is
# exactly why the hook must be proven at runtime, not assumed); it runs in a child forked from
# a threaded process, so it does ONE syscall through a pointer bound at import time: no import,
# no allocation, no lock. Failure raises so the spawn surfaces as failed instead of quietly
# un-contained.
_PR_SET_PDEATHSIG = 1
_LIBC = ctypes.CDLL(None, use_errno=True)
try:
    _PRCTL = _LIBC.prctl  # Linux: present. macOS (8.2.8 reuses this driver) has no prctl:
except AttributeError:    # the hook degrades to a no-op there rather than failing every spawn.
    _PRCTL = None


def _set_pdeathsig() -> None:
    """Child-side hook between fork and exec: SIGKILL me when my forking thread exits."""
    if _PRCTL is None:
        return
    if _PRCTL(_PR_SET_PDEATHSIG, int(signal.SIGKILL), 0, 0, 0) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))

# Bytes read from a pipe per step. Chunked rather than line-by-line: one signal per chunk instead of
# one per line (§8: never repaint on a tick that changed nothing, and never fan out per byte), and it
# sidesteps StreamReader's line-length limit, which raises on a single long line.
CHUNK_BYTES = 65536

#: The `TERM` a pty child is handed when the caller says nothing (§11 P7). "dumb" is the honest
#: answer for the *line* window: it renders lines, so the child must not paint a screen — bash
#: drops its colour prompts, vim refuses the full-screen UI and says why, and the escape scrubber
#: below only has to mop up what still leaks. P11 changes the default answer for the window, not
#: for this constant: the screen-model caller passes `term=` per the §6 capability tier, and
#: `PTY_TERM` remains the value for callers (and the line-mode fallback) with no screen behind the
#: pty.
PTY_TERM = "dumb"

#: Escape sequences stripped from pty output. This is a *filter*, not a parser — the distinction
#: §5 draws: a parser would have to know what cursor addressing *means* (the multi-week 5b); a
#: filter recognises the three shapes escapes take on the wire and removes them (§0 P7 addendum:
#: measured against what TERM=dumb shells and coreutils actually emit).
_ANSI_ESCAPE = re.compile(
    r"\x1b\[[0-9;?!]*[ -/]*[@-~]"          # CSI sequences
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC sequences (title, colour reports)
    r"|\x1b[()][0-9A-Za-z]"                # charset selection
    r"|\x1b[@-Z\\-_]"                      # two-character escapes
)


class ProcessState(str, Enum):
    RUNNING = "running"
    EXITED = "exited"
    FAILED = "failed"
    STOPPED = "stopped"


@dataclass
class Launch:
    """One launch attempt: the argv, the pid if it started, and the captured output."""

    id: int
    argv: tuple[str, ...]
    title: str
    state: ProcessState = ProcessState.RUNNING
    pid: Optional[int] = None
    exit_code: Optional[int] = None
    error: Optional[str] = None
    started_at: float = field(default_factory=time.time)
    ended_at: Optional[float] = None
    stdout: deque = field(default_factory=deque)
    stderr: deque = field(default_factory=deque)
    # Total lines ever produced: the view's cursor into the capped buffers below, so a ring buffer
    # that has stopped growing still shows new arrivals.
    produced_out: int = 0
    produced_err: int = 0
    # Lines dropped after the ring buffers filled, so the view can say "n more lines not shown".
    dropped: int = 0
    stop_requested: bool = False
    process: Optional[asyncio.subprocess.Process] = field(default=None, repr=False)
    # The watch task is the handle callers await: it owns reaping, so "no zombies" is provable.
    watch: Optional[asyncio.Task] = field(default=None, repr=False)
    # -- pty-only (P7: the embedded terminal). None/0 everywhere else; a pty launch is still just
    # a `Launch`: same table, same signal group, same reaping, so nothing about teardown forks.
    pty_master: Optional[int] = field(default=None, repr=False)
    pty_rows: int = 0
    pty_cols: int = 0
    # P11: a screen-model consumer of the raw byte stream. Set only via `launch_pty(on_bytes=...)`;
    # when present, `_on_pty_readable` hands the reader's bytes to it *verbatim* and the line
    # scrubbing below (and the stdout ring) stands down — the model owns the session's output.
    pty_raw: Optional[Callable[[bytes], None]] = field(default=None, repr=False)

    @property
    def command(self) -> str:
        """argv as given, for display and logging (§9: never an interpolated command string).

        Control characters are dropped here rather than at each call site: this is the one text that
        goes both to the log file and to the screen, and an escape sequence pasted into an argument
        must not act on the user's terminal or on whoever `less`s the log (§9). The argv list itself
        stays verbatim — what is *executed* is never rewritten.
        """
        return strip_control(shlex.join(self.argv))

    @property
    def alive(self) -> bool:
        return self.state is ProcessState.RUNNING

    @property
    def duration(self) -> float:
        end = self.ended_at if self.ended_at is not None else time.time()
        return max(0.0, end - self.started_at)

    @property
    def exit_text(self) -> str:
        """One-line outcome, safe to render (§9: control characters are already stripped)."""
        if self.state is ProcessState.FAILED:
            return self.error or "failed to start"
        if self.state is ProcessState.RUNNING:
            return f"running, {self.duration:.1f}s"
        if self.exit_code is None:
            return self.error or f"ended after {self.duration:.1f}s"
        if self.exit_code < 0:
            name = signal_name(-self.exit_code)
            who = "stopped by nhsd" if self.stop_requested else f"killed by {name}"
            return f"{who} ({name}, {self.duration:.1f}s)"
        return f"exit {self.exit_code}, {self.duration:.1f}s"

    def tail(self, which: str, cursor: int) -> tuple[list[str], int]:
        """Lines produced since `cursor`, newest last, plus the new cursor.

        Reads back from the capped buffer, so a cursor older than the buffer yields only what is left.
        """
        buffer = self.stdout if which == "out" else self.stderr
        produced = self.produced_out if which == "out" else self.produced_err
        wanted = max(0, min(produced - cursor, len(buffer)))
        if wanted == 0:
            return [], produced
        return list(buffer)[-wanted:], produced


def signal_name(number: int) -> str:
    try:
        return signal.Signals(number).name
    except ValueError:  # pragma: no cover - a signal outside Python's table
        return f"signal {number}"


def split_command(text: str) -> list[str]:
    """Turn one typed line into argv without invoking a shell (§9).

    Raises `ValueError` for what cannot be a command — nothing at all, or unbalanced quotes. Shell
    metacharacters are never interpreted.
    """
    try:
        argv = shlex.split(text.strip(), posix=True)
    except ValueError as error:
        raise ValueError(f"cannot parse the command ({error})") from error
    if not argv:
        raise ValueError("no command given")
    return argv


def display_name(argv: Sequence[str]) -> str:
    """Window title for a command: the program's own name, sanitised for display (§9)."""
    if not argv:
        return "command"
    return strip_control(os.path.basename(argv[0])) or argv[0]


#: §11 P8: the host power actions, as argv data only. §9's rule shapes every entry here:
#: built as lists, executed nowhere but this service, never elevated, never a password prompt —
#: `loginctl` for session-scoped suspend, `systemctl` for the host-wide verbs. If polkit
#: refuses, the caller prints the command for the user to run themselves; this table is the
#: one place those argv lists exist, so an architecture test can name them exactly.
POWER_ACTIONS: dict[str, tuple[str, ...]] = {
    "suspend": ("loginctl", "suspend"),
    "reboot": ("systemctl", "reboot"),
    "poweroff": ("systemctl", "poweroff"),
}


def power_argv(action: str) -> tuple[str, ...]:
    """The argv for one power action id (§9: a list, never a command string).

    Raises `ValueError` for an unknown id — the dialog's option values are the only callers,
    and a typo there is a programming bug, not a runtime condition to degrade.
    """
    argv = POWER_ACTIONS.get(action)
    if argv is None:
        raise ValueError(f"unknown power action {action!r}")
    return argv


class HandoffUnavailable(Exception):
    """The shell's terminal-handoff gate refuses: this terminal cannot be suspended.

    Raised by the injected `handoff` callable, caught by `run_interactive`, and turned into an
    `InteractiveRun` result — the refusal is data, never an exception that reaches the UI (§6:
    a bad environment degrades, it does not brick the only UI).
    """


@dataclass(frozen=True)
class InteractiveRun:
    """One finished 5a interactive launch: what ran, how it ended, what to say about it.

    There is no RUNNING half: while the program owns the terminal the desktop is frozen, and
    `subprocess.run` has already reaped the child by the time this object exists — a zombie is
    unrepresentable here, which is the whole cleanup story for this path.
    """

    id: int
    argv: tuple[str, ...]
    title: str
    state: ProcessState  # EXITED, STOPPED (interrupted) or FAILED (never ran)
    exit_code: Optional[int] = None
    error: Optional[str] = None
    started_at: float = field(default_factory=time.time)
    ended_at: Optional[float] = None

    @property
    def duration(self) -> float:
        end = self.ended_at if self.ended_at is not None else time.time()
        return max(0.0, end - self.started_at)

    @property
    def summary(self) -> str:
        """One line for the terminal app's status row; control characters are already stripped."""
        if self.state is ProcessState.FAILED:
            return self.error or "failed to start"
        if self.exit_code is None:
            return self.error or f"ended after {self.duration:.1f}s"
        if self.exit_code < 0:
            return f"killed by {signal_name(-self.exit_code)}, {self.duration:.1f}s"
        return f"exit {self.exit_code}, {self.duration:.1f}s"


class LauncherService:
    """Spawn, track, signal and reap the desktop's children."""

    def __init__(
        self,
        owner: "DOMNode",
        settings: Optional[LauncherSettings] = None,
        *,
        notify: "Optional[NotifyService]" = None,
        handoff: "Optional[Callable[[], AbstractContextManager[object]]]" = None,
    ) -> None:
        self._settings = settings or LauncherSettings()
        self._notify = notify
        # The 5a terminal-handoff gate: a callable that *returns* the suspend context the shell
        # owns (`App.suspend()` in production, a recording fake in tests). The service never
        # imports the app — it is handed an opaque context manager, per §2's UI-free services.
        self._handoff = handoff
        self._launches: dict[int, Launch] = {}
        self._next_id = 0
        self._closing = False
        # One suspended interactive program at a time (§11 P5): the flag is set for the whole
        # synchronous window, so a second request fails on the merits rather than queueing.
        self._interactive_busy = False
        self._last_interactive: Optional[InteractiveRun] = None
        # Like every other service Signal, the owner must be a DOMNode — see architecture.md §0
        # (P1 addendum) — and delivery lands a loop turn later, so nothing may assume it is synchronous.
        self.processes_changed: Signal[Launch] = Signal(owner, "processes-changed")

    # -- inventory -----------------------------------------------------------------

    @property
    def launches(self) -> tuple[Launch, ...]:
        return tuple(self._launches.values())

    @property
    def running(self) -> tuple[Launch, ...]:
        return tuple(launch for launch in self._launches.values() if launch.alive)

    def get(self, launch_id: int) -> Optional[Launch]:
        return self._launches.get(launch_id)

    def forget(self, launch_id: int) -> bool:
        """Drop a finished launch from the table. A running child is never droppable."""
        launch = self._launches.get(launch_id)
        if launch is None or launch.alive:
            return False
        del self._launches[launch_id]
        self._publish(launch)
        return True

    # -- launching -----------------------------------------------------------------

    async def launch(self, argv: "Sequence[str] | str", *, title: str = "") -> Launch:
        """Start a program. Returns a `Launch` whether or not it started — a bad command never raises."""
        if isinstance(argv, str):
            try:
                argv_list = split_command(argv)
            except ValueError as error:
                return self._record_failed(argv, str(error))
        else:
            argv_list = [str(part) for part in argv]
        if not argv_list:
            return self._record_failed("", "no command given")

        self._next_id += 1
        cap = max(10, self._settings.output_lines)
        launch = Launch(
            id=self._next_id,
            argv=tuple(argv_list),
            title=title or display_name(argv_list),
            stdout=deque(maxlen=cap),
            stderr=deque(maxlen=cap),
        )
        self._launches[launch.id] = launch
        LOG.info("launch %s", launch.command)
        try:
            process = await asyncio.create_subprocess_exec(
                *argv_list,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                # Own session, hence own process group: stopping a child must stop its children too,
                # or a stopped `find` carries on burning the SBC with nothing left to report it.
                start_new_session=True,
                # ...and the kernel kills this child outright if the desktop dies *without*
                # running any teardown at all (see the parent-death block above; §7 audit).
                preexec_fn=_set_pdeathsig,
            )
        except FileNotFoundError:
            return self._finish_failed(launch, f"{argv_list[0]}: command not found")
        except PermissionError:
            return self._finish_failed(launch, f"{argv_list[0]}: permission denied")
        except NotADirectoryError:
            return self._finish_failed(launch, f"{argv_list[0]}: not a directory")
        except IsADirectoryError:
            return self._finish_failed(launch, f"{argv_list[0]}: is a directory")
        except BlockingIOError:  # pragma: no cover - process table full, not a normal path
            return self._finish_failed(launch, "cannot start a process right now (resource limit)")
        except OSError as error:
            return self._finish_failed(launch, error.strerror or str(error))

        launch.process = process
        launch.pid = process.pid
        self._publish(launch)
        loop = asyncio.get_running_loop()
        pumps = [
            loop.create_task(self._pump(process.stdout, launch.stdout, launch, "out")),
            loop.create_task(self._pump(process.stderr, launch.stderr, launch, "err")),
        ]
        launch.watch = loop.create_task(self._supervise(process, launch, pumps))
        return launch

    # -- interactive (5a: the suspend path, §11 P5) -----------------------------------

    @property
    def interactive_busy(self) -> bool:
        """True while a program owns the real terminal — which is when nothing else can run."""
        return self._interactive_busy

    @property
    def last_interactive(self) -> Optional[InteractiveRun]:
        """The most recent finished interactive run, for any UI that wants to show the outcome."""
        return self._last_interactive

    def run_interactive(self, argv: "Sequence[str] | str", *, title: str = "") -> InteractiveRun:
        """Hand the real terminal to one interactive program; block until it exits (§11 P5, 5a).

        The blocking call on the loop thread is the design, not an oversight: while the program
        runs the event loop is *not running at all* — the desktop is suspended along with the
        screen — and there is no other honest way to give a TUI the tty it talks to directly.
        Reaping is `subprocess.run`'s own `wait`: the child cannot outlive this call, and a zombie
        cannot be represented in the result.

        Nothing may escape from inside the suspend window: textual 8.2.8's `App.suspend` resumes
        application mode *after* its `yield` with no `finally`, so a propagating exception would
        leave the terminal cooked and the desktop never resumed (§0 P5 addendum). Every failure is
        therefore turned into an `InteractiveRun` — the caller always gets data.
        """
        if isinstance(argv, str):
            try:
                argv_list = split_command(argv)
            except ValueError as error:
                # The text is unparsable by definition, so the record takes the first bare token,
                # exactly like `_record_failed` does for the batch path (§9).
                return self._finish_interactive(
                    tuple(argv.split()[:1]), ProcessState.FAILED, error=str(error)
                )
        else:
            argv_list = [str(part) for part in argv]
        if not argv_list:
            return self._finish_interactive((), ProcessState.FAILED, error="no command given")
        if self._interactive_busy:
            # One program at a time (§11 P5). The loop being frozen makes this unreachable from
            # the UI; the guard is the contract, and it holds whatever the caller is.
            return self._finish_interactive(
                tuple(argv_list),
                ProcessState.FAILED,
                error="another interactive program already owns the terminal",
                title=title,
            )
        if self._handoff is None:
            return self._finish_interactive(
                tuple(argv_list),
                ProcessState.FAILED,
                error="this desktop has no terminal to hand over",
                title=title,
            )
        try:
            handoff = self._handoff()
        except HandoffUnavailable as refusal:
            return self._finish_interactive(
                tuple(argv_list),
                ProcessState.FAILED,
                error=str(refusal) or "this terminal cannot be suspended",
                title=title,
            )
        except Exception as error:  # noqa: BLE001 - a broken gate is a result, never a crash (§6)
            return self._finish_interactive(
                tuple(argv_list),
                ProcessState.FAILED,
                error=f"cannot take the terminal ({type(error).__name__})",
                title=title,
            )
        # Refuse an unresolvable program *before* handing the terminal over: `subprocess.run`
        # would also fail, but only after the desktop had visibly blinked out.
        if shutil.which(argv_list[0]) is None:
            return self._finish_interactive(
                tuple(argv_list),
                ProcessState.FAILED,
                error=f"{argv_list[0]}: command not found",
                title=title,
            )

        self._interactive_busy = True
        exit_code: Optional[int] = None
        error_text: Optional[str] = None
        state = ProcessState.EXITED
        started_at = time.time()
        try:
            try:
                with handoff:
                    try:
                        # The 5a child shares this tty and is our direct child: the same
                        # parent-death promise, so a desktop that dies inside the suspend
                        # window takes its program with it instead of orphaning it onto a
                        # shredded screen (the hook runs fork-side, one prctl).
                        completed = subprocess.run(argv_list, preexec_fn=_set_pdeathsig)
                        exit_code = completed.returncode
                    except KeyboardInterrupt:
                        # Termios is restored inside the suspend window, so ISIG is live again and a
                        # ^C reaches the *foreground process group* — which contains the desktop,
                        # because 5a deliberately adds no setpgroup: the program is *our* child on
                        # *our* tty. Interrupting both is the honest cheap-path answer (§0 P5
                        # addendum).
                        state, error_text = ProcessState.STOPPED, "interrupted (Ctrl-C)"
                    except OSError as os_error:
                        state = ProcessState.FAILED
                        error_text = os_error.strerror or f"{type(os_error).__name__}"
                    except BaseException as inner:  # noqa: BLE001 - see the no-raise note above
                        state = ProcessState.FAILED
                        error_text = f"{type(inner).__name__} inside the suspend window"
            except BaseException as gate_error:  # noqa: BLE001 - __enter__/__exit__ failures
                # The handoff window itself failed to open or to close cleanly: still a result.
                if state is ProcessState.EXITED and exit_code is None:
                    state = ProcessState.FAILED
                    error_text = f"cannot take the terminal ({type(gate_error).__name__})"
                elif error_text is None:
                    error_text = f"resumed with an error ({type(gate_error).__name__})"
        finally:
            self._interactive_busy = False
        return self._finish_interactive(
            tuple(argv_list),
            state,
            exit_code=exit_code,
            error=error_text,
            title=title,
            started_at=started_at,
        )

    def _finish_interactive(
        self,
        argv: tuple[str, ...],
        state: ProcessState,
        *,
        exit_code: Optional[int] = None,
        error: Optional[str] = None,
        title: str = "",
        started_at: Optional[float] = None,
    ) -> InteractiveRun:
        """Record one finished (or never-started) interactive run and make failures visible (§5)."""
        self._next_id += 1
        run = InteractiveRun(
            id=self._next_id,
            argv=argv,
            title=title or display_name(argv),
            state=state,
            exit_code=exit_code,
            error=strip_control(error) if error else None,
            started_at=started_at if started_at is not None else time.time(),
            ended_at=time.time(),
        )
        self._last_interactive = run
        LOG.info("interactive %s: %s", shlex.join(run.argv), run.summary)
        self._report_interactive(run)
        return run

    def _report_interactive(self, run: InteractiveRun) -> None:
        """The same visibility contract as the batch path: a failure is seen, not only logged."""
        if self._notify is None or self._closing:
            return
        if run.state is ProcessState.FAILED:
            self._notify.push(run.title, run.error or "failed to start", "error", source="launcher")
        elif run.exit_code and run.state is not ProcessState.STOPPED:
            self._notify.push(run.title, run.summary, "warning", source="launcher")

    # -- embedded pty (P7: the terminal that never leaves the desktop) -----------------

    async def launch_pty(
        self,
        argv: "Sequence[str] | str",
        *,
        title: str = "",
        rows: int = 10,
        cols: int = 60,
        term: Optional[str] = None,
        env_extra: Optional[dict] = None,
        on_bytes: Optional[Callable[[bytes], None]] = None,
    ) -> Launch:
        """Start a program on a **real pty** and track it like any other launch (§5, §11 P7).

        This is the pty half of the terminal: `pty.openpty()`, the child's stdio on the slave, the
        master read with `loop.add_reader`. The P7 contract — spawn, tracked, signalled, reaped
        through the same machinery as every other child, failures as `FAILED` launches plus a
        notification, never an exception — is what P11 builds *on*, not changes.

        P11 adds exactly three opt-in keywords; omitting them reproduces the P7 behaviour byte
        for byte (the line terminal and every existing caller is untouched):

        * `term` — the child's `TERM`, chosen by the caller per the §6 capability tier
          (`PTY_TERM` still answers when nobody does — §7: the claim follows what is rendered);
        * `env_extra` — further environment for the child (`COLORTERM` at the truecolour tier —
          nothing is advertised the caller's renderer cannot show);
        * `on_bytes` — the reader's chunks handed **verbatim** to a screen model. With a consumer
          the escape scrubber and the line-splitting stand down: the model parses the stream, and
          scrubbing first would only duplicate the work and lose the bytes the model must see.
        """
        if isinstance(argv, str):
            try:
                argv_list = split_command(argv)
            except ValueError as error:
                return self._record_failed(argv, str(error))
        else:
            argv_list = [str(part) for part in argv]
        if not argv_list:
            return self._record_failed("", "no command given")

        self._next_id += 1
        cap = max(10, self._settings.output_lines)
        launch = Launch(
            id=self._next_id,
            argv=tuple(argv_list),
            title=title or display_name(argv_list),
            stdout=deque(maxlen=cap),
            stderr=deque(maxlen=cap),
            pty_raw=on_bytes,
        )
        self._launches[launch.id] = launch
        LOG.info("pty launch %s", launch.command)
        try:
            master_fd, slave_fd = pty.openpty()
        except OSError as error:
            return self._finish_failed(
                launch, f"cannot open a terminal ({error.strerror or 'unsupported'})"
            )
        # The fd handoff must be atomic with respect to cancellation. CPython spawns
        # subprocesses through an internal worker thread whose fork cannot be aborted
        # mid-flight; if this coroutine died with the spawn in flight, a closing `finally`
        # here would run *after* the freed numbers were recycled by the next launch —
        # closing that next session's master and handing its child a queue nobody can
        # read (measured in P11 as the vanishing first line of a later terminal window:
        # the master EAGAINs forever while the child has long since printed). The shield
        # below makes the spawn finish *here* even under cancellation, so every fd this
        # call opened is closed only by this call.
        spawn = asyncio.ensure_future(
            self._exec_on_slave(argv_list, slave_fd, rows, cols, term, env_extra)
        )
        process = None
        cancelled = False
        while process is None:
            try:
                process = await asyncio.shield(spawn)
            except asyncio.CancelledError:
                cancelled = True  # the window died mid-spawn; the fork still lands, then we reap
            except FileNotFoundError:
                self._close_pty_fds(master_fd)
                return self._finish_failed(launch, f"{argv_list[0]}: command not found")
            except PermissionError:
                self._close_pty_fds(master_fd)
                return self._finish_failed(launch, f"{argv_list[0]}: permission denied")
            except OSError as error:
                self._close_pty_fds(master_fd)
                return self._finish_failed(launch, error.strerror or str(error))
        if cancelled or self._closing:
            # Nobody asked for this session any more (window cancelled mid-spawn, or the
            # desktop is shutting down): kill the group and close the fds — the same
            # promise `close_pty` makes, made here because its caller is gone.
            self._signal_group(launch, signal.SIGKILL)
            with contextlib.suppress(Exception):
                process.kill()
            launch.stop_requested = True
            launch.state = ProcessState.STOPPED
            launch.exit_code = None
            launch.ended_at = time.time()
            self._publish(launch)
            self.forget(launch.id)
            return launch
        launch.process = process
        launch.pid = process.pid
        launch.pty_master = master_fd
        launch.pty_rows, launch.pty_cols = rows, cols
        self._publish(launch)
        loop = asyncio.get_running_loop()
        loop.add_reader(master_fd, self._on_pty_readable, launch)
        launch.watch = loop.create_task(self._supervise_pty(process, launch))
        return launch

    async def _exec_on_slave(
        self,
        argv_list: list,
        slave_fd: int,
        rows: int,
        cols: int,
        term: Optional[str],
        env_extra: Optional[dict],
    ) -> asyncio.subprocess.Process:
        """The spawn half of `launch_pty`, run shielded so cancellation cannot orphan an fd."""
        self._set_winsize(slave_fd, rows, cols)
        home = paths.home_dir()
        child_env = {**os.environ, "TERM": PTY_TERM if term is None else term}
        if env_extra:
            child_env.update(env_extra)
        try:
            return await asyncio.create_subprocess_exec(
                *argv_list,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                # Own session → own process group: `close`/shutdown signals the whole tree, the
                # same rule as the batch path (§5), and the child cannot touch the desktop's tty.
                start_new_session=True,
                # Same parent-death promise as the batch path: a sudden desktop death SIGKILLs
                # the session's shell outright (its own jobs stay covered by the pts dying).
                preexec_fn=_set_pdeathsig,
                cwd=str(home) if home.is_dir() else None,
                env=child_env,
            )
        finally:
            # The parent never uses the slave side; holding it open would keep the master from
            # ever reporting EOF. (On success it is closed here, after the exec consumed it.)
            try:
                os.close(slave_fd)
            except OSError:  # pragma: no cover - the fd was already handed to the child
                pass

    @staticmethod
    def _close_pty_fds(master_fd: int) -> None:
        with contextlib.suppress(OSError):  # pragma: no cover - the fd was closed by a branch
            os.close(master_fd)

    def write_pty(self, launch: Launch, text: str) -> bool:
        """Send one line of input to the child (the view supplies the newline; we do not invent one)."""
        return self.write_pty_bytes(launch, text.encode("utf-8", "replace"))

    def write_pty_bytes(self, launch: Launch, data: bytes) -> bool:
        """Send raw bytes to the child (§11 P11: key encodings are bytes, not lines).

        The line-mode `write_pty` is this method with the UTF-8 step made explicit — same
        fd, same lifecycle, same honest `False` when the session is gone. Control bytes
        (CR, ESC, the SS3 arrows) must reach the child byte-exact; a string API would
        invite somebody to "helpfully" translate them.
        """
        if launch.pty_master is None or not launch.alive:
            return False
        try:
            os.write(launch.pty_master, data)
        except OSError as error:
            if error.errno == errno.EIO:
                self._pty_teardown(launch)  # the child is gone: stop reading, say nothing loud
            return False
        return True

    def resize_pty(self, launch: Launch, rows: int, cols: int) -> bool:
        """Hand the child a new window size: `TIOCSWINSZ` on the master (§5's real path)."""
        if launch.pty_master is None or rows <= 0 or cols <= 0:
            return False
        if (rows, cols) == (launch.pty_rows, launch.pty_cols):
            return True  # §8: an unchanged size emits no bytes and no SIGWINCH
        if self._set_winsize(launch.pty_master, rows, cols):
            launch.pty_rows, launch.pty_cols = rows, cols
            return True
        return False

    def close_pty(self, launch: Launch) -> Launch:
        """End the session and its whole process group now (window close, §11 P7 cleanup)."""
        if launch.pty_raw is not None:
            # P11: the byte sink is the view that is closing. Dropping it now makes any reader
            # callback still in flight a no-op against the dead window — the model would be
            # written to by nobody and nobody must be written to by it.
            launch.pty_raw = None
        if not launch.alive:
            self._pty_teardown(launch)
            return launch
        launch.stop_requested = True
        self._pty_teardown(launch)  # closing the master alone SIGHUPs the child *only* when it
        # took the tty as controlling terminal; the group kill is what we actually rely on.
        self._signal_group(launch, signal.SIGTERM)
        grace = max(0.0, self._settings.terminate_grace_seconds)
        loop = asyncio.get_running_loop()
        loop.call_later(grace, self._hard_kill, launch)
        if launch.watch is not None:
            # The window that reads this launch is closing: whoever was watching the output is
            # gone, so once the reaper settles, the finished record leaves the table too — the
            # same §8 promise `ProcessOutput.on_unmount` makes for the capture path.
            launch.watch.add_done_callback(lambda _task: self.forget(launch.id))
        return launch

    def _hard_kill(self, launch: Launch) -> None:
        if launch.alive:
            self._signal_group(launch, signal.SIGKILL)

    @staticmethod
    def _set_winsize(fd: int, rows: int, cols: int) -> bool:
        try:
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", max(1, rows), max(1, cols), 0, 0))
        except OSError:  # pragma: no cover - a pty that will not take a size
            return False
        return True

    def _on_pty_readable(self, launch: Launch) -> None:
        """Drain the master after a read-readiness edge: model or lines, publish (§8).

        Two consumers, one reader. With a `pty_raw` sink (P11's screen model) the chunk goes out
        **verbatim** — every byte the model must parse, nothing more copied (§8) — and the
        line/scrub path stands down: the renderer reads the model, and the rings would only
        duplicate it. Without one, the P7 contract stands exactly as written below.

        Every chunk ends a *line*, newline-terminated or not — the trailing fragment is rendered
        as it stands rather than held. That is the difference from the batch pump, and it is what
        makes a shell prompt appear while the shell is still waiting: the prompt is bytes with no
        newline, and a line-terminal must show it. Cross-chunk line splits are a cosmetic cost
        of that choice (64 KB chunks and terminal-width lines make them rare); holding the tail
        forever would hide the prompt forever.
        """
        if launch.pty_master is None:
            return
        try:
            data = os.read(launch.pty_master, CHUNK_BYTES)
        except OSError:  # EIO once the last slave fd closed: the child is gone.
            self._pty_teardown(launch)
            return
        if not data:
            self._pty_teardown(launch)
            return
        if launch.pty_raw is not None:
            launch.pty_raw(data)
            return
        text = _ANSI_ESCAPE.sub("", data.decode("utf-8", "replace"))
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        lines = [line for line in text.split("\n") if line]
        if lines:
            limit = self._settings.output_line_bytes
            self._absorb(lines, launch.stdout, launch, "out", limit)

    def _pty_teardown(self, launch: Launch) -> None:
        """Remove the reader and close the master — idempotent, because two paths reach it.

        The reader's EOF and the watch task both call this; whichever runs first does the work,
        and the second is a no-op. The fd count is the proof: one master per live session, none
        after teardown (the real-pty run asserts it).
        """
        fd = launch.pty_master
        if fd is None:
            return
        launch.pty_master = None
        # Close the fd *last*. If the reader callback can still be scheduled, a closed
        # number hands it a spurious EBADF/EIO — and if that read is the child's first,
        # the old code tore the session down while the child was still alive (measured
        # in P11: the window lost its stream and never recovered). Order: unregister,
        # then close, so a live selector never points at a recycled number (§11 P7's
        # fd-discipline promise, enforced in the one order that honours it).
        try:
            asyncio.get_running_loop().remove_reader(fd)
        except RuntimeError:  # pragma: no cover - teardown after the loop is gone
            pass
        try:
            os.close(fd)
        except OSError:  # pragma: no cover - already closed elsewhere
            pass

    async def _supervise_pty(self, process: asyncio.subprocess.Process, launch: Launch) -> None:
        """Reap the pty child, then settle — the same one-outcome-per-launch rule as `_supervise`."""
        exit_code: Optional[int] = None
        try:
            exit_code = await process.wait()
        except ProcessLookupError:  # pragma: no cover - reaped elsewhere
            exit_code = None
        self._pty_teardown(launch)
        launch.state = ProcessState.STOPPED if launch.stop_requested else ProcessState.EXITED
        launch.exit_code = exit_code
        launch.ended_at = time.time()
        launch.process = None
        LOG.info("pty launch %s: %s", launch.command, launch.exit_text)
        self._report(launch)
        self._publish(launch)

    # -- teardown ------------------------------------------------------------------

    async def stop(self, launch: Launch, *, grace: Optional[float] = None) -> Launch:
        """SIGTERM the process group, then SIGKILL whatever is still alive after `grace`."""
        if not launch.alive:
            return launch
        grace = self._settings.terminate_grace_seconds if grace is None else grace
        launch.stop_requested = True
        LOG.info("stopping %s (pid %s)", launch.command, launch.pid)
        self._signal_group(launch, signal.SIGTERM)
        deadline = time.monotonic() + max(0.0, grace)
        while launch.alive and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        if launch.alive:
            LOG.info("pid %s ignored SIGTERM, sending SIGKILL", launch.pid)
            self._signal_group(launch, signal.SIGKILL)
            deadline = time.monotonic() + 1.0
            while launch.alive and time.monotonic() < deadline:
                await asyncio.sleep(0.02)
        return launch

    async def kill(self, launch: Launch) -> Launch:
        if not launch.alive:
            return launch
        launch.stop_requested = True
        self._signal_group(launch, signal.SIGKILL)
        return launch

    async def await_exit(self, launch: Launch, *, timeout: float = 5.0) -> bool:
        """Wait for a launch's watch task. Tests use this to make reaping deterministic."""
        task = launch.watch
        if task is None:
            return not launch.alive
        with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError, Exception):
            await asyncio.wait_for(asyncio.shield(task), timeout)
        return not launch.alive

    async def shutdown(self) -> int:
        """Stop every remaining child and let the watchers reap. Nothing outlives the desktop."""
        self._closing = True
        targets = self.running
        for launch in targets:
            launch.stop_requested = True
            # Signal *before* the master close — the order `close_pty` learned in P11:
            # a child that wins the race may still print, and bytes arriving after the
            # teardown would read a recycled fd number as if they were ours.
            self._signal_group(launch, signal.SIGKILL)
            self._pty_teardown(launch)
        for _ in range(100):
            if not any(launch.alive for launch in targets):
                break
            await asyncio.sleep(0.02)
        return len(targets)

    def shutdown_now(self) -> int:
        """Synchronous kill for `on_unmount`, which cannot await.

        Signal delivery does not need the loop, and asyncio's child watcher reaps on the way out; a
        child that survived the desktop would hold the tty's process tree with nobody left to display
        it, so `SIGKILL` here is deliberate. Pty sessions additionally lose their master fd — a
        reader that will never run again must not keep an fd pinned (§11 P7 cleanup gate).
        """
        self._closing = True
        count = 0
        for launch in self.running:
            launch.stop_requested = True
            if self._signal_group(launch, signal.SIGKILL):
                count += 1
            self._pty_teardown(launch)
        return count

    # -- internals -----------------------------------------------------------------

    def _signal_group(self, launch: Launch, number: int) -> bool:
        """Signal the whole group when there is one, the process alone if the group is gone."""
        if launch.pid is None:
            return False
        try:
            os.killpg(launch.pid, number)
            return True
        except ProcessLookupError:
            launch.process = None
            return False
        except PermissionError:  # pragma: no cover - a child we may not signal
            LOG.warning("no permission to signal pid %s", launch.pid)
            return False
        except OSError as error:  # pragma: no cover - ESRCH variants, closed fd
            LOG.warning("cannot signal pid %s: %s", launch.pid, error)
            return False

    async def _pump(
        self,
        stream: Optional[asyncio.StreamReader],
        buffer: deque,
        launch: Launch,
        which: str,
    ) -> None:
        """Copy a pipe into its bounded ring buffer, publishing once per chunk (§8)."""
        if stream is None:  # pragma: no cover - create_subprocess_exec always gives us one
            return
        limit = self._settings.output_line_bytes
        leftover = ""
        while True:
            try:
                raw = await stream.read(CHUNK_BYTES)
            except (OSError, ValueError):  # pragma: no cover - the pipe died
                break
            if not raw:
                break
            text = leftover + raw.decode("utf-8", "replace")
            lines = text.split("\n")
            # The tail after the last newline is unfinished: carry it into the next chunk so a line
            # split across two reads is not rendered as two rows.
            leftover = lines.pop()
            if lines:
                self._absorb(lines, buffer, launch, which, limit)
            if len(leftover) > 4 * limit:
                # A child writing without newlines must not grow this buffer without bound (§8).
                self._absorb([leftover[:limit]], buffer, launch, which, limit)
                leftover = ""
        if leftover:
            self._absorb([leftover], buffer, launch, which, limit)

    def _absorb(
        self, lines: list[str], buffer: deque, launch: Launch, which: str, limit: int
    ) -> None:
        """Append whole lines to one capped buffer and fan out a single change event."""
        count = len(lines)
        cleaned = [
            # Control characters never reach the display: a tool's escape sequence must not act on the
            # user's own terminal (§9), and a line is capped so one blob cannot grow the buffer.
            strip_control(line)[:limit]
            for line in lines
        ]
        maxlen = buffer.maxlen
        if maxlen is not None:
            displaced = count - max(0, maxlen - len(buffer))
            if displaced > 0:
                launch.dropped += displaced
                # Extend the last maxlen rather than pushing 20k lines through a 40-slot deque.
                cleaned = cleaned[-maxlen:]
        buffer.extend(cleaned)
        if which == "out":
            launch.produced_out += count
        else:
            launch.produced_err += count
        self._publish(launch)

    async def _supervise(
        self, process: asyncio.subprocess.Process, launch: Launch, pumps: list[asyncio.Task]
    ) -> None:
        """Reap the child, then flush the pipes, then report. One outcome event per launch."""
        exit_code: Optional[int] = None
        try:
            exit_code = await process.wait()
        except ProcessLookupError:  # pragma: no cover - reaped elsewhere
            exit_code = None
        # The pipes reach EOF just after the exit; await them so no output is lost.
        for task in pumps:
            with contextlib.suppress(Exception):
                await task
        launch.state = ProcessState.STOPPED if launch.stop_requested else ProcessState.EXITED
        launch.exit_code = exit_code
        launch.ended_at = time.time()
        launch.process = None
        LOG.info("launch %s: %s", launch.command, launch.exit_text)
        self._report(launch)
        self._publish(launch)

    def _report(self, launch: Launch) -> None:
        """A failure is visible in the UI, not only in the log (§5)."""
        if self._notify is None or self._closing:
            return
        if launch.state is ProcessState.FAILED:
            self._notify.push(launch.title, launch.error or "failed to start", "error", source="launcher")
        elif launch.exit_code and not launch.stop_requested:
            # A child the desktop stopped on purpose is not a problem to report.
            self._notify.push(
                launch.title, f"exited with code {launch.exit_code}", "warning", source="launcher"
            )

    def _record_failed(self, command: str, error: str) -> Launch:
        """Record a launch that never happened. Must not raise, whatever `command` contains (§9)."""
        self._next_id += 1
        # The text is unparsable by definition here, so the title comes from the first bare token
        # rather than a second shlex pass that would fail the same way.
        first_word = command.split()[:1]
        cap = max(10, self._settings.output_lines)
        launch = Launch(
            id=self._next_id,
            argv=tuple(first_word),
            title=display_name(first_word),
            stdout=deque(maxlen=cap),
            stderr=deque(maxlen=cap),
        )
        self._launches[launch.id] = launch
        return self._finish_failed(launch, error)

    def _finish_failed(self, launch: Launch, error: str) -> Launch:
        launch.state = ProcessState.FAILED
        # Sanitised here, at the one door every failure message passes through: the four spawn errors
        # above interpolate argv[0] verbatim, and this text reaches the screen and the notification
        # history (§9).
        launch.error = strip_control(error)
        launch.ended_at = launch.started_at
        LOG.warning("launch %s: %s", launch.command or launch.title, launch.error)
        self._report(launch)
        self._publish(launch)
        return launch

    def _publish(self, launch: Launch) -> None:
        self.processes_changed.publish(launch)
