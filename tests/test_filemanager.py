"""§11 P4 — the file manager: bounded table, hand-populated tree, keyboard actions, confined trash.

The service's own rules are tested in `tests/test_files.py`. This file tests the *view*, because the
gate is about what the user can do and what the UI refuses to do:

* the table stays bounded and paged while a large directory is still being read;
* sorting, refreshing and filtering are keyboard operations (§7: the mouse must not be a prerequisite);
* the tree reads only the directory whose node was expanded;
* a delete asks first, names the path, and refuses anything the §9 boundary forbids — including the
  boundary itself and a symlink that points out of it;
* the watcher notices the current directory and nothing else;
* opening the app through the P3 registry wires all of the above from the desktop's own config.

No test here asserts on wall-clock *text*, and none waits on a sleep to decide whether a change was
seen: watcher changes are driven by `poll()` plus `os.utime`, everything else by `wait_until` on a
state predicate. Where a duration is asserted (`SLOW_THRESHOLD`, 500 ms) it is Textual's own definition
of a stalled loop, not an invented one, and it is asserted on measured *overshoot*, not on elapsed time.
"""

from __future__ import annotations

import asyncio
import errno
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from textual.app import App
from textual.screen import Screen
from textual.widgets import DataTable, Input, Static
from textual.widgets._tree import TreeNode

from nhsd.app import NhsdApp
from nhsd.apps.files import FilesView, create, start_path
from nhsd.apps.files.tree import EMPTY_LABEL, PathTree
from nhsd.apps.files.view import SORT_CYCLE, format_row, page_line, scan_line, sort_line, summarize
from nhsd.services.files import DirectoryListing, EntryKind, FileEntry, FileService, ScanBatch
from nhsd.settings import FilesSettings, default_config
from nhsd.util import paths
from nhsd.widgets.dialog import ConfirmScreen, PromptScreen
from tests.helpers import wait_until

SLOW_THRESHOLD = 0.5  # seconds: textual's own "slow" warning boundary


def _strip_markup(text: str) -> str:
    """The columns a marked-up string will actually draw (same rule as `plain_length` in the view)."""
    import re

    return re.sub(r"\[/?[a-z#/=0-9 ]*\]", "", text or "")


#: The fixture listing in the default sort (directories first, then names, case-insensitive). The type
#: column carries the "/" marker; the name column does not (§11 P4: one fact per column).
FIXTURE_ORDER = ["adir", "bdir", "big.txt", "small.txt"]


def make_tree(root: Path) -> None:
    """The fixture every view test shares: directories, files of different sizes, a hidden entry."""
    (root / "adir").mkdir()
    (root / "adir" / "sub").mkdir()
    (root / "adir" / "sub" / "deep.txt").write_text("deep", encoding="utf-8")
    (root / "adir" / "inner.txt").write_text("inside", encoding="utf-8")
    (root / "bdir").mkdir()
    (root / "small.txt").write_text("x", encoding="utf-8")
    (root / "big.txt").write_text("x" * 5000, encoding="utf-8")
    (root / ".hidden").write_text("h", encoding="utf-8")


def rows(view: FilesView) -> list[str]:
    """The table's first column, as the user reads it."""
    table = view.query_one(DataTable)
    return [str(table.get_row_at(index)[0]).split()[0] for index in range(table.row_count)]


class FileManagerApp(App[None]):
    """Mounts the view directly, so a test can be about the file manager rather than the desktop (§1)."""

    def __init__(self, view: FilesView) -> None:
        super().__init__()
        self.view = view

    def compose(self):
        yield self.view


class ViewFixture(unittest.IsolatedAsyncioTestCase):
    size = (100, 30)

    def setUp(self) -> None:
        # One throwaway home per test: the boundary and the trash both point at it, so nothing a view
        # mutation does can reach the developer's real files.
        self._tmp = tempfile.TemporaryDirectory(prefix="nhsd-p4-view-")
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        self.root = self.home / "box"
        self.root.mkdir()
        make_tree(self.root)
        self.settings = FilesSettings(
            root=str(self.root), trash_dir=str(self.home / "trash"), page_rows=100, scan_batch=2
        )
        self.service = FileService(self.settings)
        self.view: FilesView | None = None
        self._session = None
        self.addAsyncCleanup(self._close_session)

    async def open_view(
        self, path: Path = None, wait: bool = True, desktop: object = None, **changes
    ) -> FilesView:
        """Mount a view. `wait=False` returns while the first scan is still running.

        One app at a time: a test that opens a second window closes the first, or the abandoned app
        would keep its timers and workers running next to the one under test.
        """
        await self._close_session()
        for key, value in changes.items():
            setattr(self.settings, key, value)
        view = FilesView(self.service, path or self.root, desktop=desktop)
        app = FileManagerApp(view)
        self._session = app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        self.app = app
        self.view = view
        if wait:
            await wait_until(lambda: view.loads > 0, self.pilot)
        return view

    async def _close_session(self) -> None:
        session, self._session = self._session, None
        if session is None:
            return
        try:
            await session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - cleanup of a torn-down app is best effort
            pass

    # -- small helpers ---------------------------------------------------------------

    def names(self) -> list[str]:
        """The names currently in the table, in row order."""
        table = self.view.query_one(DataTable)
        return [str(table.get_row_at(row)[0]) for row in range(table.row_count)]

    def plain_rows(self) -> list[str]:
        return [name.split()[0] for name in self.names()]

    def status(self) -> str:
        return str(self.view.query_one("#files-status", Static).content or "")

    def table(self) -> DataTable:
        return self.view.query_one(DataTable)

    async def select(self, name: str) -> FileEntry:
        """Put the cursor on a row, the way the keyboard does it.

        Actions read the live cursor (`view.current()`), so a test that wants an entry acted
        upon has to move the cursor rather than assign an attribute — otherwise the test would
        be steering the cache instead of the thing the user sees.

        The move is re-applied inside a bounded wait, the §11 P6 counting-not-hoping pattern
        applied to the cursor: the mkdir/watcher round-trip can land a `FileMonitor` refresh
        *between* `move_cursor` and the highlight's delivery, and `DataTable._clear` resets
        the cursor to row 0 — measured full-suite (load-widened) the one-shot move then
        reported the first entry. The page slice is re-read each hop, so a mid-wait repaint
        that *adds* the wanted row is followed, not raced; the assert stays the real gate.
        """
        table = self.view.query_one(DataTable)
        entry = None
        for _ in range(60):
            names = [e.name for e in self.view.page_slice()]
            if name in names:
                table.move_cursor(row=names.index(name))
            await self.pilot.pause(0.02)
            entry = self.view.current()
            if entry is not None and entry.name == name:
                break
        self.assertIsNotNone(entry, f"{name}: the table never held a cursor at all")
        self.assertEqual(entry.name, name, f"cursor landed on {entry.name!r}")
        return entry

    async def clear_selection(self) -> None:
        """Empty the table, so `current()` has nothing to point at."""
        self.view.listing = DirectoryListing(path=str(self.view.path))
        self.view.selected = None
        self.view._paint()
        await self.pilot.pause()
        self.assertIsNone(self.view.current())


class PurePresentationTest(unittest.TestCase):
    """The functions that turn data into the text on screen, tested without a widget."""

    def entry(self, name: str, kind=EntryKind.FILE, size=None, modified=None) -> FileEntry:
        return FileEntry(name=name, display=name, kind=kind, size=size, modified=modified)

    def test_the_page_line_stays_quiet_when_there_is_only_one_page(self):
        self.assertEqual(page_line(4, 100, 0), "[dim]4 shown[/dim]")
        self.assertIn("page 2/3", page_line(21, 10, 1))

    def test_the_sort_line_shows_the_direction(self):
        self.assertIn("sort name↑", sort_line("name", False))
        self.assertIn("sort size↓", sort_line("size", True))

    def test_the_scan_line_reports_both_counts(self):
        text = scan_line(ScanBatch(entries=(), seen=1234, kept=56))
        self.assertIn("1,234", text)
        self.assertIn("56", text)

    def test_the_status_counts_directories_and_files_separately(self):
        service = FileService(FilesSettings(root="/"))
        listing = DirectoryListing(
            path="/", entries=(self.entry("d", EntryKind.DIRECTORY), self.entry("f")), seen=2
        )
        self.assertIn("1 dir, 1 file", summarize(listing, service))

    def test_the_status_says_capped_rather_than_claiming_completeness(self):
        service = FileService(FilesSettings(root="/"))
        listing = DirectoryListing(path="/", entries=(self.entry("f"),), seen=900, truncated=True)
        text = summarize(listing, service)
        self.assertIn("capped", text)
        self.assertIn("1 of 900", text)

    def test_an_unsanitised_name_cannot_inject_markup_into_a_row(self):
        cells = format_row("[red]fake[/red]", EntryKind.FILE, 1, None)
        self.assertIn("\\[red]", cells[0], "the brackets are escaped before the table sees them (§9)")

    def test_the_sort_cycle_covers_every_field(self):
        self.assertEqual({key for key, _ in SORT_CYCLE}, {"name", "size", "modified", "type"})

    def big_listing(self, kept: int = 2000, seen: int = 100_000) -> DirectoryListing:
        """A listing that is *truncated* in the way a 100k directory is: `kept` entries, `seen` total."""
        return DirectoryListing(
            path="/some/where",
            entries=tuple(self.entry(f"e{i}", EntryKind.DIRECTORY) for i in range(kept)),
            seen=seen,
            truncated=True,
        )

    def test_the_compact_status_keeps_the_sort_and_page_markers(self):
        """Measured on a real pty: at the default 48-column window the long status line is clipped and
        what disappears is the tail — the two things a keyboard user needs to see after pressing a key."""
        from nhsd.apps.files.view import STATUS_COMPACT_BELOW, compact_status

        service = FileService(FilesSettings(root="/"))
        text = compact_status(
            self.big_listing(), service, sort_key="size", sort_reverse=True, page=3, page_rows=20,
            shown_total=2000, width=STATUS_COMPACT_BELOW - 1,
        )
        plain = _strip_markup(text)
        self.assertIn("s↓4/100", plain, f"the sort and page marker must survive: {plain!r}")
        self.assertIn("2,000/100,000 capped", plain, f"the cap must survive: {plain!r}")
        self.assertLessEqual(len(plain), STATUS_COMPACT_BELOW - 1, f"the line overflows: {plain!r}")

    def test_the_compact_status_fits_the_default_window(self):
        """Measured on a real pty: path + cap + marker have to fit 44 columns or one of them vanishes."""
        from nhsd.apps.files.view import compact_status

        service = FileService(FilesSettings(root="/"))
        plain = _strip_markup(
            compact_status(
                self.big_listing(), service, sort_key="name", sort_reverse=False, page=0,
                page_rows=20, shown_total=2000, width=44,
            )
        )
        self.assertIn("n↑1/100", plain, f"the marker was pushed off a 48-column window: {plain!r}")
        self.assertIn("capped", plain)
        self.assertLessEqual(len(plain), 44, f"the fitted line still overflows: {plain!r}")

    def test_the_compact_status_drops_the_lowest_priority_segment_first(self):
        """Segment order is priority, and dropping is whole-segment: mid-word clipping is the failure.

        At 34 columns there is room for the path and the cap notice but not for the sort/page marker,
        so the marker is what disappears — the cap is the fact that would mislead if it were missing.
        """
        from nhsd.apps.files.view import compact_status

        service = FileService(FilesSettings(root="/"))
        narrow = compact_status(
            self.big_listing(), service, sort_key="size", sort_reverse=False, page=0, page_rows=20,
            shown_total=2000, width=34,
        )
        plain = _strip_markup(narrow)
        self.assertIn("capped", plain, f"the cap outranks the page marker: {plain!r}")
        self.assertNotIn("s↓", plain, f"the sort marker is the droppable one: {plain!r}")
        self.assertLessEqual(len(plain), 34, f"the dropped segment still took room: {plain!r}")

    def test_a_window_narrow_enough_for_nothing_still_names_the_directory(self):
        from nhsd.apps.files.view import compact_status

        service = FileService(FilesSettings(root="/"))
        plain = _strip_markup(
            compact_status(
                self.big_listing(), service, sort_key="size", sort_reverse=False, page=0,
                page_rows=20, shown_total=2000, width=10,
            )
        )
        self.assertEqual(plain, "/some/where", "every segment dropped, the path never is (§9)")

    def test_the_compact_status_always_shows_the_path(self):
        """A window with room for nothing else still has to say where the user is (§9 correctness)."""
        from nhsd.apps.files.view import compact_status

        service = FileService(FilesSettings(root="/"))
        listing = DirectoryListing(path="/a/path/that/is/absurdly/long", entries=(), seen=0)
        plain = _strip_markup(
            compact_status(
                listing, service, sort_key="name", sort_reverse=False, page=0, page_rows=20,
                shown_total=0, width=12,
            )
        )
        self.assertIn("absurdly/long", plain[-14:], f"the path was dropped: {plain!r}")

    def test_the_compact_status_reports_an_error_next_to_the_path(self):
        from nhsd.apps.files.view import compact_status

        service = FileService(FilesSettings(root="/"))
        listing = DirectoryListing(path="/gone", error="/gone: No such file or directory")
        text = compact_status(
            listing, service, sort_key="name", sort_reverse=False, page=0, page_rows=20, shown_total=0
        )
        self.assertIn("No such file", text)


    def test_a_filter_replaces_the_type_counts_with_a_match_count(self):
        """"0 dir, 2 file" is a lie while a filter is on: it describes the directory, not the screen."""
        from nhsd.apps.files.view import compact_status

        service = FileService(FilesSettings(root="/"))
        listing = DirectoryListing(
            path="/box", entries=(self.entry("alpha"), self.entry("beta")), seen=2
        )
        plain = _strip_markup(
            compact_status(
                listing, service, sort_key="name", sort_reverse=False, page=0, page_rows=20,
                shown_total=1, width=44, filter_text="alph",
            )
        )
        self.assertIn("1 of 2 match", plain, plain)
        self.assertNotIn("2 file", plain, f"the stale count is still there: {plain!r}")


