"""§11 P11 — the screen surface: parser-fed render tests, keys, tiers, scrollback.

All headless (`run_test`), all stdlib `unittest`. Every byte the model sees enters through
the same door the pty reader uses (`ScreenSurface.feed_bytes` / the view's sink), so a green
suite here means the render path is exercised end to end — except for the wire claims,
which belong to the real-pty harness (`pilot.press` is not evidence of a working key —
§7's lesson, restated by §11 P11). The harness carries the matching numbered checks.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import asyncio

from nhsd.app import NhsdApp

ESC = b"\x1b"
from nhsd.apps.terminal.surface import (
    FEED_SLICE,
    PENDING_CAP,
    SCROLLBACK_ROWS,
    ScreenSurface,
    encode_key,
)
from nhsd.apps.terminal.view import TerminalView, child_terminal, shell_argv
from nhsd.services.theme import Capability
from nhsd.settings import Config, default_config
from nhsd.wm.window import WindowLayer
from nhsd.term import Parser, Screen
from textual.widget import Widget
from tests.helpers import close_nhsd_handlers, python_command, wait_until


class SurfaceHost(NhsdApp):
    """The real desktop with one terminal window opened directly (argv injected) — the
    harness `TerminalWindowTest` uses the same door (`window_manager.open`)."""

    async def open_terminal(self, pilot, argv, **kwargs) -> TerminalView:
        view = TerminalView(self.screen.launcher, self.screen.config.launcher, argv=argv, **kwargs)
        await self.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        await wait_until(lambda: view.launch is not None, pilot, timeout=8.0)
        return view


def _env(home: Path) -> dict:
    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_STATE_HOME": str(home / ".local/state"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_DATA_HOME": str(home / ".local/share"),
        "TERM": "xterm-256color",
    }


class RecordingParser(Parser):
    """Same parser, with the chunks it actually received kept for assertions."""

    def __init__(self, screen) -> None:
        super().__init__(screen)
        self.chunks: list[bytes] = []

    def feed(self, data: bytes) -> None:
        self.chunks.append(bytes(data))
        super().feed(data)

class RenderPathTest(unittest.IsolatedAsyncioTestCase):
    """Rows are cells, one widget paints them, and the model's facts survive to the strip."""

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self._home = Path(tempfile.mkdtemp(prefix="nhsd-term-widget-"))
        self.addCleanup(shutil.rmtree, self._home, True)
        self._patches = mock.patch.dict(os.environ, _env(self._home), clear=False)
        self._patches.start()
        self.addCleanup(self._patches.stop)

    async def _surface(self, app=None, argv=None):
        app = app or NhsdApp()
        context = app.run_test(size=(120, 40))
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_quiet_close, context)
        await pilot.pause()
        view = TerminalView(
            app.screen.launcher,
            app.screen.config.launcher,
            argv=argv or python_command("import time\ntime.sleep(60)"),
            mode="screen",
            capability=Capability.EIGHT_BIT,
        )
        await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        await wait_until(lambda: view.surface is not None, pilot, timeout=8.0)
        surface = view.surface
        surface.parser = RecordingParser(surface.model)  # record every chunk the pump feeds
        # The window's own layout drives geometry (the default 48×12 → a 46×7 grid);
        # settle it before asserting so no resize races the golden rows.
        await wait_until(lambda: (surface.model.rows, surface.model.cols) == (7, 46), pilot,
                         timeout=8.0)
        await pilot.pause(0.2)
        return app, pilot, view, surface


    async def test_feed_reaches_the_parser_unchanged(self):
        # The bytes the model receives are the bytes the child sent — verbatim, unscrubbed
        # (P10's contract for P11: `parser.feed(bytes)` from the pty reader).
        _, pilot, view, surface = await self._surface()
        payload = b"READY" + ESC + b"[31mR" + ESC + b"[0m\r\n"
        seen: list[bytes] = []
        real_feed = surface.parser.feed
        surface.parser.feed = lambda data: (seen.append(bytes(data)), real_feed(data))[1]
        view._on_pty_bytes(payload)
        await pilot.pause(0.2)
        self.assertIn(payload, seen, "chunks arrive at the parser whole")
        self.assertEqual(b"".join(seen), payload, "nothing is scrubbed, split, or added")

    async def test_one_widget_no_per_cell_children(self):
        # §8/§11 P11: rows are cells — the surface has no widget children at all.
        _, pilot, _, surface = await self._surface()
        self.assertEqual(list(surface.walk_children()), [], "per-cell widgets are forbidden")

    async def test_parser_rows_render_as_styled_strips(self):
        _, pilot, _, surface = await self._surface()
        surface.feed_bytes(b"\x1b[1;31mRED\x1b[0m plain\x1b[38;5;196mC256\x1b[m\r\n")
        await pilot.pause(0.2)
        strip = surface.render_line(0)
        self.assertIn("RED", strip.text)
        self.assertIn("C256", strip.text)
        segments = [seg for seg in strip._segments if seg.text and seg.text.strip()]
        red = next(seg for seg in segments if seg.text.startswith("RED"))
        self.assertTrue(red.style.bold, "bold survives to the strip")
        self.assertEqual(red.style.color.number, 1, "SGR red stays ANSI red (1), not a triplet")
        # Palette 196 is a *system* colour on a 256 host: the index travels untouched.
        c256 = next(seg for seg in segments if "C256" in seg.text)
        self.assertEqual(c256.style.color.number, 196)

    async def test_diff_before_signal_unchanged_bytes_never_refresh(self):
        # The diff's promise: bytes that change NOTHING wake no repaint. (A re-fed
        # line legitimately moves the cursor — the model changed, so the diff must
        # fire; that half is asserted too, below.)
        app, pilot, view, surface = await self._surface()
        surface.feed_bytes(b"hello\r\n")
        await pilot.pause(0.5)          # first paint + its settle
        calls: list[int] = []
        real_refresh = surface.refresh

        def counting_refresh(*args, **kwargs):
            calls.append(1)
            return real_refresh(*args, **kwargs)

        surface.refresh = counting_refresh  # type: ignore[method-assign]
        try:
            await pilot.pause(0.4)          # let the resize/settle repaints drain
            calls.clear()
            # no-ops at the current state: re-set visible mode, park the cursor
            surface.feed_bytes(b"\x1b[?25h\x1b[?25h\x1b[2;1H")
            await pilot.pause(0.4)
            self.assertEqual(calls, [], "unchanged output must not repaint")
            surface.feed_bytes(b"\x1b[H CHANGED")   # now the grid moves
            await pilot.pause(0.4)
            self.assertGreaterEqual(len(calls), 1, "changed output must repaint exactly when so")
            before = len(calls)
            surface.feed_bytes(b"")                  # empty chunk: nothing to do
            await pilot.pause(0.4)
            self.assertEqual(len(calls), before)
        finally:
            del surface.refresh  # type: ignore[misc]

    async def test_cursor_and_focus_paint_rules(self):
        # `?25` honoured; cursor only on the live, focused view; reverse rendition.
        _, pilot, _, surface = await self._surface()
        surface.focus()
        await pilot.pause(0.05)
        surface.feed_bytes(b"AB")
        await pilot.pause(0.1)
        strip = surface.render_line(0)
        surface.feed_bytes(b"\x1b[?25l")
        await pilot.pause(0.1)
        hidden = surface.render_line(0)
        shown = strip.text
        self.assertIn("AB", shown)
        self.assertIn("AB", hidden.text)
        # with the cursor on, the cell under it carries the reverse style:
        surface.feed_bytes(b"\x1b[?25h")
        await pilot.pause(0.1)
        on = surface.render_line(0)
        segs = [s for s in on._segments if s.style is not None and s.style.reverse]
        self.assertTrue(segs, "the cursor cell is painted reversed while focused")
        surface.blur()
        await pilot.pause(0.1)
        off = surface.render_line(0)
        segs_off = [s for s in off._segments if s.style is not None and s.style.reverse]
        self.assertEqual(segs_off, [], "unfocused surfaces do not paint a cursor")

    async def test_line_wrap_and_modes_survive(self):
        _, pilot, _, surface = await self._surface()
        width = surface.model.cols
        surface.feed_bytes(b"X" * width)  # exactly the model's width
        await pilot.pause(0.15)
        self.assertEqual(surface.model.line_text(0).strip(), "X" * width)
        # Deferred wrap: the last column written leaves the wrap pending, not yet taken
        # (chunk-invariance is P10's contract; P11 must not eat it with per-chunk moves).
        self.assertFalse(surface.model.line_text(1).strip(), "the wrap waits for the next graphic")
        surface.feed_bytes(b"tail")  # this one takes the wrap and lands on line 1
        await pilot.pause(0.15)
        self.assertEqual(surface.model.line_text(1)[:4], "tail")
        self.assertIn("tail", surface.render_line(1).text)

    async def test_alternate_screen_renders_the_alt_grid_only(self):
        # vim/htop live here: the strip must follow the *active* buffer, and main-screen
        # content must return untouched on exit.
        _, pilot, _, surface = await self._surface()
        surface.feed_bytes(b"MAIN\r\n")
        await pilot.pause(0.1)
        self.assertIn("MAIN", surface.render_line(0).text)
        surface.feed_bytes(b"\x1b[?1049hALTSCREEN\r\n")
        await pilot.pause(0.2)

        def grid_rows():
            # the rendered *grid* — what _repaint_step captured — not one strip
            snapshot, alternate = surface._shown[0], surface._shown[1]
            grid = snapshot[3] if alternate else snapshot[2]
            return ["".join(c.char for c in row).rstrip() for row in grid]

        self.assertTrue(surface.model.alternate_active)
        joined = "|".join(grid_rows())
        self.assertIn("ALTSCREEN", joined)
        self.assertNotIn("MAIN", joined)
        surface.feed_bytes(b"\x1b[?1049l")
        await pilot.pause(0.2)
        self.assertIn("MAIN", "|".join(grid_rows()))

