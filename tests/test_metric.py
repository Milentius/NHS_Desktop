"""`widgets/metric.py` — the reusable metric presentation (§11 P19).

The rules this file turns into assertions:

* the widget is *presentation*: it takes values and histories in, and never
  owns a service, timer, subprocess or poll loop (§8, §11 P19);
* it diffs before it writes: a `set_history` / `set_value` carrying no visible
  change costs zero DOM touches (P2's control-test style, §8's byte rule);
* what it shows stays the size it was given — the bound lives in the caller's
  fixed-maxlen deque (`system.history_samples`), and the widget provably does
  not add to it (the "bounded memory" claim is measured, not inferred from the
  words "ring buffer");
* the moved formatters print exactly P2's words (`format_metrics` in
  `apps/system` renders through them, and its tests run unmodified — that is
  gate 1 of this phase).

`tests/helpers.ServiceHarness` gives a mounted DOMNode and a loop, because a
`Signal` owner must exist for the integration case that drives a real
`SystemService` through the widget.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.widgets import Sparkline

from nhsd.apps.system.view import SystemView
from nhsd.services.system import SystemService
from nhsd.settings import SystemSettings
from nhsd.widgets.metric import (
    MetricSparkline,
    MetricTile,
    format_load,
    format_rate,
    format_uptime,
)
from tests.helpers import ServiceHarness

STAT_IDLE = "cpu  1000 0 500 8000 200 0 0 0 0 0\n"
STAT_BUSY = "cpu  1100 0 600 8300 200 0 0 0 0 0\n"


class FormatTest(unittest.TestCase):
    """The moved formatters print exactly the strings P2's view printed (§19 gate 1)."""

    def test_load_triple_and_missing(self):
        snapshot = mock.Mock(load=(0.1, 0.2, 0.3))
        self.assertEqual(format_load(snapshot), "0.10  0.20  0.30")
        self.assertEqual(format_load(mock.Mock(load=None)), "?  ?  ?")

    def test_rate_shapes(self):
        self.assertEqual(format_rate(1024.0), "1.0K/s")
        self.assertEqual(format_rate(512.0), "512B/s")
        self.assertEqual(format_rate(None), "?")

    def test_uptime_shapes(self):
        self.assertEqual(format_uptime(90_061.0), "1d 1h 1m")
        self.assertEqual(format_uptime(3_660.0), "1h 1m")
        self.assertEqual(format_uptime(59.9), "0m")
        self.assertEqual(format_uptime(None), "?")


class WidgetHarness(ServiceHarness):
    """Mounts a widget into a live screen (`Signal` owner + message loop, §0 P1)."""

    async def show(self, widget):
        await self.app.screen.mount(widget)
        await self.settle()
        return widget

    def proc_service(self, root: Path, **settings) -> SystemService:
        """A `SystemService` on synthetic `/proc` files — nothing here reads the host."""
        proc = root / "proc"
        for name, text in (
            ("stat", STAT_IDLE),
            ("meminfo", "MemTotal:   8000000 kB\nMemAvailable: 6000000 kB\n"),
            ("uptime", "90061.00 12345.00\n"),
            ("net/dev", "lo: 1 0 0 0 0 0 0 0 1 0 0 0 0 0 0 0\n"),
        ):
            target = proc / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        release = root / "os-release"
        release.write_text('PRETTY_NAME="Test Linux"\n', encoding="utf-8")
        return SystemService(
            self.owner,
            SystemSettings(**settings),
            proc_root=proc,
            os_release_path=release,
            thermal_root=root / "no-thermal",  # 2026-12-04: the synthetic box has no zones
            ip_probe=lambda: None,  # pass 2: no real network stack in hermetic tests
            hostname="testhost",
        )


class MetricSparklineTest(WidgetHarness):
    async def test_history_arrives_through_the_constructor(self):
        widget = await self.show(MetricSparkline([1.0, 2.0, 3.0], sparkline_id="probe-spark"))
        spark = widget.query_one("#probe-spark", Sparkline)
        self.assertEqual(list(spark.data), [1.0, 2.0, 3.0])
        # P2's convention travels with the widget: the summary is max.
        self.assertIs(spark.summary_function, max)

    async def test_set_history_writes_only_when_a_value_moves(self):
        widget = await self.show(MetricSparkline([1.0, 2.0, 3.0], sparkline_id="probe-spark"))
        spark = widget.query_one("#probe-spark", Sparkline)
        before = spark.data
        self.assertFalse(widget.set_history([1.0, 2.0, 3.0]), "equal history must not write")
        self.assertIs(spark.data, before, "an equal set_history replaced the data object anyway")
        self.assertEqual(widget.writes, 0)
        self.assertTrue(widget.set_history([1.0, 2.0, 4.0]))
        self.assertEqual(widget.writes, 1)
        self.assertEqual(list(spark.data), [1.0, 2.0, 4.0])

    async def test_shown_history_never_grows_past_what_the_caller_gave(self):
        """The widget stores one copy of the *bounded sequence it is handed*.

        400 updates of a fixed-length window: the retained list stays exactly
        that length — memory is constant in the number of updates (§8).
        """
        widget = await self.show(MetricSparkline([], sparkline_id="probe-spark"))
        window = [1.0, 2.0, 3.0, 4.0]
        for index in range(400):
            widget.set_history([float((index + value) % 7) for value in window])
        self.assertEqual(len(widget.history), 4)
        spark = widget.query_one("#probe-spark", Sparkline)
        self.assertEqual(len(list(spark.data)), 4)

    async def test_the_widget_holds_no_timer_of_its_own(self):
        """§11 P19: the widget must not create its own tick, even accidentally."""
        widget = await self.show(MetricSparkline([1.0], sparkline_id="probe-spark"))
        widget.set_history([2.0])
        # MessagePump._timers is read here exactly the way P13/P5 read Textual
        # internals: no public accessor exists in 8.2.8 for "what does this node
        # own", and the claim under test is precisely "this widget owns nothing".
        self.assertEqual(len(widget._timers), 0, "a MetricSparkline grew a timer")


