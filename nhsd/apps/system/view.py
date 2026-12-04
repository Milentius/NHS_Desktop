"""The system monitor view (§11 P2: metrics + Sparkline; 2026-12-04: bars, per-core CPU, fold).

Renders whatever the service already sampled; it never reads `/proc` or `/sys` itself (§1:
services own the outside world) and never schedules anything of its own — the one `nhsd-system`
sweep drives the top panel, this view and the dashboard alike, and while the desktop is covered
(`on_screen_suspend` pauses the sweep) nobody samples and nothing repaints: the app inherits the
pause, it does not fight it. Every visual change therefore happens on a data tick or a resize,
never on a timer, and the no-new-timer rule is guarded in `tests/test_apps.py` both statically
and against the live message pump.

The visual layer itself lives in `bars.py` — pure functions, snapshot in / markup out, testable
without a mount, which is also what keeps *this* file a subscription with a layout: it composes
two widgets (`#system-metrics`, `#system-spark` — the ids P19 pinned), subscribes to the one
service signal on mount, unsubscribes on unmount, and writes to the DOM only when a rendered
value actually moved (§8). `format_metrics` remains importable from here (P2's entry point, now
delegating to `bars.plan_report`), so `tests/test_apps.py`'s text assertions and the app package's
exports are unchanged.

The fold follows the calculator's precedent (2026-12-03): size decisions made by the view,
expressed as reactive classes, and every tier re-checked on every resize — no polling. The
history sparkline is the first thing a tightening window drops (`bars.FOLD_HIDDEN_FIRST` says
the rest); CPU bars, RAM bars and uptime are what always survive. Colour is by value threshold
and state is never colour-only: numbers sit beside every bar.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual.containers import Vertical
from textual.reactive import var
from textual.widgets import Static

from nhsd.apps.system.bars import format_metrics, plan_report
from nhsd.services.system import SystemSnapshot
from nhsd.util.i18n import _
from nhsd.widgets.metric import MetricSparkline

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.services.system import SystemService

ROWS = 4  # kept for the §11 P2 surface; the visible row count is the fold's answer


class SystemView(Vertical):
    """Metric bars plus a CPU sparkline, refreshed by the service's one signal.

    `paints` keeps its P2 meaning: DOM writes made by a *sample*, never by compose or a resize
    (the resize path rebuilds because the size changed, not because a value moved — the
    unchanged-sample test counts signal writes only, and still measures exactly one per change).
    """

    window_title = _("System")

    #: True when the window is too short for the sparkline row (the first fold tier).
    history_folded = var(False)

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
    SystemView.history-folded > MetricSparkline {
        display: none;
    }
    """

    def __init__(self, system: "SystemService") -> None:
        super().__init__()
        self._system = system
        self._last_text = ""
        self._last_history: tuple[float, ...] = ()
        self.paints = 0

    def compose(self):
        # Seed the diff state from what compose itself renders, so the first `_rebuild`/tick
        # writes only when something actually moved (§8: compose is not a repaint).
        text = self.build_text()
        self._last_text = text
        yield Static(text, id="system-metrics")
        yield MetricSparkline(self.build_history(), sparkline_id="system-spark")

    def build_text(self) -> str:
        return self._plan()[0]

    def build_history(self) -> list[float]:
        return list(self._system.history)

    def on_mount(self) -> None:
        # §1 rule 2: the only sanctioned service → UI broadcast is a Textual Signal.
        self._system.system_changed.subscribe(self, self.refresh_view)
        # Compose ran against a size of 0 (widgets are laid out after); re-read the settled
        # size once, the same lesson `apps/calculator/view.py` records — without it a window
        # mounted small then grown (or restored from the session) would fold on stale numbers.
        self._rebuild()

    def on_unmount(self) -> None:
        self._system.system_changed.unsubscribe(self)

    def on_resize(self, event) -> None:
        # Event-driven (§8): a resize re-runs the fold, a tick re-renders the numbers, and no
        # third path exists. Rebuild diffs, so a resize that changes nothing writes nothing.
        # (The pre-compose guard mirrors the calculator's: a Resize cannot reach an unmounted
        # widget in practice, and a fold that queried the DOM before `compose` would be a crash
        # waiting for a harness that makes it possible.)
        if not self.is_mounted:
            return
        self._rebuild()

    def watch_history_folded(self, folded: bool) -> None:
        self.set_class(folded, "history-folded")

    def refresh_view(self, _snapshot: SystemSnapshot) -> None:
        """Write to the DOM only when a rendered value actually moved (§8)."""
        text, spark_visible = self._plan()
        history = self.build_history()
        self.history_folded = not spark_visible
        if text == self._last_text and history == list(self._last_history):
            return
        self.paints += 1
        self._last_text = text
        self._last_history = tuple(history)
        self.query_one("#system-metrics", Static).update(text)
        self.query_one(MetricSparkline).set_history(history)

    # -- the fold, measured in the view's own settled box ------------------------------

    def _plan(self) -> tuple[str, bool]:
        return plan_report(
            self._system.snapshot,
            self._system.history,
            width=self._content_width(),
            height=self._content_height(),
        )

    def _content_width(self) -> int:
        # `padding: 0 1` costs one cell each side; an un-laid-out widget reports 0, and the
        # wide fallback keeps compose-time text sane until the first real size lands.
        return self.size.width - 2 if self.size.width else 78

    def _content_height(self) -> int:
        return self.size.height if self.size.height else 99

    def _rebuild(self) -> None:
        """Re-derive the report for the current size; write only what moved (§8).

        A resize changes *which rows exist*, so the fold class and the text are both re-read
        here; neither write happens when the size moved without the rendered content moving.
        """
        text, spark_visible = self._plan()
        self.history_folded = not spark_visible
        if text != self._last_text:
            self._last_text = text
            self.query_one("#system-metrics", Static).update(text)
