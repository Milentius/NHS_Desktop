"""`AiReviewScreen` — the focused diff review for an inline AI edit (§11 Phase B2).

Why the screen lives **here** and not in `apps/editor/`: the same §2 three-file cap that moved
`AiChatPanel` out in B1 moves this modal out now — the editor stays `__init__/text_area/view`.
Like the chat panel it owns zero I/O and knows zero services: the caller hands it plain data
(names, coordinates, the two texts) and receives one answer through the `ModalScreen` result:
`"apply"`, `"reject"`, or `None` for cancel. It cannot write to anything — the edit door lives
on the view, and that is the whole "extraction feeds the review overlay only" guarantee (§9:
model output is data; data does not get an editing hand).

The key facts, each pinned by `tests/test_ai_inline.py`:

* **a / r / escape are answered by priority bindings** — the ConfirmScreen/ChoiceScreen mechanism
  (dialog.py), chosen because it is the one key path proven on this desktop's own pty harness to
  answer a dialog whatever the window behind it binds. The modal needs no key-swallowing
  `on_key`: 8.2.8's `_modal_binding_chain` (screen.py) resolves keys only against nodes up to
  the modal, so the window behind is off-chain entirely — and `App._check_bindings` (app.py,
  measured 4342:1) runs its non-priority pass AFTER the DOM bubble, which a blanket stop would
  wrongly intercept (it would kill the diff body's own scroll keys). The app layer's own
  printables are `q`-priority — answered next — plus `ctrl+c`'s harmless help note.
  The `quit_veto` method (§11 P7's door, the first dialog to use it) means the desktop's own
  priority `q` cannot exit through an unanswered review.
* **Focus leaves the text area**: the diff body is a `VerticalScroll` (the desktop's one scrolling
  presentation), and while it takes the keyboard for its own page/arrow scrolling, it consumes no
  printables — the document cannot receive a character the overlay did not answer.
* **Everything rendered here is data**: the diff comes from stdlib `difflib` over the two texts,
  built as a `rich.Text` (no markup parsing anywhere near model output), each line control-
  stripped on the way in — the `ai_chat.py` display discipline restated for a diff, with one
  deliberate TAB divergence named at `_diff_text`.
"""

from __future__ import annotations

import difflib
from typing import Optional
from unicodedata import category

from rich.markup import escape
from rich.text import Text
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from nhsd.util.i18n import _
from nhsd.util.text import fit, strip_control

#: Rows of diff ever painted. The capture cap already bounds the request to
#: `MAX_INLINE_CONTEXT_CHARS`, but a hostile or confused model answer can still produce hundreds
#: of changed lines; a review nobody can finish reading is not a confirmation. Beyond the cap the
#: tail is *counted and named*, never silently dropped (the `truncated=True` honesty pattern).
DIFF_VIEW_ROWS = 200

#: The three answers, as the dismiss values the view routes on.
APPLY = "apply"
REJECT = "reject"


def _safe_line(text: str) -> str:
    """One display-safe diff line: C0/C1 controls dropped, TAB kept, nothing else rewritten.

    `strip_control` drops tab (it is Cc) — right for prose, wrong for a code diff where the
    indentation on screen must match the indentation that will be applied. Everything that
    could carry an escape into the user's terminal (`category[0] == "C"`) still goes; the
    leading `+`/`-`/`@@`/context shape of the line is preserved so the styling switch below
    reads the same text the diff produced.
    """
    return "".join(
        char if (category(char)[0] != "C" or char == "\t") else "" for char in text
    )


