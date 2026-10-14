"""§11 P17 gate 2 — apt answers off the loop, bounded pages, and a control that can fail.

Everything here runs through the *real* door: `LauncherService` spawns a child, `AptService` waits on
it with its documented budget, the parse runs on a worker thread, and `PackagesView` paints one page.
The child is a `python -c` that replays a recorded capture — streamed in chunks, over a measured span
— which is what makes this a responsiveness gate rather than a re-run of `tests/test_apt.py`.

The gates, and their paired control:

* **a 10 000-row answer must not freeze the window.** While the query runs, a 10 ms sampler measures
  the event loop's *reaction overshoot* (the workspace, copy and search gates' own method). p95 stays
  under Textual's `SLOW_THRESHOLD` (500 ms); the wall time stays inside the recorded budget; the
  table holds exactly one page; the answer stays bounded by `MAX_ROWS`; and a keystroke pressed while
  the worker ran is delivered.
* **the paired control**: the *same* recorded child, awaited *synchronously on the loop* — the
  mistake §8 forbids — measured by the same sampler against the same boundary, which must now be
  blown. A gate that cannot fail is not a gate.
* **paging is bounded and leaves nothing behind**: four installed pages are four captures, no child
  running, no capture remembered in the launcher's table, and a page the service already answered
  costs no second subprocess.
* **the real host, read-only**: one pass against this box's actual apt, with the dpkg database
  asserted byte-identical afterwards, and an unprivileged transaction attempt asserted refused.

Measured on this box (aarch64, Python 3.13.5, Textual 8.2.8) against its real apt while the phase was
written: `dpkg-query` page 34–53 ms, `apt-cache search` 252–841 ms (30 038 names for `[l][i][b]`),
`apt-cache show` 136–166 ms, `apt-get --simulate upgrade` 1 704 ms, an unprivileged `apt install`
refusal in ~0.1 s. The budgets below are those numbers with roughly 3× headroom, so a loaded box
cannot trip them while a design regression — a parse back on the loop, one subprocess per row, an
unbounded capture — trips them by orders of magnitude.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import Optional

from textual.app import App
from textual.constants import SLOW_THRESHOLD
from textual.widgets import DataTable

from nhsd.apps.packages.view import PAGE_ROWS, PackagesView
from nhsd.services.apt import (
    ACTION_SECONDS,
    MAX_ROWS,
    AptService,
    AptTools,
    action_plan,
    installed_label,
    search_argv,
)
from nhsd.services.launcher import LauncherService
from nhsd.settings import LauncherSettings
from tests.helpers import python_command, wait_until

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "apt"

#: The replay's shape: rows streamed in `CHUNKS` pieces across `FAKE_SECONDS`. One chunk is 100 ms —
#: a fifth of the boundary the gate must stay under, which is the resolution the sampler needs.
CHUNKS = 8
FAKE_SECONDS = 0.8
BIG_ROWS = 10_000
SMALL_ROWS = 200
SMALL_SECONDS = 0.2

#: Recorded budgets (3× this box's measurement; see the module docstring for the numbers).
BIG_QUERY_BUDGET_SECONDS = 3.0
SMALL_QUERY_BUDGET_SECONDS = 0.9
PAGE_CYCLE_BUDGET_SECONDS = 4 * SMALL_QUERY_BUDGET_SECONDS
RESPONSE_P95_MS = SLOW_THRESHOLD  # Textual's own slow-callback boundary, in ms (500)
#: The control blocks for the same span the gate's child takes, so the two measure one thing.
CONTROL_BLOCK_SECONDS = FAKE_SECONDS


#: The replay child's shape: argv[1] is a file of lines to print, argv[2] how long to spend,
#: argv[3] into how many pieces. Anything after them is the caller's own arguments (`search`,
#: `--names-only`, a pattern), which a stand-in for `apt-cache` has no reason to read.
STREAM_SCRIPT = (
    "import sys,time\n"
    "path, wanted, seconds, chunks = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4])\n"
    "with open(path, encoding='utf-8', errors='replace') as handle:\n"
    "    lines = handle.read().splitlines()[:wanted]\n"
    "step = max(1, len(lines) // chunks)\n"
    "for start in range(0, len(lines), step):\n"
    "    print('\\n'.join(lines[start:start + step]), flush=True)\n"
    "    time.sleep(seconds / chunks)\n"
)


def plan_script(*, seconds: float) -> str:
    """A simulated upgrade plan, streamed: the NOTE banner, a pause, then two `Inst` lines."""
    return (
        "import time\n"
        "print('NOTE: This is only a simulation!',flush=True)\n"
        f"time.sleep({seconds / 2:.6f})\n"
        "print('Inst at-spi2-common [2.56.2-1+deb13u2] (2.62.0-2~bpo13+1 Debian:13/trixie [arm64])',flush=True)\n"
        "print('Inst curl [8.14.1-2+deb13u5] (8.21.0-2~bpo13+1 Debian:13/trixie [arm64])',flush=True)\n"
    )


class FakeApt:
    """`python -c` stand-ins that replay recorded captures through the real capture path.

    The rows are read from a trimmed copy of the fixture written into a temporary directory, never
    inlined into argv: an inlined 10 000-row payload is a 700 KB argument, and `execve` answers that
    with `E2BIG` (measured — it is why this class exists in this shape).
    """

    @classmethod
    def tools(cls, rows: int = BIG_ROWS, seconds: float = FAKE_SECONDS,
              workdir: Optional[Path] = None) -> AptTools:
        directory = workdir or FIXTURES
        search_file = cls._trim(FIXTURES / "search_many_rows.txt", rows, directory, "search_rows")
        installed_file = cls._trim(FIXTURES / "installed_range.txt", rows, directory, "installed_rows")
        return AptTools(
            apt_cache=tuple(python_command(
                STREAM_SCRIPT, str(search_file), str(rows), str(seconds), str(CHUNKS))),
            dpkg_query=tuple(python_command(
                STREAM_SCRIPT, str(installed_file), str(rows), str(seconds), str(CHUNKS))),
            apt_get=tuple(python_command(plan_script(seconds=seconds))),
            apt=("apt",),
        )

    @staticmethod
    def _trim(source: Path, rows: int, directory: Path, label: str) -> Path:
        target = directory / f"{label}-{rows}.txt"
        if not target.is_file():
            lines = source.read_text(encoding="utf-8", errors="replace").splitlines()[:rows]
            target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return target

    @classmethod
    def argv(cls, rows: int = BIG_ROWS, seconds: float = FAKE_SECONDS,
             workdir: Optional[Path] = None) -> list[str]:
        """The search child's own command — the one the paired control awaits synchronously."""
        search_file = cls._trim(FIXTURES / "search_many_rows.txt", rows, workdir or FIXTURES,
                                "search_rows")
        return list(python_command(STREAM_SCRIPT, str(search_file), str(rows), str(seconds),
                                   str(CHUNKS)))


