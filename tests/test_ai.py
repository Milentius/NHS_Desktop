"""§11 Phase B1 — local AI chat: typed service errors, settings, the editor's f9 panel.

Four layers, each tested where it lives (the Phase A file is the structural model):

* `BoundsAndShapeTest` / `FakeTransportTest` — the service's whole failure contract, **offline**
  with an injected opener: every `AiErrorKind` mapped from the real exception shapes urllib
  raises, the prompt/response caps, the disabled gate, credential scrubbing, and the promise that
  *no* oversized prompt and *no* auth header on the **Ollama** dialect ever reaches the wire. These
  are the mandatory offline tests the B1 brief names. (AI-1 gave `api_key` a consumer on the other
  dialect; `test_no_authorization_header_is_ever_built` still proves the local half, and
  `OpenaiDialectTest` owns the new half — header absent when the key is empty, exact when it is not.)
* `StallEndpointTest` — a **real TCP socket server** that accepts and never answers, on
  127.0.0.1 (loopback only, no internet, no Ollama needed): the timeout paths run on actual
  sockets, exactly like Phase A's stalled-hunspell case.
* `OpenaiDialectTest` — chunk AI-1 (docs/ai-integration.md §0j): the second dialect, offline on the
  same fake-opener pattern. `/v1/models` discovery, the pinned `/v1/chat/completions` body (with
  `think`/`options` provably ABSENT), `choices[0].message.content` and nothing else, the bearer
  header present-when-set and absent-when-empty, the 404 → `model_missing` shape, the read cap, the
  `ai.protocol` validate/degrade table, and `enabled=False` blocking all network on BOTH dialects.
* `StreamingServerTest` — a real loopback server that ignores `stream:false` and answers
  `text/event-stream` anyway: the promise is two-sided, so the reply must degrade to one
  `BAD_RESPONSE` line with no partial paint and no crash.
* `OllamaLiveTest` — the live local endpoint: model discovery, a real completion, a missing
  model. The whole class skips with an explicit reason when nothing is listening on
  127.0.0.1:11434 (a listening server with zero pulled models skips the chat cases on its own).
* `AiPanelWidgetTest` / `AiPanelDesktopTest` — the shared panel and its editor wiring: f9
  toggles (also from inside the prompt field), the panel declines to open below its own minimum
  and names the fix, the disabled/unreachable one-liners, busy ignores second submits, Insert
  lands at the cursor **in a buffer containing multibyte characters** and one undo reverses it,
  a window closed mid-request leaves no in-flight thread and no child process, and nothing the
  feature shows ever reaches disk or log (canary probe).

Test seams are the Phase A family: module constants patched with `mock.patch.object` (the
service reads its bounds at call time), and `EditorView`'s `AiService` name swapped for a
subclass that injects a fake opener — the real service code still runs every path.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from textual.geometry import Region
from textual.widgets import Button, Static

from nhsd.app import NhsdApp
from nhsd.apps.editor import view as editor_view_module
from nhsd.apps.editor.view import EditorView
from nhsd.services import ai
from nhsd.services.ai import (
    MAX_PROMPT_CHARS,
    MAX_RESPONSE_BYTES,
    MAX_RESPONSE_CHARS,
    AiService,
    AiState,
    AiErrorKind,
)
from nhsd.settings import AiSettings, overrides_of, validate
from nhsd.widgets.ai_chat import AiAnswerScroll, AiChatPanel
from nhsd.widgets.ai_composer import AiComposer
from nhsd.widgets.dialog import ChoiceScreen, PromptScreen
from tests.helpers import (
    CANARY_BLOCK,
    close_nhsd_handlers,
    paste_through_app,
    wait_until,
)
from tests.test_editor import desktop_env  # the editor suite's own throwaway-XDG recipe

#: B1's whole live layer is one optional local server. Probe it the way the feature does: if
#: nothing answers /api/tags in a second, the live class skips — loudly, and with a reason.
OLLAMA_URL = "http://127.0.0.1:11434"


def _ollama_listening() -> bool:
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=1.0) as response:
            json.loads(response.read(4096).decode("utf-8", "replace"))
        return True
    except Exception:  # noqa: BLE001 - every answer-nothing shape is a skip, not a failure
        return False


HAS_OLLAMA = _ollama_listening()


def reply_body(text: str) -> io.BytesIO:
    return io.BytesIO(json.dumps({"message": {"role": "assistant", "content": text}}).encode())


def tags_body(*names: str) -> io.BytesIO:
    return io.BytesIO(json.dumps({"models": [{"name": name} for name in names]}).encode())


class _Spy:
    """A fake opener: records every call, raises or answers as the test says."""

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


# -- bounds and the never-touch-the-wire rules (pure, offline) ---------------------------------


class BoundsAndShapeTest(unittest.TestCase):
    def test_disabled_blocks_every_network_call(self):
        spy = _Spy()  # any call is recorded; the assertion below is that none happens
        service = AiService(AiSettings(enabled=False, model="q:1"), opener=spy)
        self.assertIs(service.status().state, AiState.DISABLED)
        self.assertIs(service.chat("anything").error.kind, AiErrorKind.DISABLED)
        self.assertEqual(service.models(), ())
        self.assertEqual(spy.calls, [], "enabled=False must touch the network not once")

    def test_no_model_configured_is_refused_before_the_wire(self):
        spy = _Spy()
        service = AiService(AiSettings(enabled=True, model=""), opener=spy)
        self.assertIs(service.chat("hello?").error.kind, AiErrorKind.NOT_CONFIGURED)
        self.assertEqual(spy.calls, [])

    def test_empty_prompt_is_typed_not_sent(self):
        spy = _Spy()
        service = AiService(AiSettings(enabled=True, model="q:1"), opener=spy)
        for blank in ("", "   ", "\t\n "):
            self.assertIs(service.chat(blank).error.kind, AiErrorKind.EMPTY_PROMPT, repr(blank))
        self.assertEqual(spy.calls, [])

    def test_oversized_prompt_is_refused_before_the_wire(self):
        spy = _Spy()
        service = AiService(AiSettings(enabled=True, model="q:1"), opener=spy)
        reply = service.chat("x" * (MAX_PROMPT_CHARS + 1))
        self.assertIs(reply.error.kind, AiErrorKind.PROMPT_TOO_LARGE)
        self.assertIn(str(MAX_PROMPT_CHARS), reply.error.detail)
        self.assertEqual(spy.calls, [], "the cap exists so no unbounded body is ever posted")

    def test_origin_and_errors_never_carry_credentials(self):
        settings = AiSettings(
            enabled=True, model="q:1", base_url="http://secretuser:s3cret@127.0.0.1:9"
        )
        service = AiService(
            settings, opener=_Spy(raises=urllib.error.URLError(ConnectionRefusedError()))
        )
        self.assertEqual(service.origin(), "http://127.0.0.1:9")
        status = service.status()
        self.assertIs(status.state, AiState.UNREACHABLE)
        blob = repr(status) + repr(status.error) + service.origin()
        for leak in ("secretuser", "s3cret"):
            self.assertNotIn(leak, blob, "userinfo must never reach a UI/log string")

    def test_origin_rebrackets_ipv6_literals(self):
        service = AiService(AiSettings(enabled=True, base_url="http://[::1]:11434"))
        self.assertEqual(service.origin(), "http://[::1]:11434")

    def test_no_authorization_header_is_ever_built(self):
        # Chunk AI-1 gave `api_key` a consumer — on the OPENAI dialect only. This B1 pin stands
        # exactly as written (the settings default is `ollama`), and `OpenaiDialectTest` carries
        # the other half: the header is absent when the key is empty and byte-exact when it is set.
        spy = _Spy(respond=lambda request: reply_body("ok"))
        service = AiService(
            AiSettings(enabled=True, model="q:1", api_key="sk-should-not-travel"), opener=spy
        )
        service.chat("hello")
        request = spy.calls[-1][0]
        self.assertIsNone(request.get_header("Authorization"), "B1 sends no auth header, ever")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertNotIn("sk-should-not-travel", repr(request))


# -- the typed-error mapping table (fake transport, offline) ------------------------------------


class FakeTransportTest(unittest.TestCase):
    def _service(self, settings=None, **kw) -> AiService:
        return AiService(settings or AiSettings(enabled=True, model="q:1"), **kw)

    def test_chat_reads_the_message_content_verbatim(self):
        service = self._service(opener=_Spy(respond=lambda request: reply_body("  hi there  ")))
        reply = service.chat("ask")
        self.assertIsNone(reply.error)
        self.assertEqual(reply.text, "  hi there  ")
        self.assertFalse(reply.truncated)

    def test_chat_body_is_the_pinned_minimal_shape(self):
        # One POST, one user message, whole answer, plain output, explicit generation bound —
        # the body is a contract the tests hold fixed, so no later edit can quietly grow it
        # into a context payload. §11 Phase B2's owner ruling added the one `options` line
        # (the folded Chunk A: `ai.num_predict` now reaches the wire for BOTH doors — the
        # inline body's own pin lives in `tests/test_ai_inline.py`); nothing else moved.
        spy = _Spy(respond=lambda request: reply_body("ok"))
        self._service(opener=spy).chat("why?")
        request = spy.calls[-1][0]
        self.assertTrue(request.full_url.endswith("/api/chat"))
        self.assertEqual(
            json.loads(request.data.decode("utf-8")),
            {
                "model": "q:1",
                "messages": [{"role": "user", "content": "why?"}],
                "stream": False,
                "think": False,
                "options": {"num_predict": 1024},
            },
        )

    def test_generate_shape_is_understood_too(self):
        service = self._service(
            opener=_Spy(respond=lambda request: io.BytesIO(json.dumps({"response": "gen"}).encode()))
        )
        self.assertEqual(service.chat("ask").text, "gen")

    def test_oversized_response_truncates_with_the_flag(self):
        big = "y" * (MAX_RESPONSE_CHARS + 5)
        service = self._service(opener=_Spy(respond=lambda request: reply_body(big)))
        reply = service.chat("ask")
        self.assertEqual(len(reply.text), MAX_RESPONSE_CHARS)
        self.assertTrue(reply.truncated, "truncation is reported, never silent")

    def test_malformed_json_is_bad_response(self):
        service = self._service(opener=_Spy(respond=lambda request: io.BytesIO(b"<html>nope")))
        self.assertIs(service.chat("ask").error.kind, AiErrorKind.BAD_RESPONSE)

    def test_wrong_field_types_are_bad_response(self):
        for payload in (b'{"message": {"content": 42}}', b'{"message": "x"}', b"[1, 2]", b"{}"):
            service = self._service(
                opener=_Spy(respond=lambda request, p=payload: io.BytesIO(p))
            )
            self.assertIs(service.chat("ask").error.kind, AiErrorKind.BAD_RESPONSE, payload)

    def test_timeout_shapes_map_to_timeout(self):
        for error in (TimeoutError(), urllib.error.URLError(TimeoutError())):
            service = self._service(opener=_Spy(raises=error))
            self.assertIs(service.chat("ask").error.kind, AiErrorKind.TIMEOUT, repr(error))

    def test_connection_shapes_map_to_unreachable(self):
        errors = [
            urllib.error.URLError(ConnectionRefusedError()),
            urllib.error.URLError(OSError(101, "Network unreachable")),
            ConnectionRefusedError("bare"),
            OSError(111, "Connection refused"),
        ]
        for error in errors:
            service = self._service(opener=_Spy(raises=error))
            self.assertIs(service.chat("ask").error.kind, AiErrorKind.UNREACHABLE, repr(error))

    def test_http_500_is_http_error_and_names_the_code(self):
        error = urllib.error.HTTPError("http://h/api/chat", 500, "boom", {}, io.BytesIO(b"{}"))
        reply = self._service(opener=_Spy(raises=error)).chat("ask")
        self.assertIs(reply.error.kind, AiErrorKind.HTTP_ERROR)
        self.assertIn("500", reply.error.detail)

    def test_http_404_is_the_model_missing_kind(self):
        body = io.BytesIO(json.dumps({"error": "model 'q:1' not found"}).encode())
        error = urllib.error.HTTPError("http://h/api/chat", 404, "Not Found", {}, body)
        reply = self._service(opener=_Spy(raises=error)).chat("ask")
        self.assertIs(reply.error.kind, AiErrorKind.MODEL_MISSING)
        self.assertIn("not found", reply.error.detail)

    def test_status_reads_the_tag_list(self):
        service = self._service(
            settings=AiSettings(enabled=True, model=""),  # no configured name: a pure read
            opener=_Spy(respond=lambda request: tags_body("a:1", "b:2")),
        )
        status = service.status()
        self.assertIs(status.state, AiState.REACHABLE)
        self.assertEqual(status.models, ("a:1", "b:2"))
        self.assertEqual(service.models(), ("a:1", "b:2"))

    def test_status_marks_a_missing_configured_model(self):
        service = self._service(
            settings=AiSettings(enabled=True, model="ghost:9"),
            opener=_Spy(respond=lambda request: tags_body("a:1", "b:2")),
        )
        status = service.status()
        self.assertIs(status.state, AiState.MODEL_MISSING)
        self.assertEqual(status.configured, "ghost:9")
        self.assertEqual(status.models, ("a:1", "b:2"), "the options that DO exist stay listed")

    def test_status_garbage_is_a_typed_failure(self):
        service = self._service(opener=_Spy(respond=lambda request: io.BytesIO(b"nonsense")))
        status = service.status()
        self.assertIs(status.state, AiState.UNREACHABLE)
        self.assertIs(status.error.kind, AiErrorKind.BAD_RESPONSE)

    def test_a_flooding_server_is_cut_at_the_read_cap(self):
        flood = b'{"message": {"content": "' + b"z" * (4 * MAX_RESPONSE_BYTES) + b'"}}'
        service = self._service(opener=_Spy(respond=lambda request: io.BytesIO(flood)))
        reply = service.chat("ask")
        self.assertIsNotNone(reply.error, "the cap turns a flood into a typed answer")
        self.assertIs(reply.error.kind, AiErrorKind.BAD_RESPONSE)

    def test_nothing_raises_out_of_the_service(self):
        # The brief's hard rule, hammered: every failure shape answers data, raises nothing.
        shapes = [
            TimeoutError(),
            urllib.error.URLError(OSError()),
            urllib.error.HTTPError("u", 418, "teapot", {}, io.BytesIO(b"")),
            ValueError("unexpected transport bug"),
            RuntimeError("unexpected transport bug"),
        ]
        for error in shapes:
            service = self._service(opener=_Spy(raises=error))
            reply = service.chat("ask")  # must not raise
            self.assertTrue(reply.text or reply.error is not None, repr(error))


# -- the second dialect (chunk AI-1): the OpenAI-compatible shape, offline ----------------------


def openai_models_body(*ids: str) -> io.BytesIO:
    """`GET /v1/models` as an OpenAI-compatible server answers it, unknown fields included."""
    return io.BytesIO(json.dumps(
        {
            "object": "list",
            "data": [
                {"id": name, "object": "model", "created": 1700000000, "owned_by": "whoever"}
                for name in ids
            ],
        }
    ).encode())


def openai_reply_body(text: str, **extra) -> io.BytesIO:
    """`POST /v1/chat/completions` — the shipped shape plus whatever a chatty server adds."""
    payload = {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "q:1",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": text},
             "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
    }
    payload.update(extra)
    return io.BytesIO(json.dumps(payload).encode())


class OpenaiDialectTest(unittest.TestCase):
    """Chunk AI-1: the same two doors, the other dialect, proven on the exact wire.

    Every case uses the file's existing fake-opener pattern (`_Spy`), because the promise under
    test is what leaves the box and what is read back — not whether some vendor's server is up.
    """

    def _service(self, settings: AiSettings, opener) -> AiService:
        return AiService(settings, opener=opener)

    def _openai(self, **kw) -> AiSettings:
        defaults = dict(enabled=True, model="q:1", protocol="openai",
                        base_url="http://endpoint.test:8000")
        defaults.update(kw)
        return AiSettings(**defaults)

    # -- discovery ----------------------------------------------------------------------

    def test_discovery_asks_v1_models_and_the_panel_gets_the_same_tuple(self):
        spy = _Spy(respond=lambda request: openai_models_body("qwen/qwen3.5:0.8b", "llama3.2"))
        status = self._service(self._openai(model=""), spy).status()
        request, _timeout = spy.calls[-1]
        self.assertEqual(request.full_url, "http://endpoint.test:8000/v1/models")
        self.assertEqual(request.get_method(), "GET", "discovery is a read, never a post")
        self.assertIsNone(request.data, "no body on the model list")
        self.assertIs(status.state, AiState.REACHABLE)
        # The cycler's contract is unchanged: `models()` is the same tuple the Ollama dialect
        # produces, so `build_rows(ai_models=…)` and `ModelPickerScreen` needed no edit (§0j).
        self.assertEqual(status.models, ("qwen/qwen3.5:0.8b", "llama3.2"))
        self.assertEqual(self._service(self._openai(model=""), spy).models(), status.models)

    def test_discovery_never_asks_the_ollama_path_on_this_dialect(self):
        spy = _Spy(respond=lambda request: openai_models_body("a"))
        self._service(self._openai(), spy).status()
        self.assertNotIn("/api/tags", spy.calls[-1][0].full_url)

    def test_the_ollama_tag_list_is_not_a_model_list_here(self):
        """The parsers are dialect-bound: `{"models": […]}` is not the `/v1/models` shape."""
        service = self._service(
            self._openai(), _Spy(respond=lambda request: tags_body("a:1", "b:2"))
        )
        status = service.status()
        self.assertIs(status.state, AiState.UNREACHABLE)
        self.assertIs(status.error.kind, AiErrorKind.BAD_RESPONSE)

    def test_discovery_skips_entries_without_a_usable_id(self):
        body = io.BytesIO(json.dumps({"data": [
            {"id": "good:1"}, {"id": ""}, {"name": "no-id"}, "junk", {"id": 7}, {"id": "good:2"},
        ]}).encode())
        service = self._service(self._openai(), _Spy(respond=lambda request: body))
        self.assertEqual(service.models(), ("good:1", "good:2"))

    def test_an_empty_model_list_is_a_real_answer(self):
        service = self._service(
            self._openai(model=""), _Spy(respond=lambda request: openai_models_body())
        )
        status = service.status()
        self.assertIs(status.state, AiState.REACHABLE)
        self.assertEqual(status.models, (), "serving zero models is not a failure")

    def test_a_named_model_the_server_does_not_have_is_model_missing(self):
        service = self._service(
            self._openai(model="ghost:9"),
            _Spy(respond=lambda request: openai_models_body("a:1")),
        )
        self.assertIs(service.status().state, AiState.MODEL_MISSING)
        named = self._service(
            self._openai(model="a:1"),
            _Spy(respond=lambda request: openai_models_body("a:1", "b:2")),
        )
        self.assertIs(named.status().state, AiState.REACHABLE, "a name the ids carry is a match")

    # -- the two doors' bodies ----------------------------------------------------------

    def test_chat_body_is_the_pinned_openai_shape(self):
        """The wire, literally: four keys, and the two Ollama-only ones ABSENT."""
        spy = _Spy(respond=lambda request: openai_reply_body("ok"))
        self._service(self._openai(), spy).chat("why?")
        request, timeout = spy.calls[-1]
        self.assertEqual(request.full_url, "http://endpoint.test:8000/v1/chat/completions")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(timeout, ai.REQUEST_TIMEOUT_SECONDS)
        self.assertEqual(
            json.loads(request.data.decode("utf-8")),
            {
                "model": "q:1",
                "messages": [{"role": "user", "content": "why?"}],
                "stream": False,
                "max_tokens": 1024,
            },
        )
        body = json.loads(request.data.decode("utf-8"))
        self.assertNotIn("think", body, "an Ollama key: a strict OpenAI server rejects it")
        self.assertNotIn("options", body, "the OpenAI bound is `max_tokens`, not `options`")

    def test_max_tokens_carries_the_clamped_num_predict(self):
        for value, expected in ((16, ai.AI_NUM_PREDICT_DEFAULT), (99999, ai.AI_NUM_PREDICT_DEFAULT),
                                (256, 256)):
            spy = _Spy(respond=lambda request: openai_reply_body("ok"))
            self._service(self._openai(num_predict=value), spy).chat("ask")
            body = json.loads(spy.calls[-1][0].data.decode("utf-8"))
            self.assertEqual(body["max_tokens"], expected, value)

    def test_chat_reads_message_content_and_ignores_everything_else(self):
        spy = _Spy(respond=lambda request: openai_reply_body(
            "  the answer  ",
            reasoning="a whole thinking trace nobody asked for",
            choices=[{"index": 0, "message": {"role": "assistant", "content": "  the answer  ",
                                              "tool_calls": []},
                      "finish_reason": "stop"}],
        ))
        reply = self._service(self._openai(), spy).chat("ask")
        self.assertIsNone(reply.error)
        self.assertEqual(reply.text, "  the answer  ", "verbatim, like the Ollama door")
        self.assertFalse(reply.truncated)

    def test_a_second_choice_is_not_read_and_an_empty_choices_is_a_failure(self):
        for payload in (
            {"choices": []},
            {"choices": [{"message": {"content": 42}}]},
            {"choices": [{"message": "x"}]},
            {"choices": "nope"},
            {"object": "chat.completion", "text": "a completions-shape answer"},
            {},
        ):
            body = io.BytesIO(json.dumps(payload).encode())
            reply = self._service(
                self._openai(), _Spy(respond=lambda request, b=body: b)
            ).chat("ask")
            self.assertIs(reply.error.kind, AiErrorKind.BAD_RESPONSE, payload)
            self.assertEqual(reply.text, "", "a failure paints nothing")

    def test_the_oversized_answer_truncates_with_the_flag_on_this_dialect_too(self):
        big = "y" * (MAX_RESPONSE_CHARS + 5)
        service = self._service(
            self._openai(), _Spy(respond=lambda request: openai_reply_body(big))
        )
        reply = service.chat("ask")
        self.assertEqual(len(reply.text), MAX_RESPONSE_CHARS)
        self.assertTrue(reply.truncated, "the cap honesty rules are shared, not copied")

    def test_inline_edit_body_is_the_same_messages_through_the_same_door(self):
        spy = _Spy(respond=lambda request: openai_reply_body("def f():\n    pass"))
        service = self._service(self._openai(inline_instruction="Be terse."), spy)
        with mock.patch.object(ai, "INLINE_REQUEST_TIMEOUT_SECONDS", 12.0):
            reply = service.inline_edit("make it lazy", "x = 1")
        request, timeout = spy.calls[-1]
        self.assertEqual(request.full_url, "http://endpoint.test:8000/v1/chat/completions")
        self.assertEqual(timeout, 12.0, "the inline bound is the inline bound on either dialect")
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
        self.assertEqual(body["messages"][0]["content"], "Be terse.")
        self.assertIn("BEGIN TEXT TO REPLACE", body["messages"][1]["content"])
        self.assertEqual(body["max_tokens"], 1024)
        self.assertNotIn("options", body)
        self.assertNotIn("think", body)
        self.assertEqual(reply.text, "def f():\n    pass")

    def test_the_refusals_still_happen_before_the_wire(self):
        """The gate order is the transport's, not the dialect's: nothing here reaches a socket."""
        spy = _Spy()
        self.assertIs(self._service(self._openai(model=""), spy).chat("ask").error.kind,
                      AiErrorKind.NOT_CONFIGURED)
        self.assertIs(self._service(self._openai(), spy).chat("   ").error.kind,
                      AiErrorKind.EMPTY_PROMPT)
        self.assertIs(self._service(self._openai(), spy).chat("x" * (MAX_PROMPT_CHARS + 1))
                      .error.kind, AiErrorKind.PROMPT_TOO_LARGE)
        self.assertIs(self._service(self._openai(), spy).inline_edit("", "data").error.kind,
                      AiErrorKind.EMPTY_PROMPT)
        self.assertEqual(spy.calls, [])

    # -- the bearer token ---------------------------------------------------------------

    def test_authorization_header_is_the_exact_wire_when_a_key_is_set(self):
        for path, call in (
            ("/v1/models", lambda s: s.status()),
            ("/v1/chat/completions", lambda s: s.chat("ask")),
        ):
            spy = _Spy(respond=lambda request: openai_reply_body("ok"))
            call(self._service(self._openai(api_key="sk-test-abcdef"), spy))
            request = spy.calls[-1][0]
            self.assertTrue(request.full_url.endswith(path), path)
            self.assertEqual(request.get_header("Authorization"), "Bearer sk-test-abcdef",
                             "one spelling: `Bearer` + the key, nothing else")
            if path == "/v1/models":
                self.assertIsNone(request.get_header("Content-type"), "a GET carries no body header")
            else:
                self.assertEqual(request.get_header("Content-type"), "application/json")

    def test_no_authorization_header_when_the_key_is_empty(self):
        for key in (None, "", "   "):
            spy = _Spy(respond=lambda request: openai_reply_body("ok"))
            self._service(self._openai(api_key=key), spy).chat("ask")
            self.assertIsNone(spy.calls[-1][0].get_header("Authorization"),
                              f"an empty key ({key!r}) is no key: no header, not an empty one")

    def test_the_ollama_dialect_still_never_sends_the_token(self):
        """B1's pin, restated for the field's new life: local endpoint, key set, header absent."""
        spy = _Spy(respond=lambda request: reply_body("ok"))
        service = AiService(
            AiSettings(enabled=True, model="q:1", api_key="sk-should-not-travel"), opener=spy
        )
        service.chat("hello")
        self.assertIsNone(spy.calls[-1][0].get_header("Authorization"))
        service.status()
        self.assertIsNone(spy.calls[-1][0].get_header("Authorization"))
        self.assertNotIn("sk-should-not-travel", repr(spy.calls[-1][0]))

    def test_the_token_never_reaches_a_log_line_or_an_error_detail(self):
        spy = _Spy(raises=urllib.error.URLError(ConnectionRefusedError()))
        service = self._service(self._openai(api_key="sk-leak-canary"), spy)
        records: list = []

        class Capture(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        handler = Capture()
        logger = logging.getLogger("nhsd.ai")
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        reply = service.chat("ask")
        blob = "\n".join(records) + repr(reply) + service.origin()
        self.assertNotIn("sk-leak-canary", blob, "a token is not display data (§9)")

    def test_credentials_still_never_travel_in_the_url(self):
        """The shape validator is untouched by AI-1: userinfo is refused at the door."""
        config, warnings = validate({"ai": {"base_url": "http://u:p@host.test:11434",
                                            "protocol": "openai"}})
        self.assertEqual(config.ai.base_url, "http://127.0.0.1:11434")
        self.assertTrue(any(w.startswith("ai.base_url") for w in warnings))

    # -- the typed errors, on this dialect ----------------------------------------------

    def test_http_404_is_the_model_missing_shape(self):
        body = io.BytesIO(json.dumps(
            {"error": {"message": "The model `ghost` does not exist",
                       "type": "invalid_request_error", "code": 404}}
        ).encode())
        error = urllib.error.HTTPError("http://h/v1/chat/completions", 404, "Not Found", {}, body)
        reply = self._service(self._openai(), _Spy(raises=error)).chat("ask")
        self.assertIs(reply.error.kind, AiErrorKind.MODEL_MISSING)
        # Recorded limit, stated not hidden: the NESTED OpenAI error object is not parsed (only
        # Ollama's `{"error": "…"}` string shape is), so the detail names the code. The kind — the
        # thing the panel's one line is built on — is identical on both dialects.
        self.assertIn("404", reply.error.detail)

    def test_the_other_typed_errors_map_identically(self):
        for raises, kind in (
            (urllib.error.HTTPError("u", 500, "boom", {}, io.BytesIO(b"{}")),
             AiErrorKind.HTTP_ERROR),
            (urllib.error.URLError(ConnectionRefusedError()), AiErrorKind.UNREACHABLE),
            (TimeoutError(), AiErrorKind.TIMEOUT),
            (RuntimeError("shape nobody predicted"), AiErrorKind.BAD_RESPONSE),
        ):
            service = self._service(self._openai(), _Spy(raises=raises))
            self.assertIs(service.chat("ask").error.kind, kind, repr(raises))

    def test_a_flooding_server_is_cut_at_the_read_cap_on_this_dialect_too(self):
        flood = (b'{"choices": [{"message": {"content": "' + b"z" * (4 * MAX_RESPONSE_BYTES)
                 + b'"}}]}')
        service = self._service(self._openai(), _Spy(respond=lambda request: io.BytesIO(flood)))
        reply = service.chat("ask")
        self.assertIsNotNone(reply.error, "128 KiB is the ceiling on either dialect")
        self.assertIs(reply.error.kind, AiErrorKind.BAD_RESPONSE)

    # -- the gate, on both dialects -----------------------------------------------------

    def test_disabled_blocks_all_network_on_both_dialects(self):
        """The one promise AI-1 must not weaken: `enabled=False` touches nothing, twice."""
        for protocol in ("ollama", "openai"):
            spy = _Spy()  # any call is recorded; the assertion is that none happens
            service = AiService(
                AiSettings(enabled=False, model="q:1", protocol=protocol,
                           api_key="sk-never-sent"),
                opener=spy,
            )
            self.assertIs(service.status().state, AiState.DISABLED, protocol)
            self.assertEqual(service.models(), (), protocol)
            self.assertIs(service.chat("anything").error.kind, AiErrorKind.DISABLED, protocol)
            self.assertIs(service.inline_edit("do it", "x = 1").error.kind, AiErrorKind.DISABLED,
                          protocol)
            self.assertEqual(spy.calls, [], f"{protocol}: enabled=False must touch nothing")

    def test_the_default_dialect_is_ollama_and_the_old_wire_is_unchanged(self):
        """AI-1 ships a second shape, it does not move the first one's byte-for-byte contract."""
        settings = AiSettings(enabled=True, model="q:1")
        self.assertEqual(settings.protocol, "ollama", "the shipped default speaks Ollama")
        spy = _Spy(respond=lambda request: reply_body("ok"))
        AiService(settings, opener=spy).chat("why?")
        request = spy.calls[-1][0]
        self.assertTrue(request.full_url.endswith("/api/chat"))
        self.assertEqual(
            json.loads(request.data.decode("utf-8")),
            {"model": "q:1", "messages": [{"role": "user", "content": "why?"}],
             "stream": False, "think": False, "options": {"num_predict": 1024}},
        )

    def test_a_hand_built_section_that_skipped_validate_speaks_ollama(self):
        """One rule, one answer: only the exact word `openai` switches the dialect."""
        for value in ("OpenAI", " openai ", "OPENAI", "openai ", None, 0, "mistral"):
            spy = _Spy(respond=lambda request: reply_body("ok"))
            service = AiService(AiSettings(enabled=True, model="q:1", protocol=value), opener=spy)
            service.status()
            self.assertTrue(spy.calls[-1][0].full_url.endswith("/api/tags"), repr(value))
            service.chat("ask")
            self.assertIn("options", json.loads(spy.calls[-1][0].data.decode("utf-8")), repr(value))

    # -- the field's own validate/degrade table -----------------------------------------

    def test_protocol_validates_and_degrades_by_table(self):
        table = (
            # (stored value, answer, warned)
            ("ollama", "ollama", False),
            ("openai", "openai", False),
            ("", "ollama", True),           # an empty word is not a dialect
            ("Ollama", "ollama", True),     # the table is closed and case-exact
            ("open_ai", "ollama", True),
            ("azure-openai", "ollama", True),   # not a provider list, whatever the name says
            ("vllm", "ollama", True),
            ("ollama ", "ollama", True),    # `_one_of` compares verbatim; the reset is the default
            ("mistral", "ollama", True),
        )
        for stored, expected, warned in table:
            config, warnings = validate({"ai": {"protocol": stored}})
            self.assertEqual(config.ai.protocol, expected, repr(stored))
            self.assertEqual(bool(warnings), warned, f"{stored!r}: {warnings}")
            if warned:
                self.assertTrue(
                    any(w.startswith("ai.protocol must be one of ollama, openai")
                        for w in warnings),
                    f"{stored!r}: the warning must name the whole closed set: {warnings}",
                )
                self.assertTrue(all("\n" not in w for w in warnings), "one line per warning")

    def test_protocol_degrades_like_base_url_and_keeps_the_other_fields(self):
        config, warnings = validate({"ai": {"protocol": "claude", "base_url": "https://box.lan:8000",
                                           "model": "qwen/qwen3:4b"}})
        self.assertEqual(config.ai.protocol, "ollama", "the shipped default keeps the desktop working")
        self.assertEqual(config.ai.base_url, "https://box.lan:8000", "a neighbour field survives")
        self.assertEqual(config.ai.model, "qwen/qwen3:4b")
        self.assertEqual(len(warnings), 1, f"exactly one line: {warnings}")

    def test_protocol_round_trips_as_an_override_and_null_degrades(self):
        config, warnings = validate({"ai": {"protocol": "openai"}})
        self.assertEqual(warnings, [])
        self.assertEqual(overrides_of(config), {"ai": {"protocol": "openai"}})
        config, warnings = validate({"ai": {"protocol": None}})
        self.assertEqual(config.ai.protocol, "ollama")
        self.assertTrue(any(w.startswith("ai.protocol") for w in warnings))
        # The shipped default is never written: an ollama config stays clean (§6).
        self.assertEqual(overrides_of(validate({"ai": {"protocol": "ollama"}})[0]), {})




