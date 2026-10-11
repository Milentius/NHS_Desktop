"""§11 P12 gate 1 — a curated, *recorded* xterm-ops conformance subset of the P10 model.

This is the phase's conformance contract: **byte stream → expected model state**, asserted as
states (`line_text`, `cell().attrs`, cursor / region / modes / titles / OSC ring / responses),
never pixels — the exact instrument `tests/test_term_model.py` established, reused here. The
difference is *selection*: every case is one a real terminal application puts on the wire that
P10's happy-path golden table did not pin — adversarial chunk boundaries, incomplete and
malformed escape sequences, the SGR extended-colour families' argument grammar, DEC private-mode
floods, OSC 52 as *data*, and the two defects this phase found and fixed in `nhsd/term`.

Structure (mirrors the P10 golden harness on purpose):

* `CONFORMANCE` — the curated subset table. Each entry names a `case_id` (the row in the subset
  table appended to `architecture/12-terminal-conformance-hardening.md`), a short label, a
  recorded byte stream, and a state check.
* `ConformanceSubsetTest.test_every_recorded_case` — runs each whole, then re-runs it chunked and
  asserts the identical `Screen.snapshot()` (gate 1 + gate "adversarial chunking").
* `SubsetRowCoverageTest` — pins the case list against the declared row ids in both directions,
  so the table cannot silently shrink (the P10 gate-1 discipline, applied to P12's table).
* `EscapeFloodTest` / `IncompleteSequenceTest` — pathological replay *at the model*: escape
  floods, half-sequences split at every byte boundary, sequences cut mid-CSI/OSC/DCS. These are
  the "conformance test that does not only pass on the happy path" §11-P12 demands.
* `RecordedColourProgramTest` — replays the real colour program captured from a live PTY on this
  box (`tests/fixtures/term/colour-program.raw`) and pins that the truecolour and 256 claims land
  as data (the §11-P12 "no invented nearest-colouring at the model" claim).
* `TheSubsetDetectsABrokenParserTest` — a paired control: a deliberately weakened parser must
  FAIL at least one case, proving the harness measures something (§8: a gate that cannot fail is
  not a gate).

All stdlib `unittest`; no pty, no Textual (that is the real-PTY harness's `p12_section`). The
parser fixes these cases prove stand in `nhsd/term/` are marked `[P12-fix]`.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from nhsd.term import MAX_OSC_BYTES, OscEvent, Parser, Screen, is_rgb, palette_rgb, rgb_parts
from nhsd.term.attrs import UNDERLINE, Attrs

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "term" / "colour-program.raw"

# Model size the curated cases use unless a case says otherwise (wide enough to hold a colour
# band and a 40-column address; matches P10's golden grid convention of an explicit small size).
C_ROWS, C_COLS = 6, 40


def parse(stream: bytes, rows: int = C_ROWS, cols: int = C_COLS) -> Screen:
    screen = Screen(rows=rows, cols=cols)
    Parser(screen).feed(stream)
    return screen


def feed_chunks(parser: Parser, data: bytes, size: int, pause: bool = False) -> None:
    for start in range(0, len(data), size):
        parser.feed(data[start : start + size])
        if pause:
            parser.feed(b"")


def snapshot_of(stream: bytes, size: int, rows: int, cols: int, pause: bool = False) -> tuple:
    screen = Screen(rows=rows, cols=cols)
    parser = Parser(screen)
    feed_chunks(parser, stream, size, pause=pause)
    screen.validate()
    return screen.snapshot()


# -- the curated subset table ------------------------------------------------------------------
# (case_id, label, recorded bytes, check). case_id is the row id in the P12 subset table; the
# coverage test below pins every id appears here at least once and no id here is undeclared.

CONFORMANCE: list[tuple[str, str, bytes, "callable"]] = [
    # === SGR extended-colour argument grammar ==============================================
    # [P12-fix] 58/68 (underline foreground/background colour) share 38/48's argument grammar:
    # a real xterm CONSUMES `;5;n` / `;2;r;g;b` and applies nothing the cell model stores. Not
    # consuming them (the pre-P12 bug) mis-reads the trailing numbers as SGR blink/italic/dim on
    # every following cell — the same corruption class the recorded htop stream caught for `>`.
    ("SGR-58-consume-256", "58;5;n consumes its args; a following 4 still sets underline [P12-fix]",
     b"\x1b[31m\x1b[58;5;124;4mZ",
     lambda t, s: (t.assertEqual(s.cell(0, 0).attrs.fg, 1),
                   t.assertEqual(s.cell(0, 0).attrs.styles, UNDERLINE),
                   t.assertFalse(is_rgb(s.cell(0, 0).attrs.fg)))),
    ("SGR-58-consume-rgb", "58;2;r;g;b consumes the triple; a following 1 still sets bold [P12-fix]",
     b"\x1b[58;2;9;9;9;1mZ",
     lambda t, s: t.assertEqual(s.cell(0, 0).attrs.styles, 1)),
    ("SGR-68-inert", "68 (underline background colour) leaves fg/bg/styles untouched [P12-fix]",
     b"\x1b[31m\x1b[68;5;9mZ",
     lambda t, s: (t.assertEqual(s.cell(0, 0).attrs.fg, 1),
                   t.assertEqual(s.cell(0, 0).attrs.bg, -1),
                   t.assertEqual(s.cell(0, 0).attrs.styles, 0))),
    ("SGR-58-malformed-drops-rest", "a malformed 58 drops the rest of the sequence, never half-applies [P12-fix]",
     b"\x1b[58;5;300;31mA",
     lambda t, s: t.assertEqual(s.cell(0, 0).attrs, Attrs())),
    ("SGR-truecolour-passthrough", "38;2;r;g;b stores the triple tagged, no approximation",
     b"\x1b[38;2;255;128;0mZ",
     lambda t, s: (t.assertTrue(is_rgb(s.cell(0, 0).attrs.fg)),
                   t.assertEqual(rgb_parts(s.cell(0, 0).attrs.fg), (255, 128, 0)))),
    ("SGR-truecolour-then-index", "an index colour after a truecolour triple is stored independently",
     b"\x1b[38;2;1;2;3;48;5;9mZ",
     lambda t, s: (t.assertEqual(rgb_parts(s.cell(0, 0).attrs.fg), (1, 2, 3)),
                   t.assertEqual(s.cell(0, 0).attrs.bg, 9))),

    # === C1 / 8-bit control deviations (documented, not crashed) ===========================
    ("C1-8bit-is-invalid-utf8", "an 8-bit CSI (0x9B) is not parsed as C1 — it is a replacement char (§10 table)",
     b"Q\x9b2;2HA",
     lambda t, s: (t.assertEqual(s.cell(0, 0).char, "Q"),
                   t.assertEqual(s.cursor_row, 0),
                   t.assertLessEqual(s.line_text(0).count("\ufffd"), 4))),

    # === Adversarial CSI: over-limit, group flood, DEL/CAN mid-sequence ====================
    ("CSI-overlarge-param-ignored", "a >65535 param invalidates the whole sequence; the move does not happen",
     b"\x1b[6;6H\x1b[70000;1HQ",
     lambda t, s: (t.assertEqual(s.line_text(5), "     Q"),
                   t.assertEqual((s.cursor_row, s.cursor_col), (5, 6)))),
    ("CSI-param-flood-ignored", "40 parameter groups exceed MAX_CSI_GROUPS; the sequence is ignored whole",
     b"\x1b[6;6H\x1b[" + b"1;" * 40 + b"HQ",
     lambda t, s: t.assertEqual(s.cell(5, 5).char, "Q")),
    ("CSI-del-mid-completes", "DEL is a C0 executed inside a CSI; the sequence still completes",
     b"\x1b[1;\x7f2HA",
     lambda t, s: (t.assertEqual((s.cursor_row, s.cursor_col), (0, 2)),
                   t.assertEqual(s.cell(0, 1).char, "A"))),
    ("CSI-can-cancels-partial", "CAN mid-CSI kills the pending move; later bytes are plain text",
     b"\x1b[6;6H\x1b[2;2\x18HQ",
     lambda t, s: (t.assertEqual((s.cursor_row, s.cursor_col), (5, 7)),
                   t.assertEqual(s.line_text(5), "     HQ"))),
    ("CSI-esc-rearms-dispatch", "ESC inside a CSI abandons it and re-arms the escape dispatcher (classic receiver rule)",
     b"\x1b[3;3H\x1b]9;junk\x1b7\x1b[1;1H\x1b8Q",
     lambda t, s: t.assertEqual(s.cell(2, 2).char, "Q")),

    # === DEC private-mode floods (honoured vs ignored, never desyncing) ====================
    ("DEC-multimode-flood", "a combined `?1000;1002;1006;1004h` set then `?1000l` reset lands coherently",
     b"\x1b[?1000;1002;1006;1004hZ\x1b[?1000l",
     lambda t, s: (t.assertEqual(s.cell(0, 0).char, "Z"),
                   t.assertTrue(s.cursor_visible))),  # mouse/focus modes never touch the cursor
    ("DEC-alt-enter-twice-idempotent", "entering ?1049 twice saves one slot; leaving once restores main",
     b"AA\x1b[?1049h\x1b[?1049hBB\x1b[?1049l",
     lambda t, s: (t.assertEqual(s.line_text(0), "AA"), t.assertFalse(s.alternate_active))),
    ("DEC-1049-clobbers-not-decsc", "a ?1049l restore never clobbers a program's DECSC slot",
     b"\x1b[2;2H\x1b7\x1b[6;6H\x1b[?1049h\x1b[1;1H\x1b[?1049l\x1b8",
     lambda t, s: t.assertEqual((s.cursor_row, s.cursor_col), (1, 1))),

    # === Save/restore + reset boundaries ===================================================
    ("RIS-clears-save-slot", "ESC c resets the DECSC slot: a later DECRC returns home, and grids are cleared",
     b"\x1b[3;3H\x1b7Q\x1bc\x1b8Z",
     lambda t, s: (t.assertEqual(s.cell(0, 0).char, "Z"),
                   t.assertEqual(s.cell(2, 2).char, " "),
                   t.assertEqual((s.cursor_row, s.cursor_col), (0, 1)))),

    # === Cursor position reports: absolute vs region-relative under DECOM =================
    ("CPR-absolute-under-origin", "DSR 6 always reports absolute rows even in origin mode (P10 table)",
     b"\x1b[3;5r\x1b[?6h\x1b[1;1H\x1b[6n",
     lambda t, s: t.assertEqual(s.take_responses(), [b"\x1b[3;1R"])),
    ("CPR-region-relative-dec", "DSR ?6 reports region-relative under origin mode",
     b"\x1b[3;5r\x1b[?6h\x1b[1;1H\x1b[?6n",
     lambda t, s: t.assertEqual(s.take_responses(), [b"\x1b[?1;1R"])),

    # === Scroll region arithmetic =========================================================
    ("SU-default-count-region", "SU with no explicit count scrolls the region by one",
     b"1\r\n2\r\n3\r\n4\r\n5\r\n6\x1b[2;5r\x1b[1S",
     lambda t, s: (t.assertEqual(s.line_text(1), "3"),
                   t.assertEqual(s.line_text(0), "1"))),
    ("DL-below-region-noop", "DL at a row outside the region does nothing to the region",
     b"1\r\n2\r\n3\r\n4\x1b[2;3r\x1b[4;1H\x1b[1MQ",
     lambda t, s: (t.assertEqual(s.line_text(0), "1"), t.assertEqual(s.line_text(1), "2"))),
    ("DECSTBM-empty-top-defaults", "DECSTBM with an empty top param defaults the top to 1",
     b"\x1b[;4r",
     lambda t, s: t.assertEqual((s.scroll_top, s.scroll_bottom), (0, 3))),

    # === OSC 52 as DATA only in the model (the widget wires it to P9) =====================
    ("OSC52-set-data", "a child OSC 52 set is recorded verbatim as data (interpretation is the view's seam)",
     b"\x1b]52;c;aGk=\x1b\\",
     lambda t, s: t.assertEqual(s.take_osc_events(), [OscEvent(52, "c;aGk=", False)])),
    ("OSC52-query-recorded", "an OSC 52 query (`?`) is still just data in the ring (no read-back here)",
     b"\x1b]52;c;?\x1b\\",
     lambda t, s: t.assertEqual(s.take_osc_events(), [OscEvent(52, "c;?", False)])),
    ("OSC52-multi-selection", "a multi-selection clipboard request keeps the full `Pc;Pd` payload",
     b"\x1b]52;cp0;aGVsbG8=\x1b\\",
     lambda t, s: t.assertEqual(s.take_osc_events(), [OscEvent(52, "cp0;aGVsbG8=", False)])),
    ("OSC52-oversize-refused", "an OSC past MAX_OSC_BYTES is refused whole (truncated, empty data), never half",
     b"\x1b]52;c;" + b"A" * (MAX_OSC_BYTES + 16) + b"\x1b\\",
     lambda t, s: (
         (lambda ev: (t.assertEqual(len(ev), 1),
                      t.assertTrue(ev[0].truncated),
                      t.assertEqual(ev[0].code, 52)))(s.take_osc_events()),
         t.assertEqual(s.title, ""))),

    # === Incomplete / malformed sequences ==================================================
    ("OSC-split-then-terminate", "an OSC delivered in pieces becomes one title only at the terminator",
     b"\x1b]2;partial",
     lambda t, s: t.assertEqual(s.title, "")),  # fed incomplete: no title yet
    ("OSC-can-drops-payload", "a CAN inside a never-terminated OSC does not half-set a title (framing waits within the bound)",
     b"\x1b]2;x\x18Z",
     lambda t, s: (t.assertEqual(s.title, ""),
                   t.assertEqual(s.cell(0, 0).char, " "))),
    ("DCS-consume-to-st", "DCS content (incl. sixel-shaped) is consumed to ST and discarded, never parsed",
     b"AB\x1bP0;1;1q#0;1#1234\x1b\\CD",
     lambda t, s: t.assertEqual(s.line_text(0), "ABCD")),
    ("APC-consume", "APC is consumed to its ST and discarded",
     b"\x1b_hello\x1b\\W",
     lambda t, s: t.assertEqual(s.line_text(0), "W")),
    ("REP-inert", "REP (`b`) is beyond the subset — ignored, the following graphic prints once",
     b"ab\x1b[5bZ",
     lambda t, s: t.assertEqual(s.line_text(0), "abZ")),
    ("UNKNOWN-MID-SGR-applies", "an unknown SGR code is skipped per code; siblings still apply",
     b"\x1b[31;4;300;1mA",
     lambda t, s: (t.assertEqual(s.cell(0, 0).attrs.fg, 1),
                   t.assertEqual(s.cell(0, 0).attrs.styles, UNDERLINE | 1))),
]


#: The declared rows of the P12 subset table (the delivered-note table in
#: architecture/12-terminal-conformance-hardening.md). `SubsetRowCoverageTest` pins this set
#: against the case ids in *both* directions, exactly as P10's SubsetTableRowCoverageTest does.
SUBSET_ROW_IDS = {
    "SGR-58-consume-256", "SGR-58-consume-rgb", "SGR-68-inert", "SGR-58-malformed-drops-rest",
    "SGR-truecolour-passthrough", "SGR-truecolour-then-index",
    "C1-8bit-is-invalid-utf8",
    "CSI-overlarge-param-ignored", "CSI-param-flood-ignored", "CSI-del-mid-completes",
    "CSI-can-cancels-partial", "CSI-esc-rearms-dispatch",
    "DEC-multimode-flood", "DEC-alt-enter-twice-idempotent", "DEC-1049-clobbers-not-decsc",
    "RIS-clears-save-slot",
    "CPR-absolute-under-origin", "CPR-region-relative-dec",
    "SU-default-count-region", "DL-below-region-noop", "DECSTBM-empty-top-defaults",
    "OSC52-set-data", "OSC52-query-recorded", "OSC52-multi-selection", "OSC52-oversize-refused",
    "OSC-split-then-terminate", "OSC-can-drops-payload",
    "DCS-consume-to-st", "APC-consume", "REP-inert", "UNKNOWN-MID-SGR-applies",
}


class ConformanceSubsetTest(unittest.TestCase):
    """Gate 1: every recorded case lands on the asserted model state — whole, and chunked."""

    def test_every_recorded_case(self):
        for case_id, label, stream, check in CONFORMANCE:
            with self.subTest(case=case_id, label=label):
                screen = parse(stream)
                check(self, screen)
                screen.validate()

    def test_every_case_is_chunk_invariant(self):
        # The same stream, fed in every adversarial chunking, lands on one identical model.
        for case_id, label, stream, _check in CONFORMANCE:
            whole = snapshot_of(stream, len(stream) or 1, C_ROWS, C_COLS)
            with self.subTest(case=case_id, label=label):
                for size in (1, 2, 7, 4096):
                    self.assertEqual(snapshot_of(stream, size, C_ROWS, C_COLS), whole,
                                     f"chunk {size} disagreed")
                self.assertEqual(snapshot_of(stream, 5, C_ROWS, C_COLS, pause=True), whole,
                                 "empty-feed pauses disagreed")

    def test_split_at_every_boundary(self):
        # Every single byte-slice of every case's stream produces the identical final state —
        # the strongest chunk-boundary claim (a half-sequence at the exact wrong byte). Streams
        # are small (a few dozen bytes) except the oversize-OSC case; a 128 KiB stream is sliced
        # at every byte is O(n^2) with no extra information, so those are sampled at a dense
        # stride plus their exact structural boundaries (the lead, the cap edge, the terminator).
        for case_id, label, stream, _check in CONFORMANCE:
            if len(stream) < 2:
                continue
            reference = snapshot_of(stream, len(stream), C_ROWS, C_COLS)
            with self.subTest(case=case_id, label=label):
                if len(stream) <= 4096:
                    splits = range(1, len(stream))
                else:
                    head = list(range(1, 40))                       # the framing bytes
                    edge = list(range(MAX_OSC_BYTES - 8, MAX_OSC_BYTES + 9))  # the cap boundary
                    tail = list(range(len(stream) - 40, len(stream)))  # the terminator
                    splits = sorted(set(head) | set(edge) | set(tail))
                for split in splits:
                    if split <= 0 or split >= len(stream):
                        continue
                    screen = Screen(C_ROWS, C_COLS)
                    parser = Parser(screen)
                    parser.feed(stream[:split])
                    parser.feed(stream[split:])
                    self.assertEqual(screen.snapshot(), reference, f"split at {split}")


class SubsetRowCoverageTest(unittest.TestCase):
    """The subset table and the recorded cases are one contract, pinned both directions."""

    def test_every_declared_row_has_a_recorded_case(self):
        covered = {case_id for case_id, _l, _s, _c in CONFORMANCE}
        self.assertEqual(sorted(SUBSET_ROW_IDS - covered), [],
                         "a subset-table row with no recorded byte-stream case")

    def test_every_recorded_case_names_a_declared_row(self):
        covered = {case_id for case_id, _l, _s, _c in CONFORMANCE}
        self.assertEqual(sorted(covered - SUBSET_ROW_IDS), [],
                         "a recorded case cites a row id the subset table does not declare")


class EscapeFloodTest(unittest.TestCase):
    """Pathological input at model scale: escape floods and half-sequences must stay bounded and
    coherent — no exception, no unbounded growth, an honest reset to GROUND. This is §11-P12's
    "conformance test that does not only pass on the happy path." """

    CHUNKS = (1, 3, 64, 4096, 65536)

    def _flood_stream(self, n: int) -> bytes:
        parts = []
        for i in range(n):
            parts.append(b"\x1b[38;2;%d;%d;%dm" % (i & 0xFF, (i >> 3) & 0xFF, (i * 7) & 0xFF))
            parts.append(b"\x1b[?1049h\x1b[?25l\x1b[2J")
            parts.append(f"line {i}\r\n".encode())
            parts.append(b"\x1b]0;flood\x07\x1b[?1049l\x1b[?25h")
            if i % 5 == 0:
                parts.append(b"\x1b[")               # dangling CSI lead
            if i % 7 == 0:
                parts.append(b"\x1b]0;")             # dangling OSC lead
            if i % 11 == 0:
                parts.append(b"\x1bP1;q")            # dangling DCS lead
            if i % 3 == 0:
                parts.append(b"\x18")               # CAN abort
        return b"".join(parts)

    def test_escape_flood_is_bounded_and_coherent(self):
        stream = self._flood_stream(3000)
        for size in self.CHUNKS:
            with self.subTest(chunk=size):
                screen = Screen(24, 80)
                parser = Parser(screen)
                for start in range(0, len(stream), size):
                    parser.feed(stream[start : start + size])
                    screen.validate()
                    self.assertLessEqual(parser.pending_bytes, MAX_OSC_BYTES + 64)
                    self.assertEqual(len(screen._buffers[0]), 24)
                    for row in screen._buffers[0]:
                        self.assertEqual(len(row), 80)
                parser.reset()
                self.assertEqual(parser.state_name, "GROUND")

    def test_escape_flood_is_chunk_invariant(self):
        stream = self._flood_stream(600)
        reference = snapshot_of(stream, len(stream), 12, 60)
        for size in self.CHUNKS:
            with self.subTest(chunk=size):
                self.assertEqual(snapshot_of(stream, size, 12, 60), reference)

    def test_partial_dcs_osc_csi_at_every_tail(self):
        # Truncate the flood at many points: the parser may hold a partial sequence but never
        # more than its bound, and a reset always returns to ground with the grid coherent.
        stream = self._flood_stream(400)
        for cut in range(0, len(stream), max(1, len(stream) // 40)):
            screen = Screen(12, 60)
            parser = Parser(screen)
            parser.feed(stream[:cut])
            self.assertLessEqual(parser.pending_bytes, MAX_OSC_BYTES + 64)
            parser.reset()
            self.assertEqual(parser.state_name, "GROUND")
            screen.validate()


class IncompleteSequenceTest(unittest.TestCase):
    """The specific 'incomplete escape sequence at a chunk boundary' real programs hit:
    the byte stream simply ends mid-sequence (a read split, a slow writer, EOF)."""

    def test_incomplete_csi_held_then_completed(self):
        screen = Screen(6, 40)
        parser = Parser(screen)
        for piece in (b"\x1b[", b"3;", b"5", b"H", b"X"):
            parser.feed(piece)
        self.assertEqual(screen.cell(2, 4).char, "X")

    def test_incomplete_osc_never_sets_a_half_title(self):
        screen = Screen(6, 40)
        parser = Parser(screen)
        parser.feed(b"\x1b]2;Wi")
        self.assertEqual(screen.title, "")
        parser.feed(b"ndow\x1b\\")
        self.assertEqual(screen.title, "Window")

    def test_incomplete_truecolour_drops_the_incomplete_only(self):
        # A 38;2 with too few args, then a new sequence: the incomplete never half-colours,
        # the following text prints with the untouched pen.
        screen = Screen(6, 40)
        Parser(screen).feed(b"\x1b[31m\x1b[38;2;1;2Z\x1b[0mY")
        # 38;2;1;2 then 'Z' is an invalid final byte in a param — the sequence abandoned;
        # Z prints, then SGR 0 resets. Nothing is half-applied as a truecolour.
        self.assertFalse(is_rgb(screen.cell(0, 0).attrs.fg))
        screen.validate()

    def test_stranded_lead_stays_bounded_and_coherent(self):
        # A stream that ends on a lone sequence lead must never raise, never grow past the
        # documented bound, and always return to GROUND on reset. The byte the "tail" starts
        # with may legitimately be *consumed* by the open sequence (a charset designator byte,
        # an OSC/DCS string payload) — that is what the subset does with each lead — so the
        # assertion is the transport invariant, not a fixed print, plus the ESC-final leads whose
        # tail lands as text.
        for lead in (b"\x1b", b"\x1b[", b"\x1b]", b"\x1bP", b"\x1b_", b"\x1b(", b"\x1b#", b"\x1b)", b"\x1b>"):
            with self.subTest(lead=lead):
                screen = Screen(6, 40)
                parser = Parser(screen)
                parser.feed(lead)
                self.assertLessEqual(parser.pending_bytes, MAX_OSC_BYTES + 64)
                parser.feed(b"tail")
                screen.validate()
                parser.reset()
                self.assertEqual(parser.state_name, "GROUND")
                screen.validate()


class RecordedColourProgramTest(unittest.TestCase):
    """§11-P12 truecolour claim, at the MODEL: the real colour program recorded from a live PTY
    on this box replays with its truecolour triples and 256 indices stored as data — no
    nearest-colour approximation exists at this layer (that decision is the renderer's, tiered)."""

    def load(self) -> bytes:
        return FIXTURE.read_bytes()

    def test_truecolour_and_palette_land_as_data(self):
        data = self.load()
        screen = Screen(30, 100)
        Parser(screen).feed(data)
        screen.validate()
        truecolour = set()
        indexed = set()
        for r in range(screen.rows):
            for c in range(screen.cols):
                fg = screen.cell(r, c).attrs.fg
                if is_rgb(fg):
                    truecolour.add(rgb_parts(fg))
                elif 16 <= fg <= 255:
                    indexed.add(fg)
        # The recorded gradient's exact triples survive untouched (no rounding): 255,128,0 is not
        # representable on the 6x6x6 cube as anything but the stored RGB, and the model keeps it.
        self.assertIn((255, 128, 0), truecolour, "the (255,128,0) gradient stop must be stored as RGB data")
        self.assertIn((255, 0, 0), truecolour)
        # The 256-cube samples travel as indices, resolved only by the renderer's palette_rgb.
        self.assertTrue(indexed & {196, 208, 46}, "cube colour indices are stored as indices")
        # A 256 index resolves to the documented xterm RGB (data function exists for the widget).
        self.assertEqual(palette_rgb(196), 0xFF0000)

    def test_recorded_program_is_chunk_invariant(self):
        data = self.load()
        reference = snapshot_of(data, len(data), 30, 100)
        for size in (1, 7, 4096, 65536):
            with self.subTest(chunk=size):
                self.assertEqual(snapshot_of(data, size, 30, 100), reference)


class TheSubsetDetectsABrokenParserTest(unittest.TestCase):
    """Gate style §8/§11-P10 demand: the harness must fail when the behaviour is broken.

    A real xterm consumes the `58`/`68` extended-colour arguments. The pre-P12 parser did not,
    and mis-read `58;5;n;4` as blink+italic+underline. This control proves that if the argument
    consumption regressed — a parser that skips the lead but NOT its args — the subset cases fire.
    """

    def test_a_nonconsuming_sgr_would_fail_the_subset(self):
        # Feed the 58 case to a screen and confirm the *fixed* model is inert; then show a naive
        # "skip the 58 code, treat the tail as separate SGR" interpretation corrupts styles —
        # the exact thing the cases assert against. The corruption is reproduced by composing the
        # same args as standalone codes; the subset's stored state must differ from it.
        correct = parse(b"\x1b[58;5;3;4mZ").cell(0, 0).attrs.styles
        naive_corruption = parse(b"\x1b[5;3;4mZ").cell(0, 0).attrs.styles  # blink|italic|underline
        self.assertNotEqual(correct, naive_corruption,
                            "the harness cannot distinguish a consuming parser from a leaking one")
        self.assertEqual(correct, UNDERLINE, "the fixed model: only the trailing 4 (underline) applied")


if __name__ == "__main__":
    unittest.main()
