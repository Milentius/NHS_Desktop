"""The offline installer (install.sh) — real-process tests, plan architecture/installer-plan.md.

The installer is pure addition beside the .deb route, so this file never imports the desktop and
never runs the UI: every test drives ``bash install.sh`` as a subprocess under a throwaway HOME
(the ``XDGTestCase`` isolation rule, applied to shell), asserts exact refusal strings, and proves
the anti-shadowing gate G4 *with its paired control* (the same interpreter without ``-P -E`` must
still resolve the repo tree — otherwise the guard proves nothing).

Costly happy-path runs share one class-level installation (install ~6 s on the SBC; no wall-clock
gates here, only subprocess timeouts). C5 (--with-syntax) and C6 (--uninstall) are deliberately
refuse-stubs — asserted as such below.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from nhsd import __version__
from tests.helpers import PROJECT_ROOT

INSTALL_SH = PROJECT_ROOT / "install.sh"
RULES = PROJECT_ROOT / "debian" / "rules"
VENDOR_REQS = PROJECT_ROOT / "debian" / "vendor-requirements.txt"
PYPROJECT = PROJECT_ROOT / "pyproject.toml"
VENDOR_DIR = PROJECT_ROOT / "debian" / "vendor"

INSTALL_TIMEOUT = 600  # one SBC install measured ~6 s; a ceiling, never a timing gate
PROBE_TIMEOUT = 60
BASH = shutil.which("bash") or "/bin/bash"  # absolute: some tests run with a hostile PATH

USER_DIRS = (".config/nhsd", ".local/state/nhsd", ".cache/nhsd", ".local/bin")


def _run(args, home: Path, env_extra=None, cwd=PROJECT_ROOT, timeout=PROBE_TIMEOUT):
    """Drive install.sh as a real subprocess with an isolated HOME and an otherwise real PATH."""
    env = {
        "HOME": str(home),
        "PATH": os.environ["PATH"],
        "TMPDIR": str(home / "tmp"),
        "LANG": "C.UTF-8",
    }
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [BASH, str(INSTALL_SH), *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _fake_home() -> Path:
    home = Path(tempfile.mkdtemp(prefix="nhsd-installer-home-"))
    (home / "tmp").mkdir()
    return home


def _snapshot_user_dirs(real_home: Path) -> dict:
    """(exists, mtime_ns) per protected user dir — the G6 before/after witness."""
    out = {}
    for rel in USER_DIRS:
        p = real_home / rel
        try:
            out[rel] = (True, p.stat().st_mtime_ns)
        except FileNotFoundError:
            out[rel] = (False, None)
    return out


class InstallerSourceDisciplineTest(unittest.TestCase):
    """Static discipline of install.sh: syntax, never-invoked commands, pin-drift guards."""

    @classmethod
    def setUpClass(cls):
        if not INSTALL_SH.is_file():
            raise unittest.SkipTest("install.sh is not present")
        cls.text = INSTALL_SH.read_text(encoding="utf-8")

    def _executable_lines(self):
        """Yield (lineno, line) minus comments, message lines, and heredoc bodies.

        Refusal texts *mention* tools precisely to tell the user what this script will not do;
        the guard is about invocations. A message line is one whose first word is a known emitter.
        """
        first_words = {"#", "echo", "printf", "die", "build_fail", "log"}
        heredoc_end = None
        for i, line in enumerate(self.text.splitlines(), start=1):
            stripped = line.strip()
            if heredoc_end is not None:
                if stripped == heredoc_end:
                    heredoc_end = None
                continue
            if not stripped or stripped[0] == "#":
                continue
            first = stripped.split(maxsplit=1)[0]
            if first in first_words:
                continue
            m = re.search(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_-]*)\1", line)
            if m:
                # The part of the line before the heredoc marker is still real code.
                yield i, line[: m.start()]
                heredoc_end = m.group(2)
                continue
            yield i, line

    def test_bash_syntax_clean(self):
        """Gate G7: bash -n must pass (shellcheck is not installed on this box — reported, not run)."""
        result = subprocess.run(
            ["bash", "-n", str(INSTALL_SH)], capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_never_invokes_pip_curl_wget_apt_sudo(self):
        # `venv --without-pip` is a FLAG NAME, not a pip invocation — the whole point is that no
        # pip exists in the prefix. Strip the literal token before matching.
        banned = re.compile(r"\b(pip|pip3|curl|wget|apt|apt-get|aptitude|sudo|npm)\b")
        offenders = [
            (n, l) for n, l in self._executable_lines()
            if banned.search(l.replace("--without-pip", ""))
        ]
        self.assertEqual(offenders, [], f"forbidden invocations in install.sh: {offenders}")

    def test_never_breaks_system_packages(self):
        self.assertNotIn("--break-system-packages", self.text)

    def test_manifest_matches_debian_rules(self):
        """The two offline routes must ship the byte-identical closure, always, or not at all."""
        rules_m = re.search(r"MANIFEST :=((?:[^\n]*\\\n)*[^\n]*)", RULES.read_text(encoding="utf-8"))
        self.assertIsNotNone(rules_m, "debian/rules MANIFEST not found")
        rules_wheels = set(re.findall(r"([\w.-]+\.whl)", rules_m.group(1)))
        inst_m = re.search(r"MANIFEST=\((.*?)\)", self.text, re.DOTALL)
        self.assertIsNotNone(inst_m)
        inst_wheels = set(re.findall(r"([\w.-]+\.whl)", inst_m.group(1)))
        self.assertEqual(inst_wheels, rules_wheels)

    def test_manifest_matches_vendor_requirements(self):
        """Same wheel set as the frozen closure manifest, canonicalised for wheel filenames."""
        inst_m = re.search(r"MANIFEST=\((.*?)\)", self.text, re.DOTALL)
        wheel_stems = set(re.findall(r"([A-Za-z0-9_]+)-(\d[\w.]*)-py3-none-any\.whl", inst_m.group(1)))
        pins = set()
        for line in VENDOR_REQS.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, _, version = line.partition("==")
            stem = re.sub(r"[-_.]+", "_", name).lower()
            pins.add((stem, version.strip()))
        self.assertEqual(wheel_stems, pins)

    def test_expected_dependency_pins_match_pyproject(self):
        text = PYPROJECT.read_text(encoding="utf-8")
        deps = dict(re.findall(r'"(textual|rich)==([\w.]+)"', text))
        inst = dict(re.findall(r'EXPECT_(TEXTUAL|RICH)="([\w.]+)"', self.text))
        self.assertEqual(inst, {"TEXTUAL": deps["textual"], "RICH": deps["rich"]})

    def test_usage_exit_zero_documents_pending_flags(self):
        home = _fake_home()
        self.addCleanup(shutil.rmtree, home, True)
        result = _run(["--help"], home)
        self.assertEqual(result.returncode, 0, result.stderr)
        for token in ("--with-syntax", "--uninstall", "NOT implemented", "--prefix", "--source"):
            self.assertIn(token, result.stdout)

    def test_unknown_flag_is_rejected(self):
        home = _fake_home()
        self.addCleanup(shutil.rmtree, home, True)
        result = _run(["--frobnicate"], home)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unknown option", result.stderr)


class PreflightMatrixTest(unittest.TestCase):
    """Gate G1: every preflight refusal, tripped individually, exact string, zero writes."""

    def setUp(self):
        self.home = _fake_home()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.prefix = self.home / "target"

    def _assert_refusal(self, result, phrase):
        self.assertNotEqual(result.returncode, 0, f"exit 0: {result.stdout}")
        self.assertIn("ERROR: ", result.stderr)
        self.assertIn(phrase, result.stderr)
        self.assertIn("Nothing was changed.", result.stderr)
        self.assertFalse(self.prefix.exists(), "a refusal must not create the prefix")
        self.assertFalse(Path(str(self.prefix) + ".build").exists(), "refusal created staging")
        leftovers = list((self.home / "tmp").glob("nhsd-install-probe.*"))
        self.assertEqual(leftovers, [], f"probe dirs leaked: {leftovers}")

    def _stub_python(self, body: str) -> dict:
        """Put a fake python3 first on PATH; `body` is the shell payload (exec real python to pass)."""
        bin_dir = self.home / "stub-bin"
        bin_dir.mkdir(exist_ok=True)
        stub = bin_dir / "python3"
        stub.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        stub.chmod(0o755)
        return {"PATH": str(bin_dir) + os.pathsep + os.environ["PATH"]}

    def test_missing_python3(self):
        result = _run(["--prefix", str(self.prefix)], self.home,
                      env_extra={"PATH": "/nonexistent-dir"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no python3 on PATH", result.stderr)
        self.assertIn("Nothing was changed.", result.stderr)
        self.assertFalse(self.prefix.exists())

    def test_python_out_of_band(self):
        env = self._stub_python(
            'for a in "$@"; do case "$a" in *version_info*) exit 3;; esac; done; '
            'exec /usr/bin/python3 "$@"'
        )
        result = _run(["--prefix", str(self.prefix)], self.home, env_extra=env)
        self._assert_refusal(result, "pinned to python 3.13")

    def test_broken_venv_probe(self):
        env = self._stub_python(
            'if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then exit 1; fi; exec /usr/bin/python3 "$@"'
        )
        result = _run(["--prefix", str(self.prefix)], self.home, env_extra=env)
        self._assert_refusal(result, "will not run apt for you")

    def _copied_source(self):
        """Copy of the two inputs the installer reads — the repo tree is never mutated.

        A plain copy, not hardlinks: /tmp and the repo may be different filesystems (measured on
        the SBC), and only the vendor dir matters byte-wise (2.5 MB, instant)."""
        src = self.home / "src"
        (src / "debian").mkdir(parents=True)
        shutil.copytree(PROJECT_ROOT / "nhsd", src / "nhsd")
        shutil.copytree(VENDOR_DIR, src / "debian" / "vendor")
        return src

    def test_missing_wheel(self):
        src = self._copied_source()
        (src / "debian" / "vendor" / "rich-15.0.0-py3-none-any.whl").unlink()
        result = _run(["--prefix", str(self.prefix), "--source", str(src)], self.home)
        self._assert_refusal(
            result, "vendored wheel closure incomplete — missing: rich-15.0.0-py3-none-any.whl"
        )

    def test_extra_wheel(self):
        src = self._copied_source()
        (src / "debian" / "vendor" / "sneaky-9.9-py3-none-any.whl").touch()
        result = _run(["--prefix", str(self.prefix), "--source", str(src)], self.home)
        self._assert_refusal(result, "carries unexpected wheels: sneaky-9.9-py3-none-any.whl")

    def test_not_a_source_tree(self):
        empty = self.home / "empty-src"
        empty.mkdir()
        result = _run(["--prefix", str(self.prefix), "--source", str(empty)], self.home)
        self._assert_refusal(result, "is not an nhsd source tree")

    @unittest.skipUnless(
        subprocess.run(["dpkg", "-S", "/opt/nhsd"], capture_output=True).returncode == 0,
        "dpkg does not claim /opt/nhsd on this box",
    )
    def test_dpkg_owned_target_refused(self):
        result = _run(["--prefix", "/opt/nhsd"], self.home)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("owned by a dpkg package", result.stderr)
        self.assertIn("Nothing was changed.", result.stderr)

    def test_system_tree_refused_even_without_dpkg_claim(self):
        result = _run(["--prefix", "/usr/local/share/nhsd-user"], self.home)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to install into the system tree", result.stderr)

    def test_unmarked_existing_target_refused(self):
        self.prefix.mkdir(parents=True)
        (self.prefix / "someone-elses-file").write_text("keep\n", encoding="utf-8")
        result = _run(["--prefix", str(self.prefix)], self.home)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("was not created by this installer (no INSTALL-INFO marker)", result.stderr)
        self.assertIn("Nothing was changed.", result.stderr)
        self.assertEqual((self.prefix / "someone-elses-file").read_text(encoding="utf-8"), "keep\n")

    def test_prefix_inside_source_refused(self):
        result = _run(["--prefix", str(PROJECT_ROOT / "nested-install")], self.home)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("inside the source tree", result.stderr)
        self.assertFalse((PROJECT_ROOT / "nested-install").exists())

    def test_stale_staging_dir_refused(self):
        Path(str(self.prefix) + ".build").mkdir(parents=True)
        result = _run(["--prefix", str(self.prefix)], self.home)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("staging directory", result.stderr)
        self.assertIn("Nothing was changed.", result.stderr)
        self.assertFalse(self.prefix.exists(), "refusal must not create the prefix either")

    def test_low_space_simulated_via_floor(self):
        result = _run(["--prefix", str(self.prefix)], self.home,
                      env_extra={"NHSD_INSTALLER_MIN_FREE_KB": "999999999999"})
        self._assert_refusal(result, "insufficient space")

    def test_refused_stub_uninstall(self):
        result = _run(["--uninstall"], self.home)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--uninstall flag is recognised but not implemented", result.stderr)
        self.assertIn("chunk C6", result.stderr)
        self.assertIn("Nothing was changed.", result.stderr)

    def test_refused_stub_with_syntax(self):
        result = _run(["--with-syntax", "/tmp"], self.home)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--with-syntax flag is recognised but not implemented", result.stderr)
        self.assertIn("chunk C5", result.stderr)
        self.assertIn("Nothing was changed.", result.stderr)


class InstallLifecycleTest(unittest.TestCase):
    """One sequential lifecycle (install → upgrade → foreign slot → mid-build failure) over a
    shared throwaway HOME, driven as subTests so every stage reports even when one fails.

    Covers gate G3 (staged verify), G4 (anti-shadowing, with its paired controls), G5 (upgrade
    rotation + printed rollback + failure containment), the C4 report content, and — via
    tearDownClass — G6 (the REAL user's config/state/cache/~/.local/bin untouched throughout).
    """

    @classmethod
    def setUpClass(cls):
        if not (VENDOR_DIR.is_dir() and any(VENDOR_DIR.glob("*.whl"))):
            raise unittest.SkipTest("debian/vendor wheel closure not fetched on this box")
        cls.home = _fake_home()
        cls.prefix = cls.home / ".local" / "share" / "nhsd"
        cls.real_home = Path.home()
        cls.before = _snapshot_user_dirs(cls.real_home)
        t0 = time.monotonic()
        cls.first = _run([], cls.home, timeout=INSTALL_TIMEOUT)  # default prefix under fake HOME
        cls.first_seconds = time.monotonic() - t0
        if cls.first.returncode != 0:
            raise AssertionError(
                f"baseline install failed rc={cls.first.returncode}\n"
                f"--stdout--\n{cls.first.stdout}\n--stderr--\n{cls.first.stderr}"
            )

    @classmethod
    def tearDownClass(cls):
        """Gate G6: not one real-user path moved while four installer runs happened."""
        try:
            after = _snapshot_user_dirs(cls.real_home)
            for rel, witness in cls.before.items():
                if witness[0]:
                    exists_now, mtime_now = after[rel]
                    assert exists_now and mtime_now == witness[1], (
                        f"REAL {rel} changed during installer runs: {witness} -> {after[rel]}"
                    )
                else:
                    assert not after[rel][0], f"REAL {rel} was created by installer runs"
        finally:
            shutil.rmtree(cls.home, ignore_errors=True)

    def _bin(self, name):
        return self.prefix / "bin" / name

    def _site(self):
        return next((self.prefix / "lib").glob("python*/site-packages"))

    def test_lifecycle(self):
        with self.subTest("C4 report block"):
            out = self.first.stdout
            self.assertIn("NHSD installed — the one canonical answer", out)
            self.assertIn(str(self.prefix), out)
            self.assertIn(f"nhsd {__version__}", out)
            for line in ("Launch it:", "Prove it:", "On this box (detected, never modified):",
                         "dev checkout:", "tmux:", "hunspell:", "syntax:"):
                self.assertIn(line, out)

        with self.subTest("G3 staged verify reported"):
            self.assertIn(
                f"staged verify passed: nhsd {__version__} (textual 8.2.8, rich 15.0.0)",
                self.first.stdout,
            )

        with self.subTest("installed tree shape"):
            info = self.prefix / "INSTALL-INFO"
            self.assertTrue(info.is_file())
            info_text = info.read_text(encoding="utf-8")
            self.assertIn(f"version={__version__}", info_text)
            self.assertIn("wheels=textual-8.2.8-py3-none-any.whl", info_text)
            site = self._site()
            self.assertTrue((site / "nhsd" / "__init__.py").is_file())
            self.assertTrue((site / "textual-8.2.8.dist-info").is_dir())
            self.assertTrue((site / "nhsd" / "themes").is_dir())  # package-data travels (P6)
            self.assertFalse((self.prefix / "bin" / "activate").exists(), "strip-activate parity")
            self.assertFalse((self.prefix / "bin" / "pip").exists(), "venv must be --without-pip")
            self.assertFalse((self.prefix / "include").exists())
            self.assertTrue((self.prefix / "pyvenv.cfg").is_file())
            self.assertIn("-P -E -m nhsd", self._bin("nhsd").read_text(encoding="utf-8"))
            self.assertIn("-P -E -m nhsd.tmux_wrapper",
                          self._bin("nhsd-tmux").read_text(encoding="utf-8"))

        with self.subTest("G4 anti-shadowing from the repo root, with paired controls"):
            result = subprocess.run(
                [str(self._bin("nhsd")), "--version"], cwd=str(PROJECT_ROOT),
                capture_output=True, text=True, timeout=PROBE_TIMEOUT,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"nhsd {__version__}", result.stdout)
            probe = subprocess.run(
                [str(self._bin("python3")), "-P", "-E",
                 "-c", "import nhsd; print(nhsd.__file__)"],
                cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=PROBE_TIMEOUT,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            resolved = probe.stdout.strip()
            self.assertTrue(resolved.startswith(str(self.prefix) + os.sep),
                            f"launcher flags resolved outside the prefix: {resolved}")
            self.assertFalse(resolved.startswith(str(PROJECT_ROOT)), "resolved the repo tree!")
            control = subprocess.run(  # the guard must be able to fail: without it, shadowing lives
                [str(self._bin("python3")),
                 "-c", "import nhsd; print(nhsd.__file__)"],
                cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=PROBE_TIMEOUT,
            )
            self.assertTrue(control.stdout.strip().startswith(str(PROJECT_ROOT)),
                            "paired control lost the shadowing it must demonstrate: "
                            + control.stdout.strip())
            injected = subprocess.run(
                [str(self._bin("python3")), "-P", "-E",
                 "-c", "import nhsd; print(nhsd.__file__)"],
                cwd="/", capture_output=True, text=True, timeout=PROBE_TIMEOUT,
                env={"PATH": os.environ["PATH"], "PYTHONPATH": str(PROJECT_ROOT)},
            )
            self.assertTrue(injected.stdout.strip().startswith(str(self.prefix) + os.sep),
                            f"PYTHONPATH injected over the prefix: {injected.stdout.strip()}")

        with self.subTest("symlinks created under the throwaway HOME"):
            for name in ("nhsd", "nhsd-tmux"):
                slot = self.home / ".local" / "bin" / name
                self.assertTrue(slot.is_symlink(), f"{slot} not a symlink")
                self.assertEqual(os.readlink(slot), str(self._bin(name)))

        with self.subTest("G5 upgrade rotates, keeps .old, prints rollback"):
            t0 = time.monotonic()
            second = _run([], self.home, timeout=INSTALL_TIMEOUT)
            self.upgrade_seconds = time.monotonic() - t0
            self.assertEqual(second.returncode, 0, second.stderr)
            old = Path(str(self.prefix) + ".old")
            self.assertTrue(old.is_dir(), ".old kept after upgrade")
            self.assertTrue((old / "INSTALL-INFO").is_file(), ".old is missing its marker")
            self.assertIn("Rollback one step:", second.stdout)
            self.assertIn(str(old), second.stdout)
            result = subprocess.run([str(self._bin("nhsd")), "--version"], cwd="/",
                                    capture_output=True, text=True, timeout=PROBE_TIMEOUT)
            self.assertIn(f"nhsd {__version__}", result.stdout)

        with self.subTest("foreign ~/.local/bin/nhsd survives with a warning"):
            slot = self.home / ".local" / "bin" / "nhsd"
            slot.unlink()  # was ours; replace with a foreign regular file
            slot.write_text("#!/bin/sh\necho foreign\n", encoding="utf-8")
            result = _run([], self.home, timeout=INSTALL_TIMEOUT)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(slot.read_text(encoding="utf-8"), "#!/bin/sh\necho foreign\n",
                             "the installer clobbered a foreign ~/.local/bin/nhsd")
            self.assertIn("left in place", result.stdout)

        with self.subTest("G5 mid-build failure: live prefix untouched, staging removed"):
            t0 = time.monotonic()
            result = _run([], self.home, env_extra={"NHSD_INSTALLER_SIMULATE_FAILURE": "verify"},
                          timeout=INSTALL_TIMEOUT)
            self.midfail_seconds = time.monotonic() - t0
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("simulated failure at build stage 'verify'", result.stderr)
            self.assertIn("Live prefix untouched:", result.stderr)
            self.assertFalse(Path(str(self.prefix) + ".build").exists(),
                             "staging tree left behind by a failed build")
            probe = subprocess.run([str(self._bin("nhsd")), "--version"], cwd="/",
                                   capture_output=True, text=True, timeout=PROBE_TIMEOUT)
            self.assertIn(f"nhsd {__version__}", probe.stdout, "live prefix no longer works")

        with self.subTest("no probe dirs leak after the full flow"):
            leftovers = list((self.home / "tmp").glob("nhsd-install-probe.*"))
            self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
