"""Launcher service: spawn, capture, signal, reap, clean up (§11 P2 gate).

Real child processes, harmless commands, temporary directories only — nothing reads the user's home
directory, and every long-lived child is stopped before the test ends.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from nhsd.services.launcher import (
    Launch,
    LauncherService,
    ProcessState,
    display_name,
    signal_name,
    split_command,
)
from nhsd.services.notify import NotifyService
from nhsd.settings import LauncherSettings
from tests.helpers import ServiceHarness, is_reaped, pid_alive, python_command, wait_until

ECHO = python_command("import sys; print('hello out'); print('bad news', file=sys.stderr)")
EXIT_3 = python_command("import sys; sys.exit(3)")
SLEEP = python_command("import time; time.sleep(30)")
NOISY = python_command("for i in range(2000): print(f'line {i}')")
LONG_LINE = python_command("print('x' * 5000)")
ESCAPES = python_command("print('before\\x1b[31mdanger\\x1b[0mafter')")
PRINT_PID = python_command(
    "import os,sys,time; print(os.getpid(), flush=True); time.sleep(30)"
)
# A child that spawns its own child: only a process-group kill stops both.
GRANDCHILD = python_command(
    "import subprocess,sys,time;"
    "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)']);"
    "print(child.pid, flush=True); time.sleep(30)"
)


class SplitCommandTest(unittest.TestCase):
    """§9: argv lists only, never a shell."""

    def test_plain_command_and_flags(self):
        self.assertEqual(split_command("df -h /"), ["df", "-h", "/"])

    def test_quoted_argument_keeps_its_space(self):
        self.assertEqual(split_command('grep "two words" file'), ["grep", "two words", "file"])

    def test_shell_metacharacters_stay_literal(self):
        # No shell means `|` is an argument. The command will fail on its own merits; it must never
        # be interpreted, because that is the injection path §9 closes.
        self.assertEqual(split_command("ls | wc"), ["ls", "|", "wc"])
        self.assertEqual(split_command("echo a > b"), ["echo", "a", ">", "b"])
        self.assertEqual(split_command("echo *.py"), ["echo", "*.py"])

    def test_empty_input_is_rejected(self):
        for text in ("", "   ", "\t"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    split_command(text)

    def test_unbalanced_quote_is_rejected_with_a_reason(self):
        with self.assertRaises(ValueError) as caught:
            split_command('echo "unclosed')
        self.assertIn("cannot parse", str(caught.exception))

    def test_never_names_a_shell(self):
        for text in ("true; rm -rf /", "$(id)", "`id`"):
            argv = split_command(text)
            self.assertNotIn("sh", argv)
            self.assertNotIn("bash", argv)


class DisplayHelpersTest(unittest.TestCase):
    def test_display_name_uses_the_program_not_the_path(self):
        self.assertEqual(display_name(["/usr/bin/df", "-h"]), "df")

    def test_display_name_strips_control_characters(self):
        messy = "/tmp/we" + "\t" + "ir" + "\x1b" + "[31md"
        self.assertEqual(display_name([messy]), "weir[31md")

    def test_display_name_survives_an_empty_argv(self):
        self.assertEqual(display_name([]), "command")

    def test_signal_name_is_readable(self):
        self.assertEqual(signal_name(15), "SIGTERM")
        self.assertEqual(signal_name(9), "SIGKILL")

    def test_unknown_signal_number_is_still_printable(self):
        self.assertEqual(signal_name(200), "signal 200")


class LaunchRecordTest(unittest.TestCase):
    def make(self, **changes) -> Launch:
        launch = Launch(id=1, argv=("tool",), title="tool", **changes)
        return launch

    def test_running_text_reports_elapsed_not_exit(self):
        self.assertIn("running", self.make().exit_text)

    def test_failure_shows_the_reason(self):
        launch = self.make(state=ProcessState.FAILED, error="tool: command not found")
        self.assertEqual(launch.exit_text, "tool: command not found")

    def test_exit_code_is_reported(self):
        launch = self.make(state=ProcessState.EXITED, exit_code=3)
        launch.started_at = 0.0
        launch.ended_at = 1.0
        self.assertIn("exit 3", launch.exit_text)
        self.assertAlmostEqual(launch.duration, 1.0, places=1)

    def test_signal_death_names_the_signal(self):
        launch = self.make(state=ProcessState.EXITED, exit_code=-15)
        self.assertIn("SIGTERM", launch.exit_text)

    def test_stop_by_the_desktop_is_labelled_as_such(self):
        launch = self.make(state=ProcessState.STOPPED, exit_code=-9, stop_requested=True)
        self.assertIn("stopped by nhsd", launch.exit_text)

    def test_tail_returns_only_new_lines_and_a_cursor(self):
        launch = self.make()
        launch.stdout.extend(["a", "b", "c"])
        launch.produced_out = 3
        lines, cursor = launch.tail("out", 0)
        self.assertEqual(lines, ["a", "b", "c"])
        self.assertEqual(cursor, 3)
        self.assertEqual(launch.tail("out", 3), ([], 3))

    def test_tail_after_the_buffer_wrapped_gives_what_is_left(self):
        from collections import deque

        launch = self.make()
        launch.stdout = deque(["y", "z"], maxlen=2)
        launch.produced_out = 50
        lines, cursor = launch.tail("out", 48)
        self.assertEqual(lines, ["y", "z"])
        self.assertEqual(cursor, 50)


class LauncherSpawnTest(ServiceHarness):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.notified = NotifyService(self.owner)
        self.launcher = LauncherService(self.owner, LauncherSettings(), notify=self.notified)
        self.addAsyncCleanup(self.launcher.shutdown)

    async def test_successful_launch_captures_stdout(self):
        launch = await self.launcher.launch(python_command("print('hello out')"))
        self.assertEqual(launch.state, ProcessState.RUNNING)  # returns without waiting (§8)
        self.assertIsNotNone(launch.pid)
        self.assertTrue(await self.launcher.await_exit(launch))
        self.assertEqual(list(launch.stdout), ["hello out"])
        self.assertEqual(launch.exit_code, 0)
        self.assertEqual(launch.state, ProcessState.EXITED)

    async def test_stdout_and_stderr_are_kept_apart(self):
        launch = await self.launcher.launch(ECHO)
        await self.launcher.await_exit(launch)
        self.assertEqual(list(launch.stdout), ["hello out"])
        self.assertEqual(list(launch.stderr), ["bad news"])

    async def test_command_not_found_is_a_record_not_an_exception(self):
        launch = await self.launcher.launch(["nhsd-not-a-real-program-xyz"])
        self.assertIs(launch.state, ProcessState.FAILED)
        self.assertIn("command not found", launch.error or "")
        self.assertIsNone(launch.pid)
        self.assertEqual(launch.exit_code, None)

    async def test_permission_denied_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "not-executable"
            script.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
            script.chmod(0o644)
            launch = await self.launcher.launch([str(script)])
        self.assertIs(launch.state, ProcessState.FAILED)
        self.assertIn("permission denied", launch.error or "")

    async def test_directory_as_command_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            launch = await self.launcher.launch([directory])
        self.assertIs(launch.state, ProcessState.FAILED)
        self.assertTrue(launch.error)

    async def test_typed_string_is_split_not_shelled(self):
        launch = await self.launcher.launch("nhsd-not-a-real-program-xyz --flag")
        self.assertIs(launch.state, ProcessState.FAILED)
        self.assertEqual(launch.argv, ("nhsd-not-a-real-program-xyz", "--flag"))
        self.assertEqual(launch.command, "nhsd-not-a-real-program-xyz --flag")

    async def test_unparsable_string_fails_before_any_spawn(self):
        launch = await self.launcher.launch('echo "unclosed')
        self.assertIs(launch.state, ProcessState.FAILED)
        self.assertIn("cannot parse", launch.error or "")

    async def test_empty_argv_is_rejected(self):
        for argv in ([], [""]):
            with self.subTest(argv=argv):
                launch = await self.launcher.launch(argv)
                self.assertIs(launch.state, ProcessState.FAILED)

    async def test_nonzero_exit_is_recorded(self):
        launch = await self.launcher.launch(EXIT_3)
        await self.launcher.await_exit(launch)
        self.assertEqual(launch.exit_code, 3)
        self.assertIs(launch.state, ProcessState.EXITED)

    async def test_the_child_inherits_the_desktops_environment(self):
        marker = python_command("import os; print(os.environ.get('NHSD_TEST_VAR', 'missing'))")
        os.environ["NHSD_TEST_VAR"] = "present"
        try:
            launch = await self.launcher.launch(marker)
            await self.launcher.await_exit(launch)
        finally:
            os.environ.pop("NHSD_TEST_VAR", None)
        self.assertEqual(list(launch.stdout), ["present"])

    async def test_launches_are_tracked_and_forgettable(self):
        launch = await self.launcher.launch(python_command("pass"))
        self.assertEqual(len(self.launcher.launches), 1)
        self.assertIs(self.launcher.get(launch.id), launch)
        self.assertFalse(self.launcher.forget(launch.id))  # still running (§5: track it)
        await self.launcher.await_exit(launch)
        self.assertTrue(self.launcher.forget(launch.id))
        self.assertEqual(len(self.launcher.launches), 0)


class LauncherOutputLimitTest(ServiceHarness):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.settings = LauncherSettings(output_lines=40, output_line_bytes=64)
        self.launcher = LauncherService(self.owner, self.settings)
        self.addAsyncCleanup(self.launcher.shutdown)

    async def test_output_is_capped_and_the_drops_counted(self):
        launch = await self.launcher.launch(NOISY)
        await self.launcher.await_exit(launch)
        self.assertLessEqual(len(launch.stdout), 40)
        self.assertEqual(len(launch.stdout), 40)
        self.assertEqual(list(launch.stdout)[-1], "line 1999")
        self.assertGreater(launch.dropped, 1900)
        self.assertEqual(launch.produced_out, 2000)

    async def test_long_lines_are_truncated_not_stored_whole(self):
        launch = await self.launcher.launch(LONG_LINE)
        await self.launcher.await_exit(launch)
        self.assertEqual(len(list(launch.stdout)), 1)
        self.assertEqual(len(list(launch.stdout)[0]), 64)

    async def test_control_characters_never_reach_the_buffer(self):
        """§9: output is data. An escape sequence from a child must not act on the user's terminal."""
        launch = await self.launcher.launch(ESCAPES)
        await self.launcher.await_exit(launch)
        captured = list(launch.stdout)[0]
        self.assertNotIn("\x1b", captured)
        self.assertIn("danger", captured)

    async def test_blank_lines_are_kept(self):
        launch = await self.launcher.launch(python_command("print('a'); print(); print('b')"))
        await self.launcher.await_exit(launch)
        self.assertEqual(list(launch.stdout), ["a", "", "b"])

    async def test_unterminated_final_line_is_still_captured(self):
        launch = await self.launcher.launch(python_command("import sys; sys.stdout.write('no newline'); sys.stdout.flush()"))
        await self.launcher.await_exit(launch)
        self.assertEqual(list(launch.stdout), ["no newline"])


