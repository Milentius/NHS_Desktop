"""Settings schema: defaults, merge, modest validation, override-only diff (§6)."""

from __future__ import annotations

import dataclasses
import unittest

from nhsd.settings import (
    Config,
    WINDOW_COLS_MAX,
    WINDOW_ROWS_MAX,
    WINDOW_SIZE_KEY_MAX_CHARS,
    default_config,
    default_map,
    is_note_key,
    overrides_of,
    validate,
    validate_pair,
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
        # §6: two nesting levels max, and arrays only for enumerations of scalars. The section
        # names come from the schema rather than a literal list, so P2's service settings do not
        # read as a violation — the invariant is the *shape*, not the P0 key set.
        # C1 retarget (named in the chunk report, strength kept): `keys.map` is the schema's ONE
        # declared mapping field — a dict[str, str] by design (action id -> key), so the
        # "never a dict" rule holds for every other field and this single slot is instead
        # asserted to BE such a map of strings. The invariant "no accidental nesting grows"
        # is exactly as tight: the exemption names its field, checks its shape, and nothing
        # else may be a dict or a list.
        # W1 retarget (named, strength kept): `window.sizes` joins as the schema's SECOND declared
        # mapping field, same shape (app id -> "COLSxROWS"), so the exemption set grows by exactly
        # that one named slot and both are checked the same way — the "no accidental nesting" rule
        # is no looser than it was, and every other field still must be a scalar.
        # BM3 retarget (named, strength kept): `bashrc.overrides` joins as the THIRD declared mapping
        # field (preset id -> builder state), same shape, checked the same way; the exemption set
        # grows by exactly that one named slot and every other field still must be a scalar.
        mapped = default_map()
        self.assertEqual(
            sorted(mapped), sorted(field.name for field in dataclasses.fields(Config))
        )
        declared_maps = {("keys", "map"), ("window", "sizes"), ("bashrc", "overrides")}
        for name, section in mapped.items():
            self.assertIsInstance(section, dict, f"{name} must be a flat section, not a bare value")
            for key, value in section.items():
                if (name, key) in declared_maps:
                    self.assertIsInstance(value, dict, f"{name}.{key} is the declared mapping field")
                    self.assertTrue(
                        all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()),
                        f"{name}.{key} ships empty; entries are string -> string pairs",
                    )
                    continue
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


class ValidatePairThemeMembershipTest(unittest.TestCase):
    """T1 (theme-membership chunk, 2026-12-09): the optional `theme_names` door of the shared
    one-pair validator, pinned at its own layer.

    P1's `validate_pair` factoring had no unit class — the helper was pinned only through its
    two doors (`tests/test_presets.py` via the batch, `tests/test_settings_app.py` via the
    panel UI) — so the file's per-function precedent (this class's placement beside
    `ValidationTest`) says the membership contract gets a dedicated class here. Rulings
    T-R1/T-R2/T-R4: refusal names the problem and claims no substitution; empty list skips;
    the boot path `validate(raw)` never sees membership.
    """

    def test_unknown_theme_is_refused_and_the_reason_claims_no_substitution(self):
        accepted, coerced, reason = validate_pair(
            "theme", "name", "nhs-night", theme_names=("nhsd-night", "monokai")
        )
        self.assertFalse(accepted)
        self.assertIsNone(coerced, "a refusal hands back nothing to store")
        self.assertEqual(reason, "theme.name: 'nhs-night' is not a known theme")
        self.assertNotIn("using", reason.lower(), "T-R1: reject-on-warning substitutes nothing")

    def test_discovered_theme_still_applies_with_the_validators_answer(self):
        accepted, coerced, reason = validate_pair(
            "theme", "name", "monokai", theme_names=("nhsd-night", "monokai")
        )
        self.assertTrue(accepted)
        self.assertEqual(coerced, "monokai")
        self.assertIsNone(reason)

    def test_empty_theme_names_skips_membership_and_shape_still_applies(self):
        accepted, coerced, reason = validate_pair("theme", "name", "nhs-night", theme_names=())
        self.assertTrue(accepted, "T-R2: no discovery is no basis to refuse — degrade, never brick")
        self.assertEqual((coerced, reason), ("nhs-night", None))
        shape = validate_pair("theme", "name", 5, theme_names=())
        self.assertFalse(shape[0], "the skip is membership-only; the shape door stands")
        self.assertEqual(shape[2], "theme.name: expected a string, got 5")

    def test_membership_touches_theme_name_only(self):
        accepted, _, reason = validate_pair("ai", "model", "not-a-theme", theme_names=("monokai",))
        self.assertTrue(accepted, "the list is a `theme.name` contract, not a global enum")
        self.assertIsNone(reason)

    def test_a_shape_refusal_outranks_membership(self):
        # A whitespace-only name is a SHAPE refusal first (the validator's own reset warning,
        # verbatim) — membership never invents a second answer for a pair shape already refused.
        accepted, _, reason = validate_pair("theme", "name", "   ", theme_names=("monokai",))
        self.assertFalse(accepted)
        self.assertEqual(reason, "theme.name must not be empty; reset to nhsd-night")

    def test_the_boot_path_stays_membership_free(self):
        # T-R4: `validate(raw)` — what ConfigService.load() runs — gains no membership check;
        # a hand-edited config keeps today's loader-warn-and-render-default behaviour.
        config, warnings = validate({"theme": {"name": "nhs-night"}})
        self.assertEqual(config.theme.name, "nhs-night")
        self.assertEqual(warnings, [], "boot shape-validates only, exactly as before T1")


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
    """§11 Phase A, re-homed: the spelling pair lives in `editor`; the legacy AI-tab keys
    migrate instead of dying silently. §11 Phase B1 flipped the `spellcheck` default to False
    (a first-time clone must not open with red underlines through every source file it looks
    at — squiggles are opt-in now; the CHANGELOG names the behaviour change for existing users
    who never touched the key)."""

    def test_defaults(self):
        config = default_config()
        # B1's flip, pinned: OFF ships. The revived `ai` section's own defaults live in
        # `AiSectionTest` below (this class is the spelling pair's contract again).
        self.assertFalse(config.editor.spellcheck)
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
        # The interesting override since B1 is *on* (the default is off now): the diff writes
        # exactly what deviates, and the restore lands identical.
        config, _ = validate({"editor": {"spellcheck": True, "spellcheck_dictionary": "en_GB"}})
        saved = overrides_of(config)
        self.assertEqual(saved, {"editor": {"spellcheck": True, "spellcheck_dictionary": "en_GB"}})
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
        # The ordinary unknown-setting warning owns keys the schema does not carry. Since
        # §11 Phase B1 revived `ai` as a real section, a hand-edited `ai.provider` is reported
        # *inside* the section (`ai.provider: unknown setting`), not as a whole unknown block —
        # the migration function still never eats a non-legacy key silently (§6: no silent drops).
        config, warnings = validate({"ai": {"provider": "ollama"}})
        self.assertFalse(config.editor.spellcheck, "defaults stand untouched")
        self.assertFalse(config.ai.enabled, "and the revived section's own default stands")
        self.assertTrue(
            any(w.startswith("ai.provider") and "unknown setting" in w for w in warnings),
            f"the stray key must still be named: {warnings}",
        )

    def test_migration_leaves_the_caller_dict_untouched(self):
        raw = {"ai": {"spellcheck_enabled": False}}
        validate(raw)
        self.assertEqual(raw, {"ai": {"spellcheck_enabled": False}},
                         "validate reports and migrates; it never mutates the loaded mapping")

    def test_legacy_bool_garbage_degrades_like_the_new_key(self):
        config, warnings = validate({"ai": {"spellcheck_enabled": "yes"}})
        # Coercion refused → the *default* stands, and since B1 the default is False (§6: a bad
        # value never survives the validator; the schema, not the typo, decides what stands).
        self.assertFalse(config.editor.spellcheck, "coercion refused → default stands, as always")
        self.assertTrue(any("spellcheck" in w for w in warnings))


