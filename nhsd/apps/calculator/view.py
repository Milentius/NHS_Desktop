"""Calculator — the four-function app, keyboard-first (§11 post-release enhancement).

Two architecture rules own this file, and the view is built around them:

**§9 (security.md): this app evaluates ARITHMETIC, not Python.** No `eval`, no
`exec`, no `compile`, no `ast` walk of user text, no deserialiser — none of them
may ever appear here, because a calculator that evaluates its input is the exact
failure §9 lists under *untrusted input paths* (pasted text over SSH is an
attacker-controlled string). The design makes evaluation impossible instead of
filtered: `CalculatorModel` is an immediate-execution state machine fed **one key
press at a time** through fixed classification tables (`_CHARACTER_ACTIONS` /
`_NAMED_ACTIONS` below, dispatched by the explicit six-branch `press()`), and its
only arithmetic is `decimal.Decimal` add/subtract/multiply/divide between values
built from digit characters. A payload shaped like source code —
`__import__('os')`, `1+1; print(2)` — can therefore only arrive as individual
keystrokes; the characters that are not calculator input are *reported as
rejected* (the `FeedReport`), change nothing, and reach no evaluator at all.
`tests/test_calculator.py::SecurityTest` pins both halves: an AST scan of this
package, and the payloads run through the live choke.

**§8 (performance.md): nothing here blocks the event loop.** By construction, not
by mitigation — one keystroke does one Decimal operation at 16-digit precision,
O(1), no I/O, no subprocess, no filesystem, no timer. This module imports no
`asyncio`/`subprocess`/`threading`/`time`, and the test file guards it
statically; the rule stays absolute even where the work is trivial.

Owner spec, deliberately boring and implemented exactly: digits, `+ - * /`,
equals, clear, decimal point, backspace. No memory keys, no scientific mode, no
history. Every action has a key; the buttons are the optional mouse door onto the
same state machine and fold away below the size the display itself needs, so the
keyboard keeps working down to the WM's 32×8 window minimum (§14).

Floating point is the owner's named defect: **0.1 + 0.2 must show 0.3**. It does,
because entry text is converted with `Decimal("0.1")` — from digits, never from a
`float` — and the result of any operation is normalised for display
(`format(value, "f")`, trailing zeros folded away).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, DivisionByZero, InvalidOperation
from typing import Optional

from rich.markup import escape
from textual import events
from textual.containers import Horizontal, Vertical
from textual.reactive import var
from textual.widgets import Button, Static

from nhsd.util.i18n import _

#: Arithmetic domain: one fixed Decimal context. `prec=16` is the display budget,
#: not a safety margin — every shown result fits the 30-column minimum window,
#: and traps stay at the defaults so a zero divide *raises* (§9's honest refusal)
#: into the model's one error state instead of producing `Infinity`.
_CONTEXT = Context(prec=16, rounding=ROUND_HALF_UP)

#: Entry cap: 15 characters, so even an all-nines entry plus sign fits any width
#: the WM can hand the window (§14's 32×8 minimum leaves 30 content columns).
MAX_ENTRY_CHARS = 15
#: Result cap: `format(value, "f")` of a 16-digit context value is ≤ 17 glyphs
#: (sign + 16 digits); a tiny quotient like 1e-15/3 expands longer, so the
#: formatter truncates at the entry cap rather than overflow the display.
MAX_RESULT_CHARS = 15

#: The operator glyphs the display uses (the buttons share them — one table).
OPERATOR_GLYPHS = {"+": "+", "-": "−", "*": "×", "/": "÷"}


@dataclass(frozen=True)
class FeedReport:
    """What one arbitrary string did to the calculator — §9's rejection, made visible.

    `applied` names the state transitions actually performed, `ignored` counts the
    valid calculator keys that had nothing to do in the current state (a second
    decimal point, any key while errored), and `rejected` collects the characters
    that are not calculator input at all. A Python-shaped payload lands in
    `rejected`, never in any evaluator, and never raises.
    """

    applied: tuple[str, ...] = ()
    ignored: tuple[str, ...] = ()
    rejected: tuple[str, ...] = ()

    @property
    def clean(self) -> bool:
        """True when every character was calculator input — nothing was rejected."""
        return not self.rejected


class CalculatorModel:
    """The whole app's arithmetic: an immediate-execution state machine.

    Classic four-function semantics: an operator chains (`2 + 3 * 4 =` computes
    `(2+3)*4`, no precedence — that is what a four-function calculator is), a
    second operator replaces the pending one, equals settles the result into the
    entry, and any key after equals starts fresh — except a new operator, which
    continues from the result. A zero divide moves the model into `error`, whose
    one way out is `clear`; the error *displays* as words, never as a crash and
    never as `Infinity`.

    There is deliberately **no repeat-equals and no expression history**: the
    owner spec names the feature set closed ("no memory keys, no scientific
    mode, no history"), and the choke table below is the only way in.
    """

    def __init__(self) -> None:
        self.clear()

    # -- state ----------------------------------------------------------------------

    def clear(self) -> bool:
        """C / esc: the one reset, and the one exit from the error state."""
        self._entry = "0"
        self._pending: Optional[tuple[Decimal, str]] = None
        self._fresh = True          # the next digit starts a new entry
        self._settled_line = ""     # "2 + 3 =" after equals, until the next keystroke
        self._error = False
        return True

    @property
    def entry(self) -> str:
        """The big display line: what is being typed, or the last result."""
        return _("Error") if self._error else self._entry

    @property
    def expression(self) -> str:
        """The small display line: the pending expression, or the error's words."""
        if self._error:
            return _("Cannot divide by zero")
        if self._settled_line:
            return self._settled_line
        if self._pending is not None:
            value, operator = self._pending
            return f"{_format(value)} {OPERATOR_GLYPHS[operator]}"
        return ""

    @property
    def error(self) -> bool:
        return self._error

    # -- the choke (§9): every input route below maps one key to one state step -------

    def digit(self, digit: str) -> bool:
        if self._error:
            return False
        if self._fresh:
            self._entry = digit
            self._fresh = False
            self._settled_line = ""
        elif self._entry == "0":
            self._entry = digit  # leading zeros type away; a typed "0" keeps "0"
        elif len(self._entry) >= MAX_ENTRY_CHARS:
            return False  # capped: a valid key with no room left is ignored, never overflowed
        else:
            self._entry += digit
        return True

    def dot(self) -> bool:
        if self._error:
            return False
        if self._fresh:
            self._entry = "0."
            self._fresh = False
            self._settled_line = ""
        elif "." in self._entry:
            return False  # a second decimal point is inert, the classic behaviour
        elif len(self._entry) >= MAX_ENTRY_CHARS:
            return False
        else:
            self._entry += "."
        return True

    def operator(self, operator: str) -> bool:
        if self._error:
            return False
        if self._pending is None or self._fresh:
            # Either the first operator of a calculation, or a replacement while one
            # is already pending (`5 + *` continues from 5 with `*`).
            value = self._settled_value() if self._pending is None else self._pending[0]
        else:
            value = self._chained_total()
            if value is None:
                return True  # the chain raised the zero-divide error; state now says it
        self._pending = (value, operator)
        self._fresh = True
        self._settled_line = ""
        return True

    def equals(self) -> bool:
        if self._error:
            return False
        if self._pending is None:
            # `2 =` answers 2 and shows the line; no second mechanism, no repeat store.
            self._settled_line = f"{_format(self._settled_value())} ="
            self._fresh = True
            return True
        value, operator = self._pending
        shown = _format(value)
        operand = self._decimal()
        total = self._chained_total()
        if total is None:
            return True  # error state set by _chained_total
        self._settled_line = f"{shown} {OPERATOR_GLYPHS[operator]} {_format(operand)} ="
        self._entry = _format(total)
        self._pending = None
        self._fresh = True
        return True

    def backspace(self) -> bool:
        if self._error:
            return False  # clear is the error's one way out; there is no "last entry" to delete
        if self._fresh:
            return False  # a settled result or a bare pending operator edits nothing
        if len(self._entry) <= 1:
            self._entry = "0"
        else:
            self._entry = self._entry[:-1]
            if self._entry in ("", "-"):
                self._entry = "0"
        return True

    # -- internals --------------------------------------------------------------------

    def _decimal(self) -> Decimal:
        """Entry text → Decimal, *from digits* (never `float(entry)`, never `eval`).

        The tables below guarantee the grammar: `digit`/`dot` are the only keys
        that extend the entry, so it is always `-?\\d+(\\.\\d*)?` or a settled
        formatted result. A lone "-" or "." cannot be typed; they would read 0.
        """
        entry = self._entry
        if entry in ("", "-", ".", "-."):
            return Decimal(0)
        return Decimal(entry)

    def _settled_value(self) -> Decimal:
        return self._decimal()

    def _chained_total(self) -> Optional[Decimal]:
        """Apply the pending operation; a refused divide leaves the model in `error`."""
        assert self._pending is not None
        value, operator = self._pending
        operand = self._decimal()
        try:
            if operator == "+":
                return _CONTEXT.add(value, operand)
            if operator == "-":
                return _CONTEXT.subtract(value, operand)
            if operator == "*":
                return _CONTEXT.multiply(value, operand)
            if operand == 0:
                raise DivisionByZero  # the refusal is the design, not a catch
            return _CONTEXT.divide(value, operand)
        except (DivisionByZero, InvalidOperation):
            self._pending = None
            self._settled_line = ""
            self._error = True
            return None


def _format(value: Decimal) -> str:
    """Display a Decimal without float artifacts and without exponent noise.

    `0.3000000000000000` normalises to `0.3`; `Decimal("100").normalize()` is
    `1E+2`, so the result is rendered with format `'f'` (fixed notation) rather
    than `str`. A very small quotient expands past the display cap — then it is
    truncated to the cap, the honest "shown precision" of a fixed-cell
    calculator, rather than overflowing a 30-column window.
    """
    normalised = value.normalize()
    text = format(normalised, "f")
    if len(text) > MAX_RESULT_CHARS:
        text = format(value, "f")[:MAX_RESULT_CHARS]
    return text


#: The input choke's whole vocabulary (§9): character or key name → model call.
#: Anything outside this table is not calculator input and is *rejected* —
#: letters, parentheses, quotes, semicolons, spaces. There is no fallback branch
#: that could interpret text, because there is nothing that interprets text.
_CHARACTER_ACTIONS: dict[str, tuple[str, str]] = {
    **{digit: ("digit", digit) for digit in "0123456789"},
    ".": ("dot", ""),
    "+": ("operator", "+"),
    "-": ("operator", "-"),
    "*": ("operator", "*"),
    "/": ("operator", "/"),
    "=": ("equals", ""),
    "c": ("clear", ""),
    "C": ("clear", ""),  # shift+c is the same physical door (esc and c both clear)
}

#: Named keys (no printable character, or a character that is not an operator).
_NAMED_ACTIONS: dict[str, tuple[str, str]] = {
    "full_stop": ("dot", ""),
    "decimal_point": ("dot", ""),
    "plus": ("operator", "+"),
    "minus": ("operator", "-"),
    "hyphen_minus": ("operator", "-"),
    "asterisk": ("operator", "*"),
    "star": ("operator", "*"),
    "slash": ("operator", "/"),
    "solidus": ("operator", "/"),
    "equals_sign": ("equals", ""),
    "enter": ("equals", ""),
    "kp_enter": ("equals", ""),
    "escape": ("clear", ""),
    "backspace": ("backspace", ""),
}


def classify(key: str, character: Optional[str] = None) -> Optional[tuple[str, str]]:
    """One key event → (model method, argument), or None when it is not input.

    The character wins when it exists (classic wires deliver the raw glyph), the
    key name covers the characterless chords (`enter`, `escape`, …). Classification
    is total and pure — no exception path, no execution path, just a table lookup.
    """
    if character:
        found = _CHARACTER_ACTIONS.get(character)
        if found is not None:
            return found
    return _NAMED_ACTIONS.get(key)


def press(model: CalculatorModel, key: str, character: Optional[str] = None) -> str:
    """Route one key to the model. Returns `applied` / `ignored` / `rejected`.

    The six branches below are the *entire* reach of user input: an explicit
    table, not a `getattr` lookup — a guard can then forbid name-based dispatch
    in this package outright, and the reader sees every destination at once (§9).
    """
    action = classify(key, character)
    if action is None:
        return "rejected"
    method, argument = action
    if method == "digit":
        ok = model.digit(argument)
    elif method == "dot":
        ok = model.dot()
    elif method == "operator":
        ok = model.operator(argument)
    elif method == "equals":
        ok = model.equals()
    elif method == "clear":
        ok = model.clear()
    elif method == "backspace":
        ok = model.backspace()
    else:  # pragma: no cover - the tables above are the only source of names
        raise AssertionError(f"unknown action {method!r}")
    return "applied" if ok else "ignored"


def feed(model: CalculatorModel, text: str) -> FeedReport:
    """Run an arbitrary string through the choke, one key at a time (§9's test surface).

    This is what makes the security property *pinnable*: any input, however
    shaped, only ever becomes a sequence of table lookups. The report says which
    characters were rejected, and the model's invariant afterwards is checkable —
    the entry remains digit-grammar, or the display is the designed error.
    """
    applied: list[str] = []
    ignored: list[str] = []
    rejected: list[str] = []
    for character in text:
        outcome = press(model, character, character)
        if outcome == "rejected":
            rejected.append(character)
        elif outcome == "ignored":
            ignored.append(character)
        else:
            applied.append(character)
    return FeedReport(tuple(applied), tuple(ignored), tuple(rejected))


#: The button pad: the same feature set, mouse-sized. Every entry maps through
#: `PAD_KEYS` to a keystroke, so a click and a key are the same door (§7).
PAD_ROWS: tuple[tuple[str, ...], ...] = (
    ("7", "8", "9", "÷"),
    ("4", "5", "6", "×"),
    ("1", "2", "3", "−"),
    ("0", ".", "=", "+"),
    ("C", "⌫"),
)

#: Button label → the key the click presses. The display glyphs (`÷ × −`) map to
#: the ASCII characters the choke accepts; `⌫` is the backspace key.
PAD_KEYS = {
    "÷": "/", "×": "*", "−": "-", "⌫": "backspace", "C": "c", "=": "enter",
}

#: The view compacts (pad and hint fold away, keyboard stays whole) below this
#: content height: 2 display rows + 5 pad rows + 1 hint = 8.
COMPACT_ROWS = 8

HINT = _("0-9 . + - * / · enter = · c/esc clear · backspace")


class CalculatorView(Vertical):
    """The window body: expression line, display line, and the button pad.

    The view is its own keyboard target — `initial_focus()` answers with `self`,
    so `Window.focus_content` hands it the keys directly, and the buttons are
    `can_focus=False` (they are mouse doors only; a focused button would steal
    `enter` from equals). Keys the calculator is not — `?`, `tab`, `q` — are left
    un-stopped so the desktop keeps its bindings while this window is focused.
    """

    window_title = _("Calculator")

    #: Only the live tests read it; it makes the compact switch assertable.
    compact = var(False)

    DEFAULT_CSS = """
    CalculatorView {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
    }
    CalculatorView > #calc-expression {
        height: 1;
        color: $text-muted;
    }
    CalculatorView > #calc-entry {
        height: 1;
        text-align: right;
        text-style: bold;
    }
    CalculatorView > #calc-entry.error {
        color: $error;
        text-align: left;
    }
    CalculatorView > #calc-pad {
        height: auto;
    }
    CalculatorView > #calc-pad > Horizontal {
        height: 1;
    }
    CalculatorView #calc-pad Button {
        height: 1;
        width: 1fr;
        min-width: 3;
        margin: 0;
        padding: 0 1;
        border: none;
        background: $panel;
    }
    CalculatorView #calc-pad Button:hover {
        background: $primary;
    }
    CalculatorView > #calc-hint {
        height: 1;
        color: $text-muted;
    }
    CalculatorView.compact > #calc-pad,
    CalculatorView.compact > #calc-hint {
        display: none;
    }
    """

    def __init__(self, model: Optional[CalculatorModel] = None) -> None:
        super().__init__()
        self.model = model if model is not None else CalculatorModel()
        self.can_focus = True

    def initial_focus(self) -> "CalculatorView":
        """The body takes the keys itself (§4's chooser hook); the buttons never do."""
        return self

    def compose(self):
        yield Static("", id="calc-expression")
        yield Static(self.model.entry, id="calc-entry")
        with Vertical(id="calc-pad"):
            for row in PAD_ROWS:
                with Horizontal():
                    for label in row:
                        # No widget ids: the unicode labels would not survive a CSS
                        # selector; the handler reads `event.button.label` instead.
                        # `can_focus` is an attribute, not a Button constructor
                        # argument (8.2.8) — and a focusable button would steal
                        # `enter` from the equals key this app answers itself.
                        button = Button(label)
                        button.can_focus = False
                        yield button
        yield Static(HINT, id="calc-hint")

    def on_mount(self) -> None:
        # The fold is re-checked once the layout has *settled*: mounting inside a
        # window whose first size is provisional is exactly how a size-driven
        # `display: none` can latch (measured in `test_calculator.py`'s click
        # case) — `call_after_refresh` runs the re-read after the compositor
        # finishes, and `on_resize` keeps every later move live (§8: event-driven,
        # no timer). The same lesson `settings/view.py` records for its table.
        self._apply_size(self.size)
        self._sync()
        self.call_after_refresh(self._recheck)

    def on_resize(self, event: events.Resize) -> None:
        self._apply_size(event.size)

    def on_key(self, event: events.Key) -> None:
        outcome = press(self.model, event.key, event.character)
        if outcome == "rejected":
            return  # not the calculator's key: it belongs to the desktop (§7)
        event.stop()
        event.prevent_default()
        self._sync()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """A click presses the same key the keyboard would — one state machine (§1)."""
        label = str(event.button.label)
        key = PAD_KEYS.get(label, label)
        press(self.model, key, key)
        self._sync()

    def watch_compact(self, compact: bool) -> None:
        self.set_class(compact, "compact")

    def _recheck(self) -> None:
        """Re-read the settled size after the compositor finished (see `on_mount`)."""
        self._apply_size(self.size)

    def _apply_size(self, size) -> None:
        """Below `COMPACT_ROWS` the pad folds: the display and the keyboard remain."""
        self.compact = size.height < COMPACT_ROWS

    def _sync(self) -> None:
        """Repaint both lines from the model. Keys are O(1); no batching needed (§8)."""
        entry = self.query_one("#calc-entry", Static)
        expression = self.query_one("#calc-expression", Static)
        entry.update(escape(self.model.entry))
        entry.set_class(self.model.error, "error")
        expression.update(escape(self.model.expression))
