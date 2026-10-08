"""About / capabilities app (§11 P2: the first app; §9: the auditability panel)."""

from nhsd.apps import AppSpec
from nhsd.apps.about.view import AboutView, build_report

TITLE = AboutView.window_title


def create(desktop) -> AboutView:
    """Build the view from the desktop context (§3: the only thing an app receives)."""
    return AboutView(desktop.config, system=desktop.system, launcher=desktop.launcher)


SPEC = AppSpec(
    id="about",
    title=TITLE,
    category="system",
    glyphs=("i", "▣"),
    factory=create,
)

__all__ = ["SPEC", "TITLE", "AboutView", "build_report", "create"]
