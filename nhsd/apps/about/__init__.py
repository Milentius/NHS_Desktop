"""About / capabilities app (§11 P2: the first app; §9: the auditability panel)."""

from nhsd.apps import AppSpec
from nhsd.apps.about.view import AboutView, build_report

TITLE = AboutView.window_title


def create(desktop) -> AboutView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    P13 hands it two more *existing* objects from the context — the theme service (the one
    capability source of truth) and the window manager (the live watched-directory and
    child-terminal read-out walks its records generically) — neither owned by this app.
    """
    return AboutView(
        desktop.config,
        system=desktop.system,
        launcher=desktop.launcher,
        theme=desktop.theme,
        manager=desktop.wm,
    )


SPEC = AppSpec(
    id="about",
    title=TITLE,
    category="system",
    glyphs=("i", "▣"),
    factory=create,
    key="",  # C2 ruling R1: `ctrl+a` freed — the palette (C3) and the Start menu are the doors
)

__all__ = ["SPEC", "TITLE", "AboutView", "build_report", "create"]
