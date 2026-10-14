"""P22 — the Debian package's promise, tested from the source tree.

Three things are regression-guarded here:

1. the shipped site-defaults file (`debian/config/site-defaults.json`, installed at
   `/etc/xdg/nhsd/config.json`) contains *only* keys and values the current schema
   supports, validates with zero warnings, and visibly changes at least one built-in
   default — the phase's own gate ("a shipped example drop-in demonstrably changes the
   defaults for a fresh user") lives or dies on that property,
2. the layering it relies on (defaults <- system drop-in <- user file; `--config`
   replaces everything) still behaves when driven from a *fake* `XDG_CONFIG_DIRS` root
   laid out exactly like the packaged path — §14's closed decision, as executable text,
3. the packaging metadata itself cannot silently drift: the wheel manifest in
   debian/rules equals the pins in debian/vendor-requirements.txt equals the two
   declared dependencies of pyproject.toml, the launchers invoke the canonical
   `python -m nhsd` doors (§0), debian/control declares no python3-* library deps
   (§10's two-package policy is *not* widened by packaging), and debian/changelog's
   version equals `nhsd.__version__`.

The *installed* package is verified separately on the SBC (architecture/22 records
the real install/launch evidence); this file is the gate that runs inside `make test`.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from nhsd import __version__
from nhsd.services.config import ConfigService
from nhsd.settings import Config, SECTIONS, default_map, is_note_key, validate
from tests.helpers import PROJECT_ROOT, XDGTestCase

SITE_DEFAULTS = PROJECT_ROOT / "debian" / "config" / "site-defaults.json"
RULES = PROJECT_ROOT / "debian" / "rules"
CONTROL = PROJECT_ROOT / "debian" / "control"
VENDOR_PINS = PROJECT_ROOT / "debian" / "vendor-requirements.txt"
CHANGELOG = PROJECT_ROOT / "debian" / "changelog"


def _canonical(name: str) -> str:
    """PEP 503-ish: what wheel naming and requirement naming both spell differently."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _site_file(target: Path, text: str) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


class ShippedSiteDefaultsFileTest(unittest.TestCase):
    """The bytes the package installs at /etc/xdg/nhsd/config.json."""

    def test_the_file_ships_in_the_source_tree(self):
        self.assertTrue(SITE_DEFAULTS.is_file(), "debian/config/site-defaults.json must exist")

    def test_parses_as_a_json_object(self):
        raw = json.loads(SITE_DEFAULTS.read_text(encoding="utf-8"))
        self.assertIsInstance(raw, dict)

    def test_every_key_is_a_schema_field_or_a_note(self):
        """No invented settings: every real key names a dataclass field of the same section."""
        raw = json.loads(SITE_DEFAULTS.read_text(encoding="utf-8"))
        root_fields = {f.name: f.type for f in dataclasses.fields(Config)}
        for section, values in raw.items():
            if is_note_key(section):
                continue
            self.assertIn(section, root_fields, f"{section}: not a config section (§6)")
            nested = next((c for c in SECTIONS if c.__name__ == str(root_fields[section])), None)
            self.assertIsNotNone(nested, f"{section}: section type unresolvable")
            names = {f.name for f in dataclasses.fields(nested)}
            for key in values:
                if is_note_key(key):
                    continue
                self.assertIn(key, names, f"{section}.{key}: not a supported setting")

    def test_validates_with_zero_warnings(self):
        """A packaged default must never boot a fresh user into warning text (§6: the file
        teaches the format; a warning on first run trains users to ignore warnings)."""
        raw = json.loads(SITE_DEFAULTS.read_text(encoding="utf-8"))
        config, warnings = validate(raw)
        self.assertEqual(warnings, [])

    def test_changes_at_least_one_builtin_default(self):
        """The gate's 'demonstrably changes the defaults' clause, as a test: the shipped
        file must not be a no-op mirror of settings.py, or the drop-in could never be seen."""
        raw = json.loads(SITE_DEFAULTS.read_text(encoding="utf-8"))
        config, _ = validate(raw)
        defaults = default_map()
        self.assertIsNot(config.shell.show_terminal_info, defaults["shell"]["show_terminal_info"])

    def test_only_supported_values(self):
        """Enumerations and ranges the desktop can actually honour today."""
        raw = json.loads(SITE_DEFAULTS.read_text(encoding="utf-8"))
        config, _ = validate(raw)
        self.assertIn(config.theme.name, {"nhsd-night", "nhsd-day"})  # shipped built-ins
        self.assertTrue(1 <= config.shell.workspaces <= 4)  # §4's supported span


