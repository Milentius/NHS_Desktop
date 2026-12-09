"""C3 — the palette as the context-aware action surface (§14 as amended by rulings R1–R7).

Five families, one per hard edge of the chunk:

* `TooSmallFloorTest` — the H guard the ruling names first: below the 80×24 floor the palette
  is DEAD (`use_command_palette` is off — §4), so the new screen-level providers are unreachable
  there BY DESIGN, and only become reachable again with the desktop. (Pinned for the new
  providers specifically: the old floor test proved `ctrl+p` inert generally; this proves the
  shell/context rows never reach a user under `TooSmallScreen` either, and return with the
  floor.)
* `ShellProviderTest` — the live integration of ruling A: every registry row (rails excluded,
  R8) plus the ruled supplements is a `⌗` row in the open palette, on the real screen, and a
  row RUNS on the screen it was listed from — never on focus.
* `ContextProviderTest` — ruling B's hook contract: the bare desktop and a hook-less window
  yield zero context rows (an H guard); the Editor and the IDE yield their real rows with the
  `App ▸ action` taxonomy, and the rows follow the WM's active pointer, not the last discovery.
* `ClosedWindowRefusalTest` — ruling R2's named guard (an H guard): discover an app action,
  close that window, run the captured entry → one bounded notification, no exception, and
  nothing acted on any other window (a fresh editor keeps its own selection and clipboard);
  the same row discovered afresh still works.
* `ExecutorParityTest` — the §C proof on both doors: `copy` over an empty selection is a clean
  no-op through the menu row AND through the palette, and the same pair fires the clipboard
  seam identically with a live selection.

The clipboard seam is observed at `app._driver.write` — the exact channel §11 P9 defines, the
`test_clipboard.py` capture — so "the copy ran" is a wire fact here, not a spy on a Python
call.
"""

from __future__ import annotations

import asyncio
import base64
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.command import CommandPalette
from textual.geometry import Size
from textual.selection import Selection
from textual.events import Resize
from textual.widgets import OptionList

from nhsd.app import NhsdApp
from nhsd.shell import palette
from nhsd.shell.toosmall import TooSmallScreen
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.dialog import ChoiceScreen
from tests.helpers import close_nhsd_handlers, wait_until


def env_for(root: Path) -> dict[str, str]:
    return {
        "HOME": str(root),
        "XDG_CONFIG_HOME": str(root / ".config"),
        "XDG_STATE_HOME": str(root / ".local/state"),
        "XDG_CACHE_HOME": str(root / ".cache"),
    }


class DesktopPaletteCase(unittest.IsolatedAsyncioTestCase):
    """Shared boot: real desktop, throwaway HOME, the driver-write clipboard seam captured."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-c3-palette-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        patcher = mock.patch.dict(os.environ, env_for(self.root), clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace: WorkspaceScreen = self.app.screen
        self.manager = self.workspace.window_manager
        self.writes: list[str] = []
        driver = self.app._driver
        original_write = driver.write
        self.addCleanup(lambda: setattr(driver, "write", original_write))
        driver.write = lambda data: self.writes.append(data)
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app is best effort
            pass

    # -- helpers ---------------------------------------------------------------------------

    def copied(self) -> list[str]:
        """Every OSC 52 payload that reached the driver so far, decoded (`test_clipboard.py`'s)."""
        out = []
        for data in self.writes:
            start = data.find("\x1b]52;c;")
            if start >= 0:
                end = data.index("\x1b\\", start)
                b64 = data[start + len("\x1b]52;c;") : end]
                out.append(base64.b64decode(b64).decode("utf-8", "surrogateescape"))
        return out

    async def _open(self, app_id: str):
        window = await self.workspace.context.open_app(app_id)
        self.assertIsNotNone(window, f"{app_id} did not open")
        await self.pilot.pause()
        record = self.manager.record_for_app(app_id)
        self.assertIsNotNone(record)
        return record

    async def _palette_options(self) -> list[str]:
        await self.pilot.press("ctrl+p")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, CommandPalette, "ctrl+p did not open the palette")
        listing = self.app.screen.query_one(OptionList)
        self.assertTrue(
            await wait_until(lambda: listing.option_count > 0, self.pilot, timeout=8.0),
            "the palette opened with no options at all",
        )
        return [
            str(listing.get_option_at_index(i).prompt) for i in range(listing.option_count)
        ]

    async def _hits(self, provider) -> list:
        hits = []
        async for hit in provider.discover():
            hits.append(hit)
        return hits

    def _copy_row(self, provider_hits, title: str):
        return [
            hit for hit in provider_hits
            if hit.text == f"{title}{palette.CONTEXT_DIVIDER}Copy"
        ][0]