class PackagesPerfApp(App[None]):
    """A bare app: the harness mounts the view once the real launcher exists."""

    ENABLE_COMMAND_PALETTE = False


def drift_sampler(app, interval: float = 0.01, name: str = "p17-p95"):
    """The sampler the workspace, copy and search gates use: overshoot of a fixed tick, in ms."""
    samples: list[float] = []
    state = {"due": time.perf_counter() + interval}

    def tick() -> None:
        now = time.perf_counter()
        samples.append(max(0.0, (now - state["due"]) * 1000.0))
        state["due"] = now + interval

    timer = app.set_interval(interval, tick, name=name)
    return samples, timer


def p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]


class MountedQueryHarness(unittest.IsolatedAsyncioTestCase):
    """One shape for both gates: a real launcher, a mounted view, and a session that always closes."""

    size = (110, 30)

    def workdir(self) -> Path:
        """Where the replay children read their trimmed payloads from — never the fixtures tree."""
        if not hasattr(self, "_work"):
            self._work = Path(tempfile.mkdtemp(prefix="nhsd-p17-perf-"))
            self.addCleanup(shutil.rmtree, str(self._work), True)
        return self._work

    def fake(self, rows: int = BIG_ROWS, seconds: float = FAKE_SECONDS) -> AptTools:
        return FakeApt.tools(rows, seconds, self.workdir())

    async def mount(self, tools: AptTools, *, output_lines: int = 5000) -> PackagesView:
        self.app = PackagesPerfApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.launcher = LauncherService(self.app.screen, LauncherSettings(output_lines=output_lines))
        self.addAsyncCleanup(self.launcher.shutdown)
        view = PackagesView(AptService(self.launcher, tools), desktop=None)
        await self.app.screen.mount(view)
        await self.pilot.pause()
        self.view = view
        return view

    async def asyncTearDown(self) -> None:
        session, self._session = getattr(self, "_session", None), None
        if session is not None:
            try:
                await session.__aexit__(None, None, None)
            except Exception:  # pragma: no cover - teardown of a torn-down app
                pass


