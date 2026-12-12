"""The presets mechanism (P1 installer-wizard groundwork, 2026-12-09; +T1 theme membership;
+P3 export/import engine, doors' service surface).

Seven shapes, one per owner ruling cluster: the envelope reader (R8), consume-once by file
existence with the config service's own byte discipline (R7/R11), per-pair refusal semantics
(R2), the rule-refused fields (R3/R4), the structured `keys.map` value with its semantics left
at mount (R6), crash seams on both sides of the rename (R7 again), and the `__main__` seam
folding the summary into `config_warnings` (R9/R10). The eighth class is the T1 theme-membership
chunk (2026-12-09): the batch discovers installed theme names ONCE through the theme service's
own door, refuses a `theme.name` typo with a reason that names the problem and claims no
substitution, and skips the check — never fatal — when discovery answers empty or raises.
The P3 classes (2026-12-11) pin the batch engine's SHARED-ness (E-R1: boot runs through THE
engine once; import and boot of one file produce identical accepted/refused sets), the export
contract (E-R4: deterministic, native JSON, `ai.api_key` stripped, no invented exclusions),
the round trip (E-R7: the exported file, dropped at a fresh machine's pending path, lands an
equal config through the untouched boot path), and the door reader/path discipline (E-R5: same
envelope rules, named refusals, the user's file never retired, `~`/`~user` expansion).

Every test runs inside `XDGTestCase`'s throwaway state root: nothing here ever reads or writes
a real `~/.local/state/nhsd`, and the desktop itself is never started (the seam class patches
the app exactly the way `tests/test_cli.py::MainRunTest` does).
"""

from __future__ import annotations

import json
import os
import pwd
import unittest
from pathlib import Path
from unittest import mock

from nhsd import __main__ as nhsd_main
from nhsd.services import presets
from nhsd.services.config import ConfigService
from nhsd.settings import default_config, overrides_of
from nhsd.util import paths
from tests.helpers import XDGTestCase


class PresetsTestCase(XDGTestCase):
    """One home for the pending/report plumbing every class shares."""

    def write_pending(self, document=None, *, raw: bytes | None = None) -> Path:
        target = paths.presets_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        if raw is not None:
            target.write_bytes(raw)
        else:
            target.write_text(json.dumps(document), encoding="utf-8")
        return target

    def load_service(self) -> ConfigService:
        service = ConfigService()
        service.load()
        return service

    def report(self) -> dict:
        return json.loads(paths.presets_report_file().read_text(encoding="utf-8"))

    def summary(self, applied: int, refused: int) -> str:
        return (
            f"Presets: {applied} applied, {refused} refused — report: "
            f"{paths.presets_report_file()}"
        )

    def config_written(self) -> bool:
        return self.config_path().is_file()


class EnvelopeTest(PresetsTestCase):
    """R8: version 1 only, warn-and-ignore for the future, the comment slots stay silent."""

    def test_valid_batch_is_consumed_applied_and_reported(self):
        self.write_pending({"version": 1, "presets": [{"key": "theme.name", "value": "monokai"}]})
        service = self.load_service()
        lines = presets.apply_pending(service)
        self.assertEqual(service.config.theme.name, "monokai")
        self.assertFalse(paths.presets_file().exists(), "pending consumed by rename (R7)")
        self.assertTrue(paths.presets_applied_file().is_file())
        self.assertEqual(lines, [self.summary(1, 0)])
        report = self.report()
        self.assertEqual(report["version"], 1)
        self.assertEqual(report["applied"], [{"key": "theme.name", "value": "monokai"}])
        self.assertEqual(report["refused"], [])

    def test_versions_other_than_one_retire_the_batch_with_bytes_kept(self):
        cases = [
            {"version": 2, "presets": []},          # newer: never reinterpreted (marker refusal)
            {"version": "1", "presets": []},        # the right answer, spelled wrong
            {"version": True, "presets": []},       # bool is an int — still not a version
            {"presets": []},                        # no marker at all
        ]
        for document in cases:
            with self.subTest(version=document.get("version", "<missing>")):
                self.write_pending(document)
                lines = presets.apply_pending(self.load_service())
                corrupt = paths.presets_corrupt_file()
                self.assertTrue(corrupt.is_file(), "the bytes are kept, never deleted")
                self.assertEqual(
                    corrupt.read_bytes(),
                    json.dumps(document).encode("utf-8"),
                    "kept means kept — a rename, not a rewrite",
                )
                self.assertFalse(paths.presets_applied_file().exists())
                self.assertFalse(paths.presets_report_file().exists())
                self.assertFalse(self.config_written(), "zero writes on the refuse path")
                self.assertIn("version", lines[0])
                corrupt.unlink()  # fresh slate for the next case

    def test_presets_must_be_a_list(self):
        self.write_pending({"version": 1, "presets": "theme=monokai"})
        lines = presets.apply_pending(self.load_service())
        self.assertTrue(paths.presets_corrupt_file().is_file())
        self.assertIn("'presets' must be a list", lines[0])

    def test_non_object_envelope_retires(self):
        self.write_pending(raw=b"[1, 2, 3]")
        lines = presets.apply_pending(self.load_service())
        self.assertTrue(paths.presets_corrupt_file().is_file())
        self.assertIn("expected a JSON object", lines[0])
        self.assertFalse(self.config_written())

    def test_oversize_and_bad_utf8_and_nan_keep_bytes_write_nothing(self):
        oversize = json.dumps(
            {"version": 1, "presets": [], "_pad": "x" * presets.MAX_PRESETS_BYTES}
        ).encode("utf-8")
        self.write_pending(raw=oversize)
        lines = presets.apply_pending(self.load_service())
        self.assertIn("byte limit", lines[0])
        self.assertEqual(paths.presets_corrupt_file().read_bytes(), oversize)
        self.assertFalse(self.config_written())
        paths.presets_corrupt_file().unlink()
        self.write_pending(raw=b'{"version": 1, "presets": []}\xff\xfe')
        lines = presets.apply_pending(self.load_service())
        self.assertIn("not valid UTF-8", lines[0])
        self.assertTrue(paths.presets_corrupt_file().is_file())
        paths.presets_corrupt_file().unlink()
        # `json.loads` accepts NaN/Infinity literals; a settings value may not be one.
        self.write_pending(
            raw=b'{"version": 1, "presets": [{"key": "shell.clock_seconds", "value": NaN}]}'
        )
        lines = presets.apply_pending(self.load_service())
        self.assertIn("NaN", lines[0])
        self.assertTrue(paths.presets_corrupt_file().is_file())
        self.assertFalse(self.config_written())

    def test_unknown_top_level_keys_warn_and_ignore_the_comment_slots_say_nothing(self):
        self.write_pending(
            {
                "version": 1,
                "_comment": "written by the wizard rehearsal",
                "exported_by": "install-wizard v2",
                "presets": [{"key": "theme.name", "value": "monokai"}],
            }
        )
        service = self.load_service()
        lines = presets.apply_pending(service)
        self.assertEqual(service.config.theme.name, "monokai")  # the batch still lands (R8)
        self.assertEqual(lines, [self.summary(1, 0)])           # one summary notification
        notes = self.report()["notes"]
        self.assertIn("presets: unknown top-level key 'exported_by' (ignored)", notes)
        self.assertFalse(any("_comment" in note for note in notes), "§6 comment slot, silent")


