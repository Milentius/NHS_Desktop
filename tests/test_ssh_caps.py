"""Terminal capability and minimum-size behaviour that does not need a running UI (§7, §9).

The push/pop round trip itself is covered in test_workspace.py with a real headless app; these tests
exercise the predicate and the text helpers, where no screen stack exists.
"""

from __future__ import annotations

import os
import unittest
from unittest import mock

from textual.geometry import Size

from nhsd import __main__ as nhsd_main
from nhsd.app import NhsdApp
from nhsd.settings import default_config
from nhsd.shell.panel import terminal_identity
from nhsd.shell.toosmall import TooSmallScreen
from nhsd.util.text import fit, strip_control


def fresh_app(config=None):
    """An app with the screen-stack calls stubbed out and the desktop already showing."""
    app = NhsdApp(config or default_config())
    app.push_screen = mock.Mock()
    app.pop_screen = mock.Mock()
    app._too_small = False  # pretend the desktop is up, so "big" is a no-op rather than a pop
    return app


class SizeBoundaryTest(unittest.TestCase):
    """The floor is inclusive: exactly 80x24 is supported, one cell less is not."""

    def test_exactly_the_minimum_is_accepted(self):
        app = fresh_app()
        self.assertEqual(app._evaluate_size(Size(80, 24)), "noop")
        self.assertFalse(app.is_too_small)
        app.push_screen.assert_not_called()

    def test_one_column_short_is_rejected(self):
        app = fresh_app()
        self.assertEqual(app._evaluate_size(Size(79, 24)), "push")
        self.assertTrue(app.is_too_small)
        app.push_screen.assert_called_once()
        self.assertIsInstance(app.push_screen.call_args[0][0], TooSmallScreen)

    def test_one_row_short_is_rejected(self):
        self.assertEqual(fresh_app()._evaluate_size(Size(80, 23)), "push")

    def test_degenerate_sizes_are_rejected(self):
        for size in (Size(0, 0), Size(1, 1), Size(80, 0), Size(0, 24)):
            self.assertEqual(fresh_app()._evaluate_size(size), "push", msg=str(size))

    def test_repeated_small_sizes_push_only_once(self):
        app = fresh_app()
        for size in (Size(79, 23), Size(50, 10), Size(1, 1), Size(79, 100)):
            app._evaluate_size(size)
        self.assertEqual(app.size_actions, ["push"])
        self.assertEqual(app.push_screen.call_count, 1)

    def test_repeated_large_sizes_do_nothing(self):
        app = fresh_app()
        for size in (Size(80, 24), Size(120, 50), Size(80, 100)):
            self.assertEqual(app._evaluate_size(size), "noop")
        self.assertEqual(app.size_actions, [])
        app.push_screen.assert_not_called()

    def test_raised_floor_from_config_is_used(self):
        config = default_config()
        config.terminal.min_cols = 132
        config.terminal.min_rows = 43
        self.assertEqual(fresh_app(config)._evaluate_size(Size(120, 50)), "push")
        self.assertEqual(fresh_app(config)._evaluate_size(Size(132, 43)), "noop")


class TooSmallCopyTest(unittest.TestCase):
    def test_copy_names_the_requirement(self):
        text = TooSmallScreen(80, 24).build_text()
        self.assertIn("Terminal too small", text)
        self.assertIn("80 x 24", text)
        self.assertIn("q", text)

    def test_actual_size_is_the_one_the_gate_reported(self):
        self.assertIn("60 x 10", TooSmallScreen(80, 24, actual=Size(60, 10)).build_text())

    def test_unknown_actual_size_is_marked_not_zero(self):
        self.assertIn("?", TooSmallScreen(80, 24).build_text())

    def test_raised_floor_is_reported(self):
        self.assertIn("132 x 43", TooSmallScreen(132, 43).build_text())

    def test_resize_updates_the_reported_size(self):
        screen = TooSmallScreen(80, 24, actual=Size(60, 10))
        written: list[str] = []

        class _Body:
            def update(self, text):
                written.append(text)

        with mock.patch.object(TooSmallScreen, "query_one", return_value=_Body()):
            screen.on_resize(mock.Mock(size=Size(40, 8)))
        self.assertEqual(len(written), 1)
        self.assertIn("40 x 8", written[0])

    def test_resize_with_identical_text_writes_nothing(self):
        screen = TooSmallScreen(80, 24, actual=Size(40, 8))
        written: list[str] = []

        class _Body:
            def update(self, text):
                written.append(text)

        screen._last_text = screen.build_text()  # what on_mount would have recorded
        with mock.patch.object(TooSmallScreen, "query_one", return_value=_Body()):
            screen.on_resize(mock.Mock(size=Size(40, 8)))
        self.assertEqual(written, [])


