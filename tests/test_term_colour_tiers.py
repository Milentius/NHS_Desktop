"""§11 P12 gate 2 — the colour tiers, proven against a recorded real PTY stream.

The contract is §6's capability rule as P11 wired it and §11-P12 restates it for the *child*:
**truecolour passes through at the truecolour tier (no invented nearest-colouring), and degrades
correctly at 256 and 8/16.** P11 proved the rule on synthetic attrs; P12 pins it end to end on
bytes a real program put on a real pty (`tests/fixtures/term/colour-program.raw` — captured on
this box, a colour program under `TERM=xterm-256color`).

Two halves, matching how the decision is actually split in the code:

* **the model stores everything as data** (P10's contract) — the truecolour triple and the 256
  index arrive untouched; there is nothing to "get wrong" here, but this pins the input side so a
  tier bug can never be laundered into "the model approximated it".
* **the renderer (`ScreenSurface._color`) makes the tier decision** — one map, `Attrs → Style`,
  cached. At each tier:
    - TRUECOLOR: an RGB triple passes through as a truecolour `Color` (exact triplet).
    - EIGHT_BIT: an RGB triple becomes the *nearest of the 256* and travels as a palette index; a
      palette index travels as itself; **no raw-RGB style is ever produced** (the structural form
      of P6's wire rule: an index cannot emit `38;2`).
    - STANDARD (the 8/16 floor) and NONE: every colour lands on the nearest of the 16 ANSI
      colours; nothing above index 15 leaves.
* **`child_terminal` never advertises above the tier** — the child's `TERM`/`COLORTERM` claim is
  capped so a program cannot be asked for colours the host cannot show (§11-P11's table), and the
  standing P6/P7 assertion "`TERM=xterm` exposes no raw `38;2;`/`48;2;`" is carried at the two
  layers where it is decided: the child is told `xterm` (not `xterm-256color`), and the renderer
  emits an index, never a triplet, below the truecolour tier.

This is the headless half. The real-PTY colour run under both required `TERM`s lives in the pty
harness (`--p12-only`); the two share the exact same recorded stream.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from rich.color import ColorType

from nhsd.apps.terminal.surface import ScreenSurface, palette_rgb_parts
from nhsd.apps.terminal.view import child_terminal
from nhsd.services.theme import Capability
from nhsd.term import Parser, Screen, is_rgb, palette_rgb, rgb_parts
from nhsd.term.attrs import rgb
from nhsd.term import TERM as MODEL_TERM

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "term" / "colour-program.raw"


def _bare_surface(capability: Capability) -> ScreenSurface:
    """A `ScreenSurface` with only the fields `_color` reads — the pure method-level unit P11
    used; no mount, no pty, no event loop."""
    surface = ScreenSurface.__new__(ScreenSurface)
    surface.capability = capability
    surface._nearest_cache = {}
    surface._style_cache = {}
    return surface


class RecordedStreamIsDataTest(unittest.TestCase):
    """Input side: the recorded program's truecolour and 256 claims reach the model as data."""

    def setUp(self) -> None:
        self.data = FIXTURE.read_bytes()
        self.screen = Screen(30, 100)
        Parser(self.screen).feed(self.data)
        self.screen.validate()

    def _fgs(self):
        seen = []
        for r in range(self.screen.rows):
            for c in range(self.screen.cols):
                seen.append(self.screen.cell(r, c).attrs.fg)
        return seen

    def test_truecolour_arrives_tagged_not_approximated(self):
        triples = {rgb_parts(f) for f in self._fgs() if is_rgb(f)}
        # The gradient stops that are NOT on the 6x6x6 cube survive as exact RGB — if the model
        # had nearest-coloured them these values could not appear.
        self.assertIn((255, 128, 0), triples, "an off-cube truecolour stop must be stored as RGB data")
        self.assertIn((128, 0, 255), triples)
        self.assertIn((255, 0, 255), triples)

    def test_palette_indices_arrive_as_indices(self):
        indices = {f for f in self._fgs() if 16 <= f <= 255}
        self.assertTrue(indices & {196, 208, 214, 46},
                        "cube colour indices travel as the numbers the program sent")

    def test_the_base16_band_arrives_on_the_low_indices(self):
        # The `30..37` band the program painted first lands as palette indices 0..7.
        indices = {f for f in self._fgs() if 0 <= f <= 7}
        self.assertTrue(indices, "the 8-colour band is present as low palette indices")