class ApplyOnceTest(PresetsTestCase):
    """R7's ordering, with the byte-shape assertions `ConfigSaveTest` pins for the file."""

    def test_whole_batch_lands_in_one_save_and_only_overrides(self):
        self.write_pending(
            {
                "version": 1,
                "presets": [
                    {"key": "shell.workspaces", "value": 4},
                    {"key": "terminal.min_cols", "value": 100},
                    {"key": "ai.enabled", "value": True},
                ],
            }
        )
        service = self.load_service()
        with mock.patch.object(service, "save", wraps=service.save) as save:
            presets.apply_pending(service)
        self.assertEqual(save.call_count, 1, "ONE save for the whole set (R7)")
        written = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertEqual(
            written,
            {
                "ai": {"enabled": True},
                "shell": {"workspaces": 4},
                "terminal": {"min_cols": 100},
            },
        )
        raw = self.config_path().read_text(encoding="utf-8")
        self.assertTrue(raw.endswith("\n"))
        self.assertIn('\n  "ai"', raw, "indent=2 and sort_keys, §6's writer flags")

    def test_a_batch_applies_once_never_twice(self):
        self.write_pending({"version": 1, "presets": [{"key": "shell.workspaces", "value": 3}]})
        lines = presets.apply_pending(self.load_service())
        self.assertEqual(lines, [self.summary(1, 0)])
        # Next boot, same disk state: consumed means consumed — no lines, no second save.
        again = ConfigService()
        again.load()
        with mock.patch.object(again, "save", wraps=again.save) as save:
            second = presets.apply_pending(again)
        self.assertEqual(second, [])
        save.assert_not_called()
        self.assertEqual(again.config.shell.workspaces, 3, "the saved file, not a re-apply")

    def test_state_files_are_owner_only_and_no_temp_is_left_behind(self):
        self.write_pending({"version": 1, "presets": [{"key": "shell.workspaces", "value": 3}]})
        # The wizard's file arrives with an arbitrary mode; the after-state names are 0600 (R11).
        paths.presets_file().chmod(0o644)
        presets.apply_pending(self.load_service())
        for name in (paths.presets_applied_file(), paths.presets_report_file()):
            self.assertEqual(oct(name.stat().st_mode & 0o777), oct(0o600), str(name))
        left = sorted(p.name for p in paths.user_state_dir().iterdir())
        self.assertEqual(left, ["presets-report.json", "presets.applied.json"])

    def test_empty_batch_is_consumed_without_touching_the_config(self):
        self.write_pending({"version": 1, "presets": []})
        service = self.load_service()
        with mock.patch.object(service, "save", wraps=service.save) as save:
            lines = presets.apply_pending(service)
        save.assert_not_called()
        self.assertEqual(lines, [self.summary(0, 0)])
        self.assertFalse(paths.presets_file().exists())
        self.assertFalse(self.config_written(), "nothing to save means no file appears")
        self.assertEqual(self.report()["applied"], [])

    def test_the_summary_names_counts_and_the_report_path(self):
        self.write_pending(
            {
                "version": 1,
                "presets": [
                    {"key": "theme.name", "value": "monokai"},
                    {"key": "editor.soft_wrap", "value": True},
                    {"key": "shell.workspaces", "value": 99},  # refused: out of range
                ],
            }
        )
        lines = presets.apply_pending(self.load_service())
        self.assertEqual(lines[0], self.summary(2, 1))


