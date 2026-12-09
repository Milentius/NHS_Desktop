"""Calculator — tests for the first post-release app added through the full contract.

Four surfaces, in the order the owner spec names them:

* `ModelArithmeticTest` / `ModelDisplayTest` — the arithmetic itself on the pure
  state machine: the four functions, **0.1 + 0.2 must show 0.3** (the owner's
  named defect — `decimal.Decimal` from digit strings, never a float), chained
  immediate-execution, clear, backspace, decimal-point handling, and the
  divide-by-zero error state with its single designed exit.
* `SecurityTest` — §9's hard rule, pinned twice. Statically: an AST scan of the
  whole app package proving there is no evaluator and no acquisition arm (no
  `eval`/`exec`/`compile`/`getattr`-dispatch/open/subprocess/asyncio/threads
  — the file *cannot* run text, and cannot block the loop, §8). Behaviourally:
  the Python-shaped payloads `__import__('os')` and `1+1; print(2)` go through
  the live input choke and come out as *rejected characters* — no exception, no
  state beyond arithmetic, nothing executed.
* `RegistryContractTest` — the app as registry data: the AppSpec line, the
  start-menu bucket, the tiles, and the chord's ABSENCE since C2 ruling R1 (`ctrl+@` freed;
  the derived key-help row left with it).
  Every one of these reads an existing derivation (`APPS`, `group_apps`,
  `tile_entries`, `WorkspaceScreen.BINDINGS` → `shell/actions.py:table()` (C4 moved the derivation
  out of the retired overlay)); nothing is
  hardcoded, and the pre-existing guards in `test_registry.py` /
  `test_architecture.py` / `test_wm.py` pass unmodified over the new rows.
* `DesktopHarnessTest` — the contract's own gate: open the app *through the
  registry* on a live desktop and type `2+2=`, and the display answers `4`.
  Includes the floor cases: the 80×24 desktop, and the window at the WM's 32×8
  minimum where the pad folds and the keyboard alone still computes.
* `GridLayoutTest` — the 2026-12-03 layout rebuild (view-only, and it changes no
  assertion above): the grid is four columns of bordered keys in the owner's
  arrangement with `C` and `0` spanning, every button still equals its own key,
  the ten-line history is memory-only and toggled by `h`, the shapes below the
  grid's height are the two folds the app already had, and the window the grid
  wants is a *request* — the WM's clamp and a tiled workspace both overrule it.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

from textual.widgets import Button

from nhsd.app import NhsdApp
from nhsd.apps import AppSpec, registry
from nhsd.apps.calculator.view import (
    COMPACT_ROWS,
    GRID_HINT,
    GRID_ROWS,
    GRID_WINDOW,
    HISTORY_KEY,
    HISTORY_LIMIT,
    HISTORY_ROWS,
    HINT,
    MAX_ENTRY_CHARS,
    PAD_COLUMNS,
    PAD_KEYS,
    CalculatorModel,
    CalculatorView,
    feed,
    press,
)
from nhsd.apps.help.view import HelpView
from nhsd.settings import tile_shortcuts
from nhsd.shell import actions
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.startmenu import CATEGORY_LABELS, group_apps
from nhsd.widgets.tiles import tile_entries
from nhsd.util.i18n import _
from tests.helpers import wait_until

APP_PACKAGE = Path(__file__).resolve().parent.parent / "nhsd" / "apps" / "calculator"


def type_(model: CalculatorModel, text: str) -> CalculatorModel:
    """Type a whole string through the choke. Returns the model for chaining."""
    feed(model, text)
    return model


class ModelArithmeticTest(unittest.TestCase):
    """The owner's feature set, exactly: + - * /, equals, clear, point, backspace."""

    def test_the_four_functions(self):
        for text, want in (("2+2=", "4"), ("7-9=", "-2"), ("6*7=", "42"), ("9/4=", "2.25")):
            with self.subTest(text=text):
                self.assertEqual(type_(CalculatorModel(), text).entry, want)

    def test_decimal_exactness_the_owners_one_job(self):
        """0.1 + 0.2 = 0.3 on screen — the float artifact (0.30000000000000004) is the defect."""
        self.assertEqual(type_(CalculatorModel(), "0.1+0.2=").entry, "0.3")
        self.assertEqual(type_(CalculatorModel(), "0.2*3=").entry, "0.6")
        self.assertEqual(type_(CalculatorModel(), "0.3-0.1=").entry, "0.2")

    def test_results_show_plain_digits_not_float_noise(self):
        self.assertEqual(type_(CalculatorModel(), "1/8=").entry, "0.125")
        self.assertEqual(type_(CalculatorModel(), "2+2=").entry, "4")  # not "4.0"
        self.assertEqual(type_(CalculatorModel(), "1.50+0=").entry, "1.5")  # trailing zeros fold
        self.assertEqual(type_(CalculatorModel(), "100/4=").entry, "25")

    def test_chained_operations_immediate_execution(self):
        """Classic four-function chaining: `2+3*4=` is (2+3)*4, no precedence invented."""
        model = type_(CalculatorModel(), "2+3*4=")
        self.assertEqual(model.entry, "20")
        self.assertEqual(model.expression, "5 × 4 =")

    def test_a_second_operator_replaces_the_pending_one(self):
        model = type_(CalculatorModel(), "5+*2=")
        self.assertEqual(model.entry, "10")

    def test_equals_continues_and_starts_fresh(self):
        model = type_(CalculatorModel(), "2+2=")
        self.assertEqual(model.entry, "4")
        type_(model, "+3=")  # continues from the shown result
        self.assertEqual(model.entry, "7")
        type_(model, "9")  # a digit after equals starts a new calculation
        self.assertEqual(model.entry, "9")
        self.assertEqual(model.expression, "")

    def test_equals_without_an_operator_answers_the_entry(self):
        model = type_(CalculatorModel(), "7=")
        self.assertEqual(model.entry, "7")
        self.assertEqual(model.expression, "7 =")

    def test_decimal_point_handling(self):
        self.assertEqual(type_(CalculatorModel(), ".5+.5=").entry, "1")  # leading dot → 0.5
        model = type_(CalculatorModel(), "1.2.3")  # a second point is inert (applied=False)
        self.assertEqual(model.entry, "1.23")
        self.assertEqual(type_(CalculatorModel(), "5.+2=").entry, "7")

    def test_leading_zeros(self):
        self.assertEqual(type_(CalculatorModel(), "007").entry, "7")
        self.assertEqual(type_(CalculatorModel(), "0").entry, "0")

    def test_divide_by_zero_is_an_error_state_not_a_crash(self):
        model = type_(CalculatorModel(), "5/0=")
        self.assertTrue(model.error)
        self.assertEqual(model.entry, "Error")
        self.assertEqual(model.expression, "Cannot divide by zero")
        # while errored, every key is ignored — no Infinity, no exception, no half-state
        for key, character in (("9", "9"), ("plus", "+"), ("enter", None), ("backspace", None)):
            with self.subTest(key=key):
                self.assertEqual(press(model, key, character), "ignored")
                self.assertEqual(model.entry, "Error")
        # the one designed exit: clear. and the calculator works again afterwards.
        self.assertEqual(press(model, "c", "c"), "applied")
        self.assertEqual(model.entry, "0")
        self.assertFalse(model.error)
        self.assertEqual(type_(model, "1+1=").entry, "2")

    def test_a_zero_divide_mid_chain_errors_immediately(self):
        model = type_(CalculatorModel(), "1/0+")
        self.assertTrue(model.error)

    def test_backspace_deletes_the_last_entry_only_while_typing(self):
        model = type_(CalculatorModel(), "42")
        model.backspace()
        self.assertEqual(model.entry, "4")
        model.backspace()
        self.assertEqual(model.entry, "0")
        model.backspace()  # nothing left to delete: stays 0, never "-" or ""
        self.assertEqual(model.entry, "0")
        type_(model, "2+2=")
        self.assertEqual(press(model, "backspace", None), "ignored")  # a result is not an entry
        self.assertEqual(model.entry, "4")

    def test_clear_resets_entry_and_pending_expression(self):
        model = type_(CalculatorModel(), "12+34")
        model.clear()
        self.assertEqual(model.entry, "0")
        self.assertEqual(model.expression, "")

    def test_entry_is_capped_to_the_display(self):
        model = type_(CalculatorModel(), "9" * (MAX_ENTRY_CHARS + 10))
        self.assertEqual(len(model.entry), MAX_ENTRY_CHARS)


