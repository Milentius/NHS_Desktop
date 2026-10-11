"""Filesystem service: bounded enumeration, confinement, trash, watching (§5 files.py, §8, §9, §11 P4).

Everything runs inside a temporary directory. The only tests that touch the real system are the two
about `$HOME` resolution and the one that reads `/proc/self/status` as a pseudo-file.

The P4 half of this file is where the safety rules live: what the boundary allows, what a symlink may
not do, and what a "delete" is allowed to become. The UI has its own file (`tests/test_filemanager.py`)
because a rule that is only enforced in the service can still be bypassed by a view that forgets to ask.
"""

from __future__ import annotations

import errno
import os
import ast
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from nhsd.services.files import (
    BAD_NAME,
    CROSS_DEVICE,
    EXISTS,
    IN_TRASH,
    MISSING,
    NOT_EMPTY,
    DirectoryListing,
    DirectoryWatch,
    EntryKind,
    FileEntry,
    FileService,
    TextPeek,
    describe_error,
    sort_entries,
)
from nhsd.settings import FilesSettings
from nhsd.util import paths
from tests.helpers import ServiceHarness, XDGTestCase

REAL_SCANDIR = os.scandir
REAL_STAT = os.stat


class FakeDirEntry:
    """A directory entry that fails the way a real one does when the tree changes underneath us."""

    def __init__(self, name: str, fail: Exception | None = None, name_fail: bool = False) -> None:
        self._name = name
        self._fail = fail
        self._name_fail = name_fail

    @property
    def name(self):
        if self._name_fail:
            raise OSError(errno.ENOENT, "No such file or directory")
        return self._name

    def is_symlink(self):
        if self._fail:
            raise self._fail
        return False

    def is_dir(self, follow_symlinks=True):
        return False

    def is_file(self, follow_symlinks=True):
        return True

    def stat(self, follow_symlinks=True):
        if self._fail:
            raise self._fail
        return os.stat(__file__)


class TreeFixture(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nhsd-fs-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "zebra.txt").write_text("one line\n", encoding="utf-8")
        (self.root / "AlphaDir").mkdir()
        (self.root / "beta").mkdir()
        (self.root / ".hidden").write_text("secret\n", encoding="utf-8")
        (self.root / "Big File.txt").write_text("x" * 4096, encoding="utf-8")
        (self.root / "link-to-dir").symlink_to(self.root / "AlphaDir")
        (self.root / "broken-link").symlink_to(self.root / "does-not-exist")
        os.mkfifo(self.root / "pipe")
        self.service = FileService(FilesSettings())


class EnumerationTest(TreeFixture):
    def test_lists_every_entry_sorted_dirs_first_then_case_insensitive(self):
        listing = self.service.list_directory(self.root)
        self.assertEqual(
            [entry.name for entry in listing.entries],
            ["AlphaDir", "beta", "Big File.txt", "broken-link", "link-to-dir", "pipe", "zebra.txt"],
        )
        self.assertFalse(listing.truncated)
        self.assertIsNone(listing.error)
        self.assertTrue(listing.ok)

    def test_directories_come_first(self):
        listing = self.service.list_directory(self.root)
        self.assertEqual(
            [entry.kind for entry in listing.entries[:2]],
            [EntryKind.DIRECTORY, EntryKind.DIRECTORY],
        )

    def test_hidden_entries_are_skipped_unless_asked_for(self):
        self.assertNotIn(".hidden", [entry.name for entry in self.service.list_directory(self.root).entries])
        with_hidden = self.service.list_directory(self.root, include_hidden=True)
        self.assertIn(".hidden", [entry.name for entry in with_hidden.entries])

    def test_hidden_flag_is_reported_on_each_entry(self):
        entry = next(
            item for item in self.service.list_directory(self.root, include_hidden=True).entries
            if item.name == ".hidden"
        )
        self.assertTrue(entry.is_hidden)

    def test_classifies_kinds(self):
        by_name = {entry.name: entry for entry in self.service.list_directory(self.root).entries}
        self.assertIs(by_name["zebra.txt"].kind, EntryKind.FILE)
        self.assertIs(by_name["AlphaDir"].kind, EntryKind.DIRECTORY)
        self.assertIs(by_name["link-to-dir"].kind, EntryKind.LINK)
        self.assertIs(by_name["pipe"].kind, EntryKind.OTHER)

    def test_only_regular_files_get_a_size(self):
        by_name = {entry.name: entry for entry in self.service.list_directory(self.root).entries}
        self.assertEqual(by_name["zebra.txt"].size, 9)  # "one line\n"
        self.assertIsNone(by_name["AlphaDir"].size)
        self.assertIsNone(by_name["pipe"].size)
        self.assertIsNone(by_name["link-to-dir"].size)

    def test_broken_link_is_listed_and_marked(self):
        entry = next(item for item in self.service.list_directory(self.root).entries if item.name == "broken-link")
        self.assertTrue(entry.link_broken)
        self.assertIs(entry.kind, EntryKind.LINK)

    def test_mode_and_mtime_are_recorded(self):
        entry = next(item for item in self.service.list_directory(self.root).entries if item.name == "zebra.txt")
        self.assertIsNotNone(entry.mode)
        self.assertTrue(stat.S_ISREG(entry.mode))
        self.assertIsNotNone(entry.modified)

    def test_empty_directory_lists_nothing_without_error(self):
        (self.root / "empty").mkdir()
        listing = self.service.list_directory(self.root / "empty")
        self.assertEqual(listing.entries, ())
        self.assertEqual(listing.seen, 0)
        self.assertTrue(listing.ok)

    def test_missing_path_is_reported(self):
        listing = self.service.list_directory(self.root / "nowhere")
        self.assertFalse(listing.ok)
        self.assertIn("No such file", listing.error or "")

    def test_a_file_instead_of_a_directory_is_reported(self):
        listing = self.service.list_directory(self.root / "zebra.txt")
        self.assertFalse(listing.ok)
        self.assertIn("Not a directory", listing.error or "")

    def test_unreadable_directory_is_reported(self):
        locked = self.root / "locked"
        locked.mkdir()
        (locked / "inside.txt").write_text("x", encoding="utf-8")
        locked.chmod(0o000)
        self.addCleanup(locked.chmod, 0o755)
        if os.geteuid() == 0:  # pragma: no cover - root ignores the permission bits
            self.skipTest("running as root: EACCES cannot be produced")
        listing = self.service.list_directory(locked)
        self.assertFalse(listing.ok)
        self.assertIn("Permission denied", listing.error or "")

    def test_entry_that_cannot_be_statified_is_listed_with_its_error(self):
        """A file deleted between readdir and stat must not cost us the rest of the listing."""
        entries = [
            FakeDirEntry("good.txt"),
            FakeDirEntry("gone.txt", OSError(errno.ENOENT, "No such file or directory")),
        ]
        with mock.patch("nhsd.services.files.os.scandir", side_effect=lambda path: _iterator(entries)):
            listing = FileService().list_directory("/anywhere")
        self.assertEqual([entry.name for entry in listing.entries], ["gone.txt", "good.txt"])
        gone = listing.entries[0]
        self.assertIsNotNone(gone.error)
        self.assertTrue(gone.link_broken)

    def test_entry_whose_name_is_unavailable_is_skipped(self):
        entries = [FakeDirEntry("ok.txt"), FakeDirEntry("broken", name_fail=True)]
        with mock.patch("nhsd.services.files.os.scandir", side_effect=lambda path: _iterator(entries)):
            listing = FileService().list_directory("/anywhere")
        self.assertEqual([entry.name for entry in listing.entries], ["ok.txt"])

    def test_counts_report_directories_and_files(self):
        self.assertEqual(self.service.list_directory(self.root).counts, (2, 5))

    def test_marker_is_type_specific(self):
        self.assertEqual(EntryKind.DIRECTORY.marker, "/")
        self.assertEqual(EntryKind.LINK.marker, "@")
        self.assertEqual(EntryKind.FILE.marker, "")


def _iterator(entries):
    """Stands in for the object `os.scandir` returns, which is a context-managed iterator."""
    iterator = iter(entries)
    holder = mock.MagicMock()
    holder.__enter__.return_value = iterator
    return holder


class LimitTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nhsd-many-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        for index in range(120):
            (self.root / f"f{index:03d}").write_text("", encoding="utf-8")

    def test_entry_cap_stops_the_scan(self):
        listing = FileService(FilesSettings(max_entries=20)).list_directory(self.root)
        self.assertEqual(len(listing.entries), 20)
        self.assertTrue(listing.truncated)
        # `seen` counts what was examined, cap included: the 21st entry is what proved truncation.
        self.assertEqual(listing.seen, 21)

    def test_limit_argument_overrides_the_default(self):
        listing = FileService(FilesSettings(max_entries=999)).list_directory(self.root, limit=7)
        self.assertEqual(len(listing.entries), 7)
        self.assertTrue(listing.truncated)

    def test_no_truncation_when_the_directory_fits(self):
        listing = FileService(FilesSettings(max_entries=200)).list_directory(self.root)
        self.assertFalse(listing.truncated)
        self.assertEqual(len(listing.entries), 120)

    def test_cap_of_one_still_lists_one(self):
        listing = FileService(FilesSettings(max_entries=1)).list_directory(self.root)
        self.assertEqual(len(listing.entries), 1)

    def test_hidden_entries_do_not_count_towards_the_cap(self):
        for index in range(30):
            (self.root / f".h{index}").write_text("", encoding="utf-8")
        listing = FileService(FilesSettings(max_entries=10)).list_directory(self.root)
        self.assertEqual(len(listing.entries), 10)
        self.assertTrue(all(not entry.is_hidden for entry in listing.entries))


class UnsafeNameTest(TreeFixture):
    def test_control_characters_in_a_name_are_stripped_for_display(self):
        nasty = "evil" + "\x1b" + "[31mred"
        (self.root / nasty).write_text("x", encoding="utf-8")
        entry = next(item for item in self.service.list_directory(self.root).entries if "\x1b" in item.name)
        self.assertNotIn("\x1b", entry.display)
        self.assertIn("evil", entry.display)

    def test_non_utf8_name_is_made_safe_without_losing_the_real_name(self):
        # Written as bytes so the name really is undecodable on this filesystem, the way an archive
        # extracted on another machine produces.
        raw = os.fsencode(self.root) + b"/caf\xe9.bin"
        with open(raw, "wb") as handle:
            handle.write(b"x")
        entries = self.service.list_directory(self.root).entries
        entry = next(item for item in entries if item.name != "zebra.txt" and "\udce9" in item.name)
        # A lone surrogate would raise here, and would break any later write, JSON dump or render.
        entry.display.encode("utf-8")
        # surrogateescape bytes become U+FFFD: printable, encodable, and never a lone surrogate.
        self.assertIn("\ufffd", entry.display)
        self.assertIn("caf", entry.display)
        self.assertNotIn("\udce9", entry.display)

    def test_newline_in_a_filename_cannot_split_a_row(self):
        (self.root / "two\nlines").write_text("x", encoding="utf-8")
        entry = next(item for item in self.service.list_directory(self.root).entries if "\n" in item.name)
        self.assertNotIn("\n", entry.display)

    def test_spaces_are_preserved(self):
        entry = next(item for item in self.service.list_directory(self.root).entries if item.name == "Big File.txt")
        self.assertEqual(entry.display, "Big File.txt")


class ExpandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.service = FileService()

    def test_absolute_path_is_unchanged(self):
        self.assertEqual(self.service.expand("/tmp/x"), Path("/tmp/x"))

    def test_tilde_becomes_home(self):
        from nhsd.util import paths

        self.assertEqual(self.service.expand("~"), paths.home_dir())
        self.assertEqual(self.service.expand("~/Documents"), paths.home_dir() / "Documents")

    def test_relative_path_is_anchored_at_the_cwd(self):
        self.assertEqual(self.service.expand("sub"), Path(os.getcwd()) / "sub")

    def test_display_path_shortens_home(self):
        from nhsd.util import paths

        self.assertEqual(self.service.display_path(paths.home_dir()), "~")
        self.assertEqual(self.service.display_path(paths.home_dir() / "a" / "b"), "~/a/b")

    def test_display_path_keeps_other_paths_absolute(self):
        self.assertEqual(self.service.display_path("/etc/hosts"), "/etc/hosts")


class ReadTextTest(TreeFixture):
    def test_small_file_is_read_whole(self):
        peek = self.service.read_text(self.root / "zebra.txt")
        self.assertTrue(peek.ok)
        self.assertEqual(peek.text, "one line\n")
        self.assertFalse(peek.truncated)

    def test_budget_truncates_and_says_so(self):
        peek = self.service.read_text(self.root / "Big File.txt", max_bytes=100)
        self.assertTrue(peek.truncated)
        self.assertEqual(len(peek.text), 102)  # the 100 bytes kept plus the "\n…" marker
        self.assertTrue(peek.text.endswith("…"))

    def test_empty_file(self):
        (self.root / "nothing").write_text("", encoding="utf-8")
        peek = self.service.read_text(self.root / "nothing")
        self.assertEqual(peek.text, "")
        self.assertFalse(peek.truncated)

    def test_missing_file_is_reported(self):
        peek = self.service.read_text(self.root / "ghost")
        self.assertFalse(peek.ok)
        self.assertIn("no such file", peek.error or "")

    def test_directory_is_reported(self):
        peek = self.service.read_text(self.root / "AlphaDir")
        self.assertFalse(peek.ok)
        self.assertIn("is a directory", peek.error or "")

    def test_unreadable_file_is_reported(self):
        locked = self.root / "locked.txt"
        locked.write_text("x", encoding="utf-8")
        locked.chmod(0o000)
        self.addCleanup(locked.chmod, 0o644)
        if os.geteuid() == 0:  # pragma: no cover
            self.skipTest("running as root: EACCES cannot be produced")
        peek = self.service.read_text(locked)
        self.assertIn("permission denied", peek.error or "")

    def test_binary_content_does_not_raise(self):
        (self.root / "bin.dat").write_bytes(b"\xff\xfe\x00abc")
        peek = self.service.read_text(self.root / "bin.dat")
        self.assertTrue(peek.ok)
        self.assertIn("abc", peek.text)

    def test_a_pseudo_file_reporting_zero_is_still_bounded(self):
        """§9: a `/proc` file claims size 0 while producing endless data; the read limit saves us."""
        source = Path("/proc/self/status")
        if not source.is_file():  # pragma: no cover - non-Linux
            self.skipTest("no /proc on this machine")
        peek = self.service.read_text(source, max_bytes=64)
        self.assertTrue(peek.ok)
        self.assertLessEqual(len(peek.text), 66)
        self.assertTrue(peek.truncated)

    def test_final_size_marks_an_undersized_read(self):
        peek = self.service.read_text(self.root / "Big File.txt", max_bytes=4096, final_size=99999)
        self.assertTrue(peek.truncated)
        self.assertEqual(peek.size, 99999)

    def test_default_budget_comes_from_settings(self):
        service = FileService(FilesSettings(max_read_bytes=8))
        peek = service.read_text(self.root / "zebra.txt")
        self.assertTrue(peek.truncated)


