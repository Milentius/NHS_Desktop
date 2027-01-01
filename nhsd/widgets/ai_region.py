"""`AiRegion` — the right-docked AI region of the editor window (§11 Phase E).

One column docked right of the text, hosting BOTH AI modes — inline edit (`f5`) and chat
(`f9`) — replacing the chunk-B2 presentation (fullscreen `PromptScreen` + `AiReviewScreen`
modal + a panel squeezed below the text). The owner's measured direction: the editor keeps
every row it had (the dock steals COLUMNS, never rows) and the region's width FLOOR is what
keeps every control's label whole. Since AI-4 the dock also GROWS: it holds `REGION_MIN_COLS`
as its minimum and takes ≈35 % of the window content above it, so a wider window is a wider
dock — the floor is what the label rule rests on, not the width.

Why here, in `widgets/`: §2's three-file cap on `apps/editor/` (unchanged since B1 moved
`AiChatPanel` out). This dock is the **editor's own**: the claim this paragraph carried — "the
future IDE port consumes the SAME class" — was falsified by owner ruling **IDE-AI-1
(2026-12-24)**, which gave that window its own adapted copy (`apps/ide/view.py::IdeAiPanel`),
and POLISH-1 (2026-12-31) corrects the sentence to that fact. This widget presents and asks; it
owns no service, no thread, no buffer — the three messages (`InlineSent`, `ApplyRequested`,
`RejectRequested`, plus `CloseRequested`) and the chat panel's own messages bubble to the view,
and only the view edits (B1's host-side placement seam, and
B2's pin-checked apply, survive here untouched).

The blank-control rule, learned from the E investigation (development-notes 2026-12-05):
Textual's `Button` is a THREE-row box — tall border rows above and below a centred label —
and B1's below-dock placed those boxes in a `height: 1` row: whether the label ever painted
was layout luck, and the owner's screenshot caught the unlabeled-highlight case. Here:
the button row owns its full three rows, the width has a FLOOR (`REGION_MIN_COLS`: every label
fits with room to spare: two 16-column buttons plus a margin is 33 ≤ 38 usable at the floor,
and a wider dock only makes more room), and nothing in the region paints a control whose label
cannot fit — a control that cannot show its name is `display: none`, never a blank.
`tests/test_ai_region.py` sweeps the whole supported width range and pins exactly that sentence,
at the floor AND at the wide rungs AI-4's proportional growth makes reachable.

Display honesty is the `ai_chat.py` discipline restated: model text enters as `Text` (no
markup parsing), controls are stripped per line, and a TAB survives in the diff because a
code review that silently eats indentation describes bytes the apply will not write.
AI-2 added the third face of the same rule: a paste taller than the composer is NAMED on
the status line instead of being silently cut (the `Input` it replaced kept only the first
line — the owner's finding), and the inline door's identity rides its head Static ("AI
inline edit · f5 closes"), which already named itself — no duplicate frame title here.

Keys (AI-2): the composer carries the ruled send chord (`ctrl+g`, non-priority, composer-
only); the region's `a`/`r`/`esc` priority bindings are EXACTLY as chunk E/F shipped them.
The chat answer's scroll door (`ctrl+l`) lives on `AiChatPanel`, not here — and the answer
area's printable shield is deliberately scoped to it: the same filter applied to the diff
would strip `a`/`r` from this table while the diff holds the keyboard (owner ruling,
docs/ai-integration.md §0k).
"""

from __future__ import annotations

import difflib
from typing import Optional
from unicodedata import category

from rich.text import Text
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Static

from nhsd.util.i18n import _
from nhsd.util.text import fit, strip_control
from nhsd.widgets.ai_composer import AiComposer

#: The region's dock width FLOOR, in columns — the minimum, not the width (AI-4). Derived from
#: the controls it must always display whole, not from taste: two `Button`s (min-width 16 each)
#: plus the row margin is 33 columns, plus the container's `padding: 0 1` = 35 — rounded up to
#: 40 so the unified diff's `+`/`-` lines and the instruction placeholder read like text, not a
#: ransom note. The dock now wears `width: 35%` beside this `min-width`, so a window wider than
#: the floor gets a wider dock (§0n); the blank-control rule rides the FLOOR, which is why the
#: number itself did not move. The literal in the CSS and this constant are pinned equal by
#: `tests/test_ai_region.py` (the `_WM_MIN_COLS` house pattern for CSS↔constant drift).
#: The opening FLOOR lives on the view (width budget + height budget, `apps/editor/view.py`).
REGION_MIN_COLS = 40

