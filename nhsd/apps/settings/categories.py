"""The Control Panel's category table (redesign of §11 P6's Settings app).

The old app painted *every* schema field in one continuous list; this module is the reason it no
longer has to. It is pure data — no widgets, no Textual import — and it answers exactly one
question: which `settings.Config` field is shown where. Every rule that keeps the panel honest
lives here or in `view.py`:

* **The schema stays the source of rows.** A category names `section.key` references; the kinds,
  option tables, apply-later tags and default markers keep coming from `settings.Config` and
  `view.build_rows` (§6: one settings system, and a knob with no consumer is still a review
  question, not a UI question).
* **Coverage is asserted, not remembered.** `tests/test_settings_app.py` pins that every schema
  field lands in exactly one category (or is *rendered* specially, declared in `renders`) — so an
  application that grows a config section cannot silently vanish from the panel, and a field
  cannot appear twice with two answers. A later app's settings join the panel by adding one
  `Category` line here plus its section in `settings.py`: no rewrite (§7's modularity rule).
* **Nothing fake.** A category with no consumer behind it is not created. `ai` *shipped* as an
  honest placeholder (declared lines, no rows, no config section) exactly so the AI phase could
  convert it with one line — which §11 Phase A did: `AiSettings` joined the schema, the Spelling
  group below points at real controls, and the remaining lines still name what is *not* wired
  yet (providers, models, connection). The table, the rail, the pane machinery and the coverage
  test needed no redesign — precisely the "accommodate later without redesigning" requirement.

Labels are translation msgids (`_`), machine ids never are (§11 P21's split, the whole app's
rule). `glyph` follows the taskbar/start-menu convention: one cell, present in console fonts.
"""

from __future__ import annotations

from dataclasses import dataclass

from nhsd.util.i18n import _


@dataclass(frozen=True)
class Group:
    """One titled block of settings inside a category.

    `refs` are `section.key` strings resolving to `Row`s built by `view.build_rows`; a key listed
    in the owning category's `renders` is deliberately *absent* here because the pane paints that
    row with a dedicated control (the theme picker) rather than a plain editable line.
    """

    label: str
    refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Category:
    """One rail row and the pane it selects."""

    id: str  # stable, machine-facing — never marked or translated
    label: str  # the rail's short label (msgid)
    glyph: str  # one cell before the rail label
    title: str  # the pane heading (msgid)
    blurb: str  # one line under the heading: what this category is for (msgid)
    groups: tuple[Group, ...] = ()
    renders: tuple[str, ...] = ()  # schema keys this category paints as something other than rows
    placeholder: tuple[str, ...] = ()  # info lines (msgid) for a category with no settings yet