class TooSmallFloorTest(unittest.IsolatedAsyncioTestCase):
    """H guard #1: the new providers are dead below the floor, reachable with the desktop."""

    async def test_shell_and_context_rows_never_reach_a_too_small_desktop(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        tmp = tempfile.mkdtemp(prefix="nhsd-c3-floor-")
        self.addCleanup(shutil.rmtree, tmp, True)
        with mock.patch.dict(os.environ, env_for(Path(tmp)), clear=False):
            app = NhsdApp()
            async with app.run_test(size=(79, 23)) as pilot:
                await pilot.pause()
                self.assertIsInstance(app.screen, TooSmallScreen)
                self.assertFalse(app.use_command_palette, "§4: nothing can open below the floor")
                await pilot.press("ctrl+p")
                await pilot.pause()
                self.assertIsInstance(app.screen, TooSmallScreen)
                self.assertEqual(len(app.screen_stack), 2, "a palette opened below the floor")
                # The providers exist only on the workspace screen — never app-level (R8) — so
                # under TooSmallScreen no code path can even ask them for rows.
                self.assertNotIn(palette.ShellActionProvider, NhsdApp.COMMANDS)
                self.assertNotIn(palette.ContextActionProvider, NhsdApp.COMMANDS)
                self.assertIn(palette.ShellActionProvider, WorkspaceScreen.COMMANDS)
                self.assertIn(palette.ContextActionProvider, WorkspaceScreen.COMMANDS)
                # Growing back past the floor returns the whole surface: the shell rows are
                # reachable again through the real key, the real palette, the real screen.
                app.post_message(Resize.from_dimensions(Size(100, 30), None))
                await pilot.pause()
                self.assertIsInstance(app.screen, WorkspaceScreen)
                self.assertTrue(app.use_command_palette)
                await pilot.press("ctrl+p")
                await pilot.pause()
                self.assertIsInstance(app.screen, CommandPalette)
                listing = app.screen.query_one(OptionList)
                self.assertTrue(await wait_until(lambda: listing.option_count > 0, pilot))
                text = "\n".join(
                    str(listing.get_option_at_index(i).prompt)
                    for i in range(listing.option_count)
                )
                self.assertIn(f"{palette.SHELL_PREFIX}Close window", text,
                              "floor recovery lost the shell block")
                await pilot.press("escape")
                await pilot.pause()


class ShellProviderTest(DesktopPaletteCase):
    """Ruling A on the live screen: the registry block, the rails exclusion, the supplements."""

    async def test_the_open_palette_carries_the_whole_shell_block(self) -> None:
        options = "\n".join(await self._palette_options())
        await self.pilot.press("escape")
        await self.pilot.pause()
        for entry in palette.shell_entries(self.manager.workspace_count):
            self.assertIn(entry.name, options, f"{entry.action} lost its live palette row")
        # Rails excluded by name (R8): no `⌗ Terminal window` row, while the launcher lists the
        # app itself — exactly one door per application, taxonomy intact.
        self.assertNotIn(f"{palette.SHELL_PREFIX}Terminal window", options,
                         "a rail double-listed against the launcher")
        self.assertIn("Terminal", options, "the AppCommandProvider half is still there (R8)")

    async def test_a_shell_row_runs_on_the_workspace_not_on_focus(self) -> None:
        """The `⌗ Next window` row is the global cycling route (R5): two windows, invoke the
        captured hit, and the WM active pointer moves — the same action `tab` runs, through the
        one executor, with no chord involved and no focus consulted."""
        first = await self._open("about")
        second = await self._open("system")
        self.assertIs(self.manager.active, second)
        provider = palette.ShellActionProvider(self.workspace, None)
        hits = await self._hits(provider)
        cycle = [hit for hit in hits if hit.text == f"{palette.SHELL_PREFIX}Next window"]
        self.assertEqual(len(cycle), 1)
        await cycle[0].command()  # the palette callback, exactly as Textual runs it
        await self.pilot.pause()
        self.assertIs(self.manager.active, first, "the palette row did not cycle windows")

    async def test_workspace_rows_track_the_live_count(self) -> None:
        """Ruling A's per-workspace rows, on the real WM: default count, numbered, no ghosts."""
        provider = palette.ShellActionProvider(self.workspace, None)
        texts = [hit.text for hit in await self._hits(provider)]
        count = self.manager.workspace_count
        for index in range(count):
            self.assertIn(f"{palette.SHELL_PREFIX}Workspace {index + 1}", texts)
        self.assertNotIn(f"{palette.SHELL_PREFIX}Workspace {count + 1}", texts,
                         "the listing invented a workspace the desktop does not have")

    async def test_quit_row_is_the_existing_path(self) -> None:
        """R3: the Quit row runs `NhsdApp.action_quit_desktop` — §7's one shutdown path, whose
        dirty veto IS the existing dialog (no new dialog). The test replaces the exit itself:
        the door, not the fall."""
        provider = palette.ShellActionProvider(self.workspace, None)
        hits = await self._hits(provider)
        quit_rows = [hit for hit in hits if hit.text == f"{palette.SHELL_PREFIX}Quit nhsd"]
        self.assertEqual(len(quit_rows), 1)
        self.assertEqual(
            [entry.namespace for entry in palette.shell_entries(1) if entry.action == "quit_desktop"],
            ["app"],
        )
        with mock.patch.object(NhsdApp, "action_quit_desktop") as exit_door:
            await quit_rows[0].command()
            exit_door.assert_called_once()
        self.assertTrue(self.app.is_running, "the palette Quit row must not bypass the path")


class ContextProviderTest(DesktopPaletteCase):
    """Ruling B: the focused window's hook rows, and zero rows where no hook answers."""

    async def test_bare_desktop_yields_no_context_rows(self) -> None:
        """H guard #3: no focused app window, no app-specific hits — the provider block is
        empty while the launcher and shell blocks are not (nothing `▸` reaches the palette)."""
        hits = await self._hits(palette.ContextActionProvider(self.workspace, None))
        self.assertEqual(hits, [], "the bare desktop produced app-specific rows")
        joined = "\n".join(await self._palette_options())
        self.assertNotIn(palette.CONTEXT_DIVIDER, joined,  # " ▸ ": the Terminal app glyph "▸_" must not trip it
                         "a context row reached the bare desktop")

    async def test_a_window_without_the_hook_contributes_nothing(self) -> None:
        """The duck-hook contract: `About` answers no `palette_actions()`; its window alone
        still yields zero context rows (no accidental fallback list anywhere)."""
        record = await self._open("about")
        self.assertFalse(hasattr(record.content, "palette_actions"))
        hits = await self._hits(palette.ContextActionProvider(self.workspace, None))
        self.assertEqual(hits, [])

    async def test_editor_and_ide_rows_and_taxonomy(self) -> None:
        record = await self._open("editor")
        hits = await self._hits(palette.ContextActionProvider(self.workspace, None))
        texts = [hit.text for hit in hits]
        prefix = f"{record.title}{palette.CONTEXT_DIVIDER}"
        self.assertTrue(texts, "the editor hook never reached the provider")
        for text in texts:
            self.assertTrue(text.startswith(prefix), f"{text} lost the `App ▸ action` taxonomy")
        self.assertIn(f"{prefix}Copy", texts)
        self.assertIn(f"{prefix}Undo", texts)
        self.assertIn(f"{prefix}Cut", texts, "R2's example names cut/copy/undo/redo for Editor")
        # R4/R7's exclusion: the window close is the shell's row, never an app context row.
        self.assertNotIn(f"{prefix}Close window", texts, "the shell owns the window close row")
        self.workspace.close_window(record)
        await self.pilot.pause()
        ide = await self._open("ide")
        hits = await self._hits(palette.ContextActionProvider(self.workspace, None))
        texts = [hit.text for hit in hits]
        prefix = f"{ide.title}{palette.CONTEXT_DIVIDER}"
        self.assertIn(f"{prefix}Close buffer", texts, "R4: the buffer close lost its palette door")
        self.assertIn(f"{prefix}Run", texts, "R3's example: IDE run/check rows")
        self.assertIn(f"{prefix}Check", texts)
        self.assertNotIn(f"{prefix}Cut", texts, "the IDE owns no guarded cut door (hook note)")

    async def test_the_rows_follow_the_active_window_not_the_last_discovery(self) -> None:
        editor = await self._open("editor")
        await self._open("about")  # About has no hook: a fresh discovery yields zero rows
        provider = palette.ContextActionProvider(self.workspace, None)
        self.assertEqual(await self._hits(provider), [], "a hook-less window kept stale rows")
        self.manager.focus(editor)
        await self.pilot.pause()
        hits = await self._hits(provider)
        self.assertTrue(
            any(hit.text == f"{editor.title}{palette.CONTEXT_DIVIDER}Copy" for hit in hits),
            "refocusing the editor lost its context rows",
        )

    async def test_a_context_row_copies_through_the_executor(self) -> None:
        """§C parity, palette side: the live `Editor ▸ Copy` row fires the same seam the chord
        does — the headless twin of the C3 pty probe."""
        record = await self._open("editor")
        view = record.content
        view.area.insert("copy me\n")
        view.area.selection = Selection((0, 0), (0, 7))
        await self.pilot.pause()
        hits = await self._hits(palette.ContextActionProvider(self.workspace, None))
        await self._copy_row(hits, record.title).command()
        await self.pilot.pause()
        self.assertEqual(self.copied(), ["copy me"], "the palette row never reached the seam")


class ClosedWindowRefusalTest(DesktopPaletteCase):
    """H guard #2 (ruling R2): a captured entry whose window closed REFUSES — by name, once,
    acting on nothing."""

    async def test_closed_window_refuses_with_no_action_on_any_other_window(self) -> None:
        record = await self._open("editor")
        view = record.content
        view.area.insert("doomed selection\n")
        await wait_until(lambda: view.dirty, self.pilot)
        hits = await self._hits(palette.ContextActionProvider(self.workspace, None))
        copy_row = self._copy_row(hits, record.title)
        # Close the window the row was discovered on (answer the dirty gate: discard).
        self.workspace.close_window(record)
        self.assertTrue(
            await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot,
                             timeout=8.0),
            "the dirty gate did not open",
        )
        await self.pilot.press("d")
        self.assertTrue(
            await wait_until(lambda: self.manager.record(record.id) is None, self.pilot,
                             timeout=8.0),
            "the fixture window never closed",
        )
        # A DIFFERENT editor window opens and holds its own live selection: if the executor ever
        # acted on "whatever is focused now", this copy would fire on IT. It must not.
        fresh = await self._open("editor")
        other = fresh.content
        other.area.insert("untouched\n")
        other.area.selection = Selection((0, 0), (0, 9))
        await self.pilot.pause()
        self.writes.clear()
        notes_before = len(self.workspace.notify_service.history)
        await copy_row.command()  # the captured (stale) entry — the R2 case
        await self.pilot.pause()
        self.assertTrue(self.app.is_running, "the stale entry crashed the desktop")
        self.assertEqual(self.copied(), [], "the stale entry acted through the live window (R2!)")
        self.assertEqual(
            len(self.workspace.notify_service.history), notes_before + 1,
            "the refusal is exactly one notification (bounded, §6)",
        )
        bodies = [str(note) for note in self.workspace.notify_service.recent(3)]
        self.assertTrue(
            any("closed before the command ran" in body for body in bodies),
            f"the refusal did not name the closed window: {bodies}",
        )
        # And the SAME action discovered afresh still works — the refusal was identity, not ruin.
        hits = await self._hits(palette.ContextActionProvider(self.workspace, None))
        await self._copy_row(hits, fresh.title).command()
        await self.pilot.pause()
        self.assertEqual(self.copied(), ["untouched"], "the live row lost its door with the stale one")


