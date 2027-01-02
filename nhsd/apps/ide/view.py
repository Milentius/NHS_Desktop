"""The NHS IDE window — tabs, a tree, real highlighting, run/check (post-P23 "make it an IDE" pass).

The lightweight, terminal-native IDE the desktop was asked for after P23, grown from the
tree-plus-one-textarea first cut into the thing its name promises. The focus is **Python and
Bash** — the two languages the owner actually writes here — and every feature below is chosen
so that opening, reading, finding, and *running* those files works like an IDE inside one
desktop window:

* **Buffers in tabs.** One `TabbedContent` holds one pane per open file; the tree activates an
  existing tab, fills the starter buffer on first open, or adds a pane, up to
  `editing.MAX_BUFFERS`. A tab closes through the Shortcuts popup's chip or the palette's
  `▸ Close buffer` door — and the last tab closing is the window closing, exactly the old
  single-buffer promise. `ctrl+w` is the *window* close (C3 ruling R4: the desktop's one close
  key, the same everywhere). A tab's label carries the one house dirty marker.
* **Language is highlighting now, not just a declaration.** `TextArea` colors through
  *tree-sitter*, not Rich/Pygments: Textual 8.2.8's optional `syntax` extra
  (`textual[syntax]`, declared in `pyproject.toml` but never a runtime dependency, §10) ships
  the grammar wheels *and* bundled highlight queries for exactly fifteen languages — python and
  bash first among them. `editing.LANGUAGE_BY_SUFFIX` names only languages that table can
  actually paint; anything else is plain text, honestly. Without the wheels installed,
  `apply_language` falls back to plain exactly as before (§6: a colour decision cannot crash a
  window).
* **Run and Check ride the desktop's one execution door.** The toolbar's Run/Check build a fixed
  argv — `python3 file` / `python3 -m py_compile file` / `bash file` / `bash -n file` — and
  hand it to the `LauncherService` the desktop already owns (§5: there is no second spawn seam
  in this app, and nothing is ever passed to a shell, §9). Output appears in the window's own
  dock by mounting the shared `ProcessOutput` widget — the same live-streaming, bounded,
  signal-fed view `ctrl+r` shows. The dock's bar also carries the run's own verdict —
  **Running…**, then **Passed**, **Failed**, **Error** or **Stopped** — painted from the
  launcher's reaper task and never from a clock, and its close chip (f10 answers the same way)
  hides the dock, which *stops* a still-running child: the dock is the ownership window.
* **Every control is a chip, not a Button.** The toolbar, the shortcut toggle, the sheet's
  entries and the dock's close are `BarChip`s — the one-row clickable text the shell already
  ships in `shell/taskbar.py` (`StartButton`/`WindowButton`): a `$surface` box, a `$panel-lighten-1`
  lift under the pointer, the NHS `$primary` (plus bold) when a chip carries a state, no border,
  no `min-width: 16`, never the three-row framed `Button` a desktop app would use (§7's terminal
  stays a terminal). Like the taskbar's chips they post one `Clicked` message and the view
  dispatches from a table (`BAR_ACTIONS`), so the widgets report and this view decides (§1).
* **The chords live in a popup, not in a wall of text.** The hint line grew past what any
  terminal can show, so the row it occupied now holds a `Shortcuts` chip. Pressing it raises a
  bottom-anchored sheet of entry chips — the action beside its chord, re-flowed by the framework's
  own grid — above the panes; pressing it again, or clicking anywhere the sheet is not, puts the
  sheet away, and the chip's look follows the sheet rather than the other way round. The
  entries run this view's existing `action_*` methods, so the popup cannot disagree with the
  keyboard, and the sheet is an overlay: it costs the editor no rows, and a click that dismisses
  it is taken by the sheet, so it cannot type into, scroll or press anything underneath.
* **Find, replace, go-to-line, word wrap, auto-indent.** §11 P18's literal search machinery is
  copied into this app (not imported across apps, §2), on the editor's already wire-verified
  chords, plus `f3`/`f4`/`f8`/`f9`/`f10` — plain function keys, the one family classic and
  kitty-protocol terminals both send unmodified. Enter keeps the line's indent (and opens a
  level under `:` — the `def f():`→body tell Python and Bash programmers type all day).
* **I/O never on the loop** (§8): reads and writes run in workers, and the document hand-over
  to each `TextArea` is chunked at the P6-measured figure — opening a large file stays
  responsive in every tab.
* **A dirty buffer is never silently lost** (§6, the P6 promise, now per buffer): the window
  close door — every door, since `ctrl+w` answers it too (C3 R4) — asks once about *all* dirty
  buffers; a buffer close asks about its own tab; a save that
  fails leaves everything standing (§11 P14's rule). Opening a new file over a dirty buffer no
  longer needs a question — nothing is being overwritten any more.
* **One door to disk** (§1/§5/§9): every read still goes through `FileService.read_document`
  and every write through `save_document`; the tree is rooted at the service boundary.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, replace as dataclass_replace
from pathlib import Path
from typing import Optional, Union

from rich.cells import cell_len
from rich.markup import escape
from rich.text import Text
from textual import events
from textual.binding import Binding
from textual.containers import Horizontal, ItemGrid, Vertical, VerticalScroll
from textual.dom import NoScreen
from textual.message import Message
from textual.selection import Selection
from textual.widgets import DirectoryTree, Static, TabbedContent, TabPane
from textual.worker import NoActiveWorker, get_current_worker

from nhsd.apps.ide.editing import (
    FIND_WINDOW_LINES,
    MAX_BUFFERS,
    MODE_BUILD,
    MODE_GLYPHS,
    MODE_LABELS,
    MODE_PLAN,
    SCROLL_KEY,
    SEND_KEY,
    IdeAiComposer,
    IdeTextArea,
    apply_language,
    edit_end_location,
    find_backward,
    find_forward,
    ide_diff_text,
    language_for,
    parse_position,
    plan_replacements,
)
from nhsd.services.ai import (
    AiErrorKind,
    AiService,
    extract_replacement,
    plan_file_context,
    plan_transcript_context,
    revision_pin,
)
from nhsd.services.files import DocumentSave, FileService
from nhsd.services.launcher import Launch, ProcessState
from nhsd.services.notify import Severity
from nhsd.settings import AiSettings, IdeSettings
from nhsd.shell import actions
from nhsd.util.i18n import _, ngettext
from nhsd.util.text import fit, strip_control
from nhsd.widgets.dialog import ChoiceScreen, PromptScreen
from nhsd.widgets.process import ProcessOutput

LOG = logging.getLogger("nhsd.ide")

#: Bytes of document handed to a `TextArea` per worker hop — the Editor's measured figure
#: (§11 P6: one `load_text` on the gate file costs seconds of dead loop; chunked hops keep every
#: stall inside Textual's own slow boundary). Copied as a constant, not imported across apps (§2).
FEED_CHUNK_BYTES = 128 * 1024

# -- IDE-AI-1: the AI panel's geometry (docs/ai-integration.md §0m) -----------------------------
#
# ONE panel, docked RIGHT of the body (tree + editor), toggled open/closed by f5 and between
# PLAN and BUILD by ctrl+b / the split button / the palette. Like the editor's region it steals
# COLUMNS, never rows, and below its floor it DECLINES with a note and the layout never moves
# (§11 E's posture, restated here). The floors are derived, not hand-set, and pinned by
# `tests/test_ide_ai.py`:
#   * width: the dock column PLUS the body it shares the row with. The body is the tree (26 as
#     the conservative floor basis; FILEBAR-1 made it percentage-driven with a configured cap)
#     beside an editor column that must stay usable; the dock's FLOOR is what it must show whole —
#     the split button (`[ Plan Mode ][~]` ≈ 17 cells) and the two one-row Accept/Reject chips, all
#     `BarChip`s (the IDE owns no 16-column framed Buttons), so 30 columns is roomy. AI-4
#     (2026-12-30) restates that honestly: 30 was written as the width and is now the
#     `min-width`; the panel wears `width: 35%`, so a wider window gives a wider panel and the
#     arithmetic below is the FLOOR of the window the panel can open in, not its size.
#   * height: the composer's 4-row border-box + the note row + a transcript/diff viewport ≥ 3 +
#     the header row + the actions row + margins. The IDE's default 76×22 window gives 74×19
#     content and a 16-row body, so the panel opens there; a 40-column tile (content 38) declines.

#: The docked panel's width FLOOR, in columns (the controls it must always show whole). Since
#: AI-4 the panel is `width: 35%` with this as its `min-width`; the CSS literal and this
#: constant are pinned equal by `tests/test_ide_ai.py`.
IDE_PANEL_MIN_COLS = 30
#: FILEBAR-1: the IDE tree's width window, in cells. `ide.tree_width` is the CAP (applied as a
#: runtime `max-width`), `IDE_TREE_WIDTH_MIN` the CSS `min-width` floor; the rendered width is
#: 35% of the window between them — the AI-4 proven shape (Textual 8.2.8 has no min()/max()).
IDE_TREE_WIDTH_MIN = 18
IDE_TREE_WIDTH_MAX = 64
IDE_TREE_WIDTH_STEP = 2
#: The body column the panel shares the row with: the tree's FLOOR BASIS of 26 cells plus a
#: usable editor floor. FILEBAR-1: the tree is now percentage-driven with a configured cap; 26
#: is the conservative basis the floor was computed at (the default window renders 25, so the
#: 70 figure over-provisions by one cell — a margin, not drift), never a painted literal.
_IDE_TREE_COLS = 26
_IDE_EDIT_MIN_COLS = 14
_IDE_BODY_MIN_COLS = _IDE_TREE_COLS + _IDE_EDIT_MIN_COLS  # 40
#: Minimum VIEW content columns/rows for the panel to open. The arithmetic test pins both halves.
IDE_AI_MIN_COLS = IDE_PANEL_MIN_COLS + _IDE_BODY_MIN_COLS  # 70
IDE_AI_MIN_ROWS = 11

#: The panel's own widget ids (one spelling shared by the widget and the tests).
IDE_AI_PANEL_ID = "ide-ai-panel"

#: One dirty marker, one colour, in every window (§14: colour is never the only cue).
DIRTY_MARK = "[red]● " + _("modified") + "[/red]"
CLEAN_MARK = "[green]○ " + _("saved") + "[/green]"

#: The three-way answer every interrupted action accepts (the Editor's shape, §11 P6/P14).
KEEP_CHOICES: tuple[tuple[str, str, str], ...] = (
    ("save", "s", _("Save first")),
    ("discard", "d", _("Discard")),
    ("cancel", "c", _("Cancel")),
)

#: The same decision worded for a run that would execute the disk copy: `disk` is this
#: dialog's own third door — running the saved bytes is legitimate when the user says so.
RUN_CHOICES: tuple[tuple[str, str, str], ...] = (
    ("save", "s", _("Save first")),
    ("disk", "r", _("Run the disk copy")),
    ("cancel", "c", _("Cancel")),
)

#: The shortcut popup's entries: the view's own action name, the words on the chip, and the
#: chord that already runs it. One table drives the whole surface — the grid builds a `BarChip`
#: per row and the press dispatches through the *same* `action_*` methods the bindings call, so
#: there is no second implementation of any of these (§1: the widgets report, the view decides).
#: Adding a shortcut is one line here and nothing anywhere else.
#:
#: The chords are unchanged from the pre-popup hint line: they are the window-local keys that
#: *bubble* from the focused text area (none is owned by it, checked against 8.2.8's
#: `TextArea.BINDINGS`), and every function key is a plain unmodified SS3/CSI sequence both
#: required TERMs send (`_ansi_sequences` consulted).
SHORTCUTS: tuple[tuple[str, str, str], ...] = (
    ("save", _("Save"), "ctrl+s"),
    ("save_as", _("Save as"), "ctrl+j"),
    # C3 ruling R4: the buffer close lost its chord — `ctrl+w` is the window close everywhere,
    # including here. The chip row *is* its mouse door now (and the palette lists the same
    # action as `NHS IDE ▸ Close buffer`), so it honestly advertises no key.
    ("close_buffer", _("Close buffer"), ""),
    ("find_prompt", _("Find"), "ctrl+/"),
    ("find_next", _("Next"), "f3"),
    ("find_next", _("Next"), "ctrl+]"),
    ("find_previous", _("Previous"), "ctrl+^"),
    ("replace_prompt", _("Replace"), "ctrl+end"),
    ("goto_prompt", _("Go to"), "ctrl+home"),
    ("next_buffer", _("Buffer"), "f4"),
    ("toggle_wrap", _("Wrap"), "f2"),
    ("run", _("Run"), "f8"),
    ("check", _("Check"), "f9"),
    ("toggle_output", _("Output"), "f10"),
)

#: The popup's own id prefix. Grid cells are numbered, not named: the same action legitimately
#: appears twice (`f3` and `ctrl+]` both mean "next"), and a widget id must not.
SHORTCUT_ID = "ide-shortcut"

#: The popup's frame: what the panel is (`border_title`) and what pressing an entry does
#: (`border_subtitle`). Textual paints both on the box's own rules, so the sheet needs no title
#: row of its own — one row is one row, in a window that has none to spare.
SHORTCUT_TITLE = _("keyboard shortcuts")
SHORTCUT_HINT = _("click an entry to run it")
#: Every chip in this window and the action method it runs, as `action_<value>`: the toolbar's
#: chips, the dock's close chip, the shortcut toggle. One table is the whole contract, so adding a
#: control means one `BarChip` and one line here — never a second handler (§1).
BAR_ACTIONS: dict[str, str] = {
    "ide-new": "new",
    "ide-open": "open",
    "ide-save": "save",
    "ide-run": "run",
    "ide-check": "check",
    "ide-close": "close_window_request",
    "ide-output-hide": "toggle_output",
    "ide-shortcuts-toggle": "toggle_shortcuts",
}

#: The toolbar, left to right. `(widget id, label)` — the id is what `BAR_ACTIONS` reads, so a new
#: chip is one line here plus one line there, and the grid takes care of the rest of the layout.
BAR_CHIPS: tuple[tuple[str, str], ...] = (
    ("ide-new", _("New")),
    ("ide-open", _("Open")),
    ("ide-save", _("Save")),
    ("ide-run", _("Run")),
    ("ide-check", _("Check")),
    ("ide-close", _("Close")),
)


def bar_min_cell_width(chips: tuple[tuple[str, str], ...] = BAR_CHIPS) -> int:
    """The toolbar's column floor: a whole label, its padding, and room to spare.

    Measured, because the failure mode is ugly rather than loud: a cell narrower than the chip's
    own box clips the label, and Textual clips before it wraps a grid item whose width is the
    content's. Four cells of slack over the widest label is `padding: 0 1` on each side — the
    chip's box is `label + 2`, and two more cells keep the gutter's share from eating the text.
    Nothing here is a terminal size: it is the widest label this window actually paints, so any
    window wide enough for one cell shows every chip whole, and the grid hands the further rows
    to the chips one at a time as the window narrows.
    """
    return max(cell_len(label) for _id, label in chips) + 4


def bar_max_cell_width(chips: tuple[tuple[str, str], ...] = BAR_CHIPS) -> int:
    """The toolbar's column ceiling: past this, the row is gaps, not controls.

    `ItemGrid` divides what it has by however many columns fit, so a wide window would stretch
    each cell until the chips floated a dozen cells apart. Capping the cell at the floor plus the
    row's own gutter keeps the wrapped rows as tight as the single row — spacing between controls
    is the same at 76 columns and at 200; only the free width at the row's end changes.
    """
    return bar_min_cell_width(chips) + 2


def shortcut_chip_id(index: int) -> str:
    """The id of one popup entry — the one spelling shared by the grid and the dispatcher."""
    return f"{SHORTCUT_ID}-{index}"


def shortcut_min_cell_width(shortcuts: tuple[tuple[str, str, str], ...] = SHORTCUTS) -> int:
    """The narrowest grid column that shows an entry whole.

    Measured, not guessed (and pinned by `tests/test_ide.py`): an entry is one chip on one row —
    the action word, one cell, the chord — painted with `padding: 0 1`, so the box a cell must
    hold is the longest entry's cells plus that padding. `ItemGrid`'s `min_column_width` chooses
    the column *count* and every resulting cell is at least that wide, so a floor of `widest + 2`
    is exactly the chip's own box: the text is never clipped and never wrapped, at any width the
    window can have (§7: no hard-coded terminal size, no hand-counted columns — a narrow window
    loses columns and gains rows, and the sheet scrolls within its own `max-height`).
    """
    widest = max(
        cell_len(name) + 1 + cell_len(chord) for _action, name, chord in shortcuts
    )
    return widest + 2


def exec_verdict(launch: Launch) -> tuple[str, str]:
    """The verdict for one run or check: `(words, markup style)` — the lifecycle in one door.

    Driven entirely by what the launcher's `Launch` object says, never by a clock: while the
    child lives it is `RUNNING`, and `LauncherService._supervise` moves it to `EXITED` (or
    `STOPPED`, for a child this window put down) as part of reaping it, and `FAILED` for a
    program that never started. A caller that awaits that same reaper therefore reports the
    truth at the moment it becomes true (§8: no timer, no arbitrary delay).

    The words are the four the panel promises — **Running…**, **Passed**, **Failed**, **Error** —
    plus **Stopped**, which is its own honest answer and never dressed up as a failure (§14:
    colour is never the only cue, so each verdict is also a distinct word).
    """
    if launch.state is ProcessState.RUNNING:
        return _("Running…"), "cyan"
    if launch.state is ProcessState.FAILED:
        return _("Error"), "bold red"
    if launch.state is ProcessState.STOPPED:
        return _("Stopped"), "yellow"
    if launch.exit_code is None:  # reaped with no status: unknown is not the same as passed
        return _("Error"), "bold red"
    if launch.exit_code == 0:
        return _("Passed"), "bold green"
    return _("Failed"), "bold red"


class BarChip(Static):
    """One row of clickable text — the shell's own chip shape, not a Textual `Button`.

    `shell/taskbar.py` (`StartButton`, `SessionButton`, `WindowButton`) and `wm/window.py`
    (`CloseButton`) established the house's terminal-native control: a `Static` one row tall,
    `padding: 0 1`, `ALLOW_SELECT = False` (chrome, never copyable text), a brighter ground under
    the pointer, and a state class that paints `$primary` when it is the `WindowButton.active`
    answer. This is that same widget for this window's three surfaces — the toolbar, the shortcut
    sheet, the dock's bar — so "compact terminal UI element" is one CSS block, consistent
    everywhere (§14: colour is never the only cue, so the active chip also carries bold).

    Like the taskbar's chips it makes no decisions: it posts `Clicked` and the view routes the
    id through `BAR_ACTIONS`/`SHORTCUTS` into the same `action_*` methods the keyboard bindings
    call. `event.stop()` on the click is what keeps a press on a chip inside the dismissed area
    from also reading as a click *outside* the shortcut sheet (the `Button._on_click` contract
    the dismissal logic was built against, kept in full).
    """

    ALLOW_SELECT = False

    DEFAULT_CSS = """
    BarChip {
        width: auto;
        height: 1;
        padding: 0 1;
        background: $surface;
        color: $text;
    }
    BarChip:hover {
        /* `$boost` is transparent in every tier of this project's themes (the ANSI downgrade is
           deliberate, §6), so the house's lift is a lighten step: `$panel-lighten-1` is
           Textual's own generated shade of the theme's panel colour, and it is visibly brighter
           than both grounds the chips live on (the `$panel` strip and the `$surface` sheet). */
        background: $panel-lighten-1;
    }
    BarChip.on {
        /* The NHS accent, not a desktop blue: `nhsd-night`/`nhsd-day` both ship `primary` as
           #0178D4, and the ANSI tier downgrades it to `ansi_blue` — the one cue that survives
           8-colour SSH, so the toggle answers there too (§14: colour never alone — bold). */
        background: $primary;
        color: $text;
        text-style: bold;
    }
    """

    class Clicked(Message):
        """The chip was pressed — the same report `Button.Pressed` made, minus the frame."""

        def __init__(self, chip: "BarChip") -> None:
            super().__init__()
            self.chip = chip

    def __init__(self, label: str, **kwargs) -> None:
        # The markup stays as given (`WindowButton.label` convention): the sheet's entries carry
        # a dim chord beside the word, and the tests read this to see the chord is advertised.
        self.label = label
        super().__init__(label, **kwargs)

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.post_message(BarChip.Clicked(self))

    def press(self) -> "BarChip":
        """The scripted press: posts what a real click posts, exactly as `Button.press` does."""
        self.post_message(BarChip.Clicked(self))
        return self


class ShortcutGrid(ItemGrid):
    """The popup's entries as chips, in the framework's own auto-column grid.

    `ItemGrid` is what `widgets/tiles.py` already uses for the desktop tiles: `min_column_width`
    re-flows the columns on every layout pass, so the entries fill the width the window actually
    has — no column count computed here, where it could disagree with what is painted. One row
    per entry keeps the sheet to a few rows of chips: fourteen entries land as three rows at the
    IDE's default width and re-flow down to a scrolling column pair at the narrowest it survives.
    """

    DEFAULT_CSS = """
    ShortcutGrid {
        width: 100%;
        height: auto;
        layout: grid;
        grid-gutter: 0 1;
    }
    ShortcutGrid > BarChip {
        /* `$panel` ground on the sheet's `$surface`: the same one-step lift the toolbar chips
           read against their `$panel` strip, so an entry looks pressable here exactly as it does
           there. `width: auto` keeps the paint to the label's own box — the cell's spare width
           is gutter between entries, not a block the whole column fills. */
        width: auto;
        background: $panel;
    }
    """

    def __init__(self, shortcuts: tuple[tuple[str, str, str], ...], **kwargs) -> None:
        self._shortcuts = tuple(shortcuts)
        kwargs.setdefault("min_column_width", shortcut_min_cell_width(self._shortcuts))
        # Rows keep the chip's own height, and a short last row is honest: 14 entries in five
        # columns end three short, and `regular=True` would rather cut the grid to four columns.
        kwargs.setdefault("stretch_height", False)
        kwargs.setdefault("regular", False)
        super().__init__(**kwargs)

    def compose(self):
        for index, (_action, name, chord) in enumerate(self._shortcuts):
            yield BarChip(
                f"[b]{escape(name)}[/b] [dim]{escape(chord)}[/dim]",
                id=shortcut_chip_id(index),
            )


class ShortcutPopup(Vertical):
    """The panel itself: bordered, bottom-anchored, built once and shown by a class.

    Everything in it is composed at construction and stays mounted for the window's life —
    opening and closing only flips `display` on the backdrop. That is what keeps repeated
    toggling from accumulating widgets or wiring the same handler twice (§8).
    """

    DEFAULT_CSS = """
    ShortcutPopup {
        width: 100%;
        height: auto;
        max-height: 100%;
        overflow-y: auto;
        border: round $primary;
        background: $surface;
    }
    """

    # Chrome, not content: a press inside the panel must never arm a desktop text-drag, the
    # promise `wm/window.py` makes for its own `TitleBar` and `CloseButton`.
    ALLOW_SELECT = False

    def __init__(self, shortcuts: tuple[tuple[str, str, str], ...], **kwargs) -> None:
        self._shortcuts = tuple(shortcuts)
        super().__init__(**kwargs)
        # The panel's own words live in its frame, not in a row of their own: `border_title` and
        # `border_subtitle` are Textual's, and in a window this short a row is worth keeping.
        self.border_title = SHORTCUT_TITLE
        self.border_subtitle = SHORTCUT_HINT

    def compose(self):
        yield ShortcutGrid(self._shortcuts, id="ide-shortcut-grid")

    def on_mouse_down(self, event: events.MouseDown) -> None:
        """A press inside the panel stops here: it is not the backdrop's business (§1, one door)."""
        event.stop()

    def on_click(self, event: events.Click) -> None:
        # The `Click` a press-and-release inside the panel synthesises must not read as an
        # outside click either: `BarChip.on_click` stops its own copy (as `Button._on_click`
        # did), and this covers everything else the sheet owns — its border, its frame words and
        # its padding.
        event.stop()


