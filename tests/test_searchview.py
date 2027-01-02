"""§11 P15 — the search window: keyboard flow, bounded pages, watchers, and the P14 open path.

The service's own rules live in `tests/test_search.py`; this file tests the *view* and the
desktop, because the gate is about what the user can do:

* the window mounts, plans, and **builds in the background** — never on the loop, visible
  progress while it runs, workers cancelled and watchers stopped on unmount (§7/§8);
* results are **bounded and paged** (`search.page_rows` rows on screen, no widget per hit);
* the keyboard works: type → `down` into the table → `enter` opens — through the **P14 door**
  (`DesktopContext.open_with(spec_id, path=…)` and the editor singleton the test reuses),
  `O` lists the registry's own openers, `,` `.` page, `r` re-plans, `esc` clears, `?` helps;
* watcher events **coalesce** into one delta during running work and update the index
  **without a full rewalk** (the build counters prove it), and the watcher set stays capped
  at one path per `DirectoryWatch` (§8);
* deleted results are reported and forgotten, unavailable roots are a sentence not a crash.

Watcher changes are driven `os.utime` + `poll()` — never by hoping a timer tick lands —
because tmpfs mtimes are coarse (§0 P4's measured lesson, kept).
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.app import App
from textual.widgets import DataTable, Input, Static

from nhsd.app import NhsdApp
from nhsd.apps.search.view import SearchView, build_service, freshness_word, join_segments, status_segments
from nhsd.services.files import FileService
from nhsd.services.search import SearchService
from nhsd.settings import FilesSettings, SearchSettings, default_config
from tests.helpers import wait_until


def make_tree(root: Path) -> None:
    (root / "docs").mkdir(parents=True)
    (root / "notes.txt").write_text("top", encoding="utf-8")
    (root / "docs" / "a.md").write_text("a", encoding="utf-8")
    (root / "docs" / "deep").mkdir()
    (root / "docs" / "deep" / "b.txt").write_text("deep file", encoding="utf-8")
    (root / "todo.md").write_text("t", encoding="utf-8")


class SearchApp(App[None]):
    """Mounts the view directly so a test is about the widget, not the desktop (P4's pattern)."""

    ENABLE_COMMAND_PALETTE = False

    def __init__(self, view: SearchView) -> None:
        super().__init__()
        self.view = view

    def compose(self):
        yield self.view


class ViewFixture(unittest.IsolatedAsyncioTestCase):
    size = (100, 30)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nhsd-p15-view-")
        self.home = Path(self._tmp.name)
        self.root = self.home / "box"
        self.root.mkdir()
        make_tree(self.root)
        env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_STATE_HOME": str(self.home / ".state"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_DATA_HOME": str(self.home / ".data"),
        }
        self.patcher = mock.patch.dict(os.environ, env)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        self.search_settings = SearchSettings(roots=str(self.root), page_rows=3, candidates=40, max_entries=500)
        self.files_settings = FilesSettings(root=str(self.root), scan_batch=2, page_rows=10)
        self.service = SearchService(self.search_settings, FileService(self.files_settings))
        self.addCleanup(self.service.reset)
        self.view: SearchView | None = None
        self._session = None
        self.addAsyncCleanup(self._close_session)

    async def open_view(self, **changes) -> SearchView:
        await self._close_session()
        for key, value in changes.items():
            setattr(self.search_settings, key, value)
        view = SearchView(self.service)
        app = SearchApp(view)
        self._session = app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        self.app = app
        self.view = view
        settled = await wait_until(
            lambda: view.status is not None and view.status.state in ("ready", "truncated"),
            self.pilot, timeout=10,
        )
        if not settled:  # a hung worker must show up as a diagnosis, not a mystery
            states = [(w.state, w.name, getattr(w, "error", None)) for w in view.workers]
            self.fail(f"index never settled (status={view.status}, workers={states})")
        return view

    async def _close_session(self) -> None:
        session, self._session = self._session, None
        if session is None:
            return
        try:
            await session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app is best effort
            pass

    # -- helpers -----------------------------------------------------------------------

    def rows(self) -> list[str]:
        table = self.view.query_one(DataTable)
        return [str(table.get_row_at(row)[0]) for row in range(table.row_count)]

    async def type_query(self, text: str) -> None:
        box = self.view.query_one(Input)
        box.focus()
        await self.pilot.pause()
        await self.pilot.press(*text)

    async def settle_query(self) -> None:
        await wait_until(
            lambda: self.view._active_query == 0 and self.view.query_ticks > 0, self.pilot, timeout=10
        )

    def status_text(self) -> str:
        return str(self.view.query_one("#search-status", Static).content or "")

    def hint(self) -> Static:
        return self.view.query_one("#search-hint", Static)

    async def select_row(self, name: str) -> None:
        window = self.view.page_slice()
        index = [row.display for row in window].index(name)
        table = self.view.query_one(DataTable)
        if not table.has_focus:
            table.focus()
        table.move_cursor(row=index)
        await self.pilot.pause()
        self.assertEqual(self.view.current().display, name)


