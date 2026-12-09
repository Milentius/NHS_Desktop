"""§11 P20 — tiling: the placement algebra, the window manager's second mode, and the file.

Five halves, in the order the phase was built:

* `GridGeometryTest` is pure and terminal-free — the table-driven placement tests §11 P20's first gate
  asks for. Sizes from the 80×24 floor to 200×60, the zero- and one-window cases, the shape sweep,
  the capacity rule and the refusal that follows from it, asserted as invariants (bounds, overlap,
  coverage, floor) rather than as eyeballed pictures.
* `TiledWorkspaceTest` runs the real window manager headless: the transitions that change the visible
  set (open, close, minimise, restore, maximise, workspace switch, move) and the exact-restore
  contract.
* `TiledKeysTest` presses the documented chords on a live desktop — the byte-level proof is the
  real-pty harness (`.qwen/tmp/pty_p20.py`), because §0's P6/P7 rule says a headless press is not
  evidence a key works on the wire. What this class pins is that the binding exists, is priority, and
  reaches the action, and that nothing else in the desktop or in Textual claims the chord.
* `TiledResizeTest` is gate 4: a resize storm re-tiles on the existing threshold-gated `Resize` path,
  with no push/pop, no mount churn, and a measured per-event cost against the floating baseline.
* `TiledSessionTest` is gate 5: the layout survives a restart, a hand-written pre-P20 file boots
  warning-free as floating, and garbage in the new field degrades the way every other session field
  does.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from textual.geometry import Size
from textual.widgets import DataTable

from nhsd.app import NhsdApp
from nhsd.apps.help.view import HelpView
from nhsd.services.session import SCHEMA_VERSION, SessionService
from nhsd.settings import LAYOUT_MODES as SETTINGS_LAYOUTS
from nhsd.settings import default_config, validate
from nhsd.shell import actions
from nhsd.shell.panel import PanelHints
from nhsd.shell.taskbar import Taskbar
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.wm import geometry
from nhsd.wm.geometry import FLOATING, LAYOUT_MODES, TILED
from nhsd.wm.record import WindowRecord, WindowState
from nhsd.wm.window import Window
from tests.helpers import PlaceholderBody, wait_until
from tests.test_session import _close_quietly, _pilot, desktop_env

MIN_COLS, MIN_ROWS = geometry.MINIMUM_SIZE

#: Terminal sizes the gate names, 80×24 → 200×60, expressed as *layer* areas: §4's desktop is the
#: layer between panel and taskbar, so each row count below is the terminal's rows minus two strips.
LAYER_SIZES: tuple[tuple[int, int], ...] = (
    (80, 22),    # exactly the 80×24 floor
    (80, 23),    # one row of slack at the floor
    (96, 28),
    (100, 28),   # the pty harness's 100×30 terminal
    (120, 33),
    (140, 38),
    (160, 48),
    (200, 58),   # 200×60: the top of the tested range
    (100, 22),   # narrow and short: the capacity boundary is 2×2
    (200, 22),   # wide but short: rows are the limit, not columns
    (80, 58),    # tall but narrow: columns are the limit, not rows
)

#: Every shape the ratio key can pin, plus the automatic one (`None`) and requests past the cap.
SHAPES: tuple[int | None, ...] = (None, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 40)


def audit(rectangles, area_cols, area_rows, count, enforce_floor=True) -> None:
    """Assert the four invariants over a returned arrangement, cell by cell.

    A 200×58 layer is 11 600 cells, which costs nothing to walk, and walking it is the honest way to
    check bounds, overlap *and* coverage at once: every cell inside, none shared twice, and the count
    equal to the layer's, means the union is the layer.
    """
    assert len(rectangles) == count, f"{count} windows, {len(rectangles)} rectangles"
    cells = set()
    for x, y, cols, rows in rectangles:
        assert cols >= 1 and rows >= 1, f"degenerate rectangle {(x, y, cols, rows)}"
        assert x >= 0 and y >= 0, f"out of bounds at origin: {(x, y, cols, rows)}"
        assert x + cols <= area_cols, f"past the right edge: {(x, y, cols, rows)} in {area_cols}"
        assert y + rows <= area_rows, f"past the bottom edge: {(x, y, cols, rows)} in {area_rows}"
        if enforce_floor:
            assert cols >= MIN_COLS and rows >= MIN_ROWS, f"below the floor: {(x, y, cols, rows)}"
        for row in range(y, y + rows):
            for column in range(x, x + cols):
                assert (column, row) not in cells, f"overlap at {(column, row)}"
                cells.add((column, row))
    if count:
        assert len(cells) == area_cols * area_rows, (
            f"coverage: {len(cells)} of {area_cols * area_rows} cells filled"
        )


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


def resize(pilot, columns: int, rows: int) -> None:
    """Deliver a Resize the way the driver does (post_message is synchronous dispatch)."""
    from textual.events import Resize

    pilot.app.post_message(Resize.from_dimensions(Size(columns, rows), None))


class GridGeometryTest(unittest.TestCase):
    """`wm/geometry.py`'s tiling algebra: integers in, rectangles out, no terminal (§11 P20)."""

    # -- the two cases the gate names -------------------------------------------------

    def test_zero_windows_is_an_empty_arrangement_not_a_refusal(self):
        for columns, rows in LAYER_SIZES:
            self.assertEqual(geometry.tile_grid(0, columns, rows), [], f"at {columns}x{rows}")
            self.assertEqual(geometry.tile_grid(-3, columns, rows), [])
        self.assertIsNot(geometry.tile_grid(0, 80, 22), None)

    def test_one_window_is_the_whole_layer_at_every_size_and_every_shape(self):
        for columns, rows in LAYER_SIZES:
            for shape in SHAPES:
                self.assertEqual(
                    geometry.tile_grid(1, columns, rows, shape),
                    [(0, 0, columns, rows)],
                    f"one window at {columns}x{rows}, shape {shape}",
                )

    # -- the invariants, over the tested sizes ----------------------------------------

    def test_bounds_non_overlap_and_coverage_hold_at_every_size_tested(self):
        for columns, rows in LAYER_SIZES:
            for count in range(0, 13):
                for shape in SHAPES:
                    rectangles = geometry.tile_grid(count, columns, rows, shape)
                    if rectangles is None:
                        self.assertGreater(
                            count, geometry.grid_capacity(columns, rows),
                            f"refused {count} at {columns}x{rows} shape {shape} — inside capacity",
                        )
                        continue
                    audit(rectangles, columns, rows, count, enforce_floor=count <= 1
                          or count <= geometry.grid_capacity(columns, rows))

    def test_the_arrangement_is_deterministic(self):
        for columns, rows in ((80, 22), (100, 28), (200, 58)):
            for count in (2, 3, 5, 7, 9):
                for shape in (None, 1, 2, 3, 5):
                    first = geometry.tile_grid(count, columns, rows, shape)
                    self.assertEqual(first, geometry.tile_grid(count, columns, rows, shape))

    def test_cells_fill_row_major_and_a_short_last_row_stretches(self):
        # 100×28 with 5 windows and a pinned 3 columns: three across the top, two stretched under
        # them. Written out because "row-major, last row widened" is the documented rule, and a
        # reader should be able to see the rule rather than infer it from invariants.
        self.assertEqual(
            geometry.tile_grid(5, 100, 28, 3),
            [
                (0, 0, 34, 14),
                (34, 0, 33, 14),
                (67, 0, 33, 14),
                (0, 14, 50, 14),
                (50, 14, 50, 14),
            ],
        )

    def test_one_column_is_a_vertical_stack_when_the_layer_is_tall_enough(self):
        # Three rows of 8 is 24: the 80×22 layer at the floor cannot hold them, so one column is not
        # a legal shape there (see `test_the_shape_request_is_moved_to_the_nearest_legal_count`) and a
        # 24-row layer can, which is what a stack of full-width windows actually requires.
        rectangles = geometry.tile_grid(3, 80, 24, 1)
        self.assertEqual(rectangles, [(0, 0, 80, 8), (0, 8, 80, 8), (0, 16, 80, 8)])
        audit(rectangles, 80, 24, 3)

    def test_the_remainder_lands_on_the_leading_cells(self):
        rectangles = geometry.tile_grid(4, 100, 25, 3)
        self.assertEqual([rect[2] for rect in rectangles[:3]], [34, 33, 33])
        self.assertEqual(rectangles[3], (0, 13, 100, 12), "the short last row is the whole width")
        audit(rectangles, 100, 25, 4)

    def test_the_last_row_is_never_empty_and_the_count_is_exact(self):
        for columns, rows in LAYER_SIZES:
            for count in range(1, 15):
                rectangles = geometry.tile_grid(count, columns, rows)
                if rectangles is None:
                    continue
                self.assertEqual(len(rectangles), count)
                self.assertTrue(all(rect[2] >= 1 and rect[3] >= 1 for rect in rectangles))

    # -- capacity, and the refusal that follows from it --------------------------------

    def test_capacity_is_the_cell_product_of_the_floor(self):
        self.assertEqual(geometry.grid_capacity(80, 22), 4)    # the 80×24 terminal's layer
        self.assertEqual(geometry.grid_capacity(100, 28), 9)   # the harness's 100×30
        self.assertEqual(geometry.grid_capacity(200, 58), 42)
        self.assertEqual(geometry.grid_capacity(31, 22), 0, "narrower than one minimum window")
        self.assertEqual(geometry.grid_capacity(80, 7), 0, "shorter than one minimum window")

    def test_capacity_is_exactly_the_feasibility_boundary(self):
        for columns, rows in LAYER_SIZES:
            capacity = geometry.grid_capacity(columns, rows)
            for count in range(1, capacity + 1):
                rectangles = geometry.tile_grid(count, columns, rows)
                self.assertIsNotNone(rectangles, f"{count} at {columns}x{rows}")
                audit(rectangles, columns, rows, count)
            if capacity and capacity + 1 <= 24:
                self.assertIsNone(
                    geometry.tile_grid(capacity + 1, columns, rows),
                    f"{capacity + 1} at {columns}x{rows} should be refused",
                )

    def test_the_refusal_names_the_80x24_limit_explicitly(self):
        # §14's floor is 80×24, so the layer is 80×22: four windows at 32×8 fit, five cannot, whatever
        # shape is asked for. That is arithmetic, not a preference, and the delivered note says so.
        self.assertEqual(geometry.grid_capacity(80, 22), 4)
        audit(geometry.tile_grid(4, 80, 22), 80, 22, 4)
        for shape in SHAPES:
            self.assertIsNone(geometry.tile_grid(5, 80, 22, shape), f"shape {shape}")

    def test_a_bigger_minimum_raises_the_floor_the_grid_is_judged_by(self):
        # `AppSpec.min_size` is per window and the caller passes the largest minimum in the set, so no
        # app's own floor is quietly undercut by the arrangement of the others. A 50-wide floor cuts
        # the 100-cell layer in half, so its capacity is 2 columns × 3 rows.
        self.assertEqual(geometry.grid_capacity(100, 28, 50, 8), 6)
        self.assertEqual(geometry.grid_capacity(100, 28), 9, "the default floor fits more columns")
        for count in (5, 6):
            for shape in SHAPES:
                rectangles = geometry.tile_grid(count, 100, 28, shape, 50, 8)
                if rectangles is None:
                    continue
                audit(rectangles, 100, 28, count)
                self.assertTrue(all(rect[2] >= 50 and rect[3] >= 8 for rect in rectangles))
        self.assertIsNone(geometry.tile_grid(7, 100, 28, None, 50, 8))

    def test_a_degenerate_layer_is_refused_rather_than_flattened(self):
        self.assertIsNone(geometry.tile_grid(2, 0, 0))
        self.assertIsNone(geometry.tile_grid(1, 20, 20), "narrower than 32 cells: no legal cell")
        self.assertIsNone(geometry.tile_grid(1, 80, 6), "shorter than 8 rows: no legal cell")
        self.assertEqual(geometry.tile_grid(0, 0, 0), [])
        self.assertEqual(geometry.tile_grid(1, 40, 20), [(0, 0, 40, 20)], "40×20 is above the floor")

    # -- the shape axis ---------------------------------------------------------------

    def test_the_automatic_shape_prefers_the_most_square_legal_cell(self):
        # 200×58 with 6 windows: 2 columns gives 100×29 cells (gap |100−58| = 42), 3 gives 66×19
        # (gap |66−38| = 28), 6 gives 33×58 (gap 83) — 3 is the automatic answer, and it is legal.
        self.assertEqual(geometry.grid_columns(6, 200, 58), 3)
        self.assertEqual(geometry.grid_columns(5, 100, 28), 3)
        self.assertEqual(geometry.grid_columns(2, 100, 28), 2)
        self.assertEqual(geometry.grid_columns(9, 200, 58), 4)
        # an aspect tie goes to the fewer columns: 200×58 with 6 windows scores 8 at both 3 columns
        # (66×29) and 4 columns (50×29), and 3 is the wider-cell answer.
        self.assertEqual(
            [geometry._aspect_gap(c, 6, 200, 58) for c in (3, 4)], [8, 8]  # noqa: SLF001 — the rule
        )
        self.assertEqual(geometry.grid_columns(6, 200, 58), 3)
        # a wide, short layer answers with more columns, not a tall stack
        self.assertEqual(geometry.grid_columns(6, 200, 22), 6)

    def test_the_shape_request_is_moved_to_the_nearest_legal_count(self):
        # 100×28 with 5 windows: the legal counts are 2 and 3 — 1 column is 5 rows of 5 cells, 4
        # columns is 25 wide. A wild request lands on the nearest one of those, never on itself.
        self.assertEqual(geometry.grid_columns(5, 100, 28, 1), 2)
        self.assertEqual(geometry.grid_columns(5, 100, 28, 2), 2)
        self.assertEqual(geometry.grid_columns(5, 100, 28, 3), 3)
        self.assertEqual(geometry.grid_columns(5, 100, 28, 40), 3)
        self.assertEqual(geometry.grid_columns(5, 100, 28, 12), 3)

    def test_the_shape_sweep_preserves_every_invariant_at_every_tested_size(self):
        for columns, rows in LAYER_SIZES:
            for count in range(2, 10):
                reachable = set()
                for shape in SHAPES:
                    rectangles = geometry.tile_grid(count, columns, rows, shape)
                    if rectangles is None:
                        continue
                    audit(rectangles, columns, rows, count)
                    reachable.add(geometry.grid_columns(count, columns, rows, shape))
                if count <= geometry.grid_capacity(columns, rows):
                    self.assertTrue(reachable, f"{columns}x{rows} n={count} has no reachable shape")

    def test_walking_the_shape_key_never_walks_into_an_illegal_grid(self):
        # The ± keys press one column at a time, from whichever count is in effect. Twelve presses in
        # either direction at every tested size must either change the shape legally or stop changing
        # it — never produce a rectangle set that breaks an invariant.
        for columns, rows in LAYER_SIZES:
            for count in range(2, 11):
                shape = geometry.grid_columns(count, columns, rows, None)
                if shape is None:
                    continue
                for _ in range(12):
                    shape = geometry.grid_columns(count, columns, rows, shape + 1)
                    audit(geometry.tile_grid(count, columns, rows, shape), columns, rows, count)
                for _ in range(24):
                    shape = geometry.grid_columns(count, columns, rows, shape - 1)
                    audit(geometry.tile_grid(count, columns, rows, shape), columns, rows, count)

    def test_more_columns_than_windows_is_clamped_to_the_window_count(self):
        self.assertEqual(geometry.grid_columns(3, 200, 58, 9), 3)
        audit(geometry.tile_grid(3, 200, 58, 9), 200, 58, 3)

    def test_max_columns_bounds_the_search(self):
        self.assertEqual(geometry.MAX_COLUMNS, 12)
        for shape in (13, 40, 1000):
            self.assertLessEqual(geometry.grid_columns(24, 200, 58, shape), geometry.MAX_COLUMNS)