class ModelDisplayTest(unittest.TestCase):
    def test_the_pending_expression_line(self):
        model = type_(CalculatorModel(), "2")
        self.assertEqual(model.expression, "")
        type_(model, "+")
        self.assertEqual(model.expression, "2 +")
        type_(model, "3")
        self.assertEqual(model.expression, "2 +")  # pending line is the operator, classic
        self.assertEqual(model.entry, "3")

    def test_glyphs_on_screen_are_the_calculator_ones(self):
        model = type_(CalculatorModel(), "8/2")
        self.assertEqual(model.expression, "8 ÷")


class SecurityTest(unittest.TestCase):
    """§9: the calculator evaluates arithmetic, not Python. Both halves pinned."""

    #: The package's entire import surface: stdlib arithmetic + the UI layer + i18n.
    #: `ast`, `builtins`, `importlib`, `ctypes` (evaluators/dangers), and `os`, `sys`,
    #: `subprocess`, `asyncio`, `threading`, `time`, `pathlib` — even `re` (§9's regex
    #: on user text) — are all absent *by this pin*, not by review.
    ALLOWED_IMPORT_ROOTS = {"__future__", "dataclasses", "decimal", "typing", "rich", "textual", "nhsd"}

    #: Calls that would mean the app runs text, reads its environment, or dispatches
    #: by name. `getattr` is on the list because the model's choke dispatches by an
    #: explicit table instead (§9, and `tests/test_architecture.py`'s own AST tradition).
    FORBIDDEN_CALLS = {
        "eval", "exec", "compile", "input", "open", "__import__",
        "getattr", "setattr", "delattr", "globals", "locals", "vars",
        "breakpoint", "exit", "quit",
    }

    def _trees(self):
        return {
            path.name: ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for path in sorted(APP_PACKAGE.glob("*.py"))
        }

    def test_no_evaluator_and_no_environment_reaches_any_call_site(self):
        offences = []
        for name, tree in self._trees().items():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if isinstance(func, ast.Name) and func.id in self.FORBIDDEN_CALLS:
                    offences.append(f"{name}:{node.lineno} calls {func.id}()")
                if isinstance(func, ast.Attribute) and func.attr in {
                    "eval", "exec", "compile", "system", "popen", "spawn", "execv",
                }:
                    offences.append(f"{name}:{node.lineno} calls .{func.attr}()")
        self.assertEqual(offences, [], "§9: this app computes arithmetic, never code")

    def test_the_import_surface_carries_no_evaluator_and_no_blocking_arm(self):
        offenders = []
        for name, tree in self._trees().items():
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    roots = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    roots = [(node.module or "").split(".")[0]]
                else:
                    continue
                offenders += [f"{name}: imports {root}" for root in roots
                              if root not in self.ALLOWED_IMPORT_ROOTS]
        self.assertEqual(offenders, [])

    def test_no_timer_or_worker_is_created_by_the_calculator(self):
        """§8 by construction: no interval, no thread, no task — the file cannot block."""
        offences = []
        for name, tree in self._trees().items():
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if node.func.attr in {
                        "set_interval", "set_timer", "set_repeating_timer",
                        "run_worker", "run_async", "create_task",
                    }:
                        offences.append(f"{name}:{node.lineno} {node.func.attr}()")
        self.assertEqual(offences, [])

    def test_the_choke_reaches_only_the_six_model_methods(self):
        """classify()'s codomain is the whole of input's power — six named actions."""
        from nhsd.apps.calculator.view import _CHARACTER_ACTIONS, _NAMED_ACTIONS

        methods = {action for table in (_CHARACTER_ACTIONS, _NAMED_ACTIONS)
                   for action, _ in table.values()}
        self.assertEqual(methods, {"digit", "dot", "operator", "equals", "clear", "backspace"})

    def test_python_shaped_payloads_are_rejected_input_never_executed(self):
        """The owner's named cases, through the live choke.

        The report partitions every character exactly: everything outside the
        fixed calculator vocabulary is *rejected*, nothing raises, and the model's
        state afterwards is still pure arithmetic grammar (entry digits, or the
        designed error words) — there is no code path from text to execution to
        reach, which the two static pins above prove by structure.
        """
        vocabulary = set("0123456789.+-*/=cC")
        for payload in ("__import__('os')", "1+1; print(2)", "__import__('os').system('id')"):
            with self.subTest(payload=payload):
                model = CalculatorModel()
                report = feed(model, payload)  # must not raise, ever
                self.assertFalse(report.clean, f"{payload!r} was accepted as input")
                self.assertEqual(set(report.rejected), set(payload) - vocabulary)
                self.assertFalse(model.error)  # never crashed into the divide-zero state
                # the entry stays exactly what typed digits can say:
                self.assertRegex(model.entry, r"\A-?(?:\d+\.?\d*|0\.?)?\Z")
                for character in sorted(set(payload) - vocabulary):
                    self.assertEqual(press(CalculatorModel(), character, character), "rejected")

    def test_uppercase_c_clears_like_the_physical_key(self):
        model = type_(CalculatorModel(), "12")
        self.assertEqual(press(model, "C", "C"), "applied")
        self.assertEqual(model.entry, "0")

    def test_the_evaluator_words_appear_only_in_prose(self):
        """The docstrings *cite* the §9 ban (that is their job); the tokenizer proves
        the dangerous names are never used as code. Docstring prose may say anything."""
        import io
        import tokenize

        danger = {"eval", "exec", "compile", "__import__", "getattr"}
        for path in APP_PACKAGE.glob("*.py"):
            names = {
                token.string
                for token in tokenize.generate_tokens(
                    io.StringIO(path.read_text(encoding="utf-8")).readline
                )
                if token.type == tokenize.NAME
            }
            self.assertEqual(names & danger, set(),
                             f"{path.name} uses {sorted(names & danger)} as code, not prose")


