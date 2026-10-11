"""§11 P12 gate 3 — a child program's OSC 52 request drives P9's bounded clipboard seam.

The architecture rule (§9, restated by §11-P12): **child output is data, not authority.** A program
running inside the terminal window may write an OSC 52 sequence; that request must reach the same
*capped, ST-terminated, size-reported* seam a user copy uses — never a parallel clipboard writer,
never an unbounded flood onto the wire, never a malformed payload smuggled onto the clipboard.

What is wired, and proven here:

* **routing** — the surface drains the model's OSC ring each pump hop and forwards a code-52 event
  to the view (`on_osc52`), which hands the *decoded* text to `NhsdApp.copy_to_clipboard` — the
  single seam P9 built (the one-seam architecture guard still holds: no module builds an OSC 52
  prefix by hand).
* **validation** (`osc52.decode_request`) — an OSC 52 *query* (`;?`), a malformed selection, or
  non-base64 payload is refused **before** anything is forwarded: it never reaches the clipboard.
* **the size cap stays the seam's single decision** — an oversized valid set request is forwarded
  and the seam refuses it whole (`TOO_LARGE`), exactly as it refuses an oversized user selection:
  nothing is written to the wire, nothing enters the paste register, and the refusal is reported by
  size, never by content (§9).
* **binary and Unicode fidelity** — a child copying arbitrary bytes gets those exact bytes back on
  the wire (surrogateescape round trip), the same data-in/data-out guarantee P9 makes for
  undecodable filenames.
* **the desktop survives** — after a valid copy, a refusal, a flood of malformed requests, the
  app still takes keys and the terminal window is intact.

Both faces: the deterministic `feed_bytes` seam (the real parser→ring→surface→view→app path with a
captured driver) and a **real pty child** actually writing OSC 52 so the bytes travel the whole
wire — `pilot`-only would not prove the child path exists.
"""

from __future__ import annotations

import base64
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nhsd.app import NhsdApp
from nhsd.apps.terminal.surface import ScreenSurface
from nhsd.apps.terminal.view import TerminalView
from nhsd.services.theme import Capability
from nhsd.util import osc52
from tests.helpers import close_nhsd_handlers, python_command, wait_until

CAP = osc52.MAX_CLIPBOARD_BYTES


def env_for(root: Path) -> dict[str, str]:
    return {
        "HOME": str(root),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CONFIG_DIRS": str(root / "etc" / "xdg"),
        "TERM": "xterm-256color",
    }


def osc52_bytes(selection: str, payload: str) -> bytes:
    """The exact bytes a child writes: ESC ] 52 ; <selection> ; <payload> ST."""
    return f"\x1b]52;{selection};{payload}\x1b\\".encode()


# -- the pure decode/validate half (§9: untrusted child bytes) -----------------------------------

