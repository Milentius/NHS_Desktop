"""§11 P3 — launcher, registry, app lifecycle.

The gate this file has to answer, item by item:

* `ctrl-p` finds apps by fuzzy name;
* opening the same app twice focuses it instead of stacking a second window;
* an app added by a registry line *only* shows up everywhere with no other change;
* `AppSpec` geometry and `DesktopContext` are what the desktop actually opens through.

Nothing here asserts on wall-clock text (§0 project rule): windows are inspected through the window
manager's records, and the palette settles through `wait_until` rather than a fixed sleep.
"""

from __future__ import annotations

import re
import unittest
from unittest import mock

from textual.app import App
from textual.command import CommandPalette
from textual.events import Resize
from textual.geometry import Size
from textual.screen import Screen
from textual.widgets import OptionList

from nhsd.app import NhsdApp
from nhsd.apps import AppSpec, registry
from nhsd.shell.context import DesktopContext
from nhsd.shell.toosmall import TooSmallScreen
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.wm.geometry import DEFAULT_SIZE, MINIMUM_SIZE, content_size
from nhsd.wm.window import WindowLayer
from tests.helpers import PlaceholderBody, wait_until

#: A registry-only app: it is declared in this file and nowhere in `nhsd/` (§11 P3 gate).
PROBE_ID = "probe"


def probe_spec(**changes) -> AppSpec:
    """An `AppSpec` for a widget that lives in the test, not in `nhsd/apps/`."""
    defaults = {
        "id": PROBE_ID,
        "title": "Probe",
        "category": "test",
        "glyphs": ("p", "◈"),
        "factory": lambda desktop: PlaceholderBody("probe"),
    }
    defaults.update(changes)
    return AppSpec(**defaults)


def palette_options(palette: CommandPalette) -> list[str]:
    """The text of every option currently in the palette, help line folded in."""
    listing = palette.query_one(OptionList)
    return [str(listing.get_option_at_index(index).prompt) for index in range(listing.option_count)]


async def resize(pilot, columns: int, rows: int) -> None:
    pilot.app.post_message(Resize.from_dimensions(Size(columns, rows), None))
    await pilot.pause()


async def open_palette(pilot, *keys: str) -> CommandPalette:
    """`ctrl+p`, then type. The palette is a screen, so it is asserted, never assumed."""
    await pilot.press("ctrl+p")
    await pilot.pause()
    for key in keys:
        await pilot.press(key)
    screen = pilot.app.screen
    assert isinstance(screen, CommandPalette), f"ctrl+p did not open the palette ({screen!r})"
    return screen


async def choose(pilot, *keys: str) -> None:
    """Narrow the palette by typing, then take the match until the palette is gone.

    Enter is pressed until the palette closes because a single result is both a selection and a run:
    Textual consumes the first Enter to highlight/choose and only then executes (§0: consume the
    framework's behaviour rather than assuming one keystroke does everything).
    """
    palette = await open_palette(pilot, *keys)
    listing = palette.query_one(OptionList)
    assert await wait_until(lambda: listing.option_count > 0, pilot), "no palette match arrived"
    for _ in range(3):
        if not isinstance(pilot.app.screen, CommandPalette):
            return
        await pilot.press("enter")
        await pilot.pause()


class DesktopAppTest(unittest.IsolatedAsyncioTestCase):
    """Shared wiring for the tests that need a live desktop."""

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
        except Exception:  # pragma: no cover - cleanup of a torn-down app is best effort
            pass


