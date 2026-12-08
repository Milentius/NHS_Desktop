"""§11 P7 — the session: the file's discipline, and the desktop it rebuilds.

Two halves, matching the two owners:

* `SessionServiceTest` is pure file I/O against a throwaway `$HOME` (§6: state lives in
  `~/.local/state/nhsd`, atomic writes via temp + `os.replace`, 0600/0700, a read-size cap, and
  the never-brick rule: a malformed file degrades to an empty session *with warnings*, never an
  exception).
* `SessionDesktopTest` runs the real `NhsdApp` against a service pointed at a temp file and
  asserts the promises the shell made: windows, geometry, workspace, active window, minimise and
  maximise state and per-app state come back; stale entries are skipped element-by-element; a
  dirty editor comes back dirty — never silently clean — and an unsaveable one is *named* by the
  quit veto before it is lost; the terminal comes back as a fresh shell, because a live process
  is not restorable state.

The quit is the real `q` key wherever that key actually reaches the app: with the keyboard on
the desktop frame. When a text widget holds focus, `q` is typing (§0 P6's consumed-keys fact) and
the test invokes the *action* the binding names — same path, including the veto.
"""

from __future__ import annotations

import json
import shutil
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nhsd.app import NhsdApp
from nhsd.services.session import MAX_SESSION_BYTES, SCHEMA_VERSION, SessionService
from nhsd.settings import default_config
from nhsd.shell.panel import PanelHints
from nhsd.shell.taskbar import WindowButton
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.util import paths
from nhsd.widgets.dialog import ConfirmScreen
from nhsd.widgets.process import ProcessOutput
from tests.helpers import XDGTestCase, pid_alive, python_command, wait_until


