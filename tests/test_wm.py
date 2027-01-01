"""P1 window management: geometry rules, window model, manager, interaction, taskbar (§11 P1 gate).

Two house rules carried over from P0, both learned the hard way:
* no assertion depends on wall-clock text — the shell here runs with ``show_clock=False``;
* resizes use ``pilot.resize_terminal`` rather than hand-made Resize messages.

Drag tests aim at the *window layer* rather than the window being dragged: ``Pilot.hover`` positions are
relative to the target widget, so a widget that moves mid-drag would move its own coordinate frame and
make the expected delta drift. Layer-relative coordinates stay fixed.
"""

from __future__ import annotations

import time
import unittest
from pathlib import Path
from unittest import mock

from textual.containers import Vertical
from textual.geometry import Size
from textual.screen import ModalScreen
from textual.widgets import Static

from nhsd.app import NhsdApp
from nhsd.apps.help.view import HelpView
from nhsd.settings import default_config
from nhsd.shell import actions
from nhsd.shell.panel import HINTS, DesktopPanel, PanelHints, SessionButton
from nhsd.shell.taskbar import Taskbar, WindowButton
from nhsd.shell.toosmall import TooSmallScreen
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.wm import geometry
from nhsd.wm.record import WindowRecord, WindowState
from nhsd.wm.window import CloseButton, TitleBar, Window, WindowLayer
from nhsd.widgets.dialog import ChoiceScreen, ConfirmScreen, PromptScreen
from nhsd.widgets.notifications import NotificationHistoryScreen
from nhsd.widgets.startmenu import StartMenuScreen
from tests.helpers import PlaceholderBody

#: The package root, for the source-text pins (the same anchor `tests/test_architecture.py` uses).
PACKAGE_ROOT = Path(__file__).resolve().parent.parent / "nhsd"


def shell_config():
    config = default_config()
    config.shell.show_clock = False
    return config


def make_app() -> NhsdApp:
    return NhsdApp(shell_config())


async def open_window(app, pilot, title="window", **kwargs) -> WindowRecord:
    record = await app.screen.window_manager.open(PlaceholderBody(title), title=title, **kwargs)
    await pilot.pause()
    return record


async def drag(app, pilot, target, press_offset, move_to_offset, area=None):
    """Press on ``target``, move to a layer-relative position, release."""
    layer = app.screen.query_one(WindowLayer)
    await pilot.mouse_down(target, offset=press_offset)
    await pilot.pause()
    await pilot.hover(layer, offset=move_to_offset)
    await pilot.pause()
    await pilot.mouse_up(layer, offset=move_to_offset)
    await pilot.pause()


class GeometryTest(unittest.TestCase):
    def test_accepted_p1_defaults_are_locked(self):
        """Confirmed 2026-10-03 (architecture.md §14): default 48x12, minimum 32x8.

        Change these only with a new decision — the values, not the mechanism, are the agreement.
        """
        self.assertEqual(geometry.DEFAULT_SIZE, (48, 12))
        self.assertEqual(geometry.MINIMUM_SIZE, (32, 8))
        self.assertEqual((geometry.CHROME_COLS, geometry.CHROME_ROWS), (2, 3))

    def test_content_size_accounts_for_chrome(self):
        self.assertEqual(geometry.content_size(48, 12), (46, 9))
        self.assertEqual(geometry.content_size(2, 1), (0, 0))

    def test_clamp_size_floors_at_minimum(self):
        self.assertEqual(geometry.clamp_size(4, 2, 32, 8, 100, 40), (32, 8))

    def test_clamp_size_ceils_at_area(self):
        self.assertEqual(geometry.clamp_size(500, 500, 32, 8, 100, 40), (100, 40))

    def test_clamp_size_survives_an_area_smaller_than_the_minimum(self):
        # The too-small screen means this cannot reach the screen, but the maths must not explode.
        self.assertEqual(geometry.clamp_size(10, 10, 32, 8, 20, 5), (32, 8))

    def test_clamp_position_keeps_the_window_inside(self):
        self.assertEqual(geometry.clamp_position(500, 500, 48, 12, 100, 40), (52, 28))
        self.assertEqual(geometry.clamp_position(-10, -10, 48, 12, 100, 40), (0, 0))

    def test_an_oversized_window_pins_to_the_origin(self):
        self.assertEqual(geometry.clamp_position(30, 30, 120, 50, 100, 40), (0, 0))

    def test_clamp_geometry_sizes_before_positioning(self):
        x, y, cols, rows = geometry.clamp_geometry(90, 5, 40, 10, 32, 8, 100, 40)
        self.assertEqual((cols, rows), (40, 10))
        self.assertEqual((x, y), (60, 5))

    def test_cascade_is_deterministic_and_staggered(self):
        area = (100, 40)
        self.assertEqual(geometry.cascade(0, 48, 12, *area), (0, 0))
        self.assertEqual(geometry.cascade(1, 48, 12, *area), (2, 2))
        self.assertEqual(geometry.cascade(1, 48, 12, *area), geometry.cascade(1, 48, 12, *area))

    def test_cascade_wraps_so_windows_never_walk_off_the_desktop(self):
        area = (80, 22)
        self.assertEqual(
            geometry.cascade(geometry.CASCADE_WRAP, 48, 12, *area),
            geometry.cascade(0, 48, 12, *area),
        )
        for index in range(20):
            x, y = geometry.cascade(index, 48, 12, *area)
            self.assertGreaterEqual(x, 0)
            self.assertLessEqual(x + 48, 80)
            self.assertLessEqual(y + 12, 22)

    def test_resize_zone_matches_only_the_corner(self):
        zone = geometry.in_resize_zone
        self.assertTrue(zone(47, 11, 48, 12))
        self.assertTrue(zone(46, 10, 48, 12))
        self.assertFalse(zone(10, 10, 48, 12))
        self.assertFalse(zone(47, 2, 48, 12))

    def test_max_size_is_the_area_floored_by_the_minimum(self):
        self.assertEqual(geometry.max_size(100, 40, 32, 8), (100, 40))
        # Rows are floored at the minimum (8) but capped at the area (10): 10 is the honest answer.
        self.assertEqual(geometry.max_size(10, 10, 32, 8), (32, 10))


class RecordTest(unittest.TestCase):
    def test_defaults_use_the_documented_numbers(self):
        record = WindowRecord(id="win-1", title="t")
        self.assertEqual(record.geometry, (0, 0, 48, 12))
        self.assertEqual((record.min_cols, record.min_rows), (32, 8))
        self.assertEqual(record.state, WindowState.NORMAL)
        self.assertTrue(record.is_visible)

    def test_minimise_hides_without_losing_geometry(self):
        record = WindowRecord(id="win-1", title="t", x=5, y=6, cols=40, rows=10)
        self.assertTrue(record.minimise())
        self.assertFalse(record.is_visible)
        self.assertEqual(record.geometry, (5, 6, 40, 10))
        self.assertFalse(record.minimise())

    def test_restore_from_minimise(self):
        record = WindowRecord(id="win-1", title="t", x=3, y=4)
        record.minimise()
        self.assertTrue(record.restore())
        self.assertEqual(record.state, WindowState.NORMAL)
        self.assertEqual((record.x, record.y), (3, 4))
        self.assertFalse(record.restore())

    def test_maximise_fills_the_area_and_remembers_the_previous_geometry(self):
        record = WindowRecord(id="win-1", title="t", x=6, y=7, cols=40, rows=10)
        self.assertTrue(record.maximise(80, 22))
        self.assertEqual(record.geometry, (0, 0, 80, 22))
        self.assertEqual(record.state, WindowState.MAXIMISED)
        self.assertTrue(record.restore())
        self.assertEqual(record.geometry, (6, 7, 40, 10))
        self.assertIsNone(record.restore_geometry)

    def test_maximise_from_minimised_becomes_visible(self):
        record = WindowRecord(id="win-1", title="t")
        record.minimise()
        self.assertTrue(record.maximise(100, 30))
        self.assertTrue(record.is_visible)

    def test_content_size_tracks_the_record(self):
        self.assertEqual(WindowRecord(id="win-1", title="t", cols=48, rows=12).content_size, (46, 9))

    def test_no_widget_is_assumed(self):
        self.assertIsNone(WindowRecord(id="win-1", title="t").widget)

    def test_opened_at_is_absent_until_the_manager_opens_the_window(self):
        """TASKMAN-1 (§4 model change): `opened_at` is additive, defaults to `None`, and NO model
        transition invents a time. `WindowManager.open` is the one write site; a bare record — the
        shape every pre-existing test and every caller outside the manager builds — says nothing."""
        record = WindowRecord(id="win-1", title="t")
        self.assertIsNone(record.opened_at)
        record.minimise()
        record.maximise(80, 22)
        record.restore()
        record.set_geometry(1, 2, 40, 10)
        self.assertIsNone(record.opened_at, "a model transition wrote an open time (§4: the manager owns it)")
        self.assertEqual(record.geometry, (1, 2, 40, 10))

    def test_opened_at_does_not_disturb_the_fields_it_sits_beside(self):
        """The field was APPENDED, so positional construction of the older fields is unchanged, and the
        two repr-hidden geometry caches keep being repr-hidden (the task manager reads the timestamp, so
        it is legitimately part of the record's shown state; the caches are not)."""
        record = WindowRecord(
            "win-1", "t", 0, 0, 40, 10, 32, 8, WindowState.MAXIMISED
        )
        self.assertEqual((record.x, record.y, record.cols, record.rows), (0, 0, 40, 10))
        self.assertIs(record.state, WindowState.MAXIMISED)
        self.assertIsNone(record.opened_at)
        shown = repr(record)
        self.assertIn("opened_at", shown)
        self.assertNotIn("restore_geometry", shown)
        self.assertNotIn("floating_geometry", shown)


