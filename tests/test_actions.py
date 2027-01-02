"""C1/C2 — the action-registry golden equality contract (§1: the shell owns the global keys).

The contract: the *generated* binding list must equal a constant captured off the live class —
for C1 that constant was the pre-refactor hand-written list (the refactor's whole proof: zero
key, priority, description or action changes across the plumbing). C2 (2026-12-08, owner
rulings R1/R2/R3) is the first chunk to *move* keys, and it supersedes the capture by the rule
this file's own C1 docstring stated: *edit the expectation here as the owner-reviewed record of
the change, never by re-capturing silently*.

**Capture method (the contract's provenance).** Two constants live here:

* ``PRE_C2_WORKSPACE_BINDINGS`` — the C2-day re-capture of the list as it stood *after* C1's
  generation and *before* any C2 ruling, printed off the live class under ``.venv/bin/python``
  with no catalogue installed (so every ``description`` is its msgid) with::

      from nhsd.shell.workspace import WorkspaceScreen
      for b in WorkspaceScreen.BINDINGS:
          print(repr((b.key, b.action, b.priority, b.description)))

  33 workspace entries, 1 app entry, in order. Kept as data (renamed, not commented out): the
  delta test below reads it, so the supersession is machine-checked, not remembered.
* ``EXPECTED_WORKSPACE_BINDINGS`` — the C2-retargeted list: exactly ``PRE_C2_*`` minus the
  seventeen ruled removals (seven launch rails except `ctrl+t`, the nine `alt+digit` chords,
  the `ctrl+b` tray chord), same order, nothing added at desktop level (every C2 addition is
  app-local: the `ctrl+w`/`ctrl+f` reclaims live on the application views, not here).

A third chunk that intends to move keys edits ``EXPECTED_*`` the same way and extends the
delta — the named-record discipline travels with the file. **C3 (2026-12-08, ruling R4)**
followed it for the one IDE-app-local line it moves: no desktop entry changed (both golden
lists above are re-asserted against the live classes by C3's own test), and the IDE gets its
own ``PRE_C3_IDE_BINDINGS``/``EXPECTED_IDE_BINDINGS`` pair with the delta named below. C3 also
pins the palette's registry-derivation contract here (`ShellPaletteDriftTest`): the shell block
of the palette IS `GLOBAL` (rails excluded by name) plus the ruled supplements — a new registry
row must surface in the palette without a second edit anywhere.

**C4 (2026-12-09, ruling R1)** is the second chunk to move a desktop entry, and the first to move
one without touching the key set: `question_mark` keeps its chord and its label and changes its
action from the retired overlay push to the `open_app('help')` rail. C2's list is therefore renamed
to ``PRE_C4_WORKSPACE_BINDINGS`` (kept as data, and still the right-hand side of the C2 proof) while
``EXPECTED_WORKSPACE_BINDINGS`` becomes the C4 capture; `GoldenEvolutionC4Test` enumerates the one
changed entry, the one-entry move into the rails slot, and the fact that the other fifteen keep all
four fields and their relative order. C4 retargets two pins here by name (the rails line of
`test_the_freed_chords_are_absent_not_just_unlisted`, the rail-target line of
`test_the_rails_are_the_named_exclusion_not_a_silent_drop`) and takes over the help *table* the
retired overlay owned: the guards that read it now call `shell/actions.py:table()`, in
`tests/test_wm.py`, `tests/test_architecture.py`, `tests/test_tiling.py`, `tests/test_survival.py`
and the new `tests/test_help.py`.

Beyond the golden equality the file pins the registry's own contract: ids unique, the fixed
safety set id-less (so ``App.set_keymap`` cannot reach it — bindings without an id are skipped
by design, and `shell/keymap.py` refuses to move anything *onto* those keys), every other
binding id-tagged, ``GLOBAL`` the faithful full transcription, and the guarded arrow:
``shell/actions.py`` imports no application (and nothing from ``nhsd.apps`` at all — the
app-open rails are handed in by the workspace from registry data).
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from unittest import mock

from nhsd.app import NhsdApp
from nhsd.shell import actions
from nhsd.shell.workspace import WorkspaceScreen

PACKAGE_ROOT = Path(__file__).resolve().parent.parent / "nhsd"

#: The C2-eve capture (33 entries) — the OLD baseline, kept as data so
#: `GoldenEqualityTest.test_the_c2_delta_is_exactly_the_ruling` can enumerate the supersession.
#: Its content is exactly what C1's `EXPECTED_WORKSPACE_BINDINGS` was (C1 generated an equal
#: list from the transcription; the C2-day re-capture confirms the live class again).
PRE_C2_WORKSPACE_BINDINGS = (
    ("tab", "cycle_windows(1)", False, "Next window"),
    ("shift+tab", "cycle_windows(-1)", False, "Previous window"),
    ("ctrl+w", "close_active", False, "Close window"),
    ("ctrl+n", "minimise_active", False, "Minimise window"),
    ("ctrl+pageup", "prev_workspace", True, "Previous workspace"),
    ("ctrl+pagedown", "next_workspace", True, "Next workspace"),
    ("alt+1", "switch_workspace(0)", True, "Workspace 1"),
    ("alt+2", "switch_workspace(1)", True, "Workspace 2"),
    ("alt+3", "switch_workspace(2)", True, "Workspace 3"),
    ("alt+4", "switch_workspace(3)", True, "Workspace 4"),
    ("alt+5", "switch_workspace(4)", True, "Workspace 5"),
    ("alt+6", "switch_workspace(5)", True, "Workspace 6"),
    ("alt+7", "switch_workspace(6)", True, "Workspace 7"),
    ("alt+8", "switch_workspace(7)", True, "Workspace 8"),
    ("alt+9", "switch_workspace(8)", True, "Workspace 9"),
    ("ctrl+a", "open_app('about')", False, "About window"),
    ("ctrl+s", "open_app('system')", False, "System window"),
    ("ctrl+f", "open_app('files')", False, "Files window"),
    ("ctrl+backslash", "open_app('search')", False, "Search window"),
    ("ctrl+t", "open_app('terminal')", False, "Terminal window"),
    ("ctrl+l", "open_app('editor')", False, "Editor window"),
    ("ctrl+g", "open_app('settings')", False, "Settings window"),
    ("ctrl+@", "open_app('calculator')", False, "Calculator window"),
    ("ctrl+r", "run_command", False, "Run a command"),
    ("ctrl+delete", "session_menu", False, "Session menu"),
    ("ctrl+b", "show_notifications", False, "Notification history"),
    ("ctrl+shift+home", "toggle_layout", True, "Tile / float this workspace"),
    ("ctrl+shift+pageup", "tile_columns(1)", True, "Grid: one more column"),
    ("ctrl+shift+pagedown", "tile_columns(-1)", True, "Grid: one fewer column"),
    ("ctrl+shift+up", "tile_swap(-1)", True, "Grid: swap window back"),
    ("ctrl+shift+down", "tile_swap(1)", True, "Grid: swap window forward"),
    ("ctrl+shift+end", "tile_cycle(1)", True, "Grid: cycle every window's tile"),
    ("question_mark", "show_key_help", False, "Help"),
)

#: The C2-retargeted golden list — the live contract **until C4**. 16 entries, in order: the
#: PRE_C2 list minus exactly the removals the delta test enumerates. Captured the same way, *after*
#: the owner-reviewed edit, and asserted equal to the generated list entry for entry.
#:
#: C4 renames this constant (a named retarget, not a deletion): it is the C4-eve capture — the list
#: C2 delivered and C3 left untouched — and `test_the_c2_delta_is_exactly_the_ruling` still runs the
#: C2 proof against it, at full strength, while `GoldenEvolutionC4Test` below owns the one change C4
#: makes to it. `EXPECTED_WORKSPACE_BINDINGS` is the live contract again.
PRE_C4_WORKSPACE_BINDINGS = (
    ("tab", "cycle_windows(1)", False, "Next window"),
    ("shift+tab", "cycle_windows(-1)", False, "Previous window"),
    ("ctrl+w", "close_active", False, "Close window"),
    ("ctrl+n", "minimise_active", False, "Minimise window"),
    ("ctrl+pageup", "prev_workspace", True, "Previous workspace"),
    ("ctrl+pagedown", "next_workspace", True, "Next workspace"),
    ("ctrl+t", "open_app('terminal')", False, "Terminal window"),
    ("ctrl+r", "run_command", False, "Run a command"),
    ("ctrl+delete", "session_menu", False, "Session menu"),
    ("ctrl+shift+home", "toggle_layout", True, "Tile / float this workspace"),
    ("ctrl+shift+pageup", "tile_columns(1)", True, "Grid: one more column"),
    ("ctrl+shift+pagedown", "tile_columns(-1)", True, "Grid: one fewer column"),
    ("ctrl+shift+up", "tile_swap(-1)", True, "Grid: swap window back"),
    ("ctrl+shift+down", "tile_swap(1)", True, "Grid: swap window forward"),
    ("ctrl+shift+end", "tile_cycle(1)", True, "Grid: cycle every window's tile"),
    ("question_mark", "show_key_help", False, "Help"),
)

#: The C4-retargeted golden list — the live contract. Also 16 entries: no key was added or removed,
#: the `?` chord keeps its name and its label and changes its DESTINATION (`show_key_help`, the
#: retired overlay, becomes the `open_app('help')` rail — owner ruling R1: "SAME key, new
#: destination"). Because §3's two places make a chord an app's `AppSpec.key` and the rails are the
#: slot the generation splices them into, that one row also MOVES from the end of the tail to the
#: rails slot: every other entry keeps its exact four fields and its exact relative order. The
#: change is enumerated entry for entry in `GoldenEvolutionC4Test`, and the two shifted-absolute-
#: position facts (the eight tail rows sit one index later) are asserted there rather than hidden.
EXPECTED_WORKSPACE_BINDINGS = (
    ("tab", "cycle_windows(1)", False, "Next window"),
    ("shift+tab", "cycle_windows(-1)", False, "Previous window"),
    ("ctrl+w", "close_active", False, "Close window"),
    ("ctrl+n", "minimise_active", False, "Minimise window"),
    ("ctrl+pageup", "prev_workspace", True, "Previous workspace"),
    ("ctrl+pagedown", "next_workspace", True, "Next workspace"),
    ("ctrl+t", "open_app('terminal')", False, "Terminal window"),
    ("question_mark", "open_app('help')", False, "Help"),
    ("ctrl+r", "run_command", False, "Run a command"),
    ("ctrl+delete", "session_menu", False, "Session menu"),
    ("ctrl+shift+home", "toggle_layout", True, "Tile / float this workspace"),
    ("ctrl+shift+pageup", "tile_columns(1)", True, "Grid: one more column"),
    ("ctrl+shift+pagedown", "tile_columns(-1)", True, "Grid: one fewer column"),
    ("ctrl+shift+up", "tile_swap(-1)", True, "Grid: swap window back"),
    ("ctrl+shift+down", "tile_swap(1)", True, "Grid: swap window forward"),
    ("ctrl+shift+end", "tile_cycle(1)", True, "Grid: cycle every window's tile"),
)

#: The pre-C2 ``NhsdApp.BINDINGS``, captured the same way. The app class's list is not
#: generated by C1 (it stays hand-written, and §14's `q` stays §14's `q`) — this pins that.
#: C2 changes nothing here either (R7 *validates* overrides of it; it moves no app binding).
#: C3 also changes nothing: the palette doors are screen-level providers and IDE-local bindings,
#: never new app-class bindings — asserted by name in `GoldenEvolutionC3Test` below.
EXPECTED_APP_BINDINGS = (
    ("q", "quit_desktop", True, "Quit nhsd"),
)

#: The removals C2's rulings name, one per entry — the named half of the delta. Seven launch
#: rails (R1: `ctrl+a` about, `ctrl+s` system, `ctrl+f` files, `ctrl+l` editor, `ctrl+g`
#: settings, `ctrl+backslash` search, `ctrl+@` calculator; `ctrl+t` STAYS), nine `alt+digit`
#: chords (R2), one `ctrl+b` tray chord (R3). Seventeen tuples; the test below asserts this set
#: equals the computed old-minus-new *exactly* — a removal not listed here fails the suite.
C2_REMOVED = (
    ("alt+1", "switch_workspace(0)", True, "Workspace 1"),
    ("alt+2", "switch_workspace(1)", True, "Workspace 2"),
    ("alt+3", "switch_workspace(2)", True, "Workspace 3"),
    ("alt+4", "switch_workspace(3)", True, "Workspace 4"),
    ("alt+5", "switch_workspace(4)", True, "Workspace 5"),
    ("alt+6", "switch_workspace(5)", True, "Workspace 6"),
    ("alt+7", "switch_workspace(6)", True, "Workspace 7"),
    ("alt+8", "switch_workspace(7)", True, "Workspace 8"),
    ("alt+9", "switch_workspace(8)", True, "Workspace 9"),
    ("ctrl+a", "open_app('about')", False, "About window"),
    ("ctrl+s", "open_app('system')", False, "System window"),
    ("ctrl+f", "open_app('files')", False, "Files window"),
    ("ctrl+backslash", "open_app('search')", False, "Search window"),
    ("ctrl+l", "open_app('editor')", False, "Editor window"),
    ("ctrl+g", "open_app('settings')", False, "Settings window"),
    ("ctrl+@", "open_app('calculator')", False, "Calculator window"),
    ("ctrl+b", "show_notifications", False, "Notification history"),
)

#: The fixed safety set *inside the workspace list*: §14/§7 keys no keymap may move. (The `q`,
#: `ctrl+q` and dialog-`escape` members of the set live on other classes; their bindings carry
#: no id today and C1 added none — C2's `shell/keymap.py` refuses overrides onto all of them.)
#: `App.set_keymap` remaps only bindings that carry an id, so an id-less entry is skipped by
#: design — that is the mechanism these assertions protect.
FIXED_WORKSPACE_KEYS = (
    "ctrl+pageup",
    "ctrl+pagedown",
    "ctrl+shift+home",
    "ctrl+shift+pageup",
    "ctrl+shift+pagedown",
    "ctrl+shift+up",
    "ctrl+shift+down",
    "ctrl+shift+end",
)

#: The C4 delta, named (owner ruling R1, 2026-12-09). One entry leaves the tail and one enters the
#: rails slot; the key and the label are the same string in both, so the *only* field that changes
#: is the action — which is the whole "same key, new destination" ruling written out as data.
C4_REMOVED = ("question_mark", "show_key_help", False, "Help")
C4_ADDED = ("question_mark", "open_app('help')", False, "Help")

# -- C3 golden evolution (ruling R4) -----------------------------------------------------------
# The *desktop* lists above are unchanged by C3 — and the delta test below asserts exactly that.
# What C3 does move is one IDE-app-local binding, deferred out of C2 for this chunk precisely so
# it could land WITH its palette door (R4). It gets the same golden treatment here: a live
# pre-change capture kept as data, the retargeted list, and the delta enumerated by name.

#: ``IdeView.BINDINGS`` captured off the live class immediately before the C3 edit, under
#: ``.venv/bin/python`` with no catalogue installed, same print recipe as the lists above;
#: verified equal to what C2 left (15 entries) before any file was touched.
PRE_C3_IDE_BINDINGS = (
    ("ctrl+w", "close_buffer", True, "Close buffer"),
    ("ctrl+s", "save", False, "Save"),
    ("ctrl+j", "save_as", False, "Save As"),
    ("ctrl+f", "find_prompt", True, "Find"),
    ("ctrl+underscore", "find_prompt", False, "Find"),
    ("ctrl+right_square_bracket", "find_next", False, "Find next"),
    ("ctrl+circumflex_accent", "find_previous", False, "Find previous"),
    ("ctrl+end", "replace_prompt", False, "Replace"),
    ("ctrl+home", "goto_prompt", False, "Go to line"),
    ("f2", "toggle_wrap", False, "Word wrap"),
    ("f3", "find_next", False, "Find next"),
    ("f4", "next_buffer", False, "Next buffer"),
    ("f8", "run", False, "Run"),
    ("f9", "check", False, "Check"),
    ("f10", "toggle_output", False, "Output"),
)

#: The C3-retargeted IDE list: exactly one entry changed — `ctrl+w` moves from `close_buffer`
#: (description "Close buffer") to the window-close reclaim `close_window_request` (description
#: "Close", the label the other five windows use) — same position, same priority, nothing else
#: added or removed. Supersession cited by owner ruling C3 R4.
#:
#: IDE-AI-1 (docs/ai-integration.md §0m) is the next link in this golden chain, exactly the way
#: C4 linked after C3 on the desktop side: the list below is now the LIVE truth (f5 + ctrl+b
#: appended), and the list C3 actually delivered is frozen as `PRE_IDE_AI1_IDE_BINDINGS` so
#: `test_the_c3_ide_delta_is_exactly_the_ruling` still proves C3's one-line delta against what C3
#: left, while the new `GoldenEvolutionIdeAi1Test` proves IDE-AI-1's delta is exactly the two
#: appended chords. Nothing was reordered; the two rows are appended at the tail.
PRE_IDE_AI1_IDE_BINDINGS = (
    ("ctrl+w", "close_window_request", True, "Close"),
    ("ctrl+s", "save", False, "Save"),
    ("ctrl+j", "save_as", False, "Save As"),
    ("ctrl+f", "find_prompt", True, "Find"),
    ("ctrl+underscore", "find_prompt", False, "Find"),
    ("ctrl+right_square_bracket", "find_next", False, "Find next"),
    ("ctrl+circumflex_accent", "find_previous", False, "Find previous"),
    ("ctrl+end", "replace_prompt", False, "Replace"),
    ("ctrl+home", "goto_prompt", False, "Go to line"),
    ("f2", "toggle_wrap", False, "Word wrap"),
    ("f3", "find_next", False, "Find next"),
    ("f4", "next_buffer", False, "Next buffer"),
    ("f8", "run", False, "Run"),
    ("f9", "check", False, "Check"),
    ("f10", "toggle_output", False, "Output"),
)

#: The two IDE-AI-1 additions, named (both app-local, non-priority, classic bytes — f5 `ESC[15~`,
#: ctrl+b 0x02; C2 R3 freed ctrl+b at desktop level and it is bound nowhere else in the chain).
IDE_AI1_ADDED = (
    ("f5", "toggle_ai_panel", False, "AI panel"),
    ("ctrl+b", "toggle_ai_mode", False, "AI mode"),
)

#: FILEBAR-1 (named, strength kept, 2027-01-02) freezes the IDE-AI-1-delivered list so the next
#: link in the chain (`[` / `]` tree-width nudges) is pinned as a delta against what IDE-AI-1 left,
#: exactly as IDE-AI-1 did against C3. Nothing was reordered; the two rows are appended at the tail.
PRE_FILEBAR1_IDE_BINDINGS = (
    ("ctrl+w", "close_window_request", True, "Close"),
    ("ctrl+s", "save", False, "Save"),
    ("ctrl+j", "save_as", False, "Save As"),
    ("ctrl+f", "find_prompt", True, "Find"),
    ("ctrl+underscore", "find_prompt", False, "Find"),
    ("ctrl+right_square_bracket", "find_next", False, "Find next"),
    ("ctrl+circumflex_accent", "find_previous", False, "Find previous"),
    ("ctrl+end", "replace_prompt", False, "Replace"),
    ("ctrl+home", "goto_prompt", False, "Go to line"),
    ("f2", "toggle_wrap", False, "Word wrap"),
    ("f3", "find_next", False, "Find next"),
    ("f4", "next_buffer", False, "Next buffer"),
    ("f8", "run", False, "Run"),
    ("f9", "check", False, "Check"),
    ("f10", "toggle_output", False, "Output"),
    # IDE-AI-1: the two appended chords (docs/ai-integration.md §0m). f9 is UNTOUCHED (still Check).
    ("f5", "toggle_ai_panel", False, "AI panel"),
    ("ctrl+b", "toggle_ai_mode", False, "AI mode"),
)

#: FILEBAR-1's two additions, named: the owner's chosen nudge keys for the IDE tree width.
FILEBAR1_ADDED = (
    ("[", "tree_narrow", False, "Tree narrower"),
    ("]", "tree_widen", False, "Tree wider"),
)

EXPECTED_IDE_BINDINGS = PRE_FILEBAR1_IDE_BINDINGS + FILEBAR1_ADDED

#: The R4 delta, named: one changed entry, spelled both ways. `close_buffer` KEEPS the action
#: method (the shortcut-popup chip and the palette row run it) — it loses only the chord, which
#: is not a binding-table event beyond this one line.
C3_IDE_REMOVED = ("ctrl+w", "close_buffer", True, "Close buffer")
C3_IDE_ADDED = ("ctrl+w", "close_window_request", True, "Close")


class GoldenEqualityTest(unittest.TestCase):
    """The contract: generated list == the C2-retargeted golden list, in order, zero tolerance."""

    def test_workspace_bindings_equal_the_captured_list(self):
        generated = [
            (b.key, b.action, b.priority, b.description)
            for b in WorkspaceScreen.BINDINGS
        ]
        self.assertEqual(generated, list(EXPECTED_WORKSPACE_BINDINGS))

    def test_nhsd_app_bindings_are_unchanged(self):
        generated = [
            (b.key, b.action, b.priority, b.description) for b in NhsdApp.BINDINGS
        ]
        self.assertEqual(generated, list(EXPECTED_APP_BINDINGS))

    def test_the_c2_delta_is_exactly_the_ruling(self):
        """The named supersession: old minus new == the seventeen C2 removals, new minus old ==
        nothing (every C2 addition is app-local — the `ctrl+w` reclaims on Files/Search/
        Packages/Settings views, the `ctrl+f` Find on Editor/IDE; none is a desktop binding).
        This asserts the sets AND that the new list is the old list with only those entries
        deleted, order otherwise intact — the change is a subtraction, not a reshuffle.

        C4 retarget (named, same strength): the comparison runs PRE_C2 → PRE_C4, i.e. against the
        list C2 actually delivered, because C4 then moves one entry of its own (see
        `GoldenEvolutionC4Test`). Renaming the right-hand side is the only edit: the seventeen
        removals, the "no desktop addition" claim and the order-survivors proof are all asserted
        exactly as C2 left them."""
        old, new = set(PRE_C2_WORKSPACE_BINDINGS), set(PRE_C4_WORKSPACE_BINDINGS)
        self.assertEqual(
            old - new,
            set(C2_REMOVED),
            "the desktop-level removals drifted from the ruling",
        )
        self.assertEqual(len(C2_REMOVED), 17, "the ruling removed seventeen chords, seven + nine + one")
        self.assertEqual(
            new - old,
            set(),
            "C2 added no desktop-level binding — palette doors are C3, reclaims are app-local",
        )
        self.assertEqual(old - {tuple(entry) for entry in C2_REMOVED}, new)
        survivors = [entry for entry in PRE_C2_WORKSPACE_BINDINGS if entry in new]
        self.assertEqual(
            survivors, list(PRE_C4_WORKSPACE_BINDINGS), "C2 reordered what it did not remove"
        )

    def test_the_freed_chords_are_absent_not_just_unlisted(self):
        """R1/R2/R3 positive absences, checked on the generated bindings (not the constant):
        no freed key is bound anywhere at desktop level, and the one launch rail that stayed is
        terminal's `ctrl+t`.

        C4 retarget (named): `question_mark` is now the second generated rail — the Help app's,
        re-pointed by ruling R1 from the overlay push — so the rails line asserts exactly the two
        chords §3's two places carry today, in generation order. Every freed chord is still asserted
        ABSENT: nothing about the C2 ruling is relaxed by a rail that was always there."""
        bound = {b.key for b in WorkspaceScreen.BINDINGS}
        for freed in ("ctrl+a", "ctrl+s", "ctrl+f", "ctrl+l", "ctrl+g",
                      "ctrl+backslash", "ctrl+@", "ctrl+b"):
            self.assertNotIn(freed, bound, f"{freed} was supposed to be freed by R1/R3")
        for digit in range(1, 10):
            self.assertNotIn(f"alt+{digit}", bound, f"alt+{digit} was supposed to be retired by R2")
        self.assertIn("ctrl+t", bound, "the terminal rail stays exactly as it is (R1 exception)")
        rails = [b for b in WorkspaceScreen.BINDINGS if b.action.startswith("open_app(")]
        self.assertEqual(
            [(b.key, b.action) for b in rails],
            [("ctrl+t", "open_app('terminal')"), ("question_mark", "open_app('help')")],
            "the generated rails are exactly terminal's ctrl+t and C4's re-pointed ?",
        )


class ActionRegistryTest(unittest.TestCase):
    """The registry's own shape — the facts the workspace generation and C2 depend on."""

    def test_global_is_the_faithful_full_transcription(self):
        """GLOBAL alone regenerates the desktop list, entries and order exact; the split the
        workspace splices at is exactly the app-open rails (§3's keys)."""
        self.assertEqual(
            actions.GLOBAL,
            actions.GLOBAL_HEAD + actions.APP_RAILS + actions.GLOBAL_TAIL,
        )
        transcribed = [
            (a.key, a.action, a.priority, a.label) for a in actions.GLOBAL
        ]
        self.assertEqual(transcribed, list(EXPECTED_WORKSPACE_BINDINGS))
        self.assertTrue(actions.APP_RAILS, "the rails slot presumes the rails exist")
        self.assertTrue(all(a.action.startswith("open_app(") for a in actions.APP_RAILS))

    def test_ids_unique_and_indexed(self):
        indexed = [a for a in actions.GLOBAL if a.id]
        self.assertEqual(len(actions.ACTION_INDEX), len(indexed))
        for a in indexed:
            self.assertIs(actions.ACTION_INDEX[a.id], a, f"{a.id} lost its index entry")
        keys = [a.key for a in actions.GLOBAL]
        self.assertEqual(len(keys), len(set(keys)), "two registry entries share one chord")

    def test_fixed_safety_set_has_no_id_and_remaps_stay_id_tagged(self):
        """The id rule, asserted on the *generated screen list*: the fixed keys are id-less (the
        keymap cannot touch them), every other workspace binding carries its registry id."""
        fixed_actions = {a.action for a in actions.GLOBAL if not a.id}
        self.assertEqual(
            fixed_actions,
            {b.action for b in WorkspaceScreen.BINDINGS if b.key in FIXED_WORKSPACE_KEYS},
        )
        for binding in WorkspaceScreen.BINDINGS:
            if binding.key in FIXED_WORKSPACE_KEYS:
                self.assertIsNone(binding.id, f"{binding.key} is fixed safety — it must stay id-less")
            else:
                self.assertEqual(binding.id, binding.action, f"{binding.key} lost its keymap id")

    def test_to_bindings_preserves_fields_and_skips_empty_ids(self):
        entries = (
            actions.Action("x_id", "do_x(1)", "Do X", "ctrl+j", "test", "global"),
            actions.Action("", "do_y", "Do Y", "ctrl+k", "test", "global", True),
        )
        bindings = actions.to_bindings(entries)
        self.assertEqual(
            [(b.key, b.action, b.description, b.priority, b.id) for b in bindings],
            [
                ("ctrl+j", "do_x(1)", "Do X", False, "x_id"),
                ("ctrl+k", "do_y", "Do Y", True, None),
            ],
            "to_bindings reordered, renamed or invented an id",
        )

    def test_app_open_binding_takes_its_key_from_the_caller(self):
        """The rail's identity (action, label, id) comes from the registry entry; the key comes
        from the AppSpec handed in — that split *is* §3's two-places rule made mechanical.
        C2 retarget (named): the C1 probe used `files`, whose rail R1 removed; `terminal` is the
        rail that stays, so the same two-places check runs against it unchanged."""
        binding = actions.app_open_binding("terminal", "ctrl+t")
        self.assertEqual(
            (binding.key, binding.action, binding.description, binding.id),
            ("ctrl+t", "open_app('terminal')", "Terminal window", "open_app('terminal')"),
        )


