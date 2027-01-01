"""§11 P13 — the notification tray, its modal, and the one signal that drives both.

The gate this file answers, item by item:

* unread count tracks `push`, bounds (eviction) and the read/clear semantics — on the *service*
  (unit-covered in `test_notify.py`) and on the taskbar affordance (here);
* a push with the history closed repaints the tray through the existing `notifications_changed`
  route — no second poll loop, and the count moves before the next clock tick could explain it;
* the history view is a `ModalScreen` (§4), shows severity as text and the bounded entries newest
  first, carries P7's boot-restored notifications, and its `a`/`c`/`enter` semantics are the ones
  `NotifyService` documents;
* focus behaves (§4: modal open, modal pop restores);
* the 80×24 floor works and 79×23 refuses cleanly like every other surface;
* and the tray adds **no `set_interval` anywhere** — asserted from the source, §8's batch rule.

Nothing here sleeps on wall-clock timing beyond `pilot.pause()` turns; the clock interval is 1 s
and every assertion lands inside a few 0.01 s pauses, so a repaint proven here cannot have been
caused by a tick.
"""

from __future__ import annotations

import ast
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.screen import ModalScreen
from textual.widgets import ListView, Static

from nhsd.app import NhsdApp
from nhsd.services.notify import Severity
from nhsd.services.session import SessionService
from nhsd.settings import default_config
from nhsd.shell.taskbar import Taskbar, TrayButton
from nhsd.shell.toosmall import TooSmallScreen
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.notifications import (
    READ_MARKER,
    TRAY_HINTS,
    UNREAD_MARKER,
    NotificationHistoryScreen,
)
from tests.helpers import PROJECT_ROOT, wait_until


