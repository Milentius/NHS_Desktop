"""Compact desktop tiles (post-P23 enhancement: the launcher grid behind the windows).

Three shapes, like the feature:

* **`TileDataTest`** — `tile_entries` is pure data over `AppSpec` records and
  `settings.TileShortcut` records (§3's single sources), read headless: composition order,
  field mapping, and the shipped defaults.
* **`GridCompositionTest` / `KeyboardTest`** — the grid on the live desktop: one tile per
  registry line plus one per shortcut, mounted first inside the `WindowLayer` so windows
  stack above it, focus starting on the first tile, and arrow keys walking the painted
  grid predictably (every move asserted against the layout engine's *own* column count).
* **`ActivationTest` / `FolderDeliveryTest`** — the doors: **enter** and a double-click
  launch through `DesktopContext.open_app` (mocked to pin the exact call; a covering
  window swallowing the click is the contrast case), and the real path — a folder tile
  opening the Files window at the configured directory, and re-finding the same singleton
  on the next activation. A failing launch is a notification, not a crash (§6).

Windows for the click-containment test are `PlaceholderBody` bodies like every WM test
since P1 — the launch door itself is pinned with a mocked `open_app`; the only real
launches are the About window (which reads nothing) and the Files window, which runs
inside a throwaway `$HOME` so no test ever enumerates the developer's home (§6's XDG
isolation, the `test_filemanager.py` ViewHarness pattern).
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from contextlib import suppress
from pathlib import Path
from unittest import mock

from textual.events import Resize
from textual.geometry import Size

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.settings import DEFAULT_TILE_SHORTCUTS, default_config, tile_shortcuts
from nhsd.shell.toosmall import TooSmallScreen
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.tiles import MIN_CELL_WIDTH, DesktopTiles, Tile, TileEntry, tile_entries
from nhsd.wm.window import Window, WindowLayer
from tests.helpers import PlaceholderBody, close_nhsd_handlers, wait_until


class TileDataTest(unittest.TestCase):
    def test_app_tiles_are_the_registry_in_registry_order(self):
        entries = tile_entries(registry.APPS, tile_shortcuts())
        apps = entries[: len(registry.APPS)]
        self.assertEqual([e.app_id for e in apps], [spec.id for spec in registry.APPS])
        self.assertTrue(all(e.kind == "app" and e.path is None for e in apps))
        for entry, spec in zip(apps, registry.APPS):
            # the expanded palette glyph and the spec's own title/category (§3's one naming)
            self.assertEqual(entry.glyph, spec.glyphs[1])
            self.assertEqual(entry.title, spec.title)
            self.assertEqual(entry.sub, spec.category)

    def test_folder_tiles_follow_the_apps_from_the_settings_data(self):
        entries = tile_entries(registry.APPS, tile_shortcuts())
        folders = entries[len(registry.APPS):]
        shortcuts = tile_shortcuts()
        self.assertEqual(len(folders), len(shortcuts))
        for entry, shortcut in zip(folders, shortcuts):
            self.assertEqual(entry.kind, "folder")
            self.assertEqual(entry.app_id, shortcut.launch_app)
            self.assertEqual(entry.title, shortcut.label)
            self.assertEqual(entry.path, shortcut.path)
            self.assertEqual(entry.sub, shortcut.path)

    def test_the_shipped_defaults_are_home_downloads_and_documents(self):
        self.assertEqual(
            [(s.label, s.path, s.launch_app) for s in DEFAULT_TILE_SHORTCUTS],
            [("Home", "~", "files"), ("Downloads", "~/Downloads", "files"),
             ("Documents", "~/Documents", "files")],
        )

    def test_the_grid_count_is_registry_plus_settings(self):
        entries = tile_entries(registry.APPS, tile_shortcuts())
        self.assertEqual(len(entries), len(registry.APPS) + len(DEFAULT_TILE_SHORTCUTS))

    def test_empty_inputs_compose_an_empty_grid_not_an_error(self):
        self.assertEqual(tile_entries([], []), ())


class DesktopTilesBase(unittest.IsolatedAsyncioTestCase):
    size = (100, 30)

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        config = default_config()
        config.shell.show_clock = False
        self.app = NhsdApp(config)
        self._ctx = self.app.run_test(size=self.size)
        self.pilot = await self._ctx.__aenter__()
        self.addAsyncCleanup(self._close)
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.assertIsInstance(self.workspace, WorkspaceScreen)
        self.grid = self.workspace.query_one(DesktopTiles)
        self.tiles = tuple(self.grid.query(Tile))
        self.entries = tile_entries(registry.APPS, tile_shortcuts())

    async def _close(self) -> None:
        with suppress(Exception):
            await self._ctx.__aexit__(None, None, None)

    def _focused_entry(self) -> TileEntry | None:
        focused = self.app.focused
        return focused.entry if isinstance(focused, Tile) else None

    async def _press(self, key: str) -> None:
        await self.pilot.press(key)
        await self.pilot.pause()

    async def _focus(self, index: int) -> None:
        self.tiles[index].focus()
        await self.pilot.pause()

    def mock_launches(self) -> list[tuple[str, dict]]:
        """Replace the context's launch door with a recorder: the *call* is the assertion."""
        calls: list[tuple[str, dict]] = []

        async def record(app_id: str, **kwargs) -> None:
            calls.append((app_id, kwargs))

        self.workspace.context.open_app = record
        return calls

    async def _wait_for_calls(self, calls: list, count: int = 1) -> None:
        settled = await wait_until(lambda: len(calls) >= count, self.pilot)
        self.assertTrue(settled, f"the activation never reached open_app (got {calls})")


