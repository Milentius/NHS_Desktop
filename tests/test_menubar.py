"""The editor MENU BAR (2026-12-06): the strip, the sheets, the door key, the collapse.

The acceptance list, by class:

* `MenuBarGeometryTest` — the layout pass, MEASURED: the strip paints exactly one row, the
  region floor arithmetic re-derives to `REGION_INLINE_MIN_ROWS + 2 + MENUBAR_ROWS` = 72×15
  with `CHROME_ROWS`/`MINIMUM_SIZE` untouched, the new default (76, 19) content is 74×16,
  the text area keeps its 13 rows at the new default, and the region opens at the floor and
  refuses one row below it.
* `MenuBarLabelsSweepTest` — the chunk E whole-or-absent rule for the strip: at every width
  the window can have, the bar shows either ALL FOUR titles whole or the single `Menu` chip
  (never a cut word), the door-key hint appears whole-or-absent, and the sheets' every row
  paints its label + derived chord clipped-whole. The collapse itself is driven at widths
  below the computed requirement (a forced requirement, since the WM floor 30-content is
  above the four English titles' 26 — the branch is live for longer locales and the IDE port).
* `MenuBarKeysTest` — the routing rules: CLOSED, the menu is dark (document keys, f5/f9,
  escape-note all behave exactly as shipped); OPEN, arrows walk entries and menus, enter
  RUNS the entry's existing action door, escape closes; and every close path (key, esc,
  outside click, entry click, resize, blur) lands the keyboard back on the text input
  BEFORE the sheet goes dark — the chunk F hand-back, with the bar (never hidden) as the
  only focusable piece, so no `_reset_focus` accident is even reachable.
* `MenuBarActionsTest` — the map: every item names an existing `action_*` method on the
  view or the text area, every chord is DERIVED (matches the live BINDINGS tables, the
  non-shift classic sibling preferred, and nothing hand-typed), activation runs the same
  method the chord runs (spied), and opening/closing touches neither buffer, dirty, nor
  history.
* `MenuBarMouseActivationTest` — the 2026-12-07 hotfix parity: a REAL mouse click on a
  row must run the row's action, exactly once, and close through the same doors. The
  defect this pins: rows are non-focusable, so Textual's click-to-focus walks up to the
  `Window` on mouse-DOWN, the bar blurs, and the blur close hides the sheet before any
  `Click` is delivered — the old `on_click` route was structurally dead. Activation now
  rides the press itself (`MenuRow.on_mouse_down` posts `Pressed`), and the ordering is
  proven (the press lands while the sheet is still up; the blur fires; the action runs
  anyway; no `Click` ever reaches a row). Every test here fails on the unfixed tree —
  the shape the original suite lacked, which is how the dead click shipped.
* `MenuBarHygieneTest` — the widget acquires nothing: zero timers/intervals (static scan),
  no lingering overlay state after any close, the modal doors stay unbroken, and the one
  shared `.screen.set_focus(` in the view is still exactly one (chunk F pin extended).
* `MenuBarHintConsistencyTest` — the hint line cannot lie about the bindings: every
  `ctrl+X word` claim resolves through the same derivation the sheets use to a real
  `EditorView.BINDINGS` entry, and the planted old-string probe proves the guard bites
  (this is where the chunk found and fixed the shipped `ctrl+] prev`/`ctrl+6 next` swap).
* `MenuBarPtyTest` — the door survives the classic wire: raw `ESC[24~` (8.2.8's f12) into
  the real desktop over a real pty opens the File sheet, `ESC` closes it, and printables
  paint in the document afterwards — the calculator-ctrl+@ standard of evidence, applied.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nhsd.app import NhsdApp
from nhsd.apps.editor.view import (
    AI_REGION_MIN_COLS,
    AI_REGION_MIN_ROWS,
    EditorView,
    MENU_MENUS,
    menu_tables,
)
from nhsd.apps.editor.text_area import EditorTextArea
from nhsd.widgets.menubar import (
    MENUBAR_ROWS,
    MenuBar,
    MenuRow,
    MenuSheet,
    chord_display,
    chip_width,
    titles_width,
)
from tests.helpers import close_nhsd_handlers, wait_until
from tests.test_editor import desktop_env

SAMPLE = "alpha\nbravo\ncharlie\n"


class MenuCaseBase(unittest.IsolatedAsyncioTestCase):
    """The live-desktop harness, the same recipe as `test_ai_region.RegionCaseBase`."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-menubar-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self.patches = mock.patch.dict(os.environ, desktop_env(self.root), clear=False)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    #: Comfortably above both floors (72×15 region, 26-collapse): the geometry tests
    #: resize explicitly where the number under test is a floor.
    WIN = (96, 22)

    async def _open_editor(self, text: str = SAMPLE, name: str = "m.txt",
                           cols: int = WIN[0], rows: int = WIN[1]) -> EditorView:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        window = await self.workspace.context.open_app("editor")
        self.assertIsNotNone(window)
        await self.pilot.pause()
        record = self.workspace.window_manager.record_for_app("editor")
        self.workspace.window_manager.apply_desired(
            record, record.x, record.y, cols, rows)
        await self.pilot.pause()
        view = record.content
        view.open_path(path)
        self.assertTrue(await wait_until(lambda: view.opens >= 1 and not view._loading
                                         and not view.dirty, self.pilot, timeout=10),
                        f"open never settled: opens={view.opens} loading={view._loading}")
        await self.pilot.pause()
        return view

    async def _open_menu(self, view: EditorView, presses: int = 0) -> MenuBar:
        """f12, settled: the bar takes the keyboard on a DEFERRED focus (the P4 rule the
        region also follows), so the test waits for the honest condition, not a pause count."""
        await self.pilot.press("f12")
        bar = view._menubar
        self.assertTrue(await wait_until(lambda: bar.is_open
                                         and self.app.focused is bar, self.pilot, timeout=5),
                        f"the menu did not open with the bar focused (open={bar.is_open}, "
                        f"focused={self.app.focused!r})")
        for _ in range(presses):
            await self.pilot.press("right")
            await self.pilot.pause()
        return bar

    async def _assert_closed_alive(self, view: EditorView) -> None:
        """The chunk F posture for a menu close: closed state, keyboard on the text,
        the next keystroke types, the next f12 reopens, the region doors still reach."""
        bar = view._menubar
        await self.pilot.pause()
        self.assertFalse(bar.is_open, "menu never closed")
        self.assertFalse(bar._overlay.display, "the overlay outlived the close")
        self.assertIs(self.app.focused, view.area,
                      f"close parked the keyboard on {self.app.focused!r}")
        before = view.area.text
        await self.pilot.press("q")
        await self.pilot.press("z")
        await self.pilot.pause()
        self.assertIn("qz", view.area.text, "printables after close typed into nothing")
        self.assertNotEqual(view.area.text, before)
        await self.pilot.press("f12")
        await self.pilot.pause()
        await self.pilot.pause()
        self.assertTrue(bar.is_open, "f12 after a close reached nowhere")
        await self.pilot.press("f12")
        await self.pilot.pause()
        self.assertFalse(bar.is_open)


