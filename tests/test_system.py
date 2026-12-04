"""`/proc` parsing and the system service (§5, §8, §11 P2 gate).

The parsers are pure: a truncated or nonsense `/proc` file is a string in a test, not a monkeypatch.
The service is tested against a synthetic proc root, and once against the machine it is running on.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from nhsd.services.system import (
    THERMAL_ZONE_LIMIT,
    CpuTimes,
    DiskUsage,
    SystemService,
    ThermalZone,
    cpu_percent,
    cpu_percents,
    memory_detail,
    memory_summary,
    network_totals,
    os_release_name,
    parse_loadavg,
    parse_meminfo,
    parse_net_dev,
    parse_cpu_model,
    parse_os_release,
    parse_stat,
    parse_stat_cores,
    probe_route_ip,
    parse_uptime,
    rate_since,
    swap_summary,
)
from nhsd.settings import SystemSettings
from tests.helpers import ServiceHarness

STAT_TWO_SAMPLES = (
    "cpu  1000 0 500 8000 200 0 0 0 0 0\n"
    "cpu0 250 0 125 2000 50 0 0 0 0 0\n"
    "cpu1 250 0 125 2000 50 0 0 0 0 0\n"
    "intr 12345\n"
    "ctxt 99\n"
)
# cpu0's counters are deliberately identical between the two samples (that core's delta is None,
# a per-core gap the view must survive), while cpu1 went 100 % busy.
STAT_BUSIER = (
    "cpu  1100 0 600 8300 200 0 0 0 0 0\n"
    "cpu0 250 0 125 2000 50 0 0 0 0 0\n"
    "cpu1 350 0 200 2000 50 0 0 0 0 0\n"
)
MEMINFO = (
    "MemTotal:       7943552 kB\n"
    "MemFree:         250000 kB\n"
    "MemAvailable:   6500000 kB\n"
    "Buffers:          12345 kB\n"
    "Cached:          800000 kB\n"
    "SReclaimable:     50000 kB\n"
    "SwapTotal:       512000 kB\n"
    "SwapFree:        412000 kB\n"
    "Dirty:               12 kB\n"
    "HugePages_Total:       0\n"
    "bogus line without a value\n"
)
NET_DEV = """Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed
    lo: 1111111    9999    0    0    0     999          0         0   1111111    9999    0    0    0     0       0          0
 wlan0: 5000000   40000    0    0    0   40000          0         0   2500000   20000    0    0    0     0       0          0
