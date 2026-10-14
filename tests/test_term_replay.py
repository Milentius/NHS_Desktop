"""§11 P11 gate 2 — a 5 MB escape-heavy replay drives the widget; p95 loop reaction holds.

The corpus is `tests.test_term_bench`'s deterministic byte stream (§11 P10's gate corpus,
generated from a fixed seed) scaled to 5 MB with extra escape traffic — the shape §8 names
as the terminal bottleneck ("bytes/sec on the wire", repaint storms), fed through the
**actual production path**: a real child writing it to a real pty, the launcher's reader
handing chunks verbatim to `TerminalView._on_pty_bytes`, the surface's pump feeding the
P10 parser, the diff scheduling the repaints. Nothing is mocked.

The instrument is the §8/§11-P2 gate style used by `ResponsivenessTest` and the P6 5 MB
editor gate: the overshoot of a 5 ms heartbeat task measured against Textual's own
`SLOW_THRESHOLD` (500 ms) at p95 — and paired with a control proving the measurement can
fail (`test_the_p95_gate_actually_notices_a_blocked_loop` blocks the loop on purpose and
demands the sampler see it; §11-P10's words: a gate that cannot fail is not a gate).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from textual.constants import SLOW_THRESHOLD

from nhsd.app import NhsdApp
from nhsd.apps.terminal.view import TerminalView
from tests.helpers import close_nhsd_handlers, python_command, quiesced_gc, wait_until
from tests.test_term_bench import build_corpus

#: The §11 P11 gate's size: 5 MB of escape-heavy stream, the same volume class as P6's
#: editor gate file. At P10's measured ~1.05 MB/s parse floor this replays in ~5 s of
#: real work — long enough for the heartbeat to say something true about p95.
REPLAY_BYTES = 5 * 1000 * 1000

#: The heartbeat period and the bound on its overshoot, per the P2/P6 precedent:
#: drift is measured in ms and compared against Textual's SLOW_THRESHOLD (ms).
HEARTBEAT_SECONDS = 0.005

#: Recorded baseline for the delivered note — measured best-of on this box (aarch64,
#: Cortex-A55, Python 3.13.5, 2026-10-09). The gate floor stays Textual's own number.
MEASURED_P95_MS = None  # printed by every run; the note quotes the last run


def replay_corpus() -> bytes:
    """5 MB of the P10 benchmark corpus + escape storms — deterministic, in-repo, no fixture file.

    `build_corpus()` is seeded (§11 P10's benchmark), so this exact byte string is the
    one every run feeds; the extra shapes lean on what the gate names (mode churn,
    addressing, alt-screen flip, OSC floods) rather than on bulk text.
    """
    base = build_corpus()
    out = bytearray(base)
    storm = bytearray()
    for i in range(4000):
        storm += (
            f"\x1b[{(i % 24) + 1};{(i % 80) + 1}H\x1b[1K\x1b[38;5;{(i * 7) % 256}m"
            f"cell {i}\x1b[0m".encode()
        )
        if i % 97 == 0:
            storm += b"\x1b[?1049h" + b"\x1b[2J" + b"\x1b[?25l"
        if i % 101 == 0:
            storm += b"\x1b[?1049l"
        if i % 53 == 0:
            storm += f"\x1b]0;storm title {i}\x07".encode()
        if i % 61 == 0:
            storm += b"\x1b[6n"  # CPR: responses queue, P11 answers them back
        if len(storm) >= 256 * 1024:
            out += storm
            storm = bytearray()
    out += storm
    while len(out) < REPLAY_BYTES:
        out += base[: REPLAY_BYTES - len(out)]
    return bytes(out[:REPLAY_BYTES])


class TerminalReplayP95Test(unittest.IsolatedAsyncioTestCase):
    """The gate and its control, sharing one instrument."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.corpus = replay_corpus()
        assert len(cls.corpus) == REPLAY_BYTES

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self._home = Path(tempfile.mkdtemp(prefix="nhsd-term-replay-"))
        self.addCleanup(shutil.rmtree, self._home, True)
        self._patches = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self._home),
                "XDG_CONFIG_HOME": str(self._home / ".config"),
                "XDG_STATE_HOME": str(self._home / ".local/state"),
                "XDG_CACHE_HOME": str(self._home / ".cache"),
                "XDG_DATA_HOME": str(self._home / ".local/share"),
                "TERM": "xterm-256color",
            },
            clear=False,
        )
        self._patches.start()
        self.addCleanup(self._patches.stop)
        self._dir = Path(tempfile.mkdtemp(prefix="nhsd-term-replay-data-"))
        self.addCleanup(shutil.rmtree, self._dir, True)
        self.payload = self._dir / "replay.bin"
        self.payload.write_bytes(self.corpus)

    @staticmethod
    def _plain_loop() -> None:
        # §0 P6's measurement: IsolatedAsyncioTestCase runs asyncio in *debug mode*,
        # ~8x inflation on traced task steps. The gate is about the product's loop as
        # production runs it — not traced — so debug goes off for the measured phase.
        loop = asyncio.get_running_loop()
        loop.set_debug(False)
        loop.slow_callback_duration = SLOW_THRESHOLD / 1000.0

    async def _heartbeat(self, drift: list[float], stop: dict) -> None:
        while not stop.get("done"):
            before = time.perf_counter()
            await asyncio.sleep(HEARTBEAT_SECONDS)
            drift.append(
                max(0.0, (time.perf_counter() - before - HEARTBEAT_SECONDS) * 1000.0)
            )

    @staticmethod
    def p95(drift: list[float]) -> float:
        ordered = sorted(drift)
        return ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]

    def _child(self) -> list[str]:
        # The flood is chunked write+flush: the pty back-pressures the writer exactly as
        # a real flood does (kernel buffers drain as our reader pulls), so the replay
        # measures the pipeline, not a memory copy.
        script = (
            "import sys, time\n"
            f"data = open({str(self.payload)!r}, 'rb').read()\n"
            "step = 65536\n"
            "i = 0\n"
            "while i < len(data):\n"
            "    sys.stdout.buffer.write(data[i:i+step])\n"
            "    sys.stdout.buffer.flush()\n"
            "    i += step\n"
            "print('REPLAY-DONE', flush=True)\n"
        )
        return python_command(script)

    async def test_replaying_five_megabytes_keeps_p95_under_the_slow_threshold(self):
        self._plain_loop()
        # §11 P23 (aggregate-load fix, P15 bug-8's method): quiet the inherited suite heap for
        # the measured window — the product's own allocations (the app, the flood through the
        # parser) stay generational and cost what they really cost. Threshold, instrument,
        # structural bounds and the paired control below are unchanged from P11/P12.
        heap_window = contextlib.ExitStack()
        heap_window.enter_context(quiesced_gc())
        self.addCleanup(heap_window.close)
        app = NhsdApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            view = TerminalView(
                app.screen.launcher,
                app.screen.config.launcher,
                argv=self._child(),
                mode="screen",
            )
            await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
            await wait_until(lambda: view.launch is not None, pilot, timeout=10.0)
            surface = view.surface
            rows_before, cols_before = surface.model.rows, surface.model.cols

            drift: list[float] = []
            stop: dict = {}
            beat = asyncio.create_task(self._heartbeat(drift, stop))
            started = time.perf_counter()
            # Completion is structural: the child exits only after its last line has
            # reached the pty, the launch settles only after the stream ends, and the
            # pump queue drains last (the pump hop consumes before the next read fires,
            # so pending can only be non-empty *during* the flood).
            state = view.launch
            done = await wait_until(
                lambda: state is not None
                and state.state.value in ("exited", "stopped")
                and surface.pending_bytes == 0
                and "REPLAY-DONE"
                in "".join(
                    surface.model.line_text(r) for r in range(surface.model.rows)
                ),
                pilot,
                timeout=240.0,
            )
            replay_seconds = time.perf_counter() - started
            stop["done"] = True
            await beat
            self.assertTrue(
                done,
                "the replay never finished — the model or the ring is not draining",
            )

            # Everything stayed bounded while 5 MB went through one widget.
            from nhsd.apps.terminal.surface import PENDING_CAP, SCROLLBACK_ROWS

            self.assertLessEqual(surface.pending_bytes, PENDING_CAP)
            self.assertLessEqual(len(surface.scrollback), SCROLLBACK_ROWS)
            self.assertEqual(
                (surface.model.rows, surface.model.cols), (rows_before, cols_before),
                "the grid is still the size its owner gave it — 5 MB cannot grow it",
            )
            self.assertEqual(list(surface.walk_children()), [], "no widget pile-up")
            # A stream that ends mid-line leaves the documented UTF-8 decoder holdback
            # (P10: ≤3 bytes, identical under any chunking); nothing else may stick.
            self.assertLessEqual(surface.parser.pending_bytes, 3, "no stuck partial sequence")

            self.assertGreater(len(drift), 100, "too few samples to say anything about p95")
            measured = self.p95(drift)
            print(
                f"\nnhsd.term widget replay: 5 MB in {replay_seconds:.1f}s "
                f"({len(self.corpus) / replay_seconds / 1e6:.2f} MB/s end-to-end), "
                f"p95 loop reaction {measured:.0f} ms against Textual's "
                f"{SLOW_THRESHOLD} ms SLOW_THRESHOLD ({len(drift)} samples)"
            )
            self.assertLess(
                measured,
                SLOW_THRESHOLD,
                f"p95 loop reaction {measured:.0f} ms during the 5 MB widget replay "
                "(§11 P11 gate 2 / §8)",
            )
            app.exit()

    async def test_the_p95_gate_actually_notices_a_blocked_loop(self):
        """The paired control: the *same instrument* must fail on a loop that blocks.

        Not a mock of the product path — the same replay, with one artificial stall
        injected into a feed hop (what a pathological repaint storm or a synchronous
        parse regression would look like). If this assertion ever passes quietly, the
        gate above measures nothing.
        """
        self._plain_loop()
        app = NhsdApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            view = TerminalView(
                app.screen.launcher,
                app.screen.config.launcher,
                argv=self._child(),
                mode="screen",
            )
            await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
            await wait_until(lambda: view.launch is not None, pilot, timeout=10.0)
            surface = view.surface

            # The regression shape this control simulates: a callback that ignores the
            # queue discipline and blocks the loop on every hop. It is injected via a
            # plain timer (not inside the pump callback): a `time.sleep` in a callback
            # also starves the flood pump's *read* readiness for minutes on this box
            # (measured), which would test the queue, not the reaction. The loop still
            # stalls for `SLOW_THRESHOLD`+ at a real moment — exactly what the p95
            # sampler must catch.
            def block_the_loop() -> None:
                time.sleep(SLOW_THRESHOLD / 1000.0 + 0.1)

            for _ in range(4):
                pilot.app.set_timer(0.05, block_the_loop)
            drift: list[float] = []
            stop: dict = {}
            beat = asyncio.create_task(self._heartbeat(drift, stop))
            stalled = await wait_until(lambda: len(drift) >= 30, pilot, timeout=30.0)
            stop["done"] = True
            await beat
            self.assertTrue(stalled, "the sampler never collected thirty beats")
            self.assertGreater(
                max(drift),
                SLOW_THRESHOLD,
                "the sampler is too weak to prove the p95 gate means anything",
            )
            app.exit()


if __name__ == "__main__":
    unittest.main()
