"""XDG path resolution: the three edge cases architecture.md §6 names, plus the happy paths."""

from __future__ import annotations

import os
import pwd
import unittest
from pathlib import Path
from unittest import mock

from nhsd.util import paths
from tests.helpers import XDGTestCase


class DefaultResolutionTest(XDGTestCase):
    def test_user_dirs_use_env_when_absolute(self):
        self.assertEqual(paths.user_config_dir(), Path(os.environ["XDG_CONFIG_HOME"]) / "nhsd")
        self.assertEqual(
            paths.user_state_dir(), Path(os.environ["XDG_STATE_HOME"]) / "nhsd"
        )
        self.assertEqual(paths.user_cache_dir(), Path(os.environ["XDG_CACHE_HOME"]) / "nhsd")
        self.assertEqual(paths.user_data_dir(), Path(os.environ["XDG_DATA_HOME"]) / "nhsd")

    def test_file_locations(self):
        self.assertEqual(paths.config_file(), paths.user_config_dir() / "config.json")
        self.assertEqual(paths.session_file(), paths.user_state_dir() / "session.json")
        self.assertEqual(paths.log_file(), paths.user_cache_dir() / "logs" / "nhsd.log")
        # P1 installer-wizard groundwork: the whole presets quartet lives in the STATE root
        # (§6 transient — safe to delete; installer-plan D7 keeps the installer out of it, and
        # the desktop reads its own state). Names are the consume-once contract (R7).
        self.assertEqual(paths.presets_file(), paths.user_state_dir() / "presets.json")
        self.assertEqual(
            paths.presets_applied_file(), paths.user_state_dir() / "presets.applied.json"
        )
        self.assertEqual(
            paths.presets_report_file(), paths.user_state_dir() / "presets-report.json"
        )
        self.assertEqual(
            paths.presets_corrupt_file(), paths.user_state_dir() / "presets.corrupt.json"
        )

    def test_falls_back_to_home_when_env_unset(self):
        self.clear_env(
            "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_CONFIG_DIRS"
        )
        self.assertEqual(paths.user_config_dir(), self.home / ".config" / "nhsd")
        self.assertEqual(paths.user_state_dir(), self.home / ".local" / "state" / "nhsd")
        self.assertEqual(paths.user_cache_dir(), self.home / ".cache" / "nhsd")
        self.assertEqual(paths.user_data_dir(), self.home / ".local" / "share" / "nhsd")
        self.assertEqual(paths.system_config_dirs(), [Path("/etc/xdg") / "nhsd"])


class InvalidEnvValueTest(XDGTestCase):
    """A set-but-invalid value must be ignored, not used relative to cwd (§6)."""

    def test_relative_config_home_is_ignored(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "relative/path"}):
            self.assertEqual(paths.user_config_dir(), self.home / ".config" / "nhsd")

    def test_empty_config_home_is_ignored(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": ""}):
            self.assertEqual(paths.user_config_dir(), self.home / ".config" / "nhsd")

    def test_relative_does_not_depend_on_cwd(self):
        original = os.getcwd()
        try:
            os.chdir(self.env_root)
            with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": "cache"}):
                resolved = paths.user_cache_dir()
            self.assertFalse(str(resolved).startswith(str(self.env_root) + os.sep + "cache"))
            self.assertEqual(resolved, self.home / ".cache" / "nhsd")
        finally:
            os.chdir(original)

    def test_relative_state_cache_data_also_ignored(self):
        with mock.patch.dict(
            os.environ,
            {"XDG_STATE_HOME": "s", "XDG_CACHE_HOME": "c", "XDG_DATA_HOME": "d"},
        ):
            self.assertEqual(paths.user_state_dir(), self.home / ".local" / "state" / "nhsd")
            self.assertEqual(paths.user_cache_dir(), self.home / ".cache" / "nhsd")
            self.assertEqual(paths.user_data_dir(), self.home / ".local" / "share" / "nhsd")


class HomeFallbackTest(XDGTestCase):
    def test_unset_home_uses_passwd_entry(self):
        self.clear_env("HOME", "XDG_CONFIG_HOME")
        expected = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".config" / "nhsd"
        self.assertEqual(paths.user_config_dir(), expected)

    def test_relative_home_uses_passwd_entry(self):
        with mock.patch.dict(os.environ, {"HOME": "not/absolute", "XDG_CONFIG_HOME": ""}):
            expected = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".config" / "nhsd"
            self.assertEqual(paths.user_config_dir(), expected)


class SystemConfigDirsTest(XDGTestCase):
    def test_colon_list_is_split_in_order(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_DIRS": "/a:/b:/c"}):
            self.assertEqual(
                paths.system_config_dirs(),
                [Path("/a/nhsd"), Path("/b/nhsd"), Path("/c/nhsd")],
            )

    def test_relative_and_empty_entries_are_dropped(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_DIRS": "rel::/abs:also-rel"}):
            self.assertEqual(paths.system_config_dirs(), [Path("/abs/nhsd")])

    def test_all_invalid_entries_fall_back_to_etc_xdg(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_DIRS": "junk:more-junk"}):
            self.assertEqual(paths.system_config_dirs(), [Path("/etc/xdg/nhsd")])

    def test_system_files_append_config_json(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_DIRS": "/one:/two"}):
            self.assertEqual(
                paths.system_config_files(),
                [Path("/one/nhsd/config.json"), Path("/two/nhsd/config.json")],
            )


class EnsureDirTest(XDGTestCase):
    def test_creates_directory(self):
        target = paths.user_state_dir()
        self.assertFalse(target.exists())
        self.assertTrue(paths.ensure_dir(target, paths.MODE_PRIVATE_DIR))
        self.assertTrue(target.is_dir())

    def test_existing_directory_is_a_no_op(self):
        target = paths.user_config_dir()
        target.mkdir(parents=True)
        self.assertTrue(paths.ensure_dir(target, paths.MODE_CONFIG_DIR))

    def test_failure_is_reported_not_raised(self):
        blocker = self.env_root / "blocker"
        blocker.write_text("not a directory")
        self.assertFalse(paths.ensure_dir(blocker / "nhsd", paths.MODE_PRIVATE_DIR))

    def test_mode_is_applied_on_creation(self):
        target = paths.user_state_dir()
        paths.ensure_dir(target, paths.MODE_PRIVATE_DIR)
        self.assertEqual(oct(target.stat().st_mode & 0o777), oct(0o700))


class PackagedDropInPathTest(XDGTestCase):
    """§14's still-open item, closed by P22: the packaged system drop-in IS
    `/etc/xdg/nhsd/config.json` — §6's spec default, which `system_config_dirs`
    already resolves. These two tests pin the decision at the resolver: the
    unpackaged default path equals the path debian/rules installs to, and a
    faked `XDG_CONFIG_DIRS` root receives exactly the packaged layout."""

    def test_spec_default_is_the_packaged_path(self):
        self.clear_env("XDG_CONFIG_DIRS")
        self.assertEqual(paths.system_config_files(), [Path("/etc/xdg/nhsd/config.json")])

    def test_fake_root_receives_the_packaged_layout(self):
        root = Path(os.environ["XDG_CONFIG_DIRS"])
        drop_in = root / "nhsd" / "config.json"
        drop_in.parent.mkdir(parents=True)
        drop_in.write_text("{}", encoding="utf-8")
        self.assertEqual(paths.system_config_files(), [drop_in])


if __name__ == "__main__":
    unittest.main()
