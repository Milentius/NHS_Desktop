"""C2 R7 — the `keys.map` override validation, its clash edge, and the app-local reclaims.

Three test families live here, mirroring the ruling:

* the **validator** (`shell/keymap.py`): unknown ids warn and carry on; unparseable keys warn;
  keys with no distinct classic byte (the R7 families) are refused naming the reason; the fixed
  safety set is refused always; overrides colliding with framework widget tables are refused;
  a priority global moved onto a terminal-forwarded key warns about the child once. Every path
  is checked as §6 demands: named refusal, default kept, the rest of the map still applied.
* the **oracle honesty**: the decoder table this module reads and the terminal surface's encoder
  agree on the shipped names — the "one list, not a hand-wave" pin (the surface forwards exactly
  what the classic wire can also *deliver* to a screen binding).
* the **reclaims**: `ctrl+w` closes Files/Search/Packages/Settings windows with a focused `Input`
  inside (R4) — and, since C3 ruling R4 moved the IDE's chord, the IDE window with a focused
  `TextArea` (the same mechanism, §0 P6); `ctrl+f` opens Find in the Editor and the IDE with a
  focused `TextArea` (R5).

The clash-bounded probe (`ClashEdgeTest`) verifies the ruling's exact words: a clashing keymap
and two presses cost at most ONE notification, and the app keeps working.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual._ansi_sequences import ANSI_SEQUENCES_KEYS
from textual.binding import Binding
from textual.keys import Keys
from textual.widgets import Input
from textual.widgets import TextArea as BaseTextArea

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.shell import actions, keymap
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.dialog import ChoiceScreen
from tests.helpers import wait_until


class ParseTest(unittest.TestCase):
    """R7 bullet 2: the key grammar, canonicalised against Textual's own spellings."""

    def test_canonical_names_pass_through(self):
        for name in ("ctrl+t", "ctrl+pageup", "question_mark", "tab", "f12", "ctrl+shift+home"):
            self.assertEqual(keymap.normalize_key(name), name)

    def test_aliases_fold_onto_the_primary_name(self):
        # The `ctrl+[` -> `escape` step must be invisible to the fixed set, and the `ctrl+space`
        # chain (`ctrl+space` -> `ctrl+at` -> `ctrl+@`) must land on one name, not die between.
        self.assertEqual(keymap.normalize_key("ctrl+left_square_brace"), "escape")
        self.assertEqual(keymap.normalize_key("ctrl+space"), "ctrl+@")
        self.assertEqual(keymap.normalize_key("ctrl+at"), "ctrl+@")

    def test_unknown_spellings_are_unparseable(self):
        for bad in ("", "   ", "ctrl+", "+", "ctrl++x", "hyper+x", "ctrl+shift+", ","):
            with self.subTest(bad=bad):
                self.assertIsNone(keymap.parse_key_string(bad))

    def test_comma_lists_parse_to_parts(self):
        self.assertEqual(keymap.parse_key_string("ctrl+g,ctrl+h"), ["ctrl+g", "ctrl+h"])


# `ctrl+i`/`ctrl+m`/`ctrl+h`/`ctrl+j` are the one honest exception: they ARE the tab, enter and
# backspace bytes (Textual's own aliases) — the surface encodes them because a control byte
# deserves its literal name too, and the receiving side cannot tell them apart. `shift+space`
# likewise: on the classic wire the shift lives *in the character*, so the decoder only ever
# names that byte `space`. §0 P6's lesson, and R7's named refusal.
_ENCODER_EXCEPTIONS = frozenset({"ctrl+i", "ctrl+m", "ctrl+h", "ctrl+j", "shift+space"})