# -- real sockets, no Ollama needed -------------------------------------------------------------


class _StallServer:
    """A TCP listener that accepts and then says nothing — the hung-endpoint shape, for real."""

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(4)
        self.port = self._sock.getsockname()[1]
        self._stop = threading.Event()

    def start(self) -> None:
        def serve() -> None:
            self._sock.settimeout(0.2)
            while not self._stop.is_set():
                try:
                    conn, _ = self._sock.accept()
                except (TimeoutError, OSError):
                    continue
                threading.Thread(target=self._hold, args=(conn,), daemon=True).start()

        threading.Thread(target=serve, daemon=True).start()

    @staticmethod
    def _hold(conn: socket.socket) -> None:
        try:
            conn.recv(65536)  # read the request, answer nothing, sit
            time.sleep(10)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def stop(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass


class _SseServer:
    """A real one-shot HTTP listener that answers `text/event-stream` with whatever body it is given.

    The `StreamingServerTest` fixture: it deliberately ignores `stream:false`. The request is
    captured so the test can prove what was asked, and the reply is written and the socket closed
    (`Connection: close`, no Content-Length — the shape a chunked SSE endpoint leaves when it
    finishes), so `urllib` reads to EOF and the service sees one undivided blob.
    """

    def __init__(self, body: bytes) -> None:
        self._body = body
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(4)
        self.port = self._sock.getsockname()[1]
        self._stop = threading.Event()
        self.received = b""

    def start(self) -> None:
        def serve() -> None:
            self._sock.settimeout(0.2)
            while not self._stop.is_set():
                try:
                    conn, _ = self._sock.accept()
                except (TimeoutError, OSError):
                    continue
                threading.Thread(target=self._answer, args=(conn,), daemon=True).start()

        threading.Thread(target=serve, daemon=True).start()

    def _answer(self, conn: socket.socket) -> None:
        conn.settimeout(3.0)
        try:
            self.received = self._read_request(conn)
            head = (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/event-stream\r\n"
                b"Cache-Control: no-cache\r\n"
                b"Connection: close\r\n\r\n"
            )
            conn.sendall(head + self._body)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    @staticmethod
    def _read_request(conn: socket.socket) -> bytes:
        """Headers, plus the body the request announced — so the assertion sees the whole POST."""
        data = b""
        while True:
            try:
                chunk = conn.recv(65536)
            except OSError:
                break
            if not chunk:
                break
            data += chunk
            head, sep, rest = data.partition(b"\r\n\r\n")
            if not sep:
                continue
            length = 0
            for line in head.split(b"\r\n"):
                name, colon, value = line.partition(b":")
                if colon and name.strip().lower() == b"content-length":
                    try:
                        length = int(value.strip())
                    except ValueError:
                        length = 0
            if len(rest) >= length:
                break
        return data

    def stop(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass


class StallEndpointTest(unittest.TestCase):
    def test_status_times_out_against_a_silent_server(self):
        server = _StallServer()
        server.start()
        self.addCleanup(server.stop)
        with mock.patch.object(ai, "STATUS_TIMEOUT_SECONDS", 0.3):
            service = AiService(
                AiSettings(enabled=True, base_url=f"http://127.0.0.1:{server.port}")
            )
            started = time.monotonic()
            status = service.status()  # real socket, real bound
        self.assertIs(status.state, AiState.UNREACHABLE)
        self.assertIs(status.error.kind, AiErrorKind.TIMEOUT)
        self.assertLess(time.monotonic() - started, 5.0, "the cap must actually cap")

    def test_chat_times_out_against_a_silent_server(self):
        server = _StallServer()
        server.start()
        self.addCleanup(server.stop)
        with mock.patch.object(ai, "REQUEST_TIMEOUT_SECONDS", 0.3):
            service = AiService(
                AiSettings(
                    enabled=True, model="q:1", base_url=f"http://127.0.0.1:{server.port}"
                )
            )
            reply = service.chat("hello")
        self.assertIs(reply.error.kind, AiErrorKind.TIMEOUT)


class StreamingServerTest(unittest.TestCase):
    """AI-1's adversarial case (owner ruling 2026-12-18): a server that streams anyway.

    Non-streaming is a request this desktop makes AND a response it validates. This is a real
    socket that ignores `"stream": false` and answers `text/event-stream` in OpenAI's delta shape,
    so the whole `urllib` path runs against it — status line, headers, split body, close.
    """

    def test_a_streaming_answer_degrades_to_one_line_and_paints_nothing(self):
        chunks = b"".join(
            b'data: {"choices":[{"index":0,"delta":{"content":"' + word.encode("ascii")
            + b'"}}]}\n\n'
            for word in ("Hel", "lo ", "wor", "ld")
        ) + b"data: [DONE]\n\n"
        server = _SseServer(chunks)
        server.start()
        self.addCleanup(server.stop)
        service = AiService(AiSettings(
            enabled=True, model="q:1", protocol="openai",
            base_url=f"http://127.0.0.1:{server.port}",
        ))
        reply = service.chat("say hi")
        # The request really did ask for one complete answer (proven on the wire, not assumed).
        self.assertIn(b"POST /v1/chat/completions", server.received)
        self.assertIn(b'"stream": false', server.received)
        self.assertIs(reply.error.kind, AiErrorKind.BAD_RESPONSE, "SSE is not a chat completion")
        self.assertEqual(reply.text, "", "no partial paint: a fragment is not an answer")
        self.assertFalse(reply.truncated)
        self.assertNotIn("\n", reply.error.detail, "one honest status line")
        self.assertLessEqual(len(reply.error.detail), 80)
        # Discovery on the same lying server is a typed failure too, never a crash and never a
        # half-list: the panel falls back to the free-text prompt exactly as it does offline.
        status = service.status()
        self.assertIs(status.state, AiState.UNREACHABLE)
        self.assertIs(status.error.kind, AiErrorKind.BAD_RESPONSE)
        self.assertEqual(status.models, ())


# -- live Ollama (skips cleanly when it is not listening) ---------------------------------------


@unittest.skipUnless(
    HAS_OLLAMA,
    "live AI tests need a listening Ollama on 127.0.0.1:11434 (optional local model server); "
    "nothing answered /api/tags on this box",
)
class OllamaLiveTest(unittest.TestCase):
    def _live(self) -> tuple[AiService, tuple[str, ...]]:
        service = AiService(AiSettings(enabled=True, base_url=OLLAMA_URL))
        status = service.status()
        self.assertIs(status.state, AiState.REACHABLE, f"live status: {status}")
        return service, status.models

    def test_live_status_lists_the_models_the_server_really_has(self):
        _, models = self._live()
        probe = urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=2)
        raw = json.loads(probe.read().decode("utf-8", "replace"))
        self.assertEqual(models, tuple(m["name"] for m in raw.get("models", []) if m.get("name")))

    def test_live_chat_round_trip(self):
        _, models = self._live()
        if not models:
            self.skipTest("Ollama is listening but no model is pulled on this box")
        # Smallest pulled model, measured from the server's own size field: a cold 4B reasoning
        # model on an SBC-class box is minutes for one word (measured here: >120 s under suite
        # load — exactly what REQUEST_TIMEOUT_SECONDS exists to bound), and the timeout path is
        # already proven offline by StallEndpointTest. What this test pins is the live happy
        # path; if even the smallest model legitimately times out on this box, that is a load
        # fact, not a service defect, and it skips with its reason named.
        probe = urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=2)
        raw = json.loads(probe.read().decode("utf-8", "replace"))
        by_name = {m["name"]: int(m.get("size") or 10**15) for m in raw.get("models", []) if m.get("name")}
        smallest = min(models, key=lambda name: by_name.get(name, 10**15))
        service = AiService(AiSettings(enabled=True, base_url=OLLAMA_URL, model=smallest))
        started = time.monotonic()
        reply = service.chat("Reply with exactly one word: OK")
        if reply.error is not None and reply.error.kind is AiErrorKind.TIMEOUT:
            self.skipTest(
                f"live endpoint answered, but {smallest} did not complete one word within "
                f"{ai.REQUEST_TIMEOUT_SECONDS:g}s on this box — the timeout bound itself is "
                "proven offline (StallEndpointTest); this is machine capacity, not a defect"
            )
        self.assertIsNone(reply.error, f"live chat failed: {reply.error}")
        self.assertTrue(reply.text.strip(), "a real completion answered with text")
        self.assertLessEqual(time.monotonic() - started, ai.REQUEST_TIMEOUT_SECONDS + 5)

    def test_live_missing_model_is_typed_not_raised(self):
        self._live()  # proves the server itself is up before the missing-model probes
        missing = AiService(
            AiSettings(enabled=True, base_url=OLLAMA_URL, model="nhsd-b1-absent/ghost:0")
        )
        self.assertIs(missing.status().state, AiState.MODEL_MISSING)
        self.assertIs(missing.chat("hi").error.kind, AiErrorKind.MODEL_MISSING)


