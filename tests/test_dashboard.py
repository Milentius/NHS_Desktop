"""The task manager app and its no-new-interval / identity-only / one-act gates (§11 P19's file,
repurposed by owner ruling 2027-01-01, chunk TASKMAN-1).

Five rules this file proves rather than asserts visually:

* **composition, not acquisition** — the stats strip reads `SystemService`'s cached snapshot and the
  service's existing `system_changed` signal; the window list reads the window manager and its existing
  `windows_changed` broadcast. The view owns no timer, worker, poll loop or subprocess (§8, §11 P19;
  the AST half of that guard lives in `tests/test_architecture.py` and is deliberately NOT edited by
  this chunk — both `WidgetMetricRuleTest` legs pass on merit here).
* **identity and state in the row, geometry in the detail** — one row per open app window prints the
  glyph, the title, the state *word*, the workspace number and the focused marker, and prints no
  geometry; the inline detail prints geometry and running-since, read at expand time. Both sides are
  pinned, because a ruling that is only half-tested is a preference (ruling 2/4).
* **the user initiates every change** — a click inside this window never raises this window, `ctrl`
  focuses a window, and the keyboard reaches all of it. The `ctrl` evidence is stated at two levels and
  honestly bounded: the SGR packet is proven at the parser, the widget handler is proven with a
  constructed `MouseUp`, and the real terminal is the owner's hand-verify (recon C.2: `Pilot.click`
  fakes the `Click` and bypasses the parser, so it is not wire evidence).
* **the chrome costs what it says** — the copied `Section` carries every BM4-FIX finding, asserted at
  the ANSI tier *and* the full-colour tier, and every direct child of the rows column states its own
  height so no row can silently absorb the column's slack.
* **geometry** — renders at both required terminal-size pairs, clamps to the 32×8 window minimum, and
  below the 80×24 floor `TooSmallScreen` owns the screen. A value the desktop does not have prints `?`,
  never a fabricated zero (§6: report, don't hide).

`tests.helpers.ServiceHarness` mounts views into a real screen with a `Signal` owner (§0 P1 addendum);
the live-desktop cases drive `NhsdApp` exactly as the registry does, so the singleton, taskbar, focus
and close paths are the real ones. Synthetic `/proc` fixtures mean nothing here depends on this box's
numbers — except the disk fixture, deliberately a dead mount so a published key cannot drift with the
machine's filesystem the way §11 P2's own publish test learned.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest
from contextlib import suppress
from pathlib import Path
from unittest import mock

from rich.markup import escape
from textual import events
from textual.containers import Horizontal
from textual.geometry import Region, Size
from textual.css.scalar import Unit
from textual.widgets import Sparkline, Static

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps.dashboard import SPEC
from nhsd.apps.dashboard.view import (
    FOCUS_KEY,
    FOCUSED_MARK,
    MIN_ROW_COLS,
    ROW_FIXED_COLS,
    STRIP,
    UNFOCUSED_MARK,
    DashboardView,
    Section,
    TaskRow,
    detail_lines,
    row_line,
    tile_value,
)
from nhsd.apps.registry import APPS, spec
from nhsd.services.system import DiskUsage, SystemSnapshot, SystemService
from nhsd.settings import Config, SystemSettings, ThemeSettings
from nhsd.shell.toosmall import TooSmallScreen
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.metric import MetricTile
from textual._xterm_parser import XTermParser
from nhsd.wm.record import WindowRecord, WindowState
from tests.helpers import PlaceholderBody, ServiceHarness, wait_until

STAT_IDLE = "cpu  1000 0 500 8000 200 0 0 0 0 0\n"
STAT_BUSY = "cpu  1100 0 600 8300 200 0 0 0 0 0\n"
MEMINFO = "MemTotal:   8000000 kB\nMemAvailable: 6000000 kB\n"
MEMINFO_TIGHT = "MemTotal:   8000000 kB\nMemAvailable: 1000000 kB\n"

#: The two glyphs `hkey` can draw (BM4-FIX's `RULE_GLYPHS`, carried with the chrome pattern it pins).
RULE_GLYPHS = "\u2594\u2581"


def isolated_env(root: Path) -> dict[str, str]:
    """P13's harness law: nothing in a desktop case may read this box's real user directories."""
    return {
        "HOME": str(root / "home"),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CONFIG_DIRS": str(root / "etc" / "xdg"),
        "TERM": "xterm",
        "COLORTERM": "",
    }


def rule_lines(widget) -> list[tuple[int, str]]:
    """The rows of `widget`'s OWN box that carry a border-rule glyph — empty is the claim.

    BM4-FIX's helper, carried across with the finding it pins: the surviving rule was drawn by the
    `Section` one row ABOVE its `CollapsibleTitle`, so a title-only render passes on an unfixed tree
    while the line is still on screen.
    """
    box = widget.render_lines(Region(0, 0, widget.region.width, widget.region.height))
    lines = ["".join(seg.text for seg in strip) for strip in box]
    return [(i, line) for i, line in enumerate(lines)
            if any(char in line for char in RULE_GLYPHS)]


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def snapshot(**overrides) -> SystemSnapshot:
    """A fixed, fully populated snapshot — the readers are tested on known numbers."""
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
        disks=(DiskUsage("/", 1000, 400, 600, 40.0),),
        net_rx_bytes=5_000_000,
        net_tx_bytes=2_500_000,
        net_rx_rate=1024.0,
        net_tx_rate=512.0,
    )
    base.update(overrides)
    return SystemSnapshot(**base)


def record(**overrides) -> WindowRecord:
    """A fixed window record for the pure row/detail builders — no desktop, no clock."""
    base = dict(
        id="win-7",
        title="Files",
        x=3,
        y=4,
        cols=48,
        rows=12,
        app_id="files",
        workspace=0,
        opened_at=1_700_000_000.0,
    )
    base.update(overrides)
    return WindowRecord(**base)


class DashboardHarness(ServiceHarness):
    """A live screen + a synthetic `/proc` service, so no case reads this box."""

    async def show(self, widget):
        await self.app.screen.mount(widget)
        await self.settle()
        return widget

    def service(self, root: Path, *, live_disk: bool = False, **settings) -> SystemService:
        proc = root / "proc"
        _write(proc / "stat", STAT_IDLE)
        _write(proc / "meminfo", MEMINFO)
        _write(proc / "uptime", "90061.00 12345.00\n")
        _write(proc / "net/dev", "lo: 1 0 0 0 0 0 0 0 1 0 0 0 0 0 0 0\n")
        _write(root / "os-release", 'PRETTY_NAME="Test Linux"\n')
        # The dead mount keeps the published key constant for the diff tests (P2's own publish test
        # documents why a tmpdir mount drifts); `live_disk` is for the one case that wants a real,
        # readable filesystem.
        return SystemService(
            self.owner,
            SystemSettings(**settings),
            proc_root=proc,
            os_release_path=root / "os-release",
            thermal_root=root / "no-thermal",
            ip_probe=lambda: None,
            hostname="testhost",
            mounts=(str(root) if live_disk else "/nhsd-not-a-mount",),
        )

    def tiles(self, view):
        """Strip tiles by source key."""
        return {key: view.query_one(f"#dashboard-tile-{key}", MetricTile) for _l, key in STRIP}


class StripCompositionTest(unittest.TestCase):
    """The strip is declarative `(label, source-key)` data over the real schema (ruling 1)."""

    def test_the_strip_declares_the_three_ruled_metrics_in_order(self):
        """RETARGETED from `test_the_six_required_metrics_are_declared_in_order`: ruling 1 keeps a
        compact strip of uptime, load and memory, so the declaration is those three, in that order."""
        self.assertEqual(
            [label for label, _key in STRIP],
            ["up", "load", "mem"],
        )
        self.assertEqual([key for _label, key in STRIP], ["uptime", "load", "memory"])

    def test_the_strip_set_is_pure_data(self):
        """RETARGETED from `test_the_tile_set_is_pure_data`: same rule, smaller set."""
        self.assertIsInstance(STRIP, tuple)
        for entry in STRIP:
            self.assertEqual(len(entry), 2, "each tile is (label, source-key)")
            self.assertTrue(all(isinstance(part, str) and part for part in entry))

    def test_every_source_key_has_a_reader_and_renders_the_real_field(self):
        """RETARGETED from the six-key version: each surviving key maps to its real `SystemSnapshot`
        field and renders it the way `apps/system` words the same number."""
        snap = snapshot()
        self.assertEqual(tile_value("uptime", snap), "1d 1h 1m")
        self.assertEqual(tile_value("load", snap), "0.10")
        self.assertEqual(tile_value("memory", snap), "6.0G/8.0G")

    def test_a_missing_value_is_a_question_mark_not_a_zero(self):
        """RETARGETED from the six-key version: the `?` rule governs everything this window shows."""
        empty = snapshot(
            load=None, memory_available=None, memory_total=None, uptime_seconds=None,
        )
        for _label, key in STRIP:
            self.assertEqual(tile_value(key, empty), "?", f"{key} fabricated a value")
        self.assertEqual(tile_value("uptime", None), "?", "no snapshot printed a number")

    def test_no_per_app_metric_is_declared_read_or_fabricated(self):
        """RETARGETED from `test_an_unreadable_disk_reports_the_kernel_error`, whose subject (the disk
        tile) left with ruling 1 — and whose claim survives where the feature lives
        (`tests/test_apps.py:162` still pins the kernel error word in the System app's text).

        The replacement pins the other half of ruling 3: per-app CPU, per-app RAM and child-process
        counts are not sampled anywhere in NHSD (recon E), so this app must not name, read or invent
        them. A static sweep of the package is the honest form of that promise.
        """
        package = Path(__file__).resolve().parent.parent / "nhsd" / "apps" / "dashboard"
        sources = {path.name: path.read_text(encoding="utf-8") for path in package.glob("*.py")}
        for name, text in sources.items():
            for forbidden in ("cpu_percent", "per_core", "pid", "psutil", "/proc/"):
                self.assertNotIn(
                    forbidden, text,
                    f"{name} reaches for a per-app metric the desktop does not sample (§8, ruling 3)",
                )
        self.assertEqual(
            [key for _label, key in STRIP],
            ["uptime", "load", "memory"],
            "the strip gained a metric nobody asked for",
        )

    def test_hostile_title_cannot_open_markup(self):
        """RETARGETED from `test_hostile_disk_error_cannot_open_markup` (the disk tile is gone): the
        same §9 rule now guards the string this app really reads — a window title, which a child
        program can set through OSC. The escape shape is asserted exactly as P19 asserted the disk
        tile's: brackets that could open a tag arrive backslashed and inert."""
        line = row_line(
            record(title="[red]boom"), spec("files"), selected=False, focused=False, cols=44
        )
        self.assertIn("\\[red]boom", line)
        opens = [m.start() for m in re.finditer(r"\[", line) if line[m.start() - 1] != "\\"]
        self.assertEqual(opens, [], f"a live markup tag survived in {line!r}")

    def test_hostile_window_title_is_escaped_and_control_free(self):
        """RETARGETED from `test_hostile_mount_name_is_escaped_in_the_reading_state`, which recon G
        names as the rule a window title needs: an escape byte from a child's OSC title is data, never
        a colour command and never a control character on the wire (§9)."""
        hostile = "[b]evil\x1b[31m\x00tail"
        line = row_line(record(title=hostile), spec("files"), selected=True, focused=True, cols=44)
        self.assertNotIn("\x1b", line, "a raw escape byte reached the row")
        self.assertNotIn("\x00", line, "a NUL reached the row")
        self.assertIn("\\[b]evil", line, f"the tag-shaped bracket was not escaped: {line!r}")
        self.assertTrue(line.startswith(">"), "the selection marker must survive an escaping title")
        # P19's exact escape-shape claim, retargeted from the mount name to the title: every `[` that
        # Rich could read as a tag arrives backslashed, and the title's own characters survive.
        opens = [m.start() for m in re.finditer(r"\[", line) if line[m.start() - 1] != "\\"]
        for index in opens:
            self.assertNotIn(line[index + 1], "bBiIuU/#@", f"a live tag opened at {index} in {line!r}")

    def test_dashboard_is_registered_as_a_real_app(self):
        """Survives a repurpose unchanged: the registry contract is identity, not content."""
        self.assertIs(spec("dashboard"), SPEC)
        self.assertIn(SPEC, APPS)
        self.assertEqual(SPEC.id, "dashboard")
        self.assertTrue(SPEC.singleton)

    def test_the_rename_is_cosmetic_and_the_plumbing_identity_is_unchanged(self):
        """Ruling 1, pinned: the title is the ONLY identity field that moved. `id` is the session-file
        and `window.sizes` key, `category` is the Start-menu bucket and `glyphs` are the palette's, and
        none of them changed."""
        self.assertEqual(SPEC.title, "Task Manager")
        self.assertEqual(DashboardView.window_title, "Task Manager")
        self.assertEqual(SPEC.id, "dashboard")
        self.assertEqual(SPEC.category, "system")
        self.assertEqual(SPEC.glyphs, ("d", "▦"))
        self.assertEqual(SPEC.key, "")  # §14: no chord invented; the palette and Start menu are its doors
        # §14 confirmed 2026-10-05 item 2: a spec states geometry only when it must. Ruling 6c keeps
        # the WM's pair, so this app still declares neither.
        self.assertIsNone(SPEC.default_size)
        self.assertIsNone(SPEC.min_size)


class RowModelTest(unittest.TestCase):
    """The row and the detail are pure functions of the record — asserted without a mounted widget,
    the same reason P19 kept `tile_value` free."""

    def test_a_row_shows_identity_and_state_and_no_geometry(self):
        """Ruling 2 + pin (e), the row half: title, state word, workspace number, focused marker — and
        no geometry anywhere in the line."""
        line = row_line(record(x=3, y=4, cols=48, rows=12), spec("files"),
                        selected=True, focused=True, cols=44)
        self.assertIn("Files", line)
        self.assertIn(WindowState.NORMAL.value, line)
        self.assertIn("ws1", line)
        self.assertIn(FOCUSED_MARK, line)
        self.assertTrue(line.startswith(">"), "the selected row must say so in a character")
        for geometry_text in ("3", "4", "48", "12"):
            self.assertNotIn(
                geometry_text, line.replace("ws1", "").replace("44", ""),
                f"a row leaked geometry ({geometry_text}) into its line: {line!r}",
            )

    def test_the_detail_shows_geometry_and_running_since(self):
        """Ruling 4 + pin (e), the detail half: geometry, state, workspace, running-since."""
        text = detail_lines(record(x=3, y=4, cols=48, rows=12), spec("files"), now=1_700_000_061.0)
        self.assertIn("x=3 y=4", text)
        self.assertIn("48x12", text)
        self.assertIn("normal", text)
        self.assertIn("ws1", text)
        self.assertIn("1m", text)  # one minute of running, in the shared wording
        self.assertIn("kind", text)  # the AppSpec half of the join

    def test_every_state_is_a_word_not_a_colour(self):
        """§14 / ruling 2: state is never colour-only. Each of §4's three states prints its own word,
        and the line carries no markup that a monochrome terminal would drop."""
        for state in WindowState:
            line = row_line(record(title="Files", state=state), spec("files"),
                            selected=False, focused=False, cols=44)
            self.assertIn(state.value, line, f"{state} had no word in {line!r}")
        self.assertNotIn("[", row_line(record(), spec("files"), selected=False, focused=False)
                         .replace("\\[", ""), "the row's own markers must not be markup")

    def test_the_focus_marker_is_a_character_and_only_one_row_has_it(self):
        """The focused marker is a glyph, and it follows the manager's answer for that workspace."""
        focused = row_line(record(id="win-1"), spec("files"), selected=False, focused=True, cols=44)
        other = row_line(record(id="win-2"), spec("files"), selected=False, focused=False, cols=44)
        self.assertIn(FOCUSED_MARK, focused)
        self.assertNotIn(FOCUSED_MARK, other)
        self.assertIn(UNFOCUSED_MARK, other)

    def test_the_workspace_number_is_one_based(self):
        """The taskbar's numbering (`shell/taskbar.py:324`, `[index + 1]`), so the row and the chip
        cannot disagree about which workspace a window is on."""
        self.assertIn("ws1", row_line(record(workspace=0), spec("files"),
                                      selected=False, focused=False, cols=44))
        self.assertIn("ws2", row_line(record(workspace=1), spec("files"),
                                      selected=False, focused=False, cols=44))

    def test_the_row_budget_matches_the_rendered_line(self):
        """`ROW_FIXED_COLS` is arithmetic, not decoration: everything except the title costs exactly
        that many columns AT THE WIDEST STATE WORD, so the state word cannot be pushed off the edge at
        any width. The narrower states cost less, which the second leg pins."""
        widest = row_line(
            record(title="X", state=WindowState.MINIMISED, workspace=3), spec("files"),
            selected=True, focused=True, cols=44,
        )
        self.assertEqual(len(widest), ROW_FIXED_COLS + 1,
                         f"the fixed part drifted: {widest!r}")
        narrowest = row_line(record(title="X"), spec("files"), selected=True, focused=True, cols=44)
        self.assertLess(len(narrowest), len(widest), "the state words must not all cost the same")
        self.assertEqual(len(narrowest), len(widest) - len("minimised") + len("normal"))

    def test_a_title_is_clipped_to_the_budget_and_never_wraps(self):
        """A long title is `fit()`-truncated to the columns that are left: one row, clipped, never
        reflowed (P19's rule for a height-1 Static, which is what keeps the row layout valid)."""
        line = row_line(record(title="An Extremely Long Window Title Indeed"), spec("files"),
                        selected=False, focused=False, cols=30)
        self.assertLessEqual(len(line), 30, f"the line outgrew the box: {line!r}")
        self.assertIn("…", line, "a clipped line must say it was clipped")

    def test_running_since_prints_a_question_when_nothing_was_recorded(self):
        """`WindowRecord.opened_at` is additive and defaults to None; the detail says `?`, never a
        fabricated 0 (§6, and P19's own rule)."""
        text = detail_lines(record(opened_at=None), spec("files"))
        self.assertIn("?", text)
        self.assertNotIn("(0m)", text, "an unrecorded open time was rendered as a real duration")

    def test_running_since_uses_the_shared_uptime_wording(self):
        """The strip's `up` tile and the detail's elapsed half are the same formatter, so the window
        cannot say `1d 1h 1m` about the machine and `1 day` about itself."""
        text = detail_lines(record(opened_at=1_700_000_000.0), spec("files"),
                            now=1_700_000_000.0 + 90_061.0)
        self.assertIn("1d 1h 1m", text)
        self.assertEqual(tile_value("uptime", snapshot()), "1d 1h 1m")

    def test_an_unregistered_app_id_is_reported_not_guessed(self):
        """A record can name an app the registry no longer has (a stale session entry). The row still
        prints the live title and state; the identity it cannot answer prints `?`."""
        line = row_line(record(title="Ghost", app_id="gone"), None,
                        selected=False, focused=False, cols=44)
        self.assertIn("Ghost", line)
        self.assertIn("normal", line)
        self.assertEqual(line[1], "?", "the glyph column invented an icon")
        self.assertIn("kind  ?", detail_lines(record(app_id="gone"), None))


class SgrMousePacketTest(unittest.TestCase):
    """Pin (d), the parser half: what the classic wire actually carries.

    Recon C.2 measured this and it is the load-bearing fact for `ctrl`+click: the modifier rides inside
    the SGR CSI packet, so it is a property of the mouse protocol and not of the colour tier. The
    failure mode is NOT a dropped modifier — a client that answers `?1000` but ignores `?1006` gets the
    legacy X10 form, which 8.2.8 decodes to **no event at all**. Both halves are stated here, and
    neither is wire evidence for the owner's emulator (that is his hand-verify, listed NOT VERIFIED).
    """

    def setUp(self):
        self.parser = XTermParser(debug=False)

    def test_the_sgr_press_packet_carries_the_ctrl_bit(self):
        event = self.parser.parse_mouse_code("\x1b[<16;5;7M")
        self.assertIsInstance(event, events.MouseDown)
        self.assertTrue(event.ctrl, "ESC[<16;…M lost the ctrl bit")
        self.assertFalse(event.shift)
        self.assertFalse(event.meta)
        self.assertEqual(event.button, 1)

    def test_a_plain_press_packet_carries_no_modifier(self):
        event = self.parser.parse_mouse_code("\x1b[<0;5;7M")
        self.assertIsInstance(event, events.MouseDown)
        self.assertFalse(event.ctrl)

    def test_the_release_packet_is_a_mouseup_with_the_ctrl_bit(self):
        """The event this app acts on. `app.py:4110` builds the framework's `Click` from the `MouseUp`,
        and the row reads the release directly, so the modifier the handler sees is the one the wire
        sent on the release — not a synthesised one."""
        event = self.parser.parse_mouse_code("\x1b[<16;5;7m")
        self.assertIsInstance(event, events.MouseUp)
        self.assertTrue(event.ctrl)
        self.assertEqual(event.button, 1)

    def test_shift_and_meta_decode_from_the_same_packet_family(self):
        shift = self.parser.parse_mouse_code("\x1b[<20;5;7M")
        self.assertTrue(shift.ctrl and shift.shift and not shift.meta)

    def test_the_legacy_x10_form_yields_no_event_at_all(self):
        """Stated, not assumed away: 8.2.8 has no X10 decoder, so a non-SGR client sees no mouse in
        this app either. The keyboard doors are the fallback, not a mouse hack."""
        self.assertIsNone(self.parser.parse_mouse_code("\x1b[M\x20\x24\x26"))


class DashboardViewTest(DashboardHarness):
    """The strip's data lifecycle, on P19's harness: cache at mount, signal after it, nothing else."""

    async def test_renders_from_the_cached_snapshot_before_any_signal(self):
        """Survives: initial rendering rides the cache, so a sample taken *before* mount is on screen
        AT mount. RETARGETED from the six-tile leg to the three the strip keeps — and the `?`-until-a-
        second-sample rule now has no subject here (cpu and network left with ruling 1), so the claim
        is that all three surviving tiles are real numbers the moment the view mounts."""
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            service = self.service(Path(tmp), live_disk=True)
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
            view = await self.show(DashboardView(service))
            tiles = self.tiles(view)
            self.assertEqual(set(tiles), {"uptime", "load", "memory"})
            self.assertEqual(tiles["load"].value, "1.00")
            self.assertEqual(tiles["uptime"].value, "1d 1h 1m")
            # The memory wording is the service's own conversion of the fixture's kB, so the claim
            # pinned here is the one the test is actually about: the tile shows the CACHED snapshot,
            # byte for byte, at mount (`tile_value` on that same snapshot is the same pure function).
            self.assertEqual(tiles["memory"].value, tile_value("memory", service.snapshot))
            for key, tile in tiles.items():
                self.assertNotEqual(tile.value, "?", f"{key} ignored the cached snapshot")

    async def test_a_signal_during_the_mount_turn_lands_safely(self):
        """Survives on merit: the shape of the hazard is unchanged — a publish while the view's own
        mount turn is still settling must not crash and must still land."""
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            service = self.service(Path(tmp))
            view = DashboardView(service)
            await self.app.screen.mount(view)
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
            self.assertEqual(self.tiles(view)["load"].value, "1.00")

    async def test_updates_arrive_only_through_the_existing_signal(self):
        """Survives: the strip's only update input is `system_changed`."""
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            service = self.service(Path(tmp))
            view = await self.show(DashboardView(service))
            self.assertEqual(view.paints, 0, "compose renders once; paints counts signal writes")
            seen = self.observe(service.system_changed)
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
            self.assertGreater(view.paints, 0, "a real sample must reach the tiles")
            self.assertTrue(seen, "the update must have come from the existing signal")

    async def test_an_unchanged_sample_repaints_nothing(self):
        """Survives: the service's own `display_key` is the definition of a meaningful change, so once
        every shown value has a real number, further identical ticks publish nothing."""
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            root = Path(tmp)
            service = self.service(root)
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
                await service.refresh()
                await self.settle()
                before_paints = view.paints
                before_writes = sum(tile.writes for tile in view.query(MetricTile))
                deliveries = self.observe(service.system_changed)
                for _ in range(4):
                    await service.refresh()
                    await self.settle()
            self.assertEqual(deliveries, [], "the service re-published an unchanged sample")
            self.assertEqual(view.paints, before_paints, "an unchanged tick repainted the strip")
            self.assertEqual(
                sum(tile.writes for tile in view.query(MetricTile)), before_writes,
                "an unchanged tick wrote a tile anyway",
            )

    async def test_a_republished_unchanged_snapshot_writes_no_tile(self):
        """Survives: the view-level half of the control — even a redundant delivery costs zero writes."""
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            service = self.service(Path(tmp))
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
                snapshot_now = service.snapshot
                before = sum(tile.writes for tile in view.query(MetricTile))
                paints_before = view.paints
                view.refresh_view(snapshot_now)
                view.refresh_view(snapshot_now)
            self.assertEqual(sum(tile.writes for tile in view.query(MetricTile)), before)
            self.assertEqual(view.paints, paints_before)

    async def test_one_changed_metric_writes_one_tile_not_three(self):
        """RETARGETED from `test_one_changed_metric_writes_one_tile_not_six`: §8's diff-before-write at
        tile granularity, asserted per tile, on the three tiles that remain."""
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            root = Path(tmp)
            service = self.service(root)
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
                tiles = self.tiles(view)
                writes_before = {key: tile.writes for key, tile in tiles.items()}
                _write(root / "proc" / "meminfo", MEMINFO_TIGHT)
                await service.refresh()
                await self.settle()
            self.assertEqual(tiles["memory"].writes, writes_before["memory"] + 1)
            for key in ("uptime", "load"):
                self.assertEqual(tiles[key].writes, writes_before[key], f"{key} repainted unneeded")
            self.assertIn("976.6M", tiles["memory"].value)  # 1000000 kB, human-bytes wording

    async def test_the_strip_adds_no_second_history_buffer(self):
        """RETARGETED from `test_the_sparkline_shows_the_only_history_the_service_keeps`, whose widget
        left this window with ruling 1 (and stays pinned for the consumer that kept it:
        `tests/test_metric.py::MetricSparklineTest`, `tests/test_apps.py:622`).

        The rule behind it is the one P19 recorded — "the service's deque is the single ring, a second
        buffer would be a second truth" — so this asserts the repurposed view neither shows nor keeps a
        history of its own.
        """
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            service = self.service(Path(tmp), history_samples=4)
            service.cpu_history.extend([1.0, 2.0, 3.0])
            view = await self.show(DashboardView(service))
            self.assertEqual(list(view.query(Sparkline)), [], "a trend surface came back")
            self.assertEqual(len(list(view.query(MetricTile))), len(STRIP))
            self.assertFalse(hasattr(view, "_history"), "the view kept a second ring buffer")
            self.assertEqual(list(service.cpu_history), [1.0, 2.0, 3.0],
                             "the view wrote to the service's ring — it is a consumer, not an owner")
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
            self.assertLessEqual(len(service.cpu_history), 4, "the configured ring bound moved")

    async def test_missing_proc_files_degrade_to_questions_not_crashes(self):
        """Survives: a service whose `/proc` is unreadable still renders, and prints `?` (§6)."""
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            root = Path(tmp)
            empty = root / "nothing"
            empty.mkdir()
            _write(root / "os-release", 'PRETTY_NAME="Test Linux"\n')
            service = SystemService(
                self.owner, SystemSettings(history_samples=4), proc_root=empty,
                os_release_path=root / "os-release", hostname="testhost",
                mounts=("/nhsd-not-a-mount",),
            )
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
                await service.refresh()
                await self.settle()
            tiles = self.tiles(view)
            for key in ("uptime", "memory"):
                self.assertEqual(tiles[key].value, "?", f"{key} invented a number")
            self.assertNotEqual(tiles["load"].value, "", "a shown value went blank instead of answering")

    async def test_a_sample_after_unmount_does_not_resurrect_the_view(self):
        """Survives: subscribe on mount, unsubscribe on unmount — the same rule the WM signal gets."""
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            service = self.service(Path(tmp))
            view = await self.show(DashboardView(service))
            await view.remove()
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
                await service.refresh()
                await self.settle()
            self.assertEqual(view.paints, 0, "the subscription should be gone with the widget")

    async def test_the_dashboard_owns_no_timer_of_its_own(self):
        """§8/§11 P19, and now §4's rows too: the view must not grow a tick, even after updates.

        `MessagePump._timers` is read the way P13/P5 read Textual internals: no public "what does this
        node own" accessor exists in 8.2.8, and the claim under test is exactly that this window owns
        nothing periodic.
        """
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            service = self.service(Path(tmp))
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                for _ in range(5):
                    await service.refresh()
                    await self.settle()
            self.assertEqual(len(view._timers), 0, "DashboardView created a timer (§8 ban)")

    async def test_a_view_with_no_desktop_renders_the_strip_and_no_rows(self):
        """The documented shape of the optional `desktop` hand: no window manager means no rows, and
        nothing else changes (the strip's data tests mount exactly this)."""
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            service = self.service(Path(tmp))
            view = await self.show(DashboardView(service))
            self.assertEqual(list(view.query(TaskRow)), [], "a desktop-less view invented rows")
            self.assertEqual(view.open_windows(), ())
            self.assertEqual(len(list(view.query(MetricTile))), 3)


class DashboardLongRunTest(DashboardHarness):
    """§8's structural rule proven, not assumed: fixed buffers, no growth, no leaked subs."""

    async def test_strip_counts_stay_bounded_over_a_long_run(self):
        """RETARGETED from `test_history_and_widget_counts_stay_bounded_over_a_long_run`: the same
        150-cycle soak with a *changing* signal every tick, over the surface that remains. Tiles,
        children, subscriptions and callback entries are constants; threads and fds do not grow; the
        service's ring keeps its configured bound and this view never reads it."""
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            root = Path(tmp)
            service = self.service(root, history_samples=5)
            view = await self.show(DashboardView(service))
            self.assertEqual(service.cpu_history.maxlen, 5, "the ring bound must match config")
            tiles_before = len(list(view.query(MetricTile)))
            rows_before = len(list(view.query(TaskRow)))
            children_before = len(list(view.children))
            subscriptions_before = len(service.system_changed._subscriptions)
            callbacks_before = sum(
                len(handlers) for handlers in service.system_changed._subscriptions.values()
            )
            # P12's soak family measured fds/threads as the leak detector that *precedes* RSS: nothing
            # periodic may start, so nothing may hold a fresh fd or spawn a thread per tick. The
            # baseline is taken after one priming refresh because `asyncio.to_thread` spawns its shared
            # executor thread exactly once — a constant, not a per-tick cost.
            import os as _os
            import threading

            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
            fds_before = len(_os.listdir("/proc/self/fd"))
            threads_before = len(threading.enumerate())
            cycles = 150
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                for step in range(cycles):
                    _write(root / "proc" / "stat", STAT_BUSY if step % 2 else STAT_IDLE)
                    await service.refresh()
                    if step % 10 == 0:
                        await self.settle()
                    self.assertLessEqual(
                        len(service.cpu_history), 5, "sparkline history grew past its bound (§8)"
                    )
                    self.assertEqual(service.cpu_history.maxlen, 5)
                    self.assertEqual(len(list(view.query(MetricTile))), tiles_before)
                    self.assertEqual(len(list(view.query(TaskRow))), rows_before)
                    self.assertEqual(len(list(view.children)), children_before)
                await self.settle()
            self.assertEqual(len(service.system_changed._subscriptions), subscriptions_before,
                             "updates accumulated duplicate subscriber nodes")
            self.assertEqual(
                sum(len(handlers) for handlers in service.system_changed._subscriptions.values()),
                callbacks_before, "updates accumulated duplicate callbacks",
            )
            self.assertEqual(len(view._timers), 0, "the long run grew a timer")
            self.assertEqual(len(threading.enumerate()), threads_before,
                             "the run accumulated threads (a poll loop spawning workers?)")
            self.assertLessEqual(len(_os.listdir("/proc/self/fd")), fds_before + 2,
                                 "the run leaked file descriptors (P12's soak metric)")
            self.assertLessEqual(
                sum(tile.writes for tile in view.query(MetricTile)), 3 * cycles,
                "the strip rewrote every tile on every tick (no diff before the write)",
            )

    async def test_close_and_reopen_leaks_no_subscription_or_timer(self):
        """Survives, retargeted to the surface that remains: subscriptions go 1 → 0 → 1, the reopened
        view is a fresh object that paints, and it owns no timers."""
        with tempfile.TemporaryDirectory(prefix="nhsd-taskman-") as tmp:
            root = Path(tmp)
            service = self.service(root)
            view = await self.show(DashboardView(service))
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                await service.refresh()
                await self.settle()
            await view.remove()
            await self.settle()
            self.assertEqual(len(service.system_changed._subscriptions), 0,
                             "a closed task manager left a subscription behind")
            reopened = await self.show(DashboardView(service))
            self.assertEqual(len(service.system_changed._subscriptions), 1)
            self.assertIsNot(reopened, view, "reopen must build a fresh view, not revive the old")
            self.assertEqual(len(reopened._timers), 0)
            with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
                # A delivery that actually changes something the strip shows: the service's own
                # diff-before-publish means an identical tick legitimately reaches nobody, which is
                # the previous test's claim, not this one's.
                _write(root / "proc" / "meminfo", MEMINFO_TIGHT)
                await service.refresh()
                await self.settle()
            self.assertGreater(reopened.paints, 0, "the reopened view must be live")


class TaskManagerDesktopBase(unittest.IsolatedAsyncioTestCase):
    """Shared live-desktop plumbing: a real `NhsdApp`, the real registry door, the real WM."""

    size = (80, 24)

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="nhsd-taskman-desktop-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        patches = mock.patch.dict(os.environ, isolated_env(Path(self._tmp)), clear=False)
        patches.start()
        self.addCleanup(patches.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        self.addAsyncCleanup(self._close)
        await self.pilot.pause()
        self.context = self.app.screen.context
        self.manager = self.app.screen.window_manager

    async def _close(self) -> None:
        with suppress(Exception):
            await self._session.__aexit__(None, None, None)

    async def settle(self, turns: int = 4) -> None:
        for _ in range(turns):
            await self.pilot.pause()

    async def open_task_manager(self):
        window = await self.context.open_app("dashboard")
        await self.settle()
        self.assertIsInstance(window.record.content, DashboardView)
        return window.record

    async def open_other(self, app_id: str, *, geometry=None):
        """Open another app and (optionally) move it clear of the task manager's own body, so a
        coordinate click really lands on a row: windows overlap by cascade, and a click that hits the
        window on top is a test of the wrong window (measured while writing this file)."""
        record = (await self.context.open_app(app_id)).record
        await self.settle()
        if geometry is not None:
            self.manager.apply_desired(record, *geometry)
            await self.settle()
        return record

    def rows(self, view):
        return list(view.query(TaskRow))

    def column(self, view):
        return view.query_one("#task-rows")


class DashboardDesktopTest(TaskManagerDesktopBase):
    """Geometry + live-desktop lifecycle at both required terminal-size pairs (§4)."""

    async def test_opens_in_a_window_with_valid_geometry(self):
        """Survives; the title literal retargets (`Dashboard` → `Task Manager`), which is the whole of
        ruling 1's change."""
        rec = await self.open_task_manager()
        self.assertEqual(rec.title, "Task Manager")
        self.assertIsInstance(rec.content, DashboardView)
        area_cols, area_rows = self.manager.area
        self.assertGreaterEqual(rec.x, 0)
        self.assertGreaterEqual(rec.y, 0)
        self.assertLessEqual(rec.x + rec.cols, area_cols)
        self.assertLessEqual(rec.y + rec.rows, area_rows)
        self.assertGreaterEqual(rec.cols, rec.min_cols)
        self.assertGreaterEqual(rec.rows, rec.min_rows)

    async def test_the_strip_and_three_rows_mount_at_this_size(self):
        """RETARGETED from `test_all_six_tiles_and_the_sparkline_mount_at_this_size`: the surfaces this
        window owns now are the three strip tiles and one row per open app window."""
        rec = await self.open_task_manager()
        view = rec.content
        self.assertEqual(len(list(view.query(MetricTile))), len(STRIP))
        for tile in view.query(MetricTile):
            self.assertTrue(tile.is_mounted)
        rows = self.rows(view)
        self.assertEqual([row.record_id for row in rows], [rec.id],
                         "the task manager's own window must be a row (it is an open app window)")
        self.assertTrue(all(row.is_mounted for row in rows))

    async def test_a_live_opened_app_appears_as_a_row_and_closing_it_removes_it(self):
        """PIN (a): real desktop, refresh driven by `windows_changed`, zero new timers.

        The live leg of the no-new-interval rule: the row arrives because the manager published, not
        because anything asked. `view.refreshes` counts `windows_changed` deliveries, and the view's own
        timer set is asserted empty at both ends.
        """
        rec = await self.open_task_manager()
        view = rec.content
        timers_before = len(view._timers)
        refreshes_before = view.refreshes
        files = await self.open_other("files", geometry=(0, 12, 40, 8))
        await self.settle()
        rows = {row.record_id: row for row in self.rows(view)}
        self.assertIn(files.id, rows, "an opened app window did not become a row")
        self.assertIn("Files", rows[files.id].line)
        self.assertIn(FOCUSED_MARK, rows[files.id].line, "the newly focused window must carry the marker")
        self.assertNotIn(FOCUSED_MARK, rows[rec.id].line, "two rows claim focus at once")
        self.assertGreater(view.refreshes, refreshes_before, "the row did not arrive through the signal")
        self.assertEqual(len(view._timers), timers_before, "the row list grew a timer")

        self.manager.close(files)
        await self.settle()
        rows = {row.record_id: row for row in self.rows(view)}
        self.assertNotIn(files.id, rows, "a closed window left its row behind")
        self.assertIn(FOCUSED_MARK, rows[rec.id].line, "focus moved; the marker must follow")
        self.assertEqual(len(view._timers), 0, "the open/close cycle left a timer")

    async def test_only_app_windows_get_a_row(self):
        """Ruling 2's join is `WindowRecord.app_id` → `AppSpec`, and a launched command's window has
        `app_id is None` (§3, `apps/registry.py:191`). Those are run data, not applications, so they are
        not rows — and their absence is asserted rather than assumed."""
        rec = await self.open_task_manager()
        view = rec.content
        run = await self.manager.open(PlaceholderBody("run output"), title="run output")
        await self.settle()
        self.assertIsNone(run.app_id, "the fixture stopped being a non-app window")
        ids = [row.record_id for row in self.rows(view)]
        self.assertNotIn(run.id, ids, "a launched-command window was given a row")
        self.assertIn(rec.id, ids)

    async def test_values_flow_from_the_desktops_own_service(self):
        """Survives: the real `SystemService` (this box's `/proc`) drives real tile text."""
        rec = await self.open_task_manager()
        view = rec.content
        await self.app.screen.system.refresh()
        await self.settle()
        await self.app.screen.system.refresh()
        await self.settle()
        tiles = {tile.id: tile for tile in view.query(MetricTile)}
        self.assertNotEqual(tiles["dashboard-tile-memory"].value, "?")
        self.assertNotEqual(tiles["dashboard-tile-uptime"].value, "?")
        self.assertNotEqual(tiles["dashboard-tile-load"].value, "?")

    async def test_clamps_to_the_minimum_window_without_negative_size(self):
        """Survives, retargeted: the clamp leg is unchanged, and the tile leg now counts the strip
        while the row leg proves the list still renders and still updates at the floor."""
        rec = await self.open_task_manager()
        await self.open_other("files", geometry=(0, 12, 40, 8))
        self.manager.apply_desired(rec, 0, 0, 5, 3)
        await self.settle()
        self.assertEqual((rec.cols, rec.rows), (rec.min_cols, rec.min_rows))
        self.assertGreater(rec.cols, 2)  # border cols — content width is positive
        self.assertGreater(rec.rows, 3)  # chrome rows — content height is positive
        view = rec.content
        self.assertEqual(len(list(view.query(MetricTile))), len(STRIP))
        self.assertEqual(len(self.rows(view)), 2)
        await self.app.screen.system.refresh()
        await self.settle()

    async def test_the_floor_holds_the_strip_and_the_rows_without_a_silent_clip(self):
        """Ruling 6c's audit, pinned: at the minimum window every row is ONE row tall (no reflow), the
        state word survives the clip, and anything that does not fit is reachable by the scroll — never
        cut with no way to get to it (BM4-FIX's disjunction, applied to this column)."""
        rec = await self.open_task_manager()
        await self.open_other("files", geometry=(0, 12, 40, 8))
        await self.open_other("about", geometry=(44, 12, 36, 8))
        self.manager.apply_desired(rec, 0, 0, 5, 3)
        await self.settle()
        view = rec.content
        self.assertEqual((rec.cols, rec.rows), (32, 8), "the floor is not §14's confirmed pair")
        self.assertEqual(rec.content_size, (30, 5))
        column = self.column(view)
        rows = self.rows(view)
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(row.region.height, 1,
                             f"{row.id} reflowed to {row.region.height} rows at the floor")
            self.assertLessEqual(len(row.line), row.region.width,
                                 f"{row.id}'s line is wider than its own box: {row.line!r}")
            self.assertTrue(any(state.value in row.line for state in WindowState),
                            f"the state word fell off the edge at the floor: {row.line!r}")
        # the constant the pre-layout fallback uses is this box's real width, or it drifts
        self.assertEqual(
            column.content_region.width - column.styles.scrollbar_size_vertical, MIN_ROW_COLS,
            "MIN_ROW_COLS drifted from the measured floor",
        )
        hidden = [child.id for child in column.children
                  if not (child.region.y >= column.region.y
                          and child.region.bottom <= column.region.bottom)]
        if hidden:
            self.assertTrue(column.show_vertical_scrollbar, f"{hidden} out of view and no bar")
            self.assertGreater(column.max_scroll_y, 0, f"{hidden} out of view with nowhere to scroll")
            column.scroll_y = column.max_scroll_y
            await self.settle()
            last = column.children[-1]
            self.assertGreaterEqual(last.region.bottom, column.region.bottom,
                                    "scrolling to the end does not reach the last row")

    async def test_shrinking_the_terminal_re_clamps_everything_inside(self):
        """§4: a Resize re-clamps the set — shrink rather than orphan. Survives unchanged."""
        from textual.events import Resize

        rec = await self.open_task_manager()
        self.manager.apply_desired(rec, 0, 0, self.size[0] + 40, self.size[1] + 10)
        await self.settle()
        target = (max(80, self.size[0] - 15), max(24, self.size[1] - 3))
        self.app.post_message(Resize.from_dimensions(Size(*target), None))
        await self.settle()
        area_cols, area_rows = self.manager.area
        self.assertLessEqual(rec.cols, area_cols)
        self.assertLessEqual(rec.rows, area_rows)
        self.assertLessEqual(rec.x + rec.cols, area_cols)
        self.assertLessEqual(rec.y + rec.rows, area_rows)
        self.assertGreaterEqual(rec.x, 0)
        self.assertGreaterEqual(rec.y, 0)

    async def test_rows_are_one_per_window_in_opening_order(self):
        """The order rows appear in is the manager's opening order (§11 P23's stable walk), so raising a
        window for focus never reshuffles the list the owner is looking at."""
        rec = await self.open_task_manager()
        files = await self.open_other("files", geometry=(0, 12, 40, 8))
        about = await self.open_other("about", geometry=(44, 12, 36, 8))
        view = rec.content
        self.assertEqual([row.record_id for row in self.rows(view)], [rec.id, files.id, about.id])
        self.manager.focus(files)
        await self.settle()
        self.assertEqual([row.record_id for row in self.rows(view)], [rec.id, files.id, about.id],
                         "raising a window moved its row")

    async def test_a_signal_after_close_does_not_resurrect_the_window(self):
        """Survives: a closed view is not written to by either of the signals it used to follow."""
        rec = await self.open_task_manager()
        view = rec.content
        self.app.screen.close_window(rec)
        await self.settle()
        before_paints, before_refreshes = view.paints, view.refreshes
        with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
            await self.app.screen.system.refresh()
            await self.settle()
        self.assertEqual(view.paints, before_paints, "a closed task manager was written to")
        self.assertEqual(view.refreshes, before_refreshes, "a closed task manager still refreshed")

    async def test_the_dashboard_adds_no_tick_to_the_desktop(self):
        """§8 / §11 P19 gate 2, behavioural half: opening it changes nothing periodic.

        The workspace owns exactly two intervals (clock + system sweep — P13's pin, re-asserted
        statically in `test_architecture`). Both are *paused* for the measurement, so
        `samples`/`ticks` cannot move on wall-clock time and the assertion is deterministic even on a
        slow suite box (P13's control, hardened). Driving signal updates through the open task manager
        must leave the timer set identical, move no counter, and still paint the view — and now the
        window list too: opening and closing another app must not add a timer either.
        """
        workspace = self.app.screen
        self.assertIsInstance(workspace, WorkspaceScreen)
        names = {timer.name for timer in workspace._timers}
        self.assertLessEqual({"nhsd-clock", "nhsd-system"}, names)
        for timer in (workspace._clock, workspace._sweep):
            timer.pause()
        rec = await self.open_task_manager()
        view = rec.content
        samples_before = workspace.samples
        ticks_before = workspace.ticks
        with mock.patch("os.getloadavg", return_value=(1.0, 1.0, 1.0)):
            for _ in range(12):
                await workspace.system.refresh()
                await self.settle()
        files = await self.open_other("files", geometry=(0, 12, 40, 8))
        self.manager.close(files)
        await self.settle()
        grew = {timer.name for timer in workspace._timers} - names
        self.assertEqual(grew, set(), f"a new interval appeared with the task manager open: {grew}")
        self.assertEqual(len(view._timers), 0, "the task manager view owns a timer")
        self.assertEqual(workspace.samples, samples_before,
                         "row updates were counted as extra desktop samples (a second poll loop?)")
        self.assertEqual(workspace.ticks, ticks_before)
        self.assertGreater(view.paints, 0, "control: the updates did reach the view at all")
        self.assertGreater(view.refreshes, 0, "control: the window events did reach the view at all")

    async def test_the_dashboard_is_a_singleton_reopened_not_stacked(self):
        """Survives: §3's singleton semantics, id unchanged by ruling 1."""
        first = await self.open_task_manager()
        again = await self.context.open_app("dashboard")
        await self.settle()
        self.assertIs(again.record, first, "a second task manager window was stacked on a singleton")

    async def test_opening_from_the_palette_is_the_same_registry_door(self):
        """§3's two-place rule, used: a registry line alone made it palette-visible. RETARGETED: the
        literal is the new title, which is the whole point of the rename being cosmetic — one field,
        and both the palette and the Start menu follow it without a second edit."""
        from textual.command import CommandPalette
        from textual.widgets import OptionList

        await self.pilot.press("ctrl+p")
        await self.pilot.pause()
        palette = self.app.screen
        self.assertIsInstance(palette, CommandPalette)
        listing = palette.query_one(OptionList)
        found = await wait_until(
            lambda: any(
                "Task Manager" in str(listing.get_option_at_index(i).prompt)
                for i in range(listing.option_count)
            ),
            self.pilot,
        )
        self.assertTrue(found, "the registry line did not reach the palette under its new title")

    async def test_the_palette_and_start_menu_labels_follow_the_spec_title(self):
        """Ruling 1 asked for this to be VERIFIED, not assumed: both surfaces derive their row from
        `AppSpec.title`, so the rename needs no second edit anywhere."""
        self.assertEqual(registry.palette_label(SPEC), "▦ Task Manager")
        from nhsd.widgets import startmenu

        groups = startmenu.group_apps(APPS)
        system = next(group for group in groups if group.label == startmenu.CATEGORY_LABELS[1][1])
        self.assertIn("dashboard", {entry.app_id for entry in system.entries})
        self.assertTrue(
            any("Task Manager" in entry.label for entry in system.entries),
            "the Start menu still shows the old name",
        )


class DashboardInteractionTest(TaskManagerDesktopBase):
    """Rulings 3+4 at the real doors: clicks, modifiers, keys, and what they may not disturb."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.rec = await self.open_task_manager()
        self.view = self.rec.content
        self.files = await self.open_other("files", geometry=(0, 12, 40, 8))
        self.about = await self.open_other("about", geometry=(44, 12, 36, 8))
        self.manager.focus(self.files)
        await self.settle()

    async def test_clicking_a_row_does_not_raise_or_activate_the_task_manager(self):
        """PIN (b), first half: §4's raise-on-click is not triggered by a click inside this app's
        widgets. Stacking and activation are both asserted unchanged."""
        z_before = [r.id for r in self.manager.z_order]
        active_before = self.manager.active.id
        row = self.view.query_one(f"#task-row-{self.files.id}", TaskRow)
        await self.pilot.click(row)
        await self.settle()
        self.assertEqual(self.manager.active.id, active_before,
                         "a click inside the task manager activated it")
        self.assertEqual([r.id for r in self.manager.z_order], z_before,
                         "a click inside the task manager re-stacked it")
        self.assertIn(f"task-detail-{self.files.id}",
                      [child.id for child in self.column(self.view).children],
                      "the click did not do the thing it is supposed to do: open the detail")

    async def test_click_to_raise_still_works_for_another_window(self):
        """PIN (b), second half — §4's promise kept everywhere else: the fix is scoped to this app's
        widgets, so a click on another window's body still activates that window."""
        self.manager.focus(self.rec)
        await self.settle()
        body = self.files.content
        await self.pilot.click(body, offset=(5, 5))
        await self.settle()
        self.assertIs(self.manager.active, self.files, "click-to-raise broke for another app")

    async def test_a_detail_frame_is_a_folded_section_and_a_second_click_folds_it(self):
        """Ruling 4's toggle, and ruling 5's chrome: the detail is a `Section` (►/▼ title over its
        contents), and both doors — the row and the frame's own title — reach the same state."""
        row = self.view.query_one(f"#task-row-{self.files.id}", TaskRow)
        await self.pilot.click(row)
        await self.settle()
        section = self.view.query_one(f"#task-detail-{self.files.id}", Section)
        self.assertFalse(section.collapsed)
        title = section.query_one("CollapsibleTitle")
        painted = "".join(seg.text for seg in title.render_lines(
            Region(0, 0, title.region.width, 1))[0])
        self.assertIn("\u25bc", painted, f"the open frame did not paint its ▼ mark: {painted!r}")
        await self.pilot.click(row)
        await self.settle()
        self.assertNotIn(section.id, [c.id for c in self.column(self.view).children],
                         "the second click did not fold the detail away")

    async def test_the_detail_shows_geometry_and_running_since_and_the_row_shows_neither(self):
        """PIN (e), live leg: the same window's two surfaces, asserted on the real record."""
        self.manager.apply_desired(self.files, 6, 7, 40, 9)
        await self.settle()
        row = self.view.query_one(f"#task-row-{self.files.id}", TaskRow)
        await self.pilot.click(row)
        await self.settle()
        body = self.view.query_one(f"#task-detail-{self.files.id}-body", Static)
        self.assertIn("x=6 y=7", body.content)
        self.assertIn("40x9", body.content)
        self.assertIn("running", body.content)
        self.assertIn("normal", body.content)
        self.assertIn("ws1", body.content)
        for token in ("x=6", "y=7", "40x9"):
            self.assertNotIn(token, row.line, f"the row leaked detail data ({token}): {row.line!r}")

    async def test_geometry_is_read_at_expand_time(self):
        """Ruling 4's hand: the detail's numbers come from the record at the moment it opens. A drag
        publishes nothing (`apply_desired` — recon B.3, left alone by ruling), so a stale detail is the
        ACCEPTED cost; what is not accepted is a detail that never updates. Folding and re-opening
        re-reads it, which is the same door the user has."""
        row = self.view.query_one(f"#task-row-{self.files.id}", TaskRow)
        await self.pilot.click(row)
        await self.settle()
        body = self.view.query_one(f"#task-detail-{self.files.id}-body", Static)
        self.assertIn("x=0 y=12", body.content)
        self.manager.apply_desired(self.files, 21, 3, 40, 9)
        await self.settle()
        self.assertNotIn("x=21", body.content,
                         "a drag published to the detail — recon B.3 says apply_desired publishes nothing")
        await self.pilot.click(row)
        await self.settle()
        await self.pilot.click(row)
        await self.settle()
        again = self.view.query_one(f"#task-detail-{self.files.id}-body", Static)
        self.assertIn("x=21 y=3", again.content, "re-expanding did not re-read the record")

    async def test_ctrl_mouseup_focuses_the_window_on_the_same_workspace(self):
        """PIN (c) + PIN (d)'s widget half: a constructed `MouseUp(ctrl=True)` posted through the real
        screen routing focuses the window the row names.

        This is widget-level evidence, NOT wire evidence: `Pilot.click` synthesises a `Click` and
        bypasses the parser (`pilot.py:207`, `:462-465`), so the event is built here the way
        `XTermParser.parse_mouse_code` builds it from `ESC[<16;5;7m` — proven separately, above.
        """
        row = self.view.query_one(f"#task-row-{self.about.id}", TaskRow)
        self.assertIs(self.manager.active, self.files)
        point = (row.region.x + 2, row.region.y)
        self.app.screen.post_message(
            events.MouseUp(row, point[0], point[1], 0, 0, 1, False, False, True,
                           screen_x=point[0], screen_y=point[1])
        )
        await self.settle()
        self.assertIs(self.manager.active, self.about, "ctrl+release did not focus the row's window")
        self.assertIn(FOCUSED_MARK, self.view.query_one(f"#task-row-{self.about.id}", TaskRow).line)
        self.assertNotIn(f"task-detail-{self.about.id}",
                         [c.id for c in self.column(self.view).children],
                         "ctrl+click must focus, not open a detail")

    async def test_a_plain_mouseup_does_not_focus_anything(self):
        """The modifier really is the difference: the same event without `ctrl` toggles the detail and
        leaves the manager's focus where it was."""
        row = self.view.query_one(f"#task-row-{self.about.id}", TaskRow)
        point = (row.region.x + 2, row.region.y)
        self.app.screen.post_message(
            events.MouseUp(row, point[0], point[1], 0, 0, 1, False, False, False,
                           screen_x=point[0], screen_y=point[1])
        )
        await self.settle()
        self.assertIs(self.manager.active, self.files, "an unmodified release focused a window")
        self.assertIn(f"task-detail-{self.about.id}",
                      [c.id for c in self.column(self.view).children])

    async def test_a_parked_window_focuses_through_the_existing_open_door(self):
        """PIN (c), second and third halves: `wm.focus()` still refuses a parked record (that `False`
        at manager.py:834 is a §4 decision this chunk does not touch), and the row's route is the §3
        singleton door — which switches the workspace and activates the SAME record as one act."""
        self.manager.move_to_workspace(self.about, 1)
        await self.settle()
        self.assertEqual(self.manager.workspace, 0)
        self.assertIs(self.manager.focus(self.about), False,
                     "wm.focus() no longer refuses a cross-workspace record — §4's decision moved")
        self.assertEqual(self.manager.workspace, 0, "wm.focus() switched a workspace by itself")
        row = self.view.query_one(f"#task-row-{self.about.id}", TaskRow)
        point = (row.region.x + 2, row.region.y)
        self.app.screen.post_message(
            events.MouseUp(row, point[0], point[1], 0, 0, 1, False, False, True,
                           screen_x=point[0], screen_y=point[1])
        )
        await self.settle()
        await self.settle()
        self.assertEqual(self.manager.workspace, 1, "the parked window's row did not bring the user to it")
        self.assertIs(self.manager.active, self.about, "the parked record was not the one focused")

    async def test_the_keyboard_moves_selection_toggles_detail_and_focuses(self):
        """§7 / ruling 4: up/down pick a row, enter toggles its detail, and the focus action has a key
        route too — `f`, the one app-local chord this chunk adds (no desktop collision: enumerated in
        `view.py` against `shell/actions.py` GLOBAL and `nhsd/app.py`)."""
        self.manager.focus(self.rec)
        await self.settle()
        focused = self.app.focused
        self.assertIsInstance(focused, TaskRow,
                              "the window's keys must land on a row, not on the scroll around it")
        first_id = focused.record_id
        await self.pilot.press("down")
        await self.settle()
        self.assertEqual(self.view._selected_id, self.files.id, "down did not move the selection")
        self.assertEqual(self.app.focused.record_id, self.files.id)
        await self.pilot.press("up")
        await self.settle()
        self.assertEqual(self.view._selected_id, first_id, "up did not move the selection back")
        await self.pilot.press("enter")
        await self.settle()
        self.assertIn(f"task-detail-{first_id}", [c.id for c in self.column(self.view).children])
        await self.pilot.press("enter")
        await self.settle()
        self.assertNotIn(f"task-detail-{first_id}", [c.id for c in self.column(self.view).children])
        await self.pilot.press("down")
        await self.settle()
        await self.pilot.press(FOCUS_KEY)
        await self.settle()
        await self.settle()
        self.assertIs(self.manager.active, self.files, "the keyboard focus door did not focus")

    async def test_the_focus_key_is_app_local_and_not_a_desktop_chord(self):
        """Ruling 4 asked for the chords to be ENUMERATED before one is added. Pinned as a test so the
        next chunk cannot break it by accident: `f` binds nothing at desktop level, and the app-local set
        is exactly the four keys this window answers. The Help sheet leg is the same promise from the
        other side: §4 requires every binding be documented where the user can read it, and
        `apps/help/view.py:220` derives that tab from the VIEW class's own `BINDINGS` — which is why
        `ROW_KEYS` is declared once and read by both owners."""
        from nhsd.shell import actions
        from nhsd.apps.help.view import window_rows

        desktop_keys = {entry.key for entry in actions.GLOBAL}
        self.assertNotIn(FOCUS_KEY, desktop_keys)
        for binding in self.view.BINDINGS:
            self.assertNotIn(binding.key, desktop_keys,
                             f"{binding.key} collides with a desktop chord")
        self.assertEqual([b.key for b in TaskRow.BINDINGS], ["up", "down", "enter", FOCUS_KEY])
        self.assertEqual([b.key for b in DashboardView.BINDINGS],
                         [b.key for b in TaskRow.BINDINGS],
                         "the row and the view declared different key sets — ROW_KEYS drifted")
        title, rows, _notes = window_rows(self.rec)
        self.assertEqual([key for key, _what in rows], ["up", "down", "enter", FOCUS_KEY],
                         f"the Help sheet does not document this window's doors: {rows}")

    async def test_the_frame_corner_still_resizes_and_a_row_press_never_moves_the_window(self):
        """§4's mouse affordances survive the consumption fix: the corner grip still arms a resize (the
        one press this app deliberately hands back), and a press inside the body still starts no drag."""
        self.manager.focus(self.rec)
        await self.settle()
        window = self.rec.widget
        await self.pilot.mouse_down(window, offset=(self.rec.cols - 2, self.rec.rows - 2))
        await self.settle()
        self.assertIsNotNone(window._drag, "the resize grip stopped working inside the task manager")
        self.assertEqual(window._drag[0], "resize")
        await self.pilot.mouse_up(window, offset=(self.rec.cols - 2, self.rec.rows - 2))
        await self.settle()
        self.assertIsNone(window._drag, "the drag did not end on release")

        frozen = self.rec.geometry
        row = self.view.query_one(f"#task-row-{self.rec.id}", TaskRow)
        await self.pilot.mouse_down(row, offset=(2, 0))
        await self.pilot.pause()
        await self.pilot.mouse_up(row, offset=(2, 0))
        await self.settle()
        self.assertEqual(self.rec.geometry, frozen, "a row press moved the window")
        self.assertIsNone(window._drag)

    async def test_a_closed_window_removes_its_row_and_its_open_detail(self):
        """§6: nothing may be left on screen pointing at a record that no longer exists."""
        row = self.view.query_one(f"#task-row-{self.files.id}", TaskRow)
        await self.pilot.click(row)
        await self.settle()
        self.assertIn(f"task-detail-{self.files.id}", [c.id for c in self.column(self.view).children])
        self.manager.close(self.files)
        await self.settle()
        ids = [c.id for c in self.column(self.view).children]
        self.assertNotIn(f"task-row-{self.files.id}", ids)
        self.assertNotIn(f"task-detail-{self.files.id}", ids)
        self.assertNotIn(self.files.id, self.view._expanded)

    async def test_a_minimised_window_shows_its_state_word(self):
        """§4: minimise is a state, and the row says which one in a word (never colour-only)."""
        self.manager.minimise(self.files)
        await self.settle()
        row = self.view.query_one(f"#task-row-{self.files.id}", TaskRow)
        self.assertIn("minimised", row.line)
        self.manager.focus(self.files)
        await self.settle()
        self.assertIn("normal", self.view.query_one(f"#task-row-{self.files.id}", TaskRow).line,
                      "restoring left the stale state word behind")


class DashboardSecondSizePairTest(DashboardDesktopTest):
    """Every live-desktop case re-runs at the second required pair (100×30)."""

    size = (100, 30)


class SectionChromeCaseBase(unittest.IsolatedAsyncioTestCase):
    """PIN (f): the copied `Section`'s chrome, on the REAL desktop, at one pinned colour tier.

    BM4-FIX's harness argument, carried across because it is the reason the pins exist: the surviving
    rule is Textual's `Collapsible:ansi { border-top: hkey ansi_blue; }` (`_collapsible.py:123`), and
    `:ansi` only matches under an ANSI theme. A bare `App` runs Textual's default truecolour theme,
    where a plain `border: none` already wins — so a pin written there passes while the defect is still
    on screen. The tier is pinned, not detected, and BOTH are asserted.
    """

    size = (150, 50)
    color_system = ""
    wants_ansi: bool = True

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="nhsd-taskman-chrome-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        patches = mock.patch.dict(os.environ, isolated_env(Path(self._tmp)), clear=False)
        patches.start()
        self.addCleanup(patches.stop)
        if self.color_system:
            self.app = NhsdApp(config=Config(theme=ThemeSettings(color_system=self.color_system)))
        else:
            self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.addAsyncCleanup(self._close)
        window = await self.app.screen.context.open_app("dashboard")
        await self.pilot.pause()
        self.manager = self.app.screen.window_manager
        self.record = window.record
        self.view = self.record.content
        self.assertIsInstance(self.view, DashboardView)
        # two more windows, so the column really holds rows and at least one open frame
        self.files = (await self.app.screen.context.open_app("files")).record
        await self.pilot.pause()
        self.manager.apply_desired(self.files, 0, 14, 40, 8)
        await self.pilot.pause()
        await self._expand_first_detail()

    async def _close(self) -> None:
        with suppress(Exception):
            await self._session.__aexit__(None, None, None)

    async def _expand_first_detail(self) -> None:
        rows = list(self.view.query(TaskRow))
        self.assertTrue(rows, "no rows to expand")
        self.view.on_task_row_toggled(TaskRow.Toggled(rows[0].record_id))
        for _ in range(6):
            await self.pilot.pause()
        self.assertTrue(list(self.view.query(Section)), "the detail frame did not mount")

    async def _resize(self, width: int, height: int) -> None:
        self.manager.apply_desired(self.record, self.record.x, self.record.y, width, height)
        for _ in range(10):
            await self.pilot.pause()

    # -- shared legs (named by each subclass, never run from here) -------------------------

    async def _check_no_frame_paints_a_rule(self) -> None:
        await self._resize(120, 30)
        theme = self.app.current_theme
        self.assertEqual(theme.ansi, self.wants_ansi,
                         f"the harness did not land on the tier it claims ({self.color_system})")
        frames = list(self.view.query("Section"))
        self.assertEqual(len(frames), 1, "the detail frames the test relies on are not there")
        for frame in frames:
            with self.subTest(frame=frame.id):
                self.assertIn(frame.styles.border_top[0], ("", "none"),
                              f"{frame.id} carries a top rule: {frame.styles.border_top!r}")
                self.assertFalse(frame.styles.border,
                                 f"{frame.id} still carries a border: {frame.styles.border!r}")
                self.assertEqual(sum(frame.styles.border.spacing), 0,
                                 f"{frame.id}'s border charges a row: {frame.styles.border.spacing}")
                self.assertEqual(frame.region.height, frame.content_region.height,
                                 f"{frame.id} is taller than what it holds — a rule row survived")
                self.assertEqual(rule_lines(frame), [],
                                 f"{frame.id} paints a rule above its title: {rule_lines(frame)}")
                title = frame.query_one("CollapsibleTitle")
                self.assertIn(title.styles.border_top[0], ("", "none"),
                              f"{frame.id}'s title row carries a top rule: {title.styles.border_top!r}")
                self.assertFalse(title.styles.border, f"{frame.id}'s title row carries a border")
                self.assertEqual(rule_lines(title), [],
                                 f"{frame.id}'s title row paints a rule: {rule_lines(title)}")

    async def _check_the_gap_between_children_is_even(self) -> None:
        """One blank row above every frame except the first, which is the top of the scroll and gets
        nothing; rows sit directly under each other. The same rhythm at every window height."""
        for height in (12, 20, 30):
            with self.subTest(height=height):
                await self._resize(120, height)
                column = self.view.query_one("#task-rows")
                children = list(column.children)
                self.assertEqual(children[0].region.y, column.region.y,
                                 "the first row is not at the top of the column")
                for previous, child in zip(children, children[1:]):
                    gap = child.region.y - previous.region.bottom
                    want = 1 if isinstance(child, Section) else 0
                    with self.subTest(below=previous.id, above=child.id):
                        self.assertEqual(gap, want,
                                         f"uneven spacing: {child.id} sits {gap} rows below {previous.id}")

    async def _check_no_child_absorbs_the_slack(self) -> None:
        """D1 through the WM's own resize door: rows stay one row tall and adjacent as the window
        grows, at a size well above the floor where a 1fr defect would show."""
        for height in (12, 20, 30):
            with self.subTest(height=height):
                await self._resize(120, height)
                for row in self.view.query(TaskRow):
                    self.assertEqual(row.region.height, 1,
                                     f"{row.id} absorbed {row.region.height} rows at height {height}")
                    self.assertEqual(row.styles.height.unit, Unit.AUTO,
                                     f"{row.id} carries {row.styles.height} and absorbs slack")


class SectionChromeStandardTest(SectionChromeCaseBase):
    """The tier `$TERM=xterm` gives this box — 8 colours, `nhsd-night` with `ansi=True`, and the only
    tier on which a plain `border: none` loses the fight."""

    color_system = "standard"
    wants_ansi = True

    async def test_no_frame_paints_a_rule_at_the_ansi_tier(self) -> None:
        await self._check_no_frame_paints_a_rule()

    async def test_the_frames_are_evenly_spaced_at_the_ansi_tier(self) -> None:
        await self._check_the_gap_between_children_is_even()

    async def test_the_rows_stay_one_row_as_the_window_grows(self) -> None:
        await self._check_no_child_absorbs_the_slack()


class SectionChromeTruecolorTest(SectionChromeCaseBase):
    """The full-colour tier, where a plain type selector already won: pinned anyway, because the claim
    is 'no Section paints a rule AT EITHER TIER' (BM1a's lesson for the `Button:ansi` borders, and
    BM4-FIX's for `Collapsible:ansi`)."""

    color_system = "truecolor"
    wants_ansi = False

    async def test_no_frame_paints_a_rule_at_the_full_colour_tier(self) -> None:
        await self._check_no_frame_paints_a_rule()

    async def test_the_frames_are_evenly_spaced_at_the_full_colour_tier(self) -> None:
        await self._check_the_gap_between_children_is_even()

    async def test_the_rows_stay_one_row_at_the_full_colour_tier(self) -> None:
        await self._check_no_child_absorbs_the_slack()


class RowsColumnAuditTest(TaskManagerDesktopBase):
    """PIN (f), the permanent audit: this app's own `1fr` gate, mirroring BM4-FIX's
    `test_no_direct_child_of_the_controls_column_is_flexible` — child COUNT pinned, so a new group in
    this column forces the audit to be re-run, and `Unit.AUTO` per child."""

    async def test_no_direct_child_of_the_rows_column_is_flexible(self):
        for size in ((120, 30), (100, 24)):
            with self.subTest(size=size):
                app = NhsdApp()
                async with app.run_test(size=size) as pilot:
                    await pilot.pause()
                    rec = (await app.screen.context.open_app("dashboard")).record
                    await app.screen.context.open_app("files")
                    await pilot.pause()
                    view = rec.content
                    column = view.query_one("#task-rows")
                    rows = list(view.query(TaskRow))
                    view.on_task_row_toggled(TaskRow.Toggled(rows[0].record_id))
                    for _ in range(6):
                        await pilot.pause()
                    children = list(column.children)
                    expected = 2 * len(rows) - 1  # every row, plus one open detail
                    self.assertEqual(
                        len(children), expected,
                        "the rows column gained or lost a group — re-run the 1fr audit",
                    )
                    for child in children:
                        with self.subTest(child=child.id):
                            self.assertIsNotNone(child.styles.height,
                                                 f"#{child.id} states no height, so it inherits 1fr")
                            self.assertEqual(child.styles.height.unit, Unit.AUTO,
                                             f"#{child.id} carries {child.styles.height} and absorbs slack")

    async def test_the_view_has_exactly_one_flexible_child_and_it_is_the_scroll(self):
        """The other half of the same rule: the scroll is ALLOWED to carry the slack (that is what a
        scroll is for), and nothing else in this view is."""
        rec = await self.open_task_manager()
        view = rec.content
        children = list(view.children)
        self.assertEqual(len(children), 2, "the view grew or lost a top-level group")
        flexible = [child for child in children
                    if child.styles.height is not None
                    and child.styles.height.unit is Unit.FRACTION]
        self.assertEqual([child.id for child in flexible], ["task-rows"],
                         f"something besides the scroll absorbs the slack: {[c.id for c in flexible]}")
        strip = view.query_one("#stats-strip")
        self.assertEqual(strip.styles.height.unit, Unit.AUTO, "the strip must size to its content")
        self.assertEqual(strip.region.height, 1, "the compact strip is not one row")


class DashboardFloorPairTest(unittest.IsolatedAsyncioTestCase):
    """The standard floor pair: 80×24 renders, 79×23 refuses (§4, P13's convention)."""

    async def test_below_the_floor_nothing_that_owns_a_surface_mounts(self):
        """Survives; the two retargeted lines are the title literal and the tile count, which is now
        the strip's three plus the one row this window necessarily has (it is itself an app window)."""
        app = NhsdApp()
        async with app.run_test(size=(79, 23)) as pilot:
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)
            app.post_message(events.Resize.from_dimensions(Size(80, 24), None))
            await pilot.pause()
            self.assertIsInstance(app.screen, WorkspaceScreen)
            window = await app.screen.context.open_app("dashboard")
            await pilot.pause()
            self.assertEqual(window.record.title, "Task Manager")
            self.assertEqual(len(list(window.record.content.query(MetricTile))), len(STRIP))
            self.assertEqual(len(list(window.record.content.query(TaskRow))), 1)


if __name__ == "__main__":
    unittest.main()
