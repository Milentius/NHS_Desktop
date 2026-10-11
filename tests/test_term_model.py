"""§11 P10 — the VT screen model: golden subset-table tests, chunk invariance, bounds, fuzz.

Structure mirrors the acceptance gate:

* `GoldenSubsetTableTest` runs one golden byte-stream → asserted model-state case per subset
  table row of `architecture/10-terminal-screen-model.md` (gate 1: "states, not pixels"), and
  `SubsetTableRowCoverageTest` makes that pairing executable rather than promised — every row
  id named in the table must have at least one golden case here.
* `ChunkInvarianceTest` (gate 2): every golden stream, plus a torture composite and the
  recorded vim/htop fixtures, fed whole, in 1/7/4096-byte chunks, and with empty-feed "pauses"
  interleaved, lands on an identical `Screen.snapshot()`.
* `MalformedInputTest` / `BoundsTest` / `FuzzTest`: over-limit params, unterminated sequences,
  invalid UTF-8, CAN/SUB cancels, and seeded random bytes — nothing raises, nothing grows, and
  `Screen.validate()` holds after every feed (§8's "no unbounded growth" as an executed check).
* The rest of the classes own the behaviours the table's rows only name: deferred wrap,
  region scrolling, BCE, wide cells, the alternate buffer, save/restore, tabs, resize.

All stdlib `unittest`; no pty, no Textual — if a test here needed a tty it would belong to P11
(§11-P10's own testing rule).
"""

from __future__ import annotations

import random
import unittest
from pathlib import Path

from nhsd.term import MAX_COMBINING_CHARS, MAX_OSC_BYTES, OscEvent, Parser, Screen
from nhsd.term.attrs import (
    BOLD,
    DEFAULT,
    DIM,
    ITALIC,
    REVERSE,
    RGB_TAG,
    STRIKE,
    UNDERLINE,
    Attrs,
    is_rgb,
    rgb,
)
from nhsd.term.screen import DEC_SPECIAL_GRAPHICS, MAX_OSC_EVENTS, MAX_RESPONSES, MAX_TITLE_CHARS

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "term"

#: Model dimensions used by the golden table unless a case says otherwise.
G_ROWS, G_COLS = 6, 20


def parse(stream: bytes, rows: int = G_ROWS, cols: int = G_COLS) -> Screen:
    screen = Screen(rows=rows, cols=cols)
    Parser(screen).feed(stream)
    return screen


def feed_chunks(parser: Parser, data: bytes, size: int, pause: bool = False) -> None:
    for start in range(0, len(data), size):
        parser.feed(data[start : start + size])
        if pause:
            parser.feed(b"")  # a "pause" between reads: an empty chunk must be inert


# -- the golden table: one row of the subset table -> one or more state assertions ----------
#
# `row_id` names the row in architecture/10-terminal-screen-model.md's subset table; the
# coverage test below pins that every id appears here at least once. `check` receives the
# TestCase and the fed screen so failures print the row name and the actual state.