class LayoutVocabularyTest(unittest.TestCase):
    """Three modules spell the same two words; nothing may drift (§6, §11 P20)."""

    def test_the_settings_schema_the_window_manager_and_the_session_file_agree(self):
        from nhsd.services import session as session_module

        self.assertEqual(SETTINGS_LAYOUTS, LAYOUT_MODES)
        self.assertEqual(session_module.LAYOUT_MODES, LAYOUT_MODES)
        self.assertEqual(LAYOUT_MODES, ("floating", "tiled"))

    def test_the_default_is_floating_wherever_it_is_declared(self):
        self.assertEqual(default_config().shell.layout, FLOATING)
        self.assertEqual(geometry.FLOATING, FLOATING)

    def test_an_unknown_layout_word_degrades_to_floating_with_a_warning(self):
        config, warnings = validate({"shell": {"layout": "mosaic"}})
        self.assertEqual(config.shell.layout, "floating")
        self.assertEqual(len(warnings), 1)
        self.assertIn("shell.layout", warnings[0])

    def test_the_recognised_words_are_accepted_without_a_warning(self):
        for mode in LAYOUT_MODES:
            config, warnings = validate({"shell": {"layout": mode}})
            self.assertEqual(config.shell.layout, mode)
            self.assertEqual(warnings, [])

    def test_a_pre_p20_config_file_gains_the_default_silently(self):
        # The field is new, so every config written before this phase has no `shell.layout` at all.
        config, warnings = validate({"shell": {"layout": "floating"}})
        self.assertEqual(config.shell.layout, "floating")
        config, warnings = validate({"shell": {"workspaces": 3}})
        self.assertEqual(config.shell.layout, "floating")
        self.assertEqual(warnings, [])


