"""System monitor app (§11 P2: metrics + Sparkline; 2026-12-04: bars, per-core CPU, RAM detail).

The reference implementation of the "real data in a window, never blocking" rule: the view renders
the service's cached snapshot and repaints only when the service says something changed (§8). The
2026-12-04 passes made it the *visual* monitor `architecture/future-improvements.md` 1.1 proposed:
pass 1 added threshold bars, per-core CPU, swap, a RAM breakdown and thermal — pass 2 (same day,
the owner's sketch) re-drew it as **boxed sections with Textual's own border titles** (System,
CPU & RAM, Disk, Network), one fixed label gutter per section so every bar and value shares a
column, in a 2×2 arrangement that stacks to one column before any row is lost. Every number still
arrives through `SystemService`'s one signal on the one `nhsd-system` sweep; the app itself owns
no timer and reads nothing (§1, §8).

The window declares (64, 26) as its default (§14's audited override mechanism, the calculator's
route on 2026-12-03): the 2×2 box arrangement needs both columns' worth of width and the bars
box needs rows for the per-core block plus the history line — more than the WM's 48×12 general
default carries — and the WM clamps the declared size to the real terminal like every other
window. `min_size` stays the WM's 32×8 floor — the app's fold (`bars.FOLD_HIDDEN_FIRST`) defines
what survives down there, in what order.
"""

from nhsd.apps import AppSpec
from nhsd.apps.system.bars import format_metrics
from nhsd.apps.system.view import SystemView

TITLE = SystemView.window_title

#: The monitor's window: 64 columns (two 30-cell boxes: System/Disk over CPU & RAM/Network —
#: 54 is the one-column threshold, so the declared default always opens 2-up where the terminal
#: has room), 26 rows (both stacked columns' fuller shape plus the history line on an 8-core
#: SBC; on an 80×24 desktop the WM clamps to 21 and the ladder folds the cores first, as
#: designed). Audited in `tests/test_registry.py`, clamped by the WM, folded by the app.
DEFAULT_SIZE = (64, 26)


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
    key="",  # C2 ruling R1: `ctrl+s` freed — the palette (C3) and the Start menu are the doors
)

__all__ = ["DEFAULT_SIZE", "SPEC", "TITLE", "SystemView", "create", "format_metrics"]
