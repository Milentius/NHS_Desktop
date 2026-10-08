"""§11 P6 — the Settings app: schema-driven rows, validation, persistence, honest live tags.

The gate list:

* the UI exposes the settings that actually exist — one row per schema field, grouped (§6);
* valid changes apply to the live config *and* persist (a fresh service load sees them: restart);
* invalid values are refused by the schema's own validator, change nothing, and corrupt nothing;
* live application is real where the tag says live (clock/sweep re-arm, theme switch, capability
  override), and the restart/new tags are asserted to exist rather than promised;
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

from textual.keys import _character_to_key

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps.settings.view import (
    LIVE,
    NEW_LAUNCH,
    NEW_WINDOW,
    RESTART,
    SettingsView,
    build_rows,
)
from nhsd.services.config import ConfigService
from nhsd.settings import COLOR_SYSTEM_CHOICES, Config, default_config
from nhsd.widgets.dialog import PromptScreen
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
        # ...and restart where re-wiring would mean a second mechanism (§6: say so).
        self.assertEqual(entries["shell.show_clock"], RESTART)
        self.assertEqual(entries["system.history_samples"], RESTART)
        self.assertEqual(entries["notify.history_limit"], RESTART)

    def test_enum_rows_offer_the_discovered_themes_and_the_capability_choices(self):
        entries = build_rows(default_config(), theme_names=("alpha", "beta"))
        by_key = {f"{e.row.section}.{e.row.key}": e.row for e in entries if e.row}
        self.assertEqual(by_key["theme.name"].options, ("alpha", "beta"))
        self.assertEqual(by_key["theme.color_system"].options, COLOR_SYSTEM_CHOICES)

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

    # -- valid changes ------------------------------------------------------------

    async def test_a_valid_numeric_change_applies_lives_and_survives_restart(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "files", "max_entries")
        view.edit(row)  # int row → the prompt dialog
        # `PromptScreen.on_mount` focuses the Input via `call_later` — let it land before typing
        # (the §0 P4 addendum's focus lesson; keys typed into an unfocused dialog go to the list).
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, PromptScreen)
        await self._type("1500")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        self.assertEqual(self.workspace.config.files.max_entries, 1500)
        # Only the override is written (§6) — not the whole tree.
        written = json.loads((self.root / "config" / "nhsd" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(written, {"files": {"max_entries": 1500}})
        # Restart: a fresh service, as the next boot's `main()` would build it.
        reloaded = ConfigService()
        reloaded.load()
        self.assertEqual(reloaded.config.files.max_entries, 1500)

    async def test_a_boolean_row_toggles_without_a_prompt(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "shell", "show_metrics")
        view.edit(row)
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

    # -- invalid values ------------------------------------------------------------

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
        self.assertFalse((self.root / "config" / "nhsd" / "config.json").exists())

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

    # -- live application ------------------------------------------------------------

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

    async def test_theme_row_cycles_and_repaints_live(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "theme", "name")
        self.assertIn("nhsd-day", row.options)
        view.edit(row)  # cycle: nhsd-night -> nhsd-day
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertEqual(self.workspace.config.theme.name, "nhsd-day")
        settled = await wait_until(lambda: self.app.theme == "nhsd-day", self.pilot, timeout=10)
        self.assertTrue(settled, f"app theme stayed {self.app.theme!r}")
        self.assertTrue(await self._wait_persist(view, True))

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

    # -- malformed configuration safety ---------------------------------------------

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

    # -- navigation through the real list ---------------------------------------------

    async def test_cursor_and_enter_reach_a_row_through_the_list_view(self) -> None:
        view = await self._open_settings()
        listing = view.query_one("#settings-list")
        # Find the row for shell.show_clock, park the cursor on it, and press enter — the same
        # route a keyboard user takes (P5's ListView/ListItem rules apply: headers are skipped).
        entries = build_rows(view._config, theme_names=view._theme_names())
        index = next(
            i for i, e in enumerate(entries) if e.row and e.row.section == "shell" and e.row.key == "show_clock"
        )
        listing.index = index
        self.assertIsNotNone(view.selected_row())
        self.assertEqual(view.selected_row().key, "show_clock")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertFalse(self.workspace.config.shell.show_clock)


if __name__ == "__main__":
    unittest.main()
