"""§7/§8 lifecycle regressions for the driver seam (`nhsd/driver.py`).

The seam exists because two 8.2.8 behaviours could orphan a desktop across a terminal death:
an EOF busy loop in the input thread, and a leaked writer+input thread pair per unbalanced
driver re-start (stray SIGCONT). Neither is provable through `run_test` — headless never
builds a terminal driver — and a mocked `exit()` proves nothing about threads or CPU. Every
process-level check here therefore runs the REAL `python -m nhsd` on a REAL pty and reads
the kernel's own answers: `/proc/<pid>/task/*` for the thread inventory, per-thread jiffies
for CPU, exit codes, and the bytes the master sees.

Coverage map (the investigation's test list):
  * orphan EOF — hangup without SIGHUP: exits, exit 0, no spinner (T1);
  * repeated stray SIGCONT — thread inventory must not grow, app stays healthy (T2);
  * SIGCONT then hangup — the exact field fingerprint, must exit clean (T3);
  * non-interactive stdin — documented intent: EOF ends the input thread (no spin) and the
    app keeps running, still signal-responsive, ~idle CPU (T4);
  * designed suspend/resume — SIGTSTP/SIGCONT round-trip still stops, still resumes, still
    paints after resume: the guard must not swallow the legitimate restart (T5);
  * normal quit — `q` exits 0, releases the alt screen, restores cursor and cooked mode, and
    writes the session file through the one teardown path (T6);
  * the loop and the guard standalone — pipe fds and a stubbed parent, so both corrections
    stay tested even where pty timing is too coarse to see them (unit classes).

Linux-only (pty, /proc, termios); budgets are sized for an SBC: conditions are polled, never
blind-slept, and every spawned child has a kill backstop.
"""

from __future__ import annotations

import asyncio
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from nhsd.driver import NhsdLinuxDriver

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LINUX = sys.platform.startswith("linux") and Path("/proc").exists()

#: paint/wait budgets, generous for a small ARM board
START_TIMEOUT = 40.0
EXIT_TIMEOUT = 12.0
#: per-thread CPU, as a fraction of one core, tolerated in any sample window after a hangup;
#: the 8.2.8 spin measures ~1.0 per input thread, a healthy desktop's threads never approach it
SPIN_LIMIT = 0.5

ALT_SCREEN_ON = b"\x1b[?1049h"
ALT_SCREEN_OFF = b"\x1b[?1049l"
CURSOR_ON = b"\x1b[?25h"


def thread_jiffies(pid: int) -> dict[int, int]:
    """tid -> utime+stime (clock ticks) for every live thread of `pid`.

    Teardown races are the norm here: a thread can vanish between the task listing and
    its stat read (empty read, not just ENOENT), and the process itself can be gone by
    the time we list. A thread or process that disappears mid-sample has no measurable
    delta, so it is skipped — callers diff against the previous map and ignore unknown
    tids either way.
    """
    out: dict[int, int] = {}
    try:
        tids = os.listdir(f"/proc/{pid}/task")
    except OSError:
        return out
    for tid in tids:
        try:
            with open(f"/proc/{pid}/task/{tid}/stat") as handle:
                data = handle.read()
        except OSError:
            continue
        fields = data.rsplit(") ", 1)
        if len(fields) < 2:
            continue  # thread died between listing and read
        stat = fields[1].split()
        out[int(tid)] = int(stat[11]) + int(stat[12])
    return out


def thread_count(pid: int) -> int:
    try:
        return len(os.listdir(f"/proc/{pid}/task"))
    except OSError:
        return 0


def main_state(pid: int) -> str:
    """State char of the main thread (tid == pid); '' when the process is gone."""
    try:
        with open(f"/proc/{pid}/stat") as handle:
            data = handle.read()
    except OSError:
        return ""
    fields = data.rsplit(") ", 1)
    return fields[1].split()[0] if len(fields) > 1 else ""


def poll_until(condition, timeout: float, interval: float = 0.1) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(interval)
    return condition()


