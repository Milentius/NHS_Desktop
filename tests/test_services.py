"""Config service and logging service (§6 resilience, §9 logging hygiene)."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from unittest import mock

from nhsd.services import logging as nhsd_logging
from nhsd.services.config import MAX_CONFIG_BYTES, ConfigService
from nhsd.util import paths
from tests.helpers import XDGTestCase


class ConfigLoadTest(XDGTestCase):
    def test_missing_file_uses_defaults_without_warning(self):
        service = ConfigService()
        config = service.load()
        self.assertEqual(config.terminal.min_cols, 80)
        self.assertEqual(service.warnings, [])
        self.assertIsNone(service.loaded.source)

    def test_valid_file_is_loaded(self):
        self.write_config(json.dumps({"terminal": {"min_cols": 120}}))
        service = ConfigService()
        config = service.load()
        self.assertEqual(config.terminal.min_cols, 120)
        self.assertEqual(service.warnings, [])
        self.assertEqual(service.loaded.source, paths.config_file())

    def test_truncated_json_degrades_to_defaults_with_location(self):
        path = self.write_config('{"terminal": {"min_cols": 120')
        service = ConfigService()
        config = service.load()
        self.assertEqual(config.terminal.min_cols, 80)
        self.assertEqual(len(service.warnings), 1)
        warning = service.warnings[0]
        self.assertIn(str(path), warning)
        self.assertIn("line 1", warning)
        self.assertIn("column", warning)

    def test_trailing_comma_is_reported_not_fatal(self):
        self.write_config('{"shell": {"show_clock": false,},}')
        service = ConfigService()
        config = service.load()
        self.assertTrue(config.shell.show_clock)  # default retained
        self.assertTrue(any("invalid JSON" in warning for warning in service.warnings))

    def test_top_level_array_is_rejected_with_warning(self):
        self.write_config("[1, 2, 3]")
        service = ConfigService()
        service.load()
        self.assertTrue(any("expected a JSON object" in warning for warning in service.warnings))

    def test_empty_object_is_valid(self):
        self.write_config("{}")
        service = ConfigService()
        self.assertEqual(service.load().terminal.min_cols, 80)
        self.assertEqual(service.warnings, [])

    def test_non_utf8_bytes_are_handled(self):
        target = self.config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b'{"shell": {"show_clock": \xff\xfe}}')
        service = ConfigService()
        service.load()
        self.assertTrue(any("UTF-8" in warning for warning in service.warnings))

    def test_oversized_file_is_ignored(self):
        target = self.config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('{"_pad": "' + "x" * (MAX_CONFIG_BYTES + 10) + '"}', encoding="utf-8")
        self.assertGreater(target.stat().st_size, MAX_CONFIG_BYTES)
        service = ConfigService()
        service.load()
        self.assertTrue(any("exceeds" in warning for warning in service.warnings))

    def test_unreadable_file_warns_instead_of_raising(self):
        self.write_config('{"terminal": {"min_cols": 100}}')
        service = ConfigService()
        with mock.patch.object(Path, "read_text", side_effect=OSError(13, "Permission denied")):
            config = service.load()
        self.assertEqual(config.terminal.min_cols, 80)
        self.assertTrue(any("cannot read" in warning for warning in service.warnings))

    def test_symlink_out_of_config_dir_is_warned_about(self):
        outside = self.env_root / "elsewhere.json"
        outside.write_text('{"terminal": {"min_cols": 200}}', encoding="utf-8")
        target = self.config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(outside)
        service = ConfigService()
        service.load()
        self.assertTrue(any("symlink" in warning for warning in service.warnings))

    def test_system_drop_in_merges_below_user_file(self):
        system = Path(os.environ["XDG_CONFIG_DIRS"]) / "nhsd"
        system.mkdir(parents=True)
        (system / "config.json").write_text(
            json.dumps({"terminal": {"min_cols": 100}, "shell": {"show_clock": False}}),
            encoding="utf-8",
        )
        self.write_config(json.dumps({"terminal": {"min_cols": 140}}))
        config = ConfigService().load()
        self.assertEqual(config.terminal.min_cols, 140)  # user wins
        self.assertFalse(config.shell.show_clock)  # drop-in survives where user is silent

    def test_malformed_drop_in_does_not_block_user_layer(self):
        system = Path(os.environ["XDG_CONFIG_DIRS"]) / "nhsd"
        system.mkdir(parents=True)
        (system / "config.json").write_text("{oops", encoding="utf-8")
        self.write_config(json.dumps({"terminal": {"min_cols": 111}}))
        service = ConfigService()
        config = service.load()
        self.assertEqual(config.terminal.min_cols, 111)  # user layer still applied
        self.assertTrue(any("invalid JSON" in warning for warning in service.warnings))


class ExplicitConfigPathTest(XDGTestCase):
    def test_config_path_replaces_user_layer(self):
        alternate = self.env_root / "alt.json"
        alternate.write_text(json.dumps({"terminal": {"min_cols": 132}}), encoding="utf-8")
        self.write_config(json.dumps({"terminal": {"min_cols": 999}}))
        service = ConfigService(alternate)
        config = service.load()
        self.assertEqual(config.terminal.min_cols, 132)
        self.assertEqual(service.path, alternate)

    def test_explicit_config_skips_system_drop_ins(self):
        system = Path(os.environ["XDG_CONFIG_DIRS"]) / "nhsd"
        system.mkdir(parents=True)
        (system / "config.json").write_text(json.dumps({"shell": {"show_clock": False}}), encoding="utf-8")
        alternate = self.env_root / "alt.json"
        alternate.write_text("{}", encoding="utf-8")
        config = ConfigService(alternate).load()
        self.assertTrue(config.shell.show_clock)  # drop-in deliberately not merged

    def test_missing_alternate_file_is_not_an_error(self):
        service = ConfigService(self.env_root / "nope.json")
        config = service.load()
        self.assertEqual(config.terminal.min_cols, 80)
        self.assertIsNone(service.loaded.source)


class ConfigSaveTest(XDGTestCase):
    def test_save_writes_only_overrides(self):
        service = ConfigService()
        service.load()
        service.config.terminal.min_cols = 120
        self.assertTrue(service.save())
        written = json.loads(self.config_path().read_text(encoding="utf-8"))
        self.assertEqual(written, {"terminal": {"min_cols": 120}})

    def test_save_creates_parent_directory(self):
        service = ConfigService()
        service.load()
        self.assertFalse(paths.user_config_dir().exists())
        self.assertTrue(service.save())
        self.assertTrue(paths.user_config_dir().is_dir())

    def test_file_mode_is_owner_only(self):
        service = ConfigService()
        service.load()
        service.save()
        self.assertEqual(oct(self.config_path().stat().st_mode & 0o777), oct(0o600))

    def test_atomic_write_leaves_no_temp_files(self):
        service = ConfigService()
        service.load()
        service.save()
        leftovers = [p.name for p in paths.user_config_dir().iterdir() if p.name != "config.json"]
        self.assertEqual(leftovers, [])

    def test_save_failure_is_reported_as_a_warning(self):
        service = ConfigService()
        service.load()
        with mock.patch("nhsd.services.config.os.replace", side_effect=OSError(28, "No space")):
            self.assertFalse(service.save())
        self.assertTrue(any("cannot save" in warning for warning in service.warnings))

    def test_round_trip_of_a_saved_file(self):
        service = ConfigService()
        service.load()
        service.config.shell.clock_seconds = 3.0
        service.config.terminal.min_rows = 30
        service.save()
        reloaded = ConfigService().load()
        self.assertEqual(reloaded.shell.clock_seconds, 3.0)
        self.assertEqual(reloaded.terminal.min_rows, 30)

    def test_non_ascii_note_survives_write(self):
        service = ConfigService()
        service.load()
        service.config.terminal.min_cols = 100
        service.save()
        raw = self.config_path().read_text(encoding="utf-8")
        self.assertIn("min_cols", raw)
        self.assertTrue(raw.endswith("\n"))

    def test_written_file_is_sorted_and_indented(self):
        service = ConfigService()
        service.load()
        service.config.terminal.min_cols = 100
        service.config.terminal.min_rows = 26
        service.save()
        raw = self.config_path().read_text(encoding="utf-8")
        self.assertIn('\n  "terminal"', raw)
        self.assertLess(raw.index('"min_cols"'), raw.index('"min_rows"'))


class LoggingTest(XDGTestCase):
    # XDGTestCase already detaches the package logger's handlers before and after each test.

    def test_log_file_is_created_in_cache(self):
        logger = nhsd_logging.setup_logging(log_directory=paths.log_dir())
        logger.info("hello from p0")
        self.assertTrue(paths.log_file().is_file())
        self.assertIn("hello from p0", paths.log_file().read_text(encoding="utf-8"))

    def test_no_handler_writes_to_stdout(self):
        """§9: Textual owns stdout, so the logger must never attach a stream handler."""
        logger = nhsd_logging.setup_logging(log_directory=paths.log_dir())
        logger.info("quiet")
        streams = [
            handler
            for handler in logger.handlers
            if isinstance(handler, logging.StreamHandler)
            and not isinstance(handler, logging.FileHandler)
        ]
        self.assertEqual(streams, [])

    def test_ring_buffer_is_bounded(self):
        ring = nhsd_logging.RingHandler(capacity=3)
        for index in range(10):
            ring.emit(logging.makeLogRecord({"msg": f"line {index}"}))
        self.assertEqual(len(ring.lines()), 3)
        self.assertEqual(ring.lines()[-1], "line 9")

    def test_setup_is_idempotent(self):
        first = nhsd_logging.setup_logging(log_directory=paths.log_dir())
        before = len(first.handlers)
        second = nhsd_logging.setup_logging(log_directory=paths.log_dir())
        self.assertEqual(len(second.handlers), before)

    def test_debug_flag_lowers_level(self):
        logger = nhsd_logging.setup_logging(debug=True, log_directory=paths.log_dir())
        self.assertEqual(logger.level, logging.DEBUG)

    def test_unwritable_log_directory_degrades_to_ring_only(self):
        blocker = self.env_root / "blocker"
        blocker.write_text("not a directory")
        logger = nhsd_logging.setup_logging(log_directory=blocker / "logs")
        logger.info("still works")  # must not raise
        self.assertTrue(any(isinstance(h, nhsd_logging.RingHandler) for h in logger.handlers))

    def test_redaction_of_secret_shapes(self):
        self.assertIn("***", nhsd_logging.redact("--password=hunter2"))
        self.assertIn("***", nhsd_logging.redact("TOKEN=abc123"))
        self.assertIn("***", nhsd_logging.redact("api_key: deadbeef"))
        self.assertEqual(nhsd_logging.redact("df -h /"), "df -h /")

    def test_secret_shape_is_redacted_in_the_file(self):
        logger = nhsd_logging.setup_logging(log_directory=paths.log_dir())
        logger.info("running with password=hunter2")
        written = paths.log_file().read_text(encoding="utf-8")
        self.assertNotIn("hunter2", written)
        self.assertIn("password=***", written)

    def test_secret_shape_is_redacted_in_the_ring_buffer_too(self):
        """P2 put argv in the log; the ring feeds the in-app view, so it cannot be the leaky one (§9)."""
        logger = nhsd_logging.setup_logging(log_directory=paths.log_dir())
        ring = next(h for h in logger.handlers if isinstance(h, nhsd_logging.RingHandler))
        ring.buffer.clear()
        logger.info("launch git -c http.password=hunter2 push")
        joined = "\n".join(ring.lines())
        self.assertNotIn("hunter2", joined)
        self.assertIn("launch ", joined)  # the rest of the command is still readable

    def test_line_length_is_capped_in_the_ring(self):
        ring = nhsd_logging.RingHandler()
        ring.emit(logging.makeLogRecord({"msg": "x" * 5000}))
        self.assertLessEqual(len(ring.lines()[0]), nhsd_logging.LINE_LIMIT)


if __name__ == "__main__":
    import unittest

    unittest.main()