class RefusalSkipTest(PresetsTestCase):
    """R2: reject-on-warning verbatim; a bad pair skips alone; R8's strict names; R4's legacy."""

    def test_out_of_range_refuses_with_the_verbatim_warning_and_the_default_stands(self):
        self.write_pending({"version": 1, "presets": [{"key": "shell.workspaces", "value": 9}]})
        service = self.load_service()
        with mock.patch.object(service, "save", wraps=service.save) as save:
            presets.apply_pending(service)
        self.assertEqual(service.config.shell.workspaces, 2)  # not 9, not clamped to 4 (R2)
        save.assert_not_called()
        self.assertFalse(self.config_written(), "an all-refused batch writes no config")
        refused = self.report()["refused"]
        self.assertEqual(
            refused,
            [
                {
                    "key": "shell.workspaces",
                    "value": 9,
                    "reason": "shell.workspaces must be between 1 and 4; reset to 2",
                }
            ],
        )

    def test_wrong_type_refuses_with_the_verbatim_warning(self):
        self.write_pending({"version": 1, "presets": [{"key": "theme.name", "value": 5}]})
        presets.apply_pending(self.load_service())
        refused = self.report()["refused"]
        self.assertEqual(refused[0]["reason"], "theme.name: expected a string, got 5")
        self.assertEqual(refused[0]["value"], 5, "the raw value, verbatim, in the report (R9)")

    def test_strict_pair_names_refused_good_pairs_still_apply(self):
        self.write_pending(
            {
                "version": 1,
                "presets": [
                    {"key": "theme"},                       # no dot at all
                    {"key": "theme.name.extra"},            # deeper than section.key
                    {"key": ".name"},                       # empty section
                    {"key": "theme."},                      # empty key
                    {"key": "nope.name"},                    # not a Config field
                    {"key": 123},                            # not a string
                    {"key": "editor.soft_wrap"},             # no value member
                    "theme.name=monokai",                    # not even an object
                    {"key": "theme.name", "value": "monokai"},  # the one good pair
                ],
            }
        )
        service = self.load_service()
        lines = presets.apply_pending(service)
        self.assertEqual(service.config.theme.name, "monokai", "one bad row never eats the batch")
        self.assertEqual(lines, [self.summary(1, 8)])
        refused = self.report()["refused"]
        reasons = {str(row["key"]): row["reason"] for row in refused}
        self.assertIn("one dot", reasons["theme"])
        self.assertIn("one dot", reasons["theme.name.extra"])
        self.assertIn("one dot", reasons[".name"])
        self.assertIn("one dot", reasons["theme."])
        self.assertIn("is not a config section", reasons["nope.name"])
        self.assertIn("non-empty string", reasons["123"])
        self.assertIn('"value"', reasons["editor.soft_wrap"])
        self.assertTrue(any("object" in reason for reason in reasons.values()))

    def test_legacy_ai_spellcheck_names_are_refused_and_the_new_spelling_is_named(self):
        self.write_pending(
            {
                "version": 1,
                "presets": [
                    {"key": "ai.spellcheck_enabled", "value": True},
                    {"key": "ai.spellcheck_language", "value": "en_AU"},
                ],
            }
        )
        service = self.load_service()
        presets.apply_pending(service)
        self.assertFalse(service.config.editor.spellcheck)  # R4: refused, never migrated
        self.assertEqual(service.config.editor.spellcheck_dictionary, "auto")
        refused = self.report()["refused"]
        self.assertEqual(len(refused), 2)
        self.assertIn("editor.spellcheck", refused[0]["reason"])
        self.assertIn("editor.spellcheck_dictionary", refused[1]["reason"])

    def test_comment_slots_are_legal_and_silent_pair_members(self):
        self.write_pending(
            {
                "version": 1,
                "_why": "rehearsal batch",
                "presets": [
                    {"key": "_note", "value": "the wizard's line about this batch"},
                    {"key": "theme.name", "value": "nhsd-day", "_hint": "click to taste"},
                ],
            }
        )
        service = self.load_service()
        lines = presets.apply_pending(service)
        self.assertEqual(service.config.theme.name, "nhsd-day")
        self.assertEqual(lines, [self.summary(1, 0)])
        report = self.report()
        self.assertEqual(report["refused"], [])
        self.assertEqual(report["notes"], [], "underscore slots never warn (R8)")


class ThemeMembershipTest(PresetsTestCase):
    """T1 (2026-12-09): R2's reject-on-warning now covers `theme.name` MEMBERSHIP.

    The owner-confirmed live scenario was a batch carrying the typo `nhs-night` (one short of
    `nhsd-night`) that applied truthfully as "1 applied" and then only the LOADER warned and
    rendered the default — leaving the phantom name in config.json. The presets door refuses
    it now, with the discovered list arriving through the same shared validator the panel
    calls (T-R1/T-R3), and an empty or raising discovery degrades to the old shape-only
    behaviour instead of refusing every theme pair (T-R2, degrade-never-brick).
    """

    def test_the_live_typo_scenario_nhs_night_is_refused_and_named(self):
        # No patching: the real built-in directory is the data-at-source list the desktop
        # actually paints from, and `nhs-night` is not in it.
        self.write_pending({"version": 1, "presets": [{"key": "theme.name", "value": "nhs-night"}]})
        service = self.load_service()
        with mock.patch.object(service, "save", wraps=service.save) as save:
            lines = presets.apply_pending(service)
        save.assert_not_called()
        self.assertEqual(service.config.theme.name, "nhsd-night", "the default stands (R2)")
        self.assertEqual(lines, [self.summary(0, 1)], "truthfully refused, never '1 applied'")
        self.assertEqual(
            self.report()["refused"],
            [
                {
                    "key": "theme.name",
                    "value": "nhs-night",
                    "reason": "theme.name: 'nhs-night' is not a known theme",
                }
            ],
        )
        self.assertFalse(self.config_written(), "an all-refused batch writes no config")

    def test_a_discovered_theme_applies_and_a_typo_skips_alone(self):
        # Data at its source a second way: a USER theme file planted in the sandbox config dir
        # is discovered by the batch exactly as the panel dropdown sees it (§6 themes-as-files).
        themes = paths.user_config_dir() / "themes"
        themes.mkdir(parents=True, exist_ok=True)
        (themes / "batch-test.json").write_text(
            json.dumps({"name": "batch-test", "dark": True, "colors": {"primary": "#66D9EF"}}),
            encoding="utf-8",
        )
        self.write_pending(
            {
                "version": 1,
                "presets": [
                    {"key": "theme.name", "value": "nhs-night"},  # the typo, refused alone
                    {"key": "theme.name", "value": "batch-test"},  # discovered, applied last-wins
                ],
            }
        )
        service = self.load_service()
        lines = presets.apply_pending(service)
        self.assertEqual(service.config.theme.name, "batch-test")
        self.assertEqual(lines, [self.summary(1, 1)])
        written = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertEqual(written, {"theme": {"name": "batch-test"}}, "no phantom ever lands")

    def test_empty_discovery_skips_the_membership_check(self):
        # T-R2: a missing or empty theme directory answers with NO names; membership must not
        # fire on nothing, or every theme pair becomes a refusal. Shape still decides, and the
        # loader's fallback (`services/theme.py::ThemeService.resolve`) stays the safety net —
        # the value persists today's way, exactly the hand-edit behaviour T-R4 keeps.
        self.write_pending({"version": 1, "presets": [{"key": "theme.name", "value": "nhs-night"}]})
        service = self.load_service()
        with mock.patch("nhsd.services.theme.ThemeService.names", return_value=()):
            lines = presets.apply_pending(service)
        self.assertEqual(lines, [self.summary(1, 0)], "no discovery basis means no refusal")
        self.assertEqual(service.config.theme.name, "nhs-night")
        written = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertEqual(written, {"theme": {"name": "nhs-night"}})

    def test_discovery_failure_degrades_to_skip_never_fatal(self):
        # A raising discovery (unreadable tree, future service bug) must cost the batch nothing:
        # P1's never-fatal contract plus T-R2's skip, one path.
        self.write_pending(
            {
                "version": 1,
                "presets": [
                    {"key": "theme.name", "value": "nhs-night"},
                    {"key": "shell.workspaces", "value": 4},
                ],
            }
        )
        service = self.load_service()
        with mock.patch(
            "nhsd.services.theme.ThemeService.names",
            side_effect=OSError("theme directory unreadable"),
        ):
            lines = presets.apply_pending(service)
        self.assertFalse(any("unexpected failure" in line for line in lines), lines)
        self.assertEqual(lines, [self.summary(2, 0)], "both pairs carry on, membership skipped")
        self.assertEqual(service.config.theme.name, "nhs-night")


