"""BashRC Manager dialog family: the review modal, the Overwrite door, the refusal sentences.

BM2 (2026-12-14) split these out of `view.py` (§2's three-file cap, the review modal and the
refusal vocabulary being one coherent piece: everything the user CONFIRMS against). `view.py`
re-exports every name, so the BM1 test import path stays a door, not a break.

The dialog-family rules the repo already ships govern these screens: `ModalScreen` with
PRIORITY bindings collected from the class `BINDINGS` (8.2.8's shape — the `ChoiceScreen`
lesson in `widgets/dialog.py`), one dismissal answer type, and no action executed inside the
screen: the screen only ANSWERS, the view runs the pipeline. Nothing here can write a file.

The Overwrite screen is BM2 ruling D made visible: the BM1 edited-block refusal gains exactly
one extra door — `o` — which authorises ONE action, never a mode. It carries no memory: the
view re-asks on every refusal, and the door structurally cannot reach a hand-authored or
foreign block (the service re-checks `authored` on every force path; the view never learns to
skip the question).
"""

from __future__ import annotations

from typing import Sequence

from rich.markup import escape
from rich.text import Text
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from nhsd.services import bashrc
from nhsd.util.i18n import _
from nhsd.util.text import strip_control

#: The inline modal's line ceiling (both screens): past this the note says how much was cut,
#: the `Details` scroll remains whole. Kept at BM1's value so the existing pins still read.
SOURCE_INLINE_LINES = 400


def _safe(text: str) -> str:
    """Control-free display text (§9: a pasted ANSI sequence in the user's file is data)."""
    return strip_control(text)


def _word(text: str) -> str:
    """Markup-escaped AND control-free display word (§9: files are data, never markup)."""
    return escape(_safe(text))


# -- user-facing text for every refusal path (the service answers in tokens; sentences live here) --

REFUSAL_UNKNOWN_PRESET = _("Unknown preset — nothing was changed.")
REFUSAL_CHANGED = _("The file changed on disk — reload and try again. Nothing was changed.")
REFUSAL_EDITED = _(
    "The nhsd block was edited by hand, so nhsd refuses to overwrite your lines. "
    "Delete the two marker lines yourself to hand it back, restore a backup, or choose "
    "Overwrite to let nhsd replace the block through the full check. Nothing was changed."
)
REFUSAL_HAND_AUTHORED = _(
    "A MANAGED block in this file was not written by nhsd (its header has no nhsd hash), "
    "so nhsd will not touch it. Nothing was changed."
)
REFUSAL_BLOCKED = _(
    "Marker blocks in this file are malformed, so nhsd will not write until you resolve "
    "them by hand. Nothing was changed."
)
REFUSAL_NOT_UTF8 = _(
    "The file is not valid UTF-8 — nhsd will not rewrite a file it cannot read exactly. "
    "Nothing was changed."
)
REFUSAL_BINARY = _(
    "The file contains NUL bytes, which bash cannot read as a script — nhsd will not "
    "write it. Nothing was changed."
)
REFUSAL_TOO_LARGE = _("The file is over 256 KiB — too large to manage safely. Nothing was changed.")
REFUSAL_UNREADABLE = _("The file could not be read (permissions?) — nothing was changed.")
REFUSAL_BACKUP = _(
    "The backup copy could not be written, so nhsd did not write the file. Nothing was changed."
)
REFUSAL_WRITE = _("The write failed — your file is unchanged.")
REFUSAL_ABSENT = _("There is no nhsd block in this file — nothing to remove.")
# BM2's new refusals, same discipline: each names itself and ends in "nothing was changed"
# where it is true (these all fire BEFORE any write, so it is).
REFUSAL_BAD_RANGE = _("Select lines in the source view first — nothing was changed.")
REFUSAL_INSIDE_MANAGED = _(
    "The nhsd block edits through its own doors (pick a preset, apply, or remove). Select "
    "your own lines instead. Nothing was changed."
)
REFUSAL_FOREIGN = _(
    "Those lines sit inside a foreign NHSD marker block (a TAKEOVER or NHSD-* region), which "
    "this version never edits — resolve it by hand. Nothing was changed."
)
REFUSAL_UNSAFE_TEMPLATE = _(
    "The prompt template was refused (it carries a shape nhsd never writes: $(), a backtick "
    "or an apostrophe). Nothing was changed."
)
REFUSAL_NO_SOURCE = _(
    "The source view is folded away at this window size — widen the window, or the lines "
    "cannot be selected. Nothing was changed."
)