class RegistryShapeTest(unittest.TestCase):
    """§3: the whole plugin system in v1 is a Python list of `AppSpec`."""

    def test_the_registry_is_a_tuple_of_specs(self):
        self.assertIsInstance(registry.APPS, tuple)
        self.assertTrue(registry.APPS, "an empty registry is a desktop with no apps")
        for app_spec in registry.APPS:
            self.assertIsInstance(app_spec, AppSpec)

    def test_every_spec_declares_itself_completely(self):
        seen: set[str] = set()
        for app_spec in registry.APPS:
            with self.subTest(app=app_spec.id):
                self.assertTrue(
                    app_spec.id.islower() and app_spec.id.isalnum(),
                    "ids are stable keys, used by bindings and session files (§3)",
                )
                self.assertNotIn(app_spec.id, seen, "two apps cannot share an id")
                seen.add(app_spec.id)
                self.assertTrue(app_spec.title.strip())
                self.assertTrue(app_spec.category.strip())
                self.assertEqual(len(app_spec.glyphs), 2, "(collapsed, expanded) per §3")
                self.assertTrue(all(isinstance(glyph, str) and glyph for glyph in app_spec.glyphs))
                self.assertTrue(callable(app_spec.factory))
                self.assertIsInstance(app_spec.singleton, bool)

    def test_an_app_spec_is_immutable(self):
        """§3 declares it frozen: one shared instance is read by palette, keys and context alike."""
        app_spec = registry.spec("about")
        with self.assertRaises(Exception):
            app_spec.title = "renamed"  # type: ignore[misc]

    def test_lookup_finds_and_misses_by_id(self):
        for app_spec in registry.APPS:
            self.assertIs(registry.spec(app_spec.id), app_spec)
        self.assertIsNone(registry.spec("no-such-app"))

    def test_specs_do_not_restate_the_geometry_defaults(self):
        """§14 confirmed 48x12 / 32x8 in `wm/geometry.py`; a spec overrides only when it must.

        The pin in full: no spec may *restate* the confirmed defaults (those numbers belong to
        the WM), and the only legitimate override is a window whose own parts cannot work inside
        the default frame. Four apps are in that class: `ide` — at 48 columns the 26-cell tree
        leaves the editor pane about a dozen usable text cells, and the framed toolbar's six
        buttons need a row of their own — declares `(76, 22)`, the size at which the separation
        row, the toolbar, the tabs, the tree, the dock and the shortcut sheet are all
        usable on the §7 80-column desktop (measured, in `tests/test_ide.py`'s floor case);
        `settings` — the Control Panel — declares `(64, 18)` with a `(40, 12)` floor, the
        size at which a 17-cell category rail, the heading, a group's rows and the status line
        read together (measured, in `tests/test_settings_app.py`'s 80×24 desktop test and bare
        mounts down to 46×13); and §11 Phase B1 added the two daily-driver windows: `terminal`
        `(72, 20)` — wide enough for `ls -l`/`git status` output not to wrap and tall enough to
        keep a prompt above the scrollback — and §11 Phase B1 sized `editor` for its AI panel,
        which §11 Phase E re-audited for the right-dock: the floor is
        `AI_REGION_MIN_COLS × AI_REGION_MIN_ROWS` = 72×16 (`REGION_MIN_COLS` 40, the dock's floor, + §14's 32-wide
        window minimum, and the inline body's whole-button-box 13 — AI-2's multiline composer
        +1 — + status/hint + the MENU BAR
        CHUNK's one strip row), and the default meets it EXACTLY — 76×18 pre-strip,
        **76×19** now (the strip is one more body row; AI-2's composer grew the floor to 16,
        so the default's 16 content rows now meet it with ZERO slack — the equality is PINNED
        by `tests/test_ai_region.py::RegionFloorsTest.test_the_default_editor_window_meets_the_floor_exactly`;
        `tests/test_menubar.py` measures that
        the text area still gets its 13 rows and the dock opens on a default window), so the
        docked region — inline `f5` and chat `f9` in one column — opens on
        a default window instead of declining on first use (measured in `tests/test_ai_region.py`).
        The WM's clamp still has the last word on smaller terminals. The
        overrides are named here, in the test: one an audit forgot is how §14's single source
        drifts. Every other spec keeps the WM's decision.

        Post-release 2026-12-03 adds the fifth: `calculator` `(48, 24)`. It is not a preference —
        the app's parts do not fit the default frame. The rebuilt pad is a 4×5 grid of *bordered*
        keys, so each cell is three rows: 2 display + 5 × 3 grid + 1 hint = 18 content rows, and the
        history strip the owner asked for adds 3 more; the WM's 12-row default gives 9, which is why
        the app used to draw a flat text list. 48 columns are unchanged (11 cells per key, the grid's
        own width), only the rows move, and `min_size` stays the §14 floor. Measured in
        `tests/test_calculator.py`: an 80×24 desktop clamps it to 48×21 and the grid still fits,
        while the history strip is what declines.

        C4 (2026-12-09) adds the seventh, `help`: the tabbed Help app whose parts are a tab rail plus
        a key column beside the longest chord the desktop binds. Its numbers are in the audit list
        below with the measurement, and `tests/test_help.py` proves both the default-size fit and the
        clamped narrow case — the same rule the panel and the IDE were admitted under.

        BM1 (2026-12-13) adds the eighth override and the second floor: `bashrc`, the BashRC
        Manager. A 24-cell left column (five presets, two-line preview, sample line, five
        buttons, derived hint strip, status) beside a read-only source pane and a six-row
        backups list needs (64, 18) to show both columns and the whole ladder at once; the
        floor (40, 12) is the Control Panel's proven shape. Both rungs and the fold are
        measured in `tests/test_bashrcview.py`. (Amended 2026-12-14: BM2's redesign, below,
        replaces both numbers; BM1's sentence stands as the history it is.)

        BM2 (2026-12-14, owner layout ruling) re-derives `bashrc`: the redesigned window —
        app-local menu bar (1 row), status pair (2), presets/builder band (7), full-width
        output (2) and the derived hints pair (2) — costs 14 fixed content rows before the two
        columns, so the default moves to (92, 28): content 90x25 leaves the columns 11 rows,
        exactly four button rows plus the backups label and six-row list, all whole. The
        floor moves to (80, 20): content 78x17 leaves the columns 4 rows — the four button
        rows whole, with output and backups folding by rule. BELOW the floor the window still
        opens (never a refusal) with the "widen the window" banner and the builder folded.
        All rungs, the row budget and the button PAINT are measured in
        `tests/test_bashrcview.py` (default fit at the desktop; bare mounts at the floor and
        the sub-floor rungs)."""
        from nhsd.wm.geometry import DEFAULT_SIZE, MINIMUM_SIZE

        audited_overrides = {
            "ide": (76, 22),
            "settings": (64, 18),
            "terminal": (72, 20),  # §11 Phase B1 (window defaults)
            "editor": (76, 19),    # §11 Phase E (76,18) + MENU BAR CHUNK strip row (B1 had 64×16)
            "calculator": (48, 24),  # post-release 2026-12-03 (the 4×5 key grid + history strip)
            "system": (64, 26),    # post-release 2026-12-04 (boxed 2×2 pass 2; was the pass-1
                                   # (56, 23) text-and-bars ladder — the boxes need two columns
                                   # at/above bars.py TWO_COL_INNER plus the core block's rows)
            # C4 (2026-12-09): the Help app. A 17-cell tab rail (the Control Panel's measure) beside
            # a key column that must hold `ctrl+shift+pagedown` (19) is 36 cells before a single
            # description character. Measured at (76, 22): content 74×19, pane 57, body 55 — every
            # desktop key prints whole, all 17 binding lines are unbroken, and only the three
            # longest prose extras (`ctrl+c`, `escape`, `maximise`) fold to a second line. 22 rows
            # puts the heading, the rail and thirteen key lines on screen at once; the sheet's 31
            # lines scroll, which is the degradation, not a defect. `min_size` stays the WM's: the
            # pane wraps rather than dropping words (§7's floor; `tests/test_help.py` proves the
            # clamped and tiled cases at the 80×24 desktop).
            "help": (76, 22),
            # BM1 (2026-12-13), BM2 (2026-12-14) re-derivation: the BashRC Manager — see the
            # audit paragraphs above; both numbers are measured in `tests/test_bashrcview.py`.
            "bashrc": (92, 28),
        }
        # The Control Panel's own override: a category rail (17 cells) plus grouped rows cannot
        # be read inside the WM's 48×12 default — the same audited rule the IDE's parts earned.
        # `(64, 18)` shows rail, heading, a group's rows and the status line together; the WM's
        # clamp keeps both numbers honest on smaller terminals (§7: no hard-coded screen size).
        # BM1 added `bashrc` at the settings floor (40, 12); BM2 (2026-12-14, owner ruling A)
        # raises it to (80, 20): 78x17 content is where the redesigned layout — menu bar,
        # columns, presets/builder band, full-width output, derived hints — paints whole,
        # and the sub-floor rungs keep every button visible behind the widen banner
        # (`tests/test_bashrcview.py`, the floor ladder and the paint pins).
        audited_minimums = {"settings": (40, 12), "bashrc": (80, 20)}
        for app_spec in registry.APPS:
            with self.subTest(app=app_spec.id):
                self.assertNotEqual(
                    app_spec.default_size, DEFAULT_SIZE,
                    "the §14 default belongs to wm/geometry.py, not to a spec line",
                )
                self.assertNotEqual(app_spec.min_size, MINIMUM_SIZE)
                if app_spec.id in audited_overrides:
                    self.assertEqual(app_spec.default_size, audited_overrides[app_spec.id])
                    self.assertEqual(app_spec.min_size, audited_minimums.get(app_spec.id))
                else:
                    self.assertIsNone(app_spec.default_size)
                    self.assertIsNone(app_spec.min_size)

    def test_app_keys_only_name_registered_apps(self):
        """The direction §3 allows: keys may name fewer apps than exist, never more.

        Requiring a key per app would contradict the gate ("a new app added by registry line
        only"), which `PaletteTest.test_a_registry_line_alone_is_enough` proves the other way.
        What must not happen is a binding pointing at an id the registry does not know — that
        is a key that only ever notifies "not installed".

        C1 (action registry + keymap plumbing) EXTENDS this pin, never replaces it: the chords
        are now generated from `AppSpec.key`, so the same two places are asserted BOTH ways —
        every non-empty `AppSpec.key` appears as that app's `open_app` chord at exactly that
        key, and every `open_app` chord names a registered app carrying that key (the dict
        equality is both directions in one). Same strength as the hand-written pair of
        lists it grew out of, plus the key/value agreement the generation makes testable.

        C2 ruling R1 retargets the keep-keys line by name: of the launch chords, only the
        TERMINAL one survives, so the pin that the shipped doors keep their documented chord
        runs on `terminal` alone — and every freed spec is asserted `key=""` below, so a rail
        re-appearing in either place fails. The both-ways dict equality is untouched.
        """
        chords = {
            match.group(1): binding.key
            for binding in WorkspaceScreen.BINDINGS
            if (match := re.fullmatch(r"open_app\('([^']+)'\)", binding.action))
        }
        keyed = set(chords)
        self.assertTrue(keyed, "the terminal rail vanished with C2")
        registered = {app_spec.id for app_spec in registry.APPS}
        self.assertLessEqual(
            keyed, registered, f"keys name unregistered apps: {sorted(keyed - registered)}"
        )
        # C4 retarget (named): the set grows by exactly the app the ruling re-pointed `?` at. The
        # two-places rule is asserted on BOTH of them below — every non-empty `AppSpec.key` must be
        # the generated chord and vice versa, which is the same dict equality, now with two entries.
        self.assertEqual(
            keyed, {"terminal", "help"},
            "C2 R1 leaves the terminal chord and C4 R1 re-points `?` at the Help app — no third rail",
        )
        self.assertEqual(chords["terminal"], "ctrl+t", "ctrl+t stays exactly as it is (R1)")
        self.assertEqual(
            chords["help"], "question_mark",
            "the Help app opens on the key the overlay used, unchanged (C4 R1)",
        )
        for freed in ("about", "system", "files", "search", "editor", "settings", "calculator"):
            self.assertEqual(
                registry.spec(freed).key, "", f"{freed} kept a chord C2 ruling R1 freed"
            )
        spec_chords = {app_spec.id: app_spec.key for app_spec in registry.APPS if app_spec.key}
        self.assertEqual(
            spec_chords, chords,
            "AppSpec.key and the generated open_app chords must say the same set of "
            "app→key pairs (§3's two places, both directions)",
        )
        self.assertEqual(
            len(set(chords.values())), len(chords), "two apps generated one chord"
        )


