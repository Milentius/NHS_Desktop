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
    ThemeDefinition,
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
        """AI-4 EXTENSION (named, strength kept): on top of the completeness it always pinned,
        this now pins that the ANSI build answers `border-blurred` at all. A `Theme(ansi=True)`
        missing a variable Textual's own stylesheets reference dies at CSS resolution (the class
        comment above `ANSI_VARIABLES_DARK` warns about exactly this class of failure), and every
        built-in now ships `ansi_variables` — so the floor path has to stay complete too."""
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
                generated = theme.to_color_system().generate()
                for name in ("border", "border-blurred", "surface", "primary", "text"):
                    self.assertIn(name, generated, f"${name} unresolved at TERM={term}")
                    self.assertTrue(generated[name], f"${name} empty at TERM={term}")

    def test_a_theme_without_ansi_variables_still_builds_a_complete_ansi_theme(self):
        """AI-4 added a field; a file that does not use it must be untouched by it (the floor
        tables still answer every variable, and nothing raises)."""
        definition = ThemeDefinition(
            name="silent", dark=True, colors={"primary": "#0178D4", "surface": "#1e1e1e"},
            ansi_map={"primary": "blue"},
        )
        self.assertEqual(definition.ansi_variables, {})
        theme = definition.theme_for(Capability.STANDARD)
        self.assertTrue(theme.ansi)
        generated = theme.to_color_system().generate()
        self.assertEqual(generated["border-blurred"], "ansi_bright_black")  # the floor, not black
        self.assertEqual(generated["primary"], "ansi_blue")