class ReservedFieldRefusalTest(PresetsTestCase):
    """R3 and R4: fields refused BY RULE, before the validator — a valid shape is no door."""

    def test_ai_api_key_refused_by_rule_even_in_the_valid_shape(self):
        self.write_pending(
            {
                "version": 1,
                "presets": [
                    {"key": "ai.api_key", "value": "sk-ReadablyValidSingleLineASCII"},
                    {"key": "theme.name", "value": "monokai"},
                ],
            }
        )
        service = self.load_service()
        presets.apply_pending(service)
        self.assertIsNone(service.config.ai.api_key, "the reserved shape stays untouched (R3)")
        refused = self.report()["refused"]
        self.assertEqual(len(refused), 1)
        self.assertEqual(refused[0]["key"], "ai.api_key")
        self.assertTrue("§9" in refused[0]["reason"] or "keyring" in refused[0]["reason"])
        written = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertEqual(written, {"theme": {"name": "monokai"}}, "no key ever reaches the file")

    def test_launcher_terminal_mode_refused_named_while_terminal_mode_applies(self):
        self.write_pending(
            {
                "version": 1,
                "presets": [
                    {"key": "launcher.terminal_mode", "value": "line"},
                    {"key": "terminal.mode", "value": "line"},
                ],
            }
        )
        service = self.load_service()
        presets.apply_pending(service)
        refused = self.report()["refused"]
        self.assertEqual([row["key"] for row in refused], ["launcher.terminal_mode"])
        self.assertIn("mirror", refused[0]["reason"])
        self.assertIn("terminal.mode", refused[0]["reason"])
        written = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertEqual(written, {"terminal": {"mode": "line"}}, "no launcher block (R4)")
        reloaded = ConfigService().load()
        self.assertEqual(reloaded.launcher.terminal_mode, "line", "the mirror re-arms at load")


class KeysMapRoundTripTest(PresetsTestCase):
    """R6: the map travels as a structured dict; shape at apply, semantics stay at mount."""

    def test_apply_path_and_hand_edited_file_reach_byte_identical_config(self):
        mapping = {"cycle_windows(1)": "ctrl+shift+right", "open_app('files')": "alt+f"}
        self.write_pending(
            {"version": 1, "presets": [{"key": "keys.map", "value": mapping}]}
        )
        presets.apply_pending(self.load_service())
        via_presets = self.config_path().read_text(encoding="utf-8")
        # The hand-edit leg: same values, the service's own save, no presets machinery.
        paths.presets_applied_file().unlink()
        paths.presets_report_file().unlink()
        self.config_path().unlink()
        service = ConfigService()
        service.load()
        service.config.keys.map = dict(mapping)
        self.assertTrue(service.save())
        self.assertEqual(via_presets, self.config_path().read_text(encoding="utf-8"))

    def test_wire_unsafe_entry_survives_apply_and_is_refused_at_mount_unchanged(self):
        self.write_pending(
            {
                "version": 1,
                "presets": [{"key": "keys.map", "value": {"close_active": "super+x"}}],
            }
        )
        service = self.load_service()
        presets.apply_pending(service)
        self.assertEqual(service.config.keys.map, {"close_active": "super+x"})  # R6 at apply
        written = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertEqual(written, {"keys": {"map": {"close_active": "super+x"}}})
        # The mount-time answer stays `shell/keymap`'s alone — not moved, not duplicated:
        from nhsd.shell.keymap import load_keymap

        accepted, notes = load_keymap(service.config.keys.map)
        self.assertEqual(accepted, {})
        self.assertTrue(any("super+x" in note for note in notes), notes)

    def test_malformed_map_refused_at_apply_with_the_verbatim_shape_warning(self):
        self.write_pending(
            {"version": 1, "presets": [{"key": "keys.map", "value": {"a": 5}}]}
        )
        service = self.load_service()
        presets.apply_pending(service)
        self.assertEqual(service.config.keys.map, {}, "the default stands (R2)")
        refused = self.report()["refused"]
        self.assertEqual(
            refused[0]["reason"],
            'keys.map: entries must be "action id": "key" strings; entry \'a\' ignored',
        )
        self.assertFalse(self.config_written())