class TableBoundsTest(ViewFixture):
    """§11 P4: the table is bounded and paged, and the cap is visible rather than implied."""

    def make_files(self, count: int, directory: Path = None) -> Path:
        target = directory or self.root
        target.mkdir(parents=True, exist_ok=True)
        for index in range(count):
            (target / f"f{index:03d}").write_text("x", encoding="utf-8")
        return target

    async def test_rows_on_screen_are_bounded_by_the_page_not_by_the_directory(self):
        crowd = self.make_files(240, self.root / "crowd")
        await self.open_view(path=crowd, page_rows=10)
        self.assertGreaterEqual(len(self.view.visible_entries()), 240)
        self.assertEqual(self.table().row_count, 10, "the table holds one page, not the listing")

    async def test_the_table_never_grew_past_the_page_while_scanning(self):
        """Sampled during the walk, not after it: a bounded end state is not a bounded process."""
        crowd = self.make_files(60, self.root / "crowd")
        view = await self.open_view(path=crowd, page_rows=5, wait=False)
        samples = [view.query_one(DataTable).row_count]
        while view.has_class("busy") or view.loads == 0:
            samples.append(view.query_one(DataTable).row_count)
            await self.pilot.pause(0.005)
            if len(samples) > 5000:  # a runaway loop must fail, not hang the suite
                break
        self.assertGreater(len(samples), 2, "no mid-scan samples were taken, so this proves nothing")
        self.assertLessEqual(max(samples), 5, f"a page of 5 held {max(samples)} rows mid-scan")

    async def test_paging_moves_through_the_listing_by_the_page(self):
        crowd = self.make_files(25, self.root / "crowd")
        await self.open_view(path=crowd, page_rows=10)
        self.assertEqual(self.view.page, 0)
        self.assertIn("page 1/3", self.status())
        await self.pilot.press("full_stop")
        self.assertEqual(self.view.page, 1)
        self.assertEqual(self.plain_rows()[0], "f010")
        await self.pilot.press("full_stop")
        await self.pilot.press("full_stop", "full_stop")  # must clamp, not run off the end
        self.assertEqual(self.view.page, 2)
        self.assertEqual(self.plain_rows()[0], "f020")
        await self.pilot.press("comma")
        self.assertEqual(self.view.page, 1)

    async def test_the_cap_is_reported_as_a_cut_not_a_silent_truncation(self):
        self.make_files(40)
        await self.open_view(max_entries=8, page_rows=100)
        listing = self.view.listing
        self.assertEqual(len(listing.entries), 8)
        self.assertEqual(listing.seen, 44, "the count kept going past the cap so the total is truthful")
        self.assertIn("capped", self.status())
        self.assertLessEqual(self.table().row_count, 8)

    async def test_an_empty_directory_and_a_missing_one_are_both_renderable(self):
        empty = self.root / "empty"
        empty.mkdir()
        await self.open_view(path=empty)
        self.assertIn("empty", self.status())
        await self.open_view(path=self.root / "not-here")
        self.assertIn("No such file", self.status())
        self.assertEqual(self.table().row_count, 0)


class KeyboardActionTest(ViewFixture):
    """§7: sorting, refresh and filtering are keyboard operations; the mouse is optional."""

    async def test_a_mixed_directory_lists_files_dirs_and_locked_entries_selectably(self):
        """§11 P23 item A: the browser shows ordinary files, not only directories.

        The sweep's carried-forward complaint was "directories displayed, files not exposed
        for opening" — no earlier phase had written the defect down, so this test pins the
        whole surface in one named gate: files paint beside directories in the table, the
        live cursor resolves a FILE entry (what the actions read), hidden files wait for `t`,
        and a file the user cannot read still lists and still selects — its unreadability is
        the reader's honest error, never a row that vanishes.
        """
        from nhsd.services.files import EntryKind

        (self.root / "locked.txt").write_text("secret", encoding="utf-8")
        (self.root / "locked.txt").chmod(0)
        self.addCleanup((self.root / "locked.txt").chmod, 0o644)
        await self.open_view()
        names = self.plain_rows()
        for wanted in ("adir", "bdir", "small.txt", "big.txt", "locked.txt"):
            self.assertIn(wanted, names, f"{wanted} must paint in the mixed listing")
        self.assertNotIn(".hidden", names, "hidden files wait for `t`")
        await self.pilot.press("t")
        self.assertIn(".hidden", self.plain_rows(), "`t` reveals them")

        entry = await self.select("small.txt")
        self.assertIs(entry.kind, EntryKind.FILE, "the cursor resolves an ordinary file row")
        entry = await self.select("locked.txt")
        self.assertIs(entry.kind, EntryKind.FILE, "an unreadable file still lists and selects")
        self.assertIsNotNone(entry.size)

    async def test_a_mixed_directory_shows_and_selects_files_not_only_directories(self):
        """§11 P23 item A: the table is the whole directory — files ride beside folders.

        The carried-forward complaint said the browser "displayed directories but did not
        correctly expose files for opening". This test pins the full surface in one named
        gate: an ordinary file paints, the hidden entry waits for `t` and then paints, the
        unreadable entry paints with its error note (never silently absent), the live cursor
        resolves file rows (every row action reads `current()`, so this is the whole
        selectability claim), and the status counts agree with what the table shows.
        """
        locked = self.root / "locked.txt"
        locked.write_text("secret\n", encoding="utf-8")
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o644)
        await self.open_view()

        names = self.plain_rows()
        for wanted in ("adir", "bdir", "small.txt", "big.txt", "locked.txt"):
            self.assertIn(wanted, names, f"{wanted} must paint in the mixed listing")
        self.assertNotIn(".hidden", names, "hidden entries stay out until `t` (§11 P4)")
        await self.pilot.press("t")
        self.assertIn(".hidden", self.plain_rows(), "`t` reveals the hidden file")
        await self.pilot.press("t")
        self.assertNotIn(".hidden", self.plain_rows(), "and `t` hides it again")

        entry = await self.select("small.txt")
        self.assertIs(entry.kind, EntryKind.FILE, "the cursor resolves an ordinary file row")
        entry = await self.select("locked.txt")
        self.assertIs(entry.kind, EntryKind.FILE, "an unreadable file still lists and selects")
        self.assertIsNone(entry.error,
                          "stat needs the directory's permission, not the file's — the row is real; "
                          "the unreadability is the reader's honest error (test_files), never a row "
                          "that vanishes")

        status = self.status()
        self.assertIn("2 dir, 3 file", status,
                      f"the status counts ordinary files beside directories: {status!r}")

    async def test_s_cycles_the_sort_field_and_direction(self):
        await self.open_view()
        self.assertEqual(self.plain_rows(), FIXTURE_ORDER)
        await self.pilot.press("s")
        self.assertEqual((self.view.sort_key, self.view.sort_reverse), SORT_CYCLE[1])
        self.assertEqual(
            self.plain_rows(), ["bdir", "adir", "small.txt", "big.txt"],
            "reversed within each group, directories still ahead (§11 P4 sorting)",
        )
        for _ in range(len(SORT_CYCLE) - 1):
            await self.pilot.press("s")
        self.assertEqual((self.view.sort_key, self.view.sort_reverse), SORT_CYCLE[0], "`s` comes back round")

    async def test_sorting_by_size_puts_the_biggest_file_first(self):
        await self.open_view()
        for _ in range(2):  # name↑ → name↓ → size↓
            await self.pilot.press("s")
        self.assertEqual(self.view.sort_key, "size")
        self.assertEqual(self.plain_rows()[2], "big.txt", f"size↓ should lead the files, got {self.plain_rows()}")

    async def test_r_refreshes_and_picks_up_a_file_created_behind_our_back(self):
        await self.open_view()
        before = self.view.loads
        (self.root / "appeared.txt").write_text("x", encoding="utf-8")
        await self.pilot.press("r")
        await wait_until(lambda: self.view.loads > before, self.pilot)
        self.assertIn("appeared.txt", self.plain_rows())

    async def test_f_opens_the_filter_box_and_typing_narrows_the_listing(self):
        await self.open_view()
        await self.pilot.press("f")
        self.assertTrue(self.view.has_class("filtering"))
        # Same deferred-focus rule as the prompt tests: type only once the box actually has the keys.
        await wait_until(lambda: isinstance(self.app.focused, Input), self.pilot)
        self.assertIsInstance(self.app.focused, Input)
        await self.pilot.press(*"small")
        self.assertEqual(self.plain_rows(), ["small.txt"])
        self.assertIn("filter", self.status())
        self.assertEqual(self.view.page, 0, "a filter change must not strand the page index")
        self.assertEqual(self.view.loads, 1, "a filter is applied in memory, not by re-reading the disk")

    async def test_typing_in_the_filter_box_does_not_quit_the_desktop_or_move_focus(self):
        await self.open_view()
        await self.pilot.press("f")
        # `q` is a priority binding on the app; a focused Input consumes it (§0 P2 addendum).
        await self.pilot.press(*"qual")
        self.assertTrue(self.app.is_running)
        self.assertEqual(self.app.focused.id, "files-filter")

    async def test_escape_clears_the_filter_and_gives_the_table_back_focus(self):
        await self.open_view()
        await self.pilot.press("f")
        await self.pilot.press(*"small")
        await wait_until(lambda: len(self.view.visible_entries()) == 1, self.pilot)
        await self.pilot.press("escape")
        self.assertFalse(self.view.has_class("filtering"))
        self.assertEqual(self.view.filter_text, "")
        self.assertIsInstance(self.app.focused, DataTable)
        self.assertGreater(len(self.view.visible_entries()), 1)

    async def test_a_filter_that_matches_nothing_shows_no_rows_and_says_so(self):
        await self.open_view()
        await self.pilot.press("f")
        await self.pilot.press(*"zzzznomatch")
        await self.pilot.pause()
        self.assertEqual(self.table().row_count, 0)
        self.assertIn("0 shown", self.status())

    async def test_t_reveals_hidden_entries_and_hides_them_again(self):
        await self.open_view()
        self.assertNotIn(".hidden", self.plain_rows())
        await self.pilot.press("t")
        await wait_until(lambda: ".hidden" in self.plain_rows(), self.pilot)
        self.assertTrue(self.view.show_hidden)
        await self.pilot.press("t")
        await wait_until(lambda: ".hidden" not in self.plain_rows(), self.pilot)

    async def test_enter_walks_into_a_directory_and_backspace_comes_out(self):
        await self.open_view()
        await self.select("adir")
        await self.pilot.press("enter")
        await wait_until(lambda: self.view.path == self.root / "adir", self.pilot)
        await wait_until(lambda: self.plain_rows() == ["sub", "inner.txt"], self.pilot)
        await self.pilot.press("backspace")
        await wait_until(lambda: self.view.path == self.root, self.pilot)
        self.assertEqual(self.plain_rows(), FIXTURE_ORDER)

    async def test_h_hides_the_tree_and_shows_it_again(self):
        await self.open_view()
        self.assertFalse(self.view.has_class("collapsed"))
        self.assertTrue(self.view.query_one(PathTree).display)
        await self.pilot.press("h")
        self.assertTrue(self.view.has_class("collapsed"))
        await self.pilot.press("h")
        self.assertFalse(self.view.has_class("collapsed"))

    async def test_question_mark_reveals_the_files_keys_in_the_window(self):
        await self.open_view()
        self.assertFalse(self.view.has_class("helping"))
        await self.pilot.press("question_mark")
        self.assertTrue(self.view.has_class("helping"))
        self.assertIn("trash", str(self.view.query_one("#files-help", Static).content))

    async def test_actions_with_nothing_selected_report_instead_of_crashing(self):
        await self.open_view()
        await self.clear_selection()
        for action in ("d", "m", "p"):
            await self.pilot.press(action)
        await self.pilot.pause()
        self.assertTrue(self.app.is_running)
        self.assertEqual(self.view.results, [])

    async def test_p_peek_at_a_file_shows_its_bounded_contents(self):
        await self.open_view()
        await self.select("big.txt")
        await self.pilot.press("p")
        await wait_until(lambda: self.view.peek is not None, self.pilot)
        self.assertIn("xxxx", str(self.view.query_one("#files-detail", Static).content))
        self.assertTrue(self.view.has_class("peeking"))
        await self.pilot.press("p")
        self.assertFalse(self.view.has_class("peeking"))

    async def test_peek_at_a_directory_reports_the_error_rather_than_hanging(self):
        await self.open_view()
        await self.select("adir")
        await self.pilot.press("p")
        await wait_until(lambda: self.view.peek is not None, self.pilot)
        self.assertTrue(self.view.peek.error)
        self.assertIn("directory", self.view.peek.error)

    async def test_enter_on_a_symlink_follows_it_when_it_leads_nowhere_bad(self):
        outside = self.home / "target-dir"
        outside.mkdir()
        (outside / "found.txt").write_text("x", encoding="utf-8")
        (self.root / "there").symlink_to(outside)
        await self.open_view()
        await self.select("there")
        await self.pilot.press("enter")
        await wait_until(lambda: self.view.path == paths.resolve(outside), self.pilot)
        self.assertIn("found.txt", self.plain_rows())


    async def test_typed_letters_paint_in_the_height_1_filter_box(self):
        """SEARCHBOX-1: the height-1 filter Input carries `-textual-compact` so its content paints.

        Pre-fix the `tall` border swallowed the only row: `value` held the keystrokes but the
        painted rows were border glyphs only (§0 P7)."""
        from textual.geometry import Region

        await self.open_view()
        await self.pilot.press("f")
        await wait_until(lambda: isinstance(self.app.focused, Input), self.pilot)
        box = self.view.query_one("#files-filter", Input)
        self.assertEqual(self.app.focused, box)
        await self.pilot.press("p", "i")
        await self.pilot.pause()
        self.assertEqual(box.value, "pi")
        self.assertGreaterEqual(box.content_region.height, 1)
        lines = box.render_lines(Region(0, 0, box.region.width, box.region.height))
        painted = "".join(seg.text for strip in lines for seg in strip)
        self.assertIn("pi", painted)