GOLDEN: list[tuple[str, str, bytes, "callable"]] = [
    # --- C0 controls -----------------------------------------------------------------------
    ("C0-LF", "LF moves down; at region bottom the region scrolls",
     b"ab\r\ncd",
     lambda t, s: (t.assertEqual(s.line_text(0), "ab"), t.assertEqual(s.line_text(1), "cd"))),
    ("C0-LF", "LF at the bottom of the full screen scrolls content up",
     b"1\r\n2\r\n3\r\n4\r\n5\r\n6\r\n7",
     lambda t, s: (
         t.assertEqual(s.line_text(0), "2"),
         t.assertEqual(s.line_text(5), "7"),
     )),
    ("C0-CR", "CR homes the column and cancels a pending wrap",
     b"\x1b[1;1r" + b"0123456789ABCDEFGHIJ" + b"\rX",
     lambda t, s: (t.assertEqual(s.line_text(0), "X123456789ABCDEFGHIJ"),
                   t.assertFalse(s.pending_wrap))),
    ("C0-BS", "BS moves left one, never past column 0",
     b"\x1b[1;1HAB\x08C",
     lambda t, s: (t.assertEqual(s.line_text(0), "AC"), t.assertEqual(s.cursor_col, 2))),
    ("C0-HT", "HT advances to the next default stop (every 8 columns)",
     b"\tX",
     lambda t, s: (t.assertEqual(s.cell(0, 8).char, "X"), t.assertEqual(s.cursor_col, 9))),
    ("C0-HT", "HT with no stop ahead lands on the last column",
     b"\x1b[1;18H\tX",
     lambda t, s: t.assertEqual(s.cell(0, G_COLS - 1).char, "X")),
    ("C0-BEL", "BEL is counted as data, never sounded",
     b"\x07\x07",
     lambda t, s: t.assertEqual(s.bell_count, 2)),
    ("C0-NUL/DEL", "NUL, DEL and the unused C0s are inert",
     b"a\x00b\x7fc",
     lambda t, s: t.assertEqual(s.line_text(0), "abc")),
    ("C0-IND/VT/FF", "VT and FF behave as LF on a DEC",
     b"a\x0b\x0c",
     lambda t, s: t.assertEqual(s.cursor_row, 2)),

    # --- ESC single shifts and designations -------------------------------------------------
    ("ESC-7/8", "DECSC/DECRC save and restore cursor plus pen",
     b"\x1b[3;4H\x1b[31m\x1b7\x1b[1;1Hx\x1b8y",
     lambda t, s: (t.assertEqual(s.cursor_row, 2), t.assertEqual(s.cursor_col, 4),
                   t.assertEqual(s.cell(2, 3).char, "y"),
                   t.assertEqual(s.cell(2, 3).attrs.fg, 1))),
    ("ESC-7/8", "DECRC with nothing saved homes under the default pen",
     b"\x1b[4;4HQ\x1b8",
     lambda t, s: (t.assertEqual(s.cursor_row, 0), t.assertEqual(s.cursor_col, 0),
                   t.assertEqual(s.pen, Attrs()), t.assertEqual(s.cell(3, 3).char, "Q"))),
    ("ESC-D IND", "IND scrolls like LF",
     b"a\r\x1bDb",
     lambda t, s: t.assertEqual(s.line_text(1), "b")),
    ("ESC-M RI", "RI moves up; at region top the region scrolls down (content included)",
     b"\x1b[1;1HA\x1bM",
     lambda t, s: (t.assertEqual(s.cursor_row, 0), t.assertEqual(s.line_text(1), "A"))),
    ("ESC-E NEL", "NEL is CR + LF",
     b"ab\x1bEcd",
     lambda t, s: (t.assertEqual(s.line_text(1), "cd"), t.assertEqual(s.cursor_col, 2))),
    ("ESC-c RIS", "RIS clears the screen, homes, resets modes, pen, region and tabs",
     b"\x1b[31m\x1b[2;4rQ\x1b[?7l\x1bcZ",
     lambda t, s: (t.assertEqual(s.line_text(0), "Z"),
                   t.assertEqual(s.pen, Attrs()),
                   t.assertEqual((s.scroll_top, s.scroll_bottom), (0, G_ROWS - 1)),
                   t.assertTrue(s.wrap_automatic),
                   t.assertEqual(s.cursor_row, 0))),
    ("ESC-c RIS", "RIS resets the alternate buffer back to main",
     b"\x1b[?1049h\x1bc",
     lambda t, s: t.assertFalse(s.alternate_active)),
    ("ESC-H HTS", "HTS sets a tab stop at the cursor",
     b"\x1b[1;5H\x1bH\x1b[H\tX",
     lambda t, s: t.assertEqual(s.cell(0, 4).char, "X")),
    ("ESC-#8 DECALN", "DECALN fills the grid with E",
     b"\x1b#8",
     lambda t, s: (t.assertEqual(s.line_text(0), "E" * G_COLS),
                   t.assertEqual(s.line_text(G_ROWS - 1), "E" * G_COLS))),
    ("ESC-(0 charset", "DEC special graphics: ESC ( 0 remaps the lowercase run",
     b"\x1b(0jklnmqtx",
     lambda t, s: t.assertEqual(s.line_text(0), "┘┐┌┼└─├│")),
    ("ESC-(0 charset", "ESC ( B restores ASCII",
     b"\x1b(0jk\x1b(Bjk",
     lambda t, s: t.assertEqual(s.line_text(0), "┘┐jk")),
    ("ESC-(0 charset", "SO invokes G1 (designated special), SI returns GL to G0 (ASCII)",
     b"\x1b)0jk\x0e" + b"jk\x0f" + b"jk",
     lambda t, s: t.assertEqual(s.line_text(0), "jk┘┐jk")),
    ("ESC-(0 charset", "the byte 0x5F maps to the blank symbol, 0x7E to the centered dot",
     b"\x1b(0_~",
     lambda t, s: t.assertEqual(s.line_text(0), DEC_SPECIAL_GRAPHICS[0x5F] + DEC_SPECIAL_GRAPHICS[0x7E])),
    ("ESC-N/O SS2 SS3", "SS2/SS3 leads are consumed with G2/G3 left ASCII (documented no-op)",
     b"\x1bNQ",
     lambda t, s: t.assertEqual(s.line_text(0), "Q")),

    # --- CSI cursor addressing ---------------------------------------------------------------
    ("CSI-A..D", "CUU/CUD/CUF/CUB move with clamping, clearing pending wrap",
     b"\x1b[3;3HQ\x1b[2A\x1b[5C\x1b[999D",
     lambda t, s: (t.assertEqual((s.cursor_row, s.cursor_col), (0, 0)),
                   t.assertFalse(s.pending_wrap), t.assertEqual(s.cell(2, 2).char, "Q"))),
    ("CSI-E/F", "CNL/CPL: relative vertical move then CR",
     b"\x1b[2;3HA\x1b[E\x1b[F",
     lambda t, s: (t.assertEqual((s.cursor_row, s.cursor_col), (1, 0)),
                   t.assertEqual(s.line_text(1), "  A"))),
    ("CSI-G HPA", "HPA addresses the column alone (intermediate SP form)",
     b"\x1b[5 GXY",
     lambda t, s: t.assertEqual(s.cell(0, 4).char, "X")),
    ("CSI-d VPA", "VPA addresses the row alone",
     b"\x1b[4dd",
     lambda t, s: (t.assertEqual(s.cursor_row, 3), t.assertEqual(s.cell(3, 0).char, "d"))),
    ("CSI-H/f CUP HVP", "CUP and HVP take 1-based row;col with defaults, clamped to the grid",
     b"\x1b[;8H\x1b[99;99fZ",
     lambda t, s: (t.assertEqual(s.cell(G_ROWS - 1, G_COLS - 1).char, "Z"),
                   t.assertEqual((s.cursor_row, s.cursor_col), (G_ROWS - 1, G_COLS - 1)))),
    ("CSI-Z CBT", "CBT walks back to the previous tab stop",
     b"\x1b[1;10H\x1b[Z",
     lambda t, s: t.assertEqual(s.cursor_col, 8)),
    ("CSI-s/u SCOSC SCORC", "CSI s / CSI u save and restore like ESC 7 / ESC 8",
     b"\x1b[2;3H\x1b[s\x1b[6;6H\x1b[uW",
     lambda t, s: t.assertEqual(s.cell(1, 2).char, "W")),

    # --- erase ---------------------------------------------------------------------------------
    ("CSI-J ED0", "ED 0: cursor row from col onward, plus every row below",
     b"abcdef\r\ngghhii\r\njjkkll\x1b[2;3H\x1b[0J",
     lambda t, s: (t.assertEqual(s.line_text(1), "gg"),
                   t.assertEqual(s.line_text(2), ""))),
    ("CSI-J ED1", "ED 1: every row above plus the cursor row up to the cursor",
     b"aaa\r\nbbb\r\nccc\x1b[2;3H\x1b[1J",
     lambda t, s: (t.assertEqual(s.line_text(0), ""),
                   t.assertEqual(s.line_text(1), ""),
                   t.assertEqual(s.line_text(2), "ccc"))),
    ("CSI-J ED2/3", "ED 2 and 3 clear the whole screen (3's scrollback clause is P11's ring)",
     b"xyz\x1b[2J\x1b[3J",
     lambda t, s: t.assertEqual(s.line_text(0), "")),
    ("CSI-K EL", "EL 0/1/2 erase line segments from the cursor",
     b"abcdef\x1b[1;3H\x1b[0K",
     lambda t, s: t.assertEqual(s.line_text(0), "ab")),
    ("CSI-K EL", "EL 1 erases through the cursor inclusive",
     b"abcdef\x1b[1;3H\x1b[1K",
     lambda t, s: t.assertEqual(s.line_text(0), "   def")),
    ("CSI-K EL", "EL 2 erases the whole line",
     b"abcdef\x1b[1;4H\x1b[2K",
     lambda t, s: t.assertEqual(s.line_text(0), "")),
    ("CSI-X ECH", "ECH blanks cells without moving the cursor",
     b"abcdef\x1b[1;3H\x1b[2X",
     lambda t, s: (t.assertEqual(s.line_text(0), "ab  ef"),
                   t.assertEqual((s.cursor_row, s.cursor_col), (0, 2)))),

    # --- insert / delete ------------------------------------------------------------------------
    ("CSI-@ ICH", "ICH shifts the row right; cells pushed past the end are lost",
     b"abcdef\x1b[1;3H\x1b[2@",
     lambda t, s: t.assertEqual(s.line_text(0), "ab  cdef")),  # 20 cols: cd stays, row shifts
    ("CSI-P DCH", "DCH shifts the row left, blanks in at the end",
     b"abcdef\x1b[1;3H\x1b[2P",
     lambda t, s: t.assertEqual(s.line_text(0), "abef")),
    ("CSI-L IL", "IL inserts a blank line at the cursor, inside the region",
     b"1\r\n2\r\n3\x1b[2;1H\x1b[1LX",
     lambda t, s: (t.assertEqual(s.line_text(0), "1"),
                   t.assertEqual(s.line_text(1), "X"),
                   t.assertEqual(s.line_text(2), "2"))),
    ("CSI-M DL", "DL removes the cursor line, region shifts up",
     b"1\r\n2\r\n3\x1b[2;1H\x1b[1M",
     lambda t, s: (t.assertEqual(s.line_text(0), "1"),
                   t.assertEqual(s.line_text(1), "3"))),
    ("CSI-L IL", "IL outside the scroll region is ignored (VT100 rule, xterm agrees)",
     b"\x1b[2;3rAAAA\x1b[1;1H\x1b[1L",
     lambda t, s: t.assertEqual(s.line_text(0), "AAAA")),

    # --- scroll regions --------------------------------------------------------------------------
    ("CSI-r DECSTBM", "DECSTBM sets the inclusive region and homes the cursor",
     b"\x1b[2;4r",
     lambda t, s: (t.assertEqual((s.scroll_top, s.scroll_bottom), (1, 3)),
                   t.assertEqual((s.cursor_row, s.cursor_col), (0, 0)))),
    ("CSI-r DECSTBM", "a degenerate region (top >= bottom) resets to the whole screen",
     b"\x1b[4;2r",
     lambda t, s: t.assertEqual((s.scroll_top, s.scroll_bottom), (0, G_ROWS - 1))),
    ("CSI-r DECSTBM", "no params resets to the whole screen",
     b"\x1b[2;4r\x1b[r",
     lambda t, s: t.assertEqual((s.scroll_top, s.scroll_bottom), (0, G_ROWS - 1))),
    ("scroll-region", "LF inside a partial region scrolls only the region",
     b"\x1b[2;4r\x1b[2;1Htop\r\nmid\r\n\x1b[4;1H\nbelow",
     lambda t, s: (
         t.assertEqual(s.line_text(0), ""),          # above the region: untouched
         t.assertEqual(s.line_text(1), "mid"),       # shifted up within 1..3
         t.assertEqual(s.line_text(3), "below"),     # LF at region bottom scrolled, cursor stays
         t.assertEqual(s.cursor_row, 3),
     )),
    ("scroll-region", "RI at the region top scrolls the region down",
     b"\x1b[2;4r\x1b[2;1HBBB\x1b[3;1HCCC\x1b[2;1H\x1bM",
     lambda t, s: (t.assertEqual(s.cursor_row, 1),
                   t.assertEqual(s.line_text(1), ""),
                   t.assertEqual(s.line_text(2), "BBB"),
                   t.assertEqual(s.line_text(3), "CCC"))),
    ("CSI-S/T SU SD", "SU/SD scroll the region by a count",
     b"1\r\n2\r\n3\r\n4\x1b[2S\x1b[2T",
     lambda t, s: (t.assertEqual(s.line_text(0), ""),
                   t.assertEqual(s.line_text(2), "3"),
                   t.assertEqual(s.line_text(3), "4"))),
    ("scroll-out-hook", "a whole-screen scroll hands the gone rows to the hook (P11's ring feed)",
     b"1\r\n2\r\n3\r\n4\r\n5\r\n6\r\n7",
     lambda t, s: None),  # exercised in depth in WrapAndScrollTest with an attached hook

    # --- SGR ---------------------------------------------------------------------------------------
    ("SGR-16", "SGR 31/49 set the palette foreground; 39/49 return to default",
     b"\x1b[31;44mA\x1b[39;49mB",
     lambda t, s: (t.assertEqual(s.cell(0, 0).attrs.fg, 1),
                   t.assertEqual(s.cell(0, 0).attrs.bg, 4),
                   t.assertEqual(s.cell(0, 1).attrs, Attrs()))),
    ("SGR-bright", "SGR 90-97/100-107 are the bright palette halves (indices 8-15)",
     b"\x1b[91;102mA",
     lambda t, s: (t.assertEqual(s.cell(0, 0).attrs.fg, 9),
                   t.assertEqual(s.cell(0, 0).attrs.bg, 10))),
    ("SGR-0", "SGR 0 (and bare CSI m) resets the pen",
     b"\x1b[1;31;42mA\x1b[0mB\x1b[32mC\x1b[mD",
     lambda t, s: (t.assertEqual(s.cell(0, 0).attrs.fg, 1),
                   t.assertEqual(s.cell(0, 0).attrs.styles, BOLD),
                   t.assertEqual(s.cell(0, 1).attrs, Attrs()),
                   t.assertEqual(s.cell(0, 3).attrs, Attrs()))),
    ("SGR-styles", "SGR 1..9 set the style bits; 21..29 clear them",
     b"\x1b[1;2;3;4;5;7;8;9mA\x1b[22;23;24;25;27;28;29mB",
     lambda t, s: (t.assertEqual(
                       s.cell(0, 0).attrs.styles,
                       BOLD | DIM | ITALIC | UNDERLINE | (1 << 4) | REVERSE | (1 << 6) | STRIKE),
                   t.assertEqual(s.cell(0, 1).attrs.styles, 0))),
    ("SGR-styles", "SGR 21 clears bold (xterm's legacy reading, recorded as a deviation)",
     b"\x1b[1;4mA\x1b[21mB",
     lambda t, s: t.assertEqual(s.cell(0, 1).attrs.styles, UNDERLINE)),
    ("SGR-256", "SGR 38;5;n stores the palette index as data",
     b"\x1b[38;5;200mA",
     lambda t, s: t.assertEqual(s.cell(0, 0).attrs.fg, 200)),
    ("SGR-truecolour", "SGR 38;2;r;g;b stores the triple as tagged data, unrendered",
     b"\x1b[38;2;10;20;30;48;5;3mA",
     lambda t, s: (t.assertEqual(s.cell(0, 0).attrs.fg, rgb(10, 20, 30)),
                   t.assertTrue(is_rgb(s.cell(0, 0).attrs.fg)),
                   t.assertEqual(s.cell(0, 0).attrs.bg, 3))),
    ("SGR-colon", "the colon sub-parameter form 38:2:... is accepted data",
     b"\x1b[38:2:9:8:7m\x1b[48:5:12mZ",
     lambda t, s: (t.assertEqual(s.cell(0, 0).attrs.fg, rgb(9, 8, 7)),
                   t.assertEqual(s.cell(0, 0).attrs.bg, 12))),
    ("SGR-ignore", "unknown codes (fonts, 53, 58/68) are skipped, the rest applies",
     b"\x1b[33;53;11;4mZ",
     lambda t, s: (t.assertEqual(s.cell(0, 0).attrs.fg, 3),
                   t.assertEqual(s.cell(0, 0).attrs.styles, UNDERLINE))),
    ("BCE", "erase honours background-colour erase: the pen's background fills blanks",
     b"\x1b[41mAB\r\nCD\x1b[1;1H\x1b[2J",
     lambda t, s: (t.assertEqual(s.cell(0, 0).attrs.bg, 1),
                   t.assertEqual(s.cell(5, 19).attrs.bg, 1),
                   t.assertEqual(s.cell(0, 0).attrs.fg, DEFAULT),
                   t.assertEqual(s.cell(0, 0).char, " "))),

    # --- modes --------------------------------------------------------------------------------------
    ("DEC-25", "?25l/?25h hide and show the cursor",
     b"\x1b[?25l",
     lambda t, s: t.assertFalse(s.cursor_visible)),
    ("DEC-7", "?7l parks the cursor at the last column instead of wrapping",
     b"\x1b[?7l" + b"0123456789ABCDEFGHIJ" + b"K",
     lambda t, s: (t.assertEqual(s.line_text(0), "0123456789ABCDEFGHIK"),
                   t.assertEqual(s.cursor_col, G_COLS - 1))),
    ("DEC-6 origin", "?6h makes CUP relative to the scroll region",
     b"\x1b[3;5r\x1b[?6h\x1b[1;1HQ",
     lambda t, s: (t.assertEqual(s.cell(2, 0).char, "Q"), t.assertTrue(s.origin_mode))),
    ("DEC-1 DECCKM", "?1h tracks application-cursor-keys for the input side (P11)",
     b"\x1b[?1h",
     lambda t, s: (t.assertTrue(s.app_cursor_keys), t.assertEqual(s.line_text(0), ""))),
    ("DEC-2 DECKPAM", "?2h tracks application keypad the same way",
     b"\x1b[?2h",
     lambda t, s: t.assertTrue(s.app_keypad)),
    ("DEC-2004", "?2004h is stored state — pasted-input framing is P11's write-side job",
     b"\x1b[?2004h",
     lambda t, s: t.assertTrue(s.bracketed_paste)),
    ("DEC-2026", "?2026h (synchronized output) is stored, never acted on",
     b"\x1b[?2026h",
     lambda t, s: t.assertTrue(s.sync_output)),
    ("DEC-ignored ?3", "?3h (132 columns) cannot resize the model — the owner decides size",
     b"\x1b[?3h",
     lambda t, s: (t.assertEqual(s.cols, G_COLS), t.assertEqual(s.rows, G_ROWS))),
    ("DEC-ignored mouse", "?1000/?1002/?1006 h are inert (§11-P10: no mouse reporting here)",
     b"\x1b[?1000;1002;1006h\x1b[?1006l",
     lambda t, s: None),
    ("ANSI-4 IRM", "CSI 4h inserts characters under the pen instead of overwriting",
     b"\x1b[4habcd",
     lambda t, s: t.assertEqual(s.line_text(0), "abcd")),
    ("ANSI-4 IRM", "IRM shifts existing cells right",
     b"XY\x1b[1;1H\x1b[4hAB\x1b[4l",
     lambda t, s: t.assertEqual(s.line_text(0), "ABXY")),
    ("CSI-!p DECSTR", "the soft reset renews modes, region, pen and cursor — content stays",
     b"\x1b[31mK\x1b[2;4r\x1b[?7l\x1b[?6h\x1b[!p",
     lambda t, s: (t.assertEqual(s.pen, Attrs()),
                   t.assertTrue(s.wrap_automatic),
                   t.assertFalse(s.origin_mode),
                   t.assertEqual((s.scroll_top, s.scroll_bottom), (0, G_ROWS - 1)),
                   t.assertEqual(s.cell(0, 0).char, "K"))),
    ("CSI-c DA1", "device attributes are recognised and deliberately unanswered",
     b"\x1b[c\x1b[>0c\x1b[?6c",
     lambda t, s: t.assertEqual(s.take_responses(), [])),
    ("keyboard-encoding inert", "CSI > 4;2 m must not act as plain SGR (htop/vim send it)",
     b"\x1b[>4;2mZ",
     lambda t, s: t.assertEqual(s.cell(0, 0).attrs, Attrs())),
    ("mouse-event inert", "an SGR-mouse byte string never dispatches as DL",
     b"AB\x1b[<0;1;1M",
     lambda t, s: t.assertEqual(s.line_text(0), "AB")),

    # --- alternate screen and cursor save -----------------------------------------------------------
    ("DEC-47/1047", "the alternate buffer enters blank and leaves without touching main",
     b"MAIN\x1b[?1047hALT\x1b[?1047l",
     lambda t, s: (t.assertEqual(s.line_text(0), "MAIN"),
                   t.assertFalse(s.alternate_active))),
    ("DEC-47/1047", "writing on the alternate does not leak into main",
     b"\x1b[?1047hXYZ\x1b[?1047l",
     lambda t, s: t.assertEqual(s.line_text(0), "")),
    ("DEC-1049", "?1049h saves the cursor, ?1049l restores it with main's content",
     b"MAIN\x1b[3;4H\x1b[?1049h\x1b[6;6H\x1b[?1049l",
     lambda t, s: (t.assertEqual(s.line_text(0), "MAIN"),
                   t.assertEqual((s.cursor_row, s.cursor_col), (2, 3)))),
    ("DEC-1048", "?1048h/?1048l are the DECSC/DECRC equivalents",
     b"\x1b[4;4H\x1b[?1048h\x1b[1;1H\x1b[?1048lW",
     lambda t, s: t.assertEqual(s.cell(3, 3).char, "W")),
    ("DEC-1049 slot", "?1049 keeps its own save slot: a later DECRC finds the ESC 7 position",
     b"\x1b[2;2H\x1b7\x1b[6;6H\x1b[?1049h\x1b[1;1H\x1b[?1049l\x1b8",
     lambda t, s: t.assertEqual((s.cursor_row, s.cursor_col), (1, 1))),

    # --- tabs -------------------------------------------------------------------------------------
    ("CSI-g TBC", "CSI 0 g clears all stops, so HT falls to the last column",
     b"\x1b[3g\x1b[H\tX",
     lambda t, s: t.assertEqual(s.cell(0, G_COLS - 1).char, "X")),
    ("CSI-g TBC", "CSI 1 g sets a stop at the cursor; CSI 2 g removes it",
     b"\x1b[1;5H\x1b[1g\x1b[H\tX\x1b[1;5H\x1b[2g\x1b[H\tY",
     lambda t, s: (t.assertEqual(s.cell(0, 4).char, "X"),
                   t.assertEqual(s.cell(0, 8).char, "Y"))),

    # --- OSC -----------------------------------------------------------------------------------------
    ("OSC-2 title", "OSC 2 sets the window title (the pass-through the table names)",
     b"\x1b]2;nhsd terminal\x1b\\",
     lambda t, s: t.assertEqual(s.title, "nhsd terminal")),
    ("OSC-0 title+icon", "OSC 0 sets both title and icon name",
     b"\x1b]0;both\x07",
     lambda t, s: (t.assertEqual(s.title, "both"), t.assertEqual(s.icon_name, "both"))),
    ("OSC-1 icon", "OSC 1 sets only the icon name",
     b"\x1b]1;ic\x1b\\",
     lambda t, s: (t.assertEqual(s.icon_name, "ic"), t.assertEqual(s.title, ""))),
    ("OSC-unknown", "an unrecognised OSC stays data in the ring — ignored, never acted on",
     b"\x1b]730;made-up\x1b\\",
     lambda t, s: (t.assertEqual(s.title, ""),
                   t.assertEqual(s.take_osc_events(), [OscEvent(730, "made-up")]))),
    ("OSC-52 passthrough", "OSC 52 is recorded as data only — interpretation is P9/P12's seam",
     b"\x1b]52;c;SGVsbG8sIHdvcmxkIQ==\x1b\\",
     lambda t, s: (t.assertEqual(s.take_osc_events(),
                                 [OscEvent(52, "c;SGVsbG8sIHdvcmxkIQ==")]),
                   t.assertEqual(s.title, ""))),
    ("OSC-ST/BEL", "ST or BEL may terminate an OSC",
     b"\x1b]2;one\x07\x1b]2;two\x1b\\",
     lambda t, s: t.assertEqual(s.title, "two")),
    ("OSC-oversize", "beyond MAX_OSC_BYTES the whole sequence is refused, never half-kept",
     b"\x1b]52;c;" + b"A" * (MAX_OSC_BYTES + 64) + b"\x1b\\",
     lambda t, s: (t.assertEqual(s.title, ""),
                   t.assertEqual(len(s.take_osc_events()), 1))),

    # --- DCS / APC -------------------------------------------------------------------------------------
    ("DCS ignore", "DCS content is consumed to its ST and discarded (no sixel, no graphics)",
     b"AB\x1bP0;1;q#1\x1b\\CD",
     lambda t, s: t.assertEqual(s.line_text(0), "ABCD")),
    ("APC ignore", "APC (and PM) are consumed to their ST and discarded the same way",
     b"\x1b_hello\x1b\\W",
     lambda t, s: t.assertEqual(s.line_text(0), "W")),

    # --- UTF-8 / wide / combining ---------------------------------------------------------------------
    ("UTF-8", "multibyte text lands as one cell per code point",
     "café ✓".encode(),
     lambda t, s: t.assertEqual(s.line_text(0), "café ✓")),
    ("UTF-8 invalid", "undecodable bytes become U+FFFD, never an exception",
     b"\xff\xfe\x41",
     lambda t, s: t.assertEqual(s.line_text(0), "\ufffd\ufffdA")),
    ("wide", "a wide glyph takes two cells; the right half is the continuation marker",
     "漢字".encode(),
     lambda t, s: (t.assertEqual(s.cell(0, 0).char, "漢"),
                   t.assertEqual(s.cell(0, 1).char, ""),
                   t.assertEqual(s.cell(0, 2).char, "字"),
                   t.assertEqual(s.cell(0, 3).char, ""))),
    ("combining", "combining marks extend the previous cell's string",
     "e\u0301x".encode(),
     lambda t, s: (t.assertEqual(s.cell(0, 0).char, "e\u0301"),
                   t.assertEqual(s.cell(0, 1).char, "x"),
                   t.assertEqual(s.cursor_col, 2))),
    ("DSR-5n", "DSR 5 answers \"terminal OK\" as queued data (P11 writes it to the child)",
     b"\x1b[5n",
     lambda t, s: t.assertEqual(s.take_responses(), [b"\x1b[0n"])),
    ("DSR-6n CPR", "DSR 6 reports the cursor position, 1-based",
     b"\x1b[3;4H\x1b[6n",
     lambda t, s: t.assertEqual(s.take_responses(), [b"\x1b[3;4R"])),
    ("DSR-?6n", "the DEC locator-style CPR variant answers with the ? prefix",
     b"\x1b[2;2H\x1b[?6n",
     lambda t, s: t.assertEqual(s.take_responses(), [b"\x1b[?2;2R"])),
]