class ScrollbackTest(unittest.IsolatedAsyncioTestCase):
    """The fixed ring: bounded, main-screen only, navigable, and never fed by the alt screen."""

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self._home = Path(tempfile.mkdtemp(prefix="nhsd-term-sb-"))
        self.addCleanup(shutil.rmtree, self._home, True)
        self._patches = mock.patch.dict(os.environ, _env(self._home), clear=False)
        self._patches.start()
        self.addCleanup(self._patches.stop)

    async def _surface(self):
        app = NhsdApp()
        context = app.run_test(size=(100, 30))
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_quiet_close, context)
        await pilot.pause()
        view = TerminalView(
            app.screen.launcher,
            app.screen.config.launcher,
            argv=python_command("import time\ntime.sleep(60)"),
            mode="screen",
            capability=Capability.EIGHT_BIT,
        )
        await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        await wait_until(lambda: view.surface is not None, pilot, timeout=8.0)
        surface = view.surface
        await wait_until(lambda: surface.model.rows == 7, pilot, timeout=8.0)
        await pilot.pause(0.2)
        return app, pilot, view, surface

    async def test_ring_is_fixed_and_keeps_the_newest(self):
        _, pilot, _, surface = await self._surface()
        # Feed far more rows than the ring holds, in whole 64 KiB events (the reader's
        # own shape). The inline hop drains each synchronously, so the newest rows stay
        # live on the grid, the ring holds exactly what scrolled out (bounded), and a
        # flood past the pending cap drains without dropping bytes or growing the queue.
        rows = SCROLLBACK_ROWS + 50
        chunk = b"".join(b"line %05d\r\n" % i for i in range(rows))
        for i in range(0, len(chunk), FEED_SLICE):
            surface.feed_bytes(chunk[i : i + FEED_SLICE])
        # Drain in whole: the inline hop consumed every event synchronously.
        while surface.pending_bytes:
            await pilot.pause(0.01)
        self.assertLessEqual(len(surface.scrollback), SCROLLBACK_ROWS, "the ring is the bound")
        self.assertGreater(len(surface.scrollback), SCROLLBACK_ROWS - 100,
                           "the ring filled before the flood's tail")
        last_ring = "".join(c.char for c in surface.scrollback[-1]).rstrip()
        self.assertTrue(last_ring.startswith("line"), f"ring row content: {last_ring!r}")
        # Overflow: the event past the cap defers to the bounded chain; the queue
        # stays capped, the chain drains it, and no byte is dropped (§8).
        flood = b"x" * (PENDING_CAP + 1024)
        surface.feed_bytes(flood)
        self.assertTrue(surface._pump_scheduled, "the overflow hands the chain its work")
        for _ in range(50):
            await pilot.pause(0.05)
        self.assertLess(surface.pending_bytes, PENDING_CAP, "the chain is draining")

    async def test_alt_screen_rows_never_enter_the_ring(self):
        _, pilot, _, surface = await self._surface()
        surface.feed_bytes(b"\x1b[?1049h")
        await pilot.pause(0.05)
        before = len(surface.scrollback)
        surface.feed_bytes(b"".join(b"alt %d\r\n" % i for i in range(20)))
        await pilot.pause(0.3)
        self.assertEqual(len(surface.scrollback), before, "the program's canvas is not history")

    async def test_shift_pageup_pages_back_typing_returns_live(self):
        app, pilot, view, surface = await self._surface()
        # one synchronous inline drain per call: the ring holds lines 0..(40 - rows - 1)
        for i in range(40):
            surface.feed_bytes(b"oldest line here %d\r\n" % i)
        # 40 lines through a `rows`-line screen: rows 5..40 scroll off the top (the
        # first row stays visible above until the first scroll displaces it too).
        self.assertEqual(len(surface.scrollback), max(0, 40 - surface.model.rows + 1))
        live_before = surface.render_line(0).text
        surface.focus()
        await pilot.pause(0.05)
        # A paint spy: the wire bug was an offset move that never reached the compositor
        # (diff-before-signal excluded the offset), so `render_line` alone could not see it.
        paints: list[int] = []
        original_refresh = surface.refresh

        def counting_refresh(*args, **kwargs):
            paints.append(surface.scrollback_offset)
            return original_refresh(*args, **kwargs)

        surface.refresh = counting_refresh
        from textual import events
        await pilot.press("shift+pageup")
        await pilot.pause(0.2)
        self.assertEqual(surface.scrollback_offset, surface.model.rows,
                         "one page of the screen, wherever layout left it")
        self.assertIn(surface.model.rows, paints,
                      "the ring move must paint, not just answer render_line (§11 P11 wire bug)")
        scrolled_text = "".join(
            surface.render_line(r).text for r in range(surface.model.rows)
        )
        self.assertIn("oldest", scrolled_text, "the ring's rows are what the page shows")
        await pilot.press("shift+end")  # straight back to live
        await pilot.pause(0.2)
        self.assertEqual(surface.scrollback_offset, 0)
        # and typing lands live, not in history:
        await pilot.press("shift+pageup")
        await pilot.pause(0.15)
        await pilot.press("z")
        await pilot.pause(0.1)
        self.assertEqual(surface.scrollback_offset, 0, "a keystroke returns to the live session")


