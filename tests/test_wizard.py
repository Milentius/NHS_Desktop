"""The pre-install configuration wizard (`tools/wizard.py`) — P2, 2026-12-10; restyled by W2, 2026-12-27.

Two kinds of test, deliberately split (owner ruling W-R10):

* **Non-curses logic, imported and asserted directly.** The wizard's decision-making is factored into
  pure functions — schema mirror, XDG path derivation, overrides-only pair collection, envelope
  shape, atomic write, the existing-file refusal, the `ai.enabled` gate, the skip decision, and since
  W2 the page flow (`flow_pages`/`Session`), the exit-code contract, the pre-curses floor prompt, the
  theme-colour mapping and — since W2-FIX, owner ruling 2026-12-27 — the cancel-cleanup ledger
  (`cancel_cleanup`/`restore_batch`, "cancel removes only what this session wrote") — so it is
  unit-testable without a terminal. Since W2-FIX5/FIX6 the same section also holds the ruling-A Tab
  model (`TabJumpTest`) and the dead-terminal exits (`DeadTerminalTest`), both driven through the real
  loops on a fake screen (`_KeyedWindow`/`_QuietCurses`) rather than through a copy of them. This file
  imports `tools/wizard.py` **by path** (`tools/` is not a
  package and the wizard must never be importable
  *through* `nhsd`: it runs before `nhsd` exists).
* **Real-pty tests**, gated on Linux + `curses`: that the UI starts and cancels cleanly, that the
  two-tier flow walks to the ready screen, that a batch really lands, that a cancel removes it again,
  and that the pre-curses floor prompt works with curses never called. That is the cheap half of the
  curses surface — the shape of the screens, the key bindings, the colour degradation, stay
  hand-verified on a real terminal by the
  owner, exactly as every previous UI chunk did. The pty harness follows the existing precedent
  (`tests/test_driver_lifecycle.py::PtyChild`, 117-166, and its use in `tests/test_instance_reap.py`
  187-199): `os.openpty()`, a drain thread, conditions polled rather than blind sleeps, and the child
  in its own session. **Wire fact for any harness that sends arrows:** with `keypad(True)` the child
  asks for application-cursor sequences, so Down is `ESC O B` (`b"\\x1bOB"`) here, not `ESC [ B` —
  the latter reads as a bare Esc, which is P2's own recorded note about xterm. **Shift+Tab is the
  exception, measured in W2-FIX5:** xterm's `kcbt` cap is `ESC [ Z`, so those three bytes really
  do read back as `KEY_BTAB` — while Right/Left/Home/End need the `ESC O …` form.

`test_mirror_matches_the_live_schema` is the one test here that *does* import `nhsd.settings` — from
the test side, which is allowed and is the whole point: the wizard mirrors the schema at runtime
because it cannot import it, and only a cross-check against the real `Config` keeps that mirror from
drifting. The wizard's own stdlib-only rule is pinned separately, by parsing its imports.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import resource
import shutil
import string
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
        # FILEBAR-1 retarget (named, strength kept, 2027-01-02): the schema grew TWO fields again,
        # not a section — `files.tree_width` + `ide.tree_width` (the sidebar width ceilings) took
        # the 66th and 67th slots. Both are plain `int` knobs the curses row CAN paint, so they join
        # as offered knobs (the `files.page_rows` route, not `EXCLUDED`), and `EXCLUDED` stays at
        # five. So both counts move by two — 65→67 fields, 60→62 offered knobs — and the per-field
        # kind/default loop below is untouched, which is the half that actually catches drift.
        self.assertEqual(len(self.live), 67, "the schema is 67 fields; a change here needs the mirror")
        self.assertEqual(len(mirrored), 67 - len(self.wizard.EXCLUDED))
        self.assertEqual(len(self.wizard.offered_fields()), 62,
                         "62 offered knobs: 67 fields minus the five EXCLUDED, in lockstep")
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
        self.assertEqual(keys, ["notify.history_limit"], "62 knobs offered, 1 written")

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

    def test_window_floor_is_the_r2_prompt_and_still_one_line(self):
        """W2/R2 retarget (named, strength kept): the floor now means a plain-text fork.

        P2's pin was "one line, exit 0, continue". Under R2 an interactive run *asks* first, so the
        pin moves to the prompt's wording — the size, the floor, and both answers, in plain text with
        no curses in it. P2's one-line skip is still pinned here too, because it is still what
        `install anyway` prints and what a mid-run resize below the floor prints; nothing was dropped.
        """
        self.assertEqual(self.wizard.terminal_too_small(20, 60), "", "the floor itself is allowed")
        self.assertFalse(self.wizard.below_floor(20, 60))
        self.assertTrue(self.wizard.below_floor(19, 90))
        self.assertTrue(self.wizard.below_floor(20, 59))
        for rows, cols in ((19, 90), (20, 59), (10, 40)):
            with self.subTest(rows=rows, cols=cols):
                line = self.wizard.terminal_too_small(rows, cols)
                self.assertTrue(line.startswith("wizard skipped (terminal "))
                self.assertIn(f"{cols}x{rows}", line)
                self.assertIn("60x20", line)
                text = "\n".join(self.wizard.floor_lines(rows, cols))
                self.assertIn(f"{cols}x{rows}", text, "the prompt names the real size")
                self.assertIn("60x20", text, "and the real floor")
                self.assertIn("Install anyway", text)
                self.assertIn("Cancel", text)
                self.assertNotIn("pre-install configuration", text,
                                 "the prompt is plain text, never a painted screen")

    def test_ai_gate_is_exactly_an_enabled_true_answer(self):
        values = self.wizard.default_values()
        self.assertFalse(self.wizard.ai_warning_required(values), "default off asks nothing")
        values["ai.enabled"] = True
        self.assertTrue(self.wizard.ai_warning_required(values))
        values["ai.enabled"] = False
        self.assertFalse(self.wizard.ai_warning_required(values))


class ExitCodeContractTest(unittest.TestCase):
    """W2/R1: the seam is one number. 0 proceeds, 10 cancels, anything else is a crash.

    This is the whole contract `install.sh` reads, pinned on the wizard's side without a terminal;
    `tests/test_installer.py::WizardHookTest` pins the bash side of the same two numbers.
    """

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    def _session(self, written=False, target=None, **kw):
        return self.wizard.Session(values=self.wizard.default_values(), themes=(),
                                   target=target or Path("/tmp/nhsd-contract-check/presets.json"),
                                   written=written, **kw)

    def test_the_two_numbers_are_the_named_ones(self):
        self.assertEqual(self.wizard.EXIT_PROCEED, 0)
        self.assertEqual(self.wizard.EXIT_CANCELLED, 10,
                         "install.sh compares this literal; a silent change would unpin the seam")

    def test_every_non_cancel_outcome_proceeds(self):
        for outcome in (self.wizard.WRITTEN, self.wizard.DONE, self.wizard.FAILED,
                        self.wizard.STAY, "skip:wizard skipped (terminal 40x10 ...)"):
            with self.subTest(outcome=outcome):
                self.assertEqual(self.wizard.exit_code(outcome), self.wizard.EXIT_PROCEED)

    def test_a_cancel_is_the_only_outcome_that_leaves_10(self):
        self.assertEqual(self.wizard.exit_code(self.wizard.ABORT), self.wizard.EXIT_CANCELLED)

    def test_the_cancel_line_is_what_install_sh_logs(self):
        self.assertEqual(self.wizard.CANCEL_LINE, "installation cancelled — nothing was installed")
        self.assertEqual(self.wizard.cancel_notice(self._session()), self.wizard.CANCEL_LINE)

    def test_a_cancel_after_a_write_says_the_batch_was_removed(self):
        """W2-FIX retarget (named, strength kept): the batch is gone, and the line says so.

        W2's pin read "a run that wrote says the batch is there", because that was the truth R4 left
        behind. The owner's ruling of 2026-12-27 — "cancel removes only what this session wrote" —
        moved the truth, so the pin moves with it and stays at least as strong: the notice is still
        produced by the real route (`cancel_cleanup`, then `cancel_notice`), still names the target,
        still differs from the plain cancel line, and now the file it names is actually absent.
        """
        root = Path(tempfile.mkdtemp(prefix="nhsd-wizard-notice-"))
        self.addCleanup(shutil.rmtree, root, True)
        target = root / "state" / "nhsd" / "presets.json"
        self.wizard.write_batch(target, [{"key": "shell.workspaces", "value": 3}])
        session = self._session(target=target, written=True)
        self.wizard.cancel_cleanup(session)
        notice = self.wizard.cancel_notice(session)
        self.assertIn("installation cancelled", notice)
        self.assertIn(str(target), notice, "the line still names the file it dealt with")
        self.assertIn("removed", notice, "and states what happened to it")
        self.assertNotEqual(notice, self.wizard.CANCEL_LINE,
                            "a run that wrote must not claim it wrote nothing")
        self.assertFalse(target.exists(), "the ruling's substance: the batch this run wrote is gone")

    def test_a_written_batch_the_cleanup_left_behind_is_reported_as_left_behind(self):
        """The one state the flow must never reach, pinned anyway: written, and NOT undone.

        `main()` calls `cancel_cleanup()` before it prints, so a written session normally arrives here
        already cleaned. If a future route ever prints a cancel without cleaning, the line must not
        claim nothing was written — this is the pin that keeps that fallback honest (and it is the
        retargeted home of W2's old "the batch is there" assertion).
        """
        notice = self.wizard.cancel_notice(self._session(written=True))
        self.assertIn("installation cancelled", notice)
        self.assertIn("/tmp/nhsd-contract-check/presets.json", notice)
        self.assertIn("still there", notice)
        self.assertNotEqual(notice, self.wizard.CANCEL_LINE)


class CancelCleanupTest(unittest.TestCase):
    """W2-FIX (owner ruling 2026-12-27): "cancel removes only what this session wrote".

    Every case the ruling enumerates, plus the two cleanup failures it forbids a traceback for. This
    is all pure logic against a real temporary state root: `cancel_cleanup()` touches the filesystem
    and nothing else, so no terminal is needed — the pty leg of the same route lives in
    `WizardPtySmokeTest`, and `main()`'s single call site is what joins the two halves.
    """

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="nhsd-wizard-cancel-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.state = self.root / "state" / "nhsd"
        self.target = self.state / "presets.json"

    def _session(self, **kw):
        target = kw.pop("target", self.target)
        return self.wizard.Session(values=self.wizard.default_values(), themes=(),
                                   target=target, **kw)

    def _original(self, mode=0o600, text=None):
        """A batch that was already there when the wizard started, as the user's own file."""
        self.state.mkdir(parents=True, exist_ok=True)
        body = text if text is not None else json.dumps(
            {"version": 1, "presets": [{"key": "shell.workspaces", "value": 2}]})
        self.target.write_text(body, encoding="utf-8")
        os.chmod(self.target, mode)
        return body

    def _replaced(self, session, value=4):
        """The state `_write_act()` leaves after a REPLACED write, without a screen: backup first."""
        session.backup = session.target.read_bytes()
        session.backup_mode = session.target.stat().st_mode & 0o777
        session.replaced = True
        self.wizard.write_batch(session.target, [{"key": "shell.workspaces", "value": value}])
        session.written = True

    # -- the four cases of the ruling ---------------------------------------------------------

    def test_a_batch_this_run_wrote_is_removed_on_cancel(self):
        """Case 1: no batch existed, this session wrote one, the user cancels → the batch is removed."""
        session = self._session()
        self.wizard.write_batch(self.target, [{"key": "shell.workspaces", "value": 3}])
        session.written = True
        self.wizard.cancel_cleanup(session)
        self.assertFalse(self.target.exists(), "a cancelled run must not leave its own batch behind")
        self.assertEqual(session.undone, "removed")
        self.assertEqual(session.cleanup_error, "")
        notice = self.wizard.cancel_notice(session)
        self.assertIn("installation cancelled", notice)
        self.assertIn(str(self.target), notice)
        self.assertIn("removed", notice, "the line states what it actually did")

    def test_the_state_directory_a_write_created_is_left_in_place(self):
        """Recorded reading of the ruling: it names the BATCH, and a directory is not what was written.

        Removing a directory is the one irreversible thing this could do, so cleanup does not do it:
        the empty 0700 state root survives a cancel. Pinned here so that a later change to it is a
        named decision rather than a drift.
        """
        session = self._session()
        self.wizard.write_batch(self.target, [{"key": "shell.workspaces", "value": 3}])
        session.written = True
        self.wizard.cancel_cleanup(session)
        self.assertFalse(self.target.exists())
        self.assertTrue(self.state.is_dir(), "the batch is removed; the directory that held it stays")
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)

    def test_a_batch_that_vanished_before_the_cancel_is_still_reported_as_removed(self):
        """The user deleted it themselves: the wanted state is reached, and no OSError escapes."""
        session = self._session()
        self.wizard.write_batch(self.target, [{"key": "shell.workspaces", "value": 3}])
        session.written = True
        os.unlink(self.target)
        self.wizard.cancel_cleanup(session)
        self.assertEqual(session.undone, "removed")
        self.assertEqual(session.cleanup_error, "")
        self.assertFalse(self.target.exists())

    def test_a_pre_existing_batch_this_run_never_replaced_is_byte_for_byte(self):
        """Case 2: a batch existed, was never replaced → untouched, content, mode AND mtime."""
        body = self._original()
        before = self.target.stat()
        session = self._session(preexisting=True)
        self.wizard.cancel_cleanup(session)
        after = self.target.stat()
        self.assertEqual(self.target.read_text(encoding="utf-8"), body)
        self.assertEqual(after.st_mode & 0o777, before.st_mode & 0o777)
        self.assertEqual(after.st_mtime_ns, before.st_mtime_ns,
                         "cleanup must not so much as open the user's file for writing")
        self.assertEqual(after.st_ino, before.st_ino, "not even replaced-and-restored: it is the file")
        self.assertEqual(session.undone, "", "nothing was written, so nothing was undone")
        notice = self.wizard.cancel_notice(session)
        self.assertIn("installation cancelled", notice)
        self.assertIn("untouched", notice, "the line says the existing batch is still the user's")
        self.assertIn(str(self.target), notice)

    def test_a_replace_then_cancel_restores_the_original_bytes_and_mode(self):
        """Case 3: the user chose "replace it and write", then cancelled → the original comes back."""
        for mode in (0o600, 0o640):
            with self.subTest(mode=oct(mode)):
                root = Path(tempfile.mkdtemp(prefix="nhsd-wizard-cancel-restore-"))
                self.addCleanup(shutil.rmtree, root, True)
                state = root / "state" / "nhsd"
                state.mkdir(parents=True)
                target = state / "presets.json"
                body = json.dumps({"version": 1, "presets": [{"key": "theme.name", "value": "mono"}]})
                target.write_text(body, encoding="utf-8")
                os.chmod(target, mode)
                session = self._session(target=target, preexisting=True)
                self._replaced(session)
                self.assertNotEqual(target.read_text(encoding="utf-8"), body, "the replace landed")
                self.wizard.cancel_cleanup(session)
                self.assertEqual(target.read_text(encoding="utf-8"), body,
                                 "cancel puts the user's bytes back")
                self.assertEqual(target.stat().st_mode & 0o777, mode,
                                 "and the mode that was there, which is 0600 for every nhsd batch")
                self.assertEqual(session.undone, "restored")
                self.assertIsNone(session.backup, "the bytes are back on disk, not held in memory")
                notice = self.wizard.cancel_notice(session)
                self.assertIn("installation cancelled", notice)
                self.assertIn("restored", notice)
                self.assertIn(str(target), notice)

    def test_a_declined_overwrite_gate_leaves_the_existing_batch_untouched(self):
        """Case 2 again, from the route that reaches it: `n` on the gate returns ABORT, unwritten."""
        body = self._original()
        before = self.target.stat()
        session = self._session(preexisting=True)
        self.assertEqual(self.wizard.write_action(True, False), "abort")
        self.wizard.cancel_cleanup(session)
        self.assertEqual(self.target.read_text(encoding="utf-8"), body)
        self.assertEqual(self.target.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertIn("untouched", self.wizard.cancel_notice(session))

    def test_a_failed_write_leaves_the_existing_batch_untouched(self):
        """Case 4: a FAILED write proceeds as today — cleanup is a cancel path, and this is not one."""
        body = self._original()
        before = self.target.stat()
        session = self._session(preexisting=True)
        session.error = f"{self.target}: read-only file system"   # what `_write_act` leaves behind
        self.wizard.cancel_cleanup(session)
        self.assertEqual(self.target.read_text(encoding="utf-8"), body)
        self.assertEqual(self.target.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(session.undone, "")
        self.assertEqual(self.wizard.exit_code(self.wizard.FAILED), self.wizard.EXIT_PROCEED)

    def test_cleanup_touches_nothing_when_nothing_was_written(self):
        """The no-op route: Ctrl+C at the pre-curses prompt, or a quit on page one."""
        session = self._session()
        self.wizard.cancel_cleanup(session)
        self.assertFalse(self.state.exists(), "a cancel that wrote nothing must not create the root")
        self.assertEqual(session.undone, "")
        self.assertEqual(self.wizard.cancel_notice(session), self.wizard.CANCEL_LINE)

    # -- the write act's half: the backup ------------------------------------------------------

    def test_the_write_act_backs_up_the_original_before_it_replaces(self):
        """A replace is only honest if cancel can undo it — so the bytes are taken BEFORE the write.

        `_write_act` is driven for real here with its one screen call stubbed to answer yes, which is
        the cheapest way to prove the backup belongs to the route the user walks and not only to the
        cleanup function.
        """
        body = self._original()
        session = self._session(preexisting=True)
        session.values["shell.workspaces"] = 4
        real = self.wizard._confirm
        self.wizard._confirm = lambda *a, **k: True
        self.addCleanup(setattr, self.wizard, "_confirm", real)
        outcome = self.wizard._write_act(None, None, session)
        self.assertEqual(outcome, self.wizard.ADVANCE)
        self.assertTrue(session.written and session.replaced)
        self.assertEqual(session.backup, body.encode("utf-8"), "the original is held before the swap")
        self.assertEqual(session.backup_mode, 0o600)
        self.assertNotEqual(self.target.read_text(encoding="utf-8"), body, "and the write did land")
        self.wizard.cancel_cleanup(session)
        self.assertEqual(self.target.read_text(encoding="utf-8"), body, "cancel puts it back")

    def test_a_fresh_write_records_no_replace_and_no_backup(self):
        """No existing batch → nothing to undo but the file itself, so cleanup just removes it."""
        session = self._session()
        session.values["shell.workspaces"] = 4
        real = self.wizard._confirm
        self.wizard._confirm = lambda *a, **k: True
        self.addCleanup(setattr, self.wizard, "_confirm", real)
        self.assertEqual(self.wizard._write_act(None, None, session), self.wizard.ADVANCE)
        self.assertTrue(session.written)
        self.assertFalse(session.replaced, "there was nothing there to replace")
        self.assertIsNone(session.backup)
        self.wizard.cancel_cleanup(session)
        self.assertEqual(session.undone, "removed")
        self.assertFalse(self.target.exists())

    def test_an_unreadable_existing_batch_is_not_replaced_at_all(self):
        """The one case where the wizard refuses its own write: no backup possible, so no replace."""
        if os.geteuid() == 0:
            self.skipTest("root ignores the permission bits (the precedent in tests/test_files.py)")
        body = self._original()
        os.chmod(self.target, 0o000)
        self.addCleanup(os.chmod, self.target, 0o600)
        session = self._session(preexisting=True)
        session.values["shell.workspaces"] = 4
        real = self.wizard._confirm
        self.wizard._confirm = lambda *a, **k: True
        self.addCleanup(setattr, self.wizard, "_confirm", real)
        self.assertEqual(self.wizard._write_act(None, None, session), self.wizard.FAILED)
        self.assertFalse(session.written, "nothing was written, so cancel has nothing to remove")
        self.assertIsNone(session.backup)
        os.chmod(self.target, 0o600)
        self.assertEqual(self.target.read_text(encoding="utf-8"), body,
                         "the user's batch survived the attempt untouched")
        self.wizard.cancel_cleanup(session)
        self.assertEqual(self.target.read_text(encoding="utf-8"), body)

    def test_the_backup_is_dropped_when_the_user_installs(self):
        """Install is the point a replace stops being undoable, so the in-memory original goes with it."""
        self._original()
        session = self._session(preexisting=True)
        self._replaced(session)
        self.assertIsNotNone(session.backup)
        self.assertEqual(self.wizard._press(None, None, session, self.wizard.INSTALL),
                         self.wizard.WRITTEN)
        self.assertIsNone(session.backup, "ruling 3: discard the backup on Install")

    def test_the_quit_confirm_says_what_the_cancel_will_actually_do(self):
        """The screen the user reads BEFORE deciding must match the ruling, on every written branch."""
        seen = []
        real = self.wizard._confirm
        self.addCleanup(setattr, self.wizard, "_confirm", real)

        def spy(stdscr, paint, title, lines, **kw):
            seen.append((title, "\n".join(lines)))
            return True

        self.wizard._confirm = spy
        self.assertTrue(self.wizard._abandon(None, None, self._session(written=True)))
        self.assertEqual(seen[-1][0], "QUIT THE WIZARD?")
        self.assertIn("already written", seen[-1][1], "the batch is stated as landed")
        self.assertIn("removed", seen[-1][1], "and as coming back off the disk")
        self.assertNotIn("stays where it is", seen[-1][1],
                         "the screen must not promise the batch survives a cancel")
        self.wizard._abandon(None, None, self._session(written=True, replaced=True))
        self.assertIn("replaced", seen[-1][1])
        self.assertIn("restored", seen[-1][1], "a replace is described as undoable, not as a loss")
        self.wizard._abandon(None, None, self._session())
        self.assertIn("Nothing has been written", seen[-1][1], "the never-written branch is unchanged")

    # -- cleanup failure -----------------------------------------------------------------------

    def test_a_removal_that_fails_is_one_line_and_still_a_cancel(self):
        """An OSError here costs one honest line. Never a traceback, never a different exit code."""
        session = self._session()
        self.target.mkdir(parents=True)          # unlink on a directory raises IsADirectoryError
        session.written = True
        self.wizard.cancel_cleanup(session)
        self.assertIn("could not be removed", session.cleanup_error)
        self.assertIn(str(self.target), session.cleanup_error)
        self.assertEqual(session.undone, "")
        notice = self.wizard.cancel_notice(session)
        self.assertEqual(len(notice.splitlines()), 1, "one line, as the ruling says")
        self.assertTrue(notice.startswith("installation cancelled — "), notice)
        self.assertIn("Is a directory", notice, "the line names the reason")
        self.assertNotIn("Traceback", notice)
        self.assertEqual(self.wizard.exit_code(self.wizard.ABORT), self.wizard.EXIT_CANCELLED)

    def test_a_restore_that_fails_is_one_line_and_still_a_cancel(self):
        """The other cleanup branch: the original could not be put back, and the line says so."""
        session = self._session()
        self.target.mkdir(parents=True)          # os.replace of a file onto a directory raises
        session.written = True
        session.replaced = True
        session.backup = b'{"version": 1, "presets": []}'
        self.wizard.cancel_cleanup(session)
        self.assertIn("could not be restored", session.cleanup_error)
        self.assertIn(str(self.target), session.cleanup_error)
        notice = self.wizard.cancel_notice(session)
        self.assertEqual(len(notice.splitlines()), 1)
        self.assertTrue(notice.startswith("installation cancelled — "), notice)
        self.assertNotIn("Traceback", notice)
        self.assertEqual(self.wizard.exit_code(self.wizard.ABORT), self.wizard.EXIT_CANCELLED)

    def test_a_failed_cleanup_leaves_no_temp_file_behind(self):
        """The restore is temp+replace, so a failed one must not litter the user's state directory."""
        parent = self.root / "state"
        parent.mkdir(parents=True)
        blocker = parent / "presets.json"
        blocker.mkdir()                           # the replace target: a directory, so it must fail
        session = self._session(target=blocker, written=True, replaced=True,
                                backup=b'{"version": 1, "presets": []}')
        self.wizard.cancel_cleanup(session)
        self.assertTrue(session.cleanup_error)
        leftovers = [p.name for p in parent.iterdir() if p.name != "presets.json"]
        self.assertEqual(leftovers, [], f"a failed restore left temp files: {leftovers}")

    def test_main_cleans_up_from_one_place_before_it_prints(self):
        """The shape the ruling asks for: ONE call site, on the cancel path, before the notice.

        Every ABORT route — the overwrite gate, the fresh-batch confirm, the quit confirm on any page,
        the ready screen's Cancel, Ctrl+C inside the loop — returns ABORT to `main()`, and the
        KeyboardInterrupt that lands around `curses.wrapper` is turned into the same outcome instead of
        printing past the cleanup. This pins that no route was left to print on its own.
        """
        import inspect

        source = inspect.getsource(self.wizard.main)
        self.assertEqual(source.count("cancel_cleanup(session)"), 1,
                         "cleanup must live in one place, not be scattered across the abort routes")
        self.assertLess(source.index("cancel_cleanup(session)"),
                        source.index("cancel_notice(session)"),
                        "the notice has to describe what cleanup did, so cleanup comes first")
        self.assertIn("outcome = ABORT", source,
                      "Ctrl+C around the wrapper takes the same route as every other cancel")
        self.assertIn("preexisting=target.exists()", source,
                      "the ruling's frame is the state root as it was BEFORE the wizard started, "
                      "and that moment is recorded once, at startup")
        whole = inspect.getsource(self.wizard)
        self.assertEqual(whole.count("cancel_cleanup(session)"), 1,
                         f"nothing else may call it: {whole.count('cancel_cleanup(session)')}")


class PathNoteHintTest(unittest.TestCase):
    """W2-FIX (parked polish): the three path knobs say that ~ is not expanded. Note text only."""

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    def test_the_three_path_fields_carry_the_tilde_warning(self):
        by_key = {f.key: f for f in self.wizard.offered_fields()}
        for key, stem in (("files.root", "empty means your home directory"),
                          ("files.trash_dir", "empty means ~/.local/share/nhsd/trash"),
                          ("search.roots", "absolute dirs, colon-separated; empty = home")):
            with self.subTest(key=key):
                field = by_key[key]
                self.assertIn("~ is not expanded", field.note, "the hint the owner asked for")
                self.assertTrue(field.note.startswith(stem),
                                "appended to the existing note text, not replacing it")
                self.assertEqual(field.default, "", "defaults untouched")
                self.assertEqual(field.kind, "str", "kinds untouched")

    def test_the_hints_still_fit_the_dialog_that_paints_them(self):
        """Measured, not assumed: `_dtxt` clips at the dialog's interior, and a clipped hint is a loss."""
        by_key = {f.key: f for f in self.wizard.offered_fields()}
        budget = self.wizard.DIALOG_COLS - 4 - len("hint: ")   # col 2, two-cell margin, the "hint: " prefix
        for key in ("files.root", "files.trash_dir", "search.roots"):
            with self.subTest(key=key):
                self.assertLessEqual(len(by_key[key].note), budget,
                                     f"{key}'s note would be cut off in the editor overlay")

    def test_no_validation_or_expansion_was_added_alongside_the_notes(self):
        """The ruling is note text ONLY: the wizard still takes a path-shaped string as it came."""
        field = {f.key: f for f in self.wizard.offered_fields()}["files.root"]
        self.assertEqual(self.wizard.parse_value(field, "~/elsewhere"), (True, "~/elsewhere", ""),
                         "the hint warns; it does not start enforcing or expanding anything")


class FloorPromptTest(unittest.TestCase):
    """W2/R2: the fork that happens BEFORE curses is asked — plain text, plain stdin, no hang."""

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    def _reader(self, lines):
        pending = list(lines)

        def readline():
            return pending.pop(0) if pending else ""

        return readline

    def _ask(self, lines):
        """`ask_floor_choice`, with its re-prompt text swallowed: the answer is what is pinned here."""
        with contextlib.redirect_stdout(io.StringIO()):
            return self.wizard.ask_floor_choice(self._reader(lines))

    def test_answers_parse_to_the_two_choices(self):
        table = {"": "install", "1": "install", "i": "install", "y": "install", "yes": "install",
                 "install": "install", "2": "cancel", "c": "cancel", "n": "cancel", "no": "cancel",
                 "q": "cancel", "cancel": "cancel", " 2 ": "cancel", "CANCEL": "cancel",
                 "3": "", "maybe": "", "x": ""}
        for text, answer in table.items():
            with self.subTest(text=text):
                self.assertEqual(self.wizard.parse_floor_answer(text), answer)

    def test_an_explicit_answer_wins_and_blank_takes_the_default(self):
        self.assertEqual(self._ask(["2\n"]), "cancel")
        self.assertEqual(self._ask(["1\n"]), "install")
        self.assertEqual(self._ask(["\n"]), "install")

    def test_eof_garbage_and_a_broken_stream_never_cancel(self):
        """The wizard must never be the reason an install stops: only an explicit cancel cancels."""
        self.assertEqual(self._ask([]), "install")
        self.assertEqual(self._ask(["9\n", "?\n"]), "install")
        self.assertEqual(self._ask(["9\n"] * 40), "install",
                         "the retry cap means garbage cannot hang the installer")
        self.assertEqual(self.wizard.FLOOR_PROMPT, "Your choice [1]: ")

    def test_a_broken_reader_is_an_eof(self):
        def readline():
            raise OSError("no terminal")

        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.wizard.ask_floor_choice(readline), "install")

    def test_garbage_then_a_real_answer_still_works(self):
        self.assertEqual(self._ask(["9\n", "?\n", "2\n"]), "cancel")

    def test_an_unusable_terminal_is_named_before_curses_too(self):
        for term in ("dumb", "", "unknown", "DUMB", "none"):
            self.assertTrue(self.wizard.unusable_terminal(term), f"TERM={term!r} cannot draw a dialog")
        for term in ("xterm-256color", "xterm", "linux", "screen-256color"):
            self.assertFalse(self.wizard.unusable_terminal(term), term)
        text = "\n".join(self.wizard.prompt_lines(self.wizard.unusable_problem("dumb")))
        self.assertIn("TERM=dumb", text)
        self.assertIn("Install anyway", text)
        self.assertIn("Cancel", text)
        self.assertIn("TERM=(unset)", "\n".join(self.wizard.prompt_lines(
            self.wizard.unusable_problem(""))))

    def test_the_size_comes_from_the_terminal_not_from_a_guess(self):
        """`terminal_size` never raises and never returns a zero: the floor check needs numbers."""
        rows, cols = self.wizard.terminal_size()
        self.assertIsInstance(rows, int)
        self.assertIsInstance(cols, int)
        self.assertGreater(rows, 0)
        self.assertGreater(cols, 0)


class FlowTest(unittest.TestCase):
    """W2/R4: the two-tier order, and W2/R3: the focus model — both pure, both pinned here."""

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    def _session(self, **kw):
        return self.wizard.Session(values=self.wizard.default_values(), themes=(),
                                   target=Path("/tmp/nhsd-flow-check/presets.json"), **kw)

    def test_the_default_flow_is_the_r4_order(self):
        kinds = [page.kind for page in self.wizard.flow_pages(False)]
        self.assertEqual(kinds, [self.wizard.WELCOME, self.wizard.SECTION, self.wizard.SECTION,
                                 self.wizard.SECTION, self.wizard.DOOR, self.wizard.REVIEW,
                                 self.wizard.READY],
                         "welcome → essentials (3) → the door → review → ready, with advanced skipped")
        self.assertEqual([page.section.name for page in self.wizard.flow_pages(False)
                          if page.kind == self.wizard.SECTION],
                         list(self.wizard.ESSENTIAL_SECTIONS))

    def test_entering_the_door_adds_the_rest_in_schema_order(self):
        pages = self.wizard.flow_pages(True)
        self.assertEqual([page.kind for page in pages[:5]],
                         [self.wizard.WELCOME, self.wizard.SECTION, self.wizard.SECTION,
                          self.wizard.SECTION, self.wizard.DOOR])
        walked = [page.section.name for page in pages if page.kind == self.wizard.SECTION][3:]
        self.assertEqual(walked, [section.name for section in self.wizard.SCHEMA
                                  if section.name not in self.wizard.ESSENTIAL_SECTIONS],
                         "the advanced tier is the schema's own order, nothing invented")
        self.assertEqual([page.kind for page in pages[-2:]],
                         [self.wizard.REVIEW, self.wizard.READY])

    def test_every_offered_knob_is_reachable_exactly_once(self):
        offered = [field.key for field in self.wizard.offered_fields()]
        self.assertEqual(len(offered), 62, "the drift guard's own number, restated for this pin")

        def walked(advanced):
            return [field.key for page in self.wizard.flow_pages(advanced) for field in page.fields()]

        self.assertEqual(sorted(walked(True)), sorted(offered),
                         "opening the door reaches all 62 knobs, each exactly once")
        essentials = [field.key for section in self.wizard.essential_sections()
                      for field in section.fields]
        self.assertEqual(sorted(walked(False)), sorted(essentials),
                         "the default path reaches the essentials and nothing else")
        skipped = set(offered) - set(walked(False))
        self.assertEqual(sorted(skipped),
                         sorted(field.key for section in self.wizard.advanced_sections()
                                for field in section.fields),
                         "what the default path skips is exactly the advanced tier, no more")

    def test_the_button_rows_are_the_r3_row_and_the_two_named_exceptions(self):
        pages = {page.kind: page.buttons for page in self.wizard.flow_pages(True)}
        labels = lambda buttons: tuple(b.label for b in buttons)  # noqa: E731
        self.assertEqual(labels(pages[self.wizard.SECTION]), ("< Back", "Next >", "Cancel"))
        self.assertEqual(labels(pages[self.wizard.DOOR]), ("< Back", "Next >", "Cancel"))
        self.assertEqual(labels(pages[self.wizard.REVIEW]), ("< Back", "Next >", "Cancel"))
        self.assertEqual(labels(pages[self.wizard.WELCOME]), ("Next >", "Cancel"),
                         "the first screen has no Back: nothing precedes it")
        self.assertEqual(labels(pages[self.wizard.READY]), ("Install", "Cancel"),
                         "R4: the last screen acts, it does not advance")
        actions = {b.action for buttons in pages.values() for b in buttons}
        self.assertEqual(actions, {self.wizard.BACK, self.wizard.NEXT, self.wizard.CANCEL,
                                   self.wizard.INSTALL})

    def test_the_last_essentials_page_is_the_one_the_door_follows(self):
        """The AI arming gate keeps its P2 place: leaving the last section before the answers act."""
        pages = self.wizard.flow_pages(False)
        door = next(index for index, page in enumerate(pages) if page.kind == self.wizard.DOOR)
        last = pages[door - 1]
        self.assertEqual(last.section.name, self.wizard.ESSENTIAL_SECTIONS[-1])
        self.assertEqual(last.kind, self.wizard.SECTION)
        self.assertIn(self.wizard.AI_ENABLED_KEY, [field.key for field in last.fields()])

    def test_controls_are_fields_then_buttons(self):
        page = next(p for p in self.wizard.flow_pages(False) if p.section is not None)
        controls = page.controls()
        self.assertEqual(controls[:page.head_count()],
                         tuple(("field", index) for index in range(len(page.fields()))))
        self.assertEqual(controls[page.head_count():],
                         tuple(("button", index) for index in range(len(page.buttons))))
        door = next(p for p in self.wizard.flow_pages(False) if p.kind == self.wizard.DOOR)
        self.assertEqual(door.controls()[0], ("toggle", 0), "the door's one control is its toggle")

    def test_arrows_move_focus_the_way_r3_says(self):
        """W2-FIX5 retarget (named, strength kept): the arrows' walk is exactly what R3 shipped.

        This case pinned R3's whole focus model, Tab included. Owner ruling A (2026-12-27) took
        Tab/Shift+Tab off the walk and gave them a jump, which `TabJumpTest` now pins per page kind; the
        two wrapping assertions moved there as jump assertions, and every arrow claim stays here
        untouched — Left/Right across fields AND buttons, clamped at both ends, Up/Down inside the
        fields, and Up from a button entering the last field rather than stepping one left.
        """
        session = self._session()
        session.page = 1  # the theme section: 2 fields, then 3 buttons
        fields = len(session.controls()) - 3
        self.assertEqual(session.focused(), ("field", 0))
        session.move_focus(1)
        self.assertEqual(session.focused(), ("field", 1))
        session.move_focus(1)
        self.assertEqual(session.focused(), ("button", 0), "Right leaves the fields and enters buttons")
        session.move_field(-1)
        self.assertEqual(session.focused(), ("field", fields - 1),
                         "Up from a button enters the last field, it does not step one left")
        session.move_field(1)
        self.assertEqual(session.focused(), ("field", fields - 1), "Down stays inside the fields")
        session.cursor = 0
        for _ in range(20):
            session.move_focus(-1)
        self.assertEqual(session.focused(), ("field", 0), "Left clamps; it never runs off the row")
        for _ in range(20):
            session.move_focus(1)
        self.assertEqual(session.focused(), ("button", 2), "Right clamps at the last control too")

    def test_opening_the_door_grows_the_flow_in_place(self):
        session = self._session()
        session.page = 4  # the door
        self.assertEqual(session.current().kind, self.wizard.DOOR)
        before = session.page_count
        session.advanced = True
        session.clamp()
        self.assertEqual(session.page_count, before + len(self.wizard.advanced_sections()))
        self.assertEqual(session.current().kind, self.wizard.DOOR, "the door stays where it was")
        session.page += 1
        self.assertEqual(session.current().section.name,
                         self.wizard.advanced_sections()[0].name)
        session.advanced = False
        session.clamp()
        self.assertEqual(session.current().kind, self.wizard.REVIEW,
                         "closing the door again lands the walk back on the review page")


class _QuietCurses:
    """The real `curses`, with the calls that need a live screen made harmless.

    `has_colors()` answers False, so every paint is the plain look and no pair is allocated; every
    constant the key handling compares against stays the real module's, so the bytes these tests drive are
    the bytes a terminal sends. The same device as `EditorCaretTest._QuietCurses`, shared by the two
    classes that drive the input loops themselves rather than one overlay's geometry.
    """

    def __init__(self, module):
        self.module = module

    def __getattr__(self, name):
        return getattr(self.module, name)

    def noecho(self):
        pass

    def echo(self):
        pass

    def cbreak(self):
        pass

    def nocbreak(self):
        pass

    def nonl(self):
        pass

    def curs_set(self, value):
        pass

    def has_colors(self):
        return False


class _KeyedWindow:
    """A curses window that answers a scripted list of keys, then ERR — and refuses to be spun.

    Once the script runs out the window answers `curses.ERR` (-1) forever, which every input loop leaves on
    since W2-FIX6: that is what lets a key sequence be pinned without a terminal AND still terminate. A
    loop that ignored the ERR comes back for another key, and `ASK_LIMIT` turns the owner's 7.5-hour spin
    into a failed assertion instead of a hung suite.
    """

    ASK_LIMIT = 20

    def __init__(self, keys=(), rows: int = 40, cols: int = 100):
        self.keys = list(keys)
        self.size = (rows, cols)
        self.asks = 0
        self.errs = 0
        self.frames = 0

    def getmaxyx(self):
        return self.size

    def addnstr(self, *args):
        self.frames += 1

    def addch(self, *args, **kwargs):
        pass

    def bkgdset(self, mask):
        pass

    def erase(self):
        pass

    def move(self, row, col):
        pass

    def refresh(self):
        pass

    def keypad(self, value):
        pass

    def getch(self):
        self.asks += 1
        if self.keys:
            return self.keys.pop(0)
        self.errs += 1
        if self.errs > self.ASK_LIMIT:
            raise AssertionError(f"the terminal was asked for {self.errs} keys after it died: the loop is "
                                 "spinning, which is the W2-FIX6 defect")
        return -1


class TabJumpTest(unittest.TestCase):
    """W2-FIX5 — owner ruling A (2026-12-27), verbatim: "Tab (key 9) jumps focus DIRECTLY to the page's
    FORWARD button — the button whose action advances (NEXT, or INSTALL on the ready page). Shift+Tab
    (KEY_BTAB) jumps DIRECTLY to the BACK button; if the page has NO Back button, Shift+Tab is a NO-OP
    (owner's explicit clarification — no fallback to previous control, nothing moves)."

    **What each page kind does under the new rule** — the table these pins hold, for the flow the wizard
    really ships (`flow_pages`, both tiers):

    | page kind | buttons        | head | Tab lands on        | Shift+Tab lands on  |
    |-----------|----------------|------|---------------------|---------------------|
    | section   | NAV_BUTTONS    | n    | `[ Next > ]`        | `[ < Back ]`        |
    | door      | NAV_BUTTONS    | 1    | `[ Next > ]`        | `[ < Back ]`        |
    | review    | NAV_BUTTONS    | 0    | `[ Next > ]`        | `[ < Back ]`        |
    | welcome   | START_BUTTONS  | 0    | `[ Next > ]`        | nothing — no Back   |
    | ready     | FINAL_BUTTONS  | 0    | `[ Install ]`       | nothing — no Back   |
    | (no advancing button) | any  | —    | nothing             | nothing             |

    The target is looked up by ACTION (`FORWARD_ACTIONS` = NEXT-or-INSTALL, `BACKWARD_ACTIONS` = BACK),
    never by index, which is why the ready page's forward target is `Install` with no special case in the
    loop — and why the last row is a no-op rather than a guess. The two consequences the owner accepted
    with the ruling are pinned too: Tab+Enter on the ready page installs, and the door's toggle is no
    longer one Tab away (the arrows still reach it).
    """

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    def _session(self, index: int, advanced: bool = False, cursor: int = 0):
        w = self.wizard
        session = w.Session(values=w.default_values(), themes=(),
                            target=Path("/tmp/nhsd-tab-jump/presets.json"), advanced=advanced)
        session.page = index
        session.cursor = cursor
        session.clamp()
        return session

    def _on(self, page):
        """A session whose whole flow is the page given — how a layout the flow lacks gets pinned."""
        session = self._session(0)
        session.pages = lambda: (page,)
        session.clamp()
        return session

    def _section(self):
        return next(s for s in self.wizard.SCHEMA if s.name == "theme")

    def _index_of(self, kind: str, advanced: bool = False) -> int:
        pages = self.wizard.flow_pages(advanced)
        return next(index for index, page in enumerate(pages) if page.kind == kind)

    def test_nav_pages_jump_to_next_and_to_back(self):
        """Rows 1-3 of the table: every NAV page, in both tiers, from whatever the focus already is."""
        w = self.wizard
        for advanced in (False, True):
            for index, page in enumerate(w.flow_pages(advanced)):
                if page.buttons != w.NAV_BUTTONS:
                    continue
                with self.subTest(page=page.kind, index=index, advanced=advanced):
                    self.assertEqual(page.focus_for(w.FORWARD_ACTIONS), page.head_count() + 1,
                                     "Tab is the button whose action is NEXT")
                    self.assertEqual(page.focus_for(w.BACKWARD_ACTIONS), page.head_count(),
                                     "Shift+Tab is the button whose action is BACK")
                    for start in range(len(page.controls())):
                        session = self._session(index, advanced, cursor=start)
                        session.jump_focus(w.FORWARD_ACTIONS)
                        self.assertEqual(session.focused(), ("button", 1),
                                         "the jump is DIRECT, so the starting control cannot change it")
                        session.jump_focus(w.BACKWARD_ACTIONS)
                        self.assertEqual(session.focused(), ("button", 0))

    def test_the_welcome_page_tabs_to_next_and_shift_tab_moves_nothing(self):
        """Row 4 (START_BUTTONS): no Back button, so Shift+Tab is the owner's named no-op."""
        w = self.wizard
        page = w.flow_pages(False)[0]
        self.assertEqual(page.buttons, w.START_BUTTONS)
        self.assertEqual(page.focus_for(w.FORWARD_ACTIONS), 0)
        self.assertEqual(page.focus_for(w.BACKWARD_ACTIONS), -1, "welcome has no Back button")
        for cursor in range(len(page.controls())):
            with self.subTest(cursor=cursor):
                session = self._session(0, cursor=cursor)
                session.jump_focus(w.BACKWARD_ACTIONS)
                self.assertEqual(session.cursor, cursor,
                                 "no Back means NOTHING moves — no fallback to the previous control")
                session.jump_focus(w.FORWARD_ACTIONS)
                self.assertEqual(session.focused(), ("button", 0), "Tab is [ Next > ]")

    def test_the_ready_page_tabs_to_install_and_shift_tab_moves_nothing(self):
        """Row 5 (FINAL_BUTTONS): the advancing action is INSTALL, and there is no Back to jump to.

        This is the consequence the owner accepted explicitly when choosing ruling A: on the ready
        screen Tab+Enter installs. `FORWARD_ACTIONS` carries `INSTALL` so the loop needs no page-kind
        special case — the button's own action is what makes it the target.
        """
        w = self.wizard
        index = self._index_of(w.READY)
        page = w.flow_pages(False)[index]
        self.assertEqual(page.buttons, w.FINAL_BUTTONS)
        self.assertEqual(page.buttons[0].action, w.INSTALL)
        self.assertEqual(page.focus_for(w.FORWARD_ACTIONS), 0)
        self.assertEqual(page.focus_for(w.BACKWARD_ACTIONS), -1)
        session = self._session(index, cursor=1)          # parked on [ Cancel ]
        self.assertEqual(session.focused(), ("button", 1))
        session.jump_focus(w.BACKWARD_ACTIONS)
        self.assertEqual(session.cursor, 1, "no Back on the last screen: nothing moves")
        session.jump_focus(w.FORWARD_ACTIONS)
        self.assertEqual(session.focused(), ("button", 0), "Tab lands on [ Install ], never on Cancel")

    def test_the_door_page_jumps_past_its_toggle_and_the_arrows_still_reach_it(self):
        """Row 2, the one page with a control above the buttons: Tab goes to [ Next > ], not to the toggle.

        R3's Tab used to stop on the toggle on the way; ruling A jumps past it, so this pins that the
        toggle is still reachable — Up from a button enters it (R3's own rule) and Left steps one control.
        """
        w = self.wizard
        index = self._index_of(w.DOOR)
        page = w.flow_pages(False)[index]
        self.assertEqual(page.head_count(), 1)
        self.assertEqual(page.controls()[0], ("toggle", 0))
        session = self._session(index)
        session.jump_focus(w.FORWARD_ACTIONS)
        self.assertEqual(session.focused(), ("button", 1), "Tab is [ Next > ]")
        session.jump_focus(w.BACKWARD_ACTIONS)
        self.assertEqual(session.focused(), ("button", 0), "Shift+Tab is [ < Back ]")
        session.move_field(-1)
        self.assertEqual(session.focused(), ("toggle", 0), "Up still enters the toggle")
        session.cursor = 0
        session.move_focus(1)
        self.assertEqual(session.focused(), ("button", 0), "Right still steps one control")
        self.assertFalse(session.advanced)
        session.cursor = 0
        self.assertEqual(self.wizard._activate(None, None, session), self.wizard.STAY,
                         "Enter on the toggle stays on the page")
        self.assertTrue(session.advanced, "and the toggle the jump passed still opens the tier")

    def test_a_page_with_no_advancing_button_is_a_no_op(self):
        """The ruling's `else` clause, row 6: forward = the advancing action IF PRESENT, else nothing."""
        w = self.wizard
        for buttons in ((w.Button("Cancel", w.CANCEL),), ()):
            with self.subTest(labels=[b.label for b in buttons]):
                page = w.Page(w.SECTION, "Nothing advances here", (), self._section(), buttons)
                self.assertEqual(page.focus_for(w.FORWARD_ACTIONS), -1)
                self.assertEqual(page.focus_for(w.BACKWARD_ACTIONS), -1)
                session = self._on(page)
                before = session.cursor
                session.jump_focus(w.FORWARD_ACTIONS)
                self.assertEqual(session.cursor, before, "Tab moves nothing when nothing advances")
                session.jump_focus(w.BACKWARD_ACTIONS)
                self.assertEqual(session.cursor, before, "and Shift+Tab moves nothing either")

    def test_the_jump_follows_the_action_not_the_position(self):
        """The implementation clause: an ACTION lookup over `page.buttons`, never index arithmetic.

        A button row in an order the shipped flow does not use: `[ Next > ]` first, `[ Install ]` second,
        `[ < Back ]` third. Tab must land on the FIRST advancing button wherever it sits, and Shift+Tab
        on Back even though Back is neither first nor last.
        """
        w = self.wizard
        fields = len(self._section().fields)
        page = w.Page(w.SECTION, "Reordered", (), self._section(),
                      (w.Button("Go on", w.NEXT), w.Button("Install it", w.INSTALL),
                       w.Button("Undo", w.BACK), w.Button("Stop", w.CANCEL)))
        self.assertEqual(page.focus_for(w.FORWARD_ACTIONS), fields, "field count + NEXT's index")
        self.assertEqual(page.focus_for(w.BACKWARD_ACTIONS), fields + 2)
        session = self._on(page)
        session.jump_focus(w.FORWARD_ACTIONS)
        self.assertEqual(session.focused(), ("button", 0))
        session.jump_focus(w.BACKWARD_ACTIONS)
        self.assertEqual(session.focused(), ("button", 2))

    def _loop(self, keys, index: int, advanced: bool = False, cursor: int = 0):
        """Run the REAL page loop on a fake screen: the scripted keys, then ERR ends it (W2-FIX6).

        Returns `(outcome, session, window)`. The loop's own dead-terminal exit is what makes this a unit
        test: after the keys run out it answers -1, `_ui` returns, and whatever the keys did to the flow is
        read off the session — no terminal, no timing, no polling.
        """
        w = self.wizard
        if w.curses is None:
            self.skipTest("curses is not importable on this interpreter")
        real = w.curses
        w.curses = _QuietCurses(real)
        self.addCleanup(setattr, w, "curses", real)
        session = self._session(index, advanced, cursor=cursor)
        window = _KeyedWindow(keys)
        return w._ui(window, session), session, window

    def test_the_page_loop_maps_the_two_keys_to_the_two_buttons(self):
        """The wiring ruling A lives on: key 9 and KEY_BTAB, through the loop, on every page it ships.

        The model pins above say what `jump_focus` does; these say the LOOP is what calls it — putting
        R3's wrapping walk back into `_ui` leaves the model intact and the screen wrong, and only a pin on
        the loop catches that. Each case starts with the focus on the page's LAST control, so a no-op reads
        as a control that did not move instead of as a coincidence at index zero.
        """
        w = self.wizard
        btab = w.curses.KEY_BTAB if w.curses else 0
        for advanced in (False, True):
            for index, page in enumerate(w.flow_pages(advanced)):
                start = len(page.controls()) - 1
                for key, target in ((9, page.focus_for(w.FORWARD_ACTIONS)),
                                    (btab, page.focus_for(w.BACKWARD_ACTIONS))):
                    with self.subTest(page=page.kind, index=index, advanced=advanced, key=key):
                        outcome, session, window = self._loop([key], index, advanced, cursor=start)
                        self.assertEqual(outcome, w.ABORT, "the ERR that ends the run is a cancel")
                        self.assertEqual(window.errs, 1, "and the loop leaves on the first one")
                        self.assertEqual(session.cursor, start if target < 0 else target,
                                         f"key {key} on the {page.kind} page must reach control {target}"
                                         ", or move nothing when the page has no such button")

    def test_the_loop_advances_on_tab_enter_and_retreats_on_shift_tab_enter(self):
        """The two sentences of the ruling, walked by the loop: Tab+Enter advances, Shift+Tab+Enter back.

        The third case is the owner's clarification, and it only reads as a no-op because the focus starts
        on `[ Cancel ]`: with R3's wrapping walk, Shift+Tab there lands on `[ Next > ]` and the Enter after
        it ADVANCES — so the page counter is the discriminator, not a coincidence.
        """
        w = self.wizard
        btab = w.curses.KEY_BTAB if w.curses else 0
        section = next(i for i, page in enumerate(w.flow_pages(False)) if page.kind == w.SECTION)
        _o, session, _win = self._loop([9, 10], section)
        self.assertEqual(session.page, section + 1, "Tab then Enter advances a section page")
        _o, session, _win = self._loop([btab, 10], section + 1)
        self.assertEqual(session.page, section, "Shift+Tab then Enter goes back")
        _o, session, _win = self._loop([btab, 10], 0, cursor=1)     # welcome, parked on [ Cancel ]
        self.assertEqual(session.page, 0,
                         "welcome has no Back, so Shift+Tab moved nothing and that Enter was [ Cancel ]")

    def test_the_loop_installs_on_tab_then_enter_at_the_ready_screen(self):
        """The consequence the owner accepted with ruling A, pinned on the loop: Tab+Enter installs.

        The two bytes that advance every other page end THIS run by letting the install proceed, because
        Tab reaches `[ Install ]` — not `[ Cancel ]`, and not the old two-press walk to either.
        """
        w = self.wizard
        # The page arrives with the focus on [ Install ] (cursor 0). R3's Tab would have wrapped it onto
        # [ Cancel ] from here, so this start position is the one that makes the pin a discriminator.
        outcome, session, _win = self._loop([9, 10], self._index_of(w.READY), cursor=0)
        self.assertEqual(session.focused(), ("button", 0), "Tab reached [ Install ]")
        self.assertEqual(outcome, w.DONE, "and Enter acted: the run ends as the install it approved")
        self.assertEqual(w.exit_code(outcome), w.EXIT_PROCEED, "which is exit 0 for install.sh")

    def test_the_loop_still_maps_the_arrows(self):
        """Ruling A moved two keys and no others: Left/Right/Up/Down answer exactly as R3 shipped them.

        Driven through `_ui`, not through the model, because the claim is about the key table.
        """
        w = self.wizard
        c = w.curses
        index = next(i for i, page in enumerate(w.flow_pages(False)) if page.kind == w.SECTION)
        page = w.flow_pages(False)[index]
        head = page.head_count()
        for key, expected in ((c.KEY_RIGHT, 1), (c.KEY_LEFT, 0), (c.KEY_DOWN, head - 1), (c.KEY_UP, 0)):
            with self.subTest(key=key):
                _o, session, _win = self._loop([key], index, cursor=0)
                self.assertEqual(session.cursor, expected, "the arrows keep R3's walk")
        _o, session, _win = self._loop([c.KEY_RIGHT] * 8, index, cursor=0)
        self.assertEqual(session.cursor, head + len(page.buttons) - 1,
                         "Right clamps at the last control; it does not wrap")
        _o, session, _win = self._loop([c.KEY_UP], index, cursor=head + 1)
        self.assertEqual(session.focused(), ("field", head - 1),
                         "and Up from a button still enters the last field")

    def test_the_hint_line_names_only_the_keys_this_page_answers(self):
        """The presentation clause: the hint is DERIVED from the same lookup, per page, and fits.

        A page with no Back must not promise one, and the ready screen must say `Install`, because that
        is what its Tab really reaches. The words come from the buttons' own labels (`Button.word()`), so
        renaming a button changes the hint instead of lying about it. Width is held to the same budget
        the note lines use: the dialog's interior minus the two-column indent `_dtxt` clips at.
        """
        w = self.wizard
        nav = "Arrows move   Enter activates   Tab→Next   Shift+Tab→Back   Esc quits"
        expected = {w.SECTION: nav, w.DOOR: nav, w.REVIEW: nav,
                    w.WELCOME: "Arrows move   Enter activates   Tab→Next   Esc quits",
                    w.READY: "Arrows move   Enter activates   Tab→Install   Esc quits"}
        for kind, line in expected.items():
            page = next(p for p in w.flow_pages(True) if p.kind == kind)
            with self.subTest(kind=kind):
                self.assertEqual(w.hint_line(page), line)
        self.assertNotIn("Shift+Tab", w.hint_line(next(p for p in w.flow_pages(True)
                                                      if p.kind == w.READY)),
                         "the last screen has no Back, so its hint must not offer one")
        renamed = w.Page(w.SECTION, "Derived", (), self._section(),
                         (w.Button("Undo", w.BACK), w.Button("Go on", w.NEXT)))
        self.assertEqual(w.hint_line(renamed),
                         "Arrows move   Enter activates   Tab→Go on   Shift+Tab→Undo   Esc quits",
                         "the words are the labels, taken from the buttons the jump actually finds")
        silent = w.Page(w.SECTION, "Silent", (), self._section(), (w.Button("Stop", w.CANCEL),))
        self.assertEqual(w.hint_line(silent), "Arrows move   Enter activates   Esc quits")
        budget = w.DIALOG_COLS - 4                       # col 2 + the two-cell margin `_dtxt` clips at
        for advanced in (False, True):
            for page in w.flow_pages(advanced):
                with self.subTest(page=page.kind, advanced=advanced):
                    self.assertLessEqual(len(w.hint_line(page)), budget,
                                         f"the hint would be cut off: {w.hint_line(page)!r}")
        self.assertLessEqual(len(nav), budget, "the longest derived line is the NAV one")

    def test_the_review_page_keeps_its_own_hint(self):
        """Ruling A changed the two Tab keys, not the review screen's words: its hint never named them."""
        w = self.wizard
        self.assertNotIn("Tab", w.REVIEW_HINT, "the line the review page paints is unchanged")
        self.assertIn("Next writes the batch", w.REVIEW_HINT)


class ThemeColourTest(unittest.TestCase):
    """W2/R5: the live preview reads theme JSON with stdlib json and degrades instead of raising."""

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()
        cls.themes = PROJECT_ROOT / "nhsd" / "themes"

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="nhsd-wizard-colours-"))
        self.addCleanup(shutil.rmtree, self.root, True)

    class _Alloc:
        """A stand-in for the pair allocator: it records what was asked and hands back attributes."""

        def __init__(self, answer=8):
            self.asked = []
            self.answer = answer

        def get(self, foreground, background):
            self.asked.append((foreground, background))
            return self.answer

    class _Distinct(_Alloc):
        """Answers every request with its OWN attribute-free number (W2-FIX4).

        One shared answer cannot tell a role's pair from any other role's, and `nhsd-night` paints its
        hint and its note from the same colours, so the note's mask is pinned by identity instead: a
        distinct number makes `paint.note` name the request it was built from, and anything ORed onto it
        (`| A_DIM`) stops being one of the answers at all.
        """

        def get(self, foreground, background):
            self.asked.append((foreground, background))
            return len(self.asked)      # 1..N — pair numbers, never an attribute bit

    # -- the file reading -------------------------------------------------------------------

    def test_a_valid_theme_file_is_read_as_json(self):
        document = self.wizard.theme_document("nhsd-night", (self.themes,))
        self.assertEqual(document["name"], "nhsd-night")
        self.assertEqual(document["colors"]["primary"], "#0178D4")

    def test_a_missing_or_malformed_file_degrades_to_nothing(self):
        for name in ("no-such-theme", "", None, "nhsd-night.json"):
            with self.subTest(name=name):
                self.assertEqual(self.wizard.theme_document(name, (self.themes,)), {})
        (self.root / "broken.json").write_text("{not json at all", encoding="utf-8")
        (self.root / "list.json").write_text("[1, 2]", encoding="utf-8")
        (self.root / "empty.json").write_text("", encoding="utf-8")
        for name in ("broken", "list", "empty"):
            self.assertEqual(self.wizard.theme_document(name, (self.root,)), {},
                             f"{name}.json must cost decoration only, never a traceback")
        self.assertEqual(self.wizard.theme_document("../etc/passwd", (self.root,)), {},
                         "a name is a filename stem, never a path")

    def test_the_last_directory_wins_like_discover_does(self):
        (self.root / "nhsd-night.json").write_text('{"colors": {"primary": "#ff0000"}}',
                                                   encoding="utf-8")
        document = self.wizard.theme_document("nhsd-night", (self.themes, self.root))
        self.assertEqual(document["colors"]["primary"], "#ff0000",
                         "a user theme shadows the built-in of the same name (theme.py's rule)")

    def test_only_the_roles_this_wizard_paints_survive(self):
        colours = self.wizard.theme_colours({"colors": {"primary": "#0178D4", "secondary": "#004578",
                                                        "nonsense": "#fff", "warning": "not-a-colour",
                                                        "accent": 12}})
        self.assertEqual(colours, {"primary": "#0178D4"})
        self.assertEqual(self.wizard.theme_colours({}), {})
        self.assertEqual(self.wizard.theme_colours({"colors": "nope"}), {})
        self.assertEqual(self.wizard.theme_ansi({"ansi": {"primary": "blue", "error": 7}}),
                         {"primary": "blue"})

    # -- the colour maths -------------------------------------------------------------------

    def test_hex_to_cube_is_deterministic_and_bounded(self):
        for value in ("#0178D4", "#ffa62b", "#F2F2F2", "#002B36", "abcdef", "#abc"):
            first = self.wizard.hex_to_cube(value)
            self.assertEqual(first, self.wizard.hex_to_cube(value), f"{value} moved between calls")
            self.assertIn(first, range(16, 232), f"{value} left the 6x6x6 cube")
        self.assertEqual(self.wizard.hex_to_cube("#000000"), self.wizard.CUBE_BLACK)
        self.assertEqual(self.wizard.hex_to_cube("#ffffff"), self.wizard.CUBE_WHITE)
        self.assertEqual(self.wizard.hex_to_cube("#FFF"), self.wizard.CUBE_WHITE,
                         "shorthand hex means the same colour")
        for junk in ("", "red", "#12", "#gggggg", None, 7):
            self.assertEqual(self.wizard.hex_to_cube(junk), -1, f"{junk!r} is not a hex colour")

    def test_hex_to_cube_lands_on_the_nearest_cube_level(self):
        # (v * 5 + 127) // 255 is round-half-up on 0..255. The boundaries are pinned by hand, and
        # they are the boundaries: a floor instead of a round still passes #ffffff and fails #808080.
        table = {
            "#000000": 16,          # (0, 0, 0)
            "#0d0d0d": 16,          # 13 -> level 0
            "#2a2a2a": 59,          # 42 -> level 1
            "#7f7f7f": 102,         # 127 -> level 2
            "#808080": 145,         # 128 -> level 3 (a floor would answer 102)
            "#b4b4b4": 188,         # 180 -> level 4
            "#ffffff": 231,         # 255 -> level 5
            "#0000ff": 21, "#00ff00": 46, "#ff0000": 196,
        }
        for value, index in table.items():
            with self.subTest(value=value):
                self.assertEqual(self.wizard.hex_to_cube(value), index)

    def test_hex_to_cube_is_the_nearest_of_the_256_cube_colours(self):
        """The claim R5 makes is "approximate the hex", so the answer must be the closest one.

        Brute force over the 216 cube colours, with the channels parsed here in the test rather than
        through the module, so the mapping is being measured and not merely restated.
        """
        cube = {16 + 36 * r + 6 * g + b: (r * 51, g * 51, b * 51)
                for r in range(6) for g in range(6) for b in range(6)}
        values = ["#0178D4", "#ffa62b", "#808080", "#F2F2F2", "#002B36", "#66D9EF", "#121212",
                  "#A32D4B", "#4EBF71", "#E3DCC9", "#F92672"]
        for path in sorted(self.themes.glob("*.json")):
            values += list(json.loads(path.read_text(encoding="utf-8"))["colors"].values())
        for value in values:
            with self.subTest(value=value):
                red = int(value[1:3], 16)
                green = int(value[3:5], 16)
                blue = int(value[5:7], 16)
                got = self.wizard.hex_to_cube(value)
                self.assertIn(got, cube, f"{value} mapped outside the cube")

                def distance(index):
                    other = cube[index]
                    return sum((a - b) ** 2 for a, b in zip((red, green, blue), other))

                best = min(distance(index) for index in cube)
                self.assertEqual(distance(got), best,
                                 f"{value} -> {got} is not the nearest cube colour")

    def test_every_shipped_theme_maps_without_asking_the_desktop(self):
        for path in sorted(self.themes.glob("*.json")):
            with self.subTest(theme=path.stem):
                document = json.loads(path.read_text(encoding="utf-8"))
                colours = self.wizard.theme_colours(document)
                self.assertTrue(colours, f"{path.name} ships no usable colours")
                for role in ("primary", "accent", "foreground", "background"):
                    self.assertIn(role, colours)
                    self.assertGreaterEqual(self.wizard.hex_to_cube(colours[role]), 16)

    def test_light_themes_get_ink_that_contrasts(self):
        white, black = self.wizard.CUBE_WHITE, self.wizard.CUBE_BLACK
        self.assertEqual(self.wizard.contrast_index("#0178D4"), white, "nhsd-night's blue bar")
        self.assertEqual(self.wizard.contrast_index("#F2F2F2"), black, "nhsd-day's light ground")
        self.assertEqual(self.wizard.contrast_index("#FDF6E3"), black, "solarized-light's ground")
        self.assertEqual(self.wizard.contrast_index("#121212"), white, "nhsd-night's ground")
        self.assertEqual(self.wizard.contrast_index("nope"), -1)

    def test_the_ansi_names_are_the_themes_own_downgrade(self):
        self.assertEqual(self.wizard.ansi_colour("blue"), self.wizard.curses.COLOR_BLUE)
        self.assertEqual(self.wizard.ansi_colour("RED"), self.wizard.curses.COLOR_RED)
        for other in ("default", "", "chartreuse", 5, None):
            self.assertEqual(self.wizard.ansi_colour(other), -1,
                             f"{other!r} means the terminal's own colour")

    # -- the paint, and its degradation -----------------------------------------------------

    def test_plain_capability_or_empty_theme_is_p2s_plain_look(self):
        alloc = self._Alloc()
        self.assertEqual(self.wizard.build_paint(self.wizard.Capability(), alloc, {}),
                         self.wizard.PLAIN)
        self.assertEqual(self.wizard.build_paint(self.wizard.Capability("cube", 64, True),
                                                 alloc, {}), self.wizard.PLAIN)
        self.assertEqual(alloc.asked, [], "nothing is asked for when there is no colour to map")
        self.assertEqual(self.wizard.PLAIN.focus, self.wizard.curses.A_REVERSE,
                         "the plain focus is still reverse video, as P2 drew it")

    def test_a_256_colour_terminal_gets_the_cube_and_the_contrast_ink(self):
        alloc = self._Alloc()
        document = self.wizard.theme_document("nhsd-night", (self.themes,))
        paint = self.wizard.build_paint(self.wizard.Capability("cube", 64, True), alloc, document)
        primary = self.wizard.hex_to_cube("#0178D4")
        self.assertIn((self.wizard.contrast_index("#0178D4"), primary), alloc.asked,
                      "the title bar is the theme's primary with ink chosen by contrast")
        self.assertNotEqual(paint.title, self.wizard.PLAIN.title)
        self.assertNotEqual(paint.focus, self.wizard.PLAIN.focus)
        self.assertLessEqual(len(alloc.asked), self.wizard.MAX_PAIRS,
                             "pairs are capped: a theme change must not leak one per repaint")

    def test_a_light_theme_is_painted_with_dark_ink_on_its_ground(self):
        alloc = self._Alloc()
        document = self.wizard.theme_document("nhsd-day", (self.themes,))
        colours = self.wizard.theme_colours(document)
        self.wizard.build_paint(self.wizard.Capability("cube", 64, True), alloc, document)
        ink, ground = self.wizard.hex_to_cube(colours["foreground"]), (
            self.wizard.hex_to_cube(colours["surface"]))
        self.assertIn((ink, ground), alloc.asked,
                      "nhsd-day's body text is its own dark ink on its light surface")
        self.assertLess(ink, ground, "the ink is the darker of the two — never white on white")
        self.assertIn((self.wizard.CUBE_WHITE, self.wizard.hex_to_cube(colours["primary"])),
                      alloc.asked, "and its blue title bar takes white ink, not the dark foreground")

    def test_an_8_colour_terminal_uses_the_themes_own_ansi_map(self):
        alloc = self._Alloc()
        document = self.wizard.theme_document("monokai", (self.themes,))
        self.wizard.build_paint(self.wizard.Capability("ansi", 64, True), alloc, document)
        self.assertIn((self.wizard.curses.COLOR_CYAN, -1), alloc.asked,
                      "monokai's ansi map says primary=cyan on the terminal's own background")
        self.assertNotIn((self.wizard.hex_to_cube("#66D9EF"), -1), alloc.asked,
                         "no hex is mapped to the cube when the terminal has 8 colours")

    def test_the_coloured_note_carries_no_dim_and_no_bold(self):
        """W2-FIX4 (owner ruling, 2026-12-27): the note line is full-strength warning, normal weight.

        W2 shipped `note = pair("warning", "surface", dim=True)`. `A_DIM` halves the colour's brightness,
        and on the owner's terminal the note was effectively invisible. The pin is on the ATTRIBUTE, not
        the text: the note's mask must be the allocated warning-on-surface pair with NOTHING added to it,
        so no later chunk can re-dim or embolden the line quietly. The plain fallback keeps its dim —
        that is the honest no-colour downgrade (`PLAIN.note`) — which is why both tiers asked for here
        are colour tiers.
        """
        w = self.wizard
        document = w.theme_document("nhsd-night", (self.themes,))
        tiers = (("cube", (w.hex_to_cube(document["colors"]["warning"]),
                           w.hex_to_cube(document["colors"]["surface"]))),
                 ("ansi", (w.ansi_colour(document["ansi"]["warning"]),
                           w.ansi_colour(document["ansi"]["surface"]))))
        for mode, couple in tiers:
            with self.subTest(mode=mode):
                alloc = self._Distinct()
                paint = w.build_paint(w.Capability(mode, 64, True), alloc, document)
                answers = [index for index, asked in enumerate(alloc.asked, 1) if asked == couple]
                self.assertTrue(answers, f"a {mode} terminal was never asked for warning-on-surface")
                self.assertIn(paint.note, answers,
                              f"the {mode} note is not the attribute of the warning-on-surface pair")
                self.assertEqual(paint.note & w.curses.A_DIM, 0, "W2-FIX4: the note is never dimmed")
                self.assertEqual(paint.note & w.curses.A_BOLD, 0, "W2-FIX4: the note is normal weight")

    def test_a_terminal_that_refuses_pairs_keeps_the_plain_look(self):
        alloc = self._Alloc(answer=None)
        document = self.wizard.theme_document("nhsd-night", (self.themes,))
        self.assertEqual(self.wizard.build_paint(self.wizard.Capability("cube", 64, True),
                                                 alloc, document), self.wizard.PLAIN)

    def test_default_colours_unavailable_refuses_the_pairs_that_need_them(self):
        alloc = self._Alloc()
        document = self.wizard.theme_document("nhsd-night", (self.themes,))
        self.wizard.build_paint(self.wizard.Capability("ansi", 64, False), alloc, document)
        self.assertEqual(alloc.asked, [],
                         "an ansi pair that wants the terminal's own colour cannot be made without "
                         "use_default_colors(), so the plain look stays")