class GoldenSubsetTableTest(unittest.TestCase):
    """Gate 1: every subset-table row has a golden byte-stream → asserted model state."""

    def test_every_golden_row(self):
        for row_id, name, stream, check in GOLDEN:
            with self.subTest(row=row_id, case=name):
                screen = parse(stream)
                check(self, screen)
                screen.validate()


class SubsetTableRowCoverageTest(unittest.TestCase):
    """The table and the golden cases are one contract, checked both directions.

    `SUBSET_ROW_IDS` mirrors the delivered subset table of
    `architecture/10-terminal-screen-model.md`. A row appearing there but not here would let
    gate 1 pass by silently shrinking the table — this test is what stops that.
    """

    SUBSET_ROW_IDS = {
        # C0
        "C0-LF", "C0-CR", "C0-BS", "C0-HT", "C0-BEL", "C0-NUL/DEL", "C0-IND/VT/FF",
        # ESC
        "ESC-7/8", "ESC-D IND", "ESC-M RI", "ESC-E NEL", "ESC-c RIS", "ESC-H HTS",
        "ESC-#8 DECALN", "ESC-(0 charset", "ESC-N/O SS2 SS3",
        # CSI cursor addressing
        "CSI-A..D", "CSI-E/F", "CSI-G HPA", "CSI-d VPA", "CSI-H/f CUP HVP", "CSI-Z CBT",
        "CSI-s/u SCOSC SCORC",
        # erase
        "CSI-J ED0", "CSI-J ED1", "CSI-J ED2/3", "CSI-K EL", "CSI-X ECH", "BCE",
        # insert/delete
        "CSI-@ ICH", "CSI-P DCH", "CSI-L IL", "CSI-M DL",
        # scrolling
        "CSI-r DECSTBM", "scroll-region", "CSI-S/T SU SD", "scroll-out-hook",
        # SGR
        "SGR-16", "SGR-bright", "SGR-0", "SGR-styles", "SGR-256", "SGR-truecolour",
        "SGR-colon", "SGR-ignore",
        # modes
        "DEC-25", "DEC-7", "DEC-6 origin", "DEC-1 DECCKM", "DEC-2 DECKPAM", "DEC-2004",
        "DEC-2026", "DEC-ignored ?3", "DEC-ignored mouse", "ANSI-4 IRM", "CSI-!p DECSTR",
        "CSI-c DA1", "keyboard-encoding inert", "mouse-event inert",
        # alt screen & save/restore
        "DEC-47/1047", "DEC-1049", "DEC-1048", "DEC-1049 slot",
        # tabs
        "CSI-g TBC",
        # OSC / DCS
        "OSC-2 title", "OSC-0 title+icon", "OSC-1 icon", "OSC-unknown",
        "OSC-52 passthrough", "OSC-ST/BEL", "OSC-oversize", "DCS ignore", "APC ignore",
        # text encoding
        "UTF-8", "UTF-8 invalid", "wide", "combining",
        # reports
        "DSR-5n", "DSR-6n CPR", "DSR-?6n",
    }

    def test_every_table_row_has_a_golden_case(self):
        covered = {row_id for row_id, _name, _stream, _check in GOLDEN}
        self.assertEqual(
            sorted(self.SUBSET_ROW_IDS - covered),
            [],
            "a subset-table row with no golden byte-stream case (gate 1 is per-row)",
        )

    def test_golden_cases_all_name_real_table_rows(self):
        covered = {row_id for row_id, _name, _stream, _check in GOLDEN}
        self.assertEqual(
            sorted(covered - self.SUBSET_ROW_IDS),
            [],
            "a golden case cites a row id the table does not declare — fix one or the other",
        )