class KeyEncoderTableTest(unittest.TestCase):
    """The classic-bytes contract, unit-level; the pty harness proves the same on the wire."""

    def test_printables_are_their_utf8(self):
        self.assertEqual(encode_key("h", "h"), b"h")
        self.assertEqual(encode_key("é", "é"), "é".encode())
        self.assertEqual(encode_key("space", " "), b" ")
        self.assertEqual(encode_key("A", "A"), b"A")

    def test_core_control_keys(self):
        self.assertEqual(encode_key("enter", "\r"), b"\r")
        self.assertEqual(encode_key("tab", None), b"\t")
        self.assertEqual(encode_key("backspace", None), b"\x7f")
        self.assertEqual(encode_key("escape", None), b"\x1b")

    def test_cursor_keys_normal_and_application_modes(self):
        self.assertEqual(encode_key("up", None), b"\x1b[A")
        self.assertEqual(encode_key("up", None, app_cursor_keys=True), b"\x1bOA")
        self.assertEqual(encode_key("left", None, app_cursor_keys=True), b"\x1bOD")
        self.assertEqual(encode_key("home", None, app_cursor_keys=True), b"\x1bOH")
        # A modifier outranks DECCKM (xterm's own shape):
        self.assertEqual(encode_key("up", None, app_cursor_keys=True), b"\x1bOA")
        self.assertEqual(encode_key("shift+up", None, app_cursor_keys=True), b"\x1b[1;2A")

    def test_function_and_tilde_families(self):
        self.assertEqual(encode_key("f1", None), b"\x1bOP")
        self.assertEqual(encode_key("f12", None), b"\x1b[24~")
        self.assertEqual(encode_key("delete", None), b"\x1b[3~")
        self.assertEqual(encode_key("pageup", None), b"\x1b[5~")
        self.assertEqual(encode_key("ctrl+left", None), b"\x1b[1;5D")
        self.assertEqual(encode_key("ctrl+shift+right", None), b"\x1b[1;6C")
        self.assertEqual(encode_key("shift+f5", None), b"\x1b[15;2~")

    def test_ctrl_letters_and_punctuation_are_control_bytes(self):
        self.assertEqual(encode_key("ctrl+a", "\x01"), b"\x01")
        self.assertEqual(encode_key("ctrl+z", "\x1a"), b"\x1a")
        self.assertEqual(encode_key("ctrl+backslash", None), b"\x1c")

    def test_desktop_owned_keys_are_never_forwarded(self):
        # §11 P11: no binding the desktop promised globally is claimed by the terminal.
        for key in ("shift+tab", "ctrl+delete", "ctrl+pageup", "ctrl+pagedown",
                    "shift+pageup", "shift+pagedown", "shift+home", "shift+end"):
            self.assertIsNone(encode_key(key, None), key)

    def test_unencodable_names_return_none(self):
        self.assertIsNone(encode_key("some_future_key", None))
        self.assertIsNone(encode_key("alt+enter", None))  # no classic shape on this wire


