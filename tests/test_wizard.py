"""The pre-install configuration wizard (`tools/wizard.py`) — P2, 2026-12-10.

Two kinds of test, deliberately split (owner ruling W-R10):

* **Non-curses logic, imported and asserted directly.** The wizard's decision-making is factored into
  pure functions — schema mirror, XDG path derivation, overrides-only pair collection, envelope
  shape, atomic write, the existing-file refusal, the `ai.enabled` gate, the skip decision — so it is
  unit-testable without a terminal. This file imports `tools/wizard.py` **by path** (`tools/` is not
  a package and the wizard must never be importable *through* `nhsd`: it runs before `nhsd` exists).
* **Two real-pty smoke tests**, gated on Linux + `curses`: that the UI starts and quits cleanly, and
  that a terminal below the floor declines. That is the cheap half of the curses surface — the shape
  of the screens, the key bindings, the colour degradation, stay hand-verified on a real terminal by
  the owner, exactly as every previous UI chunk did. The pty harness follows the existing precedent
  (`tests/test_driver_lifecycle.py::PtyChild`, 117-166, and its use in `tests/test_instance_reap.py`
  187-199): `os.openpty()`, a drain thread, conditions polled rather than blind sleeps, and the child
  in its own session.

`test_mirror_matches_the_live_schema` is the one test here that *does* import `nhsd.settings` — from
the test side, which is allowed and is the whole point: the wizard mirrors the schema at runtime
because it cannot import it, and only a cross-check against the real `Config` keeps that mirror from
drifting. The wizard's own stdlib-only rule is pinned separately, by parsing its imports.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from tests.helpers import PROJECT_ROOT

WIZARD = PROJECT_ROOT / "tools" / "wizard.py"
NON_INTERACTIVE_LINE = "wizard skipped (non-interactive)"  # W-R8's literal, pinned verbatim


def _load():
    """Import tools/wizard.py under its own name, the way `python3 tools/wizard.py` runs it."""
    spec = importlib.util.spec_from_file_location("nhsd_wizard_under_test", WIZARD)
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves string annotations through sys.modules, so registration must precede exec.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class WizardSourceDisciplineTest(unittest.TestCase):
    """W-R1: stdlib only, no `nhsd` import, and it genuinely runs on the bare system interpreter."""

    @classmethod
    def setUpClass(cls):
        if not WIZARD.is_file():
            raise unittest.SkipTest("tools/wizard.py is not present")
        cls.wizard = _load()
        cls.source = WIZARD.read_text(encoding="utf-8")

    def _imported_roots(self) -> set:
        import ast

        tree = ast.parse(self.source, filename=str(WIZARD))
        roots = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    roots.add(node.module.split(".")[0])
        return roots

    def test_imports_are_stdlib_only_and_never_nhsd(self):
        roots = self._imported_roots()
        self.assertNotIn("nhsd", roots, "the wizard runs before nhsd is installed — it may not import it")
        non_stdlib = sorted(r for r in roots if r not in sys.stdlib_module_names)
        self.assertEqual(non_stdlib, [], f"third-party import in the wizard: {non_stdlib}")
        self.assertIn("curses", roots, "the UI is curses-branded by ruling W-R2")
        self.assertIn("json", roots)

    def test_runs_under_the_system_python3_without_a_terminal(self):
        """`install.sh` invokes this file with the Debian system interpreter and nothing installed."""
        system_python = shutil.which("python3")
        if not system_python:
            self.skipTest("no system python3 on PATH")
        result = subprocess.run(
            [system_python, str(WIZARD)],
            cwd=str(PROJECT_ROOT), stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=120,
            env={"HOME": str(PROJECT_ROOT), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
                 "XDG_STATE_HOME": "/nonexistent-state-root-for-this-test"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(NON_INTERACTIVE_LINE, result.stdout)
        self.assertFalse(Path("/nonexistent-state-root-for-this-test").exists(),
                         "the skip path must not create the state root")


class SchemaMirrorTest(unittest.TestCase):
    """W-R9: the knob list is a transcription of the schema — and the transcription is checked."""

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()
        import dataclasses

        from nhsd import settings  # the test side may import the desktop; the wizard may not

        cls.section_order = tuple(f.name for f in dataclasses.fields(settings.Config))
        cls.live = {}
        for section in dataclasses.fields(settings.Config):
            kind = getattr(settings, section.type) if isinstance(section.type, str) else section.type
            instance = kind()
            for member in dataclasses.fields(kind):
                cls.live[f"{section.name}.{member.name}"] = (
                    settings._resolve_scalar(member.type), getattr(instance, member.name),
                )

    def test_mirror_matches_the_live_schema(self):
        kinds = {int: "int", float: "float", bool: "bool", str: "str"}
        mirrored = {f.key: (f.kind, f.default) for f in self.wizard.offered_fields()}
        # W1 retarget (named, strength kept): the schema grew a 14th section (`window.sizes`) at
        # 61 fields; the mirror excludes it (a dict the curses row cannot paint, like `keys.map`), so
        # offered knobs stay 57. Every non-EXCLUDED live field is still mirrored, checked in full.
        # BM3 retarget (named, strength kept): the schema grew a 15th section (`bashrc.overrides`) at
        # 62 fields and the mirror excludes it the same way, so offered knobs STAY 57 — the count that
        # matters did not move, because EXCLUDED grew in lockstep with the schema. The full
        # per-field kind/default comparison below is untouched.
        # AI-1 retarget (named, strength kept, owner ruling 2026-12-18): the schema grew a field, not
        # a section — `ai.protocol` (the second request dialect) took the 63rd slot. It is a plain
        # enum string the curses row CAN paint, so it joins the mirror as an offered `str` knob
        # rather than `EXCLUDED` (the ruling: not the `choice` kind — that overlay is
        # theme-discovery-only, W-R2, and AI-1 does not generalise it). `ai.api_key` stays EXCLUDED
        # with its own unchanged reason: a secret is still not a preset. So both counts move by
        # exactly one — 62→63 fields, 57→58 offered knobs — and the per-field kind/default
        # comparison below is untouched, which is the half that actually catches drift.
        # IDE-AI-1 retarget (named, strength kept, owner ruling 1 of AI-1 applied again): the schema
        # grew TWO fields, not a section — `ai.ide_plan_instruction` + `ai.ide_build_instruction`
        # (the IDE panel's per-mode prompts) took the 64th and 65th slots. Both are plain prose
        # `str` the curses row CAN paint, so they join as offered knobs (the `ai.protocol` route,
        # not `EXCLUDED`); `ai.api_key` stays EXCLUDED unchanged. So both counts move by two —
        # 63→65 fields, 58→60 offered knobs — and the per-field kind/default comparison below is
        # untouched, which is the half that actually catches drift.
        self.assertEqual(len(self.live), 65, "the schema is 65 fields; a change here needs the mirror")
        self.assertEqual(len(mirrored), 65 - len(self.wizard.EXCLUDED))
        self.assertEqual(len(self.wizard.offered_fields()), 60,
                         "60 offered knobs: 65 fields minus the five EXCLUDED, in lockstep")
        for key, (kind, default) in self.live.items():
            if key in self.wizard.EXCLUDED:
                continue
            self.assertIn(key, mirrored, f"the wizard lost the knob {key}")
            want_kind = kinds.get(kind, "other")
            got_kind, got_default = mirrored[key]
            got_kind = "str" if got_kind == "choice" else got_kind
            self.assertEqual(got_kind, want_kind, f"{key}: control kind drifted")
            self.assertEqual(got_default, default, f"{key}: default drifted from the schema")

    def test_reserved_fields_are_never_offered(self):
        """W-R6: `ai.api_key` is not even offered; `launcher.terminal_mode` is a mirror; `keys.map`,
        (W1) `window.sizes` and (BM3) `bashrc.overrides` are the panel's own reserved dict fields."""
        offered = {f.key for f in self.wizard.offered_fields()}
        for reserved in ("ai.api_key", "launcher.terminal_mode", "keys.map", "window.sizes",
                         "bashrc.overrides"):
            self.assertNotIn(reserved, offered)
            self.assertIn(reserved, self.wizard.EXCLUDED, f"{reserved} has no named reason")
            self.assertTrue(self.wizard.EXCLUDED[reserved].strip())

    def test_section_pages_follow_the_schema_order(self):
        names = [section.name for section in self.wizard.SCHEMA]
        # W1 retarget (named, strength kept): like `keys`, the `window` section carries only a dict
        # the curses row cannot paint (EXCLUDED), so it gets no page. The set of pageless sections
        # grew by exactly that one; every offered section is still checked, in schema order.
        # BM3 retarget (named, strength kept): `bashrc` joins that pageless set for the identical
        # reason (`bashrc.overrides` is a dict[str, str], EXCLUDED with its own named reason), so the
        # tuple grows from two names to three. The order-and-ownership assertions are untouched.
        self.assertEqual(
            names, [name for name in self.section_order if name not in ("keys", "window", "bashrc")],
            "pages are the schema's sections, in schema order, minus the three keyless/dict ones",
        )
        for section in self.wizard.SCHEMA:
            for field in section.fields:
                self.assertEqual(field.section, section.name, f"{field.key} sits in the wrong page")

    def test_ai_warning_carries_the_owner_phrase_verbatim(self):
        """W-R7 asks for one exact sentence; it is a constant, and the arming screen uses it."""
        import inspect

        self.assertEqual(self.wizard.AI_WARNING_PHRASE, "check carefully before proceeding")
        self.assertIn("AI_WARNING_PHRASE", inspect.getsource(self.wizard._ai_screen))


