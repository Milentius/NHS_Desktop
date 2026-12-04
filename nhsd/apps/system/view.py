"""The system monitor view (§11 P2: metrics + Sparkline; 2026-12-04 pass 2: boxed, aligned).

Renders whatever the service already sampled; it never reads `/proc` or `/sys` itself (§1:
services own the outside world) and never schedules anything of its own — the one `nhsd-system`
sweep drives the top panel, this view and the dashboard alike, and while the desktop is covered
(`on_screen_suspend` pauses the sweep) nobody samples and nothing repaints: the app inherits the
pause, it does not fight it. Every visual change happens on a data tick or a resize, never on a
timer, and the no-new-timer rule stays guarded in `tests/test_apps.py` both statically and
against the live message pump.

Pass 2 turned the single text block into **four bordered boxes whose borders and titles are
Textual's own** — `border: round $primary` and `Widget.border_title`, the window-chrome
mechanism `apps/ide/view.py` already ships with, so no hand-drawn box character ever enters a
content string. The 2×2 arrangement (System | Disk over CPU & RAM | Network) collapses to one
stack via a single CSS class (`-stacked` flips the row container's layout — same widgets, same
DOM, no re-parenting, nothing to re-subscribe); `bars.plan_report` decides all of it as pure
data and this file only applies it: per-box `display`, per-box text when that box's rows moved
(§8 diff-before-write, now per section), and two reactive classes for the layout.

Alignment is `bars.py`'s contract (one gutter, one bar field, one value column per section);
the fold ladder and the 32×8 floor are its `FOLD_HIDDEN_FIRST` — the history sparkline folds
first (this file's `history-folded` class, unchanged from pass 1), and CPU, RAM and uptime are
what always survive. `format_metrics` stays importable from here (P2's entry point, now
delegating to `bars.format_metrics`), so the app package's exports are unchanged.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual.containers import Horizontal, Vertical
from textual.reactive import var
from textual.widgets import Static

from nhsd.apps.system.bars import (
    SECTION_TITLES,
    format_metrics,
    plan_report,
)
from nhsd.services.system import SystemSnapshot
from nhsd.util.i18n import _
from nhsd.widgets.metric import MetricSparkline

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.services.system import SystemService

ROWS = 4  # kept for the §11 P2 surface; the visible row count is the fold's answer

#: section id -> (box widget id, border title). The bars box keeps `#system-metrics` (P19's
#: pinned id); the other three are new. Titles ride the border, never a text row.
BOXES = {
    "system": "monitor-system",
    "metrics": "system-metrics",
    "disk": "monitor-disk",
    "net": "monitor-net",
}


class SystemView(Vertical):
    """Four bordered sections, two columns at wide sizes, one signal, zero timers.

    `paints` keeps its P2 meaning: DOM writes made by a *sample*, never by compose or a resize
    (the resize path rebuilds because the size changed, not because a value moved — the
    unchanged-sample test counts signal writes only, and still measures exactly one per change).
    """

    window_title = _("System")

    #: True when the window is too short for the sparkline row (first ladder rung, pass 1).
    history_folded = var(False)
    #: True when the boxes stack in one column instead of the 2×2 grid (pass 2 width axis).
    stacked = var(True)

    DEFAULT_CSS = """
    SystemView {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
    }
    SystemView > #monitor-cols {
        width: 1fr;
        height: auto;
    }
    #monitor-left, #monitor-right {
        width: 1fr;
        height: auto;
    }
    /* One rule for all four sections: Textual's border and border-title, theme role only —
       `$primary` is defined on every shipped theme including the ANSI-16 tier (§0 baseline). */
    #monitor-system, #system-metrics, #monitor-disk, #monitor-net {
        width: 1fr;
        height: auto;
        border: round $primary;
        padding: 0 1;
    }
    SystemView.-stacked > #monitor-cols {
        layout: vertical;
    }
    SystemView.history-folded > MetricSparkline {
        display: none;
    }
    """

    def __init__(self, system: "SystemService") -> None:
        super().__init__()
        self._system = system
        self._last_texts = {name: "" for name in BOXES}
        self._last_history: tuple[float, ...] = ()
        self.paints = 0

    def compose(self):
        # Seed the diff state from what compose renders, so the first tick/resize writes only
        # what actually moved (§8: compose is not a repaint). Boxes are constructor children:
        # the `#start-box > Static` lesson — the workspace can query every box before paint.
        plan = self._plan()
        with Horizontal(id="monitor-cols"):
            with Vertical(id="monitor-left"):
                yield self._box("system", plan)
                yield self._box("metrics", plan)
            with Vertical(id="monitor-right"):
                yield self._box("disk", plan)
                yield self._box("net", plan)
        yield MetricSparkline(self.build_history(), sparkline_id="system-spark")

    def _box(self, section: str, plan) -> Static:
        box = Static(plan.text(section), id=BOXES[section])
        box.border_title = SECTION_TITLES[section]
        box.display = section in plan.sections
        self._last_texts[section] = plan.text(section)
        return box

    def build_text(self) -> str:
        """The bars box's text — P2's surface name kept, now the metrics section alone."""
        return self._plan().text("metrics")

    def build_history(self) -> list[float]:
        return list(self._system.history)

    def on_mount(self) -> None:
        # §1 rule 2: the only sanctioned service → UI broadcast is a Textual Signal.
        self._system.system_changed.subscribe(self, self.refresh_view)
        # Compose ran against a size of 0 (widgets are laid out after); re-read the settled
        # size once, the calculator's recorded lesson (2026-12-03) — a window mounted small
        # then grown (or restored from the session) must not fold on stale numbers.
        self._rebuild()

    def on_unmount(self) -> None:
        self._system.system_changed.unsubscribe(self)

    def on_resize(self, event) -> None:
        # Event-driven (§8): a resize re-runs the fold, a tick re-renders the numbers, and no
        # third path exists. The apply diffs, so a resize that changes nothing writes nothing.
        if not self.is_mounted:
            return
        self._rebuild()

    def watch_history_folded(self, folded: bool) -> None:
        self.set_class(folded, "history-folded")

    def watch_stacked(self, stacked: bool) -> None:
        self.set_class(stacked, "-stacked")

    def refresh_view(self, _snapshot: SystemSnapshot) -> None:
        """Write to the DOM only when a rendered value actually moved (§8)."""
        plan = self._plan()
        history = self.build_history()
        self.history_folded = not plan.spark
        self.stacked = not plan.columns
        moved = self._write_boxes(plan)
        if not moved and history == list(self._last_history):
            return
        self.paints += 1
        self._last_history = tuple(history)
        self.query_one(MetricSparkline).set_history(history)

    # -- the fold, measured in the view's own settled box ------------------------------

    def _plan(self):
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

    def _write_boxes(self, plan) -> bool:
        """Per-box diff: update the sections whose text moved; flip visibility. Any write?"""
        wrote = False
        for section in BOXES:
            box = self.query_one(f"#{BOXES[section]}", Static)
            visible = section in plan.sections
            if box.display != visible:
                box.display = visible
                wrote = True
            text = plan.text(section)
            if text != self._last_texts[section]:
                self._last_texts[section] = text
                box.update(text)
                wrote = True
        return wrote

    def _rebuild(self) -> None:
        """Re-derive the report for the current size; write only what moved (§8)."""
        plan = self._plan()
        self.history_folded = not plan.spark
        self.stacked = not plan.columns
        self._write_boxes(plan)
