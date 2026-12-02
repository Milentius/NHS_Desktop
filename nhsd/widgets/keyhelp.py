"""The key-help overlay (§4: widgets/keyhelp.py).

Over SSH nobody remembers bindings, and a manual nobody can read is a manual nobody has. This is a
`ModalScreen`, so it sits above the entire desktop including every window — the overlay pattern
architecture.md §4 reserves for true modals.

Post-P23 enhancement (2026-12-01) — the table is DERIVED, not hand-typed. The binding lines come
straight from `NhsdApp.BINDINGS` and `WorkspaceScreen.BINDINGS` at import, so this file cannot
again advertise a key the desktop does not bind (or bind a key it does not advertise): the old
hand-written table grew nine `alt+N` lines that read like ordinary workspace bindings while the
classic SSH wire — the wire NHSD actually runs on — cannot even carry that chord
(`architecture/07`, §0 P7 addendum: ESC-then-digit arrives as the bare digit, and nothing binds
bare digits on the desktop; the same table's `ctrl+pageup`/`ctrl+pagedown` pair is the real door,
verified by the owner on solaris). The derived lines therefore carry one honest annotation on the
`alt+digit` family, and everything that is *not* a class binding — the palette's instance key, the
framework copy key, the terminal surface's `_on_key` chords, mouse doors — stays in `_EXTRA_HELP`
below, where the same import-time rule holds and
`tests/test_wm.py::test_every_documented_key_is_actually_bound` still fails the drift case.

The (binding key, description) pairs stay literal binding identifiers so that pin can verify them
literally; `KEY_DISPLAY` turns them into what a human should read. §11 P21: the *descriptions* are
the marked UI surface (binding descriptions and key-help text); the key column is the binding
identifier itself and is never marked. Resolved once at import with the process's locale —
the same rule as every class-level `Binding` description in the shell, and now literally the same
strings: a derived line re-uses the binding's own already-marked description.
"""

from __future__ import annotations

import re

from rich.markup import escape
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Static

from nhsd.util.i18n import _

#: The grouped line's template: the family's range arrives as a *data slot* (§11 P23's
#: whole-sentence rule — the sentence is one msgid, the range is computed from the derived keys,
#: and `alt+1..9` never appears as a hand-typed key column that could outlive its binding).
_ALT_DIGIT_LINE = _(
    "workspace jump {range} — kitty-protocol terminals only; over SSH use ctrl+pageup / ctrl+pagedown"
)

_ALT_DIGIT = re.compile(r"alt\+\d\Z")


def _derived_lines() -> list[tuple[str, str]]:
    """Every class binding the desktop answers to, in BINDINGS order, with its own description.

    Importing the two owners *here* (module body, once) is what keeps the overlay's key column
    honest: there is no second list of keys in this file to drift. `shell/workspace.py` imports
    this module lazily (see the note at its imports), so keyhelp → workspace → (its own deps) is
    the only direction the graph runs.

    The `alt+digit` family is grouped onto ONE line after the first member is seen — the tiling
    table's established compression (§11 P20's note: one line per chord pushes this overlay
    further past the 80×24 floor) — and the grouped line still names no key by hand: the range
    slot is computed from the family actually derived.
    """
    from nhsd.app import NhsdApp
    from nhsd.shell.workspace import WorkspaceScreen

    lines: list[tuple[str, str]] = []
    seen: set[str] = set()
    alt_digits: list[str] = []
    for screen in (NhsdApp, WorkspaceScreen):
        for binding in screen.BINDINGS:
            if not binding.description or binding.key in seen:
                continue  # keyless or undocumented (`show=False` style rows) are not doors
            seen.add(binding.key)
            if _ALT_DIGIT.match(binding.key):
                alt_digits.append(binding.key)
                if len(alt_digits) == 1:
                    # Placeholder; the real range lands after the pass below.
                    lines.append((binding.key, ""))
                continue
            lines.append((binding.key, binding.description))
    if alt_digits:
        digits = sorted(int(key.split("+")[1]) for key in alt_digits)
        if len(digits) == 1:
            span = f"alt+{digits[0]}"
        elif digits == list(range(digits[0], digits[-1] + 1)):
            span = f"alt+{digits[0]}–alt+{digits[-1]}"
        else:
            span = ", ".join(f"alt+{digit}" for digit in digits)
        first = alt_digits[0]
        lines[lines.index((first, ""))] = (first, _ALT_DIGIT_LINE.format(range=span))
    return lines


#: The lines no class BINDINGS list can carry, named with why each is here instead of derived:
#:
#: * `ctrl+p` — textual adds the palette key to the *instance* when the command palette is
#:   enabled (§11 P3); it is exactly as real as a class binding and lives one layer down.
#: * `ctrl+c` — the framework copy key, live whenever a text widget or a mouse selection owns
#:   it (P9; bounded OSC 52 out of the seam either way).
#: * the four `shift+` chords — the screen-model terminal's `_on_key` scrollback doors (P11: the
#:   surface *is* the keyboard there, no Binding objects; the other half of "actually bound").
#: * the click/drag doors — §7 keeps the mouse optional, but the affordances are real, and the
#:   taskbar's new `[n]` workspace chips are this chunk's discovery mechanism for switching.
#:
#: `KeyHelpScreen`'s own `escape` is not iterated: this overlay describes it richer than the
#: binding label ("close this help or a prompt"), and the key it maps is the same one the pin
#: checks.
_EXTRA_HELP: tuple[tuple[str, str], ...] = (
    ("ctrl+p", _("command palette — open any app")),
    ("ctrl+c", _("copy selected text to the terminal clipboard")),
    ("shift+pageup", _("terminal: scroll back a page")),
    ("shift+pagedown", _("terminal: scroll forward a page")),
    ("shift+home", _("terminal: oldest held line")),
    ("shift+end", _("terminal: back to live")),
    ("escape", _("close this help or a prompt")),
    ("drag title bar", _("move a window")),
    ("drag bottom-right corner", _("resize a window")),
    ("click x in the title bar", _("close a window")),
    ("click a taskbar workspace number", _("switch workspace — the same door as ctrl+pageup / ctrl+pagedown")),
)

#: The rendered table: derived first (so `q`, NhsdApp's only binding, stays line one), then the
#: extras that no BINDINGS list owns. Keys already derived are never duplicated here.
_DERIVED = _derived_lines()
KEY_HELP: list[tuple[str, str]] = _DERIVED + [
    (key, what) for key, what in _EXTRA_HELP if key not in {derived for derived, _ in _DERIVED}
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