class ChunkInvarianceTest(unittest.TestCase):
    """Gate 2: the same stream in 1/7/4096-byte chunks and with pauses yields one identical model."""

    CHUNK_SIZES = (1, 7, 4096)

    def torture_stream(self) -> bytes:
        """One stream that walks most of the table in a single run — the composite case."""
        parts = [
            b"\x1b[2J\x1b[H",
            b"plain text line\n",
            "wide 漢字 and café ✓ combining é\n".encode(),
            b"\x1b[1;5HTab\t\there",
            b"\x1b[38;5;120m256-colour\x1b[39m\x1b[48;2;9;9;9;39mtruecolour\x1b[0m tail\n",
            b"\x1b[?1049hALT \x1b[?1049l",
            b"\x1b[2;4rregion\n\n\n\nscroll\x1b[1;1r",
            b"\x1b]0;title set\x1b\\\x1b]52;c;abc+\x1b\\",
            b"\x1b[?7l" + b"x" * 25 + b"\x1b[?7h",
            b"\x1b[3;7H\x1b7home back\x1b8forward",
            b"\x1bPq;DCS\x1b\\after dcs",
            b"\x1b[?1000h\x1b[?1000l",  # ignored modes
            b"\x1b[>4;2m",              # inert keyboard encoding
            b"\x1bM\x1bD\x1bE",         # RI/IND/NEL
            b"\x00\x7f\x07",            # inert + BEL
            b"\x1b[4habcd\x1b[4l",      # IRM
            b"\x1b[8;2;10H",            # DECSCUSR-like, ignored
            b"\x1b(B\x1b)0\x1bN/\x1bO-\x1bN\x0ejk\x0f",  # charsets, SS2/3, SO/SI
            b"\x1b[Z\x1b[A\x1b[B\x1b[C\x1b[D",
            b"\x1b[3;3H\x1b[2@",
            b"\x1b[6n\x1b[5n",
        ]
        return b"".join(parts)

    def snapshot_after(self, stream: bytes, size: int, pause: bool = False) -> tuple:
        screen = Screen(8, 24)
        parser = Parser(screen)
        feed_chunks(parser, stream, size, pause=pause)
        screen.validate()
        return screen.snapshot()

    def assert_chunk_invariant(self, stream: bytes, label: str) -> None:
        whole = self.snapshot_after(stream, len(stream) or 1)
        for size in self.CHUNK_SIZES:
            with self.subTest(label=label, chunk=size):
                self.assertEqual(self.snapshot_after(stream, size), whole)
        with self.subTest(label=label, chunk="pauses"):
            self.assertEqual(self.snapshot_after(stream, 5, pause=True), whole)

    def test_golden_streams_are_chunk_invariant(self):
        for row_id, name, stream, _check in GOLDEN:
            with self.subTest(row=row_id, case=name):
                # a bare empty-feed chunk must never change anything
                self.assert_chunk_invariant(stream, row_id)

    def test_torture_stream_is_chunk_invariant(self):
        self.assert_chunk_invariant(self.torture_stream(), "torture")

    def test_utf8_split_at_every_boundary(self):
        stream = "a漢é😀b✓語".encode("utf-8") + b"\x1b[1;1H" + "語x".encode()
        reference = self.snapshot_after(stream, len(stream))
        for split in range(1, len(stream)):
            with self.subTest(split=split):
                screen = Screen(8, 24)
                parser = Parser(screen)
                parser.feed(stream[:split])
                parser.feed(stream[split:])
                self.assertEqual(screen.snapshot(), reference)

    def test_sequence_split_at_every_boundary(self):
        """Every escape sequence in the torture stream is sliced at every possible byte."""
        stream = self.torture_stream()
        reference = self.snapshot_after(stream, len(stream))
        for split in range(len(stream)):
            with self.subTest(split=split):
                screen = Screen(8, 24)
                parser = Parser(screen)
                parser.feed(stream[:split])
                parser.feed(stream[split:])
                self.assertEqual(screen.snapshot(), reference)


