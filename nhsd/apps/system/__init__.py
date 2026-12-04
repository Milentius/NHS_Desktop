"""System monitor app (§11 P2: metrics + Sparkline; 2026-12-04: bars, per-core CPU, RAM detail).

The reference implementation of the "real data in a window, never blocking" rule: the view renders
the service's cached snapshot and repaints only when the service says something changed (§8). The
2026-12-04 pass made it the *visual* monitor `architecture/future-improvements.md` 1.1 proposed:
block bars by threshold on the same swept data, per-core CPU, swap, a RAM breakdown and thermal —
every number still arriving through `SystemService`'s one signal on the one `nhsd-system` sweep,
the app itself owning no timer and reading nothing (§1, §8).

The window declares (56, 23) as its default (§14's audited override mechanism, the calculator's
route on 2026-12-03): the per-core block plus history needs more rows than the WM's 48×12 general
default carries, and the WM clamps the declared size to the real terminal like every other
window. `min_size` stays the WM's 32×8 floor — the app's fold (`bars.FOLD_HIDDEN_FIRST`) defines
what survives down there, in what order.
"""

from nhsd.apps import AppSpec
from nhsd.apps.system.bars import format_metrics
from nhsd.apps.system.view import SystemView

TITLE = SystemView.window_title

#: The monitor's window: 56 columns (label + 24-cell bar + numbers on one line), 23 rows
#: (header, both value+bar pairs, the detail lines, a per-core block and the history row on
#: an 8-core SBC with one disk). Audited in `tests/test_registry.py`, clamped by the WM,
#: folded by the app.
DEFAULT_SIZE = (56, 23)


def create(desktop) -> SystemView:
    """Build the view from the desktop context (§3: the only thing an app receives)."""
    return SystemView(desktop.system)


SPEC = AppSpec(
    id="system",
    title=TITLE,
    category="system",
    glyphs=("s", "▂▄▆"),
    factory=create,
    default_size=DEFAULT_SIZE,
)

__all__ = ["DEFAULT_SIZE", "SPEC", "TITLE", "SystemView", "create", "format_metrics"]