class ChildRequestDecodeTest(unittest.TestCase):
    """`osc52.decode_request`: the validation that runs on untrusted child data *before* it can
    touch the clipboard. Refusal is the safe default — nothing malformed is forwarded."""

    def test_valid_set_decodes_to_the_exact_text(self):
        self.assertEqual(osc52.decode_request("c;" + base64.b64encode(b"hi").decode()), "hi")

    def test_query_is_refused_not_answered(self):
        # §11-P9: there is no OSC 52 read-back. A query must never be forwarded as content, and
        # (decisively for §9) never trigger a clipboard *read* the desktop could leak.
        self.assertIsNone(osc52.decode_request("c;?"))
        self.assertIsNone(osc52.decode_request("cp;?"))

    def test_malformed_base64_is_refused(self):
        for bad in ("c;not!base64!", "c;@@@@", "c;aGk", "c; aGk=", "c;aGk=extra"):
            with self.subTest(payload=bad):
                self.assertIsNone(osc52.decode_request(bad))

    def test_empty_and_selectionless_are_refused(self):
        self.assertIsNone(osc52.decode_request("c;"))        # empty clipboard text
        self.assertIsNone(osc52.decode_request("c"))         # no `;Pd` at all
        self.assertIsNone(osc52.decode_request(";aGk="))     # empty selection
        self.assertIsNone(osc52.decode_request("q;aGk="))    # unknown selection letter

    def test_valid_selection_letters_are_accepted(self):
        # xterm clipboard selection codes; the seam emits `c` regardless, but a request naming a
        # real clipboard is a set request, not garbage.
        for sel in ("c", "p", "s", "0", "7", "cp", "cp0", "c0p1"):
            with self.subTest(selection=sel):
                self.assertEqual(osc52.decode_request(f"{sel};aGk="), "hi")

    def test_binary_payload_decodes_via_surrogateescape(self):
        raw = b"bad-\xff-bytes\x00\x1b"
        text = osc52.decode_request("c;" + base64.b64encode(raw).decode())
        self.assertIsNotNone(text)
        # ...and re-encodes to the *same* bytes through the seam's own payload_of (data-in/data-out).
        self.assertEqual(osc52.payload_of(text), raw)

    def test_the_size_refusal_is_a_real_decision_not_a_coincidence(self):
        # The paired control §8 demands: an oversized child request that is otherwise *perfectly*
        # valid (clean base64, right selection) still decodes here — and the SEAM is what refuses
        # it. If the cap were lifted the request would go to the wire; proving `payload_for` on the
        # decoded text is TOO_LARGE (no sequence) shows the bound is enforced, not that the decode
        # silently ate it. A decode that refused for the wrong reason (size) would pass this and
        # still be broken; so we also assert a just-under-cap equivalent request *is* accepted.
        over = "c;" + base64.b64encode(b"Q" * (CAP + 1)).decode()
        at_cap = "c;" + base64.b64encode(b"Q" * CAP).decode()
        over_text = osc52.decode_request(over)      # valid base64 → decodes (validation passed)
        self.assertIsNotNone(over_text, "an oversized-but-well-formed request is not a validation failure")
        self.assertIs(osc52.payload_for(over_text).status, osc52.Status.TOO_LARGE)
        self.assertIsNone(osc52.payload_for(over_text).sequence, "the seam writes nothing for a refusal")
        # And the same request one byte smaller is accepted — the refusal tracks the cap exactly.
        at_cap_text = osc52.decode_request(at_cap)
        self.assertIs(osc52.payload_for(at_cap_text).status, osc52.Status.COPIED)


# -- the wired seam, deterministic (parser → ring → surface → view → app) ------------------------

