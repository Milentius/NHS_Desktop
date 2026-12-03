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
percent, no ±. Every action has a key; the buttons are the optional mouse door
onto the same state machine and fold away below the size the display itself needs,
so the keyboard keeps working down to the WM's 32×8 window minimum (§14).

**The 2026-12-03 layout rebuild.** The owner saw this app next to Windows Calculator and
named the gap: the core was right, the *layout* was a text list where a calculator has a grid of
keys. The pad is now a real 4-column × 5-row grid of bordered cells (`PAD_ROWS` below) with the
operators down the right column in Windows' own order, and the flat list that used to be the only
shape survives as the fold for windows too short for the grid (`COMPACT_ROWS` … `GRID_ROWS`); the
fold all the way away (keyboard and display alone, below `COMPACT_ROWS`) is untouched, because the
compact window is a future feature and it has to keep working. The grid's room is **declared by the
app's `SPEC` line** (`default_size=(48, 24)`, §14's audited override mechanism) and clamped by the
WM — the view never resizes its own window, because a view that asks after `mount` can be overruled
by `WindowManager.open`'s own apply without seeing an event that says so; measured, and recorded in
`architecture/development-notes.md` (2026-12-03). History joins as the one thing the
owner added to his own spec: **the last ten calculations, in memory only** — no file, no session
field, nothing on disk (§8's bounded RAM; and the reason the view trims a plain list instead of
importing `collections.deque` is that §9's import pin in `tests/test_calculator.py` is a guard a
layout change does not get to widen).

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
from textual.binding import Binding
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


#: The grid the owner asked for: four columns, five rows, every cell a key. Each entry is
#: `(label, cells)`, and `cells` is the width the key takes in its row, so a span is declared
#: here instead of left as a gap someone has to remember. The shape is Windows Calculator's,
#: minus everything the owner refused (no memory keys, no ±, no percent, no scientific): chrome
#: across the top, the four operators and equals down the right column in Windows' own order
#: (`÷ × − + =`), the digits in the 7-8-9 / 4-5-6 / 1-2-3 pyramid, and `0 . =` along the bottom.
#: Two cells are doubles — `C`, the key a hand finds in a hurry, and `0`, wide on every hardware
#: calculator — which is what lets eighteen keys fill twenty cells with no empty square and no
#: fifth function invented to fill one.
PAD_COLUMNS = 4
PAD_ROWS: tuple[tuple[tuple[str, int], ...], ...] = (
    (("C", 2), ("⌫", 1), ("÷", 1)),
    (("7", 1), ("8", 1), ("9", 1), ("×", 1)),
    (("4", 1), ("5", 1), ("6", 1), ("−", 1)),
    (("1", 1), ("2", 1), ("3", 1), ("+", 1)),
    (("0", 2), (".", 1), ("=", 1)),
)

#: Button label → the key the click presses. The display glyphs (`÷ × −`) map to
#: the ASCII characters the choke accepts; `⌫` is the backspace key. This table *is* the
#: contract: a click and a keystroke are one door, so the grid adds no behaviour (§7).
PAD_KEYS = {
    "÷": "/", "×": "*", "−": "-", "⌫": "backspace", "C": "c", "=": "enter",
}

#: Content heights the three shapes are chosen by. Below `COMPACT_ROWS` the pad folds away
#: entirely and the keyboard alone carries the window down to the WM's 32×8 floor (2 display
#: rows + 5 flat pad rows + 1 hint = 8) — the pre-2026-12-03 behaviour, unchanged, because the
#: compact window is a feature the owner wants to keep working. From `COMPACT_ROWS` the *folded
#: text pad* shows: the layout that used to be the only one. At `GRID_ROWS` the bordered grid
#: fits (2 display + 5 × 3 grid rows + 1 hint = 18).
COMPACT_ROWS = 8
GRID_ROWS = 18

#: History: ten settled results kept, three of them shown, in memory and nowhere else (§8).
HISTORY_LIMIT = 10
HISTORY_ROWS = 3

#: `h` toggles the strip. It is not calculator input (the §9 tables reject it) and the desktop
#: binds plain `h` nowhere, so claiming it shadows nothing; `ctrl+h` is the spelling that means
#: backspace on a classic wire, which is why the binding is the bare key (§0 P6's lesson).
HISTORY_KEY = "h"

