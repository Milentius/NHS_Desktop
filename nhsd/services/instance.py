"""The startup instance record and the bounded, proven-dead-terminal reap (§7, post-P23 audit).

The desktop's lifecycle rule is §7's: the terminal dies, the desktop exits with its last state
saved. `nhsd/driver.py` enforces that inside Textual 8.2.8, and PR_SET_PDEATHSIG on the launcher's
spawns keeps the desktop's *children* from outliving a sudden death. This module is the third
containment — for a *previous instance* that failed to enforce the rule at all: if an nhsd starts
and an instance recorded by an earlier startup is still alive while the terminal it ran on is
demonstrably destroyed (the 2026-11-28 field shape: PPID 1, fd 0 → ``/dev/pts/N (deleted)``), that
process is an orphan by definition and can never be the desktop anyone is looking at.

The design constraints, and how each is honoured:

* **Identity is proven, not guessed.** The only processes ever signalled are the exact ones
  recorded in `paths.instance_file()` — a file only this module writes (mode 0600 inside the
  private state directory, §6/§9) — whose pid is alive under the same uid, in the same boot, with
  the *kernel starttime* recorded (a reused pid slot has a different one) and whose ``/proc``
  cmdline matches the recorded argv **token-for-token**. No name matching, no prefix matching, no
  process scanning anywhere: the file names the candidates, /proc then proves them or refuses
  them. Every check fails closed.
* **The target must also be proven terminal-less.** Identity alone is not permission: another
  desktop running with a live terminal is not an orphan, it is a second desktop, and nhsd ships
  no single-instance policy. The signal therefore additionally requires the orphan fingerprint —
  that process's stdin is a *destroyed* pts (``/proc/<pid>/fd/0`` reads back
  ``<path> (deleted)``), a state from which nhsd can never recover and the exact §7 exit
  condition. A `nohup nhsd </dev/null` style session never matches: its stdin is not a pts at
  all, it burns no core (the fixed driver's documented non-interactive behaviour), and it stays
  signal-responsive — killing it would be a decision, not a reap.
* **Bounded.** One file of up to `_RING_CAPACITY` startup records (newest first; entries a later
  `/proc` proof disowns are pruned at write time), one pass per startup, one SIGTERM per proven
  orphan, no escalation, no waiting, no retry, no polling, no interval (§8). A predecessor that
  ignores this SIGTERM is wedged in the P8 shape and needs its user; a reaper that killed
  whatever it could reach would not be safer, only faster. The ring — rather than one record —
  is what keeps an unfixed, TERM-ignoring orphan *known* to the next startup instead of silently
  forgotten by it.

Everything degrades silently in both directions (§6): a record that cannot be written, a record
that cannot be parsed, a `/proc` entry that vanished mid-check — all mean "no action", never a
failed start. This hygiene must never become a reason the desktop fails to boot.

Linux-only by the same right as `nhsd/driver.py` (§1: this is a Linux SBC desktop); on other
platforms every entry point here is a no-op.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import tempfile
import time
from typing import Optional

from nhsd.util import paths

LOG = logging.getLogger("nhsd.instance")

#: Shape marker for the file; a reader that sees anything else refuses rather than guesses.
RECORD_VERSION = 1

#: How many past startups one file remembers. A policy cap, not a tuned constant: real machines
#: accumulate single digits of orphans, and an unbounded ring would be a different (auditable-
#: against-§8) kind of state. Oldest entries beyond the cap age out at write time.
_RING_CAPACITY = 8

#: The record holds pid/uid/boot identity of processes on this machine; it is not user data,
#: and the state directory is already 0700 (§9). The file matches.
_FILE_MODE = 0o600

LINUX = sys.platform.startswith("linux") and os.path.isdir("/proc")


def boot_id() -> str:
    """The machine's current boot identity; empty when unreadable (which fails closed)."""
    try:
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _read_starttime(pid: int) -> Optional[str]:
    """Field 22 of ``/proc/<pid>/stat``: kernel starttime in clock ticks since boot.

    With the pid and the boot id this is the positive identity proof: a *new* process reusing the
    pid — even a new nhsd — has a different starttime. `comm` (field 2) contains spaces and
    parentheses, so split after the last ``") "``; fields then index from 3 (state), making the
    starttime parts[19].
    """
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as handle:
            data = handle.read()
    except OSError:
        return None
    fields = data.rsplit(") ", 1)
    if len(fields) < 2:
        return None
    parts = fields[1].split()
    return parts[19] if len(parts) > 19 else None