class DesktopContextTest(DesktopAppTest):
    """§3: the single object an app receives, and the only way it reaches the desktop."""

    def test_the_context_exposes_exactly_the_desktop(self):
        desktop = self.workspace.context
        self.assertIsInstance(desktop, DesktopContext)
        self.assertIs(desktop.app, self.app)
        self.assertIs(desktop.config, self.workspace.config)
        self.assertIs(desktop.wm, self.manager)
        self.assertIs(desktop.launcher, self.workspace.launcher)
        self.assertIs(desktop.system, self.workspace.system)
        self.assertIs(desktop.files, self.workspace.files)
        self.assertIs(desktop.notify, self.workspace.notify_service)

    async def test_for_app_finds_the_desktop_behind_another_screen(self):
        # The palette is pushed on top of the workspace, so `app.screen` is not the desktop and the
        # context still has to be resolvable from the app alone (§3, §4).
        self.app.push_screen(Screen())
        await self.pilot.pause()
        self.assertIsNot(self.app.screen, self.workspace)
        self.assertIs(DesktopContext.for_app(self.app), self.workspace.context)
        self.app.pop_screen()
        await self.pilot.pause()

    async def test_for_app_without_a_workspace_is_none(self):
        class BareApp(App[None]):
            ENABLE_COMMAND_PALETTE = False

            def get_default_screen(self) -> Screen:
                return Screen()

        app = BareApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            self.assertIsNone(DesktopContext.for_app(app))

    async def test_open_app_returns_the_window_and_stamps_the_record(self):
        window = await self.workspace.context.open_app("about")
        await self.pilot.pause()
        self.assertIs(window, self.manager.active.widget)
        self.assertEqual(window.record.app_id, "about")
        self.assertEqual(window.record.title, registry.spec("about").title)

    async def test_an_unknown_id_notifies_rather_than_raising(self):
        before = len(self.workspace.notify_service.history)
        window = await self.workspace.context.open_app("no-such-app")
        await self.pilot.pause()
        self.assertIsNone(window)
        self.assertEqual(self.manager.count, 0)
        self.assertEqual(len(self.workspace.notify_service.history), before + 1)
        self.assertEqual(self.workspace.notify_service.history[-1].severity.value, "warning")

    async def test_post_exit_is_a_notification_route(self):
        """§3's `post_exit(message, **params)`, confirmed 2026-10-05 to mean *post*, not *exit*.

        An app must be able to tell the user something without importing the shell (§1 rule 4).
        """
        self.workspace.context.post_exit(
            "something happened", title="Probe", severity="warning", source="probe"
        )
        await self.pilot.pause()
        note = self.workspace.notify_service.history[-1]
        self.assertEqual(note.title, "Probe")
        self.assertEqual(note.body, "something happened")
        self.assertEqual(note.severity.value, "warning")
        self.assertEqual(note.source, "probe")
        self.assertTrue(self.app.is_running, "post_exit must not exit the desktop")