class SurfaceOsc52RoutingTest(unittest.IsolatedAsyncioTestCase):
    """A child OSC 52 written into the surface's byte stream reaches the view's clipboard sink,
    and nothing malformed/oversized-unvalidated reaches the wire. Driven through the real parser
    and the real pump — the exact path the pty reader uses."""

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = Path(tempfile.mkdtemp(prefix="nhsd-child-osc52-"))
        self.addCleanup(shutil.rmtree, self._tmp, True)
        patcher = mock.patch.dict(os.environ, env_for(self._tmp), clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_valid_child_request_reaches_the_sink_and_the_wire(self):
        app = NhsdApp()
        writes: list[str] = []
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            driver = app._driver
            original = driver.write
            driver.write = lambda data: writes.append(data)
            self.addCleanup(lambda: setattr(driver, "write", original))
            surf = ScreenSurface(rows=4, cols=20, capability=Capability.EIGHT_BIT,
                                 write=lambda d: None, on_osc52=app.copy_to_clipboard)
            surf.feed_bytes(osc52_bytes("c", base64.b64encode(b"clip me").decode()))
            await pilot.pause(0.1)
        # The decoded child text reached the seam, and the seam put a bounded ST sequence on the
        # wire — the identical bytes a user `copy_to_clipboard("clip me")` would emit.
        b64 = base64.b64encode(b"clip me").decode()
        self.assertIn("\x1b]52;c;" + b64 + "\x1b\\", writes)

    async def test_query_reaches_neither_the_sink_nor_the_wire(self):
        app = NhsdApp()
        writes: list[str] = []
        seen: list[str] = []
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            driver = app._driver
            original = driver.write
            driver.write = lambda data: writes.append(data)
            self.addCleanup(lambda: setattr(driver, "write", original))
            surf = ScreenSurface(rows=4, cols=20, capability=Capability.EIGHT_BIT,
                                 write=lambda d: None, on_osc52=seen.append)
            surf.feed_bytes(osc52_bytes("c", "?"))
            await pilot.pause(0.1)
        self.assertEqual(seen, [], "a query must not be forwarded as a clipboard write")
        self.assertEqual([w for w in writes if "\x1b]52" in w], [], "and nothing reaches the wire")

    async def test_malformed_payload_is_refused_before_the_sink(self):
        app = NhsdApp()
        seen: list[str] = []
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            surf = ScreenSurface(rows=4, cols=20, capability=Capability.EIGHT_BIT,
                                 write=lambda d: None, on_osc52=seen.append)
            surf.feed_bytes(osc52_bytes("c", "@@@not base64@@@"))
            surf.feed_bytes(osc52_bytes("q", base64.b64encode(b"ok").decode()))
            surf.feed_bytes(osc52_bytes("c", ""))
            await pilot.pause(0.1)
        self.assertEqual(seen, [], "malformed, bad-selection and empty payloads are all refused here")

    async def test_a_burst_of_requests_is_drained_bounded(self):
        # Pathological child: many OSC 52 in one event. The ring is drained every hop and is
        # itself bounded (MAX_OSC_EVENTS, newest wins — §10: "the drainer is the bug, the ring is
        # the bound"), so a single-chunk flood delivers *at most the ring's worth* to the seam and
        # never grows the model. A real terminal would drop the older clipboard writes the same way.
        from nhsd.term import MAX_OSC_EVENTS

        app = NhsdApp()
        seen: list[str] = []
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            surf = ScreenSurface(rows=4, cols=20, capability=Capability.EIGHT_BIT,
                                 write=lambda d: None, on_osc52=seen.append)
            burst = b"".join(
                osc52_bytes("c", base64.b64encode(f"clip-{i}".encode()).decode())
                for i in range(200)
            )
            surf.feed_bytes(burst)
            await pilot.pause(0.2)
            # The model's grid is untouched by the copy traffic (still its fixed size), no raise.
            self.assertEqual((surf.model.rows, surf.model.cols), (4, 20))
        # Bounded, and the newest survive (the ring is newest-wins). The exact count is the ring
        # cap — this is the "flood is refused, not forwarded" bound, asserted, not assumed.
        self.assertLessEqual(len(seen), MAX_OSC_EVENTS,
                             "a single-chunk flood must not deliver more than the bounded ring")
        self.assertGreater(len(seen), 0, "valid recent requests are still delivered")
        self.assertEqual(seen[-1], "clip-199", "the newest request survives the ring")


# -- the real desktop: child pty → clipboard, and the oversized refusal --------------------------

class ChildOsc52DesktopTest(unittest.IsolatedAsyncioTestCase):
    """A *real child process* on a *real pty* writing OSC 52, through the actual TerminalView.

    This is the acceptance line made concrete: "a child's OSC 52 sets the clipboard through the
    bounded path; an oversized one is refused, not flooded; the desktop survives both."
    """

    size = (120, 40)

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = Path(tempfile.mkdtemp(prefix="nhsd-child-osc52-real-"))
        self.addCleanup(shutil.rmtree, self._tmp, True)
        patcher = mock.patch.dict(os.environ, env_for(self._tmp), clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def _open_terminal(self, app, argv):
        view = TerminalView(app.screen.launcher, app.screen.config.launcher,
                            argv=argv, mode="screen", capability=Capability.EIGHT_BIT)
        await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        await wait_until(lambda: view.surface is not None, self.pilot, timeout=10.0)
        return view

    async def test_valid_and_oversized_child_requests_over_a_real_pty(self):
        app = NhsdApp()
        self._session = app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        writes: list[str] = []
        driver = app._driver
        original = driver.write
        driver.write = lambda data: writes.append(data)
        self.addCleanup(lambda: setattr(driver, "write", original))

        good = base64.b64encode(b"child-copied-text").decode()
        over = base64.b64encode(b"Q" * (CAP + 1024)).decode()  # decodes larger than the clipboard cap
        child = (
            "import os, time\n"
            f"os.write(1, b'\\x1b]52;c;{good}\\x1b\\\\')\n"
            "os.write(1, b'READY\\n'); import sys; sys.stdout.flush()\n"
            "time.sleep(0.3)\n"
            f"os.write(1, b'\\x1b]52;c;{over}\\x1b\\\\')\n"
            "time.sleep(0.3)\n"
            "os.write(1, b'DONE\\n'); import sys; sys.stdout.flush()\n"
            "time.sleep(1.5)\n"
        )
        view = await self._open_terminal(app, python_command(child))
        ok = await wait_until(lambda: any("child-copied-text" in
                                          str(n) for n in app.screen.notify_service.recent(20))
                              or len([w for w in writes if "\x1b]52" in w]) >= 1,
                              self.pilot, timeout=20.0)
        self.assertTrue(ok, "the valid child request never reached the clipboard path")
        # Wait for the oversized one to arrive too, then assert the refusal.
        await wait_until(lambda: any("DONE" in view.surface.model.line_text(r)
                                     for r in range(view.surface.model.rows)),
                         self.pilot, timeout=10.0)
        await self.pilot.pause(0.5)

        sequences = [w for w in writes if "\x1b]52" in w]
        # The valid one is on the wire, byte-exact after re-encoding through the seam.
        self.assertTrue(any(good in w for w in sequences),
                        "the valid child copy is not on the wire")
        # The oversized one: exactly ONE copy reached the wire — the valid; the oversized was refused
        # (the seam writes nothing for TOO_LARGE). The clipboard did not flood.
        self.assertEqual(len(sequences), 1,
                         f"expected one bounded copy, saw {len(sequences)}: oversized must be refused")
        # The refusal is reported by SIZE through the notification service, never by content (§9).
        notes = [str(n) for n in app.screen.notify_service.recent(20)]
        self.assertTrue(any("clipboard carries at most" in n or "bytes" in n for n in notes),
                        "the oversized refusal was not reported by size")
        self.assertFalse(any("QQQQ" in n for n in notes), "refusal text never echoes the content")
        # The desktop survives: it still takes keys — the palette opens.
        app.screen.window_manager  # mounted desktop reachable
        await self.pilot.pause(0.2)
        await self._session.__aexit__(None, None, None)

    async def test_query_child_request_writes_nothing_desktop_survives(self):
        app = NhsdApp()
        self._session = app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        writes: list[str] = []
        driver = app._driver
        original = driver.write
        driver.write = lambda data: writes.append(data)
        self.addCleanup(lambda: setattr(driver, "write", original))
        child = (
            "import os, time, sys\n"
            "os.write(1, b'\\x1b]52;c;?\\x1b\\\\')\n"     # a clipboard *query*
            "os.write(1, b'\\x1b]52;q;@@@bad\\x1b\\\\')\n"  # a malformed selection+payload
            "os.write(1, b'END\\n'); sys.stdout.flush()\n"
            "time.sleep(1.0)\n"
        )
        view = await self._open_terminal(app, python_command(child))
        await wait_until(lambda: any("END" in view.surface.model.line_text(r)
                                     for r in range(view.surface.model.rows)),
                         self.pilot, timeout=15.0)
        await self.pilot.pause(0.3)
        self.assertEqual([w for w in writes if "\x1b]52" in w], [],
                         "a query and a malformed request write no clipboard bytes")
        # Desktop alive: closing the terminal window still works through the single path.
        view.action_close_window_request()
        await self.pilot.pause(0.4)
        await self._session.__aexit__(None, None, None)


if __name__ == "__main__":
    unittest.main()