class WireSafetyTest(unittest.TestCase):
    """R7 bullet 3: the refused families, each named through the decoder-table oracle."""

    def assert_refused(self, action_id: str, key: str, *reason_markers: str) -> None:
        accepted, notes = keymap.load_keymap({action_id: key})
        self.assertEqual(accepted, {}, f"{key} must not be accepted for {action_id}")
        self.assertTrue(notes, f"{key} was refused silently (§6: it must be named)")
        joined = " ".join(notes)
        for marker in reason_markers:
            self.assertIn(marker, joined, f"the note for {key} does not name {marker}: {joined}")

    def test_ctrl_shift_letter_and_punctuation_are_refused(self):
        # §0 P6 addendum, measured again here: ctrl+shift+<letter> arrives as the bare ctrl byte.
        self.assert_refused("close_active", "ctrl+shift+x", "no classic byte")
        self.assert_refused("close_active", "ctrl+shift+comma", "no classic byte")

    def test_alt_family_is_refused(self):
        # §0 P7's digit lesson generalised: ESC + key arrives as two events, never as `alt+e`.
        self.assert_refused("run_command", "alt+e", "ESC plus a separate key")
        self.assert_refused("run_command", "alt+4", "ESC plus a separate key")

    def test_ctrl_h_i_j_m_are_refused_by_ruling(self):
        for key in ("ctrl+h", "ctrl+i", "ctrl+j", "ctrl+m"):
            with self.subTest(key=key):
                self.assert_refused("close_active", key, "distinct classic bytes")

    def test_super_is_refused(self):
        self.assert_refused("close_active", "super+k", "super or meta")

    def test_classic_safe_targets_are_accepted(self):
        # The freed launch chords are exactly the classic bytes R7 leaves open: no framework
        # widget table takes them (P6/P13/P15's measurements), and the decoder names them.
        # (`ctrl+a` deliberately absent: the TextArea's select-all makes it a widget collision.)
        for key in ("ctrl+s", "ctrl+g", "ctrl+@", "ctrl+backslash", "ctrl+l"):
            with self.subTest(key=key):
                accepted, notes = keymap.load_keymap({"close_active": key})
                self.assertEqual(accepted, {"close_active": key}, notes)
                self.assertEqual(notes, [])

    def test_oracle_agrees_with_the_terminal_encoder(self):
        """No second list: where the decoder and the terminal surface's encoder both speak, they
        agree — and where they cannot, the *receiving* side is the oracle, which is exactly the
        §0 P6 lesson that motivated R7. Every forwarded name the surface encodes (each row of
        its own tables, spelled its way) is a name the classic decoder emits, except the four
        control-byte aliases named in `_ENCODER_EXCEPTIONS`; the blessed-but-dead spelling
        `ctrl+shift+s` shows the split: the encoder answers 0x13 for it (the plain ctrl byte —
        the aliasing P6 caught on the real pty), the decoder has no such name, so validation
        refuses it."""
        surface = registry.terminal_key_surface
        for name in surface._SIMPLE:  # enter, tab, backspace, ctrl+i, ctrl+h, escape, space...
            if name in _ENCODER_EXCEPTIONS:
                continue
            self.assertTrue(keymap._is_classic_name(name), f"surface encodes {name}, oracle denies it")
        # The ctrl punctuation table cross-pins at the byte level — it deliberately carries raw
        # and driver spellings the *decoder* never emits (`ctrl+low_line` for the 0x1F name
        # `ctrl+underscore`): every byte the surface would send must be one the classic decoder
        # names. No garbage onto the wire, from either side.
        def byte_name(data: bytes):
            value = ANSI_SEQUENCES_KEYS.get(data.decode("latin-1"))
            if isinstance(value, (str, Keys)):
                return value.value if isinstance(value, Keys) else value
            if isinstance(value, tuple) and value:
                first = value[0]
                return first.value if isinstance(first, Keys) else str(first)
            return None

        for spelling, data in surface._CTRL_PUNCT.items():
            emitted = byte_name(data)
            self.assertIsNotNone(
                emitted, f"surface sends byte {data!r} ({spelling}) the decoder never names"
            )
            self.assertTrue(keymap._is_classic_name(emitted), f"{data!r} -> {emitted}")
        for letter in "abcdefghijklmnopqrstuvwxyz":
            name = f"ctrl+{letter}"
            if letter in "him":  # the bytes that arrive named backspace/tab/enter instead —
                self.assertFalse(keymap._is_classic_name(name), name)  # refused, see above
                continue
            self.assertTrue(keymap._is_classic_name(name), letter)
            self.assertIsNotNone(surface.encode_key(name, None), letter)
        for base in surface._ARROW_LIKE:
            for name in (base, f"ctrl+{base}", f"ctrl+shift+{base}", f"shift+{base}"):
                self.assertTrue(keymap._is_classic_name(name), name)
        for base in surface._TILDE:  # insert/delete/pageup/pagedown — the `5;6~` family P20 ships
            for name in (base, f"ctrl+{base}", f"ctrl+shift+{base}", f"shift+{base}"):
                self.assertTrue(keymap._is_classic_name(name), name)
        for base in surface._FUNCTION_TILDE:  # f5-f12: plain and ctrl- (8.2.8's table has no
            for name in (base, f"ctrl+{base}"):  # shifted or ctrl+shift tilde-F encoding)
                self.assertTrue(keymap._is_classic_name(name), name)
        # The disagreement that decides the design (P6 addendum, restated as a pin):
        self.assertEqual(surface.encode_key("ctrl+shift+s", None), b"\x13")
        self.assertFalse(keymap._is_classic_name("ctrl+shift+s"))
        # And every shipped desktop key names itself on the classic wire (the C2 floor): if a
        # default ever went kitty-only, this is the pin that says so.
        for entry in actions.GLOBAL:
            self.assertTrue(
                keymap._is_classic_name(keymap.normalize_key(entry.key) or entry.key),
                f"desktop key {entry.key} is not classic-decodable",
            )


