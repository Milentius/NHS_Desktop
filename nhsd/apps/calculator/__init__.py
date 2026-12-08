"""Calculator app (§11 post-release enhancement: the first app added through the full contract).

The subpackage is two of §2's allowed three files: this identity, and `view.py`
where the whole app lives — the `CalculatorModel` state machine and the window
body. No new service, no new dependency, no settings key: arithmetic is pure and
local, which is exactly what §3's two-place rule is for.

§9 owns the one design decision here that could have gone two ways: **the app
evaluates arithmetic, never Python**. There is no `eval`/`exec`/`compile`/`ast`
anywhere — the input is a keystroke-keyed state machine over `decimal.Decimal`
(see the module docstring of `view.py` for the full rule and its citation), so a
Python-shaped payload is *rejected as input* by construction, not by filtering.

The category is `tools` — the registry's key that the start menu already renders
as **Utilities** (`widgets/startmenu.CATEGORY_LABELS`: `("tools", _("Utilities"))`),
the same family `files`/`search`/`terminal`/`editor`/`ide` declare. A literal
`"Utilities"` category would have landed in the menu's fallback bucket and been a
second spelling of one taxonomy; a new bucket would have made this app touch a
third place (§3's rule).
"""

from nhsd.apps import AppSpec
from nhsd.apps.calculator.view import GRID_WINDOW, CalculatorModel, CalculatorView

TITLE = CalculatorView.window_title


def create(desktop) -> CalculatorView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    The calculator receives nothing it uses: it reads no service and no config —
    its whole world is the window. The parameter is the contract, not a dependency.
    """
    return CalculatorView()


SPEC = AppSpec(
    id="calculator",
    title=TITLE,
    category="tools",  # start menu label: "Utilities" (see the module docstring)
    glyphs=("c", "="),
    factory=create,
    default_size=GRID_WINDOW,  # (48, 24) — §14's audited override, see the note below
    # min_size stays None (§14's 32×8 floor). default_size is §14's *audited override*: the 4×5 grid
    # of bordered keys, the two display lines and the history strip need 3 + 2 + 15 + 1 + 3 = 24 rows,
    # which the WM's 48×12 default cannot carry — so this app joins `ide`/`settings`/`terminal`/
    # `editor` in `test_registry.py`'s named list rather than pretending the parts fit. The number is
    # the view's own (`GRID_WINDOW`), so the layout and the declaration cannot drift apart, and the
    # WM's clamp still has the last word: an 80×24 desktop gives 48×21, the grid still fits, and the
    # view folds to the text pad below `GRID_ROWS` and to keyboard-only below `COMPACT_ROWS`
    # (measured in `tests/test_calculator.py`).
    key="",  # C2 ruling R1: `ctrl+@` freed — the palette (C3), the Start menu and the tiles open it
)

__all__ = ["SPEC", "TITLE", "CalculatorModel", "CalculatorView", "create"]