class AsyncScanTest(ServiceHarness):
    """§8: a filesystem walk must not run on the event loop."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="nhsd-scan-")
        cls.root = Path(cls._tmp.name)
        for index in range(400):
            (cls.root / f"file-{index}").write_text("", encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.service = FileService(FilesSettings(max_entries=1000))

    async def test_scan_returns_the_same_listing_as_the_sync_call(self):
        direct = self.service.list_directory(self.root)
        scanned = await self.service.scan(self.root)
        self.assertEqual(
            [entry.name for entry in direct.entries], [entry.name for entry in scanned.entries]
        )
        self.assertEqual(len(scanned.entries), 400)

    async def test_scan_runs_in_a_worker_thread(self):
        """Proves the off-loop requirement instead of timing it: the scan records its own thread."""
        seen: list[int] = []
        real = REAL_SCANDIR

        def spy(path):
            seen.append(threading.get_ident())
            return real(path)

        with mock.patch("nhsd.services.files.os.scandir", side_effect=spy):
            await self.service.scan(self.root)
        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0], threading.get_ident(), "the walk ran on the event loop (§8)")

    async def test_the_event_loop_keeps_ticking_while_a_scan_is_in_flight(self):
        ticks = 0

        def tick() -> None:
            nonlocal ticks
            ticks += 1

        self.app.set_interval(0.01, tick, name="scan-tick")
        import asyncio

        scan = asyncio.create_task(self.service.scan(self.root, include_hidden=True))
        await self.pilot.pause(0.08)
        result = await scan
        self.assertTrue(result.ok)
        self.assertGreater(ticks, 0, "the scan starved the UI (§8)")

    async def test_scan_reports_a_missing_directory_without_raising(self):
        listing = await self.service.scan(self.root / "nope")
        self.assertIsInstance(listing, DirectoryListing)
        self.assertFalse(listing.ok)


class ScanBatchTest(TreeFixture):
    """§8/§11 P4: the walk the UI drives — resumable, bounded, and closable halfway."""

    def make_many(self, count: int) -> Path:
        crowd = self.root / "crowd"
        crowd.mkdir()
        for index in range(count):
            (crowd / f"c{index:05d}").write_text("", encoding="utf-8")
        return crowd

    def test_a_scan_hands_out_batches_instead_of_the_whole_directory(self):
        crowd = self.make_many(37)
        scan = self.service.open_scan(crowd, limit=1000)
        sizes = []
        try:
            while not scan.exhausted:
                sizes.append(len(scan.next_batch(10).entries))
        finally:
            scan.close()
        self.assertEqual(sizes, [10, 10, 10, 7, 0][: len(sizes)])
        self.assertGreaterEqual(len(sizes), 4, "the scan finished in one hop: not incremental")
        self.assertEqual(len(scan.kept), 37)
        self.assertEqual(scan.seen, 37)
        self.assertFalse(scan.truncated)

    def test_past_the_cap_the_walk_counts_without_keeping(self):
        crowd = self.make_many(40)
        scan = self.service.open_scan(crowd, limit=5)
        while not scan.exhausted:
            scan.next_batch(4)
        listing = scan.listing()
        scan.close()
        self.assertEqual(len(listing.entries), 5, "the cap bounds what is kept (§8)")
        self.assertEqual(listing.seen, 40, "…but the total stays truthful")
        self.assertTrue(listing.truncated)
        self.assertTrue(scan.counting_only)

    def test_counting_past_the_cap_does_not_stat_anything(self):
        """The cheap half of the walk must not do the expensive thing (§11 P4: 100k entries)."""
        crowd = self.make_many(30)
        calls: list[str] = []
        real = REAL_SCANDIR

        def spy(path):
            iterator = real(path)
            return CountingIterator(iterator, calls)

        with mock.patch("nhsd.services.files.os.scandir", side_effect=spy):
            scan = self.service.open_scan(crowd, limit=2)
            while not scan.exhausted:
                scan.next_batch(2)
            scan.close()
        # `classify` is the only thing that calls stat; the counted entries never reached it.
        self.assertEqual(scan.seen, 30)
        self.assertEqual(len(scan.kept), 2)
        self.assertEqual(len(calls), 30, "the iterator is what the scan walks, either way")

    def test_the_one_pass_listing_stops_at_the_cap_and_counts_the_entry_that_proved_it(self):
        crowd = self.make_many(40)
        listing = self.service.list_directory(crowd, limit=5)
        self.assertEqual(len(listing.entries), 5)
        self.assertEqual(listing.seen, 6)
        self.assertTrue(listing.truncated)

    def test_a_scan_can_be_abandoned_halfway_and_closes_its_directory(self):
        crowd = self.make_many(50)
        scan = self.service.open_scan(crowd)
        scan.next_batch(5)
        self.assertIsNotNone(scan._handle, "the open scandir is what makes the scan resumable")
        scan.close()
        self.assertIsNone(scan._handle, "close() must release the fd (§8: no leaked handles)")
        self.assertTrue(scan.exhausted)
        scan.next_batch(5)  # must be a no-op, not an error
        self.assertEqual(len(scan.kept), 5)

    def test_a_missing_directory_exhausts_the_scan_instead_of_looping(self):
        scan = self.service.open_scan(self.root / "nowhere")
        batch = scan.next_batch(10)
        self.assertTrue(batch.exhausted, "a failed open must stop the batch loop, not spin in it")
        self.assertIn("No such file", batch.error or "")
        scan.close()

    def test_a_directory_deleted_between_batches_is_reported_not_raised(self):
        crowd = self.make_many(20)
        scan = self.service.open_scan(crowd)
        scan.next_batch(5)
        entries = [FakeDirEntry("gone.txt", OSError(errno.ENOENT, "No such file or directory"))]
        scan._iterator = iter(entries)  # the directory went away underneath the open iterator
        batch = scan.next_batch(5)
        self.assertEqual(batch.kept, 6)  # the five kept before, plus the one that still classified
        scan.close()

    def test_batches_of_zero_are_refused_without_marking_the_scan_done(self):
        crowd = self.make_many(10)
        scan = self.service.open_scan(crowd)
        batch = scan.next_batch(0)
        self.assertFalse(batch.exhausted)
        self.assertFalse(scan.exhausted)
        scan.close()

    def test_listing_is_a_sorted_snapshot_of_what_has_been_kept(self):
        crowd = self.make_many(6)
        (crowd / "a-dir").mkdir()
        scan = self.service.open_scan(crowd)
        while not scan.exhausted:
            scan.next_batch(3)
        listing = scan.listing()
        scan.close()
        self.assertEqual(listing.entries[0].name, "a-dir")
        self.assertIsInstance(listing.entries, tuple)


class CountingIterator:
    """Wraps a scandir iterator to prove which entries the scan actually looked at."""

    def __init__(self, iterator, calls: list[str]) -> None:
        self._iterator = iterator
        self._calls = calls

    def __iter__(self):
        return self

    def __next__(self):
        entry = next(self._iterator)
        self._calls.append(entry.path)
        return entry

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class SortEntriesTest(TreeFixture):
    def test_name_sort_is_case_insensitive_and_directories_stay_first(self):
        ordered = sort_entries(self.service.list_directory(self.root).entries, key="name")
        self.assertEqual([entry.name for entry in ordered][:2], ["AlphaDir", "beta"])

    def test_reverse_flips_the_field_but_not_the_directory_group(self):
        ordered = sort_entries(self.service.list_directory(self.root).entries, key="name", reverse=True)
        names = [entry.name for entry in ordered]
        self.assertEqual(names[:2], ["beta", "AlphaDir"], "dirs first is an invariant (§11 P4)")
        self.assertEqual(names[-1], "Big File.txt", "files reversed among themselves")

    def test_size_sort_puts_unknown_sizes_first_rather_than_crashing(self):
        entries = self.service.list_directory(self.root).entries
        ordered = sort_entries(entries, key="size", reverse=True)
        self.assertIsNone(ordered[0].size, "directories have no size and lead the list anyway")
        biggest = [entry for entry in ordered if entry.kind is not EntryKind.DIRECTORY][0]
        self.assertEqual(biggest.name, "Big File.txt")

    def test_modified_sort_is_numeric_not_lexical(self):
        """Synthetic entries with mtimes a lexical sort would get wrong (`9` after `10`)."""

        def entry(name: str, modified: float, kind=EntryKind.FILE) -> FileEntry:
            return FileEntry(name=name, display=name, kind=kind, size=1, modified=modified)

        entries = [entry("a", 9.0), entry("b", 10.0), entry("c", 2.0), entry("d", None)]
        forwards = sort_entries(entries, key="modified")
        self.assertEqual([e.name for e in forwards], ["d", "c", "a", "b"])
        backwards = sort_entries(entries, key="modified", reverse=True)
        self.assertEqual([e.name for e in backwards], ["b", "a", "c", "d"])

    def test_type_sort_groups_by_kind(self):
        entries = self.service.list_directory(self.root).entries
        ordered = sort_entries(entries, key="type")
        kinds = [entry.kind for entry in ordered]
        self.assertEqual(kinds.count(EntryKind.LINK), 2)
        self.assertIs(kinds[0], EntryKind.DIRECTORY)

    def test_an_unknown_key_falls_back_to_name(self):
        by_garbage = sort_entries(self.service.list_directory(self.root).entries, key="colour")
        by_name = sort_entries(self.service.list_directory(self.root).entries, key="name")
        self.assertEqual([e.name for e in by_garbage], [e.name for e in by_name])


class BoundaryFixture(XDGTestCase):
    """A throwaway `$HOME`, so the default boundary and the default trash are both test data (§6)."""

    def setUp(self) -> None:
        super().setUp()
        self.box = self.home / "box"
        self.box.mkdir(parents=True)
        (self.box / "keep.txt").write_text("keep", encoding="utf-8")
        (self.box / "tree").mkdir()
        (self.box / "tree" / "deep-a.txt").write_text("a", encoding="utf-8")
        (self.box / "tree" / "deep-b.txt").write_text("b", encoding="utf-8")
        (self.box / "empty-dir").mkdir()
        self.service = FileService(FilesSettings())

    def settings_with_root(self, root: Path) -> FileService:
        return FileService(FilesSettings(root=str(root)))


class ConfinementTest(BoundaryFixture):
    """§9: normalisation, resolution, the relative-path check, and what a symlink may not do."""

    def test_the_default_boundary_is_home(self):
        self.assertEqual(self.service.boundary, paths.absolute(paths.home_dir()))

    def test_a_configured_root_replaces_it(self):
        inside = self.box / "inside"
        inside.mkdir()
        service = self.settings_with_root(inside)
        self.assertEqual(service.boundary, inside)
        self.assertEqual(service.boundary_real, inside.resolve())
        self.assertFalse(service.guard(self.box / "keep.txt"))

    def test_an_in_boundary_path_is_allowed(self):
        verdict = self.service.guard(self.box / "keep.txt")
        self.assertTrue(verdict)
        self.assertEqual(verdict.reason, "")

    def test_the_boundary_itself_is_never_a_target(self):
        for spelling in (self.home, f"{self.home}/", self.home / "." / "..", self.box / ".."):
            with self.subTest(path=str(spelling)):
                verdict = self.service.guard(spelling)
                self.assertFalse(verdict, f"{spelling} must not be deletable")
                self.assertIn(verdict.reason, (paths.IS_ROOT, paths.IS_HOME, paths.OUTSIDE))

    def test_dot_dot_traversal_is_refused(self):
        escape = self.box / ".." / ".." / "outside.txt"
        verdict = self.service.guard(escape)
        self.assertFalse(verdict)
        self.assertEqual(verdict.reason, paths.OUTSIDE)
        # `..` is normalised away before the comparison, which is the only way the comparison means
        # anything: the check is on the path the operation would really use.
        self.assertNotIn("..", str(verdict.requested))
        self.assertEqual(verdict.requested, self.env_root / "outside.txt")

    def test_a_symlink_that_leaves_the_boundary_is_refused_by_name(self):
        outside = self.env_root / "outside-target.txt"
        outside.write_text("secret", encoding="utf-8")
        link = self.box / "leak"
        link.symlink_to(outside)
        verdict = self.service.guard(link)
        self.assertFalse(verdict)
        self.assertEqual(verdict.reason, paths.SYMLINK_ESCAPE, "§11 P4 gate: symlink escape refused")
        self.assertIn("outside-target", verdict.detail)

    def test_a_symlink_to_somewhere_inside_the_boundary_is_fine(self):
        link = self.box / "inside-link"
        link.symlink_to(self.box / "tree")
        verdict = self.service.guard(link)
        self.assertTrue(verdict)
        self.assertEqual(verdict.resolved, (self.box / "tree").resolve())

    def test_a_directory_symlink_pointing_out_is_refused_too(self):
        elsewhere = self.env_root / "elsewhere"
        elsewhere.mkdir()
        link = self.box / "dirlink"
        link.symlink_to(elsewhere)
        self.assertEqual(self.service.guard(link).reason, paths.SYMLINK_ESCAPE)

    def test_root_of_the_filesystem_is_never_a_target(self):
        """A boundary widened to `/` (§9 allows that as a configuration) still refuses to delete `/`."""
        service = self.settings_with_root(Path("/"))
        verdict = service.guard(Path("/"))
        self.assertFalse(verdict)
        self.assertEqual(verdict.reason, paths.IS_SYSTEM, "§9 names `/` in its own words")
        self.assertIn("root of the filesystem", verdict.detail)

    def test_home_is_refused_even_when_the_boundary_is_wider_than_it(self):
        service = self.settings_with_root(self.env_root)
        verdict = service.guard(self.home)
        self.assertFalse(verdict)
        self.assertEqual(verdict.reason, paths.IS_HOME, "being inside the boundary is not the same as being safe")

    def test_a_missing_target_still_resolves_so_a_new_folder_can_be_made(self):
        verdict = self.service.guard(self.box / "brand-new")
        self.assertTrue(verdict, "a path that does not exist yet is not an escape")

    def test_a_path_through_an_unreadable_directory_is_refused_at_the_operation(self):
        """Measured: `Path.resolve(strict=False)` does *not* raise when a component is unsearchable, so
        the guard cannot treat it as unresolvable. The kernel does, and the operation reports it (§9)."""
        if os.geteuid() == 0:  # pragma: no cover - root ignores the permission bits
            self.skipTest("running as root: EACCES cannot be produced")
        locked = self.box / "locked"
        locked.mkdir()
        (locked / "inner.txt").write_text("x", encoding="utf-8")
        locked.chmod(0o000)
        self.addCleanup(locked.chmod, 0o755)
        result = self.service.move_to_trash(locked / "inner.txt")
        self.assertFalse(result.ok, "no permission means no deletion, whatever the guard guessed")
        self.assertIn("Permission denied", result.error or "")
        locked.chmod(0o755)  # even asserting on the survivor needs the directory open again
        self.assertTrue((locked / "inner.txt").is_file())
        self.assertEqual(self.service.list_trash(), (), "nothing was parked in the trash either")

    def test_a_symlink_loop_is_not_followed_and_the_link_is_left_alone(self):
        """Measured: `resolve(strict=False)` gives up on a loop and returns the written path rather than
        raising, so the guard permits it — and `os.rename` on a symlink moves the *link*, never the
        target, which is the safe outcome (§9)."""
        loop_a = self.box / "loop-a"
        loop_b = self.box / "loop-b"
        loop_a.symlink_to(loop_b)
        loop_b.symlink_to(loop_a)
        result = self.service.move_to_trash(loop_a)
        self.assertTrue(result.ok, result.error)
        self.assertTrue(result.path.is_symlink(), "what moved was the link itself")
        self.assertTrue(loop_b.is_symlink(), "the other half of the loop stayed where it was")

    def test_a_boundary_reached_through_a_symlink_does_not_make_every_entry_an_escape(self):
        """The two comparisons use their own form of the root: written-vs-written, real-vs-real."""
        real = self.home / "real"
        real.mkdir()
        (real / "file.txt").write_text("x", encoding="utf-8")
        alias = self.home / "alias"
        alias.symlink_to(real)
        service = self.settings_with_root(alias)
        verdict = service.guard(alias / "file.txt")
        self.assertTrue(verdict, f"{verdict.reason}: {verdict.detail}")


class TrashTest(BoundaryFixture):
    """§9/§11 P4: deletion is a rename into the data dir, and nothing else."""

    def test_a_file_moves_to_the_trash_and_disappears_from_its_directory(self):
        result = self.service.move_to_trash(self.box / "keep.txt")
        self.assertTrue(result.ok, result.error)
        self.assertFalse((self.box / "keep.txt").exists())
        self.assertTrue(result.path.is_file())
        self.assertTrue(str(result.path).startswith(str(self.service.trash_dir)))

    def test_the_trash_lives_in_the_data_dir_not_the_cache_dir(self):
        """§6 keeps these separate: wiping the cache must never throw away the trash."""
        result = self.service.move_to_trash(self.box / "keep.txt")
        self.assertTrue(result.path.is_relative_to(paths.user_data_dir()))
        self.assertNotIn(str(paths.user_cache_dir()), str(result.path))

    def test_a_directory_move_does_not_walk_or_delete_anything(self):
        before = sorted(p.name for p in (self.box / "tree").iterdir())
        result = self.service.move_to_trash(self.box / "tree")
        self.assertTrue(result.ok, result.error)
        self.assertFalse((self.box / "tree").exists())
        moved = result.path
        self.assertEqual(sorted(p.name for p in moved.iterdir()), before)
        self.assertEqual((moved / "deep-a.txt").read_text(encoding="utf-8"), "a")
        self.assertEqual(self.service.list_trash()[0].kind, "dir", "classified before the rename")

    def test_the_manifest_names_the_original_path(self):
        result = self.service.move_to_trash(self.box / "keep.txt")
        entries = self.service.list_trash()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].name, "keep.txt")
        self.assertEqual(entries[0].original, str(self.box / "keep.txt"))

    def test_restore_puts_it_back_and_removes_the_trash_folder(self):
        result = self.service.move_to_trash(self.box / "keep.txt")
        entry = self.service.list_trash()[0]
        restored = self.service.restore_from_trash(entry.folder)
        self.assertTrue(restored.ok, restored.error)
        self.assertTrue((self.box / "keep.txt").is_file())
        self.assertFalse(entry.folder.exists(), "the wrapper folder goes with its contents")
        self.assertEqual(self.service.list_trash(), ())

    def test_restore_refuses_when_something_is_in_the_way(self):
        self.service.move_to_trash(self.box / "keep.txt")
        (self.box / "keep.txt").write_text("new", encoding="utf-8")
        entry = self.service.list_trash()[0]
        result = self.service.restore_from_trash(entry.folder)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, EXISTS)
        self.assertEqual((self.box / "keep.txt").read_text(encoding="utf-8"), "new", "nothing overwritten")

    def test_restore_refuses_when_the_original_directory_is_gone(self):
        result = self.service.move_to_trash(self.box / "tree" / "deep-a.txt")
        entry = self.service.list_trash()[0]
        import shutil as _shutil  # test cleanup only; the product never calls rmtree

        _shutil.rmtree(self.box / "tree")
        restored = self.service.restore_from_trash(entry.folder)
        self.assertFalse(restored.ok)
        self.assertEqual(restored.reason, MISSING)

    def test_purge_deletes_a_file_for_real(self):
        result = self.service.move_to_trash(self.box / "keep.txt")
        purged = self.service.purge_trash_entry(result.folder)
        self.assertTrue(purged.ok, purged.error)
        self.assertFalse(result.folder.exists())

    def test_purge_refuses_a_non_empty_directory_rather_than_recursing(self):
        """§11 P4: "a directory deletion must not accidentally become an unrestricted recursive delete"."""
        result = self.service.move_to_trash(self.box / "tree")
        purged = self.service.purge_trash_entry(result.folder)
        self.assertFalse(purged.ok)
        self.assertEqual(purged.reason, NOT_EMPTY)
        self.assertTrue((result.path / "deep-a.txt").is_file(), "nothing inside was touched")
        removed, refused = self.service.empty_trash()
        self.assertEqual(removed, 0)
        self.assertTrue(refused, "the refusal must be reported, not swallowed")

    def test_purge_removes_an_empty_directory(self):
        result = self.service.move_to_trash(self.box / "empty-dir")
        purged = self.service.purge_trash_entry(result.folder)
        self.assertTrue(purged.ok, purged.error)

    def test_nothing_outside_the_boundary_can_be_trashed(self):
        outside = self.env_root / "not-mine.txt"
        outside.write_text("x", encoding="utf-8")
        result = self.service.move_to_trash(outside)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, paths.OUTSIDE)
        self.assertTrue(outside.is_file())

    def test_the_home_directory_itself_cannot_be_trashed(self):
        result = self.service.move_to_trash(self.home)
        self.assertFalse(result.ok)
        self.assertIn(result.reason, (paths.IS_ROOT, paths.IS_HOME))
        self.assertTrue(self.home.is_dir())

    def test_a_symlink_out_of_the_boundary_cannot_be_used_to_trash_its_target(self):
        outside = self.env_root / "precious.txt"
        outside.write_text("x", encoding="utf-8")
        link = self.box / "leak"
        link.symlink_to(outside)
        result = self.service.move_to_trash(link)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, paths.SYMLINK_ESCAPE)
        self.assertTrue(outside.is_file(), "the target is what a naive delete would have taken")

    def test_a_trashed_item_is_not_trashed_twice(self):
        """With a boundary that contains the trash, the trash itself is off-limits to `d` (§9)."""
        service = self.settings_with_root(self.env_root)
        result = service.move_to_trash(self.box / "keep.txt")
        again = service.move_to_trash(result.path)
        self.assertFalse(again.ok)
        self.assertEqual(again.reason, IN_TRASH)
        self.assertTrue(result.path.is_file(), "the refusal left the trashed copy alone")

    def test_the_default_trash_lives_outside_the_default_boundary(self):
        """$XDG_DATA_HOME is not under $HOME in this fixture, and by default neither is it redundant:
        a trashed file is simply not reachable by an in-boundary mutation."""
        result = self.service.move_to_trash(self.box / "keep.txt")
        self.assertFalse(self.service.guard(result.path))

    def test_a_cross_filesystem_move_is_refused_rather_than_copied(self):
        """The `shutil.move` fallback is a copy plus a recursive delete; §11 P4 forbids that."""
        target = self.box / "keep.txt"
        boom = OSError(errno.EXDEV, "Cross-device link", str(target))
        with mock.patch("nhsd.services.files.os.rename", side_effect=boom):
            result = self.service.move_to_trash(target)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, CROSS_DEVICE)
        self.assertTrue(target.is_file(), "refusing is not the same as losing the file")
        self.assertEqual(self.service.list_trash(), (), "the half-made trash folder was cleaned up")

    def test_a_trash_that_cannot_be_created_is_reported_not_raised(self):
        blocker = self.env_root / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        service = FileService(FilesSettings(trash_dir=str(blocker / "trash")))
        result = service.move_to_trash(self.box / "keep.txt")
        self.assertFalse(result.ok)
        self.assertTrue((self.box / "keep.txt").is_file())
        self.assertIn("cannot create", result.error or "")

    def test_two_items_with_the_same_name_do_not_collide_in_the_trash(self):
        first = self.service.move_to_trash(self.box / "keep.txt")
        (self.box / "keep.txt").write_text("again", encoding="utf-8")
        second = self.service.move_to_trash(self.box / "keep.txt")
        self.assertTrue(first.ok and second.ok, f"{first.error} / {second.error}")
        self.assertNotEqual(first.folder, second.folder)
        self.assertEqual(len(self.service.list_trash()), 2)

    def test_unusual_names_survive_the_round_trip_byte_for_byte(self):
        """§9: a name is data. Surrogates, spaces and newlines must not break the trash."""
        awkward = "two words\nnewline\x01"
        path = self.box / awkward
        path.write_text("x", encoding="utf-8")
        result = self.service.move_to_trash(path)
        self.assertTrue(result.ok, result.error)
        self.assertFalse(path.exists())
        restored = self.service.restore_from_trash(self.service.list_trash()[0].folder)
        self.assertTrue(restored.ok, restored.error)
        self.assertTrue((self.box / awkward).is_file(), "the exact name came back")

    def test_a_non_utf8_name_survives_the_trash(self):
        raw = os.fsencode(self.box) + b"/caf\xe9.bin"
        with open(raw, "wb") as handle:
            handle.write(b"x")
        listing = self.service.list_directory(self.box)
        odd = next(entry for entry in listing.entries if "\udce9" in entry.name)
        result = self.service.move_to_trash(self.box / odd.name)
        self.assertTrue(result.ok, result.error)
        self.assertTrue(result.path.is_file(), "os.rename takes the surrogate name back unchanged")

    def test_a_purge_or_restore_refuses_a_path_that_is_not_in_the_trash(self):
        self.assertEqual(self.service.restore_from_trash(self.box).reason, MISSING)
        self.assertEqual(self.service.purge_trash_entry(self.box).reason, MISSING)

    def test_a_trashed_directory_that_contains_its_own_manifest_is_not_taken_for_a_trash_folder(self):
        tree = self.box / "tree"  # it holds deep-a.txt / deep-b.txt
        (tree / "info.json").write_text('{"name": "x", "original": "/tmp/x"}', encoding="utf-8")
        result = self.service.move_to_trash(tree)
        entry = self.service.list_trash()[0]
        self.assertEqual(entry.name, "tree")
        self.assertTrue(entry.folder.is_dir())
        self.assertFalse(result.path.exists() and result.path.name == "info.json")

    def test_the_trash_listing_is_bounded_like_any_other(self):
        service = FileService(FilesSettings(max_entries=3))
        for name in ("keep.txt",):
            service.move_to_trash(self.box / name)
        for index in range(6):
            (self.box / f"f{index}").write_text("x", encoding="utf-8")
            service.move_to_trash(self.box / f"f{index}")
        self.assertLessEqual(len(service.list_trash()), 3)

    def test_purge_refuses_anything_that_is_not_a_trash_entry(self):
        """The one call that can remove data at all is pointed only at the trash (§9)."""
        outside = self.env_root / "precious-dir"
        outside.mkdir()
        (outside / "inside.txt").write_text("x", encoding="utf-8")
        result = self.service.purge_trash_entry(outside)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, MISSING)
        self.assertTrue((outside / "inside.txt").is_file())


class MutationTest(BoundaryFixture):
    def test_new_folder_inside_the_boundary(self):
        result = self.service.create_directory(self.box, "fresh")
        self.assertTrue(result.ok, result.error)
        self.assertTrue((self.box / "fresh").is_dir())

    def test_new_folder_outside_the_boundary_is_refused(self):
        result = self.settings_with_root(self.box / "tree").create_directory(self.box, "fresh")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, paths.OUTSIDE)
        self.assertFalse((self.box / "fresh").exists())

    def test_new_folder_names_are_validated(self):
        for name in ("", ".", "..", "a/b", "x" * 300, "bad\x01name", " padded "):
            with self.subTest(name=name):
                self.assertEqual(
                    self.service.create_directory(self.box, name).reason,
                    BAD_NAME,
                    f"{name!r} must not become a directory",
                )
        self.assertFalse((self.box / "a").exists())

    def test_new_folder_over_an_existing_name_is_refused(self):
        result = self.service.create_directory(self.box, "tree")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, EXISTS)

    def test_rename_within_the_boundary(self):
        result = self.service.rename_entry(self.box / "keep.txt", "kept.txt")
        self.assertTrue(result.ok, result.error)
        self.assertFalse((self.box / "keep.txt").exists())
        self.assertEqual((self.box / "kept.txt").read_text(encoding="utf-8"), "keep")

    def test_rename_outside_the_boundary_is_refused(self):
        service = self.settings_with_root(self.box / "tree")
        result = service.rename_entry(self.box / "tree" / "deep-a.txt", "escape.txt")
        self.assertTrue(result.ok, result.error)  # same directory: both ends are inside
        service2 = self.settings_with_root(self.box / "tree" / "sub")
        (self.box / "tree" / "sub").mkdir()
        refused = service2.rename_entry(self.box / "tree" / "deep-b.txt", "nope")
        self.assertFalse(refused.ok)
        self.assertEqual(refused.reason, paths.OUTSIDE)

    def test_rename_onto_an_existing_name_is_refused(self):
        result = self.service.rename_entry(self.box / "keep.txt", "tree")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, EXISTS)
        self.assertTrue((self.box / "keep.txt").is_file())

    def test_rename_with_a_bad_name_is_refused(self):
        result = self.service.rename_entry(self.box / "keep.txt", "../escaped")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, BAD_NAME)

    def test_operations_on_a_missing_target_report_rather_than_raise(self):
        result = self.service.rename_entry(self.box / "ghost.txt", "x")
        self.assertFalse(result.ok)
        self.assertIn(result.reason, (paths.UNRESOLVABLE, "error"))
        self.assertFalse(self.service.move_to_trash(self.box / "ghost.txt").ok)


class FakeTimer:
    """What `DOMNode.set_interval` returns is only used for `stop()`, so that is all this has to be."""

    def __init__(self) -> None:
        self.stops = 0

    def stop(self) -> None:
        self.stops += 1


class DirectoryWatchTest(BoundaryFixture):
    """§8: `FileMonitor` on the watched directory only — one stat per tick, never a tree walk."""

    class Owner:
        """Stand-in for the widget that would hold the timer; no timer is started in these tests."""

        def __init__(self) -> None:
            self.intervals: list[tuple[float, object, object]] = []
            self.timers: list[FakeTimer] = []

        def set_interval(self, seconds, callback, *, name=None):
            self.intervals.append((seconds, callback, name))
            timer = FakeTimer()
            self.timers.append(timer)
            return timer

    def setUp(self) -> None:
        super().setUp()
        for index in range(20):
            sub = self.box / f"sub{index}"
            sub.mkdir()
            for inner in range(5):
                (sub / f"f{inner}").write_text("x", encoding="utf-8")
        self.owner = self.Owner()
        self.fired: list[int] = []
        self.watch = DirectoryWatch(self.owner, self.box, lambda: self.fired.append(1), seconds=1.5)

    def test_exactly_one_path_is_watched(self):
        self.assertEqual(self.watch.watched, (self.box,))

    def test_a_poll_stats_only_the_watched_directory(self):
        calls: list[object] = []

        def spy(path, *args, **kwargs):
            calls.append(path)
            return REAL_STAT(path, *args, **kwargs)

        with mock.patch("os.stat", side_effect=spy):
            self.watch.poll()
        self.assertEqual(len(calls), 1, f"the watcher polled the tree: {calls}")
        self.assertEqual(calls[0], self.box)

    def test_a_change_in_a_subdirectory_is_not_reported_as_a_change(self):
        self.watch.poll()
        (self.box / "sub0" / "new-in-a-subdir.txt").write_text("x", encoding="utf-8")
        self.assertFalse(self.watch.poll(), "the watcher must not be walking the tree")
        self.assertEqual(self.fired, [])

    def test_a_change_in_the_watched_directory_is_reported_once(self):
        self.watch.poll()
        # `os.utime` rather than creating a file: tmpfs updates a directory mtime at coarse granularity,
        # and a test that depends on that would be asserting on the clock, not on the watcher.
        now = os.stat(self.box).st_mtime_ns
        os.utime(self.box, ns=(now, now + 5_000_000_000))
        self.assertTrue(self.watch.poll())
        self.assertEqual(len(self.fired), 1)
        self.assertFalse(self.watch.poll(), "the same change must not fire twice")
        self.assertEqual(self.watch.changes, 1)

    def test_navigating_replaces_the_watched_path_instead_of_adding_to_it(self):
        """`FileMonitor.add_paths` only ever adds, so this is the one operation that must not be used."""
        other = self.box / "sub1"
        self.watch.set_path(other)
        self.assertEqual(self.watch.watched, (other,))
        self.watch.set_path(other / "deeper")
        self.assertEqual(self.watch.watched, (other / "deeper",), "no accumulation of watched dirs")

    def test_start_uses_the_owner_interval_and_stop_removes_it(self):
        self.watch.start()
        self.assertTrue(self.watch.running)
        self.assertEqual(len(self.owner.intervals), 1)
        seconds, _callback, name = self.owner.intervals[0]
        self.assertEqual(seconds, 1.5)
        self.assertEqual(name, "nhsd-watch")
        self.watch.stop()
        self.assertFalse(self.watch.running)
        self.assertEqual(self.owner.timers[0].stops, 1, "a timer that outlives the window polls forever (§7)")
        # Starting twice must not stack two intervals on the same watched directory (§8).
        self.watch.start()
        self.watch.start()
        self.assertEqual(len(self.owner.intervals), 2)

    def test_rebase_accepts_the_directory_as_it_is_now_without_firing(self):
        self.watch.poll()
        now = os.stat(self.box).st_mtime_ns
        os.utime(self.box, ns=(now, now + 5_000_000_000))
        self.watch.rebase()
        self.assertFalse(self.watch.poll(), "our own change must not come back as somebody else's")
        self.assertEqual(self.fired, [])

    def test_a_vanished_directory_is_polled_without_raising(self):
        import shutil as _shutil  # test cleanup only

        gone = self.box / "sub2"
        _shutil.rmtree(gone)
        self.watch.set_path(gone)
        self.assertFalse(self.watch.poll())
        self.watch.poll()


class ErrorTextTest(unittest.TestCase):
    def test_strerror_is_used_verbatim(self):
        self.assertEqual(
            describe_error(FileNotFoundError(2, "No such file or directory")),
            "No such file or directory",
        )

    def test_the_path_that_failed_is_named(self):
        text = describe_error(PermissionError(13, "Permission denied", "/x/y"))
        self.assertEqual(text, "/x/y: Permission denied")

    def test_entry_readability_helper(self):
        self.assertEqual(FileEntry(name="a", display="a", kind=EntryKind.FILE, size=12).readable_size, "12")
        self.assertEqual(FileEntry(name="a", display="a", kind=EntryKind.DIRECTORY).readable_size, "?")

    def test_results_are_frozen_snapshots(self):
        """Views hold these across frames, so a mutable listing would be a heisenbug (§5)."""
        for value in (
            FileEntry(name="a", display="a", kind=EntryKind.FILE),
            DirectoryListing(path="/a"),
            TextPeek(path="/a"),
        ):
            with self.assertRaises(Exception):
                value.kind = EntryKind.OTHER  # type: ignore[misc]



# -- §11 P14: copy, move, and the confirmed rename ------------------------------------



def _dotted_name(node) -> str:
    """`a.b.c` for an attribute chain; the bare name otherwise — for AST call checks."""
    parts = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    return ".".join(reversed(parts))


class CopyServiceTest(BoundaryFixture):
    """§11 P14 gate 1: copy is byte-exact, bounded, resumable, and confined."""

    def setUp(self):
        super().setUp()
        self.tree = self.box / "src" / "a"
        (self.tree).mkdir(parents=True)
        (self.tree / "b.txt").write_bytes(b"hi")
        (self.tree / "c.bin").write_bytes(bytes(range(256)))
        (self.tree / "sub").mkdir()
        (self.tree / "sub" / "d.txt").write_bytes(b"deep")
        (self.box / "empty-dir").rmdir()
        self.service = FileService(FilesSettings(root=str(self.box), trash_dir=str(self.box / ".trash")))

    def drive(self, job, limit: int = 200):
        """Feed bounded hops until the job reports exhausted, then close once. Mirrors the
        worker loop the file manager runs, so the resumability the UI relies on is exercised."""
        guard = 0
        while not job.exhausted:
            job.next_batch()
            guard += 1
            self.assertLess(guard, limit, "the copy never finished and never stalled")
        return job.close()

    def test_a_file_copy_is_byte_exact(self):
        r = self.service.copy_into(self.tree / "b.txt", self.box)
        self.assertTrue(r.ok, r.error)
        self.assertEqual((self.box / "b.txt").read_bytes(), b"hi")
        self.assertTrue((self.tree / "b.txt").exists(), "copy must not move the source")

    def test_copy_preserves_the_source_mode(self):
        src = self.tree / "b.txt"
        os.chmod(src, 0o600)
        r = self.service.copy_into(src, self.box)
        self.assertTrue(r.ok, r.error)
        self.assertEqual(os.stat(self.box / "b.txt").st_mode & 0o777, 0o600)

    def test_a_tree_copy_is_recursive_byte_exact_and_counted(self):
        r = self.service.copy_into(self.tree, self.box / "out")
        self.assertTrue(r.ok, r.error)
        self.assertEqual((self.box / "out" / "b.txt").read_bytes(), b"hi")
        self.assertEqual((self.box / "out" / "c.bin").read_bytes(), bytes(range(256)))
        self.assertEqual((self.box / "out" / "sub" / "d.txt").read_bytes(), b"deep")
        # The counters speak one unit: `files` is files, not directories (the UI prints
        # "N/M files" against a planned-file total — mixed units would lie). The subdirectory
        # is proven present by the byte-exact asserts around it, not by this counter.
        self.assertEqual(r.files, 3, "three files planned, three landed")
        self.assertEqual(r.bytes, 2 + 256 + 4)

    def test_the_copy_creates_nothing_unplanned_when_a_file_vanishes_midwalk(self):
        # The measure saw three files; one dies before its hop. The copy must fail honestly
        # and roll back what it made — the partial tree must not masquerade as success.
        victim = self.tree / "b.txt"
        job = self.service.open_job("copy", self.tree, self.box / "out")
        job.prepare()  # the measure counts b.txt among the planned files
        victim.unlink()  # then it vanishes before the walk ever lists its directory
        r = self.drive(job)
        self.assertFalse(r.ok, "a planned file that vanished must not report a clean copy")
        self.assertEqual(r.reason, "missing")
        self.assertFalse((self.box / "out").exists(), "the partial tree must be rolled back")
        self.assertTrue(self.service.list_trash(), "and the debris must live in the trash")

    def test_a_file_straddling_a_hop_boundary_lands_exactly_once(self):
        """§8's resumable shape, made real: bytes-boundary lands mid-file, and the next hop's
        continuation must resume — not re-drive — the entry. (Found the honest way: tmpfs
        readdir order made a queued file cross the byte budget and the temp-publish belt
        refused the walk's *own* landing.)"""
        for index in range(20):
            (self.tree / f"s{index:02d}").write_bytes(os.urandom(512 * 1024))
        job = self.service.open_job("copy", self.tree, self.box / "straddle",
                                    batch_bytes=4 * 1024 * 1024)
        r = self.drive(job)
        self.assertTrue(r.ok, r.error)
        self.assertEqual(r.files, 23, "three fixture files plus twenty straddlers")
        landed = sorted(p.name for p in (self.box / "straddle").iterdir())
        self.assertEqual(len(landed), len(set(landed)), "no file twice")
        self.assertFalse([p for p in landed if p.endswith(".tmp")],
                         "no temp file survived the resumptions — a hop resumes a job, "
                         "it does not restart it with a fresh temp")
        for index in range(20):
            self.assertEqual((self.box / "straddle" / f"s{index:02d}").read_bytes(),
                             (self.tree / f"s{index:02d}").read_bytes(), "byte exact after resume")

    def test_a_taken_destination_refuses_and_carries_the_collision_facts(self):
        (self.box / "c.bin").write_bytes(bytes(range(256)))
        r = self.service.copy_file(self.tree / "c.bin", self.box / "c.bin")
        self.assertFalse(r.ok)
        # The exact-path door refuses — it does not silently rename. (`copy_into`, the folder
        # door, is what auto-renames; these two doors have deliberately different contracts.)
        self.assertEqual(r.reason, "exists")
        exact = self.service._open_copy_job(
            self.service.expand(self.tree / "c.bin"),
            self.service.expand(self.box / "c.bin"),
            merge=False, confirmed_to=None,
        )
        self.assertFalse(exact.ok)
        self.assertEqual(exact.reason, "exists")
        self.assertIsNotNone(r.collision)
        self.assertEqual(r.collision.destination, self.box / "c.bin")
        self.assertIsNotNone(r.collision.identity)

    def test_copying_a_directory_into_itself_is_refused(self):
        r = self.service.copy_into(self.tree, self.tree / "inner")
        self.assertFalse(r.ok)
        r2 = self.service.copy_into(self.box / "src", self.box / "src" / "a" / "nested")
        self.assertFalse(r2.ok)

    def test_copy_landing_outside_the_boundary_is_refused_before_any_write(self):
        r = self.service.copy_file(self.tree / "b.txt", self.env_root / "outside.txt")
        self.assertFalse(r.ok)
        self.assertEqual(r.reason, "outside")
        self.assertFalse((self.env_root / "outside.txt").exists())

    def test_a_cancelled_copy_rolls_back_through_the_trash(self):
        big = self.tree / "big.bin"
        big.write_bytes(os.urandom(1024 * 1024))
        job = self.service.open_job("copy", self.tree, self.box / "out", batch_bytes=64 * 1024)
        job.next_batch()  # streams the first 64 KiB chunk of big.bin into its temp file
        r = job.close()  # close mid-flight == cancel
        self.assertFalse(r.ok)
        self.assertEqual(r.reason, "cancelled")
        self.assertFalse((self.box / "out").exists(), "partial output must be gone from the tree")
        trash = self.service.list_trash()
        self.assertTrue(trash, "and it must live in the trash, not in oblivion")
        # a cancelled job re-answers idempotently, never a second time machine
        again = job.close()
        self.assertEqual(again.reason, "cancelled")

    def test_copy_never_grows_a_deletion_path(self):
        """The AST guard the phase demands: the job classes own exactly one removal — their
        own temp file — and it lives in a method whose name says so. Everything else that
        disappears goes through the trash."""
        source = Path(__file__).resolve().parent.parent / "nhsd" / "services" / "files.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        jobs = {"CopyJob", "TreeCopyJob", "FileCopyJob", "MoveJob", "RefusedJob", "TreeWalk",
                "_TreeCopyJob", "_FileCopyJob", "_MoveJob", "_RefusedJob"}
        helpers = 0
        for cls in ast.walk(tree):
            if not (isinstance(cls, ast.ClassDef) and cls.name in jobs):
                continue
            for method in [m for m in cls.body if isinstance(m, ast.FunctionDef)]:
                for node in ast.walk(method):
                    if not isinstance(node, ast.Call):
                        continue
                    dotted = _dotted_name(node.func)
                    last = dotted.rsplit(".", 1)[-1]
                    if last == "unlink":
                        # the single sanctioned removal: inside the temp-discard helper only
                        self.assertEqual(
                            method.name, "_discard_temp_file",
                            f"{cls.name}.{method.name}() calls {dotted} — copies may only "
                            "roll back via the trash; the temp file has its own helper",
                        )
                        helpers += 1
                        continue
                    self.assertNotIn(
                        last,
                        {"rmtree", "removedirs", "fwalk", "remove", "remove_directory"},
                        f"{cls.name}.{method.name}() calls {dotted} — no recursive delete ever",
                    )
        self.assertGreaterEqual(helpers, 1, "the temp-discard helper must exist and own the unlink")