class KeyRoutingTest(unittest.IsolatedAsyncioTestCase):
    """Keys through the *real* event path: pilot presses land on the write sink byte-exact."""

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self._home = Path(tempfile.mkdtemp(prefix="nhsd-term-keys-"))
        self.addCleanup(shutil.rmtree, self._home, True)
        self._patches = mock.patch.dict(os.environ, _env(self._home), clear=False)
        self._patches.start()
        self.addCleanup(self._patches.stop)

    async def _view(self, app=None):
        app = app or NhsdApp()
        context = app.run_test(size=(100, 30))
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_quiet_close, context)
        await pilot.pause()
        view = TerminalView(
            app.screen.launcher,
            app.screen.config.launcher,
            argv=python_command("import time\ntime.sleep(60)"),
            mode="screen",
            capability=Capability.EIGHT_BIT,
        )
        await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        await wait_until(lambda: view.surface is not None, pilot, timeout=8.0)
        return app, pilot, view

    async def test_presses_become_the_bytes_the_child_expects(self):
        app, pilot, view = await self._view()
        surface = view.surface
        written: list[bytes] = []
        surface._write = lambda data: written.append(bytes(data))
        await pilot.press("a")
        await pilot.press("enter")
        await pilot.press("up")
        await pilot.press("f5")
        await pilot.pause(0.2)
        self.assertEqual(written, [b"a", b"\r", b"\x1b[A", b"\x1b[15~"])

    async def test_ctrl_f_still_reaches_the_child_byte_exact(self):
        # C2 R5: the `ctrl+f` Find reclaim is an EDITOR/IDE view-level binding, never a global
        # rail (R1 freed the desktop's `ctrl+f`) — so the terminal child keeps its 0x06 exactly
        # as the plain ctrl letters do. Same write-sink spy shape as the press test above.
        app, pilot, view = await self._view()
        surface = view.surface
        written: list[bytes] = []
        surface._write = lambda data: written.append(bytes(data))
        await pilot.press("ctrl+f")
        await pilot.pause(0.2)
        self.assertEqual(written, [b"\x06"], "the terminal child still receives emacs ctrl+f")

    async def test_application_cursor_mode_flips_the_encoding(self):
        app, pilot, view = await self._view()
        surface = view.surface
        written: list[bytes] = []
        surface._write = lambda data: written.append(bytes(data))
        surface.feed_bytes(b"\x1b[?1h")  # a child asking for DECCKM
        await pilot.pause(0.1)
        self.assertTrue(surface.model.app_cursor_keys)
        await pilot.press("down")
        await pilot.pause(0.1)
        self.assertEqual(written, [b"\x1bOB"])
        surface.feed_bytes(b"\x1b[?1l")
        await pilot.pause(0.1)
        await pilot.press("down")
        await pilot.pause(0.1)
        self.assertEqual(written[-1], b"\x1b[B")

    async def test_bracketed_paste_is_framed_only_when_the_child_asked(self):
        app, pilot, view = await self._view()
        surface = view.surface
        written: list[bytes] = []
        surface._write = lambda data: written.append(bytes(data))
        from textual.events import Paste
        surface.on_paste(Paste(text="hi"))
        self.assertEqual(written, [b"hi"])
        surface.feed_bytes(b"\x1b[?2004h")
        await pilot.pause(0.1)
        surface.on_paste(Paste(text="yo\n"))
        self.assertEqual(written[-1], b"\x1b[200~yo\n\x1b[201~")

    async def test_desktop_chords_bubble_instead_of_reaching_the_child(self):
        # ctrl+delete opens the P8 session menu *while the terminal is focused*; the
        # child must never see the chord (test_survival pins the desktop side already).
        app, pilot, view = await self._view()
        surface = view.surface
        written: list[bytes] = []
        surface._write = lambda data: written.append(bytes(data))
        await pilot.press("ctrl+delete")
        await pilot.pause(0.3)
        self.assertEqual(written, [])


