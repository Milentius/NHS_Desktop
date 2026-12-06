"""`AiChatPanel` — the shared local-AI chat region (§11 Phase B1).

Why the widget lives **here** and not in `apps/editor/`: §2 caps an app subpackage at three files
(the editor is at the cap already), and decision 5 of the B1 brief fixes the panel as ONE shared
widget outside both app packages — the editor wires it this phase, the IDE is a later consumer of
the same class. `widgets/` is exactly the layer for that: presentation with real consumers, no
second copy, no app-to-app import (§1 rule 4).

The panel **presents and asks; it never acquires** (§1's subsystem row, the `widgets/metric.py`
rule applied to this family): no `nhsd.services` import, no thread, no timer, no network, no I/O.
It posts three messages — `Submitted`, `InsertRequested`, `Cleared` — and the owning view runs the
request on its own worker and feeds answers back through `set_response` / `set_note` / `set_busy`.
That split is what makes the same widget droppable into a future IDE pane with nothing to change.

No key bindings, deliberately: the window's `f9` toggle is the *view's* binding, and a focused
`Input` consumes only printables — function keys bubble to the view exactly like they do from the
focused `TextArea` (the same mechanism f2/f8 ride). So closing works from inside the prompt box.

Contents are exactly the B1 brief's: one prompt `Input`, one response area, and **two** buttons —
`Insert` and `Clear`. No send button: `enter` in the prompt submits (the keyboard contract of every
`Input` on this desktop), and a submit while busy is ignored — "in flight" is whatever the view
last said via `set_busy(True)`, never a second source of truth.

Display honesty (§9/§14): everything that arrives from a model, a server error, or the user's own
text is **data** — inserted after translation, `escape()`d before rendering, control-stripped
first. The note line is one line by construction (folded, clipped), so an error can never grow
the panel, wrap the layout, or raise a dialog.
"""

from __future__ import annotations

from rich.markup import escape
from rich.text import Text
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import Button, Input, Static

from nhsd.util.i18n import _
from nhsd.util.text import fit, strip_control

#: The panel's own usability floor — **its** minimum, separate from the app's (§2: the panel must
#: decline to appear rather than squeeze or overlay anything already in the window). 48 columns is
#: the width at which the prompt box still shows a readable stretch of question *and* the two
#: labelled buttons plus a one-line note clear their labels; **8 rows** is every part once with a
#: whole button box (note 1 + prompt 3 + response ≥1 + the three-row button row — E's blank-control
#: fix raised this from 7, because 7 only ever fitted by clipping the buttons' last row). The
#: consumer since E is the region's floor check in `apps/editor/view.py` (`AI_REGION_MIN_ROWS`
#: 14 ≥ 8 with room for the inline body): below it the dock refuses to open and says *widen or
#: raise the window*.
AI_PANEL_MIN_COLS = 48
AI_PANEL_MIN_ROWS = 8

#: Rows the mounted panel occupies inside the editor's vertical flow — since E this is the
#: dock's column height (1fr of the region); the number stays aligned with DEFAULT_CSS's body
#: minimum (E raised both 7 → 8: one row of response plus the full button box, no clipping).
PANEL_ROWS = 8

#: The placeholder is an example, not an instruction: one short question line.
_PLACEHOLDER = _("Ask the local model…")


def _safe_display(text: str) -> str:
    """Control-strip a model answer **line by line**: `strip_control` drops newlines (they are
    Cc), and a multi-paragraph answer must keep its paragraph shape on screen. Everything else
    the util already decides: escapes, bells and C1 noise never reach the widget."""
    return "\n".join(strip_control(line) for line in text.split("\n"))