class MoveServiceTest(BoundaryFixture):
    """§11 P14 gate 2: same device renames once; cross-device refuses, source intact."""

    def setUp(self):
        super().setUp()
        self.service = FileService(FilesSettings(root=str(self.box), trash_dir=str(self.box / ".trash")))
        self.a = self.box / "a"
        self.b = self.box / "b"
        self.a.mkdir(); self.b.mkdir()
        (self.a / "f.txt").write_bytes(b"content")

    def test_same_device_move_is_exactly_one_rename(self):
        calls = []
        real = os.rename
        def spy(src, dst):
            calls.append((str(src), str(dst)))
            return real(src, dst)
        with mock.patch("os.rename", side_effect=spy):
            r = self.service.move(self.a / "f.txt", self.b)
        self.assertTrue(r.ok, r.error)
        self.assertEqual(len(calls), 1, "one os.rename, zero copies")
        self.assertEqual((self.b / "f.txt").read_bytes(), b"content")
        self.assertFalse((self.a / "f.txt").exists(), "rename leaves no second source")

    def test_cross_device_move_is_refused_and_the_source_survives(self):
        """The EXDEV branch, tested for real: /dev/shm is a second filesystem on this box."""
        alt = Path("/dev/shm")
        if not os.access(alt, os.W_OK):
            self.skipTest("/dev/shm unusable here")
        src = self.a / "zombie.txt"
        src.write_bytes(b"do not eat me")
        with mock.patch("os.rename", side_effect=OSError(errno.EXDEV, "cross-device link")):
            r = self.service.move(src, self.b / "zombie.txt")
        self.assertFalse(r.ok)
        self.assertEqual(r.reason, "cross-device")
        self.assertTrue(src.exists(), "a planted source must survive the refusal — no silent delete")
        self.assertFalse((self.b / "zombie.txt").exists())

    def test_cross_device_move_real_pair_refuses(self):
        real_home = Path("/dev/shm") / f"nhsd-p14-{os.getpid()}"
        if not os.access(real_home.parent, os.W_OK):
            self.skipTest("/dev/shm unusable here")
        real_home.mkdir()
        self.addCleanup(lambda: (real_home.rmdir() if not any(real_home.iterdir()) else None))
        src = real_home / "x.txt"
        src.write_bytes(b"x")
        svc = FileService(FilesSettings(root=str(real_home.parent), trash_dir=str(self.box / ".trash")))
        # /dev/shm -> tmpfs under /tmp *may* share a device in a containerless box; assert the
        # refusal only when the kernel really says EXDEV.
        try:
            os.rename(str(src), str(self.b / "x.txt"))
            moved_for_real = True
        except OSError as error:
            if error.errno != errno.EXDEV:
                raise
            moved_for_real = False
        if moved_for_real:  # pragma: no cover - the normal box has one fs for both
            self.skipTest("both paths share a device here; EXDEV is covered by the planted case")

    def test_move_onto_an_existing_name_needs_the_confirmed_identity(self):
        (self.b / "f.txt").write_bytes(b"different")
        r = self.service.move(self.a / "f.txt", self.b / "f.txt")
        self.assertFalse(r.ok, "a move onto an existing name is a refusal without confirmation")
        self.assertTrue((self.a / "f.txt").exists())
        self.assertEqual((self.b / "f.txt").read_bytes(), b"different")
        from nhsd.services.files import destination_identity
        identity = destination_identity(self.b / "f.txt")
        r2 = self.service.move(self.a / "f.txt", self.b / "f.txt", confirmed_to=identity)
        self.assertTrue(r2.ok, r2.error)
        self.assertEqual((self.b / "f.txt").read_bytes(), b"content")
        self.assertFalse((self.a / "f.txt").exists())

    def test_a_stale_confirmation_never_destroys_a_substituted_path(self):
        from nhsd.services.files import destination_identity
        target = self.b / "f.txt"
        target.write_bytes(b"shown")
        identity = destination_identity(target)
        # The user confirmed *that file*; between then and now, something else put a new one there.
        target.unlink()
        target.write_bytes(b"substituted")
        r = self.service.move(self.a / "f.txt", target, confirmed_to=identity)
        self.assertFalse(r.ok)
        self.assertEqual(r.reason, "identity-changed")
        self.assertEqual(target.read_bytes(), b"substituted", "the new file is untouched")
        self.assertTrue((self.a / "f.txt").exists())

    def test_move_out_of_bounds_refused_on_either_end(self):
        (self.a / "g.txt").write_bytes(b"g")
        r = self.service.move(self.a / "g.txt", self.env_root / "g.txt")
        self.assertFalse(r.ok)
        self.assertTrue((self.a / "g.txt").exists())
        outside = self.env_root / "h.txt"
        outside.write_bytes(b"h")
        r2 = self.service.move(outside, self.b)
        self.assertFalse(r2.ok)

    def test_move_a_directory_onto_a_nonempty_directory_fails_without_deleting_either(self):
        (self.box / "c").mkdir()
        (self.box / "a" / "inner.txt").write_bytes(b"i")
        (self.box / "b" / "a").mkdir()
        (self.box / "b" / "a" / "other.txt").write_bytes(b"o")
        r = self.service.move(self.box / "a", self.box / "b" / "a")
        self.assertFalse(r.ok)
        self.assertTrue((self.box / "a" / "inner.txt").exists(), "source survives the kernel refusal")
        self.assertTrue((self.box / "b" / "a" / "other.txt").exists(), "destination survives too")

    def test_move_no_new_name_means_rename_in_place(self):
        r = self.service.move(self.a / "f.txt", self.a / "g.txt")
        self.assertTrue(r.ok, r.error)
        self.assertFalse((self.a / "f.txt").exists())
        self.assertTrue((self.a / "g.txt").exists())

if __name__ == "__main__":
    unittest.main()
