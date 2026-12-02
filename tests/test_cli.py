"""CLI behaviour (§2): exactly four flags, and --help/--version never start the UI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from nhsd import __main__ as nhsd_main
from nhsd import __version__
from nhsd.util import paths
from tests.helpers import PROJECT_ROOT, XDGTestCase


def run_module(*arguments: str, cwd: Path = PROJECT_ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "nhsd", *arguments],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
    )


class HelpVersionTest(unittest.TestCase):
    """Real subprocess runs: these are the same two commands the P0 gate names."""

    def test_help_exits_zero_without_the_ui(self):
        result = run_module("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: nhsd", result.stdout)
        for flag in ("--help", "--version", "--debug", "--config"):
            self.assertIn(flag, result.stdout)

    def test_version_exits_zero_and_reports_versions(self):
        result = run_module("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"nhsd {__version__}", result.stdout)
        self.assertIn("textual", result.stdout)
        self.assertIn("rich", result.stdout)

    def test_version_does_not_import_textual(self):
        probe = (
            "import sys\n"
            "from nhsd.__main__ import main\n"
            "code = main(['--version'])\n"
            "loaded = [name for name in sys.modules if name == 'textual' or name.startswith('textual.')]\n"
            "print(code, len(loaded))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", probe], cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        code, imported = result.stdout.strip().split()[-2:]
        self.assertEqual(code, "0")
        self.assertEqual(imported, "0", "textual must not be imported by --version")

    def test_unknown_flag_is_rejected(self):
        result = run_module("--frobnicate")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unrecognized", result.stderr.lower())

    def test_positional_arguments_are_not_accepted(self):
        result = run_module("someapp")
        self.assertEqual(result.returncode, 2)

    def test_parser_exposes_exactly_four_flags(self):
        options = {
            option
            for action in nhsd_main.build_parser()._actions
            for option in action.option_strings
        }
        self.assertEqual(options, {"-h", "--help", "--version", "--debug", "--config"})


class MainRunTest(XDGTestCase):
    """``main()`` wiring, with the app itself replaced so no UI actually starts."""

    def patched_app(self):
        return mock.patch("nhsd.app.NhsdApp")

    def test_main_constructs_and_runs_the_app(self):
        with self.patched_app() as app_class:
            code = nhsd_main.main([])
        self.assertEqual(code, 0)
        app_class.return_value.run.assert_called_once()

    def test_main_reads_the_config_file(self):
        self.write_config(json.dumps({"terminal": {"min_cols": 100}}))
        with self.patched_app() as app_class:
            nhsd_main.main([])
        config = app_class.call_args[0][0]
        self.assertEqual(config.terminal.min_cols, 100)

    def test_config_flag_is_forwarded(self):
        alternate = self.env_root / "alt.json"
        alternate.write_text(json.dumps({"terminal": {"min_cols": 111}}), encoding="utf-8")
        with self.patched_app() as app_class:
            nhsd_main.main(["--config", str(alternate)])
        config = app_class.call_args[0][0]
        self.assertEqual(config.terminal.min_cols, 111)
        self.assertEqual(app_class.call_args[1]["config_source"], str(alternate))

    def test_malformed_config_does_not_stop_startup(self):
        self.write_config('{"terminal": {')
        with self.patched_app() as app_class:
            code = nhsd_main.main([])
        self.assertEqual(code, 0)
        app_class.return_value.run.assert_called_once()
        warnings = app_class.call_args[1]["config_warnings"]
        self.assertTrue(any("invalid JSON" in warning for warning in warnings))

    def test_debug_flag_reaches_the_shell(self):
        with self.patched_app() as app_class:
            nhsd_main.main(["--debug"])
        self.assertTrue(app_class.call_args[1]["debug"])

    def test_debug_is_off_by_default(self):
        with self.patched_app() as app_class:
            nhsd_main.main([])
        self.assertFalse(app_class.call_args[1]["debug"])

    def test_nothing_is_written_to_the_real_home(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            with self.patched_app():
                nhsd_main.main([])
        self.assertFalse(Path(self.home, ".config", "nhsd", "config.json").exists())

    def test_log_file_lands_in_the_cache_dir(self):
        with self.patched_app():
            nhsd_main.main(["--debug"])
        self.assertTrue(paths.log_file().is_file())


if __name__ == "__main__":
    unittest.main()
