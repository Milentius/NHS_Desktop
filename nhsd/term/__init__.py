"""`nhsd.term` — the P10 VT100/xterm-subset screen model and byte-stream parser.

Pure Python, per §11-P10: zero Textual imports, zero pty contact, zero new dependencies (the
architecture test suite pins all three). This is the testable core of the real terminal — P11
mounts it in a widget over the existing pty machinery, P12 hardens it against a conformance
sweep. Nothing here renders, opens a file, spawns a process, or knows a desktop exists.

Public surface:

* `Screen(rows, cols)` — the model: fixed grids of cells (char + attrs), cursor with deferred
  auto-wrap, scroll region, tab stops, alternate buffer, save/restore slots, bounded OSC ring,
  bounded response queue, titles. `snapshot()`/`validate()` exist for tests; `resize()` for P11.
* `Parser(screen)` — the byte state machine. `feed(bytes)` in *any* chunking; `reset()` drops a
  partial sequence at EOF-like boundaries; `pending_bytes` states the transport's bound.
* `TERM` — the `TERM` value this model claims (`xterm-256color`), the recorded §11-P10 "name it
  honestly" decision: deliberately *reuse xterm's claims*; the reasoning, the deviations, the
  full subset table and every parser limit live in the delivered-note of
  `architecture/10-terminal-screen-model.md`.

The contract is the subset table there; the contract here in code is that *nothing outside it*
grows without bound and *nothing outside it* raises: malformed input is refused or ignored, and
`Screen.validate()` is the invariant every feed leaves standing.
"""

from __future__ import annotations

from .attrs import (
    DEFAULT,
    RGB_TAG,
    Attrs,
    blank_attrs,
    is_palette,
    is_rgb,
    palette_rgb,
    rgb,
    rgb_parts,
)
from .parser import (
    MAX_CSI_BYTES,
    MAX_CSI_GROUPS,
    MAX_OSC_BYTES,
    MAX_PARAM_DIGITS,
    MAX_PARAM_VALUE,
    Parser,
    TERM,
)
from .screen import (
    DEC_SPECIAL_GRAPHICS,
    MAX_COMBINING_CHARS,
    MAX_OSC_EVENTS,
    MAX_RESPONSES,
    MAX_TITLE_CHARS,
    Cell,
    OscEvent,
    Screen,
)

__all__ = [
    "DEC_SPECIAL_GRAPHICS",
    "DEFAULT",
    "MAX_COMBINING_CHARS",
    "MAX_CSI_BYTES",
    "MAX_CSI_GROUPS",
    "MAX_OSC_BYTES",
    "MAX_OSC_EVENTS",
    "MAX_PARAM_DIGITS",
    "MAX_PARAM_VALUE",
    "MAX_RESPONSES",
    "MAX_TITLE_CHARS",
    "Parser",
    "RGB_TAG",
    "Screen",
    "TERM",
    "Attrs",
    "Cell",
    "OscEvent",
    "blank_attrs",
    "is_palette",
    "is_rgb",
    "palette_rgb",
    "rgb",
    "rgb_parts",
]