class LauncherReapingTest(ServiceHarness):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.launcher = LauncherService(self.owner, LauncherSettings())
        self.addAsyncCleanup(self.launcher.shutdown)

    async def test_exited_child_is_reaped_not_zombied(self):
        launch = await self.launcher.launch(python_command("import os; print(os.getpid(), flush=True)"))
        await self.launcher.await_exit(launch)
        self.assertIsNotNone(launch.pid)
        self.assertTrue(is_reaped(launch.pid), f"pid {launch.pid} was never waited for")
        self.assertFalse(pid_alive(launch.pid))

    async def test_many_children_leave_no_zombies(self):
        launches = [await self.launcher.launch(python_command("pass")) for _ in range(12)]
        for launch in launches:
            self.assertTrue(await self.launcher.await_exit(launch))
        for launch in launches:
            self.assertTrue(is_reaped(launch.pid), f"pid {launch.pid} leaked as a zombie")

    async def test_stop_terminates_a_running_child(self):
        launch = await self.launcher.launch(SLEEP)
        pid = launch.pid
        self.assertTrue(pid_alive(pid))
        await self.launcher.stop(launch, grace=0.5)
        self.assertTrue(await self.launcher.await_exit(launch))
        self.assertFalse(pid_alive(pid))
        self.assertIs(launch.state, ProcessState.STOPPED)
        self.assertTrue(is_reaped(pid))

    async def test_stop_kills_the_whole_process_group(self):
        """The child spawns its own child; both must go, or the desktop leaks processes."""
        launch = await self.launcher.launch(GRANDCHILD)
        appeared = await wait_until(lambda: launch.produced_out > 0, self.pilot)
        self.assertTrue(appeared, "the grandchild never reported its pid")
        grandchild = int(list(launch.stdout)[0])
        self.assertTrue(pid_alive(grandchild))
        await self.launcher.stop(launch, grace=0.5)
        self.assertTrue(await self.launcher.await_exit(launch))
        gone = await wait_until(lambda: not pid_alive(grandchild), self.pilot, timeout=3.0)
        self.assertTrue(gone, f"grandchild pid {grandchild} outlived its parent's group")

    async def test_child_that_ignores_sigterm_is_escalated_to_sigkill(self):
        script = (
            "import signal,sys,time; signal.signal(signal.SIGTERM, signal.SIG_IGN);"
            "print(signal.SIGTERM.value, flush=True); time.sleep(30)"
        )
        launch = await self.launcher.launch(python_command(script))
        pid = launch.pid
        await wait_until(lambda: launch.produced_out > 0, self.pilot)
        await self.launcher.stop(launch, grace=0.3)
        self.assertTrue(await self.launcher.await_exit(launch))
        self.assertFalse(pid_alive(pid))
        self.assertIs(launch.state, ProcessState.STOPPED)

    async def test_kill_is_immediate(self):
        launch = await self.launcher.launch(SLEEP)
        pid = launch.pid
        await self.launcher.kill(launch)
        self.assertTrue(await self.launcher.await_exit(launch))
        self.assertFalse(pid_alive(pid))

    async def test_shutdown_leaves_nothing_running(self):
        for _ in range(4):
            await self.launcher.launch(SLEEP)
        pids = [launch.pid for launch in self.launcher.launches]
        self.assertEqual(len(self.launcher.running), 4)
        stopped = await self.launcher.shutdown()
        self.assertEqual(stopped, 4)
        self.assertEqual(self.launcher.running, ())
        for pid in pids:
            self.assertFalse(pid_alive(pid), f"pid {pid} survived shutdown")

    async def test_synchronous_kill_reaches_the_child(self):
        launch = await self.launcher.launch(SLEEP)
        pid = launch.pid
        self.assertEqual(self.launcher.shutdown_now(), 1)
        gone = await wait_until(lambda: not pid_alive(pid), self.pilot, timeout=3.0)
        self.assertTrue(gone, "the synchronous kill did not reach the child")

    async def test_stopping_a_finished_child_is_harmless(self):
        launch = await self.launcher.launch(python_command("pass"))
        await self.launcher.await_exit(launch)
        again = await self.launcher.stop(launch)
        self.assertIs(again.state, ProcessState.EXITED)


