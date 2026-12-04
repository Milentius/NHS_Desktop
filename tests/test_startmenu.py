"""The categorised start menu and its taskbar layout (post-P23 enhancement).

Three shapes, like the feature:

* **`GroupingTest`/`GroupShapeTest`** — `group_apps` is pure data over `AppSpec` records (§3),
  so the categorisation itself is read headless: bucket order, the fallback, deduplication,
  and the real registry.
* **`StartMenuDesktopTest`** — the modal on the live desktop: opening from the `◆ start` chip,
  keyboard navigation of the `OptionList`, `enter` launching through `DesktopContext.open_app`
  (the registry's own door — the window and taskbar prove it was the ordinary path), the same
  answer given by a mouse click on a row (the pilot forwards its synthetic events through
  `Screen._forward_event`, the live hit-test-and-meta path), `esc` and background-click
  dismissal, the answers when a launch refuses, and the menu's behaviour around resizes and
  screens pushed above it (the `NotificationHistoryScreen` convention: it waits underneath).
* **`TaskbarLayoutTest`** — the row as the layout refactor rebalanced it: Start at the
  bottom-left, the tray and the clock closing the bottom-right (the hint line rides the top
  bar's right section now), and every chip holding at the §7 80×24 floor with windows open.

Wall-clock text is never asserted, only fixed by mocking `strftime` (`test_wm.py`'s house
rule); windows for the layout tests are `PlaceholderBody` bodies, like every taskbar test
since P1 — the registered apps are singletons, and opening a real terminal would make a
child process, which is not what a geometry assertion needs.
"""

from __future__ import annotations

import unittest

from textual.events import Resize
from textual.geometry import Size
from textual.widgets import OptionList

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps import AppSpec
from nhsd.settings import default_config
from nhsd.shell.taskbar import (
    BUTTON_WIDTH, ClockChip, StartButton, Taskbar, TrayButton, WindowButtons,
    WorkspaceSwitcher,
)
from nhsd.shell.toosmall import TooSmallScreen
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.startmenu import MenuGroup, StartMenuScreen, group_apps
from tests.helpers import PlaceholderBody, wait_until


def spec(app_id: str, title: str, category: str) -> AppSpec:
    """A synthetic registry line — only the metadata `group_apps` reads matters, and the
    factory is never called (the menu launches through the desktop, not through the spec)."""
    return AppSpec(
        id=app_id,
        title=title,
        category=category,
        glyphs=("x", "▣"),
        factory=lambda context: None,
    )


class GroupingTest(unittest.TestCase):
    def test_registered_apps_land_in_named_buckets_in_registry_order(self):
        groups = group_apps(registry.APPS)
        labels = [group.label for group in groups]
        self.assertIn("Utilities", labels, "the `tools` key gets its display name")
        self.assertIn("System", labels)
        # every registered app appears exactly once — the menu is a view of §3's one list
        ids = [entry.app_id for group in groups for entry in group.entries]
        self.assertEqual(len(ids), len(set(ids)), "no duplicate entries")
        self.assertEqual(set(ids), {app_spec.id for app_spec in registry.APPS})
        # inside a bucket, `APPS` order survives
        registry_order = [app_spec.id for app_spec in registry.APPS]
        for group in groups:
            in_bucket = [app_id for app_id in registry_order if app_id in
                         {entry.app_id for entry in group.entries}]
            self.assertEqual([entry.app_id for entry in group.entries], in_bucket)

    def test_known_category_keys_own_their_buckets(self):
        groups = group_apps([spec("a", "A", "tools"), spec("b", "B", "system")])
        by_label = {group.label: [entry.app_id for entry in group.entries] for group in groups}
        self.assertEqual(by_label["Utilities"], ["a"])
        self.assertEqual(by_label["System"], ["b"])

    def test_missing_blank_and_unknown_categories_fall_back(self):
        groups = group_apps([
            spec("a", "A", ""),
            spec("b", "B", "games"),
            spec("c", "C", "  GAMES  "),  # case and padding do not invent a bucket
            spec("d", "D", "tools"),
        ])
        by_label = {group.label: [entry.app_id for entry in group.entries] for group in groups}
        self.assertEqual(by_label["Other"], ["a", "b", "c"])
        self.assertEqual(by_label["Utilities"], ["d"])
        self.assertEqual([group.label for group in groups], ["Utilities", "Other"],
                         "known buckets first in map order, the fallback last")

    def test_duplicate_ids_appear_once(self):
        # `APPS` cannot hold a duplicate (guarded in test_registry); the menu is a *view*, so
        # handing it a doubled list must still show one row.
        groups = group_apps([spec("a", "A", "tools"), spec("a", "A", "tools")])
        ids = [entry.app_id for group in groups for entry in group.entries]
        self.assertEqual(ids, ["a"])

    def test_empty_registry_is_an_empty_menu_not_an_error(self):
        self.assertEqual(group_apps([]), ())

    def test_labels_reuse_the_palette_glyph_and_title_shape(self):
        target = next(app_spec for app_spec in registry.APPS if app_spec.id == "files")
        groups = group_apps(registry.APPS)
        entries = {entry.app_id: entry.label for group in groups for entry in group.entries}
        self.assertEqual(entries["files"], f"{target.glyphs[1]} {target.title}")

    def test_a_new_registry_category_reaches_the_fallback_not_oblivion(self):
        # the predictability promise: an app whose SPEC invents a category tomorrow is still
        # launchable from the menu today, without touching this module.
        groups = group_apps([spec("x", "X", "graphics"), spec("y", "Y", "tools")])
        self.assertEqual([group.label for group in groups], ["Utilities", "Other"])
        self.assertEqual([entry.app_id for entry in groups[-1].entries], ["x"])


