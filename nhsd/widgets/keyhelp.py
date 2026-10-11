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

#: (binding key, description). Keys are the real binding identifiers so
#: `tests/test_wm.py::test_every_documented_key_is_actually_bound` can verify them literally;
#: `KEY_DISPLAY` turns them into what a human should read.
KEY_HELP: list[tuple[str, str]] = [
    ("q", "quit nhsd"),
    ("ctrl+p", "command palette — open any app"),
    ("ctrl+r", "run a command"),
    # P8 session survival & power: the menu is one door (taskbar `⏻ session` click opens it too).
    ("ctrl+delete", "session menu — restart desktop / suspend / reboot / power off"),
    # P9 clipboard: the framework copy key, live whenever a text widget (editor area, prompt
    # input) or a mouse selection owns it; bounded OSC 52 out of the seam either way.
    ("ctrl+c", "copy selected text to the terminal clipboard"),
    ("ctrl+a", "about window"),
    ("ctrl+s", "system monitor"),
    ("ctrl+f", "file listing"),
    # §11 P15: the global path index. `ctrl+backslash` is one classic byte (0x1C — the same
    # wire lesson as P8's `ctrl+delete`: pick the chord the terminal actually sends, then bind
    # its parsed name); the palette (`search`) is the second door onto the same registry.
    ("ctrl+backslash", "search the file index"),
    ("ctrl+t", "terminal window"),
    ("ctrl+l", "editor (open/edit/save files)"),
    ("ctrl+g", "settings"),
    # P13 tray: the modal's own keys (up/down row · enter read · a all read · c clear) are
    # hinted inside the view; only the desktop-level door belongs in this table.
    ("ctrl+b", "notification history (the taskbar ▲ n chip)"),
    ("tab", "focus next window"),
    ("shift+tab", "focus previous window"),
    # P11 terminal navigation. Inside a screen-model terminal, `tab` belongs to the child
    # (shell completion; measured — it was already the Input's chord in P7's line window),
    # while `shift+tab` stays the desktop's. Scrollback is the terminal's own navigation.
    ("shift+pageup", "terminal: scroll back a page"),
    ("shift+pagedown", "terminal: scroll forward a page"),
    ("shift+home", "terminal: oldest held line"),
    ("shift+end", "terminal: back to live"),
    ("ctrl+w", "close the active window"),
    ("ctrl+n", "minimise the active window"),
    # P7 workspaces. §4's `alt+1..9` needs the kitty keyboard protocol — a classic terminal sends
    # ESC and the digit as two keys (measured, §0 P6's wire lesson) — so the classic pair below is
    # what an SSH session with xterm actually receives.
    ("ctrl+pageup", "previous workspace"),
    ("ctrl+pagedown", "next workspace"),
    ("alt+1", "workspace 1"),
    ("alt+2", "workspace 2"),
    ("alt+3", "workspace 3"),
    ("alt+4", "workspace 4"),
    ("alt+5", "workspace 5"),
    ("alt+6", "workspace 6"),
    ("alt+7", "workspace 7"),
    ("alt+8", "workspace 8"),
    ("alt+9", "workspace 9"),
    ("question_mark", "toggle this help"),
    ("escape", "close this help or a prompt"),
    ("drag title bar", "move a window"),
    ("drag bottom-right corner", "resize a window"),
    ("click x in the title bar", "close a window"),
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
        Binding("escape", "dismiss_help", "Close"),
    ]

    def compose(self):
        body = f"[b]nhsd keys[/b]\n\n{HELP_BODY}\n\n[dim]escape to close[/dim]"
        yield Static(body, id="key-help")

    def action_dismiss_help(self) -> None:
        self.dismiss(None)