class PtyChild:
    """`python -m nhsd` on a real pty (or on `/dev/null`), the master drained by a reader.

    The child runs in its own session — exactly the field condition where a closed terminal
    delivers no SIGHUP and stdin's EOF is the only evidence the terminal is gone.
    """

    def __init__(self, argv: list[str], env: dict[str, str], *, stdin_pty: bool = True):
        self.argv = argv
        self.out = bytearray()
        self._stop = threading.Event()
        self._reader: threading.Thread | None = None
        self.master = -1
        self._master_closed = False
        popen_kwargs = {
            "env": env,
            "cwd": str(PROJECT_ROOT),
            # orphan semantics: never the foreground job of the pty we are about to kill
            "start_new_session": True,
        }
        if stdin_pty:
            master, slave = os.openpty()
            self.process = subprocess.Popen(
                argv, stdin=slave, stdout=slave, stderr=slave, **popen_kwargs
            )
            os.close(slave)
            self.master = master
            self._reader = threading.Thread(target=self._drain, daemon=True)
            self._reader.start()
        else:
            self.process = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                **popen_kwargs,
            )

    def _drain(self) -> None:
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select([self.master], [], [], 0.2)
                if not ready:
                    continue
                data = os.read(self.master, 65536)
            except OSError:
                return
            if not data:
                return
            self.out.extend(data)

    # -- waiting primitives: conditions polled, never blind sleeps -----------------------

    def wait_painted(self, timeout: float = START_TIMEOUT) -> None:
        if not poll_until(lambda: ALT_SCREEN_ON in bytes(self.out), timeout):
            self.fail_child("never painted the alt screen")
        if not self.alive():
            self.fail_child("died right after painting")

    def wait_threads_stable(self, window: float = 1.6, timeout: float = START_TIMEOUT) -> int:
        """Poll until the thread count holds still for `window` seconds.

        The default executor materialises one worker during the boot-time applications scan;
        waiting for a *stable* count makes that thread's arrival part of the baseline instead
        of a race against the leak check.
        """
        deadline = time.monotonic() + timeout
        last, last_change = -1, time.monotonic()
        while time.monotonic() < deadline:
            count = thread_count(self.process.pid)
            if count != last:
                last, last_change = count, time.monotonic()
            elif count and time.monotonic() - last_change >= window:
                return count
            time.sleep(0.2)
        raise AssertionError(f"thread count never stabilised (last {last})")

    def close_master(self) -> None:
        if not self._master_closed and self.master != -1:
            self._master_closed = True
            os.close(self.master)

    def wait_exit(self, timeout: float = EXIT_TIMEOUT) -> int | None:
        poll_until(lambda: self.process.poll() is not None, timeout)
        return self.process.poll()

    def exit_code_and_worst_cpu(self, timeout: float = EXIT_TIMEOUT) -> tuple[int | None, float]:
        """Wait for the exit while measuring the worst per-thread CPU fraction seen.

        A hangup-killed terminal used to leave input threads at ~1.0 (one core each); a
        clean exit is worthless if it arrives after minutes of spin, so both are asserted
        in the same loop, against the same child.
        """
        hz = os.sysconf("SC_CLK_TCK")
        worst = 0.0
        previous: dict[int, int] = {}
        previous_at = time.monotonic()
        deadline = previous_at + timeout
        while time.monotonic() < deadline:
            pid = self.process.pid
            sampled = thread_jiffies(pid) if os.path.exists(f"/proc/{pid}") else {}
            now = time.monotonic()
            span = max(now - previous_at, 1e-3)
            for tid, jiff in sampled.items():
                # the main thread's teardown burst (unmount, session write, final frames) is
                # legitimate shutdown work; the defect under test lives in driver threads
                if tid != pid and tid in previous:
                    worst = max(worst, (jiff - previous[tid]) / hz / span)
            previous, previous_at = sampled, now
            if self.process.poll() is not None:
                return self.process.returncode, worst
            time.sleep(0.25)
        return None, worst

    def alive(self) -> bool:
        return self.process.poll() is None

    def kill(self) -> None:
        self._stop.set()
        if self.alive():
            try:
                self.process.kill()
                self.process.wait(timeout=5)
            except OSError:
                pass
        if self.master != -1:
            self.close_master()
        # piped runs keep stdout as a PIPE; close it so the reader object does not
        # warn on garbage collection (ResourceWarning, cosmetic but not noise we keep)
        if self.process.stdout is not None:
            self.process.stdout.close()

    def output(self) -> bytes:
        time.sleep(0.3)  # let the reader take the last frames it wrote before exiting
        return bytes(self.out)

    def fail_child(self, why: str) -> None:
        tail = bytes(self.out).decode("utf-8", "replace")[-800:]
        raise AssertionError(f"child {why}; exit={self.process.poll()}; output tail: {tail!r}")