class TierTest(unittest.TestCase):
    """§6/§11 P11: the child's claim and the renderer's output never exceed the host tier."""

    def test_child_environment_by_tier(self):
        term, env = child_terminal(Capability.TRUECOLOR)
        self.assertEqual(term, "xterm-256color")  # the model's claim ceiling (P10's decision)
        self.assertEqual(env, {"COLORTERM": "truecolor"})
        term, env = child_terminal(Capability.EIGHT_BIT)
        self.assertEqual(term, "xterm-256color")
        self.assertEqual(env, {}, "no COLORTERM: 256 is claimed, truecolour is not")
        term, env = child_terminal(Capability.STANDARD)
        self.assertEqual(term, "xterm")  # an 8-colour host never advertises more
        self.assertEqual(env, {})
        term, env = child_terminal(Capability.NONE)
        self.assertEqual(term, "xterm")

    def test_renderer_downgrades_rgb_below_truecolour(self):
        from nhsd.term.attrs import rgb
        app_surface = ScreenSurface.__new__(ScreenSurface)  # pure method-level unit
        app_surface._nearest_cache = {}
        app_surface._style_cache = {}
        app_surface.capability = Capability.STANDARD
        colour = app_surface._color(rgb(200, 30, 40))
        self.assertIsNotNone(colour)
        self.assertLessEqual(colour.number, 15, "the floor answers in 16 ANSI colours")
        from rich.color import ColorType
        self.assertIs(colour.type, ColorType.STANDARD)
        app_surface.capability = Capability.EIGHT_BIT
        colour = app_surface._color(rgb(200, 30, 40))
        self.assertLessEqual(colour.number, 255)
        self.assertGreaterEqual(colour.number, 16)
        app_surface.capability = Capability.TRUECOLOR
        colour = app_surface._color(rgb(200, 30, 40))
        self.assertIs(colour.type, ColorType.TRUECOLOR, "detected truecolour passes the triple through")
        self.assertEqual((colour.triplet.red, colour.triplet.green, colour.triplet.blue),
                         (200, 30, 40))

    def test_palette_indices_survive_on_capable_hosts(self):
        app_surface = ScreenSurface.__new__(ScreenSurface)
        app_surface._nearest_cache = {}
        app_surface._style_cache = {}
        app_surface.capability = Capability.EIGHT_BIT
        self.assertEqual(app_surface._color(196).number, 196)
        app_surface.capability = Capability.STANDARD
        self.assertLessEqual(app_surface._color(196).number, 15)


class FrameworkPropertyContractTest(unittest.TestCase):
    """§0 P6/P7's "a framework property name is a contract" rule, applied to the surface.

    P11 gave the scrollback a public `scroll_offset` property returning an `int`. Textual's
    `Widget.scroll_offset` returns an `Offset` and feeds the compositor's drag-selection maths
    (`SelectStart.pointer_start_offset` adds it to a screen `Offset`); overriding it with an int
    makes dragging a text selection over the terminal raise
    `TypeError: unsupported operand type(s) for +: 'Offset' and 'int'` — measured on a real PTY
    in P12's sweep, and *only* for this widget. The scrollback count now lives under its own
    name; the inherited contract is left intact. These assertions are the guard that catches the
    shadowing shape itself, not just this one instance."""

    def test_surface_does_not_shadow_widget_scroll_offset(self):
        self.assertNotIn(
            "scroll_offset",
            ScreenSurface.__dict__,
            "ScreenSurface must not override Widget.scroll_offset (an Offset contract; §0 P6/P7)",
        )

    def test_inherited_scroll_offset_returns_an_offset(self):
        # A concrete property-level check: the surface answers Textual's contract type.
        from textual.geometry import Offset
        surface = ScreenSurface.__new__(ScreenSurface)
        # scroll_offset reads scroll_x/scroll_y off the base; not callable on an unmounted
        # __new__ instance, so assert the *class* resolves to Widget's descriptor, not ours.
        self.assertIs(ScreenSurface.scroll_offset, Widget.scroll_offset,
                      "the surface inherits the framework property untouched")
        self.assertIsInstance(Offset(0, 0), Offset)  # sanity that Offset is importable here

    def test_the_scrollback_count_is_its_own_property(self):
        # The renamed surface of the same idea still exists and is what the view/tests read.
        self.assertIn("scrollback_offset", ScreenSurface.__dict__)


