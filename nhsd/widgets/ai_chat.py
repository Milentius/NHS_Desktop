"""`AiChatPanel` — the shared local-AI chat region (§11 Phase B1; AI-2's composer + scroll).

Why the widget lives **here** and not in `apps/editor/`: §2 caps an app subpackage at three
files (the editor is at the cap already), and decision 5 of the B1 brief fixes the panel as
ONE shared widget outside both app packages — the editor wires it. The second consumer this
paragraph promised never arrived as an import: owner ruling **IDE-AI-1 (2026-12-24)**
gave the IDE its own ADAPTED COPY (`apps/ide/view.py::IdeAiPanel`), because that window forbids
`Button` — so "the IDE is a later consumer of the same class" (this line until POLISH-1,
2026-12-31) is corrected to that fact. `widgets/` is still exactly the layer for it:
presentation with a real consumer, no app-to-app import (§1 rule 4).

The panel **presents and asks; it never acquires** (§1's subsystem row, the `widgets/metric.py`
rule applied to this family): no `nhsd.services` import, no thread, no timer, no network, no
I/O. It posts three messages — `Submitted`, `InsertRequested`, `Cleared` — and the owning view
runs the request on its own worker and feeds answers back through `set_response` / `set_note` /
`set_busy`. That split is what made the surface portable at all — and portable is not the same
claim as re-used: the IDE pane was written FROM this one as its own copy (IDE-AI-1), never by
importing it.

Keys (AI-2 restated — this paragraph said "no key bindings, deliberately" while the prompt was
an `Input`): the prompt is now an `AiComposer` (`widgets/ai_composer.py`) carrying the ruled
send chord `ctrl+g` on itself, and the panel carries the answer scroll door `ctrl+l` — both
NON-priority. What the old promise still buys: the window's `f9` toggle is the *view's*
binding, and a focused `TextArea` consumes only its own table — `f5`/`f9`/`f12`/`escape` are
not in it, so they bubble to the view exactly like they did from the `Input` (the same
mechanism f2/f8 ride; pinned headless AND over a real pty). The one real claim of a focused
`TextArea` is `f6`/`f7` (`select_line`/`select_all`) — the BM2 collision class — and the
editor binds neither. The answer area (`#ai-answer`) shields the desktop's priority `q` while
it holds the keyboard (see `AiAnswerScroll`), and `ctrl+l` toggles the keyboard between
composer and answer — `tab` is NOT that door (the desktop cycles windows with it).

Contents since AI-2: one multi-line composer, one SCROLLABLE answer pane (the f9 parity fix —
the answer used to be a bare `Static` that could never scroll, while the f5 diff scrolls
because its `VerticalScroll` class carries the movement keys), and **two** buttons — `Insert`
and `Clear`. No send button: `ctrl+g` in the composer submits, and a submit while busy is
ignored — "in flight" is whatever the view last said via `set_busy(True)`, never a second
source of truth.

Display honesty (§9/§14): everything that arrives from a model, a server error, or the user's
own text is **data** — inserted after translation, `escape()`d before rendering, control-
stripped first. The note line is one line by construction (folded, clipped), so an error can
never grow the panel, wrap the layout, or raise a dialog. The note line is also where AI-2
keeps paste honesty: a paste taller than the composer shows is named, never hidden.
"""

from __future__ import annotations

from typing import Optional

from rich.markup import escape
from rich.text import Text
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Static

from nhsd.util.i18n import _
from nhsd.util.text import fit, strip_control
from nhsd.widgets.ai_composer import SCROLL_KEY, AiComposer