class SessionServiceTest(XDGTestCase):
    """The file itself: location, permissions, atomicity, and the shape checks (§6/§7)."""

    def setUp(self) -> None:
        super().setUp()
        self.service = SessionService()

    def state(self, **extra) -> dict:
        base = {
            "version": SCHEMA_VERSION,
            "workspace": 0,
            "windows": [
                {
                    "app": "files",
                    "workspace": 0,
                    "x": 2, "y": 1, "cols": 48, "rows": 12,
                    "state": "normal",
                    "active": True,
                    "app_state": {"path": str(self.home)},
                }
            ],
        }
        base.update(extra)
        return base

    def write_raw(self, text: str) -> None:
        self.service.path.parent.mkdir(parents=True, exist_ok=True)
        self.service.path.write_text(text, encoding="utf-8")

    # -- location and format ---------------------------------------------------------

    def test_file_lives_in_the_state_root_not_the_config_root(self):
        # §6: three roots, three meanings — deleting the session must recover the desktop, and
        # it must never take preferences with it.
        self.assertTrue(self.service.path.is_relative_to(paths.user_state_dir()))
        self.assertEqual(self.service.path.name, "session.json")
        self.assertFalse(self.service.path.is_relative_to(paths.user_config_dir()))

    def test_save_writes_the_documented_shape_atomically(self):
        self.assertTrue(self.service.save(self.state()))
        written = json.loads(self.service.path.read_text(encoding="utf-8"))
        self.assertEqual(written["version"], SCHEMA_VERSION)
        self.assertEqual(written["windows"][0]["app"], "files")
        # No half-written states: the temp file is gone, replaced in one move (§6).
        self.assertEqual([p.name for p in self.service.path.parent.glob(".session-*")], [])

    def test_permissions_are_the_private_modes_of_9(self):
        # §9: state dir 0700, file 0600 — it carries paths, titles and, where an app chose to
        # keep it, unsaved buffer text. That is user data, not public data.
        self.assertTrue(self.service.save(self.state()))
        self.assertEqual(stat.S_IMODE(self.service.path.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.service.path.stat().st_mode), 0o600)

    def test_a_failed_replace_preserves_the_previous_file(self):
        self.service.save(self.state(workspace=1))
        first = self.service.path.read_text(encoding="utf-8")
        with mock.patch("nhsd.services.session.os.replace", side_effect=OSError("disk gone")):
            self.assertFalse(self.service.save(self.state(workspace=2)))
        self.assertEqual(
            self.service.path.read_text(encoding="utf-8"), first,
            "a session save is never allowed to truncate what was valid (§6)",
        )
        self.assertEqual(
            [p.name for p in self.service.path.parent.glob(".session-*")], [],
            "and the failed attempt leaves nothing behind to wonder about",
        )

    def test_unwritable_state_directory_is_a_refusal_not_a_crash(self):
        blocked = self.env_root / "locked"
        blocked.mkdir()
        blocked.chmod(0o500)  # r-x: nothing may be created inside
        try:
            service = SessionService(blocked / "nhsd" / "session.json")
            self.assertFalse(service.save(self.state()))
        finally:
            blocked.chmod(0o700)

    # -- load: the §6 never-brick rule, applied to desktop state -----------------------

    def test_missing_file_is_silently_an_empty_session(self):
        loaded = self.service.load()
        self.assertEqual(loaded.warnings, [])
        self.assertEqual(loaded.windows, [])
        self.assertEqual(loaded.workspace, 0)

    def test_malformed_json_loads_empty_with_a_warning(self):
        self.write_raw("{ this is not json")
        loaded = self.service.load()
        self.assertEqual(loaded.windows, [])
        self.assertTrue(loaded.had_warnings)
        self.assertIn("invalid JSON", loaded.warnings[0])

    def test_a_non_object_root_is_ignored_not_interpreted(self):
        self.write_raw("[1, 2, 3]")
        loaded = self.service.load()
        self.assertEqual(loaded.windows, [])
        self.assertTrue(any("JSON object" in w for w in loaded.warnings))

    def test_an_oversized_file_is_refused_before_it_is_read(self):
        # §9's OOM rule, same shape as the config loader: cap the read, warn, carry on.
        self.write_raw(" " * (MAX_SESSION_BYTES + 1))
        loaded = self.service.load()
        self.assertEqual(loaded.windows, [])
        self.assertTrue(any("exceeds" in w for w in loaded.warnings))

    def test_a_newer_schema_is_read_for_what_it_describes(self):
        data = self.state()
        data["version"] = SCHEMA_VERSION + 1
        self.write_raw(json.dumps(data))
        loaded = self.service.load()
        self.assertTrue(any("newer" in w for w in loaded.warnings))
        self.assertEqual([w.app_id for w in loaded.windows], ["files"])

    def test_bad_entries_are_dropped_one_by_one_not_as_a_batch(self):
        # One typo in one window must not eat the session: each element is validated alone.
        data = self.state()
        data["windows"] = [
            {"app": "files"},                              # valid, minimal
            "not even an object",                          # dropped
            {"app": 17},                                   # dropped: no usable id
            {"app": "system", "state": "frobnicated"},     # entry kept, field coerced
            {"app": "editor", "app_state": "a string"},    # entry kept, bad state ignored
            {"app": "about", "cols": 48, "rows": 12, "x": -4, "y": 2},     # negative x clamps
        ]
        self.assertTrue(self.service.save(data))
        loaded = self.service.load()
        self.assertEqual(
            [w.app_id for w in loaded.windows], ["files", "system", "editor", "about"]
        )
        self.assertTrue(loaded.had_warnings)
        self.assertIsNone(loaded.windows[0].geometry,
                          "a window without usable numbers lets the WM decide, as at first open")
        self.assertEqual(loaded.windows[3].geometry, (0, 2, 48, 12),
                         "negative offsets are clamped on the way to the WM, not trusted")
        self.assertEqual(loaded.windows[2].app_state, {})

    def test_workspace_index_is_a_number_or_zero(self):
        self.write_raw(json.dumps(self.state(workspace="two")))
        loaded = self.service.load()
        self.assertEqual(loaded.workspace, 0)


def desktop_env(root: Path) -> dict[str, str]:
    """An isolated `$HOME` + XDG set for the desktop tests (same shape as `test_editor`'s)."""
    return {
        "HOME": str(root),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CONFIG_DIRS": str(root / "etc" / "xdg"),
    }