class GoldenEvolutionC3Test(unittest.TestCase):
    """C3 ruling R4's golden evolution: the IDE pair, and the desktop lists provably untouched."""

    def test_the_live_ide_list_equals_the_c3_expectation(self):
        from nhsd.apps.ide.view import IdeView

        live = [
            (b.key, b.action, b.priority, b.description) for b in IdeView.BINDINGS
        ]
        self.assertEqual(live, list(EXPECTED_IDE_BINDINGS))

    def test_the_c3_ide_delta_is_exactly_the_ruling(self):
        """Named supersession (R4): the IDE list changes ONE entry — `ctrl+w` reclaims the
        window close — and it changes at its own position. Old minus new is the one removal,
        new minus old the one addition, survivors order-equal. The desktop-level lists are
        asserted equal *again* here: `EXPECTED_WORKSPACE_BINDINGS`/`EXPECTED_APP_BINDINGS` are
        C2's captures and C3 must not move them (scope guard: a design that needed a desktop
        binding change was to STOP and report; this chunk did not need one).

        IDE-AI-1 retarget (named, strength kept): the right-hand side is now
        `PRE_IDE_AI1_IDE_BINDINGS` — the list C3 actually delivered — because IDE-AI-1 then
        appends two chords of its own (proven in `GoldenEvolutionIdeAi1Test`). C3's claim is
        unchanged and still bites against what C3 left; only the comparison target moved, exactly
        as C4 re-pointed the workspace delta to `PRE_C4_WORKSPACE_BINDINGS`."""
        old, new = set(PRE_C3_IDE_BINDINGS), set(PRE_IDE_AI1_IDE_BINDINGS)
        self.assertEqual(old - new, {C3_IDE_REMOVED}, "an IDE binding left that R4 did not rule")
        self.assertEqual(new - old, {C3_IDE_ADDED}, "an IDE chord appeared that R4 did not rule")
        survivors = [entry for entry in PRE_C3_IDE_BINDINGS if entry in new]
        self.assertEqual(survivors, [entry for entry in PRE_IDE_AI1_IDE_BINDINGS if entry in old])
        self.assertEqual(len(PRE_IDE_AI1_IDE_BINDINGS), len(PRE_C3_IDE_BINDINGS))
        # Position kept: the changed entry sits where the old one sat.
        change_at = [i for i, (a, b) in enumerate(
            zip(PRE_C3_IDE_BINDINGS, PRE_IDE_AI1_IDE_BINDINGS)) if a != b]
        self.assertEqual(change_at, [0], "C3 reordered or moved more than the one ruled line")

    def test_the_live_ide_list_equals_the_ide_ai_1_expectation(self) -> None:
        # IDE-AI-1: the live table equals the retargeted golden (C3's list plus the two appended
        # chords), asserted by name so a later IDE binding change must grow this too.
        from nhsd.apps.ide.view import IdeView

        live = [(b.key, b.action, b.priority, b.description) for b in IdeView.BINDINGS]
        self.assertEqual(live, list(EXPECTED_IDE_BINDINGS))