"""
OS_RELEASE = """PRETTY_NAME="Debian GNU/Linux 13 (trixie)"
NAME="Debian GNU/Linux"
VERSION_ID='13'
ID=debian
HOME_URL="https://www.debian.org/"
# a comment
SUPPORT_END=
"""


def write_proc(root: Path, name: str, text: str) -> None:
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


class StatParserTest(unittest.TestCase):
    def test_aggregate_line_only(self):
        times = parse_stat(STAT_TWO_SAMPLES)
        self.assertIsNotNone(times)
        self.assertEqual(times.user, 1000)
        self.assertEqual(times.system, 500)
        self.assertEqual(times.idle, 8000)
        self.assertEqual(times.total, 1000 + 500 + 8000 + 200)

    def test_short_line_is_padded_not_broken(self):
        times = parse_stat("cpu  10 20 30 40\n")
        self.assertEqual(times.total, 100)
        self.assertEqual(times.steal, 0)

    def test_per_cpu_lines_are_ignored_when_there_is_no_aggregate(self):
        self.assertIsNone(parse_stat("cpu0 1 0 1 1\n"))

    def test_garbage_numbers_return_no_metric(self):
        self.assertIsNone(parse_stat("cpu  a b c d\n"))

    def test_empty_text(self):
        self.assertIsNone(parse_stat(""))

    def test_busy_excludes_idle_and_iowait(self):
        times = parse_stat("cpu  100 0 100 500 100 0 0 0\n")
        self.assertEqual(times.busy, 200)
        self.assertEqual(times.total, 800)


class CpuPercentTest(unittest.TestCase):
    def test_delta_between_two_samples(self):
        first = parse_stat(STAT_TWO_SAMPLES)
        second = parse_stat(STAT_BUSIER)
        # busy went up 200 (user +100, system +100) while the total went up 500 (idle +300): 40%.
        self.assertAlmostEqual(cpu_percent(first, second), 40.0, places=3)

    def test_first_sample_has_no_previous(self):
        self.assertIsNone(cpu_percent(None, parse_stat(STAT_TWO_SAMPLES)))

    def test_identical_samples_give_none_not_zero(self):
        sample = parse_stat(STAT_TWO_SAMPLES)
        self.assertIsNone(cpu_percent(sample, sample))

    def test_counter_that_went_backwards_gives_none(self):
        self.assertIsNone(cpu_percent(parse_stat(STAT_BUSIER), parse_stat(STAT_TWO_SAMPLES)))

    def test_idle_machine_reads_zero(self):
        first = CpuTimes(user=0, system=0, idle=1000)
        second = CpuTimes(user=0, system=0, idle=2000)
        self.assertAlmostEqual(cpu_percent(first, second), 0.0)

    def test_fully_busy_machine_reads_hundred(self):
        first = CpuTimes(user=0, system=0, idle=0)
        second = CpuTimes(user=1000, system=0, idle=0)
        self.assertAlmostEqual(cpu_percent(first, second), 100.0)


class MeminfoTest(unittest.TestCase):
    def test_kilobytes_become_bytes(self):
        values = parse_meminfo(MEMINFO)
        self.assertEqual(values["MemTotal"], 7943552 * 1024)
        self.assertEqual(values["MemAvailable"], 6500000 * 1024)

    def test_unitless_fields_are_kept_as_counts(self):
        values = parse_meminfo(MEMINFO)
        self.assertEqual(values["HugePages_Total"], 0)

    def test_unparsable_lines_are_skipped(self):
        values = parse_meminfo("MemTotal: 10 kB\nnonsense\nMemFree: abc kB\n")
        self.assertEqual(values, {"MemTotal": 10240})

    def test_summary_uses_memavailable(self):
        total, available, percent = memory_summary(parse_meminfo(MEMINFO))
        self.assertEqual(total, 7943552 * 1024)
        self.assertEqual(available, 6500000 * 1024)
        self.assertAlmostEqual(percent, 100.0 * (7943552 - 6500000) / 7943552, places=3)

    def test_missing_total_gives_no_memory_metrics(self):
        self.assertEqual(memory_summary({}), (None, None, None))
        self.assertEqual(memory_summary({"MemTotal": 0}), (None, None, None))

    def test_no_memavailable_falls_back_to_memfree(self):
        total, available, percent = memory_summary({"MemTotal": 1000, "MemFree": 250})
        self.assertEqual((total, available), (1000, 250))
        self.assertAlmostEqual(percent, 75.0)

    def test_available_above_total_is_clamped(self):
        _, available, percent = memory_summary({"MemTotal": 1000, "MemAvailable": 5000})
        self.assertEqual(available, 1000)
        self.assertEqual(percent, 0.0)


class UptimeAndLoadTest(unittest.TestCase):
    def test_uptime(self):
        self.assertAlmostEqual(parse_uptime("207754.31 1654321.00"), 207754.31, places=2)

    def test_uptime_garbage(self):
        self.assertIsNone(parse_uptime(""))
        self.assertIsNone(parse_uptime("not a number"))

    def test_loadavg(self):
        self.assertEqual(parse_loadavg("0.97 0.80 0.54 1/174 12345"), (0.97, 0.80, 0.54))

    def test_loadavg_needs_three_fields(self):
        self.assertIsNone(parse_loadavg("0.97 0.80"))
        self.assertIsNone(parse_loadavg("x y z"))


class NetDevTest(unittest.TestCase):
    def test_interfaces_parsed(self):
        table = parse_net_dev(NET_DEV)
        self.assertEqual(table["lo"], (1111111, 1111111))
        self.assertEqual(table["wlan0"], (5000000, 2500000))

    def test_totals_exclude_loopback(self):
        table = parse_net_dev(NET_DEV)
        self.assertEqual(network_totals([table]), (5000000, 2500000))

    def test_malformed_rows_are_skipped(self):
        table = parse_net_dev("header\nface|bytes\n  eth0: 1 2 3\n  eth1: " + " ".join(["7"] * 16) + "\n")
        self.assertEqual(table, {"eth1": (7, 7)})

    def test_empty_input(self):
        self.assertEqual(parse_net_dev(""), {})
        self.assertEqual(network_totals([]), (0, 0))

    def test_rate_uses_elapsed_time(self):
        self.assertAlmostEqual(rate_since(1000, 3000, 2.0), 1000.0)

    def test_rate_is_none_without_a_previous_sample(self):
        self.assertIsNone(rate_since(None, 10, 1.0))

    def test_rate_is_none_when_the_counter_moves_backwards(self):
        self.assertIsNone(rate_since(5000, 100, 1.0))

    def test_rate_is_none_when_no_time_passed(self):
        self.assertIsNone(rate_since(0, 100, 0.0))


class OsReleaseTest(unittest.TestCase):
    def test_double_and_single_quotes_and_bare_values(self):
        values = parse_os_release(OS_RELEASE)
        self.assertEqual(values["PRETTY_NAME"], "Debian GNU/Linux 13 (trixie)")
        self.assertEqual(values["VERSION_ID"], "13")
        self.assertEqual(values["ID"], "debian")
        self.assertEqual(values["SUPPORT_END"], "")

    def test_comments_and_junk_are_ignored(self):
        values = parse_os_release("# c\n1BAD=x\nGOOD=y\n")
        self.assertEqual(values, {"GOOD": "y"})

    def test_pretty_name_wins(self):
        self.assertEqual(os_release_name(parse_os_release(OS_RELEASE)), "Debian GNU/Linux 13 (trixie)")

    def test_fallbacks(self):
        self.assertEqual(os_release_name({"NAME": "Arch", "VERSION_ID": "2024"}), "Arch 2024")
        self.assertEqual(os_release_name({"ID": "alpine"}), "alpine")
        self.assertEqual(os_release_name({}), "Linux")


class SystemServiceSyntheticProcTest(ServiceHarness):
    """Every metric driven from files this test wrote, so nothing depends on the host's state."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.root = Path(tempfile.mkdtemp(prefix="nhsd-proc-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.proc = self.root / "proc"
        write_proc(self.proc, "stat", STAT_TWO_SAMPLES)
        write_proc(self.proc, "meminfo", MEMINFO)
        write_proc(self.proc, "uptime", "3600.5 100.0\n")
        write_proc(self.proc, "loadavg", "1.00 2.00 3.00 1/100 9\n")
        write_proc(self.proc, "net/dev", NET_DEV)
        self.os_release = self.root / "os-release"
        self.os_release.write_text(OS_RELEASE, encoding="utf-8")
        self.service = SystemService(
            self.owner, SystemSettings(), proc_root=self.proc, os_release_path=self.os_release,
            thermal_root=self.root / "no-thermal", ip_probe=lambda: None,
            hostname="testbox", mounts=(str(self.root),),
        )
        self.samples = self.observe(self.service.system_changed)
        # `os.getloadavg()` reflects the real machine and jitters between ticks, which would make
        # every sample "changed"; pin it so the diff-before-signal test measures the parser, not fate.
        load = mock.patch("nhsd.services.system.os.getloadavg", return_value=(1.0, 1.0, 1.0))
        load.start()
        self.addCleanup(load.stop)

    async def test_first_sample_reports_every_cheap_metric(self):
        with mock.patch("nhsd.services.system.os.getloadavg", side_effect=OSError("no getloadavg")):
            snapshot = self.service.read_now()
        self.assertEqual(snapshot.hostname, "testbox")
        self.assertEqual(snapshot.system_name, "Debian GNU/Linux 13 (trixie)")
        self.assertAlmostEqual(snapshot.uptime_seconds, 3600.5, places=2)
        self.assertEqual(snapshot.load, (1.0, 2.0, 3.0))
        self.assertEqual(snapshot.memory_total, 7943552 * 1024)
        self.assertIsNone(snapshot.cpu_percent)  # no second sample yet
        self.assertEqual(snapshot.errors, ())

    async def test_cpu_percent_needs_two_samples(self):
        write_proc(self.proc, "stat", STAT_TWO_SAMPLES)
        self.service.read_now()
        write_proc(self.proc, "stat", STAT_BUSIER)
        with mock.patch("nhsd.services.system.os.getloadavg", return_value=(0.0, 0.0, 0.0)):
            second = self.service.read_now()
        self.assertAlmostEqual(second.cpu_percent, 40.0, places=3)
        self.assertEqual(self.service.history, (second.cpu_percent,))

    async def test_getloadavg_is_the_primary_source(self):
        with mock.patch("nhsd.services.system.os.getloadavg", return_value=(0.5, 0.4, 0.3)):
            snapshot = self.service.read_now()
        self.assertEqual(snapshot.load, (0.5, 0.4, 0.3))

    async def test_network_rate_is_computed_across_samples(self):
        # The clock is injected rather than patched: `time.monotonic` is the event loop's own clock,
        # and moving it globally from a test corrupts the loop underneath the test.
        clock = [1000.0]
        service = SystemService(
            self.owner, SystemSettings(), proc_root=self.proc, os_release_path=self.os_release,
            thermal_root=self.root / "no-thermal", ip_probe=lambda: None,
            mounts=("/nhsd-not-a-mount",), monotonic=lambda: clock[0],
        )
        first = await service.refresh()
        self.assertEqual(first.net_rx_bytes, 5000000)
        self.assertIsNone(first.net_rx_rate)  # no previous sample yet
        write_proc(self.proc, "net/dev", NET_DEV.replace("wlan0: 5000000", "wlan0: 5010000"))
        clock[0] = 1010.0
        second = await service.refresh()
        self.assertAlmostEqual(second.net_rx_rate, 1000.0)
        self.assertAlmostEqual(second.net_tx_rate, 0.0)

    async def test_disk_usage_is_reported_for_a_real_mount(self):
        snapshot = await self.service.refresh()
        self.assertEqual(len(snapshot.disks), 1)
        disk = snapshot.disks[0]
        self.assertEqual(disk.mount, str(self.root))
        self.assertGreater(disk.total, 0)
        self.assertIsNone(disk.error)
        self.assertAlmostEqual(disk.percent, 100.0 * disk.used / disk.total)

    async def test_unreadable_mount_is_reported_not_raised(self):
        service = SystemService(
            self.owner, SystemSettings(), proc_root=self.proc, os_release_path=self.os_release,
            thermal_root=self.root / "no-thermal", ip_probe=lambda: None,
            mounts=("/definitely/not/a/mount",),
        )
        snapshot = await service.refresh()
        self.assertEqual(len(snapshot.disks), 1)
        self.assertIsNotNone(snapshot.disks[0].error)

    async def test_slow_disk_check_is_abandoned_with_a_timeout(self):
        settings = SystemSettings(disk_timeout_seconds=0.05, disk_seconds=0.0)
        service = SystemService(
            self.owner, settings, proc_root=self.proc, os_release_path=self.os_release,
            thermal_root=self.root / "no-thermal", ip_probe=lambda: None,
            mounts=(str(self.root),),
        )

        def crawl(*args, **kwargs):
            import time

            time.sleep(0.5)
            return shutil.disk_usage(self.root)

        with mock.patch("nhsd.services.system.shutil.disk_usage", side_effect=crawl):
            snapshot = await service.refresh()
        self.assertIn("disk usage timed out", snapshot.errors)
        self.assertEqual(snapshot.disks, ())

    async def test_missing_proc_files_degrade_to_errors_not_crashes(self):
        empty = self.root / "nada"
        empty.mkdir()
        service = SystemService(
            self.owner, SystemSettings(), proc_root=empty, os_release_path=self.root / "missing",
            thermal_root=self.root / "no-thermal", ip_probe=lambda: None,
        )
        snapshot = service.read_now()
        self.assertIsNone(snapshot.cpu_percent)
        self.assertIsNone(snapshot.memory_total)
        self.assertIsNone(snapshot.uptime_seconds)
        self.assertEqual(snapshot.system_name, "Linux")
        self.assertEqual(len(snapshot.errors), 3)

    async def test_malformed_proc_content_does_not_crash(self):
        write_proc(self.proc, "stat", "cpu   ")
        write_proc(self.proc, "meminfo", "MemTotal: xyz kB\n")
        write_proc(self.proc, "uptime", "nonsense\n")
        write_proc(self.proc, "net/dev", "garbage\n")
        snapshot = self.service.read_now()
        self.assertIsNone(snapshot.cpu_percent)
        self.assertIsNone(snapshot.memory_total)
        self.assertIsNone(snapshot.uptime_seconds)

    async def test_publish_only_when_the_displayed_values_change(self):
        # The mount is deliberately unreachable so the disk column of the key is a constant: this
        # class's own tmpdir *is* on the real filesystem, and writing /proc fixtures to it would
        # legitimately change disk usage and therefore legitimately publish.
        service = SystemService(
            self.owner, SystemSettings(), proc_root=self.proc, os_release_path=self.os_release,
            thermal_root=self.root / "no-thermal", ip_probe=lambda: None,
            mounts=("/nhsd-not-a-mount",),
        )
        seen = self.observe(service.system_changed)
        await service.refresh()
        await self.settle()
        self.assertEqual(len(seen), 1, "the first sample always publishes")
        await service.refresh()
        await self.settle()
        # Tick two is not "unchanged": network rates only become computable once a previous sample
        # exists, so the UI legitimately gains information and republishes.
        self.assertEqual(len(seen), 2)
        third = await service.refresh()
        await self.settle()
        self.assertEqual(len(seen), 2, "an unchanged tick must not repaint (§8)")
        self.assertEqual(third.net_rx_rate, 0.0)
        # One changed value is one event.
        write_proc(self.proc, "meminfo", MEMINFO.replace("6500000", "6000000"))
        await service.refresh()
        await self.settle()
        self.assertEqual(len(seen), 3)

    async def test_the_snapshot_is_cached_for_the_ui(self):
        self.assertIsNone(self.service.snapshot)
        snapshot = await self.service.refresh()
        self.assertIs(self.service.snapshot, snapshot)

    async def test_per_core_swap_and_detail_ride_the_same_reads(self):
        """2026-12-04: the new fields come from the files the sweep already read (§1, §8)."""
        with mock.patch("nhsd.services.system.os.getloadavg", return_value=(0.0, 0.0, 0.0)):
            first = self.service.read_now()  # primes the per-core previous
            write_proc(self.proc, "stat", STAT_BUSIER)
            second = self.service.read_now()
        self.assertIsNone(first.cpu_per_core)  # one sample cannot be a delta (rule: not 0%)
        self.assertEqual(len(second.cpu_per_core), 2)
        self.assertIsNone(second.cpu_per_core[0])  # cpu0's counters did not move between reads
        self.assertAlmostEqual(second.cpu_per_core[1], 100.0)
        self.assertEqual(second.swap_total, 512000 * 1024)
        self.assertEqual(second.swap_used, 100000 * 1024)
        self.assertEqual(second.memory_free, 250000 * 1024)
        self.assertEqual(second.memory_buffers, 12345 * 1024)
        self.assertEqual(second.memory_cached, 850000 * 1024)
        self.assertEqual(second.thermal, ())  # the synthetic box has no thermal root (§6: n/a, no error)
        self.assertEqual(second.errors, ())

    async def test_only_a_new_field_moving_still_publishes(self):
        """The display key carries the new fields, so the one signal stays the one source."""
        service = SystemService(
            self.owner, SystemSettings(), proc_root=self.proc, os_release_path=self.os_release,
            thermal_root=self.root / "no-thermal", ip_probe=lambda: None, mounts=("/nhsd-not-a-mount",),
        )
        seen = self.observe(service.system_changed)
        with mock.patch("nhsd.services.system.os.getloadavg", return_value=(0.0, 0.0, 0.0)):
            await service.refresh()  # primes (and publishes the first sample)
            await self.settle()
            count = len(seen)
            write_proc(self.proc, "meminfo", MEMINFO.replace("SwapFree:        412000 kB",
                                                             "SwapFree:        112000 kB"))
            await service.refresh()
            await self.settle()
        self.assertEqual(len(seen), count + 1, "a swap-only move must reach the UI through the key")
        self.assertEqual(seen[-1].swap_used, 400000 * 1024)
        # And a core-only move (aggregate identical) publishes too: per-core values are in the key.
        write_proc(self.proc, "stat", "cpu  1000 0 500 8000 200 0 0 0 0 0\n"
                                      "cpu0 900 0 125 2000 50 0 0 0 0 0\n"
                                      "cpu1 350 0 200 2000 50 0 0 0 0 0\n")
        count = len(seen)
        with mock.patch("nhsd.services.system.os.getloadavg", return_value=(0.0, 0.0, 0.0)):
            await service.refresh()
            await self.settle()
        self.assertEqual(len(seen), count + 1, "a per-core-only move must reach the UI as well")

    async def test_history_is_bounded(self):
        settings = SystemSettings(history_samples=3)
        service = SystemService(
            self.owner, settings, proc_root=self.proc, os_release_path=self.os_release,
            thermal_root=self.root / "no-thermal", ip_probe=lambda: None,
            mounts=(str(self.root),),
        )
        for _ in range(10):
            write_proc(self.proc, "stat", STAT_TWO_SAMPLES)
            service.read_now()
            write_proc(self.proc, "stat", STAT_BUSIER)
            service.read_now()
        self.assertLessEqual(len(service.history), 3)

    async def test_history_length_follows_config(self):
        service = SystemService(
            self.owner, SystemSettings(history_samples=2), proc_root=self.proc,
            os_release_path=self.os_release, thermal_root=self.root / "no-thermal", ip_probe=lambda: None,
        )
        self.assertEqual(service.cpu_history.maxlen, 2)


