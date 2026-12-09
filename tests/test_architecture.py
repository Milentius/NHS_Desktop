"""Architecture invariants as tests (§2, §10).

These exist so a later model cannot quietly reverse a decision: dependency count, service purity,
layering direction, and the size of the app module.
"""

from __future__ import annotations

import ast
import importlib
import site
import subprocess
import sys
import tempfile
import tomllib
import unittest
from fnmatch import fnmatch
from importlib.metadata import version
from pathlib import Path
from typing import Optional

PACKAGE_ROOT = Path(__file__).resolve().parent.parent / "nhsd"
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# §10: refused until a named milestone justifies them.
FORBIDDEN_IMPORTS = {
    "yaml",
    "platformdirs",
    "psutil",
    "PIL",
    "httpx",
    "orjson",
    "watchdog",
    "tomli_w",
    "click",
    "typer",
    "pydantic",
    "pytest",
}
DECLARED_RUNTIME_DEPS = {"textual", "rich"}


def modules():
    return sorted(PACKAGE_ROOT.rglob("*.py"))


# -- shared detectors (§11 P23 guard-probe audit) ------------------------------------------
# The planted-violation probes and the live guards must run the SAME predicate, or a probe
# proves a lookalike instead of the rule. One function per shape; the guard loops over the
# package, the probe loops over a temp file it just wrote.

#: What `services/*` may import from textual (signal/timer are data plumbing, §2; the UI trio
#: — widgets, screen, app — is not).
SERVICE_UI_MODULES = {"textual.widgets", "textual.screen", "textual.app"}


def service_widget_import_offences(source: str, name: str) -> list[str]:
    tree = ast.parse(source, filename=name)
    offences = []
    for node in ast.walk(tree):
        module = getattr(node, "module", "") or ""
        if module in SERVICE_UI_MODULES:
            offences.append(f"{name} imports {module} — services must be UI-free")
    return offences


#: §0 P1/P6 + §11 P12: names whose framework meaning a definition would shadow.
BANNED_SHADOWS = {"_render", "_name", "scroll_offset"}


def shadowed_internal_offences(source: str, name: str) -> list[str]:
    tree = ast.parse(source, filename=name)
    offences = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in BANNED_SHADOWS:
            offences.append(f"{name}:{node.lineno} def {node.name}")
    return offences


#: §0 P7: MessagePump's own flags — readable, never assigned from UI code.
PUMP_FLAGS = {"_closed", "_closing", "_pruning", "_running", "_task"}


def pump_flag_assignments(source: str, name: str) -> list[str]:
    tree = ast.parse(source, filename=name)
    offences = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AugAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == "self"
                and target.attr in PUMP_FLAGS
            ):
                offences.append(f"{name}:{node.lineno} self.{target.attr}")
    return offences


def publishes_notifications_changed(source: str) -> bool:
    """§11 P13's single-producer predicate: the publish call site, textually."""
    return "notifications_changed.publish" in source


def timer_call_offences(tree: "ast.AST", name: str) -> list[str]:
    """§8/§11 P13: `set_interval`/`set_repeating_timer` calls in a tree, as offences."""
    offences = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"set_interval", "set_repeating_timer"}
        ):
            offences.append(f"{name}:{node.lineno} {node.func.attr}")
    return offences


#: §11 P9: the OSC 52 prefix as it appears in SOURCE TEXT (`"\x1b]52;c;"` built by
#: util/osc52.py and nowhere else). The scan is textual on purpose — the escape can reach
#: the wire written either way, so both spellings are checked.
OSC52_SOURCE_PREFIX = "\\x1b]52"
OSC52_BYTE_PREFIX = "\x1b]52"


def osc52_emitter_offence(source: str, name: str) -> Optional[str]:
    """The predicate behind the seam guard: a hand-built OSC 52 emitter outside util/."""
    if OSC52_SOURCE_PREFIX in source or OSC52_BYTE_PREFIX in source:
        return f"{name} builds an OSC 52 sequence by hand"
    return None


def imported_names(path: Path) -> set[str]:
    """Top-level module names imported (or used via ``from x.y import z``) by a file."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def app_packages() -> set[str]:
    """The names of the real app subpackages — anything else under ``apps/`` is not an app."""
    apps = PACKAGE_ROOT / "apps"
    if not apps.is_dir():
        return set()
    return {
        item.name
        for item in apps.iterdir()
        if item.is_dir() and (item / "__init__.py").is_file() and item.name != "__pycache__"
    }


def referenced_apps(path: Path, known: set[str], apps_dir: Path | None = None) -> set[str]:
    """Every sibling app package a file reaches into, in any of the forms that actually work.

    ``nhsd.apps.x`` (module), ``import nhsd.apps.x`` (dotted name), ``from nhsd.apps import x``
    (alias) and ``from ..x import y`` (relative) all cross the boundary, and a detector that reads
    only one of them is a rule that can be broken by picking another spelling.

    `apps_dir` is a parameter so the detector can be tested against a throwaway tree instead of by
    writing a deliberately bad file into the package.
    """
    apps_dir = PACKAGE_ROOT / "apps" if apps_dir is None else apps_dir
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[:2] == ["nhsd", "apps"] and len(parts) > 2:
                    found.add(parts[2])
        elif isinstance(node, ast.ImportFrom):
            module = node.module.split(".") if node.module else []
            if node.level == 0:
                if module[:2] != ["nhsd", "apps"]:
                    continue
                if len(module) > 2:
                    found.add(module[2])
                else:  # `from nhsd.apps import about, files`
                    found.update(alias.name for alias in node.names)
            else:
                # Relative import: level 1 is the file's own package, so walk up level-1 times.
                anchor = path.parent
                for _ in range(node.level - 1):
                    anchor = anchor.parent
                if anchor != apps_dir:
                    continue
                if module:
                    found.add(module[0])
                else:  # `from .. import files`
                    found.update(alias.name for alias in node.names)
    return found & known


def absolute_import_targets(path: Path, root: Path = PROJECT_ROOT) -> set[str]:
    """Every import in a file, resolved to a dotted absolute name — relative imports included.

    `referenced_apps` above deliberately excludes files outside `apps/`, because it anchors relative
    imports there. This resolver is the other half: it turns `from ..apps import about` in
    `nhsd/shell/anything.py` into `nhsd.apps.about`, which is the spelling that would let the shell
    name an application behind the registry's back (§3).
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    package_parts = list(path.parent.relative_to(root).parts)
    targets: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                # level 1 is the module's own package, so walk up level-1 times.
                anchor = package_parts[: len(package_parts) - (node.level - 1)]
            else:
                anchor = []
            base = anchor + (node.module.split(".") if node.module else [])
            prefix = ".".join(part for part in base if part)
            for alias in node.names:
                targets.add(f"{prefix}.{alias.name}" if prefix else alias.name)
    return targets


def named_app_packages(path: Path, known: set[str], root: Path = PROJECT_ROOT) -> set[str]:
    """Which app packages a file names, however it spells the import.

    `root` is a parameter for the same reason `referenced_apps` takes `apps_dir`: the guard has to be
    testable against a throwaway tree instead of by writing a deliberately bad file into the package.
    """
    found: set[str] = set()
    for dotted in absolute_import_targets(path, root):
        parts = dotted.split(".")
        if parts[:2] == ["nhsd", "apps"] and len(parts) > 2 and parts[2] in known:
            found.add(parts[2])
    return found


