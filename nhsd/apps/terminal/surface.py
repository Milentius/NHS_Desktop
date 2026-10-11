"""The terminal's screen surface (§11 P11: the model rendered as one bounded widget).

`TerminalView` (view.py) owns the pty session; this widget owns the **model** of what the
child paints: a `nhsd.term.Screen` fed by the `Parser`, drawn as a single widget — one
`Strip` per row, rows are cells, never per-cell widgets (§8). The rules this file exists
to honour, each with its owner cited:

* **diff before signal** (§8, §11 P11's "diff-before-signal style"): after every feed the
  surface compares the model's own `snapshot()` against what was last *shown* and calls
  `refresh()` only when it differs. Bytes that repaint nothing do not wake the compositor
  at all; Textual coalesces the refreshes that *are* made into one repaint per frame, so
  "at most once per frame" is the framework's ceiling, used, not reinvented (§7).
* **bounded by construction**: the grids are the model's fixed size (P10), the scrollback
  is a fixed ring fed through the model's documented `scroll_out_hook`, the attrs→Style
  cache clears wholesale when full (P10's width-cache rule), the colour-nearest cache is
  a capped dict, and the pending-bytes queue has a hard cap drained inline — nothing
  here grows with the child's verbosity (§8).
* **keys are classic bytes** (§7's P6/P7 lesson, restated by §11 P11): what the encoder
  emits is what a real terminal's wire can carry — `CR` for Enter, `ESC O A` for an arrow
  in DECCKM application mode, `ESC [ 1 ; 2 A` when a modifier is in play. The model's
  `?1`/`?2`/`?2004` states are *honoured* here, because P10 tracked them for exactly this
  ("key modifiers as they arrive" is which bytes the child must receive).
* **colour downgrades to the §6 tier** (§11 P11 Scope): the renderer maps the model's
  attrs onto the host's detected capability — palette-256 passes only at 256-and-up,
  truecolour only when detected, raw RGB is never produced below it (P6's standing wire
  rule, applied to the *child's* paints, not just the theme's).
"""

from __future__ import annotations

from collections import deque
from typing import Callable, Optional

from rich.cells import cell_len
from rich.color import Color as RichColor
from rich.color_triplet import ColorTriplet
from rich.segment import Segment
from rich.style import Style as RichStyle
from textual import events
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget

from nhsd.services.theme import Capability
from nhsd.term import DEFAULT, Attrs, Cell, Parser, Screen, is_rgb, palette_rgb, rgb_parts
from nhsd.util import osc52
from nhsd.term.attrs import (
    BLINK,
    BOLD,
    DIM,
    INVISIBLE,
    ITALIC,
    REVERSE,
    STRIKE,
    UNDERLINE,
)

#: Fixed-size scrollback ring in rows — the number §11 P11 asks the phase docs to record.
#: Rows are tuples of the model's frozen `Cell`s, so a row costs a column-width pointer
#: array: enough history to scroll back through `ls -l`, small enough that 2000 rows of
#: wide glyphs plus attributes are a rounding error beside the grids the model keeps.
SCROLLBACK_ROWS = 2000

#: Bytes the queue may hold beyond the current event before the pump drains one bounded
#: slice synchronously instead of queueing further (§8: pending output is bounded; bytes
#: are never dropped — a cap that ate the stream would corrupt the parser).
PENDING_CAP = 1 << 20  # 1 MiB

#: Bytes fed per hop. The pty reader hands the loop at most `CHUNK_BYTES` (64 KiB) per
#: readiness event, so one event is one hop of the same size: ~60 ms at P10's measured
#: 1.05 MB/s parse rate, with paint, keys and timers interleaving between hops (the
#: §11 P6 chunked-feed discipline, whose 256 KB hops reached ~490 ms spikes and shrank
#: until they did not).
FEED_SLICE = 65536

#: The attrs→Style conversion cache cap; wholesale clear past it (the P10 width-cache rule).
STYLE_CACHE_LIMIT = 4096

#: Cap on the RGB→nearest-palette cache (same rule).
NEAREST_CACHE_LIMIT = 4096

#: Timer period for a flood-drain hop (the overflow path only). One hop per event-loop
#: turn costs at most a slice; the period is a floor, not a poll — the timer stops the
#: moment the queue empties (§8: must stay event-driven, nothing ticks on a quiet grid).
PUMP_HOP_SECONDS = 0.005

#: The cursor is painted as the cell's rendition reversed — one style, legible at every
#: colour tier (an 8-colour terminal has no richer cursor colour to spend).
CURSOR_STYLE = RichStyle(reverse=True)

