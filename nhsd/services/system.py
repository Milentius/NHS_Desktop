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

The 2026-12-04 monitor extension (post-release, recorded in `architecture/development-notes.md`) grew
the *same* snapshot, never a second sampler: per-core CPU from the one `/proc/stat` read already taken
(the core lines are in that same buffer), swap and the RAM breakdown from the one `/proc/meminfo`
read already parsed, and thermal zones from `/sys/class/thermal` — every zone discovered by reading
its own `type` file, never a hardcoded zone path, because zone numbering is not a kernel API (an
absent root is normal on containers and degrades to an empty tuple, not an error). All of it rides the
one `nhsd-system` sweep; nothing here starts a timer, and absent values stay `None` so the UI can
print an honest `n/a` instead of a fabricated zero. The 2026-12-04 visual pass 2 added exactly two
more fields and no other machinery: the CPU model name (one cached `/proc/cpuinfo` read — identity
does not move between sweeps) and the route-selected IPv4 address (`probe_route_ip`: a UDP
`connect()` to a *literal* address is a kernel FIB lookup — no packet, no DNS, cannot block,
measured 0.03–0.12 ms on the box; injectable so tests never ask the network stack).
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
from typing import TYPE_CHECKING, Callable, Iterable, Optional

from textual.signal import Signal

from nhsd.settings import SystemSettings
from nhsd.util.text import strip_control

if TYPE_CHECKING:  # pragma: no cover - typing only: services stay UI-free at runtime (§2)
    from textual.dom import DOMNode

LOG = logging.getLogger("nhsd.system")

DEFAULT_PROC_ROOT = Path("/proc")
DEFAULT_OS_RELEASE = Path("/etc/os-release")
# Where the thermal zones live. The zones themselves are *enumerated* (each directory's `type`
# file says what it measures); only this root is a fixed path, and a machine with no such
# directory simply has no heat data (§6: degrade, never crash).
DEFAULT_THERMAL_ROOT = Path("/sys/class/thermal")
# A machine reports a handful of zones; a bound keeps a hostile or broken sysfs from turning
# the sweep into an unbounded read (§8's bounds rule, applied to `/sys` like everywhere else).
THERMAL_ZONE_LIMIT = 16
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
class ThermalZone:
    """One sysfs thermal zone: the kernel's own name from its `type` file, and the temperature.

    `name` is untrusted machine text (§9): stripped of control characters here, escaped by the
    view that renders it. `celsius` may be `None` — a zone whose `temp` file does not answer is
    a zone with a name and no number, not a reason to drop the reading or to invent one.
    """

    name: str
    celsius: Optional[float]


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
    # 2026-12-04 monitor extension (§11 post-release, `architecture/development-notes.md`): the same
    # sweep, three fields richer. Per-core utilisation is a tuple parallel to the core numbers the
    # kernel reported (absent until a second sample exists, one entry `None` when that core's counters
    # refused a delta); swap and the memory breakdown read the meminfo table that was already parsed;
    # thermal zones come from enumerating `/sys/class/thermal` by each zone's own `type` file. Every
    # field degrades to absent rather than a zero — an `n/a` on screen is the honest state (§6).
    cpu_per_core: Optional[tuple[Optional[float], ...]] = None
    swap_total: Optional[int] = None
    swap_used: Optional[int] = None
    memory_free: Optional[int] = None
    memory_buffers: Optional[int] = None
    memory_cached: Optional[int] = None
    thermal: tuple[ThermalZone, ...] = ()
    # 2026-12-04 visual pass 2, the two identity fields (and the only other service additions):
    # the CPU model line from `/proc/cpuinfo` (read once, cached; absent -> None -> the view's
    # `n/a`), and the machine's own route-selected IPv4 address. The probe is a UDP `connect()`
    # to a literal address — kernel route-table lookup only, no packet, no DNS, no syscall that
    # can wait (measured on the box: 0.03–0.12 ms); it is also injectable so tests never touch
    # the network stack's opinions.
    cpu_model: Optional[str] = None
    ip_address: Optional[str] = None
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
            None if self.cpu_per_core is None else tuple(round_or(v, 1) for v in self.cpu_per_core),
            self.memory_available,
            round_or(self.memory_percent, 1),
            self.memory_free,
            self.memory_buffers,
            self.memory_cached,
            self.swap_total,
            self.swap_used,
            tuple((zone.name, round_or(zone.celsius, 1)) for zone in self.thermal),
            self.cpu_model,
            self.ip_address,
            tuple((disk.mount, round(disk.percent, 1), disk.error) for disk in self.disks),
            self.net_rx_bytes,
            self.net_tx_bytes,
            round_or(self.net_rx_rate, 1),
            round_or(self.net_tx_rate, 1),
            self.errors,
        )


