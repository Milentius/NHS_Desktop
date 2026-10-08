"""System information service (§5: services/system.py).

stdlib + `/proc` only, and deliberately **without** psutil: architecture.md §10 defers that verdict to a
measured comparison, and `docs/psutil-memo.md` records it. Short version: no single metric costs more
than ~0.15 ms to read (the whole snapshot is ~0.5 ms at a 3 s cadence), psutil is faster for cpu% and
memory and slower for uptime, disk and net, and it is *not* faster at the per-process tables it would
have been bought for — so the ~30 µs it saves is not something this cadence can feel.

The parsers take text and return values, with no I/O, so a malformed or truncated `/proc` file is a
unit test rather than a monkeypatch. `proc_root` is a constructor argument for the same reason: the real
`/proc` is not something a test should be rewriting.

Blocking policy (§5): the `/proc` reads are cheap enough to run inline (measured in the memo), but disk
usage can block on an unresponsive or network-mounted filesystem, so it goes to a thread with a timeout
and is cached behind its own, slower cadence (§8: disk every 30 s, not every tick).
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import socket
import time
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Optional

from textual.signal import Signal

from nhsd.settings import SystemSettings
from nhsd.util.text import strip_control

if TYPE_CHECKING:  # pragma: no cover - typing only: services stay UI-free at runtime (§2)
    from textual.dom import DOMNode

LOG = logging.getLogger("nhsd.system")

DEFAULT_PROC_ROOT = Path("/proc")
DEFAULT_OS_RELEASE = Path("/etc/os-release")
# The mounts the panel reports. `/` is the one that can fill up and brick an SBC; anything else is a
# P4/P8 question about the user's actual layout.
DEFAULT_MOUNTS: tuple[str, ...] = ("/",)


@dataclass(frozen=True)
class CpuTimes:
    """Jiffies from the aggregate `cpu` line of /proc/stat."""

    user: int = 0
    nice: int = 0
    system: int = 0
    idle: int = 0
    iowait: int = 0
    irq: int = 0
    softirq: int = 0
    steal: int = 0

    @property
    def total(self) -> int:
        return self.user + self.nice + self.system + self.idle + self.iowait + self.irq + self.softirq + self.steal

    @property
    def busy(self) -> int:
        return self.total - self.idle - self.iowait


@dataclass(frozen=True)
class DiskUsage:
    mount: str
    total: int
    used: int
    free: int
    percent: float
    error: Optional[str] = None


@dataclass(frozen=True)
class SystemSnapshot:
    """What the panel and the system app render. Every field may be absent, none may raise."""

    sampled_at: float
    hostname: str
    system_name: str
    uptime_seconds: Optional[float]
    load: Optional[tuple[float, float, float]]
    cores: Optional[int]
    cpu_percent: Optional[float]
    memory_total: Optional[int]
    memory_available: Optional[int]
    memory_percent: Optional[float]
    disks: tuple[DiskUsage, ...] = ()
    net_rx_bytes: Optional[int] = None
    net_tx_bytes: Optional[int] = None
    net_rx_rate: Optional[float] = None
    net_tx_rate: Optional[float] = None
    errors: tuple[str, ...] = ()

    def display_key(self) -> tuple:
        """Only what the UI renders, rounded to what it renders.

        §8 forbids repainting on a tick that produced no change, and `sampled_at` changes every tick,
        so the comparison key deliberately excludes the timestamp and every sub-display precision.
        """

        def round_or(value: Optional[float], digits: int) -> Optional[float]:
            return None if value is None else round(value, digits)

        return (
            self.hostname,
            self.system_name,
            None if self.uptime_seconds is None else int(self.uptime_seconds // 60),
            None if self.load is None else tuple(round(item, 2) for item in self.load),
            self.cores,
            round_or(self.cpu_percent, 1),
            self.memory_available,
            round_or(self.memory_percent, 1),
            tuple((disk.mount, round(disk.percent, 1), disk.error) for disk in self.disks),
            self.net_rx_bytes,
            self.net_tx_bytes,
            round_or(self.net_rx_rate, 1),
            round_or(self.net_tx_rate, 1),
            self.errors,
        )


# -- parsers: text in, values out, no I/O ------------------------------------------


def parse_stat(text: str) -> Optional[CpuTimes]:
    """The aggregate `cpu` line only — per-core detail is not rendered anywhere (§8: read less)."""
    for line in text.splitlines():
        if not line.startswith("cpu "):
            continue
        fields = line.split()[1:]
        try:
            numbers = [int(field) for field in fields[:8]]
        except ValueError:  # unexpected kernel output: no CPU metric rather than a crash
            return None
        while len(numbers) < 8:
            numbers.append(0)
        user, nice, system, idle, iowait, irq, softirq, steal = numbers
        return CpuTimes(user, nice, system, idle, iowait, irq, softirq, steal)
    return None


def cpu_percent(previous: Optional[CpuTimes], current: Optional[CpuTimes]) -> Optional[float]:
    """Utilisation between two samples. A counter wrap or a zero delta gives None, not 0%."""
    if previous is None or current is None:
        return None
    total_delta = current.total - previous.total
    if total_delta <= 0:
        return None
    busy_delta = current.busy - previous.busy
    if busy_delta < 0:  # pragma: no cover - a counter went backwards (suspend/patched kernel)
        return None
    return max(0.0, min(100.0, 100.0 * busy_delta / total_delta))


def parse_meminfo(text: str) -> dict[str, int]:
    """/proc/meminfo in bytes. Lines that do not parse are skipped, not fatal."""
    values: dict[str, int] = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        fields = rest.split()
        if not key or not fields:
            continue
        try:
            number = int(fields[0])
        except ValueError:  # pragma: no cover - a kernel would not print this
            continue
        scale = 1024 if len(fields) > 1 and fields[1].startswith("kB") else 1
        values[key.strip()] = number * scale
    return values


def memory_summary(values: dict[str, int]) -> tuple[Optional[int], Optional[int], Optional[float]]:
    """(total, available, used percent).

    `MemAvailable` is the number that matters (kernel 3.14+) and `MemFree` is what it replaces; fall
    back to `Buffers/Raw`-style totals rather than reporting a lie about a machine that is about to OOM.
    """
    total = values.get("MemTotal")
    if total is None or total <= 0:
        return None, None, None
    available = values.get("MemAvailable")
    if available is None:  # pragma: no cover - pre-3.14 kernel
        available = values.get("MemFree", 0)
    available = max(0, min(available, total))
    return total, available, 100.0 * (total - available) / total


def parse_uptime(text: str) -> Optional[float]:
    fields = text.split()
    if not fields:
        return None
    try:
        return max(0.0, float(fields[0]))
    except ValueError:
        return None


def parse_loadavg(text: str) -> Optional[tuple[float, float, float]]:
    fields = text.split()[:3]
    if len(fields) < 3:
        return None
    try:
        return float(fields[0]), float(fields[1]), float(fields[2])
    except ValueError:
        return None


def parse_net_dev(text: str) -> dict[str, tuple[int, int]]:
    """Interface name → (rx_bytes, tx_bytes) from /proc/net/dev.

    Column positions are fixed by the file's own header (rx bytes is field 0, tx bytes is field 8);
    anything shorter is skipped. `lo` is excluded by the caller, not here, so the parser stays honest
    about what the kernel reported.
    """
    interfaces: dict[str, tuple[int, int]] = {}
    for line in text.splitlines():
        name, sep, rest = line.partition(":")
        if not sep:
            continue
        fields = rest.split()
        if len(fields) < 16:
            continue
        try:
            rx = int(fields[0])
            tx = int(fields[8])
        except ValueError:  # pragma: no cover - the kernel prints integers
            continue
        interfaces[name.strip()] = (rx, tx)
    return interfaces


def network_totals(tables: Iterable[dict[str, tuple[int, int]]]) -> tuple[int, int]:
    """Sum every non-loopback interface."""
    rx = tx = 0
    for table in tables:
        for name, (interface_rx, interface_tx) in table.items():
            if name == "lo":
                continue
            rx += interface_rx
            tx += interface_tx
    return rx, tx


def rate_since(previous: Optional[int], current: Optional[int], seconds: float) -> Optional[float]:
    """Bytes per second between two counter reads; None if the counter moved backwards or time did not."""
    if previous is None or current is None or seconds <= 0:
        return None
    delta = current - previous
    if delta < 0:  # interface went away, or the counter wrapped
        return None
    return delta / seconds


def parse_os_release(text: str) -> dict[str, str]:
    """os-release is `KEY=value` with optional single or double quotes (§9: untrusted-ish system data)."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        # os-release keys are shell identifiers; anything else is not a key and is dropped rather
        # than stored, because these values are rendered in the UI (§9: untrusted system data).
        if not key or not (key[0].isalpha() or key[0] == "_") or not key.replace("_", "").isalnum():
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def os_release_name(values: dict[str, str]) -> str:
    """PRETTY_NAME if the distro supplied one, else a name/version join, else 'Linux'."""
    pretty = values.get("PRETTY_NAME")
    if pretty:
        return pretty
    name = values.get("NAME") or values.get("ID")
    if not name:
        return "Linux"
    version = values.get("VERSION_ID")
    return f"{name} {version}" if version else name


