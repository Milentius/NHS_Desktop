"""§11 P6 — themes as files, capability downgrade, and live application.

The gate this answers, item by item: themes load from JSON files (§6), malformed files fall back
without taking down the desktop, user themes take precedence, semantic roles drive every colour,
the downgrade to the 8-colour presentation is explicit, both `TERM=xterm` and `TERM=xterm-256color`
get a correct-looking theme, and a settings change switches themes without a restart.

No test here touches the real `~/.config`: theme directories are constructor arguments and the
service's user dir is resolved from the §6 XDG variables, which `XDGTestCase` points at a tmpfs.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nhsd.services.theme import (
    ANSI_FALLBACK,
    DEFAULT_THEME_NAME,
    Capability,
    ThemeService,
    builtin_themes_dir,
    detect_capability,
    normalise_ansi,
    user_themes_dir,
)
from nhsd.settings import Config, ThemeSettings, validate
from tests.helpers import XDGTestCase


class CapabilityTest(unittest.TestCase):
    """§7: the detection reads TERM *and* COLORTERM — and never trusts the name alone."""

    def test_xterm_is_standard(self):
        self.assertIs(detect_capability({"TERM": "xterm"}), Capability.STANDARD)

    def test_xterm_256color_is_eight_bit(self):
        self.assertIs(detect_capability({"TERM": "xterm-256color"}), Capability.EIGHT_BIT)

    def test_colorterm_truecolor_wins_over_term(self):
        self.assertIs(
            detect_capability({"TERM": "xterm-256color", "COLORTERM": "truecolor"}),
            Capability.TRUECOLOR,
        )

    def test_missing_term_degrades_to_the_safe_floor(self):
        self.assertIs(detect_capability({}), Capability.STANDARD)

    def test_dumb_term_degrades_to_the_safe_floor(self):
        self.assertIs(detect_capability({"TERM": "dumb"}), Capability.STANDARD)

    def test_only_ansi_below_256(self):
        self.assertTrue(Capability.STANDARD.wants_ansi)
        self.assertTrue(Capability.NONE.wants_ansi)
        self.assertFalse(Capability.EIGHT_BIT.wants_ansi)
        self.assertFalse(Capability.TRUECOLOR.wants_ansi)

    def test_capability_order(self):
        self.assertTrue(Capability.STANDARD < Capability.EIGHT_BIT < Capability.TRUECOLOR)

    def test_forced_tier_overrides_detection(self):
        service = ThemeService(
            ThemeSettings(color_system="standard"), env={"TERM": "xterm-256color"}
        )
        self.assertIs(service.capability, Capability.STANDARD)
        auto = ThemeService(ThemeSettings(), env={"TERM": "xterm-256color"})
        self.assertIs(auto.capability, Capability.EIGHT_BIT)


class AnsiNameTest(unittest.TestCase):
    def test_bare_and_prefixed_names_agree(self):
        self.assertEqual(normalise_ansi("blue"), "ansi_blue")
        self.assertEqual(normalise_ansi("ANSI_BRIGHT_CYAN"), "ansi_bright_cyan")
        self.assertEqual(normalise_ansi("default"), "ansi_default")

    def test_non_ansi_names_are_refused_not_guessed(self):
        self.assertIsNone(normalise_ansi("chartreuse"))
        self.assertIsNone(normalise_ansi("#ff0000"))


class DiscoveryTest(XDGTestCase):
    """§6: built-ins ship as files in the package; user themes live under the config dir."""

    def service(self, extra_dirs=None, **settings_kw):
        dirs = list(extra_dirs) if extra_dirs is not None else [builtin_themes_dir()]
        service = ThemeService(ThemeSettings(**settings_kw), theme_dirs=dirs)
        return service

    def test_builtin_themes_are_files_found_by_the_service(self):
        service = self.service()
        names = service.names()
        self.assertIn("nhsd-night", names)
        self.assertIn("nhsd-day", names)
        # §6: "themes as files", not Python objects — the built-ins are JSON on disk.
        for file in builtin_themes_dir().glob("*.json"):
            self.assertIn(file.stem, names)

    def test_user_themes_dir_is_under_the_xdg_config_root(self):
        self.assertEqual(user_themes_dir(), Path(os.environ["XDG_CONFIG_HOME"]) / "nhsd" / "themes")

    def test_malformed_json_is_skipped_with_a_warning_not_a_crash(self):
        themes = Path(self.env_root) / "badthemes"
        themes.mkdir()
        (themes / "broken.json").write_text("{ not json ", encoding="utf-8")
        service = self.service(extra_dirs=[builtin_themes_dir(), themes])
        names = service.names()
        self.assertNotIn("broken", names)
        self.assertIn(DEFAULT_THEME_NAME, names)  # the desktop still has a theme
        self.assertTrue(any("broken.json" in warning for warning in service.warnings))

    def test_user_theme_takes_precedence_over_the_builtin_of_the_same_name(self):
        user = Path(self.env_root) / "userthemes"
        user.mkdir()
        (user / "nhsd-night.json").write_text(
            json.dumps({"name": "nhsd-night", "colors": {"primary": "#123456"}}), encoding="utf-8"
        )
        service = self.service(extra_dirs=[builtin_themes_dir(), user])
        definition = service.get("nhsd-night")
        self.assertEqual(definition.colors.get("primary"), "#123456")
        self.assertEqual(definition.path.parent, user)

    def test_theme_without_a_primary_is_invalid_and_skipped(self):
        user = Path(self.env_root) / "emptythemes"
        user.mkdir()
        (user / "nothing.json").write_text(json.dumps({"name": "nothing"}), encoding="utf-8")
        service = self.service(extra_dirs=[builtin_themes_dir(), user])
        self.assertNotIn("nothing", service.names())

    def test_unparseable_colour_is_invalid_and_skipped(self):
        user = Path(self.env_root) / "hooray"
        user.mkdir()
        (user / "bad-color.json").write_text(
            json.dumps({"name": "bad-color", "colors": {"primary": "magenta-ish"}}), encoding="utf-8"
        )
        service = self.service(extra_dirs=[builtin_themes_dir(), user])
        self.assertNotIn("bad-color", service.names())
        self.assertTrue(service.warnings)

    def test_unknown_roles_are_ignored_not_fatal(self):
        user = Path(self.env_root) / "extra"
        user.mkdir()
        (user / "kitchen.json").write_text(
            json.dumps(
                {
                    "name": "kitchen",
                    "colors": {"primary": "#0178D4", "neon_cracked_glass": "#ff0000"},
                }
            ),
            encoding="utf-8",
        )
        service = self.service(extra_dirs=[user])
        self.assertIn("kitchen", service.names())  # the *theme* survives
        self.assertTrue(any("neon_cracked_glass" in w for w in service.warnings))

    def test_note_keys_are_allowed_like_config_notes(self):
        user = Path(self.env_root) / "noted"
        user.mkdir()
        (user / "noted.json").write_text(
            json.dumps({"name": "noted", "_note": "mine", "colors": {"primary": "#0178D4", "_x": 1}}),
            encoding="utf-8",
        )
        service = self.service(extra_dirs=[user])
        self.assertIn("noted", service.names())


class DowngradeTest(unittest.TestCase):
    """§6's explicit per-capability values: the ANSI map is the 8-colour theme, not a hunch."""

    def definition(self, name="t"):
        raw = {
            "name": name,
            "dark": True,
            "colors": {"primary": "#0178D4", "surface": "#1e1e1e", "error": "#ba3c5b"},
            "ansi": {"primary": "blue", "error": "red"},
        }
        from nhsd.services.theme import ThemeDefinition

        return ThemeDefinition(
            name=name,
            dark=True,
            colors=raw["colors"],
            ansi_map=raw["ansi"],
        )

    def test_truecolor_gets_the_rgb_map(self):
        theme = self.definition().theme_for(Capability.TRUECOLOR)
        self.assertFalse(theme.ansi)
        self.assertEqual(theme.primary, "#0178D4")
        self.assertEqual(theme.surface, "#1e1e1e")

    def test_256_gets_the_rgb_map_too_rich_cubes_the_conversion(self):
        # xterm-256color does not mean "arbitrary RGB styling is safe": the values that ship are
        # curated, and Textual/Rich own the cube mapping — the application never emits escapes.
        theme = self.definition().theme_for(Capability.EIGHT_BIT)
        self.assertEqual(theme.primary, "#0178D4")

    def test_standard_gets_the_ansi_map(self):
        theme = self.definition().theme_for(Capability.STANDARD)
        self.assertTrue(theme.ansi)
        self.assertEqual(theme.primary, "ansi_blue")
        self.assertEqual(theme.error, "ansi_red")

    def test_missing_ansi_entries_use_the_fallback_table(self):
        theme = self.definition().theme_for(Capability.STANDARD)
        self.assertEqual(theme.surface, "ansi_default")
        # Every role must answer: Textual's Theme needs a primary and the table covers the rest.
        for role in ANSI_FALLBACK:
            self.assertIsNotNone(getattr(theme, role), f"role {role} unanswerable at 8 colours")

    def test_both_terminals_produce_a_complete_registered_theme(self):
        service = ThemeService(ThemeSettings(), theme_dirs=[builtin_themes_dir()])
        for term, want_ansi in (("xterm", True), ("xterm-256color", False)):
            with self.subTest(TERM=term):
                rich_service = ThemeService(
                    ThemeSettings(), env={"TERM": term}, theme_dirs=[builtin_themes_dir()]
                )
                built = rich_service.build_all()
                self.assertIn(DEFAULT_THEME_NAME, built)
                theme = built[DEFAULT_THEME_NAME]
                self.assertEqual(theme.ansi, want_ansi)
                self.assertIsNotNone(theme.primary)