class WindowSizeRoundTripTest(PresetsTestCase):
    """W1/S7: `window.sizes` rides the presets engine with ZERO edits to it — the same three claims
    `KeysMapRoundTripTest` proves for `keys.map`. R8's strict parse accepts the section the moment
    `Config` has it (`CONFIG_SECTIONS` is derived from the schema), the batch engine already carries
    `dict[str, str]` values, and per-entry shape refusal comes from the ONE shared validator
    (`validate_pair` → `settings._sanitise`), so the report line is verbatim, never a second copy."""

    def test_apply_path_and_hand_edited_file_reach_byte_identical_config(self):
        sizes = {"terminal": "100x30", "files": "90x24"}
        self.write_pending(
            {"version": 1, "presets": [{"key": "window.sizes", "value": sizes}]}
        )
        presets.apply_pending(self.load_service())
        via_presets = self.config_path().read_text(encoding="utf-8")
        # The hand-edit leg: same values, the service's own save, no presets machinery.
        paths.presets_applied_file().unlink()
        paths.presets_report_file().unlink()
        self.config_path().unlink()
        service = ConfigService()
        service.load()
        service.config.window.sizes = dict(sizes)
        self.assertTrue(service.save())
        self.assertEqual(via_presets, self.config_path().read_text(encoding="utf-8"))

    def test_unknown_app_id_survives_apply_and_persists_verbatim(self):
        # S3 through presets: the schema does not check membership, so a size for an app that is not
        # on this box applies cleanly and lands in the file unchanged — which is what lets a preset
        # carry solaris's apps to lesath without the import refusing them. (The next box's WM simply
        # ignores the id it has no window for; that inertness is proven in `tests/test_wm.py`.)
        self.write_pending({
            "version": 1,
            "presets": [{"key": "window.sizes", "value": {"ghost-app": "120x40"}}],
        })
        service = self.load_service()
        presets.apply_pending(service)
        self.assertEqual(service.config.window.sizes, {"ghost-app": "120x40"})
        written = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertEqual(written, {"window": {"sizes": {"ghost-app": "120x40"}}})
        self.assertEqual(self.report()["refused"], [], "an unlisted id is never a refusal")

    def test_bad_entry_shape_is_refused_at_apply_with_the_verbatim_shape_warning(self):
        # A well-shaped string that fails the VALUE shape is refused entry-by-entry by the schema, and
        # that named warning is the report's reason verbatim (R2). One bad entry refuses the whole
        # pair at an interactive door, so the default stands and nothing is written.
        self.write_pending({
            "version": 1,
            "presets": [{"key": "window.sizes", "value": {"terminal": "wide"}}],
        })
        service = self.load_service()
        presets.apply_pending(service)
        self.assertEqual(service.config.window.sizes, {}, "the default stands (R2)")
        refused = self.report()["refused"]
        self.assertEqual(
            refused[0]["reason"],
            "window.sizes: size 'wide' for 'terminal' must be COLSxROWS of at least 1x1 and "
            "at most 512x256 (e.g. 100x30); entry ignored",
        )
        self.assertFalse(self.config_written())


class CrashMidApplyTest(PresetsTestCase):
    """R7's failure algebra: the rename is the commit point; both sides are tested."""

    def test_crash_before_rename_leaves_the_batch_pending(self):
        self.write_pending({"version": 1, "presets": [{"key": "shell.workspaces", "value": 3}]})
        service = self.load_service()
        with mock.patch("nhsd.services.presets.os.replace", side_effect=OSError(28, "No space")):
            lines = presets.apply_pending(service)
        self.assertIn("stays pending", lines[0])
        self.assertTrue(paths.presets_file().is_file(), "not consumed, not lost")
        self.assertFalse(paths.presets_applied_file().exists())
        self.assertFalse(self.config_written())
        self.assertEqual(service.config.shell.workspaces, 2, "nothing was applied either")
        # The next boot, working disk: the same batch applies normally.
        lines = presets.apply_pending(self.load_service())
        self.assertEqual(lines, [self.summary(1, 0)])
        self.assertEqual(ConfigService().load().shell.workspaces, 3)

    def test_crash_after_rename_never_double_applies(self):
        self.write_pending({"version": 1, "presets": [{"key": "shell.workspaces", "value": 3}]})
        service = self.load_service()
        with mock.patch.object(
            service, "save", side_effect=RuntimeError("simulated crash mid-apply")
        ):
            lines = presets.apply_pending(service)
        self.assertIn("unexpected failure", lines[0])
        self.assertFalse(paths.presets_file().exists())
        self.assertTrue(paths.presets_applied_file().is_file(), "the rename was the commit")
        self.assertFalse(paths.presets_report_file().exists())
        self.assertFalse(self.config_written())
        # Next boot: one named notification, zero re-applies, and the report marks it handled.
        next_service = self.load_service()
        lines = presets.apply_pending(next_service)
        self.assertEqual(len(lines), 1)
        self.assertIn("presets.applied.json", lines[0])
        self.assertIn("NOT re-applied", lines[0])
        self.assertEqual(next_service.config.shell.workspaces, 2, "defaults stand")
        self.assertFalse(self.config_written())
        self.assertTrue(self.report()["interrupted"])
        # And a third boot stays silent: the note fires exactly once (R7).
        self.assertEqual(presets.apply_pending(self.load_service()), [])

    def test_crash_after_save_before_report_stores_values_but_never_reapplies(self):
        self.write_pending({"version": 1, "presets": [{"key": "shell.workspaces", "value": 3}]})
        service = self.load_service()
        real_save = service.save

        def saved_then_died(*args, **kwargs):
            ok = real_save(*args, **kwargs)
            raise RuntimeError("simulated power cut before the report")

        with mock.patch.object(service, "save", side_effect=saved_then_died):
            lines = presets.apply_pending(service)
        self.assertIn("unexpected failure", lines[0])
        self.assertEqual(json.loads(self.config_path().read_text(encoding="utf-8")),
                         {"shell": {"workspaces": 3}}, "the whole set landed or none did")
        self.assertFalse(paths.presets_report_file().exists())
        # Next boot names the interruption once; the stored config is simply the stored config.
        lines = presets.apply_pending(self.load_service())
        self.assertIn("presets.applied.json", lines[0])
        self.assertEqual(ConfigService().load().shell.workspaces, 3, "read back, not re-applied")


