"""Reusable metric presentation (§2: `widgets/metric.py`, earned in §11 P19).

The P2 addendum recorded *why* this file did not exist yet: the only sparkline
was the one `apps/system/view.py` drew itself, and "a second consumer decides if
this file exists" (§2). P19 is that second consumer — `apps/system` and
`apps/dashboard` both render through this module, which is the condition §2 set
for its existence. `tests/test_architecture.py` enforces the rule in its earned
form (≥2 real app consumers) in place of the old "not built" expectation.

The contract is deliberately small, because this is presentation and not a
framework (§1: widgets contain no business rules):

* `MetricSparkline` — Textual's `Sparkline` with P2's convention attached: one
  history, `summary_function=max`, and a write only when a displayed value
  moved (§8). The history arrives already bounded; the caller owns the ring
  (on the desktop that is `SystemService.cpu_history`,
  `maxlen=system.history_samples`), so nothing here can grow with runtime.
* `MetricTile` — one labelled value line, diff-before-write, the same §8 byte
  discipline the panel and `ProcessOutput` use.
* `format_load` / `format_rate` / `format_uptime` — P2's formatters from
  `apps/system/view.py`, moved verbatim so the dashboard renders the same words
  for the same numbers (`?` for missing values, never a fabricated zero).

Nothing here acquires data: no service, no timer, no subprocess, no polling
(§8, §11 P19). Values and histories arrive through the `set_*` calls, made by
an application that owns the service subscription. The `SystemSnapshot` import
is type-checking only — at runtime this module stays `textual`/`rich`/`util`
and the architecture test keeps it that way.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional, Sequence

from textual.containers import Vertical
from textual.widgets import Sparkline, Static

from nhsd.util.text import human_bytes

if TYPE_CHECKING:  # pragma: no cover - typing only: presentation knows no service at runtime (§2)
    from nhsd.services.system import SystemSnapshot


def format_load(snapshot: "SystemSnapshot") -> str:
    """The three load averages, or three honest question marks (§11 P2 wording preserved)."""
    if snapshot.load is None:
        return "?  ?  ?"
    return "  ".join(f"{value:.2f}" for value in snapshot.load)


def format_rate(bytes_per_second: Optional[float]) -> str:
    """A byte rate as `1.0K/s`; `None` (no second sample yet) is `?`, never 0."""
    if bytes_per_second is None:
        return "?"
    return f"{human_bytes(bytes_per_second)}/s"


def format_uptime(seconds: Optional[float]) -> str:
    """`1d 1h 1m`-style uptime, shortened when there is no day or hour to show."""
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


class MetricSparkline(Vertical):
    """One bounded value history, rendered by Textual's `Sparkline` (P2's presentation).

    The widget holds a copy of the last sequence it was shown — nothing else. The
    sequence's length is the caller's bound (the service's fixed-maxlen deque), so
    the widget's memory is constant in the number of updates, not proportional to
    them. `set_history` diffs before writing: an unchanged sample costs zero DOM
    touches (§8).
    """

    DEFAULT_CSS = """
    MetricSparkline {
        width: 1fr;
        height: auto;
        margin-top: 1;
    }
    MetricSparkline > Sparkline {
        width: 1fr;
        height: auto;
    }
    """

    def __init__(
        self,
        history: Sequence[float] = (),
        *,
        sparkline_id: str = "metric-spark",
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
        disabled: bool = False,
    ) -> None:
        super().__init__(name=name, id=id, classes=classes, disabled=disabled)
        self._sparkline_id = sparkline_id
        self._history: list[float] = list(history)
        self.writes = 0

    def compose(self):
        yield Sparkline(self._history, summary_function=max, id=self._sparkline_id)

    @property
    def history(self) -> tuple[float, ...]:
        """What the sparkline currently shows."""
        return tuple(self._history)

    def set_history(self, history: Sequence[float]) -> bool:
        """Replace the shown history; True only when a value actually moved (§8)."""
        values = list(history)
        if values == self._history:
            return False
        self._history = values
        self.writes += 1
        self.query_one(f"#{self._sparkline_id}", Sparkline).data = values
        return True


class MetricTile(Static):
    """One labelled metric value — `label  value` on one line.

    The label is fixed at construction (declaration); `set_value` is the data door,
    and it writes to the DOM only when the *displayed* value text moved. A tile
    never fetches: whoever composes it hands over the formatted string, produced
    from a snapshot the service already cached and published.

    An empty value is the documented "not populated yet" state and prints just
    the label; the composing app decides the word it wants for missing data (the
    desktop's convention, from `format_metrics`, is `?` — never a fabricated 0).

    `value` is markup-bearing by convention (a tile may colour a warning segment);
    untrusted substrings must reach it already escaped, the way `format_metrics`
    escapes hostnames and disk errors (§9).
    """

    DEFAULT_CSS = """
    MetricTile {
        width: 1fr;
        height: 1;
    }
    """

    def __init__(
        self,
        label: str,
        value: str = "",
        *,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
        disabled: bool = False,
    ) -> None:
        self._label = label
        self._value = value
        super().__init__(self.line, name=name, id=id, classes=classes, disabled=disabled)
        self.writes = 0

    @property
    def label(self) -> str:
        return self._label

    @property
    def value(self) -> str:
        """The value text currently shown (empty until the first real write)."""
        return self._value

    @property
    def line(self) -> str:
        """The full displayed line (bare label while the value is not populated)."""
        return f"{self._label} {self._value}".rstrip()

    def set_value(self, value: str) -> bool:
        """Show a new value; True (and exactly one DOM write) only when it moved (§8)."""
        if value == self._value:
            return False
        self._value = value
        self.writes += 1
        self.update(self.line)
        return True
