"""The BashRC Manager window (BM2): source view + presets + builder + full-width output.

Every decision the UI can make is the service's (`nhsd/services/bashrc.py` — grammar, parse,
plan, preview, backup, atomic write); this module composes it and owns the widget tree, the
confirmation doors, and the `bash -n` gate. The gate is the spellcheck pattern carried over
verbatim in spirit — `LauncherService` (the desktop's only process parent, §5) runs
`bash -n <temp>` on the CANDIDATE copy, the child is one-shot and timeout-bounded, cancelled
workers leave no child and no temp file, and a bash that is missing or refuses turns into a
REFUSED write with the child's verbatim stderr — degrade, never brick (§6). Nothing here ever
executes the user's file; the preview is pure-Python token substitution (§9: no eval, no exec).

The safety pipeline, in the order the user sees it, is IDENTICAL for every write direction —
preset apply, block removal, restore, comment/uncomment, insert:
plan (in memory, off-loop) → `bash -n` on the candidate → unified diff → explicit confirm
(`y`/`enter`; the diff-confirm is NEVER skipped, in either comment direction) → re-check
on-disk snapshot → timestamped backup → atomic swap. Any refusal names itself and leaves the
file byte-unchanged. BM2's two promise changes ride the same rails: the Overwrite door
(ruling D) answers one refusal one action at a time — never automatic, never remembered — and
then re-plans with `force=True`, which the service still gates on `authored`; the user-line
doors (ruling C) each carry their explicit warning lines into the confirm modal (uncomment
activates commands; a PS1 below an insertion overrides it — bash is last-wins).

Layout (BM2, owner mockup): title bar (the WM's), then an app-local menu bar row
(`widgets/menubar.py`, the editor's shared widget — File/Edit/View, every entry an existing
action with its chord DERIVED from this class's `BINDINGS`, mouse and f12 both open it), then
two columns — controls left, a selectable READ-ONLY plain `TextArea` of the file right — then
the presets list bottom-left beside the preset builder bottom-right, and a FULL-WIDTH Output
preview row along the bottom (this is the long-username overflow fix: nothing prompt-shaped
lives in a 28-cell column any more). The app imports no other app (§2, pinned by
`test_architecture.py`): the source view is Textual's stock `TextArea`, not the editor's.

Row budget (honest, computed — `layout_budget`; the floor is the WINDOW's 80×20 = content
78×17 after the WM's CHROME_COLS=2 / CHROME_ROWS=3): menu bar 1 + status 2 + columns + lower
7 (presets five rows plus border, beside the builder's name/segments/switch/colour-rows) +
output 2 + hints 2. At the default (92×28) the columns get 11 rows — the four button rows,
the backups label and a six-row backups list all whole. At the 80×20 floor the output folds
to one row and the backups list folds (the `Restore` door's chooser modal answers instead),
leaving the columns 4 rows: the four button rows, whole. Below the floor the window opens
ANYWAY with a `widen the window` banner replacing the hints row's space and the builder
folding away — never a refusal, never a silent clip: every action keeps its key.

Keys are app-local and now PRIORITY, because BM2 puts a TextArea in this window and
`TextArea.BINDINGS` (measured on 8.2.8) owns `f7`, `ctrl+d` and `ctrl+y`: a plain ancestor
binding would be eaten the moment the source view holds focus. Priority on an ancestor fires
BEFORE the focused descendant's non-priority bindings (proven by `tests/test_menubar.py` for
the editor's `f12` and re-pinned here for bashrc), so f7/ctrl+d/ctrl+l/ctrl+y keep answering
from anywhere in the window — the BM1 keys STAY, exactly as ruled. The new doors are the
classic-wire-safe ctrl trio `ctrl+g` (Comment/Uncomment), `ctrl+f`/`ctrl+o` (Insert
before/after) and `f12` (menu bar). THE F-KEY MODEL, stated plainly because BM1's docstring
once blurred it: **every f-key binding in nhsd is APP-LOCAL — the shell layer (`shell/actions.py`,
`shell/workspace.py`, `NhsdApp.BINDINGS`) binds NO function keys at all** (measured again
2026-12-14: the global table is ctrl/symbol chords only). f2-f6/f8-f10/f12 appear in the
EDITOR/IDE/SETTINGS windows' own `BINDINGS`; Textual resolves a key only by walking the
FOCUSED widget's ancestors + screen + app (`screen.py:_binding_chain`), so two windows may
bind the same key and neither can shadow the other. `f12` therefore repeats the EDITOR'S door
affordance in this window — same key, same meaning ("this window's menu bar"), disjoint trees,
no collision — and `ctrl+f` here likewise coexists with the editor's app-local find reclaim
(owner ruling BM2: the muscle-memory wrinkle accepted). Inventory (live 8.2.8 + shell tables,
2026-12-14, corrected mid-chunk by owner ruling; BM3 adds `ctrl+s` on 2026-12-17): `ctrl+g`,
`ctrl+f`, `ctrl+o`, `f12` and `ctrl+s` are bound by no widget mounted here (TextArea/Input/
Select/Checkbox/Switch/OptionList/Button/Static/VerticalScroll/Screen and the menu-bar classes all
checked) and collide with no screen-level or app-level chord (workspace `GLOBAL`, App
`q`/`ctrl+p`); `ctrl+s` additionally had to be proven past the LINE DISCIPLINE, because 0x13 is
XOFF — see the persistence paragraph below and `BashrcSaveKeysPtyTest`. `ctrl+j` was the original
insert-before choice and was MOVED: 0x0A is the
line-feed byte — `keys.py` decodes it to `ctrl+j`/`newline` while `enter` is 0x0D
(`_ansi_sequences.py`), and the repo's OWN C2 keymap ruling had already refused ctrl+j for
remapping for exactly that family (`shell/keymap.py:_RULING_REFUSED`) — a client that sends
LF for Enter must never fire an edit door. No alt door anywhere (§7's SSH rule), and the Help
app's "This window" tab reads THIS table, so the strip, the menu and the help cannot drift.

Mouse honesty (ruling E): there is no Control Panel mouse toggle (verified 2026-12-14 — the
only mouse facts the box can state are (1) the driver requests mouse reporting unconditionally
and (2) what the terminal's own terminfo claims, the `kmous` read `apps/about` performs).
`_mouse_note` repeats that terminfo read locally (the no-app-imports guard forbids reaching
into `about`) and states it in the status note line: when terminfo has no mouse entry the UI
says mouse support is off and points at the accelerators; when it does, it says the emulator
may still not forward clicks.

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
same table via the same `chord_display`. Button rows are 1-tall with BM1a's paint rule
(`border: none !important`, `min-width: 0`, `padding: 0`): a 1-line box that keeps its label.
`tests/test_bashrcview.py` measures the ladder — and PAINTS each button — at the floor.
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
from textual.widgets import Button, Checkbox, OptionList, Select, Static, Switch, TextArea
from textual.widgets.option_list import Option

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
    REFUSAL_NO_SOURCE,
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
from nhsd.util.text import human_bytes, strip_control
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

#: The source view holds the WHOLE file (bounded by the service's 256 KiB read cap, which the
#: editor's P18 5 MB work has already proven this widget handles): selection rows must index
#: the same lines the service plans on, so no pane-side truncation is allowed — a fake
#: "… truncated" row would shift every row below it. The `Details` modal keeps BM1's ceiling.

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

#: Dynamic labels for the one door that changes meaning with the selection (ruling C).
COMMENT_LABEL = _("Comment")
UNCOMMENT_LABEL = _("Uncomment")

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
    columns (`main`: controls + source side by side), the lower band (presets beside the
    builder), the full-width output, and the derived hints strip. Below the 78×17 content
    floor the ladder is the `tiny` rung: a widen banner replaces hints, the builder folds,
    output and presets shrink — and `main` can go as low as 3 rows (the controls column is a
    scroll, so no button or capability is ever CLIPPED away silently). Sum equals `height`
    by construction; a test pins every rung so a CSS change cannot drift past the docs.
    """
    tiny = width < MIN_CONTENT[0] or height < MIN_CONTENT[1]
    compact = tiny or height < 25  # the default (92×28 → content 25) is where output/backups unfold
    budget = {"menubar": MENUBAR_ROWS, "status": 2, "main": 0, "lower": 5 if tiny else 7,
              "output": 1 if compact else 2, "hints": 0 if tiny else 2}
    if tiny:
        budget["widen"] = 2
    budget["main"] = max(3, height - sum(v for k, v in budget.items() if k != "main"))
    return budget


