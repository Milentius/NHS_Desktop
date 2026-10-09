"""§11 P9 — clipboard integration: the bounded OSC 52 seam, Files copy, editor selection, prompt copy.

Two layers, matching the phase's shape:

* `Osc52Test` — the encoding itself, asserted as *exact bytes* for known inputs (the §11 gate:
  "well-formed base64 OSC 52 emission per copy action" and "the escape-encoding test must fail if
  the base64 is wrong — prove it with a control"), plus the cap as a decision over sizes.
* `ClipboardDesktopTest` — the real desktop (`NhsdApp.run_test`, real widgets, real keys through the
  pilot) with `app._driver.write` captured: every acceptance question — what a Files row copies, what
  a `TextArea` selection copies, what an oversized copy does *not* do — is answered by decoding the
  bytes that reached the app's own output channel, not by trusting a notification.

Selection APIs are the ones 8.2.8 actually provides (see `architecture/09-clipboard.md`'s
investigation): `TextArea.selected_text`/`select_all`, `Input.selection` offsets, the screen's
`copy_text` chord. Nothing here mocks a framework that does not exist.
"""

from __future__ import annotations

import base64
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING
from unittest import mock

from textual.app import App
from textual.document._document import Selection as DocumentSelection
from textual.screen import Screen
from textual.widgets import DataTable, Input

from nhsd.app import NhsdApp
from nhsd.apps.files.view import FilesView
from nhsd.apps.editor.view import EditorView
from nhsd.util import osc52
from nhsd.widgets.dialog import PromptScreen
from tests.helpers import close_nhsd_handlers, wait_until

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.shell.workspace import WorkspaceScreen


CAP = osc52.MAX_CLIPBOARD_BYTES


def env_for(root: Path) -> dict[str, str]:
    """An isolated `$HOME` + XDG set; nothing touches the user's real config (§6)."""
    return {
        "HOME": str(root),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CONFIG_DIRS": str(root / "etc" / "xdg"),
        "TERM": "xterm",
    }


class RecordingApp(App[None]):
    """A bare running app whose driver records writes — for the duck-typed `emit` contract."""

    ENABLE_COMMAND_PALETTE = False

    def get_default_screen(self) -> Screen:
        return Screen()


