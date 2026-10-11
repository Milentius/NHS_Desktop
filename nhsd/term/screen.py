"""The P10 VT screen model: rows × cols of attribute cells, cursor, scroll region — pure data.

This module owns the *state* the architecture's §11-P10 scope names ("rows × cols of cells
(char + attrs), cursor, scroll region, wrap/auto-wrap"), and nothing else: no bytes, no escapes,
no Textual, no pty. The byte-stream half lives in `nhsd.term.parser`; every method here is what
that parser calls after it has decoded one instruction. Splitting the two is what makes the
chunk-invariance property testable: the parser is the only transport, and the model's state after
a stream is a function of the stream alone.

Memory is bounded by construction, §8's "no unbounded widget/DOM growth applied to the model":
both buffers are fixed grids — exactly ``rows × cols`` cells each, rebuilt only by `resize` — so
the model's footprint is decided by its dimensions, never by its input. The few accumulators
that do take input (the OSC ring, response queue) carry hard caps, and the title is bounded. A
cell is a frozen `(char, attrs)` pair; blanks are small immutable objects, so an all-blank
region costs references, not glyphs.

Wide characters occupy two cells: the glyph in the left cell, and a *continuation* cell whose
`char` is the empty string — the one marker that distinguishes "right half of a wide glyph"
from "space". Zero-width combining marks extend the preceding cell's string (capped at
`MAX_COMBINING_CHARS`), so no input, however pathological, grows any cell past that bound.

Erase and insert follow background-colour erase (BCE): the blanks they produce carry the pen's
background — the xterm behaviour, recorded as a subset-table row.
"""

from __future__ import annotations

import unicodedata
from collections import deque
from dataclasses import dataclass

from .attrs import Attrs, RESET, blank_attrs

#: Screen dimensions the model accepts. 1×1 is legal (a pathological resize); nothing else is
#: special-cased — every operation clamps against the live dimensions.
MIN_ROWS = 1
MIN_COLS = 1

#: Cap on the window-title text kept from OSC 0/1/2 (§8: cap output volume everywhere; the title
#: rides to a widget in P11, so the model bounds it here rather than trusting the sender).
MAX_TITLE_CHARS = 256

#: Combining marks attach to the previous cell's string until it reaches this many code points;
#: further marks are dropped. Without the cap, `a` followed by 10 MB of U+0301 would grow one
#: cell without bound — §8's "no unbounded growth" applied to a single character.
MAX_COMBINING_CHARS = 8

#: Hard caps on the model's two input-shaped accumulators. The OSC ring keeps the last N
#: completed OSC events for the consumer (P11's render loop, P12's OSC 52 wiring) to drain; the
#: response queue keeps the last N reply byte strings (DSR/CPR) for P11 to hand to the child.
#: Newest wins, oldest is dropped — a stream that generates events faster than they are drained
#: is a bug in the drainer, and this model must not become its heap.
MAX_OSC_EVENTS = 32
MAX_RESPONSES = 64

# DEC private modes the model tracks. Everything else `CSI ? Ps h/l` may set is accepted,
#: remembered in no way, and acted on not at all — the subset table in
#: `architecture/10-terminal-screen-model.md` names each ignored mode with its reason.
MODE_APPLICATION_CURSOR = 1      # DECCKM: key encoding is P11's, but *which* encoding is state
MODE_APPLICATION_KEYPAD = 2      # DECKPAM: same — tracked for the input path, no screen effect
MODE_ORIGIN = 6                  # DECOM: cursor addressing relative to the scroll region
MODE_AUTO_WRAP = 7               # DECAWM
MODE_CURSOR_VISIBLE = 25         # DECTCEM
MODE_ALT_SCREEN_LEGACY = 47      # legacy alternate buffer
MODE_ALT_SCREEN = 1047           # alternate buffer
MODE_SAVE_CURSOR_1048 = 1048     # save/restore cursor (DECSC/DECRC equivalent)
MODE_ALT_SCREEN_CLEAR = 1049     # alternate buffer + cursor save/restore
MODE_BRACKETED_PASTE = 2004      # pasted input is delimited; a P11 write-side fact, tracked here
MODE_SYNC_OUTPUT = 2026          # synchronized update; tracked so P11 can coalesce repaints

#: Tracked DEC private modes (set = enabled). Not every tracked mode "honoured" changes pixels:
#: see each constant's comment for which affect the screen versus which are stored so the
#: *input* side (P11) can honour them. Modes outside this set are ignored, per the subset table.
TRACKED_DEC_MODES = frozenset(
    {
        MODE_APPLICATION_CURSOR,
        MODE_APPLICATION_KEYPAD,
        MODE_ORIGIN,
        MODE_AUTO_WRAP,
        MODE_CURSOR_VISIBLE,
        MODE_ALT_SCREEN_LEGACY,
        MODE_ALT_SCREEN,
        MODE_SAVE_CURSOR_1048,
        MODE_ALT_SCREEN_CLEAR,
        MODE_BRACKETED_PASTE,
        MODE_SYNC_OUTPUT,
    }
)

#: ANSI (non-private) modes the model acts on: 4 is IRM insert/replaces mode; the rest of the
#: ANSI mode set (12 send/receive, 20 line-spacing, …) is ignored and documented as such.
MODE_INSERT = 4