class DependencyDisciplineTest(unittest.TestCase):
    def test_no_forbidden_third_party_imports(self):
        offenders: list[str] = []
        for path in modules():
            used = imported_names(path) & FORBIDDEN_IMPORTS
            if used:
                offenders.append(f"{path.relative_to(PROJECT_ROOT)}: {sorted(used)}")
        self.assertEqual(offenders, [], "undeclared dependencies crept in (§10)")

    def test_only_textual_is_imported_from_third_party(self):
        # rich is declared too, but in P0 nothing imports it directly except through textual/Static;
        # if a file does import rich that is still legal, so only unknown names fail here.
        allowed = {"textual", "rich"}
        for path in modules():
            for name in imported_names(path):
                if name in FORBIDDEN_IMPORTS:
                    self.fail(f"{path.name} imports forbidden {name}")
                if name.isidentifier() and name not in allowed and not _is_stdlib_or_local(name):
                    self.fail(f"{path.name} imports undeclared third-party {name}")

    def test_pyproject_declares_exactly_two_runtime_dependencies(self):
        data = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        declared = {requirement.split("[")[0].split("=")[0].split(">")[0].strip() for requirement in data["project"]["dependencies"]}
        self.assertEqual(declared, DECLARED_RUNTIME_DEPS)
        self.assertEqual(data["project"]["requires-python"], ">=3.13")
        # P8 grew the doors from one to two: `nhsd` (the desktop) and `nhsd-tmux` (§7 mitigation
        # 1, the survival wrapper). The assertion stays *exact* on purpose — a third script is a
        # decision, not a drift, and the dependency count never moved.
        self.assertEqual(
            data["project"]["scripts"],
            {"nhsd": "nhsd.__main__:main", "nhsd-tmux": "nhsd.tmux_wrapper:main"},
        )

    def test_dependencies_are_pinned_exactly_as_confirmed(self):
        """Confirmed 2026-10-03: exact pins, so nobody codes against an unverified API surface."""
        data = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(
            sorted(data["project"]["dependencies"]),
            sorted(["textual==8.2.8", "rich==15.0.0"]),
        )

    def test_installed_versions_match_the_pins(self):
        for package, pinned in (("textual", "8.2.8"), ("rich", "15.0.0")):
            with self.subTest(package=package):
                self.assertEqual(version(package), pinned)

    def test_no_requirements_txt_bypasses_pyproject(self):
        self.assertFalse((PROJECT_ROOT / "requirements.txt").exists())

    def test_running_inside_the_project_venv(self):
        """§0/P0 gate: isolation is proven by what is *absent*, not by platformdirs."""
        self.assertTrue(site.ENABLE_USER_SITE is False, "user site-packages must be invisible")
        self.assertEqual(Path(sys.prefix).resolve(), (PROJECT_ROOT / ".venv").resolve())

    def test_packages_outside_the_venv_stay_outside(self):
        for module in ("yaml", "apt"):
            with self.subTest(module=module):
                try:
                    importlib.import_module(module)
                except ImportError:
                    continue
                self.fail(f"{module} is importable, so the venv is not isolated as §0 claims")


    def test_the_dependency_scan_actually_detects(self):
        """§11 P23 probe: the import scan `imported_names` — the predicate the forbidden-
        import guard runs per file — flags planted third-party imports on a temp file and
        stays quiet on stdlib-only source. (The same function the live guard applies to
        every module under `nhsd/`.)"""
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "sneaky.py"
            bad.write_text("import psutil\nfrom yaml import safe_load\nimport textual\n",
                           encoding="utf-8")
            found = imported_names(bad) & FORBIDDEN_IMPORTS
            self.assertEqual(found & {"psutil", "yaml"}, {"psutil", "yaml"},
                             "the scan let a forbidden dependency through")
            good = Path(tmp) / "clean.py"
            good.write_text("import os\nfrom pathlib import Path\nimport rich\n",
                            encoding="utf-8")
            self.assertEqual(imported_names(good) & FORBIDDEN_IMPORTS, set())
            # and the undeclared-third-party rule: a name that is neither stdlib, nhsd,
            # textual, nor rich must be reported by the same predicate the guard uses.
            weird = Path(tmp) / "weird.py"
            weird.write_text("import orjson\n", encoding="utf-8")
            self.assertTrue(imported_names(weird) & {"orjson"})
            self.assertFalse(_is_stdlib_or_local("orjson"))