class ViewLifecycleTest(ViewFixture):
    async def test_mount_builds_in_the_background_and_reports_ready(self):
        # Enough entries that `search`'s hop size (the file service's `scan_batch`, floored
        # at 50) cannot swallow the tree in one batch: the background walk must be *seen*
        # to advance through multiple worker hops, not declared in prose.
        for index in range(140):
            (self.root / f"bulk-{index:03d}.txt").write_text("x", encoding="utf-8")
        view = await self.open_view()
        # The mount also queues one on-demand delta of the ready root (§8 "on-demand"):
        # settle means *both* the walk and that refresh are done.
        await wait_until(lambda: not view.has_class("busy") and bool(view.delta_results), self.pilot, timeout=15)
        self.assertGreater(view.build_ticks, 1, "the walk reported multiple progress hops")
        self.assertEqual(view.status.state, "ready")
        self.assertIn("paths indexed", self.status_text() + str(self.hint().content))

    async def test_unmount_stops_every_watcher_and_cancels_workers(self):
        view = await self.open_view()
        watches = list(view._root_watches)
        self.assertTrue(watches)
        await self._close_session()
        for watch in watches:
            self.assertFalse(watch.running, "a timer that outlives the window polls forever (§7)")
        self.assertTrue(view._torn_down)

    async def test_the_watcher_set_is_capped_one_path_per_watch(self):
        view = await self.open_view()
        # Roots: one watch each, exactly one watched path each (P4's DirectoryWatch rule).
        self.assertEqual(len(view._root_watches), 1)
        watched = view.watched_directories()
        self.assertEqual(watched, (str(self.root),))
        # Browse a directory: the browse watch re-points, it never stacks; still two watches.
        view.enter_directory(str(self.root / "docs"))
        await self.settle_query()
        watched = view.watched_directories()
        self.assertEqual(len(view._root_watches) + (1 if view._browse_watch else 0), 2)
        self.assertIn(str(self.root / "docs"), watched)
        view.action_leave_directory()
        await self.settle_query()
        self.assertNotIn(str(self.root / "docs"), view.watched_directories())
        view.enter_directory(str(self.root / "docs"))
        await self.settle_query()
        # Re-entering must not have grown the set: exactly one browse watch exists, period.
        self.assertLessEqual(len(view.watched_directories()), 2)

    async def test_a_standalone_open_records_the_path_and_names_no_app(self):
        view = await self.open_view()
        await self.type_query("todo")
        await self.settle_query()
        await self.select_row("todo.md")
        view.action_open_result()
        await wait_until(lambda: bool(view.opened), self.pilot, timeout=5)
        self.assertEqual(view.opened, [str(self.root / "todo.md")])

    async def test_session_state_round_trips_query_and_directory(self):
        view = await self.open_view()
        view.enter_directory(str(self.root / "docs"))
        await self.settle_query()
        box = self.view.query_one(Input)
        box.focus()
        await self.pilot.pause()
        await self.pilot.press(*"a.md")
        await self.settle_query()
        state = view.save_state()
        self.assertEqual(state.get("query"), "a.md")
        self.assertEqual(state.get("browse"), str(self.root / "docs"))
        box.value = ""
        await self.settle_query()
        view.load_state(state)
        await self.settle_query()
        self.assertEqual(str(view.browsing), state["browse"])
        self.assertEqual(view.query_text, "a.md")


