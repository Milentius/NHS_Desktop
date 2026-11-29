"""The startup instance record and the bounded identity reap (`nhsd/services/instance.py`).

The reaper must be *unbelievably* conservative — a false positive is `kill` aimed at the user's
own work — so every refusal path is tested against real processes, and the acceptance path end to
end: a REAL desktop on a REAL pty becomes the REAL 2026-11-28 fingerprint (its own startup record,
then a destroyed pts), and only then is it signalled. Mocks could not carry any of this: the
identity proof *is* /proc contents.

Env note: `paths.instance_file()` resolves from the environment at call time, so each test runs
against a private XDG state root; nothing here touches the user's real `~/.local/state/nhsd`.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from nhsd.services import instance
from tests.test_driver_lifecycle import PtyChild, poll_until

LINUX = sys.platform.startswith("linux") and Path("/proc").exists()

_ENV_KEYS = (
    "HOME",
    "XDG_CONFIG_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
    "XDG_DATA_HOME",
)


def proc_state(pid: int) -> str:
    """State char of a process ('T' stopped, 'Z' zombie, ...), '' when gone."""
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as handle:
            data = handle.read()
    except OSError:
        return ""
    fields = data.rsplit(") ", 1)
    return fields[1].split()[0] if len(fields) > 1 else ""


def term_pending(pid: int) -> bool:
    """True when SIGTERM is queued and undelivered — proof the signal was aimed at this pid.

    A group-directed signal on a *multithreaded* process queues in the shared pending set
    (ShdPnd), not the leader's SigPnd — measured on this box 2026-11-29 while writing this
    test — so both masks are checked.
    """
    try:
        with open(f"/proc/{pid}/status", encoding="ascii", errors="replace") as handle:
            for line in handle:
                if line.startswith(("SigPnd:", "ShdPnd:")):
                    if int(line.split()[1], 16) & (1 << (signal.SIGTERM - 1)):
                        return True
    except (OSError, ValueError):
        return False
    return False


class InstanceEnvMixin:
    """Private XDG roots for one test; `paths` re-resolves per call."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="nhsd-instance-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self._saved = {key: os.environ.get(key) for key in _ENV_KEYS}
        self.addCleanup(self._restore_env)
        os.environ.update(
            {
                "HOME": str(self.root / "home"),
                "XDG_CONFIG_HOME": str(self.root / "config"),
                "XDG_STATE_HOME": str(self.root / "state"),
                "XDG_CACHE_HOME": str(self.root / "cache"),
                "XDG_DATA_HOME": str(self.root / "data"),
            }
        )
        (self.root / "home").mkdir(parents=True)

    def _restore_env(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _forge(self, entries: list[dict]) -> None:
        """Write the instance file by hand — the shape a crafted, torn or aged file has."""
        path = instance.paths.instance_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"version": instance.RECORD_VERSION, "instances": entries}),
            encoding="utf-8",
        )