class LayeringTest(unittest.TestCase):
    def test_services_do_not_import_widgets(self):
        """§2: services may use textual.signal/timer but must know nothing about the UI."""
        for path in (PACKAGE_ROOT / "services").glob("*.py"):
            offences = service_widget_import_offences(
                path.read_text(encoding="utf-8"), path.name)
            self.assertEqual(offences, [], "; ".join(offences))

    def test_no_widget_method_shadows_a_known_textual_internal(self):
        """§0 P1 + §0 P6: two attribute names are framework landmines, banned by AST.

        `Widget._render` overrides Textual's rendering hook and breaks the compositor for the whole
        screen; `Widget._name` is an *attribute*, so a method called `_name` becomes `None` at
        compose time and explodes there, not at definition. Both lessons were bought with broken
        behaviour, so they are kept from coming back by a test rather than by memory.

        P12 adds `scroll_offset` to the list from the same family, bought the same way: Textual's
        `Widget.scroll_offset` is a property returning an `Offset` and feeding the compositor's
        drag-selection maths. The P11 terminal surface re-declared it as a scrollback counter
        returning an `int`, and a text-selection drag over the terminal raised
        `TypeError: unsupported operand type(s) for +: 'Offset' and 'int'` inside Textual's
        reactive watcher (measured on the real PTY). A method/property of that name is banned;
        the scrollback number now answers to its own name. `@property`-decorated defs *are*
        `FunctionDef` nodes, so this single AST scan catches the shadowing shape itself.
        """
        banned = {"_render", "_name", "scroll_offset"}
        offenders: list[str] = []
        self.assertEqual(banned, BANNED_SHADOWS, "the guard and the shared detector must be one rule")
        for path in modules():
            offenders += shadowed_internal_offences(
                path.read_text(encoding="utf-8"),
                str(path.relative_to(PROJECT_ROOT)))
        self.assertEqual(offenders, [], "shadowed Textual internals (§0 P1/P6 + §11 P12 addenda)")

    def test_no_ui_code_assigns_a_textual_pump_internal(self):
        """§0 P7: `Widget._closed`/`_closing`/`_pruning`/`_running` are MessagePump's own flags.

        The P7 terminal view stored its "window is closing" bit in `self._closed` — and silently
        killed the widget's message pump: post_message starts refusing everything, the prune
        handshake never completes, and the window hangs half-removed forever. Same family of bug
        as `_name`/`_render`: an attribute that *reads* like a private is a contract, so in the UI
        layer (apps/, shell/, widgets/, wm/ — everywhere a DOMNode lives) these names may be read
        but never assigned. Services keep their own `_closing` fields legitimately: no pump there.
        """
        forbidden = {"_closed", "_closing", "_pruning", "_running", "_task"}
        offenders: list[str] = []
        self.assertEqual(forbidden, PUMP_FLAGS, "the guard and the shared detector must be one rule")
        for ui_dir in ("apps", "shell", "widgets", "wm"):
            for path in sorted((PACKAGE_ROOT / ui_dir).rglob("*.py")):
                if "__pycache__" in path.parts:
                    continue
                offenders += pump_flag_assignments(
                    path.read_text(encoding="utf-8"), str(path.relative_to(PROJECT_ROOT)))
        self.assertEqual(offenders, [], "assignments to Textual MessagePump internals (§0 P7 addendum)")

    # -- §11 P23 guard-probe audit: each planted violation proves the guard bites, and the
    # clean shape proves it is not a guard that merely survives by being unsatisfiable.

    def test_the_services_ui_import_guard_actually_detects(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = "import os\nfrom textual.widgets import Static\nfrom textual.timer import Timer\n"
            self.assertTrue(service_widget_import_offences(bad, "probe.py"),
                            "the detector let a service import widgets")
            good = "from textual.signal import Signal\nfrom textual.reactive import var\n"
            # reactive is not in the banned trio either; widgets/screen/app are the trio.
            self.assertEqual(service_widget_import_offences(good, "probe.py"), [])
            screen = "from textual.screen import ModalScreen\n"
            self.assertEqual(len(service_widget_import_offences(screen, "probe.py")), 1)
            app = "from textual.app import App\n"
            self.assertEqual(len(service_widget_import_offences(app, "probe.py")), 1)

    def test_the_shadow_name_guard_actually_detects(self):
        shapes = (
            "class W:\n    def _render(self):\n        return None\n",
            "class W:\n    def _name(self):\n        return None\n",
            "class W:\n    @property\n    def scroll_offset(self):\n        return 0\n",
        )
        for source in shapes:
            self.assertEqual(len(shadowed_internal_offences(source, "probe.py")), 1,
                             f"the shadow guard missed: {source!r}")
        clean = "class W:\n    def render_line(self, y):\n        return None\n"
        self.assertEqual(shadowed_internal_offences(clean, "probe.py"), [])

    def test_the_pump_flag_guard_actually_detects(self):
        for flag in sorted(PUMP_FLAGS):
            source = f"class W:\n    def go(self):\n        self.{flag} = True\n"
            self.assertEqual(len(pump_flag_assignments(source, "probe.py")), 1,
                             f"the pump-flag guard missed self.{flag}")
        clean = (
            "class W:\n"
            "    def go(self):\n"
            "        seen = self._closed\n"                # reads are legal
            "        self._mine = not seen\n"             # own names are legal
        )
        self.assertEqual(pump_flag_assignments(clean, "probe.py"), [])

    def test_the_osc52_seam_guard_actually_detects(self):
        planted_source = 'code = "\\x1b]52;c;" + payload\n'      # written as in source
        planted_bytes = "code = '\x1b]52;c;' + payload\n"        # or already escapes
        self.assertIsNotNone(osc52_emitter_offence(planted_source, "probe.py"),
                             "a hand-built OSC 52 prefix slipped through the seam scan")
        self.assertIsNotNone(osc52_emitter_offence(planted_bytes, "probe.py"),
                             "the raw-byte spelling slipped through the seam scan")
        clean = 'from nhsd.util.osc52 import encode\nsequence = encode("x")\n'
        self.assertIsNone(osc52_emitter_offence(clean, "probe.py"))

    def test_settings_and_util_are_pure(self):
        for relative in ("settings.py", "util/paths.py", "util/text.py", "util/osc52.py", "util/i18n.py"):
            path = PACKAGE_ROOT / relative
            self.assertEqual(
                {name for name in imported_names(path) if name in {"textual", "rich"}},
                set(),
                f"{relative} must not depend on the UI layer",
            )

    def test_the_clipboard_has_exactly_one_output_seam(self):
        """§11 P9: OSC 52 leaves through the app's driver and nowhere else.

        Two pinned facts: `util/osc52.py` never names stdout, `print`, or `os.write` (it hands the
        sequence to `app._driver.write`, the channel Textual owns); and no other module in the
        package builds an OSC 52 prefix by hand — one seam, so the cap cannot be bypassed by a
        second emitter (the §1 rule against parallel mechanisms, applied to the wire).
        """
        helper = (PACKAGE_ROOT / "util" / "osc52.py").read_text(encoding="utf-8")
        for forbidden in ("sys.stdout", "sys.stderr", "print(", "os.write"):
            self.assertNotIn(forbidden, helper, "osc52 must not touch the terminal directly")
        builders = []
        for path in sorted(PACKAGE_ROOT.rglob("*.py")):
            if "__pycache__" in path.parts or path.name == "osc52.py":
                continue
            offence = osc52_emitter_offence(path.read_text(encoding="utf-8"),
                                            str(path.relative_to(PROJECT_ROOT)))
            if offence:
                builders.append(offence)
        self.assertEqual(builders, [], "a second OSC 52 emitter would bypass the bounded seam")

    def test_p2_apps_exist_and_are_small(self):
        """§2: one app = one subpackage of at most three files. They arrived with P2 (§11)."""
        apps = PACKAGE_ROOT / "apps"
        self.assertTrue(apps.is_dir(), "P2 shipped apps/")
        for name in ("about", "system", "files"):
            self.assertTrue((apps / name / "view.py").is_file(), f"apps/{name}/view.py is required")
        for package in apps.iterdir():
            if not package.is_dir() or package.name == "__pycache__":
                continue
            files = [item for item in package.iterdir() if item.is_file() and item.suffix == ".py"]
            self.assertLessEqual(
                len(files), 3, f"apps/{package.name} has {len(files)} files: it is two apps or a service"
            )

    def test_no_app_imports_another_app(self):
        """§2's extensibility rule: apps are independent. A grep test is enough — no plugin API needed.

        An app package importing *its own* module (`apps/system/__init__.py` → `apps.system.view`) is
        the package, not a crossing. Files directly under `apps/` are excluded on purpose: from P3 that
        is where `registry.py` lives, and the registry is the one thing allowed to know every app (§3).
        """
        known = app_packages()
        self.assertTrue(known, "apps/<name>/ packages should exist by P2")
        apps_dir = PACKAGE_ROOT / "apps"
        offenders: list[str] = []
        for path in sorted(apps_dir.rglob("*.py")):
            if "__pycache__" in path.parts or path.parent == apps_dir:
                continue
            own = path.parent.name
            for other in sorted(referenced_apps(path, known, apps_dir) - {own}):
                offenders.append(f"{path.relative_to(PROJECT_ROOT)} reaches into app {other!r}")
        self.assertEqual(offenders, [], "one app must never reach into another (§1 rule 4)")

    def test_app_crossing_detector_actually_detects(self):
        """A guard that cannot fail is not a guard: every import spelling is checked on a fake tree."""
        known = app_packages()
        self.assertIn("about", known)
        with tempfile.TemporaryDirectory(prefix="nhsd-probe-") as tmp:
            root = Path(tmp) / "nhsd" / "apps"
            victim = root / "about"
            victim.mkdir(parents=True)
            (victim / "__init__.py").write_text("", encoding="utf-8")
            offender = root / "system" / "probe.py"
            offender.parent.mkdir(parents=True)
            forms = {
                "absolute module": "from nhsd.apps.about.view import AboutView\n",
                "dotted import": "import nhsd.apps.about\n",
                "package alias": "from nhsd.apps import about\n",
                "relative module": "from ..about import AboutView\n",
                "relative alias": "from .. import about\n",
            }
            for label, source in forms.items():
                offender.write_text(source, encoding="utf-8")
                self.assertIn(
                    "about",
                    referenced_apps(offender, known, root),
                    f"the detector misses the {label} form of an app crossing",
                )
            # Its own package must not count, and neither must a non-app name under apps/.
            offender.write_text("from nhsd.apps.system.view import SystemView\n", encoding="utf-8")
            self.assertEqual(referenced_apps(offender, known, root) - {"system"}, set())
            offender.write_text("from nhsd.apps import registry\n", encoding="utf-8")
            self.assertEqual(referenced_apps(offender, known, root), set())

    #: §11 P8 "launch boundary": the two modules whose job is *becoming* nhsd, not parenting it.
    #: `os.execv`/`execvp` replace the running process — no child is created, nothing is left to
    #: track, signal or reap — so the "argv is executed in exactly one place" rule (about the
    #: desktop's children) does not own them, and §5's launcher stays the one process *parent*.
    #: Every other name in the forbidden set — `os.system`, `os.popen`, `spawnl`, `spawnv`,
    #: `create_subprocess*`, importing `subprocess` — is banned everywhere outside the launcher.
    LAUNCH_BOUNDARY = ("__main__.py", "tmux_wrapper.py")

    @staticmethod
    def _spawn_calls(tree: "ast.AST") -> list[tuple[int, str]]:
        """Every spawn/replace call in a parsed module, as (line, dotted-name) — AST, not text."""
        found: list[tuple[int, str]] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if getattr(node.func.value, "id", "") == "os" and node.func.attr in {
                "system",
                "popen",
                "execv",
                "execve",
                "execvp",
                "spawnl",
                "spawnv",
            }:
                found.append((node.lineno, f"os.{node.func.attr}"))
            if node.func.attr.startswith("create_subprocess"):
                found.append((node.lineno, node.func.attr))
        return found

    def test_only_the_launcher_spawns_processes(self):
        """§5: `launcher.py` is the only place argv becomes a child. AST, not text: a docstring
        that says "never shell=True" must not count as using it.

        P8's one amendment, and the smallest possible one: the *launch boundary*
        (`__main__.py`, `tmux_wrapper.py`) may `os.exec*` — the restart and the tmux wrap replace
        this process rather than spawn one, which is exactly how §7 demands both be done. The
        boundary is pinned per-name, probed below, and everything a parent could leak still fails
        this test in these files too.
        """
        launcher = PACKAGE_ROOT / "services" / "launcher.py"
        offenders = []
        for path in modules():
            if path == launcher:
                continue
            names = imported_names(path)
            if "subprocess" in names:
                offenders.append(f"{path.relative_to(PROJECT_ROOT)}: imports subprocess")
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for _line, dotted in self._spawn_calls(tree):
                if path.name in self.LAUNCH_BOUNDARY and dotted in {
                    "os.execv",
                    "os.execve",
                    "os.execvp",
                }:
                    continue  # replaces this process; creates no child (§11 P8 note)
                offenders.append(f"{path.relative_to(PROJECT_ROOT)}: {dotted}()")
        self.assertEqual(offenders, [])

    def test_the_launch_boundary_is_pinned_to_replacing_not_spawning(self):
        """A guard that cannot fail is not a guard: the exemption must not smuggle a child in.

        Probes against a throwaway tree: inside the boundary, `os.system`, `subprocess` and
        `create_subprocess_exec` still offend; outside it, even `os.execv` still offends; and
        only `os.exec*` *as a call* is exempted — a docstring word cannot trip it (§5's lesson).
        """
        with tempfile.TemporaryDirectory(prefix="nhsd-boundary-") as tmp:
            root = Path(tmp) / "nhsd"
            root.mkdir()
            probe = root / "tmux_wrapper.py"  # boundary name, wrong behaviour
            probe.write_text(
                "import asyncio, os, subprocess\n"
                "os.system('sync')\n"
                "os.execv('x', ['x'])\n"
                "asyncio.create_subprocess_exec('ls')\n",
                encoding="utf-8",
            )
            tree = ast.parse(probe.read_text(encoding="utf-8"))
            calls = [dotted for _line, dotted in self._spawn_calls(tree)]
            self.assertIn("os.system", calls)
            self.assertIn("create_subprocess_exec", calls)
            self.assertIn("os.execv", calls, "the detector sees the call; the allow-list is the *choice*")
            self.assertIn("subprocess", imported_names(probe), "and the import rule is name-blind")
            other = root / "workspace.py"  # same exec, outside the boundary
            other.write_text("import os\nos.execv('x', ['x'])\n", encoding="utf-8")
            offenders = [
                dotted
                for _line, dotted in self._spawn_calls(ast.parse(other.read_text(encoding="utf-8")))
                if not (other.name in self.LAUNCH_BOUNDARY and dotted in {"os.execv"})
            ]
            self.assertEqual(offenders, ["os.execv"], "outside the boundary os.execv still offends")
            prose = root / "settings.py"
            prose.write_text('"""os.execv appears in prose only."""\n', encoding="utf-8")
            self.assertEqual(self._spawn_calls(ast.parse(prose.read_text(encoding="utf-8"))), [])

    def test_no_shell_execution_anywhere(self):
        """§9: the launcher builds argv and execs it. Nothing in this codebase may hand a string to
        a shell, and the check is on the syntax (`shell=True` as a keyword), not the prose."""
        offenders = []
        for path in modules():
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True:
                        offenders.append(f"{path.relative_to(PROJECT_ROOT)}:{node.lineno} shell=True")
            source = path.read_text(encoding="utf-8")
            for line_number, line in enumerate(source.splitlines(), 1):
                code = line.split("#")[0]
                if "import subprocess" in code and path != PACKAGE_ROOT / "services" / "launcher.py":
                    offenders.append(f"{path.relative_to(PROJECT_ROOT)}:{line_number} imports subprocess")
        self.assertEqual(offenders, [])

class TermPurityTest(unittest.TestCase):
    """§11 P10 gate 5: `nhsd/term` is a pure library — stdlib-only imports, no Textual, no pty,
    no filesystem, no process, no socket, no thread.

    The allow-list is exact rather than "no textual": a parser that reached for `os` or
    `subprocess` or `asyncio` would already be breaking P10's boundary ("zero Textual imports,
    zero pty contact"), and §10's two-package stack is the same rule seen from the other side.
    Purity is checked twice: statically (AST, every file) and *actually* — a fresh interpreter
    imports the package and asserts `textual`/`rich`/`pty` never entered `sys.modules`, the
    `python -c`-level check the phase's gate text names.
    """

    TERM_PACKAGE = PACKAGE_ROOT / "term"

    #: The exact stdlib surface the pure package may import. Anything not listed offends,
    #: including stdlib that would mean the package grew an arm P11 owns (io, os, pty, socket,
    #: subprocess, asyncio, threading, time).
    ALLOWED_IMPORTS = {
        "__future__",
        "codecs",
        "collections",
        "dataclasses",
        "enum",
        "re",
        "typing",
        "unicodedata",
    }

    #: Builtins that would mean file/process/UI contact from a model that must have none.
    FORBIDDEN_BUILTIN_CALLS = {"open", "exec", "eval", "compile", "input"}

    def term_files(self) -> list[Path]:
        return [
            path
            for path in sorted(self.TERM_PACKAGE.rglob("*.py"))
            if "__pycache__" not in path.parts
        ]

    def _violations(self, path: Path) -> list[str]:
        """Every purity breach in one term file: import outside the allow-list, a relative
        import escaping the package, or a contact-bearing builtin call."""
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        found: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] not in self.ALLOWED_IMPORTS:
                        found.append(f"{path.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0:
                    root = (node.module or "").split(".")[0]
                    if root not in self.ALLOWED_IMPORTS:
                        found.append(f"{path.name}:{node.lineno} from {node.module} import")
                elif node.level > 1:
                    # level 1 is this package; deeper walks out of nhsd.term into the desktop.
                    found.append(f"{path.name}:{node.lineno} relative import escapes nhsd.term")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in self.FORBIDDEN_BUILTIN_CALLS:
                    found.append(f"{path.name}:{node.lineno} calls {node.func.id}()")
        return found

    def test_the_package_exists_and_ships_only_pure_files(self):
        files = self.term_files()
        self.assertTrue((self.TERM_PACKAGE / "__init__.py").is_file(), "P10 shipped nhsd/term/")
        self.assertGreaterEqual(len(files), 4, "screen, parser, attrs, init — no orphan modules")

    def test_term_imports_stay_inside_the_allow_list(self):
        offenders: list[str] = []
        for path in self.term_files():
            offenders.extend(self._violations(path))
        self.assertEqual(offenders, [], "nhsd/term lost its purity (§11 P10 gate 5)")

    def test_term_is_importable_in_a_clean_process_without_the_ui(self):
        """The gate's own words: `python -c "import nhsd.term..."` — and no textual/rich/pty
        appears in the interpreter's module table afterwards. A real child process, not a mock."""
        probe = (
            "import sys; import nhsd.term as term;"
            "s = term.Screen(4, 8); p = term.Parser(s);"
            "p.feed(b'\\x1b[31mhi\\x1b[0m\\n');"
            "assert s.cell(0, 0).attrs.fg == 1 and s.line_text(1) == '', s.snapshot();"
            "assert term.TERM == 'xterm-256color';"
            "bad = sorted({m.split('.')[0] for m in sys.modules} & {'textual', 'rich', 'pty'});"
            "print(','.join(bad)); sys.exit(1 if bad else 0)"
        )
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, f"impure modules imported: {result.stdout!r}")
        self.assertEqual(result.stdout.strip(), "")

    def test_the_purity_detector_actually_detects(self):
        """A guard that cannot fail is not a guard — every breach shape is probed on a fake tree."""
        with tempfile.TemporaryDirectory(prefix="nhsd-term-purity-") as tmp:
            package = Path(tmp) / "nhsd" / "term"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("", encoding="utf-8")
            self.TERM_PACKAGE, keep = package, self.TERM_PACKAGE
            try:
                probe = package / "bad.py"
                breaches = {
                    "textual import": "from textual import widgets\n",
                    "pty import": "import pty\n",
                    "os import": "import os.path\n",
                    "escape the package": "from ..launcher import service\n",
                    "desktop import": "import nhsd.app\n",
                    "filesystem": "def go():\n    return open('x')\n",
                    "eval": "def run(code):\n    return eval(code)\n",
                }
                for label, source in breaches.items():
                    probe.write_text(source, encoding="utf-8")
                    self.assertTrue(self._violations(probe), f"the detector missed {label}")
                probe.write_text(
                    "from __future__ import annotations\n"
                    "import codecs, unicodedata\n"
                    "from .attrs import Attrs\n",
                    encoding="utf-8",
                )
                self.assertEqual(self._violations(probe), [], "legal term code must pass")
            finally:
                self.TERM_PACKAGE = keep