class AiChatPanel(Vertical):
    """Prompt field, response pane, `Insert` / `Clear` — the whole B1 surface."""

    class Submitted(Message):
        """Enter in the prompt box with a non-blank question. The view runs the request."""

        def __init__(self, prompt: str) -> None:
            super().__init__()
            self.prompt = prompt

    class InsertRequested(Message):
        """The `Insert` button: the view places the current response at the editor's cursor.

        The panel never touches a document — insertion is the editor's own edit door (undo,
        dirty, repaint all ride it), and this widget owns no buffer (§1).
        """

    class Cleared(Message):
        """`Clear` pressed while a request was in flight: the view cancels its worker.

        Clearing itself is fully handled here (prompt emptied, answer emptied, note reset) —
        the message carries only the *worker* consequence, because the panel owns no threads.
        """

    DEFAULT_CSS = """
    AiChatPanel {
        height: 8;  /* E: the body's honest minimum — note 1 + prompt 3 + response 1 +
                       the whole three-row button box (inside the region this is 1fr) */
        width: 1fr;
        padding: 0 1;
        background: $surface;
    }
    AiChatPanel > #ai-note {
        width: 1fr;
        height: 1;
    }
    AiChatPanel > #ai-prompt {
        width: 1fr;
    }
    AiChatPanel > #ai-response {
        width: 1fr;
        height: 1fr;
        margin: 0 1;
    }
    /* §11 Phase E, the blank-control fix at its source: B1's `height: 1` band clipped the
       three-row Button box (tall border + centred label) to a partial row — at the widths/
       heights the right-dock introduced, that clip is what painted an UNLABELED highlight
       (the owner's screenshot). The row now reserves the full box: a button either shows
       its label whole or the panel is too small to open at all (the view's floor). */
    AiChatPanel > #ai-buttons {
        width: 1fr;
        height: 3;
    }
    AiChatPanel > #ai-buttons > Button {
        margin-right: 1;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._busy = False
        self._response = ""
        self._truncated = False
        self._note = ""
        #: What the note line currently *is*, as a machine id: "" (idle), "busy", "ready", or an
        #: `AiErrorKind.value`. Tests and the view read it; rendering never depends on it.
        self.note_kind = ""

    # -- structure --------------------------------------------------------------------

    def compose(self):
        yield Static(self._note_text(), id="ai-note")
        yield Input(placeholder=_PLACEHOLDER, id="ai-prompt")
        yield Static("", id="ai-response")
        yield Horizontal(
            Button(_("Insert"), id="ai-insert", variant="primary", disabled=True),
            Button(_("Clear"), id="ai-clear", variant="default"),
            id="ai-buttons",
        )

    def on_mount(self) -> None:
        # Phase F: since E the panel is a PERMANENT region child — it mounts while the dock
        # is `display: none`, and B1's unconditional focus parked the keyboard inside a
        # hidden subtree at window compose (measured 2026-12-06: `set_focus(#ai-prompt)`
        # lands before the window's own activation, and a hidden focused widget is exactly
        # what `Screen._reset_focus` mishandles on close). The B1 rule stays true to its
        # intent — an OPENED panel holds the keyboard in its prompt — now by the region's
        # `show_mode`/`_focus_active` alone; the mount focus survives only for a host that
        # mounts the panel visibly (the same door, honest where it applies).
        prompt = self.query_one_optional("#ai-prompt", Input)
        if prompt is None or not self._on_screen():
            return
        prompt.focus()

    def _on_screen(self) -> bool:
        """True when no ancestor hides this panel — the dock's display gate, read upward."""
        return all(getattr(node, "display", True) for node in self.ancestors_with_self)

    # -- the answers the view feeds back --------------------------------------------------

    def set_busy(self, busy: bool, note: str = "") -> None:
        """In-flight state. While busy the prompt still types, but enter asks nothing new:
        'ignores further submits' is a property of this widget, not of the caller's memory."""
        self._busy = busy
        if busy:
            self._set_note_line("busy", note or _("asking the local model…"))
        elif self.note_kind == "busy":
            self._set_note_line("", "")
        self._sync_insert()
        self.refresh()

    def set_response(self, text: str, truncated: bool = False) -> None:
        """Place an answer in the response pane. Data in, escaped out (§9): markup and control
        characters never reach the screen from a model's mouth."""
        self._response = text
        self._truncated = truncated
        answer = Text(_safe_display(text))
        if truncated:
            answer.append("\n")
            # `Text.append` parses no markup (unlike a markup *string* handed to `Static.update`),
            # so the translated suffix enters as plain text — no escape, no bracket surprises.
            answer.append(_("… response truncated"), style="dim italic")
        response = self.query_one_optional("#ai-response", Static)
        if response is not None:
            response.update(answer)
        if not self._busy:
            self._set_note_line("ready" if text else "", _("answered") if text else "")
        self._sync_insert()

    def set_note(self, kind: str, message: str) -> None:
        """The one-line *why* — off, unreachable, model missing, timed out. The view composes the
        sentence (translated, with data already inserted); this widget escapes and clips it."""
        self._set_note_line(kind, message)
        self.refresh()

    def clear(self) -> None:
        """Empty the surface (the `Clear` button's whole visible job, reused by tests and by the
        view when a fresh request supersedes nothing)."""
        self._busy = False
        self._response = ""
        self._truncated = False
        response = self.query_one_optional("#ai-response", Static)
        if response is not None:
            response.update("")
        self._set_note_line("", "")
        prompt = self.query_one_optional("#ai-prompt", Input)
        if prompt is not None:
            prompt.value = ""
        self._sync_insert()

    @property
    def response_text(self) -> str:
        """The current answer verbatim (the *unstyled* text the Insert door will place)."""
        return self._response

    @property
    def busy(self) -> bool:
        return self._busy

    # -- messages ------------------------------------------------------------------------

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "ai-prompt" or self._busy:
            return  # a second enter while a request runs is ignored, never queued: latest-wins
        # is the view's worker group's job; the panel simply does not ask twice
        prompt = event.value  # raw: spaces are data, only a blank box means nothing to ask (P18)
        if not prompt.strip():
            return
        self.post_message(self.Submitted(prompt))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ai-insert":
            if self._response and not self._busy:
                self.post_message(self.InsertRequested())
        elif event.button.id == "ai-clear":
            busy = self._busy
            self.clear()
            if busy:
                self.post_message(self.Cleared())

    # -- internals ---------------------------------------------------------------------

    def _set_note_line(self, kind: str, message: str) -> None:
        self.note_kind = kind
        self._note = message
        note = self.query_one_optional("#ai-note", Static)
        if note is not None:
            note.update(self._note_text())

    def _note_text(self) -> str:
        if not self._note:
            return ""
        return f"[dim]{escape(fit(strip_control(' '.join(self._note.split())), 220))}[/dim]"

    def _sync_insert(self) -> None:
        button = self.query_one_optional("#ai-insert", Button)
        if button is not None:
            button.disabled = self._busy or not self._response


__all__ = ["AI_PANEL_MIN_COLS", "AI_PANEL_MIN_ROWS", "AiChatPanel", "PANEL_ROWS"]