# -- the panel widget, bare-mounted ---------------------------------------------------------------


class AiPanelWidgetTest(unittest.IsolatedAsyncioTestCase):
    """The shared widget alone: its surface, its messages, its display hygiene (§9)."""

    async def _mount(self, size=(80, 24)):
        from textual.app import App

        collected: list = []

        class Harness(App[None]):
            ENABLE_COMMAND_PALETTE = False

            def on_ai_chat_panel_submitted(self, event):
                collected.append(("submitted", event.prompt))

            def on_ai_chat_panel_insert_requested(self, event):
                collected.append(("insert", None))

            def on_ai_chat_panel_cleared(self, event):
                collected.append(("cleared", None))

            async def on_mount(self) -> None:
                await self.screen.mount(AiChatPanel())

        app = Harness()
        session = app.run_test(size=size)
        pilot = await session.__aenter__()
        self.addAsyncCleanup(self._close_session, session)
        await pilot.pause()
        return app, pilot, app.query_one(AiChatPanel), collected

    @staticmethod
    async def _close_session(session):
        try:
            await session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    async def test_the_surface_is_prompt_response_and_exactly_two_buttons(self):
        _, _, panel, _ = await self._mount()
        # AI-2 retarget (named, strength kept): the prompt became a multi-line `AiComposer`
        # by construction (the brief's item 1), so the surface query follows the widget;
        # every assertion itself is unchanged.
        self.assertIsNotNone(panel.query_one("#ai-prompt", AiComposer))
        self.assertIsNotNone(panel.query_one("#ai-response", Static))
        buttons = list(panel.query(Button))
        self.assertEqual(len(buttons), 2, "exactly Insert and Clear — no third control")
        self.assertEqual({button.id for button in buttons}, {"ai-insert", "ai-clear"})
        self.assertEqual({str(button.label) for button in buttons}, {"Insert", "Clear"})

    async def test_blank_prompt_posts_nothing_and_busy_ignores_submits(self):
        # AI-2 retarget (named, strength kept): the submit door moved from `enter` (now a
        # newline — pinned by test_enter_inserts_a_newline_and_never_submits) to the ruled
        # `ctrl+g` chord. Both gates — blank never posts, busy never queues — are the same
        # assertions on the new door.
        _, pilot, panel, seen = await self._mount()
        await pilot.press("space", "space")  # a whitespace-only question
        await pilot.press("ctrl+g")
        await pilot.pause()
        self.assertEqual(seen, [], "an all-blank prompt asks nothing of the model")
        panel.set_busy(True)
        await pilot.press("q")
        await pilot.press("ctrl+g")
        await pilot.pause()
        self.assertEqual(seen, [], "a submit while busy is ignored, never queued")

    async def test_enter_inserts_a_newline_and_never_submits(self):
        """AI-2 item 1, the closed door: Enter is a newline now — the old `Input` contract
        (enter submits) must NOT survive, and nothing may post while typing multi-line."""
        _, pilot, panel, seen = await self._mount()
        await pilot.press("a", "enter", "b")
        await pilot.pause()
        prompt = panel.query_one("#ai-prompt", AiComposer)
        self.assertEqual(prompt.text, "a\nb", "enter lands a newline in the buffer")
        self.assertEqual(seen, [], "and asks nothing of the model")

    async def test_multiline_paste_lands_intact_and_says_so(self):
        """The owner's finding, pinned at the widget: 8.2.8's `Input._on_paste` kept only
        `splitlines()[0]` — a pasted multiline ask lost everything after the first newline,
        silently. The composer keeps every line, and a paste taller than the box is NAMED on
        the note line (AI-2's honesty clause).

        AI-3 retarget (named, strength kept, not raised): this used to call
        `await prompt._on_paste(...)` directly, which runs ONE MRO handler and so cannot see
        the two-handler interaction that doubled every paste. It now posts the paste through
        the app's own routing (`tests.helpers.paste_through_app`), the path a terminal's
        bracketed bytes take. The assertions are the ones AI-2 wrote."""
        app, pilot, panel, seen = await self._mount()
        prompt = panel.query_one("#ai-prompt", AiComposer)
        prompt.focus()
        await pilot.pause()
        await paste_through_app(app, pilot, prompt, "one\ntwo\nthree\nfour")
        self.assertEqual(prompt.text, "one\ntwo\nthree\nfour", "no newline is lost")
        self.assertEqual(panel.note_kind, "pasted", "the overflow says so, never silently")
        await pilot.press("ctrl+g")
        await pilot.pause()
        self.assertEqual(seen, [("submitted", "one\ntwo\nthree\nfour")],
                         "the send posts the WHOLE buffer verbatim")

    async def test_a_paste_that_fits_the_box_is_not_announced(self):
        """Honesty is about what the composer cannot SHOW (`COMPOSER_ROWS`), not about every
        paste. AI-3 retargets the delivery (see the test above); the assertion is unchanged."""
        app, pilot, panel, _ = await self._mount()
        prompt = panel.query_one("#ai-prompt", AiComposer)
        prompt.focus()
        await pilot.pause()
        await paste_through_app(app, pilot, prompt, "one\ntwo")
        self.assertEqual(prompt.text, "one\ntwo")
        self.assertEqual(panel.note_kind, "", "fits the box: nothing to announce")

    # -- AI-3: the two measured paste defects, pinned through real dispatch ----------------

    async def test_a_pasted_block_lands_exactly_once(self):
        """DEFECT 1, the owner's live canary on the chat door.

        `AiComposer._on_paste` used to `await super()._on_paste(event)`; 8.2.8's
        `MessagePump._get_dispatch_methods` already dispatches the inherited
        `TextArea._on_paste` as its own MRO handler, so the base insert ran TWICE for one
        `events.Paste` and the composer held the block twice back-to-back (measured on both
        clients: `logs/capture-owner-putty2-*.jsonl`, `logs/capture-owner-wt-*.jsonl` —
        buffer 6 lines then 11 from a single paste). One paste, one copy, note honest."""
        app, pilot, panel, _ = await self._mount()
        prompt = panel.query_one("#ai-prompt", AiComposer)
        prompt.focus()
        await pilot.pause()
        await paste_through_app(app, pilot, prompt, CANARY_BLOCK)
        self.assertEqual(prompt.text, CANARY_BLOCK, "the block landed ONCE")
        self.assertEqual(prompt.text.count("CANARY-1"), 1, "no second copy back-to-back")
        self.assertEqual(prompt.document.line_count, 6, "six lines, not eleven")
        self.assertEqual(panel.note_kind, "pasted", "and the tall paste is still named")

    async def test_a_cr_paste_lands_once_and_still_names_itself(self):
        """DEFECT 2, the Windows Terminal shape (measured: PuTTY sends LF, WT sends CR).

        `event.text.count("\\n") + 1` was CR-blind: a 6-line CR paste counted 1 and the
        honesty note NEVER posted, even though the document had grown to six lines
        (`TextArea` normalises every wire newline style — measured, buffer sha identical to
        the LF shape). The count is newline-style agnostic now; the threshold and the
        `Pasted(lines=, chars=)` contract are not."""
        app, pilot, panel, _ = await self._mount()
        prompt = panel.query_one("#ai-prompt", AiComposer)
        prompt.focus()
        await pilot.pause()
        cr = CANARY_BLOCK.replace("\n", "\r")
        self.assertEqual(cr.count("\n"), 0, "the WT shape really has no LF byte")
        await paste_through_app(app, pilot, prompt, cr)
        self.assertEqual(prompt.text, CANARY_BLOCK, "CR normalises to the same buffer, once")
        self.assertEqual(prompt.text.count("CANARY-1"), 1)
        self.assertEqual(panel.note_kind, "pasted", "a CR paste is announced too (defect 2)")

    async def test_a_crlf_paste_lands_once_and_still_names_itself(self):
        """The third wire shape, same expectations: two bytes per break must not read as two
        lines per break, and must not double the insert either."""
        app, pilot, panel, _ = await self._mount()
        prompt = panel.query_one("#ai-prompt", AiComposer)
        prompt.focus()
        await pilot.pause()
        await paste_through_app(app, pilot, prompt, CANARY_BLOCK.replace("\n", "\r\n"))
        self.assertEqual(prompt.text, CANARY_BLOCK, "CRLF normalises to the same buffer, once")
        self.assertEqual(prompt.text.count("CANARY-1"), 1)
        self.assertEqual(panel.note_kind, "pasted")

    async def test_a_single_line_paste_lands_once_and_stays_silent(self):
        """The short-paste leg on the real dispatch path: one copy in the buffer, and nothing
        announced — `lines > COMPOSER_ROWS` is the only door to the note."""
        app, pilot, panel, _ = await self._mount()
        prompt = panel.query_one("#ai-prompt", AiComposer)
        prompt.focus()
        await pilot.pause()
        await paste_through_app(app, pilot, prompt, "one line only")
        self.assertEqual(prompt.text, "one line only")
        self.assertEqual(prompt.document.line_count, 1)
        self.assertEqual(panel.note_kind, "", "a paste the box can show is not announced")

    async def test_send_key_submits_insert_posts_and_clear_empties(self):
        # AI-2 retarget (named, renamed with the door it pins, strength kept): the submit
        # chord is `ctrl+g` now (owner ruling; `enter` belongs to the newline), and the
        # submit carries the whole buffer. Insert/Clear promises are untouched.
        _, pilot, panel, seen = await self._mount()
        await pilot.press("h", "i")
        await pilot.press("ctrl+g")
        await pilot.pause()
        self.assertEqual(seen, [("submitted", "hi")])
        panel.set_response("answer")
        await pilot.pause()
        self.assertFalse(panel.query_one("#ai-insert", Button).disabled)
        seen.clear()
        panel.post_message(AiChatPanel.InsertRequested())
        await pilot.pause()
        self.assertIn(("insert", None), seen)
        panel.clear()
        await pilot.pause()
        self.assertEqual(panel.response_text, "")

    async def test_busy_clear_while_in_flight_posts_cleared(self):
        _, pilot, panel, seen = await self._mount()
        panel.set_busy(True)
        panel.query_one("#ai-clear", Button).press()
        await pilot.pause()
        self.assertIn(("cleared", None), seen)
        self.assertFalse(panel.busy)

    async def test_response_text_is_data_never_markup_or_controls(self):
        _, pilot, panel, _ = await self._mount()
        panel.set_response("[red]not styled[/red]\x1b[31mESC\x1b[0m")
        await pilot.pause()
        answer = panel.query_one("#ai-response", Static)
        plain = getattr(answer.content, "plain", str(answer.content))
        self.assertIn("[red]not styled[/red]", plain, "markup reaches the screen as literal text")
        self.assertIn("ESC", plain)
        self.assertNotIn("\x1b", plain, "control noise is stripped before render")

    async def test_the_note_line_is_always_exactly_one_line(self):
        _, _, panel, _ = await self._mount()
        panel.set_note("timeout", "line one\nline two\n" + ("far too long " * 40))
        note = panel.query_one("#ai-note", Static)
        plain = note.content if isinstance(note.content, str) else note.content.plain
        self.assertNotIn("\n", plain, "the why-line is one line by construction (§9/§14)")

    async def test_the_answer_pane_scrolls_with_the_keys_it_always_lacked(self):
        """AI-2 item 3 (ground rule B): the answer used to be a bare `Static` — it could
        never scroll, by CONSTRUCTION, not by missing bindings. It now lives inside an
        `AiAnswerScroll` (the f5 diff's class), and while that holds the keyboard
        up/down/pageup/pagedown/home/end move the viewport — no mouse assumed."""
        _, pilot, panel, _ = await self._mount()
        panel.set_response("\n".join(f"line {n}" for n in range(1, 61)))
        await pilot.pause()
        answer = panel.query_one("#ai-answer", AiAnswerScroll)
        answer.focus()
        await pilot.pause()
        await pilot.press("pagedown")
        await pilot.pause()
        self.assertGreater(answer.scroll_y, 0, "pagedown moves the answer viewport")
        moved = answer.scroll_y
        await pilot.press("down")
        await pilot.pause()
        self.assertGreater(answer.scroll_y, moved, "single-row stepping too")
        await pilot.press("home")
        await pilot.pause()
        self.assertEqual(answer.scroll_y, 0, "home returns to the top")

    async def test_a_new_answer_starts_at_its_top(self):
        """The scroll viewport's honest arrival: a fresh answer never opens mid-old-answer."""
        _, pilot, panel, _ = await self._mount()
        panel.set_response("\n".join(f"a{n}" for n in range(40)))
        await pilot.pause()
        answer = panel.query_one("#ai-answer", AiAnswerScroll)
        answer.focus()
        await pilot.press("end")
        await pilot.pause()
        self.assertGreater(answer.scroll_y, 0)
        panel.set_response("fresh\nanswer")
        await pilot.pause()
        self.assertEqual(answer.scroll_y, 0, "the next answer lands at its top")

    async def test_ctrl_l_toggles_the_keyboard_between_composer_and_answer(self):
        """The ruled scroll door (owner ruling 2026-12-19): a dedicated key, NOT tab (the
        desktop cycles windows with it), NOT auto-focus (the composer stays home). Both
        directions, inside the panel subtree only."""
        app, pilot, panel, _ = await self._mount()
        prompt = panel.query_one("#ai-prompt", AiComposer)
        answer = panel.query_one("#ai-answer", AiAnswerScroll)
        self.assertIs(app.focused, prompt, "the composer is home")
        await pilot.press("ctrl+l")
        await pilot.pause()
        self.assertIs(app.focused, answer, "ctrl+l moves the keyboard to the answer")
        await pilot.press("ctrl+l")
        await pilot.pause()
        self.assertIs(app.focused, prompt, "and back again")

    async def test_the_answer_area_consumes_printables_and_no_chords(self):
        """The shield's contract (terminal-surface precedent, `check_consume_key`): printables
        are consumed (so the desktop's priority `q` cannot fire — pinned live in
        `tests/test_ai.py::AiPanelDesktopTest.test_typing_in_the_answer_area_cannot_quit_the_desktop`),
        and every chord the doors ride is NOT consumed: escape closes, f5/f9/f12 reach the
        view, ctrl+l itself toggles back."""
        _, _, panel, _ = await self._mount()
        answer = panel.query_one("#ai-answer", AiAnswerScroll)
        self.assertTrue(answer.can_focus, "the door needs a focusable pane (Static can_focus is False)")
        self.assertTrue(answer.check_consume_key("q", "q"))
        self.assertTrue(answer.check_consume_key("a", "a"))
        self.assertFalse(answer.check_consume_key("escape", None))
        self.assertFalse(answer.check_consume_key("f9", None))
        self.assertFalse(answer.check_consume_key("f12", None))
        self.assertFalse(answer.check_consume_key("ctrl+l", None))
        self.assertFalse(answer.check_consume_key("ctrl+g", None))

    async def test_the_doors_frame_names_the_surface_and_the_keys(self):
        """Item 4 + the discoverability ruling: the f9 panel wears `AI CHAT` on its frame
        (`border_title` — paints on existing rules, no text row, theme tokens only), and the
        composer's own frame names the send chord and the scroll door (subtitle row)."""
        _, _, panel, _ = await self._mount()
        self.assertEqual(panel.border_title, "AI CHAT")
        prompt = panel.query_one("#ai-prompt", AiComposer)
        self.assertIn("ctrl+g", prompt.border_subtitle)
        self.assertIn("ctrl+l", prompt.border_subtitle)
        self.assertIn("Ask the local", prompt.border_title,
                      "the blank field still reads (the label rule, now on the frame)")
        # AI-2 review (owner task 2b): paint-level — the chords must actually render on the
        # composer's frame, so discoverability is enforced, not merely shipped. `render_lines`
        # wants a crop in the widget's own space (origin 0,0), not the screen-offset region.
        painted = "".join(s.text for s in prompt.render_lines(
            Region(0, 0, prompt.region.width, prompt.region.height)))
        self.assertIn("ctrl+g", painted, "the send chord is PAINTED on the composer frame")
        self.assertIn("ctrl+l", painted, "and so is the scroll door")


