"""The system monitor view (§11 P2: metrics + Sparkline).

Renders whatever the service already sampled; it never reads `/proc` itself (§1: services own the
outside world). `format_metrics` is a pure function so the text is testable without a mounted widget.

Colour is semantic (`$primary`, `$text`) rather than literal, and the state markers are ASCII as well as
coloured, so the view still reads on the 8-colour floor §0 measured.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from rich.markup import escape
from textual.containers import Vertical
from textual.widgets import Sparkline, Static

from nhsd.services.system import SystemSnapshot
from nhsd.util.text import fit, human_bytes, strip_control

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.services.system import SystemService

ROWS = 4


def format_metrics(snapshot: Optional[SystemSnapshot], history: tuple[float, ...] = ()) -> str:
    """The metric block. Missing values print `?` instead of a fabricated zero."""
    if snapshot is None:
        return "[dim]no sample taken yet[/dim]"
    lines = [f"[b]{escape(snapshot.hostname)}[/b]  {escape(strip_control(snapshot.system_name))}"]
    lines.append(
        f"cpu   {'?' if snapshot.cpu_percent is None else f'{snapshot.cpu_percent:4.1f}'}%   "
        f"load {_load(snapshot)}   cores {snapshot.cores or '?'}"
    )
    lines.append(
        f"mem   {human_bytes(snapshot.memory_available)} free of {human_bytes(snapshot.memory_total)}"
        f"  {'?' if snapshot.memory_percent is None else f'{snapshot.memory_percent:4.1f}'}%"
    )
    for disk in snapshot.disks:
        if disk.error:
            lines.append(f"disk  {escape(fit(disk.mount, 18))} [yellow]{escape(disk.error)}[/yellow]")
        else:
            lines.append(
                f"disk  {escape(fit(disk.mount, 18))} {human_bytes(disk.free)} free of "
                f"{human_bytes(disk.total)}  {disk.percent:4.1f}%"
            )
    lines.append(f"net   down {_rate(snapshot.net_rx_rate)}   up {_rate(snapshot.net_tx_rate)}")
    lines.append(
        f"up    {_uptime(snapshot.uptime_seconds)}   "
        f"[dim]{len(history)} cpu samples[/dim]"
    )
    return "\n".join(lines)


def _load(snapshot: SystemSnapshot) -> str:
    if snapshot.load is None:
        return "?  ?  ?"
    return "  ".join(f"{value:.2f}" for value in snapshot.load)


def _rate(bytes_per_second: Optional[float]) -> str:
    if bytes_per_second is None:
        return "?"
    return f"{human_bytes(bytes_per_second)}/s"


def _uptime(seconds: Optional[float]) -> str:
    if seconds is None:
        return "?"
    minutes = int(seconds // 60)
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


class SystemView(Vertical):
    """Metric text plus a CPU sparkline, refreshed by the service's signal."""

    window_title = "System"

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
    SystemView > #system-spark {
        width: 1fr;
        height: auto;
        margin-top: 1;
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
        yield Sparkline(self.build_history(), summary_function=max, id="system-spark")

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
        self.query_one("#system-spark", Sparkline).data = history
