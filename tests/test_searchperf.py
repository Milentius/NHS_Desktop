"""§11 P15 gate 1 + 2 — the 100,000-path cold index and the warm-query latency budget.

Performance is the *acceptance*, not a benchmark: every number below is a recorded budget
that can fail, measured on this aarch64 SBC (8 GB, Python 3.13.5, Textual 8.2.8), against a
deterministic fixture tree under `/tmp` — which on this box **is** tmpfs (`stat -f /tmp`
says so; the §11 P15 "tmpfs where possible" condition is met, not assumed).

The three gates, and their paired control:

* **cold index**: a real `SearchView` mounts and walks a 100,000-path tree in the background.
  The wall time must land inside `COLD_BUDGET_SECONDS`; the event loop's p95 reaction
  overshoot must stay under Textual's own `SLOW_THRESHOLD` (500 ms) *while the walk runs*
  (the workspace/copy gate's sampler, reused); the indexed count must equal 100,000 (the
  test cannot pass by doing nothing); peak-RSS growth is recorded and bounded; the cache
  file's size is bounded; the on-screen table stays one page.
* **the paired control**: the same walk driven *on the event loop* — the whole tree in one
  synchronous call, the exact mistake §8 forbids — and the *same* p95 boundary must now be
  blown by the same sampler. "A gate that cannot fail is not a gate" (§11 P15's own words).
* **warm queries**: against the populated 100k index, a battery of queries runs the real
  two-stage path (bounded `LIKE` subsequence pre-filter through the expression index, then
  chunked `textual.fuzzy` ranking, page-bounded) and the per-query wall-clock p95 must stay
  inside `WARM_QUERY_BUDGET_MS`. Correctness is asserted in the same test, so a fast wrong
  answer fails.

RSS method: `resource.getrusage(RUSAGE_SELF).ru_maxrss` (KiB, process peak, Linux) read
before and after — the same measurement the service records into `meta.build_rss_kb` per
build, which is what the delivered note quotes.

The budgets were *set* from measurements on this box (recorded in
`architecture/15-global-search-index.md` §gate) with honest headroom; they are `assertLess`,
not print statements. Re-tightening one is a decision, not a drift.
"""

from __future__ import annotations

import asyncio
import os
import resource
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from textual.app import App
from textual.constants import SLOW_THRESHOLD
from textual.widgets import DataTable

from nhsd.apps.search.view import SearchView
from nhsd.services.files import FileService
from nhsd.services.search import READY, SearchService
from nhsd.settings import FilesSettings, SearchSettings
from tests.helpers import wait_until

# -- the recorded budgets (measured on this box; see module docstring) ----------------------
#
# Measured 2026-10-11 on this SBC (aarch64, 8 cores, 8 GB, tmpfs /tmp, Python 3.13.5):
#   cold 100k through the view: 6.79 s wall, p95 loop overshoot 11.5 ms, peak-RSS +7.6 MiB,
#     db file 59.5 MB, 101 worker hops.
#   service-level build (warm gate setup): 3.29 s.
#   warm battery (8 queries × 3): median 62 ms, p95 206 ms (worst: subsequence-heavy
#     queries that double-rank name+path).
# Budgets sit at a documented multiple of those: big enough that suite-load variance cannot
# trip them, small enough that a design regression (a synchronous full-tree walk, or
# ranking every row instead of the candidate ceiling) fails them by orders of magnitude.
#
# NOTE the units: `textual.constants.SLOW_THRESHOLD` is **milliseconds** (500.0) — the
# drifts sampled below are milliseconds too. `tests/test_filemanager.py` defines its own
# 0.5-second copy of the same boundary; do not confuse the two.

COLD_BUDGET_SECONDS = 30.0     # cold-index wall clock for 100,000 paths through the view.
                               # Measured on this box across repeated runs: 6.8–15.0 s
                               # (the spread is thermal load after sustained benchmarking);
                               # 30 s is ~2× the worst run and still fails by minutes any
                               # regression that removes the per-hop commit batching or the
                               # threading (per-row fsync on this storage costs minutes),
                               # while the design-regression nets stay in the other asserts
                               # (hop count > 10, p95 < 500 ms, RSS growth bounded).