# -- the editor through the real desktop ------------------------------------------------------------


class AiPanelDesktopTest(unittest.IsolatedAsyncioTestCase):
    """f9, the panel region, the workers and the edit door — in the live window (§3/§8)."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-ai-")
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

    async def _open_editor(self, text: str = "alpha\n", name: str = "ai.txt") -> EditorView:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        window = await self.workspace.context.open_app("editor")
        self.assertIsNotNone(window)
        await self.pilot.pause()
        # §11 Phase E: the dock floor (AI_REGION_MIN_COLS x ROWS) is wider than the WM's
        # default window, so chat tests size the window the way the tiling record does —
        # the panel's behaviour below this size is the FLOOR TEST's subject, not these.
        manager = self.workspace.window_manager
        record = manager.record_for_app("editor")
        manager.apply_desired(record, record.x, record.y,
                              editor_view_module.AI_REGION_MIN_COLS + 4, 22)
        await self.pilot.pause()
        view = record.content
        view.open_path(path)
        self.assertTrue(await wait_until(lambda: view.opens == 1, self.pilot, timeout=10))
        return view

    def _enable_ai(self, model: str = "q:1", base_url: str = "http://ollama.test") -> None:
        config = self.workspace.context.config
        config.ai.enabled = True
        config.ai.model = model
        config.ai.base_url = base_url

    def _router(self, *, reply="ANSWER", models=("q:1",), chat_delay=0.0, in_flight=None, calls=None):
        """A canned Ollama: tags answers the model list, chat answers `reply`."""

        def opener(request, timeout=None):
            url = request.full_url
            if calls is not None:
                calls.append(url)
            if url.endswith("/api/tags"):
                return tags_body(*models)
            if in_flight is not None:
                in_flight.append(threading.current_thread().name)
            try:
                if chat_delay:
                    time.sleep(chat_delay)
                return reply_body(reply)
            finally:
                if in_flight is not None:
                    in_flight.clear()

        return opener

    def _serve(self, opener):
        """Route the view's real `AiService` through `opener` (the service code itself runs)."""

        class Injected(AiService):
            def __init__(self, settings, *, opener=None):
                super().__init__(settings, opener=opener or opener_default)

        opener_default = opener
        return mock.patch.object(editor_view_module, "AiService", Injected)

    async def _panel(self) -> AiChatPanel:
        # §11 Phase E: the panel is the region's permanent chat child — "open" now means the
        # region is DISPLAYED in chat mode (the mode gate replaces B1's mounted/destroyed
        # identity), and the extra pause lets `show_mode`'s call_later focus land (P4 rule).
        self.assertTrue(
            await wait_until(
                lambda: (r := self._view()._region) is not None and r.mode == "chat",
                self.pilot, timeout=5),
            "the chat region never opened",
        )
        await self.pilot.pause()
        return self._view()._ai_panel

    def _view(self) -> EditorView:
        return self.workspace.window_manager.record_for_app("editor").content

    # -- the key and the region ---------------------------------------------------------

    async def test_f9_is_bound_on_the_view_and_named_on_the_hint_line(self) -> None:
        self.assertIn("f9", [binding.key for binding in EditorView.BINDINGS])
        self.assertIn("f9 ai", editor_view_module.HINT)

    async def test_f9_toggles_the_panel_open_and_closed(self) -> None:
        view = await self._open_editor()
        self.assertIsNone(view._region.mode, "the region starts closed")
        self.assertFalse(view._region.display)
        await self.pilot.press("f9")
        panel = await self._panel()
        # AI-2 retarget (named, mechanical only): the prompt is an `AiComposer` by
        # construction (item 1); the toggle assertions themselves are UNCHANGED.
        self.assertIsNotNone(panel.query_one("#ai-prompt", AiComposer))
        await self.pilot.press("f9")
        self.assertTrue(await wait_until(lambda: view._region.mode is None, self.pilot, timeout=5))
        self.assertFalse(view._region.display, "the same key that opened the region closes it")

    async def test_f9_from_inside_the_prompt_field_still_toggles(self) -> None:
        """The focused composer (`TextArea` table: arrows, ctrl chords, f6/f7 — NOT f9)
        consumes its own keys only; f9 bubbles like f2/f8 do (the claim, AI-2 re-pinned
        against the new widget: the chord set that bubbles is unchanged for the doors)."""
        view = await self._open_editor()
        await self.pilot.press("f9")
        panel = await self._panel()
        self.assertIs(self.app.focused, panel.query_one("#ai-prompt", AiComposer))
        await self.pilot.press("f9")
        self.assertTrue(await wait_until(lambda: view._region.mode is None, self.pilot, timeout=5))

    async def test_the_send_key_is_composer_only_and_modal_safe(self) -> None:
        """The ruling's negative legs, headless (owner condition 1): with the editor TextArea
        focused the chord answers NOTHING in this window's chain (the view binds no ctrl+g;
        the IDE's own composer door lives in another window's tree — the chain cannot reach it
        from here), and with a modal up the chord must not post the composer's buffer behind
        it."""
        calls: list = []
        self._enable_ai(model="q:1", base_url="http://ollama.test")
        with self._serve(self._router(calls=calls)):
            view = await self._open_editor()
            await self.pilot.press("f9")
            panel = await self._panel()
            prompt = panel.query_one("#ai-prompt", AiComposer)
            prompt.load_text("ask from the document")
            view.area.focus()
            await self.pilot.pause()
            await self.pilot.press("ctrl+g")
            await self.pilot.pause()
            self.assertFalse(panel.busy, "the chord is composer-only (owner ruling)")
            self.assertEqual([u for u in calls if u.endswith("/api/chat")], [],
                             "no chat request left the window (document focused)")
            # modal leg: the find prompt goes up (a different screen — the view leaves the
            # chain), the chord inside it must not send behind the modal
            await self.pilot.press("ctrl+f")
            await self.pilot.pause()
            self.assertIsInstance(self.app.screen, PromptScreen, "the find modal is up")
            await self.pilot.press("ctrl+g")
            await self.pilot.pause()
            self.assertFalse(panel.busy, "a modal up: nothing sends behind it")
            await self.pilot.press("escape")
            await self.pilot.pause()
            self.assertNotIsInstance(self.app.screen, (PromptScreen, ChoiceScreen),
                                     "back on the desktop screen")

    async def test_the_doors_still_reach_the_view_from_inside_the_composer(self) -> None:
        """Ground rule D, headless: a focused `TextArea` consumes its own table (f6/f7
        included — the BM2 collision class, and the editor binds neither), but f5/f9/f12/
        escape are not in it. Every door lands, from the composer AND from the answer area
        after `ctrl+l` — and the keyboard survives the whole tour."""
        view = await self._open_editor()
        await self.pilot.press("f9")
        panel = await self._panel()
        prompt = panel.query_one("#ai-prompt", AiComposer)
        self.assertIsInstance(self.app.focused, AiComposer)
        await self.pilot.press("f12")  # menu door, from inside the composer
        await self.pilot.pause()
        self.assertTrue(view._menubar.is_open, "f12 reached the view from the focused composer")
        await self.pilot.press("f12")  # close it again
        await self.pilot.pause()
        self.assertFalse(view._menubar.is_open)
        # F's menu-close hand-back lands the keyboard on the TEXT (ruling, not accident) —
        # `ctrl+l` is composer-local, so the tour re-enters the composer first (the same
        # composer-only posture pinned by test_the_send_key_is_composer_only_and_modal_safe).
        prompt.focus()
        await self.pilot.pause()
        await self.pilot.press("ctrl+l")  # keyboard to the answer area
        await self.pilot.pause()
        answer = panel.query_one("#ai-answer", AiAnswerScroll)
        self.assertIs(self.app.focused, answer)
        await self.pilot.press("f5")  # switch modes from the answer area
        await self.pilot.pause()
        self.assertEqual(view._region.mode, "inline")
        await self.pilot.press("f9")  # and back
        await self.pilot.pause()
        self.assertEqual(view._region.mode, "chat")
        await self.pilot.press("escape")  # the region's close door, from wherever the keyboard is
        await self.pilot.pause()
        self.assertTrue(await wait_until(lambda: view._region.mode is None, self.pilot, timeout=5))
        self.assertIs(self.app.focused, view.area, "the shared restore still lands the keyboard")

    async def test_typing_in_the_answer_area_cannot_quit_the_desktop(self) -> None:
        """The shield, live on the real desktop: `NhsdApp` binds `q` PRIORITY, and a focused
        plain scroll container hands it the keyboard (Helios measured this on 8.2.8 — the
        vim-`:wq` hazard `apps/terminal/surface.py` documents). `AiAnswerScroll` consumes
        printables, so `q` there must be inert: the desktop lives, the region stays open,
        the letter reaches no document."""
        self._enable_ai(model="q:1", base_url="http://ollama.test")
        with self._serve(self._router(reply="A\nB")):
            view = await self._open_editor()
            await self.pilot.press("f9")
            panel = await self._panel()
            prompt = panel.query_one("#ai-prompt", AiComposer)
            prompt.load_text("ask")
            await self.pilot.press("ctrl+g")
            self.assertTrue(
                await wait_until(lambda: panel.response_text == "A\nB", self.pilot, timeout=8),
                "the answer never landed")
            await self.pilot.press("ctrl+l")
            await self.pilot.pause()
            text_before = view.area.text
            await self.pilot.press("q")
            await self.pilot.press("a")
            await self.pilot.pause()
            self.assertFalse(self.app._exit, "q in the answer area must not quit the desktop")
            self.assertEqual(view._region.mode, "chat", "and the region stays open")
            self.assertEqual(view.area.text, text_before, "the letters reach no document")
            await self.pilot.press("ctrl+l")  # back to the composer
            await self.pilot.pause()
            self.assertIs(self.app.focused, prompt)

    async def test_both_doors_name_themselves(self) -> None:
        """Item 4 on the desktop: the f9 panel wears `AI CHAT` on its frame; the f5 body's
        identity rides its head Static ('AI inline edit · f5 closes'), which already named
        itself — one mechanism per door, no duplicate, no chrome rows (the split and its
        reasons are recorded in docs/ai-integration.md §0k)."""
        view = await self._open_editor()
        await self.pilot.press("f9")
        panel = await self._panel()
        self.assertEqual(panel.border_title, "AI CHAT")
        await self.pilot.press("f5")
        await self.pilot.pause()
        head = view._region.query_one("#region-inline-head", Static)
        plain = head.content if isinstance(head.content, str) else head.content.plain
        self.assertIn("AI inline edit", plain)
        self.assertIn("f5 closes", plain, "the close hint stays on the head line")

    async def test_the_prompt_regains_focus_when_clicked_back_after_clicking_the_text(self) -> None:
        """The owner's report, pinned: f9 → click away to the text → click the prompt back → type;
        the typed characters must land in the prompt, not the document.

        This is the §0e click-away bug. `Window.on_mouse_down` posts `ActivateRequested` for *every*
        press inside the window, so clicking the prompt of the already-active editor ran
        `WindowManager.focus`'s already-active branch, which unconditionally re-asserted
        `initial_focus()` (the `EditorTextArea`) over the `Input` Textual had just focused for the
        click — the focus "snapped back" and the prompt could never be clicked back. The branch now
        re-asserts only when the press actually lost the keyboard, so a click that lands on a
        focusable child of the active window keeps that child's focus (and the §4 border-click fix —
        a press on non-focusable chrome — still re-asserts; see
        `test_session.py::test_clicking_the_border_of_the_active_window_keeps_the_keyboard`)."""
        view = await self._open_editor()
        await self.pilot.press("f9")
        panel = await self._panel()
        # AI-2 retarget (NAMED, per the owner's ruling — same class as the B1→E and menu-bar
        # retargets): the prompt is an `AiComposer` by construction, so the query and the
        # buffer read follow the widget. Every promise here — click-away, click-back, typed
        # characters landing in the prompt, nothing leaking into the document — is unchanged.
        prompt = panel.query_one("#ai-prompt", AiComposer)
        self.assertIs(self.app.focused, prompt, "f9 puts the keyboard in the prompt")
        # click away into the document: focus legitimately leaves the prompt for the text area.
        self.assertTrue(await self.pilot.click(view.area, offset=(10, 1)))
        await self.pilot.pause()
        self.assertIs(self.app.focused, view.area, "the click-away moved focus to the text")
        # click back onto the prompt — the reported failure: focus snapped to the text area.
        self.assertTrue(await self.pilot.click(prompt, offset=(5, 1)))
        await self.pilot.pause()
        self.assertIs(
            self.app.focused,
            prompt,
            "clicking the prompt of the already-active window must return the keyboard to it",
        )
        # the behaviour the owner actually wants: what he types now goes into the prompt.
        await self.pilot.press("s", "o", "s")
        await self.pilot.pause()
        self.assertEqual(prompt.text, "sos", "the typed characters land in the prompt")
        self.assertNotIn(
            "sos", view.area.text, "and none of them leak into the document behind the panel"
        )

    async def test_the_region_docks_right_and_hides_nothing(self) -> None:
        """§11 Phase E replaced B1's below-dock: the region takes COLUMNS from the text and
        ROWS from nothing — the old contract (panel below text, above status) becomes this."""
        view = await self._open_editor()
        await self.pilot.press("f9")
        await self._panel()
        area, region = view.area, view._region
        self.assertTrue(region.display)
        self.assertEqual(
            area.region.y, region.region.y, "the region docks beside the text, not below it")
        self.assertGreaterEqual(region.region.x, area.region.right - 1,
                                "the region sits right of the text")
        self.assertIsNotNone(view.query_one("#editor-status", Static))
        self.assertIsNotNone(view.query_one("#editor-hint", Static))

    async def test_the_region_declines_to_open_below_its_floor_and_names_the_fix(self) -> None:
        view = await self._open_editor()
        manager = self.workspace.window_manager
        record = manager.record_for_app("editor")
        # A window narrower than the dock floor (region column + the editor's WM minimum):
        manager.apply_desired(record, record.x, record.y,
                              editor_view_module.AI_REGION_MIN_COLS - 8, 22)
        await self.pilot.pause()
        before_notes = len(view.notes)
        area_before = view.area.region
        await self.pilot.press("f9")
        await self.pilot.pause()
        self.assertIsNone(view._region.mode, "below the floor the region does not open")
        self.assertFalse(view._region.display)
        self.assertEqual(view.area.region, area_before, "and the layout never moved")
        self.assertEqual(len(view.notes), before_notes + 1, "one notification, one line")
        self.assertTrue(
            any("widen" in note.lower() for note in view.notes),
            f"the note must name the fix: {view.notes}",
        )

    # -- the one-line whys ---------------------------------------------------------------

    async def test_a_disabled_assistant_still_opens_the_panel_and_says_why(self) -> None:
        """Decision 4 default (`enabled=False`): the panel opens, and says the truth in one line."""
        view = await self._open_editor()
        await self.pilot.press("f9")
        panel = await self._panel()
        self.assertTrue(
            await wait_until(lambda: panel.note_kind == "disabled", self.pilot, timeout=5),
            f"status note never landed: kind={panel.note_kind}",
        )
        note = panel.query_one("#ai-note", Static)
        text = note.content if isinstance(note.content, str) else note.content.plain
        self.assertIn("Control Panel", text, "the line names where to turn it on")
        self.assertNotIsInstance(self.app.screen, (PromptScreen, ChoiceScreen), "no modal ever")

    async def test_an_unreachable_endpoint_says_so_with_the_origin_only(self) -> None:
        self._enable_ai(model="q:1", base_url="http://127.0.0.1:9")  # discard port, nothing there
        view = await self._open_editor()
        await self.pilot.press("f9")
        panel = await self._panel()
        self.assertTrue(
            await wait_until(lambda: panel.note_kind == "unreachable", self.pilot, timeout=8),
            f"no unreachable line: kind={panel.note_kind}",
        )
        note = panel.query_one("#ai-note", Static)
        text = note.content if isinstance(note.content, str) else note.content.plain
        self.assertIn("127.0.0.1:9", text)

    async def test_a_ready_endpoint_lands_a_ready_line_with_the_model(self) -> None:
        self._enable_ai(model="q:1", base_url="http://ollama.test")
        with self._serve(self._router()):
            view = await self._open_editor()
            await self.pilot.press("f9")
            panel = await self._panel()
            self.assertTrue(
                await wait_until(lambda: panel.note_kind == "ready", self.pilot, timeout=8),
                f"ready line never arrived: kind={panel.note_kind}",
            )

    # -- the request lifecycle -------------------------------------------------------------

    async def test_submit_answers_inserts_at_the_cursor_and_one_undo_reverses_it(self) -> None:
        """The brief's multibyte case, end to end: answer → Insert at the cursor in a buffer of
        combining-free but non-ASCII text → offsets land in characters → one ctrl+z undoes all."""
        original = "naïve café ✓\nsecond line\n"
        self._enable_ai(model="q:1", base_url="http://ollama.test")
        with self._serve(self._router(reply="A\nB")):
            view = await self._open_editor(original)
            await self.pilot.press("f9")
            panel = await self._panel()
            # AI-2 retarget (named, mechanical): composer type + the ruled send door; every
            # promise below (answer lands, insert at character offsets, one undo) unchanged.
            prompt = panel.query_one("#ai-prompt", AiComposer)
            prompt.load_text("split here")
            prompt.post_message(AiComposer.SendRequested(prompt))
            self.assertTrue(
                await wait_until(lambda: panel.response_text == "A\nB", self.pilot, timeout=8),
                "the answer never reached the panel",
            )
            view.area.move_cursor((0, 11))  # between the space and the ✓ (character offsets)
            panel.post_message(AiChatPanel.InsertRequested())
            self.assertTrue(
                await wait_until(
                    lambda: view.area.text == "naïve café A\nB✓\nsecond line\n",
                    self.pilot,
                    timeout=5,
                ),
                f"insert landed wrong: {view.area.text!r}",
            )
            self.assertTrue(view.dirty, "an insert dirties exactly like typing")
            # The keyboard goes back to the document before the undo — ctrl+z is the TextArea's
            # own chord, and while the panel's composer holds focus it edits the prompt, not
            # the buffer (AI-2: `Input` → `AiComposer`, same claim, same chord table).
            view.area.focus()
            await self.pilot.pause()
            await self.pilot.press("ctrl+z")
            self.assertTrue(
                await wait_until(lambda: view.area.text == original, self.pilot, timeout=5),
                "one undo step must reverse one insert",
            )

    async def test_busy_state_ignores_a_second_submit(self) -> None:
        calls: list = []
        self._enable_ai(model="q:1", base_url="http://ollama.test")
        with self._serve(self._router(reply="later", chat_delay=1.0, calls=calls)):
            view = await self._open_editor()
            await self.pilot.press("f9")
            panel = await self._panel()
            prompt = panel.query_one("#ai-prompt", AiComposer)
            prompt.load_text("ask once")
            prompt.post_message(AiComposer.SendRequested(prompt))  # AI-2 retarget (named)
            self.assertTrue(
                await wait_until(lambda: panel.busy, self.pilot, timeout=5), "busy never showed"
            )
            prompt.post_message(AiComposer.SendRequested(prompt))  # while the first runs
            await self.pilot.pause()
            chats = [url for url in calls if url.endswith("/api/chat")]
            self.assertEqual(len(chats), 1, "a second submit while busy asks nothing new")
            self.assertTrue(
                await wait_until(lambda: panel.response_text == "later", self.pilot, timeout=10)
            )
            self.assertFalse(panel.busy)

    async def test_second_f9_closes_the_panel_while_a_request_is_in_flight(self) -> None:
        self._enable_ai(model="q:1", base_url="http://ollama.test")
        with self._serve(self._router(reply="too late", chat_delay=2.0)):
            view = await self._open_editor()
            await self.pilot.press("f9")
            panel = await self._panel()
            prompt = panel.query_one("#ai-prompt", AiComposer)  # AI-2 retarget (named)
            prompt.load_text("ask")
            prompt.post_message(AiComposer.SendRequested(prompt))
            await self.pilot.pause()
            await self.pilot.press("f9")  # toggle closed mid-request
            self.assertTrue(await wait_until(lambda: view._region.mode is None,
                                             self.pilot, timeout=5))
            await self.pilot.pause(0.3)
            self.assertEqual(
                panel.response_text, "",
                "a closed region clears its surface (B1's fresh-reopen rule) and the late "
                "answer repaints nothing",
            )
            await self.pilot.pause(0.5)
            self.assertEqual(panel.response_text, "", "the discarded answer never returns")

    async def test_closing_the_window_mid_request_leaves_no_inflight_thread_and_no_child(
        self,
    ) -> None:
        in_flight: list = []
        self._enable_ai(model="q:1", base_url="http://ollama.test")
        launcher = self.workspace.context.launcher
        launches_before = len(launcher.launches)
        with self._serve(self._router(reply="never", chat_delay=2.0, in_flight=in_flight)):
            view = await self._open_editor("clean buffer\n")
            await self.pilot.press("f9")
            panel = await self._panel()
            prompt = panel.query_one("#ai-prompt", AiComposer)  # AI-2 retarget (named)
            prompt.load_text("hang please")
            prompt.post_message(AiComposer.SendRequested(prompt))
            self.assertTrue(
                await wait_until(lambda: bool(in_flight), self.pilot, timeout=5),
                "the request thread never started",
            )
            record = self.workspace.window_manager.record_for_app("editor")
            self.assertTrue(self.workspace.close_window(record))
            self.assertTrue(
                await wait_until(lambda: not in_flight, self.pilot, timeout=10),
                "the request thread must drain on its own bound once nobody wants the answer",
            )
            self.assertTrue(
                await wait_until(lambda: len(list(view.workers)) == 0, self.pilot, timeout=5),
                "no worker may outlive the window",
            )
        # B1 spawns nothing at all (urllib, not argv), so the strongest form holds:
        self.assertEqual(len(launcher.launches), launches_before, "AI created no child process")

    async def test_nothing_the_panel_carries_reaches_disk_or_the_log(self) -> None:
        canary_prompt = "CANARY-PROMPT-7q"
        canary_answer = "CANARY-REPLY-9x"
        self._enable_ai(model="q:1", base_url="http://ollama.test")
        records: list = []

        class Capture(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        handler = Capture()
        logger = logging.getLogger("nhsd")
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        with self._serve(self._router(reply=canary_answer)):
            view = await self._open_editor("notes\n")
            await self.pilot.press("f9")
            panel = await self._panel()
            prompt = panel.query_one("#ai-prompt", AiComposer)  # AI-2 retarget (named)
            prompt.load_text(canary_prompt)
            prompt.post_message(AiComposer.SendRequested(prompt))
            self.assertTrue(
                await wait_until(lambda: panel.response_text == canary_answer, self.pilot, timeout=8)
            )
        joined = "\n".join(records)
        for canary in (canary_prompt, canary_answer):
            self.assertNotIn(canary, joined, "the log must never carry prompt or response text")
        for path in self.root.rglob("*"):
            if path.is_file():
                try:
                    body = path.read_text(encoding="utf-8", errors="ignore")
                except OSError:  # pragma: no cover
                    continue
                for canary in (canary_prompt, canary_answer):
                    self.assertNotIn(
                        canary, body, f"{path}: B1 wrote prompt/response bytes to disk"
                    )

    async def test_config_changes_move_the_open_panels_line_without_a_restart(self) -> None:
        """The LIVE tag's promise, on the AI rows: `save() → config.changed` re-probes the panel."""
        self.workspace.context.config.ai.base_url = "http://ollama.test"
        view = await self._open_editor()
        await self.pilot.press("f9")
        panel = await self._panel()
        self.assertTrue(
            await wait_until(lambda: panel.note_kind == "disabled", self.pilot, timeout=5)
        )
        with self._serve(self._router()):
            context = self.workspace.context
            context.config.ai.enabled = True
            context.config.ai.model = "q:1"
            self.assertTrue(await asyncio.to_thread(context.config_service.save))
            self.assertTrue(
                await wait_until(lambda: panel.note_kind == "ready", self.pilot, timeout=10),
                f"the panel did not follow the setting: {panel.note_kind}",
            )
            context.config.ai.enabled = False
            await asyncio.to_thread(context.config_service.save)
            self.assertTrue(
                await wait_until(lambda: panel.note_kind == "disabled", self.pilot, timeout=10)
            )


class AiPanelAlignmentTest(unittest.IsolatedAsyncioTestCase):
    """POLISH-1 item 1: the f9 chat panel is ONE column wide, top to bottom (the owner's measurement).

    In the real desktop the answer pane sat inset one column each side of the prompt above it and
    the buttons below it — measured at a 120-column window: `#ai-prompt` x=81 w=35, `#ai-answer`
    x=82 w=33, `#ai-buttons` x=81 w=35 — because `widgets/ai_chat.py` carried `margin: 0 1` on the
    answer rule alone. The inset is gone; this class pins the equality the fix is for, at the panel
    floor and at a wide window, on the f9 chat surface only (the inline body and the IDE panel have
    their own CSS and are out of this ruling).

    The harness is 240 columns because the WM clamps a window to the desktop area: the wide rung the
    ruling asks for cannot exist on the 100-column class above (AI-4 recorded the same reason for
    `RegionLabelsTest`).
    """

    size = (240, 30)
    BOXES = ("ai-prompt", "ai-answer", "ai-buttons")

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-align-")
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
        except Exception:  # pragma: no cover - teardown of a torn-down app is best effort
            pass

    async def _chat_panel(self, cols: int) -> AiChatPanel:
        """The f9 chat panel, in an editor window resized to `cols` (opened on the first call)."""
        manager = self.workspace.window_manager
        record = manager.record_for_app("editor")
        if record is None:  # one window for both rungs: `open_app` is the singleton's door
            path = self.root / "align.txt"
            path.write_text("alpha\n", encoding="utf-8")
            window = await self.workspace.context.open_app("editor")
            self.assertIsNotNone(window, "the editor did not open")
            await self.pilot.pause()
            record = manager.record_for_app("editor")
            record.content.open_path(path)
            self.assertTrue(
                await wait_until(lambda: record.content.opens == 1, self.pilot, timeout=10)
            )
        view = record.content
        manager.apply_desired(record, record.x, record.y, cols, 26)
        await self.pilot.pause()
        if view._region.mode != "chat":  # f9 TOGGLES — the second rung must not close it
            await self.pilot.press("f9")
            self.assertTrue(
                await wait_until(lambda: view._region.mode == "chat", self.pilot, timeout=5),
                "f9 never opened the chat panel",
            )
        await self.pilot.pause()
        return view._ai_panel

    async def test_the_three_boxes_share_one_x_and_one_width(self) -> None:
        """The ruling, stated as the geometry it asked for: one column, every box, both rungs."""
        for cols in (editor_view_module.AI_REGION_MIN_COLS + 4, 240):  # floor, then wide
            with self.subTest(window_cols=cols):
                panel = await self._chat_panel(cols)
                regions = {name: panel.query_one(f"#{name}").region for name in self.BOXES}
                self.assertEqual(
                    len({region.x for region in regions.values()}), 1,
                    f"the boxes no longer start in one column: {regions}",
                )
                self.assertEqual(
                    len({region.width for region in regions.values()}), 1,
                    f"the boxes no longer span one width: {regions}",
                )
                # And that column IS the panel's own: nothing inside it is inset or overflows.
                self.assertEqual(
                    [(region.x, region.width) for region in regions.values()],
                    [(panel.content_region.x, panel.content_region.width)] * len(self.BOXES),
                    f"the row is not the panel's own column at {cols} columns: {regions}",
                )

    def test_the_answer_rule_carries_no_horizontal_inset(self) -> None:
        """The CSS-level anti-drift pin (the house `DEFAULT_CSS`↔fact pattern): the margin stays dead.

        A re-added `margin` on this one rule is invisible to every behavioural pin that does not
        measure the row, which is exactly how the defect survived to the owner's screen.
        """
        css = AiChatPanel.DEFAULT_CSS
        rule = css.split("AiChatPanel > #ai-answer {", 1)[1].split("}", 1)[0]
        self.assertNotIn("margin", rule, f"the inset came back to #ai-answer: {rule!r}")
        self.assertIn("border: tall", rule, "the focus frame the pane is identified by is gone")


if __name__ == "__main__":
    unittest.main()