class BigQueryResponsivenessTest(MountedQueryHarness):
    """The gate: a 10 000-row apt answer arrives while the desktop keeps answering keys."""

    async def test_a_10k_row_answer_keeps_the_loop_under_the_boundary(self):
        view = await self.mount(self.fake())
        samples, timer = drift_sampler(self.app, name="p17-big-search")
        started = time.perf_counter()
        view.mode = "search"
        view._run("search", 0, "lib")
        await self.pilot.pause(0.02)
        await self.pilot.press("question_mark")  # a keystroke *during* the query, for real
        settled = await wait_until(
            lambda: view.result is not None and bool(view.result.rows),
            self.pilot, timeout=BIG_QUERY_BUDGET_SECONDS,
        )
        wall = time.perf_counter() - started
        painted = self.app.query_one(DataTable).row_count
        timer.stop()
        await self.pilot.pause(0.05)

        self.assertTrue(settled, f"the big query never landed ({wall:.2f}s, result={view.result})")
        self.assertLess(wall, BIG_QUERY_BUDGET_SECONDS,
                        f"a 10 000-row query took {wall:.2f}s (budget {BIG_QUERY_BUDGET_SECONDS}s)")
        self.assertGreater(len(samples), 20, f"only {len(samples)} samples: p95 would mean nothing")
        worst = p95(samples)
        self.assertLess(worst, RESPONSE_P95_MS,
                        f"p95 loop overshoot {worst:.0f} ms while apt streamed {BIG_ROWS:,} rows")
        self.assertLessEqual(painted, PAGE_ROWS, "rows are data: one page of them on screen (§8)")
        self.assertLessEqual(len(view.rows), MAX_ROWS, "the parse is bounded whatever the child printed")
        self.assertEqual(view.result.argv[-3:], search_argv(AptTools(), "lib")[-3:],
                         "the stand-in received exactly the documented `apt-cache search` arguments")
        self.assertGreaterEqual(view.result.held, 1000, "the window really carried a big answer")
        self.assertTrue(view.has_class("helping"), "a key pressed during the query was delivered")
        self.assertEqual(self.launcher.launches, (), "no capture stayed behind in the launcher (§8)")
        self.assertEqual(self.launcher.running, (), "no child stayed behind (§7)")
        print(
            f"\nnhsd.packages big query: {wall:.2f}s wall, {view.result.held:,} rows held of "
            f"{view.result.total:,} produced, p95 overshoot {worst:.1f} ms "
            f"(budget {RESPONSE_P95_MS:.0f} ms) over {len(samples)} samples, {painted} rows painted, "
            f"service {view.result.duration_ms:.0f} ms"
        )

    async def test_paired_control_awaiting_the_same_child_on_the_loop_blows_the_gate(self):
        """Identical bytes, identical span, and the mistake §8 forbids: the wait is *on* the loop.

        If this control ever passes quietly, the p95 assertion above measures nothing.
        """
        argv = FakeApt.argv(workdir=self.workdir())
        app = PackagesPerfApp()
        async with app.run_test(size=self.size) as pilot:
            samples, timer = drift_sampler(app, name="p17-control")
            await pilot.pause(0.2)      # let the sampler prove it ticks while the loop is free
            started = time.perf_counter()
            # The forbidden shape, verbatim: a synchronous subprocess on the event-loop thread.
            # Tests may import `subprocess`; no `nhsd/` module does outside `services/launcher.py`,
            # which is what `tests/test_architecture.py` pins file by file.
            completed = subprocess.run(argv, capture_output=True, text=True)
            blocked = time.perf_counter() - started
            await pilot.pause(0.3)
            timer.stop()
        self.assertEqual(completed.returncode, 0, "the control ran the child the gate ran")
        self.assertGreaterEqual(len(completed.stdout.splitlines()), 1000,
                                "and it produced the same big answer")
        self.assertGreater(blocked, CONTROL_BLOCK_SECONDS * 0.5,
                           "the control must actually have held the loop")
        self.assertGreater(len(samples), 10, "the sampler must be live across the stall")
        worst = max(samples)
        self.assertGreater(
            worst, RESPONSE_P95_MS,
            f"holding the loop for {blocked:.2f}s only moved the sampler {worst:.0f} ms — the "
            "big-query gate's p95 assertion would then be measuring nothing",
        )
        print(
            f"\nnhsd.packages paired control: the same child awaited on the loop for {blocked:.2f}s "
            f"moved the sampler {worst:.0f} ms past the {RESPONSE_P95_MS:.0f} ms boundary the "
            "threaded path stays under"
        )


