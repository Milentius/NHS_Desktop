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
  start-menu bucket, the tiles, the `ctrl+@` chord and its derived key-help row.
  Every one of these reads an existing derivation (`APPS`, `group_apps`,
  `tile_entries`, `WorkspaceScreen.BINDINGS` → `KEY_HELP`); nothing is
  hardcoded, and the pre-existing guards in `test_registry.py` /
  `test_architecture.py` / `test_wm.py` pass unmodified over the new rows.
* `DesktopHarnessTest` — the contract's own gate: open the app *through the
  registry* on a live desktop and type `2+2=`, and the display answers `4`.
  Includes the floor cases: the 80×24 desktop, and the window at the WM's 32×8
  minimum where the pad folds and the keyboard alone still computes.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

from nhsd.app import NhsdApp
from nhsd.apps import AppSpec, registry
from nhsd.apps.calculator.view import (
    MAX_ENTRY_CHARS,
    CalculatorModel,
    CalculatorView,
    feed,
    press,
)
from nhsd.settings import tile_shortcuts
from nhsd.shell.workspace import WorkspaceScreen
from nhsd.widgets.keyhelp import KEY_HELP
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

    def test_the_geometry_stays_the_wms_like_every_unaudited_spec(self):
        """`test_registry.py`'s non-override rule honoured without editing it."""
        app_spec = registry.spec("calculator")
        self.assertIsNone(app_spec.default_size)
        self.assertIsNone(app_spec.min_size)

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

    def test_the_desktop_binds_ctrl_at_to_the_calculator_once(self):
        chords = [b for b in WorkspaceScreen.BINDINGS
                  if b.key == "ctrl+@" or "calculator" in b.action]
        self.assertEqual(len(chords), 1, f"expected exactly one calculator chord, got {chords}")
        binding = chords[0]
        self.assertEqual(binding.key, "ctrl+@")
        self.assertEqual(binding.action, "open_app('calculator')")
        self.assertEqual(binding.description, _("Calculator window"))

    def test_the_key_help_row_arrives_by_derivation(self):
        """The 2026-12-01 rule: the overlay lists real BINDINGS — so adding one added the row."""
        self.assertEqual(dict(KEY_HELP).get("ctrl+@"), _("Calculator window"))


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

    async def test_the_chord_opens_the_window_and_reopen_refocuses_it(self):
        await self._type("ctrl+@")
        await self.pilot.pause()
        self.assertEqual(self.manager.count, 1)
        self.assertEqual(self.manager.active.app_id, "calculator")
        await self._type("ctrl+@")  # singleton: focus, not a second window (§3)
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
        """The choke rejects `?` without stopping it — the screen's Help still opens (§7)."""
        await self._open()
        await self._type("question_mark")
        from nhsd.widgets.keyhelp import KeyHelpScreen

        self.assertIsInstance(self.app.screen, KeyHelpScreen)
        await self._type("escape")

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


if __name__ == "__main__":
    unittest.main()