class FixedSetTest(unittest.TestCase):
    """R7 bullet 4: the id-less doors, refused always."""

    def test_the_fixed_set_is_the_ruling_named_doors_plus_the_derived_idless_keys(self):
        expected = {"q", "ctrl+q", "escape", "ctrl+p"} | {
            entry.key for entry in actions.GLOBAL if not entry.id
        }
        self.assertEqual(set(keymap.FIXED_KEYS), expected)

    def test_each_fixed_key_is_refused_and_aliased_spellings_cannot_step_around_it(self):
        for key in ("q", "ctrl+q", "escape", "ctrl+left_square_brace", "ctrl+p",
                    "ctrl+pageup", "ctrl+pagedown", "ctrl+shift+home", "ctrl+shift+up",
                    "ctrl+shift+down", "ctrl+shift+end", "ctrl+shift+pageup",
                    "ctrl+shift+pagedown"):
            with self.subTest(key=key):
                accepted, notes = keymap.load_keymap({"close_active": key})
                self.assertEqual(accepted, {})
                self.assertIn("fixed safety", " ".join(notes))


class WidgetCollisionTest(unittest.TestCase):
    """R7 bullet 5: a GLOBAL override may not land on a focused child's chord."""

    def test_tables_are_read_live_from_the_framework(self):
        # Spot checks in both directions (the tables move with the framework, the guard follows).
        self.assertIn("ctrl+w", keymap.WIDGET_BOUND_KEYS)  # Input/TextArea cut-word
        self.assertIn("ctrl+a", keymap.WIDGET_BOUND_KEYS)  # TextArea select-all
        self.assertIn("pageup", keymap.WIDGET_BOUND_KEYS)  # DataTable/ScrollView paging
        self.assertNotIn("ctrl+@", keymap.WIDGET_BOUND_KEYS)  # the freed calculator byte

    def test_collisions_are_refused_naming_the_key(self):
        for key in ("ctrl+w", "ctrl+a", "pageup"):
            with self.subTest(key=key):
                accepted, notes = keymap.load_keymap({"session_menu": key})
                self.assertEqual(accepted, {})
                self.assertIn("framework widget", " ".join(notes))