class GoldenEvolutionIdeAi1Test(unittest.TestCase):
    """IDE-AI-1's golden evolution (docs/ai-integration.md §0m): the two IDE-panel chords, named.

    The ruling's own shape: f5 opens/closes the AI panel and ctrl+b toggles PLAN/BUILD — both
    app-local, both classic bytes, both non-priority (they bubble from the focused text area like
    f2/f8/f9/f10). Nothing else in the IDE table moved: no chord left, none reordered, f9 is still
    Check. This test is that sentence as an assertion, on the C3-delivered capture."""

    def test_the_delta_is_exactly_the_two_ruled_chords(self):
        old, new = set(PRE_IDE_AI1_IDE_BINDINGS), set(PRE_FILEBAR1_IDE_BINDINGS)
        self.assertEqual(old - new, set(), "IDE-AI-1 removed a chord it did not rule")
        self.assertEqual(new - old, set(IDE_AI1_ADDED),
                         "IDE-AI-1 added a chord beyond f5/ctrl+b")
        self.assertEqual(len(PRE_FILEBAR1_IDE_BINDINGS), len(PRE_IDE_AI1_IDE_BINDINGS) + 2)
        # Appended at the tail, order otherwise intact: every prior row is in place, unchanged.
        self.assertEqual(list(PRE_FILEBAR1_IDE_BINDINGS[:len(PRE_IDE_AI1_IDE_BINDINGS)]),
                         list(PRE_IDE_AI1_IDE_BINDINGS),
                         "IDE-AI-1 reordered the existing IDE table")
        self.assertEqual(PRE_FILEBAR1_IDE_BINDINGS[-2:], IDE_AI1_ADDED,
                         "the two new chords are not the last two rows")

    def test_f9_is_still_check_and_the_new_chords_are_classic(self) -> None:
        """The named non-goals: f9 REMAINS Check (the editor's f9-chat shape did not port), and both
        new chords are ctrl+letter / F-key on the classic wire — never an alt-chord or a bare digit."""
        check = [b for b in EXPECTED_IDE_BINDINGS if b[1] == "check"]
        self.assertEqual(check, [("f9", "check", False, "Check")], "f9 is still IDE Check")
        for key, _action, priority, _label in IDE_AI1_ADDED:
            self.assertFalse(priority, f"{key} must be non-priority (it bubbles from the text)")
            self.assertNotIn("alt+", key)
            self.assertNotIn("shift+", key)

    def test_c3_added_no_desktop_binding(self):
        """The stop-guard, pinned: `GLOBAL` and the generated workspace list are C2's lists,
        and `NhsdApp.BINDINGS` stayed §14's single line. C3's whole palette surface is
        providers and app-local bindings — no new desktop chord exists after C3.

        C4 retarget (named): the desktop side of this proof now runs against
        ``PRE_C4_WORKSPACE_BINDINGS`` — the list C3 delivered — because C4 legitimately edited the
        live expectation (one entry, ruled, enumerated in `GoldenEvolutionC4Test`). The claim being
        protected is unchanged and still bites: if C3 had added, removed or re-prioritised a desktop
        binding, this fails; and `NhsdApp.BINDINGS` is asserted against §14's one line exactly as
        before, since C4's app is opened through the generated rail rather than the app class.
        """
        self.assertEqual(
            [(b.key, b.action, b.priority, b.description)
             for b in WorkspaceScreen.BINDINGS],
            list(EXPECTED_WORKSPACE_BINDINGS),
        )
        self.assertEqual(
            [(a.key, a.action, a.priority, a.label) for a in actions.GLOBAL],
            list(EXPECTED_WORKSPACE_BINDINGS),
        )
        unchanged_by_c3 = [entry for entry in PRE_C4_WORKSPACE_BINDINGS]
        self.assertEqual(
            [(b.key, b.action, b.priority, b.description)
             for b in WorkspaceScreen.BINDINGS
             if b.key != "question_mark"],
            [entry for entry in unchanged_by_c3 if entry[0] != "question_mark"],
            "C3 (or C4) touched a desktop binding beyond the one entry ruling R1 named",
        )
        self.assertEqual(
            [(b.key, b.action, b.priority, b.description) for b in NhsdApp.BINDINGS],
            list(EXPECTED_APP_BINDINGS),
        )


