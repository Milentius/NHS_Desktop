"""Version discipline for the 0.1.0 release scheme (architecture/versioning.md).

The design (§10's two-package policy — no release tooling): the version is a *declared* value
with exactly two hand-edited sites, `nhsd/__init__.py::__version__` (the Python truth, read by
`--version`, the panel identity line and the About pane) and `debian/changelog`'s top entry (the
dpkg truth). Everything else derives: `pyproject.toml` declares `dynamic` + `attr =
"nhsd.__version__"`, so it carries no literal; the installed dist metadata is stamped at build
time. `importlib.metadata.version("nhsd")` cannot serve the runtime sites — the development tree
has no installed `nhsd` dist (it raises `PackageNotFoundError` there), which is why every read
goes through the module attribute.

`test_packaging.test_changelog_version_matches_the_package_version` already pins changelog ==
__version__; these tests add what that one does not check: the value is valid in BOTH ordering
spaces this project ships into (SemVer tags, dpkg versions), no second literal has crept into
pyproject, the CLI answers with the declared value, and the tilde pre-release rule the project
adopted keeps the order it was adopted for. No existing guard is widened, narrowed or moved.

stdlib only (§10); the dpkg subprocess checks skip cleanly on non-Debian systems rather than
passing vacuously.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import unittest
from importlib import metadata
from pathlib import Path

from nhsd import __version__

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = PROJECT_ROOT / "debian" / "changelog"
PYPROJECT = PROJECT_ROOT / "pyproject.toml"

#: The exact scheme this release adopts: MAJOR.MINOR.PATCH, pre-releases as -alpha.N/-beta.N/-rc.N
#: (SemVer tag form). `0.1.0` is today's value.
SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)

#: Debian Policy §5.6 grammar for a version: optional epoch, upstream part (starts with a
#: digit, alphanumerics with . + ~ -), optional -revision (starts with a digit). Project rule
#: (3.0 native source + verified ordering): pre-releases carry a `~` segment, never `-alpha`.
DEBIAN_VERSION = re.compile(
    r"^(?:\d+:)?[0-9][0-9A-Za-z+.-]*(?:~[0-9A-Za-z+.-]+)*"
    r"(?:-[0-9][0-9A-Za-z+.~:-]*)?$"
)


def _dpkg_available() -> bool:
    return shutil.which("dpkg") is not None


class DeclaredValueTest(unittest.TestCase):
    def test_the_declared_version_is_valid_semver(self):
        """Git tags are SemVer (`vX.Y.Z`, `vX.Y.Z-alpha.N`); the declared value must embed into
        one unchanged."""
        self.assertRegex(__version__, SEMVER)

    def test_the_declared_version_is_a_valid_dpkg_version(self):
        """`dpkg-buildpackage` stamps this string onto the .deb filename; a version dpkg cannot
        parse or order kills the release."""
        self.assertRegex(__version__, DEBIAN_VERSION)
        if not _dpkg_available():
            self.skipTest("no dpkg on this system (non-Debian dev box)")
        probe = subprocess.run(
            ["dpkg", "--compare-versions", __version__, "eq", __version__],
            capture_output=True, text=True,
        )
        self.assertEqual(probe.returncode, 0, probe.stderr)

    def test_no_second_literal_in_pyproject(self):
        """pyproject derives the version (`dynamic` + `attr`); a hand-written `version =` there
        would create a second source this guard cannot keep honest."""
        import tomllib

        data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
        self.assertEqual(data["project"].get("dynamic"), ["version"],
                         "pyproject must stay dynamic on version (§10: no tooling, one source)")
        self.assertEqual(
            data["tool"]["setuptools"]["dynamic"]["version"]["attr"], "nhsd.__version__"
        )
        self.assertNotIn("version", data["project"],
                         "a literal version in [project] splits the single source")

    def test_changelog_top_entry_carries_the_declared_version(self):
        """The Debian half of the pair (test_packaging pins the equality; this pins that the
        header of *this* release is the declared value, so a bump cannot land on only one side
        of a split tree)."""
        first = CHANGELOG.read_text(encoding="utf-8").splitlines()[0]
        match = re.match(r"^nhsd \(([^)]+)\) ", first)
        self.assertIsNotNone(match, f"unparsable changelog header: {first!r}")
        self.assertEqual(match.group(1), __version__)


class ConsumerSitesTest(unittest.TestCase):
    def test_version_cli_reports_the_declared_value(self):
        """`nhsd --version` is the first thing asked when 'it looks wrong over ssh' (§2); it must
        speak the declared value, never a second one."""
        result = subprocess.run(
            [sys.executable, "-m", "nhsd", "--version"],
            cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], f"nhsd {__version__}")

    def test_the_packaged_metadata_would_agree_when_installed(self):
        """If an installed dist *is* visible (packaged box, `pip install -e .`), its metadata —
        stamped by setuptools from the same attr — must equal the declared value; absence in the
        dev venv is the documented design (metadata is not the runtime source)."""
        try:
            installed = metadata.version("nhsd")
        except metadata.PackageNotFoundError:
            self.skipTest("nhsd runs from source here; metadata is not the runtime source")
        self.assertEqual(installed, __version__)


@unittest.skipUnless(_dpkg_available(), "the pre-release ordering rule is about dpkg")
class PreReleaseOrderingRuleTest(unittest.TestCase):
    """The naming rule adopted 2026-12-02, kept live by the tool it was measured with (§0's
    doctrine: verify, don't believe). A rule that rots is worse than none: dpkg's hyphen-is-
    revision behaviour surprised everyone who tried `-alpha` for pre-releases."""

    def test_tilde_prerelease_sorts_below_the_release(self):
        self.assertEqual(
            subprocess.run(["dpkg", "--compare-versions", "0.2.0~alpha.1", "lt", "0.2.0"],
                           capture_output=True).returncode,
            0, "tilde pre-release must sort BELOW the release for dpkg to treat it as older")

    def test_hyphen_prerelease_sorts_above_and_is_therefore_refused(self):
        self.assertEqual(
            subprocess.run(["dpkg", "--compare-versions", "0.2.0", "lt", "0.2.0-alpha.1"],
                           capture_output=True).returncode,
            0, "the hyphen form orders above the release (Debian reads -alpha as a revision); "
               "the tag-vs-version mapping below is the whole reason the tilde was adopted")

    def test_prerelease_series_orders(self):
        for lower, higher in (("0.2.0~alpha.1", "0.2.0~beta.1"),
                              ("0.2.0~beta.1", "0.2.0~rc.1"),
                              ("0.2.0~rc.1", "0.2.0")):
            with self.subTest(pair=(lower, higher)):
                self.assertEqual(
                    subprocess.run(["dpkg", "--compare-versions", lower, "lt", higher],
                                   capture_output=True).returncode,
                    0)

    def test_the_mapping_rule_holds_for_the_current_line(self):
        """SemVer tag `vX.Y.Z-alpha.N` ↔ Debian `X.Y.Z~alpha.N`: mechanically interchangeable,
        so a release script may generate one from the other without ever asking dpkg again."""
        semver_tag = "v0.2.0-alpha.1"
        debian = semver_tag.removeprefix("v").replace("-alpha.", "~alpha.", 1)
        self.assertEqual(debian, "0.2.0~alpha.1")
        self.assertRegex(debian, DEBIAN_VERSION)
        self.assertEqual(
            subprocess.run(["dpkg", "--compare-versions", debian, "lt", "0.2.0"],
                           capture_output=True).returncode,
            0,
        )


if __name__ == "__main__":
    unittest.main()