class GridCompositionTest(DesktopTilesBase):
    async def test_the_grid_renders_one_tile_per_registry_line_and_per_shortcut(self):
        self.assertEqual(len(self.tiles), len(self.entries))
        self.assertEqual(tuple(t.entry for t in self.tiles), self.entries)
        # the painted text is the entry's own glyph + title, plus its data line (§9: escaped)
        first = str(self.tiles[0].render().plain)
        self.assertIn(registry.APPS[0].glyphs[1], first)
        self.assertIn(registry.APPS[0].title, first)
        last = str(self.tiles[-1].render().plain)
        self.assertIn(tile_shortcuts()[-1].path, last)

    async def test_the_grid_sits_in_the_window_layer_below_every_window(self):
        self.assertIsInstance(self.grid.parent, WindowLayer)
        await self.workspace.window_manager.open(PlaceholderBody("above"), title="above")
        await self.pilot.pause()
        children = list(self.grid.parent.children)
        self.assertEqual(children[0], self.grid, "tiles mount first: DOM order is the z stack (§4)")
        self.assertIsInstance(children[-1], Window, "the window mounts above the grid, not beside it")

    async def test_columns_reflow_with_the_desktop_and_navigation_follows(self):
        # 100 columns fit floor((100+1)/(18+1)) cells; the layout engine reports the number
        self.assertEqual(self.grid.columns, (100 + 1) // (MIN_CELL_WIDTH + 1))
        self.app.post_message(Resize.from_dimensions(Size(80, 24), None))
        await self.pilot.pause()
        self.assertEqual(self.grid.columns, (80 + 1) // (MIN_CELL_WIDTH + 1))
        self.assertEqual(len(tuple(self.grid.query(Tile))), len(self.entries), "no tile churn")
        # and the arrows walked by the keyboard move by the *new* column count
        await self._press("right")
        await self._press("down")
        self.assertEqual(self._focused_entry(), self.entries[self.grid.columns + 1])

    async def test_the_grid_survives_the_too_small_floor_round_trip(self):
        await self._press("right")
        before = self._focused_entry()
        self.app.post_message(Resize.from_dimensions(Size(60, 20), None))
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, TooSmallScreen)
        self.app.post_message(Resize.from_dimensions(Size(*self.size), None))
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, WorkspaceScreen)
        self.assertEqual(len(tuple(self.grid.query(Tile))), len(self.entries))
        self.assertEqual(self._focused_entry(), before, "the selection came back with the screen")


