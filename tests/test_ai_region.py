"""§11 Phase E — the right-docked AI region: floors, modes, in-region inline review, and
the blank-control regression that started the chunk. Records: docs/ai-integration.md §0g.

The acceptance list, by class:

* `RegionFloorsTest` — the floor refusal at the desktop minimum (80x24 screen, window below
  the dock floor -> one notification, layout untouched), the height floor, and the floor's
  arithmetic pinned against BOTH sources it derives from (`REGION_MIN_COLS`, `MINIMUM_SIZE`).
  `test_opening_the_region_does_not_change_the_editor_rows` is the no-vertical-squeeze rule.
* Chunk AI-4 (2026-12-30, docs/ai-integration.md §0n): `RegionWidthTest` — the dock is
  proportional now (`width: 35%`, `min-width: REGION_MIN_COLS`): the CSS literal is pinned equal
  to the constant, the measured `.region` width tracks 35 % of the window content above the
  floor, the floor still holds at the smallest legal window, the sub-floor refusal is still a
  refusal, the one-line status/head clip follows the box (it is no longer the literal 38), and
  `AI_PANEL_MIN_COLS` is pinned to the honest figure it now states. `RegionLabelsTest` grew a
  200-column rung: the blank-control rule survives growth. `RegionBlurredFrameTest` — the owner's
  "the text and borders turn black": the unfocused frame paints the theme's `border-blurred` at
  BOTH the 8-colour and the truecolour tier, the focused frame is unchanged, and the blurred
  colour is not the surface.
* `RegionModesTest` — f5/f9 open, switch, and toggle-close; a switch cancels the OTHER mode's
  in-flight worker by exact group; esc closes; closing drops the parked answer.
* `RegionInlineFlowTest` — the send chord (`ctrl+g` since AI-2) in the instruction composer
  sends (body framed, data-blocked,
  60 s bound, `options.num_predict`); capture happens AT SEND TIME (type after opening: the
  proposal still matches); keys and buttons drive the same apply/reject handlers; one undo
  reverses an apply; the revision pin refuses after any change and names the fix; reject is a
  no-op; timeout and unreachable land as status + notification, never crashes.
* `RegionLabelsTest` — the owner-screenshot rule pinned for every supported window: every
  visible control paints its label (or is not visible at all), and the button row is tall
  enough for the whole three-row Button box (the structural cause of the blank buttons).
* `RegionPtyTest` — f5 AND f9 raw bytes (`ESC[15~`, `ESC[20~`) drive the real region over a
  real pty at TERM=xterm — the §0 P6/P18 class of proof, kept in the suite.
* Chunk F (focus survival + polish): `RegionKeyboardSurvivalTest` — the owner's f9-close repro
  (f9, f9, then f9/printables) for every close door (toggle, esc, mode-switch, floor-shrink),
  plus the structural pin that the restore is ONE shared path; `RegionDecisionCursorTest` —
  Apply lands the caret at the end of the edit, Reject/close return it to the capture point;
  `RegionThemeVariantsTest` — Apply wears Insert's `primary`, and no region CSS hardcodes a
  colour. `RegionPtyTest.test_the_f9_f9_f9_repro_survives_the_real_wire` carries the repro
  itself over the wire.
* Chunk AI-2 (composers, the send byte, the f9 scroll parity): `RegionComposerTest` — Enter is
  a newline and never sends, `ctrl+g` sends the WHOLE buffer verbatim (newlines reach the
  request body), a tall paste is named on the status line, the composer frame names the chord;
  `RegionAnswerScrollTest` — the answer pane scrolls with the keyboard while `ctrl+l` holds it
  there, arrival notes the door without stealing focus, the doors still close from inside it,
  and the inline diff stays unshielded so `a`/`r` survive. `RegionPtyTest` gains the wire legs:
  bracketed paste keeps its newlines, raw CR does NOT send, raw 0x07 DOES (both doors), f12
  still reaches the view from the focused composer, the scroll door moves the answer viewport
  against a LOOPBACK fake endpoint the test itself owns, `q` in the answer area cannot quit the
  desktop, and a terminal CHILD still receives both raw bytes (the BM2 reverse pattern).

B2's pure math (capture/cap/extraction/pin) and transport shapes stay theirs in
`tests/test_ai_inline.py`; this file is the SURFACE. The endpoint is the injected-opener fake
(real `AiService`, fake wire) — no test here asks a REAL service anything; the one AI-2 pty
leg opens a loopback `http.server` the test owns and shuts it down with it.
"""

from __future__ import annotations

import inspect
import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Optional
from unittest import mock

from textual.containers import VerticalScroll
from textual.geometry import Region
from textual.widgets import Button, Static

from nhsd.app import NhsdApp
from nhsd.apps.editor import view as editor_view_module
from nhsd.apps.editor.view import AI_REGION_MIN_COLS, AI_REGION_MIN_ROWS, EditorView
from nhsd.services import ai
from nhsd.services.ai import AiService
from nhsd.widgets.ai_chat import AI_PANEL_MIN_COLS, AiAnswerScroll, AiChatPanel
from nhsd.widgets.ai_composer import AiComposer
from nhsd.widgets.ai_region import (
    AiRegion,
    MODE_CHAT,
    MODE_INLINE,
    REGION_INLINE_MIN_ROWS,
    REGION_MIN_COLS,
)
from tests.helpers import (
    CANARY_BLOCK,
    close_nhsd_handlers,
    paste_through_app,
    wait_until,
)
from tests.test_editor import desktop_env

SAMPLE = "alpha\nbravo\ncharlie\n"


class RegionCaseBase(unittest.IsolatedAsyncioTestCase):
    """The live-desktop harness (the AiPanelDesktopTest mechanism, same recipe)."""

    size = (100, 30)

    #: AI-4: the colour tier a test wants, `""` = the environment's own detection (every test
    #: that predates AI-4 leaves this alone, so their behaviour is bit-identical).
    color_system = ""

    def _make_app(self) -> "NhsdApp":
        """One door to the app, so a tier-forcing subclass does not re-implement the harness."""
        if self.color_system:
            from nhsd.settings import Config, ThemeSettings

            return NhsdApp(config=Config(theme=ThemeSettings(color_system=self.color_system)))
        return NhsdApp()

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-region-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self.patches = mock.patch.dict(os.environ, desktop_env(self.root), clear=False)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.app = self._make_app()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    #: The window every dock test opens in: comfortably above the E floor (72x14) at the
    #: harness screen — tests that exercise the floor itself resize again, explicitly.
    WIN = (96, 22)

    async def _open_editor(self, text: str = SAMPLE, name: str = "r.txt",
                           expect_opens: int = 1) -> EditorView:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        window = await self.workspace.context.open_app("editor")
        self.assertIsNotNone(window)
        await self.pilot.pause()
        record = self.workspace.window_manager.record_for_app("editor")
        self.workspace.window_manager.apply_desired(
            record, record.x, record.y, self.WIN[0], self.WIN[1])
        await self.pilot.pause()
        view = record.content
        view.open_path(path)
        # The FULL settle, not just the counter (P6's queue lesson applies to tests too):
        # the chunked feed's last bubbled `Changed` must be absorbed and the dirty flag
        # cleared before a dock test times anything against the buffer.
        self.assertTrue(await wait_until(lambda: view.opens >= expect_opens
                                         and not view._loading and not view.dirty,
                                         self.pilot, timeout=10),
                        f"open never settled clean: opens={view.opens} loading={view._loading} "
                        f"dirty={view.dirty}")
        return view

    def _size_window(self, record, cols: int, rows: int) -> None:
        self.workspace.window_manager.apply_desired(record, record.x, record.y, cols, rows)

    async def _wait_idle(self, view: EditorView) -> None:
        """True once no editor-AI worker survives — cancellation is honest, it always lands."""
        groups = {"editor-ai", "editor-ai-status", "editor-ai-inline"}
        self.assertTrue(await wait_until(
            lambda: not {w.group for w in view.workers} & groups, self.pilot, timeout=8),
            f"workers outlived the door: {[w.group for w in view.workers]}")

    def _enable_ai(self, base_url: str = "http://ollama.test") -> None:
        config = self.workspace.context.config
        config.ai.enabled = True
        config.ai.model = "q:1"
        config.ai.base_url = base_url

    def _router(self, *, reply="```python\nBRAVO\n```", chat_delay=0.0, in_flight=None,
                calls=None, gate=None):
        def opener(request, timeout=None):
            url = request.full_url
            if calls is not None:
                calls.append((request, timeout))
            if url.endswith("/api/tags"):
                return io.BytesIO(json.dumps({"models": [{"name": "q:1"}]}).encode())
            if in_flight is not None:
                in_flight.append(threading.current_thread().name)
            try:
                if gate is not None:
                    # §0e's method, third application: a real Event holds the answer on the
                    # wire until the TEST says so — no transient-state race (AI-2 note: the
                    # old fixed sleeps could land before a slow pilot.pause noticed them).
                    gate.wait(30.0)
                if chat_delay:
                    time.sleep(chat_delay)
                return io.BytesIO(json.dumps(
                    {"message": {"role": "assistant", "content": reply}}).encode())
            finally:
                if in_flight is not None:
                    in_flight.clear()

        return opener

    def _serve(self, opener):
        class Injected(AiService):
            def __init__(self, settings, *, opener=None):
                super().__init__(settings, opener=opener or opener_default)

        opener_default = opener
        return mock.patch.object(editor_view_module, "AiService", Injected)

    async def _send(self, region: AiRegion, instruction: str) -> None:
        # AI-2 retarget (named, mechanical): the instruction field is an `AiComposer` and the
        # ruled door is `ctrl+g` — pressing the real chord replaces the posted `Input.Submitted`
        # (a stronger path, same contract). Gate promises in every caller are unchanged.
        ask = region.query_one("#region-ask", AiComposer)
        ask.focus()
        await self.pilot.pause()
        ask.load_text(instruction)
        await self.pilot.press("ctrl+g")
        await self.pilot.pause()

    async def _proposed(self, view: EditorView) -> AiRegion:
        region = view._region
        self.assertTrue(await wait_until(lambda: region.proposal_pending, self.pilot, timeout=12),
                        "the proposal never landed in the region")
        return region


# -- floors ---------------------------------------------------------------------------------------