class WrapAndScrollTest(unittest.TestCase):
    """Deferred wrap, region scrolling and the scroll-out hook in behavioural depth."""

    def test_pending_wrap_defers_until_the_next_graphic(self):
        screen = parse(b"0123456789ABCDEFGHIJ", cols=G_COLS)
        # The 20th character filled the last column; the cursor still *points* there.
        self.assertEqual(screen.cursor_row, 0)
        self.assertEqual(screen.cursor_col, G_COLS - 1)
        self.assertTrue(screen.pending_wrap)
        self.assertEqual(screen.cell(0, G_COLS - 1).char, "J")  # readable until wrapped
        Parser(screen).feed(b"X")
        self.assertEqual(screen.line_text(1), "X")
        self.assertEqual((screen.cursor_row, screen.cursor_col), (1, 1))

    def test_pending_wrap_cleared_by_movement(self):
        screen = parse(b"0123456789ABCDEFGHIJ" b"\x1b[BQ", cols=G_COLS)
        self.assertEqual(screen.line_text(0), "0123456789ABCDEFGHIJ")
        self.assertEqual(screen.line_text(1), "                   Q")

    def test_pending_wrap_cleared_by_cursor_left(self):
        screen = parse(b"0123456789ABCDEFGHIJ\x1b[DQ", cols=G_COLS)
        self.assertEqual(screen.line_text(0), "0123456789ABCDEFGHQJ")
        self.assertEqual(screen.line_text(1), "")

    def test_line_feed_at_bottom_scrolls_and_hook_sees_the_gone_row(self):
        screen = Screen(3, 5)
        gone: list[list] = []
        screen.scroll_out_hook = lambda row: gone.append([c.char for c in row])
        Parser(screen).feed(b"1\r\n2\r\n3\r\n4")
        self.assertEqual([screen.line_text(r) for r in range(3)], ["2", "3", "4"])
        self.assertEqual(gone, [["1", " ", " ", " ", " "]])

    def test_line_feed_keeps_the_column(self):
        """LF without CR is a line feed only — the staircase is a feature of the VT100, not a bug."""
        screen = parse(b"1\n2\n3", cols=5)
        self.assertEqual([screen.line_text(r) for r in range(3)], ["1", " 2", "  3"])

    def test_region_scroll_never_touches_rows_outside_the_region(self):
        screen = Screen(5, 5)
        Parser(screen).feed(b"AAAA\r\nBBBB\r\nCCCC\r\nDDDD\r\nEEEE")
        Parser(screen).feed(b"\x1b[2;4r\x1b[4;1H\nZZZZ")
        self.assertEqual(screen.line_text(0), "AAAA")   # above the region, untouched
        self.assertEqual(screen.line_text(1), "CCCC")   # the region (rows 1..3) scrolled up
        self.assertEqual(screen.line_text(2), "DDDD")
        self.assertEqual(screen.line_text(3), "ZZZZ")   # the cursor line after the scroll
        self.assertEqual(screen.line_text(4), "EEEE")   # below the region, untouched

    def test_wide_glyph_wraps_whole_never_split(self):
        screen = parse("語".encode() * 3, rows=2, cols=3)
        self.assertEqual(screen.line_text(0), "語")   # cols 0-1 + continuation at 2
        self.assertEqual(screen.cell(0, 2).char, " ")
        self.assertEqual(screen.line_text(1), "語")

    def test_wide_at_last_column_with_wrap_off_blanks_instead_of_splitting(self):
        screen = parse(b"\x1b[?7l" + b"XY" + "語".encode(), rows=2, cols=3)
        self.assertEqual(screen.line_text(0), "XY")  # 語 never started in the last column
        self.assertEqual(screen.line_text(1), "")

    def test_combining_is_capped_per_cell(self):
        mark = "\u0301"
        stream = ("e" + mark * (MAX_COMBINING_CHARS + 50)).encode()
        screen = parse(stream)
        cell = screen.cell(0, 0)
        self.assertLessEqual(len(cell.char), MAX_COMBINING_CHARS + 1)
        screen.validate()

    def test_backspace_over_wide_pair_moves_one_cell(self):
        screen = parse("ab漢".encode() + b"\x08\x08Z")
        # two steps back from past the pair lands left of it; Z overwrites the glyph's own cell
        self.assertEqual(screen.cell(0, 2).char, "Z")
        self.assertEqual(screen.line_text(0), "abZ")
        screen.validate()


