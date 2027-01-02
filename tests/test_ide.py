"""NHS IDE: the tabs, the tree→buffer door, the save door, the close guards, run/check.

Fixture shape follows `EditorDesktopTest` — the headless desktop with the real registry, real
workers and real dialogs. Where a dialog owns the key (its letter answers), keys drive it; where
the click is incidental to the fact under test, `BarChip.press()` posts the widget's own
"pressed by a user" message (the `Button.press()` idiom, kept for the chip), and the tree's
activation is exercised through the message it itself posts on enter/click of a file
(`DirectoryTree.FileSelected`, `_directory_tree.py:585`). The bar's geometry at the §7 floor is
asserted as regions, the `test_wm.py` convention — layout state, not pixels.

The post-P23 "make it an IDE" pass grew the pinned contracts:

* **Registration** — one `AppSpec` line, category `tools`, no keyboard chord (palette/Start
  are its doors, §14); it now also declares `accepts_path` (§11 P14's opener list).
* **Buffers in tabs** — a file opens into a tab; the same file activates (and clean-reloads);
  the starter buffer is filled, not stacked; the cap refuses loudly.
* **Dirty honesty, per buffer** — a load starts clean, an edit marks its own buffer (and its
  tab label), `ctrl+w` closes the *window* (C3 R4 — asking once about every dirty buffer), and
  the buffer close lives on the popup chip and the palette row (asking first), Cancel changes
  nothing, Save-then-close lands bytes on disk first.
* **Highlighting is Textual's own door** — `LANGUAGE_BY_SUFFIX` names only languages Textual
  8.2.8 bundles tree-sitter queries for (python and bash lead); `apply_language` hands the name
  to `TextArea.language` and falls back to plain when the environment has no grammar (§6, §10).
* **Run/Check ride the launcher** — fixed argv, the desktop's one spawn seam (§5), output in
  the window's own dock; a dirty buffer is asked first; f10 hides the dock and stops the child.
* **Auto-indent** — Enter keeps the line's indent and opens a level after `:` (Python's block
  header, Bash's `case` arm) as one undoable, dirtying keystroke.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rich.cells import cell_len
from textual.containers import ItemGrid
from textual.widgets import DirectoryTree, TabbedContent
# The exception Textual's synchronous `language` watcher raises when a tree-sitter grammar
# cannot be loaded. Imported from its private module *in the test only*, on purpose: if a
# future Textual moves or renames it, this file fails at import and the guard in
# `apply_language` gets re-audited — a guard nobody can break silently is not a guard.
from textual.widgets._text_area import LanguageDoesNotExist

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps.ide.editing import (
    LANGUAGE_BY_SUFFIX,
    MAX_BUFFERS,
    IdeTextArea,
    apply_language,
    language_for,
)
from nhsd.apps.ide.view import (BAR_ACTIONS, BAR_CHIPS, SHORTCUTS, BarChip, IdeView, ShortcutGrid,
                                exec_argv, exec_verdict,
                                bar_max_cell_width, bar_min_cell_width, shortcut_chip_id,
                                shortcut_min_cell_width)
from nhsd.services.launcher import Launch, ProcessState
from nhsd.util.i18n import _
from nhsd.shell.taskbar import Taskbar
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.wm.window import TitleRow
from nhsd.widgets.dialog import ChoiceScreen, PromptScreen
from nhsd.widgets.process import ProcessOutput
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

    def test_python_and_bash_are_first_class(self):
        self.assertEqual(language_for(Path("a.py")), "python")
        self.assertEqual(language_for(Path("stubs.pyi")), "python")
        self.assertEqual(language_for(Path("build.sh")), "bash")
        self.assertEqual(language_for(Path("profile.bash")), "bash")
        # Case-insensitive, like every filesystem's own idea of a suffix.
        self.assertEqual(language_for(Path("script.PY")), "python")

    def test_the_config_family_textual_ships_queries_for(self):
        for name, language in (("c.json", "json"), ("c.yaml", "yaml"), ("c.yml", "yaml"),
                               ("c.toml", "toml"), ("notes.md", "markdown"),
                               ("page.html", "html"), ("app.js", "javascript")):
            self.assertEqual(language_for(Path(name)), language, name)

    def test_every_named_language_has_a_bundled_query(self):
        """The table names only languages Textual 8.2.8 bundles highlight queries for: the
        wheels in `textual[syntax]` are one set, and a name outside it can never paint — the
        old `c`/`cpp`/`lua` rows are exactly that dead declaration, so they are gone."""
        bundled = {"bash", "css", "go", "html", "java", "javascript", "json", "markdown",
                   "python", "regex", "rust", "sql", "toml", "xml", "yaml"}
        self.assertLessEqual(set(LANGUAGE_BY_SUFFIX.values()), bundled)

    def test_unknown_suffixes_are_plain_text(self):
        for name in ("driver.c", "app.cpp", "game.lua", "Makefile", "script.py.txt"):
            self.assertIsNone(language_for(Path(name)), name)


class ApplyLanguageTest(unittest.TestCase):
    """The language door: declares what loads, falls back to plain, never raises upward."""

    class _HalfGrammarTextArea:
        """Doubles a `TextArea` in the half-installed environment: Textual's watcher runs
        *synchronously inside* `area.language = name` (measured on 8.2.8) and raises for every
        language whose grammar cannot load, leaving the reactive holding the bad name."""

        def __init__(self, loadable: tuple[str, ...] = ("python", "bash")) -> None:
            self._language = None
            self._loadable = loadable
            self.sets: list = []

        @property
        def language(self):
            return self._language

        @language.setter
        def language(self, value):
            self.sets.append(value)
            if value is not None and value not in self._loadable:
                raise LanguageDoesNotExist(f"no grammar for {value!r}")
            self._language = value

    def test_a_loadable_language_is_declared_and_answers(self):
        area = self._HalfGrammarTextArea()
        self.assertEqual(apply_language(area, "python"), "python")
        self.assertEqual(area.language, "python")
        self.assertEqual(area.sets, ["python"], "one assignment when the environment answers")

    def test_an_unloadable_language_resets_to_plain_and_answers_none(self):
        area = self._HalfGrammarTextArea()
        self.assertIsNone(apply_language(area, "lua"), "the guard must eat Textual's raise")
        self.assertIsNone(area.language, "and the reactive must not keep the bad name")
        self.assertEqual(area.sets, ["lua", None], "the reset re-runs the watcher on plain")

    def test_none_is_a_quiet_declaration_of_plain(self):
        area = self._HalfGrammarTextArea()
        apply_language(area, "python")
        self.assertIsNone(apply_language(area, None))
        self.assertIsNone(area.language)


class ExecArgvTest(unittest.TestCase):
    """The run/check argv — pure, fixed, never a shell string (§5/§9)."""

    def test_python_and_bash_have_run_and_check_forms(self):
        path = Path("/home/user/tool.py")
        self.assertEqual(exec_argv("run", "python", path), ["python3", str(path)])
        self.assertEqual(exec_argv("check", "python", path),
                         ["python3", "-m", "py_compile", str(path)])
        sh = Path("/home/user/build.sh")
        self.assertEqual(exec_argv("run", "bash", sh), ["bash", str(sh)])
        self.assertEqual(exec_argv("check", "bash", sh), ["bash", "-n", str(sh)])

    def test_any_other_language_is_edited_not_run(self):
        self.assertIsNone(exec_argv("run", "json", Path("x.json")))
        self.assertIsNone(exec_argv("check", "markdown", Path("x.md")))
        self.assertIsNone(exec_argv("run", "", Path("x")))


class ExecVerdictTest(unittest.TestCase):
    """The check/run lifecycle as a pure function of the launcher's own record (§8: no clock)."""

    @staticmethod
    def _launch(state, exit_code=None, error=None):
        return Launch(id=1, argv=("python3",), title="check x.py", state=state,
                      exit_code=exit_code, error=error)

    def test_a_live_child_is_running(self):
        self.assertEqual(exec_verdict(self._launch(ProcessState.RUNNING)),
                         ("Running…", "cyan"))

    def test_a_clean_exit_is_passed(self):
        self.assertEqual(exec_verdict(self._launch(ProcessState.EXITED, 0))[0], "Passed")

    def test_a_nonzero_exit_is_failed(self):
        self.assertEqual(exec_verdict(self._launch(ProcessState.EXITED, 1))[0], "Failed")
        self.assertEqual(exec_verdict(self._launch(ProcessState.EXITED, 2))[0], "Failed")

    def test_a_program_that_never_started_is_error(self):
        words, style = exec_verdict(
            self._launch(ProcessState.FAILED, error="python3: command not found"))
        self.assertEqual(words, "Error")
        self.assertEqual(style, "bold red")

    def test_an_exit_with_no_status_is_error_not_passed(self):
        """A reaped child that answered nothing is unknown, and unknown is not success (§6)."""
        self.assertEqual(exec_verdict(self._launch(ProcessState.EXITED, None))[0], "Error")

    def test_a_child_this_window_put_down_is_stopped_not_failed(self):
        self.assertEqual(exec_verdict(self._launch(ProcessState.STOPPED, -15))[0], "Stopped")

    def test_the_four_verdicts_the_panel_promises_are_all_reachable(self):
        answers = {exec_verdict(self._launch(state, code))[0] for state in ProcessState
                   for code in (None, 0, 1, -15)}
        self.assertLessEqual({"Running…", "Passed", "Failed", "Error"}, answers)