class DriverLoopUnitTest(unittest.TestCase):
    """`run_input_thread` standalone: pipe fds instead of a pty.

    Calls the unbound method against the minimum attribute set it actually reads — the same
    names 8.2.8's `LinuxDriver` defines — so the EOF semantics stay tested where pty timing
    is too coarse to see them.
    """

    def _drive(self, *, input_tty: bool, close_writer: bool, pre_exit: bool = False):
        read_fd, write_fd = os.pipe()
        self.addCleanup(self._close_quietly, read_fd)
        self.addCleanup(self._close_quietly, write_fd)
        if close_writer:
            os.close(write_fd)
        sent: list = []
        exit_event = threading.Event()
        if pre_exit:
            exit_event.set()
        fake = SimpleNamespace(
            fileno=read_fd,
            _debug=False,
            input_tty=input_tty,
            exit_event=exit_event,
            process_message=lambda message: None,
            send_message=sent.append,
        )
        started = time.monotonic()
        thread = threading.Thread(
            target=lambda: NhsdLinuxDriver.run_input_thread(fake), name="unit-input-loop"
        )
        thread.start()
        thread.join(timeout=8.0)
        return sent, time.monotonic() - started, thread.is_alive()

    @staticmethod
    def _close_quietly(fd: int) -> None:
        try:
            os.close(fd)
        except OSError:
            pass

    def test_tty_eof_ends_the_thread_and_requests_clean_exit(self):
        sent, elapsed, still = self._drive(input_tty=True, close_writer=True)
        self.assertFalse(still, "the input thread must END on EOF, not spin")
        self.assertLess(elapsed, 2.0, "EOF must be noticed at once, not at a budget")
        self.assertEqual([type(message).__name__ for message in sent], ["ExitApp"],
                         "a dead interactive terminal must route into the one shutdown path")

    def test_piped_stdin_ends_the_thread_without_exiting_the_app(self):
        """Documented intent for non-interactive stdin (module docstring, §7): the thread
        ends so no core burns; the app is left to its own lifecycle."""
        sent, elapsed, still = self._drive(input_tty=False, close_writer=True)
        self.assertFalse(still)
        self.assertLess(elapsed, 2.0)
        self.assertEqual(sent, [], "no ExitApp for non-interactive EOF — the app decides its own end")

    def test_deliberate_shutdown_via_exit_event_sends_nothing(self):
        sent, _, still = self._drive(input_tty=True, close_writer=False, pre_exit=True)
        self.assertFalse(still, "exit_event must still end the thread the upstream way")
        self.assertEqual(sent, [], "a deliberate shutdown must not re-trigger itself as an EOF exit")


