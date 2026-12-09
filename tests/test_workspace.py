"""Headless shell tests using Textual's own harness (§0: run_test, size defaulting to 80x24).

`StartupTest`…`SignalHandlerTest` are the P0/P1 surface; the classes at the bottom are P2's: the apps
and the launcher wired into the desktop, and §11's p95 reaction-time gate.
"""

from __future__ import annotations

import asyncio
import signal
import time
import unittest
from unittest import mock

from textual.constants import SLOW_THRESHOLD
from textual.events import Resize
from textual.geometry import Size
from textual.keys import _character_to_key
from textual.screen import ModalScreen
from textual.widgets import Input, Static

from nhsd.app import NhsdApp
from nhsd.settings import Config, default_config
from nhsd.shell.panel import DesktopPanel, PanelHints, SessionButton
from nhsd.shell.taskbar import ClockChip, Taskbar, WorkspaceSwitcher
from nhsd.shell.toosmall import TooSmallScreen
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.dialog import PromptScreen
from nhsd.widgets.process import ProcessOutput
from nhsd.wm.window import WindowLayer
from tests.helpers import pid_alive, python_command, wait_until, zombie_count


def resize(pilot, columns: int, rows: int) -> None:
    """Deliver a Resize the same way the driver would (post_message is synchronous dispatch)."""
    pilot.app.post_message(Resize.from_dimensions(Size(columns, rows), None))


# Textual's own character→key-name table, so typing a path exercises the same names the driver
# would deliver ("/" is `slash`, "." is `full_stop`, and so on) rather than guesses.


async def type_line(pilot, text: str) -> None:
    """Type into the focused widget with real key events, not by setting a value."""
    for char in text:
        await pilot.press(_character_to_key(char))


class StartupTest(unittest.IsolatedAsyncioTestCase):
    async def test_minimum_size_starts_on_the_desktop(self):
        app = NhsdApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            self.assertIsInstance(app.screen, WorkspaceScreen)
            self.assertFalse(app.is_too_small)
            self.assertEqual(app.size_actions, [])

    async def test_default_run_test_size_is_our_floor(self):
        # §0: run_test defaults to (80, 24), so the default case exercises the minimum supported terminal.
        app = NhsdApp()
        async with app.run_test() as pilot:
            await pilot.pause()
            self.assertEqual(app.size, Size(80, 24))
            self.assertIsInstance(app.screen, WorkspaceScreen)

    async def test_top_bar_is_separated_from_the_desktop_body(self):
        """Post-P23 refinement: the panel and the tile grid both wear `$panel`; a full row of
        screen background between them (`DesktopPanel`'s `margin-bottom`) keeps the top bar
        reading as a strip. Asserted as regions — layout state, not pixels, the `test_wm.py`
        convention — and the taskbar's row is the same single row it always was."""
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            panel = app.screen.query_one(DesktopPanel)
            layer = app.screen.query_one(WindowLayer)
            taskbar = app.screen.query_one(Taskbar)
            self.assertEqual(panel.region.height, 1, "the strip itself stays one row")
            self.assertEqual(layer.region.y - (panel.region.y + panel.region.height), 1,
                             "exactly one separator row under the top bar")
            self.assertEqual(taskbar.region.height, 1, "the bottom strip took nothing from it")

    async def test_smaller_terminal_shows_only_the_too_small_state(self):
        app = NhsdApp()
        async with app.run_test(size=(79, 23)) as pilot:
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)
            self.assertTrue(app.is_too_small)
            names = [type(screen).__name__ for screen in app.screen_stack]
            self.assertEqual(names, ["WorkspaceScreen", "TooSmallScreen"])

    async def test_shell_proves_it_is_running(self):
        app = NhsdApp()
        async with app.run_test() as pilot:
            await pilot.pause()
            self.assertIsInstance(app.query_one(DesktopPanel), DesktopPanel)
            self.assertIsInstance(app.query_one(Taskbar), Taskbar)
            # P1 replaced the P0 placeholder body with the real window layer (§4).
            self.assertIsInstance(app.query_one("#window-layer", WindowLayer), WindowLayer)