# -- the layout pass -------------------------------------------------------------------------------


class MenuBarGeometryTest(MenuCaseBase):

    def test_the_floor_arithmetic_lands_where_the_derivation_says(self) -> None:
        """Re-derived from the live post-E/F tree, not remembered: 13 (inline body with the
        whole button box, AI-2's multiline composer included — 12 before it) + 2 (status +
        hint) + 1 (the strip) = 16 view rows; the width floor is the UNCHANGED 40 + 32; and
        the WM constants the floor rests on are re-pinned here precisely because this chunk
        was NOT allowed to move them."""
        from nhsd.wm.geometry import CHROME_COLS, CHROME_ROWS, DEFAULT_SIZE, MINIMUM_SIZE
        from nhsd.widgets.ai_region import REGION_INLINE_MIN_ROWS, REGION_MIN_COLS
        self.assertEqual((MINIMUM_SIZE, CHROME_ROWS, CHROME_COLS), ((32, 8), 3, 2),
                         "the WM geometry constants are global — the strip stayed out of them")
        self.assertEqual(DEFAULT_SIZE, (48, 12), "the WM default belongs to geometry.py")
        self.assertEqual(MENUBAR_ROWS, 1)
        self.assertEqual(AI_REGION_MIN_COLS, REGION_MIN_COLS + 32)   # 72, unchanged
        self.assertEqual(AI_REGION_MIN_ROWS, REGION_INLINE_MIN_ROWS + 2 + MENUBAR_ROWS)  # 16

    async def test_the_strip_paints_exactly_one_row_at_the_default(self) -> None:
        view = await self._open_editor(cols=76, rows=19)
        bar = view._menubar
        self.assertEqual(bar.region.height, 1, "the menu strip costs one row, never two")
        self.assertEqual(view.content_size, (74, 16),
                         "the (76, 19) default answers 74×16 view content")
        # AI-2 note (named, prose only — the assertions are unchanged): the dock floor grew
        # 15 → 16 with the multiline composer, so this default window's 16 content rows now
        # MEET it exactly (zero slack, owner ruling — the equality is pinned by
        # RegionFloorsTest.test_the_default_editor_window_meets_the_floor_exactly and the dock
        # still opens here on first use). The strip itself, which is what this test owns, never
        # needed the dock's rows.

    async def test_the_text_area_keeps_its_thirteen_rows(self) -> None:
        """THE justify-for-the-default-question, measured: pre-strip the (76,18) default gave
        the text 18 − 3 WM chrome − 2 status/hint = 13 rows. The strip is paid for by growing
        the default to 19: still 13, so no window the owner already used lost a text row."""
        view = await self._open_editor(cols=76, rows=19)
        main = view.query_one("#editor-main")
        self.assertEqual(main.region.height, 13)
        self.assertEqual(view.area.region.height, 13,
                         "the menu bar ate a text row at the default — it must cost the margin")

    async def test_the_region_opens_at_the_new_floor_and_refuses_one_row_below(self) -> None:
        view = await self._open_editor()
        record = self.workspace.window_manager.record_for_app("editor")
        self.workspace.window_manager.apply_desired(record, record.x, record.y,
                                                    AI_REGION_MIN_COLS + 2, AI_REGION_MIN_ROWS + 3)
        await self.pilot.pause()
        await self.pilot.press("f5")
        await self.pilot.pause()
        self.assertEqual(view._region.mode, "inline", "the floor (72×15 content) must dock")
        await self.pilot.press("f5")
        await self.pilot.pause()
        # One row below the floor = 14 content rows: the strip made this window too short, and
        # the refusal is the honest E posture (one notification, naming the raise).
        self.workspace.window_manager.apply_desired(record, record.x, record.y,
                                                    AI_REGION_MIN_COLS + 2, AI_REGION_MIN_ROWS + 2)
        await self.pilot.pause()
        notes = len(view.notes)
        await self.pilot.press("f5")
        await self.pilot.pause()
        self.assertIsNone(view._region.mode, "14 rows of view content is below the dock floor")
        self.assertEqual(len(view.notes), notes + 1)
        self.assertTrue(any("raise" in n.lower() for n in view.notes), view.notes)

    async def test_the_strip_cost_no_columns(self) -> None:
        """The row is vertical budget only: at a fixed height, opening/closing the menu never
        moves the text width, exactly as the region never moves its height."""
        view = await self._open_editor()
        width_before = view.area.region.width
        await self._open_menu(view)
        self.assertEqual(view.area.region.width, width_before)
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertEqual(view.area.region.width, width_before)


# -- whole-or-absent, swept ----------------------------------------------------------------------------


