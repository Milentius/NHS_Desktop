"""Settings schema: defaults, merge, modest validation, override-only diff (§6)."""

from __future__ import annotations

import dataclasses
import unittest

from nhsd.settings import (
    Config,
    default_config,
    default_map,
    is_note_key,
    overrides_of,
    validate,
)


class DefaultsTest(unittest.TestCase):
    def test_documented_defaults(self):
        config = default_config()
        self.assertEqual((config.terminal.min_cols, config.terminal.min_rows), (80, 24))
        self.assertEqual(config.shell.clock_seconds, 1.0)
        self.assertTrue(config.shell.show_clock)

    def test_defaults_are_not_shared_state(self):
        first = default_config()
        first.shell.clock_seconds = 9
        self.assertEqual(default_config().shell.clock_seconds, 1.0)

    def test_default_map_shape_is_shallow(self):
        # §6: two nesting levels max, and arrays only for enumerations of scalars. The section names
        # come from the schema rather than a literal list, so P2's service settings do not read as a
        # violation — the invariant is the *shape*, not the P0 key set.
        mapped = default_map()
        self.assertEqual(
            sorted(mapped), sorted(field.name for field in dataclasses.fields(Config))
        )
        for name, section in mapped.items():
            self.assertIsInstance(section, dict, f"{name} must be a flat section, not a bare value")
            for key, value in section.items():
                self.assertNotIsInstance(
                    value, dict, f"{name}.{key} is a third nesting level (§6 keeps the file legible)"
                )
                self.assertNotIsInstance(
                    value, list, f"{name}.{key} is an array; §6 allows only scalar enumerations"
                )


class MergeTest(unittest.TestCase):
    def test_partial_override_keeps_other_defaults(self):
        config, warnings = validate({"terminal": {"min_cols": 120}})
        self.assertEqual(config.terminal.min_cols, 120)
        self.assertEqual(config.terminal.min_rows, 24)  # untouched default
        self.assertEqual(warnings, [])

    def test_section_that_is_not_a_dict_is_flagged(self):
        config, warnings = validate({"terminal": 5})
        self.assertEqual(config.terminal.min_cols, 80)
        self.assertTrue(warnings)

    def test_non_dict_document_degrades_to_defaults(self):
        config, warnings = validate(["not", "a", "mapping"])
        self.assertIsInstance(config, Config)
        self.assertEqual(config.terminal.min_cols, 80)
        self.assertTrue(any("object" in warning for warning in warnings))


class ValidationTest(unittest.TestCase):
    def test_unknown_key_warns_but_does_not_crash(self):
        config, warnings = validate({"bogus": True, "terminal": {"nope": 1}})
        self.assertEqual(config.terminal.min_cols, 80)
        self.assertEqual(len(warnings), 2)
        self.assertTrue(any("bogus" in warning for warning in warnings))
        self.assertTrue(any("terminal.nope" in warning for warning in warnings))

    def test_note_keys_are_silently_ignored(self):
        config, warnings = validate({"_note": "battery saver off", "terminal": {"_why": "x"}})
        self.assertEqual(config.terminal.min_cols, 80)
        self.assertEqual(warnings, [])

    def test_is_note_key(self):
        self.assertTrue(is_note_key("_note"))
        self.assertFalse(is_note_key("note"))

    def test_wrong_type_keeps_default_and_warns(self):
        config, warnings = validate({"terminal": {"min_cols": "wide"}})
        self.assertEqual(config.terminal.min_cols, 80)
        self.assertTrue(any("min_cols" in warning for warning in warnings))

    def test_boolean_is_not_accepted_as_number(self):
        config, warnings = validate({"terminal": {"min_cols": True}})
        self.assertEqual(config.terminal.min_cols, 80)
        self.assertTrue(warnings)

    def test_float_for_int_setting_is_truncated(self):
        config, warnings = validate({"terminal": {"min_cols": 100.9}})
        self.assertEqual(config.terminal.min_cols, 100)
        self.assertEqual(warnings, [])

    def test_clock_seconds_must_be_positive(self):
        config, warnings = validate({"shell": {"clock_seconds": 0}})
        self.assertEqual(config.shell.clock_seconds, 1.0)
        self.assertTrue(any("clock_seconds" in warning for warning in warnings))

    def test_floor_cannot_be_lowered_below_supported_minimum(self):
        config, warnings = validate({"terminal": {"min_cols": 40, "min_rows": 10}})
        self.assertEqual((config.terminal.min_cols, config.terminal.min_rows), (80, 24))
        self.assertTrue(any("80x24" in warning for warning in warnings))

    def test_raising_the_floor_is_allowed(self):
        config, warnings = validate({"terminal": {"min_cols": 100, "min_rows": 30}})
        self.assertEqual((config.terminal.min_cols, config.terminal.min_rows), (100, 30))
        self.assertEqual(warnings, [])

    def test_string_switch_is_flagged_not_coerced(self):
        config, warnings = validate({"shell": {"show_clock": "yes"}})
        self.assertTrue(config.shell.show_clock)  # default retained
        self.assertTrue(any("show_clock" in warning for warning in warnings))