class RegionFloorsTest(RegionCaseBase):

    def test_the_floor_arithmetic_matches_its_two_sources(self) -> None:
        """AI_REGION_MIN_COLS is REGION_MIN_COLS + the WM's window minimum, not folklore: pinned
        against BOTH sources (the shell.layout/geometry discipline, third application).
        MENU BAR CHUNK retarget, by name: the ROW floor was 14 (inline body 12 + status +
        hint); the menu strip adds ONE body row, so the pinned number is
        `REGION_INLINE_MIN_ROWS + 2 + MENUBAR_ROWS`. AI-2 RETARGET (named, strength kept):
        the inline body grew 12 → 13 when the single-line `Input` (3 rows) became the
        2-content-row `AiComposer` — 4 rows TOTAL, because Textual is border-box (the
        `border: tall` rows live INSIDE the declared height; geometry.py:7's convention,
        verified by row-dump on 8.2.8) — so the floor is 13 + 2 + 1 = 16. It EQUALS the
        editor's default 76×19 window's content rows with ZERO slack; that equality is the
        subject of `test_the_default_editor_window_meets_the_floor_exactly`, pinned not
        documented (owner ruling 2026-12-19). The width floor is unchanged (the strip spans
        the width, the composer takes no columns), and the WM constants it all rests on are
        re-pinned here: `CHROME_ROWS` was NOT touched, `MINIMUM_SIZE` still (32, 8).
        AI-4 RETARGET (named, strength kept): `REGION_COLS` became `REGION_MIN_COLS` because
        the number stopped being the dock's width and became its FLOOR — the same 40, the same
        72, the same promise, now with `width: 35%` growing above it (`RegionWidthTest`)."""
        from nhsd.wm.geometry import CHROME_ROWS, MINIMUM_SIZE
        from nhsd.widgets.menubar import MENUBAR_ROWS
        self.assertEqual(MINIMUM_SIZE, (32, 8), "the §14 floor moved — revisit the dock")
        self.assertEqual(CHROME_ROWS, 3, "the WM chrome row budget is global — untouched")
        self.assertEqual(MENUBAR_ROWS, 1, "the menu strip costs one body row, not more")
        self.assertEqual(REGION_MIN_COLS, 40)
        self.assertEqual(REGION_INLINE_MIN_ROWS, 13, "AI-2's composer cost: +1 row, named")
        self.assertEqual(AI_REGION_MIN_COLS, REGION_MIN_COLS + MINIMUM_SIZE[0])  # 72
        self.assertEqual(AI_REGION_MIN_ROWS, REGION_INLINE_MIN_ROWS + 2 + MENUBAR_ROWS)  # 16

    async def test_the_default_editor_window_meets_the_floor_exactly(self) -> None:
        """ZERO-SLACK PIN (owner ruling 2026-12-19, "pinned, not documented"): the default
        editor window's content-row budget EQUALS `AI_REGION_MIN_ROWS` — 76×19 outer minus
        the WM's 3 chrome rows = 16 = 13 (body) + 2 (status+hint) + 1 (strip). The row table
        the floor is made of (border-box, every number measured, §0k): inline body = head 1 +
        composer 4 (2 border + 2 content) + status 1 + diff ≥3 + button box 3 + margins 1 =
        13; the chat panel = identity border 2 + note 1 + composer 4 + answer 3 (own borders
        inside, viewport ≥1) + button box 3 = 13. Whoever adds a row to either body fails
        THIS test instead of silently making first-use docking decline on a default window —
        and the behavioural half below proves the dock really opens there, unresized."""
        from nhsd.wm.geometry import CHROME_COLS, CHROME_ROWS
        from nhsd.apps import registry
        spec = {a.id: a for a in registry.APPS}["editor"]
        self.assertEqual((spec.default_size[0] - CHROME_COLS, spec.default_size[1] - CHROME_ROWS),
                         (74, AI_REGION_MIN_ROWS),
                         "the default window's content budget must EQUAL the dock floor "
                         "(zero slack is the ruled shape; a drift either way is the finding)")
        self.assertGreaterEqual(spec.default_size[0] - CHROME_COLS, AI_REGION_MIN_COLS,
                                "and the width floor still fits it")
        # behavioural half: open the editor WITHOUT resizing and the doors land.
        window = await self.workspace.context.open_app("editor")
        self.assertIsNotNone(window)
        await self.pilot.pause()
        await self.pilot.press("f5")
        await self.pilot.pause()
        record = self.workspace.window_manager.record_for_app("editor")
        view = record.content
        self.assertEqual(view._region.mode, MODE_INLINE,
                         "the dock declined on the DEFAULT window — the zero-slack moved")
        await self.pilot.press("f9")
        self.assertEqual(view._region.mode, MODE_CHAT)
        await self.pilot.press("f9")
        self.assertTrue(await wait_until(lambda: view._region.mode is None, self.pilot, timeout=5))

    async def test_opening_always_lands_clean(self) -> None:
        """The E pump-order fix, regression-pinned: `Changed` is processed by THIS pump, the
        settle is chained behind it — a freshly opened buffer is never dirty, and a second
        open over the first behaves the same."""
        view = await self._open_editor()  # the base helper itself waits for opens + settle + clean
        self.assertFalse(view.dirty)
        second = self.root / "second.txt"
        second.write_text("one more\nfile\n", encoding="utf-8")
        view.open_path(second)
        self.assertTrue(await wait_until(lambda: view.opens == 2 and not view._loading
                                         and not view.dirty, self.pilot, timeout=10),
                        f"reopen left state: opens={view.opens} loading={view._loading} "
                        f"dirty={view.dirty}")
        self.assertEqual(view.area.text, "one more\nfile\n")

    async def test_the_region_refuses_below_the_floor_at_the_desktop_minimum(self) -> None:
        """The acceptance case: 80x24 desktop, the editor window narrower than the dock
        floor. One notification, the region never opens, and NOT ONE cell of the editor
        layout moves — refusing must be visibly free."""
        self.assertEqual(self.app.screen.__class__.__name__, "WorkspaceScreen")
        view = await self._open_editor()
        record = self.workspace.window_manager.record_for_app("editor")
        self._size_window(record, AI_REGION_MIN_COLS - 2, 20)
        await self.pilot.pause()
        area_before = view.area.region
        notes = len(view.notes)
        await self.pilot.press("f5")
        await self.pilot.pause()
        self.assertIsNone(view._region.mode, "below the floor the region stays shut")
        self.assertFalse(view._region.display)
        self.assertEqual(view.area.region, area_before, "the layout never moved")
        self.assertEqual(len(view.notes), notes + 1, "one notification, one line")
        self.assertTrue(any("widen" in n.lower() for n in view.notes), view.notes)

    async def test_the_height_floor_refuses_a_short_window_and_names_raising(self) -> None:
        view = await self._open_editor()
        record = self.workspace.window_manager.record_for_app("editor")
        self._size_window(record, AI_REGION_MIN_COLS + 20, 12)  # wide but too short
        await self.pilot.pause()
        await self.pilot.press("f9")
        await self.pilot.pause()
        self.assertIsNone(view._region.mode)
        self.assertTrue(any("raise" in n.lower() for n in view.notes), view.notes)

    async def test_opening_the_region_does_not_change_the_editor_rows(self) -> None:
        """THE squeeze rule: at every window this file opens the region in, the text area's
        height is bit-identical before and after — the dock takes columns, never rows."""
        view = await self._open_editor()
        record = self.workspace.window_manager.record_for_app("editor")
        self._size_window(record, 96, 22)
        await self.pilot.pause()
        height_before = view.area.region.height
        width_before = view.area.region.width
        await self.pilot.press("f5")
        await self.pilot.pause()
        self.assertEqual(view._region.mode, MODE_INLINE)
        self.assertEqual(view.area.region.height, height_before,
                         "the editor lost rows to the dock — the E defect, re-opened")
        self.assertLess(view.area.region.width, width_before,
                        "the region took its columns beside the text, as designed")

    async def test_a_shrink_past_the_floor_while_open_closes_the_region_not_the_text(self) -> None:
        view = await self._open_editor()
        record = self.workspace.window_manager.record_for_app("editor")
        self._size_window(record, 96, 22)
        await self.pilot.pause()
        await self.pilot.press("f9")
        self.assertEqual(view._region.mode, MODE_CHAT)
        self._size_window(record, AI_REGION_MIN_COLS - 8, 22)
        self.assertTrue(await wait_until(lambda: view._region.mode is None,
                                         self.pilot, timeout=5))
        self.assertTrue(view.area.is_mounted, "the text survived its own squeeze-out")
        self.assertTrue(any("too small" in (view._note or "").lower()
                            or "small" in n.lower() for n in view.notes)
                        or "too small" in (view._note or ""))


# -- AI-4: the dock grows with the window ----------------------------------------------------------


#: The share of the window content the dock takes above its floor (chunk AI-4's `width: 35%`).
#: The CSS literal and this number are pinned equal below — the same house rule as `min-width`.
DOCK_SHARE_PERCENT = 35