#: Key names the surface never forwards, whatever else it encodes. §11 P11: "no binding
#: is claimed below the terminal window that the desktop has promised globally" — these
#: chords belong to the desktop (P0 window cycling, P8 session menu, the priority
#: workspace pair), and the child must never receive a look-alike of a key the desktop owns.
NOT_FORWARDED = frozenset(
    {
        # `tab` itself IS forwarded: shell completion is the child's core business, and in
        # P7 the terminal's own Input already consumed tab (autocomplete) — measured, so
        # forwarding keeps the desktop's existing behaviour rather than claiming a key
        # that never reached its screen binding from inside a terminal window. `shift+tab`,
        # the desktop's reverse cycle, is no widget's chord today, and stays the desktop's.
        "shift+tab",
        "ctrl+delete",  # P8 session menu (the desktop's, whatever holds focus)
        "ctrl+pageup",  # workspace prev (priority screen binding anyway — pinned here too)
        "ctrl+pagedown",  # workspace next (as above)
    }
)

# -- the classic key table -------------------------------------------------------------
# Encodings taken from this box's own `infocmp xterm-256color` (the instrument P10 used
# for its charset table): unmodified keys land on the terminfo `k*` values, modified ones
# on the xterm `1;<mod>` family, `<mod>` = 1 + shift(1) + alt(2) + ctrl(4).

_SIMPLE: dict[str, bytes] = {
    "enter": b"\r",
    "tab": b"\t",
    "ctrl+i": b"\t",  # the classic wire's tab *is* 0x09 (§7: names are not keys)
    "backspace": b"\x7f",  # what every current terminal sends; kbs=^H is the legacy byte
    "ctrl+h": b"\x08",  # ...which the programs that claim it still get
    "escape": b"\x1b",
    "space": b" ",
    "shift+space": b" ",
}

#: base key name → (normal CSI sequence, DECCKM application sequence). Arrows are what
#: `?1` moves; home/end follow the same mode's SS3 reading (`khome`/`kend`-style claims).
_ARROW_LIKE: dict[str, tuple[bytes, Optional[bytes]]] = {
    "up": (b"\x1b[A", b"\x1bOA"),
    "down": (b"\x1b[B", b"\x1bOB"),
    "right": (b"\x1b[C", b"\x1bOC"),
    "left": (b"\x1b[D", b"\x1bOD"),
    "home": (b"\x1b[H", b"\x1bOH"),
    "end": (b"\x1b[F", b"\x1bOF"),
}

#: base key name → numeric parameter of the `CSI <n> ; <mod> ~` family (kdch1/kich1/kpp/knp).
_TILDE: dict[str, int] = {"insert": 2, "delete": 3, "pageup": 5, "pagedown": 6}

#: F1-F4: `ESC O P…S` unmodified, `CSI 1;<mod> P…S` modified — the split xterm makes.
_SS3: dict[str, bytes] = {"f1": b"P", "f2": b"Q", "f3": b"R", "f4": b"S"}

#: F5-F12 are VT220 tilde numbers (kf5=15 … kf12=24).
_FUNCTION_TILDE: dict[str, int] = {
    "f5": 15,
    "f6": 17,
    "f7": 18,
    "f8": 19,
    "f9": 20,
    "f10": 21,
    "f11": 23,
    "f12": 24,
}

#: Keypad digits and arithmetic — the VT100 application-keypad letters (DECKPAM, `?2`).
#: 8.2.8's classic decoder delivers no `numpad*` names (measured: none exist in its key
#: table), so this branch is reachable only from clients whose protocol names the keys —
#: the mode is honoured, not pretended at, and the phase note records the limit.
_KEYPAD: dict[str, bytes] = {
    "numpad0": b"p",
    "numpad1": b"q",
    "numpad2": b"r",
    "numpad3": b"s",
    "numpad4": b"t",
    "numpad5": b"u",
    "numpad6": b"v",
    "numpad7": b"w",
    "numpad8": b"x",
    "numpad9": b"y",
    "numpad_decimal": b"m",
    "numpad_enter": b"M",
    "numpad_add": b"o",
    "numpad_subtract": b"n",
    "numpad_multiply": b"k",
    "numpad_divide": b"h",
}

_MOD_VALUE = {
    "shift": 1,
    "alt": 2,
    "meta": 2,  # terminals that distinguish meta from alt encode the same modifier bit
    "ctrl": 4,
    "super": 8,
    "hyper": 8,
    "numlock": 16,
    "capslock": 64,
}