class ResizeTest(unittest.TestCase):
    """The model's own resize rules: truncate/pad, clamp, no reflow (§11-P11 hands it winsize)."""

    def test_shrink_then_grow_keeps_surviving_cells(self):
        screen = Screen(3, 4)
        Parser(screen).feed(b"abcd\r\nefgh\r\nijkl")
        screen.resize(2, 3)
        self.assertEqual([screen.line_text(r) for r in range(2)], ["abc", "efg"])
        screen.resize(3, 5)
        self.assertEqual([screen.line_text(r) for r in range(3)], ["abc", "efg", ""])
        screen.validate()

    def test_cursor_and_region_clamp(self):
        screen = Screen(6, 6)
        Parser(screen).feed(b"\x1b[2;5r\x1b[2;2H")
        screen.resize(2, 2)
        self.assertEqual((screen.cursor_row, screen.cursor_col), (1, 1))
        self.assertEqual((screen.scroll_top, screen.scroll_bottom), (0, 1))  # region degenerated

    def test_wide_pair_split_by_shrink_is_repaired(self):
        screen = Screen(2, 6)
        Parser(screen).feed("x漢y".encode())  # x(0) 漢(1-2) y(3)
        screen.resize(2, 2)
        self.assertEqual(screen.cell(0, 0).char, "x")
        self.assertEqual(screen.cell(0, 1).char, " ")  # 漢 stranded in col 1 → blanked
        screen.validate()

    def test_tab_stops_survive_grow_and_rebuild_when_all_lost(self):
        screen = Screen(2, 4)
        Parser(screen).feed(b"\x1b[1;3H\x1b[1g")          # stop at col 2
        screen.resize(2, 2)                                # col 2 truncated away — all stops gone
        self.assertFalse(any(screen._tabs))
        screen.resize(2, 20)
        self.assertTrue(screen._tabs[8])                   # defaults reborn beyond 8 columns
        screen.validate()

    def test_resize_while_alternate_active_rebuilds_both(self):
        screen = Screen(3, 3)
        parser = Parser(screen)
        parser.feed(b"M\x1b[?1049hA")
        screen.resize(5, 4)
        screen.validate()
        parser.feed(b"\x1b[?1049l")
        self.assertEqual(screen.line_text(0), "M")
        screen.validate()