def _dock_expect(content_cols: int) -> int:
    """What the box model answers for a dock of `DOCK_SHARE_PERCENT`% with a `REGION_MIN_COLS`
    floor. Textual resolves a percentage to an exact `Fraction` and truncates it with `int()`
    (`layouts/grid.py:346` over `_resolve_width`), so the honest arithmetic is integer floor.
    The brief wrote `round(0.35 * content)`: swept across content 98…124 on this tree, the two
    disagree at 116/117/119/122 and the measured dock matched the TRUNCATION at every one of
    them (recorded as a deviation, with the rungs)."""
    return max(REGION_MIN_COLS, DOCK_SHARE_PERCENT * content_cols // 100)


def _css_declaration(css: str, selector: str, property_name: str) -> Optional[str]:
    """One declaration from one CSS block, or None. The CSS↔constant pin reads the stylesheet
    that is actually shipped; every behavioural test in this file measures `.region` instead."""
    block = re.search(rf"(?m)^\s*{re.escape(selector)}\s*\{{(.*?)\}}", css, re.S)
    if block is None:
        return None
    found = re.search(rf"(?m)^\s*{re.escape(property_name)}\s*:\s*([^;]+);", block.group(1))
    return found.group(1).strip() if found else None


class RegionWidthTest(RegionCaseBase):
    """AI-4 defect A, measured: the dock never grew with the window. It keeps 40 as its FLOOR and
    now takes 35 % of the window content above it, and the body beside it keeps growing too."""

    #: The widest harness this file needs: the brief's 200-column window, plus room to clamp.
    size = (240, 30)

    async def _dock_at(self, view, cols: int, rows: int = 26, mode: str = MODE_INLINE) -> None:
        """Resize the window and make sure the dock is open in `mode` at that size."""
        record = self.workspace.window_manager.record_for_app("editor")
        self._size_window(record, cols, rows)
        await self.pilot.pause()
        if view._region.mode != mode:
            await self.pilot.press("f5" if mode == MODE_INLINE else "f9")
            for _ in range(20):
                await self.pilot.pause()
                if view._region.mode == mode:
                    break

    async def test_the_css_literals_equal_the_constants_they_promise(self) -> None:
        """`min-width` in the shipped CSS IS `REGION_MIN_COLS`, and the width IS the 35 % this
        file's arithmetic uses (the `_WM_MIN_COLS` anti-drift pattern: CSS is static text, so a
        drift there changes the product silently while every behavioural pin still passes)."""
        css = AiRegion.DEFAULT_CSS
        self.assertEqual(_css_declaration(css, "AiRegion", "min-width"), str(REGION_MIN_COLS),
                         f"AiRegion min-width drifted from REGION_MIN_COLS={REGION_MIN_COLS}")
        self.assertEqual(_css_declaration(css, "AiRegion", "width"), f"{DOCK_SHARE_PERCENT}%")
        # and the floor arithmetic the whole refusal story rests on did not move
        self.assertEqual(AI_REGION_MIN_COLS, REGION_MIN_COLS + 32)

    async def test_the_dock_grows_with_the_window_and_the_body_grows_too(self) -> None:
        """From `.region`, never from a CSS string: at each legal width above the floor the dock
        is 35 % of the window content (or the floor, whichever is larger), the text area beside it
        is wider than it was at the floor, and the two still fill the row exactly."""
        from nhsd.wm.geometry import CHROME_COLS
        view = await self._open_editor(name="width.txt")
        await self._dock_at(view, AI_REGION_MIN_COLS + CHROME_COLS)   # the smallest legal one
        self.assertEqual(view._region.mode, MODE_INLINE)
        self.assertEqual(view._region.region.width, REGION_MIN_COLS,
                         "the floor itself moved — the blank-control rule's basis is gone")
        floor_body = view.area.region.width
        self.assertGreater(floor_body, 0)
        for cols in (AI_REGION_MIN_COLS + 40, AI_REGION_MIN_COLS + 80,
                     AI_REGION_MIN_COLS + 120, 240):
            with self.subTest(window_cols=cols):
                await self._dock_at(view, cols)
                self.assertEqual(view._region.mode, MODE_INLINE, "the dock closed on a GROW")
                content = cols - CHROME_COLS
                width = view._region.region.width
                self.assertEqual(width, _dock_expect(content),
                                 "the dock is neither 35 % of the content nor at its floor")
                self.assertGreaterEqual(width, REGION_MIN_COLS)
                self.assertGreater(view.area.region.width, floor_body,
                                   "the text area stopped growing when the dock did")
                self.assertEqual(width + view.area.region.width, content,
                                 "the row is not exactly dock + body")

    async def test_the_floor_holds_at_the_smallest_window_that_opens_the_dock(self) -> None:
        """The smallest legal dock window (view content == `AI_REGION_MIN_COLS`): the dock is
        EXACTLY `REGION_MIN_COLS` — 35 % of 72 is 25, so the min wins — and the editor keeps its
        documented minimum (`_WM_MIN_COLS`, §14's 32×8)."""
        from nhsd.apps.editor.view import _WM_MIN_COLS
        from nhsd.wm.geometry import CHROME_COLS
        view = await self._open_editor(name="floor.txt")
        await self._dock_at(view, AI_REGION_MIN_COLS + CHROME_COLS)
        self.assertEqual(view._region.mode, MODE_INLINE)
        self.assertEqual(view._region.region.width, REGION_MIN_COLS)
        self.assertEqual(view.area.region.width, _WM_MIN_COLS)

    async def test_the_seventy_column_run_still_refuses(self) -> None:
        """`panel_probe6`'s 70-column content run CLOSED the dock, and AI-4 must not have turned
        a refusal into a squeeze: content 70 < 72 still means no dock, one notification, and not
        one cell of the layout that moved."""
        from nhsd.wm.geometry import CHROME_COLS
        view = await self._open_editor(name="refuse.txt")
        record = self.workspace.window_manager.record_for_app("editor")
        self._size_window(record, AI_REGION_MIN_COLS - 2 + CHROME_COLS, 26)  # content 70
        await self.pilot.pause()
        area_before = view.area.region
        notes = len(view.notes)
        await self.pilot.press("f5")
        await self.pilot.pause()
        self.assertIsNone(view._region.mode, "the floor stopped refusing")
        self.assertFalse(view._region.display)
        self.assertEqual(view.area.region, area_before, "the layout moved on a refusal")
        self.assertEqual(len(view.notes), notes + 1, "one notification, one line")
        self.assertTrue(any("widen" in n.lower() for n in view.notes), view.notes)

    async def test_the_status_line_clips_to_the_box_not_the_constant(self) -> None:
        """The follow-on defect: `fit(..., 38)` was "40 minus padding", and a 69-column dock was
        still cut at 38. The clip now reads the widget's own box."""
        from nhsd.wm.geometry import CHROME_COLS
        message = ("the quick brown fox jumped over the lazy dog and kept on typing "
                   "well past thirty-eight columns")
        view = await self._open_editor(name="clip.txt")
        await self._dock_at(view, AI_REGION_MIN_COLS + CHROME_COLS)
        region = view._region
        region.set_status(message)
        await self.pilot.pause()
        line = region.query_one("#region-status", Static)
        at_floor = _painted_text(line)
        self.assertEqual(len(at_floor), REGION_MIN_COLS - 2,
                         f"the floor's usable width moved: {at_floor!r}")
        self.assertTrue(at_floor.endswith("…"), at_floor)
        # grow the dock: the SAME message must paint longer than the old constant
        await self._dock_at(view, 200)
        region.set_status(message)
        await self.pilot.pause()
        at_wide = _painted_text(line)
        self.assertGreater(len(at_wide), 38,
                           f"the clip followed the constant, not the box: {at_wide!r}")
        self.assertLessEqual(len(at_wide), line.content_region.width)
        self.assertEqual(at_wide, message[: len(at_wide) - 1] + "…",
                         "one line, folded, clipped — never wrapped, never grown (§9)")

    async def test_the_resize_reclips_a_line_set_while_the_dock_was_narrow(self) -> None:
        """The `on_resize` half: set the line while the dock is at its floor, THEN grow it. The
        painted strip must follow the new box — the clip is a property of the box, not of the
        moment the message arrived."""
        from nhsd.wm.geometry import CHROME_COLS
        view = await self._open_editor(name="reclip.txt")
        await self._dock_at(view, AI_REGION_MIN_COLS + CHROME_COLS)
        region = view._region
        region.set_status("status line set while the dock was at its floor and long enough to clip")
        await self.pilot.pause()
        line = region.query_one("#region-status", Static)
        self.assertEqual(len(_painted_text(line)), REGION_MIN_COLS - 2)
        await self._dock_at(view, 200)
        self.assertGreater(len(_painted_text(line)), REGION_MIN_COLS - 2,
                           "on_resize did not re-clip: the wide dock still shows the old cut")

    async def test_the_chat_panel_floor_is_the_dock_floor_it_lives_in(self) -> None:
        """AI-4 resolved the exported-but-unread `AI_PANEL_MIN_COLS` (brief option (a)): it now
        STATES the box the panel actually gets inside the dock — `REGION_MIN_COLS` minus the
        region's `padding: 0 1` — and the measurement agrees with it, which the old 48 never did."""
        from nhsd.wm.geometry import CHROME_COLS
        self.assertEqual(AI_PANEL_MIN_COLS, REGION_MIN_COLS - 2,
                         "the panel's box is the dock's floor minus the region's padding")
        view = await self._open_editor(name="panel.txt")
        await self._dock_at(view, AI_REGION_MIN_COLS + CHROME_COLS, mode=MODE_CHAT)
        panel = view._region.query_one(AiChatPanel)
        self.assertEqual(panel.region.width, AI_PANEL_MIN_COLS)
        self.assertLess(panel.query_one("#ai-answer").content_region.width, AI_PANEL_MIN_COLS,
                        "the panel's own content is narrower than its box: not 48, not 40")


# -- AI-4: the blurred frame stops going black ------------------------------------------------------


def _painted_text(widget) -> str:
    """Row 0 of what the widget actually paints, trailing blanks removed — `render_lines`, the
    same strip the compositor consumes and the one `_visible_text` above reads for labels."""
    from textual.geometry import Region as Rect
    rect = widget.region
    lines = widget.render_lines(Rect(0, 0, rect.width, rect.height))
    return "".join(seg.text for seg in lines[0]).rstrip()


def _cell_colour(widget, row: int = 0) -> str:
    """One canonical spelling of the colour painted at the first styled cell of a widget-local
    row: `ansiN` on the 8-colour tier, `#rrggbb` on the full-colour one. `render_lines` — the
    §0 P6/P18 class of evidence, never a stylesheet string. `"unpainted"` when the widget has no
    box at all (a hidden subtree): that is a fact a colour assertion must not silently read."""
    from textual.geometry import Region as Rect
    rect = widget.region
    if rect.width <= 0 or rect.height <= 0:
        return "unpainted"
    lines = widget.render_lines(Rect(0, 0, rect.width, rect.height))
    if len(lines) <= row:
        return "unpainted"
    for seg in lines[row]:
        style = seg.style
        colour = None if style is None else style.color
        if colour is None:
            continue
        if colour.type.name == "STANDARD":
            return f"ansi{colour.number}"
        if colour.type.name == "TRUECOLOR":
            return colour.get_truecolor().hex.lower()
        return colour.type.name.lower()
    return "uncoloured"


def _theme_colour(value: str) -> str:
    """A theme's generated variable in the same canonical spelling `_cell_colour` returns."""
    from textual.color import Color

    colour = Color.parse(value)
    if colour.ansi is not None:
        return f"ansi{colour.ansi}"
    return colour.hex.lower()


class RegionBlurredFrameCase(RegionCaseBase):
    """The owner's "when I click away, the text and borders turn black", pinned at the paint.

    The dock's inner frames are `TextArea`/scroll boxes whose CSS resolves to `$border-blurred`
    when they do not hold the keyboard. That variable used to be the invisible end of the palette:
    `ansi_black` (colour 0) on the 8-colour tier, and `surface.darken(0.025)` = `#191919` on a
    `#1e1e1e` ground on the truecolour one. These legs open the dock, focus the composer, move the
    keyboard to the document, and read the CELLS: the blurred frame must be the theme's
    `border-blurred`, must not be the surface, and the focused frame must be exactly what it was
    (`$border`) — the focus signal IS the change, so both ends stay readable.

    Deliberately no `test_` method on this base: the two tier subclasses own the legs, so the
    tier is decided by the harness that built the app, never by a mid-test mutation.
    """

    size = (140, 30)

    async def _open_inline(self, name: str):
        view = await self._open_editor(name=name)
        record = self.workspace.window_manager.record_for_app("editor")
        self._size_window(record, 140, 26)
        await self.pilot.pause()
        await self.pilot.press("f5")
        for _ in range(20):
            await self.pilot.pause()
            if view._region.mode == MODE_INLINE:
                break
        self.assertEqual(view._region.mode, MODE_INLINE, "the dock did not open")
        return view, view._region

    async def _check_blur(self) -> None:
        """The INLINE door: the composer's own frame, focused then blurred."""
        view, region = await self._open_inline("blur.txt")
        ask = region.query_one("#region-ask", AiComposer)
        generated = self.app.current_theme.to_color_system().generate()
        blurred = _theme_colour(generated["border-blurred"])
        focused = _theme_colour(generated["border"])
        surface = _theme_colour(generated["surface"])
        self.assertNotEqual(blurred, focused,
                            "blurred == focused: the focus state would have no colour cue at all")
        self.assertNotEqual(blurred, surface,
                            "the blurred colour equals the surface: invisible, which is the defect")

        # 1. keyboard IN the composer: its frame is the theme's focused colour.
        ask.load_text("uppercase it")
        ask.focus()
        for _ in range(10):
            await self.pilot.pause()
        self.assertEqual(_cell_colour(ask), focused,
                         "the focused composer frame is no longer $border — the focus signal moved")

        # 2. keyboard MOVED to the document: the frame goes to the theme's blurred colour —
        # readable, and not the surface. This is the owner's exact repro.
        view.area.focus()
        for _ in range(12):
            await self.pilot.pause()
        self.assertEqual(_cell_colour(ask), blurred,
                         f"the blurred composer frame is {_cell_colour(ask)}, not the theme's "
                         f"{blurred} — the black-frame defect is back")
        self.assertNotEqual(_cell_colour(ask), surface)
        self.assertNotEqual(_cell_colour(ask), focused)

    async def _check_the_chat_answer_frame(self) -> None:
        """The CHAT door: `#ai-answer` carries the same `border: tall $border-blurred` → `:focus`
        `$border` pair (chunk AI-2's visible-focus affordance, `ai_chat.py:183`), and AI-4 had to
        leave that rule working while making the blurred end readable."""
        view = await self._open_editor(name="blur3.txt")
        record = self.workspace.window_manager.record_for_app("editor")
        self._size_window(record, 140, 26)
        await self.pilot.pause()
        await self.pilot.press("f9")
        for _ in range(20):
            await self.pilot.pause()
            if view._region.mode == MODE_CHAT:
                break
        self.assertEqual(view._region.mode, MODE_CHAT, "the chat door did not open")
        panel = view._ai_panel
        answer = panel.query_one("#ai-answer", AiAnswerScroll)
        prompt = panel.query_one("#ai-prompt", AiComposer)
        generated = self.app.current_theme.to_color_system().generate()
        blurred = _theme_colour(generated["border-blurred"])
        focused = _theme_colour(generated["border"])

        prompt.focus()
        for _ in range(10):
            await self.pilot.pause()
        self.assertEqual(_cell_colour(prompt), focused, "the focused chat composer lost $border")
        self.assertEqual(_cell_colour(answer), blurred,
                         "the unfocused answer pane is not the theme's blurred colour")
        answer.focus()
        for _ in range(10):
            await self.pilot.pause()
        self.assertEqual(_cell_colour(answer), focused,
                         "the :focus rule on #ai-answer stopped lighting it — AI-4 touched the "
                         "blurred colour, not the focus state")
        self.assertEqual(_cell_colour(prompt), blurred)

    async def _check_the_non_colour_cues(self) -> None:
        """§14: colour is never the only cue. On the BLURRED frame the box still paints, its
        `border_title`/`border_subtitle` words still paint, and the typed text survives — the
        three signals that carry the state with no hue at all."""
        from textual.geometry import Region as Rect
        view, region = await self._open_inline("blur2.txt")
        ask = region.query_one("#region-ask", AiComposer)
        ask.load_text("uppercase it")
        ask.focus()
        for _ in range(10):
            await self.pilot.pause()
        view.area.focus()
        for _ in range(12):
            await self.pilot.pause()
        width, painted = _visible_text(ask)
        self.assertGreater(width, 0, "the blurred frame stopped painting at all")
        self.assertIn("Describethechange", painted.replace(" ", ""),
                      f"the blurred frame lost its title: {painted!r}")
        self.assertIn("ctrl+gsends", painted.replace(" ", ""),
                      f"the blurred frame lost its subtitle: {painted!r}")
        rect = ask.region
        body = "".join(seg.text for seg in
                       ask.render_lines(Rect(0, 0, rect.width, rect.height))[1])
        self.assertIn("uppercase it", body,
                      "the typed text went with the border colour — the owner's other half")


class RegionBlurredFrameStandardTest(RegionBlurredFrameCase):
    """The tier the owner actually lives in — 8 colours (`TERM=xterm`, docs §0n). His complaint,
    leg by leg: `border-blurred` is colour 8 here, not colour 0."""

    color_system = "standard"

    async def test_the_blurred_frame_paints_the_theme_colour(self) -> None:
        await self._check_blur()

    async def test_the_chat_answer_frame_blurs_and_focuses_too(self) -> None:
        await self._check_the_chat_answer_frame()

    async def test_the_blurred_frame_keeps_its_words(self) -> None:
        await self._check_the_non_colour_cues()

    async def test_the_ansi_floor_is_not_the_invisible_end(self) -> None:
        """The FLOOR a theme that says nothing inherits: colour 8 both grounds, never the palette
        end that made the frame vanish. A third-party theme cannot resurrect the black frame by
        silence, because the table it falls back on is this one."""
        from nhsd.services.theme import ANSI_VARIABLES_DARK, ANSI_VARIABLES_LIGHT

        for table, ground in ((ANSI_VARIABLES_DARK, "dark"), (ANSI_VARIABLES_LIGHT, "light")):
            with self.subTest(ground=ground):
                self.assertEqual(table["border-blurred"], "ansi_bright_black")
                self.assertNotIn(table["border-blurred"],
                                 ("ansi_black", "ansi_white", "ansi_bright_white"))
                # and it stays distinct from the focused frame's colour on the same ground
                self.assertNotEqual(table.get("border", "ansi_magenta"),
                                    table["border-blurred"])


class RegionBlurredFrameTruecolorTest(RegionBlurredFrameCase):
    """The full-colour tier, where the same variable came from `surface.darken(0.025)` — not
    literally black, and just as unreadable (a 4-level delta from the ground)."""

    color_system = "truecolor"

    async def test_the_blurred_frame_paints_the_theme_colour(self) -> None:
        await self._check_blur()

    async def test_the_chat_answer_frame_blurs_and_focuses_too(self) -> None:
        await self._check_the_chat_answer_frame()

    async def test_the_blurred_frame_keeps_its_words(self) -> None:
        await self._check_the_non_colour_cues()


# -- modes ----------------------------------------------------------------------------------------


class RegionModesTest(RegionCaseBase):

    async def test_f5_then_f9_switches_modes_and_cancels_the_inline_worker(self) -> None:
        in_flight: list = []
        self._enable_ai()
        with self._serve(self._router(chat_delay=3.0, in_flight=in_flight)):
            view = await self._open_editor()
            await self.pilot.press("f5")
            self.assertEqual(view._region.mode, MODE_INLINE)
            await self._send(view._region, "slow ask")
            self.assertTrue(await wait_until(lambda: bool(in_flight), self.pilot, timeout=8))
            await self.pilot.press("f9")
            self.assertEqual(view._region.mode, MODE_CHAT)
            await self._wait_idle(view)
            self.assertFalse(view._inline_busy, "the switched-away ask is not parked busy")
            self.assertFalse(view._region.proposal_pending)

    async def test_f9_then_f5_switches_modes_and_cancels_the_chat_worker(self) -> None:
        in_flight: list = []
        self._enable_ai()
        with self._serve(self._router(reply="later", chat_delay=3.0, in_flight=in_flight)):
            view = await self._open_editor()
            await self.pilot.press("f9")
            panel = view._ai_panel
            prompt = panel.query_one("#ai-prompt", AiComposer)  # AI-2 retarget (named, mechanical)
            prompt.load_text("hang")
            prompt.post_message(AiComposer.SendRequested(prompt))
            self.assertTrue(await wait_until(lambda: bool(in_flight), self.pilot, timeout=8))
            self.assertTrue(panel.busy)
            await self.pilot.press("f5")
            self.assertEqual(view._region.mode, MODE_INLINE)
            await self._wait_idle(view)
            self.assertFalse(view._ai_busy)
            self.assertFalse(panel.busy, "the panel's busy latch died with the switch")

    async def test_the_same_key_toggles_the_region_closed_from_either_mode(self) -> None:
        view = await self._open_editor()
        for key, mode in (("f5", MODE_INLINE), ("f9", MODE_CHAT)):
            await self.pilot.press(key)
            self.assertEqual(view._region.mode, mode, key)
            await self.pilot.press(key)
            self.assertTrue(await wait_until(lambda: view._region.mode is None,
                                             self.pilot, timeout=5), key)
            self.assertFalse(view._region.display, key)

    async def test_esc_in_the_region_closes_it_and_stops_the_work(self) -> None:
        in_flight: list = []
        self._enable_ai()
        with self._serve(self._router(chat_delay=3.0, in_flight=in_flight)):
            view = await self._open_editor()
            await self.pilot.press("f5")
            await self._send(view._region, "esc me")
            self.assertTrue(await wait_until(lambda: bool(in_flight), self.pilot, timeout=8))
            await self.pilot.press("escape")  # focus is the ask composer; the region's esc wins
            self.assertTrue(await wait_until(lambda: view._region.mode is None,
                                             self.pilot, timeout=5))
            await self._wait_idle(view)
            self.assertFalse(view._inline_busy)

    async def test_a_closed_region_wipes_both_doors_for_the_next_opener(self) -> None:
        self._enable_ai()
        with self._serve(self._router()):
            view = await self._open_editor()
            await self.pilot.press("f9")
            panel = view._ai_panel
            prompt = panel.query_one("#ai-prompt", AiComposer)  # AI-2 retarget (named, mechanical)
            prompt.load_text("ask")
            prompt.post_message(AiComposer.SendRequested(prompt))
            self.assertTrue(await wait_until(lambda: panel.response_text == "```python\nBRAVO\n```",
                                             self.pilot, timeout=8))
            await self.pilot.press("f9")  # close
            self.assertTrue(await wait_until(lambda: view._region.mode is None,
                                             self.pilot, timeout=5))
            self.assertEqual(panel.response_text, "", "close clears the surface (B1 fresh-open)")
            self.assertEqual(panel.note_kind, "", "and the note line")

    async def test_opening_the_region_wider_than_the_floor_never_refuses(self) -> None:
        """The positive half of the floor at the DESKTOP minimum (80x24): the default window
        inside a floor-size screen is below the dock floor, and a full-width window is above —
        both answers must be decisive, no third state."""
        view = await self._open_editor()
        record = self.workspace.window_manager.record_for_app("editor")
        self._size_window(record, 96, 22)
        await self.pilot.pause()
        await self.pilot.press("f9")
        self.assertEqual(view._region.mode, MODE_CHAT)


# -- the inline flow inside the region --------------------------------------------------------------


class RegionInlineFlowTest(RegionCaseBase):

    async def test_send_key_in_the_instruction_composer_sends_the_framed_request(self) -> None:
        # AI-2 retarget (named, renamed with the door it pins — the record counts it): the
        # chord is `ctrl+g` now, Enter being the newline. Every framing/timeout/body
        # assertion below is E's, unchanged.
        calls: list = []
        self._enable_ai()
        with self._serve(self._router(calls=calls)):
            view = await self._open_editor()
            view.area.move_cursor((1, 2))
            await self.pilot.press("f5")
            await self._send(view._region, "uppercase the line")
            region = await self._proposed(view)
            chats = [c for c in calls if c[0].full_url.endswith("/api/chat")]
            self.assertEqual(len(chats), 1)
            request, timeout = chats[-1]
            body = json.loads(request.data.decode("utf-8"))
            self.assertEqual(timeout, 60.0, "the inline 60 s bound, unchanged by E")
            self.assertEqual(body["options"],
                             {"num_predict": self.workspace.context.config.ai.num_predict})
            roles = [m["role"] for m in body["messages"]]
            self.assertEqual(roles, ["system", "user"])
            user = body["messages"][1]["content"]
            self.assertIn("BEGIN TEXT TO REPLACE", user)
            self.assertIn("uppercase the line", user)
            self.assertIn("bravo", user)
            self.assertTrue(region.proposal_pending)
            self.assertEqual(view.area.text, SAMPLE, "the answer alone changed nothing")
            self.assertFalse(view.dirty)
            self.assertEqual(region.query_one("#region-diff-lines", Static).content.plain
                             .count("+BRAVO"), 1)

    async def test_capture_happens_at_send_time_not_at_open(self) -> None:
        """E moved B2's prompt-step into the region, so the pin is taken when the send chord
        is pressed (AI-2 wording: the chord is `ctrl+g`, Enter being a newline now):
        typing AFTER opening must be inside the captured text, and the apply must NOT refuse."""
        self._enable_ai()
        with self._serve(self._router()):
            view = await self._open_editor()
            await self.pilot.press("f5")
            view.area.focus()
            self.assertTrue(await wait_until(lambda: self.app.focused is view.area,
                                             self.pilot, timeout=5))
            await self.pilot.press("!")          # the buffer moves AFTER the region opened
            drifted = view.area.text
            self.assertIn("!", drifted)
            region = view._region
            ask = region.query_one("#region-ask", AiComposer)  # AI-2 retarget (named, mechanical)
            ask.focus()
            await self.pilot.pause()
            ask.load_text("upper it")
            ask.post_message(AiComposer.SendRequested(ask))
            await self._proposed(view)
            notes = len(view.notes)
            await self.pilot.press("a")          # same key -> the shared handler
            self.assertTrue(await wait_until(lambda: view.area.text != drifted,
                                             self.pilot, timeout=6))
            self.assertEqual(len(view.notes), notes, "a send-time pin cannot be stale at apply")

    async def test_apply_button_and_a_key_drive_the_same_apply_path(self) -> None:
        self._enable_ai()
        # context radius 0 so each capture is ONE line: two asks, two different lines, two
        # applies — the shape must let the two paths be told apart from the text alone.
        self.workspace.context.config.ai.inline_context_lines = 0
        with self._serve(self._router()):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))
            await self.pilot.press("f5")
            await self._send(view._region, "one")
            region = await self._proposed(view)
            region.query_one("#region-apply", Button).press()  # the mouse path
            self.assertTrue(await wait_until(lambda: view.area.text == "alpha\nBRAVO\ncharlie\n",
                                             self.pilot, timeout=6),
                            f"the Apply button did not run the apply: {view.area.text!r}")
            self.assertFalse(region.proposal_pending)
            # key path on a second ask, same expectations
            view.area.move_cursor((0, 1))
            await self._send(region, "two")
            await self._proposed(view)
            await self.pilot.press("a")
            self.assertTrue(await wait_until(
                lambda: view.area.text == "BRAVO\nBRAVO\ncharlie\n", self.pilot, timeout=6),
                f"the a key did not apply: {view.area.text!r}")

    async def test_reject_button_and_r_key_drive_the_same_no_op(self) -> None:
        self._enable_ai()
        with self._serve(self._router()):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))
            await self.pilot.press("f5")
            await self._send(view._region, "one")
            region = await self._proposed(view)
            held = view.area.text
            region.query_one("#region-reject", Button).press()
            await self.pilot.pause()
            self.assertEqual(view.area.text, held, "Reject left the buffer alone")
            self.assertFalse(region.proposal_pending)
            self.assertFalse(view.dirty, "a rejected proposal never dirties")
            await self._send(region, "two")
            await self._proposed(view)
            await self.pilot.press("r")
            await self.pilot.pause()
            self.assertEqual(view.area.text, held, "r left the buffer alone too")
            self.assertFalse(region.proposal_pending)

    async def test_one_undo_reverses_the_whole_apply_and_the_apply_dirties(self) -> None:
        self._enable_ai()
        with self._serve(self._router()):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))
            await self.pilot.press("f5")
            await self._send(view._region, "uppercase the buffer")
            region = await self._proposed(view)
            self.assertFalse(view.dirty, "nothing dirties before the decision")
            batches_before = len(view.area.history.undo_stack)
            await self.pilot.press("a")
            self.assertTrue(await wait_until(lambda: view.area.text != SAMPLE,
                                             self.pilot, timeout=6))
            self.assertTrue(view.dirty, "an apply dirties exactly like typing")
            self.assertEqual(len(view.area.history.undo_stack), batches_before + 1,
                             "one apply is one undo batch")
            self.assertEqual(len(view.area.history.undo_stack[-1]), 1,
                             "the batch holds exactly one Edit")
            self.assertFalse(region.proposal_pending, "apply consumes the proposal")
            view.area.focus()
            self.assertTrue(await wait_until(lambda: self.app.focused is view.area,
                                             self.pilot, timeout=6))
            await self.pilot.press("ctrl+z")
            self.assertTrue(await wait_until(lambda: view.area.text == SAMPLE,
                                             self.pilot, timeout=6),
                            "one ctrl+z reverses one apply")

    async def test_apply_refuses_after_any_change_and_names_the_fix(self) -> None:
        # AI-2 retarget (named, strength kept, §0e's Event-gate method): the E-era wait polled
        # the TRANSIENT busy window, and a whole round trip can land before the first poll (the
        # two misses this chunk measured on this box: 343 s and 502 s module runs). The gate
        # holds the answer ON THE WIRE until the drift is provably in the buffer — the refusal
        # assertions below are E's, unchanged, and "after ANY change" is now proven against a
        # request that is certainly still in flight.
        in_flight: list = []
        gate = threading.Event()
        self.addCleanup(gate.set)  # never strand the opener thread on a failed assert
        self._enable_ai()
        with self._serve(self._router(in_flight=in_flight, gate=gate)):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))
            await self.pilot.press("f5")
            await self._send(view._region, "uppercase bravo")
            self.assertTrue(await wait_until(lambda: bool(in_flight), self.pilot, timeout=15),
                            "the request never reached the wire")
            self.assertTrue(view._inline_busy, "the latch is up while the gate holds the answer")
            view.area.insert("!", (0, 0))       # drift while the request runs (gated: certain)
            gate.set()
            drifted = view.area.text
            region = await self._proposed(view)
            notes = len(view.notes)
            await self.pilot.press("a")
            await self.pilot.pause()
            self.assertEqual(view.area.text, drifted, "a stale proposal never lands")
            self.assertEqual(len(view.notes), notes + 1, "one clear notification")
            self.assertTrue(any("changed" in n.lower() and "f5" in n for n in view.notes),
                            view.notes[-1:])
            self.assertFalse(region.proposal_pending, "the refusal consumed the proposal")

    async def test_a_typed_in_the_instruction_field_is_a_letter_not_an_apply(self) -> None:
        # The P2 absorption rule inside the region: the focused composer eats printables, so the
        # priority a/r can fire only when the region holds the keyboard WITHOUT the field
        # focused — typing an instruction containing 'a' must not touch the buffer.
        self._enable_ai()
        with self._serve(self._router()):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))
            await self.pilot.press("f5")
            await self._send(view._region, "ask")
            await self._proposed(view)
            region = view._region
            ask = region.query_one("#region-ask", AiComposer)  # AI-2 retarget (named)
            ask.focus()
            await self.pilot.pause()
            held = view.area.text
            await self.pilot.press("a", "p", "p", "l")
            await self.pilot.pause()
            self.assertEqual(view.area.text, held, "printables typed, nothing applied")

    async def test_the_timeout_line_names_loading_as_the_cause(self) -> None:
        server = _stall()
        server.start()
        self.addCleanup(server.stop)
        config = self.workspace.context.config
        config.ai.enabled = True
        config.ai.model = "q:1"
        config.ai.base_url = f"http://127.0.0.1:{server.port}"
        with mock.patch.object(ai, "INLINE_REQUEST_TIMEOUT_SECONDS", 0.3):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))
            await self.pilot.press("f5")
            await self._send(view._region, "stall for me")
            self.assertTrue(await wait_until(lambda: len(view.notes) >= 1, self.pilot, timeout=10),
                            "no notification arrived for a timed-out inline request")
        self.assertTrue(any("loading" in n.lower() for n in view.notes), view.notes)
        status = view._region.query_one("#region-status", Static)
        # 38 visible columns clip the sentence HONESTLY (fit's ellipsis is the tail marker):
        # the status must carry the same sentence's head, the notification the whole why.
        self.assertIn("model did not respond in time", str(status.content),
                      f"region status says something else: {str(status.content)!r}")
        self.assertFalse(view._inline_busy)
        self.assertFalse(view._region.proposal_pending)

    async def test_an_unreachable_endpoint_reports_instead_of_crashing(self) -> None:
        self._enable_ai(base_url="http://127.0.0.1:9")   # real transport, instant refuse
        view = await self._open_editor()
        view.area.move_cursor((1, 1))
        await self.pilot.press("f5")
        await self._send(view._region, "unreachable please")
        self.assertTrue(await wait_until(lambda: len(view.notes) >= 1, self.pilot, timeout=10))
        self.assertTrue(any("127.0.0.1:9" in n for n in view.notes), view.notes)
        self.assertFalse(view._region.proposal_pending)

    async def test_the_editor_keeps_working_while_the_request_runs(self) -> None:
        # AI-2 retarget (named, strength kept): same Event-gate hardening as the refusal test —
        # "while the request runs" is now a gated fact, not a sleep the pilot may step over.
        calls: list = []
        in_flight: list = []
        gate = threading.Event()
        self.addCleanup(gate.set)
        self._enable_ai()
        with self._serve(self._router(in_flight=in_flight, gate=gate, calls=calls)):
            view = await self._open_editor()
            view.area.move_cursor((0, 1))
            await self.pilot.press("f5")
            await self._send(view._region, "first")
            self.assertTrue(await wait_until(lambda: bool(in_flight), self.pilot, timeout=10),
                            "the first ask never reached the wire")
            self.assertTrue(view._inline_busy, "the latch is up while the request runs")
            await self._send(view._region, "second while busy")   # the field is mute while busy
            await self.pilot.pause()
            chats = [c for c in calls if c[0].full_url.endswith("/api/chat")]
            self.assertEqual(len(chats), 1, "a second send while one runs asks nothing")
            view.area.insert("Z", (2, 7))
            await self.pilot.pause()
            self.assertIn("charlieZ", view.area.text, "the buffer takes edits mid-request")
            gate.set()
            await self._proposed(view)
            await self.pilot.press("r")
            await self.pilot.pause()

    async def test_the_chat_insert_seam_still_lands_host_side_in_the_region(self) -> None:
        """Task 5's clause, pinned: chat behaviour is B1's exactly — Insert places the RAW
        answer at the cursor through the view's door (no fence-stripping in chat; that rule
        belongs to inline), one undo."""
        self._enable_ai()
        with self._serve(self._router(reply="A\nB")):
            view = await self._open_editor()
            await self.pilot.press("f9")
            panel = view._ai_panel
            prompt = panel.query_one("#ai-prompt", AiComposer)  # AI-2 retarget (named, mechanical)
            prompt.load_text("ask")
            prompt.post_message(AiComposer.SendRequested(prompt))
            self.assertTrue(await wait_until(lambda: panel.response_text == "A\nB",
                                             self.pilot, timeout=8))
            view.area.focus()
            view.area.move_cursor((0, 5))
            await self.pilot.pause()
            panel.post_message(AiChatPanel.InsertRequested())
            self.assertTrue(await wait_until(lambda: view.area.text.startswith("alphaA\nB"),
                                             self.pilot, timeout=5), view.area.text)
            view.area.focus()
            self.assertTrue(await wait_until(lambda: self.app.focused is view.area,
                                             self.pilot, timeout=6))
            await self.pilot.press("ctrl+z")
            self.assertTrue(await wait_until(lambda: view.area.text == SAMPLE,
                                             self.pilot, timeout=5), "one undo, unchanged")