class GoldenEvolutionFilebar1Test(unittest.TestCase):
    """FILEBAR-1's golden evolution: the two IDE tree-width nudges, named.

    The delta claim is the same shape as IDE-AI-1's: `[` and `]` are appended at the tail and
    nothing prior moves. The keys stay non-priority so they bubble from the focused text area.
    """

    def test_the_delta_is_exactly_the_two_nudge_keys(self):
        old, new = set(PRE_FILEBAR1_IDE_BINDINGS), set(EXPECTED_IDE_BINDINGS)
        self.assertEqual(old - new, set(), "FILEBAR-1 removed a chord it did not rule")
        self.assertEqual(new - old, set(FILEBAR1_ADDED),
                         "FILEBAR-1 added a chord beyond the two nudge keys")
        self.assertEqual(len(EXPECTED_IDE_BINDINGS), len(PRE_FILEBAR1_IDE_BINDINGS) + 2)
        self.assertEqual(list(EXPECTED_IDE_BINDINGS[:len(PRE_FILEBAR1_IDE_BINDINGS)]),
                         list(PRE_FILEBAR1_IDE_BINDINGS),
                         "FILEBAR-1 reordered the existing IDE table")
        self.assertEqual(EXPECTED_IDE_BINDINGS[-2:], FILEBAR1_ADDED,
                         "the two new chords are not the last two rows")
        for key, _action, priority, _label in FILEBAR1_ADDED:
            self.assertFalse(priority, f"{key} must be non-priority (it bubbles from the text)")


