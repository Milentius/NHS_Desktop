"""The Control Panel — the redesigned §11 P6 Settings app.

One authoritative settings application (registry id stays `settings`, the `ctrl+g` key stays
`ctrl+g`): what changed is the shape of the screen. The old app painted every schema field in one
continuous list; this paints a **category rail** (left) and a **settings pane** (right). The rail
is an `OptionList`, the pane a `ListView` — both the framework widgets this project already uses
(`widgets/startmenu.py`, P5's list rules), so the keyboard behaves like the rest of the desktop
and nothing here invents a second selection system (§0).

The pane is a **table** (the layout pass): one row per setting, columns arithmetically aligned —
Setting, Value, the applies-tag, and a narrow right-aligned State area. Alignment is cell
padding, never a widget grid: `GRID_SEP` renders the visible structure and can be turned into a
plain space without moving a column by a single cell, which is exactly the borderless-grid option
a later style decision needs (§2 of the brief: the structure must not depend on visible borders).
Too narrow for every column? The `when`-tag column yields first, then the cells floor — the table
degrades at the WM's minimum the same way every nhsd surface does, and resizing repaints text
only, never structure.

The **State** column carries the origin of each value (§3): empty for the schema default, `*`
when a non-default value *is* one of the setting's included options (a flipped boolean, an enum
word, a theme whose file ships in the package), `-` when the value was user-authored (a typed
number, path or colour, or a theme resolved to a file in `~/.config/nhsd/themes` — a user file
shadowing a built-in name is user-created, and that is precisely what the marker exists to say).
`+` is reserved by the brief and produced by nothing here. The classification is *derived* from
the live config against `default_config()` and the theme service's discovered paths — the
override-diff `ConfigService.save()` already writes is the whole record of what changed, so
indicators survive closing the panel, restarting the desktop, and hand-edits of the file, with
no second state store (§3's persistence rule, §7's no-duplication rule).

What did *not* change is the machinery, and that is the point (§6, §11 P6):

* **The schema still writes every row.** `build_rows` projects `settings.Config` into `Row`s —
  kinds from the dataclass fields, option tables from the schema's enumerations, apply-later tags
  from `_APPLIES` — and the pane paints the selected category's slice of that projection. The
  `categories.py` table maps `section.key` → category; the coverage test pins that every field
  lands in exactly one category, so a future app's settings join by adding a section and one
  category line, never by rewriting this file (§7's modularity rule).
* **One path for every change.** `_apply` → `settings.validate()` → live config →
  `ConfigService.save()` → the `config.changed` Signal — unchanged, still the only writer (§6).
  A reset is not a second door either: it is `_apply(row, default)` wearing a confirm dialog.
  An invalid value still changes nothing; a rejected edit still names the schema's own reason.
* **Appearance is honest.** The theme picker lists *discovered* theme files (built-ins plus
  `~/.config/nhsd/themes`, §6 "themes as files"), each with a swatch rendered at the terminal's
  real colour tier, and selecting one drives exactly the same `theme.name` row the old cycling
  line drove — live repaint included. Editor/IDE colours are separate config sections that only
  their own windows read; painting the panel can never recolour the desktop.
* **Categories hold exactly what their sections carry.** The AI pane became real with §11 Phase
  B1: the round trip placeholder → spelling controls → reserve → **provider rows** was absorbed
  with no change to the table, the rail or the pane machinery — the same `build_rows → validate
  → _apply → ConfigService.save → config.changed` path every other row takes, now feeding
  `services/ai.py` through the editor's `f9` chat panel. The model row's options are *discovered*
  from the endpoint (`GET /api/tags`, or `GET /v1/models` on the second dialect chunk AI-1 added
  — the service chooses the path, the panel consumes the same tuple either way): the panel probes
  off the loop at mount (the row's cycle
  options, state markers and the safety line read that answer) and re-probes off the loop when
  the row is clicked — one click opens the discovered-names **picker**, a wait line showing while
  the bounded probe runs — and only falls back to the ordinary free-text prompt, stating the
  reason in one line, when nothing answers: the theme/dictionaries rule applied to models (§6),
  no hardcoded list, and the user never has to type a name an awake endpoint could have listed. The spelling pair lives in
  the **Editor** category (dictionary checks are an editor behaviour, not an AI provider — §2),
  and `validate()` migrated the old `ai.spellcheck_*` config keys so a written file keeps its
  values. Every row the panel shows has its consumer before it has a knob — which is why
  `ai.api_key` became a row in AI-1: the token now reaches the wire on the OpenAI dialect, in one
  line of `services/ai.py`, and it was *not* a row before that for exactly the rule still holding
  over `keys.map`. The panel has no masked-entry control, so the key is an ordinary string row —
  it displays and prompts like any other text value; §9's posture is unchanged, because nothing
  writes this field for the user, the presets doors still refuse to carry it, and the service
  never logs it.

Keyboard and mouse map (the note line; §5's no-legend rule means nothing here explains the
State symbols): arrows browse the rail and the pane follows; digits **1–9** jump to a category;
**enter** (or a left-click) edits the row under the cursor — booleans flip, enums cycle,
numbers/paths/colours prompt, themes select, the AI model row opens its discovered picker;
**f6** switches the keyboard between rail and pane,
**esc** parks it on the rail; a **right-click** on a row carrying `*` or `-` asks, through the
house `ConfirmScreen`, whether to restore that one setting's default — right-click on a default
row, a header or an unselected theme line does nothing at all, and never opens the edit prompt.
`tab` deliberately stays the WM's window-cycle chord (§14's confirmed keys are not shadowed by
an application).

P3 (presets export/import doors, 2026-12-11) attaches two ACTION doors to this panel per owner
ruling E-R6 — no new app, no palette entry, the rail/pane/selection machinery unchanged. The
"Presets" category declares `doors` (a new `Category` field holding no schema refs, so the
coverage partition is untouched); the pane paints each door as one selectable `SettingRow` line
— same click discipline, right-click inert — and `enter` opens its dialog chain from the
existing surfaces only: `PromptScreen` for the path (blank answer = the default
`~/nhsd-presets.json`; the door expands `~`/`~user` as DOOR UX, E-R5), the house `ChoiceScreen`
for an overwrite that defaults to KEEP (P2 W-R5's abort-default, E-R5's no-silent-clobber), and
one family-shaped modal — `PresetReviewScreen`, the `ModelPickerScreen` precedent — that lists
EVERY pair before anything is touched and states the armed `ai.enabled` door with the owner's
phrase (E-R3). Decline answers `False` and this file performs zero setattrs, zero saves, zero
renames. Confirm runs the shared batch engine (`services/presets.apply_pairs` — the one engine
the boot wrapper calls, E-R1) onto the live config, then the panel's OWN one path: a single
`ConfigService.save()` through `_persist` (E-R2), the changed-signal fan-out as today. Applied
pairs are classified by `_APPLIES` — restart/new-window/new-launch values are NAMED in the
result, never claimed live; `keys.map` lands under restart honestly, because its semantics
belong to `WorkspaceScreen.on_mount` (workspace.py:342) and `config.changed` never re-arms the
keymap (workspace.py:511-534). Files move through the service's atomic 0600 discipline; the
door NEVER renames, deletes or rewrites the source file it read.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from dataclasses import dataclass
from typing import Any, Optional, Sequence, Union

from rich.cells import cell_len
from rich.markup import escape
from rich.style import Style
from rich.text import Text
from textual import events
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import ListView, ListItem, OptionList, Static
from textual.widgets.option_list import Option

from nhsd.apps.settings.categories import CATEGORIES, Category
from nhsd.services import presets
from nhsd.services import spellcheck
from nhsd.services.ai import AiService, AiState, AiStatus
from nhsd.services.theme import builtin_themes_dir, user_themes_dir
from nhsd.settings import (
    AI_PROTOCOLS,
    ANSI_16_COLOURS,
    COLOR_SYSTEM_CHOICES,
    LAYOUT_MODES,
    TERMINAL_MODES,
    Config,
    default_config,
    validate_pair,
)
from nhsd.util import paths
from nhsd.util.i18n import _
from nhsd.util.text import fit, strip_control
from nhsd.widgets.dialog import ChoiceScreen, ConfirmScreen, PromptScreen

#: Apply-later tags, in the row's words. The wording is the §11 P6 requirement: "if a setting cannot
#: safely be hot-applied, document why and make the behaviour explicit." §11 P21: these constants
#: ARE the display words (rows render `row.applies`); comparisons against the constants keep
#: working under a catalogue because every user of the tag reads the same translated value.
LIVE = _("live")
NEW_WINDOW = _("new window")
NEW_LAUNCH = _("new launch")
RESTART = _("restart")

#: §11 P23: whole-sentence prompt msgids per applies tag (the prompt used to compose one template
#: around the translated tag — the word-order limit `architecture/21` recorded, closed here).
#: Keyed by the tag itself, so under any catalogue the row's own tag finds its own sentence;
#: the English text is byte-identical to the old composition. The fallback keeps a composed form
#: for any future tag that forgets to register one — honest, never a crash.
_PROMPT_QUESTIONS: dict[str, str] = {
    LIVE: _("{kind} · applied live · esc cancels"),
    NEW_WINDOW: _("{kind} · applied new window · esc cancels"),
    NEW_LAUNCH: _("{kind} · applied new launch · esc cancels"),
    RESTART: _("{kind} · applied restart · esc cancels"),
}

#: The table's grid glyph, in exactly one cell. Every column position in the pane is cell
#: arithmetic, never decoration: replacing this with `" "` hides the visible structure and
#: shifts nothing — the borderless table a later style decision wants is a constant change,
#: not a layout rewrite (§2 of the brief). Do not make it multi-cell.
GRID_SEP = "│"

#: The State column's vocabulary (§3). `STATE_DEFAULT` renders as empty space — the normal case
#: wears no symbol. `STATE_OPTION` marks a value that *is* one of the setting's included
#: alternatives (a flipped boolean, an enum word, a theme whose file ships with nhsd);
#: `STATE_USER` marks a value the user authored (a typed number/path/colour, or a theme file
#: living in `~/.config/nhsd/themes`, including one shadowing a built-in name). `"+"` is
#: reserved for a future convention: no path in this codebase produces it, and
#: `tests/test_settings_app.py` pins that no row ever renders it.
STATE_DEFAULT = ""
STATE_OPTION = "*"
STATE_USER = "-"

#: Column floors: the header words set them, content raises them up to the cap, the pane width
#: arbitrates. `when` (the applies-tag) is the first column a narrow pane drops.
_NAME_CAP = 24
_VALUE_CAP = 22
_WHEN_CAP = 10
_VALUE_MIN = 6
_NAME_MIN = 8


@dataclass(frozen=True)
class Row:
    """One editable setting: what it is, what kind it is, and when a change can take effect."""

    section: str
    key: str
    kind: type  # int | float | bool | str — from the schema itself, never guessed
    applies: str
    options: Optional[tuple[str, ...]] = None  # present ⇒ cycle instead of prompt


@dataclass(frozen=True)
class Entry:
    """One ListView item: a group header (Row-less) or a setting row."""

    label: str
    row: Optional[Row] = None


@dataclass(frozen=True)
class PaneEntry:
    """One row of the pane, in the selected category: the column header, a group header, a
    setting row, a theme option (the `theme.name` row rendered as the picker) or an info line
    (blurb material — disabled, never editable, never persisted)."""

    kind: str  # "grid-head" | "header" | "row" | "theme" | "info" | "door" (P3: an action line)
    label: str = ""  # "header": plain group name (styled by `_section_head_text`);
    # "info": prebuilt markup for prose lines (data escaped at composition)
    row: Optional[Row] = None  # "row"
    value: str = ""  # "theme": the theme name this line selects; "door": the door id (P3)


class SettingRow(ListItem):
    """A table row that answers its mouse buttons apart (§4's reset door).

    Measured on 8.2.8: `ListItem._on_click` posts `ChildClicked` for *every* button — an ordinary
    ListItem would open the edit prompt on a right-click, the exact collision §4 forbids. The
    subclass claims button 3 for itself (stop the event, post a bubbling `ResetRequested`) and
    puts the left button on the framework's own path — but stops the event there too, so the same
    click cannot bubble on and be re-delivered to the inherited handler for a *second* selection
    (§11 B1 bugfix: without the stop, a bool row toggled twice per click and reverted itself; see
    the note in `_on_click`). This overrides a private handler of a version-pinned framework (§0's
    rule: measure the API you have) — the smallest supported door that keeps both clicks honest,
    and `tests/test_settings_app.py` proves each button's route through the real event path
    (`Pilot.click(button=…)` travels `Screen._forward_event`, the same hit-test a live terminal's
    mouse reports drive).
    """

    class ResetRequested(Message):
        """Right-click on this row. The view decides whether anything is non-default to reset."""

        def __init__(self, item: "SettingRow") -> None:
            super().__init__()
            self.item = item

    def _on_click(self, event: events.Click) -> None:
        # Button 3 is the reset ask; every other button keeps the framework's contract intact.
        if event.button == 3:
            event.stop()
            event.prevent_default()
            self.post_message(SettingRow.ResetRequested(self))
            return
        # §11 B1 bugfix (box report): the left path must ALSO stop the event. `events.Click`
        # has `bubble=True`; a plain `super()._on_click(event)` posts the row's `_ChildClicked`
        # (→ one `ListView.Selected`) but then lets the SAME click keep bubbling, where Textual
        # 8.2.8 delivers it a second time to the inherited `ListItem._on_click`
        # (`_list_item.py:30`) → a *second* `_ChildClicked` → a *second* `Selected`. `edit()`
        # then runs twice per physical click. String/enum rows hide it (the first `Selected`
        # opens a modal that swallows the second), but a boolean row toggles then untoggles back
        # to its start — `enabled` never reaches disk (False == default ⇒ dropped by
        # `overrides_of`). Stopping the event here makes one gesture exactly one edit, matching
        # the button-3 path above. Proven by `tests/test_settings_app.py::
        # test_a_single_click_on_the_bool_row_toggles_once` (fails if this stop is removed).
        # The picker doubles as a second witness: with the stop gone,
        # `test_one_real_click_on_the_model_row_opens_the_picker_once` stacks TWO modal screens
        # (both `Selected` messages are queued before the first modal mounts, so nothing swallows
        # them) and fails its exactly-one assertion.
        event.stop()
        event.prevent_default()
        super()._on_click(event)


@dataclass(frozen=True)
class ModelPicked:
    """The picker's success answer: one discovered name, verbatim from the endpoint."""

    name: str


@dataclass(frozen=True)
class ModelFallback:
    """The picker's failure answer: nothing was discovered, and this one line says why.
    The view turns it into the free-text prompt, so offline config editing keeps working."""

    reason: str


class ModelPickerScreen(ModalScreen[Optional[Union[ModelPicked, ModelFallback]]]):
    """§11 B1 picker: the `ai.model` row opens a dropdown over the endpoint's *discovered* names.

    The house dialog family's shape (the `PromptScreen`/`ChoiceScreen` box: ModalScreen, one
    bordered container, esc cancels at priority) built on the framework's own selection widget —
    the same `OptionList` the Control Panel's category rail and the Start menu use, so arrows,
    enter and a real click all behave like the rest of the desktop (§0: no second selection
    system). The names are the endpoint's, rendered verbatim: Ollama answers `qwen3.5:0.8b` and
    a LAN LM Studio answers `qwen/qwen3.5:0.8b`, so provider naming differences disappear because
    the list is not typed and not rewritten (§6's data-at-its-source rule, the theme/dictionary
    mechanism applied to a network source).

    The screen starts **busy** because a click probes the endpoint afresh — the list a picker
    shows should be the endpoint's *now*, not the panel's mount-time memory. The wait is short by
    construction: `services/ai.py` caps status probes at `STATUS_TIMEOUT_SECONDS` (2 s), and it
    reads as intended because the busy line says so until the answer lands (§8: a bounded wait
    with a visible reason, never a silent hang). An endpoint that is off, down or empty dismisses
    with a `ModelFallback` naming the why; the view then opens the ordinary free-text prompt, so
    offline editing never becomes impossible because a server is asleep (§6).
    """

    DEFAULT_CSS = """
    ModelPickerScreen {
        align: center middle;
    }
    ModelPickerScreen > #model-box {
        width: 70%;
        min-width: 46;
        max-width: 100%;
        height: auto;
        padding: 0 1;
        border: round $primary;
        background: $surface;
    }
    ModelPickerScreen > #model-box > Static {
        width: 1fr;
        height: auto;
    }
    ModelPickerScreen > #model-box > OptionList {
        width: 1fr;
        height: auto;
        max-height: 9;
        margin-top: 1;
        /* The framework default paints a tall border; inside this dialog the box already
           carries the frame, and the rail/startmenu precedent is the compact, borderless list
           (one line per option — which keeps the click-to-row mapping exact). */
        border: none;
        padding: 0 1;
    }
    """

    BINDINGS = [
        # `priority` so esc always means "cancel" here (the PromptScreen precedent).
        Binding("escape", "cancel_pick", _("Cancel"), priority=True),
    ]

    def __init__(self, origin: str) -> None:
        super().__init__()
        self._origin = origin  # already credential-free (`AiService.origin()`)
        self._names: tuple[str, ...] = ()
        self._busy = True

    # -- presentation ---------------------------------------------------------------

    def compose(self):
        endpoint = escape(self._origin) if self._origin else _("the configured endpoint")
        yield Vertical(
            Static(f"[b]{escape(_('AI model'))}[/b]"),
            Static(f"[dim]{_('discovered from {endpoint}').format(endpoint=endpoint)}[/dim]"),
            self._build_options(),
            Static(f"[dim]{escape(self._hint_text())}[/dim]", id="model-hint"),
            id="model-box",
        )

    def _build_options(self) -> OptionList:
        """Options are built from the *current* state: if a localhost answer beat the mount,
        the screen composes with names already in — busy and ready are one truth, not two."""
        if self._busy:
            return OptionList(Option(self._busy_line(), id="model-busy"), id="model-options")
        return OptionList(
            *(
                Option(escape(name), id=f"model-{position}")
                for position, name in enumerate(self._names)
            ),
            id="model-options",
        )

    def _hint_text(self) -> str:
        if self._busy:
            return _("waiting for the endpoint…")
        return _("enter or click picks · esc cancels")

    def on_mount(self) -> None:
        # The keyboard belongs to the list, the same hand-over the dialogs do.
        self.query_one("#model-options", OptionList).focus()

    def _busy_line(self) -> str:
        endpoint = escape(self._origin) if self._origin else _("the endpoint")
        return f"[dim]{_('contacting {endpoint}…').format(endpoint=endpoint)}[/dim]"

    @property
    def busy(self) -> bool:
        """True while the probe is still outstanding (the wait state tests and the view read)."""
        return self._busy

    @property
    def names(self) -> tuple[str, ...]:
        """The names currently on offer, verbatim — empty while busy."""
        return self._names

    def populate(self, names: Sequence[str]) -> None:
        """Answer arrived: replace the busy line with the discovered names, verbatim."""
        self._names = tuple(names)
        self._busy = False
        options = self.query_one_optional("#model-options", OptionList)
        if options is None:
            return
        options.clear_options()
        # `escape` is markup-safety, not a rewrite: the rendered label IS the endpoint's name
        # (§9 data in, §6 names stay the server's — slashes, colons and all).
        options.add_options(
            Option(escape(name), id=f"model-{position}") for position, name in enumerate(self._names)
        )
        hint = self.query_one_optional("#model-hint", Static)
        if hint is not None:
            hint.update(f"[dim]{escape(_('enter or click picks · esc cancels'))}[/dim]")

    # -- answers ------------------------------------------------------------------------

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if self._busy or event.option_index >= len(self._names):
            return  # the busy placeholder is scenery, never an answer
        self.dismiss(ModelPicked(self._names[event.option_index]))

    def action_cancel_pick(self) -> None:
        self.dismiss(None)


class PresetReviewScreen(ModalScreen[bool]):
    """P3 E-R3: the import door's review — every pair, listed BEFORE anything is touched.

    The house dialog family's shape, grown inside the panel exactly once the `ModelPickerScreen`
    precedent allows: a `ModalScreen`, one bordered box, esc cancels at priority, and bindings
    declared on the CLASS (the 8.2.8 lesson P6 recorded for `ChoiceScreen`: an instance-assigned
    `self.BINDINGS` is invisible to the framework and the dialog answers nothing). `y`/`enter`
    dismiss True — the ONLY answer that reaches the batch engine; `n`/`esc` dismiss False and the
    view touches nothing at all (zero setattrs, zero saves, zero renames — E-R3).

    Every pair is listed: the lines live in a `VerticalScroll`, whose own framework bindings
    answer arrows/pageup/pagedown for scrolling (measured on 8.2.8, `containers.py:48-58`) while
    the dialog's priority bindings keep the answer keys. File data enters as PLAIN text —
    control-stripped and markup-escaped at render (§9); a batch cannot paint the desktop.

    When the batch carries `ai.enabled: true`, the armed network door is stated prominently
    above the pair list with the EFFECTIVE base_url (the batch's own when it carries one) and
    the owner's literal phrase — "check carefully before proceeding" (E-R3, the wizard's same
    words, `tools/wizard.py` W-R7).
    """

    DEFAULT_CSS = """
    PresetReviewScreen {
        align: center middle;
    }
    PresetReviewScreen > #presets-review-box {
        width: 80%;
        min-width: 56;
        max-width: 100%;
        height: auto;
        max-height: 90%;
        padding: 0 1;
        border: round $warning;
        background: $surface;
    }
    PresetReviewScreen > #presets-review-box > Static {
        width: 1fr;
        height: auto;
    }
    PresetReviewScreen > #presets-review-box > #presets-review-list {
        height: auto;
        max-height: 9;
        margin-top: 1;
    }
    PresetReviewScreen > #presets-review-box > #presets-review-list > Static {
        width: 1fr;
    }
    """

    # Class-level, priority: the answers outrank the scroll container's focus (the
    # PromptScreen/ConfirmScreen pattern; see the module docstring's 8.2.8 lesson).
    BINDINGS = [
        Binding("y", "review_apply", _("Apply"), priority=True),
        Binding("enter", "review_apply", _("Apply"), priority=True),
        Binding("n", "review_decline", _("Keep current"), priority=True),
        Binding("escape", "review_decline", _("Keep current"), priority=True),
    ]

    def __init__(self, source: str, pairs: Sequence[str], *, ai_warning: str = "") -> None:
        super().__init__()
        self._source = source
        self._pairs = tuple(pairs)
        self._ai_warning = ai_warning  # pre-composed by the view; inserted as escaped data

    def compose(self):
        head = escape(fit(strip_control(self._source), 48))
        lines = [
            Static(f"[b]{escape(_('Review preset batch'))}[/b]"),
            Static(f"[dim]{escape(_('{count} pairs · nothing has been applied yet').format(count=len(self._pairs)))}[/dim]"),
        ]
        if self._ai_warning:
            # E-R3: the prominent arming statement — markup is the fixed wrapper, the
            # sentence itself is plain data escaped out of the view's composition.
            lines.append(Static("[yellow]" + escape(self._ai_warning) + "[/yellow]"))
        listing = VerticalScroll(
            *(Static(escape(fit(line, 60))) for line in self._pairs),
            id="presets-review-list",
        )
        lines.append(listing)
        lines.append(
            Static(f"[dim]{escape(_('y/enter apply · n/esc nothing changes'))}[/dim]")
        )
        yield Vertical(*lines, id="presets-review-box")

    def on_mount(self) -> None:
        # Focus the scroll area: its own bindings carry arrows/pageup over long batches while
        # this screen's priority bindings keep the answers (the `ModelPickerScreen` hand-over).
        listing = self.query_one_optional("#presets-review-list", VerticalScroll)
        if listing is not None:
            listing.focus()

    def action_review_apply(self) -> None:
        self.dismiss(True)

    def action_review_decline(self) -> None:
        self.dismiss(False)


def _kind_of(annotation: Any) -> type:
    name = annotation if isinstance(annotation, str) else getattr(annotation, "__name__", "")
    return {"int": int, "float": float, "bool": bool, "str": str}.get(name, str)


#: When a change takes effect, per key — the consumer decides, and each answer names it (§8).
_APPLIES: dict[tuple[str, str], str] = {
    ("terminal", "min_cols"): LIVE,  # the 80x24 gate re-reads the floor on every resize (§7)
    ("terminal", "min_rows"): LIVE,
    # §11 P11: which face a *new* terminal window opens with. The open window keeps its face
    # (a surface is not swapped under a running session) — exactly what NEW_WINDOW means.
    ("terminal", "mode"): NEW_WINDOW,
    ("shell", "clock_seconds"): LIVE,  # WorkspaceScreen re-arms the timer on config.changed
    ("shell", "show_clock"): RESTART,  # the taskbar composes its chips once (§4; post-P23: the clock lives there)
    ("shell", "show_hostname"): RESTART,
    ("shell", "show_terminal_info"): RESTART,
    ("shell", "show_metrics"): RESTART,
    ("shell", "workspaces"): LIVE,  # §11 P7: the workspace count re-sizes through `set_workspace_count`
    # §11 P20: the arrangement a workspace boots in. LIVE for the workspaces nobody has toggled —
    # `WindowManager.set_default_layout` re-seeds those and leaves a hand-tiled one alone, because a
    # settings edit must not quietly undo something the user did with the keyboard.
    ("shell", "layout"): LIVE,
    # Post-P23 enhancement (2026-12-01): the taskbar's workspace switcher. All nine rows are LIVE
    # because the consumer subscribes: `WorkspaceScreen._on_config_changed` re-syncs the strip
    # after `set_workspace_count`, `WorkspaceSwitcher.sync` flips `display` and repaints labels
    # and colours from the same live section object — the widget reads what it is told, so no
    # restart is honest here, and the plumbing to make it live is the sync the switcher already
    # needs for workspace changes themselves (§8's one-sync-per-change).
    ("workspace", "show_switcher"): LIVE,
    ("workspace", "ws1_bg"): LIVE,
    ("workspace", "ws1_fg"): LIVE,
    ("workspace", "ws2_bg"): LIVE,
    ("workspace", "ws2_fg"): LIVE,
    ("workspace", "ws3_bg"): LIVE,
    ("workspace", "ws3_fg"): LIVE,
    ("workspace", "ws4_bg"): LIVE,
    ("workspace", "ws4_fg"): LIVE,
    ("system", "sample_seconds"): LIVE,  # the sweep timer re-arms on config.changed
    ("system", "disk_seconds"): LIVE,  # SystemService compares its cadence at each refresh
    ("system", "disk_timeout_seconds"): LIVE,
    ("system", "history_samples"): RESTART,  # a ring buffer is sized at construction (§8: bounded)
    ("launcher", "output_lines"): NEW_LAUNCH,  # each launch caps its own deques (§8)
    ("launcher", "output_line_bytes"): NEW_LAUNCH,
    ("launcher", "terminate_grace_seconds"): LIVE,  # read at the next shutdown
    ("files", "max_entries"): LIVE,  # FileService reads bounds per call
    ("files", "max_read_bytes"): LIVE,
    ("files", "scan_batch"): NEW_WINDOW,  # an open Files window holds its own page size
    ("files", "page_rows"): NEW_WINDOW,
    ("files", "tree_width"): NEW_WINDOW,  # read when the Files window builds its tree
    ("files", "root"): LIVE,  # the §9 boundary is computed at each guard()
    ("files", "trash_dir"): LIVE,
    ("files", "watch_seconds"): NEW_WINDOW,  # one FileMonitor per window, created at mount
    # §11 P15: the search service is built when the Search window opens and reads these at
    # construction — the next window gets the new values; no half-reconfigured walk.
    ("search", "roots"): NEW_WINDOW,
    ("search", "max_entries"): NEW_WINDOW,
    ("search", "candidates"): NEW_WINDOW,
    ("search", "page_rows"): NEW_WINDOW,
    ("search", "max_depth"): NEW_WINDOW,
    ("notify", "history_limit"): RESTART,  # the history deque's maxlen is fixed at construction
    ("theme", "name"): LIVE,  # §11 P6: a theme change repaints without restarting
    ("theme", "color_system"): LIVE,
    # Control Panel: the editor's and the IDE's own faces. Every field is read at *window
    # construction* — `apps/editor/view.py` builds its text area from these, `apps/ide/view.py`
    # composes its panes and buffers from theirs — so the honest tag is "new window": an open
    # window keeps what it mounted, the next one gets what was set here. Nothing here repaints
    # the desktop; the desktop's colours remain `theme.*` alone (§4 of the redesign brief).
    ("editor", "soft_wrap"): NEW_WINDOW,
    ("editor", "show_line_numbers"): NEW_WINDOW,
    ("editor", "foreground"): NEW_WINDOW,
    ("editor", "background"): NEW_WINDOW,
    ("ide", "show_file_tree"): NEW_WINDOW,
    ("ide", "show_line_numbers"): NEW_WINDOW,
    ("ide", "soft_wrap"): NEW_WINDOW,
    ("ide", "syntax_highlighting"): NEW_WINDOW,
    ("ide", "tree_width"): NEW_WINDOW,  # read when the IDE window builds its tree
    # §11 Phase A (re-homed): spellcheck moved from `ai` to the `editor` section. Both spelling
    # fields are read live by `apps/editor/view.py` through its `config.changed` subscription —
    # an open window re-checks (or stops) on the spot, no restart — so the honest tag is LIVE,
    # the same consumer-decides rule as `theme.name`. This is also the one place where the
    # editor section deviates from its own "read at window construction" face rule: the face
    # rows above are NEW_WINDOW, the spelling rows are LIVE, because their consumer subscribes.
    ("editor", "spellcheck"): LIVE,
    ("editor", "spellcheck_dictionary"): LIVE,
    # §11 Phase B1: the AI trio. All three are LIVE because the consumer holds the *live*
    # section object: `services/ai.py` reads `config.ai` on every request, so the chat panel's
    # next ask (and its `config.changed`-driven status line, `apps/editor/view.py`) answers to
    # what was set here, in this window, no restart — curating the name through the picker
    # changes *what* can be chosen, not *when* a choice takes effect, so LIVE stands. The
    # settings panel's own model-options probe re-runs when the panel opens and again when the
    # row is clicked, so a URL edit reaches the picker on the very next look.
    ("ai", "enabled"): LIVE,
    ("ai", "base_url"): LIVE,
    ("ai", "model"): LIVE,
    # §11 Phase B2: the generation bound is read per request by both `services/ai.py` doors,
    # and the inline pair is read per f5 by the editor view — all three against the live
    # section object, so the next request or ask carries the edit without a restart (LIVE).
    ("ai", "num_predict"): LIVE,
    ("ai", "inline_instruction"): LIVE,
    ("ai", "inline_context_lines"): LIVE,
    # Chunk AI-1: the dialect word is read by `services/ai.py` on every request (`_is_openai`
    # selects the path, the body shape and the response reader), and the bearer token is read at
    # the one place headers are built. Both against the live section object, so the next request
    # carries the edit — LIVE, the same reason the trio above is.
    ("ai", "protocol"): LIVE,
    ("ai", "api_key"): LIVE,
    # IDE-AI-1 (docs/ai-integration.md §0m): the IDE panel's two per-mode prompts. LIVE for B1's
    # own reason — `apps/ide/view.py` reads the live section per ask and `services/ai.py` sends it
    # on the next plan/build request, so the edit carries without a restart. The panel's rows are
    # the same str/PromptScreen treatment `ai.inline_instruction` already gets (the brief's
    # "same treatment as the existing inline_instruction row").
    ("ai", "ide_plan_instruction"): LIVE,
    ("ai", "ide_build_instruction"): LIVE,
}


def build_rows(
    config: Config,
    *,
    theme_names: Sequence[str] = (),
    spell_languages: Sequence[str] = (),
    ai_models: Sequence[str] = (),
) -> list[Entry]:
    """Every editable setting, in schema order, with headers between sections (§6: grouped form).

    The flat projection is kept whole: the pane slices it per category (`categories.py`), the
    coverage test asserts the slices partition it, and anything that needs the schema in list
    order — a prompt, a validation, an audit — still calls this one function.

    `theme_names`, `spell_languages` and `ai_models` are the three data-at-its-source option
    tables (§6): the schema cannot see the filesystem or the network, so the caller who
    discovered installed theme files / hunspell dictionaries / endpoint models hands the lists
    in here and the rows gain a selection control instead of a free-text prompt — enums and the
    dictionary cycle through `Row.options`, the AI model row opens its discovered picker
    (`ModelPickerScreen`) from the same answer. Empty `spell_languages` leaves
    `editor.spellcheck_dictionary` a prompt; empty `ai_models` (endpoint off, unreachable, or
    not yet probed) leaves `ai.model` the picker's free-text fallback — `validate()` still
    clamps any typed value to shape, so a typo cannot persist (§6).
    """
    entries: list[Entry] = []
    for section_field in dataclasses.fields(Config):
        section_name = section_field.name
        section = getattr(config, section_name)
        entries.append(Entry(f"[b]{escape(section_name)}[/b]"))
        for field in dataclasses.fields(section):
            options: Optional[tuple[str, ...]] = None
            if (section_name, field.name) == ("theme", "name") and theme_names:
                options = tuple(theme_names)
            if (section_name, field.name) == ("theme", "color_system"):
                options = COLOR_SYSTEM_CHOICES
            if (section_name, field.name) == ("terminal", "mode"):
                options = TERMINAL_MODES
            # §11 P20: the boot arrangement cycles like an enum, because there are exactly two legal
            # words and a prompt for a two-valued setting is how typos get into a config file.
            if (section_name, field.name) == ("shell", "layout"):
                options = LAYOUT_MODES
            # Post-P23 enhancement (2026-12-01): the switcher's colours cycle the sixteen ANSI names
            # — the §7 SSH rule made a closed table: what this list offers is exactly what an
            # unknown terminal is proven to draw legibly, so the panel cannot author a mud pair on
            # the user's behalf. No contrast validation (the user fixes his own pairs); a
            # hand-edited file can still hold any *name*, which `validate` resets with a warning —
            # the closed table is offered, and shape-checked, never blocked mid-keystroke.
            if section_name == "workspace" and field.name.endswith(("_bg", "_fg")):
                options = ANSI_16_COLOURS
            # §11 Phase A (re-homed): the dictionary cycles over "auto" plus what is installed on
            # this box — discovered, never hardcoded, exactly the theme-picker rule applied to
            # hunspell files.
            if (section_name, field.name) == ("editor", "spellcheck_dictionary") and spell_languages:
                options = (spellcheck.AUTO_LANGUAGE,) + tuple(spell_languages)
            # §11 Phase B1: the model *picker* lists exactly what the endpoint answered —
            # `/api/tags` on the Ollama dialect, `/v1/models` on the OpenAI one (chunk AI-1: the
            # service picks the path, the panel still just consumes the tuple) — the same
            # discovered-options rule a third time, now applied to a network source (probed off
            # the loop by `SettingsView._probe_ai` at mount and re-probed off the loop when the
            # row is clicked, `SettingsView._pick_model`). No answer: the picker's free-text
            # fallback, not a fake list.
            if (section_name, field.name) == ("ai", "model") and ai_models:
                options = tuple(ai_models)
            # Chunk AI-1: the dialect row cycles the schema's two words. This one is NOT a
            # data-at-its-source table — nothing on the network says which dialect it answers on,
            # the user does — so it takes the `shell.layout` treatment: a closed two-choice cycle,
            # because a prompt for a two-valued setting is how typos get into a config file.
            if (section_name, field.name) == ("ai", "protocol"):
                options = AI_PROTOCOLS
            entries.append(
                Entry(
                    field.name,
                    Row(
                        section=section_name,
                        key=field.name,
                        kind=_kind_of(field.type),
                        applies=_APPLIES.get((section_name, field.name), RESTART),
                        options=options,
                    ),
                )
            )
    return entries


class SettingsView(Horizontal):
    """The Control Panel: rail, table, state column — the schema's own persistence path."""

    window_title = _("Control Panel")

    #: The keys the window binds for itself — none of them is §14's. `f6` is the classic
    #: panel-switch chord, free at every layer (the WM binds neither f6 nor a bare digit; a
    #: focused `ListView`/`OptionList` binds neither either — measured on 8.2.8), and the bare
    #: digits are the rail's own speed keys, the ChoiceScreen family's convention. `tab` stays
    #: the WM's window cycle on purpose: an application does not quietly tax a desktop chord.
    BINDINGS = [
        # C2 ruling R4: the priority `ctrl+w` close, the Files mechanism verbatim — an editor
        # `Input` holding focus binds ctrl+w (cut-word-left) and would otherwise eat the
        # window's close (§1: one close path, posted as the window's own message).
        Binding("ctrl+w", "close_window_request", _("Close"), priority=True),
        Binding("f6", "switch_panel", _("Switch panel")),
        Binding("escape", "focus_nav", _("Category rail")),
        *(
            Binding(str(number), f"goto_category({number})", _("Category {number}").format(number=number))
            for number in range(1, 10)
        ),
    ]

    DEFAULT_CSS = """
    SettingsView {
        width: 1fr;
        height: 1fr;
    }
    SettingsView > #settings-side {
        width: 17;
        height: 1fr;
        background: $panel;
    }
    SettingsView > #settings-side > #settings-nav {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
        border: none;
        background: $panel;
    }
    SettingsView > #settings-pane {
        width: 1fr;
        height: 1fr;
    }
    SettingsView > #settings-pane > #settings-note {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    SettingsView > #settings-pane > #settings-heading {
        width: 1fr;
        height: auto;
        padding: 0 1;
    }
    SettingsView > #settings-pane > #settings-list {
        width: 1fr;
        height: 1fr;
    }
    SettingsView > #settings-pane > #settings-status {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    """

    #: The keys and the mouse, in the window's own words — and deliberately no explanation of
    #: what the State symbols mean: §5 of the brief reserves that for the future Help app.
    NOTE = _("[dim]enter edit · arrows move · f6 panels · 1-9 jump · right-click resets[/dim]")

    def _window(self):
        from nhsd.wm.window import Window  # local: the apps layer must not import the WM at scale

        return next((node for node in self.ancestors if isinstance(node, Window)), None)

    def action_close_window_request(self) -> None:
        """`ctrl+w` reaches this action (priority) and closes through the WM's one path (§1)."""
        window = self._window()
        if window is not None:
            self.post_message(window.CloseRequested(window))

    def __init__(self, desktop: object) -> None:
        super().__init__()
        self._desktop = desktop
        self._config: Config = desktop.config  # the live, effective config (§6)
        # The defaults are the whole baseline for the state column, read once: `default_config()`
        # returns a fresh instance and nothing here ever writes to this one. The state of a key is
        # `(live value vs default) + (kind of value)` — the same comparison `overrides_of()` makes
        # when the service saves — so the marker needs no storage of its own (§3, §7).
        self._defaults: Config = default_config()
        self.changes: list[tuple[str, object, object]] = []  # (section.key, old, new) for tests
        self.rejected: list[str] = []  # refused edits, with the schema's own reason (§11 P6)
        self.last_persist: Optional[bool] = None
        self._torn_down = False
        # The pane's state: which category is open, what it rendered, where the cursor was in
        # each category (so navigating away and back lands where the user left it), and the
        # column plan the current pane paints against.
        self._category_index = 0
        self._pane_entries: list[PaneEntry] = []
        self._cursor_memory: dict[str, Optional[int]] = {}
        self._grid: dict[str, Any] = {}
        # The one-shot reset guard: `None`, or the `section.key` currently being asked about.
        self._reset_question: Optional[str] = None
        # §11 Phase B1: the model names the endpoint last answered — the mount-time probe
        # (`_probe_ai`) and every picker-open probe (`_pick_model`) update it, empty otherwise.
        # Options only — the panel persists nothing from it; `ai.model` stays the one stored
        # fact (§6: discovered data is not state).
        self._ai_models: tuple[str, ...] = ()
        # P3 (preset doors): the test-visible outcome of each door's last completed attempt —
        # the same "named door, recorded answer" precedent as `changes`/`rejected`/`last_persist`.
        # `last_export`: {"path", "count", "failure"} after a write attempt; `last_import`: the
        # staged outcome (fatal | empty | declined | applied/refused/restart/new_window/
        # new_launch/notes). `None` until that door has run. `_pending_import` carries the read
        # batch from the off-loop reader to the review answer — pairs, never file handles.
        self.last_export: Optional[dict] = None
        self.last_import: Optional[dict] = None
        self._pending_import: Optional[tuple] = None

    # -- structure --------------------------------------------------------------------

    def compose(self):
        self._pane_entries = self._build_entries()
        yield Vertical(
            OptionList(*self._nav_options(), id="settings-nav"),
            id="settings-side",
        )
        yield Vertical(
            Static(self.NOTE, id="settings-note"),
            Static(self._heading_text(), id="settings-heading"),
            ListView(*self._list_items(), id="settings-list"),
            Static(self._status_text(), id="settings-status"),
            id="settings-pane",
        )

    @property
    def current_category(self) -> Category:
        """The open category — the rail's cursor and this are one fact, never two."""
        return CATEGORIES[self._category_index]

    def _nav_options(self) -> list[Option]:
        options: list[Option] = []
        for number, category in enumerate(CATEGORIES, start=1):
            # The digits label the speed keys the rail answers; the glyph is the house shape.
            # Both the label and the blurb are translations — data to the renderer, escaped (§9).
            options.append(
                Option(
                    f"[dim]{number}[/dim] {escape(category.glyph)} {escape(category.label)}",
                    id=category.id,
                )
            )
        return options

    def _rows_by_key(self) -> dict[str, Row]:
        return {
            f"{entry.row.section}.{entry.row.key}": entry.row
            for entry in build_rows(
                self._config,
                theme_names=self._theme_names(),
                spell_languages=spellcheck.languages(),
                ai_models=self._ai_models,
            )
            if entry.row
        }

    def _build_entries(self) -> list[PaneEntry]:
        """The pane's rows for the open category — the schema slice, plus its specials."""
        category = self.current_category
        rows = self._rows_by_key()
        entries: list[PaneEntry] = []
        show_headers = len(category.groups) > 1
        for group in category.groups:
            if show_headers:
                # The group name as *plain text*: the heading treatment (rule + underline) is
                # rendered by `_section_head_text`, so no markup is composed here at all.
                entries.append(PaneEntry("header", group.label))
            for ref in group.refs:
                if ref in category.renders and ref == "theme.name":
                    entries.extend(self._theme_entries())
                    continue
                row = rows.get(ref)
                if row is not None:
                    entries.append(PaneEntry("row", row=row))
        if category.id == "appearance":
            entries.append(PaneEntry("info", self._themes_dir_text()))
        for action, label in category.doors:
            # P3: a door line is an action the pane offers, declared in the category table —
            # selectable like a row, answered below by `_open_door`, right-click inert (the
            # reset handler sees a non-row/non-theme entry and returns).
            entries.append(PaneEntry("door", label=label, value=action))
        for line in category.placeholder:
            entries.append(PaneEntry("info", f"[dim]{escape(line)}[/dim]"))
        # The column header belongs to a table, not to prose: a pane of pure info lines carries
        # none (since §11 B1 the AI pane has rows too — the rule is about row-less panes only).
        if any(entry.kind in ("row", "theme") for entry in entries):
            entries.insert(0, PaneEntry("grid-head"))
        self._pane_entries = entries
        self._compute_grid()
        return entries

    def _theme_entries(self) -> list[PaneEntry]:
        names = self._theme_names()
        if not names:
            return [PaneEntry("info", f"[dim]{escape(_('no theme files found'))}[/dim]")]
        return [PaneEntry("theme", value=name) for name in names]

    def _list_items(self) -> list[ListItem]:
        items: list[ListItem] = []
        for entry in self._pane_entries:
            if entry.kind == "row":
                row = entry.row
                assert row is not None  # _build_entries guarantees it
                items.append(
                    SettingRow(
                        Static(self._row_text(row)),
                        id=f"row-{row.section}-{row.key}",
                    )
                )
            elif entry.kind == "theme":
                items.append(SettingRow(Static(self._theme_text(entry.value))))
            elif entry.kind == "door":
                items.append(
                    SettingRow(Static(self._door_text(entry)), id=f"door-{entry.value}")
                )
            elif entry.kind == "grid-head":
                items.append(ListItem(Static(self._head_text()), disabled=True))
            elif entry.kind == "header":
                # Group heading: rule above, underlined name below — plain-text label, styled
                # by construction (§9: the translated name is data, never markup).
                items.append(ListItem(Static(self._section_head_text(entry.label)), disabled=True))
            else:
                items.append(ListItem(Static(entry.label), disabled=True))
        return items

    def _first_selectable(self) -> Optional[int]:
        for index, entry in enumerate(self._pane_entries):
            if entry.kind in ("row", "theme", "door"):
                return index
        return None

    # -- the table -----------------------------------------------------------------------
    #
    # Column positions are arithmetic, computed once per pane and per width, consumed by every
    # row's Text. No widget layout does the aligning, so no border, style or theme decision can
    # shift a column: hiding the grid (`GRID_SEP = " "`) keeps every cell exactly where it is.

    def _pane_width(self) -> int:
        listing = self.query_one_optional("#settings-list", ListView)
        if listing is None:  # before compose (harnesses call the render helpers directly)
            return 48
        width = listing.content_region.width or listing.container_size.width
        return width if width > 0 else 48  # not laid out yet: plan, and on_resize will refine

    def _compute_grid(self) -> None:
        """Plan the current pane's columns against the current width. Pure arithmetic, O(rows).

        The ladder: all four columns with the grid glyphs; then (narrower) the same without the
        `when`-tag column; then (narrowest) `narrow` mode — same cells, single-space gaps, grid
        glyphs dropped — which keeps every column inside the WM's minimum window (§2's "works at
        smaller resolutions": the State column stays on the table's right edge even at 40
        window columns). Columns are content-width (capped), never pane-stretched: the first cut
        measured the pane and filled to it, which fed a scrollbar feedback loop (measured on
        8.2.8: planning against a scrollbar-short width and then filling it wrapped every row to
        two cells); a table of uniform cells is aligned no matter how much quiet sits to its
        right. The final trim keeps the whole table inside the pane, so no row can ever wrap.
        """
        entries = self._pane_entries
        row_entries = [entry for entry in entries if entry.row]
        theme_entries = [entry for entry in entries if entry.kind == "theme"]
        # Header words are floors too — a table whose header does not fit its columns lies.
        names = [entry.row.key for entry in row_entries] + [entry.value for entry in theme_entries]
        name_lengths = [cell_len(name) for name in names] + [cell_len(_("Setting")), _NAME_MIN]
        tags = [entry.row.applies for entry in row_entries]
        tag_lengths = [cell_len(tag) for tag in tags] + [cell_len(_("Applies"))]
        values = [self._display(entry.row, self._value(entry.row)) for entry in row_entries]
        value_lengths = [cell_len(str(value)) for value in values]
        if theme_entries:
            value_lengths.append(11)  # swatch(3) + marker(2) + weight word(≤6), spaced
        value_lengths.append(cell_len(_("Value")))
        state_w = max(cell_len(_("State")), 1)
        width = self._pane_width()
        name_w = min(max(name_lengths), _NAME_CAP)
        value_w = min(max(value_lengths), _VALUE_CAP)
        when_w = min(max(tag_lengths), _WHEN_CAP)
        # Overheads: grid mode pays 3·n+1 cells (a one-cell separator with a space on each side
        # of every column); narrow mode pays n+1 (single-space gaps, no glyphs, no edge paint).
        four = 3 * 4 + 1 + name_w + value_w + when_w + state_w
        three = 3 * 3 + 1 + name_w + value_w + state_w
        narrow = False
        when = width >= four
        if not when and width < three:
            # Even three grid columns will not fit: drop the glyphs to single-space gaps, and
            # let the floors decide — the state column keeps at least its marker's cell (§2).
            narrow = True
            when = False
            name_w = min(name_w, max(_NAME_MIN, width - 4 - _VALUE_MIN - 1))
            value_w = max(_VALUE_MIN, width - 4 - name_w - 1)
            state_w = max(1, width - 4 - name_w - value_w)

        # Final guarantee: the table is never wider than the pane — whatever the floors, the
        # header words, or a late scrollbar decided, no row may wrap to a second cell.
        def used() -> int:
            return (4 if narrow else 3 * 3 + 1) + name_w + (when_w if when else 0) + value_w + state_w

        if used() > width:
            value_w = max(1, value_w - (used() - width))
        if used() > width:
            name_w = max(1, name_w - (used() - width))
        self._grid = {
            "name_w": name_w,
            "value_w": value_w,
            "when_w": when_w,
            "state_w": state_w,
            "when": when,
            "narrow": narrow,
            "width": width,
            # The table's own width, at this plan — the section rules span exactly this, so a
            # heading reads as part of the table in every mode (grid, borderless, narrow).
            "total": used(),
        }

    def _grid_line(self, cells: Sequence[tuple[Text, int]]) -> Text:
        """Join padded cells by the grid separators: the table's only rendering path.

        Cells arrive as `(Text, column width)` and leave truncated-or-padded to exactly that
        width, so every column in the pane starts at the same cell (§2's alignment rule) whatever
        the row's content. The separator is one `dim` glyph per boundary — never a border widget
        — which is what keeps the borderless style a one-constant change; `narrow` mode uses the
        identical cell arithmetic with single-space gaps, so even there the grid was never what
        held the alignment.
        """
        grid = self._grid or {}
        narrow = grid.get("narrow", False)
        sep = GRID_SEP
        line = Text()
        if not narrow:
            line.append(f"{sep} ", style="dim")
        else:
            line.append(" ")
        for index, (cell, width) in enumerate(cells):
            if index:
                line.append(f" {sep} " if not narrow else " ")
            body = cell.copy()
            if body.cell_len > width:
                body.truncate(width, overflow="ellipsis", pad=True)
            elif body.cell_len < width:
                body.pad_right(width - body.cell_len)
            line.append(body)
        line.append(" " if narrow else f" {sep}")
        return line

    def _state_cells(self, state: str) -> Text:
        """The State column's cell: right-aligned inside its narrow area (§2's own area)."""
        marker = Text(state, style="bold")
        gap = self._grid.get("state_w", 1) - marker.cell_len
        if gap > 0:
            marker.pad_left(gap)
        return marker

    def _section_head_text(self, label: str) -> Text:
        """One section heading: a subtle rule, and the heading underlined directly below it.

        The heading treatment for the pane's groups — visual integration, no structural change:

        * line 1 is a `dim` horizontal rule spanning the table's own width from the current
          grid plan — so the rule starts and ends with the table in grid mode, in the
          borderless style (`GRID_SEP = " "`), and in `narrow` mode alike; the separator belongs
          to the heading, never to the column grid, and hiding the grid does not hide it;
        * line 2 is the group name in **bold underline** — one distinction above the bold
          setting keys, without colour, heavier chrome, or an extra blank line: the first
          setting follows immediately, so heading-to-setting spacing stays one row everywhere;
        * the label enters as plain text: a translated group name is data, and building the
          `Text` directly means no markup can ever be parsed out of it (§9, the P21 order).

        Underline is SGR 4 — classic, carried by every terminal tier this project supports
        (§7); on a monochrome console it degrades to the plain label exactly as every other
        decoration here does, and the rule plus the position still separate the section.
        """
        total = self._grid.get("total", 0)
        out = Text()
        out.append("─" * total, style="dim")
        out.append("\n")
        out.append(label, style="bold underline")
        return out

    def _head_text(self) -> Text:
        grid = self._grid or {"name_w": 12, "value_w": 12, "when_w": 8, "state_w": 5, "when": True}
        cells: list[tuple[Text, int]] = [
            (Text(_("Setting"), style="bold dim"), grid["name_w"]),
            (Text(_("Value"), style="bold dim"), grid["value_w"]),
        ]
        if grid["when"]:
            cells.append((Text(_("Applies"), style="bold dim"), grid["when_w"]))
        state_word = _("State")
        if grid["state_w"] < cell_len(state_word):
            # A one-cell state area cannot show the word honestly; an empty header cell still
            # marks the column — and the row markers below it need no legend (§5).
            state_word = ""
        cells.append((Text(state_word, style="bold dim"), grid["state_w"]))
        return self._grid_line(cells)

    # -- state: the origin of every value (§3) ---------------------------------------------

    def _state_of(self, row: Row) -> str:
        """Where this value came from, derived from the config the desktop already keeps.

        The classification is the brief's table, and the *derivation* is the point: the file
        `ConfigService.save()` writes contains exactly the keys whose live value differs from
        `default_config()` — that diff is the record of user intent, so the marker survives
        closing the panel, restarting the desktop and switching categories without any new
        state store (§3's persistence rule). The kind of the *value* decides between the two
        non-default markers:

        * a non-default value that IS one of the setting's included alternatives — a boolean
          (both words ship), an enum word, a theme whose file is in the package — reads
          `STATE_OPTION`;
        * a value no included list authored — a typed number, path or colour, free text — reads
          `STATE_USER`, as does a theme name resolving to a file in the user's config directory
          (a user file shadowing a built-in name is a *user-created* value, and the path says
          so — that is the origin-the-value-comparison-cannot-see case the brief names);
        * the reserved `"+"` is produced by nothing.
        """
        value = self._value(row)
        default = getattr(getattr(self._defaults, row.section), row.key)
        if row.section == "theme" and row.key == "name":
            # Origin first: a user file answering even the *default* name is a user-created
            # value — §3's "state/origin, not value comparison", in its sharpest case.
            if self._is_user_theme(str(value)):
                return STATE_USER
            return STATE_DEFAULT if value == default else STATE_OPTION
        if value == default:
            return STATE_DEFAULT
        if (row.section, row.key) == ("launcher", "terminal_mode"):
            # P11's mirror row: not an editor enum, but its words are the shipped pair.
            return STATE_OPTION if str(value) in TERMINAL_MODES else STATE_USER
        if row.kind is bool:
            return STATE_OPTION
        if row.options:
            return STATE_OPTION if str(value) in row.options else STATE_USER
        return STATE_USER

    def _is_user_theme(self, name: str) -> bool:
        """True unless the theme answering this name is a file that ships with nhsd (§6 paths).

        `ThemeService.discover()` already knows where every definition was read from; a user
        theme wins by path (same-name shadowing), and a name with no definition behind it (its
        file was removed since the config named it) is *not* an included option either way —
        "user-modified" is the honest reading.
        """
        service = getattr(self._desktop, "theme", None)
        definition = service.get(name) if service is not None else None
        if definition is None or definition.path is None:
            return True
        try:
            return not definition.path.resolve().is_relative_to(builtin_themes_dir().resolve())
        except OSError:  # pragma: no cover - an unreadable package dir is not a user file
            return False

    # -- painting rows ----------------------------------------------------------------------

    def _heading_text(self) -> str:
        category = self.current_category
        return (
            f"[b]{escape(category.glyph)} {escape(category.title)}[/b]\n"
            f"[dim]{escape(category.blurb)}[/dim]"
        )

    def _themes_dir_text(self) -> str:
        # §11 P21 order again: translate the template, escape the machine data, then paint.
        return (
            "[dim]"
            + _("user themes: {dir} · this list rescans when the panel opens").format(
                dir=escape(fit(str(user_themes_dir()), 40))
            )
            + "[/dim]"
        )

    def _row_text(self, row: Row) -> Text:
        """One setting: name cell, value cell, the applies-tag (while it fits), the state cell."""
        grid = self._grid or {"name_w": 14, "value_w": 14, "when_w": 10, "state_w": 5, "when": True}
        shown = str(self._display(row, self._value(row)))
        cells: list[tuple[Text, int]] = [
            (Text(row.key, style="bold"), grid["name_w"]),
            (Text(shown, style="cyan"), grid["value_w"]),
        ]
        if grid["when"]:
            cells.append((Text(row.applies, style="dim"), grid["when_w"]))
        cells.append((self._state_cells(self._state_of(row)), grid["state_w"]))
        return self._grid_line(cells)

    def _display(self, row: Row, value: object) -> str:
        if row.kind is bool:
            return _("on") if value else _("off")
        text = str(value)
        if row.kind is str and len(text) > 34:
            return fit(text, 34)
        return text

    def _theme_text(self, name: str) -> Text:
        """One theme as a table line: name cell, swatch+weight cell, the state of `theme.name`.

        The swatch is built from the *same* `ThemeDefinition.theme_for(capability)` path the
        desktop paints with (§6: one downgrade table, never a second), so what the picker shows
        is what the desktop will do — and on a terminal that cannot show a colour, it honestly
        shows nothing but the name. The selected marker is a shape (●), not a hue (§14); the
        State column mirrors the `theme.name` setting itself — `*` for a built-in choice, `-`
        for a file from the user's themes directory — and shows beside the line that *is* the
        current value, because that line, not the setting row, is where a picker's choice lives.
        """
        grid = self._grid or {"name_w": 14, "value_w": 14, "when_w": 10, "state_w": 5, "when": True}
        selected = name == self._config.theme.name
        service = getattr(self._desktop, "theme", None)
        definition = service.get(name) if service is not None else None
        swatch: Optional[Text] = None
        if definition is not None:
            try:
                generated = definition.theme_for(service.capability).to_color_system().generate()
                swatch = Text.assemble(
                    (" ", Style(bgcolor=generated.get("background") or "grey15")),
                    (" ", Style(bgcolor=generated.get("foreground") or "grey70")),
                    (" ", Style(bgcolor=generated.get("accent") or generated.get("primary") or "grey50")),
                )
            except Exception:  # noqa: BLE001 - a colour decision must not break a panel (§6)
                swatch = None
        value = Text()
        value.append(swatch if swatch is not None else Text("   "))
        value.append(" ")
        value.append("●" if selected else " ", "bold" if selected else "")
        if definition is not None:
            value.append(" ")
            value.append(_("dark") if definition.dark else _("light"), Style(dim=True))
        state = ""
        if selected:
            row = self._rows_by_key().get("theme.name")
            state = self._state_of(row) if row is not None else ""
        cells: list[tuple[Text, int]] = [
            (Text(name, "bold" if selected else ""), grid["name_w"]),
            (value, grid["value_w"]),
        ]
        # The applies-tag column shows the theme row's tag (every theme line is one answer to
        # `theme.name`, and `theme.name` is live), so the column keeps its meaning across rows.
        if grid["when"]:
            row = self._rows_by_key().get("theme.name")
            cells.append((Text(row.applies if row is not None else "", style="dim"), grid["when_w"]))
        cells.append((self._state_cells(state), grid["state_w"]))
        return self._grid_line(cells)

    def _door_text(self, entry: PaneEntry) -> str:
        """One door line: the label bold, the machine note dim (both safe: label is a msgid,
        the path is fitted data — §9's escape-at-composition order, P21's rule)."""
        note = ""
        if entry.value == "export":
            where = paths.shorten(presets.default_export_path())
            note = " [dim]" + _("→ {path}").format(path=escape(fit(where, 34))) + "[/dim]"
        elif entry.value == "import":
            note = " [dim]" + _("from any presets file") + "[/dim]"
        return f"[b]{escape(entry.label)}[/b]" + note

    def _theme_names(self) -> tuple[str, ...]:
        theme = getattr(self._desktop, "theme", None)
        return theme.names() if theme is not None else ()

    #: What the capability tier is called in the enum, and what a human should read on screen.
    #: §11 P21: the *values* are display words (marked); the *keys* are `Capability` enum values
    #: and stay exactly as `theme.capability.value` spells them.
    _CAPABILITY_WORDS = {"none": _("monochrome"), "standard": _("8-colour"),
                         "eight_bit": _("256-colour"),
                         "truecolor": _("truecolour"), "auto": _("auto")}

    def _ai_model_problem(self) -> str:
        """§11 B1 bugfix (box report #3): a configured model that is not among the discovered
        list. Only asserted when the last probe actually returned a **non-empty** list (an
        endpoint that is down, or up with nothing pulled, gives no basis to validate — so a
        hand-typed name stays legitimate offline, exactly the "free-text when the endpoint is
        silent" guarantee). Returns an already-marked, data-escaped sentence fragment, or "".
        """
        models = self._ai_models
        ai = getattr(self._config, "ai", None)
        configured = (getattr(ai, "model", "") or "").strip() if ai is not None else ""
        if models and configured and configured not in models:
            return _("model {name} is not on the endpoint — pick a listed one").format(
                name=escape(fit(strip_control(configured), 30))
            )
        return ""

    def _refresh_status(self) -> None:
        """Repaint just the status line — the cheap door for the AI problem after a category
        switch or a finished probe (a full `_paint` re-flows the whole table for no reason, §8)."""
        status = self.query_one_optional("#settings-status", Static)
        if status is not None and not self._torn_down:
            status.update(self._status_text())

    def _status_text(self) -> str:
        theme = getattr(self._desktop, "theme", None)
        raw = theme.capability.value if theme is not None else "auto"
        capability = self._CAPABILITY_WORDS.get(raw, raw)
        where = self._config_path()
        # §11 P21 order: translate the fixed template, escape the dynamic data (the config path is
        # machine data that may contain "["), then display. The `[dim]…[/dim]` wrapper is layout,
        # kept outside the msgid so it never reaches a translator as prose.
        base = "[dim]" + _("terminal: {capability} · saved to {path}").format(
            capability=escape(capability), path=escape(fit(str(where), 36))
        ) + "[/dim]"
        # §11 B1 bugfix: on the AI pane, if the stored model is not one the (reachable) endpoint
        # reported, say so on this one line — never a silent bad value, never a modal. The f9
        # chat panel already states the same fact; this surfaces it where the name was set.
        # No new widget, no new row: it reuses the status line the pane always had (§2 floor).
        if self.current_category.id == "ai":
            problem = self._ai_model_problem()
            if problem:
                return base + " [yellow]" + problem + "[/yellow]"
        return base

    def _config_path(self):
        service = getattr(self._desktop, "config_service", None)
        return service.path if service is not None else "?"

    # -- navigation ---------------------------------------------------------------------

    def initial_focus(self):
        # Keys start in the pane — the old app's muscle memory (arrows/enter edit rows) — and
        # `f6`/digits move the keyboard, never the mouse requirement.
        return self.query_one_optional("#settings-list", ListView)

    async def _show_category(self, index: int) -> None:
        """Open one category: remember where the old one was, restore the new one's cursor."""
        if index == self._category_index or not 0 <= index < len(CATEGORIES):
            return
        listing = self.query_one_optional("#settings-list", ListView)
        if listing is not None:
            self._cursor_memory[self.current_category.id] = listing.index
        self._category_index = index
        self._pane_entries = self._build_entries()
        if listing is None:  # pragma: no cover - composed before any switch can run
            return
        heading = self.query_one_optional("#settings-heading", Static)
        if heading is not None:
            heading.update(self._heading_text())
        await listing.clear()
        await listing.extend(self._list_items())
        restore = self._cursor_memory.get(CATEGORIES[index].id)
        if restore is None:
            restore = self._first_selectable()
        if restore is not None:
            listing.index = restore
        self._refresh_status()  # §11 B1: the AI-model problem only shows on the ai pane (§3)

    async def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        # The rail *is* the navigation: arrows browse categories like a desktop's own list —
        # the pane follows the cursor, so nothing needs an extra keystroke to look around.
        await self._show_category(event.option_index)

    async def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        await self._show_category(event.option_index)
        rows = self.query_one_optional("#settings-list", ListView)
        if rows is not None:
            rows.focus()  # enter a category and the keyboard arrives inside it

    async def select_category(self, category_id: str) -> None:
        """The named door for tests and callers: open a category by its stable id."""
        for index, category in enumerate(CATEGORIES):
            if category.id == category_id:
                nav = self.query_one_optional("#settings-nav", OptionList)
                if nav is not None:
                    nav.highlighted = index
                await self._show_category(index)
                return

    def action_switch_panel(self) -> None:
        nav = self.query_one_optional("#settings-nav", OptionList)
        rows = self.query_one_optional("#settings-list", ListView)
        if nav is None or rows is None:  # pragma: no cover - before compose
            return
        if self.app.focused is nav:
            rows.focus()
        else:
            nav.focus()

    def action_focus_nav(self) -> None:
        nav = self.query_one_optional("#settings-nav", OptionList)
        if nav is not None:
            nav.focus()

    def action_goto_category(self, number: int) -> None:
        nav = self.query_one_optional("#settings-nav", OptionList)
        if nav is None:  # pragma: no cover - before compose
            return
        index = number - 1
        if 0 <= index < len(CATEGORIES):
            nav.highlighted = index  # the highlight handler does the rest — one path (§1)

    def on_resize(self, event: events.Resize) -> None:
        # The table is arithmetic on the pane's width, so a resize re-plans columns and repaints
        # text — the cursor, the focus, the category and the DOM all hold their places (§7: no
        # rebuild, no timer, nothing polled; this handler runs only when the size really moved).
        if not self._torn_down:
            self._paint()

    # -- editing ------------------------------------------------------------------------

    async def on_list_view_selected(self, event: ListView.Selected) -> None:
        index = event.index
        if index is None or index >= len(self._pane_entries):
            return
        entry = self._pane_entries[index]
        if entry.kind == "row" and entry.row is not None:
            self.edit(entry.row)
        elif entry.kind == "theme":
            self.select_theme(entry.value)
        elif entry.kind == "door":
            # P3: the preset doors — the pane's action lines (categories.py declares them).
            self._open_door(entry.value)

    def edit(self, row: Row) -> None:
        """Bool and enum rows act in place; the AI model row opens its picker; the rest go
        through the existing prompt."""
        if row.kind is bool:
            self._apply(row, not self._value(row))
            return
        # §11 B1: the model row is a *selection*, not a cycle and not (first) a prompt — one
        # click opens the discovered-names picker, which probes the endpoint afresh off the loop
        # and shows a wait line while it runs. `enter` and a left-click arrive through this same
        # door (`on_list_view_selected`), so the gesture cannot fork the behaviour (§1).
        if (row.section, row.key) == ("ai", "model"):
            self._pick_model(row)
            return
        if row.options:
            current = self._value(row)
            try:
                position = row.options.index(str(current))
            except ValueError:
                position = -1
            self._apply(row, row.options[(position + 1) % len(row.options)])
            return
        self.app.push_screen(
            PromptScreen(
                f"{row.section}.{row.key}",
                # §11 P23 closes the word-order limit P21 recorded for this prompt: each
                # applies-tag gets a whole msgid, not one template with a translated
                # fragment dropped into `{applies}`. English renders byte-identical to the
                # composed form ("int · applied live · esc cancels"), and a translator can
                # reorder the full sentence. `{kind}` is a type name — data, per P21. The
                # fallback covers a hypothetical fifth tag: it composes unmarked (the tag set
                # is closed today; a future tag registers its own whole sentence).
                _PROMPT_QUESTIONS.get(
                    row.applies, "{kind} · applied {applies} · esc cancels"
                ).format(kind=row.kind.__name__, applies=row.applies),
                placeholder=str(self._value(row)),
                hint=_("enter applies · esc cancels"),
            ),
            lambda text: self._prompt_applied(row, text),
        )

    def select_theme(self, name: str) -> None:
        """Pick one discovered theme — the same row the old cycling line edited (§6)."""
        if name == self._config.theme.name:
            return  # already live; re-applying would rewrite the file for nothing
        row = self._rows_by_key().get("theme.name")
        if row is None:  # pragma: no cover - the schema always carries the row
            return
        self._apply(row, name)

    def _prompt_applied(self, row: Row, text: str) -> None:
        if not text.strip():
            return  # cancelled
        parsed = self._parse(row, text.strip())
        if parsed is None:
            problem = _("{value} is not a {kind}").format(value=text.strip(), kind=row.kind.__name__)
            self.rejected.append(problem)
            self._report(problem, severity="error")
            self._paint()
            return
        self._apply(row, parsed)

    def _parse(self, row: Row, text: str) -> Optional[Any]:
        try:
            if row.kind is int:
                return int(text)
            if row.kind is float:
                return float(text)
        except ValueError:
            return None
        return text  # str rows: validation is the schema's job below

    def _value(self, row: Row) -> Any:
        return getattr(getattr(self._config, row.section), row.key)

    # -- the one path a change takes: validate, apply, persist (§6) ----------------------

    def _apply(self, row: Row, value: Any) -> None:
        # Validate *before* touching the live config: a rejected edit cannot corrupt anything, and
        # a file written later can only ever contain values the loader itself would accept (§6).
        accepted, coerced, reason = self._validate(row, value)
        if not accepted:
            problem = reason or _("{value} is not a valid {key}").format(
                value=repr(value), key=f"{row.section}.{row.key}"
            )
            self.rejected.append(problem)
            self._report(problem, severity="error")
            self._paint()
            return
        old = self._value(row)
        setattr(getattr(self._config, row.section), row.key, coerced)
        self.changes.append((f"{row.section}.{row.key}", old, coerced))
        self._persist()

    def _validate(self, row: Row, value: Any) -> tuple[bool, Any, Optional[str]]:
        """Ask the schema — the same validator that guards boot — about one candidate (§6).

        P1 factoring (owner ruling R1): the reject-on-warning rule itself lives in
        `settings.validate_pair`, the shared door this panel and the presets applier call —
        ONE validator, never two. What remains here is the panel's own addition: a row that
        cycles a fixed option list refuses anything outside it before the schema is asked.
        T1 (owner ruling T-R3): the panel hands the shared door its discovered theme names
        (`_theme_names()`, the same list the picker rows were built from) so `theme.name`
        carries membership — for a legal value the answer is unchanged by one byte: an
        out-of-list pick still dies at the options door above before `validate_pair` is
        reached, and an empty discovery keeps the pre-T1 shape-only behaviour exactly (T-R2).
        The behaviour of both doors is byte-for-byte what this method did before.
        """
        if row.options and str(value) not in row.options:
            return False, None, _("{value} is not one of: {options}").format(
                value=repr(value), options=", ".join(row.options)
            )
        return validate_pair(row.section, row.key, value, theme_names=self._theme_names())

    def _persist(self) -> None:
        """Save through the service (never by writing JSON here, §6) and re-announce the rows.

        to_thread because the atomic path fsyncs: the write is tiny (§6's whole point), but an SBC
        on an SD card is precisely the slow-storage case §8 says never to paint over.
        """
        service = getattr(self._desktop, "config_service", None)
        if service is None:  # pragma: no cover - the desktop always builds one
            self._report(_("no config service — changes are live but cannot be saved"), severity="warning")
            self._paint()
            return
        self.run_worker(self._persist_worker(service), exclusive=True, group="settings-save")

    async def _persist_worker(self, service) -> None:
        saved = await asyncio.to_thread(service.save)
        self.last_persist = saved
        if saved:
            self._report(_("saved"), severity="info")
        else:
            # The live value is applied and the old file is intact: `save()` never truncates (§6).
            self._report(
                _("saved nowhere — the file was not written; live values still apply until restart"),
                severity="error",
                title=_("Control Panel"),
            )
        self._paint()

    # -- right-click reset (§4) ------------------------------------------------------------

    def on_setting_row_reset_requested(self, event: SettingRow.ResetRequested) -> None:
        """The row's button-3 message, answered by the pane's index — one mapping, no duplicates.

        Inert unless the setting under that line carries a marker: defaults have nothing to
        restore (§4's second rule), headers and info lines are not settings, and an unselected
        theme line marks nothing — only the line *showing* the current value answers.
        """
        listing = self.query_one_optional("#settings-list", ListView)
        if listing is None:  # pragma: no cover - a click needs a mounted list
            return
        children = list(listing.children)
        if event.item not in children:  # a row removed mid-gesture (category switch): drop it
            return
        index = children.index(event.item)
        if index >= len(self._pane_entries):  # pragma: no cover - lists and entries are aligned
            return
        entry = self._pane_entries[index]
        if entry.kind == "row" and entry.row is not None:
            row = entry.row
        elif entry.kind == "theme" and entry.value == self._config.theme.name:
            row = self._rows_by_key().get("theme.name")
        else:
            return
        if row is None or not self._state_of(row):
            return  # a default setting right-clicked is inert — nothing to reset, nothing said
        self._confirm_reset(row)

    def _confirm_reset(self, row: Row) -> None:
        """Ask the house confirm dialog about exactly one setting, then take the one change path.

        `ConfirmScreen` is the desktop's own named-decision dialog (P2/P4): `y`/`enter` answers
        yes, `n`/`esc` no, the box sits above everything, and the question names what it will
        touch. Confirming is `self._apply(row, default)` — the same validate → live → save →
        `config.changed` route every edit takes, which is why the indicator lands empty: the
        reset key drops out of `overrides_of()` and reads as the default it is (§3's derivation,
        again proving no marker needs its own storage). Cancelling dismisses with `False` and
        this code path touches nothing at all.
        """
        default = getattr(getattr(self._defaults, row.section), row.key)
        value = self._value(row)
        key = f"{row.section}.{row.key}"
        # One question in flight, ever — the StartMenuScreen one-shot pattern. The pilot posts
        # MouseDown/MouseUp *and* a Click, and `App.on_event` also synthesizes a Click from the
        # pair (measured on 8.2.8), so one right-click can arrive twice; a live terminal delivers
        # only the synthesized one, and either way this guard keeps exactly one dialog per
        # gesture. The dismiss callback clears it, so the next right-click asks fresh.
        if self._reset_question is not None:
            return
        self._reset_question = key
        question = _("{key} · currently {value} · reset to default {default}?").format(
            key=key, value=str(value), default=str(default)
        )

        def answer(yes: bool) -> None:
            self._reset_question = None
            if yes:
                self._apply(row, default)

        self.app.push_screen(
            ConfirmScreen(_("Reset setting"), question, hint=_("y/enter reset · n/esc keep")),
            answer,
        )

    # -- the preset doors (P3: E-R2/E-R3/E-R4/E-R5) ----------------------------------------

    def _open_door(self, action: str) -> None:
        """One dispatch table for the pane's door lines (E-R6: existing structure, existing
        dialog surfaces — a door is a route, never a second mechanism). An unknown id says
        nothing and changes nothing; the tests pin that every declared door answers here."""
        if action == "export":
            self._export_door()
        elif action == "import":
            self._import_door()

    # -- the export door: the current desktop, honestly (E-R4/E-R5) ------------------------

    def _export_door(self) -> None:
        """The path prompt — `PromptScreen`, the same surface every other typed edit uses.

        An empty answer means the default `~/nhsd-presets.json` (E-R5) — confirmed, see
        `_resolve_door_path`; the question is plain text because `PromptScreen` escapes it at
        render (the `_ai_fallback_reason` lesson — pre-escaping would double-escape).
        """
        where = paths.shorten(presets.default_export_path())
        self.app.push_screen(
            PromptScreen(
                _("Export presets"),
                _(
                    "Writes every setting that differs from the defaults to a presets file "
                    "(never an API key). Enter uses {path} · esc cancels"
                ).format(path=where),
                placeholder=where,
                hint=_("enter exports · esc cancels"),
            ),
            lambda text: self._resolve_door_path(
                text, _("Export presets"), self._export_target_ready
            ),
        )

    def _resolve_door_path(self, text: str, title: str, on_ready) -> None:
        """Blank input means "use the default path" (E-R5) — but `PromptScreen` answers esc and
        empty-enter with the SAME `""` (its shipped contract since P2: cancel is `""`), so an
        accept of the default is confirmed explicitly rather than guessed. A typed path is
        already explicit intent and runs straight through. Decline touches nothing (E-R3's
        spirit on both doors)."""
        raw = (text or "").strip()
        if raw:
            on_ready(presets.door_path(raw))  # "~"/"~user" expand here — door UX, not validation
            return
        default = presets.default_export_path()
        self.app.push_screen(
            ConfirmScreen(
                title,
                _("Use the default path {path}?").format(path=paths.shorten(default)),
                hint=_("y/enter use it · n/esc cancels"),
            ),
            lambda yes: on_ready(default) if yes else None,
        )

    def _export_target_ready(self, target) -> None:
        if target.exists():
            # E-R5: no silent clobber, decline the DEFAULT. `ChoiceScreen` answers `enter` with
            # its FIRST option, so the first option is KEEP — a stray Enter protects the file
            # (P2 W-R5's abort default, moved to the desktop's own dialog family).
            self.app.push_screen(
                ChoiceScreen(
                    _("Replace existing file?"),
                    _(
                        "{path} already exists. Keeping it writes nothing."
                    ).format(path=paths.shorten(target)),
                    options=(
                        ("keep", "k", _("keep the existing file")),
                        ("replace", "r", _("replace it with this export")),
                    ),
                    hint=_("k keep · r replace · esc keeps"),
                ),
                lambda answer: self._export_replace_answered(target, answer == "replace"),
            )
            return
        self._export_write(target)

    def _export_replace_answered(self, target, yes: bool) -> None:
        if yes:
            self._export_write(target)
            return
        self.last_export = {"path": str(target), "count": 0, "failure": None, "declined": True}
        self._report(_("export declined — the existing file was kept"))

    def _export_write(self, target) -> None:
        """Off the loop like every other write: the atomic path fsyncs, and an SBC on an SD
        card is precisely §8's case. `_persist_worker`'s discipline, same exclusive group."""
        self.run_worker(self._export_worker(target), exclusive=True, group="settings-presets")

    async def _export_worker(self, target) -> None:
        count, failure = await asyncio.to_thread(presets.write_export, self._config, target)
        if self._torn_down:
            return
        self.last_export = {"path": str(target), "count": count, "failure": failure}
        if failure is None:
            self._report(
                _("presets: exported {count} settings to {path}").format(
                    count=count, path=escape(paths.shorten(target))
                )
            )
        else:
            # The service already named the failure; say it, never stack it (§6).
            self._report(failure, severity="error", title=_("Control Panel"))
        self._paint()

    # -- the import door: review, then the live batch through the one path (E-R2/E-R3) ------

    def _import_door(self) -> None:
        """Ask for the file first; the read is off-loop, the review is E-R3's gate."""
        where = paths.shorten(presets.default_export_path())
        self.app.push_screen(
            PromptScreen(
                _("Import presets"),
                _(
                    "Reads a presets file and lists every pair for review before anything "
                    "changes. Enter reads {path}; type another path to override it."
                ).format(path=where),
                placeholder=where,
                hint=_("enter reads · esc cancels"),
            ),
            lambda text: self._resolve_door_path(
                text, _("Import presets"), self._import_target_ready
            ),
        )

    def _import_target_ready(self, source) -> None:
        self.run_worker(self._import_read_worker(source), exclusive=True, group="settings-presets")

    async def _import_read_worker(self, source) -> None:
        # THE door-side reader of the shared envelope rules (E-R5/E-R1: one parser, no second).
        entries, fatal, notes = await asyncio.to_thread(presets.read_batch, source)
        if self._torn_down:
            return
        if fatal is not None:
            # Named refusal, nothing applied, the file stays exactly as found (never fatal §6).
            self.last_import = {"source": str(source), "fatal": fatal}
            self.rejected.append(fatal)
            self._report(fatal, severity="error", title=_("Control Panel"))
            return
        if not entries:
            line = _("presets import: {path} carries no pairs — nothing applied").format(
                path=escape(paths.shorten(source))
            )
            self.last_import = {"source": str(source), "empty": True}
            self._report(line)
            return
        warning = self._ai_armed_line(entries)
        self._pending_import = (source, list(entries), list(notes))
        self.app.push_screen(
            PresetReviewScreen(
                paths.shorten(source), [self._review_line(entry) for entry in entries],
                ai_warning=warning,
            ),
            self._import_review_answered,
        )

    @staticmethod
    def _review_line(entry: object) -> str:
        """One pair as review text: `key = value` verbatim from the FILE (the engine has not
        run yet — the review shows what was asked, the result names what landed). Junk lines
        show their repr, bounded, and the engine refuses them on apply; file data is
        control-stripped here and markup-escaped at render (§9)."""
        if not isinstance(entry, dict):
            return strip_control(repr(entry))[:120]
        name = entry.get("key")
        if "value" not in entry:
            shown = _("(no value)")
        else:
            try:
                shown = json.dumps(entry["value"], ensure_ascii=False)
            except (TypeError, ValueError):  # pragma: no cover - a parsed value is JSON-native
                shown = repr(entry["value"])
        return strip_control(f"{name} = {fit(shown, 40)}")[:120]

    def _ai_armed_line(self, entries: list) -> str:
        """E-R3: when the batch carries `ai.enabled: true`, the review screen says it — the
        armed network door, the EFFECTIVE base_url (the batch's own when it carries one, else
        the live config's), and the owner's literal phrase, the wizard's W-R7 words."""
        armed = any(
            isinstance(entry, dict)
            and entry.get("key") == "ai.enabled"
            and entry.get("value") is True
            for entry in entries
        )
        if not armed:
            return ""
        base_url = None
        for entry in entries:
            if isinstance(entry, dict) and entry.get("key") == "ai.base_url":
                value = entry.get("value")
                if isinstance(value, str):
                    base_url = value
        if base_url is None:
            base_url = self._config.ai.base_url
        return _(
            "ai.enabled=true — the network door is armed (base_url: {url}) · check carefully "
            "before proceeding"
        ).format(url=base_url or _("no endpoint configured"))

    def _import_review_answered(self, apply: bool) -> None:
        staged, self._pending_import = self._pending_import, None
        if staged is None or self._torn_down:  # pragma: no cover - a review without its batch
            return
        source, entries, notes = staged
        if not apply:
            # E-R3: decline changes NOTHING — no setattr, no save, no rename, no report file.
            self.last_import = {"source": str(source), "declined": True}
            self._report(_("import declined — nothing changed"))
            self._paint()
            return
        # E-R2: the LIVE bulk panel-equivalent. Old values are snapshotted before the engine
        # runs (pairs apply in order; `changes` records the pre-batch value like a row edit
        # records the pre-edit one). The engine is the SHARED function the boot wrapper calls
        # (E-R1) — one parse of the pair rules, one validator, T1 membership included.
        pre: dict[str, object] = {}
        for entry in entries:
            if isinstance(entry, dict) and isinstance(entry.get("key"), str):
                section, dot, key = entry["key"].partition(".")
                try:
                    pre[entry["key"]] = (
                        getattr(getattr(self._config, section), key) if dot else None
                    )
                except AttributeError:
                    pass  # junk section/key names: the engine refuses them, no pre-value
        applied, refused, pair_notes = presets.apply_pairs(entries, self._config)
        for record in applied:
            self.changes.append((record["key"], pre.get(record["key"]), record["value"]))
        for record in refused:
            self.rejected.append(record["reason"])
        # WHEN each applied value can take effect, named from the panel's own table (E-R2: a
        # value that needs a restart — or a new window / new launch — is never claimed live.
        # `keys.map` lands under restart honestly through the default: its semantics belong to
        # `WorkspaceScreen.on_mount` (workspace.py:342) and `config.changed` never re-arms it
        # (workspace.py:511-534); no hot-reload is invented here.)
        buckets: dict[str, list[str]] = {RESTART: [], NEW_WINDOW: [], NEW_LAUNCH: []}
        for record in applied:
            # `split(".", 1)` — never a bare `_` throwaway: `_` is gettext in this module (the
            # P21 rule), and a two-name unpack here would shadow it and kill every later `_()`.
            tag = _APPLIES.get(tuple(record["key"].split(".", 1)), RESTART)
            if tag in buckets:
                buckets[tag].append(record["key"])
        outcome = notes + pair_notes
        self.last_import = {
            "source": str(source),
            "applied": [record["key"] for record in applied],
            "refused": refused,
            "restart": buckets[RESTART],
            "new_window": buckets[NEW_WINDOW],
            "new_launch": buckets[NEW_LAUNCH],
            "notes": outcome,
        }
        if applied:
            # ONE `ConfigService.save()` for the whole batch — the panel's own persist path,
            # changed-signal fan-out as today (E-R2/§6). Zero applied ⇒ no save, no file
            # (boot's all-refused batch writes nothing; the door stays byte-compatible with
            # that rule, and the live config is untouched too since nothing was accepted).
            self._persist()
        summary = _("presets import: {applied} applied, {refused} refused").format(
            applied=len(applied), refused=len(refused)
        )
        if buckets[RESTART]:
            summary += _(" · after restart: {keys}").format(keys=", ".join(buckets[RESTART]))
        if buckets[NEW_WINDOW]:
            summary += _(" · new window: {keys}").format(keys=", ".join(buckets[NEW_WINDOW]))
        if buckets[NEW_LAUNCH]:
            summary += _(" · new launch: {keys}").format(keys=", ".join(buckets[NEW_LAUNCH]))
        self._report(summary, severity="info" if not refused else "warning", title=_("Control Panel"))
        for line in outcome:
            # The engine's named lines (armed door, warn-and-ignore) reach the user through
            # the panel's existing report channel — no second notification framework (§6).
            self._report(line, severity="warning", title=_("Control Panel"))
        self._paint()

    # -- painting -----------------------------------------------------------------------

    def _paint(self) -> None:
        if self._torn_down:
            return
        try:
            listing = self.query_one("#settings-list", ListView)
        except Exception:  # pragma: no cover - not composed yet
            return
        # Re-plan columns against the current width (§2/§7: the plan is arithmetic over the
        # pane's rows, cheap, and only *text* is then re-set on the existing Statics).
        # Updating a row's Static leaves the ListView cursor exactly where it was — no index
        # dance needed, and P5 proved disabled headers are skipped by the cursor anyway. The
        # pane's entries and the list's children are index-aligned by construction (§1: one list).
        self._compute_grid()
        children = list(listing.children)
        for index, entry in enumerate(self._pane_entries):
            if index >= len(children):
                continue
            child = children[index]
            if not isinstance(child, ListItem):
                continue
            static = child.query_one(Static)
            if entry.kind == "row" and entry.row is not None:
                static.update(self._row_text(entry.row))
            elif entry.kind == "theme":
                # A change to `theme.name` moves the ● marker and the state column; a change to
                # `theme.color_system` repaints every swatch at the new tier. Text-only — the
                # cursor, the focus and the category stay exactly where the user left them.
                static.update(self._theme_text(entry.value))
            elif entry.kind == "door":
                # Text-only like every other line; the export note's path is read fresh.
                static.update(self._door_text(entry))
            elif entry.kind == "grid-head":
                static.update(self._head_text())
            elif entry.kind == "header":
                # Section headings repaint with the plan: their rules span the table's current
                # width, so a resize (or a late scrollbar) re-measures them like every column.
                static.update(self._section_head_text(entry.label))
        status = self.query_one_optional("#settings-status", Static)
        if status is not None:
            status.update(self._status_text())

    def on_mount(self) -> None:
        # §6: themes are files, discovered at run time — rescan so a theme dropped in since the
        # desktop booted lands in the picker the moment the panel opens. A failure here is the
        # unreadable-config-dir case the service already degrades on; the panel keeps its old list.
        service = getattr(self._desktop, "theme", None)
        if service is not None:
            try:
                service.discover(refresh=True)
            except Exception:  # noqa: BLE001 - discovery is data, never a crash (§6)
                pass
        self._probe_ai()  # §11 Phase B1: model options from the endpoint, off the loop
        self._paint()

    def _probe_ai(self) -> None:
        """§11 Phase B1: discover the endpoint's model names, on a worker, only if enabled.

        Never on the event loop (`asyncio.to_thread` — a hung endpoint must not freeze the
        panel, §8), and *no probe at all* while `ai.enabled` is False: enabled=False blocks all
        network calls, and the panel's mount path is a network caller like any other. Failure
        is not an option and not a message either: an unreachable endpoint simply leaves
        `ai.model` a free-text prompt (options discovered: none) — the settings schema still
        clamps whatever is typed to shape, so a typo cannot persist (§6).
        """
        settings = getattr(self._config, "ai", None)
        if settings is None or not settings.enabled:
            self._ai_models = ()
            return
        self.run_worker(self._ai_probe_worker(), exclusive=True, group="settings-ai")

    async def _ai_probe_worker(self) -> None:
        service = AiService(self._config.ai)
        try:
            models = await asyncio.to_thread(service.models)
        except Exception:  # noqa: BLE001 - discovery is data, never a crash (§6)
            models = ()
        if self._torn_down:
            return
        self._ai_models = tuple(models)
        if self.current_category.id == "ai":
            if self._ai_models:
                await self._refresh_ai_pane()
            self._refresh_status()  # §11 B1: the model-problem line needs the discovered list

    async def _refresh_ai_pane(self) -> None:
        """Re-render a *visible* AI pane with its new options — `_show_category`'s discipline
        (entries, list, cursor memory) applied to the category that never closed."""
        listing = self.query_one_optional("#settings-list", ListView)
        if listing is None:
            return
        self._pane_entries = self._build_entries()
        await listing.clear()
        await listing.extend(self._list_items())
        memory = self._cursor_memory.get("ai")
        listing.index = memory if memory is not None else self._first_selectable()

    # -- the model picker (§11 B1: click opens the discovered selection) -----------------

    def _pick_model(self, row: Row) -> None:
        """Open the picker busy and probe afresh — the dropdown shows what the endpoint has
        *now*, not what the panel remembered at mount. The wait is bounded by the service's own
        `STATUS_TIMEOUT_SECONDS` (2 s), and it is *visible*: the busy line reads as a load, not
        as a hang (§8). No network happens on the loop — the probe is `asyncio.to_thread` like
        every other AI call here — and `ai.enabled` False short-circuits inside the service
        (`status()` answers DISABLED without touching a socket), so an off assistant falls back
        instantly rather than waiting two seconds for nothing."""
        service = AiService(self._config.ai)
        screen = ModelPickerScreen(service.origin())
        self.app.push_screen(screen, lambda outcome: self._model_pick_answered(outcome))
        self.run_worker(self._model_probe_worker(screen), exclusive=True, group="settings-ai")

    async def _model_probe_worker(self, screen: ModelPickerScreen) -> None:
        """The click-time probe: names into the open picker, or a one-line why + fallback."""
        service = AiService(self._config.ai)
        try:
            status = await asyncio.to_thread(service.status)
        except Exception:  # noqa: BLE001 - discovery is data, never a crash (§6)
            status = AiStatus(AiState.UNREACHABLE, configured=(self._config.ai.model or "").strip())
        if self._torn_down:
            return
        # The freshly probed list *is* the panel's answer now: markers, the not-on-endpoint
        # line and the free-text gate all read `self._ai_models`, and a stale cached list must
        # not veto a name the endpoint just confirmed (§6: discovered data is not state — the
        # last real answer is).
        changed = tuple(status.models) != self._ai_models
        self._ai_models = tuple(status.models)
        if screen in self.app.screen_stack:
            if self._ai_models:
                screen.populate(self._ai_models)
            else:
                screen.dismiss(ModelFallback(self._ai_fallback_reason(service, status)))
        if changed and self.current_category.id == "ai":
            await self._refresh_ai_pane()
            self._refresh_status()

    def _ai_fallback_reason(self, service: AiService, status: AiStatus) -> str:
        """One line saying *why* the picker fell back to free text (§6: say why, in one line).
        Templates are marked; the origin is the credential-free form, inserted as **plain text**
        — `PromptScreen` escapes the question itself at render, so pre-escaping here would
        double-escape markup characters (an IPv6 origin's brackets) into visible noise."""
        if status.state is AiState.DISABLED:
            return _("AI is off — turn it on to list models, or type a name")
        origin = service.origin()
        if status.state is AiState.UNREACHABLE:
            if not origin:
                return _("no endpoint configured — type the model name")
            return _("cannot reach {endpoint} — type the model name").format(endpoint=origin)
        return _("the endpoint has no models yet — type the model name")

    def _model_pick_answered(self, outcome: Optional[Union[ModelPicked, ModelFallback]]) -> None:
        # Re-resolve the row from the live projection: the picker probe may have replaced the
        # options list (and the pane) while the screen was open, and the row captured at click
        # time carries the *old* clamp — a confirmed name must never be refused by a stale one.
        row = self._rows_by_key().get("ai.model")
        if row is None:  # pragma: no cover - the schema always carries the row
            return
        if outcome is None:
            return  # esc: the picker closed, nothing was chosen, the config never moved
        if isinstance(outcome, ModelPicked):
            self._apply(row, outcome.name)
            return
        # Fallback: the *existing* free-text door, with the one-line reason stated above the
        # ordinary question, so offline config editing still works and says why it is needed.
        self.app.push_screen(
            PromptScreen(
                f"{row.section}.{row.key}",
                outcome.reason
                + "\n"
                + _PROMPT_QUESTIONS.get(
                    row.applies, "{kind} · applied {applies} · esc cancels"
                ).format(kind=row.kind.__name__, applies=row.applies),
                placeholder=str(self._value(row)),
                hint=_("enter applies · esc cancels"),
            ),
            lambda text: self._prompt_applied(row, text),
        )

    def on_unmount(self) -> None:
        self._torn_down = True

    # -- reporting ------------------------------------------------------------------------

    def _report(self, message: str, *, severity: str = "info", title: str = _("Control Panel")) -> None:
        notify = getattr(self._desktop, "notify", None)
        if notify is not None:
            notify.push(title, message, severity, source="settings")

    def selected_row(self) -> Optional[Row]:
        """The row under the cursor — for tests and for any UI that must ask, never assume."""
        try:
            listing = self.query_one("#settings-list", ListView)
        except Exception:  # pragma: no cover - before compose
            return None
        index = listing.index
        if index is None or index >= len(self._pane_entries):
            return None
        return self._pane_entries[index].row

    def pane_entries(self) -> tuple[PaneEntry, ...]:
        """What the pane currently shows — the fact the coverage tests read."""
        return tuple(self._pane_entries)


__all__ = [
    "Entry",
    "LIVE",
    "ModelFallback",
    "ModelPicked",
    "ModelPickerScreen",
    "NEW_LAUNCH",
    "NEW_WINDOW",
    "PaneEntry",
    "PresetReviewScreen",
    "RESTART",
    "Row",
    "STATE_DEFAULT",
    "STATE_OPTION",
    "STATE_USER",
    "SettingRow",
    "SettingsView",
    "build_rows",
]