# -- the multiline composer (chunk AI-2, items 1 + 2) -----------------------------------------------


class RegionComposerTest(RegionCaseBase):
    """AI-2, pinned on the inline door: Enter is a newline, the ruled `ctrl+g` chord sends
    the WHOLE buffer, a tall paste is named instead of silently cut, and the composer's own
    frame says so (owner rulings, docs/ai-integration.md §0k)."""

    async def test_enter_in_the_composer_inserts_a_newline_and_never_sends(self) -> None:
        calls: list = []
        self._enable_ai()
        with self._serve(self._router(calls=calls)):
            view = await self._open_editor()
            await self.pilot.press("f5")
            ask = view._region.query_one("#region-ask", AiComposer)
            ask.focus()
            await self.pilot.pause()
            await self.pilot.press("f", "i", "x", "enter", "i", "t")
            await self.pilot.pause()
            self.assertEqual(ask.text, "fix\nit", "enter lands a newline in the buffer")
            self.assertIsNone(view._inline, "and asks nothing (the old door is CLOSED)")
            self.assertEqual([c for c in calls if c[0].full_url.endswith("/api/chat")], [])

    async def test_ctrl_g_sends_the_multiline_instruction_verbatim(self) -> None:
        """The full buffer crosses the seam intact — newlines kept, strip as B2 ruled — and
        reaches the request body inside the data block, not just the message."""
        calls: list = []
        self._enable_ai()
        with self._serve(self._router(calls=calls)):
            view = await self._open_editor()
            await self.pilot.press("f5")
            await self._send(view._region, "make it\nbetter, please")
            self.assertTrue(await wait_until(lambda: bool(calls), self.pilot, timeout=8))
            request = [c for c in calls if c[0].full_url.endswith("/api/chat")][-1][0]
            body = json.loads(request.data.decode())
            user = [m for m in body["messages"] if m["role"] == "user"][-1]["content"]
            self.assertIn("make it\nbetter, please", user,
                          "the pasted/typed newline reaches the wire verbatim")
            ask = view._region.query_one("#region-ask", AiComposer)
            self.assertEqual(ask.text, "", "the field is ready for the next one (B2 rule)")

    async def test_a_tall_paste_is_named_on_the_status_line(self) -> None:
        """Item 1's honesty clause: the composer shows `COMPOSER_ROWS` rows; a taller paste
        says so on the region's one-line machinery instead of hiding what landed (the silent
        `Input` cut is what started this hunt).

        AI-3 retarget (named, strength kept): the paste used to be delivered by calling
        `await ask._on_paste(...)` directly, which runs ONE MRO handler and so could not see
        the double insert. It now travels the app's own routing
        (`tests.helpers.paste_through_app`). Same text, same assertions."""
        self._enable_ai()
        with self._serve(self._router()):
            view = await self._open_editor()
            await self.pilot.press("f5")
            ask = view._region.query_one("#region-ask", AiComposer)
            ask.focus()
            await self.pilot.pause()
            await paste_through_app(self.app, self.pilot, ask, "a\nb\nc\nd")
            self.assertEqual(ask.text, "a\nb\nc\nd")
            status = view._region.query_one("#region-status", Static)
            plain = status.content if isinstance(status.content, str) else status.content.plain
            self.assertIn("pasted 4 lines", plain, f"status line: {plain!r}")

    # -- AI-3: the two measured paste defects, pinned through real dispatch ----------------

    async def test_a_pasted_block_lands_exactly_once(self) -> None:
        """DEFECT 1 on the inline door. One `events.Paste` used to insert the block twice,
        because `AiComposer._on_paste` called `await super()._on_paste(event)` while
        `MessagePump._get_dispatch_methods` already dispatches the inherited
        `TextArea._on_paste` as its own MRO handler. Measured on both clients
        (`logs/capture-owner-putty2-*.jsonl`, `logs/capture-owner-wt-*.jsonl`): the inline
        composer went 1 → 6 → 11 lines from a single paste."""
        view = await self._open_editor()
        await self.pilot.press("f5")
        ask = view._region.query_one("#region-ask", AiComposer)
        ask.focus()
        await self.pilot.pause()
        await paste_through_app(self.app, self.pilot, ask, CANARY_BLOCK)
        self.assertEqual(ask.text, CANARY_BLOCK, "the block landed ONCE")
        self.assertEqual(ask.text.count("CANARY-1"), 1, "no second copy back-to-back")
        self.assertEqual(ask.document.line_count, 6, "six lines, not eleven")
        status = view._region.query_one("#region-status", Static)
        plain = status.content if isinstance(status.content, str) else status.content.plain
        self.assertIn("pasted 6 lines", plain, f"status line: {plain!r}")

    async def test_a_cr_paste_lands_once_and_still_names_itself(self) -> None:
        """DEFECT 2 on the inline door, in the Windows Terminal shape (measured: PuTTY sends
        LF, WT sends CR). The old `count("\\n") + 1` read a 6-line CR paste as one line, so
        the status line stayed silent while the document grew to six lines."""
        view = await self._open_editor()
        await self.pilot.press("f5")
        ask = view._region.query_one("#region-ask", AiComposer)
        ask.focus()
        await self.pilot.pause()
        cr = CANARY_BLOCK.replace("\n", "\r")
        self.assertEqual(cr.count("\n"), 0, "the WT shape really has no LF byte")
        await paste_through_app(self.app, self.pilot, ask, cr)
        self.assertEqual(ask.text, CANARY_BLOCK, "CR normalises to the same buffer, once")
        self.assertEqual(ask.text.count("CANARY-1"), 1)
        status = view._region.query_one("#region-status", Static)
        plain = status.content if isinstance(status.content, str) else status.content.plain
        self.assertIn("pasted 6 lines", plain, f"status line: {plain!r} (defect 2)")

    async def test_a_crlf_paste_lands_once_and_still_names_itself(self) -> None:
        """The third wire shape on the inline door: two bytes per break must not read as two
        lines per break, and must not double the insert."""
        view = await self._open_editor()
        await self.pilot.press("f5")
        ask = view._region.query_one("#region-ask", AiComposer)
        ask.focus()
        await self.pilot.pause()
        await paste_through_app(self.app, self.pilot, ask, CANARY_BLOCK.replace("\n", "\r\n"))
        self.assertEqual(ask.text, CANARY_BLOCK, "CRLF normalises to the same buffer, once")
        self.assertEqual(ask.text.count("CANARY-1"), 1)
        status = view._region.query_one("#region-status", Static)
        plain = status.content if isinstance(status.content, str) else status.content.plain
        self.assertIn("pasted 6 lines", plain, f"status line: {plain!r}")

    async def test_a_single_line_paste_lands_once_and_stays_silent(self) -> None:
        """The short-paste leg on the inline door: one copy, and no status write — the note
        threshold is `lines > COMPOSER_ROWS`, unchanged by AI-3."""
        view = await self._open_editor()
        await self.pilot.press("f5")
        ask = view._region.query_one("#region-ask", AiComposer)
        ask.focus()
        await self.pilot.pause()
        await paste_through_app(self.app, self.pilot, ask, "one line only")
        self.assertEqual(ask.text, "one line only")
        self.assertEqual(ask.document.line_count, 1)
        status = view._region.query_one("#region-status", Static)
        plain = status.content if isinstance(status.content, str) else status.content.plain
        self.assertNotIn("pasted", plain, f"status line: {plain!r}")

    async def test_the_inline_composer_frame_names_the_send_key(self) -> None:
        view = await self._open_editor()
        await self.pilot.press("f5")
        ask = view._region.query_one("#region-ask", AiComposer)
        self.assertIn("ctrl+g", ask.border_subtitle, "discoverability on the composer itself")
        self.assertIn("Describe the change", ask.border_title, "the blank field still reads")
        # AI-2 review (owner task 2b): PAINT-level, not just set — the chord must actually
        # render on the composer's own frame (its bottom border row), or discoverability is
        # only today's accident. `render_lines` takes a crop in the WIDGET's own space (the
        # sweep helper builds it the same way; passing the screen-offset region yields empty).
        painted = "".join(s.text for s in ask.render_lines(
            Region(0, 0, ask.region.width, ask.region.height)))
        self.assertIn("ctrl+g", painted,
                      "the send chord is painted on the composer frame, not merely set")

    async def test_composer_edits_never_dirty_the_document(self) -> None:
        """AI-2 review, owner task 3 — the NAMED pin for deviation 7. The guard at
        `view.py on_text_area_changed` (`event.control is self.area`) is what keeps the
        composers' bubbling `TextArea.Changed` from dirtying the DOCUMENT; the bug was found
        live (close_window began returning False behind a dirty-veto the composer had created)
        and a future refactor must fail THIS test, not a user's close. Both doors type and
        paste; dirty stays False and close succeeds WITHOUT the veto — then a real document
        edit still dirties (the guard SCOPES, it never disables). AI-3 retargets the paste
        step to real app dispatch (`paste_through_app`); no assertion moved."""
        self._enable_ai()
        with self._serve(self._router()):
            view = await self._open_editor()
            # inline door: typing and a tall paste
            await self.pilot.press("f5")
            ask = view._region.query_one("#region-ask", AiComposer)
            ask.focus()
            await self.pilot.pause()
            await self.pilot.press("t", "y", "p", "e")
            await paste_through_app(self.app, self.pilot, ask, "a\nb\nc\nd")
            await self.pilot.pause()
            self.assertFalse(view.dirty, "composer typing must not dirty the document")
            # chat door: typing
            await self.pilot.press("f9")
            prompt = view._ai_panel.query_one("#ai-prompt", AiComposer)
            prompt.focus()
            await self.pilot.pause()
            await self.pilot.press("c", "h", "a", "t")
            await self.pilot.pause()
            self.assertFalse(view.dirty, "the chat composer must not dirty it either")
            self.assertFalse(view._ai_panel.busy, "and none of it asked the model anything")
            # the live regression, pinned: close succeeds, no dirty-veto dialog
            record = self.workspace.window_manager.record_for_app("editor")
            self.assertTrue(self.workspace.close_window(record),
                            "no dirty-veto may rise from composer edits (deviation 7)")
            # control half: a REAL document edit still dirties through the same handler
            view2 = await self._open_editor(name="dirty-ctl.txt")
            view2.area.focus()
            await self.pilot.pause()
            await self.pilot.press("x")
            await self.pilot.pause()
            self.assertTrue(view2.dirty, "the guard scopes the document's own Changed, "
                                         "it does not silence it")