# -- parsers: text in, values out, no I/O ------------------------------------------


def parse_stat(text: str) -> Optional[CpuTimes]:
    """The aggregate `cpu` line only — the per-core lines are `parse_stat_cores`' business."""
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


def parse_stat_cores(text: str) -> tuple[tuple[int, CpuTimes], ...]:
    """The per-core `cpuN` lines, as (index, times) in the file's order.

    The index is the kernel's own number, so an offline core (a gap in the sequence) stays a gap
    the caller can see rather than a silently shifted list. A line that does not parse is skipped —
    one unreadable core is no reason to lose the others, and no reason to record an error either
    (§6: the aggregate line already carries the file's health).
    """
    cores: list[tuple[int, CpuTimes]] = []
    for line in text.splitlines():
        label, _, rest = line.partition(" ")
        if not label.startswith("cpu") or label == "cpu":
            continue
        digits = label[3:]
        if not digits.isdigit():
            continue
        fields = rest.split()
        try:
            numbers = [int(field) for field in fields[:8]]
        except ValueError:
            continue
        while len(numbers) < 8:
            numbers.append(0)
        user, nice, system, idle, iowait, irq, softirq, steal = numbers
        cores.append(
            (int(digits), CpuTimes(user, nice, system, idle, iowait, irq, softirq, steal))
        )
    return tuple(cores)


def cpu_percents(
    previous: Optional[tuple[tuple[int, CpuTimes], ...]],
    current: Optional[tuple[tuple[int, CpuTimes], ...]],
) -> Optional[tuple[Optional[float], ...]]:
    """Per-core utilisation between two core tables — the same delta arithmetic as the aggregate.

    `None` (no section to show) when either side is missing: the first sample has no previous, and
    an unreadable `/proc/stat` has nothing to difference. An individual core whose counters refused
    a delta is `None` in the tuple — its own honest gap, not a fabricated 0% bar.
    """
    if not previous or not current:
        return None
    previous_by_index = dict(previous)
    return tuple(cpu_percent(previous_by_index.get(index), times) for index, times in current)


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


def swap_summary(values: dict[str, int]) -> Optional[tuple[int, int, float]]:
    """(total, used, percent) from the meminfo table already parsed, or None if it says nothing.

    `SwapTotal: 0` is a real answer — a machine with no swap — and arrives as (0, 0, 0.0); only an
    absent line (unreadable meminfo) is None. The distinction is what lets the view print "none"
    versus "n/a" instead of lying about a machine it never asked (§6).
    """
    total = values.get("SwapTotal")
    if total is None:
        return None
    free = values.get("SwapFree", 0)  # an unreadable SwapFree degrades to *all used*: the
    used = max(0, total - free)      # warning-shaped error, never a hidden full swap
    return total, used, (100.0 * used / total) if total else 0.0


def memory_detail(values: dict[str, int]) -> tuple[Optional[int], Optional[int], Optional[int]]:
    """(free, buffers, cached) for the RAM breakdown line — each None if the kernel said nothing.

    `cached` follows the htop convention, `Cached + SReclaimable` (both are reclaimable page cache,
    and dropping SReclaimable under-reports what the machine can get back without swapping). The
    components degrade one by one; `used` never comes from here — it stays `total - available`, the
    one number `memory_summary` already owns.
    """
    free = values.get("MemFree")
    buffers = values.get("Buffers")
    cached = values.get("Cached")
    sreclaimable = values.get("SReclaimable")
    if cached is not None and sreclaimable is not None:
        cached = cached + sreclaimable
    return free, buffers, cached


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