class BorderBlurredTest(unittest.TestCase):
    """AI-4 defect B, the data half: `$border-blurred` is the unfocused-frame colour, and until
    this chunk it was the INVISIBLE end of the palette on both tiers — `ansi_black` (colour 0) on
    the 8-colour tier (`nhsd/services/theme.py:96`), `ansi_white` on the light one (`:111`), and
    Textual's own `surface.darken(0.025)` = `#191919` on a `#1e1e1e` ground above (8.2.8
    `design.py:416`). Measured cell-by-cell on the live dock: the frame AND the border-title words
    riding it went to colour 0, which is what the owner saw as "the text and borders turn black".

    The pin is the CONTRAST, not the specific hex: every built-in × both tiers must answer a
    blurred colour that is (a) not the invisible end of the palette, (b) far enough from the
    theme's own `surface` to read as a border, and (c) not the focused frame's colour — because
    the focus signal IS the change (§14: and the frame/words/`:focus` rule carry it without hue).
    """

    MIN_BRIGHTNESS_GAP = 0.15  # of Textual's 0..1 perceptual brightness

    def definitions(self):
        service = ThemeService(ThemeSettings(), theme_dirs=[builtin_themes_dir()])
        return service.discover()

    def test_every_builtin_blurred_colour_is_readable_on_the_colour_tier(self):
        from textual.color import Color

        for name, definition in sorted(self.definitions().items()):
            with self.subTest(theme=name):
                generated = definition.theme_for(Capability.TRUECOLOR).to_color_system().generate()
                blurred = Color.parse(generated["border-blurred"])
                surface = Color.parse(generated["surface"])
                border = Color.parse(generated["border"])
                primary = Color.parse(generated["primary"])
                self.assertNotEqual(blurred, surface, "the blurred frame equals the ground")
                self.assertNotEqual(blurred, border, "blurred == focused: no focus signal")
                self.assertNotEqual(blurred, primary)
                gap = abs(blurred.brightness - surface.brightness)
                self.assertGreaterEqual(gap, self.MIN_BRIGHTNESS_GAP,
                                        f"{name}: border-blurred is only {gap:.3f} of brightness "
                                        f"from surface — the defect was {self._old_gap(surface)}")

    def _old_gap(self, surface) -> float:
        """What the framework's own derivation used to answer for this ground, for the message."""
        from textual.color import Color

        return abs(surface.darken(0.025).brightness - surface.brightness)

    def test_every_builtin_blurred_colour_is_not_the_invisible_end_on_eight_colours(self):
        """The tier the owner lives in. Colour 0 on a dark ground and colour 15 on a light one are
        the ends that made the frame vanish; the focused frame is `ansi_magenta`/`ansi_blue`."""
        invisible = {"ansi_black", "ansi_white", "ansi_bright_white", "ansi_default"}
        for name, definition in sorted(self.definitions().items()):
            for cap in (Capability.STANDARD, Capability.NONE):
                with self.subTest(theme=name, capability=cap.value):
                    theme = definition.theme_for(cap)
                    self.assertTrue(theme.ansi)
                    generated = theme.to_color_system().generate()
                    blurred = generated["border-blurred"]
                    self.assertNotIn(blurred, invisible,
                                     f"{name}: border-blurred is still {blurred}")
                    self.assertNotEqual(blurred, generated["border"],
                                        "blurred == focused: no focus signal at 8 colours")
                    self.assertNotEqual(blurred, generated["primary"])
                    # colour 8 is the ruled answer, and it is a real ANSI slot, not a hex
                    self.assertEqual(blurred, "ansi_bright_black")
                    self.assertFalse(blurred.startswith("#"), "a hex on the ANSI tier is a lie")

    def test_the_builtins_state_the_choice_in_their_own_data(self):
        """§2's themes-as-data: the intent is visible in each file, not only buried in a table."""
        for name, definition in sorted(self.definitions().items()):
            with self.subTest(theme=name):
                self.assertIn("border-blurred", definition.variables)
                self.assertEqual(definition.ansi_variables.get("border-blurred"),
                                 "ansi_bright_black")

    def test_the_colour_branch_does_not_carry_the_ansi_map_and_vice_versa(self):
        """The layering rule AI-4 added: `variables` is the full-colour tier, `ansi_variables` the
        8-colour one. A hex must never reach `Theme(ansi=True)`, and an `ansi_*` name must never
        replace the file's own colour on the full-colour tier."""
        definition = ThemeDefinition(
            name="layered", dark=True, colors={"primary": "#0178D4"},
            ansi_map={"primary": "blue"},
            variables={"border-blurred": "#5a5a5a"},
            ansi_variables={"border-blurred": "ansi_bright_black"},
        )
        ansi = definition.theme_for(Capability.STANDARD).variables["border-blurred"]
        colour = definition.theme_for(Capability.TRUECOLOR).variables["border-blurred"]
        self.assertEqual(ansi, "ansi_bright_black")
        self.assertEqual(colour, "#5a5a5a")


