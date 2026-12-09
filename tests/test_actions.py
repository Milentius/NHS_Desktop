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

#: The C2-retargeted golden list — the live contract. 16 entries, in order: the PRE_C2 list
#: minus exactly the removals the delta test enumerates. Captured the same way, *after* the
#: owner-reviewed edit, and asserted equal to the generated list entry for entry.
EXPECTED_WORKSPACE_BINDINGS = (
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
EXPECTED_IDE_BINDINGS = (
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
        deleted, order otherwise intact — the change is a subtraction, not a reshuffle."""
        old, new = set(PRE_C2_WORKSPACE_BINDINGS), set(EXPECTED_WORKSPACE_BINDINGS)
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
            survivors, list(EXPECTED_WORKSPACE_BINDINGS), "C2 reordered what it did not remove"
        )

    def test_the_freed_chords_are_absent_not_just_unlisted(self):
        """R1/R2/R3 positive absences, checked on the generated bindings (not the constant):
        no freed key is bound anywhere at desktop level, and the one rail that stayed is
        terminal's `ctrl+t`."""
        bound = {b.key for b in WorkspaceScreen.BINDINGS}
        for freed in ("ctrl+a", "ctrl+s", "ctrl+f", "ctrl+l", "ctrl+g",
                      "ctrl+backslash", "ctrl+@", "ctrl+b"):
            self.assertNotIn(freed, bound, f"{freed} was supposed to be freed by R1/R3")
        for digit in range(1, 10):
            self.assertNotIn(f"alt+{digit}", bound, f"alt+{digit} was supposed to be retired by R2")
        self.assertIn("ctrl+t", bound, "the terminal rail stays exactly as it is (R1 exception)")
        rails = [b for b in WorkspaceScreen.BINDINGS if b.action.startswith("open_app(")]
        self.assertEqual([b.key for b in rails], ["ctrl+t"], "only the terminal rail was generated")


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
        binding change was to STOP and report; this chunk did not need one)."""
        old, new = set(PRE_C3_IDE_BINDINGS), set(EXPECTED_IDE_BINDINGS)
        self.assertEqual(old - new, {C3_IDE_REMOVED}, "an IDE binding left that R4 did not rule")
        self.assertEqual(new - old, {C3_IDE_ADDED}, "an IDE chord appeared that R4 did not rule")
        survivors = [entry for entry in PRE_C3_IDE_BINDINGS if entry in new]
        self.assertEqual(survivors, [entry for entry in EXPECTED_IDE_BINDINGS if entry in old])
        self.assertEqual(len(EXPECTED_IDE_BINDINGS), len(PRE_C3_IDE_BINDINGS))
        # Position kept: the changed entry sits where the old one sat.
        change_at = [i for i, (a, b) in enumerate(
            zip(PRE_C3_IDE_BINDINGS, EXPECTED_IDE_BINDINGS)) if a != b]
        self.assertEqual(change_at, [0], "C3 reordered or moved more than the one ruled line")

    def test_c3_added_no_desktop_binding(self):
        """The stop-guard, pinned: `GLOBAL` and the generated workspace list are C2's lists,
        and `NhsdApp.BINDINGS` stayed §14's single line. C3's whole palette surface is
        providers and app-local bindings — no new desktop chord exists after C3."""
        self.assertEqual(
            [(b.key, b.action, b.priority, b.description)
             for b in WorkspaceScreen.BINDINGS],
            list(EXPECTED_WORKSPACE_BINDINGS),
        )
        self.assertEqual(
            [(a.key, a.action, a.priority, a.label) for a in actions.GLOBAL],
            list(EXPECTED_WORKSPACE_BINDINGS),
        )
        self.assertEqual(
            [(b.key, b.action, b.priority, b.description) for b in NhsdApp.BINDINGS],
            list(EXPECTED_APP_BINDINGS),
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
        excluded here *by name*, and the exclusion covers every rail the registry carries."""
        from nhsd.shell import palette

        by_action = {entry.action for entry in palette.shell_entries(3)}
        rails = [a for a in actions.GLOBAL if a.action.startswith(palette.RAIL_ACTION)]
        self.assertTrue(rails, "the rail family emptied; the exclusion needs a new rationale")
        for entry in rails:
            self.assertNotIn(entry.action, by_action, "a rail double-listed in the palette")
            self.assertEqual(entry.target, "terminal", "a new rail appeared — re-read R1 first")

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