class AiSectionTest(unittest.TestCase):
    """§11 Phase B1: the revived AI section — defaults, shape rules, the reserved key.

    Same split the spelling pair and `theme.name` established: the schema checks *shape*, the
    endpoint answers existence (§6). And one test-class promise beyond shape: the section ships
    **off** and the reserved `api_key` round-trips without ever becoming a consumer — the
    "additive, not a refactor" decision, pinned as data."""

    def test_defaults(self):
        config = default_config()
        self.assertTrue(hasattr(config, "ai"), "B1 revived the section with its consumer")
        self.assertFalse(config.ai.enabled, "nothing may reach the network on a fresh install")
        self.assertEqual(config.ai.base_url, "http://127.0.0.1:11434")
        self.assertEqual(config.ai.model, "")
        self.assertIsNone(config.ai.api_key, "reserved: the nullable field ships unused")

    def test_ai_registered_in_sections_and_config(self):
        # The migration door (`SECTIONS`) and the tree (`Config`) must both know the section,
        # or `validate` would call it "not a section" and drop a user's real settings (§6).
        from nhsd.settings import SECTIONS, AiSettings, Config
        import dataclasses

        self.assertIn(AiSettings, SECTIONS)
        self.assertIn("ai", {f.name for f in dataclasses.fields(Config)})
        self.assertIn("ai", default_map())

    def test_good_base_urls_are_kept_and_normalised(self):
        for url, expected in (
            ("http://127.0.0.1:11434", "http://127.0.0.1:11434"),
            ("http://localhost", "http://localhost"),
            ("https://box.lan:8080", "https://box.lan:8080"),
            ("http://127.0.0.1:11434/", "http://127.0.0.1:11434"),  # trailing slash tolerated
            ("HTTP://OLLAMA.local", "http://ollama.local"),  # scheme and host lower-cased
        ):
            config, warnings = validate({"ai": {"base_url": url}})
            self.assertEqual(config.ai.base_url, expected, url)
            self.assertEqual(warnings, [], url)

    def test_bad_base_url_shapes_reset_with_a_warning(self):
        # The brief's §9 door: credentials in a URL are refused outright, so they can never
        # reach an error string, a log line or a panel sentence in any later path.
        bad = ("ftp://127.0.0.1:11434", "127.0.0.1:11434", "http://", "not a url",
               "http://user:pw@127.0.0.1:11434", "http://127.0.0.1:11434/api",
               "http://127.0.0.1:99999", "http://host with space")
        for url in bad:
            config, warnings = validate({"ai": {"base_url": url}})
            self.assertEqual(config.ai.base_url, "http://127.0.0.1:11434", url)
            self.assertTrue(any(w.startswith("ai.base_url") for w in warnings), url)

    def test_ipv6_loopback_is_a_shape_the_validator_honours(self):
        config, warnings = validate({"ai": {"base_url": "http://[::1]:11434"}})
        self.assertEqual(config.ai.base_url, "http://[::1]:11434")
        self.assertEqual(warnings, [])

    def test_model_shape_keeps_real_tags_and_refuses_garbage(self):
        for name in ("qwen3.5:4b", "library/foo:latest", "llama3.2", "m-1_2:x"):
            config, warnings = validate({"ai": {"model": name}})
            self.assertEqual(config.ai.model, name, name)
            self.assertEqual([w for w in warnings if w.startswith("ai.model")], [], name)
        for bad in ("two words", "ünïcode:1", "s" * 129, "tag\nwith-newline"):
            config, warnings = validate({"ai": {"model": bad}})
            self.assertEqual(config.ai.model, "", bad)
            self.assertTrue(any(w.startswith("ai.model") for w in warnings), bad)

    def test_enabled_is_a_strict_bool(self):
        config, warnings = validate({"ai": {"enabled": "yes"}})
        self.assertFalse(config.ai.enabled, "the default stands against a string")
        self.assertTrue(any("ai.enabled" in w for w in warnings))
        config, warnings = validate({"ai": {"enabled": True}})
        self.assertTrue(config.ai.enabled)
        self.assertEqual(warnings, [])

    def test_api_key_round_trips_and_null_silences(self):
        # Reserved ≠ broken: a written key persists (so the later phase finds what the user set),
        # an explicit JSON null is *the default* (§6), and garbage degrades with one warning.
        config, warnings = validate({"ai": {"api_key": "sk-abc123"}})
        self.assertEqual(config.ai.api_key, "sk-abc123")
        self.assertEqual(warnings, [])
        saved = overrides_of(validate({"ai": {"api_key": "sk-abc123"}})[0])
        self.assertEqual(saved, {"ai": {"api_key": "sk-abc123"}})
        config, warnings = validate({"ai": {"api_key": None}})
        self.assertIsNone(config.ai.api_key)
        self.assertEqual(warnings, [], "null on a nullable field is the default, not a type error")
        config, warnings = validate({"ai": {"api_key": "line one\nline two"}})
        self.assertIsNone(config.ai.api_key)
        self.assertTrue(any(w.startswith("ai.api_key") for w in warnings))

    # -- §11 Phase B2 (folded Chunk A): the three new keys, consumers first ------------------

    def test_b2_defaults_num_predict_1024_context_10_and_the_shipped_instruction(self):
        config = default_config()
        self.assertEqual(config.ai.num_predict, 1024)
        self.assertEqual(config.ai.inline_context_lines, 10)
        self.assertEqual(
            config.ai.inline_instruction,
            "You are a code editor. Return only the replacement code for the supplied text. "
            "No explanations, no markdown fences.",
        )
        # The floor `services/ai.py` sends for a bare section IS the schema default (one
        # sentence, one source — the drift this pins is the same class as `shell.layout`'s).
        from nhsd.services.ai import INLINE_INSTRUCTION_FLOOR
        self.assertEqual(INLINE_INSTRUCTION_FLOOR, config.ai.inline_instruction)

    def test_num_predict_bounds_reset_out_of_range_values(self):
        # 64..8192 (AI_NUM_PREDICT_MIN/MAX in the schema): below the floor a generation cannot
        # even finish a short answer; above the ceiling it is not a bound. Either way: warn,
        # reset to the default — the `_bounded` convention every ceiling on this desktop uses.
        for bad in (0, 63, 8193, -5, True):
            config, warnings = validate({"ai": {"num_predict": bad}})
            self.assertEqual(config.ai.num_predict, 1024, repr(bad))
            self.assertTrue(any(w.startswith("ai.num_predict") for w in warnings), repr(bad))
        for good in (64, 1024, 8192):
            config, warnings = validate({"ai": {"num_predict": good}})
            self.assertEqual(config.ai.num_predict, good)
            self.assertEqual([w for w in warnings if w.startswith("ai.num_predict")], [])
        config, warnings = validate({"ai": {"num_predict": "a lot"}})
        self.assertEqual(config.ai.num_predict, 1024, "a string is refused by _coerce first")
        self.assertTrue(any("ai.num_predict" in w for w in warnings))
        # Round trip: a non-default number persists and reloads whole (§6 overrides only).
        saved = overrides_of(validate({"ai": {"num_predict": 512}})[0])
        self.assertEqual(saved, {"ai": {"num_predict": 512}})

    def test_inline_context_lines_bounds_reset_out_of_range_values(self):
        # 0 is legitimate (the cursor line alone); negatives and 200+ cannot be honoured next
        # to the 4000-character capture cap anyway (§6: clamp with a warning, never trust).
        for bad in (-1, 201, 10_000, True):
            config, warnings = validate({"ai": {"inline_context_lines": bad}})
            self.assertEqual(config.ai.inline_context_lines, 10, repr(bad))
            self.assertTrue(
                any(w.startswith("ai.inline_context_lines") for w in warnings), repr(bad)
            )
        for good in (0, 10, 200):
            config, warnings = validate({"ai": {"inline_context_lines": good}})
            self.assertEqual(config.ai.inline_context_lines, good)
            self.assertEqual(warnings, [], repr(good))

    def test_inline_instruction_shape_keeps_useful_text_resets_noise(self):
        # A system prompt is prose: unicode stays, controls and emptiness do not. Reset target
        # is the SHIPPED instruction (the working sentence), never "" — an empty prompt is the
        # failure mode the field exists to prevent (§6: degrade to what works).
        good = "Ersetze nur den markierten Code."
        config, warnings = validate({"ai": {"inline_instruction": good}})
        self.assertEqual(config.ai.inline_instruction, good)
        self.assertEqual(warnings, [])
        for bad in ("", "   ", "has\x1bcontrol", "x" * 4001):
            config, warnings = validate({"ai": {"inline_instruction": bad}})
            self.assertNotEqual(config.ai.inline_instruction, "", bad[:16])
            self.assertTrue(
                config.ai.inline_instruction.startswith("You are a code editor."), bad[:16]
            )
            self.assertTrue(
                any(w.startswith("ai.inline_instruction") for w in warnings), bad[:16]
            )

    def test_ai_override_round_trip(self):
        config, _ = validate(
            {"ai": {"enabled": True, "base_url": "http://host.lan:11434", "model": "q:1"}}
        )
        saved = overrides_of(config)
        self.assertEqual(
            saved,
            {"ai": {"enabled": True, "base_url": "http://host.lan:11434", "model": "q:1"}},
        )
        restored, warnings = validate(saved)
        self.assertEqual(restored, config)
        self.assertEqual(warnings, [])

    def test_legacy_spellcheck_keys_still_migrate_with_the_section_alive(self):
        # B1 revived `ai` for real settings; the Phase A move stays correct: legacy spellcheck
        # keys leave the block for `editor`, and a real B1 key in the same block *stays* — the
        # migration and the revived section must not eat each other.
        config, warnings = validate(
            {"ai": {"spellcheck_enabled": True, "enabled": True, "model": "q:1"}}
        )
        self.assertTrue(config.editor.spellcheck, "legacy True moved and survived")
        self.assertTrue(config.ai.enabled, "the real key stayed where B1 put it")
        self.assertEqual(config.ai.model, "q:1")
        self.assertTrue(any(w.startswith("ai.spellcheck_enabled:") and "moved to" in w
                            for w in warnings))


