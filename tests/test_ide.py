"""NHS IDE: the registered window, the tree→buffer door, the save door, the close guard.

Fixture shape follows `EditorDesktopTest` — the headless desktop with the real registry, real
workers and real dialogs. Where a dialog owns the key (its letter answers), keys drive it; where
the click is incidental to the fact under test, `Button.press()` posts the framework's own
"pressed by a user" message (`_button.py:422`), and the tree's activation is exercised through
the message it itself posts on enter/click of a file (`DirectoryTree.FileSelected`,
`_directory_tree.py:585`). The bar's geometry at the §7 floor is asserted as regions, the
`test_wm.py` convention — layout state, not pixels.

* **Registration** — one `AppSpec` line, category `tools`, no keyboard chord (palette/Start
  are its doors, §14); the two-places rule is the architecture suite's, not this file's.
* **Dirty honesty** — a load starts clean, an edit marks dirty, close over dirty asks, Cancel
  changes nothing, Discard closes, Save-then-close lands bytes on disk first (§11 P6 promise).
* **Language is a declaration** — the suffix table answers, `TextArea.language` stores; whether
  a grammar highlights is Textual's and the box's (§10), never this view's concern.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from textual.widgets import Button, DirectoryTree

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps.ide.view import IdeView, language_for
from nhsd.shell.taskbar import Taskbar
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.dialog import ChoiceScreen, PromptScreen
from nhsd.widgets.startmenu import group_apps
from tests.helpers import wait_until


def desktop_env(root: Path) -> dict[str, str]:
    """An isolated `$HOME` + XDG set: nothing in this file ever touches the user's real config."""
    return {
        "HOME": str(root),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CONFIG_DIRS": str(root / "etc" / "xdg"),
        "TERM": "xterm",
    }


class LanguageTableTest(unittest.TestCase):
    """The suffix declaration — pure data, no widget, no disk."""

    def test_the_five_languages_the_ide_names(self):
        self.assertEqual(language_for(Path("a.py")), "python")
        self.assertEqual(language_for(Path("game.LUA")), "lua")          # case-insensitive
        self.assertEqual(language_for(Path("build.sh")), "bash")
        self.assertEqual(language_for(Path("profile.bash")), "bash")
        self.assertEqual(language_for(Path("driver.c")), "c")
        self.assertEqual(language_for(Path("iface.h")), "c")
        for cpp in ("app.cpp", "app.cc", "app.cxx", "app.hpp"):
            self.assertEqual(language_for(Path(cpp)), "cpp", cpp)

    def test_unknown_suffixes_are_plain_text(self):
        for name in ("notes.md", "data.json", "Makefile", "script.py.txt"):
            self.assertIsNone(language_for(Path(name)), name)


