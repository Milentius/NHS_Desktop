"""P2 views and the process-output widget (§11 P2: real data in a window, never blocking).

Three rules get tested here rather than assumed:

* the formatting functions are pure, so hostile or empty data is asserted as text;
* a view renders what a service already holds and never fetches (§1);
* a view writes to the DOM only when a rendered value moved (§8: diff-before-update).

Widget-mounted cases use `tests.helpers.ServiceHarness`, which gives a real event loop and a real
DOMNode to own Signals (architecture.md §0, P1 addendum). No assertion here depends on wall-clock
text or on what this machine's `/proc` happens to say.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.widgets import DataTable, RichLog, Sparkline, Static

from nhsd.apps.about.view import build_report
from nhsd.apps.files.view import FilesView, format_row, summarize
from nhsd.apps.system.view import SystemView, format_metrics
from nhsd.app import NhsdApp
from nhsd.services.files import EntryKind, FileService
from nhsd.services.launcher import Launch, LauncherService, ProcessState
from nhsd.services.system import DiskUsage, SystemService, SystemSnapshot
from nhsd.settings import FilesSettings, LauncherSettings, SystemSettings, default_config
from nhsd.widgets.process import ProcessOutput, process_status
from tests.helpers import ServiceHarness, python_command, wait_until


def sample(**overrides) -> SystemSnapshot:
    """A fixed, fully populated snapshot — the views are tested on known numbers, not on this box."""
    base = dict(
        sampled_at=1_700_000_000.0,
        hostname="sbc",
        system_name="Debian GNU/Linux 13 (trixie)",
        uptime_seconds=90_061.0,  # 1d 1h 1m
        load=(0.10, 0.20, 0.30),
        cores=8,
        cpu_percent=12.5,
        memory_total=8 * 1024**3,
        memory_available=6 * 1024**3,
        memory_percent=25.0,
        net_rx_bytes=5_000_000,
        net_tx_bytes=2_500_000,
        net_rx_rate=1024.0,
        net_tx_rate=512.0,
    )
    base.update(overrides)
    return SystemSnapshot(**base)


class FormatMetricsTest(unittest.TestCase):
    def test_no_sample_says_so_rather_than_printing_zeros(self):
        text = format_metrics(None)
        self.assertIn("no sample taken yet", text)
        self.assertNotIn("0.0", text)

    def test_every_available_metric_is_rendered(self):
        text = format_metrics(sample(), history=(1.0, 2.0, 3.0))
        for expected in (
            "sbc",
            "Debian GNU/Linux 13 (trixie)",
            "12.5",
            "0.10",
            "cores 8",
            "6.0G free of 8.0G",
            "25.0",
            "1.0K/s",
            "512B/s",
            "1d 1h 1m",
            "3 cpu samples",
        ):
            self.assertIn(expected, text, f"{expected!r} missing from:\n{text}")

    def test_a_missing_metric_is_a_question_mark_not_a_fabricated_zero(self):
        text = format_metrics(
            sample(
                cpu_percent=None,
                load=None,
                cores=None,
                memory_available=None,
                memory_total=None,
                memory_percent=None,
                uptime_seconds=None,
                net_rx_rate=None,
                net_tx_rate=None,
            )
        )
        self.assertIn("cpu   ?%", text)
        self.assertIn("load ?  ?  ?", text)
        self.assertIn("mem   ? free of ?", text)
        self.assertIn("net   down ?   up ?", text)
        self.assertIn("up    ?", text)
        self.assertNotIn("0.0%", text)

    def test_a_disk_row_shows_usage(self):
        text = format_metrics(sample(disks=(DiskUsage("/", 1000, 400, 600, 40.0),)))
        self.assertIn("disk  /", text)
        self.assertIn("40.0%", text)

    def test_a_disk_that_could_not_be_read_shows_the_kernel_error(self):
        text = format_metrics(
            sample(disks=(DiskUsage("/mnt/nfs", 0, 0, 0, 0.0, error="Stale file handle"),))
        )
        self.assertIn("/mnt/nfs", text)
        self.assertIn("Stale file handle", text)

    def test_untrusted_text_cannot_style_the_view_or_emit_control_characters(self):
        text = format_metrics(sample(hostname="[b]host[/b]", system_name="Linux\tafter"))
        # Rich escapes "[" as "\[", so the markup cannot open; tabs are dropped outright.
        self.assertIn("\\[b]host\\[/b]", text)
        self.assertNotIn("[b]host[/b]", text)
        self.assertNotIn("\t", text)


class AboutReportTest(unittest.TestCase):
    def setUp(self):
        self.config = default_config()

    def test_it_names_the_directories_it_touches(self):
        text = build_report(self.config)
        for label in ("config", "system", "state", "cache", "data"):
            self.assertIn(label, text)
        self.assertIn("never elevated", text)  # §9's trust model, stated in the UI

    def test_no_children_is_stated(self):
        self.assertIn("none right now", build_report(self.config))

    def test_children_are_listed_with_pid_state_and_argv(self):
        child = Launch(id=1, argv=("df", "-h"), title="df", pid=4242)
        text = build_report(self.config, children=(child,))
        self.assertIn("4242", text)
        self.assertIn("running", text)
        self.assertIn("df -h", text)

    def test_a_finished_child_is_reported_as_exited(self):
        child = Launch(
            id=2,
            argv=("false",),
            title="false",
            state=ProcessState.EXITED,
            pid=99,
            exit_code=1,
            ended_at=1_700_000_001.0,
        )
        self.assertIn("exited", build_report(self.config, children=(child,)))

    def test_control_characters_in_argv_cannot_escape_into_the_report(self):
        hostile = Launch(id=3, argv=("echo", "\x1b[2J\x07boom"), title="echo")
        text = build_report(self.config, children=(hostile,))
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\x07", text)
        self.assertIn("boom", text)  # stripped, not swallowed (§9: report, don't hide)

    def test_config_source_replaces_the_default_path(self):
        self.assertIn("/tmp/fixture.json", build_report(self.config, config_source="/tmp/fixture.json"))

    def test_no_snapshot_is_stated_not_guessed(self):
        self.assertIn("no sample taken yet", build_report(self.config, None))


class AboutAuditReportTest(unittest.TestCase):
    """§11 P13: the §9 audit rows — watched directories and the capabilities readout."""

    def setUp(self):
        self.config = default_config()

    def test_watched_directories_are_named_with_their_window(self):
        text = build_report(self.config, watched=[("/home/u/project", "Files")])
        self.assertIn("Watched directories", text)
        self.assertIn("/home/u/project", text)
        self.assertIn("Files", text)

    def test_no_watcher_is_stated_honestly(self):
        text = build_report(self.config, watched=())
        self.assertIn("none right now — no open Files window is watching", text)

    def test_capabilities_rows_render_label_value_and_source(self):
        text = build_report(
            self.config,
            capabilities=[("colour tier", "truecolor", "detected via Rich; `--version` prints this value")],
        )
        self.assertIn("Terminal capabilities", text)
        self.assertIn("colour tier", text)
        self.assertIn("truecolor", text)
        self.assertIn("--version", text)

    def test_no_capabilities_argument_keeps_the_section_absent_not_empty(self):
        """`build_report` without capability facts must not *fabricate* a section (§7 honesty)."""
        self.assertNotIn("Terminal capabilities", build_report(self.config))

    def test_the_panel_names_its_own_limits(self):
        """§9 legibility: an audit read-out, not an OS security boundary — it says so."""
        self.assertIn("not an OS security boundary", build_report(self.config))

    def test_hostile_paths_and_values_stay_data(self):
        text = build_report(
            self.config,
            watched=[("[b]evil[/b]", "Files\x1b[2J")],
            capabilities=[("mouse", "SGR\x1b[0m", "[b]note[/b]")],
        )
        self.assertNotIn("\x1b", text)
        self.assertIn("\\[b]evil\\[/b]", text)  # Rich's escape shape (P2 addendum)
        self.assertNotIn("[b]evil[/b]", text)


class CapabilityRowsTest(unittest.TestCase):
    """§7 / §11 P13: every capability line names its source; unknown reads as unknown."""

    def test_the_tier_comes_from_the_theme_service_and_names_the_override(self):
        from types import SimpleNamespace

        from nhsd.apps.about.view import capability_rows

        rows = dict(
            (label, (value, note))
            for label, value, note in capability_rows(
                SimpleNamespace(capability=SimpleNamespace(value="eight_bit"), color_system_override=""),
                app=None,
                env={"TERM": "xterm-256color"},
            )
        )
        self.assertEqual(rows["colour tier"][0], "eight_bit")
        self.assertIn("--version", rows["colour tier"][1])

    def test_a_configured_override_is_reported_as_the_override_it_is(self):
        from types import SimpleNamespace

        from nhsd.apps.about.view import capability_rows

        (_label, value, note), *_ = [
            row for row in capability_rows(
                SimpleNamespace(capability=SimpleNamespace(value="standard"), color_system_override="standard"),
                app=None,
                env={"TERM": "xterm-256color"},
            )
            if row[0] == "colour tier"
        ]
        self.assertEqual(value, "standard")
        self.assertIn("override", note)

    def test_term_and_colorterm_are_shown_as_the_environment_carries_them(self):
        from nhsd.apps.about.view import capability_rows

        rows = {label: value for label, value, _note in capability_rows(
            None, app=None, env={"TERM": "xterm", "COLORTERM": "truecolor"}
        )}
        self.assertEqual(rows["TERM"], "xterm")
        self.assertEqual(rows["COLORTERM"], "truecolor")
        self.assertEqual(rows["colour tier"], "unknown")  # no service: no guess (§7)

    def test_an_unset_environment_says_unset(self):
        from nhsd.apps.about.view import capability_rows

        rows = {label: value for label, value, _note in capability_rows(None, app=None, env={})}
        self.assertEqual(rows["TERM"], "unset")
        self.assertEqual(rows["COLORTERM"], "unset")

    def test_control_characters_in_env_cannot_escape_into_the_rows(self):
        from nhsd.apps.about.view import capability_rows

        rows = {label: value for label, value, _note in capability_rows(
            None, app=None, env={"TERM": "xte\trm\x1b[2J", "COLORTERM": "\x00"}
        )}
        self.assertNotIn("\x1b", rows["TERM"])
        self.assertNotIn("\t", rows["TERM"])
        self.assertEqual(rows["COLORTERM"], "unset")

    def test_mouse_capability_answers_the_deterministic_cases(self):
        from nhsd.apps.about.view import mouse_capability

        self.assertEqual(mouse_capability(""), "none (TERM=unset)")
        self.assertEqual(mouse_capability("dumb"), "none (TERM=dumb)")

    def test_sync_is_three_states_never_a_silent_maybe(self):
        from types import SimpleNamespace

        from nhsd.apps.about.view import capability_rows

        class HeadlessDriver:  # 8.2.8 spells the test driver exactly this name
            pass

        def sync_value(app):
            return {label: value for label, value, _ in capability_rows(None, app=app, env={})}[
                "synchronized out"
            ]

        self.assertIn("supported", sync_value(SimpleNamespace(_sync_available=True)))
        self.assertIn(
            "not negotiated (headless driver)",
            sync_value(SimpleNamespace(_sync_available=False, _driver=HeadlessDriver())),
        )
        self.assertIn("not confirmed", sync_value(_FakeLiveDriverApp()))


class _FakeLiveDriverApp:
    """A stand-in for a running app whose driver is not headless and has no DEC 2026 answer."""

    class _D:
        pass

    _driver = _D()
    _sync_available = False


class AuditHookRowsTest(unittest.TestCase):
    """§3's generic duck hooks, read by the about panel the way the shell reads `save_state`."""

    def _record(self, title, **attrs):
        from types import SimpleNamespace

        return SimpleNamespace(title=title, content=SimpleNamespace(**attrs))

    def test_watched_rows_reads_the_hook_from_every_body_that_has_one(self):
        from nhsd.apps.about.view import watched_rows
        from types import SimpleNamespace

        manager = SimpleNamespace(
            records=[
                self._record("Files", watched_directories=lambda: ("/tmp/a", "/tmp/b")),
                self._record("System"),
            ]
        )
        self.assertEqual(watched_rows(manager), [("/tmp/a", "Files"), ("/tmp/b", "Files")])

    def test_a_raising_hook_reads_as_unknown_and_never_breaks_the_report(self):
        from nhsd.apps.about.view import watched_rows
        from types import SimpleNamespace

        def boom():
            raise RuntimeError("hook exploded")

        manager = SimpleNamespace(records=[self._record("Files", watched_directories=boom)])
        rows = watched_rows(manager)
        self.assertEqual(len(rows), 1)
        self.assertIn("unknown", rows[0][0])

    def test_no_manager_is_no_rows(self):
        from nhsd.apps.about.view import child_capability_rows, watched_rows

        self.assertEqual(watched_rows(None), [])
        self.assertEqual(child_capability_rows(None), [])

    def test_child_environment_names_the_terms_the_window_will_hand_its_child(self):
        from types import SimpleNamespace

        from nhsd.apps.about.view import child_capability_rows
        from nhsd.apps.terminal.view import TerminalView
        from nhsd.services.theme import Capability
        from nhsd.settings import LauncherSettings

        view = TerminalView(None, LauncherSettings(), mode="screen", capability=Capability.EIGHT_BIT)
        self.assertEqual(
            view.child_environment(),
            "TERM=xterm-256color COLORTERM=unset · screen · tier eight_bit",
        )
        # The line face claims P7's `TERM=dumb` — what the spawn actually hands the child
        # (the launcher's PTY_TERM), not the tier table's screen-mode answer.
        dumb = TerminalView(None, LauncherSettings(), mode="line")
        self.assertEqual(dumb.child_environment(), "TERM=dumb COLORTERM=unset · line · no model, dumb per P7")
        manager = SimpleNamespace(records=[SimpleNamespace(title="Terminal", content=view)])
        rows = child_capability_rows(manager)
        self.assertEqual(rows[0][1], "TERM=xterm-256color COLORTERM=unset · screen · tier eight_bit")
        self.assertIn("pty claim", rows[0][2])

    def test_headless_driver_says_the_query_was_never_answered(self):
        from types import SimpleNamespace

        from nhsd.apps.about.view import capability_rows

        class HeadlessDriver:  # the name is the detection, as 8.2.8's own class spells it
            pass

        rows = {
            label: value
            for label, value, _note in capability_rows(
                None, app=SimpleNamespace(_driver=HeadlessDriver(), _sync_available=False), env={}
            )
        }
        self.assertIn("not negotiated (headless driver)", rows["synchronized out"])


