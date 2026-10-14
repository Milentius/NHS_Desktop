"""§11 P16 — `.desktop` discovery, tolerant parsing, and Exec→argv safety.

The phase's contract is *parsing, not evaluating* and *a bad file degrades to a warning, never a
crash or a missing good app*. These tests are deterministic and host-independent: they build a
throwaway fixture tree (`XDG_DATA_HOME` + two data dirs) and point the service at it, so nothing
here reads the machine's real `/usr/share/applications`. No process is ever spawned: `parse_exec`
and `expand_exec` are exercised as pure functions, and the argv-equality assertions are made on
the returned vectors, not on running children (the palette/launcher integration file owns those).

Nothing asserts on wall-clock text (§0): discovery results are compared structurally.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nhsd.services import applications as apps
from nhsd.services.applications import (
    ApplicationService,
    DesktopApp,
    ExecError,
    expand_exec,
    icon_glyph,
    parse_desktop_file,
    parse_exec,
)


def make_exec(execv: str, *, name="App", desktop_file=None, icon="", files=(), urls=()):
    """Parse an Exec line and expand it — the pure Exec→argv boundary, tested apart from launch."""
    tokens = parse_exec(execv)
    return expand_exec(
        tokens,
        name=name,
        desktop_file=Path(desktop_file or "/x/y.desktop"),
        icon=icon,
        files=files,
        urls=urls,
    )


class ExecParseTest(unittest.TestCase):
    """§9: the Exec field becomes an argv *template*, with quoting and field codes handled."""

    def test_simple_program_and_flags(self):
        self.assertEqual(make_exec("df -h /"), ("df", "-h", "/"))

    def test_quoted_argument_keeps_its_space(self):
        self.assertEqual(make_exec('grep "two words" file'), ("grep", "two words", "file"))

    def test_single_quoted_argument(self):
        self.assertEqual(make_exec("grep 'a b' x"), ("grep", "a b", "x"))

    def test_shell_metacharacters_stay_data(self):
        # Pipes, redirects, globs: arguments, never syntax (§9 — the same discipline the
        # launcher's `split_command` test pins for typed commands).
        self.assertEqual(make_exec("echo a > b"), ("echo", "a", ">", "b"))
        self.assertEqual(make_exec("ls | wc"), ("ls", "|", "wc"))
        self.assertEqual(make_exec("echo *.py"), ("echo", "*.py"))

    def test_command_substitution_text_is_never_interpreted(self):
        # `$(...)` and backticks look like shell to a naive reader; here they are literal bytes
        # of one argument, and there is no `-c` wrapper that would hand them to a shell.
        argv = make_exec("echo $(id) `whoami`")
        self.assertEqual(argv, ("echo", "$(id)", "`whoami`"))
        self.assertNotIn("-c", argv)
        self.assertNotIn("sh", argv)

    def test_percent_percent_is_a_literal_percent(self):
        self.assertEqual(make_exec("printf 100%%"), ("printf", "100%"))

    def test_backslash_escapes_only_the_specified_characters(self):
        self.assertEqual(make_exec("echo a\\ b"), ("echo", "a b"))  # escaped space
        self.assertEqual(make_exec("echo \\~none"), ("echo", "~none"))  # escaped tilde
        self.assertEqual(make_exec("echo a\\\\b"), ("echo", "a\\b"))  # escaped backslash

    def test_invalid_escape_is_rejected(self):
        with self.assertRaises(ExecError):
            parse_exec("echo a\\!b")  # `\!` is not one of the eight escape characters

    def test_no_environment_expansion(self):
        # A bare `$HOME` (no escape) is kept verbatim — we never expand environment variables.
        self.assertEqual(make_exec("echo $HOME"), ("echo", "$HOME"))

    def test_tilde_is_not_expanded(self):
        self.assertEqual(make_exec("open ~/file"), ("open", "~/file"))

    def test_unicode_name_and_arguments_survive(self):
        self.assertEqual(make_exec("echo 'héllo ✓'"), ("echo", "héllo ✓"))

    def test_empty_or_whitespace_exec_raises(self):
        for bad in ("", "   ", "\t"):
            with self.subTest(bad=bad):
                with self.assertRaises(ExecError):
                    parse_exec(bad)

    def test_unbalanced_quotes_are_rejected(self):
        for bad in ("app 'unclosed", 'app "unclosed', 'app "%f"uote"'):
            with self.subTest(bad=bad):
                with self.assertRaises(ExecError):
                    parse_exec(bad)

    def test_field_code_storm_is_bounded(self):
        # A hundred `%f` with no file context expand to nothing; the argv stays the program
        # alone. A storm past the documented argument ceiling is *rejected at parse* — the
        # vector is bounded either way, and the entry degrades to a warning instead of
        # becoming an unbounded launch.
        storm = "app " + " ".join("%f" for _ in range(100))
        self.assertEqual(make_exec(storm), ("app",))
        huge = "app " + " ".join("%f" for _ in range(200))
        with self.assertRaises(ExecError):
            parse_exec(huge)

    def test_program_token_must_be_a_bare_literal(self):
        for bad in ("%f app", "%c app", '"quoted prog" app'):
            with self.subTest(bad=bad):
                # a quoted program is fine as data, but a *field code* in argv[0] is refused —
                # and only the bare-literal rule keeps `"quoted prog"` honest below.
                if bad == '"quoted prog" app':
                    parse_exec(bad)  # quoted literal is legal
                else:
                    with self.assertRaises(ExecError):
                        parse_exec(bad)


class ExecFieldCodeTest(unittest.TestCase):
    """The supported field-code subset, each with documented expansion semantics (§11 P16)."""

    def test_file_and_url_placeholders_are_removed_without_context(self):
        # NHSD's palette supplies no file or URL, so %f/%F/%u/%U drop out (spec rule) — never a
        # fabricated path, and the entry still launches its program bare.
        self.assertEqual(make_exec("gedit %U"), ("gedit",))
        self.assertEqual(make_exec("viewer %F"), ("viewer",))
        self.assertEqual(make_exec("open %f"), ("open",))

    def test_file_placeholders_expand_when_context_is_given(self):
        self.assertEqual(make_exec("gedit %f", files=["/a b/c.txt"]), ("gedit", "/a b/c.txt"))
        self.assertEqual(make_exec("gedit %F", files=["1", "2"]), ("gedit", "1", "2"))

    def test_url_placeholders_expand_when_context_is_given(self):
        self.assertEqual(make_exec("browser %u", urls=["http://x"]), ("browser", "http://x"))
        self.assertEqual(make_exec("browser %U", urls=["u1", "u2"]), ("browser", "u1", "u2"))

    def test_icon_code_expands_to_the_documented_pair(self):
        # %i is "--icon <name>" only for a bare themed name — not an icon string shoved into an
        # arbitrary argument, and never a path to an image we would have to load.
        self.assertEqual(make_exec("app %i", icon="myicon"), ("app", "--icon", "myicon"))
        self.assertEqual(make_exec("app %i", icon="/a/b.png"), ("app",))  # path icon drops
        self.assertEqual(make_exec("app %i", icon=""), ("app",))  # no icon drops

    def test_name_and_entry_codes_stay_whole_arguments(self):
        self.assertEqual(make_exec("app %c", name="My App"), ("app", "My App"))
        self.assertEqual(
            make_exec("app %k", desktop_file="/x/y.desktop"), ("app", "/x/y.desktop")
        )

    def test_deprecated_codes_are_removed(self):
        self.assertEqual(make_exec("app %d %D %n %N %v %m arg"), ("app", "arg"))

    def test_unknown_code_is_rejected(self):
        with self.assertRaises(ExecError):
            parse_exec("app %z")
        with self.assertRaises(ExecError):
            parse_exec("app %")

    def test_multi_argument_code_must_be_a_whole_token(self):
        # %F/%U/%i expand to (possibly) more than one argument, so gluing them onto surrounding
        # text — which could split or multiply an argument — is refused rather than guessed at.
        for bad in ('app "--x=%F"', 'app "%i=1"'):
            with self.subTest(bad=bad):
                with self.assertRaises(ExecError):
                    parse_exec(bad)

    def test_joinable_code_inside_a_token_stays_one_argument(self):
        # %f inside a quoted token concatenates into exactly one argument (never two), and with
        # no file context it contributes nothing, leaving the literal shell of the token.
        self.assertEqual(make_exec('app "--x=%f"', files=["/p q"]), ("app", "--x=/p q"))
        self.assertEqual(make_exec('app "--x=%f"'), ("app", "--x="))

    def test_expansion_never_leaves_an_unresolved_code(self):
        argv = make_exec("app %f %F %u %U %i %c %k %d", icon="ic", name="N")
        self.assertIsNone(next((a for a in argv if "%" in a), None), f"unresolved code in {argv}")

    def test_expansion_cannot_create_a_second_command(self):
        # A field value that *looks* like a command is one argument of data, never spliced into
        # a new argv slot or shell syntax.
        argv = make_exec("app %f", files=["rm -rf / ; echo $(id)"])
        self.assertEqual(argv, ("app", "rm -rf / ; echo $(id)"))

    def test_long_file_list_hits_the_argv_bound_and_refuses(self):
        # Defensive: `%F` with a context longer than MAX_ARGS yields NO argv at all — the
        # caller refuses the launch instead of handing an unbounded vector to the exec.
        tokens = parse_exec("app %F")
        huge = [f"/p{i}" for i in range(apps.MAX_ARGS + 1)]
        self.assertIsNone(
            expand_exec(
                tokens, name="N", desktop_file=Path("/x/y.desktop"), icon="", files=huge
            )
        )


class GlyphMappingTest(unittest.TestCase):
    """Icons map to a single text glyph — no image is ever decoded (§10 refuses pillow)."""

    def test_terminal_categories_get_the_terminal_glyph(self):
        self.assertEqual(icon_glyph("utilities-terminal", ("System",), False), "▸_")

    def test_editor_haystack(self):
        self.assertEqual(icon_glyph("gedit", ("TextEditor",), False), "✎")

    def test_fallback_glyph_when_unrecognised(self):
        self.assertEqual(icon_glyph("does-not-match-anything", (), False), "◇")

    def test_terminal_flag_falls_back_to_terminal_glyph(self):
        self.assertEqual(icon_glyph("unknown-icon", (), True), "▸_")


class DesktopFileParseTest(unittest.TestCase):
    """`parse_desktop_file` never raises: a bad file yields reasons and drops to a warning."""

    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="nhsd-p16-parse-")
        self.dir = Path(self._tmp)

    def write(self, name: str, text) -> Path:
        path = self.dir / name
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding="utf-8")
        return path

    def parse(self, name: str, text):
        return parse_desktop_file(self.write(name, text))

    def test_valid_simple_application(self):
        app, reasons = self.parse(
            "ok.desktop", "[Desktop Entry]\nName=Foo\nExec=foo --bar\n"
        )
        self.assertIsInstance(app, DesktopApp)
        self.assertEqual(app.name, "Foo")
        self.assertEqual(app.argv(), ("foo", "--bar"))
        self.assertEqual(reasons, [])

    def test_all_supported_keys(self):
        app, _ = self.parse(
            "all.desktop",
            "[Desktop Entry]\nName=All\nExec=allprog %f\n"
            "Icon=htop\nCategories=System;Monitor;ConsoleOnly;\nTerminal=true\nNoDisplay=false\n",
        )
        assert app is not None
        self.assertEqual(app.categories, ("System", "Monitor", "ConsoleOnly"))
        self.assertTrue(app.terminal)
        self.assertEqual(app.desktop_id, "all")
        self.assertEqual(app.glyph, "▸_")  # htop icon name + Monitor category

    def test_unknown_keys_are_harmless(self):
        app, reasons = self.parse(
            "x.desktop",
            "[Desktop Entry]\nName=X\nExec=x\nSomeFutureKey=whatever\nX-Deep-Thing=1\n",
        )
        self.assertIsInstance(app, DesktopApp)
        self.assertEqual(reasons, [])

    def test_missing_name_is_skipped_with_a_reason(self):
        app, reasons = self.parse("nn.desktop", "[Desktop Entry]\nExec=prog\n")
        self.assertIsNone(app)
        self.assertTrue(any("no Name" in r for r in reasons))

    def test_missing_or_empty_exec_is_skipped(self):
        for text in ("[Desktop Entry]\nName=N\n", "[Desktop Entry]\nName=N\nExec=\n"):
            app, reasons = self.parse("ne.desktop", text)
            self.assertIsNone(app)
            self.assertTrue(any("no Exec" in r for r in reasons))

    def test_broken_quoting_degrades_to_a_warning(self):
        app, reasons = self.parse("bq.desktop", "[Desktop Entry]\nName=BQ\nExec=app 'oops\n")
        self.assertIsNone(app)
        self.assertTrue(any("Exec rejected" in r for r in reasons))

    def test_malformed_lines_are_counted_not_fatal(self):
        # A stray line without `=` is ignored, and the valid entry still parses (§6 degrade).
        app, reasons = self.parse(
            "ml.desktop", "[Desktop Entry]\nName=ML\njust a stray line\nExec=ml\n"
        )
        self.assertIsInstance(app, DesktopApp)
        assert app is not None
        self.assertEqual(app.argv(), ("ml",))
        self.assertTrue(any("malformed line" in r for r in reasons))

    def test_invalid_utf8_is_skipped_not_fatal(self):
        app, reasons = self.parse("bin.desktop", b"[Desktop Entry]\nName=\xff\xfeBad\nExec=x\n")
        self.assertIsNone(app)
        self.assertTrue(any("UTF-8" in r for r in reasons))

    def test_keys_outside_desktop_entry_group_do_not_overwrite(self):
        # The common desktop-action shape: a second `Exec` in another group must NOT shadow the
        # main one (last-wins applies only *within* `[Desktop Entry]`).
        app, _ = self.parse(
            "act.desktop",
            "[Desktop Entry]\nName=Real\nExec=real %U\n[Desktop Action new]\nExec=real --new\n",
        )
        assert app is not None
        self.assertEqual(app.argv(), ("real",))

    def test_duplicate_keys_last_within_group_wins(self):
        app, _ = self.parse(
            "dup.desktop", "[Desktop Entry]\nName=First\nName=Last\nExec=prog\n"
        )
        assert app is not None
        self.assertEqual(app.name, "Last")

    def test_hidden_true_is_skipped(self):
        app, _ = self.parse(
            "h.desktop", "[Desktop Entry]\nName=H\nExec=h\nHidden=true\n"
        )
        self.assertIsNone(app)

    def test_nodisplay_true_is_skipped(self):
        app, _ = self.parse(
            "nd.desktop", "[Desktop Entry]\nName=ND\nExec=nd\nNoDisplay=true\n"
        )
        self.assertIsNone(app)

    def test_comment_lines_and_leading_whitespace_are_tolerated(self):
        app, _ = self.parse(
            "c.desktop", "# a comment\n   [Desktop Entry]\n\tName=C\nExec=c --x\n"
        )
        assert app is not None
        self.assertEqual(app.name, "C")

    def test_name_control_characters_are_stripped_for_display(self):
        app, _ = self.parse(
            "esc.desktop", "[Desktop Entry]\nName=We" + "\x1b[31mird\nExec=esc\n"
        )
        assert app is not None
        self.assertNotIn("\x1b", app.name)

    def test_missing_file_degrades_without_raising(self):
        app, reasons = parse_desktop_file(self.dir / "not-here.desktop")
        self.assertIsNone(app)
        self.assertTrue(reasons)


class TerminalWrapperPayloadTest(unittest.TestCase):
    """§11 P23 item E: the pure argv shaping behind the wrapper routing (no PATH lookups,
    no execution, no shell — the same §9 boundary every `Exec` rule in this file guards)."""

    def test_rsetup_shape_unwraps_to_the_program(self):
        from nhsd.services.applications import terminal_wrapper_payload

        # The real /usr/share/applications/rsetup.desktop on this box, verbatim in shape.
        self.assertEqual(
            terminal_wrapper_payload(("x-terminal-emulator", "-e", "rsetup")), ("rsetup",)
        )

    def test_options_before_e_and_arguments_after_are_respected(self):
        from nhsd.services.applications import terminal_wrapper_payload

        self.assertEqual(
            terminal_wrapper_payload(("/usr/bin/x-terminal-emulator", "-title", "t",
                                      "-e", "vim", "notes.txt")),
            ("vim", "notes.txt"),
        )

    def test_non_wrapper_argv_answers_none(self):
        from nhsd.services.applications import terminal_wrapper_payload

        for argv in ((), ("htop",), ("x-terminal-emulatorx", "-e", "rsetup"),
                     ("mytool", "-e", "config"), ("/usr/bin/env", "sh", "-c", "ls")):
            self.assertIsNone(terminal_wrapper_payload(argv), argv)

    def test_wrapper_without_a_payload_answers_none(self):
        from nhsd.services.applications import terminal_wrapper_payload

        for argv in (("x-terminal-emulator",), ("x-terminal-emulator", "-e"),
                     ("x-terminal-emulator", "--name", "t")):
            self.assertIsNone(terminal_wrapper_payload(argv), argv)

    def test_the_rsetup_entry_on_this_box_parses_to_the_wrapper_shape(self):
        """The contract is data-driven: read the real file (if present) through the real parser
        and assert the wrapper rule covers it — the test documents the actual defect shape."""
        path = Path("/usr/share/applications/rsetup.desktop")
        if not path.exists():  # pragma: no cover - not every box ships it
            self.skipTest("rsetup.desktop is this box's fixture, not a universal one")
        from nhsd.services.applications import parse_desktop_file, terminal_wrapper_payload

        app, _warnings = parse_desktop_file(path)
        self.assertIsNotNone(app)
        assert app is not None
        self.assertFalse(app.terminal, "the recorded defect: the entry omits Terminal=true")
        argv = app.argv()
        assert argv is not None
        self.assertEqual(terminal_wrapper_payload(argv), ("rsetup",))


class TryExecTest(unittest.TestCase):
    """TryExec is resolved by PATH/path semantics and never executed (§11 P16)."""

    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="nhsd-p16-tryexec-")
        self.dir = Path(self._tmp)
        self.executable = self.dir / "realprog"
        self.executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.executable.chmod(0o755)
        self.non_executable = self.dir / "not-runnable"
        self.non_executable.write_text("data\n", encoding="utf-8")
        self.non_executable.chmod(0o644)
        self._old_path = os.environ.get("PATH", "")
        self.addCleanup(self._restore_path)

    def _restore_path(self) -> None:
        os.environ["PATH"] = self._old_path

    def parse(self, text: str):
        path = self.dir / "entry.desktop"
        path.write_text(text, encoding="utf-8")
        return parse_desktop_file(path)[0]

    def test_tryexec_absolute_path_present_is_included(self):
        app = self.parse(
            f"[Desktop Entry]\nName=T\nExec=whatever\nTryExec={self.executable}\n"
        )
        self.assertIsInstance(app, DesktopApp)

    def test_tryexec_absolute_path_missing_skips(self):
        app = self.parse(
            f"[Desktop Entry]\nName=T\nExec=whatever\nTryExec={self.dir}/absent\n"
        )
        self.assertIsNone(app)

    def test_tryexec_non_executable_file_skips(self):
        app = self.parse(
            f"[Desktop Entry]\nName=T\nExec=whatever\nTryExec={self.non_executable}\n"
        )
        self.assertIsNone(app)

    def test_tryexec_name_resolved_via_path(self):
        old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{self.dir}{os.pathsep}{old_path}"
        try:
            app = self.parse("[Desktop Entry]\nName=T\nExec=whatever\nTryExec=realprog\n")
            self.assertIsInstance(app, DesktopApp)
        finally:
            os.environ["PATH"] = old_path

    def test_tryexec_name_not_on_path_skips(self):
        os.environ["PATH"] = str(self.dir / "empty")
        try:
            app = self.parse(
                "[Desktop Entry]\nName=T\nExec=whatever\nTryExec=realprog-not-here\n"
            )
            self.assertIsNone(app)
        finally:
            pass

    def test_relative_path_with_slash_is_not_runnable(self):
        app = self.parse("[Desktop Entry]\nName=T\nExec=x\nTryExec=relative/prog\n")
        self.assertIsNone(app)

    def test_tryexec_is_never_executed(self):
        # A TryExec that *would* be a shell metacharacter payload is only stat'd, never run:
        # nothing here spawns, and the value is data (there is no way to observe execution
        # because the resolver never execs — this asserts the skip outcome, not a side effect).
        path = self.dir / "boom.desktop"
        path.write_text("[Desktop Entry]\nName=B\nExec=x\nTryExec=$(/bin/echo hi)\n")
        self.assertIsNone(parse_desktop_file(path)[0])

    def test_discovery_executes_nothing_not_even_a_runnable_tryexec(self):
        # The stronger claim, witnessed on disk: a *perfectly runnable* TryExec script whose
        # only job is to leave a marker file. Discovery resolves it, includes the entry, and
        # the marker never appears — parsing is not launching (§9, §11 P16).
        marker = self.dir / "was-executed"
        probe = self.dir / "probe-bin"
        probe.write_text(f"#!/bin/sh\ntouch {marker}\nexit 0\n", encoding="utf-8")
        probe.chmod(0o755)
        path = self.dir / "p.desktop"
        path.write_text(
            f"[Desktop Entry]\nName=P\nExec=whatever\nTryExec={probe}\n", encoding="utf-8"
        )
        app, _ = parse_desktop_file(path)
        self.assertIsInstance(app, DesktopApp)  # runnable: the entry is kept
        self.assertFalse(marker.exists(), "TryExec must be resolved, never run")
        result = apps.discover(data_dirs=[str(self.dir)])  # and discovery too: never executes
        self.assertFalse(marker.exists(), "discovery must be pure filesystem reading")

    def test_unreadable_file_degrades_to_a_warning(self):
        if os.geteuid() == 0:
            self.skipTest("root can read anything; the refusal needs a non-zero uid")
        path = self.dir / "locked.desktop"
        path.write_text("[Desktop Entry]\nName=L\nExec=l\n", encoding="utf-8")
        path.chmod(0o000)
        try:
            app, reasons = parse_desktop_file(path)
        finally:
            path.chmod(0o644)
        self.assertIsNone(app)
        self.assertTrue(any("unreadable" in r or "cannot be read" in r for r in reasons))


class DiscoverPrecedenceTest(unittest.TestCase):
    """Roots, precedence and duplicate desktop ids across directories (§11 P16)."""

    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="nhsd-p16-disc-")
        self.root = Path(self._tmp)
        self.user = self.root / "xdg" / "applications"
        self.d1 = self.root / "s1" / "applications"
        self.d2 = self.root / "s2" / "applications"
        for d in (self.user, self.d1, self.d2):
            d.mkdir(parents=True)
        self._patch_env = _env(XDG_DATA_HOME=str(self.root / "xdg"), XDG_DATA_DIRS="")
        self._patch_env.__enter__()

    def tearDown(self) -> None:
        self._patch_env.__exit__(None, None, None)

    def write(self, directory: Path, name: str, text: str) -> None:
        (directory / name).write_text(text, encoding="utf-8")

    def test_user_dir_wins_over_data_dirs(self):
        self.write(self.user, "app.desktop", "[Desktop Entry]\nName=From User\nExec=user\n")
        self.write(self.d1, "app.desktop", "[Desktop Entry]\nName=From Sys1\nExec=sys1\n")
        result = apps.discover(data_dirs=[str(self.root / "s1")])
        ids = {a.desktop_id: a.name for a in result.apps}
        self.assertEqual(ids, {"app": "From User"}, "the user entry must shadow the system one")

    def test_first_data_dir_wins_over_later(self):
        self.write(self.d1, "app.desktop", "[Desktop Entry]\nName=From Sys1\nExec=sys1\n")
        self.write(self.d2, "app.desktop", "[Desktop Entry]\nName=From Sys2\nExec=sys2\n")
        result = apps.discover(
            data_dirs=[str(self.root / "s1"), str(self.root / "s2")]
        )
        self.assertEqual([a.name for a in result.apps if a.desktop_id == "app"], ["From Sys1"])

    def test_distinct_ids_from_all_roots_all_appear(self):
        self.write(self.user, "u.desktop", "[Desktop Entry]\nName=U\nExec=u\n")
        self.write(self.d1, "one.desktop", "[Desktop Entry]\nName=One\nExec=one\n")
        self.write(self.d2, "two.desktop", "[Desktop Entry]\nName=Two\nExec=two\n")
        result = apps.discover(
            data_dirs=[str(self.root / "s1"), str(self.root / "s2")]
        )
        self.assertEqual({a.desktop_id for a in result.apps}, {"u", "one", "two"})

    def test_results_are_sorted_deterministically(self):
        for name in ("zeta", "alpha", "Mike"):
            self.write(
                self.d1, f"{name}.desktop", f"[Desktop Entry]\nName={name}\nExec={name}\n"
            )
        result = apps.discover(data_dirs=[str(self.root / "s1")])
        names = [a.name for a in result.apps]
        self.assertEqual(names, sorted(names, key=lambda n: (n.casefold(), n)))

    def test_missing_directory_is_not_an_error(self):
        result = apps.discover(data_dirs=[str(self.root / "does-not-exist")])
        self.assertEqual(result.apps, ())
        self.assertEqual(result.warnings, ())

    def test_valid_entries_survive_garbage_neighbours(self):
        self.write(self.d1, "good.desktop", "[Desktop Entry]\nName=Good\nExec=good\n")
        self.write(self.d1, "garbage.desktop", "not even an ini file\n\x00\x01[weird")
        self.write(self.d1, "broken.desktop", "[Desktop Entry]\nName=Broken\nExec=oops'\n")
        result = apps.discover(data_dirs=[str(self.root / "s1")])
        self.assertEqual([a.name for a in result.apps], ["Good"], "a bad file cannot hide a good one")
        self.assertTrue(result.warnings, "the bad files must be reported")

    def test_absolute_data_dirs_only(self):
        # A relative XDG_DATA_DIRS part is dropped (§6's rule for the variable), and the default
        # list stands in when everything is invalid.
        self.write(self.d1, "keep.desktop", "[Desktop Entry]\nName=Keep\nExec=keep\n")
        result = apps.discover(data_dirs=["relative/path", str(self.root / "s1")])
        self.assertIn("keep", {a.desktop_id for a in result.apps})
        self.assertTrue(all(str(r).startswith("/") for r in result.roots))

    def test_empty_data_dirs_falls_back_to_standard_default(self):
        roots = apps.data_applications_dirs(data_dirs=[])
        self.assertEqual(
            roots,
            [Path("/usr/local/share/applications"), Path("/usr/share/applications")],
        )


class ServiceCacheTest(unittest.TestCase):
    """`ApplicationService`: cached results, lazy scan, and warnings that do not accumulate."""

    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="nhsd-p16-svc-")
        self.root = Path(self._tmp)
        self.data = self.root / "d" / "applications"
        self.data.mkdir(parents=True)

    def test_unscanned_service_has_no_apps_and_is_not_an_error(self):
        service = ApplicationService(data_dirs=[str(self.root / "d")])
        self.assertEqual(service.apps, ())
        self.assertFalse(service.scanned)

    def test_refresh_populates_cache_and_drains_warnings_once(self):
        (self.data / "ok.desktop").write_text("[Desktop Entry]\nName=Ok\nExec=ok\n", encoding="utf-8")
        (self.data / "bad.desktop").write_text("[Desktop Entry]\nName=Bad\nExec=oops'\n", encoding="utf-8")
        service = ApplicationService(data_dirs=[str(self.root / "d")])
        apps = service.refresh()
        self.assertEqual([a.name for a in apps], ["Ok"])
        self.assertTrue(service.drain_warnings(), "the broken entry is reported")
        self.assertEqual(service.drain_warnings(), [], "warnings are drained, not duplicated")

    def test_repeated_refresh_does_not_accumulate_apps_or_warnings(self):
        (self.data / "ok.desktop").write_text("[Desktop Entry]\nName=Ok\nExec=ok\n", encoding="utf-8")
        (self.data / "bad.desktop").write_text("[Desktop Entry]\nName=Bad\nExec=oops'\n", encoding="utf-8")
        service = ApplicationService(data_dirs=[str(self.root / "d")])
        first = service.refresh()
        service.drain_warnings()
        second = service.refresh()
        self.assertEqual([a.name for a in first], [a.name for a in second])
        # The *same* broken file on the second scan emits no fresh warning (dedup ledger).
        self.assertEqual(service.drain_warnings(), [])

    def test_warning_ledger_is_bounded(self):
        # A pathological number of distinct warnings cannot grow the ledger past its cap; refresh
        # still succeeds and the app set is correct. (The cap is patched small so the test is
        # cheap; the production bound is what `MAX_WARNED_KEYS` names.)
        with mock.patch.object(apps, "MAX_WARNED_KEYS", 4):
            for i in range(12):
                (self.data / f"bad{i}.desktop").write_text(
                    f"[Desktop Entry]\nName=B{i}\nExec=oops'\n", encoding="utf-8"
                )
            service = ApplicationService(data_dirs=[str(self.root / "d")])
            self.assertEqual(service.refresh(), ())
            self.assertLessEqual(len(service._warned), 5)

    def test_max_apps_cap_is_reported_not_exceeded(self):
        with mock.patch.object(apps, "MAX_APPS", 5):
            for i in range(8):
                (self.data / f"a{i}.desktop").write_text(
                    f"[Desktop Entry]\nName=A{i}\nExec=a{i}\n", encoding="utf-8"
                )
            result = apps.discover(data_dirs=[str(self.root / "d")])
            self.assertLessEqual(len(result.apps), 5)
            self.assertTrue(any("more than" in w for w in result.warnings))


class _env:
    """Synchronous environment patcher (context manager) for the discovery tests."""

    def __init__(self, **values) -> None:
        self.values = values
        self._saved: dict[str, str | None] = {}

    def __enter__(self) -> None:
        for key, value in self.values.items():
            self._saved[key] = os.environ.get(key)
            if value == "":
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def __exit__(self, *exc) -> None:
        for key, previous in self._saved.items():
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous


if __name__ == "__main__":
    unittest.main()