class MenuBarLabelsSweepTest(MenuCaseBase):

    #: The widths a window can actually reach at the supported desktop floor (80 cols) up
    #: through a wide terminal — plus the two edges the code decides at (30 = WM floor).
    WIDTHS = tuple(range(32, 84, 4)) + (96, 110, 132)

    async def test_the_strip_labels_are_whole_or_absent_at_every_width(self) -> None:
        view = await self._open_editor()
        record = self.workspace.window_manager.record_for_app("editor")
        titles = [title for title, _items in view._menubar._menus]
        needed = titles_width(titles)
        for cols in self.WIDTHS:
            self.workspace.window_manager.apply_desired(
                record, record.x, record.y, cols, 22)
            await self.pilot.pause()
            bar = view._menubar
            width = bar.container_size.width
            full = width >= needed
            self.assertEqual([chip.display for chip in bar._chips], [full] * len(titles),
                             f"width {width}: titles must all show or all yield: {full}")
            self.assertEqual(bar._menu_chip.display, not full,
                             f"width {width}: the collapsed chip is the complement, never both")
            for chip in bar._chips:
                if chip.display:
                    painted = _whole_text(chip)
                    self.assertEqual(chip.label_text.replace(" ", ""),
                                     painted.replace(" ", ""),
                                     f"width {width}: title clipped to {painted!r}")
            if bar._menu_chip.display:
                self.assertEqual(bar._menu_chip.label_text.replace(" ", ""),
                                 _whole_text(bar._menu_chip).replace(" ", ""),
                                 f"width {width}: collapsed label clipped")
            # the hint is whole, or gone — never cut, and it never replaces the door
            if bar._hint is not None:
                if bar._hint.display:
                    self.assertIn(view._menubar._hint_text,
                                  _whole_text(bar._hint).replace(" ", "") or _whole_text(bar._hint),
                                  f"width {width}: hint painted unrecognisable")
        # Below the computed requirement (reachable in longer locales and the IDE port):
        # force the threshold past this window and the strip must collapse, whole.
        bar = view._menubar
        bar._needed = bar.container_size.width + 1
        bar._relayout()
        self.assertTrue(bar.collapsed, "the collapse branch itself must engage below the need")
        self.assertEqual([chip.display for chip in bar._chips], [False] * len(titles))
        self.assertTrue(bar._menu_chip.display, "collapse leaves the Menu chip standing")
        await self._open_menu(view)
        self.assertEqual(bar.open_index, 0, "the collapsed door opens the first menu")
        await self.pilot.press("escape")
        await self.pilot.pause()

    async def test_the_sheet_rows_paint_their_labels_and_chords_whole(self) -> None:
        view = await self._open_editor()
        bar = await self._open_menu(view)
        for menu in range(len(bar._menus)):
            while bar.open_index != menu:
                await self.pilot.press("right")
                await self.pilot.pause()
            sheet = bar._sheet
            for row in sheet._rows:
                if not row.display or row.item is None:
                    continue
                _action, label, chord, _target = row.item
                painted = _whole_text(row).replace(" ", "")
                self.assertIn(label.replace(" ", ""), painted,
                              f"menu {menu}: row lost its label: {painted!r}")
                self.assertIn(chord.replace(" ", ""), painted,
                              f"menu {menu}: row lost its chord: {painted!r}")
        await self.pilot.press("escape")
        await self.pilot.pause()

    async def test_the_sheet_is_wide_enough_by_construction(self) -> None:
        """Width floor from the whole table — the `REGION_MIN_COLS` argument restated for
        the sheet (AI-4 wording: that figure is the dock's FLOOR, and the sheet's box is a
        different fixed width): no row of any menu can be wider than the box it paints into."""
        from rich.cells import cell_len
        tables = menu_tables()
        widest = max(cell_len(label) + 1 + cell_len(chord)
                     for _title, items in tables for _a, label, chord, _t in items)
        sheet = MenuSheet(tables)
        self.assertGreaterEqual(sheet.sheet_width, widest + 4)  # + padding + border


# -- the keyboard, open and closed --------------------------------------------------------------------