# -- the f9 answer viewport (chunk AI-2, item 3) -----------------------------------------------------


class RegionAnswerScrollTest(RegionCaseBase):
    """The parity fix, on the real desktop: the answer pane scrolls with the keyboard while
    it holds it (`ctrl+l` door, owner ruling), printables there cannot reach the desktop's
    priority `q`, and every close door still lands from inside it. The inline diff keeps its
    own posture — the shield is NOT shared, or `a`/`r` would be stripped from the region's
    table while the diff holds the keyboard."""

    async def test_the_arrival_note_names_the_scroll_door_when_it_is_needed(self) -> None:
        """Owner condition E: feedback without focus theft — the keyboard STAYS in the
        composer, and the note line says the answer landed and how to reach it."""
        self._enable_ai()
        with self._serve(self._router(reply="\n".join(f"row {n}" for n in range(40)))):
            view = await self._open_editor()
            await self.pilot.press("f9")
            panel = view._ai_panel
            await self.pilot.pause()  # show_mode's deferred focus lands on the composer (P4)
            prompt = panel.query_one("#ai-prompt", AiComposer)
            prompt.load_text("ask")
            await self.pilot.press("ctrl+g")
            self.assertTrue(
                await wait_until(lambda: panel.response_text.startswith("row 0"),
                                 self.pilot, timeout=8), "the answer never landed")
            self.assertIsInstance(self.app.focused, AiComposer, "no auto-focus on arrival")
            self.assertEqual(panel.note_kind, "ready")
            note = panel.query_one("#ai-note", Static)
            plain = note.content if isinstance(note.content, str) else note.content.plain
            self.assertIn("ctrl+l", plain, f"arrival note: {plain!r}")

    async def test_scroll_keys_move_the_answer_viewport_and_the_doors_still_close(self) -> None:
        self._enable_ai()
        with self._serve(self._router(reply="\n".join(f"row {n}" for n in range(80)))):
            view = await self._open_editor()
            await self.pilot.press("f9")
            panel = view._ai_panel
            await self.pilot.pause()  # show_mode's deferred focus lands on the composer (P4)
            prompt = panel.query_one("#ai-prompt", AiComposer)
            prompt.load_text("ask")
            await self.pilot.press("ctrl+g")
            self.assertTrue(
                await wait_until(lambda: panel.response_text.startswith("row 0"),
                                 self.pilot, timeout=8), "the answer never landed")
            await self.pilot.press("ctrl+l")
            await self.pilot.pause()
            answer = panel.query_one("#ai-answer", AiAnswerScroll)
            self.assertIs(self.app.focused, answer)
            await self.pilot.press("pagedown")
            await self.pilot.pause()
            self.assertGreater(answer.scroll_y, 0, "the answer viewport moves")
            await self.pilot.press("f5")  # the toggle still reaches the view from inside the pane
            await self.pilot.pause()
            self.assertEqual(view._region.mode, MODE_INLINE)
            await self.pilot.press("f9")
            await self.pilot.pause()
            self.assertEqual(view._region.mode, MODE_CHAT)
            await self.pilot.press("escape")  # and the close door, from wherever the keyboard sits
            await self.pilot.pause()
            self.assertTrue(await wait_until(lambda: view._region.mode is None,
                                             self.pilot, timeout=5))

    async def test_the_diff_is_not_the_shielded_pane(self) -> None:
        """Owner condition B, structural: the printable shield is scoped to the CHAT answer.
        The inline diff stays a plain `VerticalScroll`, so the region's priority `a`/`r` keep
        resolving while it holds the keyboard (Apply/Reject by key is pinned behaviourally in
        RegionInlineFlowTest)."""
        view = await self._open_editor()
        await self.pilot.press("f5")
        diff = view._region.query_one("#region-diff")
        self.assertIs(type(diff), VerticalScroll,
                      "the diff is the framework container, unshielded — a/r must survive")
        self.assertNotIsInstance(diff, AiAnswerScroll)