class DialogInteriorFillTest(unittest.TestCase):
    """W2-FIX2: `_frame` fills the dialog's interior with the body attribute before it draws on it.

    **Why this mechanism.** The defect is that a rectangle of cells is never painted, so the honest pin
    is on WHICH CELLS receive `paint.body`, in what order, and with what guarantee about the corner
    cell. A recording stand-in for the curses window answers that exactly and deterministically: it
    captures every `addnstr`/`addch` with its row, column, text and attribute, in call order. A pty
    cannot show a rectangle — it shows escape sequences — so the wire-level proof of the same claim
    lives in `WizardPtySmokeTest.test_the_dialog_interior_is_painted_on_the_wire`, which measures the
    real curses output for whole interior rows of BLANK cells carrying the body attribute (measured,
    40x100 xterm-256color, the welcome page: 11 runs of exactly 74 with the fill, 0 without it).
    """

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()

    class _Window:
        """A curses window that records every write: (kind, row, col, text-or-char, mask)."""

        def __init__(self, rows: int, cols: int):
            self.size = (rows, cols)
            self.writes: list = []

        def getmaxyx(self):
            return self.size

        def addnstr(self, row, col, text, limit, mask=0):
            self.writes.append(("str", row, col, text[:limit], mask))

        def addch(self, row, col, char, mask=0):
            self.writes.append(("ch", row, col, char, mask))

        def bkgdset(self, mask):
            self.writes.append(("bkgd", None, None, None, mask))

        def erase(self):
            self.writes.append(("erase", None, None, None, None))

    def setUp(self):
        # Ten distinct attributes, so "which role painted this cell" is never ambiguous in the record.
        w = self.wizard
        self.paint = w.Paint(screen=1, body=2, heading=3, title=4, border=5, focus=6, button=7,
                             hint=8, note=9, error=10)

    @staticmethod
    def _is_fill(write, mask):
        """Is this recorded write a run of spaces painted with `mask`?"""
        return write[0] == "str" and write[4] == mask and bool(write[3]) and set(write[3]) == {" "}

    def _blanks(self, window, mask):
        """The recorded writes that paint a run of spaces with `mask` — the fills, and only those."""
        return [write for write in window.writes if self._is_fill(write, mask)]

    def test_the_fill_covers_every_interior_row_and_column(self):
        box = self.wizard.dialog_box(40, 100)
        top, left, height, width = box
        window = self._Window(40, 100)
        self.wizard._frame(window, box, self.paint, "step 1/7")
        fills = self._blanks(window, self.paint.body)
        self.assertEqual([write[1] for write in fills], list(range(top + 1, top + height - 1)),
                         "the interior fill must cover rows top+1 .. top+height-2, one per row")
        for _, row, col, text, _mask in fills:
            self.assertEqual((col, len(text)), (left + 1, width - 2),
                             f"row {row} is not filled across columns left+1 .. left+width-2")

    def test_the_fill_covers_the_smallest_terminal_the_floor_promises(self):
        """60x20 is the floor R2 promises a usable box at: the fill must reach its interior too."""
        box = self.wizard.dialog_box(20, 60)
        top, left, height, width = box
        window = self._Window(20, 60)
        self.wizard._frame(window, box, self.paint)
        fills = self._blanks(window, self.paint.body)
        self.assertEqual([write[1] for write in fills], list(range(top + 1, top + height - 1)))
        for _, row, col, text, _mask in fills:
            self.assertEqual((col, len(text)), (left + 1, width - 2))

    def test_the_fill_lands_before_the_border_the_title_and_the_content(self):
        box = self.wizard.dialog_box(40, 100)
        window = self._Window(40, 100)
        self.wizard._frame(window, box, self.paint, "step 1/7")
        fills = [index for index, write in enumerate(window.writes)
                 if self._is_fill(write, self.paint.body)]
        self.assertTrue(fills, "the interior was never filled, so there is no order to check")
        last_fill = max(fills)
        first_border = min(index for index, write in enumerate(window.writes) if write[0] == "ch")
        first_title = min(index for index, write in enumerate(window.writes)
                          if write[0] == "str" and write[4] == self.paint.title)
        first_text = min(index for index, write in enumerate(window.writes)
                         if write[0] == "str" and write[3] and set(write[3]) != {" "})
        self.assertLess(last_fill, first_border, "the border must paint on top of the fill")
        self.assertLess(last_fill, first_title, "the title bar must paint on top of the fill")
        self.assertLess(last_fill, first_text, "the text must paint on top of the fill")

    def test_a_box_that_overruns_the_screen_never_writes_the_bottom_right_cell(self):
        """The cannot-die rule rides on the fill: `_text` clips, and a write there would raise."""
        window = self._Window(5, 20)
        self.wizard._frame(window, (0, 0, 24, 76), self.paint, "step 1/7")
        rows, cols = window.size
        for kind, row, col, text, _mask in window.writes:
            if kind == "ch":
                self.assertNotEqual((row, col), (rows - 1, cols - 1),
                                    "a single-cell write landed on the cell curses refuses to draw")
            elif kind == "str" and row == rows - 1:
                self.assertLess(col + len(text), cols,
                                f"the fill at row {row} reaches the corner cell ({col}+{len(text)})")

    def test_the_plain_look_fills_with_no_attribute_and_cannot_change_colour(self):
        """No colour = no difference: in the plain look the fill writes 0 over what `erase()` left."""
        box = self.wizard.dialog_box(40, 100)
        top, left, height, width = box
        window = self._Window(40, 100)
        self.wizard._frame(window, box, self.wizard.PLAIN, "step 1/7")
        self.assertEqual(self.wizard.PLAIN.body, 0,
                         "the plain body attribute IS the erased screen, so the fill is invisible")
        fills = self._blanks(window, self.wizard.PLAIN.body)
        self.assertEqual([write[1] for write in fills], list(range(top + 1, top + height - 1)),
                         "the plain look still fills its interior — with nothing")
        colour = self.wizard.curses.A_COLOR if self.wizard.curses else 0
        for kind, _row, _col, _text, mask in window.writes:
            if kind in ("str", "ch"):
                self.assertEqual(mask & colour, 0,
                                 f"a plain write carries a colour pair: {kind} {mask}")

    def test_every_screen_painter_draws_through_the_frame_that_fills(self):
        """The W2-FIX2 sweep, pinned: no painter may draw a box the interior fill does not reach.

        Measured on this tree, the eight painters are the five pages, the dedicated screen (warnings
        and every confirm), the editor overlay and the chooser overlay; each one calls `_frame`, and
        the only direct window writes anywhere in the file are `_text` and `_put` (plus `_frame`'s own
        `bkgdset`/`erase`). A ninth painter that drew its own border by hand would fail here rather
        than ship an unpainted interior.
        """
        import ast

        tree = ast.parse(WIZARD.read_text(encoding="utf-8"), filename=str(WIZARD))
        calls = {}
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            names = set()
            for inner in ast.walk(node):
                if isinstance(inner, ast.Call):
                    func = inner.func
                    names.add(func.attr if isinstance(func, ast.Attribute) else
                              (func.id if isinstance(func, ast.Name) else ""))
            calls[node.name] = names
        for painter in ("_page_section", "_page_door", "_page_welcome", "_page_review",
                        "_page_ready", "_title_box", "_edit_text", "_choose"):
            self.assertIn(painter, calls, f"{painter} is gone from the painter list")
            self.assertIn("_frame", calls[painter],
                          f"{painter} paints a screen without _frame, so its interior stays unpainted")
        for name, names in calls.items():
            if name in ("_text", "_put", "_frame"):
                continue
            self.assertFalse(names & {"addnstr", "addch", "addwstr", "addstr", "insstr"},
                             f"{name} writes the window directly, past the cannot-die helpers")