class MainSeamTest(PresetsTestCase):
    """R10/R9 through `main()`, with the app patched exactly like `MainRunTest` does."""

    def patched_app(self):
        return mock.patch("nhsd.app.NhsdApp")

    def test_main_consumes_pending_before_the_app_is_built_and_folds_the_summary(self):
        self.write_pending(
            {
                "version": 1,
                "presets": [
                    {"key": "terminal.min_cols", "value": 100},
                    {"key": "shell.workspaces", "value": 4},
                ],
            }
        )
        with self.patched_app() as app_class:
            code = nhsd_main.main([])
        self.assertEqual(code, 0)
        config = app_class.call_args[0][0]
        self.assertEqual(
            (config.terminal.min_cols, config.shell.workspaces), (100, 4),
            "applied pre-run: RESTART-tagged knobs are honoured from boot (R10)",
        )
        warnings = app_class.call_args[1]["config_warnings"]
        self.assertIn(self.summary(2, 0), warnings)
        self.assertTrue(paths.presets_applied_file().is_file())
        self.assertFalse(paths.presets_file().exists())

    def test_main_without_a_batch_carries_no_preset_lines_and_writes_no_state(self):
        with self.patched_app() as app_class:
            code = nhsd_main.main([])
        self.assertEqual(code, 0)
        warnings = app_class.call_args[1]["config_warnings"]
        self.assertFalse(any("Presets:" in warning for warning in warnings), warnings)
        for name in (
            paths.presets_file(),
            paths.presets_applied_file(),
            paths.presets_report_file(),
            paths.presets_corrupt_file(),
        ):
            self.assertFalse(name.exists(), f"{name.name} appeared from nowhere")


class BatchEngineSharedTest(PresetsTestCase):
    """P3 E-R1: ONE batch engine — boot keeps its consume-once wrapper, the door shares it.

    A second envelope parser or a second validator anywhere is the failure this chunk exists
    to prevent, so the shared-ness is pinned two ways: boot provably runs through the public
    engine (`apply_pending` → one `apply_pairs` call), and the same file through the boot path
    and through the door path (`read_batch` + `apply_pairs` on a fresh default Config) yields
    IDENTICAL accepted/refused sets — same keys, same coerced values, same reasons.
    """

    BATCH = {
        "version": 1,
        "presets": [
            {"key": "theme.name", "value": "monokai"},
            {"key": "shell.workspaces", "value": 9},  # out of range: R2 refusal
            {"key": "ai.api_key", "value": "sk-ReadableLooking"},  # R3 rule refusal
            {"key": "launcher.terminal_mode", "value": "line"},  # R4 mirror refusal
            {"key": "keys.map", "value": {"close_active": "ctrl+shift+x"}},  # accepted dict
            {"key": "nope.here", "value": 1},  # section not in the schema
            {"key": "editor.soft_wrap"},  # no value member
            "theme.name=monokai",  # not an object at all
        ],
    }

    def test_boot_applies_through_the_shared_engine_exactly_once(self):
        self.write_pending(self.BATCH)
        service = self.load_service()
        with mock.patch.object(presets, "apply_pairs", wraps=presets.apply_pairs) as engine:
            presets.apply_pending(service)
        self.assertEqual(engine.call_count, 1, "the boot wrapper calls THE engine — no second copy")

    def test_import_and_boot_of_the_same_file_produce_identical_sets(self):
        pending = self.write_pending(self.BATCH)
        copy = self.env_root / "door-copy.json"
        copy.write_bytes(pending.read_bytes())  # byte-identical batch, two doors
        presets.apply_pending(self.load_service())
        report = self.report()
        boot_applied = {row["key"]: row["value"] for row in report["applied"]}
        boot_refused = {row["key"]: row["value"] for row in report["refused"]}
        entries, fatal, notes = presets.read_batch(copy)
        self.assertIsNone(fatal)
        applied, refused, _pair_notes = presets.apply_pairs(entries, default_config())
        self.assertEqual({row["key"]: row["value"] for row in applied}, boot_applied)
        self.assertEqual({row["key"]: row["value"] for row in refused}, boot_refused)
        # The refusal REASONS are the engine's own, verbatim in both doors (one validator):
        report_reasons = {row["key"]: row["reason"] for row in report["refused"]}
        engine_reasons = {row["key"]: row["reason"] for row in refused}
        self.assertEqual(engine_reasons, report_reasons)