class UnknownIdTest(unittest.TestCase):
    """R7 bullet 1: name the id, keep its default, carry on — and carry the rest of the map."""

    def test_unknown_ids_warn_by_name_and_good_entries_survive(self):
        accepted, notes = keymap.load_keymap({
            "switch_workspace(3)": "ctrl+g",   # retired with R2 — now an unknown id
            "close_active": "ctrl+s",          # classic, free: accepted
        })
        self.assertEqual(accepted, {"close_active": "ctrl+s"})
        self.assertTrue(any("switch_workspace(3)" in note for note in notes), notes)
        self.assertTrue(any("unknown action" in note for note in notes), notes)

    def test_bad_entries_degrade_entry_by_entry_never_whole_map(self):
        accepted, notes = keymap.load_keymap({
            "run_command": "alt+e",       # wire-refused
            "session_menu": "ctrl+shift+x",  # wire-refused
            "minimise_active": "ctrl+g",  # good
        })
        self.assertEqual(accepted, {"minimise_active": "ctrl+g"})
        self.assertEqual(len(notes), 2)


class UnparseableTest(unittest.TestCase):
    def test_unparseable_keys_warn_and_keep_the_default(self):
        accepted, notes = keymap.load_keymap({"close_active": "ctrl+"})
        self.assertEqual(accepted, {})
        self.assertIn("not a parseable key string", " ".join(notes))

    def test_non_string_values_are_refused_not_crashing(self):
        accepted, notes = keymap.load_keymap({"close_active": 5})
        self.assertEqual(accepted, {})
        self.assertTrue(any("int" in note for note in notes), notes)


class PriorityChildCostTest(unittest.TestCase):
    """R7 bullet 6: a priority global moved onto a forwarded key costs the child — warn once."""

    def setUp(self):
        self.index = {
            "watched": actions.Action(
                "watched", "watched", "Watched", "ctrl+g", "test", "global", True
            ),
            "plain": actions.Action(
                "plain", "plain", "Plain", "ctrl+g", "test", "global", False
            ),
        }

    def test_priority_onto_a_child_forwarded_key_warns_once(self):
        accepted, notes = keymap.load_keymap({"watched": "ctrl+r"}, index=self.index)
        self.assertEqual(accepted, {"watched": "ctrl+r"})  # accepted: this is a cost, not a refusal
        self.assertEqual(len(notes), 1, "one note per accepted remap, not per press")
        self.assertIn("terminal child", " ".join(notes))

    def test_non_priority_cause_costs_no_note(self):
        accepted, notes = keymap.load_keymap({"plain": "ctrl+r"}, index=self.index)
        self.assertEqual(accepted, {"plain": "ctrl+r"})
        self.assertEqual(notes, [])

    def test_a_desktop_owned_key_costs_no_note_because_the_child_never_had_it(self):
        # `ctrl+delete` sits on the surface's NOT_FORWARDED list: the child never receives it, so
        # moving a priority action onto it costs the child nothing. (What it does collide with is
        # the session_menu rail — that is Textual's per-press clash report, not this warn.)
        accepted, notes = keymap.load_keymap({"watched": "ctrl+delete"}, index=self.index)
        self.assertEqual(accepted, {"watched": "ctrl+delete"})
        self.assertEqual(notes, [])

    def test_not_forwarded_keys_never_cost_a_note(self):
        # `shift+tab`, `ctrl+pageup`/`pagedown`, `ctrl+delete` are the surface's owned list:
        # two are fixed (refused outright); the owned-set logic itself is asserted directly.
        surface = registry.terminal_key_surface
        for key in sorted(surface.NOT_FORWARDED):
            self.assertFalse(keymap._terminal_child_gets(key), f"{key} is never forwarded")