class WorkspaceSectionTest(unittest.TestCase):
    """2026-12-01: the taskbar switcher's section — the §7 ANSI-16 rule in schema form.

    The shape check is *closed-list membership*, not contrast: every shipped default is a
    legible pair, the offered values are the sixteen names a terminal is proven to render, and
    the user is never blocked from an unreadable combination (he fixes his own pairs — the
    widget's bracket marker is what guarantees the state stays readable). settings.py stays
    textual-free; the parse proof lives here, at the seam between the schema's list and the
    framework that consumes it.
    """

    def test_defaults_are_the_promised_visible_pair(self):
        from nhsd.settings import ANSI_16_COLOURS, WorkspaceSettings

        config = default_config()
        self.assertEqual(config.workspace, WorkspaceSettings())
        self.assertTrue(config.workspace.show_switcher, "ON by default — the widget is the discovery")
        self.assertEqual(config.workspace.ws1_bg, "ansi_red")
        self.assertEqual(config.workspace.ws2_bg, "ansi_blue")
        for name in ("ws1_bg", "ws1_fg", "ws2_bg", "ws2_fg", "ws3_bg", "ws3_fg", "ws4_bg", "ws4_fg"):
            self.assertIn(getattr(config.workspace, name), ANSI_16_COLOURS)
        self.assertEqual(len(ANSI_16_COLOURS), 16, "the §7 promise is exactly sixteen names")

    def test_every_offered_name_is_a_colour_textual_parses(self):
        """The schema must not offer a name the painter cannot render (measured this pass: the
        documented `bright_black` spelling FAILS Textual 8.2.8's parse — `ansi_bright_black` is
        the ANSI-16 name; this pin makes that measurement permanent)."""
        from textual.color import Color

        from nhsd.settings import ANSI_16_COLOURS

        for name in ANSI_16_COLOURS:
            colour = Color.parse(name)
            self.assertIsNotNone(colour.ansi, f"{name} is not an ANSI-palette colour")

    def test_an_unknown_colour_name_resets_to_the_field_default_with_a_warning(self):
        config, warnings = validate({"workspace": {"ws1_bg": "chartreuse"}})
        self.assertEqual(config.workspace.ws1_bg, "ansi_red", "reset to *that field's* default")
        self.assertTrue(any(w.startswith("workspace.ws1_bg ") for w in warnings), warnings)

    def test_the_switcher_section_round_trips_and_is_flat(self):
        config, _ = validate({"workspace": {"show_switcher": False, "ws2_fg": "ansi_black"}})
        saved = overrides_of(config)
        self.assertEqual(saved, {"workspace": {"show_switcher": False, "ws2_fg": "ansi_black"}})
        restored, warnings = validate(saved)
        self.assertEqual(restored.workspace, config.workspace)
        self.assertEqual(warnings, [])
        for value in dataclasses.asdict(restored.workspace).values():
            self.assertNotIsInstance(value, (list, dict), "§6: scalars only")