class MenuBarKeysTest(MenuCaseBase):

    async def test_closed_menu_leaves_every_document_key_alone(self) -> None:
        """The routing pin the brief names: with no menu up, typing, the region doors and
        the escape-note behaviour are byte-for-byte the shipped editor. The bar is not in
        the chain (it cannot even be focused while closed)."""
        view = await self._open_editor()
        bar = view._menubar
        self.assertFalse(bar.can_focus, "a closed menu bar must not be a focus target")
        area = view.area
        before = area.text
        await self.pilot.press("x")
        await self.pilot.press("up")
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertNotEqual(area.text, before, "typing stopped reaching the buffer")
        self.assertIn("x", area.text)
        self.assertFalse(bar.is_open)

    async def test_f12_opens_and_closes_and_hands_the_keyboard_back(self) -> None:
        view = await self._open_editor()
        await self._open_menu(view)
        self.assertEqual(view._menubar.open_index, 0, "the door opens File")
        await self.pilot.press("f12")  # the same key closes (the region's toggle posture)
        await self._assert_closed_alive(view)

    async def test_arrows_navigate_entries_and_menus(self) -> None:
        view = await self._open_editor()
        bar = await self._open_menu(view)
        sheet = bar._sheet
        self.assertEqual(bar._selected, 0)
        await self.pilot.press("down")
        await self.pilot.pause()
        self.assertEqual(bar._selected, 1, "down did not move the selection")
        self.assertTrue(sheet._rows[1].has_class("sel"), "the paint did not follow")
        self.assertFalse(sheet._rows[0].has_class("sel"))
        await self.pilot.press("up")   # back to 0
        await self.pilot.press("up")   # wraps to the last File entry
        await self.pilot.pause()
        self.assertEqual(bar._selected, len(bar._menus[0][1]) - 1, "up must wrap, not clamp off")
        await self.pilot.press("right")
        await self.pilot.pause()
        self.assertEqual(bar.open_index, 1, "right must walk to Edit")
        await self.pilot.press("left")
        await self.pilot.press("left")
        await self.pilot.pause()  # 1 -> 0 -> wraps to the last menu (AI)
        self.assertEqual(bar.open_index, len(bar._menus) - 1, "left must wrap across menus")
        # a deep selection must clamp inside a shorter menu: walk Edit far down, then step
        # to View (2 entries) and prove the selection cannot sit off its end.
        while bar.open_index != 1:
            await self.pilot.press("right")
            await self.pilot.pause()
        for _ in range(6):
            await self.pilot.press("down")
            await self.pilot.pause()
        self.assertGreaterEqual(bar._selected, 5)  # deep inside Edit's ten
        while bar.open_index != 2:
            await self.pilot.press("right")
            await self.pilot.pause()
        count = len(bar._menus[2][1])
        self.assertTrue(0 <= bar._selected < count,
                        f"selection {bar._selected} off the end of a {count}-entry menu")
        await self.pilot.press("escape")
        await self.pilot.pause()

    async def test_enter_activates_and_escape_closes_per_the_hand_back(self) -> None:
        view = await self._open_editor()
        bar = await self._open_menu(view)
        # View ▸ Word wrap is the harmlessness pick: it flips TextArea's own reactive.
        for _ in range(2):
            await self.pilot.press("right")
            await self.pilot.pause()
        self.assertEqual(bar._sheet.border_title, "View")
        wrap_before = view.area.soft_wrap
        await self.pilot.press("enter")
        await self.pilot.pause()
        await self.pilot.pause()
        self.assertEqual(view.area.soft_wrap, not wrap_before,
                         "enter did not run the entry's action")
        self.assertFalse(bar.is_open, "activation must close the sheet")
        self.assertIs(self.app.focused, view.area, "activation kept the keyboard hostage")
        # esc from the open bar closes through the same one door
        await self._open_menu(view)
        await self.pilot.press("escape")
        await self._assert_closed_alive(view)

    async def test_outside_click_dismisses_without_touching_anything_under_it(self) -> None:
        view = await self._open_editor()
        bar = await self._open_menu(view)
        cursor = view.area.cursor_location
        text = view.area.text
        point = (view.region.x + view.region.width - 4, view.region.y + view.region.height - 4)
        hit, _ = self.workspace.get_widget_at(*point)
        self.assertIs(hit, bar._overlay, "the deepest hit below the bar is the dismissal sheet")
        await self.pilot.click(offset=point)
        await self.pilot.pause()
        self.assertFalse(bar.is_open, "the outside press did not put the menu away")
        self.assertEqual(view.area.text, text, "the dismissal typed into the buffer")
        self.assertEqual(tuple(view.area.cursor_location), cursor, "it moved the cursor")
        self.assertIs(self.app.focused, view.area, "no hand-back after an outside click")
        # and the click never punched through to a dock button: the region stays shut
        self.assertIsNone(view._region.mode)

    async def test_a_title_press_switches_and_the_open_title_press_closes(self) -> None:
        view = await self._open_editor()
        bar = await self._open_menu(view)
        edit_chip = bar._chips[1]
        edit_chip.press()
        self.assertTrue(await wait_until(lambda: bar.open_index == 1, self.pilot, timeout=4),
                        "pressing a title did not switch the sheet")
        self.assertIs(self.app.focused, bar, "switching by press lost the keyboard")
        edit_chip.press()
        self.assertTrue(await wait_until(lambda: not bar.is_open, self.pilot, timeout=4),
                        "pressing the open title must close (toggle), not stay up")
        await self._assert_closed_alive(view)

    async def test_resize_while_open_closes_the_sheet(self) -> None:
        view = await self._open_editor()
        bar = await self._open_menu(view)
        record = self.workspace.window_manager.record_for_app("editor")
        # a real SIZE change (a move alone never re-resizes the body, and a re-anchored
        # sheet would survive that one correctly): the view closes the sheet on resize.
        self.workspace.window_manager.apply_desired(
            record, record.x, record.y, record.cols - 6, record.rows - 1)
        self.assertTrue(await wait_until(lambda: not bar.is_open, self.pilot, timeout=5),
                        "the sheet outlived the resize it was anchored to")
        self.assertIs(self.app.focused, view.area, "resize-close lost the hand-back")

    async def test_a_focus_loss_elsewhere_closes_without_stealing_back(self) -> None:
        """The blur door, and its half of the rule: a menu follows the keyboard DOWN, but
        a closed menu does not yank the keyboard somewhere the user did not send it."""
        view = await self._open_editor()
        bar = await self._open_menu(view)
        view.area.focus()  # the user moved the keyboard themselves (programmatic stand-in)
        self.assertTrue(await wait_until(lambda: not bar.is_open, self.pilot, timeout=5),
                        "the sheet survived its own focus loss")
        self.assertIs(self.app.focused, view.area)

    async def test_the_sheet_never_holds_the_keyboard(self) -> None:
        """The structural half of the focus safety: every focusable piece under test is the
        BAR. The overlay and its sheet only ever gain the keyboard nobody gave them if this
        ever flips — which is exactly the state chunk F proved Textual mishandles."""
        view = await self._open_editor()
        bar = await self._open_menu(view)
        for widget in (bar._overlay, bar._sheet, *bar._sheet._rows, *bar._chips):
            self.assertFalse(widget.focusable, f"{widget!r} is focusable inside the sheet")
        self.assertIs(self.app.focused, bar)
        await self.pilot.press("escape")
        await self.pilot.pause()


# -- the mouse: the 2026-12-07 hotfix parity (a real click on a REAL row) ---------------------------