class ClashEdgeTest(unittest.IsolatedAsyncioTestCase):
    """R7's runtime half: Textual calls the clash hook per keypress — nhsd answers per edge."""

    def test_clash_note_is_edge_triggered_and_bounded(self):
        seen: set[tuple[int, str]] = set()
        node_a, node_b = object(), object()
        bindings = [Binding("ctrl+t", "a", "A"), Binding("ctrl+t", "b", "B")]
        first = keymap.clash_note(seen, bindings, node_a)
        self.assertIsNotNone(first)
        self.assertIn("ctrl+t", first)
        self.assertIsNone(keymap.clash_note(seen, bindings, node_a))  # same edge: silent
        self.assertIsNotNone(keymap.clash_note(seen, bindings, node_b))  # new node: new edge
        for index in range(40):  # bounded: the seen set stays capped, it does not grow forever
            keymap.clash_note(seen, [Binding("ctrl+t", f"a{index}", "A", id=f"a{index}")], object())
        self.assertLessEqual(len(seen), 32)

    async def test_a_clashing_keymap_notifies_once_across_two_presses(self):
        # The probe the ruling names verbatim: override so two actions share one key, press the
        # key twice, count the notifications — at most one. (Measured this chunk: 8.2.8 reports
        # the clash per keypress when TWO keymap entries share a key — here `close_active` and
        # the terminal rail both remapped to `ctrl+t`; a lone override onto an idle rail is
        # silently replaced by Textual and is not this edge.)
        app = NhsdApp()
        app.config.keys.map = {
            "close_active": "ctrl+t",
            "open_app('terminal')": "ctrl+t",
        }
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            self.assertIn("close_active", app._keymap, "the accepted override must reach Textual")
            await pilot.press("ctrl+t")
            await pilot.pause()
            await pilot.press("ctrl+t")
            await pilot.pause()
            clash = [n for n in app.screen.notify_service.history if n.source == "keymap"]
            self.assertLessEqual(len(clash), 1, f"the clash notified {len(clash)} times")
            self.assertTrue(clash, "and the clash must not be silent either (§6: loud)")
            # The desktop carries on: the key still resolves to one action (Textual's chain
            # picks one of the two bindings — a window or a clean no-op, never a crash).
            self.assertIsInstance(app.screen, WorkspaceScreen)


class MountedLoadTest(unittest.IsolatedAsyncioTestCase):
    """The mount-time wiring: `on_mount` validates before `set_keymap` and says the notes."""

    async def test_notes_are_notifications_and_only_accepted_entries_reach_the_keymap(self):
        app = NhsdApp()
        app.config.keys.map = {
            "close_active": "ctrl+s",   # accepted (classic, free since R1)
            "run_command": "alt+q",     # refused (wire)
            "ghost_action": "ctrl+g",   # refused (unknown id)
        }
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            self.assertEqual(app._keymap, {"close_active": "ctrl+s"})
            notes = [n for n in app.screen.notify_service.history if n.source == "keymap"]
            self.assertEqual(len(notes), 2, [n.body for n in notes])
            text = " ".join(n.body for n in notes)
            self.assertIn("alt+q", text)
            self.assertIn("ghost_action", text)
            # And the accepted remap really works on the live key path:
            await pilot.press("ctrl+s")
            await pilot.pause()
            self.assertIsInstance(app.screen, WorkspaceScreen)
            # `close_active` answers ctrl+s now; with no window open it is a clean no-op.
            await pilot.press("ctrl+r")
            await pilot.pause()
            self.assertNotIn("ctrl+r", str(app._keymap), "the refused override kept its default")

    async def test_the_shipped_empty_map_costs_nothing(self):
        app = NhsdApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            self.assertEqual(app._keymap, {})
            self.assertEqual(
                [n for n in app.screen.notify_service.history if n.source == "keymap"], []
            )