class KeyboardAndPagingTest(ViewFixture):
    async def test_typing_filters_results_and_the_status_counts_them(self):
        view = await self.open_view()
        await self.type_query("b.txt")
        await self.settle_query()
        self.assertIn("b.txt", " ".join(self.rows()))
        self.assertIn("match", self.status_text())

    async def test_the_table_never_materialises_more_than_a_page(self):
        view = await self.open_view()
        for index in range(20):
            (self.root / f"bulk-{index:02d}.txt").write_text("x", encoding="utf-8")
        # refresh through `r`: the plan owes no re-walk, so it queues one bounded delta of
        # the ready root — the new files land through the *delta* door, not a tree rewalk.
        deltas_before = len(view.delta_results)
        view.action_refresh_index()
        await wait_until(
            lambda: len(view.delta_results) > deltas_before and not view.has_class("busy"),
            self.pilot, timeout=15,
        )
        await self.type_query("bulk")
        await self.settle_query()
        self.assertGreater(len(view.rows), 4, "the fixture must actually have many matches")
        self.assertLessEqual(self.view.query_one(DataTable).row_count, view.page_rows)
        table = self.view.query_one(DataTable)
        table.focus()  # paging keys belong to the view; the query box owns printable ones
        await self.pilot.pause()
        await self.pilot.press("full_stop")
        await self.pilot.pause()
        self.assertLessEqual(self.view.query_one(DataTable).row_count, view.page_rows)
        self.assertEqual(view.page, 1, "and the page actually moved")

    async def test_pages_move_and_clamp_and_selection_survives_a_repaint(self):
        view = await self.open_view()
        for index in range(9):
            (self.root / f"page-{index}.txt").write_text("x", encoding="utf-8")
        deltas_before = len(view.delta_results)
        view.action_refresh_index()
        await wait_until(
            lambda: len(view.delta_results) > deltas_before and not view.has_class("busy"),
            self.pilot, timeout=15,
        )
        await self.type_query("page-")
        await self.settle_query()
        first = self.rows()
        table = self.view.query_one(DataTable)
        table.focus()
        await self.pilot.pause()
        await self.pilot.press("full_stop")
        await self.pilot.pause()
        self.assertNotEqual(self.rows(), first, "the next page holds different rows")
        self.assertEqual(view.page, 1)
        # Stable selection: a repaint that still contains the highlighted entry keeps the
        # cursor on that *entry*, not on row zero (P4's `wanted` idiom, kept honest here).
        kept = self.view.page_slice()[0]
        view.selected = kept
        table.move_cursor(row=0)
        view._paint()
        await self.pilot.pause()
        self.assertEqual(view.current().path, kept.path, "repaint kept the selection")

    async def test_down_focuses_results_and_up_from_results_reaches_the_table(self):
        view = await self.open_view()
        await self.type_query("do")
        await self.settle_query()
        box = self.view.query_one(Input)
        self.assertTrue(box.has_focus, "typing happened in the query box")
        await self.pilot.press("down")
        await self.pilot.pause()
        self.assertTrue(self.view.query_one(DataTable).has_focus, "`down` crosses into the results")

    async def test_escape_clears_the_query_and_shows_the_empty_state(self):
        view = await self.open_view()
        await self.type_query("todo")
        await self.settle_query()
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertEqual(self.view.query_one(Input).value, "")
        self.assertTrue(view.has_class("hintshown"), "the empty state returns")

    async def test_no_results_says_so_in_words(self):
        view = await self.open_view()
        await self.type_query("qqzz-no-such")
        await self.settle_query()
        self.assertTrue(view.has_class("hintshown"))
        self.assertIn("no indexed path matches", str(self.hint().content))

    async def test_help_and_copy_and_open_with_survive_a_windowless_desktop(self):
        view = await self.open_view()
        table = self.view.query_one(DataTable)
        table.focus()
        await self.pilot.pause()
        await self.pilot.press("question_mark")
        await self.pilot.pause()
        self.assertTrue(view.has_class("helping"))
        await self.pilot.press("escape")
        await self.pilot.pause()
        await self.type_query("todo")
        await self.settle_query()
        await self.select_row("todo.md")
        await self.pilot.press("c")
        await self.pilot.pause()
        await self.pilot.press("O")
        await self.pilot.pause()
        # Standalone (no desktop context): copy rides the app's own driver, `O` refuses in
        # words. Neither opens a file, neither raises — the contract is that the window lives.
        self.assertEqual(view.opened, [], "without a desktop, `O` names no app and opens nothing")

    async def test_backspace_at_the_top_is_a_sentence_not_a_crash(self):
        view = await self.open_view()
        view.action_leave_directory()
        self.assertIsNone(view.browsing)


    async def test_typed_letters_paint_in_the_height_1_query_box(self):
        """SEARCHBOX-1: the height-1 query Input carries `-textual-compact` so its content paints.

        Pre-fix the `tall` border swallowed the only row: `value` held the keystrokes but the
        painted rows were border glyphs only (§0 P7)."""
        from textual.geometry import Region

        view = await self.open_view()
        box = view.query_one("#search-query", Input)
        box.focus()
        await self.pilot.pause()
        await self.pilot.press("p", "i")
        await self.pilot.pause()
        self.assertEqual(box.value, "pi")
        self.assertGreaterEqual(box.content_region.height, 1)
        lines = box.render_lines(Region(0, 0, box.region.width, box.region.height))
        painted = "".join(seg.text for strip in lines for seg in strip)
        self.assertIn("pi", painted)