COLD_RESPONSE_P95_MS = SLOW_THRESHOLD  # Textual's own slow-callback boundary, in ms (500)
WARM_QUERY_BUDGET_MS = 400.0   # per-query p95 against the warm 100k index (median was 62)
RSS_GROWTH_BUDGET_KIB = 120 * 1024   # process peak growth across the whole cold walk
DB_BUDGET_BYTES = 96 * 1024 * 1024   # the disposable cache file for 100k rows

ENTRIES = 100_000
DIRS = 100
FILES_PER_DIR = 999  # 100 dirs × (999 files + 1 notes.md) − 1 overlap... exact count below.


def exact_path_count() -> int:
    """dirs + files, computed from the shape so the fixture and the assertion share one truth."""
    return DIRS + DIRS * (FILES_PER_DIR - 1) + DIRS  # dir-XXXX, file-*.txt ×(FILES_PER_DIR−1), notes.md ×DIRS


def rss_kib() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


class Search100kFixture(unittest.IsolatedAsyncioTestCase):
    """One shared 100k tree; each test gets a clean cache directory inside it."""

    size = (100, 30)

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="nhsd-p15-100k-")
        cls.home = Path(cls._tmp.name)
        cls.box = cls.home / "box"
        started = time.monotonic()
        cls.box.mkdir()
        # Deterministic shape: `dir-0000 … dir-0099`, each with `file-000000.txt …` (6-digit
        # indices, shared letters and punctuation) plus a `notes.md` — so every query below
        # faces real ranking competition at scale, not a friendly tree.
        for d in range(DIRS):
            directory = cls.box / f"dir-{d:04d}"
            directory.mkdir()
            for f in range(FILES_PER_DIR - 1):
                index = d * (FILES_PER_DIR - 1) + f
                (directory / f"file-{index:06d}.txt").touch()
            (directory / "notes.md").touch()
        cls.created_in = time.monotonic() - started
        cls.total_paths = exact_path_count()
        assert cls.total_paths == ENTRIES, f"fixture shape must be exactly {ENTRIES:,} paths"
        if cls.created_in > 120:
            raise AssertionError("fixture creation exceeded 120s — the box is not behaving")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def make_service(self, name: str) -> SearchService:
        cache = self.home / f"cache-{name}"
        patcher = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache)})
        patcher.start()
        self.addCleanup(patcher.stop)
        settings = SearchSettings(roots=str(self.box), max_entries=200_000, candidates=2000)
        files = FilesSettings(root=str(self.box), scan_batch=1000, watch_seconds=1.5)
        return SearchService(settings, FileService(files))


class SearchApp(App[None]):
    ENABLE_COMMAND_PALETTE = False

    def __init__(self, view: SearchView) -> None:
        super().__init__()
        self.view = view

    def compose(self):
        yield self.view


class BareApp(App[None]):
    """No view, so the control's loop-blocking walk is the *only* thing the sampler sees."""

    ENABLE_COMMAND_PALETTE = False