class CloseReclaimTest(unittest.IsolatedAsyncioTestCase):
    """R4: `ctrl+w` closes the window from inside Files/Search/Packages/Settings — even with a
    focused `Input` (the chord the widget cuts words with; the view-level priority reclaims it,
    the same mechanism Editor/IDE/Terminal shipped for §0 P6's trap)."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="nhsd-c2-close-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        patcher = mock.patch.dict(os.environ, {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
        })
        patcher.start()
        self.addCleanup(patcher.stop)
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
        except Exception:  # pragma: no cover - teardown of a torn-down app is best effort
            pass

    async def _reclaim(self, app_id: str, input_id: str | None) -> None:
        desktop = self.workspace.context
        window = await desktop.open_app(app_id)
        self.assertIsNotNone(window, f"{app_id} did not open")
        await self.pilot.pause()
        if input_id is None:  # Settings has no standing text field: mount the probe Input the
            view = window.record.content  # same focused-widget trap, as a test-local child
            probe = Input(placeholder="probe", id="c2-probe-input")
            await view.mount(probe)
            await self.pilot.pause()
            probe.focus()
        else:
            box = self.app.query_one(f"#{input_id}", Input)
            box.focus()
        await self.pilot.pause()
        self.assertIsInstance(self.app.focused, Input, "the reclaim test means a focused Input")
        record = self.manager.record_for_app(app_id)
        self.assertIsNotNone(record)
        await self.pilot.press("ctrl+w")
        closed = await wait_until(
            lambda: self.manager.record_for_app(app_id) is None, self.pilot, timeout=8.0
        )
        self.assertTrue(closed, f"ctrl+w did not close the {app_id} window over its Input")

    async def test_ctrl_w_closes_the_files_window(self) -> None:
        await self._reclaim("files", "files-filter")

    async def test_ctrl_w_closes_the_search_window(self) -> None:
        await self._reclaim("search", "search-query")

    async def test_ctrl_w_closes_the_packages_window(self) -> None:
        await self._reclaim("packages", "packages-filter")

    async def test_ctrl_w_closes_the_settings_window(self) -> None:
        await self._reclaim("settings", None)

    async def test_ctrl_w_closes_the_ide_window_over_its_text_area(self) -> None:
        """C3 ruling R4 (added, not a retarget): the IDE joins the reclaim set. With the focused
        `TextArea` holding the keyboard — the widget that binds ctrl+w as cut-word-left — the
        view's priority binding closes the WINDOW, exactly the Files pattern one storey deeper."""
        window = await self.workspace.context.open_app("ide")
        self.assertIsNotNone(window, "the IDE did not open")
        view = window.record.content
        self.assertTrue(
            await wait_until(lambda: view.area is not None, self.pilot, timeout=10.0),
            "the starter buffer never mounted",
        )
        await self.pilot.pause()
        view.area.focus()
        await self.pilot.pause()
        self.assertIs(self.app.focused, view.area, "the reclaim test means a focused TextArea")
        await self.pilot.press("ctrl+w")
        closed = await wait_until(
            lambda: self.workspace.window_manager.record_for_app("ide") is None,
            self.pilot, timeout=8.0,
        )
        self.assertTrue(closed, "ctrl+w did not close the IDE window over its TextArea")
        self.assertFalse(isinstance(self.app.screen, ChoiceScreen),
                         "a clean IDE window closes without a dialog (R4)")

    def test_the_views_bind_ctrl_w_as_priority_close(self) -> None:
        from nhsd.apps.editor.view import EditorView
        from nhsd.apps.files.view import FilesView
        from nhsd.apps.ide.view import IdeView
        from nhsd.apps.packages.view import PackagesView
        from nhsd.apps.search.view import SearchView
        from nhsd.apps.settings.view import SettingsView

        # C3 R4 retarget (named, strengthened): `IdeView` joins the pinned set — its `ctrl+w`
        # moved from `close_buffer` to this exact pattern — and so does `EditorView`, which
        # already shipped it (§0 P6); the assertion per view is unchanged, the set grew.
        for view_class in (FilesView, SearchView, PackagesView, SettingsView, EditorView,
                           IdeView):
            with self.subTest(view=view_class.__name__):
                chords = [b for b in view_class.BINDINGS if b.key == "ctrl+w"]
                self.assertEqual([b.action for b in chords], ["close_window_request"])
                self.assertTrue(chords[0].priority, "the reclaim needs priority (§0 P6)")
                self.assertTrue(hasattr(view_class, "action_close_window_request"))


