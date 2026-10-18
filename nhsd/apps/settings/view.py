"""Settings app (§11 P6: the primary editor for `config.json`, §6's own words).

The screen is *driven by the schema*: its rows are built from `settings.Config`'s dataclasses, so a
later phase that adds a knob with a consumer adds a row here automatically, and no parallel
settings system can creep in alongside the one §6 defines. Values are validated by the same
`settings.validate()` that loads the file at boot — the settings app cannot write a config file the
desktop would refuse to trust later (§6: invalid settings must not corrupt the file), and a rejected
edit changes nothing at all.

Live application is declared honestly per key (§11 P6: "apply live where practical", and document
the rest). Each row carries the answer to *who reads this setting and when*:

* **live** — a consumer re-reads it on every use (`FileService` at each scan, the launcher at each
  spawn) or the shell re-arms on `config.changed` (clock/sweep intervals, the theme, the size floor).
* **new** — existing widgets/services built it into their state at construction; the next window
  or launch gets the new value. That is *not* a restart, but pretending it were instant would be
  a lie, so it says "new window" / "new launch".
* **restart** — the panel composes its toggles once, and a bounded history is a `deque` with a
  fixed `maxlen`; re-wiring either mid-session is the kind of quiet second system §2 forbids.
"""

from __future__ import annotations

import asyncio
import dataclasses
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from rich.markup import escape
from textual.containers import Vertical
from textual.widgets import ListView, ListItem, Static

from nhsd.settings import COLOR_SYSTEM_CHOICES, LAYOUT_MODES, TERMINAL_MODES, Config, default_config, validate
from nhsd.util.i18n import _
from nhsd.util.text import fit
from nhsd.widgets.dialog import PromptScreen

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
}


def build_rows(config: Config, *, theme_names: Sequence[str] = ()) -> list[Entry]:
    """Every editable setting, in schema order, with headers between sections (§6: grouped form)."""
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