class KeymapShapeTest(unittest.TestCase):
    """C1 (keybind rethink): `keys.map` is shape-validated, nothing more. The map must be an
    object of `"action id": "key"` string pairs — a well-shaped map is KEPT whole (it is what
    `shell/keymap.py` will hand to `App.set_keymap` after validation), anything else is refused
    LOUDLY by name and the default stands (§6: degrade, never brick, never silently). Whether an
    id is known, whether a key is wire-safe, whether two ids collide — semantic questions — were
    C2/C3 territory; C2 R7 landed them in the CONSUMER (`nhsd/shell/keymap.py`, tested by
    `tests/test_keymap.py`), and this schema deliberately still answers shape only."""

    def test_defaults_to_an_empty_map_and_ships_no_override(self):
        config = default_config()
        self.assertEqual(config.keys.map, {})
        self.assertEqual(overrides_of(config), {}, "an untouched keymap writes nothing (§6)")

    def test_valid_map_is_kept_whole_and_warns_nothing(self):
        # C2 retarget (named, shape only): the sample pairs were `open_app('files')` (its rail
        # died with R1) and `switch_workspace(0) -> alt+4` (R2 retired the family). The SCHEMA
        # still answers shape alone — that is this class's contract — but the example names ids
        # and keys the shipped registry actually has; the semantic verdict on them lives in
        # `shell/keymap.py`, exercised by `tests/test_keymap.py`.
        config, warnings = validate({"keys": {"map": {
            "close_active": "ctrl+x",
            "open_app('terminal')": "ctrl+g",
            "minimise_active": "ctrl+j",
        }}})
        self.assertEqual(
            config.keys.map,
            {"close_active": "ctrl+x", "open_app('terminal')": "ctrl+g",
             "minimise_active": "ctrl+j"},
        )
        self.assertEqual(warnings, [])

    def test_map_that_is_not_an_object_is_refused_loudly(self):
        for bad in ("ctrl+x", 5, ["close_active"], True):
            with self.subTest(bad=bad):
                config, warnings = validate({"keys": {"map": bad}})
                self.assertEqual(config.keys.map, {}, "a refused shape keeps the default")
                self.assertTrue(
                    any(w.startswith("keys.map: expected an object") for w in warnings),
                    f"refused without a word: {warnings}",
                )

    def test_section_that_is_not_an_object_is_refused(self):
        # `keys: 5` reaches the section machinery like any other bad section value (§6: the
        # warning names it, the defaults stand). A *string* `keys` is the validator's known
        # scalar-fallback hole, unchanged by C1 and named in the chunk report.
        config, warnings = validate({"keys": 5})
        self.assertEqual(config.keys.map, {})
        self.assertTrue(any(w.startswith("keys:") for w in warnings), warnings)

    def test_non_string_entries_are_refused_entry_by_entry(self):
        config, warnings = validate({"keys": {"map": {
            "good": "ctrl+x", "numeric": 5, "nested": {"a": "b"}, "listy": ["q"],
        }}})
        self.assertEqual(config.keys.map, {"good": "ctrl+x"}, "only well-shaped pairs survive")
        named = " ".join(warnings)
        self.assertIn("keys.map", named, warnings)
        self.assertTrue(len([w for w in warnings if w.startswith("keys.map:")]) >= 3, warnings)

    def test_map_round_trips_through_the_override_file(self):
        config, _ = validate({"keys": {"map": {"close_active": "ctrl+x"}}})
        saved = overrides_of(config)
        self.assertEqual(saved, {"keys": {"map": {"close_active": "ctrl+x"}}})
        restored, warnings = validate(saved)
        self.assertEqual(restored.keys.map, config.keys.map)
        self.assertEqual(warnings, [])

    def test_keys_registered_in_sections_and_config(self):
        # The same registration pin `ai` carries (§6: `SECTIONS` is the migration door, the
        # tree is `Config`; a section either file names that neither knows is dropped).
        from nhsd.settings import SECTIONS, KeymapSettings

        self.assertIn(KeymapSettings, SECTIONS)
        self.assertIn("keys", {f.name for f in dataclasses.fields(Config)})
        self.assertIn("keys", default_map())