class ShortcutTableTest(unittest.TestCase):
    """The popup's data: one table, the window's real actions, and columns that fit its words.

    C3 ruling R4 retargets (by name, none weakened): the `close_buffer` row lost its chord and
    became the popup-chip/palette door, so `test_every_entry_names_an_action_the_view_has`
    asserts a NON-EMPTY name for every row with exactly the one ruled chord-less row, and
    `test_every_advertised_chord_is_a_binding_the_window_answers` skips empty chords — then
    positively pins that `ctrl+w` is gone from the popup AND that the view now binds it to the
    window close. Everything else in the table still advertises a live chord.
    """

    def test_every_entry_names_an_action_the_view_has(self):
        for action, name, chord in SHORTCUTS:
            self.assertTrue(callable(getattr(IdeView, f"action_{action}", None)), action)
            self.assertTrue(name, f"{action} needs words")
            self.assertIsInstance(chord, str, f"{action} needs a chord column (may be empty)")
        chordless = [action for action, _name, chord in SHORTCUTS if not chord]
        self.assertEqual(chordless, ["close_buffer"],
                         "C3 R4 ruled exactly one chord-less row: the buffer close")

    def test_every_advertised_chord_is_a_binding_the_window_answers(self):
        """The popup is a promise about the keyboard: it may not advertise an unbound key.

        The display spellings the hint line always used map back onto the binding keys here —
        `ctrl+/` is Textual's `ctrl+underscore`, `ctrl+^` is `ctrl+circumflex_accent` — and the
        plain function keys need no translation at all. C3 R4: the chord-less `close_buffer`
        row advertises no key and is skipped by this promise — while `ctrl+w` itself must NOT
        appear in any row (it belongs to the window close now) and must answer
        `close_window_request` in the binding table.
        """
        shown = {binding.key: binding for binding in IdeView.BINDINGS}
        spelling = {"ctrl+/": "ctrl+underscore", "ctrl+^": "ctrl+circumflex_accent",
                    "ctrl+]": "ctrl+right_square_bracket"}
        for _action, _name, chord in SHORTCUTS:
            if not chord:
                continue  # the R4 row: chip and palette doors, no chord — pinned above
            self.assertIn(spelling.get(chord, chord), shown, f"{chord} is not bound")
        self.assertNotIn("ctrl+w", {chord for _a, _n, chord in SHORTCUTS},
                         "R4: the popup may not keep advertising the freed chord")
        self.assertEqual(shown["ctrl+w"].action, "close_window_request")
        self.assertTrue(shown["ctrl+w"].priority, "the reclaim needs priority (§0 P6)")

    def test_the_entry_ids_are_unique_and_derived_from_the_table(self):
        ids = [shortcut_chip_id(index) for index in range(len(SHORTCUTS))]
        self.assertEqual(len(ids), len(set(ids)), "two entries may share an action, not an id")
        self.assertEqual(shortcut_chip_id(3), "ide-shortcut-3")

    def test_the_column_floor_clears_the_widgets_own_box(self):
        """The floor is a whole entry line plus the chip's padding — the chip's own box.

        A `BarChip` is one row of `padding: 0 1` text: its box is the entry's cells plus two.
        `ItemGrid` divides the width it has into at least `min_column_width` cells, so a floor
        of `widest + 2` guarantees every entry paints whole in every cell it can land in —
        clipped text is the failure mode this pins away, and `tests/test_ide.py`'s layout sweep
        re-asserts it at every width the window can be resized to.
        """
        widest = max(cell_len(name) + 1 + cell_len(chord) for _a, name, chord in SHORTCUTS)
        self.assertEqual(shortcut_min_cell_width(), widest + 2)
        # A longer action added tomorrow widens the floor by itself; it never splits.
        wider = shortcut_min_cell_width((("run", _("Widest action yet"), "ctrl+home"),))
        self.assertEqual(wider, cell_len("Widest action yet") + 1 + cell_len("ctrl+home") + 2)

    def test_the_toolbar_floor_tracks_its_own_labels(self):
        longest = max(cell_len(label) for _id, label in BAR_CHIPS)
        self.assertEqual(bar_min_cell_width(), longest + 4,
                         "the floor is the label plus its padding and the gutter's share — "
                         "anything less and a narrow window clips the chip")
        self.assertEqual(bar_max_cell_width(), bar_min_cell_width() + 2,
                         "the ceiling keeps a wide window's row tight: free width collects "
                         "at the row's end, not as a dozen cells between every chip")

    def test_every_toolbar_chip_is_dispatched(self):
        for chip_id, _label in BAR_CHIPS:
            self.assertIn(chip_id, BAR_ACTIONS, f"{chip_id} would press and do nothing")


class AutoIndentTest(unittest.IsolatedAsyncioTestCase):
    """The notepad-to-IDE tell, measured on the real widget (no desktop needed)."""

    async def test_enter_keeps_the_line_indent(self):
        app_area = IdeTextArea("    alpha\n", tab_behavior="indent")
        from textual.app import App

        class Holder(App):
            def compose(self):
                yield app_area

        app = Holder()
        async with app.run_test(size=(60, 12)) as pilot:
            app_area.indent_type = "tabs"
            app_area.move_cursor((0, 9))  # end of `    alpha`
            await pilot.press("enter")
            await pilot.pause()
            self.assertEqual(app_area.text.splitlines()[:2], ["    alpha", "    "])
            row, column = app_area.cursor_location
            self.assertEqual((row, column), (1, 4), "the caret sits after the copied indent")

    async def test_a_colon_header_opens_one_more_level(self):
        app_area = IdeTextArea("def f():", tab_behavior="indent")
        from textual.app import App

        class Holder(App):
            def compose(self):
                yield app_area

        app = Holder()
        async with app.run_test(size=(60, 12)) as pilot:
            app_area.indent_type = "tabs"
            app_area.move_cursor((0, 8))
            await pilot.press("enter")
            await pilot.pause()
            lines = app_area.text.split("\n")
            self.assertEqual(lines[1], "\t", "`def f():` opens a tab of body indent")
            self.assertEqual(app_area.cursor_location, (1, 1))