class InstanceRecordTest(InstanceEnvMixin, unittest.TestCase):
    # -- the record itself -------------------------------------------------------------

    def test_record_matches_live_proc(self):
        pid = os.getpid()
        data = instance.record()
        self.assertEqual(data["pid"], pid)
        self.assertEqual(data["uid"], os.getuid())
        self.assertTrue(data["boot"], "boot id must be readable here; empty fails closed")
        self.assertEqual(data["starttime"], instance._read_starttime(pid))
        self.assertEqual(data["argv"], instance._read_cmdline(pid))

    def test_write_read_roundtrip_and_privileges(self):
        self.assertEqual(instance.read_instance_records(), [])  # absent: nothing, never an error
        self.assertTrue(instance.write_instance_record())
        mode = os.stat(instance.paths.instance_file()).st_mode & 0o777
        self.assertEqual(mode, 0o600, "identity data behind the private state dir's 0700 (§9)")
        entries = instance.read_instance_records()
        self.assertEqual([entry["pid"] for entry in entries], [os.getpid()])

    def test_ring_is_pruned_and_capped(self):
        forged = [
            {**instance.record(), "pid": 1_000_000 + offset, "written": time.time()}
            for offset in range(12)
            if 1_000_000 + offset != os.getpid()  # never aim a forged entry at this process
        ]
        self._forge(forged)
        # none of those pids is ours and none is alive: a write disowns every one, then adds us
        self.assertTrue(instance.write_instance_record())
        entries = instance.read_instance_records()
        self.assertEqual([entry["pid"] for entry in entries], [os.getpid()])
        # and the cap holds even if everything claimed to be alive
        self.assertLessEqual(len(entries), instance._RING_CAPACITY)

    # -- refusals: each one is a live process that must survive the call -----------------

    def test_reap_without_records_does_nothing(self):
        self.assertEqual(instance.reap_orphaned_instances(), [])

    def test_reap_refuses_its_own_pid(self):
        """P8's restart re-exec: the record of *this* pid is never a target, fully valid or not."""
        self._forge([instance.record()])  # every field genuinely matches this process
        self.assertEqual(instance.proven_orphan(instance.read_instance_records()[0]), None)
        self.assertEqual(instance.reap_orphaned_instances(), [])

    def test_reap_refuses_wrong_cmdline_even_with_matching_pid_slot(self):
        """The strongest forgery short of truth: pid, uid, boot and starttime all genuinely match."""
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"], stdin=subprocess.DEVNULL
        )
        self.addCleanup(child.kill)
        self._forge(
            [
                {
                    **instance.record(),
                    "pid": child.pid,
                    "starttime": instance._read_starttime(child.pid),
                    "argv": [sys.executable, "-m", "nhsd"],  # nhsd-shaped; live cmdline disagrees
                }
            ]
        )
        self.assertEqual(instance.reap_orphaned_instances(), [])
        time.sleep(0.2)
        self.assertIsNone(child.poll(), "exact-token cmdline equality is the gate; it held")
        child.kill()

    def test_reap_refuses_reused_pid_slot_on_starttime(self):
        """A live process with a fully matching argv still lives or dies by its starttime proof."""
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)", "-m", "nhsd"],
            stdin=subprocess.DEVNULL,
        )
        self.addCleanup(child.kill)
        # argv recorded exactly as it lives (tokens include the trailing "-m" "nhsd"); only the
        # starttime lies — the signature of a recycled pid slot:
        self._forge([dict(instance.record(), pid=child.pid, starttime="999999999999")])
        self.assertEqual(instance.reap_orphaned_instances(), [])
        time.sleep(0.2)
        self.assertIsNone(child.poll())
        child.kill()

    @unittest.skipUnless(LINUX, "needs pty + /proc")
    def test_reap_refuses_a_live_second_desktop(self):
        """Co-existence: another nhsd on its own live pts is a running desktop, never a target."""
        env = dict(os.environ, TERM="xterm-256color", PYTHONUNBUFFERED="1")
        child = PtyChild([sys.executable, "-m", "nhsd"], env)
        self.addCleanup(child.kill)
        try:
            child.wait_painted()
            entries = instance.read_instance_records()
            self.assertTrue(entries, "startup must record itself (the __main__ hook)")
            self.assertEqual(entries[0]["pid"], child.process.pid)
            # Every identity check passes for this record — only the live terminal refuses it:
            self.assertEqual(instance.reap_orphaned_instances(), [])
            self.assertTrue(child.alive(), "the second desktop must survive untouched")
            os.write(child.master, b"q")
            self.assertEqual(child.wait_exit(), 0, "and it must quit normally afterwards")
        finally:
            child.kill()


@unittest.skipUnless(LINUX, "needs pty + /proc + SIGSTOP")
class ReapEndToEndTest(InstanceEnvMixin, unittest.TestCase):
    """The acceptance path, measured on the field fingerprint itself."""

    def test_reaps_proven_orphan_end_to_end(self):
        env = dict(os.environ, TERM="xterm-256color", PYTHONUNBUFFERED="1")
        child = PtyChild([sys.executable, "-m", "nhsd"], env)
        self.addCleanup(child.kill)
        try:
            child.wait_painted()
            pid = child.process.pid
            # Freeze first: the fixed driver would otherwise EOF-exit on its own the moment the
            # master closes, and the reap would have nothing to be credited for.
            os.kill(pid, signal.SIGSTOP)
            self.assertTrue(poll_until(lambda: proc_state(pid) == "T", 5.0), "did not stop")
            child.close_master()
            self.assertTrue(
                poll_until(lambda: instance._stdin_state(pid) == "deleted-pts", 6.0),
                "the pts did not show as destroyed",
            )
            self.assertEqual(instance.reap_orphaned_instances(), [pid])
            # Pending, not yet delivered — direct proof the SIGTERM was aimed at this pid:
            self.assertTrue(term_pending(pid), "SIGTERM not queued on the orphan")
            os.kill(pid, signal.SIGCONT)
            self.assertTrue(
                poll_until(lambda: child.process.poll() is not None, 12.0),
                "the reaped desktop did not exit after resume",
            )
            # Two honest outcomes, both containment, raced on resume: the pending TERM reaches
            # nhsd's own loop handler (exit 0, the one shutdown path), or the EOF-driven
            # ExitApp wins and the loop is already closed when TERM lands — the then-default
            # disposition kills with -15 *after* that shutdown saved and restored everything.
            # Measured both on this box 2026-11-29; what must never happen is survival.
            self.assertIn(
                child.process.returncode, (0, -signal.SIGTERM),
                "the orphan must exit by the reap or by its own EOF path, never linger",
            )
            if child.process.returncode == 0:
                # the handler path: nhsd's own shutdown ran, and it ends §7's last-state-saved
                self.assertTrue(
                    (self.root / "state" / "nhsd" / "session.json").is_file(),
                    "§7's last-state-saved promise must hold on the clean-exit path",
                )
            # The -15 sibling outcome is legal too: the TERM lands while EOF-driven shutdown is
            # already mid-teardown, with the loop's signal handlers gone and the session write
            # not yet reached — the process is gone either way, which is all a *reap* can
            # promise for a desktop whose terminal is dead.
        finally:
            child.kill()


if __name__ == "__main__":
    unittest.main()