class PathDerivationTest(unittest.TestCase):
    """W-R4: the wizard re-derives paths.py's XDG rules in stdlib — same answers, checked."""

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    def test_state_root_prefers_xdg_state_home(self):
        env = {"XDG_STATE_HOME": "/xdg/here", "HOME": "/home/u"}
        self.assertEqual(self.wizard.state_root(env), Path("/xdg/here/nhsd"))
        self.assertEqual(self.wizard.presets_path(env), Path("/xdg/here/nhsd/presets.json"))

    def test_state_root_falls_back_to_home_local_state(self):
        for label, env in (
            ("unset", {"HOME": "/home/u"}),
            ("empty", {"HOME": "/home/u", "XDG_STATE_HOME": ""}),
            ("relative", {"HOME": "/home/u", "XDG_STATE_HOME": "relative/is/invalid"}),
        ):
            with self.subTest(label):
                self.assertEqual(self.wizard.state_root(env), Path("/home/u/.local/state/nhsd"),
                                 "a value that is not absolute is ignored, never used relative (§9)")

    def test_home_itself_follows_paths_py(self):
        import pwd

        self.assertEqual(self.wizard.home_dir({"HOME": "/home/u"}), Path("/home/u"))
        self.assertEqual(self.wizard.home_dir({"HOME": "not/absolute"}),
                         Path(pwd.getpwuid(os.getuid()).pw_dir),
                         "an unusable $HOME falls back to the passwd entry (paths.home_dir)")

    def test_user_themes_dir_follows_xdg_config_home(self):
        self.assertEqual(self.wizard.user_themes_dir({"XDG_CONFIG_HOME": "/cfg/x", "HOME": "/home/u"}),
                         Path("/cfg/x/nhsd/themes"))
        self.assertEqual(self.wizard.user_themes_dir({"HOME": "/home/u"}),
                         Path("/home/u/.config/nhsd/themes"))

    def test_builtin_themes_dir_sits_beside_the_checkout(self):
        derived = self.wizard.builtin_themes_dir("", script=str(PROJECT_ROOT / "tools" / "wizard.py"))
        self.assertEqual(derived, PROJECT_ROOT / "nhsd" / "themes")
        self.assertTrue(derived.is_dir(), "the built-in theme files the wizard lists do exist")
        explicit = self.wizard.builtin_themes_dir("/somewhere/else")
        self.assertEqual(explicit, Path("/somewhere/else"), "--themes-dir wins (install.sh passes it)")