def _read_cmdline(pid: int) -> Optional[list[str]]:
    """``/proc/<pid>/cmdline`` as tokens; None for kernel threads, zombies and the unreadable.

    The trailing-NUL split drops *empty* arguments symmetrically — the recorded and live sides
    normalise identically, so equality means "the same argv", never "the same prefix of it".
    """
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as handle:
            raw = handle.read()
    except OSError:
        return None
    if not raw:
        return None
    return [token.decode("utf-8", "replace") for token in raw.split(b"\0") if token]


def _looks_like_nhsd(argv: list[str]) -> bool:
    """Whole-token sanity that this argv *could* be an nhsd launch: an `nhsd` script or `-m nhsd`.

    This is a belt on the suspenders — the real identity proof is the exact token-for-token
    cmdline match against a record only nhsd writes. It exists so a corrupted or crafted record
    naming, say, an editor buffer cannot aim the SIGTERM. Tokens compare in full; substring and
    prefix matching appear nowhere.
    """
    if not argv:
        return False
    if any(os.path.basename(token) == "nhsd" for token in argv):
        return True
    return any(a == "-m" and b == "nhsd" for a, b in zip(argv, argv[1:]))


def _stdin_state(pid: int) -> str:
    """"deleted-pts" | "pts" | "other" | "unknown" — the live answer for ``/proc/<pid>/fd/0``.

    "deleted-pts" means devpts unlinked the node while the process still holds it open: the
    terminal is destroyed and can never come back. This is the fingerprint `architecture/08`
    measured on the harness orphans and the CHANGELOG records for the 2026-11-28 field orphan
    (``/dev/pts/0 (deleted)``).
    """
    try:
        target = os.readlink(f"/proc/{pid}/fd/0")
    except OSError:
        return "unknown"
    if target.endswith(" (deleted)"):
        return "deleted-pts" if target.startswith("/dev/pts/") else "other"
    return "pts" if target.startswith("/dev/pts/") else "other"


def record(argv: Optional[list[str]] = None) -> dict:
    """This process's identity snapshot: what a later startup needs to prove the match again."""
    pid = os.getpid()
    return {
        "version": RECORD_VERSION,
        "pid": pid,
        "uid": os.getuid(),
        "boot": boot_id(),
        "starttime": _read_starttime(pid) or "",
        "argv": list(argv) if argv is not None else (_read_cmdline(pid) or []),
        "written": time.time(),
    }


def _valid_record_shape(data: object) -> bool:
    """Structural only — *identity* against the live kernel is `proven_orphan`'s job."""
    if not isinstance(data, dict) or data.get("version") != RECORD_VERSION:
        return False
    if not isinstance(data.get("pid"), int) or data["pid"] <= 0:
        return False
    if not isinstance(data.get("uid"), int):
        return False
    for key in ("boot", "starttime"):
        if not isinstance(data.get(key), str) or not data[key]:
            return False
    argv = data.get("argv")
    return isinstance(argv, list) and bool(argv) and all(isinstance(t, str) for t in argv)


def read_instance_records() -> list[dict]:
    """The prior startups this file remembers (newest first); [] when absent, torn or hostile."""
    try:
        with open(paths.instance_file(), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict) or data.get("version") != RECORD_VERSION:
        return []
    entries = data.get("instances")
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if _valid_record_shape(entry)]