class ShortcutBackdrop(Vertical):
    """The sheet the popup hangs from, and the reason a dismissal clicks nothing else.

    Everywhere the panel is not, this is the deepest hit-tested widget: the click that closes the
    popup lands *here*, so no editor cursor moves and no tree row or chip underneath is
    activated. It paints no background on purpose — the IDE stays legible behind the panel, which
    is the difference between a popup and a dialog.
    """

    DEFAULT_CSS = """
    ShortcutBackdrop {
        position: absolute;
        overlay: screen;
        display: none;
        offset: 0 0;
        width: 100%;
        height: 100%;
        align: center bottom;
        padding: 1 1 0 1;
    }
    """

    ALLOW_SELECT = False

    class Dismissed(Message):
        """The sheet outside the panel was pressed; the popup asked to be put away."""

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.post_message(ShortcutBackdrop.Dismissed())


class IdeAiTranscriptScroll(VerticalScroll):
    """The plan transcript viewport — the shared `AiAnswerScroll` copied and adapted (§0m).

    Two jobs, one class, exactly the editor's f9-scroll contract:
    * **Scroll parity** — a `VerticalScroll` subclass carries up/down/left/right/home/end/pageup/
      pagedown, so a long plan answer scrolls (a bare `Static` could not — the AI-2 finding).
    * **The quit-door shield** — a focused plain scroll hands the desktop's priority `q` to the
      keyboard; `check_consume_key` consuming printables removes `q` from every map in the chain,
      so typing in the transcript is inert. Chords with no printable (`escape`, `f5`, `f9`,
      `ctrl+l`) still reach the view. The shield is on the TRANSCRIPT only — the build diff keeps
      its exact posture so the panel's priority `a`/`r` stay live there (owner condition, §0k).
    """

    def check_consume_key(self, key: str, character: Optional[str]) -> bool:
        return character is not None and character.isprintable()


