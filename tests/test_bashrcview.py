"""BM1 view tests: the apply pipeline on a live desktop, the refusal doors, the fold ladder.

The desktop-facing flows run against a **real** `LauncherService` and the **real** `bash -n`
(spawned only through the launcher, the desktop's one process parent — §5): this chunk's
whole gate is that the syntax check is a live one-shot child over a temp copy, and a unit
test cannot prove a spawn. Everything else stays hermetic: the whole run lives in a
throwaway `$HOME` + XDG sandbox (the `isolated_env` pattern of `tests/test_settings_app.py`),
so the machine's actual `~/.bashrc` is never in reach (BM1 non-goal 5), and the fixture files
are throwaway bytes — parsed by bash only via `-n`, never sourced.

Bare-mount classes (no desktop) prove the degrade path (`_syntax_pass` refuses without a
launcher), the derived hint strip, and the fold ladder at 46×13 / the 40×12 floor — the same
resilience shape `PaneResilienceTest` pins for the Control Panel.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from contextlib import suppress
from pathlib import Path
from unittest import mock

from textual.app import App
from textual.geometry import Region

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps.bashrc.view import (
    REFUSAL_ABSENT,
    REFUSAL_CHANGED,
    REFUSAL_EDITED,
    REFUSAL_NOT_UTF8,
    BashrcView,
    ScrollReviewScreen,
)
from nhsd.services import bashrc
from nhsd.util.i18n import _
from nhsd.widgets.dialog import ChoiceScreen
from tests.helpers import wait_until


def isolated_env(root: Path) -> dict[str, str]:
    return {
        "HOME": str(root / "home"),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CONFIG_DIRS": str(root / "etc" / "xdg"),
        "TERM": "xterm",
        "COLORTERM": "",
    }


SEED = '# Debian default, earlier PS1 wins nothing\nPS1="\\u@\\h:\\w\\$ "\nalias ll="ls -l"\n'


def plain_block() -> str:
    return "\n".join(bashrc.render_block(bashrc.PROMPT_BLOCK, bashrc.PRESETS[0])) + "\n"


def shown(widget) -> str:
    """The painted text of a Static (the `tests/test_help.py::_text` reader, module-level)."""
    content = widget.content
    return str(getattr(content, "plain", None) or content)


class BashrcSpecTest(unittest.TestCase):
    """§3's contract for the thirteenth app, asserted without a desktop boot."""

    def test_the_spec_is_registered_and_small(self):
        spec = registry.spec("bashrc")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.id, "bashrc")
        self.assertIn(spec, registry.APPS)
        self.assertEqual(spec.title, "BashRC Manager")
        self.assertEqual(spec.category, "tools")  # the Utilities bucket; no new start-menu category
        self.assertEqual(spec.key, "", "no global chord: the palette/Start/tiles are the doors (C2 R1)")
        self.assertFalse(spec.accepts_path)

    def test_every_capability_key_is_classic_wire_safe(self):
        """The SSH hard rule: no alt-chords, no bare digits — f-family and ctrl only (§7)."""
        self.assertEqual(
            {binding.key for binding in BashrcView.BINDINGS},
            {"f7", "ctrl+d", "ctrl+l", "ctrl+y"},
            "BashRC keys are exactly the measured-free classic-wire set (view module docstring)",
        )