class IdeDesktopTest(unittest.IsolatedAsyncioTestCase):
    """The IDE through the real desktop: registry, context, window, workers, dialogs (§3)."""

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
        (self.root / "run.sh").write_text("echo hello\n", encoding="utf-8")
        (self.root / "broken.py").write_text("def oops(:\n", encoding="utf-8")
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
        names = {"demo.py", "notes.md", "run.sh", "broken.py"}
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

    async def _open_file(self, view: IdeView, name: str) -> None:
        self._select_file(view, name)
        landed = await wait_until(
            lambda: any(b.path is not None and b.path.name == name for b in view.buffers.values()),
            self.pilot, timeout=10.0,
        )
        self.assertTrue(landed, f"{name} never reached a buffer")
        await self.pilot.pause(0.2)  # let the feed's queued Changed messages be absorbed

    async def _open_path(self, view: IdeView, path: Path) -> None:
        """Open a file the tree has not listed (yet) through the window's external door."""
        view.request_path(str(path))
        landed = await wait_until(
            lambda: view.path is not None and view.path.name == path.name, self.pilot, timeout=10.0)
        self.assertTrue(landed, f"{path.name} never reached a buffer")
        await self.pilot.pause(0.2)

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

    async def test_the_ide_is_a_path_opener_after_the_editor(self) -> None:
        """§11 P14: "Open with… → NHS IDE" lists it, and the editor stays the *default* opener."""
        openers = [spec.id for spec in registry.openers()]
        self.assertEqual(openers[:2], ["editor", "ide"],
                         "registration order is the opener order (Files opens the first)")

    async def test_request_path_opens_a_new_tab(self) -> None:
        view = await self._open_ide()
        view.request_path(str(self.root / "demo.py"))
        await self._wait_tree(view)
        opened = await wait_until(
            lambda: view.path is not None and view.path.name == "demo.py",
            self.pilot, timeout=10.0,
        )
        self.assertTrue(opened, "the external hand-over must reach a buffer")
        self.assertEqual(len(view.buffers), 1, "the starter buffer is filled, not stacked")

    # -- open via the tree, into tabs ------------------------------------------------

    async def test_selecting_a_file_loads_it_clean_with_its_language(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        self.assertEqual(view.area.text, "print('hi')\n")
        self.assertEqual(view.area.language, "python")
        self.assertFalse(view.dirty, "opening a file starts clean (§11 P6's promise)")
        self.assertEqual(view.opens, 1)
        self.assertTrue(view.is_attached, "the open flow must not tear the view down")
        self.assertEqual(str(view.tabs.get_tab(view.tabs.active).label), "demo.py")

    async def test_two_files_stand_in_two_tabs_and_f4_cycles(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        await self._open_file(view, "run.sh")
        self.assertEqual(len(view.buffers), 2)
        self.assertEqual(view.path.name, "run.sh", "the newest tab is the active one")
        self.assertEqual(view.area.language, "bash")
        await self.pilot.press("f4")
        await self.pilot.pause()
        self.assertEqual(view.path.name, "demo.py", "f4 cycles buffers")
        # Editing one tab leaves the other's bytes alone (§ the whole point of tabs).
        view.area.insert("x = 2\n")
        await wait_until(lambda: view.dirty, self.pilot)
        self.assertEqual(view.buffers["ide-buffer-2"].area.text, "echo hello\n")
        self.assertFalse(view.buffers["ide-buffer-2"].dirty)
        self.assertEqual(str(view.tabs.get_tab("ide-buffer-1").label), "● demo.py")
        self.assertEqual(str(view.tabs.get_tab("ide-buffer-2").label), "run.sh")

    async def test_reopening_a_clean_tab_reloads_from_disk(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        (self.root / "demo.py").write_text("print('changed on disk')\n", encoding="utf-8")
        before = len(view.buffers)
        self._select_file(view, "demo.py")
        reloaded = await wait_until(
            lambda: view.area.text == "print('changed on disk')\n", self.pilot, timeout=10.0)
        self.assertTrue(reloaded, "the file on disk is the truth for a clean buffer")
        self.assertEqual(len(view.buffers), before, "and it activated the tab, never stacked one")

    async def test_the_buffer_cap_refuses_loudly(self) -> None:
        view = await self._open_ide()
        names = [f"f{n}.sh" for n in range(MAX_BUFFERS)]
        for name in names:
            (self.root / name).write_text(f"echo {name}\n", encoding="utf-8")
        await self._wait_tree(view)
        for index, name in enumerate(names, start=1):
            view.open_path(self.root / name)
            # One worker group, latest wins (§8): wait for this open to *land* (the tab is
            # registered and activated) before starting the next — an exclusive worker that
            # cancelled a sibling mid-read would otherwise race the count.
            filled = await wait_until(
                lambda want=index, named=name: (
                    len(view.buffers) == want
                    and view.path is not None and view.path.name == named
                ),
                self.pilot, timeout=20.0,
            )
            self.assertTrue(filled, f"{name} never reached its own tab")
        self.assertEqual(len(view.buffers), MAX_BUFFERS)
        (self.root / "one-too-many.sh").write_text("echo no\n", encoding="utf-8")
        view.open_path(self.root / "one-too-many.sh")
        refused = await wait_until(
            lambda: any("buffers" in note for note in view.notes), self.pilot, timeout=10.0)
        self.assertTrue(refused, "the cap refuses with words, not a silent drop (§6)")
        self.assertEqual(len(view.buffers), MAX_BUFFERS)

    async def test_a_refused_read_is_reported_and_leaves_no_empty_tab(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        text_before = view.area.text
        view.open_path(self.root / "demo.py" / "inside-a-file.txt")  # ENOTDIR: the service says no
        settled = await wait_until(lambda: bool(view.notes), self.pilot, timeout=10.0)
        self.assertTrue(settled, "a refused open must be reported, never silent (§6)")
        self.assertEqual(view.area.text, text_before)
        self.assertIsNone(view.path, "a failed open does not move the buffer")
        self.assertEqual(len(view.buffers), 1, "the rolled-back tab is gone, not empty beside it")

    async def test_a_half_installed_grammar_environment_opens_plain_not_crash(self) -> None:
        """The `apply_language` guard through the *real* widget: patch Textual's own gate so
        the watcher raises exactly the way `textual[syntax]` without this language's grammar
        wheel would, then open a file. The window must come up, the buffer must hold the text,
        the language must land back at `None`, and the status must say *plain text* (§6)."""
        with mock.patch("textual.widgets._text_area.TREE_SITTER", True), mock.patch(
            "textual.widgets._text_area.get_language", lambda name: None
        ):
            view = await self._open_ide()
            await self._wait_tree(view)
            await self._open_file(view, "demo.py")
        self.assertIsNone(view.area.language, "the un-loadable declaration was reset to plain")
        self.assertEqual(view.area.text, "print('hi')\n")
        self.assertFalse(view.dirty)
        self.assertIn("plain text", view.status_text(), "and the status line says so honestly")

    async def test_tab_indents_in_the_text_area_like_a_code_editor(self) -> None:
        """Inside the IDE's area Tab *indents* (Textual's `tab_behavior="indent"` consumes the
        key at the focused widget — `check_consume_key` measured on 8.2.8), so it neither moves
        focus nor cycles windows while the text owns the keyboard. The buffer dirties, because
        an indent is a real edit (§11 P6)."""
        view = await self._open_ide()
        self.assertIs(self.app.focused, view.area, "the window opens with the text focused")
        await self.pilot.press("tab")
        await self.pilot.pause()
        self.assertTrue(view.area.text.startswith("\t"), "Tab inserts indentation, not focus")
        self.assertIs(self.app.focused, view.area, "and the desktop's tab cycle yields to the area")
        self.assertEqual(len(list(self.workspace.window_manager.records)), 1)
        self.assertTrue(view.dirty, "a typed indent is an edit like any other")

    # -- save -----------------------------------------------------------------------

    async def test_save_writes_through_the_service_and_clears_dirty(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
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
        target = self.root / "made-in-ide.sh"
        view._prompt_save_name(str(target))  # the dialog's answer seam (the editor tests' pattern)
        landed = await wait_until(lambda: target.is_file(), self.pilot, timeout=10.0)
        self.assertTrue(landed, "the answered name is where the save went")
        self.assertEqual(view.path, target)
        self.assertEqual(view.area.language, "bash", "the name's suffix declared the language")

    # -- new --------------------------------------------------------------------------

    async def test_new_starts_a_clean_untitled_tab(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        view.action_new()
        started = await wait_until(lambda: len(view.buffers) == 2, self.pilot, timeout=10.0)
        self.assertTrue(started, "New adds a tab")
        await self.pilot.pause(0.3)
        self.assertEqual(view.area.text, "")
        self.assertIsNone(view.path)
        self.assertIsNone(view.area.language, "plain until a name or a suffix says otherwise")
        self.assertFalse(view.dirty, "starting a new buffer is not an unsaved edit (§6 honesty)")
        self.assertEqual(str(view.tabs.get_tab(view.tabs.active).label), "untitled")

    async def test_new_on_an_untouched_starter_does_not_stack(self) -> None:
        view = await self._open_ide()
        view.action_new()
        await self.pilot.pause(0.3)
        self.assertEqual(len(view.buffers), 1, "the empty untitled tab is already the new file")
        self.assertIn("fresh buffer", view.status_text())

    # -- find / goto ------------------------------------------------------------------

    async def test_finding_selects_the_match_without_dirtying(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        view._run_find("print", forward=True)
        await self.pilot.pause()
        row, column = view.area.selection.start
        self.assertEqual((row, column), (0, 0), "the match is highlighted")
        self.assertFalse(view.dirty, "a find never edits (§11 P18)")
        self.assertEqual(view.last_find, "1:1")

    async def test_goto_moves_the_cursor_and_reports_the_landing(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "notes.md")
        view._prompt_goto("1:3")
        await self.pilot.pause()
        self.assertEqual(view.area.cursor_location, (0, 2))
        self.assertIn("1:3", view.status_text())

    # -- run and check ------------------------------------------------------------------

    async def _settled_output(self, view: IdeView, timeout: float = 10.0):
        settled = await wait_until(
            lambda: view._output_launch is not None and not view._output_launch.alive,
            self.pilot, timeout=timeout,
        )
        self.assertTrue(settled, "the dock never reported a settled launch")
        return view._output_launch

    async def test_check_lands_in_the_dock_and_reports_the_exit(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "broken.py")
        await self.pilot.press("f9")
        launch = await self._settled_output(view)
        self.assertNotEqual(launch.exit_code, 0, "a syntax error answers non-zero")
        err, _ = launch.tail("err", 0)
        out, _ = launch.tail("out", 0)
        self.assertTrue(err or out, "and the compiler's own words reach the dock")
        self.assertTrue(view.has_class("show-output"))

    async def test_run_streams_the_programs_own_lines(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "run.sh")
        await self.pilot.press("f8")
        launch = await self._settled_output(view)
        lines, _ = launch.tail("out", 0)
        self.assertEqual(lines, ["hello"], "the script's stdout is the IDE's output pane")
        self.assertEqual(launch.exit_code, 0)

    async def test_run_over_dirty_bytes_asks_and_disk_copy_answers(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "run.sh")
        view.area.insert("echo unsaved\n", location=view.area.document.end)
        await wait_until(lambda: view.dirty, self.pilot)
        await self.pilot.press("f8")
        await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot)
        await self.pilot.press("r")  # run the disk copy — the buffer keeps its unsaved bytes
        launch = await self._settled_output(view)
        lines, _ = launch.tail("out", 0)
        self.assertEqual(lines, ["hello"], "the disk version ran")
        self.assertTrue(view.dirty, "and the buffer's unsaved edit is exactly where it was")
        self.assertEqual((self.root / "run.sh").read_text(encoding="utf-8"), "echo hello\n")

    async def test_a_plain_language_refuses_to_run_with_words(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "notes.md")  # markdown colours but this IDE runs neither
        self.assertEqual(view.area.language, "markdown")
        await self.pilot.press("f8")
        refused = await wait_until(
            lambda: any("Python and Bash" in note for note in view.notes), self.pilot, timeout=5.0)
        self.assertTrue(refused, "a refusal is a report, not silence (§6)")
        self.assertIsNone(view._output_launch)

    async def test_hiding_the_output_dock_releases_it(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "run.sh")
        await self.pilot.press("f8")
        await self._settled_output(view)
        await self.pilot.press("f10")
        gone = await wait_until(lambda: not view.has_class("show-output"), self.pilot, timeout=5.0)
        self.assertTrue(gone)
        self.assertIsNone(view._output_launch, "the dock was the process's owner, and it let go")

    # -- close (§1: every door runs through the window's own message) --------------------

    async def test_close_button_on_a_clean_window_closes_it(self) -> None:
        view = await self._open_ide()
        view.query_one("#ide-close", BarChip).press()
        gone = await wait_until(
            lambda: self.workspace.window_manager.record_for_app("ide") is None,
            self.pilot, timeout=10.0,
        )
        self.assertTrue(gone)

    async def test_ctrl_w_closes_the_window_asking_once_about_dirty_buffers(self):
        """C3 ruling R4 retarget (named): this was `test_ctrl_w_on_the_last_dirty_buffer_asks_
        and_cancel_changes_nothing`, pinning ctrl+w = *close-buffer* asking its own tab's
        question. R4 moves the chord to the WINDOW close; the same gesture now raises the
        window's all-dirty-buffers question (the dialog is still the existing `ChoiceScreen`,
        no new dialog per R3), and Cancel still changes nothing — the guard strengthens: the
        question text is now asserted to be the window's, not a tab's."""
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        view.area.insert("doomed bytes\n")
        await wait_until(lambda: view.dirty, self.pilot)
        buffers_before = len(view.buffers)
        await self.pilot.press("ctrl+w")
        asked = await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot)
        self.assertTrue(asked, "a dirty buffer may not be closed quietly (§11 P6)")
        self.assertIn("buffer has changes that are not saved", self.app.screen._question,
                      "R4: ctrl+w opens the WINDOW question, not the old per-tab one")
        await self.pilot.press("c")  # the dialog's Cancel letter
        await self.pilot.pause(0.2)
        self.assertIsInstance(self.app.screen, WorkspaceScreen)
        self.assertIsNotNone(self.workspace.window_manager.record_for_app("ide"),
                             "Cancel leaves the window exactly as it was")
        self.assertEqual(len(view.buffers), buffers_before, "and no tab closed either")

    async def test_ctrl_w_closes_the_window_and_the_chip_still_closes_a_buffer(self):
        """C3 ruling R4 retarget (named): this was `test_ctrl_w_closes_a_clean_buffer_and_keeps_
        the_window`, the direct pin of the old chord semantics. Now: `ctrl+w` closes the WINDOW
        even with two clean buffers standing (the old behaviour would have removed one tab);
        the buffer close keeps its doors — this test drives the shortcut-popup chip, and
        `tests/test_palette.py` drives the palette row. The surviving-buffer keyboard hand-back
        assertion travels to the chip half unchanged."""
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        await self._open_file(view, "run.sh")
        self.assertEqual(len(view.buffers), 2)
        await self.pilot.press("ctrl+w")  # R4: the window closes; no tab dies first
        gone = await wait_until(
            lambda: self.workspace.window_manager.record_for_app("ide") is None,
            self.pilot, timeout=10.0,
        )
        self.assertTrue(gone, "ctrl+w must close the window, not a buffer, from C3 on")
        # The chip door R4 kept: reopen, add a second buffer, close one via the popup entry.
        window = await self.workspace.context.open_app("ide")
        self.assertIsNotNone(window)
        await self.pilot.pause()
        view = window.record.content
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        await self._open_file(view, "run.sh")
        self.assertEqual(len(view.buffers), 2)
        index = next(i for i, (action, _n, _k) in enumerate(SHORTCUTS) if action == "close_buffer")
        view.action_show_shortcuts()
        await self.pilot.pause(0.2)
        view.query_one(f"#{shortcut_chip_id(index)}", BarChip).press()
        closed = await wait_until(
            lambda: len(view.buffers) == 1 and view.path is not None, self.pilot, timeout=10.0
        )
        self.assertTrue(closed, "the chord-less popup row must still close a buffer")
        self.assertEqual(view.path.name, "demo.py")
        self.assertIsNotNone(self.workspace.window_manager.record_for_app("ide"))
        self.assertIs(self.app.focused, view.area, "the surviving buffer takes the keyboard")

    async def test_window_close_over_two_dirty_buffers_saves_both_then_closes(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        await self._open_file(view, "run.sh")
        for buffer in view.buffers.values():
            buffer.area.insert("# one more\n", location=buffer.area.document.end)
        await wait_until(
            lambda: all(b.dirty for b in view.buffers.values()), self.pilot)
        view.query_one("#ide-close", BarChip).press()
        await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot)
        await self.pilot.press("s")  # Save first — the save-all worker resumes the close
        gone = await wait_until(
            lambda: self.workspace.window_manager.record_for_app("ide") is None,
            self.pilot, timeout=10.0,
        )
        self.assertTrue(gone, "the resumed close ran after the saves")
        self.assertEqual((self.root / "demo.py").read_text(encoding="utf-8"),
                         "print('hi')\n# one more\n", "both files hit disk before the window died")
        self.assertEqual((self.root / "run.sh").read_text(encoding="utf-8"),
                         "echo hello\n# one more\n")

    # -- the check panel: status lifecycle and dismissal ---------------------------------

    async def _verdict(self, view: IdeView, want: str, timeout: float = 10.0) -> bool:
        """Wait for the dock to read exactly `want` — the lifecycle, not a sleep."""
        return await wait_until(lambda: view.dock_status() == want, self.pilot, timeout=timeout)

    async def test_check_settles_to_failed_when_the_compiler_is_unhappy(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "broken.py")
        await self.pilot.press("f9")
        shown = await wait_until(lambda: view.has_class("show-output"), self.pilot)
        self.assertTrue(shown, "f9 raises the panel")
        settled = await self._verdict(view, "Failed")
        self.assertTrue(settled, f"a syntax error answers Failed, not {view.dock_status()!r}")
        self.assertNotEqual(view._note, "Running…",
                            "and the status line stops saying Running…")
        self.assertEqual(view._output_launch.exit_code, 1)

    async def test_check_settles_to_passed_on_a_good_file(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        await self.pilot.press("f9")
        settled = await self._verdict(view, "Passed")
        self.assertTrue(settled, f"a clean file answers Passed, not {view.dock_status()!r}")
        self.assertEqual(view._output_launch.exit_code, 0)

    async def test_a_run_streams_and_still_reports_its_own_exit(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "run.sh")
        await self.pilot.press("f8")
        settled = await self._verdict(view, "Passed")
        self.assertTrue(settled, "f8 answers through the same lifecycle")
        lines, _ = view._output_launch.tail("out", 0)
        self.assertEqual(lines, ["hello"])

    async def test_a_program_that_cannot_start_answers_error(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        launcher = view._desktop.launcher

        real_launch = launcher.launch  # the service's own door, called below, not recursed

        async def cannot_spawn(self, argv, *, title=""):
            # The real service with an argv it cannot exec: `launch` answers a FAILED record
            # rather than raising (§5/§6) — which is exactly the case the panel must name.
            return await real_launch(["definitely-not-a-program-xyz"], title=title)

        with mock.patch.object(type(launcher), "launch", cannot_spawn):
            await self.pilot.press("f9")
            settled = await self._verdict(view, "Error")
        self.assertTrue(settled, f"a spawn that fails answers Error, not {view.dock_status()!r}")
        self.assertTrue(view.has_class("show-output"), "and the panel is there to say so")

    async def test_hiding_the_dock_mid_run_leaves_no_stale_status(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        slow = self.root / "slow.py"
        slow.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
        await self._open_path(view, slow)
        await self.pilot.press("f8")
        running = await self._verdict(view, "Running…", timeout=5.0)
        self.assertTrue(running, "a live child reads Running… while it lives")
        self.assertTrue(view._output_launch.alive)
        await self.pilot.press("f10")
        gone = await wait_until(lambda: not view.has_class("show-output"), self.pilot, timeout=5)
        self.assertTrue(gone, "f10 still puts the dock away")
        self.assertEqual(view.dock_status(), "", "and no verdict is left hanging")
        stopped = await wait_until(lambda: view._output_launch is None, self.pilot, timeout=5)
        self.assertTrue(stopped, "the hidden dock released its child")
        await self.pilot.pause(0.5)
        self.assertFalse(view.has_class("show-output"),
                         "a late exit cannot bring the panel back")
        self.assertEqual(view.dock_status(), "")

    async def test_a_newer_run_owns_the_verdict(self) -> None:
        """An older child's answer may never land on a panel a newer run took over.

        The shape that proves it: start a run that stays alive, then start a check that
        finishes. The first child is stopped by the second (`_clear_output` owns it), and its
        `Stopped` answer arrives *after* the newer verdict — the generation token is what keeps
        it from painting over it.
        """
        view = await self._open_ide()
        await self._wait_tree(view)
        slow = self.root / "creep.py"
        slow.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
        await self._open_path(view, slow)
        await self.pilot.press("f8")
        running = await self._verdict(view, "Running…")
        self.assertTrue(running, "the long run reads Running…")
        first = view._output_launch
        await self._open_file(view, "demo.py")
        await self.pilot.press("f9")
        settled = await self._verdict(view, "Passed")
        self.assertTrue(settled, "the check that followed reports its own answer")
        self.assertNotEqual(first, view._output_launch, "and it is a different launch")
        await self.pilot.pause(1.0)  # the stopped child's reaper has long since landed by now
        self.assertEqual(view.dock_status(), "Passed",
                         "the older child's outcome never overwrote the newer one")

    async def test_the_close_button_reaches_the_space_it_occupied(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "broken.py")
        await self.pilot.press("f9")
        await self._settled_output(view)
        dock = view.output.region
        self.assertEqual(dock.height, 10, "the dock keeps its intended height")
        editor = view.query_one("#ide-buffer-1-area").region.height
        # The chip that closes it has to be inside the bar it belongs to: a `Static` defaults to
        # the full row and used to push this control out of the window altogether.
        bar = view.query_one("#ide-output-bar").region
        close = view.query_one("#ide-output-hide", BarChip).region
        self.assertLessEqual(close.right, bar.right, "the close chip is inside the dock's bar")
        self.assertLessEqual(close.right, view.region.right, "and inside the window")
        self.assertEqual(close.height, 1, "the close control is one row of text, not a frame")
        hit, _ = self.app.screen.get_widget_at(close.x + 1, close.y)
        self.assertIs(hit, view.query_one("#ide-output-hide", BarChip), "and it can be clicked")
        await self.pilot.click("#ide-output-hide")
        gone = await wait_until(lambda: not view.has_class("show-output"), self.pilot, timeout=5)
        self.assertTrue(gone, "clicking it closes the panel")
        await self.pilot.pause(0.3)
        self.assertEqual(view.output.region.height, 0, "the rows come back to the editor")
        self.assertGreater(view.query_one("#ide-buffer-1-area").region.height, editor)
        self.assertEqual(view.area.text, "def oops(:\n", "and the buffer was never touched")

    async def test_opening_and_closing_the_dock_repeatedly_drifts_nothing(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        await self.pilot.press("f9")
        await self._settled_output(view)
        await self._verdict(view, "Passed")
        first_body = view.body.region.height
        for _ in range(3):
            await self.pilot.press("f10")
            await wait_until(lambda: not view.has_class("show-output"), self.pilot, timeout=5)
            await self.pilot.press("f9")
            await wait_until(lambda: view.has_class("show-output"), self.pilot, timeout=5)
            await self._verdict(view, "Passed")
        self.assertEqual(view.body.region.height, first_body, "no layout drift")
        self.assertEqual(len(view.output.query(ProcessOutput)), 1, "and never a second child")
        self.assertEqual(view.output.region.height, 10, "one dock, its intended ten rows")

    async def test_the_dock_keeps_its_height_when_the_window_changes_size(self) -> None:
        """§7's anchor: the dock is a fixed row budget, never a share of the editor."""
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        await self.pilot.press("f9")
        await self._verdict(view, "Passed")
        record = self.workspace.window_manager.record_for_app("ide")
        wanted = view.output.region.height
        self.assertEqual(wanted, 10, "the dock's intended height, at the default size")
        editor = view.query_one("#ide-buffer-1-area").region.height
        for width, height in ((56, 18), (86, 26), (66, 22)):
            record.widget.styles.width = width
            record.widget.styles.height = height
            await self.pilot.pause(0.25)
            self.assertEqual(view.output.region.height, wanted,
                             f"the dock kept its rows at {width}×{height}")
            self.assertGreater(view.body.region.height, 0, "and the editor kept its share")
        record.widget.styles.width = 86
        record.widget.styles.height = 26
        await self.pilot.pause(0.25)
        self.assertGreater(view.query_one("#ide-buffer-1-area").region.height, editor,
                           "a bigger window gives the extra rows to the editor, not the dock")

    async def test_the_popup_reflows_and_stays_anchored_when_the_window_changes_size(self) -> None:
        view = await self._open_ide()
        record = self.workspace.window_manager.record_for_app("ide")
        view.action_show_shortcuts()
        await self.pilot.pause(0.25)
        grid = view.query_one("#ide-shortcut-grid", ShortcutGrid)
        seen = set()
        for width, height in ((86, 26), (58, 20), (100, 28)):
            record.widget.styles.width = width
            record.widget.styles.height = height
            await self.pilot.pause(0.25)
            box = view.shortcuts_popup.region
            self.assertTrue(view.shortcuts_open, "resizing never dismisses the panel")
            self.assertLessEqual(box.right, view.main.region.right, f"overflowed at {width}")
            self.assertLessEqual(box.bottom, view.main.region.bottom, f"clipped at {height}")
            self.assertGreater(box.width, 0)
            for chip in grid.query(BarChip):
                self.assertLessEqual(chip.region.right, box.right,
                                     f"{chip.id} past the panel at {width}")
                self.assertEqual(chip.region.height, 1,
                                 f"{chip.id} is not a chip anymore at {width}")
            seen.add(grid.layout.grid_size[0])
        self.assertGreater(len(seen), 1, "the columns actually re-flowed with the width")

    # -- the shortcut popup -----------------------------------------------------------

    async def test_the_shortcut_button_opens_the_panel_and_closes_it_again(self) -> None:
        view = await self._open_ide()
        self.assertFalse(view.shortcuts_open, "it starts closed")
        self.assertEqual(view.shortcuts.region.width, 0, "and takes no space at all")
        view.query_one("#ide-shortcuts-toggle", BarChip).press()
        opened = await wait_until(lambda: view.shortcuts_open, self.pilot)
        self.assertTrue(opened, "the chip opens the panel")
        self.assertTrue(view.shortcuts_toggle.has_class("on"), "and says so")
        self.assertGreater(view.shortcuts_popup.region.height, 0)
        self.assertLessEqual(view.shortcuts_popup.region.height, 9,
                             "the sheet is a few rows of chips, not a wall")
        view.query_one("#ide-shortcuts-toggle", BarChip).press()
        closed = await wait_until(lambda: not view.shortcuts_open, self.pilot)
        self.assertTrue(closed, "the same chip closes it")
        self.assertFalse(view.shortcuts_toggle.has_class("on"), "and the state follows")

    async def test_the_shortcuts_control_is_not_a_button_widget(self) -> None:
        """Stage 1's promise in one assertion: no `Button` survives in this window."""
        view = await self._open_ide()
        view.action_show_shortcuts()
        await self.pilot.pause(0.2)
        from textual.widgets import Button  # the dismissed class; this window no longer uses it

        self.assertEqual(list(view.query(Button)), [],
                         "toolbar, toggle, entries, dock close and the AI panel are all `BarChip`s")
        # IDE-AI-1 retarget (named, strength kept): the AI panel adds three chips of its own — the
        # split-button toggle half and the build Accept/Reject decisions — composed always (hidden by
        # `display`, still counted by `query`), so the total grows by exactly three. The claim is
        # unchanged and still bites: NO Textual `Button` exists in this window, and the chip count is
        # pinned to the real tables + the panel's three.
        self.assertEqual(len(list(view.query(BarChip))), len(BAR_CHIPS) + len(SHORTCUTS) + 2 + 3,
                         "six toolbar chips, fourteen entries, the toggle, the close chip, "
                         "and the AI panel's toggle/accept/reject")
        view.action_hide_shortcuts()
        await self.pilot.pause(0.2)

    async def test_the_popup_is_an_overlay_and_costs_the_editor_nothing(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        before = view.body.region.height
        view.action_show_shortcuts()
        await self.pilot.pause(0.2)
        self.assertEqual(view.body.region.height, before,
                         "the panel floats: no editor row is traded for it")
        self.assertEqual(view.shortcuts.region.x, view.main.region.x,
                         "anchored to the bottom of the IDE, expanding upwards")
        self.assertGreaterEqual(view.shortcuts_popup.region.bottom, view.main.region.bottom - 1)
        view.action_hide_shortcuts()
        await self.pilot.pause(0.2)
        self.assertEqual(view.body.region.height, before, "and closing changes nothing either")

    async def test_clicking_outside_the_panel_dismisses_it_without_touching_the_editor(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        cursor = view.area.cursor_location
        view.action_show_shortcuts()
        await self.pilot.pause(0.2)
        # A point over the editor, above the panel: the backdrop is what lives there.
        point = (view.body.region.x + 40, view.main.region.y)
        hit, _ = self.app.screen.get_widget_at(*point)
        self.assertIs(hit, view.shortcuts, "the sheet, not the text area, takes the click")
        await self.pilot.click(offset=point)
        gone = await wait_until(lambda: not view.shortcuts_open, self.pilot)
        self.assertTrue(gone, "an outside click puts the panel away")
        self.assertFalse(view.shortcuts_toggle.has_class("on"), "and the chip knows it did")
        await self.pilot.pause(0.2)
        self.assertEqual(view.area.cursor_location, cursor,
                         "nothing was typed, clicked or moved underneath")
        self.assertIs(self.app.focused, view.area, "and the keyboard is back where it was")

    async def test_clicking_inside_the_panel_does_not_dismiss_it(self) -> None:
        view = await self._open_ide()
        view.action_show_shortcuts()
        await self.pilot.pause(0.2)
        box = view.shortcuts_popup.region
        grid = view.query_one("#ide-shortcut-grid", ItemGrid)
        occupied = {c.region for c in grid.query(BarChip)}
        # A cell of the panel that is not a chip: its title rail.
        inside = next(
            (x, y) for y in range(box.y, box.bottom) for x in range(box.x + 2, box.right - 2)
            if not any(region.contains(x, y) for region in occupied)
        )
        await self.pilot.click(offset=inside)
        await self.pilot.pause(0.3)
        self.assertTrue(view.shortcuts_open, "a press inside the panel keeps it up")

    async def test_a_popup_entry_runs_the_action_behind_its_chord(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        view.action_show_shortcuts()
        await self.pilot.pause(0.2)
        index = next(i for i, (action, _n, _k) in enumerate(SHORTCUTS) if action == "toggle_wrap")
        label = view.query_one(f"#{shortcut_chip_id(index)}", BarChip)
        self.assertIn("f2", label.label, "the entry shows the chord it stands for")
        before = view.area.soft_wrap
        label.press()
        ran = await wait_until(lambda: view.area.soft_wrap != before, self.pilot)
        self.assertTrue(ran, "pressing it does what the key does")
        self.assertFalse(view.shortcuts_open, "and the panel steps out of the way")

    async def test_the_entries_are_the_same_actions_the_keys_already_run(self) -> None:
        for action, _name, _chord in SHORTCUTS:
            self.assertTrue(callable(getattr(IdeView, f"action_{action}", None)),
                            f"the popup advertises action_{action}, which must exist")
        for chip_id in BAR_ACTIONS:
            self.assertTrue(callable(getattr(IdeView, f"action_{BAR_ACTIONS[chip_id]}", None)),
                            f"the bar advertises {chip_id} -> {BAR_ACTIONS[chip_id]}")

    async def test_repeated_toggling_adds_no_widgets_and_no_handlers(self) -> None:
        view = await self._open_ide()
        await self.pilot.pause(0.2)
        first = len(view.query(BarChip))
        grid = view.query_one("#ide-shortcut-grid", ShortcutGrid)
        for _ in range(5):
            view.action_show_shortcuts()
            await self.pilot.pause(0.05)
            view.action_hide_shortcuts()
            await self.pilot.pause(0.05)
        self.assertEqual(len(view.query(BarChip)), first, "no widget is ever added twice")
        self.assertIs(view.query_one("#ide-shortcut-grid", ShortcutGrid), grid,
                      "the same grid object, throughout")
        self.assertEqual(len(view.shortcuts_popup.query(BarChip)), len(SHORTCUTS))

    async def test_the_popup_and_the_output_dock_are_independent(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "run.sh")
        await self.pilot.press("f8")
        await self._settled_output(view)
        self.assertTrue(view.has_class("show-output"))
        self.assertFalse(view.shortcuts_open, "a check does not raise the popup")
        view.action_show_shortcuts()
        await self.pilot.pause(0.2)
        self.assertTrue(view.has_class("show-output"), "and the popup does not hide the dock")
        view.action_hide_shortcuts()
        await self.pilot.pause(0.2)
        self.assertFalse(view.shortcuts_open)
        self.assertTrue(view.has_class("show-output"))
        await self.pilot.press("f10")
        await wait_until(lambda: not view.has_class("show-output"), self.pilot, timeout=5)
        self.assertFalse(view.shortcuts_open, "hiding the dock leaves the popup alone too")

    # -- toolbar ------------------------------------------------------------------------

    async def test_the_toolbar_buttons_run_the_same_actions_as_before(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        saves = len(view.saves)
        view.area.insert("# touched\n")
        await wait_until(lambda: view.dirty, self.pilot)
        view.query_one("#ide-save", BarChip).press()
        saved = await wait_until(lambda: len(view.saves) == saves + 1, self.pilot, timeout=5)
        self.assertTrue(saved, "the toolbar's Save writes through the same service door")
        self.assertIn("# touched", (self.root / "demo.py").read_text(encoding="utf-8"))
        view.query_one("#ide-new", BarChip).press()
        # The chip opens a *tab*, and opening a tab hands the keyboard to its text: wait for
        # that to settle before asking the next chip to move focus, or the two race.
        settled = await wait_until(
            lambda: len(view.buffers) == 2 and self.app.focused is view.area,
            self.pilot, timeout=5)
        self.assertTrue(settled, "New took the keyboard to the new buffer")
        # The new tab's own focus work has to finish before the next chip moves focus: the
        # two are both `call_next` handers, and the assertion below is about who wins.
        await self.pilot.pause(0.3)
        view.query_one("#ide-open", BarChip).press()
        focused = await wait_until(lambda: self.app.focused is view.file_tree, self.pilot,
                                   timeout=5)
        self.assertTrue(focused, "Open still hands the keyboard to the tree")
        self.assertTrue(focused, "Open still hands the keyboard to the tree")

    async def test_the_chords_the_popup_documents_still_work(self) -> None:
        view = await self._open_ide()
        await self._wait_tree(view)
        await self._open_file(view, "demo.py")
        before = view.area.soft_wrap
        await self.pilot.press("f2")
        await self.pilot.pause(0.1)
        self.assertNotEqual(view.area.soft_wrap, before, "f2 wraps, exactly as the entry claims")
        await self.pilot.press("f4")
        await self.pilot.pause(0.1)
        self.assertEqual(len(view.buffers), 1, "f4 cycles buffers without inventing one")

    async def test_close_after_discard_closes_the_window(self) -> None:
        view = await self._open_ide()
        view.area.insert("doomed bytes\n")
        await wait_until(lambda: view.dirty, self.pilot)
        view.query_one("#ide-close", BarChip).press()
        await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot)
        await self.pilot.press("d")
        gone = await wait_until(
            lambda: self.workspace.window_manager.record_for_app("ide") is None,
            self.pilot, timeout=10.0,
        )
        self.assertTrue(gone)


class IdeChipStylingTest(unittest.IsolatedAsyncioTestCase):
    """The chips' three painted states, on the full-colour tier the themes are written for.

    `screen.get_style_at` reads what the compositor actually paints at a cell, so the pin is the
    paint, not a stylesheet string: rest = `$surface`, hover = the theme's `$panel-lighten-1`
    lift (`$boost` is transparent in every tier here — §6's deliberate ANSI downgrade), active =
    the NHS `$primary` with bold (§14: colour never the only cue). `theme.color_system` is forced
    to `truecolor` because the desktop's own detection under `$TERM=xterm` answers `standard`,
    where the whole house paints surfaces transparent — true to the SSH target, useless to pin.
    """

    async def asyncSetUp(self) -> None:
        from tests.helpers import close_nhsd_handlers
        from nhsd.settings import Config, ThemeSettings

        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-ide-style-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self._old_env = dict(os.environ)
        os.environ.update(desktop_env(self.root))

        def _restore():
            os.environ.clear()
            os.environ.update(self._old_env)
        self.addCleanup(_restore)
        (self.root / "a.py").write_text("pass\n", encoding="utf-8")
        self.app = NhsdApp(config=Config(theme=ThemeSettings(color_system="truecolor")))
        self._session = self.app.run_test(size=(100, 30))
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    async def test_the_chips_paint_rest_hover_and_active(self) -> None:
        window = await self.workspace.context.open_app("ide")
        self.assertIsNotNone(window)
        await self.pilot.pause(0.4)
        view = self.workspace.window_manager.record_for_app("ide").content
        generated = self.app.current_theme.to_color_system().generate()

        def ground(widget) -> str:
            # The compositor paints with Rich colours; theme variables are Textual's. The one
            # spelling both agree on is the hex string, lower-cased for a fair compare. A
            # terminal-default background (the ANSI tier) has no hex, and says so.
            from rich.color import ColorType

            style = self.workspace.get_style_at(widget.region.x + 1, widget.region.y)
            bg = style.bgcolor
            if bg is None or bg.type is not ColorType.TRUECOLOR:
                return "default"
            return bg.name.lower()

        toggle = view.shortcuts_toggle
        save = view.query_one("#ide-save", BarChip)
        self.assertEqual(ground(save), generated["surface"].lower(),
                         "a chip at rest sits on the house `$surface` ground")
        await self.pilot.hover("#ide-save", offset=(2, 0))
        await self.pilot.pause(0.3)
        self.assertEqual(ground(save), generated["panel-lighten-1"].lower(),
                         "hover lifts the chip to the theme's panel-lighten step — brighter "
                         "than every ground the chips live on, which `$boost` (transparent) is not")
        await self.pilot.hover(None, offset=(0, 0))
        await self.pilot.pause(0.3)
        self.assertEqual(ground(save), generated["surface"].lower(),
                         "and the lift leaves when the pointer does")
        view.action_show_shortcuts()
        await self.pilot.pause(0.3)
        self.assertTrue(toggle.has_class("on"), "the `on` class is the sheet's state, painted")
        self.assertEqual(ground(toggle), generated["primary"].lower(),
                         "the open sheet answers in the NHS accent, like `WindowButton.active`")
        text = self.workspace.get_style_at(toggle.region.x + 1, toggle.region.y)
        self.assertTrue(text.bold, "and bold — the second cue for an 8-colour terminal (§14)")
        view.action_hide_shortcuts()
        await self.pilot.pause(0.3)
        self.assertEqual(ground(toggle), generated["surface"].lower(),
                         "closed, the toggle dims back to rest (outside-click too, below)")


class IdeLayoutFloorTest(unittest.IsolatedAsyncioTestCase):
    """The §7 floor: at 80×24 every part of the IDE is on screen and nothing overlaps.

    The chip pass re-measured the top of the window against the new design: the window's own
    title row, one empty row of separation, one row of clickable text chips, then the panes —
    and the shortcut strip where the long hint line used to be, holding a chip instead of a wall
    of text. Regions, not pixels, as everywhere in `test_wm.py`.
    """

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

    async def _open(self) -> IdeView:
        window = await self.workspace.context.open_app("ide")
        self.assertIsNotNone(window)
        for _ in range(10):
            await self.pilot.pause(0.05)
        return self.workspace.window_manager.record_for_app("ide").content

    async def test_bar_panes_and_chips_hold_at_the_floor(self) -> None:
        view = await self._open()
        record = self.workspace.window_manager.record_for_app("ide")
        win = record.widget.region
        self.assertLessEqual(win.x + win.width, 80, "the window sits inside the screen")
        title = record.widget.query_one(TitleRow).region
        self.assertEqual(view.gap.region.height, 1, "one row of separation, no more")
        self.assertEqual(view.gap.region.y, title.y + title.height,
                         "and it is the row directly under the window's own title bar")
        self.assertEqual(view.bar.region.y, view.gap.region.bottom,
                         "the toolbar starts where the separation ends — no stray blank row")
        self.assertEqual(view.bar.region.height, 1, "one row of chips, the whole toolbar")
        self.assertEqual(view.body.region.y, view.bar.region.bottom, "panes start below the bar")
        tree = view.file_tree.region
        tabs = view.query_one(TabbedContent).region
        # FILEBAR-1 retarget (named, strength kept, 2027-01-02): the tree is now 35% of the
        # content with `ide.tree_width` as its cap. Measured at this default 76×22 window
        # (content 74): 35% floors to 25. The pin stays an exact equality (never a range);
        # `tabs.width > 20` below is unchanged (at 25 the editor gains a cell).
        self.assertEqual(tree.width, 25)
        self.assertGreaterEqual(tabs.x, tree.right - 1, "the editor pane sits right of the tree")
        self.assertGreater(tabs.width, 20, "the editor pane keeps a usable width")
        self.assertGreater(tabs.height, 6, "the tab pane keeps visible lines")
        self.assertTrue(view.shortcuts_toggle.region.width > 0, "the shortcut strip is on screen")
        self.assertEqual(view.bottom.region.height, 1, "the strip is one row, not a framed button")
        self.assertFalse(list(view.query("#ide-hint")), "the permanent hint wall is gone")
        strip = self.workspace.query_one(Taskbar).region
        self.assertLessEqual(win.y + win.height, strip.y, "no overlap with the taskbar row")
        for b in view.bar.query(BarChip):
            self.assertGreaterEqual(b.region.x, win.x)
            self.assertLessEqual(b.region.right, win.right,
                                 f"{b.id} must stay inside the frame at the 80-column floor")
            self.assertGreater(b.region.width, 0, f"{b.id} clipped away at 80 columns")
            self.assertEqual(b.region.height, 1, f"{b.id} is a chip, not a frame")

    async def test_the_shortcut_strip_and_the_popup_hold_at_the_floor(self) -> None:
        view = await self._open()
        self.assertEqual(view.bottom.region.height, 1, "the strip is the toggle chip's own row")
        self.assertLessEqual(view.bottom.region.bottom, view.region.bottom,
                             "the shortcut strip is on screen at the floor")
        view.action_show_shortcuts()
        await self.pilot.pause(0.2)
        record = self.workspace.window_manager.record_for_app("ide")
        box = view.shortcuts_popup.region
        self.assertGreater(box.width, 0, "the panel is on screen")
        self.assertLessEqual(box.x, record.widget.region.right - 1,
                             "the panel stays inside the window")
        self.assertLessEqual(box.bottom, view.main.region.bottom,
                             "it is anchored to the bottom of the IDE and never past it")
        grid = view.query_one("#ide-shortcut-grid", ItemGrid)
        entries = list(grid.query(BarChip))
        self.assertEqual(len(entries), len(SHORTCUTS), "every shortcut is a chip")
        for chip in entries:
            self.assertGreater(chip.region.width, 0, f"{chip.id} clipped away")
            self.assertLessEqual(chip.region.right, box.right, f"{chip.id} past the panel")
            self.assertEqual(chip.region.height, 1,
                             f"{chip.id} is one row of text, action and chord together")
        self.assertLessEqual(grid.layout.grid_size[1], 5,
                             "the sheet stays a few rows of chips even at the floor (three at "
                             "the intended width, five at 80 columns, and it scrolls past that)")

    async def test_the_toolbar_wraps_instead_of_clipping_when_narrow(self) -> None:
        view = await self._open()
        record = self.workspace.window_manager.record_for_app("ide")
        grid = view.query_one("#ide-bar", ItemGrid)
        self.assertEqual(grid.layout.grid_size[1], 1, "the chips hold one row at the floor")
        record.widget.styles.width = 40  # dragged narrow: the row must wrap, not clip
        await self.pilot.pause(0.2)
        self.assertGreater(grid.layout.grid_size[1], 1, "the toolbar wrapped onto a further row")
        self.assertLess(view.body.region.y, view.bar.region.bottom + grid.layout.grid_size[1],
                        "and the panes moved down with it")
        for b in view.bar.query(BarChip):
            self.assertLessEqual(b.region.right, view.region.right,
                                 f"{b.id} left the frame instead of wrapping")
            self.assertGreaterEqual(b.region.width, cell_len(b.label),
                                    f"{b.id} clipped its own label")
            self.assertEqual(b.region.height, 1,
                             f"{b.id} grew past one row at {record.widget.region.width} columns")

    async def test_no_popup_entry_clips_a_word_at_any_width(self) -> None:
        """The column floor is the whole story: every entry shows its action and chord whole.

        A `BarChip` is one line of `padding: 0 1` text, so its box is `widest + 2` cells and its
        height is always exactly one row. `ItemGrid` takes `min_column_width` as the floor of
        every cell it hands out, so no cell — and no chip inside one — can come out narrower
        than the widest entry: the failure this pins is a chord clipped to `ctrl+hom` at some
        resize. Both are asserted at four widths the §7 window spans.
        """
        view = await self._open()
        record = self.workspace.window_manager.record_for_app("ide")
        view.action_show_shortcuts()
        await self.pilot.pause(0.2)
        grid = view.query_one("#ide-shortcut-grid", ShortcutGrid)
        for width in (76, 60, 100, 44):
            record.widget.styles.width = width
            await self.pilot.pause(0.25)
            for index, chip in enumerate(grid.query(BarChip)):
                _action, name, chord = SHORTCUTS[index]
                self.assertEqual(chip.region.height, 1,
                                 f"{chip.id} wrapped its chord at {width} columns")
                self.assertGreaterEqual(chip.region.width, cell_len(name) + 1 + cell_len(chord),
                                        f"{chip.id} clipped its own words at {width} columns")


class IdeFaceConfigTest(unittest.IsolatedAsyncioTestCase):
    """The Control Panel's IDE category, *consumed*: each knob changes the next window.

    `test_settings_app.py` proves the four keys persist through the schema; this class proves
    the window obeys them — no tree when it is configured off (the Open chip becomes a path
    prompt, the same dialog the editor's Open door uses), the configured face in every buffer,
    and plain text when highlighting is off. Defaults (what `IdeDesktopTest` runs under) stay
    byte-for-byte the pre-panel window.
    """

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        from tests.helpers import close_nhsd_handlers

        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-ide-face-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self._old_env = dict(os.environ)
        os.environ.update(desktop_env(self.root))
        # `clear` alone would empty the map; restore afterwards (the IdeDesktopTest pattern):
        def _restore():
            os.environ.clear()
            os.environ.update(self._old_env)

        self.addCleanup(_restore)
        (self.root / "demo.py").write_text("print('hi')\n", encoding="utf-8")
        from nhsd.settings import Config, IdeSettings

        self.app = NhsdApp(config=Config(ide=IdeSettings(
            show_file_tree=False, show_line_numbers=False, soft_wrap=False,
            syntax_highlighting=False,
        )))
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

    async def test_the_tree_is_absent_when_configured_off(self) -> None:
        view = await self._open_ide()
        self.assertIsNone(view.file_tree)
        self.assertIsNone(view.query_one_optional(DirectoryTree))
        # and the editor column still owns the body: tabs mount, buffers open
        self.assertIsNotNone(view.tabs)

    async def test_open_falls_back_to_a_path_prompt_without_the_tree(self) -> None:
        from textual.keys import _character_to_key

        view = await self._open_ide()
        view.action_open()
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, PromptScreen)
        for char in str(self.root / "demo.py"):
            await self.pilot.press(_character_to_key(char))
        await self.pilot.press("enter")
        landed = await wait_until(
            lambda: view.path is not None and view.path.name == "demo.py", self.pilot, timeout=10
        )
        self.assertTrue(landed, "a typed path never reached a buffer")

    async def test_buffers_take_the_configured_face(self) -> None:
        view = await self._open_ide()
        area = view.area
        self.assertIsNotNone(area)
        self.assertFalse(area.show_line_numbers)
        self.assertFalse(area.soft_wrap)

    async def test_highlighting_off_declares_plain_text(self) -> None:
        view = await self._open_ide()
        view.request_path(str(self.root / "demo.py"))
        landed = await wait_until(lambda: view.path is not None, self.pilot, timeout=10)
        self.assertTrue(landed, "the configured window must still open files")
        self.assertIsNone(view.active.language, "syntax_highlighting off means declaring plain")


class IdeTreeWidthTest(unittest.IsolatedAsyncioTestCase):
    """FILEBAR-1: the IDE tree is proportional, capped by `ide.tree_width`, and the `[`/`]`
    nudges clamp and persist through the one save door."""

    size = (240, 30)

    async def asyncSetUp(self) -> None:
        from tests.helpers import close_nhsd_handlers

        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-ide-tree-width-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self._old_env = dict(os.environ)
        os.environ.update(desktop_env(self.root))

        def _restore():
            os.environ.clear()
            os.environ.update(self._old_env)

        self.addCleanup(_restore)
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

    async def _open_ide(self):
        await self.workspace.context.open_app("ide")
        await self.pilot.pause()
        record = self.workspace.window_manager.record_for_app("ide")
        self.assertIsInstance(record.content, IdeView)
        return record.content, record

    def _stored(self) -> dict:
        import json

        path = self.workspace.config_service.path
        if not path.is_file():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    async def test_narrow_default_keeps_the_editor_usable_and_wide_window_lands_on_the_cap(self) -> None:
        view, record = await self._open_ide()
        tree = view.file_tree.region
        tabs = view.query_one(TabbedContent).region
        self.assertGreaterEqual(tree.width, 18, "the tree fell through its CSS min-width")
        self.assertLessEqual(tree.width, 36, "the default tree exceeded the configured cap")
        self.assertGreater(tabs.width, 20, "the editor pane keeps a usable width at the default")

        record.widget.styles.width = 200
        record.widget.styles.height = 26
        await wait_until(lambda: view.file_tree.region.width == 36, self.pilot)
        self.assertEqual(view.file_tree.region.width, 36,
                         "a 200-col window must land on the configured cap")
        self.assertGreater(view.edit.region.width, 14,
                           "the editor pane must still clear its 14-cell floor at the cap")

    async def test_bracket_nudges_move_two_cells_clamp_and_persist(self) -> None:
        view, record = await self._open_ide()
        record.widget.styles.width = 200
        record.widget.styles.height = 26
        await wait_until(lambda: view.file_tree.region.width == 36, self.pilot)
        # With the editor focused, brackets are text; focus the tree for the nudge keys —
        # the view's non-priority bindings bubble there.
        view.file_tree.focus()
        await self.pilot.pause(0.1)

        await self.pilot.press("]")
        await wait_until(lambda: view.file_tree.region.width == 38, self.pilot)
        self.assertEqual(view.file_tree.region.width, 38,
                         "`]` must widen the tree by exactly two cells")
        self.assertEqual(self._stored().get("ide", {}).get("tree_width"), 38)
        await self.pilot.press("[")
        await wait_until(lambda: view.file_tree.region.width == 36, self.pilot)
        self.assertEqual(view.file_tree.region.width, 36,
                         "`[` must narrow the tree by exactly two cells")

        for _ in range(15):
            await self.pilot.press("]")
        await wait_until(
            lambda: self._stored().get("ide", {}).get("tree_width") == 64, self.pilot
        )
        self.assertEqual(view.file_tree.region.width, 64,
                         "fifteen `]` presses must clamp at 64, not 78")
        for _ in range(30):
            await self.pilot.press("[")
        await wait_until(
            lambda: self._stored().get("ide", {}).get("tree_width") == 18, self.pilot
        )
        self.assertEqual(view.file_tree.region.width, 18, "`[` must clamp at the 18-cell floor")
        await self.pilot.press("[")
        self.assertEqual(view.file_tree.region.width, 18, "the floor cannot be crossed")

    async def test_refusal_without_a_config_service_moves_width_reports_and_touches_no_file(self) -> None:
        view, record = await self._open_ide()
        record.widget.styles.width = 200
        record.widget.styles.height = 26
        await wait_until(lambda: view.file_tree.region.width == 36, self.pilot)
        view.file_tree.focus()
        await self.pilot.pause(0.1)

        class _NoServiceDesktop:
            def __init__(self, config) -> None:
                self.config = config
                self.config_service = None
                self.reports: list[str] = []

            def post_exit(self, message, *, title="", severity=None, source="", **kwargs) -> None:
                self.reports.append(str(message))

        fake = _NoServiceDesktop(self.workspace.config)
        view._desktop = fake
        path = self.workspace.config_service.path
        await self.pilot.press("]")
        await wait_until(lambda: view.file_tree.region.width == 38, self.pilot)
        self.assertEqual(view.file_tree.region.width, 38, "the live width still moves")
        self.assertIn("not saved", fake.reports[-1])
        self.assertIn("no config service", fake.reports[-1])
        self.assertFalse(path.exists(), "a refusal must touch no file")
        self.assertEqual(self.workspace.config.ide.tree_width, 36,
                         "no live config write without a save door")

    async def test_failed_save_reports_and_keeps_the_live_width(self) -> None:
        view, record = await self._open_ide()
        record.widget.styles.width = 200
        record.widget.styles.height = 26
        await wait_until(lambda: view.file_tree.region.width == 36, self.pilot)
        view.file_tree.focus()
        await self.pilot.pause(0.1)
        with mock.patch.object(self.workspace.config_service, "save", return_value=False):
            await self.pilot.press("]")
            await wait_until(lambda: view.file_tree.region.width == 38, self.pilot)
        self.assertEqual(view.file_tree.region.width, 38)
        self.assertTrue(any("not written" in note for note in view.notes), view.notes)


if __name__ == "__main__":
    unittest.main()