class ColdIndexGate(Search100kFixture):
    async def test_cold_index_of_100k_paths_is_built_in_background_inside_budget(self):
        service = self.make_service("cold")
        self.addCleanup(service.reset)
        view = SearchView(service)
        app = SearchApp(view)
        rss_before = rss_kib()
        started = time.monotonic()

        def done() -> bool:
            return view.status is not None and view.status.state in (READY, "truncated", "partial")

        async with app.run_test(size=self.size) as pilot:
            # 10 ms sampler running *while* the walk runs — overshoot, not elapsed (§8).
            drift: list[float] = []
            interval = 0.01
            due = time.perf_counter() + interval

            def tick() -> None:
                nonlocal due
                now = time.perf_counter()
                drift.append(max(0.0, (now - due) * 1000.0))
                due = now + interval

            timer = pilot.app.set_interval(interval, tick, name="p15-cold-sampler")
            settled = await wait_until(done, pilot, timeout=COLD_BUDGET_SECONDS)
            timer.stop()
            wall = time.monotonic() - started
            self.assertTrue(settled, "the 100k index never completed inside the cold budget")
            table_rows = view.query_one(DataTable).row_count
            state = view.status.state
        rss_after = rss_kib()

        # 1. The gate measured the real work — it cannot pass by doing nothing.
        conn = sqlite3.connect(service.index_path)
        try:
            count = conn.execute("SELECT count(*) FROM entries").fetchone()[0]
            size = os.path.getsize(service.index_path)
        finally:
            conn.close()
        self.assertEqual(count, ENTRIES, "every configured path must be indexed — none fewer")
        self.assertEqual(state, READY, "a full walk of a tree under the ceiling is ready, not capped")
        self.assertGreater(view.build_ticks, 10, "a 100k walk is a walk of hops, never one call")

        # 2. Wall time against the recorded budget (this box, tmpfs, real SQLite writes).
        self.assertLess(
            wall, COLD_BUDGET_SECONDS,
            f"cold index took {wall:.1f}s vs budget {COLD_BUDGET_SECONDS}s",
        )

        # 3. Responsiveness while it ran: p95 of loop overshoot under Textual's own boundary.
        drift.sort()
        self.assertGreater(len(drift), 20, "too few samples to say anything about p95")
        p95 = drift[min(len(drift) - 1, int(len(drift) * 0.95))]
        self.assertLess(
            p95, COLD_RESPONSE_P95_MS,
            f"p95 reaction {p95:.0f} ms while 100k paths were indexed (§8 gate)",
        )

        # 4. Bounded resources: recorded peak-RSS growth and the cache file's size.
        growth = rss_after - rss_before
        self.assertLess(
            growth, RSS_GROWTH_BUDGET_KIB,
            f"peak RSS grew {growth:,} KiB across the cold walk (§8 unbounded-memory gate)",
        )
        self.assertLess(size, DB_BUDGET_BYTES, f"the cache file grew {size / 1e6:.1f} MB")

        # 5. The view stayed bounded and interactive throughout (never one widget per hit).
        self.assertLessEqual(table_rows, view.page_rows, f"{table_rows} rows materialised (§8)")
        print(
            f"\nnhsd.search cold gate: {ENTRIES:,} paths in {wall:.2f}s "
            f"(budget {COLD_BUDGET_SECONDS}s), p95 loop overshoot {p95:.1f} ms (budget {COLD_RESPONSE_P95_MS:.0f} ms), "
            f"peak RSS +{growth:,} KiB (budget {RSS_GROWTH_BUDGET_KIB:,} KiB), "
            f"db {size/1e6:.1f} MB (budget {DB_BUDGET_BYTES/1e6:.0f} MB), hops {view.build_ticks}"
        )

    async def test_paired_control_a_blocking_build_does_blow_the_p95_gate(self):
        """A gate that cannot fail is not a gate. The same 100k walk performed the way §8
        forbids — synchronously, on the event loop, in one call — must blow the *same*
        boundary the real build stays under, measured by the *same* sampler. If this control
        ever passes quietly, the p95 assertion above measures nothing."""
        service = self.make_service("control")
        self.addCleanup(service.reset)
        app = BareApp()
        drift: list[float] = []
        interval = 0.01
        async with app.run_test(size=self.size) as pilot:
            due = time.perf_counter() + interval

            def tick() -> None:
                nonlocal due
                now = time.perf_counter()
                drift.append(max(0.0, (now - due) * 1000.0))
                due = now + interval

            timer = pilot.app.set_interval(interval, tick, name="p15-control-sampler")
            await pilot.pause(0.3)  # let the sampler prove it ticks when the loop is free
            # First hop off-thread so the plan reads are honest; then the bug on purpose:
            plan = await asyncio.to_thread(service.plan)
            root = plan.builds[0]
            build = await asyncio.to_thread(service.start_build, root)
            try:
                build.next_batch(ENTRIES)  # one hop = the whole tree, ON the loop
            finally:
                build.close()
            await asyncio.to_thread(service.finish_build, root, build)
            await pilot.pause(0.3)
            timer.stop()
        conn = sqlite3.connect(service.index_path)
        try:
            count = conn.execute("SELECT count(*) FROM entries").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, ENTRIES, "the control must do the same work the real gate does")
        self.assertGreater(len(drift), 10, "the sampler must have been live across the stall")
        worst = max(drift)
        self.assertGreater(
            worst, COLD_RESPONSE_P95_MS,
            "the control build (on the loop) must exceed the boundary the threaded build stays "
            "under — otherwise the cold gate's p95 assertion means nothing",
        )