class LauncherNotificationTest(ServiceHarness):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.notified = NotifyService(self.owner)
        self.received = self.observe(self.notified.notifications_changed)
        self.launcher = LauncherService(self.owner, LauncherSettings(), notify=self.notified)
        self.addAsyncCleanup(self.launcher.shutdown)

    async def test_failure_notifies_at_error_severity(self):
        await self.launcher.launch(["nhsd-not-a-real-program-xyz"])
        await self.settle()
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.received[0].severity.value, "error")
        self.assertIn("command not found", self.received[0].body)

    async def test_nonzero_exit_warns(self):
        launch = await self.launcher.launch(EXIT_3)
        await self.launcher.await_exit(launch)
        await self.settle()
        self.assertEqual([item.severity.value for item in self.received], ["warning"])
        self.assertIn("code 3", self.received[0].body)

    async def test_a_clean_exit_is_silent(self):
        launch = await self.launcher.launch(python_command("pass"))
        await self.launcher.await_exit(launch)
        await self.settle()
        self.assertEqual(self.received, [])

    async def test_the_desktop_stopping_a_child_is_not_reported_as_a_failure(self):
        launch = await self.launcher.launch(SLEEP)
        await self.launcher.stop(launch, grace=0.3)
        await self.launcher.await_exit(launch)
        await self.settle()
        self.assertEqual([item for item in self.received if item.severity.value == "warning"], [])

    async def test_launch_without_a_notify_service_still_works(self):
        bare = LauncherService(self.owner)
        launch = await bare.launch(python_command("pass"))
        self.assertTrue(await bare.await_exit(launch))
        self.assertEqual(list(launch.stdout), [])