class SpecGeometryTest(DesktopAppTest):
    """`AppSpec` geometry is honoured by the window manager, then clamped like anything else (§4)."""

    async def test_default_size_from_the_spec_is_used(self):
        record = await self.manager.open_spec(
            probe_spec(default_size=(36, 9)), self.workspace.context
        )
        await self.pilot.pause()
        self.assertEqual((record.cols, record.rows), (36, 9))

    async def test_minimum_size_from_the_spec_is_used(self):
        record = await self.manager.open_spec(
            probe_spec(min_size=(34, 10)), self.workspace.context
        )
        await self.pilot.pause()
        self.assertEqual((record.min_cols, record.min_rows), (34, 10))

    async def test_no_spec_size_falls_back_to_the_geometry_defaults(self):
        record = await self.manager.open_spec(probe_spec(), self.workspace.context)
        await self.pilot.pause()
        self.assertEqual((record.cols, record.rows), DEFAULT_SIZE)
        self.assertEqual((record.min_cols, record.min_rows), MINIMUM_SIZE)

    async def test_an_oversized_spec_is_clamped_into_the_desktop(self):
        record = await self.manager.open_spec(
            probe_spec(default_size=(500, 500), min_size=(200, 200)), self.workspace.context
        )
        await self.pilot.pause()
        area_cols, area_rows = self.manager.area
        self.assertLessEqual(record.cols, area_cols)
        self.assertLessEqual(record.rows, area_rows)
        self.assertLessEqual(record.y + record.rows, area_rows)

    async def test_the_opened_content_is_the_factorys_own_widget(self):
        record = await self.manager.open_spec(probe_spec(), self.workspace.context)
        await self.pilot.pause()
        self.assertIsInstance(record.content, PlaceholderBody)

    async def test_terminal_and_editor_open_at_their_spec_sizes_fully_on_screen(self):
        """§11 Phase B1's per-app defaults through the real registry door (100×30 desktop —
        roomy, so this proves the numbers themselves, not a clamp): terminal (72, 20) and
        §11 Phase E's re-audited editor, +1 row for the MENU BAR CHUNK strip = (76, 19) —
        the right-dock floor (72×16, AI-2's arithmetic) with the rows EQUAL — zero slack, the
        equality pinned by `tests/test_ai_region.py::RegionFloorsTest` — so f5/f9 open the region on a DEFAULT
        window instead of declining — and the cascade keeps both windows whole inside the
        layer. Content for the editor is (74, 16): the strip row is accounted inside the view,
        not against the WM's chrome."""
        terminal = await self.workspace.context.open_app("terminal")
        editor = await self.workspace.context.open_app("editor")
        await self.pilot.pause()
        self.assertEqual((terminal.record.cols, terminal.record.rows), (72, 20))
        self.assertEqual((editor.record.cols, editor.record.rows), (76, 19))
        area_cols, area_rows = self.manager.area
        for record in (terminal.record, editor.record):
            self.assertGreaterEqual(record.x, 0)
            self.assertGreaterEqual(record.y, 0)
            self.assertLessEqual(record.x + record.cols, area_cols, "nothing lands off-screen")
            self.assertLessEqual(record.y + record.rows, area_rows, "nothing lands off-screen")
            cols, rows = content_size(record.cols, record.rows)
            self.assertGreaterEqual(cols, 30)  # the windows' own content is usable at defaults
            self.assertGreaterEqual(rows, 12)