class EditorCaretTest(unittest.TestCase):
    """W2-FIX3: the editor's cursor stands on the cell the painted value line gives the character.

    **The defect.** `_edit_text` draws the value line as `EDIT_PROMPT` followed by the visible slice,
    so `buffer[window]` occupies box column `EDIT_TEXT_COL` — but the cursor move counted from the
    LINE's own column (`box[1] + 2`) and never added the prompt's width. Every text field on every
    page sat two cells left of the character it pointed at: at the end of "ollama" the caret landed on
    the "m", which is the owner's own measurement.

    **Why this mechanism.** Both halves of the claim are already on the record of a curses window: the
    line's row, column and text come from `addnstr`, the cursor's cell from `move`. So a recording
    stand-in answers the pin exactly and deterministically, and the expected column is read OFF THE
    PAINTED LINE — the drawn slice is located inside the buffer, which recovers the scroll window
    without trusting the module's arithmetic. A "fix" that shifted the drawing and the cursor together
    by the same wrong amount could not pass here. The same claim on a real terminal is
    `WizardPtySmokeTest.test_the_editor_caret_reaches_the_wire_on_the_cell_the_line_draws`.

    The overlay's own behaviour is re-driven on every case (Enter commits, Esc abandons) so a geometry
    change could not quietly cost a key, a type-to-replace, or an exit.
    """

    #: 62 distinct characters: every slice of this buffer is unique, so the window is recoverable.
    ALPHA = string.ascii_letters + string.digits

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()
        if cls.wizard.curses is None:
            raise unittest.SkipTest("curses is not importable on this interpreter")

    class _QuietCurses:
        """The real `curses` module with the two calls that need a live screen made harmless.

        `echo`/`noecho` are the only ones the editor makes that refuse to run outside `initscr()`.
        Every constant the key handling compares against stays the real module's, so the bytes this
        test drives are the bytes a terminal sends.
        """

        def __init__(self, module):
            self.module = module

        def __getattr__(self, name):
            return getattr(self.module, name)

        def echo(self):
            pass

        def noecho(self):
            pass

    class _Window:
        """A curses window that records writes AND cursor moves, and answers `getch` from a script."""

        def __init__(self, rows: int, cols: int, keys=()):
            self.size = (rows, cols)
            self.keys = list(keys)
            self.writes: list = []
            self.moves: list = []

        def getmaxyx(self):
            return self.size

        def addnstr(self, row, col, text, limit, mask=0):
            self.writes.append((row, col, text[:limit], mask))

        def addch(self, row, col, char, mask=0):
            self.writes.append((row, col, char, mask))

        def bkgdset(self, mask):
            pass

        def erase(self):
            pass

        def move(self, row, col):
            self.moves.append((row, col))

        def refresh(self):
            pass

        def getch(self):
            if not self.keys:
                raise AssertionError("the editor asked for a key the test never sent")
            return self.keys.pop(0)

    def setUp(self):
        w = self.wizard
        self.paint = w.Paint(screen=1, body=2, heading=3, title=4, border=5, focus=6, button=7,
                             hint=8, note=9, error=10)
        self.field = next(f for f in w.offered_fields() if f.key == "workspace.ws1_bg")
        real = w.curses
        w.curses = self._QuietCurses(real)
        self.addCleanup(setattr, w, "curses", real)

    def _states(self, current: str, keys) -> list:
        """The `(caret, buffer)` of every repaint, from the editor's documented keys.

        Prefill puts the caret at the end; Home/End jump; Left/Right step; the first typed character
        replaces the value (the "80100" lesson) and lands after it; a cursor or backspace key cancels
        the replacement; Enter commits and Esc abandons, and neither paints another line. This is the
        test's own model, so the pin has an expectation independent of the code under test.
        """
        c = self.wizard.curses
        buffer, caret, replace = list(current), len(current), True
        seen = [(caret, "".join(buffer))]
        for key in keys:
            if key in (10, 13, c.KEY_ENTER, 27):
                break
            if key in (c.KEY_BACKSPACE, 127, 8):
                replace = False
                if caret:
                    caret -= 1
                    del buffer[caret]
            elif key == c.KEY_DC:
                replace = False
                if caret < len(buffer):
                    del buffer[caret]
            elif key == c.KEY_LEFT:
                replace = False
                caret = max(0, caret - 1)
            elif key == c.KEY_RIGHT:
                replace = False
                caret = min(len(buffer), caret + 1)
            elif key == c.KEY_HOME:
                replace = False
                caret = 0
            elif key == c.KEY_END:
                replace = False
                caret = len(buffer)
            elif 32 <= key < 127:
                if replace:
                    buffer, caret, replace = [chr(key)], 1, False
                else:
                    buffer.insert(caret, chr(key))
                    caret += 1
            seen.append((caret, "".join(buffer)))
        return seen

    def _drive(self, current: str, keys=(), rows: int = 40, cols: int = 100) -> tuple:
        """Run the real `_edit_text` on a recording window; Enter closes it, so it is appended here.

        Returns `(box, frames, states, result)`, one frame `(row, line_col, text, move)` per repaint.
        The value line is found by its prompt — it is the only line the overlay draws that starts
        with it — so a change of row or column is a failure here, not a missed record.
        """
        w = self.wizard
        box = w.dialog_box(rows, cols)
        window = self._Window(rows, cols, list(keys) + [10])
        result = w._edit_text(window, self.paint, self.field, current)
        lines = [write[:3] for write in window.writes
                 if isinstance(write[2], str) and write[2].startswith(w.EDIT_PROMPT)]
        states = self._states(str(current), list(keys))
        self.assertEqual(len(lines), len(states),
                         f"the editor painted {len(lines)} value lines for {len(states)} repaints")
        self.assertEqual(len(window.moves), len(states),
                         f"the editor moved the cursor {len(window.moves)} times for "
                         f"{len(states)} repaints")
        frames = [line + (move,) for line, move in zip(lines, window.moves)]
        return box, frames, states, result

    def _slice(self, frame, buffer: str) -> tuple:
        """`(window, visible)` of a repaint, recovered by locating the drawn text in the buffer."""
        visible = frame[2][len(self.wizard.EDIT_PROMPT):]
        self.assertIn(visible, buffer, "the painted value line is not a slice of the buffer")
        return (buffer.index(visible) if visible else 0), visible

    def _column(self, frame, caret: int, buffer: str) -> int:
        """The column the painted line gives `buffer[caret]`: prompt offset + text start + offset."""
        window, visible = self._slice(frame, buffer)
        self.assertLessEqual(caret - window, len(visible),
                             f"the caret (index {caret}) is not inside the drawn slice "
                             f"(window {window}, {len(visible)} characters)")
        return frame[1] + len(self.wizard.EDIT_PROMPT) + (caret - window)

    def _assert_on_the_drawn_line(self, frames, states):
        """Every repaint: the recorded `move` is the cell the recorded line draws for the caret."""
        for (caret, buffer), frame in zip(states, frames):
            with self.subTest(caret=caret, buffer=buffer):
                self.assertEqual(frame[3], (frame[0], self._column(frame, caret, buffer)),
                                 "the cursor must stand on the cell the painted line gives the "
                                 "character the caret points at")

    def test_the_caret_lands_on_the_character_the_line_draws(self):
        """Home, then Right across every cell of the owner's word: eight repaints, eight agreements."""
        c = self.wizard.curses
        _box, frames, states, _result = self._drive("ollama", [c.KEY_HOME] + [c.KEY_RIGHT] * 6)
        self.assertEqual([caret for caret, _buffer in states], [6, 0, 1, 2, 3, 4, 5, 6],
                         "the prefill starts at the end and Home/Right step through the word")
        self._assert_on_the_drawn_line(frames, states)

    def test_the_end_of_word_caret_sits_one_past_the_last_character(self):
        """The owner's measurement as a number: on 40x100 the caret at the end of "ollama" is column 22."""
        w = self.wizard
        box, frames, states, _result = self._drive("ollama")
        (caret, buffer), frame = states[-1], frames[-1]
        self.assertEqual((caret, buffer), (6, "ollama"), "the prefill puts the caret at the end")
        row, line_col, text, move = frame
        self.assertEqual(row, box[0] + w.HEADING_ROW + 4, "the cursor is moved onto the value line")
        first = box[1] + w.EDIT_TEXT_COL                 # the column the "o" is drawn at: 12 + 4
        self.assertEqual(line_col + len(w.EDIT_PROMPT), first, "the line draws its text at EDIT_TEXT_COL")
        self.assertEqual(move[1], first + 6, "one cell past the last character, not two cells short")
        self.assertEqual(move[1], 22, "measured on the shipped geometry: box column 4 of a 76-wide box")
        self.assertNotEqual(move[1], first + 4, "the 'm' cell is where the shipped caret landed")
        self.assertGreater(move[1], line_col + len(text) - 1,
                           "the caret is past every character the line drew")

    def test_the_caret_never_lands_on_the_prompt(self):
        """The bug's worst cell: at index 0 the shipped cursor sat on the '>' of its own prompt."""
        c = self.wizard.curses
        box, frames, states, _result = self._drive("ollama", [c.KEY_HOME])
        (caret, _buffer), frame = states[-1], frames[-1]
        self.assertEqual(caret, 0)
        line_col, move = frame[1], frame[3]
        prompt = self.wizard.EDIT_PROMPT
        self.assertEqual(move[1], line_col + len(prompt), "the caret sits on the first value cell")
        for offset, char in enumerate(prompt):
            self.assertNotEqual(move[1], line_col + offset,
                                f"the cursor is parked on the prompt's {char!r}")
        self.assertEqual(move[1], box[1] + self.wizard.EDIT_TEXT_COL)

    def test_a_long_value_scrolls_and_the_caret_holds_its_cell(self):
        """Past the scroll boundary: the window slides under the caret instead of losing it."""
        c = self.wizard.curses
        box, frames, states, _result = self._drive(self.ALPHA, [c.KEY_LEFT] * 20, rows=20, cols=60)
        self._assert_on_the_drawn_line(frames, states)
        sliding = [(state, frame) for state, frame in zip(states, frames)
                   if self._slice(frame, state[1])[0]]
        self.assertTrue(sliding, "the scroll window never moved, so this case would prove nothing")
        self.assertEqual(len({frame[2] for _state, frame in sliding}), len(sliding),
                         "each step must slide exactly one character off the left of the line")
        self.assertEqual({frame[3][1] for _state, frame in sliding}, {sliding[0][1][3][1]},
                         "while the window slides, the caret must hold one column")
        clamp = box[1] + box[3] - 2
        self.assertLess(sliding[0][1][3][1], clamp, "the clamp ate the end-of-word caret")

    def test_the_slice_the_caret_and_the_clamp_share_one_geometry(self):
        """`room` is derived, not counted: the slice stops short of the cursor's clamp by one cell."""
        w = self.wizard
        c = w.curses
        box, frames, states, _result = self._drive(self.ALPHA, [c.KEY_LEFT] * 3, rows=20, cols=60)
        clamp = box[1] + box[3] - 2
        text_col = box[1] + w.EDIT_TEXT_COL
        for (caret, _buffer), frame in zip(states, frames):
            with self.subTest(caret=caret):
                self.assertLess(frame[3][1], clamp, "the cursor was clamped, so it is not on its cell")
                self.assertLessEqual(frame[1] + len(frame[2]), clamp,
                                     "the drawn slice reaches the column the cursor is clamped to")
        widest = max(len(frame[2]) - len(w.EDIT_PROMPT) for frame in frames)
        self.assertEqual(widest, clamp - text_col - 1,
                         "the widest slice must leave exactly one clear column for the caret")
        self.assertEqual(max(frame[3][1] for frame in frames), clamp - 2,
                         "the caret's furthest cell is inside the interior, never on the border")

    def test_the_keys_and_both_exits_survive_the_geometry(self):
        """Type-to-replace, backspace, Enter and Esc, unchanged — and the caret follows each one."""
        c = self.wizard.curses
        _box, frames, states, result = self._drive("80100", [ord("3"), ord("0"), c.KEY_BACKSPACE,
                                                             ord("5")])
        self.assertEqual([buffer for _caret, buffer in states], ["80100", "3", "30", "3", "35"],
                         "the first key still replaces the prefilled value (the 80100 lesson)")
        self.assertEqual([caret for caret, _buffer in states], [5, 1, 2, 1, 2])
        self.assertEqual(result, (True, "35"), "Enter still commits the buffer as the keys left it")
        self._assert_on_the_drawn_line(frames, states)
        _box, frames, states, cancelled = self._drive("80100", [ord("3"), 27])
        self.assertEqual(cancelled, (False, "80100"), "Esc still abandons with the original value")
        self._assert_on_the_drawn_line(frames, states)