class GroupShapeTest(unittest.TestCase):
    """The dataclass surface `StartMenuScreen` consumes — kept explicit so the screen's
    constructor contract cannot rot into whatever `group_apps` happens to return."""

    def test_groups_are_named_tuples_of_entries(self):
        groups = group_apps([spec("a", "A", "tools"), spec("b", "B", "mystery")])
        self.assertTrue(all(isinstance(group, MenuGroup) for group in groups))
        self.assertEqual(groups[0].entries[0].app_id, "a")
        self.assertEqual(groups[0].entries[0].label, "▣ A")


class StartMenuDesktopBase(unittest.IsolatedAsyncioTestCase):
    size = (100, 30)

    async def asyncSetUp(self) -> None:
        config = default_config()
        config.shell.show_clock = False  # the chip's real strftime has no place in menu tests
        self.app = NhsdApp(config)
        self._ctx = self.app.run_test(size=self.size)
        self.pilot = await self._ctx.__aenter__()
        self.addAsyncCleanup(self._close)
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.assertIsInstance(self.workspace, WorkspaceScreen)

    async def _close(self) -> None:
        await self._ctx.__aexit__(None, None, None)

    def _screen_names(self) -> list:
        return [type(screen).__name__ for screen in self.app.screen_stack]

    async def _open(self) -> StartMenuScreen:
        await self.pilot.mouse_down(StartButton)
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, StartMenuScreen)
        return self.app.screen

    async def _settle_closed(self) -> None:
        settled = await wait_until(
            lambda: not isinstance(self.app.screen, StartMenuScreen), self.pilot
        )
        self.assertTrue(settled, "the menu stayed open past the dismissal")

    async def _select(self, app_id: str) -> None:
        """Walk the cursor to the row by id — never by position arithmetic: the order inside a
        bucket is the registry's, and this test should keep passing when a line is added."""
        menu = await self._open()
        listing = menu.query_one(OptionList)
        steps = 0
        while listing.highlighted_option.id != app_id:
            listing.action_cursor_down()
            steps += 1
            self.assertLess(steps, 20, f"{app_id} is not reachable by down-cursor")
        await self.pilot.press("enter")
        await self._settle_closed()

    async def _wait_for_window(self, app_id: str) -> None:
        launched = await wait_until(
            lambda: any(record.app_id == app_id
                        for record in self.workspace.window_manager.records),
            self.pilot,
        )
        self.assertTrue(launched, "the chosen row opened the app through DesktopContext.open_app")