class FloorSpecGeometryTest(DesktopAppTest):
    """The same two specs judged where §14 says they must survive: the 80×24 supported floor."""

    size = (80, 24)

    async def test_the_two_default_sizes_fit_the_floor_and_tile_side_by_side(self):
        from nhsd.wm.geometry import TILED
        from tests.test_tiling import audit

        terminal = await self.workspace.context.open_app("terminal")
        editor = await self.workspace.context.open_app("editor")
        await self.pilot.pause()
        area_cols, area_rows = self.manager.area
        # The two shell strips (top bar, taskbar) eat rows the §20 placeholder harness does not:
        # measure against the live area, and only assert the shape the clamp must never violate.
        self.assertEqual((area_cols, area_rows), (80, 21), "desktop 80×24 minus the shell strips")
        self.assertLessEqual(area_rows, 22)
        for record in (terminal.record, editor.record):
            # Clamp behaviour (manager.open, `clamp_size` + `clamp_position`): neither default
            # exceeds the layer at this floor, so neither is shrunk; the cascade second window
            # is pushed to stay whole. Both keep content inside the 32×8 minimum floor.
            self.assertLessEqual(record.cols, area_cols)
            self.assertLessEqual(record.y + record.rows, area_rows, "fully on-screen at the floor")
            self.assertEqual((record.min_cols, record.min_rows), MINIMUM_SIZE)
        self.manager.set_layout(TILED)
        await self.pilot.pause()
        rectangles = [terminal.record.geometry, editor.record.geometry]
        audit(rectangles, area_cols, area_rows, 2)  # bounds, no overlap, exact coverage, floor
        for x, y, cols, rows in rectangles:
            self.assertLessEqual(x + cols, area_cols)
            self.assertLessEqual(y + rows, area_rows)
        # Two cells side by side: 40×22 each. Content 38×19 — usable text/output areas — and the
        # AI region (§11 Phase E floor: dock column + the editor's own minimum) declines to open
        # in that half-cell width, which is the honest shape of “everything still works at the
        # floor”: the window works, the optional dock says no rather than crushing the editor.
        for record in (terminal.record, editor.record):
            cols, rows = content_size(record.cols, record.rows)
            self.assertGreaterEqual((cols, rows), (36, 16), "content stays usable tiled")
        view = editor.record.content
        self.assertIsNone(view._region.mode)
        await self.pilot.press("f9")
        await self.pilot.pause()
        self.assertIsNone(view._region.mode,
                          "the region declines inside a 40-column tile, never overlays")
        self.assertTrue(any("widen" in note.lower() for note in view.notes))


