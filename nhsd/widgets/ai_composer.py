"""`AiComposer` — the shared multi-line composer behind both AI doors (chunk AI-2).

Why the widget lives **here**: the f9 chat prompt and the f5 inline instruction are the
same contract twice. AI-2 replaced both single-line `Input`s because 8.2.8's
`Input._on_paste` keeps only `event.text.splitlines()[0]` — a pasted multiline ask was
silently truncated at the first newline (the owner's measured finding that started the
hunt). One class means the send chord, the paste-honesty rule and the frame labels live
once, and the two doors cannot drift apart — the same reason `AiChatPanel` and `AiRegion`
sit in `widgets/` (§1: no second copy, no app-to-app import).

The send chord is **`ctrl+g`** (owner ruling 2026-12-19, after the full key inventory in
docs/ai-integration.md §0k): 0x07 BEL — decoder-named with no alias family, claimed by no
table in this window's chain (`TextArea`, `Input`, `Screen`, `App`, `EditorView`,
`AiRegion`, the workspace globals, the keymap fixed set), no flow-control or Enter-family
meaning, and BM2 already proved the raw byte reaches the shipped product over a real pty
(development-notes 2026-12-14). `enter` now does what every multi-line text surface needs:
inserts a newline (`TextArea`'s own behaviour — nothing here overrides it).

**Paste follows the same rule** (AI-3, 2026-12-20, measured on the live wire): the insert is
`TextArea`'s own behaviour and this class must not invoke it. 8.2.8's
`MessagePump._get_dispatch_methods` dispatches `_on_paste` from **every** class in the widget's
MRO that defines it in its own `__dict__`, so the `await super()._on_paste(event)` this method
used to make ran the base insert a second time — one `events.Paste`, the block twice
back-to-back. `AiComposer._on_paste` posts `Pasted` and nothing else, and its line count is
newline-style agnostic because the wire is: PuTTY delivers LF, Windows Terminal delivers CR.

The binding sits on the **composer, non-priority** — it answers only while the composer
holds the keyboard. It consumes no printable, so `a`/`r`/`esc` (the region's decision and
close doors) and the view's `f5`/`f9`/`f12` bubble exactly as before, and the doors'
negative legs (document focused, modal up, terminal child) are pinned by tests, not hoped
for.

Like the rest of `widgets/`, this presents and asks: no service, no thread, no buffer.
The panel and the region turn `SendRequested` into their existing `Submitted(prompt)` /
`InlineSent(instruction)` messages — signatures and semantics unchanged (AI-2 ground
rule E) — so the view's handlers and the busy latch never move.
"""

from __future__ import annotations

from textual import events
from textual.binding import Binding
from textual.message import Message
from textual.widgets import TextArea

from nhsd.util.i18n import _

#: The ruled send chord (owner ruling, docs/ai-integration.md §0k): 0x07 BEL on the
#: classic wire. `keys.py` spells `ControlG = "ctrl+g"`; `_ansi_sequences.py` maps the
#: byte with no alias fold.
SEND_KEY = "ctrl+g"

#: The chat answer's scroll door (owner ruling, §0k): 0x0C FF. Bound on the CHAT PANEL
#: (composer ↔ answer-area focus toggle) — not on the composer, and not on the inline
#: body: the inline diff keeps its exact E/F-era posture (`show_proposal` focuses it on
#: arrival, `a`/`r` stay live there). `tab` is NOT this door: the desktop binds
#: tab/shift+tab to window cycling (`shell/actions.py`), and the answer area's printable
#: shield is scoped so it never strips the region's `a`/`r`.
SCROLL_KEY = "ctrl+l"

#: Content rows the composer shows — the brief's "2-3 visible rows", RULED at 2 (owner
#: ruling 2026-12-19: bodies 13, floor 16, the editor's default 76×19 window keeps opening
#: the dock — at ZERO slack, which `RegionFloorsTest` pins so the next added row fails a
#: test, not first-use docking). With `TextArea`'s default `border: tall` the box is 4 rows
#: TOTAL — Textual is border-box (geometry.py:7, verified by row-dump on 8.2.8): the border
#: rows live INSIDE the declared height, not on top of it.
COMPOSER_ROWS = 2
COMPOSER_BOX_ROWS = COMPOSER_ROWS + 2


