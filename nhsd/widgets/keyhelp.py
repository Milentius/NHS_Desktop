"""The key-help overlay (§4: widgets/keyhelp.py).

Over SSH nobody remembers bindings, and a manual nobody can read is a manual nobody has. This is a
`ModalScreen`, so it sits above the entire desktop including every window — the overlay pattern
architecture.md §4 reserves for true modals.
"""

from __future__ import annotations

from rich.markup import escape
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Static

from nhsd.util.i18n import _

#: (binding key, description). Keys are the real binding identifiers so
#: `tests/test_wm.py::test_every_documented_key_is_actually_bound` can verify them literally;
#: `KEY_DISPLAY` turns them into what a human should read. §11 P21: the *descriptions* are the
#: marked UI surface (binding descriptions and key-help text); the key column is the binding
#: identifier itself and is never marked. Resolved once at import with the process's locale —
#: the same rule as every class-level `Binding` description in the shell.
KEY_HELP: list[tuple[str, str]] = [
    ("q", _("quit nhsd")),
    ("ctrl+p", _("command palette — open any app")),
    ("ctrl+r", _("run a command")),
    # P8 session survival & power: the menu is one door (taskbar `⏻ session` click opens it too).
    ("ctrl+delete", _("session menu — restart desktop / suspend / reboot / power off")),
    # P9 clipboard: the framework copy key, live whenever a text widget (editor area, prompt
    # input) or a mouse selection owns it; bounded OSC 52 out of the seam either way.
    ("ctrl+c", _("copy selected text to the terminal clipboard")),
    ("ctrl+a", _("about window")),
    ("ctrl+s", _("system monitor")),
    ("ctrl+f", _("file listing")),
    # §11 P15: the global path index. `ctrl+backslash` is one classic byte (0x1C — the same
    # wire lesson as P8's `ctrl+delete`: pick the chord the terminal actually sends, then bind
    # its parsed name); the palette (`search`) is the second door onto the same registry.
    ("ctrl+backslash", _("search the file index")),
    ("ctrl+t", _("terminal window")),
    ("ctrl+l", _("editor (open/edit/save files)")),
    ("ctrl+g", _("settings")),
    # P13 tray: the modal's own keys (up/down row · enter read · a all read · c clear) are
    # hinted inside the view; only the desktop-level door belongs in this table.
    ("ctrl+b", _("notification history (the taskbar ▲ n chip)")),
    ("tab", _("focus next window")),
    ("shift+tab", _("focus previous window")),
    # P11 terminal navigation. Inside a screen-model terminal, `tab` belongs to the child
    # (shell completion; measured — it was already the Input's chord in P7's line window),
    # while `shift+tab` stays the desktop's. Scrollback is the terminal's own navigation.
    ("shift+pageup", _("terminal: scroll back a page")),
    ("shift+pagedown", _("terminal: scroll forward a page")),
    ("shift+home", _("terminal: oldest held line")),
    ("shift+end", _("terminal: back to live")),
    ("ctrl+w", _("close the active window")),
    ("ctrl+n", _("minimise the active window")),
    # P7 workspaces. §4's `alt+1..9` needs the kitty keyboard protocol — a classic terminal sends
    # ESC and the digit as two keys (measured, §0 P6's wire lesson) — so the classic pair below is
    # what an SSH session with xterm actually receives.
    ("ctrl+pageup", _("previous workspace")),
    ("ctrl+pagedown", _("next workspace")),
    ("alt+1", _("workspace 1")),
    ("alt+2", _("workspace 2")),
    ("alt+3", _("workspace 3")),
    ("alt+4", _("workspace 4")),
    ("alt+5", _("workspace 5")),
    ("alt+6", _("workspace 6")),
    ("alt+7", _("workspace 7")),
    ("alt+8", _("workspace 8")),
    ("alt+9", _("workspace 9")),
    # P20 tiling: one door per line would push this overlay further past the 80×24 floor it already
    # overflows, and every chord is named anyway. All six are the classic `Ctrl+Shift` + navigation
    # family (the same `CSI 1;6<final>` / `CSI 5;6~` encodings the workspace pair ships on, proven on
    # a real pty); they are priority bindings — the desktop's keys whatever has focus, so a terminal
    # child does not receive them while nhsd runs. `architecture/20` records the byte each one is.
    ("ctrl+shift+home", _("tile this workspace / float it back (restores every saved rectangle)")),
    ("ctrl+shift+pageup", _("tiling shape: one more column · ctrl+shift+pagedown: one fewer · ctrl+shift+end: cycle all tiles")),
    ("ctrl+shift+up", _("tiling: swap this window back one tile · ctrl+shift+down: swap it forward")),
    ("question_mark", _("toggle this help")),
    ("escape", _("close this help or a prompt")),
    ("drag title bar", _("move a window")),
    ("drag bottom-right corner", _("resize a window")),
    ("click x in the title bar", _("close a window")),
]

#: Textual 8.2.8's own display table only renames `escape`, so the rest is spelled out here.
KEY_DISPLAY = {"question_mark": "?", "escape": "esc"}


def display(key: str) -> str:
    return KEY_DISPLAY.get(key, key)


HELP_BODY = "\n".join(f"  [b]{display(key)}[/b]  {escape(what)}" for key, what in KEY_HELP)


class KeyHelpScreen(ModalScreen[None]):
    DEFAULT_CSS = """
    KeyHelpScreen {
        align: center middle;
    }
    KeyHelpScreen > #key-help {
        width: auto;
        min-width: 46;
        max-width: 90%;
        height: auto;
        padding: 1 2;
        border: round $primary;
        background: $surface;
    }
    """

    # Only `escape`: the app's own `q` is a priority binding, so binding `q` here would be shadowed
    # and would quit the desktop instead of closing the help.
    BINDINGS = [
        Binding("escape", "dismiss_help", _("Close")),
    ]

    def compose(self):
        body = f"[b]{_('nhsd keys')}[/b]\n\n{HELP_BODY}\n\n[dim]{_('escape to close')}[/dim]"
        yield Static(body, id="key-help")

    def action_dismiss_help(self) -> None:
        self.dismiss(None)