class RegistryContractTest(unittest.TestCase):
    """§3's two places: the subpackage declared the SPEC, one registry line listed it."""

    def test_the_spec_is_registered_completely(self):
        app_spec = registry.spec("calculator")
        self.assertIsInstance(app_spec, AppSpec)
        self.assertEqual(app_spec.id, "calculator")  # the id equals the package name
        self.assertEqual(app_spec.title, "Calculator")
        self.assertEqual(app_spec.category, "tools")  # the registry key the menu shows as Utilities
        self.assertEqual(len(app_spec.glyphs), 2)
        self.assertTrue(callable(app_spec.factory))
        self.assertTrue(app_spec.singleton)
        self.assertFalse(app_spec.accepts_path)  # a calculator takes no file; "Open with…" excludes it

    def test_the_geometry_is_the_audited_override_and_nothing_more(self):
        """2026-12-03 retarget (the only existing assertion this change touched).

        It was `test_the_geometry_stays_the_wms_like_every_unaudited_spec`, reading:

            self.assertIsNone(app_spec.default_size)
            self.assertIsNone(app_spec.min_size)

        which was true while the app drew a flat text list that fitted §14's 48×12. The rebuilt pad is
        a 4×5 grid of *bordered* keys — three rows per cell — so 2 display + 5 × 3 + 1 hint = 18
        content rows, plus 3 for the history strip: the parts genuinely do not fit the default frame,
        which is the one reason `test_registry.py`'s audit list exists. The app therefore declares
        `(48, 24)` there instead of negotiating a resize from the view.

        Nothing about the guard is weaker. It still pins `min_size` to None (§14's 32×8 floor is the
        WM's, not the app's), it now pins the exact audited number rather than its absence, it still
        refuses a spec that merely *restates* the default, and the registry test that owns the list is
        unedited in kind — one entry added, with the measured reason written next to it. A spec that
        grew `default_size` without joining that list would still fail `test_registry.py`.
        """
        from nhsd.wm.geometry import DEFAULT_SIZE

        app_spec = registry.spec("calculator")
        self.assertEqual(app_spec.default_size, GRID_WINDOW, "the audited number, exactly")
        self.assertNotEqual(app_spec.default_size, DEFAULT_SIZE, "an override, not a restatement")
        self.assertIsNone(app_spec.min_size, "the floor stays the WM's")

    def test_the_start_menu_bucket_is_the_registry_derivation_not_a_new_list(self):
        """category `tools` lands under the menu's `Utilities` heading (§3's single source)."""
        groups = group_apps(registry.APPS)
        utilities = _("Utilities")
        labelled = {label: ids for label, ids in ((g.label, [e.app_id for e in g.entries]) for g in groups)}
        self.assertIn("calculator", labelled.get(utilities, []),
                      f"the menu groups: {labelled}")
        all_ids = [app_id for ids in labelled.values() for app_id in ids]
        self.assertEqual(all_ids.count("calculator"), 1, "one row per app, from one source")
        self.assertIn("tools", {key for key, _label in CATEGORY_LABELS})

    def test_the_tiles_pick_the_app_up_registry_driven(self):
        entries = tile_entries(registry.APPS, tile_shortcuts())
        calculator_entries = [e for e in entries if e.app_id == "calculator"]
        self.assertEqual(len(calculator_entries), 1)
        self.assertEqual(calculator_entries[0].kind, "app")
        self.assertEqual(calculator_entries[0].title, "Calculator")
        self.assertEqual(calculator_entries[0].sub, "tools")  # the tile's honest second line

    def test_the_desktop_binds_no_chord_to_the_calculator_anymore(self):
        # C2 ruling R1 (named retarget of this 2026-12-03 pin): `ctrl+@` is freed — the app
        # stays in the registry, the tile and the palette stay its doors, and NO desktop
        # binding names the calculator. The chord test inverts; the registry half is unchanged.
        chords = [b for b in WorkspaceScreen.BINDINGS
                  if b.key == "ctrl+@" or "calculator" in b.action]
        self.assertEqual(chords, [], f"R1 freed the calculator chord, found {chords}")
        self.assertEqual(registry.spec("calculator").key, "")

    def test_the_key_help_row_left_by_derivation(self):
        """The 2026-12-01 rule, run in reverse: the help table lists real BINDINGS — deleting the
        binding deleted the row, with no edit to the derivation for the key itself.

        C4 retarget (named): the table is `shell/actions.py:table()`, read exactly as the Help
        window reads it; the same two assertions, the same strength."""
        table = dict(actions.table(NhsdApp, WorkspaceScreen))
        self.assertNotIn("ctrl+@", table)
        self.assertIn("ctrl+t", table, "the table still derives the rail that survived")
        self.assertIn("question_mark", table, "the re-pointed ? is still documented (§4)")
        self.assertEqual(table["question_mark"], "Help")


