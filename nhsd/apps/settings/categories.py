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
  field lands in exactly one category, or is *rendered* specially (declared in `renders`), or is
  an explicitly *reserved* field (declared in `RESERVED_PANEL_FIELDS` with its reason — §10
  refuses a row for a knob nobody reads, so `keys.map`, `window.sizes` and `bashrc.overrides` are
  listed there, not shown, while B1's `ai.api_key` **left** the list in chunk AI-1 the moment
  `services/ai.py` grew the consumer that reads it) — so an
  application that grows a config section cannot silently vanish from the panel, and a field
  cannot appear twice with two answers. A later app's settings join the panel by adding one
  `Category` line here plus its section in `settings.py`: no rewrite (§7's modularity rule).
* **Nothing fake.** A category with no consumer behind it is not created. `ai` is the rule's
  full circle, proven in production: it shipped as an honest placeholder (declared lines, no
  rows, no config section), §11 Phase A converted it with exactly one line plus `AiSettings`,
  spellcheck was re-homed to `editor` — dictionary checks are an editor behaviour, not an AI
  provider (§2) — and the section left with it, and §11 Phase B1 revived the same line with a
  real section whose consumer exists first (`services/ai.py`, wired by `apps/editor`'s `f9`
  panel) before any knob appeared, and chunk AI-1 closed the other half of the same rule: the
  reserved `ai.api_key` became a row only once the transport started sending it, and `ai.protocol`
  joined because one line of that transport reads it. The table, the rail, the pane machinery and
  the coverage
  test absorbed the whole round trip unmodified: precisely the "accommodate later without
  redesigning" requirement, exercised twice.

Labels are translation msgids (`_`), machine ids never are (§11 P21's split, the whole app's
rule). `glyph` follows the taskbar/start-menu convention: one cell, present in console fonts.

P3 addition: a category may also declare `doors` — action entries, not settings. Doors never
enter the coverage partition (they reference no schema field); the pane machinery paints them
and `view.SettingsView._open_door` answers them. The one door category today is "presets":
the export/import pair this chunk attaches here per owner ruling E-R6.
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
    #: P3 (2026-12-11): action entries this pane offers — `(door id, label msgid)` pairs,
    #: selectable lines answered by `view.SettingsView._open_door`. Doors are NOT settings: they
    #: name no `section.key`, so the coverage partition sees nothing new (this field is not
    #: `refs`), and the pane machinery treats them like the theme lines already are — entries
    #: this module declares, the view paints. Each door must exist in the view (pinned by
    #: `tests/test_settings_app.py`), exactly as each ref must resolve to a row.
    doors: tuple[tuple[str, str], ...] = ()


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
        blurb=_("Workspaces, the taskbar switcher, the boot arrangement, and the size floor windows obey."),
        groups=(
            Group(_("Workspaces"), ("shell.workspaces", "shell.layout")),
            # Post-P23 enhancement (2026-12-01): the switcher's own slice. Nine rows, no contrast
            # validation — the colours are what the widget paints; the bracketed current-workspace
            # marker needs none of them to read (`architecture/development-notes.md`).
            Group(
                _("Workspace switcher"),
                (
                    "workspace.show_switcher",
                    "workspace.ws1_bg",
                    "workspace.ws1_fg",
                    "workspace.ws2_bg",
                    "workspace.ws2_fg",
                    "workspace.ws3_bg",
                    "workspace.ws3_fg",
                    "workspace.ws4_bg",
                    "workspace.ws4_fg",
                ),
            ),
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
                    "files.tree_width",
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
            # §11 Phase A, re-homed: spellcheck is dictionary-based, so it belongs to the editor's
            # own defaults (§2: per-application settings read by their window), not the AI tab.
            # The dictionary row's options are discovered from the hunspell files installed on
            # the box (plus "auto") — the same data-on-disk rule as the theme picker. Unlike the
            # face rows (read at window construction), the spelling pair applies LIVE: the open
            # editor subscribes to `config.changed` (`apps/editor/view.py`).
            Group(_("Spelling"), ("editor.spellcheck", "editor.spellcheck_dictionary")),
        ),
    ),
    Category(
        id="ide",
        label=_("IDE"),
        glyph="▩",
        title=_("NHS IDE"),
        blurb=_("The IDE window's own defaults, independent of the editor and the desktop."),
        groups=(
            Group(_("Window"), ("ide.show_file_tree", "ide.soft_wrap", "ide.tree_width")),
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
        blurb=_("One model endpoint: what is on, where it lives, which dialect it speaks, which"
                " model answers."),
        groups=(
            # §11 Phase B1: the category's first real rows, and the consumer exists first —
            # `services/ai.py` is the transport, `apps/editor`'s `f9` panel is its mouthpiece.
            # `ai.enabled` gates every network call at the service door; clicking `ai.model`
            # opens a picker over the names the endpoint discovers — `/api/tags` on the Ollama
            # dialect, `/v1/models` on the OpenAI one (chunk AI-1: the service picks the path, the
            # picker, the tuple and the widget are unchanged either way) — the endpoint re-probed
            # off the loop, a bounded wait line shown while it runs, names shown verbatim — and
            # falls back to free text (with the one-line reason) when nothing answers (the
            # `spell_languages` mechanism, threaded into `build_rows` as `ai_models`) —
            # discovered, never hardcoded (§6).
            # Chunk AI-1 added the two rows this category had been holding back, both because a
            # consumer now reads them. `ai.protocol` cycles the schema's two dialect words
            # (`AI_PROTOCOLS`, the `shell.layout` mechanism verbatim) — a closed table, not a
            # discovery, because nothing on the network decides which shape an endpoint speaks.
            # `ai.api_key` moved out of `RESERVED_PANEL_FIELDS` for exactly the reason the
            # reservation declared: `services/ai.py` now sends it as a bearer token on the OpenAI
            # dialect, so the knob has a consumer and §10's objection is gone. The panel has no
            # masked-entry control and no widget was invented for it, so it is an ordinary string
            # row — the value shows in the Value cell and the prompt placeholder. Nothing writes it
            # for the user, the presets doors still refuse the pair in and out (§9), and the service
            # never logs it.
            Group(_("Assistant"), ("ai.enabled", "ai.num_predict")),
            Group(_("Endpoint"), ("ai.base_url", "ai.protocol", "ai.model", "ai.api_key")),
            # §11 Phase B2 (folded Chunk A): the generation bound joins *Assistant* (it is how
            # the assistant answers — read by both request bodies in `services/ai.py`), and the
            # inline pair forms one new group because its consumer is one feature: the editor's
            # f5 path (`apps/editor/view.py`). Every row in this category — B1's three, B2's
            # three, AI-1's two — is LIVE for B1's own reason: the
            # service and the view read the live section object per request/per ask, so the next
            # one carries the edit; no restart, no second source of truth (§6).
            Group(_("Inline edits"), ("ai.inline_instruction", "ai.inline_context_lines")),
            # IDE-AI-1 (docs/ai-integration.md §0m): the IDE panel's two per-mode prompts join as
            # one new group because their consumer is one feature — the IDE window's f5 panel
            # (`apps/ide/view.py`), sent per ask through `services/ai.py`'s plan/build doors against
            # the live section (LIVE, the same reason every other ai row is). `ai.inline_instruction`
            # above is NOT repurposed: the editor keeps its own sentence, the IDE gets its own two.
            Group(_("IDE panel"), ("ai.ide_plan_instruction", "ai.ide_build_instruction")),
        ),
        placeholder=(
            # Info lines stay honest about what B1 does NOT wire (the reserve's old rule, now
            # applied beside real rows instead of instead of them).
            _("One endpoint, two dialects: no streaming, no conversation history, no cloud defaults."),
            # IDE-AI-1 (docs/ai-integration.md §0m): the IDE panel line is no longer a deferral —
            # it shipped. The line now states where each door lives and that the two prompts below
            # drive it, so the pane never claims a wired surface is still pending.
            _("The editor docks chat on f9 and inline edits on f5; the IDE panel opens on f5."),
            # §11 Phase B2: the inline door's promise, stated where its knobs live (§9: every
            # apply is user-confirmed in the diff review before it can touch a buffer).
            _("Inline edits run in the editor on f5 — every apply is confirmed in a diff review."),
            _("The IDE panel runs in the IDE on f5: plan mode chats, build mode proposes a diff to accept."),
        ),
    ),
    Category(
        # C1 (keybind rethink, 2026-12-08): the rail entry for the keymap section, shipped
        # file-only on purpose. `keys.map` is a schema field whose consumers today are nhsd's
        # validator and Textual (`shell/keymap.load_keymap` then `App.set_keymap`, both wired by
        # the workspace mount — the semantic refusals land with C2 R7), not a panel row:
        # inventing an
        # editable line for a `dict[str, str]` the row machinery cannot honestly paint or
        # validate is exactly what §10 refuses — and the brief says so. The field therefore
        # joins `RESERVED_PANEL_FIELDS` (the `ai.api_key` exemption pattern, pinned by
        # `tests/test_settings_app.py`), and this pane states where the file edit happens.
        # The keymap's editing UI is a later chunk; this line keeps the coverage invariant true
        # — a setting cannot be neither shown nor declared.
        id="keys",
        label=_("Keys"),
        glyph="↵",
        title=_("Key bindings"),
        blurb=_("The desktop's chords. Editing lands here with the keymap chunks."),
        placeholder=(
            _("Remaps are a config-file edit for now: keys.map maps an action id to a key string."),
            _("The Control Panel's keymap rows arrive with a later chunk; nothing here is faked."),
        ),
    ),
    Category(
        # P3 (presets export/import doors, 2026-12-11): the presets file's two doors, attached
        # to the panel per owner ruling E-R6 — no new app, no palette entry, no new structure:
        # a rail row whose pane offers actions instead of settings. The pane carries NO schema
        # refs (the coverage partition is untouched by design — doors move settings, they are
        # not settings), one honest blurb, and the file contract stated where the doors live.
        # The export is the current desktop minus the secret (E-R4); the import reviews before
        # touching (E-R3) and persists through the panel's own one save path (E-R2).
        id="presets",
        label=_("Presets"),
        glyph="⇄",
        title=_("Preset export & import"),
        blurb=_("Carry this machine's settings to another nhsd, as a file you can read."),
        doors=(
            ("export", _("Export the current settings")),
            ("import", _("Import a preset batch")),
        ),
        placeholder=(
            _("Export writes the settings that differ from the defaults — never an API key (§9)."),
            _("A file dropped at ~/.local/state/nhsd/presets.json applies once, at the next boot."),
            _("Import lists every pair for review first; some values take effect after a restart."),
        ),
    ),
)


