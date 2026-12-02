"""Local AI chat transport (§11 Phase B1: docs/ai-integration.md §0c).

The service shape is `spellcheck.py`'s (Phase A): typed answers the UI calls and never wraps in
try/except. The transport is stdlib `urllib.request` — §10's dependency rule stands (two declared
dependencies, unchanged), and there is no curl child because there is **no child at all**: B1 is
HTTP, not argv, so `services/launcher.py` (the desktop's one process parent, §5) is not involved
and cannot be made responsible for a socket. Every function here *blocks*; that is the contract —
the caller runs them in a worker thread (`asyncio.to_thread` inside a Textual worker) and the
event loop never touches the network. Nothing in this module can raise into the UI: every failure
answers as an `AiError` with a `kind` the panel maps to one marked sentence.

Scope, decided in the B1 brief and restated here so the code's silence is deliberate, not a gap:

* **Local Ollama only.** `GET /api/tags` discovers the models (the settings panel lists *those*,
  never a hardcoded set — the same data-at-the-source rule §6 draws for themes and dictionaries);
  `POST /api/chat` with one user message, `"stream": false`, and `"think": false` answers the
  whole plain reply at once (measured reason for the flag, at its use below: reasoning models
  cold-load for minutes over one word otherwise, and B1 renders no thinking trace).
  No streaming, no conversation history, no context management, no agent behaviour.
* **`AiSettings.api_key` is carried but never read.** No `Authorization` header is ever built
  here (decision 4). The field exists so the later phase that wants it adds *one line*, not a
  schema refactor — `tests/test_ai.py` pins both halves: the key survives the settings round trip,
  and the request leaves with no auth header even when one is configured.
* **Nothing user-written persists, ever.** No prompt, response or reply text is written to disk
  (this module imports no filesystem at all) or logged (log lines name kinds and origins only).
  Error strings never contain the base URL's userinfo: the URL is rendered by its
  scheme/host/port only, and server-supplied text enters as single-line, control-stripped,
  length-clipped data (§9).

Cancellation: a worker thread cannot be aborted mid-`recv` in pure stdlib Python, so "cancellable"
here means the two things that are actually provable: the *result* is discarded the moment the
window or panel dies (the view's worker gate), and the *thread itself* is bounded by the socket
timeout below — a dead window's last read ends on its own, it never outlives `REQUEST_TIMEOUT_SECONDS`.
Tests measure both with a real stalled server and a patched short timeout.

The bounds (each justified at its definition) all answer §8's rule: cap the work, and when a cap
bites, say so (`truncated=True` is the `Launch.dropped` honesty pattern, restated for HTTP).
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

from nhsd.settings import AiSettings
from nhsd.util.text import fit, strip_control

LOG = logging.getLogger("nhsd.ai")

#: Status probes (`GET /api/tags`) cap at this. Ollama answers localhost in milliseconds when it
#: is up, and a closed port is refused instantly; the timeout exists only for the pathological
#: case (a firewalled address, a wedged server thread) so the panel's "why" line always lands.
STATUS_TIMEOUT_SECONDS = 2.0

#: A non-streaming chat request holds the connection until the **whole** completion exists.
#: Measured on this box, twice, 2026-11-30: a cold 2B model (live Ollama) answered one word in
#: ~44 s — 42.8 s of that was model load; a cold 4B, reloaded while the test suite occupied the
#: machine, exceeded 120 s outright (the live test's first recorded failure — the reason this
#: number moved). An SBC with a bigger model needs a multiple of that again. 300 s is the
#: ceiling a real cold completion can legitimately take before it stops being an answer and
#: becomes a stall; past it the request is reported as TIMEOUT and dropped. (Streaming would
#: shrink the perceived wait; it is deferred, so the ceiling has to be generous instead.)
REQUEST_TIMEOUT_SECONDS = 300.0

#: The prompt is one typed question in a one-line box, not a document (document-aware prompts are
#: a deferred phase). 8 192 characters is ~1 300 words — far past any single-shot ask — and it
#: bounds the POST body. Longer input is refused as PROMPT_TOO_LARGE **before any bytes leave the
#: box**, which is also the guarantee §8 wants: no unbounded upload to a local port.
MAX_PROMPT_CHARS = 8192

#: The response area is a scroll region ~5 rows tall on a 32-cell-wide window; past 16 384
#: characters the remainder is noise to a terminal reader, and one chat answer should be *read*,
#: not paged through a widget. Oversized replies truncate with `truncated=True` so the panel can
#: say so — honest truncation, never silent loss (the Phase A ring-buffer lesson).
MAX_RESPONSE_CHARS = 16384

#: Bytes ever read from a response socket. Ollama's JSON chat reply for a normal answer is a few
#: kilobytes; 128 KiB bounds even a pathological one, and a server that streams unbounded garbage
#: cannot grow our memory (§8). The JSON parse then either answers or fails as BAD_RESPONSE.
MAX_RESPONSE_BYTES = 128 * 1024

#: Server-supplied error text enters display strings only through this clip (single-line,
#: control-stripped): an HTML error page or a junk body must not flood the one-line note.
_ERROR_DETAIL_CHARS = 80


class AiErrorKind(str, Enum):
    """Every failure the panel must be able to name. One kind per sentence, no exceptions."""

    DISABLED = "disabled"              # ai.enabled is off: nothing touched the network
    NOT_CONFIGURED = "not_configured"  # no model name set (or no base URL to ask through)
    EMPTY_PROMPT = "empty_prompt"      # defensive: the panel guards first; the service refuses too
    PROMPT_TOO_LARGE = "prompt_too_large"  # over MAX_PROMPT_CHARS; refused before the wire
    UNREACHABLE = "unreachable"        # connection refused / DNS / any socket-level failure
    TIMEOUT = "timeout"                # answered never, past the bound
    HTTP_ERROR = "http_error"          # any non-200 that is not a missing model
    MODEL_MISSING = "model_missing"    # the endpoint answers, but not for *that* model (404)
    BAD_RESPONSE = "bad_response"      # 200-shaped garbage: unparsable JSON, wrong field types


class AiState(str, Enum):
    """The endpoint's health as the panel reads it (the brief's three states, plus the gate)."""

    DISABLED = "disabled"
    UNREACHABLE = "unreachable"
    REACHABLE = "reachable"
    MODEL_MISSING = "model_missing"


@dataclass(frozen=True)
class AiError:
    """One typed failure. `detail` is display-safe data: single line, clipped, never the
    prompt/response text, never the URL's userinfo, never a traceback."""

    kind: AiErrorKind
    detail: str = ""


