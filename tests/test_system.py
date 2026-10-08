"""`/proc` parsing and the system service (§5, §8, §11 P2 gate).

The parsers are pure: a truncated or nonsense `/proc` file is a string in a test, not a monkeypatch.
The service is tested against a synthetic proc root, and once against the machine it is running on.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nhsd.services.system import (
    CpuTimes,
    DiskUsage,
    SystemService,
    cpu_percent,
    memory_summary,
    network_totals,
    os_release_name,
    parse_loadavg,
    parse_meminfo,
    parse_net_dev,
    parse_os_release,
    parse_stat,
    parse_uptime,
    rate_since,
)
from nhsd.settings import SystemSettings
from tests.helpers import ServiceHarness

STAT_TWO_SAMPLES = (
    "cpu  1000 0 500 8000 200 0 0 0 0 0\n"
    "cpu0 250 0 125 2000 50 0 0 0 0 0\n"
    "intr 12345\n"
    "ctxt 99\n"
)
STAT_BUSIER = "cpu  1100 0 600 8300 200 0 0 0 0 0\ncpu0 250 0 125 2000 50 0 0 0 0 0\n"
MEMINFO = (
    "MemTotal:       7943552 kB\n"
    "MemFree:         250000 kB\n"
    "MemAvailable:   6500000 kB\n"
    "Buffers:          12345 kB\n"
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
            mounts=("/definitely/not/a/mount",),
        )
        snapshot = await service.refresh()
        self.assertEqual(len(snapshot.disks), 1)
        self.assertIsNotNone(snapshot.disks[0].error)

    async def test_slow_disk_check_is_abandoned_with_a_timeout(self):
        settings = SystemSettings(disk_timeout_seconds=0.05, disk_seconds=0.0)
        service = SystemService(
            self.owner, settings, proc_root=self.proc, os_release_path=self.os_release,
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

    async def test_history_is_bounded(self):
        settings = SystemSettings(history_samples=3)
        service = SystemService(
            self.owner, settings, proc_root=self.proc, os_release_path=self.os_release,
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
            os_release_path=self.os_release,
        )
        self.assertEqual(service.cpu_history.maxlen, 2)


class SystemSettingsBoundsTest(unittest.TestCase):
    def test_zero_history_is_raised_to_the_minimum(self):
        service = SystemService(mock.Mock(), SystemSettings(history_samples=0))
        self.assertGreaterEqual(service.cpu_history.maxlen, 2)

    def test_history_size_follows_config(self):
        service = SystemService(mock.Mock(), SystemSettings(history_samples=12))
        self.assertEqual(service.cpu_history.maxlen, 12)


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