class MenuBarMouseActivationTest(MenuCaseBase):
    """Clicking a menu row with the mouse must do what ENTER does.

    The proven defect (development-notes 2026-12-06 record, re-measured on 8.2.8): the
    sheet's rows are non-focusable chrome, so on mouse-DOWN `Screen._forward_event`
    click-to-focus walks up past the row, the overlay and the view to the `Window`
    (`can_focus=True`), which blurs the bar; `MenuBar.on_blur` posts
    `CloseRequested("blur")`; the view's blur close hides the sheet — and the `Click`
    the old `MenuRow.on_click` waited for is NEVER delivered (by mouse-up time the
    press-point no longer hit-tests to the row). Silent death: the keyboard path never
    blurs the bar, so no pre-hotfix test could see it. The fix activates from the press
    itself; these tests fail on the unfixed tree (plant-failure discipline, the same
    posture as `MenuBarHintConsistencyTest.test_the_detector_actually_detects`)."""

    async def _open_view_menu_row(self, view: EditorView, menu: int, row: int) -> MenuRow:
        """Open with f12, walk to `menu`, return its `row`-th entry row (mounted, painted)."""
        bar = await self._open_menu(view)
        while bar.open_index != menu:
            await self.pilot.press("right")
            await self.pilot.pause()
        target = bar._sheet._rows[row]
        self.assertTrue(target.display and target.item is not None,
                        "the fixture row is not a mounted, painted entry")
        return target

    async def test_clicking_a_view_row_runs_it_and_hands_the_keyboard_back(self) -> None:
        """View ▸ Word wrap, by MOUSE: the entry flips, the sheet goes, the keyboard
        returns — the same outcome `test_enter_activates_...` pins for the key."""
        view = await self._open_editor()
        row = await self._open_view_menu_row(view, 2, 0)
        self.assertEqual(row.item[0], "toggle_wrap")
        activations: list[tuple] = []
        orig_run = EditorView._run_menu_item

        def run(self, item):
            activations.append(item)
            return orig_run(self, item)

        wrap_before = view.area.soft_wrap
        with mock.patch.object(EditorView, "_run_menu_item", run):
            landed = await self.pilot.click(row)
            await self.pilot.pause()
        self.assertTrue(landed, "the harness click did not land on the row")
        self.assertEqual(activations, [row.item],
                         "a row click must run _run_menu_item EXACTLY once (dead, or doubled)")
        self.assertEqual(view.area.soft_wrap, not wrap_before,
                         "clicking the Word wrap row ran nothing")
        await self._assert_closed_alive(view)

    async def test_clicking_the_cut_row_with_a_live_selection_cuts(self) -> None:
        """The owner-confirmed Edit ▸ Cut, by mouse, with a live selection: the buffer
        loses the selection and the sheet closes (the `cut_guarded` view door, the same
        one `ctrl+x` runs)."""
        from textual.selection import Selection  # the view's own selection idiom (view.py)
        view = await self._open_editor(text="alpha\nbravo\ncharlie\n")
        row = await self._open_view_menu_row(view, 1, 0)
        self.assertEqual(row.item[0], "cut_guarded")
        view.area.selection = Selection((1, 0), (2, 0))  # "bravo" plus its newline
        await self.pilot.pause()
        self.assertEqual(view.area.selected_text, "bravo\n")
        await self.pilot.click(row)
        await self.pilot.pause()
        await self.pilot.pause()
        self.assertEqual(view.area.text, "alpha\ncharlie\n",
                         "clicking Cut over a live selection cut nothing")
        self.assertFalse(view._menubar.is_open)
        self.assertIs(self.app.focused, view.area, "the mouse close lost the hand-back")

    async def test_clicking_an_area_row_runs_the_text_areas_own_door(self) -> None:
        """The area TARGET by mouse: Edit ▸ Undo after a real typed edit — the call
        reaches `EditorTextArea.action_undo` (the TextArea's own method, spied) and the
        buffer actually reverts."""
        view = await self._open_editor()
        await self.pilot.press("x")  # a real edit through the focused area
        await self.pilot.pause()
        self.assertNotEqual(view.area.text, SAMPLE, "the fixture edit did not land")
        row = await self._open_view_menu_row(view, 1, 3)
        self.assertEqual((row.item[0], row.item[3]), ("undo", "area"))
        calls: list[str] = []
        orig_undo = EditorTextArea.action_undo

        def undo(self):
            calls.append("undo")
            return orig_undo(self)

        with mock.patch.object(EditorTextArea, "action_undo", undo):
            await self.pilot.click(row)
            await self.pilot.pause()
            await self.pilot.pause()
        self.assertEqual(calls, ["undo"], "the Undo row click never reached the TextArea's door")
        self.assertEqual(view.area.text, SAMPLE, "the area action did not revert the buffer")

    async def test_clicking_the_copy_row_with_an_empty_selection_is_a_clean_noop(self) -> None:
        """C3 §C defect pin (added): Edit ▸ Copy by MOUSE with nothing selected.

        Pre-C3 this crashed the desktop: `_run_menu_item` reached past the framework
        (`getattr(area, f"action_{action}")()`), and the TextArea's `action_copy` RAISES
        `SkipAction` on an empty selection (`_text_area.py:2659`, measured) — raw-`getattr`
        doors never catch it, so the exception escaped the message handler. Through the one
        executor (`shell/actions.run` → `App.run_action`, whose `_dispatch_action` catches
        `SkipAction`) the row behaves exactly like the chord: nothing written to the
        clipboard seam, sheet closed, app alive. The palette twin lives in
        `tests/test_palette.py::ExecutorParityTest`; together they pin the parity claim."""
        view = await self._open_editor()
        row = await self._open_view_menu_row(view, 1, 1)  # Edit ▸ Copy
        self.assertEqual((row.item[0], row.item[3]), ("copy", "area"))
        self.assertEqual(view.area.selected_text, "", "the fixture must start unselected")
        driver = self.app._driver
        original_write = driver.write
        writes: list[str] = []
        driver.write = lambda data: writes.append(data)
        self.addCleanup(lambda: setattr(driver, "write", original_write))
        landed = await self.pilot.click(row)
        await self.pilot.pause()
        await self.pilot.pause()
        self.assertTrue(landed, "the harness click did not land on the row")
        self.assertFalse(any("\x1b]52;" in chunk for chunk in writes),
                         "an empty copy must put nothing on the clipboard seam (§P9 EMPTY)")
        self.assertTrue(self.app.is_running, "SkipAction escaped the menu door — the C3 defect")
        self.assertFalse(view._menubar.is_open, "the sheet still closes like any row")
        self.assertIs(self.app.focused, view.area, "and the keyboard still hands back")

    async def test_the_press_activates_before_the_blur_close_can_swallow_it(self) -> None:
        """THE ordering proof, measured event by event:

        1. the row is routed its `MouseDown` while the sheet is still OPEN and DISPLAYED
           (the activation is posted before the hide can strand it);
        2. the production blur race really fires (`MenuBar.on_blur` runs — the harness
           click reproduces the terminal's ordering, no synthetic substitution needed);
        3. activation still runs, exactly once, and the effect lands;
        4. no `Click` is EVER delivered to the row — the old route stays dead, so this
           test would pass nothing on an `on_click`-based "fix" and it fails outright
           on the unfixed tree (no `Pressed`, no flip).
        """
        view = await self._open_editor()
        bar = view._menubar
        row = await self._open_view_menu_row(view, 2, 0)
        events: list[tuple[str, bool, bool]] = []
        marks: list[str] = []
        orig_fwd, orig_blur, orig_pressed = (MenuRow._forward_event, MenuBar.on_blur,
                                             EditorView.on_menu_row_pressed)

        def fwd(self, event):
            # _forward_event is called at ROUTING time (Screen._forward_event), before
            # the row's pump ever dispatches the event — exactly the witness wanted here.
            events.append((type(event).__name__, bar.is_open, bar._overlay.display))
            return orig_fwd(self, event)

        def blur(self):
            marks.append("blur")
            return orig_blur(self)

        def pressed(self, event):
            marks.append("pressed")
            return orig_pressed(self, event)

        wrap_before = view.area.soft_wrap
        with mock.patch.object(MenuRow, "_forward_event", fwd), \
                mock.patch.object(MenuBar, "on_blur", blur), \
                mock.patch.object(EditorView, "on_menu_row_pressed", pressed):
            await self.pilot.click(row)
            await self.pilot.pause()
            await self.pilot.pause()
        self.assertEqual(events[0][0], "MouseDown", "the press never reached the row")
        self.assertTrue(events[0][1] and events[0][2],
                        f"the row's MouseDown was routed AFTER the blur close hid the sheet: {events}")
        self.assertIn("blur", marks, "the harness click did not reproduce the blur race")
        self.assertEqual(marks.count("pressed"), 1, f"activation must run exactly once: {marks}")
        self.assertEqual(marks[0], "blur", "the blur fired but ordering was not measured as shipped")
        self.assertEqual(view.area.soft_wrap, not wrap_before, "the activation won no effect")
        self.assertNotIn("Click", [name for name, *_ in events],
                         "a Click reached the row — the blur-before-click route is back")
        self.assertFalse(bar.is_open)
        self.assertIs(self.app.focused, view.area, "the mouse close lost the hand-back")