class ManagerTest(unittest.IsolatedAsyncioTestCase):
    async def test_open_registers_mounts_and_activates(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            # 30 rows minus panel, the panel's separator row (post-P23 tiles enhancement,
            # `panel.py margin-bottom`) and taskbar.
            self.assertEqual(manager.area, (100, 27))
            self.assertEqual(manager.count, 0)
            record = await open_window(app, pilot, "first")
            self.assertEqual(manager.count, 1)
            self.assertIs(manager.active, record)
            self.assertIsInstance(record.widget, Window)
            self.assertEqual(len(app.screen.query(Window)), 1)

    async def test_opening_records_the_moment_and_nothing_else_rewrites_it(self):
        """TASKMAN-1 (§4): `WindowManager.open` is the ONE write site for `opened_at`, and it is written
        once — no transition after it touches the field, and no polling produces it (the value exists
        because a window came into being, not because something asked the clock on a schedule)."""
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            before = time.time()
            record = await open_window(app, pilot, "first")
            after = time.time()
            self.assertIsNotNone(record.opened_at, "open() did not record the moment")
            self.assertGreaterEqual(record.opened_at, before)
            self.assertLessEqual(record.opened_at, after)
            frozen = record.opened_at
            second = await open_window(app, pilot, "second")
            self.assertGreaterEqual(second.opened_at, frozen,
                                    "a later window claims an earlier open time")
            manager.focus(record)
            manager.minimise(record)
            manager.maximise(record)
            manager.restore(record)
            manager.set_title(record, "renamed")
            manager.move_to_workspace(record, 1)
            manager.switch_workspace(1)
            await pilot.pause()
            self.assertEqual(record.opened_at, frozen, "a later transition rewrote the open moment")
            manager.close(record)
            reopened = await open_window(app, pilot, "first")
            await pilot.pause()
            self.assertGreaterEqual(reopened.opened_at, frozen,
                                    "a reopened window must not inherit the closed one's time")

    async def test_first_window_fits_the_minimum_supported_desktop(self):
        app = make_app()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            record = await open_window(app, pilot, "tiny terminal")
            self.assertEqual(record.state, WindowState.NORMAL)
            self.assertLessEqual(record.cols, 80)
            # the §7 floor's desktop area: 24 rows minus both strips and the separator row.
            self.assertLessEqual(record.rows, 21)
            self.assertGreaterEqual(record.content_size[0], 20)
            self.assertGreaterEqual(record.content_size[1], 3)

    async def test_multiple_windows_cascade_and_coexist(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            first = await open_window(app, pilot, "a")
            second = await open_window(app, pilot, "b")
            third = await open_window(app, pilot, "c")
            manager = app.screen.window_manager
            self.assertEqual(manager.count, 3)
            self.assertNotEqual(first.geometry, second.geometry)
            self.assertNotEqual(second.geometry, third.geometry)
            self.assertEqual(manager.z_order[-1], third)

    async def test_focus_raises_and_marks_exactly_one_active(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a")
            b = await open_window(app, pilot, "b")
            self.assertEqual([r.id for r in manager.z_order], [a.id, b.id])
            manager.focus(a)
            await pilot.pause()
            self.assertIs(manager.active, a)
            self.assertEqual([r.id for r in manager.z_order], [b.id, a.id])
            actives = [r.id for r in manager.records if r.widget and r.widget.has_class("active")]
            self.assertEqual(actives, [a.id])
            self.assertIs(app.screen.focused, a.widget)

    async def test_refocusing_the_active_window_keeps_it_on_top(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a")
            b = await open_window(app, pilot, "b")
            manager.focus(a)
            before = [r.id for r in manager.z_order]
            self.assertTrue(manager.focus(a))
            await pilot.pause()
            self.assertEqual([r.id for r in manager.z_order], before)

    async def test_cascade_restarts_when_the_desktop_empties(self):
        """§4 (P7 amendment): the cascade staggers successive windows — and "successive" ends
        with the last close. Measured on a real pty, the monotonically growing counter sent
        every window opened after the first round down-right of the documented default slot;
        with the desktop empty, the next window takes the first slot again."""
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a", cols=40, rows=10)
            self.assertEqual((a.x, a.y), (0, 0))
            manager.close(a)
            await pilot.pause()
            b = await open_window(app, pilot, "b", cols=40, rows=10)
            self.assertEqual((b.x, b.y), (0, 0), "an empty desktop restarts the cascade")
            c = await open_window(app, pilot, "c", cols=40, rows=10)
            self.assertEqual((c.x, c.y), (2, 2), "while a busy one still staggers")

    async def test_cycle_walks_windows_and_wraps(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a")
            b = await open_window(app, pilot, "b")
            c = await open_window(app, pilot, "c")
            manager.focus(a)
            self.assertIs(manager.cycle(1), b)
            self.assertIs(manager.cycle(1), c)
            self.assertIs(manager.cycle(1), a)
            self.assertIs(manager.cycle(-1), c)

    async def test_cycle_skips_minimised_windows(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a")
            b = await open_window(app, pilot, "b")
            manager.minimise(b)
            manager.focus(a)
            self.assertIs(manager.cycle(1), a)
            self.assertIs(manager.cycle(-1), a)

    # -- §11 P23 item G: the walk order is stable against raise-on-focus ------------------

    async def test_backwards_cycle_visits_every_window_once_after_shuffled_focus(self):
        """`shift+tab` ping-ponged between the last two windows because the cycle walked the
        z-order that focus itself rewrites. The walk is the stable order-of-opening now; the
        raise itself (§4's focus policy) is untouched and asserted to still happen."""
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a")
            b = await open_window(app, pilot, "b")
            c = await open_window(app, pilot, "c")
            d = await open_window(app, pilot, "d")
            manager.focus(b)
            manager.focus(d)  # shuffled raising: z-order is no longer the opening order
            seen = []
            for _ in range(4):
                target = manager.cycle(-1)
                self.assertIsNotNone(target)
                seen.append(target)
            self.assertEqual({r.id for r in seen}, {a.id, b.id, c.id, d.id},
                             "a complete backwards cycle visits every window exactly once")
            self.assertEqual(len({r.id for r in seen}), 4, "no window twice in one lap")
            # focus still raises — §4's stacking promise is unchanged by the walk fix:
            self.assertIs(manager.z_order[-1], manager.active)

    async def test_forward_and_backward_are_the_same_walk_in_the_same_order(self):
        """Forward cycling keeps P1's contract, and backwards is its exact reverse: from any
        window, `+1` a full lap and `-1` a full lap cover the same set in opposite directions,
        wraparound included (the taskbar's order-of-opening rule, §4: click targets don't move)."""
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, name) for name in "abcd"]
            for record in reversed(records):
                manager.focus(record)  # raise everything: z-order ends as d,c,b,a
            manager.focus(records[0])
            forward = [manager.cycle(1) for _ in range(4)]
            self.assertEqual([r.id for r in forward], ["win-2", "win-3", "win-4", "win-1"],
                             "forward walks the opening order and wraps")
            backward = [manager.cycle(-1) for _ in range(4)]
            self.assertEqual([r.id for r in backward], ["win-4", "win-3", "win-2", "win-1"],
                             "backwards walks the same stable order, in reverse, wraparound kept")

    async def test_minimise_hides_without_unmounting(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a")
            window = record.widget
            manager.minimise(record)
            await pilot.pause()
            self.assertEqual(len(manager.records), 1)
            self.assertIs(record.widget, window)
            self.assertTrue(window.has_class("minimised"))
            self.assertEqual(window.region.width, 0)
            self.assertIsNone(manager.active)

    async def test_minimising_the_active_window_focuses_another(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a")
            b = await open_window(app, pilot, "b")
            self.assertIs(manager.active, b)
            manager.minimise(b)
            await pilot.pause()
            self.assertIs(manager.active, a)
            manager.minimise(a)
            await pilot.pause()
            self.assertIsNone(manager.active)  # nothing visible left to focus
            self.assertEqual(manager.count, 2)  # both still mounted, just hidden (§4)
            manager.focus(b)  # the taskbar path: focusing a minimised window restores it
            await pilot.pause()
            self.assertIs(manager.active, b)
            self.assertEqual(b.state, WindowState.NORMAL)

    async def test_restore_brings_the_window_back(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a")
            manager.minimise(record)
            self.assertTrue(manager.restore(record))
            await pilot.pause()
            self.assertFalse(record.widget.has_class("minimised"))
            self.assertGreater(record.widget.region.width, 0)

    async def test_focusing_a_minimised_window_restores_it(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a")
            manager.minimise(record)
            manager.focus(record)
            await pilot.pause()
            self.assertIs(manager.active, record)
            self.assertEqual(record.state, WindowState.NORMAL)

    async def test_maximise_and_restore_through_the_manager(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a", cols=40, rows=10)
            original = record.geometry
            self.assertTrue(manager.maximise(record))
            await pilot.pause()
            # the maximised rectangle is exactly the layer: 30 rows minus both strips and
            # the panel's separator row.
            self.assertEqual(record.geometry, (0, 0, 100, 27))
            self.assertEqual(record.widget.region.size, Size(100, 27))
            self.assertTrue(manager.restore(record))
            await pilot.pause()
            self.assertEqual(record.geometry, original)
            self.assertEqual(record.widget.region.size, Size(original[2], original[3]))

    async def test_close_removes_every_trace(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a")
            b = await open_window(app, pilot, "b")
            self.assertIs(manager.active, b)
            self.assertTrue(manager.close(a))  # close a *background* window
            await pilot.pause(0.1)
            self.assertEqual(manager.count, 1)
            self.assertNotIn(a.id, [r.id for r in manager.z_order])
            self.assertIs(manager.active, b)  # unaffected by closing another window
            self.assertEqual(len(app.screen.query(Window)), 1)
            self.assertEqual(app.query_one(Taskbar).window_count(), 1)
            self.assertTrue(manager.close(b))  # closing the active one moves focus
            await pilot.pause(0.1)
            self.assertIsNone(manager.active)
            self.assertEqual(app.query_one(Taskbar).window_count(), 0)

    async def test_closing_the_last_window_leaves_an_empty_desktop(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a")
            self.assertTrue(manager.close(record))
            await pilot.pause(0.1)
            self.assertIsNone(manager.active)
            self.assertEqual(manager.count, 0)
            self.assertFalse(app.screen.query(Window))
            self.assertFalse(manager.close(record))
            self.assertFalse(manager.close_active())

    async def test_closing_an_unknown_record_is_not_a_crash(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            self.assertFalse(manager.close(WindowRecord(id="never-opened", title="t")))
            self.assertEqual(manager.count, 0)

    async def test_apply_desired_clamps_to_area_and_minimum(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a", cols=40, rows=10)
            clamped = manager.apply_desired(record, 999, 999, 400, 400)
            await pilot.pause()
            # the whole layer is the ceiling: 30 rows minus both strips and the separator.
            self.assertEqual(clamped, (0, 0, 100, 27))
            self.assertEqual(record.geometry, clamped)
            self.assertEqual(record.widget.region.size, Size(100, 27))
            small = manager.apply_desired(record, 0, 0, 5, 5)
            await pilot.pause()
            self.assertEqual((small[2], small[3]), (record.min_cols, record.min_rows))

    async def test_negative_drag_is_clamped_not_lost(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a")
            x, y, _, _ = manager.apply_desired(record, -40, -40, record.cols, record.rows)
            self.assertEqual((x, y), (0, 0))

    async def test_terminal_resize_reclamps_windows(self):
        app = make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a", cols=100, rows=20)
            manager.apply_desired(record, 39, 19, 100, 20)
            await pilot.pause()
            self.assertEqual(record.x, 39)  # inside the 140-wide area, so not moved
            await pilot.resize_terminal(90, 30)
            await pilot.pause()
            # 30 rows minus both strips and the panel's separator row.
            self.assertEqual(manager.area, (90, 27))
            self.assertLessEqual(record.x + record.cols, 90)
            self.assertLessEqual(record.y + record.rows, 27)

    async def test_reclamping_a_still_valid_window_reports_no_change(self):
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            await open_window(app, pilot, "a", cols=40, rows=10)
            self.assertEqual(manager.clamp_all_to_area(), 0)

    async def test_windows_changed_signal_drives_the_taskbar(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            seen: list = []
            manager.windows_changed.subscribe(app.screen, lambda data: seen.append(data))
            record = await open_window(app, pilot, "a")
            self.assertTrue(seen)
            self.assertIs(seen[-1], manager)
            seen.clear()
            manager.minimise(record)
            # Signal subscribers are invoked through node.call_next, so delivery is a turn later —
            # worth pinning, because P2 services will rely on the same mechanism.
            self.assertEqual(seen, [])
            await pilot.pause()
            self.assertEqual(len(seen), 1)
            manager.windows_changed.unsubscribe(app.screen)

    async def test_taskbar_renders_the_same_state_as_the_model(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "alpha")
            b = await open_window(app, pilot, "beta")
            manager.focus(a)
            await pilot.pause()
            buttons = {button.record_id: button.label for button in app.query(WindowButton)}
            self.assertEqual(buttons[a.id][0], "●")
            self.assertEqual(buttons[b.id][0], "○")
            self.assertIs(manager.active, a)

    async def test_record_geometry_equals_the_widget_region(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a", cols=50, rows=14)
            layer = app.screen.query_one(WindowLayer)
            self.assertEqual(record.widget.region.width, 50)
            self.assertEqual(record.widget.region.height, 14)
            self.assertEqual(
                (record.widget.region.x - layer.region.x, record.widget.region.y - layer.region.y),
                (record.x, record.y),
            )


class PerAppSizeTest(unittest.IsolatedAsyncioTestCase):
    """W1 (§4 sizing seam): `window.sizes` reaches the WM at `open_spec` — THE one read (§4: geometry
    has a single authority, no second source). Precedence — caller `cols`/`rows` (which is how session
    restore's saved geometry arrives, `shell/workspace.py::_restore_one`) > config `window.sizes[spec.id]`
    > `AppSpec.default_size` > `DEFAULT_SIZE`. The chosen value is then fitted by `open`'s `clamp_size`
    exactly like any other, so a legal-tiny size floors at the app minimum on the *next* window opened
    and an already-open window is never re-sized (§5: no `config.changed` subscription, no restart).
    The schema's shape work is pinned in `tests/test_settings.py`; this class is the consumer's half."""

    def _probe(self, **changes):
        from nhsd.apps import AppSpec

        defaults = {
            "id": "probe", "title": "Probe", "category": "test",
            "glyphs": ("p", "x"), "factory": lambda desktop: PlaceholderBody("probe"),
        }
        defaults.update(changes)
        return AppSpec(**defaults)

    async def test_config_size_wins_over_spec_default(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.config.window.sizes = {"probe": "44x14"}
            record = await app.screen.window_manager.open_spec(
                self._probe(default_size=(30, 8)), app.screen.context
            )
            await pilot.pause()
            self.assertEqual((record.cols, record.rows), (44, 14),
                             "the config entry beats the spec default")

    async def test_caller_size_wins_over_config_and_spec(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.config.window.sizes = {"probe": "44x14"}
            record = await app.screen.window_manager.open_spec(
                self._probe(default_size=(30, 8)), app.screen.context, cols=55, rows=15
            )
            await pilot.pause()
            self.assertEqual((record.cols, record.rows), (55, 15),
                             "the caller's explicit size outranks both config and spec")

    async def test_unlisted_app_falls_back_to_its_spec_default(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.config.window.sizes = {"someone-else": "44x14"}  # not this app's id
            record = await app.screen.window_manager.open_spec(
                self._probe(id="unlisted", default_size=(36, 10)), app.screen.context
            )
            await pilot.pause()
            self.assertEqual((record.cols, record.rows), (36, 10),
                             "an app the map says nothing about is untouched (§3 inert entry)")

    async def test_no_size_anywhere_falls_back_to_the_default_size(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            record = await app.screen.window_manager.open_spec(
                self._probe(id="bare"), app.screen.context  # default_size None, absent from config
            )
            await pilot.pause()
            self.assertEqual((record.cols, record.rows), geometry.DEFAULT_SIZE)

    async def test_clamping_still_floors_a_tiny_configured_size(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            app.config.window.sizes = {"probe": "10x5"}  # legal config, below every floor
            record = await manager.open_spec(self._probe(), app.screen.context)
            await pilot.pause()
            self.assertEqual((record.cols, record.rows), geometry.MINIMUM_SIZE,
                             "the WM's clamp, not the schema, does the real fitting (§5)")
            app.config.window.sizes["probe2"] = "10x5"
            r2 = await manager.open_spec(
                self._probe(id="probe2", min_size=(40, 12)), app.screen.context
            )
            await pilot.pause()
            self.assertEqual((r2.cols, r2.rows), (40, 12), "the app's own minimum floors higher")

    async def test_a_config_edit_resizes_no_already_open_window(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            first = await manager.open_spec(
                self._probe(default_size=(40, 12)), app.screen.context
            )
            await pilot.pause()
            self.assertEqual((first.cols, first.rows), (40, 12))
            app.config.window.sizes = {"probe": "70x20"}
            await pilot.pause()
            self.assertEqual((first.cols, first.rows), (40, 12),
                             "no retroactive resize: the change is for the next window only (§5)")

    async def test_the_shipped_empty_map_leaves_every_size_as_before(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            self.assertEqual(app.config.window.sizes, {}, "the shipped default is empty")
            record = await app.screen.window_manager.open_spec(
                self._probe(id="probe", default_size=(36, 10)), app.screen.context
            )
            await pilot.pause()
            self.assertEqual((record.cols, record.rows), (36, 10),
                             "empty map = exactly today's behaviour (§6 preserve-everything)")

    async def test_session_restore_outranks_the_config_default(self):
        # S5, against the REAL restore call path (`WorkspaceScreen._restore_one`, not a hand-made
        # open): the file's saved geometry is handed to `open_spec` as the caller's explicit cols/rows,
        # so it wins over a config `window.sizes` entry. Three different numbers — spec default, config
        # override, saved geometry — and the saved one must be what comes back.
        from nhsd.services.session import SessionWindow

        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.config.window.sizes = {"about": "60x20"}
            entry = SessionWindow(app_id="about", x=2, y=1, cols=44, rows=13)
            record = await app.screen._restore_one(entry)
            self.assertIsNotNone(record, "the about window restores through the real path")
            await pilot.pause()
            self.assertEqual((record.cols, record.rows), (44, 13),
                             "the restored, caller-supplied geometry outranks the config default")


class InteractionTest(unittest.IsolatedAsyncioTestCase):
    async def test_click_anywhere_in_a_window_activates_it(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a")
            b = await open_window(app, pilot, "b")
            self.assertIs(manager.active, b)
            # (1, 6) is inside a but outside b: b was cascaded to (2, 2), so any point further right
            # or lower belongs to b's z-layer and the compositor would rightly hand the click to it.
            await pilot.click(a.widget, offset=(1, 6))
            await pilot.pause()
            self.assertIs(manager.active, a)

    async def test_dragging_the_title_bar_moves_the_window(self):
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a", cols=40, rows=10)
            start = record.geometry
            layer = app.screen.query_one(WindowLayer)
            title_bar = record.widget.query_one(TitleBar)
            grab = (title_bar.region.x - layer.region.x + 3, title_bar.region.y - layer.region.y)
            await drag(app, pilot, title_bar, (3, 0), (grab[0] + 17, grab[1]))
            self.assertEqual((record.x, record.y), (start[0] + 17, start[1]))
            self.assertEqual((record.cols, record.rows), (start[2], start[3]))

    async def test_dragging_past_the_edge_is_clamped(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a", cols=40, rows=10)
            title_bar = record.widget.query_one(TitleBar)
            # Stay inside the layer: Pilot rejects a hover point outside the target widget, so the
            # overshoot comes from the delta, not from an impossible coordinate.
            await drag(app, pilot, title_bar, (3, 0), (99, 27))
            self.assertLessEqual(record.x + record.cols, 100)
            self.assertLessEqual(record.y + record.rows, 27)  # 30 rows minus strips and separator
            self.assertGreaterEqual(record.y, 0)

    async def test_dragging_the_corner_resizes(self):
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a", cols=40, rows=10)
            start = record.geometry
            layer = app.screen.query_one(WindowLayer)
            grip = (start[0] + start[2] - 1, start[1] + start[3] - 1)
            await drag(app, pilot, record.widget, grip, (grip[0] + 12, grip[1] + 6))
            self.assertEqual((record.cols, record.rows), (52, 16))
            self.assertEqual((record.x, record.y), (start[0], start[1]))

    async def test_resize_cannot_go_below_the_minimum(self):
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a", cols=40, rows=10)
            grip = (record.x + record.cols - 1, record.y + record.rows - 1)
            await drag(app, pilot, record.widget, grip, (0, 0))
            self.assertEqual((record.cols, record.rows), (record.min_cols, record.min_rows))

    async def test_release_ends_the_drag(self):
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a")
            layer = app.screen.query_one(WindowLayer)
            title_bar = record.widget.query_one(TitleBar)
            grab = (title_bar.region.x - layer.region.x + 3, title_bar.region.y - layer.region.y)
            await drag(app, pilot, title_bar, (3, 0), (grab[0] + 8, grab[1]))
            frozen = record.geometry
            self.assertGreater(record.widget.move_events, 0)
            await pilot.hover(layer, offset=(grab[0] + 40, grab[1] + 20))
            await pilot.pause()
            self.assertEqual(record.geometry, frozen)

    async def test_terminal_shaped_events_drive_move_close_and_focus(self):
        """Regression: real `MouseDown` events arrive with `event.widget is None`.

        `Pilot.mouse_down` always fills `widget` in, so a widget-identity hit test passes the suite and
        does nothing for a user. These events are built the way the terminal sends them — coordinates
        only, `widget=None` — and the assertions check observable behaviour through the real message
        plumbing rather than stubbing `post_message`.
        """
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a", cols=40, rows=10)
            window = record.widget
            region = window.region

            def event(screen_x: int, screen_y: int):
                stub = mock.Mock(spec=["screen_x", "screen_y", "widget", "button"])
                stub.screen_x, stub.screen_y, stub.widget, stub.button = screen_x, screen_y, None, 1
                return stub

            # 1. title-bar press + move, with widget=None, must actually move the window
            start = record.geometry
            window.on_mouse_down(event(region.x + 3, region.y + 1))
            await pilot.pause()
            window.on_mouse_move(event(region.x + 15, region.y + 3))
            await pilot.pause()
            self.assertEqual(record.geometry, (start[0] + 12, start[1] + 2, 40, 10))
            window.on_mouse_up(event(region.x + 15, region.y + 3))
            await pilot.pause()

            # 2. after release, further motion must not keep dragging
            settled = record.geometry
            window.on_mouse_move(event(region.x + 60, region.y + 20))
            await pilot.pause()
            self.assertEqual(record.geometry, settled)

            # 3. a press in the body must focus without arming a drag
            body = event(region.x + 5, region.y + 6)
            window.on_mouse_down(body)
            await pilot.pause()
            self.assertIsNone(window._drag)
            self.assertIs(manager.active, record)

            # 4. a press on the close cell, again with widget=None, must close the window
            close_region = window.query_one(CloseButton).region
            window.on_mouse_down(event(close_region.x + 1, close_region.y))
            await pilot.pause(0.1)
            self.assertEqual(manager.count, 0)

    async def test_clicking_the_body_does_not_move_the_window(self):
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a", cols=40, rows=10)
            start = record.geometry
            layer = app.screen.query_one(WindowLayer)
            body = record.widget.query_one(".window-content")
            await pilot.mouse_down(body, offset=(5, 2))
            await pilot.pause()
            await pilot.hover(layer, offset=(start[0] + 30, start[1] + 20))
            await pilot.pause()
            await pilot.mouse_up(layer, offset=(start[0] + 30, start[1] + 20))
            await pilot.pause()
            self.assertEqual(record.geometry, start)

    async def test_close_button_removes_the_window(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a")
            await pilot.click(record.widget.query_one(CloseButton))
            await pilot.pause(0.1)
            self.assertEqual(manager.count, 0)
            self.assertFalse(app.screen.query(Window))
            self.assertEqual(app.query_one(Taskbar).window_count(), 0)

    async def test_taskbar_button_focuses_and_restores(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "alpha")
            b = await open_window(app, pilot, "beta")
            manager.minimise(a)
            await pilot.pause()
            self.assertIs(manager.active, b)
            button = [item for item in app.query(WindowButton) if item.record_id == a.id][0]
            await pilot.click(button)
            await pilot.pause()
            self.assertIs(manager.active, a)
            self.assertEqual(a.state, WindowState.NORMAL)

    async def test_active_marker_follows_focus(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a")
            b = await open_window(app, pilot, "b")
            self.assertEqual(a.widget.title_marker(), "○")
            self.assertEqual(b.widget.title_marker(), "●")
            manager.focus(a)
            await pilot.pause()
            self.assertEqual(a.widget.title_marker(), "●")
            self.assertEqual(b.widget.title_marker(), "○")
            self.assertTrue(a.widget.has_class("active"))
            self.assertFalse(b.widget.has_class("active"))


class TwoTargetBody(Vertical):
    """A window body with two focusable children and a *named* initial one — the §0e shape.

    `PlaceholderBody` cannot express the bug: when the frame is the only focusable thing in a window,
    "re-assert the initial focus" and "leave the click alone" paint identically. Two named targets and
    an `initial_focus()` (the same hook Files uses for its table) make the two branches observable,
    and they keep this file free of the desktop (§11 P1) — the WM is tested against the WM's own
    contract, not against an application's widgets.
    """

    def compose(self):
        initial = Static("initial", id="wm-initial")
        other = Static("other", id="wm-other")
        # 8.2.8: `can_focus` is an attribute, not a constructor argument (as in the calculator's pad).
        initial.can_focus = True
        other.can_focus = True
        yield initial
        yield other

    def initial_focus(self):
        """The child the desktop hands the keyboard to when the window is (re)activated."""
        return self.query_one("#wm-initial")


async def open_two(app, pilot, title="two") -> WindowRecord:
    """`open_window` with a body that has two places the keyboard can live (§0e needs both)."""
    record = await app.screen.window_manager.open(TwoTargetBody(), title=title, cols=40, rows=10)
    await pilot.pause()
    return record


class ActiveWindowFocusTest(unittest.IsolatedAsyncioTestCase):
    """§0e, pinned at the WM: the already-active window re-asserts for chrome, never for a choice.

    `WindowManager.focus`'s early branch runs for *every* press inside the active window, because
    `Window.on_mouse_down` posts `ActivateRequested` unconditionally. Before 2026-12-03 it re-asserted
    `initial_focus()` on all of them, which is the "can never be clicked back" report — and it was
    never about the AI panel: Files hits the same branch (§0e's control case, pinned in
    `tests/test_filemanager.py::ActiveWindowFocusTest`). The branch now asks one question, and these
    cases are its whole truth table, so refactoring the predicate breaks a named test rather than a
    user's keyboard:

    * focus on a focusable **descendant** → the click chose it → untouched;
    * focus on the **frame** (border, title bar, a non-focusable body region) → chrome → re-assert;
    * focus at **None** (a classic pty's drop, §4 P7's original measurement) → re-assert;
    * focus in **another window** → not this window's choice → re-assert.
    """

    size = (100, 30)

    async def test_a_press_on_a_focusable_child_keeps_the_child_the_user_chose(self):
        """The reported failure, at its smallest: click away from the initial target, click back."""
        app = make_app()
        async with app.run_test(size=self.size) as pilot:
            await pilot.pause()
            record = await open_two(app, pilot)
            body = record.content
            initial, other = body.query_one("#wm-initial"), body.query_one("#wm-other")
            self.assertIs(app.focused, initial, "opening hands the keyboard to initial_focus()")
            # click away: the press focuses `other`, and the WM must let it stay.
            await pilot.click(other, offset=(1, 0))
            await pilot.pause()
            self.assertIs(app.focused, other, "a deliberate in-window click is not overruled")
            # click back, then away again: the choice moves with the pointer and never snaps home.
            await pilot.click(initial, offset=(1, 0))
            await pilot.pause()
            self.assertIs(app.focused, initial)
            await pilot.click(other, offset=(1, 0))
            await pilot.pause()
            self.assertIs(app.focused, other, "and it survives the second click-back too")
            self.assertIs(app.screen.window_manager.active, record,
                          "the window was active throughout: this is the already-active branch")

    async def test_a_press_on_the_frame_re_asserts_the_initial_focus(self):
        """The negative half: chrome is not a choice, so §4's P7 promise still holds on the frame.

        Deliberately driven by a real press — no `set_focus(None)` stand-in, which is all the older §4
        test simulated. And the routing that makes it chrome is asserted rather than assumed: Textual's
        own `get_focusable_widget_at` resolves the border, the title bar and a non-focusable body
        region to the **`Window`** (`Window.can_focus` is True), which is precisely the state the
        predicate has to fall through on.
        """
        app = make_app()
        async with app.run_test(size=self.size) as pilot:
            await pilot.pause()
            record = await open_two(app, pilot)
            window, body = record.widget, record.content
            initial, other = body.query_one("#wm-initial"), body.query_one("#wm-other")
            screen = app.screen
            await pilot.click(other, offset=(1, 0))
            await pilot.pause()
            self.assertIs(app.focused, other)
            for label, target, offset in (
                ("the border", window, (0, 5)),
                ("the title bar", window.query_one(TitleBar), (3, 0)),
                ("a non-focusable body region", window.query_one(".window-content"), (2, 5)),
            ):
                with self.subTest(chrome=label):
                    app.set_focus(other)  # start from the deliberate choice every time
                    await pilot.pause()
                    point = (target.region.x + offset[0], target.region.y + offset[1])
                    self.assertIs(
                        screen.get_focusable_widget_at(*point),
                        window,
                        f"{label}: 8.2.8 names the frame, so the branch sees chrome, not a choice",
                    )
                    await pilot.mouse_down(target, offset=offset)
                    await pilot.pause()
                    self.assertIs(app.focused, initial, f"{label} re-asserts the window's own target")
                    await pilot.mouse_up(target, offset=offset)
                    await pilot.pause()
                    self.assertIs(app.focused, initial, "and the release does not undo it")

    async def test_a_press_that_left_the_keyboard_nowhere_still_homes_it(self):
        """§4 P7's original measurement, kept at the WM layer too: focus None must not stay None."""
        app = make_app()
        async with app.run_test(size=self.size) as pilot:
            await pilot.pause()
            record = await open_two(app, pilot)
            initial = record.content.query_one("#wm-initial")
            record.content.query_one("#wm-other").focus()
            await pilot.pause()
            app.set_focus(None)  # what a border press does on a classic wire
            await pilot.pause()
            self.assertIsNone(app.focused)
            await pilot.mouse_down(record.widget, offset=(0, 5))
            await pilot.pause()
            await pilot.mouse_up(record.widget, offset=(0, 5))
            await pilot.pause()
            self.assertIs(app.focused, initial, "the active window's body reclaims the keyboard")

    async def test_the_branch_decides_on_the_focus_owner_not_on_the_mouse(self):
        """The predicate itself, called directly: four focus states, four mandated outcomes.

        Every case above reaches the branch through an event; this one calls `focus()` on the record,
        so a refactor that moves or inverts the condition fails here even once event routing changes.
        `Widget.focus()` is deferred by 8.2.8 (`app.call_later`), hence the pause after each call.
        """
        app = make_app()
        async with app.run_test(size=self.size) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_two(app, pilot)
            body = record.content
            initial, other = body.query_one("#wm-initial"), body.query_one("#wm-other")
            # (1) focus on a focusable descendant of the active window → the user's choice stands.
            other.focus()
            await pilot.pause()
            manager.focus(record)
            await pilot.pause()
            self.assertIs(app.focused, other, "a descendant of the active window is a deliberate choice")
            # (2) focus on the frame → chrome → re-assert.
            app.set_focus(record.widget)
            await pilot.pause()
            manager.focus(record)
            await pilot.pause()
            self.assertIs(app.focused, initial, "the frame is not a choice: the window's target returns")
            # (3) focus nowhere at all → re-assert (§4 P7's case).
            app.set_focus(None)
            await pilot.pause()
            manager.focus(record)
            await pilot.pause()
            self.assertIs(app.focused, initial)
            # (4) focus in *another* window while this one is already active → not this window's
            # choice, so the keyboard comes home. The descendant case (1) must not, which is the
            # whole difference, and it is the frame/`None` cases (2) and (3) that keep §4 honest.
            second = await open_two(app, pilot, title="three")
            manager.focus(record)
            await pilot.pause()
            self.assertIs(manager.active, record, "the first window is the active one again")
            foreign = second.content.query_one("#wm-other")
            foreign.focus()
            await pilot.pause()
            self.assertIs(app.focused, foreign)
            manager.focus(record)
            await pilot.pause()
            self.assertIs(
                app.focused,
                initial,
                "a focus owned by a different window is not a choice this window must respect",
            )


    async def test_the_homing_is_called_for_chrome_and_never_for_a_choice(self):
        """The predicate's one observable effect, counted rather than inferred from the compositor.

        Focus identity is what the user sees, but 8.2.8 settles it a loop turn late (`Widget.focus`
        defers through `app.call_later`), so an identity assertion depends on how many pauses the
        harness happened to take. The call does not: `_keyboard_focus` must run exactly once per
        chrome press and not once for a press that landed on a focusable child. This is the case a
        refactor cannot pass by accident — restore the unconditional re-assert and the first
        assertion fails immediately, whatever the compositor ends up doing afterwards.
        """
        app = make_app()
        async with app.run_test(size=self.size) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_two(app, pilot)
            body = record.content
            initial, other = body.query_one("#wm-initial"), body.query_one("#wm-other")
            homed: list[str] = []
            real = manager._keyboard_focus

            def spy(target):
                homed.append(target.id)
                return real(target)

            with mock.patch.object(manager, "_keyboard_focus", spy):
                for target in (other, initial, other):  # three deliberate choices inside the window
                    await pilot.click(target, offset=(1, 0))
                    await pilot.pause()
                self.assertEqual(homed, [], "clicks on focusable children never homed the window")
                for label, target, offset in (
                    ("the border", record.widget, (0, 5)),
                    ("the title bar", record.widget.query_one(TitleBar), (3, 0)),
                ):
                    with self.subTest(chrome=label):
                        before = len(homed)
                        await pilot.mouse_down(target, offset=offset)
                        await pilot.pause()
                        await pilot.mouse_up(target, offset=offset)
                        await pilot.pause()
                        self.assertEqual(len(homed), before + 1, f"{label} re-homed exactly once")
                self.assertIs(app.focused, initial, "and the homing it did call was the window's own")


class BlankModal(ModalScreen):
    """A screen pushed over the desktop: it takes the release of a press the desktop opened."""

    def compose(self):
        yield Static("the dialog", id="dialog")


class MouseHygieneTest(unittest.IsolatedAsyncioTestCase):
    """Drag-select and window drags may outlive the mouse-up that was supposed to end them.

    Three facts about textual 8.2.8, each measured on this tree, drive everything below:

    * a `MouseDown` on a widget whose `ALLOW_SELECT` is True arms a drag-select on the **screen**,
      and only a `MouseUp` that reaches *that same screen* lowers it;
    * `Screen.selections` and the in-flight `_select_state` are pruned by nobody when the widgets
      they name are removed, and a detached widget's `text_selection` — the property Textual's own
      `visual.get_strips` reads when it paints — raises `NoScreen: node has no screen` (measured by
      reading it back from this tree);
    * while `App.mouse_captured` names a widget that is gone, `Screen._forward_event` fails its
      `find_widget`, answers `set_focus(None)` and **drops every later mouse event**.

    The symptom the owner reported — a window drag that "starts a drag-select and never releases
    it", and a crash when a window holding selected text is closed — is those three facts.
    """

    async def test_dragging_the_title_bar_selects_no_text(self):
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            record = await open_window(app, pilot, "a")
            layer = screen.query_one(WindowLayer)
            title_bar = record.widget.query_one(TitleBar)
            start = record.geometry
            await pilot.mouse_down(title_bar, offset=(3, 0))
            await pilot.pause()
            self.assertFalse(screen._selecting, "grabbing chrome armed a text drag")
            await pilot.hover(layer, offset=(start[0] + 40, start[1] + 12))
            await pilot.pause()
            self.assertGreater(record.widget.move_events, 0, "the window did not move")
            self.assertEqual(dict(screen.selections), {}, "the window drag selected the desktop")
            self.assertFalse(screen._selecting)
            await pilot.mouse_up(layer, offset=(start[0] + 40, start[1] + 12))
            await pilot.pause()
            self.assertFalse(screen._selecting)
            self.assertIsNone(app.mouse_captured)

    async def test_dragging_the_corner_selects_no_text(self):
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            record = await open_window(app, pilot, "a", cols=40, rows=10)
            layer = screen.query_one(WindowLayer)
            grip = (record.x + record.cols - 1, record.y + record.rows - 1)
            await pilot.mouse_down(record.widget, offset=(record.cols - 1, record.rows - 1))
            await pilot.pause()
            await pilot.hover(layer, offset=(grip[0] + 10, grip[1] + 6))
            await pilot.pause()
            self.assertEqual((record.cols, record.rows), (50, 16))
            self.assertEqual(dict(screen.selections), {}, "the resize drag selected the desktop")
            self.assertFalse(screen._selecting)

    async def test_chrome_grab_leaves_a_finished_selection_alone_but_never_extends_it(self):
        """The chrome is not content, and the user's finished selection is still theirs."""
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            record = await open_window(app, pilot, "a")
            layer = screen.query_one(WindowLayer)
            body = record.widget.query_one(".window-content")
            await pilot.mouse_down(body, offset=(0, 1))
            await pilot.hover(layer, offset=(body.region.x + 12, body.region.y + 1))
            await pilot.mouse_up(layer, offset=(body.region.x + 12, body.region.y + 1))
            await pilot.pause()
            self.assertFalse(screen._selecting)
            self.assertTrue(screen.selections, "the body drag should have selected the body")
            frozen = dict(screen.selections)
            # grab the title bar and sweep the pointer across the desktop
            await pilot.mouse_down(record.widget.query_one(TitleBar), offset=(3, 0))
            await pilot.hover(layer, offset=(record.x + 60, record.y + 20))
            await pilot.hover(layer, offset=(record.x + 2, record.y + 2))
            await pilot.mouse_up(layer, offset=(record.x + 2, record.y + 2))
            await pilot.pause()
            self.assertEqual(dict(screen.selections), frozen,
                             "moving a window rewrote the selection the user had made")

    async def test_closing_a_window_drops_the_selection_it_held(self):
        """The reported crash shape: a selection whose widgets have effectively vanished."""
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            record = await open_window(app, pilot, "a")
            layer = screen.query_one(WindowLayer)
            body = record.widget.query_one(".window-content")
            await pilot.mouse_down(body, offset=(0, 0))
            await pilot.hover(layer, offset=(body.region.x + 10, body.region.y + 1))
            await pilot.pause()
            self.assertTrue(screen._selecting, "no drag was in flight to begin with")
            screen.window_manager.close(record)
            await pilot.pause()
            self.assertEqual(dict(screen.selections), {},
                             "a closed window left its highlight behind")
            self.assertFalse(any(not widget.is_attached for widget in screen.selections))
            self.assertFalse(screen._selecting, "the vanished selection stayed latched")
            # and the pointer must not resurrect it: motion after the close selects nothing
            await pilot.hover(layer, offset=(60, 20))
            await pilot.hover(layer, offset=(12, 8))
            await pilot.pause()
            self.assertEqual(dict(screen.selections), {})
            self.assertFalse(screen._selecting)
            self.assertIsNone(app._exception)

    async def test_closing_a_dragged_window_gives_the_mouse_back(self):
        """A window removed mid-drag: its release can never arrive, so the drag must not wait for it."""
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            record = await open_window(app, pilot, "a")
            layer = screen.query_one(WindowLayer)
            await pilot.mouse_down(record.widget.query_one(TitleBar), offset=(3, 0))
            await pilot.hover(layer, offset=(record.x + 30, record.y + 10))
            await pilot.pause()
            self.assertIs(app.mouse_captured, record.widget)
            window = record.widget
            keep = await open_window(app, pilot, "b")
            frozen = keep.geometry
            screen.window_manager.close(record)
            await pilot.pause()
            self.assertIsNone(app.mouse_captured, "a removed window kept the mouse")
            self.assertIsNone(window._drag)
            # the surviving window must not be dragged by the next pointer movement
            await pilot.hover(layer, offset=(keep.x + 50, keep.y + 16))
            await pilot.pause()
            self.assertEqual(keep.geometry, frozen, "a later window inherited the lost drag")
            self.assertIsNone(app._exception)

    async def test_a_lost_release_ends_at_the_next_press(self):
        """The SGR protocol reports one press per release, so a second press proves the first release was lost."""
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            record = await open_window(app, pilot, "a")
            layer = screen.query_one(WindowLayer)
            title_bar = record.widget.query_one(TitleBar)
            await pilot.mouse_down(title_bar, offset=(3, 0))
            await pilot.hover(layer, offset=(record.x + 24, record.y + 8))
            await pilot.pause()
            dragged = record.geometry
            self.assertIsNotNone(record.widget._drag)
            # no mouse_up: the byte never arrived. The next press anywhere ends the old drag —
            # and `Pilot.mouse_down` posts its own move first, which is exactly the last motion
            # the terminal would report while it still believed the button was down.
            landing = (record.x + 60, record.y + 30)
            await pilot.mouse_down(layer, offset=landing)
            await pilot.pause()
            self.assertIsNone(record.widget._drag, "the drag survived the press that replaced it")
            self.assertIsNone(app.mouse_captured, "the capture survived the press that replaced it")
            pinned = record.geometry
            self.assertNotEqual(pinned, dragged)  # the drag ran up to the press, and no further
            # A release at the press's own offset is an ordinary click, and 8.2.8's rule for that
            # is to drop the highlight: after it the desktop is back to a clean state.
            await pilot.mouse_up(layer, offset=landing)
            await pilot.pause()
            self.assertFalse(screen._selecting, "a properly closed click left the latch up")
            self.assertEqual(dict(screen.selections), {})
            await pilot.hover(layer, offset=(6, 4))
            await pilot.hover(layer, offset=(70, 24))
            await pilot.pause()
            self.assertEqual(record.geometry, pinned, "the pointer still dragged the window")

    async def test_hiding_a_dragged_window_releases_the_mouse(self):
        """A `display: none` window is out of the hit test, so its own release can never find it."""
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            manager = screen.window_manager
            record = await open_window(app, pilot, "a")
            layer = screen.query_one(WindowLayer)
            await pilot.mouse_down(record.widget.query_one(TitleBar), offset=(3, 0))
            await pilot.hover(layer, offset=(record.x + 20, record.y + 6))
            await pilot.pause()
            self.assertTrue(manager.minimise(record))
            await pilot.pause()
            self.assertIsNone(app.mouse_captured, "a minimised window kept the mouse")
            self.assertIsNone(record.widget._drag)

    async def test_a_release_on_another_screen_does_not_latch_the_desktop(self):
        """Press on the desktop, release on a dialog: the desktop never sees the release."""
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            record = await open_window(app, pilot, "a")
            layer = screen.query_one(WindowLayer)
            body = record.widget.query_one(".window-content")
            await pilot.mouse_down(body, offset=(0, 0))
            await pilot.hover(layer, offset=(body.region.x + 8, body.region.y + 1))
            await pilot.pause()
            self.assertTrue(screen._selecting, "the drag was never armed")
            app.push_screen(BlankModal())
            await pilot.pause()
            await pilot.mouse_up(app.screen, offset=(10, 5))  # the dialog gets the release
            await pilot.pause()
            app.pop_screen()
            await pilot.pause()
            self.assertIs(app.screen, screen)
            self.assertFalse(screen._selecting, "the desktop kept latching a finished drag")
            before = dict(screen.selections)
            await pilot.hover(layer, offset=(60, 18))
            await pilot.hover(layer, offset=(10, 6))
            await pilot.pause()
            self.assertEqual(dict(screen.selections), before, "the pointer went on selecting")

    async def test_the_body_is_still_selectable_content(self):
        """The fix is about chrome and lost releases, never about taking selection away from apps."""
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            record = await open_window(app, pilot, "a")
            layer = screen.query_one(WindowLayer)
            body = record.widget.query_one(".window-content")
            self.assertTrue(body.allow_select)
            await pilot.mouse_down(body, offset=(0, 1))
            await pilot.hover(layer, offset=(body.region.x + 12, body.region.y + 1))
            await pilot.mouse_up(layer, offset=(body.region.x + 12, body.region.y + 1))
            await pilot.pause()
            self.assertTrue(screen.selections, "a body drag stopped selecting text")
            self.assertIsNotNone(screen.get_selected_text())
            self.assertFalse(screen._selecting)

    async def test_a_stuck_drag_yields_to_the_next_press(self):
        """A press while a drag is still in flight is proof the previous release was lost.

        Measured on 8.2.8: `Screen._forward_event` routes a `MouseDown` to the *capturing*
        widget rather than to whatever is under the pointer, so a stuck capture cannot be handed
        over to the window the user is now aiming at — the press that finds it can only end it.
        What this pins is the part the desktop owns: after that press the stuck window holds no
        drag, nobody holds the mouse, and pointer motion moves nothing again.

        Deliberately no geometry assertions here: a moved window's place in the compositor is
        refreshed on the next layout pass, so which widget a synthetic press lands on right after
        a drag is Textual's business, not the desktop's, and the house rule in this file's
        docstring (aim at the layer, not at a widget that has just moved) exists for that reason.
        """
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            layer = screen.query_one(WindowLayer)
            record = await open_window(app, pilot, "a")
            await pilot.mouse_down(layer, offset=(record.x + 3, record.y + 1))
            await pilot.hover(layer, offset=(record.x + 20, record.y + 8))
            await pilot.pause()
            self.assertIsNotNone(record.widget._drag, "the first press did not arm a drag")
            self.assertIs(app.mouse_captured, record.widget)

            await pilot.mouse_down(layer, offset=(record.x + 30, record.y + 14))
            await pilot.pause()
            self.assertIsNone(record.widget._drag, "the drag survived the press that replaced it")
            self.assertIsNone(app.mouse_captured, "the capture survived the press that replaced it")
            self.assertFalse(screen._selecting, "a press left the selection latch up")
            settled = record.geometry
            await pilot.hover(layer, offset=(6, 4))
            await pilot.hover(layer, offset=(70, 24))
            await pilot.pause()
            self.assertEqual(record.geometry, settled, "the pointer still dragged the window")

    async def test_the_release_door_closes_when_the_capture_moves(self):
        """The `MouseRelease` door itself: 8.2.8 tells the *previous* capturer that it lost.

        A scrollbar drag, an `Input` caret drag or any other widget that captures the mouse
        replaces a window's stuck capture without that window ever seeing a `MouseUp`; Textual's
        contract is the `MouseRelease` it posts to the widget it displaced (verified in
        `App.capture_mouse`, and measured here: the message arrives, the drag is gone, the window
        stops following the pointer). The door is driven directly because it is a contract, not a
        gesture: making it depend on where a synthetic press lands would test the compositor.
        """
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            layer = screen.query_one(WindowLayer)
            record = await open_window(app, pilot, "a")
            await pilot.mouse_down(layer, offset=(record.x + 3, record.y + 1))
            await pilot.hover(layer, offset=(record.x + 18, record.y + 6))
            await pilot.pause()
            self.assertIsNotNone(record.widget._drag)
            pinned = record.geometry
            app.capture_mouse(screen)  # displaced, exactly as another capturer displaces it
            await pilot.pause()
            self.assertIsNone(record.widget._drag, "MouseRelease did not end the drag")
            await pilot.hover(layer, offset=(record.x + 40, record.y + 14))
            await pilot.pause()
            self.assertEqual(record.geometry, pinned, "a displaced window went on being dragged")

    async def test_chrome_declares_itself_not_selectable(self):
        """The declaration is the fix, so the classes are pinned, not just their behaviour."""
        self.assertFalse(TitleBar.ALLOW_SELECT)
        self.assertFalse(CloseButton.ALLOW_SELECT)
        self.assertTrue(Window.ALLOW_SELECT)  # the frame: content may still be swept
        self.assertTrue(PlaceholderBody("x").allow_select)


class KeyboardTest(unittest.IsolatedAsyncioTestCase):
    async def test_tab_cycles_windows(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a")
            b = await open_window(app, pilot, "b")
            manager.focus(a)
            await pilot.press("tab")
            await pilot.pause()
            self.assertIs(manager.active, b)
            await pilot.press("shift+tab")
            await pilot.pause()
            self.assertIs(manager.active, a)

    async def test_ctrl_w_closes_the_active_window(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            await open_window(app, pilot, "a")
            await pilot.press("ctrl+w")
            await pilot.pause(0.1)
            self.assertEqual(manager.count, 0)

    async def test_ctrl_n_minimises_the_active_window(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a")
            await pilot.press("ctrl+n")
            await pilot.pause()
            self.assertEqual(record.state, WindowState.MINIMISED)

    async def test_window_keys_are_harmless_with_an_empty_desktop(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            for key in ("tab", "ctrl+w", "ctrl+n"):
                await pilot.press(key)
            await pilot.pause()
            self.assertTrue(app.is_running)
            self.assertEqual(app.screen.window_manager.count, 0)

    async def test_ctrl_o_is_gone_with_the_p1_scaffolding(self):
        """P2 replaced the demo window with real apps; the key must do nothing, not open a window."""
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+o")
            await pilot.pause()
            self.assertEqual(app.screen.window_manager.count, 0)

    async def test_q_still_quits_with_windows_open(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await open_window(app, pilot, "a")
            await pilot.press("q")
            await pilot.pause()
            self.assertFalse(app.is_running)


class HelpAppTest(unittest.IsolatedAsyncioTestCase):
    """C4 ruling R1: `?` opens the Help **app**, and the derived key table is the shell's.

    Retarget, not removal, named line by line:

    * `test_help_opens_as_a_modal_and_closes_on_escape` → `test_the_help_chord_opens_the_app_
      window`: the destination changed from a `ModalScreen` push to a WM window on the same layer
      as every other app, closed by the desktop's own `ctrl+w` through the WM's one close path. The
      focus claim survives in its new form: closing the sheet must return the keyboard to a window,
      not to the bare desktop.
    * `test_help_does_not_stack` → `test_the_help_window_does_not_stack`: "one sheet on screen" was
      a screen-stack depth; it is now §3's singleton — `?` twice is one window, refocused.
    * the two table guards keep their bodies and lose their dead import: they read
      `shell/actions.py:table()`, the derivation the retired overlay owned (R3).
    """

    async def test_the_help_chord_opens_the_app_window(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            record = await open_window(app, pilot, "a")
            await pilot.press("?")
            await pilot.pause()
            manager = app.screen.window_manager
            help_record = manager.record_for_app("help")
            self.assertIsNotNone(help_record, "? did not open the Help app")
            self.assertIsInstance(help_record.content, HelpView)
            self.assertIs(manager.active, help_record, "the sheet did not take the keyboard")
            self.assertIsInstance(app.screen, WorkspaceScreen, "a screen was pushed; help is a window")
            # §4's focus rule, restated for a window instead of a modal: closing the sheet leaves a
            # focused window behind, and the other one is still on the layer.
            await pilot.press("ctrl+w")
            await pilot.pause()
            self.assertIsNone(manager.record_for_app("help"), "ctrl+w did not close the sheet")
            self.assertEqual(manager.count, 1)
            self.assertIsNotNone(manager.active, "closing the sheet parked the keyboard nowhere")

    async def test_the_help_window_does_not_stack(self):
        """§3's singleton is the new "one sheet on screen": the chord twice is one window."""
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.press("?")
            await pilot.pause()
            first = app.screen.window_manager.record_for_app("help")
            depth = len(app.screen_stack)
            await pilot.press("?")
            await pilot.pause()
            self.assertEqual(len(app.screen_stack), depth, "a screen was stacked")
            self.assertEqual(app.screen.window_manager.count, 1, "? opened a second window")
            self.assertIs(app.screen.window_manager.record_for_app("help"), first)

    def test_every_documented_key_is_actually_bound(self):
        """The help table cannot drift from the real bindings (§4).

        C4 retarget (named, and strengthened on the way): the table is `shell/actions.py:table()`,
        and the class list loses the retired overlay and gains the five surfaces that really answer
        the documented `escape` — the chord used to be covered by `KeyHelpScreen`'s own binding, so
        dropping the overlay alone would have turned a true line into a drift failure. The
        keyless row the table now carries (§14's maximise) is asserted from the other side: it must
        name a feature that has NO trigger anywhere, which is the same pin the overlay gave by
        never containing a key it had no binding for.
        """
        bound = {
            binding.key
            for screen in (
                NhsdApp, WorkspaceScreen, PromptScreen, ConfirmScreen, ChoiceScreen,
                StartMenuScreen, NotificationHistoryScreen,
            )
            for binding in screen.BINDINGS
        }
        # `ctrl+p` is not a class binding: textual adds it to the *instance* when the command palette
        # is enabled, which is exactly what P3 turns on (§11). A check on class vars alone would
        # report the palette key as documented-but-unbound.
        bound |= {binding.key for _key, binding in NhsdApp()._bindings}
        # §11 P11: the terminal surface's scrollback chords are handled in its `_on_key`
        # (the surface *is* the keyboard there — no Binding objects), and the surface's
        # own key set is the other half of "actually bound".
        from nhsd.apps.terminal.surface import _SCROLL_KEYS

        bound |= set(_SCROLL_KEYS)
        documented = actions.table(NhsdApp, WorkspaceScreen)
        unbound = {
            key
            for key, _what in documented
            if key and not key.startswith(("drag", "click")) and key not in bound
        }
        self.assertEqual(unbound, set())
        # The keyless half: exactly one row states "nothing is bound", it is the §14 maximise
        # statement, and no binding anywhere on the desktop answers a maximise action.
        keyless = [what for key, what in documented if not key]
        self.assertEqual(len(keyless), 1, f"the keyless row is not unique: {keyless}")
        self.assertIn("maximise", keyless[0].lower(), "the keyless row must be §14's maximise pin")
        self.assertEqual(
            [
                binding.key
                for binding in list(NhsdApp.BINDINGS) + list(WorkspaceScreen.BINDINGS)
                if "maximis" in binding.action
            ],
            [],
            "the sheet says nothing is bound to maximise — and something is",
        )
        # And every documented mouse/chord key that IS a desktop binding is still reachable:
        # `NOT_FORWARDED` is asserted against the same table by `tests/test_help.py`.
        self.assertIn("ctrl+t", {key for key, _what in documented}, "the surviving rail left the sheet")

    def test_the_help_table_is_derived_from_the_real_bindings(self):
        """2026-12-01, the structural half of the drift fix: every class binding with a
        description lands in the table automatically, with *its own* description text — a hand-
        kept list is exactly how `alt+2` once read as a workspace binding the classic SSH wire
        cannot even send. C2 ruling R2 retired that family outright, and with it the derivation's
        one grouping policy — the old `alt+digit` assertions (family-truthiness, the grouped
        single line, the span wording) are deleted there by name, not silently: the general
        documented⇔bound pass and the confirmed `ctrl+pageup`/`ctrl+pagedown` pins below are
        exactly what that test asserted on every other binding, unchanged, and
        `test_every_documented_key_is_actually_bound` stays the backstop.

        C4 retarget (named): `KEY_HELP` is `actions.table(NhsdApp, WorkspaceScreen)` — the same
        function, moved onto the spine it derives from (R3), read the same way by the Help window
        it feeds. Nothing about the assertion changed: bound-with-a-description ⇒ in the table,
        with the binding's own words.
        """
        documented = dict(actions.table(NhsdApp, WorkspaceScreen))
        for screen in (NhsdApp, WorkspaceScreen):
            for binding in screen.BINDINGS:
                if not binding.description:
                    continue
                self.assertIn(binding.key, documented, f"{binding.key} is bound but the table lost it")
                self.assertEqual(documented[binding.key], binding.description)
        # The confirmed defect, pinned as a sentence: the pair the owner verified on solaris is
        # documented with the bindings' own words, whatever the file's prose later says.
        described = {b.key: b.description for b in WorkspaceScreen.BINDINGS}
        self.assertEqual(documented["ctrl+pageup"], described["ctrl+pageup"])
        self.assertEqual(documented["ctrl+pagedown"], described["ctrl+pagedown"])
        # C4's own half of the same claim: the re-pointed chord keeps the label the bindings carry,
        # so the sheet cannot advertise a destination the registry does not name.
        self.assertEqual(documented["question_mark"], described["question_mark"])


class PanelHintTest(unittest.TestCase):
    """C4 (reusing `test_menubar.py::MenuBarHintConsistencyTest`'s pattern, as the design asks).

    The top bar's hint line is one marked literal (§11 P21: it must not be composed from
    variables), so its agreement with the real key tables is guarded by test rather than by
    construction — exactly the posture the menu sheet's hint took on 2026-12-06 when the hand-typed
    line had drifted onto the wrong chords. C4 is the chunk that proves the pin bites: it changed
    the `ctrl+p` claim ("apps" → "apps+actions", ruling E) and re-pointed `?` at a new destination,
    and both edits are only safe because this test reads the hint against the shipped bindings.
    """

    #: hint word -> the action the panel promises that key reaches. `q` is §14's shutdown door
    #: (`NhsdApp.action_quit_desktop`), `?` is C4's rail, `ctrl+r` the run prompt; `ctrl+p` is
    #: Textual's injected palette key, which has no nhsd action to name — its proof is the
    #: instance-binding check below, the same route `test_every_documented_key_is_actually_bound`
    #: uses for the identical fact.
    _WORDS = {
        "q": "quit_desktop",
        "?": "open_app('help')",
        "ctrl+r": "run_command",
    }

    def _tokens(self, text: str) -> list[tuple[str, str]]:
        """The `key word` pairs of the hint, markup stripped, in the order a user reads them."""
        body = text.replace("[b]", "").replace("[/]", "")
        pairs = []
        for token in body.split(" · "):
            key, _, word = token.partition(" ")
            if key:
                pairs.append((key, word))
        return pairs

    def test_the_hint_is_one_marked_literal(self):
        """§21's rule, pinned on the string the chunk edited: no f-string, no concatenation."""
        source = (PACKAGE_ROOT / "shell" / "panel.py").read_text(encoding="utf-8")
        line = next(
            line for line in source.splitlines() if line.startswith("HINTS = ")
        )
        self.assertTrue(line.startswith('HINTS = _("') and line.rstrip().endswith('")'),
                        f"the hint stopped being one marked literal: {line}")

    def test_every_advertised_key_is_real(self):
        # The table stores binding IDENTIFIERS (`question_mark`); the hint shows what a human reads
        # (`?`), so the comparison runs through the moved display map — the same one the Help sheet
        # renders with. That indirection is the point of the pin: an advertised key must exist on
        # both sides of it.
        documented = {
            actions.chord_display(key): what
            for key, what in actions.table(NhsdApp, WorkspaceScreen)
        }
        palette_keys = {binding.key for _key, binding in NhsdApp()._bindings}
        pairs = self._tokens(HINTS)
        self.assertEqual(
            [key for key, _word in pairs], ["q", "?", "ctrl+p", "ctrl+r"],
            "the hint's key column drifted from the doors it advertises",
        )
        for key, word in pairs:
            if key == "ctrl+p":
                self.assertIn("ctrl+p", palette_keys, f"{key} {word}: the palette key is not live")
                continue
            self.assertIn(key, documented, f"{key} {word}: the panel advertises an unbound key")
        # And each word still names the action the desktop answers with.
        answers = {
            binding.action
            for binding in list(NhsdApp.BINDINGS) + list(WorkspaceScreen.BINDINGS)
        }
        for key, action in self._WORDS.items():
            self.assertIn(action, answers, f"{key} no longer reaches {action}")
        shown = {chord: action for chord, action in (
            (actions.chord_display(binding.key), binding.action)
            for binding in list(NhsdApp.BINDINGS) + list(WorkspaceScreen.BINDINGS)
        )}
        for key, action in self._WORDS.items():
            self.assertEqual(shown.get(key), action, f"the hint puts {action} on the wrong key")

    def test_the_hint_names_the_palette_as_apps_and_actions(self):
        """Ruling E, pinned as a word: after C3 the palette answers apps *and* actions, and a hint
        that says only "apps" under-describes the desktop's main door."""
        pairs = dict(self._tokens(HINTS))
        self.assertEqual(pairs.get("ctrl+p"), "apps+actions",
                         f"the ctrl+p hint says {pairs.get('ctrl+p')!r}")
        self.assertEqual(pairs.get("?"), "help", "the ? chord still leads to the help surface")


class TerminalSizeTest(unittest.IsolatedAsyncioTestCase):
    async def test_three_windows_are_usable_at_the_minimum_supported_size(self):
        app = make_app()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{n}") for n in range(3)]
            # the §7 floor's area: 24 rows minus panel, separator row and taskbar.
            self.assertEqual(manager.area, (80, 21))
            for record in records:
                self.assertGreaterEqual(record.content_size[0], 10)
                self.assertGreaterEqual(record.content_size[1], 3)
                self.assertLessEqual(record.x + record.cols, 80)
                self.assertLessEqual(record.y + record.rows, 21)
            self.assertTrue(app.query("#window-layer"))
            self.assertTrue(app.query(DesktopPanel))

    async def test_too_small_takes_precedence_and_preserves_the_windows(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a")
            await pilot.resize_terminal(70, 20)
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)
            self.assertEqual(manager.count, 1)
            self.assertIs(manager.active, record)
            await pilot.resize_terminal(100, 30)
            await pilot.pause()
            self.assertIsInstance(app.screen, WorkspaceScreen)
            self.assertEqual(app.screen.window_manager.count, 1)
            self.assertIs(app.screen.focused, record.widget)

    async def test_shrinking_below_the_windows_clamps_instead_of_orphaning(self):
        app = make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "a", cols=120, rows=30)
            manager.apply_desired(record, 15, 9, 120, 30)
            await pilot.resize_terminal(100, 26)
            await pilot.pause()
            self.assertLessEqual(record.cols, 100)
            self.assertLessEqual(record.rows, 24)
            self.assertLessEqual(record.x + record.cols, 100)
            self.assertGreaterEqual(record.y, 0)

    async def test_desktop_area_is_rows_minus_the_two_strips(self):
        """§4's arithmetic, with the panel's post-P23 separator row counted: the name keeps
        the two *strips* it was written for; the third subtracted line is the `margin-bottom`
        row under the panel (`shell/panel.py`), space rather than a strip."""
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            self.assertEqual(app.screen.window_manager.area, (100, 27))
            await pilot.resize_terminal(110, 35)
            await pilot.pause()
            self.assertEqual(app.screen.window_manager.area, (110, 32))


class TaskbarSyncTest(unittest.IsolatedAsyncioTestCase):
    async def test_no_windows_means_no_buttons(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            self.assertEqual(app.query_one(Taskbar).window_count(), 0)

    async def test_window_buttons_keep_a_two_button_floor_at_every_width(self):
        """§11 P23 item F: the hint line used to squeeze the button strip out of the row.

        Measured before the fix, five windows open: the `1fr` `#window-buttons` region was
        **1 cell wide at 80 columns and 11 at 100** — not even the first button (14) could
        be shown whole, because `#window-buttons` was the only shrinkable child while the
        tray chip, `⏻ session` and the hint line were all `width: auto`. The fix is a
        min-width floor of two full buttons; the hint then yielded its tail (which the screen
        edge already clipped at the floor) until the 2026-10-18 refactor moved the line up to
        the panel — the floor holds either way, and extra buttons clip inside the region in
        opening order. Regions are the layout state — this asserts geometry, not pixels.
        """
        from nhsd.shell.taskbar import (
            BUTTON_WIDTH, ClockChip, StartButton, TrayButton,
            WindowButtons, WorkspaceSwitcher,
        )

        for size in ((80, 24), (100, 30)):
            with self.subTest(size=size):
                app = make_app()
                async with app.run_test(size=size) as pilot:
                    await pilot.pause()
                    for index in range(5):
                        await open_window(app, pilot, f"window {index} long")
                    await pilot.pause()
                    taskbar = app.query_one(Taskbar)
                    area = taskbar.query_one(WindowButtons)
                    self.assertGreaterEqual(
                        area.region.width, 2 * BUTTON_WIDTH,
                        "two whole buttons must fit the strip whatever the hint needs",
                    )
                    buttons = list(taskbar.query(WindowButton))
                    self.assertEqual(len(buttons), 5)
                    for button in buttons[:2]:
                        self.assertLessEqual(
                            button.region.x + button.region.width,
                            area.region.x + area.region.width,
                            "the first buttons are inside the clipped region, not under the chips",
                        )
                    strip_right = taskbar.region.x + taskbar.region.width
                    chips = [
                        taskbar.query_one(StartButton),
                        taskbar.query_one(TrayButton),
                        taskbar.query_one(WorkspaceSwitcher),
                    ]
                    clock = taskbar.query_one_optional(ClockChip)  # make_app runs with the clock off
                    if clock is not None:
                        chips.append(clock)
                    for chip in chips:
                        self.assertLessEqual(chip.region.x + chip.region.width, strip_right,
                                             "the start, tray, switcher and clock chips keep "
                                             "their reach (the `⏻ session` chip left the row "
                                             "for the panel on 2026-12-03 — development-notes)")
                    # The hint text itself is unchanged by the layout fix (P20's contract).
                    # It rides the panel's right section since the 2026-10-18 refactor — the
                    # same sentence, one storey up.
                    self.assertIn("ctrl+p", app.query_one(PanelHints).build_text())

    async def test_one_button_per_window(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await open_window(app, pilot, "alpha")
            await open_window(app, pilot, "beta")
            await pilot.pause()
            labels = [button.label for button in app.query(WindowButton)]
            self.assertEqual(len(labels), 2)
            self.assertTrue(any("alpha" in label for label in labels))
            self.assertTrue(any("beta" in label for label in labels))

    async def test_active_and_inactive_markers_are_both_present(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "a")
            b = await open_window(app, pilot, "b")
            labels = [button.label for button in app.query(WindowButton)]
            self.assertTrue(any(label.startswith("●") for label in labels), labels)
            self.assertTrue(any(label.startswith("○") for label in labels), labels)
            manager.focus(a)
            await pilot.pause()
            manager.focus(b)
            await pilot.pause()
            self.assertEqual(len(list(app.query(WindowButton))), 2)  # never duplicated

    async def test_minimised_marker(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "solo")
            manager.minimise(record)
            await pilot.pause()
            labels = [button.label for button in app.query(WindowButton)]
            self.assertTrue(any(label.startswith("-") for label in labels), labels)

    async def test_closed_window_leaves_no_stale_button(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "alpha")
            await open_window(app, pilot, "beta")
            manager.close(a)
            await pilot.pause(0.1)
            taskbar = app.query_one(Taskbar)
            self.assertEqual(taskbar.window_count(), 1)
            labels = [button.label for button in app.query(WindowButton)]
            self.assertEqual(len(labels), 1)
            self.assertIn("beta", labels[0])

    async def test_clicking_the_active_window_button_does_nothing(self):
        """Confirmed 2026-10-03: taskbar clicks focus/restore, they do not toggle minimise."""
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            a = await open_window(app, pilot, "alpha")
            b = await open_window(app, pilot, "beta")
            manager.focus(b)
            await pilot.pause()
            before = [r.id for r in manager.z_order]
            button = [item for item in app.query(WindowButton) if item.record_id == b.id][0]
            await pilot.click(button)
            await pilot.pause()
            self.assertIs(manager.active, b)
            self.assertEqual(b.state, WindowState.NORMAL)
            self.assertEqual([r.id for r in manager.z_order], before)
            self.assertEqual(app.query_one(Taskbar).window_count(), 2)

    def test_panel_keeps_the_p0_hint_surface(self):
        """The surface moved storeys, and the door moved into it — shape otherwise kept.

        P0's contract was that `set_context` feeds the hint line; the 2026-10-18 layout
        refactor moved the line from the taskbar to the panel keeping both methods. The
        2026-12-03 relocation (owner decision, recorded in
        `architecture/development-notes.md`) changed *what the row ends with*: `set_context`
        still accepts and stores the source (signature unchanged — the workspace still hands
        it down), the hint line stops painting the ` cfg …` tail, the debug marker still
        lands, and `SessionButton` — the door whose position the text gave up — is a panel
        child. The config source itself is shown by About and the Control Panel status line.
        """
        panel = DesktopPanel(show_hostname=True, show_terminal_info=True)
        panel.set_context(source=None, debug=False)
        text = panel.hints.build_text()
        self.assertNotIn("defaults only", text)
        panel.set_context(source="/tmp/x.json", debug=True)
        text = panel.hints.build_text()
        self.assertNotIn("/tmp/x.json", text, "the cfg text was replaced by the session door")
        self.assertIn("debug", text)
        self.assertIsInstance(panel.session, SessionButton)


if __name__ == "__main__":
    unittest.main()
