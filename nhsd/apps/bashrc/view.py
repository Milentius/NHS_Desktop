"""The BashRC Manager window (BM4): managed sections, the pending-changes pane, and every door.

Every decision the UI can make is the service's (`nhsd/services/bashrc.py` — grammar, parse,
plan, preview, backup, atomic write); this module composes it and owns the widget tree, the
confirmation doors, and the `bash -n` gate. The gate is the spellcheck pattern carried over
verbatim in spirit — `LauncherService` (the desktop's only process parent, §5) runs
`bash -n <temp>` on the CANDIDATE copy, the child is one-shot and timeout-bounded, cancelled
workers leave no child and no temp file, and a bash that is missing or refuses turns into a
REFUSED write with the child's verbatim stderr — degrade, never brick (§6). Nothing here ever
executes the user's file; the preview is pure-Python token substitution (§9: no eval, no exec).

The safety pipeline, in the order the user sees it, is IDENTICAL for every write direction —
preset apply, block removal, restore: plan (in memory, off-loop) → `bash -n` on the candidate →
unified diff → explicit confirm (`y`/`enter`; the diff-confirm is NEVER skipped) → re-check
on-disk snapshot → timestamped backup → atomic swap. Any refusal names itself and leaves the
file byte-unchanged. Apply stays an explicit step by owner ruling (2026-12-30): nothing is
written live, nothing autosaves, and the preview-before-write pipeline IS the product. The
Overwrite door (BM2 ruling D) still answers one refusal one action at a time — never automatic,
never remembered — and then re-plans with `force=True`, which the service still gates on
`authored`.

Layout (BM4, owner mockup 2026-12-30): title bar (the WM's), then an app-local menu bar row
(`widgets/menubar.py`, the editor's shared widget — File/Edit/View, every entry an existing
action with its chord DERIVED from this class's `BINDINGS`, mouse and f12 both open it), then
TWO COLUMNS — the controls left, the PENDING CHANGES pane right — then a full-width Output
preview row and the derived hint strip. BM4 deleted the read-only source `TextArea` and the
bottom presets/builder band with it: the file is readable through `Details` (the whole-file
viewer, now the only in-app one) and through `Editor` (the hand-editing door, future-
improvements item 1.4, delivered here). The right column shows what APPLY WOULD WRITE — the
live unified diff built from the same planner the confirm modal reads, plus one plain sentence
per managed section — and an empty state that teaches the flow instead of showing a square.
The app imports no other app (§2, pinned by `test_architecture.py`): the door to the Editor
goes through `DesktopContext.open_with`, addressed by a REGISTRY ID taken from
`open_path_targets()`, never by naming another app.

Row budget (honest, computed — `layout_budget`; the floor is the WINDOW's 80×20 = content
78×17 after the WM's CHROME_COLS=2 / CHROME_ROWS=3): menu bar 1 + status 2 + columns + output 2
+ hints 2 = 7 fixed rows, so the columns get 11 rows at the floor and 18 at the default (92×28) —
measured at the default (92×28) every control (six action buttons, Update, the presets list, the
builder and the changes pane) is on screen at once. At the FLOOR the column shows the presets
frame and both button rows whole and the Builder frame's title row at the edge, with `Update` and
the folded `Sections`/`Backups` frames one to three rows below — reached by the column's own scroll
(max_scroll_y 10, bar shown; measured 2026-12-31 after BM4-FIX). BM4 §6 claimed `Update` was whole
at the floor; that was true only of a bare mount at the non-ANSI tier, where the frames cost no
rule row, and BM4-FIX's own gap moved it below the edge — the claim is corrected here rather than
kept as a comfortable number.
BM2's budget reserved 14 rows and left the columns 4, which is why the widen banner existed;
with the source pane and the bottom band gone there is room again, and the ladder got SHORTER:
two rungs (`compact` shrinks the output echo, `tiny` below the floor adds the widen banner and
folds the hint strip) where BM2 had three. The `narrow` rung is deleted, not repurposed — its
only job was folding the source pane, and the pane is gone. Nothing is ever clipped: at the floor
the column either shows a group whole or scrolls to it (pinned by
`test_the_controls_column_fits_or_reports_its_overflow`), the groups are collapsible `Section`
frames inside a `VerticalScroll`, and what will not fit is scrolled or folded by the user, never
cut mid-label. Below the floor the window opens ANYWAY with the honest banner (ruling A): never a
refusal, never a silent clip, every action keeps its key.

Keys are app-local and still PRIORITY. BM2 made them priority because the source `TextArea`
owned `f7`, `ctrl+d` and `ctrl+y`; that widget is gone, so the situation was MEASURED again
rather than assumed (2026-12-30, this box's Textual 8.2.8): of the six doors that survive, none
is bound by anything mounted in this window — `Button`, `Checkbox`, `Switch`, `Select`,
`OptionList`, `Static`, `Vertical`/`Horizontal`/`VerticalScroll`, `Collapsible`/`CollapsibleTitle`,
`Screen`, `MenuBar`/`MenuSheet`/`MenuRow`/`MenuChip`/`MenuOverlay`, `NhsdApp` and `WorkspaceScreen`
were each read off their own `BINDINGS` (the inventory `tests/test_bashrcview.py` re-runs). So
priority is no longer a WORKAROUND here; it is kept as the door-answer guarantee — a window whose
keys work from any focus cannot lose them to the next focusable child it gains — and the pin that
asserts it stays exactly as strong. THE F-KEY MODEL, stated plainly because BM1's docstring once
blurred it: **every f-key binding in nhsd is APP-LOCAL — the shell layer (`shell/actions.py`,
`shell/workspace.py`, `NhsdApp.BINDINGS`) binds NO function keys at all** (measured again
2026-12-14: the global table is ctrl/symbol chords only). f2-f6/f8-f10/f12 appear in the
EDITOR/IDE/SETTINGS windows' own `BINDINGS`; Textual resolves a key only by walking the
FOCUSED widget's ancestors + screen + app (`screen.py:_binding_chain`), so two windows may bind
the same key and neither can shadow the other. `f12` therefore repeats the EDITOR'S door
affordance in this window — same key, same meaning ("this window's menu bar"), disjoint trees,
no collision. BM4 deletes three chords with the three doors the owner retired (`ctrl+g`
Comment/Uncomment, `ctrl+f`/`ctrl+o` Insert before/after — owner ruling Q1, 2026-12-30: *"let
them die, they are not needed, this is what the open in editor is for"*); BM1's four keys and
BM2's `f12` and BM3's `ctrl+s` stay. No alt door anywhere (§7's SSH rule), and the Help app's
"This window" tab reads THIS table, so the strip, the menu and the help cannot drift.

Mouse honesty (ruling E): there is no Control Panel mouse toggle (verified 2026-12-14 — the
only mouse facts the box can state are (1) the driver requests mouse reporting unconditionally
and (2) what the terminal's own terminfo claims, the `kmous` read `apps/about` performs).
`mouse_note` repeats that terminfo read locally (the no-app-imports guard forbids reaching
into `about`) and states it in the status note line: when terminfo has no mouse entry the UI
says mouse support is off and points at the accelerators; when it does, it says the emulator
may still not forward clicks. BM4 adds no drag gesture and no selection-dependent door: buttons
and keys only (owner ruling 2026-12-30), and the fold of every `Section` frame is a click on its
own title row or `enter` while it holds focus.

Persistence (BM3, owner rulings 2026-12-17): the builder's working set is no longer in-memory-only.
`config.bashrc.overrides` (settings.py's 15th section) is DECODED ONCE, at mount, through
`bashrc.override_state_from_str`; entries that will not decode strictly are dropped and named on the
status line. Nothing autosaves and nothing reloads live: the File menu's `Save presets...` (and
`ctrl+s`) is the only door from the working set to the file, it CONFIRMS first, then writes the whole
map through the Control Panel's own path (`settings.validate_pair` → live `Config` →
`ConfigService.save`, off-loop because the atomic path fsyncs). `Restore built-ins...` confirms and
saves the EMPTY map, which `overrides_of` omits entirely, so the section leaves the file. Reaching
the live config and the service uses the Editor's access route verbatim — `getattr(self._desktop,
"config"/"config_service", None)` — with no parallel mechanism, and there is deliberately NO
`config.changed` subscription (ruling BM3-d): a config edit made after this window opened takes
effect on the NEXT open. The Apply-to-`.bashrc` promise is UNTOUCHED by all of this — saving presets
writes `config.json` and never the user's login file, which still changes only through
Apply/Remove/Restore (pinned: a declined or completed save leaves the bytes and the backup dir alone,
and runs no `bash -n`). `ctrl+s` is safe on the classic wire because Textual's own LinuxDriver
clears IXON/IXOFF before it reads (`_patch_iflag`: "Don't capture Ctrl-S and Ctrl-Q"), which the
real-pty leg of `tests/test_bashrcview.py` proves with the raw byte 0x13.

The hint strip is DERIVED from `BashrcView.BINDINGS` (the same rule the post-P23 help table
runs on — no second hand-maintained key list); the menu sheet derives its chords from the
same table via the same `chord_display`, and `palette_actions()` hands the SAME rows to the
desktop palette (C3's context door, the editor's shape). Button rows are 1-tall with BM1a's
paint rule (`border: none !important`, `min-width: 0`, `padding: 0`): a 1-line box that keeps
its label. `tests/test_bashrcview.py` measures the ladder — and PAINTS each button — at the floor.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from rich.markup import escape
from rich.text import Text
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Checkbox, Collapsible, OptionList, Select, Static, Switch
from textual.widgets.option_list import Option
from unicodedata import category

from nhsd.apps.bashrc.editflow import (  # the dialog family lives next door (BM2 split)
    REFUSAL_ABSENT,
    REFUSAL_BACKUP,
    REFUSAL_BAD_RANGE,
    REFUSAL_BINARY,
    REFUSAL_BLOCKED,
    REFUSAL_CHANGED,
    REFUSAL_EDITED,
    REFUSAL_FOREIGN,
    REFUSAL_HAND_AUTHORED,
    REFUSAL_INSIDE_MANAGED,
    REFUSAL_NOT_UTF8,
    REFUSAL_TOO_LARGE,
    REFUSAL_UNREADABLE,
    REFUSAL_UNKNOWN_PRESET,
    REFUSAL_UNSAFE_TEMPLATE,
    REFUSAL_WRITE,
    SOURCE_INLINE_LINES,
    STATUS_LABELS,
    OverwriteScreen,
    ScrollReviewScreen,
    _REFUSALS,
)
from nhsd.services import bashrc
from nhsd.settings import validate_pair
from nhsd.shell import actions
from nhsd.util.i18n import _
from nhsd.util.text import fit, human_bytes, strip_control
from nhsd.widgets.dialog import ChoiceScreen, ConfirmScreen
from nhsd.widgets.menubar import (
    MENUBAR_ROWS,
    MenuBar,
    MenuOverlay,
    MenuRow,
    MenuSheet,
    chord_display,
)

LOG = logging.getLogger("nhsd.bashrc.view")

#: One-shot `bash -n` on a ≤256 KiB candidate is milliseconds; anything slower than this on an
#: SBC is a stalled child and gets killed (the spellcheck timeout rule, §8).
CHECK_TIMEOUT_SECONDS = 3.0

#: The layout floors, in WINDOW cells (owner ruling A: 80×20) and the content rows each part
#: of the tree costs — CHROME_COLS=2 / CHROME_ROWS=3 (`wm/geometry.py`) turn 80×20 into the
#: view's own 78×17. `layout_budget()` is the single honest source of these numbers; a test
#: pins it against the CSS.
MIN_WINDOW = (80, 20)
MIN_CONTENT = (MIN_WINDOW[0] - 2, MIN_WINDOW[1] - 3)

#: The builder colour dropdowns: the classic 16 plus an explicit `default` (no colour codes).
#: Select's option tuple is `(prompt, value)` — the VALUE is the name (the service maps name to
#: SGR code itself; the codes in bashrc.ANSI_16 are never option values here).
_COLOR_CHOICES: tuple[tuple[str, str], ...] = (("default", "default"),) + tuple(
    (name, name) for name, _code in bashrc.ANSI_16
)

#: The managed sections this window presents, in the order it shows them. BM4 has exactly one
#: (owner ruling Q3, 2026-12-30: user-defined sections are BM5, not this chunk); the LIST is a
#: tuple rather than a hard-coded id at each call site so BM5 adds a row instead of rewriting
#: the pane. The order is presentation order, and no control reorders it (owner ruling Q2:
#: there is no ordering concept in the file or the parser).
MANAGED_SECTIONS: tuple[str, ...] = (bashrc.PROMPT_BLOCK,)

#: The `Section` fold marks. The frame's state is a GLYPH, not a colour (§14: every state
#: carries a non-colour cue — a monochrome terminal reads ► and ▼ the same as a colour one).
FOLD_CLOSED = "►"
FOLD_OPEN = "▼"

#: The changes column's CSS `min-width`, stated as a constant and pinned equal to the literal in
#: `DEFAULT_CSS` by `tests/test_bashrcview.py` (the house `_WM_MIN_COLS` pattern for CSS↔constant
#: drift). 18 beside the controls column's 20 is 38, which still fits the deepest rung
#: `tests/test_bashrcview.py` mounts (40 columns) — BM2 needed a `narrow` rung to keep its two
#: columns from pushing each other off-screen, and BM4 does not because the pair now fits.
#: It is also the pre-layout answer for the line clip: before the first layout the widget has no
#: box to measure, and the honest fallback is the floor's usable width, not an invented count
#: (AI-4's rule, docs/ai-integration.md §0n — the clip is the BOX's width whenever there is one).
CHANGES_MIN_COLS = 18

#: Diff rows ever painted in the changes pane. Beyond the cap the tail is COUNTED AND NAMED,
#: never dropped silently — `widgets/ai_region.py`'s `DIFF_VIEW_ROWS` discipline, carried across
#: with the renderer (docs/ai-integration.md §0n). A plan changes one block, so a real diff is
#: ~15 lines; the cap exists for the pathological file, not the ordinary one.
CHANGES_DIFF_ROWS = 200

#: The changes pane's verdict words. §14 again: the pane states its state in a WORD, so the
#: answer survives a monochrome terminal, and the diff's own `+`/`-`/`@@` are the same rule.
VERDICT_PENDING = _("pending")
VERDICT_NOTHING = _("nothing pending")
VERDICT_REFUSED = _("refused")
VERDICT_UNREADABLE = _("not readable")
VERDICT_NO_PRESET = _("no preset selected")

_MOUSE_STATE: dict[str, str] = {}


def mouse_note(term: str) -> str:
    """Is the mouse real here? The only locally-observable answer: terminfo's `kmous`.

    Mirrors `apps/about`'s capability read (same §7 question, same stdlib `curses` probe,
    same memoise-per-TERM shape) WITHOUT importing it — the no-app-imports guard (§2) is
    exactly why this seam is duplicated here rather than reached across; the duplication is
    this view's, not a second capability service. Values name themselves: `"none"` for a TERM
    that never claims mouse reporting (the honest `mouse support is off` case), `"yes"` when
    terminfo carries kmous (the emulator may STILL not forward clicks — the note says so),
    `"unknown"` when terminfo cannot be read (reported, never guessed, §6).
    """
    if not term or term in ("dumb", "unknown"):
        return "none"
    cached = _MOUSE_STATE.get(term)
    if cached is not None:
        return cached
    result = "unknown"
    try:
        import curses

        curses.setupterm(term, 0)
        result = "yes" if curses.tigetstr("kmous") is not None else "none"
    except Exception:  # noqa: BLE001 - a missing/broken terminfo is an answer, not a crash (§6)
        pass
    _MOUSE_STATE[term] = result
    return result


def _safe(text: str) -> str:
    """Control-free display text (§9): a pasted ANSI sequence in the user's file is data."""
    return strip_control(text)