class PackagedDropInLayeringTest(XDGTestCase):
    """Layering driven from a fake XDG_CONFIG_DIRS laid out like the packaged path.

    XDGTestCase already points `XDG_CONFIG_DIRS` at `<tmp>/etc/xdg`, so writing the
    file at `<XDG_CONFIG_DIRS>/nhsd/config.json` exercises exactly the drop-in
    position dpkg installs to — the §14 decision, replayed per run.
    """

    def site_path(self) -> Path:
        return Path(os.environ["XDG_CONFIG_DIRS"]) / "nhsd" / "config.json"

    def install_shipped_defaults(self) -> Path:
        return _site_file(self.site_path(), SITE_DEFAULTS.read_text(encoding="utf-8"))

    def test_fresh_user_gets_the_packaged_defaults(self):
        self.install_shipped_defaults()
        service = ConfigService()
        config = service.load()
        self.assertEqual(service.warnings, [])
        self.assertIs(config.shell.show_terminal_info, False)  # the site's deliberate change
        self.assertEqual(config.shell.workspaces, 2)
        self.assertEqual(config.theme.name, "nhsd-night")
        self.assertIsNone(service.loaded.source)  # no user layer existed

    def test_user_wins_key_by_key_and_site_survives_the_rest(self):
        self.install_shipped_defaults()
        self.write_config(json.dumps({"shell": {"show_terminal_info": True, "workspaces": 4}}))
        config = ConfigService().load()
        self.assertIs(config.shell.show_terminal_info, True)  # user overrides
        self.assertEqual(config.shell.workspaces, 4)
        self.assertEqual(config.shell.clock_seconds, 1.0)  # untouched keys keep defaults
        self.assertIs(config.shell.show_clock, True)  # site said true, user silent, still true

    def test_malformed_site_file_degrades_with_a_warning_naming_the_path(self):
        _site_file(self.site_path(), "{oops")
        self.write_config(json.dumps({"terminal": {"min_cols": 120}}))
        service = ConfigService()
        config = service.load()
        self.assertEqual(config.terminal.min_cols, 120)  # user layer applies regardless
        self.assertIs(config.shell.show_terminal_info, True)  # site layer skipped: built-in default
        self.assertTrue(any(str(self.site_path()) in warning for warning in service.warnings))

    def test_site_out_of_range_value_is_clamped_not_honoured(self):
        """The validator guards the admin layer exactly like the user layer: a typo in the
        conffile degrades to the built-in default with a warning, never to a broken desktop."""
        _site_file(self.site_path(), json.dumps({"shell": {"workspaces": 9, "layout": "grid"}}))
        service = ConfigService()
        config = service.load()
        self.assertEqual(config.shell.workspaces, 2)
        self.assertEqual(config.shell.layout, "floating")
        self.assertTrue(any("workspaces" in w for w in service.warnings))
        self.assertTrue(any("shell.layout" in w for w in service.warnings))

    def test_config_flag_replaces_both_layers_with_the_shipped_file_installed(self):
        """--config semantics (§14 confirmed #5) unchanged by packaging: the fixture is
        the whole config — the site drop-in is skipped, the user file is replaced."""
        self.install_shipped_defaults()
        self.write_config(json.dumps({"shell": {"workspaces": 4}}))
        fixture = self.env_root / "rescue.json"
        fixture.write_text(json.dumps({"shell": {"clock_seconds": 5.0}}), encoding="utf-8")
        service = ConfigService(fixture)
        config = service.load()
        self.assertEqual(config.shell.clock_seconds, 5.0)  # only the fixture applies
        self.assertEqual(config.shell.workspaces, 2)  # user's 4 gone (replaced, not merged)
        self.assertIs(config.shell.show_terminal_info, True)  # site's False gone (skipped)

    def test_multiple_system_dirs_merge_in_the_listed_order(self):
        """P22 records the resolver's existing multi-dir semantics (unchanged from P0): every
        absolute `XDG_CONFIG_DIRS` entry that carries `nhsd/config.json` is merged, later list
        entries winning over earlier ones inside the system layer, and the user layer beating
        all of them. The packaged path is a single entry, so this only pins the contract."""
        first = self.env_root / "etc-first"
        second = self.env_root / "etc-second"
        for directory, payload in ((first, {"shell": {"workspaces": 3}, "terminal": {"min_cols": 110}}),
                                   (second, {"shell": {"workspaces": 2}})):
            drop_in = directory / "nhsd" / "config.json"
            _site_file(drop_in, json.dumps(payload))
        with mock.patch.dict(os.environ, {"XDG_CONFIG_DIRS": f"{first}:{second}"}):
            config = ConfigService().load()
        self.assertEqual(config.shell.workspaces, 2)  # second list entry wins the system layer
        self.assertEqual(config.terminal.min_cols, 110)  # first entry survives where second is silent