class TreeNavigationTest(ViewFixture):
    """§11 P4: the tree populates children on expand, by hand, and reads nothing else."""

    def spy_on_reads(self) -> list[str]:
        reads: list[str] = []
        real = self.service.list_directory

        def spy(target, *args, **kwargs):
            reads.append(str(target))
            return real(target, *args, **kwargs)

        patcher = mock.patch.object(self.service, "list_directory", side_effect=spy)
        patcher.start()
        self.addCleanup(patcher.stop)
        return reads

    def child_nodes(self, node: TreeNode) -> list[str]:
        return [str(child.label.plain) for child in node.children]

    async def test_the_root_is_loaded_on_mount_and_nothing_else(self):
        reads = self.spy_on_reads()
        await self.open_view()
        tree = self.view.query_one(PathTree)
        await wait_until(lambda: tree.loads > 0, self.pilot)
        self.assertEqual(self.child_nodes(tree.root), ["adir", "bdir"])
        self.assertEqual(reads.count(str(self.root / "bdir")), 0, "an unopened node was read anyway")
        self.assertEqual(reads.count(str(self.root / "adir")), 0)

    async def test_expanding_a_node_reads_only_that_node(self):
        reads = self.spy_on_reads()
        await self.open_view()
        tree = self.view.query_one(PathTree)
        await wait_until(lambda: tree.loads > 0, self.pilot)
        target = tree.root.children[0]
        self.assertEqual(str(target.label.plain), "adir")
        reads.clear()
        target.expand()
        await wait_until(lambda: tree.loads > 1, self.pilot)
        self.assertEqual(reads, [str(self.root / "adir")], f"expansion read {reads}")
        # The tree is directories only; the file beside it is the table's business (§11 P4).
        self.assertEqual(self.child_nodes(target), ["sub"])

    async def test_collapsing_and_reopening_reuses_what_is_already_there(self):
        reads = self.spy_on_reads()
        await self.open_view()
        tree = self.view.query_one(PathTree)
        await wait_until(lambda: tree.loads > 0, self.pilot)
        node = tree.root.children[0]
        node.toggle()  # expand: one read
        await wait_until(lambda: tree.loads > 1, self.pilot)
        node.toggle()  # collapse
        await self.pilot.pause()
        node.toggle()  # expand again: no read, the children are still there
        await self.pilot.pause()
        self.assertEqual(reads.count(str(self.root / "adir")), 1, "a reopened node was re-read")

    async def test_a_directory_with_no_subdirectories_says_so(self):
        (self.root / "bdir" / "leaf").mkdir()
        await self.open_view()
        tree = self.view.query_one(PathTree)
        await wait_until(lambda: tree.loads > 0, self.pilot)
        node = [child for child in tree.root.children if child.label.plain == "bdir"][0]
        node.expand()
        await wait_until(lambda: self.child_nodes(node) == ["leaf"], self.pilot)
        leaf = node.children[0]
        leaf.expand()
        await wait_until(lambda: self.child_nodes(leaf) == [EMPTY_LABEL], self.pilot)

    async def test_navigating_re_trees_and_invalidates_in_flight_reads(self):
        """A tree read that lands after the user has moved on must not write to the DOM (§8)."""
        await self.open_view()
        tree = self.view.query_one(PathTree)
        await wait_until(lambda: tree.loads > 0, self.pilot)
        before = tree.generation
        self.view.navigate(self.root / "adir")
        await wait_until(lambda: self.view.path == self.root / "adir", self.pilot)
        self.assertGreater(tree.generation, before, "navigation must invalidate the old generation")
        await wait_until(lambda: tree.loads > 1, self.pilot)
        self.assertEqual(str(tree.root.data), str(self.root / "adir"))

    async def test_tree_labels_are_literal_text_never_markup(self):
        """§9: `Tree.process_label` runs a str through `Text.from_markup`, which would eat a bracket."""
        (self.root / "[b]bold").mkdir()
        await self.open_view()
        tree = self.view.query_one(PathTree)
        await wait_until(lambda: tree.loads > 0, self.pilot)
        self.assertIn("[b]bold", self.child_nodes(tree.root), "the name on screen is the name on disk")
        node = [child for child in tree.root.children if child.label.plain == "[b]bold"][0]
        self.assertTrue(node.allow_expand)

    async def test_selecting_a_tree_node_navigates_the_table(self):
        await self.open_view()
        tree = self.view.query_one(PathTree)
        await wait_until(lambda: tree.loads > 0, self.pilot)
        node = [child for child in tree.root.children if child.label.plain == "bdir"][0]
        tree.move_cursor(node)
        tree.select_node(node)
        await wait_until(lambda: self.view.path == self.root / "bdir", self.pilot)

    async def test_files_are_not_offered_as_tree_nodes(self):
        await self.open_view()
        tree = self.view.query_one(PathTree)
        await wait_until(lambda: tree.loads > 0, self.pilot)
        self.assertNotIn("big.txt", self.child_nodes(tree.root))


class WatcherTest(ViewFixture):
    """§8: `FileMonitor` on the current directory only, one refresh per change."""

    def bump(self, directory: Path) -> None:
        """Move the directory's mtime forward explicitly.

        Creating a file would usually do it as well, but tmpfs updates a directory mtime at coarse
        granularity, so a test that relied on that would be asserting on the clock instead of the
        watcher. `os.utime` is the deterministic version of the same event.
        """
        now = os.stat(directory).st_mtime_ns
        os.utime(directory, ns=(now, now + 5_000_000_000))

    async def test_a_change_in_the_watched_directory_refreshes_it(self):
        await self.open_view()
        before = self.view.loads
        (self.root / "one-more.txt").write_text("x", encoding="utf-8")
        self.bump(self.root)
        self.view._watch.poll()
        self.assertEqual(self.view.watch_changes, 1)
        await wait_until(lambda: self.view.loads > before, self.pilot)
        self.assertIn("one-more.txt", self.plain_rows())

    async def test_the_watcher_holds_exactly_one_path(self):
        await self.open_view()
        self.assertEqual(self.view._watch.watched, (self.root,))
        self.view.navigate(self.root / "adir")
        await wait_until(lambda: self.view.path == self.root / "adir", self.pilot)
        self.assertEqual(self.view._watch.watched, (self.root / "adir",), "watching accumulated paths")

    async def test_a_change_we_made_ourselves_does_not_trigger_a_second_scan(self):
        await self.open_view()
        (self.root / "ours.txt").write_text("x", encoding="utf-8")
        self.bump(self.root)  # the mtime step our own rename caused
        self.view._rebase_watch()  # ...which the view reports as accepted, not as somebody else's
        self.view._watch.poll()
        self.assertEqual(self.view.watch_changes, 0)

    async def test_closing_the_window_stops_the_polling_timer(self):
        await self.open_view()
        self.assertTrue(self.view._watch.running)
        view = self.view
        self.view = None
        await view.remove()
        await self.pilot.pause()
        self.assertFalse(view._watch.running)

    async def test_a_change_while_a_scan_is_running_is_honoured_once(self):
        crowd = self.root / "crowd"
        crowd.mkdir()
        for index in range(40):
            (crowd / f"c{index}").write_text("x", encoding="utf-8")
        view = await self.open_view(path=crowd, scan_batch=1, wait=False)
        self.bump(crowd)
        view._watch.poll()
        view._watch.poll()
        view._watch.poll()
        first = view.watch_changes
        await wait_until(lambda: view.loads > 0 and not view.has_class("busy"), self.pilot)
        self.assertLessEqual(view.watch_changes - first, 2, "a coalesced refresh never happened")