#: The window this layout needs, in the WM's outer units (three chrome rows included): 3 + 2 display
#: + 15 grid + 1 hint + 3 history = 24, and 48 across so each of the four columns is 11 cells —
#: near-square keys at three rows tall. The view does not ask for it and never resizes anything: the
#: app's `SPEC` line declares it as `default_size` (`apps/calculator/__init__.py`), which is §14's
#: audited mechanism for an app whose parts do not fit the 48×12 frame, and `WindowManager.open`
#: clamps it against the 32×8 floor and the desktop area like every other geometry request. The fold
#: constants above are what a smaller (or user-shrunk) window gets.
GRID_WINDOW = (48, 24)

HINT = _("0-9 . + - * / · enter = · c/esc clear · backspace")
#: The grid labels every key, so the hint line is free to carry what the grid cannot say.
GRID_HINT = _("h history · enter = · c/esc clear · ⌫ del")


class CalculatorView(Vertical):
    """The window body: two display lines, the history strip, and a grid of keys.

    The view is its own keyboard target — `initial_focus()` answers with `self`,
    so `Window.focus_content` hands it the keys directly, and the buttons are
    `can_focus=False` (they are mouse doors only; a focused button would steal
    `enter` from equals). That is also why a grid cell lights up on hover and on the button's
    own pressed state rather than on focus: the keyboard belongs to the body, which is exactly
    what keeps every key working as a key. Keys the calculator is not — `?`, `tab`, `q` — are
    left un-stopped so the desktop keeps its bindings while this window is focused. `h` is the
    one key the view claims for itself, and §9's tables reject it, so it takes nothing away.
    """

    window_title = _("Calculator")

    #: Only the live tests read these; they make each shape assertable.
    compact = var(False)
    grid = var(False)
    history_open = var(False)
    history_shown = var(False)

    BINDINGS = [Binding(HISTORY_KEY, "toggle_history", _("Calculator history"))]

    DEFAULT_CSS = """
    CalculatorView {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
    }
    CalculatorView > #calc-expression {
        height: 1;
        color: $text-muted;
        text-align: right;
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
    CalculatorView > #calc-history {
        height: auto;
        display: none;
        color: $text-muted;
    }
    CalculatorView > #calc-pad {
        height: auto;
    }
    CalculatorView > #calc-pad > Horizontal {
        height: 1;
    }
    /* The folded shape, which is the app as it was before 2026-12-03: one row per key, no
       border, five rows for the whole pad — what a window too short for the grid still gets. */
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
    /* The grid: a key is a bordered cell three rows tall, a spanned key twice as wide. Every
       colour is a theme role through a variable (§6: never a literal), so all five shipped
       themes — the 8-colour ANSI tier included — paint it without a special case. */
    CalculatorView.grid > #calc-pad > Horizontal {
        height: 3;
    }
    CalculatorView.grid #calc-pad Button {
        height: 3;
        border: tall $surface-lighten-1;
        background: $surface;
    }
    CalculatorView.grid #calc-pad Button:hover {
        border: tall $primary;
        background: $primary;
        color: $text;
    }
    CalculatorView.grid #calc-pad Button.-active {
        background: $primary-darken-2;
    }
    CalculatorView.grid #calc-pad Button.span {
        width: 2fr;
    }
    CalculatorView.history > #calc-history {
        display: block;
    }
    CalculatorView > #calc-hint {
        height: 1;
        color: $text-muted;
    }
    CalculatorView.compact > #calc-pad,
    CalculatorView.compact > #calc-hint,
    CalculatorView.compact > #calc-history {
        display: none;
    }
    """

    def __init__(self, model: Optional[CalculatorModel] = None) -> None:
        super().__init__()
        self.model = model if model is not None else CalculatorModel()
        self.can_focus = True
        #: The last ten settled results, oldest first, as `"2 + 2 = 4"`. A trimmed list rather
        #: than `collections.deque(maxlen=10)`, deliberately: `tests/test_calculator.py` pins this
        #: package's whole import surface (§9), and a layout change does not get to widen that
        #: guard for a one-line convenience. Same guarantee, one less import — bounded length, in
        #: memory, written nowhere.
        self.history: list[str] = []
        self._settled_line = ""

    def initial_focus(self) -> "CalculatorView":
        """The body takes the keys itself (§4's chooser hook); the buttons never do."""
        return self

    def compose(self):
        yield Static("", id="calc-expression")
        yield Static(self.model.entry, id="calc-entry")
        yield Static("", id="calc-history")
        with Vertical(id="calc-pad"):
            for row in PAD_ROWS:
                with Horizontal():
                    for label, cells in row:
                        # No widget ids: the unicode labels would not survive a CSS
                        # selector; the handler reads `event.button.label` instead.
                        # `can_focus` is an attribute, not a Button constructor
                        # argument (8.2.8) — and a focusable button would steal
                        # `enter` from the equals key this app answers itself.
                        button = Button(label)
                        button.can_focus = False
                        if cells > 1:
                            # A span is a CSS width, not a second widget: the row stays four
                            # cells across, so the columns line up with every other row.
                            button.add_class("span")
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

    def action_toggle_history(self) -> None:
        """`h`: the strip is there, or it is not. What it shows is what fits."""
        self.history_open = not self.history_open
        self._apply_size(self.size)

    def watch_compact(self, compact: bool) -> None:
        self.set_class(compact, "compact")

    def watch_grid(self, grid: bool) -> None:
        self.set_class(grid, "grid")

    def watch_history_shown(self, shown: bool) -> None:
        self.set_class(shown, "history")
        if self.is_mounted:
            self._paint_history()

    def _recheck(self) -> None:
        """Re-read the settled size after the compositor finished (see `on_mount`)."""
        self._apply_size(self.size)

    def _apply_size(self, size) -> None:
        """Pick the shape this height can carry, and the hint line that goes with it."""
        height = size.height
        self.compact = height < COMPACT_ROWS
        self.grid = height >= GRID_ROWS
        self.history_shown = self.history_open and height >= GRID_ROWS + HISTORY_ROWS
        if not self.is_mounted:
            return
        self.query_one("#calc-hint", Static).update(escape(GRID_HINT if self.grid else HINT))
        self._paint_history()

    def _sync(self) -> None:
        """Repaint both lines from the model. Keys are O(1); no batching needed (§8)."""
        entry = self.query_one("#calc-entry", Static)
        expression = self.query_one("#calc-expression", Static)
        entry.update(escape(self.model.entry))
        entry.set_class(self.model.error, "error")
        expression.update(escape(self.model.expression))
        self._collect_history()
        self._paint_history()

    # -- history: ten lines, in memory (§8's bound, the owner's no-disk rule) ------------

    def history_lines(self) -> list[str]:
        """The stored calculations, newest first — the order the strip shows them in."""
        return list(reversed(self.history))

    def _collect_history(self) -> None:
        """One settled equals is one history line, and ten lines is all any window keeps.

        The trigger is the model's own settled line, which ends with `=` only after `equals`: an
        error answers in words, so a refused divide records nothing, and a repaint of the same
        settled line (a resize, an ignored key) is not a second calculation. The cap is a trim, so
        a session of a thousand calculations still holds ten strings — the §8 "never grow
        unbounded" rule applied to a feature that is explicitly not allowed to reach the disk.
        """
        line = self.model.expression
        if not line.endswith("="):
            self._settled_line = ""
            return
        if line == self._settled_line:
            return
        self._settled_line = line
        self.history.append(f"{line} {self.model.entry}")
        if len(self.history) > HISTORY_LIMIT:
            del self.history[: len(self.history) - HISTORY_LIMIT]

    def _paint_history(self) -> None:
        """The strip: newest first, three rows, and an honest line when there is nothing to show."""
        strip = self.query_one("#calc-history", Static)
        if not self.history_shown:
            strip.update("")
            return
        if not self.history:
            strip.update(escape(_("no calculations yet · h hides this")))
            return
        lines = self.history_lines()[:HISTORY_ROWS]
        if len(self.history) > HISTORY_ROWS:
            lines[HISTORY_ROWS - 1] = _("+{count} earlier").format(
                count=len(self.history) - (HISTORY_ROWS - 1)
            )
        strip.update(escape("\n".join(lines)))
