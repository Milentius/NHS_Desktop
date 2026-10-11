"""Terminal app (§11 P7: the embedded pty window — the desktop's own, never a hand-off).

P5 shipped 5a: a picker whose enter ran `App.suspend()` and gave the *real* terminal to one program.
P7 replaces that door with a window: `apps/terminal/view.py` hosts a live shell on its own pty,
inside the desktop, with the normal window lifecycle — title, taskbar entry, `ctrl+w`, close, back
to the desktop. The 5a *service* (`LauncherService.run_interactive`) remains as tested machinery;
what no longer exists is any desktop UI that reaches it (§0 P7 addendum for the whole decision).
"""

from nhsd.apps import AppSpec
from nhsd.apps.terminal.view import TerminalView

TITLE = TerminalView.window_title


def create(desktop) -> TerminalView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    P11 hands it two more facts from the context, both read once at open: the render mode
    (the §6 config knob `terminal.mode`) and the live capability tier — `theme.color_system`
    included, because "never trust `TERM`" (§7) is the theme service's job, not a second
    detector's. Changing either takes effect in a *new* window (the settings row says so).
    """
    return TerminalView(
        desktop.launcher,
        desktop.config.launcher,
        mode=desktop.config.terminal.mode,
        capability=desktop.theme.capability,
    )


SPEC = AppSpec(
    id="terminal",
    title=TITLE,
    category="tools",
    glyphs=("t", "▸_"),
    factory=create,
)

__all__ = ["SPEC", "TITLE", "TerminalView", "create"]
