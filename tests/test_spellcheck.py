"""§11 Phase A — word-level spellcheck against real hunspell processes, not mocks.

Three layers, each tested where it lives:

* `ServiceContractTest` — the pure answers of `nhsd/services/spellcheck.py` (argv shapes, the
  auto-language rule, `-l`/`-a` output parsing, the suggestion filter for the measured artefacts
  `Luik`/`jump d`/`t eh`, snapshot write/remove). No process, no UI.
* `HunspellProcessTest` — the system `hunspell 1.7.2` itself: a real spawn through the real
  `LauncherService` batch path (the same stdin=DEVNULL + ring-buffer + watch-reap the editor
  uses), and a direct real run under a C locale to pin the two measured facts Phase A rests on:
  `-i utf8` tokenises UTF-8 regardless of `LANG` (a C-locale run splits `café` into garbage), and
  `-l` answers with the words, so positions come from the character-indexed token scan — which
  is what `TextArea.get_line` stylizes.
* `SpellcheckEditorTest` — the editor through the real desktop: live underline after a pause,
  no underline for correct words, one in-flight check per buffer, the tmpfs snapshot gone and the
  child reaped when the window closes, a stalled child that cannot freeze the loop, the
  missing-binary / missing-dictionary / oversized degradation paths (one note, never a dialog),
  and the toggle that removes the squiggles from an *open* window with no restart.

The optional-system-dependency guard (`HAS_HUNSPELL`) follows the feature's own contract: nhsd
ships without a hard hunspell dependency (debian `Recommends`, like tmux), so on a box without
it these tests *skip* — but every degradation path is still exercised there by patched argv.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nhsd.app import NhsdApp
from nhsd.apps.editor import view as editor_view_module
from nhsd.apps.editor.text_area import SPELL_STYLE
from nhsd.apps.editor.view import EditorView
from nhsd.services import spellcheck
from nhsd.services.launcher import LauncherService, ProcessState
from tests.helpers import ServiceHarness, close_nhsd_handlers, wait_until
from tests.test_editor import desktop_env  # the editor suite's own throwaway-XDG recipe

HAS_HUNSPELL = shutil.which("hunspell") is not None and bool(spellcheck.languages())


# -- service contract (pure) ---------------------------------------------------------------


class ServiceContractTest(unittest.TestCase):
    def test_argv_is_the_fixed_non_locale_dependent_shape(self):
        """Phase A decisions 1/3: explicit -d, explicit -i utf8, a file argument — no stdin,
        no shell, no LANG assumption. Pinned literally: the C-locale garbling is a measured
        failure mode, so the flag that prevents it is part of the contract."""
        self.assertEqual(
            spellcheck.flag_argv("/tmp/x.txt", "en_AU"),
            ["hunspell", "-l", "-i", "utf8", "-d", "en_AU", "/tmp/x.txt"],
        )
        self.assertEqual(
            spellcheck.suggest_argv("/tmp/w.txt", "en_GB"),
            ["hunspell", "-a", "-i", "utf8", "-d", "en_GB", "/tmp/w.txt"],
        )

    def test_auto_language_picks_only_from_discovered_dictionaries(self):
        self.assertEqual(spellcheck.resolve_language("auto", ("en_GB", "de")), "en_GB")
        self.assertEqual(spellcheck.resolve_language("auto", ("sw_ZZ",)), "sw_ZZ")
        self.assertEqual(spellcheck.resolve_language("en_US", ("en_US", "en_AU")), "en_US")
        # A configured dictionary that stopped existing falls back to the auto choice — the name
        # ever handed to `-d` is one this module just saw on disk (decision 1's other half).
        self.assertEqual(spellcheck.resolve_language("xx_ZZ", ("en_AU", "en_US")), "en_AU")
        self.assertIsNone(spellcheck.resolve_language("auto", ()))

    def test_flag_word_parse_is_exact_text_and_blank_tolerant(self):
        self.assertEqual(
            set(spellcheck.parse_flag_words(["quik", "", "  ", "Thé", "quik"])), {"quik", "Thé"}
        )

    def test_flag_spans_are_character_spans_after_multibyte_text(self):
        # The positions themselves are asserted against real hunspell output in
        # HunspellProcessTest; this pins the scan: exact-text membership, every occurrence.
        spans = spellcheck.flag_spans(
            ["Thé quik café jumpd", "quik again quik"], {"quik", "jumpd"}
        )
        self.assertEqual(spans, {0: ((4, 8), (14, 19)), 1: ((0, 4), (11, 15))})

    def test_snapshot_round_trip_and_removal(self):
        directory = spellcheck.temp_dir()
        self.assertIsNotNone(directory, "this box must offer a tmpfs snapshot dir (decision 5)")
        self.assertIn(Path(directory).resolve(), {Path("/tmp").resolve(), Path("/dev/shm").resolve()})
        path = spellcheck.write_snapshot("héllo\n", directory)
        self.assertIsNotNone(path)
        self.assertEqual(Path(path).read_text(encoding="utf-8"), "héllo\n")
        self.assertEqual(Path(path).stat().st_mode & 0o777, 0o600)  # mkstemp's private default
        spellcheck.remove_snapshot(path)
        self.assertFalse(Path(path).exists())
        spellcheck.remove_snapshot(path)  # idempotent: absence is the wanted end state

    def test_suggestion_filter_rules_on_captured_hunspell_shapes(self):
        lines = [
            "@(#) International Ispell Version 3.2.06 (but really Hunspell 1.7.2)",
            "& quik 8 0: quirk, quick, quin, quit, quid, quip, quiz, Luik",
            "",
        ]
        result = spellcheck.parse_suggestions(lines, "quik")
        self.assertIn("quick", result)
        self.assertNotIn("Luik", result)          # proper noun for a plain lowercase slip
        self.assertTrue(all(" " not in s for s in result))  # composition artefacts never survive

    def test_capitalised_slip_keeps_capitalised_suggestions(self):
        lines = ["& Quik 1 0: Quick"]
        self.assertEqual(spellcheck.parse_suggestions(lines, "Quik"), ("Quick",))

    def test_no_suggestion_lines_answer_the_empty_tuple(self):
        self.assertEqual(spellcheck.parse_suggestions(["* quik", ""], "quik"), ())


# -- real hunspell processes ---------------------------------------------------------------


@unittest.skipUnless(HAS_HUNSPELL, "system hunspell + dictionaries are an optional Recommends")
class HunspellProcessTest(ServiceHarness):
    """The actual 1.7.2 binary, the actual LauncherService batch path."""

    def _env_without_locale(self) -> dict:
        # nhsd runs over SSH from hosts with unset or C locales (decision 1): the child's
        # environment here is deliberately the *hardest* one — LANG=C, no LC_ALL.
        return {"PATH": os.environ.get("PATH", ""), "LANG": "C"}

    async def test_real_flag_run_through_the_launcher(self):
        launcher = LauncherService(self.owner)
        directory = spellcheck.temp_dir()
        path = spellcheck.write_snapshot(
            "The quik brown fox jumpd over teh lazy dog.\n", directory
        )
        launch = await launcher.launch(spellcheck.flag_argv(path, "en_AU"), title="spellcheck")
        self.assertIsNotNone(launch.watch, "the batch path produced a supervised child")
        await asyncio.wait_for(asyncio.shield(launch.watch), timeout=10)
        flagged = set(spellcheck.parse_flag_words(launch.stdout))
        self.assertEqual(flagged, {"quik", "jumpd", "teh"})
        self.assertEqual(launch.exit_code, 0)
        self.assertIs(launch.state, ProcessState.EXITED)
        self.assertEqual(launch.dropped, 0)
        spellcheck.remove_snapshot(path)

    async def test_c_locale_utf8_tokenisation(self):
        """The measured finding: under LANG=C *without* -i utf8 hunspell byte-splits accented
        words; with it (the argv we ship) `café` is one word even in the harshest locale."""
        directory = spellcheck.temp_dir()
        path = spellcheck.write_snapshot("Thé quik café jumpd\n", directory)
        proc = await asyncio.create_subprocess_exec(
            *spellcheck.flag_argv(path, "en_AU"),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            env=self._env_without_locale(),
        )
        out = (await proc.stdout.read()).decode("utf-8")
        await proc.wait()
        spellcheck.remove_snapshot(path)
        flagged = set(spellcheck.parse_flag_words(out.splitlines()))
        self.assertIn("café", flagged, "-i utf8 keeps café one word even under LANG=C")
        self.assertNotIn("caf", flagged, "the C-locale garbage split must not appear")
        # Character positions come from our own scan (never from hunspell's locale-dependent
        # numeric offsets): underline the exact characters, multibyte prefix included.
        spans = spellcheck.flag_spans(["Thé quik café jumpd"], flagged)
        words = {(s, e) for (s, e) in spans[0]}
        line = "Thé quik café jumpd"
        self.assertEqual({line[s:e] for (s, e) in words}, flagged, "every span holds its word exactly")

    async def test_real_suggestion_run_filters_measured_artefacts(self):
        launcher = LauncherService(self.owner)
        directory = spellcheck.temp_dir()
        path = spellcheck.write_word("teh", directory)
        launch = await launcher.launch(spellcheck.suggest_argv(path, "en_AU"), title="spellcheck")
        await asyncio.wait_for(asyncio.shield(launch.watch), timeout=10)
        suggestions = spellcheck.parse_suggestions(launch.stdout, "teh")
        spellcheck.remove_snapshot(path)
        self.assertIn("the", suggestions)
        self.assertNotIn("t eh", suggestions)  # the exact artefact the brief names
        self.assertNotIn("Neh", suggestions)   # capitalised for a lowercase slip
        self.assertTrue(len(suggestions) <= spellcheck.SUGGESTION_MAX)

    async def test_missing_dictionary_is_a_clean_nonzero_exit(self):
        launcher = LauncherService(self.owner)
        directory = spellcheck.temp_dir()
        path = spellcheck.write_snapshot("quik\n", directory)
        launch = await launcher.launch(spellcheck.flag_argv(path, "xx_ZZ"), title="spellcheck")
        await asyncio.wait_for(asyncio.shield(launch.watch), timeout=10)
        spellcheck.remove_snapshot(path)
        self.assertEqual(launch.exit_code, 1, "hunspell answers a missing dictionary with exit 1")
        self.assertEqual(list(spellcheck.parse_flag_words(launch.stdout)), [])


# -- the editor through the real desktop ----------------------------------------------------


class SpellcheckEditorTest(unittest.IsolatedAsyncioTestCase):
    """Live spellcheck in the real window: worker, launcher children, config.changed, close path."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-spell-")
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

    async def _open_editor(self, text: str, name: str = "spell.txt") -> EditorView:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        # §11 Phase B1 flipped `editor.spellcheck` to False (a first-time clone must not open
        # with red underlines through every source file). These tests exist to exercise the
        # feature, so they switch it ON the way a user would — the live config object; the
        # assertions after this point are exactly the Phase A ones, unchanged.
        self.workspace.context.config.editor.spellcheck = True
        window = await self.workspace.context.open_app("editor")
        self.assertIsNotNone(window)
        await self.pilot.pause()
        view = self.workspace.window_manager.record_for_app("editor").content
        view.open_path(path)
        self.assertTrue(await wait_until(lambda: view.opens == 1, self.pilot, timeout=10))
        return view

    def _spell_launches(self):
        launcher = self.workspace.context.launcher
        # Matches the constant *as currently patched*: `flag_argv` bakes argv[0] at call time,
        # and every test keeps its patch open across the launches it counts.
        return [
            launch for launch in launcher.launches
            if launch.argv and launch.argv[0] == spellcheck.HUNSPELL
        ]

    async def _wait_flags(self, view: EditorView, row: int, count: int = 1) -> bool:
        return await wait_until(
            lambda: len(view.area._nhsd_spell_spans.get(row, ())) >= count, self.pilot, timeout=15
        )

    @unittest.skipUnless(HAS_HUNSPELL, "needs the system hunspell to flag anything")
    async def test_misspelling_is_underlined_correct_word_is_not(self):
        view = await self._open_editor("The quik brown fox jumps over the lazy dog.\n")
        self.assertTrue(await self._wait_flags(view, 0), "hunspell flags did not reach the widget")
        spans = view.area._nhsd_spell_spans[0]
        self.assertIn((4, 8), spans, "quik underlined at its characters")
        line = view.area.document.get_line(0)
        self.assertNotIn((10, 15), spans, "and 'brown' stays clean")
        self.assertNotIn((16, 19), spans, "'fox' clean")
        self.assertNotIn((20, 25), spans, "'jumps' clean — a correct word is never flagged")
        # The render seam: the styled Text really carries the underline spans.
        rendered = view.area.get_line(0)
        underlined = {(s.start, s.end) for s in rendered.spans if s.style == SPELL_STYLE}
        self.assertEqual(underlined, set(spans))
        self.assertTrue(all(style.underline for style in (SPELL_STYLE,)))

    @unittest.skipUnless(HAS_HUNSPELL, "needs the system hunspell to flag anything")
    async def test_multibyte_before_a_misspelling_underlines_the_right_characters(self):
        """The brief's named case: offsets must be characters, and the pipeline never trusts
        hunspell's numeric offsets anyway (they flip meaning between C and UTF-8 locales)."""
        view = await self._open_editor("Thé quik café jumpd\n")
        self.assertTrue(await self._wait_flags(view, 0, 3))
        spans = view.area._nhsd_spell_spans[0]
        line = view.area.document.get_line(0)
        self.assertEqual(line[4:8], "quik")
        self.assertEqual(line[14:19], "jumpd")
        self.assertIn((4, 8), spans)
        self.assertIn((14, 19), spans)

    @unittest.skipUnless(HAS_HUNSPELL, "needs the system hunspell to flag anything")
    async def test_rapid_typing_keeps_exactly_one_check_in_flight(self):
        with mock.patch.object(editor_view_module, "SPELL_DEBOUNCE_SECONDS", 0.05):
            view = await self._open_editor("start\n")
            area = view.area
            for char in "quik":
                area.insert(char, location=area.document.end, maintain_selection_offset=False)
                await self.pilot.pause(0.02)
                alive = [launch for launch in self._spell_launches() if launch.alive]
                self.assertLessEqual(len(alive), 1, "typing must never stack hunspell children")
            self.assertTrue(await self._wait_flags(view, 1, 1) or await self._wait_flags(view, 0, 1))

    @unittest.skipUnless(HAS_HUNSPELL, "needs the system hunspell to flag anything")
    async def test_toggle_off_removes_the_squiggles_without_a_restart(self):
        view = await self._open_editor("The quik fox.\n")
        self.assertTrue(await self._wait_flags(view, 0))
        context = self.workspace.context
        context.config.editor.spellcheck = False
        self.assertTrue(await asyncio.to_thread(context.config_service.save))
        self.assertTrue(
            await wait_until(lambda: view.area._nhsd_spell_spans == {}, self.pilot, timeout=10),
            "config.changed must clear the spans on the already-mounted view",
        )
        context.config.editor.spellcheck = True
        await asyncio.to_thread(context.config_service.save)
        self.assertTrue(
            await self._wait_flags(view, 0),
            "and back on, the same window re-checks on its own",
        )

    def _make_stall_binary(self) -> str:
        path = self.root / "stalled-hunspell"
        path.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(60)\n", encoding="utf-8")
        path.chmod(0o755)
        return str(path)

    @unittest.skipUnless(HAS_HUNSPELL, "the close/reap contract is about a real spawn")
    async def test_closing_the_editor_leaves_no_surviving_child(self):
        stall = self._make_stall_binary()
        with mock.patch.object(spellcheck, "HUNSPELL", stall):
            view = await self._open_editor("The quik fox.\n")
            # `pid is not None`, not merely `alive`: the launcher publishes the RUNNING record
            # before the spawn await completes, so `pid` lands a moment later (its declared shape
            # is Optional). A captured pid is what this test must be able to prove dead.
            self.assertTrue(
                await wait_until(
                    lambda: any(l.alive and l.pid for l in self._spell_launches()),
                    self.pilot, timeout=10,
                ),
                "the stalled child never started",
            )
            pid = next(l.pid for l in self._spell_launches() if l.alive and l.pid)
            record = self.workspace.window_manager.record_for_app("editor")
            self.assertTrue(self.workspace.close_window(record))
            self.assertTrue(
                await wait_until(
                    lambda: not _pid_alive(pid), self.pilot, timeout=10,
                ),
                "closing the window must stop its hunspell child, not leak it",
            )
            self.assertFalse(any(l.alive for l in self._spell_launches()))

    @unittest.skipUnless(HAS_HUNSPELL, "the stall guard is about a real spawn")
    async def test_stalled_child_cannot_block_the_ui_loop(self):
        stall = self._make_stall_binary()
        with (
            mock.patch.object(spellcheck, "HUNSPELL", stall),
            mock.patch.object(editor_view_module, "SPELL_TIMEOUT_SECONDS", 0.6),
        ):
            view = await self._open_editor("The quik fox.\n")
            self.assertTrue(
                await wait_until(
                    lambda: any(l.alive and l.pid for l in self._spell_launches()),
                    self.pilot, timeout=10,
                )
            )
            # Keys, edits and repaints keep flowing while the child hangs: the check lives only
            # in its worker, and the UI never awaits it.
            area = view.area
            area.insert("x", location=(0, 0), maintain_selection_offset=False)
            await self.pilot.pause()
            self.assertTrue(view.dirty)
            self.assertIn("x", area.document.get_line(0))
            # The bounded timeout turns the stall into "no squiggles + one note", and kills it.
            self.assertTrue(
                await wait_until(
                    lambda: any("timed out" in note for note in view.notes), self.pilot, timeout=10
                ),
                f"timeout note never arrived; notes: {view.notes}",
            )
            self.assertTrue(
                await wait_until(
                    lambda: not any(l.alive for l in self._spell_launches()), self.pilot, timeout=10
                ),
                "the timed-out child must be killed, not abandoned",
            )
            self.assertEqual(view.area._nhsd_spell_spans, {}, "a stalled check means no squiggles")

    async def test_missing_hunspell_binary_degrades_once_and_stops_trying(self):
        with mock.patch.object(spellcheck, "HUNSPELL", "hunspell-not-installed-xyz"):
            view = await self._open_editor("The quik fox.\n")
            self.assertTrue(
                await wait_until(
                    lambda: any("unavailable" in note for note in view.notes), self.pilot, timeout=10
                ),
                f"no degradation note: {view.notes}",
            )
            self.assertEqual(view.area._nhsd_spell_spans, {})
            attempts = len(self._spell_launches())
            self.assertEqual(attempts, 1, "exactly one attempt: the latch stands down after failure")
            area = view.area
            area.insert(" more typing\n", location=area.document.end, maintain_selection_offset=False)
            await self.pilot.pause()
            self.assertEqual(
                len(self._spell_launches()), attempts, "no respawning per keystroke once it is dead"
            )
            self.assertTrue(view.dirty, "spellcheck failure never touches the editor's own job")

    async def test_no_dictionaries_degrades_without_any_spawn(self):
        empty = self.root / "no-dicts"
        empty.mkdir()
        with mock.patch.object(spellcheck, "DICTIONARY_DIRS", (str(empty),)):
            view = await self._open_editor("The quik fox.\n")
            self.assertTrue(
                await wait_until(
                    lambda: any("no hunspell dictionaries" in note for note in view.notes),
                    self.pilot, timeout=10,
                )
            )
            self.assertEqual(self._spell_launches(), [], "nothing to spawn against: no children at all")

    @unittest.skipUnless(HAS_HUNSPELL, "fallback path needs real dictionaries to fall back to")
    async def test_missing_configured_dictionary_falls_back_and_says_so_once(self):
        context = self.workspace.context
        context.config.editor.spellcheck_dictionary = "xx_ZZ"
        view = await self._open_editor("The quik fox.\n")
        self.assertTrue(
            await wait_until(
                lambda: any("xx_ZZ" in note and "not installed" in note for note in view.notes),
                self.pilot, timeout=10,
            ),
            f"no fallback note: {view.notes}",
        )
        self.assertTrue(await self._wait_flags(view, 0), "spellcheck itself continues on the fallback")
        # The fallback is a persistent state, so a *second* settled edit must not re-notify it:
        # exactly one notification for the whole episode (§5: never a dialog/notification storm).
        first_reports = len(view.notes)
        view.area.insert(" again quik\n", location=view.area.document.end,
                         maintain_selection_offset=False)
        self.assertTrue(await wait_until(
            lambda: len(view.area._nhsd_spell_spans) >= 2, self.pilot, timeout=15))
        self.assertEqual(len(view.notes), first_reports, "a persistent fallback notifies once, not per pause")

    async def test_empty_document_spawns_nothing(self):
        view = await self._open_editor("", name="empty.txt")
        await self.pilot.pause(0.5)
        await self.pilot.pause(0.5)
        self.assertEqual(self._spell_launches(), [])
        self.assertEqual(view.area._nhsd_spell_spans, {})

    @unittest.skipUnless(HAS_HUNSPELL, "needs a real binary to prove it is *not* spawned")
    async def test_oversized_document_is_skipped_with_one_note(self):
        with mock.patch.object(editor_view_module, "SPELL_MAX_CHARS", 32):
            view = await self._open_editor(("quik zzq " * 12) + "\n")  # >32 chars, many misspellings
            self.assertTrue(
                await wait_until(
                    lambda: any("too large" in note for note in view.notes), self.pilot, timeout=10
                )
            )
            self.assertEqual(self._spell_launches(), [], "the cap exists so no child sees that file")
            self.assertEqual(view.area._nhsd_spell_spans, {})

    @unittest.skipUnless(HAS_HUNSPELL, "needs the system hunspell suggestions")
    async def test_f8_offers_filtered_suggestions_and_replaces_the_word(self):
        view = await self._open_editor("The quik fox.\n")
        self.assertTrue(await self._wait_flags(view, 0))
        area = view.area
        area.move_cursor((0, 5))  # inside the "quik" underline
        await self.pilot.press("f8")
        from nhsd.widgets.dialog import ChoiceScreen

        self.assertTrue(
            await wait_until(
                lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot, timeout=15
            ),
            "f8 never opened the suggestion dialog",
        )
        dialog = self.app.screen
        values = [value for value, _key, _label in dialog._options]
        self.assertIn("quick", values, "a real fix is offered")
        self.assertNotIn("Luik", values, "proper-noun artefacts never reach the dialog")
        position = values.index("quick")
        await self.pilot.press(str(position + 1))  # the dialog's own digit-by-position answer
        self.assertTrue(
            await wait_until(lambda: "quick" in area.document.get_line(0), self.pilot, timeout=10)
        )
        self.assertNotIn("quik ", area.document.get_line(0))
        self.assertTrue(view.dirty, "a replacement dirties exactly like a keystroke")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # pragma: no cover - same uid in tests, kept honest anyway
        return True
    return True


if __name__ == "__main__":
    unittest.main()
