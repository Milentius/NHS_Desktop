"""§11 Phase E — the right-docked AI region: floors, modes, in-region inline review, and
the blank-control regression that started the chunk. Records: docs/ai-integration.md §0g.

The acceptance list, by class:

* `RegionFloorsTest` — the floor refusal at the desktop minimum (80x24 screen, window below
  the dock floor -> one notification, layout untouched), the height floor, and the floor's
  arithmetic pinned against BOTH sources it derives from (`REGION_COLS`, `MINIMUM_SIZE`).
  `test_opening_the_region_does_not_change_the_editor_rows` is the no-vertical-squeeze rule.
* `RegionModesTest` — f5/f9 open, switch, and toggle-close; a switch cancels the OTHER mode's
  in-flight worker by exact group; esc closes; closing drops the parked answer.
* `RegionInlineFlowTest` — Enter in the instruction field sends (body framed, data-blocked,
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

B2's pure math (capture/cap/extraction/pin) and transport shapes stay theirs in
`tests/test_ai_inline.py`; this file is the SURFACE. The endpoint is the injected-opener fake
(real `AiService`, fake wire) — no test here sends a real request or opens a port.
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
from unittest import mock

from textual.widgets import Button, Input, Static

from nhsd.app import NhsdApp
from nhsd.apps.editor import view as editor_view_module
from nhsd.apps.editor.view import AI_REGION_MIN_COLS, AI_REGION_MIN_ROWS, EditorView
from nhsd.services import ai
from nhsd.services.ai import AiService
from nhsd.widgets.ai_chat import AiChatPanel
from nhsd.widgets.ai_region import (
    AiRegion,
    MODE_CHAT,
    MODE_INLINE,
    REGION_COLS,
    REGION_INLINE_MIN_ROWS,
)
from tests.helpers import close_nhsd_handlers, wait_until
from tests.test_editor import desktop_env

SAMPLE = "alpha\nbravo\ncharlie\n"


class RegionCaseBase(unittest.IsolatedAsyncioTestCase):
    """The live-desktop harness (the AiPanelDesktopTest mechanism, same recipe)."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-region-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self.patches = mock.patch.dict(os.environ, desktop_env(self.root), clear=False)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.app = NhsdApp()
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
                calls=None):
        def opener(request, timeout=None):
            url = request.full_url
            if calls is not None:
                calls.append((request, timeout))
            if url.endswith("/api/tags"):
                return io.BytesIO(json.dumps({"models": [{"name": "q:1"}]}).encode())
            if in_flight is not None:
                in_flight.append(threading.current_thread().name)
            try:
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
        ask = region.query_one("#region-ask", Input)
        ask.focus()
        await self.pilot.pause()
        ask.value = instruction
        ask.post_message(Input.Submitted(ask, instruction))
        await self.pilot.pause()

    async def _proposed(self, view: EditorView) -> AiRegion:
        region = view._region
        self.assertTrue(await wait_until(lambda: region.proposal_pending, self.pilot, timeout=12),
                        "the proposal never landed in the region")
        return region


# -- floors ---------------------------------------------------------------------------------------