class TrashActionTest(ViewFixture):
    """§9 through the UI: refuse, then confirm with the path named, then rename into the trash."""

    def trash_folders(self) -> list[Path]:
        trash = Path(self.settings.trash_dir)
        if not trash.is_dir():
            return []
        return [folder for folder in trash.iterdir() if (folder / "info.json").is_file()]

    async def test_d_asks_and_the_question_names_the_full_path(self):
        await self.open_view()
        await self.select("small.txt")
        await self.pilot.press("d")
        await wait_until(lambda: isinstance(self.app.screen, ConfirmScreen), self.pilot)
        text = " ".join(str(static.content) for static in self.app.screen.query(Static))
        self.assertIn("small.txt", text, "a confirm that does not name the file is not a confirm (§9)")
        self.assertIn(str(self.root), text, "and it names the whole path, not just the last component")

    async def test_answering_no_deletes_nothing(self):
        await self.open_view()
        await self.select("small.txt")
        await self.pilot.press("d")
        await wait_until(lambda: isinstance(self.app.screen, ConfirmScreen), self.pilot)
        await self.pilot.press("n")
        await wait_until(lambda: isinstance(self.app.screen, Screen), self.pilot)
        self.assertTrue((self.root / "small.txt").is_file())
        self.assertEqual(self.view.results, [])
        self.assertEqual(self.trash_folders(), [])

    async def test_answering_yes_moves_the_file_to_the_trash_and_updates_the_table(self):
        await self.open_view()
        before = self.view.loads
        await self.select("small.txt")
        await self.pilot.press("d")
        await wait_until(lambda: isinstance(self.app.screen, ConfirmScreen), self.pilot)
        await self.pilot.press("y")
        await wait_until(lambda: self.view.loads > before, self.pilot)
        self.assertFalse((self.root / "small.txt").exists())
        self.assertNotIn("small.txt", self.plain_rows())
        folders = self.trash_folders()
        self.assertEqual(len(folders), 1)
        manifest = (folders[0] / "info.json").read_text(encoding="utf-8")
        self.assertIn("small.txt", manifest)
        self.assertIn(str(self.root), manifest, "the manifest remembers where it came from")
        self.assertTrue((folders[0] / "small.txt").is_file())

    async def test_a_whole_directory_moves_in_one_step_and_its_contents_come_with_it(self):
        await self.open_view()
        await self.select("adir")
        await self.pilot.press("d")
        await wait_until(lambda: isinstance(self.app.screen, ConfirmScreen), self.pilot)
        await self.pilot.press("y")
        await wait_until(lambda: not (self.root / "adir").exists(), self.pilot)
        folder = self.trash_folders()[0]
        self.assertTrue((folder / "adir" / "inner.txt").is_file(), "the tree moved, it was not walked")

    async def test_the_configured_root_directory_is_refused_without_a_dialog(self):
        """§11 P4 gate: deleting protects the configured/root boundary — and does not even ask."""
        parent = self.home / "parent"
        parent.mkdir()
        (parent / "the-boundary").mkdir()
        service = FileService(
            FilesSettings(root=str(parent / "the-boundary"), trash_dir=str(self.home / "trash"))
        )
        view = FilesView(service, parent)
        app = FileManagerApp(view)
        async with app.run_test(size=self.size) as pilot:
            await wait_until(lambda: view.loads > 0, pilot)
            index = [entry.name for entry in view.page_slice()].index("the-boundary")
            view.query_one(DataTable).move_cursor(row=index)
            await pilot.pause()
            await pilot.press("d")
            await pilot.pause(0.3)
            self.assertNotIsInstance(app.screen, ConfirmScreen, "a refusal is not a confirmation")
            self.assertTrue((parent / "the-boundary").is_dir(), "the boundary is not a deletion target (§9)")

    async def test_a_file_outside_the_boundary_is_refused_without_a_dialog(self):
        outside = self.home / "watchme.txt"
        outside.write_text("x", encoding="utf-8")
        await self.open_view(path=self.home)  # reads are allowed anywhere; changes are not
        await self.select("watchme.txt")
        await self.pilot.press("d")
        await self.pilot.pause(0.3)
        self.assertNotIsInstance(self.app.screen, ConfirmScreen)
        self.assertTrue(outside.is_file())
        self.assertEqual(self.view.results, [])

    async def test_a_symlink_out_of_the_boundary_cannot_delete_its_target(self):
        outside = self.home / "precious.txt"
        outside.write_text("do not touch", encoding="utf-8")
        (self.root / "link-out").symlink_to(outside)
        await self.open_view()
        await self.select("link-out")
        await self.pilot.press("d")
        await self.pilot.pause(0.3)
        self.assertNotIsInstance(self.app.screen, ConfirmScreen)
        self.assertTrue(outside.is_file(), "the target is what a naive delete would have taken")

    async def test_n_creates_a_folder_and_m_renames_it_inside_the_boundary(self):
        await self.open_view()
        await self.pilot.press("n")
        await wait_until(lambda: isinstance(self.app.screen, PromptScreen), self.pilot)
        # `Widget.focus()` is deferred by one loop turn in 8.2.8 (§0 P3/P4 addendum): typing into a
        # prompt that has only just been pushed drops the first characters under load. Wait for the
        # focus instead of assuming it.
        await wait_until(lambda: isinstance(self.app.focused, Input), self.pilot)
        await self.pilot.press(*"made-by-p4")
        await self.pilot.press("enter")
        await wait_until(lambda: (self.root / "made-by-p4").is_dir(), self.pilot)
        await self.select("made-by-p4")
        await self.pilot.press("m")
        await wait_until(lambda: isinstance(self.app.screen, PromptScreen), self.pilot)
        await wait_until(lambda: isinstance(self.app.focused, Input), self.pilot)
        await self.pilot.press(*"renamed-dir")
        await self.pilot.press("enter")
        await wait_until(lambda: (self.root / "renamed-dir").is_dir(), self.pilot)
        self.assertFalse((self.root / "made-by-p4").exists())

    async def test_a_new_folder_outside_the_boundary_is_refused(self):
        service = FileService(FilesSettings(root=str(self.root), trash_dir=str(self.home / "trash")))
        result = service.create_directory(self.home, "not-allowed")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, paths.OUTSIDE)
        self.assertFalse((self.home / "not-allowed").exists())

    async def test_a_rename_that_would_escape_the_boundary_is_refused(self):
        await self.open_view()
        result = self.service.rename_entry(self.root / "big.txt", "../gone")
        self.assertFalse(result.ok)
        self.assertTrue((self.root / "big.txt").is_file())


class WorkerDisciplineTest(ViewFixture):
    """§8: the walk is a worker, it reports failure without a traceback, and it is abandonable."""

    def make_files(self, count: int) -> Path:
        crowd = self.root / "crowd"
        crowd.mkdir(exist_ok=True)
        for index in range(count):
            (crowd / f"g{index:03d}").write_text("x", encoding="utf-8")
        return crowd

    async def test_progress_is_reported_while_a_directory_is_still_being_read(self):
        crowd = self.make_files(40)
        view = await self.open_view(path=crowd, scan_batch=1, wait=False)
        seen_busy = view.has_class("busy")
        texts = [str(view.query_one("#files-status", Static).content)]
        while view.loads == 0:
            texts.append(str(view.query_one("#files-status", Static).content))
            await self.pilot.pause(0.005)
        self.assertTrue(seen_busy, "the window never showed a scan in progress")
        self.assertGreaterEqual(view.progress_ticks, 4, "the walk reported no progress: not batched")
        self.assertTrue(any("listing" in text for text in texts), f"no progress text in {texts[:4]}")
        self.assertFalse(view.has_class("busy"), "the progress bar was left showing")

    async def test_a_scan_whose_window_closes_writes_nothing_to_the_dom(self):
        crowd = self.make_files(30)
        view = await self.open_view(path=crowd, page_rows=5, scan_batch=1, wait=False)
        loads_before = view.loads
        await view.remove()
        await self.pilot.pause(0.6)
        # Measured on 8.2.8: `on_unmount` fires while `Widget.is_mounted` still reports True, so the
        # view's own teardown flag is the assertion here — `is_mounted` would pass a broken view.
        self.assertTrue(view._torn_down)
        self.assertEqual(view.loads, loads_before, "a scan completed into an unmounted view")
        self.assertTrue(self.app.is_running)
        self.assertFalse(view._watch.running)
        self.assertEqual([w for w in self.app.workers if w.group == "files-scan" and w.is_running], [])

    async def test_a_service_failure_reaches_the_status_line_not_a_traceback(self):
        boom = OSError(13, "Permission denied")
        patcher = mock.patch("nhsd.services.files.os.scandir", side_effect=boom)
        patcher.start()
        self.addCleanup(patcher.stop)
        try:
            await self.open_view()
        except Exception as error:  # noqa: BLE001 - the point of the test is that this does not happen
            self.fail(f"a failed scan escaped as {type(error).__name__}: {error}")
        self.assertIn("Permission denied", self.status())
        self.assertTrue(self.app.is_running)

    async def test_two_refreshes_in_a_row_do_not_stack_scans(self):
        crowd = self.make_files(60)
        view = await self.open_view(path=crowd, scan_batch=1, wait=False)
        first = view._scan_id
        view.reload()
        view.reload()
        self.assertGreater(view._scan_id, first)
        await wait_until(lambda: view.loads > 0 and not view.has_class("busy"), self.pilot)
        running = [
            worker for worker in self.app.workers if worker.group == "files-scan" and worker.is_running
        ]
        self.assertEqual(running, [], f"the final scan did not finish: {running}")

    async def test_the_view_holds_no_open_directory_handle_after_a_scan(self):
        crowd = self.make_files(20)
        view = await self.open_view(path=crowd, scan_batch=1)
        self.assertTrue(view.is_mounted)
        # A scan that abandoned its `DirectoryScan` would leak one fd per refresh; §8 forbids that.
        before = len(os.listdir("/proc/self/fd"))
        for _ in range(6):
            view.reload()
            await self.pilot.pause(0.05)
        await wait_until(lambda: view.loads > 6, self.pilot)
        self.assertLessEqual(len(os.listdir("/proc/self/fd")), before + 2, "file descriptors grew per refresh")


