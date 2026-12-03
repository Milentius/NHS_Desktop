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
from nhsd.apps.calculator.view import CalculatorModel, CalculatorView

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
    # default_size/min_size stay None (§14): the WM decides, like every app whose
    # parts fit the confirmed frame — 48×12 opens the display plus the full pad,
    # and the view compacts to display-only at the 32×8 floor (`test_calculator.py`).
)

__all__ = ["SPEC", "TITLE", "CalculatorModel", "CalculatorView", "create"]