class StartMenuDesktopTest(StartMenuDesktopBase):
    async def test_the_start_button_opens_and_escape_closes(self):
        await self._open()
        self.assertEqual(self._screen_names().count("StartMenuScreen"), 1)
        await self.pilot.press("escape")
        await self._settle_closed()
        self.assertIsInstance(self.app.screen, WorkspaceScreen)
        self.assertEqual(list(self.workspace.window_manager.records), [],
                         "escape dismissed the menu without launching anything")

    async def test_an_open_menu_is_not_stacked(self):
        await self._open()
        self.workspace.action_show_start_menu()  # a second door while the first is up
        await self.pilot.pause()
        self.assertEqual(self._screen_names().count("StartMenuScreen"), 1)
        await self.pilot.press("escape")
        await self._settle_closed()

    async def test_a_click_outside_the_box_dismisses(self):
        await self._open()
        await self.pilot.click(offset=(80, 2))  # the dimmed desktop, clear of the box
        await self._settle_closed()
        self.assertIsInstance(self.app.screen, WorkspaceScreen)
        self.assertEqual(list(self.workspace.window_manager.records), [],
                         "a dismissal opened nothing")

    async def test_headers_are_visible_but_never_selectable(self):
        menu = await self._open()
        listing = menu.query_one(OptionList)
        options = list(listing.options)
        headers = [index for index, option in enumerate(options) if option.disabled]
        self.assertTrue(headers, "the categories are the disabled header rows")
        self.assertNotIn(listing.highlighted, headers, "the cursor anchors on an entry")
        for _ in range(len(options)):
            listing.action_cursor_down()
            self.assertNotIn(listing.highlighted, headers, "the cursor skips every header")

    async def test_enter_launches_through_the_registry_and_closes_the_menu(self):
        await self._select("files")
        await self._wait_for_window("files")
        record = next(r for r in self.workspace.window_manager.records if r.app_id == "files")
        self.assertEqual(self.workspace.window_manager.active.id, record.id,
                         "the window arrived focused, the ordinary way")
        self.assertEqual(self.app.query_one(Taskbar).window_count(), 1,
                         "the taskbar saw the ordinary launch path")

    async def test_a_row_click_launches_the_same_as_enter(self):
        """The mouse door on a row, asserted headless — the seam keyboard-only coverage missed.

        The bug this pins: the bubbling `Click` reaches `StartMenuScreen.on_click` with
        coordinates still relative to the `OptionList` (`Message._bubble_to` re-offsets
        nothing), and a guard reading them against the screen-space box region dismissed the
        menu with `None` before the pending `OptionSelected` could answer — no window, no
        warning, just a closed menu. `pilot.click` goes through `Screen._forward_event`, the
        same hit-test and rendered-style-meta path a live terminal click takes, so this
        exercises the real mouse route, not an approximation of it."""
        menu = await self._open()
        listing = menu.query_one(OptionList)
        row = next(index for index, option in enumerate(listing.options)
                   if option.id == "files")
        await self.pilot.click(listing, offset=(2, row))
        await self._settle_closed()
        self.assertIsInstance(self.app.screen, WorkspaceScreen)
        await self._wait_for_window("files")
        records = [r for r in self.workspace.window_manager.records if r.app_id == "files"]
        self.assertEqual(len(records), 1,
                         "one row click answered exactly one launch — no double answer")

    async def test_clicks_on_the_menu_chrome_are_inert_background_dismisses(self):
        """The other half of the coordinate guard, pinned: the box's own chrome answers nothing.

        A click on the title, the border, or a disabled category header lands *inside* the
        box, so the guard must be inert for all three — no dismiss, no launch, the menu
        stays up. (Before the coordinate-space fix these chrome clicks closed the menu with
        `None`, their widget-relative coordinates misread as outside the screen-space region;
        the row-answer half is pinned by `test_a_row_click_launches_the_same_as_enter`.)
        The contrast case closes the shape: a click on the dimmed background still dismisses
        with `None` and opens nothing."""
        menu = await self._open()
        box = menu.query_one("#start-box")
        listing = menu.query_one(OptionList)
        # Title line: one row below the box's top border (border row, then content).
        await self.pilot.click(box, offset=(4, 1))
        # The border rule itself.
        await self.pilot.click(box, offset=(10, 0))
        # Row 0 of the list is the first disabled category header, never an entry.
        self.assertTrue(list(listing.options)[0].disabled, "row 0 is a header")
        await self.pilot.click(listing, offset=(2, 0))
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, StartMenuScreen,
                             "chrome clicks left the menu standing")
        self.assertEqual(list(self.workspace.window_manager.records), [],
                         "a chrome click answered neither a launch nor a dismissal")
        # The contrast: the dimmed background, clear of the box, dismisses with None.
        await self.pilot.click(offset=(80, 2))
        await self._settle_closed()
        self.assertIsInstance(self.app.screen, WorkspaceScreen)
        self.assertEqual(list(self.workspace.window_manager.records), [],
                         "the background dismissal opened nothing")

    async def test_a_second_opening_refocuses_the_singleton_window(self):
        await self._select("files")
        await self._wait_for_window("files")
        await self._select("files")
        await self.pilot.pause()
        records = [r for r in self.workspace.window_manager.records if r.app_id == "files"]
        self.assertEqual(len(records), 1, "singleton semantics survive the new door (§3)")

    async def test_every_registered_app_is_reachable_from_the_keyboard(self):
        menu = await self._open()
        listing = menu.query_one(OptionList)
        reachable = set()
        listing.action_first()
        reachable.add(listing.highlighted_option.id)
        for _ in range(len(list(listing.options))):
            listing.action_cursor_down()
            option = listing.highlighted_option
            if option is not None and option.id is not None:
                reachable.add(option.id)
        self.assertEqual(reachable, {app_spec.id for app_spec in registry.APPS},
                         "up/down alone reaches every registered app")

    async def test_the_menu_never_carries_discovered_system_apps(self):
        # §9's boundary, read off the live menu: the selectable rows are exactly the registry's
        # ids — a machine full of `.desktop` files stays invisible to this surface (P16's
        # palette is where those live, visibly marked `system app`).
        menu = await self._open()
        listing = menu.query_one(OptionList)
        ids = {option.id for option in listing.options if option.id is not None}
        self.assertEqual(ids, {app_spec.id for app_spec in registry.APPS})

    async def test_the_menu_survives_a_resize_and_the_too_small_floor(self):
        await self._open()
        box_region = self.app.screen.query_one("#start-box").region
        self.app.post_message(Resize.from_dimensions(Size(85, 26), None))
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, StartMenuScreen)
        resized = self.app.screen.query_one("#start-box").region
        self.assertEqual(resized.x, box_region.x, "still anchored to the left edge")
        self.assertLess(resized.y, box_region.y,
                        "and re-seated one row above the taskbar as the rows changed")
        # below the §7 floor: the too-small screen takes the foreground, the menu waits under it
        self.app.post_message(Resize.from_dimensions(Size(60, 20), None))
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, TooSmallScreen)
        self.assertIn("StartMenuScreen", self._screen_names())
        self.app.post_message(Resize.from_dimensions(Size(100, 30), None))
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, StartMenuScreen)
        await self.pilot.press("escape")
        await self._settle_closed()

    async def test_the_palette_still_opens_above_the_menu(self):
        # §4 measured rule: `Screen.dismiss` pops the *top* screen, so a modal cannot answer a
        # push above it; the family convention (`NotificationHistoryScreen`) is to wait.
        await self._open()
        await self.pilot.press("ctrl+p")
        settled = await wait_until(lambda: self._screen_names()[-1] == "CommandPalette",
                                   self.pilot)
        self.assertTrue(settled, "the keyboard launcher still opens over any screen")
        self.assertIn("StartMenuScreen", self._screen_names())
        await self.pilot.press("escape")
        back = await wait_until(lambda: isinstance(self.app.screen, StartMenuScreen),
                                self.pilot)
        self.assertTrue(back, "the menu reclaimed the foreground when the palette closed")
        await self.pilot.press("escape")
        await self._settle_closed()

    async def test_an_unknown_id_notifies_and_the_desktop_survives(self):
        # the dismiss callback is the tested seam: an id that no longer resolves lands on
        # `DesktopContext`'s own warning, not a traceback (§6: the desktop says so and carries on).
        self.workspace._start_menu_closed("no-such-app")
        settled = await wait_until(
            lambda: bool(self.workspace.notify_service.history), self.pilot
        )
        self.assertTrue(settled)
        note = self.workspace.notify_service.history[-1]
        self.assertEqual(note.title, "Unknown app")
        self.assertIn("no-such-app", note.body)
        self.assertIsInstance(self.app.screen, WorkspaceScreen)

    async def test_a_failing_launch_is_a_notification_not_a_crash(self):
        async def boom(*args, **kwargs):
            raise RuntimeError("view exploded")

        self.workspace.context.open_app = boom
        self.workspace._start_menu_closed("editor")
        settled = await wait_until(
            lambda: any(note.title == "Start menu"
                        for note in self.workspace.notify_service.history),
            self.pilot,
        )
        self.assertTrue(settled, "the refusal says so on the one notify channel (§5)")
        note = next(n for n in self.workspace.notify_service.history if n.title == "Start menu")
        self.assertIn("editor", note.body)
        self.assertIn("RuntimeError", note.body)
        self.assertIsInstance(self.app.screen, WorkspaceScreen)
        self.assertEqual(list(self.workspace.window_manager.records), [])

    async def test_nothing_opens_when_the_desktop_is_gone(self):
        # an answer landing after teardown is inert: `_open_from_menu` checks for the context
        # the way §3 makes every late palette callback check for it.
        self.workspace.context = None
        self.workspace._start_menu_closed("files")
        for _ in range(10):
            await self.pilot.pause(0.05)
        self.assertEqual(list(self.workspace.window_manager.records), [])


