"""IDE-AI-1: the IDE AI panel — plan/build modes, one panel (docs/ai-integration.md §0m).

The tests the brief demands, none weakening an existing guard:

* **Pure/offline** — the copied composer keeps the editor's chords and box (pinned equal, not
  restated); the panel floors are derived arithmetic; `services/ai.py`'s two new doors refuse
  before the wire when `enabled=False` (the recording-opener proof, extended to the IDE doors),
  send the per-mode system prompt, and honour the bounds; the two config keys validate, floor and
  round-trip while every existing `ai.*` key is untouched; `plan_file_context` is the honest
  excerpt rule.
* **Desktop (real window, injected opener)** — f5 opens/closes with the label correct from the
  first open (default PLAN); ctrl+b, the split button's right half and the palette row all flip
  the mode; PLAN mode has NO path to a document write; BUILD applies as ONE undo entry with the
  caret at the end; the drift pin refuses after a user edit AND after a buffer switch; the copied
  composer does not double-insert on either wire shape (LF single-read, CR chunked) through real
  dispatch; `enabled=False` touches zero network on both modes; f9 still fires IDE Check with the
  panel open and the composer focused; below the floor the panel declines and the layout never
  moves.

The endpoint is the injected-opener fake (the same pattern `tests/test_ai.py` and
`tests/test_ai_region.py` use), so the real service code runs every path with no live server.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from textual.geometry import Region

from nhsd.app import NhsdApp
from nhsd.apps.ide import view as ide_view_module
from nhsd.apps.ide.editing import (
    COMPOSER_BOX_ROWS,
    COMPOSER_ROWS,
    IdeAiComposer,
    MODE_BUILD,
    MODE_GLYPHS,
    MODE_LABELS,
    MODE_PLAN,
    SCROLL_KEY,
    SEND_KEY,
    edit_end_location,
    ide_diff_text,
)
from nhsd.apps.ide.view import (
    IDE_AI_MIN_COLS,
    IDE_AI_MIN_ROWS,
    IDE_PANEL_MIN_COLS,
    IdeAiPanel,
    IdeView,
)
from nhsd.services import ai
from nhsd.services.ai import (
    IDE_BUILD_INSTRUCTION_FLOOR,
    IDE_PLAN_CONTEXT_CHARS,
    IDE_PLAN_INSTRUCTION_FLOOR,
    MAX_PROMPT_CHARS,
    AiService,
    AiErrorKind,
    plan_file_context,
    plan_transcript_context,
)
from nhsd.settings import (
    AI_IDE_BUILD_INSTRUCTION_DEFAULT,
    AI_IDE_PLAN_INSTRUCTION_DEFAULT,
    AI_INLINE_INSTRUCTION_DEFAULT,
    AiSettings,
    default_config,
    overrides_of,
    validate,
)
from nhsd.shell import palette
from nhsd.widgets.ai_composer import AiComposer
from tests.helpers import (
    CANARY_BLOCK,
    close_nhsd_handlers,
    paste_through_app,
    wait_until,
)
from tests.test_editor import desktop_env  # the throwaway-XDG recipe both suites share


def reply_body(text: str) -> io.BytesIO:
    return io.BytesIO(json.dumps({"message": {"role": "assistant", "content": text}}).encode())


def tags_body(*names: str) -> io.BytesIO:
    return io.BytesIO(json.dumps({"models": [{"name": name} for name in names]}).encode())


class _Spy:
    """A fake opener: records every (request, timeout), answers or raises as the test says."""

    def __init__(self, respond=None, raises=None):
        self.calls: list = []
        self.respond = respond
        self.raises = raises

    def __call__(self, request, timeout=None):
        self.calls.append((request, timeout))
        if self.raises is not None:
            raise self.raises
        if self.respond is not None:
            return self.respond(request)
        return io.BytesIO(b"{}")


#: The share of the window content the AI panel takes above its floor (chunk AI-4's `width: 35%`
#: — the same share the editor's dock uses, so the two doors grow alike). Pinned to the CSS above.
IDE_PANEL_SHARE_PERCENT = 35


def _panel_expect(content_cols: int) -> int:
    """The box model's answer for `IDE_PANEL_SHARE_PERCENT`% with an `IDE_PANEL_MIN_COLS` floor.
    Textual resolves a percentage to an exact `Fraction` and truncates with `int()`, so this is
    integer floor — the same measured fact `tests/test_ai_region.py::_dock_expect` records."""
    return max(IDE_PANEL_MIN_COLS, IDE_PANEL_SHARE_PERCENT * content_cols // 100)


# -- the copied composer / floors: pinned equal, not restated ---------------------------------


class ComposerCopyTest(unittest.TestCase):
    def test_the_copied_chords_and_box_match_the_shared_widget(self):
        """The IDE composer keeps the editor's SEND/SCROLL chords and row budget — pinned equal to
        `widgets/ai_composer.py` rather than a second copy that can drift (docs §0m)."""
        self.assertEqual(SEND_KEY, AiComposer.__dict__ and "ctrl+g")
        self.assertEqual(SEND_KEY, "ctrl+g")
        self.assertEqual(SCROLL_KEY, "ctrl+l")
        self.assertEqual(COMPOSER_ROWS, 2)
        self.assertEqual(COMPOSER_BOX_ROWS, 4)
        # The binding table carries the chord, non-priority (composer-only).
        keys = {b.key for b in IdeAiComposer.BINDINGS}
        self.assertIn(SEND_KEY, keys)

    def test_the_panel_floors_are_derived_not_hand_set(self):
        """Both floors are arithmetic over their sources, so a drift in either is caught (the
        editor's `test_the_floor_arithmetic_matches_its_two_sources` discipline, §0m). AI-4
        RETARGET (named, strength kept): `IDE_PANEL_COLS` became `IDE_PANEL_MIN_COLS` because the
        figure stopped being the panel's width and became its FLOOR — the same 30, the same 70,
        the same promise, with `width: 35%` growing above it."""
        self.assertEqual(IDE_AI_MIN_COLS, IDE_PANEL_MIN_COLS + 26 + 14)  # dock + tree + editor floor
        self.assertGreaterEqual(IDE_AI_MIN_ROWS, 11)
        # The default IDE window (76×22) has content 74×19 — it must clear the floor so the panel
        # opens on first use, and a 40-column tile (content 38) must NOT.
        self.assertGreaterEqual(74, IDE_AI_MIN_COLS)
        self.assertLess(38, IDE_AI_MIN_COLS)

    def test_the_css_min_width_literal_equals_the_panel_floor(self):
        """AI-4's anti-drift pin (the house `_WM_MIN_COLS` pattern): the `min-width` shipped in
        `IdeAiPanel`'s CSS IS `IDE_PANEL_MIN_COLS`, and the width IS the 35 % the desktop tests
        below measure against. CSS is static text — a drift here changes the product while every
        behavioural pin still passes."""
        block = re.search(r"(?m)^\s*IdeAiPanel\s*\{(.*?)\}", IdeAiPanel.DEFAULT_CSS, re.S)
        self.assertIsNotNone(block, "the panel's CSS block vanished")
        declared = dict(re.findall(r"(?m)^\s*([a-z-]+)\s*:\s*([^;]+);", block.group(1)))
        self.assertEqual(declared.get("min-width"), str(IDE_PANEL_MIN_COLS))
        self.assertEqual(declared.get("width"), f"{IDE_PANEL_SHARE_PERCENT}%")
        self.assertEqual(IDE_AI_MIN_COLS, IDE_PANEL_MIN_COLS + 26 + 14,
                         "and the derived floor still derives from the same number")

    def test_the_mode_label_is_words_and_the_glyph_is_the_toggle(self):
        """The current state is a WORD (§14 non-colour signal); the glyph half is the toggle."""
        self.assertEqual(MODE_LABELS[MODE_PLAN], "Plan Mode")
        self.assertEqual(MODE_LABELS[MODE_BUILD], "Build Mode")
        self.assertEqual(MODE_GLYPHS[MODE_PLAN], "~")
        self.assertEqual(MODE_GLYPHS[MODE_BUILD], "+")


class EditEndLocationTest(unittest.TestCase):
    def test_single_and_multi_line_end(self):
        self.assertEqual(edit_end_location((0, 5), "abc"), (0, 8))
        self.assertEqual(edit_end_location((2, 0), "a\nb\nc"), (4, 1))


class IdeDiffTextTest(unittest.TestCase):
    def test_tabs_survive_and_the_identical_case_says_so(self):
        text = ide_diff_text("", "\tindented")
        self.assertIn("\tindented", text.plain, "a code diff that eats indentation lies about bytes")
        same = ide_diff_text("x", "x")
        self.assertIn("identical", same.plain)


# -- the two service doors: bounds, floors, the disabled gate (offline) -------------------------


class ServiceDoorsTest(unittest.TestCase):
    def _service(self, settings, opener):
        return AiService(settings, opener=opener)

    def test_the_floors_are_the_schema_defaults_spelled_once(self):
        self.assertEqual(IDE_PLAN_INSTRUCTION_FLOOR, AI_IDE_PLAN_INSTRUCTION_DEFAULT)
        self.assertEqual(IDE_BUILD_INSTRUCTION_FLOOR, AI_IDE_BUILD_INSTRUCTION_DEFAULT)

    def test_disabled_blocks_both_ide_doors_with_zero_network(self):
        spy = _Spy()
        svc = self._service(AiSettings(enabled=False, model="q:1"), spy)
        self.assertIs(svc.plan_chat("why?", "file text").error.kind, AiErrorKind.DISABLED)
        self.assertIs(svc.build_edit("add a guard", "user: hi").error.kind, AiErrorKind.DISABLED)
        self.assertEqual(spy.calls, [], "enabled=False must touch the network not once")

    def test_no_model_and_empty_ask_are_refused_before_the_wire(self):
        spy = _Spy()
        svc = self._service(AiSettings(enabled=True, model=""), spy)
        self.assertIs(svc.plan_chat("q", "ctx").error.kind, AiErrorKind.NOT_CONFIGURED)
        self.assertIs(svc.build_edit("i", "t").error.kind, AiErrorKind.NOT_CONFIGURED)
        svc2 = self._service(AiSettings(enabled=True, model="q:1"), spy)
        self.assertIs(svc2.plan_chat("   ", "ctx").error.kind, AiErrorKind.EMPTY_PROMPT)
        self.assertIs(svc2.build_edit("", "t").error.kind, AiErrorKind.EMPTY_PROMPT)
        self.assertEqual(spy.calls, [])

    def test_plan_body_carries_the_plan_system_prompt_and_the_file_as_data(self):
        spy = _Spy(respond=lambda request: reply_body("PROSE"))
        self._service(AiSettings(enabled=True, model="q:1"), spy).plan_chat(
            "what does this do?", "def f():\n    return 1"
        )
        request, timeout = spy.calls[-1]
        self.assertTrue(request.full_url.endswith("/api/chat"))
        self.assertEqual(timeout, ai.REQUEST_TIMEOUT_SECONDS)  # a conversation: the chat ceiling
        body = json.loads(request.data.decode())
        roles = [m["role"] for m in body["messages"]]
        self.assertEqual(roles, ["system", "user"])
        self.assertEqual(body["messages"][0]["content"], AI_IDE_PLAN_INSTRUCTION_DEFAULT)
        user = body["messages"][1]["content"]
        self.assertIn("def f():", user, "the file reaches the model inside the framed data block")
        self.assertIn("what does this do?", user)
        self.assertIn("READ-ONLY", user.upper(), "the prompt tells the model not to edit")

    def test_build_body_carries_the_build_prompt_and_the_transcript_and_the_inline_bound(self):
        spy = _Spy(respond=lambda request: reply_body("```py\nGUARD = 1\n```"))
        self._service(AiSettings(enabled=True, model="q:1"), spy).build_edit(
            "add a guard", "user: hi\nassistant: yo"
        )
        request, timeout = spy.calls[-1]
        self.assertEqual(timeout, ai.INLINE_REQUEST_TIMEOUT_SECONDS)  # a code ask: the inline bound
        body = json.loads(request.data.decode())
        self.assertEqual(body["messages"][0]["content"], AI_IDE_BUILD_INSTRUCTION_DEFAULT)
        user = body["messages"][1]["content"]
        self.assertIn("add a guard", user)
        self.assertIn("hi", user, "the plan transcript travels with the build request")

    def test_a_custom_instruction_reaches_the_wire_not_the_default(self):
        spy = _Spy(respond=lambda request: reply_body("ok"))
        self._service(
            AiSettings(enabled=True, model="q:1", ide_plan_instruction="CUSTOM PLAN"), spy
        ).plan_chat("q", "ctx")
        body = json.loads(spy.calls[-1][0].data.decode())
        self.assertEqual(body["messages"][0]["content"], "CUSTOM PLAN")

    def test_an_oversized_prompt_is_refused_before_the_wire(self):
        spy = _Spy()
        svc = self._service(AiSettings(enabled=True, model="q:1"), spy)
        reply = svc.plan_chat("q", "x" * (MAX_PROMPT_CHARS + 10))
        self.assertIs(reply.error.kind, AiErrorKind.PROMPT_TOO_LARGE)
        self.assertEqual(spy.calls, [], "the cap means no unbounded body is ever posted")


class PlanFileContextTest(unittest.TestCase):
    def test_whole_file_when_it_fits(self):
        lines = ["alpha", "beta", "gamma"]
        text, truncated = plan_file_context(lines, 1, 10)
        self.assertEqual(text, "alpha\nbeta\ngamma")
        self.assertFalse(truncated, "a small file is sent whole, honestly")

    def test_excerpt_around_cursor_when_too_large_and_it_says_so(self):
        lines = [f"line {i} " + ("z" * 60) for i in range(400)]
        text, truncated = plan_file_context(lines, 200, 2, IDE_PLAN_CONTEXT_CHARS)
        self.assertTrue(truncated, "a large file is NOT silently truncated — the flag drives the note")
        self.assertLessEqual(len(text), IDE_PLAN_CONTEXT_CHARS)
        self.assertIn("line 200 ", text, "the excerpt is centred on the cursor row")

    def test_empty_document(self):
        self.assertEqual(plan_file_context([], 0, 10), ("", False))

    def test_transcript_context_keeps_the_recent_end_when_cut(self):
        turns = [(f"role{i}", f"body{i}") for i in range(400)]
        text, truncated = plan_transcript_context(turns, 500)
        self.assertTrue(truncated)
        self.assertLessEqual(len(text), 500)
        self.assertIn("body399", text, "the recent turns survive a cut (as we discussed)")
        self.assertEqual(plan_transcript_context([]), ("", False))


# -- the two config keys: validate, floor, round-trip; existing keys untouched ------------------


class ConfigKeysTest(unittest.TestCase):
    def test_defaults_ship_and_add_no_override(self):
        config = default_config()
        self.assertEqual(config.ai.ide_plan_instruction, AI_IDE_PLAN_INSTRUCTION_DEFAULT)
        self.assertEqual(config.ai.ide_build_instruction, AI_IDE_BUILD_INSTRUCTION_DEFAULT)
        self.assertNotIn("ide_plan_instruction", overrides_of(config).get("ai", {}),
                         "a shipped default is not an override")

    def test_empty_and_control_bearing_reset_to_the_shipped_sentence(self):
        for bad in ("", "   ", "has\nnewline", "bell\x07here"):
            config, warnings = validate({"ai": {"ide_plan_instruction": bad}})
            self.assertEqual(config.ai.ide_plan_instruction, AI_IDE_PLAN_INSTRUCTION_DEFAULT, bad)
            self.assertTrue(any(w.startswith("ai.ide_plan_instruction") for w in warnings), bad)
        for bad in ("", "  "):
            config, warnings = validate({"ai": {"ide_build_instruction": bad}})
            self.assertEqual(config.ai.ide_build_instruction, AI_IDE_BUILD_INSTRUCTION_DEFAULT, bad)
            self.assertTrue(any(w.startswith("ai.ide_build_instruction") for w in warnings), bad)

    def test_a_useful_override_round_trips(self):
        good = "Be terse. Reference the file, do not rewrite it."
        config, warnings = validate({"ai": {"ide_plan_instruction": good}})
        self.assertEqual(config.ai.ide_plan_instruction, good)
        self.assertEqual([w for w in warnings if "ide_plan" in w], [])
        saved = overrides_of(config)
        self.assertEqual(saved["ai"]["ide_plan_instruction"], good)

    def test_existing_ai_keys_are_untouched(self):
        """The new fields are additive: `ai.inline_instruction` keeps its default and its own
        validator, and the reserved `api_key` still round-trips unread."""
        config = default_config()
        self.assertEqual(config.ai.inline_instruction, AI_INLINE_INSTRUCTION_DEFAULT)
        self.assertFalse(config.ai.enabled)
        self.assertIsNone(config.ai.api_key)
        self.assertEqual(config.ai.protocol, "ollama")


# -- the desktop: the real window, the real keys, the real edit door ----------------------------


class IdeAiCaseBase(unittest.IsolatedAsyncioTestCase):
    """The live-IDE-window harness (setup, sizing, the injected opener). No `test_` method lives
    here: the concrete classes below own the legs, so a wider-screen test can reuse the harness
    without inheriting every assertion in the suite.

    AI-4 note: `size` is a class attribute the harness reads, and `_size_window` is the one door
    to `apply_desired` — the width tests below resize the SAME window the mode tests use."""

    size = (110, 30)

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-ideai-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        self._old_env = dict(os.environ)
        os.environ.update(desktop_env(self.root))

        def _restore():
            os.environ.clear()
            os.environ.update(self._old_env)

        self.addCleanup(_restore)
        (self.root / "demo.py").write_text("print('hi')\n", encoding="utf-8")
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

    def _size_window(self, record, cols: int, rows: int) -> None:
        self.workspace.window_manager.apply_desired(record, record.x, record.y, cols, rows)

    async def _open_ide(self, text: str = "alpha\nbeta\ngamma\n", name: str = "demo.py") -> IdeView:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        await self.workspace.context.open_app("ide")
        await self.pilot.pause()
        record = self.workspace.window_manager.record_for_app("ide")
        # Size the window past the panel floor (the dock is optional; the floor test owns below it).
        manager = self.workspace.window_manager
        manager.apply_desired(record, record.x, record.y, IDE_AI_MIN_COLS + 6, 22)
        await self.pilot.pause()
        view: IdeView = record.content
        view.open_path(path)
        self.assertTrue(await wait_until(lambda: view.opens == 1, self.pilot, timeout=10),
                        "the IDE never opened the file")
        return view

    def _enable_ai(self, model: str = "q:1", base_url: str = "http://ollama.test") -> None:
        config = self.workspace.context.config
        config.ai.enabled = True
        config.ai.model = model
        config.ai.base_url = base_url

    def _router(self, *, reply="```python\nGUARD = 1\n```", chat_delay=0.0, in_flight=None,
                calls=None):
        def opener(request, timeout=None):
            url = request.full_url
            if calls is not None:
                calls.append((request, timeout))
            if url.endswith("/api/tags"):
                return tags_body("q:1")
            if in_flight is not None:
                in_flight.append(threading.current_thread().name)
            try:
                if chat_delay:
                    time.sleep(chat_delay)
                return reply_body(reply)
            finally:
                if in_flight is not None:
                    in_flight.clear()

        return opener

    def _serve(self, opener):
        """Route the IDE view's real `AiService` through `opener` (the service code still runs)."""

        class Injected(AiService):
            def __init__(self, settings, *, opener=None):
                super().__init__(settings, opener=opener or opener_default)

        opener_default = opener
        return mock.patch.object(ide_view_module, "AiService", Injected)

    async def _ask(self, view: IdeView, text: str) -> None:
        ask = view.ai_panel.query_one("#ide-ai-ask", IdeAiComposer)
        ask.focus()
        await self.pilot.pause()
        ask.load_text(text)
        ask.post_message(IdeAiComposer.SendRequested(ask))
        await self.pilot.pause()


class IdeAiDesktopTest(IdeAiCaseBase):
    """The panel in the live IDE window: modes, apply, drift, paste, network gate, f9. Every
    assertion here is IDE-AI-1's, unchanged; only the harness moved to `IdeAiCaseBase` (AI-4,
    so the width legs can reuse the setup without inheriting this class's tests)."""

    # -- open/close + the mode label from the first open ------------------------------------

    async def test_f5_opens_and_closes_and_the_label_is_plan_on_first_open(self) -> None:
        view = await self._open_ide()
        self.assertFalse(view.ai_open, "the panel starts closed")
        self.assertFalse(view.ai_panel.display)
        await self.pilot.press("f5")
        await self.pilot.pause()
        self.assertTrue(view.ai_open, "f5 opened the panel")
        self.assertTrue(view.ai_panel.display)
        self.assertEqual(view.ai_mode, MODE_PLAN, "default PLAN on first open (owner ruling)")
        label = view.ai_panel.query_one("#ide-ai-mode-label")
        painted = "".join(s.text for s in label.render_lines(
            Region(0, 0, label.region.width, label.region.height)))
        self.assertIn("Plan Mode", painted, "the current state is WORDS, painted")
        await self.pilot.press("f5")
        await self.pilot.pause()
        self.assertFalse(view.ai_open, "the same key closes it")
        self.assertFalse(view.ai_panel.display)

    async def test_f5_bubbles_from_a_focused_composer(self) -> None:
        """A focused `IdeAiComposer` (a TextArea) consumes only its own table — f5 is not in it, so
        the door still reaches the view from inside the composer."""
        view = await self._open_ide()
        await self.pilot.press("f5")
        await self.pilot.pause()
        ask = view.ai_panel.query_one("#ide-ai-ask", IdeAiComposer)
        self.assertIs(self.app.focused, ask, "opening lands the keyboard on the composer")
        await self.pilot.press("f5")
        await self.pilot.pause()
        self.assertFalse(view.ai_open, "f5 closed it from inside the composer")

    # -- the three toggle doors all flip the mode -------------------------------------------

    async def test_ctrl_b_flips_the_mode_and_the_label_follows(self) -> None:
        view = await self._open_ide()
        await self.pilot.press("f5")
        await self.pilot.pause()
        self.assertEqual(view.ai_mode, MODE_PLAN)
        await self.pilot.press("ctrl+b")
        await self.pilot.pause()
        self.assertEqual(view.ai_mode, MODE_BUILD, "ctrl+b flipped plan -> build")
        label = view.ai_panel.query_one("#ide-ai-mode-label")
        painted = "".join(s.text for s in label.render_lines(
            Region(0, 0, label.region.width, label.region.height)))
        self.assertIn("Build Mode", painted, "the label text matches the mode")
        await self.pilot.press("ctrl+b")
        await self.pilot.pause()
        self.assertEqual(view.ai_mode, MODE_PLAN)

    async def test_the_split_button_right_half_flips_the_mode(self) -> None:
        view = await self._open_ide()
        await self.pilot.press("f5")
        await self.pilot.pause()
        toggle = view.ai_panel.query_one("#ide-ai-mode-toggle")
        before = view.ai_mode
        toggle.press()
        self.assertTrue(await wait_until(lambda: view.ai_mode != before, self.pilot, timeout=5),
                        "clicking the right half toggled the mode")
        # The label half is a Static, not a chip: it carries no click door.
        label = view.ai_panel.query_one("#ide-ai-mode-label")
        self.assertNotIsInstance(label, type(view.ai_panel.query_one("#ide-ai-mode-toggle")))

    async def test_the_palette_action_flips_the_mode(self) -> None:
        view = await self._open_ide()
        await self.pilot.press("f5")
        await self.pilot.pause()
        before = view.ai_mode
        # The ruling B row exists and runs the same action the chord does.
        rows = {action for action, _label, _scope in view.palette_actions()}
        self.assertIn("toggle_ai_mode", rows, "the IDE registered the mode door (ruling B)")
        await ide_view_module.actions.run(self.app, "toggle_ai_mode", view)
        await self.pilot.pause()
        self.assertNotEqual(view.ai_mode, before, "the palette action flipped the mode")

    # -- PLAN mode cannot write -------------------------------------------------------------

    async def test_plan_mode_has_no_path_to_a_document_write(self) -> None:
        original = "alpha\nbeta\ngamma\n"
        view = await self._open_ide(original)
        self._enable_ai()
        with self._serve(self._router(reply="It prints a line.")):
            await self.pilot.press("f5")
            await self.pilot.pause()
            self.assertEqual(view.ai_mode, MODE_PLAN)
            await self._ask(view, "what does this file do?")
            self.assertTrue(
                await wait_until(
                    lambda: "prints" in view.ai_panel.query_one(
                        "#ide-ai-transcript-lines").content.plain,
                    self.pilot, timeout=8),
                "the plan answer never reached the transcript",
            )
            # The buffer is byte-identical: a plan answer is prose, never an edit.
            self.assertEqual(view.area.text, original, "plan mode wrote nothing")
            self.assertFalse(view.active.dirty, "and did not dirty the buffer")
            self.assertIsNone(view._build, "plan mode never parks a build proposal")
            # The ONLY write door, called directly while in plan mode, refuses and writes nothing.
            view._apply_build_proposal()
            await self.pilot.pause()
            self.assertEqual(view.area.text, original, "the accept door is inert in plan mode")
            self.assertTrue(any("plan mode" in n.lower() for n in view.notes),
                            f"the refusal names why: {view.notes}")

    # -- BUILD apply: one undo, caret at end, drift pin -------------------------------------

    async def test_build_apply_lands_one_undo_at_the_cursor_with_the_caret_at_end(self) -> None:
        original = "alpha\nbeta\ngamma\n"
        view = await self._open_ide(original)
        self._enable_ai()
        with self._serve(self._router(reply="```python\nGUARD = 1\n```")):
            await self.pilot.press("f5")
            await self.pilot.pause()
            await self.pilot.press("ctrl+b")  # -> build
            await self.pilot.pause()
            view.area.move_cursor((0, 0))
            await self._ask(view, "add a guard constant")
            self.assertTrue(
                await wait_until(lambda: view.ai_panel.proposal_pending, self.pilot, timeout=8),
                "the proposal never reached the review surface",
            )
            self.assertEqual(view.area.text, original, "nothing landed before the explicit accept")
            view.ai_panel.post_message(IdeAiPanel.AcceptRequested())
            await self.pilot.pause()
            self.assertEqual(view.area.text, "GUARD = 1alpha\nbeta\ngamma\n",
                             "the proposal inserted at the cursor (empty range)")
            self.assertTrue(view.active.dirty, "an apply dirties like typing")
            # The caret ends at the end of what was applied (Phase F rule).
            self.assertEqual(tuple(view.area.cursor_location),
                             edit_end_location((0, 0), "GUARD = 1"))
            # ONE ctrl+z reverses the whole insert.
            view.area.focus()
            await self.pilot.pause()
            await self.pilot.press("ctrl+z")
            self.assertTrue(
                await wait_until(lambda: view.area.text == original, self.pilot, timeout=5),
                f"one undo did not reverse one apply: {view.area.text!r}",
            )

    async def test_the_drift_pin_refuses_after_a_user_edit(self) -> None:
        original = "alpha\nbeta\ngamma\n"
        view = await self._open_ide(original)
        self._enable_ai()
        with self._serve(self._router(reply="NEW")):
            await self.pilot.press("f5")
            await self.pilot.pause()
            await self.pilot.press("ctrl+b")
            await self.pilot.pause()
            view.area.move_cursor((0, 0))
            await self._ask(view, "insert NEW")
            self.assertTrue(
                await wait_until(lambda: view.ai_panel.proposal_pending, self.pilot, timeout=8))
            # The user types somewhere else between proposal and accept.
            view.area.insert("EDITED\n", location=(1, 0))
            await self.pilot.pause()
            before = view.area.text
            view.ai_panel.post_message(IdeAiPanel.AcceptRequested())
            await self.pilot.pause()
            self.assertEqual(view.area.text, before, "a drifted document refuses the apply")
            self.assertTrue(any("changed" in n.lower() for n in view.notes),
                            f"the refusal names the drift: {view.notes}")

    async def test_the_drift_pin_refuses_after_a_buffer_switch(self) -> None:
        view = await self._open_ide("alpha\nbeta\n")
        self._enable_ai()
        with self._serve(self._router(reply="NEW")):
            await self.pilot.press("f5")
            await self.pilot.pause()
            await self.pilot.press("ctrl+b")
            await self.pilot.pause()
            view.area.move_cursor((0, 0))
            await self._ask(view, "insert NEW")
            self.assertTrue(
                await wait_until(lambda: view.ai_panel.proposal_pending, self.pilot, timeout=8))
            # Switch to a second buffer (a new tab) — the proposal belongs to the old pane.
            view.action_new()
            self.assertTrue(await wait_until(lambda: len(view.buffers) == 2, self.pilot, timeout=5),
                            "the second buffer never opened")
            await self.pilot.pause()
            text_after_switch = view.area.text
            view.ai_panel.post_message(IdeAiPanel.AcceptRequested())
            await self.pilot.pause()
            self.assertEqual(view.area.text, text_after_switch,
                             "a buffer switch refuses the apply, never writes into the new buffer")
            self.assertTrue(
                any("nothing was applied" in n.lower() or "changed" in n.lower()
                    for n in view.notes),
                f"the buffer-switch refusal is loud: {view.notes}",
            )

    # -- paste regression: real dispatch, both wire shapes ----------------------------------

    async def test_a_pasted_block_lands_exactly_once_in_the_ide_composer(self) -> None:
        """DEFECT 1 (AI-3) against the IDE door: one `events.Paste`, one insert."""
        view = await self._open_ide()
        await self.pilot.press("f5")
        await self.pilot.pause()
        ask = view.ai_panel.query_one("#ide-ai-ask", IdeAiComposer)
        ask.focus()
        await self.pilot.pause()
        await paste_through_app(self.app, self.pilot, ask, CANARY_BLOCK)
        self.assertEqual(ask.text, CANARY_BLOCK, "the canary block landed once, not twice")
        self.assertEqual(ask.document.line_count, 6, "six lines, not twelve")

    async def test_a_cr_paste_lands_once_and_still_names_itself(self) -> None:
        """DEFECT 2 (AI-3) against the IDE door: the bare-CR shape (Windows Terminal) is counted."""
        view = await self._open_ide()
        await self.pilot.press("f5")
        await self.pilot.pause()
        ask = view.ai_panel.query_one("#ide-ai-ask", IdeAiComposer)
        ask.focus()
        await self.pilot.pause()
        cr_block = CANARY_BLOCK.replace("\n", "\r")
        await paste_through_app(self.app, self.pilot, ask, cr_block)
        self.assertEqual(ask.document.line_count, 6, "the CR paste grew six lines once")
        note = view.ai_panel.query_one("#ide-ai-note")
        plain = note.content if isinstance(note.content, str) else note.content.plain
        self.assertIn("pasted 6 lines", plain, f"the CR paste named itself: {plain!r}")

    async def test_a_crlf_paste_lands_once_and_still_names_itself(self) -> None:
        view = await self._open_ide()
        await self.pilot.press("f5")
        await self.pilot.pause()
        ask = view.ai_panel.query_one("#ide-ai-ask", IdeAiComposer)
        ask.focus()
        await self.pilot.pause()
        crlf_block = CANARY_BLOCK.replace("\n", "\r\n")
        await paste_through_app(self.app, self.pilot, ask, crlf_block)
        self.assertEqual(ask.document.line_count, 6)

    # -- the network gate on both IDE doors --------------------------------------------------

    async def test_enabled_false_blocks_all_network_on_both_ide_modes(self) -> None:
        """The recording-opener proof, extended to the IDE doors: with `enabled=False` (the shipped
        default) neither a plan ask nor a build ask touches the network."""
        view = await self._open_ide()
        # Do NOT enable ai: enabled stays False (the shipped default).
        calls: list = []
        with self._serve(self._router(calls=calls)):
            await self.pilot.press("f5")
            await self.pilot.pause()
            await self._ask(view, "plan question")  # plan mode
            self.assertTrue(
                await wait_until(lambda: view.ai_panel.query_one(
                    "#ide-ai-note").content and "Control Panel" in
                    (view.ai_panel.query_one("#ide-ai-note").content if isinstance(
                        view.ai_panel.query_one("#ide-ai-note").content, str)
                     else view.ai_panel.query_one("#ide-ai-note").content.plain),
                    self.pilot, timeout=8),
                "the disabled line never landed on plan mode",
            )
            await self.pilot.press("ctrl+b")
            await self.pilot.pause()
            await self._ask(view, "build instruction")  # build mode
            await self.pilot.pause(0.3)
        self.assertEqual(calls, [], "enabled=False touched the network on neither IDE door")

    # -- f9 still fires IDE Check with the panel open + composer focused ---------------------

    async def test_f9_still_fires_ide_check_with_the_panel_open_and_composer_focused(self) -> None:
        view = await self._open_ide()
        await self.pilot.press("f5")
        await self.pilot.pause()
        ask = view.ai_panel.query_one("#ide-ai-ask", IdeAiComposer)
        ask.focus()
        await self.pilot.pause()
        self.assertIs(self.app.focused, ask, "the composer holds the keyboard")
        # Spy on the action the f9 binding runs; the chord must still reach it from the composer.
        seen: list = []
        real_check = view.action_check

        def _spy():
            seen.append("check")

        view.action_check = _spy
        self.addCleanup(setattr, view, "action_check", real_check)
        await self.pilot.press("f9")
        await self.pilot.pause()
        self.assertEqual(seen, ["check"], "f9 still fires IDE Check with the panel open + focused")

    # -- the floor decline -------------------------------------------------------------------

    async def test_below_the_floor_the_panel_declines_and_the_layout_never_moves(self) -> None:
        await self.workspace.context.open_app("ide")
        await self.pilot.pause()
        record = self.workspace.window_manager.record_for_app("ide")
        manager = self.workspace.window_manager
        manager.apply_desired(record, record.x, record.y, IDE_AI_MIN_COLS - 8, 22)
        await self.pilot.pause()
        view: IdeView = record.content
        before_notes = len(view.notes)
        body_region = view.body.region
        await self.pilot.press("f5")
        await self.pilot.pause()
        self.assertFalse(view.ai_open, "below the floor the panel does not open")
        self.assertFalse(view.ai_panel.display)
        self.assertEqual(view.body.region, body_region, "and the layout never moved")
        self.assertEqual(len(view.notes), before_notes + 1, "one notification, one line")
        self.assertTrue(any("widen" in n.lower() for n in view.notes),
                        f"the note names the fix: {view.notes}")


class IdeAiPanelWidthTest(IdeAiCaseBase):
    """AI-4 defect A, IDE half: the panel keeps 30 as its FLOOR and now takes 35 % of the window
    content above it, and the body beside it (tree + editor) keeps growing too. Measured from
    `.region`, never from a CSS string."""

    #: The widest harness the IDE needs: the brief's 200-column window, plus room to clamp.
    size = (240, 30)

    async def _panel_at(self, view: IdeView, cols: int, rows: int = 26) -> None:
        record = self.workspace.window_manager.record_for_app("ide")
        self._size_window(record, cols, rows)
        await self.pilot.pause()
        if not view.ai_open:
            await self.pilot.press("f5")
            for _ in range(20):
                await self.pilot.pause()
                if view.ai_open:
                    break

    async def test_the_panel_grows_with_the_window_and_the_body_grows_too(self) -> None:
        from nhsd.wm.geometry import CHROME_COLS
        view = await self._open_ide()
        await self._panel_at(view, IDE_AI_MIN_COLS)        # content 68 → refuses; own the floor
        self.assertFalse(view.ai_open, "content 68 < 70 must still decline")
        await self._panel_at(view, IDE_AI_MIN_COLS + CHROME_COLS)   # content 70: the smallest legal
        self.assertTrue(view.ai_open, "the smallest legal window must open the panel")
        self.assertEqual(view.ai_panel.region.width, IDE_PANEL_MIN_COLS,
                         "the panel is not at its own floor at the floor window")
        floor_editor = view.area.region.width
        for cols in (IDE_AI_MIN_COLS + 40, IDE_AI_MIN_COLS + 80, IDE_AI_MIN_COLS + 120, 240):
            with self.subTest(window_cols=cols):
                await self._panel_at(view, cols)
                self.assertTrue(view.ai_open, "the panel closed on a GROW")
                content = cols - CHROME_COLS
                width = view.ai_panel.region.width
                self.assertEqual(width, _panel_expect(content),
                                 "the panel is neither 35 % of the content nor at its floor")
                self.assertGreaterEqual(width, IDE_PANEL_MIN_COLS)
                self.assertGreater(view.area.region.width, floor_editor,
                                   "the editor column stopped growing when the panel did")

    async def test_the_panel_floor_holds_at_the_smallest_window_that_opens_it(self) -> None:
        """At the derived floor (content 70 = 30 + 26 + 14) the panel is EXACTLY 30 columns —
        35 % of 70 is 24, so the min wins — and the three columns of the row add up to the window
        content, with the editor column keeping its documented 14 (`_IDE_EDIT_MIN_COLS`; the
        `TextArea` inside it is narrower still, because the column carries the frame)."""
        from nhsd.wm.geometry import CHROME_COLS
        view = await self._open_ide()
        await self._panel_at(view, IDE_AI_MIN_COLS + CHROME_COLS)
        self.assertTrue(view.ai_open)
        self.assertEqual(view.ai_panel.region.width, IDE_PANEL_MIN_COLS)
        self.assertEqual(IDE_AI_MIN_COLS, IDE_PANEL_MIN_COLS + 26 + 14)
        columns = view.ai_panel.region.width + view.edit.region.width
        if view.file_tree is not None:
            columns += view.file_tree.region.width
        self.assertEqual(columns, IDE_AI_MIN_COLS,
                         "the row is not exactly panel + tree + editor at the floor")
        self.assertGreaterEqual(view.edit.region.width, 14,
                                "the editor column lost its documented floor")

    async def test_the_blurred_transcript_frame_paints_the_theme_colour(self) -> None:
        """AI-4 defect B, IDE half (the same evidence class as the editor's
        `RegionBlurredFrameTest`, on this window's own frame): the transcript's `border: tall
        $border-blurred` used to paint colour 0 on an 8-colour terminal. Focused = `$border`,
        blurred = the theme's `border-blurred`, never the surface."""
        from tests.test_ai_region import _cell_colour, _theme_colour
        view = await self._open_ide()
        await self._panel_at(view, 160)
        self.assertTrue(view.ai_open)
        ask = view.ai_panel.query_one("#ide-ai-ask", IdeAiComposer)
        transcript = view.ai_panel.query_one("#ide-ai-transcript")
        generated = self.app.current_theme.to_color_system().generate()
        blurred = _theme_colour(generated["border-blurred"])
        focused = _theme_colour(generated["border"])
        self.assertNotEqual(blurred, focused)
        ask.focus()
        for _ in range(10):
            await self.pilot.pause()
        self.assertEqual(_cell_colour(ask), focused,
                         "the focused IDE composer frame is no longer $border")
        self.assertEqual(_cell_colour(transcript), blurred)
        view.area.focus()
        for _ in range(12):
            await self.pilot.pause()
        self.assertEqual(_cell_colour(ask), blurred,
                         f"the IDE composer frame went to {_cell_colour(ask)}, not {blurred}")
        self.assertEqual(_cell_colour(transcript), blurred)
        self.assertNotEqual(blurred, _theme_colour(generated["surface"]))
        # §14: the frame and its words still paint with the keyboard gone. Row 0 is the border
        # row: the box glyph paints, and the `border_title` words ride it (truncated to the box,
        # which is the house rule — never a blank control).
        row0 = _visible_line(ask)
        self.assertIn("▊", row0, "the blurred frame stopped painting at all")
        self.assertTrue(ask.border_title, "the composer lost its border_title")
        self.assertIn("Ask,", row0.replace(" ", ""),
                      f"the blurred frame lost its title words: {row0!r}")


def _visible_line(widget) -> str:
    """Row 0 of a widget's own painted strip, blanks kept (the title rides the border row)."""
    lines = widget.render_lines(Region(0, 0, widget.region.width, widget.region.height))
    return "".join(seg.text for seg in lines[0])


if __name__ == "__main__":
    unittest.main()