class BoundedPagingTest(MountedQueryHarness):
    """Installed pages are separate bounded captures, released as they finish (§8)."""

    async def test_four_pages_are_four_bounded_captures_and_leave_nothing_running(self):
        view = await self.mount(self.fake(SMALL_ROWS, SMALL_SECONDS), output_lines=500)
        started = time.perf_counter()
        labels: list[str] = []
        for page in range(4):
            view._run("installed", page, "")
            label = installed_label(page)
            settled = await wait_until(
                lambda v=view, wanted=label: v.result is not None
                and v.result.kind == "installed" and v.result.label == wanted,
                self.pilot, timeout=SMALL_QUERY_BUDGET_SECONDS * 4,
            )
            self.assertTrue(settled, f"page {label} never answered: {view.result}")
            labels.append(label)
        wall = time.perf_counter() - started
        self.assertEqual(labels, [installed_label(page) for page in range(4)])
        self.assertLess(wall, PAGE_CYCLE_BUDGET_SECONDS,
                        f"four 200-row pages took {wall:.2f}s (budget {PAGE_CYCLE_BUDGET_SECONDS:.1f}s)")
        self.assertEqual(self.launcher.running, (), "no child outlived its page (§7)")
        self.assertEqual(self.launcher.launches, (), "no capture stayed in the launcher's table")
        self.assertLessEqual(len(view.rows), 500, "one window's worth of rows per page, no more")
        print(f"\nnhsd.packages paging: 4 bounded pages in {wall:.2f}s "
              f"({len(view.rows)} rows in the last one)")

    async def test_a_visited_page_is_repainted_without_asking_apt_again(self):
        view = await self.mount(self.fake(SMALL_ROWS, SMALL_SECONDS), output_lines=500)
        view._run("installed", 0, "")
        assert await wait_until(lambda: view.result is not None, self.pilot,
                                timeout=SMALL_QUERY_BUDGET_SECONDS * 4)
        self.assertEqual(view.queries, 1)
        for _ in range(3):
            view._run("installed", 0, "")          # the same label: painted from the service's answer
            await self.pilot.pause(0.05)
        self.assertEqual(view.queries, 1, "a page already answered costs no second subprocess (§8)")
        view.refresh_query()                        # `r` is the one key that always asks again
        assert await wait_until(lambda: view.queries == 2, self.pilot,
                                timeout=SMALL_QUERY_BUDGET_SECONDS * 4)
        self.assertEqual(view.queries, 2)


class RealHostReadonlyTest(MountedQueryHarness):
    """One pass at this box's actual apt: fast, read-only, and provably nothing was installed.

    The queries are the documented reads (`dpkg-query --show`, `apt-cache search/show`, and
    `apt-get --simulate upgrade`, which `apt-get(8)` states does "not actually change the system").
    The one transaction-shaped argv is a verb plus a package name that is in no list, attempted at
    user privilege: apt dies on the dpkg lock before it downloads or unpacks anything, and the gate
    here is that the dpkg database is byte-identical afterwards.
    """

    @unittest.skipUnless(Path("/usr/bin/dpkg-query").is_file(), "this box has no dpkg-query to ask")
    async def test_real_queries_answer_and_a_refusal_changes_nothing(self):
        status_path = Path("/var/lib/dpkg/status")
        before = status_path.read_bytes()
        stamp = status_path.stat()
        view = await self.mount(AptTools())
        service = view._service
        timings: dict[str, float] = {}

        page = await service.installed(0)
        timings["installed page"] = page.duration_ms
        search = await service.search("bash")
        timings["search bash"] = search.duration_ms
        detail = await service.detail("dpkg")
        timings["detail dpkg"] = detail.duration_ms
        plan = await service.upgradable()
        timings["upgrade plan"] = plan.duration_ms
        run = await service.attempt(action_plan("install", "nhsd-p17-does-not-exist"))
        await self.pilot.pause(0.1)

        for label, result in (("installed", page), ("search", search), ("plan", plan)):
            self.assertTrue(result.usable, f"{label} failed: {result.state} {result.error}")
        self.assertTrue(detail.usable, f"detail failed: {detail.state} {detail.error}")
        self.assertNotEqual(run.exit_code, 0, "an unprivileged transaction must not succeed here")
        self.assertFalse(run.changed_anything)
        self.assertLess(search.duration_ms, 6000.0, "apt-cache search must stay well inside its budget")
        self.assertLess(page.duration_ms, 2000.0, "a dpkg page must stay well inside its budget")
        self.assertLess(plan.duration_ms, 30_000.0, "the simulated plan must stay inside PLAN_SECONDS")
        self.assertLess(run.seconds, ACTION_SECONDS * 2)
        self.assertEqual(self.launcher.running, (), "no apt child is left running")
        after = status_path.stat()
        self.assertEqual(status_path.read_bytes(), before, "the dpkg database did not change by a byte")
        self.assertEqual((after.st_ino, after.st_size), (stamp.st_ino, stamp.st_size))
        print("\nnhsd.packages real-host latencies (ms): "
              + ", ".join(f"{name} {value:.0f}" for name, value in timings.items()))


if __name__ == "__main__":  # pragma: no cover - unittest drives the suite
    unittest.main()