class DragSelectionRegressionTest(unittest.IsolatedAsyncioTestCase):
    """The actual drag, through Textual's real mouse machinery, must not raise (§11 P12 gate 5)."""

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self._home = Path(tempfile.mkdtemp(prefix="nhsd-term-drag-"))
        self.addCleanup(shutil.rmtree, self._home, True)
        patcher = mock.patch.dict(os.environ, _env(self._home), clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def _open_surface(self, app, pilot):
        view = TerminalView(app.screen.launcher, app.screen.config.launcher,
                            argv=python_command("import sys, time\nsys.stdout.buffer.write(b'alpha beta\\n')\n"
                                                "time.sleep(60)"),
                            mode="screen", capability=Capability.EIGHT_BIT)
        await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        await wait_until(lambda: view.surface is not None, pilot, timeout=8.0)
        await pilot.pause(0.4)
        return view, view.surface

    async def test_mouse_drag_over_the_terminal_selects_without_raising(self):
        from textual import events
        app = NhsdApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            view, surface = await self._open_surface(app, pilot)
            region = app.screen.find_widget(surface).region
            ox, oy = region.x, region.y

            def event(cls, sx, sy, dx=0):
                # widget=None + absolute screen coords — the shape the Linux driver posts.
                return cls(None, sx, sy, dx, 0, 1, False, False, False, screen_x=sx, screen_y=sy)

            app.screen.post_message(event(events.MouseDown, ox + 1, oy + 1))
            await pilot.pause(0.05)
            for x in range(2, 14):        # a real drag: down, many moves, up
                app.screen.post_message(event(events.MouseMove, ox + x, oy + 1, dx=1))
                await pilot.pause(0.02)
            app.screen.post_message(event(events.MouseUp, ox + 13, oy + 2))
            await pilot.pause(0.5)

            # The regression raised *inside* the reactive watcher, aborting the app; surviving to
            # here with a well-formed selection and a working copy is the proof it is fixed.
            self.assertIsNotNone(app.screen)
            app.screen.action_copy_text()   # must not raise
            await pilot.pause(0.3)
            # A clean quit afterwards: the desktop is alive and the terminal intact.
            self.assertTrue(view.surface is not None)

    async def _close_while_dragging(self, app, pilot, view, release_after: bool):
        """Drive the recorded crash sequence through Textual's real mouse pipeline.

        `release_after=False` is the live-drag variant: MouseDown + moves inside the terminal
        body, the window is closed while the button is still effectively down, then more moves
        and the release arrive at a screen whose selection start references the dead widget.
        `release_after=True` is the held-selection variant: a completed selection, then close.
        """
        from textual import events
        manager = app.screen.window_manager
        record = manager.record_for_app("terminal")
        region = app.screen.find_widget(view.surface).region
        ox, oy = region.x, region.y

        def event(cls, sx, sy, dx=0):
            return cls(None, sx, sy, dx, 0, 1, False, False, False, screen_x=sx, screen_y=sy)

        app.screen.post_message(event(events.MouseDown, ox + 2, oy + 1))
        await pilot.pause(0.05)
        for x in range(3, 12):
            app.screen.post_message(event(events.MouseMove, ox + x, oy + 1, dx=1))
            await pilot.pause(0.02)
        if release_after:
            app.screen.post_message(event(events.MouseUp, ox + 11, oy + 2))
            await pilot.pause(0.3)
        manager.close(record)          # the window dies with the selection (or drag) live
        await pilot.pause(0.4)
        for x in range(12, 20):        # the events the historical traceback was sitting on
            app.screen.post_message(event(events.MouseMove, ox + x, oy + 3, dx=1))
            await pilot.pause(0.02)
        app.screen.post_message(event(events.MouseUp, ox + 19, oy + 3))
        await pilot.pause(0.4)
        return manager

    async def test_closing_the_window_mid_drag_keeps_the_desktop_alive(self):
        """§11 P23 item D: the recorded close-while-selected crash.

        The historical traceback was `TypeError: unsupported operand type(s) for +: 'Offset'
        and 'int'` in Textual's `pointer_start_offset`, on a mouse move over the terminal
        screen after the window closed mid-selection — the symptom of an `int` answering the
        `Widget.scroll_offset` Offset contract from a selection that still referenced the
        removed surface (P12's `scrollback_offset` rename). The wire repro of the full
        sequence passes at both required TERMs; this is the standing headless leg: close
        while the drag is live, then keep moving — the desktop must survive, focus must
        remain valid, and the terminal must come back as a fresh clean window.
        """
        app = NhsdApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            view, _surface = await self._open_surface(app, pilot)
            manager = await self._close_while_dragging(app, pilot, view, release_after=False)
            self.assertIsNotNone(app.screen, "the desktop must survive the sequence")
            # Focus lands on a live window or nowhere — never on the closed record:
            active = manager.active
            self.assertTrue(active is None or active.widget is not None,
                            f"focus fell on a closed window: {active!r}")
            # And the terminal comes back cleanly: open one and drive the child through it.
            fresh = await self._open_surface(app, pilot)
            self.assertTrue(fresh[0].surface is not None)
            await pilot.pause(0.3)

    async def test_closing_the_window_with_a_finished_selection_keeps_the_desktop_alive(self):
        """The held-selection variant: release first, then close, then keep moving."""
        app = NhsdApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            view, _surface = await self._open_surface(app, pilot)
            manager = await self._close_while_dragging(app, pilot, view, release_after=True)
            self.assertIsNotNone(app.screen)
            active = manager.active
            self.assertTrue(active is None or active.widget is not None)


class ResizePathTest(unittest.IsolatedAsyncioTestCase):
    """Widget geometry → `TIOCSWINSZ` + model resize, and the child sees both."""

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self._home = Path(tempfile.mkdtemp(prefix="nhsd-term-resize-"))
        self.addCleanup(shutil.rmtree, self._home, True)
        self._patches = mock.patch.dict(os.environ, _env(self._home), clear=False)
        self._patches.start()
        self.addCleanup(self._patches.stop)

    async def test_resize_reaches_the_child_and_the_model(self):
        script = (
            "import sys, fcntl, struct, termios\n"
            "def show():\n"
            "    r, c = struct.unpack('HHHH', fcntl.ioctl(0, termios.TIOCGWINSZ, b'\\0' * 8))[:2]\n"
            "    print('WIN', r, c, flush=True)\n"
            "show()\n"
            "for line in sys.stdin:\n"
            "    show()\n"
        )
        app = NhsdApp()
        context = app.run_test(size=(120, 40))
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_quiet_close, context)
        await pilot.pause()
        view = TerminalView(
            app.screen.launcher,
            app.screen.config.launcher,
            argv=python_command(script),
            mode="screen",
            capability=Capability.EIGHT_BIT,
        )
        await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        await wait_until(lambda: view.launch is not None, pilot, timeout=8.0)
        surface = view.surface
        got = await wait_until(
            lambda: any(ln.startswith("WIN")
                        for ln in (surface.model.line_text(r) for r in range(surface.model.rows))),
            pilot,
            timeout=10.0,
        )
        if not got:  # surface the child's real lines instead of a bare StopIteration
            self.fail("the winsize-reporting child never printed: "
                      + repr([surface.model.line_text(r) for r in range(surface.model.rows)]))
        first = next(ln for ln in (surface.model.line_text(r) for r in range(surface.model.rows))
                     if ln.startswith("WIN"))
        # The model and the child agree on the size from the first frame.
        self.assertEqual(f"WIN {surface.model.rows} {surface.model.cols}", first.strip())
        record = app.screen.window_manager.record_for_app("terminal")
        app.screen.window_manager.apply_desired(record, record.x, record.y, 70, 24)
        await pilot.pause(0.3)
        await pilot.press("g")  # a byte; the child answers the new size
        await pilot.press("enter")
        rows = lambda: [surface.model.line_text(r) for r in range(surface.model.rows)]
        seen = await wait_until(
            lambda: sum(ln.startswith("WIN") for ln in rows()) >= 2, pilot, timeout=10.0
        )
        self.assertTrue(seen, "the running child must observe the new dimensions")
        latest = [ln for ln in rows() if ln.startswith("WIN")][-1]
        self.assertEqual(latest.strip(), f"WIN {surface.model.rows} {surface.model.cols}")
        self.assertGreater(surface.model.rows, 5, "the window really grew")
        self.assertEqual((view.launch.pty_rows, view.launch.pty_cols),
                         (surface.model.rows, surface.model.cols),
                         "pty and model are one fact, not two")

    async def test_hidden_workspace_does_not_crush_the_model(self):
        # display:none fires resizes; the pty must not be re-sized to zero and the model
        # must not churn (P7's visibility mechanism, §4/§7 threshold honesty).
        app = NhsdApp()
        context = app.run_test(size=(120, 40))
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_quiet_close, context)
        await pilot.pause()
        view = TerminalView(
            app.screen.launcher,
            app.screen.config.launcher,
            argv=python_command("import time\ntime.sleep(60)"),
            mode="screen",
            capability=Capability.EIGHT_BIT,
        )
        await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        await wait_until(lambda: view.launch is not None, pilot, timeout=8.0)
        surface = view.surface
        shape = (surface.model.rows, surface.model.cols)
        app.screen.action_switch_workspace(1)
        await pilot.pause(0.3)
        app.screen.action_switch_workspace(0)
        await pilot.pause(0.3)
        self.assertEqual((surface.model.rows, surface.model.cols), shape)