class SystemSettingsBoundsTest(unittest.TestCase):
    def test_zero_history_is_raised_to_the_minimum(self):
        service = SystemService(mock.Mock(), SystemSettings(history_samples=0))
        self.assertGreaterEqual(service.cpu_history.maxlen, 2)

    def test_history_size_follows_config(self):
        service = SystemService(mock.Mock(), SystemSettings(history_samples=12))
        self.assertEqual(service.cpu_history.maxlen, 12)

    def test_the_sweep_default_is_the_owner_cadence(self):
        """2026-12-04: 2.0 s — §8's own "CPU / load | 2–3 s" band, and the one clock the
        top panel, the System app and the Dashboard all ride (no second timer exists to pin).
        Updated by name from the P2 default of 3.0; the validator's repair fallback moved with
        it, so an invalid config resets to the same number the dataclass ships."""
        self.assertEqual(SystemSettings().sample_seconds, 2.0)


class StatCoresParserTest(unittest.TestCase):
    """2026-12-04: the per-core lines of the same `/proc/stat` buffer, parsed but never re-read."""

    def test_core_lines_come_back_in_kernel_order(self):
        cores = parse_stat_cores(STAT_TWO_SAMPLES)
        self.assertEqual([index for index, _times in cores], [0, 1])
        self.assertEqual(cores[1][1].user, 250)
        self.assertEqual(cores[1][1].total, 250 + 125 + 2000 + 50)

    def test_the_aggregate_line_is_not_a_core(self):
        cores = parse_stat_cores("cpu  1 0 1 1\ncpu0 9 0 9 9\n")
        self.assertEqual([index for index, _times in cores], [0])

    def test_a_gap_in_the_index_sequence_survives(self):
        # An offline core: the kernel simply does not print its line. The indices are the file's,
        # so a consumer aligning rows to numbers stays honest about what is present.
        cores = parse_stat_cores("cpu0 1 0 1 1\ncpu2 3 0 3 3\n")
        self.assertEqual([index for index, _times in cores], [0, 2])

    def test_malformed_core_lines_are_skipped_not_fatal(self):
        cores = parse_stat_cores("cpu0 1 0 1 1\ncpu1 a b c d\ncpuX 1 2 3 4\n")
        self.assertEqual([index for index, _times in cores], [0])

    def test_short_lines_are_padded_like_the_aggregate(self):
        cores = parse_stat_cores("cpu0 10 20 30 40\n")
        self.assertEqual(cores[0][1].total, 100)

    def test_no_cores_is_an_empty_tuple(self):
        self.assertEqual(parse_stat_cores(""), ())
        self.assertEqual(parse_stat_cores("intr 1\nctxt 2\n"), ())


