"""The Help app (C4) — registry citizen, derived surface, and the drift guard the overlay was.

Five classes, in the order the chunk was built:

* `RegistryContractTest` — the app as §3 data: one `APPS` line plus its own SPEC is the whole
  integration (palette row, start-menu bucket, desktop tile), and the `question_mark` chord is the
  app's half of the two-places rule. `default_size` is the audited override, asserted at its
  measured number and proven to fit the 80×24 floor.
* `DerivationTest` — the heart of the chunk. The sheet's content is read at render time from
  `shell/actions.py:table()` (the derivation that moved here from the retired `widgets/keyhelp.py`),
  so the tests patch the *spine*, never the sheet: bind a key in `WorkspaceScreen.BINDINGS` and it
  appears in the window; take one away and it leaves. The same is done to the terminal surface's
  `NOT_FORWARDED` and to `registry.APPS`. A guard that only compares two literals would pass a
  drift, and that is precisely the failure mode 2026-12-01's `alt+N` table taught the project about.
* `TabsTest` — all six tabs render, on a live desktop, with the ruled default page (Desktop), the
  This-window empty state on the bare desktop, the kept app-local `?` overlay documented as a line
  of its own (ruling R2), the q-parity sentence stated honestly (ruling R4), and the rail keys
  actually moving the pane.
* `SurfaceShapeTest` — the static half: no timer, no poll, no subprocess, no new service in an app
  that only reads tables; the modal family it left; the one marked literal per string.
* `DisplayMapTest` — `chord_display` moved with the table, so the two display maps in the tree
  (`shell/actions.py` for the shell, `widgets/menubar.py` for the menu sheets) are pinned to agree
  wherever they overlap.

Nothing here asserts on wall-clock text (§0), and every live-desktop case drives `NhsdApp` through
the registry door, so the taskbar, focus and teardown paths are the real ones.
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path
from unittest import mock

from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static

from nhsd.app import NhsdApp
from nhsd.apps import AppSpec, registry
from nhsd.apps.help import SPEC
from nhsd.apps.help.view import (
    APP_ID,
    DEFAULT_TAB,
    RAIL_WIDTH,
    TABS,
    HelpView,
    app_rows,
    desktop_rows,
    desktop_sources,
    mouse_rows,
    pad_to,
    remap_rows,
    render_sheet,
    sheet_lines,
    terminal_rows,
    window_rows,
)
from nhsd.settings import default_config, tile_shortcuts
from nhsd.shell import actions
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.util.i18n import _
from nhsd.widgets.startmenu import CATEGORY_LABELS, group_apps
from nhsd.widgets.tiles import tile_entries
from tests.helpers import wait_until

APP_PACKAGE = Path(__file__).resolve().parent.parent / "nhsd" / "apps" / "help"


def shell_config():
    config = default_config()
    config.shell.show_clock = False
    return config


def flat(text: str) -> str:
    """One line per rendered row, for phrase asserts.

    The sheet wraps descriptions and notes to the pane's width (its own degradation rule), so a
    phrase that is true in the data can be split across two lines on the screen. Every assertion
    below that quotes more than one word runs against this, which is the same sentence with the
    line breaks folded — no assertion is weakened by it, and none depends on where the wrap lands.
    """
    return " ".join(text.split())


def probe_spec(**changes) -> AppSpec:
    """A registry-only app, declared here and nowhere in `nhsd/` (P3's own probe shape)."""
    from textual.widgets import Static as _Static

    defaults = {
        "id": "probex",
        "title": "Probe X",
        "category": "tools",
        "glyphs": ("p", "◈"),
        "factory": lambda desktop: _Static(""),
    }
    defaults.update(changes)
    return AppSpec(**defaults)


class DesktopHarness(unittest.IsolatedAsyncioTestCase):
    """The live desktop, the same recipe as `tests/test_registry.py`."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        self.app = NhsdApp(shell_config())
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.manager = self.workspace.window_manager
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app is best effort
            pass

    async def _open(self, app_id: str):
        window = await self.workspace.context.open_app(app_id)  # the registry door
        self.assertIsNotNone(window, f"{app_id} did not open")
        for _ in range(4):
            await self.pilot.pause()
        return window

    async def _text(self, view: HelpView) -> str:
        body = view.query_one("#help-body", Static)
        content = body.content
        return getattr(content, "plain", None) or str(content)

    async def _tab(self, view: HelpView, tab_id: str) -> str:
        view.select_tab(tab_id)
        for _ in range(3):
            await self.pilot.pause()
        return await self._text(view)


class RegistryContractTest(DesktopHarness):
    """§3's contract, run on the app C4 added: the two places and the doors they open."""

    def test_the_spec_declares_the_ruled_identity(self):
        self.assertEqual(SPEC.id, APP_ID, "the id is the package name (§3)")
        self.assertEqual(SPEC.category, "system", "owner ruling: category system")
        self.assertTrue(SPEC.singleton, "one sheet on screen — ruling R1's replacement for no-stacking")
        self.assertEqual(SPEC.key, "question_mark", "the app's half of the two places")
        self.assertEqual(SPEC.glyphs[1], "?", "the palette reads `? Help`")
        self.assertIs(registry.spec("help"), SPEC)
        self.assertIn(SPEC, registry.APPS, "one line in APPS is the desktop's half")

    def test_the_rail_and_the_spec_agree_in_the_generated_table(self):
        """The desktop's half: the `open_app('help')` row, at the same key, in the same table."""
        rows = {row.action: row for row in actions.GLOBAL}
        rail = rows["open_app('help')"]
        self.assertEqual((rail.key, rail.target, rail.label), ("question_mark", "help", "Help"))
        generated = {b.action: b.key for b in WorkspaceScreen.BINDINGS}
        self.assertEqual(generated["open_app('help')"], SPEC.key)

    def test_the_start_menu_bucket_and_the_tile_follow_the_registry_line(self):
        groups = group_apps(registry.APPS)
        listed = [entry.app_id for group in groups for entry in group.entries]
        self.assertEqual(listed.count("help"), 1, "the menu groups from APPS, once")
        system = _("System")
        labelled = {group.label: [e.app_id for e in group.entries] for group in groups}
        self.assertIn("help", labelled.get(system, []), f"buckets: {sorted(labelled)}")
        self.assertIn("system", {key for key, _label in CATEGORY_LABELS})
        entries = [e for e in tile_entries(registry.APPS, tile_shortcuts()) if e.app_id == "help"]
        self.assertEqual(len(entries), 1, "one tile, from the same line")
        self.assertEqual(entries[0].title, SPEC.title)

    async def test_the_palette_is_the_help_door_and_lists_it_once(self):
        """Ruling R1: "help is reached via the palette". R3/C3's `⌗ Help` shell row became this app
        row — rails are the shell block's named exclusion — so the palette must carry exactly one
        Help door, and choosing it must open the window."""
        from textual.command import CommandPalette
        from textual.widgets import OptionList

        await self.pilot.press("ctrl+p")
        await self.pilot.pause()
        palette = self.app.screen
        self.assertIsInstance(palette, CommandPalette)
        listing = palette.query_one(OptionList)
        self.assertTrue(await wait_until(lambda: listing.option_count > 0, self.pilot))
        names = [
            str(listing.get_option_at_index(i).prompt).splitlines()[0]
            for i in range(listing.option_count)
        ]
        found = [name for name in names if "Help" in name]
        self.assertEqual(found, [registry.palette_label(SPEC)], f"the Help doors: {found}")
        self.assertNotIn(f"⌗ Help", names, "the shell block still lists a second Help door")
        # Narrow, then choose — the same two steps `tests/test_registry.py::choose` takes, because
        # an unfiltered palette's Enter runs the *first* row, not the one this test is about.
        for character in "help":
            await self.pilot.press(character)
            await self.pilot.pause()
        for _ in range(3):
            if not isinstance(self.app.screen, CommandPalette):
                break
            await self.pilot.press("enter")
            await self.pilot.pause()
        self.assertIsInstance(self.app.screen, WorkspaceScreen, "the palette did not close")
        self.assertIsNotNone(self.manager.record_for_app("help"), "the palette row opened nothing")

    def test_the_geometry_override_is_the_audited_number(self):
        from nhsd.wm.geometry import DEFAULT_SIZE, MINIMUM_SIZE

        self.assertEqual(SPEC.default_size, (76, 22), "the measured size, exactly")
        self.assertNotEqual(SPEC.default_size, DEFAULT_SIZE, "an override, not a restatement")
        self.assertIsNone(SPEC.min_size, "the 32x8 floor stays the WM's (MINIMUM_SIZE is "
                                         f"{MINIMUM_SIZE})")

    async def test_it_opens_at_its_size_on_the_floor_and_stays_whole(self):
        """The (76, 22) request is a request: on the 80×24 desktop it fits; tiled, it degrades."""
        from nhsd.wm.geometry import TILED

        window = await self._open("help")
        self.assertEqual((window.record.cols, window.record.rows), (76, 22))
        area_cols, area_rows = self.manager.area
        self.assertLessEqual(window.record.x + window.record.cols, area_cols)
        self.assertLessEqual(window.record.y + window.record.rows, area_rows)
        self.manager.set_layout(TILED)
        await self.pilot.pause()
        self.assertTrue(self.manager.is_tiled())
        text = flat(await self._text(window.record.content))
        self.assertIn("Quit nhsd", text, "the clamped sheet still names the keys")
        self.manager.set_layout("floating")
        await self.pilot.pause()


class DerivationTest(DesktopHarness):
    """The sheet is a projection of the spine. Patch the spine and the sheet follows."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.view = (await self._open("help")).record.content

    async def test_every_desktop_line_is_on_the_sheet(self):
        """The Desktop tab's own rows (the terminal/mouse families have their tabs) — every one of
        them appears, with the description the binding carries, not a paraphrase of it."""
        text = flat(await self._text(self.view))
        rows = desktop_rows(desktop_sources(self.app))
        self.assertTrue(rows)
        for key, what in rows:
            if not key:
                continue  # the keyless §14 row is asserted by name below
            self.assertIn(actions.chord_display(key), text, f"{key} is missing from the sheet")
            self.assertIn(what, text, f"{key}'s own description left the sheet")
        # And the families together are exactly the table the guards read: nothing is dropped
        # between the derivation and the window (Desktop + Terminal + Mouse = `table()`).
        combined = {key for key, _what in rows} | {
            key for family in ("terminal", "mouse") for key, _what in actions.extra_lines(family)
        }
        table_keys = {key for key, _what in actions.table(NhsdApp, WorkspaceScreen)}
        self.assertEqual(combined, table_keys, "a tab lost a row of the table")

    async def test_a_new_binding_appears_without_touching_the_app(self):
        """The drift proof, in the C1/C3 style: the sheet never names a key, it reads them."""
        probe = Binding("ctrl+;", "probe_action", "Probe the drift")
        with mock.patch.object(
            WorkspaceScreen, "BINDINGS", list(WorkspaceScreen.BINDINGS) + [probe]
        ):
            table = actions.table(NhsdApp, WorkspaceScreen)
            body = render_sheet("desktop", 72, sources=(NhsdApp, WorkspaceScreen))
        self.assertIn(("ctrl+;", "Probe the drift"), table)
        self.assertIn("Probe the drift", body)

    async def test_a_removed_binding_leaves_the_sheet(self):
        """The other direction: unbind it and the sheet loses the line, with no edit here."""
        kept = [b for b in WorkspaceScreen.BINDINGS if b.action != "minimise_active"]
        self.assertLess(len(kept), len(WorkspaceScreen.BINDINGS))
        with mock.patch.object(WorkspaceScreen, "BINDINGS", kept):
            table = actions.table(NhsdApp, WorkspaceScreen)
            body = render_sheet("desktop", 72, sources=(NhsdApp, WorkspaceScreen))
        self.assertNotIn("ctrl+n", {key for key, _what in table})
        self.assertNotIn("Minimise window", body)

    def test_the_sheet_renders_the_registry_app_list_itself(self):
        rows = dict(app_rows(registry.APPS))
        for app_spec in registry.APPS:
            self.assertIn(registry.palette_label(app_spec), rows, f"{app_spec.id} left the Apps tab")
            door = app_spec.key or _("palette · start menu")
            self.assertIn(actions.chord_display(app_spec.key) if app_spec.key else door,
                          rows[registry.palette_label(app_spec)])

    async def test_a_registry_line_alone_reaches_the_apps_tab(self):
        """§3 again, from the sheet's side: patch `APPS`, and the tab follows without an edit."""
        with mock.patch.object(registry, "APPS", registry.APPS + (probe_spec(),)):
            text = await self._tab(self.view, "apps")
        self.assertIn("Probe X", text, "the Apps tab stopped reading the registry")

    async def test_the_terminal_tab_reads_the_surface_tables(self):
        from nhsd.apps.terminal import surface as terminal_surface

        text = flat(await self._tab(self.view, "terminal"))
        for key in terminal_surface.NOT_FORWARDED:
            self.assertIn(key, text, f"{key} is forwarded-costing and undocumented")
        for key, what in actions.extra_lines("terminal"):
            self.assertIn(key, text, "the surface's scrollback chords left the tab")
            self.assertIn(what, text, f"{key}'s chord description drifted from the table")
        # And the refused family is stated as refused, not promised: probe the live encoder for the
        # claim the tab makes, so a lie here fails the test rather than the user's evening.
        probe = terminal_surface.encode_key("ctrl+backslash")
        self.assertIsNotNone(probe, "the encoder stopped forwarding ctrl+backslash — update the tab")
        self.assertIn("ctrl + punctuation · forwarded to the child", text)

    async def test_a_refused_chord_shows_as_refused(self):
        """The same tab, driven from the other side: patch the table, and the wording follows."""
        from nhsd.apps.terminal import surface as terminal_surface

        with mock.patch.object(
            terminal_surface, "NOT_FORWARDED", frozenset({"ctrl+shift+f13"})
        ):
            rows = dict(terminal_rows(terminal_surface, actions.table(NhsdApp, WorkspaceScreen)))
        self.assertIn("ctrl+shift+f13", rows)
        self.assertIn("never forwarded", rows["ctrl+shift+f13"])

    def test_the_remap_tab_reads_the_keymap_and_the_config(self):
        fixed, rows, notes = remap_rows({})
        from nhsd.shell import keymap

        self.assertEqual(fixed, ", ".join(sorted(keymap.FIXED_KEYS)))
        self.assertEqual(rows, [], "an empty keys.map invented an override")
        self.assertEqual(notes, [], "an empty map produced a note")
        # A real override round-trips through the validator the desktop itself ran at mount. `f11`
        # is the probe key: classic, unclaimed by any framework widget, and outside the fixed set —
        # the same three questions `load_keymap` answers, answered here by the test.
        self.assertNotIn("f11", keymap.FIXED_KEYS | keymap.WIDGET_BOUND_KEYS,
                         "the probe key stopped being free — pick another")
        fixed, rows, notes = remap_rows({"close_active": "f11"})
        self.assertIn(("close_active", "f11"), rows)
        # And a refusal is not listed as live: `super+y` has no classic byte at all (§0 P6).
        fixed, rows, notes = remap_rows({"close_active": "super+y"})
        self.assertEqual(rows, [], "a refused override must not be listed as live")
        self.assertTrue(notes, "a refusal arrived without its named note")
        self.assertIn("super", notes[0].lower(), "the note does not name the reason")

    def test_the_scrollback_lines_match_the_live_surface_table(self):
        """The one literal in `EXTRA_HELP` that describes another module's table, pinned to it.

        `shell/actions.py` may not import an application (§2's arrow), so the four terminal
        scrollback chords are annotated there as literals — the same way the retired overlay did
        it. This is what stops those literals from rotting into a second key list.
        """
        from nhsd.apps.terminal import surface as terminal_surface

        documented = {key for key, _what in actions.extra_lines("terminal")}
        self.assertEqual(documented, set(terminal_surface._SCROLL_KEYS),
                         "the sheet's terminal chords drifted from the surface's own table")

    def test_the_mouse_rows_are_the_extras_slice_not_a_copy(self):
        self.assertEqual(mouse_rows(), actions.extra_lines("mouse"))
        # The renderer escapes brackets in data (§9), so the comparison un-escapes the sheet rather
        # than the source: `click a [n] chip` is what the user reads.
        body = flat(render_sheet("mouse", 60)).replace(r"\[", "[")
        for key, what in mouse_rows():
            self.assertIn(actions.chord_display(key), body)
            self.assertIn(what, body)


class TabsTest(DesktopHarness):
    """What the user sees: the ruled default page, six tabs, two honest empty states."""

    async def test_the_default_page_is_the_desktop_shortcuts(self):
        """Ruling R1: default page = core desktop shortcuts INCLUDING the palette."""
        view = (await self._open("help")).record.content
        self.assertEqual(view._tab, DEFAULT_TAB)
        text = await self._text(view)
        self.assertIn("Desktop", text.splitlines()[0])
        self.assertIn("ctrl+p", text, "the palette door is missing from the default page")
        self.assertIn("palette — apps and actions", flat(text), "the corrected hint wording (E)")
        self.assertNotIn("open any app", text, "the under-describing wording came back")

    async def test_all_six_ruled_tabs_render(self):
        view = (await self._open("help")).record.content
        self.assertEqual(
            [tab_id for tab_id, _label in TABS],
            ["desktop", "window", "apps", "terminal", "remap", "mouse"],
        )
        for tab_id, label in TABS:
            with self.subTest(tab=tab_id):
                text = await self._tab(view, tab_id)
                self.assertIn(label, text.splitlines()[0], f"{tab_id} did not paint its heading")
                self.assertGreater(len(text.splitlines()), 2, f"{tab_id} rendered nothing")
                if tab_id != "window":
                    self.assertTrue(flat(text)[len(label):].strip(), f"{tab_id} had no content")

    async def test_the_rail_and_the_digits_drive_the_same_pane(self):
        """Keys and mouse reach one fact: the rail's cursor *is* the open tab."""
        view = (await self._open("help")).record.content
        rail = view.query_one("#help-rail", OptionList)
        self.assertEqual(rail.option_count, len(TABS))
        await self.pilot.press("4")
        await self.pilot.pause()
        self.assertEqual(view._tab, "terminal")
        self.assertEqual(rail.highlighted, 3, "the digit moved the pane but not the rail")
        rail.highlighted = 0
        for _ in range(3):
            await self.pilot.pause()
        self.assertEqual(view._tab, "desktop")
        await self.pilot.press("9")  # out of range: a no-op, never a crash (§6)
        await self.pilot.pause()
        self.assertEqual(view._tab, "desktop")
        self.assertTrue(self.app.is_running)

    async def test_this_window_empty_state_on_the_bare_desktop(self):
        """Ruling B's sensible empty state, on the live desktop with nothing else open."""
        heading, rows, notes = sheet_lines("window", record=None)
        self.assertEqual(heading, dict(TABS)["window"], "the empty state renamed the tab")
        self.assertEqual(rows, [], "the bare desktop invented keys")
        self.assertTrue(notes, "the empty state said nothing at all")
        view = (await self._open("help")).record.content
        text = await self._tab(view, "window")
        self.assertIn("no other window is open", text)
        self.assertIn("ctrl+p", text, "the empty state must name the door")

    async def test_this_window_follows_the_window_you_came_from(self):
        """The sheet describes the window under it, not itself."""
        files = await self._open("files")
        help_window = await self._open("help")
        text = await self._tab(help_window.record.content, "window")
        self.assertIn("Files", text.splitlines()[0], "the tab described the wrong window")
        self.assertNotIn("This window · Help", text)

    async def test_the_kept_app_local_help_doors_are_documented(self):
        """Ruling R2: the app-local `?` overlays are KEPT, and the sheet says so where they live.

        The row is asserted as a rendered line — key column, then the binding's own word — because
        the whole point of R2 is that these doors survive *inside their own windows*, which is only
        observable when that window is the one the tab is describing.
        """
        for app_id in ("files", "search", "packages"):
            with self.subTest(app=app_id):
                await self._open(app_id)
                view = (await self._open("help")).record.content
                text = await self._tab(view, "window")
                self.assertTrue(
                    re.search(r"^ *\? +Keys *$", text, re.MULTILINE),
                    f"{app_id}'s own ? door is missing from the sheet:\n{text}",
                )
                self.assertIn("kept on purpose", flat(text),
                              "the sheet hides an overlay it should document")
                self.manager.close(self.manager.record_for_app("help"))
                self.manager.close(self.manager.record_for_app(app_id))
                await self.pilot.pause()

    def test_window_rows_carries_the_context_actions_too(self):
        """The C3 duck hook, read by the same sheet: the rows the palette lists are listed here."""

        class Hooked:
            title = "Hooked"
            content = None

            class _View:
                BINDINGS = [Binding("f7", "do_thing", "Do the thing")]

                def palette_actions(self):
                    return [("do_thing", "Do the thing", "view"), ("broken",), None]

        record = Hooked()
        record.content = Hooked._View()
        title, rows, _notes = window_rows(record)
        self.assertEqual(title, "Hooked")
        self.assertIn(("f7", "Do the thing"), rows)
        self.assertIn(("do_thing", "Do the thing (view)"), rows, "the hook's rows left the sheet")
        self.assertEqual([row for row in rows if row[0] == "broken"], [], "a malformed row leaked in")

    async def test_quit_is_documented_as_q_parity(self):
        """Ruling R4, stated honestly on the surface: one door, the veto intact."""
        view = (await self._open("help")).record.content
        text = flat(await self._text(view))
        self.assertIn("q and the palette's Quit row are one door", text)
        self.assertIn("instant when nothing is unsaved", text)
        self.assertIn("the existing dialog asks first", text)
        self.assertNotIn("force quit", text.lower(), "the sheet must not promise a second exit path")

    def test_the_sheet_documents_the_unbound_maximise(self):
        """§14's unbound feature, visible because the table carries a keyless row."""
        body = flat(render_sheet("desktop", 60, sources=(NhsdApp, WorkspaceScreen)))
        self.assertIn("(no key)", body)
        self.assertIn("maximise", body)
        self.assertIn("deliberately unbound", body)

    async def test_the_window_closes_through_the_wm_like_any_app(self):
        await self._open("about")
        window = await self._open("help")
        await self.pilot.press("ctrl+w")
        await self.pilot.pause()
        self.assertIsNone(self.manager.record_for_app("help"))
        self.assertEqual(self.manager.active.app_id, "about", "closing the sheet lost the focus")


class SurfaceShapeTest(DesktopHarness):
    """The static half: this app reads tables and owns nothing else."""

    def _tree(self) -> ast.AST:
        return ast.parse((APP_PACKAGE / "view.py").read_text(encoding="utf-8"), filename="view.py")

    def test_no_timer_no_subprocess_no_thread(self):
        """§8/§9: a help sheet that polls or spawns is a help sheet that lies about being current."""
        names: set[str] = set()
        calls: set[str] = set()
        for node in ast.walk(self._tree()):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module or "")
            elif isinstance(node, ast.Attribute):
                calls.add(node.attr)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                calls.add(node.func.id)
        for banned in ("subprocess", "threading", "asyncio"):
            self.assertNotIn(banned, names, f"{banned} entered the help view")
        for banned in ("set_interval", "set_timer", "run_worker", "call_later"):
            self.assertNotIn(banned, calls, f"{banned} polling the desktop from a help sheet")

    def test_the_only_subscription_is_the_existing_signal(self):
        text = (APP_PACKAGE / "view.py").read_text(encoding="utf-8")
        self.assertEqual(text.count(".subscribe("), 1, "a second signal, or a new one, appeared")
        self.assertIn("windows_changed", text, "the one subscription is not the WM's existing signal")
        self.assertIn("unsubscribe", text, "and it is not released")

    def test_the_app_package_imports_in_any_order(self):
        """The cycle this app could have created, pinned shut.

        `apps/registry.py` imports every app package, and this package's `SPEC` needs its own view —
        so a module-scope `from nhsd.apps import registry` in the view is a cycle that only boots if
        the registry happens to be loaded first (measured: it raises
        "partially initialized module 'nhsd.apps.help' ... has no attribute 'SPEC'"). Every other
        app view leaves the registry alone for the same reason. A fresh interpreter per direction is
        the only honest way to assert import order cannot matter (§6: the desktop boots one way in
        production, and tests must not depend on which).
        """
        import subprocess
        import sys

        for statement in (
            "from nhsd.apps.help import SPEC",
            "import nhsd.apps.help.view",
            "from nhsd.app import NhsdApp",
            "from nhsd.apps import registry",
        ):
            with self.subTest(import_=statement):
                result = subprocess.run(
                    [sys.executable, "-c", statement],
                    cwd=str(Path(__file__).resolve().parent.parent),
                    capture_output=True, text=True, timeout=120,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_it_is_a_window_and_not_a_modal(self):
        """Ruling R1's shape: an app in the layer, not an overlay above it."""
        self.assertFalse(issubclass(HelpView, ModalScreen))
        self.assertTrue(issubclass(HelpView, Horizontal), "help is a window body, not a screen")

    def test_the_rail_width_the_css_reads_is_the_constant(self):
        """`RAIL_WIDTH` and the stylesheet are one fact, not two."""
        self.assertIn(f"width: {RAIL_WIDTH};", HelpView.DEFAULT_CSS)

    def test_its_own_keys_are_app_local_only(self):
        """No desktop chord is taxed: the sheet binds its digits, its rail, its close."""
        desktop_keys = {b.key for b in WorkspaceScreen.BINDINGS} | {b.key for b in NhsdApp.BINDINGS}
        for binding in HelpView.BINDINGS:
            for part in binding.key.split(","):
                if part == "ctrl+w":
                    continue  # the priority close every window binds (C2 R4's family)
                self.assertNotIn(part, desktop_keys, f"the help view shadows the desktop key {part}")
        self.assertNotIn("tab", {b.key for b in HelpView.BINDINGS}, "tab stays the WM's cycle (§14)")

    def test_the_sources_are_handed_in_not_imported(self):
        """The moved derivation stays import-pure: the view names the classes, actions.py does not."""
        sources = desktop_sources(self.app)
        self.assertIs(sources[0], NhsdApp, "the app class arrives through the widget's own .app")
        self.assertIs(sources[1], WorkspaceScreen)
        self.assertEqual([key for key, _what in desktop_rows(sources)][0], "q")


class DisplayMapTest(unittest.TestCase):
    """C4 moved the display map with the table; the two in the tree must not disagree."""

    def test_the_shell_map_is_a_subset_of_the_menu_map(self):
        from nhsd.widgets import menubar

        for key, shown in actions.KEY_DISPLAY.items():
            self.assertEqual(menubar._KEY_DISPLAY.get(key), shown,
                             f"{key}: the help sheet and the menu sheets spell it differently")

    def test_chord_display_is_the_moved_helper(self):
        self.assertEqual(actions.chord_display("question_mark"), "?")
        self.assertEqual(actions.chord_display("escape"), "esc")
        self.assertEqual(actions.chord_display("ctrl+shift+up"), "ctrl+shift+up")

    def test_pad_to_counts_cells_not_characters(self):
        """The Search glyph is two cells; a character count shifted the whole Apps column."""
        self.assertEqual(pad_to("ab", 4), "ab  ")
        self.assertEqual(pad_to("🔍x", 4), "🔍x ")
        self.assertTrue(pad_to("abcdef", 4).endswith("…"))
        self.assertEqual(len(pad_to("abcdef", 4)), 4)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