class SizeGateTest(unittest.IsolatedAsyncioTestCase):
    async def test_growing_past_the_floor_restores_the_desktop(self):
        app = NhsdApp()
        async with app.run_test(size=(79, 23)) as pilot:
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)
            resize(pilot, 100, 30)
            await pilot.pause()
            self.assertIsInstance(app.screen, WorkspaceScreen)
            self.assertEqual(app.size_actions, ["push", "pop"])

    async def test_shrinking_pushes_the_too_small_state(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            resize(pilot, 79, 23)
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)
            self.assertEqual(app.size_actions, ["push"])

    async def test_drag_resizes_on_one_side_never_thrash(self):
        app = NhsdApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            for columns, rows in [(119, 40), (110, 39), (95, 30), (80, 24), (81, 40)]:
                resize(pilot, columns, rows)
                await pilot.pause()
            self.assertEqual(app.size_actions, [])
            for columns, rows in [(79, 40), (60, 30), (10, 10), (79, 23)]:
                resize(pilot, columns, rows)
                await pilot.pause()
            self.assertEqual(app.size_actions, ["push"])
            self.assertEqual(len(app.screen_stack), 2)
            for columns, rows in [(100, 30), (120, 40), (80, 24)]:
                resize(pilot, columns, rows)
                await pilot.pause()
            self.assertEqual(app.size_actions, ["push", "pop"])
            self.assertEqual(len(app.screen_stack), 1)

    async def test_each_axis_is_independent(self):
        app = NhsdApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            resize(pilot, 79, 24)  # narrow but tall
            await pilot.pause()
            self.assertTrue(app.is_too_small)
            resize(pilot, 80, 23)  # wide but short
            await pilot.pause()
            self.assertEqual(app.size_actions, ["push"])  # no second push
            self.assertTrue(app.is_too_small)

    async def test_custom_floor_above_the_minimum_is_honoured(self):
        config = default_config()
        config.terminal.min_cols = 100
        app = NhsdApp(config)
        async with app.run_test(size=(90, 30)) as pilot:
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)

    async def test_desktop_state_survives_a_round_trip(self):
        # A 1 s clock could otherwise tick between the write and the read — under full-suite load
        # that is a real race, so the state marker is parked for the duration of this test.
        config = default_config()
        config.shell.clock_seconds = 600.0
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            workspace = app.screen
            workspace.ticks = 7
            resize(pilot, 60, 20)
            await pilot.pause()
            resize(pilot, 100, 30)
            await pilot.pause()
            self.assertIs(app.screen, workspace)
            self.assertEqual(app.screen.ticks, 7)
            self.assertTrue(app.query("#window-layer"))