def write_instance_record(argv: Optional[list[str]] = None) -> bool:
    """Atomically store this startup, pruning entries this process can disown; False on failure.

    Prune rule at write time: an entry is *kept* unless /proc now proves it cannot be an nhsd
    startup any more (pid gone, pid reused — starttime differs — or the cmdline no longer matches
    the record, or the boot changed). Entries that are alive-but-not-orphans (a second desktop
    on a live pts) are kept on purpose: the next startup gets the same chance to prove them, and
    the ring cap keeps the bookkeeping bounded. Same file discipline as the session (§5): temp
    write + `os.replace`, so a reader never sees half a record.
    """
    if not LINUX:
        return False
    current = record(argv)
    boot = current["boot"]
    kept: list[dict] = []
    for entry in read_instance_records():
        if entry["pid"] == current["pid"]:
            continue  # this startup replaces its own older entry (P8's re-exec keeps the pid)
        if entry["boot"] != boot or entry["uid"] != os.getuid():
            continue  # a different boot, or not ours: nothing left to prove or signal
        if _read_starttime(entry["pid"]) != entry["starttime"]:
            continue  # gone, or the pid slot was reused by someone else
        if _read_cmdline(entry["pid"]) != entry["argv"]:
            continue  # alive under *our* starttime but a different argv is a contradiction the
            # kernel would not produce; treat it as disowned rather than signal it on a maybe.
        kept.append(entry)
    payload = json.dumps(
        {"version": RECORD_VERSION, "instances": ([current] + kept)[:_RING_CAPACITY]},
        ensure_ascii=False,
    )
    path = paths.instance_file()
    directory = path.parent
    try:
        if not paths.ensure_dir(directory, paths.MODE_PRIVATE_DIR):
            return False
        # Same discipline as the session writer (§6/§11 P7): hidden temp in the same directory,
        # fsync, mode, `os.replace` — and never a half-written temp left behind. This file only
        # ever authorises a SIGTERM, so a torn read must be impossible: it is, by construction.
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory,
            prefix=".instance-", suffix=".json", delete=False,
        )
        try:
            with handle:
                handle.write(payload + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(handle.name, _FILE_MODE)
            os.replace(handle.name, path)
        except BaseException:
            try:
                os.unlink(handle.name)
            except OSError:
                pass
            raise
        return True
    except OSError as error:
        LOG.debug("instance record not written: %s", error)
        return False


def proven_orphan(data: object) -> Optional[int]:
    """Return the recorded pid ONLY if every identity and orphanhood check passes; else None.

    Public because it is the whole policy in one total function: `reap_orphaned_instances` signals
    exactly what this returns, and the tests assert refusals here directly. The checks run in
    cost order, and every `return None` is a refusal to touch a process nhsd cannot positively
    prove is its own previous instance *and* terminal-less.
    """
    if not _valid_record_shape(data):
        return None
    assert isinstance(data, dict)  # shape check proved it; keeps the reads type-clear
    if data["pid"] == os.getpid():
        # P8's restart re-exec: same pid, same starttime, same argv — *this* process is the
        # record, and the record is never a reap target.
        return None
    if data["uid"] != os.getuid():
        return None
    if data["boot"] != boot_id():
        return None
    if not _looks_like_nhsd(data["argv"]):
        return None
    if _read_starttime(data["pid"]) != data["starttime"]:  # also the alive check: gone reads None
        return None
    if _read_cmdline(data["pid"]) != data["argv"]:  # exact token equality, never a prefix
        return None
    if _stdin_state(data["pid"]) != "deleted-pts":  # live terminal => running desktop, not a reap
        return None
    return data["pid"]


def reap_orphaned_instances() -> list[int]:
    """One bounded startup pass: SIGTERM every recorded predecessor `proven_orphan` proves.

    Returns the pids signalled (normally none). Never waits, never escalates, never repeats
    within one startup — and never, under any path, touches a process the records cannot prove
    are exactly this user's own previous nhsd instances. See the module docstring for why
    SIGTERM is the ceiling and the ring is the bound.
    """
    if not LINUX:
        return []
    signalled: list[int] = []
    for entry in read_instance_records():
        pid = proven_orphan(entry)
        if pid is None or pid in signalled:
            continue
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError as error:  # raced with its own exit, or cannot signal: nothing more to do
            LOG.debug("orphan pid %s not signalled: %s", pid, error)
            continue
        LOG.info(
            "startup reap: SIGTERM to orphaned previous nhsd instance pid %s "
            "(identity proven, terminal destroyed)",
            pid,
        )
        signalled.append(pid)
    return signalled