class PackagingMetadataConsistencyTest(unittest.TestCase):
    """The control-plane files cannot silently drift from the code they package."""

    def _manifest_wheels(self) -> dict[str, str]:
        text = RULES.read_text(encoding="utf-8")
        block = text[text.index("MANIFEST :="):text.index("\n\n", text.index("MANIFEST :="))]
        wheels = re.findall(r"([A-Za-z0-9_]+)-(\d[^ \t]*)-py3-none-any\.whl", block)
        return {_canonical(name): version for name, version in wheels}

    def _pinned_requirements(self) -> dict[str, str]:
        pins = {}
        for line in VENDOR_PINS.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, version = line.split("==")
            pins[_canonical(name)] = version
        return pins

    def test_rules_manifest_equals_vendor_pins(self):
        """The wheels the build refuses to run without are exactly the pinned closure."""
        self.assertEqual(self._manifest_wheels(), self._pinned_requirements())

    def test_declared_runtime_dependencies_are_carried_at_their_pins(self):
        """§10's two declared deps appear inside the vendored closure at the versions
        §14 confirmed — the package carries the policy, it does not change it."""
        import tomllib

        pyproject = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        declared = dict(
            dependency.split("==") for dependency in pyproject["project"]["dependencies"]
        )
        closure = self._pinned_requirements()
        self.assertEqual(
            sorted(declared), sorted({"textual", "rich"})
        , "the declared set stays exactly two (§10)")
        for name, version in declared.items():
            self.assertEqual(closure[_canonical(name)], version)

    def test_control_declares_no_python_library_dependencies(self):
        """The vendoring decision, pinned: nhsd must not grow Depends on python3-textual
        / python3-rich (trixie's 2.1.2/13.9.4 crash-boots this desktop — architecture/22
        records the measurement). Only the interpreter itself may be depended on."""
        text = CONTROL.read_text(encoding="utf-8")
        depends_lines = [line for line in text.splitlines() if line.startswith(("Depends:", "Recommends:", "Suggests:"))]
        blob = " ".join(depends_lines).lower()
        for banned in ("python3-textual", "python3-rich", "python3-pygments", "python3-markdown"):
            self.assertNotIn(banned, blob)
        self.assertIn("python3", blob)  # but the interpreter is a real dependency
        self.assertIn("tmux", blob)  # the P8 wrapper's optional tool is a Recommends, not a Dep

    def test_launchers_invoke_the_canonical_module_doors(self):
        """§0: `python -m nhsd` is the canonical invocation; pyproject's [project.scripts]
        names the same two doors. The packaged launchers must run exactly those, on the
        package's own interpreter — never `site`-path trickery a future reader would guess at."""
        nhsd = (PROJECT_ROOT / "debian" / "bin" / "nhsd").read_text(encoding="utf-8")
        tmux = (PROJECT_ROOT / "debian" / "bin" / "nhsd-tmux").read_text(encoding="utf-8")
        self.assertIn("/opt/nhsd/bin/python3 -m nhsd \"", nhsd.replace("$@", '"'))
        self.assertIn("-m nhsd.tmux_wrapper", tmux)
        self.assertTrue(nhsd.startswith("#!/bin/sh"))

    def test_changelog_version_matches_the_package_version(self):
        """Package metadata and `nhsd --version` must not disagree (§2: committed artifacts,
        one truth). Native version = upstream version = `nhsd/__init__.py`."""
        first = CHANGELOG.read_text(encoding="utf-8").splitlines()[0]
        match = re.match(r"^nhsd \(([^)]+)\) ", first)
        self.assertIsNotNone(match, f"unparsable changelog header: {first!r}")
        self.assertEqual(match.group(1), __version__)


if __name__ == "__main__":
    unittest.main()
