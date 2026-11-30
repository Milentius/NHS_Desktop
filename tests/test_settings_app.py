"""Control Panel — the redesigned Settings app: categories, schema coverage, persistence.

The gate list, restated for the panel (and every §11 P6 gate from the old list screen stays):

* the UI still exposes exactly the settings that exist — now *partitioned* into categories, and
  the partition is pinned both ways: every schema field lands in exactly one category, and no
  category invents a field the schema does not carry (§6: one settings system);
* the panel opens on General, categories switch without losing the cursor, and the keys the
  window binds (f6, esc, digits) shadow no §14 desktop chord;
* the pane is a table: columns align at every width the WM can deliver, the grid glyph is a
  style choice that moves no cell, and the narrow pane keeps its State column at the edge (§2);
* the State column reads *origin*: empty for defaults, `*` for a non-default value that is one
  of the setting's included options (a flipped boolean, an enum word, a shipped theme), `-` for
  a user-authored value (typed numbers, paths, colours, or a theme answered from the user's
  themes directory — even one shadowing the default name), with `+` reserved and unused; the
  markers survive reopen and restart without any second store (§3);
* right-click on a `*`/`-` row asks through the house `ConfirmScreen` and resetting restores the
  default through the one apply path — clearing the marker and the saved override; right-click
  on a default, a header, or an unselected theme line is inert, and left-click still edits (§4);
* valid changes apply to the live config *and* persist (a fresh service load sees them: restart);
* invalid values are refused by the schema's own validator, change nothing, and corrupt nothing;
* live application is real where the tag says live (clock/sweep re-arm, theme switch, capability
  override); the theme picker selects *discovered* files and repaints without a restart;
* the editor's and IDE's own appearance sections persist, reach their windows, and never touch
  the desktop theme — the separation the redesign exists to prove;
* the AI category is present, honest, and carries no settings: §11 Phase A's spelling controls
  live in the Editor category now (dictionary checks are not AI), and the AI pane is the declared
  reserve again — pointing at the move rather than going stale (§7: no fake settings);
* nothing here writes JSON by hand — every write goes through `ConfigService.save()` (§6), into a
  throwaway `$HOME` (§9: tests never touch the user's config).
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.app import App
from textual.keys import _character_to_key
from textual.widgets import ListView, OptionList

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps.settings.categories import CATEGORIES
from nhsd.apps.settings.view import (
    LIVE,
    NEW_LAUNCH,
    NEW_WINDOW,
    RESTART,
    SettingsView,
    build_rows,
)
from nhsd.services.config import ConfigService
from nhsd.settings import (
    COLOR_SYSTEM_CHOICES,
    Config,
    SystemSettings,
    ThemeSettings,
    default_config,
)
from nhsd.widgets.dialog import ConfirmScreen, PromptScreen
from nhsd.shell.workspace import WorkspaceScreen
from tests.helpers import wait_until


def isolated_env(root: Path, term: str = "xterm") -> dict[str, str]:
    return {
        "HOME": str(root),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CONFIG_DIRS": str(root / "etc" / "xdg"),
        "TERM": term,
        "COLORTERM": "",
    }


class SchemaDrivenRowsTest(unittest.TestCase):
    """The rows are the schema — adding a knob with a consumer adds a row, automatically (§6)."""

    def test_every_schema_field_has_a_row_and_each_section_a_header(self):
        entries = build_rows(default_config(), theme_names=("nhsd-night",))
        headers = [e.label for e in entries if e.row is None]
        cfg = default_config()
        fields = [
            f"{sf.name}.{f.name}"
            for sf in dataclasses.fields(Config)
            for f in dataclasses.fields(getattr(cfg, sf.name))
        ]
        self.assertEqual(
            sorted(e.row.section + "." + e.row.key for e in entries if e.row), sorted(fields)
        )
        self.assertEqual(
            len(headers), len(dataclasses.fields(Config)), "one group header per section (§6 grouping)"
        )

    def test_categories_partition_the_schema_exactly_once(self):
        """The coverage invariant: one category per setting, no orphans, no doubles.

        This is the seam §7 asks for — a later app adds a config *section* and one `Category`
        line, and this test is what makes "the new settings appear in the panel" a fact rather
        than a hope: an unassigned field fails here, not in a user's hands.
        """
        cfg = default_config()
        fields = {
            f"{sf.name}.{f.name}"
            for sf in dataclasses.fields(Config)
            for f in dataclasses.fields(getattr(cfg, sf.name))
        }
        listed = [ref for c in CATEGORIES for g in c.groups for ref in g.refs]
        self.assertEqual(len(listed), len(set(listed)), "a setting shown twice shows two answers")
        self.assertEqual(set(listed), fields, "the categories and the schema must say the same set")
        # Specially-rendered keys (the theme picker) must be *inside* their category's refs —
        # a render hook is a presentation of a real row, never a second setting.
        rendered = {key for c in CATEGORIES for key in c.renders}
        self.assertTrue(rendered <= set(listed), f"renders name non-rows: {rendered - set(listed)}")

    def test_the_ai_category_holds_no_settings_after_the_spelling_move(self):
        """§7 as it now reads: the AI pane is a declared reserve again — Phase A's spelling pair
        moved to `editor` (dictionary checks are not AI), taking its config section with it. The
        pane says what is not wired and where spelling lives instead; controls that persist
        nothing remain banned, and the schema carries no empty section for the promise."""
        ai = next(c for c in CATEGORIES if c.id == "ai")
        self.assertEqual(ai.groups, (), "the AI tab carries no settings after the move")
        self.assertEqual(ai.renders, ())
        self.assertTrue(ai.placeholder, "the pane must still say what will land there")
        self.assertTrue(
            any("Editor" in line for line in ai.placeholder),
            "and it must point at where the spelling controls went, not go stale",
        )
        self.assertFalse(hasattr(default_config(), "ai"), "no section without its controls")
        # The moved controls exist exactly where the pane's line says they do.
        editor = next(c for c in CATEGORIES if c.id == "editor")
        self.assertEqual(
            tuple(ref for g in editor.groups for ref in g.refs),
            (
                "editor.soft_wrap", "editor.show_line_numbers",
                "editor.foreground", "editor.background",
                "editor.spellcheck", "editor.spellcheck_dictionary",
            ),
            "the Editor category carries the spelling pair, last, nothing else",
        )

    def test_general_is_the_first_category(self):
        """The panel opens on General — the brief, pinned in data as well as on screen."""
        self.assertEqual(CATEGORIES[0].id, "general")

    def test_apply_tags_name_the_real_consumers(self):
        entries = {
            e.row.section + "." + e.row.key: e.row.applies for e in build_rows(default_config()) if e.row
        }
        # The §11 P6 honesty table: live where a consumer re-reads or the shell re-arms...
        self.assertEqual(entries["shell.clock_seconds"], LIVE)
        self.assertEqual(entries["system.sample_seconds"], LIVE)
        self.assertEqual(entries["files.max_entries"], LIVE)
        self.assertEqual(entries["theme.name"], LIVE)
        # ...new-state where an existing object holds the old value...
        self.assertEqual(entries["files.page_rows"], NEW_WINDOW)
        self.assertEqual(entries["launcher.output_lines"], NEW_LAUNCH)
        # ...the Control Panel's editor/IDE faces, read by their windows at construction...
        self.assertEqual(entries["editor.soft_wrap"], NEW_WINDOW)
        self.assertEqual(entries["editor.background"], NEW_WINDOW)
        self.assertEqual(entries["ide.show_file_tree"], NEW_WINDOW)
        self.assertEqual(entries["ide.syntax_highlighting"], NEW_WINDOW)
        # ...§11 Phase A (re-homed): the editor's spelling controls, read live by an open
        # editor's config.changed consumer — LIVE even though their section's face rows above
        # are NEW_WINDOW, because their consumer subscribes (`EditorView._on_config_changed`).
        self.assertEqual(entries["editor.spellcheck"], LIVE)
        self.assertEqual(entries["editor.spellcheck_dictionary"], LIVE)
        # ...and restart where re-wiring would mean a second mechanism (§6: say so).
        self.assertEqual(entries["shell.show_clock"], RESTART)
        self.assertEqual(entries["system.history_samples"], RESTART)
        self.assertEqual(entries["notify.history_limit"], RESTART)

    def test_enum_rows_offer_the_discovered_themes_and_the_capability_choices(self):
        entries = build_rows(default_config(), theme_names=("alpha", "beta"))
        by_key = {f"{e.row.section}.{e.row.key}": e.row for e in entries if e.row}
        self.assertEqual(by_key["theme.name"].options, ("alpha", "beta"))
        self.assertEqual(by_key["theme.color_system"].options, COLOR_SYSTEM_CHOICES)

    def test_the_spelling_dictionary_row_offers_the_discovered_dictionaries(self):
        """§11 Phase A (re-homed): dictionaries are data on disk (the theme-picker rule, applied
        to hunspell), so the row cycles "auto" plus exactly what the caller discovered — never a
        fixed list. It lives in the Editor section now; the projection rule is unchanged."""
        with_dts = build_rows(default_config(), spell_languages=("en_AU", "en_GB"))
        by_key = {f"{e.row.section}.{e.row.key}": e.row for e in with_dts if e.row}
        self.assertEqual(by_key["editor.spellcheck_dictionary"].options, ("auto", "en_AU", "en_GB"))
        # With nothing installed, the row is an ordinary string (validate still clamps shape, §6).
        without = build_rows(default_config())
        by_key = {f"{e.row.section}.{e.row.key}": e.row for e in without if e.row}
        self.assertIsNone(by_key["editor.spellcheck_dictionary"].options)
        # The enable toggle is a bool row — it flips in place, no options needed.
        self.assertIs(by_key["editor.spellcheck"].kind, bool)

    def test_an_unlisted_field_defaults_to_the_conservative_answer(self):
        from nhsd.apps.settings import view as settings_view

        self.assertEqual(settings_view._APPLIES.get(("nope", "nope"), RESTART), RESTART)


class SettingsDesktopTest(unittest.IsolatedAsyncioTestCase):
    """The app through the real desktop: registry, context, dialog, persistence (§3/§6)."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        from tests.helpers import close_nhsd_handlers

        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-settings-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self.env = isolated_env(self.root)
        self.patches = mock.patch.dict(os.environ, self.env, clear=False)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace: WorkspaceScreen = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover
            pass

    async def _open_settings(self) -> SettingsView:
        spec = registry.spec("settings")
        self.assertIsNotNone(spec, "the settings app is a registry member like every other (§3)")
        await self.workspace.context.open_app("settings")
        await self.pilot.pause()
        view = self.workspace.window_manager.record_for_app("settings").content
        self.assertIsInstance(view, SettingsView)
        return view

    def _row(self, view: SettingsView, section: str, key: str):
        for entry in build_rows(view._config, theme_names=view._theme_names()):
            if entry.row and entry.row.section == section and entry.row.key == key:
                return entry.row
        raise AssertionError(f"no row for {section}.{key}")

    async def _type(self, text: str) -> None:
        for char in text:
            await self.pilot.press(_character_to_key(char))

    async def _wait_changes(self, view: SettingsView, count: int) -> bool:
        return await wait_until(lambda: len(view.changes) >= count, self.pilot, timeout=10)

    async def _wait_rejected(self, view: SettingsView, count: int) -> bool:
        return await wait_until(lambda: len(view.rejected) >= count, self.pilot, timeout=10)

    async def _wait_persist(self, view: SettingsView, value: bool) -> bool:
        return await wait_until(lambda: view.last_persist is value, self.pilot, timeout=10)

    def _config_file(self) -> Path:
        return self.root / "config" / "nhsd" / "config.json"

    async def _enter_row(self, view: SettingsView, section: str, key: str) -> int:
        """Park the *real* list cursor on a row of the open category and press enter.

        The route a keyboard user takes: select the category, find the entry, move the cursor,
        `enter`. Asserts the pane actually shows the row — API-only edits would not prove that.
        """
        await view.select_category(section_to_category(section))
        index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.row is not None and e.row.section == section and e.row.key == key
        )
        listing = view.query_one("#settings-list", ListView)
        listing.index = index
        await self.pilot.press("enter")
        await self.pilot.pause()
        return index

    # -- opening and navigation -------------------------------------------------------

    async def test_the_panel_opens_on_general(self) -> None:
        view = await self._open_settings()
        self.assertEqual(view.current_category.id, "general")
        nav = view.query_one("#settings-nav", OptionList)
        self.assertEqual(nav.highlighted, 0)
        kinds = {e.kind for e in view.pane_entries()}
        self.assertIn("row", kinds)
        keys = [e.row.key for e in view.pane_entries() if e.row]
        self.assertIn("show_clock", keys)
        self.assertIn("history_limit", keys)  # §8's gate list: opens on General

    async def test_navigating_a_category_shows_only_its_rows(self) -> None:
        view = await self._open_settings()
        await view.select_category("desktop")
        self.assertEqual(view.current_category.id, "desktop")
        rows = [e.row for e in view.pane_entries() if e.row]
        self.assertTrue(rows)
        # shell + terminal, plus P11's mirrored `launcher.terminal_mode` row the old list showed.
        self.assertEqual({r.section for r in rows}, {"shell", "terminal", "launcher"})
        keys = [r.key for r in rows]
        self.assertIn("workspaces", keys)
        self.assertIn("mode", keys)
        self.assertIn("terminal_mode", keys)
        # and General's rows really left the pane:
        self.assertNotIn("show_clock", keys)

    async def test_a_category_round_trip_restores_the_cursor(self) -> None:
        """Navigation must not cost position: leave a category mid-list and land back in it."""
        view = await self._open_settings()
        await view.select_category("files")
        listing = view.query_one("#settings-list", ListView)
        listing.index = 3  # a mid-pane row
        await view.select_category("search")
        await view.select_category("files")
        self.assertEqual(listing.index, 3)

    async def test_digit_keys_jump_categories_and_f6_moves_focus(self) -> None:
        view = await self._open_settings()
        nav = view.query_one("#settings-nav", OptionList)
        listing = view.query_one("#settings-list", ListView)
        self.assertIs(self.app.focused, listing)  # initial focus is the pane (the old muscle memory)
        await self.pilot.press("4")  # Files
        self.assertEqual(view.current_category.id, "files")
        await self.pilot.press("f6")
        self.assertIs(self.app.focused, nav)
        await self.pilot.press("f6")
        self.assertIs(self.app.focused, listing)
        await self.pilot.press("escape")
        self.assertIs(self.app.focused, nav)

    # -- valid changes through the real pane -------------------------------------------

    async def test_a_valid_numeric_change_applies_lives_and_survives_restart(self) -> None:
        view = await self._open_settings()
        await self._enter_row(view, "files", "max_entries")  # the cursor route, then the prompt
        self.assertIsInstance(self.app.screen, PromptScreen)
        await self._type("1500")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        self.assertEqual(self.workspace.config.files.max_entries, 1500)
        # Only the override is written (§6) — not the whole tree.
        written = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(written, {"files": {"max_entries": 1500}})
        # Restart: a fresh service, as the next boot's `main()` would build it.
        reloaded = ConfigService()
        reloaded.load()
        self.assertEqual(reloaded.config.files.max_entries, 1500)

    async def test_a_boolean_row_toggles_without_a_prompt(self) -> None:
        view = await self._open_settings()
        await self._enter_row(view, "shell", "show_metrics")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        self.assertFalse(self.workspace.config.shell.show_metrics)

    async def test_an_absolute_path_replaces_the_boundary_and_a_relative_one_is_refused(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "files", "root")
        box = self.root / "box"
        box.mkdir()
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type(str(box))
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertEqual(self.workspace.config.files.root, str(box))
        # Now a relative path — §6's rule for every path setting, enforced by the same validator.
        view.edit(row)
        await self.pilot.pause()
        await self._type("relative/nope")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_rejected(view, 1))
        self.assertEqual(self.workspace.config.files.root, str(box))  # unchanged

    # -- invalid values -----------------------------------------------------------------

    async def test_out_of_range_is_refused_and_changes_nothing(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "files", "max_entries")
        before = self.workspace.config.files.max_entries
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("99999999")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_rejected(view, 1))
        self.assertEqual(self.workspace.config.files.max_entries, before)
        self.assertEqual(view.changes, [])
        # Nothing was persisted for a refused edit — and the file is absent, not corrupt (§6).
        self.assertFalse(self._config_file().exists())

    async def test_not_a_number_is_refused(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "system", "sample_seconds")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("banana")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_rejected(view, 1))
        self.assertEqual(self.workspace.config.system.sample_seconds, 3.0)

    async def test_zero_interval_is_refused_by_the_positive_rule(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "shell", "clock_seconds")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("0")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_rejected(view, 1))
        self.assertEqual(self.workspace.config.shell.clock_seconds, 1.0)

    async def test_a_malformed_colour_is_refused_by_the_schema(self) -> None:
        """The new colour rows keep the same contract: shape or refuse, never a half-write."""
        view = await self._open_settings()
        row = self._row(view, "editor", "background")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("hsl(120 100% 50%)")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_rejected(view, 1))
        self.assertEqual(self.workspace.config.editor.background, "")

    # -- live application ------------------------------------------------------------------

    async def test_clock_interval_rearms_live(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "shell", "clock_seconds")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("7")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        # `config.changed` → WorkspaceScreen re-arms the clock timer (§6 consumers subscribe).
        settled = await wait_until(lambda: getattr(self.workspace, "_clock_seconds", None) == 7.0, self.pilot, timeout=10)
        self.assertTrue(settled, "the clock timer did not re-arm")

    async def test_the_theme_picker_lists_installed_themes_and_marks_the_selected_one(self) -> None:
        view = await self._open_settings()
        await view.select_category("appearance")
        names = [e.value for e in view.pane_entries() if e.kind == "theme"]
        for shipped in ("nhsd-night", "nhsd-day", "monokai", "solarized-dark", "solarized-light"):
            self.assertIn(shipped, names, "every installed theme is pickable (§6 themes-as-files)")
        self.assertIn("●", view._theme_text("nhsd-night").plain)
        self.assertNotIn("●", view._theme_text("monokai").plain)

    async def test_picking_a_theme_applies_repaints_and_persists(self) -> None:
        view = await self._open_settings()
        await view.select_category("appearance")
        listing = view.query_one("#settings-list", ListView)
        entries = view.pane_entries()
        index = next(i for i, e in enumerate(entries) if e.kind == "theme" and e.value == "nhsd-day")
        listing.index = index
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertEqual(self.workspace.config.theme.name, "nhsd-day")
        settled = await wait_until(lambda: self.app.theme == "nhsd-day", self.pilot, timeout=10)
        self.assertTrue(settled, f"app theme stayed {self.app.theme!r}")
        self.assertTrue(await self._wait_persist(view, True))
        written = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(written, {"theme": {"name": "nhsd-day"}})
        # The repaint moved the ● without a rebuild: the cursor is still exactly where it was,
        # and the line under it now carries the marker (§14: the marker is a shape, not a hue).
        self.assertEqual(listing.index, index)
        self.assertIn("●", view._theme_text("nhsd-day").plain)
        self.assertNotIn("●", view._theme_text("nhsd-night").plain)

    async def test_the_theme_row_still_cycles_through_the_edit_api(self) -> None:
        """The picker presents the row; the row's old cycling behaviour stays callable (§6)."""
        view = await self._open_settings()
        row = self._row(view, "theme", "name")
        self.assertIn("monokai", row.options)
        view.edit(row)  # cycle from the installed default
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertNotEqual(self.workspace.config.theme.name, "nhsd-night")
        settled = await wait_until(
            lambda: self.app.theme == self.workspace.config.theme.name, self.pilot, timeout=10
        )
        self.assertTrue(settled, "the row API's change must repaint exactly like the picker's")

    async def test_a_user_theme_file_rescans_into_the_picker_when_the_panel_opens(self) -> None:
        """§6's custom-theme foundation, end to end: drop a file, open the panel, pick it."""
        themes = self.root / "config" / "nhsd" / "themes"
        themes.mkdir(parents=True)
        (themes / "green-machine.json").write_text(
            json.dumps({"name": "green-machine", "dark": True,
                        "colors": {"primary": "#00ff00", "background": "#000000",
                                   "foreground": "#00ff00"}}),
            encoding="utf-8",
        )
        view = await self._open_settings()
        await view.select_category("appearance")
        names = [e.value for e in view.pane_entries() if e.kind == "theme"]
        self.assertIn("green-machine", names, "a user theme file is a selectable theme (§6)")
        view.select_theme("green-machine")
        self.assertTrue(await self._wait_changes(view, 1))
        settled = await wait_until(lambda: self.app.theme == "green-machine", self.pilot, timeout=10)
        self.assertTrue(settled, "a user theme must repaint like a built-in — same path, no special case")

    async def test_appearance_names_the_user_themes_directory(self) -> None:
        view = await self._open_settings()
        await view.select_category("appearance")
        infos = " ".join(e.label for e in view.pane_entries() if e.kind == "info")
        self.assertIn("themes", infos, "the panel must tell a user where custom themes belong")

    async def test_capability_override_changes_the_downgrade_live(self) -> None:
        view = await self._open_settings()
        # We booted under TERM=xterm, so the detection is already `standard`; force `truecolor`
        # to prove the override is *consulted*, then the cycle wraps back through the tiers.
        self.assertEqual(self.workspace.theme_service.capability.value, "standard")
        row = self._row(view, "theme", "color_system")
        view.edit(row)  # auto -> none
        self.assertEqual(self.workspace.config.theme.color_system, "none")
        self.assertEqual(self.workspace.theme_service.capability.value, "none")
        view.edit(row)  # none -> standard
        self.assertEqual(self.workspace.theme_service.capability.value, "standard")

    async def test_status_line_shows_the_detected_capability_and_config_path(self) -> None:
        view = await self._open_settings()
        status = view.query_one("#settings-status")
        text = status.render().plain if hasattr(status.render(), "plain") else str(status.render())
        self.assertIn("8-colour", text)  # TERM=xterm
        self.assertIn("nhsd-settings", text)  # the throwaway dir the service points at

    # -- the editor/IDE separation (§4 of the brief) --------------------------------------

    async def test_editor_colours_persist_reach_the_editor_and_never_touch_the_desktop(self) -> None:
        """Green-on-black notes beside an untouched NHS-blue desktop — the redesign's core case.

        The reference rules come from *this desktop's own default editor*: Textual writes the
        widget's DEFAULT_CSS (`color: $foreground`, `background: $surface`) into the rules at
        mount (measured on 8.2.8), so "inherited" is provable only against the same theme's CSS
        answer, never against `None`.
        """
        from textual.color import Color

        view = await self._open_settings()
        # Reference: a default-config editor, then closed so the singleton truly rebuilds.
        await self.workspace.context.open_app("editor")
        await self.pilot.pause()
        base = self.workspace.window_manager.record_for_app("editor").content.query_one(
            "#editor-area"
        ).styles
        base_color, base_background = base.get_rule("color"), base.get_rule("background")
        self.assertTrue(self.workspace.window_manager.close(
            self.workspace.window_manager.record_for_app("editor")
        ))
        await self.pilot.pause()
        row = self._row(view, "editor", "background")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("#272822")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        # Persisted as the editor's own override (§6's override-only file)...
        written = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(written, {"editor": {"background": "#272822"}})
        # ...live in the schema reload path...
        reloaded = ConfigService()
        reloaded.load()
        self.assertEqual(reloaded.config.editor.background, "#272822")
        # ...and the desktop theme is provably *uninvolved*: still the boot theme, still nhsd-night.
        self.assertEqual(self.workspace.config.theme.name, "nhsd-night")
        self.assertEqual(self.app.theme, "nhsd-night")
        # The next editor window ("new window" tag, honoured) reads it; the paint is the text
        # area's rule, not the theme's; the foreground rule stayed exactly the theme's answer.
        await self.workspace.context.open_app("editor")
        await self.pilot.pause()
        styles = self.workspace.window_manager.record_for_app("editor").content.query_one(
            "#editor-area"
        ).styles
        self.assertEqual(styles.get_rule("background"), Color.parse("#272822"))
        self.assertNotEqual(styles.get_rule("background"), base_background)
        self.assertEqual(styles.get_rule("color"), base_color)
        # And the desktop's own surfaces still answer to the theme, not the editor:
        ground = self.workspace.theme_service.get("nhsd-night").colors["background"]
        self.assertEqual(ground, "#121212")

    async def test_editor_face_defaults_reproduce_the_pre_panel_window(self) -> None:
        """The shipped defaults are what the editor hardcoded before this section existed."""
        view = await self._open_settings()
        await self.workspace.context.open_app("editor")
        await self.pilot.pause()
        editor = self.workspace.window_manager.record_for_app("editor").content
        area = editor.query_one("#editor-area")
        self.assertFalse(area.soft_wrap)
        self.assertFalse(area.show_line_numbers)
        self.assertIsNotNone(view)  # (the panel stays open behind it — one app, no replacement)

    # -- the AI category and the moved spelling controls (§11 Phase A, re-homed) -------------

    async def test_the_ai_category_holds_no_settings_but_still_says_something(self) -> None:
        """After the move the AI pane is a declared reserve again — and the guarantees that
        covered it as a placeholder still cover it now: it renders, it explains, and merely
        opening it persists not a byte (§7: honest reserve, nothing fake)."""
        view = await self._open_settings()
        await view.select_category("ai")
        entries = view.pane_entries()
        self.assertTrue(entries, "the AI pane says something, not a void")
        kinds = {e.kind for e in entries}
        self.assertEqual(kinds, {"info"}, "no rows, no controls: the settings moved to Editor")
        self.assertIsNone(view.selected_row(), "there is nothing to select, so none is")
        self.assertFalse(self._config_file().exists())
        self.assertEqual(view.changes, [])
        # The pane points at the moved controls instead of pretending nothing exists there.
        text = "\n".join(e.label for e in entries)
        self.assertIn("Editor", text, "the reserve says where spelling went")

    async def test_the_editor_category_carries_the_moved_spelling_rows(self) -> None:
        """The pair landed in the Editor pane as real, editable rows — the bool first (the same
        ListView/enter route the panel's own tests use), dictionary cycling discovered options."""
        view = await self._open_settings()
        await view.select_category("editor")
        keys = [e.row.key for e in view.pane_entries() if e.row]
        self.assertIn("spellcheck", keys)
        self.assertIn("spellcheck_dictionary", keys)
        # The toggle acts in place through the one apply path (validate → _apply → save → changed).
        await self._enter_row(view, "editor", "spellcheck")
        self.assertTrue(await self._wait_changes(view, 1))
        latest = view.changes[-1]
        self.assertEqual(latest[0], "editor.spellcheck")
        self.assertEqual(latest[1], True, "default was on; one enter flips it off")
        self.assertEqual(latest[2], False)
        self.assertTrue(await self._wait_persist(view, True))
        saved = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(saved["editor"]["spellcheck"], False)
        # And the dictionary row cycles over "auto" plus the box's real dictionaries (§6). The
        # row must come from `_rows_by_key` — the projection the pane itself built, which is the
        # one that received the discovered `spell_languages`; the flat `_row` helper (no options
        # table) is not the screen's answer.
        row = view._rows_by_key()["editor.spellcheck_dictionary"]
        self.assertIsNotNone(row.options, "this box has hunspell dictionaries; the row cycles them")
        self.assertEqual(row.options[0], "auto")
        await self._enter_row(view, "editor", "spellcheck_dictionary")
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertEqual(view.changes[-1][0], "editor.spellcheck_dictionary")
        self.assertEqual(view.changes[-1][2], row.options[1])

    # -- the state column (§3 of the layout pass) --------------------------------------------

    def _marker_in_line(self, view: SettingsView, section: str, key: str) -> str:
        """The State character of one rendered row — the screen's own pixels, not the model."""
        row = self._row(view, section, key)
        line = view._row_text(row).plain.rstrip("│ ")
        return line[-1] if line and line[-1] in "*-+" else ""

    async def test_defaults_show_no_marker_and_edits_show_their_origin(self) -> None:
        view = await self._open_settings()  # fresh $HOME: everything is the default
        self.assertEqual(self._marker_in_line(view, "shell", "show_clock"), "")
        # flip a boolean: an included alternative, not authored content ⇒ '*'
        view.edit(self._row(view, "shell", "show_clock"))
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertEqual(self._marker_in_line(view, "shell", "show_clock"), "*")
        # an enum word (theme.color_system cycles to a shipped tier name) ⇒ '*'
        view.edit(self._row(view, "theme", "color_system"))
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertEqual(self._marker_in_line(view, "theme", "color_system"), "*")
        # a typed number ⇒ '-'
        row = self._row(view, "notify", "history_limit")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("120")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 3))
        self.assertEqual(self._marker_in_line(view, "notify", "history_limit"), "-")

    async def test_theme_indicators_show_builtin_choice_versus_user_file(self) -> None:
        """'*' for a shipped theme, '-' for a file from the user's themes dir — same column."""
        themes = self.root / "config" / "nhsd" / "themes"
        themes.mkdir(parents=True)
        (themes / "green-machine.json").write_text(
            json.dumps({"name": "green-machine", "dark": True,
                        "colors": {"primary": "#00ff00", "background": "#000000",
                                   "foreground": "#00ff00"}}),
            encoding="utf-8",
        )
        view = await self._open_settings()  # the mount-time rescan discovers the user file
        await view.select_category("appearance")
        lines = {e.value: view._theme_text(e.value).plain.rstrip("│ ") for e in view.pane_entries()
                 if e.kind == "theme"}
        self.assertIn("green-machine", lines)
        self.assertFalse(lines["green-machine"].rstrip().endswith(("*", "-")))  # not selected yet
        self.assertFalse(view._theme_text("nhsd-night").plain.rstrip("│ ").rstrip().endswith(("*", "-")))
        # default selected, no marker; a built-in choice: '*'
        view.select_theme("monokai")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(view._theme_text("monokai").plain.rstrip("│ ").endswith("*"))
        self.assertFalse(view._theme_text("nhsd-day").plain.rstrip().endswith("*"))
        # the user file: '-' — the marker reads the file's origin, not the value's shape
        view.select_theme("green-machine")
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertTrue(view._theme_text("green-machine").plain.rstrip("│ ").endswith("-"))
        # the sharpest origin case the brief names: a user file shadowing the DEFAULT name.
        (themes / "nhsd-night.json").write_text(
            json.dumps({"name": "nhsd-night", "dark": True,
                        "colors": {"primary": "#ff00ff"}}),
            encoding="utf-8",
        )
        view._desktop.theme.discover(refresh=True)
        row = self._row(view, "theme", "name")
        self.assertEqual(view._state_of(row), "-")  # selected 'green-machine' is user-made
        view._apply(row, "nhsd-night")
        # the value IS the default now, and the state still says user: origin, not comparison
        self.assertEqual(view._state_of(row), "-")
        view._apply(row, "nhsd-day")
        self.assertEqual(view._state_of(row), "*")  # built-in file, non-default value

    async def test_the_reserved_marker_is_produced_by_nothing(self) -> None:
        """'+' is reserved by the brief: no state under any non-default answer renders it."""
        view = await self._open_settings()
        for section, key, value in (
            ("shell", "show_clock", False), ("shell", "layout", "tiled"),
            ("terminal", "mode", "line"), ("terminal", "min_cols", 120),
            ("theme", "color_system", "truecolor"),
            ("editor", "foreground", "green"), ("editor", "background", "#272822"),
            ("editor", "soft_wrap", True), ("ide", "show_file_tree", False),
            ("files", "root", str(self.root)), ("search", "roots", str(self.root)),
            ("system", "sample_seconds", 1.5), ("launcher", "output_lines", 4000),
            ("notify", "history_limit", 1),
        ):
            row = self._row(view, section, key)
            state = self._forced_state(view, row, value)
            self.assertIn(state, ("", "*", "-"), f"{section}.{key} = {value!r} → {state!r}")

    def _forced_state(self, view: SettingsView, row, value) -> str:
        """Ask the classifier with one candidate applied, then restore it untouched."""
        section = getattr(view._config, row.section)
        old = getattr(section, row.key)
        setattr(section, row.key, value)
        try:
            return view._state_of(row)
        finally:
            setattr(section, row.key, old)

    async def test_indicators_survive_reopen_and_restart(self) -> None:
        """§3's persistence, both doors: closing/reopening the panel is the same live config;
        the fresh service load is the next boot's. Neither keeps its own marker store."""
        view = await self._open_settings()
        await view.select_category("files")
        view.edit(self._row(view, "files", "max_entries"))
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("1500")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        view.edit(self._row(view, "shell", "show_metrics"))  # a '*' row too
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertTrue(await self._wait_persist(view, True))
        # close the window and reopen: a brand-new view over the same live config
        self.assertTrue(self.workspace.window_manager.close(
            self.workspace.window_manager.record_for_app("settings")
        ))
        await self.pilot.pause()
        view2 = await self._open_settings()
        await view2.select_category("files")
        self.assertEqual(self._marker_in_line(view2, "files", "max_entries"), "-")
        self.assertEqual(self._marker_in_line(view2, "shell", "show_metrics"), "*")
        # restart: the next boot loads what the file says and re-derives the same markers
        reloaded = ConfigService()
        reloaded.load()
        rows = {
            f"{e.row.section}.{e.row.key}": e.row
            for e in build_rows(reloaded.config, theme_names=("nhsd-night",))
            if e.row
        }

        class Stub:
            config = reloaded.config
            theme = None
            notify = None
            config_service = None

        view3 = SettingsView(Stub())
        self.assertEqual(view3._state_of(rows["files.max_entries"]), "-")
        self.assertEqual(view3._state_of(rows["shell.show_metrics"]), "*")
        self.assertEqual(view3._state_of(rows["files.max_read_bytes"]), "")

    # -- right-click reset (§4) ----------------------------------------------------------------

    async def _right_click_row(self, view: SettingsView, section: str, key: str) -> None:
        await view.select_category(section_to_category(section))
        await self.pilot.pause()  # let the rebuilt pane lay out — regions are stale until then
        listing = view.query_one("#settings-list", ListView)
        index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.row is not None and e.row.section == section and e.row.key == key
        )
        # Reach a row below the fold the way a user does: the cursor move scrolls it into view
        # (`watch_index` -> `scroll_to_widget`), and one settle lets the layout land. Two-cell
        # headings push the last category rows past the viewport, exactly as any list would.
        listing.index = index
        await self.pilot.pause()
        await self.pilot.click(listing.children[index], offset=(2, 0), button=3)
        await self.pilot.pause()
        await self.pilot.pause()

    async def test_right_click_on_a_default_row_is_inert(self) -> None:
        view = await self._open_settings()
        await self._right_click_row(view, "shell", "show_clock")  # default: nothing to reset
        self.assertNotIsInstance(self.app.screen, ConfirmScreen)
        self.assertNotIsInstance(self.app.screen, PromptScreen)  # and never the edit prompt
        self.assertEqual(view.changes, [])
        self.assertTrue(self.workspace.config.shell.show_clock)

    async def test_right_click_asks_without_editing_and_cancel_changes_nothing(self) -> None:
        view = await self._open_settings()
        view.edit(self._row(view, "notify", "history_limit"))  # '-' first: a typed number
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("120")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        changes_before = len(view.changes)
        await self._right_click_row(view, "notify", "history_limit")
        # the confirm popup appears — and NOT the edit prompt: the buttons are answered apart
        self.assertIsInstance(self.app.screen, ConfirmScreen)
        self.assertEqual(changes_before, len(view.changes))
        await self.pilot.press("n")  # cancel through the dialog's own key
        await self.pilot.pause()
        self.assertNotIsInstance(self.app.screen, ConfirmScreen)
        self.assertEqual(self.workspace.config.notify.history_limit, 120)
        self.assertEqual(len(view.changes), changes_before)
        self.assertEqual(self._marker_in_line(view, "notify", "history_limit"), "-")

    async def test_confirming_reset_restores_default_clears_marker_and_persists(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "files", "max_entries")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("1500")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        # touch a second setting in the same category: a reset must not sweep it along (§4)
        view.edit(self._row(view, "files", "scan_batch"))
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("2000")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertEqual(self._marker_in_line(view, "files", "max_entries"), "-")
        await view.select_category("files")
        await self._right_click_row(view, "files", "max_entries")
        self.assertIsInstance(self.app.screen, ConfirmScreen)
        await self.pilot.press("y")
        self.assertTrue(await self._wait_changes(view, 3))
        self.assertTrue(await self._wait_persist(view, True))
        self.assertEqual(self.workspace.config.files.max_entries, 2000)  # the schema default
        self.assertEqual(self.workspace.config.files.scan_batch, 2000)  # the other edit survives
        self.assertEqual(self._marker_in_line(view, "files", "max_entries"), "")
        self.assertEqual(self._marker_in_line(view, "files", "scan_batch"), "-")
        written = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(written, {"files": {"scan_batch": 2000}})  # reset key left the file too
        reloaded = ConfigService()
        reloaded.load()
        self.assertEqual(reloaded.config.files.max_entries, 2000)  # the next boot agrees

    async def test_right_click_on_theme_lines_resets_only_the_selected_one(self) -> None:
        view = await self._open_settings()
        await view.select_category("appearance")
        await self.pilot.pause()  # the picker must be laid out before its rows have regions
        row = self._row(view, "theme", "name")
        view.select_theme("monokai")
        self.assertTrue(await self._wait_changes(view, 1))
        # the selected line answers:
        listing = view.query_one("#settings-list", ListView)
        monokai_index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.kind == "theme" and e.value == "monokai"
        )
        listing.index = monokai_index  # scroll the line into view before its click (heading rows
        await self.pilot.pause()        # make the appearance pane taller than the fold)
        await self.pilot.click(listing.children[monokai_index], offset=(2, 0), button=3)
        await self.pilot.pause()
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, ConfirmScreen)
        await self.pilot.press("enter")  # the dialog's affirmative is also enter (P4 family)
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertEqual(self.workspace.config.theme.name, "nhsd-night")
        settled = await wait_until(
            lambda: self.app.theme == "nhsd-night", self.pilot, timeout=10
        )
        self.assertTrue(settled, "a theme reset rides the same live repaint path as a pick")
        # an unselected line is inert (§4's second rule): monokai is default again, nothing marks it
        await self.pilot.click(listing.children[monokai_index], offset=(2, 0), button=3)
        await self.pilot.pause()
        self.assertNotIsInstance(self.app.screen, ConfirmScreen)
        self.assertEqual(len(view.changes), 2)

    async def test_left_click_still_edits_after_the_button_split(self) -> None:
        """SettingRow answers buttons apart, without touching the framework's left path."""
        view = await self._open_settings()
        await view.select_category("files")
        await self.pilot.pause()  # laid-out rows before a click can land on one
        listing = view.query_one("#settings-list", ListView)
        index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.row is not None and e.row.key == "max_entries"
        )
        listing.index = index  # scroll the row into view first (two-cell headings raise the fold)
        await self.pilot.pause()
        await self.pilot.click(listing.children[index], offset=(2, 0))  # button 1
        await self.pilot.pause()
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, PromptScreen)
        self.assertEqual(listing.index, index)  # and the cursor moved, as the list always did

    # -- malformed configuration safety -----------------------------------------------------

    async def test_a_broken_config_file_reopens_as_defaults_and_the_app_writes_valid_json(self) -> None:
        config_dir = self.root / "config" / "nhsd"
        config_dir.mkdir(parents=True)
        (config_dir / "config.json").write_text("{ oops, not json", encoding="utf-8")
        # The running desktop booted before the file existed; simulate the *next* boot reading it.
        service = ConfigService()
        loaded = service.load()
        self.assertTrue(service.warnings)  # §6: a visible warning, defaults, no crash
        self.assertEqual(loaded.files.max_entries, 2000)
        # A settings edit on top of that file lands as clean, valid JSON (§6 round trip).
        view = await self._open_settings()
        row = self._row(view, "notify", "history_limit")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("42")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        written = json.loads((config_dir / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(written, {"notify": {"history_limit": 42}})

    # -- navigation through the real list ---------------------------------------------------

    async def test_cursor_and_enter_reach_a_row_through_the_list_view(self) -> None:
        view = await self._open_settings()
        listing = view.query_one("#settings-list")
        # General is open; find show_clock's entry in the pane, park the cursor, press enter —
        # the same route a keyboard user takes (P5's ListView/ListItem rules apply: headers skipped).
        index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.row is not None and e.row.key == "show_clock"
        )
        listing.index = index
        self.assertIsNotNone(view.selected_row())
        self.assertEqual(view.selected_row().key, "show_clock")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertFalse(self.workspace.config.shell.show_clock)


def section_to_category(section: str) -> str:
    """Where a schema section lives, read from the table itself — not a second map (§6)."""
    for category in CATEGORIES:
        for group in category.groups:
            if any(ref.startswith(section + ".") for ref in group.refs):
                return category.id
    raise AssertionError(f"no category shows the {section} section (coverage test must already fail)")


class GridTableTest(unittest.TestCase):
    """The table (§2 of the layout pass): aligned columns, modular grid, narrow degradation.

    Rendered through the view's own helpers with the pane width forced — the arithmetic is the
    product, and no live window is needed to prove a column starts where it starts.
    """

    class Stub:
        def __init__(self, config: Config) -> None:
            self.config = config
            self.theme = None
            self.notify = None
            self.config_service = None

    def view(self, width: int, category: str = "system") -> SettingsView:
        cfg = Config(system=SystemSettings(sample_seconds=7.5))
        view = SettingsView(self.Stub(cfg))
        view._category_index = next(
            i for i, candidate in enumerate(CATEGORIES) if candidate.id == category
        )
        view._build_entries()
        view._pane_width = lambda: width  # the real method reads the mounted list's region
        view._compute_grid()
        return view

    def _lines(self, view: SettingsView):
        out = [view._head_text()]
        for entry in view.pane_entries():
            if entry.kind == "row" and entry.row is not None:
                out.append(view._row_text(entry.row))
            elif entry.kind == "theme":
                out.append(view._theme_text(entry.value))
        return out

    def test_columns_align_at_every_measured_column_count(self) -> None:
        for width in (62, 48, 44, 36, 24, 21):  # default window, floors, and below
            view = self.view(width)
            lines = self._lines(view)
            self.assertTrue(lines)
            lengths = {line.cell_len for line in lines}
            self.assertEqual(len(lengths), 1, f"rows disagree on width {width}: {lengths}")
            self.assertLessEqual(
                lengths.pop(), width, f"the table overflowed a {width}-cell pane (wrap risk)"
            )
            seps = {line.plain.count("│") for line in lines}
            self.assertEqual(len(seps), 1, f"grid lines disagree at width {width}: {seps}")

    def test_hiding_the_grid_moves_no_column(self) -> None:
        """§2's modularity demand: `GRID_SEP = " "` is the whole borderless-style change."""
        from nhsd.apps.settings import view as settings_view

        view = self.view(48)
        with_grid = [line.plain for line in self._lines(view)]
        with mock.patch.object(settings_view, "GRID_SEP", " "):
            view._compute_grid()
            borderless = [line.plain for line in self._lines(view)]
        self.assertEqual(len(with_grid), len(borderless))
        for bordered, bare in zip(with_grid, borderless):
            self.assertEqual(bordered.replace("│", " "), bare)

    def test_long_values_truncate_and_names_stay_whole(self) -> None:
        view = self.view(62, category="files")
        row = next(e.row for e in view.pane_entries() if e.row and e.row.key == "root")
        view._config.files.root = "/very/long/path/beyond/the/column/" + "x" * 40
        view._compute_grid()
        line = view._row_text(row)
        self.assertLessEqual(line.cell_len, 62)
        self.assertIn("root", line.plain)  # names own their column; values yield to the cell

    def test_the_state_column_reaches_the_edge_when_narrow(self) -> None:
        view = self.view(21)
        self.assertTrue(view._grid["narrow"], "the pane must drop the glyphs, not the columns")
        line = view._row_text(
            next(e.row for e in view.pane_entries() if e.row and e.row.key == "sample_seconds")
        )
        self.assertLessEqual(line.cell_len, 21)
        self.assertEqual(line.plain.rstrip()[-1], "-")  # the marker is the last cell it owns

    def test_every_category_plans_and_paints_at_the_floor_width(self) -> None:
        """One gate for all nine panes: no exceptions, uniform widths, nothing overflowing."""
        for category in CATEGORIES:
            view = self.view(30, category=category.id)
            lines = self._lines(view)
            self.assertTrue(lines, category.id)
            lengths = {line.cell_len for line in lines}
            self.assertEqual(len(lengths), 1, f"{category.id}: ragged rows {lengths}")
            self.assertLessEqual(lengths.pop(), 30, category.id)


class SectionHeadingUnitTest(unittest.TestCase):
    """The heading treatment: rule above, underlined name below — understated, consistent.

    Pure rendering probes — the shape, style and span of each group heading, across every
    category and at the narrow widths where the whole table shrinks.
    """

    class Stub:
        def __init__(self, config: Config) -> None:
            self.config = config
            self.theme = None
            self.notify = None
            self.config_service = None

    def view(self, category: str, width: int = 60) -> SettingsView:
        view = SettingsView(self.Stub(default_config()))
        view._category_index = next(
            i for i, candidate in enumerate(CATEGORIES) if candidate.id == category
        )
        view._build_entries()
        view._pane_width = lambda: width
        view._compute_grid()
        return view

    def test_every_heading_is_a_rule_line_over_an_underlined_name(self) -> None:
        for category in CATEGORIES:
            view = self.view(category.id)
            for entry in view.pane_entries():
                if entry.kind != "header":
                    continue
                text = view._section_head_text(entry.label)
                lines = text.plain.splitlines()
                self.assertEqual(len(lines), 2, f"{category.id}/{entry.label}: rule + heading")
                rule, heading = lines
                self.assertTrue(rule and set(rule) == {"─"}, f"{category.id}: rule not a line")
                self.assertEqual(entry.label, heading, f"{category.id}: heading text moved")

    def test_the_rule_spans_the_table_and_the_heading_is_bold_underline(self) -> None:
        view = self.view("general")
        entry = next(e for e in view.pane_entries() if e.kind == "header")
        text = view._section_head_text(entry.label)
        rule = text.plain.splitlines()[0]
        self.assertEqual(len(rule), view._grid["total"], "the rule spans exactly the table")
        # the rule carries only the dim style (subtle); the heading only bold underline.
        rule_style = next(str(s.style) for s in text.spans if s.start == 0)
        heading_style = next(str(s.style) for s in text.spans if s.start > 0)
        self.assertEqual(rule_style, "dim")
        self.assertEqual(heading_style, "bold underline")

    def test_headings_stay_within_a_narrow_pane(self) -> None:
        from rich.cells import cell_len as _cell_len

        for width in (24, 21, 18):
            view = self.view("files", width=width)  # two groups -> two headings
            heads = [e for e in view.pane_entries() if e.kind == "header"]
            self.assertTrue(heads)
            for entry in heads:
                text = view._section_head_text(entry.label)
                rule = text.plain.splitlines()[0]
                self.assertLessEqual(_cell_len(rule), width, f"rule overflowed width {width}")
                self.assertEqual(_cell_len(rule), view._grid["total"])

    def test_the_heading_outranks_a_setting_key_without_colour(self) -> None:
        """Underline is the one distinction the keys do not carry; neither uses a colour."""
        view = self.view("general")
        head = next(e for e in view.pane_entries() if e.kind == "header")
        heading = view._section_head_text(head.label)
        row = next(e.row for e in view.pane_entries() if e.row and e.row.key == "show_clock")
        key_line = view._row_text(row)
        self.assertTrue(any("underline" in str(s.style) for s in heading.spans))
        self.assertFalse(any("underline" in str(s.style) for s in key_line.spans))
        for span in list(heading.spans) + list(key_line.spans):
            style = str(span.style).lower()
            self.assertNotIn("red", style)
            self.assertNotIn("green", style)
            self.assertNotIn("blue", style)

    def test_first_heading_follows_the_column_header_directly(self) -> None:
        """No blank band between the table head and the first section: the rule is the seam."""
        view = self.view("general")
        kinds = [e.kind for e in view.pane_entries()]
        self.assertEqual(kinds[0], "grid-head")
        self.assertEqual(kinds[1], "header")

    def test_the_ai_placeholder_has_no_headings(self) -> None:
        """The category with no groups renders no rule/heading — the placeholder stays prose."""
        view = self.view("ai")
        self.assertEqual([e.kind for e in view.pane_entries() if e.kind == "header"], [])


class ThemeOriginUnitTest(unittest.TestCase):
    """The `-` half of the state table, unit-proved against real service paths (§3)."""

    def setUp(self) -> None:
        from nhsd.services.theme import ThemeService, builtin_themes_dir

        self._tmp = tempfile.mkdtemp(prefix="nhsd-origin-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.user_dir = Path(self._tmp) / "themes"
        self.user_dir.mkdir()
        self.service = ThemeService(theme_dirs=[builtin_themes_dir(), self.user_dir])

    class Stub:
        def __init__(self, config, theme) -> None:
            self.config = config
            self.theme = theme
            self.notify = None
            self.config_service = None

    def view_with(self, name: str) -> SettingsView:
        cfg = Config(theme=ThemeSettings(name=name))
        return SettingsView(self.Stub(cfg, self.service))

    def row_of(self, view: SettingsView):
        return next(e.row for e in build_rows(view._config) if e.row and e.row.key == "name")

    def test_builtin_theme_non_default_reads_star(self) -> None:
        view = self.view_with("monokai")
        self.assertEqual(view._state_of(self.row_of(view)), "*")

    def test_user_theme_reads_dash_and_shadowing_the_default_still_reads_dash(self) -> None:
        (self.user_dir / "mine.json").write_text(
            json.dumps({"name": "mine", "colors": {"primary": "#010101"}}), encoding="utf-8"
        )
        (self.user_dir / "nhsd-night.json").write_text(
            json.dumps({"name": "nhsd-night", "colors": {"primary": "#020202"}}), encoding="utf-8"
        )
        mine = self.view_with("mine")
        self.assertEqual(mine._state_of(self.row_of(mine)), "-")
        # the sharpest case: the configured name IS the default word, but a USER file answers it
        shadow = self.view_with("nhsd-night")
        self.assertEqual(shadow._state_of(self.row_of(shadow)), "-")

    def test_default_unshadowed_theme_reads_empty(self) -> None:
        view = self.view_with("nhsd-night")
        self.assertEqual(view._state_of(self.row_of(view)), "")


class PaneResilienceTest(unittest.IsolatedAsyncioTestCase):
    """The panel mounted bare, at the sizes a terminal actually arrives with (§7, §8).

    Not hardcoded comfort: the window manager can deliver any area down to its own clamp, and a
    `SettingsView` straight onto a screen is exactly what an SSH box at 80×24 (or a dragged
    window) shows. Nothing may raise, the structure must survive, and editing must still reach
    the schema — even when there is no room to make it pretty.
    """

    class Stub:
        def __init__(self) -> None:
            self.config = default_config()
            self.theme = None
            self.notify = None
            self.config_service = None

    async def _mount_at(self, size: tuple[int, int]) -> tuple[App, SettingsView]:
        stub = self.Stub()

        class Harness(App[None]):
            ENABLE_COMMAND_PALETTE = False

            async def on_mount(self) -> None:
                await self.screen.mount(SettingsView(stub))

        app = Harness()
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            view = app.query_one(SettingsView)
            self.assertEqual(view.current_category.id, "general")
            self.assertTrue(view.query_one("#settings-nav", OptionList).options)
            for category_id in ("general", "appearance", "editor", "ai"):
                await view.select_category(category_id)
                kinds = {e.kind for e in view.pane_entries()}
                # Current reality after the spelling move: the three row-carrying categories must
                # show a real control even at the 46×13 floor, and the reserved AI pane must
                # still render its declared lines without raising — the empty pane is a state to
                # prove safe at every width, not one to skip (its rows left; its checks stay).
                if category_id == "ai":
                    self.assertEqual(kinds, {"info"}, "the reserve carries no controls and no columns")
                else:
                    self.assertTrue(kinds & {"row", "theme"}, f"{category_id} must show real rows")
            # Editing still works at this size — the prompt is a modal, never width-bound.
            row = view._rows_by_key()["notify.history_limit"]
            view.edit(row)
            await pilot.pause()
            self.assertIsInstance(app.screen, PromptScreen)
            app.pop_screen()  # leave no modal open across the run_test boundary
            await pilot.pause()
            return app, view

    async def test_the_panel_survives_the_supported_floor(self) -> None:
        await self._mount_at((80, 24))

    async def test_the_panel_survives_a_narrow_window(self) -> None:
        await self._mount_at((46, 13))


class BuiltinThemeFilesTest(unittest.TestCase):
    """The shipped theme set the picker depends on (§6: themes are files)."""

    def test_the_new_builtin_themes_are_valid_files(self) -> None:
        from nhsd.services.theme import ThemeService, builtin_themes_dir

        service = ThemeService(theme_dirs=[builtin_themes_dir()])
        definitions = service.discover()
        self.assertEqual(service.warnings, [], "a shipped file must never warn")
        for name in ("nhsd-night", "nhsd-day", "monokai", "solarized-dark", "solarized-light"):
            self.assertIn(name, definitions, f"{name} must ship as a discovered theme file")
        self.assertTrue(definitions["monokai"].dark)
        self.assertFalse(definitions["solarized-light"].dark)
        # Every built-in must build for *every* tier, ANSI included — the picker swatches the
        # same path the desktop paints with, so a tier that cannot build is a broken picker line.
        from nhsd.services.theme import Capability

        for definition in definitions.values():
            for capability in Capability:
                theme = definition.theme_for(capability)
                self.assertEqual(theme.name, definition.name)


class FloorSizeDesktopTest(unittest.IsolatedAsyncioTestCase):
    """The panel inside the smallest *supported desktop*: 80×24, window clamped by the WM (§7).

    Not a screenshot test — a behaviour test at the floor: the window opens, the rail lists
    every category inside whatever height the desk gives, rows stay editable, and the change
    still persists. If this breaks, SSH users on an SBC are locked out of their settings.
    """

    size = (80, 24)

    async def asyncSetUp(self) -> None:
        from tests.helpers import close_nhsd_handlers

        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-settings-floor-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self.patches = mock.patch.dict(os.environ, isolated_env(self.root), clear=False)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace: WorkspaceScreen = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover
            pass

    async def test_the_panel_is_fully_usable_at_80x24(self) -> None:
        await self.workspace.context.open_app("settings")
        await self.pilot.pause()
        view = self.workspace.window_manager.record_for_app("settings").content
        self.assertIsInstance(view, SettingsView)
        record = self.workspace.window_manager.record_for_app("settings")
        # The WM clamped the spec size into the desktop area; the window is still visible whole.
        self.assertGreaterEqual(record.cols, 40)
        self.assertGreaterEqual(record.rows, 12)
        # Every category opens and paints at least one real entry at this size.
        for category in CATEGORIES:
            await view.select_category(category.id)
            self.assertTrue(
                view.pane_entries(), f"category {category.id} painted nothing at the floor size"
            )
        # And the keyboard path still edits + persists: back to General, toggle, save.
        await view.select_category("general")
        listing = view.query_one("#settings-list", ListView)
        index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.row is not None and e.row.key == "show_hostname"
        )
        listing.index = index
        await self.pilot.press("enter")
        settled = await wait_until(lambda: len(view.changes) >= 1, self.pilot, timeout=10)
        self.assertTrue(settled, "enter on a bool row did not apply at the floor size")
        self.assertFalse(self.workspace.config.shell.show_hostname)
        persisted = await wait_until(lambda: view.last_persist is True, self.pilot, timeout=10)
        self.assertTrue(persisted, "the override did not persist at the floor size")
        written = json.loads((self.root / "config" / "nhsd" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(written, {"shell": {"show_hostname": False}})


if __name__ == "__main__":
    unittest.main()