#: Rows the inline body needs at minimum (title 1 + instruction 4 + status 1 + diff ≥3 +
#: the button row's FULL 3 + margins 1 = 13) — the number the view checks before opening
#: inline mode, so the three-row button box never lands in a row that clips its label.
#: AI-2 retarget (named, strength kept): 12 → 13 as the single-line `Input` (3 rows) became
#: the 2-content-row `AiComposer` (4 rows TOTAL — Textual is border-box, the `border: tall`
#: rows live inside the declared height, verified by row-dump on 8.2.8; owner ruling
#: 2026-12-19). The resulting view floor (`AI_REGION_MIN_ROWS` = 13 + 2 + `MENUBAR_ROWS`
#: = 16) EQUALS the editor's default 76×19 window's content rows exactly — zero slack, and
#: `tests/test_ai_region.py::RegionFloorsTest` PINS that equality (owner ruling: the next
#: added row fails a test, not first-use docking on a default window).
REGION_INLINE_MIN_ROWS = 13

#: The three inline decisions the region answers to. `esc`/toggle-close is the VIEW's door
#: (same keys that opened the region); the region only ever asks.
MODE_CHAT = "chat"
MODE_INLINE = "inline"

#: Diff rows ever painted in-region; beyond it the tail is counted and named, never dropped
#: (chunk B2's rule, unchanged: the honest `truncated=True` pattern).
DIFF_VIEW_ROWS = 200


def _safe_line(text: str) -> str:
    """One display-safe diff line: C0/C1 controls dropped, TAB kept, nothing else rewritten.

    `strip_control` drops tab (it is Cc) — right for prose, wrong for a code diff where the
    indentation on screen must match the indentation that will be applied (B2's divergence,
    carried across with the diff renderer).
    """
    return "".join(
        char if (category(char)[0] != "C" or char == "\t") else "" for char in text
    )