class AnsiVariablesFileTest(XDGTestCase):
    """AI-4's schema seam, as a FILE: a user theme may name its own 8-colour variables, and a
    malformed one costs a warning and that entry — never the theme, never the desktop (§6)."""

    def service(self, extra_dirs=None, **settings_kw):
        dirs = list(extra_dirs) if extra_dirs is not None else [builtin_themes_dir()]
        return ThemeService(ThemeSettings(**settings_kw), theme_dirs=dirs)

    def write(self, name, document):
        themes = Path(self.env_root) / "vars"
        themes.mkdir(exist_ok=True)
        (themes / f"{name}.json").write_text(json.dumps(document), encoding="utf-8")
        return themes

    def test_a_user_ansi_variables_entry_overrides_the_floor_table(self):
        """The precedence leg: ANSI resolution changes, colour resolution does NOT — the file's
        `variables` stay the full-colour tier's own."""
        themes = self.write("mine", {
            "name": "mine", "dark": True,
            "colors": {"primary": "#0178D4", "surface": "#1e1e1e"},
            "variables": {"border-blurred": "#5a5a5a"},
            "ansi_variables": {"border-blurred": "ansi_cyan"},
        })
        service = self.service(extra_dirs=[builtin_themes_dir(), themes])
        definition = service.get("mine")
        self.assertIsNotNone(definition, service.warnings)
        ansi = definition.theme_for(Capability.STANDARD)
        self.assertEqual(ansi.variables["border-blurred"], "ansi_cyan")
        colour = definition.theme_for(Capability.TRUECOLOR)
        self.assertEqual(colour.variables["border-blurred"], "#5a5a5a")

    def test_bare_ansi_names_are_normalised_to_the_ansi_spelling(self):
        themes = self.write("bare", {
            "name": "bare", "colors": {"primary": "#0178D4"},
            "ansi_variables": {"border-blurred": "cyan"},
        })
        service = self.service(extra_dirs=[builtin_themes_dir(), themes])
        theme = service.get("bare").theme_for(Capability.STANDARD)
        self.assertEqual(theme.variables["border-blurred"], "ansi_cyan")

    def test_a_style_keyword_survives_because_it_is_not_a_colour(self):
        """`input-cursor-text-style` is a STYLE; the floor tables themselves carry `none` and
        `reverse`, so refusing them here would make the seam unusable for half its variables."""
        themes = self.write("style", {
            "name": "style", "colors": {"primary": "#0178D4"},
            "ansi_variables": {"input-cursor-text-style": "none"},
        })
        service = self.service(extra_dirs=[builtin_themes_dir(), themes])
        theme = service.get("style").theme_for(Capability.STANDARD)
        self.assertEqual(theme.variables["input-cursor-text-style"], "none")

    def test_malformed_ansi_variables_are_ignored_with_a_warning_never_fatal(self):
        """Wrong type, unknown colour string, a hex (a tier lie), and a `_note` key — the mirror
        of `test_malformed_json_is_skipped_with_a_warning_not_a_crash` and
        `test_unknown_roles_are_ignored_not_fatal`: the theme survives, the entry does not."""
        themes = self.write("bad", {
            "name": "bad", "dark": True, "colors": {"primary": "#0178D4"},
            "ansi_variables": {
                "_note": "a legal comment slot, like the config's",
                "border-blurred": "#5a5a5a",         # a hex is not an ANSI name
                "primary": 17,                       # not a string
                "scrollbar": "chartreuse",           # not an ANSI colour
                "text": "ansi_green",                # the one good entry
            },
        })
        service = self.service(extra_dirs=[builtin_themes_dir(), themes])
        self.assertIn("bad", service.names(), service.warnings)   # the theme survives
        warnings = " ".join(service.warnings)
        self.assertIn("ansi_variables.border-blurred", warnings)
        self.assertIn("ansi_variables.primary", warnings)
        self.assertIn("ansi_variables.scrollbar", warnings)
        definition = service.get("bad")
        self.assertEqual(definition.ansi_variables, {"text": "ansi_green"})
        # and the floor still answers the refused variable: no black frame resurrected by a typo
        theme = definition.theme_for(Capability.STANDARD)
        self.assertEqual(theme.variables["border-blurred"], "ansi_bright_black")

    def test_ansi_variables_that_is_not_an_object_is_ignored_with_a_warning(self):
        themes = self.write("scalar", {
            "name": "scalar", "colors": {"primary": "#0178D4"},
            "ansi_variables": "ansi_bright_black",
        })
        service = self.service(extra_dirs=[builtin_themes_dir(), themes])
        self.assertIn("scalar", service.names(), service.warnings)
        self.assertTrue(any("ansi_variables must be an object" in w for w in service.warnings))
        self.assertEqual(service.get("scalar").theme_for(
            Capability.STANDARD).variables["border-blurred"], "ansi_bright_black")

    def test_a_theme_file_saying_nothing_at_all_still_gets_the_floor(self):
        """§2's point of keeping the tables: a third-party theme cannot resurrect the black frame
        by silence — it inherits colour 8."""
        themes = self.write("plain", {"name": "plain", "colors": {"primary": "#0178D4"}})
        service = self.service(extra_dirs=[themes])
        definition = service.get("plain")
        self.assertEqual(definition.variables, {})
        self.assertEqual(definition.ansi_variables, {})
        for cap in (Capability.STANDARD, Capability.NONE):
            generated = definition.theme_for(cap).to_color_system().generate()
            self.assertEqual(generated["border-blurred"], "ansi_bright_black")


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