class DriverGuardUnitTest(unittest.TestCase):
    """The application-mode re-entry guard: idempotent start, stop releases, `_exit` refuses."""

    def _build_driver(self):
        from textual.drivers.linux_driver import LinuxDriver

        app = SimpleNamespace(_exit=False)
        driver = asyncio.run(self._make(app))
        # LinuxDriver.__init__ rewrites SIGTSTP/SIGCONT dispositions for this process;
        # restore them at once — these tests never exercise the raw handlers themselves
        # (the round-trip is covered over a real pty, T5).
        self.addCleanup(signal.signal, signal.SIGTSTP, signal.SIG_DFL)
        self.addCleanup(signal.signal, signal.SIGCONT, signal.SIG_DFL)

        calls: list[str] = []
        state = {"writer": None}

        def fake_parent_start(self):
            calls.append("start")
            state["writer"] = object()  # a real start hands over a fresh writer reference
            self._writer_thread = state["writer"]

        def fake_parent_stop(self):
            calls.append("stop")

        real_start, real_stop = LinuxDriver.start_application_mode, LinuxDriver.stop_application_mode

        def restore():
            LinuxDriver.start_application_mode, LinuxDriver.stop_application_mode = real_start, real_stop

        self.addCleanup(restore)
        LinuxDriver.start_application_mode = fake_parent_start
        LinuxDriver.stop_application_mode = fake_parent_stop
        return driver, calls

    @staticmethod
    async def _make(app):
        from nhsd.driver import NhsdLinuxDriver

        return NhsdLinuxDriver(app)

    def test_duplicate_start_is_refused_and_stop_releases(self):
        driver, calls = self._build_driver()
        driver.start_application_mode()
        driver.start_application_mode()
        driver.start_application_mode()
        self.assertEqual(calls, ["start"], "each accepted start reaches the parent exactly once")
        driver.stop_application_mode()
        driver.start_application_mode()
        self.assertEqual(calls, ["start", "stop", "start"],
                         "the designed resume after a stop must still start")

    def test_parent_bailout_does_not_arm_the_guard(self):
        """The parent's SIGTTIN/SIGTTOU probe can return with no threads; a later resume still must."""
        from textual.drivers.linux_driver import LinuxDriver

        driver, _ = self._build_driver()
        driver.stop_application_mode()
        LinuxDriver.start_application_mode = lambda self: None  # bail-out: no writer swap
        driver.start_application_mode()
        self.assertFalse(driver._nhsd_app_mode, "a start that built nothing must not claim the mode")
        self.assertEqual(driver._writer_thread, None, "the guard must not invent driver state")

    def test_exit_flag_refuses_any_further_start(self):
        driver, calls = self._build_driver()
        driver._app._exit = True
        driver.start_application_mode()
        self.assertEqual(calls, [],
                         "after App.exit there is no future application mode to start")