class SessionDesktopTest(unittest.IsolatedAsyncioTestCase):
    """The whole desktop, restoring itself — every window opened here is a real registry app."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="nhsd-session-test-"))
        self.addCleanup(shutil.rmtree, root, True)
        patcher = mock.patch.dict("os.environ", desktop_env(root), clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = root
        self.box = root / "home"
        self.box.mkdir(parents=True, exist_ok=True)
        os_env = __import__("os").environ
        os_env["HOME"] = str(self.box)  # after desktop_env: HOME is the writable fixture dir
        self.session_path = root / "state" / "nhsd" / "session.json"
        self.app: NhsdApp | None = None
        self.pilot = None
        self._context = None

    async def _boot(self, size=None) -> NhsdApp:
        config = default_config()
        config.shell.show_clock = False
        app = NhsdApp(config)
        app.session_service = SessionService(self.session_path)
        context = app.run_test(size=size or self.size)
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_close_quietly, context)
        await pilot.pause()
        app._nhsd_test_pilot = pilot  # restore tests juggle two apps; `_pilot(app)` reads this
        self.app, self.pilot, self._context = app, pilot, context
        return app

    async def _open(self, *app_ids: str) -> None:
        for app_id in app_ids:
            await self.app.screen.context.open_app(app_id)
            await self.pilot.pause()

    async def _park(self, app=None) -> None:
        """Put the keyboard on the desktop frame, where `q` means quit (§0 P6's consumed keys)."""
        (self.app if app is None else app).screen.focus()
        await self.pilot.pause()

    async def _quit(self) -> dict:
        """Quit through the app's own action and read the file the exit path wrote.

        `action_quit_desktop` is precisely what the priority `q` binding invokes — the key itself
        is exercised over a real terminal (pty harness) and at app level in `test_workspace`;
        here the keyboard may sit in a text widget, where `q` is typing (§0 P6's consumed-keys
        fact), so the tests drive the action directly and the shutdown path stays identical.
        """
        self.app.action_quit_desktop()
        await self.pilot.pause()
        await _close_quietly(self._context)
        self.app = None
        return json.loads(self.session_path.read_text(encoding="utf-8"))

    # -- save ----------------------------------------------------------------------

    async def test_quitting_saves_the_windows_that_are_open(self):
        await self._boot()
        await self._open("files", "system")
        wm = self.app.screen.window_manager
        files, system = wm.records
        geometry = (system.x, system.y, system.cols, system.rows)
        self.app.action_quit_desktop()
        await self.pilot.pause()
        await _close_quietly(self._context)
        self.app = None
        saved = json.loads(self.session_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["version"], SCHEMA_VERSION)
        self.assertEqual([w["app"] for w in saved["windows"]], ["files", "system"])
        entry = saved["windows"][1]
        self.assertEqual([entry["x"], entry["y"], entry["cols"], entry["rows"]], list(geometry))
        self.assertTrue(entry["active"], "the focused window is the one that comes back focused")
        self.assertFalse(saved["windows"][0]["active"])

    async def test_launched_command_windows_are_not_persisted(self):
        # §3: a launch is run data, not an application — re-running the user's `df -h` at boot
        # would be inventing state the desktop never promised to keep.
        await self._boot()
        launch = await self.app.screen.launcher.launch(python_command("print('out')"))
        content = ProcessOutput(launch, self.app.screen.launcher, default_config().launcher)
        await self.app.screen.window_manager.open(content, title=content.window_title)
        self.app.action_quit_desktop()
        await self.pilot.pause()
        await _close_quietly(self._context)
        self.app = None
        saved = json.loads(self.session_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["windows"], [])

    async def test_the_session_file_carries_only_the_documented_shape(self):
        # The shape is the policy: fixed scalar fields plus `app_state` an app chose to write.
        # No argv, no environment, nothing that could smell like a secret (§7: no secrets).
        await self._boot()
        await self._open("files")
        saved = await self._quit()
        self.assertEqual(set(saved), {"version", "workspace", "windows"})
        for window in saved["windows"]:
            self.assertLessEqual(
                set(window),
                {"app", "workspace", "x", "y", "cols", "rows", "state", "active", "app_state"},
            )
        text = self.session_path.read_text(encoding="utf-8")
        for banned in ("environ", "PATH=", "argv", "secret"):
            self.assertNotIn(banned, text)

    async def test_write_on_change_debounces_instead_of_writing_per_event(self):
        # §11 P7 "write-on-change": a change schedules a save; the save lands after the debounce,
        # not on the event itself. 1.5 s: longer than any open-path pause, short enough to test.
        await self._boot()
        with mock.patch("nhsd.shell.workspace.SESSION_SAVE_SECONDS", 1.5):
            await self._open("about")
            self.assertFalse(
                self.session_path.exists(), "nothing lands synchronously on the change itself"
            )
            self.assertTrue(
                await wait_until(lambda: self.session_path.exists(), self.pilot, timeout=8.0)
            )
            self.assertEqual(list(self.session_path.parent.glob(".session-*")), [])

    # -- restore ---------------------------------------------------------------------

    async def test_windows_geometry_and_active_window_come_back(self):
        await self._boot()
        await self._open("files", "system")
        wm = self.app.screen.window_manager
        geometry = {r.app_id: r.geometry for r in wm.records}
        await self._quit()
        app2 = await self._boot()
        manager = app2.screen.window_manager
        self.assertTrue(
            await wait_until(lambda: manager.count == 2, _pilot(app2), timeout=10.0),
            "both windows should be back",
        )
        restored = {r.app_id: r for r in manager.records}
        for app_id, record in restored.items():
            self.assertEqual(record.geometry, geometry[app_id], "geometry returns as it was")
        self.assertIs(manager.active, restored["system"], "the focused window refocuses")

    async def test_workspace_assignment_and_active_workspace_come_back(self):
        await self._boot()
        wm = self.app.screen.window_manager
        await self._open("files")               # ws 0
        wm.switch_workspace(1)
        await self._open("system")              # ws 1, the saved current workspace
        await self._quit()
        app2 = await self._boot()
        manager = app2.screen.window_manager
        pilot = _pilot(app2)
        self.assertTrue(await wait_until(lambda: manager.count == 2, pilot, timeout=10.0))
        self.assertEqual(manager.workspace, 1)
        by_app = {r.app_id: r for r in manager.records}
        self.assertEqual(by_app["files"].workspace, 0)
        self.assertEqual(by_app["system"].workspace, 1)
        self.assertIs(manager.active, by_app["system"])
        # The taskbar reflects what is on screen and nothing else (§4, §11 P7); the `ws n/m`
        # marker itself rides the panel's hint line since the layout refactor (§2).
        buttons = list(app2.screen.query(WindowButton))
        self.assertEqual([b.record_id for b in buttons], [by_app["system"].id])
        self.assertIn("ws 2/2", app2.screen.query_one(PanelHints).build_text())

    async def test_workspace_chords_survive_a_focused_table(self):
        """§4: the workspace keys are the desktop's, whatever has focus. Measured on the
        real pty: 8.2.8's `DataTable` *is* a `ScrollableContainer` and binds ctrl+pageup/
        pagedown as page-left/page-right, so a focused Files table silently ate the chord
        on the restored desktop. Priority is the §0 P6 answer ("a binding claimed by a
        focused child is only reclaimed with priority") — asserted here on the key path,
        where it actually broke, not the model call, where it always worked."""
        from textual.widgets import DataTable

        await self._boot()
        await self._open("files")
        table = self.app.query_one(DataTable)
        table.focus()
        await self.pilot.pause()
        self.assertIs(self.app.focused, table)
        await self.pilot.press("ctrl+pagedown")
        await self.pilot.pause()
        self.assertEqual(self.app.screen.window_manager.workspace, 1,
                         "ctrl+pagedown must reach the screen from a focused table")
        await self.pilot.press("ctrl+pageup")
        await self.pilot.pause()
        self.assertEqual(self.app.screen.window_manager.workspace, 0)

    async def test_clicking_the_border_of_the_active_window_keeps_the_keyboard(self):
        """§4: "the window under the click owns the keyboard" holds for the *already-active* one.

        Measured on a real pty: pressing a window's resize grip made Textual drop focus (the frame
        is not a focusable target) while the WM's active-window branch of `focus()` skipped
        re-asserting it, so every keystroke went nowhere until the next activation. The harness's
        grip drag caught it. This pins the fix in-process: a corner press restores the keyboard
        to the window body's own focus target."""
        from textual.widgets import DataTable

        await self._boot()
        await self._open("files")
        table = self.app.query_one(DataTable)
        self.assertIs(self.app.focused, table)
        window = self.app.screen.window_manager.active.widget
        self.app.set_focus(None)  # the focus drop a real border click produces (8.2.8 API)
        await self.pilot.pause()
        self.assertIsNot(self.app.focused, table)
        corner = (window.region.width - 1, window.region.height - 1)
        await self.pilot.mouse_down(window, offset=corner)
        await self.pilot.mouse_up(window, offset=corner)
        await self.pilot.pause()
        self.assertIs(self.app.focused, table, "the active window's body reclaims the keyboard")

    async def test_minimised_and_maximised_state_come_back(self):
        await self._boot()
        wm = self.app.screen.window_manager
        await self._open("files", "system", "about")
        wm.minimise(wm.records[0])
        wm.maximise(wm.records[1])
        states = [(r.app_id, r.state.value) for r in wm.records]
        saved = await self._quit()
        self.assertEqual(
            [(w["app"], w["state"]) for w in saved["windows"]], states,
            "the file itself must carry each window's state",
        )
        app2 = await self._boot()
        manager = app2.screen.window_manager
        self.assertTrue(await wait_until(lambda: manager.count == 3, _pilot(app2), timeout=10.0))
        self.assertEqual([(r.app_id, r.state.value) for r in manager.records], states)

    async def test_a_saved_geometry_from_a_bigger_terminal_clamps_instead_of_orphaning(self):
        await self._boot()
        wm = self.app.screen.window_manager
        await self._open("files")
        wm.apply_desired(wm.records[0], 40, 18, 60, 12)  # needs a terminal wider than the next
        await self._quit()
        app2 = await self._boot(size=(80, 24))           # the §7 smaller-SSH-window case
        manager = app2.screen.window_manager
        self.assertTrue(await wait_until(lambda: manager.count == 1, _pilot(app2), timeout=10.0))
        record = manager.records[0]
        area = manager.area
        self.assertLessEqual(record.x + record.cols, max(area[0], record.min_cols))
        self.assertLessEqual(record.y + record.rows, max(area[1], record.min_rows))
        self.assertTrue(record.widget.is_mounted, "and it is a real window, not a saved number")

    async def test_a_stale_app_id_is_ignored_with_a_warning_and_the_rest_survive(self):
        # "Uninstalled or renamed since": the entry alone is dropped; the session boots.
        await self._boot()
        await self._open("files")
        saved = await self._quit()
        saved["windows"].insert(0, {"app": "gone-since-p6", "workspace": 0, "state": "normal"})
        self.session_path.write_text(json.dumps(saved), encoding="utf-8")
        app2 = await self._boot()
        manager = app2.screen.window_manager
        self.assertTrue(
            await wait_until(lambda: manager.count == 1, _pilot(app2), timeout=10.0),
            "the unknown app must not block the known one",
        )
        self.assertEqual([r.app_id for r in manager.records], ["files"])
        warnings = [n for n in app2.screen.notify_service.history if n.source == "shell"]
        self.assertTrue(any("gone-since-p6" in n.body for n in warnings),
                        "and the skip is said, not swallowed (§6)")

    async def test_a_malformed_session_file_cannot_prevent_the_desktop_starting(self):
        await self._boot()
        await self._open("files")
        await self._quit()
        self.session_path.write_text("{ broken", encoding="utf-8")
        app2 = await self._boot()                        # must not raise
        self.assertIsInstance(app2.screen, WorkspaceScreen)
        # C2 retarget (named): "keys work on the empty desktop" was pinned with the About rail;
        # R1 freed it, so the proof runs on the surviving terminal chord (the desktop's own
        # window door) and the count assertion is unchanged.
        await _pilot(app2).press("ctrl+t")
        await _pilot(app2).pause()
        self.assertEqual(app2.screen.window_manager.count, 1, "keys work on the empty desktop")
        self.assertTrue(
            any(n.source == "session" for n in app2.screen.notify_service.history),
            "the bad file is reported through the notification service (§5)",
        )

    async def test_a_saved_workspace_beyond_the_count_is_clamped_not_crashed(self):
        await self._boot()
        await self._open("files")
        saved = await self._quit()
        saved["workspace"] = 99
        saved["windows"][0]["workspace"] = 99
        self.session_path.write_text(json.dumps(saved), encoding="utf-8")
        app2 = await self._boot()
        manager = app2.screen.window_manager
        self.assertTrue(await wait_until(lambda: manager.count == 1, _pilot(app2), timeout=10.0))
        self.assertLess(manager.workspace, manager.workspace_count)
        self.assertEqual(manager.records[0].workspace, manager.workspace_count - 1)

    # -- per-app state ---------------------------------------------------------------

    async def test_a_clean_editor_window_reopens_its_file(self):
        path = self.box / "note.txt"
        path.write_text("from the last session\n", encoding="utf-8")
        await self._boot()
        await self._open("editor")
        view = self.app.screen.window_manager.active.content
        view.open_path(path)
        self.assertTrue(await wait_until(lambda: view.opens == 1, self.pilot, timeout=8.0))
        self.assertFalse(view.dirty)
        saved = await self._quit()
        state = saved["windows"][0]["app_state"]
        self.assertEqual(state["path"], str(path))
        self.assertNotIn("dirty", state,
                         "the clean buffer is clean at the save moment (a typed `q` would say otherwise)")
        self.assertNotIn("text", state, "a clean buffer carries its path and nothing else (§11 P7)")
        app2 = await self._boot()
        manager = app2.screen.window_manager
        self.assertTrue(await wait_until(lambda: manager.count == 1, _pilot(app2), timeout=10.0))
        view2 = manager.records[0].content
        self.assertTrue(
            await wait_until(lambda: view2.opens == 1, _pilot(app2), timeout=8.0),
            "the file is re-read — the bytes were never in the session and need not be",
        )
        self.assertEqual(view2.path, path)
        self.assertFalse(view2.dirty)

    async def test_a_dirty_buffer_comes_back_dirty_not_rewritten_as_clean(self):
        path = self.box / "wip.txt"
        path.write_text("saved\n", encoding="utf-8")
        await self._boot()
        await self._open("editor")
        view = self.app.screen.window_manager.active.content
        view.open_path(path)
        self.assertTrue(await wait_until(lambda: view.opens == 1, self.pilot, timeout=8.0))
        # An edit through the TextArea's own document API (what typing performs under the hood):
        # the Changed event marks the buffer dirty exactly as a keystroke would.
        view.area.insert(" unsaved", location=(0, len("saved")))
        self.assertTrue(await wait_until(lambda: view.dirty, self.pilot))
        saved = await self._quit()
        state = saved["windows"][0]["app_state"]
        self.assertTrue(state["dirty"])
        self.assertIn("saved unsaved", state["text"])
        self.assertEqual(path.read_text(encoding="utf-8"), "saved\n",
                         "quitting wrote nothing: unsaved work stays unsaved, not overwritten")
        app2 = await self._boot()
        manager = app2.screen.window_manager
        self.assertTrue(await wait_until(lambda: manager.count == 1, _pilot(app2), timeout=10.0))
        view2 = manager.records[0].content
        self.assertTrue(
            await wait_until(lambda: view2.dirty, _pilot(app2), timeout=8.0),
            "dirty state is never restored as clean (§11 P7)",
        )
        self.assertEqual(view2.area.text, "saved unsaved\n")
        self.assertEqual(view2.path, path)
        self.assertFalse(view2._restored_dirty, "the restore flag is consumed once spent")
        self.assertEqual(path.read_text(encoding="utf-8"), "saved\n",
                         "and restoring alone still writes nothing")

    async def test_an_unsaveable_dirty_buffer_stops_quit_and_names_the_window(self):
        path = self.box / "big.txt"
        path.write_text("x" * 400, encoding="utf-8")
        await self._boot()
        await self._open("editor")
        view = self.app.screen.window_manager.active.content
        view.open_path(path)
        self.assertTrue(await wait_until(lambda: view.opens == 1, self.pilot, timeout=8.0))
        view.area.text = "y" * 400
        view.dirty = True
        view.set_class(True, "dirty")
        await self.pilot.pause()
        # The editor holds the keyboard, so this is how the quit *action* reaches the app:
        # exactly what the `q` binding calls, veto included (§0 P6: a focused text widget eats q).
        # The cap patch spans the whole quit — it is the *saving* that must find the buffer
        # unsaveable, not merely the veto's question.
        with mock.patch("nhsd.apps.editor.view.SESSION_TEXT_CAP", 128):
            self.app.action_quit_desktop()
            await self.pilot.pause()
            self.assertTrue(self.app.is_running, "the veto must have stopped the quit")
            self.assertIsInstance(self.app.screen, ConfirmScreen,
                                  "quit must stop and name what the session cannot bring back")
            await self.pilot.press("n")
            await self.pilot.pause()
            self.assertIsInstance(self.app.screen, WorkspaceScreen,
                                  "and 'n' leaves the desktop exactly as it was")
            self.assertTrue(self.app.is_running)
            self.app.action_quit_desktop()
            await self.pilot.pause()
            await self.pilot.press("y")
            await self.pilot.pause()
            await _close_quietly(self._context)
        self.app = None
        saved = json.loads(self.session_path.read_text(encoding="utf-8"))
        self.assertTrue(saved["windows"][0]["app_state"]["oversize"])
        app2 = await self._boot()
        self.assertFalse(
            await wait_until(lambda: app2.screen.window_manager.count > 0, _pilot(app2),
                             timeout=1.5),
            "an oversize dirty buffer is skipped on restore, not opened half-present",
        )
        self.assertTrue(
            any("too large" in n.body for n in app2.screen.notify_service.history),
            "and the skip says what was lost (§11 P7: never silently)",
        )

    async def test_files_navigation_state_returns(self):
        sub = self.box / "sub"
        sub.mkdir()
        await self._boot()
        await self._open("files")
        self.app.screen.window_manager.active.content.navigate(sub)
        await self._quit()
        app2 = await self._boot()
        manager = app2.screen.window_manager
        self.assertTrue(await wait_until(lambda: manager.count == 1, _pilot(app2), timeout=10.0))
        self.assertTrue(
            await wait_until(lambda: manager.records[0].content.path == sub, _pilot(app2),
                             timeout=8.0),
            "the directory on screen is the files app's whole state (§11 P7)",
        )

    async def test_a_dead_path_in_a_saved_state_never_breaks_the_session(self):
        await self._boot()
        await self._open("files", "system")
        saved = await self._quit()
        saved["windows"][0]["app_state"] = {"path": "/no/such/directory/anywhere"}
        self.session_path.write_text(json.dumps(saved), encoding="utf-8")
        app2 = await self._boot()
        manager = app2.screen.window_manager
        self.assertTrue(
            await wait_until(lambda: manager.count == 2, _pilot(app2), timeout=10.0),
            "one app's stale state does not take the session down (§11 P7 partial-failure rule)",
        )

    async def test_the_terminal_restores_as_a_fresh_shell_never_a_resurrected_process(self):
        # §11 P7: the live child is not state. The *window* is — it comes back, and a new shell
        # starts under it. Nothing pretends to revive the old one.
        script = "import time\nprint('READY', flush=True)\ntime.sleep(120)\n"
        from nhsd.apps.terminal.view import TerminalView

        await self._boot()
        view = TerminalView(self.app.screen.launcher, default_config().launcher,
                            argv=python_command(script))
        await self.app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        self.assertTrue(
            await wait_until(lambda: view.launch is not None and view.launch.alive,
                             self.pilot, timeout=8.0)
        )
        old_pid = view.launch.pid
        saved = await self._quit()
        self.assertEqual(saved["windows"][0]["app"], "terminal")
        self.assertNotIn("app_state", saved["windows"][0], "there is nothing to serialise (§6)")
        app2 = await self._boot()
        self.assertTrue(
            await wait_until(lambda: not pid_alive(old_pid), _pilot(app2), timeout=5.0),
            "the old session ended with the desktop",
        )
        manager = app2.screen.window_manager
        self.assertTrue(await wait_until(lambda: manager.count == 1, _pilot(app2), timeout=10.0))
        fresh = manager.records[0].content
        self.assertTrue(
            await wait_until(lambda: fresh.launch is not None and fresh.launch.alive,
                             _pilot(app2), timeout=8.0),
            "the restored terminal opens a new, live shell",
        )
        self.assertNotEqual(fresh.launch.pid, old_pid)

    async def test_no_session_service_means_no_session_ever(self):
        # The default NhsdApp() — every P0–P6 test's app — neither reads nor writes state files.
        config = default_config()
        config.shell.show_clock = False
        app = NhsdApp(config)
        self.assertIsNone(app.session_service)
        context = app.run_test(size=(80, 24))
        pilot = await context.__aenter__()
        self.addAsyncCleanup(_close_quietly, context)
        await pilot.pause()
        await app.screen.context.open_app("files")
        await pilot.pause()
        app.screen.focus()
        await pilot.pause()
        await pilot.press("q")
        await pilot.pause()
        await _close_quietly(context)
        self.assertFalse(self.session_path.exists(),
                         "no service, no file: the user's state dir is never touched by accident")


def _pilot(app: NhsdApp):
    """The live pilot of an app booted through `_boot` (stored there by `SessionDesktopTest`)."""
    return app._nhsd_test_pilot


async def _close_quietly(context) -> None:
    try:
        await context.__aexit__(None, None, None)
    except Exception:  # pragma: no cover - teardown of a torn-down app
        pass


__all__ = []  # the module is tests; nothing to export
