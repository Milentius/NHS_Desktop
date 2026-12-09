"""§11 P8 — session survival & power: the wrapper, the restart, and the machine actions.

Three halves, matching the phase's three surfaces:

* `TmuxWrapperTest` is pure argv/decision logic (§7 mitigation 1 as written: the tmux-exists and
  not-already-inside gates, the exec that replaces the process, the fall-through when wrapping
  is impossible) — plus one real subprocess run of the fallback path. The "detach re-joins the
  live desktop" half is not headless and lives in the real-pty harness
  (`.qwen/tmp/pty_validate.py`, P8 section).
* The restart tests run the real `NhsdApp`: the menu opens on `ctrl+delete` and from the
  panel's session door (moved up from the taskbar on 2026-12-03), a restart saves the
  session through the *existing* single quit path and
  arms the re-exec, the dirty-changes veto can stop it and unarms it, and `main()` re-execs
  exactly when — and only when — the flag is True.
* `DesktopSurvivalTest`/`PowerArgvTest` keep §9 honest: the argv tables are pinned verbatim,
  the confirmation names the machine, and refusals are *forced* against real subprocesses —
  a scripted PATH `systemctl` that exits 1, a non-executable `loginctl` — because a refusal
  path that cannot fail is not a gate (§11 P8). Every refusal must land as a notification
  printing the command, the desktop staying up and still taking keys. Once,
  `systemctl is-system-running` runs for real: read-only, reversible by construction.

Persistence runs against throwaway XDG roots; nothing here touches the user's real state dir
or issues a real power command.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import nhsd.tmux_wrapper as tmux_wrapper
from nhsd import __main__ as nhsd_main
from nhsd.app import NhsdApp
from nhsd.services.launcher import POWER_ACTIONS, ProcessState, power_argv
from nhsd.services.session import SessionService
from nhsd.settings import default_config
from nhsd.shell import actions
from nhsd.shell.panel import SessionButton
from nhsd.shell.workspace import SESSION_CHOICES, WorkspaceScreen, power_confirmation_text
from nhsd.tmux_wrapper import inside_tmux, tmux_available, wrapper_argv
from nhsd.widgets.dialog import ChoiceScreen, ConfirmScreen
from tests.helpers import XDGTestCase, wait_until

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TmuxWrapperTest(unittest.TestCase):
    """§7 mitigation 1: `exec tmux new-session -A -s nhsd -- nhsd`, exactly, when it applies."""

    def test_wrapper_argv_is_the_mitigation_verbatim(self):
        argv = wrapper_argv(["--debug", "--config", "/tmp/x.json"], python="/venv/bin/python")
        self.assertEqual(
            argv,
            [
                "tmux", "new-session", "-A", "-s", "nhsd", "--",
                "/venv/bin/python", "-m", "nhsd", "--debug", "--config", "/tmp/x.json",
            ],
        )

    def test_the_session_name_is_the_documented_one(self):
        # §7 names it; `-A` resumes by it; a second name would be a second desktop.
        self.assertEqual(
            wrapper_argv([])[:6], ["tmux", "new-session", "-A", "-s", "nhsd", "--"]
        )

    def test_tmux_sees_the_desktop_flags_after_the_separator(self):
        # `--` is what keeps `--debug` from being parsed by tmux: options end, argv continues.
        argv = wrapper_argv(["--help"])
        tail = argv[argv.index("--") + 1 :]
        self.assertEqual(tail, [sys.executable, "-m", "nhsd", "--help"])

    def test_the_desktop_command_is_this_interpreter_not_a_path_lookup(self):
        # §14 consequence 9: wrapper and desktop must never disagree about the interpreter,
        # and inside a tmux session the pane's PATH is the *server's* environment, not ours.
        argv = wrapper_argv([])
        self.assertEqual(argv[argv.index("--") + 1], sys.executable)
        self.assertEqual(argv[argv.index("--") + 2 : argv.index("--") + 4], ["-m", "nhsd"])

    def test_inside_tmux_is_the_env_gate(self):
        self.assertFalse(inside_tmux({}))
        self.assertFalse(inside_tmux({"TMUX": ""}))
        self.assertTrue(inside_tmux({"TMUX": "/tmp/tmux-1000/default,1234,0"}))

    def test_tmux_available_probes_the_real_path(self):
        with mock.patch("nhsd.tmux_wrapper.shutil.which", return_value="/usr/bin/tmux"):
            self.assertTrue(tmux_available())
        with mock.patch("nhsd.tmux_wrapper.shutil.which", return_value=None):
            self.assertFalse(tmux_available())

    def run_wrapper(self, args=(), *, which="/usr/bin/tmux", tmux_env=None, exec_error=None):
        """Drive `tmux_wrapper.main` with exec and the desktop both mocked.

        The exec stub raises `SystemExit` afterwards because the real `os.execvp` never
        returns: execution that reaches the desktop call after a *successful* exec would be
        a second nhsd, which is exactly the bug the shape prevents. The stub's exit code
        comes back as `code`; a fall-through path returns the desktop mock's own code.
        """
        env = dict(os.environ)
        env.pop("TMUX", None)
        if tmux_env is not None:
            env["TMUX"] = tmux_env
        execed: list[tuple[str, list[str]]] = []

        def _exec(file, argv):
            if exec_error is not None:
                raise exec_error
            execed.append((file, list(argv)))
            raise SystemExit(0)

        with mock.patch.dict(os.environ, env, clear=True), mock.patch(
            "nhsd.tmux_wrapper.shutil.which", return_value=which
        ), mock.patch("nhsd.tmux_wrapper.os.execvp", side_effect=_exec), mock.patch(
            "nhsd.__main__.main", return_value=7
        ) as desktop:
            try:
                code = tmux_wrapper.main(list(args))
            except SystemExit as exit_request:
                code = exit_request.code
        return code, execed, desktop

    def test_wrapper_replaces_the_process_when_tmux_exists(self):
        code, execed, desktop = self.run_wrapper(["--debug"])
        self.assertEqual(code, 0, "the exec 'exits' by replacing the image")
        self.assertEqual(execed, [("tmux", wrapper_argv(["--debug"]))])
        self.assertFalse(desktop.called, "when tmux takes over, the desktop is tmux's business")

    def test_wrapper_runs_the_desktop_directly_inside_tmux(self):
        # §7's no-nesting gate, headless half: TMUX set means the wrapper never names tmux.
        code, execed, desktop = self.run_wrapper(["--config", "/x.json"], tmux_env="/tmp/s,1,0")
        self.assertEqual(execed, [])
        desktop.assert_called_once_with(["--config", "/x.json"])
        self.assertEqual(code, 7)

    def test_wrapper_runs_the_desktop_directly_when_tmux_is_absent(self):
        # The graceful half (§6): no tmux is a supported environment, not an error.
        code, execed, desktop = self.run_wrapper(["--debug"], which=None)
        self.assertEqual(execed, [])
        desktop.assert_called_once_with(["--debug"])
        self.assertEqual(code, 7)

    def test_wrapper_falls_through_when_the_exec_itself_fails(self):
        # tmux vanished between the check and execvp: run the desktop, never die on the wrapper.
        code, _execed, desktop = self.run_wrapper([], exec_error=OSError("gone"))
        self.assertTrue(desktop.called)
        self.assertEqual(code, 7)

    def test_wrapper_fallback_starts_a_real_interpreter_path_to_a_clean_exit(self):
        # End-to-end through the fallback branch with nothing of nhsd's own mocked: a PATH
        # whose only entry is an empty temp directory means "no tmux", and `--version` then
        # takes the same `main` hand-off, exiting before any UI. This proves the direct-run
        # wiring on a real interpreter and deliberately never touches a live tmux server.
        # Full boot-to-restore survival is the pty harness's P8 section, not headless ground.
        with tempfile.TemporaryDirectory(prefix="nhsd-wrap-") as tmp:
            env = {
                "HOME": tmp,
                "PATH": tmp,  # no tmux findable here, which is exactly the branch under test
                "PYTHONPATH": str(PROJECT_ROOT),
            }
            result = subprocess.run(
                [sys.executable, "-m", "nhsd.tmux_wrapper", "--version"],
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
                cwd=tmp,  # PYTHONPATH carries the package; cwd stays out of it
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("nhsd", result.stdout)


class RestartWiringTest(XDGTestCase):
    """main(): exit + re-exec — the restart flag is the only thing a normal run adds.

    XDGTestCase: `main()` sets up the rotating cache log, so even the mocked-app runs get a
    throwaway HOME — nothing here may touch the user's real `~/.cache/nhsd` (§9/§6, same rule
    the P7 session tests hold)."""

    def test_main_reexecs_when_the_app_asked_for_restart(self):
        with mock.patch("nhsd.app.NhsdApp") as app_class, mock.patch(
            "nhsd.__main__.os.execv"
        ) as execv:
            app_class.return_value.restart_requested = True
            code = nhsd_main.main(["--debug", "--config", "/tmp/other.json"])
        self.assertEqual(code, 3, "reached only because the mocked exec 'returned'")
        self.assertEqual(execv.call_args[0][0], sys.executable)
        self.assertEqual(
            execv.call_args[0][1],
            [sys.executable, "-m", "nhsd", "--debug", "--config", "/tmp/other.json"],
            "flags survive the restart exactly as the P0 CLI promises",
        )

    def test_main_does_not_exec_on_a_normal_quit(self):
        # The flag is identity-checked: a truthy mock is NOT a restart request, and neither is
        # an absent one — every exit that did not ask keeps the old goodbye.
        with mock.patch("nhsd.app.NhsdApp"), mock.patch("nhsd.__main__.os.execv") as execv:
            self.assertEqual(nhsd_main.main([]), 0)
        self.assertFalse(execv.called)
        with mock.patch("nhsd.app.NhsdApp") as app_class, mock.patch(
            "nhsd.__main__.os.execv"
        ) as execv:
            app_class.return_value.restart_requested = False
            self.assertEqual(nhsd_main.main([]), 0)
        self.assertFalse(execv.called)

    def test_main_reexecs_with_the_original_argv_not_a_reconstruction(self):
        saved = sys.argv
        try:
            sys.argv = ["nhsd", "--debug"]
            with mock.patch("nhsd.app.NhsdApp") as app_class, mock.patch(
                "nhsd.__main__.os.execv"
            ) as execv:
                app_class.return_value.restart_requested = True
                nhsd_main.main(None)
            self.assertEqual(execv.call_args[0][1], [sys.executable, "-m", "nhsd", "--debug"])
        finally:
            sys.argv = saved


class PowerArgvTest(unittest.TestCase):
    """§11 P8 gate 1 (headless half): the exact `loginctl`/`systemctl` argv lists."""

    def test_each_action_is_a_pinned_argv_list(self):
        self.assertEqual(POWER_ACTIONS["suspend"], ("loginctl", "suspend"))
        self.assertEqual(POWER_ACTIONS["reboot"], ("systemctl", "reboot"))
        self.assertEqual(POWER_ACTIONS["poweroff"], ("systemctl", "poweroff"))

    def test_power_argv_returns_the_same_tuple_and_rejects_strangers(self):
        for action, argv in POWER_ACTIONS.items():
            self.assertEqual(power_argv(action), argv)
        with self.assertRaises(ValueError):
            power_argv("power off now")  # ids come from SESSION_CHOICES; anything else is a bug

    def test_the_menu_offers_exactly_restart_plus_the_argv_table(self):
        values = [value for value, _key, _label in SESSION_CHOICES]
        self.assertEqual(values[0], "restart", "enter picks the affirmative; restart leads")
        self.assertEqual(set(values[1:]), set(POWER_ACTIONS))

    def test_no_power_argv_is_a_shell_string(self):
        # §9 in table form: two tokens, no metacharacters, nothing to interpolate *into*.
        for argv in POWER_ACTIONS.values():
            self.assertEqual(len(argv), 2)
            for token in argv:
                self.assertNotIn(" ", token)
                for banned in ("|", ";", "&", ">", "$", "`", "*"):
                    self.assertNotIn(banned, token)


class PowerConfirmationTextTest(unittest.TestCase):
    """§7's explicit requirement, testable as words: the dialog names the machine."""

    def test_every_machine_action_names_the_host(self):
        for action in POWER_ACTIONS:
            title, question = power_confirmation_text(action, "sbc-four")
            self.assertIn("sbc-four", title, action)
            self.assertIn("sbc-four", question, action)

    def test_reboot_and_poweroff_say_what_dies(self):
        _, reboot_q = power_confirmation_text("reboot", "box")
        _, off_q = power_confirmation_text("poweroff", "box")
        for text in (reboot_q, off_q):
            self.assertIn("SSH session", text, "the §7 reason these ask first")
        suspend_title, suspend_q = power_confirmation_text("suspend", "box")
        self.assertIn("Suspend box?", suspend_title)
        self.assertIn("nothing is lost", suspend_q, "sleep is not a quit and must not read like one")

    def test_an_empty_hostname_still_names_something(self):
        title, _ = power_confirmation_text("reboot", "")
        self.assertIn("this host", title, "a blank name must not make the dialog say nothing")


