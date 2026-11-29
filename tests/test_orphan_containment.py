"""Kernel-guaranteed child containment: PR_SET_PDEATHSIG on every launcher spawn.

The claim under test is the one the module docstrings promise: an nhsd that dies *without
running anything* — SIGKILLed, wedged by a leaked driver thread (the 2026-11-28 incident),
OOM-killed — leaves no child behind. `LauncherService.stop/shutdown/shutdown_now` need the
desktop alive to act; the parent-death signal is the half that does not. Real-process tests
only: a mocked `preexec_fn` proves nothing about kernel semantics (the binding is to the
parent *thread*, and CPython silently skips preexec hooks on its posix_spawn fast path), and
this project only accepts lifecycle claims measured against a live `/proc` — the same rule as
`tests/test_driver_lifecycle.py`.

What is proven here, and what is deliberately not:

* the hook fires when (and only when) the forking thread exits, child surviving while that
  thread lives (`test_pdeathsig_binds_to_the_forking_thread`);
* the product path passes it: a capture child (`sleep 120` via the real `ctrl+r` launch on a
  real desktop, stdin DEVNULL — so *nothing* but PDEATHSIG can reach it) dies with a
  SIGKILLed desktop (`test_capture_child_dies_with_a_suddenly_dead_desktop`);
* no spawn site is uncovered by drift: an AST pin asserts every `create_subprocess_exec` /
  `subprocess.run` call in `launcher.py` carries the hook (`test_every_spawn_site_carries_the_hook`).
  The pty-terminal site is covered by the pin plus the hook test, not its own e2e: its child is
  an interactive shell, which the pts's own EOF would also kill shortly — a scenario that cannot
  distinguish the two mechanisms is not evidence of either.

Linux-only (procfs, prctl). Negative control: drop `preexec_fn` from one spawn site, and the
second test fails with a surviving `sleep 120` — the test is known to discriminate because the
pre-change behaviour is exactly that survivor (pty_validate §"no leak, no orphan" predates the
hook and covers only the *clean* `q` path).
"""

from __future__ import annotations

import ast
import os
import signal
import subprocess
import sys
import textwrap
import time
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LINUX = sys.platform.startswith("linux") and Path("/proc").exists()

LAUNCHER = PROJECT_ROOT / "nhsd" / "services" / "launcher.py"


def alive(pid: int) -> bool:
    """/proc truth: exists, and not a zombie (the reap-lag is not a leak — P8's lesson)."""
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as handle:
            data = handle.read()
    except OSError:
        return False
    fields = data.rsplit(") ", 1)
    if len(fields) < 2:
        return False
    return fields[1].split()[0] != "Z"


class ParentDeathHookTest(unittest.TestCase):
    """The hook itself, over real fork/exec, with a real thread boundary."""

    @unittest.skipUnless(LINUX, "prctl + /proc")
    def test_pdeathsig_binds_to_the_forking_thread(self):
        script = textwrap.dedent(
            f"""
            import os, subprocess, sys, threading, time
            sys.path.insert(0, {str(PROJECT_ROOT)!r})
            from nhsd.services.launcher import _set_pdeathsig

            box = {{}}
            ready = threading.Event()

            def spawn():
                box["p"] = subprocess.Popen(
                    [sys.executable, "-c", "import time; time.sleep(300)"],
                    preexec_fn=_set_pdeathsig,
                    stdin=subprocess.DEVNULL,
                )
                ready.set()
                time.sleep(1.5)  # the forking thread stays alive

            t = threading.Thread(target=spawn)
            t.start()
            ready.wait(10)
            p = box["p"]
            time.sleep(0.7)
            print("MIDLIFE", p.poll() is None, flush=True)
            t.join()  # the forking thread exits; the process goes on living
            deadline = time.time() + 6.0
            while time.time() < deadline and p.poll() is None:
                time.sleep(0.05)
            print("AFTER", p.poll(), flush=True)
            print("STILLUP", os.getpid() > 0, flush=True)
            """
        )
        done = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, timeout=40
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        # Alive while the forking thread lived — no premature fire, no posix_spawn shortcut:
        self.assertIn("MIDLIFE True", done.stdout, done)
        # Dead by the time the thread is gone, though the parent process is still up:
        self.assertIn("AFTER -9", done.stdout, "PDEATHSIG must fire at the forking-thread exit")
        self.assertIn("STILLUP True", done.stdout)

    def test_every_spawn_site_carries_the_hook(self):
        """Static pin: no site in launcher.py may spawn without the parent-death hook.

        A future fourth spawn path trips this before it ships — which is the point: the
        containment claim is about *every* child, and only an AST can promise that.
        """
        def spawn_calls(tree: ast.AST) -> list[ast.Call]:
            """Asyncio `create_subprocess*` and `subprocess.run` — the exact three faces."""
            found = []
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                name = node.func.attr
                if name.startswith("create_subprocess"):
                    found.append(node)
                elif name == "run" and isinstance(node.func.value, ast.Name) \
                        and node.func.value.id == "subprocess":
                    found.append(node)
            return found

        tree = ast.parse(LAUNCHER.read_text(encoding="utf-8"), filename=str(LAUNCHER))
        sites = spawn_calls(tree)
        self.assertGreaterEqual(
            len(sites), 3, "the three known spawn paths (capture, 5a interactive, pty) must exist"
        )
        offenders: list[str] = []
        for node in sites:
            hook = next((kw for kw in node.keywords if kw.arg == "preexec_fn"), None)
            if hook is None or not (
                isinstance(hook.value, ast.Name) and hook.value.id == "_set_pdeathsig"
            ):
                offenders.append(f"launcher.py:{node.lineno} without the hook")
        self.assertEqual(offenders, [], "every spawn must carry PR_SET_PDEATHSIG")


