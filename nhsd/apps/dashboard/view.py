"""The dashboard view — the composed metric tiles (§11 P19).

Every tile reads what `SystemService` has already sampled; this view never
touches `/proc`, never launches, never schedules a tick (§1: services own the
outside world, §8: consumers react to signals). Its whole update input is the
service's existing `system_changed` signal, plus the cached snapshot it renders
from at compose time — the identical lifecycle `apps/system` uses (subscribe on
mount, unsubscribe on unmount), because P19's acceptance is a second *consumer*
of the same data, not a second *producer*.

The tiles are declarative: `TILES` is a compiled-in tuple of `(label, source-key)`
entries and `_READERS` maps each key to a pure function of the cached snapshot.
There is no scripting surface, no widget-plugin API, no entry-point discovery —
§1 rejects the framework-creep alternatives and §13 keeps plugins parked. Adding
a tile is one tuple entry plus one reader, both in this file, and nothing else.

Data availability, from the actual schema (`SystemSnapshot`): `cpu` reads
`cpu_percent`, `load` the first (1-minute) entry of the `load` triple — the
tile cell is ~15 columns at the minimum window width — `memory`
`memory_available`/`memory_total`, `disk` the first cached mount of `disks`,
`uptime` `uptime_seconds`, `network` `net_rx_rate`/`net_tx_rate`. Only CPU has a history
the service retains (`cpu_history`, a fixed-maxlen deque), so the sparkline
belongs to the CPU tile — no metric invents a history it was never given, and a
value the service does not sample prints `?`, never a fabricated zero.

Presentation is the shared widget set (`widgets.metric`): `MetricTile` for each
labelled value, `MetricSparkline` for the CPU trend. Each widget diffs before it
writes, so a delivery that carried no visible change repaints nothing and costs
zero DOM touches (§8's byte discipline, P2's control-test style).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Optional

from rich.markup import escape
from textual.containers import Horizontal, Vertical

from nhsd.services.system import SystemSnapshot
from nhsd.util.i18n import _
from nhsd.util.text import fit, human_bytes, strip_control
from nhsd.widgets.metric import MetricSparkline, MetricTile, format_uptime

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.services.system import SystemService

#: The tile set: `(label, source-key)` in display order, filled into two columns
#: (left: cpu, load, mem — right: disk, up, net). This tuple *is* the dashboard's
#: definition — compiled-in data, not a scripting surface (§11 P19). §11 P21: the
#: first element is the displayed tile label (marked); the second is the internal
#: source-key that maps into `_READERS` and must stay exactly as spelled.
TILES: tuple[tuple[str, str], ...] = (
    (_("cpu"), "cpu"),
    (_("load"), "load"),
    (_("mem"), "memory"),
    (_("disk"), "disk"),
    (_("up"), "uptime"),
    (_("net"), "network"),
)

#: Which tiles pair into each row: TILES fills the grid column-first, so the
#: declared order cpu/load/mem/disk/up/net reads left-to-right as cpu│disk,
#: load│up, mem│net. The window's minimum is 32 cols (§14), so each cell is
#: ~15: the readers keep values to that for ordinary numbers, `fit()` marks a
#: long mount name, and anything still longer *clips* inside the height-1 tile
#: — clipped, never reflowed, which is what keeps the row layout valid (§4).
TILE_ROWS: tuple[tuple[int, int], ...] = ((0, 3), (1, 4), (2, 5))


def _cpu_value(snapshot: SystemSnapshot) -> str:
    return "?" if snapshot.cpu_percent is None else f"{snapshot.cpu_percent:4.1f}%"


def _load_value(snapshot: SystemSnapshot) -> str:
    if snapshot.load is None:
        return "?"
    # The 1-minute average carries the tile: the triple needs 20 columns and the
    # full wording lives in the System app. Same field, rounded the same way the
    # service's `display_key` rounds it (two decimals).
    return f"{snapshot.load[0]:.2f}"


def _memory_value(snapshot: SystemSnapshot) -> str:
    if snapshot.memory_available is None or snapshot.memory_total is None:
        return "?"
    return f"{human_bytes(snapshot.memory_available)}/{human_bytes(snapshot.memory_total)}"


def _disk_value(snapshot: SystemSnapshot) -> str:
    """The first cached mount's usage — the service's default mount list is `/` only.

    A configured multi-mount list folds to the first entry here (every mount is
    listed by the System app); the mount name is `fit()`-truncated like
    `format_metrics` truncates its own disk rows. An unreadable mount reports
    the kernel's error word, escaped and coloured, the way `format_metrics`
    does (§9).
    """
    if not snapshot.disks:
        return "?"
    disk = snapshot.disks[0]
    if disk.error:
        return f"[yellow]{escape(strip_control(disk.error))}[/yellow]"
    return f"{escape(fit(disk.mount, 8))} {disk.percent:4.1f}%"


def _uptime_value(snapshot: SystemSnapshot) -> str:
    return format_uptime(snapshot.uptime_seconds)


def _network_value(snapshot: SystemSnapshot) -> str:
    """Down and up byte *rates* — counters are totals, not a tile's trend (§8).

    The arrows separate the two halves (the tile cell is ~15 columns at the
    minimum window width, so there is no room for `down`/`up` words; the full
    wording is the System app's net line). The first sample has no delta to
    divide by, so the rates read `?` until the second one exists — a shown
    state, never a skipped row (§6: report, don't hide).
    """
    if snapshot.net_rx_rate is None and snapshot.net_tx_rate is None:
        return "?"
    return f"↓{_short_rate(snapshot.net_rx_rate)}↑{_short_rate(snapshot.net_tx_rate)}"


def _short_rate(bytes_per_second: Optional[float]) -> str:
    if bytes_per_second is None:
        return "?"
    return human_bytes(bytes_per_second)


#: source-key → reader: a pure `(SystemSnapshot) -> value text`. A missing value
#: is `?`, never a fabricated zero (§11 P2 convention, preserved through P19).
_READERS: dict[str, Callable[[SystemSnapshot], str]] = {
    "cpu": _cpu_value,
    "load": _load_value,
    "memory": _memory_value,
    "disk": _disk_value,
    "uptime": _uptime_value,
    "network": _network_value,
}


def tile_value(key: str, snapshot: Optional[SystemSnapshot]) -> str:
    """The value one `(label, source-key)` tile shows for one cached snapshot.

    Module-level and pure (`snapshot in, text out`), so the source-key mapping is
    testable without a mounted widget — the same reason `format_metrics` stayed a
    free function (§11 P2). `None` snapshot is the documented "no sample yet"
    state: every tile reads `?`, never a fabricated zero (§6: report, don't hide).
    """
    if snapshot is None:
        return "?"
    return _READERS[key](snapshot)


class DashboardView(Vertical):
    """A composed view of the metrics P2's `SystemService` already samples."""

    window_title = _("Dashboard")

    DEFAULT_CSS = """
    DashboardView {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
    }
    DashboardView > Horizontal {
        width: 1fr;
        height: auto;
    }
    """

    def __init__(self, system: "SystemService") -> None:
        super().__init__()
        self._system = system
        self.paints = 0
        self.tile_writes = 0

    # -- presentation --------------------------------------------------------------

    def compose(self):
        snapshot = self._system.snapshot
        for row_index, (left, right) in enumerate(TILE_ROWS):
            yield Horizontal(
                self._tile(left, snapshot),
                self._tile(right, snapshot),
                id=f"dashboard-row-{row_index}",
            )
        # The CPU history is the only one the service holds (§8: same cadence as
        # its source, fixed ring buffer); the sparkline shows exactly that.
        yield MetricSparkline(self.build_history(), sparkline_id="dashboard-spark")

    def _tile(self, index: int, snapshot: Optional[SystemSnapshot]) -> MetricTile:
        label, key = TILES[index]
        return MetricTile(label, tile_value(key, snapshot), id=f"dashboard-tile-{key}")

    def build_history(self) -> list[float]:
        return list(self._system.history)

    # -- lifecycle (§1 rule 2: the sanctioned service → UI broadcast) -----------------

    def on_mount(self) -> None:
        self._system.system_changed.subscribe(self, self.refresh_view)

    def on_unmount(self) -> None:
        self._system.system_changed.unsubscribe(self)

    def refresh_view(self, _snapshot: SystemSnapshot) -> None:
        """Per-tile diff (§8): a delivery writes only the tiles whose shown text moved.

        The service already diffed before publishing, so an entirely unchanged
        tick never reaches here; when one does (or only one metric moved), each
        `MetricTile` diffs again on its own value. `paints` counts *this
        delivery* only if at least one widget wrote — the number the unchanged-
        sample and long-run tests assert on.
        """
        snapshot = self._system.snapshot
        writes = 0
        for _label, key in TILES:
            tile = self.query_one(f"#dashboard-tile-{key}", MetricTile)
            if tile.set_value(tile_value(key, snapshot)):
                writes += 1
        if self.query_one(MetricSparkline).set_history(self.build_history()):
            writes += 1
        self.tile_writes += writes
        if writes:
            self.paints += 1