class ThemeDiscoveryTest(unittest.TestCase):
    """W-R2: names come from `*.json` filenames, built-ins plus the user directory, no nhsd import."""

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="nhsd-wizard-themes-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.builtin = self.root / "builtin"
        self.user = self.root / "user"
        self.builtin.mkdir()

    def test_names_are_sorted_filename_stems(self):
        for name in ("zeta", "nhsd-night", "alpha"):
            (self.builtin / f"{name}.json").write_text('{"name": "%s"}' % name, encoding="utf-8")
        self.assertEqual(self.wizard.theme_names(self.builtin, self.user),
                         ("alpha", "nhsd-night", "zeta"))

    def test_user_directory_joins_and_duplicates_collapse(self):
        (self.builtin / "nhsd-day.json").write_text("{}", encoding="utf-8")
        (self.builtin / "monokai.json").write_text("{}", encoding="utf-8")
        self.user.mkdir()
        (self.user / "my-theme.json").write_text("{}", encoding="utf-8")
        (self.user / "nhsd-day.json").write_text("{}", encoding="utf-8")  # a user override
        self.assertEqual(self.wizard.theme_names(self.builtin, self.user),
                         ("monokai", "my-theme", "nhsd-day"))

    def test_missing_or_unreadable_directories_degrade_to_empty(self):
        self.assertEqual(self.wizard.theme_names(self.root / "absent", self.user), ())
        self.assertEqual(self.wizard.theme_names(Path("/proc/definitely/not/here"), self.user), ())

    def test_the_shipped_builtins_are_listed(self):
        names = self.wizard.theme_names(PROJECT_ROOT / "nhsd" / "themes",
                                       self.root / "no-user-themes")
        self.assertIn("nhsd-night", names, "the schema default must be a choice the wizard offers")
        self.assertIn(self.wizard.default_values()["theme.name"], names)