#: Service reason token → the sentence the user gets. Every refusal ends in the same clause on
#: purpose: "nothing was changed" is the promise this whole feature is built on (BM1, kept by
#: BM2 unchanged for the new paths too — all of them gate BEFORE any write).
_REFUSALS = {
    bashrc.REASON_UNKNOWN_PRESET: REFUSAL_UNKNOWN_PRESET,
    bashrc.REASON_CHANGED: REFUSAL_CHANGED,
    bashrc.REASON_EDITED: REFUSAL_EDITED,
    bashrc.REASON_HAND_AUTHORED: REFUSAL_HAND_AUTHORED,
    bashrc.REASON_BLOCKED_FILE: REFUSAL_BLOCKED,
    bashrc.REASON_NOT_UTF8: REFUSAL_NOT_UTF8,
    bashrc.REASON_BINARY: REFUSAL_BINARY,
    bashrc.REASON_TOO_LARGE: REFUSAL_TOO_LARGE,
    bashrc.REASON_UNREADABLE: REFUSAL_UNREADABLE,
    bashrc.REASON_BACKUP_FAILED: REFUSAL_BACKUP,
    bashrc.REASON_WRITE_FAILED: REFUSAL_WRITE,
    bashrc.REASON_ABSENT: REFUSAL_ABSENT,
    bashrc.REASON_BAD_RANGE: REFUSAL_BAD_RANGE,
    bashrc.REASON_INSIDE_MANAGED: REFUSAL_INSIDE_MANAGED,
    bashrc.REASON_FOREIGN_BLOCK: REFUSAL_FOREIGN,
    bashrc.REASON_UNSAFE_TEMPLATE: REFUSAL_UNSAFE_TEMPLATE,
}

#: The block-state vocabulary for the status line: present / absent / edited-by-user /
#: hand-authored / ambiguous, plus the file-level malformed tail.
STATUS_LABELS = {
    "absent": _("block: absent"),
    "intact": _("block: present (managed by nhsd)"),
    "edited": _("block: EDITED BY USER — nhsd will not overwrite it"),
    "hand-authored": _("block: markers not written by nhsd — left untouched"),
    "ambiguous": _("block: duplicate id — nhsd owns neither"),
}


