"""§11 P10 gate 3 — recorded real-program byte streams parse to a coherent, bounded screen.

The fixtures are **static captured files**, not live pty work: `vim` and `htop` were run once
under `script(1)` (util-linux, 2026-10-09, this box, `TERM=xterm-256color`, 24×80) and the raw
wire bytes were checked in — P10 touches no pty (§11-P10's own boundary; the recording harness
is a development tool, not a test dependency). The bytes now are the golden input, so every
assertion below is deterministic.

What these tests prove:

* each stream parses without an exception, in every chunking, ending on a **coherent** screen:
  `validate()` standing, cursor in bounds, region in bounds, back on the main buffer;
* the mid-stream frames are *recognisable* — the model state right before vim/htop leave the
  alternate screen holds their real UI (status line, tilde rows, meter bars), the same
  "assert on model rows, not pixels" discipline P11's gate will use;
* nothing grows: the grids keep their fixed size through repeated replays, the parser's pending
  stays under its documented cap, the OSC ring and response queue stay bounded (and here, empty
  of responses — these programs asked no DSR/CPR).
"""

from __future__ import annotations

import unittest
from pathlib import Path

from nhsd.term import MAX_OSC_BYTES, MAX_RESPONSES, Parser, Screen
from nhsd.term.screen import MAX_OSC_EVENTS

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "term"
FIXTURE_NAMES = ("vim-basic.raw", "vim-edit.raw", "htop.raw")

ROWS, COLS = 24, 80  # the size the programs were captured at


def load(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def replay(data: bytes, chunk: int | None = None) -> Screen:
    screen = Screen(ROWS, COLS)
    parser = Parser(screen)
    if chunk is None:
        parser.feed(data)
    else:
        for start in range(0, len(data), chunk):
            parser.feed(data[start : start + chunk])
            screen.validate()  # coherent at *every* boundary, not only the last
    screen.validate()
    return screen


class FixtureParseTest(unittest.TestCase):
    """Gate 3, first half: parse with no exception and end coherent and bounded."""

    def test_each_fixture_parses_whole_and_bounded(self):
        for name in FIXTURE_NAMES:
            with self.subTest(fixture=name):
                data = load(name)
                screen = replay(data)
                self.assertFalse(screen.alternate_active, f"{name} should end on the main screen")
                self.assertEqual(len(screen._buffers[0]), ROWS)
                for row in screen._buffers[0]:
                    self.assertEqual(len(row), COLS)
                self.assertTrue(0 <= screen.cursor_row < ROWS)
                self.assertTrue(0 <= screen.cursor_col < COLS)
                self.assertEqual(screen.take_responses(), [], "these streams asked nothing")

    def test_chunk_invariance_on_recorded_streams(self):
        for name in FIXTURE_NAMES:
            data = load(name)
            with self.subTest(fixture=name):
                reference = replay(data).snapshot()
                for chunk in (1, 7, 4096):
                    self.assertEqual(replay(data, chunk).snapshot(), reference, f"chunk {chunk}")
                # "with pauses": an empty feed between reads must change nothing
                screen = Screen(ROWS, COLS)
                parser = Parser(screen)
                for start in range(0, len(data), 911):
                    parser.feed(data[start : start + 911])
                    parser.feed(b"")
                self.assertEqual(screen.snapshot(), reference)

    def test_replay_does_not_grow_the_model(self):
        for name in FIXTURE_NAMES:
            with self.subTest(fixture=name):
                data = load(name)
                screen = Screen(ROWS, COLS)
                parser = Parser(screen)
                cells_before = ROWS * COLS * 2  # main grid plus one alternate, by construction
                for _ in range(30):
                    parser.feed(data)
                    parser.reset()
                    screen.validate()
                    self.assertLessEqual(parser.pending_bytes, MAX_OSC_BYTES + 32)
                    self.assertLessEqual(len(screen._osc_events), MAX_OSC_EVENTS)
                    self.assertLessEqual(len(screen._responses), MAX_RESPONSES)
                    # the grid never grows past the fixed two buffers
                    grids = [g for g in screen._buffers if g is not None]
                    total_cells = sum(len(row) for grid in grids for row in grid)
                    self.assertLessEqual(total_cells, cells_before)

    def test_pending_state_is_left_honest_after_a_partial_trailer(self):
        # Chop every fixture at every "awkward" 16th: the parser may hold a partial sequence,
        # but never more than its documented bound, and a reset always returns to ground.
        for name in FIXTURE_NAMES:
            data = load(name)
            with self.subTest(fixture=name):
                for cut in range(0, len(data), len(data) // 16 or 1):
                    screen = Screen(ROWS, COLS)
                    parser = Parser(screen)
                    parser.feed(data[:cut])
                    self.assertLessEqual(parser.pending_bytes, MAX_OSC_BYTES + 32)
                    parser.reset()
                    self.assertEqual(parser.state_name, "GROUND")
                    screen.validate()


class FixtureFrameTest(unittest.TestCase):
    """Gate 3, recognisability half: the model state at the last alternate-screen frame holds
    the program's real UI rows — the exact check style §11-P11 names ("assert on model rows")."""

    def frame_before_leaving_alt(self, name: str) -> Screen:
        data = load(name)
        marker = data.rfind(b"\x1b[?1049l")
        self.assertGreater(marker, 0, f"{name} should contain an 1049 exit")
        screen = Screen(ROWS, COLS)
        Parser(screen).feed(data[:marker])
        self.assertTrue(screen.alternate_active)
        return screen

    def test_vim_basic_frame_is_an_editor_screen(self):
        screen = self.frame_before_leaving_alt("vim-basic.raw")
        self.assertEqual(screen.line_text(0), "second line here")
        self.assertEqual(screen.line_text(1), "third line")
        self.assertIn("sample.txt", screen.line_text(ROWS - 2))
        self.assertIn("lines", screen.line_text(ROWS - 2))
        # vim parks its region 1..24 and leaves the cursor on the status line row
        self.assertEqual((screen.scroll_top, screen.scroll_bottom), (0, ROWS - 1))
        self.assertLessEqual(screen.cursor_row, ROWS - 1)

    def test_vim_edit_frame_holds_the_edited_buffer(self):
        screen = self.frame_before_leaving_alt("vim-edit.raw")
        self.assertEqual(screen.line_text(0), "line 11 of the vim session")
        self.assertIn("33 lines", screen.line_text(ROWS - 2))
        self.assertIn("written", screen.line_text(ROWS - 2))

    def test_htop_frame_holds_meter_bars(self):
        screen = self.frame_before_leaving_alt("htop.raw")
        first_meter = screen.line_text(1)
        self.assertIn("0[", first_meter)  # CPU meter 0 of 8 per-core bars
        self.assertIn("]", first_meter)
        self.assertTrue(screen.line_text(2), "htop's second meter row is painted")

    def test_vim_colour_lands_as_palette_data(self):
        # vim's tilde lines use bright blue (SGR 94) — the model must carry it as palette index 12
        screen = self.frame_before_leaving_alt("vim-basic.raw")
        row = next(r for r in range(screen.rows) if screen.cell(r, 0).char == "~")
        self.assertEqual(screen.cell(row, 0).attrs.fg, 12)
        self.assertEqual(screen.cell(row, 0).char, "~")


if __name__ == "__main__":
    unittest.main()