class KeyboardTest(DesktopTilesBase):
    async def test_boot_focus_lands_on_the_first_tile(self):
        self.assertIsInstance(self.app.focused, Tile)
        self.assertEqual(self._focused_entry(), self.entries[0])

    async def test_arrows_walk_the_grid_and_visit_every_tile(self):
        columns = self.grid.columns
        # a serpentine that only uses the four arrows: right across row 0, down, left across
        # row 1, down, right across what remains (a short last row simply clamps early)
        # BM1 retarget (named, ADDITIVE — the visit-every-tile promise is unchanged):
        # the shipped list is 13 apps + 3 shortcuts = 16, no longer the exact rectangle of
        # 3x5 the original serpentine assumed. Down from a high column at a short last row
        # CLAMPS (the clamps test pins that behaviour), so the walk now ends with one
        # recovery sweep to column 0 and a second descent — extra presses clamp harmlessly
        # at the grid end, so on an exact rectangle this route visits exactly what it did.
        route = (
            ["right"] * (columns - 1)
            + ["down"]
            + ["left"] * (columns - 1)
            + ["down"]
            + ["right"] * (columns - 1)
            + ["down"]
            + ["left"] * (columns + 1)
            + ["down"]
            + ["right"] * (columns + 1)
        )
        visited = {self.tiles.index(self.app.focused)}
        for key in route:
            await self._press(key)
            focused = self.app.focused
            self.assertIsInstance(focused, Tile, f"{key} lost the grid focus")
            visited.add(self.tiles.index(focused))
        self.assertEqual(visited, set(range(len(self.entries))),
                         "arrow keys reached every tile of the grid")

    async def test_moves_clamp_at_every_edge_instead_of_wrapping(self):
        await self._press("left")
        self.assertEqual(self._focused_entry(), self.entries[0])
        await self._press("up")
        self.assertEqual(self._focused_entry(), self.entries[0])
        # row end: right past the last cell of a full row is a no-op
        columns = self.grid.columns
        await self._focus(columns - 1)
        await self._press("right")
        self.assertEqual(self._focused_entry(), self.entries[columns - 1])
        # grid end: down from the last row and right from the last tile both stop
        await self._focus(len(self.entries) - 1)
        await self._press("down")
        await self._press("right")
        self.assertEqual(self._focused_entry(), self.entries[-1])

    async def test_down_from_a_short_last_row_column_does_not_teleport(self):
        entries = self.entries
        columns = self.grid.columns
        remainder = len(entries) % columns
        if remainder == 0:  # pragma: no cover - the shipped list is not an exact rectangle
            self.skipTest("grid is an exact rectangle")
        # BM1 retarget (named, ADDITIVE): the probe was hardcoded to `2 * columns - 1`,
        # which silently assumed 15 entries. The general statement of the guard is the LAST
        # CELL OF THE LAST FULL ROW: the short final row beneath it has no cell in this
        # column (a short row always fills from column 0), so "down" must clamp in place,
        # never teleport to the final row's first cell. Same key, same expected entry,
        # stronger reach: it holds for any (count, columns) pair.
        full_rows = len(entries) // columns
        probe = (full_rows - 1) * columns + (columns - 1)
        await self._focus(probe)
        await self._press("down")
        self.assertEqual(self._focused_entry(), entries[probe])

    async def test_the_desktop_chords_still_work_with_the_grid_focused(self):
        # §0's P6 lesson in reverse: tile bindings are the tile's own, and must not swallow
        # the screen's chords. C2 retarget (named): the About rail `ctrl+a` is freed (R1), so
        # the surviving desktop chord is `ctrl+t` — the same "a focused tile must not eat a
        # screen binding" claim, on a key that still exists. Terminal is the one app C2 keeps
        # a rail for; opening it never reads the real filesystem.
        await self._press("ctrl+t")
        launched = await wait_until(
            lambda: any(r.app_id == "terminal" for r in self.workspace.window_manager.records),
            self.pilot,
        )
        self.assertTrue(launched, "the keyboard chord survived the new focusable surface")


