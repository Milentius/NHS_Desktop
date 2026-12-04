"""The dashboard app and its no-new-interval / bounded-history gates (§11 P19).

Four rules this file proves rather than asserts visually:

* **composition, not acquisition** — every tile value is read from
  `SystemService`'s cached snapshot and the only update input is the service's
  existing `system_changed` signal; the dashboard owns no timer, worker, poll
  loop or subprocess (§8, §11 P19). The AST guard for that lives in
  `tests/test_architecture.py`; here the *behaviour* is pinned: `workspace.samples`
  and `workspace.ticks` do not move while tiles update (P13's assertion style).
* **diff-before-signal, and diff-before-write** — a tick that changes no shown
  value repaints nothing (P2's control-test style, the service's own
  `display_key` semantics, not an invented comparison), and a change to one
  metric writes one tile, not six (`MetricTile.writes` is per-tile).
* **fixed history, no growth** — a sustained simulated run leaves every
  sparkline at its documented ring-buffer bound and the widget/child counts
  unchanged (§8's structural rule, proven not assumed).
* **geometry** — the dashboard renders at both required terminal-size pairs
  (80×24 / 100×30), clamps to the minimum window size with no negative or
  out-of-bounds geometry (§4), and refuses to mount below the floor where
  `TooSmallScreen` owns the screen instead. `?` stands for any value the
  service has not sampled yet (§6: report, don't hide; never a fabricated 0).

`tests.helpers.ServiceHarness` mounts views into a real screen with a `Signal`
owner (§0 P1 addendum); the live-desktop cases drive `NhsdApp` exactly as the
registry does, so the singleton, taskbar and close paths are the real ones.
Synthetic `/proc` fixtures mean nothing here depends on this box's numbers —
except the disk fixture, deliberately a dead mount so the published key cannot
drift with the machine's filesystem the way §11 P2's own publish test learned.
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.containers import Horizontal
from textual.widgets import Sparkline

from nhsd.app import NhsdApp
from nhsd.apps.dashboard import SPEC
from nhsd.apps.dashboard.view import DashboardView, TILES, tile_value
from nhsd.apps.registry import APPS, spec
from nhsd.services.system import DiskUsage, SystemSnapshot, SystemService
from nhsd.settings import SystemSettings
from nhsd.shell.toosmall import TooSmallScreen
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.metric import MetricSparkline, MetricTile
from tests.helpers import ServiceHarness

STAT_IDLE = "cpu  1000 0 500 8000 200 0 0 0 0 0\n"
STAT_BUSY = "cpu  1100 0 600 8300 200 0 0 0 0 0\n"
MEMINFO = "MemTotal:   8000000 kB\nMemAvailable: 6000000 kB\n"
MEMINFO_TIGHT = "MemTotal:   8000000 kB\nMemAvailable: 1000000 kB\n"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def snapshot(**overrides) -> SystemSnapshot:
    """A fixed, fully populated snapshot — the readers are tested on known numbers."""
    base = dict(
        sampled_at=1_700_000_000.0,
        hostname="sbc",
        system_name="Debian GNU/Linux 13 (trixie)",
        uptime_seconds=90_061.0,  # 1d 1h 1m
        load=(0.10, 0.20, 0.30),
        cores=8,
        cpu_percent=12.5,
        memory_total=8 * 1024**3,
        memory_available=6 * 1024**3,
        memory_percent=25.0,
        disks=(DiskUsage("/", 1000, 400, 600, 40.0),),
        net_rx_bytes=5_000_000,
        net_tx_bytes=2_500_000,
        net_rx_rate=1024.0,
        net_tx_rate=512.0,
    )
    base.update(overrides)
    return SystemSnapshot(**base)


class DashboardHarness(ServiceHarness):
    """A live screen + a synthetic `/proc` service, so no case reads this box."""

    async def show(self, widget):
        await self.app.screen.mount(widget)
        await self.settle()
        return widget

    def service(self, root: Path, *, live_disk: bool = False, **settings) -> SystemService:
        proc = root / "proc"
        _write(proc / "stat", STAT_IDLE)
        _write(proc / "meminfo", MEMINFO)
        _write(proc / "uptime", "90061.00 12345.00\n")
        _write(proc / "net/dev", "lo: 1 0 0 0 0 0 0 0 1 0 0 0 0 0 0 0\n")
        _write(root / "os-release", 'PRETTY_NAME="Test Linux"\n')
        # The dead mount keeps the published key constant for the diff tests (P2's
        # own publish test documents why a tmpdir mount drifts); `live_disk` is for
        # the one case that wants a real, readable filesystem.
        return SystemService(
            self.owner,
            SystemSettings(**settings),
            proc_root=proc,
            os_release_path=root / "os-release",
            thermal_root=root / "no-thermal",  # 2026-12-04: the synthetic box has no zones
            ip_probe=lambda: None,  # pass 2: no real network stack in hermetic tests
            hostname="testhost",
            mounts=(str(root) if live_disk else "/nhsd-not-a-mount",),
        )

    def tiles(self, view):
        """Tiles by source key — DOM order is row-major, `TILES` is not."""
        return {key: view.query_one(f"#dashboard-tile-{key}", MetricTile) for _l, key in TILES}


class TileCompositionTest(unittest.TestCase):
    """The tile set is declarative `(label, source-key)` data over the real schema."""

    def test_the_six_required_metrics_are_declared_in_order(self):
        self.assertEqual(
            [label for label, _key in TILES],
            ["cpu", "load", "mem", "disk", "up", "net"],
        )

    def test_the_tile_set_is_pure_data(self):
        self.assertIsInstance(TILES, tuple)
        for entry in TILES:
            self.assertEqual(len(entry), 2, "each tile is (label, source-key)")
            self.assertTrue(all(isinstance(part, str) and part for part in entry))

    def test_every_source_key_has_a_reader_and_renders_the_real_field(self):
        snap = snapshot()
        self.assertEqual(tile_value("cpu", snap), "12.5%")
        self.assertEqual(tile_value("load", snap), "0.10")
        self.assertEqual(tile_value("memory", snap), "6.0G/8.0G")
        self.assertEqual(tile_value("disk", snap), "/ 40.0%")
        self.assertEqual(tile_value("uptime", snap), "1d 1h 1m")
        self.assertEqual(tile_value("network", snap), "↓1.0K↑512B")

    def test_a_missing_value_is_a_question_mark_not_a_zero(self):
        empty = snapshot(
            cpu_percent=None, load=None, memory_available=None, memory_total=None,
            disks=(), uptime_seconds=None, net_rx_rate=None, net_tx_rate=None,
        )
        for key in ("cpu", "load", "memory", "disk", "uptime", "network"):
            self.assertEqual(tile_value(key, empty), "?", f"{key} fabricated a value")

    def test_an_unreadable_disk_reports_the_kernel_error(self):
        value = tile_value("disk", snapshot(disks=(DiskUsage("/mnt/nfs", 0, 0, 0, 0.0,
                                                              error="Stale file handle"),)))
        self.assertIn("Stale file handle", value)
        self.assertIn("yellow", value)  # coloured *and* worded, the 8-colour convention

    def test_hostile_disk_error_cannot_open_markup(self):
        value = tile_value("disk", snapshot(disks=(DiskUsage("/x", 100, 1, 99, 1.0,
                                                             error="[red]boom"),)))
        # §9 + P2 addendum: `rich.markup.escape()` brackets `[` only (the `]` is
        # left alone), so the assertion states that shape: strip the tile's own
        # yellow marker, and every remaining `[` is a backslashed, inert one.
        self.assertIn("\\[red]boom", value)
        self.assertIn("[yellow]", value)  # the marker itself is intact
        body = value.replace("[yellow]", "").replace("[/yellow]", "")
        self.assertNotIn("[", body.replace("\\[", ""))

    def test_hostile_mount_name_is_escaped_in_the_reading_state(self):
        value = tile_value("disk", snapshot(disks=(DiskUsage("[b]mount", 100, 40, 60, 40.0),)))
        self.assertIn("\\[b]moun", value)  # escaped, and `fit`-truncated like P2's disk rows
        opens = [m.start() for m in re.finditer(r"\[", value) if value[m.start() - 1] != "\\"]
        self.assertEqual(opens, [])

    def test_dashboard_is_registered_as_a_real_app(self):
        self.assertIs(spec("dashboard"), SPEC)
        self.assertIn(SPEC, APPS)
        self.assertEqual(SPEC.id, "dashboard")
        self.assertTrue(SPEC.singleton)


class DashboardViewTest(DashboardHarness):
    async def test_renders_from_the_cached_snapshot_before_any_signal(self):
        """Initial rendering rides the cache: a sample taken *before* mount shows at mount."""
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            service = self.service(Path(tmp), live_disk=True)
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
            view = await self.show(DashboardView(service))
            tiles = self.tiles(view)
            # cpu needs a *previous* sample and net needs a delta to divide by —
            # both are `?` on the first tick by §5's semantics, not by omission.
            for key, tile in tiles.items():
                if key in ("cpu", "network"):
                    self.assertEqual(tile.value, "?", f"{key} fabricated a derived value")
                else:
                    self.assertNotEqual(tile.value, "?", f"{key} stayed a question mark")
                    self.assertNotEqual(tile.value, "")
            self.assertEqual(tiles["load"].value, "1.00")
            self.assertTrue(tiles["disk"].value.endswith("%"))

    async def test_a_signal_during_the_mount_turn_lands_safely(self):
        """A publish while the view's own mount turn is still settling must not crash."""
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            service = self.service(Path(tmp))
            view = DashboardView(service)
            await self.app.screen.mount(view)
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()  # delivered while the mount is still processing
                await self.settle()
            self.assertEqual(self.tiles(view)["load"].value, "1.00")

    async def test_updates_arrive_only_through_the_existing_signal(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            root = Path(tmp)
            service = self.service(root)
            view = await self.show(DashboardView(service))
            self.assertEqual(view.paints, 0, "compose renders once; paints counts signal writes")
            seen = self.observe(service.system_changed)
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
            self.assertGreater(view.paints, 0, "a real sample must reach the tiles")
            self.assertTrue(seen, "the update must have come from the existing signal")
            self.assertEqual(self.tiles(view)["disk"].writes, 1)  # error string arrives once

    async def test_an_unchanged_sample_repaints_nothing(self):
        """§8 / P2's control test on the dashboard's real change semantics.

        The comparison policy is the service's own `display_key` — the project's
        definition of a *meaningful* change — so once every derived value has a
        real number (CPU delta, network rates), further identical ticks publish
        nothing and the tiles are never even asked.
        """
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            root = Path(tmp)
            service = self.service(root)
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                # Tick 1 primes totals; tick 2 is the last that genuinely changes
                # shown values (the network rates become computable, §5), so the
                # service publishes; from tick 3 on the displayed key is frozen.
                await service.refresh()
                await self.settle()
                await service.refresh()
                await self.settle()
                before_paints = view.paints
                before_writes = sum(tile.writes for tile in view.query(MetricTile))
                spark_writes = view.query_one(MetricSparkline).writes
                deliveries = self.observe(service.system_changed)
                for _ in range(4):
                    await service.refresh()
                    await self.settle()
            self.assertEqual(deliveries, [], "the service re-published an unchanged sample")
            self.assertEqual(view.paints, before_paints, "an unchanged tick repainted the dashboard")
            self.assertEqual(
                sum(tile.writes for tile in view.query(MetricTile)), before_writes,
                "an unchanged tick wrote a tile anyway",
            )
            self.assertEqual(view.query_one(MetricSparkline).writes, spark_writes)

    async def test_a_republished_unchanged_snapshot_writes_no_tile(self):
        """The view-level half of the control: even a redundant delivery costs zero writes."""
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            service = self.service(Path(tmp))
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
                snapshot_now = service.snapshot
                before = sum(tile.writes for tile in view.query(MetricTile))
                paints_before = view.paints
                view.refresh_view(snapshot_now)  # deliver the identical sample by hand
                view.refresh_view(snapshot_now)
            self.assertEqual(sum(tile.writes for tile in view.query(MetricTile)), before)
            self.assertEqual(view.paints, paints_before)

    async def test_one_changed_metric_writes_one_tile_not_six(self):
        """§8 diff-before-write at tile granularity, asserted per tile."""
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            root = Path(tmp)
            service = self.service(root)
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
                await service.refresh()
                await self.settle()
                tiles = self.tiles(view)
                writes_before = {key: tile.writes for key, tile in tiles.items()}
                spark_writes = view.query_one(MetricSparkline).writes
                _write(root / "proc" / "meminfo", MEMINFO_TIGHT)
                await service.refresh()
                await self.settle()
            self.assertEqual(tiles["memory"].writes, writes_before["memory"] + 1)
            for key in ("cpu", "load", "disk", "uptime", "network"):
                self.assertEqual(tiles[key].writes, writes_before[key], f"{key} repainted unneeded")
            self.assertEqual(view.query_one(MetricSparkline).writes, spark_writes)
            # three painted deliveries: first sample, rates appearing, memory moving
            self.assertEqual(view.paints, 3)
            self.assertIn("976.6M", tiles["memory"].value)  # 1000000 kB, human-bytes wording

    async def test_the_sparkline_shows_the_only_history_the_service_keeps(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            service = self.service(Path(tmp), history_samples=4)
            service.cpu_history.extend([1.0, 2.0, 3.0])
            view = await self.show(DashboardView(service))
            self.assertEqual(list(view.query_one(MetricSparkline).history), [1.0, 2.0, 3.0])
            self.assertEqual(list(view.query_one("#dashboard-spark", Sparkline).data), [1.0, 2.0, 3.0])

    async def test_missing_proc_files_degrade_to_questions_not_crashes(self):
        """A service whose `/proc` is unreadable still renders every tile as `?` (§6)."""
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            root = Path(tmp)
            empty = root / "nothing"
            empty.mkdir()
            _write(root / "os-release", 'PRETTY_NAME="Test Linux"\n')
            service = SystemService(
                self.owner, SystemSettings(history_samples=4), proc_root=empty,
                os_release_path=root / "os-release", hostname="testhost",
                mounts=("/nhsd-not-a-mount",),
            )
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
                await service.refresh()  # no deltas are computable either
                await self.settle()
            tiles = self.tiles(view)
            for key in ("cpu", "memory", "uptime", "network"):
                self.assertEqual(tiles[key].value, "?", f"{key} invented a number")
            # the mount error and the (real) loadavg fallback still *say* something
            self.assertNotEqual(tiles["disk"].value, "")

    async def test_a_sample_after_unmount_does_not_resurrect_the_view(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            service = self.service(Path(tmp))
            view = await self.show(DashboardView(service))
            await view.remove()
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
                await service.refresh()
                await self.settle()
            self.assertEqual(view.paints, 0, "the subscription should be gone with the widget")

    async def test_the_dashboard_owns_no_timer_of_its_own(self):
        """§8/§11 P19: the view must not grow a tick, even after updates.

        `MessagePump._timers` is read the way P13/P5 read Textual internals: no
        public "what does this node own" accessor exists in 8.2.8, and the claim
        under test is exactly that the dashboard owns nothing periodic.
        """
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            service = self.service(Path(tmp))
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                for _ in range(5):
                    await service.refresh()
                    await self.settle()
            self.assertEqual(len(view._timers), 0, "DashboardView created a timer (§8 ban)")


class DashboardLongRunTest(DashboardHarness):
    """§8's structural rule proven, not assumed: fixed buffers, no growth, no leaked subs."""

    async def test_history_and_widget_counts_stay_bounded_over_a_long_run(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            root = Path(tmp)
            service = self.service(root, history_samples=5)
            view = await self.show(DashboardView(service))
            self.assertEqual(service.cpu_history.maxlen, 5, "the ring bound must match config")
            spark = view.query_one(MetricSparkline)
            tiles_before = len(list(view.query(MetricTile)))
            rows_before = len(list(view.query(Horizontal)))
            children_before = len(list(view.children))
            subscriptions_before = len(service.system_changed._subscriptions)
            callbacks_before = sum(
                len(handlers) for handlers in service.system_changed._subscriptions.values()
            )
            # P12's soak family measured fds/threads as the leak detector that
            # *precedes* RSS: nothing periodic may start, so nothing may hold a
            # fresh fd or spawn a thread per tick. The baseline is taken after
            # one priming refresh because `asyncio.to_thread` spawns its shared
            # executor thread exactly once — a constant, not a per-tick cost.
            import os as _os
            import threading

            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
            fds_before = len(_os.listdir("/proc/self/fd"))
            threads_before = len(threading.enumerate())
            cycles = 150
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                for step in range(cycles):
                    # Alternate the CPU stat so the service publishes every tick:
                    # a sustained *changing* run is what must not grow anything.
                    _write(root / "proc" / "stat", STAT_BUSY if step % 2 else STAT_IDLE)
                    await service.refresh()
                    if step % 10 == 0:
                        await self.settle()
                    self.assertLessEqual(
                        len(service.cpu_history), 5, "sparkline history grew past its bound (§8)"
                    )
                    self.assertEqual(service.cpu_history.maxlen, 5)
                    self.assertLessEqual(len(spark.history), 5)
                    self.assertEqual(len(list(view.query(MetricTile))), tiles_before)
                    self.assertEqual(len(list(view.query(Horizontal))), rows_before)
                    self.assertEqual(len(list(view.children)), children_before)
                await self.settle()
            self.assertEqual(len(service.system_changed._subscriptions), subscriptions_before,
                             "updates accumulated duplicate subscriber nodes")
            self.assertEqual(
                sum(len(handlers) for handlers in service.system_changed._subscriptions.values()),
                callbacks_before, "updates accumulated duplicate callbacks",
            )
            self.assertEqual(len(view._timers), 0, "the long run grew a timer")
            self.assertEqual(len(threading.enumerate()), threads_before,
                             "the run accumulated threads (a poll loop spawning workers?)")
            self.assertLessEqual(len(_os.listdir("/proc/self/fd")), fds_before + 2,
                                 "the run leaked file descriptors (P12's soak metric)")
            # The shown history settles at exactly the configured bound, forever.
            self.assertEqual(len(spark.history), 5)
            self.assertLessEqual(spark.writes, 6, "the sparkline rewrote on every identical tick")

    async def test_close_and_reopen_leaks_no_subscription_or_timer(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-dash-") as tmp:
            service = self.service(Path(tmp))
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
            await view.remove()
            await self.settle()
            self.assertEqual(len(service.system_changed._subscriptions), 0,
                             "a closed dashboard left a subscription behind")
            reopened = await self.show(DashboardView(service))
            self.assertEqual(len(service.system_changed._subscriptions), 1)
            self.assertIsNot(reopened, view, "reopen must build a fresh view, not revive the old")
            self.assertEqual(len(reopened._timers), 0)
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
            self.assertGreater(reopened.paints, 0, "the reopened view must be live")


class DashboardDesktopTest(unittest.IsolatedAsyncioTestCase):
    """Geometry + live-desktop lifecycle at both required terminal-size pairs (§4)."""

    size = (80, 24)

    async def asyncSetUp(self) -> None:
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        self.addAsyncCleanup(self._close)
        await self.pilot.pause()

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    async def _open(self):
        window = await self.app.screen.context.open_app("dashboard")
        await self.pilot.pause()
        return window.record

    async def test_opens_in_a_window_with_valid_geometry(self):
        record = await self._open()
        self.assertEqual(record.title, "Dashboard")
        self.assertIsInstance(record.content, DashboardView)
        area_cols, area_rows = self.app.screen.window_manager.area
        self.assertGreaterEqual(record.x, 0)
        self.assertGreaterEqual(record.y, 0)
        self.assertLessEqual(record.x + record.cols, area_cols)
        self.assertLessEqual(record.y + record.rows, area_rows)
        self.assertGreaterEqual(record.cols, record.min_cols)
        self.assertGreaterEqual(record.rows, record.min_rows)

    async def test_all_six_tiles_and_the_sparkline_mount_at_this_size(self):
        record = await self._open()
        view = record.content
        tiles = self.tiles_of(view)
        self.assertEqual(len(tiles), len(TILES))
        for tile in tiles:
            self.assertTrue(tile.is_mounted)
        self.assertTrue(view.query_one(MetricSparkline).is_mounted)

    def tiles_of(self, view):
        return list(view.query(MetricTile))

    async def test_values_flow_from_the_desktops_own_service(self):
        """The real `SystemService` (this box's `/proc`) drives real tile text."""
        record = await self._open()
        view = record.content
        await self.app.screen.system.refresh()
        await self.pilot.pause()
        await self.app.screen.system.refresh()  # two samples: rates become computable
        await self.pilot.pause()
        tiles = {tile.id: tile for tile in self.tiles_of(view)}
        # /proc fields the kernel always answers on this box (the P2 real-proc test
        # asserts the same set): mem/up/load/disk are populated by the second tick.
        self.assertNotEqual(tiles["dashboard-tile-memory"].value, "?")
        self.assertNotEqual(tiles["dashboard-tile-uptime"].value, "?")
        self.assertNotEqual(tiles["dashboard-tile-load"].value, "?")
        self.assertTrue(tiles["dashboard-tile-disk"].value.endswith("%"))

    async def test_clamps_to_the_minimum_window_without_negative_size(self):
        record = await self._open()
        self.app.screen.window_manager.apply_desired(record, 0, 0, 5, 3)
        await self.pilot.pause()
        self.assertEqual((record.cols, record.rows), (record.min_cols, record.min_rows))
        self.assertGreater(record.cols, 2)  # border cols — content width is positive
        self.assertGreater(record.rows, 3)  # chrome rows — content height is positive
        # and it still paints and updates at the floor size, without error
        await self.app.screen.system.refresh()
        await self.pilot.pause()
        self.assertEqual(len(self.tiles_of(record.content)), len(TILES))

    async def test_shrinking_the_terminal_re_clamps_everything_inside(self):
        """§4: a Resize re-clamps the set — shrink rather than orphan.

        At 80×24 the "shrunk" target is the floor itself (the too-small state is
        the next test's pair); at 100×30 the terminal really shrinks to 85×27 and
        the window must come back inside the area, never orphaned off-screen.
        """
        from textual.events import Resize
        from textual.geometry import Size

        record = await self._open()
        self.app.screen.window_manager.apply_desired(
            record, 0, 0, self.size[0] + 40, self.size[1] + 10
        )
        await self.pilot.pause()
        target = (max(80, self.size[0] - 15), max(24, self.size[1] - 3))
        self.app.post_message(Resize.from_dimensions(Size(*target), None))
        await self.pilot.pause()
        area_cols, area_rows = self.app.screen.window_manager.area
        self.assertLessEqual(record.cols, area_cols)
        self.assertLessEqual(record.rows, area_rows)
        self.assertLessEqual(record.x + record.cols, area_cols)
        self.assertLessEqual(record.y + record.rows, area_rows)
        self.assertGreaterEqual(record.x, 0)
        self.assertGreaterEqual(record.y, 0)

    async def test_a_signal_after_close_does_not_resurrect_the_window(self):
        record = await self._open()
        view = record.content
        self.app.screen.close_window(record)
        await self.pilot.pause()
        before = view.paints
        with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
            await self.app.screen.system.refresh()
            await self.pilot.pause()
        self.assertEqual(view.paints, before, "a closed dashboard must not be written to")

    async def test_the_dashboard_adds_no_tick_to_the_desktop(self):
        """§8 / §11 P19 gate 2, behavioural half: opening it changes nothing periodic.

        The workspace owns exactly two intervals (clock + system sweep — P13's
        pin, re-asserted statically in `test_architecture`). Both are *paused*
        for the measurement, so `samples`/`ticks` cannot move on wall-clock time
        and the assertion is deterministic even on a slow suite box (P13's
        control, hardened). Driving a dozen signal updates through the open
        dashboard must then leave the timer set identical, move no counter, and
        still paint the view — proof that tiles update *only* through the
        existing signal route.
        """
        workspace = self.app.screen
        self.assertIsInstance(workspace, WorkspaceScreen)
        # The two shipped nhsd intervals are present; Textual also owns its own
        # per-screen repaint timer (`screen_update`), which is the framework's,
        # not the desktop's — the guard below is that the *set* never grows.
        names = {timer.name for timer in workspace._timers}
        self.assertLessEqual({"nhsd-clock", "nhsd-system"}, names)
        for timer in (workspace._clock, workspace._sweep):
            timer.pause()
        record = await self._open()
        view = record.content
        samples_before = workspace.samples
        ticks_before = workspace.ticks
        with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
            for _ in range(12):
                await workspace.system.refresh()
                await self.pilot.pause()
        # No NEW timer names may appear while the dashboard runs. (`_timers` is a
        # WeakSet, so one-shots can legitimately vanish; only growth offends.)
        grew = {timer.name for timer in workspace._timers} - names
        self.assertEqual(grew, set(), f"a new interval appeared with the dashboard open: {grew}")
        self.assertEqual(len(view._timers), 0, "the dashboard view owns a timer")
        self.assertEqual(workspace.samples, samples_before,
                         "tile updates were counted as extra desktop samples (a second poll loop?)")
        self.assertEqual(workspace.ticks, ticks_before)
        self.assertGreater(view.paints, 0, "control: the updates did reach the view at all")

    async def test_the_dashboard_is_a_singleton_reopened_not_stacked(self):
        first = await self._open()
        again = await self.app.screen.context.open_app("dashboard")
        await self.pilot.pause()
        self.assertIs(again.record, first, "a second Dashboard window was stacked on a singleton")

    async def test_opening_from_the_palette_is_the_same_registry_door(self):
        """§3's two-place rule, used: a registry line alone made it palette-visible."""
        from textual.command import CommandPalette
        from textual.widgets import OptionList

        from tests.helpers import wait_until

        await self.pilot.press("ctrl+p")
        await self.pilot.pause()
        palette = self.app.screen
        self.assertIsInstance(palette, CommandPalette)
        listing = palette.query_one(OptionList)
        found = await wait_until(
            lambda: any(
                "Dashboard" in str(listing.get_option_at_index(i).prompt)
                for i in range(listing.option_count)
            ),
            self.pilot,
        )
        self.assertTrue(found, "the registry line did not reach the palette")


class DashboardSecondSizePairTest(DashboardDesktopTest):
    """Every live-desktop case re-runs at the second required pair (100×30)."""

    size = (100, 30)


class DashboardFloorPairTest(unittest.IsolatedAsyncioTestCase):
    """The standard floor pair: 80×24 renders, 79×23 refuses (§4, P13's convention)."""

    async def test_below_the_floor_nothing_that_owns_a_surface_mounts(self):
        app = NhsdApp()
        async with app.run_test(size=(79, 23)) as pilot:
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)
            from textual.geometry import Size
            from textual.events import Resize

            app.post_message(Resize.from_dimensions(Size(80, 24), None))
            await pilot.pause()
            self.assertIsInstance(app.screen, WorkspaceScreen)
            window = await app.screen.context.open_app("dashboard")
            await pilot.pause()
            self.assertEqual(window.record.title, "Dashboard")
            self.assertEqual(len(list(window.record.content.query(MetricTile))), len(TILES))


if __name__ == "__main__":
    unittest.main()
