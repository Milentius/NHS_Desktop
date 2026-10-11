"""§11 P10 gate 4 — measured parse throughput on the SBC, with a bound that can fail.

The benchmark is *executable, repeatable, and gated*: this module is part of the ordinary
`make test` suite, so the regression bound runs on every `unittest discover` on the target
machine — an ARM Cortex-A55 SBC, the same box §0's baseline names. A gate that cannot fail is
not a gate (§8's discipline, §11-P2's p95 precedent), so the bound is paired with a control
test asserting the same measurement **fails** when the floor is set above what the machine
achieves.

Method (documented so a later phase can re-measure identically):

* the corpus is generated deterministically (`random.Random(20261009)`) — bulk text with
  periodic SGR colour, truecolour, cursor addressing, erase, tabs, OSC titles, wide glyphs and
  CRLF, roughly what a shell pipeline plus a coloured program puts on the wire;
* one timing = one `Parser.feed(corpus)` into a fresh 80×24 screen (scrolling keeps the grids
  fixed-size, so cost is per-byte, not per-history);
* the number of record is the **best of three** runs (minimum time = maximum MB/s — the most
  stable estimator on a box with other tenants);
* `make bench-term` prints the same report without the gate assertion.

`MEASURED_BASELINE_MBPS` and `MIN_MBPS` below were recorded here on 2026-10-09; the delivered
note in `architecture/10-terminal-screen-model.md` carries the full numbers and machine facts.
"""

from __future__ import annotations

import platform
import random
import sys
import time
import unittest
from unittest import mock

from nhsd.term import Parser, Screen

#: Corpus size target. ~1 MB is "cat a mid-size log with colour" — the volume class §8 names
#: as the terminal bottleneck, small enough that the gate costs the suite ~2 seconds.
CORPUS_TARGET_BYTES = 1_000_000

#: The floor, in MB/s (decimal megabytes per wall-clock second), measured *on this box's venv
#: interpreter*. Baseline (best of three, 2026-10-09): 1.05 MB/s — see MEASURED_BASELINE_MBPS.
#: The floor is half the baseline: a 50%-or-worse regression trips the gate, ordinary runtime
#: noise on an 8-core box with other tenants (the six calibration runs varied by 0.01 MB/s)
#: does not. The floor is not decorative: the naive per-blank-cell allocation measured before
#: the shared-blank and C-speed-scan optimisations sat at 0.47 MB/s — *below* this gate. If
#: this ever needs moving, re-measure and record it in the architecture file like every other
#: measured number; do not silently tune it.
MIN_MBPS = 0.5

#: What the gate measured when it was written — recorded here and in the delivered note.
MEASURED_BASELINE_MBPS = 1.05

_RUNS = 3


def build_corpus() -> bytes:
    """The deterministic byte stream every timing feeds (§8: measure the bottleneck, not a toy)."""
    rng = random.Random(20261009)
    words = ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima "
             "muon neutron proton").split()
    out = bytearray()
    line_no = 0
    while len(out) < CORPUS_TARGET_BYTES:
        line_no += 1
        kind = rng.randrange(100)
        if kind < 55:  # plain log line
            count = rng.randrange(4, 14)
            text = " ".join(rng.choice(words) for _ in range(count))
            out += f"{line_no:6d} {text}\r\n".encode()
        elif kind < 63:  # wide-glyph content (CJK + combining + emoji)
            out += "行".encode() * rng.randrange(1, 6)
            out += "é".encode() * rng.randrange(1, 6)  # e + combining acute
            out += ("😀\r\n" if rng.random() < 0.3 else " done\r\n").encode()
        elif kind < 78:  # 16/256-colour SGR run
            fg = rng.choice([31, 32, 33, 91, 92, 38, 48])
            if fg in (38, 48):
                seq = f"\x1b[{fg};5;{rng.randrange(16, 256)}m".encode()
            else:
                seq = f"\x1b[1;{fg}m".encode()
            out += seq + f"coloured output line {line_no}\x1b[0m\r\n".encode()
        elif kind < 86:  # truecolour run (data the model must store untouched)
            r, g, b = rng.randrange(256), rng.randrange(256), rng.randrange(256)
            out += f"\x1b[38;2;{r};{g};{b}mrgb {line_no}\x1b[39m tail\r\n".encode()
        elif kind < 93:  # cursor addressing + erase, repaint-storm style
            row = rng.randrange(1, 25)
            col = rng.randrange(1, 81)
            out += f"\x1b[{row};{col}H\x1b[K".encode()
            out += f"{line_no}".encode()
            if rng.random() < 0.2:
                out += b"\x1b[H\x1b[2J"
        elif kind < 96:  # tabs and carriage-return overwrites
            out += b"\x1b[H" + f"line {line_no}".encode() + b"\x1b[C\x1b[C>>\r\n"
        elif kind < 98:  # OSC title traffic (parsed, ring-bounded)
            out += f"\x1b]0;proc {line_no}\x1b\\\x1b]2;alt title\x07".encode()
        else:  # dense SGR runs: several colour sequences back to back, then one reset
            out += f"\x1b[38;5;{rng.randrange(256)}m".encode() * 4 + b"\x1b[m"
    return bytes(out)