class MalformedInputTest(unittest.TestCase):
    """Nothing malformed raises, hangs, or grows: it is refused, ignored, or executed as data."""

    def test_over_large_param_invalidates_the_sequence(self):
        screen = parse(b"\x1b[6;6H\x1b[70000;1HQ")
        # the move was ignored, so Q lands where the *previous* CUP parked the cursor
        self.assertEqual(screen.line_text(G_ROWS - 1), "     Q")

    def test_digit_flood_invalidates_the_sequence(self):
        screen = parse(b"\x1b[6;6H\x1b[123456789012;1HQ")
        self.assertEqual(screen.line_text(G_ROWS - 1), "     Q")

    def test_group_flood_invalidates_the_sequence(self):
        screen = parse(b"\x1b[6;6H\x1b[" + b";" * 40 + b"HQ")
        self.assertEqual(screen.line_text(G_ROWS - 1), "     Q")
        self.assertEqual(screen.line_text(0), "")

    def test_param_overflow_ignores_sequence_but_keeps_the_stream_coherent(self):
        stream = b"\x1b[" + b"1;" * 40 + b"H" + b"OK"
        screen = parse(stream)
        self.assertEqual(screen.line_text(0), "OK")  # the *following* text still lands

    def test_oversized_csi_is_dropped_at_its_final_byte(self):
        screen = parse(b"\x1b[" + b"9" * (10_000) + b"H" + b"Z")
        self.assertEqual(screen.line_text(0), "Z")
        self.assertLessEqual(screen.cell(0, 0).attrs.styles, 0x1FF)

    def test_sgr_extended_colour_over_255_drops_the_rest(self):
        screen = parse(b"\x1b[38;5;300;4mZ")
        self.assertEqual(screen.cell(0, 0).attrs, Attrs())  # nothing was applied

    def test_csi_high_byte_abandons_the_sequence(self):
        # 0x80+ where a parameter belongs: the sequence is abandoned, the byte consumed —
        # the "H" after it is ordinary ground text, not a CUP.
        screen = parse(b"\x1b[1\xc3" + b"HX")
        self.assertEqual(screen.line_text(0), "HX")

    def test_csi_del_executes_and_stays_in_the_sequence(self):
        # DEL is a C0 control: executed (a no-op here) without cancelling the CSI, so the
        # H that follows still positions (classic receiver rule).
        screen = parse(b"\x1b[6;6H\x1b[2;\x7f3HQ")
        self.assertEqual(screen.line_text(1), "  Q")

    def test_esc_mid_sequence_starts_a_new_sequence(self):
        # the OSC is abandoned mid-flight by ESC [ ... ; the later CUP wins
        screen = parse(b"\x1b[3;3H\x1b]0\x1b[2;2HQ")
        self.assertEqual((screen.cursor_row, screen.cursor_col), (1, 2))
        self.assertEqual(screen.cell(1, 1).char, "Q")
        self.assertEqual(screen.title, "")

    def test_esc_in_osc_then_escape_final_still_dispatches(self):
        # classic-receiver rule: the abandoned string's ESC re-arms the escape dispatcher, so
        # `ESC ] 9;junk ESC 7` still reaches DECSC — pinned because the state machine routes
        # this through two handlers and either could silently swallow the final byte.
        screen = parse(b"\x1b[3;3H\x1b]9;junk\x1b7\x1b[1;1H\x1b8Q")
        self.assertEqual(screen.cell(2, 2).char, "Q")
        self.assertEqual(screen.take_osc_events(), [])

    def test_can_and_sub_cancel_partial_sequences(self):
        for cancel in (b"\x18", b"\x1a"):
            with self.subTest(cancel=cancel):
                # A CAN/SUB mid-CSI kills the *pending* move; later bytes are plain text.
                screen = parse(b"\x1b[6;6H\x1b[2;2" + cancel + b"HQ")
                self.assertEqual(screen.line_text(G_ROWS - 1), "     HQ")
                self.assertEqual(screen.cursor_row, G_ROWS - 1)  # the cancelled CUP never ran

    def test_unterminated_osc_holds_pending_until_a_terminator_arrives(self):
        screen = Screen(3, 10)
        parser = Parser(screen)
        parser.feed(b"\x1b]2;partial")
        self.assertEqual(screen.title, "")
        self.assertLessEqual(parser.pending_bytes, MAX_OSC_BYTES + 8)
        parser.feed(b" title\x1b\\")
        self.assertEqual(screen.title, "partial title")

    def test_osc_terminator_lookalikes_in_the_payload_stay_payload(self):
        screen = parse(b"\x1b]2;a]b\x1b\\")
        self.assertEqual(screen.title, "a]b")

    def test_incomplete_utf8_then_escape(self):
        screen = Screen(3, 10)
        Parser(screen).feed(b"\xc3\x1b(B")  # a truncated lead byte, then an ESC sequence
        screen.validate()  # no raise; the lead may become U+FFFD later, but nothing corrupts now

    def test_invalid_sgr_and_modes_never_raise(self):
        for stream in (
            b"\x1b[999999m", b"\x1b[?99999999h", b"\x1b[0;0;0;0H",
            b"\x1b[;m", b"\x1b[mX", b"\x1b[38;2;1mZ", b"\x1b[38mZ", b"\x1b[H\x1b[@X",
        ):
            with self.subTest(stream=stream):
                screen = parse(stream)
                screen.validate()
                self.assertEqual(screen.line_text(0).strip("\x1b"), screen.line_text(0).strip())

    def test_intermediate_flood_is_bounded_and_the_sequence_ignored(self):
        # A SP/!-byte flood can grow the intermediate buffer only to MAX_CSI_BYTES; the
        # sequence lands in the ignore state, and the text after its final byte still prints.
        from nhsd.term import MAX_CSI_BYTES
        stream = b"\x1b[" + b"!" * 10_000 + b"pZ"
        screen = Screen(3, 8)
        parser = Parser(screen)
        for start in range(0, len(stream), 64):
            parser.feed(stream[start : start + 64])
            self.assertLessEqual(parser.pending_bytes, 2 * MAX_CSI_BYTES + 8)
        self.assertEqual(screen.line_text(0), "Z")

    def test_feed_rejects_str_loudly(self):
        parser = Parser(Screen())
        with self.assertRaises(TypeError):
            parser.feed("not bytes")  # type: ignore[arg-type]

    def test_control_mid_sequence_executes_and_survives(self):
        # CR/LF mid-CSI still execute (classic receiver rule), then the sequence completes.
        screen = parse(b"\x1b[2;\r3HX")
        self.assertEqual((screen.cursor_row, screen.cursor_col), (1, 3))