@unittest.skipUnless(LINUX, "needs pty + /proc + termios")
class DesktopLifecycleTest(unittest.TestCase):
    """The field scenarios against the real desktop over a real pty (investigation T1–T6)."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="nhsd-lifecycle-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.env = dict(os.environ)
        self.env.update({
            "HOME": str(self.root / "home"),
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "XDG_STATE_HOME": str(self.root / "state"),
            "XDG_CACHE_HOME": str(self.root / "cache"),
            "XDG_DATA_HOME": str(self.root / "data"),
            "TERM": "xterm-256color",
            "PYTHONUNBUFFERED": "1",
        })
        (self.root / "home").mkdir(parents=True)

    def _child(self, *, stdin_pty: bool = True) -> PtyChild:
        child = PtyChild([sys.executable, "-m", "nhsd"], self.env, stdin_pty=stdin_pty)
        self.addCleanup(child.kill)
        return child

    # -- T1: the field orphan's condition — hangup with no SIGHUP -------------------------

    def test_hangup_without_signal_exits_cleanly(self):
        child = self._child()
        child.wait_painted()
        child.wait_threads_stable()
        child.close_master()
        rc, worst = child.exit_code_and_worst_cpu()
        self.assertIsNotNone(rc, "nhsd must exit after terminal EOF, not orphan (investigation F1)")
        self.assertEqual(rc, 0, "EOF must route through the one clean shutdown path")
        self.assertLess(worst, SPIN_LIMIT,
                        f"a thread burned {worst:.0%} of a core — the 8.2.8 EOF loop is back")

    # -- T2: stray SIGCONTs must not grow the thread inventory ----------------------------

    def test_stray_sigcont_does_not_leak_threads(self):
        child = self._child()
        child.wait_painted()
        base = child.wait_threads_stable()
        pid = child.process.pid
        os.kill(pid, signal.SIGCONT)
        time.sleep(0.4)
        os.kill(pid, signal.SIGCONT)
        time.sleep(1.0)
        self.assertEqual(thread_count(pid), base,
                         "unbalanced SIGCONTs leaked driver threads (the 8.2.8 double start)")
        self.assertTrue(child.alive(), "refusing the restart must not disturb the running app")
        # health after the refused restarts: the app still reaches its clean EOF shutdown
        child.close_master()
        rc, worst = child.exit_code_and_worst_cpu()
        self.assertEqual(rc, 0, "the desktop must still exit cleanly after stray SIGCONTs")
        self.assertLess(worst, SPIN_LIMIT)

    # -- T3: the exact field fingerprint — a refused leak, then the terminal goes ---------

    def test_sigcont_then_hangup_exits_cleanly(self):
        child = self._child()
        child.wait_painted()
        child.wait_threads_stable()
        os.kill(child.process.pid, signal.SIGCONT)
        time.sleep(0.5)
        child.close_master()
        rc, worst = child.exit_code_and_worst_cpu()
        self.assertIsNotNone(rc, "orphaned after SIGCONT + hangup: the field failure mode is back")
        self.assertEqual(rc, 0)
        self.assertLess(worst, SPIN_LIMIT)

    # -- T4: non-interactive stdin — no spin, app persists, signals honoured --------------

    def test_piped_stdin_does_not_spin_and_stays_signalable(self):
        child = self._child(stdin_pty=False)
        # boot first: the import/paint burst is not what the CPU window must judge
        child.wait_threads_stable()
        self.assertTrue(child.alive(), "the piped-stdin desktop should be up")
        hz = os.sysconf("SC_CLK_TCK")
        # one 2 s window: the upstream input loop burns ~200 jiffies in this time; healthy
        # threads (render ticks, the applications scan) never approach the SPIN_LIMIT fraction
        before = thread_jiffies(child.process.pid)
        at = time.monotonic()
        time.sleep(2.0)
        after = thread_jiffies(child.process.pid)
        span = max(time.monotonic() - at, 1e-3)
        worst = max(((after[tid] - before.get(tid, 0)) / hz / span for tid in after), default=0.0)
        self.assertLess(worst, SPIN_LIMIT,
                        "non-interactive EOF must end the input thread, not loop it (T4 intent)")
        self.assertTrue(child.alive(), "documented intent: the app keeps running after piped EOF")
        os.kill(child.process.pid, signal.SIGTERM)
        rc = child.wait_exit()
        self.assertEqual(rc, 0, "and it must still honour the normal signal shutdown")

    # -- T5: designed suspend/resume must survive the guard -------------------------------

    def test_suspend_and_resume_round_trip(self):
        child = self._child()
        child.wait_painted()
        base = child.wait_threads_stable()
        pid = child.process.pid
        os.kill(pid, signal.SIGTSTP)
        self.assertTrue(poll_until(lambda: main_state(pid) == "T", 5.0),
                        "Ctrl+Z-style suspend (driver SIGTSTP) must stop the process")
        stopped = thread_count(pid)
        self.assertLess(stopped, base, "application mode must release its threads on suspend")
        os.kill(pid, signal.SIGCONT)
        self.assertTrue(poll_until(lambda: main_state(pid) != "T", 5.0), "SIGCONT must resume")
        # The guard must NOT swallow the designed restart: entering application mode re-writes
        # the alt-screen/mouse sequences, so the master must see fresh bytes.
        mark = len(child.out)
        self.assertTrue(poll_until(lambda: len(child.out) > mark, 6.0),
                        "resume after SIGTSTP must re-enter application mode and paint again")
        self.assertTrue(poll_until(lambda: thread_count(pid) == base, 6.0),
                        "the resumed driver must hold exactly one thread pair again")
        os.write(child.master, b"q")  # and the resumed input thread must still deliver keys
        self.assertEqual(child.wait_exit(), 0, "after a suspend/resume round-trip `q` must exit 0")

    # -- T6: normal quit, terminal hygiene, session file ----------------------------------

    def test_quit_restores_terminal_and_writes_session(self):
        child = self._child()
        child.wait_painted()
        child.wait_threads_stable()
        os.write(child.master, b"q")
        rc = child.wait_exit()
        self.assertIsNotNone(rc, "`q` must end the process")
        self.assertEqual(rc, 0)
        out = child.output()
        self.assertIn(ALT_SCREEN_OFF, out, "alt screen must be released")
        self.assertIn(CURSOR_ON, out, "cursor must be restored")
        attrs = termios.tcgetattr(child.master)  # the tty is the child's, visible from the master
        self.assertTrue(attrs[3] & termios.ICANON, "terminal must be back in canonical mode")
        self.assertTrue(attrs[3] & termios.ECHO, "terminal echo must be restored")
        session = self.root / "state" / "nhsd" / "session.json"
        self.assertTrue(session.is_file(), "the one teardown path must still save the session")


if __name__ == "__main__":
    unittest.main()