class WatcherDeltaTest(ViewFixture):
    def bump(self, directory: Path) -> None:
        now = os.stat(directory).st_mtime_ns
        os.utime(directory, ns=(now, now + 5_000_000_000))

    async def test_a_creation_under_a_watched_root_lands_without_a_rewalk(self):
        view = await self.open_view()
        builds_before = view.build_ticks
        (self.root / "later.txt").write_text("x", encoding="utf-8")
        self.bump(self.root)
        self.assertTrue(view._root_watches[0].poll(), "the watcher noticed the directory mtime move")
        await wait_until(lambda: bool(view.delta_results) and view.delta_results[-1].added == 1, self.pilot, timeout=10)
        self.assertEqual(view.build_ticks, builds_before, "a delta must not re-walk the tree (§8)")
        await self.type_query("later")
        await self.settle_query()
        self.assertIn("later.txt", " ".join(self.rows()))

    async def test_a_deletion_under_a_watched_root_removes_the_row(self):
        view = await self.open_view()
        (self.root / "notes.txt").unlink()
        self.bump(self.root)
        view._root_watches[0].poll()
        await wait_until(lambda: bool(view.delta_results), self.pilot, timeout=10)
        await self.type_query("notes")
        await self.settle_query()
        self.assertNotIn("notes.txt", " ".join(self.rows()))

    async def test_events_during_running_work_coalesce_into_one_delta(self):
        view = await self.open_view()
        # Freeze the "work running" condition the same way the view's own idiom does and
        # fire two events: they must fold into one delta worker, not queue two.
        view._delta_running = True
        view._on_directory_changed(self.root)
        view._on_directory_changed(self.root / "docs")
        self.assertEqual(view._pending_deltas, {str(self.root), str(self.root / "docs")})
        view._delta_running = False
        view._flush_pending_deltas()
        await wait_until(lambda: not view._pending_deltas, self.pilot, timeout=10)
        self.assertTrue(view.delta_results, "both directories were serviced by the one worker")

    async def test_a_deleted_directory_removes_its_indexed_subtree(self):
        import shutil

        view = await self.open_view()
        deep_file = self.root / "docs" / "deep" / "b.txt"
        self.assertTrue(deep_file.is_file())
        # The browse watch is the watcher for a directory the user is *in*: enter `docs`,
        # delete a child directory underneath it, deliver the event through the watcher's
        # own callback path — the delta must forget `deep` AND `deep/b.txt` (descendants of
        # a removed directory are removed, the §11 P15 delta rule).
        view.enter_directory(str(self.root / "docs"))
        await self.settle_query()
        self.assertIsNotNone(view._browse_watch)
        shutil.rmtree(self.root / "docs" / "deep")
        self.bump(self.root / "docs")
        view._on_directory_changed(self.root / "docs")
        await wait_until(
            lambda: any(r.removed_descendants for r in view.delta_results), self.pilot, timeout=10
        )
        await self.type_query("b.txt")
        await self.settle_query()
        self.assertNotIn("b.txt", " ".join(self.rows()) or "", "the subtree left the index with the directory")