class RegistryIntegrationTest(unittest.IsolatedAsyncioTestCase):
    """§11 P4 item 16: the app opens through the P3 registry and context with no other wiring."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nhsd-p4-desktop-")
        self.home = Path(self._tmp.name)
        self.root = self.home / "box"
        self.root.mkdir()
        make_tree(self.root)
        (self.root / "notes.md").write_text("# notes\nline two", encoding="utf-8")
        self.patcher = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.home),
                "XDG_CONFIG_HOME": str(self.home / ".config"),
                "XDG_STATE_HOME": str(self.home / ".local/state"),
                "XDG_CACHE_HOME": str(self.home / ".cache"),
                "XDG_DATA_HOME": str(self.home / ".local/share"),
            },
        )
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    async def test_the_registry_builds_the_file_manager_and_it_lists_the_boundary(self):
        config = default_config()
        config.shell.show_clock = False
        config.files.root = str(self.root)
        config.files.scan_batch = 2
        app = NhsdApp(config)
        async with app.run_test(size=self.size) as pilot:
            await pilot.pause()
            workspace = app.screen
            window = await workspace.context.open_app("files")
            # `open_app` answers with the `Window`; the app's own widget is the record's content (§4).
            view = workspace.window_manager.record_for(window).content
            self.assertIsInstance(view, FilesView)
            self.assertEqual(window.record.title, "Files")
            await wait_until(lambda: view.loads > 0, pilot)
            self.assertEqual(view.path, self.root, "the app starts inside its own mutation boundary")
            self.assertEqual(rows(view)[0], "adir")
            # The view holds the desktop's own service, so the boundary is config-driven (§6).
            self.assertIs(view._service, workspace.files)
            self.assertEqual(view._service.boundary, self.root)

    async def test_the_window_survives_being_closed_and_reopened(self):
        config = default_config()
        config.shell.show_clock = False
        config.files.root = str(self.root)
        config.files.scan_batch = 2
        app = NhsdApp(config)
        async with app.run_test(size=self.size) as pilot:
            await pilot.pause()
            workspace = app.screen
            first = await workspace.context.open_app("files")
            first_view = workspace.window_manager.record_for(first).content
            await wait_until(lambda: first_view.loads > 0, pilot)
            await pilot.press("ctrl+w")
            await wait_until(lambda: workspace.window_manager.count == 0, pilot)
            again = await workspace.context.open_app("files")
            second_view = workspace.window_manager.record_for(again).content
            await wait_until(lambda: second_view.loads > 0, pilot)
            self.assertIsNot(second_view, first_view)
            self.assertFalse(first_view._can_paint(), "the closed window could still paint")
            self.assertFalse(first_view._watch.running, "the closed window left a timer behind")

    async def test_a_refusal_reaches_the_notification_history_through_the_context(self):
        """The app reports through `DesktopContext`, so §9 refusals are in the bounded log (§5)."""
        config = default_config()
        config.shell.show_clock = False
        config.files.root = str(self.root)
        config.files.scan_batch = 2
        app = NhsdApp(config)
        async with app.run_test(size=self.size) as pilot:
            await pilot.pause()
            view = app.screen.window_manager.record_for(
                await app.screen.context.open_app("files")
            ).content
            await wait_until(lambda: view.loads > 0, pilot)
            outside = self.home / "not-in-boundary.txt"
            outside.write_text("x", encoding="utf-8")
            view.navigate(self.home)
            await wait_until(lambda: view.path == self.home, pilot)
            index = -1

            def find() -> bool:
                window = view.page_slice()
                names = [entry.name for entry in window]
                if "not-in-boundary.txt" not in names:
                    return False
                nonlocal index
                index = names.index("not-in-boundary.txt")
                return True

            # `navigate()` sets the path synchronously but the listing arrives with the scan, so the
            # wait is on the row being there — not on `view.path`, which would pass too early.
            await wait_until(find, pilot)
            view.query_one(DataTable).move_cursor(row=index)
            await pilot.pause()
            await pilot.press("d")
            await pilot.pause(0.3)
            history = app.screen.context.notify.history
            self.assertTrue(any("outside" in str(item).lower() or "not allowed" in str(item).lower()
                                for item in history), [str(item) for item in history])
            self.assertTrue(outside.is_file())

    async def test_the_status_line_shows_sort_and_page_at_the_default_window_width(self):
        """The 48×12 default window is the size §14 confirmed, and it is where the long status line
        gets clipped — the compact form must therefore carry the sort field and the page position."""
        config = default_config()
        config.shell.show_clock = False
        config.files.root = str(self.root)
        config.files.page_rows = 2
        app = NhsdApp(config)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            workspace = app.screen
            window = await workspace.context.open_app("files")
            view = workspace.window_manager.record_for(window).content
            await wait_until(lambda: view.loads > 0, pilot)
            # The status line's shape is a function of the width, and the width is only known after the
            # first layout: the view paints once with nothing to measure and `on_resize` corrects it. The
            # test waits for that correction instead of racing it.
            def settled(marker: str) -> bool:
                return marker in _strip_markup(str(view.query_one("#files-status").content))

            await wait_until(lambda: settled("n↑1/3"), pilot)
            self.assertLess(view.region.width, 62, "the fixture is meant to exercise the narrow line")
            self.assertIn("2 dir, 3 file", _strip_markup(str(view.query_one("#files-status").content)))
            await pilot.press("s")
            await pilot.press("full_stop")
            await wait_until(lambda: settled("n↓2/3"), pilot)
            # Widen the same window: the long form, with the words the compact line drops, must come
            # back on its own — a status that only shrinks is half the feature (§7).
            record = workspace.window_manager.record_for(window)
            workspace.window_manager.maximise(record)
            await wait_until(lambda: settled("sort name↓"), pilot)
            self.assertIn("page 2/3 · 2/page", _strip_markup(str(view.query_one("#files-status").content)))

    async def test_the_default_start_is_home_and_a_configured_root_wins(self):
        config = default_config()
        config.files.root = str(self.root)

        class Context:
            pass

        context = Context()
        context.config = config
        context.files = FileService(config.files)
        self.assertEqual(start_path(context), self.root)
        config.files.root = ""
        self.assertEqual(start_path(context), paths.home_dir())
        view = create(context)
        self.assertIsInstance(view, FilesView)
        self.assertEqual(view.path, paths.home_dir(), "with no configured root the window opens at $HOME")


class ActiveWindowFocusTest(unittest.IsolatedAsyncioTestCase):
    """§0e's control case at the desktop: the WM stole the tree's keyboard long before any AI panel.

    The click-away bug the owner reported in the editor's `f9` prompt was never panel-shaped.
    `Window.on_mouse_down` posts `ActivateRequested` for every press, and until 2026-12-03 the WM's
    already-active branch answered every one of them by re-asserting `initial_focus()` — which in this
    app is the `DataTable` (`FilesView.initial_focus`, named deliberately). So focusing the tree and
    clicking it, in a window with no input field and no panel anywhere, lost the keyboard to the table.
    That is why the control test belongs to *Files*: it proves the bug — and the fix — are the window
    manager's, over the whole desktop, rather than an accommodation for one widget.

    Everything here runs through the real `Window`, its messages and the live manager, and the clicks
    are physical `Pilot.click`s: the bug lived in the event path, not in a method a test could call.
    The WM's own truth table is `tests/test_wm.py::ActiveWindowFocusTest`; the §4 chrome half is
    re-asserted here too, on a real app, so either file reads as the complete rule.
    """

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nhsd-p4-focus-")
        self.home = Path(self._tmp.name)
        self.root = self.home / "box"
        self.root.mkdir()
        make_tree(self.root)
        self.addCleanup(self._tmp.cleanup)
        self.patcher = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.home),
                "XDG_CONFIG_HOME": str(self.home / ".config"),
                "XDG_STATE_HOME": str(self.home / ".local/state"),
                "XDG_CACHE_HOME": str(self.home / ".cache"),
                "XDG_DATA_HOME": str(self.home / ".local/share"),
            },
        )
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        config = default_config()
        config.shell.show_clock = False
        config.files.root = str(self.root)
        config.files.scan_batch = 2
        self.app = NhsdApp(config)
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        self.addAsyncCleanup(self._close)
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.manager = self.workspace.window_manager

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app is best effort
            pass

    async def _open_files(self):
        """Files through the registry, so the window, the record and the manager are all real (§3)."""
        window = await self.workspace.context.open_app("files")
        await self.pilot.pause()
        view = self.manager.record_for(window).content
        await wait_until(lambda: view.loads > 0, self.pilot)
        return window, view

    async def test_clicking_the_tree_back_after_clicking_away_keeps_the_keyboard_there(self):
        """The owner's story, in the app that has no panel: away, back, and it sticks.

        The click target is a **blank** row of the tree (below its one collapsed line): a click on a
        node row also toggles/selects that node, which would make this a test of Files' navigation
        rather than of the WM. A blank row moves the keyboard and nothing else.
        """
        window, view = await self._open_files()
        tree = view.query_one("#files-tree", PathTree)
        table = view.query_one(DataTable)
        # The tree reads its own root in a worker; nothing is asserted about its contents until it
        # answers, so the blank row below the (collapsed) root line is real empty space.
        self.assertTrue(await wait_until(lambda: tree.loads > 0, self.pilot), "the tree read nothing")
        self.assertFalse(tree.root.is_expanded, "the fixture starts collapsed: the rows below are blank")
        self.assertEqual(len(tree.root.children), 2)
        self.assertIs(self.app.focused, table, "Files hands a new window's keys to its table")
        self.assertIs(
            self.manager.active.widget, window,
            "the window is already active, so every click below runs the fixed branch",
        )
        # Click the tree: focus leaves the table by the user's own hand.
        self.assertTrue(await self.pilot.click(tree, offset=(3, 4)))
        await self.pilot.pause()
        self.assertIs(self.app.focused, tree, "the click-away put the keyboard in the tree")
        self.assertEqual(view.path, self.root, "and the click was about focus, not navigation")
        # Click away to a table row, then click back onto the tree. The reported failure was here: the
        # press re-homed the keyboard to `initial_focus()`, so the tree could never be clicked back
        # and every key after it moved a table row the user was not looking at.
        self.assertTrue(await self.pilot.click(table, offset=(3, 2)))
        await self.pilot.pause()
        self.assertIs(self.app.focused, table, "the table took the keyboard by this click instead")
        table_row = table.cursor_coordinate.row
        self.assertTrue(await self.pilot.click(tree, offset=(3, 4)))
        await self.pilot.pause()
        self.assertIs(
            self.app.focused,
            tree,
            "clicking the tree of the already-active window must return the keyboard to it",
        )
        # The keyboard really lives there: `space` is the tree's own `toggle_node`, so the expansion
        # proves the tree answered it, and the table's cursor not moving proves the key never went
        # back to the widget `initial_focus()` used to home it on.
        await self.pilot.press("space")
        await self.pilot.pause()
        self.assertTrue(tree.root.is_expanded, "the tree answered the key")
        self.assertEqual(tree.last_line + 1, 3, "and it showed its two children")
        self.assertEqual(table.cursor_coordinate.row, table_row, "the table never moved")

    async def test_a_chrome_press_on_the_files_window_re_asserts_the_table(self):
        """§4's half of the same branch, on a real app: chrome is not a choice.

        With the tree deliberately focused, a press on the title bar must put the keyboard back on
        `initial_focus()`. Without that, a border or title press would leave the keyboard wherever the
        last click put it — and on a classic pty, nowhere at all.
        """
        from nhsd.wm.window import TitleBar  # local: the apps layer must not import the WM at scale

        window, view = await self._open_files()
        tree = view.query_one("#files-tree", PathTree)
        table = view.query_one(DataTable)
        self.assertTrue(await wait_until(lambda: tree.loads > 0, self.pilot))
        self.assertTrue(await self.pilot.click(tree, offset=(3, 4)))
        await self.pilot.pause()
        self.assertIs(self.app.focused, tree)
        title = window.query_one(TitleBar)
        await self.pilot.mouse_down(title, offset=(3, 0))
        await self.pilot.pause()
        self.assertIs(
            self.app.focused, table, "a title-bar press re-asserts the window's own focus target"
        )
        await self.pilot.mouse_up(title, offset=(3, 0))
        await self.pilot.pause()
        self.assertIs(self.app.focused, table, "and the release does not undo it")

    async def test_a_second_window_taking_the_activation_homes_the_keyboard_on_its_own_body(self):
        """The predicate is not the whole rule: a *window* change still moves the keyboard with it.

        Focus the Files tree, then activate another app's window. The focus is no longer a choice made
        inside the active window, so the newly active window's own body takes the keys — §4's promise,
        and the case the 2026-12-03 change deliberately leaves on the re-asserting side.
        """
        window, view = await self._open_files()
        tree = view.query_one("#files-tree", PathTree)
        self.assertTrue(await wait_until(lambda: tree.loads > 0, self.pilot))
        self.assertTrue(await self.pilot.click(tree, offset=(3, 4)))
        await self.pilot.pause()
        self.assertIs(self.app.focused, tree)
        system = await self.workspace.context.open_app("system")
        await self.pilot.pause()
        self.assertIs(self.manager.active.widget, system, "the second window is active now")
        self.assertIsNot(self.app.focused, tree, "the keyboard left with the activation")
        self.assertTrue(
            await wait_until(lambda: self.app.focused in system.ancestors_with_self, self.pilot),
            "and it landed inside the newly active window",
        )


class LargeDirectoryGateTest(unittest.IsolatedAsyncioTestCase):
    """§11 P4 gate, on the real filesystem: a 100,000-entry directory must not cost 100,000 rows.

    The entries are created on disk rather than mocked, because the gate is about the enumeration path —
    `os.scandir`, `DirEntry.stat`, the cap, the batches — and a fake record exercises none of it.
    """

    entries = 100_000
    size = (100, 30)

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="nhsd-p4-100k-")
        cls.home = Path(cls._tmp.name)
        cls.crowd = cls.home / "crowd"
        cls.crowd.mkdir()
        started = time.monotonic()
        for index in range(cls.entries):
            (cls.crowd / f"entry-{index:06d}").touch()
        cls.created_in = time.monotonic() - started

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def make_service(self, **changes) -> FileService:
        settings = FilesSettings(
            root=str(self.home), trash_dir=str(self.home / "trash"), page_rows=50, scan_batch=250
        )
        for key, value in changes.items():
            setattr(settings, key, value)
        return FileService(settings)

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

        timer = pilot.app.set_interval(interval, tick, name="p4-p95-sampler")
        needed = int(seconds / interval)
        while len(drift) < needed:
            await pilot.pause(0.05)
        timer.stop()
        return drift

    async def test_opening_a_hundred_thousand_entries_keeps_the_ui_responsive(self):
        service = self.make_service()
        view = FilesView(service, self.crowd)
        app = FileManagerApp(view)
        async with app.run_test(size=self.size) as pilot:
            rows_during_scan: list[int] = [view.query_one(DataTable).row_count]

            async def sample() -> None:
                # Bounding the table *while* the directory is being read is the gate; a bounded end
                # state on its own says nothing about the walk that produced it.
                while view.has_class("busy") or view.loads == 0:
                    rows_during_scan.append(view.query_one(DataTable).row_count)
                    await pilot.pause(0.01)
                    if len(rows_during_scan) > 20000:
                        break

            drift = asyncio.ensure_future(self.sample_reaction_time(pilot, 0.5))
            sampling = asyncio.ensure_future(sample())
            samples = await drift
            await sampling

            self.assertGreater(view.progress_ticks, 1, "the walk reported no progress at all")
            self.assertGreater(view.loads, 0)
            self.assertEqual(view.listing.seen, self.entries, "the count is the real directory size")
            self.assertLessEqual(len(view.listing.entries), service.settings.max_entries)
            self.assertLessEqual(max(rows_during_scan), service.settings.page_rows)
            self.assertLessEqual(view.query_one(DataTable).row_count, service.settings.page_rows)
            self.assertIn("capped", str(view.query_one("#files-status", Static).content))
            samples.sort()
            p95 = samples[min(len(samples) - 1, int(len(samples) * 0.95))]
            self.assertGreater(len(samples), 20, "too few samples to say anything about p95")
            self.assertLess(
                p95,
                SLOW_THRESHOLD * 1000.0,
                f"p95 reaction time {p95:.0f} ms while a 100k directory was read (§8 gate)",
            )

    async def test_sorting_and_filtering_a_capped_large_directory_stays_in_memory(self):
        service = self.make_service(page_rows=20)
        view = FilesView(service, self.crowd)
        app = FileManagerApp(view)
        async with app.run_test(size=self.size) as pilot:
            await wait_until(lambda: view.loads > 0, pilot)
            loads = view.loads
            started = time.perf_counter()
            for _ in range(6):
                view.action_cycle_sort()
            for needle in ("1", "entry-00", "9999", ""):
                view.filter_text = needle
                view._paint()
            elapsed = time.perf_counter() - started
            self.assertEqual(view.loads, loads, "a sort or a filter touched the disk")
            self.assertLess(elapsed, SLOW_THRESHOLD, f"six sorts and four filters cost {elapsed:.2f}s")
            self.assertLessEqual(view.query_one(DataTable).row_count, 20)


# -- §11 P14: copy, move, rename-collision, open-with ------------------------------------


class FileMutationUiTest(ViewFixture):
    """The keyboard mutation surface P14 completed: prompts, confirmations, refusals, the
    bounded worker. Driven the way the user drives it — keys and dialogs — and asserted on
    the filesystem plus the view's own accounting, never on helper bookkeeping.

    The copy/move doors need no desktop: they are service calls behind the view's worker.
    The doors that genuinely belong to the desktop — Open-with, the editor window, the
    notification history — are tested in `FileOperationsDesktopTest` below.
    """

    def bump(self, directory: Path) -> None:
        """The watcher's deterministic change, copied from `WatcherTest`'s lesson: tmpfs
        mtimes are coarse, `os.utime` is exact."""
        now = os.stat(directory).st_mtime_ns
        os.utime(directory, ns=(now, now + 5_000_000_000))

    async def settle(self) -> None:
        await wait_until(lambda: not self.view._job_running(), self.pilot, timeout=10)

    async def press_key(self, key: str) -> None:
        await self.pilot.press(key)
        await self.pilot.pause()

    async def answer_prompt(self, typed: str) -> None:
        await wait_until(lambda: isinstance(self.app.screen, PromptScreen), self.pilot)
        await wait_until(lambda: isinstance(self.app.focused, Input), self.pilot)
        if typed:
            await self.pilot.press(*typed)
        await self.pilot.press("enter")
        await self.pilot.pause()

    async def copy_via_prompt(self, row: str, dest: str) -> object:
        if self.view is None:
            await self.open_view()
        view = self.view
        before = len(view.job_reports)
        await self.select(row)
        await self.press_key("y")
        await self.answer_prompt(dest)
        await wait_until(lambda: len(view.job_reports) > before, self.pilot, timeout=15)
        await self.settle()
        return view.job_reports[-1]

    async def move_via_prompt(self, row: str, dest: str) -> object:
        if self.view is None:
            await self.open_view()
        view = self.view
        before = len(view.job_reports)
        await self.select(row)
        await self.press_key("v")
        await self.answer_prompt(dest)
        await wait_until(lambda: len(view.job_reports) > before, self.pilot, timeout=15)
        await self.settle()
        return view.job_reports[-1]

    async def test_y_copies_a_file_byte_exact_and_keeps_the_source(self):
        view = await self.open_view()
        result = await self.copy_via_prompt("small.txt", str(self.root / "bdir"))
        self.assertTrue(result.ok, result.error)
        self.assertEqual((self.root / "bdir" / "small.txt").read_bytes(), b"x")
        self.assertTrue((self.root / "small.txt").exists(), "a copy must not move the source")
        self.assertGreater(view.loads, 1, "the listing refreshed once for the settled job")

    async def test_y_copies_a_tree_recursively_byte_exact(self):
        result = await self.copy_via_prompt("adir", str(self.root / "bdir"))
        self.assertTrue(result.ok, result.error)
        landed = self.root / "bdir" / "adir"
        self.assertEqual((landed / "inner.txt").read_bytes(), b"inside")
        self.assertEqual((landed / "sub" / "deep.txt").read_bytes(), b"deep")
        self.assertEqual(result.files, 2, "two files planned, two landed")
        self.assertTrue(self.view._can_paint())

    async def test_a_copy_never_overwrites_it_lands_a_copy_slot(self):
        view = await self.open_view()
        before_bytes = (self.root / "small.txt").read_bytes()
        result = await self.copy_via_prompt("small.txt", str(self.root))
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.destination.name, "small (copy).txt")
        self.assertEqual((self.root / "small.txt").read_bytes(), before_bytes,
                         "the original was not touched")

    async def test_enter_on_the_copy_prompt_without_a_destination_writes_nothing(self):
        view = await self.open_view()
        before = len(view.job_reports)
        await self.select("small.txt")
        await self.press_key("y")
        await self.answer_prompt("")  # empty submit == the esc answer: cancel
        await self.pilot.pause()
        self.assertEqual(len(view.job_reports), before, "the job never started")
        self.assertFalse((self.root / "small (copy).txt").exists())

    async def test_v_moves_a_file_same_device_and_the_source_disappears(self):
        result = await self.move_via_prompt("big.txt", str(self.root / "bdir"))
        self.assertTrue(result.ok, result.error)
        self.assertTrue((self.root / "bdir" / "big.txt").is_file())
        self.assertFalse((self.root / "big.txt").exists(), "a move leaves no second source")

    async def test_a_cross_device_move_is_refused_and_the_planted_source_survives(self):
        view = await self.open_view()
        with mock.patch("os.rename", side_effect=OSError(errno.EXDEV, "cross-device link")):
            result = await self.move_via_prompt("small.txt", str(self.root / "bdir"))
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "cross-device")
        self.assertTrue((self.root / "small.txt").exists(),
                        "the planted zombie source must survive the refusal")
        self.assertFalse((self.root / "bdir" / "small.txt").exists())
        self.assertIn("filesystems", result.error.lower(), "the report says why, in words")

    async def test_a_move_onto_a_taken_name_asks_and_names_the_destination(self):
        (self.root / "bdir" / "small.txt").write_bytes(b"OLD")
        view = await self.open_view()
        before = len(view.job_reports)
        await self.select("small.txt")
        await self.press_key("v")
        await self.answer_prompt(str(self.root / "bdir"))
        await wait_until(lambda: len(view.job_reports) > before, self.pilot, timeout=15)
        await self.settle()
        refusal = view.job_reports[-1]
        self.assertFalse(refusal.ok)
        self.assertEqual(refusal.reason, "exists")
        # The refusal carries collision facts, so the view raises the confirmation — naming
        # the actual destination — instead of silently stopping.
        await wait_until(lambda: isinstance(self.app.screen, ConfirmScreen), self.pilot)
        dialog = self.app.screen
        self.assertIn("small.txt", dialog._title, "the dialog names the thing being replaced")
        self.assertIn("bdir", dialog._question)
        await self.pilot.press("n")
        await self.pilot.pause()
        self.assertEqual((self.root / "bdir" / "small.txt").read_bytes(), b"OLD",
                         "a cancelled confirm wrote nothing over the destination")
        self.assertTrue((self.root / "small.txt").exists(), "and the source stands")

    async def test_confirming_the_move_collision_replaces_in_one_rename(self):
        (self.root / "bdir" / "small.txt").write_bytes(b"OLD")
        view = await self.open_view()
        await self.select("small.txt")
        await self.press_key("v")
        await self.answer_prompt(str(self.root / "bdir"))
        await wait_until(lambda: isinstance(self.app.screen, ConfirmScreen), self.pilot)
        with mock.patch("os.rename", wraps=os.rename) as spy:
            await self.pilot.press("y")
            await wait_until(lambda: len(view.job_reports) >= 2, self.pilot, timeout=15)
            await self.settle()
        replacement = view.job_reports[-1]
        self.assertTrue(replacement.ok, replacement.error)
        self.assertEqual((self.root / "bdir" / "small.txt").read_bytes(), b"x")
        self.assertFalse((self.root / "small.txt").exists())
        self.assertEqual(spy.call_count, 1,
                         "the confirmed move is exactly one os.rename — nothing else moved")

    async def test_m_renaming_onto_a_taken_name_confirms_then_replaces(self):
        view = await self.open_view()
        await self.select("small.txt")
        await self.press_key("m")
        await wait_until(lambda: isinstance(self.app.screen, PromptScreen), self.pilot)
        await wait_until(lambda: isinstance(self.app.focused, Input), self.pilot)
        await self.pilot.press(*"big.txt")  # an existing name — §11 P14 asks, P4 refused
        await self.pilot.press("enter")
        await wait_until(lambda: isinstance(self.app.screen, ConfirmScreen), self.pilot)
        dialog = self.app.screen
        self.assertIn("big.txt", dialog._title)
        self.assertIn("file", dialog._question, "the dialog states what is about to vanish")
        self.assertTrue(view._can_paint())
        await self.pilot.press("y")
        await wait_until(lambda: len(view.results) >= 2, self.pilot, timeout=10)
        self.assertTrue((self.root / "big.txt").read_bytes().startswith(b"x"),
                        "small.txt replaced big.txt by name")
        self.assertEqual((self.root / "big.txt").read_bytes(), b"x")
        self.assertFalse((self.root / "small.txt").exists())

    async def test_a_cancelled_rename_collision_leaves_both_files_alone(self):
        view = await self.open_view()
        await self.select("small.txt")
        await self.press_key("m")
        await wait_until(lambda: isinstance(self.app.screen, PromptScreen), self.pilot)
        await wait_until(lambda: isinstance(self.app.focused, Input), self.pilot)
        await self.pilot.press(*"big.txt")
        await self.pilot.press("enter")
        await wait_until(lambda: isinstance(self.app.screen, ConfirmScreen), self.pilot)
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertTrue((self.root / "small.txt").exists())
        self.assertEqual((self.root / "big.txt").read_bytes(), b"x" * 5000)
        self.assertFalse(view.has_class("busy"))

    async def test_a_stale_rename_confirmation_refuses_a_substituted_destination(self):
        """Race semantics, end to end: the *identity* shown is the identity re-checked. If the
        destination is replaced while the confirmation travels, nothing is destroyed."""
        view = await self.open_view()
        source = self.root / "small.txt"
        destination = self.root / "big.txt"
        collision = view._service.collision_for(self.root, "big.txt")
        self.assertIsNotNone(collision)
        shown = collision.destination
        shown.unlink()
        shown.write_bytes(b"substituted while you were asked")
        fresh_before = shown.read_bytes()
        view._rename_overwrite_choice(True, source, "big.txt", collision)
        await wait_until(lambda: len(view.results) >= 1, self.pilot, timeout=10)
        result = view.results[-1]
        self.assertFalse(result.ok, "the stale yes did not overwrite the new file")
        self.assertEqual(result.reason, "identity-changed")
        self.assertEqual(shown.read_bytes(), fresh_before, "the substitute is untouched")
        self.assertTrue(source.exists(), "and the source was never moved")

    async def test_Y_duplicates_in_place_without_a_prompt(self):
        view = await self.open_view()
        await self.select("small.txt")
        await self.press_key("Y")
        await wait_until(lambda: len(view.job_reports) >= 1, self.pilot, timeout=10)
        await self.settle()
        self.assertFalse(isinstance(self.app.screen, (PromptScreen, ConfirmScreen)),
                         "the no-destination door never asks")
        self.assertTrue((self.root / "small (copy).txt").is_file())
        self.assertEqual((self.root / "small (copy).txt").read_bytes(), b"x")
        self.assertTrue((self.root / "small.txt").exists())

    async def test_a_copy_into_a_directory_outside_the_boundary_changes_nothing(self):
        view = await self.open_view()
        result = await self.copy_via_prompt("small.txt", str(self.home))
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "outside")
        self.assertFalse((self.home / "small.txt").exists(),
                         "§9: the refusal happens before a single byte is written")

    async def test_copy_changes_during_a_running_job_coalesce_into_the_end_refresh(self):
        """The §8 coalescing rule extended to the P14 job: a watcher change under an
        in-flight copy folds into the job's own single refresh — no scan per batch, and the
        watcher comes out of it alive."""
        view = await self.open_view()
        before = view.loads
        # A simulated in-flight job pins the state machine deterministically (the real
        # end-to-end ride is asserted in `CopyResponsivenessTest`).
        view._copy_id += 1
        view._active_copy = view._copy_id
        view._job = object()
        self.bump(self.root)
        view._watch.poll()
        self.bump(self.root)
        view._watch.poll()
        self.assertEqual(view.watch_changes, 2, "the watcher noticed both changes")
        self.assertTrue(view._pending_refresh, "and both folded into one pending refresh")
        self.assertEqual(view.loads, before, "while the job ran, no scan started per change")
        view._job = None
        view._active_copy = 0
        self.bump(self.root)
        view._watch.poll()
        self.assertEqual(view.watch_changes, 3)
        await wait_until(lambda: view.loads == before + 1, self.pilot, timeout=10)
        self.assertFalse(view._pending_refresh, "the one refresh honoured the pending flag")
        # and the watcher is not wedged: another change still reloads.
        self.bump(self.root)
        view._watch.poll()
        await wait_until(lambda: view.loads == before + 2, self.pilot, timeout=10)


class FileOperationsDesktopTest(unittest.IsolatedAsyncioTestCase):
    """The doors that genuinely belong to the desktop: **enter**/**O** hand a path to the
    editor through `DesktopContext.open_app(id, path=…)` — registry id only, never a
    command — and the settled jobs report through the same notification history P13 built.
    """

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        from tests.helpers import close_nhsd_handlers

        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.TemporaryDirectory(prefix="nhsd-p14-desk-")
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

        config = default_config()
        config.shell.show_clock = False
        config.files.root = str(self.root)
        self.app = NhsdApp(config)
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

    async def _open_files(self) -> FilesView:
        window = await self.workspace.context.open_app("files")
        self.assertIsNotNone(window)
        view = self.workspace.window_manager.record_for(window).content
        await wait_until(lambda: view.loads > 0, self.pilot, timeout=10)
        view.query_one(DataTable).focus()
        await self.pilot.pause()
        return view

    def _select(self, view: FilesView, name: str) -> None:
        window = view.page_slice()
        index = [entry.name for entry in window].index(name)
        view.query_one(DataTable).move_cursor(row=index)

    async def _editor_view(self):
        from nhsd.apps.editor.view import EditorView

        record = self.workspace.window_manager.record_for_app("editor")
        self.assertIsNotNone(record, "no editor window exists")
        view = record.content
        self.assertIsInstance(view, EditorView)
        return view

    async def test_enter_on_a_file_opens_it_in_the_editor(self):
        view = await self._open_files()
        self._select(view, "notes.md")
        await self.pilot.press("enter")
        editor = await wait_until(
            lambda: self.workspace.window_manager.record_for_app("editor") is not None,
            self.pilot, timeout=10,
        )
        self.assertTrue(editor)
        ed = await self._editor_view()
        await wait_until(lambda: ed.opens >= 1, self.pilot, timeout=10)
        self.assertEqual(ed.area.text, "# notes\nline two\n")
        self.assertEqual(ed.path, self.root / "notes.md")
        self.assertFalse(ed.dirty, "a freshly opened file starts clean")

    async def test_open_with_lists_the_registry_openers_and_launches_by_id(self):
        from nhsd.apps import registry

        view = await self._open_files()
        self._select(view, "small.txt")
        await self.pilot.press("O")
        from nhsd.widgets.dialog import ChoiceScreen

        await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot)
        dialog = self.app.screen
        expected = tuple(
            (spec.id, str(index + 1), spec.title)
            for index, spec in enumerate(registry.openers())
        )
        self.assertEqual(dialog._options, expected,
                         "the list is exactly the registry's, in registration order")
        await self.pilot.press("1")  # the first opener: the editor
        ed = await self._editor_view()
        await wait_until(lambda: ed.opens >= 1, self.pilot, timeout=10)
        self.assertEqual(ed.area.text, "x")

    async def test_open_with_escape_opens_nothing(self):
        view = await self._open_files()
        self._select(view, "notes.md")
        await self.pilot.press("O")
        from nhsd.widgets.dialog import ChoiceScreen

        await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot)
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertIsNone(self.workspace.window_manager.record_for_app("editor"),
                          "cancelling the choice opened no window")

    async def test_a_copy_completion_lands_in_the_notification_history(self):
        """P14 rode P13's tray from day one: the settled job posts through the desktop's
        own channel, so the ▲ chip counts it and the history can show it."""
        view = await self._open_files()
        self._select(view, "small.txt")
        await self.pilot.press("y")
        await wait_until(lambda: isinstance(self.app.screen, PromptScreen), self.pilot)
        await wait_until(lambda: isinstance(self.app.focused, Input), self.pilot)
        await self.pilot.press(*(str(self.root / "bdir")))
        await self.pilot.press("enter")
        notes = self.workspace.context.notify
        await wait_until(
            lambda: any(n.source == "files" and "Copy" in n.title for n in notes.history),
            self.pilot, timeout=15,
        )
        self.assertTrue((self.root / "bdir" / "small.txt").is_file())

    async def test_job_results_are_whole_sentences_per_verb(self):
        """§11 P23 item H: the Copy/Move settled-job notices are whole per-verb msgids.

        P14 composed `_("{verb} done — …")` around a translated verb — the word-order limit
        `architecture/21` recorded. The English lands byte-identical to the old composition;
        a translator now receives the complete sentence. Asserted on the real notification
        history a finished copy writes.
        """
        view = await self._open_files()
        self._select(view, "small.txt")
        await self.pilot.press("y")
        await wait_until(lambda: isinstance(self.app.screen, PromptScreen), self.pilot)
        await wait_until(lambda: isinstance(self.app.focused, Input), self.pilot)
        await self.pilot.press(*(str(self.root / "bdir")))
        await self.pilot.press("enter")
        notes = self.workspace.context.notify
        await wait_until(
            lambda: any(n.body == "Copy done — 1 file, 1 bytes" for n in notes.history),
            self.pilot, timeout=15,
        )

    async def test_open_app_carries_a_path_through_the_documented_channel(self):
        """The literal contract: `DesktopContext.open_app(spec_id, **kwargs)` with `path=`.
        Unknown ids still notify rather than raise; a registered body without the hook is
        reported, never silently dropped."""
        path = self.root / "notes.md"
        window = await self.workspace.context.open_app("editor", path=path)
        self.assertIsNotNone(window)
        ed = await self._editor_view()
        await wait_until(lambda: ed.opens >= 1, self.pilot, timeout=10)
        self.assertEqual(ed.area.text, "# notes\nline two\n")
        # re-open with a second path: the singleton is *re-targeted*, not merely refocused.
        other = self.root / "second.txt"
        other.write_text("second", encoding="utf-8")
        await self.workspace.context.open_app("editor", path=other)
        await wait_until(lambda: ed.opens >= 2, self.pilot, timeout=10)
        self.assertEqual(ed.area.text, "second")

    async def test_a_dirty_editor_is_guarded_before_an_external_open_replaces_it(self):
        """P6's promise restated for a path that arrives from outside: an unsaved buffer is
        asked about (and can be kept) before `request_path` touches it."""
        view = await self._open_files()
        self._select(view, "notes.md")
        await self.pilot.press("enter")
        ed = await self._editor_view()
        await wait_until(lambda: ed.opens >= 1 and ed.area is not None, self.pilot, timeout=10)
        ed.area.insert(" unsaved")  # user edits: dirty, close-guard armed
        await wait_until(lambda: ed.dirty, self.pilot, timeout=5)
        other = self.root / "other.txt"
        other.write_text("incoming", encoding="utf-8")
        notes_service = self.workspace.context.notify
        opens_before = ed.opens
        from nhsd.widgets.dialog import ChoiceScreen

        await self.workspace.context.open_app("editor", path=other)
        await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot)
        self.assertIsInstance(self.app.screen, ChoiceScreen,
                              "the unsaved buffer was asked about, not discarded")
        await self.pilot.press("c")  # cancel
        await wait_until(
            lambda: any(n.title == "Open with" for n in notes_service.history),
            self.pilot, timeout=10,
        )
        self.assertTrue(ed.dirty, "cancel kept the unsaved bytes")
        self.assertEqual(ed.path, self.root / "notes.md", "and kept the buffer in place")
        self.assertEqual(ed.opens, opens_before, "the abandoned open read nothing from disk")
        # ...and the other answer does the opposite: Discard hands the buffer over.
        await self.workspace.context.open_app("editor", path=other)
        await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot)
        await self.pilot.press("d")
        await wait_until(lambda: ed.opens > opens_before, self.pilot, timeout=10)
        self.assertEqual(ed.area.text, "incoming")
        self.assertEqual(ed.path, other)
        self.assertFalse(ed.dirty)

    async def test_the_p14_surfaces_work_at_the_80x24_floor(self):
        """The standard floor test for new surfaces: at 80×24 the copy prompt and the
        collision confirm both mount, answer, and dismiss — the 79×23 refusal is the
        desktop's existing behaviour and is asserted in `test_tray`."""
        config = default_config()
        config.shell.show_clock = False
        config.files.root = str(self.root)
        app = NhsdApp(config)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            workspace = app.screen
            window = await workspace.context.open_app("files")
            view = workspace.window_manager.record_for(window).content
            await wait_until(lambda: view.loads > 0, pilot, timeout=10)
            view.query_one(DataTable).focus()
            await pilot.pause()
            entries = view.page_slice()
            view.query_one(DataTable).move_cursor(
                row=[e.name for e in entries].index("small.txt")
            )
            await pilot.press("y")
            await wait_until(lambda: isinstance(app.screen, PromptScreen), pilot)
            await pilot.press("escape")  # cancelling at the floor must not wedge the view
            await pilot.pause()
            self.assertFalse(view.has_class("busy"))
            self.assertEqual(view.job_reports, [], "no job started from a cancelled prompt")
            # and the copy itself still works at the floor: prompt answered, file landed.
            await pilot.press("y")
            await wait_until(lambda: isinstance(app.screen, PromptScreen), pilot)
            await wait_until(lambda: isinstance(app.focused, Input), pilot)
            await pilot.press(*(str(self.root / "bdir")))
            await pilot.press("enter")
            await wait_until(lambda: (self.root / "bdir" / "small.txt").is_file(),
                             pilot, timeout=15)




class CopyResponsivenessTest(unittest.IsolatedAsyncioTestCase):
    """§11 P14 §8 gate, on a real large copy: the walk runs in bounded `to_thread` hops, so
    the UI loop must keep painting. p95 of the loop's reaction overshoot stays under
    Textual's own 500 ms `SLOW_THRESHOLD` — and the paired control test proves this sampler
    *would* notice a loop blocked by exactly that much. Same shape as the P4 100k-directory
    gate and the workspace scan-p95 gate; the assertion is on overshoot, never on elapsed.
    """

    files = 120          # × 512 KiB = 60 MiB: well past one hop's budget, many hops deep
    payload = 512 * 1024
    size = (100, 30)

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="nhsd-p14-copy-")
        home = Path(cls._tmp.name)
        cls.root = home / "box"
        cls.src = cls.root / "mass"
        cls.src.mkdir(parents=True)
        blob = bytes(range(256)) * (cls.payload // 256)
        for index in range(cls.files):
            (cls.src / f"m{index:03d}").write_bytes(blob)
        cls.service = FileService(
            FilesSettings(root=str(cls.root), trash_dir=str(home / "trash"), page_rows=200,
                          scan_batch=500)
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    async def _run(self):
        view = FilesView(self.service, self.root)
        app = FileManagerApp(view)
        self._session = app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await wait_until(lambda: view.loads > 0, self.pilot, timeout=20)
        return view

    async def _stop(self):
        session, self._session = getattr(self, "_session", None), None
        if session is not None:
            try:
                await session.__aexit__(None, None, None)
            except Exception:  # pragma: no cover - teardown of a torn-down app
                pass
        for name in ("settled", "control"):  # free the 60 MiB copies between gates
            import shutil
            shutil.rmtree(self.root / name, ignore_errors=True)

    async def sample_reaction_time(self, pilot, seconds: float) -> list[float]:
        """Overshoot per tick of a 10 ms interval — the workspace gate's own sampler."""
        drift: list[float] = []
        interval = 0.01
        due = time.perf_counter() + interval

        def tick() -> None:
            nonlocal due
            now = time.perf_counter()
            drift.append(max(0.0, (now - due) * 1000.0))
            due = now + interval

        timer = pilot.app.set_interval(interval, tick, name="p95-copy-sampler")
        ticks_needed = int(seconds / interval)
        while len(drift) < ticks_needed:
            await pilot.pause(0.05)
        timer.stop()
        return drift

    async def test_p95_reaction_time_stays_under_the_slow_threshold_during_a_copy(self):
        view = await self._run()
        self.addAsyncCleanup(self._stop)
        destination = self.root / "settled"
        before = view.loads
        view._start_job("copy", self.src, destination)
        drift: list[float] = []
        running_at: list[bool] = []
        interval = 0.01
        due = time.perf_counter() + interval

        def tick() -> None:
            nonlocal due
            now = time.perf_counter()
            drift.append(max(0.0, (now - due) * 1000.0))
            due = now + interval
            if len(drift) in (1, 10, 25):
                running_at.append(view._job_running())

        timer = self.pilot.app.set_interval(interval, tick, name="p95-copy-sampler")
        while len(drift) < 50:
            await self.pilot.pause(0.05)
        timer.stop()
        self.assertTrue(view._job_running() or any(running_at),
                        "the copy must still be walking while the loop is being sampled")
        await wait_until(lambda: not view._job_running(), self.pilot, timeout=120)
        self.assertEqual(len(list(destination.iterdir())), self.files,
                         "the large copy did not land in full")
        result = view.job_reports[-1]
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.files, self.files)
        self.assertEqual(result.bytes, self.files * self.payload)
        # coalescing rode the same job: one settled refresh, and the watcher stays alive.
        self.assertGreaterEqual(view.loads, before + 1, "the settled job refreshed once")
        now = os.stat(self.root).st_mtime_ns
        os.utime(self.root, ns=(now, now + 5_000_000_000))
        view._watch.poll()
        awaited = view.loads
        await wait_until(lambda: view.loads > awaited, self.pilot, timeout=20)
        drift.sort()
        p95 = drift[min(len(drift) - 1, int(len(drift) * 0.95))]
        self.assertGreater(len(drift), 20, "too few samples to say anything about p95")
        self.assertLess(
            p95, SLOW_THRESHOLD * 1000.0,
            f"p95 reaction time {p95:.0f} ms while {self.files} files were copied (§8 gate)",
        )

    async def test_the_copy_sampler_actually_notices_a_blocked_loop(self):
        """The paired control: a gate that cannot fail is not a gate. Block the loop for
        700 ms mid-copy and the same sampler must see it — so the gate above measures,
        it does not decorate."""
        view = await self._run()
        self.addAsyncCleanup(self._stop)
        destination = self.root / "control"
        view._start_job("copy", self.src, destination)
        await self.pilot.pause()
        drift: list[float] = []
        interval = 0.01
        due = time.perf_counter() + interval

        def tick() -> None:
            nonlocal due
            now = time.perf_counter()
            drift.append(max(0.0, (now - due) * 1000.0))
            due = now + interval
            if len(drift) == 5:
                time.sleep(SLOW_THRESHOLD + 0.2)  # the bug this control exists to catch

        timer = self.pilot.app.set_interval(interval, tick, name="p95-copy-control")
        while len(drift) < 40:
            await self.pilot.pause(0.05)
        timer.stop()
        await wait_until(lambda: not view._job_running(), self.pilot, timeout=60)
        self.assertGreater(
            max(drift), SLOW_THRESHOLD * 1000.0,
            "the measurement is too weak to prove the copy p95 gate means anything",
        )


class _FakeConfigService:
    """A save-door double: records the overrides document instead of writing disk."""

    def __init__(self, config) -> None:
        self.config = config
        self.documents: list[dict] = []
        self.calls = 0
        self.result = True

    def save(self, config=None) -> bool:
        self.calls += 1
        if not self.result:
            return False
        from nhsd.settings import overrides_of

        self.documents.append(overrides_of(config or self.config))
        return True


class _FakeDesktop:
    def __init__(self, config, config_service=None) -> None:
        self.config = config
        self.config_service = config_service
        self.reports: list[str] = []

    def post_exit(self, message, *, title="", severity=None, source="", **kwargs) -> None:
        self.reports.append(str(message))


class TreeWidthTest(ViewFixture):
    """FILEBAR-1: the Files sidebar width is proportional, capped by `files.tree_width`, and the
    `[`/`]` nudges clamp and persist through the one save door."""

    async def test_narrow_default_keeps_the_table_usable_and_wide_window_lands_on_the_cap(self) -> None:
        self.size = (48, 12)
        view = await self.open_view()
        tree = view.query_one(PathTree).region
        table = view.query_one(DataTable).region
        self.assertGreaterEqual(tree.width, 14, "the tree fell through its CSS min-width")
        self.assertLessEqual(tree.width, 48, "the tree ignored its configured cap")
        self.assertGreater(table.width, 20, "the table pane keeps a usable width at 48 columns")

        await self._close_session()
        self.size = (200, 30)
        view = await self.open_view()
        tree = view.query_one(PathTree).region
        table = view.query_one(DataTable).region
        self.assertEqual(tree.width, 48, "a 200-col window must land on the configured cap")
        self.assertLessEqual(tree.width, 48, "the tree grew past its configured cap")
        self.assertGreater(table.width, 14, "the table pane keeps a usable width at the cap")

    async def test_bracket_nudges_move_two_cells_clamp_and_persist(self) -> None:
        self.size = (200, 30)
        config = default_config()
        config.files = self.settings
        service = _FakeConfigService(config)
        desktop = _FakeDesktop(config, service)
        view = await self.open_view(desktop=desktop)
        tree = view.query_one(PathTree)

        self.assertEqual(tree.region.width, 48)
        await self.pilot.press("]")
        await wait_until(lambda: tree.region.width == 50, self.pilot)
        self.assertEqual(tree.region.width, 50, "`]` must widen by exactly two cells")
        self.assertEqual(config.files.tree_width, 50)
        await self.pilot.press("[")
        await wait_until(lambda: tree.region.width == 48, self.pilot)
        self.assertEqual(tree.region.width, 48, "`[` must narrow by exactly two cells")
        self.assertEqual(config.files.tree_width, 48)

        for _ in range(15):
            await self.pilot.press("]")
        await wait_until(lambda: config.files.tree_width == 64, self.pilot)
        self.assertEqual(tree.region.width, 64, "fifteen `]` presses must clamp at 64, not 78")
        self.assertEqual(service.documents[-1]["files"]["tree_width"], 64)

        for _ in range(30):
            await self.pilot.press("[")
        await wait_until(lambda: config.files.tree_width == 14, self.pilot)
        self.assertEqual(tree.region.width, 14, "`[` must clamp at the 14-cell floor")
        self.assertEqual(service.documents[-1]["files"]["tree_width"], 14)
        await self.pilot.press("[")
        self.assertEqual(config.files.tree_width, 14, "the floor cannot be crossed")
        self.assertGreater(service.calls, 0, "the nudges went through the one save door")

    async def test_refusal_without_a_config_service_moves_width_reports_and_touches_no_file(self) -> None:
        self.size = (200, 30)
        config = default_config()
        config.files = self.settings
        desktop = _FakeDesktop(config, config_service=None)
        view = await self.open_view(desktop=desktop)
        tree = view.query_one(PathTree)
        before = sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*"))
        await self.pilot.press("]")
        await wait_until(lambda: tree.region.width == 50, self.pilot)
        self.assertEqual(tree.region.width, 50, "the live width still moves")
        self.assertIn("not saved", desktop.reports[-1])
        self.assertIn("no config service", desktop.reports[-1])
        after = sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*"))
        self.assertEqual(before, after, "a refusal must touch no file")
        self.assertEqual(config.files.tree_width, 48, "no live config write without a save door")

    async def test_failed_save_reports_and_keeps_the_live_width(self) -> None:
        self.size = (200, 30)
        config = default_config()
        config.files = self.settings
        service = _FakeConfigService(config)
        service.result = False
        desktop = _FakeDesktop(config, service)
        view = await self.open_view(desktop=desktop)
        tree = view.query_one(PathTree)
        await self.pilot.press("]")
        await wait_until(lambda: tree.region.width == 50, self.pilot)
        self.assertEqual(tree.region.width, 50)
        self.assertIn("not written", desktop.reports[-1])


if __name__ == "__main__":
    unittest.main()