# Default column tab stops: VT100's every-8-columns; column 0 is never a stop.
DEFAULT_TAB_STEP = 8


@dataclass(frozen=True, slots=True)
class Cell:
    """One grid position: a character string (one display glyph plus any combining marks, `""`
    for a wide-character continuation, or `" "` for blank) and its attributes."""

    char: str
    attrs: Attrs = RESET


@dataclass(frozen=True, slots=True)
class OscEvent:
    """One completed OSC sequence, kept as data: the numeric code (`None` if the sequence did not
    lead with a decimal number), the decoded payload, and whether the parser had to abandon it
    over the size limit (`data` is then empty — the whole event was refused, never a truncated
    half; §11 P9's refusal discipline applied to a parser bound)."""

    code: int | None
    data: str
    truncated: bool = False


# -- character width, with a cache the model bounds ------------------------------------

_WIDTH_CACHE: dict[str, int] = {}
_WIDTH_CACHE_LIMIT = 4096


def char_width(ch: str) -> int:
    """Display columns a single code point occupies: 0 (combining/format), 1, or 2 (wide).

    Wide is `unicodedata.east_asian_width` W/F — the same rule Textual itself applies;
    East-Asian *Ambiguous* is width 1 (the classic-subset reading). Mn/Me categories, the
    variation selectors, joiners and zero-width no-break space are zero. The cache is cleared
    wholesale past `_WIDTH_CACHE_LIMIT` keys: it is a cache, never state, so input engineered to
    grow it cannot grow the model.
    """
    width = _WIDTH_CACHE.get(ch)
    if width is None:
        code = ord(ch)
        if (
            unicodedata.category(ch) in ("Mn", "Me")
            or code in (0x200D, 0x2060, 0xFEFF)
            or 0xFE00 <= code <= 0xFE0F
        ):
            width = 0
        elif unicodedata.east_asian_width(ch) in ("W", "F"):
            width = 2
        else:
            width = 1
        if len(_WIDTH_CACHE) >= _WIDTH_CACHE_LIMIT:
            _WIDTH_CACHE.clear()
        _WIDTH_CACHE[ch] = width
    return width


#: VT100 "Special Graphics" charset: designation ``ESC ( 0`` / ``ESC ) 0`` maps bytes
#: 0x5F..0x7E onto these code points. Table 3-9 of the VT100 Programmer Information
#: (vt100.net, consulted 2026-10-09); the corner/line entries agree with ncurses' ACS table,
#: which this box's own `infocmp xterm` acsc pairs cross-checked the same day.
DEC_SPECIAL_GRAPHICS: dict[int, str] = {
    0x5F: "\u2423",  # blank symbol
    0x60: "\u25c6",  # diamond
    0x61: "\u2592",  # checkerboard
    0x62: "\u2409",  # horizontal tab
    0x63: "\u240c",  # form feed
    0x64: "\u240d",  # carriage return
    0x65: "\u240a",  # line feed
    0x66: "\u00b0",  # degree
    0x67: "\u00b1",  # plus/minus
    0x68: "\u2424",  # new line
    0x69: "\u240b",  # vertical tab
    0x6A: "\u2518",  # lower-right corner
    0x6B: "\u2510",  # upper-right corner
    0x6C: "\u250c",  # upper-left corner
    0x6D: "\u2514",  # lower-left corner
    0x6E: "\u253c",  # crossing lines
    0x6F: "\u23ba",  # horizontal line, scan 1
    0x70: "\u23bb",  # horizontal line, scan 3
    0x71: "\u2500",  # horizontal line, scan 5
    0x72: "\u23bc",  # horizontal line, scan 7
    0x73: "\u23bd",  # horizontal line, scan 9
    0x74: "\u251c",  # left tee
    0x75: "\u2524",  # right tee
    0x76: "\u2534",  # bottom tee
    0x77: "\u252c",  # top tee
    0x78: "\u2502",  # vertical bar
    0x79: "\u2264",  # less-than-or-equal
    0x7A: "\u2265",  # greater-than-or-equal
    0x7B: "\u03c0",  # pi
    0x7C: "\u2260",  # not equal
    0x7D: "\u00a3",  # UK pound
    0x7E: "\u00b7",  # centered dot
}


#: The shared default blank: cells are frozen, so an all-blank grid is *references*, not
#: allocations. This is the whole reason a screenful of scrolling costs 80 list writes and not
#: 1920 object allocations — the §8 bottleneck discipline, applied to the model's own data.
BLANK = Cell(" ", RESET)