#: Ctrl with the punctuation that has a classic control byte (the P6 addendum's lesson:
#: `ctrl+backslash` is 0x1C on a plain terminal, whatever a kitty-protocol name says).
#: Both spellings live here: the raw character and the name the driver reports it under.
_CTRL_PUNCT = {
    "\\": b"\x1c",
    "]": b"\x1d",
    "^": b"\x1e",
    "-": b"\x1f",
    "_": b"\x1f",
    "@": b"\x00",
    "/": b"\x1f",
    "backslash": b"\x1c",
    "right_square_bracket": b"\x1d",
    "circumflex_accent": b"\x1e",
    "minus_sign": b"\x1f",
    "low_line": b"\x1f",
    "commercial_at": b"\x00",
    "solidus": b"\x1f",
}

#: The surface's own scrollback chords — names no desktop binding claims (checked against
#: `WorkspaceScreen.BINDINGS`), classic-encodable (`CSI 5;2~` family), harness-proven.
_SCROLL_KEYS = frozenset({"shift+pageup", "shift+pagedown", "shift+home", "shift+end"})
_SCROLL_UP = frozenset({"shift+pageup", "shift+home"})


def _modifier_bits(parts: list[str]) -> int:
    """The xterm modifier *parameter*: 1 + the bits held (the encoding the wire carries)."""
    value = 1
    for part in parts[:-1]:
        value += _MOD_VALUE.get(part, 0)
    return value


def encode_key(
    key: str,
    character: Optional[str] = None,
    *,
    app_cursor_keys: bool = False,
    app_keypad: bool = False,
) -> Optional[bytes]:
    """Translate one key event into the bytes a real terminal would send.

    `None` means *not forwarded*: the key has no classic shape the wire can carry, or the
    desktop owns it. Unforwardable keys are named in the phase's delivered note rather
    than pretended at, and every forwarded one is proven over the pty harness (§11 P11:
    `pilot.press` is not evidence of a working key).
    """
    if key in NOT_FORWARDED or key in _SCROLL_KEYS:
        return None
    if key in _SIMPLE:
        return _SIMPLE[key]
    parts = key.split("+")
    base = parts[-1]
    mod = _modifier_bits(parts)
    if base in _ARROW_LIKE:
        normal, app = _ARROW_LIKE[base]
        if mod == 1:
            return app if (app is not None and app_cursor_keys) else normal
        # A modifier outranks DECCKM on xterm wires: the `CSI 1;mod <final>` family.
        return b"\x1b[1;" + str(mod).encode() + normal[-1:]
    if base in _TILDE or base in _FUNCTION_TILDE:
        number = _TILDE.get(base, _FUNCTION_TILDE.get(base, 0))
        if mod == 1:
            return b"\x1b[" + str(number).encode() + b"~"
        return b"\x1b[" + str(number).encode() + b";" + str(mod).encode() + b"~"
    if base in _SS3:
        letter = _SS3[base]
        if mod == 1:
            return b"\x1bO" + letter
        return b"\x1b[1;" + str(mod).encode() + letter
    if base in _KEYPAD:
        if app_keypad:
            return b"\x1bO" + _KEYPAD[base] if mod == 1 else None
        if base.startswith("numpad") and base[-1].isdigit():
            return base[-1].encode()  # normal keypad: a digit is its digit
        return None
    # A printable key is its own UTF-8 text — checked BEFORE the modifier branches:
    # on the classic wire, letters arrive uppercased (Shift lives in the character)
    # or carry no wire-representable modifier at all, and the child must receive the
    # bytes. `ctrl+letter` below keeps its meaning (control characters are not
    # printable and never reach this branch).
    if character:
        return character.encode("utf-8", "replace")
    if "ctrl" in parts:
        if len(base) == 1 and "a" <= base.lower() <= "z":
            return bytes((ord(base.lower()) - 0x60,))
        return _CTRL_PUNCT.get(base)  # raw character or driver name — both spellings
    if "alt" in parts and character:
        # ESC-prefixed plain key: the classic meta encoding (§7's alt-digit lesson says
        # a plain terminal may not even deliver this name — the harness is the judge).
        return b"\x1b" + character.encode("utf-8", "replace")
    return None