class EnvelopeTest(unittest.TestCase):
    """W-R4: the P1 envelope verbatim, native JSON values, overrides only."""

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    def test_envelope_is_the_p1_shape(self):
        pairs = [{"key": "shell.workspaces", "value": 3}]
        document = self.wizard.envelope(pairs)
        self.assertEqual(sorted(document), ["presets", "version"])
        self.assertEqual(document["version"], 1)
        self.assertEqual(document["presets"], pairs)
        for pair in document["presets"]:
            self.assertEqual(sorted(pair), ["key", "value"])

    def test_defaults_produce_no_pairs_and_changes_produce_native_values(self):
        values = self.wizard.default_values()
        self.assertEqual(self.wizard.changed_pairs(values), [], "nothing changed = nothing written")
        values["shell.workspaces"] = 4          # int stays an int
        values["shell.show_clock"] = False      # bool stays a bool
        values["files.root"] = "/srv/data"      # str stays a str
        values["theme.name"] = "monokai"
        pairs = self.wizard.changed_pairs(values)
        self.assertEqual([(p["key"], p["value"]) for p in pairs], [
            ("shell.show_clock", False), ("shell.workspaces", 4),
            ("files.root", "/srv/data"), ("theme.name", "monokai"),
        ], "pairs are collected in schema order, and setting a knob back to its default drops it")
        round_tripped = json.loads(self.wizard.envelope_text(pairs))
        self.assertEqual(round_tripped, self.wizard.envelope(pairs))
        self.assertIsInstance(round_tripped["presets"][1]["value"], int)
        self.assertIsInstance(round_tripped["presets"][0]["value"], bool)

    def test_untouched_knobs_are_absent_from_the_batch(self):
        values = self.wizard.default_values()
        values["notify.history_limit"] = 250
        keys = [p["key"] for p in self.wizard.changed_pairs(values)]
        self.assertEqual(keys, ["notify.history_limit"], "60 knobs offered, 1 written")

    def test_review_lines_name_key_value_and_default(self):
        values = self.wizard.default_values()
        values["shell.show_clock"] = False
        lines = self.wizard.review_lines(self.wizard.changed_pairs(values))
        self.assertEqual(len(lines), 1)
        self.assertIn("shell.show_clock", lines[0])
        self.assertIn("= off", lines[0])
        self.assertIn("default on", lines[0])