#: The panel's own usability floor — **its** minimum, separate from the app's (§2: the panel
#: must decline to appear rather than squeeze or overlay anything already in the window).
#: **AI-4 retarget (named, option (a) of the brief): 48 → 38, the measured figure.** 48 was
#: exported and read by NOTHING (measured at HEAD `4cce158`: only this definition and `__all__`),
#: and it lied about reality even then: the panel's only consumer since Phase E is `AiRegion`,
#: whose `REGION_MIN_COLS` (40) carries `padding: 0 1`, so the panel's own box at the dock's floor
#: is **38 columns** — measured, `panel.region.width == 38` at a 40-column dock. This constant now
#: states that fact (`REGION_MIN_COLS - 2`) and `tests/test_ai_region.py` pins both the arithmetic
#: and the measurement (the `_WM_MIN_COLS` CSS↔constant discipline). It is a DOCUMENTED floor, not
#: an enforced one: the panel has no width door of its own, and the region's floor check is what
#: declines. **13 rows** is every part once, border-box included (identity border 2 + note 1 +
#: composer 4 + answer 3 — its own `border: tall` rows INSIDE the box, viewport ≥1 — + the
#: three-row button row). AI-2 grew the row figure from 8 (E's blank-control fix, itself 7 → 8):
#: the multi-line composer's +1 and the identity/answer frames' +4, each step documented in
#: docs/ai-integration.md §0k. The row consumer since E is the region's floor check in
#: `apps/editor/view.py` (`AI_REGION_MIN_ROWS` 16 ≥ 13, the inline body's 13 governing): below it
#: the dock refuses to open and says *widen or raise the window*.
AI_PANEL_MIN_COLS = 38
AI_PANEL_MIN_ROWS = 13

#: Rows the mounted panel occupies inside the editor's vertical flow — since E this is the
#: dock's column height (1fr of the region); the number stays aligned with DEFAULT_CSS's body
#: minimum (AI-2 raised both 8 → 13; border-box, §0k).
PANEL_ROWS = 13

#: The label is an example, not an instruction: one short question line (it rides the
#: composer's frame now — `TextArea` has no placeholder — same words, same rule).
_PLACEHOLDER = _("Ask the local model…")

#: The composer's own key line: the send chord and the scroll door, named where the user
#: reads them (owner ruling: discoverability, no chrome rows — it paints on the frame).
_COMPOSER_HINT = _("ctrl+g sends · ctrl+l scrolls")


def _answer_lines(text: str) -> int:
    """Lines an answer paints (display-split, the same shape `_safe_display` keeps)."""
    return text.count("\n") + 1


def _safe_display(text: str) -> str:
    """Control-strip a model answer **line by line**: `strip_control` drops newlines (they are
    Cc), and a multi-paragraph answer must keep its paragraph shape on screen. Everything else
    the util already decides: escapes, bells and C1 noise never reach the widget."""
    return "\n".join(strip_control(line) for line in text.split("\n"))


class AiAnswerScroll(VerticalScroll):
    """The scrollable answer viewport (AI-2, the f9 parity fix's container).

    Two jobs, one class:

    * **Scroll parity** — the f5 diff scrolls because `#region-diff` is a `VerticalScroll`
      whose CLASS carries up/down/left/right/home/end/pageup/pagedown; the f9 answer used to
      be a bare `Static` that could never scroll at all (the owner's measured capability
      gap — bindings were never the missing part). Same class, same keys, mouse not assumed.
    * **The quit-door shield** — a focused plain scroll container hands the desktop's
      priority `q` to the keyboard (measured on 8.2.8: focus a `VerticalScroll`, press `q`,
      the app exits). `check_consume_key` is the framework's own answer, the one the terminal
      surface carries (`apps/terminal/surface.py`, `tests/test_terminal.py::…` vim-`:wq`
      precedent): a focused widget that CONSUMES a printable removes it from every
      priority-binding map in the chain. Printables go nowhere here; chords without a
      printable character — `escape`, `f5`/`f9`/`f12`, `ctrl+l` itself — stay the desktop's,
      so every close door still reaches the view from inside the answer area.

    Scope is the CHAT answer ONLY (owner ruling): the inline diff deliberately keeps its
    exact posture, because the same filtering in `screen._binding_chain` would strip the
    region's priority `a`/`r` while the diff holds the keyboard and silently kill
    Apply/Reject.
    """

    def check_consume_key(self, key: str, character: Optional[str]) -> bool:
        return character is not None and character.isprintable()