# -- the blank-control regression (the owner's screenshot) ------------------------------------------


def _visible_text(widget) -> tuple[int, str]:
    """The widget's painted strip TEXT clipped by every ancestor region — what shows.

    AI-2 retarget (named, strength kept): the per-row read moved from `render_line` to
    `render_lines` because `TextArea.render_line` is the DOCUMENT seam (it returns content
    lines only — the same stylizing door `EditorTextArea` extends — and 8.2.8 paints the
    frame in the styles cache above it). The composer's border/title therefore only appear
    through `render_lines`, which is also what the compositor itself consumes. `Button` and
    `Static` strips are identical either way; every assertion the sweep makes is unchanged.
    """
    from textual.geometry import Region
    rect = widget.region
    x0, y0, x1, y1 = rect.x, rect.y, rect.right, rect.bottom
    node = widget
    while node is not None:
        region = getattr(node, "region", None)
        if region is None:
            break
        x0, y0 = max(x0, region.x), max(y0, region.y)
        x1, y1 = min(x1, region.right), min(y1, region.bottom)
        node = getattr(node, "parent", None)
    w, h = max(x1 - x0, 0), max(y1 - y0, 0)
    out: list[str] = []
    if w and h:
        try:
            strips = widget.render_lines(Region(0, 0, rect.width, rect.height))
        except Exception:  # noqa: BLE001 - unmounted/transient widgets have nothing to paint
            return w, ""
        for row in range(y0 - rect.y, min(y0 - rect.y + h, len(strips))):
            out.append(strips[row].text[x0 - rect.x:(x0 - rect.x) + w])
    return w, "".join(out)


class RegionLabelsTest(RegionCaseBase):
    """Every visible control paints a readable label at every supported width — and the
    structural cause of the owner's screenshot (Button boxes in height-1 rows) stays dead."""

    #: AI-4: the sweep now has to reach the widths the proportional dock makes reachable, so the
    #: harness screen grows to 240 columns. Every existing rung is unchanged (they are explicit
    #: window sizes, and the WM clamps to the area — a bigger area can only ever show MORE).
    size = (240, 30)

    #: The window shapes the floors admit: bare minimum, comfortable, generous — and since AI-4,
    #: WIDE: the 200-column rung lands the dock at 69 columns, which is the rung that would let a
    #: silently re-clipped control back in (the brief's blank-control-rule-survives-growth leg).
    #: AI-2 retarget (named, strength kept): the first rung follows the floor — the inline
    #: body grew 12 → 13 rows with the multi-line composer, so the bare-minimum window is
    #: (AI_REGION_MIN_ROWS 16 + CHROME_ROWS 3) = 19 outer rows, the same relationship the
    #: 15 + 3 = 18 rung carried before. The sweep still starts AT the floor.
    SWEEP = ((AI_REGION_MIN_COLS + 4, 19), (AI_REGION_MIN_COLS + 4, 22), (96, 22), (130, 26),
             (200, 26))

    async def _sweep(self, mode: str) -> None:
        for i, (cols, rows) in enumerate(self.SWEEP, start=1):
            view = await self._open_editor(name=f"lbl-{cols}-{rows}.txt", expect_opens=i)
            record = self.workspace.window_manager.record_for_app("editor")
            self._size_window(record, cols, rows)
            await self.pilot.pause()
            await self.pilot.press("f5" if mode == MODE_INLINE else "f9")
            region = view._region
            self.assertEqual(region.mode, mode, f"{cols}x{rows}")
            buttons = (("#region-apply", "Apply"), ("#region-reject", "Reject")) \
                if mode == MODE_INLINE else (("#ai-insert", "Insert"), ("#ai-clear", "Clear"))
            for wid, text in buttons:
                button = region.query_one(wid, Button)
                self.assertTrue(str(button.label), "a Button must carry a label")
                width, painted = _visible_text(button)
                self.assertGreater(width, 0, f"{wid} invisible at {cols}x{rows}")
                self.assertEqual(button.region.height, 3,
                                 f"{wid} clipped to {button.region.height} rows — "
                                 "the height-1 band is the blank-control cause")
                self.assertIn(text, painted.replace(" ", ""),
                              f"{wid} painted {painted!r} without its label at {cols}x{rows}")
            ask_id = "#region-ask" if mode == MODE_INLINE else "#ai-prompt"
            field = region.query_one(ask_id, AiComposer)
            width, painted = _visible_text(field)
            self.assertGreater(width, 0)
            # the field's own label rides its frame now (AI-2: `TextArea` has no placeholder —
            # `border_title` carries the same words; B1 rule kept: an empty field still reads);
            # the mode head is its OWN Static, checked separately, never conflated.
            self.assertIn("Askthelocalmodel" if mode == MODE_CHAT else "Describethechange",
                          painted.replace(" ", ""),
                          f"{ask_id} shows no label at {cols}x{rows}: {painted!r}")
            head = region.query_one("#region-inline-head", Static) \
                if mode == MODE_INLINE else region.query_one("#ai-note", Static)
            h_width, h_painted = _visible_text(head)
            self.assertGreater(h_width, 0, "the head/note line must exist")
            if mode == MODE_INLINE:
                self.assertIn("AIinlineedit", h_painted.replace(" ", ""),
                              f"inline head unlabeled at {cols}x{rows}: {h_painted!r}")
            await self.pilot.press("f5" if mode == MODE_INLINE else "f9")  # close for next loop
            await self.pilot.pause()

    async def test_every_region_control_keeps_its_label_at_every_supported_width(self) -> None:
        await self._sweep(MODE_INLINE)
        await self._sweep(MODE_CHAT)

    async def test_the_inline_button_row_owns_a_whole_button_box(self) -> None:
        view = await self._open_editor()
        record = self.workspace.window_manager.record_for_app("editor")
        self._size_window(record, AI_REGION_MIN_COLS + 4, 19)  # AI-2: floor rung (16 + 3)
        await self.pilot.pause()
        await self.pilot.press("f5")
        row = view._region.query_one("#region-buttons")
        self.assertEqual(row.region.height, 3,
                         "the row must show the Button box whole (borders + centred label)")


# -- the keyboard-survival guard (the owner's f9 repro) ----------------------------------------------


class RegionKeyboardSurvivalTest(RegionCaseBase):
    """THE missing test class (chunk F, owner-measured): after every region open/close/
    mode-switch path a subsequent f5/f9 must STILL reach the editor, and printables must land
    in the buffer. Pre-fix, closing CHAT ended with `app.focused is None` — Textual's
    `_reset_focus` rescue found no focusable sibling and dropped the keyboard; with no focused
    widget the view leaves the binding chain entirely, so the window answered NOTHING. Closing
    INLINE parked the focus on the hidden diff scroll: keys bubbled, typing died. Both are
    dead now by one shared restore (`EditorView._hand_back_keyboard`), and
    `test_the_restore_is_one_shared_path_not_two_copies` keeps it that way.
    """

    async def _assert_closed_and_alive(self, view: EditorView, key: str, mode: str) -> None:
        """The owner's repro, factored: after this close, the text input holds the keyboard,
        the same key REOPENS, closes again, and printables reach the buffer."""
        await self.pilot.pause()
        self.assertTrue(await wait_until(lambda: view._region.mode is None, self.pilot, timeout=5),
                        f"{key}: region never closed")
        self.assertIs(self.app.focused, view.area,
                      f"{key}: close parked the keyboard on {self.app.focused!r}, not the text")
        # the same key again — it must reach the view and reopen (the exact repro leg)
        await self.pilot.press(key)
        self.assertTrue(await wait_until(lambda: view._region.mode == mode, self.pilot, timeout=5),
                        f"{key}: the toggle after a close reached nowhere")
        await self.pilot.press(key)  # close again for the typing leg
        await self.pilot.pause()
        self.assertTrue(await wait_until(lambda: view._region.mode is None, self.pilot, timeout=5))
        text_before = view.area.text
        await self.pilot.press("q")
        await self.pilot.press("z")
        await self.pilot.pause()
        self.assertNotEqual(view.area.text, text_before,
                            f"{key}: printables after close typed into nothing")
        self.assertIn("qz", view.area.text, view.area.text)

    async def test_the_owners_f9_repro_f9_f9_then_f9_and_a_letter(self) -> None:
        """The verbatim defect: open chat, close chat, press f9 again — pre-fix a DEAD window.
        Now: reopened, closed, and a printable types (headless witness of the live report)."""
        view = await self._open_editor()
        await self.pilot.press("f9")
        self.assertEqual(view._region.mode, MODE_CHAT)
        await self.pilot.press("f9")
        await self._assert_closed_and_alive(view, "f9", MODE_CHAT)

    async def test_f5_close_reopens_and_types_the_same_way(self) -> None:
        """The inline half of the repro — pre-fix the KEY survived but typing died on the
        hidden diff scroll; one rule now covers both modes."""
        view = await self._open_editor()
        await self.pilot.press("f5")
        self.assertEqual(view._region.mode, MODE_INLINE)
        await self.pilot.press("f5")
        await self._assert_closed_and_alive(view, "f5", MODE_INLINE)

    async def test_esc_close_from_either_mode_hands_the_keyboard_back(self) -> None:
        view = await self._open_editor()
        for key, mode in (("f5", MODE_INLINE), ("f9", MODE_CHAT)):
            await self.pilot.press(key)
            self.assertEqual(view._region.mode, mode, key)
            await self.pilot.press("escape")  # the region holds the keyboard; its esc wins
            await self._assert_closed_and_alive(view, key, mode)

    async def test_the_toggle_closes_from_the_answer_area_too(self) -> None:
        """AI-2 (owner condition D): the new focus destination must not strand the keyboard.
        f9 → `ctrl+l` into the answer → f9 closes → the shared restore lands the keyboard in
        the text, the key reopens, and printables type (the full survival tour from the new
        widget)."""
        view = await self._open_editor()
        await self.pilot.press("f9")
        panel = view._ai_panel
        await self.pilot.pause()  # the open rule lands the keyboard on the composer (P4)
        await self.pilot.press("ctrl+l")
        await self.pilot.pause()
        self.assertIs(self.app.focused, panel.query_one("#ai-answer", AiAnswerScroll))
        await self.pilot.press("f9")
        await self._assert_closed_and_alive(view, "f9", MODE_CHAT)

    async def test_the_floor_shrink_close_runs_the_same_restore(self) -> None:
        """A resize below the floor closes the dock through the shared door — the keyboard
        must be in the text afterwards, not lost with the hidden prompt."""
        view = await self._open_editor()
        record = self.workspace.window_manager.record_for_app("editor")
        await self.pilot.press("f9")
        self.assertEqual(view._region.mode, MODE_CHAT)
        self._size_window(record, AI_REGION_MIN_COLS - 4, 20)
        await self.pilot.pause()
        self.assertTrue(await wait_until(lambda: view._region.mode is None, self.pilot, timeout=5))
        self.assertIs(self.app.focused, view.area, "the shrink-close dropped the keyboard")
        self._size_window(record, 96, 22)
        await self.pilot.pause()
        await self.pilot.press("f9")
        self.assertEqual(view._region.mode, MODE_CHAT, "f9 after the shrink-close still lands")

    async def test_a_mode_switch_shares_the_restore_and_the_fields_still_take_keys(self) -> None:
        """Switch = the old body HIDES: the shared restore runs first (no parked hidden focus),
        then B1's open rule lands the keyboard on the NEW mode's field, and the toggle-close
        after the switch is the same live door as every other."""
        view = await self._open_editor()
        await self.pilot.press("f5")
        await self.pilot.press("f9")  # switch inline -> chat
        self.assertEqual(view._region.mode, MODE_CHAT)
        prompt = view._ai_panel.query_one("#ai-prompt", AiComposer)  # AI-2 retarget (named)
        self.assertTrue(await wait_until(lambda: self.app.focused is prompt,
                                         self.pilot, timeout=5),
                        "after a switch the field must take keys with no click (open rule)")
        await self.pilot.press("f9")  # close from the switched-to mode
        await self._assert_closed_and_alive(view, "f9", MODE_CHAT)
        await self.pilot.press("f9")
        await self.pilot.press("f5")  # switch the other way
        ask = view._region.query_one("#region-ask", AiComposer)  # AI-2 retarget (named)
        self.assertTrue(await wait_until(lambda: self.app.focused is ask,
                                         self.pilot, timeout=5),
                        "chat -> inline switch lands on the ask field")
        await self.pilot.press("f5")
        await self._assert_closed_and_alive(view, "f5", MODE_INLINE)

    async def test_the_hidden_panel_never_holds_the_keyboard_at_mount(self) -> None:
        """Phase F's evidence half: since E the panel mounts with the window, dock hidden —
        B1's unconditional mount focus parked the keyboard in a `display:none` subtree. The
        window's keyboard is the text input, before any f-key has ever been pressed."""
        view = await self._open_editor()
        await self.pilot.pause()
        self.assertIs(self.app.focused, view.area,
                      f"the hidden panel stole the keyboard at mount: {self.app.focused!r}")

    async def test_the_restore_is_one_shared_path_not_two_copies(self) -> None:
        """Structural pin of task 2: `EditorView` contains EXACTLY ONE `set_focus(` — the body
        of `_hand_back_keyboard` — and every path that ends or switches the dock calls it. A
        second copy or a hand-rolled restore in any one path fails here, not on a user's box."""
        src = inspect.getsource(editor_view_module)
        self.assertEqual(src.count(".screen.set_focus("), 1,
                         "the view must hold ONE synchronous focus call (the shared restore)")
        self.assertEqual(src.count("def _hand_back_keyboard"), 1)
        for door in ("_close_region", "_open_region",
                     "_apply_inline_proposal", "_reject_inline_proposal"):
            body = inspect.getsource(getattr(EditorView, door))
            self.assertIn("_hand_back_keyboard()", body, f"{door} bypassed the shared restore")