def desktop_env(root: Path, bin_dir: Path, log: Path) -> dict[str, str]:
    """Throwaway XDG roots (P7's shape) plus the scripted-PATH dir the power tests prepend."""
    return {
        "HOME": str(root / "home"),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CONFIG_DIRS": str(root / "etc" / "xdg"),
        "PATH": f"{bin_dir}:{os.defpath}:/usr/bin:/bin",
        "FAKE_LOG": str(log),
        "TERM": "xterm",
    }


class DesktopSurvivalTest(unittest.IsolatedAsyncioTestCase):
    """The menu, the restart, and the machine actions — against the real app and real children."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="nhsd-survival-test-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "home").mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "fake-calls.log"
        patcher = mock.patch.dict("os.environ", desktop_env(self.root, self.bin, self.log))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.session_path = self.root / "state" / "nhsd" / "session.json"

    def fake(self, name: str, body: str) -> Path:
        """A scripted PATH binary. Test fixture only — nhsd itself never builds a shell line."""
        script = self.bin / name
        script.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        script.chmod(0o755)
        return script

    async def _boot(self) -> tuple[NhsdApp, object]:
        config = default_config()
        config.shell.show_clock = False
        app = NhsdApp(config)
        app.session_service = SessionService(self.session_path)
        context = app.run_test(size=self.size)
        pilot = await context.__aenter__()
        self.context = context
        self.addAsyncCleanup(self._close, context)
        await pilot.pause()
        app._survival_pilot = pilot
        return app, pilot

    @staticmethod
    async def _close(context) -> None:
        try:
            await context.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    async def _menu(self, pilot) -> None:
        await pilot.press("ctrl+delete")
        await pilot.pause()

    async def _wait_note(self, app: NhsdApp, needle: str) -> str:
        """Poll *through the pilot* until the power notification lands (§8: no raw sleeps)."""
        pilot = app._survival_pilot
        found = await wait_until(
            lambda: any(
                needle in note.body
                for note in app.screen.notify_service.recent()
                if note.source == "power"
            ),
            pilot,
            timeout=8.0,
        )
        self.assertTrue(found, f"no power notification mentioning {needle!r}")
        return next(
            note.body
            for note in app.screen.notify_service.recent()
            if note.source == "power" and needle in note.body
        )

    # -- the door -------------------------------------------------------------------

    async def test_the_menu_opens_from_the_key_and_the_panel_button(self):
        app, pilot = await self._boot()
        await self._menu(pilot)
        self.assertIsInstance(app.screen, ChoiceScreen)
        self.assertEqual(
            [value for value, _key, _label in app.screen.options],
            ["restart", "suspend", "reboot", "poweroff"],
        )
        await pilot.press("escape")
        await pilot.pause()
        self.assertIsInstance(app.screen, WorkspaceScreen)
        button = app.screen.query_one(SessionButton)
        await pilot.mouse_down(button)
        await pilot.pause()
        self.assertIsInstance(app.screen, ChoiceScreen,
                              "the top panel's `⏻` opens the same door (relocated 2026-12-03)")

    async def test_the_session_menu_says_it_once_and_says_it_plain(self):
        """§11 P23 item B: the dialog's four text surfaces carry no duplicated composition.

        The sweep found the description repeating the safety model in three near-identical
        "machine" clauses while the footer re-listed every option label, lower-cased, under
        the row that had just shown the same keys and labels. The contract now: one concise
        description, the option row as the only key list, and a footer that says only what
        the row cannot. Asserted on the *rendered Static contents* — not a screenshot, and
        not only on constructor arguments (compose is where composition happens).
        """
        app, pilot = await self._boot()
        await self._menu(pilot)
        menu = app.screen
        self.assertIsInstance(menu, ChoiceScreen)
        from rich.text import Text

        surfaces = [Text.from_markup(str(static.content)).plain
                    for static in menu.query("#choice-box > Static")]
        self.assertEqual(len(surfaces), 4, "title, description, option row, footer")
        title, description, row, footer = surfaces
        self.assertIn("Session", title)
        self.assertEqual(
            description,
            "Restart the desktop or request a machine power action. Power actions require "
            "individual confirmation and never use privilege escalation.",
        )
        for _value, key, label in SESSION_CHOICES:
            self.assertIn(f"{key} {label}", row, "the row is the key list")
        self.assertEqual(footer, "1-4 or letter picks · enter restarts · esc cancels")
        # The redundancy, pinned away: the footer must not re-list a full option label
        # (that was the composition defect), and the description is pinned byte-exact above.
        for _value, _key, label in SESSION_CHOICES:
            self.assertNotIn(label.lower(), footer, f"footer re-lists {label!r}")
        await pilot.press("escape")
        await pilot.pause()
        self.assertIsInstance(app.screen, WorkspaceScreen, "esc still cancels untouched")

    async def test_the_chord_works_whatever_holds_focus(self):
        # §0 P6/P7's lesson re-armed for P8's key: the three focus sinks the desktop actually
        # has each get a chance to eat it — TextArea (editor), Input (terminal), and the
        # DataTable that really did swallow the workspace chords on a live wire.
        app, pilot = await self._boot()
        await app.screen.context.open_app("editor")
        await pilot.pause()
        await pilot.press("ctrl+delete")
        await pilot.pause()
        self.assertIsInstance(app.screen, ChoiceScreen, "a focused TextArea must not eat the chord")
        await pilot.press("escape")
        await pilot.pause()
        await app.screen.context.open_app("terminal")
        self.assertTrue(
            await wait_until(lambda: app.screen.window_manager.count == 2, pilot, timeout=8.0)
        )
        await pilot.press("ctrl+delete")
        await pilot.pause()
        self.assertIsInstance(app.screen, ChoiceScreen, "nor the terminal's Input")

    # -- restart --------------------------------------------------------------------

    async def test_restart_saves_once_through_the_existing_quit_path_and_arms_reexec(self):
        app, pilot = await self._boot()
        await app.screen.context.open_app("files")
        await pilot.pause()
        await self._menu(pilot)
        await pilot.press("1")  # the affirmative: restart
        self.assertTrue(app.restart_requested, "the restart gesture arms the re-exec")
        self.assertTrue(
            await wait_until(lambda: not app.is_running, pilot, timeout=8.0),
            "restart *is* the quit path, run once",
        )
        # The save lands on the unmount teardown, which `__aexit__` finishes (P7's own `_quit`
        # helper does the same dance — the file is written *during* shutdown, not after it).
        await self._close(self.context)
        self.assertTrue(self.session_path.is_file(), "the session save is the standard one (§11 P7)")
        saved = json.loads(self.session_path.read_text(encoding="utf-8"))
        self.assertEqual([w["app"] for w in saved["windows"]], ["files"])

    async def test_a_plain_quit_never_arms_a_restart(self):
        # The flag is the *only* mechanism added: `q` stays `q` (§14: logout means exit nhsd).
        app, pilot = await self._boot()
        app.screen.focus()
        await pilot.pause()
        await pilot.press("q")
        await pilot.pause()
        self.assertFalse(app.restart_requested)

    async def test_the_veto_can_stop_a_restart_and_unarms_it(self):
        path = self.root / "home" / "big.txt"
        path.write_text("x" * 400, encoding="utf-8")
        app, pilot = await self._boot()
        await app.screen.context.open_app("editor")
        await pilot.pause()
        view = app.screen.window_manager.active.content
        view.open_path(path)
        self.assertTrue(await wait_until(lambda: view.opens == 1, pilot, timeout=8.0))
        view.area.text = "y" * 400
        view.dirty = True
        with mock.patch("nhsd.apps.editor.view.SESSION_TEXT_CAP", 128):
            await self._menu(pilot)
            await pilot.press("1")  # restart — and the desktop must ask first
            await pilot.pause()
            self.assertTrue(app.restart_requested)
            self.assertIsInstance(
                app.screen, ConfirmScreen,
                "an unsaveable dirty buffer stops a restart exactly like a quit",
            )
            await pilot.press("n")
            await pilot.pause()
            self.assertFalse(app.restart_requested, "'stay' means stay: re-exec disarmed")
            self.assertTrue(app.is_running)
            self.assertIsInstance(app.screen, WorkspaceScreen)

    async def test_the_veto_answered_yes_lets_the_restart_stand(self):
        path = self.root / "home" / "big.txt"
        path.write_text("x" * 400, encoding="utf-8")
        app, pilot = await self._boot()
        await app.screen.context.open_app("editor")
        await pilot.pause()
        view = app.screen.window_manager.active.content
        view.open_path(path)
        self.assertTrue(await wait_until(lambda: view.opens == 1, pilot, timeout=8.0))
        view.area.text = "y" * 400
        view.dirty = True
        with mock.patch("nhsd.apps.editor.view.SESSION_TEXT_CAP", 128):
            await self._menu(pilot)
            await pilot.press("1")
            await pilot.pause()
            await pilot.press("y")
            self.assertTrue(
                await wait_until(lambda: not app.is_running, pilot, timeout=8.0)
            )
            await self._close(self.context)
        self.assertTrue(app.restart_requested, "quit-any-way is still a restart when asked as one")
        saved = json.loads(self.session_path.read_text(encoding="utf-8"))
        self.assertTrue(saved["windows"][0]["app_state"]["oversize"])

    # -- machine actions ---------------------------------------------------------------

    async def test_a_refused_reboot_prints_the_command_and_keeps_the_desktop_taking_keys(self):
        # §11 P8: "a refusal path that cannot fail is not a gate" — so the refusal is forced.
        self.fake(
            "systemctl",
            'printf "%s\\n" "$@" >> "$FAKE_LOG"\n'
            'echo "Interactive authentication required." >&2\n'
            "exit 1",
        )
        app, pilot = await self._boot()
        await self._menu(pilot)
        await pilot.press("3")  # reboot
        await pilot.pause()
        self.assertIsInstance(app.screen, ConfirmScreen)
        workspace = app.screen_stack[0]  # the dialog is modal; the screen under it owns system
        self.assertIn(workspace.system.hostname, app.screen._title, "the dialog names the machine")
        await pilot.press("y")
        body = await self._wait_note(app, "run this yourself: systemctl reboot")
        self.assertIn("refused", body)
        logged = self.log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(logged, ["reboot"], "argv arrived as a list: one argument, verbatim")
        # Desktop up, keys live, no retry: the very next keystroke opens a window.
        # C2 retarget (named): the About rail is freed (R1); the surviving terminal chord is
        # the desktop's window door, and the claim — keys reach the desktop after the refusal —
        # is asserted on it unchanged.
        self.assertTrue(app.is_running)
        await pilot.press("ctrl+t")
        await pilot.pause()
        self.assertTrue(
            any(r.app_id == "terminal" for r in app.screen.window_manager.records),
            "the desktop still opens windows from the keyboard after the refusal",
        )

    async def test_an_unfindable_command_still_prints_the_command(self):
        # The §9 "not on PATH" branch, forced deterministically: glibc keeps searching PATH
        # past an unexecutable file (measured — a chmod-644 `loginctl` let the *real* one run),
        # so the honest no-loginctl world is an empty PATH. The answer is still the printed
        # command — not a crash, not a password, not a retry.
        app, pilot = await self._boot()
        os.environ["PATH"] = ""  # child env is read at spawn: nothing is findable anywhere
        await self._menu(pilot)
        await pilot.press("2")  # suspend
        await pilot.pause()
        await pilot.press("y")
        body = await self._wait_note(app, "run this yourself: loginctl suspend")
        self.assertIn("command not found", body)
        self.assertTrue(app.is_running)

    async def test_an_accepted_action_reports_what_was_sent(self):
        self.fake("systemctl", 'printf "%s\\n" "$@" >> "$FAKE_LOG"\nexit 0')
        app, pilot = await self._boot()
        await self._menu(pilot)
        await pilot.press("3")
        await pilot.pause()
        await pilot.press("y")
        body = await self._wait_note(app, "sent to the machine")
        self.assertIn("systemctl reboot", body)
        self.assertEqual(self.log.read_text(encoding="utf-8").splitlines(), ["reboot"])
        self.assertTrue(app.is_running, "a queued job is not a reason to take the UI away")

    async def test_cancelling_the_confirmation_sends_nothing(self):
        self.fake("systemctl", 'echo called >> "$FAKE_LOG"')
        app, pilot = await self._boot()
        await self._menu(pilot)
        await pilot.press("4")
        await pilot.pause()
        self.assertIsInstance(app.screen, ConfirmScreen)
        await pilot.press("n")
        await pilot.pause()
        self.assertIsInstance(app.screen, WorkspaceScreen)
        await pilot.pause(0.4)
        self.assertFalse(self.log.exists(), "no answer, no argv, no child process (§7)")

    async def test_cancel_at_the_menu_sends_nothing(self):
        app, pilot = await self._boot()
        await self._menu(pilot)
        await pilot.press("escape")
        await pilot.pause()
        self.assertFalse(any(n.source == "power" for n in app.screen.notify_service.history))

    # -- the real binary, read-only ----------------------------------------------------

    async def test_the_argv_reaches_the_real_systemctl_once_read_only(self):
        """One real run of the plumbing (§11 P8's testing note), on a command that changes nothing."""
        if shutil.which("systemctl") is None:
            self.skipTest("no systemd on this host — the reversible probe is not available")
        app, pilot = await self._boot()
        launch = await app.screen.launcher.launch(["systemctl", "is-system-running"], title="probe")
        self.assertTrue(await app.screen.launcher.await_exit(launch, timeout=10.0))
        self.assertIsNotNone(launch.exit_code, "the real binary ran and exited; rc tells the story")
        self.assertIsNot(launch.state, ProcessState.FAILED)
        self.assertTrue("".join(launch.stdout).strip(), "is-system-running answers with a state word")

    # -- docs that must not drift --------------------------------------------------------

    def test_readme_keeps_the_survival_docs(self):
        # §11 P8: the README already documented the manual command and the client keepalive;
        # the wrapper adds to them and the gate says *verify, don't rewrite* — so verify.
        readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("ServerAliveInterval 30", readme)
        self.assertIn("ServerAliveCountMax 3", readme)
        self.assertIn("tmux new-session -A -s nhsd", readme)
        self.assertIn("nhsd-tmux", readme, "the delivered wrapper is a documented command")

    def test_help_documents_the_session_chord(self):
        """§7: nothing reachable only by an undiscoverable key.

        C4 retarget (named): `KEY_HELP` is `shell/actions.py:table()` — the derivation moved with
        the overlay retired, and this pin reads it the way the Help window renders it. The
        assertion is the same one P8 landed.
        """
        keys = {key for key, _label in actions.table(NhsdApp, WorkspaceScreen)}
        self.assertIn("ctrl+delete", keys, "§7: nothing reachable only by an undiscoverable key")

    def test_nhsd_tmux_is_a_declared_door(self):
        import tomllib

        data = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(data["project"]["scripts"].get("nhsd-tmux"), "nhsd.tmux_wrapper:main")
        self.assertEqual(len(data["project"]["dependencies"]), 2, "and the stack stayed two")


__all__ = []  # the module is tests; nothing to export