class WarmQueryGate(Search100kFixture):
    """§11 P15 gate 2: latency measured against the warm 100k index, correctness included.

    Query type: `textual.fuzzy` ranking over SQLite `LIKE` subsequence candidates
    (`search.candidates` cap, expression-index ordering, `LIMIT candidates+1`); timing
    method: wall clock per query around the full hop sequence, best-of-3 batteries; result
    limit: `search.candidates`, then `search.page_rows` per page at the view.
    """

    queries = (
        "file000123",   # name-shaped subsequence (the digits the user half-remembers)
        "f0n1s",        # pure scattered subsequence
        "d012",         # short prefix-ish across many dirs
        "notes.md",     # a real name 100 dirs carry — ranking competition at scale
        "dir0",         # directory-name subsequence
        "dbtm",         # letters scattered across path components
        "txt",          # an extension — matches everything; the candidate bound earns its keep
        "ünïcodé-none", # unicode query, zero results, must still be cheap and correct
    )

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cache = cls.home / "cache-warm"
        cls._env = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache)})
        cls._env.start()
        cls.service = SearchService(
            SearchSettings(roots=str(cls.box), max_entries=200_000, candidates=2000),
            FileService(FilesSettings(root=str(cls.box), scan_batch=2000)),
        )
        plan = cls.service.plan()
        build = cls.service.start_build(plan.builds[0])
        started = time.monotonic()
        try:
            while not build.exhausted:
                batch = build.next_batch(2000)
                if batch.error:
                    raise AssertionError(batch.error)
        finally:
            build.close()
        cls.warm_build_seconds = time.monotonic() - started
        cls.warm_status = cls.service.finish_build(plan.builds[0], build)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.service.reset()
        cls._env.stop()
        super().tearDownClass()

    def test_warm_index_is_the_real_size(self):
        self.assertEqual(self.warm_status.state, READY)
        self.assertEqual(self.warm_status.entries, ENTRIES)
        self.assertLess(self.warm_build_seconds, COLD_BUDGET_SECONDS,
                        "service-level build shares the cold budget too")

    def test_query_battery_latency_p95_and_correctness(self):
        # Timing with collections quiesced — the established method INSIDE THIS FILE: the
        # sibling `test_warm_query_over_ssh_shape_single_hops_stay_small` records why (a gen-2
        # collection of the process-wide suite heap costs 400–600 ms on this box — helpers.py's
        # own measured note — and lands on whatever query is allocating; the full-suite runs of
        # 2026-11-30 failed THIS gate at p95 556/558 ms with medians unchanged, the same single-
        # pause signature that gate saw at 397–400 ms before its quiesce). A GC pause is not a
        # search regression and no search budget can bound it; with collections held the sample
        # set measures `search_sync` itself, and a genuinely slower search still trips the same
        # unchanged 400 ms budget on the median-dominated samples. Restored in `finally` plus one
        # collect so the next test inherits a tidy heap — the sibling's contract, verbatim.
        import gc

        timings: list[float] = []
        gc.disable()
        try:
            for _repeat in range(3):
                for text in self.queries:
                    started = time.perf_counter()
                    batch = self.service.search_sync(text)
                    timings.append((time.perf_counter() - started) * 1000.0)
                    self.assertTrue(batch.done)
                    self.assertLessEqual(len(batch.ranked), self.service.settings.candidates)
                    if text == "file000123":
                        paths = [row.path for row in batch.ranked]
                        wanted = str(self.box / "dir-0000" / "file-000123.txt")
                        self.assertIn(wanted, paths, "the remembered file must come back from 100k")
                        self.assertLess(paths.index(wanted), 10,
                                        "…and near the top, not buried by noise")
                    if text == "notes.md":
                        names = [row.display for row in batch.ranked[:20]]
                        self.assertTrue(names and all(n == "notes.md" for n in names),
                                        "name matches outrank path noise (§11 P15 ranking)")
                    if text == "ünïcodé-none":
                        self.assertEqual(batch.ranked, (), "no results is an answer, not an error")
        finally:
            gc.enable()
            gc.collect()
        timings.sort()
        self.assertGreaterEqual(len(timings), len(self.queries) * 3)
        p95 = timings[min(len(timings) - 1, int(len(timings) * 0.95))]
        median = timings[len(timings) // 2]
        self.assertLess(
            p95, WARM_QUERY_BUDGET_MS,
            f"warm query p95 {p95:.0f} ms against 100k paths vs budget {WARM_QUERY_BUDGET_MS:.0f} ms",
        )
        print(
            f"\nnhsd.search warm gate: {len(timings)} queries over the 100k index — "
            f"median {median:.0f} ms, p95 {p95:.0f} ms (budget {WARM_QUERY_BUDGET_MS:.0f} ms), "
            f"build for context {self.warm_build_seconds:.2f}s"
        )

    def test_candidate_bound_caps_the_work_not_just_the_page(self):
        """A query matching all 100k rows must still *fetch* only the candidate ceiling —
        measured against the no-bound alternative (a full fetch) by the wall time itself."""
        original = self.service.settings.candidates
        self.service.settings.candidates = 300
        try:
            started = time.perf_counter()
            batch = self.service.search_sync("txt")
            elapsed = (time.perf_counter() - started) * 1000.0
            self.assertTrue(batch.capped, "100k matches > 300 candidates, and the batch must say so")
            self.assertLessEqual(len(batch.ranked), 300)
            self.assertLess(elapsed, WARM_QUERY_BUDGET_MS,
                             "ranking the ceiling is the bound working, not the widget hiding")
        finally:
            self.service.settings.candidates = original

    def test_warm_query_over_ssh_shape_single_hops_stay_small(self):
        """No *individual* hop may be unbounded either, and the hop STRUCTURE must be real:
        a full-ceiling query ranks in `ceil(candidates / RANK_CHUNK)` chunks, never one.

        Measured with collections quiesced: rank chunks 0.4–25 ms, fetch hop 8–60 ms. Why
        the quiesce belongs to the *method*: under full-suite load a gen-2 collection of the
        process-wide heap (other modules' objects included) costs ~400 ms and lands on
        whatever operation happens to be allocating — it failed this gate twice at 397–400 ms
        with ranking itself measurably unchanged. A GC pause is not a P15 design property and
        cannot be bounded by a P15 budget, so the timing runs with collections held (restored
        in `finally`, plus one `gc.collect()` so the suite's next test inherits a tidy heap);
        the chunking — the thing that actually can regress — is asserted *structurally*: if it
        were removed, the hop-count equality fails on any machine at any load, noise-free.
        """
        import gc

        from nhsd.services.search import RANK_CHUNK
        rank_hops: list[float] = []
        gc.disable()
        try:
            for text in ("dbtm", "txt", "dir0"):
                walk = self.service.query(text)
                hops = 0
                fetch_saw = False
                try:
                    while True:
                        is_fetch_hop = walk.total_candidates == 0 and walk.fetch_ms == 0.0
                        started = time.perf_counter()
                        batch = walk.next_batch()
                        elapsed = (time.perf_counter() - started) * 1000.0
                        if not is_fetch_hop:
                            rank_hops.append(elapsed)
                        else:
                            fetch_saw = True
                            self.assertLess(elapsed, WARM_QUERY_BUDGET_MS,
                                            f"the fetch hop alone for {text!r}")
                        hops += 1
                        if batch.done or batch.error:
                            break
                finally:
                    walk.close()
                self.assertTrue(fetch_saw)
                if text == "txt":  # ceiling and chunking both visible on an everywhere-match
                    self.assertGreaterEqual(batch.total_candidates, self.service.settings.candidates)
                    ranked_rows = min(batch.total_candidates, self.service.settings.candidates)
                    expected_rank_hops = -(-ranked_rows // RANK_CHUNK)
                    self.assertEqual(
                        hops - 1, expected_rank_hops,
                        "ranking must be spread over RANK_CHUNK-sized hops (§8) — one hop holding "
                        "the whole candidate set is exactly the freeze this gate exists to catch",
                    )
        finally:
            gc.enable()
            gc.collect()
        rank_hops.sort()
        self.assertGreaterEqual(len(rank_hops), 10)
        p95 = rank_hops[min(len(rank_hops) - 1, int(len(rank_hops) * 0.95))]
        self.assertLess(p95, 120.0,
                        f"p95 rank-chunk hop {p95:.0f} ms over the warm 100k index "
                        "(collections quiesced; measured 0.4–25 ms)")


if __name__ == "__main__":
    unittest.main()