class CpuPercentsTest(unittest.TestCase):
    def test_no_previous_sample_is_no_section(self):
        self.assertIsNone(cpu_percents(None, parse_stat_cores(STAT_TWO_SAMPLES)))

    def test_no_current_sample_is_no_section(self):
        self.assertIsNone(cpu_percents(parse_stat_cores(STAT_TWO_SAMPLES), ()))

    def test_deltas_are_per_core_and_gaps_stay_gaps(self):
        first = parse_stat_cores(STAT_TWO_SAMPLES)
        second = parse_stat_cores(STAT_BUSIER)
        values = cpu_percents(first, second)
        self.assertEqual(len(values), 2)
        # cpu0's counters were identical: its delta refuses, and `None` reaches the view (which
        # prints its n/a bar) instead of a fabricated 0 %; cpu1 went fully busy: 175/175 = 100 %.
        self.assertIsNone(values[0])
        self.assertAlmostEqual(values[1], 100.0)


class SwapAndMemoryDetailTest(unittest.TestCase):
    def test_absent_swap_lines_are_none_not_zero(self):
        self.assertIsNone(swap_summary(parse_meminfo("MemTotal: 100 kB\n")))

    def test_a_machine_with_no_swap_answers_zero_and_stays_distinguishable(self):
        self.assertEqual(swap_summary({"SwapTotal": 0, "SwapFree": 0}), (0, 0, 0.0))

    def test_swap_usage_and_percent(self):
        values = parse_meminfo("SwapTotal: 512000 kB\nSwapFree: 412000 kB\n")
        total, used, percent = swap_summary(values)
        self.assertEqual(total, 512000 * 1024)
        self.assertEqual(used, 100000 * 1024)
        self.assertAlmostEqual(percent, 100.0 * 100000 / 512000, places=3)

    def test_missing_swapfree_counts_as_all_used_not_all_free(self):
        # A monitor that invented "all free" for an unreadable SwapFree could hide a swap that is
        # completely full; the degraded read is the warning-shaped one.
        self.assertEqual(swap_summary({"SwapTotal": 100}), (100, 100, 100.0))

    def test_detail_components_come_from_the_parsed_table(self):
        free, buffers, cached = memory_detail(parse_meminfo(MEMINFO))
        self.assertEqual(free, 250000 * 1024)
        self.assertEqual(buffers, 12345 * 1024)
        # htop's cache convention: Cached + SReclaimable.
        self.assertEqual(cached, (800000 + 50000) * 1024)

    def test_detail_components_degrade_one_by_one(self):
        free, buffers, cached = memory_detail({"MemFree": 10})
        self.assertEqual((free, buffers, cached), (10, None, None))

    def test_cached_without_sreclaimable_is_still_cached(self):
        self.assertEqual(memory_detail({"Cached": 7})[2], 7)