class BashrcView(Vertical):
    """The BashRC Manager window: source view, presets, builder, and every door through the gate."""

    window_title = "BashRC Manager"

    DEFAULT_CSS = """
    BashrcView {
        padding: 0;
        height: 1fr;
    }
    BashrcView #status { height: 2; }
    BashrcView #widen { height: 2; display: none; }
    BashrcView #main { height: 1fr; min-height: 3; }
    BashrcView #controls { width: 27; min-width: 22; height: 1fr; }
    BashrcView #source { width: 1fr; min-width: 16; }
    BashrcView #lower { height: 7; }
    BashrcView #presets { width: 26; min-width: 20; height: 1fr; margin-bottom: 0; }
    BashrcView #builder { width: 1fr; height: 1fr; }
    BashrcView #builder-top { height: 1; }
    BashrcView #builder-name { width: 1fr; height: 1; }
    BashrcView #seg-row { height: 1; }
    BashrcView #colour-row { height: 1; }
    BashrcView #colour-label { width: auto; height: 1; margin-right: 1; }
    BashrcView #colors { height: 3; }
    BashrcView #colors Select { width: 1fr; margin-right: 1; }
    BashrcView #output { height: 2; }
    BashrcView #hints { height: 2; }
    BashrcView #backup-label { height: 1; }
    BashrcView #backups { height: 6; }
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
    /* rungs: compact (<25 rows) folds the backups pair and shrinks output; tiny (<78×17)
       adds the widen banner and folds builder and hints; narrow (<46) folds the source. */
    BashrcView.compact #backups, BashrcView.compact #backup-label { display: none; }
    BashrcView.compact #output { height: 1; }
    BashrcView.tiny #widen { display: block; }
    BashrcView.tiny #builder, BashrcView.tiny #hints { display: none; }
    BashrcView.tiny #lower { height: 5; }
    BashrcView.narrow #source { display: none; }
    BashrcView.narrow #presets { width: 1fr; }
    """

    #: App-local doors, PRIORITY so the source `TextArea`'s own f5/f6/f7/ctrl+d/ctrl+y cannot
    #: eat them (the module docstring carries the measured inventory). BM1's keys stay:
    #: f7 / ctrl+d / ctrl+l / ctrl+y. Every action also has its button or menu twin.
    BINDINGS = [
        Binding("f7", "apply_preset", _("Apply"), priority=True),
        Binding("ctrl+d", "remove_block", _("Remove"), priority=True),
        Binding("ctrl+l", "reload_file", _("Reload"), priority=True),
        Binding("ctrl+y", "restore_backup", _("Restore"), priority=True),
        Binding("f12", "toggle_menu_bar", _("Menu bar"), priority=True),
        Binding("ctrl+g", "toggle_comment", _("Comment"), priority=True),
        # BM2 owner ruling (2026-12-14): insert-before moved ctrl+j -> ctrl+f. ctrl+j is the
        # 0x0A line-feed byte (keys.py decodes it to ctrl+j/"newline", enter is 0x0D), so an
        # LF-sends-Enter client would fire an edit door where the user meant Enter; the C2
        # keymap ruling had ALREADY refused ctrl+j for remapping on that ground
        # (shell/keymap.py:_RULING_REFUSED). ctrl+f (0x06 ACK) is flow-control-free, bound by
        # nothing mounted here, and no Enter-family alias exists for it.
        Binding("ctrl+f", "insert_before", _("Insert block before"), priority=True),
        Binding("ctrl+o", "insert_after", _("Insert block after"), priority=True),
        # BM3 owner ruling (2026-12-17): ctrl+s opens the SAVE door — the config write, never a file
        # write. C2 R1 freed `ctrl+s` at desktop level (the `open_app('system')` rail is gone), no
        # widget mounted in this window binds it (measured on 8.2.8: TextArea/Input/Select/
        # OptionList/Button/Checkbox/Switch/Screen/App tables all clear), the classic decoder answers
        # the name for the raw byte 0x13 (`_ansi_sequences.py`), and Textual's LinuxDriver clears
        # IXON/IXOFF before it reads (`_patch_iflag`, "Don't capture Ctrl-S and Ctrl-Q") — so
        # XON/XOFF flow control cannot eat the chord here. `tests/test_bashrcview.py::
        # BashrcSaveKeysPtyTest` proves the byte end-to-end on a real pty at TERM=xterm and pins the
        # reverse direction (0x13 inserts nothing into the source pane). Priority like every other
        # door in this window, so the source TextArea can never swallow it.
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
        self.last_op: str = ""      # apply|remove|restore|reload|cancel|noop|refused|built|... seam
        self.checks: int = 0        # bash -n runs so far (the "did it go through the gate" pin)
        self._busy = False
        self._modal_open = False
        self._torn_down = False
        self._note = ""
        # BM2 state. `overrides` is the builder's working set — a preset id -> edited Preset. Since
        # BM3 it is SEEDED at mount from `config.bashrc.overrides` and it reaches disk only when the
        # user invokes Save presets (owner ruling BM3-a: nothing autosaves); `_shown_snapshot` gates
        # source reloads so a repaint mid-selection does not wipe the user's selection for no reason.
        self.overrides: dict[str, bashrc.Preset] = {}
        # BM3 persistence state. `pending_map` is what a Save WOULD write (preset id -> encoded
        # builder state), `saved_map` is what this window read from — or last wrote to — the live
        # config. `last_save` is the test seam the save door answers through, mirroring the Control
        # Panel's `last_persist`. Nothing here touches `~/.bashrc`: saving presets writes config only.
        self.pending_map: dict[str, str] = {}
        self.saved_map: dict[str, str] = {}
        self.last_save: str = ""
        self._shown_snapshot: Optional[str] = None
        self._menubar: Optional[MenuBar] = None
        self._menu_return = None
        self._overwrite_count = 0  # test seam: how many times the D door was ASKED (never remembered)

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
                Horizontal(
                    Button(_("Apply"), id="apply", variant="success"),
                    Button(_("Remove"), id="remove"),
                    Button(_("Reload"), id="reload"),
                    id="row-ops1",
                ),
                Horizontal(
                    Button(_("Restore"), id="restore"),
                    Button(_("Details"), id="details"),
                    id="row-ops2",
                ),
                Horizontal(Button(COMMENT_LABEL, id="comment"), id="row-edit1"),
                Horizontal(
                    Button(_("Before"), id="before"),
                    Button(_("After"), id="after"),
                    id="row-edit2",
                ),
                Static(_("Backups (newest first)"), id="backup-label"),
                OptionList(id="backups"),
                id="controls",
            ),
            TextArea("", read_only=True, show_line_numbers=True, id="source"),
            id="main",
        )
        yield Horizontal(
            presets,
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
            id="lower",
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
        does not answer; `show_details` is the one entry with no chord, and it still reaches
        its button twin. Titles are `_()` literals at the table (the i18n guard's shape).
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
                ("toggle_comment", _("Comment / Uncomment")),
                ("insert_before", _("Insert block before")),
                ("insert_after", _("Insert block after")),
            ])),
            (_("View"), rows([
                ("show_details", _("Details")),
            ])),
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
        """The WM's activation hook (`wm/window.py:focus_content`): focus lands on source.

        With the read-only `TextArea` focused, the first thing a returning user can press is
        the comment/insert door — and the focus transition itself is what just re-read the
        file, so the status line they see is the truth.
        """
        try:
            area = self.query_one("#source", TextArea)
        except Exception:
            return None
        return area if area.display else self.query_one("#presets", OptionList)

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

    def _fold(self) -> None:
        """The degradation ladder (module docstring + layout_budget): fold, do not clip."""
        if self._torn_down:
            return
        width, height = self.size.width, self.size.height
        tiny = width < MIN_CONTENT[0] or height < MIN_CONTENT[1]
        self.set_class(tiny, "tiny")
        self.set_class(tiny or height < 25, "compact")
        self.set_class(width < 46, "narrow")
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
        # still works, and never claims to be a refusal.
        return Text.from_markup(
            "[b yellow]" + _word(_("widen the window — this pane is {cols}×{rows}, the layout "
                                   "is designed for 78×17 content (window 80×20)."))
            .format(cols=self.size.width, rows=self.size.height)
            + "[/b yellow]\n"
            + _word(_("folded below the floor: the builder panel and the hint strip (Restore "
                      "opens its chooser, Details shows the whole file). The window opened "
                      "anyway — every key still works, nothing was refused."))
        )

    # -- input plumbing: buttons, lists, the menu bar, the dynamic comment label ------------------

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
        elif button == "comment":
            self.action_toggle_comment()
        elif button == "before":
            self.action_insert_before()
        elif button == "after":
            self.action_insert_after()
        elif button == "update":
            self._build_preset()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "presets":
            self._render_output()  # selecting a row previews it; applying is f7/the button's job
            self._refresh_builder_name()
        elif event.option_list.id == "backups":
            self.action_restore_backup()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id == "presets":
            self._render_output()

    def on_switch_changed(self, event: Switch.Changed) -> None:
        if event.switch.id == "seg-colour":
            # Ruling B: colour OFF HIDES the dropdowns entirely (not greys them out).
            try:
                self.query_one("#colors", Horizontal).display = bool(event.value) and \
                    not self.has_class("tiny")
            except Exception:  # pragma: no cover - pre-mount
                pass

    def on_text_area_selection_changed(self, event) -> None:
        if event.text_area.id == "source":
            self._refresh_comment_label()

    def _refresh_comment_label(self) -> None:
        """Dynamic Comment/Uncomment label (ruling C): reads the CURRENT selection."""
        span = self._selected_span()
        label = COMMENT_LABEL
        if span is not None and self._selection_is_commented(*span):
            label = UNCOMMENT_LABEL
        try:
            button = self.query_one("#comment", Button)
        except Exception:
            return
        # `_()` answers with a str (identity until a catalogue translates it); the Button
        # wraps its label as Text — compare plain text, assign the plain string. 8.2.8
        # measured: `Button.label` is a bare reactive — an auto-width box does NOT re-layout
        # itself on a longer word (the label changed but the 9-cell box kept clipping), so the
        # flip carries its own layout invalidation; without it the PAINT probe sees ' Uncomme '.
        if button.label.plain != str(label):
            button.label = str(label)
            button.refresh(layout=True)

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
        """The read-only whole-file door — also the folded source pane's replacement."""
        self._open_details()

    def action_toggle_comment(self) -> None:
        span = self._selected_span()
        if span is None:
            self._note = (REFUSAL_NO_SOURCE if self._source_folded() else REFUSAL_BAD_RANGE)
            self.last_op = "refused"
            self._paint()
            return
        comment = not self._selection_is_commented(*span)  # the label and the act must agree
        self._start(self._user_comment(span[0], span[1], comment))

    def action_insert_before(self) -> None:
        self._insert_anchored("before")

    def action_insert_after(self) -> None:
        self._insert_anchored("after")

    def action_restore_backup(self) -> None:
        selected = self._selected_backup()
        if selected is not None:
            self._start(self._restore(selected))
            return
        if not self.backups:
            self._note = _("No backups yet — nhsd writes one before every change.")
            self._paint()
            return
        # Nothing highlighted (folded list, or fresh focus): the dialog family answers the
        # pick — mouse and enter, never a digit-only door.
        options = [
            (backup.name, str(index + 1), f"{_backup_when(backup.name)} · {human_bytes(backup.size)}")
            for index, backup in enumerate(self.backups[:9])
        ]
        more = "" if len(self.backups) <= 9 else _("(9 of {n} newest listed)").format(n=len(self.backups))
        self._start(
            self._restore_chosen(_("Restore backup"), _("Which backup to restore?") + more, options)
        )

    # -- the selection seam (plain TextArea; no subclass, no render patch — ruling B) ---------------

    def _source_folded(self) -> bool:
        try:
            return not self.query_one("#source", TextArea).display
        except Exception:
            return True

    def _selected_span(self) -> Optional[tuple[int, int]]:
        """The selection expanded to WHOLE file lines (0-based, inclusive), or None.

        Whole-line expansion is exactly ruling C's promise: a partial-line selection takes
        the whole lines it touches (min row .. max row of the anchor pair). A bare cursor
        (zero-width selection) means its own line — the same single-line target the label
        shows, so label, key and diff can never disagree. None when the source is folded or
        the pane's line model no longer matches the file on disk (the CR-only-shape guard:
        refusing by name beats editing rows that no longer index the same lines).
        """
        if self.text is None or self._source_folded():
            return None
        try:
            area = self.query_one("#source", TextArea)
        except Exception:
            return None
        if area.document.line_count != len(self.text.split("\n")):
            return None
        selection = area.selection
        if selection is None:
            return None
        a, b = selection.start[0], selection.end[0]
        lo, hi = min(a, b), max(a, b)
        hi = min(hi, len(self.text.split("\n")) - 1)
        return (lo, hi)

    def _selection_is_commented(self, lo: int, hi: int) -> bool:
        if self.text is None:
            return False
        lines = self.text.split("\n")
        window = lines[lo: hi + 1]
        real = [line for line in window if line.rstrip("\r").strip()]
        if not real:
            return False
        return all(line.lstrip(" \t").startswith("#") for line in (r.rstrip("\r") for r in real))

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

    async def _user_comment(self, lo: int, hi: int, comment: bool) -> None:
        """BM2 ruling C: comment/uncomment the USER's own whole lines, same pipeline."""
        if self._load_refusal():
            return
        plan = await asyncio.to_thread(bashrc.plan_user_comment, self.text, lo, hi, comment)
        if not plan.ok:
            self._refuse(plan)  # REASON_INSIDE_MANAGED / REASON_FOREIGN_BLOCK / names itself
            return
        if plan.action == "noop":
            self._note = _("Those lines already stand as you asked — the file is byte-identical.")
            self.last_op = "noop"
            return
        # Whole-sentence msgids (the P23 rule): one literal per direction, never a `{verb}`
        # fragment composed at the call site.
        sentence = (_("Comment lines {lo}-{hi} of the file") if comment
                    else _("Uncomment lines {lo}-{hi} of the file"))
        headline = Text.from_markup(
            "[b]" + _word(sentence.format(lo=lo + 1, hi=hi + 1)) + "[/b]"
        )
        warnings: list[str] = []
        if not comment:
            # Ruling C's dangerous direction: the warning line is EXPLICIT, and it rides the
            # same modal as the diff — the confirm is never skipped.
            warnings.append(_(
                "Uncommenting ACTIVATES these lines: commands that are disabled now will run "
                "in the next shell that reads this file."
            ))
        await self._confirm_and_write(plan, headline, warning_lines=warnings)

    def _insert_anchored(self, where: str) -> None:
        """Sync gate: reads the selection, then hands the flow to the one-worker guard."""
        span = self._selected_span()
        if span is None:
            self._note = (REFUSAL_NO_SOURCE if self._source_folded() else REFUSAL_BAD_RANGE)
            self.last_op = "refused"
            self._paint()
            return
        preset = self._effective_preset()
        if preset is None:
            self._note = _("Pick a preset first.")
            self._paint()
            return
        anchor = span[0] if where == "before" else span[1]
        self._start(self._insert(anchor, where, preset))

    async def _insert(self, anchor: int, where: str, preset: bashrc.Preset) -> None:
        if self._load_refusal():
            return
        built = self._authored_copy(preset)
        plan = await asyncio.to_thread(
            bashrc.plan_insert_block, self.text, anchor, where=where,
            preset_id=preset.id, preset=built,
        )
        if not plan.ok and plan.reason == bashrc.REASON_EDITED:
            plan = await self._offer_overwrite(
                plan,
                _("Hand edits INSIDE the nhsd block will be removed when the block is "
                  "re-written at your anchor. Lines outside the block are not touched."),
                lambda: bashrc.plan_insert_block(self.text, anchor, where=where,
                                                 preset_id=preset.id, preset=built, force=True),
            )
            if plan is None:
                return
        if not plan.ok:
            self._refuse(plan)
            return
        headline = Text.from_markup(
            "[b]" + _word(_("Insert the managed block {where} line {line}").format(
                where=where, line=anchor + 1)) + "[/b]"
        )
        warnings: list[str] = []
        for kind, line in plan.warnings:
            if kind == "later-ps1":
                # Ruling C's bash-last-wins truth, stated BEFORE the write is possible:
                warnings.append(_(
                    "A later PS1 assignment below the block (line {line}) OVERRIDES the "
                    "inserted prompt — bash keeps the last assignment."
                ).format(line=line))
        await self._confirm_and_write(plan, headline, warning_lines=warnings)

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
        if list_view.display and index is not None and 0 <= index < len(self.backups):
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
        """The read-only whole-file door — also the folded source pane's replacement."""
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
        state = bashrc.plan_status(self.text)
        status.append(f"{self._path.name}: ", style="dim")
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
        """Push state to the widgets. Every path that mutates facts ends here; widgets diff."""
        if self._torn_down:
            return
        try:
            self.query_one("#status", Static).update(self._status_text())
            self._render_backups()
            self._render_output()
            self._refresh_builder_name()
            self._render_source()
            self._refresh_comment_label()
            self.query_one("#hints", Static).update(self._hints_line())
        except Exception as error:  # noqa: BLE001 - a lost frame must never raise at the user (§6)
            LOG.debug("bashrc repaint degraded: %s", error)
        self._fold()

    def _render_source(self) -> None:
        try:
            area = self.query_one("#source", TextArea)
        except Exception:
            return
        if self._shown_snapshot == self.snapshot and self.text is not None:
            return  # same bytes: never disturb the user's cursor/selection for a note repaint
        if self.text is None:
            area.load_text("")
            self._shown_snapshot = self.snapshot
            return
        # §9: the file is DATA — control shapes are stripped PER LINE, which preserves the
        # line count (verified: the document splits on \n alone and CRLF rows stay 1:1), so
        # selection rows keep indexing exactly the lines the service plans on. No truncation
        # note is appended INSIDE the pane: a fake row would shift every line below it and
        # silently mis-aim the line-indexed doors. The service's own 256 KiB read bound caps
        # the load; `Details` remains the scroll viewer with BM1's line ceiling.
        lines = [_safe(line) for line in self.text.split("\n")]
        area.load_text("\n".join(lines))
        self._shown_snapshot = self.snapshot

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
    "CHECK_TIMEOUT_SECONDS", "MIN_WINDOW", "MIN_CONTENT",
    "layout_budget", "mouse_note",
    "REFUSAL_UNKNOWN_PRESET", "REFUSAL_CHANGED", "REFUSAL_EDITED", "REFUSAL_HAND_AUTHORED",
    "REFUSAL_BLOCKED", "REFUSAL_NOT_UTF8", "REFUSAL_BINARY", "REFUSAL_TOO_LARGE",
    "REFUSAL_UNREADABLE", "REFUSAL_BACKUP", "REFUSAL_WRITE", "REFUSAL_ABSENT",
    "REFUSAL_BAD_RANGE", "REFUSAL_INSIDE_MANAGED", "REFUSAL_FOREIGN", "REFUSAL_UNSAFE_TEMPLATE",
    "REFUSAL_NO_SOURCE", "STATUS_LABELS",
]