# -- the decision cursor rule (owner ruling: continuous flow) -----------------------------------------


class RegionDecisionCursorTest(RegionCaseBase):
    """Task F.3, pinned three ways: Apply ends with the caret at the END of the applied edit;
    Reject and a plain close end with it exactly where the CAPTURE took it. The capture point
    is `_InlineEntry.cursor`, taken at send time in the same breath as the revision pin."""

    async def test_apply_lands_the_cursor_at_the_end_of_the_applied_edit(self) -> None:
        self._enable_ai()
        self.workspace.context.config.ai.inline_context_lines = 0
        with self._serve(self._router()):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))
            await self.pilot.press("f5")
            await self._send(view._region, "caps")
            await self._proposed(view)
            await self.pilot.press("a")
            self.assertTrue(await wait_until(
                lambda: view.area.text == "alpha\nBRAVO\ncharlie\n", self.pilot, timeout=6),
                view.area.text)
        self.assertTrue(await wait_until(lambda: self.app.focused is view.area,
                                         self.pilot, timeout=6),
                        "apply must hand the keyboard to the text input")
        self.assertEqual(tuple(view.area.cursor_location), (1, 5),
                         "the caret belongs at the end of what was applied")
        await self.pilot.press("!")
        await self.pilot.pause()
        self.assertIn("BRAVO!", view.area.text, "continuous flow: the next keystroke extends the edit")

    async def test_apply_of_a_multiline_proposal_lands_past_the_last_applied_line(self) -> None:
        self._enable_ai()
        self.workspace.context.config.ai.inline_context_lines = 0
        with self._serve(self._router(reply="```python\nx1\nx2\n```")):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))
            await self.pilot.press("f5")
            await self._send(view._region, "two lines")
            await self._proposed(view)
            await self.pilot.press("a")
            self.assertTrue(await wait_until(
                lambda: view.area.text == "alpha\nx1\nx2\ncharlie\n", self.pilot, timeout=6),
                view.area.text)
        self.assertEqual(tuple(view.area.cursor_location), (2, 2),
                         "end of the replacement's LAST line, in character coordinates")

    async def test_reject_restores_the_cursor_exactly_to_the_capture_point(self) -> None:
        self._enable_ai()
        self.workspace.context.config.ai.inline_context_lines = 0
        with self._serve(self._router()):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))  # the capture point
            await self.pilot.press("f5")
            await self._send(view._region, "nope later")
            region = await self._proposed(view)
            # the review sits open; the user clicks elsewhere in the buffer, then rejects
            view.area.move_cursor((0, 3))
            await self.pilot.press("r")
            self.assertTrue(await wait_until(lambda: not region.proposal_pending,
                                             self.pilot, timeout=6))
        self.assertEqual(tuple(view.area.cursor_location), (1, 1),
                         "a reject wrote nothing — the caret goes back where capture took it")
        self.assertIs(self.app.focused, view.area, "reject hands the keyboard back too")

    async def test_close_after_a_capture_restores_the_capture_cursor(self) -> None:
        self._enable_ai()
        self.workspace.context.config.ai.inline_context_lines = 0
        with self._serve(self._router()):
            view = await self._open_editor()
            view.area.move_cursor((2, 2))  # the capture point
            await self.pilot.press("f5")
            await self._send(view._region, "parked")
            await self._proposed(view)
            view.area.move_cursor((0, 0))  # the user moved it themselves
            await self.pilot.press("f5")   # plain close, no decision
            self.assertTrue(await wait_until(lambda: view._region.mode is None,
                                             self.pilot, timeout=5))
        self.assertEqual(tuple(view.area.cursor_location), (2, 2),
                         "a plain close decides nothing — the caret returns to the capture point")

    async def test_open_and_close_never_touch_a_never_captured_cursor(self) -> None:
        """No send, no capture, nothing to restore: the region must not MOVE the caret at all
        (task 2's 'cursor unchanged from before the region opened', both modes)."""
        for key, mode in (("f9", MODE_CHAT), ("f5", MODE_INLINE)):
            view = await self._open_editor()
            record = self.workspace.window_manager.record_for_app("editor")
            self._size_window(record, 96, 22)
            await self.pilot.pause()
            view.area.move_cursor((2, 3))
            await self.pilot.press(key)
            self.assertEqual(view._region.mode, mode, key)
            await self.pilot.press(key)
            await self.pilot.pause()
            self.assertEqual(tuple(view.area.cursor_location), (2, 3),
                             f"{key} moved the caret it never captured")
            self.assertIs(self.app.focused, view.area, key)


# -- the theme-variant audit (the owner's screenshots) -------------------------------------------------


class RegionThemeVariantsTest(RegionCaseBase):
    """Task F.4: Apply wears the SAME primary variant Insert wears (owner: grey/green broke the
    theme); every region control is a theme VARIANT, never a painted colour."""

    async def test_apply_wears_the_same_variant_as_insert(self) -> None:
        view = await self._open_editor()
        await self.pilot.press("f5")
        await self.pilot.press("f9")  # both bodies are composed either way; assert both
        region = view._region
        apply_button = region.query_one("#region-apply", Button)
        insert = region.query_one("#ai-insert", Button)
        self.assertEqual(apply_button.variant, "primary")
        self.assertEqual(apply_button.variant, insert.variant,
                         "Apply and Insert are the same decision class: one variant")
        self.assertEqual(region.query_one("#region-reject", Button).variant, "default")
        self.assertEqual(region.query_one("#ai-clear", Button).variant, "default")

    async def test_the_region_and_panel_css_use_only_theme_tokens(self) -> None:
        """No hex literals, no rgb() anywhere in the two widgets' CSS — colours come from the
        theme system (`$surface` & friends), which is what makes the dark/light story honest."""
        for css_name, css in (("AiRegion", AiRegion.DEFAULT_CSS),
                              ("AiChatPanel", AiChatPanel.DEFAULT_CSS)):
            self.assertIsNone(_HARDCODED_COLOUR.search(css),
                              f"{css_name} paints a hardcoded colour: {css!r}")