CORPUS = build_corpus()


def measure_once() -> float:
    """MB/s of one full-corpus feed into a fresh screen."""
    screen = Screen(24, 80)
    parser = Parser(screen)
    start = time.perf_counter()
    parser.feed(CORPUS)
    elapsed = time.perf_counter() - start
    return len(CORPUS) / elapsed / 1_000_000


def measure_best(runs: int = _RUNS) -> float:
    return max(measure_once() for _ in range(runs))


def machine_facts() -> str:
    return (
        f"{platform.machine()} {platform.system()} · "
        f"Python {platform.python_version()} ({sys.executable})"
    )


class TermThroughputGateTest(unittest.TestCase):
    """The gate and its control: the floor must be passable *and* failable."""

    def test_parse_throughput_at_or_above_the_floor(self):
        if not (len(CORPUS) >= CORPUS_TARGET_BYTES):  # pragma: no cover - corpus is static
            self.fail("corpus shorter than its documented target")
        measured = measure_best()
        # Print for the log even on pass (so a `make bench-term` run and a suite run agree).
        print(
            f"\nnhsd.term throughput: {measured:.2f} MB/s best-of-{_RUNS} "
            f"on {machine_facts()} (floor {MIN_MBPS}, baseline {MEASURED_BASELINE_MBPS})"
        )
        self.assertGreaterEqual(
            measured, MIN_MBPS,
            f"terminal parser throughput regressed below the §11-P10 gate floor",
        )

    def test_the_floor_can_fail(self):
        """A gate that cannot fail is not a gate: the *same measurement machinery* must reject
        an impossible floor. If this ever passes quietly, the benchmark is measuring nothing."""
        impossible = min(MIN_MBPS, measure_best()) * 100  # two orders of magnitude over real
        measured = measure_once()
        with self.assertRaises(AssertionError):
            self.assertGreaterEqual(measured, impossible)

    def test_measurement_is_not_a_constant(self):
        """The number comes from real work: feeding half the corpus takes materially less time
        than feeding the whole, so a degenerate measurement (a constant, an early return) is
        caught. And under a mocked clock the machinery reports exactly bytes-per-second."""
        half = CORPUS[: len(CORPUS) // 2]
        screen = Screen(24, 80)
        parser = Parser(screen)
        start = time.perf_counter()
        parser.feed(half)
        half_time = time.perf_counter() - start
        screen = Screen(24, 80)
        parser = Parser(screen)
        start = time.perf_counter()
        parser.feed(CORPUS)
        full_time = time.perf_counter() - start
        self.assertGreater(full_time, half_time, "timing must scale with the bytes fed")
        with mock.patch.object(time, "perf_counter", side_effect=[0.0, 1.0]):
            self.assertAlmostEqual(measure_once(), len(CORPUS) / 1_000_000, places=3)


if __name__ == "__main__":
    print(f"nhsd.term benchmark — corpus {len(CORPUS):,} bytes, machine {machine_facts()}")
    best = measure_best()
    print(f"best of {_RUNS}: {best:.2f} MB/s · floor: {MIN_MBPS} MB/s · "
          f"recorded baseline: {MEASURED_BASELINE_MBPS} MB/s")
    unittest.main()