class ScreenSurface(Widget, can_focus=True):
    """One widget, one model, one bounded render path — plus the keyboard to the child.

    The view constructs it (size, capability tier, byte sink); pty bytes arrive through
    `feed_bytes()` and keys typed while it holds focus leave through the sink as encoded
    bytes. It paints model rows — or ring rows while the user is scrolled back — and
    never more per frame than its own fixed grid.
    """

    DEFAULT_CSS = """
    ScreenSurface {
        width: 1fr;
        height: 1fr;
    }
    """

    #: Cursor visibility is the model's fact (`?25`, painted below), not the framework's —
    #: this widget must never draw a second cursor.
    show_cursor = False

    class TitleChanged(Message):
        """The child set an OSC 0/1/2 title. P10 left the meaning to P11; decided: the
        window's title bar carries it while the child keeps a non-empty title."""

        def __init__(self, title: str) -> None:
            super().__init__()
            self.title = title

    class ModelStopped(Message):
        """The parse loop latched a failure. P10's contract says nothing outside its
        subset table raises; if that ever stops being true the window degrades —
        notification plus a frozen-but-readable screen — instead of losing the desktop
        (§6: a bad input degrades, it does not brick the only UI)."""

        def __init__(self, reason: str) -> None:
            super().__init__()
            self.reason = reason

    def __init__(
        self,
        *,
        rows: int,
        cols: int,
        capability: Capability,
        write: Callable[[bytes], None],
        on_state: Optional[Callable[[], None]] = None,
        on_osc52: Optional[Callable[[str], None]] = None,
        id: str = "terminal-screen",
        **kwargs,
    ) -> None:
        super().__init__(id=id, **kwargs)
        self.capability = capability
        self.model = Screen(rows, cols)
        self.parser = Parser(self.model)
        self.model.scroll_out_hook = self._capture_scrolled_row
        self._write = write
        self._on_state = on_state  # view repaints its status line from the model's facts
        # §11 P12: the child→clipboard seam. `on_osc52(text)` is handed a *validated* OSC 52
        # request (see `_route_osc_events`); the view owns the decision to copy, because the
        # bounded clipboard emitter and its user-visible refusals belong to the desktop, not a
        # widget. None (headless model-only tests) means child OSC 52 is drained and ignored.
        self._on_osc52 = on_osc52
        self._pending = bytearray()
        self._pump_scheduled = False
        self._pump_timer = None
        self._repaint_scheduled = False
        self._shown: Optional[tuple] = None  # the signature the screen currently displays
        self._grid: tuple = ()  # the buffer rows that signature captured (render source)
        self._scrollback: deque[tuple] = deque(maxlen=SCROLLBACK_ROWS)
        self._scroll_offset = 0  # rows of the ring shown above the live grid (0 = live)
        self._style_cache: dict[Attrs, RichStyle] = {}
        self._nearest_cache: dict[int, int] = {}
        self._last_title: Optional[str] = None
        self._last_bell = 0
        self._model_failed: Optional[str] = None
        self.input_disabled = False  # the view sets it when the session cannot take keys

    # -- state exposed to the view ---------------------------------------------------------

    @property
    def model_failed(self) -> Optional[str]:
        return self._model_failed

    @property
    def scrollback(self) -> deque:
        return self._scrollback

    @property
    def scrollback_offset(self) -> int:
        """Rows of the ring shown above the live grid (0 = live).

        Named for what it is — the scrollback view's position — and *not* `scroll_offset`:
        8.2.8's `Widget.scroll_offset` is a reactive-adjacent property that returns an `Offset`
        and feeds the compositor's drag-selection maths (`SelectStart.pointer_start_offset`
        adds it to a screen `Offset`). A custom widget overriding it with a bare `int` makes a
        text-selection drag over the terminal raise `TypeError: unsupported operand type(s)
        for +: 'Offset' and 'int'` — measured on the real PTY in P12's harness (`--p12-only`),
        and only for this widget (the panel, Files/System tables and the editor TextArea do not
        shadow it, so they drag-select cleanly). The §0 P6/P7 "a property that reads like a
        private is a contract" family, one more member: a framework property name is a contract,
        and consuming the model must not rename it to the widget's own idea of a number."""
        return self._scroll_offset

    @property
    def pending_bytes(self) -> int:
        """The pump queue's live size — diagnostics for tests and the status line (§8)."""
        return len(self._pending)

    def set_capability(self, capability: Capability) -> None:
        """Re-tier the renderer (§7: never trust `TERM`, and *this* is what was trusted).

        Clears the derived caches: styles and nearest colours are tier decisions, and a
        tier change is exactly the moment their wholesale clear would have happened anyway.
        """
        if capability is self.capability:
            return
        self.capability = capability
        self._style_cache.clear()
        self._nearest_cache.clear()
        self._schedule_repaint()

    # -- output: bytes → model ---------------------------------------------------------------

    def feed_bytes(self, data: bytes) -> None:
        """Hand the model pty bytes: the reader's loop callback (§8 chunked, never
        per-byte), and the one entry point the headless render tests drive as well.

        The event's whole queue drains inside this callback whenever no hop is already
        running: the pty delivers at most one `CHUNK_BYTES` per readiness event, a hop
        costs ~60 ms at P10's measured parse speed, and a prompt deferred by a loop
        turn is latency the user feels. A queue past the cap is the exception — it hands
        off to a *real timer* hop (not a message-chain): measured in P11, hops chained
        through `call_later` keep the process CPU non-idle by design, and Textual's
        `wait_for_idle` then charges every `Pilot.press` a second — the pump must stay
        invisible to an idle loop, and a timer that stops when the queue empties is.
        """
        if self._model_failed is not None:
            return  # a latched model never re-parses
        self._pending.extend(data)
        if self._pump_scheduled:
            return  # the running chain will take this with it, bounded per turn
        if len(self._pending) > FEED_SLICE:
            self._pump_once(bytes(self._pending[:FEED_SLICE]))
            if self._pending:
                self._schedule_pump()
            return
        self._pump_once(bytes(self._pending))

    def _schedule_pump(self) -> None:
        if self._pump_scheduled or not self._pending:
            return
        self._pump_scheduled = True
        self._pump_timer = self.set_interval(PUMP_HOP_SECONDS, self._pump_tick, pause=False)

    def _pump_tick(self) -> None:
        timer = self._pump_timer
        if self._model_failed is not None or not self._pending:
            self._pump_scheduled = False
            if timer is not None:
                timer.stop()
            self._pump_timer = None
            if self._model_failed is not None:
                self._pending.clear()
            return
        self._pump_once(bytes(self._pending[:FEED_SLICE]))
        if not self._pending:
            self._pump_scheduled = False
            if timer is not None:
                timer.stop()
            self._pump_timer = None
        elif timer is not None:
            timer.resume()  # one-shot re-arm: quiet means *no ticks* (§8 event-driven)

    def _pump_once(self, chunk: bytes) -> None:
        """One bounded hop: parse, answer the child, drain the ring, schedule the repaint."""
        del self._pending[: len(chunk)]
        if self._model_failed is None:
            try:
                self.parser.feed(chunk)
            except Exception as error:  # noqa: BLE001 — the §6 degrade path; P10 never raises
                self._model_failed = type(error).__name__
                self._pending.clear()
                self.post_message(self.ModelStopped(self._model_failed))
                return
        responses = self.model.take_responses()
        if responses:
            # P10's queue is data; the pty is the answer channel (§11 P11 wiring:
            # `take_responses()` written to the child after each read — vim's startup
            # CPR waits on exactly this).
            for item in responses:
                self._write(item)
        self._route_osc_events()  # drain every hop AND act on the ones the desktop owns (P12)
        self._update_title()
        if self.model.bell_count != self._last_bell:  # status line, not a flash (§7 honest)
            self._last_bell = self.model.bell_count
            if self._on_state is not None:
                self._on_state()
        if self._scroll_offset > len(self._scrollback):
            self._scroll_offset = len(self._scrollback)
        self._schedule_repaint()

    def _route_osc_events(self) -> None:
        """Drain the model's OSC ring and forward a *child* OSC 52 request to the clipboard seam.

        P10 left every completed OSC in the bounded ring and P11 drained-and-discarded it (only
        titles meant anything); §11 P12 wires code 52 onward. The child's payload is untrusted
        data (§9: "an attacker-controlled string reaching the wire"), so it is *decoded and
        validated* here and only a well-formed set request reaches the view's bounded emitter —
        a query (`?`), malformed base64, or a bad clipboard selection is refused silently here and
        never forwarded, and the size cap is the seam's single decision (not duplicated). Titles
        (0/1/2) still ride through the model's own fields via `_update_title`, so this consumes
        the ring for 52 only. Draining every hop is what keeps the ring bounded (§10: "the drainer
        is the bug")."""
        events = self.model.take_osc_events()
        if self._on_osc52 is None or not events:
            return  # model-only headless tests, or nothing pending: drain was the whole job
        for event in events:
            if event.code != 52 or event.truncated:
                continue  # not a clipboard request, or refused whole over the parser's bound
            # A truncated event carries empty data; a child that named a selection we don't emit
            # (or sent a query/malformed payload) decodes to None and is dropped without a write.
            text = osc52.decode_request(event.data)
            if text is not None:
                self._on_osc52(text)

    def _capture_scrolled_row(self, row) -> None:
        """The model's `scroll_out_hook`: capture rows leaving the top of the *main* screen.

        The alternate screen is a program's canvas — vim and htop scroll inside it
        constantly and none of that is the user's history (xterm's own rule) — so the
        ring takes main-screen rows only. Rows are tuples of the model's frozen cells;
        the bounded `deque` drops the oldest (§8: fixed ring, never unbounded growth)."""
        if self.model.alternate_active or self._model_failed is not None:
            return
        self._scrollback.append(tuple(row))

    def _update_title(self) -> None:
        title = self.model.title
        if title != self._last_title:
            self._last_title = title
            self.post_message(self.TitleChanged(title))

    # -- repaint: diff before signal -----------------------------------------------------------

    def _schedule_repaint(self) -> None:
        if self._repaint_scheduled:
            return  # coalesced: many chunks → one diff → at most one repaint
        self._repaint_scheduled = True
        self.call_later(self._repaint_step)

    def _repaint_step(self) -> None:
        self._repaint_scheduled = False
        if self._model_failed is not None:
            return
        shown = self._signature()
        if shown == self._shown:
            return  # diff-before-signal: nothing changed, nothing is signalled
        # Focus/size churn alone is not an output change: a *painting* refresh belongs to
        # the model half only; the cursor follows focus through Textual's own repaint of
        # the focused widget, and a resize repaints by itself. The scroll offset IS content
        # though — `render_line` draws a different buffer for the same model when it moves,
        # so it must count in the comparison (measured on the wire: paging the ring showed
        # nothing while the offset was excluded).
        if (self._shown is not None
                and shown[:3] == self._shown[:3]):
            self._shown = shown
            return
        self._shown = shown
        snapshot = shown[0]
        # The rows *this* signature captured — rendering reads these, so the paint and the
        # diff always speak about the same grid (a live-model read could race a repaint
        # scheduled before the next model change and disagree with the diff).
        self._grid = snapshot[3] if shown[1] else snapshot[2]
        self.refresh()

    def _signature(self) -> tuple:
        """The diff key: the model's own snapshot plus the facts *this* widget adds.

        `Screen.snapshot()` is P10's equality instrument (grids, cursor, modes, titles);
        the view state — which buffer is active, the scroll offset, focus (the cursor
        paints only when focused), the widget's size — changes what is shown without
        touching the model, so all of it goes into the comparison. Cost is O(rows×cols):
        the grid's own bound, once per scheduled repaint.
        """
        return (
            self.model.snapshot(),
            self.model.alternate_active,
            self._scroll_offset,
            self.has_focus,
            self.size,
        )

    # -- geometry -------------------------------------------------------------------------------

    def set_size(self, rows: int, cols: int) -> None:
        """Adopt the owner's size (§11 P10: the *owner* decides — that is why the model
        ignores DECCOLM; a child must not resize the desktop's window by writing bytes)."""
        if rows < 1 or cols < 1 or (rows, cols) == (self.model.rows, self.model.cols):
            return
        self.model.resize(rows, cols)
        self._schedule_repaint()

    def on_resize(self, event) -> None:
        self._schedule_repaint()

    # -- focus ------------------------------------------------------------------------------------

    def on_mount(self) -> None:
        self._shown = None  # first paint: nothing has been shown yet
        self._schedule_repaint()

    def on_focus(self) -> None:
        # The cursor paints only while this widget holds the keyboard: what is on screen
        # is where keys go (§4's focus honesty), so losing focus must un-paint it too.
        self._schedule_repaint()

    def on_blur(self) -> None:
        self._schedule_repaint()

    # -- input: keys → child ------------------------------------------------------------------------

    def check_consume_key(self, key: str, character: Optional[str]) -> bool:
        """The 8.2.8 contract every text widget honours (Input, TextArea — and the P7 line
        mode's Input before this one): a focused widget that *consumes* a printable key
        removes it from every priority-binding map in the chain, the app's included. The
        screen face must hold the keyboard to the same promise or the letter `q` never
        reaches a child — the app's priority `q` fires in `_check_bindings` before this
        widget ever sees the event, so vim's `:wq` would quit the DESKTOP (measured on a
        real pty). Chords without a printable character — `ctrl+w`, `ctrl+pageup`, the
        palette — stay the desktop's, exactly as `NOT_FORWARDED`'s comment promises."""
        return character is not None and character.isprintable()

    async def _on_key(self, event: events.Key) -> None:
        if self.input_disabled or self._model_failed is not None:
            await super()._on_key(event)  # no session: the desktop keeps its keys (P7)
            return
        if event.key in _SCROLL_KEYS:
            if self._scroll_page(event.key):
                event.stop()
                return
            await super()._on_key(event)  # at the edge: let the key do its desktop job
            return
        data = encode_key(
            event.key,
            event.character,
            app_cursor_keys=self.model.app_cursor_keys,
            app_keypad=self.model.app_keypad,
        )
        if data is None:
            await super()._on_key(event)  # bubbles; the desktop's bindings resolve as usual
            return
        event.stop()
        if self._scroll_offset:
            # Typing always lands in the live session (xterm's own rule).
            self._scroll_offset = 0
            self._schedule_repaint()
        self._write(data)

    def on_paste(self, event: events.Paste) -> None:
        if self.input_disabled or self._model_failed is not None:
            return
        text_value = getattr(event, "text", None) or event.value
        if not text_value:
            return
        event.stop()
        if self._scroll_offset:
            self._scroll_offset = 0
            self._schedule_repaint()
        text = text_value.encode("utf-8", "replace")
        if self.model.bracketed_paste:  # `?2004` is the model's fact; the framing is ours
            self._write(b"\x1b[200~" + text + b"\x1b[201~")
        else:
            self._write(text)

    # -- scrollback navigation ------------------------------------------------------------------------

    def _scroll_page(self, key: str) -> bool:
        """Move the view through the ring; True when it moved.

        `shift+pageup`/`shift+pagedown` page by one screen; `shift+home`/`shift+end` jump
        to the oldest held row / back to live. At the edge the chord is not consumed —
        the desktop still owns anything bound to it there."""
        limit = len(self._scrollback)
        up = key in _SCROLL_UP
        if up:
            target = limit if key == "shift+home" else min(limit, self._scroll_offset + self.model.rows)
        else:
            target = 0 if key == "shift+end" else max(0, self._scroll_offset - self.model.rows)
        if target == self._scroll_offset:
            return False
        self._scroll_offset = target
        self._schedule_repaint()
        return True

    # -- rendering ------------------------------------------------------------------------------------

    def render_line(self, y: int) -> Strip:
        width = self.size.width
        if self._model_failed is not None:
            if y == 0:
                return Strip(
                    [Segment(f"model stopped ({self._model_failed})", RichStyle())], width
                )
            return Strip([Segment(" " * width, None)], width)
        row = self._row_at(y)
        cursor = self._cursor_cell(y)
        segments: list[Segment] = []
        budget = width
        run_chars: list[str] = []
        run_style: Optional[RichStyle] = None

        def flush_run() -> None:
            if run_chars:
                segments.append(Segment("".join(run_chars), run_style))
                run_chars.clear()

        for col, cell in enumerate(row):
            if budget <= 0:
                break
            char = cell.char
            if not char:
                continue  # wide-glyph continuation: the base cell already carried its width
            if cell.attrs.styles & INVISIBLE:
                char = " "  # the cell stays (its background keeps its colour); the glyph goes
            length = cell_len(char)
            if length > budget:
                break  # a glyph that does not fit whole does not go on the line at all
            if char == " " and cell.attrs.plain and col != cursor:
                # Plain blanks stay unstyled: the SGR count is the wire cost (§8), and a
                # run of nothing needs no escape to say so.
                style = None
            else:
                style = self._style_for(cell.attrs)
                if col == cursor:
                    style = style + CURSOR_STYLE
            if style is not run_style:
                flush_run()
                run_style = style
            run_chars.append(char)
            budget -= max(length, 1)
        flush_run()
        if budget > 0:
            segments.append(Segment(" " * budget, None))
        return Strip(segments, width)

    def _row_at(self, y: int):
        """The cells to show at surface line `y` — model rows when live, ring rows when
        scrolled back. The virtual buffer is `ring ++ live grid`; the viewport sits
        `offset` rows above its bottom, so live is `offset == 0`."""
        grid = self._grid
        if not self._scroll_offset:
            if y < len(grid):
                return grid[y]
            return (Cell(" "),) * self.model.cols
        index = len(self._scrollback) - self._scroll_offset + y
        if 0 <= index < len(self._scrollback):
            return self._scrollback[index]
        live = index - len(self._scrollback)
        if 0 <= live < len(grid):
            return grid[live]
        return (Cell(" "),) * self.model.cols

    def _cursor_cell(self, y: int) -> Optional[int]:
        """Column the cursor occupies on rendered line `y`, or None.

        Painted only on the live view with keyboard focus and `?25` on — the model's own
        cursor state (P10's `?25` row: "P11 paints or skips the cursor cell"). A cursor
        on a wide-glyph's continuation cell paints its base instead, which is what the
        cursor *is* there."""
        model = self.model
        if (
            self._scroll_offset
            or not self.has_focus
            or not model.cursor_visible
            or model.cursor_row != y
        ):
            return None
        col = model.cursor_col
        row = self._row_at(y)
        if 0 < col < len(row) and not row[col].char:
            col -= 1
        return col

    # -- colour: pass through, downgraded to the §6 tier ---------------------------------------------

    def _style_for(self, attrs: Attrs) -> RichStyle:
        cached = self._style_cache.get(attrs)
        if cached is not None:
            return cached
        style = RichStyle(
            color=self._color(attrs.fg),
            bgcolor=self._color(attrs.bg),
            bold=bool(attrs.styles & BOLD),
            dim=bool(attrs.styles & DIM),
            italic=bool(attrs.styles & ITALIC),
            underline=bool(attrs.styles & UNDERLINE),
            blink=bool(attrs.styles & BLINK),
            reverse=bool(attrs.styles & REVERSE),
            strike=bool(attrs.styles & STRIKE),
        )
        if len(self._style_cache) >= STYLE_CACHE_LIMIT:
            self._style_cache.clear()  # the P10 width-cache rule: a cache, never state
        self._style_cache[attrs] = style
        return style

    def _color(self, value: int) -> Optional[RichColor]:
        """Map the model's tagged colour onto the host's capability tier.

        The model stores every claim the child made (§11 P10: truecolour attrs are data,
        not rendering); this is the renderer's half of §11 P11's rule — raw RGB is
        *produced* only at the truecolour tier, palette-256 only at 256-and-up, and the
        8/16 floor answers with the nearest ANSI colour whatever the child asked for.
        Nothing raw-RGB at `TERM=xterm`, nothing raw-RGB at a claimed-256 host either:
        P6's standing wire rule, applied one layer down."""
        if value == DEFAULT:
            return None
        capability = self.capability
        if capability is Capability.NONE:
            return None
        if is_rgb(value):
            red, green, blue = rgb_parts(value)
            if capability is Capability.TRUECOLOR:
                return RichColor.from_triplet(ColorTriplet(red, green, blue))
            if capability is Capability.EIGHT_BIT:
                return self._ansi_color(self._nearest(red, green, blue, 256))
            return self._ansi_color(self._nearest(red, green, blue, 16))
        if capability is Capability.STANDARD:
            r, g, b = palette_rgb_parts(value)
            return self._ansi_color(self._nearest(r, g, b, 16))
        return self._ansi_color(value)  # palette index, as the child asked for it

    def _ansi_color(self, index: int) -> RichColor:
        """A palette-indexed colour: the *index* travels (so a 256-and-up host gets the
        `38;5;n` the child chose and an 8/16 floor gets plain ANSI SGR), and the
        components back it for every blend the framework might do."""
        return RichColor.from_ansi(index)

    def _nearest(self, red: int, green: int, blue: int, count: int) -> int:
        """Nearest palette colour by squared RGB distance — deterministic, cached, capped.
        The 16-nearest walk is the §6 downgrade at the floor; the 256-nearest one is what
        keeps *raw* RGB off a wire that only claims `38;5`."""
        key = (red << 16 | green << 8 | blue) | (count & 0xFF) << 24
        hit = self._nearest_cache.get(key)
        if hit is not None:
            return hit
        best = 0
        best_distance = -1
        for index in range(count):
            r, g, b = palette_rgb_parts(index)
            distance = (r - red) ** 2 + (g - green) ** 2 + (b - blue) ** 2
            if best_distance < 0 or distance < best_distance:
                best, best_distance = index, distance
        if len(self._nearest_cache) >= NEAREST_CACHE_LIMIT:
            self._nearest_cache.clear()
        self._nearest_cache[key] = best
        return best


def palette_rgb_parts(index: int) -> tuple[int, int, int]:
    """The components behind a palette index — `nhsd.term.palette_rgb`'s data, split.
    P10's own words: "`palette_rgb()` exists only so P11 can *resolve* it"."""
    packed = palette_rgb(index)
    return (packed >> 16) & 0xFF, (packed >> 8) & 0xFF, packed & 0xFF


__all__ = [
    "CURSOR_STYLE",
    "FEED_SLICE",
    "NOT_FORWARDED",
    "PENDING_CAP",
    "SCROLLBACK_ROWS",
    "STYLE_CACHE_LIMIT",
    "ScreenSurface",
    "encode_key",
]