class RegistryRuleTest(unittest.TestCase):
    """§3's "adding an app must touch exactly two places", as a rule rather than as prose.

    The two places are the app's own subpackage (which declares its `AppSpec`) and one line in
    `apps/registry.py` (which lists it). Anything else that had to change for P2's three apps — the
    shell's id→record map, its `_build_app` if-chain — is gone, and these tests keep it gone.
    """

    def test_the_registry_and_the_app_packages_agree_in_both_directions(self):
        importlib.import_module("nhsd.apps.registry")
        from nhsd.apps import registry

        known = app_packages()
        self.assertTrue(known, "apps/<name>/ packages should exist from P2 on")
        self.assertEqual(
            {app_spec.id for app_spec in registry.APPS},
            known,
            "a package with no registry line is invisible; a registry line with no package is a bug",
        )
        self.assertEqual(
            len(registry.APPS), len(known), "one registry line per app, and no duplicates"
        )

    def test_each_app_package_declares_its_own_spec(self):
        from nhsd.apps import AppSpec

        for name in sorted(app_packages()):
            package = importlib.import_module(f"nhsd.apps.{name}")
            with self.subTest(app=name):
                self.assertIsInstance(
                    getattr(package, "SPEC", None),
                    AppSpec,
                    f"apps/{name}/__init__.py must export SPEC — that is the subpackage's half of §3",
                )
                self.assertEqual(
                    package.SPEC.id,
                    name,
                    "the id is the package name, so a session file or a key cannot point at a typo",
                )

    def test_only_the_registry_names_an_app(self):
        """§3: the shell reaches apps through `DesktopContext`, never by importing one."""
        known = app_packages()
        apps_dir = PACKAGE_ROOT / "apps"
        offenders = []
        for path in modules():
            if apps_dir in path.parents:
                continue  # app-internal imports are the app's own business (§2 rule)
            named = named_app_packages(path, known)
            if named:
                offenders.append(f"{path.relative_to(PROJECT_ROOT)}: {sorted(named)}")
        self.assertEqual(
            offenders, [], "only apps/registry.py may name applications — open them through the registry"
        )

    def test_the_start_menu_reaches_the_desktop_through_the_shell_only(self):
        """Post-P23 enhancement, the §3's-boundary rule re-aimed: only the shell imports the
        start menu; no app, service or the registry names it (the menu is a shell surface,
        not an application — the same guard the notification view lives under)."""
        importers = set()
        for path in PACKAGE_ROOT.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            targets = absolute_import_targets(path)
            if any(t.startswith("nhsd.widgets.startmenu") for t in targets):
                importers.add(str(path.relative_to(PROJECT_ROOT)))
        self.assertEqual(importers, {"nhsd/shell/workspace.py"},
                         "the start menu grew an import path around the shell")

    def test_the_desktop_tiles_reach_the_desktop_through_the_shell_only(self):
        """Post-P23 enhancement, same boundary rule as the start menu and the tray view: the
        tile grid is a shell surface mounted in the window layer, not an application — only
        the shell imports it, and the entries it paints stay registry/settings *data* (§3)."""
        importers = set()
        for path in PACKAGE_ROOT.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            targets = absolute_import_targets(path)
            if any(t.startswith("nhsd.widgets.tiles") for t in targets):
                importers.add(str(path.relative_to(PROJECT_ROOT)))
        self.assertEqual(importers, {"nhsd/shell/workspace.py"},
                         "the desktop tiles grew an import path around the shell")

    def test_the_shell_holds_no_app_specific_branching(self):
        """P2's `_build_app` if-chain and id→record map are gone (§11 P3); neither may come back."""
        source = (PACKAGE_ROOT / "shell" / "workspace.py").read_text(encoding="utf-8")
        for fragment in ("_build_app", "_app_records", "def _build"):
            self.assertNotIn(fragment, source, f"{fragment} is the pre-registry way to name apps")
        for name in sorted(app_packages()):
            self.assertNotIn(
                f"'{name}'",
                # the key bindings legitimately name ids; the *shell code* must not branch on them
                "\n".join(
                    line
                    for line in source.splitlines()
                    if "Binding(" not in line and not line.strip().startswith("#")
                ),
                f"workspace.py branches on the app {name!r} instead of asking the registry",
            )

    def test_app_import_resolver_actually_resolves(self):
        """A guard that cannot fail is not a guard: the relative spelling is the one that hides."""
        known = app_packages()
        self.assertIn("about", known)
        with tempfile.TemporaryDirectory(prefix="nhsd-resolve-") as tmp:
            root = Path(tmp)
            shell_dir = root / "nhsd" / "shell"
            shell_dir.mkdir(parents=True)
            probe = shell_dir / "workspace.py"
            spellings = {
                "relative package": "from ..apps import about\n",
                "relative module": "from ..apps.about.view import AboutView\n",
                "absolute alias": "from nhsd.apps import about\n",
                "absolute module": "from nhsd.apps.about import view\n",
                "dotted import": "import nhsd.apps.about\n",
            }
            for label, source in spellings.items():
                probe.write_text(source, encoding="utf-8")
                self.assertEqual(
                    named_app_packages(probe, known, root),
                    {"about"},
                    f"the resolver misses the {label} spelling",
                )
            probe.write_text("from nhsd.apps.registry import spec\n", encoding="utf-8")
            self.assertEqual(named_app_packages(probe, known, root), set(), "registry is not an app")