def probe_route_ip() -> Optional[str]:
    """The address this machine would use for a default-route IPv4 peer — no packet, no DNS.

    A UDP `connect()` to a **literal** address is a kernel routing-table lookup: it queues no
    bytes, resolves nothing, and cannot block (measured on the SBC: 0.03–0.12 ms, and the same
    answer with the socket in non-blocking mode). The selected address is the interface the box
    actually talks on — which is the one an SSH user means by "its IP". No route (a box with no
    network yet) is `None`, honestly, and the caller retries on a later sweep for free (§6).
    """
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:  # pragma: no cover - IPv4less kernels are exotic
        return None
    try:
        sock.setblocking(False)
        sock.connect(("8.8.8.8", 80))  # literal address: route lookup only, never contacted
        address = sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()
    cleaned = strip_control(str(address)).split("%")[0]  # a link-local scope suffix is noise
    return cleaned or None


def rate_since(previous: Optional[int], current: Optional[int], seconds: float) -> Optional[float]:
    """Bytes per second between two counter reads; None if the counter moved backwards or time did not."""
    if previous is None or current is None or seconds <= 0:
        return None
    delta = current - previous
    if delta < 0:  # interface went away, or the counter wrapped
        return None
    return delta / seconds


def parse_cpu_model(text: str) -> Optional[str]:
    """The CPU's own name from `/proc/cpuinfo`: first `model name`, else `Hardware`, else `Model`.

    x86 answers `model name`; classic ARM boards answered `Hardware`; device-tree kernels print
    `Model`. First match wins per kind, in that order (the owner's named lines). The value is
    untrusted machine text (§9): control characters are stripped here, escaping is the view's job.
    A cpuinfo with none of the three (a modern ARM kernel, like the box this shipped on) is None —
    the view prints `n/a`, never a guessed vendor string.
    """
    best: Optional[str] = None
    for line in text.splitlines():
        key, _, value = line.partition(":")
        key = key.strip()
        if key == "model name":
            return strip_control(value.strip()) or None
        if best is None and key in ("Hardware", "Model"):
            cleaned = strip_control(value.strip())
            best = cleaned or None
    return best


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
        thermal_root: Path | str = DEFAULT_THERMAL_ROOT,
        ip_probe: Optional[Callable[[], Optional[str]]] = None,
        mounts: Iterable[str] = DEFAULT_MOUNTS,
        hostname: Optional[str] = None,
        monotonic=time.monotonic,
    ) -> None:
        self._settings = settings or SystemSettings()
        self._proc = Path(proc_root)
        self._os_release = Path(os_release_path)
        self._thermal_root = Path(thermal_root)
        # 2026-12-04 identity seam: the default probe is the stdlib UDP route lookup below;
        # tests inject a callable so nothing here depends on the box's network stack (§6).
        self._ip_probe = ip_probe if ip_probe is not None else probe_route_ip
        self._mounts = tuple(mounts) or DEFAULT_MOUNTS
        # Stripped, not just escaped: the panel does this to its own hostname and the system view
        # renders this one, so a non-printable from `uname` must not reach the terminal (§9).
        self._hostname = strip_control(hostname or socket.gethostname()).split(".")[0] or "host"
        # Injectable clock: rates and cadences are arithmetic over elapsed time, and patching the
        # global `time.monotonic` from a test would move the event loop's own clock with it.
        self._monotonic = monotonic
        self._snapshot: Optional[SystemSnapshot] = None
        self._previous_cpu: Optional[CpuTimes] = None
        self._previous_cpu_cores: Optional[tuple[tuple[int, CpuTimes], ...]] = None
        # Identity cache (2026-12-04 pass 2): the cpuinfo read is one-shot — the machine's own
        # name does not change between sweeps, and re-reading it every tick would be the second
        # reader §8 forbids. The IP is cached on success only: a box that boots without a route
        # gains its address the first later sweep that has one, for free.
        self._cpu_model: Optional[str] = None
        self._cpu_model_read = False
        self._ip: Optional[str] = None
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
        # The per-core lines are in the same buffer that was just read — one file, two parses,
        # still one `/proc` access for CPU (§8: the sweep reads less, never more, than it had to).
        current_cores = parse_stat_cores(stat_text) if stat_text is not None else None
        per_core = cpu_percents(self._previous_cpu_cores, current_cores)
        self._previous_cpu_cores = current_cores
        history_value = percent if percent is not None else (self.cpu_history[-1] if self.cpu_history else None)
        if history_value is not None:
            self.cpu_history.append(history_value)

        meminfo_text = self._read_text("meminfo")
        if meminfo_text is None:
            errors.append("/proc/meminfo unreadable")
        mem_values = parse_meminfo(meminfo_text or "")
        total, available, mem_percent = memory_summary(mem_values)
        swap = swap_summary(mem_values)
        mem_free, mem_buffers, mem_cached = memory_detail(mem_values)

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
            cpu_per_core=per_core,
            memory_total=total,
            memory_available=available,
            memory_percent=mem_percent,
            memory_free=mem_free,
            memory_buffers=mem_buffers,
            memory_cached=mem_cached,
            swap_total=swap[0] if swap is not None else None,
            swap_used=swap[1] if swap is not None else None,
            thermal=self._thermal(),
            cpu_model=self._read_cpu_model(),
            ip_address=self._read_ip(),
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

    def _thermal(self) -> tuple[ThermalZone, ...]:
        """Enumerate thermal zones through their own `type` files — never a hardcoded zone path.

        Which `thermal_zoneN` is the CPU is not a kernel API (it differs across boards and even
        boot orders), so the zone's own `type` file is its name and the reader decides what to
        show. Absence is a *normal* machine state — containers and stripped kernels expose no
        root, and a zone whose `temp` does not answer is skipped, not zeroed (§6). The reads are
        one small file per zone, tens of microseconds each, so they ride this sweep inline; a
        directory nobody can list is simply no data. Bounded by `THERMAL_ZONE_LIMIT` (§8).
        """
        zones: list[ThermalZone] = []
        try:
            candidates = sorted(self._thermal_root.iterdir())
        except OSError:
            return ()
        for directory in candidates:
            if not directory.name.startswith("thermal_zone"):
                continue
            try:
                temp_text = (directory / "temp").read_text(encoding="ascii", errors="replace").strip()
            except OSError:
                continue  # a zone without an answering temperature carries no reading, not a zero
            try:
                celsius = int(temp_text) / 1000.0
            except ValueError:
                continue  # a kernel that prints nonsense is reported as no reading
            name = directory.name
            try:
                type_text = (directory / "type").read_text(encoding="utf-8", errors="replace")
            except OSError:
                type_text = ""
            label = strip_control(type_text.split("\n", 1)[0].strip()) or name
            zones.append(ThermalZone(name=label, celsius=celsius))
            if len(zones) >= THERMAL_ZONE_LIMIT:
                break
        return tuple(zones)

    def _read_cpu_model(self) -> Optional[str]:
        """One `/proc/cpuinfo` read, cached for the service's whole life (§8: identity is static)."""
        if not self._cpu_model_read:
            text = self._read_text("cpuinfo")
            self._cpu_model = parse_cpu_model(text) if text is not None else None
            self._cpu_model_read = True
        return self._cpu_model

    def _read_ip(self) -> Optional[str]:
        """The route-selected address, probed until it answers and then cached.

        The probe itself cannot block (module-level docstring on `probe_route_ip`); an injected
        one raising is treated as "no answer yet" — the sweep must never fail over an identity
        field (§6), and the next tick tries again for free.
        """
        if self._ip is None:
            try:
                self._ip = self._ip_probe()
            except (OSError, ValueError):
                self._ip = None
        return self._ip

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