class ScrollReviewScreen(ModalScreen[bool]):
    """The explicit-apply door: the unified diff, the check result, y/enter or n/esc.

    One class answers apply, remove, restore, comment, uncomment and insert because all of
    them are the same act: candidate text that already passed `bash -n`, shown verbatim
    against the current file. BM2 ruling C makes this modal the single diff-confirm gate for
    the USER-line doors too — never skipped in either direction — and `warning_lines` is how
    the dangerous ones speak: the uncomment warning (re-activating commands) and the
    last-wins warning (a later PS1 below an insertion) each arrive as an explicit extra line
    the user must see before `y` means anything. `confirm=False` turns the screen into a
    read-only viewer (the `Details` door) whose only answer is close — the folded source
    pane's replacement. Diff lines carry the user's own file text, so every line is
    control-stripped and markup-escaped before it reaches the screen (§9).
    """

    DEFAULT_CSS = """
    ScrollReviewScreen {
        align: center middle;
    }
    ScrollReviewScreen > #review-box {
        width: 90%;
        max-width: 100;
        min-width: 40;
        height: 80%;
        padding: 0 1;
        border: round $warning;
        background: $surface;
    }
    ScrollReviewScreen > #review-box > #review-body {
        height: 1fr;
    }
    """

    # 8.2.8 collects bindings from the CLASS __dict__ (the ChoiceScreen lesson, widgets/dialog.py):
    # priority so the dialog answers its keys, not whatever window it rides above.
    BINDINGS = [
        Binding("y", "review_yes", _("Apply"), priority=True),
        Binding("enter", "review_yes", _("Apply"), priority=True),
        Binding("n", "review_no", _("Cancel"), priority=True),
        Binding("escape", "review_no", _("Cancel"), priority=True),
    ]

    def __init__(self, headline: Text, note: str, lines: Sequence[str], *,
                 confirm: bool = True, warning_lines: Sequence[str] = ()) -> None:
        super().__init__()
        self._headline = headline
        self._note = note
        self._confirm = confirm
        self._warnings = [_safe(line) for line in warning_lines]
        body = Text()
        for line in lines[: SOURCE_INLINE_LINES * 2]:  # modal ceiling; the note states the cut
            colour = "green" if line.startswith("+") else "red" if line.startswith("-") else ""
            body.append(_safe(line) + "\n", style=colour)
        self._body = body

    def compose(self):
        hint = _("y/enter apply · n/esc cancel") if self._confirm else _("esc closes")
        rows: list = [Static(self._headline), Static(Text(_word(self._note), style="dim"))]
        for warning in self._warnings:
            rows.append(Static(Text("⚠ " + warning, style="bold yellow")))
        rows.append(VerticalScroll(Static(self._body), id="review-body"))
        rows.append(Static(Text(hint, style="dim"), id="review-hint"))
        yield Vertical(*rows, id="review-box")

    def action_review_yes(self) -> None:
        if self._confirm:
            self.dismiss(True)

    def action_review_no(self) -> None:
        self.dismiss(False)


class OverwriteScreen(ModalScreen[str]):
    """BM2 ruling D: the edited-block refusal's one extra door — `o` overwrites THIS action.

    Three posture points the tests pin: the warning sentence states what is about to die
    (the hand edits INSIDE the block), the answer is returned as data ("overwrite" / "" for
    cancel) and is never stored anywhere, and the keys are the dialog family's shape
    (priority, class BINDINGS, o/n/esc — no digits, no alt, classic wire safe). Choosing
    `o` only UNLOCKS the next planning call with force=True; the full pipeline (bash -n,
    diff confirm with the real candidate, re-check, backup, atomic swap) still runs, and
    declining the diff afterwards still writes nothing.
    """

    DEFAULT_CSS = """
    OverwriteScreen {
        align: center middle;
    }
    OverwriteScreen > #overwrite-box {
        width: 90%;
        max-width: 80;
        min-width: 40;
        height: auto;
        max-height: 90%;
        padding: 0 1;
        border: round $error;
        background: $surface;
    }
    """

    BINDINGS = [
        Binding("o", "overwrite", _("Overwrite"), priority=True),
        Binding("n", "cancel", _("Cancel"), priority=True),
        Binding("escape", "cancel", _("Cancel"), priority=True),
    ]

    def __init__(self, warning_sentence: str) -> None:
        super().__init__()
        # BM2 i18n discipline: the CALLER hands one whole-sentence warning for its direction
        # (apply/remove/insert each own a literal) — this screen composes no translated
        # fragments into slots, the exact rule WholeSentenceGuard keeps (P23).
        self._warning = warning_sentence

    def compose(self):
        # BM1's lesson re-applied: containers take WIDGETS, never raw Text — wrap each line.
        headline = Static(Text.from_markup(
            "[b]" + _word(_("Overwrite the edited nhsd block?")) + "[/b]"))
        warning = Static(Text(_word(self._warning), style="bold yellow"))
        rest = Static(Text(
            _word(_("nhsd will still back up, run bash -n, and show you the diff first. "
                    "This answer applies to this one action only.")),
            style="dim",
        ))
        hint = Static(Text(_word(_("o overwrite · n/esc cancel")), style="dim"))
        yield Vertical(headline, warning, rest, hint, id="overwrite-box")

    def action_overwrite(self) -> None:
        self.dismiss("overwrite")

    def action_cancel(self) -> None:
        self.dismiss("")
