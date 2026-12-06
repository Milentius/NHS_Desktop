"""§11 Phase B2 — the INLINE AI MATH, kept whole through Phase E: the capture rule (selection
and collapsed), the 4000-character cap, the fence extraction (fenced, bare, prose+fence,
unclosed, empty), the revision pin, and the transport door's shape and bounds (both bodies
carry `options.num_predict`; the inline 60 s bound against chat's untouched 300 s; every
refusal before the wire; nothing raises). Records: `docs/ai-integration.md` §§0f (B2) and
0g (E).

The SURFACE classes that lived here through B2 — the review overlay, the live-desktop flow,
the real-pty f5 leg — moved to `tests/test_ai_region.py` in Phase E, when the fullscreen
prompt+review was retired into the right-docked region. The B2 invariants they pin (no apply
without the user's `a`, one undo per apply, pin refusal after any drift, exact-group worker
cancellation, send-time capture) are listed there under their E names; NOTHING about the
math, the transport, or the bounds changed.

The endpoint is fake where the network is not the subject (a real `AiService` through an
injected opener — the `test_ai.py` mechanism), real where it is (the stall test uses a
listening socket that never answers). No test sends a real AI request and none touches a
live model.
"""

from __future__ import annotations

import io
import json
import time
import unittest
from pathlib import Path
from unittest import mock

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


if __name__ == "__main__":
    unittest.main()