class ClockTest(unittest.IsolatedAsyncioTestCase):
    """Post-P23 enhancement: the clock moved from the top panel to the taskbar's bottom-right,
    riding the one existing `nhsd-clock` interval. These tests retarget with it — the cadence,
    the pause-behind-`TooSmallScreen` and the diff-before-update discipline are the same
    assertions they always were, aimed at the strip that now paints the time."""

    async def test_clock_ticks_and_updates_the_taskbar_clock(self):
        config = default_config()
        config.shell.clock_seconds = 0.01
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause(0.1)
            self.assertGreater(app.screen.ticks, 0)
            clock = app.query_one(ClockChip)
            self.assertGreaterEqual(clock.updates, 1, "the chip painted a time on mount")
            self.assertRegex(clock.build_text(), r"^\d{2}:\d{2}:\d{2}$")

    async def test_clock_is_paused_while_covered(self):
        config = default_config()
        config.shell.clock_seconds = 0.01
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause(0.05)
            workspace = app.screen
            self.assertGreater(workspace.ticks, 0)  # the clock was running
            resize(pilot, 60, 20)
            await pilot.pause(0.05)  # let the push and ScreenSuspend settle before measuring
            self.assertIsInstance(app.screen, TooSmallScreen)
            covered = workspace.ticks
            await pilot.pause(0.15)
            self.assertEqual(
                workspace.ticks,
                covered,
                "the desktop clock must not keep ticking behind the too-small screen (§8)",
            )

    async def test_clock_sits_at_the_bottom_right(self):
        app = NhsdApp(default_config())  # `show_clock` defaults on
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            taskbar = app.query_one(Taskbar)
            clock = taskbar.query_one(ClockChip)
            strip = taskbar.region
            self.assertIs(taskbar.children[-1], clock, "the clock is the row's last affordance")
            self.assertEqual(clock.region.y, strip.y)  # one row, no wrap
            self.assertEqual(clock.region.x + clock.region.width, strip.x + strip.width - 1,
                             "flush to the strip's right-hand padding")

    async def test_show_clock_off_composes_no_chip(self):
        # `shell.show_clock` kept its meaning when the clock moved — same key, same restart-only
        # applies-tag, now gating the taskbar chip instead of the panel text.
        config = default_config()
        config.shell.show_clock = False
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            self.assertIsNone(app.query_one(Taskbar).clock)
            self.assertFalse(list(app.query(ClockChip)))

    async def test_repeated_refresh_with_unchanged_text_writes_once(self):
        config = default_config()
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            panel = app.query_one(DesktopPanel)
            # The panel's text is constant while the clock ticks: the time left this row in the
            # post-P23 enhancement, so unchanged text — the panel's real steady state now —
            # writes exactly once.
            panel.refresh_text()
            panel.refresh_text()
            panel.refresh_text()
            self.assertEqual(panel.updates, 1)

    async def test_changed_text_does_write(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            clock = app.query_one(ClockChip)
            # Normalise the clock to a fixed value so nothing here depends on wall-clock seconds.
            # The mock moved with the render: this is `ClockChip.build_text`'s own strftime.
            with mock.patch("nhsd.shell.taskbar.time.strftime", return_value="00:00:00"):
                clock.refresh_text()
                start = clock.updates
                clock.refresh_text()
                self.assertEqual(clock.updates, start, "identical text must not write again")
            with mock.patch("nhsd.shell.taskbar.time.strftime", return_value="00:00:01"):
                clock.refresh_text()
                self.assertEqual(clock.updates, start + 1, "changed text must write once")


class QuitTest(unittest.IsolatedAsyncioTestCase):
    async def test_q_exits_cleanly(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            self.assertTrue(app.is_running)
            await pilot.press("q")
            await pilot.pause()
            self.assertFalse(app.is_running)

    async def test_q_works_from_the_too_small_state(self):
        app = NhsdApp()
        async with app.run_test(size=(70, 20)) as pilot:
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)
            await pilot.press("q")
            await pilot.pause()
            self.assertFalse(app.is_running)


class WarningTest(unittest.IsolatedAsyncioTestCase):
    async def test_config_warnings_are_notified_without_markup(self):
        app = NhsdApp(config_warnings=('[weird] path /tmp/a.json: invalid JSON',))
        app.notify = mock.Mock()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.notify.assert_called_once()
            args, kwargs = app.notify.call_args
            self.assertEqual(args[0], '[weird] path /tmp/a.json: invalid JSON')
            self.assertFalse(kwargs["markup"])
            self.assertEqual(kwargs["severity"], "warning")

    async def test_no_warnings_means_no_notification(self):
        app = NhsdApp()
        app.notify = mock.Mock()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.notify.assert_not_called()

    async def test_panel_no_longer_names_the_config_source(self):
        # 2026-12-03 relocation (owner decision, architecture/development-notes.md): the
        # ` cfg …` text was replaced at the row's right end by the session door. The fact is
        # not lost — About's report carries the source (`build_report(config_source=…)`,
        # pinned by `test_apps.py::test_config_source_replaces_the_default_path`) and the
        # Control Panel status line prints where settings save
        # (`apps/settings/view.py:_status_text`). The hint line no longer paints it.
        app = NhsdApp(config_source="/tmp/somewhere/config.json")
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            text = app.query_one(PanelHints).build_text()
            self.assertNotIn("/tmp/somewhere/config.json", text)
            self.assertNotIn("cfg:", text)

    async def test_panel_session_door_takes_the_config_texts_position(self):
        # The relocated door is the panel's far-right child — where `cfg …` used to end the
        # line — and it opens the same menu (`test_survival.py`'s click pin); the old test's
        # subject ("defaults only" wording) left the hint line with the cfg text.
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            panel = app.query_one(DesktopPanel)
            children = list(panel.children)
            self.assertIs(children[-1], panel.query_one(SessionButton),
                          "the session door is the row's rightmost child")
            self.assertNotIn("defaults only", app.query_one(PanelHints).build_text())

    async def test_debug_flag_is_visible_in_the_shell(self):
        app = NhsdApp(debug=True)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            self.assertIn("debug", app.query_one(PanelHints).build_text())


class SignalHandlerTest(unittest.IsolatedAsyncioTestCase):
    """§7: a dropped SSH session must not leave the terminal in raw mode."""

    async def test_hup_and_term_are_intercepted_while_running(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            self.assertIn(signal.SIGHUP, app._signal_handlers)
            self.assertIn(signal.SIGTERM, app._signal_handlers)

    async def test_handlers_are_released_on_exit(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            self.assertTrue(app._signal_handlers)
            await pilot.press("q")
            await pilot.pause()
        self.assertEqual(app._signal_handlers, [])


class TitleTest(unittest.TestCase):
    def test_application_identity(self):
        self.assertEqual(NhsdApp.TITLE, "nhsd")
        # The subtitle names the delivered phase (it has moved P0 → P3 → P6 → P7 → P8 as phases
        # landed); "desktop" is the part that must never regress.
        self.assertIn("desktop", NhsdApp.SUB_TITLE.lower())
        self.assertIn("P8", NhsdApp.SUB_TITLE)

    def test_palette_is_enabled_from_p3(self):
        """§11 P3: the palette *is* enabled from P3 and the app-level provider set stays exactly
        the registry's (`tests/test_applications_palette.py::ProviderRegistrationTest`). C3 named
        retarget (docstring only, the assertion unchanged): "its only provider" was true at app
        level before C3 and is still true there (R8); what changed is the screen level — see the
        §14 amendment row in `architecture/README.md`."""
        self.assertTrue(NhsdApp.ENABLE_COMMAND_PALETTE)

    def test_default_config_is_used_when_none_passed(self):
        app = NhsdApp()
        self.assertIsInstance(app.config, Config)
        self.assertEqual(app.config.terminal.min_cols, 80)


class AppWindowTest(unittest.IsolatedAsyncioTestCase):
    """§11 P2: the first real applications, opened from the desktop itself.

    C2 ruling R1 retargets every door in this class by name: the launch rails are freed, so
    the desktop's own half of "opened from the desktop" is now the `open_app` action (the same
    door the palette and the tiles drive); the freed chords are asserted inert where the class
    once pressed them — same windows, same assertions, one layer nearer the mechanism."""

    async def test_about_opens_and_the_freed_ctrl_a_is_inert(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+a")  # R1: the rail is gone — ctrl+a opens nothing
            await pilot.pause()
            self.assertEqual(app.screen.window_manager.records, ())
            await app.screen.action_open_app("about")
            await pilot.pause()
            records = app.screen.window_manager.records
            self.assertEqual([record.title for record in records], ["About nhsd"])
            self.assertEqual(app.screen.window_manager.active, records[0])

    async def test_all_three_apps_coexist_at_the_supported_floor(self):
        """§11 P1/P2: three windows plus panel and taskbar must still fit at exactly 80x24.
        C2 retarget: opened through the desktop's action, the doors the freed keys used to be."""
        app = NhsdApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            for app_id in ("about", "system", "files"):
                await app.screen.action_open_app(app_id)
                await pilot.pause()
            manager = app.screen.window_manager
            self.assertEqual(len(manager.records), 3)
            self.assertEqual(
                sorted(record.title for record in manager.records),
                ["About nhsd", "Files", "System"],
            )
            for record in manager.records:
                self.assertGreaterEqual(record.cols, 1)
                self.assertGreaterEqual(record.rows, 1)
                self.assertLessEqual(record.y + record.rows, 24 - 2)  # panel + taskbar stay visible

    async def test_opening_the_same_app_twice_focuses_the_existing_window(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await app.screen.action_open_app("about")
            await pilot.pause()
            first = app.screen.window_manager.records[0]
            await app.screen.action_open_app("system")  # another window on top
            await pilot.pause()
            await app.screen.action_open_app("about")
            await pilot.pause()
            manager = app.screen.window_manager
            self.assertEqual(len(manager.records), 2, "the about app opened a second window")
            self.assertEqual(manager.active.id, first.id)
            # Raised to the top of the DOM z-stack (§4).
            layer = app.screen.query_one(WindowLayer)
            self.assertIs(layer.children[-1], first.widget)

    async def test_closing_an_app_window_lets_it_open_again(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await app.screen.action_open_app("about")
            await pilot.pause()
            first_id = app.screen.window_manager.records[0].id
            await pilot.press("ctrl+w")  # still the desktop's own close chord (unchanged by C2)
            await pilot.pause()
            self.assertEqual(app.screen.window_manager.records, ())
            await app.screen.action_open_app("about")
            await pilot.pause()
            self.assertNotEqual(app.screen.window_manager.records[0].id, first_id)

    async def test_an_unknown_app_id_notifies_instead_of_crashing(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            record = await app.screen.action_open_app("no-such-app")
            await pilot.pause()
            self.assertIsNone(record)
            self.assertEqual(app.screen.window_manager.records, ())
            history = app.screen.notify_service.history
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0].severity.value, "warning")


class RunCommandTest(unittest.IsolatedAsyncioTestCase):
    """§11 P2 gate: launch a real process, survive it, and leave nothing behind."""

    async def test_ctrl_r_opens_a_prompt_and_escape_cancels_it(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+r")
            await pilot.pause()
            self.assertIsInstance(app.screen, ModalScreen)
            self.assertIsInstance(app.screen.query_one(Input), Input)
            await pilot.press("escape")
            await pilot.pause()
            self.assertIsInstance(app.screen, WorkspaceScreen)
            self.assertEqual(app.screen.window_manager.records, ())
            self.assertEqual(app.screen.notify_service.history, (), "a cancel is not an event")

    async def test_typing_q_in_the_prompt_writes_a_letter_and_does_not_quit(self):
        """The 8.2.8 behaviour widgets/dialog.py claims on its own docstring (§7 keys)."""
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press("ctrl+r")
            await pilot.pause()
            await type_line(pilot, "quit")
            await pilot.pause()
            self.assertTrue(app.is_running, "q in the prompt quit the desktop")
            self.assertEqual(app.screen.query_one(Input).value, "quit")
            await pilot.press("escape")
            await pilot.pause()

    async def test_a_typed_command_opens_a_window_showing_its_output(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+r")
            await pilot.pause()
            await type_line(pilot, "echo hello")
            await pilot.press("enter")
            workspace = app.screen
            self.assertTrue(
                await wait_until(lambda: len(workspace.window_manager.records) == 1, pilot),
                "the command never produced a window",
            )
            record = workspace.window_manager.records[0]
            self.assertEqual(record.title, "echo output")
            view = record.content
            self.assertIsInstance(view, ProcessOutput)
            self.assertTrue(
                await wait_until(lambda: view.writes >= 1, pilot), "output never reached the window"
            )
            # The child ran and exited while the desktop kept owning the terminal.
            self.assertTrue(
                await wait_until(lambda: not view.launch.alive, pilot), "the child never exited"
            )
            self.assertIn("exit 0", workspace.query_one("#process-status", Static).content)

    async def test_the_desktop_survives_the_child_exiting(self):
        """§11 P2: a child must not be able to take the desktop with it."""
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            workspace = app.screen
            launch = await workspace.launcher.launch(python_command("print('bye')"))
            content = ProcessOutput(launch, workspace.launcher, workspace.config.launcher)
            await workspace.window_manager.open(content, title=content.window_title)
            await pilot.pause()
            pid = launch.pid
            self.assertTrue(await workspace.launcher.await_exit(launch))
            await pilot.pause()
            self.assertTrue(app.is_running)
            self.assertIsInstance(app.screen, WorkspaceScreen)
            self.assertEqual(len(workspace.window_manager.records), 1)
            # The window still has its content, and the desktop still responds to keys.
            self.assertFalse(launch.alive)
            self.assertEqual(workspace.window_manager.records[0].content, content)
            await pilot.press("tab")
            await pilot.pause()
            self.assertTrue(app.is_running)
            self.assertFalse(pid_alive(pid), "the exited child is still a live process")

    async def test_a_failing_command_notifies_and_still_opens_a_window(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+r")
            await pilot.pause()
            await type_line(pilot, "nhsd-no-such-command")
            await pilot.press("enter")
            workspace = app.screen
            self.assertTrue(
                await wait_until(lambda: len(workspace.window_manager.records) == 1, pilot)
            )
            self.assertTrue(
                await wait_until(lambda: len(workspace.notify_service.history) == 1, pilot),
                "a failed launch must be visible, not only logged (§5)",
            )
            note = workspace.notify_service.history[0]
            self.assertEqual(note.severity.value, "error")
            self.assertIn("command not found", note.body)
            self.assertIn("command not found", workspace.query_one("#process-status", Static).content)

    async def test_closing_the_output_window_releases_the_finished_launch(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+r")
            await pilot.pause()
            await type_line(pilot, "echo done")
            await pilot.press("enter")
            workspace = app.screen
            self.assertTrue(await wait_until(lambda: len(workspace.window_manager.records) == 1, pilot))
            launch = workspace.window_manager.records[0].content.launch
            self.assertTrue(await workspace.launcher.await_exit(launch))
            await pilot.press("ctrl+w")
            await pilot.pause()
            self.assertIsNone(workspace.launcher.get(launch.id))

    async def test_quitting_the_desktop_leaves_no_child_running(self):
        """§7/§11: nothing we started may outlive us — the SSH session is the user's again."""
        before = zombie_count()
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            launch = await app.screen.launcher.launch(
                python_command("import time; time.sleep(600)")
            )
            pid = launch.pid
            self.assertTrue(pid_alive(pid))
            await pilot.press("q")
            await pilot.pause()
            self.assertFalse(app.is_running)
        # The app's loop is gone by now, so this waits on the test's own loop, not the pilot's.
        # SIGKILL is issued synchronously from `on_unmount`; the *reap* belongs to asyncio's per-child
        # watcher thread, which finishes a moment later — waiting for it is the difference between
        # testing "no leak" and testing a race.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if not pid_alive(pid) and zombie_count() == before:
                break
            await asyncio.sleep(0.05)
        self.assertFalse(pid_alive(pid), f"pid {pid} outlived the desktop")
        self.assertEqual(zombie_count() - before, 0, "the child was left as a zombie (§11 P2 gate)")


class ResponsivenessTest(unittest.IsolatedAsyncioTestCase):
    """§8's rule as a gate: the loop must keep reacting while background work runs.

    `SLOW_THRESHOLD` is Textual's own "this is slow" number (500 ms), so the assertion is made
    against the framework's definition of a stalled UI rather than an invented one.
    """

    entries = 6000

    @classmethod
    def setUpClass(cls) -> None:
        import tempfile
        from pathlib import Path

        cls._tmp = tempfile.TemporaryDirectory(prefix="nhsd-p95-")
        cls.root = Path(cls._tmp.name)
        for index in range(cls.entries):
            (cls.root / f"entry-{index}").write_text("", encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    async def sample_reaction_time(self, pilot, seconds: float) -> list[float]:
        """Overshoot per tick of a 10 ms interval: what the loop actually cost us in latency."""
        drift: list[float] = []
        interval = 0.01
        due = time.perf_counter() + interval

        def tick() -> None:
            nonlocal due
            now = time.perf_counter()
            drift.append(max(0.0, (now - due) * 1000.0))
            due = now + interval

        timer = pilot.app.set_interval(interval, tick, name="p95-sampler")
        ticks_needed = int(seconds / interval)
        while len(drift) < ticks_needed:
            await pilot.pause(0.05)
        timer.stop()
        return drift

    async def test_p95_reaction_time_stays_under_the_slow_threshold_during_a_scan(self):
        config = default_config()
        config.shell.show_clock = False
        app = NhsdApp(config)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            workspace = app.screen
            scan = asyncio.create_task(workspace.files.scan(self.root, include_hidden=True))
            drift = await self.sample_reaction_time(pilot, 0.5)
            listing = await scan
            self.assertTrue(listing.ok)
            self.assertGreater(listing.seen, 100, "the fixture directory was not scanned")
            drift.sort()
            p95 = drift[min(len(drift) - 1, int(len(drift) * 0.95))]
            self.assertGreater(len(drift), 20, "too few samples to say anything about p95")
            self.assertLess(
                p95,
                SLOW_THRESHOLD,
                f"p95 reaction time {p95:.0f} ms during a background scan (§8/§11 P2 gate)",
            )

    async def test_the_sampler_actually_notices_a_blocked_loop(self):
        """A gate that cannot fail is not a gate: block the loop deliberately and watch it see it."""
        config = default_config()
        config.shell.show_clock = False
        app = NhsdApp(config)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            drift: list[float] = []
            interval = 0.01
            due = time.perf_counter() + interval

            def tick() -> None:
                nonlocal due
                now = time.perf_counter()
                drift.append(max(0.0, (now - due) * 1000.0))
                due = now + interval
                if len(drift) == 5:
                    time.sleep(SLOW_THRESHOLD / 1000.0 + 0.2)  # the bug this test exists to catch

            timer = pilot.app.set_interval(interval, tick, name="p95-control")
            while len(drift) < 25:
                await pilot.pause(0.05)
            timer.stop()
            self.assertGreater(
                max(drift),
                SLOW_THRESHOLD,
                "the measurement is too weak to prove the p95 gate means anything",
            )


class WorkspaceSwitcherTest(unittest.IsolatedAsyncioTestCase):
    """Post-P23 enhancement (2026-12-01): the taskbar's workspace switcher — the discovery half.

    The feature worked all along (`ctrl+pageup`/`ctrl+pagedown`, owner-verified on solaris); what
    was missing was that nothing *showed* it. These tests pin the promises the widget exists to
    keep: one entry per workspace at every supported count, the current workspace readable
    without colour, the click landing on the keyboard's own action, an empty workspace never
    vanishing, and the two settings (`workspace.*`) taking effect live. The no-timer rule needs no
    test here — `taskbar.py` is a `TRAY_SURFACES` member of
    `tests/test_architecture.py::NotificationLayeringTest.test_the_tray_surfaces_add_no_poll_loops`,
    and a planted `set_interval` in this file's widgets fails that guard already shipped.
    """

    @staticmethod
    def _switcher(app):
        return app.query_one(Taskbar).switcher

    @staticmethod
    def _labels(switcher):
        return [str(button.label) for button in switcher._buttons]

    async def test_one_entry_per_workspace_at_every_supported_count(self):
        for count in (1, 2, 3, 4):
            with self.subTest(count=count):
                config = default_config()
                config.shell.workspaces = count
                app = NhsdApp(config)
                async with app.run_test(size=(100, 30)) as pilot:
                    await pilot.pause()
                    switcher = self._switcher(app)
                    self.assertEqual(len(switcher._buttons), count)
                    self.assertEqual(
                        self._labels(switcher),
                    [f"[{i + 1}]" if i == 0 else f" {i + 1} " for i in range(count)],
                    )

    async def test_a_window_opened_on_another_workspace_keeps_the_entry_count(self):
        """Empty ≠ absent: the entries come from the workspace *count*, never from windows. The
        established fact this guards: opening an app on workspace 2 places it there — and a hidden
        workspace's number is still painted and still a door back."""
        config = default_config()
        config.shell.workspaces = 2
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await app.screen.action_open_app("about")
            await pilot.pause()
            app.screen.action_switch_workspace(1)  # ws 2 is empty now
            await pilot.pause()
            switcher = self._switcher(app)
            self.assertEqual(len(switcher._buttons), 2)
            self.assertEqual(self._labels(switcher), [" 1 ", "[2]"])
            self.assertEqual(app.query_one(Taskbar).window_count(), 0, "the strip shows the empty workspace")
            await pilot.click(switcher._buttons[0])
            await pilot.pause()
            self.assertEqual(app.screen.window_manager.workspace, 0)
            self.assertEqual(app.query_one(Taskbar).window_count(), 1, "and the window is back with it")

    async def test_a_click_leaves_the_keyboard_where_it_was(self):
        """The chip is a mouse door, not a focus stop — like every other taskbar affordance.
        A framework Button is focusable by default, which would let a click move the keyboard off
        the desktop's tiles/window; `can_focus` is cleared so the WM's `tab` cycle and the app's
        chords keep owning the keyboard after a switch (the house Static-chip behaviour)."""
        app = NhsdApp(default_config())
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            before = app.focused
            self.assertFalse(app.query_one(Taskbar).switcher._buttons[0].can_focus)
            await pilot.click(self._switcher(app)._buttons[1])
            await pilot.pause()
            self.assertIs(app.focused, before, "switching workspace must not move keyboard focus")
            self.assertEqual(app.screen.window_manager.workspace, 1)

    async def test_the_current_workspace_is_marked_without_colour(self):
        """The bracket is the second signal, guaranteed whatever colours the user pairs — the
        fixed reason is the SSH wire: a colour-only marker can arrive unreadable with no
        feedback that it failed. Deliberately unreadable pair here to prove the marker survives
        it, which is also §'s no-contrast-validation rule seen from the other side."""
        config = default_config()
        config.shell.workspaces = 2
        config.workspace.ws2_bg = "red"
        config.workspace.ws2_fg = "red"  # the user's own unreadable choice: allowed, unblocked
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.screen.action_switch_workspace(1)
            await pilot.pause()
            labels = self._labels(self._switcher(app))
            self.assertTrue(labels[1].startswith("["), "the current entry is bracketed")
            self.assertFalse(labels[0].startswith("["), "and only the current entry is")

    async def test_switching_workspaces_moves_no_chip(self):
        """Regression (owner report, live on solaris, 2026-12-04): the current chip used to render
        `[N]` while its siblings rendered bare `N`, so the selected chip measured two columns
        wider and every chip after it changed place on each switch. Every chip now holds the
        bracket's width (current `[N]`, others ` N ` padded), so switching paints the marker into
        a fixed row. `refresh(layout=True)` forces the remeasurement a live terminal performs —
        pre-fix, the remeasured boxes tracked the selection ([5,3] vs [3,5]) and this test fails;
        post-fix, label and geometry are stable in both states."""
        config = default_config()
        config.shell.workspaces = 2
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            switcher = self._switcher(app)

            async def settle():
                for button in switcher._buttons:
                    button.refresh(layout=True)
                await pilot.pause(0.1)
                return [(button.region.x, button.region.width) for button in switcher._buttons]

            at_one = await settle()
            self.assertEqual(self._labels(switcher), ["[1]", " 2 "])
            app.screen.action_switch_workspace(1)
            await pilot.pause()
            at_two = await settle()
            self.assertEqual(
                [width for _, width in at_two], [width for _, width in at_one],
                "every chip keeps its width when the current workspace changes",
            )
            self.assertEqual(
                at_two, at_one,
                "no chip moves horizontally: the row must not re-layout on a switch",
            )
            self.assertEqual(
                self._labels(switcher), [" 1 ", "[2]"],
                "the marker still separates current from other — only the width was pinned",
            )

    async def test_a_click_switches_through_the_keyboard_path(self):
        """One mechanism, not two: the click runs the *same action* the bindings run."""
        config = default_config()
        config.shell.workspaces = 3
        app = NhsdApp(config)
        calls: list[int] = []
        original = WorkspaceScreen.action_switch_workspace

        def spy(self, index: int) -> None:
            calls.append(index)
            original(self, index)

        with mock.patch.object(WorkspaceScreen, "action_switch_workspace", spy):
            async with app.run_test(size=(100, 30)) as pilot:
                await pilot.pause()
                await pilot.click(self._switcher(app)._buttons[2])
                await pilot.pause()
                self.assertEqual(app.screen.window_manager.workspace, 2)
        self.assertEqual(calls, [2], "the click entered through the binding's own action")

    async def test_a_single_workspace_desktop_offers_no_choice(self):
        """`workspaces=1` renders the widget inert-but-visible: one bracketed `1` — the state it
        tells is true ("there is exactly one, you are on it"), the click does nothing through
        the same WM identity check the keyboard's `alt+1` already obeys, and nothing pretends to
        be a switch. (The report names this as the chosen option: *render inert*, not hide — the
        marker stays honest while §4's `ws n/1` panel logic keeps its silence.)"""
        config = default_config()
        config.shell.workspaces = 1
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            switcher = self._switcher(app)
            self.assertEqual(self._labels(switcher), ["[1]"])
            await pilot.click(switcher._buttons[0])
            await pilot.pause()
            self.assertEqual(app.screen.window_manager.workspace, 0)

    async def test_show_switcher_takes_effect_live(self):
        config = default_config()
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            switcher = self._switcher(app)
            self.assertTrue(switcher.display, "ON by default: the widget is the discovery mechanism")
            config.workspace.show_switcher = False
            app.screen._on_config_changed(config)
            await pilot.pause()
            self.assertFalse(switcher.display)
            config.workspace.show_switcher = True
            app.screen._on_config_changed(config)
            await pilot.pause()
            self.assertTrue(switcher.display)

    async def test_both_workspace_colour_settings_take_effect_live(self):
        from textual.color import Color

        config = default_config()
        config.shell.workspaces = 2
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            first, second = self._switcher(app)._buttons
            self.assertEqual(first.styles.background, Color.parse("ansi_red"))
            self.assertEqual(second.styles.background, Color.parse("ansi_blue"))
            self.assertEqual(
                first.styles.color, Color.parse("ansi_white"),
                "the shipped defaults are readable pairs",
            )
            config.workspace.ws1_bg = "ansi_bright_green"
            config.workspace.ws1_fg = "ansi_black"
            app.screen._on_config_changed(config)
            await pilot.pause()
            self.assertEqual(first.styles.background, Color.parse("ansi_bright_green"))
            self.assertEqual(first.styles.color, Color.parse("ansi_black"))

    async def test_the_grown_count_reaches_the_switcher_live(self):
        """`shell.workspaces` is LIVE (§11 P7) — the switcher must not be the one part that
        misses it: growing the set paints the new numbers without a restart."""
        config = default_config()
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            config.shell.workspaces = 4
            app.screen._on_config_changed(config)
            await pilot.pause()
            self.assertEqual(self._labels(self._switcher(app)), ["[1]", " 2 ", " 3 ", " 4 "])

    async def test_the_switcher_sits_in_the_bottom_right_cluster_at_the_floor(self):
        config = default_config()
        config.shell.workspaces = 4
        app = NhsdApp(config)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            taskbar = app.query_one(Taskbar)
            strip = taskbar.region
            switcher = taskbar.switcher
            self.assertEqual(switcher.region.y, strip.y, "one row, no wrap")
            self.assertLessEqual(
                switcher.region.x + switcher.region.width,
                strip.x + strip.width - 1,
                "inside the row at the §7 floor, with four workspaces",
            )
            self.assertGreater(switcher.region.x, taskbar.tray.region.x, "right cluster, before the clock")
            self.assertLess(switcher.region.x, taskbar.clock.region.x, "the clock still closes the row")


if __name__ == "__main__":
    unittest.main()