#: Schema fields deliberately **not** shown as panel rows, each with its named reason. The
#: coverage test in `tests/test_settings_app.py` asserts this set is exactly what it covers: a
#: field may be reserved (persisted, no consumer yet — §10 forbids a *row* for that), but no
#: setting may be neither shown nor declared, and nothing may join this list without a reason.
#: Three members, each with its named chunk: C1's `keys.map` (file-only v1 — the map DOES have
#: consumers, `shell/keymap.load_keymap` and `App.set_keymap` via the workspace mount, but no panel
#: UI until the keymap chunks, and a plain row cannot paint a mapping honestly), W1's
#: `window.sizes` (file-only v1, the same pattern: the map's consumer is `WindowManager.open_spec`
#: reading it live on the next window, but §10's row machinery cannot paint a `dict[str, str]`, so
#: no dict row is invented and the field stays declared-here-not-shown), and BM3's
#: `bashrc.overrides` (file-only, the same shape of reason again: the BashRC Manager decodes it at
#: mount and its Save door writes it, but no panel row can paint a map).
#: `ai.api_key` **left this list in chunk AI-1**, exactly as its reason anticipated: it was reserved
#: for "a later provider-auth phase", that phase landed, `services/ai.py` now reads the field and
#: sends it on the OpenAI dialect, and a knob with a consumer is a row. The coverage test's pinned
#: set shrank by that one named member and nothing else joined — the same equality pin that made
#: the reservation safe is what makes its removal auditable.
RESERVED_PANEL_FIELDS: dict[str, str] = {
    "keys.map": "file-only in C1 (keybind rethink): remaps persist in the config and reach Textual "
    "through App.set_keymap, but the panel's keymap UI is a later chunk — no fake row for a mapping",
    "window.sizes": "file-only in W1 (per-app window sizes): each entry reaches the window manager "
    "at open_spec for the next window it opens, but the panel's row machinery cannot paint a "
    "dict[str, str] honestly (§10) — a sizes editor is a later chunk, no fake row",
    "bashrc.overrides": "file-only in BM3 (saved prompt-builder overrides): the BashRC Manager "
    "decodes this map at mount and its Save door writes it through validate_pair + ConfigService, "
    "but the panel's row machinery cannot paint a dict[str, str] honestly (§10) — a dict editor is a "
    "later chunk, no fake row",
}


def category_ids() -> tuple[str, ...]:
    """Rail order, as ids — the machine-facing view of the table."""
    return tuple(category.id for category in CATEGORIES)


__all__ = ["CATEGORIES", "RESERVED_PANEL_FIELDS", "Category", "Group", "category_ids"]