class MetricTileTest(WidgetHarness):
    async def test_label_and_value_render_as_one_line(self):
        tile = await self.show(MetricTile("cpu", "12.5%", id="probe-tile"))
        self.assertEqual(tile.line, "cpu 12.5%")
        self.assertEqual(tile.value, "12.5%")
        self.assertEqual(str(tile.content), "cpu 12.5%")

    async def test_an_unpopulated_tile_shows_its_label_alone(self):
        tile = await self.show(MetricTile("net", id="probe-tile"))
        self.assertEqual(tile.line, "net")
        self.assertEqual(tile.writes, 0)

    async def test_set_value_diffs_before_writing(self):
        tile = await self.show(MetricTile("cpu", "?", id="probe-tile"))
        self.assertFalse(tile.set_value("?"))
        self.assertEqual(tile.writes, 0)
        self.assertTrue(tile.set_value("12.5%"))
        self.assertEqual(tile.writes, 1)
        self.assertEqual(str(tile.content), "cpu 12.5%")
        self.assertFalse(tile.set_value("12.5%"))
        self.assertEqual(tile.writes, 1)

    async def test_markup_carrying_values_stay_data_when_the_app_escaped_them(self):
        """§9: the composing app escapes untrusted substrings; the tile keeps the
        convention visible — an escaped bracket is what reaches the screen."""
        tile = await self.show(MetricTile("disk", id="probe-tile"))
        tile.set_value(r"\[b]mnt/nfs\[/b] Stale file handle")
        self.assertIn("\\[b]", str(tile.content))


class SystemAppIntegrationTest(WidgetHarness):
    """`apps/system` really renders through `MetricSparkline` now (gate: 2 consumers)."""

    async def test_the_system_view_composes_the_shared_sparkline(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-metric-") as tmp:
            service = self.proc_service(Path(tmp))
            service.cpu_history.extend([1.0, 2.0, 3.0])
            view = await self.show(SystemView(service))
            sparkline = view.query_one(MetricSparkline)
            spark = view.query_one("#system-spark", Sparkline)
            self.assertEqual(list(spark.data), [1.0, 2.0, 3.0])
            self.assertIs(spark.parent, sparkline, "the id survives; the Sparkline lives inside the shared widget")

    async def test_signal_updates_land_in_the_shared_sparkline(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-metric-") as tmp:
            root = Path(tmp)
            service = self.proc_service(root)
            view = await self.show(SystemView(service))
            sparkline = view.query_one(MetricSparkline)
            with mock.patch("os.getloadavg", return_value=(0.0, 0.0, 0.0)):
                await service.refresh()  # primes the CPU delta (no percent yet)
                await self.settle()
                (root / "proc" / "stat").write_text(STAT_BUSY, encoding="utf-8")
                await service.refresh()  # now there is a delta: one real sample
                await self.settle()
            self.assertGreaterEqual(sparkline.writes, 1)
            self.assertEqual(list(view.query_one("#system-spark", Sparkline).data), list(service.history))


class WidgetDoesNotAcquireDataTest(unittest.TestCase):
    """Structural: a snapshot the widgets never ask for (§11 P19's input contract)."""

    def test_the_module_never_names_a_service_at_runtime(self):
        import ast

        from tests.helpers import PROJECT_ROOT

        source = (PROJECT_ROOT / "nhsd" / "widgets" / "metric.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        runtime = set()
        for node in tree.body:  # module top level only: `if TYPE_CHECKING` is not runtime
            if isinstance(node, ast.Import):
                runtime.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                runtime.add(node.module)
        banned = [name for name in runtime if name.startswith(("nhsd.services", "nhsd.shell", "nhsd.apps"))]
        self.assertEqual(banned, [], "presentation reached up into the desktop")
        for name in runtime:
            self.assertTrue(
                name in {"__future__", "typing"}
                or name.startswith(("textual", "rich", "nhsd.util")),
                f"unexpected import {name!r} in the widget file",
            )


if __name__ == "__main__":
    unittest.main()