# -- the map: every item is an existing door, every chord is derived ------------------------------------


class MenuBarActionsTest(MenuCaseBase):

    def test_every_item_names_a_real_action_door(self) -> None:
        """The build rule, pinned: menu items CALL existing paths only. `view` items are
        methods on this view, `area` items methods on the text widget — and every one of
        them is a key the app actually binds (a door with no chord to mirror is a feature,
        not a menu)."""
        tables = menu_tables()
        self.assertEqual(len(tables), 4, "File / Edit / View / AI")
        titles, _items = tables[0]
        self.assertEqual([title for title, _items in tables],
                         [title for title, _items in MENU_MENUS])
        view_actions = {b.action for b in EditorView.BINDINGS}
        area_actions = {b.action for b in EditorTextArea.BINDINGS}
        seen = 0
        for _title, items in tables:
            for action, label, chord, target in items:
                seen += 1
                self.assertTrue(label, f"{action}: every entry is labelled")
                owner = view_actions if target == "view" else area_actions
                self.assertIn(action, owner,
                              f"{action!r} is not an action of its BINDINGS table ({target})")
                self.assertTrue(hasattr(EditorView, f"action_{action}") if target == "view"
                                else hasattr(EditorTextArea, f"action_{action}"),
                                f"{action}: bound but no method? the tables lied")
        self.assertGreaterEqual(seen, 18)

    def test_chords_are_derived_never_typed(self) -> None:
        """Each sheet chord equals `chord_display` of a real binding key for THAT action,
        and the shift-skipping rule is live: Save As shows the classic byte ctrl+j, not the
        kitty-only ctrl+shift+s that sits earlier in the same table."""
        by_action: dict[str, set[str]] = {}
        for b in list(EditorView.BINDINGS) + list(EditorTextArea.BINDINGS):
            by_action.setdefault(b.action, set()).update(
                part.strip() for part in b.key.split(","))
        for _title, items in menu_tables():
            for action, _label, chord, _target in items:
                keys = by_action.get(action, set())
                self.assertTrue(keys, f"{action} has no binding to derive from")
                self.assertIn(chord, {chord_display(k) for k in keys},
                              f"{action}: {chord!r} is not derived from {sorted(keys)}")
                if action == "save_as":
                    self.assertEqual(chord, "ctrl+j")
                if action == "find_prompt":
                    # C2 retarget (named, R5): the sheet now mirrors `ctrl+f` — the reclaimed
                    # conventional Find key, first match in the live table; `ctrl+/` stays as
                    # the alias behind it (the derivation rule is unchanged either way).
                    self.assertEqual(chord, "ctrl+f")

    async def test_activation_runs_the_same_door_the_key_runs(self) -> None:
        """Spy the method, press the entry: one call, through the very method the chord
        invokes — the sheet adds no second implementation (§1)."""
        view = await self._open_editor()
        bar = await self._open_menu(view)
        calls: list[str] = []
        with mock.patch.object(EditorView, "action_save",
                               lambda self: calls.append("save")), \
                mock.patch.object(EditorTextArea, "action_undo",
                                  lambda self: calls.append("undo")):
            await self.pilot.press("down")   # File ▸ Save
            await self.pilot.press("enter")
            await self.pilot.pause()
            self.assertEqual(calls, ["save"], f"the Save entry ran {calls}")
            self.assertFalse(bar.is_open)
            self.assertIs(self.app.focused, view.area,
                          "an activation that moves focus must still hand back first")
            # the Edit sheet's Undo entry reaches the TEXT AREA's action, not a copy here
            await self._open_menu(view, presses=1)
            for _ in range(3):  # down to Undo (Cut, Copy, Paste, Undo)
                await self.pilot.press("down")
                await self.pilot.pause()
            await self.pilot.press("enter")
            await self.pilot.pause()
            self.assertEqual(calls, ["save", "undo"], f"the Undo entry ran {calls}")

    async def test_the_menus_touch_nothing_they_do_not_run(self) -> None:
        """Browsing is inert: open, walk every menu and entry, close — the buffer, the
        dirty flag and the undo history never moved (no `Changed`, no checkpoint)."""
        view = await self._open_editor()
        area = view.area
        text, dirty = area.text, view.dirty
        history_len = len(area.history.undo_stack)
        bar = await self._open_menu(view)
        for _menu in range(len(bar._menus)):
            for _entry in range(len(bar._menus[0][1]) + 4):  # walk past any menu's length
                await self.pilot.press("down")
            await self.pilot.press("right")
            await self.pilot.pause()
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertEqual(view.area.text, text, "browsing the menu edited the buffer")
        self.assertEqual(view.dirty, dirty)
        self.assertEqual(len(area.history.undo_stack), history_len,
                         "browsing the menu wrote undo history")