class IdeDesktopTest(unittest.IsolatedAsyncioTestCase):
    """The IDE through the real desktop: registry, context, window, worker, dialogs (§3)."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        from tests.helpers import close_nhsd_handlers

        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-ide-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self._old_env = dict(os.environ)
        os.environ.update(desktop_env(self.root))
        # `clear` alone would empty the map; restore afterwards:
        def _restore():
            os.environ.clear()
            os.environ.update(self._old_env)
        self.addCleanup(_restore)
        (self.root / "demo.py").write_text("print('hi')\n", encoding="utf-8")
        (self.root / "notes.md").write_text("# notes\n", encoding="utf-8")
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace: WorkspaceScreen = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    async def _open_ide(self) -> IdeView:
        window = await self.workspace.context.open_app("ide")
        self.assertIsNotNone(window)
        await self.pilot.pause()
        record = self.workspace.window_manager.record_for_app("ide")
        self.assertIsInstance(record.content, IdeView)
        return record.content

    async def _wait_tree(self, view: IdeView) -> None:
        names = {"demo.py", "notes.md"}
        loaded = await wait_until(
            lambda: {n.data.path.name for n in view.file_tree.root.children
                     if n.data and n.data.path} >= names,
            self.pilot, timeout=10.0,
        )
        self.assertTrue(loaded, "the tree never listed the fixture files")

    def _select_file(self, view: IdeView, name: str) -> None:
        """Activate a tree row the way the widget itself does (its own posted message)."""
        node = next(n for n in view.file_tree.root.children
                    if n.data and n.data.path and n.data.path.name == name)
        view.file_tree.post_message(DirectoryTree.FileSelected(node, node.data.path))

    # -- registration ---------------------------------------------------------------

    async def test_the_ide_is_registered_and_reaches_the_tools_menu(self) -> None:
        spec = registry.spec("ide")
        self.assertIsNotNone(spec)
        self.assertIn(spec, registry.APPS)
        self.assertEqual(spec.title, "NHS IDE")
        self.assertEqual(spec.category, "tools")
        # The Start menu reads the same one list (post-P23): the IDE row must be under Utilities.
        groups = group_apps(registry.APPS)
        by_label = {g.label: [e.app_id for e in g.entries] for g in groups}
        self.assertIn("ide", by_label["Utilities"])

    # -- open via the tree ----------------------------------------------------------

    async def test_selecting_a_file_loads_it_clean_with_its_language(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        self._select_file(view, "demo.py")
        opened = await wait_until(lambda: view.path is not None, self.pilot, timeout=10.0)
        self.assertTrue(opened, "the tree selection never reached the buffer")
        await self.pilot.pause(0.2)  # let the feed's queued Changed messages be absorbed
        self.assertEqual(view.area.text, "print('hi')\n")
        self.assertEqual(view.area.language, "python")
        self.assertFalse(view.dirty, "opening a file starts clean (§11 P6's promise)")
        self.assertEqual(view.opens, 1)
        self.assertTrue(view.is_attached, "the open flow must not tear the view down")

    async def test_a_refused_read_is_reported_and_the_buffer_untouched(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        text_before = view.area.text
        view.open_path(self.root / "demo.py" / "inside-a-file.txt")  # ENOTDIR: the service says no
        settled = await wait_until(lambda: bool(view.notes), self.pilot, timeout=10.0)
        self.assertTrue(settled, "a refused open must be reported, never silent (§6)")
        self.assertEqual(view.area.text, text_before)
        self.assertIsNone(view.path, "a failed open does not move the buffer")

    # -- save -----------------------------------------------------------------------

    async def test_save_writes_through_the_service_and_clears_dirty(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        self._select_file(view, "demo.py")
        await wait_until(lambda: view.path is not None, self.pilot, timeout=10.0)
        await self.pilot.pause(0.2)
        view.area.insert("x = 1\n", location=view.area.document.end)
        dirtied = await wait_until(lambda: view.dirty, self.pilot)
        self.assertTrue(dirtied, "an edit must mark the buffer")
        view.action_save()
        saved = await wait_until(lambda: not view.dirty, self.pilot, timeout=10.0)
        self.assertTrue(saved, "the save must clear the dirty flag when the write lands")
        self.assertEqual((self.root / "demo.py").read_text(encoding="utf-8"),
                         "print('hi')\nx = 1\n")
        self.assertTrue(view.saves[-1].ok)

    async def test_an_unnamed_buffer_asks_before_saving(self) -> None:
        view = await self._open_ide()
        view.action_save()  # no path: the prompt is the only honest answer (§11 P6's shape)
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, PromptScreen)
        target = self.root / "made-in-ide.c"
        view._prompt_save_name(str(target))  # the dialog's answer seam (the editor tests' pattern)
        landed = await wait_until(lambda: target.is_file(), self.pilot, timeout=10.0)
        self.assertTrue(landed, "the answered name is where the save went")
        self.assertEqual(view.path, target)
        self.assertEqual(view.area.language, "c", "the name's suffix declared the language")

    # -- new --------------------------------------------------------------------------

    async def test_new_clears_and_starts_clean_even_with_a_name(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        self._select_file(view, "demo.py")
        await wait_until(lambda: view.path is not None, self.pilot, timeout=10.0)
        await self.pilot.pause(0.2)
        view.action_new()
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, PromptScreen, "New asks for the name to save under")
        view._prompt_new_name(str(self.root / "fresh.lua"))
        await self.pilot.pause(0.3)  # the clear posts one Changed; the counter absorbs it
        self.assertEqual(view.area.text, "")
        self.assertIsNone(view.path)
        self.assertEqual(str(view._pending_name), str(self.root / "fresh.lua"))
        self.assertIsNone(view.area.language)
        self.assertFalse(view.dirty, "starting a new buffer is not an unsaved edit (§6 honesty)")

    # -- close --------------------------------------------------------------------------

    async def test_close_button_on_a_clean_window_closes_it(self) -> None:
        view = await self._open_ide()
        view.query_one("#ide-close", Button).press()
        gone = await wait_until(
            lambda: self.workspace.window_manager.record_for_app("ide") is None,
            self.pilot, timeout=10.0,
        )
        self.assertTrue(gone)

    async def test_close_over_dirty_asks_and_cancel_changes_nothing(self) -> None:
        view = await self._open_ide()
        view.area.insert("doomed bytes\n")
        await wait_until(lambda: view.dirty, self.pilot)
        view.query_one("#ide-close", Button).press()
        asked = await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot)
        self.assertTrue(asked, "a dirty buffer may not be closed quietly (§11 P6)")
        await self.pilot.press("c")  # the dialog's Cancel letter
        await self.pilot.pause(0.2)
        self.assertIsInstance(self.app.screen, WorkspaceScreen)
        self.assertIsNotNone(self.workspace.window_manager.record_for_app("ide"),
                             "Cancel leaves the window exactly as it was")

    async def test_close_after_discard_closes_the_window(self) -> None:
        view = await self._open_ide()
        view.area.insert("doomed bytes\n")
        await wait_until(lambda: view.dirty, self.pilot)
        view.query_one("#ide-close", Button).press()
        await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot)
        await self.pilot.press("d")
        gone = await wait_until(
            lambda: self.workspace.window_manager.record_for_app("ide") is None,
            self.pilot, timeout=10.0,
        )
        self.assertTrue(gone)

    async def test_close_choice_save_lands_bytes_before_the_window_goes(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        self._select_file(view, "notes.md")
        await wait_until(lambda: view.path is not None, self.pilot, timeout=10.0)
        await self.pilot.pause(0.2)
        view.area.move_cursor(view.area.document.end)  # a fresh open parks the cursor at (0, 0)
        view.area.insert("added\n")
        await wait_until(lambda: view.dirty, self.pilot)
        view.query_one("#ide-close", Button).press()
        await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot)
        await self.pilot.press("s")  # Save first — the save worker resumes the close (§11 P14)
        gone = await wait_until(
            lambda: self.workspace.window_manager.record_for_app("ide") is None,
            self.pilot, timeout=10.0,
        )
        self.assertTrue(gone, "the resumed close ran after the save")
        self.assertEqual((self.root / "notes.md").read_text(encoding="utf-8"),
                         "# notes\nadded\n", "the bytes hit disk before the window died")


class IdeLayoutFloorTest(unittest.IsolatedAsyncioTestCase):
    """The §7 floor: at 80×24 every part of the IDE is on screen and nothing overlaps."""

    async def asyncSetUp(self) -> None:
        from tests.helpers import close_nhsd_handlers

        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-ide-floor-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self._old_env = dict(os.environ)
        os.environ.update(desktop_env(self.root))
        def _restore():
            os.environ.clear()
            os.environ.update(self._old_env)
        self.addCleanup(_restore)
        (self.root / "a.py").write_text("pass\n", encoding="utf-8")
        self.app = NhsdApp()
        self._session = self.app.run_test(size=(80, 24))
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    async def test_bar_panes_and_buttons_hold_at_the_floor(self) -> None:
        window = await self.workspace.context.open_app("ide")
        self.assertIsNotNone(window)
        for _ in range(10):
            await self.pilot.pause(0.05)
        record = self.workspace.window_manager.record_for_app("ide")
        view = record.content
        win = record.widget.region
        self.assertLessEqual(win.x + win.width, 80, "the window sits inside the screen")
        self.assertEqual(view.bar.region.height, 2, "the header is the double-height bar")
        self.assertEqual(view.body.region.y, view.bar.region.y + 2, "panes start below the bar")
        tree, area = view.file_tree.region, view.area.region
        self.assertEqual(tree.width, 26)
        self.assertGreaterEqual(area.x, tree.right - 1, "the editor pane sits right of the tree")
        self.assertGreater(area.width, 20, "the editor pane keeps a usable width")
        self.assertGreater(area.height, 4, "the editor pane keeps visible lines")
        strip = self.workspace.query_one(Taskbar).region
        self.assertLessEqual(win.y + win.height, strip.y, "no overlap with the taskbar row")
        for b in view.query(Button):
            self.assertGreaterEqual(b.region.x, win.x)
            self.assertLessEqual(b.region.right, win.right,
                                 f"{b.id} must stay inside the frame at the floor")
            self.assertGreater(b.region.width, 0, f"{b.id} clipped away at 80 columns")


if __name__ == "__main__":
    unittest.main()
