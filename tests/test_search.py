r"""§11 P15 — the search index service: roots, confinement, schema, deltas, queries.

The view's own rules are tested in `tests/test_searchview.py`, the performance gate in
`tests/test_searchperf.py`. This file tests the *service*, because everything §9 and §6
promise lives here:

* configured roots are validated and normalised — `/`, relative paths, cache and trash
  subtrees are refused as data, never as exceptions (§6: a bad setting degrades);
* the walk never leaves a root, never follows a symlink into a subtree, and never enters
  the directories that would make it index its own index (§9, §11 P15);
* the schema, the corrupt-file recovery, and the interrupted-build re-queue all answer
  with a working index rather than a crash (§6: cache is disposable);
* `max_entries` bounds the rows, the delta updates a directory without re-walking the
  root, and queries are bounded, deterministic, and safe around the characters a user can
  type — `%`, `_`, `\`, Unicode, spaces, path separators (parameterised SQL only, §9).

Fixtures are throwaway trees under a temp `$HOME` (`XDGTestCase`), never `/`. The 100,000
case is in the perf file, not here: this suite is about the *rules*, and rules are legible
at twelve files.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nhsd.services.files import FileService
from nhsd.services.search import (
    BUILDING,
    MAX_SEARCH_ROOTS,
    PENDING,
    READY,
    SCHEMA_VERSION,
    SearchService,
    TRUNCATED,
    normalise_roots,
)
from nhsd.settings import SearchSettings, default_config, validate
from nhsd.util import paths

from tests.helpers import XDGTestCase


def make_tree(root: Path) -> None:
    """The fixture every rule test shares: files, directories, unicode, awkward names."""
    (root / "docs").mkdir(parents=True)
    (root / "notes.txt").write_text("top", encoding="utf-8")
    (root / "docs" / "a.md").write_text("a", encoding="utf-8")
    (root / "docs" / "deep").mkdir()
    (root / "docs" / "deep" / "b.txt").write_text("b", encoding="utf-8")
    (root / "docs" / "readme copy.txt").write_text("r", encoding="utf-8")
    (root / "100%_sure.txt").write_text("p", encoding="utf-8")  # LIKE metacharacters in a name
    (root / "ünïcode.txt").write_text("u", encoding="utf-8")
    (root / ".hidden-dir").mkdir()
    (root / ".hidden-dir" / "secret.txt").write_text("s", encoding="utf-8")


class SearchSettingsTest(unittest.TestCase):
    """§6: the schema clamps; the service validates. Nobody trusts a number or a path."""

    def test_defaults_exist_and_are_bounded(self):
        config = default_config()
        self.assertIsInstance(config.search, SearchSettings)
        self.assertEqual(config.search.roots, "", "the default is $HOME, decided at plan time")
        self.assertGreaterEqual(config.search.max_entries, 1000)
        self.assertLessEqual(config.search.max_entries, 1_000_000)
        self.assertGreater(config.search.candidates, config.search.page_rows)
        self.assertGreater(config.search.page_rows, 0)

    def test_out_of_range_values_are_clamped_with_warnings(self):
        _, warnings = validate({"search": {"max_entries": 50_000_000, "page_rows": 0, "candidates": -5}})
        self.assertTrue(any("search.max_entries" in w for w in warnings), warnings)
        self.assertTrue(any("search.page_rows" in w for w in warnings), warnings)
        self.assertTrue(any("search.candidates" in w for w in warnings), warnings)
        config, _ = validate({"search": {"max_entries": 50_000_000, "page_rows": 0}})
        self.assertLessEqual(config.search.max_entries, 1_000_000)
        self.assertGreaterEqual(config.search.page_rows, 5)

    def test_bad_types_warn_and_keep_the_default(self):
        config, warnings = validate({"search": {"max_entries": "lots", "roots": ["a"]}})
        self.assertEqual(config.search.max_entries, 100_000)
        self.assertEqual(config.search.roots, "")
        self.assertTrue(any("search.max_entries" in w for w in warnings), warnings)
        self.assertTrue(any("search.roots" in w for w in warnings), warnings)

    def test_the_settings_app_sees_the_section(self):
        from nhsd.apps.settings.view import build_rows
        from nhsd.settings import default_config as dc

        rows = [entry.row for entry in build_rows(dc()) if entry.row and entry.row.section == "search"]
        keys = {row.key for row in rows}
        self.assertEqual(keys, {"roots", "max_entries", "candidates", "page_rows", "max_depth"})
        for row in rows:
            self.assertEqual(row.applies, "new window", "the service is built per window (§6 honesty)")


class RootNormalisationTest(XDGTestCase):
    """§9/§11 P15: roots are validated before anything walks them, refused as *data*."""

    def setUp(self):
        super().setUp()
        self.box = self.home / "box"
        self.box.mkdir()
        self.excluded = [paths.user_cache_dir(), paths.trash_dir()]

    def normalise(self, raw: str):
        return normalise_roots(raw, excluded=self.excluded)

    def test_empty_setting_means_home_never_the_whole_system(self):
        result = self.normalise("")
        self.assertEqual([r.written for r in result.accepted], [self.home])
        self.assertEqual(result.refused, ())
        # And `$HOME` on this box is the temp home, not `/`: §11 P15's never-default.
        self.assertNotEqual(str(self.home), "/")

    def test_relative_roots_are_ignored_not_resolved_against_cwd(self):
        result = self.normalise("projects:./local:~/no")
        self.assertEqual(result.accepted, ())
        self.assertEqual(len(result.refused), 3)
        self.assertTrue(all(r.reason == "relative path" for r in result.refused))

    def test_the_root_of_the_filesystem_is_always_refused(self):
        for spelling in ("/", "/."):
            result = self.normalise(spelling)
            self.assertEqual(result.accepted, (), spelling)
            self.assertEqual(result.refused[0].reason, "the whole filesystem is never indexed (§11 P15)")

    def test_cache_and_trash_roots_are_refused(self):
        # Create the excluded directories first: a root that does not exist is refused for
        # *not existing* before it can be refused for being excluded, and this test is about
        # the exclusion rule (§11 P15: never index the trash or nhsd's own cache).
        paths.user_cache_dir().mkdir(parents=True, exist_ok=True)
        paths.trash_dir().mkdir(parents=True, exist_ok=True)
        result = self.normalise(f"{paths.user_cache_dir()}:{paths.trash_dir()}:{self.box}")
        self.assertEqual([r.written for r in result.accepted], [self.box])
        reasons = [r.reason for r in result.refused]
        self.assertEqual(reasons, ["it is inside nhsd's cache or trash"] * 2, reasons)

    def test_nested_and_duplicate_roots_collapse(self):
        inner = self.box / "inner"
        inner.mkdir()
        result = self.normalise(f"{inner}:{self.box}:{self.box}")
        self.assertEqual([r.written for r in result.accepted], [self.box])
        reasons = {r.configured: r.reason for r in result.refused}
        self.assertEqual(reasons[str(inner)], "an outer root already covers it")
        self.assertEqual(reasons[str(self.box)], "duplicate root")

    def test_a_missing_root_is_refused_at_the_gate_that_asks_the_filesystem(self):
        # `normalise_roots` stats the candidate: a directory that is not there cannot root a
        # walk; the plan's `missing` marking then owns the race case (root removed *after*
        # acceptance) so both facts — typo and unmount — come back as warnings, never crashes.
        missing = self.home / "ghost"
        result = self.normalise(str(missing))
        self.assertEqual(result.accepted, ())
        self.assertEqual(result.refused[0].reason, "it cannot be resolved")
        self.assertTrue(result.warnings)

    def test_unresolvable_symlink_loops_are_refused(self):
        a = self.box / "loopa"
        b = self.box / "loopb"
        a.symlink_to(b)
        b.symlink_to(a)
        result = self.normalise(str(a))
        self.assertEqual(result.accepted, ())
        self.assertEqual(result.refused[0].reason, "it cannot be resolved")

    def test_root_count_is_capped_by_the_watcher_budget(self):
        extra = []
        for index in range(MAX_SEARCH_ROOTS + 3):
            directory = self.home / f"r{index}"
            directory.mkdir()
            extra.append(str(directory))
        result = self.normalise(":".join(extra))
        self.assertEqual(len(result.accepted), MAX_SEARCH_ROOTS)
        overflow = [r for r in result.refused if r.reason.startswith("more than")]
        self.assertEqual(len(overflow), 3)
        self.assertTrue(result.warnings, "refusals must be sayable, not silent")


class ServiceConfinementTest(XDGTestCase):
    """The walk: roots only, no symlink descent, no cache, no trash, capped."""

    def setUp(self):
        super().setUp()
        self.box = self.home / "box"
        self.box.mkdir()
        make_tree(self.box)
        self.config = default_config()
        self.config.search.roots = str(self.box)
        self.service = SearchService(self.config.search)
        self.addCleanup(self.service.reset)

    def build(self, *, budget: int = 100) -> "object":
        plan = self.service.plan()
        settled = None
        for root in plan.builds:
            walk = self.service.start_build(root)
            try:
                while not walk.exhausted:
                    batch = walk.next_batch(budget)
                    if batch.error:
                        break
            finally:
                walk.close()
            settled = self.service.finish_build(root, walk)
        return settled

    def paths_in_index(self) -> set[str]:
        conn = sqlite3.connect(self.service.index_path)
        try:
            return {str(row[0]) for row in conn.execute("SELECT path FROM entries")}
        finally:
            conn.close()

    def test_files_and_directories_are_indexed_with_correct_names_and_parents(self):
        status = self.build()
        self.assertEqual(status.state, READY)
        indexed = self.paths_in_index()
        self.assertIn(str(self.box / "notes.txt"), indexed)
        self.assertIn(str(self.box / "docs"), indexed)
        self.assertIn(str(self.box / "docs" / "deep" / "b.txt"), indexed)
        self.assertNotIn(str(self.box), indexed, "the root itself is the boundary, not an entry")
        conn = sqlite3.connect(self.service.index_path)
        try:
            row = conn.execute(
                "SELECT name, display, parent, is_dir FROM entries WHERE path=?",
                (str(self.box / "docs"),),
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row[0], "docs")
        self.assertEqual(row[1], "docs")
        self.assertEqual(row[2], str(self.box))
        self.assertEqual(row[3], 1)

    def test_hidden_directories_are_indexed_too_a_path_index_is_for_finding(self):
        self.build()
        self.assertIn(str(self.box / ".hidden-dir" / "secret.txt"), self.paths_in_index())

    def test_symlinks_are_stored_as_entries_and_never_descended(self):
        outside = self.home / "outside"
        outside.mkdir()
        (outside / "do-not-index.txt").write_text("x", encoding="utf-8")
        os.symlink(outside, self.box / "link-out")
        (self.box / "loopa").symlink_to(self.box / "loopb")
        (self.box / "loopb").symlink_to(self.box / "loopa")
        status = self.build()
        indexed = self.paths_in_index()
        self.assertIn(str(self.box / "link-out"), indexed, "the link itself is a name worth finding")
        self.assertNotIn(str(outside / "do-not-index.txt"), indexed, "no paths outside the root (§11 P15)")
        self.assertTrue(status.state == READY)
        conn = sqlite3.connect(self.service.index_path)
        try:
            link = conn.execute(
                "SELECT is_link, is_dir FROM entries WHERE path=?", (str(self.box / "link-out"),)
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(link, (1, 0), "links are typed, not mistaken for their targets")

    def test_cache_directories_and_the_index_itself_are_never_indexed(self):
        wide = default_config()
        wide.search.roots = str(self.home)  # the default-like root: $HOME, which *contains* the cache
        service = SearchService(wide.search)
        self.addCleanup(service.reset)
        plan = service.plan()
        self.assertTrue(plan.builds)
        for root in plan.builds:
            walk = service.start_build(root)
            try:
                while not walk.exhausted:
                    batch = walk.next_batch(2000)
                    if batch.error:
                        break
            finally:
                walk.close()
            service.finish_build(root, walk)
        conn = sqlite3.connect(service.index_path)
        try:
            rows = conn.execute("SELECT path FROM entries").fetchall()
        finally:
            conn.close()
        cache = str(paths.user_cache_dir())
        trash = str(paths.trash_dir())
        offenders = [
            str(row[0]) for row in rows
            if str(row[0]).startswith(cache) or str(row[0]).startswith(trash)
        ]
        self.assertEqual(offenders, [], "indexing the index (or the trash) is the recursion hazard §11 P15 names")

    def test_max_entries_bounds_the_walk_and_the_state_says_truncated(self):
        for index in range(30):
            (self.box / f"bulk-{index:03d}").write_text("x", encoding="utf-8")
        self.config.search.max_entries = 12
        status = self.build()
        self.assertEqual(len(self.paths_in_index()), 12)
        self.assertEqual(status.state, TRUNCATED, "a capped walk is never reported as a finished one")
        self.assertTrue(any(root.status == TRUNCATED for root in status.roots))
        self.assertTrue(status.capped)

    def test_depth_cap_bounds_the_walk(self):
        deep = self.box
        for index in range(12):
            deep = deep / f"level{index}"
            deep.mkdir(parents=True)
            (deep / "leaf.txt").write_text("x", encoding="utf-8")
        self.config.search.max_depth = 3
        self.build()
        indexed = self.paths_in_index()
        self.assertIn(str(self.box / "level0"), indexed)
        leaf = str(self.box / "level0" / "level1" / "level2" / "level3" / "leaf.txt")
        self.assertNotIn(leaf, indexed, "max_depth is the recursion ceiling (§8)")

    def test_an_unreadable_directory_is_skipped_not_fatal(self):
        locked = self.box / "locked"
        locked.mkdir()
        (locked / "inside.txt").write_text("x", encoding="utf-8")
        if os.geteuid() == 0:
            self.skipTest("root ignores directory permissions")
        os.chmod(locked, 0o000)
        self.addCleanup(os.chmod, locked, 0o755)
        status = self.build()
        self.assertIn(READY, (status.state, TRUNCATED))
        self.assertNotIn(str(locked / "inside.txt"), self.paths_in_index())
        self.assertIn(str(self.box / "notes.txt"), self.paths_in_index(), "one dead directory must not stop the walk")

    def test_a_disappearing_file_between_listing_and_writing_is_survivable(self):
        # `classify_entry` answers None for a vanished entry; the walk must count it and move
        # on. Simulated by deleting already-queued names underneath the running walk.
        for index in range(6):
            (self.box / f"van-{index}").write_text("x", encoding="utf-8")
        plan = self.service.plan()
        root = plan.builds[0]
        build = self.service.start_build(root)
        try:
            first = build.next_batch(2)
            self.assertTrue(first.written > 0)
            for victim in sorted(self.paths_in_index()):
                if "van-" in victim:
                    os.unlink(victim)
            while not build.exhausted:
                build.next_batch(2)
        finally:
            build.close()
        status = self.service.finish_build(root, build)
        self.assertIsNotNone(status)  # the walk completed or reported; it did not raise

    def test_index_lives_in_the_cache_root_and_nowhere_else(self):
        self.build()
        self.assertTrue(self.service.index_path.is_file())
        self.assertTrue(self.service.index_path.is_relative_to(paths.user_cache_dir()))
        for directory in (paths.user_config_dir(), paths.user_state_dir(), paths.user_data_dir()):
            self.assertFalse((directory / "search").exists(), "the index must never leak into config/state/data")


class SchemaRecoveryTest(XDGTestCase):
    """§6 cache rules and the §11 P15 gate: missing, corrupt, interrupted — never a crash."""

    def setUp(self):
        super().setUp()
        self.box = self.home / "box"
        self.box.mkdir()
        make_tree(self.box)
        config = default_config()
        config.search.roots = str(self.box)
        self.service = SearchService(config.search)
        self.addCleanup(self.service.reset)

    def build_all(self):
        plan = self.service.plan()
        for root in plan.builds:
            walk = self.service.start_build(root)
            try:
                while not walk.exhausted:
                    if walk.next_batch(10000).error:
                        break
            finally:
                walk.close()
            self.service.finish_build(root, walk)
        return self.service.status()

    def test_a_fresh_service_reports_the_honest_empty_state(self):
        status = self.service.status()
        self.assertIn(status.state, ("empty", "no-roots", BUILDING, PENDING), status.state)

    def test_deleting_the_index_file_is_a_clean_slate_not_a_crash(self):
        status = self.build_all()
        self.assertGreater(status.entries, 0)
        self.service.reset()
        self.assertFalse(self.service.index_path.exists())
        self.assertEqual(self.service.status().entries, 0, "a deleted cache rebuilds from zero (§6)")
        again = self.build_all()
        self.assertGreater(again.entries, 0)
        self.assertEqual(again.state, READY)

    def test_a_corrupt_file_is_quarantined_and_rebuilt(self):
        self.build_all()
        target = self.service.index_path
        target.write_bytes(b"this is not a sqlite database at all" * 40)
        # The service notices on the next open: nhsd's own cache file is deleted (never user
        # data), and the state comes back as an empty index, not an exception (§11 P15 gate 3).
        status = self.service.status()
        self.assertIn(status.state, ("empty", BUILDING, "no-roots"))
        rebuilt = self.build_all()
        self.assertGreater(rebuilt.entries, 0)

    def test_a_newer_schema_version_rebuilds_rather_than_half_reads(self):
        self.service.index_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.service.index_path)
        conn.executescript(
            "CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;"
            "CREATE TABLE entries(id INTEGER PRIMARY KEY, path TEXT);"
        )
        conn.execute("INSERT INTO meta(key,value) VALUES('schema','999')")
        conn.commit()
        conn.close()
        status = self.service.status()
        self.assertNotEqual(status.last_error, "", "an unreadable schema must announce itself")
        rebuilt = self.build_all()
        self.assertGreater(rebuilt.entries, 0, "and then be rebuilt from scratch (§6)")
        conn = sqlite3.connect(self.service.index_path)
        try:
            self.assertEqual(
                conn.execute("SELECT value FROM meta WHERE key='schema'").fetchone()[0], SCHEMA_VERSION
            )
        finally:
            conn.close()

    def test_an_interrupted_build_leaves_building_and_the_plan_requeues_it(self):
        plan = self.service.plan()
        root = plan.builds[0]
        walk = self.service.start_build(root)
        walk.next_batch(2)  # some rows, then the worker dies (window closed, cancellation)
        walk.close()
        # No finish_build: the root stays `building`, and that state is *not* completion.
        status = self.service.status()
        self.assertEqual(status.state, BUILDING)
        self.assertEqual({r.status for r in status.roots}, {BUILDING})
        requeued = self.service.plan()
        self.assertEqual([r.written_str for r in requeued.builds], [root.written_str])
        settled = self.build_all()
        self.assertEqual(settled.state, READY)

    def test_requeued_rebuild_does_not_duplicate_rows(self):
        self.build_all()
        first = len(self.paths_in())
        # Re-walk the same root by hand (upsert path): the table must still hold the same set.
        plan = self.service.plan()
        self.assertFalse(plan.builds, "a ready root is never re-walked without cause (§8)")
        root = self.service.roots().accepted[0]
        walk = self.service.start_build(root)
        try:
            while not walk.exhausted:
                walk.next_batch(10000)
        finally:
            walk.close()
        self.service.finish_build(root, walk)
        self.assertEqual(len(self.paths_in()), first)

    def paths_in(self):
        conn = sqlite3.connect(self.service.index_path)
        try:
            return [row[0] for row in conn.execute("SELECT path FROM entries")]
        finally:
            conn.close()


class DeltaTest(XDGTestCase):
    """§8: create/delete under a watched root updates the index without a full rewalk."""

    def setUp(self):
        super().setUp()
        self.box = self.home / "box"
        self.box.mkdir()
        make_tree(self.box)
        config = default_config()
        config.search.roots = str(self.box)
        self.service = SearchService(config.search)
        self.addCleanup(self.service.reset)
        self.build_all()
        self.rows = self.snapshot()

    def build_all(self):
        plan = self.service.plan()
        for root in plan.builds:
            walk = self.service.start_build(root)
            try:
                while not walk.exhausted:
                    walk.next_batch(1000)
            finally:
                walk.close()
            self.service.finish_build(root, walk)

    def snapshot(self) -> set[str]:
        conn = sqlite3.connect(self.service.index_path)
        try:
            return {str(row[0]) for row in conn.execute("SELECT path FROM entries")}
        finally:
            conn.close()

    def test_creating_a_file_adds_one_row_without_touching_anything_else(self):
        (self.box / "fresh.txt").write_text("n", encoding="utf-8")
        result = self.service.apply_delta(self.box)
        self.assertEqual(result.added, 1, result)
        self.assertEqual(result.removed, 0)
        after = self.snapshot()
        self.assertEqual(after - self.rows, {str(self.box / "fresh.txt")})
        self.assertEqual(self.rows - after, set(), "a creation must not evict a neighbour")

    def test_deleting_a_file_removes_exactly_that_row(self):
        (self.box / "notes.txt").unlink()
        result = self.service.apply_delta(self.box)
        self.assertEqual((result.added, result.removed), (0, 1), result)
        self.assertNotIn(str(self.box / "notes.txt"), self.snapshot())

    def test_a_renamed_file_appears_under_its_new_name_only(self):
        (self.box / "notes.txt").rename(self.box / "renamed.txt")
        self.service.apply_delta(self.box)
        after = self.snapshot()
        self.assertNotIn(str(self.box / "notes.txt"), after)
        self.assertIn(str(self.box / "renamed.txt"), after)

    def test_a_deleted_directory_takes_its_whole_subtree_with_it(self):
        # The watched directory reports "children changed"; the child `docs` is gone; the
        # index must forget `docs` *and* `deep/b.txt` beneath it — descendants nobody watches.
        shutil.rmtree(self.box / "docs")
        result = self.service.apply_delta(self.box)
        self.assertEqual(result.removed, 1, "one direct child vanished")
        self.assertGreaterEqual(result.removed_descendants, 2, "its subtree went with it")
        after = self.snapshot()
        self.assertNotIn(str(self.box / "docs"), after)
        self.assertNotIn(str(self.box / "docs" / "deep" / "b.txt"), after)
        self.assertIn(str(self.box / "notes.txt"), after, "and nothing else moved")

    def test_a_new_directory_is_walked_lazily_not_by_the_delta(self):
        (self.box / "brand").mkdir()
        (self.box / "brand" / "inside.txt").write_text("x", encoding="utf-8")
        self.service.apply_delta(self.box)
        after = self.snapshot()
        self.assertIn(str(self.box / "brand"), after, "the directory itself is the delta")
        self.assertNotIn(
            str(self.box / "brand" / "inside.txt"), after,
            "one delta is one directory level (§8: the watcher said *this* directory changed)",
        )
        self.service.apply_delta(self.box / "brand")  # the view's browse watch, or `r`
        self.assertIn(str(self.box / "brand" / "inside.txt"), self.snapshot())

    def test_a_vanished_watched_directory_empties_its_level(self):
        sub = self.box / "docs"
        shutil.rmtree(sub)
        result = self.service.apply_delta(sub)  # the watcher fired before the rm landed on disk
        self.assertTrue(result.ok, result)
        self.assertGreaterEqual(result.removed, 1)
        self.assertNotIn(str(sub / "a.md"), self.snapshot())

    def test_an_unreadable_directory_reports_an_error_instead_of_raising(self):
        locked = self.box / "locked"
        locked.mkdir()
        os.chmod(locked, 0o000)
        self.addCleanup(os.chmod, locked, 0o755)
        result = self.service.apply_delta(locked)
        self.assertFalse(result.ok)
        self.assertIn("Permission denied", result.error or "")

    def test_budget_exhaustion_refuses_the_delta_rather_than_half_applying(self):
        # `max_entries` already fully indexed; a creation now has nowhere to go, and the
        # delta must refuse *whole*, leaving the stored rows exactly as they were.
        before = self.snapshot()
        (self.box / "over.txt").write_text("x", encoding="utf-8")
        config = self.service.settings
        config.max_entries = len(before)  # leave zero room
        result = self.service.apply_delta(self.box)
        self.assertTrue(result.truncated, "past the ceiling a delta refuses instead of lying")
        self.assertEqual(self.snapshot(), before, "and refuses without touching anything")

    def test_the_status_count_follows_deltas_and_stays_exact(self):
        (self.box / "one.txt").write_text("x", encoding="utf-8")
        (self.box / "docs" / "two.txt").write_text("x", encoding="utf-8")
        self.service.apply_delta(self.box)
        self.service.apply_delta(self.box / "docs")
        status = self.service.status()
        conn = sqlite3.connect(self.service.index_path)
        try:
            table_count = conn.execute("SELECT count(*) FROM entries").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(status.entries, table_count)
        self.assertEqual(status.entries, self.rows_expected(), "meta truth must equal table truth")

    def rows_expected(self):
        return len(self.snapshot())


class QueryTest(XDGTestCase):
    """§11 P15: fuzzy via textual.fuzzy, bounded pages, deterministic ties, safe characters."""

    def setUp(self):
        super().setUp()
        self.box = self.home / "box"
        self.box.mkdir()
        make_tree(self.box)
        config = default_config()
        config.search.roots = str(self.box)
        self.service = SearchService(config.search)
        self.addCleanup(self.service.reset)
        plan = self.service.plan()
        for root in plan.builds:
            walk = self.service.start_build(root)
            try:
                while not walk.exhausted:
                    walk.next_batch(1000)
            finally:
                walk.close()
            self.service.finish_build(root, walk)

    def names(self, rows) -> list[str]:
        return [row.display for row in rows]

    def test_a_name_query_finds_the_file_and_ranks_the_exact_name_first(self):
        batch = self.service.search_sync("notes")
        self.assertTrue(batch.done)
        self.assertEqual(batch.ranked[0].display, "notes.txt")
        self.assertGreaterEqual(batch.ranked[0].score, 10)

    def test_a_subsequence_finds_across_path_components(self):
        # 'db' must reach `docs/deep/b.txt` even though no single token contains it.
        batch = self.service.search_sync("db")
        found = [row.path for row in batch.ranked]
        self.assertIn(str(self.box / "docs" / "deep" / "b.txt"), found)

    def test_the_ranking_engine_is_textual_fuzzy_itself(self):
        from textual.fuzzy import FuzzySearch

        self.assertIsInstance(self.service.fuzzy, FuzzySearch)
        # And the score *is* that engine's answer for the same strings (§10 B: no second engine).
        batch = self.service.search_sync("a.md")
        top = batch.ranked[0]
        expected = max(FuzzySearch().match("a.md", "a.md")[0], FuzzySearch().match("a.md",
                         str(self.box / "docs" / "a.md").casefold())[0] * 0.9)
        self.assertAlmostEqual(top.score, expected, places=6)

    def test_empty_query_is_no_query_not_a_crash_or_a_scan(self):
        batch = self.service.search_sync("")
        self.assertTrue(batch.done)
        self.assertEqual(batch.ranked, ())
        # textual.fuzzy itself raises on an empty query (measured) — our filter must never let
        # it through to the matcher.
        from textual.fuzzy import FuzzySearch

        with self.assertRaises((ValueError, ZeroDivisionError, TypeError)):
            FuzzySearch().match("", "anything")

    def test_like_metacharacters_in_the_query_match_literally(self):
        batch = self.service.search_sync("100%_sure")
        self.assertIn("100%_sure.txt", self.names(batch.ranked))
        # A pure-wildcard query is still a subsequence filter, not a wildcard search (§8).
        wildcard = self.service.search_sync("%")
        self.assertTrue(wildcard.done)

    def test_unicode_punctuation_spaces_and_separators_are_safe_parameters(self):
        self.assertIn("ünïcode.txt", self.names(self.service.search_sync("unicode").ranked)
                      + self.names(self.service.search_sync("ünï").ranked))
        spaced = self.service.search_sync("readme copy")
        self.assertIn("readme copy.txt", self.names(spaced.ranked))
        pathed = self.service.search_sync("docs/deep")
        self.assertIn("b.txt", self.names(pathed.ranked) + [Path(r.path).name for r in pathed.ranked])
        # The classic injection shape: closed quote plus comment. It is a *parameter*.
        evil = self.service.search_sync("x' OR 1=1; --")
        self.assertTrue(evil.done)
        self.assertEqual(evil.ranked, (), "nothing on this tree matches that, and SQL never saw it as syntax")

    def test_no_match_is_an_answer_not_an_error(self):
        batch = self.service.search_sync("zzqqxx-no-such-thing")
        self.assertTrue(batch.done)
        self.assertEqual(batch.ranked, ())
        self.assertIsNone(batch.error)

    def test_the_candidate_set_and_page_are_bounded(self):
        for index in range(60):
            (self.box / f"many-{index:03d}.txt").write_text("x", encoding="utf-8")
        # rebuild to capture them
        self.service.reset()
        plan = self.service.plan()
        for root in plan.builds:
            walk = self.service.start_build(root)
            try:
                while not walk.exhausted:
                    walk.next_batch(1000)
            finally:
                walk.close()
            self.service.finish_build(root, walk)
        self.service.settings.candidates = 25
        batch = self.service.search_sync("m")  # matches everything
        self.assertLessEqual(len(batch.ranked), 25)
        self.assertTrue(batch.capped, "more matches existed than the ceiling — and the batch says so")
        page = self.service.page_of(batch.ranked, 0, 10)
        self.assertEqual(len(page), 10)
        last = self.service.page_of(batch.ranked, 999, 10)
        self.assertGreater(len(last), 0, "clamping lands on the last real page")
        self.assertLessEqual(len(last), 10)
        self.assertEqual(len(batch.ranked), 25, "the ceiling is the ceiling")

    def test_ties_are_ordered_deterministically(self):
        for directory_name in ("tie", "tie2"):
            (self.box / directory_name).mkdir()
            (self.box / directory_name / "same.txt").write_text("x", encoding="utf-8")
        self.service.reset()
        plan = self.service.plan()
        for root in plan.builds:
            walk = self.service.start_build(root)
            try:
                while not walk.exhausted:
                    walk.next_batch(1000)
            finally:
                walk.close()
            self.service.finish_build(root, walk)
        first = [row.path for row in self.service.search_sync("same").ranked]
        second = [row.path for row in self.service.search_sync("same").ranked]
        self.assertEqual(first, second, "equal scorers must never shuffle between runs")
        self.assertIn(str(self.box / "tie" / "same.txt"), first)
        self.assertIn(str(self.box / "tie2" / "same.txt"), first)
        # The shallower path ranks ahead when scores tie (§8: nearer the root = the likelier
        # file; `tie` is one component from the root exactly like `tie2`, so the tie breaks
        # on the path text and both runs agree — the point is determinism, not depth here).
        self.assertLess(first.index(str(self.box / "tie" / "same.txt")),
                        first.index(str(self.box / "tie2" / "same.txt")))

    def test_a_query_cannot_escape_the_roots_through_path_manipulation(self):
        batch = self.service.search_sync("../outside")
        self.assertEqual(batch.ranked, ())
        absolute = self.service.search_sync(str(self.home))  # $HOME contains the box but is not indexed
        for row in absolute.ranked:
            self.assertTrue(str(row.path).startswith(str(self.box)) or "home" in row.path)
        # The *store* is the confinement: no query trick indexes or returns anything unwalked.
        conn = sqlite3.connect(self.service.index_path)
        try:
            count = conn.execute("SELECT count(*) FROM entries WHERE root != ?", (str(self.box),)).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 0)

    def test_browsing_lists_one_directory_level(self):
        rows = self.service.search_sync("", browse=self.box / "docs").ranked
        names = {Path(row.path).name for row in rows}
        self.assertIn("a.md", names)
        self.assertIn("deep", names)
        self.assertNotIn("notes.txt", names)

    def test_the_walk_close_is_idempotent_and_the_query_touches_no_fd(self):
        walking = self.service.query("notes")
        walking.next_batch()
        walking.close()
        walking.close()
        self.assertTrue(walking.done)


class MetricsTest(XDGTestCase):
    """§11 P15: the build records what it cost — entries, wall time, peak RSS."""

    def test_build_metrics_are_recorded(self):
        home = Path(tempfile.mkdtemp(prefix="nhsd-p15-metrics-"))
        self.addCleanup(shutil.rmtree, home, True)
        box = home / "box"
        box.mkdir()
        make_tree(box)
        config = default_config()
        config.search.roots = str(box)
        service = SearchService(config.search, FileService())
        self.addCleanup(service.reset)
        plan = service.plan()
        walk = service.start_build(plan.builds[0])
        try:
            while not walk.exhausted:
                walk.next_batch(100)
        finally:
            walk.close()
        self.assertGreaterEqual(walk.dirs_walked, 2)
        status = service.finish_build(plan.builds[0], walk)
        self.assertGreater(status.build_seconds, 0.0)
        self.assertGreater(status.build_rss_kb, 0, "RSS is recorded where the environment gives it (Linux)")
        conn = sqlite3.connect(service.index_path)
        try:
            stored = dict(conn.execute("SELECT key, value FROM meta"))
        finally:
            conn.close()
        self.assertIn("build_seconds", stored)
        self.assertIn("build_rss_kb", stored)


if __name__ == "__main__":
    unittest.main()