CATEGORIES: tuple[Category, ...] = (
    Category(
        id="general",
        label=_("General"),
        glyph="◆",
        title=_("General"),
        blurb=_("The taskbar, the clock, and how much the desktop remembers."),
        groups=(
            Group(
                _("Taskbar & clock"),
                (
                    "shell.show_clock",
                    "shell.show_hostname",
                    "shell.show_terminal_info",
                    "shell.show_metrics",
                    "shell.clock_seconds",
                ),
            ),
            Group(_("Notifications"), ("notify.history_limit",)),
        ),
    ),
    Category(
        id="appearance",
        label=_("Appearance"),
        glyph="◐",
        title=_("Appearance"),
        blurb=_("Desktop colours — themes are files, and the picker shows what is installed."),
        groups=(
            Group(_("Theme"), ("theme.name",)),  # rendered by the picker (`renders`)
            Group(_("Colour tier"), ("theme.color_system",)),
        ),
        renders=("theme.name",),
    ),
    Category(
        id="desktop",
        label=_("Desktop"),
        glyph="▣",
        title=_("Desktop"),
        blurb=_("Workspaces, the boot arrangement, and the size floor windows obey."),
        groups=(
            Group(_("Workspaces"), ("shell.workspaces", "shell.layout")),
            Group(
                _("Terminal windows"),
                (
                    "terminal.min_cols",
                    "terminal.min_rows",
                    "terminal.mode",
                    # P11's mirrored field: the validator keeps `launcher.terminal_mode` equal to
                    # `terminal.mode` (the view already receives the launcher settings), and the
                    # old list showed it — the redesign preserves it, §6's preserve-everything rule.
                    "launcher.terminal_mode",
                ),
            ),
        ),
    ),
    Category(
        id="files",
        label=_("Files"),
        glyph="▤",
        title=_("Files"),
        blurb=_("The file manager's boundary and the bounds it enumerates within."),
        groups=(
            Group(_("Roots & trash"), ("files.root", "files.trash_dir")),
            Group(
                _("Enumeration limits"),
                (
                    "files.max_entries",
                    "files.max_read_bytes",
                    "files.scan_batch",
                    "files.page_rows",
                    "files.watch_seconds",
                ),
            ),
        ),
    ),
    Category(
        id="search",
        label=_("Search"),
        glyph="⌕",
        title=_("Search"),
        blurb=_("The path index: what it walks, how deep, and how much it keeps."),
        groups=(
            Group(
                _("Path index"),
                (
                    "search.roots",
                    "search.max_entries",
                    "search.max_depth",
                    "search.candidates",
                    "search.page_rows",
                ),
            ),
        ),
    ),
    Category(
        id="editor",
        label=_("Editor"),
        glyph="✎",
        title=_("Text editor"),
        blurb=_("The editor window's own defaults. Colours here never touch the desktop."),
        groups=(
            Group(_("Window"), ("editor.soft_wrap", "editor.show_line_numbers")),
            Group(_("Colours"), ("editor.foreground", "editor.background")),
        ),
    ),
    Category(
        id="ide",
        label=_("IDE"),
        glyph="▩",
        title=_("NHS IDE"),
        blurb=_("The IDE window's own defaults, independent of the editor and the desktop."),
        groups=(
            Group(_("Window"), ("ide.show_file_tree", "ide.soft_wrap")),
            Group(_("Buffers"), ("ide.show_line_numbers", "ide.syntax_highlighting")),
        ),
    ),
    Category(
        id="system",
        label=_("System"),
        glyph="◉",
        title=_("System"),
        blurb=_("Sampling cadence for the monitors, and the caps on launched programs."),
        groups=(
            Group(
                _("Monitor sampling"),
                (
                    "system.sample_seconds",
                    "system.disk_seconds",
                    "system.disk_timeout_seconds",
                    "system.history_samples",
                ),
            ),
            Group(
                _("Launched programs"),
                (
                    "launcher.output_lines",
                    "launcher.output_line_bytes",
                    "launcher.terminate_grace_seconds",
                ),
            ),
        ),
    ),
    Category(
        id="ai",
        label=_("AI"),
        glyph="✦",
        title=_("AI"),
        blurb=_("Spelling runs the system hunspell, live in the editor; providers arrive with later phases."),
        groups=(
            # §11 Phase A: the placeholder's promised conversion — `AiSettings` joined the schema
            # and this line became a real group. The options on `spellcheck_language` are
            # discovered from the dictionaries installed on the box (plus "auto"), the same
            # data-on-disk rule as the theme picker — never a hardcoded list.
            Group(_("Spelling"), ("ai.spellcheck_enabled", "ai.spellcheck_language")),
        ),
        placeholder=(
            _("Spelling: misspelled words are underlined in the editor; f8 asks suggestions. Disable here."),
            _("Providers — local (e.g. Ollama) and network (e.g. LM Studio on another machine)."),
            _("Models — several per provider, with capabilities and a choice per task."),
            _("Connection — availability checked and shown before anything is asked."),
            _("Only spelling is wired today: no model, provider, prompt or connection exists to configure."),
        ),
    ),
)


def category_ids() -> tuple[str, ...]:
    """Rail order, as ids — the machine-facing view of the table."""
    return tuple(category.id for category in CATEGORIES)


__all__ = ["CATEGORIES", "Category", "Group", "category_ids"]