class ThermalReadTest(unittest.TestCase):
    """Zones are discovered through their own `type` files; absence is the normal state (§6)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="nhsd-thermal-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.proc = self.root / "proc"
        self.proc.mkdir()
        write_proc(self.proc, "stat", "cpu  1 0 1 1\n")
        write_proc(self.proc, "meminfo", "MemTotal: 1 kB\n")
        write_proc(self.proc, "uptime", "1.0 1.0\n")

    def service(self, thermal_root) -> SystemService:
        return SystemService(
            mock.Mock(), SystemSettings(), proc_root=self.proc,
            os_release_path=self.root / "missing", thermal_root=thermal_root, ip_probe=lambda: None,
        )

    def make_zone(self, name: str, type_text=None, temp_text=None) -> None:
        zone = self.root / "thermal" / name
        zone.mkdir(parents=True, exist_ok=True)
        if type_text is not None:
            (zone / "type").write_text(type_text, encoding="utf-8")
        if temp_text is not None:
            (zone / "temp").write_text(temp_text + "\n", encoding="ascii")

    def test_missing_root_is_no_zones_and_never_an_error(self):
        snapshot = self.service(self.root / "nowhere").read_now()
        self.assertEqual(snapshot.thermal, ())
        self.assertEqual(snapshot.errors, ())  # heat data is optional; /proc failures are not

    def test_zones_are_enumerated_by_their_own_type_files(self):
        self.make_zone("thermal_zone0", "x86_pkg_temp\n", "48250")
        self.make_zone("thermal_zone1", "acpitz\n", "55000")
        (self.root / "thermal" / "cooling_device0").mkdir()  # not a zone: must be ignored
        snapshot = self.service(self.root / "thermal").read_now()
        self.assertEqual(
            [(zone.name, zone.celsius) for zone in snapshot.thermal],
            [("x86_pkg_temp", 48.25), ("acpitz", 55.0)],
        )

    def test_a_zone_without_a_readable_temp_carries_no_reading(self):
        self.make_zone("thermal_zone0", "socpu\n")            # type but no temp: skipped entirely
        self.make_zone("thermal_zone1", "gpu\n", "not-an-int")  # garbage temp: skipped
        self.make_zone("thermal_zone2", None, "36000")         # temp, no type: named by sysfs dir
        snapshot = self.service(self.root / "thermal").read_now()
        self.assertEqual(
            [(zone.name, zone.celsius) for zone in snapshot.thermal],
            [("thermal_zone2", 36.0)],
        )

    def test_control_characters_in_a_zone_name_are_stripped(self):
        self.make_zone("thermal_zone0", "evil\x1b[31mname\n", "40000")
        snapshot = self.service(self.root / "thermal").read_now()
        self.assertEqual(snapshot.thermal[0].name, "evil[31mname")
        self.assertNotIn("\x1b", snapshot.thermal[0].name)

    def test_the_enumeration_is_bounded(self):
        for index in range(THERMAL_ZONE_LIMIT + 6):
            self.make_zone(f"thermal_zone{index}", f"zone{index}\n", "30000")
        snapshot = self.service(self.root / "thermal").read_now()
        self.assertLessEqual(len(snapshot.thermal), THERMAL_ZONE_LIMIT)


class CpuIdentityTest(unittest.TestCase):
    """2026-12-04 pass 2, field 1: the CPU model line — parsed pure, read once, cached."""

    def test_model_name_wins_on_x86(self):
        text = "processor\t: 0\nmodel\t: 154\nmodel name\t: Intel(R) Celeron(R) J6412 @ 2.00GHz\n"
        self.assertEqual(parse_cpu_model(text), "Intel(R) Celeron(R) J6412 @ 2.00GHz")

    def test_hardware_line_on_classic_arm(self):
        self.assertEqual(parse_cpu_model("Hardware\t: BCM2835\n"), "BCM2835")

    def test_device_tree_model_line(self):
        # The capital-M `Model` line device-tree kernels print — x86's lowercase numeric
        # `model` field must not be mistaken for a name.
        self.assertEqual(parse_cpu_model("Model\t\t: Raspberry Pi 4 Model B Rev 1.2\n"),
                         "Raspberry Pi 4 Model B Rev 1.2")
        self.assertIsNone(parse_cpu_model("model\t: 154\nvendor_id\t: GenuineIntel\n"))

    def test_absent_lines_answer_none_not_empty(self):
        self.assertIsNone(parse_cpu_model(""))
        self.assertIsNone(parse_cpu_model("processor\t: 0\nBogoMIPS\t: 48.00\n"))

    def test_control_characters_never_survive_the_parse(self):
        self.assertNotIn("\x1b", parse_cpu_model("model name\t: evil\x1b[31mname\n"))

    def test_the_service_reads_cpuinfo_once_and_caches(self):
        tmp = tempfile.mkdtemp(prefix="nhsd-identity-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = Path(tmp)
        proc = root / "proc"
        write_proc(proc, "stat", STAT_TWO_SAMPLES)
        write_proc(proc, "meminfo", "MemTotal: 1 kB\n")
        write_proc(proc, "uptime", "1.0 1.0\n")
        write_proc(proc, "cpuinfo", "processor\t: 0\nmodel name\t: Cached Speedster\n")
        service = SystemService(
            mock.Mock(), SystemSettings(), proc_root=proc, os_release_path=root / "gone",
            thermal_root=root / "no-thermal", ip_probe=lambda: None,
        )
        first = service.read_now()
        self.assertEqual(first.cpu_model, "Cached Speedster")
        # The one-time read is the whole cost story (§8): delete the file, the cache answers.
        (proc / "cpuinfo").unlink()
        self.assertEqual(service.read_now().cpu_model, "Cached Speedster")

    def test_missing_cpuinfo_is_none_and_never_an_error_entry(self):
        tmp = tempfile.mkdtemp(prefix="nhsd-identity-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = Path(tmp)
        proc = root / "proc"
        write_proc(proc, "stat", "cpu  1 0 1 1\n")
        write_proc(proc, "meminfo", "MemTotal: 1 kB\n")
        write_proc(proc, "uptime", "1.0 1.0\n")
        service = SystemService(
            mock.Mock(), SystemSettings(), proc_root=proc, os_release_path=root / "gone",
            thermal_root=root / "no-thermal", ip_probe=lambda: None,
        )
        snapshot = service.read_now()
        self.assertIsNone(snapshot.cpu_model)   # the view prints n/a; nothing crashed, §6
        self.assertEqual(snapshot.errors, ())


class RouteIpTest(unittest.TestCase):
    """2026-12-04 pass 2, field 2: the IP without a blocking call — seam first, box second."""

    def test_the_injected_probe_feeds_the_snapshot(self):
        tmp = tempfile.mkdtemp(prefix="nhsd-ip-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = Path(tmp)
        proc = root / "proc"
        write_proc(proc, "stat", "cpu  1 0 1 1\n")
        write_proc(proc, "meminfo", "MemTotal: 1 kB\n")
        service = SystemService(
            mock.Mock(), SystemSettings(), proc_root=proc, os_release_path=root / "gone",
            thermal_root=root / "no-thermal", ip_probe=lambda: "10.1.2.3",
        )
        self.assertEqual(service.read_now().ip_address, "10.1.2.3")

    def test_a_probe_that_fails_answers_none_and_the_sweep_survives(self):
        tmp = tempfile.mkdtemp(prefix="nhsd-ip-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = Path(tmp)
        proc = root / "proc"
        write_proc(proc, "stat", "cpu  1 0 1 1\n")
        write_proc(proc, "meminfo", "MemTotal: 1 kB\n")

        write_proc(proc, "uptime", "1.0 1.0\n")

        def refusing() -> str:
            raise OSError("network down")

        service = SystemService(
            mock.Mock(), SystemSettings(), proc_root=proc, os_release_path=root / "gone",
            thermal_root=root / "no-thermal", ip_probe=refusing,
        )
        snapshot = service.read_now()
        self.assertIsNone(snapshot.ip_address)
        self.assertEqual(snapshot.errors, ())  # an absent IP is a gap, not a fault (§6)

    def test_a_box_without_a_route_probes_again_until_it_answers(self):
        tmp = tempfile.mkdtemp(prefix="nhsd-ip-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = Path(tmp)
        proc = root / "proc"
        write_proc(proc, "stat", "cpu  1 0 1 1\n")
        write_proc(proc, "meminfo", "MemTotal: 1 kB\n")
        calls = []

        def flaky() -> Optional[str]:
            calls.append(1)
            return None if len(calls) < 3 else "192.168.0.9"

        service = SystemService(
            mock.Mock(), SystemSettings(), proc_root=proc, os_release_path=root / "gone",
            thermal_root=root / "no-thermal", ip_probe=flaky,
        )
        self.assertIsNone(service.read_now().ip_address)
        self.assertIsNone(service.read_now().ip_address)
        self.assertEqual(service.read_now().ip_address, "192.168.0.9")
        calls_before = len(calls)
        self.assertEqual(service.read_now().ip_address, "192.168.0.9")
        self.assertEqual(len(calls), calls_before, "a cached address is never re-probed (§8)")

    def test_the_real_probe_returns_promptly_or_not_at_all(self):
        """The blocking policy, verified against the kernel: microseconds, never a wait.

        A UDP connect to a literal address is a route-table lookup — this asserts the cost
        class (a generous 50 ms against a measured ~0.1 ms) rather than any address value, so
        it stays true with or without a network, and false for anything that could block.
        """
        start = time.perf_counter()
        answer = probe_route_ip()
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        self.assertTrue(answer is None or isinstance(answer, str))
        self.assertLess(elapsed_ms, 50.0, f"route probe took {elapsed_ms:.1f} ms")

    def test_a_new_identity_value_moves_the_publish_key(self):
        # The boot-with-no-network case: the sweep gains its address later, and the UI must
        # see that change through the same one signal (display_key carries both fields).
        tmp = tempfile.mkdtemp(prefix="nhsd-ip-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = Path(tmp)
        proc = root / "proc"
        write_proc(proc, "stat", STAT_TWO_SAMPLES)
        write_proc(proc, "meminfo", MEMINFO)
        write_proc(proc, "cpuinfo", "model name\t: Late Speedster\n")
        answers = iter([None, None, "172.16.0.5"])
        service = SystemService(
            mock.Mock(), SystemSettings(), proc_root=proc, os_release_path=root / "gone",
            thermal_root=root / "no-thermal",
            ip_probe=lambda: next(answers, None),
        )
        first = service.read_now()
        second = service.read_now()
        self.assertIsNone(first.ip_address)
        self.assertIsNone(second.ip_address)
        self.assertEqual(second.display_key(), second.display_key())
        third = service.read_now()
        self.assertEqual(third.ip_address, "172.16.0.5")
        self.assertNotEqual(third.display_key(), second.display_key(),
                            "a late-resolving identity must publish (§8 change detection)")


class SystemServiceRealProcTest(ServiceHarness):
    """The reader against the machine it runs on — allowed here precisely because it is /proc itself.

    Disk usage is deliberately not part of the synchronous read (§8), so these tests await `refresh()`.
    """

    async def test_host_metrics_are_sane(self):
        service = SystemService(self.owner, SystemSettings())
        first = service.read_now()
        self.assertIsNotNone(first.memory_total)
        self.assertGreater(first.memory_total, 0)
        self.assertIsNotNone(first.uptime_seconds)
        self.assertGreater(first.uptime_seconds, 0)
        self.assertEqual(len(first.load), 3)
        self.assertEqual(first.cores, os.cpu_count())
        self.assertTrue(first.hostname)
        self.assertIsNotNone(first.net_rx_bytes)  # /proc/net/dev is there on this kernel
        self.assertIsNotNone(first.memory_percent)
        self.assertGreaterEqual(first.memory_percent, 0.0)
        self.assertLessEqual(first.memory_percent, 100.0)
        self.assertEqual(first.errors, ())
        # 2026-12-04 fields, on the machine that is allowed to be read: meminfo answers swap on
        # this kernel, and thermal is *always* a tuple — empty is a real state, never a crash.
        self.assertIsInstance(first.swap_total, int)
        self.assertIsInstance(first.thermal, tuple)
        for zone in first.thermal:
            self.assertIsInstance(zone, ThermalZone)
            self.assertTrue(zone.name)
            self.assertTrue(zone.celsius is None or -50.0 < zone.celsius < 200.0)

    async def test_the_new_reads_cost_the_sweep_no_file(self):
        """The per-core and swap numbers read files the sweep had already opened (§8: read less).

        Measured here against the box: the whole extended `read_now` stays well under the cost
        budget the psutil memo recorded for the old snapshot (~0.5 ms at 3 s cadence); 25 ms is a
        generous CI-safe bound whose point is the *class* of cost — microseconds-to-tens, not a
        thread, not a subprocess, not a second reader of anything.
        """
        service = SystemService(self.owner, SystemSettings())
        service.read_now()  # prime, so the delta arithmetic runs too
        start = time.perf_counter()
        iterations = 20
        for _ in range(iterations):
            snapshot = service.read_now()
        elapsed_ms = (time.perf_counter() - start) / iterations * 1000.0
        self.assertIsNotNone(snapshot.memory_total)
        self.assertLess(elapsed_ms, 25.0, f"extended read_now measured {elapsed_ms:.2f} ms")

    async def test_real_disk_usage_matches_the_stdlib(self):
        service = SystemService(self.owner, SystemSettings())
        snapshot = await service.refresh()
        disk = next(item for item in snapshot.disks if item.mount == "/")
        self.assertEqual(disk.total, shutil.disk_usage("/").total)
        self.assertIsNone(disk.error)

    async def test_cpu_percent_computes_on_a_busy_machine(self):
        service = SystemService(self.owner, SystemSettings())
        service.read_now()
        burn = 0
        for index in range(600000):
            burn += index * index
        self.assertGreater(burn, 0)
        second = service.read_now()
        self.assertIsNotNone(second.cpu_percent)
        self.assertGreater(second.cpu_percent, 0.0)
        # The per-core tuple exists whenever the aggregate does (same file, same arithmetic),
        # and this thread burned at least one core.
        self.assertIsNotNone(second.cpu_per_core)
        self.assertGreaterEqual(len(second.cpu_per_core), 1)
        self.assertTrue(any(value is not None and value > 0.0 for value in second.cpu_per_core))

    async def test_the_first_sample_reaches_subscribers(self):
        service = SystemService(self.owner, SystemSettings())
        seen = self.observe(service.system_changed)
        snapshot = await service.refresh()
        await self.settle()
        self.assertIs(service.snapshot, snapshot)
        self.assertTrue(seen, "the first sample must reach the UI")

    async def test_os_release_on_this_machine_is_named(self):
        service = SystemService(self.owner, SystemSettings())
        name = service.read_now().system_name
        self.assertTrue(name)
        self.assertNotIn("\n", name)


if __name__ == "__main__":
    unittest.main()