class WriteDisciplineTest(unittest.TestCase):
    """W-R4/W-R5: 0700/0600, one atomic replace, and never a silent clobber."""

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="nhsd-wizard-write-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.target = self.root / "state" / "nhsd" / "presets.json"
        self.pairs = [{"key": "shell.workspaces", "value": 3}]

    def test_ai_protocol_round_trips_through_the_write_path(self) -> None:
        """AI-1 (2026-12-18): the schema's 63rd field is a working knob here, not a mirrored word.

        `SchemaMirrorTest`'s counts prove the mirror KNOWS the field exists; this proves the path a
        user actually walks — the knob is offered (as a plain `str` entry, because the `choice`
        overlay is theme-discovery-only per W-R2 and AI-1 does not generalise it), its default is
        the schema's default, choosing `openai` is the only pair that changes, it lands in the
        written batch, re-reading the file gives the same bytes back, and the desktop's own
        validator accepts that pair and answers `openai`. One word, one meaning, both sides of the
        install boundary.
        """
        offered = {field.key: field for field in self.wizard.offered_fields()}
        self.assertIn("ai.protocol", offered, "AI-1's field must be an offered knob")
        self.assertEqual(offered["ai.protocol"].kind, "str",
                         "a plain entry: the choice overlay stays theme-only (W-R2)")
        self.assertEqual(offered["ai.protocol"].default, "ollama",
                         "the wizard's default IS the schema's, never a second answer")
        values = self.wizard.default_values()
        values["ai.protocol"] = "openai"
        pairs = self.wizard.changed_pairs(values)
        self.assertEqual([(p["key"], p["value"]) for p in pairs], [("ai.protocol", "openai")],
                         "nothing else moved: defaults still produce no pairs")
        self.wizard.write_batch(self.target, pairs)
        reread = json.loads(self.target.read_text(encoding="utf-8"))
        self.assertEqual(reread["presets"], pairs, "the file holds exactly what was collected")
        # The desktop's answer to the bytes the wizard wrote (the test side may import nhsd; the
        # wizard may not — W-R1/W-R10, the same split the mirror test uses).
        from nhsd import settings as live_settings
        config, warnings = live_settings.validate(
            {"ai": {"protocol": reread["presets"][0]["value"]}}
        )
        self.assertEqual(warnings, [], "the wizard's word must not warn at boot")
        self.assertEqual(config.ai.protocol, "openai")

    def test_directory_is_0700_and_file_0600(self):
        self.wizard.write_batch(self.target, self.pairs)
        self.assertTrue(self.target.is_file())
        self.assertEqual(self.target.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(self.target.read_text("utf-8")),
                         self.wizard.envelope(self.pairs))

    def test_write_leaves_no_temp_file_behind(self):
        self.wizard.write_batch(self.target, self.pairs)
        leftovers = [p.name for p in self.target.parent.iterdir() if p.name != "presets.json"]
        self.assertEqual(leftovers, [], f"temp files survived the write: {leftovers}")

    def test_a_failed_serialise_does_not_touch_the_existing_batch(self):
        self.wizard.write_batch(self.target, self.pairs)
        before = self.target.read_text(encoding="utf-8")
        with self.assertRaises(TypeError):
            self.wizard.write_batch(self.target, [{"key": "x.y", "value": object()}])
        self.assertEqual(self.target.read_text(encoding="utf-8"), before,
                         "a half-written batch replaced the good one")
        leftovers = [p.name for p in self.target.parent.iterdir() if p.name != "presets.json"]
        self.assertEqual(leftovers, [], f"a failed write left temp files: {leftovers}")

    def test_existing_batch_is_refused_unless_explicitly_confirmed(self):
        """W-R5: the default answer to an existing file is NO, both in the logic and on screen."""
        self.assertEqual(self.wizard.write_action(True, False), "abort")
        self.assertEqual(self.wizard.write_action(True, True), "write")
        self.assertEqual(self.wizard.write_action(False, False), "write",
                         "no existing file needs a confirmation at all")

    def test_the_existing_file_is_named_with_its_mtime(self):
        self.wizard.write_batch(self.target, self.pairs)
        description = self.wizard.batch_description(self.target)
        self.assertIn(str(self.target), description)
        self.assertIn("bytes", description)
        self.assertIn("modified", description)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S",
                              time.localtime(self.target.stat().st_mtime))
        self.assertIn(stamp, description, "the screen must show when that file was written")

    def test_batch_description_survives_a_vanishing_file(self):
        self.assertIn("cannot be read", self.wizard.batch_description(self.root / "not-here.json"))


