"""System monitor app (§11 P2: metrics + Sparkline).

The reference implementation of the "real data in a window, never blocking" rule: the view renders the
service's cached snapshot and repaints only when the service says something changed (§8).
"""

from nhsd.apps import AppSpec
from nhsd.apps.system.view import SystemView, format_metrics

TITLE = SystemView.window_title


def create(desktop) -> SystemView:
    """Build the view from the desktop context (§3: the only thing an app receives)."""
    return SystemView(desktop.system)


SPEC = AppSpec(
    id="system",
    title=TITLE,
    category="system",
    glyphs=("s", "▂▄▆"),
    factory=create,
)

__all__ = ["SPEC", "TITLE", "SystemView", "create", "format_metrics"]