class SchemaTest(unittest.TestCase):
    """§6: `theme` is a schema section like any other — validated, sanitised, overridable."""

    def test_theme_defaults_exist_and_are_shallow(self):
        config = Config()
        self.assertEqual(config.theme.name, "nhsd-night")
        self.assertEqual(config.theme.color_system, "auto")

    def test_bad_color_system_is_reset_with_a_warning(self):
        config, warnings = validate({"theme": {"color_system": "technicolor"}})
        self.assertEqual(config.theme.color_system, "auto")
        self.assertTrue(any("theme.color_system" in warning for warning in warnings))

    def test_empty_name_is_reset(self):
        config, warnings = validate({"theme": {"name": "  "}})
        self.assertEqual(config.theme.name, "nhsd-night")
        self.assertTrue(any("theme.name" in warning for warning in warnings))

    def test_unknown_theme_name_survives_validation_but_resolves_with_a_fallback(self):
        config, warnings = validate({"theme": {"name": "not-a-theme"}})
        self.assertEqual(warnings, [])  # existence is the service's question, not the schema's
        service = ThemeService(config.theme, theme_dirs=[builtin_themes_dir()])
        definition, resolve_warnings = service.resolve(config.theme.name)
        self.assertEqual(definition.name, DEFAULT_THEME_NAME)
        self.assertTrue(resolve_warnings)