class SingletonTest(DesktopAppTest):
    """§3: `singleton: bool = True  # re-open focuses existing window`."""

    async def test_reopening_a_singleton_focuses_it_instead_of_stacking(self):
        desktop = self.workspace.context
        first = await desktop.open_app("about")
        # C2 retarget (named): the System rail is freed (R1); the context's open door is the
        # one path the palette/tiles use, and the singleton rule under test is unchanged.
        await desktop.open_app("system")
        await self.pilot.pause()
        self.assertEqual(self.manager.active.app_id, "system")
        again = await desktop.open_app("about")
        await self.pilot.pause()
        self.assertIs(again, first, "a second window was built for a singleton app")
        self.assertEqual(self.manager.count, 2)
        self.assertEqual(self.manager.active.app_id, "about")

    async def test_a_non_singleton_app_stacks_a_second_window(self):
        desktop = self.workspace.context
        with mock.patch.object(registry, "APPS", registry.APPS + (probe_spec(singleton=False),)):
            await desktop.open_app(PROBE_ID)
            await desktop.open_app(PROBE_ID)
            await self.pilot.pause()
        self.assertEqual(self.manager.count, 2)
        self.assertEqual([record.app_id for record in self.manager.records], [PROBE_ID, PROBE_ID])

    async def test_closing_the_window_forgets_the_app_id(self):
        desktop = self.workspace.context
        window = await desktop.open_app("files")
        await self.pilot.pause()
        self.assertIsNotNone(self.manager.record_for_app("files"))
        self.assertTrue(self.manager.close(window.record))
        await self.pilot.pause()
        self.assertIsNone(self.manager.record_for_app("files"))
        reopened = await desktop.open_app("files")
        await self.pilot.pause()
        self.assertIsNot(reopened, window, "a closed singleton must open fresh")