class Screen:
    """The screen model proper: fixed grids of cells plus cursor, region, tabs, modes.

    Constructed at a size; resized by the owner (P11's widget, from the pty's winsize); fed by
    `nhsd.term.parser.Parser`. Read anything: rendering is the consumer's call — this class only
    keeps state and answers questions about it.
    """

    def __init__(self, rows: int = 24, cols: int = 80) -> None:
        if rows < MIN_ROWS or cols < MIN_COLS:
            raise ValueError(f"screen must be at least {MIN_ROWS}x{MIN_COLS}, got {rows}x{cols}")
        self.rows = rows
        self.cols = cols
        self.pen = RESET  # before the grids: blank cells are derived from the pen (BCE)
        # Buffer 0 is the main screen, buffer 1 the alternate — created blank on entry and
        # thrown away on exit, so "alternate" is always the honest xterm meaning.
        self._buffers: list[list[list[Cell]] | None] = [self._blank_grid(), None]
        self._active = 0
        # Cursor position (always clamped inside the grid), pen, and the deferred-wrap flag the
        # VT100 defers an overflow to the *next* character so the edge cell stays readable.
        self.cursor_row = 0
        self.cursor_col = 0
        self.pending_wrap = False
        self.cursor_visible = True
        # Scroll region (inclusive) and the modes the subset table names as honoured.
        self.scroll_top = 0
        self.scroll_bottom = rows - 1
        self.origin_mode = False
        self.wrap_automatic = True
        self.insert_mode = False
        self.app_cursor_keys = False
        self.app_keypad = False
        self.bracketed_paste = False
        self.sync_output = False
        self.alt_screen = False
        self._tabs: list[bool] = self._default_tabs()
        # Charset designation (DEC special graphics for G0/G1) and the SO/SI invocation.
        self.g0_special = False
        self.g1_special = False
        self.gl_is_g1 = False
        # Save/restore slots: "dec" for DECSC/DECRC (ESC 7 / ESC 8, with the CSI s / CSI u pair
        # — xterm's vt52 spelling, since DECSLRM is not in the subset) and "alt", the alternate
        # screen's private save, so a `?1049l` cannot clobber a program's DECSC state.
        self._saved: dict[str, dict] = {}
        # OSC-passed window/icon titles and the two bounded input accumulators.
        self.title = ""
        self.icon_name = ""
        self._osc_events: deque[OscEvent] = deque(maxlen=MAX_OSC_EVENTS)
        self._responses: list[bytes] = []
        #: BEL tally — data for the consumer (P11 may surface it; the model does not ring anything).
        self.bell_count = 0
        #: Optional consumer hook, called with the list of cells of every whole-screen scroll
        #: that pushes a row off the top — P11's scrollback ring's feed. Default `None`: the
        #: model itself holds nothing extra (§8 again).
        self.scroll_out_hook = None

    # -- grid helpers ------------------------------------------------------------------

    def _blank_cell(self) -> Cell:
        """The erase/insert fill for the current pen: background-colour erase (BCE). The
        default-rendition blank is one shared frozen cell, never a fresh allocation."""
        attrs = blank_attrs(self.pen)
        return BLANK if attrs is RESET else Cell(" ", attrs)

    def _blank_row(self) -> list[Cell]:
        attrs = blank_attrs(self.pen)
        if attrs is RESET:
            return [BLANK] * self.cols
        return [Cell(" ", attrs)] * self.cols

    def _blank_grid(self) -> list[list[Cell]]:
        return [self._blank_row() for _ in range(self.rows)]

    def _lines(self) -> list[list[Cell]]:
        grid = self._buffers[self._active]
        assert grid is not None  # buffer 0 always exists; the alt is built before it activates
        return grid

    # -- public read API ----------------------------------------------------------------

    def cell(self, row: int, col: int) -> Cell:
        """The cell at (row, col) of the *active* buffer; IndexError when outside."""
        return self._lines()[row][col]

    def line_text(self, row: int) -> str:
        """The printable text of one row, trailing blanks stripped — the assertion-friendly
        view. Wide continuations are dropped; every cell stays available through `cell()`."""
        return "".join(c.char for c in self._lines()[row] if c.char != "").rstrip(" ")

    @property
    def alternate_active(self) -> bool:
        return self._active == 1

    def take_osc_events(self) -> list[OscEvent]:
        """Drain the OSC ring (empty list when nothing is pending)."""
        events = list(self._osc_events)
        self._osc_events.clear()
        return events

    def take_responses(self) -> list[bytes]:
        """Drain the queued terminal replies (CPR/DSR) for the owner to write to the child."""
        responses = self._responses
        self._responses = []
        return responses

    def queue_response(self, data: bytes) -> None:
        """Queue one reply byte string; past `MAX_RESPONSES` the oldest is dropped (§8 caps)."""
        self._responses.append(data)
        if len(self._responses) > MAX_RESPONSES:
            del self._responses[: len(self._responses) - MAX_RESPONSES]

    # -- cursor addressing ---------------------------------------------------------------

    def set_cursor(self, row: int, col: int) -> None:
        """Move the cursor to absolute (clamped) coordinates; cancels a pending wrap."""
        self.cursor_row = min(max(row, 0), self.rows - 1)
        self.cursor_col = min(max(col, 0), self.cols - 1)
        self.pending_wrap = False

    def move_cursor(self, d_rows: int, d_cols: int) -> None:
        """Relative move, clamped to the grid — never to the scroll region (xterm semantics:
        CUU/CUD can leave a partial region; only scrolling acts inside it)."""
        self.set_cursor(self.cursor_row + d_rows, self.cursor_col + d_cols)

    def set_cursor_row(self, row: int) -> None:
        """VPA (`CSI d`): one coordinate addressed alone."""
        self.set_cursor(self.resolve_origin_row(row), self.cursor_col)

    def set_cursor_col(self, col: int) -> None:
        """HPA (`CSI Ps SP G`): the column alone."""
        self.set_cursor(self.cursor_row, col)

    def resolve_origin_row(self, row: int) -> int:
        """CUP/VPA row math: DECOM makes cursor addressing relative to the scroll-region top."""
        if self.origin_mode:
            return self.scroll_top + row
        return row

    def carriage_return(self) -> None:
        self.cursor_col = 0
        self.pending_wrap = False

    def backspace(self) -> None:
        self.pending_wrap = False
        if self.cursor_col > 0:
            self.cursor_col -= 1

    def tab_forward(self) -> None:
        """HT: the next tab stop strictly after the cursor, else the last column."""
        self.pending_wrap = False
        for col in range(self.cursor_col + 1, self.cols):
            if self._tabs[col]:
                self.cursor_col = col
                return
        self.cursor_col = self.cols - 1

    def tab_back(self) -> None:
        """CBT (`CSI Z`): the previous tab stop strictly before the cursor, else column 0."""
        self.pending_wrap = False
        for col in range(self.cursor_col - 1, -1, -1):
            if self._tabs[col]:
                self.cursor_col = col
                return
        self.cursor_col = 0

    def set_tab_stop(self) -> None:
        self._tabs[self.cursor_col] = True

    def clear_tab_at_cursor(self) -> None:
        self._tabs[self.cursor_col] = False

    def clear_tab_stops(self) -> None:
        self._tabs = [False] * self.cols

    def _default_tabs(self) -> list[bool]:
        return [col % DEFAULT_TAB_STEP == 0 and col != 0 for col in range(self.cols)]

    def reset_tab_stops(self) -> None:
        self._tabs = self._default_tabs()

    # -- line motion and scrolling ---------------------------------------------------------

    def line_feed(self) -> None:
        """LF/VT/FF/IND: down one line; at the scroll-region bottom the region scrolls up."""
        self.pending_wrap = False
        if self.cursor_row == self.scroll_bottom:
            self._scroll_up(1)
        elif self.cursor_row < self.rows - 1:
            self.cursor_row += 1

    def reverse_index(self) -> None:
        """ESC M: up one line; at the scroll-region top the region scrolls down."""
        self.pending_wrap = False
        if self.cursor_row == self.scroll_top:
            self._scroll_down(1)
        elif self.cursor_row > 0:
            self.cursor_row -= 1

    def next_line(self) -> None:
        """NEL: CR followed by LF, per the VT100 control set."""
        self.carriage_return()
        self.line_feed()

    def cursor_next_line(self, count: int = 1) -> None:
        """CNL (`CSI E`): down `count` lines, CR — the region-scroll rules of LF apply per step.
        The count is clamped to the screen height: beyond that the steps cannot differ."""
        for _ in range(min(count, self.rows)):
            self.line_feed()
        self.carriage_return()

    def cursor_preceding_line(self, count: int = 1) -> None:
        """CPL (`CSI F`): up `count` lines, CR — reverse-index rules per step, height-clamped."""
        for _ in range(min(count, self.rows)):
            self.reverse_index()
        self.carriage_return()

    def set_scroll_region(self, top: int, bottom: int) -> None:
        """DECSTBM (`CSI r`), inclusive 0-based rows; invalid pairs reset to the full screen.
        Setting the region homes the cursor, as both DEC and xterm do."""
        if 0 <= top < bottom < self.rows:
            self.scroll_top = top
            self.scroll_bottom = bottom
        else:
            self.scroll_top = 0
            self.scroll_bottom = self.rows - 1
        self.set_cursor(0, 0)

    def _scroll_up(self, count: int) -> None:
        top, bottom = self.scroll_top, self.scroll_bottom
        count = min(max(count, 0), bottom - top + 1)
        if count == 0:
            return
        lines = self._lines()
        gone = lines[top : top + count]
        lines[top : bottom + 1] = lines[top + count : bottom + 1] + [
            self._blank_row() for _ in range(count)
        ]
        if top == 0 and self.scroll_out_hook is not None:
            for row in gone:
                self.scroll_out_hook(row)

    def _scroll_down(self, count: int) -> None:
        top, bottom = self.scroll_top, self.scroll_bottom
        count = min(max(count, 0), bottom - top + 1)
        if count == 0:
            return
        lines = self._lines()
        lines[top : bottom + 1] = [self._blank_row() for _ in range(count)] + lines[
            top : bottom - count + 1
        ]

    def scroll_up(self, count: int = 1) -> None:
        """SU (`CSI S`): content up, blanks in at the region bottom."""
        self._scroll_up(count)

    def scroll_down(self, count: int = 1) -> None:
        """SD (`CSI T`): content down, blanks in at the region top."""
        self._scroll_down(count)

    # -- writing -----------------------------------------------------------------------------

    def put_text(self, text: str) -> None:
        """Write decoded text at the cursor under the pen, honouring deferred wrap, IRM, wide
        cells and combining marks. Control characters must not arrive here (the parser owns
        them); nothing here raises, whatever the string."""
        cols = self.cols
        last = cols - 1
        row = self._lines()[self.cursor_row]
        col = self.cursor_col
        pen = self.pen
        for ch in text:
            if col == last or self.pending_wrap or self.insert_mode:
                # Anything with state attached: the last column, a deferred wrap, IRM.
                self.cursor_col = col
                self.put_char(ch)
                row = self._lines()[self.cursor_row]
                col = self.cursor_col
                continue
            code = ord(ch)
            if not 0x20 <= code < 0x7F and char_width(ch) != 1:
                # Wide or zero-width: a different geometry, so the same stateful escape.
                self.cursor_col = col
                self.put_char(ch)
                row = self._lines()[self.cursor_row]
                col = self.cursor_col
                continue
            row[col] = Cell(ch, pen)
            col += 1
        self.cursor_col = col

    def put_char(self, ch: str) -> None:
        """The one-character path: every special case (wrap, wide, combine, insert) lives here."""
        if not ch:
            return  # pragma: no cover - defensive: an empty string writes nothing
        width = char_width(ch)
        if width == 0:
            self._combine(ch)
            return
        if self.pending_wrap and self.wrap_automatic:
            self.line_feed()
            self.cursor_col = 0
        if self.insert_mode:
            self._insert_cells(ch, width)
            return
        row = self._lines()[self.cursor_row]
        if width == 2 and self.cursor_col >= self.cols - 1:
            # The pair does not fit in what is left of the line. With autowrap the whole glyph
            # moves to the next line first (never split across lines); with wrap off — or on a
            # 1-column screen, where it never fits — the last column is blanked instead.
            if self.wrap_automatic and self.cols >= 2:
                self.line_feed()
                self.cursor_col = 0
                row = self._lines()[self.cursor_row]
            else:
                row[self.cols - 1] = self._blank_cell()
                self.pending_wrap = False
                return
        if width == 1:
            row[self.cursor_col] = Cell(ch, self.pen)
        else:
            row[self.cursor_col : self.cursor_col + 2] = [Cell(ch, self.pen), Cell("", self.pen)]
        end = self.cursor_col + width - 1
        if end >= self.cols - 1:
            self.cursor_col = self.cols - 1
            self.pending_wrap = self.wrap_automatic
        else:
            self.cursor_col = end + 1

    def _combine(self, ch: str) -> None:
        """Attach a zero-width mark to the stream-preceding cell, capped at MAX_COMBINING_CHARS."""
        if self.cursor_col > 0:
            row = self._lines()[self.cursor_row]
            index = self.cursor_col - 1
        elif self.cursor_row > 0:
            row = self._lines()[self.cursor_row - 1]
            index = self.cols - 1
        else:
            return
        base = row[index]
        if base.char == "" or len(base.char) >= MAX_COMBINING_CHARS + 1:
            return
        row[index] = Cell(base.char + ch, base.attrs)

    def _insert_cells(self, ch: str, width: int) -> None:
        row = self._lines()[self.cursor_row]
        col = self.cursor_col
        width = min(width, self.cols - col)
        if width <= 0:
            return
        cells = [Cell(ch, self.pen)] if width == 1 else [Cell(ch, self.pen), Cell("", self.pen)]
        row[col : self.cols] = cells + row[col : self.cols - width]
        self.cursor_col = min(col + len(cells), self.cols - 1)
        self.pending_wrap = self.cursor_col == self.cols - 1 and self.wrap_automatic
        _normalize_row_cells(row, self._blank_cell)

    # -- erase ---------------------------------------------------------------------------------

    def erase_line(self, mode: int) -> None:
        """EL: 0 to end from cursor, 1 to cursor inclusive, 2 whole line (3 == 2)."""
        row = self._lines()[self.cursor_row]
        start, stop = (self.cursor_col, self.cols) if mode == 0 else (
            (0, self.cursor_col + 1) if mode == 1 else (0, self.cols)
        )
        row[start:stop] = [self._blank_cell()] * (stop - start)
        # The only damage an erase can do is erase a wide glyph's own half and leave the
        # other stranded: EL1 erases *through* the cursor, so a continuation one cell past
        # it may have lost its base. One targeted fix, not a row scan (the §8 cost rule).
        if mode == 1 and stop < self.cols and row[stop].char == "":
            row[stop] = self._blank_cell()

    def erase_display(self, mode: int) -> None:
        """ED: 0 cursor→screen end, 1 screen start→cursor, 2/3 whole screen (BCE throughout).
        Mode 3's extra (scrollback) does not exist in this model — §11 P10 bounds it; P11's ring
        owns history."""
        lines = self._lines()
        if mode == 0:
            self.erase_line(0)
            span = range(self.cursor_row + 1, self.rows)
        elif mode == 1:
            self.erase_line(1)
            span = range(0, self.cursor_row)
        else:
            span = range(0, self.rows)
        for row_index in span:
            lines[row_index] = self._blank_row()

    def erase_chars(self, count: int) -> None:
        """ECH (`CSI X`): blank `count` cells from the cursor without moving it."""
        row = self._lines()[self.cursor_row]
        stop = min(self.cursor_col + count, self.cols)
        row[self.cursor_col:stop] = [self._blank_cell()] * (stop - self.cursor_col)
        if stop < self.cols and row[stop].char == "":  # orphaned continuation, same rule as EL1
            row[stop] = self._blank_cell()

    # -- line and character insert/delete ----------------------------------------------------------

    def insert_lines(self, count: int) -> None:
        """IL: blanks in at the cursor row; rows shift down inside the scroll region. Outside
        the region the VT100 ignores it (xterm agrees)."""
        if not self.scroll_top <= self.cursor_row <= self.scroll_bottom:
            return
        top = self.cursor_row
        bottom = self.scroll_bottom
        count = min(max(count, 0), bottom - top + 1)
        if count == 0:
            return
        lines = self._lines()
        lines[top : bottom + 1] = [self._blank_row() for _ in range(count)] + lines[
            top : bottom - count + 1
        ]

    def delete_lines(self, count: int) -> None:
        """DL: rows shift up inside the scroll region; blanks in at its bottom."""
        if not self.scroll_top <= self.cursor_row <= self.scroll_bottom:
            return
        top = self.cursor_row
        bottom = self.scroll_bottom
        count = min(max(count, 0), bottom - top + 1)
        if count == 0:
            return
        lines = self._lines()
        lines[top : bottom + 1] = lines[top + count : bottom + 1] + [
            self._blank_row() for _ in range(count)
        ]

    def insert_chars(self, count: int) -> None:
        """ICH: shift the row right from the cursor; cells pushed off the end are lost."""
        count = min(max(count, 0), self.cols - self.cursor_col)
        if count == 0:
            return
        row = self._lines()[self.cursor_row]
        row[self.cursor_col : self.cols] = [self._blank_cell() for _ in range(count)] + row[
            self.cursor_col : self.cols - count
        ]
        _normalize_row_cells(row, self._blank_cell)

    def delete_chars(self, count: int) -> None:
        """DCH: shift the row left from the cursor; blanks in at the end."""
        count = min(max(count, 0), self.cols - self.cursor_col)
        if count == 0:
            return
        row = self._lines()[self.cursor_row]
        row[self.cursor_col : self.cols] = row[self.cursor_col + count : self.cols] + [
            self._blank_cell() for _ in range(count)
        ]
        _normalize_row_cells(row, self._blank_cell)

    # -- save/restore --------------------------------------------------------------------------

    def save_cursor(self, slot: str = "dec") -> None:
        """DECSC (`ESC 7`), SCOSC (`CSI s`), and `?1048h` all land here. Charset *designation*
        is screen state (saved by nothing, reset by RIS); the GL invocation travels with the
        cursor, which is what DECSC actually protected on a VT100."""
        self._saved[slot] = {
            "row": self.cursor_row,
            "col": self.cursor_col,
            "pen": self.pen,
            "origin": self.origin_mode,
            "wrap": self.wrap_automatic,
            "pending": self.pending_wrap,
            "gl_is_g1": self.gl_is_g1,
        }

    def restore_cursor(self, slot: str = "dec") -> None:
        """DECRC (`ESC 8`) / SCORC (`CSI u`) / `?1048l`: an unsaved slot restores to home under
        the default pen — xterm's documented fallback, and the total function the parser wants."""
        state = self._saved.get(slot)
        if state is None:
            self.pen = RESET
            self.origin_mode = False
            self.wrap_automatic = True
            self.set_cursor(0, 0)
            return
        self.pen = state["pen"]
        self.origin_mode = state["origin"]
        self.wrap_automatic = state["wrap"]
        self.gl_is_g1 = state["gl_is_g1"]
        self.cursor_row = min(state["row"], self.rows - 1)
        self.cursor_col = min(state["col"], self.cols - 1)
        self.pending_wrap = state["pending"] and self.wrap_automatic

    # -- alternate screen -----------------------------------------------------------------------

    def set_alternate_screen(self, on: bool) -> None:
        """Switch buffers. Entering builds a fresh blank alternate (the state every program that
        uses 47/1047/1049 assumes); leaving discards it, restoring the main grid untouched."""
        if on and self._active != 1:
            self._buffers[1] = self._blank_grid()
            self._active = 1
            self.alt_screen = True
            self._clamp_cursor()
        elif not on and self._active == 1:
            self._active = 0
            self._buffers[1] = None
            self.alt_screen = False
            self._clamp_cursor()

    # -- DEC private modes and resets -------------------------------------------------------------

    def set_mode(self, mode: int, on: bool) -> None:
        """Apply one tracked DEC private mode. Modes outside `TRACKED_DEC_MODES` do nothing —
        the subset table lists each ignored one with its reason (§11 P10: honour vs ignore,
        justified row by row)."""
        if mode not in TRACKED_DEC_MODES:
            return
        if mode == MODE_ORIGIN:
            self.origin_mode = on
        elif mode == MODE_AUTO_WRAP:
            self.wrap_automatic = on
            if not on:
                self.pending_wrap = False
        elif mode == MODE_CURSOR_VISIBLE:
            self.cursor_visible = on
        elif mode == MODE_APPLICATION_CURSOR:
            self.app_cursor_keys = on
        elif mode == MODE_APPLICATION_KEYPAD:
            self.app_keypad = on
        elif mode == MODE_BRACKETED_PASTE:
            self.bracketed_paste = on
        elif mode == MODE_SYNC_OUTPUT:
            self.sync_output = on
        elif mode in (MODE_ALT_SCREEN_LEGACY, MODE_ALT_SCREEN):
            self.set_alternate_screen(on)
        elif mode == MODE_SAVE_CURSOR_1048:
            (self.save_cursor if on else self.restore_cursor)("dec")
        elif mode == MODE_ALT_SCREEN_CLEAR:
            if on:
                self.save_cursor("alt")
                self.set_alternate_screen(True)
            else:
                self.set_alternate_screen(False)
                self.restore_cursor("alt")

    def set_ansi_mode(self, mode: int, on: bool) -> None:
        """ANSI `CSI Ps h/l`: IRM (4) is the only mode the model acts on; the subset table
        records the rest (12, 20 …) as ignored."""
        if mode == MODE_INSERT:
            self.insert_mode = on

    def align_screen(self) -> None:
        """DECALN (`ESC # 8`): fill with 'E' under default attributes — vttest's alignment page;
        cheap to honour and it makes the grid human-checkable."""
        lines = self._lines()
        cell = Cell("E", RESET)
        for row_index in range(self.rows):
            lines[row_index] = [cell] * self.cols

    def reset(self) -> None:
        """RIS (`ESC c`): full power-on reset — grids blank, cursor home, region full, default
        tabs, shipped mode values, save slots dropped. Window titles survive: DEC reset does not
        clear the title and neither does this."""
        self._buffers = [self._blank_grid(), None]
        self._active = 0
        self.alt_screen = False
        self.cursor_row = 0
        self.cursor_col = 0
        self.pen = RESET
        self.pending_wrap = False
        self.cursor_visible = True
        self.scroll_top = 0
        self.scroll_bottom = self.rows - 1
        self.origin_mode = False
        self.wrap_automatic = True
        self.insert_mode = False
        self.app_cursor_keys = False
        self.app_keypad = False
        self.bracketed_paste = False
        self.sync_output = False
        self._tabs = self._default_tabs()
        self.g0_special = False
        self.g1_special = False
        self.gl_is_g1 = False
        self._saved.clear()

    def soft_reset(self) -> None:
        """DECSTR (`CSI ! p`): modes, region, tabs, pen and cursor go to defaults; screen
        content, save slots, buffers and titles stay."""
        self.pen = RESET
        self.origin_mode = False
        self.wrap_automatic = True
        self.insert_mode = False
        self.cursor_visible = True
        self.scroll_top = 0
        self.scroll_bottom = self.rows - 1
        self._tabs = self._default_tabs()
        self.g0_special = False
        self.g1_special = False
        self.gl_is_g1 = False
        self.set_cursor(0, 0)

    # -- titles and OSC ----------------------------------------------------------------------------

    def set_title(self, data: str) -> None:
        """OSC 2 (window title) and OSC 0 (icon *and* title)."""
        self.title = data[:MAX_TITLE_CHARS]

    def set_icon_name(self, data: str) -> None:
        self.icon_name = data[:MAX_TITLE_CHARS]

    def handle_osc(self, code: int | None, data: str) -> None:
        """One completed OSC sequence: titles pass through, everything else is kept as an event
        for the owner to drain (`take_osc_events`) — "ignore what we do not know" means the model
        refuses to *act* on it, not that it hides it (§11 P10's OSC row; P12 drains OSC 52)."""
        if code == 0:
            self.set_title(data)
            self.set_icon_name(data)
        elif code == 1:
            self.set_icon_name(data)
        elif code == 2:
            self.set_title(data)
        self._osc_events.append(OscEvent(code, data))

    def bell(self) -> None:
        """BEL: counted, never sounded — the model has no speaker; §13 anti-goal "not a
        general-purpose anything" applies to noise too. P11 decides whether a count means a
        visual flash."""
        self.bell_count += 1

    def handle_osc_oversize(self, code: int | None) -> None:
        """The parser's limit decision, recorded as data: the whole sequence was refused, never
        a truncated half."""
        self._osc_events.append(OscEvent(code, "", truncated=True))

    # -- resizing ------------------------------------------------------------------------------------

    def resize(self, rows: int, cols: int) -> None:
        """Adopt a new size. No reflow: content is truncated at the old right edge or padded
        blank, rows dropped from the bottom or appended blank — the VT100's own behaviour under
        SIGWINCH and the honest story for a program that redraws anyway (vim and htop both do).
        Scroll region and cursor clamp; tab stops keep what still fits and default the new
        columns. If truncation deleted *every* stop, the defaults come back (xterm agrees)."""
        if rows < MIN_ROWS or cols < MIN_COLS:
            raise ValueError(f"screen must be at least {MIN_ROWS}x{MIN_COLS}, got {rows}x{cols}")
        old_tabs = self._tabs
        self.rows, self.cols = rows, cols
        self._buffers = [
            self._resize_grid(grid) if grid is not None else None for grid in self._buffers
        ]
        defaults = self._default_tabs()
        tabs = [old_tabs[col] if col < len(old_tabs) else defaults[col] for col in range(cols)]
        if cols > DEFAULT_TAB_STEP and not any(tabs):
            tabs = defaults
        self._tabs = tabs
        if not 0 <= self.scroll_top < self.scroll_bottom <= rows - 1:
            self.scroll_top, self.scroll_bottom = 0, rows - 1
        self._clamp_cursor()

    def _resize_grid(self, grid: list[list[Cell]]) -> list[list[Cell]]:
        blank = Cell(" ", RESET)
        rows: list[list[Cell]] = []
        for row_index in range(self.rows):
            source = grid[row_index] if row_index < len(grid) else None
            if source is None:
                rows.append([blank] * self.cols)
                continue
            row = source[: self.cols]
            if len(row) < self.cols:
                row = row + [blank] * (self.cols - len(row))
            else:
                row = list(row)
            _normalize_row_cells(row, lambda: self._blank_cell())
            rows.append(row)
        return rows

    def _clamp_cursor(self) -> None:
        self.cursor_row = min(self.cursor_row, self.rows - 1)
        self.cursor_col = min(self.cursor_col, self.cols - 1)
        if self.cursor_col < self.cols - 1 or not self.wrap_automatic:
            self.pending_wrap = False

    # -- invariants ---------------------------------------------------------------------------------------

    def validate(self) -> None:
        """Assert the model's own bounds — called by every test after every feed. Not paranoia
        theatre: this is the check that turns "no unbounded growth" from prose into a gate (§8),
        and it raises AssertionError rather than quietly fixing anything."""
        lines = self._lines()
        assert len(lines) == self.rows, f"buffer has {len(lines)} rows, model says {self.rows}"
        for row_index, row in enumerate(lines):
            assert len(row) == self.cols, f"row {row_index} has {len(row)} cells, model says {self.cols}"
            for cell in row:
                assert len(cell.char) <= MAX_COMBINING_CHARS + 1, "cell character is bounded"
        assert 0 <= self.cursor_row < self.rows, "cursor row in bounds"
        assert 0 <= self.cursor_col < self.cols, "cursor col in bounds"
        # top == bottom only when the screen is one row tall — a 1-row "region" that cannot
        # scroll is the sane degenerate case, not a corruption.
        assert 0 <= self.scroll_top <= self.scroll_bottom < self.rows, "scroll region sane"
        assert len(self._tabs) == self.cols, "tab stop row sized to the grid"
        assert len(self._responses) <= MAX_RESPONSES, "response queue bounded"
        assert len(self._osc_events) <= MAX_OSC_EVENTS, "OSC ring bounded"
        assert len(self.title) <= MAX_TITLE_CHARS, "title bounded"
        assert len(self.icon_name) <= MAX_TITLE_CHARS, "icon name bounded"
        if not self.alternate_active:
            assert self._buffers[1] is None, "the alternate buffer exists only while active"

    # -- comparison snapshot ----------------------------------------------------------------------------------

    def snapshot(self) -> tuple:
        """Everything a chunk-invariance test must agree on: both grids, cursor state, region,
        tabs, modes, titles. Cheap to build (tuples of frozen cells), never a live view."""
        return (
            self.rows,
            self.cols,
            tuple(tuple(row) for row in self._buffers[0]),
            None if self._buffers[1] is None else tuple(tuple(row) for row in self._buffers[1]),
            (
                self.cursor_row,
                self.cursor_col,
                self.pen,
                self.pending_wrap,
                self.cursor_visible,
            ),
            (self.scroll_top, self.scroll_bottom),
            tuple(self._tabs),
            (
                self.origin_mode,
                self.wrap_automatic,
                self.insert_mode,
                self.app_cursor_keys,
                self.app_keypad,
                self.bracketed_paste,
                self.sync_output,
                self.alt_screen,
                self.g0_special,
                self.g1_special,
                self.gl_is_g1,
            ),
            (self.title, self.icon_name),
            self.bell_count,
        )