class ConfirmedDecisionTest(unittest.TestCase):
    """Decisions the user made on 2026-10-03, kept true by tests rather than by prose.

    See architecture.md §14 "Confirmed 2026-10-03".
    """

    def _all_bindings(self):
        """Every class binding the desktop ships.

        C4 retarget (named): `KeyHelpScreen` left the tree with the overlay, so the helper is the
        two classes that remain — and it stays a *helper*, not a weaker question: the pins below
        still check the full union, and the help surface's own table is asserted against the real
        bindings in `tests/test_wm.py::HelpAppTest` and `tests/test_help.py`.
        """
        from nhsd.app import NhsdApp
        from nhsd.shell.workspace import WorkspaceScreen

        return [
            binding
            for screen in (NhsdApp, WorkspaceScreen)
            for binding in screen.BINDINGS
        ]

    def test_maximise_is_implemented_but_deliberately_unbound(self):
        """§14: maximise exists and has no trigger. C4 keeps the pin AT STRENGTH and adds the
        visibility half the retired overlay used to carry by construction.

        Old: the absence check alone (the overlay could not document a key that was not bound, so
        "unbound" was also "invisible"). New: the same absence check, PLUS the help table's keyless
        row — the sheet now states the ruling out loud, with an empty key column, and the row must
        be unique and must stay the only keyless claim. A future chunk that binds maximise breaks
        the first assertion; one that drops the sentence breaks the second; one that invents a
        second keyless row breaks the count.
        """
        from nhsd.app import NhsdApp
        from nhsd.shell import actions
        from nhsd.shell.workspace import WorkspaceScreen
        from nhsd.wm.manager import WindowManager

        self.assertTrue(hasattr(WindowManager, "maximise"))
        triggered = [binding.key for binding in self._all_bindings() if "maximis" in binding.action]
        self.assertEqual(
            triggered, [], "maximise has no documented trigger — do not invent one (§14)"
        )
        table = actions.table(NhsdApp, WorkspaceScreen)
        keyless = [what for key, what in table if not key]
        self.assertEqual(len(keyless), 1, f"the table carries {len(keyless)} keyless claims: {keyless}")
        self.assertIn("maximise", keyless[0].lower(), "the keyless row is no longer §14's maximise")
        self.assertIn("unbound", keyless[0].lower(), "the row stopped stating that nothing triggers it")

    def test_p1_demo_scaffolding_is_gone(self):
        """P2 replaced the `ctrl+o` demo window with real apps (architecture.md §14 amended in P2)."""
        demo = [binding for binding in self._all_bindings() if "demo" in binding.action]
        self.assertEqual(demo, [], "the temporary demo key must not survive into P2")
        source = (PACKAGE_ROOT / "shell" / "workspace.py").read_text(encoding="utf-8")
        self.assertNotIn("PlaceholderBody", source, "P1 placeholder body is test content now")

    def test_p2_app_and_launcher_keys_are_bound(self):
        """Every surviving P2-era surface is reachable from the keyboard, and documented in the
        help overlay (§7). C2 ruling R1 retargets this pin by name: it once proved ctrl+a/s/f/r
        bound; the launch chords are freed (only the terminal rail stays), so the proof is now
        `ctrl+r` + `ctrl+t` bound+documented — PLUS the positive absence of every freed chord,
        which is the same strength seen from the other side (a rail creeping back fails here).

        C4 retarget (named): "documented in the help overlay" is now "documented in the help
        table", read from `shell/actions.py:table()` — the surface moved, the sentence did not.
        `?` is asserted too: it is still bound and still documented, only at a new destination.
        """
        from nhsd.app import NhsdApp
        from nhsd.shell import actions
        from nhsd.shell.workspace import WorkspaceScreen

        bound = {binding.key for binding in self._all_bindings()}
        for key, action in (
            ("ctrl+r", "run_command"),
            ("ctrl+t", "open_app"),
        ):
            self.assertIn(key, bound, f"{key} ({action}) is not bound")
        documented = {key for key, _ in actions.table(NhsdApp, WorkspaceScreen)}
        for key in ("ctrl+r", "ctrl+t", "question_mark"):
            self.assertIn(key, documented, f"{key} is bound but not documented (§4)")
        for freed in ("ctrl+a", "ctrl+s", "ctrl+f", "ctrl+l", "ctrl+g",
                      "ctrl+backslash", "ctrl+@", "ctrl+b"):
            self.assertNotIn(freed, bound, f"{freed} was freed by C2 (R1/R3) — no rail came back")
        for digit in range(1, 10):
            self.assertNotIn(f"alt+{digit}", bound, f"alt+{digit} was retired by C2 (R2)")
        self.assertNotIn("ctrl+shift+enter", bound, "the DEFERRED chord stays unbound (owner)")

    def test_taskbar_click_focuses_rather_than_toggles_minimise(self):
        """Behaviour-level guard; see tests/test_wm.py for the interaction test itself."""
        source = (PACKAGE_ROOT / "shell" / "workspace.py").read_text(encoding="utf-8")
        handler = source.split("def on_window_button_clicked", 1)
        self.assertEqual(len(handler), 2, "taskbar click handler disappeared")
        body = handler[1].split("\n    def ", 1)[0]
        self.assertIn("focus", body)
        self.assertNotIn("minimise", body, "taskbar clicks must not minimise (§14)")

    def test_taskbar_carries_the_documented_affordance_set(self):
        """The taskbar's compose set, pinned — §11 P23 item C, amended by the post-P23
        enhancement, the layout refactor (owner, 2026-10-18), and the session-door relocation
        (owner, 2026-12-03).

        P23 pinned the *absence* of a launcher chip and named the condition: "a Start-style
        button requires a documented decision, never drift". The enhancement record in
        `architecture/development-notes.md` (2026-10-17) is that decision: `◆ start` leads the
        row at the bottom-left. The refactor then moved the hint line up to the top bar and
        paired the tray with the clock at the bottom-right; the 2026-12-01 record added the
        switcher between them. The 2026-12-03 relocation record took `⏻ session` out of the
        row altogether — a machine-power door no longer sits one stray click from the window
        buttons — so the strip's affordances are exactly
        `[StartButton, WindowButtons, TrayButton, WorkspaceSwitcher, ClockChip]`, and the
        panel's are `[info, hints, session]` — identity left, the hint line stretching and
        taking the squeeze (`1fr`, tail clipped inside its own box), the session door flush
        right where the config text used to sit. Both pins exist so the next affordance still
        has to arrive through a record, not drift. `ctrl+p` remains the keyboard's launcher;
        the menu is the mouse door onto the same registry (README, Start menu & taskbar clock).
        """
        import asyncio as _asyncio

        from nhsd.app import NhsdApp
        from nhsd.shell.panel import DesktopPanel, PanelHints, SessionButton
        from nhsd.shell.taskbar import (
            ClockChip, StartButton, Taskbar, TrayButton, WindowButtons,
            WorkspaceSwitcher,
        )

        async def compose_sets():
            app = NhsdApp()
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.pause()
                taskbar = app.screen.query_one(Taskbar)
                panel = app.screen.query_one(DesktopPanel)
                return ([type(child) for child in taskbar.children],
                        [child for child in panel.children])

        children, panel_children = _asyncio.run(compose_sets())
        self.assertEqual(
            children,
            [StartButton, WindowButtons, TrayButton, WorkspaceSwitcher, ClockChip],
            "the taskbar's affordances are the documented set (§14; §11 P23 item C as amended "
            "by the post-P23 enhancement record, the 2026-10-18 layout refactor record and the "
            "2026-12-01 workspace-switcher record in architecture/development-notes.md, and by "
            "the 2026-12-03 session-door relocation record: `⏻ session` left the row — the set "
            "changed BY OWNER DECISION, the pin is not weakened; visibility of the switcher is "
            "gated at display level by `workspace.show_switcher`)",
        )
        info, hints, session = panel_children
        self.assertEqual(
            [info.id, type(hints).__name__, type(session).__name__],
            ["panel-info", "PanelHints", "SessionButton"],
            "the top bar is identity, hint line, session door — left to right (§2; the hint "
            "line is the row's only stretchable child so the door is reachable at the §7 "
            "floor, and the 2026-12-03 relocation put the door where the ` cfg …` text sat)",
        )


