"""§11 P17 — the packages window: keyboard surfaces, bounded pages, the confirmation gate.

The service's parsing and bounds live in `tests/test_apt.py`; this file is about what the user can do
and see, and about the rules the phase is actually judged on:

* **no subprocess per keystroke.** The filter box is *submitted* (`enter`), not streamed at `apt`,
  and a page the service already answered is painted from that answer — the recording launcher counts
  the vectors, and the count is the assertion (§8);
* **an action is confirmed by name before anything is attempted, and is never executed elevated.**
  Cancelling sends nothing; answering yes hands the launcher exactly `("apt", "install", <name>)`,
  while the `sudo apt …` string appears only in the dialog, the notification text, the window's own
  command line, and the bytes `c` copies (§9, §11 P8, §11 P9);
* **every state has words**: loading, empty, no-results, capped, refused, unavailable, timeout — and
  the window survives all of them, keeps the keyboard whatever is visible (§7), unmounts with no
  worker left behind, and renders markup-looking package text as text (§9).

The desktop's own door is checked last: the app opens from the registry, re-focuses its singleton and
closes with nothing running — asserted against whatever this box's package database holds, never on
its contents.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from typing import Optional

from textual.app import App
from textual.widgets import DataTable, Input, Static

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps.packages import SPEC
from nhsd.apps.packages.view import (
    KEY_HINT,
    PAGE_ROWS,
    PackagesView,
    detail_lines,
    fit,
    join_segments,
    mode_columns,
    plain,
    row_cells,
    status_segments,
)
from nhsd.services.apt import (
    PAGE_COUNT,
    AptService,
    AptTools,
    PackageDetail,
    PackageRow,
    QueryResult,
    dpkg_show_argv,
    installed_label,
    installed_patterns,
    plan_argv,
    search_argv,
)
from nhsd.shell.context import DesktopContext
from nhsd.util import osc52
from nhsd.widgets.dialog import ConfirmScreen
from tests.helpers import wait_until
from tests.test_apt import RecordingLauncher, fixture_text, row_line

RANGE_OUT = fixture_text("installed_range.txt")
SEARCH_OUT = fixture_text("search_rows.txt")
PLAN_OUT = fixture_text("upgradable_plan.txt")
NONE_OUT = fixture_text("upgradable_none.txt")
DETAIL_CURL = fixture_text("detail_curl.txt")
REFUSAL_ERR = fixture_text("action_refusal.err")
ADBD = PackageRow(name="adbd", version="34.0.5-12", state="installed", abbrev="ii",
                  arch="arm64", section="utils", kind="installed")


def plain_value(text: str) -> str:
    """`view.plain` under a test-local name (`plain` is also what the fixtures are compared through)."""
    return plain(text)


class PackagesApp(App[None]):
    """Mounts the view directly, so a test is about the widget and not the desktop (P4's pattern)."""

    ENABLE_COMMAND_PALETTE = False

    def __init__(self, view: PackagesView) -> None:
        super().__init__()
        self.view = view

    def compose(self):
        yield self.view


class FakeDesktop:
    """The two things the view may ask of the desktop: its launcher, and a visible report (§3)."""

    def __init__(self, launcher: RecordingLauncher) -> None:
        self.launcher = launcher
        self.reports: list[tuple[str, str, str]] = []

    def post_exit(self, message: str, *, title: str = "nhsd", severity: str = "info",
                  source: str = "app") -> None:
        self.reports.append((title, severity, message))

    def last(self) -> str:
        return self.reports[-1][2] if self.reports else ""


class ViewFixture(unittest.IsolatedAsyncioTestCase):
    size = (110, 30)

    async def open_view(
        self,
        responses: Optional[list] = None,
        *,
        tools: Optional[AptTools] = None,
        hang: bool = False,
        spawn_error: Optional[str] = None,
        spawn_for: tuple[str, ...] = ("apt",),
    ) -> tuple[PackagesView, RecordingLauncher, FakeDesktop]:
        launcher = RecordingLauncher(
            responses or [(0, RANGE_OUT, "")],
            hang=hang,
            spawn_error=spawn_error,
            spawn_error_programs=spawn_for,
        )
        desktop = FakeDesktop(launcher)
        view = PackagesView(AptService(launcher, tools or AptTools()), desktop=desktop)
        self.view, self.launcher, self.desktop = view, launcher, desktop
        self.app = PackagesApp(view)
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        self.addAsyncCleanup(self._close_session)
        await self.pilot.pause()
        return view, launcher, desktop

    async def _close_session(self) -> None:
        session, self._session = getattr(self, "_session", None), None
        if session is not None:
            try:
                await session.__aexit__(None, None, None)
            except Exception:  # pragma: no cover - teardown of an already-dead app
                pass

    async def settle(self, predicate, *, timeout: float = 8.0) -> bool:
        return await wait_until(predicate, self.pilot, timeout=timeout)

    async def answer(self):
        """Wait for the view to hold a result, and say which state it never reached if it does not."""
        settled = await self.settle(lambda: self.view.result is not None)
        self.assertTrue(settled, f"no answer arrived (state={self.view.result and self.view.result.state})")
        return self.view.result

    def table(self) -> DataTable:
        return self.app.query_one(DataTable)

    def column_labels(self) -> list[str]:
        table = self.table()
        return [str(table.columns[key].label) for key in table.columns]

    def cells(self) -> list[list[str]]:
        table = self.table()
        return [[str(table.get_cell_at((row, column))) for column in range(len(table.columns))]
                for row in range(table.row_count)]

    async def rows_on_screen(self) -> list[list[str]]:
        """Let the paint land, then read the table's own cells."""
        await self.pilot.pause(0.1)
        return self.cells()


class MountAndStatesTest(ViewFixture):
    async def test_the_window_opens_on_the_installed_page(self):
        view, launcher, _desktop = await self.open_view()
        await self.answer()
        self.assertEqual(view.mode, "installed")
        self.assertEqual(launcher.vectors, [dpkg_show_argv(AptTools(), installed_patterns(0))])
        self.assertEqual(len(view.rows), 46)
        table = self.table()
        self.assertLessEqual(table.row_count, PAGE_ROWS, "never one widget per row (§8)")
        self.assertEqual(table.row_count, PAGE_ROWS)
        self.assertEqual(self.column_labels(), list(mode_columns("installed")))
        cells = await self.rows_on_screen()
        self.assertEqual(cells[0][0], "adbd")
        self.assertTrue(view.keyboard_is_here, "the keyboard stays in the window (§7)")
        self.assertIn("46 packages", view.status_text)
        self.assertIn("93 not installed", view.status_text)

    async def test_a_capped_page_says_it_was_truncated(self):
        big = "".join(row_line(f"pkg-{index:06d}") for index in range(1200))
        view, _launcher, _desktop = await self.open_view([(0, big, "")])
        await self.answer()
        self.assertEqual(view.result.state, "capped")
        self.assertEqual(view.result.dropped, 700)
        self.assertIn("window holds 500 of 1,200 lines", view.status_text)

    async def test_an_empty_page_is_an_answer_not_a_failure(self):
        view, _launcher, desktop = await self.open_view([(1, "", "")])
        await self.answer()
        self.assertEqual(view.result.state, "empty")
        self.assertIn("no installed packages in this name range", view.hint_text)
        self.assertTrue(view.has_class("hintshown"))
        self.assertEqual(desktop.reports, [], "nothing went wrong, so nothing is shouted (§6)")

    async def test_a_failed_query_is_painted_and_reported(self):
        view, _launcher, desktop = await self.open_view(
            [(2, "", "E: unable to open /var/lib/dpkg/status - Permission denied (13)")]
        )
        await self.answer()
        self.assertEqual(view.result.state, "failed")
        self.assertIn("the query was refused", view.hint_text)
        self.assertEqual(desktop.reports[-1][1], "error")
        self.assertIn("Permission denied", desktop.last())

    async def test_a_machine_without_apt_stays_usable(self):
        missing = AptTools(dpkg_query=("/nonexistent/dpkg-query",), apt_cache=("apt-cache",),
                           apt_get=("apt-get",), apt=("apt",))
        view, launcher, _desktop = await self.open_view(tools=missing)
        await self.answer()
        self.assertEqual(view.result.state, "absent")
        self.assertIn("package tooling is not available", view.hint_text)
        self.assertEqual(launcher.vectors, [], "the unavailable state is decided without a spawn")
        await self.settle(lambda: view.keyboard_is_here)
        await self.pilot.press("r")
        await self.pilot.pause(0.1)
        self.assertTrue(view.is_mounted, "a missing apt does not close the window (§6)")
        self.assertEqual(launcher.vectors, [])
        self.assertEqual(view.result.state, "absent")

    async def test_a_timeout_is_stopped_and_said(self):
        view, launcher, desktop = await self.open_view(hang=True)
        view._service._query_seconds = 0.05
        view.refresh_query()
        await self.answer()
        self.assertEqual(view.result.state, "timeout")
        self.assertEqual(launcher.stopped, [dpkg_show_argv(AptTools(), installed_patterns(0))])
        self.assertIn("the query did not answer in time", view.hint_text)
        self.assertIn("did not answer in time", desktop.last())

    async def test_unmount_cancels_workers_and_drops_the_cached_answer(self):
        view, _launcher, _desktop = await self.open_view()
        await self.answer()
        self.assertIsNotNone(view._service.cached("installed:a–c"))
        view.remove()
        await self.pilot.pause(0.2)
        self.assertTrue(view._torn_down)
        self.assertIsNone(view._service.cached("installed:a–c"), "no result outlives the window (§8)")
        self.assertEqual(list(view.workers), [], "no worker outlives the window (§7)")

    async def test_the_safety_model_is_on_the_window_from_the_first_frame(self):
        view, _launcher, _desktop = await self.open_view()
        await self.answer()
        self.assertIn("read-only: commands, never transactions", view.command_text)
        self.assertEqual(str(self.app.query_one("#packages-command", Static).content),
                         view.command_text)
        self.assertIn("i install", KEY_HINT)
        self.assertIn("x remove", KEY_HINT)
        # The full statement lives where the keys are documented, not only in the short line.
        self.assertIn("never elevates", KEY_HINT)
        self.assertIn("never prompts for a password", KEY_HINT)
        self.assertIn("no transaction you did not confirm", KEY_HINT)


class KeyboardAndPagingTest(ViewFixture):
    async def test_the_digits_switch_surfaces_and_each_asks_its_own_command(self):
        view, launcher, _desktop = await self.open_view(
            [(0, RANGE_OUT, ""), (0, PLAN_OUT, ""), (0, SEARCH_OUT, "")]
        )
        await self.answer()

        await self.pilot.press("2")
        assert await self.settle(lambda: view.mode == "upgradable"
                                 and view.result is not None and view.result.kind == "upgradable")
        self.assertEqual(launcher.vectors[-1], plan_argv(AptTools()))
        self.assertEqual(self.column_labels(), ["package", "now", "candidate", "from"])
        cells = await self.rows_on_screen()
        self.assertEqual(len(cells), 1)
        self.assertEqual(cells[0][0], "at-spi2-common")
        self.assertEqual(cells[0][1], "2.56.2-1+deb13u2")
        self.assertEqual(cells[0][2], "2.62.0-2~bpo13+1")

        await self.pilot.press("3")
        assert await self.settle(lambda: view.mode == "search")
        box = self.app.query_one(Input)
        self.assertTrue(box.has_focus, "`3` hands the keyboard to the query box (§7)")

    async def test_typing_does_not_spawn_apt_and_enter_does(self):
        view, launcher, _desktop = await self.open_view(
            [(0, RANGE_OUT, ""), (0, SEARCH_OUT, ""), (0, SEARCH_OUT, "")]
        )
        await self.answer()
        before = len(launcher.vectors)
        await self.pilot.press("3")
        await self.pilot.pause()
        for key in "ke":
            await self.pilot.press(key)
        await self.pilot.pause()
        self.assertEqual(len(launcher.vectors), before, "a keystroke must not run apt (§8)")
        await self.pilot.press("a")
        await self.pilot.press("enter")
        assert await self.settle(lambda: view.result is not None and view.result.kind == "search")
        self.assertEqual(len(launcher.vectors), before + 1, "one subprocess for the whole typed word")
        self.assertEqual(launcher.vectors[-1], search_argv(AptTools(), "kea"))
        self.assertEqual(view.result.state, "ok")
        self.assertEqual(view.rows[0].name, "kea")
        self.assertEqual(view.rows[0].summary, "DHCP server [meta]")

    async def test_a_one_letter_term_is_refused_without_a_subprocess(self):
        view, launcher, _desktop = await self.open_view([(0, RANGE_OUT, "")])
        await self.answer()
        before = len(launcher.vectors)
        await self.pilot.press("3")
        await self.pilot.pause()
        await self.pilot.press("k")
        await self.pilot.press("enter")
        await self.pilot.pause(0.2)
        self.assertEqual(len(launcher.vectors), before, "one letter is not a question (§8)")
        self.assertIn("at least two characters", view.hint_text)

    async def test_pages_move_and_a_visited_page_costs_no_second_subprocess(self):
        view, launcher, _desktop = await self.open_view([(0, RANGE_OUT, "")] * 8)
        await self.answer()
        await self.pilot.press("full_stop")
        assert await self.settle(lambda: view.page == 1 and view.result is not None
                                 and view.result.label == installed_label(1))
        self.assertEqual(launcher.vectors[-1], dpkg_show_argv(AptTools(), installed_patterns(1)))
        await self.pilot.press("comma")
        assert await self.settle(lambda: view.page == 0)
        await self.pilot.pause(0.2)
        self.assertEqual(len(launcher.vectors), 2, "page a–c is already answered (§8: reuse it)")
        self.assertEqual(view.result.label, "a–c")

    async def test_r_always_asks_the_machine_again(self):
        view, launcher, _desktop = await self.open_view([(0, RANGE_OUT, "")] * 4)
        await self.answer()
        await self.pilot.press("r")
        assert await self.settle(lambda: len(launcher.vectors) >= 2)
        self.assertEqual(len(launcher.vectors), 2)

    async def test_the_edge_of_the_ranges_is_said_not_wrapped_silently(self):
        view, launcher, desktop = await self.open_view([(0, RANGE_OUT, "")] * 8)
        await self.answer()
        view.page = PAGE_COUNT - 1
        await self.pilot.press("full_stop")
        await self.pilot.pause(0.2)
        self.assertEqual(view.page, PAGE_COUNT - 1)
        self.assertIn("edge of the name ranges", desktop.last())
        self.assertEqual(len(launcher.vectors), 1, "the edge is not a query")

    async def test_enter_opens_details_and_escape_closes_them(self):
        view, launcher, _desktop = await self.open_view(
            [(0, RANGE_OUT, ""), (0, DETAIL_CURL, ""),
             (0, row_line("adbd", "34.0.5-12", "ii ", "arm64", "utils"), "")]
        )
        await self.answer()
        await self.pilot.press("enter")
        assert await self.settle(lambda: view.detail is not None)
        self.assertTrue(view.has_class("detailshown"))
        self.assertEqual(launcher.vectors[-2:], [
            ("apt-cache", "show", "adbd"),
            dpkg_show_argv(AptTools(), ("adbd",)),
        ])
        self.assertIn("record 1", view.detail_text)
        self.assertIn("installed", view.detail_text)
        self.assertIn("8.21.0-2~bpo13+1", view.detail_text)
        await self.pilot.press("escape")
        await self.pilot.pause(0.2)
        self.assertFalse(view.has_class("detailshown"))
        self.assertIsNone(view.detail)

    async def test_details_are_two_queries_per_selection_not_one_per_row(self):
        responses = [(0, RANGE_OUT, "")] + [(0, DETAIL_CURL, ""), (0, row_line("adbd"), "")] * 3
        view, launcher, _desktop = await self.open_view(responses)
        await self.answer()
        self.assertEqual(len(view.rows), 46, "the page has 46 rows…")
        self.assertEqual(len(launcher.vectors), 1, "…and one subprocess has answered all of them (§8)")
        for _ in range(3):
            await self.pilot.press("enter")
            assert await self.settle(lambda v=view: v.detail is not None)
            await self.pilot.press("escape")
            await self.pilot.pause(0.1)
        self.assertEqual(len(launcher.vectors), 7, "then two per opened selection, no more")

    async def test_question_mark_lists_the_keys(self):
        view, _launcher, _desktop = await self.open_view()
        await self.answer()
        await self.pilot.press("question_mark")
        await self.pilot.pause()
        self.assertTrue(view.has_class("helping"))
        self.assertEqual(str(self.app.query_one("#packages-help", Static).content), KEY_HINT)

    async def test_a_superseded_query_never_paints(self):
        view, launcher, _desktop = await self.open_view([(0, RANGE_OUT, "")], hang=True)
        await self.answer()
        launcher.hang = False
        launcher._responses = [(0, NONE_OUT, "")]
        view._run("upgradable", 0, "")            # in flight…
        view._run("search", 0, "kea")             # …and superseded before it can paint
        await self.pilot.pause(0.3)
        self.assertEqual(view.mode, "search")
        self.assertNotEqual(getattr(view.result, "kind", None), "upgradable")

    async def test_the_keyboard_survives_the_states_that_hide_the_table(self):
        """§7: hint, detail and error states must not leave the window unable to answer keys."""
        view, launcher, _desktop = await self.open_view(
            [(1, "", ""), (0, RANGE_OUT, ""), (0, DETAIL_CURL, ""), (0, row_line("adbd"), "")]
        )
        await self.answer()
        self.assertTrue(view.has_class("hintshown"))
        self.assertTrue(view.keyboard_is_here, "an empty page still takes keys")
        await self.pilot.press("r")
        assert await self.settle(lambda: view.result is not None and view.result.state == "ok")
        await self.pilot.press("enter")           # details: the table is hidden again
        assert await self.settle(lambda: view.detail is not None)
        self.assertTrue(view.keyboard_is_here)
        await self.pilot.press("2")
        assert await self.settle(lambda: view.mode == "upgradable"
                                 and view.result is not None and view.result.kind == "upgradable")
        # mount, `r`, the two detail queries, then the surface switch: four captures, four answers.
        self.assertEqual(len(launcher.vectors), 5)


    async def test_typed_letters_paint_in_the_height_1_filter_box(self):
        """SEARCHBOX-1: the height-1 filter Input carries `-textual-compact` so its content paints.

        Pre-fix the `tall` border swallowed the only row: `value` held the keystrokes but the
        painted rows were border glyphs only (§0 P7)."""
        from textual.geometry import Region

        view, _launcher, _desktop = await self.open_view()
        await self.answer()
        await self.pilot.press("3")
        assert await self.settle(lambda: view.mode == "search")
        box = self.app.query_one("#packages-filter", Input)
        self.assertTrue(box.has_focus, "`3` hands the keyboard to the query box (§7)")
        await self.pilot.press("p", "i")
        await self.pilot.pause()
        self.assertEqual(box.value, "pi")
        self.assertGreaterEqual(box.content_region.height, 1)
        lines = box.render_lines(Region(0, 0, box.region.width, box.region.height))
        painted = "".join(seg.text for strip in lines for seg in strip)
        self.assertIn("pi", painted)


class RenderingSafetyTest(ViewFixture):
    async def test_untrusted_text_is_rendered_as_text(self):
        hostile = (
            row_line("[b]bold[/b]", "[red]1.0[/red]", "ii ", "all", "[link=https://evil]")
            + row_line("markup", "1.0", "ii ", "all", "DHCP server [meta]")
        )
        view, _launcher, _desktop = await self.open_view([(0, hostile, "")])
        await self.answer()
        cells = await self.rows_on_screen()
        self.assertEqual(cells[0][0], plain_value("[b]bold[/b]"))
        self.assertEqual(cells[0][4], plain_value(fit("[link=https://evil]", 16)))
        self.assertEqual(cells[1][4], plain_value(fit("DHCP server [meta]", 16)))
        self.assertEqual(cells[0][1], plain_value(fit("[red]1.0[/red]", 22)))
        for row in cells:
            for cell in row:
                self.assertNotIn("\x1b", cell)

    def test_row_cells_escape_every_field_they_print(self):
        row = PackageRow(name="[i]x[/i]", version="[b]1.0[/b]", state="installed", abbrev="ii",
                         arch="al[l]", section="[link=evil]", summary="[bold]hi[/bold]")
        expected = {
            "installed": (plain_value("[i]x[/i]"), plain_value("[b]1.0[/b]"),
                          plain_value("installed"), plain_value("al[l]"), plain_value("[link=evil]")),
            "upgradable": (plain_value("[i]x[/i]"), plain_value("[b]1.0[/b]"),
                           plain_value("?"), plain_value("?")),
            "search": (plain_value("[i]x[/i]"), plain_value("[bold]hi[/bold]")),
        }
        for mode, cells in expected.items():
            with self.subTest(mode=mode):
                self.assertEqual(row_cells(row, mode), cells)

    def test_the_detail_panel_escapes_repository_text_and_marks_what_is_absent(self):
        plain_detail = PackageDetail(name="kea", records=(), state="ok")
        lines = detail_lines(plain_detail)
        self.assertEqual(lines[0], "[b]kea[/b]")
        joined = "\n".join(lines)
        self.assertIn("not on this system", joined)
        self.assertIn("no record in any package list", joined)
        hostile = PackageDetail(
            name="[i]evil[/i]",
            records=(),
            installed=PackageRow(name="[i]evil[/i]", version="[red]1.0[/red]", state="installed",
                                  abbrev="ii", arch="all"),
            state="ok",
        )
        painted = "\n".join(detail_lines(hostile))
        self.assertIn(plain_value("[red]1.0[/red]"), painted)
        self.assertIn("[b]\\[i]evil\\[/i][/b]", painted, "the name is escaped inside the header")
        from rich.markup import escape as rich_escape

        self.assertEqual(rich_escape("[1]"), "[1]", "rich's escape() would leave this to the parser")
        self.assertNotEqual(rich_escape("[1]"), plain_value("[1]"), "`plain` is the total escape")

    def test_a_narrow_window_drops_whole_segments(self):
        result = QueryResult(kind="installed", rows=(ADBD,), state="ok", total=1, held=1,
                             skipped=7, malformed=3)
        segments = status_segments(mode="installed", result=result, page=0, pages=1,
                                    selected=None, duration_ms=12.0)
        self.assertEqual(join_segments([], 40), "[dim]package information…[/dim]")
        narrow = join_segments(segments, 24)
        self.assertTrue(narrow.startswith("[b]installed[/b]"), narrow)
        self.assertNotIn("unreadable", narrow, "the tail is dropped whole, not clipped")


class ActionGateTest(ViewFixture):
    """The phase's critical boundary, tested through the keys the user actually presses."""

    async def press_action(self, key: str) -> None:
        await self.pilot.press(key)
        await self.pilot.pause(0.2)

    async def test_install_confirm_sends_the_exact_non_elevated_argv(self):
        view, launcher, desktop = await self.open_view([(0, RANGE_OUT, ""), (100, "", REFUSAL_ERR)])
        await self.answer()
        row = view.rows[0]
        await self.press_action("i")
        self.assertEqual(launcher.vectors, [dpkg_show_argv(AptTools(), installed_patterns(0))],
                         "nothing is attempted before the dialog is answered (§7)")
        self.assertIsInstance(self.app.screen, ConfirmScreen)
        question = " | ".join(str(box.content) for box in self.app.screen.query("#confirm-box > Static"))
        self.assertIn(row.name, question)
        self.assertIn(f"sudo apt install {row.name}", question)
        await self.pilot.press("y")
        assert await self.settle(lambda: view.composed is not None)
        self.assertEqual(launcher.vectors[-1], ("apt", "install", row.name))
        self.assertIn(f"sudo apt install {row.name}", view.composed.body)
        self.assertEqual(desktop.reports[-1][1], "warning")
        self.assertIn(f"sudo apt install {row.name}", desktop.last())
        self.assertIn(f"sudo apt install {row.name}", view.command_text)
        self.assertIn("c copies it", view.command_text)
        for vector in launcher.vectors:
            self.assertNotIn("sudo", vector)
            self.assertNotIn("sh", vector)
            self.assertNotIn("-c", vector)
        self.assertEqual(len(view.attempts), 1)

    async def test_upgrade_names_the_versions_and_its_own_verb(self):
        view, launcher, _desktop = await self.open_view(
            [(0, RANGE_OUT, ""), (0, PLAN_OUT, ""), (100, "", REFUSAL_ERR)]
        )
        await self.answer()
        await self.pilot.press("2")
        assert await self.settle(lambda: view.mode == "upgradable" and bool(view.rows))
        await self.press_action("u")
        self.assertIsInstance(self.app.screen, ConfirmScreen)
        question = " | ".join(str(box.content) for box in self.app.screen.query("#confirm-box > Static"))
        self.assertIn("2.56.2-1+deb13u2", question)
        self.assertIn("2.62.0-2~bpo13+1", question)
        self.assertIn("Upgrade", question)
        await self.pilot.press("y")
        assert await self.settle(lambda: view.composed is not None)
        self.assertEqual(launcher.vectors[-1], ("apt", "upgrade", "at-spi2-common"))
        self.assertIn("sudo apt upgrade at-spi2-common", view.composed.body)

    async def test_remove_asks_a_different_question(self):
        view, launcher, _desktop = await self.open_view([(0, RANGE_OUT, ""), (100, "", REFUSAL_ERR)])
        await self.answer()
        row = view.rows[0]
        await self.press_action("x")
        question = " | ".join(str(box.content) for box in self.app.screen.query("#confirm-box > Static"))
        self.assertIn("Remove", question)
        self.assertIn("configuration", question, "removal is not install, and the dialog says which")
        await self.pilot.press("y")
        assert await self.settle(lambda: view.composed is not None)
        self.assertEqual(launcher.vectors[-1], ("apt", "remove", row.name))
        self.assertIn(f"sudo apt remove {row.name}", view.composed.body)

    async def test_cancelling_the_dialog_attempts_nothing(self):
        view, launcher, desktop = await self.open_view([(0, RANGE_OUT, "")])
        await self.answer()
        before = list(launcher.vectors)
        await self.press_action("x")
        await self.pilot.press("n")
        await self.pilot.pause(0.2)
        self.assertEqual(launcher.vectors, before, "`n` sends nothing to the launcher (§9)")
        self.assertEqual(view.attempts, [])
        self.assertEqual(view.cancels, 1)
        self.assertIsNone(view.composed)
        self.assertEqual(desktop.reports, [], "a cancelled question is not an event to report")

    async def test_escape_is_the_same_answer_as_no(self):
        view, launcher, _desktop = await self.open_view([(0, RANGE_OUT, "")])
        await self.answer()
        before = list(launcher.vectors)
        await self.press_action("i")
        await self.pilot.press("escape")
        await self.pilot.pause(0.2)
        self.assertEqual(launcher.vectors, before)
        self.assertEqual(view.cancels, 1)

    async def test_an_action_with_no_selection_is_refused_without_a_dialog(self):
        view, launcher, desktop = await self.open_view([(1, "", "")])
        await self.answer()
        await self.press_action("i")
        self.assertNotIsInstance(self.app.screen, ConfirmScreen)
        self.assertEqual(view.composed_actions, 0)
        self.assertEqual(launcher.vectors, [dpkg_show_argv(AptTools(), installed_patterns(0))])
        self.assertIn("Nothing selected", desktop.last())

    async def test_a_name_that_is_not_a_package_name_is_never_composed(self):
        hostile = row_line("curl -y", "1.0") + row_line("okpkg", "1.0")
        view, launcher, desktop = await self.open_view([(0, hostile, "")])
        await self.answer()
        self.assertEqual([row.name for row in view.rows], ["curl -y", "okpkg"])
        view.selected = PackageRow(name="curl -y")
        view._compose_action("install")
        await self.pilot.pause()
        self.assertEqual(view.composed_actions, 0, "the refusal happens before the dialog exists")
        self.assertNotIsInstance(self.app.screen, ConfirmScreen)
        self.assertIn("is not a package name", desktop.last())
        self.assertEqual(launcher.vectors, [dpkg_show_argv(AptTools(), installed_patterns(0))])

    async def test_a_refusal_that_cannot_be_started_still_prints_the_command(self):
        view, _launcher, desktop = await self.open_view(
            [(0, RANGE_OUT, "")], spawn_error="apt: command not found"
        )
        await self.answer()
        await self.press_action("i")
        await self.pilot.press("y")
        assert await self.settle(lambda: view.composed is not None)
        self.assertEqual(view.composed.tone, "error")
        self.assertIn("command not found", view.composed.body)
        self.assertIn("sudo apt install", view.composed.body)
        self.assertEqual(desktop.reports[-1][1], "error")

    async def test_copy_hands_the_clipboard_the_exact_command_text(self):
        view, launcher, desktop = await self.open_view(
            [(0, RANGE_OUT, ""), (100, "", REFUSAL_ERR)]
        )
        await self.answer()
        await self.pilot.press("c")
        await self.pilot.pause()
        self.assertIn("No command has been composed", desktop.last())

        row = view.rows[0]
        await self.press_action("i")
        await self.pilot.press("y")
        assert await self.settle(lambda: view.composed is not None)
        expected = f"sudo apt install {row.name}"
        seen: list[str] = []
        original = osc52.emit

        def record(app, text: str, **kwargs):
            seen.append(text)
            return original(app, text, **kwargs)

        import nhsd.apps.packages.view as view_module

        view_module.osc52.emit = record
        self.addCleanup(setattr, view_module.osc52, "emit", original)
        await self.pilot.press("c")
        await self.pilot.pause()
        self.assertEqual(seen, [expected], "P9's seam is handed exactly the composed text")
        self.assertIn("Copied:", desktop.last())
        for vector in launcher.vectors:
            self.assertNotIn("sudo", vector, vector)

    async def test_no_flow_ever_hands_the_launcher_an_elevated_or_shell_vector(self):
        responses = [(0, RANGE_OUT, ""), (0, NONE_OUT, ""), (0, SEARCH_OUT, ""),
                     (0, DETAIL_CURL, ""), (0, row_line("adbd"), ""), (100, "", REFUSAL_ERR)] * 3
        view, launcher, _desktop = await self.open_view(responses)
        await self.answer()
        for key in ("i", "y", "u", "y", "x", "y", "r", "2", "c", "question_mark"):
            await self.pilot.press(key)
            await self.pilot.pause(0.05)
        await self.pilot.pause(0.4)
        for vector in launcher.vectors:
            joined = " ".join(vector)
            self.assertNotIn("sudo", joined, vector)
            self.assertNotIn("pkexec", joined, vector)
            self.assertNotIn("shell", joined, vector)
            self.assertNotIn("--assume-yes", joined, vector)
            self.assertNotIn("-c", vector, vector)
            self.assertNotIn("sh", vector, vector)
        transaction_vectors = [v for v in launcher.vectors if v[0] == "apt"]
        self.assertEqual(len(transaction_vectors), 3)
        for vector in transaction_vectors:
            self.assertLessEqual(len(vector), 3, "one verb, one validated name (§9)")


class StandaloneReportingTest(ViewFixture):
    """A window mounted without a desktop falls back to `App.notify`, markup-off (§9)."""

    async def open_standalone(self) -> PackagesView:
        launcher = RecordingLauncher([(0, RANGE_OUT, ""), (100, "", REFUSAL_ERR)])
        view = PackagesView(AptService(launcher, AptTools()), desktop=None)
        self.view, self.launcher = view, launcher
        self.app = PackagesApp(view)
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        self.addAsyncCleanup(self._close_session)
        await self.pilot.pause()
        notices: list[str] = []
        original = self.app.notify

        def spy(message: str, **kwargs):
            notices.append(f"{kwargs.get('severity')}|{kwargs.get('markup')}|{message}")
            return original(message, **kwargs)

        self.app.notify = spy  # type: ignore[method-assign]
        self.notices = notices
        return view

    async def test_reports_reach_app_notify_with_markup_disabled(self):
        view = await self.open_standalone()
        assert await self.settle(lambda: view.result is not None)
        await self.pilot.press("i")
        await self.pilot.pause(0.2)
        await self.pilot.press("y")
        assert await self.settle(lambda: view.composed is not None)
        self.assertTrue(self.notices, "a standalone window still reports (§5)")
        self.assertIn("sudo apt install", self.notices[-1])
        self.assertIn("warning|False|", self.notices[-1], "untrusted text is never markup (§9)")


class RegistryIntegrationTest(unittest.IsolatedAsyncioTestCase):
    """§3's two-place rule, checked on the running desktop, plus the clean open/close gate."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.manager = self.workspace.window_manager
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    def test_the_registry_lists_the_app_and_the_package_declares_itself(self):
        self.assertIn("packages", [app_spec.id for app_spec in registry.APPS])
        self.assertEqual(len(registry.APPS), len({app_spec.id for app_spec in registry.APPS}))
        self.assertEqual(SPEC.id, "packages")
        self.assertIs(registry.spec("packages"), SPEC)

    def test_the_app_is_three_files_and_one_registry_line(self):
        package = Path(__file__).resolve().parent.parent / "nhsd" / "apps" / "packages"
        files = [item for item in package.iterdir() if item.suffix == ".py"]
        self.assertLessEqual(len(files), 3, f"apps/packages has {len(files)} python files (§2)")
        self.assertTrue(callable(SPEC.factory))
        self.assertFalse(SPEC.accepts_path, "a package viewer is not a file opener (§11 P14)")

    async def test_the_window_opens_and_closes_cleanly_on_this_machine(self):
        desktop = DesktopContext.for_app(self.app)
        assert desktop is not None
        window = await desktop.open_app("packages")
        self.assertIsNotNone(window)
        content = self.app.query_one(PackagesView)
        settled = await wait_until(lambda: content.result is not None, self.pilot, timeout=45.0)
        self.assertTrue(settled, "the package page never answered on a Debian box")
        # The host's package database is not an assertion: what must hold is that the window is a
        # window, that no capture was left behind, and that the desktop still takes its keys.
        self.assertIn(content.result.state, ("ok", "capped", "empty", "absent"))
        again = await desktop.open_app("packages")
        self.assertIs(again, window, "a singleton re-focuses instead of stacking (§3)")
        record = next(item for item in self.manager.records if item.widget is window)
        self.assertEqual(record.app_id, "packages")
        self.assertTrue(self.manager.close(record))
        await self.pilot.pause(0.3)
        self.assertEqual([launch.command for launch in desktop.launcher.running], [],
                         "no apt process is left running behind a closed window (§7)")
        self.assertEqual([launch.command for launch in desktop.launcher.launches], [],
                         "and no capture is left in the launcher's table")
        self.app.set_focus(None)
        await self.pilot.pause(0.1)
        await self.pilot.press("ctrl+p")
        await self.pilot.pause(0.3)
        from textual.command import CommandPalette

        self.assertTrue(any(isinstance(screen, CommandPalette) for screen in self.app.screen_stack),
                        "the desktop still answers its palette after the window closed (§7)")


if __name__ == "__main__":  # pragma: no cover - unittest drives the suite
    unittest.main()