class TiledWorkspaceTest(unittest.IsolatedAsyncioTestCase):
    """Gate 2 and gate 3: the transitions, and the exact way back to floating."""

    async def test_tiling_arranges_the_visible_windows_and_leaves_the_layer_covered(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(5)]
            manager.set_layout(TILED)
            await pilot.pause()
            rectangles = [record.geometry for record in records]
            audit(rectangles, *manager.area, len(records))
            self.assertEqual(
                rectangles,
                geometry.tile_grid(5, *manager.area, None),
                "the grid the records hold is the grid the pure function describes",
            )
            for record in records:
                self.assertEqual(record.widget.region.size, Size(record.cols, record.rows))

    async def test_one_window_tiled_is_the_whole_layer(self):
        app = make_app()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            record = await open_window(app, pilot, "only")
            manager.set_layout(TILED)
            await pilot.pause()
            self.assertEqual(record.geometry, (0, 0, *manager.area))

    async def test_switching_back_to_floating_restores_every_geometry_exactly(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(5)]
            before = [record.geometry for record in records]
            self.assertEqual(len(set(before)), 5, "cascade put every window somewhere different")
            manager.set_layout(TILED)
            await pilot.pause()
            self.assertNotEqual([record.geometry for record in records], before)
            for record in records:
                self.assertIsNotNone(record.floating_geometry)
            manager.set_layout(FLOATING)
            await pilot.pause()
            self.assertEqual([record.geometry for record in records], before)
            for record in records:
                self.assertIsNone(record.floating_geometry, "the cache is spent, not kept")
                self.assertEqual(record.widget.region.size, Size(record.cols, record.rows))

    async def test_the_grid_survives_ratio_and_cycle_and_swap_and_still_restores_exactly(self):
        app = make_app()
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(4)]
            before = [record.geometry for record in records]
            manager.set_layout(TILED)
            await pilot.pause()
            self.assertTrue(manager.adjust_layout_columns(1))
            await pilot.pause()
            audit([r.geometry for r in manager.tiled_windows()], *manager.area, 4)
            self.assertTrue(manager.tile_cycle(1))
            await pilot.pause()
            audit([r.geometry for r in manager.tiled_windows()], *manager.area, 4)
            order = [record.id for record in manager.tiled_windows()]
            self.assertTrue(manager.tile_swap(1))
            await pilot.pause()
            audit([r.geometry for r in manager.tiled_windows()], *manager.area, 4)
            self.assertNotEqual(
                [record.id for record in manager.tiled_windows()], order, "a swap moved something"
            )
            self.assertTrue(manager.tile_swap(-1))
            await pilot.pause()
            self.assertEqual(
                [record.id for record in manager.tiled_windows()], order, "and undoing it lands back"
            )
            manager.set_layout(FLOATING)
            await pilot.pause()
            self.assertEqual([record.geometry for record in records], before)

    async def test_a_new_window_while_tiled_takes_the_last_cell_of_the_new_grid(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            first = [await open_window(app, pilot, f"w{index}") for index in range(2)]
            manager.set_layout(TILED)
            await pilot.pause()
            third = await open_window(app, pilot, "third")
            placed = manager.tiled_windows()
            self.assertEqual([record.id for record in placed], [r.id for r in first] + [third.id])
            rectangles = [record.geometry for record in placed]
            audit(rectangles, *manager.area, 3)
            self.assertEqual(third.geometry, rectangles[-1], "appended: the newest window is the last cell")
            self.assertEqual(rectangles, geometry.tile_grid(3, *manager.area, None))
            # …and the newcomer's own pre-tiling slot is the cascade geometry it was mounted at, so
            # leaving tiling gives every window — including one born into a grid — a real rectangle.
            self.assertIsNotNone(third.floating_geometry)
            manager.set_layout(FLOATING)
            await pilot.pause()
            self.assertIsNone(third.floating_geometry, "the cache is spent on the way out")
            self.assertEqual(third.cols, geometry.DEFAULT_SIZE[0])

    async def test_closing_a_tiled_window_re_tiles_the_rest(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(4)]
            manager.set_layout(TILED)
            await pilot.pause()
            self.assertTrue(manager.close(records[1]))
            await pilot.pause(0.1)
            remaining = [record.geometry for record in manager.tiled_windows()]
            self.assertEqual(len(remaining), 3)
            audit(remaining, *manager.area, 3)
            self.assertEqual(remaining, geometry.tile_grid(3, *manager.area, None))

    async def test_minimise_and_restore_under_tiling_skip_and_then_rejoin_the_grid(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(4)]
            manager.set_layout(TILED)
            await pilot.pause()
            manager.minimise(records[0])
            await pilot.pause()
            self.assertNotIn(records[0].id, [r.id for r in manager.tiled_windows()])
            placed = [record.geometry for record in manager.tiled_windows()]
            self.assertEqual(len(placed), 3)
            audit(placed, *manager.area, 3)
            self.assertTrue(records[0].widget.has_class("minimised"), "§4's mechanism, untouched")
            self.assertTrue(records[0].widget.is_mounted, "hidden, never unmounted")
            # the taskbar path: focusing a minimised window restores it, and it comes back into the
            # same slot in the order it left
            manager.focus(records[0])
            await pilot.pause()
            placed = [record.geometry for record in manager.tiled_windows()]
            self.assertEqual(len(placed), 4)
            audit(placed, *manager.area, 4)
            self.assertEqual(placed, geometry.tile_grid(4, *manager.area, None))

    async def test_maximise_under_tiling_fills_the_layer_and_the_grid_arranges_the_rest(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(3)]
            before = [record.geometry for record in records]
            manager.set_layout(TILED)
            await pilot.pause()
            self.assertTrue(manager.maximise(records[1]))
            await pilot.pause()
            area_cols, area_rows = manager.area
            self.assertEqual(records[1].geometry, (0, 0, area_cols, area_rows), "§4's fill holds")
            self.assertEqual(records[1].state, WindowState.MAXIMISED)
            placed = manager.tiled_windows()
            self.assertNotIn(records[1].id, [record.id for record in placed])
            audit([record.geometry for record in placed], area_cols, area_rows, 2)
            self.assertEqual(
                records[1].floating_geometry, before[1], "the pre-tiling cache is the floating slot"
            )
            manager.restore(records[1])
            await pilot.pause()
            self.assertEqual(records[1].state, WindowState.NORMAL)
            self.assertEqual(
                [record.geometry for record in manager.tiled_windows()],
                geometry.tile_grid(3, area_cols, area_rows, None),
                "collapsing the maximise puts it back in the grid, not in a floating slot",
            )
            self.assertEqual(records[1].floating_geometry, before[1])
            manager.set_layout(FLOATING)
            await pilot.pause()
            self.assertEqual([record.geometry for record in records], before)

    async def test_leaving_tiling_with_a_maximised_window_moves_the_cache_not_the_window(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(3)]
            before = [record.geometry for record in records]
            manager.set_layout(TILED)
            await pilot.pause()
            manager.maximise(records[0])
            await pilot.pause()
            manager.set_layout(FLOATING)
            await pilot.pause()
            self.assertEqual(records[0].state, WindowState.MAXIMISED, "§4's state survives the mode")
            self.assertEqual(records[0].geometry, (0, 0, *manager.area))
            self.assertIsNone(records[0].floating_geometry)
            manager.restore(records[0])
            await pilot.pause()
            self.assertEqual(records[0].geometry, before[0], "and it lands on its floating slot")

    async def test_tiling_a_set_the_layer_cannot_hold_is_refused_and_nothing_moves(self):
        app = make_app()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(5)]
            before = [record.geometry for record in records]
            self.assertEqual(manager.tiling_fit(), (5, 4), "five want it, the floor fits four")
            self.assertFalse(manager.set_layout(TILED))
            await pilot.pause()
            self.assertEqual(manager.layout(), FLOATING, "a refusal leaves the mode alone")
            self.assertEqual([record.geometry for record in records], before)
            app.screen.action_toggle_layout()
            await pilot.pause()
            self.assertEqual([record.geometry for record in records], before)
            notes = [note.body for note in app.screen.notify_service.history]
            self.assertTrue(any("tiles 4 windows" in note for note in notes), notes)
            # …and the refusal is arithmetic of the *moment*: closing one window makes it fit.
            manager.close(records[4])
            await pilot.pause(0.1)
            self.assertTrue(manager.set_layout(TILED))
            audit([r.geometry for r in manager.tiled_windows()], *manager.area, 4)

    async def test_opening_past_capacity_mid_session_moves_nothing_and_says_so_once(self):
        app = make_app()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(4)]
            self.assertTrue(manager.set_layout(TILED))
            await pilot.pause()
            tiled = [record.geometry for record in records]
            audit(tiled, *manager.area, 4)
            fifth = await open_window(app, pilot, "fifth")
            await pilot.pause()
            self.assertEqual(
                [record.geometry for record in records], tiled,
                "the four keep their cells: the reflow produced nothing",
            )
            self.assertEqual(fifth.state, WindowState.NORMAL)
            self.assertTrue(fifth.widget.is_mounted)
            self.assertFalse(fifth.widget.has_class("minimised"))
            notes = [note.body for note in app.screen.notify_service.history]
            self.assertEqual(len([note for note in notes if "over capacity" in note]), 1, notes)
            # §11 P23 item H: the notice is one whole msgid per case (P21's recorded
            # fragment-in-slot limit, closed) — the English renders byte-identical to P20's
            # composed form, so the test asserts the exact sentence, numbers included.
            self.assertEqual(
                [note for note in notes if "over capacity" in note][0],
                "tiling is over capacity: this desktop tiles 4 windows at the 32×8 minimum "
                "and 5 are visible. Close or minimise one, or grow the terminal — the grid "
                "applies itself on the next change. Nothing was moved",
                "the whole-sentence tiling notice must read exactly as P20's composition did",
            )
            manager.minimise(fifth)
            await pilot.pause()
            notes = [note.body for note in app.screen.notify_service.history]
            self.assertEqual(len([note for note in notes if "over capacity" in note]), 1, notes)
            # and closing the fifth re-tiles the rest with no further gesture
            manager.close(fifth)
            manager.focus(records[0])
            await pilot.pause(0.1)
            self.assertTrue(manager.is_tiled())
            audit([r.geometry for r in manager.tiled_windows()], *manager.area, 4)

    async def test_each_workspace_keeps_its_own_arrangement(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            first = await open_window(app, pilot, "ws0")
            manager.switch_workspace(1)
            second = await open_window(app, pilot, "ws1")
            third = await open_window(app, pilot, "ws1 too")
            manager.switch_workspace(0)
            await pilot.pause()
            self.assertTrue(manager.set_layout(TILED))
            await pilot.pause()
            self.assertEqual(first.geometry, (0, 0, *manager.area))
            self.assertNotEqual(second.geometry, (0, 0, *manager.area), "workspace 2 is still floating")
            self.assertTrue(manager.is_tiled(0))
            self.assertFalse(manager.is_tiled(1))
            manager.switch_workspace(1)
            await pilot.pause()
            self.assertEqual(
                [record.geometry for record in manager.windows_on(1)],
                [second.geometry, third.geometry],
                "switching in does not re-arrange a floating workspace",
            )
            self.assertFalse(manager.is_tiled(1))
            self.assertTrue(manager.set_layout(TILED))
            await pilot.pause()
            audit([r.geometry for r in manager.tiled_windows()], *manager.area, 2)

    async def test_a_window_moving_off_a_tiled_workspace_takes_its_floating_geometry_with_it(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(3)]
            before = [record.geometry for record in records]
            manager.set_layout(TILED)
            await pilot.pause()
            self.assertTrue(manager.move_to_workspace(records[0], 1))
            await pilot.pause()
            self.assertEqual(records[0].geometry, before[0])
            self.assertIsNone(records[0].floating_geometry)
            audit([r.geometry for r in manager.tiled_windows(0)], *manager.area, 2)

    async def test_focus_never_reshuffles_the_grid(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(4)]
            manager.set_layout(TILED)
            await pilot.pause()
            tiled = [record.geometry for record in records]
            order = [record.id for record in manager.tiled_windows()]
            manager.focus(records[0])
            await pilot.pause()
            manager.cycle(1)
            await pilot.pause()
            self.assertEqual([record.geometry for record in records], tiled)
            self.assertEqual(
                [record.id for record in manager.tiled_windows()], order,
                "z-order moved; the tile order did not",
            )

    async def test_a_drag_under_tiling_is_provisional_and_the_next_reflow_absorbs_it(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(2)]
            manager.set_layout(TILED)
            await pilot.pause()
            cell = records[0].geometry
            floating = records[0].floating_geometry
            manager.apply_desired(records[0], 60, 12, 40, 10)
            await pilot.pause()
            self.assertEqual(records[0].geometry, (60, 12, 40, 10), "the drag itself is honoured")
            self.assertEqual(records[0].floating_geometry, floating, "and the cache is not overwritten")
            manager.minimise(records[1])
            await pilot.pause()  # the visible set changed → reflow → the dragged window is re-placed
            self.assertEqual(
                records[0].geometry, (0, 0, *manager.area), "one placed window is the whole layer"
            )
            self.assertNotEqual(records[0].geometry, (60, 12, 40, 10))
            manager.set_layout(FLOATING)
            await pilot.pause()
            self.assertEqual(records[0].geometry, floating, "floating gives back the pre-tiling slot")

    async def test_the_shape_pin_survives_a_resize_that_makes_it_temporarily_unreachable(self):
        app = make_app()
        async with app.run_test(size=(200, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(6)]
            manager.set_layout(TILED)
            await pilot.pause()
            manager.set_layout_columns(4)
            await pilot.pause()
            self.assertEqual(manager.layout_columns(), 4)
            self.assertEqual(manager.effective_columns(), 4)
            await pilot.resize_terminal(80, 30)
            await pilot.pause()
            self.assertEqual(manager.layout_columns(), 4, "the request is kept")
            self.assertLess(manager.effective_columns(), 4, "the floor is obeyed now")
            audit([r.geometry for r in manager.tiled_windows()], *manager.area, 6)
            await pilot.resize_terminal(200, 40)
            await pilot.pause()
            self.assertEqual(manager.effective_columns(), 4, "and it comes back when it fits again")

    async def test_tiling_leaves_the_taskbar_text_exactly_as_p7_wrote_it(self):
        """Measured and rejected: the hint line is not where the arrangement belongs.

        A `· tiled` marker was built on the hint line first — back when it led the taskbar,
        before the layout refactor moved it to the panel's right section — and taken out again.
        In the strip days the squeeze was the argument: `#window-buttons` was the row's only
        `1fr` child, so every word appended to the auto-sized hint line was a cell taken from
        the window buttons — at 100 columns the strip already showed one truncated button, and
        the marker erased the buttons entirely (caught by the real-pty run, which could no
        longer click one). The mode is said by the keys (`?`), by the refusal notification, and
        by the session file; the squeeze the experiment measured is recorded for §11 P23's
        taskbar pass, and the invariant it left behind — this line never changes on a layout
        switch — is what the assertion now holds the panel to.
        """
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            await open_window(app, pilot, "a")
            text = app.query_one(PanelHints).build_text()
            self.assertIn("ws 1/2", text)
            manager.set_layout(TILED)
            await pilot.pause()
            self.assertEqual(app.query_one(PanelHints).build_text(), text,
                             "no word added, no cell taken")
            self.assertEqual(app.query_one(Taskbar).window_count(), 1)

    async def test_tiling_costs_one_publish_per_change_and_never_a_mount(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(4)]
            seen: list = []
            manager.windows_changed.subscribe(app.screen, lambda data: seen.append(data))
            await pilot.pause()
            seen.clear()
            manager.set_layout(TILED)
            await pilot.pause()
            self.assertEqual(len(seen), 1, "one model change, one fan-out (§8)")
            self.assertEqual(len(app.screen.query(Window)), 4)
            manager.tile_cycle(1)
            await pilot.pause()
            self.assertEqual(len(seen), 2)
            self.assertEqual(len(app.screen.query(Window)), 4, "tiling never mounts or prunes")
            manager.windows_changed.unsubscribe(app.screen)

    async def test_the_settings_default_tiles_every_untouched_workspace_at_boot(self):
        config = shell_config()
        config.shell.layout = TILED
        app = NhsdApp(config)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            self.assertEqual(manager.layout(0), TILED)
            self.assertEqual(manager.layout(1), TILED)
            record = await open_window(app, pilot, "tiled from boot")
            self.assertEqual(record.geometry, (0, 0, *manager.area))
            self.assertEqual(manager.tiling_fit(), (1, 9), "one window in a 100×28 layer")

    async def test_a_live_default_change_follows_the_workspaces_nobody_toggled(self):
        """§6/§11 P20: `shell.layout` is a default; a hand toggle outranks it, in both directions."""
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            here = await open_window(app, pilot, "here")
            manager.switch_workspace(1)
            other = await open_window(app, pilot, "there")
            manager.switch_workspace(0)
            await pilot.pause()
            hand = here.geometry
            manager.set_layout(TILED)  # the user's own answer, for workspace 0
            await pilot.pause()
            manager.set_default_layout(TILED)  # …and a settings change made for another reason
            self.assertTrue(manager.is_tiled(0))
            self.assertTrue(manager.is_tiled(1), "an untouched workspace follows the new default")
            manager.switch_workspace(1)
            await pilot.pause()
            self.assertEqual(other.geometry, (0, 0, *manager.area), "and it really is tiled")
            manager.set_layout(FLOATING, 1)  # the user answers for workspace 1 too
            await pilot.pause()
            manager.switch_workspace(0)
            await pilot.pause()
            manager.set_default_layout(FLOATING)
            self.assertTrue(manager.is_tiled(0), "a hand toggle outlives the default that agrees with it")
            self.assertFalse(manager.is_tiled(1), "…in both directions")
            self.assertEqual(here.geometry, (0, 0, *manager.area), "and nothing moved on workspace 0")
            manager.set_layout(FLOATING)
            await pilot.pause()
            self.assertEqual(here.geometry, hand, "the floating slot is still there to come back to")


class TiledKeysTest(unittest.IsolatedAsyncioTestCase):
    """The chords exist, are priority, and reach the actions (§11 P20's key map)."""

    chords = {
        "ctrl+shift+home": "toggle",
        "ctrl+shift+pageup": "columns+",
        "ctrl+shift+pagedown": "columns-",
        "ctrl+shift+up": "swap-",
        "ctrl+shift+down": "swap+",
        "ctrl+shift+end": "cycle",
    }

    async def test_each_chord_does_its_documented_thing(self):
        app = make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(4)]
            before = [record.geometry for record in records]

            await pilot.press("ctrl+shift+home")
            await pilot.pause()
            self.assertEqual(manager.layout(), TILED, "ctrl+shift+home tiled the workspace")
            tiled = [record.geometry for record in manager.tiled_windows()]
            audit(tiled, *manager.area, 4)

            automatic = manager.effective_columns()
            await pilot.press("ctrl+shift+pageup")
            await pilot.pause()
            self.assertEqual(
                manager.layout_columns(), automatic + 1, "the shape key pins one column wider"
            )
            self.assertEqual(manager.effective_columns(), automatic + 1, "and the grid obeys it")
            audit([record.geometry for record in manager.tiled_windows()], *manager.area, 4)

            await pilot.press("ctrl+shift+pagedown")
            await pilot.pause()
            self.assertEqual(manager.effective_columns(), automatic, "and the other one walks back")

            order = [record.id for record in manager.tiled_windows()]
            # The newest window is active and sits at the END of the placed set, so "swap forward"
            # has no neighbour there: the chord is a documented no-op rather than a wrap.
            await pilot.press("ctrl+shift+down")
            await pilot.pause()
            self.assertEqual([record.id for record in manager.tiled_windows()], order)
            await pilot.press("ctrl+shift+up")
            await pilot.pause()
            moved = [record.id for record in manager.tiled_windows()]
            self.assertNotEqual(moved, order, "swapping back moves the active window one cell")
            audit([record.geometry for record in manager.tiled_windows()], *manager.area, 4)
            self.assertEqual(
                sorted(moved), sorted(order), "a swap permutes the set, it never loses or duplicates"
            )

            await pilot.press("ctrl+shift+end")
            await pilot.pause()
            cycled = [record.id for record in manager.tiled_windows()]
            self.assertNotEqual(cycled, order, "cycle moves every one")
            self.assertEqual(sorted(cycled), sorted(order), "and the set is still the same set")
            audit(cycled and [record.geometry for record in manager.tiled_windows()],
                  *manager.area, 4)

            await pilot.press("ctrl+shift+home")
            await pilot.pause()
            self.assertEqual(manager.layout(), FLOATING)
            self.assertEqual([record.geometry for record in records], before)

    async def test_the_chords_are_priority_and_survive_a_focused_table(self):
        """§0's P6/P7 rule, re-asked for the tiling keys: a child binding must not eat them."""
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            from nhsd.apps.files import view as files_view  # a real app, with a real DataTable

            await app.screen.context.open_app("files")
            await pilot.pause()
            table = app.query_one(DataTable)
            table.focus()
            await pilot.pause()
            self.assertIs(app.focused, table)
            self.assertFalse(manager.is_tiled())
            await pilot.press("ctrl+shift+home")
            await pilot.pause()
            self.assertTrue(manager.is_tiled(), "the chord reached the screen from a focused table")
            before = manager.layout_columns()
            await pilot.press("ctrl+shift+pageup")
            await pilot.pause()
            self.assertNotEqual(manager.layout_columns(), before)

    async def test_no_widget_or_app_binds_the_tiling_chords(self):
        """The family is free: `ctrl+shift` + navigation is claimed by nothing in 8.2.8 or nhsd."""
        from textual.app import App as TextualApp
        from textual.containers import ScrollableContainer
        from textual.screen import Screen
        from textual.widgets import DataTable, DirectoryTree, Input, ListView, Select, TextArea, Tree
        from nhsd.widgets.dialog import ChoiceScreen, ConfirmScreen, PromptScreen
        from nhsd.widgets.notifications import NotificationHistoryScreen
        from nhsd.widgets.process import ProcessOutput
        from nhsd.apps.editor.view import EditorView
        from nhsd.apps.terminal.view import TerminalView
        from nhsd.apps.files.view import FilesView
        from nhsd.apps.search.view import SearchView

        claimants: dict[str, list[str]] = {}
        # `WorkspaceScreen` is the binder — the thing being excluded is every *other* claimant, so a
        # child widget or app view cannot quietly start owning one of these chords.
        for cls in (
            # C4 retarget (named): `KeyHelpScreen` left the tree with the overlay, and the class that
            # replaced it takes its place in the claimant list — the Help window is the one new
            # surface that could have quietly claimed a tiling chord, so it is checked by name. The
            # rest of the list is unchanged, and the assertion is unchanged: nobody but the
            # workspace binds this family.
            TextualApp, Screen, NhsdApp, HelpView, PromptScreen, ConfirmScreen,
            ChoiceScreen, NotificationHistoryScreen, Input, TextArea, DataTable, Tree, ListView,
            DirectoryTree, Select, ScrollableContainer, EditorView, TerminalView, FilesView,
            SearchView, ProcessOutput,
        ):
            for binding in getattr(cls, "BINDINGS", []):
                for key in binding.key.split(","):
                    if key.strip() in self.chords:
                        claimants.setdefault(key.strip(), []).append(cls.__name__)
        self.assertEqual(claimants, {}, "another widget or app binds a tiling chord")

    def test_every_tiling_chord_is_documented(self):
        """§7: the UI is self-describing over SSH, so no chord may be undiscoverable.

        C4 retarget (named, same strength): the documented surface is `shell/actions.py:table()` —
        the derivation the retired `widgets/keyhelp.py` owned, read the way the Help window reads it.
        Six chords, six lines (C2 R2 deleted the overlay's one grouping case, so the old
        "grouped onto three lines" wording is history: every chord is now its own key in the table).
        """
        text = " ".join(f"{key} {what}" for key, what in actions.table(NhsdApp, WorkspaceScreen))
        for key in self.chords:
            self.assertIn(key, text, f"{key} is not documented anywhere in the help table")


class TiledResizeTest(unittest.IsolatedAsyncioTestCase):
    """Gate 4: the storm re-tiles on the existing threshold-gated path, with no thrash."""

    async def test_a_resize_storm_crossing_no_threshold_never_pushes_or_pops(self):
        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(4)]
            manager.set_layout(TILED)
            await pilot.pause()
            app.size_actions.clear()
            seen: list = []
            manager.windows_changed.subscribe(app.screen, lambda data: seen.append(data))
            await pilot.pause()
            seen.clear()
            for columns, rows in [(119, 39), (115, 38), (110, 37), (105, 36), (100, 35), (101, 36)]:
                resize(pilot, columns, rows)
                await pilot.pause()
            self.assertEqual(app.size_actions, [], "no threshold crossed, no screen pushed")
            self.assertEqual(len(app.screen_stack), 1)
            self.assertEqual(len(app.screen.query(Window)), 4, "no unmount, no remount")
            self.assertLessEqual(len(seen), 6, "at most one publish per event")
            for record in records:
                self.assertLessEqual(record.cols, 101)
                self.assertLessEqual(record.rows, 33)
            manager.windows_changed.unsubscribe(app.screen)

    async def test_an_unchanged_size_costs_nothing_at_all(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            [await open_window(app, pilot, f"w{index}") for index in range(3)]
            manager.set_layout(TILED)
            await pilot.pause()
            seen: list = []
            manager.windows_changed.subscribe(app.screen, lambda data: seen.append(data))
            await pilot.pause()
            seen.clear()
            for _ in range(10):
                resize(pilot, 100, 30)  # the driver's "nothing actually changed" event
                await pilot.pause()
            self.assertEqual(seen, [], "a resize that changed nothing writes nothing (§8)")
            manager.windows_changed.unsubscribe(app.screen)

    async def test_crossing_the_floor_once_still_costs_one_push_and_the_tiles_survive(self):
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(3)]
            manager.set_layout(TILED)
            await pilot.pause()
            for columns, rows in [(99, 29), (95, 28), (85, 26), (79, 26), (60, 30), (10, 10)]:
                resize(pilot, columns, rows)
                await pilot.pause()
            self.assertEqual(app.size_actions, ["push"], "one crossing, one push (§7's trap)")
            resize(pilot, 100, 30)
            await pilot.pause()
            self.assertEqual(app.size_actions, ["push", "pop"])
            self.assertTrue(manager.is_tiled())
            placed = [record.geometry for record in manager.tiled_windows()]
            audit(placed, *manager.area, 3)

    async def test_the_reflow_cost_is_measured_against_the_floating_baseline(self):
        # §8 names window relayout as bottleneck #3, so the claim here is a number and a behaviour, not
        # an adjective. Both costs are measured on the same five windows inside one running app, against
        # the floating `clamp_all_to_area` they replace, and asserted at Textual's own slow-callback
        # boundary with room to spare. The *ordering* of the two sub-millisecond timings is deliberately
        # not asserted — under a loaded suite that comparison is noise (it failed exactly that way once).
        # What is asserted instead is the property that makes a storm cheap: a re-tile whose answer
        # equals the last one performs no geometry write at all.
        from textual.constants import SLOW_THRESHOLD

        app = make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            manager = app.screen.window_manager
            records = [await open_window(app, pilot, f"w{index}") for index in range(5)]
            await pilot.pause()

            def timed(action, repeats: int = 40) -> float:
                start = time.perf_counter()
                for _ in range(repeats):
                    action()
                return (time.perf_counter() - start) / repeats * 1000

            floating_ms = timed(manager.clamp_all_to_area)
            manager.set_layout(TILED)
            await pilot.pause()
            geometries = [record.geometry for record in records]
            # the storm's cheap case: the same area, re-tiled, changing nothing
            cached = {record.id: record.floating_geometry for record in records}
            quiet_changes = sum(1 for _ in range(40) if manager.retile())
            quiet_ms = timed(manager.retile)
            sizes = iter([(119, 39), (118, 38), (117, 37), (116, 36), (115, 35)] * 8)

            def shifting() -> None:
                columns, rows = next(sizes)
                manager.layer.styles.width = columns
                manager.layer.styles.height = rows
                manager.retile()

            moving_ms = timed(shifting)
            placed = [record.geometry for record in manager.tiled_windows()]
            audit(placed, *manager.area, 5)
            for record in records:
                self.assertTrue(record.widget.is_mounted)
            print(
                f"\nnhsd.tiling: clamp_all_to_area {floating_ms:.3f} ms/event, retile (no change) "
                f"{quiet_ms:.3f} ms/event, retile (moving area) {moving_ms:.3f} ms/event, "
                f"5 windows, 120×40 — Textual's slow boundary is {SLOW_THRESHOLD:.0f} ms"
            )
            self.assertLess(floating_ms, SLOW_THRESHOLD / 10, "the baseline itself stays far under slow")
            self.assertLess(quiet_ms, SLOW_THRESHOLD / 10, f"quiet re-tile {quiet_ms:.3f} ms")
            self.assertLess(moving_ms, SLOW_THRESHOLD / 10, f"moving re-tile {moving_ms:.3f} ms")
            self.assertEqual(quiet_changes, 0, "an unchanged grid writes no geometry at all (§8)")
            self.assertEqual(
                {record.id: record.floating_geometry for record in records}, cached,
                "the restore cache is written once, not rewritten by every event",
            )
            self.assertEqual(len(app.screen.query(Window)), 5, "a storm mounts and unmounts nothing")