class WindowSizeShapeTest(unittest.TestCase):
    """W1 (per-app default sizes): `window.sizes` is shape-validated, nothing more — by entry.

    The map is `app id -> "COLSxROWS"`. Shape only, per §6's shape-vs-meaning split: each value must
    read `digits x digits`, both >= 1 and at most the typo ceiling (`WINDOW_COLS_MAX` x
    `WINDOW_ROWS_MAX`), and each key a non-empty ASCII token (letters/digits/`-`/`_`, <=
    `WINDOW_SIZE_KEY_MAX_CHARS`). A bad entry is refused with a warning that names *that entry* while
    the good ones survive — one typo never drops the whole map (the `keys.map` entry-drop precedent).
    Membership is NOT checked (S3): the schema imports neither the registry nor the WM, so an id for
    an uninstalled app is silently inert (that is what makes a preset portable across machines). The
    real fitting — clamp to the screen, floor at the app minimum — is the WM's, at open (§4/§5)."""

    def test_defaults_to_an_empty_map_and_ships_no_override(self):
        config = default_config()
        self.assertEqual(config.window.sizes, {})
        self.assertEqual(overrides_of(config), {}, "an untouched config writes nothing (§6)")

    def test_empty_default_reproduces_todays_behaviour(self):
        # Adding the 14th section must not change what a fresh desktop persists or sees: the default
        # map carries an empty sizes dict, and validating an empty config yields it with no warnings.
        self.assertEqual(default_map()["window"], {"sizes": {}})
        config, warnings = validate({})
        self.assertEqual(config.window.sizes, {})
        self.assertEqual(warnings, [])

    def test_valid_map_is_kept_whole_and_warns_nothing(self):
        # including the exact ceiling and the 1x1 floor — both are legal config, not clamped here.
        config, warnings = validate({"window": {"sizes": {
            "terminal": "100x30",
            "files": "90x24",
            "control-panel": "80x22",
            "wide-app": f"{WINDOW_COLS_MAX}x{WINDOW_ROWS_MAX}",
            "tiny-app": "1x1",
        }}})
        self.assertEqual(config.window.sizes, {
            "terminal": "100x30", "files": "90x24", "control-panel": "80x22",
            "wide-app": f"{WINDOW_COLS_MAX}x{WINDOW_ROWS_MAX}", "tiny-app": "1x1",
        })
        self.assertEqual(warnings, [])

    def test_tiny_size_is_valid_config_the_schema_never_clamps_to_the_screen(self):
        # §5: "10x5" is legal config; `clamp_size` in the WM does the real-world fitting at open, and
        # the schema never touches the number (a schema clamp-to-screen would be a second, wrong one).
        config, warnings = validate({"window": {"sizes": {"files": "10x5"}}})
        self.assertEqual(config.window.sizes, {"files": "10x5"})
        self.assertEqual(warnings, [])

    def test_bad_value_shapes_are_refused_by_name_the_good_entry_survives(self):
        for bad in ("wide", "0x10", "100", "", "10x0", "x30", "10x",
                    f"{WINDOW_COLS_MAX + 1}x10", f"10x{WINDOW_ROWS_MAX + 1}",
                    "10X30", "1.5x2", "10x20x5", " 10x30", "x", "0x0"):
            with self.subTest(bad=bad):
                config, warnings = validate({"window": {"sizes": {"keep": "80x24", "app": bad}}})
                self.assertEqual(config.window.sizes, {"keep": "80x24"},
                                 "one bad line must not drop the whole map")
                named = " ".join(warnings)
                self.assertIn("window.sizes", named, warnings)
                self.assertIn(repr(bad), named, f"the refusal does not name the value {bad!r}: {named}")
                self.assertIn("'app'", named, f"the refusal does not name the entry: {named}")

    def test_one_bad_entry_does_not_poison_the_map(self):
        config, warnings = validate({"window": {"sizes": {
            "good1": "100x30", "bad1": "wide", "good2": "80x24", "bad2": "0x0",
        }}})
        self.assertEqual(config.window.sizes, {"good1": "100x30", "good2": "80x24"})
        # one named warning per refused entry, never one for the whole map
        self.assertEqual(len([w for w in warnings if w.startswith("window.sizes:")]), 2, warnings)

    def test_non_object_map_is_refused_loudly(self):
        for bad in ("100x30", 5, [1, 2], True, None):
            with self.subTest(bad=bad):
                config, warnings = validate({"window": {"sizes": bad}})
                self.assertEqual(config.window.sizes, {}, "a refused shape keeps the default")
                self.assertTrue(
                    any(w.startswith("window.sizes: expected an object") for w in warnings),
                    f"refused without a word: {warnings}",
                )

    def test_non_string_entries_are_refused_entry_by_entry(self):
        # A non-string value or key is dropped by the shared mapping branch (§6), with THIS field's
        # pair wording — not `keys.map`'s "action id" borrowed onto a sizes map.
        config, warnings = validate({"window": {"sizes": {
            "good": "80x24", "numeric": 5, "nested": {"a": "b"}, "listy": ["q"],
        }}})
        self.assertEqual(config.window.sizes, {"good": "80x24"}, "only string-valued pairs survive")
        named = " ".join(warnings)
        self.assertIn("window.sizes", named, warnings)
        self.assertIn('"app id": "COLSxROWS"', named, f"wrong pair wording: {named}")
        self.assertNotIn("action id", named, f"keys.map's wording leaked into window.sizes: {named}")
        self.assertTrue(len([w for w in warnings if w.startswith("window.sizes:")]) >= 3, warnings)

    def test_bad_app_id_keys_are_refused_by_name(self):
        for bad_id in ("", "has space", "uni\u00e9code", "a/b", "x" * (WINDOW_SIZE_KEY_MAX_CHARS + 1),
                       "tab\tkey"):
            with self.subTest(bad_id=bad_id):
                config, warnings = validate(
                    {"window": {"sizes": {bad_id: "100x30", "good": "80x24"}}}
                )
                self.assertEqual(config.window.sizes, {"good": "80x24"}, "the bad id is dropped alone")
                self.assertTrue(any("app id" in w for w in warnings), warnings)

    def test_unknown_app_id_is_accepted_silently_inert(self):
        # S3: no membership test — a size for an app not installed here is legal, portable config, and
        # it is silent at load. (The WM's non-read of an unlisted id is proven in `tests/test_wm.py`.)
        config, warnings = validate({"window": {"sizes": {"does-not-exist-anywhere": "120x40"}}})
        self.assertEqual(config.window.sizes, {"does-not-exist-anywhere": "120x40"})
        self.assertEqual(warnings, [], "an unlisted id must be silent, never nagged")

    def test_map_round_trips_through_the_override_file(self):
        config, _ = validate({"window": {"sizes": {"terminal": "100x30"}}})
        saved = overrides_of(config)
        self.assertEqual(saved, {"window": {"sizes": {"terminal": "100x30"}}})
        restored, warnings = validate(saved)
        self.assertEqual(restored.window.sizes, config.window.sizes)
        self.assertEqual(warnings, [])

    def test_validate_pair_is_the_shared_door_for_sizes(self):
        # One validator, both interactive doors (S7's preset round-trip rides exactly this).
        accepted, coerced, reason = validate_pair("window", "sizes", {"terminal": "100x30"})
        self.assertTrue(accepted)
        self.assertEqual(coerced, {"terminal": "100x30"})
        self.assertIsNone(reason)
        accepted, coerced, reason = validate_pair("window", "sizes", {"terminal": "wide"})
        self.assertFalse(accepted, "a bad entry refuses the pair at the interactive door (R2)")
        self.assertIsNone(coerced)
        self.assertIn("window.sizes", reason)
        self.assertIn("wide", reason, f"the reason must name the value: {reason}")

    def test_window_registered_in_sections_and_config(self):
        from nhsd.settings import SECTIONS, WindowSettings

        self.assertIn(WindowSettings, SECTIONS)
        self.assertIn("window", {f.name for f in dataclasses.fields(Config)})
        self.assertIn("window", default_map())