class IdeAiPanel(Vertical):
    """The IDE's ONE AI panel: plan (chat) and build (propose→review→accept), toggled.

    The shared `widgets/ai_region.py` + `ai_chat.py` surface **copied into this app and adapted**
    (§2's copy-don't-import, the owner's ruling for IDE-AI-1). Adaptations, each forced by this
    window's own rules:
    * **`BarChip`s, never Textual `Button`s** — `test_the_shortcuts_control_is_not_a_button_widget`
      forbids a `Button` in this window, so the split-button toggle and the Accept/Reject decisions
      are the house chip (this also sidesteps the editor's three-row Button-box floor: a chip is
      one row, its label always whole).
    * **ONE composer, two meanings** — the panel is a single docked column with one input at the
      bottom; its `ctrl+g` send posts `PlanSent` in plan mode and `BuildSent` in build mode. The
      plan transcript lives above it; the build diff + decisions live above it in build mode.
    * **Plan mode has NO write door** — there is no Insert/Accept reachable in plan mode at all; the
      only path to a buffer edit is `AcceptRequested`, which the panel can only raise in build mode
      with a proposal shown. The view enforces the same gate again (`_apply_build_proposal` checks
      the mode), so "plan cannot write" is structural, not a hope.

    Like the region, this presents and asks: no service, no thread, no buffer. It owns the mode
    latch (`mode`), the busy latches, the transcript display and the diff render; the view runs the
    network and the edit. Keys: the composer carries `ctrl+g` (its own, non-priority); the panel
    carries `a`/`r`/`escape` PRIORITY (the region's mechanism — live only while the diff holds the
    keyboard, inert without a proposal) and `ctrl+l` non-priority (composer↔body focus).
    """

    class ModeToggleRequested(Message):
        """The split button's right half was clicked — the view flips the mode."""

    class PlanSent(Message):
        """`ctrl+g` in the composer while PLAN mode is up, with a non-blank question."""

        def __init__(self, question: str) -> None:
            super().__init__()
            self.question = question

    class BuildSent(Message):
        """`ctrl+g` in the composer while BUILD mode is up, with a non-blank instruction."""

        def __init__(self, instruction: str) -> None:
            super().__init__()
            self.instruction = instruction

    class AcceptRequested(Message):
        """`Accept` (chip or `a` while the diff holds the keyboard) — the view applies, gated."""

    class RejectRequested(Message):
        """`Reject` (chip or `r`) — the view drops the proposal, writes nothing."""

    class CloseRequested(Message):
        """`escape` while the panel holds the keyboard — the view closes the dock."""

    DEFAULT_CSS = """
    IdeAiPanel {
        width: 35%;        /* AI-4: proportional — the panel grows with the window */
        min-width: 30;     /* == IDE_PANEL_MIN_COLS, pinned by test (its BarChips are the floor) */
        height: 1fr;
        padding: 0 1;
        background: $surface;
        border: round $primary;
    }
    IdeAiPanel > #ide-ai-header {
        width: 1fr;
        height: 1;
    }
    IdeAiPanel > #ide-ai-header > #ide-ai-mode-label {
        width: auto;
        height: 1;
        padding: 0 1;
        background: $panel;
        color: $text;
        text-style: bold;
    }
    IdeAiPanel > #ide-ai-header > #ide-ai-mode-toggle {
        width: auto;
        height: 1;
        margin-left: 1;
        background: $panel;
    }
    IdeAiPanel > #ide-ai-plan, IdeAiPanel > #ide-ai-build {
        width: 1fr;
        height: 1fr;
    }
    IdeAiPanel > #ide-ai-plan > #ide-ai-transcript {
        width: 1fr;
        height: 1fr;
        margin: 0;
        border: tall $border-blurred;
    }
    IdeAiPanel > #ide-ai-plan > #ide-ai-transcript:focus {
        border: tall $border;
    }
    IdeAiPanel > #ide-ai-plan > #ide-ai-transcript > #ide-ai-transcript-lines {
        width: 1fr;
    }
    IdeAiPanel > #ide-ai-build > #ide-ai-status {
        width: 1fr;
        height: 1;
    }
    IdeAiPanel > #ide-ai-build > #ide-ai-diff {
        width: 1fr;
        height: 1fr;
    }
    IdeAiPanel > #ide-ai-build > #ide-ai-actions {
        width: 1fr;
        height: 1;
    }
    IdeAiPanel > #ide-ai-build > #ide-ai-actions > BarChip {
        margin-right: 1;
    }
    IdeAiPanel > #ide-ai-note {
        width: 1fr;
        height: 1;
    }
    IdeAiPanel > IdeAiComposer {
        width: 1fr;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._mode = MODE_PLAN  # default PLAN on first open (owner ruling)
        self._busy_plan = False
        self._busy_build = False
        self._proposal = False
        self._note_is_busy = False
        self._status_is_busy = False

    def compose(self):
        yield Horizontal(
            Static(self._label_text(), id="ide-ai-mode-label"),
            BarChip(self._glyph_text(), id="ide-ai-mode-toggle"),
            id="ide-ai-header",
        )
        yield Vertical(
            IdeAiTranscriptScroll(Static("", id="ide-ai-transcript-lines"), id="ide-ai-transcript"),
            id="ide-ai-plan",
        )
        yield Vertical(
            Static("", id="ide-ai-status"),
            VerticalScroll(Static("", id="ide-ai-diff-lines"), id="ide-ai-diff"),
            Horizontal(
                BarChip(_("Accept"), id="ide-ai-accept"),
                BarChip(_("Reject"), id="ide-ai-reject"),
                id="ide-ai-actions",
            ),
            id="ide-ai-build",
        )
        yield Static("", id="ide-ai-note")
        yield IdeAiComposer(
            id="ide-ai-ask", label=_("Ask, or describe the change…"),
            key_hint=_("{send} sends · {scroll} scrolls").format(send=SEND_KEY, scroll=SCROLL_KEY),
        )

    def on_mount(self) -> None:
        # Only the active mode's body shows; build starts with no proposal, chips inert.
        self._apply_mode_visibility()
        self._sync_actions_enabled()

    # -- the mode door (presentation only; the view owns requests and edits) ------------------

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def busy(self) -> bool:
        return self._busy_plan or self._busy_build

    @property
    def proposal_pending(self) -> bool:
        return self._proposal

    def _label_text(self) -> Text:
        # The current state in WORDS (the non-colour signal, §14) — a Text, so the literal
        # brackets are never parsed as Rich markup.
        return Text(f"[ {MODE_LABELS[self._mode]} ]")

    def _glyph_text(self) -> Text:
        return Text("[" + MODE_GLYPHS[self._mode] + "]")

    def _apply_mode_visibility(self) -> None:
        plan = self.query_one_optional("#ide-ai-plan", Vertical)
        build = self.query_one_optional("#ide-ai-build", Vertical)
        if plan is not None:
            plan.display = self._mode == MODE_PLAN
        if build is not None:
            build.display = self._mode == MODE_BUILD

    def show_mode(self, mode: str) -> None:
        """Switch the visible body. The transcript and any settled answer survive the switch (the
        plan transcript feeds build; the view owns cancelling the other's in-flight WORKER)."""
        if mode not in (MODE_PLAN, MODE_BUILD):
            return
        self._mode = mode
        label = self.query_one_optional("#ide-ai-mode-label", Static)
        if label is not None:
            label.update(self._label_text())
        toggle = self.query_one_optional("#ide-ai-mode-toggle", BarChip)
        if toggle is not None:
            toggle.label = self._glyph_text()
            toggle.update(self._glyph_text())
        self._apply_mode_visibility()
        self._sync_actions_enabled()
        # P4 rule: focus the newly-visible mode's field on the NEXT turn (layout lands first).
        self.call_later(self._focus_composer)

    def _focus_composer(self) -> None:
        ask = self.query_one_optional("#ide-ai-ask", IdeAiComposer)
        if ask is not None:
            ask.focus()

    # -- the shared one-line surfaces ---------------------------------------------------------

    def set_note(self, text: str) -> None:
        """The plan/paste honesty line — folded to one line, clipped to the panel's own generous
        bound (the editor's `_note_text` discipline: the full sentence stays in `.content`, the
        one-row Static clips what paints; a clipped honesty line is never a silent one)."""
        folded = " ".join(text.split())
        self._note_is_busy = folded in (_("thinking…"), "thinking…")
        note = self.query_one_optional("#ide-ai-note", Static)
        if note is not None:
            note.update(Text(fit(strip_control(folded), 220) if folded else "", style="dim"))

    def set_status(self, text: str) -> None:
        """The build decision/thinking line (one row, same discipline as the note)."""
        folded = " ".join(text.split())
        self._status_is_busy = folded in (_("thinking…"), "thinking…")
        status = self.query_one_optional("#ide-ai-status", Static)
        if status is not None:
            status.update(Text(fit(strip_control(folded), 220) if folded else "", style="dim"))

    def set_plan_busy(self, busy: bool) -> None:
        self._busy_plan = busy
        if busy:
            self.set_note(_("thinking…"))
        elif self._note_is_busy:
            self.set_note("")

    def set_build_busy(self, busy: bool) -> None:
        self._busy_build = busy
        if busy:
            self.set_status(_("thinking…"))
        elif self._status_is_busy:
            self.set_status("")

    # -- the plan transcript ------------------------------------------------------------------

    def append_turn(self, role: str, text: str) -> None:
        """Add one turn to the visible transcript (data in, control-stripped, never markup)."""
        lines = self.query_one_optional("#ide-ai-transcript-lines", Static)
        if lines is None:
            return
        body = lines.content if isinstance(lines.content, Text) else Text()
        safe = "\n".join(strip_control(line) for line in text.split("\n"))
        body.append(role + ": ", style="bold")
        body.append(safe + "\n\n")
        lines.update(body)

    def clear_transcript(self) -> None:
        lines = self.query_one_optional("#ide-ai-transcript-lines", Static)
        if lines is not None:
            lines.update(Text(""))

    # -- the build review surface -------------------------------------------------------------

    def show_proposal(self, old_text: str, new_text: str, instruction: str) -> None:
        """Render the pending diff and arm Accept/Reject. The ONLY path to an apply."""
        self._proposal = True
        self.set_status(_("enter/a accept · r reject · esc close"))
        diff = self.query_one_optional("#ide-ai-diff-lines", Static)
        if diff is not None:
            diff.update(ide_diff_text(old_text, new_text))
        self._sync_actions_enabled()
        # The keyboard moves to the diff so a/r are live (a focused composer would eat them).
        scroll = self.query_one_optional("#ide-ai-diff", VerticalScroll)
        if scroll is not None:
            scroll.focus()

    def clear_proposal(self) -> None:
        self._proposal = False
        diff = self.query_one_optional("#ide-ai-diff-lines", Static)
        if diff is not None:
            diff.update(Text(""))
        self._sync_actions_enabled()

    def _sync_actions_enabled(self) -> None:
        # A chip with nothing to decide is inert (never a silent nothing on click): the guard lives
        # in `on_bar_chip_clicked`, and the visual is the plain chip (no bespoke colour, §14).
        for chip_id in ("#ide-ai-accept", "#ide-ai-reject"):
            chip = self.query_one_optional(chip_id, BarChip)
            if chip is not None:
                chip.set_class(self._proposal, "on")

    # -- keys and chips -----------------------------------------------------------------------

    # priority, the region's answer: while the panel (or the diff) holds the keyboard, a/r/esc are
    # the PANEL's. A focused composer consumes its own printables first, so typing an instruction
    # containing 'a' writes a letter (the AI-2/§0k mechanism, carried into this copy).
    BINDINGS = [
        Binding("a", "panel_decide('accept')", _("Accept"), priority=True, show=False),
        Binding("r", "panel_decide('reject')", _("Reject"), priority=True, show=False),
        Binding("escape", "panel_close", _("Close"), priority=True, show=False),
        Binding(SCROLL_KEY, "toggle_body_focus", _("Scroll"), show=False, priority=False),
    ]

    def action_panel_decide(self, decision: str) -> None:
        if not self._proposal or self._mode != MODE_BUILD:
            return  # no pending proposal, or plan mode: the keys are inert, never a silent write
        if decision == "accept":
            self.post_message(self.AcceptRequested())
        else:
            self.post_message(self.RejectRequested())

    def action_panel_close(self) -> None:
        self.post_message(self.CloseRequested())

    def action_toggle_body_focus(self) -> None:
        """`ctrl+l` toggles the keyboard between the composer and the active mode's body."""
        if self._mode == MODE_PLAN:
            body = self.query_one_optional("#ide-ai-transcript", VerticalScroll)
        else:
            body = self.query_one_optional("#ide-ai-diff", VerticalScroll)
        if body is None:
            return
        if self.app.focused is body:
            self._focus_composer()
        else:
            body.focus()

    def on_bar_chip_clicked(self, event: BarChip.Clicked) -> None:
        chip_id = event.chip.id or ""
        if chip_id == "ide-ai-mode-toggle":
            event.stop()
            self.post_message(self.ModeToggleRequested())
        elif chip_id == "ide-ai-accept":
            event.stop()
            if self._proposal and self._mode == MODE_BUILD:
                self.post_message(self.AcceptRequested())
        elif chip_id == "ide-ai-reject":
            event.stop()
            if self._proposal and self._mode == MODE_BUILD:
                self.post_message(self.RejectRequested())

    def on_ide_ai_composer_send_requested(self, event: IdeAiComposer.SendRequested) -> None:
        # The panel owns the single composer; the event stops HERE so it never reaches the view as
        # a second, unhandled send (the editor's AiChatPanel discipline, carried into this copy).
        event.stop()
        ask = self.query_one_optional("#ide-ai-ask", IdeAiComposer)
        if ask is None or event.composer is not ask:
            return
        value = ask.text
        if self._mode == MODE_PLAN:
            if self._busy_plan or not value.strip():
                return
            self._busy_plan = True
            ask.clear_text()
            self.post_message(self.PlanSent(value.strip()))
        else:
            if self._busy_build or not value.strip():
                return
            self._busy_build = True
            ask.clear_text()
            self.post_message(self.BuildSent(value.strip()))

    def on_ide_ai_composer_pasted(self, event: IdeAiComposer.Pasted) -> None:
        event.stop()  # the panel owns the composer's honesty note; it stops here (as the send does)
        ask = self.query_one_optional("#ide-ai-ask", IdeAiComposer)
        if ask is None or event.composer is not ask:
            return
        line = _("pasted {lines} lines · {send} sends all").format(
            lines=event.lines, send=SEND_KEY)
        if self._mode == MODE_PLAN:
            if not self._busy_plan:
                self.set_note(line)
        elif not self._busy_build:
            self.set_status(line)


def exec_argv(mode: str, language: str, path: Path) -> Optional[list[str]]:
    """The fixed argv for one run/check of one language, or `None` when this IDE runs neither.

    Pure and total: no lookup, no interpolation, no shell — the caller hands the result to the
    launcher service, the desktop's one execution door (§5/§9). Python and Bash are the two
    languages this window was built for; everything else is edited, not executed.
    """
    if language == "python":
        return ["python3", str(path)] if mode == "run" else ["python3", "-m", "py_compile", str(path)]
    if language == "bash":
        return ["bash", str(path)] if mode == "run" else ["bash", "-n", str(path)]
    return None


def _ide_settings_of(desktop: object) -> IdeSettings:
    """The IDE's own defaults from the live config (Control Panel: IDE category).

    A view built without a desktop carrying the section — bare harnesses, older stubs — gets the
    shipped defaults, which are exactly what this file hardcoded before the section existed:
    tree shown, line numbers on, Textual's own wrap default, highlighting declared per file.
    Everything here is read at construction: the Control Panel's `new window` tag is the honest
    answer, and nothing in this module repaints the desktop (§4 of the redesign brief).
    """
    config = getattr(desktop, "config", None)
    settings = getattr(config, "ide", None)
    return settings if settings is not None else IdeSettings()


class Buffer:
    """One open file: its pane, its text area, and the facts the dirty/save path needs.

    Deliberately dumb — no service calls, no decisions. The view owns the dialog machine; a
    buffer only answers "which widget am I, where are my bytes, are they mine yet".
    """

    def __init__(self, pane_id: str, title: str, *, line_numbers: bool = True,
                 soft_wrap: bool = True) -> None:
        self.pane_id = pane_id
        self.path: Optional[Path] = None
        self.dirty = False
        self.loading = False
        # The feed counts the `Changed` messages its own `load_text`/`insert` calls post, per
        # buffer — the §11 P6 queue race closed by counting instead of trusting pump ordering.
        self.feed_pending = 0
        # The code-editor face (against the Editor's Notepad one): the two defaults here are the
        # shipped `ide.show_line_numbers`/`ide.soft_wrap` values (Control Panel: IDE category),
        # and `IdeView` passes the live config through so a changed default lands in the *next*
        # window. Tab indenting instead of moving focus — Textual's own `tab_behavior="indent"`,
        # which consumes the key inside the text area before the desktop's `tab` cycle reaches
        # it (measured on 8.2.8: Screen's binding filter strips `tab` from every ancestor map
        # once the focused widget says it consumes the key). `indent_type="tabs"` keeps the
        # original choice: a raw tab byte is the honest choice for a text-mode editor on SSH.
        self.area = IdeTextArea(
            "", show_line_numbers=line_numbers, soft_wrap=soft_wrap,
            tab_behavior="indent", id=f"{pane_id}-area",
        )
        self.area.indent_type = "tabs"
        self.pane = TabPane(title, self.area, id=pane_id)

    @property
    def language(self) -> Optional[str]:
        return self.area.language


@dataclass(frozen=True)
class _BuildEntry:
    """One parked build proposal: the ask, the cursor range, the coherence stamp, the caret.

    The IDE copy of the editor's `_InlineEntry` (docs/ai-integration.md §0f/§0m), adapted to the
    IDE's buffer model. `start == end == cursor` because the default injection target is INSERT AT
    CURSOR (replace over the empty range at the cursor). `pin` is `services.ai.revision_pin` over
    (buffer identity, whole-document text, range) at send time; apply recomputes it against the
    live buffer and refuses on ANY difference — a keystroke, a rename, or a buffer switch (the
    pane id is part of the buffer identity, so switching tabs moves it even when bytes match).
    `token` is the view's build generation, bumped on every buffer switch/close, so an answer that
    lands after its buffer moved on is dropped at the gate. `replacement` is empty until a reply
    arrives and extraction fills it. Frozen: a proposal whose coordinates could drift after review
    would make the review a lie.
    """

    token: int
    pane_id: str
    start: tuple[int, int]
    end: tuple[int, int]
    pin: str
    instruction: str
    cursor: tuple[int, int]
    replacement: str = ""


class IdeView(Vertical):
    """The IDE window body: separation, toolbar, tree + buffer tabs, output dock, shortcuts."""

    window_title = _("NHS IDE")

    DEFAULT_CSS = """
    IdeView {
        width: 1fr;
        height: 1fr;
    }

    /* The row the design asks for: the window's own title bar is the application title, this is
       the empty line under it, and the toolbar starts below that. Nothing is painted here — one
       row, no more, so the header can never grow a second blank line by accident. */
    #ide-main > #ide-toolbar-gap {
        width: 1fr;
        height: 1;
    }

    /* The toolbar is the framework's own auto-column grid — the same `ItemGrid` the desktop tiles
       use — because the brief is "horizontal where space permits, wrapping when it does not":
       `min_column_width` re-decides the column count on every layout pass, so the six chips are
       one row at the default width and further rows when the window is dragged narrow. The cell
       ceiling is what keeps a wide window's row tight: without it the same six chips would divide
       the whole strip between them and float a dozen cells apart. No reflow maths lives here to
       disagree with the painting, and a seventh chip needs no change. */
    #ide-main > #ide-bar {
        width: 1fr;
        height: auto;
        layout: grid;
        grid-gutter: 0 1;
        padding: 0 1;
        background: $panel;
        color: $text;
    }

    /* Everything the popup may cover: the toolbar, the panes, the dock. The backdrop is this
       container's absolute child, which is what keeps the toggle row outside it — so the chip
       that opened the panel is still the chip that closes it. */
    IdeView > #ide-main {
        width: 1fr;
        height: 1fr;
    }
    IdeView > #ide-main > #ide-body {
        width: 1fr;
        height: 1fr;
    }
    #ide-main > #ide-body > DirectoryTree {
        /* FILEBAR-1: the percent is the growth, the config is the ceiling — `max-width` is
           read from `ide.tree_width` when the tree is built and applied as a runtime style
           (Textual 8.2.8 CSS has no min()/max() function, measured ScalarParseError). */
        width: 35%;
        min-width: 18;
        height: 1fr;
        border: round $primary;
    }

    /* The row the shortcut toggle lives in — the strip the long chord list used to occupy. The
       chip is one row and the strip wraps it exactly like the taskbar wraps its own chips, so
       the whole bottom of the window costs one row, not the three a framed button would. */
    IdeView > #ide-bottom {
        width: 1fr;
        height: auto;
        padding: 0 1;
        background: $panel;
    }
    #ide-edit {
        width: 1fr;
        height: 1fr;
    }
    #ide-edit > TabbedContent {
        width: 1fr;
        height: 1fr;
    }
    #ide-edit TabPane {
        padding: 0 1;
    }
    #ide-edit TextArea {
        width: 1fr;
        height: 1fr;
    }
    #ide-edit > #ide-status {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    IdeView.dirty > #ide-status {
        text-style: bold;
    }
    #ide-output {
        display: none;
        height: 10;
        padding: 0 1;
    }
    IdeView.show-output #ide-output {
        display: block;
    }
    #ide-output > #ide-output-bar {
        width: 1fr;
        height: 1;
    }
    /* `width: auto` is the fix for a control that could never be reached: a `Static` is `1fr`
       by default, and in a one-row `Horizontal` that left no cells for the chip after it — the
       close control was laid out at a column outside the window, invisible and unclickable, which
       is the whole of "the panel cannot be dismissed". Measured at 66 columns: title 1fr → the
       chip at x=65 of a bar that ends at 64. The margin is what keeps the three parts of the row
       from painting into one word. (`BarChip` is a `Static` subclass and Textual matches type
       selectors through the class chain, so this rule sizes the close chip with the two labels:
       one row, its own width, a cell of air after it; the chip's own sheet paints its ground
       and its hover.) */
    #ide-output > #ide-output-bar > Static {
        width: auto;
        height: 1;
        margin-right: 1;
    }
    #ide-output ProcessOutput {
        width: 1fr;
        height: 1fr;
    }
    /* The popup is visible while the view carries the class, and by no other means: one piece of
       state (`show-shortcuts`), one painted answer (the toggle's `on` class), no drift (§1). */
    IdeView.show-shortcuts #ide-shortcut-backdrop {
        display: block;
    }
    """

    # C3 ruling R4: `ctrl+w` is the WM's close key HERE too — the Files/Search/Packages/Settings
    # reclaim pattern verbatim (priority, because the focused `TextArea` binds the chord to
    # cut-word-left and wins the normal chain without it; §0 P6's measurement). Close-buffer lost
    # the chord and kept its doors: the shortcut popup chip and the palette's `▸ Close buffer`
    # row. The label matches the other five windows exactly (`_("Close")`).
    BINDINGS = [
        Binding("ctrl+w", "close_window_request", _("Close"), priority=True),
        Binding("ctrl+s", "save", _("Save")),
        Binding("ctrl+j", "save_as", _("Save As")),
        # The §11 P18 search family, on the editor's wire-verified classic control bytes
        # (0x1F / 0x1D / 0x1E — none owned by the focused TextArea, so each bubbles up), with the
        # **same directions the editor's own `BINDINGS` give them** (`]` next, `^` previous) —
        # muscle memory crossing two windows must land on one behaviour. C2 ruling R5 adds the
        # conventional door: `ctrl+f` is Find here too (priority, the editor's mechanism), and
        # the global Files rail it once reached is freed (R1). f3 next stays the IDE's own (R6).
        Binding("ctrl+f", "find_prompt", _("Find"), priority=True),
        Binding("ctrl+underscore", "find_prompt", _("Find")),
        Binding("ctrl+right_square_bracket", "find_next", _("Find next")),
        Binding("ctrl+circumflex_accent", "find_previous", _("Find previous")),
        Binding("ctrl+end", "replace_prompt", _("Replace")),
        Binding("ctrl+home", "goto_prompt", _("Go to line")),
        # The IDE's own keys: plain function keys only (both required TERMs send them; the
        # modified families collide with xterm's legacy F13+ encodings — `_ansi_sequences`
        # checked). f5/f6/f7 belong to the focused TextArea and are left to it.
        Binding("f2", "toggle_wrap", _("Word wrap")),
        Binding("f3", "find_next", _("Find next")),
        Binding("f4", "next_buffer", _("Next buffer")),
        Binding("f8", "run", _("Run")),
        Binding("f9", "check", _("Check")),
        Binding("f10", "toggle_output", _("Output")),
        # IDE-AI-1 (docs/ai-integration.md §0m): the AI panel. f5 opens/closes the dock; ctrl+b
        # toggles PLAN/BUILD. Both are free in this window's chain and on the classic wire:
        # `TextArea` binds neither f5 (its f5 `select_word` is commented out in 8.2.8) nor ctrl+b,
        # no desktop chord owns ctrl+b (C2 R3 freed it), and the IDE's own table skipped f5 — so
        # each bubbles from the focused text area up to this view exactly like f2/f8/f9/f10 do.
        # f9 is UNTOUCHED: it remains IDE Check (view.BINDINGS above), and the panel/composer never
        # bind it, so Check still fires with the panel open and the composer focused.
        Binding("f5", "toggle_ai_panel", _("AI panel")),
        Binding("ctrl+b", "toggle_ai_mode", _("AI mode")),
        # FILEBAR-1: in-app tree-width nudges, persisted through the one save door.
        Binding("[", "tree_narrow", _("Tree narrower")),
        Binding("]", "tree_widen", _("Tree wider")),
    ]

    def __init__(self, service: FileService, *, desktop: object = None) -> None:
        super().__init__()
        self._service = service
        self._desktop = desktop
        # The IDE category's slice of the live config, read once: the window composes its face
        # from these values (Control Panel; defaults reproduce the old hardcoded face).
        self._settings = _ide_settings_of(desktop)
        # FILEBAR-1: the configured tree-width cap (the live `ide` section is the carrier).
        self._tree_width = max(
            IDE_TREE_WIDTH_MIN, min(IDE_TREE_WIDTH_MAX, self._settings.tree_width)
        )
        # The facts tests and the close path read (§1: the view owns UI state, never disk state).
        self.opens = 0
        self.saves: list[DocumentSave] = []
        self.notes: list[str] = []
        self._torn_down = False  # §0 P4 addendum: `is_mounted` is not a teardown guard
        self._allow_close = False
        self._note: Optional[str] = None
        self._buffer_seq = 0
        self.buffers: dict[str, Buffer] = {}
        # The interrupted-action state machine: which action a *finished* save releases. One
        # slot because every entry into it runs through an exclusive `ide-io` worker.
        self._after_save: Optional[str] = None
        # §11 P14: an external `request_path` that arrived before this view had a running
        # message pump (session boot shape) — `on_mount` starts it.
        self._pending_open_path: Optional[str] = None
        # §11 P18 search state: the last literal query and the pending replace (data, never
        # markup, never a pattern — §9, §11 P18's no-regex decision carries over unchanged).
        self._find_query = ""
        self._replace_term = ""
        self._pending_forward = True
        self._replacing = False
        self.last_find: Optional[str] = None
        # The shortcut popup, built once (§8): the backdrop covers `#ide-main` — toolbar, panes
        # and dock — so the click that puts the panel away lands on the sheet and never on an
        # editor below it, and the toggle row outside `#ide-main` stays reachable, which is what
        # makes "click it again" the second way to close.
        self.shortcuts_toggle = BarChip(_("Shortcuts"), id="ide-shortcuts-toggle")
        self.shortcuts_popup = ShortcutPopup(SHORTCUTS, id="ide-shortcuts")
        self.shortcuts = ShortcutBackdrop(self.shortcuts_popup, id="ide-shortcut-backdrop")
        # Run/check state: the action waiting on a keep/discard/run-anyway answer, the launch
        # the dock currently shows, and whether this view started the process that owns it.
        self._exec_pending: Optional[str] = None
        self._output_launch: Optional[Launch] = None
        # The verdict's own generation (§8): a check still being awaited when a newer one starts,
        # or when the dock is hidden, must never repaint a panel it no longer owns.
        self._exec_token = 0
        self._exec_verdict = ""
        # 8.2.8 fact (measured, `_tabbed_content.py::TabbedContent.__init__`): the constructor
        # takes *title strings* only — a `TabPane` handed positionally dies in `render_str`. So
        # the tabs start empty and the starter buffer is added by `on_mount`'s awaited
        # `add_pane`, which the WM's queued `_keyboard_focus` (manager.py: `call_later` after the
        # mount drains) reliably follows: the pane exists before `initial_focus` is consulted.
        self.tabs = TabbedContent(id="ide-tabs")
        self.buffers: dict[str, Buffer] = {}
        self.bar = ItemGrid(
            *[BarChip(label, id=chip_id) for chip_id, label in BAR_CHIPS],
            id="ide-bar",
            min_column_width=bar_min_cell_width(),
            max_column_width=bar_max_cell_width(),
            stretch_height=False,
            regular=False,
        )
        # The tree is a config face, not a fixture: with `ide.show_file_tree` off no widget is
        # built at all, and the editor column simply owns the body — the Open chip's prompt door
        # (`action_open` below) covers what the tree used to be the door for.
        self.file_tree = (
            DirectoryTree(service.boundary, id="ide-tree")
            if self._settings.show_file_tree
            else None
        )
        if self.file_tree is not None:
            self.file_tree.styles.max_width = self._tree_width
        self.status = Static(self._status_text(), id="ide-status")
        self.edit = Vertical(self.tabs, self.status, id="ide-edit")
        # IDE-AI-1: the ONE AI panel, docked RIGHT of the body (tree + editor). Composed always and
        # hidden by `display` until f5 opens it (the editor region's posture: one door, no overlay,
        # steals columns never rows). Its state lives on the view; the panel presents and asks, this
        # view runs the network and the edit.
        self.ai_panel = IdeAiPanel()
        self.ai_panel.display = False
        self._ai_open = False
        self._ai_mode = MODE_PLAN  # default PLAN from first open (owner ruling)
        # The kept plan transcript (role, text) — the build request's travelling context (§0m).
        self._ai_transcript: list[tuple[str, str]] = []
        # The plan/build in-flight latches (one ask per door, latest-wins by exclusive group).
        self._ai_busy_plan = False
        self._ai_busy_build = False
        # The parked build proposal: what was asked, the empty range at the cursor, the coherence
        # stamp, and the buffer + token it belongs to (the drift pin). Frozen until it lands.
        self._build: Optional[_BuildEntry] = None
        self._build_token = 0
        # The body now carries three columns: tree, editor, panel (tree-less: editor, panel).
        if self.file_tree is not None:
            self.body = Horizontal(self.file_tree, self.edit, self.ai_panel, id="ide-body")
        else:
            self.body = Horizontal(self.edit, self.ai_panel, id="ide-body")
        self.output_status = Static("", id="ide-output-status")
        self.output = Vertical(
            Horizontal(
                Static(f"[b]{_('output')}[/b]", id="ide-output-title"),
                self.output_status,
                BarChip("x " + _("close"), id="ide-output-hide"),
                id="ide-output-bar",
            ),
            id="ide-output",
        )
        self.gap = Static("", id="ide-toolbar-gap")
        self.main = Vertical(
            self.gap, self.bar, self.body, self.output, self.shortcuts, id="ide-main"
        )
        self.bottom = Horizontal(self.shortcuts_toggle, id="ide-bottom")

    def compose(self):
        yield self.main
        yield self.bottom

    async def on_mount(self) -> None:
        if not self.buffers:
            await self._add_buffer()  # the window always starts with one fresh buffer
        self._paint_status()
        self._paint_shortcuts_state()
        if self._pending_open_path is not None:
            path, self._pending_open_path = self._pending_open_path, None
            self.open_path(path)

    def on_unmount(self) -> None:
        self._torn_down = True
        for worker in self.workers:
            worker.cancel()
        # IDE-AI-1: the AI workers died above with every other worker (the plan/build groups spawn
        # no child — urllib, not argv — so there is nothing to reap; the request thread ends inside
        # its own socket bound, §0c). The view drops its references; the token bump makes even a
        # worker that races the cancel gate discardable at the result gate (docs §0m).
        self._build = None
        self._build_token += 1
        self._ai_busy_plan = False
        self._ai_busy_build = False

    def initial_focus(self) -> Optional[IdeTextArea]:
        """The window's keyboard belongs to the text (§4 `Window.focus_content`, the Editor's rule)."""
        return self.area

    def on_resize(self, event) -> None:
        """IDE-AI-1: a window shrunk past the panel's floor loses the PANEL, never the editor.

        The dock declines exactly as the editor's region does (one status word, nothing clipped):
        the floors exist so a control is never cut from its own label (§11 E's posture)."""
        if self._ai_open:
            width, height = event.size
            if width < IDE_AI_MIN_COLS or height < IDE_AI_MIN_ROWS:
                self._close_ai_panel()
                self._note = _("AI panel closed — window too small")
                self._paint_status()

    # -- buffers and tabs ---------------------------------------------------------------

    async def _add_buffer(self, title: str = "") -> Buffer:
        """Create a buffer, register it, and mount its pane (the one door panes enter by)."""
        self._buffer_seq += 1
        buffer = Buffer(
            f"ide-buffer-{self._buffer_seq}", title or _("untitled"),
            line_numbers=self._settings.show_line_numbers,
            soft_wrap=self._settings.soft_wrap,
        )
        self.buffers[buffer.pane_id] = buffer
        await self.tabs.add_pane(buffer.pane)
        self._paint_tab(buffer)
        return buffer

    @property
    def active(self) -> Optional[Buffer]:
        return self.buffers.get(self.tabs.active) if self.tabs.active else None

    @property
    def area(self) -> Optional[IdeTextArea]:
        """The active buffer's text area — the name the tests and the status line read."""
        buffer = self.active
        return buffer.area if buffer is not None else None

    @property
    def path(self) -> Optional[Path]:
        buffer = self.active
        return buffer.path if buffer is not None else None

    @property
    def dirty(self) -> bool:
        buffer = self.active
        return buffer.dirty if buffer is not None else False

    def _buffer_for_area(self, area) -> Optional[Buffer]:
        for buffer in self.buffers.values():
            if buffer.area is area:
                return buffer
        return None

    def _buffer_name(self, buffer: Buffer) -> str:
        return buffer.path.name if buffer.path is not None else _("untitled")

    def _paint_tab(self, buffer: Buffer) -> None:
        """One tab label: the dirty marker is the same glyph the status line uses (§14)."""
        try:
            tab = self.tabs.get_tab(buffer.pane_id)
        except Exception:  # noqa: BLE001 - TabbedContent's TabError before the tabs row exists
            return
        tab.label = ("● " if buffer.dirty else "") + escape(
            strip_control(self._buffer_name(buffer)))

    async def _activate(self, buffer: Buffer) -> None:
        if self.tabs.active != buffer.pane_id:
            self.tabs.active = buffer.pane_id
        buffer.area.focus(scroll_visible=False)

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        # IDE-AI-1: a buffer switch invalidates any parked build proposal. The token bump drops an
        # in-flight answer at the result gate, and clears a shown proposal — the drift pin must fire
        # when the user switches buffers between proposal and accept, never apply into a buffer the
        # answer was not computed against (docs/ai-integration.md §0m).
        self._invalidate_build()
        buffer = self.active
        if buffer is not None:
            self._paint_status()
            self._sync_dirty_class()
            if self.area is not None and self.app.focused is not self.area:
                self.area.focus(scroll_visible=False)

    def action_next_buffer(self) -> None:
        """f4 — the tab bar answers clicks, this answers keyboards; there is no prev (f4 cycles)."""
        ids = list(self.buffers)
        if len(ids) < 2:
            return
        try:
            index = ids.index(self.tabs.active)
        except ValueError:
            index = -1
        self.tabs.active = ids[(index + 1) % len(ids)]

    # -- the bar ----------------------------------------------------------------------

    def on_bar_chip_clicked(self, event: BarChip.Clicked) -> None:
        """One handler for every chip in the window (§1: the widgets report, this view decides).

        Both doors read the same tables — `BAR_ACTIONS` for the toolbar, the dock's close chip and
        the toggle, `SHORTCUTS` for the popup's entries — and since C3 ruling C both dispatch
        through the desktop's ONE executor (`shell/actions.run`), the thin caller the editor's
        menu rows became. Nothing here implements anything: a chip is another way to press a key
        that already works — or, for the chord-less Close buffer row (R4), the door it does have.
        The returned coroutine is awaited by Textual's dispatcher, the same hand the C0 menu
        activation uses.
        """
        chip_id = event.chip.id or ""
        if chip_id in BAR_ACTIONS:
            return actions.run(self.app, BAR_ACTIONS[chip_id], self)
        if chip_id.startswith(f"{SHORTCUT_ID}-"):
            try:
                index = int(chip_id[len(SHORTCUT_ID) + 1:])
            except ValueError:
                return  # an id that is not a numbered entry is not this view's business
            return self._run_shortcut(index)

    def _run_shortcut(self, index: int) -> None:
        """Press a popup entry: put the panel away, then run the action it names."""
        if not 0 <= index < len(SHORTCUTS):
            return  # a stale or invented index does nothing (§6: a bad click is not a crash)
        # Close first, act second: several of these actions move focus (Open hands the keyboard to
        # the tree, a dialog pushes a screen), and the panel must already be out of that way. The
        # executor call is returned for Textual to await — no raw `getattr` survives (§C).
        self.action_hide_shortcuts()
        return actions.run(self.app, SHORTCUTS[index][0], self)

    def palette_actions(self) -> tuple[tuple[str, str, str], ...]:
        """C3 ruling B — the IDE's `palette_actions()` duck rows for `shell/palette.py`.

        One table again, the house way: the popup's own `SHORTCUTS` (deduplicated by action —
        `find_next` has two chords and one meaning), plus the two toolbar doors the popup never
        listed (`New`, `Open`), plus the text widget's edit keys — the same rows the Editor's
        hook mirrors, on the `area` target, where an empty selection stays the framework's
        clean `SkipAction` no-op (§C). `close_buffer` is *in*, which is R4's palette door for
        the action that lost its chord. Deliberately out: `cut` (the IDE owns no guarded cut
        door — §11 P9's size question is the Editor's, and inventing an unguarded palette cut
        is not this chunk) and `toggle_shortcuts` (a palette row should run the app's actions,
        not raise its overlays).
        """
        entries: list[tuple[str, str, str]] = [
            ("new", _("New"), "view"),
            ("open", _("Open"), "view"),
            ("copy", _("Copy"), "area"),
            ("paste", _("Paste"), "area"),
            ("undo", _("Undo"), "area"),
            ("redo", _("Redo"), "area"),
            # IDE-AI-1 (docs/ai-integration.md §0m): the panel's two doors, registered the ruling B
            # way — as `palette_actions()` rows the ContextActionProvider turns into
            # `NHS IDE ▸ AI panel` / `NHS IDE ▸ AI mode`. Both run the SAME view actions the f5 /
            # ctrl+b chords do (one executor, no second implementation), so the palette can open or
            # close the dock and flip PLAN/BUILD exactly as the keys do.
            ("toggle_ai_panel", _("AI panel"), "view"),
            ("toggle_ai_mode", _("AI mode"), "view"),
        ]
        seen = {action for action, _label, _scope in entries}
        for action, label, _chord in SHORTCUTS:
            if action in seen or action == "toggle_shortcuts":
                continue
            seen.add(action)
            entries.append((action, label, "view"))
        return tuple(entries)

    # -- the AI panel (IDE-AI-1, docs/ai-integration.md §0m) --------------------------------
    #
    # ONE docked panel, two modes. PLAN is a chat about the current file passed as READ-ONLY
    # context; it has no path to a buffer write. BUILD takes an instruction, shows the model's
    # proposed code in a diff/review surface, and applies it ONLY on an explicit accept, as ONE
    # undo entry at the cursor. The plan transcript travels with the build request. The panel
    # presents and asks; this view owns the transport, the workers, the pin and the edit — the
    # editor's f5/f9 region contract (docs §0f/§0g/§0h), copied into this app and adapted to
    # `IdeTextArea` and the `Buffer` objects in `self.buffers`.

    def _ai_settings(self) -> AiSettings:
        """The live `config.ai` section (the Control Panel mutates the same object: LIVE)."""
        config = getattr(self._desktop, "config", None)
        section = getattr(config, "ai", None)
        return section if section is not None else AiSettings()

    def _ai_service(self) -> AiService:
        """The transport against the live section. A bare harness gets shipped defaults (off)."""
        return AiService(self._ai_settings())

    def _ai_buffer_key(self) -> str:
        """Buffer identity for the revision pin: the PANE id, unique per buffer.

        The pin hashes this plus the whole document text and the range, so switching to another
        tab moves the key even when two buffers hold identical bytes (two untitled tabs) — the
        drift pin fires on a buffer switch, not only on an edit (docs §0m).
        """
        buffer = self.active
        return buffer.pane_id if buffer is not None else "none"

    def _invalidate_build(self) -> None:
        """Drop any parked build proposal: the token bump is the gate every worker/apply hits."""
        self._build_token += 1
        self._build = None
        self._ai_busy_build = False
        panel = self.ai_panel
        if panel is not None:
            panel.clear_proposal()
            panel.set_build_busy(False)

    def _cancel_ai_group(self, group: str) -> None:
        """Exact-group cancellation only, never a prefix (B2's closed lesson)."""
        for worker in self.workers:
            if worker.group == group:
                worker.cancel()

    def _hand_back_keyboard(self) -> None:
        """The ONE focus restore every panel teardown runs FIRST (the editor's Phase F rule).

        Hiding a subtree that HOLDS the focused widget fires `Widget._on_hide` → `blur()` →
        `Screen._reset_focus`, whose rescue picks an accident of the DOM and can end in
        `set_focus(None)` — leaving this view's f5/ctrl+b/f9 off every binding chain (the owner's
        editor repro, docs §0h). Moving the keyboard to the buffer area BEFORE the hide makes every
        later `_reset_focus` a no-op. `scroll_visible=False`: the view never scrolls on the user's
        behalf here.
        """
        if self._torn_down:
            return
        area = self.area
        if area is None or not area.is_mounted:
            return
        with contextlib.suppress(NoScreen):
            area.screen.set_focus(area, scroll_visible=False)

    def _ai_fits(self) -> tuple[bool, str]:
        """Both floors, one answer. Below either, opening refuses and the layout NEVER moves."""
        width, height = self.content_size
        if width < IDE_AI_MIN_COLS:
            return False, _("AI panel needs more room — widen this IDE window")
        if height < IDE_AI_MIN_ROWS:
            return False, _("AI panel needs more room — raise this IDE window")
        return True, ""

    @property
    def ai_open(self) -> bool:
        """The one fact the toggle and the panel both report — never two copies of it."""
        return self._ai_open

    @property
    def ai_mode(self) -> str:
        return self._ai_mode

    def action_toggle_ai_panel(self) -> None:
        """f5 — open, or (same key) close, the AI panel. A modal owns the keys; nothing moves it."""
        if self._torn_down:
            return
        if isinstance(self.app.screen, (PromptScreen, ChoiceScreen)):
            return  # a dialog owns the keyboard; nothing rearranges beneath it (§6)
        if self._ai_open:
            self._close_ai_panel()
            return
        ok, why = self._ai_fits()
        if not ok:
            self._report(why, severity="warning", title=_("AI"))
            return
        self._ai_open = True
        self.ai_panel.display = True
        self.ai_panel.show_mode(self._ai_mode)  # default PLAN from the first open
        self._note = None
        self._paint_status()

    def action_toggle_ai_mode(self) -> None:
        """ctrl+b / the split button / the palette row — flip PLAN and BUILD.

        If the panel is closed, flipping the mode opens it too (a mode flip on an invisible panel
        would be a change nobody can see); below the floor it declines with the same honest note.
        """
        if self._torn_down:
            return
        if isinstance(self.app.screen, (PromptScreen, ChoiceScreen)):
            return
        if not self._ai_open:
            self.action_toggle_ai_panel()
            return
        self._set_ai_mode(MODE_BUILD if self._ai_mode == MODE_PLAN else MODE_PLAN)

    def _set_ai_mode(self, mode: str) -> None:
        if mode == self._ai_mode:
            return
        # Leaving a mode cancels its in-flight worker by EXACT group; its settled state survives
        # (the transcript is kept; a proposal parked in build dies when you visit plan).
        if mode == MODE_BUILD:
            self._cancel_ai_group("ide-ai-plan")
            self._ai_busy_plan = False
            self.ai_panel.set_plan_busy(False)
        else:
            self._cancel_ai_group("ide-ai-build")
            self._invalidate_build()
        self._ai_mode = mode
        self.ai_panel.show_mode(mode)
        self._paint_status()

    def _close_ai_panel(self) -> None:
        """f5 again, esc, or a resize below the floor: the dock shuts and every door stops."""
        self._hand_back_keyboard()
        self._cancel_ai_group("ide-ai-plan")
        self._cancel_ai_group("ide-ai-build")
        self._ai_busy_plan = False
        self._ai_busy_build = False
        self._invalidate_build()  # a proposal whose review surface was closed dies at its gate
        self.ai_panel.set_plan_busy(False)
        self.ai_panel.display = False
        self._ai_open = False
        self._paint_status()

    # -- the panel's messages ---------------------------------------------------------------

    def on_ide_ai_panel_mode_toggle_requested(self, event: IdeAiPanel.ModeToggleRequested) -> None:
        self.action_toggle_ai_mode()

    def on_ide_ai_panel_close_requested(self, event: IdeAiPanel.CloseRequested) -> None:
        if self._ai_open:
            self._close_ai_panel()

    def on_ide_ai_panel_plan_sent(self, event: IdeAiPanel.PlanSent) -> None:
        if not self._ai_open or self._ai_mode != MODE_PLAN or self._ai_busy_plan:
            self.ai_panel.set_plan_busy(False)
            return  # one plan ask per window; a message for a door that is not open is dropped
        buffer = self.active
        if buffer is None or buffer.loading:
            self.ai_panel.set_plan_busy(False)
            return  # mid chunked-load: the file text is not settled to send as context (§11 P6)
        area = buffer.area
        settings = self._ai_settings()
        context, truncated = plan_file_context(
            list(area.document.lines), area.cursor_location[0], settings.inline_context_lines
        )
        # Honesty first: a large file is sent as a bounded excerpt around the cursor, and the panel
        # SAYS so — never a silent truncation (docs §0m; the `truncated=True` pattern).
        if truncated:
            self.ai_panel.set_note(
                _("file too large — sent an excerpt around the cursor")
            )
        self._ai_transcript.append(("user", event.question))
        self.ai_panel.append_turn(_("you"), event.question)
        self._ai_busy_plan = True
        self.run_worker(
            self._plan_worker(event.question, context), exclusive=True, group="ide-ai-plan"
        )

    async def _plan_worker(self, question: str, context: str) -> None:
        service = self._ai_service()
        reply = None
        try:
            reply = await asyncio.to_thread(service.plan_chat, question, context)
        except asyncio.CancelledError:
            raise  # panel closed / mode switched / window gone: the answer belongs to nobody
        except Exception as error:  # noqa: BLE001 - the AI must never crash an IDE window (§6)
            LOG.debug("ai plan degraded: %s", type(error).__name__)
        if self._torn_down or not self._ai_open or self._ai_mode != MODE_PLAN:
            return
        self._ai_busy_plan = False
        self.ai_panel.set_plan_busy(False)
        if reply is None:
            self.ai_panel.set_note(_("the request failed"))
            return
        if reply.error is not None:
            self.ai_panel.set_note(self._ai_error_note(service, reply.error))
            return
        self._ai_transcript.append(("assistant", reply.text))
        self.ai_panel.append_turn(_("model"), reply.text)
        if not reply.truncated:
            self.ai_panel.set_note("")

    def on_ide_ai_panel_build_sent(self, event: IdeAiPanel.BuildSent) -> None:
        if not self._ai_open or self._ai_mode != MODE_BUILD or self._ai_busy_build:
            self.ai_panel.set_build_busy(False)
            return
        buffer = self.active
        if buffer is None or buffer.loading:
            self.ai_panel.set_build_busy(False)
            return  # coordinates are not stable enough to pin mid-load (§11 P6)
        area = buffer.area
        cursor = tuple(area.cursor_location)
        transcript, t_truncated = plan_transcript_context(self._ai_transcript)
        if t_truncated:
            self.ai_panel.set_status(_("plan too long — sent the recent part"))
        # Fresh ask supersedes anything parked: invalidate first, then adopt the new entry.
        self._invalidate_build()
        entry = _BuildEntry(
            token=self._build_token,
            pane_id=buffer.pane_id,
            start=cursor,
            end=cursor,  # INSERT AT CURSOR: the empty range at the cursor (docs §0m)
            pin=revision_pin(buffer.pane_id, area.text, cursor, cursor),
            instruction=event.instruction,
            cursor=cursor,
        )
        self._build = entry
        self._ai_busy_build = True
        self.ai_panel.set_build_busy(True)
        self.run_worker(self._build_worker(entry), exclusive=True, group="ide-ai-build")

    async def _build_worker(self, entry: _BuildEntry) -> None:
        service = self._ai_service()
        transcript, _cut = plan_transcript_context(self._ai_transcript)
        reply = None
        try:
            reply = await asyncio.to_thread(service.build_edit, entry.instruction, transcript)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - never crash the window (§6)
            LOG.debug("ai build degraded: %s", type(error).__name__)
        if self._torn_down or self._build_token != entry.token or self._build is not entry:
            return  # the buffer, the mode, or the window moved on (§0 P4: is_mounted lies)
        self._ai_busy_build = False
        self.ai_panel.set_build_busy(False)
        if reply is None:
            self.ai_panel.set_status(_("the request failed"))
            return
        if reply.error is not None:
            note = self._ai_error_note(service, reply.error)
            self.ai_panel.set_status(note)
            self._report(note, severity="warning", title=_("AI build"))
            return
        proposed = extract_replacement(reply.text)
        if not proposed:
            self.ai_panel.set_status(_("the model returned no code"))
            self._report(
                _("the model returned no code — nothing was proposed"),
                severity="warning", title=_("AI build"),
            )
            return
        # Extraction feeds the review surface ONLY — from here to the buffer there is exactly one
        # decision (Accept), one re-check (the pin), and one edit (TextArea.replace).
        self._build = dataclass_replace(entry, replacement=proposed)
        live = self.active
        old_text = "" if live is None else self._range_text(live.area, entry.start, entry.end)
        self.ai_panel.show_proposal(old_text, proposed, entry.instruction)

    def _range_text(self, area, start: tuple[int, int], end: tuple[int, int]) -> str:
        """The exact text an apply would replace — empty for the collapsed cursor range."""
        if start == end:
            return ""
        lines = list(area.document.lines)
        if start[0] == end[0]:
            return lines[start[0]][start[1]:end[1]]
        parts = [lines[start[0]][start[1]:]]
        for row in range(start[0] + 1, end[0]):
            parts.append(lines[row])
        parts.append(lines[end[0]][:end[1]])
        return "\n".join(parts)

    def on_ide_ai_panel_accept_requested(self, event: IdeAiPanel.AcceptRequested) -> None:
        self._apply_build_proposal()

    def on_ide_ai_panel_reject_requested(self, event: IdeAiPanel.RejectRequested) -> None:
        self._reject_build_proposal()

    def _apply_build_proposal(self) -> None:
        entry, self._build = self._build, None
        self._ai_busy_build = False
        panel = self.ai_panel
        panel.set_build_busy(False)
        # The mode gate, asked again here: plan mode has NO write path, and this is the only door
        # that writes. A build entry can only exist in build mode, but the belt makes "plan cannot
        # write" structural, not a hope (the test proves no plan-mode path reaches a mutation).
        if self._ai_mode != MODE_BUILD:
            self._report(_("plan mode cannot edit the buffer"), severity="warning", title=_("AI build"))
            return
        if entry is None or not entry.replacement:
            panel.clear_proposal()
            panel.set_status(_("the proposal is no longer live"))
            self._report(_("the AI build proposal is no longer live — nothing was applied"),
                         severity="warning", title=_("AI build"))
            return
        buffer = self.active
        if self._torn_down or buffer is None or buffer.pane_id != entry.pane_id \
                or self._build_token_is_stale(entry):
            self._report(_("the buffer changed while the review was open — nothing was applied"),
                         severity="warning", title=_("AI build"))
            return
        area = buffer.area
        # The pin, asked now: hash of the WHOLE live document + range + buffer identity against what
        # the send captured. ANY change since capture — a keystroke, a save, a buffer switch —
        # refuses the edit outright (v1: re-invoke, never re-anchor; docs §0f/§0m).
        live_pin = revision_pin(entry.pane_id, area.text, entry.start, entry.end)
        if live_pin != entry.pin:
            panel.clear_proposal()
            panel.set_status(_("refused — the document changed"))
            self._note = _("document changed — AI build refused")
            self._report(
                _("the document changed since the proposal — nothing was applied; "
                   "press f5 to ask again"),
                severity="warning", title=_("AI build"),
            )
            self._paint_status()
            return
        # Apply: the same edit door every real edit uses. `history.checkpoint()` first so the
        # replacement is its OWN undo batch whatever preceded it; ONE `replace()` = one `Edit` =
        # one `history.record` (verified at the venv source, §0f) = one ctrl+z reverses it whole.
        area.history.checkpoint()
        area.replace(entry.replacement, entry.start, entry.end, maintain_selection_offset=False)
        # Phase F caret rule: the caret ENDS at the end of what was applied, keyboard in the text.
        end = edit_end_location(entry.start, entry.replacement)
        if tuple(area.cursor_location) != end:
            area.move_cursor(end)
        self._hand_back_keyboard()
        row = entry.start[0] + 1
        panel.clear_proposal()
        panel.set_status(_("applied at line {row}").format(row=row))
        self._note = _("applied AI build (line {row})").format(row=row)
        self._paint_status()

    def _build_token_is_stale(self, entry: _BuildEntry) -> bool:
        """True when the build generation moved past this entry (a buffer switch bumped it)."""
        return entry.token != self._build_token

    def _reject_build_proposal(self) -> None:
        entry, self._build = self._build, None
        self._ai_busy_build = False
        panel = self.ai_panel
        panel.set_build_busy(False)
        panel.clear_proposal()
        panel.set_status(_("rejected — nothing changed"))
        self._note = _("AI build rejected — nothing changed")
        self._paint_status()
        # Phase F: a reject wrote nothing — the caret goes back exactly where the capture took it,
        # and the keyboard returns to the text (the region's one shared restore).
        if entry is not None:
            area = self.area
            if area is not None and tuple(area.cursor_location) != entry.cursor:
                area.move_cursor(entry.cursor)
        self._hand_back_keyboard()

    def _ai_error_note(self, service: AiService, error) -> str:
        """One `AiErrorKind` → one line. The service raises nothing, so this table *is* the
        panel's failure surface (docs §0c's degradation grammar, copied to the IDE doors)."""
        kind = error.kind
        if kind is AiErrorKind.DISABLED:
            return _("AI is off — turn it on in Control Panel ▸ AI")
        if kind is AiErrorKind.NOT_CONFIGURED:
            return _("No model configured — set one in Control Panel ▸ AI")
        if kind is AiErrorKind.EMPTY_PROMPT:
            return _("Nothing was asked")
        if kind is AiErrorKind.PROMPT_TOO_LARGE:
            return _("prompt too long — {detail}").format(
                detail=fit(strip_control(error.detail), 120))
        if kind is AiErrorKind.TIMEOUT:
            return _("model did not respond in time — it may be loading; try again")
        if kind is AiErrorKind.UNREACHABLE:
            return _("cannot reach {endpoint} — is Ollama running?").format(
                endpoint=service.origin() or "the endpoint")
        if kind is AiErrorKind.MODEL_MISSING:
            return _("the configured model is not on that endpoint — pick one in Control Panel ▸ AI")
        return _("the endpoint answered badly — {detail}").format(
            detail=fit(strip_control(error.detail), 120))

    # -- the shortcut popup -------------------------------------------------------------

    @property
    def shortcuts_open(self) -> bool:
        """The one fact the toggle and the panel both report — never two copies of it."""
        return self.has_class("show-shortcuts")

    def action_show_shortcuts(self) -> None:
        """Raise the popup over the panes; the toggle says so. Focus stays where it was.

        A `BarChip` is chrome, not a field: it does not take the keyboard (§7 — the mouse is the
        optional courtesy, the chords already reach every entry). Keeping the caret in the text
        area means `esc`/a chord still runs the *editor's* keys, and the backdrop still answers
        any click outside the sheet, so nothing about dismissal changes.
        """
        if self.shortcuts_open:
            return
        self.set_class(True, "show-shortcuts")
        self._paint_shortcuts_state()

    def action_hide_shortcuts(self) -> None:
        """Put the popup away. The same door serves the toggle, an outside click and an entry."""
        if not self.shortcuts_open:
            return
        self.set_class(False, "show-shortcuts")
        self._paint_shortcuts_state()
        area = self.area
        if area is not None and not isinstance(self.app.screen, (PromptScreen, ChoiceScreen)):
            area.focus(scroll_visible=False)

    def action_toggle_shortcuts(self) -> None:
        """The `Shortcuts` chip: raise the sheet, or put the one that is up away."""
        if self.shortcuts_open:
            self.action_hide_shortcuts()
        else:
            self.action_show_shortcuts()

    def on_shortcut_backdrop_dismissed(self, event: ShortcutBackdrop.Dismissed) -> None:
        """A press on the sheet outside the panel closes it — and the toggle follows the state.

        The click never reaches the widget underneath (the backdrop is what the hit test answers),
        so dismissing cannot type into the editor, move the cursor or press a toolbar chip; and
        the panel stops presses and clicks inside itself, so pressing an entry, its border or its
        padding can never take the sheet down by accident.
        """
        event.stop()
        self.action_hide_shortcuts()

    def on_click(self, event: events.Click) -> None:
        """The one row the backdrop does not reach: the toggle's own strip.

        A press anywhere in it that is not the toggle is still a click outside the panel, and
        stopping it here keeps that click from meaning anything else. The toggle stops its own
        click first (`BarChip.on_click`, the `Button._on_click` contract kept), so pressing the
        chip stays the second way to close rather than closing and immediately reopening.
        """
        if self.shortcuts_open:
            event.stop()
            self.action_hide_shortcuts()

    def _paint_shortcuts_state(self) -> None:
        """One paint door for the toggle's look, called from every state change (§14).

        The chip mirrors the panel and nothing else, so opening by click or by action, and
        closing by click, by outside click or by running an entry, all leave the same answer.
        The `on` class is the whole look — the NHS `$primary` ground plus bold (colour never the
        only cue, §14) — so no second state flag can drift from the sheet's visibility.
        """
        self.shortcuts_toggle.set_class(self.shortcuts_open, "on")

    # -- status -----------------------------------------------------------------------

    def buffer_name(self) -> str:
        # NOT `_name`: `Widget._name` is a Textual internal (the Editor's §0 P1 note applies).
        buffer = self.active
        if buffer is None:
            return _("New file")
        return self._service.display_path(buffer.path) if buffer.path is not None else _("New file")

    def _status_text(self) -> str:
        buffer = self.active
        lines = buffer.area.document.line_count if buffer is not None else 1
        mark = (
            DIRTY_MARK if buffer is not None and buffer.dirty
            else (CLEAN_MARK if buffer is not None and buffer.path is not None else "")
        )
        language = _("plain text") if buffer is None or not buffer.language else str(buffer.language)
        cursor = ""
        if buffer is not None:
            row, column = buffer.area.cursor_location
            cursor = _(" · {row}:{column}").format(row=row + 1, column=column + 1)
        many = f" · {len(self.buffers)}" if len(self.buffers) > 1 else ""
        note = f" [yellow]{escape(self._note)}[/yellow]" if self._note else ""
        return (f"[b]{escape(self.buffer_name())}[/b]  {mark}  "
                f"[dim]{escape(language)} · {lines} lines{cursor}{many}[/dim]{note}")

    def _paint_status(self) -> None:
        if self._torn_down:
            return
        self.status.update(self._status_text())

    def _sync_dirty_class(self) -> None:
        self.set_class(self.dirty, "dirty")

    def _mark_dirty(self, buffer: Buffer) -> None:
        if not buffer.dirty:
            buffer.dirty = True
            self._paint_tab(buffer)
            if buffer is self.active:
                self.set_class(True, "dirty")
                self._paint_status()

    def _mark_clean(self, buffer: Buffer) -> None:
        buffer.dirty = False
        if buffer is self.active:
            self._allow_close = False
        self._paint_tab(buffer)
        self._sync_dirty_class()

    def on_text_area_changed(self, event) -> None:
        # 8.2.8 fact (measured): `TextArea.Changed` carries the sending widget as `control`
        # (`.text_area`/`.control`, no `.sender` public attribute) — with tabs there are
        # several areas posting here, so the sender *is* the routing fact.
        buffer = self._buffer_for_area(event.control)
        if buffer is None:
            return
        if buffer.feed_pending:
            # This `Changed` is one our own feed operations posted (counted exactly, one per
            # `load_text`/`insert`) — not a user edit. A counter, not a flag: the feed's messages
            # are queued on the text area's pump and bubble to this view's pump asynchronously,
            # so no inline flag flip can promise to still be set when they dispatch (§11 P6).
            buffer.feed_pending -= 1
            return
        self._mark_dirty(buffer)

    def on_text_area_selection_changed(self, event) -> None:
        # The cursor line:column in the status is a fact the user checks before a goto or a run;
        # Textual posts `SelectionChanged` for every cursor move, and painting one row of text is
        # cheaper than any timer (§8: no new interval, §14: the status is the surface).
        self._paint_status()

    # -- open (via the tree, via the bar, via `request_path`) -----------------------------

    def action_open(self) -> None:
        """The bar's Open hands the keyboard to the tree — selecting a file *is* the dialog."""
        if self.file_tree is not None:
            self.file_tree.focus()
            self._note = _("pick a file in the tree (enter opens)")
            self._paint_status()
            return
        # With the tree configured off (`ide.show_file_tree`, Control Panel: IDE category) the
        # prompt is the same door the editor already uses for a typed path: one question, one
        # answer, straight into the ordinary `open_path` machine — no second open mechanism (§1).
        if isinstance(self.app.screen, PromptScreen):
            return  # a prompt (or dialog) already owns the keys — the §11 P6 guard, as-is
        self.app.push_screen(
            PromptScreen(
                _("Open file"),
                _("path to open · enter opens · esc cancels"),
                hint=_("enter opens · esc cancels"),
            ),
            lambda text: self._open_prompted(text),
        )

    def _open_prompted(self, text: str) -> None:
        text = text.strip()
        if text:
            self.open_path(text)

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected) -> None:
        self.open_path(event.path)

    def request_path(self, path: str) -> None:
        """§11 P14: the external-open door (§3 duck-hook family) — the IDE opens files too."""
        if self.is_mounted:
            self.open_path(path)
        else:
            self._pending_open_path = str(path)

    def open_path(self, target: Union[Path, str]) -> None:
        """Open a tree selection or an external hand-over — into a tab, never over a dirty one.

        Tabs removed the question the old flow asked: opening a file no longer overwrites a
        buffer, so a dirty buffer simply *stands* — the dialog belongs to close, where bytes
        would actually be lost. Three cases, in order:
        """
        self.run_worker(self._open_flow(Path(str(target))), exclusive=True, group="ide-io")

    async def _open_flow(self, target: Path) -> None:
        expanded = self._service.expand(target)
        # 1. Already open: activate. A clean tab re-reads from disk (the file is the truth, the
        #    Editor's rule); a dirty tab keeps its bytes untouched and says so.
        for buffer in self.buffers.values():
            if buffer.path is not None and buffer.path == expanded:
                await self._activate(buffer)
                if buffer.dirty:
                    self._note = _("{name} keeps its unsaved changes").format(name=buffer.path.name)
                    self._paint_status()
                    return
                try:
                    await self._read_into(buffer, expanded)
                except asyncio.CancelledError:
                    if buffer.loading:
                        # A reload of a big file feeds in chunks and yields (§11 P6); a cancel
                        # between chunks leaves a *partial* document. Clearing is honest, marking
                        # the buffer dirty is mandatory — a half-loaded buffer must never read as
                        # clean bytes that match disk (§6).
                        self._reset_buffer(buffer)
                        buffer.dirty = True
                        self._paint_tab(buffer)
                        self._report(_("reload of {name} was interrupted — the buffer is empty "
                                       "and marked modified").format(name=target.name),
                                     severity="warning", title=_("IDE Open"))
                    raise
                return
        # 2. The starter buffer (untitled, empty, clean) is *filled*, not stacked behind.
        buffer = self.active
        if (
            buffer is not None and buffer.path is None and not buffer.dirty
            and buffer.area.text == ""
        ):
            try:
                await self._read_into(buffer, target)
            except asyncio.CancelledError:
                self._reset_buffer(buffer)  # an interrupted fill leaves no half-loaded ghost
                raise
            return
        # 3. A new tab — up to the cap, and the cap refuses loudly rather than silently.
        if len(self.buffers) >= MAX_BUFFERS:
            self._note = _("buffer cap is {cap} — close one first").format(cap=MAX_BUFFERS)
            self._report(
                _("This IDE holds {cap} buffers — close one before opening {name}.").format(
                    cap=MAX_BUFFERS, name=target.name),
                severity="warning", title=_("IDE Open"),
            )
            self._paint_status()
            return
        buffer = await self._add_buffer(title=escape(target.name))
        try:
            ok = await self._read_into(buffer, target)
        except asyncio.CancelledError:
            # `open_path` runs this on an *exclusive* worker (§8: latest wins), so a second
            # click cancels an in-flight read mid-feed. The half-made tab must not survive the
            # cancellation: unregister, and let the mount's own message pump finish the removal.
            self.buffers.pop(buffer.pane_id, None)
            if not self._torn_down:
                self.call_next(self._drop_pane, buffer.pane_id)
            raise
        if ok:
            await self._activate(buffer)
        else:  # a failed first read must not leave an empty tab standing
            del self.buffers[buffer.pane_id]
            await self.tabs.remove_pane(buffer.pane_id)

    async def _drop_pane(self, pane_id: str) -> None:
        """Finish a cancellation's cleanup on the mount's own queue: a pane whose mount raced
        the cancellation may or may not exist — removing it either way is the whole request."""
        try:
            await self.tabs.remove_pane(pane_id)
        except Exception:  # noqa: BLE001 - TabError when the half-mounted pane never landed
            pass

    def _reset_buffer(self, buffer: Buffer) -> None:
        """Undo an interrupted fill. The already-counted feed messages stay counted (they are
        still queued and will be absorbed); the reset adds exactly one more to its own tally."""
        buffer.loading = False
        buffer.feed_pending += 1  # the `load_text("")` posts one `Changed` to absorb
        buffer.area.load_text("")
        buffer.area.history.clear()
        buffer.area.move_cursor((0, 0))
        buffer.dirty = False
        self._sync_dirty_class()
        self._paint_status()

    async def _read_into(self, buffer: Buffer, target: Path) -> bool:
        """Read through the service door, feed the buffer, land the facts. False = refused."""
        if buffer.loading:
            self._report(_("Still loading {name}").format(name=target.name),
                          severity="warning", title=_("IDE Open"))
            return False
        read = await asyncio.to_thread(self._service.read_document, target)
        if self._torn_down:
            return False  # pragma: no cover - the window closed mid-read
        if read.error is not None:
            self._note = strip_control(read.error)
            self._report(read.error, severity="warning", title=_("IDE Open"))
            self._paint_status()
            return False
        buffer.loading = True
        await self._load_into_area(buffer, read.text)
        buffer.path = self._service.expand(target)
        # A declaration first, a colour only if the environment can paint one: the guarded door
        # in `editing.apply_language` (§10: the optional `syntax` extra decides; §6: never a crash).
        self._declare_language(buffer)
        # The feed's `Changed` messages are still in flight when this returns — the counted guard
        # in `on_text_area_changed` absorbs them, so the clean mark here is safe to apply inline.
        buffer.loading = False
        self._mark_clean(buffer)
        self._note = None
        self.opens += 1
        self._paint_tab(buffer)
        self._paint_status()
        return True

    def _declare_language(self, buffer: Buffer) -> Optional[str]:
        """Declare the buffer's language, honouring `ide.syntax_highlighting` (Control Panel).

        Off means declaring `None` — Textual's own plain-document path, the same state a missing
        grammar falls to — so the config switch rides the *existing* door rather than growing a
        second one, and the answer is a colour decision that can never fail the buffer (§6).
        """
        if not self._settings.syntax_highlighting or buffer.path is None:
            return apply_language(buffer.area, None)
        return apply_language(buffer.area, language_for(buffer.path))

    async def _load_into_area(self, buffer: Buffer, text: str) -> None:
        """Chunk the document build so no single hop blocks the loop (§8, §11 P6's measurement).

        Each `load_text`/`insert` posts exactly one `Changed` (8.2.8); `buffer.feed_pending`
        counts them so the view's handler can absorb its own noise without trusting any queue
        ordering.
        """
        area = buffer.area
        buffer.feed_pending += 1
        area.load_text("")
        for start in range(0, len(text), FEED_CHUNK_BYTES):
            buffer.feed_pending += 1
            area.insert(text[start:start + FEED_CHUNK_BYTES], location=area.document.end,
                        maintain_selection_offset=False)
            await asyncio.sleep(0)
        area.history.clear()  # a load is not undoable "unsaved edits" (the Editor's rule)
        area.move_cursor((0, 0))

    # -- new ---------------------------------------------------------------------------

    def action_new(self) -> None:
        """A new untitled tab. Nothing is asked: no buffer is lost by starting another one."""
        if isinstance(self.app.screen, (PromptScreen, ChoiceScreen)):
            return
        buffer = self.active
        if buffer is not None and buffer.path is None and not buffer.dirty and buffer.area.text == "":
            self._note = _("already on a fresh buffer")
            self._paint_status()
            buffer.area.focus(scroll_visible=False)
            return
        if len(self.buffers) >= MAX_BUFFERS:
            self._report(_("This IDE holds {cap} buffers — close one first.").format(
                cap=MAX_BUFFERS), severity="warning", title=_("IDE New"))
            return
        self.run_worker(self._new_buffer_worker(), exclusive=False, group="ide-new")

    async def _new_buffer_worker(self) -> None:
        buffer = await self._add_buffer()
        await self._activate(buffer)
        self._note = _("new file — not created until you save")
        self._paint_status()

    # -- save ---------------------------------------------------------------------------

    def action_save(self) -> None:
        buffer = self.active
        if buffer is None:
            return
        if buffer.loading:
            self._report(_("Still loading — saving now would write a partial buffer"),
                         severity="warning", title=_("IDE Save"))
            return
        if buffer.path is None:
            self._ask_save_name()  # an unnamed buffer has no target; asking is the only honest save
            return
        self.save_to(buffer.path)

    def action_save_as(self) -> None:
        if isinstance(self.app.screen, PromptScreen):
            return
        self._ask_save_name()

    def _ask_save_name(self) -> None:
        if isinstance(self.app.screen, PromptScreen):
            return
        buffer = self.active
        self.app.push_screen(
            PromptScreen(
                _("Save as"),
                _("From {root} down; the folder must exist.").format(
                    root=self._service.display_path(self._service.boundary)),
                placeholder=str(buffer.path) if buffer is not None and buffer.path is not None else "",
                hint=_("enter saves · esc cancels"),
            ),
            self._prompt_save_name,
        )

    def _prompt_save_name(self, text: str) -> None:
        # Esc answers "" — the buffer keeps waiting for a name; nothing is stranded (§11 P14).
        if not text.strip():
            self._after_save = None
            self._exec_pending = None
            return
        self.save_to(Path(text.strip()))

    def save_to(self, target: Union[Path, str]) -> None:
        buffer = self.active
        if buffer is None:
            return
        self.run_worker(self._save_worker(buffer, Path(str(target))), exclusive=True, group="ide-io")

    async def _save_worker(self, buffer: Buffer, target: Path) -> None:
        text = buffer.area.text
        result = await asyncio.to_thread(self._service.save_document, target, text)
        self.saves.append(result)
        if self._torn_down:
            return  # pragma: no cover - the window closed while the write ran
        if not result.ok:
            # A failed save says so; the buffer stays dirty and nothing continues (§11 P6/P14).
            self._after_save = None
            self._exec_pending = None
            self._note = _("save failed")
            self._report(result.error or result.reason, severity="error", title=_("IDE Save"))
            self._paint_status()
            return
        buffer.path = result.path
        self._declare_language(buffer)
        self._mark_clean(buffer)
        self._paint_tab(buffer)
        self._note = _("saved {time}").format(time=time.strftime("%H:%M:%S"))
        self._paint_status()
        resume, self._after_save = self._after_save, None
        exec_resume, self._exec_pending = self._exec_pending, None
        if resume == "close":
            self._permit_close()
        elif resume == "close-buffer":
            await self._close_buffer(buffer)
        elif exec_resume is not None and buffer.path is not None:
            self._start_exec(exec_resume, buffer)

    # -- run and check (§5's one door: argv to the launcher, output to the dock) ------------

    def action_run(self) -> None:
        self._exec_request("run")

    def action_check(self) -> None:
        self._exec_request("check")

    def _exec_request(self, mode: str) -> None:
        if self._desktop is None or getattr(self._desktop, "launcher", None) is None:
            self._report(_("this window has no desktop launcher — cannot {mode}").format(mode=mode),
                         severity="warning", title=_("IDE"))
            return
        if isinstance(self.app.screen, (PromptScreen, ChoiceScreen)):
            return  # a dialog already owns the answer; do not stack a second question
        buffer = self.active
        if buffer is None or buffer.loading:
            return
        if buffer.path is None:
            # Nothing on disk to run: naming the buffer is the first step, the save the second,
            # and `exec_pending` ties them to the run the user actually asked for.
            self._exec_pending = mode
            self._ask_save_name()
            return
        argv = exec_argv(mode, buffer.language or "", buffer.path)
        if argv is None:
            self._report(
                _("{name} is edited here, not run — this IDE runs Python and Bash.").format(
                    name=self._buffer_name(buffer)),
                severity="info", title=_("IDE"),
            )
            return
        if buffer.dirty:
            self._exec_pending = mode
            self.app.push_screen(
                ChoiceScreen(
                    _("Unsaved changes"),
                    _("{buffer} has changes that are not saved. Run the disk copy, or save first?")
                    .format(buffer=self.buffer_name()),
                    RUN_CHOICES,
                ),
                self._exec_choice,
            )
            return
        self._start_exec(mode, buffer)

    def _exec_choice(self, value: Optional[str]) -> None:
        mode, self._exec_pending = self._exec_pending, None
        if mode is None:
            return
        if value == "save":
            self._exec_pending = mode  # the save worker picks it up when the bytes land
            self.action_save()
            return
        buffer = self.active
        if value == "disk" and buffer is not None and buffer.path is not None:
            self._start_exec(mode, buffer)

    def _start_exec(self, mode: str, buffer: Buffer) -> None:
        argv = exec_argv(mode, buffer.language or "", buffer.path)
        if argv is None:  # pragma: no cover - guarded by _exec_request; belt for the resume path
            return
        self.run_worker(self._exec_worker(mode, buffer, argv), exclusive=True, group="ide-exec")

    async def _exec_worker(self, mode: str, buffer: Buffer, argv: list[str]) -> None:
        await self._clear_output()  # the dock owns one child: a new run stops the old one
        # §13/P21: translation keys are literals only, so the two modes spell themselves out
        # rather than running through `_(mode)`.
        template = _("run {name}") if mode == "run" else _("check {name}")
        label = template.format(name=self._buffer_name(buffer))
        launch = await self._desktop.launcher.launch(argv, title=label)
        worker = self._worker()
        if (worker is not None and worker.is_cancelled) or self._torn_down:
            # A run whose window raced away must not leave an unowned child behind (§8).
            await self._desktop.launcher.stop(launch)
            return
        self._output_launch = launch
        self._exec_token += 1
        token = self._exec_token
        content = ProcessOutput(launch, self._desktop.launcher, self._desktop.config.launcher)
        self.output.mount(content)
        self.set_class(True, "show-output")
        self._paint_exec_status(launch, token)
        if not launch.alive:
            return  # a program that never started is already answered: `Error`, not a wait
        # The lifecycle door is the launcher's own reaper task — the one thing in the desktop
        # that *knows* the child finished — and not a clock: `_supervise` flips the state and
        # publishes when the process is gone and both pipes are drained (§8). `shield` because
        # this worker is the one that gets cancelled when the dock is hidden or a newer check
        # starts, and cancelling the wait must never cancel the reaping with it.
        try:
            await asyncio.shield(launch.watch)
        except asyncio.CancelledError:
            raise  # §8: the hide or the newer check owns the panel now, not this worker
        except Exception as error:  # noqa: BLE001 - a watcher that dies must not die with it (§6)
            self._paint_exec_verdict(_("Error"), "bold red", token)
            self._report(_("the {mode} of {name} ended without reporting ({kind})").format(
                             mode=mode, name=self._buffer_name(buffer),
                             kind=type(error).__name__),
                         severity="error", title=_("IDE"))
            return
        self._paint_exec_status(launch, token)

    def _paint_exec_status(self, launch: Launch, token: int) -> None:
        verdict, style = exec_verdict(launch)
        self._paint_exec_verdict(verdict, style, token)

    def _paint_exec_verdict(self, verdict: str, style: str, token: int) -> None:
        """Say what the child's own state says, and only while this run still owns the dock.

        The token is the whole anti-staleness story (§8): an awaited older check that finally
        lands after a newer one started, or after the panel was hidden, finds its generation
        superseded and paints nothing. Nothing here can leave the panel reading `Running…`.
        """
        if token != self._exec_token or self._torn_down:
            return
        self._exec_verdict = verdict
        self.output_status.update(f"[{style}]{escape(verdict)}[/]")
        self._note = verdict
        self._paint_status()

    def action_toggle_output(self) -> None:
        """f10 — the dock is the process's owner: hiding stops a live child and forgets it."""
        if not self.has_class("show-output"):
            self._note = _("no output yet — f8 runs, f9 checks")
            self._paint_status()
            return
        self.run_worker(self._clear_output(), exclusive=True, group="ide-exec")

    async def _clear_output(self) -> None:
        launch = self._output_launch
        self._output_launch = None
        # Retire this run's generation first: a worker still awaiting the reaper of the launch
        # being put away must not come back and repaint the panel (§8).
        self._exec_token += 1
        self._exec_verdict = ""
        if not self._torn_down:
            self.output_status.update("")
        self.set_class(False, "show-output")
        self.output.remove_children("ProcessOutput")
        if launch is not None and self._desktop is not None:
            if launch.alive:
                await self._desktop.launcher.stop(launch)
                self._note = _("stopped {name}").format(name=strip_control(launch.title))
            self._desktop.launcher.forget(launch.id)
        self._paint_status()

    # -- find / replace / go to line (§11 P18's machinery, copied per §2) -------------------

    def _search_area(self) -> Optional[IdeTextArea]:
        buffer = self.active
        if buffer is None or buffer.loading or self._replacing:
            return None  # never search mid-load or mid-replace: the buffer is not stable yet
        return buffer.area

    def action_find_prompt(self) -> None:
        """Ctrl+/ — ask for a literal string, then jump to its next occurrence."""
        self._ask_find(_("Find"), forward=True)

    def action_find_next(self) -> None:
        """f3 / Ctrl+] — next occurrence of the current query (prompts for one if there is none)."""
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

    def _select_match(self, area: IdeTextArea, at: tuple, length: int, wrapped: bool) -> None:
        # Assigning the selection highlights the match *and* scrolls it into view (Textual's own
        # cursor-follow) — the same order the Editor's §11 P18 uses to keep cursor, scroll and
        # the displayed row:col in step.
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
            self._report(_("enter a line number like 42 or 42:7"), severity="warning",
                         title=_("Go to line"))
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
        # screen always shows and Cancel is the only explicit no-op — the Editor's §11 P18 shape.
        self._replace_term = text
        self.app.push_screen(
            ChoiceScreen(
                _("Replace"),
                _("Replace “{find}” → “{replace}”?").format(
                    find=fit(strip_control(self._find_query), 30), replace=fit(strip_control(text), 30)
                ),
                (("all", "a", _("Replace all")),
                 ("one", "r", _("Replace next")),
                 ("cancel", "c", _("Cancel"))),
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
        # If the highlight is a current match, replace it; otherwise take the next occurrence from
        # the cursor. Both are real TextArea edits, so the buffer dirties through the same Changed
        # message a keystroke produces.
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
        # Same exclusive group as open/save (§8: latest wins) — a replace-all and a load or a
        # save must never interleave on the buffer.
        self.run_worker(self._replace_all_worker(), exclusive=True, group="ide-io")

    async def _replace_all_worker(self) -> None:
        """Rewrite every occurrence in bounded, resumable hops — §11 P18's shape, copied."""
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
                        break  # a consistent prefix stands; the finally clears the flag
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

    def _worker(self):
        """The running worker, or None — the same seam the P4/P5 list views use to spot a cancel."""
        try:
            return get_current_worker()
        except NoActiveWorker:
            return None

    # -- word wrap ------------------------------------------------------------------------

    def action_toggle_wrap(self) -> None:
        """f2 — Textual's own `soft_wrap`, on the same free key the Editor verified."""
        area = self.area
        if area is None:
            return
        area.soft_wrap = not area.soft_wrap
        self._paint_status()

    # -- tree width (FILEBAR-1) ----------------------------------------------------------

    async def action_tree_narrow(self) -> None:
        await self._nudge_tree_width(-IDE_TREE_WIDTH_STEP)

    async def action_tree_widen(self) -> None:
        await self._nudge_tree_width(IDE_TREE_WIDTH_STEP)

    async def _nudge_tree_width(self, delta: int) -> None:
        """`[` / `]` — move the cap by one step, clamped, then persist through the one door.

        BashRC's save shape: mutate the live config section, `ConfigService.save()` in a thread
        (it fsyncs), and report a refusal rather than silently losing the nudge (§9).
        """
        new = max(IDE_TREE_WIDTH_MIN, min(IDE_TREE_WIDTH_MAX, self._tree_width + delta))
        self._tree_width = new
        if self.file_tree is not None:
            self.file_tree.styles.max_width = new
        service = getattr(self._desktop, "config_service", None)
        config = getattr(self._desktop, "config", None)
        if service is None or config is None:
            self._report(
                _("Tree width {width} not saved — no config service on this desktop").format(width=new),
                severity="warning",
            )
            return
        section = getattr(config, "ide", None)
        if section is None:
            self._report(
                _("Tree width {width} not saved — no ide config section").format(width=new),
                severity="warning",
            )
            return
        setattr(section, "tree_width", new)
        saved = await asyncio.to_thread(service.save)
        if self._torn_down:
            return
        if not saved:
            self._report(
                _("Tree width {width} not saved — the config file was not written").format(width=new),
                severity="warning",
            )

    # -- close (§1: every door runs through the window's own message) --------------------

    def action_close_buffer(self) -> None:
        """Close the current tab; the last tab closing is the window closing.

        C3 ruling R4: no chord any more — this action runs from the shortcut popup chip and
        the palette row; `ctrl+w` is the window close (`action_close_window_request`).
        """
        buffers = list(self.buffers.values())
        if len(buffers) <= 1:
            if not self.close_requested():
                self._permit_close_now()
            return
        buffer = self.active
        if buffer is None:
            return
        if isinstance(self.app.screen, ChoiceScreen):
            return  # a second close gesture while a dialog is up does nothing
        if not buffer.dirty:
            self.run_worker(self._close_buffer(buffer), exclusive=False, group="ide-close-tab")
            return
        self._after_save = None
        self.app.push_screen(
            ChoiceScreen(
                _("Unsaved changes"),
                _("Close {buffer}? It has changes that are not saved.").format(
                    buffer=self.buffer_name()),
                KEEP_CHOICES,
            ),
            self._close_buffer_choice,
        )

    def _close_buffer_choice(self, value: Optional[str]) -> None:
        buffer = self.active
        if buffer is None:
            return
        if value == "save":
            self._after_save = "close-buffer"
            self.action_save()
            return
        if value == "discard":
            self.run_worker(self._close_buffer(buffer), exclusive=False, group="ide-close-tab")

    async def _close_buffer(self, buffer: Buffer) -> None:
        if len(self.buffers) <= 1:
            return  # the window always keeps one buffer: closing *it* is closing the window
        # Output outlives its source tab: the dock — not the buffer — is the process's owner.
        del self.buffers[buffer.pane_id]
        await self.tabs.remove_pane(buffer.pane_id)
        self._paint_status()
        if self.area is not None:
            self.area.focus(scroll_visible=False)

    def action_close_window_request(self) -> None:
        """The bar's Close — into `close_requested()`, the same single path as the title-bar `x`."""
        if not self.close_requested():
            self._permit_close_now()

    def close_requested(self) -> bool:
        """Hook consulted by `WorkspaceScreen` before *any* close runs: True means intercepted.

        The grown-up form of the Editor's §11 P6 promise: *every* dirty buffer is named in the
        one question, "Save first" runs the saves in sequence (a buffer with no name cannot be
        saved silently, so it refuses with a report and the window stands), "Discard" is the
        explicit permission to lose them, and Cancel changes nothing. A failed save abandons the
        close (§11 P14's rule)."""
        if self._allow_close:
            return False
        dirty = [buffer for buffer in self.buffers.values() if buffer.dirty]
        if not dirty:
            return False
        if isinstance(self.app.screen, ChoiceScreen):
            return True  # a second close gesture while the dialog is up does nothing
        unnamed = any(buffer.path is None for buffer in dirty)
        self.app.push_screen(
            ChoiceScreen(
                _("Unsaved changes"),
                ngettext(
                    "{count} buffer has changes that are not saved.",
                    "{count} buffers have changes that are not saved.",
                    len(dirty),
                ).format(count=len(dirty))
                + (_(" One has no name: give it a name first.") if unnamed else ""),
                KEEP_CHOICES,
            ),
            self._close_choice,
        )
        return True

    def _close_choice(self, value: Optional[str]) -> None:
        if value == "save":
            dirty = [b for b in self.buffers.values() if b.dirty]
            if any(buffer.path is None for buffer in dirty):
                self._report(_("an untitled buffer must be named before a save-everything close — "
                               "save it first or choose Discard"), severity="warning",
                             title=_("IDE Close"))
                return
            self._after_save = None
            self.run_worker(self._save_all_worker(dirty), exclusive=True, group="ide-io")
            return
        if value == "discard":
            self._permit_close()
            return
        # Cancel/esc: the window stays exactly as it was.

    async def _save_all_worker(self, dirty: list[Buffer]) -> None:
        """Sequentially save every dirty buffer through the same service door. Any failure stops."""
        for buffer in dirty:
            if self._torn_down:
                return  # pragma: no cover
            result = await asyncio.to_thread(
                self._service.save_document, buffer.path, buffer.area.text
            )
            self.saves.append(result)
            if not result.ok:
                self._note = _("save failed")
                self._report(result.error or result.reason, severity="error", title=_("IDE Close"))
                self._paint_status()
                return  # the close dies with the failure; nothing is silently lost (§11 P14)
            buffer.path = result.path
            self._mark_clean(buffer)
            self._paint_tab(buffer)
        self._permit_close()

    def _permit_close(self) -> None:
        """Permit, then post through the window's own close message — the one path (§1)."""
        self._allow_close = True
        self._permit_close_now()

    def _permit_close_now(self) -> None:
        window = self._window()
        if window is not None:
            self.post_message(window.CloseRequested(window))

    def _window(self):
        from nhsd.wm.window import Window  # local: the apps layer must not import the WM at scale

        return next((node for node in self.ancestors if isinstance(node, Window)), None)

    # -- reporting (§5/§9: the notification service is the user's channel) ----------------

    def _report(self, message: str, *, severity: str = "info", title: str = _("IDE")) -> None:
        level = Severity.coerce(severity)
        self.notes.append(strip_control(message))
        if self._desktop is not None:
            self._desktop.post_exit(strip_control(message), title=title, severity=level,
                                    source="ide")
            return
        self.app.notify(strip_control(message), title=title,
                        severity={"info": "information", "warning": "warning",
                                  "error": "error"}[level.value],
                        markup=False)

    # -- the public facts tests read -----------------------------------------------------

    def status_text(self) -> str:
        """The current status line as markup — public because the dirty indication is a contract."""
        return self._status_text()

    def dock_status(self) -> str:
        """The verdict the output dock is showing — plain words, no markup, never stale.

        Public for the same reason `status_text` is: the run/check lifecycle is a promise, and a
        test should read the fact the user reads rather than reach into a widget's content.
        """
        return self._exec_verdict


__all__ = [
    "BAR_ACTIONS",
    "BAR_CHIPS",
    "BarChip",
    "FEED_CHUNK_BYTES",
    "IDE_AI_MIN_COLS",
    "IDE_AI_MIN_ROWS",
    "IDE_PANEL_MIN_COLS",
    "SHORTCUTS",
    "Buffer",
    "IdeAiPanel",
    "IdeAiTranscriptScroll",
    "IdeView",
    "ShortcutBackdrop",
    "ShortcutGrid",
    "ShortcutPopup",
    "bar_max_cell_width",
    "bar_min_cell_width",
    "exec_argv",
    "exec_verdict",
    "shortcut_chip_id",
    "shortcut_min_cell_width",
]