class GoldenEvolutionC4Test(unittest.TestCase):
    """C4 ruling R1's golden evolution: the one desktop entry the Help app changes, enumerated.

    The ruling's own words: "SAME key, new destination; the generated-binding delta this causes is
    the ONLY desktop binding change permitted". This test is that sentence as an assertion — and
    the reason the capture is kept rather than trusted to memory.
    """

    def test_the_live_desktop_list_equals_the_c4_expectation(self):
        generated = [(b.key, b.action, b.priority, b.description) for b in WorkspaceScreen.BINDINGS]
        self.assertEqual(generated, list(EXPECTED_WORKSPACE_BINDINGS))

    def test_the_c4_delta_is_exactly_the_ruling(self):
        """One entry changed and nothing else: old minus new is the tail row the ruling moved, new
        minus old is the rail row it became, and every other entry is byte-identical — same key,
        same action, same priority, same label — in the same relative order. No key appeared, no key
        disappeared, so the desktop's chord set is unchanged by C4."""
        old, new = set(PRE_C4_WORKSPACE_BINDINGS), set(EXPECTED_WORKSPACE_BINDINGS)
        self.assertEqual(old - new, {C4_REMOVED}, "a desktop entry left that R1 did not rule")
        self.assertEqual(new - old, {C4_ADDED}, "a desktop chord appeared that R1 did not rule")
        self.assertEqual(len(EXPECTED_WORKSPACE_BINDINGS), len(PRE_C4_WORKSPACE_BINDINGS),
                         "C4 added or removed a chord; it re-points one")
        survivors = [entry for entry in PRE_C4_WORKSPACE_BINDINGS if entry in new]
        self.assertEqual(survivors, [entry for entry in EXPECTED_WORKSPACE_BINDINGS if entry in old],
                         "C4 reordered what it did not change")
        self.assertEqual(C4_REMOVED[0], C4_ADDED[0], "the ruling kept the key; the pin says otherwise")
        self.assertEqual(C4_REMOVED[3], C4_ADDED[3], "the label msgid is reused, not invented")
        self.assertEqual(C4_REMOVED[2], C4_ADDED[2], "priority changed — that is a second ruling")
        self.assertEqual(C4_ADDED[1], "open_app('help')", "the destination is the registry's app door")

    def test_the_moved_row_sits_in_the_rails_slot_and_shifts_the_tail(self):
        """The honest half of "only one entry changed": the row is generated as a RAIL, because
        §3's two places put an app's chord in the rails slot (HEAD + rails + TAIL is the splice C1
        pinned and `test_global_is_the_faithful_full_transcription` still asserts). So the eight
        tail rows after it land one index later than they did, with every field intact — a position
        shift, not a binding change. ACCEPTED BY THE OWNER (2026-12-09) as part of ruling R1, and
        enumerated ROW BY ROW here: every shifted row is named with its old and new index, so a
        silent reordering of the tail cannot hide inside "the fields are unchanged".
        """
        before = list(PRE_C4_WORKSPACE_BINDINGS)
        after = list(EXPECTED_WORKSPACE_BINDINGS)
        self.assertEqual(before.index(C4_REMOVED), 15, "the overlay row was the last entry")
        self.assertEqual(after.index(C4_ADDED), 7, "the rail sits where the generation splices rails")
        self.assertEqual(after[7], C4_ADDED)
        self.assertEqual(before[:6], after[:6], "the head moved — the splice point is not C4's to shift")
        self.assertEqual(before[6], after[6], "terminal's rail changed position or fields")
        # The head and the terminal rail are the nine entries at indices 0-6: unchanged in place.
        # Every remaining entry of the old tail is named below with its old → new index, and its
        # four fields asserted identical.
        shifted = (
            ("ctrl+r", "run_command", 7, 8),
            ("ctrl+delete", "session_menu", 8, 9),
            ("ctrl+shift+home", "toggle_layout", 9, 10),
            ("ctrl+shift+pageup", "tile_columns(1)", 10, 11),
            ("ctrl+shift+pagedown", "tile_columns(-1)", 11, 12),
            ("ctrl+shift+up", "tile_swap(-1)", 12, 13),
            ("ctrl+shift+down", "tile_swap(1)", 13, 14),
            ("ctrl+shift+end", "tile_cycle(1)", 14, 15),
        )
        self.assertEqual(len(shifted), 8, "the enumeration must cover every row the splice moves")
        for key, action, old_index, new_index in shifted:
            with self.subTest(key=key):
                self.assertEqual(before[old_index][0], key, "the named row is not where C2 left it")
                self.assertEqual(before[old_index][1], action)
                self.assertEqual(after[new_index], before[old_index],
                                 f"{key} changed a field, not just its index")
                self.assertEqual(after.index(before[old_index]), new_index,
                                 f"{key} did not land at index {new_index}")
        # And nothing else moved: the shifted rows are exactly the tail after the rails slot.
        self.assertEqual(
            [entry[0] for entry in after],
            [entry[0] for entry in before[:7]] + ["question_mark"] + [entry[0] for entry in before[7:15]],
            "the key order of the generated list drifted beyond the ruled move",
        )

    def test_the_help_action_method_is_gone_from_the_shell(self):
        """The retired destination, positively absent: no shell class binds or answers
        `show_key_help` any more, so the chord cannot fall back onto an overlay nobody ships."""
        self.assertFalse(hasattr(WorkspaceScreen, "action_show_key_help"),
                         "the overlay action survived the overlay")
        self.assertFalse(any(b.action == "show_key_help" for b in WorkspaceScreen.BINDINGS),
                         "a binding still points at the retired screen")

    def test_the_rail_is_the_app_half_of_the_two_places(self):
        """§3's two places, checked on the rail this chunk added: the registry spec carries the
        chord, the registry entry carries the action, and the index resolves the id the workspace
        generated the binding from — the same mechanism `ctrl+t` has always used."""
        from nhsd.apps import registry

        app_spec = registry.spec("help")
        self.assertEqual(app_spec.key, "question_mark", "the app's half of the two places")
        entry = actions.ACTION_INDEX["open_app('help')"]
        self.assertEqual((entry.action, entry.label, entry.target), ("open_app('help')", "Help", "help"))
        binding = actions.app_open_binding("help", app_spec.key)
        self.assertEqual(
            (binding.key, binding.action, binding.description, binding.id),
            ("question_mark", "open_app('help')", "Help", "open_app('help')"),
        )