def _word(text: str) -> str:
    """Markup-escaped AND control-free display word (§9: files are data, never markup)."""
    return escape(strip_control(text))


def _diff_line(text: str) -> str:
    """One display-safe diff line: C0/C1 controls dropped, TAB kept, nothing else rewritten.

    The in-region diff renderer's rule, carried across whole (docs/ai-integration.md §0n):
    `strip_control` drops tab (it is Cc) — right for prose, wrong for a code diff where the
    indentation on screen must match the indentation that will be applied.
    """
    return "".join(
        char if (category(char)[0] != "C" or char == "\t") else "" for char in text
    )


def _first_chord(bindings, action: str) -> str:
    """The binding a menu entry mirrors, as display text — "" when nothing binds it.

    The editor's rule carried verbatim (its copy is app-local and unimportable): a `shift`
    sibling loses while a plain match exists (classic control bytes cannot carry
    Ctrl+Shift+letter, §0 P6), and the first table match wins otherwise. Menu sheets may
    never advertise a chord the app does not answer.
    """
    matches = [b.key for b in bindings if getattr(b, "action", "") == action]
    if not matches:
        return ""
    plain = [k for k in matches if "shift+" not in k] or matches
    return chord_display(plain[0])


def _backup_when(name: str) -> str:
    """`bashrc-20261213T194637Z-00000.bak` → `2026-12-13 19:46Z`; foreign names pass through."""
    try:
        stamp = name[len(bashrc.BACKUP_PREFIX):].split("Z-")[0]
        return datetime.strptime(stamp, "%Y%m%dT%H%M%S").strftime("%Y-%m-%d %H:%MZ")
    except ValueError:
        return name


def layout_budget(width: int, height: int) -> dict[str, int]:
    """The honest row budget of the current view size (content cells in, content rows out).

    `height` rows are allocated: menu bar (always), status (banner + note/mouse line), the
    two columns (`main`: the controls scroll beside the pending-changes pane), the full-width
    output preview, and the derived hints strip. That is SEVEN fixed rows — BM2's tree reserved
    FOURTEEN (it also carried a source pane in the columns and a presets/builder band below
    them) and so left the columns 4 rows at the floor, which is what the widen banner existed
    to apologise for. BM4's budget leaves them 11 at the (78, 17) floor and 18 at the default.

    Below the 78×17 content floor the ladder is the `tiny` rung and nothing else folds: a
    widen banner takes the hints strip's rows and the columns keep their scroll, so no button,
    list row or frame is ever CLIPPED away silently. `compact` (under 25 rows) shrinks the
    output echo to its single preview line. Sum equals `height` by construction; a test pins
    every rung so a CSS change cannot drift past the docs.
    """
    tiny = width < MIN_CONTENT[0] or height < MIN_CONTENT[1]
    compact = tiny or height < 25  # the default (92×28 → content 25) is where output unfolds
    budget = {"menubar": MENUBAR_ROWS, "status": 2, "main": 0,
              "output": 1 if compact else 2, "hints": 0 if tiny else 2}
    if tiny:
        budget["widen"] = 2
    budget["main"] = max(3, height - sum(v for k, v in budget.items() if k != "main"))
    return budget


class Section(Collapsible):
    """One collapsible frame of the left column: a ►/▼ title row over its own controls.

    Textual's stock `Collapsible` with its row costs taken back: as shipped it adds a top
    key-line border, a blank row above its contents and a trailing padding row — four chrome
    rows per frame, and at the (80, 20) floor the whole column. What is kept is what the owner
    asked for: the ►/▼ mark (the state cue, and a glyph rather than a colour, §14), a focusable
    title row answered by `enter`, and the same mouse click. Contents fold by `display: none`,
    so a folded frame's widgets are hidden, never half-painted, and every one of them is still
    reachable by keys and by the menu bar.

    BM4-FIX (owner screenshots 2026-12-31) settled two things this class owns. **The key-line
    border is dead, and `!important` is what kills it:** `Collapsible` ships
    `border-top: hkey $background` (`_collapsible.py:111`) and an `&:ansi` variant
    `border-top: hkey ansi_blue` (`:123`), and a plain `border: none` here outranks only the
    FIRST of those (measured on this tree: edge type `''` at the full-colour tier, `'hkey'` with
    a painted ▔ row and a real row of height at the 8-colour tier — and `TERM=xterm` puts this
    box in the 8-colour tier, which is the one the owner looks at). A pseudo-class outranks a
    type selector, so weight, not order, is the only durable answer — BM1a's exact finding for
    the `Button:ansi` rules, and the same cure. **The frames' separation is now deliberate:**
    one blank row above every frame except the first, which is the top of the scroll and gets
    nothing. Margin rather than a painted edge, so the gap costs no colour, no token and no
    theme branch, and reads the same at every tier.
    """

    DEFAULT_CSS = """
    Section {
        height: auto;
        padding: 0;
        border: none !important;
        margin-top: 1;
    }
    Section:first-child {
        margin-top: 0;
    }
    Section > Contents {
        height: auto;
        padding: 0 0 0 1;
    }
    """

    def __init__(self, *children, title: str, id: str, collapsed: bool = False) -> None:
        super().__init__(
            *children, title=title, id=id, collapsed=collapsed,
            collapsed_symbol=FOLD_CLOSED, expanded_symbol=FOLD_OPEN,
        )