@dataclass(frozen=True)
class AiReply:
    """One finished chat attempt: exactly one of `text` or `error` carries the answer."""

    text: str = ""
    truncated: bool = False
    error: Optional[AiError] = None


@dataclass(frozen=True)
class AiStatus:
    """What asking the endpoint costs and says: state, the discovered model names, and — when the
    state is a failure — the typed error behind it."""

    state: AiState
    models: tuple[str, ...] = ()
    configured: str = ""  # the configured model name (sanitised), for the panel's one-liner
    error: Optional[AiError] = None


def _clean(text: str, limit: int = _ERROR_DETAIL_CHARS) -> str:
    """Server/OS text to one safe display line (§9): controls stripped, newlines folded, clipped."""
    return fit(strip_control(" ".join(str(text).split())), limit)


class AiService:
    """Blocking, raise-free transport to one Ollama-compatible endpoint.

    Construct it with the **live** `AiSettings` section object from `Config` — the same instance
    `validate()` and the Control Panel mutate — so a settings change lands on the next request
    without any re-wiring (the `LIVE` apply tag the settings rows carry is *this*, not a signal).
    `opener` is a test seam (`urllib.request.urlopen`'s signature) used by the offline typed-error
    tests; production never passes one.
    """

    def __init__(self, settings: AiSettings, *, opener: Optional[Callable] = None) -> None:
        self._settings = settings
        self._opener = opener

    # -- public answers ---------------------------------------------------------------

    @property
    def enabled(self) -> bool:
        return bool(self._settings.enabled)

    def origin(self) -> str:
        """The configured endpoint rendered without credentials: `scheme://host[:port]`.

        This is the only form the URL ever takes into a display string or a log line — the
        brief's rule that a base URL's userinfo must never reach the UI or the log holds because
        nothing here reads `.username`/`.password`/`.netloc` at all. An unparseable value answers
        the empty string (the schema's validator already refuses those; this is belt-and-braces
        for a hand-built `AiSettings`).
        """
        try:
            parts = urllib.parse.urlsplit(self._settings.base_url.strip())
            host = parts.hostname or ""
            if not host or parts.scheme not in ("http", "https"):
                return ""
            # `.hostname` un-brackets IPv6 literals (`::1`), which would render as an ambiguous
            # `http://::1:11434` — restore the brackets; `.port`/`.hostname` never carry the
            # userinfo that must not reach a display string.
            if ":" in host and not host.startswith("["):
                host = f"[{host}]"
            if parts.port:
                return f"{parts.scheme}://{host}:{parts.port}"
            return f"{parts.scheme}://{host}"
        except (ValueError, AttributeError):  # pragma: no cover - exotic malformed URLs
            return ""

    def models(self) -> tuple[str, ...]:
        """The model names the endpoint has, or () on any failure — the settings probe's answer.

        Deliberately error-free (a tuple, not a status): the panel only needs *options or none*;
        the why is `status()`'s job.
        """
        return self.status().models

    def status(self) -> AiStatus:
        """Ask the endpoint who is there. Never raises; never blocks longer than the status cap."""
        if not self.enabled:
            # enabled=False blocks **all** network calls: this branch is the whole guarantee, and
            # tests prove it with an opener that raises if touched.
            return AiStatus(AiState.DISABLED, configured=_clean(self._settings.model, 64))
        data, error = self._call(self._request("/api/tags"), STATUS_TIMEOUT_SECONDS)
        if error is not None:
            return AiStatus(AiState.UNREACHABLE, error=error, configured=_clean(self._settings.model, 64))
        names = _model_names(data)
        if names is None:
            return AiStatus(
                AiState.UNREACHABLE,
                error=AiError(AiErrorKind.BAD_RESPONSE, "malformed model list"),
            )
        configured = (self._settings.model or "").strip()
        if configured and configured not in names:
            # Reachable, but not for *that* model: the panel's note names it, the settings row
            # still lets the user cycle to a name that exists.
            return AiStatus(AiState.MODEL_MISSING, models=names, configured=configured)
        return AiStatus(AiState.REACHABLE, models=names, configured=configured)

    def chat(self, prompt: str) -> AiReply:
        """One complete prompt → one complete answer, or one typed error. Never raises."""
        if not self.enabled:
            return AiReply(error=AiError(AiErrorKind.DISABLED, "the AI assistant is switched off"))
        model = (self._settings.model or "").strip()
        if not model:
            return AiReply(error=AiError(AiErrorKind.NOT_CONFIGURED, "no model is configured"))
        if not prompt or not prompt.strip():
            return AiReply(error=AiError(AiErrorKind.EMPTY_PROMPT, "nothing was asked"))
        if len(prompt) > MAX_PROMPT_CHARS:
            # Refused *before* the wire: the bound is also the guarantee that no unbounded body
            # is ever posted (the detail names the numbers, never the prompt text).
            return AiReply(
                error=AiError(
                    AiErrorKind.PROMPT_TOO_LARGE,
                    f"prompt is {len(prompt)} characters; the limit is {MAX_PROMPT_CHARS}",
                )
            )
        try:
            body = json.dumps(
                {
                    "model": model,
                    # One user message, no history: B1 is a stateless ask (decision 3).
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False,
                    # The plain answer only. Measured on this box 2026-11-30: the pulled models
                    # are reasoning models, and a cold 0.8B took >300 s (the ceiling) to answer
                    # one word with thinking enabled, versus seconds with it off. B1 renders one
                    # answer area and no thinking trace, so it asks for the answer — the one
                    # request parameter beyond the brief's shape, chosen because without it the
                    # feature is unusably slow on the common local model. Servers pre-dating the
                    # field ignore unknown keys; models that always think accept the flag and
                    # simply think anyway (Ollama's documented behaviour).
                    "think": False,
                }
            ).encode("utf-8")
        except (TypeError, ValueError) as error:  # pragma: no cover - str payloads do not fail
            # Even the encode is a typed answer, never a raise (§6: the door that cannot brick
            # the UI is the one that was never allowed to throw in the first place).
            LOG.warning("ai request encode failed: %s", type(error).__name__)
            return AiReply(error=AiError(AiErrorKind.BAD_RESPONSE, "the request could not be built"))
        data, error = self._call(self._request("/api/chat", body), REQUEST_TIMEOUT_SECONDS)
        if error is not None:
            return AiReply(error=error)
        content = _answer_text(data)
        if content is None:
            return AiReply(
                error=AiError(AiErrorKind.BAD_RESPONSE, "the answer did not arrive as text")
            )
        truncated = len(content) > MAX_RESPONSE_CHARS
        if truncated:
            content = content[:MAX_RESPONSE_CHARS]
        return AiReply(text=content, truncated=truncated)

    # -- internals --------------------------------------------------------------------

    def _request(self, path: str, body: Optional[bytes] = None) -> urllib.request.Request:
        base = (self._settings.base_url or "").strip().rstrip("/")
        headers = {"Content-Type": "application/json"} if body is not None else {}
        # No Authorization header, ever, whatever `api_key` holds (decision 4: the field is a
        # reserved shape, not a feature; a later phase adds the one line that reads it).
        return urllib.request.Request(
            f"{base}{path}", data=body, headers=headers, method="POST" if body is not None else "GET"
        )

    def _call(self, request, timeout: float) -> tuple[Optional[bytes], Optional[AiError]]:
        """The one door every response goes through: bytes or a typed error, never an exception.

        The failure mapping is the brief's typed-error table; each branch's message is built from
        our own strings — the URL is never echoed (so its userinfo cannot leak), OS error text
        enters only through `_clean`.
        """
        if not self._settings.base_url.strip():  # pragma: no cover - validate() resets this
            return None, AiError(AiErrorKind.NOT_CONFIGURED, "no endpoint is configured")
        opener = self._opener or urllib.request.urlopen
        try:
            with opener(request, timeout=timeout) as response:
                data = response.read(MAX_RESPONSE_BYTES)
            return data, None
        except urllib.error.HTTPError as error:
            detail = _clean(_http_error_text(error), 120)
            kind = AiErrorKind.MODEL_MISSING if error.code == 404 else AiErrorKind.HTTP_ERROR
            LOG.warning("ai http %s at %s", error.code, self.origin() or "endpoint")
            # 404 from Ollama means the model name is wrong (verified live 2026-11-30: body
            # `{"error":"model '…' not found"}`); anything else stays a plain HTTP error.
            return None, AiError(kind, detail or f"HTTP {error.code}")
        except (TimeoutError, urllib.error.URLError) as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, TimeoutError) or isinstance(error, TimeoutError):
                LOG.warning("ai request timed out at %s", self.origin() or "endpoint")
                return None, AiError(AiErrorKind.TIMEOUT, f"no answer within {_fmt(timeout)}s")
            LOG.warning("ai endpoint unreachable: %s", self.origin() or "empty url")
            return None, AiError(AiErrorKind.UNREACHABLE, _clean(getattr(reason, "strerror", None) or reason or "connection failed", 60))
        except OSError as error:  # raw socket errors (connection phases raise these directly)
            LOG.warning("ai endpoint unreachable: %s", self.origin() or "empty url")
            return None, AiError(AiErrorKind.UNREACHABLE, _clean(error.strerror or "connection failed", 60))
        except Exception as error:  # noqa: BLE001 - the no-raise promise is total, not a list
            # An unexpected transport shape (a broken injectable, a stdlib surprise) still leaves
            # through the typed-error door. Only the exception *type name* is reported — messages
            # can carry URLs, and URLs can carry credentials (§9).
            LOG.warning("ai transport failure at %s: %s", self.origin() or "endpoint", type(error).__name__)
            return None, AiError(AiErrorKind.BAD_RESPONSE, f"transport failure ({type(error).__name__})")