class PaletteTest(DesktopAppTest):
    """§11 P3 gate: `ctrl-p` finds apps by fuzzy name, and opens them.

    C3 retargets this class's *exact-count* pins (named, none weakened): the palette is no
    longer "the apps and nothing else" (§14 amended by ruling R1 — see the `architecture/README.md`
    ruling row), so on the bare desktop the listing is the registry block **plus** the shell
    block derived from `shell/actions.py`, and the pin asserts that whole number, computed from
    live data — never a hand-typed constant. The app half is asserted unchanged entry for entry."""

    def _expected_bare_count(self, extra_apps: int = 0) -> int:
        """Registry apps (+`extra_apps`) + the shell block at the live workspace count; zero
        context rows because the bare desktop has no focused window (guard-tested in
        `tests/test_palette.py`)."""
        from nhsd.shell import palette

        return (
            len(registry.APPS) + extra_apps
            + len(palette.shell_entries(self.workspace.window_manager.workspace_count))
        )

    def test_the_app_level_provider_pin_is_unchanged(self):
        """C3 rename (named retarget of `test_the_registry_is_the_only_provider`): §14 item 4's
        app-level pin still holds exactly (`NhsdApp.COMMANDS == {AppCommandProvider}`, ruling
        R8); what C3 amended is the *screen* half, asserted in `tests/test_palette.py` and
        `tests/test_applications_palette.py::ProviderRegistrationTest`."""
        from nhsd.apps.registry import AppCommandProvider

        self.assertTrue(NhsdApp.ENABLE_COMMAND_PALETTE, "P3 enables the palette (§11)")
        self.assertEqual(NhsdApp.COMMANDS, {AppCommandProvider})

    async def test_ctrl_p_lists_every_registered_app(self):
        palette = await open_palette(self.pilot)
        listing = palette.query_one(OptionList)
        expected = self._expected_bare_count()
        self.assertTrue(
            await wait_until(lambda: listing.option_count == expected, self.pilot),
            f"the palette showed {listing.option_count}, expected {expected}",
        )
        options = "\n".join(palette_options(palette))
        for app_spec in registry.APPS:
            self.assertIn(app_spec.title, options)
            self.assertIn(app_spec.glyphs[1], options, "the palette icon is the expanded glyph (§3)")

    async def test_fuzzy_typing_finds_the_app(self):
        palette = await open_palette(self.pilot, "s", "y", "s")
        listing = palette.query_one(OptionList)
        self.assertTrue(
            await wait_until(lambda: listing.option_count == 1, self.pilot),
            f"'sys' matched {palette_options(palette)}",
        )
        self.assertIn("System", str(listing.get_option_at_index(0).prompt))

    async def test_choosing_a_command_opens_its_window(self):
        await choose(self.pilot, "f", "i", "l", "e", "s")
        self.assertIsInstance(self.app.screen, WorkspaceScreen, "the palette did not close")
        self.assertEqual(self.manager.count, 1)
        self.assertEqual(self.manager.active.app_id, "files")

    async def test_choosing_the_same_app_twice_focuses_the_first_window(self):
        await choose(self.pilot, "s", "y", "s")
        system_window = self.manager.active.widget
        await choose(self.pilot, "a", "b", "o", "u", "t")
        self.assertEqual(self.manager.count, 2)
        await choose(self.pilot, "s", "y", "s")
        self.assertEqual(self.manager.count, 2, "the palette stacked a second System window")
        self.assertIs(self.manager.active.widget, system_window)
        layer = self.workspace.query_one(WindowLayer)
        self.assertIs(layer.children[-1], system_window, "focus must raise (§4)")

    async def test_cancelling_the_palette_opens_nothing(self):
        await open_palette(self.pilot, "s")
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, WorkspaceScreen)
        self.assertEqual(self.manager.count, 0)

    async def test_a_registry_line_alone_is_enough(self):
        """§11 P3 gate: a new app shows up everywhere with no other change.

        `probe_spec` is declared in this file; nothing in `nhsd/` mentions its id. Appending it to
        `APPS` must be all it takes for the palette to list it and for `open_app` to build and reuse it.
        """
        with mock.patch.object(registry, "APPS", registry.APPS + (probe_spec(),)):
            # C3 retarget (named): apps + the shell block (registry.APPS here already counts the
            # probe — `registry.APPS` is read inside the patch, as the old line did).
            from nhsd.shell import palette

            expected = len(registry.APPS) + len(
                palette.shell_entries(self.workspace.window_manager.workspace_count)
            )
            palette = await open_palette(self.pilot)
            listing = palette.query_one(OptionList)
            self.assertTrue(
                await wait_until(lambda: listing.option_count == expected, self.pilot),
                "the extra app never reached the palette",
            )
            self.assertIn("Probe", "\n".join(palette_options(palette)))

            await choose(self.pilot, "p", "r", "o", "b", "e")
            self.assertEqual(self.manager.count, 1)
            self.assertEqual(self.manager.active.app_id, PROBE_ID)
            self.assertEqual(self.manager.active.title, "Probe")

            # The keyboard's door reaches the same list, with no binding added anywhere.
            await self.workspace.action_open_app(PROBE_ID)
            await self.pilot.pause()
            self.assertEqual(self.manager.count, 1, "the registry line was not enough for reuse")