class ModelFallbackTest(unittest.IsolatedAsyncioTestCase):
    """The §6 degrade path: a latched model stops feeding, notifies, and says so."""

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self._home = Path(tempfile.mkdtemp(prefix="nhsd-term-fallback-"))
        self.addCleanup(shutil.rmtree, self._home, True)
        self._patches = mock.patch.dict(os.environ, _env(self._home), clear=False)
        self._patches.start()
        self.addCleanup(self._patches.stop)

    async def test_model_failure_latches_and_degrades_the_window(self):
        from textual.widgets import Static
        app = NhsdApp()
        context = app.run_test(size=(100, 30))
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_quiet_close, context)
        await pilot.pause()
        view = TerminalView(
            app.screen.launcher,
            app.screen.config.launcher,
            argv=python_command("import time\ntime.sleep(60)"),
            mode="screen",
            capability=Capability.EIGHT_BIT,
        )
        await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        await wait_until(lambda: view.surface is not None, pilot, timeout=8.0)
        surface = view.surface
        surface.feed_bytes(b"before latch\r\n")
        await pilot.pause(0.1)
        with mock.patch.object(surface.parser, "feed", side_effect=RuntimeError("boom")):
            surface.feed_bytes(b"poison")
            await pilot.pause(0.2)
        self.assertEqual(surface.model_failed, "RuntimeError")
        self.assertTrue(surface.input_disabled, "the keyboard stops belonging to a dead model")
        status = str(app.screen.query_one("#terminal-status", Static).render())
        self.assertIn("model stopped", status)
        history = app.screen.notify_service.history
        self.assertTrue(any("model stopped" in n.body for n in history),
                        "the failure is seen, not only painted (§5)")
        # Later bytes are refused without a second notify (bounded, not noisy).
        count = len(app.screen.notify_service.history)
        surface.feed_bytes(b"more")
        await pilot.pause(0.1)
        self.assertEqual(len(app.screen.notify_service.history), count)


