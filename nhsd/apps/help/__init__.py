"""The Help app (C4 of the keybind/palette rethink, 2026-12-09).

Ruling R1 replaces the `?` **overlay** with this window: the desktop's key sheet becomes an ordinary
registered application, reached from the palette (`? Help` is the row `AppCommandProvider` builds
from this one `APPS` line, exactly as for every other app) and from the `?` chord, whose destination
changed and whose key did not. §3's two places are all this took: the subpackage here, and one line
in `apps/registry.py`; the palette, the start menu, the tiles and `DesktopContext.open_app` needed
no edit, which is what the P3 gate keeps proving.

`AppSpec(key="?")` is the app's half of §3's two-places rule and the desktop's half is the matching
`open_app('help')` rail in `shell/actions.py` — the same split `terminal`/`ctrl+t` has always used,
so the chord reaches this window through the ordinary generated binding and nothing in
`shell/workspace.py` had to learn that Help exists. `widgets/keyhelp.py` is gone with the modal it
rendered; the *table* it derived moved to `shell/actions.py` (R3), where this view reads it.

The window declares its own geometry the way the Control Panel and the IDE do, because a 17-cell tab
rail beside a column that must hold `ctrl+shift+pagedown` cannot be read inside the WM's 48×12
default. Measured at the shipped `(76, 22)`: the content area is 74×19, the pane is 57 wide and the
body 55, which prints every desktop key whole and the 17 binding lines unbroken — only the three
longest prose extras (`ctrl+c`, `escape`, `maximise`) fold to a second line, and the sheet's 31
lines scroll in the 19-row pane (the degradation `render_sheet` documents). 22 rows is what lets the
heading, the rail and thirteen key lines sit on screen together. The WM's clamp keeps both honest on
a smaller terminal, and the pane degrades by wrapping rather than dropping words (§7's floor;
`tests/test_help.py` proves the clamped and tiled cases).

No service, no subprocess, no timer, no new interval: every tab re-reads tables that already exist
(`GLOBAL`/`APPS`/the terminal surface's encode tables/`keys.map`), which is the only reason the
sheet can never disagree with the desktop — and `tests/test_help.py` is the drift guard that makes
that a test rather than a claim (§8's consumers-react rule is the one subscription this view has:
the window manager's existing `windows_changed`).
"""

from nhsd.apps import AppSpec
from nhsd.apps.help.view import HelpView, TABS

TITLE = HelpView.window_title


def create(desktop) -> HelpView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    The context's `wm` is how the "This window" tab reaches the focus stack and `config.keys.map` is
    how the "Remap" tab reaches the user's overrides — both are the desktop's own objects, read
    through the one hand an app is given; nothing is fetched from the app layer or the filesystem.
    """
    return HelpView(desktop)


SPEC = AppSpec(
    id="help",
    title=TITLE,
    category="system",
    glyphs=("h", "?"),  # (collapsed, expanded): the palette reads this as `? Help`
    factory=create,
    default_size=(76, 22),  # audited override, the panel/IDE reason: the parts do not fit 48×12
    singleton=True,  # re-opening focuses the existing window — and makes `?` idempotent with it
    # C4 ruling R1: the chord survives, its destination changes (overlay → this app). Spelled the
    # way every binding table in the codebase spells it, because `Binding` stores its key string
    # verbatim (measured: `Binding("?").key == "?"`, which the driver never sends — a printable
    # arrives as `question_mark`) and §3's both-directions pin in `tests/test_registry.py` compares
    # this field against the generated `Binding.key`. The old `show_key_help` row used the same
    # identifier, so the generated table is unchanged but for the action this key now names.
    key="question_mark",
)

__all__ = ["SPEC", "TABS", "TITLE", "HelpView", "create"]
