"""Control Panel — the redesigned Settings app: categories, schema coverage, persistence.

The gate list, restated for the panel (and every §11 P6 gate from the old list screen stays):

* the UI still exposes exactly the settings that exist — now *partitioned* into categories, and
  the partition is pinned both ways: every schema field lands in exactly one category, and no
  category invents a field the schema does not carry (§6: one settings system);
* the panel opens on General, categories switch without losing the cursor, and the keys the
  window binds (f6, esc, digits) shadow no §14 desktop chord;
* the pane is a table: columns align at every width the WM can deliver, the grid glyph is a
  style choice that moves no cell, and the narrow pane keeps its State column at the edge (§2);
* the State column reads *origin*: empty for defaults, `*` for a non-default value that is one
  of the setting's included options (a flipped boolean, an enum word, a shipped theme), `-` for
  a user-authored value (typed numbers, paths, colours, or a theme answered from the user's
  themes directory — even one shadowing the default name), with `+` reserved and unused; the
  markers survive reopen and restart without any second store (§3);
* right-click on a `*`/`-` row asks through the house `ConfirmScreen` and resetting restores the
  default through the one apply path — clearing the marker and the saved override; right-click
  on a default, a header, or an unselected theme line is inert, and left-click still edits (§4);
* valid changes apply to the live config *and* persist (a fresh service load sees them: restart);
* invalid values are refused by the schema's own validator, change nothing, and corrupt nothing;
* live application is real where the tag says live (clock/sweep re-arm, theme switch, capability
  override); the theme picker selects *discovered* files and repaints without a restart;
* the editor's and IDE's own appearance sections persist, reach their windows, and never touch
  the desktop theme — the separation the redesign exists to prove;
* the AI category is present, honest, and carries real settings since §11 Phase B1: the provider
  rows (`ai.enabled`, `ai.base_url`, `ai.model`) live here with the consumer that earned them
  (`services/ai.py`, driven by the editor's `f9` panel). One real click on the model row opens a
  picker over the names **discovered from the endpoint** — verbatim, a bounded wait line while
  the probe runs, free text with a one-line reason when nothing answers — never a hardcoded
  list. Chunk AI-1 added `ai.protocol` (a two-word cycle, because the dialect is what the user
  says the endpoint speaks) and moved `ai.api_key` out of the panel's declared exemptions into a
  row: the token now reaches the wire on the OpenAI dialect, so §10's objection is gone — the
  coverage test pins the exemption set by equality, now at three members, and the desktop test
  proves both new rows edit and persist through the one apply path;
* nothing here writes JSON by hand — every write goes through `ConfigService.save()` (§6), into a
  throwaway `$HOME` (§9: tests never touch the user's config).
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from textual.app import App
from textual.keys import _character_to_key
from textual.widgets import ListView, OptionList, Static

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps.settings.categories import CATEGORIES, RESERVED_PANEL_FIELDS
from nhsd.apps.settings.view import (
    LIVE,
    NEW_LAUNCH,
    NEW_WINDOW,
    RESTART,
    ModelPickerScreen,
    PresetReviewScreen,
    SettingsView,
    SettingRow,
    build_rows,
)
from nhsd.services.config import ConfigService
from nhsd.services import ai as ai_service_module
from nhsd.services import presets as presets_service
from nhsd.services.ai import AiError, AiErrorKind, AiState, AiStatus
from nhsd.settings import (
    COLOR_SYSTEM_CHOICES,
    Config,
    SystemSettings,
    ThemeSettings,
    default_config,
)
from nhsd.widgets.dialog import ChoiceScreen, ConfirmScreen, PromptScreen
from nhsd.shell.workspace import WorkspaceScreen
from tests.helpers import wait_until


def isolated_env(root: Path, term: str = "xterm") -> dict[str, str]:
    return {
        "HOME": str(root),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CONFIG_DIRS": str(root / "etc" / "xdg"),
        "TERM": term,
        "COLORTERM": "",
    }


class SchemaDrivenRowsTest(unittest.TestCase):
    """The rows are the schema — adding a knob with a consumer adds a row, automatically (§6)."""

    def test_every_schema_field_has_a_row_and_each_section_a_header(self):
        entries = build_rows(default_config(), theme_names=("nhsd-night",))
        headers = [e.label for e in entries if e.row is None]
        cfg = default_config()
        fields = [
            f"{sf.name}.{f.name}"
            for sf in dataclasses.fields(Config)
            for f in dataclasses.fields(getattr(cfg, sf.name))
        ]
        self.assertEqual(
            sorted(e.row.section + "." + e.row.key for e in entries if e.row), sorted(fields)
        )
        self.assertEqual(
            len(headers), len(dataclasses.fields(Config)), "one group header per section (§6 grouping)"
        )

    def test_categories_partition_the_schema_exactly_once(self):
        """The coverage invariant: one category per setting, no orphans, no doubles — plus the
        panel's declared exemptions, each named in `RESERVED_PANEL_FIELDS` with a reason: a
        reserved schema field is persisted but not shown (§10 refuses a row for a knob with no
        row-worthy consumer UI — C1's `keys.map`, file-only until the keymap chunks, and the two
        dict fields after it; §11 B1's `ai.api_key` **left** this set in chunk AI-1, when the
        transport grew the consumer that sends it). The three sets are checked against each other
        so neither a silently-vanishing setting nor a growing exemption list is possible.
        """
        cfg = default_config()
        fields = {
            f"{sf.name}.{f.name}"
            for sf in dataclasses.fields(Config)
            for f in dataclasses.fields(getattr(cfg, sf.name))
        }
        listed = [ref for c in CATEGORIES for g in c.groups for ref in g.refs]
        self.assertEqual(len(listed), len(set(listed)), "a setting shown twice shows two answers")
        reserved = set(RESERVED_PANEL_FIELDS)
        self.assertFalse(set(listed) & reserved, "a field is both shown and reserved — pick one")
        self.assertEqual(set(listed) | reserved, fields,
                         "the categories, the reservations, and the schema must say the same set")
        # Specially-rendered keys (the theme picker) must be *inside* their category's refs —
        # a render hook is a presentation of a real row, never a second setting.
        rendered = {key for c in CATEGORIES for key in c.renders}
        self.assertTrue(rendered <= set(listed), f"renders name non-rows: {rendered - set(listed)}")

    def test_the_ai_category_carries_the_provider_rows_and_nothing_fake(self):
        """§11 Phase B1 supersedes the reserve: the AI pane is the provider rows now, in table
        order, with the reserved key held out and the placeholder lines stating what B1 does NOT
        wire (streaming, history, remote providers, the IDE panel). The old assertion — “holds no
        settings after the spelling move” — was written for a category nobody consumed yet; this
        is what it becomes, and every half of it reads real code: `services/ai.py` and the
        editor's f9 panel are the consumers, `RESERVED_PANEL_FIELDS` owns the key.
        §11 Phase B2 (folded Chunk A) joins its three real rows to the same table — the test
        was EXTENDED, not deleted, exactly the supersession rule above: `ai.num_predict` (both
        request bodies), `ai.inline_instruction` + `ai.inline_context_lines` (the editor's f5
        path), all LIVE, all with consumers in `services/ai.py` / `apps/editor/view.py`.
        Chunk AI-1 extends it a third time (2026-12-18): `ai.protocol` (the dialect selector
        `services/ai.py`'s `_is_openai` reads on every request) joins the Endpoint group, and
        `ai.api_key` **leaves the reserved exemption for a row** — the flip the exemption's own
        reason declared, earned the day the transport started sending the token. The pinned
        exemption set therefore shrinks by exactly that one named member; nothing joined.
        IDE-AI-1 extends it a fourth time (docs/ai-integration.md §0m): the IDE panel's two
        per-mode prompts (`ai.ide_plan_instruction`, `ai.ide_build_instruction`) join as one new
        group — the `apps/ide/view.py` panel is their consumer, read live per ask through
        `services/ai.py` — so the AI tab grows from eight rows to ten. The deferred-list line
        still names streaming/history/ide honestly: streaming and history stay deferred, and the
        IDE is now a wired surface the placeholder describes rather than a phase still to come."""
        ai = next(c for c in CATEGORIES if c.id == "ai")
        self.assertEqual(
            tuple(ref for g in ai.groups for ref in g.refs),
            ("ai.enabled", "ai.num_predict", "ai.base_url", "ai.protocol", "ai.model",
             "ai.api_key", "ai.inline_instruction", "ai.inline_context_lines",
             "ai.ide_plan_instruction", "ai.ide_build_instruction"),
            "the AI tab carries exactly the rows its consumer honours",
        )
        self.assertEqual(ai.renders, ())
        self.assertTrue(ai.placeholder, "the pane still states what B1 defers, honestly")
        text = " ".join(ai.placeholder).lower()
        self.assertTrue("streaming" in text and "history" in text and "ide" in text,
                        f"the deferred list drifted: {ai.placeholder}")
        cfg = default_config()
        self.assertTrue(hasattr(cfg, "ai"), "B1 revived the section with its consumer")
        self.assertFalse(cfg.ai.enabled, "…and it ships off: no network on a fresh box")
        # The token is real in the schema AND in the panel now: AI-1 gave it a consumer.
        self.assertIn("api_key", {f.name for f in dataclasses.fields(cfg.ai)})
        self.assertEqual(
            set(RESERVED_PANEL_FIELDS), {"keys.map", "window.sizes", "bashrc.overrides"},
            "the exemption list is exactly the fields with no row-worthy consumer UI — C1's "
            "file-only keymap, W1's file-only per-app sizes and BM3's file-only saved presets. "
            "AI-1 removed `ai.api_key` from this set (the flip B1's reason anticipated: the "
            "transport now sends it), and added nothing, so the list shrank by exactly one named "
            "member — pinned by equality as it grew in C1, W1 and BM3, so it can neither drift "
            "nor multiply (§10)",
        )
        for ref in ("ai.enabled", "ai.base_url", "ai.model", "ai.protocol", "ai.api_key"):
            self.assertNotIn(ref, RESERVED_PANEL_FIELDS, f"{ref} is a row now, not a reservation")
        # The Editor category still carries the spelling pair — B1 moved nothing of Phase A.
        editor = next(c for c in CATEGORIES if c.id == "editor")
        self.assertEqual(
            tuple(ref for g in editor.groups for ref in g.refs),
            (
                "editor.soft_wrap", "editor.show_line_numbers",
                "editor.foreground", "editor.background",
                "editor.spellcheck", "editor.spellcheck_dictionary",
            ),
            "the Editor category carries the spelling pair, last, nothing else",
        )

    def test_the_keys_category_is_the_file_only_reserve_it_claims(self) -> None:
        """C1 (keybind rethink): the "keys" category exists so the rail and the coverage
        invariant both stay honest, and it carries NO rows — the field rides the same
        reserved-exemption pattern as `ai.api_key`, the pane states where the edit happens,
        and the schema default is the empty map `App.set_keymap` no-ops through."""
        keys = next(c for c in CATEGORIES if c.id == "keys")
        self.assertEqual(tuple(ref for g in keys.groups for ref in g.refs), (),
                         "C1 ships the plumbing, not a fake row (§10)")
        self.assertEqual(keys.renders, ())
        self.assertTrue(keys.placeholder, "the pane says where the remaps live today")
        self.assertIn("keys.map", RESERVED_PANEL_FIELDS)
        cfg = default_config()
        self.assertEqual(cfg.keys.map, {})

    def test_general_is_the_first_category(self):
        """The panel opens on General — the brief, pinned in data as well as on screen."""
        self.assertEqual(CATEGORIES[0].id, "general")

    def test_apply_tags_name_the_real_consumers(self):
        entries = {
            e.row.section + "." + e.row.key: e.row.applies for e in build_rows(default_config()) if e.row
        }
        # The §11 P6 honesty table: live where a consumer re-reads or the shell re-arms...
        self.assertEqual(entries["shell.clock_seconds"], LIVE)
        self.assertEqual(entries["system.sample_seconds"], LIVE)
        self.assertEqual(entries["files.max_entries"], LIVE)
        self.assertEqual(entries["theme.name"], LIVE)
        # ...new-state where an existing object holds the old value...
        self.assertEqual(entries["files.page_rows"], NEW_WINDOW)
        self.assertEqual(entries["files.tree_width"], NEW_WINDOW)
        self.assertEqual(entries["launcher.output_lines"], NEW_LAUNCH)
        # ...the Control Panel's editor/IDE faces, read by their windows at construction...
        self.assertEqual(entries["editor.soft_wrap"], NEW_WINDOW)
        self.assertEqual(entries["editor.background"], NEW_WINDOW)
        self.assertEqual(entries["ide.show_file_tree"], NEW_WINDOW)
        self.assertEqual(entries["ide.syntax_highlighting"], NEW_WINDOW)
        self.assertEqual(entries["ide.tree_width"], NEW_WINDOW)
        # ...§11 Phase A (re-homed): the editor's spelling controls, read live by an open
        # editor's config.changed consumer — LIVE even though their section's face rows above
        # are NEW_WINDOW, because their consumer subscribes (`EditorView._on_config_changed`).
        self.assertEqual(entries["editor.spellcheck"], LIVE)
        self.assertEqual(entries["editor.spellcheck_dictionary"], LIVE)
        # ...§11 Phase B1: the AI trio, LIVE because `services/ai.py` reads the live section
        # object per request and the open editor panel re-probes through `config.changed`.
        self.assertEqual(entries["ai.enabled"], LIVE)
        self.assertEqual(entries["ai.base_url"], LIVE)
        self.assertEqual(entries["ai.model"], LIVE)
        # ...§11 Phase B2: the generation bound and the inline pair — read per request/per f5 ask
        # by the live section object, so the same LIVE reason holds (see categories.py).
        self.assertEqual(entries["ai.num_predict"], LIVE)
        self.assertEqual(entries["ai.inline_instruction"], LIVE)
        self.assertEqual(entries["ai.inline_context_lines"], LIVE)
        # ...chunk AI-1: both new rows are read per request by `services/ai.py` against the live
        # section (`_is_openai` picks the path/body/reader; `_request` builds the bearer header),
        # so the next request carries the edit. LIVE is that read, not a signal.
        self.assertEqual(entries["ai.protocol"], LIVE)
        self.assertEqual(entries["ai.api_key"], LIVE)
        # ...IDE-AI-1 (docs/ai-integration.md §0m): the IDE panel's two per-mode prompts are read
        # per ask by `apps/ide/view.py` against the live section and sent by `services/ai.py`'s
        # plan/build doors, so the next ask carries the edit. LIVE is that read, not a signal.
        self.assertEqual(entries["ai.ide_plan_instruction"], LIVE)
        self.assertEqual(entries["ai.ide_build_instruction"], LIVE)
        # ...and restart where re-wiring would mean a second mechanism (§6: say so).
        self.assertEqual(entries["shell.show_clock"], RESTART)
        self.assertEqual(entries["system.history_samples"], RESTART)
        self.assertEqual(entries["notify.history_limit"], RESTART)

    def test_enum_rows_offer_the_discovered_themes_and_the_capability_choices(self):
        entries = build_rows(default_config(), theme_names=("alpha", "beta"))
        by_key = {f"{e.row.section}.{e.row.key}": e.row for e in entries if e.row}
        self.assertEqual(by_key["theme.name"].options, ("alpha", "beta"))
        self.assertEqual(by_key["theme.color_system"].options, COLOR_SYSTEM_CHOICES)

    def test_the_spelling_dictionary_row_offers_the_discovered_dictionaries(self):
        """§11 Phase A (re-homed): dictionaries are data on disk (the theme-picker rule, applied
        to hunspell), so the row cycles "auto" plus exactly what the caller discovered — never a
        fixed list. It lives in the Editor section now; the projection rule is unchanged."""
        with_dts = build_rows(default_config(), spell_languages=("en_AU", "en_GB"))
        by_key = {f"{e.row.section}.{e.row.key}": e.row for e in with_dts if e.row}
        self.assertEqual(by_key["editor.spellcheck_dictionary"].options, ("auto", "en_AU", "en_GB"))
        # With nothing installed, the row is an ordinary string (validate still clamps shape, §6).
        without = build_rows(default_config())
        by_key = {f"{e.row.section}.{e.row.key}": e.row for e in without if e.row}
        self.assertIsNone(by_key["editor.spellcheck_dictionary"].options)
        # The enable toggle is a bool row — it flips in place, no options needed.
        self.assertIs(by_key["editor.spellcheck"].kind, bool)

    def test_the_ai_model_row_offers_discovered_models_or_falls_back_to_text(self):
        """§11 Phase B1: the third discovery-driven row, the network source this time. With
        endpoint names handed in (the mount-time probe), `ai.model` carries exactly them — the
        picker's offer list and the validate clamp; with none (off, unreachable, or not yet
        probed) the row's click-time probe answers nothing and the picker falls back to the
        free-text prompt the schema clamps to shape. Same projection rule as themes and
        dictionaries."""
        probed = build_rows(default_config(), ai_models=("qwen3.5:4b", "llama3.2"))
        by_key = {f"{e.row.section}.{e.row.key}": e.row for e in probed if e.row}
        self.assertEqual(by_key["ai.model"].options, ("qwen3.5:4b", "llama3.2"))
        bare = build_rows(default_config())
        by_key = {f"{e.row.section}.{e.row.key}": e.row for e in bare if e.row}
        self.assertIsNone(by_key["ai.model"].options)
        self.assertIs(by_key["ai.enabled"].kind, bool)
        self.assertIs(by_key["ai.base_url"].kind, str)
        # The token still projects like any field (the flat list is the schema); since AI-1 the
        # *pane* shows it too — categories.py's Endpoint group owns that half, and the coverage
        # test above pins that it is no longer in `RESERVED_PANEL_FIELDS`.
        self.assertIn("ai.api_key", {f"{e.row.section}.{e.row.key}" for e in bare if e.row})

    def test_the_protocol_row_cycles_two_words_and_the_key_row_is_plain_text(self) -> None:
        """Chunk AI-1's row shapes, pinned as data.

        `ai.protocol` is a CLOSED table, not a discovery: nothing on the network says which shape an
        endpoint speaks, so the row cycles exactly `AI_PROTOCOLS` in order — the `shell.layout`
        mechanism, and the reason `enter` cannot author a typo into a config file. `ai.api_key` is an
        ordinary string row (the panel has no masked-entry control and none was invented), and the
        model cycler's contract did not move: the same `ai_models` tuple lands on `ai.model` on
        either dialect, which is the whole reason the picker needed no widget change.
        """
        from nhsd.settings import AI_PROTOCOLS

        bare = build_rows(default_config())
        by_key = {f"{e.row.section}.{e.row.key}": e.row for e in bare if e.row}
        self.assertEqual(by_key["ai.protocol"].options, AI_PROTOCOLS)
        self.assertEqual(AI_PROTOCOLS, ("ollama", "openai"), "the cycle order is the reset order")
        self.assertIs(by_key["ai.protocol"].kind, str)
        self.assertIs(by_key["ai.api_key"].kind, str)
        self.assertIsNone(by_key["ai.api_key"].options, "a token is typed, not chosen")
        # The dialect does not touch the discovery mechanism (§0j: no widget change).
        for protocol in AI_PROTOCOLS:
            config = default_config()
            config.ai.protocol = protocol
            probed = build_rows(config, ai_models=("qwen/qwen3.5:0.8b", "llama3.2"))
            rows = {f"{e.row.section}.{e.row.key}": e.row for e in probed if e.row}
            self.assertEqual(rows["ai.model"].options, ("qwen/qwen3.5:0.8b", "llama3.2"), protocol)
            self.assertEqual(rows["ai.protocol"].options, AI_PROTOCOLS, protocol)

    def test_an_unlisted_field_defaults_to_the_conservative_answer(self):
        from nhsd.apps.settings import view as settings_view

        self.assertEqual(settings_view._APPLIES.get(("nope", "nope"), RESTART), RESTART)

    def test_every_declared_door_is_answered_by_the_view(self):
        """P3 E-R6: `doors` is a dispatch table, not decoration. A declared door id must have
        its `_…_door` method on the view (the same 'a setting cannot be neither shown nor
        declared' honesty rule the categories table runs on, applied to actions), and the
        Presets category must exist with exactly the two shipped doors."""
        from nhsd.apps.settings import view as settings_view

        presets_category = next(c for c in CATEGORIES if c.id == "presets")
        self.assertEqual(
            tuple(action for action, _label in presets_category.doors), ("export", "import")
        )
        for category in CATEGORIES:
            for action, label in category.doors:
                self.assertTrue(label, f"{category.id}/{action}: a door needs its label msgid")
                self.assertTrue(
                    hasattr(settings_view.SettingsView, f"_{action}_door"),
                    f"door '{action}' declared but answered nowhere",
                )
        # Doors are actions, not settings: none may masquerade as a schema ref.
        cfg_fields = {
            f"{sf.name}.{f.name}"
            for sf in dataclasses.fields(Config)
            for f in dataclasses.fields(getattr(Config(), sf.name))
        }
        for category in CATEGORIES:
            for action, _label in category.doors:
                self.assertNotIn(action, cfg_fields)


class SettingsDesktopTest(unittest.IsolatedAsyncioTestCase):
    """The app through the real desktop: registry, context, dialog, persistence (§3/§6)."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        from tests.helpers import close_nhsd_handlers

        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-settings-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self.env = isolated_env(self.root)
        self.patches = mock.patch.dict(os.environ, self.env, clear=False)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace: WorkspaceScreen = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover
            pass

    async def _open_settings(self) -> SettingsView:
        spec = registry.spec("settings")
        self.assertIsNotNone(spec, "the settings app is a registry member like every other (§3)")
        await self.workspace.context.open_app("settings")
        await self.pilot.pause()
        view = self.workspace.window_manager.record_for_app("settings").content
        self.assertIsInstance(view, SettingsView)
        return view

    def _row(self, view: SettingsView, section: str, key: str):
        for entry in build_rows(view._config, theme_names=view._theme_names()):
            if entry.row and entry.row.section == section and entry.row.key == key:
                return entry.row
        raise AssertionError(f"no row for {section}.{key}")

    async def _type(self, text: str) -> None:
        for char in text:
            await self.pilot.press(_character_to_key(char))

    async def _wait_changes(self, view: SettingsView, count: int) -> bool:
        return await wait_until(lambda: len(view.changes) >= count, self.pilot, timeout=10)

    async def _wait_rejected(self, view: SettingsView, count: int) -> bool:
        return await wait_until(lambda: len(view.rejected) >= count, self.pilot, timeout=10)

    async def _wait_persist(self, view: SettingsView, value: bool) -> bool:
        return await wait_until(lambda: view.last_persist is value, self.pilot, timeout=10)

    def _config_file(self) -> Path:
        return self.root / "config" / "nhsd" / "config.json"

    async def _enter_row(self, view: SettingsView, section: str, key: str) -> int:
        """Park the *real* list cursor on a row of the open category and press enter.

        The route a keyboard user takes: select the category, find the entry, move the cursor,
        `enter`. Asserts the pane actually shows the row — API-only edits would not prove that.
        """
        await view.select_category(section_to_category(section))
        index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.row is not None and e.row.section == section and e.row.key == key
        )
        listing = view.query_one("#settings-list", ListView)
        listing.index = index
        await self.pilot.press("enter")
        await self.pilot.pause()
        return index

    # -- opening and navigation -------------------------------------------------------

    async def test_the_panel_opens_on_general(self) -> None:
        view = await self._open_settings()
        self.assertEqual(view.current_category.id, "general")
        nav = view.query_one("#settings-nav", OptionList)
        self.assertEqual(nav.highlighted, 0)
        kinds = {e.kind for e in view.pane_entries()}
        self.assertIn("row", kinds)
        keys = [e.row.key for e in view.pane_entries() if e.row]
        self.assertIn("show_clock", keys)
        self.assertIn("history_limit", keys)  # §8's gate list: opens on General

    async def test_navigating_a_category_shows_only_its_rows(self) -> None:
        view = await self._open_settings()
        await view.select_category("desktop")
        self.assertEqual(view.current_category.id, "desktop")
        rows = [e.row for e in view.pane_entries() if e.row]
        self.assertTrue(rows)
        # shell + terminal, plus P11's mirrored `launcher.terminal_mode` row the old list showed,
        # plus the 2026-12-01 `workspace` section (switcher visibility and colours) that joined the
        # Desktop category's Workspaces slice.
        self.assertEqual({r.section for r in rows}, {"shell", "terminal", "launcher", "workspace"})
        keys = [r.key for r in rows]
        self.assertIn("workspaces", keys)
        self.assertIn("show_switcher", keys)
        self.assertIn("mode", keys)
        self.assertIn("terminal_mode", keys)
        # and General's rows really left the pane:
        self.assertNotIn("show_clock", keys)

    async def test_a_category_round_trip_restores_the_cursor(self) -> None:
        """Navigation must not cost position: leave a category mid-list and land back in it."""
        view = await self._open_settings()
        await view.select_category("files")
        listing = view.query_one("#settings-list", ListView)
        listing.index = 3  # a mid-pane row
        await view.select_category("search")
        await view.select_category("files")
        self.assertEqual(listing.index, 3)

    async def test_digit_keys_jump_categories_and_f6_moves_focus(self) -> None:
        view = await self._open_settings()
        nav = view.query_one("#settings-nav", OptionList)
        listing = view.query_one("#settings-list", ListView)
        self.assertIs(self.app.focused, listing)  # initial focus is the pane (the old muscle memory)
        await self.pilot.press("4")  # Files
        self.assertEqual(view.current_category.id, "files")
        await self.pilot.press("f6")
        self.assertIs(self.app.focused, nav)
        await self.pilot.press("f6")
        self.assertIs(self.app.focused, listing)
        await self.pilot.press("escape")
        self.assertIs(self.app.focused, nav)

    # -- valid changes through the real pane -------------------------------------------

    async def test_a_valid_numeric_change_applies_lives_and_survives_restart(self) -> None:
        view = await self._open_settings()
        await self._enter_row(view, "files", "max_entries")  # the cursor route, then the prompt
        self.assertIsInstance(self.app.screen, PromptScreen)
        await self._type("1500")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        self.assertEqual(self.workspace.config.files.max_entries, 1500)
        # Only the override is written (§6) — not the whole tree.
        written = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(written, {"files": {"max_entries": 1500}})
        # Restart: a fresh service, as the next boot's `main()` would build it.
        reloaded = ConfigService()
        reloaded.load()
        self.assertEqual(reloaded.config.files.max_entries, 1500)

    async def test_a_boolean_row_toggles_without_a_prompt(self) -> None:
        view = await self._open_settings()
        await self._enter_row(view, "shell", "show_metrics")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        self.assertFalse(self.workspace.config.shell.show_metrics)

    async def test_the_switcher_visibility_row_reaches_the_taskbar_live(self) -> None:
        """2026-12-01: `workspace.show_switcher` is tagged LIVE — the strip answers the panel on
        the spot (display gate, no compose rewrite, no restart). The whole feature's point is
        that the widget and the settings are one live surface, so this is the one cross-check
        that reaches out of the panel into the shell."""
        from nhsd.shell.taskbar import WorkspaceSwitcher

        view = await self._open_settings()
        switcher = self.app.query_one(WorkspaceSwitcher)
        self.assertTrue(switcher.display, "on by default — the widget is the discovery mechanism")
        await self._enter_row(view, "workspace", "show_switcher")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        await self.pilot.pause()
        self.assertFalse(switcher.display, "the config.changed hand hides it without a restart")

    async def test_an_absolute_path_replaces_the_boundary_and_a_relative_one_is_refused(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "files", "root")
        box = self.root / "box"
        box.mkdir()
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type(str(box))
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertEqual(self.workspace.config.files.root, str(box))
        # Now a relative path — §6's rule for every path setting, enforced by the same validator.
        view.edit(row)
        await self.pilot.pause()
        await self._type("relative/nope")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_rejected(view, 1))
        self.assertEqual(self.workspace.config.files.root, str(box))  # unchanged

    # -- invalid values -----------------------------------------------------------------

    async def test_out_of_range_is_refused_and_changes_nothing(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "files", "max_entries")
        before = self.workspace.config.files.max_entries
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("99999999")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_rejected(view, 1))
        self.assertEqual(self.workspace.config.files.max_entries, before)
        self.assertEqual(view.changes, [])
        # Nothing was persisted for a refused edit — and the file is absent, not corrupt (§6).
        self.assertFalse(self._config_file().exists())

    async def test_not_a_number_is_refused(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "system", "sample_seconds")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("banana")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_rejected(view, 1))
        # The default, as shipped since 2026-12-04 (`SystemSettings.sample_seconds`): the guard
        # pins that a refused edit leaves the live value untouched — the number it names moved
        # with the cadence default (3.0 → 2.0) and was updated by name, not weakened.
        self.assertEqual(self.workspace.config.system.sample_seconds, 2.0)

    async def test_zero_interval_is_refused_by_the_positive_rule(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "shell", "clock_seconds")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("0")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_rejected(view, 1))
        self.assertEqual(self.workspace.config.shell.clock_seconds, 1.0)

    async def test_a_malformed_colour_is_refused_by_the_schema(self) -> None:
        """The new colour rows keep the same contract: shape or refuse, never a half-write."""
        view = await self._open_settings()
        row = self._row(view, "editor", "background")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("hsl(120 100% 50%)")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_rejected(view, 1))
        self.assertEqual(self.workspace.config.editor.background, "")

    # -- live application ------------------------------------------------------------------

    async def test_clock_interval_rearms_live(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "shell", "clock_seconds")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("7")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        # `config.changed` → WorkspaceScreen re-arms the clock timer (§6 consumers subscribe).
        settled = await wait_until(lambda: getattr(self.workspace, "_clock_seconds", None) == 7.0, self.pilot, timeout=10)
        self.assertTrue(settled, "the clock timer did not re-arm")

    async def test_the_theme_picker_lists_installed_themes_and_marks_the_selected_one(self) -> None:
        view = await self._open_settings()
        await view.select_category("appearance")
        names = [e.value for e in view.pane_entries() if e.kind == "theme"]
        for shipped in ("nhsd-night", "nhsd-day", "monokai", "solarized-dark", "solarized-light"):
            self.assertIn(shipped, names, "every installed theme is pickable (§6 themes-as-files)")
        self.assertIn("●", view._theme_text("nhsd-night").plain)
        self.assertNotIn("●", view._theme_text("monokai").plain)

    async def test_picking_a_theme_applies_repaints_and_persists(self) -> None:
        view = await self._open_settings()
        await view.select_category("appearance")
        listing = view.query_one("#settings-list", ListView)
        entries = view.pane_entries()
        index = next(i for i, e in enumerate(entries) if e.kind == "theme" and e.value == "nhsd-day")
        listing.index = index
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertEqual(self.workspace.config.theme.name, "nhsd-day")
        settled = await wait_until(lambda: self.app.theme == "nhsd-day", self.pilot, timeout=10)
        self.assertTrue(settled, f"app theme stayed {self.app.theme!r}")
        self.assertTrue(await self._wait_persist(view, True))
        written = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(written, {"theme": {"name": "nhsd-day"}})
        # The repaint moved the ● without a rebuild: the cursor is still exactly where it was,
        # and the line under it now carries the marker (§14: the marker is a shape, not a hue).
        self.assertEqual(listing.index, index)
        self.assertIn("●", view._theme_text("nhsd-day").plain)
        self.assertNotIn("●", view._theme_text("nhsd-night").plain)

    async def test_the_theme_row_still_cycles_through_the_edit_api(self) -> None:
        """The picker presents the row; the row's old cycling behaviour stays callable (§6)."""
        view = await self._open_settings()
        row = self._row(view, "theme", "name")
        self.assertIn("monokai", row.options)
        view.edit(row)  # cycle from the installed default
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertNotEqual(self.workspace.config.theme.name, "nhsd-night")
        settled = await wait_until(
            lambda: self.app.theme == self.workspace.config.theme.name, self.pilot, timeout=10
        )
        self.assertTrue(settled, "the row API's change must repaint exactly like the picker's")

    async def test_a_user_theme_file_rescans_into_the_picker_when_the_panel_opens(self) -> None:
        """§6's custom-theme foundation, end to end: drop a file, open the panel, pick it."""
        themes = self.root / "config" / "nhsd" / "themes"
        themes.mkdir(parents=True)
        (themes / "green-machine.json").write_text(
            json.dumps({"name": "green-machine", "dark": True,
                        "colors": {"primary": "#00ff00", "background": "#000000",
                                   "foreground": "#00ff00"}}),
            encoding="utf-8",
        )
        view = await self._open_settings()
        await view.select_category("appearance")
        names = [e.value for e in view.pane_entries() if e.kind == "theme"]
        self.assertIn("green-machine", names, "a user theme file is a selectable theme (§6)")
        view.select_theme("green-machine")
        self.assertTrue(await self._wait_changes(view, 1))
        settled = await wait_until(lambda: self.app.theme == "green-machine", self.pilot, timeout=10)
        self.assertTrue(settled, "a user theme must repaint like a built-in — same path, no special case")

    async def test_appearance_names_the_user_themes_directory(self) -> None:
        view = await self._open_settings()
        await view.select_category("appearance")
        infos = " ".join(e.label for e in view.pane_entries() if e.kind == "info")
        self.assertIn("themes", infos, "the panel must tell a user where custom themes belong")

    async def test_capability_override_changes_the_downgrade_live(self) -> None:
        view = await self._open_settings()
        # We booted under TERM=xterm, so the detection is already `standard`; force `truecolor`
        # to prove the override is *consulted*, then the cycle wraps back through the tiers.
        self.assertEqual(self.workspace.theme_service.capability.value, "standard")
        row = self._row(view, "theme", "color_system")
        view.edit(row)  # auto -> none
        self.assertEqual(self.workspace.config.theme.color_system, "none")
        self.assertEqual(self.workspace.theme_service.capability.value, "none")
        view.edit(row)  # none -> standard
        self.assertEqual(self.workspace.theme_service.capability.value, "standard")

    async def test_status_line_shows_the_detected_capability_and_config_path(self) -> None:
        view = await self._open_settings()
        status = view.query_one("#settings-status")
        text = status.render().plain if hasattr(status.render(), "plain") else str(status.render())
        self.assertIn("8-colour", text)  # TERM=xterm
        self.assertIn("nhsd-settings", text)  # the throwaway dir the service points at

    # -- the editor/IDE separation (§4 of the brief) --------------------------------------

    async def test_editor_colours_persist_reach_the_editor_and_never_touch_the_desktop(self) -> None:
        """Green-on-black notes beside an untouched NHS-blue desktop — the redesign's core case.

        The reference rules come from *this desktop's own default editor*: Textual writes the
        widget's DEFAULT_CSS (`color: $foreground`, `background: $surface`) into the rules at
        mount (measured on 8.2.8), so "inherited" is provable only against the same theme's CSS
        answer, never against `None`.
        """
        from textual.color import Color

        view = await self._open_settings()
        # Reference: a default-config editor, then closed so the singleton truly rebuilds.
        await self.workspace.context.open_app("editor")
        await self.pilot.pause()
        base = self.workspace.window_manager.record_for_app("editor").content.query_one(
            "#editor-area"
        ).styles
        base_color, base_background = base.get_rule("color"), base.get_rule("background")
        self.assertTrue(self.workspace.window_manager.close(
            self.workspace.window_manager.record_for_app("editor")
        ))
        await self.pilot.pause()
        row = self._row(view, "editor", "background")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("#272822")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        # Persisted as the editor's own override (§6's override-only file)...
        written = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(written, {"editor": {"background": "#272822"}})
        # ...live in the schema reload path...
        reloaded = ConfigService()
        reloaded.load()
        self.assertEqual(reloaded.config.editor.background, "#272822")
        # ...and the desktop theme is provably *uninvolved*: still the boot theme, still nhsd-night.
        self.assertEqual(self.workspace.config.theme.name, "nhsd-night")
        self.assertEqual(self.app.theme, "nhsd-night")
        # The next editor window ("new window" tag, honoured) reads it; the paint is the text
        # area's rule, not the theme's; the foreground rule stayed exactly the theme's answer.
        await self.workspace.context.open_app("editor")
        await self.pilot.pause()
        styles = self.workspace.window_manager.record_for_app("editor").content.query_one(
            "#editor-area"
        ).styles
        self.assertEqual(styles.get_rule("background"), Color.parse("#272822"))
        self.assertNotEqual(styles.get_rule("background"), base_background)
        self.assertEqual(styles.get_rule("color"), base_color)
        # And the desktop's own surfaces still answer to the theme, not the editor:
        ground = self.workspace.theme_service.get("nhsd-night").colors["background"]
        self.assertEqual(ground, "#121212")

    async def test_editor_face_defaults_reproduce_the_pre_panel_window(self) -> None:
        """The shipped defaults are what the editor hardcoded before this section existed."""
        view = await self._open_settings()
        await self.workspace.context.open_app("editor")
        await self.pilot.pause()
        editor = self.workspace.window_manager.record_for_app("editor").content
        area = editor.query_one("#editor-area")
        self.assertFalse(area.soft_wrap)
        self.assertFalse(area.show_line_numbers)
        self.assertIsNotNone(view)  # (the panel stays open behind it — one app, no replacement)

    # -- the AI category and the moved spelling controls (§11 Phase A→B1) ---------------------

    async def test_the_ai_category_carries_the_real_rows_and_persists_them(self) -> None:
        """B1's pane is the provider table: opening it persists nothing, `enter` on the toggle
        flips `ai.enabled` through the one apply path (validate → _apply → save → changed), and
        a malformed URL is refused by the schema while the valid one lands in the file."""
        view = await self._open_settings()
        await view.select_category("ai")
        entries = view.pane_entries()
        kinds = {e.kind for e in entries}
        self.assertIn("row", kinds, "the AI pane shows real rows now (§11 B1)")
        self.assertFalse(self._config_file().exists(), "opening persists nothing")
        self.assertEqual(view.changes, [])
        keys = [e.row.key for e in entries if e.row]
        self.assertEqual(
            keys, ["enabled", "num_predict", "base_url", "protocol", "model",
                   "api_key", "inline_instruction", "inline_context_lines",
                   "ide_plan_instruction", "ide_build_instruction"],
            "group order, schema rows, nothing else (§11 B2 joined three rows and chunk AI-1 two "
            "more — `protocol` and the token that finally earned its row; IDE-AI-1 joined the two "
            "IDE-panel prompts; the list grew by "
            "extension, exactly as B1's supersession of the placeholder test did)",
        )
        # The bool row flips in place through the same keyboard route as every other toggle —
        # and its default is OFF, so the first enter turns the assistant ON (§11 B1 default).
        await self._enter_row(view, "ai", "enabled")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertEqual(view.changes[-1], ("ai.enabled", False, True))
        self.assertTrue(await self._wait_persist(view, True))
        saved = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(saved, {"ai": {"enabled": True}})
        # base_url: the schema's own answer on a malformed value, and a persisted valid one.
        view.edit(self._row(view, "ai", "base_url"))
        await self.pilot.pause()
        await self._type("http://user:pw@127.0.0.1:11434")  # credentials: refused (§9)
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_rejected(view, 1))
        self.assertEqual(self.workspace.config.ai.base_url, "http://127.0.0.1:11434")
        view.edit(self._row(view, "ai", "base_url"))
        await self.pilot.pause()
        await self._type("http://ollama.lan:11434")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertEqual(self.workspace.config.ai.base_url, "http://ollama.lan:11434")
        # Chunk AI-1: the dialect row CYCLES in the real pane — one enter moves it to the other
        # word through the same one apply path (no prompt, so no typo can reach the file).
        await self._enter_row(view, "ai", "protocol")
        self.assertTrue(await self._wait_changes(view, 3))
        self.assertEqual(view.changes[-1], ("ai.protocol", "ollama", "openai"))
        # The token is a row now, not a reservation: typed by hand, persisted, and never written by
        # anything on the user's behalf (§9 — the presets doors still refuse the pair in and out).
        view.edit(self._row(view, "ai", "api_key"))
        await self.pilot.pause()
        await self._type("sk-panel-typed")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 4))
        self.assertEqual(view.changes[-1], ("ai.api_key", None, "sk-panel-typed"))
        self.assertTrue(await self._wait_persist(view, True))
        saved = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(saved["ai"]["protocol"], "openai", "the cycled word persisted")
        self.assertEqual(saved["ai"]["api_key"], "sk-panel-typed")
        self.assertEqual(self.workspace.config.ai.protocol, "openai")
        self.assertEqual(self.workspace.config.ai.api_key, "sk-panel-typed")

    async def test_a_single_click_on_the_bool_row_toggles_once(self) -> None:
        """§11 B1 bugfix (box report #1/#2): ONE physical mouse click on the `ai.enabled` bool row
        must toggle it exactly once, flip the rendered Value cell, persist `enabled:true` to disk,
        and change what a freshly-opened editor window reads. Before the fix the left-button click
        bubbled on and was delivered a second time to the inherited `ListItem._on_click`, so
        `edit()` ran twice and toggled back to False — the value never moved, and `overrides_of`
        (correctly) dropped the key since False == the default, so the file never gained `enabled`.
        Remove the `event.stop()` in `SettingRow._on_click` and this test fails: `changes` has two
        entries, the Value cell still reads off, and the file is empty."""
        # An unreachable endpoint so the editor's f9 line is `unreachable` (never `disabled`)
        # once enabled is True — the discriminating read, independent of any local Ollama.
        self.workspace.config.ai.base_url = "http://127.0.0.1:9"
        view = await self._open_settings()
        await view.select_category("ai")
        await self.pilot.pause()
        listing = view.query_one("#settings-list", ListView)
        index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.row is not None and e.row.key == "enabled"
        )
        listing.index = index
        await self.pilot.pause()
        row_text_before = view._row_text(view.pane_entries()[index].row).plain
        self.assertIn("off", row_text_before, "starts off (the shipped default)")

        # THE physical gesture: one left click on the row (button 1).
        await self.pilot.click(listing.children[index], offset=(2, 0))
        await self.pilot.pause()
        await self.pilot.pause()

        # 1. exactly ONE apply, not a reverted pair.
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertEqual(len(view.changes), 1, f"one click must be one edit, got {view.changes}")
        self.assertEqual(view.changes[0], ("ai.enabled", False, True))
        # 2. the live config flipped.
        self.assertIs(self.workspace.config.ai.enabled, True)
        # 3. the rendered Value cell now reads on.
        row_text_after = view._row_text(view.pane_entries()[index].row).plain
        self.assertIn("on", row_text_after)
        self.assertNotIn("off", row_text_after)
        # 4. persisted to disk as a real boolean true (plus the base_url I set on the live
        #    config above — the override diff keeps every non-default key, §6).
        self.assertTrue(await self._wait_persist(view, True))
        saved = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertIs(saved["ai"]["enabled"], True, f"enabled must persist as boolean true: {saved}")
        self.assertEqual(set(saved), {"ai"})  # nothing unrelated written
        # 5. a FRESHLY opened editor window reads the flipped value: its f9 panel shows
        #    `unreachable` (endpoint set to a dead port), never `disabled` — proof the
        #    enabled=False that would say "AI is off" is gone from what the new window sees.
        await self.workspace.context.open_app("editor")
        await self.pilot.pause()
        manager = self.workspace.window_manager
        record = manager.record_for_app("editor")
        # E's dock floor needs the wider window (the panel behaviour is the region's test).
        from nhsd.apps.editor.view import AI_REGION_MIN_COLS
        manager.apply_desired(record, record.x, record.y, AI_REGION_MIN_COLS + 4, 22)
        await self.pilot.pause()
        editor = record.content
        await self.pilot.press("f9")
        self.assertTrue(
            await wait_until(
                lambda: editor._region is not None and editor._region.mode == "chat",
                self.pilot, timeout=5),
            "the editor f9 chat region never opened",
        )
        panel = editor._ai_panel
        self.assertTrue(
            await wait_until(lambda: panel.note_kind in ("unreachable", "ready"), self.pilot,
                             timeout=8),
            f"the new editor window still reads the assistant as off: {panel.note_kind}",
        )
        self.assertNotEqual(panel.note_kind, "disabled")
        # And the disk truth is what a restart's loader would apply (§3's persistence rule).
        reloaded = ConfigService()
        reloaded.load()
        self.assertIs(reloaded.config.ai.enabled, True)

    async def test_the_model_row_opens_the_picker_and_applies_the_picked_name(self) -> None:
        """Model options are discovered, never hardcoded: with the assistant on, the panel's
        mount-time probe (off the loop, through `services/ai.py`'s own door — only `status()` is
        patched, and `models()` reads that same answer) hands `build_rows` the endpoint's names,
        and `enter` on the model row opens a picker over them instead of prompting or cycling.
        Picking applies the chosen name through the one path and persists it. No answer: the
        picker falls back to the free-text prompt the schema clamps to shape — the same degrade
        dictionaries and themes follow (§6), tested in the fallback case below."""
        config = self.workspace.config
        config.ai.enabled = True
        config.ai.model = ""
        names = ("probe-model:1", "other:2")
        reachable = AiStatus(AiState.REACHABLE, models=names, configured="")
        with mock.patch.object(ai_service_module.AiService, "status", lambda self: reachable):
            view = await self._open_settings()  # on_mount probes through the patched service
            self.assertTrue(
                await wait_until(lambda: view._ai_models == names, self.pilot, timeout=10),
                "the mount-time endpoint probe never landed",
            )
            row = view._rows_by_key()["ai.model"]
            self.assertEqual(row.options, names, "the threading mechanism (build_rows) is intact")
            await view.select_category("ai")
            await self._enter_row(view, "ai", "model")  # enter opens the picker, not a prompt
            self.assertTrue(
                await wait_until(
                    lambda: isinstance(self.app.screen, ModelPickerScreen), self.pilot, timeout=10
                ),
                "the model row did not open the picker",
            )
            screen = self.app.screen
            self.assertEqual(screen.names, names, "the endpoint's names, verbatim")
            await self.pilot.press("down")  # the OptionList's own cursor…
            await self.pilot.press("enter")  # …and one selection through the framework's door
            await self.pilot.pause()
            self.assertTrue(await self._wait_changes(view, 1))
            self.assertEqual(view.changes[-1], ("ai.model", "", "probe-model:1"))
            self.assertTrue(await self._wait_persist(view, True))
            saved = json.loads(self._config_file().read_text(encoding="utf-8"))
            self.assertEqual(saved["ai"]["model"], "probe-model:1")
            self.assertNotIsInstance(self.app.screen, ModelPickerScreen, "the picker closed")
        record = self.workspace.window_manager.record_for_app("settings")
        self.assertTrue(self.workspace.close_window(record))
        await self.pilot.pause()

    async def test_one_real_click_on_the_model_row_opens_the_picker_once(self) -> None:
        """A single PHYSICAL left click selects the row AND opens exactly one picker — and the
        names are the endpoint's verbatim, slashes and colons included, so a LAN Ollama and a LAN
        LM Studio differ only in what their servers answer (nothing here rewrites a name). This
        is also the click-double-fire guard for the picker itself
        (`test_a_single_click_on_the_bool_row_toggles_once`'s rule, applied to this feature): if
        the `event.stop()` in `SettingRow._on_click` were removed, the same click would deliver a
        second `Selected` and stack a second picker — the count assertion below fails verbatim."""
        config = self.workspace.config
        config.ai.enabled = True
        config.ai.model = ""
        config.ai.base_url = "http://lan.test:11434"
        names = ("qwen3.5:0.8b", "qwen/qwen3.5:0.8b")  # two providers, both spellings real
        reachable = AiStatus(AiState.REACHABLE, models=names, configured="")
        with mock.patch.object(ai_service_module.AiService, "status", lambda self: reachable):
            view = await self._open_settings()
            self.assertTrue(
                await wait_until(lambda: view._ai_models == names, self.pilot, timeout=10)
            )
            await view.select_category("ai")
            listing = view.query_one("#settings-list", ListView)
            index = next(
                i for i, e in enumerate(view.pane_entries())
                if e.row is not None and e.row.key == "model"
            )
            # Scroll the row into the viewport the way the proven bool-click test does (the
            # default 48x12 window folds the model line below it otherwise); the cursor move
            # does not edit — only the click below may produce an edit.
            listing.index = index
            await self.pilot.pause()

            await self.pilot.click(listing.children[index], offset=(2, 0))
            await self.pilot.pause()
            await self.pilot.pause()

            pickers = [
                screen for screen in self.app.screen_stack
                if isinstance(screen, ModelPickerScreen)
            ]
            self.assertEqual(
                len(pickers), 1,
                f"one physical click must open exactly one picker, got {len(pickers)}",
            )
            self.assertEqual(listing.index, index, "the same click selected the row it opened")
            screen = self.app.screen
            self.assertIs(screen, pickers[0])
            self.assertEqual(screen.names, names, "discovered names, verbatim, in order")
            options = screen.query_one("#model-options", OptionList)
            from rich.markup import escape as markup_escape

            self.assertEqual(
                [options.options[i].prompt for i in range(len(names))],
                [markup_escape(name) for name in names],
                "the rendered lines ARE the endpoint's names (escape is markup-safety, not a rewrite)",
            )

            # Real click on the second option — the LM Studio spelling — one apply, persisted.
            await self.pilot.click(options, offset=(2, 1))
            await self.pilot.pause()
            await self.pilot.pause()
            self.assertTrue(await self._wait_changes(view, 1))
            self.assertEqual(len(view.changes), 1, f"one click path is one edit, got {view.changes}")
            self.assertEqual(view.changes[-1], ("ai.model", "", "qwen/qwen3.5:0.8b"))
            self.assertTrue(await self._wait_persist(view, True))
            saved = json.loads(self._config_file().read_text(encoding="utf-8"))
            self.assertEqual(saved["ai"]["model"], "qwen/qwen3.5:0.8b")
            self.assertNotIsInstance(self.app.screen, ModelPickerScreen)
        record = self.workspace.window_manager.record_for_app("settings")
        self.assertTrue(self.workspace.close_window(record))
        await self.pilot.pause()

    async def test_the_model_picker_shows_a_busy_state_while_a_slow_endpoint_answers(self) -> None:
        """The click-time probe is allowed to take a moment (bounded by the service's own
        `STATUS_TIMEOUT_SECONDS`), and it READS as intended: the picker opens with a visible
        wait line, the list is not empty-lying, and the names land verbatim when the answer
        does. The gate is a real `threading.Event` on the worker thread — the event loop stays
        live throughout (the pilot keeps responding), which is the §8 off-the-loop proof."""
        config = self.workspace.config
        config.ai.enabled = True
        config.ai.model = ""
        gate = threading.Event()
        names = ("qwen3.5:0.8b",)
        self.addCleanup(gate.set)  # never strand the worker thread on a failure path

        def slow_status(self):
            gate.wait(10)
            return AiStatus(AiState.REACHABLE, models=names, configured="")

        with mock.patch.object(ai_service_module.AiService, "models", lambda self: ()):
            with mock.patch.object(ai_service_module.AiService, "status", slow_status):
                view = await self._open_settings()
                self.assertTrue(
                    await wait_until(lambda: view._ai_models == (), self.pilot, timeout=10)
                )
                await view.select_category("ai")
                await self._enter_row(view, "ai", "model")
                self.assertTrue(
                    await wait_until(
                        lambda: isinstance(self.app.screen, ModelPickerScreen), self.pilot, timeout=10
                    ),
                    "the picker did not open while the endpoint is still thinking",
                )
                screen = self.app.screen
                self.assertTrue(screen.busy, "the picker must read as waiting, not hung")
                lines = [s.render().plain for s in screen.query(Static)]
                self.assertTrue(
                    any("contacting" in line or "waiting" in line for line in lines),
                    f"no busy/wait line on screen: {lines}",
                )
                gate.set()
                self.assertTrue(
                    await wait_until(lambda: not screen.busy and screen.names == names,
                                     self.pilot, timeout=10),
                    "the slow answer never reached the picker",
                )
                await self.pilot.press("down")
                await self.pilot.press("enter")
                self.assertTrue(await self._wait_changes(view, 1))
                self.assertEqual(view.changes[-1], ("ai.model", "", "qwen3.5:0.8b"))
        record = self.workspace.window_manager.record_for_app("settings")
        self.assertTrue(self.workspace.close_window(record))
        await self.pilot.pause()

    async def test_the_model_row_falls_back_to_free_text_with_the_reason(self) -> None:
        """Endpoint down — or up with nothing pulled — the picker dismisses into the EXISTING
        free-text door so offline config editing still works, and the fallback says its reason
        in one line above the ordinary question. A typed name applies through the same
        validate → _apply → save path the prompt always used."""
        config = self.workspace.config
        config.ai.enabled = True
        config.ai.model = ""
        config.ai.base_url = "http://127.0.0.1:9"  # discard port: refuses instantly
        unreachable = AiStatus(
            AiState.UNREACHABLE,
            error=AiError(AiErrorKind.UNREACHABLE, "connection refused"),
            configured="",
        )
        with mock.patch.object(ai_service_module.AiService, "status", lambda self: unreachable):
            view = await self._open_settings()
            self.assertTrue(
                await wait_until(lambda: view._ai_models == (), self.pilot, timeout=10)
            )
            self.assertIsNone(
                view._rows_by_key()["ai.model"].options, "no answer: the picker's only offer is the fallback"
            )
            await view.select_category("ai")
            await self._enter_row(view, "ai", "model")
            self.assertTrue(
                await wait_until(lambda: isinstance(self.app.screen, PromptScreen), self.pilot, timeout=10),
                "the fallback never reached the free-text prompt",
            )
            self.assertNotIsInstance(
                self.app.screen, ModelPickerScreen, "the picker handed off; it is not still open"
            )
            question = "\n".join(s.render().plain for s in self.app.screen.query(Static))
            self.assertIn("cannot reach", question, f"the reason line is missing: {question!r}")
            self.assertIn("127.0.0.1:9", question, "the reason names the endpoint (credential-free)")
            await self._type("hand:1")
            await self.pilot.press("enter")
            self.assertTrue(await self._wait_changes(view, 1))
            self.assertEqual(view.changes[-1], ("ai.model", "", "hand:1"))
            self.assertTrue(await self._wait_persist(view, True))
            saved = json.loads(self._config_file().read_text(encoding="utf-8"))
            self.assertEqual(saved["ai"]["model"], "hand:1")
            record = self.workspace.window_manager.record_for_app("settings")
            self.assertTrue(self.workspace.close_window(record))
            await self.pilot.pause()
        # The other silent shape: reachable, zero models pulled — same door, its own one line.
        empty = AiStatus(AiState.REACHABLE, models=(), configured="")
        with mock.patch.object(ai_service_module.AiService, "status", lambda self: empty):
            view = await self._open_settings()
            self.assertTrue(
                await wait_until(lambda: view._ai_models == (), self.pilot, timeout=10)
            )
            await view.select_category("ai")
            await self._enter_row(view, "ai", "model")
            self.assertTrue(
                await wait_until(lambda: isinstance(self.app.screen, PromptScreen), self.pilot, timeout=10)
            )
            question = "\n".join(s.render().plain for s in self.app.screen.query(Static))
            self.assertIn("no models", question, f"the empty-endpoint reason is missing: {question!r}")
            self.app.pop_screen()
            await self.pilot.pause()
            record = self.workspace.window_manager.record_for_app("settings")
            self.assertTrue(self.workspace.close_window(record))
            await self.pilot.pause()

    async def test_the_model_picker_esc_cancels_without_touching_anything(self) -> None:
        """esc is the house cancel: the picker closes, no apply, no write, no notification."""
        config = self.workspace.config
        config.ai.enabled = True
        config.ai.model = ""
        names = ("probe-model:1", "other:2")
        reachable = AiStatus(AiState.REACHABLE, models=names, configured="")
        with mock.patch.object(ai_service_module.AiService, "status", lambda self: reachable):
            view = await self._open_settings()
            self.assertTrue(
                await wait_until(lambda: view._ai_models == names, self.pilot, timeout=10)
            )
            await view.select_category("ai")
            await self._enter_row(view, "ai", "model")
            self.assertTrue(
                await wait_until(
                    lambda: isinstance(self.app.screen, ModelPickerScreen), self.pilot, timeout=10
                )
            )
            await self.pilot.press("escape")
            await self.pilot.pause()
            self.assertNotIsInstance(self.app.screen, ModelPickerScreen)
            self.assertEqual(view.changes, [])
            self.assertEqual(config.ai.model, "", "cancel changed no live value")
            self.assertFalse(self._config_file().exists(), "cancel persisted nothing")

    async def test_the_ai_pane_flags_a_model_the_endpoint_does_not_have(self) -> None:
        """§11 B1 bugfix (box report #3): free-text entry of a name nothing answers to must not
        be silent. When the probe returns a real list that excludes the configured model, the
        AI pane's existing status line names it (one line, no new row, no modal). When the
        endpoint is silent (unreachable / nothing pulled) there is no list to check against, so
        a hand-typed name stays unflagged — offline config editing is not gated on discovery."""
        config = self.workspace.config
        config.ai.enabled = True
        config.ai.base_url = "http://127.0.0.1:11434"
        config.ai.model = "qwen3.5:0:8b"  # the malformed name from the report

        # Reachable endpoint whose list excludes it -> problem line.
        with mock.patch.object(
            ai_service_module.AiService, "models", lambda self: ("qwen3.5:4b", "qwen3.5:0.8b")
        ):
            view = await self._open_settings()
            await view.select_category("ai")
            self.assertTrue(
                await wait_until(lambda: view._ai_models, self.pilot, timeout=10),
                "the probe never landed",
            )
            # the configured name IS absent from the discovered list here
            self.assertNotIn(config.ai.model, view._ai_models)
            rendered = view.query_one("#settings-status").render().plain
            self.assertIn("qwen3.5:0:8b", rendered, "the bad name must be named")
            self.assertIn("not on the endpoint", rendered, "and the problem stated plainly")

        # A valid configured name -> no problem line.
        config.ai.model = "qwen3.5:0.8b"
        view._refresh_status()
        rendered = view.query_one("#settings-status").render().plain
        self.assertNotIn("not on the endpoint", rendered, "a real name is not flagged")

        # Endpoint silent (empty list) -> the bad name is NOT flagged (offline typing allowed).
        record = self.workspace.window_manager.record_for_app("settings")
        self.assertTrue(self.workspace.close_window(record))
        await self.pilot.pause()
        config.ai.model = "qwen3.5:0:8b"
        with mock.patch.object(ai_service_module.AiService, "models", lambda self: ()):
            view = await self._open_settings()
            await view.select_category("ai")
            self.assertTrue(await wait_until(lambda: view._ai_models == (), self.pilot, timeout=10))
            rendered = view.query_one("#settings-status").render().plain
            self.assertNotIn("not on the endpoint", rendered,
                             "no discovered list means no basis to flag — offline stays usable")

    async def test_the_editor_category_carries_the_moved_spelling_rows(self) -> None:
        """The pair landed in the Editor pane as real, editable rows — the bool first (the same
        ListView/enter route the panel's own tests use), dictionary cycling discovered options."""
        view = await self._open_settings()
        await view.select_category("editor")
        keys = [e.row.key for e in view.pane_entries() if e.row]
        self.assertIn("spellcheck", keys)
        self.assertIn("spellcheck_dictionary", keys)
        # The toggle acts in place through the one apply path (validate → _apply → save → changed).
        await self._enter_row(view, "editor", "spellcheck")
        self.assertTrue(await self._wait_changes(view, 1))
        latest = view.changes[-1]
        self.assertEqual(latest[0], "editor.spellcheck")
        self.assertEqual(latest[1], False, "§11 B1 flipped the default off; one enter turns it on")
        self.assertEqual(latest[2], True)
        self.assertTrue(await self._wait_persist(view, True))
        saved = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(saved["editor"]["spellcheck"], True)
        # And the dictionary row cycles over "auto" plus the box's real dictionaries (§6). The
        # row must come from `_rows_by_key` — the projection the pane itself built, which is the
        # one that received the discovered `spell_languages`; the flat `_row` helper (no options
        # table) is not the screen's answer.
        row = view._rows_by_key()["editor.spellcheck_dictionary"]
        self.assertIsNotNone(row.options, "this box has hunspell dictionaries; the row cycles them")
        self.assertEqual(row.options[0], "auto")
        await self._enter_row(view, "editor", "spellcheck_dictionary")
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertEqual(view.changes[-1][0], "editor.spellcheck_dictionary")
        self.assertEqual(view.changes[-1][2], row.options[1])

    # -- the state column (§3 of the layout pass) --------------------------------------------

    def _marker_in_line(self, view: SettingsView, section: str, key: str) -> str:
        """The State character of one rendered row — the screen's own pixels, not the model."""
        row = self._row(view, section, key)
        line = view._row_text(row).plain.rstrip("│ ")
        return line[-1] if line and line[-1] in "*-+" else ""

    async def test_defaults_show_no_marker_and_edits_show_their_origin(self) -> None:
        view = await self._open_settings()  # fresh $HOME: everything is the default
        self.assertEqual(self._marker_in_line(view, "shell", "show_clock"), "")
        # flip a boolean: an included alternative, not authored content ⇒ '*'
        view.edit(self._row(view, "shell", "show_clock"))
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertEqual(self._marker_in_line(view, "shell", "show_clock"), "*")
        # an enum word (theme.color_system cycles to a shipped tier name) ⇒ '*'
        view.edit(self._row(view, "theme", "color_system"))
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertEqual(self._marker_in_line(view, "theme", "color_system"), "*")
        # a typed number ⇒ '-'
        row = self._row(view, "notify", "history_limit")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("120")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 3))
        self.assertEqual(self._marker_in_line(view, "notify", "history_limit"), "-")

    async def test_theme_indicators_show_builtin_choice_versus_user_file(self) -> None:
        """'*' for a shipped theme, '-' for a file from the user's themes dir — same column."""
        themes = self.root / "config" / "nhsd" / "themes"
        themes.mkdir(parents=True)
        (themes / "green-machine.json").write_text(
            json.dumps({"name": "green-machine", "dark": True,
                        "colors": {"primary": "#00ff00", "background": "#000000",
                                   "foreground": "#00ff00"}}),
            encoding="utf-8",
        )
        view = await self._open_settings()  # the mount-time rescan discovers the user file
        await view.select_category("appearance")
        lines = {e.value: view._theme_text(e.value).plain.rstrip("│ ") for e in view.pane_entries()
                 if e.kind == "theme"}
        self.assertIn("green-machine", lines)
        self.assertFalse(lines["green-machine"].rstrip().endswith(("*", "-")))  # not selected yet
        self.assertFalse(view._theme_text("nhsd-night").plain.rstrip("│ ").rstrip().endswith(("*", "-")))
        # default selected, no marker; a built-in choice: '*'
        view.select_theme("monokai")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(view._theme_text("monokai").plain.rstrip("│ ").endswith("*"))
        self.assertFalse(view._theme_text("nhsd-day").plain.rstrip().endswith("*"))
        # the user file: '-' — the marker reads the file's origin, not the value's shape
        view.select_theme("green-machine")
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertTrue(view._theme_text("green-machine").plain.rstrip("│ ").endswith("-"))
        # the sharpest origin case the brief names: a user file shadowing the DEFAULT name.
        (themes / "nhsd-night.json").write_text(
            json.dumps({"name": "nhsd-night", "dark": True,
                        "colors": {"primary": "#ff00ff"}}),
            encoding="utf-8",
        )
        view._desktop.theme.discover(refresh=True)
        row = self._row(view, "theme", "name")
        self.assertEqual(view._state_of(row), "-")  # selected 'green-machine' is user-made
        view._apply(row, "nhsd-night")
        # the value IS the default now, and the state still says user: origin, not comparison
        self.assertEqual(view._state_of(row), "-")
        view._apply(row, "nhsd-day")
        self.assertEqual(view._state_of(row), "*")  # built-in file, non-default value

    async def test_the_reserved_marker_is_produced_by_nothing(self) -> None:
        """'+' is reserved by the brief: no state under any non-default answer renders it."""
        view = await self._open_settings()
        for section, key, value in (
            ("shell", "show_clock", False), ("shell", "layout", "tiled"),
            ("terminal", "mode", "line"), ("terminal", "min_cols", 120),
            ("theme", "color_system", "truecolor"),
            ("editor", "foreground", "green"), ("editor", "background", "#272822"),
            ("editor", "soft_wrap", True), ("ide", "show_file_tree", False),
            ("files", "root", str(self.root)), ("search", "roots", str(self.root)),
            ("system", "sample_seconds", 1.5), ("launcher", "output_lines", 4000),
            ("notify", "history_limit", 1),
        ):
            row = self._row(view, section, key)
            state = self._forced_state(view, row, value)
            self.assertIn(state, ("", "*", "-"), f"{section}.{key} = {value!r} → {state!r}")

    def _forced_state(self, view: SettingsView, row, value) -> str:
        """Ask the classifier with one candidate applied, then restore it untouched."""
        section = getattr(view._config, row.section)
        old = getattr(section, row.key)
        setattr(section, row.key, value)
        try:
            return view._state_of(row)
        finally:
            setattr(section, row.key, old)

    async def test_indicators_survive_reopen_and_restart(self) -> None:
        """§3's persistence, both doors: closing/reopening the panel is the same live config;
        the fresh service load is the next boot's. Neither keeps its own marker store."""
        view = await self._open_settings()
        await view.select_category("files")
        view.edit(self._row(view, "files", "max_entries"))
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("1500")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        view.edit(self._row(view, "shell", "show_metrics"))  # a '*' row too
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertTrue(await self._wait_persist(view, True))
        # close the window and reopen: a brand-new view over the same live config
        self.assertTrue(self.workspace.window_manager.close(
            self.workspace.window_manager.record_for_app("settings")
        ))
        await self.pilot.pause()
        view2 = await self._open_settings()
        await view2.select_category("files")
        self.assertEqual(self._marker_in_line(view2, "files", "max_entries"), "-")
        self.assertEqual(self._marker_in_line(view2, "shell", "show_metrics"), "*")
        # restart: the next boot loads what the file says and re-derives the same markers
        reloaded = ConfigService()
        reloaded.load()
        rows = {
            f"{e.row.section}.{e.row.key}": e.row
            for e in build_rows(reloaded.config, theme_names=("nhsd-night",))
            if e.row
        }

        class Stub:
            config = reloaded.config
            theme = None
            notify = None
            config_service = None

        view3 = SettingsView(Stub())
        self.assertEqual(view3._state_of(rows["files.max_entries"]), "-")
        self.assertEqual(view3._state_of(rows["shell.show_metrics"]), "*")
        self.assertEqual(view3._state_of(rows["files.max_read_bytes"]), "")

    # -- right-click reset (§4) ----------------------------------------------------------------

    async def _right_click_row(self, view: SettingsView, section: str, key: str) -> None:
        await view.select_category(section_to_category(section))
        await self.pilot.pause()  # let the rebuilt pane lay out — regions are stale until then
        listing = view.query_one("#settings-list", ListView)
        index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.row is not None and e.row.section == section and e.row.key == key
        )
        # Reach a row below the fold the way a user does: the cursor move scrolls it into view
        # (`watch_index` -> `scroll_to_widget`), and one settle lets the layout land. Two-cell
        # headings push the last category rows past the viewport, exactly as any list would.
        listing.index = index
        await self.pilot.pause()
        await self.pilot.click(listing.children[index], offset=(2, 0), button=3)
        await self.pilot.pause()
        await self.pilot.pause()

    async def test_right_click_on_a_default_row_is_inert(self) -> None:
        view = await self._open_settings()
        await self._right_click_row(view, "shell", "show_clock")  # default: nothing to reset
        self.assertNotIsInstance(self.app.screen, ConfirmScreen)
        self.assertNotIsInstance(self.app.screen, PromptScreen)  # and never the edit prompt
        self.assertEqual(view.changes, [])
        self.assertTrue(self.workspace.config.shell.show_clock)

    async def test_right_click_asks_without_editing_and_cancel_changes_nothing(self) -> None:
        view = await self._open_settings()
        view.edit(self._row(view, "notify", "history_limit"))  # '-' first: a typed number
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("120")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        changes_before = len(view.changes)
        await self._right_click_row(view, "notify", "history_limit")
        # the confirm popup appears — and NOT the edit prompt: the buttons are answered apart
        self.assertIsInstance(self.app.screen, ConfirmScreen)
        self.assertEqual(changes_before, len(view.changes))
        await self.pilot.press("n")  # cancel through the dialog's own key
        await self.pilot.pause()
        self.assertNotIsInstance(self.app.screen, ConfirmScreen)
        self.assertEqual(self.workspace.config.notify.history_limit, 120)
        self.assertEqual(len(view.changes), changes_before)
        self.assertEqual(self._marker_in_line(view, "notify", "history_limit"), "-")

    async def test_confirming_reset_restores_default_clears_marker_and_persists(self) -> None:
        view = await self._open_settings()
        row = self._row(view, "files", "max_entries")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("1500")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        # touch a second setting in the same category: a reset must not sweep it along (§4)
        view.edit(self._row(view, "files", "scan_batch"))
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("2000")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertEqual(self._marker_in_line(view, "files", "max_entries"), "-")
        await view.select_category("files")
        await self._right_click_row(view, "files", "max_entries")
        self.assertIsInstance(self.app.screen, ConfirmScreen)
        await self.pilot.press("y")
        self.assertTrue(await self._wait_changes(view, 3))
        self.assertTrue(await self._wait_persist(view, True))
        self.assertEqual(self.workspace.config.files.max_entries, 2000)  # the schema default
        self.assertEqual(self.workspace.config.files.scan_batch, 2000)  # the other edit survives
        self.assertEqual(self._marker_in_line(view, "files", "max_entries"), "")
        self.assertEqual(self._marker_in_line(view, "files", "scan_batch"), "-")
        written = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(written, {"files": {"scan_batch": 2000}})  # reset key left the file too
        reloaded = ConfigService()
        reloaded.load()
        self.assertEqual(reloaded.config.files.max_entries, 2000)  # the next boot agrees

    async def test_right_click_on_theme_lines_resets_only_the_selected_one(self) -> None:
        view = await self._open_settings()
        await view.select_category("appearance")
        await self.pilot.pause()  # the picker must be laid out before its rows have regions
        row = self._row(view, "theme", "name")
        view.select_theme("monokai")
        self.assertTrue(await self._wait_changes(view, 1))
        # the selected line answers:
        listing = view.query_one("#settings-list", ListView)
        monokai_index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.kind == "theme" and e.value == "monokai"
        )
        listing.index = monokai_index  # scroll the line into view before its click (heading rows
        await self.pilot.pause()        # make the appearance pane taller than the fold)
        await self.pilot.click(listing.children[monokai_index], offset=(2, 0), button=3)
        await self.pilot.pause()
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, ConfirmScreen)
        await self.pilot.press("enter")  # the dialog's affirmative is also enter (P4 family)
        self.assertTrue(await self._wait_changes(view, 2))
        self.assertEqual(self.workspace.config.theme.name, "nhsd-night")
        settled = await wait_until(
            lambda: self.app.theme == "nhsd-night", self.pilot, timeout=10
        )
        self.assertTrue(settled, "a theme reset rides the same live repaint path as a pick")
        # an unselected line is inert (§4's second rule): monokai is default again, nothing marks it
        await self.pilot.click(listing.children[monokai_index], offset=(2, 0), button=3)
        await self.pilot.pause()
        self.assertNotIsInstance(self.app.screen, ConfirmScreen)
        self.assertEqual(len(view.changes), 2)

    async def test_left_click_still_edits_after_the_button_split(self) -> None:
        """SettingRow answers buttons apart, without touching the framework's left path."""
        view = await self._open_settings()
        await view.select_category("files")
        await self.pilot.pause()  # laid-out rows before a click can land on one
        listing = view.query_one("#settings-list", ListView)
        index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.row is not None and e.row.key == "max_entries"
        )
        listing.index = index  # scroll the row into view first (two-cell headings raise the fold)
        await self.pilot.pause()
        await self.pilot.click(listing.children[index], offset=(2, 0))  # button 1
        await self.pilot.pause()
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, PromptScreen)
        self.assertEqual(listing.index, index)  # and the cursor moved, as the list always did

    # -- malformed configuration safety -----------------------------------------------------

    async def test_a_broken_config_file_reopens_as_defaults_and_the_app_writes_valid_json(self) -> None:
        config_dir = self.root / "config" / "nhsd"
        config_dir.mkdir(parents=True)
        (config_dir / "config.json").write_text("{ oops, not json", encoding="utf-8")
        # The running desktop booted before the file existed; simulate the *next* boot reading it.
        service = ConfigService()
        loaded = service.load()
        self.assertTrue(service.warnings)  # §6: a visible warning, defaults, no crash
        self.assertEqual(loaded.files.max_entries, 2000)
        # A settings edit on top of that file lands as clean, valid JSON (§6 round trip).
        view = await self._open_settings()
        row = self._row(view, "notify", "history_limit")
        view.edit(row)
        await self.pilot.pause(0.1)
        await self.pilot.pause()
        await self._type("42")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertTrue(await self._wait_persist(view, True))
        written = json.loads((config_dir / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(written, {"notify": {"history_limit": 42}})

    # -- navigation through the real list ---------------------------------------------------

    async def test_cursor_and_enter_reach_a_row_through_the_list_view(self) -> None:
        view = await self._open_settings()
        listing = view.query_one("#settings-list")
        # General is open; find show_clock's entry in the pane, park the cursor, press enter —
        # the same route a keyboard user takes (P5's ListView/ListItem rules apply: headers skipped).
        index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.row is not None and e.row.key == "show_clock"
        )
        listing.index = index
        self.assertIsNotNone(view.selected_row())
        self.assertEqual(view.selected_row().key, "show_clock")
        await self.pilot.press("enter")
        self.assertTrue(await self._wait_changes(view, 1))
        self.assertFalse(self.workspace.config.shell.show_clock)


def section_to_category(section: str) -> str:
    """Where a schema section lives, read from the table itself — not a second map (§6)."""
    for category in CATEGORIES:
        for group in category.groups:
            if any(ref.startswith(section + ".") for ref in group.refs):
                return category.id
    raise AssertionError(f"no category shows the {section} section (coverage test must already fail)")


class GridTableTest(unittest.TestCase):
    """The table (§2 of the layout pass): aligned columns, modular grid, narrow degradation.

    Rendered through the view's own helpers with the pane width forced — the arithmetic is the
    product, and no live window is needed to prove a column starts where it starts.
    """

    class Stub:
        def __init__(self, config: Config) -> None:
            self.config = config
            self.theme = None
            self.notify = None
            self.config_service = None

    def view(self, width: int, category: str = "system") -> SettingsView:
        cfg = Config(system=SystemSettings(sample_seconds=7.5))
        view = SettingsView(self.Stub(cfg))
        view._category_index = next(
            i for i, candidate in enumerate(CATEGORIES) if candidate.id == category
        )
        view._build_entries()
        view._pane_width = lambda: width  # the real method reads the mounted list's region
        view._compute_grid()
        return view

    def _lines(self, view: SettingsView):
        out = [view._head_text()]
        for entry in view.pane_entries():
            if entry.kind == "row" and entry.row is not None:
                out.append(view._row_text(entry.row))
            elif entry.kind == "theme":
                out.append(view._theme_text(entry.value))
        return out

    def test_columns_align_at_every_measured_column_count(self) -> None:
        for width in (62, 48, 44, 36, 24, 21):  # default window, floors, and below
            view = self.view(width)
            lines = self._lines(view)
            self.assertTrue(lines)
            lengths = {line.cell_len for line in lines}
            self.assertEqual(len(lengths), 1, f"rows disagree on width {width}: {lengths}")
            self.assertLessEqual(
                lengths.pop(), width, f"the table overflowed a {width}-cell pane (wrap risk)"
            )
            seps = {line.plain.count("│") for line in lines}
            self.assertEqual(len(seps), 1, f"grid lines disagree at width {width}: {seps}")

    def test_hiding_the_grid_moves_no_column(self) -> None:
        """§2's modularity demand: `GRID_SEP = " "` is the whole borderless-style change."""
        from nhsd.apps.settings import view as settings_view

        view = self.view(48)
        with_grid = [line.plain for line in self._lines(view)]
        with mock.patch.object(settings_view, "GRID_SEP", " "):
            view._compute_grid()
            borderless = [line.plain for line in self._lines(view)]
        self.assertEqual(len(with_grid), len(borderless))
        for bordered, bare in zip(with_grid, borderless):
            self.assertEqual(bordered.replace("│", " "), bare)

    def test_long_values_truncate_and_names_stay_whole(self) -> None:
        view = self.view(62, category="files")
        row = next(e.row for e in view.pane_entries() if e.row and e.row.key == "root")
        view._config.files.root = "/very/long/path/beyond/the/column/" + "x" * 40
        view._compute_grid()
        line = view._row_text(row)
        self.assertLessEqual(line.cell_len, 62)
        self.assertIn("root", line.plain)  # names own their column; values yield to the cell

    def test_the_state_column_reaches_the_edge_when_narrow(self) -> None:
        view = self.view(21)
        self.assertTrue(view._grid["narrow"], "the pane must drop the glyphs, not the columns")
        line = view._row_text(
            next(e.row for e in view.pane_entries() if e.row and e.row.key == "sample_seconds")
        )
        self.assertLessEqual(line.cell_len, 21)
        self.assertEqual(line.plain.rstrip()[-1], "-")  # the marker is the last cell it owns

    def test_every_category_plans_and_paints_at_the_floor_width(self) -> None:
        """One gate for all nine panes: no exceptions, uniform widths, nothing overflowing."""
        for category in CATEGORIES:
            view = self.view(30, category=category.id)
            lines = self._lines(view)
            self.assertTrue(lines, category.id)
            lengths = {line.cell_len for line in lines}
            self.assertEqual(len(lengths), 1, f"{category.id}: ragged rows {lengths}")
            self.assertLessEqual(lengths.pop(), 30, category.id)


class SectionHeadingUnitTest(unittest.TestCase):
    """The heading treatment: rule above, underlined name below — understated, consistent.

    Pure rendering probes — the shape, style and span of each group heading, across every
    category and at the narrow widths where the whole table shrinks.
    """

    class Stub:
        def __init__(self, config: Config) -> None:
            self.config = config
            self.theme = None
            self.notify = None
            self.config_service = None

    def view(self, category: str, width: int = 60) -> SettingsView:
        view = SettingsView(self.Stub(default_config()))
        view._category_index = next(
            i for i, candidate in enumerate(CATEGORIES) if candidate.id == category
        )
        view._build_entries()
        view._pane_width = lambda: width
        view._compute_grid()
        return view

    def test_every_heading_is_a_rule_line_over_an_underlined_name(self) -> None:
        for category in CATEGORIES:
            view = self.view(category.id)
            for entry in view.pane_entries():
                if entry.kind != "header":
                    continue
                text = view._section_head_text(entry.label)
                lines = text.plain.splitlines()
                self.assertEqual(len(lines), 2, f"{category.id}/{entry.label}: rule + heading")
                rule, heading = lines
                self.assertTrue(rule and set(rule) == {"─"}, f"{category.id}: rule not a line")
                self.assertEqual(entry.label, heading, f"{category.id}: heading text moved")

    def test_the_rule_spans_the_table_and_the_heading_is_bold_underline(self) -> None:
        view = self.view("general")
        entry = next(e for e in view.pane_entries() if e.kind == "header")
        text = view._section_head_text(entry.label)
        rule = text.plain.splitlines()[0]
        self.assertEqual(len(rule), view._grid["total"], "the rule spans exactly the table")
        # the rule carries only the dim style (subtle); the heading only bold underline.
        rule_style = next(str(s.style) for s in text.spans if s.start == 0)
        heading_style = next(str(s.style) for s in text.spans if s.start > 0)
        self.assertEqual(rule_style, "dim")
        self.assertEqual(heading_style, "bold underline")

    def test_headings_stay_within_a_narrow_pane(self) -> None:
        from rich.cells import cell_len as _cell_len

        for width in (24, 21, 18):
            view = self.view("files", width=width)  # two groups -> two headings
            heads = [e for e in view.pane_entries() if e.kind == "header"]
            self.assertTrue(heads)
            for entry in heads:
                text = view._section_head_text(entry.label)
                rule = text.plain.splitlines()[0]
                self.assertLessEqual(_cell_len(rule), width, f"rule overflowed width {width}")
                self.assertEqual(_cell_len(rule), view._grid["total"])

    def test_the_heading_outranks_a_setting_key_without_colour(self) -> None:
        """Underline is the one distinction the keys do not carry; neither uses a colour."""
        view = self.view("general")
        head = next(e for e in view.pane_entries() if e.kind == "header")
        heading = view._section_head_text(head.label)
        row = next(e.row for e in view.pane_entries() if e.row and e.row.key == "show_clock")
        key_line = view._row_text(row)
        self.assertTrue(any("underline" in str(s.style) for s in heading.spans))
        self.assertFalse(any("underline" in str(s.style) for s in key_line.spans))
        for span in list(heading.spans) + list(key_line.spans):
            style = str(span.style).lower()
            self.assertNotIn("red", style)
            self.assertNotIn("green", style)
            self.assertNotIn("blue", style)

    def test_first_heading_follows_the_column_header_directly(self) -> None:
        """No blank band between the table head and the first section: the rule is the seam."""
        view = self.view("general")
        kinds = [e.kind for e in view.pane_entries()]
        self.assertEqual(kinds[0], "grid-head")
        self.assertEqual(kinds[1], "header")

    def test_the_ai_pane_heads_its_four_groups(self) -> None:
        """§11 B1 superseded this: the AI pane has groups now, and the *machinery* claim the old
        test guarded — headings appear exactly when a category has more than one group, and a
        placeholder-only pane carries none — is what this asserts on the real table. The General
        category (two groups) shows the same heading shape; the appearance blurb line (rendered
        `info`) proves the no-headings path still exists for panes that earn it. §11 B2's Inline
        edits group took the heading count to three; IDE-AI-1's IDE panel group takes it to four —
        the machinery claim is unchanged."""
        view = self.view("ai")
        kinds = [e.kind for e in view.pane_entries()]
        self.assertEqual(kinds.count("header"), 4,
                         "Assistant, Endpoint, Inline edits and IDE panel head the pane")
        self.assertEqual(kinds[0], "grid-head", "rows make it a table — the header row belongs")
        general = self.view("general")
        general_category = next(c for c in CATEGORIES if c.id == "general")
        self.assertEqual(
            [e.label for e in general.pane_entries() if e.kind == "header"],
            [g.label for g in general_category.groups],
            "headings come from the table, in table order (no second map)",
        )


class ThemeOriginUnitTest(unittest.TestCase):
    """The `-` half of the state table, unit-proved against real service paths (§3)."""

    def setUp(self) -> None:
        from nhsd.services.theme import ThemeService, builtin_themes_dir

        self._tmp = tempfile.mkdtemp(prefix="nhsd-origin-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.user_dir = Path(self._tmp) / "themes"
        self.user_dir.mkdir()
        self.service = ThemeService(theme_dirs=[builtin_themes_dir(), self.user_dir])

    class Stub:
        def __init__(self, config, theme) -> None:
            self.config = config
            self.theme = theme
            self.notify = None
            self.config_service = None

    def view_with(self, name: str) -> SettingsView:
        cfg = Config(theme=ThemeSettings(name=name))
        return SettingsView(self.Stub(cfg, self.service))

    def row_of(self, view: SettingsView):
        return next(e.row for e in build_rows(view._config) if e.row and e.row.key == "name")

    def test_builtin_theme_non_default_reads_star(self) -> None:
        view = self.view_with("monokai")
        self.assertEqual(view._state_of(self.row_of(view)), "*")

    def test_user_theme_reads_dash_and_shadowing_the_default_still_reads_dash(self) -> None:
        (self.user_dir / "mine.json").write_text(
            json.dumps({"name": "mine", "colors": {"primary": "#010101"}}), encoding="utf-8"
        )
        (self.user_dir / "nhsd-night.json").write_text(
            json.dumps({"name": "nhsd-night", "colors": {"primary": "#020202"}}), encoding="utf-8"
        )
        mine = self.view_with("mine")
        self.assertEqual(mine._state_of(self.row_of(mine)), "-")
        # the sharpest case: the configured name IS the default word, but a USER file answers it
        shadow = self.view_with("nhsd-night")
        self.assertEqual(shadow._state_of(self.row_of(shadow)), "-")

    def test_default_unshadowed_theme_reads_empty(self) -> None:
        view = self.view_with("nhsd-night")
        self.assertEqual(view._state_of(self.row_of(view)), "")


class PaneResilienceTest(unittest.IsolatedAsyncioTestCase):
    """The panel mounted bare, at the sizes a terminal actually arrives with (§7, §8).

    Not hardcoded comfort: the window manager can deliver any area down to its own clamp, and a
    `SettingsView` straight onto a screen is exactly what an SSH box at 80×24 (or a dragged
    window) shows. Nothing may raise, the structure must survive, and editing must still reach
    the schema — even when there is no room to make it pretty.
    """

    class Stub:
        def __init__(self) -> None:
            self.config = default_config()
            self.theme = None
            self.notify = None
            self.config_service = None

    async def _mount_at(self, size: tuple[int, int]) -> tuple[App, SettingsView]:
        stub = self.Stub()

        class Harness(App[None]):
            ENABLE_COMMAND_PALETTE = False

            async def on_mount(self) -> None:
                await self.screen.mount(SettingsView(stub))

        app = Harness()
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            view = app.query_one(SettingsView)
            self.assertEqual(view.current_category.id, "general")
            self.assertTrue(view.query_one("#settings-nav", OptionList).options)
            for category_id in ("general", "appearance", "editor", "ai"):
                await view.select_category(category_id)
                kinds = {e.kind for e in view.pane_entries()}
                # Post-B1 reality: every one of these categories carries real rows — including
                # `ai`, whose provider rows joined the table — and every one of them must show
                # them even at the 46×13 floor (the pane degrades columns, never settings). The
                # AI pane's placeholder lines ride along; the *rows* are what must survive.
                self.assertTrue(kinds & {"row", "theme"}, f"{category_id} must show real rows")
                if category_id == "ai":
                    rows = [e.row for e in view.pane_entries() if e.row]
                    self.assertEqual(
                        [f"{r.section}.{r.key}" for r in rows],
                        ["ai.enabled", "ai.num_predict", "ai.base_url", "ai.protocol", "ai.model",
                         "ai.api_key", "ai.inline_instruction", "ai.inline_context_lines",
                         "ai.ide_plan_instruction", "ai.ide_build_instruction"],
                        "the narrow pane still paints exactly the ten real rows (§11 B2 joined "
                        "six; chunk AI-1's dialect and token took it to eight; IDE-AI-1's two "
                        "IDE-panel prompts take it to ten — the pane degrades "
                        "columns, never settings)",
                    )
            # Editing still works at this size — the prompt is a modal, never width-bound.
            row = view._rows_by_key()["notify.history_limit"]
            view.edit(row)
            await pilot.pause()
            self.assertIsInstance(app.screen, PromptScreen)
            app.pop_screen()  # leave no modal open across the run_test boundary
            await pilot.pause()
            return app, view

    async def test_the_panel_survives_the_supported_floor(self) -> None:
        await self._mount_at((80, 24))

    async def test_the_panel_survives_a_narrow_window(self) -> None:
        await self._mount_at((46, 13))


class BuiltinThemeFilesTest(unittest.TestCase):
    """The shipped theme set the picker depends on (§6: themes are files)."""

    def test_the_new_builtin_themes_are_valid_files(self) -> None:
        from nhsd.services.theme import ThemeService, builtin_themes_dir

        service = ThemeService(theme_dirs=[builtin_themes_dir()])
        definitions = service.discover()
        self.assertEqual(service.warnings, [], "a shipped file must never warn")
        for name in ("nhsd-night", "nhsd-day", "monokai", "solarized-dark", "solarized-light"):
            self.assertIn(name, definitions, f"{name} must ship as a discovered theme file")
        self.assertTrue(definitions["monokai"].dark)
        self.assertFalse(definitions["solarized-light"].dark)
        # Every built-in must build for *every* tier, ANSI included — the picker swatches the
        # same path the desktop paints with, so a tier that cannot build is a broken picker line.
        from nhsd.services.theme import Capability

        for definition in definitions.values():
            for capability in Capability:
                theme = definition.theme_for(capability)
                self.assertEqual(theme.name, definition.name)


class FloorSizeDesktopTest(unittest.IsolatedAsyncioTestCase):
    """The panel inside the smallest *supported desktop*: 80×24, window clamped by the WM (§7).

    Not a screenshot test — a behaviour test at the floor: the window opens, the rail lists
    every category inside whatever height the desk gives, rows stay editable, and the change
    still persists. If this breaks, SSH users on an SBC are locked out of their settings.
    """

    size = (80, 24)

    async def asyncSetUp(self) -> None:
        from tests.helpers import close_nhsd_handlers

        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-settings-floor-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self.patches = mock.patch.dict(os.environ, isolated_env(self.root), clear=False)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace: WorkspaceScreen = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover
            pass

    async def test_the_panel_is_fully_usable_at_80x24(self) -> None:
        await self.workspace.context.open_app("settings")
        await self.pilot.pause()
        view = self.workspace.window_manager.record_for_app("settings").content
        self.assertIsInstance(view, SettingsView)
        record = self.workspace.window_manager.record_for_app("settings")
        # The WM clamped the spec size into the desktop area; the window is still visible whole.
        self.assertGreaterEqual(record.cols, 40)
        self.assertGreaterEqual(record.rows, 12)
        # Every category opens and paints at least one real entry at this size.
        for category in CATEGORIES:
            await view.select_category(category.id)
            self.assertTrue(
                view.pane_entries(), f"category {category.id} painted nothing at the floor size"
            )
        # And the keyboard path still edits + persists: back to General, toggle, save.
        await view.select_category("general")
        listing = view.query_one("#settings-list", ListView)
        index = next(
            i for i, e in enumerate(view.pane_entries())
            if e.row is not None and e.row.key == "show_hostname"
        )
        listing.index = index
        await self.pilot.press("enter")
        settled = await wait_until(lambda: len(view.changes) >= 1, self.pilot, timeout=10)
        self.assertTrue(settled, "enter on a bool row did not apply at the floor size")
        self.assertFalse(self.workspace.config.shell.show_hostname)
        persisted = await wait_until(lambda: view.last_persist is True, self.pilot, timeout=10)
        self.assertTrue(persisted, "the override did not persist at the floor size")
        written = json.loads((self.root / "config" / "nhsd" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(written, {"shell": {"show_hostname": False}})


class PresetDoorsFlowTest(unittest.IsolatedAsyncioTestCase):
    """P3: the export/import doors through the real desktop (E-R2/E-R3/E-R5/E-R6/E-R7).

    The harness is `SettingsDesktopTest`'s own pattern verbatim (the file's precedent: this
    class duplicates `asyncSetUp`/`_open_settings`/`_type` exactly as `FloorSizeDesktopTest`
    and `PaneResilienceTest` duplicate theirs — full desktop, sandboxed XDG roots, pilot
    drivers, nothing mocked below the dialog surface except where a call-count IS the claim).
    Every flow drives the pane the way a keyboard user does: category, cursor, `enter`, then
    the dialog's own keys.
    """

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        from tests.helpers import close_nhsd_handlers

        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-p3doors-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self.env = isolated_env(self.root)
        self.patches = mock.patch.dict(os.environ, self.env, clear=False)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace: WorkspaceScreen = self.app.screen
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover
            pass

    async def _open_settings(self) -> SettingsView:
        await self.workspace.context.open_app("settings")
        await self.pilot.pause()
        view = self.workspace.window_manager.record_for_app("settings").content
        self.assertIsInstance(view, SettingsView)
        return view

    async def _type(self, text: str) -> None:
        for char in text:
            await self.pilot.press(_character_to_key(char))

    async def _go_door(self, view: SettingsView, action: str) -> None:
        """Cursor onto one door line of the Presets pane and `enter` — the user's route."""
        await view.select_category("presets")
        await self.pilot.pause()
        index = next(
            i
            for i, entry in enumerate(view.pane_entries())
            if entry.kind == "door" and entry.value == action
        )
        listing = view.query_one("#settings-list", ListView)
        listing.index = index
        await self.pilot.press("enter")
        await self.pilot.pause()

    def _write_batch(self, name: str, document=None, *, raw: bytes | None = None) -> Path:
        target = self.root / name
        if raw is not None:
            target.write_bytes(raw)
        else:
            target.write_text(json.dumps(document), encoding="utf-8")
        return target

    def _config_file(self) -> Path:
        return self.root / "config" / "nhsd" / "config.json"

    async def _answer_prompt_with(self, path: Path) -> None:
        self.assertIsInstance(self.app.screen, PromptScreen)
        await self._type(str(path))
        await self.pilot.press("enter")
        await self.pilot.pause()

    async def _wait_review(self) -> PresetReviewScreen:
        settled = await wait_until(
            lambda: isinstance(self.app.screen, PresetReviewScreen), self.pilot, timeout=10
        )
        self.assertTrue(settled, "the review screen never opened")
        return self.app.screen

    def _review_text(self, screen: PresetReviewScreen) -> str:
        listing = screen.query_one("#presets-review-list")
        return " | ".join(str(child.content) for child in listing.children)

    # -- the pane ------------------------------------------------------------------------

    async def test_the_presets_pane_offers_the_two_doors_as_selectable_lines(self) -> None:
        view = await self._open_settings()
        await view.select_category("presets")
        entries = view.pane_entries()
        doors = [e for e in entries if e.kind == "door"]
        self.assertEqual([d.value for d in doors], ["export", "import"])
        listing = view.query_one("#settings-list", ListView)
        children = list(listing.children)
        for index, entry in enumerate(entries):
            if entry.kind == "door":
                self.assertIsInstance(children[index], SettingRow, "a door answers the mouse apart")
                self.assertFalse(children[index].disabled, "doors are selectable, headers are not")
            elif entry.kind == "info":
                self.assertTrue(children[index].disabled, "the blurb lines stay inert prose")
        self.assertEqual(view._first_selectable(), next(
            i for i, e in enumerate(entries) if e.kind == "door"
        ), "the cursor lands ON a door, not on the placeholder lines")

    # -- the export door -------------------------------------------------------------------

    async def test_export_blank_answer_writes_the_default_path_after_confirming(self) -> None:
        view = await self._open_settings()
        view._config.theme.name = "monokai"  # one honest override to carry
        await self._go_door(view, "export")
        self.assertIsInstance(self.app.screen, PromptScreen)
        await self.pilot.press("enter")  # blank = "use the default" — confirmed, never guessed
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, ConfirmScreen)
        await self.pilot.press("enter")  # yes
        settled = await wait_until(lambda: view.last_export is not None, self.pilot, timeout=10)
        self.assertTrue(settled, "the export worker never answered")
        self.assertIsNone(view.last_export["failure"])
        target = self.root / "nhsd-presets.json"
        self.assertEqual(view.last_export["path"], str(target))
        self.assertTrue(target.is_file())
        document = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(document["version"], 1)
        self.assertIn({"key": "theme.name", "value": "monokai"}, document["presets"])
        self.assertEqual(oct(target.stat().st_mode & 0o600), oct(0o600), "owner-only (E-R5)")
        self.assertEqual(
            [p.name for p in self.root.iterdir() if p.name.startswith(".nhsd-presets")],
            [], "the atomic writer left no temp behind",
        )

    async def test_export_over_an_existing_file_defaults_to_keep(self) -> None:
        target = self.root / "nhsd-presets.json"
        target.write_bytes(b"SENTINEL-BYTES")
        view = await self._open_settings()
        await self._go_door(view, "export")
        await self.pilot.press("enter")  # blank → default path
        await self.pilot.pause()
        await self.pilot.press("enter")  # confirm the default
        settled = await wait_until(
            lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot, timeout=10
        )
        self.assertTrue(settled, "the clobber dialog never opened")
        await self.pilot.press("enter")  # enter answers the FIRST option: keep
        settled = await wait_until(lambda: view.last_export is not None, self.pilot, timeout=10)
        self.assertTrue(settled)
        self.assertTrue(view.last_export.get("declined"), "decline is the default (E-R5/P2 W-R5)")
        self.assertEqual(target.read_bytes(), b"SENTINEL-BYTES", "not silently clobbered")

    async def test_export_replace_r_writes_a_valid_envelope(self) -> None:
        target = self.root / "nhsd-presets.json"
        target.write_bytes(b"SENTINEL-BYTES")
        view = await self._open_settings()
        view._config.files.max_entries = 1234
        await self._go_door(view, "export")
        await self.pilot.press("enter")
        await self.pilot.pause()
        await self.pilot.press("enter")
        self.assertTrue(
            await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot, timeout=10)
        )
        await self.pilot.press("r")  # the explicit replace answer
        settled = await wait_until(lambda: view.last_export is not None, self.pilot, timeout=10)
        self.assertTrue(settled, view.last_export)
        self.assertIsNone(view.last_export["failure"])
        self.assertGreater(view.last_export["count"], 0, "a real write happened")
        document = json.loads(target.read_text(encoding="utf-8"))
        self.assertIn({"key": "files.max_entries", "value": 1234}, document["presets"])

    async def test_export_esc_cancels_at_every_step_and_writes_nothing(self) -> None:
        """`PromptScreen` answers esc and empty-enter identically (`""` — its contract since
        P2), so the door confirms a blank answer rather than guessing; cancel therefore answers
        at BOTH steps, and nothing is ever written without the second yes."""
        view = await self._open_settings()
        await self._go_door(view, "export")
        self.assertIsInstance(self.app.screen, PromptScreen)
        await self.pilot.press("escape")
        await self.pilot.pause()
        self.assertIsInstance(self.app.screen, ConfirmScreen)  # the default-path confirm
        await self.pilot.press("escape")  # cancel there instead
        await self.pilot.pause()
        self.assertNotIsInstance(self.app.screen, (PromptScreen, ConfirmScreen, ChoiceScreen))
        self.assertIsNone(view.last_export)
        self.assertFalse((self.root / "nhsd-presets.json").exists())

    # -- the import door ---------------------------------------------------------------------

    async def test_import_decline_changes_and_renames_nothing(self) -> None:
        source = self._write_batch("imp.json", {"version": 1, "presets": [
            {"key": "theme.name", "value": "monokai"},
            {"key": "shell.workspaces", "value": 3},
        ]})
        before = source.read_bytes()
        view = await self._open_settings()
        await self._go_door(view, "import")
        await self._answer_prompt_with(source)
        screen = await self._wait_review()
        text = self._review_text(screen)
        self.assertIn("theme.name", text, "the review lists every pair (E-R3)")
        self.assertIn("shell.workspaces", text)
        await self.pilot.press("escape")  # decline
        settled = await wait_until(lambda: view.last_import is not None, self.pilot, timeout=10)
        self.assertTrue(settled)
        self.assertTrue(view.last_import.get("declined"))
        self.assertEqual(view._config.theme.name, "nhsd-night", "nothing applied (E-R3)")
        self.assertEqual(view._config.shell.workspaces, 2)
        self.assertFalse(self._config_file().exists(), "zero writes")
        self.assertEqual(source.read_bytes(), before, "zero renames, the file stays as found")
        applied = self.root / "state" / "nhsd" / "presets.applied.json"
        self.assertFalse(applied.exists(), "the boot path was never involved")

    async def test_import_confirm_applies_lives_with_one_save_and_persists(self) -> None:
        source = self._write_batch("imp.json", {"version": 1, "presets": [
            {"key": "theme.name", "value": "monokai"},
            {"key": "shell.workspaces", "value": 3},
        ]})
        before = source.read_bytes()
        view = await self._open_settings()
        await self._go_door(view, "import")
        await self._answer_prompt_with(source)
        await self._wait_review()
        service = self.workspace.config_service
        self.assertIs(view._desktop.config_service, service, "the panel persists through THE service")
        with mock.patch.object(service, "save", wraps=service.save) as save:
            await self.pilot.press("enter")  # review: apply
            self.assertTrue(
                await wait_until(lambda: view.last_import is not None, self.pilot, timeout=10)
            )
            self.assertTrue(await wait_until(lambda: view.last_persist is True, self.pilot, timeout=10))
        self.assertEqual(save.call_count, 1, "ONE ConfigService.save() for the whole batch (E-R2)")
        self.assertEqual(view._config.theme.name, "monokai")
        self.assertEqual(view._config.shell.workspaces, 3)
        self.assertEqual(sorted(view.last_import["applied"]), ["shell.workspaces", "theme.name"])
        self.assertEqual(view.last_import["refused"], [])
        self.assertIn("theme.name", [change[0] for change in view.changes], "panel-identical record")
        # changed-signal fan-out as today: `theme.name` is LIVE, the desktop actually repaints.
        self.assertTrue(
            await wait_until(lambda: self.app.theme == "monokai", self.pilot, timeout=10),
            "the config.changed hand never moved the live theme",
        )
        written = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(written, {"shell": {"workspaces": 3}, "theme": {"name": "monokai"}})
        self.assertEqual(source.read_bytes(), before, "an applied door never retires its file")

    async def test_import_ai_enabled_review_states_the_armed_door_and_the_owner_phrase(self) -> None:
        source = self._write_batch("imp.json", {"version": 1, "presets": [
            {"key": "ai.enabled", "value": True},
            {"key": "ai.base_url", "value": "http://lesath:11434"},
        ]})
        view = await self._open_settings()
        await self._go_door(view, "import")
        await self._answer_prompt_with(source)
        screen = await self._wait_review()
        texts = [str(child.content) for child in screen.query(Static)]
        whole = " ".join(texts) + " " + self._review_text(screen)
        self.assertIn("check carefully before proceeding", whole, "the owner's exact words (E-R3)")
        self.assertIn("http://lesath:11434", whole, "the effective base_url is stated")
        self.assertIn("network door", whole)
        await self.pilot.press("n")  # decline — arming stays a decision, never a surprise
        self.assertTrue(await wait_until(lambda: view.last_import is not None, self.pilot, timeout=10))
        self.assertFalse(view._config.ai.enabled, "declined means unchanged")
        # And confirmed, the result line names the armed door exactly as boot's report does:
        await self._go_door(view, "import")
        await self._answer_prompt_with(source)
        await self._wait_review()
        await self.pilot.press("y")
        self.assertTrue(await wait_until(lambda: view.last_import and view.last_import.get("applied"), self.pilot, timeout=10))
        notes = " ".join(view.last_import["notes"])
        self.assertIn("the network door is armed", notes)
        self.assertIn("http://lesath:11434", notes, "post-batch effective answer (R5)")
        self.assertTrue(view._config.ai.enabled, "confirmed applies live — the review armed it")

    async def test_import_names_restart_and_new_window_knobs_never_claims_them_live(self) -> None:
        source = self._write_batch("imp.json", {"version": 1, "presets": [
            {"key": "shell.show_clock", "value": False},          # RESTART-tagged
            {"key": "files.scan_batch", "value": 512},            # NEW_WINDOW-tagged
            {"key": "keys.map", "value": {"close_active": "ctrl+shift+x"}},  # mount-time only
        ]})
        view = await self._open_settings()
        await self._go_door(view, "import")
        await self._answer_prompt_with(source)
        await self._wait_review()
        await self.pilot.press("enter")
        self.assertTrue(await wait_until(lambda: view.last_import is not None, self.pilot, timeout=10))
        outcome = view.last_import
        self.assertEqual(sorted(outcome["applied"]),
                         ["files.scan_batch", "keys.map", "shell.show_clock"])
        self.assertEqual(sorted(outcome["restart"]), ["keys.map", "shell.show_clock"],
                         "restart knobs NAMED — keys.map reaches Textual only at mount "
                         "(workspace.py:342), and no hot-reload is invented (E-R2)")
        self.assertEqual(outcome["new_window"], ["files.scan_batch"])
        self.assertEqual(outcome["new_launch"], [])
        self.assertEqual(view._config.keys.map, {"close_active": "ctrl+shift+x"},
                         "applied to the config; effective from the next mount")

    async def test_import_ai_api_key_pair_is_refused_by_rule_and_never_persisted(self) -> None:
        source = self._write_batch("imp.json", {"version": 1, "presets": [
            {"key": "ai.api_key", "value": "sk-FileCarried"},
            {"key": "theme.name", "value": "monokai"},
        ]})
        view = await self._open_settings()
        await self._go_door(view, "import")
        await self._answer_prompt_with(source)
        await self._wait_review()
        await self.pilot.press("enter")
        self.assertTrue(await wait_until(lambda: view.last_persist is True, self.pilot, timeout=10))
        outcome = view.last_import
        self.assertEqual([row["key"] for row in outcome["refused"]], ["ai.api_key"])
        self.assertIn("§9", outcome["refused"][0]["reason"], "the rule names itself")
        self.assertIsNone(view._config.ai.api_key, "R3 holds through the door too")
        written = json.loads(self._config_file().read_text(encoding="utf-8"))
        self.assertEqual(written, {"theme": {"name": "monokai"}}, "no secret ever reaches the file")

    async def test_import_of_a_corrupt_file_is_a_named_refusal_with_no_review(self) -> None:
        source = self._write_batch("bad.json", raw=b"{oops not json")
        view = await self._open_settings()
        await self._go_door(view, "import")
        await self._answer_prompt_with(source)
        settled = await wait_until(lambda: view.last_import is not None, self.pilot, timeout=10)
        self.assertTrue(settled)
        self.assertIn("invalid JSON", view.last_import["fatal"])
        self.assertNotIsInstance(self.app.screen, PresetReviewScreen, "no review, nothing applied")
        self.assertFalse(self._config_file().exists(), "zero writes (E-R5)")
        self.assertEqual(source.read_bytes(), b"{oops not json", "the file stays exactly as found")
        self.assertEqual(view.changes, [], "the live config never moved")

    async def test_import_of_an_empty_batch_is_named_and_changes_nothing(self) -> None:
        source = self._write_batch("none.json", {"version": 1, "presets": []})
        view = await self._open_settings()
        await self._go_door(view, "import")
        await self._answer_prompt_with(source)
        settled = await wait_until(lambda: view.last_import is not None, self.pilot, timeout=10)
        self.assertTrue(settled)
        self.assertTrue(view.last_import.get("empty"))
        self.assertNotIsInstance(self.app.screen, PresetReviewScreen)
        self.assertFalse(self._config_file().exists())
        self.assertEqual(view.changes, [])

    async def test_right_click_on_a_door_line_is_inert(self) -> None:
        view = await self._open_settings()
        await view.select_category("presets")
        await self.pilot.pause()
        listing = view.query_one("#settings-list", ListView)
        index = next(
            i for i, entry in enumerate(view.pane_entries()) if entry.kind == "door"
        )
        await self.pilot.click(listing.children[index], offset=(2, 0), button=3)
        await self.pilot.pause()
        await self.pilot.pause()
        self.assertNotIsInstance(self.app.screen, ConfirmScreen, "a door has no default to reset")
        self.assertNotIsInstance(self.app.screen, (PromptScreen, ChoiceScreen))
        self.assertEqual(view.changes, [])


if __name__ == "__main__":
    unittest.main()