class TrayDesktopTest(unittest.IsolatedAsyncioTestCase):
    """A real desktop at the supported floor; `NhsdApp` with everything the shell builds itself."""

    size = (80, 24)

    async def asyncSetUp(self) -> None:
        config = default_config()
        config.notify.history_limit = 5  # a bound small enough to evict inside a test
        self.app = NhsdApp(config)
        self._context = self.app.run_test(size=self.size)
        self.pilot = await self._context.__aenter__()
        self.addAsyncCleanup(self._close)
        await self.pilot.pause()
        self.workspace: WorkspaceScreen = self.app.screen
        self.service = self.workspace.notify_service
        self.taskbar = self.workspace.query_one(Taskbar)
        self.tray = self.taskbar.query_one(TrayButton)

    async def _close(self) -> None:
        try:
            await self._context.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - cleanup of a torn-down app is best effort
            pass

    def tray_text(self) -> str:
        return str(self.tray.content).strip()

    async def open_tray(self) -> NotificationHistoryScreen:
        # C2 retarget (named): R3 freed the `ctrl+b` chord; the taskbar `▲ n` chip's click —
        # `on_tray_button_clicked` → `action_show_notifications` — is the door that stays, so
        # the harness opens the tray through the message the real click posts. The palette entry
        # is C3's work and is deliberately not used here.
        self.tray.post_message(TrayButton.Clicked())
        await self.pilot.pause()
        assert isinstance(self.app.screen, NotificationHistoryScreen), (
            f"the tray door did not open the history ({self.app.screen!r})"
        )
        return self.app.screen

    # -- the affordance ---------------------------------------------------------------

    async def test_the_tray_starts_at_zero_unread(self):
        """The zero state is stated, not hidden: the affordance never moves when clean."""
        self.assertEqual(self.tray_text(), "△ 0")

    async def test_a_push_with_the_history_closed_repaints_the_tray(self):
        """Gate 3: the *existing signal route* updates the tray — not a tick.

        The clock interval is 1 s (`shell.clock_seconds`) and the panel tick counts itself;
        this assertion lands while `workspace.ticks` has not moved at all.
        """
        ticks_before = self.workspace.ticks
        self.service.push("df", "exited with code 1", "warning", source="launcher")
        await self.pilot.pause(0.05)
        self.assertEqual(self.tray_text(), "▲ 1")
        self.assertEqual(self.workspace.ticks, ticks_before, "a tick, not the signal, did the work")

    async def test_unread_count_follows_bounds_eviction_and_reads(self):
        notes = [self.service.push(f"n{index}") for index in range(8)]
        await self.pilot.pause(0.05)
        self.assertEqual(len(self.service.history), 5)
        self.assertEqual(self.service.unread_count, 5, "eviction evicts unread flags too")
        self.assertEqual(self.tray_text(), "▲ 5")
        self.service.mark_read(notes[7])
        await self.pilot.pause(0.05)
        self.assertEqual(self.tray_text(), "▲ 4")

    async def test_the_tray_is_a_modal_screen_over_the_desktop(self):
        """§4: true overlays are `ModalScreen`s, so the WM's modal focus rules apply."""
        screen = await self.open_tray()
        self.assertIsInstance(screen, ModalScreen)
        self.assertIsInstance(self.workspace, WorkspaceScreen)
        self.assertIs(self.app.screen, screen)
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, WorkspaceScreen)

    async def test_no_modal_is_stackable_by_re_pressing_the_door(self):
        # C2 retarget (named): was "re-pressing the chord" (ctrl+b); R3 freed it. The guard
        # itself is unchanged — one modal, not two, when the door is asked twice.
        await self.open_tray()
        await self.open_tray()
        stack = [type(s).__name__ for s in self.app.screen_stack]
        self.assertEqual(stack.count("NotificationHistoryScreen"), 1, stack)
        await self.pilot.press("escape")
        await self.pilot.pause()

    # -- the history view ---------------------------------------------------------------

    async def test_rows_are_bounded_newest_first_with_severity_as_text(self):
        self.service.push("old", "oldest body", Severity.INFO, source="theme")
        self.service.push("mid", "body mid", "warning", source="files")
        self.service.push("new", "body new", "error", source="launcher")
        for index in range(6):  # limit 5: these evict everything above but keep the newest
            self.service.push(f"f{index}", f"detail {index}", "info", source="test")
        screen = await self.open_tray()
        listing = screen.query_one(ListView)
        rows = [str(child.content).strip() for child in listing.query(Static)]
        self.assertEqual(len(rows), 5, "the view shows the bounded history, the whole bound")
        joined = "\n".join(rows)
        self.assertIn("detail 5", joined, "bodies ride the row, not just titles (§11 P13)")
        self.assertIn("(test)", joined, "the source is part of what is available")
        self.assertNotIn("body new", joined, "evicted means gone from the tray too")
        # Titles are marked up as `[b]title[/b]`; matching the *tagged* title dodges substring
        # collisions with the style names themselves ("bold red" contains "old", measured).
        self.assertEqual(
            [next(index for index, row in enumerate(rows) if f"[b]f{needle}[/b]" in row)
             for needle in (5, 4, 3, 2, 1)],
            [0, 1, 2, 3, 4],
            "newest first across the whole bounded list",
        )
        # Severity reads as a *word*, not only through colour (§6).
        for row in rows:
            self.assertIn("info", row)

    async def test_read_and_unread_markers_are_visible_states(self):
        note = self.service.push("a", severity="warning")
        screen = await self.open_tray()
        rows = "\n".join(str(child.content) for child in screen.query_one(ListView).query(Static))
        self.assertIn(UNREAD_MARKER, rows)
        await self.pilot.press("a")  # all read
        await self.pilot.pause()
        rows = "\n".join(str(child.content) for child in screen.query_one(ListView).query(Static))
        self.assertIn(READ_MARKER, rows)
        self.assertNotIn(UNREAD_MARKER, rows)
        self.assertEqual(self.tray_text(), "△ 0")
        self.assertFalse(self.service.is_unread(note))

    async def test_enter_marks_the_highlighted_row_read(self):
        self.service.push("first")
        self.service.push("second")
        screen = await self.open_tray()
        listing = screen.query_one(ListView)
        self.assertEqual(listing.index, 0, "the modal opens with its list focused (§4)")
        await self.pilot.press("enter")
        await self.pilot.pause()
        self.assertEqual(self.service.unread_count, 1, "one row entered marks exactly one row")

    async def test_clear_empties_the_view_and_the_tray_and_keeps_the_door_open(self):
        self.service.push("a", "gone soon", "warning")
        screen = await self.open_tray()
        await self.pilot.press("c")
        await self.pilot.pause()
        self.assertEqual(self.service.history, ())
        self.assertEqual(self.service.unread_count, 0)
        self.assertEqual(self.tray_text(), "△ 0")
        listing = screen.query_one(ListView)
        rows = "\n".join(str(child.content) for child in screen.query(Static))
        self.assertIn("History is empty", rows)
        self.assertFalse(listing.display)
        # A notification arriving *after* a clear is counted again — clearing cannot swallow it.
        self.service.push("b", severity="error")
        await self.pilot.pause()
        self.assertEqual(self.tray_text(), "▲ 1")
        self.assertTrue(listing.display)

    async def test_a_push_while_the_view_is_open_lands_without_reopening_it(self):
        """Same signal, second consumer: live row *and* live tray count in one delivery (§8)."""
        screen = await self.open_tray()
        self.service.push("late", "arrived while open", "error", source="clipboard")
        await self.pilot.pause(0.05)
        rows = "\n".join(str(child.content) for child in screen.query(Static))
        self.assertIn("arrived while open", rows)
        self.assertIn("late", rows)
        self.assertEqual(self.tray_text(), "▲ 1")
        self.assertIsInstance(self.app.screen, NotificationHistoryScreen)

    async def test_empty_history_states_itself_and_esc_still_closes(self):
        screen = await self.open_tray()
        self.assertIn("History is empty", "\n".join(
            str(child.content) for child in screen.query(Static)
        ))
        self.assertIn(TRAY_HINTS, "\n".join(str(child.content) for child in screen.query(Static)))
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, WorkspaceScreen)

    async def test_the_view_unsubscribes_when_it_goes(self):
        screen = await self.open_tray()
        await self.pilot.press("escape")
        await self.pilot.pause()
        # A push after close must not reach the dead screen's callback (it would repaint nothing
        # *into* a pruned DOM); the observable proof is no traceback and a live tray.
        self.service.push("after", severity="error")
        await self.pilot.pause(0.05)
        self.assertEqual(self.tray_text(), "▲ 1")

    async def test_the_mouse_path_opens_the_same_modal(self):
        """§7 courtesy: the click exists, and since C2 (R3) it IS the tray's door — the click
        calls exactly the action the freed `ctrl+b` chord used to reach.

        `MouseDown` alone opens the modal (the button posts on press, like `SessionButton`), so
        the matching release is landed after the close — the pilot resolves the target widget
        against the *current* screen, and while the modal is up the chip lives under it.
        """
        await self.pilot.mouse_down(TrayButton, offset=(2, 0))
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, NotificationHistoryScreen)
        await self.pilot.press("escape")
        await self.pilot.pause()
        await self.pilot.mouse_up(TrayButton, offset=(2, 0))
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, WorkspaceScreen)

    # -- focus (§4: modal pop restores) ----------------------------------------------------

    async def test_focus_returns_to_the_window_widget_after_close(self):
        await self.workspace.context.open_app("files")
        self.assertTrue(
            await wait_until(lambda: self.workspace.window_manager.count == 1, self.pilot)
        )
        await self.pilot.pause()
        before = self.app.focused
        self.assertIsNotNone(before, "the files window should hold the keyboard")
        await self.open_tray()
        self.assertIsNot(self.app.focused, before)
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertIs(self.app.focused, before, "modal pop must hand the keyboard back (§4)")

    # -- P7 boot notifications ride the same tray --------------------------------------

    async def test_boot_restored_notifications_appear_in_the_tray(self):
        """No parallel channel: `Session` warnings pushed at restore are history entries."""
        with tempfile.TemporaryDirectory(prefix="nhsd-tray-session-") as tmp:
            root = Path(tmp)
            state = root / "state" / "nhsd"
            state.mkdir(parents=True)
            session_file = state / "session.json"
            session_file.write_text('{"version": 1, ', encoding="utf-8")  # torn file
            app = NhsdApp(default_config())
            app.session_service = SessionService(session_file)
            async with app.run_test(size=(100, 30)) as pilot:
                await pilot.pause()
                desktop: WorkspaceScreen = app.screen
                self.assertTrue(
                    await wait_until(
                        lambda: desktop.notify_service.unread_count > 0, pilot, timeout=3.0
                    ),
                    "the session warning never reached the notification service",
                )
                taskbar = desktop.query_one(Taskbar)
                self.assertEqual(
                    str(taskbar.query_one(TrayButton).content).strip(),
                    f"▲ {desktop.notify_service.unread_count}",
                    "the tray counted the boot notifications through the same signal",
                )
                # C2 retarget (named): the tray door is the chip's click (R3 freed `ctrl+b`).
                desktop.query_one(Taskbar).query_one(TrayButton).post_message(TrayButton.Clicked())
                await pilot.pause()
                self.assertIsInstance(app.screen, NotificationHistoryScreen)
                rows = "\n".join(str(child.content) for child in app.screen.query(Static))
                self.assertIn("Session", rows, "P7's boot notification must ride this tray (P13 gate)")
                self.assertIn("invalid JSON", rows)
                await pilot.press("escape")
                await pilot.pause()
                self.assertIsInstance(app.screen, WorkspaceScreen)

    # -- sizes and the floor ------------------------------------------------------------

    async def test_tray_opens_at_the_supported_floor(self):
        """The floor pair: at exactly 80×24 the modal and its box lay out and close cleanly."""
        screen = await self.open_tray()
        box = screen.query_one("#tray-box")
        self.assertGreater(box.region.height, 5)
        self.assertGreater(box.region.width, 40)
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, WorkspaceScreen)

    async def test_nothing_opens_below_the_floor(self):
        """79×23 shows `TooSmallScreen`, where no desktop surface — including the tray — mounts."""
        app = NhsdApp()
        async with app.run_test(size=(79, 23)) as pilot:
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)
            # C2 retarget (named): the chord pressed below the floor is `ctrl+t` — a rail that
            # SURVIVED R1 — because the point was never ctrl+b itself but "no desktop surface
            # mounts under the floor"; the same proof, on a key the desktop still binds.
            await pilot.press("ctrl+t")
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)
            self.assertNotIn(
                "NotificationHistoryScreen",
                [type(s).__name__ for s in app.screen_stack],
            )