class TruecolourTierTest(unittest.TestCase):
    """TRUECOLOR: passthrough, exact, never nearest-coloured."""

    def test_triple_passes_through_as_truecolour(self):
        surface = _bare_surface(Capability.TRUECOLOR)
        colour = surface._color(rgb(255, 128, 0))
        self.assertIs(colour.type, ColorType.TRUECOLOR)
        self.assertEqual((colour.triplet.red, colour.triplet.green, colour.triplet.blue),
                         (255, 128, 0))

    def test_every_recorded_truecolour_stop_is_exact_on_a_truecolour_host(self):
        surface = _bare_surface(Capability.TRUECOLOR)
        data = FIXTURE.read_bytes()
        screen = Screen(30, 100)
        Parser(screen).feed(data)
        for r in range(screen.rows):
            for c in range(screen.cols):
                fg = screen.cell(r, c).attrs.fg
                if is_rgb(fg):
                    colour = surface._color(fg)
                    self.assertIs(colour.type, ColorType.TRUECOLOR)
                    self.assertEqual(
                        (colour.triplet.red, colour.triplet.green, colour.triplet.blue),
                        rgb_parts(fg), "the truecolour tier must not approximate any stop")

    def test_palette_index_still_travels_as_index_at_truecolour(self):
        # Truecolour hosts get the child's own 256 choice, not a re-derivation.
        surface = _bare_surface(Capability.TRUECOLOR)
        self.assertEqual(surface._color(196).number, 196)


class EightBitTierTest(unittest.TestCase):
    """EIGHT_BIT: RGB → nearest of 256 (as an index); index → itself; never raw RGB."""

    def test_rgb_downgrades_to_a_256_index_not_a_triplet(self):
        surface = _bare_surface(Capability.EIGHT_BIT)
        colour = surface._color(rgb(255, 128, 0))
        self.assertIsNot(colour.type, ColorType.TRUECOLOR,
                         "a 256 host is answered with an index, never a raw truecolour triplet")
        self.assertLessEqual(colour.number, 255)
        self.assertGreaterEqual(colour.number, 16)

    def test_downgrade_is_the_nearest_by_squared_distance(self):
        surface = _bare_surface(Capability.EIGHT_BIT)
        for (r, g, b) in [(255, 128, 0), (12, 240, 90), (128, 0, 255), (200, 30, 40)]:
            with self.subTest(rgb=(r, g, b)):
                chosen = surface._color(rgb(r, g, b)).number
                best, best_d = None, None
                for i in range(256):
                    pr, pg, pb = palette_rgb_parts(i)
                    d = (pr - r) ** 2 + (pg - g) ** 2 + (pb - b) ** 2
                    if best_d is None or d < best_d:
                        best, best_d = i, d
                self.assertEqual(chosen, best, "the 256 downgrade is the nearest cube/grey entry")

    def test_no_recorded_truecolour_leaves_a_raw_triple_at_256(self):
        surface = _bare_surface(Capability.EIGHT_BIT)
        screen = Screen(30, 100)
        Parser(screen).feed(FIXTURE.read_bytes())
        for r in range(screen.rows):
            for c in range(screen.cols):
                fg = screen.cell(r, c).attrs.fg
                if is_rgb(fg):
                    self.assertIsNot(surface._color(fg).type, ColorType.TRUECOLOR,
                                     "P6's standing rule applied to the child: nothing raw-RGB "
                                     "on a 256 wire")

    def test_palette_index_passes_through_at_256(self):
        surface = _bare_surface(Capability.EIGHT_BIT)
        self.assertEqual(surface._color(196).number, 196)