class ShellShapeTest(unittest.TestCase):
    def test_app_module_stays_small(self):
        lines = len((PACKAGE_ROOT / "app.py").read_text(encoding="utf-8").splitlines())
        # P8 adds exactly one documented thing here (the `restart_requested` flag main() reads),
        # which lifts the floor 150 → 155; P9 adds exactly one too — the `copy_to_clipboard`
        # override, which must live on the App class because it *is* the seam 8.2.8's widgets
        # call (the policy itself lives in `util/osc52.py`), lifting 160 → 190. C2 lifts it once
        # more (190 → 210): the documented step is `handle_bindings_clash`, which is likewise an
        # App seam Textual calls (the bookkeeping itself lives in `shell/keymap.py`). The guard
        # measures drift toward a god object, not a line count of record; the next phase that
        # needs more belongs in shell/ or services/.
        self.assertLessEqual(lines, 210, "app.py is drifting into a god object (§2)")

    def test_no_backup_or_duplicate_files(self):
        junk = [
            path.name
            for path in PROJECT_ROOT.rglob("*")
            if path.is_file() and (".backup" in path.name or path.name.endswith((".orig", ".rej")))
        ]
        self.assertEqual(junk, [])

    def test_virtualenv_is_ignored(self):
        gitignore = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        entries = {line.strip() for line in gitignore if line.strip() and not line.startswith("#")}
        for required in (".venv/", "__pycache__/", "*.py[cod]", ".pytest_cache/", ".coverage", "htmlcov/"):
            self.assertIn(required, entries)


def _is_stdlib_or_local(name: str) -> bool:
    import sys

    return name in sys.stdlib_module_names or name == "nhsd"


class DeletionSafetyTest(unittest.TestCase):
    """§9/§11 P4: `shutil.rmtree()` is not in this codebase, and the test proves that by parsing it.

    A directory "delete" that reaches `rmtree` is an unrestricted recursive delete wearing a UI costume,
    and the only defence that survives a careless later edit is one that fails the build. `tests/` and
    `.qwen/` may use `rmtree` — this guards the shipped package only, where the rule is about what the
    *user's* files are exposed to.

    The same lesson as `test_apps_subpackages_are_bounded`: the detector is probed before it is trusted,
    because a `Name`-shaped AST test would pass this suite while `rmtree = shutil.rmtree` shipped.
    """

    #: Everything that can remove a tree in one call. `os.rmdir` is absent on purpose: it only removes
    #: an *empty* directory, which is what §9 asks for.
    FORBIDDEN = {
        "shutil.rmtree",
        "shutil.move",  # falls back to copy + rmtree across filesystems
        "os.removedirs",  # removes empty directories, i.e. recurses upward
        "os.fwalk",  # walking a tree to delete it is the same mistake with a different name
        # §11 P14: a copy built on shutil is a deletion risk wearing a copy's clothes —
        # `copytree(dirs_exist_ok=True)` replaces what exists, and every copy entry point is
        # one call away from that. The phase's copies are hand-rolled for the same reason
        # the trash is: temp + `os.replace`, refuse first, roll back only via the trash.
        "shutil.copytree",
        "shutil.copy",
        "shutil.copy2",
        "shutil.copyfile",
    }

    @staticmethod
    def _dotted(node: ast.AST) -> Optional[str]:
        """`a.b.c` for an attribute chain rooted on a name; None when it is rooted on a call."""
        parts: list[str] = []
        current = node
        while isinstance(current, ast.Attribute):
            parts.append(current.attr)
            current = current.value
        if not isinstance(current, ast.Name):
            return None
        parts.append(current.id)
        return ".".join(reversed(parts))

    def _calls(self, path):
        """Every `name(...)` and `name.name(...)` call in the file, as a dotted string."""
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        out: list[tuple[int, str]] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            dotted = self._dotted(node.func)
            if dotted is not None:
                out.append((node.lineno, dotted))
        return out

    def test_the_launcher_is_still_the_only_module_importing_pty(self):
        """§5/P7: the pty lives where argv does. One module may `import pty`."""
        offenders = [
            str(path.relative_to(PROJECT_ROOT))
            for path in modules()
            if "pty" in imported_names(path)
            and path != PACKAGE_ROOT / "services" / "launcher.py"
        ]
        self.assertEqual(offenders, [], "pty handling outside the launcher splits the process owner")

    def test_no_recursive_delete_appears_in_the_package(self):
        hits = []
        for path in sorted(PACKAGE_ROOT.rglob("*.py")):
            for line, dotted in self._calls(path):
                last = dotted.rsplit(".", 1)[-1]
                # `rmtree` counts whether it is spelled `shutil.rmtree(...)` or imported bare: both
                # delete a tree, and the bare form is exactly what a Name-only test would have missed.
                if dotted in self.FORBIDDEN or last in {
                    "rmtree", "removedirs", "fwalk", "copytree", "copyfile", "copy2",
                }:
                    hits.append(f"{path.relative_to(PROJECT_ROOT)}:{line} calls {dotted}()")
        self.assertEqual(hits, [], "§9: deletion is a rename into the trash, never a recursive delete")

    def test_the_deletion_detector_actually_detects(self):
        """A guard that cannot fail is not a guard."""
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / "probe.py"
            probe.write_text(
                "import shutil\n"
                "from shutil import rmtree, copytree\n"
                "import os\n"
                "def go(p):\n"
                "    shutil.rmtree(p)\n"
                "    rmtree(p)\n"
                "    shutil.move(p, 'q')\n"
                "    os.removedirs(p)\n"
                "    shutil.copytree(p, 'q', dirs_exist_ok=True)\n"
                "    copytree(p, 'q')\n"
                "    shutil.copy2(p, 'q')\n"
                "    obj = Thing()\n"
                "    obj.helper.rmtree(p)\n",
                encoding="utf-8",
            )
            found = {dotted for _line, dotted in self._calls(probe)}
            self.assertIn("shutil.rmtree", found)
            self.assertIn("shutil.move", found)
            self.assertIn("os.removedirs", found)
            self.assertIn("shutil.copytree", found, "§11 P14: the copy-shaped deletion risk")
            self.assertIn("shutil.copy2", found)
            self.assertIn("copytree", found, "the bare imported name, same as rmtree's")
            self.assertIn("rmtree", found, "the bare imported name is what a bare call looks like")
            self.assertEqual(
                [dotted for _line, dotted in self._calls(probe)
                 if dotted.rsplit(".", 1)[-1] in {"copytree", "copy2"}],
                ["shutil.copytree", "copytree", "shutil.copy2"],
                "every copytree/copy2 spelling is a forbidden call",
            )
            self.assertEqual(
                [dotted for _line, dotted in self._calls(probe) if dotted.endswith("rmtree")],
                ["shutil.rmtree", "rmtree", "obj.helper.rmtree"],
                "three spellings of the same call, all of them caught",
            )
            # And the shape the guard deliberately allows: an empty-directory removal.
            probe.write_text("import os\nos.rmdir('x')\n", encoding="utf-8")
            self.assertEqual(
                [dotted for _line, dotted in self._calls(probe) if dotted in self.FORBIDDEN], []
            )

    def test_trashing_is_the_only_deletion_the_files_service_exposes(self):
        """The service surface named in §11 P4: `move_to_trash`, and no `delete`/`remove` entry point."""
        source = (PACKAGE_ROOT / "services" / "files.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        public = {
            node.name
            for module in ast.walk(tree)
            if isinstance(module, ast.ClassDef) and module.name == "FileService"
            for node in module.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_")
        }
        self.assertIn("move_to_trash", public)
        for name in public:
            lowered = name.lower()
            self.assertNotIn(
                "delete", lowered, f"{name}() invites a recursive delete; §9 wants the trash"
            )
            self.assertNotIn(
                "remove", lowered, f"{name}() invites a recursive delete; §9 wants the trash"
            )