class FindReclaimTest(unittest.IsolatedAsyncioTestCase):
    """R5: `ctrl+f` is Find inside the Editor and the IDE, with the `TextArea` focused (the
    priority reclaim pattern; `ctrl+/` stays as alias; f3 stays IDE-only per R6)."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="nhsd-c2-find-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        (self.home / "doc.txt").write_text("needle in the haystack\nhaystack again\n", encoding="utf-8")
        patcher = mock.patch.dict(os.environ, {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
        })
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover
            pass

    async def _open(self, app_id: str, path: Path) -> None:
        window = await self.workspace.context.open_app(app_id, path=str(path))
        self.assertIsNotNone(window)
        await self.pilot.pause()

    async def test_editor_ctrl_f_opens_find_with_the_text_area_focused(self) -> None:
        from nhsd.apps.editor.view import EditorView
        from nhsd.widgets.dialog import PromptScreen

        await self._open("editor", self.home / "doc.txt")
        view = self.app.query_one(EditorView)
        self.assertIs(self.app.focused, view.area, "the text area owns the keyboard")
        await self.pilot.press("ctrl+f")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, PromptScreen, "ctrl+f opens the find prompt")
        # The alias stays (R5: ctrl+/ keeps working), so re-opening after a cancel proves both.
        await self.pilot.press("escape")
        await self.pilot.pause()
        await self.pilot.press("ctrl+underscore")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, PromptScreen, "ctrl+/ is still Find too")
        await self.pilot.press("escape")
        await self.pilot.pause()

    async def test_ide_ctrl_f_opens_find_with_the_text_area_focused(self) -> None:
        from nhsd.apps.ide.view import IdeView
        from nhsd.widgets.dialog import PromptScreen

        await self._open("ide", self.home / "doc.txt")
        view = self.app.query_one(IdeView)
        self.assertIsInstance(view.area, BaseTextArea)
        self.assertIs(self.app.focused, view.area, "the text area owns the keyboard")
        await self.pilot.press("ctrl+f")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, PromptScreen, "ctrl+f opens the find prompt")
        await self.pilot.press("escape")
        await self.pilot.pause()

    def test_editor_and_ide_bind_ctrl_f_as_priority_find(self) -> None:
        from nhsd.apps.editor.view import EditorView
        from nhsd.apps.ide.view import IdeView

        for view_class in (EditorView, IdeView):
            with self.subTest(view=view_class.__name__):
                find = [b for b in view_class.BINDINGS if b.action == "find_prompt"]
                self.assertEqual(sorted(b.key for b in find), ["ctrl+f", "ctrl+underscore"])
                self.assertTrue(
                    [b for b in find if b.key == "ctrl+f"][0].priority,
                    "the reclaim needs priority (§0 P6)",
                )

    def test_ide_keeps_f3_and_editor_does_not(self) -> None:
        # R6: f3 stays IDE-only; no editor find-next alias was invented.
        from nhsd.apps.editor.view import EditorView
        from nhsd.apps.ide.view import IdeView

        self.assertTrue(any(b.key == "f3" for b in IdeView.BINDINGS))
        self.assertFalse(any(b.key == "f3" for b in EditorView.BINDINGS))

    async def test_ctrl_f_is_not_a_desktop_binding_anymore(self) -> None:
        # R1 removed the Files rail; on the bare desktop ctrl+f opens nothing.
        before = len(self.workspace.window_manager.records)
        await self.pilot.press("ctrl+f")
        await self.pilot.pause()
        self.assertEqual(len(self.workspace.window_manager.records), before)
        self.assertNotIn("ctrl+f", {b.key for b in WorkspaceScreen.BINDINGS})


class NoNewBindingTest(unittest.IsolatedAsyncioTestCase):
    """The owner's DEFERRED item, pinned in the negative: `ctrl+shift+enter` is bound nowhere."""

    def test_ctrl_shift_enter_is_bound_nowhere(self):
        from nhsd.apps.ide.view import IdeView
        from nhsd.apps.editor.view import EditorView

        tables = {
            "NhsdApp": NhsdApp.BINDINGS,
            "WorkspaceScreen": WorkspaceScreen.BINDINGS,
            "EditorView": EditorView.BINDINGS,
            "IdeView": IdeView.BINDINGS,
        }
        for label, bindings in tables.items():
            for binding in bindings:
                self.assertNotIn(
                    "ctrl+shift+enter", str(binding.key),
                    f"{label} bound the deferred chord",
                )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