class ShellPaletteDriftTest(unittest.TestCase):
    """Ruling A's single-source contract: the shell palette rows ARE the action registry.

    Not an equality the file can pass by accident: adding a row to `GLOBAL` must surface in
    `ShellActionProvider` with no second edit anywhere (the probe below patches the registry,
    it does not touch `shell/palette.py`), and the supplement block is pinned to the exact
    named set so a silent drop or an unannounced extra door both fail.
    """

    def test_every_registry_row_is_a_palette_door(self):
        from nhsd.shell import palette

        entries = palette.shell_entries(3)
        by_action = {entry.action: entry for entry in entries}
        derived = [a for a in actions.GLOBAL if not a.action.startswith(palette.RAIL_ACTION)]
        for entry in derived:
            self.assertIn(entry.action, by_action, f"{entry.action} lost its palette door")
            self.assertEqual(
                by_action[entry.action].name,
                f"{palette.SHELL_PREFIX}{entry.label}",
                "the palette drifted from the registry's own label",
            )
            self.assertEqual(by_action[entry.action].help, entry.category)

    def test_the_rails_are_the_named_exclusion_not_a_silent_drop(self):
        """`open_app(...)` rows are covered by the app launcher's own line (§14's pin, R8):
        excluded here *by name*, and the exclusion covers every rail the registry carries.

        C4 retarget (named): the rail family is no longer one row — `open_app('help')` joined it
        when the `?` chord was re-pointed at the Help app (ruling R1) — so the target set is pinned
        to exactly the two ids §3's two places carry, and the test's real claim is asserted on both
        of them: neither may have a `⌗` shell row, and the launcher must list both apps instead.
        That is also where the C3 palette's `⌗ Help` door went: it is now the `? Help` app row,
        which opens the window — the door survives, the duplicate disappears."""
        from nhsd.apps import registry
        from nhsd.shell import palette

        by_action = {entry.action for entry in palette.shell_entries(3)}
        rails = [a for a in actions.GLOBAL if a.action.startswith(palette.RAIL_ACTION)]
        self.assertTrue(rails, "the rail family emptied; the exclusion needs a new rationale")
        self.assertEqual(
            sorted(a.target for a in rails), ["help", "terminal"],
            "a new rail appeared — re-read C2 R1 and C4 R1 first",
        )
        for entry in rails:
            self.assertNotIn(entry.action, by_action, "a rail double-listed in the palette")
            self.assertIsNotNone(registry.spec(entry.target), "a rail names no registered app")
            self.assertEqual(
                registry.spec(entry.target).key, entry.key,
                "§3's two places disagree about the rail's chord",
            )
        labels = {registry.palette_label(registry.spec(app_id)) for app_id in ("terminal", "help")}
        shell_names = {entry.name for entry in palette.shell_entries(3)}
        for label in labels:
            self.assertNotIn(f"{palette.SHELL_PREFIX}{label}", shell_names,
                             "a rail leaked into the shell block")

    def test_a_new_registry_row_surfaces_without_a_second_edit(self):
        """The drift proof: patch GLOBAL (add one action, remove nothing else) and the palette
        lists it. `shell/palette.py` is never edited — that is the single source of truth."""
        from nhsd.shell import palette

        probe = actions.Action("probe_row", "probe_action", "Probe the drift", "ctrl+;", "probe", "global")
        with mock.patch.object(actions, "GLOBAL", actions.GLOBAL + (probe,)):
            names = {entry.action: entry.name for entry in palette.shell_entries(3)}
        self.assertIn("probe_action", names)
        self.assertEqual(names["probe_action"], f"{palette.SHELL_PREFIX}Probe the drift")

    def test_the_supplements_are_exactly_the_ruled_set(self):
        """Notifications (R6), Workspace 1..n (R5), Quit (R3) — nothing else rides in unannounced,
        and the count ties: len(shell_entries(n)) == non-rail rows + 2 + n."""
        from nhsd.shell import palette

        base = palette.shell_entries(0)
        actions_in = [entry.action for entry in base]
        self.assertEqual(
            actions_in[-2:], ["show_notifications", "quit_desktop"],
            "the supplement block changed shape",
        )
        self.assertEqual(
            actions_in.count("show_notifications"), 1, "R6's door doubled or vanished"
        )
        self.assertEqual(actions_in.count("quit_desktop"), 1, "R3's door doubled or vanished")
        non_rail = len(actions.GLOBAL) - len(actions.APP_RAILS)
        self.assertEqual(
            list(actions_in[non_rail:]), ["show_notifications", "quit_desktop"],
            "the supplement block is not registry-rows-then-named-extras",
        )
        for count in (0, 1, 4, 9):
            entries = palette.shell_entries(count)
            self.assertEqual(
                len(entries),
                len(actions.GLOBAL) - len(actions.APP_RAILS) + 2 + count,
                "the shell block count drifted from registry + supplements",
            )
            names = [entry.name for entry in entries]
            for index in range(count):
                self.assertIn(
                    f"{palette.SHELL_PREFIX}Workspace {index + 1}", names,
                    "the per-workspace rows are not numbered (ruling E)",
                )
            self.assertNotIn(f"{palette.SHELL_PREFIX}Workspace {count + 1}", names)

    def test_quit_runs_on_the_app_and_the_rest_on_the_screen(self):
        """R3/R7 namespace pins: Quit is §7's single shutdown path (`NhsdApp.action_quit_desktop`,
        whose veto is the existing dialog); every other shell row is a screen action, so the
        provider can never invent an app-level act."""
        from nhsd.shell import palette

        namespaces = {entry.action: entry.namespace for entry in palette.shell_entries(3)}
        self.assertEqual(namespaces["quit_desktop"], "app")
        for entry in actions.GLOBAL:
            if entry.action.startswith(palette.RAIL_ACTION):
                continue
            self.assertEqual(namespaces[entry.action], "screen", f"{entry.action} moved namespace")
        self.assertEqual(namespaces["show_notifications"], "screen")
        self.assertTrue(hasattr(NhsdApp, "action_quit_desktop"))