class PaletteSizeGateTest(unittest.IsolatedAsyncioTestCase):
    """§4: below the floor nothing that could own a window is mounted, so the key is dead, not misled."""

    async def test_palette_is_closed_below_the_minimum_size(self):
        app = NhsdApp()
        async with app.run_test(size=(79, 23)) as pilot:
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)
            self.assertFalse(app.use_command_palette, "P3 must not offer apps there")
            await pilot.press("ctrl+p")
            await pilot.pause()
            self.assertIsInstance(app.screen, TooSmallScreen)
            self.assertEqual(len(app.screen_stack), 2, "a palette screen was pushed below the floor")

    async def test_the_key_returns_with_the_desktop(self):
        app = NhsdApp()
        async with app.run_test(size=(79, 23)) as pilot:
            await pilot.pause()
            await resize(pilot, 100, 30)
            self.assertIsInstance(app.screen, WorkspaceScreen)
            self.assertTrue(app.use_command_palette)
            workspace = app.screen  # captured BEFORE the palette opens (screen changes)
            palette = await open_palette(pilot)
            listing = palette.query_one(OptionList)
            # C3 retarget (named): the returned palette is the apps block *and* the shell block
            # (bare desktop — no focused window, so no context rows, guard-tested in
            # `tests/test_palette.py`).
            from nhsd.shell import palette as palette_module

            expected = len(registry.APPS) + len(
                palette_module.shell_entries(workspace.window_manager.workspace_count)
            )
            self.assertTrue(
                await wait_until(lambda: listing.option_count == expected, pilot),
                f"the palette showed {listing.option_count}, expected {expected}",
            )
            await pilot.press("escape")
            await pilot.pause()
            self.assertIsInstance(app.screen, WorkspaceScreen)


if __name__ == "__main__":
    unittest.main()