class ExportEnvelopeTest(PresetsTestCase):
    """E-R4: the export is the current desktop honestly — one stripped field, no invented list."""

    def source(self) -> ConfigService:
        service = self.load_service()
        cfg = service.config
        cfg.theme.name = "monokai"
        cfg.shell.workspaces = 4
        cfg.ai.enabled = True
        cfg.keys.map = {"close_active": "ctrl+shift+x"}
        cfg.ai.api_key = "sk-HandCarried"  # a hand-edited config CAN carry it; boot keeps it
        service.save()
        return self.load_service()  # the source machine's own boot parity

    def test_envelope_is_version_one_deterministic_and_native_json(self):
        service = self.source()
        envelope = presets.export_envelope(service.config)
        self.assertEqual(envelope["version"], presets.PRESETS_VERSION)
        keys = [pair["key"] for pair in envelope["presets"]]
        self.assertEqual(keys, sorted(keys), "deterministic order (E-R4)")
        self.assertEqual(presets.export_envelope(service.config), envelope, "two exports identical")
        by_key = {pair["key"]: pair["value"] for pair in envelope["presets"]}
        self.assertIs(by_key["ai.enabled"], True, "native JSON bool, not a string")
        self.assertEqual(by_key["shell.workspaces"], 4)
        self.assertEqual(by_key["keys.map"], {"close_active": "ctrl+shift+x"}, "structured dict")

    def test_ai_api_key_is_stripped_even_though_the_config_carries_it(self):
        service = self.source()
        self.assertEqual(overrides_of(service.config)["ai"]["api_key"], "sk-HandCarried")
        envelope = presets.export_envelope(service.config)
        keys = {pair["key"] for pair in envelope["presets"]}
        self.assertNotIn("ai.api_key", keys, "E-R4's ONE exception is enforced here")
        self.assertNotIn(presets.EXPORT_STRIPPED, keys)
        carried = [pair for pair in envelope["presets"] if pair["key"].startswith("ai.")]
        self.assertEqual(len(carried), len(overrides_of(service.config)["ai"]) - 1,
                         "exactly one ai field fewer: the secret, nothing else (E-R4)")

    def test_no_other_field_is_excluded_the_mirror_rides_and_the_engine_refuses_it(self):
        # E-R4 forbids invented exclusion lists: `launcher.terminal_mode` is a real override
        # after a boot, so the export carries it — and the shared engine refuses it exactly as
        # boot does (R4), naming the mirror. Review-at-import is the human check, not a policy.
        service = self.load_service()
        service.config.terminal.mode = "line"
        service.save()
        fresh = self.load_service()  # `_sanitise` re-arms the mirror at this load
        pairs = presets.export_envelope(fresh.config)["presets"]
        keys = {pair["key"] for pair in pairs}
        self.assertIn("launcher.terminal_mode", keys)
        applied, refused, _notes = presets.apply_pairs(list(pairs), default_config())
        self.assertEqual([row["key"] for row in refused], ["launcher.terminal_mode"])
        self.assertIn("terminal.mode", refused[0]["reason"])


class ExportWriteTest(PresetsTestCase):
    """E-R5 write discipline: atomic, 0600, parents created 0700 (the wizard's rule), no temp."""

    def test_write_lands_private_and_creates_a_missing_parent(self):
        service = self.load_service()
        service.config.theme.name = "monokai"
        target = self.env_root / "fresh-dir" / "carried.json"
        count, failure = presets.write_export(service.config, target)
        self.assertIsNone(failure)
        self.assertEqual(count, 1)
        self.assertEqual(oct(target.stat().st_mode & 0o777), oct(0o600))
        self.assertEqual(oct(target.parent.stat().st_mode & 0o777), oct(0o700))
        self.assertEqual(sorted(p.name for p in target.parent.iterdir()), ["carried.json"],
                         "the atomic writer leaves no temp behind")
        document = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(document["version"], 1)
        self.assertTrue(target.read_text(encoding="utf-8").endswith("\n"), "§6's trailing newline")

    def test_an_impossible_target_is_a_named_failure_never_a_raise(self):
        blocker = self.env_root / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        service = self.load_service()
        count, failure = presets.write_export(service.config, blocker / "x.json")
        self.assertEqual(count, 0)
        self.assertIn("cannot create the directory", failure)
        self.assertEqual(blocker.read_text(encoding="utf-8"), "not a directory", "untouched")


class DoorReadTest(PresetsTestCase):
    """E-R5 read rules: the SAME envelope rules as boot, the door's own retirement discipline."""

    def door_file(self, raw: bytes) -> Path:
        target = self.env_root / "door.json"
        target.write_bytes(raw)
        return target

    def test_corrupt_versions_and_bytes_are_named_refusals_that_keep_the_file_whole(self):
        cases = [
            (json.dumps({"version": 2, "presets": []}).encode("utf-8"), "version 2"),
            (b'{"version": 1, "presets": []}\xff\xfe', "not valid UTF-8"),
            (b'{"version": 1, "presets": [{"key": "shell.clock_seconds", "value": NaN}]}', "NaN"),
            (b"{not json at all", "invalid JSON"),
            (b'"just a string"', "expected a JSON object"),
            (json.dumps({"version": 1, "presets": "x"}).encode("utf-8"), "'presets' must be a list"),
        ]
        for raw, needle in cases:
            with self.subTest(needle=needle):
                target = self.door_file(raw)
                entries, fatal, notes = presets.read_batch(target)
                self.assertIsNone(entries, "a fatal read carries no pairs onward")
                self.assertIn(needle, fatal)
                self.assertIn("nothing applied", fatal)
                self.assertEqual(target.read_bytes(), raw, "the door NEVER retires or rewrites")
                self.assertFalse(paths.presets_corrupt_file().exists(),
                                 "boot's corrupt-retirement is not the door's discipline")
                self.assertFalse(paths.presets_file().exists(), "no boot path touched")

    def test_oversize_is_refused_at_the_same_cap_as_boot(self):
        target = self.door_file(
            json.dumps(
                {"version": 1, "presets": [], "_pad": "x" * presets.MAX_PRESETS_BYTES}
            ).encode("utf-8")
        )
        entries, fatal, _notes = presets.read_batch(target)
        self.assertIsNone(entries)
        self.assertIn(f"exceeds the {presets.MAX_PRESETS_BYTES} byte limit", fatal)
        self.assertTrue(target.is_file(), "kept, whole")

    def test_unknown_top_level_keys_warn_and_the_comment_slots_stay_silent(self):
        target = self.env_root / "w.json"
        target.write_text(
            json.dumps(
                {"version": 1, "_note": "reader keeps this legal", "future_block": 1, "presets": []}
            ),
            encoding="utf-8",
        )
        entries, fatal, notes = presets.read_batch(target)
        self.assertIsNone(fatal)
        self.assertEqual(entries, [])
        self.assertIn("presets: unknown top-level key 'future_block' (ignored)", notes)
        self.assertFalse(any("_note" in note for note in notes))

    def test_a_missing_file_is_a_named_refusal_never_an_exception(self):
        entries, fatal, _notes = presets.read_batch(self.env_root / "nope.json")
        self.assertIsNone(entries)
        self.assertIn("cannot read", fatal)