class SystemService:
    """Cached system snapshot, read on the shell's cadence and published only when it changed."""

    def __init__(
        self,
        owner: "DOMNode",
        settings: Optional[SystemSettings] = None,
        *,
        proc_root: Path | str = DEFAULT_PROC_ROOT,
        os_release_path: Path | str = DEFAULT_OS_RELEASE,
        mounts: Iterable[str] = DEFAULT_MOUNTS,
        hostname: Optional[str] = None,
        monotonic=time.monotonic,
    ) -> None:
        self._settings = settings or SystemSettings()
        self._proc = Path(proc_root)
        self._os_release = Path(os_release_path)
        self._mounts = tuple(mounts) or DEFAULT_MOUNTS
        # Stripped, not just escaped: the panel does this to its own hostname and the system view
        # renders this one, so a non-printable from `uname` must not reach the terminal (§9).
        self._hostname = strip_control(hostname or socket.gethostname()).split(".")[0] or "host"
        # Injectable clock: rates and cadences are arithmetic over elapsed time, and patching the
        # global `time.monotonic` from a test would move the event loop's own clock with it.
        self._monotonic = monotonic
        self._snapshot: Optional[SystemSnapshot] = None
        self._previous_cpu: Optional[CpuTimes] = None
        self._previous_net: Optional[tuple[int, int]] = None
        self._previous_net_at: Optional[float] = None
        self._published_key: Optional[tuple] = None
        self._disks: tuple[DiskUsage, ...] = ()
        self._disks_at: Optional[float] = None
        # Fixed ring buffer, never a growing list (§8: sparkline history is bounded by the sample count).
        self.cpu_history: deque[float] = deque(maxlen=max(2, self._settings.history_samples))
        # Signal owner must be a DOMNode (architecture.md §0, P1 addendum).
        self.system_changed: Signal["SystemSnapshot"] = Signal(owner, "system-changed")

    # -- surface -------------------------------------------------------------------

    @property
    def snapshot(self) -> Optional[SystemSnapshot]:
        return self._snapshot

    @property
    def hostname(self) -> str:
        """§11 P8: the machine's name for any dialog that must *name* it (§7, §9) — the same
        stripped, first-label value every snapshot carries, readable before the first sample."""
        return self._hostname

    @property
    def sample_seconds(self) -> float:
        return self._settings.sample_seconds

    @property
    def disk_seconds(self) -> float:
        return self._settings.disk_seconds

    @property
    def history(self) -> tuple[float, ...]:
        return tuple(self.cpu_history)

    def read_now(self) -> SystemSnapshot:
        """Read the cheap `/proc` files. Synchronous by design: measured at well under 1 ms in total.

        Any failure degrades that one metric to `None` and is recorded in `errors`, so the panel shows a
        gap rather than the desktop showing nothing (§6 resilience rule).
        """
        errors: list[str] = []
        stat_text = self._read_text("stat")
        current_cpu = parse_stat(stat_text) if stat_text is not None else None
        if stat_text is None:
            errors.append("/proc/stat unreadable")
        percent = cpu_percent(self._previous_cpu, current_cpu)
        self._previous_cpu = current_cpu
        history_value = percent if percent is not None else (self.cpu_history[-1] if self.cpu_history else None)
        if history_value is not None:
            self.cpu_history.append(history_value)

        meminfo_text = self._read_text("meminfo")
        if meminfo_text is None:
            errors.append("/proc/meminfo unreadable")
        total, available, mem_percent = memory_summary(parse_meminfo(meminfo_text or ""))

        uptime_text = self._read_text("uptime")
        if uptime_text is None:
            errors.append("/proc/uptime unreadable")
        uptime = parse_uptime(uptime_text) if uptime_text is not None else None

        net_text = self._read_text("net/dev")
        rx_bytes: Optional[int] = None
        tx_bytes: Optional[int] = None
        if net_text is None:
            # Absent is normal on a container or a stripped kernel; §8 says skip it, not report zero.
            LOG.debug("net/dev unreadable: skipping network counters")
        else:
            rx_bytes, tx_bytes = network_totals([parse_net_dev(net_text)])

        return SystemSnapshot(
            sampled_at=time.time(),
            hostname=self._hostname,
            system_name=self._system_name(),
            uptime_seconds=uptime,
            load=self._loadavg(),
            cores=os.cpu_count(),
            cpu_percent=percent,
            memory_total=total,
            memory_available=available,
            memory_percent=mem_percent,
            net_rx_bytes=rx_bytes,
            net_tx_bytes=tx_bytes,
            errors=tuple(errors),
        )

    async def refresh(self) -> SystemSnapshot:
        """Take a sample, add the slow numbers, and publish only a change (§8)."""
        snapshot = self.read_now()
        snapshot = self._with_network_rates(snapshot)
        snapshot = await self._with_disks(snapshot)
        self._snapshot = snapshot
        key = snapshot.display_key()
        if key != self._published_key:
            self._published_key = key
            self.system_changed.publish(snapshot)
        return snapshot

    # -- internals -----------------------------------------------------------------

    def _read_text(self, relative: str) -> Optional[str]:
        try:
            return (self._proc / relative).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    def _loadavg(self) -> Optional[tuple[float, float, float]]:
        """`os.getloadavg()` is one syscall (§8); the /proc file is the fallback and the test path."""
        try:
            return os.getloadavg()
        except (OSError, AttributeError):  # pragma: no cover - non-Linux, or the symbol is absent
            text = self._read_text("loadavg")
            return parse_loadavg(text) if text is not None else None

    def _system_name(self) -> str:
        try:
            text = self._os_release.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return "Linux"
        return os_release_name(parse_os_release(text))

    def _with_network_rates(self, snapshot: SystemSnapshot) -> SystemSnapshot:
        """Rates need a previous sample, so the first tick reports totals and no rate."""
        if snapshot.net_rx_bytes is None or snapshot.net_tx_bytes is None:
            return snapshot
        now = self._monotonic()
        previous = self._previous_net
        elapsed = 0.0 if self._previous_net_at is None else now - self._previous_net_at
        changes = {}
        if previous is not None:
            changes["net_rx_rate"] = rate_since(previous[0], snapshot.net_rx_bytes, elapsed)
            changes["net_tx_rate"] = rate_since(previous[1], snapshot.net_tx_bytes, elapsed)
        self._previous_net = (snapshot.net_rx_bytes, snapshot.net_tx_bytes)
        self._previous_net_at = now
        return replace(snapshot, **changes)

    async def _with_disks(self, snapshot: SystemSnapshot) -> SystemSnapshot:
        """Disk usage on its own slower cadence, off the event loop, with a hard timeout (§8).

        `shutil.disk_usage` can block for a very long time on a dead NFS or CIFS mount, which would
        freeze the whole desktop, so it runs in a thread and is abandoned if it does not answer.
        """
        now = self._monotonic()
        if self._disks_at is not None and now - self._disks_at < self._settings.disk_seconds:
            return replace(snapshot, disks=self._disks)
        try:
            disks = await asyncio.wait_for(
                asyncio.to_thread(self._read_disks), timeout=self._settings.disk_timeout_seconds
            )
        except asyncio.TimeoutError:
            LOG.warning("disk usage did not answer in %.1fs: keeping the last numbers", self._settings.disk_timeout_seconds)
            return replace(
                snapshot,
                disks=self._disks,
                errors=snapshot.errors + ("disk usage timed out",),
            )
        except OSError as error:  # pragma: no cover - thread creation failure
            LOG.warning("disk usage unavailable: %s", error)
            return replace(snapshot, disks=self._disks, errors=snapshot.errors + ("disk usage failed",))
        self._disks = disks
        self._disks_at = now
        return replace(snapshot, disks=disks)

    def _read_disks(self) -> tuple[DiskUsage, ...]:
        out: list[DiskUsage] = []
        for mount in self._mounts:
            try:
                usage = shutil.disk_usage(mount)
            except OSError as error:
                out.append(
                    DiskUsage(
                        mount=mount,
                        total=0,
                        used=0,
                        free=0,
                        percent=0.0,
                        error=error.strerror or str(error),
                    )
                )
                continue
            percent = 100.0 * usage.used / usage.total if usage.total else 0.0
            out.append(
                DiskUsage(
                    mount=mount,
                    total=usage.total,
                    used=usage.used,
                    free=usage.free,
                    percent=percent,
                )
            )
        return tuple(out)