class DesktopHarnessTest(unittest.IsolatedAsyncioTestCase):
    """The contract's gate: through the registry, on the live desktop, keys to screen."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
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

    async def _open(self) -> CalculatorView:
        window = await self.workspace.context.open_app("calculator")  # the registry door
        self.assertIsNotNone(window)
        await self.pilot.pause()
        return window.record.content

    async def _type(self, *keys: str) -> None:
        for key in keys:
            await self.pilot.press(key)
        await self.pilot.pause()

    def _display(self, view: CalculatorView) -> tuple[str, str]:
        return (str(view.query_one("#calc-entry").render()),
                str(view.query_one("#calc-expression").render()))

    async def test_launch_via_registry_and_type_two_plus_two(self):
        """The owner's gate sentence: launch via the registry, type `2+2=`, the display shows 4."""
        view = await self._open()
        self.assertEqual(self.manager.active.app_id, "calculator")
        self.assertEqual(self.manager.active.title, "Calculator")
        self.assertIs(self.app.focused, view, "the body answers initial_focus with itself")
        await self._type("2", "+", "2", "enter")
        self.assertEqual(self._display(view), ("4", "2 + 2 ="))

    async def test_the_registry_door_opens_and_reopen_refocuses(self):
        # C2 ruling R1 (named retarget): `ctrl+@` is freed, so the window's door is the same
        # path the chord used to ride (`open_app` through the desktop context, the palette's
        # half of §3's two doors). Singleton behaviour is asserted unchanged — and the freed
        # chord is proven inert, so a rail creeping back would fail here too.
        await self._open()
        await self._type("ctrl+@")
        self.assertEqual(self.manager.count, 1, "the freed chord opens no second window")
        self.assertEqual(self.manager.active.app_id, "calculator")
        await self._open()  # singleton: focus, not a second window (§3)
        self.assertEqual(self.manager.count, 1)

    async def test_decimal_point_and_the_float_artifact_case_on_screen(self):
        view = await self._open()
        await self._type("0", ".", "1", "+", "0", ".", "2", "enter")
        self.assertEqual(self._display(view)[0], "0.3")

    async def test_divide_by_zero_shows_words_not_a_crash(self):
        view = await self._open()
        await self._type("5", "/", "0", "enter")
        self.assertEqual(self._display(view), ("Error", "Cannot divide by zero"))
        await self._type("9")  # ignored while errored
        self.assertEqual(self._display(view)[0], "Error")
        await self._type("c")
        self.assertEqual(self._display(view), ("0", ""))
        await self._type("1", "+", "1", "enter")
        self.assertEqual(self._display(view)[0], "2")

    async def test_esc_c_and_backspace_are_the_designed_keys(self):
        view = await self._open()
        await self._type("4", "2", "backspace")
        self.assertEqual(self._display(view)[0], "4")
        await self._type("escape")
        self.assertEqual(self._display(view), ("0", ""))
        await self._type("3", "+", "4", "c")
        self.assertEqual(self._display(view), ("0", ""))  # clear mid-operation resets both lines

    async def test_buttons_are_the_same_door_as_keys(self):
        view = await self._open()
        labels = {str(button.label): button for button in view.query("Button")}
        # The window's pad must be laid out before a physical click has a region to
        # land on (the house pattern: wait for the frame, never assume one keystroke
        # did everything).
        self.assertTrue(
            await wait_until(
                lambda: all(button.region.width > 0 for button in labels.values()),
                self.pilot,
            ),
            "the pad never reached the screen",
        )
        for label in ("7", "8", "÷", "2", "="):  # the pad's own glyphs
            await self.pilot.click(labels[label])
            await self.pilot.pause()
        self.assertEqual(self._display(view)[0], "39")  # 78 ÷ 2, clicked end to end

    async def test_desktop_keys_stay_desktop_keys_while_the_calculator_is_focused(self):
        """The choke rejects `?` without stopping it — the desktop's Help still opens (§7).

        C4 retarget (named): the destination is the Help *window*, not the retired overlay, so the
        assertion moves from the screen stack to the window manager. What is being proved is
        unchanged — a keystroke the calculator refuses still reaches the desktop's chord.
        """
        await self._open()
        await self._type("question_mark")
        record = self.manager.record_for_app("help")

        self.assertIsNotNone(record, "? stopped reaching Help from inside the calculator")
        self.assertIsInstance(record.content, HelpView)
        self.assertIsInstance(self.app.screen, WorkspaceScreen, "help pushed a screen again")
        await self._type("ctrl+w")

    async def test_typing_letters_leaves_the_calculator_untouched(self):
        """§9 live: unaccepted keys pass through the choke and change no state.

        Letters only, deliberately: `q` and `?` are *kept* as desktop keys by the
        same design (the `test_desktop_keys_stay_desktop_keys_while_the_calculator_is_focused`
        case proves that), and a live typing test must not quit the desktop
        mid-keystroke.
        """
        view = await self._open()
        await self._type("2", "+", "2", "enter")  # a settled answer first
        for letter in "print":
            await self.pilot.press(letter)
            await self.pilot.pause()
        self.assertEqual(self._display(view), ("4", "2 + 2 ="))
        await self._type("c", "3", "+", "3", "enter")
        self.assertEqual(self._display(view), ("6", "3 + 3 ="))

    async def test_the_window_at_the_minimum_still_computes_by_keyboard(self):
        """The 32×8 floor: pad folds (display-first), every key still works."""
        window = await self.workspace.context.open_app("calculator")
        await self.pilot.pause()
        record = window.record
        self.manager.apply_desired(record, record.x, record.y, 32, 8)
        await self.pilot.pause()
        await self.pilot.pause()
        view = record.content
        self.assertTrue(view.compact, "the pad folds below its own height")
        self._assert_pad_hidden(view)
        await self._type("6", "*", "7", "enter")
        self.assertEqual(self._display(view)[0], "42")

    def _assert_pad_hidden(self, view: CalculatorView) -> None:
        self.assertFalse(view.query_one("#calc-pad").display,
                         "the compact class folds the pad (CSS display: none)")

    async def test_the_floor_desktop_fits_the_default_window(self):
        """80×24, the §7 supported floor: the default window lands whole and usable."""
        app = NhsdApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            workspace = app.screen
            window = await workspace.context.open_app("calculator")
            await pilot.pause()
            area_cols, area_rows = workspace.window_manager.area
            record = window.record
            self.assertEqual((area_cols, area_rows), (80, 21), "desktop 80×24 minus the shell strips")
            self.assertGreaterEqual(record.cols, 32)
            self.assertGreaterEqual(record.rows, 8)
            self.assertLessEqual(record.x + record.cols, area_cols, "fully on-screen at the floor")
            self.assertLessEqual(record.y + record.rows, area_rows, "fully on-screen at the floor")