class BashrcOverrideShapeTest(unittest.TestCase):
    """BM3: `bashrc.overrides` is shape-validated, nothing more — by entry, mirroring W1's suite.

    The map is `preset id -> builder state` (seven `;`-joined pairs, ruling BM3-b). Shape only, per
    §6's split: the key must be one of the five shipped preset ids and the value must decode
    strictly, and each bad ENTRY is refused with a warning naming *that entry* while its siblings
    survive — the `keys.map`/`window.sizes` entry-drop rule, never the whole map for one typo. There
    is no user-named slot (§13 stays parked) and no template can be expressed, so nothing a hand
    edit can write is a PS1 value."""

    GOOD = ("userhost=1;path=1;dollar=1;colour=1;userhost_color=green;path_color=blue;"
            "dollar_color=default")

    def test_defaults_to_an_empty_map_and_ships_no_override(self):
        config = default_config()
        self.assertEqual(config.bashrc.overrides, {})
        self.assertEqual(overrides_of(config), {}, "an untouched config writes nothing (§6)")

    def test_empty_default_reproduces_todays_behaviour(self):
        # The 15th section must not change what a fresh desktop persists or sees: the default map
        # carries an empty overrides dict, and validating an empty config yields it warning-free.
        self.assertEqual(default_map()["bashrc"], {"overrides": {}})
        config, warnings = validate({})
        self.assertEqual(config.bashrc.overrides, {})
        self.assertEqual(warnings, [])

    def test_valid_map_is_kept_whole_and_warns_nothing(self):
        # All five slots at once, plus the `bright white` spelling with its space and colour off.
        config, warnings = validate({"bashrc": {"overrides": {
            "plain": self.GOOD,
            "userhost": self.GOOD,
            "twoline": "userhost=0;path=1;dollar=1;colour=1;userhost_color=default;"
                       "path_color=bright white;dollar_color=default",
            "color": "userhost=1;path=0;dollar=0;colour=0;userhost_color=default;"
                     "path_color=default;dollar_color=default",
            "slim": self.GOOD,
        }}})
        self.assertEqual(sorted(config.bashrc.overrides),
                         ["color", "plain", "slim", "twoline", "userhost"])
        self.assertEqual(warnings, [])

    def test_bad_value_shapes_are_refused_by_name_the_good_entry_survives(self):
        for bad in ("", "wide", "userhost=1", "userhost=true;path=1;dollar=1;colour=1;"
                    "userhost_color=green;path_color=blue;dollar_color=default",
                    "path=1;userhost=1;dollar=1;colour=1;userhost_color=green;path_color=blue;"
                    "dollar_color=default",
                    r"\w \$ ", "userhost=1;path=1;dollar=1;colour=1;userhost_color=Green;"
                               "path_color=blue;dollar_color=default",
                    "userhost=1;path=1;dollar=1;colour=1;userhost_color=neon;"
                    "path_color=blue;dollar_color=default",
                    "userhost=1;path=1;dollar=1;colour=1;userhost_color=green;path_color=blue;"
                    "dollar_color=default;extra=1"):
            with self.subTest(bad=bad):
                config, warnings = validate(
                    {"bashrc": {"overrides": {"plain": self.GOOD, "color": bad}}})
                self.assertEqual(config.bashrc.overrides, {"plain": self.GOOD},
                                 "one bad line must not drop the whole map")
                named = " ".join(warnings)
                self.assertIn("bashrc.overrides", named, warnings)
                self.assertIn(repr(bad), named, f"the refusal does not name the value {bad!r}: {named}")
                self.assertIn("'color'", named, f"the refusal does not name the entry: {named}")

    def test_one_bad_entry_does_not_poison_the_map(self):
        config, warnings = validate({"bashrc": {"overrides": {
            "plain": self.GOOD, "userhost": "wide", "slim": self.GOOD, "color": "userhost=1",
        }}})
        self.assertEqual(config.bashrc.overrides, {"plain": self.GOOD, "slim": self.GOOD})
        # one named warning per refused entry, never one for the whole map
        self.assertEqual(len([w for w in warnings if w.startswith("bashrc.overrides:")]), 2, warnings)

    def test_a_key_that_is_not_a_shipped_preset_id_is_refused_by_name(self):
        for bad_id in ("", "ghost", "my_prompt", "PLAIN", "plain ", "bashrc", "x" * 40):
            with self.subTest(bad_id=bad_id):
                config, warnings = validate(
                    {"bashrc": {"overrides": {bad_id: self.GOOD, "plain": self.GOOD}}})
                self.assertEqual(config.bashrc.overrides, {"plain": self.GOOD},
                                 "the bad id is dropped alone")
                named = " ".join(warnings)
                self.assertIn("not a shipped preset id", named,
                              f"the refusal must use the ruled wording: {named}")
                self.assertIn(repr(bad_id), named, warnings)

    def test_non_object_map_is_refused_loudly(self):
        for bad in (self.GOOD, 5, [1, 2], True, None):
            with self.subTest(bad=bad):
                config, warnings = validate({"bashrc": {"overrides": bad}})
                self.assertEqual(config.bashrc.overrides, {}, "a refused shape keeps the default")
                self.assertTrue(
                    any(w.startswith("bashrc.overrides: expected an object") for w in warnings),
                    f"refused without a word: {warnings}",
                )

    def test_non_string_entries_are_refused_entry_by_entry(self):
        # A non-string value or key is dropped by the shared mapping branch (§6), with THIS field's
        # pair wording — not `keys.map`'s "action id" or `window.sizes`' pair borrowed onto it.
        config, warnings = validate({"bashrc": {"overrides": {
            "plain": self.GOOD, "userhost": 5, "slim": {"a": "b"}, "twoline": ["q"],
        }}})
        self.assertEqual(config.bashrc.overrides, {"plain": self.GOOD},
                         "only string-valued pairs survive")
        named = " ".join(warnings)
        self.assertIn("bashrc.overrides", named, warnings)
        self.assertIn('"preset id": "builder-state"', named, f"wrong pair wording: {named}")
        self.assertNotIn("action id", named, f"keys.map's wording leaked: {named}")
        self.assertNotIn("COLSxROWS", named, f"window.sizes' wording leaked: {named}")
        self.assertTrue(len([w for w in warnings if w.startswith("bashrc.overrides:")]) >= 3, warnings)

    def test_map_round_trips_through_the_override_file(self):
        config, _ = validate({"bashrc": {"overrides": {"slim": self.GOOD}}})
        saved = overrides_of(config)
        self.assertEqual(saved, {"bashrc": {"overrides": {"slim": self.GOOD}}})
        restored, warnings = validate(saved)
        self.assertEqual(restored.bashrc.overrides, config.bashrc.overrides)
        self.assertEqual(warnings, [])

    def test_clearing_the_map_drops_the_section_from_the_file(self):
        # The Restore built-ins door writes an empty map; `overrides_of` omits a section that equals
        # its default, so the file goes back to not carrying `bashrc` at all — no `{}` litter.
        config, warnings = validate({"bashrc": {"overrides": {}}})
        self.assertEqual(config.bashrc.overrides, {})
        self.assertEqual(overrides_of(config), {})
        self.assertEqual(warnings, [])

    def test_validate_pair_is_the_shared_door_for_overrides(self):
        # One validator, both interactive doors (the Save door rides exactly this path).
        accepted, coerced, reason = validate_pair("bashrc", "overrides", {"plain": self.GOOD})
        self.assertTrue(accepted)
        self.assertEqual(coerced, {"plain": self.GOOD})
        self.assertIsNone(reason)
        accepted, coerced, reason = validate_pair("bashrc", "overrides", {"plain": "userhost=1"})
        self.assertFalse(accepted, "a bad entry refuses the pair at the interactive door (R2)")
        self.assertIsNone(coerced)
        self.assertIn("bashrc.overrides", reason)
        self.assertIn("userhost=1", reason, f"the reason must name the value: {reason}")
        accepted, coerced, reason = validate_pair("bashrc", "overrides", {"ghost": self.GOOD})
        self.assertFalse(accepted, "an unshipped id refuses the pair too")
        self.assertIn("not a shipped preset id", reason)

    def test_a_surviving_value_decodes_to_the_builders_own_state(self):
        # The schema's job ends at shape; this is the promise the app depends on: what survives is
        # decodable by the service, in the shape `_builder_state()` produces.
        from nhsd.services import bashrc

        config, warnings = validate({"bashrc": {"overrides": {"color": self.GOOD}}})
        self.assertEqual(warnings, [])
        state = bashrc.override_state_from_str(config.bashrc.overrides["color"])
        self.assertIsNotNone(state)
        self.assertTrue(bashrc.builder_template(**state))

    def test_bashrc_registered_in_sections_and_config(self):
        from nhsd.settings import BashrcSettings, SECTIONS

        self.assertIn(BashrcSettings, SECTIONS)
        self.assertIn("bashrc", {f.name for f in dataclasses.fields(Config)})
        self.assertIn("bashrc", default_map())