class NotificationLayeringTest(unittest.TestCase):
    """§11 P13 invariants: one notification signal with two payload shapes, one tray update
    route, one modal family — the phase's own architecture, pinned like P9 pinned its seams.
    """

    TRAY_SURFACES = (
        "nhsd/shell/taskbar.py",
        "nhsd/widgets/notifications.py",
        "nhsd/services/notify.py",
        "nhsd/apps/about/view.py",
    )

    def test_only_the_notify_service_publishes_notifications_changed(self):
        """One producer, one payload type: `Notification` on a push, `None` on read/clear.
        Nothing outside `services/notify.py` publishes, and nothing polls the deque instead."""
        publishers = []
        for path in (PACKAGE_ROOT.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            if publishes_notifications_changed(path.read_text(encoding="utf-8")):
                rel = str(path.relative_to(PROJECT_ROOT))
                if rel != "nhsd/services/notify.py":
                    publishers.append(rel)
        self.assertEqual(publishers, [], "a second publisher invents a parallel notification route (§1)")

    def test_the_tray_surfaces_add_no_poll_loops(self):
        """§8's batch rule, applied to P13: the tray must not grow timers. The clock and the
        sweep are `workspace.py`'s own, already named; every tray surface must hold zero."""
        offenders = []
        for relative in self.TRAY_SURFACES:
            path = PROJECT_ROOT / relative
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            offenders += timer_call_offences(tree, relative)
        self.assertEqual(offenders, [], "the tray grew a poll loop (§8, §11 P13 gate 5)")

    def test_the_tray_timer_guard_actually_detects(self):
        """§11 P23 probe: a planted `set_interval` in tray-shaped source is caught; the
        subscribe-only clean file is not."""
        planted = (
            "class Chip:\n"
            "    def on_mount(self):\n"
            "        self.set_interval(1, self.refresh_text)\n"
        )
        tree = ast.parse(planted)
        self.assertEqual(len(timer_call_offences(tree, "taskbar.py")), 1,
                         "the timer guard missed a planted set_interval")
        planted2 = "class X:\n    def go(self):\n        self.set_repeating_timer(2, t)\n"
        self.assertEqual(len(timer_call_offences(ast.parse(planted2), "probe.py")), 1)
        clean = "class Chip:\n    def on_mount(self):\n        self.notify.subscribe(self.sync)\n"
        self.assertEqual(timer_call_offences(ast.parse(clean), "probe.py"), [])

    def test_the_publish_guard_actually_detects(self):
        """§11 P23 probe: the single-producer predicate bites on a planted publish site."""
        self.assertTrue(publishes_notifications_changed(
            "self.app.notifications_changed.publish(note)\n"))
        self.assertFalse(publishes_notifications_changed(
            "self.app.notifications_changed.subscribe(self.sync)\n"))

    def test_the_workspace_holds_exactly_the_two_shipped_intervals(self):
        """One `set_interval` drives the panel, not one per widget — and P13 changed that count
        not at all."""
        tree = ast.parse(
            (PACKAGE_ROOT / "shell" / "workspace.py").read_text(encoding="utf-8"),
            filename="workspace.py",
        )
        names = sorted(
            keyword.value.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "set_interval"
            for keyword in node.keywords
            if keyword.arg == "name"
        )
        self.assertEqual(names, ["nhsd-clock", "nhsd-system"])

    def test_the_notification_view_is_a_modal_screen_and_the_modal_family_is_named(self):
        """§4: true overlays are `ModalScreen`s. The tray view joins the dialog family
        (the test asserts against the real classes so the list cannot rot), and the post-P23
        start menu joins it the same way.

        C4 retarget (named): `KeyHelpScreen` left the family with the overlay — the help surface is
        now a WM window (`apps/help`), so the list drops it and the pin gains the *other* half of
        the same fact: the help view must NOT be a modal screen, because ruling R1 moved help from
        an overlay above the desktop to an ordinary window in the layer. One member out, one
        opposite claim in; the family assertion itself is unchanged.
        """
        import importlib

        from textual.screen import ModalScreen
        from nhsd.apps.help.view import HelpView
        from nhsd.widgets.dialog import ChoiceScreen, ConfirmScreen, PromptScreen
        from nhsd.widgets.notifications import NotificationHistoryScreen
        from nhsd.widgets.startmenu import StartMenuScreen

        self.assertTrue(issubclass(NotificationHistoryScreen, ModalScreen))
        self.assertTrue(issubclass(StartMenuScreen, ModalScreen))
        family = [PromptScreen, ConfirmScreen, ChoiceScreen,
                  NotificationHistoryScreen, StartMenuScreen]
        for screen in family:
            self.assertTrue(issubclass(screen, ModalScreen), f"{screen.__name__} left the modal family")
        self.assertFalse(issubclass(HelpView, ModalScreen),
                         "help became a screen again; C4 R1 shipped it as a window")
        self.assertFalse(hasattr(importlib.import_module("nhsd.widgets"), "keyhelp"),
                         "widgets/keyhelp.py came back")

    def test_the_notification_view_reaches_the_desktop_through_the_shell_only(self):
        """§3's boundary: only the shell imports the history view; no app, service or the
        registry names it (the tray is a shell surface, not an application)."""
        importers = set()
        for path in PACKAGE_ROOT.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            targets = absolute_import_targets(path)
            if any(t.startswith("nhsd.widgets.notifications") for t in targets):
                importers.add(str(path.relative_to(PROJECT_ROOT)))
        self.assertEqual(importers, {"nhsd/shell/workspace.py"},
                         "the tray view grew an import path around the shell")

    def test_theme_module_scope_has_no_textual_imports(self):
        """§11 P13: `services/theme.py` keeps its Textual imports *inside* the theme builders —
        that is what lets `--version` answer the tier question from the same source without
        loading the framework (the P0 CLI gate). A module-scope textual import here is a
        regression of the capability unification, so it is banned by AST — and unlike a
        `sys.modules` probe, it fails from the module's own shape, not from process history."""
        path = PACKAGE_ROOT / "services" / "theme.py"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        offenders = []
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_name = alias.name.split(".")[0]
                    if root_name == "textual":
                        offenders.append(f"{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                if node.module.split(".")[0] == "textual":
                    offenders.append(f"{node.lineno}: from {node.module} import")
        self.assertEqual(offenders, [], "textual entered theme.py at module scope: --version would import the UI")

    def test_the_modal_family_is_pinned_by_the_test_predicate_itself(self):
        """A guard that cannot fail is not a guard: the issubclass probe must reject a fake."""
        from textual.screen import ModalScreen, Screen

        class NotModal(Screen[None]):
            pass

        self.assertFalse(issubclass(NotModal, ModalScreen), "the family predicate is vacuous")


class WidgetMetricRuleTest(unittest.TestCase):
    """§11 P19 invariants: `widgets/metric.py` exists because §2's rule was met —
    two *real* consumers — and the dashboard earns its keep without inventing a
    single new interval, poll loop, subprocess or service.

    The P2-era expectation ("`metric.py` NOT BUILT: a second consumer decides if
    this file exists", §2 tree) is superseded by its own terms: this phase *is*
    the second consumer. The guard below replaces "not built" with "earned", and
    fails if either real consumer ever stops using the widget (the file must
    keep two, or the §2 rule says it must not exist).
    """

    METRIC_MODULE = PACKAGE_ROOT / "widgets" / "metric.py"
    DASHBOARD_PACKAGE = PACKAGE_ROOT / "apps" / "dashboard"
    #: The two applications §2 named as the condition for the file's existence.
    REQUIRED_CONSUMERS = {"nhsd/apps/system/view.py", "nhsd/apps/dashboard/view.py"}

    #: Calls that would mean a presentation widget or a presentation app grew a
    #: data-acquisition arm (§8 "must stay event-driven", §11 P19 gate 2). The
    #: *behavioural* half lives in `tests/test_dashboard.py`; this is the static
    #: half, mirroring `NotificationLayeringTest`'s tray guard exactly.
    ACQUISITION_CALLS = {
        "set_interval",
        "set_timer",
        "set_repeating_timer",
        "run_worker",
        "run_async",
        "create_task",
        "create_subprocess_exec",
        "create_subprocess_shell",
        "to_thread",
    }
    ACQUISITION_IMPORTS = {"subprocess", "asyncio", "threading"}

    @staticmethod
    def _metric_importers() -> set[str]:
        """Every package module that imports `nhsd.widgets.metric` (any spelling)."""
        found: set[str] = set()
        for path in PACKAGE_ROOT.rglob("*.py"):
            if "__pycache__" in path.parts or path == WidgetMetricRuleTest.METRIC_MODULE:
                continue
            targets = absolute_import_targets(path)
            if any(
                target == "nhsd.widgets.metric" or target.startswith("nhsd.widgets.metric.")
                for target in targets
            ):
                found.add(str(path.relative_to(PROJECT_ROOT)))
        return found

    def _acquisition_offences(self, path: Path) -> list[str]:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        found: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in self.ACQUISITION_CALLS:
                    found.append(f"{path.name}:{node.lineno} calls {node.func.attr}()")
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                names = ([a.name for a in node.names]
                         if isinstance(node, ast.Import)
                         else [node.module or ""])
                for name in names:
                    if name.split(".")[0] in self.ACQUISITION_IMPORTS:
                        found.append(f"{path.name}:{node.lineno} imports {name}")
        return found

    def test_widgets_metric_exists_and_has_two_real_app_consumers(self):
        """§2's rule in its earned form: the file exists *because* two apps use it."""
        self.assertTrue(self.METRIC_MODULE.is_file(), "P19 delivered widgets/metric.py")
        importers = self._metric_importers()
        self.assertTrue(
            self.REQUIRED_CONSUMERS <= importers,
            f"metric.py consumers drifted: {sorted(importers)} — §2 grants existence only to a "
            "shared presentation with real consumers (P19 gate 1)",
        )
        app_consumers = {name for name in importers if name.startswith("nhsd/apps/") and "/view.py" in name}
        self.assertGreaterEqual(len(app_consumers), 2, "the second consumer went away")

    def test_the_widget_imports_stay_presentation_only(self):
        """§1's subsystem row: widgets present, they do not *acquire*.

        Top-level (runtime) imports only — a `TYPE_CHECKING` reference to the
        snapshot *type* is documentation the §0 layering rules already allow the
        apps to use; what must never happen is the widget reaching for a service,
        the shell, an application, or any I/O machinery at runtime.
        """
        tree = ast.parse(self.METRIC_MODULE.read_text(encoding="utf-8"), filename="metric.py")
        offenders: list[str] = []
        for node in tree.body:  # module body only: `if TYPE_CHECKING:` arms excluded
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                if (
                    name.startswith(("nhsd.services", "nhsd.shell", "nhsd.apps", "nhsd.wm"))
                    or name.split(".")[0] in {"os", "subprocess", "asyncio", "socket", "shutil", "time", "pathlib"}
                ):
                    offenders.append(f"runtime import {name}")
        self.assertEqual(offenders, [], "the metric widget grew a data source (§11 P19)")

    def test_the_dashboard_and_the_widget_add_no_intervals_or_polling(self):
        """§8 / §11 P19 gate 2, static half (P13's tray guard applied to the dashboard):
        `apps/dashboard/*` and `widgets/metric.py` own zero timers, workers, threads,
        subprocesses or task creations — every tile update rides an existing signal."""
        files = [self.METRIC_MODULE, *sorted(self.DASHBOARD_PACKAGE.rglob("*.py"))]
        offenders: list[str] = []
        for path in files:
            offenders.extend(self._acquisition_offences(path))
        self.assertEqual(offenders, [], "the dashboard path grew an interval or a poll loop (§8)")

    def test_the_guards_actually_detect(self):
        """A guard that cannot fail is not a guard — each detector probed on a fake tree."""
        with tempfile.TemporaryDirectory(prefix="nhsd-p19-probe-") as tmp:
            root = Path(tmp) / "nhsd"
            apps = root / "apps" / "system"
            apps.mkdir(parents=True)
            consumer = apps / "view.py"
            consumer.write_text(
                "from nhsd.widgets.metric import MetricTile\n", encoding="utf-8"
            )
            found = {
                str(consumer.relative_to(Path(tmp)))
                for path in [consumer]
                if any(t == "nhsd.widgets.metric" or t.startswith("nhsd.widgets.metric.")
                       for t in absolute_import_targets(path, Path(tmp)))
            }
            self.assertEqual(found, {"nhsd/apps/system/view.py"}, "the consumer probe misses the import")
            # The relative spelling resolves to the same dotted name — the one that hides.
            consumer.write_text("from ...widgets.metric import MetricTile\n", encoding="utf-8")
            self.assertIn(
                "nhsd.widgets.metric.MetricTile",
                absolute_import_targets(consumer, Path(tmp)),
                "the resolver misses the relative consumer spelling",
            )
            bad = root / "apps" / "dashboard" / "view.py"
            bad.parent.mkdir(parents=True)
            bad.write_text(
                "import asyncio, subprocess\n"
                "class V:\n"
                "    def mount(self):\n"
                "        self.set_interval(1, self.tick)\n"
                "        self.set_timer(2, self.once)\n"
                "        self.run_worker(self.work)\n"
                "        asyncio.create_task(self.other())\n"
                "        subprocess.run(['cat'])\n",
                encoding="utf-8",
            )
            offences = self._acquisition_offences(bad)
            self.assertTrue(offences, "the interval detector passes a file full of intervals")
            for call in ("set_interval", "set_timer", "run_worker", "create_task"):
                self.assertTrue(any(call in line for line in offences), f"{call} undetected")
            self.assertTrue(any("imports subprocess" in line for line in offences))
            self.assertTrue(any("imports asyncio" in line for line in offences))
            good = root / "apps" / "dashboard" / "clean.py"
            good.write_text(
                "from textual.containers import Vertical\n\n"
                "class V(Vertical):\n"
                "    def on_mount(self):\n"
                "        self.service.signal.subscribe(self, self.refresh)\n",
                encoding="utf-8",
            )
            self.assertEqual(self._acquisition_offences(good), [], "a clean file offended")

    def test_dashboard_is_a_bounded_app_that_uses_the_existing_service_only(self):
        """§2's three-file cap applies to the newcomer; and its imports name no
        service that does not already exist — the dashboard is presentation over
        P2's `SystemService`, nothing else (§11 P19: no new services)."""
        files = [p for p in self.DASHBOARD_PACKAGE.rglob("*.py") if "__pycache__" not in p.parts]
        self.assertGreaterEqual(len(files), 1, "P19 shipped apps/dashboard")
        self.assertLessEqual(len(files), 3, "apps/dashboard exceeded §2's three-file cap")
        services_used: set[str] = set()
        for path in files:
            for target in absolute_import_targets(path):
                if target.startswith("nhsd.services."):
                    services_used.add(target.split(".")[2])
        # The gate's words are "fed **only** by SystemService's existing cached
        # snapshots and signals" — one service, and it is P2's, not a newcomer.
        self.assertEqual(
            services_used, {"system"},
            "the dashboard touches a service beyond the snapshot that feeds it",
        )
        self.assertTrue((PACKAGE_ROOT / "services" / "system.py").is_file())


class I18nMarkingTest(unittest.TestCase):
    """§11 P21: the i18n plumbing is markers and mechanism only.

    Three guards, each with the shape that proves it fires (the repo's rule: a guard that
    cannot fail is not a guard):

    1. no catalogue ships (§13: "do the extraction plumbing, not the 12 languages");
    2. every translation lookup takes only string *literals* as its lookup keys — dynamic data
       (paths, names, argv, counts) must be inserted after translation, never searched through
       `_()`/`ngettext()` (P21 gate 2's grep-style negative check, AST-based);
    3. the helper stays the tiny stdlib module the phase promised (§8's import budget).

    Known limits of check 2, recorded in `architecture/21`: it is per-file and syntactic — it
    cannot see an alias (`mark = _`) hiding a call, an indirect value (`text = path; _(text)`)
    whose name binding lives elsewhere, or a `_()` shadowed by a local; keyword splats are
    flagged rather than guessed. The e2e catalogue tests in `tests/test_i18n.py` cover the
    representative runtime shapes the static check cannot see.
    """

    #: lookup functions → how many leading positional args must be literals
    TRANSLATORS = {"_": 1, "ngettext": 2}

    def _offences(self, tree: ast.AST) -> list[str]:
        """Every translation call in a parsed file whose lookup key is not a plain string literal."""
        found: list[str] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            limit = self.TRANSLATORS.get(node.func.id)
            if limit is None:
                continue
            if node.keywords:
                found.append(f"line {node.lineno}: {node.func.id}() called with keyword arguments")
                continue
            if len(node.args) < limit:
                found.append(f"line {node.lineno}: {node.func.id}() missing a literal msgid")
                continue
            for index, argument in enumerate(node.args[:limit]):
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    continue  # adjacent literals fold into one Constant — pygettext sees the same
                shape = type(argument).__name__
                found.append(
                    f"line {node.lineno}: {node.func.id}() argument {index + 1} is {shape}, not a literal"
                )
            if node.func.id == "ngettext" and len(node.args) != 3:
                found.append(f"line {node.lineno}: ngettext() takes (msgid, plural, count)")
        return found

    def test_no_catalogues_ship_in_the_package(self):
        """P21 extracts the plumbing; a translator's `.po`/`.mo` is never part of the repo."""
        shipped = [
            path
            for path in PROJECT_ROOT.rglob("*")
            if path.is_file()
            and path.suffix in {".mo", ".po"}
            and ".venv" not in path.parts
            and "__pycache__" not in path.parts
        ]
        self.assertEqual(shipped, [], "P21 ships no translations (§13)")

    def test_every_translation_lookup_takes_only_literals(self):
        offenders: list[str] = []
        for path in modules():
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for offence in self._offences(tree):
                offenders.append(f"{path.relative_to(PROJECT_ROOT)}: {offence}")
        self.assertEqual(offenders, [], "dynamic data must never reach a translation key (§13/P21)")

    def test_the_lookup_detector_actually_detects(self):
        """Every breach shape a careless marker could write, probed on synthetic source."""
        breaches = {
            "variable key": "_(name)\n",
            "f-string key": '_(f"quit {what}")\n',
            "concatenated key": "_(prefix + ' now')\n",
            "attribute key": "_(config.title)\n",
            "subscript key": "_(labels[index])\n",
            "plural name arg": 'ngettext(singular, "many", n)\n',
            "plural f-string arg": 'ngettext("one", f"many {n}", n)\n',
            "plural wrong arity": 'ngettext("one", "many")\n',
            "keyword arguments": "_('x', msgid='y')\n",
        }
        for label, source in breaches.items():
            tree = ast.parse(source)
            self.assertTrue(self._offences(tree), f"the detector missed the {label} shape")

    def test_the_detector_accepts_the_real_marked_shapes(self):
        """The clean idioms — literal keys with data inserted *after* the lookup — must not offend."""
        clean = [
            '_("quit nhsd")\n',
            '_("saved " "now")\n',  # adjacent literals fold to one Constant (pygettext sees it too)
            '_("{path}: could not write").format(path=p)\n',
            '_("Copied {size} bytes").format(size=f"{n:,}")\n',
            'ngettext("{count} file", "{count} files", count)\n',
            'escape(_("Rename"))\n',
            '_("cfg:{path}").format(path=escape(source))\n',
            'title=_("Settings")\n',
        ]
        for source in clean:
            self.assertEqual(self._offences(ast.parse(source)), [], f"clean shape offended: {source!r}")

    def test_the_helper_is_the_promised_tiny_stdlib_module(self):
        """§8/§10: stdlib `gettext`, lazy — the import must not grow an arm."""
        path = PACKAGE_ROOT / "util" / "i18n.py"
        self.assertTrue(path.is_file(), "P21 shipped util/i18n.py")
        # `nhsd` appears only as the *function-local* §6 resolver import below — nothing at module scope.
        self.assertEqual(imported_names(path), {"__future__", "gettext", "os", "struct", "nhsd"})
        # …and the only `nhsd` import it may ever carry is the lazy §6 resolver inside a function:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("nhsd"):
                self.assertEqual(node.module, "nhsd.util.paths", "the helper grew a package import")


if __name__ == "__main__":
    unittest.main()