class ModeWiringTest(unittest.IsolatedAsyncioTestCase):
    """§11 P11's 5b-lite decision: line mode stays shipped — as `terminal.mode = "line"` —
    and the P7 contract on it is untouched. Screen mode is the default face."""

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self._home = Path(tempfile.mkdtemp(prefix="nhsd-term-mode-"))
        self.addCleanup(shutil.rmtree, self._home, True)
        self._patches = mock.patch.dict(os.environ, _env(self._home), clear=False)
        self._patches.start()
        self.addCleanup(self._patches.stop)

    async def test_default_config_is_the_screen_model(self):
        from nhsd.settings import default_config

        self.assertEqual(default_config().terminal.mode, "screen")

    async def test_invalid_mode_degrades_to_screen_with_a_warning(self):
        from nhsd.settings import validate

        config, warnings = validate({"terminal": {"mode": "twelve-colours"}})
        self.assertEqual(config.terminal.mode, "screen")
        self.assertTrue(any("terminal.mode" in w for w in warnings))

    async def test_line_mode_keeps_the_p7_face_and_dumb_term(self):
        # The fallback promise: §11 P11 keeps 5b-lite shipped — the P7 face, its Input,
        # and the child's `TERM=dumb`. The line is sent through the widget's own submit
        # door (deterministic: the raw-keystroke timing belongs to Textual's paste
        # machinery, not to this window).
        from textual.widgets import Input, RichLog
        app = NhsdApp()
        context = app.run_test(size=(100, 30))
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_quiet_close, context)
        await pilot.pause()
        view = TerminalView(
            app.screen.launcher,
            app.screen.config.launcher,
            argv=("/bin/sh", "-c", "while read -r line; do eval \"$line\"; done"),
            mode="line",
        )
        await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        await wait_until(lambda: view.launch is not None, pilot, timeout=8.0)
        self.assertIsNotNone(app.screen.query_one("#terminal-log", RichLog))
        entry = app.screen.query_one("#terminal-input", Input)
        self.assertIsInstance(app.focused, Input, "the command line owns the keyboard")
        entry.value = "echo TERM=$TERM"
        entry.post_message(Input.Submitted(entry, entry.value))
        found = await wait_until(
            lambda: "TERM=dumb" in "".join(view.launch.stdout), pilot, timeout=20.0
        )
        self.assertTrue(found, "line mode still hands the child TERM=dumb (§11 P7 unchanged)")
        self.assertEqual(view.mode, "line")

    async def test_screen_mode_child_sees_the_tiered_term(self):
        script = (
            "import os\nprint('TERM=' + os.environ.get('TERM','?'), flush=True)\n"
            "print('COLORTERM=' + os.environ.get('COLORTERM',''), flush=True)\n"
        )
        for capability, want_term, want_ct in (
            (Capability.EIGHT_BIT, "xterm-256color", ""),
            (Capability.TRUECOLOR, "xterm-256color", "truecolor"),
            (Capability.STANDARD, "xterm", ""),
        ):
            with self.subTest(capability=str(capability)):
                app = NhsdApp()
                context = app.run_test(size=(100, 30))
                pilot = await context.__aenter__()
                self.addAsyncCleanup(_quiet_close, context)
                await pilot.pause()
                view = TerminalView(
                    app.screen.launcher,
                    app.screen.config.launcher,
                    argv=python_command(script),
                    mode="screen",
                    capability=capability,
                )
                await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
                await wait_until(lambda: view.launch is not None, pilot, timeout=8.0)
                surface = view.surface
                rows = lambda: "".join(
                    surface.model.line_text(r) for r in range(surface.model.rows)
                )
                found = await wait_until(
                    lambda: f"TERM={want_term}" in rows() and f"COLORTERM={want_ct}" in rows(),
                    pilot,
                    timeout=20.0,
                )
                self.assertTrue(found, f"child env was {rows()!r}")


class PumpBoundaryTest(unittest.IsolatedAsyncioTestCase):
    """The pump's contract, pinned from outside: one reader event = one synchronous drain,
    no deferred chain for normal traffic. The control proves the probe can fail (§8's
    'a gate that cannot fail is not a gate')."""

    async def _surface(self, app):
        context = app.run_test(size=(100, 30))
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_quiet_close, context)
        await pilot.pause()
        surface = ScreenSurface(
            rows=6, cols=30, capability=Capability.EIGHT_BIT, write=lambda d: None
        )
        await app.screen.query_one(WindowLayer).mount(surface)
        await pilot.pause(0.2)
        return pilot, surface

    async def test_the_pump_never_defers_a_whole_event(self):
        app = NhsdApp()
        pilot, surface = await self._surface(app)
        real_feed = surface.parser.feed
        seen: list[bytes] = []

        def spying(chunk: bytes) -> None:
            seen.append(bytes(chunk))
            real_feed(chunk)

        surface.parser.feed = spying  # type: ignore[method-assign]
        surface.feed_bytes(b"READY\r\n")
        self.assertEqual(seen, [b"READY\r\n"], "the event's bytes are parsed inside the event")
        self.assertEqual(surface.pending_bytes, 0, "the queue is empty again at once")
        self.assertFalse(surface._pump_scheduled, "normal traffic never touches the deferred chain")
        await pilot.pause(0.2)
        self.assertEqual(len(seen), 1, "no later pump hop fires for already-fed bytes")

    async def test_the_probe_notices_a_deferring_pump(self):
        """Control: if a regression queues bytes instead of feeding them inline, the
        exact same assertions below must be able to say False."""
        app = NhsdApp()
        pilot, surface = await self._surface(app)
        seen: list[bytes] = []
        surface.parser.feed = lambda c: seen.append(bytes(c))  # type: ignore[method-assign]
        surface._pending.extend(b"READY\r\n")  # the deferred design: queue only
        self.assertEqual(seen, [], "the probe sees nothing parsed yet")
        self.assertEqual(surface.pending_bytes, 7, "and sees the queue holding it")


class ResourceBoundTest(unittest.TestCase):
    """The bounds §11 P11 names, asserted as constants so a widening is a decision, not drift."""

    def test_ring_and_caps_are_declared_bounded(self):
        from nhsd.apps.terminal.surface import FEED_SLICE, PENDING_CAP, SCROLLBACK_ROWS
        self.assertLessEqual(SCROLLBACK_ROWS, 5000, "scrollback ring: fixed and modest")
        self.assertLessEqual(PENDING_CAP, 4 << 20, "pending bytes: bounded queue")
        self.assertLessEqual(FEED_SLICE, 65536, "one hop never exceeds one reader chunk")

    def test_screen_grid_never_outgrows_the_owner(self):
        # The model's own promise, re-pinned at P11's call sites: resize shrinks content
        # (no reflow, P10's documented rule) but never grows past the owner's size.
        screen = Screen(10, 20)
        Parser(screen).feed(b"\x1b[H" + b"X" * 40)
        self.assertEqual(screen.rows, 10)
        screen.resize(4, 9)
        self.assertEqual((screen.rows, screen.cols), (4, 9))
        Parser(screen).feed(b"\x1b[99;99Ha")  # a program cannot command a resize
        self.assertEqual((screen.rows, screen.cols), (4, 9))


async def _quiet_close(context):
    try:
        await context.__aexit__(None, None, None)
    except Exception:  # pragma: no cover - teardown of a torn-down app
        pass


if __name__ == "__main__":
    unittest.main()