class AiReviewScreen(ModalScreen[Optional[str]]):
    """Unified diff of old-vs-proposed, with exactly three answers: a, r, esc."""

    DEFAULT_CSS = """
    AiReviewScreen {
        align: center middle;
    }
    AiReviewScreen > #ai-review-box {
        width: 90%;
        min-width: 46;
        max-width: 100%;
        height: 92%;
        padding: 0 1;
        border: round $primary;
        background: $surface;
    }
    AiReviewScreen > #ai-review-box > Static {
        width: 1fr;
        height: auto;
    }
    AiReviewScreen > #ai-review-box > VerticalScroll {
        width: 1fr;
        height: 1fr;
    }
    """

    # Priority, the dialog family's answer (dialog.py): the keys belong to the review, not to
    # whatever held focus underneath. `escape` closes as *cancel* — a distinct word from reject
    # in the status line, an identical no-op to the buffer (§9: nothing applies without `a`).
    BINDINGS = [
        Binding("a", "decide_review('apply')", _("Apply"), priority=True),
        Binding("r", "decide_review('reject')", _("Reject"), priority=True),
        Binding("escape", "cancel_review", _("Cancel"), priority=True),
    ]

    def __init__(
        self,
        buffer_name: str,
        start: tuple[int, int],
        end: tuple[int, int],
        old_text: str,
        new_text: str,
        instruction: str = "",
    ) -> None:
        super().__init__()
        self._buffer_name = buffer_name
        self._start = start
        self._end = end
        self._old = old_text
        self._new = new_text
        self._instruction = instruction

    # -- the surface ----------------------------------------------------------------------

    def compose(self):
        # Constructor children so the `#ai-review-box > …` selectors match (PromptScreen's rule).
        yield Vertical(
            Static(self._title_line(), id="ai-review-title"),
            Static(self._range_line(), id="ai-review-range"),
            *( (Static(self._instruction_line(), id="ai-review-ask"),) if self._instruction else () ),
            VerticalScroll(Static(self._diff_text(), id="ai-review-diff"), id="ai-review-scroll"),
            Static(self._hint_line(), id="ai-review-hint"),
            id="ai-review-box",
        )

    def on_mount(self) -> None:
        # The scroll body takes the keyboard so a long diff pages; it consumes no printables,
        # which is the half the focus test pins: the text area underneath is not focused, and
        # `a`/`r` reach this screen either way (priority).
        scroll = self.query_one_optional("#ai-review-scroll", VerticalScroll)
        if scroll is not None:
            scroll.focus()

    def _title_line(self) -> str:
        return f"[b]{escape(fit(strip_control(self._buffer_name), 60))}[/b] — " + _(
            "AI edit — review before applying"
        )

    def _range_line(self) -> str:
        # 1-based for the human, exactly the numbers a unified-diff hunk header will carry.
        first, last = self._start[0] + 1, self._end[0] + 1
        span = f"{first}" if first == last else f"{first}–{last}"
        old_rows = self._old.count("\n") + 1
        new_rows = self._new.count("\n") + 1
        return "[dim]" + _("lines {span} · {old} → {new} lines · {chars} characters").format(
            span=span, old=old_rows, new=new_rows, chars=len(self._old)
        ) + "[/dim]"

    def _instruction_line(self) -> str:
        return "[dim]" + escape(
            _("asked: {text}").format(text=fit(strip_control(" ".join(self._instruction.split())), 140))
        ) + "[/dim]"

    def _hint_line(self) -> str:
        return (
            "[dim]"
            + _("a apply · r reject · esc cancel — one undo reverses an apply")
            + "[/dim]"
        )

    def _diff_text(self) -> Text:
        """`difflib.unified_diff` over the two texts, styled by line shape (stdlib, no new dep).

        The line prefixes are the contract: '+' added, '-' removed, '@@' the hunk's own line
        numbers, anything else context. The proposed text is model output — every line enters as
        a `Text` append, never as markup. One deliberate divergence from `ai_chat.py`'s
        `_safe_display`: TABS SURVIVE here. `strip_control` drops Cc (tab included) because prose
        does not need it; a *code* diff whose indentation silently vanishes would describe a
        proposal that is not the one applied — indentation is review-visible data. Every other
        control character (the terminal-escape family §9 is about) is still dropped line by line.
        """
        diff = difflib.unified_diff(
            self._old.split("\n"),
            self._new.split("\n"),
            fromfile=_("current"),
            tofile=_("proposed"),
            lineterm="",
            n=2,
        )
        body = Text()
        painted = 0
        dropped = 0
        for line in diff:
            if painted >= DIFF_VIEW_ROWS:
                dropped += 1
                continue
            painted += 1
            plain = _safe_line(line)
            if plain.startswith("+") and not plain.startswith("+++"):
                body.append(plain + "\n", style="green")
            elif plain.startswith("-") and not plain.startswith("---"):
                body.append(plain + "\n", style="red")
            elif plain.startswith("@@"):
                body.append(plain + "\n", style="cyan bold")
            elif plain.startswith(("+++", "---")):
                body.append(plain + "\n", style="bold")
            else:
                body.append(plain + "\n")
        if dropped:
            body.append(
                _("… {count} more diff lines not shown").format(count=dropped) + "\n",
                style="dim italic",
            )
        if painted == 0:
            body.append(_("the proposal is identical to the text on screen"), style="dim italic")
        return body

    # -- the answers ------------------------------------------------------------------------

    def quit_veto(self) -> bool:
        """§11 P7's shutdown veto, the dialog's way: `q` never leaves through a review.

        The app's own `q` is priority and answers before events forward — this method is the
        one door the app checks first (`action_quit_desktop`), and the honest answer for a
        visible, unanswered proposal is: not while you are deciding. (`ctrl+q` remains the
        framework-level escape it has been since P0 for every screen on this desktop.)
        """
        return True

    def action_decide_review(self, decision: str) -> None:
        if decision in (APPLY, REJECT):
            self.dismiss(decision)

    def action_cancel_review(self) -> None:
        self.dismiss(None)


__all__ = ["APPLY", "AiReviewScreen", "DIFF_VIEW_ROWS", "REJECT"]