class AiRegion(Vertical):
    """The right dock: chat body (the existing `AiChatPanel`), inline body, one at a time."""

    class InlineSent(Message):
        """The send chord in the instruction composer with a non-blank ask (AI-2: the
        whole multi-line buffer, stripped as B2 ruled, Enter now being a newline).
        The view captures + requests."""

        def __init__(self, instruction: str) -> None:
            super().__init__()
            self.instruction = instruction

    class ApplyRequested(Message):
        """`Apply` (button or `a` key while the region holds the keyboard)."""

    class RejectRequested(Message):
        """`Reject` (button or `r` key)."""

    class CloseRequested(Message):
        """`esc` while the region holds the keyboard — the view closes the dock."""

    DEFAULT_CSS = """
    AiRegion {
        width: 35%;        /* AI-4: proportional — the dock grows with the window */
        min-width: 40;     /* == REGION_MIN_COLS, pinned by test (the floor is the blank-control rule's basis) */
        height: 1fr;
        padding: 0 1;
        background: $surface;
    }
    AiRegion > #region-chat, AiRegion > #region-inline {
        width: 1fr;
        height: 1fr;
    }
    /* the chat body fills the column, not the old seven rows below the text;
       the panel's own rule says 13 (AI-2) — this override is what restates it for the dock. */
    AiRegion > #region-chat > AiChatPanel {
        height: 1fr;
    }
    AiRegion > #region-inline > #region-inline-head {
        width: 1fr;
        height: 1;
    }
    AiRegion > #region-inline > #region-ask {
        width: 1fr;
    }
    AiRegion > #region-inline > #region-status {
        width: 1fr;
        height: 1;
    }
    AiRegion > #region-inline > #region-diff {
        width: 1fr;
        height: 1fr;
    }
    /* the button row owns THREE rows — the full Button box (tall borders + centred label).
       This is the blank-control fix: a button may never be clipped to its border row. */
    AiRegion > #region-inline > #region-buttons {
        width: 1fr;
        height: 3;
    }
    AiRegion > #region-inline > #region-buttons > Button {
        margin-right: 1;
    }
    """

    def __init__(self, chat_panel) -> None:
        """`chat_panel` is the host's existing `AiChatPanel` instance — relocated, not re-made:
        its messages, busy latch, response pane and Insert seam are exactly the B1 contract."""
        super().__init__()
        self._panel = chat_panel
        self._mode: Optional[str] = None
        self._proposal = False
        self._busy_inline = False
        self._status_is_busy = False
        # AI-4: the one-line notes are kept UNCLIPPED here and clipped to the widget's real box
        # at paint time, so a resize re-clips them instead of freezing the old 38-column cut.
        self._status_line = ""
        self._head_line = self._head_text()

    # -- structure ------------------------------------------------------------------------

    def compose(self):
        yield Vertical(self._panel, id="region-chat")
        yield Vertical(
            Static(self._head_text(), id="region-inline-head"),
            AiComposer(id="region-ask", label=_("Describe the change…"),
                       key_hint=_("ctrl+g sends")),
            Static("", id="region-status"),
            VerticalScroll(Static("", id="region-diff-lines"), id="region-diff"),
            Horizontal(
                # Phase F (owner ruling): Apply is the region's PRIMARY decision — the same
                # `primary` variant chat's `Insert` wears, so the two "put the model's text
                # into the buffer" doors read alike. Reject stays `default`, exactly as the
                # panel's `Clear` does: a variant per DECISION class, never a bespoke colour.
                Button(_("Apply"), id="region-apply", variant="primary", disabled=True),
                Button(_("Reject"), id="region-reject", variant="default", disabled=True),
                id="region-buttons",
            ),
            id="region-inline",
        )

    def on_mount(self) -> None:
        # Both bodies start hidden; the view's toggle is the only way in (§1: one door).
        self.query_one("#region-chat", Vertical).display = False
        inline = self.query_one("#region-inline", Vertical)
        inline.display = False

    # -- the mode door (presentation only; the view owns requests and edits) ---------------

    @property
    def mode(self) -> Optional[str]:
        return self._mode

    @property
    def busy(self) -> bool:
        return self._busy_inline

    def show_mode(self, mode: str) -> None:
        """Switch the visible body. The other body keeps its state (chat answers survive a
        mode switch — B1's panel is unchanged; the view owns cancelling the other's WORKER)."""
        self.query_one("#region-chat", Vertical).display = mode == MODE_CHAT
        self.query_one("#region-inline", Vertical).display = mode == MODE_INLINE
        self._mode = mode
        # P4 rule: focusing a widget that just became visible works on the NEXT turn — the
        # layout lands before any key arrives, the same posture the filter-box record set.
        self.call_later(self._focus_active)

    def hide(self) -> None:
        self._mode = None
        self._proposal = False
        self.query_one("#region-chat", Vertical).display = False
        self.query_one("#region-inline", Vertical).display = False

    def _focus_active(self) -> None:
        if self._mode == MODE_CHAT:
            prompt = self._panel.query_one_optional("#ai-prompt", AiComposer)
            if prompt is not None:
                prompt.focus()
        elif self._mode == MODE_INLINE:
            ask = self.query_one_optional("#region-ask", AiComposer)
            if ask is not None:
                ask.focus()

    def _head_text(self) -> str:
        return "[b]" + _("AI inline edit") + "[/b]  [dim]" + _("f5 closes") + "[/dim]"

    # -- the inline surface ------------------------------------------------------------------

    def set_busy(self, busy: bool) -> None:
        """The thinking line. While busy a second send asks nothing (the region is mute and
        the view latches the request — one in-flight edit per window, unchanged from B2;
        AI-2: the chord is `ctrl+g`, `Enter` is a newline)."""
        self._busy_inline = busy
        if busy:
            self.set_status(_("thinking…"))
        elif self._status_is_busy:
            self.set_status("")

    def set_status(self, message: str) -> None:
        """One status line: thinking / why-it-failed / what-was-decided. Folded and clipped
        to one line by construction (§9's one-line note discipline, same shape as the panel)."""
        text = " ".join(message.split())
        self._status_is_busy = text in (_("thinking…"), "thinking…")
        self._status_line = strip_control(text)
        self._paint_status()

    def _paint_status(self) -> None:
        """Paint the stored status line clipped to the box it is painted in (AI-4)."""
        line = self.query_one_optional("#region-status", Static)
        if line is None:
            return
        line.update(Text(fit(self._status_line, self._line_cols(line))
                         if self._status_line else "", style="dim"))

    def _paint_head(self) -> None:
        """Paint the mode head clipped to the box it is painted in (AI-4, same rule as the
        status line: one line, folded, clipped — never wrapped, never grown)."""
        head = self.query_one_optional("#region-inline-head", Static)
        if head is None:
            return
        source = self._head_line
        text = source.copy() if isinstance(source, Text) else Text.from_markup(source)
        # Rich's `Text.truncate` is in-place (it returns None) and cuts by DISPLAY CELLS.
        text.truncate(self._line_cols(head), overflow="ellipsis")
        head.update(text)

    def _line_cols(self, line: Static) -> int:
        """Columns a one-line note may paint: the widget's own usable width, read at paint time.

        AI-4 replaced the literal 38 here. 38 was "40 minus `padding: 0 1`" — true only while
        the dock was fixed at 40 columns; with the dock at 55–83 the same literal would clip a
        line the box has room for. Before the first layout there is no box to read, and the
        floor's usable width (`REGION_MIN_COLS - 2`) is the honest answer; `on_resize` refines it.
        """
        width = line.content_region.width
        return width if width > 0 else REGION_MIN_COLS - 2

    def on_resize(self, event) -> None:
        # AI-4: the clip follows the box, so a wider dock re-paints the two one-line notes at
        # their new width instead of keeping a cut made when the dock was narrow. (Every widget's
        # region is updated by `Screen._refresh_layout` before any of these messages is handled,
        # so `content_region` here is the NEW width. The `widgets/menubar.py:422` precedent for
        # the handler shape: re-paint, never re-layout, no super() call — `Widget` has none.)
        self._paint_status()
        self._paint_head()

    def show_proposal(self, start: tuple[int, int], end: tuple[int, int],
                      old_text: str, new_text: str, instruction: str) -> None:
        """Render the pending diff and arm Apply/Reject. This is the ONLY path to an apply —
        extraction feeds the region, the region feeds the view, the user feeds both."""
        self._proposal = True
        first, last = start[0] + 1, end[0] + 1
        span = f"{first}" if first == last else f"{first}–{last}"
        # AI-4: the caption is short ON PURPOSE still (a clipped caption is the very defect this
        # region exists to prevent), but the clip now follows the box: `show_proposal` stores the
        # line and `_paint_head` cuts it at the region's real usable width, which is 38 columns
        # at the floor and wider on a wider dock. Every line here is whole or absent.
        self._head_line = Text(_("AI review · lines {span}").format(span=span))
        self._paint_head()
        self.set_status(_("a apply · r reject · esc close"))
        diff = self.query_one_optional("#region-diff-lines", Static)
        if diff is not None:
            diff.update(self._diff_body(old_text, new_text))
        for button_id in ("#region-apply", "#region-reject"):
            button = self.query_one_optional(button_id, Button)
            if button is not None:
                button.disabled = False
        # the keyboard moves to the diff so a/r are live (a focused composer would eat them —
        # typing a NEW instruction means clicking back to the field, deliberately; AI-2
        # wording fix on the same measured fact BM2 chased down: `tab` is the desktop's
        # window cycle, never an in-panel door — the chat door for that is `ctrl+l`).
        # AI-2: this focus move is EXACTLY as E shipped it; the answer-area printable shield
        # is deliberately NOT applied here, because it would strip a/r from this screen chain.
        scroll = self.query_one_optional("#region-diff", VerticalScroll)
        if scroll is not None:
            scroll.focus()

    def clear_proposal(self) -> None:
        self._proposal = False
        self._head_line = self._head_text()
        self._paint_head()
        diff = self.query_one_optional("#region-diff-lines", Static)
        if diff is not None:
            diff.update("")
        for button_id in ("#region-apply", "#region-reject"):
            button = self.query_one_optional(button_id, Button)
            if button is not None:
                button.disabled = True

    def take_instruction(self) -> str:
        ask = self.query_one("#region-ask", AiComposer)
        value = ask.text
        ask.clear_text()
        return value

    def _diff_body(self, old_text: str, new_text: str) -> Text:
        """`difflib.unified_diff` styled by line shape — chunk B2's renderer, relocated whole
        (record: docs/ai-integration.md §0g). No markup strings near model output."""
        body = Text()
        diff = difflib.unified_diff(
            old_text.split("\n"), new_text.split("\n"),
            fromfile=_("current"), tofile=_("proposed"), lineterm="", n=2,
        )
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
            body.append(_("… {count} more diff lines not shown").format(count=dropped) + "\n",
                        style="dim italic")
        if painted == 0:
            body.append(_("the proposal is identical to the text on screen"), style="dim italic")
        return body

    # -- keys and buttons --------------------------------------------------------------------

    # priority, the dialog family's answer: while the region (or any child) holds the
    # keyboard, a/r/esc are the REGION's. A focused composer (`TextArea` since AI-2) consumes
    # its own printables first (8.2.8 removes consumed keys from every map in the chain — the
    # P2 rule), so typing an instruction containing 'a' writes a letter, exactly like every
    # other field here. `escape` carries no printable and is in `TextArea`'s table not at all
    # (measured 8.2.8), so the close door still lands from inside the composer — pinned in
    # tests/test_ai_region.py next to the f5/f9/f12 bubble pins.
    BINDINGS = [
        Binding("a", "region_decide('apply')", _("Apply"), priority=True, show=False),
        Binding("r", "region_decide('reject')", _("Reject"), priority=True, show=False),
        Binding("escape", "region_close", _("Close"), priority=True, show=False),
    ]

    def action_region_decide(self, decision: str) -> None:
        if not self._proposal:
            return  # no pending proposal: the keys are inert, never a silent nothing
        if decision == "apply":
            self.post_message(self.ApplyRequested())
        else:
            self.post_message(self.RejectRequested())

    def action_region_close(self) -> None:
        self.post_message(self.CloseRequested())

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "region-apply" and self._proposal:
            self.post_message(self.ApplyRequested())
        elif event.button.id == "region-reject" and self._proposal:
            self.post_message(self.RejectRequested())

    def on_ai_composer_send_requested(self, event: AiComposer.SendRequested) -> None:
        # The ruled chord (`ctrl+g`), landed on the inline composer. The chat panel stops
        # its composer's events before they reach here; the identity guard is the belt (E's
        # posture: this door answers `region-ask` and nothing else).
        if event.composer is not self.query_one_optional("#region-ask", AiComposer):
            return
        value = event.composer.text
        if self._busy_inline:
            return  # blank asks and second sends while thinking are ignored (the panel rule)
        if not value.strip():
            return
        instruction = value.strip()
        event.composer.clear_text()  # the ask is in flight; the field is ready for the next one
        # The latch is set HERE, synchronously, not by the view's handler: two rapid sends
        # are dispatched on this pump in order, and the second must be blocked before the
        # view has even seen the first (the view clears it on every outcome, or on decline).
        self._busy_inline = True
        self.post_message(self.InlineSent(instruction))

    def on_ai_composer_pasted(self, event: AiComposer.Pasted) -> None:
        if event.composer is not self.query_one_optional("#region-ask", AiComposer):
            return
        if self._busy_inline:
            return  # the thinking line is the ask's state; the paste fact stays in the buffer
        self.set_status(_("pasted {lines} lines · ctrl+g sends all").format(lines=event.lines))

    @property
    def proposal_pending(self) -> bool:
        return self._proposal


__all__ = ["DIFF_VIEW_ROWS", "MODE_CHAT", "MODE_INLINE", "REGION_INLINE_MIN_ROWS",
           "REGION_MIN_COLS", "AiRegion"]