@unittest.skipUnless(LINUX, "needs pty + /proc")
class CaptureChildContainmentTest(unittest.TestCase):
    """The product path end to end: real desktop, real launch, sudden death, no survivor."""

    def test_capture_child_dies_with_a_suddenly_dead_desktop(self):
        # Imported here so the module-level import of this file stays cheap for discovery and
        # the pty machinery lives in exactly one place.
        from tests.test_driver_lifecycle import PtyChild, poll_until

        import shutil
        import tempfile

        root = Path(tempfile.mkdtemp(prefix="nhsd-containment-"))
        self.addCleanup(shutil.rmtree, root, True)
        env = dict(os.environ)
        env.update(
            {
                "HOME": str(root / "home"),
                "XDG_CONFIG_HOME": str(root / "config"),
                "XDG_STATE_HOME": str(root / "state"),
                "XDG_CACHE_HOME": str(root / "cache"),
                "XDG_DATA_HOME": str(root / "data"),
                "TERM": "xterm-256color",
                "PYTHONUNBUFFERED": "1",
            }
        )
        (root / "home").mkdir(parents=True)

        child = PtyChild([sys.executable, "-m", "nhsd"], env)
        try:
            child.wait_painted()
            # ctrl+r, type argv, Enter: the workspace's own route into `LauncherService.launch`
            # (the capture path — stdin DEVNULL, so no pts EOF can be quietly doing this work).
            os.write(child.master, b"\x12")  # ctrl+r on the classic wire
            time.sleep(0.6)
            os.write(child.master, b"sleep 120\r")
            pid = None
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline and pid is None:
                pid = self._sleep_child(child.process.pid)
                if pid is None:
                    time.sleep(0.25)
            self.assertIsNotNone(pid, "the desktop never ran the launched command")
            # It runs while the desktop runs — a hook that fired at spawn (worker-thread fork)
            # would already have killed it.
            time.sleep(1.5)
            self.assertTrue(alive(pid), "the child died at spawn — hook mis-bound")
            # The sudden death no in-process teardown can cover:
            os.kill(child.process.pid, signal.SIGKILL)
            gone = poll_until(lambda: child.process.poll() is not None, 10.0)
            self.assertTrue(gone, "the desktop itself did not die?")
            survived = poll_until(lambda: not alive(pid), 5.0)
            self.assertTrue(
                survived,
                f"pid {pid} (`sleep 120`) outlived a SIGKILLed desktop — PR_SET_PDEATHSIG is gone",
            )
        finally:
            child.kill()

    @staticmethod
    def _sleep_child(desktop_pid: int) -> int | None:
        """Direct child of the desktop with argv exactly [sleep, 120], or None."""
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            pid = int(entry)
            try:
                with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as handle:
                    data = handle.read()
                ppid = int(data.rsplit(") ", 1)[1].split()[1])
                argv = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")
            except (OSError, IndexError, ValueError):
                continue
            if ppid == desktop_pid and argv[:3] == [b"sleep", b"120", b""]:
                return pid
        return None


if __name__ == "__main__":
    unittest.main()