class ExecutorParityTest(DesktopPaletteCase):
    """§C's named proof: menu and palette run the SAME framework semantics (`SkipAction`),
    and neither branch consults focus at call time."""

    async def test_menu_copy_on_an_empty_selection_is_a_clean_noop(self) -> None:
        """The pre-C3 defect, pinned fixed: `_run_menu_item` used a hand-rolled getattr, so the
        TextArea's `SkipAction` on an empty selection escaped the handler as a raised exception.
        Through the executor it is the framework's clean no-op — no write, no notification,
        app alive, window untouched."""
        record = await self._open("editor")
        view = record.content
        self.assertEqual(view.area.selected_text, "", "the fixture must start unselected")
        # Fire the row exactly as a click does — the production activation path, no direct call.
        result = view._run_menu_item(("copy", "Copy", "ctrl+c", "area"))
        if asyncio.iscoroutine(result):
            await result
        await self.pilot.pause()
        self.assertEqual(self.copied(), [], "an empty copy must not touch the clipboard")
        self.assertTrue(self.app.is_running)
        self.assertIs(self.manager.active, record, "the window is exactly where it was")
        self.assertEqual(
            len(self.workspace.notify_service.history), 0,
            "a no-op copy stays silent (test_clipboard.py's EMPTY rule, now for menus too)",
        )

    async def test_palette_copy_on_an_empty_selection_is_the_same_noop(self) -> None:
        record = await self._open("editor")
        self.assertEqual(record.content.area.selected_text, "")
        hits = await self._hits(palette.ContextActionProvider(self.workspace, None))
        await self._copy_row(hits, record.title).command()
        await self.pilot.pause()
        self.assertEqual(self.copied(), [], "the palette half diverged from the menu half (§C)")
        self.assertTrue(self.app.is_running)

    async def test_menu_and_palette_copy_identical_bytes_on_a_live_selection(self) -> None:
        record = await self._open("editor")
        view = record.content
        view.area.insert("parity text\n")
        view.area.selection = Selection((0, 0), (0, 11))
        self.assertEqual(view.area.selected_text, "parity text")
        result = view._run_menu_item(("copy", "Copy", "ctrl+c", "area"))
        if asyncio.iscoroutine(result):
            await result
        await self.pilot.pause()
        first = self.copied()
        hits = await self._hits(palette.ContextActionProvider(self.workspace, None))
        await self._copy_row(hits, record.title).command()
        await self.pilot.pause()
        self.assertEqual(first, ["parity text"], "the menu door never fired the seam")
        self.assertEqual(
            self.copied(), ["parity text", "parity text"],
            "menu and palette are not the same action any more (§C)",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