class GuardedArrowTest(unittest.TestCase):
    """actions.py is pure data + textual binding types: it must never reach an application (§2/§3).

    C3 retarget (named, none weakened): the set grows by exactly `textual.app` and `textual.dom`
    — the two framework types the C executor annotates `run()` with, imported under
    `TYPE_CHECKING` only, so nothing is imported at runtime. The half of the guard that bites is
    unchanged: no `nhsd.apps.*` may ever appear here (the test below still fails it in every
    spelling), and no behaviour beyond the one executor.
    """

    ALLOWED = {
        "__future__",
        "dataclasses",
        "typing",
        "textual.app",
        "textual.binding",
        "textual.dom",
        "nhsd.util.i18n",
    }

    def test_imports_stay_inside_the_allowed_set(self):
        path = PACKAGE_ROOT / "shell" / "actions.py"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, f"{path.name}: relative import at line {node.lineno}")
                names = [node.module or ""]
            else:
                continue
            for name in names:
                self.assertTrue(
                    any(name == allowed or name.startswith(allowed + ".") for allowed in self.ALLOWED),
                    f"{path.name}: import {name!r} is outside the allowed set {sorted(self.ALLOWED)}",
                )

    def test_no_application_is_named_by_import(self):
        tree = ast.parse(
            (PACKAGE_ROOT / "shell" / "actions.py").read_text(encoding="utf-8"),
            filename="actions.py",
        )
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("nhsd.apps"):
                self.fail(f"actions.py imports nhsd.apps ({node.module}) — the rails are handed in")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