class BashrcView(Vertical):
    """The BashRC Manager window: sections, the pending-changes pane, and every door through the gate."""

    window_title = "BashRC Manager"

    DEFAULT_CSS = """
    BashrcView {
        padding: 0;
        height: 1fr;
    }
    BashrcView #status { height: 2; }
    BashrcView #widen { height: 2; display: none; }
    BashrcView #main { height: 1fr; min-height: 3; }
    BashrcView #controls { width: 1fr; min-width: 20; height: 1fr; }
    BashrcView #changes { width: 1fr; min-width: 18; height: 1fr; }
    BashrcView #changes-head { height: 1; }
    BashrcView #changes-sentences { height: auto; }
    BashrcView #changes-body { height: 1fr; }
    BashrcView #presets { height: 6; margin-bottom: 0; }  /* four rows whole + border, the
        #backups list's own shape: the fifth scrolls inside the widget. BM4 recorded the row this
        saves as the one that kept the builder's `Update` on screen at the (80, 20) floor; measured
        again 2026-12-31, `Update` sits one row below the floor's edge in the real desktop (the
        column reports it as scrollable overflow — see the module docstring), so the row buys a
        whole presets frame at the edge of the scroll rather than a control that never was there. */
    BashrcView #backups { height: 6; margin-bottom: 0; }
    /* BM4-FIX D1 (owner screenshots 2026-12-31): `Horizontal` ships `height: 1fr`
       (`containers.py:165`), and these two rows were the ONLY direct children of #controls with
       no height rule of their own — every `Section` states `height: auto`. So the rows ate all
       the slack the column was given: measured in the real desktop at window heights 28/40/46
       they were 1+1, 5+5 and 8+8 rows tall, with the buttons anchored to the TOP of their own
       inflated boxes and the two rows drifting apart as the window grew. One row of buttons is
       one row tall; the leftover goes back to the scroll, which is what it is for. */
    BashrcView #row-ops1, BashrcView #row-ops2 { height: auto; }
    BashrcView #builder { width: 1fr; height: auto; }
    BashrcView #builder-top { height: 1; }
    BashrcView #builder-name { width: 1fr; height: 1; }
    BashrcView #seg-row { height: 1; }
    BashrcView #colour-row { height: 1; }
    BashrcView #colour-label { width: auto; height: 1; margin-right: 1; }
    BashrcView #colors { height: 3; }
    BashrcView #colors Select { width: 1fr; margin-right: 1; }
    BashrcView #output { height: 2; }
    BashrcView #hints { height: 2; }
    BashrcView Button, BashrcView Checkbox, BashrcView Switch {
        /* BM1a's paint rule for every 1-row control here — and BM2 MEASURED that it is not
           only Button: Textual's Checkbox/Switch (ButtonWidget family) ship `border: tall`
           too, so a `height: 1` box over them painted ▊▔▔/▊▁▁ glyph bars and NO label at ANY
           size (the builder-label floor pin caught it, exactly as BM1a's caught Button).
           Same cure for the same disease: clear the border (`!important` answers the ansi
           theme's `:active`/`:disabled` rules mid-press), clear the min-width floor, no
           vertical padding, one row. */
        margin-right: 1;
        padding: 0;
        height: 1;
        min-width: 0;
        border: none !important;
    }
    /* rungs (BM4, two where BM2 had three): compact (<25 rows) shrinks the output echo;
       tiny (<78×17) adds the widen banner and folds the hint strip. `narrow` is GONE — it
       existed to fold the source pane, and BM4 deleted the pane. */
    BashrcView.compact #output { height: 1; }
    BashrcView.tiny #widen { display: block; }
    BashrcView.tiny #hints { display: none; }
    """

    #: App-local doors, PRIORITY. BM2 set the flag because its source `TextArea` bound f7,
    #: ctrl+d and ctrl+y itself; the pane is gone and the six surviving keys were MEASURED
    #: against every class mounted in this window (module docstring: none of them is bound),
    #: so priority is now the guarantee rather than the workaround — these doors answer from
    #: any focus in this tree, including one a later chunk adds. BM1's keys stay exactly as
    #: ruled: f7 / ctrl+d / ctrl+l / ctrl+y. Every action also has its button or menu twin.
    BINDINGS = [
        Binding("f7", "apply_preset", _("Apply"), priority=True),
        Binding("ctrl+d", "remove_block", _("Remove"), priority=True),
        Binding("ctrl+l", "reload_file", _("Reload"), priority=True),
        Binding("ctrl+y", "restore_backup", _("Restore"), priority=True),
        Binding("f12", "toggle_menu_bar", _("Menu bar"), priority=True),
        # BM3 owner ruling (2026-12-17): ctrl+s opens the SAVE door — the config write, never a file
        # write. C2 R1 freed `ctrl+s` at desktop level (the `open_app('system')` rail is gone), no
        # widget mounted in this window binds it (measured on 8.2.8, and MEASURED AGAIN on 2026-12-30
        # after BM4 deleted the source TextArea: Input/Select/OptionList/Button/Checkbox/Switch/
        # Static/VerticalScroll/Collapsible/CollapsibleTitle/Screen/App tables all clear), the
        # classic decoder answers the name for the raw byte 0x13 (`_ansi_sequences.py`), and Textual's
        # LinuxDriver clears IXON/IXOFF before it reads (`_patch_iflag`, "Don't capture Ctrl-S and
        # Ctrl-Q") — so XON/XOFF flow control cannot eat the chord here. `tests/test_bashrcview.py::
        # BashrcSaveKeysPtyTest` proves the byte end-to-end on a real pty at TERM=xterm and pins the
        # reverse direction (0x13 is a door, never a character, wherever the keyboard is). Priority
        # like every other door in this window.
        Binding("ctrl+s", "save_presets", _("Save presets"), priority=True),
    ]

    def __init__(
        self,
        desktop: object = None,
        *,
        path: Optional[Path] = None,
        backups_dir: Optional[Path] = None,
    ) -> None:
        super().__init__()
        self._desktop = desktop
        # Test seams first, live defaults second: nothing here ever touches the REAL
        # ~/.bashrc unless no path was passed (BM1 non-goal 5 — tests use throwaway files).
        self._path = Path(path) if path is not None else bashrc.default_file()
        self._backups_dir = Path(backups_dir) if backups_dir is not None else None
        # Loaded state (facts the tests and the flows read; the view owns UI state only).
        self.text: Optional[str] = None
        self.snapshot: str = bashrc.MISSING_SNAPSHOT
        self.mode: Optional[int] = None
        self.reason: str = ""
        self.parsed: bashrc.Parse = bashrc.Parse()
        self.backups: tuple[bashrc.Backup, ...] = ()
        self.notes: list[str] = []  # every report handed to the notification route (§5)
        self.last_op: str = ""      # apply|remove|restore|reload|cancel|noop|refused|built|editor|...
        self.checks: int = 0        # bash -n runs so far (the "did it go through the gate" pin)
        self.last_open: str = ""    # the registry id the Editor door actually addressed (test seam)
        self._busy = False
        self._modal_open = False
        self._torn_down = False
        self._note = ""
        # BM2 state. `overrides` is the builder's working set — a preset id -> edited Preset. Since
        # BM3 it is SEEDED at mount from `config.bashrc.overrides` and it reaches disk only when the
        # user invokes Save presets (owner ruling BM3-a: nothing autosaves).
        self.overrides: dict[str, bashrc.Preset] = {}
        # BM3 persistence state. `pending_map` is what a Save WOULD write (preset id -> encoded
        # builder state), `saved_map` is what this window read from — or last wrote to — the live
        # config. `last_save` is the test seam the save door answers through, mirroring the Control
        # Panel's `last_persist`. Nothing here touches `~/.bashrc`: saving presets writes config only.
        self.pending_map: dict[str, str] = {}
        self.saved_map: dict[str, str] = {}
        self.last_save: str = ""
        # BM4 pending-changes state: the plan Apply WOULD make, its diff, and the facts they were
        # computed from. Both are memoised (`_refresh_pending`/`_section_state`), because the pane
        # repaints on every note and the point of the cache is that a repaint of unchanged facts
        # costs no parse and no diff at all.
        self._menubar: Optional[MenuBar] = None
        self._menu_return = None
        self._overwrite_count = 0  # test seam: how many times the D door was ASKED (never remembered)
        self._pending_key: tuple = ()
        self._pending_plan: Optional[bashrc.Plan] = None
        self._pending_diff: tuple[str, ...] = ()
        self._state_key: Optional[str] = None
        self._state_map: dict[str, str] = {}

    # -- composition --------------------------------------------------------------------------

    def compose(self):
        tables = self._menu_tables()
        sheet = MenuSheet(tables)
        overlay = MenuOverlay(sheet)
        bar = MenuBar(tables, overlay, door_hint=_first_chord(BashrcView.BINDINGS, "toggle_menu_bar"))
        bar.id = "menubar"
        self._menubar = bar
        presets = OptionList(id="presets")
        for preset in bashrc.PRESETS:
            presets.add_option(Option(_word(preset.label)))
        yield bar
        yield Static(self._status_text(), id="status")
        yield Static(self._widen_text(), id="widen")
        yield Horizontal(
            VerticalScroll(
                Section(
                    presets,
                    title=_("Presets"), id="section-presets",
                ),
                Horizontal(
                    Button(_("Apply"), id="apply", variant="success"),
                    Button(_("Remove"), id="remove"),
                    Button(_("Reload"), id="reload"),
                    id="row-ops1",
                ),
                Horizontal(
                    Button(_("Restore"), id="restore"),
                    Button(_("Details"), id="details"),
                    Button(_("Editor"), id="editor"),
                    id="row-ops2",
                ),
                Section(
                    Vertical(
                        Horizontal(
                            Static(self._builder_name(), id="builder-name"),
                            Button(_("Update"), id="update"),
                            id="builder-top",
                        ),
                        Horizontal(
                            Checkbox(_("user@host"), id="seg-userhost", value=True),
                            Checkbox(_("path"), id="seg-path", value=True),
                            Checkbox(_("$"), id="seg-dollar", value=True),
                            id="seg-row",
                        ),
                        Horizontal(
                            # 8.2.8: Switch has NO label parameter (measured: its signature is
                            # `(value=False, *, ...)`), so the owner's words are a sibling Static
                            # and the switch answers by id. `value=True` via the kwarg slot fails;
                            # the positional is the value itself.
                            Static(_("Enable coloured prompt"), id="colour-label"),
                            Switch(True, id="seg-colour"),
                            id="colour-row",
                        ),
                        Horizontal(
                            Select(_COLOR_CHOICES, value="green", id="color-userhost"),
                            Select(_COLOR_CHOICES, value="blue", id="color-path"),
                            Select(_COLOR_CHOICES, value="default", id="color-dollar"),
                            id="colors",
                        ),
                        id="builder",
                    ),
                    title=_("Builder"), id="section-builder",
                ),
                Section(
                    Static(self._sections_text(), id="sections-list"),
                    Static(self._sections_note(), id="sections-note"),
                    title=_("Sections"), id="section-blocks", collapsed=True,
                ),
                Section(
                    OptionList(id="backups"),
                    Static(_("nhsd copies your file here before every write and keeps the ten "
                            "newest."), id="backups-note"),
                    title=_("Backups (newest first)"), id="section-backups", collapsed=True,
                ),
                id="controls",
            ),
            Vertical(
                Static(self._changes_head(), id="changes-head"),
                Static(self._changes_sentences(), id="changes-sentences"),
                VerticalScroll(Static(self._changes_body(), id="changes-lines"), id="changes-body"),
                id="changes",
            ),
            id="main",
        )
        yield Static(self._output_text(), id="output")
        yield Static(self._hints_line(), id="hints")
        yield overlay  # absolute, hangs one row under the bar (the editor's proven DOM shape)

    @classmethod
    def hints(cls) -> tuple[tuple[str, str], ...]:
        """The DERIVED key rows: `BashrcView.BINDINGS` is the one list; nothing hand-typed.

        The Help app's "This window" tab reads the same class table through the same
        derivation, so this footer strip, the menu chords and the desktop's help cannot drift
        from the bindings (the post-P23 rule, applied inside one window).
        """
        return tuple(
            (actions.chord_display(binding.key), _safe(binding.description or ""))
            for binding in cls.BINDINGS
        )

    def _menu_tables(self) -> tuple:
        """The menu bar's whole source: every entry names an EXISTING action of this view.

        A menu item is another way to press a key (or click a button) that already works —
        never a second implementation (§1, the editor's rule adopted here). Chords come from
        `BINDINGS` through `_first_chord`, so the sheet cannot advertise a chord the window
        does not answer; the chordless rows (`show_details`, `open_in_editor`,
        `restore_presets`) each name themselves in `tests/test_bashrcview.py`, and the first
        two reach a button twin. Titles are `_()` literals at the table (the i18n guard's
        shape). BM4 retired the Edit menu's three user-line rows by owner ruling Q1; the menu
        survives with the one door that replaced them.
        """
        def rows(items):
            return tuple(
                (action, label, _first_chord(BashrcView.BINDINGS, action), "view")
                for action, label in items
            )
        return (
            (_("File"), rows([
                ("apply_preset", _("Apply")),
                ("remove_block", _("Remove")),
                ("reload_file", _("Reload")),
                ("restore_backup", _("Restore")),
                # BM3: the two config doors. They write `config.json` and NOTHING else — the
                # .bashrc file still changes only through Apply/Remove/Restore above them.
                ("save_presets", _("Save presets...")),
                ("restore_presets", _("Restore built-ins...")),
            ])),
            (_("Edit"), rows([
                # BM4 (owner ruling Q1): the hand-editing doors died and THIS is the door that
                # replaced them — "this is what the open in editor is for".
                ("open_in_editor", _("Open in Editor")),
            ])),
            (_("View"), rows([
                ("show_details", _("Details")),
            ])),
        )

    def palette_actions(self) -> tuple[tuple[str, str, str], ...]:
        """C3 ruling B's duck hook, in this window: the menu's rows ARE the palette's rows.

        One source, no second hand-written list (the editor's shape) — a door the menu can run
        the palette can, with the same label and the same action. Every row is a DOOR, never an
        irreversible act (C3 R3), which is what makes it safe to list: Apply/Remove/Restore all
        still walk the full confirm pipeline.
        """
        return tuple(
            (action, label, target)
            for _title, items in self._menu_tables()
            for action, label, _chord, target in items
        )

    def _hints_line(self) -> Text:
        rows = " · ".join(f"[b]{_word(key)}[/b] {_word(what)}" for key, what in self.hints())
        return Text.from_markup(rows) if rows else Text("")

    # -- lifecycle -------------------------------------------------------------------------------

    def on_mount(self) -> None:
        # BM3 (owner ruling BM3-a/d): saved builder overrides arrive ONCE, here, from the live
        # config — the same access route the Editor uses (`desktop.config`, `desktop.config_service`,
        # read defensively so a bare harness keeps the shipped behaviour). There is deliberately NO
        # `config.changed` subscription: a config edit made after this window opened takes effect on
        # the NEXT open, and the dev-notes entry says so plainly.
        self._load_saved_overrides()
        with contextlib.suppress(Exception):  # pragma: no cover - mid-teardown mount races
            self.query_one("#presets", OptionList).focus()
        # Live status (ruling E): when focus comes BACK into this window from anywhere else,
        # the file may have changed under us — repaint by re-reading, off-loop. This is the
        # seam that replaces "relaunch the app to see EDITED BY USER"; no polling, no timer
        # (§8: an event the shell already delivers, not a new interval hogging the loop).
        with contextlib.suppress(Exception):  # pragma: no cover - a screen without the reactive
            self.watch(self.screen, "focused", self._on_screen_focus_changed, init=False)
        self.run_worker(self._reload(), exclusive=True, group="bashrc-io")

    def initial_focus(self):
        """The WM's activation hook (`wm/window.py:focus_content`): focus lands on the presets.

        BM2 returned the source `TextArea`, which no longer exists. The preset list is the first
        thing a returning user acts on — arrow to a row, and the pending-changes pane answers with
        the diff before anything is written — and it is the widget `on_mount` already focuses, so
        activation and mount agree.
        """
        try:
            return self.query_one("#presets", OptionList)
        except Exception:
            return None

    def _on_screen_focus_changed(self, previous, current) -> None:
        if self._torn_down or self._busy or self._modal_open:
            return
        inside = current is not None and self in current.ancestors_with_self
        was = previous is not None and self in previous.ancestors_with_self
        if inside and not was:
            # The mount reload may still be in flight (focus lands right after compose):
            # an in-group worker already answers the question, and cancelling it here would
            # only race the disk read it is mid-way through (§8: event-driven, no pile-up).
            if any(worker.group == "bashrc-io" for worker in self.workers):
                return
            self.run_worker(self._reload(), exclusive=True, group="bashrc-io")

    def on_unmount(self) -> None:
        self._torn_down = True
        for worker in self.workers:
            worker.cancel()

    def on_resize(self, event) -> None:
        # The editor's proven posture: a resize puts any open sheet away (anchor is measured
        # at open), then the fold ladder re-decides, then the hint strip re-fits the width.
        if self._menubar is not None and self._menubar.is_open:
            self._close_menu(restore=False)
        self._fold()
        self._refresh_widen()
        # AI-4's rule, applied to the new pane: the clip is a property of the BOX, so a resize
        # re-cuts every line of the pane instead of keeping the cut made while it was narrower.
        self._render_changes()

    def _fold(self) -> None:
        """The degradation ladder (module docstring + layout_budget): fold, do not clip."""
        if self._torn_down:
            return
        width, height = self.size.width, self.size.height
        tiny = width < MIN_CONTENT[0] or height < MIN_CONTENT[1]
        self.set_class(tiny, "tiny")
        self.set_class(tiny or height < 25, "compact")
        colors = self.query("#colors")
        for widget in colors:
            widget.display = self._colour_switch_on() and not tiny
        self._refresh_widen()

    def _refresh_widen(self) -> None:
        if self._torn_down:
            return
        try:
            self.query_one("#widen", Static).update(self._widen_text())
        except Exception:  # pragma: no cover - pre-mount frames are not faults
            pass

    def _widen_text(self) -> Text:
        if self.size.width >= MIN_CONTENT[0] and self.size.height >= MIN_CONTENT[1]:
            return Text("")
        # Ruling A: the window opened ANYWAY — the message states what is folded and what
        # still works, and never claims to be a refusal. BM4's list is shorter than BM2's
        # because the ladder is: the columns scroll and the frames fold, so the only thing
        # the window itself puts away below the floor is the hint strip.
        return Text.from_markup(
            "[b yellow]" + _word(_("widen the window — this pane is {cols}×{rows}, the layout "
                                   "is designed for 78×17 content (window 80×20)."))
            .format(cols=self.size.width, rows=self.size.height)
            + "[/b yellow]\n"
            + _word(_("folded below the floor: the hint strip (the controls column scrolls, "
                      "Restore opens its chooser, Details shows the whole file, Editor opens it "
                      "for hand edits). The window opened anyway — every key still works, nothing "
                      "was refused."))
        )

    # -- input plumbing: buttons, lists, the menu bar ---------------------------------------------

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button = event.button.id
        if button == "apply":
            self.action_apply_preset()
        elif button == "remove":
            self.action_remove_block()
        elif button == "reload":
            self.action_reload_file()
        elif button == "restore":
            self.action_restore_backup()
        elif button == "details":
            self.action_show_details()
        elif button == "editor":
            self.action_open_in_editor()
        elif button == "update":
            self._build_preset()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "presets":
            self._render_output()  # selecting a row previews it; applying is f7/the button's job
            self._refresh_builder_name()
            self._render_changes()
        elif event.option_list.id == "backups":
            self.action_restore_backup()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id == "presets":
            self._render_output()
            self._render_changes()

    def on_switch_changed(self, event: Switch.Changed) -> None:
        if event.switch.id == "seg-colour":
            # Ruling B: colour OFF HIDES the dropdowns entirely (not greys them out).
            try:
                self.query_one("#colors", Horizontal).display = bool(event.value) and \
                    not self.has_class("tiny")
            except Exception:  # pragma: no cover - pre-mount
                pass

    def _shown(self, widget) -> bool:
        """Is this widget ACTUALLY visible — its own flag AND every container above it?

        BM2's ladder hid panels with a conditional class, so `widget.display` was the whole
        truth. BM4 folds them inside `Section` frames, which leave a child's own flag True while
        its frame is closed: a door that acted on a row the user cannot see would be acting
        blind. `tests/test_bashrcview.py::row_visible` is the same walk from the test side.
        """
        node = widget
        while node is not None and node is not self:
            if not node.display:
                return False
            node = node.parent
        return True

    # -- the menu bar (shared widget; the editor's DOM posture adopted whole) ----------------------

    def action_toggle_menu_bar(self) -> None:
        bar = self._menubar
        if bar is None:
            return
        if bar.is_open:
            self._close_menu(restore=True)
        else:
            self._menu_return = self.screen.focused
            bar.toggle()

    def _close_menu(self, restore: bool) -> None:
        """The one close door: the bar's own state down, and the keyboard back where it was.

        The menu never hides anything focusable (the widget's structural rule, development-
        notes 2026-12-06), so `restore` only answers the ordinary press: the keyboard returns
        to what held it before f12, exactly as the editor's hand-back works — except here the
        "before" is whatever this window had focused, captured at open.
        """
        bar = self._menubar
        if bar is not None:
            bar.close()
        if restore and not self._torn_down:
            target = self._menu_return
            self._menu_return = None
            if target is not None and target.is_mounted and target.can_focus:
                with contextlib.suppress(Exception):
                    target.focus()

    def on_menu_bar_close_requested(self, event: MenuBar.CloseRequested) -> None:
        self._close_menu(restore=event.reason != "blur")

    def on_menu_overlay_dismissed(self, event: MenuOverlay.Dismissed) -> None:
        self._close_menu(restore=True)

    def on_menu_bar_activated(self, event: MenuBar.Activated) -> None:
        return self._run_menu_item(event.item)

    def on_menu_row_pressed(self, event: MenuRow.Pressed) -> None:
        return self._run_menu_item(event.item)

    def _run_menu_item(self, item: tuple) -> None:
        """One entry, one executor: close first, then run through the desktop's single door
        (`shell.actions.run`, the same `App.run_action` a chord reaches — C0/C3's discipline).
        """
        action, _label, _chord, _target = item
        self._close_menu(restore=True)
        return actions.run(self.app, action, self)

    # -- actions ----------------------------------------------------------------------------------

    def action_reload_file(self) -> None:
        if self._busy:
            self._note = _("Busy — one operation at a time.")
            self._paint()
            return
        self.run_worker(self._reload(), exclusive=True, group="bashrc-io")

    def action_apply_preset(self) -> None:
        preset = self._effective_preset()
        if preset is None:
            self._note = _("Pick a preset first.")
            self._paint()
            return
        self._start(self._apply(preset))

    def action_remove_block(self) -> None:
        self._start(self._remove())

    def action_show_details(self) -> None:
        """The read-only whole-file door — the only in-app view of the file now the pane is gone."""
        self._open_details()

    def action_open_in_editor(self) -> None:
        """Hand this file to the app the REGISTRY says opens paths (item 1.4, delivered by BM4).

        Files' chain verbatim (`apps/files/view.py:830-853`): `open_path_targets()` asks the
        registry, whose order answers — this window never names another app (§2, and no shipped
        app does), so today the editor is the target and a future first-opener changes the door
        without changing this line. The await runs on a worker (P4's rule: an action may run
        while the window is going away). What the receiving window does with a DIRTY BUFFER is
        its own door, not ours: the Editor raises its own "Unsaved changes" question and drops a
        second request with a warning (`apps/editor/view.py:967-985`). This window reports only
        what the channel itself told it — never a pretend success, never an invented failure.
        """
        if self._desktop is None:
            self._note = _("No desktop on this window — nothing to open with.")
            self.last_op = "refused"
            self._paint()
            return
        targets = self._desktop.open_path_targets()
        if not targets:
            self._note = _("no registered app opens files yet")
            self.last_op = "refused"
            self._report(self._note, severity="warning")
            self._paint()
            return
        app_id, title = targets[0]
        self.last_open = app_id
        self._open_with(app_id, self._path)
        self._note = _("Opening {file} in {app}.").format(file=self._path.name, app=_safe(title))
        self.last_op = "editor"
        warning = self._boundary_warning()
        if warning:
            self._report(warning, severity="warning")
        self._paint()

    def _open_with(self, app_id: str, target: Path) -> None:
        """One await on the context's `open_with` — Files' worker shape, copied not reinvented."""
        self.run_worker(self._open_with_worker(app_id, target), exclusive=False)

    async def _open_with_worker(self, app_id: str, target: Path) -> None:
        await self._desktop.open_with(app_id, target)

    def _boundary_warning(self) -> str:
        """§9, stated at the door instead of discovered later: can the other window SAVE this file?

        The desktop's write boundary is the FileService's own (`files.guard`, one implementation,
        never a second copy of the arithmetic here). `~/.bashrc` sits inside it while `files.root`
        is unset or `$HOME`; a user who points `files.root` elsewhere can still OPEN the file —
        reads are not confined (§9 confines *changes*) — and then the Editor's own save refuses.
        BM4's ruling is to leave the boundary alone and NAME the consequence, not to widen it or
        to hide it (record: architecture/development-notes.md 2026-12-31 BM4 entry).
        """
        guard = getattr(getattr(self._desktop, "files", None), "guard", None)
        if not callable(guard):
            return ""  # no file service on this desktop: nothing measured, nothing claimed (§6)
        try:
            verdict = guard(self._path)
        except Exception:  # noqa: BLE001 - a boundary question is never a reason to lose the door
            return ""
        if getattr(verdict, "allowed", True):
            return ""
        return _(
            "nhsd's write boundary is {root}, which does not contain {file}: the Editor can open "
            "it, but it will refuse to save it. Change the boundary in the Control Panel (Files) "
            "if you want to hand-edit here."
        ).format(root=_safe(str(getattr(verdict, "root", "") or "")), file=self._path.name)

    def action_restore_backup(self) -> None:
        selected = self._selected_backup()
        if selected is not None:
            self._start(self._restore(selected))
            return
        if not self.backups:
            self._note = _("No backups yet — nhsd writes one before every change.")
            self._paint()
            return
        # Nothing highlighted (folded frame, or fresh focus): the dialog family answers the
        # pick — mouse and enter, never a digit-only door.
        options = [
            (backup.name, str(index + 1), f"{_backup_when(backup.name)} · {human_bytes(backup.size)}")
            for index, backup in enumerate(self.backups[:9])
        ]
        more = "" if len(self.backups) <= 9 else _("(9 of {n} newest listed)").format(n=len(self.backups))
        self._start(
            self._restore_chosen(_("Restore backup"), _("Which backup to restore?") + more, options)
        )

    # -- the flows (plan -> bash -n -> diff -> confirm -> re-check -> backup -> swap) --------------

    def _start(self, coro) -> None:
        if self._busy or self._modal_open:
            coro.close()
            self._note = _("Busy — one operation at a time.")
            self._paint()
            return
        self._busy = True
        self.run_worker(self._guard(coro), exclusive=True, group="bashrc-io")

    async def _guard(self, coro):
        try:
            return await coro
        finally:
            self._busy = False
            if not self._torn_down:
                self._paint()

    async def _load_state(self) -> None:
        """Fresh facts off disk. Hashing and parsing run in a thread — §8 names both."""
        loaded = await asyncio.to_thread(bashrc.load_file, self._path)
        backups = await asyncio.to_thread(
            bashrc.list_backups, self._backups_dir if self._backups_dir else bashrc.backups_dir()
        )
        self.text = loaded.text
        self.snapshot = loaded.snapshot
        self.mode = loaded.mode
        self.reason = loaded.reason
        self.parsed = (
            await asyncio.to_thread(bashrc.parse_file, loaded.text or "")
            if loaded.ok
            else bashrc.Parse()
        )
        self.backups = backups

    async def _reload(self) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            await self._load_state()
            self.last_op = "reload"
        finally:
            self._busy = False
            if not self._torn_down:
                self._paint()

    def _load_refusal(self) -> bool:
        """A file that exists but refused to load is NOT the same as no file (§9: never clobber).

        `self.text` is None in both cases; acting on None as "absent" would walk straight into
        the create path and replace an unreadable file blind. Every flow checks this first.
        """
        if self.reason:
            self._note = _REFUSALS.get(self.reason, REFUSAL_UNREADABLE)
            self.last_op = "refused"
            self._report(self._note, severity="warning")
            return True
        return False

    async def _apply(self, preset: bashrc.Preset) -> None:
        if self._load_refusal():
            return
        plan = await asyncio.to_thread(
            bashrc.plan_apply, self.text, preset.id, preset=self._authored_copy(preset)
        )
        if not plan.ok and plan.reason == bashrc.REASON_EDITED:
            # BM2 ruling D: the refusal is now a DOOR. Ask (this action only); on `o`,
            # re-plan with force and fall through into the same pipeline everything uses.
            plan = await self._offer_overwrite(
                plan,
                _("Hand edits INSIDE the nhsd block will be removed when the chosen preset "
                  "replaces the block. Lines outside the block are not touched."),
                lambda: bashrc.plan_apply(self.text, preset.id, preset=self._authored_copy(preset),
                                          force=True),
            )
            if plan is None:
                return
        if not plan.ok:
            self._refuse(plan)
            return
        if plan.action == "noop":
            self._note = _("That preset is already applied — the file is byte-identical.")
            self.last_op = "noop"
            return
        label = " (built)" if preset.id in self.overrides else ""
        headline = Text.from_markup(
            "[b]" + _word(_("Apply preset {preset} to the managed block").format(
                preset=preset.label + label)) + "[/b]"
        )
        await self._confirm_and_write(plan, headline)

    def _authored_copy(self, preset: bashrc.Preset) -> Optional[bashrc.Preset]:
        """Pass the service an explicit object only for BUILT presets; shipped five ride the
        table unchanged (the preset=None path keeps BM1's exact code path alive)."""
        return preset if preset.id in self.overrides else None

    async def _offer_overwrite(self, plan: bashrc.Plan, warning_sentence: str, replan):
        """One question per refusal — never a mode, never remembered (ruling D).

        Declining re-states the BM1 refusal sentence (the status line keeps the named reason
        the file stands unchanged); the question itself is asked again on the NEXT refusal of
        the same kind — `self._overwrite_count` counts ASKS (test seam), and no answer is
        stored anywhere: the force flag lives only inside the lambda we were handed.
        """
        self._modal_open = True
        self._overwrite_count += 1  # a refusal at a DOOR that remembers nothing still re-asks
        try:
            answer = await self.app.push_screen_wait(OverwriteScreen(warning_sentence))
        finally:
            self._modal_open = False
        if self._torn_down:
            return None
        if answer != "overwrite":
            self._note = REFUSAL_EDITED
            self.last_op = "refused"
            self._report(REFUSAL_EDITED, severity="warning")
            return None
        forced = await asyncio.to_thread(replan)
        if not forced.ok:  # e.g. the file moved under us between the two plans
            self._refuse(forced)
            return None
        return forced

    async def _remove(self) -> None:
        if self._load_refusal():
            return
        plan = await asyncio.to_thread(bashrc.plan_remove, self.text)
        if not plan.ok and plan.reason == bashrc.REASON_EDITED:
            plan = await self._offer_overwrite(
                plan,
                _("Hand edits INSIDE the nhsd block will be removed together with the block. "
                  "Lines outside the block are not touched."),
                lambda: bashrc.plan_remove(self.text, force=True),
            )
            if plan is None:
                return
        if not plan.ok:
            self._refuse(plan)
            return
        headline = Text.from_markup(
            "[b]" + _word(_("Remove the nhsd block from this file")) + "[/b]"
        )
        await self._confirm_and_write(plan, headline)

    async def _restore(self, backup: bashrc.Backup) -> None:
        if self._load_refusal():
            return
        snapshot = self.snapshot  # what write_file must still see on disk (stale -> refuses)
        text = self.text
        loaded = await asyncio.to_thread(bashrc.load_file, self._path)  # freshest facts for the diff
        if loaded.ok:
            snapshot, text = loaded.snapshot, loaded.text
        candidate = await asyncio.to_thread(bashrc.load_file, backup.path)
        if not candidate.ok or candidate.text is None:
            self._note = _REFUSALS.get(candidate.reason, REFUSAL_UNREADABLE)
            self.last_op = "refused"
            return
        headline = Text.from_markup(
            "[b]" + _word(_("Restore this backup over the current file")) + "[/b] · "
            + _word(_backup_when(backup.name))
        )
        # The same gate as an apply: a backup is a candidate file too — one broken copy out of
        # ten must not become the user's new login without even a parse check.
        plan = bashrc.Plan(True, "restore", candidate.text, "", (), snapshot, bashrc.PROMPT_BLOCK)
        await self._confirm_and_write(plan, headline, restore_from=backup, current=text)

    async def _restore_chosen(self, title: str, question: str, options) -> None:
        self._modal_open = True
        try:
            answer = await self.app.push_screen_wait(ChoiceScreen(title, question, options))
        finally:
            self._modal_open = False
        if self._torn_down:
            return
        if answer is None:
            self._note = _("Cancelled — nothing was changed.")
            self.last_op = "cancel"
            return
        for backup in self.backups:
            if backup.name == answer:
                await self._restore(backup)
                return

    async def _confirm_and_write(
        self,
        plan: bashrc.Plan,
        headline: Text,
        *,
        restore_from: Optional[bashrc.Backup] = None,
        current: Optional[str] = None,
        warning_lines: Sequence[str] = (),
    ) -> None:
        candidate = plan.candidate
        assert candidate is not None  # every caller passes an ok plan with a candidate
        passed, detail = await self._syntax_pass(candidate)
        if not passed:
            self._note = detail or _("The syntax check could not run — your file is untouched.")
            self.last_op = "refused"
            self._report(_("The syntax check refused the change — your file is untouched."),
                         severity="warning")
            return
        base = current if current is not None else self.text
        diff = await asyncio.to_thread(bashrc.diff_lines, base, candidate)
        note = _("bash -n passed — the file itself is never executed.")
        self._modal_open = True
        try:
            approved = await self.app.push_screen_wait(
                ScrollReviewScreen(headline, note, diff, warning_lines=warning_lines)
            )
        finally:
            self._modal_open = False
        if self._torn_down:
            return
        if not approved:
            self._note = _("Cancelled — nothing was changed.")
            self.last_op = "cancel"
            return
        if restore_from is not None:
            result = await asyncio.to_thread(
                bashrc.restore_backup, restore_from.path, plan.snapshot, self._path,
                backup_dir=self._backups_dir,
            )
        else:
            result = await asyncio.to_thread(
                bashrc.write_file, candidate, plan.snapshot, self._path,
                backup_dir=self._backups_dir, preserve_mode=self.mode,
            )
        if not result.ok:
            self._note = _REFUSALS.get(result.reason, REFUSAL_WRITE)
            self.last_op = "refused"
            return
        await self._load_state()
        self.last_op = plan.action
        if result.backup is not None:
            self._note = _("Applied — previous file backed up as {name}.").format(name=result.backup.name)
        else:
            self._note = (_("Created {path} with only the nhsd block.").format(path=self._path.name)
                          if plan.action == "create"
                          else _("Applied — no previous copy existed to back up."))

    async def _syntax_pass(self, candidate: str) -> tuple[bool, str]:
        """Run `bash -n` on the candidate COPY through the launcher (§5: one process parent).

        Returns (ok, verbatim detail). Every failure direction — no state dir, no launcher,
        temp write refused, bash missing, child stalled, non-zero exit — is a named refusal
        and the caller writes nothing; the user's real file is never in play here, only a
        temp copy outside the repo (§: `bash -n` parses, never executes). The `finally` is the
        editor spellcheck discipline: shielded kill of a live child and removal of the temp
        on every exit path, cancellation included (§8: a check that died leaves no litter).
        """
        launcher = getattr(self._desktop, "launcher", None) if self._desktop is not None else None
        if launcher is None:
            return False, _("No launcher on this desktop — the syntax check cannot run. Nothing was changed.")
        directory = await asyncio.to_thread(bashrc.check_dir)
        if directory is None:
            return False, _("No usable state directory for the syntax-check temp file — nothing was changed.")
        temp = await asyncio.to_thread(bashrc.write_check_file, candidate, directory)
        if temp is None:
            return False, _("The syntax-check temp file could not be written — nothing was changed.")
        launch = None
        try:
            self.checks += 1
            launch = await launcher.launch(bashrc.syntax_argv(temp), title="bashrc check")
            if launch.watch is None:  # never started: bash absent or unrunnable — verbatim reason
                return False, (
                    _("The syntax check could not run ({error}) — your file is untouched.").format(
                        error=_safe(launch.error or _("failed to start")))
                )
            if not await launcher.await_exit(launch, timeout=CHECK_TIMEOUT_SECONDS):
                await launcher.kill(launch)
                return False, _("The syntax check timed out — your file is untouched.")
            if launch.exit_code not in (0, None):
                lines = [_safe(line) for line in launch.stderr]
                detail = "\n".join(lines).strip() or _safe(launch.exit_text)
                return False, (
                    _("bash -n refused the candidate — your file is untouched.\n{detail}").format(
                        detail=detail[: 80 * 10])
                )
            return True, ""
        finally:
            if launch is not None and getattr(launch, "alive", False):
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.shield(launcher.kill(launch))
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(asyncio.to_thread(bashrc.remove_check_file, temp))

    # -- rendering -------------------------------------------------------------------------------

    def _selected_preset(self) -> Optional[bashrc.Preset]:
        try:
            list_view = self.query_one("#presets", OptionList)
        except Exception:
            return None
        index = list_view.highlighted
        if index is None:
            # 8.2.8 API: `highlighted` is the reactive (there is no `highlight` to set — an
            # assignment to the wrong name silently creates an instance attribute and the
            # list never moves).
            index = self._active_preset_index()
            list_view.highlighted = index
        if 0 <= index < len(bashrc.PRESETS):
            return bashrc.PRESETS[index]
        return None

    def _effective_preset(self) -> Optional[bashrc.Preset]:
        """The selection as it will APPLY: a built override when one exists, else the table."""
        preset = self._selected_preset()
        if preset is None:
            return None
        return self.overrides.get(preset.id, preset)

    def _active_preset_index(self) -> int:
        """Which preset the intact block was written from — read back from our own body line."""
        block = self.parsed.block(bashrc.PROMPT_BLOCK)
        if block is not None and block.intact:
            for index, preset in enumerate(bashrc.PRESETS):
                if block.body and f"preset: {preset.id} " in block.body[0]:
                    return index
        return 0

    def _selected_backup(self) -> Optional[bashrc.Backup]:
        try:
            list_view = self.query_one("#backups", OptionList)
        except Exception:
            return None
        index = list_view.highlighted
        if self._shown(list_view) and index is not None and 0 <= index < len(self.backups):
            return self.backups[index]
        return None

    def _sample_host(self) -> str:
        system = getattr(self._desktop, "system", None)
        return getattr(system, "hostname", "") or "host"

    def _sample_user(self) -> str:
        return os.environ.get("USER") or os.environ.get("LOGNAME") or self._path.parent.name or "user"

    def _builder_state(self) -> dict:
        """Read the builder widgets into the service's keyword shape (in-memory only)."""
        def checkbox(widget_id: str, default: bool = False) -> bool:
            # `.value` is the shared ToggleButton/Switch protocol on 8.2.8; reading it by the
            # id (not by a type filter) is what lets `seg-colour` be a Switch while the
            # segments are Checkboxes.
            try:
                return bool(self.query_one(f"#{widget_id}").value)
            except Exception:
                return default

        def color(widget_id: str) -> Optional[str]:
            try:
                value = self.query_one(f"#{widget_id}", Select).value
            except Exception:
                return None
            return value if value in {name for name, _code in bashrc.ANSI_16} else None

        return {
            "userhost": checkbox("seg-userhost", True),
            "path": checkbox("seg-path", True),
            "dollar": checkbox("seg-dollar", True),
            "colour": checkbox("seg-colour", True),
            "userhost_color": color("color-userhost"),
            "path_color": color("color-path"),
            "dollar_color": color("color-dollar"),
        }

    def _colour_switch_on(self) -> bool:
        return bool(self._builder_state()["colour"])

    # -- BM4: the pending-changes pane (the source pane's replacement) ------------------------------

    def _refresh_pending(self) -> None:
        """Work out what Apply WOULD write right now, and cache the plan and its diff.

        Pure arithmetic on text already in memory: `plan_apply` parses, it never reads a file,
        and `diff_lines` is `difflib` over two strings. Measured on this tree (2026-12-31,
        `~/team/scratch/bm4/probe_measure.py` M3): median **0.06 ms** for a real-shaped
        `~/.bashrc`, median **28 ms** (max 36 ms) for both calls together against a 241 KiB
        fixture — the service's own 256 KiB read cap is the worst case, and it is the same inline
        cost `widgets/ai_region.py` already accepts when it builds its review diff (§0n), not the
        disk/subprocess class §8 sends to a thread. It is also memoised on the facts the plan
        reads, so a note repaint or a highlight that does not move the effective preset costs
        nothing at all.
        """
        preset = self._effective_preset()
        key = (self.snapshot, self.reason,
               None if preset is None else (preset.id, preset.template, preset.label))
        if key == self._pending_key:
            return
        self._pending_key = key
        self._pending_plan = None
        self._pending_diff = ()
        if self.reason or preset is None:
            return  # nothing to plan on: the pane says why instead of showing a square
        plan = bashrc.plan_apply(self.text, preset.id, preset=self._authored_copy(preset))
        self._pending_plan = plan
        if plan.ok and plan.candidate is not None:
            self._pending_diff = tuple(bashrc.diff_lines(self.text, plan.candidate))

    def _section_state(self, section: str) -> str:
        """`plan_status` for one section, memoised per loaded snapshot (one parse per fact).

        The status line and the sections frame ask the SAME question about the SAME text; the
        service answers it from the file string, so the answer is computed once per snapshot and
        read from the cache everywhere else.
        """
        if self._state_key != self.snapshot:
            self._state_key = self.snapshot
            self._state_map = {name: bashrc.plan_status(self.text, name) for name in MANAGED_SECTIONS}
        return self._state_map.get(section, "absent")

    def _cols_of(self, selector: str) -> int:
        """One widget's own content width — the clip is a property of the BOX, not a literal.

        AI-4's rule (`docs/ai-integration.md` §0n), carried to this pane: `widgets/ai_region.py`
        used to clip its status and head lines at a hardcoded 38 ("40 minus padding") and froze
        the cut made while the dock was narrow. Here each line is measured against the widget it
        is painted into — the head, the sentence block and the diff body have DIFFERENT widths
        (the diff lives inside a scroll that reserves its scrollbar column), which is exactly why
        one shared literal would be a lie. Before the first layout there is no box to measure,
        and the honest fallback is this pane's CSS `min-width` floor.
        """
        try:
            widget = self.query_one(selector, Static)
        except Exception:
            return CHANGES_MIN_COLS
        parent = widget.parent
        if isinstance(parent, VerticalScroll):
            # A scroll's child never keeps the scrollbar's columns, but while the content still
            # FITS the child is laid out at the full width — so clipping to the child's own box
            # would paint a line the box then cuts without a marker the moment the bar appears
            # (measured live: 39 before, 37 after). Measure the container and reserve the gutter
            # it will use: the same number before and after, still derived from the box.
            # Measured on 8.2.8: `scrollbar_size_vertical` is 2.
            width = parent.content_region.width - parent.styles.scrollbar_size_vertical
        else:
            width = widget.content_region.width
        return width if width > 0 else CHANGES_MIN_COLS

    def _line(self, text: str, selector: str) -> str:
        """Cut one already-safe display line to its widget's real width, marking the cut."""
        return fit(text, self._cols_of(selector))

    def _sections_text(self) -> Text:
        """One line per managed section: its id, its state in a WORD, and the malformed tail."""
        lines = []
        for section in MANAGED_SECTIONS:
            state = self._section_state(section)
            line = Text()
            line.append(_word(section), style="bold")
            line.append(" · ")
            line.append(STATUS_LABELS.get(state, state),
                        style="bold red" if state in ("edited", "ambiguous", "hand-authored") else "")
            lines.append(self._clip(line, "#sections-list"))
        if self.parsed.blocked:
            kinds = ", ".join(f"{finding.kind}@{finding.line}" for finding in self.parsed.findings[:3])
            lines.append(Text(self._line(
                _(" · malformed: {kinds}").format(kinds=_safe(kinds)), "#sections-list"),
                style="yellow"))
        return Text("\n").join(lines) if lines else Text("")

    def _sections_note(self) -> str:
        """The plain sentence under the section list (ruling: explain, do not just display)."""
        return _("nhsd writes only the lines between its own two markers. Everything else in "
                 "{file} stays yours — hand-edit it with Editor.").format(file=self._path.name)

    def _clip(self, line: Text, selector: str) -> Text:
        """Cut ONE display line to its widget's real box, marking the cut (AI-4's rule, §0n).

        `Text.truncate` keeps the spans, so a clipped line still carries its bold section id:
        the cut is honest (`…`), the box is the only measure, and nothing grows to two rows.
        """
        line.truncate(self._cols_of(selector), overflow="ellipsis")
        return line

    def _changes_state(self) -> str:
        """The pane's one-word verdict: what Apply would do, stated without relying on colour."""
        if self.reason:
            return VERDICT_UNREADABLE
        plan = self._pending_plan
        if plan is None:
            return VERDICT_NO_PRESET
        if not plan.ok:
            return VERDICT_REFUSED
        if plan.action == "noop":
            return VERDICT_NOTHING
        return VERDICT_PENDING

    def _changes_head(self) -> Text:
        head = Text()
        head.append(_("Changes to be applied"), style="bold")
        head.append(" · ")
        head.append(self._changes_state())
        return self._clip(head, "#changes-head")

    def _changes_sentences(self) -> Text:
        """One plain sentence per managed section, saying what Apply would do to it.

        PROSE wraps, the DIFF does not: a sentence about a change is allowed to take the rows it
        needs to be read, while a diff line must stay one row per file line or the pane would
        misrepresent what will be written (the same split `ScrollReviewScreen` lives by).
        """
        if self.reason:
            return Text(_REFUSALS.get(self.reason, REFUSAL_UNREADABLE), style="bold red")
        preset = self._effective_preset()
        lines = [Text(self._section_sentence(section, self._pending_plan, preset))
                 for section in MANAGED_SECTIONS]
        return Text("\n").join(lines) if lines else Text("")

    def _section_sentence(self, section: str, plan: Optional[bashrc.Plan],
                          preset: Optional[bashrc.Preset]) -> str:
        """The one sentence for one section, whole-sentenced per direction (the P23 rule)."""
        name = _safe(section)
        if plan is None:
            return _("{section}: pick a preset first — nothing is pending.").format(section=name)
        if not plan.ok:
            if plan.reason == bashrc.REASON_EDITED:
                return _(
                    "{section}: the block was edited by hand, so Apply asks about Overwrite "
                    "before anything is written. Nothing is written yet."
                ).format(section=name)
            return _("{section}: {why}").format(
                section=name, why=_REFUSALS.get(plan.reason, _("nhsd refused this change.")))
        label = preset.label if preset is not None else ""
        if plan.action == "noop":
            return _("{section}: the block already holds the {preset} prompt, so Apply would "
                     "write nothing.").format(section=name, preset=_safe(label))
        if plan.action == "replace":
            return _("{section}: Apply replaces the managed block with the {preset} prompt, "
                     "in place.").format(section=name, preset=_safe(label))
        if plan.action == "create":
            return _("{section}: Apply creates {file} holding only the managed block, "
                     "preset {preset}.").format(section=name, file=self._path.name,
                                                preset=_safe(label))
        return _("{section}: Apply adds the managed block with the {preset} prompt at the end "
                 "of {file}.").format(section=name, preset=_safe(label), file=self._path.name)

    def _changes_body(self) -> Text:
        """The live diff of what Apply would write, or the empty state that teaches the flow."""
        plan = self._pending_plan
        if self.reason or plan is None or not plan.ok or plan.action == "noop":
            return self._changes_empty()
        return self._diff_body(self._pending_diff)

    def _diff_body(self, lines: Sequence[str]) -> Text:
        """`bashrc.diff_lines` output styled by line shape — the §0n renderer discipline.

        No markup strings anywhere near file content: every line is control-stripped (TAB
        survives, because indentation on screen must match the indentation that will be applied)
        and appended as plain text with a style, never as markup. Each line is then cut to the
        widget's own box with the cut marked, and a capped tail is counted and named — never
        silently dropped, never wrapped into a second row (AI-4's rule, docs/ai-integration.md
        §0n, applied to a pane that shows the very diff the confirm modal will).
        """
        body = Text()
        painted = 0
        dropped = 0
        for line in lines:
            if painted >= CHANGES_DIFF_ROWS:
                dropped += 1
                continue
            painted += 1
            plain = _diff_line(line)
            if plain.startswith("+") and not plain.startswith("+++"):
                style = "green"
            elif plain.startswith("-") and not plain.startswith("---"):
                style = "red"
            elif plain.startswith("@@"):
                style = "cyan bold"
            elif plain.startswith(("+++", "---")):
                style = "bold"
            else:
                style = ""
            body.append(self._line(plain, "#changes-lines") + "\n", style=style)
        if dropped:
            body.append(self._line(
                _("… {count} more diff lines not shown").format(count=dropped),
                "#changes-lines") + "\n", style="dim italic")
        if painted == 0:
            body.append(self._line(_("the plan changes nothing in the file"), "#changes-lines"),
                        style="dim italic")
        return body

    def _changes_empty(self) -> Text:
        """The empty state: it teaches the flow, because an empty square teaches nothing.

        PROSE, so it wraps and is never clipped: the pane's clip rule belongs to the DIFF (where a
        wrapped row would misrepresent one file line as two), not to sentences the user has to be
        able to finish reading. Four of them: what is pending, how to make something pending,
        what stands between this pane and a write, and where the file can actually be read or
        hand-edited — the two doors that replaced the deleted source pane.
        """
        out = Text()
        if self.reason:
            out.append(_("The file could not be read, so there is nothing to preview."),
                       style="bold red")
            out.append("\n")
            out.append(_("Reload re-reads it; Editor opens it for hand edits."), style="dim")
            return out
        out.append(_("Nothing is pending."), style="bold")
        out.append("\n")
        out.append(_("Pick a preset, or build one and press Update: the diff of what Apply would "
                     "write appears here, line for line."), style="dim")
        out.append("\n")
        out.append(_("Nothing reaches your file until you confirm a diff like this one. nhsd "
                     "backs the file up first, runs bash -n on the candidate, then writes "
                     "atomically."), style="dim")
        out.append("\n")
        out.append(_("Details shows the whole file. Editor opens it in the app nhsd uses for "
                     "hand edits."), style="dim")
        return out

    # -- BM3: saved overrides (read at mount, written only through the Save door) -------------------

    def _live_config(self):
        """The desktop's live Config, or None — the Editor's access route, copied not reinvented."""
        return getattr(self._desktop, "config", None)

    def _config_service(self):
        """The desktop's ConfigService, or None. The ONLY way this window persists (§6)."""
        return getattr(self._desktop, "config_service", None)

    def _load_saved_overrides(self) -> None:
        """Decode `config.bashrc.overrides` into the working set; drop what will not decode, by name.

        The schema already refused bad entries at boot (`settings._bashrc_overrides`), so this pass
        is the second door rather than the only one: it catches a map that reached the live object by
        some other route (a preset applied in memory, a test seam) and it is where a dropped entry
        becomes a sentence the user actually sees. Every refusal names ITS key and rides the app's
        existing report route (§5: `self.notes` + the notification service), never a silent skip.
        """
        section = getattr(self._live_config(), "bashrc", None)
        raw = getattr(section, "overrides", None)
        if not isinstance(raw, dict) or not raw:
            return
        kept: dict[str, str] = {}
        dropped: list[str] = []
        for preset_id, value in raw.items():
            state = bashrc.override_state_from_str(value)
            if state is None or not isinstance(preset_id, str) or preset_id not in self._preset_ids():
                dropped.append(str(preset_id))
                continue
            template = bashrc.builder_template(**state)
            if not template:
                dropped.append(str(preset_id))  # no segment selected: not a prompt, refuse it by name
                continue
            bools = {key: flag for key, flag in state.items() if isinstance(flag, bool)}
            self.overrides[preset_id] = bashrc.Preset(
                preset_id, bashrc.builder_label(**bools), template)
            kept[preset_id] = bashrc.override_state_to_str(state)
        self.saved_map = dict(kept)
        self.pending_map = dict(kept)
        if dropped:
            message = _("Saved preset entries were unreadable and were skipped: {names}.").format(
                names=_safe(", ".join(sorted(dropped)[:5])))
            self.notes.append(message)
            self._note = message

    @staticmethod
    def _preset_ids() -> tuple[str, ...]:
        """The five shipped ids — the only keys an override may ever address (ruling BM3-b)."""
        return tuple(preset.id for preset in bashrc.PRESETS)

    def unsaved_count(self) -> int:
        """How many preset slots differ from what this window last read or wrote.

        Counted per SLOT (added, changed or cleared), so the number answers "what would Save
        change?" exactly once per preset rather than per field — and zero is a promise that the Save
        door would write nothing.
        """
        keys = set(self.pending_map) | set(self.saved_map)
        return sum(1 for key in keys if self.pending_map.get(key) != self.saved_map.get(key))

    def action_save_presets(self) -> None:
        """The Save door (ruling BM3-a): confirm first, then write the whole map through the ONE
        validate → `ConfigService.save` path the Control Panel uses. Declining writes nothing."""
        if not self.unsaved_count():
            self._note = _("Nothing to save — the saved presets are already what the builder holds.")
            self.last_save = "noop"
            self._paint()
            return
        self._start(self._save_presets_flow())

    def action_restore_presets(self) -> None:
        """Clear the overrides back to the five built-ins and persist the empty map — the same door,
        the same confirm, and still nothing written to `~/.bashrc`."""
        self._start(self._restore_presets_flow())

    async def _save_presets_flow(self) -> None:
        count = self.unsaved_count()
        if not await self._confirm_config_write(
                _("Save presets"),
                _("Save {count} changed preset override(s) to your nhsd config? Your {file} is "
                  "NOT changed — the prompt only lands when you Apply.").format(
                      count=count, file=self._path.name),
        ):
            return
        await self._write_overrides(dict(self.pending_map))

    async def _restore_presets_flow(self) -> None:
        if not await self._confirm_config_write(
                _("Restore built-ins"),
                _("Discard your edited presets and save an empty override map? The five built-in "
                  "prompts come back. Your {file} is NOT changed.").format(file=self._path.name),
        ):
            return
        self.overrides.clear()
        self.pending_map.clear()
        await self._write_overrides({})

    async def _confirm_config_write(self, title: str, question: str) -> bool:
        """The one confirm both config doors ask through — the desktop's own named-decision dialog.

        `ConfirmScreen` is the shipped yes/no door (`y`/`enter` yes, `n`/`esc` no, priority bindings,
        the question names what it will touch); the `_modal_open` latch is BM2's, so a focus return
        mid-question cannot re-read the file underneath the answer. Declining says so and writes
        nothing — the same shape as the Overwrite door's refusal.
        """
        self._modal_open = True
        try:
            yes = await self.app.push_screen_wait(
                ConfirmScreen(title, question, hint=_("y/enter save · n/esc change nothing")))
        finally:
            self._modal_open = False
        if self._torn_down:
            return False
        if not yes:
            self._note = _("Cancelled — nothing was saved.")
            self.last_save = "cancel"
            self.last_op = "cancel"
            return False
        return True

    async def _write_overrides(self, mapping: dict[str, str]) -> None:
        """validate → apply live → `ConfigService.save`, off the loop: the Control Panel's door, §6.

        One validator, never two: the candidate goes through `validate_pair`, the same function that
        guards boot, and ANY warning naming `bashrc.overrides` refuses the whole write (R2's
        whole-pair rule at an interactive door — the boot path drops entries, this door refuses the
        edit, byte-identical to how `keys.map`/`window.sizes` behave). The service's `save()` is the
        only writer of `config.json`; it fsyncs, so it goes to a thread like every other write here.
        """
        service = self._config_service()
        config = self._live_config()
        if service is None or config is None:
            self._note = _("No config service on this desktop — nothing was saved.")
            self.last_save = "refused"
            self.last_op = "refused"
            self._report(self._note, severity="warning")
            return
        accepted, coerced, reason = validate_pair("bashrc", "overrides", mapping)
        if not accepted:
            problem = reason or _("{value} is not a valid bashrc.overrides").format(value=repr(mapping))
            self._note = problem
            self.last_save = "refused"
            self.last_op = "refused"
            self._report(problem, severity="warning")
            return
        setattr(config.bashrc, "overrides", coerced)
        saved = await asyncio.to_thread(service.save)
        if self._torn_down:
            return
        self.last_save = "saved" if saved else "failed"
        self.last_op = "saved" if saved else "refused"
        if saved:
            self.saved_map = dict(coerced)
            self._note = (_("Saved {count} preset override(s) to the config.").format(
                count=len(coerced)) if coerced else _("Saved — no overrides, the built-ins stand."))
        else:
            # The live values applied and the old file is intact: `save()` never truncates (§6).
            self._note = _("saved nowhere — the config file was not written; the presets stay live "
                           "in this window until it is saved again")
            self._report(self._note, severity="error")

    def _build_preset(self) -> None:
        """The ONLY commit door of the builder (ruling B): Update refreshes the OUTPUT preview
        in real time and the file is still untouched — nothing here writes, ever, until Apply
        walks the full pipeline. `last_op = \"built\"` is the test seam that proves it.
        """
        state = self._builder_state()
        template = bashrc.builder_template(**state)
        if not template:
            self._note = _("Select at least one segment — nothing was built; the file was not touched.")
            self.last_op = "refused"
            self._paint()
            return
        preset = self._selected_preset()
        if preset is None:
            self._note = _("Pick a preset first.")
            self._paint()
            return
        # The file must tell the truth to a human grepping it: the block's `preset:` line for
        # a BUILT template says `built: <segments>`, not the stock label the table started
        # from. The id stays the id (the read-back in `_active_preset_index` matches on it).
        # BM3: the same state, in the shape the config stores it, is what a Save would write. The
        # file is still untouched by this door (ruling BM3-a: only Save persists, only Apply lands).
        encoded = bashrc.override_state_to_str(state)
        bool_state = {k: v for k, v in state.items() if isinstance(v, bool)}
        self.overrides[preset.id] = bashrc.Preset(preset.id, bashrc.builder_label(**bool_state),
                                                  template)
        if encoded:
            self.pending_map[preset.id] = encoded
        self.last_op = "built"
        self._note = _("Built — the Output row shows the candidate prompt. Nothing was written yet.")
        self._paint()

    def _builder_name(self) -> Text:
        preset = self._selected_preset()
        if preset is None:
            return Text(_("(no preset selected)"))
        edited = _(" (edited)") if preset.id in self.overrides else ""
        return Text.from_markup("[b]" + _word(_("Builder: {name}")).format(
            name=_word(preset.label)) + "[/b]" + _word(edited))

    def _refresh_builder_name(self) -> None:
        try:
            self.query_one("#builder-name", Static).update(self._builder_name())
        except Exception:  # pragma: no cover - pre-mount
            pass

    def _render_output(self) -> None:
        """Push the Output row (ruling A's full-width preview) — realtime on Update, live on
        selection; it reflects the builder's candidate, it NEVER touches the file."""
        try:
            self.query_one("#output", Static).update(self._output_text())
        except Exception:  # pragma: no cover - pre-mount frames are not faults
            pass

    def _output_text(self) -> Text:
        """The full-width Output preview (ruling A's overflow fix): rendered prompt + template."""
        preset = self._effective_preset()
        out = Text()
        if preset is None:
            out.append(_("Output: (no preset selected)"), style="dim")
            return out
        segments = bashrc.preview_segments(
            preset.template, user=self._sample_user(), host=self._sample_host(), cwd="~/projects"
        )
        out.append(_("Output") + ": ", style="dim")
        for style, chunk in segments:
            out.append(chunk.replace("\n", " ⏎ ") if "\n" in chunk else chunk, style=style)
        compact = self.has_class("compact") or self.has_class("tiny")
        if not compact:
            out.append("\n")
            out.append(_("PS1='{template}' · sample user {user} host {host}").format(
                template=_safe(preset.template), user=_safe(self._sample_user()),
                host=_safe(self._sample_host())), style="dim")
        return out

    def _open_details(self) -> None:
        """The read-only whole-file door — the only in-app view of the file since BM4."""
        body = [_safe(line) for line in (self.text or "").splitlines()[: SOURCE_INLINE_LINES * 2]]
        if not self.text:
            body = [_REFUSALS.get(self.reason, REFUSAL_UNREADABLE) if self.reason
                    else _("(no file yet)")]
        findings = [f"{finding.kind} · line {finding.line} · {_safe(finding.detail)}"
                    for finding in self.parsed.findings]
        head = Text.from_markup(
            "[b]" + _word(_("Your {file} — nhsd edits your lines only when you direct it").format(
                file=self._path.name)) + "[/b]"
        )
        note = ""
        if findings:
            note = _("findings: {kinds}").format(kinds=", ".join(
                f"{finding.kind}@{finding.line}" for finding in findings[:6]))
        lines = (["— findings (report only, nothing is auto-fixed) —", *findings, ""]
                 if findings else []) + body
        self._start(self._show(head, note, lines))

    async def _show(self, head: Text, note: str, lines: Sequence[str]) -> None:
        self._modal_open = True
        try:
            await self.app.push_screen_wait(ScrollReviewScreen(head, note, lines, confirm=False))
        finally:
            self._modal_open = False
        self.last_op = "details"

    # -- the status/paint layer ---------------------------------------------------------------------

    def _status_text(self) -> Text:
        status = Text()
        if self._busy:
            status.append(_("working…"), style="bold")
            return status
        if self.reason:
            status.append(_REFUSALS.get(self.reason, REFUSAL_UNREADABLE), style="bold red")
            return status
        status.append(f"{self._path.name}: ", style="dim")
        state = self._section_state(bashrc.PROMPT_BLOCK)
        status.append(STATUS_LABELS.get(state, state),
                      style="bold red" if state in ("edited", "ambiguous", "hand-authored") else "")
        if self.parsed.blocked:
            kinds = ", ".join(f"{finding.kind}@{finding.line}" for finding in self.parsed.findings[:3])
            status.append(_(" · malformed: {kinds}").format(kinds=_safe(kinds)), style="yellow")
        # Ruling E, persistent half: the OFF state rides the banner line itself — an operation
        # note in the second row must never hide "there is no mouse here".
        if mouse_note(os.environ.get("TERM", "")) == "none":
            status.append(_(" · mouse off"), style="bold yellow")
        # BM3 (ruling BM3-a): the window states its persistence truth on the banner line itself —
        # how many slots differ from what it last read or wrote, and once they match, what is
        # saved. Closing without saving therefore loses edits HONESTLY: the row said so the whole time.
        pending = self.unsaved_count()
        if pending:
            status.append(_(" · {n} unsaved").format(n=pending), style="bold yellow")
        elif self.saved_map:
            status.append(_(" · {n} saved").format(n=len(self.saved_map)), style="green")
        second = _safe(self._note) if self._note else self._mouse_line()
        status.append("\n" + second, style="cyan" if self._note else "dim")
        return status

    def _mouse_line(self) -> str:
        term = os.environ.get("TERM", "")
        note = mouse_note(term)
        if note == "none":
            return _("mouse support is off (TERM {term} has no mouse entry) — use the keyboard "
                     "accelerators shown").format(term=_safe(term or "unset"))
        if note == "unknown":
            return _("mouse support: terminfo unreadable — if clicks do nothing, use the "
                     "accelerators shown")
        return _("mouse: terminfo {term} reports mouse events; if clicks do nothing, your "
                 "emulator is not forwarding them — use the accelerators shown").format(
                     term=_safe(term))

    def _paint(self) -> None:
        """Push state to the widgets. Every path that mutates facts ends here; widgets diff.

        `_render_sections` runs first because it is what refills the memo behind
        `_section_state`/`_refresh_pending`: painting the status line before it would answer the
        block state from the PREVIOUS load (the bug this ordering exists to avoid).
        """
        if self._torn_down:
            return
        try:
            self._render_sections()
            self.query_one("#status", Static).update(self._status_text())
            self._render_backups()
            self._render_output()
            self._refresh_builder_name()
            self._render_changes()
            self.query_one("#hints", Static).update(self._hints_line())
        except Exception as error:  # noqa: BLE001 - a lost frame must never raise at the user (§6)
            LOG.debug("bashrc repaint degraded: %s", error)
        self._fold()

    def _render_sections(self) -> None:
        try:
            self.query_one("#sections-list", Static).update(self._sections_text())
        except Exception:  # pragma: no cover - pre-mount frames are not faults
            pass

    def _render_changes(self) -> None:
        """Push the pending-changes pane: head, per-section sentences, diff or empty state."""
        self._refresh_pending()  # memoised: unchanged facts cost nothing, changed ones re-plan
        self._render_changes_head()
        for widget_id, text in (("#changes-sentences", self._changes_sentences),
                                ("#changes-lines", self._changes_body)):
            try:
                self.query_one(widget_id, Static).update(text())
            except Exception:  # pragma: no cover - pre-mount frames are not faults
                pass

    def _render_changes_head(self) -> None:
        try:
            self.query_one("#changes-head", Static).update(self._changes_head())
        except Exception:  # pragma: no cover - pre-mount frames are not faults
            pass

    def _render_backups(self) -> None:
        try:
            list_view = self.query_one("#backups", OptionList)
        except Exception:
            return
        list_view.clear_options()  # 8.2.8: the method is clear_options(), there is no clear()
        for backup in self.backups:
            list_view.add_option(Option(_word(f"{_backup_when(backup.name)} · {human_bytes(backup.size)}")))

    # -- reporting (§5: the notification route; the history keeps it) ------------------------------

    def _refuse(self, plan: bashrc.Plan) -> None:
        message = _REFUSALS.get(plan.reason, _("nhsd refused this change. Nothing was changed."))
        if plan.reason == bashrc.REASON_BLOCKED_FILE and plan.findings:
            kinds = ", ".join(f"{finding.kind}@{finding.line}" for finding in plan.findings[:4])
            message = f"{message} ({_safe(kinds)})"
        self._note = message
        self.last_op = "refused"
        self._report(message, severity="warning")

    def _report(self, message: str, *, severity: str = "info") -> None:
        self.notes.append(message)
        poster = getattr(self._desktop, "post_exit", None)
        if callable(poster):
            poster(message, title=_("BashRC Manager"), severity=severity, source="bashrc")
            return
        with contextlib.suppress(Exception):  # standalone mounts keep the note, not a crash
            self.app.notify(message, title=_("BashRC Manager"),
                            severity="warning" if severity == "warning" else "information",
                            markup=False)


__all__ = [
    "BashrcView", "ScrollReviewScreen", "OverwriteScreen", "SOURCE_INLINE_LINES",
    "CHECK_TIMEOUT_SECONDS", "MIN_WINDOW", "MIN_CONTENT", "CHANGES_MIN_COLS",
    "CHANGES_DIFF_ROWS", "MANAGED_SECTIONS", "FOLD_CLOSED", "FOLD_OPEN", "Section",
    "layout_budget", "mouse_note",
    "REFUSAL_UNKNOWN_PRESET", "REFUSAL_CHANGED", "REFUSAL_EDITED", "REFUSAL_HAND_AUTHORED",
    "REFUSAL_BLOCKED", "REFUSAL_NOT_UTF8", "REFUSAL_BINARY", "REFUSAL_TOO_LARGE",
    "REFUSAL_UNREADABLE", "REFUSAL_BACKUP", "REFUSAL_WRITE", "REFUSAL_ABSENT",
    "REFUSAL_BAD_RANGE", "REFUSAL_INSIDE_MANAGED", "REFUSAL_FOREIGN", "REFUSAL_UNSAFE_TEMPLATE",
    "STATUS_LABELS",
]
