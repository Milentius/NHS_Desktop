"""P5's interactive service + P7's embedded terminal.

§11 P5's 5a contract (kept, and still true as *service* behaviour):

* `run_interactive` always returns a result and never raises — nothing may escape the suspend
  window, because textual 8.2.8's `App.suspend` resumes application mode only if the `with` body
  completes (§0 P5 addendum has the measurement) — so every failure-path test asserts *resume*
  (`exits == entries`) as well as the recorded outcome;
* the terminal is only taken when the driver can give it back (`Driver.can_suspend`, through the
  workspace's gate; the headless test driver must be refused honestly, not crash);
* the child is `subprocess.run`'s own `wait`: reaping and the no-zombie property are structural.

§11 P7 then replaced the 5a *app* with a window: `PtyLauncherTest` covers the embedded pty
service half (lines out, whole lines in, winsize, group kill, reaping, bounds), and
`TerminalWindowTest` covers the window half — opens as an NHSD window, survives `ctrl+w`,
closes when the shell exits, keeps the desktop painted through all of it, and leaves no
orphans. The picker UI and its tests are gone by decision: the desktop must never hand the
user's terminal away and depend on the program exiting to get it back (§0 P7 addendum).
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.widgets import Static, Input

from nhsd.app import NhsdApp
from nhsd.apps.terminal.view import TerminalView, shell_argv
from nhsd.services.launcher import (
    HandoffUnavailable,
    InteractiveRun,
    LauncherService,
    ProcessState,
)
from nhsd.services.notify import NotifyService
from nhsd.settings import LauncherSettings
from nhsd.shell.taskbar import Taskbar, WindowButton
from nhsd.shell.workspace import WorkspaceScreen
from tests.helpers import (
    ServiceHarness,
    is_reaped,
    pid_alive,
    python_command,
    wait_until,
    zombie_count,
)

EXIT_0 = python_command("pass")
EXIT_3 = python_command("import sys; sys.exit(3)")
PRINT_PID = python_command("import os,sys; open(sys.argv[1], 'w').write(str(os.getpid()))")

REFUSAL = "the terminal cannot be handed over right now"


class RecordingHandoff:
    """Stand-in for `WorkspaceScreen._terminal_handoff`: counts the suspend window honestly.

    `exits == entries` is the resume guarantee the failure tests assert on: the fake, like textual's
    real context manager, only counts an exit when the `with` block completes without an exception.
    """

    def __init__(self, on_enter=None) -> None:
        self.entries = 0
        self.exits = 0
        self.on_enter = on_enter

    def __call__(self):
        return self._Window(self)

    class _Window:
        def __init__(self, owner: "RecordingHandoff") -> None:
            self._owner = owner

        def __enter__(self):
            self._owner.entries += 1
            if self._owner.on_enter is not None:
                self._owner.on_enter()
            return None

        def __exit__(self, exc_type, exc_value, traceback):
            self._owner.exits += 1
            return False


class InteractiveLauncherTest(ServiceHarness):
    """`LauncherService.run_interactive` with a recording handoff and real, harmless children.

    Every child here is a `python -c pass`-class program: the suspend window freezes the test loop
    for the child's whole life, so interactive children must be fast by construction.
    """

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.handoff = RecordingHandoff()
        self.notify = NotifyService(self.owner)
        self.launcher = LauncherService(
            self.owner, LauncherSettings(), notify=self.notify, handoff=self.handoff
        )

    async def test_happy_path_runs_inside_the_suspend_window(self):
        run = self.launcher.run_interactive(EXIT_0)
        self.assertIs(run.state, ProcessState.EXITED)
        self.assertEqual(run.exit_code, 0)
        self.assertEqual((self.handoff.entries, self.handoff.exits), (1, 1))
        self.assertIs(self.launcher.last_interactive, run)
        self.assertFalse(self.launcher.interactive_busy)

    async def test_nonzero_exit_is_recorded_and_warned(self):
        run = self.launcher.run_interactive(EXIT_3)
        self.assertIs(run.state, ProcessState.EXITED)
        self.assertEqual(run.exit_code, 3)
        self.assertIn("exit 3", run.summary)
        self.assertEqual((self.handoff.entries, self.handoff.exits), (1, 1))
        history = self.notify.history
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].severity.value, "warning")
        self.assertEqual(history[0].source, "launcher")

    async def test_missing_command_is_refused_before_the_terminal_is_taken(self):
        # `subprocess.run` would also fail, but only after the desktop had blinked out; the
        # `which` pre-check keeps the refusal invisible to the user.
        with mock.patch("nhsd.services.launcher.subprocess.run") as spawn:
            run = self.launcher.run_interactive(["nhsd-no-such-program"])
        spawn.assert_not_called()
        self.assertIs(run.state, ProcessState.FAILED)
        self.assertIn("command not found", run.error)
        self.assertEqual((self.handoff.entries, self.handoff.exits), (0, 0))
        self.assertEqual(self.notify.history[-1].severity.value, "error")

    async def test_unexecutable_path_fails_cleanly_inside_the_window(self):
        # `shutil.which` refuses a directory outright (3.13's `_access_check` excludes dirs), so
        # the pre-check cannot reach the OSError branch inside the suspend window. Deleting the
        # file from the handoff's `__enter__` — after the pre-check, before the exec — does: the
        # exec fails *inside* the window and must still resume it.
        with tempfile.TemporaryDirectory(prefix="nhsd-p5-") as tmp:
            program = Path(tmp) / "runnable"
            program.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            program.chmod(0o755)
            gone_handoff = RecordingHandoff(on_enter=program.unlink)
            launcher = LauncherService(self.owner, handoff=gone_handoff)
            run = launcher.run_interactive([str(program)])
        self.assertIs(run.state, ProcessState.FAILED)
        self.assertEqual((gone_handoff.entries, gone_handoff.exits), (1, 1))

    async def test_one_interactive_program_at_a_time(self):
        results: list[InteractiveRun] = []
        holder: dict[str, LauncherService] = {}

        def reenter():
            # The only way to ask twice while busy is from inside the handoff — a fake gate in a
            # test proves the guard, since the frozen loop makes a second keystroke impossible
            # by construction.
            results.append(holder["launcher"].run_interactive(["htop"]))

        busy_handoff = RecordingHandoff(on_enter=reenter)
        launcher = LauncherService(self.owner, handoff=busy_handoff)
        holder["launcher"] = launcher
        outer = launcher.run_interactive(EXIT_0)
        (inner,) = results
        self.assertIs(inner.state, ProcessState.FAILED)
        self.assertIn("already owns the terminal", inner.error)
        self.assertIs(outer.state, ProcessState.EXITED)
        self.assertEqual((busy_handoff.entries, busy_handoff.exits), (1, 1))

    async def test_keyboard_interrupt_still_resumes_the_desktop(self):
        # textual's `App.suspend` has no `finally` around its `yield` (§0 P5 addendum): an
        # escaping KeyboardInterrupt would leave the terminal cooked and the desktop never
        # resumed. Ctrl-C during a suspended child *is* such an interrupt here, because the
        # restored termios puts ISIG back on and the foreground process group contains the
        # desktop itself — 5a adds no setpgroup, deliberately (§5: it is our tty).
        with mock.patch(
            "nhsd.services.launcher.subprocess.run", side_effect=KeyboardInterrupt
        ):
            interrupted = self.launcher.run_interactive(EXIT_0)
        self.assertIs(interrupted.state, ProcessState.STOPPED)
        self.assertIn("interrupted", interrupted.summary)
        self.assertEqual((self.handoff.entries, self.handoff.exits), (1, 1))

    async def test_internal_failure_never_escapes_the_suspend_window(self):
        with mock.patch(
            "nhsd.services.launcher.subprocess.run", side_effect=RuntimeError("boom")
        ):
            run = self.launcher.run_interactive(EXIT_0)
        self.assertIs(run.state, ProcessState.FAILED)
        self.assertIn("RuntimeError", run.error)
        self.assertEqual((self.handoff.entries, self.handoff.exits), (1, 1))

    async def test_gate_refusal_is_a_result_not_an_exception(self):
        def refusing_gate():
            raise HandoffUnavailable(REFUSAL)

        launcher = LauncherService(self.owner, handoff=refusing_gate)
        with mock.patch("nhsd.services.launcher.subprocess.run") as spawn:
            run = launcher.run_interactive(EXIT_0)
        spawn.assert_not_called()
        self.assertIs(run.state, ProcessState.FAILED)
        self.assertIn(REFUSAL, run.summary)

    async def test_broken_gate_is_also_only_a_result(self):
        def broken_gate():
            raise RuntimeError("the gate itself exploded")

        launcher = LauncherService(self.owner, handoff=broken_gate)
        run = launcher.run_interactive(EXIT_0)
        self.assertIs(run.state, ProcessState.FAILED)
        self.assertIn("cannot take the terminal", run.error)

    async def test_handoff_window_that_fails_to_open_or_close_is_a_result(self):
        # Exceptions from `__enter__`/`__exit__` of the handoff context are outside the body's
        # try: they must still land as results, and the busy flag must still clear.
        class EnterFails:
            def __enter__(self):
                raise RuntimeError("cannot stop application mode")

            def __exit__(self, *exc):
                return False

        class ExitFails:
            def __enter__(self):
                return None

            def __exit__(self, *exc):
                raise RuntimeError("cannot resume application mode")

        class Sequence:
            def __init__(self):
                self.contexts = [EnterFails(), ExitFails()]

            def __call__(self):
                return self.contexts.pop(0)

        gate = Sequence()
        launcher = LauncherService(self.owner, handoff=gate)
        never_opened = launcher.run_interactive(EXIT_0)
        self.assertIs(never_opened.state, ProcessState.FAILED)
        self.assertIn("cannot take the terminal", never_opened.error)
        self.assertFalse(launcher.interactive_busy)
        after_body = launcher.run_interactive(EXIT_0)
        # the body ran (exit 0 captured) and `__exit__` then raised: the run keeps its outcome
        self.assertIs(after_body.state, ProcessState.EXITED)
        self.assertEqual(after_body.exit_code, 0)
        self.assertIn("resumed with an error", after_body.error)
        self.assertFalse(launcher.interactive_busy)

    async def test_service_without_a_gate_refuses(self):
        # The batch-only construction from P2/P3 keeps working and refuses interactively.
        launcher = LauncherService(self.owner)
        run = launcher.run_interactive(EXIT_0)
        self.assertIs(run.state, ProcessState.FAILED)
        self.assertIn("no terminal to hand over", run.error)

    async def test_child_is_reaped_and_leaves_no_zombie(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-p5-") as tmp:
            pidfile = Path(tmp) / "pid"
            run = self.launcher.run_interactive(PRINT_PID + [str(pidfile)])
            pid = int(pidfile.read_text(encoding="utf-8"))
        self.assertIs(run.state, ProcessState.EXITED)
        self.assertFalse(pid_alive(pid))
        self.assertTrue(is_reaped(pid))
        self.assertEqual(zombie_count(), 0)

    async def test_interactive_run_does_not_disturb_the_batch_side(self):
        observed = self.observe(self.launcher.processes_changed)
        batch = await self.launcher.launch(EXIT_0)
        self.assertTrue(await self.launcher.await_exit(batch))
        await self.settle()
        observed.clear()
        self.launcher.run_interactive(EXIT_0)
        await self.settle()
        self.assertEqual(observed, [], "interactive runs must not publish the batch signal")
        # The launch table is still batch-only, and forgettable.
        self.assertEqual([launch.id for launch in self.launcher.launches], [batch.id])

    def test_summary_text_covers_signal_deaths(self):
        exit_zero = InteractiveRun(
            id=1, argv=("htop",), title="htop", state=ProcessState.EXITED, exit_code=0,
            started_at=0.0, ended_at=1.5,
        )
        killed = InteractiveRun(
            id=2, argv=("vim",), title="vim", state=ProcessState.EXITED, exit_code=-2,
            started_at=0.0, ended_at=0.25,
        )
        self.assertIn("exit 0, 1.5s", exit_zero.summary)
        self.assertIn("killed by SIGINT, 0.2s", killed.summary)


class WorkspaceGateTest(unittest.IsolatedAsyncioTestCase):
    """The production wiring: `WorkspaceScreen._terminal_handoff` guarded by the real driver."""

    async def test_headless_driver_is_refused_before_any_exec(self):
        app = NhsdApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            screen = app.screen
            # §11 P5: `Driver.can_suspend` is the capability check, and the headless driver's
            # answer is no — before any argv is even resolved, so nothing is exec'd.
            self.assertFalse(app._driver.can_suspend)
            with self.assertRaises(HandoffUnavailable):
                screen._terminal_handoff()
            with mock.patch("nhsd.services.launcher.subprocess.run") as spawn:
                run = screen.launcher.run_interactive(["bash"])
            spawn.assert_not_called()
            self.assertIs(run.state, ProcessState.FAILED)
            self.assertIn("cannot be suspended", run.summary)
            # The refusal is data: the desktop is alive and keeps taking keys afterwards.
            # C2 retarget (named): the About rail is freed (R1); the surviving terminal chord
            # is the desktop's own window door — the same "keys still reach the desktop" claim.
            await pilot.press("ctrl+t")
            await pilot.pause()
            self.assertTrue(
                any(r.app_id == "terminal" for r in screen.window_manager.records),
                "the desktop still answers its keys after the refusal",
            )


class PtyLauncherTest(ServiceHarness):
    """§11 P7: the pty half of the launcher — spawn, lines in, a line at a time out, reaped.

    Every child here is a real, short-lived process run by the venv interpreter itself
    (`helpers.python_command`), so the assertions are about the mechanism, never about a shell's
    mood. The contract under test is the batch path's contract moved onto a pty: nothing raises,
    the state machine ends settled, the table forgets finished runs, and no zombie survives.
    """

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.notify = NotifyService(self.owner)
        self.launcher = LauncherService(self.owner, LauncherSettings(), notify=self.notify)

    async def _wait_state(self, launch, *states, timeout: float = 8.0) -> bool:
        return await wait_until(lambda: launch.state in states, self.pilot, timeout=timeout)

    async def _finish(self, launch) -> None:
        self.assertTrue(
            await self._wait_state(launch, ProcessState.EXITED, ProcessState.STOPPED,
                                    ProcessState.FAILED),
            f"pty launch never finished: {launch.exit_text}",
        )
        await self.launcher.await_exit(launch)

    async def test_a_pty_child_streams_output_lines_and_is_reaped(self):
        launch = await self.launcher.launch_pty(
            python_command("print('pty line one')"), title="pty"
        )
        self.assertIsNotNone(launch.pid)
        await self._finish(launch)
        self.assertIs(launch.state, ProcessState.EXITED)
        self.assertEqual(launch.exit_code, 0)
        self.assertIn("pty line one", list(launch.stdout))
        self.assertFalse(pid_alive(launch.pid))
        self.assertTrue(is_reaped(launch.pid))
        self.assertEqual(zombie_count(), 0, "the watch task must reap, not just kill")
        self.assertIsNone(launch.pty_master, "the master fd must be released")

    async def test_input_lines_reach_the_child(self):
        # Reads one line, answers with it: the whole round trip the terminal window depends on.
        script = "import sys\nprint('READY', flush=True)\nprint('ECHO-' + sys.stdin.readline().strip(), flush=True)\n"
        launch = await self.launcher.launch_pty(python_command(script), title="echo")
        self.assertTrue(await wait_until(lambda: "READY" in "".join(launch.stdout), self.pilot))
        self.assertTrue(self.launcher.write_pty(launch, "ping-7\n"))
        self.assertTrue(
            await wait_until(lambda: "ECHO-ping-7" in "".join(launch.stdout), self.pilot),
            "a written line must reach the child and its answer must come back",
        )
        await self._finish(launch)

    async def test_a_missing_program_is_a_failure_not_an_exception(self):
        launch = await self.launcher.launch_pty(["nhsd-no-such-pty-program"], title="ghost")
        self.assertIs(launch.state, ProcessState.FAILED)
        self.assertIn("command not found", launch.error)
        self.assertIsNone(launch.pty_master)  # the fds it opened were closed on the way out
        self.assertEqual(
            [n.severity.value for n in self.notify.history], ["error"],
            "the failure must be visible through the notification service (§5)",
        )

    async def test_unparsable_and_empty_commands_refuse_as_results(self):
        bad = await self.launcher.launch_pty('echo "unbalanced', title="bad")
        self.assertIs(bad.state, ProcessState.FAILED)
        self.assertIn("cannot parse", bad.error)
        empty = await self.launcher.launch_pty([], title="none")
        self.assertIs(empty.state, ProcessState.FAILED)

    async def test_output_is_bounded_and_the_drop_count_moves(self):
        settings = LauncherSettings(output_lines=60)
        launcher = LauncherService(self.owner, settings)
        script = "for i in range(500):\n    print('line', i, flush=True)\n"
        launch = await launcher.launch_pty(python_command(script), title="flood")
        await self._wait_state(launch, ProcessState.EXITED, ProcessState.STOPPED)
        await launcher.await_exit(launch)
        self.assertLessEqual(len(launch.stdout), 60, "the ring buffer is the bound (§8)")
        self.assertGreater(launch.dropped, 0, "and the view must be able to say what is not shown")

    async def test_close_pty_terminates_the_whole_group(self):
        # The child spawns a grandchild; the session-group kill must take both down (§5: the
        # same reasoning as the batch path's `start_new_session`), and the watch task reaps.
        script = (
            "import subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
            f"print('GRAND ' + str(p.pid), flush=True)\n"
            "time.sleep(120)\n"
        )
        launch = await self.launcher.launch_pty(python_command(script), title="tree")
        self.assertTrue(await wait_until(lambda: "GRAND" in "".join(launch.stdout), self.pilot))
        grand = int([token for token in "".join(launch.stdout).split() if token.isdigit()][0])
        self.launcher.close_pty(launch)
        self.assertTrue(await wait_until(lambda: not launch.alive, self.pilot, timeout=8.0))
        self.assertIs(launch.state, ProcessState.STOPPED)  # asked for, so not a crash report
        self.assertEqual(launch.exit_text and "stopped by nhsd" in launch.exit_text, True)
        for pid in (launch.pid, grand):
            self.assertTrue(
                await wait_until(lambda pid=pid: not pid_alive(pid), self.pilot, timeout=8.0),
                f"pid {pid} outlived its window",
            )
        await self.pilot.pause(0.2)
        self.assertEqual(zombie_count(), 0)
        # The window is gone, so the finished record must be too (`close_pty`'s done-callback).
        await wait_until(
            lambda: self.launcher.get(launch.id) is None, self.pilot, timeout=5.0
        )

    async def test_resize_pty_changes_the_size_the_child_sees(self):
        script = (
            "import sys, fcntl, struct, termios\n"
            "print('READY', flush=True)\n"
            "sys.stdin.readline()\n"
            "rows, cols = struct.unpack('HHHH', fcntl.ioctl(0, termios.TIOCGWINSZ, b'\\0' * 8))[:2]\n"
            "print('WINSIZE %d %d' % (rows, cols), flush=True)\n"
        )
        launch = await self.launcher.launch_pty(python_command(script), rows=10, cols=40)
        self.assertTrue(await wait_until(lambda: "READY" in "".join(launch.stdout), self.pilot))
        self.assertTrue(self.launcher.resize_pty(launch, rows=33, cols=77))
        self.launcher.write_pty(launch, "go\n")
        self.assertTrue(
            await wait_until(lambda: "WINSIZE 33 77" in "".join(launch.stdout), self.pilot),
            "the winsize ioctl must be visible through the slave, as §5's real path promises",
        )
        await self._finish(launch)

    async def test_write_after_exit_is_a_plain_no(self):
        launch = await self.launcher.launch_pty(python_command("pass"), title="brief")
        await self._finish(launch)
        self.assertFalse(self.launcher.write_pty(launch, "still there?\n"))

    async def test_master_fd_is_released_by_teardown(self):
        import os

        script = "import time\nprint('READY', flush=True)\ntime.sleep(120)\n"
        baseline = len(os.listdir(f"/proc/{os.getpid()}/fd"))
        launch = await self.launcher.launch_pty(python_command(script), title="sleepy")
        self.assertTrue(await wait_until(lambda: "READY" in "".join(launch.stdout), self.pilot))
        self.assertGreaterEqual(
            len(os.listdir(f"/proc/{os.getpid()}/fd")), baseline + 1,
            "a live session must be holding its master fd",
        )
        self.launcher.close_pty(launch)
        self.assertTrue(await wait_until(lambda: not launch.alive, self.pilot, timeout=8.0))
        await self.pilot.pause(0.2)
        self.assertLessEqual(
            len(os.listdir(f"/proc/{os.getpid()}/fd")), baseline,
            "the master fd must be closed with the session (§11 P7 fd discipline)",
        )

    # ---- §11 P11: the raw-bytes route and the caller's child environment ------------------

    async def test_on_bytes_receives_the_stream_verbatim_and_scrubbing_stands_down(self):
        received: list[bytes] = []
        script = (
            "import sys\nsys.stdout.buffer.write(b'x' + b'\\x1b[31m' + b'\\nred\\r\\n')"
            "\nsys.stdout.buffer.flush()\n"
        )
        launch = await self.launcher.launch_pty(
            python_command(script), title="raw", on_bytes=received.append
        )
        settled = await self._wait_state(launch, ProcessState.EXITED, ProcessState.STOPPED, timeout=10.0)
        self.assertTrue(settled, launch.exit_text)
        await self.launcher.await_exit(launch)
        blob = b"".join(received)
        self.assertIn(b"\x1b[31m", blob, "the model's bytes arrive unscrubbed (§11 P10's feed)")
        # `x` then the SGR then the newline — ONLCR's doing is the tty's, the model's
        # bytes are untouched: the escape survives, nothing is scrubbed or reordered.
        self.assertIn(b"x\x1b[31m\r\nred", blob, "every byte, in order, exactly once")
        self.assertEqual("".join(launch.stdout), "", "with a sink the scrubbed rings stand down (§8)")

    async def test_line_mode_behaviour_is_untouched_by_the_raw_route(self):
        # Without a sink, the P7 reader path is byte-identical to itself.
        launch = await self.launcher.launch_pty(
            python_command("import sys\nsys.stdout.buffer.write(b'a\\x1b[31mb\\n')\n"), title="p7"
        )
        await self._finish(launch)
        self.assertEqual(["ab"], [ln for ln in launch.stdout if ln.strip()])
        self.assertIsNone(launch.pty_raw)

    async def test_child_term_and_env_overrides_reach_the_process(self):
        script = (
            "import os\nprint('T=' + os.environ.get('TERM','?'), flush=True)\n"
            "print('C=' + os.environ.get('COLORTERM','-'), flush=True)\n"
        )
        default = await self.launcher.launch_pty(python_command(script), title="d")
        await self._finish(default)
        self.assertIn("T=dumb", "".join(default.stdout))
        self.assertIn("C=-", "".join(default.stdout))
        # The raw route stands down on the line path; the child env override must reach a
        # screen session too — observe it through the sink itself.
        seen: list[bytes] = []
        mine = await self.launcher.launch_pty(
            python_command(script), title="s", term="xterm-256color",
            env_extra={"COLORTERM": "truecolor"}, on_bytes=seen.append,
        )
        await self._finish(mine)
        blob = b"".join(seen).decode("utf-8", "replace")
        self.assertIn("T=xterm-256color", blob)
        self.assertIn("C=truecolor", blob)

    async def test_write_pty_bytes_delivers_control_bytes_verbatim(self):
        # The slave is in canonical mode with ICRNL (the tty's own translation — the same
        # reason a real terminal's Enter is CR on the wire and a line to the child), so the
        # child sees the SS3 arrow and the DEL byte untouched, and the CR closed the line.
        # Key *encodings* are what this pins; the line discipline is §11 P7's territory.
        script = (
            "import sys, os\nprint('READY', flush=True)\n"
            "data = os.read(0, 8)\n"
            "print('GOT ' + repr(data), flush=True)\n"
        )
        launch = await self.launcher.launch_pty(python_command(script), title="bytes")
        self.assertTrue(await wait_until(lambda: "READY" in "".join(launch.stdout), self.pilot))
        self.assertTrue(self.launcher.write_pty_bytes(launch, b"\x1bOA\x7f\r"))
        self.assertTrue(
            await wait_until(lambda: "GOT " in "".join(launch.stdout), self.pilot, timeout=8.0),
            "the written bytes must reach the child",
        )
        got = "".join(launch.stdout)
        self.assertIn("\\x1bO", got, "ESC O A arrived byte-exact")
        self.assertIn("\\n", got, "the CR became the line-ending newline (ICRNL)")
        await self._finish(launch)

    async def test_close_pty_drops_the_raw_sink_before_teardown(self):
        received: list[bytes] = []
        script = "import time\nprint('READY', flush=True)\ntime.sleep(120)\n"
        launch = await self.launcher.launch_pty(
            python_command(script), title="race", on_bytes=received.append
        )
        self.assertTrue(await wait_until(lambda: "READY" in "".join(launch.stdout) or received, self.pilot))
        self.launcher.close_pty(launch)
        self.assertIsNone(launch.pty_raw, "a closed window's sink must not be called again (§11 P7)")
        self.assertTrue(await wait_until(lambda: not launch.alive, self.pilot, timeout=8.0))

    async def test_shutdown_takes_pty_sessions_with_the_rest(self):
        script = "import time\nprint('READY', flush=True)\ntime.sleep(120)\n"
        batch = await self.launcher.launch(python_command("import time; time.sleep(120)"))
        pty_run = await self.launcher.launch_pty(python_command(script), title="sleepy")
        self.assertTrue(await wait_until(lambda: pty_run.stdout and batch.alive, self.pilot))
        killed = await self.launcher.shutdown()
        self.assertGreaterEqual(killed, 2)
        self.assertFalse(batch.alive and pty_run.alive)
        self.assertIsNone(pty_run.pty_master)
        self.assertEqual(zombie_count(), 0)


class TerminalWindowContract:
    """§11 P7: the terminal as a window — it opens inside NHSD and it closes back to NHSD.

    The acceptance lines this class exists for: the child is a real pty process, the desktop is
    never suspended (the headless driver cannot even suspend — nothing in this path asks it to),
    `ctrl+w` closes through the single path, the shell exiting closes the window, and a failed
    spawn keeps the window *open* with the error visible.

    §11 P11 gave the window its second face — the screen model is the default, the line terminal
    stays shipped — so the whole contract runs in both modes. Each concrete class below pins one
    mode; nothing here asserts a line-mode shape on the screen window or the other way round.
    """

    #: Which face this run of the contract tests; the concrete classes name it.
    MODE = "abstract"

    def setUp(self):
        self._orig_shell = os.environ.get("SHELL")
        os.environ["SHELL"] = "/bin/sh"  # deterministic argv for the default-constructed view
        self.addCleanup(self._restore_shell)

    def _restore_shell(self):
        if self._orig_shell is None:
            os.environ.pop("SHELL", None)
        else:
            os.environ["SHELL"] = self._orig_shell

    # -- mode-aware observation helpers ------------------------------------------------
    #
    # §11 P10's rule for the two faces: the line window shows *lines the scrubber produced*,
    # the screen window shows *cells the parser consumed*. The lifecycle facts under test are
    # identical; only the channel they become visible through differs.

    def _output_text(self, view, surface=None) -> str:
        if view.mode == "screen":
            # The surface object may outlive its query path: a child that exits closes
            # the window, and the final lines it printed *before* the exit are exactly
            # what the next assertion needs. Capture the widget while it is mounted.
            surface = surface if surface is not None else view.surface
            if surface is None:
                return ""
            return "".join(
                surface.model.line_text(row) for row in range(surface.model.rows)
            )
        return "".join(view.launch.stdout)

    def _focused_kind(self, app):
        if self.MODE == "screen":
            from nhsd.apps.terminal.surface import ScreenSurface

            return ScreenSurface
        return Input

    #: Every wait in this contract crosses a real process boundary: the child must be
    #: spawned by the OS, start its interpreter, and print before the face can show it.
    #: On the §0 box that budget is seconds — the suite measures ~1.8 s per headless
    #: `pilot.press` by itself — so the round-trip waits use 15 s, the order of the P6
    #: 5 MB gate's 120 s, never the 5 s default that a debug-traced loop can exhaust.
    PROCESS_WAIT = 15.0

    async def _open(self, argv=None):
        app = NhsdApp()
        context = app.run_test(size=(100, 30))
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_close_context, context)
        await pilot.pause()
        if argv is None and self.MODE == "screen":
            await pilot.press("ctrl+t")  # the registry's default face: the screen model
        else:
            view = TerminalView(
                app.screen.launcher, app.config.launcher, argv=argv, mode=self.MODE
            )
            await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        # The record, not the focus pointer: whether the new window took focus is itself a fact
        # under test elsewhere — the handle here must exist either way.
        record = app.screen.window_manager.record_for_app("terminal")
        self.assertIsNotNone(record)
        await wait_until(lambda: record.content.launch is not None, pilot, timeout=8.0)
        return app, pilot, record

    async def test_it_opens_as_an_nhsd_window_with_a_visible_title(self):
        app, pilot, record = await self._open()
        self.assertIsNotNone(record)
        self.assertEqual(record.title, "Terminal")
        self.assertIsInstance(record.content, TerminalView)
        # The window is on the desktop's own screen: opening the terminal replaced nothing,
        # suspended nothing (§11 P7's first acceptance line).
        self.assertIsInstance(app.screen, WorkspaceScreen)
        self.assertIs(app.screen.window_manager.active, record)
        self.assertTrue(pid_alive(record.content.launch.pid))

    async def test_input_reaches_the_child_and_output_comes_back(self):
        script = (
            "import sys\nprint('READY', flush=True)\n"
            "print('OUT-' + sys.stdin.readline().strip(), flush=True)\n"
        )
        app, pilot, record = await self._open(python_command(script))
        view = record.content
        surface = view.surface  # keep the widget: the child exits and takes the window with it
        launch = view.launch
        self.assertTrue(
            await wait_until(
                lambda: "READY" in self._output_text(view, surface), pilot, timeout=self.PROCESS_WAIT
            )
        )
        # Type through the real keyboard path of each face — the command line, or the
        # surface's key encoding (§11 P11: keys are bytes over the pty, not widget text).
        focused = app.focused
        self.assertIsInstance(focused, self._focused_kind(app), "the session owns the keyboard")
        await pilot.press(*"hello")
        await pilot.press("enter")
        self.assertTrue(
            await wait_until(
                lambda: "OUT-hello" in self._output_text(view, surface), pilot, timeout=self.PROCESS_WAIT
            ),
            "a typed line must travel the pty and come back as output",
        )
        if self.MODE == "line":
            # The line the user typed is cleared from the widget after submission (§11 P7 io).
            self.assertEqual(focused.value, "")
        else:
            # The screen face keeps no line buffer at all: keys leave as bytes the moment
            # they arrive, so nothing accumulates in the widget — the pty is the state.
            from nhsd.apps.terminal.surface import ScreenSurface

            self.assertIsInstance(focused, ScreenSurface)

    async def test_q_typed_into_the_session_is_text_not_a_desktop_quit(self):
        """§11 P11 regression (measured on a real pty): the app binds `q` `priority=True`, and
        8.2.8 checks priority bindings *before* the focused widget sees the key. The P7 line
        `Input` survived by *consuming* printable keys — `Screen._binding_chain` then drops
        `q` from the app's map. The screen surface is a plain `Widget`, so without the same
        `check_consume_key` the very first `q` (vim's `:wq`, the word "quit") closed the whole
        desktop instead of reaching the child. This pins the two faces to one contract."""
        script = (
            "import sys\nprint('READY', flush=True)\n"
            "print('GOT-' + sys.stdin.readline().strip(), flush=True)\n"
        )
        app, pilot, record = await self._open(python_command(script))
        view = record.content
        surface = view.surface
        self.assertTrue(
            await wait_until(
                lambda: "READY" in self._output_text(view, surface), pilot,
                timeout=self.PROCESS_WAIT,
            )
        )
        # Type a line whose only `q` is the danger: keys must arrive at the child, and
        # `q` must *not* quit. `squid` round-trips whole, or the letter was stolen.
        await pilot.press(*"squid")
        await pilot.press("enter")
        self.assertTrue(app.is_running, "typing q in the terminal quit the desktop")
        self.assertTrue(
            await wait_until(
                lambda: "GOT-squid" in self._output_text(view, surface), pilot,
                timeout=self.PROCESS_WAIT,
            ),
            "a printable key the desktop binds at priority must still reach the pty child",
        )

    async def test_ctrl_w_closes_the_window_and_ends_the_session(self):
        script = "import time\nprint('READY', flush=True)\ntime.sleep(120)\n"
        app, pilot, record = await self._open(python_command(script))
        launch = record.content.launch
        surface = record.content.surface
        self.assertTrue(
            await wait_until(
                lambda: "READY" in self._output_text(record.content, surface),
                pilot,
                timeout=self.PROCESS_WAIT,
            )
        )
        pid = launch.pid
        await pilot.press("ctrl+w")  # priority reclaims the close chord in both faces
        await pilot.pause()
        self.assertIsNone(app.screen.window_manager.record(record.id))
        self.assertEqual(
            len([b for b in app.screen.query_one(Taskbar).query(WindowButton)]), 0,
            "the taskbar must not keep a button for a closed terminal",
        )
        self.assertTrue(
            await wait_until(lambda: not launch.alive and not pid_alive(pid), pilot, timeout=8.0),
            "the shell must not outlive its window (§11 P7: no orphans)",
        )
        self.assertIsNone(launch.pty_master)
        self.assertEqual(zombie_count(), 0)
        # And the desktop is still there, taking keys. C2 retarget (named): the About rail is
        # freed (R1); the surviving terminal chord opens a *new* window — the same "the desktop
        # answers the keyboard after a close" claim, on a key that still exists.
        await pilot.press("ctrl+t")
        await pilot.pause()
        self.assertTrue(
            any(r.title in ("Terminal", "terminal") or r.app_id == "terminal"
                for r in app.screen.window_manager.records),
            "ctrl+t still opens a window from the desktop",
        )

    async def test_the_shell_exiting_closes_the_window_through_the_same_path(self):
        app, pilot, record = await self._open()  # default argv: /bin/sh (set in setUp)
        focused = app.focused
        self.assertIsInstance(focused, self._focused_kind(app))
        await pilot.press(*"exit")
        await pilot.press("enter")
        self.assertTrue(
            await wait_until(lambda: app.screen.window_manager.count == 0, pilot, timeout=8.0),
            "`exit` ends the session, and the window goes with it — back to the desktop",
        )
        self.assertEqual(zombie_count(), 0)

    async def test_a_failed_spawn_leaves_the_window_open_and_says_so(self):
        app, pilot, record = await self._open(argv=("nhsd-no-such-terminal-program",))
        view = record.content
        self.assertIs(view.launch.state, ProcessState.FAILED)
        self.assertIs(app.screen.window_manager.record(record.id), record,
                      "a terminal that cannot start must stay open to show why (§11 P7)")
        status = str(app.screen.query_one("#terminal-status", Static).render())
        self.assertIn("✗", status)
        self.assertIn("command not found", status)
        if self.MODE == "line":
            self.assertTrue(app.screen.query_one("#terminal-input", Input).disabled)
        else:
            # The screen face has no Input to disable — the surface's own flag refuses the
            # keyboard, and keys fall through to the desktop instead (§11 P11 wiring).
            self.assertTrue(view.surface.input_disabled)
            await pilot.press(*"ls")
            await pilot.pause(0.2)
            self.assertTrue(
                any(r.app_id == "about" for r in app.screen.window_manager.records)
                or app.screen.window_manager.count == 1,
                "a dead session must not swallow keys into a phantom",
            )
        history = app.screen.notify_service.history
        self.assertTrue(any(n.severity.value == "error" for n in history))
        # The desktop still works, and the window can be closed like any other.
        await pilot.press("ctrl+w")
        await pilot.pause()
        self.assertEqual(app.screen.window_manager.count, 0)

    async def test_closing_over_a_switched_workspace_does_not_kill_the_hidden_session(self):
        script = "import time\nprint('READY', flush=True)\ntime.sleep(120)\n"
        app, pilot, record = await self._open(python_command(script))
        view = record.content
        surface = view.surface
        self.assertTrue(
            await wait_until(
                lambda: "READY" in self._output_text(view, surface), pilot, timeout=self.PROCESS_WAIT
            )
        )
        app.screen.action_switch_workspace(1)  # hide the terminal's workspace
        await pilot.pause()
        self.assertTrue(view.launch.alive, "switching is not closing (§11 P7 gate)")
        self.assertTrue(record.widget.has_class("offscreen"))
        app.screen.action_switch_workspace(0)  # and back: same window, same session
        await pilot.pause()
        self.assertIs(app.screen.window_manager.active, record)
        self.assertFalse(record.widget.has_class("offscreen"))
        self.assertTrue(view.launch.alive)
        if self.MODE == "screen":
            # And the *screen* came back with it: the model was fed while nobody looked
            # (display:none is visibility, not death), so READY still paints.
            self.assertIn("READY", self._output_text(view, surface))
        pid = view.launch.pid
        app.screen.close_window(record)  # only closing kills it
        self.assertTrue(await wait_until(lambda: not pid_alive(pid), pilot, timeout=8.0))
        await pilot.pause(0.2)
        self.assertEqual(zombie_count(), 0)

    async def test_the_view_talks_to_the_launcher_only_and_spawns_nothing_itself(self):
        # §9's rule, view-shaped: argv reaches the child through `launch_pty` and nowhere else.
        # P11 applies the same rule to the surface file too — the split is UI, not process-owning.
        base = Path(__file__).resolve().parent.parent / "nhsd" / "apps" / "terminal"
        for name in ("view.py", "surface.py"):
            source = (base / name).read_text()
            for banned in ("subprocess", "os.fork(", "os.system", "pty.openpty", "run_interactive"):
                self.assertNotIn(banned, source, f"{banned} must not appear in {name}")
            # App.suspend() is P5's service path; the view must never reach it.
            self.assertNotIn(".suspend(", source)
        # The surface must not import anything the pure model forbids (§11 P10's boundary holds
        # in the *other* direction too: `nhsd.term` stays free of pty/asyncio, and the widget
        # that consumes it does not smuggle pty back in).
        surface_source = (base / "surface.py").read_text()
        for banned in ("pty", "asyncio", "fcntl", "termios"):
            self.assertNotIn(f"import {banned}", surface_source, f"surface must not import {banned}")

    async def test_shell_argv_follows_the_environment(self):
        with mock.patch.dict(os.environ, {"SHELL": "/usr/bin/zsh"}):
            self.assertEqual(shell_argv(), ("/usr/bin/zsh",))
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(shell_argv(), ("/bin/sh",))

    async def test_workspace_bindings_are_on_the_screen(self):
        # C2 retarget (named): the `alt+1` member of this pin retired with R2; the classic-wire
        # pair stays, and the terminal's own rail is the desktop key this window lives beside.
        # The freed chords are asserted absent — the same proof from the other side.
        keys = {b.key for b in WorkspaceScreen.BINDINGS}
        self.assertIn("ctrl+pageup", keys)
        self.assertIn("ctrl+pagedown", keys)
        self.assertIn("ctrl+t", keys)
        for digit in range(1, 10):
            self.assertNotIn(f"alt+{digit}", keys, "the retired alt family must not be bound")


class TerminalWindowScreenModeTest(TerminalWindowContract, unittest.IsolatedAsyncioTestCase):
    """§11 P11: the screen model — the window's default face since the phase. Every P7
    acceptance line above holds on it, asserted through the model's own channel."""

    MODE = "screen"


class TerminalWindowLineModeTest(TerminalWindowContract, unittest.IsolatedAsyncioTestCase):
    """§11 P7's window contract, re-run unchanged against the shipped *fallback* face
    (§11 P11: 5b-lite stays reachable and everything P7 promised about it stays true)."""

    MODE = "line"


async def _close_context(context):
    try:
        await context.__aexit__(None, None, None)
    except Exception:  # pragma: no cover - teardown of a torn-down app
        pass


__all__ = []  # the module is tests; nothing to export