_HARDCODED_COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(")


def _stall():
    from tests.test_ai import _StallServer
    return _StallServer()


# -- the keys on the wire (real pty, TERM=xterm) ----------------------------------------------------


class _PtyNhsd:
    """The shipped product over a real pty at TERM=xterm (chunk F factoring of the proven
    RegionPtyTest machinery — the original test method is untouched; this is the same
    `os.openpty` + `LinuxDriver` route, reusable by the f9-survival leg below)."""

    def __init__(self, root: Path, cols: int = 100, rows: int = 30) -> None:
        import fcntl
        import struct
        import subprocess
        import termios

        env = desktop_env(root)
        env.pop("COLUMNS", None)
        env.pop("LINES", None)
        self.out = bytearray()
        master, slave = os.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        self.child = subprocess.Popen(
            [str(Path(__file__).resolve().parent.parent / ".venv" / "bin" / "python"),
             "-m", "nhsd"],
            stdin=slave, stdout=slave, stderr=slave, env=env,
            cwd=str(Path(__file__).resolve().parent.parent), start_new_session=True,
        )
        os.close(slave)
        fcntl.fcntl(master, fcntl.F_SETFL, fcntl.fcntl(master, fcntl.F_GETFL) | os.O_NONBLOCK)
        self.master = master

    def pump(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                data = os.read(self.master, 65536)
            except BlockingIOError:
                time.sleep(0.02)
                continue
            except OSError:
                return
            if not data:
                return
            self.out.extend(data)

    def write(self, data: bytes) -> None:
        os.write(self.master, data)

    def wait_for(self, needle: bytes, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.pump(0.1)
            if needle in self.out:
                return True
        return False

    def wait_for_text(self, needle: bytes, timeout: float) -> bool:
        """Diff-aware: strip escape sequences, search the printables actually painted — the
        §0 P4 byte-stream lesson (painted words arrive split across cell-runs)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.pump(0.1)
            text = re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", bytes(self.out))
            if needle in text:
                return True
        return False

    def close(self) -> int:
        try:
            self.child.terminate()
            self.child.wait(timeout=5)
        except Exception:  # noqa: BLE001 - teardown of a terminated child
            self.child.kill()
        os.close(self.master)
        return self.child.poll() if self.child.poll() is not None else -1


class RegionPtyTest(unittest.TestCase):
    """f5 AND f9 raw bytes through the real LinuxDriver into the real region. The E keys are
    classic xterm tildes (`ESC[15~`, `ESC[20~`) proven wire-expressible in the B2 inventory;
    this pins them against the shipped product: the region opens, switches, closes, and the
    session stays healthy enough to open the palette afterwards (P4 rule: assert must-repaint
    facts — fresh modal content — after clearing the capture)."""

    def test_f5_and_f9_drive_the_region_over_a_real_pty(self) -> None:
        import fcntl
        import struct
        import subprocess
        import termios

        root = Path(tempfile.mkdtemp(prefix="nhsd-pty-region-"))
        self.addCleanup(shutil.rmtree, root, True)
        sample = root / "sample.txt"
        sample.write_text(SAMPLE, encoding="utf-8")
        env = desktop_env(root)
        env.pop("COLUMNS", None)
        env.pop("LINES", None)
        master, slave = os.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
        child = subprocess.Popen(
            [str(Path(__file__).resolve().parent.parent / ".venv" / "bin" / "python"),
             "-m", "nhsd"],
            stdin=slave, stdout=slave, stderr=slave, env=env,
            cwd=str(Path(__file__).resolve().parent.parent), start_new_session=True,
        )
        os.close(slave)
        fcntl.fcntl(master, fcntl.F_SETFL, fcntl.fcntl(master, fcntl.F_GETFL) | os.O_NONBLOCK)
        out = bytearray()

        def pump(seconds: float) -> None:
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                try:
                    data = os.read(master, 65536)
                except BlockingIOError:
                    time.sleep(0.02)
                    continue
                except OSError:
                    return
                if not data:
                    return
                out.extend(data)

        def wait_for(needle: bytes, timeout: float) -> bool:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                pump(0.1)
                if needle in out:
                    return True
            return False

        def wait_for_text(needle: bytes, timeout: float) -> bool:
            """The diff-aware version: Textual repaints cell-runs between cursor-addressing
            sequences, so a naive stream search can miss a painted word (measured this
            pass: the chat placeholder paints, yet 'Ask...' arrives split across runs —
            the §0 P4 byte-stream lesson re-earned). Strip every escape sequence, keep
            the printables, and search the concatenated text actually written."""
            import re as _re
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                pump(0.1)
                text = _re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", bytes(out))
                if needle in text:
                    return True
            return False

        try:
            self.assertTrue(wait_for(b"\x1b[?1049h", 30.0), "desktop never painted")
            pump(1.5)
            os.write(master, b"\x10")                       # ctrl+p palette
            self.assertTrue(wait_for(b"Search", 15.0), "palette never painted")
            os.write(master, b"editor\r")
            pump(2.0)
            os.write(master, b"\x0f")                       # ctrl+o open prompt
            self.assertTrue(wait_for(b"Open file", 15.0), "open prompt never painted")
            os.write(master, str(sample).encode() + b"\r")
            self.assertTrue(wait_for(b"alpha", 20.0), "the file never painted")
            # Tile the single window across the layer (the P20 chord, proven on the wire):
            # the E dock floor needs a wider window than the WM's default, and tiling is
            # exactly what the user does about that.
            os.write(master, b"\x1b[1;6H")  # ctrl+shift+home (wire-probed: 1;6=ctrl+shift, 1;5=ctrl alone)
            pump(1.0)
            self.assertTrue(wait_for(b"alpha", 10.0), "the tiled window still paints the file")
            # f5 (raw ESC[15~): the inline region opens -> fresh, must-repaint content.
            out.clear()
            os.write(master, b"\x1b[15~")
            self.assertTrue(wait_for(b"AI inline edit", 15.0),
                            "raw ESC[15~ did not open the inline region")
            # f9 (raw ESC[20~): mode switch -> the chat body paints its labelled buttons.
            out.clear()
            os.write(master, b"\x1b[20~")
            self.assertTrue(wait_for_text(b"Insert", 15.0),
                            "raw ESC[20~ did not switch the region to chat")
            import re as _re
            self.assertIn(b"Clear", _re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", bytes(out)),
                          "both chat buttons keep labels on the wire")
            # esc closes (focus is the prompt field; the region's esc wins), then the desktop
            # must still answer ordinary chords — a live, healthy session.
            out.clear()
            os.write(master, b"\x1b")
            pump(0.6)
            os.write(master, b"\x10")
            self.assertTrue(wait_for(b"Search", 15.0), "session unhealthy after esc")
            os.write(master, b"\x1b")                       # close the palette
            pump(0.4)
            self.assertNotIn(b"Traceback", bytes(out), "no crash crossed the wire")
            os.write(master, b"\x11")                       # ctrl+q
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline and child.poll() is None:
                pump(0.2)
            self.assertEqual(child.poll(), 0, "the session exited clean")
        finally:
            try:
                child.terminate()
                child.wait(timeout=5)
            except Exception:
                child.kill()
            os.close(master)

    def test_the_f9_f9_f9_repro_survives_the_real_wire(self) -> None:
        """The owner's exact defect ON THE WIRE (chunk F): f9 opens chat, f9 closes it — the
        session must STILL answer the next f9 (repaints the chat body) and the printables
        after that close must reach the DOCUMENT. Pre-fix this leg painted nothing: the close
        dropped Textual's focus to None and the view left every binding chain."""
        root = Path(tempfile.mkdtemp(prefix="nhsd-pty-f9-"))
        self.addCleanup(shutil.rmtree, root, True)
        sample = root / "wire.txt"
        sample.write_text(SAMPLE, encoding="utf-8")
        session = _PtyNhsd(root)
        try:
            self.assertTrue(session.wait_for(b"\x1b[?1049h", 30.0), "desktop never painted")
            session.pump(1.5)
            session.write(b"\x10")                        # ctrl+p palette
            self.assertTrue(session.wait_for(b"Search", 15.0), "palette never painted")
            session.write(b"editor\r")
            session.pump(2.0)
            session.write(b"\x0f")                        # ctrl+o open
            self.assertTrue(session.wait_for(b"Open file", 15.0), "open prompt never painted")
            session.write(str(sample).encode() + b"\r")
            self.assertTrue(session.wait_for(b"alpha", 20.0), "the file never painted")
            session.write(b"\x1b[1;6H")                   # tile (the E floor)
            session.pump(1.0)
            # open chat on the wire, then close it — the owner's two presses.
            session.write(b"\x1b[20~")
            self.assertTrue(session.wait_for_text(b"Insert", 15.0),
                            "raw ESC[20~ did not open the chat region")
            session.write(b"\x1b[20~")
            session.pump(1.2)
            # --- the repro leg: focus must have survived the close ---
            session.out.clear()
            session.write(b"\x1b[20~")
            self.assertTrue(session.wait_for_text(b"Insert", 15.0),
                            "the f9 after the f9-close reached NOTHING on the wire (the defect)")
            session.write(b"\x1b[20~")                    # close again
            session.pump(1.0)
            session.out.clear()
            session.write(b"QZ")                          # printables after the close
            self.assertTrue(session.wait_for_text(b"QZalpha", 15.0),
                            "typing after the f9-close did not reach the document")
            self.assertNotIn(b"Traceback", bytes(session.out), "no crash crossed the wire")
            session.write(b"\x11")                        # ctrl+q
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline and session.child.poll() is None:
                session.pump(0.2)
            self.assertEqual(session.child.poll(), 0, "the session exited clean")
        finally:
            session.close()

    # -- AI-2 legs: the composer, the send byte, the scroll door, the child reverse pin ------

    def test_the_multiline_composer_and_the_send_byte_survive_the_real_wire(self) -> None:
        """Items 1 + 2 ON THE WIRE (TERM=xterm, real LinuxDriver): a bracketed paste keeps
        every newline into the composer (the `Input` truncation this chunk exists to kill),
        a tall paste is NAMED, a raw CR (plain Enter) does NOT send (the BM2 reverse pin, now
        for the composer), and the raw send byte 0x07 (ctrl+g) DOES — both doors, observed
        through the disabled-assistant sentence that only a real send paints. The f9 frame
        title `AI CHAT` (item 4) must also reach the wire."""
        root = Path(tempfile.mkdtemp(prefix="nhsd-pty-composer-"))
        self.addCleanup(shutil.rmtree, root, True)
        sample = root / "wire.txt"
        sample.write_text(SAMPLE, encoding="utf-8")
        session = _PtyNhsd(root)
        try:
            self.assertTrue(session.wait_for(b"\x1b[?1049h", 30.0), "desktop never painted")
            session.pump(1.5)
            session.write(b"\x10")                        # ctrl+p palette
            self.assertTrue(session.wait_for(b"Search", 15.0), "palette never painted")
            session.write(b"editor\r")
            session.pump(2.0)
            session.write(b"\x0f")                        # ctrl+o open
            self.assertTrue(session.wait_for(b"Open file", 15.0), "open prompt never painted")
            session.write(str(sample).encode() + b"\r")
            self.assertTrue(session.wait_for(b"alpha", 20.0), "the file never painted")
            session.write(b"\x1b[1;6H")                   # tile (the E floor)
            session.pump(1.0)
            # inline door
            session.write(b"\x1b[15~")
            self.assertTrue(session.wait_for(b"AI inline edit", 15.0), "f5 did not open inline")
            session.write(b"keep ")
            session.write(b"\x1b[200~one\ntwo\nthree\nfour\x1b[201~")  # bracketed paste
            self.assertTrue(session.wait_for_text(b"pasted 4 lines", 15.0),
                            "the tall paste was not announced on the status line")
            self.assertTrue(session.wait_for_text(b"three", 10.0),
                            "the pasted lines did not reach the composer (the old truncation)")
            # the reverse pin: a raw CR (Enter) must NOT send — the only send-observable here
            # is the disabled-assistant sentence, which nothing else paints
            session.out.clear()
            session.write(b"\r")
            session.pump(1.5)
            self.assertNotIn(b"AI is off", bytes(session.out),
                             "plain Enter fired the send door (it must insert a newline)")
            # the send byte: raw 0x07 (ctrl+g) — BM2's proven classic arrival, this door now
            session.write(b"\x07")
            self.assertTrue(session.wait_for_text(b"AI is off", 15.0),
                            "raw 0x07 did not fire the inline send door")
            # f12 (raw ESC[24~) still reaches the VIEW from inside the focused composer (rule D)
            session.out.clear()
            session.write(b"\x1b[24~")
            self.assertTrue(session.wait_for_text(b"File", 15.0),
                            "raw ESC[24~ from the composer did not open the menu sheet")
            session.write(b"\x1b")                        # close the sheet
            session.pump(0.6)
            session.write(b"\x1b")                        # close the region (esc from composer)
            session.pump(0.6)
            # chat door: f9, and the frame identity on the wire
            session.out.clear()
            session.write(b"\x1b[20~")
            self.assertTrue(session.wait_for_text(b"AI CHAT", 15.0),
                            "raw ESC[20~ opened chat without the frame identity (item 4)")
            session.write(b"why\r")
            session.pump(1.0)
            session.out.clear()
            session.write(b"\x07")
            self.assertTrue(session.wait_for_text(b"AI is off", 15.0),
                            "raw 0x07 did not fire the CHAT send door")
            # healthy afterwards: esc closes, typing reaches the document, clean exit
            session.write(b"\x1b")
            session.pump(0.6)
            session.out.clear()
            session.write(b"QZ")
            self.assertTrue(session.wait_for_text(b"QZalpha", 15.0),
                            "typing after the close did not reach the document")
            self.assertNotIn(b"Traceback", bytes(session.out), "no crash crossed the wire")
            session.write(b"\x11")                        # ctrl+q
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline and session.child.poll() is None:
                session.pump(0.2)
            self.assertEqual(session.child.poll(), 0, "the session exited clean")
        finally:
            session.close()

    def test_the_answer_scroll_door_survives_the_real_wire(self) -> None:
        """Item 3 ON THE WIRE, end to end against a LOOPBACK fake endpoint (the test owns the
        server; no real Ollama is touched — `OllamaLiveTest` stays untouched): the answer
        lands, `ctrl+l` (raw 0x0C) moves the keyboard to the answer area, raw pagedown
        (`ESC[6~`) moves the viewport so the answer's tail paints, and `q` typed there does
        NOT quit the desktop (the printable shield, live)."""
        import http.server
        import threading as _threading

        answer = "\n".join([f"row {n}" for n in range(40)] + ["TAILLINE-OF-THE-ANSWER"])

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - http.server's name
                body = b'{"models": [{"name": "q:1"}]}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):  # noqa: N802
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                payload = json.dumps(
                    {"message": {"role": "assistant", "content": answer}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):  # silent
                pass

        root = Path(tempfile.mkdtemp(prefix="nhsd-pty-scroll-"))
        self.addCleanup(shutil.rmtree, root, True)
        sample = root / "wire.txt"
        sample.write_text(SAMPLE, encoding="utf-8")
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = _threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        config_dir = root / "config" / "nhsd"
        config_dir.mkdir(parents=True)
        (config_dir / "config.json").write_text(json.dumps({"ai": {
            "enabled": True, "base_url": f"http://127.0.0.1:{port}", "model": "q:1",
        }}), encoding="utf-8")
        session = _PtyNhsd(root)
        try:
            self.assertTrue(session.wait_for(b"\x1b[?1049h", 30.0), "desktop never painted")
            session.pump(1.5)
            session.write(b"\x10")
            self.assertTrue(session.wait_for(b"Search", 15.0), "palette never painted")
            session.write(b"editor\r")
            session.pump(2.0)
            session.write(b"\x0f")
            self.assertTrue(session.wait_for(b"Open file", 15.0), "open prompt never painted")
            session.write(str(sample).encode() + b"\r")
            self.assertTrue(session.wait_for(b"alpha", 20.0), "the file never painted")
            session.write(b"\x1b[1;6H")
            session.pump(1.0)
            session.write(b"\x1b[20~")                     # f9
            self.assertTrue(session.wait_for_text(b"AI CHAT", 15.0), "chat never opened")
            session.write(b"ask me")
            session.write(b"\x07")                         # ctrl+g — the send byte
            self.assertTrue(session.wait_for_text(b"row 0", 30.0), "the answer head never painted")
            session.out.clear()
            session.write(b"\x0c")                         # ctrl+l — the scroll door
            session.pump(0.6)
            for _ in range(6):
                session.write(b"\x1b[6~")                  # pagedown
                session.pump(0.3)
            self.assertTrue(session.wait_for_text(b"TAILLINE-OF-THE-ANSWER", 15.0),
                            "the answer viewport never moved on the wire (the parity gap)")
            session.write(b"q")                            # the quit door, typed there
            session.pump(1.0)
            self.assertIsNone(session.child.poll(), "q in the answer area quit the desktop")
            session.write(b"\x1b[20~")                     # f9 closes (still reaches the view)
            session.pump(0.8)
            session.out.clear()
            session.write(b"QZ")
            self.assertTrue(session.wait_for_text(b"QZalpha", 15.0),
                            "typing after the close did not reach the document")
            session.write(b"\x11")                         # ctrl+q still quits
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline and session.child.poll() is None:
                session.pump(0.2)
            self.assertEqual(session.child.poll(), 0, "the session exited clean")
        finally:
            session.close()

    def test_the_ai_chords_reach_a_terminal_child(self) -> None:
        """The BM2 reverse pattern for AI-2's keys: both chords are composer-local, so a
        PTY child keeps its bytes. Open a terminal window, `cat` into a file, write raw
        0x07 and 0x0C, and the FILE must receive them — the desktop consumed nothing."""
        root = Path(tempfile.mkdtemp(prefix="nhsd-pty-child-"))
        self.addCleanup(shutil.rmtree, root, True)
        marker = root / "bytes.bin"
        session = _PtyNhsd(root)
        try:
            self.assertTrue(session.wait_for(b"\x1b[?1049h", 30.0), "desktop never painted")
            session.pump(1.5)
            session.write(b"\x14")                        # ctrl+t — the terminal rail
            self.assertTrue(session.wait_for(b"$", 20.0) or session.wait_for(b"#", 5.0),
                            "the terminal child never answered a prompt")
            session.write(f"cat > {marker}\r".encode())
            session.pump(1.0)
            session.write(b"\x07\x0c")                    # the two AI chords, raw
            session.pump(0.5)
            session.write(b"\x04")                        # ctrl+d — EOF
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                session.pump(0.3)
                if marker.exists() and marker.stat().st_size >= 2:
                    break
            self.assertEqual(marker.read_bytes(), b"\x07\x0c",
                             "the desktop stole bytes the PTY child needs")
            session.write(b"\x11")                        # ctrl+q
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline and session.child.poll() is None:
                session.pump(0.2)
            self.assertEqual(session.child.poll(), 0, "the session exited clean")
        finally:
            session.close()


if __name__ == "__main__":
    unittest.main()
