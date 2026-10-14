"""The system monitor view (§11 P2: metrics + Sparkline).

Renders whatever the service already sampled; it never reads `/proc` itself (§1: services own the
outside world). `format_metrics` is a pure function so the text is testable without a mounted widget.

P19 extracted the reusable half of this presentation into `widgets/metric.py` — the sparkline
container and the load/rate/uptime formatters — because the dashboard became the second consumer
§2 asked for. The extraction is behaviour-preserving: same widget ids (`#system-metrics`,
`#system-spark`), same markup, same `paints` semantics, same cadence (the service's one signal), and
P2's tests in `tests/test_apps.py` run through the refactor unmodified.

Colour is semantic (`$primary`, `$text`) rather than literal, and the state markers are ASCII as well as
coloured, so the view still reads on the 8-colour floor §0 measured.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from rich.markup import escape
from textual.containers import Vertical
from textual.widgets import Static

from nhsd.services.system import SystemSnapshot
from nhsd.util.i18n import _
from nhsd.util.text import fit, human_bytes, strip_control
from nhsd.widgets.metric import MetricSparkline, format_load, format_rate, format_uptime

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.services.system import SystemService

ROWS = 4


def format_metrics(snapshot: Optional[SystemSnapshot], history: tuple[float, ...] = ()) -> str:
    """The metric block. Missing values print `?` instead of a fabricated zero.

    The load/rate/uptime wordings come from `widgets.metric` (P19's shared
    presentation), so this block and the dashboard's tiles say the same things.
    """
    if snapshot is None:
        return "[dim]" + _("no sample taken yet") + "[/dim]"
    lines = [f"[b]{escape(snapshot.hostname)}[/b]  {escape(strip_control(snapshot.system_name))}"]
    # §11 P21: each row is one fixed template (label words marked) with measured values inserted
    # as data slots — numbers, human-byte text and mount names never go through `_()`.
    lines.append(
        _("cpu   {cpu}%   load {load}   cores {cores}").format(
            cpu="?" if snapshot.cpu_percent is None else f"{snapshot.cpu_percent:4.1f}",
            load=format_load(snapshot),
            cores=snapshot.cores or "?",
        )
    )
    lines.append(
        _("mem   {free} free of {total}  {percent}%").format(
            free=human_bytes(snapshot.memory_available),
            total=human_bytes(snapshot.memory_total),
            percent="?" if snapshot.memory_percent is None else f"{snapshot.memory_percent:4.1f}",
        )
    )
    for disk in snapshot.disks:
        if disk.error:
            lines.append(
                _("disk  {mount}").format(mount=escape(fit(disk.mount, 18)))
                + f" [yellow]{escape(disk.error)}[/yellow]"
            )
        else:
            lines.append(
                _("disk  {mount} {free} free of {total}  {percent}%").format(
                    mount=escape(fit(disk.mount, 18)),
                    free=human_bytes(disk.free),
                    total=human_bytes(disk.total),
                    percent=f"{disk.percent:4.1f}",
                )
            )
    lines.append(
        _("net   down {rx}   up {tx}").format(
            rx=format_rate(snapshot.net_rx_rate), tx=format_rate(snapshot.net_tx_rate)
        )
    )
    lines.append(
        _("up    {uptime}").format(uptime=format_uptime(snapshot.uptime_seconds))
        + "   "
        + _("[dim]{count} cpu samples[/dim]").format(count=len(history))
    )
    return "\n".join(lines)


class SystemView(Vertical):
    """Metric text plus a CPU sparkline, refreshed by the service's signal.

    The sparkline renders through `widgets.metric.MetricSparkline` (P19): the
    inner `Sparkline` keeps its `#system-spark` id, and the widget's own CSS
    carries the `width: 1fr; height: auto; margin-top: 1` the view previously
    stated on the child — the same lines on screen, now shared with the
    dashboard through one presentation file.
    """

    window_title = _("System")

    DEFAULT_CSS = """
    SystemView {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
    }
    SystemView > #system-metrics {
        width: 1fr;
        height: auto;
    }
    """

    def __init__(self, system: "SystemService") -> None:
        super().__init__()
        self._system = system
        self._last_text = ""
        self._last_history: tuple[float, ...] = ()
        self.paints = 0

    def compose(self):
        yield Static(self.build_text(), id="system-metrics")
        yield MetricSparkline(self.build_history(), sparkline_id="system-spark")

    def build_text(self) -> str:
        return format_metrics(self._system.snapshot, self._system.history)

    def build_history(self) -> list[float]:
        return list(self._system.history)

    def on_mount(self) -> None:
        # §1 rule 2: the only sanctioned service → UI broadcast is a Textual Signal.
        self._system.system_changed.subscribe(self, self.refresh_view)

    def on_unmount(self) -> None:
        self._system.system_changed.unsubscribe(self)

    def refresh_view(self, _snapshot: SystemSnapshot) -> None:
        """Write to the DOM only when a rendered value actually moved (§8)."""
        text = self.build_text()
        history = self.build_history()
        if text == self._last_text and history == list(self._last_history):
            return
        self.paints += 1
        self._last_text = text
        self._last_history = tuple(history)
        self.query_one("#system-metrics", Static).update(text)
        self.query_one(MetricSparkline).set_history(history)