class AiComposer(TextArea):
    """A 2-row multi-line entry that sends on `ctrl+g` and never loses a pasted newline."""

    class SendRequested(Message):
        """The send chord, pressed while this composer holds the keyboard.

        Carries the composer (8.2.8 messages expose no public sender — the IDE's
        `.text_area`-attribute precedent, `apps/ide/view.py:1044`), not a payload: the owner
        (panel or region) reads the whole buffer verbatim and applies its own gates, so the
        non-blank rule and the one-in-flight latch keep exactly one home per door, as before.
        """

        def __init__(self, composer: "AiComposer") -> None:
            super().__init__()
            self.composer = composer

    class Pasted(Message):
        """A paste that arrived taller than the box can show.

        The honesty note the owner asked for: pasted text is never silently cut any more —
        the buffer holds all of it, and the hosting surface says how much on its own
        one-line machinery (the panel's note line, the region's status line).
        """

        def __init__(self, composer: "AiComposer", lines: int, chars: int) -> None:
            super().__init__()
            self.composer = composer
            self.lines = lines
            self.chars = chars

    DEFAULT_CSS = """
    AiComposer {
        height: 4;  /* COMPOSER_BOX_ROWS: border-box — border: tall rows INSIDE, 2 content
                       rows visible (§0k) */
        width: 1fr;
    }
    """

    # Non-priority, on the composer: it answers ONLY while the composer holds the
    # keyboard (owner ruling). `TextArea` binds no `ctrl+g`, so nothing above can steal
    # it from the buffer, and nothing here steals a printable from the buffer.
    BINDINGS = [
        Binding(SEND_KEY, "ai_composer_send", _("Send"), show=False, priority=False),
    ]

    def __init__(self, *, label: str = "", key_hint: str = "", **kwargs) -> None:
        kwargs.setdefault("soft_wrap", True)  # display only: the buffer stays verbatim
        super().__init__(**kwargs)
        # The label rides the FRAME, not a placeholder: `TextArea` has no placeholder, and
        # the blank-field-still-reads rule (the label sweep) is what `border_title`
        # carries here — the same "paints on existing rules, never as a text row" pattern
        # as the panel's identity (apps/ide, apps/system, widgets/menubar precedents).
        self.border_title = label
        self.border_subtitle = key_hint

    #: (`TextArea.text` — inherited, not overridden — is the whole buffer verbatim: the
    #: document's `str` with its newlines intact. That is the contract both send doors post.)

    def clear_text(self) -> None:
        """Empty the buffer (the doors' own post-send rules decide who does)."""
        self.load_text("")

    def action_ai_composer_send(self) -> None:
        self.post_message(self.SendRequested(self))

    async def _on_paste(self, event: events.Paste) -> None:
        # AI-3: the INSERT is not this method's job. 8.2.8's `MessagePump._get_dispatch_methods`
        # walks the widget's MRO and invokes `_on_paste` from every class defining it in its own
        # `__dict__`, so the inherited `TextArea._on_paste` — which inserts the whole text,
        # newlines included (the truncation was an `Input` thing) — is already dispatched as its
        # own handler right after this one. The `await super()._on_paste(event)` this method used
        # to make ran that base handler a SECOND time: one `events.Paste`, the block twice
        # back-to-back, both doors, both clients (measured, ~/team/reports/AI-PASTE-DIAG-report.md).
        # What is left here is the honesty note, and nothing else.
        #
        # The line count is newline-style agnostic (AI-3 defect 2, measured in the owner's
        # captures): PuTTY delivers LF, Windows Terminal delivers bare CR, and the document
        # normalises either into its own newline (`Document.replace_range` splits with
        # `splitlines()`), so a 6-line CR paste grew the buffer while `count("\n") + 1` read one
        # line and the note never fired. Normalising first reproduces `document.line_count` for
        # all three shapes and keeps the LF wording exactly as measured — `len(splitlines())`
        # would under-read a trailing newline by one.
        text = event.text.replace("\r\n", "\n").replace("\r", "\n")
        lines = text.count("\n") + 1
        if lines > COMPOSER_ROWS:
            self.post_message(self.Pasted(self, lines=lines, chars=len(event.text)))


__all__ = ["AiComposer", "COMPOSER_BOX_ROWS", "COMPOSER_ROWS", "SCROLL_KEY", "SEND_KEY"]
