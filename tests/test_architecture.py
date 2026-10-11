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


class LayeringTest(unittest.TestCase):
    def test_services_do_not_import_widgets(self):
        """§2: services may use textual.signal/timer but must know nothing about the UI."""
        for path in (PACKAGE_ROOT / "services").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                module = getattr(node, "module", "") or ""
                if module.startswith("textual."):
                    self.assertFalse(
                        module in {"textual.widgets", "textual.screen", "textual.app"},
                        f"{path.name} imports {module} — services must be UI-free",
                    )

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
        for path in modules():
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.name in banned:
                        offenders.append(f"{path.relative_to(PROJECT_ROOT)}:{node.lineno} def {node.name}")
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
        for ui_dir in ("apps", "shell", "widgets", "wm"):
            for path in sorted((PACKAGE_ROOT / ui_dir).rglob("*.py")):
                if "__pycache__" in path.parts:
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                for node in ast.walk(tree):
                    if not isinstance(node, (ast.Assign, ast.AugAssign)):
                        continue
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        if (
                            isinstance(target, ast.Attribute)
                            and isinstance(target.value, ast.Name)
                            and target.value.id == "self"
                            and target.attr in forbidden
                        ):
                            offenders.append(f"{path.relative_to(PROJECT_ROOT)}:{node.lineno} self.{target.attr}")
        self.assertEqual(offenders, [], "assignments to Textual MessagePump internals (§0 P7 addendum)")

    def test_settings_and_util_are_pure(self):
        for relative in ("settings.py", "util/paths.py", "util/text.py", "util/osc52.py"):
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
            if "\\x1b]52" in path.read_text(encoding="utf-8"):
                builders.append(str(path.relative_to(PROJECT_ROOT)))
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
        from nhsd.app import NhsdApp
        from nhsd.shell.workspace import WorkspaceScreen
        from nhsd.widgets.keyhelp import KeyHelpScreen

        return [
            binding
            for screen in (NhsdApp, WorkspaceScreen, KeyHelpScreen)
            for binding in screen.BINDINGS
        ]

    def test_maximise_is_implemented_but_deliberately_unbound(self):
        from nhsd.wm.manager import WindowManager

        self.assertTrue(hasattr(WindowManager, "maximise"))
        triggered = [binding.key for binding in self._all_bindings() if "maximis" in binding.action]
        self.assertEqual(
            triggered, [], "maximise has no documented trigger — do not invent one (§14)"
        )

    def test_p1_demo_scaffolding_is_gone(self):
        """P2 replaced the `ctrl+o` demo window with real apps (architecture.md §14 amended in P2)."""
        demo = [binding for binding in self._all_bindings() if "demo" in binding.action]
        self.assertEqual(demo, [], "the temporary demo key must not survive into P2")
        source = (PACKAGE_ROOT / "shell" / "workspace.py").read_text(encoding="utf-8")
        self.assertNotIn("PlaceholderBody", source, "P1 placeholder body is test content now")

    def test_p2_app_and_launcher_keys_are_bound(self):
        """Every P2 surface is reachable from the keyboard, and documented in the help overlay (§7)."""
        bound = {binding.key for binding in self._all_bindings()}
        for key, action in (
            ("ctrl+a", "open_app"),
            ("ctrl+s", "open_app"),
            ("ctrl+f", "open_app"),
            ("ctrl+r", "run_command"),
        ):
            self.assertIn(key, bound, f"{key} ({action}) is not bound")
        from nhsd.widgets.keyhelp import KEY_HELP

        documented = {key for key, _ in KEY_HELP}
        for key in ("ctrl+a", "ctrl+s", "ctrl+f", "ctrl+r"):
            self.assertIn(key, documented, f"{key} is bound but not documented (§4)")

    def test_taskbar_click_focuses_rather_than_toggles_minimise(self):
        """Behaviour-level guard; see tests/test_wm.py for the interaction test itself."""
        source = (PACKAGE_ROOT / "shell" / "workspace.py").read_text(encoding="utf-8")
        handler = source.split("def on_window_button_clicked", 1)
        self.assertEqual(len(handler), 2, "taskbar click handler disappeared")
        body = handler[1].split("\n    def ", 1)[0]
        self.assertIn("focus", body)
        self.assertNotIn("minimise", body, "taskbar clicks must not minimise (§14)")


class ShellShapeTest(unittest.TestCase):
    def test_app_module_stays_small(self):
        lines = len((PACKAGE_ROOT / "app.py").read_text(encoding="utf-8").splitlines())
        # P8 adds exactly one documented thing here (the `restart_requested` flag main() reads),
        # which lifts the floor 150 → 155; P9 adds exactly one too — the `copy_to_clipboard`
        # override, which must live on the App class because it *is* the seam 8.2.8's widgets
        # call (the policy itself lives in `util/osc52.py`), lifting 160 → 190. The guard
        # measures drift toward a god object, not a line count of record; the next phase that
        # needs more belongs in shell/ or services/.
        self.assertLessEqual(lines, 190, "app.py is drifting into a god object (§2)")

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
            if "notifications_changed.publish" in path.read_text(encoding="utf-8"):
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
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"set_interval", "set_repeating_timer"}
                ):
                    offenders.append(f"{relative}:{node.lineno}")
        self.assertEqual(offenders, [], "the tray grew a poll loop (§8, §11 P13 gate 5)")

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
        """§4: true overlays are `ModalScreen`s. The tray view joins the dialog/keyhelp family
        (the test asserts against the real classes so the list cannot rot)."""
        import importlib

        from textual.screen import ModalScreen
        from nhsd.widgets.dialog import ChoiceScreen, ConfirmScreen, PromptScreen
        from nhsd.widgets.keyhelp import KeyHelpScreen
        from nhsd.widgets.notifications import NotificationHistoryScreen

        self.assertTrue(issubclass(NotificationHistoryScreen, ModalScreen))
        self.assertTrue(issubclass(KeyHelpScreen, ModalScreen))
        family = [PromptScreen, ConfirmScreen, ChoiceScreen, KeyHelpScreen, NotificationHistoryScreen]
        for screen in family:
            self.assertTrue(issubclass(screen, ModalScreen), f"{screen.__name__} left the modal family")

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


if __name__ == "__main__":
    unittest.main()
