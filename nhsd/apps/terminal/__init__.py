"""Terminal app (§11 P7: the embedded pty window — the desktop's own, never a hand-off).

P5 shipped 5a: a picker whose enter ran `App.suspend()` and gave the *real* terminal to one program.
P7 replaces that door with a window: `apps/terminal/view.py` hosts a live shell on its own pty,
inside the desktop, with the normal window lifecycle — title, taskbar entry, `ctrl+w`, close, back
to the desktop. The 5a *service* (`LauncherService.run_interactive`) remains as tested machinery;
what no longer exists is any desktop UI that reaches it (§0 P7 addendum for the whole decision).
"""

from nhsd.apps import AppSpec
from nhsd.apps.terminal.view import TerminalView
from nhsd.util.text import strip_control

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


def create_with_argv(desktop, argv, title: str = "") -> TerminalView:
    """§11 P16: the same window, running one *given* argv instead of `$SHELL`.

    This is the `Terminal=true` door for discovered desktop entries: the exact `argv` (never a
    command string, §9) goes to the same `launch_pty` path with the same PTY lifecycle, resize
    discipline and close-with-window teardown every other terminal window has. `title` re-titles
    the session line and the fallback window title; the empty title is "this is still a Terminal
    window", which is what the class attribute already says.
    """
    view = TerminalView(
        desktop.launcher,
        desktop.config.launcher,
        argv=tuple(str(part) for part in argv),
        mode=desktop.config.terminal.mode,
        capability=desktop.theme.capability,
    )
    if title:
        view.window_title = strip_control(title)  # instance shadow: the window speaks the app's name
    return view


SPEC = AppSpec(
    id="terminal",
    title=TITLE,
    category="tools",
    glyphs=("t", "▸_"),
    factory=create,
    # §11 Phase B1: a terminal that shows real command output wants a wider stage — 72 columns
    # fits the `ls -l` / `git status` shapes people actually run (the old 48×12 global default
    # wrapped paths constantly), and 20 rows keeps a prompt visible above a screenful-ish of
    # scrollback. Per-app default only: `geometry.DEFAULT_SIZE` stays the WM's global answer for
    # every spec that has no opinion, and the WM clamp keeps both numbers inside small terminals
    # (tests/test_registry.py's geometry audit; nothing here measures the screen, §7).
    default_size=(72, 20),
    key="ctrl+t",
)

__all__ = ["SPEC", "TITLE", "TerminalView", "create", "create_with_argv"]
