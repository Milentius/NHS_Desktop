"""OSC 52 clipboard encoding (§11 P9: text from the apps to the *user's* terminal clipboard).

The wire format is ``ESC ] 52 ; c ; <base64> ST``, where *c* is the clipboard selection and ST is
``ESC \\``. Base64 is load-bearing, not decoration: the payload is the only part a terminal echoes
back into its own parser, and a pure ``[A-Za-z0-9+/=]`` alphabet makes it impossible for copied
text — newlines, escapes, control characters, a filename holding ``\\x1b`` — to fake the framing or
move the cursor. The bytes copied *are* the bytes on the wire: UTF-8 with the `surrogateescape`
handler, which is how §9's "filenames from disk" (undecodable bytes arrive as lone surrogates in
Python `str`) round-trip back to the exact original bytes instead of raising or being rewritten by
the stream's error handler.

Three rules this module keeps, each of them an architecture § reference:

* **bounded, never chunked** — one sequence per copy, capped at `MAX_CLIPBOARD_BYTES` of payload
  (§8: cap output volume everywhere; §0 P7: a single write ≤ ~88 KiB is one WriterThread item, the
  size class the session save already treats as sync-safe). Oversized copies are *refused* rather
  than truncated: half a selection appearing in the clipboard would be exactly the surprising
  content §11 P9 forbids. Refusal is decided **before** anything is deleted, so a cut can never
  destroy text this seam would not carry.
* **it never touches stdout itself** — `emit` hands the sequence to the app's own driver, the one
  channel Textual owns (§0: "Textual owns stdout"; `App.copy_to_clipboard` in 8.2.8 writes through
  the very same seam, §0 P9's investigation).
* **contents are data, never diagnostics** — this module does not log, store or echo what it copies;
  callers that report a refusal report the *size*, not the text (§9).

Pure stdlib (`base64`), no Textual import, the §2 rule for `util/` — the app object is only
duck-typed for its `_driver` (§0 P7 precedent: 8.2.8 exposes no public accessor).
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    pass  # the app is duck-typed (`app._driver`), so this module names no textual type

#: Maximum clipboard payload in UTF-8 bytes of *text* (base64 grows it to 4/3). 64 KiB is not a
#: new number: §11 P7's `SESSION_TEXT_CAP` is the desktop's existing verdict on "what one bounded
#: burst over this wire may carry", and §8's slow-SSH analysis (a ~87 KiB burst after base64 is a
#: fraction of a second on the link the desktop already repaints through) is satisfied by the same
#: reasoning. A selection bigger than this is refused with a stated reason, never split, never
#: truncated (§11 P9: "behaviour on oversized payloads is a stated, tested refusal").
MAX_CLIPBOARD_BYTES = 64 * 1024

#: The fixed framing: ``ESC ] 52 ; c ;`` and ST. The sequence's own bytes, not a terminal's —
#: `encode` below is exactly what the user's terminal will receive.
OSC_PREFIX = "\x1b]52;c;"
OSC_TERMINATOR = "\x1b\\"


class Status(str, Enum):
    """How a copy attempt ended. Every branch is user-visible; none carries the text itself."""

    COPIED = "copied"
    EMPTY = "empty"            # nothing was selected — copying nothing is not a clipboard write
    TOO_LARGE = "too_large"    # over `MAX_CLIPBOARD_BYTES` — refused whole, nothing was sent


@dataclass(frozen=True)
class Outcome:
    """The result of `payload_for` / `emit`: status, the size facts, and the sequence (or `None`)."""

    status: Status
    payload_bytes: int
    sequence: "str | None"

    @property
    def ok(self) -> bool:
        return self.status is Status.COPIED


def payload_of(text: str) -> bytes:
    """The exact bytes this copy carries: UTF-8 with `surrogateescape`, so a filename that
    arrived from `os.scandir` as a `str` with undecodable bytes leaves on the wire as those
    same bytes (§9: data in, data out, nothing mangled on either side)."""
    return text.encode("utf-8", "surrogateescape")


def encode(text: str) -> str:
    """Build the complete OSC 52 sequence for `text` — framing, base64, ST — and nothing else.

    Pure and total: no cap check (that is `payload_for`'s job), no app, no I/O. The base64 payload
    can only contain ``[A-Za-z0-9+/=]``, so whatever `text` held, the sequence cannot contain a
    CR, LF or ESC before the terminator — the framing is unfakeable by copied content.
    """
    b64 = base64.b64encode(payload_of(text)).decode("ascii")
    return f"{OSC_PREFIX}{b64}{OSC_TERMINATOR}"


def payload_for(text: str) -> Outcome:
    """The cap decision as data: empty → `EMPTY`, over `MAX_CLIPBOARD_BYTES` → `TOO_LARGE`
    (with no sequence at all), otherwise the exact sequence."""
    size = len(payload_of(text))
    if not size:
        return Outcome(Status.EMPTY, 0, None)
    if size > MAX_CLIPBOARD_BYTES:
        return Outcome(Status.TOO_LARGE, size, None)
    return Outcome(Status.COPIED, size, encode(text))


def emit(app: Any, text: str) -> Outcome:
    """Copy `text` by writing the bounded OSC 52 sequence through *app's own output channel*.

    The channel is Textual's driver (`app._driver.write`): the single queue every frame and every
    escape Textual emits shares — 8.2.8's own `App.copy_to_clipboard` uses the very same call, so
    NHSD's copies and Textual's are interleaved by exactly one mechanism, and nothing is ever
    written to stdout behind the app's back (§0). No driver yet (before app mode) means no
    sequence leaves; the outcome still reports the size decision honestly.
    """
    outcome = payload_for(text)
    if outcome.sequence is None:
        return outcome
    driver = getattr(app, "_driver", None)  # textual 8.2.8 exposes no public accessor (§0 P7)
    if driver is None:  # pragma: no cover - every running app has a driver
        return Outcome(outcome.status, outcome.payload_bytes, None)
    driver.write(outcome.sequence)
    return outcome


def fits(text: str) -> bool:
    """Would `text` pass the cap? (Used by the editor's cut guard, which must know *before*
    deleting: a refused cut that has already eaten the text is the surprising half of §11 P9.)"""
    return payload_for(text).status is Status.COPIED


__all__ = [
    "MAX_CLIPBOARD_BYTES",
    "OSC_PREFIX",
    "OSC_TERMINATOR",
    "Outcome",
    "Status",
    "emit",
    "encode",
    "fits",
    "payload_for",
    "payload_of",
]