class ActivationTest(DesktopTilesBase):
    async def test_enter_on_an_app_tile_calls_the_registry_door_without_a_path(self):
        calls = self.mock_launches()
        await self._press("enter")
        await self._wait_for_calls(calls)
        self.assertEqual(calls, [(self.entries[0].app_id, {})])
        self.assertEqual(list(self.workspace.window_manager.records), [],
                         "the mocked door opened nothing — the entry routing is what is pinned")

    async def test_enter_on_a_folder_tile_calls_open_app_with_the_path_channel(self):
        calls = self.mock_launches()
        folder_index = len(registry.APPS)
        await self._focus(folder_index)
        await self._press("enter")
        await self._wait_for_calls(calls)
        self.assertEqual(
            calls,
            [(self.entries[folder_index].app_id, {"path": self.entries[folder_index].path})],
        )

    async def test_a_single_click_selects_and_a_double_click_activates_exactly_once(self):
        calls = self.mock_launches()
        target = self.tiles[2]
        await self.pilot.click(target, offset=(2, 0))
        await self.pilot.pause()
        self.assertIs(self.app.focused, target, "clicking a tile selects it")
        self.assertIn("▸", str(target.render().plain), "the selection marker is painted")
        self.assertEqual(calls, [], "a single click never launches")
        await self.pilot.double_click(target, offset=(2, 0))
        await self._wait_for_calls(calls)
        await self.pilot.pause(0.2)
        self.assertEqual(calls, [(self.entries[2].app_id, {})],
                         "chain 1 + chain 2 answered exactly one activation")

    async def test_a_window_covering_a_tile_absorbs_the_click(self):
        calls = self.mock_launches()
        await self.workspace.window_manager.open(PlaceholderBody("cover"), title="cover")
        await self.pilot.pause()
        record = self.workspace.window_manager.active
        region = record.widget.region
        # pick a tile that lies under the window and click that point of the layer
        covered = next(t for t in self.tiles if region.contains(t.region.x + 1, t.region.y + 1))
        layer = self.grid.parent
        await self.pilot.click(
            layer,
            offset=(covered.region.x + 1 - layer.region.x, covered.region.y + 1 - layer.region.y),
        )
        await self.pilot.pause(0.2)
        self.assertEqual(calls, [], "the tile under the window answered nothing (§4 z stack)")
        self.assertNotIsInstance(self.app.focused, Tile, "the click activated the window")

    async def test_a_real_enter_opens_the_window_through_the_existing_door(self):
        # the unmocked contrast: the registry's own door does what it always does — open and
        # focus through the window manager, the same path as the palette and the chords.
        self.tiles[0].focus()
        await self.pilot.pause()
        await self._press("enter")
        launched = await wait_until(
            lambda: any(r.app_id == self.entries[0].app_id
                        for r in self.workspace.window_manager.records),
            self.pilot,
        )
        self.assertTrue(launched, "enter launched through DesktopContext.open_app")
        record = self.workspace.window_manager.active
        self.assertEqual(record.app_id, self.entries[0].app_id)
        self.assertEqual(self.workspace.query_one(WindowLayer).children[0], self.grid)

    async def test_a_refused_launch_notifies_and_the_desktop_survives(self):
        async def boom(app_id: str, **kwargs) -> None:
            raise RuntimeError("view exploded")

        self.workspace.context.open_app = boom
        await self._press("enter")
        settled = await wait_until(
            lambda: any(n.title == "Desktop tiles" for n in self.workspace.notify_service.history),
            self.pilot,
        )
        self.assertTrue(settled, "the refusal says so on the one notify channel (§5)")
        note = next(n for n in self.workspace.notify_service.history if n.title == "Desktop tiles")
        self.assertIn("RuntimeError", note.body)
        self.assertIsInstance(self.app.screen, WorkspaceScreen)
        self.assertEqual(list(self.workspace.window_manager.records), [])

    async def test_a_tile_activation_after_teardown_is_inert(self):
        # the same §3 answer every late door gives: no context, no window, no crash.
        calls = self.mock_launches()
        self.workspace.context = None
        await self._press("enter")
        await self.pilot.pause(0.2)
        self.assertEqual(calls, [])


class FolderDeliveryTest(DesktopTilesBase):
    """The *real* folder door: `open_app("files", path=…)` → `request_path` → `navigate`.

    The launch path must be the desktop's own (§3), so the Files window is opened for real —
    inside a throwaway `$HOME` so a file-manager boot scan never reads the developer's home.
    """

    async def asyncSetUp(self) -> None:
        self._tmp = Path(tempfile.mkdtemp(prefix="nhsd-tiles-home-"))
        self.addCleanup(shutil.rmtree, self._tmp, True)
        env = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self._tmp),
                "XDG_CONFIG_HOME": str(self._tmp / ".config"),
                "XDG_STATE_HOME": str(self._tmp / ".state"),
                "XDG_CACHE_HOME": str(self._tmp / ".cache"),
                "XDG_DATA_HOME": str(self._tmp / ".data"),
            },
        )
        env.start()
        self.addCleanup(env.stop)
        (self._tmp / "Downloads").mkdir()
        await super().asyncSetUp()

    async def _files_records(self):
        launched = await wait_until(
            lambda: bool([r for r in self.workspace.window_manager.records if r.app_id == "files"]),
            self.pilot,
        )
        self.assertTrue(launched, "the folder tile opened the Files window (§3's one door)")
        return [r for r in self.workspace.window_manager.records if r.app_id == "files"]

    async def test_a_folder_tile_opens_the_files_window_at_that_directory(self):
        index = len(registry.APPS) + 1  # the Downloads shortcut
        await self._focus(index)
        await self._press("enter")
        records = await self._files_records()
        self.assertEqual(str(records[0].content.path), str(self._tmp / "Downloads"))

    async def test_reactivating_a_folder_refocuses_the_singleton_and_re_navigates_it(self):
        await self._focus(len(registry.APPS) + 1)  # Downloads
        await self.pilot.pause()
        await self._press("enter")
        await self._files_records()
        await self._focus(len(registry.APPS))  # Home, same app, other directory
        await self._press("enter")
        await self.pilot.pause()
        records = [r for r in self.workspace.window_manager.records if r.app_id == "files"]
        self.assertEqual(len(records), 1, "one Files window, re-navigated — not a second copy (§3)")
        self.assertEqual(str(records[0].content.path), str(self._tmp))


if __name__ == "__main__":  # pragma: no cover - the runner is `make test`
    unittest.main()
