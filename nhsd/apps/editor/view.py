"""The editor window (§11 P6: open/edit/save, dirty flag, atomic save, unsaved-changes prompt).

Rules this file exists to satisfy, each with its mechanism named:

* **I/O is never on the event loop** (§8): reads and writes go through `FileService` inside
  `asyncio.to_thread` hops from a worker. The *document* side of opening — handing a big string to
  `TextArea` — is chunked, because Textual 8.2.8's document build is O(document) per call and the
  §11 P6 gate is a 5 MB file staying responsive; feeding 256 KB at a time with `await`s between
  chunks keeps every single stall small and lets the loop paint, take keys and run timers mid-load.
* **Saving is atomic** (§6/§11 P6): `save_document` writes a temp file in the destination directory,
  fsyncs it, takes the original's permissions, and `os.replace`s — the view never truncates anything.
* **Dirty is visible, and closing a dirty editor needs an explicit decision** (§11 P6): the status
  line carries the modified marker, and `close_requested()` is the hook `WorkspaceScreen` consults
  on every close path (`ctrl+w`, the title-bar `x`, the taskbar) before `WindowManager.close` runs.
  The decision itself — Save / Don't Save / Cancel — is a `ChoiceScreen` from the existing dialog
  framework; cancel leaves the window exactly as it was, and a *failed* save also leaves it open.
* **UTF-8, preserved** (§11 P6): strict decode on open (an invalid file is refused rather than
  mangled and re-saved broken), and a CRLF file is normalised for editing and restored on save —
  round-trip tested.

§11 Phase A adds live spellcheck on the same rules — the design lives in
`docs/ai-integration.md`. Every edit schedules one debounced, bounded, one-shot `hunspell -l`
through `LauncherService` (the desktop's only process parent, §5); misspellings come back as
character spans and render through `EditorTextArea.get_line`, Textual 8.2.8's documented
stylizing seam (no render-path patch, no new widget). `f8` asks suggestions for a misspelling at
the cursor — free at both layers (checked against 8.2.8's `TextArea.BINDINGS`, which take
f6/f7 but not f2/f8, and no desktop chord owns f8; the IDE's f8 lives inside the IDE view only,
so the two apps' windows never compete) — and rides the existing `ChoiceScreen` dialog family.
The controls are the Control Panel's `editor` category (`settings.EditorSettings`: `spellcheck`,
`spellcheck_dictionary` — the pair moved there from the AI category, because dictionary checking
is an editor behaviour, not an AI provider), read live: toggling `spellcheck` off removes the
squiggles from an *open* window through `config.changed`, no restart. No hunspell, no
dictionaries, no tmpfs, a wrong dictionary name, a stalled child — every one degrades to no
squiggles plus one status word, never an exception, never a dialog, never a blocked loop (§8).

§11 Phase B1 adds the **local AI chat panel** on the same rules, with `services/ai.py` as the
transport (stdlib `urllib.request`, one POST, no streaming — design in `docs/ai-integration.md`
§0c). `f9` — app-local, free at both layers, the same chord family as f2/f8 — toggles a shared
`widgets/ai_chat.py` region inside this window: one prompt field, one response pane, and exactly
`Insert` and `Clear`. Requests run on an exclusive worker group (`editor-ai`) over
`asyncio.to_thread`, so no socket is ever touched from the loop; a second submit while a request
is in flight is ignored, a second `f9` closes the panel mid-request, and closing the *window*
cancels the worker (the request thread itself is bounded by the service's socket timeout — B1
spawns no process, so there is no child to reap, only a thread that always ends). `Insert` places
the answer through `TextArea.insert` — the same edit door typing uses — so it dirties, repaints
and **undoes as one step**, at character offsets that hold for multibyte text. Below the panel's
own floor the toggle declines and says *widen the window*; if the assistant is off or the endpoint
silent, the panel still opens and says exactly why in one line. Nothing — prompt, answer, URL
credentials — is ever written to disk or logged.

§11 Phase B2 added **inline AI edits** (invariants and record: `docs/ai-integration.md` §0f)
and §11 Phase E moved their presentation into the docked region below without touching one of
the invariants. `f5` — free at every layer the key travels through, wire-verified over a real
pty at `TERM=xterm` before it was bound — opens the region in inline mode; Enter in its
instruction field captures the target AT SEND TIME: the live selection, or when the cursor is
collapsed (`selection.start == selection.end`; the TextArea has no `has_selection`), the
cursor line ± `ai.inline_context_lines`, hard-cut at `services.ai.MAX_INLINE_CONTEXT_CHARS`
with the range end cut alongside the text. The request runs on its own exclusive worker
(`editor-ai-inline`) through `AiService.inline_edit` — the SAME transport doors as chat, one
system message (the user's `ai.inline_instruction`) plus the range framed as data,
`options.num_predict`, the inline 60 s bound — over `asyncio.to_thread`, so the editor stays
fully usable while the model works. The answer is **never** inserted automatically:
`extract_replacement` strips a markdown fence if the model wrapped one, and what remains is
the unified diff (`difflib`, stdlib) painted IN-REGION with real `Apply`/`Reject` buttons
plus `a`/`r` priority keys while the region holds the keyboard — key and button post the same
message into the same handler. `esc` closes; the same `f5` closes; opening `f9` switches modes
and cancels the other mode's in-flight worker by exact group. Apply re-checks the revision pin
(hash of the whole document + range + buffer identity, taken at send) against the live buffer
and REFUSES on any drift; unchanged, it runs through `TextArea.replace` behind a history
checkpoint — one `Edit`, **one undoable step**, dirty like a keystroke. A parked answer dies at
the worker gate if the window closes, the mode switches, or the buffer moves; failures and
timeouts land as notifications, never as crashes, and the timeout line names the realistic
local cause ("model did not respond in time — it may be loading; try again").

§11 Phase E is the region itself: `widgets/ai_region.py` docks RIGHT of the text, ONE column
(`REGION_MIN_COLS` is its FLOOR; since AI-4 the dock is `width: 35%` above that floor, so a
wider window is a wider dock) hosting both modes — f5 inline, f9 chat, same key closes, the
other's worker cancelled by exact group on a switch. The dock steals COLUMNS, never rows: the
text area keeps its exact height whatever the region does (the below-dock squeeze this chunk
retires), and below the floors (`AI_REGION_MIN_COLS × AI_REGION_MIN_ROWS`, §14's 80×24 desktop
can always dock) opening refuses with one notification and the layout never moves. The
blank-control rule the E investigation earned: every visible control of the region keeps a
readable label at every width it can appear at — the button row owns the FULL three-row Button
box, and a control that cannot show its name is hidden, never clipped (`tests/test_ai_region.py`).

The MENU BAR CHUNK (2026-12-06) adds the window's one-row strip — `widgets/menubar.py`, the
shared-widget seat `ai_region.py` established — with `File / Edit / View / AI` as
mouse-clickable chips and `f12` as the keyboard door (chosen by a live key inventory, not
memory: f12 is bound nowhere in nhsd, consumed by no framework widget nor `TextArea`, and a
bare classic-wire sequence — `ESC[24~`, the same table family as the proven f5/f9 — while
`ctrl+p` turned out to be Textual's injected command-palette key and every other classic
control byte is claimed; development-notes 2026-12-06). Every menu entry calls an EXISTING
action door — the same `method` the shipped chord runs (this view's `action_*`, or the
focused text area's for copy/paste/undo/redo) — and every chord the sheet prints is read
back out of the live `BINDINGS` tables (`menu_tables()`), never retyped. Keyboard: f12
opens/closes, `↑`/`↓` walk entries, `←`/`→` walk menus, `enter` runs, `esc` closes; the
sheets are overlays (`MenuOverlay`, the IDE Shortcuts panel's dismissal pattern adapted —
an outside press lands on the sheet and means only "close", never a click through to the
text or a dock button beneath), and EVERY close path runs chunk F's ONE shared hand-back
before the overlay goes dark: the keyboard returns to the text input, no key is swallowed,
no focus is parked in a hidden widget — structurally reinforced because the focusable piece
is the always-visible strip itself, so the overlay never holds the keyboard to lose. The
strip costs the body one row: the region-open floor grows 14 → 15 rows and the editor's
`default_size` 76×18 → 76×19 so the text keeps its 13 rows and the default keeps a margin
over the floor; the WM's global `CHROME_ROWS`/`MINIMUM_SIZE` are untouched (§2's cap still
holds: three files, the widget lives in `widgets/`). Below the measured titles' width the
strip collapses to a single `Menu` chip — whole labels or absent, never a truncated word —
and it is never hideable: the menu is always one click or `f12` away.

Keys (also on the hint line): `ctrl+o` open, `ctrl+s` save, `ctrl+j` save as
(`ctrl+shift+s` also answers on kitty-protocol terminals; classic control bytes cannot express
Ctrl+Shift+letter — §0 P6 addendum). `f12` opens the menu bar (the strip lists the rest by the
chords they run). `ctrl+s` is the
editor's while the editor has focus and still the desktop's System-app key everywhere else (§14's
confirmed bindings are untouched; the palette opens System either way). `f2` toggles **word wrap** —
`TextArea`'s own `soft_wrap` reactive, unbound at both layers (checked against 8.2.8's
`TextArea.BINDINGS`, which take f6/f7 but not f2 — its f5 is a commented-out `select_word`), so it
bubbles from the text area like the search chords do; the status line carries the `wrap` marker
while it is on.

§11 P18 adds single-buffer search on the same rules. Go to line (`ctrl+home`), find / find-next
(`ctrl+/`, `ctrl+^`), find-previous (`ctrl+]`) and replace (`ctrl+end`) — every one a classic
control byte or an xterm `1;5` sequence the terminal really sends (verified on the real pty at
both required `TERM`s), and none owned by the focused `TextArea`, so each *bubbles* to this view the
way `ctrl+s` does — no priority, and ordinary typing is untouched. Search is **literal and
case-sensitive**; there is **no regex** (§9: a user pattern is unbounded backtracking on one core —
the decision is recorded in the phase note). Find and go-to only move the cursor/selection, so they
never `Changed` and never dirty; a *replacement* runs through `TextArea.replace`, so it dirties
exactly like a keystroke, and a replacement that changes nothing (empty query, or replacement equal
to the query) is skipped and leaves the buffer clean. Replace-all runs in bounded, resumable hops
inside `EditorTextArea.batch()` so the loop stays alive on a 5 MB buffer. The query and replacement
are data end to end — never markup (every report is `markup=False`, the status escapes), never an
expression to evaluate (§9). Search reads the adapter's line store, never the whole-document join.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, replace as dataclass_replace
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Union

from rich.markup import escape
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.dom import NoScreen
from textual.selection import Selection
from textual.widgets import Static
from textual.worker import NoActiveWorker, get_current_worker

from nhsd.apps.editor.text_area import EditorTextArea, find_backward, find_forward, plan_replacements
from nhsd.services import spellcheck
from nhsd.services.ai import (
    AiErrorKind,
    AiService,
    AiState,
    InlineTarget,
    extract_replacement,
    plan_inline_target,
    revision_pin,
)
from nhsd.services.files import DocumentSave, FileService
from nhsd.services.notify import Severity
from nhsd.settings import AiSettings, EditorSettings
from nhsd.shell import actions
from nhsd.util import osc52
from nhsd.util.i18n import _, ngettext
from nhsd.util.text import fit, strip_control
from nhsd.widgets.ai_chat import AiChatPanel
from nhsd.widgets.ai_region import (
    MODE_CHAT,
    MODE_INLINE,
    REGION_INLINE_MIN_ROWS,
    REGION_MIN_COLS,
    AiRegion,
)
from nhsd.widgets.dialog import ChoiceScreen, PromptScreen
from nhsd.widgets.menubar import (
    MENUBAR_ROWS,
    MenuBar,
    MenuOverlay,
    MenuRow,
    MenuSheet,
    chord_display,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.wm.window import Window

#: Spellcheck's failure paths are §6 degradations, not crashes — but a degraded editor should say
#: *why* to anyone reading the log, the same way `services/spellcheck.py` records snapshot faults.
LOG = logging.getLogger("nhsd.editor")

#: Bytes handed to the document per worker hop. Measured on the §11 P6 gate file (5 MB, 314k lines):
#: a hop costs roughly its byte share of the ~2.4 s build, so 128 KB keeps every single stall far
#: inside Textual's own 500 ms "slow" boundary while ~40 hops keep the load visibly alive rather
#: than one multi-second freeze. 256 KB hops measured worse on both counts.
FEED_CHUNK_BYTES = 128 * 1024

#: §11 P18: how many document lines a replace-all hop rewrites at once. Measured on the same gate
#: file: replacing *every* occurrence of a token present on ~1 in 3 of 314k lines (the pathological
#: shape — 104,858 replacements) completes in ~1.6 s with the event loop's p95 overshoot at ~26 ms
#: (max hop ~370 ms) inside `EditorTextArea.batch`, because a whole-line run replaces with the same
#: line count and so never shifts the rows below. 2048 keeps every hop well inside the boundary;
#: bigger windows trade hop count for a taller worst-case stall (4096 measured ~53 ms p95 / ~53 ms
#: max but only a handful of samples to prove it), smaller ones just spend more time.
FIND_WINDOW_LINES = 2048

#: The three answer shapes a replace dialog offers. `ChoiceScreen` data, not a new framework.
#: §11 P21: the third element is the displayed label (marked); `all`/`one`/`cancel` and the
#: answer letters are dialog values/keys and stay machine-spelling.
REPLACE_CHOICES: tuple[tuple[str, str, str], ...] = (
    ("all", "a", _("Replace all")),
    ("one", "r", _("Replace next")),
    ("cancel", "c", _("Cancel")),
)

#: §11 P7: the most buffer text the session file may carry. The session file has its own size cap
#: in `services/session.py`; this is the per-window one — big enough for the config file, the
#: notes, the dotfiles an editor window actually holds, small enough that the JSON write stays in
#: §8's "over 1 ms is slow I/O" budget. Beyond it a dirty buffer is honestly reported as
#: un-restorable (the close and quit vetoes name it) rather than silently truncated into the
#: session. `save_state` bounds the *measurement* the same way: the document's cached size product
#: is the gate that decides whether reading the text is cheap enough to be worth asking.
SESSION_TEXT_CAP = 64 * 1024

# -- §11 Phase A: spellcheck cadence and bounds ---------------------------------------------------
#
# The design (docs/ai-integration.md) is a *one-shot* `hunspell -l` per settled pause, run through
# the launcher's batch path (stdin=DEVNULL — hence the tmpfs snapshot file as the argument). Nothing
# here blocks the loop: the check lives in a worker, debounced, bounded, and it always degrades to
# "no squiggles" — never a freeze, never an exception (§8).

#: How long the view waits after the last edit before checking, so a typing burst is one spawn and
#: not one per keystroke. A worker `exclusive=True` on a named group gives "latest wins" for free.
SPELL_DEBOUNCE_SECONDS = 0.30

#: Hard ceiling on a check's character count. hunspell over a 20 MB all-misspelled file is ~5.8 s
#: (measured 2026-11-29, ≈ 3.4 MB/s worst case), so a 512 KB snapshot bounds even the pathological
#: child at well under a second's work off-loop; real prose runs far faster. Past this size the
#: editor checks nothing and says so in one status word — bounded work (§8), and a few hundred KB
#: of prose is what a human actually wants squiggle-checked. Ceiling, not a promise.
SPELL_MAX_CHARS = 512 * 1024

#: A child that has not finished by now is killed and the check yields nothing. The measured worst
#: case at SPELL_MAX_CHARS is a fraction of this; the timeout is purely the stall guard (§8: a
#: stalled process must never touch the UI). The launcher's SIGKILL-on-parent-death is the backstop.
SPELL_TIMEOUT_SECONDS = 3.0

#: One dirty marker, one colour, in every window of every size (§14: colour is never the *only* cue,
#: so the word "modified" is written out, not just a dot).
DIRTY_MARK = "[red]● " + _("modified") + "[/red]"
CLEAN_MARK = "[green]○ " + _("saved") + "[/green]"

# -- §11 Phase E: the right-docked AI region's floors --------------------------------------------
#
# The region docks RIGHT of the text: it takes COLUMNS from the editor, never rows (the
# vertical-squeeze defect this chunk exists to retire). Two floors, both derived, both tested:
#   * width: `REGION_MIN_COLS` (40 — the docked column's FLOOR, sized by the controls it must
#     always show whole: two 16-column Buttons + margin = 33 ≤ 38 usable at the floor) for the
#     region PLUS the window layer's own content minimum (32, `wm/geometry.MINIMUM_SIZE` — §14's
#     32×8, imported HERE as an arithmetic constant by the same no-cycle rule `shell.layout`
#     follows) for the editor that remains. Below the sum, opening refuses and the layout never
#     moves. AI-4 (2026-12-30) made the dock proportional — `width: 35%` with this figure as its
#     `min-width` — so the sum is the FLOOR of the window the dock can open in, not its width:
#     a wider window gets a wider dock and a wider remaining editor.
#   * height: `REGION_INLINE_MIN_ROWS` (13 since AI-2 — the inline body, including the button
#     row's FULL three rows: clipping a Button into a one-row band is the blank-control defect,
#     measured in the E investigation; AI-2's multi-line composer cost +1, named in
#     widgets/ai_region.py) plus the status+hint pair the column shares the view with.
# 72×16 is reachable inside §14's 80×24 desktop floor — and EQUALS the editor's default
# 76×19 window's content rows exactly (19 − CHROME_ROWS 3): zero slack, owner-ruled and
# PINNED by `tests/test_ai_region.py::RegionFloorsTest`, so the next body row fails a test
# instead of silently breaking first-use docking on a default window.

#: The WM's window-content minimum (§14's 32×8, literally `wm/geometry.MINIMUM_SIZE[0]`),
#: restated as a bare number because apps must not import the WM at scale — the two spellings
#: are pinned equal by `tests/test_ai_region.py` (the `shell.layout`/`geometry.py` split's
#: discipline, applied a third time).
_WM_MIN_COLS = 32

#: Minimum VIEW content columns/rows for the region to open (the test pins the arithmetic
#: against both sources it is made of, so a drift in either is caught). The MENUBAR_CHUNK
#: adds the menu strip's row to the HEIGHT budget: the row costs the body what the status
#: and hint rows cost it — one row off the band the dock shares with the text — and the
#: floor grows with it (14 → 15). The WM's global `CHROME_ROWS` is NOT touched: geometry.py
#: forbids redesigning the geometry system around a new number; this is the editor's own
#: accounting of its own body rows, and `MENUBAR_ROWS` is imported from the widget that
#: paints the row, so the promise and the paint cannot drift apart.
AI_REGION_MIN_COLS = REGION_MIN_COLS + _WM_MIN_COLS
AI_REGION_MIN_ROWS = REGION_INLINE_MIN_ROWS + 2 + MENUBAR_ROWS

def parse_position(text: str) -> Optional[tuple[int, Optional[int]]]:
    """Parse a user-typed `line` or `line:col` into 1-based (line, column|None), else None.

    §11 P18: this is the *only* place the goto input is interpreted, and it accepts nothing that
    is not digits with one separator. Empty, whitespace-only, `0`, a negative, a non-digit, or a
    second separator all return None — the caller reports "not a line number" and does not move,
    so no malformed input can reach the (clamping) cursor or spin a loop. The values are
    user-facing 1-based; `EditorView` converts to Textual's 0-based (row, column) at its edge.
    """
    raw = text.strip()
    if not raw:
        return None
    line_part, sep, col_part = raw.partition(":")
    if not sep:
        line_part, sep, col_part = raw.partition(",")
    line_part = line_part.strip()
    if not line_part.isdigit() or not line_part.isascii():
        return None
    line = int(line_part)
    if line < 1:
        return None
    if not sep:
        return (line, None)
    col_part = col_part.strip()
    if not col_part.isdigit() or not col_part.isascii():
        return None
    column = int(col_part)
    return (line, column if column >= 1 else None)


#: The unsaved-changes dialog's three answers, affirmative first (§11 P6: "Save / Don't Save / Cancel").
CLOSE_CHOICES: tuple[tuple[str, str, str], ...] = (
    ("save", "s", _("Save")),
    ("discard", "d", _("Don't Save")),
    ("cancel", "c", _("Cancel")),
)

#: §11 P14: the same three-way decision, worded for an **open** that arrives from outside the
#: window. "Don't Save" is the close question's phrasing; here the alternative to saving is
#: discarding *this* buffer to take *that* file, and it must read that way.
OPEN_CHOICES: tuple[tuple[str, str, str], ...] = (
    ("save", "s", _("Save first")),
    ("discard", "d", _("Discard")),
    ("cancel", "c", _("Cancel")),
)

HINT = (
    "[dim]"
    + _(
        "ctrl+o open · ctrl+s save · ctrl+j save as · ctrl+c copy · ctrl+x cut · "
        "ctrl+/ find · ctrl+] next · ctrl+6/^ prev · ctrl+end replace · ctrl+home goto · "
        "f2 wrap · f5 ai edit · f8 spell · f9 ai chat"
    )
    + "[/dim]"
)

# -- MENU BAR CHUNK: the menu table, and chords DERIVED from the binding tables -----------------
#
# Every item names ONE existing action door — the same `action_*` method the shipped chord
# already runs (`view.py`'s own BINDINGS, or the focused `TextArea`'s for the edit keys the
# text widget owns). The menu adds no behaviour: it is another way to press a key that
# already works, the IDE Shortcuts panel's rule restated (§1: report up, decide here).
# Anything the editor has no door for is OUT OF SCOPE and stays out: a New-buffer command
# (the editor is one-file-by-design; `action_new` exists in the IDE app, not here),
# maximise (implemented, deliberately unbound — `test_architecture` pins that ruling),
# font/zoom, tabs, theme — each would be a new feature, not a menu.
#
# The chord column is never typed here: `menu_tables()` reads each entry's key back out of
# the real `BINDINGS` list it belongs to (`_first_chord`), through `widgets.menubar.chord_display`'s
# renames, so a rebound key renames the sheet line and a deleted binding leaves an empty
# chord — the sheet cannot advertise a chord the app does not answer (`tests/test_menubar.py`).
MENU_MENUS: tuple[tuple[str, tuple[tuple[str, str, str], ...]], ...] = (
    (_("File"), (
        ("open_prompt", _("Open…"), "view"),
        ("save", _("Save"), "view"),
        ("save_as", _("Save As…"), "view"),
        ("close_window_request", _("Close window"), "view"),
    )),
    (_("Edit"), (
        ("cut_guarded", _("Cut"), "view"),
        ("copy", _("Copy"), "area"),
        ("paste", _("Paste"), "area"),
        ("undo", _("Undo"), "area"),
        ("redo", _("Redo"), "area"),
        ("find_prompt", _("Find…"), "view"),
        ("find_next", _("Find next"), "view"),
        ("find_previous", _("Find previous"), "view"),
        ("replace_prompt", _("Replace…"), "view"),
        ("goto_prompt", _("Go to line…"), "view"),
    )),
    (_("View"), (
        ("toggle_wrap", _("Word wrap"), "view"),
        ("spell_suggest", _("Spelling"), "view"),
    )),
    (_("AI"), (
        ("inline_ai", _("Inline edit"), "view"),
        ("toggle_ai", _("AI chat"), "view"),
    )),
)


def _first_chord(bindings, action: str) -> str:
    """The binding a menu entry mirrors, as display text — "" when nothing binds it.

    Two selectors, both principled: a `shift` sibling loses while a plain match exists
    (classic control bytes cannot carry Ctrl+Shift+letter — §0 P6; the menu only ever
    shows what plain SSH can send), and the first table match wins otherwise, the same
    deterministic rule `shell/actions.py:binding_lines()` uses for repeated keys.
    """
    matches = [b.key for b in bindings if getattr(b, "action", "") == action]
    if not matches:
        return ""
    plain = [k for k in matches if "shift+" not in k] or matches
    return chord_display(plain[0])


def menu_tables() -> tuple:
    """`MENU_MENUS` with the derived chord inserted: items as `(action, label, chord, target)`.

    Read once per compose from the live class tables — the widgets receive data, they never
    reach into the app (§1: presentation upward only), and the derivation lives with the
    bindings it derives from.
    """
    return tuple(
        (title, tuple(
            (action, label,
             _first_chord(EditorView.BINDINGS if target == "view"
                          else EditorTextArea.BINDINGS, action),
             target)
            for action, label, target in items))
        for title, items in MENU_MENUS
    )


@dataclass(frozen=True)
class _InlineEntry:
    """One parked inline-AI request: what was asked, where, and the coherence stamp.

    Pure record, no behaviour — `replacement` is empty until an answer lands and extraction
    fills it. The `pin` is `services.ai.revision_pin` over (buffer identity, whole-document
    text, range) at capture time; `apply` recomputes it against the live document and refuses on
    ANY difference (§11 B2: re-invoke, never re-anchor). Frozen because a proposal whose
    coordinates could drift after review would make the review a lie.
    """

    token: int
    target: InlineTarget
    pin: str
    instruction: str
    #: The caret at CAPTURE time (Phase F): reject and a plain close restore it; a successful
    #: apply supersedes it with the end of the applied edit. Frozen, like every coordinate here.
    cursor: tuple[int, int]
    replacement: str = ""


def _edit_end_location(start: tuple[int, int], replacement: str) -> tuple[int, int]:
    """The coordinate just AFTER an applied edit: the end of `replacement`'s last line.

    One line: same row, `start` column + length. Many: `start` row + newline count, column
    = the last line's length. Character coordinates, matching `Document`/`cursor_location`
    everywhere else in this view (multibyte-safe the same way B1's insert seam is).
    """
    lines = replacement.split("\n")
    if len(lines) == 1:
        return (start[0], start[1] + len(lines[0]))
    return (start[0] + len(lines) - 1, len(lines[-1]))


class EditorView(Vertical):
    """One file buffer in a desktop window, with the decision path for closing it."""

    window_title = _("Editor")

    DEFAULT_CSS = """
    EditorView {
        width: 1fr;
        height: 1fr;
    }
    /* §11 Phase E: text and AI region share the COLUMNS of one band; the status and hint
       rows keep their vertical place whatever the region does. Area width 1fr means the
       editor simply gets narrower — it never loses a row to the dock.
       MENU BAR CHUNK: the body's DOM DEPTH deliberately stays what E/F measured — area →
       #editor-main → EditorView. The E settle chain (`area.call_later → view.call_later`)
       only ever outlasts the bubbled `Changed` messages while that hop count holds; wrapping
       these rows in a new container added a third bubbling hop, a late `Changed` landed
       after `_load_settled`, and a freshly opened buffer lied "modified" (reproduced: the
       region's own clean-settle pin failed with the wrapper). The strip is a SIBLING row
       and the dismissal overlay is an absolute sibling the view positions at runtime, so
       the settle machine keeps the exact pump shape its fix was written for. */
    EditorView > #editor-main {
        width: 1fr;
        height: 1fr;
    }
    #editor-main > EditorTextArea {
        width: 1fr;
        height: 1fr;
    }
    EditorView > #editor-status {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    EditorView > #editor-hint {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    EditorView.dirty > #editor-status {
        text-style: bold;
    }
    """

    # The printables and cursor keys stay with the TextArea; these chords are unbound by it
    # (checked against 8.2.8's `TextArea.BINDINGS`), so they resolve from the focused text area up
    # to this view — no `priority` needed. Since C2 (R1) the freed global chords (`ctrl+s`,
    # `ctrl+g`, …) answer to nothing outside this window; inside it they stay the editor's own.
    BINDINGS = [
        # `ctrl+w` is the WM's close key, but `TextArea` binds the same chord to cut-word-left and
        # the focused child would win the normal chain (measured on a real pty: the close simply
        # never fired from the editor). A *priority* binding on the view beats the focused child's
        # (the same mechanism dialog.py's esc-cancel relies on) and posts the window's own close
        # message — the single path §1 mandates, not a second one.
        Binding("ctrl+w", "close_window_request", _("Close"), priority=True),
        Binding("ctrl+s", "save", _("Save")),
        # Save As is `ctrl+j` (0x0A — a distinct classic control byte), *not* ctrl+shift+s: an
        # ordinary Ctrl+letter+Shift is unrepresentable when the terminal only sends control bytes
        # (§0 P6 addendum: the pty run caught the key that pilot.press had blessed). ctrl+shift+s
        # still works on kitty-protocol clients, so both are bound.
        Binding("ctrl+shift+s", "save_as", _("Save As")),
        Binding("ctrl+j", "save_as", _("Save As")),
        Binding("ctrl+o", "open_prompt", _("Open")),
        # §11 P9: `ctrl+x` belongs to the TextArea (cut), but cut copies *after* deleting — an
        # oversized selection would leave the buffer for a clipboard that refused it. The view
        # reclaims the chord (priority, the delivered `ctrl+w` mechanism) to ask the size question
        # first; every other part of the cut stays the text widget's own.
        Binding("ctrl+x", "cut_guarded", _("Cut"), priority=True),
        # §11 P18 — find / replace / go-to-line. Chosen the P6/P15 way (check the wire, then bind
        # the parsed name), not muscle memory. C2 ruling R5 re-homed the conventional one: with
        # the global Files rail gone (R1), `ctrl+f` is *Find* inside this window — a view-level
        # PRIORITY binding, the `ctrl+w`/`ctrl+x` reclaim mechanism (8.2.8's `TextArea` names the
        # chord nothing today — measured: its cursor-right is `right` — but the reclaim holds the
        # chord against the text surface whatever the framework later gives it, and the window's
        # children cannot lose it upward). `ctrl+/` stays as the alias it has always been. The
        # rest are the classic control bytes nothing else owns: Ctrl+] (0x1D), Ctrl+6/^ (0x1E),
        # plus Ctrl+Home/Ctrl+End for navigation (the xterm `1;5` family — the same class as the
        # proven `ctrl+pageup`/`ctrl+delete`). None of those is a `TextArea` chord, so each
        # *bubbles* from the focused text area up to this view (like `ctrl+s`) with no priority,
        # and ordinary typing is untouched — every one verified on the real pty at both required
        # `TERM`s. Outside the editor, `ctrl+f` is bound nowhere now: freed with the rail (R1).
        Binding("ctrl+f", "find_prompt", _("Find"), priority=True),
        Binding("ctrl+underscore", "find_prompt", _("Find")),
        Binding("ctrl+right_square_bracket", "find_next", _("Find next")),
        Binding("ctrl+circumflex_accent", "find_previous", _("Find previous")),
        Binding("ctrl+end", "replace_prompt", _("Replace")),
        Binding("ctrl+home", "goto_prompt", _("Go to line")),
        # Word wrap. `f2` is free at both layers: `TextArea` binds f6/f7 but not f2 (checked
        # against 8.2.8's `TextArea.BINDINGS` — its f5 is a *commented-out* select_word, so even
        # that one is free), and no desktop chord owns it — so it bubbles from
        # the focused text area up to this view exactly like the search chords.
        Binding("f2", "toggle_wrap", _("Word wrap")),
        # §11 Phase A: spellcheck suggestions for the word at the cursor. f8 is free the same way
        # f2 is (TextArea binds f6/f7, not f8 — verified against 8.2.8's BINDINGS; no desktop
        # chord owns it; the IDE's f8 is bound inside the IDE view, a different window), so it
        # bubbles from the focused text area to this view like the wrap toggle and the search chords.
        Binding("f8", "spell_suggest", _("Spelling")),
        # §11 Phase B1: the AI chat panel, app-local exactly like f2/f8. `TextArea` binds f6/f7
        # and the focused composer in the panel (an `AiComposer` since AI-2) consumes only its
        # own table — f5/f9/f12/escape are not in it, so the doors bubble like f2/f8 always did
        # (re-measured 8.2.8 for the new widget, pinned headless and on a real pty). No desktop
        # chord owns f9 (workspace
        # bindings are ctrl/alt/tab families), and the IDE's f9 *Check* lives inside the IDE view:
        # two apps, two windows, one key each, no competition. No menu bar, no new window class:
        # the panel is a region of this window (§2: the editor stays at three files, the widget
        # itself lives in widgets/ai_chat.py as the shared piece the future IDE pane re-uses).
        Binding("f9", "toggle_ai", _("AI panel")),
        # §11 Phase B2: the inline AI edit, app-local like the three above. The key inventory
        # (development-notes 2026-12-05) is the whole proof: f5 is bound nowhere in `nhsd` (no
        # desktop/WM/shell F-key bindings; the editor's f2/f8/f9 and the IDE's f2/f3/f4/f8/f9/
        # f10 skip it), `TextArea` 8.2.8 does not bind it (the f5 `select_word` entry is commented
        # out in the venv source — pressing it in this window is inert, measured headless), and
        # the byte the wire actually carries — `ESC[15~`, xterm's `kf5` — arrives named `f5`
        # through the real LinuxDriver over a real pty at TERM=xterm (pty-probed before this
        # binding was written; the owner's ruling moved the invoke off f4, which the IDE already
        # owns as *Next buffer*). So f5 bubbles from the focused text area like f2/f8/f9 do.
        Binding("f5", "inline_ai", _("AI edit")),
        # MENU BAR CHUNK: `f12` is the menu-bar door. It is chosen by the live key surface
        # (development-notes 2026-12-06, Phase 0): bound nowhere in `nhsd` (AST over every
        # BINDINGS list), consumed by no framework widget and not by `TextArea` (which takes
        # only f6/f7), and a bare single-tilde CSI sequence `ESC[24~` (verified in 8.2.8's
        # `_ansi_sequences.py`, the same class as f5's `ESC[15~` and f9's `ESC[20~`) so it
        # survives a plain xterm wire. Not f1/f11: f11 is emulator-risk, and f1 collides with
        # help; f12 is the highest classic-safe function key that no shipped chord or the
        # command palette owns (`ctrl+p` is Textual's injected palette key — ruled out here).
        Binding("f12", "toggle_menu_bar", _("Menu bar")),
        # Escape parks the one-off status note (busy/errors); keys stay with the TextArea otherwise.
        Binding("escape", "clear_note", _("Clear")),
    ]

    def __init__(self, service: FileService, *, desktop: object = None) -> None:
        super().__init__()
        self._service = service
        self._desktop = desktop
        self.path: Optional[Path] = None
        # The facts tests and the close path read (§1: the view owns UI state, never disk state).
        self.dirty = False
        self.opens = 0
        self.saves: list[DocumentSave] = []
        self.notes: list[str] = []  # every report sent to the notification service
        self._crlf = False
        self._loading = False
        # The compose-cached text area (§11 P7): `save_state` must work even when the DOM has
        # already been pruned out from under the view, because session save happens exactly then.
        self._area: Optional[EditorTextArea] = None
        self._allow_close = False
        self._close_after_save = False
        # §11 P7: the user answered "Don't Save" once — the desktop vetoes read this through
        # `save_state` ("confirmed") and do not ask a second question about the same bytes.
        self._discard_confirmed = False
        self._note: Optional[str] = None
        # §11 P7 session restore: a buffer fed from the session file comes back *dirty* — dirty
        # state is never restored as clean (§6) — and the cursor comes back where it was.
        self._restored_dirty = False
        self._restored_cursor: Optional[list] = None
        # A restore handed over before this view has a running message pump (session boot opens
        # the window, then pushes state) is queued here and started by `on_mount`.
        self._pending_worker = None
        # §0 P4 addendum: `is_mounted` is not a teardown guard, so every paint path checks this.
        self._torn_down = False
        # §11 P14: an `open_app(..., path=…)` delivery may arrive while this view is mounted
        # but its pump has not started (the same P7 window). Queue it; `on_mount` starts the
        # read. One queue, fed by `request_path` alone — the factory never sees the path.
        self._pending_open_path: Optional[str] = None
        # §11 P14: the external open waiting on the unsaved-changes answer, and whether a
        # finished save should release it. Both are cleared by every answer — an open guard
        # that outlives its dialog is a trap.
        self._external_open: Optional[Path] = None
        self._open_after_save = False
        # §11 P18 search state: the last literal query and the pending replace, kept on the view so
        # "find next / previous" can repeat without re-asking, and so a Replace can be re-driven on
        # the answer to its dialog. The query is data, never markup or a pattern (see §9 note above).
        self._find_query = ""
        self._replace_term = ""
        self._pending_forward = True       # which way the next find-prompt answer should step
        self._replacing = False          # a replace-all worker is mutating the buffer
        # The status note carries the last find result (match/wrapped/not-found) and, on the
        # goto line, the position the cursor actually landed on after clamping.
        self.last_find: Optional[str] = None
        # §11 Phase A spellcheck state (docs/ai-integration.md). The spans themselves live on the
        # text area (`EditorTextArea._nhsd_spell_spans`); what the view owns is the *drive*: the
        # debounce timer, a revision counter bumped by every buffer mutation it sees (the gate that
        # makes "at most one in-flight check, and only ever for the current buffer" provable), the
        # live config pair, and the one-note degradation latch. Nothing here is persisted: span
        # state is derived, so no session field and no new signal.
        self._spell_enabled = True
        self._spell_lang = spellcheck.AUTO_LANGUAGE
        self._spell_timer = None
        self._spell_revision = 0
        self._spell_issues = 0
        self._spell_unavailable = False  # no hunspell / no dictionaries: stop spawning, say so once
        self._spell_noted = False        # degradation reports land in the status line, once each
        self._spell_config_subscribed = False
        # §11 Phase B1 AI panel state (docs/ai-integration.md §0c). The widget owns the visible
        # facts (prompt, answer, the one-line note); the view owns the *drive*: the panel
        # reference, the in-flight latch the panel is told through `set_busy`, and this window's
        # reuse of the existing `config.changed` subscription for the AI trio. Nothing here is
        # persisted, and nothing here writes prompt or answer bytes anywhere (§9).
        self._ai_panel: Optional[AiChatPanel] = None
        self._ai_busy = False
        # §11 Phase E: the shared right-dock (`widgets/ai_region.py`). Both modes live in it;
        # `_ai_panel` above is now its permanent chat child, and the mode latch is
        # `self._region.mode`. Composed views get them in `compose`; a never-composed harness
        # keeps None and every door declines quietly, as before.
        self._region: Optional[AiRegion] = None
        # §11 Phase B2/E inline-edit state. The *entry* is the parked request (token, range,
        # pin, instruction, and — once the answer lands — the extracted proposal); the token
        # invalidates parked work the moment the window, mode, or buffer moves; the pin is
        # re-checked at apply. None of it is persisted (§5: derived, single-use), and nothing
        # reaches the buffer without the region's `a` (E moved the review from a fullscreen
        # modal into the dock — every invariant carried across unchanged).
        self._inline: Optional[_InlineEntry] = None
        self._inline_busy = False
        self._inline_token = 0
        # MENU BAR CHUNK: the strip, its overlay and its sheet compose WITH the window
        # (always present, collapsing — not hideable), and the refs are cached the way
        # `_region` is: the doors below and the tests read them, and a never-composed
        # harness keeps None with every door declining quietly, as before.
        self._menubar: Optional[MenuBar] = None

    def _worker(self):
        """The running worker, or None — the same seam the P4/P5 list views use to spot a cancel.

        A replace-all runs on a worker; between hops it asks this whether it has been cancelled (a
        newer command, or the window closing) so a long replace never keeps writing into a buffer
        its owner has abandoned.
        """
        try:
            return get_current_worker()
        except NoActiveWorker:
            return None

    # -- structure --------------------------------------------------------------------

    def _editor_settings(self) -> EditorSettings:
        """The editor's own face from the live config (Control Panel: Editor category).

        A desktop without the section — a bare harness, an older stub — gets the shipped
        defaults, which are exactly the values this file hardcoded before the section existed:
        wrap off, no line numbers, colours inherited from the desktop theme. Reading the live
        object at compose time is the whole consumer: the Control Panel's `new window` tag means
        a window opened after the edit paints with it, and this one keeps what it mounted.
        """
        config = getattr(self._desktop, "config", None)
        settings = getattr(config, "editor", None)
        return settings if settings is not None else EditorSettings()

    def _apply_face_colour(self, area: EditorTextArea, settings: EditorSettings) -> None:
        """Editor-only colours, set as styles on this widget — never on the theme (§6).

        `theme.*` owns everything the desktop paints; these two strings own only the text area's
        ink and ground, so green-on-black notes can live beside an untouched NHS-blue panel. The
        schema already refused malformed shapes; a name that still does not parse here degrades
        to the theme's own colours with a note — colour never bricks the editor (§11 P13).
        """
        if settings.foreground:
            try:
                area.styles.color = settings.foreground
            except Exception:  # noqa: BLE001 - Textual's parser, not ours to enumerate
                self._note = _("editor foreground colour ignored")
        if settings.background:
            try:
                area.styles.background = settings.background
            except Exception:  # noqa: BLE001 - ditto
                self._note = _("editor background colour ignored")

    def compose(self):
        # Notepad, by name and by construction: `language=None` is stated rather than left to
        # the default because the IDE next door *does* declare languages — the basic editor is
        # the plain-text half of the pair, with no syntax highlighting configured or inherited
        # (the `language` reactive is per-instance, and nothing in this app ever sets it here).
        # The face — wrap, line numbers, colours — comes from the Control Panel's editor
        # section; its defaults are exactly what this line hardcoded before that section existed.
        settings = self._editor_settings()
        area = EditorTextArea(soft_wrap=settings.soft_wrap,
                              show_line_numbers=settings.show_line_numbers, language=None,
                              id="editor-area")
        self._apply_face_colour(area, settings)
        # §11 P7: the reference is cached because the *session* may ask for `save_state` while
        # the desktop is tearing down — by then the screen's own prune has emptied this view's
        # DOM, and a query would answer None where the buffer (still alive as an object) is
        # exactly the thing the session file must not lose. Re-compose refreshes the cache.
        self._area = area
        # §11 Phase E: the AI region composes WITH the window, hidden until f5/f9 open it —
        # one docked column hosting both modes, with B1's chat panel instance living inside
        # it (relocated, not re-made: its messages, Insert seam and busy latch are the same
        # objects the handlers already speak to). `display` is the dock door; the mode latch
        # (`region.mode`) is what the worker gates read, replacing B1's "panel was destroyed"
        # identity checks with an honest equivalent.
        panel = AiChatPanel()
        region = AiRegion(panel)
        self._ai_panel = panel
        self._region = region
        region.display = False
        # MENU BAR CHUNK: the strip is the body's FIRST row (it costs one row — the row the
        # region floor's `+ MENUBAR_ROWS` now accounts for), the overlay hangs over the rows
        # below it. Both compose mounted and hidden by state (`MenuOverlay` CSS `display: none`,
        # the bar's open index None), so opening is a display flip on the overlay — never a
        # push_screen, never a second modal family (§1: the region taught this).
        tables = menu_tables()
        sheet = MenuSheet(tables)
        overlay = MenuOverlay(sheet)
        menu_bar = MenuBar(tables, overlay, door_hint=_first_chord(EditorView.BINDINGS, "toggle_menu_bar"))
        self._menubar = menu_bar
        yield menu_bar
        yield Horizontal(area, region, id="editor-main")
        yield Static(self._status_text(), id="editor-status")
        yield Static(HINT, id="editor-hint")
        yield overlay  # absolute, offset below the bar — never a flow row (the strip's row is the bar's own)

    def on_mount(self) -> None:
        self._paint_status()
        self._apply_spell_settings()          # §11 Phase A: the live spelling pair from `editor`
        self._subscribe_spell_config()         # and react to config.changed without a restart
        if getattr(self, "_pending_worker", None) is not None:
            work, self._pending_worker = self._pending_worker, None
            self.run_worker(work, exclusive=True, group="editor-io")
        if self._pending_open_path is not None:
            path, self._pending_open_path = self._pending_open_path, None
            self.open_document(path)  # the buffer cannot be dirty pre-first-load; the guard
            # lives in `open_document` anyway, so this stays one door for every arrival

    def on_unmount(self) -> None:
        self._torn_down = True
        for worker in self.workers:
            worker.cancel()
        # §11 Phase A: no debounce timer outliving the window, and the hunspell child's teardown is
        # owned the same way the terminal's pty child is — the exclusive-group worker is cancelled
        # above and its `finally` stops the live child (docs/ai-integration.md §3). The launcher's
        # own PR_SET_PDEATHSIG + group-kill `shutdown()` is the whole-desktop backstop.
        self._cancel_spell_timer()
        self._unsubscribe_spell_config()
        # §11 Phase B1: the AI workers died above with every other worker (the `editor-ai` group
        # has no child to reap — this feature spawns nothing). The view only drops its reference;
        # the DOM goes with the window, and the request thread ends inside its own socket bound.
        self._ai_panel = None
        self._ai_busy = False
        # §11 Phase B2/E: same posture for the inline door — the parked request's answer belongs
        # to nobody now (the token bump makes even a worker that races the cancel gate
        # discardable), and the service's 60 s bound ends the thread that is already draining.
        # The region and panel references die with the DOM (they were composed children).
        self._inline = None
        self._inline_busy = False
        self._inline_token += 1

    def on_resize(self, event) -> None:
        """§11 Phase E: a window shrunk past either floor loses the **region**, never the
        text. The dock declines exactly as B1's panel declined (one status word, nothing
        clipped): the floors exist so a control is never cut away from its own label — the
        blank-control defect this chunk was cut for."""
        # MENU BAR CHUNK: a resize puts any open sheet away (restore first, the one close
        # door). The IDE's grid panel survives its resize because it re-centres itself; this
        # one is anchored under a measured chip, and a moved window leaves the anchor stale —
        # closing is the honest answer, the sheet is one key or one click away.
        if self._menubar is not None and self._menubar.is_open:
            self._close_menu(restore=True)
        if self._region is not None and self._region.mode is not None:
            width, height = event.size
            if width < AI_REGION_MIN_COLS or height < AI_REGION_MIN_ROWS:
                self._close_region()
                self._note = _("AI region closed — window too small")
                self._paint_status()

    def initial_focus(self) -> Optional[EditorTextArea]:
        """The window's keyboard belongs to the text (§4 `Window.focus_content`)."""
        return self.area

    @property
    def area(self) -> Optional[EditorTextArea]:
        if self._area is not None:
            return self._area
        return self.query_one_optional(EditorTextArea)

    # -- the dirty flag (§11 P6: visible, and never silently discarded) -----------------

    def on_text_area_changed(self, event) -> None:
        # AI-2: the AI composers are `TextArea`s too and their `Changed` bubbles INTO this
        # handler — the dirty flag is a fact about the DOCUMENT (8.2.8 carries the sender as
        # `control`; the IDE routes the same way, apps/ide/view.py:1042-1045).
        if event.control is not self.area:
            return
        # §11 Phase A: the buffer moved — any in-flight verdict describes text that no longer
        # exists, ours or a load's. The revision bump (before the loading guard: a chunked feed
        # mutates too) is the gate the spell worker re-checks before painting spans; typing then
        # restarts the debounce, so a burst yields one spawn after the pause, not per keystroke.
        self._spell_revision += 1
        if self._loading:
            return  # the feed is our own doing, not the user's edit
        if not self.dirty:
            self.dirty = True
            self.set_class(True, "dirty")
            self._paint_status()
        self._schedule_spell_check()

    def _mark_saved(self) -> None:
        self.dirty = False
        self.set_class(False, "dirty")
        self._note = _("saved {time}").format(time=time.strftime('%H:%M:%S'))

    def buffer_name(self) -> str:
        # NOT `_name`: textual's `Widget._name` is an internal attribute, and a method shadowing it
        # breaks compose (§0 P1 addendum's ban on shadowed internals, learned again the hard way).
        return self._service.display_path(self.path) if self.path is not None else _("New file")

    # -- status line --------------------------------------------------------------------

    def _status_text(self) -> str:
        area = self.area
        lines = area.document.line_count if area is not None else 1
        mark = DIRTY_MARK if self.dirty else (CLEAN_MARK if self.path is not None or self.opens else "")
        note = f" [yellow]{escape(self._note)}[/yellow]" if self._note else ""
        # The wrap marker is the state the user just toggled — visible without a second glance
        # when the hint line has clipped (narrow windows), and absent when it is off.
        wrap = _(" · wrap") if area is not None and area.soft_wrap else ""
        # §11 Phase A: the spelling count in *words* — the underline shape is the in-text cue, but
        # §14 wants a non-colour signal too, and "3 spelling" says how much without a legend. Only
        # shown while spellcheck is on and has findings; a degraded/unavailable state shows nothing
        # here (its one note already went to the status line).
        spell = ""
        if self._spell_enabled and self._spell_issues:
            spell = " " + ngettext(
                "· {count} spelling mistake", "· {count} spelling mistakes", self._spell_issues
            ).format(count=self._spell_issues)
        # Path first — it is the fact a user checks before trusting a save (§9: names, not vibes).
        # The Static clips at the window edge, so the order is the priority (§0 P4 lesson).
        return f"[b]{escape(self.buffer_name())}[/b]  {mark}  [dim]{lines} lines{wrap}{spell}[/dim]{note}"

    def status_text(self) -> str:
        """The current status line as markup — public because the dirty indication is a contract."""
        return self._status_text()

    def _paint_status(self) -> None:
        if self._torn_down:
            return
        status = self.query_one_optional("#editor-status", Static)
        if status is not None:
            status.update(self._status_text())

    # -- open (§11 P6: including a name that does not exist yet) -------------------------

    def action_open_prompt(self) -> None:
        if isinstance(self.app.screen, PromptScreen):
            return  # ctrl+o twice in a row re-answers the dialog that is already up
        self.app.push_screen(
            PromptScreen(
                _("Open file"),
                _("An absolute path, or one relative to the desktop's home. A name that does not "
                  "exist yet opens empty for creation."),
                hint=_("enter opens · esc cancels"),
            ),
            self._prompt_open,
        )

    def _prompt_open(self, text: str) -> None:
        if not text.strip():
            return  # cancelled
        self.open_path(Path(text.strip()))

    def open_path(self, target: Union[Path, str]) -> None:
        """Queue the read on a worker; only one open runs at a time (§8: latest wins)."""
        # §11 Phase B2: the buffer is about to move under any parked inline request — the answer
        # belongs to the text that is being left, not the one arriving. Invalidate first, always:
        # token bump (worker gate), candidate, entry, and the busy latch (the new buffer may ask).
        self._invalidate_inline()
        work = self._open_worker(Path(str(target)))
        if self.is_mounted:
            self.run_worker(work, exclusive=True, group="editor-io")
        else:
            # Session boot hands state over while the view is mounted but its pump has not
            # started; `run_worker` needs the pump, so queue for `on_mount` to start.
            self._pending_worker = work

    def request_path(self, path: str) -> None:
        """§11 P14: the external-open door the desktop calls on this window (§3 duck-hook family).

        `DesktopContext.open_with` hands the path here once the window exists; `path` arrives as
        a plain string from the registry channel, and every failure (missing, unreadable,
        binary, over-cap) is answered by the worker's own `DocumentRead` data — reported, never
        raised. An already-open clean buffer re-reads from disk exactly as `ctrl+o` does (the
        file on disk is the truth); the unsaved-changes dialog is the close path's to ask."""
        if self.is_mounted:
            self.open_document(path)
        else:
            self._pending_open_path = str(path)

    def open_document(self, target: Union[Path, str]) -> None:
        """§11 P14: open a file handed over from outside the window — Files' **enter**/**O**.

        The buffer is asked about *before* it is replaced, because a dirty document may not be
        discarded silently (P6's promise, restated for an open the user did not type). The
        dialog answers three ways, and every answer ends the exchange — nothing re-asks:

        * **Save first** → the existing save worker runs; the open is its completion's job,
          and a *failed* save abandons the open too (the buffer stays dirty, never overwritten);
        * **Discard** → the buffer is marked clean by this choice, then the read runs;
        * **Cancel/esc** → the open is abandoned with a report; the buffer stands exactly as
          it was. A guard that reopened its own dialog on cancellation is the trap this
          shape exists to avoid (§6: every answer must be allowed to end the exchange).

        An oversize, binary, or missing target is no different here than through `ctrl+o`:
        the read worker answers with facts, it never raises.
        """
        path = Path(str(target))
        if not self.dirty:
            self.open_path(path)
            return
        if self._pending_open_path is not None or isinstance(self.app.screen, ChoiceScreen):
            self._report(_("answer the open's unsaved-changes dialog first"), severity="warning",
                         title=_("Open with"))
            return
        self._external_open = path
        self._open_after_save = False
        self.app.push_screen(
            ChoiceScreen(
                _("Unsaved changes"),
                _("Open {name}? {buffer} has changes that are not saved.").format(
                    name=path.name, buffer=self.buffer_name()
                ),
                OPEN_CHOICES,
            ),
            self._open_choice,
        )

    def _open_choice(self, value: Optional[str]) -> None:
        path = self._external_open
        if value == "save":
            self._open_after_save = True  # `_external_open` stays; the save worker releases it
            self.action_save()            # nameless buffer: save-as, and the same completion
            return
        self._external_open = None
        self._open_after_save = False
        if value == "discard" and path is not None:
            self.dirty = False  # the user just chose to lose these bytes — for *this* open
            self.set_class(False, "dirty")
            self._note = None
            self.open_path(path)
            return
        if path is not None:  # cancel or escape: say what happened, keep everything
            self._report(
                _("{name}: not opened — this buffer keeps its unsaved changes").format(name=path.name),
                severity="info", title=_("Open with"),
            )

    async def _open_worker(self, target: Path) -> None:
        read = await asyncio.to_thread(self._service.read_document, target)
        if self._torn_down:
            return  # pragma: no cover - the window closed mid-read
        if read.error is not None:
            self._fail(read.error, title=_("Open"))
            self._paint_status()
            return
        self._crlf = "\r\n" in read.text
        await self._load_into_area(read.text)
        self.path = self._service.expand(target)
        if not read.exists:
            self._note = _("new file — not created until you save")
        elif self._crlf:
            self._note = _("CRLF preserved")

    async def _load_into_area(self, text: str) -> None:
        """Chunk the document build so no single hop blocks the loop (§8, §11 P6 gate).

        `TextArea.load_text` builds the document *and* its wrap state in one O(document) call —
        3.1 s on the gate file, measured. Handing the same text to `insert` in `FEED_CHUNK_BYTES`
        hops with an `await` between each lets the loop paint and take keys the whole way through,
        and keeps every single stall well inside Textual's own 500 ms slow boundary.

        Loading posts `Changed` messages like any edit, and they are queued on the *text area's*
        message pump AND, bubbled, on this view's pump — so the "clean" reset chains through
        both queues (see the E fix at the settle call below): it lands behind every bubbled
        `Changed` in the pump where `dirty` actually flips. A bare flag flip would race the
        queue and mark a freshly loaded buffer dirty (§11 P6: opening a file must start clean).
        """
        area = self.area
        if area is None:
            return
        self._loading = True
        body = text.replace("\r\n", "\n") if self._crlf else text
        # `load_text("")` clears in one cheap pass while empty, and replaces an old buffer
        # exactly when a second file is opened over the first.
        area.load_text("")
        for start in range(0, len(body), FEED_CHUNK_BYTES):
            chunk = body[start : start + FEED_CHUNK_BYTES]
            area.insert(chunk, location=area.document.end, maintain_selection_offset=False)
            await asyncio.sleep(0)
        area.history.clear()  # loading is not "unsaved edits" the user can undo (§11 P6)
        area.move_cursor((0, 0))
        # §11 Phase E fix to the P6 ordering rule, measured: `Changed` posts to the AREA's
        # queue but `on_text_area_changed` — the handler that flips `dirty` — runs on the
        # VIEW's pump (bubbled messages re-queue at each ancestor). A settle chained only on
        # area's queue can therefore run BEFORE the view has processed its last bubbled
        # Changed, and a freshly-opened buffer ends up dirty: the flag lies. Chaining through
        # both pumps puts the settle behind every bubbled Changed in the queue that matters.
        area.call_later(lambda: self.call_later(self._load_settled))

    def _load_settled(self) -> None:
        """Runs after the load's own `Changed` messages have been processed: the buffer is clean."""
        if self._torn_down:
            return  # pragma: no cover
        self._loading = False
        self._mark_clean()
        self.opens += 1
        self._apply_restored()
        self._paint_status()
        area = self.area
        if area is not None:
            area.focus(scroll_visible=False)
        # §11 Phase A: a freshly-loaded buffer is a fresh document to check. The feed bumped the
        # revision on every chunk (guarded out of scheduling while `_loading`); any spans still
        # held describe the *previous* buffer's rows, so they are cleared before the new check.
        self._spell_clear()
        self._schedule_spell_check()

    def _apply_restored(self) -> None:
        """§11 P7: after a session restore the buffer comes back as it was — dirty stays dirty.

        `_load_into_area` ends every load clean (it must: a normal open is clean); this is the
        one case where *not* being clean is the correct result. A restored dirty buffer is
        honestly marked, carries the user's own edits, and re-arms the close guard; the cursor
        lands where the session left it if the buffer still has that line.
        """
        area = self.area
        cursor = self._restored_cursor
        self._restored_cursor = None
        if area is not None and cursor and len(cursor) == 2:
            row, col = int(cursor[0]), int(cursor[1])
            if 0 <= row < area.document.line_count:
                area.move_cursor((row, max(0, col)))
        if not self._restored_dirty:
            return
        self._restored_dirty = False
        self.dirty = True
        self.set_class(True, "dirty")
        self._note = _("unsaved changes restored from the session")

    def _mark_clean(self) -> None:
        self.dirty = False
        self._allow_close = False
        self._close_after_save = False
        self._discard_confirmed = False  # a new dirty episode is a new decision to make (§11 P7)
        self.set_class(False, "dirty")

    # -- save / save as (§11 P6: atomic through the service, errors reported) ------------

    def action_save(self) -> None:
        if self._loading:
            self._report(_("Still loading — saving now would write a partial buffer"), severity="warning")
            return
        if self._replacing:
            self._report(_("Still replacing — saving now would write a mid-replace buffer"), severity="warning")
            return
        if self.path is None:
            self.action_save_as()  # a nameless buffer has no target; asking is the only honest save
            return
        self.save_to(self.path)

    def action_save_as(self) -> None:
        if isinstance(self.app.screen, PromptScreen):
            return
        self.app.push_screen(
            PromptScreen(
                _("Save as"),
                _("From {root} down; the folder must exist.").format(
                    root=self._service.display_path(self._service.boundary)
                ),
                placeholder=str(self.path) if self.path is not None else "",
                hint=_("enter saves · esc cancels"),
            ),
            self._prompt_save_as,
        )

    def _prompt_save_as(self, text: str) -> None:
        if not text.strip():
            self._close_after_save = False  # a cancelled save-as must not strand the close flow
            return
        self.save_to(Path(text.strip()))

    def save_to(self, target: Union[Path, str]) -> None:
        self.run_worker(self._save_worker(Path(str(target))), exclusive=True, group="editor-io")

    async def _save_worker(self, target: Path) -> None:
        area = self.area
        if area is None:  # pragma: no cover - the window is gone
            return
        text = area.text
        if self._crlf:
            text = text.replace("\n", "\r\n")
        result = await asyncio.to_thread(self._service.save_document, target, text)
        self.saves.append(result)
        if self._torn_down:
            return  # pragma: no cover - the window closed while the write ran
        if result.ok:
            self.path = result.path
            self._mark_saved()
            self.dirty = False
            self.set_class(False, "dirty")
            # NOT `_mark_clean()`: that resets the whole close state machine and would swallow the
            # very close this save was asked to unlock. A clean buffer needs no permission anyway —
            # `close_requested()` falls through on `not dirty` — but the posted message is what
            # actually runs the close path.
            want_close = self._close_after_save
            self._close_after_save = False
            want_open = self._open_after_save and self._external_open is not None
        else:
            # A failed save says so and the buffer *stays dirty* — the original is intact (§11 P6).
            self._close_after_save = False
            self._note = _("save failed")
            self._report(result.error or result.reason, severity="error", title=_("Save"))
            want_close = False
            want_open = False
        if self._open_after_save and not want_open:
            # the save did not land (or nothing was waiting): the external open died with it
            self._open_after_save = False
            self._external_open = None
        self._paint_status()
        if want_close:
            self._permit_close()
        if want_open:
            pending, self._external_open = self._external_open, None
            self._open_after_save = False
            self.open_path(pending)

    # -- §11 P18: find / replace / go to line -------------------------------------------
    #
    # One buffer, the existing dialogs, literal text. The query and replacement come back from a
    # `PromptScreen` as raw strings and are used only as data — never parsed as a pattern (§11 P18
    # ships no regex), never rendered as markup (every report below is `markup=False` via
    # `_report`, and the status line escapes). Find and goto only move the cursor and the
    # selection, so they never post `Changed` and never dirty the buffer; a *replacement* runs
    # through `TextArea.replace`, which is the same edit a keystroke makes — so it dirties exactly
    # like typing, and a replacement that changes nothing is skipped and does not dirty.

    def _search_area(self) -> Optional[EditorTextArea]:
        area = self.area
        if area is None or self._loading or self._replacing:
            return None  # never search mid-load or mid-replace: the buffer is not stable yet
        return area

    def action_find_prompt(self) -> None:
        """Ctrl+/ — ask for a literal string, then jump to its next occurrence."""
        self._ask_find(_("Find"), forward=True)

    def action_find_next(self) -> None:
        """Ctrl+6 — next occurrence of the current query (prompts for one if there is none)."""
        if self._find_query:
            self._run_find(self._find_query, forward=True)
        else:
            self._ask_find(_("Find"), forward=True)

    def action_find_previous(self) -> None:
        """Ctrl+] — previous occurrence of the current query (prompts if there is none)."""
        if self._find_query:
            self._run_find(self._find_query, forward=False)
        else:
            self._ask_find(_("Find (previous)"), forward=False)

    def _ask_find(self, title: str, *, forward: bool) -> None:
        if isinstance(self.app.screen, PromptScreen):
            return
        self._pending_forward = forward
        self.app.push_screen(
            PromptScreen(
                title,
                _("Literal text — matched exactly, case included, wrapping at the document edges."),
                placeholder=fit(self._find_query, 40),
                hint=_("enter searches · esc cancels"),
            ),
            self._prompt_find,
        )

    def _prompt_find(self, text: str) -> None:
        query = text  # raw, on purpose: spaces are data, only an empty box means "nothing to do"
        if not query:
            return  # cancelled, or empty search: no loop, no move (§11 P18)
        self._run_find(query, forward=self._pending_forward)

    def _run_find(self, query: str, *, forward: bool) -> None:
        area = self._search_area()
        if area is None:
            return
        if not query:
            # An empty query is never searched: it would "match" at every position. Honest no-op.
            self._note = _("empty search")
            self._paint_status()
            return
        self._find_query = query
        lines = area.document.lines  # the adapter's live line store — never the whole-text join
        if forward:
            row, column = area.cursor_location
            hit = find_forward(lines, query, row, column)
            wrapped = hit is not None and (hit[0] < row or (hit[0] == row and hit[1] < column))
        else:
            row, column = area.selection.start
            hit = find_backward(lines, query, row, column)
            wrapped = hit is not None and (hit[0] > row or (hit[0] == row and hit[1] > column))
        if hit is None:
            self._note = _("not found: {query}").format(query=fit(strip_control(query), 30))
            self._report(strip_control(self._note), severity="warning", title=_("Find"))
            self._paint_status()
            return
        self._select_match(area, hit, len(query), wrapped)

    def _select_match(self, area: EditorTextArea, at: tuple, length: int, wrapped: bool) -> None:
        # Assigning the selection highlights the match *and* scrolls it into view (Textual's own
        # cursor-follow); doing both in this order is what keeps cursor, scroll and the displayed
        # line:column in step — a move_cursor after this would only collapse the highlight again.
        row, column = at
        area.selection = Selection((row, column), (row, column + length))
        self.last_find = f"{row + 1}:{column + 1}"
        self._note = self.last_find + (_("  (wrapped)") if wrapped else "")
        self._paint_status()

    def action_goto_prompt(self) -> None:
        """Ctrl+Home — jump to a 1-based line, optionally `line:col`; out-of-range positions clamp."""
        if isinstance(self.app.screen, PromptScreen):
            return
        area = self._search_area()
        if area is None:
            return
        self.app.push_screen(
            PromptScreen(
                _("Go to line"),
                _("A line 1–{max}, or line:column. Out-of-range clamps.").format(
                    max=area.document.line_count
                ),
                hint=_("enter jumps · esc cancels"),
            ),
            self._prompt_goto,
        )

    def _prompt_goto(self, text: str) -> None:
        area = self.area
        if area is None:
            return
        parsed = parse_position(text)
        if parsed is None:
            self._note = _("not a line number")
            self._report(_("enter a line number like 42 or 42:7"), severity="warning", title=_("Go to line"))
            self._paint_status()
            return
        line, column = parsed
        document = area.document
        row = min(line, document.line_count) - 1            # clamp to a real line (empty doc -> 0)
        target = column - 1 if column is not None else 0
        longest = len(document.get_line(row))
        col = min(max(0, target), longest)                  # clamp into the line (incl. empty doc)
        area.move_cursor((row, col))                        # collapses selection + reveals the line
        self._note = _("line {row}:{col}").format(row=row + 1, col=col + 1)
        self.last_find = self._note
        self._paint_status()

    def action_replace_prompt(self) -> None:
        """Ctrl+End — replace the next occurrence, or every occurrence, of a literal string."""
        if self._replacing or isinstance(self.app.screen, (PromptScreen, ChoiceScreen)):
            return
        area = self._search_area()
        if area is None:
            return
        self.app.push_screen(
            PromptScreen(
                _("Replace"),
                _("Literal text to replace."),
                placeholder=fit(self._find_query, 40),
                hint=_("enter continues · esc cancels"),
            ),
            self._prompt_replace_find,
        )

    def _prompt_replace_find(self, text: str) -> None:
        if not text:
            return  # cancelled / empty: nothing to replace, no change, no dirty
        self._find_query = text
        if isinstance(self.app.screen, PromptScreen):
            return
        self.app.push_screen(
            PromptScreen(
                _("Replace with"),
                _("Each “{term}” becomes this. Empty deletes it.").format(
                    term=fit(strip_control(text), 30)
                ),
                placeholder=fit(self._replace_term, 40),
                hint=_("enter chooses · esc cancels"),
            ),
            self._prompt_replace_with,
        )

    def _prompt_replace_with(self, text: str) -> None:
        # The *replacement* box submits "" for both "delete the match" and "cancel", so the choice
        # screen always shows and Cancel is the only explicit no-op — deleting is then a click.
        self._replace_term = text
        self.app.push_screen(
            ChoiceScreen(
                _("Replace"),
                _("Replace “{find}” → “{replace}”?").format(
                    find=fit(strip_control(self._find_query), 30), replace=fit(strip_control(text), 30)
                ),
                REPLACE_CHOICES,
            ),
            self._replace_choice,
        )

    def _replace_choice(self, value: Optional[str]) -> None:
        if not value or value == "cancel":
            return
        if value == "one":
            self._replace_one()
        elif value == "all":
            self._start_replace_all()

    def _replace_one(self) -> None:
        area = self._search_area()
        if area is None:
            return
        query, repl = self._find_query, self._replace_term
        if not query or repl == query:
            self._note = _("nothing to replace")
            self._paint_status()
            return
        document = area.document
        selection = area.selection
        # If the highlight is a current match, replace it (the "selected match" the spec names);
        # otherwise take the next occurrence from the cursor. Both are real TextArea edits, so the
        # buffer dirties through the same Changed message a keystroke produces.
        if selection.start != selection.end and area.selected_text == query:
            (row, column), (_er, _ec) = selection.start, selection.end
            area.replace(repl, selection.start, selection.end, maintain_selection_offset=False)
        else:
            hit = find_forward(document.lines, query, area.cursor_location[0], area.cursor_location[1])
            if hit is None:
                self._note = _("not found: {query}").format(query=fit(strip_control(query), 30))
                self._report(strip_control(self._note), severity="warning", title=_("Replace"))
                self._paint_status()
                return
            row, column = hit
            area.replace(repl, (row, column), (row, column + len(query)), maintain_selection_offset=False)
        after = find_forward(area.document.lines, query, row, column + len(repl))
        if after is not None:
            self._select_match(area, after, len(query), wrapped=False)
        self._note = _("replaced 1") + (_("  (more below)") if after is not None else "")
        self._paint_status()

    def _start_replace_all(self) -> None:
        if self._replacing:
            return
        self._replacing = True
        # Same exclusive group as open/save (§8: latest wins): a replace-all and a load or a save
        # must never interleave on the buffer, so starting one cancels an in-flight sibling.
        self.run_worker(self._replace_all_worker(), exclusive=True, group="editor-io")

    async def _replace_all_worker(self) -> None:
        """Rewrite every occurrence in bounded, resumable hops — never one whole-document freeze.

        §11 P18's hot-path rule: the plan is built off the loop (a pure pass over the lines), then
        applied as whole-line `TextArea.replace` hops inside `area.batch()`, yielding to the loop
        after each hop. A window keeps the document's line count, so replacing a run never shifts a
        later run — the pass is single, left-to-right, and adjacent/repeat matches inside a line are
        handled by `str.replace`'s own non-overlapping rule. Cancellation or teardown between hops
        leaves a fully consistent prefix (every applied hop was one exact edit); the width/height
        caches stay exact because every write is a real `TextArea` edit.
        """
        area = self.area
        try:
            if area is None:
                return
            query, repl = self._find_query, self._replace_term
            if not query or repl == query:
                self._note = _("nothing to replace")
                self._report(_("search and replacement are identical — nothing changed"),
                             severity="info", title=_("Replace"))
                self._paint_status()
                return
            # Read the line store once (off-loop) to size the plan, then apply live on the loop.
            snapshot = await asyncio.to_thread(lambda: list(area.document.lines))
            plan = await asyncio.to_thread(
                plan_replacements, snapshot, query, repl, FIND_WINDOW_LINES
            )
            if not plan:
                self._note = _("not found: {query}").format(query=fit(strip_control(query), 30))
                self._report(strip_control(self._note), severity="warning", title=_("Replace all"))
                self._paint_status()
                return
            document = area.document
            done = 0
            async with area.batch():
                for (first, last, _new, hits) in plan:
                    worker = self._worker()
                    if (worker is not None and worker.is_cancelled) or self._torn_down:
                        break  # a consistent prefix stands; the finally clears the flag and paints
                    block = "\n".join(document.get_line(r) for r in range(first, last + 1))
                    replaced = block.replace(query, repl)
                    if replaced != block:
                        last_len = len(document.get_line(last))
                        area.replace(replaced, (first, 0), (last, last_len),
                                     maintain_selection_offset=False)
                    done += hits
                    await asyncio.sleep(0)  # the hop boundary: paint, take keys, keep timers alive
            self._note = _("replaced {count}").format(count=done)
            self._report(
                ngettext(
                    "Replaced {count} occurrence of “{query}”",
                    "Replaced {count} occurrences of “{query}”",
                    done,
                ).format(count=done, query=fit(strip_control(query), 30)),
                severity="info", title=_("Replace all"),
            )
            self._paint_status()
        finally:
            self._replacing = False

    # -- §11 Phase A: spellcheck (docs/ai-integration.md) ------------------------------------
    #
    # One debounced, bounded, one-shot `hunspell -l` per settled buffer revision, through the
    # launcher's batch path (the desktop's only process parent, §5) against a tmpfs snapshot of the
    # CURRENT BUFFER (decision 2 — unsaved edits are what the user sees). Results are character
    # spans painted by the `EditorTextArea.get_line` seam; every failure mode degrades to no
    # squiggles plus at most one status note, never an exception, never a dialog storm, never a
    # blocked loop. The buffer revision is the single coherence gate: a result is only ever
    # painted for the exact text it was computed from.

    def _apply_spell_settings(self) -> None:
        """The spelling pair from the live `editor` section (its home since the settings move).

        Both fields ride `EditorSettings`, whose shape `validate()` already guards; a desktop
        built without the section (`_editor_settings` falls back to shipped defaults) behaves
        exactly like a fresh install: checks on, dictionary auto.
        """
        settings = self._editor_settings()
        self._spell_enabled = bool(settings.spellcheck)
        self._spell_lang = settings.spellcheck_dictionary or spellcheck.AUTO_LANGUAGE

    def _subscribe_spell_config(self) -> None:
        """Live reaction to the Control Panel through the one channel that exists (§6).

        Same door the workspace itself uses: subscribe to `config_service.changed`, re-read on
        delivery (fan-out lands a loop turn later), unsubscribe on unmount. Not a new signal —
        the settings app's apply path (`validate → _apply → save → changed`) is unchanged.
        """
        service = getattr(self._desktop, "config_service", None)
        signal = getattr(service, "changed", None)
        if signal is None or self._spell_config_subscribed:
            return  # bare harness without a config service: mount-time defaults stand
        signal.subscribe(self, self._on_config_changed)
        self._spell_config_subscribed = True

    def _unsubscribe_spell_config(self) -> None:
        service = getattr(self._desktop, "config_service", None)
        signal = getattr(service, "changed", None)
        if signal is not None and self._spell_config_subscribed:
            signal.unsubscribe(self)
        self._spell_config_subscribed = False

    def _on_config_changed(self, config) -> None:
        """`config.changed` consumer: the toggle lands in the *open* window, no restart (§6).

        The spelling pair lives in `editor` since the settings move (dictionary checks are an
        editor behaviour, not an AI provider); the delivered Config is read directly so this
        path answers the same object the Control Panel just applied. §11 Phase B1 shares the
        one subscription for the AI trio: an open panel re-reads its one-line why, and a
        switch-off takes its in-flight request with it.
        """
        # §11 Phase B1 first, because the spellcheck branch below may early-return (§1: one
        # subscription, honest ordering — the AI rows are LIVE because `services/ai.py` reads
        # this very section object on every request).
        ai = getattr(config, "ai", None)
        if ai is not None and self._ai_panel is not None:
            if not ai.enabled and self._ai_busy:
                # Turning the assistant off mid-ask: the network gate is the service's, the
                # *result* gate is ours — the worker goes, the panel keeps its cleared state.
                self._ai_busy = False
                for worker in self.workers:
                    if worker.group == "editor-ai":
                        worker.cancel()
            self._probe_ai()
        settings = getattr(config, "editor", None)
        if settings is None:  # pragma: no cover - a Config without the editor section predates this feature
            return
        was_enabled = self._spell_enabled
        previous_lang = self._spell_lang
        self._apply_spell_settings()
        if not self._spell_enabled:
            self._cancel_spell_timer()
            for worker in self.workers:
                if worker.group == "editor-spell":
                    worker.cancel()  # the worker's finally stops the live child (§8 ownership)
            area = self.area
            if area is not None:
                area.nhsd_set_spell_spans({})
            self._spell_issues = 0
            self._spell_noted = False
            self._paint_status()
            return
        if not was_enabled or settings.spellcheck_dictionary != previous_lang:
            # Re-enabled, or the dictionary changed: the latch is the window's judgement and a
            # settings change deserves a fresh attempt — re-arm and re-check the current buffer.
            # (`_schedule_spell_check` is cheap: debounced, exclusive, gated on the revision.)
            self._spell_unavailable = False
            self._spell_noted = False
            self._schedule_spell_check()

    def _cancel_spell_timer(self) -> None:
        if self._spell_timer is not None:
            self._spell_timer.stop()
            self._spell_timer = None

    def _schedule_spell_check(self) -> None:
        """Restart the debounce. Typing never waits on spellcheck; only the settled burst spawns."""
        if self._torn_down or self._loading or not self._spell_enabled or self._spell_unavailable:
            return
        self._cancel_spell_timer()
        self._spell_timer = self.set_timer(SPELL_DEBOUNCE_SECONDS, self._start_spell_check)

    def _start_spell_check(self) -> None:
        self._spell_timer = None
        if self._torn_down or self._loading or not self._spell_enabled or self._spell_unavailable:
            return
        # Same node, own group: exclusive to spellcheck (at most one check in flight per window —
        # the brief's "only one in-flight check per buffer"), and latest wins without ever touching
        # the open/save `editor-io` group the buffer's life depends on (§8).
        self.run_worker(self._spell_worker(self._spell_revision), exclusive=True, group="editor-spell")

    def _spell_degraded(self, message: str) -> None:
        """The one note spellcheck is allowed: status line always, notification at most once."""
        self._note = message
        if not self._spell_noted:
            self._spell_noted = True
            self._report(message, severity="warning", title=_("Spellcheck"))
        self._paint_status()

    def _spell_clear(self) -> None:
        """No verdict stands for text that was never (fully) checked — degrade means no squiggles."""
        area = self.area
        if area is not None and not self._torn_down:
            area.nhsd_set_spell_spans({})
        self._spell_issues = 0

    async def _spell_worker(self, revision: int) -> None:
        area = self.area
        if area is None:
            return
        launcher = getattr(self._desktop, "launcher", None)
        if launcher is None:
            return  # a desktop without the process layer is a harness, not a failure to report
        path: Optional[str] = None
        launch = None
        try:
            # Size-gate FIRST, off any whole-document join: the adapter's width multiset carries
            # the exact character count warm (`nhsd_total_length`), and the cold fallback is
            # exact-or-over (the same `save_state` reasoning) — so an oversized document is
            # refused without the O(document) work the cap exists to bound (§8, §0 P6's lesson).
            document = area.document
            total = document.nhsd_total_length()
            if total is None:
                size = document.get_size(area.indent_width)
                total = size.height * (size.width + 1)
            if total > SPELL_MAX_CHARS:
                self._spell_clear()
                self._spell_degraded(_("document too large for spellcheck"))
                self._paint_status()
                return
            snapshot = await asyncio.to_thread(lambda: area.text)
            if self._torn_down or revision != self._spell_revision:
                return  # the buffer moved; whoever moved it owns the next verdict
            if not snapshot.strip():
                area.nhsd_set_spell_spans({})  # an emptied buffer must not keep old underlines,
                self._spell_issues = 0          # and an all-whitespace one has nothing to ask
                self._paint_status()
                return
            if len(snapshot) > SPELL_MAX_CHARS:
                self._spell_clear()
                self._spell_degraded(_("document too large for spellcheck"))
                self._paint_status()
                return
            available = await asyncio.to_thread(spellcheck.languages)
            if not available:
                self._spell_unavailable = True
                self._spell_clear()
                self._spell_degraded(_("spellcheck unavailable — no hunspell dictionaries"))
                return
            language = spellcheck.resolve_language(self._spell_lang, available)
            fell_back = language != self._spell_lang and self._spell_lang != spellcheck.AUTO_LANGUAGE
            if fell_back:
                # The configured dictionary stopped existing on this box (uninstalled since the
                # setting was written): the check continues on the auto choice — honest, degraded,
                # one note. A persistent state like this must NOT re-arm the once-latch on every
                # successful check, or the notification channel would repeat it per pause.
                self._spell_degraded(
                    _("dictionary {name} not installed — using {used}").format(
                        name=self._spell_lang, used=language
                    )
                )
            directory = await asyncio.to_thread(spellcheck.temp_dir)
            if directory is None:
                self._spell_unavailable = True
                self._spell_clear()
                self._spell_degraded(_("spellcheck unavailable — no tmpfs for snapshots"))
                return
            path = await asyncio.to_thread(spellcheck.write_snapshot, snapshot, directory)
            if path is None:
                self._spell_unavailable = True
                self._spell_clear()
                self._spell_degraded(_("spellcheck unavailable — snapshot write failed"))
                return
            launch = await launcher.launch(spellcheck.flag_argv(path, language), title="spellcheck")
            if launch.watch is None:  # never started: the record carries the honest reason
                error = launch.error or _("failed to start")
                if "not found" in error:
                    self._spell_unavailable = True
                self._spell_clear()
                self._spell_degraded(_("spellcheck unavailable — {error}").format(error=error))
                return
            # `await_exit` is the service's public await door for a child's watch task (shielded,
            # timeout-bounded): the answer arrives, or the child is killed. Never a per-keystroke
            # wait, never an unbounded one (§8).
            if not await launcher.await_exit(launch, timeout=SPELL_TIMEOUT_SECONDS):
                await launcher.kill(launch)
                self._spell_clear()
                self._spell_degraded(_("spellcheck timed out"))
                return
            worker = self._worker()
            if (worker is not None and worker.is_cancelled) or self._torn_down \
                    or revision != self._spell_revision:
                return  # the buffer moved while hunspell ran; a newer check owns the truth
            if launch.exit_code not in (0, None):
                self._spell_clear()
                self._spell_degraded(
                    _("spellcheck failed — {detail}").format(
                        detail=launch.exit_text if not launch.error else launch.error
                    )
                )
                return
            flagged = spellcheck.parse_flag_words(launch.stdout)
            spans = spellcheck.flag_spans(snapshot.split("\n"), flagged)
            area = self.area  # compose may not have replaced it, but re-read like every path does
            if area is None or self._torn_down:
                return
            area.nhsd_set_spell_spans(spans)
            self._spell_issues = sum(len(row) for row in spans.values())
            if launch.dropped:  # the ring filled: later occurrences went unreported — say so
                self._note = _("spellcheck report truncated")
            if not fell_back:  # a fully clean check re-arms the once-latch; a persistent fallback
                self._spell_noted = False  # stays one notification, not one per pause
            self._paint_status()
        except asyncio.CancelledError:
            raise  # teardown/newer-check cancellation: the finally still runs and reaps the child
        except Exception as error:  # noqa: BLE001 - spellcheck must never crash an editor (§6)
            LOG.debug("spellcheck worker degraded: %s", error)
            self._spell_clear()
            self._spell_degraded(_("spellcheck unavailable"))
        finally:
            # Every direction leaves nothing behind: no snapshot file, no live child. The shield
            # keeps the kill/reap running as the loop's own task even when this worker was the one
            # being cancelled — the same promise the terminal's close path makes for pty children.
            if launch is not None and getattr(launch, "alive", False) and launcher is not None:
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.shield(launcher.kill(launch))
            if path is not None:
                try:
                    await asyncio.shield(asyncio.to_thread(spellcheck.remove_snapshot, path))
                except asyncio.CancelledError:
                    pass

    def action_spell_suggest(self) -> None:
        """F8 — ask hunspell for candidates for the misspelling at the cursor.

        Suggestions are on request only (Phase A's scope): the live check runs `-l` (words, no
        per-candidate lines — the batch path's ring cannot hold a whole document's `-a` protocol,
        docs/ai-integration.md §3); one word's `-a` run is four lines and fits trivially. The
        answer rides the existing `ChoiceScreen` dialog family (§: no second dialog framework).
        """
        area = self._search_area()
        if area is None or not self._spell_enabled:
            return
        if isinstance(self.app.screen, (PromptScreen, ChoiceScreen)):
            return  # one dialog at a time, the editor's own rule for every chain (§6)
        row, column = area.cursor_location
        span = area.nhsd_spell_span_at(row, column)
        if span is None:
            self._note = _("no misspelling under the cursor")
            self._paint_status()
            return
        start, end = span
        word = area.document.get_line(row)[start:end]
        if not word:
            return
        self.run_worker(
            self._suggest_worker(word, row, start, end, self._spell_revision),
            exclusive=True,
            group="editor-suggest",
        )

    async def _suggest_worker(self, word: str, row: int, start: int, end: int, revision: int) -> None:
        launcher = getattr(self._desktop, "launcher", None)
        if launcher is None:
            return
        path: Optional[str] = None
        launch = None
        try:
            available = await asyncio.to_thread(spellcheck.languages)
            language = spellcheck.resolve_language(self._spell_lang, available)
            directory = await asyncio.to_thread(spellcheck.temp_dir)
            if language is None or directory is None:
                self._spell_degraded(_("spellcheck unavailable — no dictionaries or tmpfs"))
                return
            path = await asyncio.to_thread(spellcheck.write_word, word, directory)
            if path is None:
                return
            launch = await launcher.launch(spellcheck.suggest_argv(path, language), title="spellcheck")
            if launch.watch is None:
                self._spell_degraded(
                    _("spellcheck unavailable — {error}").format(error=launch.error or _("failed to start"))
                )
                return
            if not await launcher.await_exit(launch, timeout=SPELL_TIMEOUT_SECONDS):
                await launcher.kill(launch)
                self._spell_degraded(_("spellcheck timed out"))
                return
            worker = self._worker()
            if (worker is not None and worker.is_cancelled) or self._torn_down \
                    or revision != self._spell_revision:
                return  # the buffer moved since the keypress; the span (and word) may not exist
            suggestions = spellcheck.parse_suggestions(launch.stdout, word)
            if not suggestions:
                self._note = _("no suggestions for {word}").format(word=fit(strip_control(word), 20))
                self._paint_status()
                return
            choices = tuple(
                (item, str(number), item) for number, item in enumerate(suggestions, start=1)
            ) + (("keep", "0", _("Keep word")),)
            self.app.push_screen(
                ChoiceScreen(
                    _("Spelling"),
                    _("“{word}” is misspelled. Replace with?").format(
                        word=fit(strip_control(word), 24)
                    ),
                    choices,
                ),
                lambda value: self._suggest_choice(value, word, row, start, end),
            )
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - suggestions must never crash the editor
            LOG.debug("spellcheck suggestion degraded: %s", error)
        finally:
            if launch is not None and getattr(launch, "alive", False) and launcher is not None:
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.shield(launcher.kill(launch))
            if path is not None:
                try:
                    await asyncio.shield(asyncio.to_thread(spellcheck.remove_snapshot, path))
                except asyncio.CancelledError:
                    pass

    def _suggest_choice(self, value: Optional[str], word: str, row: int, start: int, end: int) -> None:
        if not value or value == "keep":
            return  # cancel and keep are both no-ops: every answer ends the exchange (§6)
        area = self._search_area()
        if area is None:
            return
        # The dialog is modal (no editing while open), but confirm the target still says `word`
        # before replacing — a config reload or session restore can swap the buffer under a view,
        # and a replacement written at a stale offset is exactly the corruption §6 forbids.
        if area.document.get_line(row)[start:end] != word:
            self._note = _("the word changed — nothing replaced")
            self._paint_status()
            return
        # The replacement is a real `TextArea` edit — same door `replace-one` uses — so it dirties,
        # undoes and re-checks exactly like typing; the revision bump retires the stale underline.
        area.replace(value, (row, start), (row, end), maintain_selection_offset=False)
        self._note = _("replaced with {word}").format(word=fit(strip_control(value), 20))
        self._paint_status()

    # -- §11 Phase B1: local AI chat panel (docs/ai-integration.md §0c) ----------------------
    #
    # `f9` toggles the shared `AiChatPanel` region; the network drive lives on this view's
    # workers and the widget stays presentation (`widgets/ai_chat.py`): the ruled `ctrl+g`
    # chord (AI-2) → `Submitted` → exclusive `editor-ai` worker →
    # `asyncio.to_thread(service.chat, …)`, so no socket is ever
    # touched from the loop; the answer returns through `set_response` and every failure is one
    # `set_note` line. `Insert` is the view's job: one `TextArea.insert` through the same edit
    # door typing uses (one undo step, dirty flag, revision bump), so the undo machine stays
    # exactly what Textual built. A window or panel that dies mid-request discards the answer at
    # the worker's result gate, and the parked thread ends on its own inside
    # `ai.REQUEST_TIMEOUT_SECONDS` — B1 spawns nothing, so there is no stray process by
    # construction; the thread bound is the honest half of the cancellation story (§8).

    def _ai_service(self) -> AiService:
        """The transport, against the **live** `config.ai` section.

        The Control Panel `setattr`s that same object, so an `enabled`/`base_url`/`model` edit
        reaches the *next* request without a restart or re-wiring — this is why the AI rows'
        apply tag is `LIVE` (the settings view's table names it). A desktop built without the
        section (a bare harness) gets the shipped defaults, which means `enabled=False`: no
        network, ever.
        """
        config = getattr(self._desktop, "config", None)
        section = getattr(config, "ai", None)
        return AiService(section if section is not None else AiSettings())

    # -- §11 Phase B1/E: the AI region, chat mode -----------------------------------------------
    #
    # f9 docks the region RIGHT of the text and switches it to chat mode; the body is the
    # unchanged `AiChatPanel` instance (the ruled `ctrl+g` chord, AI-2 → `Submitted` →
    # exclusive `editor-ai` worker →
    # `asyncio.to_thread(service.chat, …)`; the answer → `set_response`; failures → one note
    # line; `Insert` → the host-side cursor placement, one undo). What E changed is WHERE the
    # panel lives (a docked column that steals columns, not rows) and the mode latch that
    # replaces B1's "panel was destroyed" identity gates — the worker discipline and the
    # cancellation semantics are §0c restated, pinned by its tests moved over whole.

    def _region_fits(self) -> tuple[bool, str]:
        """Both floors, one answer. Below either, opening refuses and the layout NEVER moves
        (E's replacement for the B1 squeeze: the region declines instead of stealing rows)."""
        width, height = self.content_size
        if width < AI_REGION_MIN_COLS:
            return False, _("AI region needs more room — widen this editor window")
        if height < AI_REGION_MIN_ROWS:
            return False, _("AI region needs more room — raise this editor window")
        return True, ""

    def _cancel_group(self, group: str) -> None:
        """Exact-group cancellation only, never a prefix (B2's closed lesson: the chat and
        inline doors share the `editor-ai` WORD, not the life)."""
        for worker in self.workers:
            if worker.group == group:
                worker.cancel()

    def _hand_back_keyboard(self) -> None:
        """§11 Phase F: the ONE focus restore every region teardown runs FIRST — synchronously,
        the keyboard back on the editor's text input (owner's rule: after any close the caret
        is where typing continues, no click needed).

        Why it must precede the surgery (measured on 8.2.8, development-notes 2026-12-06):
        hiding a subtree that HOLDS the focused widget fires `Widget._on_hide` → `blur()` →
        `Screen._reset_focus`, and that rescue picks an accident of the DOM. Closing CHAT
        ended in `set_focus(None)` — with no focused widget the screen's binding chain is
        `(Screen, App)` only, so THIS VIEW's f5/f9 bindings leave every chain: no key reaches
        the window at all (the owner's f9 repro), while the WM keeps painting the border
        active because that is `Window.set_active` bookkeeping, not Textual focus. Closing
        INLINE parked the keyboard on the hidden diff `VerticalScroll` — `visible_siblings`
        checks the sibling's own `display`, never its ancestors' — keys still bubbled through
        it, printables went nowhere. Either way the repair is the same and singular: move the
        keyboard out BEFORE the hide, and every `_reset_focus` afterwards is a no-op because
        `focused` is no longer the widget being hidden. `scroll_visible=False`: the view never
        scrolls on the user's behalf here — the cursor's own visibility is `TextArea`'s call.
        """
        if self._torn_down:
            return
        area = self.area
        if area is None or not area.is_mounted:
            return
        with contextlib.suppress(NoScreen):
            area.screen.set_focus(area, scroll_visible=False)

    def _restore_inline_cursor(self, entry: _InlineEntry) -> None:
        """Phase F's cursor rule: a decision that wrote nothing puts the caret back EXACTLY
        where the capture took it. The dock never moves the cursor itself, so for the normal
        flow this is honest idempotence — guarded so the common path performs no edit at all
        (every `move_cursor` checkpoints history; this one only runs when the user themselves
        moved the caret while a review sat open). A stale row lands clamped by `Document`
        — if the buffer changed under the abandoned proposal, the capture point is still the
        closest honest answer, never an exception."""
        area = self.area
        if area is None or self._torn_down:
            return
        if tuple(area.cursor_location) != entry.cursor:
            area.move_cursor(entry.cursor)

    def _open_region(self, mode: str) -> None:
        region = self._region
        if region is None:
            return
        ok, why = self._region_fits()
        if not ok:
            self._report(why, severity="warning", title=_("AI"))
            return
        other = MODE_INLINE if mode == MODE_CHAT else MODE_CHAT
        if region.mode == other:
            # Mode switch: the OTHER door's in-flight work is cancelled by exact group; its
            # settled state survives (a chat answer is not destroyed by visiting inline and
            # back — the panel is persistent now, which is what makes that possible).
            if other == MODE_CHAT:
                self._cancel_group("editor-ai")
                self._cancel_group("editor-ai-status")
                self._ai_busy = False
                if self._ai_panel is not None:
                    # The panel's OWN busy latch travels with the worker: a switched-away
                    # ask must leave the field mute-free for the next visit (B1's rule:
                    # in-flight is whatever the view last said, never a second source).
                    self._ai_panel.set_busy(False)
            else:
                self._drop_inline()
        # Phase F: a switch HIDES the old body — hand the keyboard out of it first, so the
        # hide's `_reset_focus` is a no-op. `show_mode`'s own deferred focus below is still
        # the door that lands the keyboard on the NEW mode's field (B1's open-focus rule,
        # kept whole; the shared restore is what a switch shares with a close, not what a
        # switch ends on).
        self._hand_back_keyboard()
        region.display = True
        region.show_mode(mode)
        if mode == MODE_CHAT:
            # B1's rule kept whole: entering chat mode re-probes the endpoint so the panel's
            # one-line why is current (the exclusive status group supersedes older asks).
            self._probe_ai()

    def _close_region(self) -> None:
        """Same key, esc, or a resize below the floor: the dock shuts and every door stops.
        Chat keeps B1's fresh-reopen semantics (closing clears the panel surface); inline
        drops its entry and proposal — an answer whose review nobody saw dies at its gate.
        Phase F: every one of these doors ends with the keyboard on the text input (the one
        shared restore) and, when an inline capture existed, the caret back at the capture
        point — a close decides nothing, so it moves nothing the user left."""
        self._hand_back_keyboard()
        entry = self._inline
        if entry is not None:
            self._restore_inline_cursor(entry)
        self._cancel_group("editor-ai")
        self._cancel_group("editor-ai-status")
        self._cancel_group("editor-ai-inline")
        self._ai_busy = False
        self._drop_inline()
        region = self._region
        if region is not None:
            if self._ai_panel is not None:
                self._ai_panel.clear()
            region.clear_proposal()
            region.set_busy(False)
            region.hide()
            region.display = False

    def action_toggle_ai(self) -> None:
        """f9 — chat mode: open, switch to, or (same key) close the region."""
        if self._loading:
            return  # mid chunked-load: buffer and layout are not settled (§11 P6)
        if isinstance(self.app.screen, (PromptScreen, ChoiceScreen)):
            return  # a modal owns the keyboard; nothing rearranges beneath it (§6)
        self._close_menu(restore=True)  # MENU BAR CHUNK: no sheet floats over a dock move
        region = self._region
        if region is not None and region.mode == MODE_CHAT:
            self._close_region()
            return
        self._open_region(MODE_CHAT)

    def action_inline_ai(self) -> None:
        """f5 — inline mode: open, switch to, or (same key) close the region. The CAPTURE
        happens at SEND time (`on_ai_region_inline_sent`): opening the dock is not a claim
        about the buffer, pressing the send chord is (E moved B2's prompt-step into the
        region; AI-2 moved the chord from Enter to `ctrl+g`, Enter being a newline now)."""
        if self._loading or self._replacing or self._torn_down:
            return  # mid chunked-load or mid replace: coordinates are not stable (§P6)
        if isinstance(self.app.screen, (PromptScreen, ChoiceScreen)):
            return  # a modal owns the keyboard; nothing new is captured beneath it (§6)
        self._close_menu(restore=True)  # MENU BAR CHUNK: no sheet floats over a dock move
        region = self._region
        if region is not None and region.mode == MODE_INLINE:
            self._close_region()
            return
        self._open_region(MODE_INLINE)

    def on_ai_region_close_requested(self, event: AiRegion.CloseRequested) -> None:
        # esc while the REGION (or a child) holds the keyboard — its priority binding asks,
        # the view decides, because only the view can stop the workers the region never owned.
        self._close_region()

    # -- MENU BAR CHUNK: the door, one close, one activation, existing action paths only ----------

    def action_toggle_menu_bar(self) -> None:
        """`f12` — the menu door: open the first sheet, or (same key, same posture as the
        region's f5/f9) put the one that is up away."""
        bar = self._menubar
        if bar is None or self._loading or self._replacing or self._torn_down:
            return  # mid chunked-load or mid replace: layout and coordinates are not settled
        if isinstance(self.app.screen, (PromptScreen, ChoiceScreen)):
            return  # a modal owns the keyboard; no sheet raises beneath it (§6)
        if bar.is_open:
            self._close_menu(restore=True)
            return
        bar.toggle(None)

    def _close_menu(self, restore: bool) -> None:
        """The ONE close behind every door: the key, `esc`, an outside click, a row press,
        a focus loss and a resize. `restore=True` is the chunk F posture — the ONE shared
        keyboard hand-back runs BEFORE the overlay goes dark, so the caret is where typing
        continues after any menu close. The blur path is the exception the rule was always
        waiting for: the keyboard already went somewhere on its own (a click into another
        window), and a menu must not drag it back.
        """
        bar = self._menubar
        if bar is None or not bar.is_open:
            return
        if restore:
            self._hand_back_keyboard()  # the view's only synchronous set_focus (count pinned)
        bar.close()

    def on_menu_bar_close_requested(self, event: MenuBar.CloseRequested) -> None:
        self._close_menu(restore=event.reason != "blur")

    def on_menu_overlay_dismissed(self, event: MenuOverlay.Dismissed) -> None:
        # The press landed on the sheet, not on anything under it: nothing was typed,
        # pressed or moved beneath — the click means exactly one thing, menu away.
        self._close_menu(restore=True)

    def on_menu_bar_activated(self, event: MenuBar.Activated) -> None:
        # Returns the coroutine to Textual's dispatcher (`_callback.invoke` awaits it): one door,
        # one executor, and the C0 ordering proof stays intact.
        return self._run_menu_item(event.item)

    def on_menu_row_pressed(self, event: MenuRow.Pressed) -> None:
        return self._run_menu_item(event.item)

    def _run_menu_item(self, item: tuple) -> None:
        """Run a menu entry through the desktop's ONE executor (C3 ruling C) — no second door.

        Close first, act second (the chunk's rule, kept whole): several of these doors move
        focus or push a modal (Open's prompt, the region), and the sheet must already be out of
        the way when they do. The dispatch itself is `shell/actions.run` — the same
        `App.run_action` a chord reaches — so `check_action`/`SkipAction` behave identically for
        mouse, key and palette: an Edit ▸ Copy over an empty selection is the framework's clean
        no-op, not the raw-`getattr` call's raised `SkipAction` (the flaw C2 left named and this
        chunk fixes; proven in `tests/test_menubar.py` beside its live-selection twin).
        """
        action, _label, _chord, target = item
        self._close_menu(restore=True)
        namespace = self.area if target == "area" else self
        if namespace is None:
            return  # the area is gone with the window it lived in; nothing to run on
        return actions.run(self.app, action, namespace)

    def palette_actions(self) -> tuple[tuple[str, str, str], ...]:
        """C3 ruling B — the Editor's half of the duck hook `shell/palette.py` asks.

        Rows are `(action, label, target)`, and the table is `MENU_MENUS` itself — the menu's
        single source (one action, one door, no second hand-written list): if the menu bar can
        run it, the palette can, with the same labels. `close_window_request` is the one
        omission: the window close is the shell's row ("⌗ Close window"), not an Editor action
        (ruling R4 keeps window close a desktop-wide concept).
        """
        return tuple(
            (action, label, target)
            for _title, items in MENU_MENUS
            for action, label, target in items
            if action != "close_window_request"
        )

    def _probe_ai(self) -> None:
        """Ask the endpoint for its status (off the loop) to set the panel's one-line why."""
        self.run_worker(self._ai_status_worker(), exclusive=True, group="editor-ai-status")

    async def _ai_status_worker(self) -> None:
        service = self._ai_service()
        status = await asyncio.to_thread(service.status)
        panel = self._ai_panel
        region = self._region
        if self._torn_down or panel is None or region is None or region.mode != MODE_CHAT:
            return  # the region closed or switched; this answer belongs to nobody (§0 P4)
        kind, message = self._ai_status_note(service, status)
        panel.set_note(kind, message)

    def _ai_status_note(self, service: AiService, status) -> tuple[str, str]:
        """The status → one line naming the why or the ready. Templates are marked, data is
        inserted after translation (§P21's order; the host arrives credential-free from
        `AiService.origin()`, the model name through `strip_control`/`fit`)."""
        if status.state is AiState.DISABLED:
            return "disabled", _("AI is off — turn it on in Control Panel ▸ AI")
        if status.state is AiState.UNREACHABLE:
            origin = service.origin()
            if not origin:
                return "unreachable", _("AI endpoint is not configured — set it in Control Panel ▸ AI")
            return "unreachable", _("cannot reach {endpoint} — is Ollama running?").format(endpoint=origin)
        if status.state is AiState.MODEL_MISSING:
            return (
                "model_missing",
                _("model {name} is not on that endpoint — pick one in Control Panel ▸ AI").format(
                    name=fit(strip_control(status.configured), 40)
                ),
            )
        if not status.configured:
            return "no_model", _("No model configured — set one in Control Panel ▸ AI")
        return "ready", _("ready · {model}").format(model=fit(strip_control(status.configured), 40))

    def on_ai_chat_panel_submitted(self, event: AiChatPanel.Submitted) -> None:
        panel = self._ai_panel
        region = self._region
        if (panel is None or region is None or region.mode != MODE_CHAT
                or self._ai_busy or self._loading or self._replacing):
            return  # in-flight ignores a second submit (the panel is mute too); the buffer must
        # be settled before an answer can honestly be inserted into it; a message arriving
        # while the region shows INLINE is the same ask against a door that is not open.
        self._ai_busy = True
        panel.set_busy(True)
        self.run_worker(
            self._ai_chat_worker(panel, event.prompt), exclusive=True, group="editor-ai"
        )

    async def _ai_chat_worker(self, panel: AiChatPanel, prompt: str) -> None:
        service = self._ai_service()
        reply = None
        try:
            reply = await asyncio.to_thread(service.chat, prompt)
        except asyncio.CancelledError:
            raise  # window/panel teardown or a superseded ask: the answer belongs to nobody
        except Exception as error:  # noqa: BLE001 - the AI must never crash an editor (§6)
            LOG.debug("ai chat degraded: %s", type(error).__name__)
        if (self._torn_down or self._ai_panel is not panel or self._region is None
                or self._region.mode != MODE_CHAT):
            return  # the region closed or switched while the request ran: no paint, no note
        self._ai_busy = False
        panel.set_busy(False)
        if reply is None:
            panel.set_note("bad_response", _("the AI request failed"))
            return
        if reply.error is not None:
            panel.set_note(*self._ai_error_note(service, reply.error))
            return
        panel.set_response(reply.text, reply.truncated)

    def _ai_error_note(self, service: AiService, error) -> tuple[str, str]:
        """One `AiErrorKind` → one line. The service raises nothing, so this table *is* the
        panel's entire failure surface — same degradation grammar as `_ai_status_note`, seen
        from the request side (§6: say why, in one line, never a traceback)."""
        kind = error.kind
        if kind is AiErrorKind.DISABLED:
            return "disabled", _("AI is off — turn it on in Control Panel ▸ AI")
        if kind is AiErrorKind.NOT_CONFIGURED:
            return "no_model", _("No model configured — set one in Control Panel ▸ AI")
        if kind is AiErrorKind.EMPTY_PROMPT:
            return "empty", _("Nothing was asked")
        if kind is AiErrorKind.PROMPT_TOO_LARGE:
            return "too_large", _("prompt too long — {detail}").format(
                detail=fit(strip_control(error.detail), 120)
            )
        if kind is AiErrorKind.TIMEOUT:
            return "timeout", _("no answer in time — {detail}").format(
                detail=fit(strip_control(error.detail), 120)
            )
        if kind is AiErrorKind.UNREACHABLE:
            return "unreachable", _("cannot reach {endpoint} — is Ollama running?").format(
                endpoint=service.origin() or "the endpoint"
            )
        if kind is AiErrorKind.MODEL_MISSING:
            return (
                "model_missing",
                _("the configured model is not on that endpoint — pick one in Control Panel ▸ AI"),
            )
        return "bad_response", _("the endpoint answered badly — {detail}").format(
            detail=fit(strip_control(error.detail), 120)
        )

    def on_ai_chat_panel_insert_requested(self, event: AiChatPanel.InsertRequested) -> None:
        """`Insert` — place the answer **at the cursor**, nowhere else (B1 states no
        insert-at-beginning or insert-at-end)."""
        area = self.area
        panel = self._ai_panel
        if (area is None or panel is None or self._region is None
                or self._region.mode != MODE_CHAT
                or self._loading or self._replacing or self._ai_busy):
            return
        text = panel.response_text
        if not text:
            return  # no answer yet: honest no-op, not an empty insertion
        # The same edit door typing uses: `TextArea.insert` posts `Changed`, dirties the buffer,
        # bumps the spellcheck revision, and is ONE history step (one ctrl+z reverses it).
        # Offsets are characters (`Document` indexes `str`), so a multibyte buffer lands right.
        area.insert(text, location=area.cursor_location, maintain_selection_offset=False)
        self._note = _("inserted at cursor")
        self._paint_status()

    def on_ai_chat_panel_cleared(self, event: AiChatPanel.Cleared) -> None:
        # The panel has emptied itself; this door drops the *worker*: an answer to a question
        # the user just erased must not repaint the cleared surface (§6: every answer ends).
        self._ai_busy = False
        for worker in self.workers:
            if worker.group == "editor-ai":
                worker.cancel()

    # -- §11 Phase B2/E: inline AI edits, in the right-docked region ----------------------------
    #
    # f5 opens the dock in inline mode (toggle: same key closes); the ruled send chord
    # (`ctrl+g` since AI-2) in the region's multi-line composer CAPTURES + PINS at that
    # moment (E moved B2's prompt-step into the region — the modal PromptScreen and the
    # fullscreen AiReviewScreen are retired), the
    # request runs on its own exclusive worker through the unchanged transport door, and the
    # unified diff paints IN-REGION with real Apply/Reject buttons plus a/r keys while the
    # region holds the keyboard. Both key and button post the SAME message into the SAME
    # handler — one apply path, one reject path, no second implementation to drift.
    #
    # Every B2 invariant crosses over unchanged:
    #   * capture rule + 4000-char cut (same `services.ai` pure function);
    #   * revision pin = hash(buffer identity, whole document, range), re-checked at apply,
    #     ANY drift refused with one notification naming the re-invoke — no silent anything;
    #   * apply is ONE `Edit` through ONE door (`history.checkpoint()` + `TextArea.replace`)
    #     behind the same host-side seam as insert;
    #   * window close (`on_unmount` cancels all workers), mode switch, or buffer move
    #     (`open_path` bumps the token) drops the answer at the worker gate;
    #   * the timeout note is the ruling's sentence; data-not-instructions at every step.

    def _inline_ai_settings(self) -> AiSettings:
        """The live AI section read per ask (the same object the Control Panel mutates: LIVE)."""
        config = getattr(self._desktop, "config", None)
        section = getattr(config, "ai", None)
        return section if section is not None else AiSettings()

    def _inline_buffer_key(self) -> str:
        """Buffer identity for the revision pin: the path while it holds, `untitled` until then.

        The pin hashes this *plus* the whole document text and the range, so a rename or a
        buffer switch moves the key even when the bytes match — and an untouched untitled
        buffer still re-reads clean because its text and coordinates are in the same hash.
        """
        return str(self.path) if self.path is not None else "untitled"

    def _invalidate_inline(self) -> None:
        """Drop any parked/captured inline work: the token bump is the gate every worker hits."""
        self._inline_token += 1
        self._inline = None
        self._inline_busy = False

    def _drop_inline(self) -> None:
        """The inline door's own close: worker group, entry, and the region's proposal all go
        together — nothing parked survives the door that parked it."""
        self._cancel_group("editor-ai-inline")
        self._invalidate_inline()
        region = self._region
        if region is not None:
            region.clear_proposal()
            region.set_busy(False)

    def on_ai_region_inline_sent(self, event: AiRegion.InlineSent) -> None:
        """The send chord in the region's composer: capture, pin, request — AT SEND TIME.

        The capture rule is B2's, untouched (selection exact; collapsed cursor line ±
        `ai.inline_context_lines`; 4000-char cut with the end coordinate cut alongside).
        A blank ask never arrives (the region mutes it, like the chat panel); an empty
        TARGET declines with one status line and one notification — never silently.
        """
        region = self._region
        if region is None or region.mode != MODE_INLINE or self._inline_busy:
            return  # one inline request per window; the field is mute while one runs
        if self._loading or self._replacing or self._torn_down:
            region.set_busy(False)  # release the send-time latch: the next Enter may ask
            return  # mid-load/mid-replace: coordinates are not stable enough to pin (§P6)
        area = self.area
        if area is None:
            region.set_busy(False)
            return
        selection = area.selection
        settings = self._inline_ai_settings()
        target = plan_inline_target(
            area.document.lines,
            (selection.start[0], selection.start[1]),
            (selection.end[0], selection.end[1]),
            area.cursor_location,
            settings.inline_context_lines,
        )
        if target is None:
            region.set_busy(False)
            region.set_status(_("nothing to target — select text, or place the cursor on a line"))
            self._report(
                _("the AI edit needs a selection, or a cursor on a line with text — "
                    "an empty range has nothing to propose against"),
                severity="warning", title=_("AI edit"),
            )
            return
        # Fresh ask supersedes anything parked: bump first, then adopt the new entry.
        self._invalidate_inline()
        entry = _InlineEntry(
            token=self._inline_token,
            target=target,
            pin=revision_pin(
                self._inline_buffer_key(), area.text, target.start, target.end
            ),
            instruction=event.instruction,
            # Phase F: the capture point for the reject/close cursor rule — taken HERE, at
            # send time, in the same breath as the pin, so "where it was at capture" has
            # exactly one definition in this file.
            cursor=tuple(area.cursor_location),
        )
        self._inline = entry
        self._inline_busy = True
        region.set_busy(True)
        self._paint_status()
        self.run_worker(
            self._inline_ai_worker(entry), exclusive=True, group="editor-ai-inline"
        )

    async def _inline_ai_worker(self, entry: _InlineEntry) -> None:
        service = self._ai_service()
        reply = None
        try:
            # The inline door of the SAME transport (`AiService.inline_edit`): system prompt +
            # framed data, `options.num_predict`, the 60 s bound — nothing forks the HTTP path.
            reply = await asyncio.to_thread(
                service.inline_edit, entry.instruction, entry.target.text
            )
        except asyncio.CancelledError:
            raise  # window closed, mode switched, or superseded: the answer belongs to nobody
        except Exception as error:  # noqa: BLE001 - the AI must never crash an editor (§6)
            LOG.debug("ai inline degraded: %s", type(error).__name__)
        if self._torn_down or self._inline_token != entry.token:
            return  # the buffer, the mode, or the window moved on (§0 P4: is_mounted lies)
        self._inline_busy = False
        region = self._region
        if region is not None:
            region.set_busy(False)
        if reply is None:
            if region is not None:
                region.set_status(_("the request failed"))
            self._note = _("AI edit request failed")
            self._paint_status()
            return
        if reply.error is not None:
            note = self._inline_failure_note(service, reply.error)
            if region is not None:
                region.set_status(note)
            self._note = _("AI edit failed")
            self._report(note, severity="warning", title=_("AI edit"))
            self._paint_status()
            return
        replacement = extract_replacement(reply.text)
        if not replacement:
            if region is not None:
                region.set_status(_("the model returned no replacement"))
            self._note = _("AI edit: empty proposal")
            self._report(
                _("the model returned no replacement — nothing was applied"),
                severity="warning", title=_("AI edit"),
            )
            self._paint_status()
            return
        # Extraction feeds the region ONLY — from here to the buffer there is exactly one
        # decision (`a`/Apply), one re-check (the pin), and one edit (`TextArea.replace`).
        self._inline = dataclass_replace(entry, replacement=replacement)
        self._paint_status()
        if region is not None:
            region.show_proposal(
                entry.target.start, entry.target.end,
                entry.target.text, replacement, entry.instruction,
            )

    def _inline_failure_note(self, service: AiService, error) -> str:
        """One inline failure line. The timeout sentence is the ruling's — it names the
        realistic local cause (a cold model load) and the fix (try again, now warm); every
        other kind reuses the panel's typed table so one kind says one thing desktop-wide."""
        if error.kind is AiErrorKind.TIMEOUT:
            return _("model did not respond in time — it may be loading; try again")
        return self._ai_error_note(service, error)[1]

    def on_ai_region_apply_requested(self, event: AiRegion.ApplyRequested) -> None:
        """`a` and the `Apply` button, one handler (the region posts the same message either
        way — a chip/key pair may never disagree with itself, the IDE bar's rule applied)."""
        self._apply_inline_proposal()

    def on_ai_region_reject_requested(self, event: AiRegion.RejectRequested) -> None:
        self._reject_inline_proposal()

    def _apply_inline_proposal(self) -> None:
        entry, self._inline = self._inline, None
        self._inline_busy = False
        region = self._region
        if region is not None:
            region.set_busy(False)
        if entry is None or not entry.replacement:
            # `apply` without a live proposal cannot be answered from nowhere: say so, change
            # nothing. (Unreachable through the UI — the buttons only arm with a proposal —
            # but never an assert on the path that writes to a user's buffer.)
            if region is not None:
                region.clear_proposal()
                region.set_status(_("the proposal is no longer live"))
            self._report(
                _("the AI edit proposal is no longer live — nothing was applied"),
                severity="warning", title=_("AI edit"),
            )
            return
        if self._torn_down or self._inline_token != entry.token:
            self._report(
                _("the buffer changed while the review was open — nothing was applied"),
                severity="warning", title=_("AI edit"),
            )
            return
        area = self.area
        if area is None:
            return  # pragma: no cover - the window outlived its own area
        # The pin, asked now: hash of the WHOLE live document + range + buffer identity against
        # what the send captured. ANY change since capture — a keystroke anywhere, a save, a
        # rename — refuses the edit outright. v1 offers re-invoke, not re-anchoring: a proposal
        # that drifted is a question re-asked, and a silent offset search is exactly the magic
        # §9 says the desktop does not get to do with model output.
        live_pin = revision_pin(
            self._inline_buffer_key(), area.text, entry.target.start, entry.target.end
        )
        if live_pin != entry.pin:
            if region is not None:
                region.clear_proposal()
                region.set_status(_("refused — the document changed"))
            self._note = _("document changed — AI edit refused")
            self._report(
                _("the document changed since the proposal — nothing was applied; "
                    "press f5 to ask again"),
                severity="warning", title=_("AI edit"),
            )
            self._paint_status()
            return
        # Apply: the same edit door every real edit on this view uses. `history.checkpoint()`
        # first (8.2.8's public `EditHistory.checkpoint`): the replacement must be its OWN
        # undo batch whatever the user typed moments before — `record` then isolates it (an
        # edit above one character starts a batch and closes it; the checkpoint covers the
        # one-character proposal edge). One `replace()` = one `Edit` = one `history.record`
        # (verified at the venv source, §0f) = one ctrl+z reverses the whole apply, exactly.
        area.history.checkpoint()
        area.replace(
            entry.replacement, entry.target.start, entry.target.end,
            maintain_selection_offset=False,
        )
        # Phase F (owner ruling — continuous flow): the caret ENDS at the end of what was
        # applied and the keyboard comes back to the text input, so typing continues the
        # edit rather than starting a hunt for the cursor. `TextArea.replace` measured to
        # land exactly here already (single- and multi-line, 8.2.8); the guarded move keeps
        # the promise the VIEW's, and the hand-back shares the one restore every path uses.
        end = _edit_end_location(entry.target.start, entry.replacement)
        if area.cursor_location != end:
            area.move_cursor(end)
        self._hand_back_keyboard()
        first, last = entry.target.start[0] + 1, entry.target.end[0] + 1
        span = f"{first}" if first == last else f"{first}–{last}"
        if region is not None:
            region.clear_proposal()
            region.set_status(_("applied (lines {span})").format(span=span))
        self._note = _("applied AI edit (lines {span})").format(span=span)
        self._paint_status()

    def _reject_inline_proposal(self) -> None:
        entry, self._inline = self._inline, None
        self._inline_busy = False
        # Phase F: a reject wrote nothing — the caret goes back exactly where the capture
        # took it, and the keyboard hand-back is the same single path a close uses (the
        # region stays open with its one-line status; what ends is the DECISION, and the
        # editor is left holding the keys either way).
        if entry is not None:
            self._restore_inline_cursor(entry)
        region = self._region
        if region is not None:
            region.set_busy(False)
            region.clear_proposal()
            region.set_status(_("rejected — nothing changed"))
        self._note = _("AI edit rejected — nothing changed")
        self._paint_status()
        self._hand_back_keyboard()


    # -- clipboard (§11 P9) ---------------------------------------------------------------

    def action_cut_guarded(self) -> None:
        """Size-checked cut. 8.2.8's `TextArea.action_cut` deletes *first* and hands the removed
        text to the clipboard after — with a cap on the clipboard, an oversized selection would
        have vanished from the buffer for a copy that never happened. The guard asks the seam's
        exact size question before any edit runs: within cap, the framework's own cut proceeds
        (undo history, cursor, the lot); over it, a notification names the bytes and nothing in
        the buffer changes. Copy needs no guard of its own — `ctrl+c` is the text widget's, and
        its `app.copy_to_clipboard` call is already the bounded seam."""
        area = self.area
        if area is None or self._loading:
            return
        candidate = area.selected_text
        if not candidate:
            # No selection: the framework's cut takes the whole line plus its newline. Measure
            # exactly that, so "refused" still means "the buffer was not touched".
            row = area.cursor_location[0]
            candidate = area.document.get_line(row) + "\n"
        probe = osc52.payload_for(candidate)
        if probe.status is osc52.Status.TOO_LARGE:
            self._report(
                _("Cut would copy {size} bytes over the clipboard limit of {limit}; the buffer was not touched").format(
                    size=f"{probe.payload_bytes:,}", limit=f"{osc52.MAX_CLIPBOARD_BYTES:,}"
                ),
                severity="warning", title=_("Clipboard"),
            )
            return
        area.action_cut()  # the copy half of this lands in the app's bounded seam

    # -- the close decision (§11 P6: a dirty editor cannot be closed silently) -----------

    def close_requested(self) -> bool:
        """Hook consulted by `WorkspaceScreen.close_window` before anything is torn down.

        True means "intercepted — the dialog will re-run the close later through the same single
        path (§1: widgets post up, they never reach sideways)". False means the shell may close
        this window right now: clean buffers, already-permitted closes, and any view without the
        hook at all take that branch unchanged, which is why P0–P5 windows keep closing exactly as
        before.
        """
        if self._allow_close or not self.dirty:
            return False
        if isinstance(self.app.screen, ChoiceScreen):
            return True  # a second close gesture while the dialog is up does nothing
        self.app.push_screen(
            ChoiceScreen(
                _("Unsaved changes"),
                _("{buffer} has changes that are not saved.").format(buffer=self.buffer_name()),
                CLOSE_CHOICES,
            ),
            self._close_choice,
        )
        return True

    def _close_choice(self, value: Optional[str]) -> None:
        if value == "discard":
            self._permit_close()
            return
        if value == "save":
            self._close_after_save = True
            self.action_save()  # a nameless buffer falls through to the Save As prompt
            return
        self._close_after_save = False  # Cancel, or Escape: the window stays exactly as it was

    def _permit_close(self) -> None:
        """Let the *next* pass through `close_requested`, then ask the WM via the window's own
        message — the same one the title-bar `x` posts, so the taskbar/ctrl+w/x/dialog all close
        through one door (§1)."""
        self._allow_close = True
        # P7: the user has now chosen, explicitly, to lose this buffer. The desktop's close and
        # quit vetoes read that choice through `save_state` ("confirmed") instead of asking again.
        self._discard_confirmed = True
        window = self._window()
        if window is not None:
            self.post_message(window.CloseRequested(window))

    # -- session state (§11 P7: the editor's own serializable slice, nothing else) -------

    def save_state(self) -> dict:
        """Path, cursor, and — when it fits — the unsaved buffer itself (§6's rule, made concrete).

        "Dirty state is never restored as clean": a dirty buffer small enough for the session file
        carries its text and comes back dirty; one too big is recorded as `oversize` so the desktop
        can *name* it before quitting rather than let it vanish silently (§11 P7 gate). Nothing
        here writes the user's file: an unsaved buffer stays unsaved until the user says save.
        """
        state: dict = {}
        if self.path is not None:
            state["path"] = str(self.path)
        area = self.area
        if self.dirty:
            state["dirty"] = True
            # The user already answered "Don't Save" once (P6 dialog): the desktop's close and quit
            # vetoes read this through `save_state` ("confirmed") and do not ask twice (§11 P7).
            if self._discard_confirmed:
                state["confirmed"] = True
            # O(1) questions only: the adapter's width multiset carries the document's exact
            # character count as well as its max width, so "can this buffer ride in the session
            # file?" is answered without ever concatenating the document the cap exists to skip.
            # A cold cache falls back to the width×height bound, which is exact-or-over — and
            # anything it rejects could not have fit under the cap anyway.
            doc = area.document if area is not None else None
            total = doc.nhsd_total_length() if doc is not None else None
            if total is not None:
                fits = total <= SESSION_TEXT_CAP
            elif doc is not None:
                size = doc.get_size(area.indent_width)
                fits = size.height * (size.width + 1) <= SESSION_TEXT_CAP
            else:
                fits = False
            if fits:
                text = area.text
                if len(text) <= SESSION_TEXT_CAP:
                    state["text"] = text
                    state["crlf"] = self._crlf
                else:
                    state["oversize"] = True
            else:
                state["oversize"] = True
        cursor = area.cursor_location if area is not None else None
        if isinstance(cursor, tuple) and len(cursor) == 2:
            state["cursor"] = [int(cursor[0]), int(cursor[1])]
        return state

    def load_state(self, state: dict) -> None:
        """Restore a saved buffer, or re-open the remembered path — never both, never from disk
        when the session says there are unsaved edits (§11 P7: a disk read cannot invent them)."""
        if not isinstance(state, dict):
            return
        text = state.get("text")
        path = state.get("path")
        cursor = state.get("cursor")
        self._restored_cursor = cursor if isinstance(cursor, list) else None
        if isinstance(text, str):
            self._restored_dirty = True
            self._crlf = bool(state.get("crlf"))
            target = str(path) if isinstance(path, str) else ""
            work = self._restore_worker(target, text)
            if self.is_mounted:
                self.run_worker(work, exclusive=True, group="editor-io")
            else:
                self._pending_worker = work
        elif isinstance(path, str) and path:
            self.open_path(Path(path))

    async def _restore_worker(self, path_text: str, text: str) -> None:
        if path_text:
            self.path = self._service.expand(Path(path_text))
        await self._load_into_area(text)

    def _window(self):
        from nhsd.wm.window import Window  # local: the apps layer must not import the WM at scale

        return next((node for node in self.ancestors if isinstance(node, Window)), None)

    # -- housekeeping ---------------------------------------------------------------------

    def action_close_window_request(self) -> None:
        """`ctrl+w` reaches this action (priority) and closes through the WM's one path (§1)."""
        window = self._window()
        if window is not None:
            self.post_message(window.CloseRequested(window))

    def action_clear_note(self) -> None:
        # MENU BAR CHUNK: an `esc` that arrives BEFORE the bar's focus lands (open is a
        # deferred focus, the P4 rule the region also follows) still means one thing:
        # menu away first. With no menu up it stays exactly the shipped note-clear.
        if self._menubar is not None and self._menubar.is_open:
            self._close_menu(restore=True)
            return
        if self._note is not None:
            self._note = None
            self._paint_status()

    def action_toggle_wrap(self) -> None:
        """F2 — word wrap on/off, the whole mechanism being `TextArea`'s own `soft_wrap` reactive.

        Flipping it re-wraps the document through Textual's own path — and the adapter's height
        cache invalidates with it (`WrappedDocument.wrap`/`wrap_range` clear the cache, see
        `text_area.py`), so the 5 MB gate file wraps without a per-frame rescan. Nothing here
        touches rendering: the widget repaints itself on the reactive change (§0: use the
        framework's feature, do not reimplement it)."""
        area = self.area
        if area is None:
            return
        area.soft_wrap = not area.soft_wrap
        self._note = _("wrap on") if area.soft_wrap else _("wrap off")
        self._paint_status()

    def _fail(self, message: str, *, title: str) -> None:
        self._note = message
        self._report(message, severity="warning", title=title)

    def _report(self, message: str, *, severity: str = "info", title: str = _("Editor")) -> None:
        """§5/§9: the user finds out through the notification service, and history keeps it."""
        level = Severity.coerce(severity)
        self.notes.append(message)
        if self._desktop is not None:
            self._desktop.post_exit(message, title=title, severity=level, source="editor")
            return
        # Standalone (the WM-free unit tests): fall back to the app's own notifier surface.
        self.app.notify(message, title=title, severity=_NOTIFY[level.value], markup=False)


#: `App.notify`'s severity words are not `services.notify.Severity`'s values (same map as files).
_NOTIFY = {"info": "information", "warning": "warning", "error": "error"}

__all__ = ["FEED_CHUNK_BYTES", "EditorView"]