class TreeWidthSettingsTest(unittest.TestCase):
    """FILEBAR-1: the two tree-width caps share the `_bounded` clamp-and-warn door."""

    def test_defaults_are_the_shipped_caps(self):
        config = default_config()
        self.assertEqual(config.files.tree_width, 48)
        self.assertEqual(config.ide.tree_width, 36)

    def test_out_of_range_values_warn_and_reset_to_default(self):
        for section, default in (("files", 48), ("ide", 36)):
            for bad in (200, 3):
                with self.subTest(section=section, bad=bad):
                    config, warnings = validate({section: {"tree_width": bad}})
                    self.assertEqual(getattr(config, section).tree_width, default)
                    self.assertTrue(
                        any(w.startswith(f"{section}.tree_width") for w in warnings), warnings
                    )

    def test_bounds_and_round_trip_are_accepted(self):
        for section, values in (("files", (14, 48, 64)), ("ide", (18, 36, 64))):
            for good in values:
                with self.subTest(section=section, good=good):
                    config, warnings = validate({section: {"tree_width": good}})
                    self.assertEqual(getattr(config, section).tree_width, good)
                    self.assertEqual(
                        [w for w in warnings if f"{section}.tree_width" in w], []
                    )
        config, _ = validate({"files": {"tree_width": 40}, "ide": {"tree_width": 48}})
        saved = overrides_of(config)
        self.assertEqual(saved, {"files": {"tree_width": 40}, "ide": {"tree_width": 48}})
        restored, warnings = validate(saved)
        self.assertEqual(restored.files.tree_width, 40)
        self.assertEqual(restored.ide.tree_width, 48)
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