def _normalize_row_cells(row: list[Cell], blank) -> None:
    """Repair one row's wide-pair integrity in place.

    A continuation cell (`char == ""`) whose predecessor is not a wide glyph is an orphan from a
    shift or a truncation and becomes a blank; a wide glyph stranded in the final column (no
    room for its continuation) is blanked too. This is the model's single answer to "the pair
    got separated" — ICH/DCH/insert-mode/resize all route through it rather than each inventing
    its own repair (§1's rule against parallel mechanisms).
    """
    cols = len(row)
    if cols == 1:
        cell = row[0]
        if cell.char == "" or char_width(cell.char[:1]) == 2:
            row[0] = blank()
        return
    for index in range(cols):
        cell = row[index]
        if cell.char == "":
            if not (index > 0 and char_width(row[index - 1].char[:1]) == 2):
                row[index] = blank()
    last = row[cols - 1]
    if last.char and char_width(last.char[:1]) == 2:
        row[cols - 1] = blank()


__all__ = [
    "DEC_SPECIAL_GRAPHICS",
    "MAX_COMBINING_CHARS",
    "MAX_OSC_EVENTS",
    "MAX_RESPONSES",
    "MAX_TITLE_CHARS",
    "Cell",
    "OscEvent",
    "Screen",
    "char_width",
]