class ToastRoutingTest(unittest.IsolatedAsyncioTestCase):
    """POLISH-1 item 3, on the real desktop: a popup the user sees is an entry the tray keeps.

    The chunk closed a two-route display surface. `NotifyService.push` recorded and the shell's
    bridge painted; `App.notify` painted and forgot — which is how the owner found the
    broken-theme warning gone the moment its six seconds were up (`app.py`'s config-warning loop,
    measured on this tree before the fix: popup shown, history empty). `shell/workspace.py`'s
    `ToastHistory` is now the ONE seam: `notify` paints and records, `display_toast` is the
    bridge's paint-only door, and `NotifyService.record` is the verb that keeps the entry without
    asking for a second popup.

    Everything here runs the real `NhsdApp` through `run_test`, because the rule is about the
    mounted desktop: the history is the screen's service, the chip is the taskbar's, and the
    popup is the app's. The list stays in memory and dies with the restart, exactly as P13 ruled;
    nothing here persists, plays a sound, binds a key or reads a config field.
    """

    size = (80, 24)

    async def _boot(self, config=None, **kwargs) -> None:
        self.app = NhsdApp(config, **kwargs) if config is not None else NhsdApp(**kwargs)
        context = self.app.run_test(size=self.size)
        self.pilot = await context.__aenter__()
        self.addAsyncCleanup(self._close, context)
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.service = self.workspace.notify_service
        self.tray = self.workspace.query_one(Taskbar).query_one(TrayButton)

    @staticmethod
    async def _close(context) -> None:
        try:
            await context.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app is best effort
            pass

    def tray_text(self) -> str:
        return str(self.tray.content).strip()

    async def test_a_toast_always_lands_in_history(self):
        """The pin the ruling asked for: `App.notify` on the mounted desktop is never paint-only."""
        await self._boot()
        self.assertEqual(self.tray_text(), "△ 0", "the desktop boots with nothing kept")
        self.app.notify("copied 12 bytes", title="Clipboard", severity="warning", markup=False)
        await self.pilot.pause(0.05)
        note = self.service.history[-1]
        self.assertEqual(
            (note.title, note.body, note.severity.value, note.source),
            ("Clipboard", "copied 12 bytes", "warning", "toast"),
            "the popup did not become a history entry, or arrived with the wrong shape",
        )
        self.assertEqual(len(self.app._notifications), 1, "one popup, not one per route")
        self.assertEqual(self.tray_text(), "▲ 1", "the chip counts a routed toast like a pushed one")

    async def test_a_push_is_recorded_once_and_painted_once(self):
        """The other half: the bridge must not feed its own popup back through the seam."""
        await self._boot()
        self.service.push("Tiling", "over capacity", "warning", source="tiling")
        await self.pilot.pause(0.05)
        self.assertEqual(
            [note.body for note in self.service.history].count("over capacity"), 1,
            "the same notification entered the history twice",
        )
        self.assertEqual(len(self.app._notifications), 1, "the same notification painted twice")
        self.assertEqual(self.tray_text(), "▲ 1")

    async def test_the_history_panel_shows_a_routed_toast(self):
        """The user-visible half: what the popup said is readable in the tray afterwards."""
        from textual.widgets import ListView, Static

        await self._boot()
        self.app.notify("no such model", title="Editor", severity="error", markup=False)
        await self.pilot.pause(0.05)
        self.tray.post_message(TrayButton.Clicked())
        await self.pilot.pause()
        screen = self.app.screen
        self.assertIsInstance(screen, NotificationHistoryScreen, "the tray door did not open")
        rows = "\n".join(str(child.content) for child in screen.query_one(ListView).query(Static))
        self.assertIn("[b]Editor[/b]", rows, "the routed toast has no row")
        self.assertIn("no such model", rows)
        self.assertIn("(toast)", rows, "the row does not say which route kept it")
        self.assertIn("error", rows, "severity is a word on the row (§6)")

    async def test_the_broken_theme_warning_lands_in_history(self):
        """The owner-reported site, pinned at its own door.

        `NhsdApp.on_mount` runs while the workspace screen is already on the stack but before its
        own mount hands out a `DesktopContext`, so this is the one case the seam cannot serve
        through §3's hand — and the reason `_toast_history` also reads the screen's service.
        """
        from nhsd.settings import validate

        config, warnings = validate({"theme": {"name": ""}})
        self.assertTrue(warnings, "the broken-theme case stopped producing a config warning")
        # The tuple is `__main__.py`'s hand at boot (`config_warnings=tuple(service.warnings)`);
        # the test passes it the same way the launch script does.
        await self._boot(config, config_warnings=tuple(warnings))
        bodies = [note.body for note in self.service.history]
        self.assertIn(warnings[0], bodies, f"the popup was shown and forgotten: {bodies}")
        self.assertEqual(self.service.history[0].source, "toast")
        self.assertEqual(self.tray_text(), f"▲ {len(self.service.history)}", "the chip counted them")

    async def test_a_popup_without_a_service_still_paints(self):
        """The fallback leg, kept honest: no desktop on the stack means paint-only, never a crash.

        `ToastHistory.notify` records only when a `NotifyService` is reachable. An app whose
        screens hold none is the standalone case every app's `_report` fallback was written for;
        the popup must still appear, and no history may be invented for it.
        """
        await self._boot()
        workspace, saved = self.workspace, self.workspace.notify_service
        workspace.notify_service = None
        workspace.context.notify = None  # §3's hand is the seam's first lookup
        try:
            self.app.notify("paint only", title="Standalone", severity="warning", markup=False)
            await self.pilot.pause(0.05)
        finally:
            workspace.notify_service = saved
            workspace.context.notify = saved
        self.assertEqual(len(self.app._notifications), 1, "the popup disappeared with the service")
        self.assertEqual(self.service.history, (), "a toast invented a history entry")


