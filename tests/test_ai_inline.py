"""§11 Phase B2 — inline AI edits in the editor: the f5 capture, the transport, the review
overlay, and the one-undoable apply — plus the folded Chunk A (num_predict, the inline 60 s
bound). Design and measured record: `docs/ai-integration.md` §0f.

The acceptance list, by class:

* `PureInlineTest` — the context rule (selection and collapsed), the 4000-character cap, the
  fence extraction (fenced, bare, prose+fence, unclosed, empty), the revision pin. These are
  the pure decisions `services/ai.py` owns; table-tested without a widget (§6 pattern).
* `InlineTransportTest` — both request bodies carry `options.num_predict`; the inline door
  runs under its own 60 s bound (also against a real stalling socket) while chat keeps the
  300 s one; every refusal happens before the wire; nothing raises.
* `AiReviewScreenTest` — the overlay presents the diff, answers a/r/esc, and takes the
  keyboard with it: printable keys cannot reach the text area underneath.
* `InlineDesktopTest` — the whole flow in the live editor window: prompt-cancel sends nothing,
  no apply without the user's `a`, one undo reverses an apply, the pin refuses after any drift,
  reject/cancel are provable no-ops, window close and buffer switch drop the answer, the
  timeout notification names the loading cause, settings land on the next ask without a
  restart, `q` cannot leave through the review.
* `InlinePtyTest` — the key on the wire: raw `ESC[15~` (xterm `kf5`) opens the inline prompt
  over a real pty at TERM=xterm, exactly the class of proof §0 P6/P18 records demand.

The endpoint is fake where the network is not the subject (a real `AiService` through an
injected opener — the `test_ai.py` mechanism), real where it is (the stall test uses a
listening socket that never answers). No test sends a real AI request except the optional
live ones in `test_ai.py`, and none of this file's tests touch a port.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from textual.app import App
from textual.selection import Selection
from textual.widgets import Input, Static, TextArea

from nhsd.app import NhsdApp
from nhsd.apps.editor import view as editor_view_module
from nhsd.apps.editor.view import EditorView
from nhsd.services import ai
from nhsd.services.ai import (
    INLINE_REQUEST_TIMEOUT_SECONDS,
    MAX_INLINE_CONTEXT_CHARS,
    REQUEST_TIMEOUT_SECONDS,
    AiErrorKind,
    AiService,
    extract_replacement,
    plan_inline_target,
    revision_pin,
)
from nhsd.settings import AiSettings
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.ai_review import AiReviewScreen
from nhsd.widgets.dialog import PromptScreen
from tests.helpers import close_nhsd_handlers, wait_until
from tests.test_editor import desktop_env

#: The fenced shape the brief says to expect: small models wrap code no matter the prompt.
FENCED = "Sure! Here is the replacement:\n```python\nBRAVO\n```\nLet me know if you need more."


# -- the pure decisions --------------------------------------------------------------------------


class PureInlineTest(unittest.TestCase):
    """Context rule (selection and collapsed), the char cap, extraction, the pin — tables."""

    LINES = ["one", "two", "three", "four", "five"]

    def test_selection_target_is_the_selection_itself(self):
        target = plan_inline_target(self.LINES, (0, 1), (1, 2), (1, 2), 10)
        self.assertIsNotNone(target)
        # A real selection is taken EXACTLY: not widened, not snapped to lines.
        self.assertEqual(target.start, (0, 1))
        self.assertEqual(target.end, (1, 2))
        self.assertEqual(target.text, "ne\ntw")

    def test_collapsed_cursor_target_is_the_line_plus_context_lines(self):
        # TextArea has no `has_selection` — start == end IS the collapsed test, and this rule
        # mirrors it: cursor line ± ai.inline_context_lines, whole lines.
        target = plan_inline_target(self.LINES, (2, 3), (2, 3), (2, 3), 1)
        self.assertEqual((target.start, target.end), ((1, 0), (3, 4)))
        self.assertEqual(target.text, "two\nthree\nfour")

    def test_collapsed_context_clamps_at_document_edges(self):
        target = plan_inline_target(self.LINES, (0, 0), (0, 0), (0, 0), 10)
        self.assertEqual(target.start, (0, 0))
        self.assertEqual(target.end, (4, 4))
        self.assertEqual(target.text, "\n".join(self.LINES))

    def test_zero_context_collapsed_captures_the_cursor_line(self):
        target = plan_inline_target(self.LINES, (1, 2), (1, 2), (1, 2), 0)
        self.assertEqual((target.start, target.end), ((1, 0), (1, 3)))
        self.assertEqual(target.text, "two")

    def test_whitespace_only_capture_declines(self):
        self.assertIsNone(plan_inline_target(["   ", "\t"], (0, 0), (0, 3), (0, 0), 1))
        self.assertIsNone(plan_inline_target([], (0, 0), (0, 0), (0, 0), 10))

    def test_capture_is_hard_capped_at_4000_chars(self):
        lines = ["x" * 1000] * 20  # 20 001 chars joined — the cap must bite
        target = plan_inline_target(lines, (0, 0), (0, 0), (0, 0), 50,
                                     cap=MAX_INLINE_CONTEXT_CHARS)
        self.assertEqual(len(target.text), MAX_INLINE_CONTEXT_CHARS)

    def test_cap_cut_keeps_the_end_coordinate_with_the_text(self):
        # The rule that makes apply honest: the range end is cut WITH the text, so the slice
        # the coordinates describe and the string that was sent are the same bytes.
        lines = ["a" * 100, "b" * 100, "c" * 100]
        target = plan_inline_target(lines, (0, 0), (2, 100), (0, 0), 10, cap=150)
        self.assertEqual(len(target.text), 150)
        self.assertEqual(target.start, (0, 0))
        self.assertEqual(target.end, (1, 49))  # 100 + 1 newline + 49 characters = exactly 150
        rebuilt = "\n".join(lines)
        self.assertEqual(rebuilt[0:150], target.text)

    def test_cap_landing_on_a_newline_ends_at_the_next_line_start(self):
        target = plan_inline_target(["ab", "cd"], (0, 0), (1, 2), (0, 0), 1, cap=3)
        self.assertEqual(target.text, "ab\n")
        self.assertEqual(target.end, (1, 0))

    # -- extraction (fenced, bare, prose+fence) --------------------------------------------------

    def test_fenced_answer_extracts_the_first_fence(self):
        self.assertEqual(extract_replacement(FENCED), "BRAVO")

    def test_bare_answer_is_the_trimmed_whole(self):
        self.assertEqual(extract_replacement("  BRAVO\n"), "BRAVO")

    def test_prose_around_a_fence_yields_only_the_code(self):
        # First fence only: a second one is the model explaining its work — never the answer.
        self.assertEqual(
            extract_replacement("here:\n```\nx\n```\nas shown\n```\ny\n```"), "x"
        )

    def test_unclosed_fence_yields_what_arrived(self):
        # The `truncated=True` shape: the answer was cut mid-generation; the content is still
        # exactly what the model wrote inside the fence, and the overlay lets the user judge it.
        self.assertEqual(extract_replacement("```py\nhalf a line"), "half a line")

    def test_fence_only_answer_extracts_nothing(self):
        self.assertEqual(extract_replacement("```\n```"), "")

    def test_multiline_code_keeps_its_shape_and_indentation(self):
        self.assertEqual(
            extract_replacement("```python\nif x:\n    y = 1\n```"), "if x:\n    y = 1"
        )

    # -- the revision pin --------------------------------------------------------------------------

    def test_revision_pin_follows_text_range_and_buffer(self):
        base = revision_pin("buf/a.txt", "hello\nworld", (0, 0), (1, 5))
        self.assertEqual(base, revision_pin("buf/a.txt", "hello\nworld", (0, 0), (1, 5)))
        self.assertNotEqual(base, revision_pin("buf/a.txt", "hello  world", (0, 0), (1, 5)))
        self.assertNotEqual(base, revision_pin("buf/a.txt", "hello\nworld", (0, 1), (1, 5)))
        self.assertNotEqual(base, revision_pin("buf/b.txt", "hello\nworld", (0, 0), (1, 5)))
        # ANY change anywhere in the whole document moves it — not just inside the range.
        self.assertNotEqual(base, revision_pin("buf/a.txt", "hello\nworld!", (0, 0), (0, 5)))


# -- the transport (one door, two bounds, framed data) ---------------------------------------------


class _Spy:
    def __init__(self, respond=None, raises=None):
        self.calls: list = []
        self.respond = respond
        self.raises = raises

    def __call__(self, request, timeout=None):
        self.calls.append((request, timeout))
        if self.raises is not None:
            raise self.raises
        if self.respond is not None:
            return self.respond(request)
        return io.BytesIO(b"{}")


def _reply(text: str) -> io.BytesIO:
    return io.BytesIO(json.dumps({"message": {"role": "assistant", "content": text}}).encode())


class InlineTransportTest(unittest.TestCase):
    """`AiService.inline_edit` + the folded Chunk A payload — offline, opener-injected."""

    def _service(self, opener, **settings) -> AiService:
        defaults = dict(enabled=True, model="q:1", base_url="http://ollama.test")
        defaults.update(settings)
        return AiService(AiSettings(**defaults), opener=opener)

    def test_inline_body_is_system_instruction_plus_framed_data(self):
        spy = _Spy(respond=lambda request: _reply("X"))
        settings = AiSettings(enabled=True, model="q:1", base_url="http://ollama.test",
                              num_predict=256)
        service = AiService(settings, opener=spy)
        reply = service.inline_edit("UPPERCASE IT", "the selected\ncode here")
        self.assertIsNone(reply.error)
        self.assertEqual(reply.text, "X")
        request = spy.calls[-1][0]
        self.assertTrue(request.full_url.endswith("/api/chat"))
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(body["model"], "q:1")
        self.assertFalse(body["stream"])
        self.assertFalse(body["think"])
        self.assertEqual(body["options"], {"num_predict": 256})
        roles = [m["role"] for m in body["messages"]]
        self.assertEqual(roles, ["system", "user"], "one system message, then the ask — no more")
        self.assertEqual(body["messages"][0]["content"], settings.inline_instruction)
        user = body["messages"][1]["content"]
        # The data boundary is explicit, and both caller strings sit inside it whole (§9).
        self.assertIn("UPPERCASE IT", user)
        self.assertIn("BEGIN TEXT TO REPLACE", user)
        self.assertIn("the selected\ncode here", user)
        self.assertLess(user.index("UPPERCASE IT"), user.index("BEGIN TEXT TO REPLACE"))

    def test_chat_body_carries_the_same_num_predict(self):
        # Folded Chunk A, second half: the bound is the SETTINGS value on BOTH doors.
        spy = _Spy(respond=lambda request: _reply("ok"))
        self._service(spy, num_predict=64).chat("why?")
        body = json.loads(spy.calls[-1][0].data.decode("utf-8"))
        self.assertEqual(body["options"], {"num_predict": 64})

    def test_num_predict_out_of_schema_range_falls_back_on_the_wire(self):
        # A hand-built section that skipped `validate` sends the default, never nonsense
        # (the bounds are the schema's own numbers — imported, not restated here).
        spy = _Spy(respond=lambda request: _reply("ok"))
        self._service(spy, num_predict=5).inline_edit("ask", "text")
        body = json.loads(spy.calls[-1][0].data.decode("utf-8"))
        self.assertEqual(body["options"], {"num_predict": 1024})
        spy = _Spy(respond=lambda request: _reply("ok"))
        self._service(spy, num_predict=99_999).chat("ask")
        body = json.loads(spy.calls[-1][0].data.decode("utf-8"))
        self.assertEqual(body["options"], {"num_predict": 1024})

    def test_inline_request_runs_under_the_sixty_second_bound(self):
        spy = _Spy(respond=lambda request: _reply("X"))
        self._service(spy).inline_edit("ask", "text")
        self.assertEqual(spy.calls[-1][1], INLINE_REQUEST_TIMEOUT_SECONDS)
        self.assertEqual(INLINE_REQUEST_TIMEOUT_SECONDS, 60.0)

    def test_chat_request_keeps_the_three_hundred_second_bound(self):
        # RULING pinned: B2 does not move the chat panel's behaviour — same constant, same
        # call. The 300 s rationale (docs/ai-integration.md §0c cold-load measurements) stands.
        spy = _Spy(respond=lambda request: _reply("X"))
        self._service(spy).chat("ask")
        self.assertEqual(spy.calls[-1][1], REQUEST_TIMEOUT_SECONDS)
        self.assertEqual(REQUEST_TIMEOUT_SECONDS, 300.0)

    def test_disabled_gate_sends_the_inline_path_nowhere(self):
        spy = _Spy()
        reply = self._service(spy, enabled=False).inline_edit("ask", "text")
        self.assertIs(reply.error.kind, AiErrorKind.DISABLED)
        self.assertEqual(spy.calls, [])

    def test_empty_instruction_is_refused_before_the_wire(self):
        spy = _Spy()
        for blank in ("", "   ", "\n"):
            reply = self._service(spy).inline_edit(blank, "text")
            self.assertIs(reply.error.kind, AiErrorKind.EMPTY_PROMPT, repr(blank))
        self.assertEqual(spy.calls, [])

    def test_frame_over_cap_is_refused_before_the_wire(self):
        spy = _Spy()
        reply = self._service(spy).inline_edit("ask", "t" * (ai.MAX_PROMPT_CHARS + 1))
        self.assertIs(reply.error.kind, AiErrorKind.PROMPT_TOO_LARGE)
        self.assertEqual(spy.calls, [])

    def test_service_never_raises_on_the_inline_door(self):
        # The no-raise promise covers the second method exactly as it covers chat.
        for error in (ValueError("shape"), OSError("socket"), KeyError("k")):
            reply = self._service(_Spy(raises=error)).inline_edit("ask", "text")
            self.assertIsNotNone(reply.error, type(error).__name__)

    def test_inline_times_out_against_a_silent_server(self):
        # Real socket, real bound (the StallEndpointTest mechanism, applied to the new door):
        # the 60 s constant is not a poster value — patched short, it actually caps.
        server = ai_stall_server()
        server.start()
        self.addCleanup(server.stop)
        with mock.patch.object(ai, "INLINE_REQUEST_TIMEOUT_SECONDS", 0.3):
            service = AiService(AiSettings(
                enabled=True, model="q:1", base_url=f"http://127.0.0.1:{server.port}"
            ))
            started = time.monotonic()
            reply = service.inline_edit("ask", "text")
        self.assertIs(reply.error.kind, AiErrorKind.TIMEOUT)
        self.assertLess(time.monotonic() - started, 5.0, "the cap must actually cap")


def ai_stall_server():
    from tests.test_ai import _StallServer  # the real-socket fixture, reused, not restated

    return _StallServer()


# -- the review overlay (presentation + three answers + the keyboard) -------------------------------


class AiReviewScreenTest(unittest.IsolatedAsyncioTestCase):
    """The modal over a holder app: the diff it paints, the keys it answers, the focus it takes."""

    async def _holder(self, area_text: str = "alpha\nbravo\n"):
        class Holder(App[None]):
            def compose(self):
                yield TextArea(area_text)

        app = Holder()
        session = app.run_test(size=(90, 24))
        pilot = await session.__aenter__()
        await pilot.pause()

        async def _close() -> None:
            with contextlib.suppress(Exception):  # pragma: no cover - teardown of a torn app
                await session.__aexit__(None, None, None)

        self.addAsyncCleanup(_close)
        return app, pilot

    async def test_overlay_presents_range_numbers_and_unified_diff(self):
        app, pilot = await self._holder()
        screen = AiReviewScreen("s.txt", (1, 0), (1, 5), "bravo", "BRAVO", "upper it")
        app.push_screen(screen)
        await pilot.pause()
        self.assertIsInstance(app.screen, AiReviewScreen)
        header = app.screen.query_one("#ai-review-range", Static).content
        self.assertIn("lines 2", header, "the range's line numbers are stated (1-based)")
        ask = app.screen.query_one("#ai-review-ask", Static).content
        self.assertIn("upper it", str(ask), "what was asked is on the review surface")
        diff = app.screen.query_one("#ai-review-diff", Static).content.plain
        self.assertIn("-bravo", diff)
        self.assertIn("+BRAVO", diff)
        self.assertIn("@@", diff, "unified-diff hunk header carries its own line numbers")

    async def test_apply_and_reject_and_cancel_are_the_three_answers(self):
        for key, expected in (("a", "apply"), ("r", "reject"), ("escape", None)):
            app, pilot = await self._holder()
            results: list = []
            app.push_screen(AiReviewScreen("s.txt", (0, 0), (0, 5), "alpha", "A", ""),
                           results.append)
            await pilot.pause()
            await pilot.press(key)
            await pilot.pause()
            self.assertEqual(results, [expected], key)
            self.assertNotIsInstance(app.screen, AiReviewScreen, key)

    async def test_focus_leaves_the_text_area_and_printables_cannot_type(self):
        # The brief's pinned focus proof: while the review is up, the text area does not hold
        # the keyboard. Keys the overlay does not answer resolve against the MODAL CHAIN only
        # (8.2.8's `_modal_binding_chain` cuts at the modal — the document's screen is
        # off-chain), so they die without ever reaching the buffer behind it.
        app, pilot = await self._holder()
        area = app.query_one(TextArea)
        area.focus()
        await pilot.pause()
        self.assertIs(app.focused, area)
        results: list = []
        app.push_screen(AiReviewScreen("s.txt", (1, 0), (1, 5), "bravo", "BRAVO", ""),
                       results.append)
        await pilot.pause()
        self.assertIsNot(app.focused, area, "focus left the TextArea")
        before = area.text
        await pilot.press("z", "x", "k", "1", "full_stop", "space")
        await pilot.pause()
        self.assertEqual(area.text, before, "no printable reaches the buffer behind the review")
        await pilot.press("r")
        await pilot.pause()
        self.assertEqual(results, ["reject"])

    async def test_control_codes_never_paint_and_tabs_do(self):
        # §9 display rule with the B2 divergence: escape junk from a hostile model answer is
        # dropped; the indentation a code review MUST show survives.
        app, pilot = await self._holder()
        screen = AiReviewScreen("s.txt", (0, 0), (0, 1), "x", "\tx\x1b[31mred")
        app.push_screen(screen)
        await pilot.pause()
        body = screen.query_one("#ai-review-diff", Static).content.plain
        self.assertIn("\t", body, "tab indentation stays visible in a code diff")
        self.assertNotIn("\x1b", body, "no escape byte ever reaches the display string")


# -- the whole flow in the live editor window -------------------------------------------------------


class InlineDesktopTest(unittest.IsolatedAsyncioTestCase):
    """f5 → capture → prompt → worker → overlay → apply/refuse — through the real desktop."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-inline-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self.patches = mock.patch.dict(os.environ, desktop_env(self.root), clear=False)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace: WorkspaceScreen = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    async def _open_editor(self, text: str = "alpha\nbravo\ncharlie\n", name: str = "in.txt") -> EditorView:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        window = await self.workspace.context.open_app("editor")
        self.assertIsNotNone(window)
        await self.pilot.pause()
        view = self.workspace.window_manager.record_for_app("editor").content
        view.open_path(path)
        self.assertTrue(await wait_until(lambda: view.opens == 1, self.pilot, timeout=10))
        return view

    def _enable_ai(self) -> None:
        config = self.workspace.context.config
        config.ai.enabled = True
        config.ai.model = "q:1"
        config.ai.base_url = "http://ollama.test"

    def _router(self, *, reply=FENCED, chat_delay=0.0, in_flight=None, calls=None, tags=True):
        def opener(request, timeout=None):
            url = request.full_url
            if calls is not None:
                calls.append((request, timeout))
            if url.endswith("/api/tags"):
                return io.BytesIO(json.dumps(
                    {"models": [{"name": "q:1"}]}).encode()) if tags else io.BytesIO(b"{}")
            if in_flight is not None:
                in_flight.append(threading.current_thread().name)
            try:
                if chat_delay:
                    time.sleep(chat_delay)
                return _reply(reply)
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

    async def _ask(self, view: EditorView, instruction: str) -> None:
        """f5, then answer the prompt with the instruction (enter)."""
        await self.pilot.press("f5")
        self.assertTrue(await wait_until(
            lambda: isinstance(self.app.screen, PromptScreen), self.pilot, timeout=5),
            "the inline prompt never opened")
        box = self.app.screen.query_one(Input)
        box.value = instruction
        box.post_message(Input.Submitted(box, instruction))
        await self.pilot.pause()

    async def _review(self) -> AiReviewScreen:
        self.assertTrue(await wait_until(
            lambda: isinstance(self.app.screen, AiReviewScreen), self.pilot, timeout=10),
            "the review overlay never opened")
        return self.app.screen

    # -- the key and the quiet doors ----------------------------------------------------------

    async def test_f5_is_bound_on_the_view_and_named_on_the_hint_line(self) -> None:
        self.assertIn("f5", [binding.key for binding in EditorView.BINDINGS])
        self.assertIn("f5 ai edit", editor_view_module.HINT)

    async def test_esc_at_the_prompt_sends_nothing(self) -> None:
        calls: list = []
        self._enable_ai()
        with self._serve(self._router(calls=calls)):
            view = await self._open_editor()
            await self.pilot.press("f5")
            self.assertTrue(await wait_until(
                lambda: isinstance(self.app.screen, PromptScreen), self.pilot, timeout=5))
            await self.pilot.press("escape")
            await self.pilot.pause()
            self.assertNotIsInstance(self.app.screen, PromptScreen)
            self.assertEqual([c for c in calls if c[0].full_url.endswith("/api/chat")], [],
                             "a cancelled prompt must not put one byte on the wire")
            self.assertIsNone(view._inline)
            self.assertFalse(view._inline_busy)

    async def test_f5_declines_loudly_on_an_empty_target(self) -> None:
        self._enable_ai()
        with self._serve(self._router()):
            view = await self._open_editor(text="")
            notes_before = len(view.notes)
            await self.pilot.press("f5")
            await self.pilot.pause()
            self.assertEqual(len(view.notes), notes_before + 1, "one notification, one line")
            self.assertNotIsInstance(self.app.screen, PromptScreen, "nothing was asked for")

    # -- the flow -------------------------------------------------------------

    async def test_the_selection_flow_posts_the_selected_text_as_data(self) -> None:
        calls: list = []
        self._enable_ai()
        with self._serve(self._router(reply="B2", calls=calls)):
            view = await self._open_editor()
            view.area.selection = Selection((1, 0), (1, 5))
            await self.pilot.pause()
            await self._ask(view, "replace bravo")
            await self._review()
            bodies = [json.loads(request.data.decode("utf-8"))
                      for request, _t in calls if request.full_url.endswith("/api/chat")]
            user = bodies[-1]["messages"][1]["content"]
            self.assertIn("BEGIN TEXT TO REPLACE", user)
            self.assertIn("replace bravo", user)
            self.assertIn("bravo", user[user.index("BEGIN TEXT"):user.index("END TEXT")])
            self.assertEqual(bodies[-1]["options"],
                             {"num_predict": self.workspace.context.config.ai.num_predict})

    async def test_collapsed_flow_uses_the_context_lines_setting(self) -> None:
        # The context rule end to end: 1 line of radius around the cursor line, whole lines;
        # settings move it without a restart (the LIVE consumer, on the wire).
        calls: list = []
        self._enable_ai()
        config = self.workspace.context.config
        config.ai.inline_context_lines = 1
        text = "\n".join(f"line{i}" for i in range(12)) + "\n"
        with self._serve(self._router(reply="B2", calls=calls)):
            view = await self._open_editor(text, "ctx.txt")
            view.area.move_cursor((5, 2))
            await self.pilot.pause()
            await self._ask(view, "fix it")
            await self._review()
            await self.pilot.press("r")
            await self.pilot.pause()
            user = json.loads(
                [r for r, _t in calls if r.full_url.endswith("/api/chat")][-1].data.decode()
            )["messages"][1]["content"]
            self.assertIn("line4\nline5\nline6", user)
            self.assertNotIn("line1\n", user, "radius 1 does not sweep the whole buffer")
            config.ai.inline_context_lines = 3
            view.area.move_cursor((5, 2))
            await self._ask(view, "fix it wider")
            await self._review()
            await self.pilot.press("r")
            await self.pilot.pause()
            user = json.loads(
                [r for r, _t in calls if r.full_url.endswith("/api/chat")][-1].data.decode()
            )["messages"][1]["content"]
            self.assertIn("line2\nline3", user, "the new radius applies to the NEXT ask, live")

    async def test_the_buffer_never_moves_until_the_user_applies(self) -> None:
        # No silent edit, pinned at the strongest point: the answer has landed, the overlay is
        # open, the buffer is still byte-identical to before the request.
        original = "alpha\nbravo\ncharlie\n"
        self._enable_ai()
        with self._serve(self._router()):
            view = await self._open_editor(original)
            view.area.move_cursor((1, 1))
            await self.pilot.pause()
            await self._ask(view, "uppercase bravo")
            await self._review()
            self.assertEqual(view.area.text, original, "an unanswered proposal must not touch text")
            self.assertFalse(view.dirty, "and nothing dirties the buffer either")

    async def test_a_applies_and_r_rejects_inside_the_overlay(self) -> None:
        # Overlay a/r routing through the real window: apply lands the fenced content WITHOUT
        # the fences; reject afterwards changes nothing further.
        self._enable_ai()
        with self._serve(self._router()):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))
            await self.pilot.pause()
            await self._ask(view, "uppercase the line")
            await self._review()
            await self.pilot.press("a")
            self.assertTrue(await wait_until(
                lambda: view._inline is None and not view._inline_busy, self.pilot, timeout=5))
            await self.pilot.pause()
            self.assertNotIn("```", view.area.text, "extraction landed, fences did not")
            # Second ask on the now-modest buffer: reject it.
            view.area.move_cursor((0, 1))
            await self._ask(view, "again")
            await self._review()
            middle = view.area.text
            await self.pilot.press("r")
            await self.pilot.pause()
            self.assertEqual(view.area.text, middle, "r rejects; nothing moved")

    async def test_one_undo_reverses_the_whole_apply_and_the_apply_dirties(self) -> None:
        # The §11 B2 undo contract, three proofs: the edit is ONE `Edit` (one history batch),
        # one ctrl+z restores the pre-apply text, and dirty flipped like a keystroke would.
        original = "alpha\nbravo\ncharlie\n"
        self._enable_ai()
        with self._serve(self._router()):
            view = await self._open_editor(original)
            view.area.move_cursor((1, 1))
            await self.pilot.pause()
            self.assertFalse(view.dirty)
            await self._ask(view, "uppercase the buffer")
            await self._review()
            before_apply = view.area.text
            batches_before = len(view.area.history.undo_stack)
            await self.pilot.press("a")
            self.assertTrue(await wait_until(
                lambda: view.area.text != before_apply, self.pilot, timeout=5))
            applied = view.area.text
            self.assertTrue(view.dirty, "an applied edit dirties the buffer like typing")
            self.assertEqual(len(view.area.history.undo_stack), batches_before + 1,
                             "the apply is exactly one new undo batch")
            self.assertEqual(len(view.area.history.undo_stack[-1]), 1,
                             "and the batch is exactly one edit — `replace` records one Edit")
            view.area.focus()
            self.assertTrue(await wait_until(
                lambda: self.app.focused is view.area, self.pilot, timeout=5))
            await self.pilot.press("ctrl+z")
            self.assertTrue(await wait_until(
                lambda: view.area.text == original, self.pilot, timeout=5),
                "one undo must reverse one apply")

    async def test_apply_refuses_after_any_change_and_names_the_fix(self) -> None:
        # Revision-pin refusal: the buffer may be typed in while the request runs (that is the
        # feature), but `a` after a drift refuses, notifies, and leaves the drift untouched.
        self._enable_ai()
        with self._serve(self._router(reply="BRAVO", chat_delay=1.0)):
            view = await self._open_editor("alpha\nbravo\ncharlie\n")
            view.area.move_cursor((1, 1))
            await self.pilot.pause()
            await self._ask(view, "uppercase bravo")
            # editor stays usable mid-request — and the buffer now drifts. The drift is driven
            # through the buffer itself (a real `TextArea` edit, same Changed/dirty path a key
            # press takes) so the assertion tests the PIN, not the event-loop's typing latency.
            self.assertTrue(await wait_until(lambda: view._inline_busy, self.pilot, timeout=15))
            view.area.insert("!", (0, 0))
            await self.pilot.pause()
            drifted = view.area.text
            await self._review()
            notes_before = len(view.notes)
            await self.pilot.press("a")
            await self.pilot.pause()
            self.assertEqual(view.area.text, drifted, "a stale proposal never lands")
            self.assertEqual(len(view.notes), notes_before + 1, "one clear notification")
            self.assertTrue(any("changed" in n.lower() and "f5" in n for n in view.notes),
                            f"the refusal must name the re-invoke: {view.notes[-1]!r}")

    async def test_reject_and_cancel_leave_the_buffer_untouched(self) -> None:
        for key, word in (("r", "rejected"), ("escape", "cancelled")):
            self._enable_ai()
            with self._serve(self._router(reply="CHANGED")):
                view = await self._open_editor(f"keep {key}\n")
                view.area.move_cursor((0, 1))
                await self.pilot.pause()
                await self._ask(view, "change it")
                original = view.area.text
                await self._review()
                await self.pilot.press(key)
                self.assertTrue(await wait_until(
                    lambda: not isinstance(self.app.screen, AiReviewScreen), self.pilot, timeout=5))
                self.assertEqual(view.area.text, original, key)
                self.assertFalse(view.dirty, key)
                self.assertIsNone(view._inline, key)
                self.assertIn(word, (view._note or ""), key)

    async def test_the_timeout_line_names_loading_as_the_cause(self) -> None:
        # The ruling's sentence, earned on a real socket: a stalled endpoint + the inline bound
        # patched to 0.3 s (the StallEndpointTest mechanism) drives the genuine TIMEOUT shape,
        # and the inline note says what a 60 s silence on this box actually means.
        server = ai_stall_server()
        server.start()
        self.addCleanup(server.stop)
        config = self.workspace.context.config
        config.ai.enabled = True
        config.ai.model = "q:1"
        config.ai.base_url = f"http://127.0.0.1:{server.port}"
        with mock.patch.object(ai, "INLINE_REQUEST_TIMEOUT_SECONDS", 0.3):
            view = await self._open_editor()
            view.area.move_cursor((1, 1))
            await self._ask(view, "stall for me")
            self.assertTrue(
                await wait_until(lambda: len(view.notes) >= 1, self.pilot, timeout=8),
                "no notification arrived for a timed-out inline request",
            )
        self.assertTrue(any("loading" in n.lower() for n in view.notes),
                        f"the timeout line must name the cold-load cause: {view.notes}")
        self.assertFalse(view._inline_busy)
        self.assertNotIsInstance(self.app.screen, AiReviewScreen, "a failed ask opens nothing")

    async def test_an_unreachable_endpoint_reports_instead_of_crashing(self) -> None:
        # The companion shape (typed failure -> one notification -> editor alive). NO injected
        # opener here: the real `urllib` transport runs against the discard port (instant
        # connection refused) so the typed-error mapping itself is on trial (§6: every failure
        # is one line, never a crash, never a silent nothing).
        self._enable_ai()
        config = self.workspace.context.config
        config.ai.base_url = "http://127.0.0.1:9"
        view = await self._open_editor(name="err.txt")
        view.area.move_cursor((1, 1))
        await self._ask(view, "unreachable please")
        self.assertTrue(await wait_until(lambda: len(view.notes) >= 1, self.pilot, timeout=8))
        self.assertTrue(any("127.0.0.1:9" in n for n in view.notes), view.notes)
        self.assertNotIsInstance(self.app.screen, AiReviewScreen)

    async def test_fenced_model_answer_lands_without_the_fences(self) -> None:
        # End-to-end fence extraction: what applies is the CODE, not the markdown or the prose.
        self._enable_ai()
        with self._serve(self._router(reply=FENCED)):
            view = await self._open_editor("x = 1\n", "f.txt")
            view.area.selection = Selection((0, 4), (0, 5))
            await self.pilot.pause()
            await self._ask(view, "name it better")
            await self._review()
            await self.pilot.press("a")
            self.assertTrue(await wait_until(
                lambda: view.area.text == "x = BRAVO\n", self.pilot, timeout=5),
                f"apply landed the wrong bytes: {view.area.text!r}")
            self.assertNotIn("```", view.area.text)
            self.assertNotIn("Sure", view.area.text)

    # -- cancellation ----------------------------------------------------------------------

    async def test_closing_the_window_mid_request_drops_the_answer(self) -> None:
        in_flight: list = []
        self._enable_ai()
        with self._serve(self._router(reply="never", chat_delay=2.0, in_flight=in_flight)):
            view = await self._open_editor("clean buffer\n", "close.txt")
            view.area.move_cursor((0, 1))
            await self._ask(view, "hang please")
            self.assertTrue(await wait_until(lambda: bool(in_flight), self.pilot, timeout=10))
            record = self.workspace.window_manager.record_for_app("editor")
            self.assertTrue(self.workspace.close_window(record))
            self.assertTrue(await wait_until(lambda: not in_flight, self.pilot, timeout=10))
            self.assertTrue(await wait_until(
                lambda: len(list(view.workers)) == 0, self.pilot, timeout=5),
                "no worker may outlive the window")
            await self.pilot.pause(0.3)
            self.assertNotIsInstance(self.app.screen, AiReviewScreen,
                                     "a dead buffer gets no overlay, ever")

    async def test_changing_the_buffer_mid_request_drops_the_answer(self) -> None:
        other = self.root / "other.txt"
        other.write_text("second buffer\n", encoding="utf-8")
        self._enable_ai()
        with self._serve(self._router(reply="late", chat_delay=1.0)):
            view = await self._open_editor("first buffer\n", "sw.txt")
            view.area.move_cursor((0, 1))
            await self._ask(view, "ask about the first")
            self.assertTrue(await wait_until(lambda: view._inline_busy, self.pilot, timeout=5))
            view.open_path(other)  # the buffer moves under the request
            await self.pilot.pause(0.2)
            self.assertIsNone(view._inline)
            self.assertFalse(view._inline_busy)
            await self.pilot.pause(3.0)  # well past the fake answer landing
            self.assertNotIsInstance(self.app.screen, AiReviewScreen,
                                     "an answer to the old buffer opens nothing")

    async def test_one_request_per_window_and_the_editor_stays_usable(self) -> None:
        calls: list = []
        self._enable_ai()
        with self._serve(self._router(reply="slow", chat_delay=1.5, calls=calls)):
            view = await self._open_editor("usable\nbuffer\n")
            view.area.move_cursor((0, 1))
            await self._ask(view, "first ask")
            self.assertTrue(await wait_until(lambda: view._inline_busy, self.pilot, timeout=15))
            # mid-flight: a second f5 asks nothing, and the loop keeps answering edits — the
            # buffer edit below is the usable-editor proof (keys take the same Changed door).
            await self.pilot.press("f5")
            await self.pilot.pause()
            chats = [c for c in calls if c[0].full_url.endswith("/api/chat")]
            self.assertEqual(len(chats), 1, "no second request while one is in flight")
            view.area.insert("Z", (1, 6))
            await self.pilot.pause()
            self.assertIn("bufferZ", view.area.text, "the buffer takes edits mid-request")
            await self._review()  # the original answer lands; clean up with r
            await self.pilot.press("r")
            await self.pilot.pause()

    async def test_the_quit_chord_cannot_leave_through_the_overlay(self) -> None:
        # §11 P7's veto door: `q` is app-level priority, and the review answers it by REFUSING:
        # a desktop never exits through an unanswered proposal.
        self._enable_ai()
        with self._serve(self._router(reply="Q")):
            view = await self._open_editor("alpha\n")
            view.area.move_cursor((0, 1))
            await self._ask(view, "hold please")
            await self._review()
            await self.pilot.press("q")
            await self.pilot.pause()
            self.assertTrue(self.app.is_running, "q quit nothing while the review is open")
            self.assertIsInstance(self.app.screen, AiReviewScreen)
            self.assertEqual(view.area.text, "alpha\n")
            await self.pilot.press("escape")
            await self.pilot.pause()


