"""The presets mechanism (P1 installer-wizard groundwork, 2026-12-09; +T1 theme membership).

Seven shapes, one per owner ruling cluster: the envelope reader (R8), consume-once by file
existence with the config service's own byte discipline (R7/R11), per-pair refusal semantics
(R2), the rule-refused fields (R3/R4), the structured `keys.map` value with its semantics left
at mount (R6), crash seams on both sides of the rename (R7 again), and the `__main__` seam
folding the summary into `config_warnings` (R9/R10). The eighth class is the T1 theme-membership
chunk (2026-12-09): the batch discovers installed theme names ONCE through the theme service's
own door, refuses a `theme.name` typo with a reason that names the problem and claims no
substitution, and skips the check — never fatal — when discovery answers empty or raises.

Every test runs inside `XDGTestCase`'s throwaway state root: nothing here ever reads or writes
a real `~/.local/state/nhsd`, and the desktop itself is never started (the seam class patches
the app exactly the way `tests/test_cli.py::MainRunTest` does).
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from nhsd import __main__ as nhsd_main
from nhsd.services import presets
from nhsd.services.config import ConfigService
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


if __name__ == "__main__":
    unittest.main()