class DesktopBashrcTest(unittest.IsolatedAsyncioTestCase):
    """The whole safety pipeline, on the real desktop, in a sandboxed HOME."""

    size = (100, 30)
    seed = SEED

    async def asyncSetUp(self) -> None:
        if shutil.which(bashrc.BASH) is None:  # pragma: no cover - a box with no bash
            self.skipTest("no bash on this box: the syntax gate cannot run")
        self._tmp = tempfile.mkdtemp(prefix="nhsd-bashrc-app-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        root = Path(self._tmp)
        self.home = root / "home"
        self.home.mkdir()
        self.file = self.home / ".bashrc"
        self.state = root / "state" / "nhsd"
        if self.seed is not None:
            self.file.write_text(self.seed, encoding="utf-8")
        self._patches = mock.patch.dict(os.environ, isolated_env(root), clear=False)
        self._patches.start()
        self.addCleanup(self._patches.stop)
        self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.addAsyncCleanup(self._close)

    async def _close(self) -> None:
        with suppress(Exception):
            await self._session.__aexit__(None, None, None)

    async def _open(self) -> BashrcView:
        await self.app.screen.context.open_app("bashrc")
        await self.pilot.pause()
        record = self.app.screen.window_manager.record_for_app("bashrc")
        view = record.content
        self.assertIsInstance(view, BashrcView)
        # let the mount-time reload land before any flow presses keys
        self.assertTrue(await wait_until(lambda: view.last_op == "reload", self.pilot, timeout=10))
        return view

    async def _confirm(self, answer: str = "y") -> None:
        self.assertTrue(
            await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen), self.pilot, timeout=10),
            "the review modal never opened",
        )
        await self.pilot.press(answer)
        await self.pilot.pause()

    # -- the doors ---------------------------------------------------------------------------

    async def test_the_window_opens_in_the_sandbox_only(self) -> None:
        view = await self._open()
        self.assertEqual(view._path, self.file)
        self.assertEqual(bashrc.backups_dir(), self.state / bashrc.BACKUP_DIR_NAME)
        self.assertEqual(view.text, SEED)
        self.assertEqual(bashrc.plan_status(view.text), "absent")

    async def test_apply_via_f7_lands_the_block_and_a_backup(self) -> None:
        view = await self._open()
        await self.pilot.press("f7")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=10),
                        f"apply did not complete: {view.last_op!r} {view._note!r}")
        text = self.file.read_text(encoding="utf-8")
        self.assertTrue(text.startswith(SEED))  # every user line, byte-verbatim, before ours
        self.assertEqual(bashrc.plan_status(text), "intact")
        self.assertTrue(text.endswith("# END NHSD MANAGED (nhsd:bashrc:prompt)\n"))
        self.assertEqual(view.checks, 1, "exactly one bash -n run for one apply")
        backups = bashrc.list_backups(bashrc.backups_dir())
        self.assertEqual([Path(b.path).read_text(encoding="utf-8") for b in backups], [SEED])
        self.assertFalse(list(self.home.glob(".nhsd-bashrc-*")))  # no temp litter
        self.assertFalse(list(self.state.glob("nhsd-bashrc-*")))

    async def test_second_apply_is_a_byte_identical_noop(self) -> None:
        view = await self._open()
        await self.pilot.press("f7")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=10))
        await self.pilot.press("f7")
        self.assertTrue(await wait_until(lambda: view.last_op == "noop", self.pilot, timeout=10),
                        view._note)
        self.assertNotIsInstance(self.app.screen, ScrollReviewScreen)  # nothing to confirm

    async def test_changing_preset_replaces_in_place(self) -> None:
        view = await self._open()
        await self.pilot.press("f7")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=10))
        presets = view.query_one("#presets")
        presets.highlighted = 1  # user@host (focus-independent; `highlighted` is the reactive)
        await self.pilot.pause()
        await self.pilot.press("f7")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "replace", self.pilot, timeout=10),
                        view._note)
        text = self.file.read_text(encoding="utf-8")
        self.assertEqual(text.count("# BEGIN NHSD MANAGED"), 1, "replace-in-place, never a stack")
        self.assertIn(bashrc.PRESETS[1].template, text)
        self.assertNotIn("prompt preset: plain", text)  # the OLD body is gone, not shadowed
        self.assertEqual(bashrc.plan_status(text), "intact")
        self.assertIn('PS1="\\u@\\h:\\w\\$ "', text)  # Debian's line still untouched

    async def test_remove_uses_the_same_door_and_only_takes_ours(self) -> None:
        self.file.write_text("# ours and theirs\n" + plain_block(), encoding="utf-8")
        view = await self._open()
        self.assertEqual(bashrc.plan_status(view.text), "intact")
        await self.pilot.press("ctrl+d")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "remove", self.pilot, timeout=10),
                        view._note)
        self.assertEqual(self.file.read_text(encoding="utf-8"), "# ours and theirs\n")
        # And the second removal is the named refusal, not an error:
        await self.pilot.press("ctrl+d")
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=10))
        self.assertEqual(view._note, REFUSAL_ABSENT)

    # -- the refusals -------------------------------------------------------------------------

    async def test_refuses_an_edited_block_and_touches_nothing(self) -> None:
        tampered = SEED + plain_block().replace("PS1='\\w \\$ '", "PS1='\\w \\$ '  # mine now")
        self.file.write_text(tampered, encoding="utf-8")
        raw_before = self.file.read_bytes()
        view = await self._open()
        self.assertEqual(bashrc.plan_status(view.text), "edited")
        await self.pilot.press("f7")
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=10))
        self.assertEqual(view._note, REFUSAL_EDITED)
        self.assertNotIsInstance(self.app.screen, ScrollReviewScreen)  # refused BEFORE any confirm
        self.assertEqual(self.file.read_bytes(), raw_before)
        self.assertIn(REFUSAL_EDITED, view.notes)  # the notification route carried it too (§5)

    async def test_refuses_a_non_utf8_file_and_keeps_the_bytes(self) -> None:
        raw = b"# user\nexport L=\xff\xfe\n"
        self.file.write_bytes(raw)
        view = await self._open()
        self.assertEqual(view.reason, bashrc.REASON_NOT_UTF8)
        await self.pilot.press("f7")
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=10))
        self.assertEqual(view._note, REFUSAL_NOT_UTF8)
        self.assertEqual(self.file.read_bytes(), raw)

    async def test_refuses_a_malformed_marker_file_by_name(self) -> None:
        broken = SEED + "# BEGIN NHSD MANAGED (nhsd:bashrc:prompt; managed-by=nhsd; sha256=" \
               + "0" * 64 + ")\nPS1='oops'\n"  # never closed
        self.file.write_text(broken, encoding="utf-8")
        view = await self._open()
        await self.pilot.press("f7")
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=10))
        self.assertIn(bashrc.UNCLOSED_BEGIN, view._note)  # the kind names itself in the refusal
        self.assertEqual(self.file.read_text(encoding="utf-8"), broken)

    async def test_refuses_when_bash_is_missing_and_changes_nothing(self) -> None:
        view = await self._open()
        raw_before = self.file.read_bytes()
        with mock.patch.object(bashrc, "BASH", "nhsd-test-no-such-bash"):
            await self.pilot.press("f7")
            await self.pilot.pause()
            self.assertTrue(await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=10),
                            view._note)
        self.assertNotIn("bash -n passed", view._note)
        self.assertEqual(self.file.read_bytes(), raw_before)  # degrade, never brick (§6)
        self.assertFalse(list(self.state.glob("nhsd-bashrc-*")))

    async def test_changed_on_disk_refuses_the_write_after_confirming(self) -> None:
        view = await self._open()
        self.file.write_text(SEED + "# the user saved something while we looked\n", encoding="utf-8")
        await self.pilot.press("f7")
        await self._confirm("y")  # confirmed against a stale plan: the door must catch it
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=10),
                        view._note)
        self.assertEqual(view._note, REFUSAL_CHANGED)
        self.assertNotIn("# BEGIN NHSD MANAGED", self.file.read_text(encoding="utf-8"))
        self.assertIn("# the user saved something while we looked", self.file.read_text(encoding="utf-8"))

    async def test_declining_the_review_writes_nothing(self) -> None:
        view = await self._open()
        raw_before = self.file.read_bytes()
        await self.pilot.press("f7")
        await self._confirm("n")
        self.assertTrue(await wait_until(lambda: view.last_op == "cancel", self.pilot, timeout=10))
        self.assertEqual(self.file.read_bytes(), raw_before)
        self.assertEqual(bashrc.list_backups(bashrc.backups_dir()), ())  # cancel leaves no copies

    # -- backups and restore ---------------------------------------------------------------------

    async def test_restore_walks_the_same_door_back(self) -> None:
        view = await self._open()
        await self.pilot.press("f7")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=10))
        # The user's file then dies some other way; nhsd puts the pre-apply copy back:
        self.file.write_text("GARBAGE\n", encoding="utf-8")
        await self.pilot.press("ctrl+l")  # reload: the view learns the truth (absent block)
        self.assertTrue(await wait_until(
            lambda: view.last_op == "reload" and view.text == "GARBAGE\n", self.pilot, timeout=10))
        await self.pilot.press("ctrl+y")  # nothing highlighted in the backups list -> the chooser
        self.assertTrue(
            await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen), self.pilot, timeout=10))
        await self.pilot.press("enter")  # first option = newest backup (dialog-family rule)
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "restore", self.pilot, timeout=10),
                        view._note)
        # The newest backup predates the apply, so the restore lands the pristine seed —
        # and the post-apply bytes exist once too, inside the FIRST apply's file history:
        self.assertEqual(self.file.read_text(encoding="utf-8"), SEED)
        names = [backup.name for backup in bashrc.list_backups(bashrc.backups_dir())]
        self.assertEqual(len(names), 2, "the pre-restore GARBAGE got its own copy first (§9)")

    async def test_backups_prune_to_ten_on_the_next_write(self) -> None:
        backups = bashrc.backups_dir()
        backups.mkdir(parents=True, exist_ok=True)
        for index in range(13):
            (backups / bashrc._backup_name(None, index)).write_text(f"v{index}\n", encoding="utf-8")
        view = await self._open()
        await self.pilot.press("f7")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=10))
        self.assertEqual(len(view.backups), bashrc.BACKUP_KEEP)  # creation prunes the oldest ours

    # -- the read-only half ----------------------------------------------------------------------

    async def test_details_modal_is_read_only(self) -> None:
        view = await self._open()
        await self.pilot.press("f7")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=10))
        raw = self.file.read_bytes()
        await self.pilot.click("#details")  # the mouse twin of every door in this window
        self.assertTrue(
            await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen), self.pilot, timeout=10)
        )
        await self.pilot.press("escape")
        self.assertTrue(await wait_until(lambda: view.last_op == "details", self.pilot, timeout=10))
        self.assertEqual(self.file.read_bytes(), raw)

    async def test_the_source_pane_and_preview_show_the_truth(self) -> None:
        view = await self._open()
        await self.pilot.pause()
        source = shown(view.query_one("#source"))
        self.assertIn("Debian default", source)          # the read-only pane paints the real file
        self.assertIn('PS1="\\u@\\h:\\w\\$ "', source)  # every line, verbatim, quoting intact
        self.assertNotIn("PS1='", source)                # no candidate text leaks into the pane
        preview = shown(view.query_one("#preview"))
        self.assertIn("~/projects $", preview)           # plain preset, sample-substituted, not raw
        self.assertNotIn("\\w", preview)                 # escapes were RENDERED, not echoed
        self.assertIn("block: absent", shown(view.query_one("#status")))

    # -- the hint strip is derived, never hand-typed ------------------------------------------------

    async def test_the_hint_strip_matches_the_class_bindings(self) -> None:
        view = await self._open()
        text = shown(view.query_one("#hints"))
        rows = BashrcView.hints()
        self.assertEqual(len(rows), len(BashrcView.BINDINGS), "the strip is the class table, row for row")
        for key, description in rows:
            self.assertIn(key, text)          # rendered through shell.actions.chord_display
            self.assertIn(description, text)  # descriptions come from the Binding objects

    async def test_a_binding_removed_from_the_class_leaves_the_strip(self) -> None:
        """Derivation proof: unbind and the strip follows with no edit to the view."""
        kept = [binding for binding in BashrcView.BINDINGS if binding.key != "ctrl+y"]
        self.assertLess(len(kept), len(BashrcView.BINDINGS))
        with mock.patch.object(BashrcView, "BINDINGS", kept):
            rows = BashrcView.hints()
        keys = {key for key, _what in rows}
        self.assertNotIn("ctrl+y", keys)
        self.assertEqual({"f7", "ctrl+d", "ctrl+l"}, keys, "the surviving rows ride along")
        self.assertIn("Apply preset", " ".join(what for _key, what in rows))