# -- the key on the wire (real pty, TERM=xterm) -----------------------------------------------------


class InlinePtyTest(unittest.TestCase):
    """Raw `ESC[15~` through the real LinuxDriver: f5 opens the inline prompt end to end."""

    def test_f5_raw_bytes_open_the_inline_prompt_on_a_real_pty(self) -> None:
        import fcntl
        import struct
        import subprocess
        import termios

        root = Path(tempfile.mkdtemp(prefix="nhsd-pty-inline-"))
        self.addCleanup(shutil.rmtree, root, True)
        sample = root / "sample.txt"
        sample.write_text("hello pty\n", encoding="utf-8")
        env = desktop_env(root)
        env.pop("COLUMNS", None)
        env.pop("LINES", None)
        master, slave = os.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
        child = subprocess.Popen(
            [str(Path(__file__).resolve().parent.parent / ".venv" / "bin" / "python"), "-m", "nhsd"],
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

        try:
            self.assertTrue(wait_for(b"\x1b[?1049h", 30.0), "desktop never painted the alt screen")
            pump(1.5)
            os.write(master, b"\x10")  # ctrl+p — the palette, over the wire
            self.assertTrue(wait_for(b"Search", 15.0), "palette never painted")
            os.write(master, b"editor")
            pump(0.8)
            os.write(master, b"\r")
            pump(2.0)
            os.write(master, b"\x0f")  # ctrl+o — the open prompt
            self.assertTrue(wait_for(b"Open file", 15.0), "the open prompt never painted")
            os.write(master, str(sample).encode() + b"\r")
            self.assertTrue(wait_for(b"hello pty", 20.0), "the file never painted")
            # Clear the capture, then press f5 the way xterm sends it. The prompt box is
            # must-rewrite content (P4 rule): its appearance is proof the key reached the view.
            out.clear()
            os.write(master, b"\x1b[15~")
            self.assertTrue(wait_for(b"AI edit", 15.0),
                            "raw ESC[15~ did not open the inline prompt")
            out.clear()
            os.write(master, b"\x1b")  # esc cancels the prompt
            os.write(master, b"Z")     # and typing must land in the buffer again
            self.assertTrue(wait_for(b"Z", 10.0), "the buffer stopped taking keys after esc")
            self.assertNotIn(b"Traceback", bytes(out), "no crash crossed the wire")
            os.write(master, b"\x11")  # ctrl+q — the desktop exits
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


if __name__ == "__main__":
    unittest.main()