class TrayNoExtraTimerTest(unittest.TestCase):
    """§8 / §11 P13 gate 5: one tick drives the panel; the tray adds *no* interval of its own."""

    def test_the_tray_surfaces_contain_no_set_interval(self):
        offenders: list[str] = []
        for relative in (
            "nhsd/shell/taskbar.py",
            "nhsd/widgets/notifications.py",
            "nhsd/services/notify.py",
        ):
            path = PROJECT_ROOT / relative
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"set_interval", "set_repeating_timer"}
                ):
                    offenders.append(f"{relative}:{node.lineno}")
        self.assertEqual(offenders, [], "the tray grew a poll loop (§8 batch rule)")

    def test_the_desktop_still_holds_exactly_the_two_shipped_intervals(self):
        """The clock and the sweep — named, counted, and unchanged by P13."""
        path = PROJECT_ROOT / "nhsd" / "shell" / "workspace.py"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        names = [
            keyword.value.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "set_interval"
            for keyword in node.keywords
            if keyword.arg == "name"
        ]
        self.assertEqual(sorted(names), ["nhsd-clock", "nhsd-system"])


class TraySeverityMappingTest(unittest.TestCase):
    """The three levels paint rows differently *and* word themselves (§6: reads without colour)."""

    def test_rows_word_every_severity(self):
        from nhsd.services.notify import Notification
        from nhsd.widgets.notifications import notification_row

        for severity in Severity:
            note = Notification(
                id=1, title="t", body="b", severity=severity, source="s", at=1_700_000_000.0
            )
            row = notification_row(note, unread=True)
            self.assertIn(severity.value, row)

    def test_markup_characters_in_data_cannot_style_a_row(self):
        """§9: the view escapes; a title holding "[b]" stays inert text."""
        from nhsd.services.notify import Notification
        from nhsd.widgets.notifications import notification_row

        note = Notification(
            id=1, title="[b]naughty[/b]", body="x", severity=Severity.ERROR, source="", at=0.0
        )
        row = notification_row(note, unread=True)
        self.assertIn("\\[b]naughty\\[/b]", row)  # Rich's escape shape (P2 addendum)
        self.assertNotIn("[b]naughty[/b]", row)


if __name__ == "__main__":
    unittest.main()