class DoorPathTest(XDGTestCase):
    """E-R5 door UX: the default path, `~` and `~user` — explicitly NOT config validation."""

    def test_blank_input_takes_the_home_default(self):
        self.assertEqual(presets.default_export_path(), paths.home_dir() / "nhsd-presets.json")
        self.assertEqual(presets.door_path(""), presets.default_export_path())
        self.assertEqual(presets.door_path("   "), presets.default_export_path())
        self.assertEqual(presets.PRESETS_EXPORT_NAME, "nhsd-presets.json")

    def test_tilde_tildeuser_and_absolute_paths_are_resolved_as_typed(self):
        self.assertEqual(presets.door_path("~/x.json"), paths.home_dir() / "x.json")
        entry = pwd.getpwuid(os.getuid()).pw_dir
        self.assertEqual(presets.door_path(f"~{Path(entry).name}/y.json"), Path(entry) / "y.json")
        self.assertEqual(presets.door_path("/abs/z.json"), Path("/abs/z.json"))
        # A relative door path stays relative (the desktop's cwd, like every in-app file name):
        self.assertEqual(presets.door_path("sub/q.json"), Path("sub/q.json"))

    def test_this_expansion_is_door_ux_not_schema_validation(self):
        # The schema keeps its strict rule side by side — a relative CONFIG path value is still
        # refused by `validate` (E-R5's named boundary; proof lives in test_settings.py, pinned
        # here so nobody "unifies" the two by stripping validation from the door leg).
        from nhsd.settings import validate

        _config, warnings = validate({"files": {"root": "relative/not/allowed"}})
        self.assertTrue(any("absolute path" in warning for warning in warnings), warnings)


class RoundTripTest(PresetsTestCase):
    """E-R7: an exported file, dropped on ANOTHER machine at the pending path, round-trips.

    The boot path is UNTOUCHED by this chunk — that is the claim — so the proof runs it exactly
    as `__main__.py` does: write pending → `apply_pending` → the next boot's loaded overrides
    equal the source's (modulo E-R4's one stripped field; the refused mirror re-arms at load,
    which is what makes the comparison a BOOT comparison, not an in-memory one — probe-verified
    in the delivery report).
    """

    def strip(self, overrides: dict) -> dict:
        out = {}
        for section, block in overrides.items():
            block = {k: v for k, v in block.items() if f"{section}.{k}" != presets.EXPORT_STRIPPED}
            if block:
                out[section] = block
        return out

    def test_export_dropped_as_pending_boots_an_equal_config(self):
        source = self.load_service()
        cfg = source.config
        cfg.theme.name = "monokai"
        cfg.shell.workspaces = 4
        cfg.terminal.mode = "line"  # the mirror rides the batch and is refused by rule (R4)
        cfg.files.max_entries = 1234
        cfg.editor.soft_wrap = True
        cfg.keys.map = {"close_active": "ctrl+shift+x"}
        cfg.ai.api_key = "sk-HandCarried"  # must not cross the machine boundary
        self.assertTrue(source.save())
        source_boot = self.load_service()  # the source machine's own boot parity
        exported = self.env_root / "carried.json"
        count, failure = presets.write_export(source_boot.config, exported)
        self.assertIsNone(failure, failure)
        self.assertGreater(count, 0)

        # "another machine": the source's config file is gone, only the dropped batch exists.
        paths.config_file().unlink(missing_ok=True)
        pending = paths.presets_file()
        pending.parent.mkdir(parents=True, exist_ok=True)
        pending.write_bytes(exported.read_bytes())  # byte-identical drop
        target = self.load_service()
        lines = presets.apply_pending(target)  # the UNTOUCHED boot path
        report = self.report()
        self.assertEqual([row["key"] for row in report["refused"]], ["launcher.terminal_mode"],
                         "the mirror is the ONLY refusal — E-R7's clean round trip")
        self.assertIn(self.summary(len(report["applied"]), 1), lines)
        self.assertTrue(paths.presets_applied_file().is_file(), "consumed like any boot batch")
        written = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertNotIn("api_key", written.get("ai", {}), "the secret never crossed (E-R4/R3)")
        reloaded = self.load_service()  # target's NEXT boot: `_sanitise` re-arms the mirror
        self.assertEqual(
            self.strip(overrides_of(reloaded.config)),
            self.strip(overrides_of(source_boot.config)),
        )

    def test_a_defaults_only_export_boots_as_a_clean_empty_batch(self):
        # Nothing overridden: the envelope is empty, the boot path consumes it and writes NO
        # config file (P1's zero-applied rule, now reachable through an export too).
        source = self.load_service()
        exported = self.env_root / "empty.json"
        count, failure = presets.write_export(source.config, exported)
        self.assertIsNone(failure)
        self.assertEqual(count, 0)
        paths.config_file().unlink(missing_ok=True)
        pending = paths.presets_file()
        pending.parent.mkdir(parents=True, exist_ok=True)
        pending.write_bytes(exported.read_bytes())
        service = self.load_service()
        lines = presets.apply_pending(service)
        self.assertEqual(lines, [self.summary(0, 0)])
        self.assertFalse(self.config_written(), "zero applied means no file appears")


if __name__ == "__main__":
    unittest.main()