class LauncherSignalTest(ServiceHarness):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.launcher = LauncherService(self.owner, LauncherSettings())
        self.seen = self.observe(self.launcher.processes_changed)
        self.addAsyncCleanup(self.launcher.shutdown)

    async def test_state_changes_fan_out_to_subscribers(self):
        launch = await self.launcher.launch(python_command("print('x')"))
        await self.launcher.await_exit(launch)
        await self.settle()
        self.assertTrue(self.seen)
        self.assertIs(self.seen[0], launch)
        self.assertIs(self.seen[-1].state, ProcessState.EXITED)

    async def test_a_failed_spawn_is_published(self):
        await self.launcher.launch(["nhsd-not-a-real-program-xyz"])
        await self.settle()
        self.assertEqual(len(self.seen), 1)
        self.assertIs(self.seen[0].state, ProcessState.FAILED)


class LauncherConcurrencyTest(ServiceHarness):
    """§11 P2 gate: a long-running child must not stall the UI."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.launcher = LauncherService(self.owner, LauncherSettings())
        self.addAsyncCleanup(self.launcher.shutdown)
        self.ticks = 0

    async def test_a_sleeping_child_does_not_block_the_event_loop(self):
        self.app.set_interval(0.02, self._tick, name="test-tick")
        launch = await self.launcher.launch(SLEEP)
        await self.pilot.pause(0.5)
        self.assertTrue(launch.alive, "the child should still be running")
        self.assertGreater(self.ticks, 5, "the UI clock stalled while a child slept (§8)")
        await self.launcher.stop(launch, grace=0.2)

    async def test_streaming_output_does_not_block_the_event_loop(self):
        # 2000 lines with a tiny delay: enough to keep the pumps busy without a long test.
        script = "import time\nfor i in range(200):\n    print('line', i, flush=True)\n    time.sleep(0.005)\n"
        self.app.set_interval(0.02, self._tick, name="test-tick")
        launch = await self.launcher.launch(python_command(script))
        self.assertTrue(await self.launcher.await_exit(launch))
        self.assertEqual(launch.produced_out, 200)
        self.assertGreater(self.ticks, 3, "output pumping starved the UI (§8)")

    def _tick(self) -> None:
        self.ticks += 1


if __name__ == "__main__":
    unittest.main()