class OverridesTest(unittest.TestCase):
    def test_defaults_produce_no_overrides(self):
        self.assertEqual(overrides_of(default_config()), {})

    def test_only_changed_keys_are_written(self):
        config, _ = validate({"terminal": {"min_cols": 100}, "shell": {"show_clock": False}})
        self.assertEqual(
            overrides_of(config), {"terminal": {"min_cols": 100}, "shell": {"show_clock": False}}
        )

    def test_round_trip_through_validate(self):
        config, _ = validate({"shell": {"clock_seconds": 2.5}})
        saved = overrides_of(config)
        restored, warnings = validate(saved)
        self.assertEqual(restored.shell.clock_seconds, 2.5)
        self.assertEqual(warnings, [])


class ControlPanelSectionsTest(unittest.TestCase):
    """The redesign's two new sections: defaults reproduce the pre-panel windows exactly (§6).

    `editor` and `ide` are the Control Panel's answer to "expose the appearance of the
    applications without touching the desktop": the shipped values are the ones `apps/editor`
    and `apps/ide` hardcoded before these sections existed, and the colour strings are validated
    by *shape* here and resolved by the widget that paints them — the same split §6 draws for
    theme names (§6: degrade, never brick).
    """

    def test_editor_defaults_match_the_hardcoded_pre_panel_face(self):
        from nhsd.settings import EditorSettings

        config = default_config()
        self.assertEqual(config.editor, EditorSettings())
        self.assertFalse(config.editor.soft_wrap)  # what compose passed literally before
        self.assertFalse(config.editor.show_line_numbers)
        self.assertEqual(config.editor.foreground, "")  # empty ⇒ inherit the desktop theme
        self.assertEqual(config.editor.background, "")

    def test_ide_defaults_match_the_hardcoded_pre_panel_face(self):
        from nhsd.settings import IdeSettings

        config = default_config()
        self.assertEqual(config.ide, IdeSettings())
        self.assertTrue(config.ide.show_file_tree)
        self.assertTrue(config.ide.show_line_numbers)
        self.assertTrue(config.ide.soft_wrap)  # Textual's own default, which the IDE had
        self.assertTrue(config.ide.syntax_highlighting)

    def test_colour_shape_is_validated_and_normalised(self):
        config, warnings = validate(
            {"editor": {"foreground": "Green", "background": "#272822"}}
        )
        self.assertEqual(warnings, [])
        self.assertEqual(config.editor.foreground, "green")  # names lower-cased, stored as data
        self.assertEqual(config.editor.background, "#272822")

    def test_bad_colour_shapes_reset_to_inherit_with_a_warning(self):
        for bad in ("hsl(120, 100%, 50%)", "##00ff00", "bright green!", "rgb(0,255,0)", "#12345"):
            config, warnings = validate({"editor": {"background": bad}})
            self.assertEqual(config.editor.background, "", f"{bad!r} slipped through the shape check")
            self.assertTrue(any("editor.background" in w for w in warnings), (bad, warnings))

    def test_non_string_colour_is_flagged_not_stored(self):
        config, warnings = validate({"editor": {"background": 42}})
        self.assertEqual(config.editor.background, "")
        self.assertTrue(any("background" in w for w in warnings))

    def test_editor_and_ide_sections_survive_the_override_round_trip(self):
        config, _ = validate({"editor": {"soft_wrap": True, "background": "#000000"},
                              "ide": {"show_file_tree": False}})
        saved = overrides_of(config)
        self.assertEqual(
            saved,
            {"editor": {"soft_wrap": True, "background": "#000000"},
             "ide": {"show_file_tree": False}},
        )
        restored, warnings = validate(saved)
        self.assertEqual(restored, config)
        self.assertEqual(warnings, [])