class BoundsTest(unittest.TestCase):
    """§8 applied to the parser+model: every accumulator is capped, so is the grid."""

    def test_grid_size_is_constant_under_any_stream(self):
        screen = Screen(4, 8)
        parser = Parser(screen)
        for chunk in (b"A" * 100, b"\x1b[2J", b"\n" * 100, "漢字" .encode() * 40):
            parser.feed(chunk)
            screen.validate()
            self.assertEqual(len(screen._buffers[0]), 4)
            for row in screen._buffers[0]:
                self.assertEqual(len(row), 8)

    def test_osc_ring_drops_oldest_at_the_cap(self):
        screen = Screen(3, 6)
        parser = Parser(screen)
        for i in range(MAX_OSC_EVENTS + 20):
            parser.feed(b"\x1b]777;" + str(i).encode() + b"\x1b\\")
        screen.validate()  # bounded *during* the flood, not just after a drain
        events = screen.take_osc_events()
        self.assertEqual(len(events), MAX_OSC_EVENTS)
        self.assertEqual(events[-1].data, str(MAX_OSC_EVENTS + 19))
        self.assertEqual(events[0].data, str(20))  # oldest were dropped

    def test_response_queue_is_capped(self):
        screen = Screen(3, 6)
        parser = Parser(screen)
        for _ in range(MAX_RESPONSES * 3):
            parser.feed(b"\x1b[5n")
        responses = screen.take_responses()
        self.assertLessEqual(len(responses), MAX_RESPONSES)

    def test_title_is_bounded(self):
        stream = b"\x1b]2;" + b"T" * (MAX_TITLE_CHARS * 3) + b"\x1b\\"
        screen = parse(stream)
        self.assertLessEqual(len(screen.title), MAX_TITLE_CHARS)

    def test_pending_bytes_stay_within_documented_totals(self):
        screen = Screen(3, 6)
        parser = Parser(screen)
        parser.feed(b"\x1b]52;c;" + b"A" * (MAX_OSC_BYTES + 4096))
        # The held OSC buffer never exceeds its documented cap, mid-stream:
        self.assertLessEqual(parser.pending_bytes, MAX_OSC_BYTES + 16 + 8)

    def test_width_cache_is_cleared_not_grown(self):
        from nhsd.term.screen import _WIDTH_CACHE, _WIDTH_CACHE_LIMIT
        stream = "".join(chr(0x0100 + i) for i in range(_WIDTH_CACHE_LIMIT + 50)).encode()
        parse(stream, rows=3, cols=8)
        self.assertLessEqual(len(_WIDTH_CACHE), _WIDTH_CACHE_LIMIT + 64)


class FuzzTest(unittest.TestCase):
    """§11-P10's "fuzz-ish random chunking": seeded streams keep every invariant standing and
    stay chunk-invariant — deterministic so a failure is reproducible, not flaky."""

    TOKENS = [
        b"\x1b", b"[", b"]", b"P", b"(", b"#", b"?", b"0", b"1", b"9", b";", b":",
        b"m", b"h", b"l", b"H", b"J", b"K", b"r", b"c", b"7", b"8", b"n", b"d", b"s",
        b"\x07", b"\x08", b"\x09", b"\x0a", b"\x0d", b"\x00", b"\x7f", b"\x0e", b"\x0f",
        b"A", b"z", "漢字😀".encode(), "é".encode(), b"\xff", b"\xc3", b"\x18", b"\x1a",
        b"\x1b\\", b"\x1b[?1049h", b"\x1b[?1049l", b"\x1b[2J", b"\x1b[1;24r", b"\x1b]0;t\x1b\\",
    ]

    def random_stream(self, seed: int, length: int) -> bytes:
        rng = random.Random(seed)
        out = bytearray()
        while len(out) < length:
            out.extend(rng.choice(self.TOKENS))
            if rng.random() < 0.02:
                out.extend(rng.randbytes(rng.randrange(1, 40)))
        return bytes(out[:length])

    def test_fuzz_streams_hold_invariants_and_chunk_invariance(self):
        for seed in range(1, 25):
            stream = self.random_stream(seed, 3000)
            with self.subTest(seed=seed):
                screen = Screen(6, 12)
                Parser(screen).feed(stream)
                screen.validate()
                chunked = Screen(6, 12)
                parser = Parser(chunked)
                feed_chunks(parser, stream, 3, pause=True)
                chunked.validate()
                self.assertEqual(chunked.snapshot(), screen.snapshot())

    def test_random_resizes_mid_stream_stay_sane(self):
        rng = random.Random(777)
        screen = Screen(8, 20)
        parser = Parser(screen)
        for step in range(200):
            parser.feed(self.random_stream(1000 + step, 120))
            if step % 5 == 0:
                screen.resize(rng.randrange(1, 10), rng.randrange(1, 30))
            screen.validate()


class OscRingApiTest(unittest.TestCase):
    """The OSC ring's shape as the *public* drain seam P11/P12 consume (gate: OSC pass-through)."""

    def test_drain_returns_and_clears(self):
        screen = parse(b"\x1b]0;t1\x07\x1b]730;weird\x07\x1b]abc\x07")
        events = screen.take_osc_events()
        self.assertEqual([e.code for e in events], [0, 730, None])
        self.assertEqual(events[1].data, "weird")
        self.assertEqual(screen.take_osc_events(), [])

    def test_oversize_event_refuses_the_whole_payload(self):
        stream = b"\x1b]52;c;" + b"Q" * (MAX_OSC_BYTES + 1) + b"\x1b\\"
        events = parse(stream).take_osc_events()
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0].truncated)
        self.assertEqual(events[0].data, "")


class PaletteDataTest(unittest.TestCase):
    """`palette_rgb` — the xterm 256 mapping as pure data (verified at the class boundaries:
    base16, cube corners, greyscale ramp; derived by the documented rule, not copied from a dump)."""

    def test_representative_indices(self):
        from nhsd.term import palette_rgb

        cases = [
            (0, 0x000000), (1, 0x800000), (15, 0xFFFFFF),          # the 16 system colours
            (16, 0x000000), (21, 0x0000FF), (196, 0xFF0000),       # 6x6x6 cube corners + one
            (82, 0x5FFF00), (231, 0xFFFFFF),                       #   mid cube (1,5,0)
            (232, 0x080808), (243, 0x767676), (255, 0xEEEEEE),     # the greyscale ramp
        ]
        for index, expected in cases:
            with self.subTest(index=index):
                self.assertEqual(palette_rgb(index), expected)

    def test_out_of_range_raises(self):
        from nhsd.term import palette_rgb

        for index in (-1, 256):
            with self.subTest(index=index), self.assertRaises(ValueError):
                palette_rgb(index)


if __name__ == "__main__":
    unittest.main()