class SettingsView(Vertical):
    """The settings window: read the live config, change a row, persist through the service."""

    window_title = _("Settings")

    DEFAULT_CSS = """
    SettingsView {
        width: 1fr;
        height: 1fr;
    }
    SettingsView > #settings-note {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    SettingsView > ListView {
        width: 1fr;
        height: 1fr;
    }
    SettingsView > #settings-status {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    """

    NOTE = _("[dim]enter changes · values vs defaults shown · applied as tagged[/dim]")

    def __init__(self, desktop: object) -> None:
        super().__init__()
        self._desktop = desktop
        self._config: Config = desktop.config  # the live, effective config (§6)
        self.changes: list[tuple[str, object, object]] = []  # (section.key, old, new) for tests
        self.rejected: list[str] = []  # refused edits, with the schema's own reason (§11 P6)
        self.last_persist: Optional[bool] = None
        self._torn_down = False

    # -- structure --------------------------------------------------------------------

    def compose(self):
        yield Static(self.NOTE, id="settings-note")
        yield ListView(*self._items(), id="settings-list")
        yield Static(self._status_text(), id="settings-status")

    def _items(self) -> list[ListItem]:
        items: list[ListItem] = []
        for entry in build_rows(self._config, theme_names=self._theme_names()):
            if entry.row is None:
                items.append(ListItem(Static(entry.label), disabled=True))
            else:
                items.append(ListItem(Static(self._row_text(entry.row)), id=f"row-{entry.row.section}-{entry.row.key}"))
        return items

    def _row_text(self, row: Row) -> str:
        section = getattr(self._config, row.section)
        value = getattr(section, row.key)
        default = getattr(getattr(default_config(), row.section), row.key)
        shown = self._display(row, value)
        # §6: "settings app shows default vs override per key" — the marker is the whole point of
        # having an in-app view of a comment-free file.
        over = "*" if value != default else " "
        return f"{over} [b]{escape(row.key)}[/b] [cyan]{escape(str(shown))}[/cyan] [dim]{row.applies}[/dim]"

    def _display(self, row: Row, value: object) -> str:
        if row.kind is bool:
            return _("on") if value else _("off")
        text = str(value)
        if row.kind is str and len(text) > 34:
            return fit(text, 34)
        return text

    def _theme_names(self) -> tuple[str, ...]:
        theme = getattr(self._desktop, "theme", None)
        return theme.names() if theme is not None else ()

    #: What the capability tier is called in the enum, and what a human should read on screen.
    #: §11 P21: the *values* are display words (marked); the *keys* are `Capability` enum values
    #: and stay exactly as `theme.capability.value` spells them.
    _CAPABILITY_WORDS = {"none": _("monochrome"), "standard": _("8-colour"),
                         "eight_bit": _("256-colour"),
                         "truecolor": _("truecolour"), "auto": _("auto")}

    def _status_text(self) -> str:
        theme = getattr(self._desktop, "theme", None)
        raw = theme.capability.value if theme is not None else "auto"
        capability = self._CAPABILITY_WORDS.get(raw, raw)
        where = self._config_path()
        # §11 P21 order: translate the fixed template, escape the dynamic data (the config path is
        # machine data that may contain "["), then display. The `[dim]…[/dim]` wrapper is layout,
        # kept outside the msgid so it never reaches a translator as prose.
        return (
            "[dim]"
            + _("terminal: {capability} · saved to {path}").format(
                capability=escape(capability), path=escape(fit(str(where), 36))
            )
            + "[/dim]"
        )

    def _config_path(self):
        service = getattr(self._desktop, "config_service", None)
        return service.path if service is not None else "?"

    # -- editing ------------------------------------------------------------------------

    def initial_focus(self):
        return self.query_one_optional(ListView)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        index = event.index
        rows = [entry for entry in build_rows(self._config, theme_names=self._theme_names())]
        if index >= len(rows) or rows[index].row is None:
            return
        self.edit(rows[index].row)

    def edit(self, row: Row) -> None:
        """Bool and enum rows act in place; numbers and paths go through the existing prompt."""
        if row.kind is bool:
            self._apply(row, not self._value(row))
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
        """Ask the schema — the same validator that guards boot — about one candidate (§6)."""
        if row.options and str(value) not in row.options:
            return False, None, _("{value} is not one of: {options}").format(
                value=repr(value), options=", ".join(row.options)
            )
        candidate, warnings = validate({row.section: {row.key: value}})
        prefix = f"{row.section}.{row.key}"
        for warning in warnings:
            if warning.startswith(prefix) or f"{prefix}:" in warning or f"{prefix} " in warning:
                return False, None, warning
        return True, getattr(getattr(candidate, row.section), row.key), None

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
                title=_("Settings"),
            )
        self._paint()

    # -- painting -----------------------------------------------------------------------

    def _paint(self) -> None:
        if self._torn_down:
            return
        try:
            listing = self.query_one(ListView)
        except Exception:  # pragma: no cover - not composed yet
            return
        # Updating a row's Static leaves the ListView cursor exactly where it was — no index
        # dance needed, and P5 proved disabled headers are skipped by the cursor anyway.
        entries = build_rows(self._config, theme_names=self._theme_names())
        # `children` is indexable (DOMNodeList); there is no `get_child_at` in textual 8.2.8
        # (the P2 lesson again: query the API you have, not the one you remember).
        children = list(listing.children)
        for index, entry in enumerate(entries):
            if entry.row is None or index >= len(children):
                continue
            child = children[index]
            if isinstance(child, ListItem):
                child.query_one(Static).update(self._row_text(entry.row))
        status = self.query_one_optional("#settings-status", Static)
        if status is not None:
            status.update(self._status_text())

    def on_mount(self) -> None:
        self._paint()

    def on_unmount(self) -> None:
        self._torn_down = True

    # -- reporting ------------------------------------------------------------------------

    def _report(self, message: str, *, severity: str = "info", title: str = _("Settings")) -> None:
        notify = getattr(self._desktop, "notify", None)
        if notify is not None:
            notify.push(title, message, severity, source="settings")

    def selected_row(self) -> Optional[Row]:
        """The row under the cursor — for tests and for any UI that must ask, never assume."""
        try:
            listing = self.query_one(ListView)
        except Exception:  # pragma: no cover - before compose
            return None
        index = listing.index
        if index is None:
            return None
        entries = build_rows(self._config, theme_names=self._theme_names())
        return entries[index].row if index < len(entries) else None


__all__ = ["Entry", "LIVE", "NEW_LAUNCH", "NEW_WINDOW", "RESTART", "Row", "SettingsView", "build_rows"]