class EditorSpellcheckTest(unittest.TestCase):
    """§11 Phase A, re-homed: the spelling pair lives in `editor`; the `ai` section is gone;
    the legacy AI-tab keys migrate instead of dying silently."""

    def test_defaults(self):
        config = default_config()
        self.assertFalse(hasattr(config, "ai"), "no section may exist while it carries no consumer")
        self.assertTrue(config.editor.spellcheck)
        self.assertEqual(config.editor.spellcheck_dictionary, "auto")

    def test_bad_dictionary_shape_resets_never_raises(self):
        config, warnings = validate({"editor": {"spellcheck_dictionary": "two words!"}})
        self.assertEqual(config.editor.spellcheck_dictionary, "auto")
        self.assertTrue(any("editor.spellcheck_dictionary" in w for w in warnings))
        config, warnings = validate({"editor": {"spellcheck_dictionary": 42}})
        self.assertEqual(config.editor.spellcheck_dictionary, "auto")

    def test_good_dictionary_shapes_are_kept(self):
        for name in ("auto", "en", "en_AU", "en-GB-oxendict"):
            config, warnings = validate({"editor": {"spellcheck_dictionary": name}})
            self.assertEqual(config.editor.spellcheck_dictionary, name, name)
            self.assertEqual([w for w in warnings if "spellcheck" in w], [])

    def test_shape_rule_matches_the_services_spelling(self):
        """settings.py and services/spellcheck.py each carry the dictionary-name shape rule (the
        schema must not see the filesystem; the service is not the schema). Pinned equal here —
        the LAYOUT_MODES precedent — so the duplication cannot drift."""
        from nhsd.services import spellcheck
        from nhsd.settings import _language_shape_ok

        for probe in ("en", "en_AU", "en-GB-oxendict", "a_1", "bad name", "-lead", "trail-",
                      "a__b", "x" * 33, "9lives", "", "e.n"):
            self.assertEqual(
                _language_shape_ok(probe),
                spellcheck.is_language_token(probe),
                f"the two shape rules drifted on {probe!r}",
            )
        from nhsd.settings import SPELLCHECK_DICTIONARY_SPECIAL
        self.assertEqual(SPELLCHECK_DICTIONARY_SPECIAL, (spellcheck.AUTO_LANGUAGE,),
                         "the one shared word stays spelled the same on both sides")

    def test_editor_spellcheck_override_round_trip(self):
        config, _ = validate({"editor": {"spellcheck": False, "spellcheck_dictionary": "en_GB"}})
        saved = overrides_of(config)
        self.assertEqual(saved, {"editor": {"spellcheck": False, "spellcheck_dictionary": "en_GB"}})
        restored, warnings = validate(saved)
        self.assertEqual(restored, config)
        self.assertEqual(warnings, [])

    # -- migration of the old AI-section keys (the move must never eat a user's setting) ----

    def test_legacy_ai_spellcheck_keys_migrate_with_a_warning(self):
        config, warnings = validate(
            {"ai": {"spellcheck_enabled": False, "spellcheck_language": "en_GB"}}
        )
        self.assertIs(config.editor.spellcheck, False, "a written-off spellcheck stays off")
        self.assertEqual(config.editor.spellcheck_dictionary, "en_GB")
        moved = [w for w in warnings if "moved to editor." in w]
        self.assertEqual(len(moved), 2, f"both keys report their move: {warnings}")
        self.assertTrue(any(w.startswith("ai.spellcheck_enabled:") for w in moved))

    def test_new_key_wins_over_the_legacy_one_in_the_same_file(self):
        # The panel has written only the new names since the move, so the new spelling is the
        # user's most recent statement; the legacy line reports itself as superseded.
        config, warnings = validate(
            {"ai": {"spellcheck_enabled": False}, "editor": {"spellcheck": True}}
        )
        self.assertIs(config.editor.spellcheck, True)
        self.assertTrue(any("superseded" in w and w.startswith("ai.spellcheck_enabled:")
                            for w in warnings))

    def test_migration_does_not_touch_other_editor_fields(self):
        config, _ = validate(
            {"ai": {"spellcheck_enabled": False}, "editor": {"soft_wrap": True}}
        )
        self.assertTrue(config.editor.soft_wrap)
        self.assertIs(config.editor.spellcheck, False)

    def test_unrelated_ai_keys_still_report_as_unknown(self):
        # A block that survives the move (it holds real non-legacy entries) must not vanish
        # quietly — the ordinary unknown-setting warning owns it.
        config, warnings = validate({"ai": {"provider": "ollama"}})
        self.assertTrue(config.editor.spellcheck, "defaults stand untouched")
        self.assertTrue(any(w.startswith("ai:") and "unknown setting" in w for w in warnings))

    def test_migration_leaves_the_caller_dict_untouched(self):
        raw = {"ai": {"spellcheck_enabled": False}}
        validate(raw)
        self.assertEqual(raw, {"ai": {"spellcheck_enabled": False}},
                         "validate reports and migrates; it never mutates the loaded mapping")

    def test_legacy_bool_garbage_degrades_like_the_new_key(self):
        config, warnings = validate({"ai": {"spellcheck_enabled": "yes"}})
        self.assertTrue(config.editor.spellcheck, "coercion refused → default stands, as always")
        self.assertTrue(any("spellcheck" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