class DeadTerminalTest(unittest.TestCase):
    """W2-FIX6 — the owner's incident: a wizard whose terminal had died spun at 100% CPU for 7.5 hours.

    **The mechanism, measured.** `getch()` on a pty whose master has closed answers `curses.ERR` (-1)
    IMMEDIATELY, and forever. All four input loops treated an unrecognised key as "paint again and keep
    waiting", so every pass repainted and read another -1: a loop no user can see and no terminal can
    stop. The fix is one clause per loop — -1 means the terminal is gone, leave at once — and each loop
    leaves the way its own contract says it may:

    * the page loop returns `ABORT`, so `main()` runs the cancel ledger exactly as a user cancel does;
    * the editor and the chooser return their cancel result, keeping the value the run already had;
    * the confirm returns the negative EVEN when its default is yes — a terminal that is not there must
      never confirm a write.

    **The two further dead-terminal paths the audit found, both contained here.** Measured on a real pty:
    `refresh`, `addstr`, `keypad`, `curs_set`, `echo` and `noecho` all still answer OK on a lost terminal,
    so there is NO repaint loop to fix; but `cbreak`/`nocbreak` raise `curses.error: nocbreak() returned
    ERR`, and Python's `curses.wrapper` calls `nocbreak()` in a bare `finally` — an exception raised
    THERE replaces the value the loop had just returned, which would have turned the cancel into
    `wizard skipped (terminal unavailable: …)` with exit 0 and no cleanup. `_session_body` records the
    loop's answer so `main()` can honour it. And `print()` on the dead stdout raises
    `OSError: [Errno 5] Input/output error`, which would have turned the one honest line into a
    traceback; `main()`'s report block is contained for it.

    **Why a fake window.** These are exits of a loop, not a screen, so `_KeyedWindow` answers them exactly,
    deterministically, in milliseconds: it hands out the scripted keys and then ERR forever, and REFUSES to
    be asked `ASK_LIMIT` times — a regression that spins fails the pin instead of hanging the suite. The
    real-terminal half of the same claim is
    `WizardPtySmokeTest.test_a_lost_terminal_ends_the_run_instead_of_spinning`.
    """

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()
        if cls.wizard.curses is None:
            raise unittest.SkipTest("curses is not importable on this interpreter")

    class _WindowThatDiesPainting:
        """The audit's other shape: a `refresh()` that raises. The loop must NOT retry it.

        `_text`/`_put` already swallow a curses error (a write must never brick a page), so `refresh` is
        the only call in the paint that can still raise — and on a real lost terminal it does not: this
        class exists to pin that when something DOES make it raise, the loop propagates once instead of
        painting again forever.
        """

        def __init__(self, error):
            self.error = error
            self.refreshes = 0

        def getmaxyx(self):
            return (40, 100)

        def addnstr(self, *args):
            pass

        def addch(self, *args, **kwargs):
            pass

        def bkgdset(self, mask):
            pass

        def erase(self):
            pass

        def move(self, row, col):
            pass

        def refresh(self):
            self.refreshes += 1
            raise self.error("refresh() returned ERR")

        def keypad(self, value):
            pass

        def getch(self):
            raise AssertionError("a loop that dies painting must not ask for a key at all")

    class _Stream:
        """stdin/stdout as a tty — and, when `dead`, as a tty whose writes answer EIO."""

        def __init__(self, dead: bool = False):
            self.dead = dead
            self.text: list = []

        def isatty(self):
            return True

        def fileno(self):
            raise OSError(9, "bad file descriptor")

        def write(self, text):
            if self.dead:
                raise OSError(5, "Input/output error")
            self.text.append(text)
            return len(text)

        def flush(self):
            if self.dead:
                raise OSError(5, "Input/output error")

        def readline(self):
            return ""

    def setUp(self):
        w = self.wizard
        self.real = w.curses
        w.curses = _QuietCurses(self.real)
        self.addCleanup(setattr, w, "curses", self.real)
        self.paint = w.Paint()

    def _session(self, **kw):
        w = self.wizard
        return w.Session(values=w.default_values(), themes=(),
                         target=Path("/tmp/nhsd-dead-terminal/presets.json"),
                         capability=w.Capability(), allocator=w._Pairs(0), **kw)

    def _run_main(self, wrapper, target=None, dead_stdout=False):
        """`main()` on a terminal that is gone: tty streams, a known size, and a fake wrapper.

        Only the terminal is faked. The skip decision, the session, the ledger, the notice and the exit
        code are `main()`'s own, which is what the two pins below are about.
        """
        w = self.wizard
        real_path, real_size, real_term = w.presets_path, w.terminal_size, os.environ.get("TERM")
        stream = self._Stream(dead=dead_stdout)
        real_in, real_out = sys.stdin, sys.stdout
        if target is not None:
            w.presets_path = lambda *args, **kwargs: target
        w.terminal_size = lambda: (40, 100)
        os.environ["TERM"] = "xterm-256color"
        sys.stdin = stream
        sys.stdout = stream
        w.curses.wrapper = wrapper
        self.addCleanup(setattr, sys, "stdin", real_in)
        self.addCleanup(setattr, sys, "stdout", real_out)
        self.addCleanup(setattr, w, "presets_path", real_path)
        self.addCleanup(setattr, w, "terminal_size", real_size)
        self.addCleanup(setattr, w.curses, "wrapper", self.real.wrapper)
        self.addCleanup(os.environ.__setitem__, "TERM", real_term)
        code = w.main([])
        return code, "".join(stream.text)

    # -- the four loops ------------------------------------------------------------------------

    def test_the_page_loop_leaves_as_a_cancel_on_the_first_err(self):
        w = self.wizard
        session = self._session()
        window = _KeyedWindow()
        self.assertEqual(w._ui(window, session), w.ABORT,
                         "a lost terminal is a cancel: the ledger and exit 10 follow (W2/R1)")
        self.assertEqual(window.errs, 1, "the loop leaves on the FIRST ERR — it does not ask again")

    def test_the_editor_leaves_as_a_cancel_on_the_first_err(self):
        w = self.wizard
        field = next(f for f in w.offered_fields() if f.key == "workspace.ws1_bg")
        window = _KeyedWindow()
        self.assertEqual(w._edit_text(window, self.paint, field, "keep-me"), (False, "keep-me"),
                         "the edit is abandoned and the value the page had stands")
        self.assertEqual(window.errs, 1)

    def test_the_chooser_leaves_as_a_cancel_on_the_first_err(self):
        w = self.wizard
        window = _KeyedWindow()
        self.assertEqual(w._choose(window, self.paint, self._session(), "THEME", ("a", "b"), "b"),
                         (False, "b"), "the choice is cancelled and the current theme stands")
        self.assertEqual(window.errs, 1)

    def test_the_confirm_answers_no_on_the_first_err(self):
        """The owner's clause: a dead terminal must never confirm a write, even where yes is default."""
        w = self.wizard
        for default in (True, False):
            with self.subTest(default_yes=default):
                window = _KeyedWindow()
                self.assertFalse(w._confirm(window, self.paint, "WRITE THE BATCH", ["x"],
                                            "write it", "quit without writing", default_yes=default),
                                 "the answer to a terminal that is gone is the negative one")
                self.assertEqual(window.errs, 1)

    def test_a_cancel_confirm_on_a_dead_terminal_aborts_the_run(self):
        """The route that matters: Esc on a dead terminal must not leave the page loop waiting."""
        w = self.wizard
        session = self._session()
        window = _KeyedWindow()
        self.assertEqual(w._abandon(window, self.paint, session), False,
                         "the quit confirm cannot be answered, so the run does not quit by accident")
        self.assertEqual(w._ui(window, session), w.ABORT, "and the page loop leaves on its own ERR")

    # -- the exits the audit found -------------------------------------------------------------

    def test_the_body_records_the_answer_the_loop_gave(self):
        w = self.wizard
        session = self._session()
        self.assertEqual(w._session_body(_KeyedWindow(), session), w.ABORT)
        self.assertEqual(session.outcome, w.ABORT,
                         "the answer is stashed, because wrapper's teardown can eat the return value")

    def test_a_teardown_that_dies_still_takes_the_cancel_route(self):
        """`curses.wrapper`'s finally raises on a lost terminal; the run must still cancel, not skip."""
        w = self.wizard
        root = Path(tempfile.mkdtemp(prefix="nhsd-wizard-dead-"))
        self.addCleanup(shutil.rmtree, root, True)
        target = root / "state" / "nhsd" / "presets.json"
        w.write_batch(target, [{"key": "shell.workspaces", "value": 3}])

        def dying_wrapper(func, *args):
            session = args[0]
            func(_KeyedWindow(), session)   # the real body: the loop answers ABORT
            session.written = True              # the batch landed earlier in this very run
            raise self.real.error("nocbreak() returned ERR")   # measured teardown failure

        code, printed = self._run_main(dying_wrapper, target=target)
        self.assertEqual(code, 10, "a dead terminal leaves the cancel code, not the skip code: " + printed)
        self.assertIn("installation cancelled", printed, "the run reports the cancel it made")
        self.assertIn("removed", printed, "and the ledger's own word for what it did")
        self.assertFalse(target.exists(), "cancel_cleanup() ran: the batch this run wrote is gone")

    def test_a_report_that_cannot_be_written_is_not_a_traceback(self):
        """The other half of the honest exit, measured: 10, not a traceback and not Python's 120.

        `print` on a dead stdout raises `OSError: [Errno 5] Input/output error`; swallowing the raise alone
        is not enough, because the unwritable bytes stay in the stream and the interpreter's exit-time
        flush of it turns the process's code into 120 (both measured on this tree). `main()` drops the
        stream, so the code the outcome earned is the code the run leaves with.
        """
        def dead_wrapper(func, *args):
            return func(_KeyedWindow(), args[0])   # ABORT, exactly as the real loop answers

        code, _printed = self._run_main(dead_wrapper, dead_stdout=True)
        self.assertEqual(code, 10, "the exit stands even when nothing can be written to say it")
        self.assertIsNone(sys.stdout,
                          "the dead stream is dropped, and that is the half that keeps the PROCESS at 10: "
                          "the interpreter's exit-time flush of a stream that cannot flush is what turns "
                          "the code into Python's 120 (measured, and the pty leg's failure under the "
                          "mutation proves it)")

    def test_a_repaint_that_raises_leaves_the_loop_instead_of_repeating(self):
        """The audit's negative result, pinned: no repaint loop exists, and a crash is still a crash.

        `refresh`/`addstr` answer OK on a lost terminal (measured), so the only way a paint raises is a
        real bug — and then the loop must PROPAGATE, not retry, and `main()` must keep its pre-existing
        W-R8 containment: one skip line, exit 0, and NO cancel ledger, because the run never decided.
        """
        w = self.wizard
        window = self._WindowThatDiesPainting(self.real.error)
        with self.assertRaises(self.real.error):
            w._ui(window, self._session())
        self.assertEqual(window.refreshes, 1, "one paint attempt, then out — there is no retry loop")

        def crashing_wrapper(func, *args):
            try:
                func(self._WindowThatDiesPainting(self.real.error), args[0])
            except self.real.error:
                pass  # a bare `finally` replaces the body's exception, which is the point of this pin
            raise self.real.error("screen died")

        code, printed = self._run_main(crashing_wrapper)
        self.assertEqual(code, 0, "a crash inside the loop is still the contained skip it always was")
        self.assertIn("wizard skipped (terminal unavailable", printed,
                      "the stashed-answer route must not swallow a run that never answered: " + printed)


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
    """The cheap half of the curses surface: it paints, it navigates, it cancels, it asks first.

    The screens themselves are hand-verified by the owner on a real terminal (W-R10); these prove the
    program survives `curses.wrapper` in both directions, that the two-tier flow R4 describes is the
    flow the loop actually walks, that a cancel leaves 10, and that the pre-curses floor prompt works
    with curses never called. Conditions are polled, never blind-slept, following `PtyChild`.
    """

    @classmethod
    def setUpClass(cls):
        cls.wizard = _load()
        if cls.wizard.curses is None:
            raise unittest.SkipTest("curses is not importable on this interpreter")

    def _spawn(self, rows: int, cols: int, term: str = "xterm-256color", args: tuple = ()):
        """Start the wizard on a real pty. `args` are the wizard's own command-line arguments."""
        root = Path(tempfile.mkdtemp(prefix="nhsd-wizard-pty-"))
        self.addCleanup(shutil.rmtree, root, True)
        env = {"HOME": str(root), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
               "TERM": term, "XDG_STATE_HOME": str(root / "state"),
               "XDG_CONFIG_HOME": str(root / "config")}
        master, slave = os.openpty()
        import fcntl
        import struct
        import termios

        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        proc = subprocess.Popen([sys.executable, str(WIZARD), *args], stdin=slave, stdout=slave,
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

    @staticmethod
    def _child_cpu() -> float:
        """Seconds of CPU every already-reaped child of this process has used (W2-FIX6's spin probe).

        `RUSAGE_CHILDREN` counts a child when it is waited for, so the delta around one leg is that
        child's WHOLE life — interpreter startup included. A wizard that spins on a dead terminal spends
        the entire poll window repainting, which is seconds; the fixed one is a fraction of a second.
        """
        usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        return usage.ru_utime + usage.ru_stime

    def _text(self, out: bytearray) -> str:
        return bytes(out).decode("utf-8", "replace")

    def _flat(self, out: bytearray) -> str:
        """The child's output with every run of whitespace gone.

        A plain `print` longer than the pty's width is hard-wrapped by the terminal, which would
        split a long sentence (or a path) across a line break; the wizard's own painted screens are
        positioned by curses and need no such treatment. Comparing flattened text keeps the pins on
        what was printed rather than on where the terminal happened to break the line.
        """
        return "".join(self._text(out).split())

    _SGR_TOKEN = re.compile(r"\x1b\[([0-9;]*)([A-Za-z])|\x1b\(([A-Za-z])|( +)|([^\x1b ]+)")

    def _blank_runs(self, stream: str) -> list:
        """[(length, (foreground, background))] for every run of blanks the stream paints.

        A tiny SGR state machine over the child's own output: `ESC[38;5;nm`/`ESC[48;5;nm` set the
        colours in force, `ESC[0m`/`ESC[m` clear them, `ESC[nX` (ECH) is how ncurses writes n blanks
        with the current attribute, and a literal run of spaces is how it writes them when the
        terminal has no ECH. Everything else — cursor addressing, line clears, charset shifts — is
        skipped without disturbing the state.
        """
        foreground = background = None
        runs = []
        for match in self._SGR_TOKEN.finditer(stream):
            params, final, charset, spaces, _text = match.groups()
            if charset:
                continue
            if spaces:
                runs.append((len(spaces), (foreground, background)))
                continue
            if final == "m":
                codes = [int(part) if part else 0 for part in params.split(";")] if params else [0]
                index = 0
                while index < len(codes):
                    code = codes[index]
                    if code == 0:
                        foreground = background = None
                    elif code in (38, 48) and index + 2 < len(codes) and codes[index + 1] == 5:
                        foreground, background = ((codes[index + 2], background) if code == 38
                                                  else (foreground, codes[index + 2]))
                        index += 2
                    elif code == 39:
                        foreground = None
                    elif code == 49:
                        background = None
                    index += 1
            elif final == "X":
                runs.append((int(params or "1"), (foreground, background)))
        return runs

    _CURSOR_ABSOLUTE = re.compile(r"\x1b\[(\d+)(?:;(\d+))?H|\x1b\[(\d+)G")

    def _caret_cells(self, stream: str) -> list:
        """Every column an ABSOLUTE cursor-address sequence in `stream` names, 0-based.

        `ESC[<row>;<col>H` (CUP) and `ESC[<col>G` (CHA — what xterm's `hpa` resolves to, and what
        ncurses picks for a same-row jump) both name a cell outright. Relative moves (`ESC[C`,
        `ESC[nD`, `\\b`) are deliberately NOT read: this pin only claims what it can measure.
        """
        return [int(col or 1) - 1 if row else int(column) - 1
                for row, col, column in self._CURSOR_ABSOLUTE.findall(stream)]

    def _settle(self, out: bytearray, timeout: float = 60.0) -> int:
        """The stream's length once the child has gone quiet, i.e. it is blocked in `getch` again.

        Sampled, not slept: the size must stop changing across four consecutive polls.
        """
        deadline = time.monotonic() + timeout
        last, quiet = -1, 0
        while time.monotonic() < deadline:
            size = len(out)
            if size == last:
                quiet += 1
                if quiet >= 4:
                    return size
            else:
                quiet, last = 0, size
            time.sleep(0.05)
        return len(out)

    def _wait_cells(self, out: bytearray, start: int, timeout: float = 60.0) -> list:
        """The absolute cursor columns the child addresses after `start`, taken once it has settled."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._caret_cells(self._text(out[start:])):
                break
            time.sleep(0.05)
        return self._caret_cells(self._text(out[start:self._settle(out)]))

    def _to_button(self, kind: str, advanced: bool = False, index: int = 0) -> bytes:
        """The keys that land the focus on a page's button, under owner ruling A (2026-12-27).

        Tab jumps DIRECTLY to the advancing button and Shift+Tab DIRECTLY to Back, so the harness asks
        the wizard's own lookup (`Page.focus_for`, the same one the loop uses) instead of counting
        presses: a page that grows a knob or reorders its buttons cannot silently desynchronise this
        harness — it fails a different pin instead. A button ruling A gives no key of its own (Cancel)
        is reached by that jump plus the arrows, which still step one control at a time (R3 unchanged).
        """
        page = self.wizard.flow_pages(advanced)[index]
        forward = page.focus_for(self.wizard.FORWARD_ACTIONS)
        back = page.focus_for(self.wizard.BACKWARD_ACTIONS)
        target = next((page.head_count() + offset for offset, button in enumerate(page.buttons)
                       if button.action == kind), -1)
        if target < 0:
            raise AssertionError(f"no {kind!r} button on the {page.kind} page")
        if target == forward:
            return b"\t"
        if target == back:
            return b"\x1b[Z"                     # Shift+Tab on the classic wire (xterm's kcbt)
        start = forward if forward >= 0 else back
        if start < 0:
            raise AssertionError(f"no ruling-A button to jump from on the {page.kind} page")
        return (b"\t" if forward >= 0 else b"\x1b[Z") + (
            b"\x1bOC" if target >= start else b"\x1bOD") * abs(target - start)

    def test_the_wizard_paints_and_quits_on_q_without_writing(self):
        """W2/R1 retarget (named, strength kept): a quit is now a cancel, and a cancel exits 10."""
        proc, out, master, presets = self._spawn(40, 100)
        try:
            self.assertTrue(self._wait_for(out, "pre-install configuration"),
                            "the wizard never painted its title bar")
            self.assertTrue(self._wait_for(out, "Welcome to NHS Desktop"),
                            "the first screen is the welcome page (W2/R4)")
            self.assertTrue(self._wait_for(out, "[ Next > ]"),
                            "the button row R3 names was never painted")
            os.write(master, b"q")
            self.assertTrue(self._wait_for(out, "QUIT THE WIZARD?"),
                            "q did not raise the confirm screen (W-R2: quit asks first)")
            self.assertTrue(self._wait_for(out, "aborts the installation"),
                            "the confirm still promises P2's behaviour instead of R1's: "
                            + self._text(out)[-400:])
            os.write(master, b"y")
            self.assertEqual(self._wait_exit(proc), 10,
                             "a cancelled wizard must leave 10 for install.sh (W2/R1): "
                             + self._text(out)[-400:])
            self.assertTrue(self._wait_for(out, "installation cancelled", 20.0),
                            "a cancel prints its own plain line")
            self.assertFalse(presets.exists(), "a cancel writes nothing (W2/R1)")
            self.assertFalse(presets.parent.exists(), "and does not even create the state directory")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_the_dialog_interior_is_painted_on_the_wire(self):
        """W2-FIX2, measured on the real curses output: the body attribute covers a whole blank row.

        The defect was invisible to every text needle — the characters were painted, only the ground
        under them was not, which is what made each line read as a strip of selection. So this pin
        looks at BLANK cells and nothing else: it walks the child's own stream with the SGR state
        machine above and asks for the widest run of blanks painted with the body attribute (the
        theme's `foreground` on its `surface`, mapped through the module's own colour maths). A
        filled interior answers exactly `width − 2` — one whole interior row, and no more, because the
        border cells take the border attribute. An unfilled interior answers 1: a padding space inside
        a text run is all the surface colour that ever reaches a blank cell.

        Measured on this tree (40x100, TERM=xterm-256color, the default theme `nhsd-night`, the
        welcome page's first frame): 11 runs of exactly 74 with the fill; 0 runs above 1 without it.
        Why the WIDTH and not merely the presence of such a run: `nhsd-night`'s `panel` (#2a2a2a) and
        `surface` (#1e1e1e) both map to cube index 59, so the button attribute is not separable from
        the body attribute on this terminal, and the button row's trailing blanks (26) would otherwise
        read as a filled row.
        """
        w = self.wizard
        document = w.theme_document(str(w.default_values()[w.THEME_NAME_KEY]),
                                    (PROJECT_ROOT / "nhsd" / "themes",))
        colours = w.theme_colours(document)
        body = (w.hex_to_cube(colours["foreground"]), w.hex_to_cube(colours["surface"]))
        self.assertNotIn(-1, body, "the default theme must really supply the body pair")
        self.assertNotEqual(body[1], w.hex_to_cube(colours["background"]),
                            "the dialog's ground must differ from the screen's own, or the fill "
                            "would paint nothing and this pin would prove nothing")
        interior = w.dialog_box(40, 100)[3] - 2
        proc, out, master, presets = self._spawn(40, 100)
        try:
            self.assertTrue(self._wait_for(out, "pre-install configuration", 60),
                            "the wizard never painted its title bar: " + self._text(out)[-400:])
            deadline = time.monotonic() + 60
            widest = 0
            while time.monotonic() < deadline:
                runs = [length for length, attr in self._blank_runs(self._text(out))
                        if attr == body]
                widest = max(runs, default=0)
                if widest >= interior:
                    break
                time.sleep(0.05)
            self.assertGreaterEqual(widest, interior,
                                    "no whole interior row carries the body attribute — the dialog is "
                                    "still being painted on the terminal's own ground (W2-FIX2); "
                                    f"widest body-painted blank run was {widest} of {interior}")
            self.assertLessEqual(widest, interior,
                                 f"a body-painted blank run of {widest} overruns the interior "
                                 f"({interior}), which means the fill is eating the border")
            os.write(master, b"q")
            self.assertTrue(self._wait_for(out, "QUIT THE WIZARD?", 60),
                            "q did not raise the confirm screen: " + self._text(out)[-400:])
            os.write(master, b"y")
            self.assertEqual(self._wait_exit(proc), 10,
                             "a cancelled wizard must leave 10 (W2/R1): " + self._text(out)[-400:])
            self.assertFalse(presets.exists(), "and this leg writes nothing")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_the_plain_look_paints_the_same_screen_with_no_colour_at_all(self):
        """W2-FIX2's other clause: with nothing to map, the interior fill introduces no colour.

        The plain presentation is what `build_paint` answers when a theme supplies no roles — forced
        here the honest way, by pointing `--themes-dir` at an empty directory so the default theme's
        file cannot be read (no capability is faked, no attribute is stubbed). Measured on this tree:
        the child's first frame is 2279 bytes and is BYTE-IDENTICAL with and without the fill in
        `_frame`, and it carries no colour SGR either way — the brief's "no colour = no fill
        difference" as a wire fact. What stays pinned here is the permanent half of that: the plain
        screen still paints its title, its text and its buttons, and nothing in it asks for a colour.
        """
        empty = Path(tempfile.mkdtemp(prefix="nhsd-wizard-no-themes-"))
        self.addCleanup(shutil.rmtree, empty, True)
        proc, out, master, presets = self._spawn(40, 100, args=("--themes-dir", str(empty)))
        try:
            self.assertTrue(self._wait_for(out, "pre-install configuration", 60),
                            "the plain look never painted its title bar: " + self._text(out)[-400:])
            self.assertTrue(self._wait_for(out, "Welcome to NHS Desktop", 60),
                            "the plain look never painted the page body: " + self._text(out)[-400:])
            self.assertTrue(self._wait_for(out, "[ Next > ]", 60),
                            "the plain look never painted the button row: " + self._text(out)[-400:])
            stream = self._text(out)
            for needle in ("\x1b[38;5;", "\x1b[48;5;", "\x1b[38;2;", "\x1b[48;2;"):
                self.assertNotIn(needle, stream,
                                 f"the plain look asked the terminal for a colour pair ({needle!r}): "
                                 "the interior fill paints with the body attribute, which is 0 when "
                                 "there is no colour to map")
            self.assertFalse(presets.exists(), "and the plain look writes nothing either")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_the_editor_caret_reaches_the_wire_on_the_cell_the_line_draws(self):
        """W2-FIX3 measured on the real curses output: the hardware cursor lands on the value's cell.

        **How this harness reads a cursor.** `_edit_text` paints the value line, then calls
        `stdscr.move()` and `refresh()`. On a repaint whose TEXT has not changed — which is exactly what
        Home and End produce, because the buffer is untouched — the caret move is the only cursor
        addressing that frame emits, and ncurses answers it ABSOLUTELY: `ESC[<col>G` (CHA) on this
        terminal, `ESC[<row>;<col>H` (CUP) on one without `hpa`. So the column in that sequence IS the
        cell the caret sits on, and `_caret_cells` above reads it without modelling the screen.
        Measured on this tree (40x100, TERM=xterm-256color, the editor of `theme.color_system`, the
        value typed as "ollama"): the Home frame is 5 bytes — `ESC[17G`, column 16, the first cell the
        line draws a value character in — and the End frame is 5 bytes — `ESC[23G`, column 22, one past
        the last. The shipped build answered `ESC[15G` and `ESC[21G]` to the same two keys: column 14 is
        the prompt's own '>' and column 20 is the 'm', which is the owner's report, on the wire.
        Left/Right produce RELATIVE moves (`\\b`, `ESC[C`), so this leg drives Home and End.
        """
        w = self.wizard
        box = w.dialog_box(40, 100)
        first = box[1] + w.EDIT_TEXT_COL          # the cell `buffer[0]` is drawn in: 12 + 4
        proc, out, master, presets = self._spawn(40, 100)
        try:
            self.assertTrue(self._wait_for(out, "Welcome to NHS Desktop", 60))
            os.write(master, b"\r")               # welcome page -> [ Next > ]
            self._settle(out)
            # W2-FIX5 retarget (named, strength kept): Tab no longer steps a field, it jumps to the
            # page's advancing button, so the harness reaches field 1 with the arrow R3 kept.
            os.write(master, b"\x1bOC\r")         # theme.name -> theme.color_system, Enter edits it
            self.assertTrue(self._wait_for(out, "EDIT  theme.color_system", 60),
                            "Enter on a text field did not open the editor: " + self._text(out)[-500:])
            self._settle(out)
            os.write(master, b"ollama")           # type-to-replace: the default is gone, caret at 6
            self._settle(out)                     # the End pins below are what prove it landed
            start = len(out)
            os.write(master, b"\x1bOH")           # Home: the repaint changes the cursor and nothing else
            cells = self._wait_cells(out, start)
            self.assertIn(first, cells,
                          f"Home must land the caret on the first value cell (column {first}); "
                          f"the frame addressed {cells}")
            self.assertNotIn(first - len(w.EDIT_PROMPT), cells,
                             "the caret is two cells short — on the prompt, which is the shipped defect")
            start = len(out)
            os.write(master, b"\x1bOF")           # End: one cell PAST the last character
            cells = self._wait_cells(out, start)
            self.assertIn(first + len("ollama"), cells,
                          f"the end-of-word caret must sit one past the last character (column "
                          f"{first + 6}); the frame addressed {cells}")
            self.assertNotIn(first + len("ollama") - 2, cells,
                             "column 20 is the 'm': two short is exactly what the owner measured")
            os.write(master, b"\x1b")             # Esc abandons the edit, and the page loop is still live
            os.write(master, b"q")
            self.assertTrue(self._wait_for(out, "QUIT THE WIZARD?", 60),
                            "the editor's Esc exit did not return to a working page loop: "
                            + self._text(out)[-500:])
            os.write(master, b"y")
            self.assertEqual(self._wait_exit(proc), 10, "and the run still cancels as W2/R1 requires")
            self.assertFalse(presets.exists(), "an abandoned edit writes nothing")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_tab_and_shift_tab_reach_the_nav_buttons_on_the_wire(self):
        """W2-FIX5, owner ruling A on a real terminal: Tab advances, Shift+Tab goes back, no-Back nothing.

        Three clauses, one walk. Each is proved by an anchor this harness already trusts — the button row
        only a NAV page has (which the welcome page cannot produce, because it has no Back to name) and
        the review page's write-act confirm:

        * **Shift+Tab on the welcome page moves nothing.** If it fell back to another control, the Enter
          that follows it would raise `QUIT THE WIZARD?` instead of advancing.
        * **Shift+Tab on a NAV page lands on [ < Back ].** The walk presses Tab (to [ Next > ]), then
          Shift+Tab (back to [ < Back ]), then Enter. If Shift+Tab had been ignored, that Enter is
          [ Next > ] and the run reaches the write act one page too early — which the `assertNotIn`
          below catches.
        * **Tab+Enter on the ready page installs** — the consequence the owner accepted with the ruling.
          If Tab landed on [ Cancel ] instead, the run would raise the quit confirm and leave 10.
        """
        proc, out, master, presets = self._spawn(40, 100)
        try:
            self.assertTrue(self._wait_for(out, "Welcome to NHS Desktop", 60),
                            "the wizard never painted the welcome page: " + self._text(out)[-400:])
            self.assertTrue(self._wait_for(out, "Tab→Next   Esc quits", 60),
                            "the welcome hint line does not name its Tab target (ruling A): "
                            + self._text(out)[-400:])
            self.assertNotIn("Shift+Tab", self._text(out),
                             "the welcome page has no Back button, so its hint must not offer one")
            os.write(master, b"\x1b[Z\r")            # Shift+Tab moves nothing here; Enter = [ Next > ]
            # The NAV page's button row is the needle, not its hint: curses re-sends only the cells that
            # CHANGED, and the two hints share their first 43 characters, so the added clause can arrive
            # on its own. `[ < Back ]` cannot — the welcome row has no such button, and the row is centred
            # differently, so the whole row is rewritten.
            self.assertTrue(self._wait_for(out, "[ < Back ]", 60),
                            "the Enter after a no-op Shift+Tab did not advance to a NAV page: "
                            + self._text(out)[-400:])
            self.assertNotIn("QUIT THE WIZARD?", self._text(out),
                             "Shift+Tab on a page with no Back button moved the focus anyway")
            os.write(master, b"\t\r\t\r")            # theme → terminal → ai, one Tab and one Enter each
            os.write(master, b"\t\x1b[Z\r")          # ai: Tab → [ Next > ], Shift+Tab → [ < Back ], Enter
            self._settle(out)
            self.assertNotIn("NOTHING TO WRITE", self._text(out),
                             "Shift+Tab did not reach [ < Back ]: that Enter pressed [ Next > ] and the "
                             "walk ran on to the write act: " + self._text(out)[-400:])
            os.write(master, b"\t\r\t\r\t\r\t\r")    # terminal → ai → door → review → the write act
            self.assertTrue(self._wait_for(out, "NOTHING TO WRITE", 60),
                            "the walk back never resumed: " + self._text(out)[-500:])
            os.write(master, b"\r")                  # its default answer: continue to the ready screen
            self._settle(out)
            os.write(master, b"\t\r")                # ready: Tab IS [ Install ]
            self.assertEqual(self._wait_exit(proc), 0,
                             "Tab+Enter on the ready page installs (the accepted consequence): "
                             + self._text(out)[-500:])
            self.assertNotIn("QUIT THE WIZARD?", self._text(out),
                             "Tab on the ready screen landed on [ Cancel ], not on [ Install ]")
            self.assertIn("nopresetbatchtowrite", self._flat(out))
            self.assertFalse(presets.parent.exists(), "a run that changed nothing writes nothing")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_a_lost_terminal_ends_the_run_instead_of_spinning(self):
        """W2-FIX6 on a real pty: close the terminal and the wizard must LEAVE, not loop.

        The owner's incident was a wizard whose SSH tab had closed. `getch()` answers ERR (-1)
        immediately on such a terminal, the shipped loops read that as "a key I do not know", and the
        process repainted at 100% CPU for 7.5 hours, orphaned to init. This leg closes the master side of
        the pty — the same event an SSH tab produces — and POLLS for the exit. Two things are measured, so
        a slow-but-eventual exit cannot pass by accident: the exit code, and the CPU the child burned over
        its whole life (a healthy run is a fraction of a second; the shipped build spends the entire poll
        window painting).
        """
        cpu_before = self._child_cpu()
        proc, out, master, presets = self._spawn(40, 100)
        try:
            self.assertTrue(self._wait_for(out, "Welcome to NHS Desktop", 60),
                            "the wizard never painted its first page: " + self._text(out)[-400:])
            os.close(master)                         # the tab closes
            code = self._wait_exit(proc, 20.0)
            self.assertIsNotNone(code, "a wizard whose terminal died must exit, not spin (the incident)")
            self.assertEqual(code, 10, "it leaves the cancel code the main loop answered (W2/R1): "
                             + self._text(out)[-300:])
            self.assertLess(self._child_cpu() - cpu_before, 5.0,
                            "the child burned seconds of CPU — the repaint loop is back")
            self.assertFalse(presets.exists(), "a dead terminal writes nothing")
            self.assertFalse(presets.parent.exists(), "and it leaves no state directory behind")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_a_terminal_below_the_floor_asks_in_plain_text(self):
        """W2/R2 retarget (named, strength kept): the floor is a question now, and still never fatal.

        P2 declined with one line and exit 0. R2 keeps that outcome for the answer "install anyway",
        but asks first — in plain text, before any curses call — and the answer "cancel" exits 10.
        """
        proc, out, master, presets = self._spawn(10, 40)
        try:
            self.assertTrue(self._wait_for(out, "Install anyway", 60),
                            "the floor prompt never appeared: " + self._text(out)[-400:])
            text = self._text(out)
            self.assertIn("40x10", text, "the prompt names the real window")
            self.assertIn("60x20", text, "and the real floor")
            self.assertNotIn("pre-install configuration", text,
                             "a run that must not paint also never calls curses")
            os.write(master, b"1\n")
            self.assertEqual(self._wait_exit(proc), 0, "install-anyway must not fail the wizard")
            self.assertIn("wizardskipped(terminal", self._flat(out),
                          "install-anyway still prints P2's one plain skip line")
            self.assertFalse(presets.parent.exists(), "the skip path creates no state directory")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_the_floor_prompt_answered_cancel_exits_10(self):
        """W2/R2 + R1: the other branch of the same prompt, with nothing written either way."""
        proc, out, master, presets = self._spawn(10, 40)
        try:
            self.assertTrue(self._wait_for(out, "Install anyway", 60))
            os.write(master, b"2\n")
            self.assertEqual(self._wait_exit(proc), 10,
                             "cancelling at the floor prompt must reach install.sh as 10: "
                             + self._text(out)[-400:])
            self.assertIn("installationcancelled—nothingwasinstalled", self._flat(out))
            self.assertFalse(presets.parent.exists(), "a cancel creates no state directory")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_an_unusable_terminal_is_asked_before_curses(self):
        """R2's second branch: `TERM=dumb` cannot draw a dialog, so it gets plain text instead."""
        proc, out, master, presets = self._spawn(40, 100, term="dumb")
        try:
            self.assertTrue(self._wait_for(out, "TERM=dumb", 60),
                            "the unusable terminal was not told why: " + self._text(out)[-400:])
            self.assertNotIn("pre-install configuration", self._text(out),
                             "curses was never asked to paint on a terminal it cannot drive")
            os.write(master, b"\n")  # the default answer: install anyway
            self.assertEqual(self._wait_exit(proc), 0,
                             "install-anyway on an unusable terminal must not fail the wizard: "
                             + self._text(out)[-400:])
            self.assertIn("wizardskipped(terminalunavailable:TERM=dumb)", self._flat(out))
            self.assertFalse(presets.parent.exists())
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_the_two_tier_flow_walks_to_ready_and_installs(self):
        """R4 on a real terminal: welcome → essentials → door (skipped) → review → ready → Install.

        The mid-walk anchor is a confirm screen, which curses paints onto an erased screen and so
        writes contiguously. A page heading is NOT a safe needle: after the first full paint curses
        sends only the cells that changed, so "Terminal windows" can arrive as two runs. The end of
        the walk is proved by the plain line printed once curses is gone and by the exit code — a
        desynchronised key sequence lands on a different button and leaves 10, which fails here
        rather than passing quietly.
        """
        proc, out, master, presets = self._spawn(40, 100)
        try:
            self.assertTrue(self._wait_for(out, "Welcome to NHS Desktop", 60),
                            "the wizard never painted the welcome page (W2/R4)")
            keys = (b"\r"                                        # [ Next > ] holds the focus
                    + self._to_button("next", index=1) + b"\r"  # theme
                    + self._to_button("next", index=2) + b"\r"  # terminal
                    + self._to_button("next", index=3) + b"\r"  # ai
                    + self._to_button("next", index=4) + b"\r"  # the door, answered "skip"
                    + self._to_button("next", index=5) + b"\r")  # review → the write act
            os.write(master, keys)
            self.assertTrue(self._wait_for(out, "NOTHING TO WRITE", 60),
                            "the walk did not reach the review page's write act: "
                            + self._text(out)[-500:])
            os.write(master, b"\r\r")              # continue to ready, then [ Install ]
            self.assertEqual(self._wait_exit(proc), 0,
                             "Install must let the install run: " + self._text(out)[-500:])
            self.assertIn("nopresetbatchtowrite", self._flat(out))
            self.assertFalse(presets.parent.exists(), "a run that changed nothing writes nothing")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_arming_ai_still_raises_the_gate_before_the_door(self):
        """W-R7's screen, unchanged in behaviour, at its new place in the flow (W2/R4 pins it).

        The gate is owed when leaving the last section before the answers are acted on — here the ai
        page, which the door follows. Answering `n` must still turn AI back off, which this proves the
        honest way: the review page then has nothing to write.
        """
        proc, out, master, presets = self._spawn(40, 100)
        try:
            self.assertTrue(self._wait_for(out, "Welcome to NHS Desktop", 60))
            os.write(master, b"\r"
                     + self._to_button("next", index=1) + b"\r"   # theme → terminal
                     + self._to_button("next", index=2) + b"\r")  # terminal → ai
            os.write(master, b"\r" + self._to_button("next", index=3) + b"\r")  # arm, then Next
            self.assertTrue(self._wait_for(out, "AI WOULD BE ENABLED", 60),
                            "the arming screen did not fire: " + self._text(out)[-500:])
            self.assertTrue(self._wait_for(out, "check carefully before proceeding", 20),
                            "the owner's phrase is missing from the arming screen: "
                            + self._text(out)[-500:])
            self.assertTrue(self._wait_for(out, "ai.base_url", 20),
                            "the arming screen must show the endpoint: " + self._text(out)[-500:])
            os.write(master, b"n")                       # decline: AI goes back off
            os.write(master, self._to_button("next", index=4) + b"\r"     # door → review
                      + self._to_button("next", index=5) + b"\r")          # review → the write act
            self.assertTrue(self._wait_for(out, "NOTHING TO WRITE", 60),
                            "declining the gate left ai.enabled armed: " + self._text(out)[-500:])
            os.write(master, b"\r\r")                    # continue to ready, then [ Install ]
            self.assertEqual(self._wait_exit(proc), 0,
                             "the walk must still end in a proceeding install: "
                             + self._text(out)[-500:])
            self.assertFalse(presets.parent.exists(), "a declined gate writes nothing")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_cancelling_after_a_write_removes_the_batch_and_exits_10(self):
        """W2-FIX retarget (named, strength kept): the batch lands at the review act, cancel takes it back.

        W2 pinned this route as "aborts the install AND leaves the batch on disk", with the wizard's
        line admitting it. The owner's ruling of 2026-12-27 changed the outcome, so the pin changed
        with it — and got stronger, not weaker: the same walk, the same written batch checked on disk
        before the cancel, then exit 10, the line still naming the target, and the file GONE. Every
        assertion W2 had is here or is now the subject of the test itself.
        """
        proc, out, master, presets = self._spawn(40, 100)
        target = presets / "presets.json"
        try:
            self.assertTrue(self._wait_for(out, "Welcome to NHS Desktop", 60))
            os.write(master, b"\r" + self._to_button("next", index=1) + b"\r")  # → terminal
            # W2-FIX5 retarget (named, strength kept): field to field is an arrow now — Tab on this
            # page jumps past every field to [ Next > ], which is ruling A's whole point.
            os.write(master, b"\x1bOC\r")                # focus field 1, Enter edits it
            self.assertTrue(self._wait_for(out, "EDIT  terminal.min_rows", 60),
                            "Enter on a field did not open the editor: " + self._text(out)[-500:])
            os.write(master, b"30\r")                    # type-to-replace, then commit
            os.write(master, b"\t\r"                    # W2-FIX5: one Tab IS [ Next > ] now → ai
                      + self._to_button("next", index=3) + b"\r"      # ai → door
                      + self._to_button("next", index=4) + b"\r"      # door → review
                      + self._to_button("next", index=5) + b"\r")     # review → the write act
            self.assertTrue(self._wait_for(out, "WRITE THE BATCH", 60),
                            "the write confirm never appeared: " + self._text(out)[-500:])
            self.assertFalse(target.exists(), "nothing may be written before the confirm is answered")
            os.write(master, b"\r")                      # Enter = write it
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline and not target.is_file():
                time.sleep(0.05)
            self.assertTrue(target.is_file(), "the write act did not land the batch")
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")),
                             {"version": 1, "presets": [
                                 {"key": "terminal.min_rows", "value": 30}]},
                             "the batch holds exactly the one knob that was changed")
            os.write(master, b"\x1bOC\r")                # [ Install ] → Right → [ Cancel ]
            self.assertTrue(self._wait_for(out, "QUIT THE WIZARD?", 60),
                            "Cancel did not raise the confirm: " + self._text(out)[-500:])
            self.assertTrue(self._wait_for(out, "already written", 20),
                            "the confirm hides that the batch landed: " + self._text(out)[-500:])
            self.assertIn("removed", self._text(out),
                          "the confirm still promises the batch stays: " + self._text(out)[-500:])
            os.write(master, b"y")
            self.assertEqual(self._wait_exit(proc), 10,
                             "a cancel at the last screen still aborts the install: "
                             + self._text(out)[-500:])
            self.assertIn("installationcancelled", self._flat(out))
            self.assertIn(str(target), self._flat(out), "the line names the file it dealt with")
            self.assertIn("removed", self._flat(out), "and says it removed it")
            self.assertFalse(target.exists(),
                             "owner ruling 2026-12-27: a cancelled run leaves its own batch nowhere")
            self.assertTrue(presets.is_dir(), "the state directory it made is left in place")
        finally:
            if proc.poll() is None:
                proc.kill()


if __name__ == "__main__":
    unittest.main()