class EightColourTierTest(unittest.TestCase):
    """STANDARD (and NONE): everything lands on the nearest of the 16 ANSI colours."""

    def test_rgb_downgrades_to_ansi(self):
        surface = _bare_surface(Capability.STANDARD)
        colour = surface._color(rgb(255, 128, 0))
        self.assertIs(colour.type, ColorType.STANDARD)
        self.assertLessEqual(colour.number, 15)

    def test_high_palette_index_downgrades_to_ansi(self):
        surface = _bare_surface(Capability.STANDARD)
        colour = surface._color(196)
        self.assertLessEqual(colour.number, 15,
                             "a 256-only index a child sent must collapse onto the 16 the floor has")

    def test_low_indices_survive_unchanged(self):
        surface = _bare_surface(Capability.STANDARD)
        for i in range(8):
            self.assertEqual(surface._color(i).number, i)
        for i in range(8, 16):
            self.assertEqual(surface._color(i).number, i)

    def test_no_recorded_colour_leaves_the_floor_above_16(self):
        surface = _bare_surface(Capability.STANDARD)
        screen = Screen(30, 100)
        Parser(screen).feed(FIXTURE.read_bytes())
        for r in range(screen.rows):
            for c in range(screen.cols):
                fg = screen.cell(r, c).attrs.fg
                if fg == -1:
                    continue
                colour = surface._color(fg)
                self.assertIsNot(colour.type, ColorType.TRUECOLOR)
                self.assertLessEqual(colour.number, 15,
                                     "the 8-colour floor answers only in the 16 ANSI colours")

    def test_mono_capability_drops_colour_keeps_style(self):
        surface = _bare_surface(Capability.NONE)
        self.assertIsNone(surface._color(rgb(10, 20, 30)))
        self.assertIsNone(surface._color(5))


class ChildClaimByTierTest(unittest.TestCase):
    """§11-P11's table as an executable contract: the child is never asked for more than the host."""

    def test_matrix(self):
        self.assertEqual(child_terminal(Capability.TRUECOLOR), (MODEL_TERM, {"COLORTERM": "truecolor"}))
        self.assertEqual(child_terminal(Capability.EIGHT_BIT), (MODEL_TERM, {}))
        self.assertEqual(child_terminal(Capability.STANDARD), ("xterm", {}))
        self.assertEqual(child_terminal(Capability.NONE), ("xterm", {}))

    def test_floor_claim_is_a_strict_subset_of_the_model(self):
        # xterm at the floor is the same family minus what cannot be shown; the model claim ceiling
        # is xterm-256color and the child is never told more than the tier can render.
        term, extra = child_terminal(Capability.STANDARD)
        self.assertEqual(term, "xterm")
        self.assertNotEqual(term, MODEL_TERM, "an 8-colour host must not advertise the 256 claim")
        self.assertNotIn("COLORTERM", extra, "the floor never advertises truecolour")

    def test_truecolour_is_the_only_tier_that_advertises_colorterm(self):
        for cap in (Capability.NONE, Capability.STANDARD, Capability.EIGHT_BIT):
            self.assertNotIn("COLORTERM", child_terminal(cap)[1], f"{cap} must not claim truecolour")


class TheTierGateDetectsAResressedRGBTest(unittest.TestCase):
    """§8's discipline: a tier gate that cannot fail is not a gate. If the 256 renderer ever
    regressed to emitting a raw triplet, the recorded fixture's truecolour band would leak a
    TRUECOLOR colour — this proves the check above actually looks."""

    def test_an_index_answer_is_distinguishable_from_a_triplet(self):
        # Build the two styles and show the assertion P12 makes is the discriminating one: the
        # colour's *type* is the contract. Below a truecolour host the answer is an index
        # (Rich's STANDARD/EIGHT_BIT), never TRUECOLOR — and a raw triplet *is* TRUECOLOR, so a
        # regression that leaked the triple through would flip the type and trip the check above.
        surface = _bare_surface(Capability.EIGHT_BIT)
        downgraded = surface._color(rgb(255, 128, 0))
        self.assertIsNot(downgraded.type, ColorType.TRUECOLOR)
        self.assertLessEqual(downgraded.number, 255)
        # The same input at the truecolour tier *is* TRUECOLOR — the check P12 asserts is exactly
        # this axis, so it cannot pass silently if the downgrade were removed.
        truecolour_surface = _bare_surface(Capability.TRUECOLOR)
        self.assertIs(truecolour_surface._color(rgb(255, 128, 0)).type, ColorType.TRUECOLOR)


if __name__ == "__main__":
    unittest.main()