class TiledSessionTest(unittest.IsolatedAsyncioTestCase):
    """Gate 5: the arrangement survives a restart, and a pre-P20 file still boots clean.

    Same harness as §11 P7's own desktop tests (`tests/test_session.py`): an isolated `$HOME`, a
    `SessionService` pointed at it, the real `NhsdApp`, and a quit through the app's one shutdown
    action — which is exactly what the priority `q` binding invokes, with the key itself proven on
    the real pty.
    """

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="nhsd-tiling-session-"))
        self.addCleanup(shutil.rmtree, root, True)
        patcher = mock.patch.dict("os.environ", desktop_env(root), clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = root
        self.box = root / "home"
        self.box.mkdir(parents=True, exist_ok=True)
        os.environ["HOME"] = str(self.box)  # after desktop_env: HOME is the writable fixture dir
        self.session_path = root / "state" / "nhsd" / "session.json"
        self.app: NhsdApp | None = None
        self.pilot = None
        self._context = None

    async def _boot(self, size=None) -> NhsdApp:
        config = shell_config()
        config.shell.clock_seconds = 600.0  # a ticking clock could dirty the file mid-test (§8)
        app = NhsdApp(config)
        app.session_service = SessionService(self.session_path)
        context = app.run_test(size=size or self.size)
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_close_quietly, context)
        await pilot.pause()
        app._nhsd_test_pilot = pilot  # restore tests juggle two apps; `_pilot(app)` reads this
        self.app, self.pilot, self._context = app, pilot, context
        return app

    async def _open(self, *app_ids: str) -> None:
        for app_id in app_ids:
            await self.app.screen.context.open_app(app_id)
            await self.pilot.pause()

    def _write(self, state: dict) -> None:
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        self.session_path.write_text(json.dumps(state), encoding="utf-8")

    async def _quit(self) -> dict:
        self.app.action_quit_desktop()
        await self.pilot.pause()
        await _close_quietly(self._context)
        self.app = None
        return json.loads(self.session_path.read_text(encoding="utf-8"))

    def state(self, **extra) -> dict:
        base = {
            "version": SCHEMA_VERSION,
            "workspace": 0,
            "windows": [
                {"app": "files", "workspace": 0, "x": 2, "y": 1, "cols": 48, "rows": 12,
                 "state": "normal", "active": True}
            ],
        }
        base.update(extra)
        return base

    # -- the file's shape, and its garbage handling -----------------------------------

    async def test_a_floating_desktop_writes_the_pre_p20_shape(self):
        # §6's `overrides_of` rule for the config file, applied to state: nothing deviates, so nothing
        # new is written, and P7's "the file carries exactly version/workspace/windows" stays true.
        await self._boot()
        await self._open("files")
        saved = await self._quit()
        self.assertEqual(set(saved), {"version", "workspace", "windows"})
        self.assertEqual(saved["version"], SCHEMA_VERSION)

    async def test_a_tiled_desktop_writes_the_layout_field_and_nothing_else(self):
        app = await self._boot()
        await self._open("files")
        manager = app.screen.window_manager
        self.assertTrue(manager.set_layout(TILED))
        saved = await self._quit()
        self.assertEqual(set(saved), {"version", "workspace", "windows", "layouts"})
        self.assertEqual(saved["layouts"], [{"workspace": 0, "mode": "tiled"}])

    async def test_a_workspaced_desktop_records_only_the_deviations(self):
        app = await self._boot()
        await self._open("files")
        manager = app.screen.window_manager
        manager.switch_workspace(1)
        await self._open("system")
        manager.set_layout(TILED, 1)
        saved = await self._quit()
        self.assertEqual(saved["layouts"], [{"workspace": 1, "mode": "tiled"}], saved["layouts"])

    def test_a_pre_p20_file_loads_without_a_word_said(self):
        self._write({"version": 1, "workspace": 0,
                     "windows": [{"app": "files", "workspace": 0, "x": 2, "y": 1, "cols": 48,
                                  "rows": 12, "state": "normal", "active": True}]})
        loaded = SessionService(self.session_path).load()
        self.assertEqual(loaded.warnings, [], "an absent field is the documented default, not a fault")
        self.assertEqual(loaded.layouts, [])
        self.assertEqual([w.app_id for w in loaded.windows], ["files"])

    def test_layouts_round_trip_through_the_service(self):
        service = SessionService(self.session_path)
        self.assertTrue(service.save(self.state(layouts=[
            {"workspace": 0, "mode": "tiled"},
            {"workspace": 1, "mode": "tiled", "columns": 3},
        ])))
        loaded = service.load()
        self.assertEqual(loaded.warnings, [])
        self.assertEqual(
            [(entry.workspace, entry.mode, entry.columns) for entry in loaded.layouts],
            [(0, "tiled", None), (1, "tiled", 3)],
        )
        written = json.loads(self.session_path.read_text(encoding="utf-8"))
        self.assertEqual(written["layouts"][1]["columns"], 3)

    def test_garbage_in_the_new_field_degrades_element_by_element(self):
        cases = {
            "not a list": ({"mode": "tiled"}, "is not a list"),
            "element not an object": (["tiled"], "not an object"),
            "unknown mode": ([{"workspace": 0, "mode": "mosaic"}], "using floating"),
            "missing workspace": ([{"mode": "tiled"}], "workspace None"),
            "workspace not a number": ([{"workspace": "one", "mode": "tiled"}], "workspace 'one'"),
            "columns not a number": ([{"workspace": 0, "mode": "tiled", "columns": "wide"}],
                                     "automatic shape"),
            "columns negative": ([{"workspace": 0, "mode": "tiled", "columns": -2}],
                                 "automatic shape"),
        }
        for label, (value, needle) in cases.items():
            with self.subTest(label):
                self._write(self.state(layouts=value))
                loaded = SessionService(self.session_path).load()
            self.assertTrue(
                any(needle in warning for warning in loaded.warnings),
                f"{label}: nothing warned like {needle!r} — {loaded.warnings}",
            )

    def test_one_bad_layout_entry_does_not_eat_the_windows(self):
        self._write(self.state(layouts=[{"workspace": 0, "mode": "tiled"}, "junk"]))
        loaded = SessionService(self.session_path).load()
        self.assertEqual([(e.workspace, e.mode) for e in loaded.layouts], [(0, "tiled")])
        self.assertEqual([w.app_id for w in loaded.windows], ["files"])

    def test_a_newer_file_is_still_read_for_what_it_describes(self):
        self._write(self.state(version=SCHEMA_VERSION + 1, layouts=[{"workspace": 0, "mode": "tiled"}]))
        loaded = SessionService(self.session_path).load()
        self.assertTrue(any("newer" in warning for warning in loaded.warnings))
        self.assertEqual([(e.workspace, e.mode) for e in loaded.layouts], [(0, "tiled")])
        self.assertEqual([w.app_id for w in loaded.windows], ["files"])

    # -- the desktop's round trip -----------------------------------------------------

    async def test_the_arrangement_and_the_floating_geometry_both_survive_a_restart(self):
        app = await self._boot()
        await self._open("files", "system")
        manager = app.screen.window_manager
        floating = {record.app_id: record.geometry for record in manager.records}
        self.assertTrue(manager.set_layout(TILED))
        self.assertTrue(manager.set_layout_columns(1))
        await self.pilot.pause()
        tiled = {record.app_id: record.geometry for record in manager.records}
        saved = await self._quit()
        self.assertEqual(saved["layouts"], [{"workspace": 0, "mode": "tiled", "columns": 1}])
        for entry in saved["windows"]:
            self.assertEqual([entry[key] for key in ("x", "y", "cols", "rows")],
                             list(floating[entry["app"]]),
                             "the file carries the floating rectangle, not the cell")

        app2 = await self._boot()
        pilot = _pilot(app2)
        second = app2.screen.window_manager
        self.assertTrue(await wait_until(lambda: second.count == 2, pilot, timeout=10.0))
        self.assertTrue(second.is_tiled(0))
        self.assertEqual(second.layout_columns(0), 1)
        self.assertEqual(
            [record.app_id for record in second.tiled_windows(0)],
            [record.app_id for record in second.records],
        )
        self.assertEqual(
            [record.geometry for record in second.tiled_windows(0)],
            tiled and geometry.tile_grid(2, *second.area, 1),
        )
        second.set_layout(FLOATING)
        await pilot.pause()
        self.assertEqual(
            {record.app_id: record.geometry for record in second.records}, floating,
            "restart, leave tiling, and every original rectangle is back",
        )

    async def test_a_pre_p20_session_file_boots_the_desktop_floating_and_silent(self):
        self._write({
            "version": 1,
            "workspace": 0,
            "windows": [
                {"app": "files", "workspace": 0, "x": 2, "y": 1, "cols": 40, "rows": 10,
                 "state": "normal", "active": True},
                {"app": "system", "workspace": 0, "x": 6, "y": 3, "cols": 40, "rows": 10,
                 "state": "normal", "active": False},
            ],
        })
        app = await self._boot()
        manager = app.screen.window_manager
        self.assertTrue(await wait_until(lambda: manager.count == 2, _pilot(app), timeout=10.0))
        self.assertEqual(manager.layout(0), FLOATING)
        self.assertEqual(manager.count, 2)
        by_id = {record.app_id: record for record in manager.records}
        self.assertEqual(by_id["files"].geometry, (2, 1, 40, 10))
        self.assertNotIn("tiled", app.query_one(PanelHints).build_text())
        self.assertEqual(
            [note.body for note in app.screen.notify_service.history if "layout" in note.body.lower()],
            [],
        )

    async def test_a_tiled_restart_keeps_the_saved_floating_rectangles(self):
        # Coordinates no cascade would invent, so the answer can only come from the file: the tiler
        # arranges the grid on top, and leaving tiling must give these rectangles back exactly.
        self._write({
            "version": SCHEMA_VERSION,
            "workspace": 0,
            "layouts": [{"workspace": 0, "mode": "tiled"}],
            "windows": [
                {"app": "files", "workspace": 0, "x": 33, "y": 11, "cols": 40, "rows": 10,
                 "state": "normal", "active": True},
                {"app": "system", "workspace": 0, "x": 4, "y": 17, "cols": 40, "rows": 10,
                 "state": "normal", "active": False},
            ],
        })
        app = await self._boot()
        manager = app.screen.window_manager
        self.assertTrue(await wait_until(lambda: manager.count == 2, _pilot(app), timeout=10.0))
        by_id = {record.app_id: record for record in manager.records}
        self.assertEqual(
            [record.geometry for record in manager.tiled_windows(0)],
            geometry.tile_grid(2, *manager.area, None),
            "the grid is recomputed for this terminal, not restored from the file",
        )
        manager.set_layout(FLOATING)
        await _pilot(app).pause()
        self.assertEqual(by_id["files"].geometry, (33, 11, 40, 10))
        self.assertEqual(by_id["system"].geometry, (4, 17, 40, 10))

    async def test_a_pinned_shape_round_trips_with_the_mode(self):
        app = await self._boot()
        await self._open("files", "system", "about")
        manager = app.screen.window_manager
        self.assertTrue(manager.set_layout(TILED))
        self.assertTrue(manager.set_layout_columns(1))
        await self.pilot.pause()
        saved = await self._quit()
        self.assertEqual(saved["layouts"], [{"workspace": 0, "mode": "tiled", "columns": 1}])
        app2 = await self._boot()
        second = app2.screen.window_manager
        self.assertTrue(await wait_until(lambda: second.count == 3, _pilot(app2), timeout=10.0))
        self.assertEqual(second.layout_columns(0), 1, "the pinned shape came back")
        self.assertEqual(
            [record.geometry for record in second.tiled_windows(0)],
            geometry.tile_grid(3, *second.area, 1),
        )

    async def test_a_tiled_session_with_a_maximised_window_boots_the_grid_around_it(self):
        self._write({
            "version": SCHEMA_VERSION,
            "workspace": 0,
            "layouts": [{"workspace": 0, "mode": "tiled"}],
            "windows": [
                {"app": "files", "workspace": 0, "x": 0, "y": 0, "cols": 40, "rows": 10,
                 "state": "maximised", "active": True},
                {"app": "system", "workspace": 0, "x": 40, "y": 0, "cols": 40, "rows": 10,
                 "state": "normal", "active": False},
            ],
        })
        app = await self._boot()
        manager = app.screen.window_manager
        pilot = _pilot(app)
        self.assertTrue(await wait_until(lambda: manager.count == 2, pilot, timeout=10.0))
        self.assertTrue(manager.is_tiled(0))
        by_id = {record.app_id: record for record in manager.records}
        self.assertEqual(by_id["files"].state, WindowState.MAXIMISED)
        self.assertEqual(by_id["files"].geometry, (0, 0, *manager.area))
        self.assertEqual([record.app_id for record in manager.tiled_windows(0)], ["system"])
        audit([record.geometry for record in manager.tiled_windows(0)], *manager.area, 1)

    async def test_a_tiled_session_larger_than_the_layer_boots_without_bending_geometry(self):
        # Five windows at the 80×24 floor: the session says tiled, the arithmetic says it cannot be,
        # and the desktop's answer is to boot every window inside the layer and refuse the mode (§6).
        # The Control Panel era re-counts the fit: `settings` declares its audited `(40, 12)` floor
        # (test_registry's geometry pin), and P20's rule is that the grid is chosen from the counts
        # that satisfy *every* window's own minimum — so five visible windows fit two on this layer,
        # not four. The invariant the gate is about is unchanged: over-capacity refuses the mode,
        # every record lands inside the area at its own floor, and the refusal names both numbers.
        self._write({
            "version": SCHEMA_VERSION,
            "workspace": 0,
            "layouts": [{"workspace": 0, "mode": "tiled"}],
            "windows": [
                {"app": app_id, "workspace": 0, "x": index * 2, "y": index * 2, "cols": 40,
                 "rows": 10, "state": "normal", "active": index == 4}
                for index, app_id in enumerate(("about", "system", "files", "editor", "settings"))
            ],
        })
        app = await self._boot(size=(80, 24))
        manager = app.screen.window_manager
        pilot = _pilot(app)
        self.assertTrue(await wait_until(lambda: manager.count == 5, pilot, timeout=15.0))
        self.assertTrue(manager.is_tiled(0), "the saved mode is the user's answer, kept")
        for record in manager.records:
            self.assertLessEqual(record.x + record.cols, manager.area[0], record.geometry)
            self.assertLessEqual(record.y + record.rows, manager.area[1], record.geometry)
            self.assertGreaterEqual(record.cols, record.min_cols)
            self.assertGreaterEqual(record.rows, record.min_rows)
        self.assertEqual(manager.tiling_fit(), (5, 2), "five visible, two fit — said as data")
        notes = [note.body for note in app.screen.notify_service.history]
        self.assertTrue(any("tiles 2 windows" in note for note in notes), notes)


if __name__ == "__main__":
    unittest.main()