class BareMountTest(unittest.IsolatedAsyncioTestCase):
    """No desktop, no launcher: the degrade path and the fold ladder, at the real floors.

    The same shape `tests/test_settings_app.py::PaneResilienceTest` pins for the Control
    Panel (bare mount at the shipped sizes); the sandboxed `$HOME` keeps even these mounts
    away from the machine's own file.
    """

    async def _mount(self, size: tuple[int, int], text: str | None = SEED) -> BashrcView:
        tmp = Path(tempfile.mkdtemp(prefix="nhsd-bashrc-bare-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        file = tmp / ".bashrc"
        if text is not None:
            file.write_text(text, encoding="utf-8")
        patches = mock.patch.dict(os.environ, isolated_env(tmp), clear=False)
        patches.start()
        self.addCleanup(patches.stop)

        class Harness(App[None]):
            ENABLE_COMMAND_PALETTE = False

            async def on_mount(self) -> None:
                await self.screen.mount(BashrcView(None, path=file, backups_dir=tmp / "backups"))

        app = Harness()
        session = app.run_test(size=size)
        pilot = await session.__aenter__()
        self.addAsyncCleanup(lambda: session.__aexit__(None, None, None))
        await pilot.pause()
        view = app.query_one(BashrcView)
        self.assertTrue(await wait_until(lambda: view.last_op == "reload", pilot, timeout=10))
        view._harness_pilot = pilot  # for the flows that press keys
        view._harness_app = app
        return view

    async def test_apply_without_a_launcher_refuses_and_changes_nothing(self) -> None:
        view = await self._mount((80, 24))
        raw = view._path.read_bytes()
        await view._harness_pilot.press("f7")
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", view._harness_pilot, timeout=10),
                        view._note)
        self.assertIn("launcher", view._note.lower())
        self.assertEqual(view._path.read_bytes(), raw)

    async def test_the_ladder_folds_before_it_clips(self) -> None:
        view = await self._mount((80, 24))  # full house: both columns and the hint strip
        self.assertTrue(view.query_one("#right").display)
        self.assertTrue(view.query_one("#preview").display)
        narrow = await self._mount((54, 20))  # < 56 columns: the source pane goes, buttons stay
        self.assertFalse(narrow.query_one("#right").display)
        for button in list(narrow.query("#actions Button")) + list(narrow.query("#ops Button")):
            self.assertGreater(button.region.width, 0, f"{button.id} clipped away")
        floor = await self._mount((46, 13))  # the documented floor rung
        self.assertFalse(floor.query_one("#preview").display)  # short fold
        self.assertTrue(floor.query_one("#presets").display)
        self.assertTrue(floor.query_one("#status").display)
        for button in list(floor.query("#actions Button")) + list(floor.query("#ops Button")):
            self.assertGreater(button.region.width, 0, f"{button.id} clipped at the floor")
        # and every capability still answers at the floor (keys are keys at any size):
        raw = floor._path.read_bytes()
        await floor._harness_pilot.press("ctrl+l")
        self.assertTrue(await wait_until(
            lambda: floor.last_op == "reload", floor._harness_pilot, timeout=10))
        await floor._harness_pilot.press("ctrl+d")
        self.assertTrue(await wait_until(
            lambda: floor.last_op in ("refused",), floor._harness_pilot, timeout=10))
        self.assertEqual(floor._path.read_bytes(), raw)

    async def test_action_buttons_keep_a_readable_label_at_every_size(self) -> None:
        """BM1a pin: the 1-line box must paint its label, not a blank coloured bar.

        Measured on the BM1 tree (development-notes 2026-12-14): Textual's own Button CSS
        brings a tall border top AND bottom and `min-width: 16`; BM1's compact override set
        `height: 1` without clearing them, so `content_region.height` was **0 at every size
        — maximized included** — and the painted button was the two border lines only
        (`▔▔▔…`/`▁▁▁…` over the variant colour). The 16-cell floor also pushed the third
        action button outside the 28-cell left pane (x=35, width=16 in a 28-wide row).
        This test is the defect switch: it fails on that tree and passes on the fixed one.
        """
        for size in ((64, 18), (40, 12), (100, 30)):  # default, floor, comfortable
            with self.subTest(size=size):
                view = await self._mount(size)
                buttons = list(view.query("#actions Button")) + list(view.query("#ops Button"))
                self.assertEqual(len(buttons), 5, "both action rows mount at every size")
                for button in buttons:
                    label = str(button.label.plain)
                    self.assertTrue(label, f"{button.id} has an empty label key")
                    box = button.render_lines(Region(0, 0, button.region.width, button.region.height))
                    painted = "".join(seg.text for strip in box for seg in strip)
                    self.assertIn(label, painted,
                                  f"{button.id}: label {label!r} never painted at {size} "
                                  f"(painted strip: {painted!r})")
                    row = button.parent
                    self.assertLessEqual(
                        button.region.x + button.region.width,
                        row.region.x + row.region.width,
                        f"{button.id} clips outside its row at {size}",
                    )
                    self.assertEqual(button.region.height, 1,
                                     f"{button.id} left the one-line budget at {size}")

    async def test_the_button_labels_are_the_bound_short_keys(self) -> None:
        """Labels stay `_()` literals (i18n guard) and never drift to icon-only or blank."""
        view = await self._mount((64, 18))
        labels = {button.id: str(button.label.plain)
                  for button in list(view.query("#actions Button")) + list(view.query("#ops Button"))}
        self.assertEqual(
            labels,
            {"apply": _("Apply"), "remove": _("Remove"), "reload": _("Reload"),
             "restore": _("Restore"), "details": _("Details")},
            "the five doors keep their short bound labels at the default size",
        )
        # Every keyed action's button twin exists and names its BINDINGS row (hint/Help parity):
        keyed = {_("Apply preset"): "apply", _("Remove block"): "remove",
                 _("Reload"): "reload", _("Restore backup"): "restore"}
        described = {binding.description: binding for binding in BashrcView.BINDINGS}
        self.assertEqual(set(keyed), set(described), "binding descriptions unchanged")
        self.assertTrue(all(labels.values()), "no blank label anywhere")

    async def test_a_hand_written_managed_block_is_warned_not_undone(self) -> None:
        wrong_kind = ("# BEGIN NHSD MANAGED (nhsd:bashrc:prompt)\n"
                      "echo MINE\n"
                      "# END NHSD MANAGED (nhsd:bashrc:prompt)\n")
        view = await self._mount((80, 24), wrong_kind)
        raw = view._path.read_bytes()
        self.assertIn(bashrc.HAND_AUTHORED, {f.kind for f in view.parsed.findings})
        await view._harness_pilot.press("f7")
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", view._harness_pilot, timeout=10))
        await view._harness_pilot.press("ctrl+d")
        self.assertTrue(await wait_until(lambda: "not written by nhsd" in view._note, view._harness_pilot, timeout=10))
        self.assertEqual(view._path.read_bytes(), raw)  # warned, never undone


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