class AiChatPanel(Vertical):
    """Composer field, scrollable answer pane, `Insert` / `Clear` — the whole B1 surface."""

    class Submitted(Message):
        """The send chord in the composer with a non-blank question (AI-2: the chord is
        `ctrl+g`, the box is multi-line, the prompt is the WHOLE buffer). The view runs the
        request."""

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
        height: 13;  /* AI-2's honest minimum, border-box: identity border 2 + note 1 +
                        composer 4 + answer 3 (own borders inside, viewport ≥1) + the whole
                        three-row button box (inside the region this is 1fr) — every step
                        documented in docs/ai-integration.md §0k */
        width: 1fr;
        padding: 0 1;
        /* Item 4 (panel identity): the f9 door wears its name on the FRAME — `border_title`
           painted on these rules, never as a text row, theme tokens only (apps/ide,
           apps/system, widgets/menubar precedent). This is what the two doors lacked: an
           open chat and an open inline body were visually identical. */
        border: round $primary;
        background: $surface;
    }
    AiChatPanel > #ai-note {
        width: 1fr;
        height: 1;
    }
    AiChatPanel > #ai-prompt {
        width: 1fr;
    }
    /* The answer pane: a focusable scroll viewport. `border: tall` costs COLUMNS, never
       rows, and is the composer/input affordance pattern itself — blurred when unfocused,
       lit when focused, so "where is my keyboard" (item 3's focus state) is VISIBLE with
       no colour literals and no layout shift.
       POLISH-1 (2026-12-31, the owner's live-session measurement): NO horizontal margin. The old
       `margin: 0 1` inset the answer by one column each side, so it read as a narrower box than
       the prompt above it and the buttons below it (measured at a 120-column window: prompt
       x=81 w=35, answer x=82 w=33, buttons x=81 w=35). All three now share one x and one width;
       `tests/test_ai.py::AiPanelDesktopTest` pins that equality at the panel floor and wide. */
    AiChatPanel > #ai-answer {
        width: 1fr;
        height: 1fr;
        border: tall $border-blurred;
    }
    AiChatPanel > #ai-answer:focus {
        border: tall $border;
    }
    AiChatPanel > #ai-answer > #ai-response {
        width: 1fr;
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

    #: The panel's own key line (item 3's door, non-priority, panel subtree only): the
    #: keyboard toggles between composer and answer area — `tab` is the desktop's window
    #: cycle, so an in-panel door had to be ruled (docs/ai-integration.md §0k).
    BINDINGS = [
        Binding(SCROLL_KEY, "toggle_answer_focus", _("Scroll the answer"), show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._busy = False
        self._response = ""
        self._truncated = False
        self._note = ""
        #: What the note line currently *is*, as a machine id: "" (idle), "busy", "ready",
        #: "pasted" (AI-2: a paste taller than the composer), or an `AiErrorKind.value`.
        #: Tests and the view read it; rendering never depends on it.
        self.note_kind = ""
        # Item 4: the f9 door names itself on its frame (the inline door's identity rides
        # its head Static instead — one mechanism per door, no duplicate, §0k).
        self.border_title = _("AI CHAT")

    # -- structure --------------------------------------------------------------------

    def compose(self):
        yield Static(self._note_text(), id="ai-note")
        yield AiComposer(id="ai-prompt", label=_PLACEHOLDER, key_hint=_COMPOSER_HINT)
        yield AiAnswerScroll(Static("", id="ai-response"), id="ai-answer")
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
        prompt = self.query_one_optional("#ai-prompt", AiComposer)
        if prompt is None or not self._on_screen():
            return
        prompt.focus()

    def _on_screen(self) -> bool:
        """True when no ancestor hides this panel — the dock's display gate, read upward."""
        return all(getattr(node, "display", True) for node in self.ancestors_with_self)

    # -- the answers the view feeds back --------------------------------------------------

    def set_busy(self, busy: bool, note: str = "") -> None:
        """In-flight state. While busy the composer still types, but the send chord asks
        nothing new: 'ignores further submits' is a property of this widget, not of the
        caller's memory."""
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
        # A fresh answer starts at its top (AI-2 assumption, §0k): the pane is a scroll
        # viewport now, and landing mid-previous-answer would be the old surface lying.
        scroll = self.query_one_optional("#ai-answer", AiAnswerScroll)
        if scroll is not None:
            # animate=False: a fresh answer starts at its top NOW, it does not slide (the
            # animated home leaves an asymptotic float residual — measured 8e-09 — and the
            # honest surface of a new answer is its first line, not a travel animation).
            scroll.scroll_home(animate=False)
        if not self._busy:
            # Arrival feedback WITHOUT focus theft (owner ruling E): the keyboard stays
            # where the user left it; the note says the answer landed, and — only when the
            # answer is taller than the viewport (the container's own content rows;
            # `max_scroll_y` is stale inside the same handler that grew the content,
            # measured) — that `ctrl+l` moves the keyboard to scroll.
            if not text:
                self._set_note_line("", "")
            elif scroll is not None and _answer_lines(text) > scroll.content_region.height:
                self._set_note_line("ready", _("answered · ctrl+l scrolls"))
            else:
                self._set_note_line("ready", _("answered"))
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
        scroll = self.query_one_optional("#ai-answer", AiAnswerScroll)
        if scroll is not None:
            scroll.scroll_home(animate=False)
        self._set_note_line("", "")
        prompt = self.query_one_optional("#ai-prompt", AiComposer)
        if prompt is not None:
            prompt.clear_text()
        self._sync_insert()

    @property
    def response_text(self) -> str:
        """The current answer verbatim (the *unstyled* text the Insert door will place)."""
        return self._response

    @property
    def busy(self) -> bool:
        return self._busy

    # -- messages ------------------------------------------------------------------------

    def on_ai_composer_send_requested(self, event: AiComposer.SendRequested) -> None:
        # The ruled chord, landed on the panel's own composer. The event stops HERE: the
        # panel is the region's chat child, and the region's inline gate must never see a
        # chat send (its own guard is the composer identity; stopping is the belt).
        event.stop()
        if event.composer is not self.query_one_optional("#ai-prompt", AiComposer):
            return
        self._submit_prompt(event.composer.text)

    def on_ai_composer_pasted(self, event: AiComposer.Pasted) -> None:
        event.stop()
        if event.composer is not self.query_one_optional("#ai-prompt", AiComposer):
            return
        if self._busy:
            return  # the busy line is the ask's state; the paste fact stays in the buffer
        self._set_note_line(
            "pasted",
            _("pasted {lines} lines · ctrl+g sends all").format(lines=event.lines),
        )
        self.refresh()

    def _submit_prompt(self, prompt: str) -> None:
        """The one gate, whichever door it arrived from: busy ignores, blank means nothing.

        AI-2 retired the `Input.Submitted` path with the `Input` itself: the prompt is an
        `AiComposer`, its chord posts `SendRequested`, and this gate — busy first, then
        blank, then post — is byte-for-byte B1's order (docs/ai-integration.md §0k).
        """
        if self._busy:
            return  # a second send while a request runs is ignored, never queued: latest-wins
        # is the view's worker group's job; the panel simply does not ask twice
        if not prompt.strip():
            return  # raw: spaces are data, only a blank box means nothing to ask (P18)
        self.post_message(self.Submitted(prompt))

    def action_toggle_answer_focus(self) -> None:
        answer = self.query_one_optional("#ai-answer", AiAnswerScroll)
        if answer is None or not self._on_screen():
            return  # hidden dock: the door answers nothing in an invisible subtree
        if self.app.focused is answer:
            prompt = self.query_one_optional("#ai-prompt", AiComposer)
            if prompt is not None:
                prompt.focus()
        else:
            answer.focus()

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


__all__ = ["AI_PANEL_MIN_COLS", "AI_PANEL_MIN_ROWS", "AiAnswerScroll", "AiChatPanel",
           "PANEL_ROWS"]