# -- hygiene: timers, modal state, the one restore -------------------------------------------------------


class MenuBarHygieneTest(MenuCaseBase):

    def test_the_widget_holds_no_timers_and_no_acquisition(self) -> None:
        """The tray-guard shape (§8/§11 P13), applied to the new widget: no timer call, no
        interval, no worker, no thread, no service import, no app import. A menu is a paint."""
        source = Path(__import__("nhsd.widgets.menubar", fromlist=["menubar"]).__file__) \
            .read_text(encoding="utf-8")
        for banned in ("set_timer", "set_interval", "set_after", "call_later", "run_worker",
                       "threading", "asyncio", "subprocess", "import os",
                       "nhsd.services", "nhsd.apps", "nhsd.wm", "nhsd.shell",
                       "push_screen", "ModalScreen", "Screen("):
            self.assertNotIn(banned, source, f"menubar grew {banned!r} (§8/§1: it must not)")

    def test_the_view_still_owns_exactly_one_synchronous_focus_call(self) -> None:
        """Chunk F's structural pin, extended to this chunk's code: the strip added no second
        hand-rolled restore. (The widget uses `Widget.focus()`, never `.screen.set_focus`.)"""
        from nhsd.apps.editor import view as editor_view_module
        view_source = Path(editor_view_module.__file__).read_text(encoding="utf-8")
        self.assertEqual(view_source.count(".screen.set_focus("), 1,
                         "the one shared hand-back rule was copied instead of called")
        bar_source = Path(__import__("nhsd.widgets.menubar", fromlist=["menubar"]).__file__) \
            .read_text(encoding="utf-8")
        self.assertNotIn(".screen.set_focus(", bar_source,
                         "the strip must never yank focus itself — the view owns that")

    async def test_no_close_path_leaves_state_behind(self) -> None:
        """Every door — key, esc, outside click, entry press, the open title press — ends
        with: overlay hidden, open index None, bar untabbable, keyboard on the text."""
        view = await self._open_editor()
        bar = view._menubar

        async def close_via(door) -> str:
            await self._open_menu(view)
            await door()
            self.assertTrue(await wait_until(lambda: not bar.is_open, self.pilot, timeout=5),
                            f"{door}: menu never closed")
            self.assertIsNone(bar.open_index, f"{door}: index left set")
            self.assertFalse(bar._overlay.display, f"{door}: overlay left displayed")
            self.assertFalse(bar.can_focus, f"{door}: the bar stayed tabbable")
            self.assertIs(self.app.focused, view.area, f"{door}: keyboard not restored")
            return door.__name__

        async def by_key():
            await self.pilot.press("f12")
            await self.pilot.pause()

        async def by_escape():
            await self.pilot.press("escape")
            await self.pilot.pause()

        async def by_title_press():
            bar._chips[0].press()  # the OPEN title: a press toggles it away
            await self.pilot.pause()

        async def by_outside_click():
            point = (view.region.x + 5, view.region.y + view.region.height - 2)
            await self.pilot.click(offset=point)
            await self.pilot.pause()

        for door in (by_key, by_escape, by_title_press, by_outside_click):
            await close_via(door)

    async def test_a_modal_screen_and_the_menu_do_not_stack(self) -> None:
        """§6: a dialog owns the keyboard; the door declines while one is up, and the note
        escape is not stolen from the shipped paths."""
        view = await self._open_editor()
        view.action_open_prompt()  # pushes the PromptScreen family
        await self.pilot.pause()
        from nhsd.widgets.dialog import PromptScreen
        self.assertIsInstance(self.app.screen, PromptScreen)
        await self.pilot.press("f12")
        await self.pilot.pause()
        self.assertFalse(view._menubar.is_open, "the door opened a sheet beneath a modal")
        await self.pilot.press("escape")
        await self.pilot.pause()


# -- the hint line cannot lie about the bindings ----------------------------------------------------