class Osc52Test(unittest.TestCase):
    """The pure half: framing, base64, sizes, refusals — no UI anywhere (§2's reason for util/)."""

    # -- exact bytes ---------------------------------------------------------------------

    def test_encode_is_the_exact_sequence_for_a_known_control_input(self):
        # The control case §11 P9 asks for: "Hello, world!" base64-encodes to
        # SGVsbG8sIHdvcmxkIQ== by inspection (not by calling the same function twice), so a wrong
        # alphabet, a missing '=' pad, or reordered framing fails this assertion rather than
        # agreeing with a bug.
        self.assertEqual(
            osc52.encode("Hello, world!"),
            "\x1b]52;c;SGVsbG8sIHdvcmxkIQ==\x1b\\",
        )

    def test_framing_is_csi_osc_prefix_selection_c_and_st_terminator(self):
        sequence = osc52.encode("x")
        self.assertTrue(sequence.startswith("\x1b]52;c;"), "ESC ] 52 ; c ;")
        self.assertTrue(sequence.endswith("\x1b\\"), "ST, not BEL")
        self.assertNotIn("\x07", sequence, "8.2.8's own seam ends in BEL; P9's contract is ST")
        payload = sequence[len("\x1b]52;c;") : -len("\x1b\\")]
        self.assertRegex(payload, r"^[A-Za-z0-9+/=]+$", "base64-only payload")

    def test_newline_and_tab_survive_as_data_never_as_framing(self):
        text = "line one\nline two\tend\r"
        sequence = osc52.encode(text)
        self.assertNotIn("\n", sequence)
        self.assertNotIn("\r", sequence)
        payload = sequence[len(osc52.OSC_PREFIX) : -len(osc52.OSC_TERMINATOR)]
        self.assertEqual(base64.b64decode(payload).decode("utf-8"), text)

    def test_arbitrary_utf8_round_trips_byte_exact(self):
        for text in (
            "",
            " a b ",
            "héllo wörld ✓",
            "日本語とemoji 😀",
            "!?.,;:'\"`()[]{}/\\<>|~@#$%^&*-_+=",
            "\x00control\x01chars\x7f",
        ):
            with self.subTest(text=repr(text)):
                payload = osc52.encode(text)[len(osc52.OSC_PREFIX) : -len(osc52.OSC_TERMINATOR)]
                self.assertEqual(base64.b64decode(payload), text.encode("utf-8"))

    def test_undecodable_filename_bytes_round_trip_via_surrogateescape(self):
        # §9: names from disk are truth. os.scandir hands back a str with lone surrogates for
        # undecodable bytes; the payload must carry those exact bytes, not raise and not rewrite.
        raw = b"bad-\xff-name"
        text = os.fsdecode(raw)
        self.assertEqual(osc52.payload_of(text), raw)

    # -- the cap -------------------------------------------------------------------------

    def test_payload_size_is_utf8_bytes_not_characters(self):
        self.assertEqual(osc52.payload_for("✓" * 3).payload_bytes, 9)
        self.assertEqual(osc52.payload_for("abc").payload_bytes, 3)

    def test_maximum_payload_is_accepted_and_one_byte_over_is_refused(self):
        at_cap = osc52.payload_for("x" * CAP)
        self.assertIs(at_cap.status, osc52.Status.COPIED)
        self.assertEqual(at_cap.payload_bytes, CAP)
        self.assertIsNotNone(at_cap.sequence)
        over = osc52.payload_for("x" * (CAP + 1))
        self.assertIs(over.status, osc52.Status.TOO_LARGE)
        self.assertEqual(over.payload_bytes, CAP + 1)
        self.assertIsNone(over.sequence, "a refused copy must have no sequence to send")

    def test_oversized_multibyte_counts_bytes_not_codepoints(self):
        # CAP // 3 three-byte chars = 65,535 bytes: at the cap. One more three-byte char is
        # 65,538 — over it by two bytes, while the *character* count grows by a single codepoint.
        boundary = osc52.payload_for("✓" * (CAP // 3))
        self.assertIs(boundary.status, osc52.Status.COPIED)
        self.assertEqual(boundary.payload_bytes, 3 * (CAP // 3))
        just_over = osc52.payload_for("✓" * (CAP // 3) + "✓")
        self.assertIs(just_over.status, osc52.Status.TOO_LARGE)
        self.assertEqual(just_over.payload_bytes, 3 * (CAP // 3) + 3)

    def test_empty_text_is_refused_as_empty_not_copied(self):
        outcome = osc52.payload_for("")
        self.assertIs(outcome.status, osc52.Status.EMPTY)
        self.assertIsNone(outcome.sequence)

    def test_fits_agrees_with_the_payload_decision(self):
        self.assertTrue(osc52.fits("small"))
        self.assertFalse(osc52.fits("x" * (CAP + 1)))
        self.assertFalse(osc52.fits(""))  # EMPTY is not COPIED: nothing to carry

    # -- the emit contract ----------------------------------------------------------------

    def test_emit_writes_the_sequence_to_the_apps_driver_and_nowhere_else(self):
        recorded: list[str] = []

        class Recorder:
            write = staticmethod(lambda data: recorded.append(data))

        app = RecordingApp()
        app._driver = Recorder()  # the seam is `Driver.write(str)` — 8.2.8's own contract
        outcome = osc52.emit(app, "clip me")
        self.assertIs(outcome.status, osc52.Status.COPIED)
        self.assertEqual(recorded, [osc52.encode("clip me")])

    def test_emit_sends_nothing_for_a_refusal_and_reports_the_size(self):
        recorded: list[str] = []

        class Recorder:
            write = staticmethod(lambda data: recorded.append(data))

        app = RecordingApp()
        app._driver = Recorder()
        self.assertIs(osc52.emit(app, "x" * (CAP + 1)).status, osc52.Status.TOO_LARGE)
        self.assertIs(osc52.emit(app, "").status, osc52.Status.EMPTY)
        self.assertEqual(recorded, [])

    def test_a_refused_emit_without_a_driver_still_tells_the_truth_about_size(self):
        class NoDriver:
            _driver = None

        outcome = osc52.emit(NoDriver(), "x" * (CAP + 1))
        self.assertIs(outcome.status, osc52.Status.TOO_LARGE)
        self.assertEqual(outcome.payload_bytes, CAP + 1)

    def test_encoding_a_copy_produces_no_log_records(self):
        # §9/§14: clipboard contents never enter logs. The module holds no logger at all; this
        # pins that it stays that way through the whole emit path.
        app = RecordingApp()

        class Recorder:
            write = staticmethod(lambda data: None)

        app._driver = Recorder()
        with self.assertNoLogs("nhsd", level="DEBUG"):
            osc52.emit(app, "secret-ish text")


class ClipboardDesktopTest(unittest.IsolatedAsyncioTestCase):
    """The copy sources through the real desktop: keys, widgets, captured wire bytes."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-clip-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.root = Path(self._tmp)
        patcher = mock.patch.dict(os.environ, env_for(self.root), clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace: "WorkspaceScreen" = self.app.screen
        # Capture at the seam the copy paths *write through*: the driver. The saved bound method
        # is the cleanup, so the headless driver's own no-op write is restored exactly.
        self.writes: list[str] = []
        driver = self.app._driver
        original_write = driver.write
        self.addCleanup(lambda: setattr(driver, "write", original_write))
        driver.write = lambda data: self.writes.append(data)
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - teardown of a torn-down app
            pass

    # -- helpers -------------------------------------------------------------------------

    def copied(self) -> list[str]:
        """Every OSC 52 payload that reached the driver this test so far, decoded back to str."""
        out = []
        for data in self.writes:
            start = data.find("\x1b]52;c;")
            if start >= 0:
                end = data.index("\x1b\\", start)
                b64 = data[start + len("\x1b]52;c;") : end]
                out.append(base64.b64decode(b64).decode("utf-8", "surrogateescape"))
        return out

    async def _open_files(self) -> FilesView:
        await self.workspace.context.open_app("files")
        view = self.workspace.window_manager.record_for_app("files").content
        self.assertIsInstance(view, FilesView)
        self.assertTrue(await wait_until(lambda: bool(view.listing), self.pilot, timeout=10))
        return view

    async def _open_editor(self) -> EditorView:
        await self.workspace.context.open_app("editor")
        view = self.workspace.window_manager.record_for_app("editor").content
        self.assertIsInstance(view, EditorView)
        return view

    def notifications(self) -> list[str]:
        return [str(note) for note in self.workspace.notify_service.recent(20)]

    # -- the seam on the real app -----------------------------------------------------------

    async def test_app_seam_writes_the_bounded_sequence_and_sets_the_paste_register(self):
        self.app.copy_to_clipboard("clip me")
        self.assertEqual(self.copied(), ["clip me"])
        # Textual's in-memory register stays consistent so the widgets' delivered ctrl+v keeps
        # pasting what ctrl+c took (§0 P9 addendum); nothing else retains the text.
        self.assertEqual(self.app.clipboard, "clip me")
        self.assertIn("Copied 7 bytes", self.notifications()[-1])

    async def test_app_seam_refuses_oversized_without_sending_or_storing(self):
        self.app.copy_to_clipboard("x" * (CAP + 1))
        self.assertEqual(self.copied(), [], "a refused copy must put nothing on the wire")
        self.assertEqual(self.app.clipboard, "", "refused text must not enter even the paste register")
        latest = self.notifications()[-1]
        self.assertIn("Selection is", latest)
        self.assertIn(f"{CAP + 1:,}", latest)
        self.assertIn(f"{CAP:,}", latest)
        self.assertNotIn("xxx", latest, "the refusal names sizes, never content")

    async def test_app_seam_ignores_an_empty_copy(self):
        self.app.copy_to_clipboard("")
        self.assertEqual(self.copied(), [])
        self.assertEqual(self.workspace.notify_service.recent(1), ())

    # -- Files: path and name ---------------------------------------------------------------

    async def test_files_copies_the_cursor_rows_path_and_name_exact_bytes(self):
        (self.root / "wörld file.txt").write_text("x", encoding="utf-8")
        (self.root / "alpha.txt").write_text("x", encoding="utf-8")
        view = await self._open_files()
        table = view.query_one(DataTable)
        names = [entry.name for entry in view.visible_entries()]
        self.assertIn("wörld file.txt", names)
        table.move_cursor(row=names.index("wörld file.txt"))
        await self.pilot.press("c")
        await self.pilot.pause()
        self.assertEqual(
            self.copied(), [str(self.root / "wörld file.txt")],
            "path copy = the absolute path of the highlighted row, Unicode and space intact",
        )
        self.writes.clear()
        await self.pilot.press("C")  # the classic wire's Shift+C: byte 'C', key name "C" (measured)
        await self.pilot.pause()
        self.assertEqual(self.copied(), ["wörld file.txt"])

    async def test_files_copy_notification_reports_the_decision_not_raw_content(self):
        (self.root / "beta.txt").write_text("x", encoding="utf-8")
        view = await self._open_files()
        table = view.query_one(DataTable)
        names = [entry.name for entry in view.visible_entries()]
        table.move_cursor(row=names.index("beta.txt"))
        before = len(self.workspace.notify_service.history)
        await self.pilot.press("c")
        await self.pilot.pause()
        notes = self.workspace.notify_service.recent(5)
        self.assertEqual(len(notes), before + 1)
        self.assertEqual(notes[0].title, "Clipboard")
        self.assertIn("Copied path", notes[0].body)

    async def test_files_copy_of_nothing_selected_says_so_and_writes_nothing(self):
        view = await self._open_files()
        empty = self.root / "empty-dir"
        empty.mkdir()
        view.navigate(empty)
        self.assertTrue(
            await wait_until(
                lambda: view.listing is not None and view.listing.path == str(empty),
                self.pilot, timeout=10,
            )
        )
        await self.pilot.press("c")
        await self.pilot.pause()
        self.assertEqual(self.copied(), [])
        self.assertIn("Nothing selected", self.notifications()[-1])

    async def test_files_copy_is_markup_inert_for_a_bracketed_name(self):
        # §9: a name holding "[b]" must arrive as data and be *reported* as data.
        (self.root / "[b]bold").write_text("x", encoding="utf-8")
        view = await self._open_files()
        table = view.query_one(DataTable)
        names = [entry.name for entry in view.visible_entries()]
        table.move_cursor(row=names.index("[b]bold"))
        await self.pilot.press("C")
        await self.pilot.pause()
        self.assertEqual(self.copied(), ["[b]bold"])

    # -- editor: the TextArea selection, exactly --------------------------------------------

    async def _editor_with(self, text: str) -> EditorView:
        path = self.root / "clip.txt"
        path.write_text(text, encoding="utf-8")
        view = await self._open_editor()
        view.open_path(path)
        self.assertTrue(await wait_until(lambda: view.opens == 1, self.pilot, timeout=10))
        return view

    async def test_editor_ctrl_c_copies_the_selection_including_newlines_and_unicode(self):
        body = "# héllo wörld\nline two ✓\nthird\n"
        view = await self._editor_with(body)
        area = view.area
        # Build the selection the way a keyboard does — 8.2.8's own chords, via the pilot.
        await self.pilot.press("home")
        await self.pilot.press("shift+down")
        await self.pilot.press("shift+end")
        expected = "# héllo wörld\nline two ✓"
        self.assertEqual(area.selected_text, expected)
        await self.pilot.press("ctrl+c")
        await self.pilot.pause()
        self.assertEqual(self.copied(), [expected])
        self.assertEqual(self.app.clipboard, expected)

    async def test_editor_empty_selection_copies_nothing(self):
        view = await self._editor_with("abc\ndef\n")
        view.area.selection = DocumentSelection.cursor((0, 0))
        await self.pilot.press("ctrl+c")  # TextArea raises SkipAction; the seam never runs
        await self.pilot.pause()
        self.assertEqual(self.copied(), [])

    async def test_editor_selection_at_the_cap_is_carried(self):
        view = await self._editor_with("x" * CAP)
        view.area.select_all()  # the public 8.2.8 API (F7's action)
        await self.pilot.press("ctrl+c")
        await self.pilot.pause()
        payloads = self.copied()
        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0], "x" * CAP)

    async def test_editor_oversized_selection_is_refused_with_no_wire_bytes(self):
        view = await self._editor_with("x" * (CAP + 1))
        view.area.select_all()
        await self.pilot.press("ctrl+c")
        await self.pilot.pause()
        self.assertEqual(self.copied(), [])
        latest = self.notifications()[-1]
        self.assertIn(f"{CAP + 1:,}", latest)
        self.assertNotIn("xxx", latest, "refusal names the size, never the content")
        # responsive: the desktop still takes keys afterwards (§8/§13)
        await self.pilot.press("escape")
        await self.pilot.pause()

    async def test_guarded_cut_within_cap_deletes_and_copies(self):
        view = await self._editor_with("keep\ncutme\n")
        area = view.area
        area.selection = DocumentSelection((1, 0), (1, 5))
        await self.pilot.press("ctrl+x")
        await self.pilot.pause()
        self.assertEqual(self.copied(), ["cutme"])
        self.assertEqual(area.text, "keep\n\n")

    async def test_guarded_cut_over_cap_refuses_and_touches_nothing(self):
        # 8.2.8's cut copies *after* deleting; the guard inverts that: an over-cap cut must leave
        # the buffer exactly as it was, or the refusal would have eaten the text it refused.
        view = await self._editor_with("x" * (CAP + 1))
        area = view.area
        before = area.text
        area.select_all()
        await self.pilot.press("ctrl+x")
        await self.pilot.pause()
        self.assertEqual(self.copied(), [])
        self.assertEqual(area.text, before, "a refused cut must not modify the buffer")
        self.assertIn("buffer was not touched", self.notifications()[-1])


class PromptClipboardTest(unittest.IsolatedAsyncioTestCase):
    """Dialog text: the Input's own selection API, through the same seam."""

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-clip-prompt-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        patcher = mock.patch.dict(os.environ, env_for(Path(self._tmp)), clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=(100, 30))
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace: "WorkspaceScreen" = self.app.screen
        self.writes: list[str] = []
        driver = self.app._driver
        original_write = driver.write
        self.addCleanup(lambda: setattr(driver, "write", original_write))
        driver.write = lambda data: self.writes.append(data)
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover
            pass

    def copied(self) -> list[str]:
        """OSC 52 payloads only (the driver also carries repaint frames)."""
        out = []
        for data in self.writes:
            start = data.find("\x1b]52;c;")
            if start >= 0:
                end = data.index("\x1b\\", start)
                out.append(base64.b64decode(data[start + len(osc52.OSC_PREFIX) : end]).decode(
                    "utf-8", "surrogateescape"))
        return out

    async def test_prompt_input_selection_copies_exact_text(self):
        self.workspace.action_run_command()  # ctrl+r's door: the run-command PromptScreen
        await self.pilot.pause()
        prompt = self.app.screen
        self.assertIsInstance(prompt, PromptScreen)
        field = prompt.query_one(Input)
        field.focus()
        await self.pilot.pause()
        field.value = "clip wörld π"
        field.selection = (0, len(field.value))  # the real 8.2.8 Input selection API
        await self.pilot.press("ctrl+c")
        await self.pilot.pause()
        # Exactly one OSC 52 sequence (the driver carries repaint frames too, so count the copies,
        # not the writes) — framed and terminated the way the seam promises.
        self.assertEqual(self.copied(), ["clip wörld π"])
        self.assertTrue(any(
            w.startswith(osc52.OSC_PREFIX) and w.endswith(osc52.OSC_TERMINATOR)
            for w in self.writes
        ))
        await self.pilot.press("escape")  # esc still cancels the dialog (priority binding)

    async def test_prompt_empty_selection_copies_nothing(self):
        self.workspace.action_run_command()
        await self.pilot.pause()
        field = self.app.screen.query_one(Input)
        field.focus()
        await self.pilot.press("x")
        field.selection = (1, 1)
        await self.pilot.press("ctrl+c")
        await self.pilot.pause()
        self.assertEqual(self.copied(), [], "an empty Input selection writes nothing")
        await self.pilot.press("escape")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