class RegionFloorsTest(RegionCaseBase):

    def test_the_floor_arithmetic_matches_its_two_sources(self) -> None:
        """AI_REGION_MIN_COLS is REGION_COLS + the WM's window minimum, not folklore: pinned
        against BOTH sources (the shell.layout/geometry discipline, third application).
        MENU BAR CHUNK retarget, by name: the ROW floor was 14 (inline body 12 + status +
        hint); the menu strip adds ONE body row, so the pinned number is now
        `REGION_INLINE_MIN_ROWS + 2 + MENUBAR_ROWS` = 15. The width floor is unchanged (the
        strip spans the width, it steals no columns), and the WM constants it all rests on
        are re-pinned here: `CHROME_ROWS` was NOT touched, `MINIMUM_SIZE` still (32, 8)."""
        from nhsd.wm.geometry import CHROME_ROWS, MINIMUM_SIZE
        from nhsd.widgets.menubar import MENUBAR_ROWS
        self.assertEqual(MINIMUM_SIZE, (32, 8), "the §14 floor moved — revisit the dock")
        self.assertEqual(CHROME_ROWS, 3, "the WM chrome row budget is global — untouched")
        self.assertEqual(MENUBAR_ROWS, 1, "the menu strip costs one body row, not more")
        self.assertEqual(REGION_COLS, 40)
        self.assertEqual(AI_REGION_MIN_COLS, REGION_COLS + MINIMUM_SIZE[0])  # 72
        self.assertEqual(AI_REGION_MIN_ROWS, REGION_INLINE_MIN_ROWS + 2 + MENUBAR_ROWS)  # 15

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
            prompt = panel.query_one("#ai-prompt", Input)
            prompt.value = "hang"
            prompt.post_message(Input.Submitted(prompt, "hang"))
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
            await self.pilot.press("escape")  # focus is the ask Input; the region's esc wins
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
            prompt = panel.query_one("#ai-prompt", Input)
            prompt.value = "ask"
            prompt.post_message(Input.Submitted(prompt, "ask"))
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

    async def test_enter_in_the_instruction_input_sends_the_framed_request(self) -> None:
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
        """E moved B2's prompt-step into the region, so the pin is taken when Enter is pressed:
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
            ask = region.query_one("#region-ask", Input)
            ask.focus()
            await self.pilot.pause()
            ask.value = "upper it"
            ask.post_message(Input.Submitted(ask, "upper it"))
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
        self._enable_ai()
        with self._serve(self._router(chat_delay=1.0)):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))
            await self.pilot.press("f5")
            await self._send(view._region, "uppercase bravo")
            self.assertTrue(await wait_until(lambda: view._inline_busy, self.pilot, timeout=15))
            view.area.insert("!", (0, 0))       # drift while the request runs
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
        # The P2 absorption rule inside the region: the focused Input eats printables, so the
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
            ask = region.query_one("#region-ask", Input)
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
        calls: list = []
        self._enable_ai()
        with self._serve(self._router(chat_delay=1.5, calls=calls)):
            view = await self._open_editor()
            view.area.move_cursor((0, 1))
            await self.pilot.press("f5")
            await self._send(view._region, "first")
            self.assertTrue(await wait_until(lambda: view._inline_busy, self.pilot, timeout=10))
            await self._send(view._region, "second while busy")   # the field is mute while busy
            await self.pilot.pause()
            chats = [c for c in calls if c[0].full_url.endswith("/api/chat")]
            self.assertEqual(len(chats), 1, "a second Enter while one runs asks nothing")
            view.area.insert("Z", (2, 7))
            await self.pilot.pause()
            self.assertIn("charlieZ", view.area.text, "the buffer takes edits mid-request")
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
            prompt = panel.query_one("#ai-prompt", Input)
            prompt.value = "ask"
            prompt.post_message(Input.Submitted(prompt, "ask"))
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


# -- the blank-control regression (the owner's screenshot) ------------------------------------------


def _visible_text(widget) -> tuple[int, str]:
    """The widget's painted strip TEXT clipped by every ancestor region — what shows."""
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
        for row in range(h):
            try:
                strip = widget.render_line(y0 - rect.y + row)
            except Exception:  # noqa: BLE001 - unmounted/transient widgets have nothing to paint
                break
            out.append(strip.text[x0 - rect.x:(x0 - rect.x) + w])
    return w, "".join(out)


class RegionLabelsTest(RegionCaseBase):
    """Every visible control paints a readable label at every supported width — and the
    structural cause of the owner's screenshot (Button boxes in height-1 rows) stays dead."""

    #: The window shapes the floors admit: bare minimum, comfortable, generous.
    SWEEP = ((AI_REGION_MIN_COLS + 4, 18), (AI_REGION_MIN_COLS + 4, 22), (96, 22), (130, 26))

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
            field = region.query_one(ask_id, Input)
            width, painted = _visible_text(field)
            self.assertGreater(width, 0)
            # the field's own label is its placeholder (B1 rule: an empty field still reads);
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
        self._size_window(record, AI_REGION_MIN_COLS + 4, 18)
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
        prompt = view._ai_panel.query_one("#ai-prompt", Input)
        self.assertTrue(await wait_until(lambda: self.app.focused is prompt,
                                         self.pilot, timeout=5),
                        "after a switch the field must take keys with no click (open rule)")
        await self.pilot.press("f9")  # close from the switched-to mode
        await self._assert_closed_and_alive(view, "f9", MODE_CHAT)
        await self.pilot.press("f9")
        await self.pilot.press("f5")  # switch the other way
        ask = view._region.query_one("#region-ask", Input)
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


if __name__ == "__main__":
    unittest.main()