class SkipDecisionTest(unittest.TestCase):
    """W-R8: every non-run path is one plain line and a zero exit — install.sh mirrors this order."""

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    def test_interactive_gets_the_wizard(self):
        self.assertEqual(self.wizard.wizard_skip(False, True, True), "")

    def test_defaults_flag_wins_first(self):
        self.assertEqual(self.wizard.wizard_skip(True, True, True), "wizard skipped (--defaults)")

    def test_no_terminal_is_the_named_line(self):
        for stdin_tty, stdout_tty in ((False, True), (True, False), (False, False)):
            with self.subTest(stdin=stdin_tty, stdout=stdout_tty):
                self.assertEqual(self.wizard.wizard_skip(False, stdin_tty, stdout_tty),
                                 NON_INTERACTIVE_LINE)

    def test_missing_script_and_missing_curses_also_skip(self):
        self.assertEqual(self.wizard.wizard_skip(False, True, True, script_present=False),
                         "wizard skipped (no tools/wizard.py in the source tree)")
        self.assertEqual(self.wizard.wizard_skip(False, True, True, curses_present=False),
                         "wizard skipped (terminal unavailable)")

    def test_window_floor_is_one_line_and_zero(self):
        self.assertEqual(self.wizard.terminal_too_small(20, 60), "", "the floor itself is allowed")
        for rows, cols in ((19, 90), (20, 59), (10, 40)):
            with self.subTest(rows=rows, cols=cols):
                line = self.wizard.terminal_too_small(rows, cols)
                self.assertTrue(line.startswith("wizard skipped (terminal "))
                self.assertIn(f"{cols}x{rows}", line)
                self.assertIn("60x20", line)

    def test_ai_gate_is_exactly_an_enabled_true_answer(self):
        values = self.wizard.default_values()
        self.assertFalse(self.wizard.ai_warning_required(values), "default off asks nothing")
        values["ai.enabled"] = True
        self.assertTrue(self.wizard.ai_warning_required(values))
        values["ai.enabled"] = False
        self.assertFalse(self.wizard.ai_warning_required(values))


class ShapeSanityTest(unittest.TestCase):
    """W-R6: shape only. The wizard never validates meaning — one validator lives in the desktop."""

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()
        cls.by_key = {f.key: f for f in cls.wizard.offered_fields()}

    def test_number_fields_take_only_numbers(self):
        int_field = self.by_key["terminal.min_cols"]
        ok, value, _ = self.wizard.parse_value(int_field, "100")
        self.assertEqual((ok, value), (True, 100))
        ok, value, message = self.wizard.parse_value(int_field, "eighty")
        self.assertFalse(ok)
        self.assertIn("whole number", message)
        float_field = self.by_key["shell.clock_seconds"]
        self.assertEqual(self.wizard.parse_value(float_field, "1.5"), (True, 1.5, ""))
        for nonsense in ("nan", "inf", "-inf"):
            with self.subTest(nonsense):
                ok = self.wizard.parse_value(float_field, nonsense)[0]
                self.assertFalse(ok, "NaN/Infinity are refused here, as P1 refuses them at parse")

    def test_string_fields_accept_anything_the_desktop_will_judge(self):
        """No membership, no ranges, no existence checks (W-R6/T1): the desktop answers at boot."""
        colour = self.by_key["workspace.ws1_bg"]
        self.assertEqual(self.wizard.parse_value(colour, "not-a-colour"), (True, "not-a-colour", ""))
        workspaces = self.by_key["shell.workspaces"]
        self.assertEqual(self.wizard.parse_value(workspaces, "99"), (True, 99, ""),
                         "outside the 1..4 the schema clamps to is the desktop's answer, not ours")
        theme = self.by_key["theme.name"]
        self.assertEqual(self.wizard.parse_value(theme, "nhs-night"), (True, "nhs-night", ""),
                         "the T1 typo theme is refused by the desktop's validator, not here")