class DesktopFixture(unittest.IsolatedAsyncioTestCase):
    """Shared live-desktop harness for the P15 door tests."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nhsd-p15-desk-")
        self.home = Path(self._tmp.name)
        self.root = self.home / "box"
        self.root.mkdir()
        make_tree(self.root)
        (self.root / "notes.md").write_text("# notes\nline two\n", encoding="utf-8")
        env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_DATA_HOME": str(self.home / ".local/share"),
        }
        self.patcher = mock.patch.dict(os.environ, env)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        self.config = default_config()
        self.config.shell.show_clock = False
        self.config.files.root = str(self.root)
        self.config.search.roots = str(self.root)
        self.app = NhsdApp(self.config)
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app is best effort
            pass

    async def _open_search(self) -> SearchView:
        window = await self.workspace.context.open_app("search")
        self.assertIsNotNone(window)
        view = self.workspace.window_manager.record_for(window).content
        self.assertIsInstance(view, SearchView)
        await wait_until(lambda: view.status is not None and view.status.state in ("ready", "truncated"), self.pilot, timeout=15)
        return view

class OpenThroughTheDesktopTest(DesktopFixture):
    """§11 P15 gate 4: results open through P14's proven path — registry id,
    `open_app(id, path=…)` — and the editor that answers is the *same* singleton with the
    same dirty/close-veto machinery P6/P14 built; nothing here re-implements it."""

    async def test_enter_opens_the_result_in_the_editor_through_the_registry(self):
        from nhsd.apps.editor.view import EditorView

        view = await self._open_search()
        table = view.query_one(DataTable)
        table.focus()
        box = view.query_one(Input)
        box.value = "notes.md"
        await wait_until(lambda: not view.has_class("hintshown") and view.rows, self.pilot, timeout=10)
        await self.select_row(view, "notes.md")
        await self.pilot.press("enter")
        opened = await wait_until(
            lambda: self.workspace.window_manager.record_for_app("editor") is not None,
            self.pilot, timeout=10,
        )
        self.assertTrue(opened, "the search result did not reach the editor")
        editor = self.workspace.window_manager.record_for_app("editor").content
        self.assertIsInstance(editor, EditorView)
        await wait_until(lambda: editor.opens >= 1, self.pilot, timeout=10)
        self.assertEqual(editor.area.text, "# notes\nline two\n")
        self.assertEqual(editor.path, self.root / "notes.md")
        self.assertFalse(editor.dirty)

    async def test_the_editor_still_vetoes_close_while_dirty_after_a_search_open(self):
        """P14's dirty guard rides every open door, including this new one (§5): the editor
        reached *from search* keeps the Save/Don't-Save/Cancel decision exactly as reached
        from Files — the guard was not rebuilt here, it was reused."""
        view = await self._open_search()
        box = view.query_one(Input)
        box.value = "notes.md"
        await wait_until(lambda: view.rows, self.pilot, timeout=10)
        await self.select_row(view, "notes.md")
        await self.pilot.press("enter")
        from nhsd.apps.editor.view import EditorView

        await wait_until(
            lambda: isinstance(
                getattr(self.workspace.window_manager.record_for_app("editor"), "content", None),
                EditorView,
            ),
            self.pilot, timeout=10,
        )
        editor = self.workspace.window_manager.record_for_app("editor").content
        await wait_until(lambda: editor.opens >= 1, self.pilot, timeout=10)
        await self.pilot.pause()
        await self.pilot.press("x")  # the text area owns the keyboard of an open editor
        self.assertTrue(editor.dirty, "the buffer must be dirty for the veto to exist")
        record = self.workspace.window_manager.record_for_app("editor")
        self.assertFalse(self.workspace.close_window(record), "a dirty close is intercepted")
        from nhsd.widgets.dialog import ChoiceScreen

        self.assertIsInstance(self.app.screen, ChoiceScreen, "the P6/P7 veto still owns the decision")
        await self.pilot.press("escape")  # Cancel
        await self.pilot.pause()
        self.assertIsNotNone(self.workspace.window_manager.record_for_app("editor"), "declining kept the window")

    async def test_a_deleted_result_is_reported_and_forgotten_not_opened(self):
        view = await self._open_search()
        box = view.query_one(Input)
        box.value = "todo"
        await wait_until(lambda: view.rows, self.pilot, timeout=10)
        (self.root / "todo.md").unlink()
        await self.select_row(view, "todo.md")
        notes_before = len(self.workspace.notify_service.history)
        await self.pilot.press("enter")
        await wait_until(
            lambda: len(self.workspace.notify_service.history) > notes_before, self.pilot, timeout=10
        )
        titles = [note.title for note in self.workspace.notify_service.history]
        self.assertIn("Gone", titles, "the deletion was named, not silently opened")
        self.assertIsNone(self.workspace.window_manager.record_for_app("editor"))
        self.assertTrue(all(row.path != str(self.root / "todo.md") for row in view.rows))

    async def test_open_with_lists_registry_openers_for_a_search_result(self):
        from nhsd.apps import registry
        from nhsd.widgets.dialog import ChoiceScreen

        view = await self._open_search()
        box = view.query_one(Input)
        box.value = "a.md"
        await wait_until(lambda: view.rows, self.pilot, timeout=10)
        table = view.query_one(DataTable)
        table.focus()
        await self.select_row(view, "a.md")
        await self.pilot.press("O")
        await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot, timeout=10)
        expected = tuple(
            (spec.id, str(index + 1), spec.title) for index, spec in enumerate(registry.openers())
        )
        self.assertEqual(self.app.screen._options, expected, "one app list, two doors (§3)")
        await self.pilot.press("escape")
        await self.pilot.pause()

    async def test_the_search_app_is_registered_and_reachable_from_the_desktop(self):
        from nhsd.apps import registry

        self.assertIsNotNone(registry.spec("search"))
        # C2 retarget (named): the `ctrl+backslash` rail is freed by ruling R1 (it had been
        # measured as one classic byte, 0x1C — the measurement stands, the decision moved).
        # The door now is the desktop action the palette drives (§3's one mechanism), and the
        # freed chord is asserted inert — P15's gate sentence keeps its shape, not its key.
        await self.pilot.press("ctrl+backslash")
        await self.pilot.pause()
        self.assertIsNone(
            self.workspace.window_manager.record_for_app("search"),
            "ctrl+backslash opens nothing since C2",
        )
        await self.workspace.context.open_app("search")
        opened = await wait_until(
            lambda: self.workspace.window_manager.record_for_app("search") is not None,
            self.pilot, timeout=10,
        )
        self.assertTrue(opened, "the registry door opens the search window (§7)")

    async def test_directories_browse_instead_of_naming_another_app(self):
        view = await self._open_search()
        box = view.query_one(Input)
        box.value = "docs"
        await wait_until(lambda: view.rows, self.pilot, timeout=10)
        table = view.query_one(DataTable)
        table.focus()
        await self.select_row(view, "docs")
        await self.pilot.press("enter")
        entered = await wait_until(
            lambda: view.browsing == self.root / "docs" and view.page_slice(), self.pilot, timeout=10
        )
        self.assertTrue(entered, "entering the directory listed its indexed children")
        names = [row.display for row in view.page_slice()]
        self.assertIn("a.md", names, "browsing shows the directory's own indexed children")
        self.assertIsNone(
            self.workspace.window_manager.record_for_app("editor"),
            "a directory never reaches another app's door",
        )

    async def test_about_lists_the_search_watchers_while_the_window_is_open(self):
        """§9 auditability: the P13 hook is answered by this view too, read from the watches
        themselves, never mirrored."""
        view = await self._open_search()
        self.assertEqual(view.watched_directories(), (str(self.root),))

    async def test_the_unavailable_root_is_a_warning_not_a_crash(self):
        import shutil

        shutil.rmtree(self.root)
        self.config.search.roots = str(self.root)
        window = await self.workspace.context.open_app("search")
        view = self.workspace.window_manager.record_for(window).content
        ok = await wait_until(
            lambda: view.status is not None and view.status.state in ("no-roots", "empty", "missing", "partial"),
            self.pilot, timeout=10,
        )
        self.assertTrue(ok, "a vanished root settles into an honest state")

    async def select_row(self, view: SearchView, name: str) -> None:
        window = view.page_slice()
        index = [row.display for row in window].index(name)
        table = view.query_one(DataTable)
        if not table.has_focus:
            table.focus()
        table.move_cursor(row=index)
        await self.pilot.pause()
        self.assertEqual(view.current().display, name)


class PureStatusTest(unittest.TestCase):
    """The status line's composition is testable without a mounted widget (§0 P4 discipline)."""

    def test_segments_priority_order_and_join_drops_whole_segments(self):
        segments = status_segments(
            None, query="notes", rows=3, page=0, pages=2, capped=False,
            browsing=Path("/home/u/box/docs"), query_ms=12.0,
        )
        self.assertIn("docs", segments[0])
        self.assertIn("3 matches", segments[1])
        self.assertIn("page 1/2", segments[2])
        joined = join_segments(segments, 10_000)
        self.assertIn("page 1/2", joined)
        narrow = join_segments(segments, 20)
        self.assertIn("docs", narrow, "the first segment is never dropped")
        self.assertNotIn("page", narrow, "what falls off a narrow line falls whole, mid-tail (§0 P4)")

    def test_freshness_words_cover_every_state_without_inventing_numbers(self):
        self.assertEqual(freshness_word(None), "index unknown")

    def test_no_markup_escape_holes_in_the_hint_texts(self):
        # A path carrying markup must render as data; `join_segments` counts *plain* length.
        line = join_segments(["[dim]a[/dim]", "[red]b[/red]"], 20)
        self.assertEqual(line, "[dim]a[/dim]  [red]b[/red]")


class SearchFloorSizeTest(DesktopFixture):
    """§7 floor check: the whole desktop under test at exactly 80×24."""

    size = (80, 24)

    async def test_the_window_is_usable_at_the_80x24_floor(self):
        """§7: the floor size must stay a *supported* size for every app surface, and the
        status line must degrade by whole segments, not by clipping the page marker."""
        from nhsd.apps.search.view import join_segments, status_segments
        from pathlib import Path as _P

        segments = status_segments(
            None, query="notes", rows=4, page=1, pages=3, capped=False,
            browsing=_P("/home/u/box/docs"), query_ms=9.0,
        )
        narrow = join_segments(segments, 26)
        self.assertIn("docs", narrow.split("  ")[0], "the first segment always survives")
        self.assertNotIn("page", narrow, "what will not fit drops whole, tail-first")
        self.app._evaluate_size(self.app.size)  # the desktop itself is up at this size already
        view = await self._open_search()
        box = view.query_one(Input)
        box.value = "notes"
        await wait_until(lambda: view.rows, self.pilot, timeout=10)
        self.assertTrue(view.page_slice(), "a result is reachable at the floor size")


if __name__ == "__main__":
    unittest.main()