class TerminalIdentityTest(unittest.TestCase):
    def test_term_only(self):
        with mock.patch.dict(os.environ, {"TERM": "xterm", "COLORTERM": ""}, clear=False):
            self.assertEqual(terminal_identity(), "xterm")

    def test_colorterm_is_appended_when_present(self):
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color", "COLORTERM": "truecolor"}):
            self.assertEqual(terminal_identity(), "xterm-256color+truecolor")

    def test_missing_term_is_marked_unknown(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(terminal_identity(), "?")

    def test_control_characters_are_stripped(self):
        with mock.patch.dict(os.environ, {"TERM": "xter\tm\u001b[2J", "COLORTERM": ""}):
            identity = terminal_identity()
        self.assertNotIn("\x1b", identity)
        self.assertNotIn("\t", identity)


class VersionOutputTest(unittest.TestCase):
    def test_version_names_every_layer(self):
        with mock.patch.dict(os.environ, {"TERM": "xterm"}, clear=False):
            text = nhsd_main.version_text()
        self.assertIn("nhsd", text)
        self.assertIn("textual", text)
        self.assertIn("rich", text)
        self.assertIn("python", text)
        self.assertIn("colour system", text)
        self.assertIn("TERM=xterm", text)

    def test_colorterm_only_appears_when_set(self):
        with mock.patch.dict(os.environ, {"TERM": "xterm", "COLORTERM": "truecolor"}):
            self.assertIn("COLORTERM=truecolor", nhsd_main.version_text())
        with mock.patch.dict(os.environ, {"TERM": "xterm"}):
            os.environ.pop("COLORTERM", None)
            self.assertNotIn("COLORTERM", nhsd_main.version_text())

    def test_version_prints_the_theme_services_tier(self):
        """§11 P13 acceptance 6: one source of truth — `--version`'s tier IS `detect_capability`.

        The old CLI ran Rich with the *tty* answer; the About panel ran the theme service. P13
        unified them: this pins that `detected_colour_system()` and the service agree for every
        terminal shape the suite names — which is what lets the About row honestly say
        "`--version` prints this value".
        """
        from nhsd.services.theme import detect_capability

        for env in (
            {"TERM": "xterm"},
            {"TERM": "xterm-256color"},
            {"TERM": "xterm-256color", "COLORTERM": "truecolor"},
            {"TERM": "dumb"},
            {"TERM": "unknown"},
        ):
            with self.subTest(**env), mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(nhsd_main.detected_colour_system(), detect_capability().value)


class TextHelperTest(unittest.TestCase):
    def test_strip_control_removes_non_printing(self):
        self.assertEqual(strip_control("a\tb\u0000c\u001b[0m"), "abc[0m")

    def test_fit_leaves_short_text_alone(self):
        self.assertEqual(fit("abc", 10), "abc")

    def test_fit_truncates_and_marks(self):
        self.assertEqual(fit("abcdef", 4), "abc…")
        self.assertEqual(len(fit("x" * 500, 80)), 80)

    def test_fit_with_no_room(self):
        self.assertEqual(fit("abc", 0), "")
        self.assertEqual(fit("abc", -5), "")


if __name__ == "__main__":
    unittest.main()