class AboutAuditDesktopTest(unittest.IsolatedAsyncioTestCase):
    """The audit rows against the live desktop: the *actual* watch, the *actual* source."""

    async def asyncSetUp(self) -> None:
        import tempfile

        self._tmp = tempfile.TemporaryDirectory(prefix="nhsd-about-audit-")
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.home = root / "home"
        self.home.mkdir()
        patcher = mock.patch.dict(
            "os.environ",
            {
                "HOME": str(self.home),
                "XDG_CONFIG_HOME": str(root / "config"),
                "XDG_STATE_HOME": str(root / "state"),
                "XDG_CACHE_HOME": str(root / "cache"),
                "XDG_DATA_HOME": str(root / "data"),
            },
            clear=False,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = NhsdApp()
        self._context = self.app.run_test(size=(100, 30))
        self.pilot = await self._context.__aenter__()
        self.addAsyncCleanup(self._close)
        await self.pilot.pause()

    async def _close(self) -> None:
        try:
            await self._context.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    async def _open(self, app_id: str):
        await self.app.screen.context.open_app(app_id)
        await self.pilot.pause()
        return self.app.screen.window_manager.record_for_app(app_id)

    async def test_about_lists_the_watched_directory_while_files_is_open(self):
        """Acceptance 5, on the real service: Files open → About names its actual watch."""
        files_record = await self._open("files")
        self.assertTrue(
            await wait_until(lambda: files_record.content.loads > 0, self.pilot),
            "the files window never finished its first scan",
        )
        watched = files_record.content.watched_directories()
        self.assertEqual(len(watched), 1, "DirectoryWatch holds exactly one path (§11 P4)")
        about_record = await self._open("about")
        await self.pilot.pause()
        text = str(about_record.content.content)
        self.assertIn("Watched directories", text)
        self.assertIn(watched[0], text, "the about panel must show the path the watcher holds")
        self.assertIn("Files", text)

    async def test_about_follows_the_watch_when_files_closes(self):
        files_record = await self._open("files")
        self.assertTrue(await wait_until(lambda: files_record.content.loads > 0, self.pilot))
        about_record = await self._open("about")
        await self.pilot.pause()
        self.assertIn(str(self.home), str(about_record.content.content))
        self.app.screen.close_window(files_record)
        await self.pilot.pause()
        text = str(about_record.content.content)
        self.assertIn("none right now", text, "a closed Files window must leave a stale row (§8 event-driven)")

    async def test_about_reports_the_same_colour_tier_as_version(self):
        """Acceptance 6: one source of truth — the *desktop's* About text equals `--version`."""
        from nhsd.__main__ import detected_colour_system

        about_record = await self._open("about")
        await self.pilot.pause()
        text = str(about_record.content.content)
        tier = detected_colour_system()  # what `--version` prints right now, same process env
        self.assertIn("colour tier", text)
        self.assertIn(tier, text, f"--version says {tier!r}; About says:\n{text}")
        # And the theme service the shell renders with is that same answer (§7 never-trust-TERM).
        self.assertEqual(self.app.screen.theme_service.capability.value, tier)


class ServiceViewHarness(ServiceHarness):
    """Mounts a view into a live screen so `on_mount` subscriptions and DOM writes are exercised."""

    async def show(self, widget):
        await self.owner.mount(widget)
        await self.settle()
        return widget

    def proc_fixture(self, root: Path) -> SystemService:
        """A SystemService reading a synthetic `/proc`, so no test depends on this machine."""
        proc = root / "proc"
        for name, text in (
            ("stat", "cpu  1000 0 500 8000 200 0 0 0 0 0\n"),
            ("meminfo", "MemTotal:   8000000 kB\nMemAvailable: 6000000 kB\n"),
            ("uptime", "90061.00 12345.00\n"),
            ("net/dev", "lo: 1 0 0 0 0 0 0 0 1 0 0 0 0 0 0 0\n"),
        ):
            target = proc / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        release = root / "os-release"
        release.write_text('PRETTY_NAME="Test Linux"\n', encoding="utf-8")
        return SystemService(
            self.owner,
            SystemSettings(history_samples=4, disk_seconds=3600.0),
            proc_root=proc,
            os_release_path=release,
            hostname="testhost",
        )


class SystemViewTest(ServiceViewHarness):
    async def test_the_view_renders_the_first_sample(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-view-") as tmp:
            service = self.proc_fixture(Path(tmp))
            with mock.patch("os.getloadavg", return_value=(0.0, 0.0, 0.0)):
                view = await self.show(SystemView(service))
                self.assertEqual(view.paints, 0, "compose renders once; paints counts signal writes")
                await service.refresh()
                await self.settle()
            body = view.query_one("#system-metrics", Static).content
            self.assertIn("testhost", body)
            self.assertIn("Test Linux", body)
            self.assertEqual(view.paints, 1, "one change should cost exactly one DOM write")

    async def test_an_unchanged_sample_does_not_repaint(self):
        """§8: never repaint on a tick that produced no change."""
        with tempfile.TemporaryDirectory(prefix="nhsd-view-") as tmp:
            service = self.proc_fixture(Path(tmp))
            view = await self.show(SystemView(service))
            with mock.patch("os.getloadavg", return_value=(0.0, 0.0, 0.0)):
                # Two samples prime the derived values (CPU needs a previous, rates need a delta).
                await service.refresh()
                await self.settle()
                await service.refresh()
                await self.settle()
                before = view.paints
                self.assertGreater(before, 0, "priming should have painted at least once")
                for _ in range(3):
                    await service.refresh()
                    await self.settle()
                self.assertEqual(view.paints, before, "an unchanged sample repainted the window")

    async def test_a_changed_sample_repaints_exactly_once(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-view-") as tmp:
            service = self.proc_fixture(Path(tmp))
            view = await self.show(SystemView(service))
            with mock.patch("os.getloadavg", return_value=(0.0, 0.0, 0.0)):
                await service.refresh()
                await self.settle()
                await service.refresh()
                await self.settle()
                before = view.paints
                (Path(tmp) / "proc" / "meminfo").write_text(
                    "MemTotal:   8000000 kB\nMemAvailable: 1000000 kB\n", encoding="utf-8"
                )
                await service.refresh()
                await self.settle()
            self.assertEqual(view.paints, before + 1)
            self.assertIn("976.6M free", view.query_one("#system-metrics", Static).content)

    async def test_the_sparkline_carries_the_cpu_history(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-view-") as tmp:
            service = self.proc_fixture(Path(tmp))
            service.cpu_history.extend([1.0, 2.0, 3.0])
            view = await self.show(SystemView(service))
            self.assertEqual(
                list(view.query_one("#system-spark", Sparkline).data), [1.0, 2.0, 3.0]
            )

    async def test_a_sample_taken_after_unmount_does_not_resurrect_the_view(self):
        with tempfile.TemporaryDirectory(prefix="nhsd-view-") as tmp:
            service = self.proc_fixture(Path(tmp))
            view = await self.show(SystemView(service))
            await view.remove()
            with mock.patch("os.getloadavg", return_value=(0.0, 0.0, 0.0)):
                await service.refresh()
                await self.settle()
            self.assertEqual(view.paints, 0, "the subscription should be gone with the widget")


class FilesViewTest(ServiceViewHarness):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="nhsd-files-view-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write_tree(self, count: int) -> None:
        (self.root / "adir").mkdir(exist_ok=True)
        for index in range(count):
            (self.root / f"file-{index}").write_text("x", encoding="utf-8")

    async def test_the_listing_lands_in_the_table(self):
        self.write_tree(5)
        view = await self.show(FilesView(FileService(FilesSettings()), self.root))
        self.assertTrue(await wait_until(lambda: view.loads > 0, self.pilot), "scan never finished")
        self.assertEqual(view.query_one(DataTable).row_count, 6)
        status = view.query_one("#files-status", Static).content
        self.assertIn("1 dir, 5 file", status)

    async def test_directories_are_listed_before_files(self):
        self.write_tree(2)
        view = await self.show(FilesView(FileService(FilesSettings()), self.root))
        self.assertTrue(await wait_until(lambda: view.loads > 0, self.pilot))
        self.assertEqual([entry.name for entry in view.listing.entries][0], "adir")
        first_row = view.query_one(DataTable).get_row_at(0)
        self.assertIn("adir", str(first_row[0]))

    async def test_the_entry_cap_shows_as_a_cut_not_a_silent_truncation(self):
        self.write_tree(12)
        service = FileService(FilesSettings(max_entries=5))
        view = await self.show(FilesView(service, self.root))
        self.assertTrue(await wait_until(lambda: view.loads > 0, self.pilot))
        self.assertLessEqual(view.query_one(DataTable).row_count, 5)
        self.assertIn("capped", view.query_one("#files-status", Static).content)

    async def test_an_empty_directory_is_reported_as_empty(self):
        view = await self.show(FilesView(FileService(FilesSettings()), self.root))
        self.assertTrue(await wait_until(lambda: view.loads > 0, self.pilot))
        self.assertIn("empty", view.query_one("#files-status", Static).content)
        self.assertEqual(view.query_one(DataTable).row_count, 0)

    async def test_a_directory_that_is_not_there_does_not_break_the_window(self):
        view = await self.show(FilesView(FileService(FilesSettings()), self.root / "gone"))
        self.assertTrue(await wait_until(lambda: view.loads > 0, self.pilot))
        self.assertIn("No such file", view.query_one("#files-status", Static).content)
        self.assertEqual(view.query_one(DataTable).row_count, 0)

    async def test_a_directory_we_may_not_read_is_reported_not_raised(self):
        locked = self.root / "locked"
        locked.mkdir()
        (locked / "secret").write_text("x", encoding="utf-8")
        locked.chmod(0o000)
        try:
            view = await self.show(FilesView(FileService(FilesSettings()), locked))
            self.assertTrue(await wait_until(lambda: view.loads > 0, self.pilot))
            status = view.query_one("#files-status", Static).content
        finally:
            locked.chmod(0o755)
        self.assertIn("Permission denied", status)

    def test_row_formatting_marks_type_sizes_and_escapes_the_name(self):
        row = format_row("[b]naughty", EntryKind.FILE, 2048, 1_700_000_000.0)
        self.assertEqual(row[0], "\\[b]naughty")  # Rich's escape: "[" becomes "\["
        self.assertEqual(row[1], "-")
        self.assertEqual(row[2], "2.0K")
        self.assertRegex(row[3], r"^\d{4}-\d{2}-\d{2}")

    def test_entry_kind_markers(self):
        self.assertEqual(format_row("d", EntryKind.DIRECTORY, None, None)[1], "/")
        self.assertEqual(format_row("l", EntryKind.LINK, None, None)[1], "@")
        self.assertEqual(format_row("p", EntryKind.OTHER, None, None)[1], "|")

    def test_size_is_a_question_mark_when_unknown(self):
        self.assertEqual(format_row("f", EntryKind.OTHER, None, None)[2], "?")

    def test_summarize_names_the_error(self):
        service = FileService(FilesSettings())
        self.assertIn("No such file", summarize(service.list_directory(self.root / "nope"), service))


class ProcessOutputTest(ServiceHarness):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.settings = LauncherSettings(output_lines=50)
        self.launcher = LauncherService(self.owner, self.settings, notify=None)
        self.addAsyncCleanup(self.launcher.shutdown)

    async def show(self, launch) -> ProcessOutput:
        view = ProcessOutput(launch, self.launcher, self.settings)
        await self.owner.mount(view)
        await self.settle()
        return view

    async def capture_log_writes(self):
        """Spy on `RichLog.write`: what the view hands the log is the view's own responsibility."""
        captured: list[str] = []
        real = RichLog.write

        def spy(self, content, *args, **kwargs):
            captured.append(str(content))
            return real(self, content, *args, **kwargs)

        patch = mock.patch.object(RichLog, "write", spy)
        patch.start()
        self.addCleanup(patch.stop)
        return captured

    async def test_captured_stdout_reaches_the_log(self):
        captured = await self.capture_log_writes()
        launch = await self.launcher.launch(python_command("for i in range(4): print('line', i)"))
        view = await self.show(launch)
        self.assertTrue(await self.launcher.await_exit(launch))
        self.assertTrue(
            await wait_until(lambda: len(captured) >= 4, self.pilot),
            f"stdout never reached the log; wrote {captured!r}",
        )
        self.assertIn("line 0", captured)
        self.assertEqual(view.query_one("#process-log", RichLog).markup, False)

    async def test_stderr_lines_are_labelled(self):
        captured = await self.capture_log_writes()
        launch = await self.launcher.launch(
            python_command("import time, sys; time.sleep(0.2); sys.stderr.write('bad news\\n')")
        )
        await self.show(launch)
        self.assertTrue(await self.launcher.await_exit(launch))
        self.assertTrue(
            await wait_until(lambda: any("bad news" in line for line in captured), self.pilot),
            f"stderr never reached the log; wrote {captured!r}",
        )
        self.assertTrue(
            any(line.startswith("[err] ") for line in captured if "bad news" in line),
            "a stderr line must be distinguishable from stdout",
        )

    async def test_the_status_line_reports_the_exit(self):
        launch = await self.launcher.launch(python_command("print('hi')"))
        view = await self.show(launch)
        self.assertTrue(await self.launcher.await_exit(launch))
        self.assertTrue(await wait_until(lambda: "exit 0" in str(
            view.query_one("#process-status", Static).content), self.pilot))

    async def test_a_launch_that_never_started_shows_the_reason(self):
        launch = await self.launcher.launch(["nhsd-not-a-real-program-xyz"])
        view = await self.show(launch)
        status = view.query_one("#process-status", Static).content
        self.assertIn("command not found", status)
        self.assertIn("nhsd-not-a-real-program-xyz", launch.exit_text)

    async def test_control_characters_from_a_child_never_reach_the_view(self):
        captured = await self.capture_log_writes()
        launch = await self.launcher.launch(
            python_command("import sys; sys.stdout.write('\\x1b[2Jpwned\\n')")
        )
        await self.show(launch)
        self.assertTrue(await self.launcher.await_exit(launch))
        self.assertTrue(await wait_until(lambda: any("pwned" in line for line in captured), self.pilot))
        self.assertFalse(any("\x1b" in line for line in captured))

    def test_status_text_describes_each_state(self):
        running = Launch(id=1, argv=("sleep",), title="sleep", state=ProcessState.RUNNING, pid=1)
        text = process_status(running)
        self.assertIn("running", text)
        self.assertIn("stdin is closed", text, "an interactive program must say it cannot take input")
        done = Launch(
            id=2,
            argv=("true",),
            title="true",
            state=ProcessState.EXITED,
            pid=2,
            exit_code=0,
            ended_at=1_700_000_001.0,
        )
        self.assertNotIn("stdin is closed", process_status(done))
        self.assertIn("exit 0", process_status(done))
        stopped = Launch(
            id=3,
            argv=("sleep", "60"),
            title="sleep",
            state=ProcessState.STOPPED,
            pid=3,
            exit_code=-15,
            ended_at=1_700_000_001.0,
            stop_requested=True,
        )
        self.assertIn("stopped by nhsd", process_status(stopped))

    async def test_closing_the_view_releases_a_finished_launch(self):
        launch = await self.launcher.launch(python_command("print('done')"))
        view = await self.show(launch)
        self.assertTrue(await self.launcher.await_exit(launch))
        await view.remove()
        await self.settle()
        self.assertIsNone(self.launcher.get(launch.id), "closed output must not accumulate (§8)")

    async def test_a_running_child_keeps_its_record_when_the_window_closes(self):
        launch = await self.launcher.launch(python_command("import time; time.sleep(30)"))
        view = await self.show(launch)
        await view.remove()
        await self.settle()
        self.assertIsNotNone(self.launcher.get(launch.id))
        self.assertTrue(launch.alive)
        await self.launcher.stop(launch)

    async def test_a_failure_message_carries_no_control_characters(self):
        launch = await self.launcher.launch(["echo\x1b[0m"])
        self.assertIsNotNone(launch.error)
        self.assertNotIn("\x1b", launch.error)
        self.assertNotIn("\x1b", launch.command)

    def test_argv_that_is_executed_is_never_rewritten(self):
        """Sanitising display text must not touch what actually runs (§9)."""
        launch = Launch(id=1, argv=("echo", "a\x1b[0mb"), title="echo")
        self.assertEqual(launch.argv, ("echo", "a\x1b[0mb"))  # what exec sees is untouched
        # The display form loses the ESC byte — the only character a terminal acts on — and keeps the
        # rest as inert text.
        self.assertNotIn("\x1b", launch.command)
        self.assertIn("a", launch.command)
        self.assertIn("b", launch.command)