def _fmt(value: float) -> str:
    return f"{value:g}"


def _http_error_text(error: urllib.error.HTTPError) -> str:
    """The server's own error string if the body carries one (Ollama answers `{"error": …}`);
    never the raw body, which may be HTML or junk (§9: data, clipped)."""
    try:
        raw = error.read(4096)
        payload = json.loads(raw.decode("utf-8", "replace"))
        if isinstance(payload, dict) and isinstance(payload.get("error"), str):
            return payload["error"]
    except (OSError, ValueError):
        pass
    return f"HTTP {error.code}"


def _model_names(data: Optional[bytes]) -> Optional[tuple[str, ...]]:
    """`/api/tags` → the tuple of model names; None when the payload is not that shape."""
    if data is None:
        return None
    try:
        payload = json.loads(data.decode("utf-8", "replace"))
    except ValueError:
        return None
    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, list):
        return None
    names: list[str] = []
    for entry in models:
        if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"]:
            names.append(entry["name"])
    return tuple(names)  # an empty list is honest: reachable, zero models pulled


def _answer_text(data: Optional[bytes]) -> Optional[str]:
    """`/api/chat` → the reply's text; None for anything that is not a chat-shaped answer."""
    if data is None:
        return None
    try:
        payload = json.loads(data.decode("utf-8", "replace"))
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    message = payload.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        return message["content"]
    # `/api/generate` compatibility (the brief allows either endpoint): its reply is `response`.
    if isinstance(payload.get("response"), str):
        return payload["response"]
    return None


__all__ = [
    "AiError",
    "AiErrorKind",
    "AiReply",
    "AiService",
    "AiSettings",
    "AiState",
    "AiStatus",
    "MAX_PROMPT_CHARS",
    "MAX_RESPONSE_BYTES",
    "MAX_RESPONSE_CHARS",
    "REQUEST_TIMEOUT_SECONDS",
    "STATUS_TIMEOUT_SECONDS",
]