class LiveApplicationTest(unittest.IsolatedAsyncioTestCase):
    """§11 P6 gate: the theme changes through the settings surface and repaints without restarting."""

    async def test_theme_change_applies_live_and_persists(self):
        from nhsd.app import NhsdApp

        root = tempfile.mkdtemp(prefix="nhsd-theme-live-")
        self.addCleanup(shutil.rmtree, root, True)
        env = {
            "HOME": root,
            "XDG_CONFIG_HOME": os.path.join(root, "config"),
            "XDG_STATE_HOME": os.path.join(root, "state"),
            "XDG_CACHE_HOME": os.path.join(root, "cache"),
            "XDG_DATA_HOME": os.path.join(root, "data"),
            "XDG_CONFIG_DIRS": os.path.join(root, "etc", "xdg"),
            "TERM": "xterm-256color",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            app = NhsdApp()
            async with app.run_test(size=(100, 30)) as pilot:
                await pilot.pause()
                workspace = app.screen
                # The default theme is registered and active at mount.
                self.assertEqual(app.theme, "nhsd-night")
                self.assertIn("nhsd-day", app.available_themes)
                self.assertIn("nhsd-night", app.available_themes)

                # Change it the way the settings app does — mutate the live config, save via the
                # service, and the `config.changed` signal fans the repaint out (§6).
                workspace.config.theme.name = "nhsd-day"
                saved = workspace.config_service.save()
                self.assertTrue(saved)
                # Signal delivery is a loop turn later (§0 P1 addendum) — settle it honestly.
                for _ in range(30):
                    await pilot.pause(0.02)
                    if app.theme == "nhsd-day":
                        break
                self.assertEqual(app.theme, "nhsd-day")
                # And the file holds exactly the override, nothing else (§6).
                written = json.loads(Path(env["XDG_CONFIG_HOME"], "nhsd", "config.json").read_text())
                self.assertEqual(written, {"theme": {"name": "nhsd-day"}})

    async def test_xterm_8colour_desktop_still_starts_paints_and_switches(self):
        from nhsd.app import NhsdApp

        root = tempfile.mkdtemp(prefix="nhsd-theme-xterm-")
        self.addCleanup(shutil.rmtree, root, True)
        env = {
            "HOME": root,
            "XDG_CONFIG_HOME": os.path.join(root, "config"),
            "TERM": "xterm",
            "COLORTERM": "",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            app = NhsdApp()
            async with app.run_test(size=(100, 30)) as pilot:
                await pilot.pause()
                workspace = app.screen
                self.assertIs(workspace.theme_service.capability, Capability.STANDARD)
                # Every registered theme on an 8-colour terminal is the ANSI variant (§6 downgrade).
                built = workspace.theme_service.build_all()
                self.assertTrue(built)
                for theme in built.values():
                    self.assertTrue(theme.ansi, f"{theme.name} must be the ANSI variant at TERM=xterm")
                workspace.config.theme.name = "nhsd-day"
                workspace.config_service.save()
                for _ in range(30):
                    await pilot.pause(0.02)
                    if app.theme == "nhsd-day":
                        break
                self.assertEqual(app.theme, "nhsd-day")
                # The active theme's CSS variables are ANSI names, so every $variable in the repo's
                # styles resolves without raw RGB reaching the wire (§6: semantic names only).
                variables = app.get_css_variables()
                self.assertEqual(variables["primary"], "ansi_blue")


if __name__ == "__main__":
    unittest.main()