class TaskbarLayoutTest(StartMenuDesktopBase):
    async def asyncSetUp(self) -> None:
        config = default_config()  # clock ON here: this class measures the whole row
        self.app = NhsdApp(config)
        self._ctx = self.app.run_test(size=self.size)
        self.pilot = await self._ctx.__aenter__()
        self.addAsyncCleanup(self._close)
        await self.pilot.pause()
        self.workspace = self.app.screen

    async def _open_windows(self, count: int) -> None:
        for index in range(count):
            await self.workspace.window_manager.open(
                PlaceholderBody(f"window {index} long"), title=f"window {index} long"
            )
            await self.pilot.pause()

    async def test_start_leads_bottom_left_and_clock_closes_bottom_right(self):
        taskbar = self.app.query_one(Taskbar)
        start = taskbar.query_one(StartButton)
        clock = taskbar.query_one(ClockChip)
        strip = taskbar.region
        self.assertEqual(start.region.y, strip.y, "one row, no wrap")
        self.assertEqual(clock.region.y, strip.y)
        self.assertLessEqual(start.region.x, strip.x + 1, "the Start chip is the row's left edge")
        self.assertEqual(clock.region.x + clock.region.width, strip.x + strip.width - 1,
                         "flush to the strip's right-hand padding")
        area = taskbar.query_one(WindowButtons)
        self.assertLess(start.region.x, area.region.x)
        self.assertLess(taskbar.query_one(WorkspaceSwitcher).region.x, clock.region.x,
                        "the switcher cluster sits behind the buttons, before the clock "
                        "(the `⏻ session` slot left the row on 2026-12-03 — see "
                        "shell/panel.py:SessionButton)")
        # The layout refactor's right cluster: everything fixed sits behind the single `1fr`
        # child, and the tray answers "notifications beside the clock".
        tray = taskbar.query_one(TrayButton)
        self.assertGreaterEqual(tray.region.x, area.region.x + area.region.width,
                                "the tray is on the row's right side, behind the buttons")
        self.assertLess(tray.region.x, clock.region.x, "notifications beside the clock")

    async def test_the_row_holds_at_the_80_column_floor(self):
        # the question P23 answered for the tray, re-asked after the layout refactor: five
        # windows open at the §7 floor, the two-button floor and every right-hand chip still
        # hold — the hint line left the row for the panel, so nothing on this row can squeeze
        # the clock off again (measured: the buttons area keeps 43 cells at 80 columns).
        await self._open_windows(5)
        for width in (80, 100, 140):
            with self.subTest(width=width):
                self.app.post_message(Resize.from_dimensions(Size(width, 24), None))
                await self.pilot.pause()
                taskbar = self.app.query_one(Taskbar)
                area = taskbar.query_one(WindowButtons)
                self.assertGreaterEqual(area.region.width, 2 * BUTTON_WIDTH,
                                        "two whole buttons stay at every width")
                strip_right = taskbar.region.x + taskbar.region.width
                for chip in (taskbar.query_one(StartButton), taskbar.query_one(TrayButton),
                             taskbar.query_one(WorkspaceSwitcher), taskbar.query_one(ClockChip)):
                    self.assertLessEqual(chip.region.x + chip.region.width, strip_right,
                                         f"the {type(chip).__name__} is inside the row")

    async def test_the_menu_opens_at_the_bottom_left_corner(self):
        # the product promise in geometry: the menu grows out of the Start chip's corner —
        # its box starts at the strip's left edge and stops one row above the taskbar row.
        await self._open()
        box = self.app.screen.query_one("#start-box")
        taskbar_region = self.workspace.query_one(Taskbar).region
        self.assertEqual(box.region.x, 1)
        self.assertEqual(box.region.y + box.region.height, taskbar_region.y,
                         "the box sits directly above the taskbar row")
        await self.pilot.press("escape")
        await self._settle_closed()

    async def test_a_chip_click_and_a_window_open_live_together(self):
        # preservation (the acceptance rule): the taskbar's old job is unchanged by its new
        # neighbours — open through the menu, button in the strip, click focuses, `▲ n` and the
        # panel's `⏻` (moved up 2026-12-03) keep their doors.
        await self._select("files")
        await self._wait_for_window("files")
        await self._select("system")
        await self._wait_for_window("system")
        taskbar = self.workspace.query_one(Taskbar)
        self.assertEqual(taskbar.window_count(), 2)
        from nhsd.shell.taskbar import WindowButton

        file_buttons = list(taskbar.query(WindowButton))
        await self.pilot.mouse_down(file_buttons[0])
        await self.pilot.pause()
        self.assertEqual(self.workspace.window_manager.active.app_id, "files")
        await self.pilot.mouse_down(taskbar.query_one(TrayButton))
        await self.pilot.pause()
        self.assertEqual(type(self.app.screen).__name__, "NotificationHistoryScreen")
        await self.pilot.press("escape")
        await self.pilot.pause()