class MenuBarHintConsistencyTest(unittest.TestCase):
    """2026-12-06, found BY the sheet's derivation: the hand-typed hint line carried
    `ctrl+] prev · ctrl+6 next` while the live BINDINGS run `ctrl+] → find_next` and
    `ctrl+6/^ (0x1E) → find_previous` — both words sat on the wrong chord. The string is
    fixed; THIS pin is the durable half: every `key word` claim the hint makes must match
    an actual EditorView binding whose DERIVED display equals the advertised key. (The
    hint must stay one marked literal — §21's rule forbids composing it from variables —
    so the consistency is guarded by test, exactly like the help table's derivation.)"""

    #: hint word -> the view action it claims. `ctrl+c copy` is excluded on purpose:
    #: copy is the TextArea's own chord (no EditorView binding advertises it), outside
    #: this pin's table; the sheet's area-target rows are checked against
    #: `EditorTextArea.BINDINGS` in MenuBarActionsTest instead.
    _WORDS = {
        "open": "open_prompt",
        "save": "save",
        "save as": "save_as",
        "cut": "cut_guarded",
        "find": "find_prompt",
        "next": "find_next",
        "prev": "find_previous",
        "replace": "replace_prompt",
        "goto": "goto_prompt",
        "wrap": "toggle_wrap",
        "spell": "spell_suggest",
        "ai edit": "inline_ai",
        "ai chat": "toggle_ai",
    }

    def _check(self, hint: str) -> list[str]:
        from nhsd.widgets.menubar import chord_display

        by_display: dict[str, list[str]] = {}
        for b in EditorView.BINDINGS:
            by_display.setdefault(chord_display(b.key.split(",")[0]), []).append(b.action)
        bad: list[str] = []
        body = hint.replace("[dim]", "").replace("[/dim]", "")
        for token in body.split(" · "):
            key, sep, word = token.partition(" ")
            if not sep or key.startswith("ctrl+c"):
                continue  # ctrl+c copy: the area-owned exclusion (docstring)
            word = word.strip()
            if word not in self._WORDS:
                bad.append(f"hint word {word!r} is not in the pinned map — extend the map consciously")
                continue
            key = {"ctrl+6/^": "ctrl+^"}.get(key, key)  # the wire alias the hint may use
            actions = by_display.get(key, [])
            if self._WORDS[word] not in actions:
                bad.append(f"hint says {key} {word!r} but the table runs {actions or 'NOTHING'}")
        return bad

    def test_every_hint_chord_matches_its_binding(self) -> None:
        from nhsd.apps.editor.view import HINT
        self.assertEqual(self._check(HINT), [], "the hint line drifted from the bindings")

    def test_the_detector_actually_detects(self) -> None:
        """§23's probe discipline: the 2026-12-06 wording the pin was written against
        (swapped prev/next) must FAIL here, or the guard is decorative."""
        stale = (
            "ctrl+o open · ctrl+s save · ctrl+j save as · ctrl+c copy · ctrl+x cut · "
            "ctrl+/ find · ctrl+] prev · ctrl+6 next · ctrl+end replace · ctrl+home goto · "
            "f2 wrap · f5 ai edit · f8 spell · f9 ai chat"
        )
        found = self._check(stale)
        self.assertEqual(len(found), 2, f"the swapped hint must produce exactly two findings: {found}")


# -- the wire ------------------------------------------------------------------------------------------


class MenuBarPtyTest(unittest.TestCase):
    """f12 over a REAL pty at TERM=xterm (the calculator precedent's standard of proof):
    raw `ESC[24~` — 8.2.8's own mapping — opens the File sheet, ESC closes it, the window
    types again afterwards, and the session stays healthy (palette answers, exit 0)."""

    def test_f12_drives_the_menu_over_a_real_pty(self) -> None:
        from tests.test_ai_region import _PtyNhsd

        root = Path(tempfile.mkdtemp(prefix="nhsd-pty-menubar-"))
        self.addCleanup(shutil.rmtree, root, True)
        (root / "s.txt").write_text(SAMPLE, encoding="utf-8")
        pty = _PtyNhsd(root, cols=100, rows=30)
        try:
            pty.pump(6.0)
            # C2 retarget (named): the editor door WAS `ctrl+l` (0x0C) — rail freed by ruling R1.
            # The wire path is now the palette, which additionally proves the chunk's claim on
            # a real pty: `ctrl+p`, type, `enter` is THE launch route.
            pty.write(b"\x10")            # ctrl+p — the command palette
            self.assertTrue(pty.wait_for_text(b"Search", 8.0), "the palette never opened")
            pty.out.clear()               # assert the WINDOW from here on, not the palette list
            pty.write(b"editor")          # fuzzy filter; the ▤ Editor hit ranks first
            pty.pump(0.8)
            pty.write(b"\r")              # enter runs it — no rail involved anymore
            # The editor's own hint line (`ctrl+o open · …`) paints only in the window: a
            # marker the palette cannot produce, so this really says "the window opened".
            self.assertTrue(pty.wait_for_text(b"ctrl+o", 8.0), "the editor never opened")
            pty.pump(1.0)
            # a fresh editor with no file open shows the hint line (lowercase "save as"),
            # never the sheet's capitalised "Save As…" row — that pair is sheet-only.
            self.assertFalse(pty.wait_for_text(b"Save As", 0.3),
                             "the File sheet was somehow up before f12")
            pty.write(b"\x1b[24~")        # ESC[24~ — f12 on the classic wire
            opened = pty.wait_for_text(b"Save As", 6.0)
            self.assertTrue(opened, "raw ESC[24~ never opened the File sheet")
            pty.write(b"\x1b")            # esc closes
            pty.pump(2.0)
            # type into the buffer: the document must answer (chunk F posture, on the wire)
            pty.write(b"iQZ")
            typed = pty.wait_for_text(b"QZ", 6.0)
            self.assertTrue(typed, "after a wire menu close, typing never painted in the buffer")
            # healthy: the palette still opens afterwards
            pty.out.clear()               # C2: "Search" was already painted by the opening
            pty.write(b"\x10")            # ctrl+p — clear, so this wait means a LIVE reopen
            alive = pty.wait_for_text(b"Search", 6.0) or pty.wait_for_text(b"search", 6.0)
            self.assertTrue(alive, "the desktop stopped answering the palette after the menu")
            pty.write(b"\x1b")
            pty.pump(1.0)
        finally:
            rc = pty.close()
        self.assertEqual(rc, 0, "the pty session exited unhealthy")


def _whole_text(widget) -> str:
    """The widget's painted text, clipped by EVERY ancestor region — the chunk E witness
    (`test_ai_region._visible_text`), kept local so this file asserts its own rule."""
    rect = widget.region
    x0, y0, x1, y1 = rect.x, rect.y, rect.right, rect.bottom
    node = widget
    while node is not None:
        region = getattr(node, "region", None)
        if region is None:
            break
        x0, y0 = max(x0, region.x), max(y0, region.y)
        x1, y1 = min(x1, region.right), min(y1, region.bottom)
        node = getattr(node, "parent", None)
    w, h = max(x1 - x0, 0), max(y1 - y0, 0)
    out: list[str] = []
    if w and h:
        for row in range(h):
            try:
                strip = widget.render_line(y0 - rect.y + row)
            except Exception:  # noqa: BLE001 - unmounted/transient widgets paint nothing
                break
            out.append(strip.text[x0 - rect.x:(x0 - rect.x) + w])
    return "".join(out)


__all__ = ["MenuBarActionsTest", "MenuBarGeometryTest", "MenuBarHygieneTest",
           "MenuBarKeysTest", "MenuBarLabelsSweepTest", "MenuBarMouseActivationTest",
           "MenuBarPtyTest"]