class GridLayoutTest(unittest.IsolatedAsyncioTestCase):
    """The 2026-12-03 layout rebuild: the grid, the folds underneath it, and the history strip.

    The owner's comparison was with Windows Calculator, and his finding was that the core was right
    while the *layout* was a text list where a calculator has a grid of keys. So nothing here re-tests
    arithmetic (`ModelArithmeticTest` owns that, unchanged, as does `DesktopHarnessTest` above); these
    cases are about shape, and about the two promises a layout change must not break:

    * **keys are the contract** — every button does exactly what its key does, from the same state;
    * **the WM owns geometry** — the size the app declares goes through the WM's clamp, so a short
      terminal shortens it and a tiled workspace replaces it with its cell; both are asserted.

    Plus the feature the owner added to his own spec: ten calculations, newest first, in memory and
    nowhere else.
    """

    size = (100, 30)

    #: The grid as the owner drew it: the labels of each row, in order. A literal here on purpose —
    #: derived from `PAD_ROWS` it would only prove the view can read its own table. Which two keys
    #: cover a second cell each is asserted separately (the `.span` query, and the four-cell sum).
    GRID = (
        ("C", "⌫", "÷"),
        ("7", "8", "9", "×"),
        ("4", "5", "6", "−"),
        ("1", "2", "3", "+"),
        ("0", ".", "="),
    )
    KEYS = 18  # nine digits, five operators, and C / ⌫ / . — four functions and nothing else

    async def asyncSetUp(self) -> None:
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

    def _record(self, view: CalculatorView):
        """The record of the window the view sits in — geometry stays the WM's, so tests use its door."""
        from nhsd.wm.window import Window  # local: the apps layer's rule applies to its tests too

        return next(node for node in view.ancestors if isinstance(node, Window)).record

    async def _open(self) -> CalculatorView:
        window = await self.workspace.context.open_app("calculator")
        view = window.record.content
        # The window is *created* at the size the SPEC declares (clamped by the WM), so this is a
        # settle rather than a resize chain to chase. `pilot.pause(delay)` only sleeps and leaves the
        # compositor alone; `pilot.pause()` waits for idle, which is what runs the layout pass and
        # 8.2.8's deferred focus. The loop is a guard, not the mechanism — it passes on the first
        # iteration — because a layout-bound assertion that spins without an idle pass is how the
        # earlier version of this file learned nothing from a failure.
        reached = False
        for _ in range(12):
            await self.pilot.pause()
            if view.grid:
                reached = True
                break
        self.assertTrue(
            reached,
            f"the view never reached the grid at {self._record(view).cols}×{self._record(view).rows}",
        )
        self.assertFalse(view.compact, "the grid tier and the folded tier are mutually exclusive")
        return view

    def _resize(self, view: CalculatorView, cols: int, rows: int) -> None:
        """Size the window through the manager — the same clamp a drag or a session restore uses."""
        record = self._record(view)
        self.manager.apply_desired(record, record.x, record.y, cols, rows)

    async def _settle(self, view: CalculatorView) -> None:
        """Let the apply land and then the resize it causes: two idle passes, no guessed sleeps."""
        await self.pilot.pause()
        await self.pilot.pause()

    async def _type(self, *keys: str) -> None:
        for key in keys:
            await self.pilot.press(key)
        await self.pilot.pause()

    def _display(self, view: CalculatorView) -> tuple[str, str]:
        return (str(view.query_one("#calc-entry").render()),
                str(view.query_one("#calc-expression").render()))

    def _rows(self, view: CalculatorView):
        return list(view.query("#calc-pad Horizontal"))

    def _buttons(self, view: CalculatorView):
        return list(view.query("#calc-pad Button"))

    # -- the grid --------------------------------------------------------------------

    async def test_the_grid_is_four_columns_of_five_bordered_rows(self):
        view = await self._open()
        rows = self._rows(view)
        self.assertEqual(len(rows), 5, "five rows")
        for index, expected in enumerate(self.GRID):
            with self.subTest(row=index):
                self.assertEqual(
                    tuple(str(b.label) for b in rows[index].query(Button)),
                    expected,
                    "the row reads as the owner's plan",
                )
        self.assertEqual(len(self._buttons(view)), self.KEYS, "eighteen keys, no empty cell")
        self.assertEqual(
            [str(b.label) for b in view.query("#calc-pad Button.span")], ["C", "0"],
            "exactly two doubled cells, in the order the grid meets them",
        )
        for index, row in enumerate(rows):
            cells = sum(2 if b.has_class("span") else 1 for b in row.query(Button))
            self.assertEqual(cells, PAD_COLUMNS, f"row {index} leaves a hole in the four columns")
        # A key is a box: three rows tall, one label row, and a real border on all four sides.
        for button in self._buttons(view):
            with self.subTest(key=str(button.label)):
                self.assertEqual(button.region.height, 3, f"{button.label!r} is not key-shaped")
                self.assertEqual(button.content_region.height, 1, f"{button.label!r} has no label row")
                self.assertEqual(button.styles.border_top[0], "tall", f"{button.label!r} has no top rule")
                self.assertEqual(button.styles.border_left[0], "tall", f"{button.label!r} has no side rule")
        widths = {str(b.label): b.region.width for b in self._buttons(view)}
        self.assertGreaterEqual(widths["C"], widths["7"] + widths["8"], "C covers two columns")
        self.assertGreaterEqual(widths["0"], widths["1"] + widths["2"], "0 covers two columns")
        self.assertEqual(sum(row.region.height for row in rows), 15, "5 rows × 3")
        record = self._record(view)
        self.assertEqual((record.cols, record.rows), GRID_WINDOW, "the size the SPEC declares")

    async def test_the_display_is_still_two_lines_above_the_grid(self):
        """Kept, as the brief said: the pending line small, the result big, both above the keys."""
        view = await self._open()
        expression = view.query_one("#calc-expression")
        entry = view.query_one("#calc-entry")
        self.assertEqual((expression.region.height, entry.region.height), (1, 1))
        self.assertLess(expression.region.y, entry.region.y, "the pending line is the one above")
        self.assertLess(entry.region.y, self._rows(view)[0].region.y, "and both sit above the grid")
        self.assertEqual(self._display(view), ("0", ""))
        await self._type("1", "2", "plus")
        self.assertEqual(self._display(view), ("12", "12 +"), "the two lines still say what they said")
        self.assertEqual(str(view.query_one("#calc-hint").content), str(GRID_HINT),
                         "the grid's hint line carries what the keys cannot: `h`")

    async def test_every_button_does_exactly_what_its_key_does(self):
        """The contract the owner cares about: the mouse is a convenience, the keys are the app."""
        view = await self._open()
        for button in self._buttons(view):
            label = str(button.label)
            key = PAD_KEYS.get(label, label)
            with self.subTest(button=label, key=key):
                self.assertTrue(
                    await wait_until(lambda: button.region.width > 0, self.pilot),
                    "the key never reached the screen",
                )
                await self._type("c", "1", "2")
                start = self._display(view)
                await self._type(key)
                by_key = self._display(view)
                await self._type("c", "1", "2")
                await self.pilot.click(button)
                await self.pilot.pause()
                by_click = self._display(view)
                self.assertNotEqual(by_key, start, f"{label!r} does nothing from `12`: a vacuous match")
                self.assertEqual(by_click, by_key, f"click {label!r} must equal the {key!r} key")
        await self._type("c")

    # -- the history strip -------------------------------------------------------------

    async def test_the_history_caps_at_ten_and_reads_newest_first(self):
        view = await self._open()
        for number in range(1, 13):
            await self._type(*(list(f"{number}+{number}=")))
        self.assertEqual(len(view.history), HISTORY_LIMIT, "ten is the whole history, always")
        self.assertEqual(view.history[-1], "12 + 12 = 24")
        self.assertEqual(view.history_lines()[0], "12 + 12 = 24", "newest first")
        self.assertEqual(view.history_lines()[-1], "3 + 3 = 6", "the oldest two fell off")
        self.assertEqual([line.split(" = ")[1] for line in view.history_lines()],
                         [str(2 * n) for n in range(12, 2, -1)], "and the survivors are in order")

    async def test_an_error_and_a_repaint_add_no_history_lines(self):
        """The strip records calculations, not keystrokes: a refused divide is not one."""
        view = await self._open()
        await self._type(*(list("5/0=")))
        self.assertEqual(view.history, [], "the error state records nothing")
        self.assertEqual(self._display(view), ("Error", "Cannot divide by zero"))
        await self._type("c", *(list("2+2=")))
        self.assertEqual(view.history, ["2 + 2 = 4"])
        await self._type("3")  # a new entry after the settled one is not a second result
        self.assertEqual(view.history, ["2 + 2 = 4"], "one equals, one line")

    async def test_h_toggles_the_strip_without_touching_the_calculator(self):
        view = await self._open()
        strip = view.query_one("#calc-history")
        self.assertFalse(view.history_open, "closed by default: the grid gets the rows")
        self.assertFalse(strip.display)
        await self._type(*(list("2+2=")))
        await self.pilot.press(HISTORY_KEY)
        await self._settle(view)
        self.assertTrue(view.history_open)
        self.assertTrue(view.history_shown, "the room the view asked for includes the strip")
        self.assertTrue(strip.display)
        self.assertIn("2 + 2 = 4", str(strip.content))
        await self._type(*(list("3+3=")))
        self.assertEqual(str(strip.content).splitlines()[0], "3 + 3 = 6", "newest first, live")
        await self.pilot.press(HISTORY_KEY)
        await self._settle(view)
        self.assertFalse(view.history_open, "and `h` closes it again")
        self.assertFalse(view.history_shown)
        self.assertFalse(strip.display)
        self.assertEqual(self._display(view), ("6", "3 + 3 ="), "the toggle is not a calculator key")
        await self._type("9")
        self.assertEqual(self._display(view)[0], "9", "typing works with the strip open or closed")

    async def test_the_strip_shows_three_lines_and_names_the_rest(self):
        view = await self._open()
        for number in range(1, 13):
            await self._type(*(list(f"{number}+{number}=")))
        await self.pilot.press(HISTORY_KEY)
        await self._settle(view)
        lines = str(view.query_one("#calc-history").content).splitlines()
        self.assertEqual(len(lines), HISTORY_ROWS, "the strip never takes more rows than its budget")
        self.assertEqual(lines[0], "12 + 12 = 24")
        self.assertEqual(lines[1], "11 + 11 = 22")
        self.assertEqual(lines[2], f"+{HISTORY_LIMIT - (HISTORY_ROWS - 1)} earlier",
                         "the rest is admitted, not silently dropped")

    async def test_the_history_lives_nowhere_else(self):
        """§8's bound and the owner's no-disk rule, pinned structurally rather than by review."""
        view = await self._open()
        await self._type(*(list("8+8=")))
        self.assertEqual(view.history, ["8 + 8 = 16"])
        # `save_state` is the session door the WM asks a body to answer; this app has never had one,
        # and a history that grew one would be the change that starts writing results to disk.
        self.assertFalse(hasattr(view, "save_state"), "the calculator persists nothing")
        self.assertFalse(hasattr(view.model, "save_state"))
        # Thirty more calculations through the two doors `on_key` uses (the choke, then the repaint) —
        # driven directly rather than as pilot keystrokes, which would cost a hundred pauses to learn
        # nothing new about a bound that is a plain trim.
        for _ in range(30):
            for key in ("1", "+", "1", "enter"):
                press(view.model, key, None if key == "enter" else key)
            view._sync()  # the settled line is what the strip collects, before the clear
            press(view.model, "c", "c")
            view._sync()
        self.assertEqual(len(view.history), HISTORY_LIMIT, "at the cap, and never past it")

    # -- the folds, and the geometry rules ---------------------------------------------

    async def test_the_fold_still_works_below_the_grid(self):
        """Two shapes under the grid's height, both unchanged: the folded text pad, then keys only."""
        view = await self._open()
        # The §14 default itself: what the app drew before 2026-12-03, and what a user who shrinks
        # the window to it gets now — the old flat pad, not an empty pane and not a clipped grid.
        self._resize(view, GRID_WINDOW[0], 12)
        await self._settle(view)
        self.assertFalse(view.grid, "at the old 48×12 default the pad folds to the text list")
        self.assertLess(self._record(view).rows, GRID_ROWS + 3, "the WM honoured the shrink")
        self.assertGreaterEqual(
            self._record(view).rows - 3, COMPACT_ROWS,
            "and it is still above the all-the-way-down fold: the flat tier is COMPACT_ROWS…GRID_ROWS",
        )
        self.assertFalse(view.compact, "but the pad is still there: this is not the floor case")
        self.assertTrue(view.query_one("#calc-pad").display)
        self.assertEqual(self._buttons(view)[0].region.height, 1, "the folded pad is one row per key")
        self.assertEqual(self._buttons(view)[0].styles.border_top[0], "",
                         "the folded list keeps the flat look it has always had: no borders")
        self.assertEqual(str(view.query_one("#calc-hint").content), str(HINT),
                         "the full hint line returns, because the keys no longer label themselves")
        await self._type("6", "asterisk", "7", "enter")
        self.assertEqual(self._display(view)[0], "42", "the folded pad still computes")
        await self._type(*(list("3+3=")))
        await self.pilot.press(HISTORY_KEY)
        await self._settle(view)
        self.assertTrue(view.history_open, "`h` is remembered…")
        self.assertFalse(view.history_shown, "…but no row is stolen from the pad to draw it")
        await self.pilot.press(HISTORY_KEY)
        await self._settle(view)
        self._resize(view, 32, 8)
        await self._settle(view)
        self.assertTrue(view.compact, "the old floor: pad and hint fold away, keyboard alone")
        self.assertFalse(view.query_one("#calc-pad").display)
        self.assertFalse(view.query_one("#calc-history").display)
        await self._type("c", "8", "plus", "8", "enter")
        self.assertEqual(self._display(view)[0], "16", "and the keyboard alone still does the job")
        self._resize(view, 48, GRID_ROWS + 3)
        await self._settle(view)
        self.assertTrue(view.grid, "the grid comes back on its own when the room does")
        self.assertTrue(view.query_one("#calc-pad").display)
        self.assertEqual(self._buttons(view)[0].region.height, 3)

    async def test_the_declared_size_is_clamped_by_the_wm(self):
        """§14 has the last word even on a declared size: 80×24 clamps, and the grid still fits."""
        app = NhsdApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            workspace = app.screen
            window = await workspace.context.open_app("calculator")
            await pilot.pause()
            record = window.record
            view = record.content
            area_cols, area_rows = workspace.window_manager.area
            self.assertEqual((area_cols, area_rows), (80, 21), "the §14 floor, shell strips off")
            for _ in range(12):  # idle-waits, for the reason given on `_open`
                await pilot.pause()
                if view.grid:
                    break
            self.assertTrue(view.grid, "the grid reached the floor")
            self.assertEqual((record.cols, record.rows), (GRID_WINDOW[0], area_rows),
                             "the declared size is clamped to the area, not obeyed blindly")
            self.assertLessEqual(record.x + record.cols, area_cols, "fully on-screen at the floor")
            self.assertLessEqual(record.y + record.rows, area_rows, "nothing hangs below it")
            await pilot.press(HISTORY_KEY)
            await pilot.pause()
            self.assertTrue(view.history_open)
            self.assertFalse(view.history_shown, "so the strip is what gives way, never the keys")
            await pilot.press(*(list("2+2=")))
            await pilot.pause()
            self.assertEqual(view.history, ["2 + 2 = 4"], "the history still collects, shown or not")

    async def test_a_tiled_workspace_keeps_the_cell_the_grid_gave_it(self):
        """§20: on a tiled workspace the arrangement owns the rectangles, so the view asks for nothing."""
        from nhsd.wm.geometry import TILED

        self.assertTrue(self.manager.set_layout(TILED), "the workspace is tiled")
        await self.pilot.pause()
        view = await self._open()
        record = self._record(view)
        area_cols, area_rows = self.manager.area
        self.assertEqual((record.cols, record.rows), (area_cols, area_rows),
                         "the tile cell survived the view's request intact")
        self.assertTrue(view.grid, "and a full-area cell is tall enough for the grid anyway")

if __name__ == "__main__":
    unittest.main()