@unittest.skipUnless(sys.platform.startswith("linux"), "needs a pty")
class WizardPtySmokeTest(unittest.TestCase):
    """Cheap half of the curses surface: it starts, it quits, it declines a tiny screen.

    The screens themselves are hand-verified by the owner on a real terminal (W-R10); these two only
    prove the program survives `curses.wrapper` in both directions and that the skip paths write
    nothing. Conditions are polled, never blind-slept, following `PtyChild`.
    """

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()
        if cls.wizard.curses is None:
            raise unittest.SkipTest("curses is not importable on this interpreter")

    def _spawn(self, rows: int, cols: int):
        root = Path(tempfile.mkdtemp(prefix="nhsd-wizard-pty-"))
        self.addCleanup(shutil.rmtree, root, True)
        env = {"HOME": str(root), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
               "TERM": "xterm-256color", "XDG_STATE_HOME": str(root / "state"),
               "XDG_CONFIG_HOME": str(root / "config")}
        master, slave = os.openpty()
        import fcntl
        import struct
        import termios

        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        proc = subprocess.Popen([sys.executable, str(WIZARD)], stdin=slave, stdout=slave,
                                stderr=slave, env=env, cwd=str(PROJECT_ROOT),
                                start_new_session=True)
        os.close(slave)
        out = bytearray()
        stop = threading.Event()

        def drain():
            import select

            while not stop.is_set():
                try:
                    ready, _, _ = select.select([master], [], [], 0.2)
                    if not ready:
                        continue
                    chunk = os.read(master, 65536)
                except OSError:
                    return
                if not chunk:
                    return
                out.extend(chunk)

        thread = threading.Thread(target=drain, daemon=True)
        thread.start()
        self.addCleanup(self._close, master, proc, stop)
        return proc, out, master, root / "state" / "nhsd"

    @staticmethod
    def _close(master, proc, stop):
        stop.set()
        try:
            os.close(master)
        except OSError:
            pass
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=30)

    def _wait_for(self, out: bytearray, needle: str, timeout: float = 60.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if needle in bytes(out).decode("utf-8", "replace"):
                return True
            time.sleep(0.05)
        return needle in bytes(out).decode("utf-8", "replace")

    def _wait_exit(self, proc, timeout: float = 60.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return proc.returncode
            time.sleep(0.05)
        return proc.poll()

    def test_the_wizard_paints_and_quits_on_q_without_writing(self):
        proc, out, master, presets = self._spawn(40, 100)
        try:
            self.assertTrue(self._wait_for(out, "pre-install configuration"),
                            "the wizard never painted its frame")
            os.write(master, b"q")
            self.assertTrue(self._wait_for(out, "QUIT THE WIZARD?"),
                            "q did not raise the confirm screen (W-R2: quit asks first)")
            os.write(master, b"y")
            self.assertEqual(self._wait_exit(proc), 0, "aborting the wizard is not a failure")
            self.assertTrue(self._wait_for(out, "no presets were written", 20.0))
            self.assertFalse(presets.exists(), "an abort writes nothing (W-R2)")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_a_terminal_below_the_floor_declines_in_one_line(self):
        proc, out, _master, presets = self._spawn(10, 40)
        try:
            self.assertEqual(self._wait_exit(proc), 0, "the floor decline must not fail the wizard")
            text = bytes(out).decode("utf-8", "replace")
            # The contract is one plain line, exit 0, nothing written. Which line depends on whether
            # this box's curses can even initialise at 40x10; the exact wording of the floor message
            # is pinned where it cannot be machine-dependent, in SkipDecisionTest above.
            self.assertIn("wizard skipped (", text)
            self.assertNotIn("pre-install configuration", text,
                             "it must not paint a page it cannot fit")
            self.assertFalse(presets.parent.exists(), "the skip path creates no state directory")
        finally:
            if proc.poll() is None:
                proc.kill()


if __name__ == "__main__":
    unittest.main()
