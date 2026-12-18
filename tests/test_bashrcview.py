"""BM1/BM2 view tests: pipelines, refusal doors, the fold ladder, the new edit doors.

The desktop-facing flows run against a **real** `LauncherService` and the **real** `bash -n`
(spawned only through the launcher, the desktop's one process parent — §5): this chunk's
whole gate is that the syntax check is a live one-shot child over a temp copy, and a unit
test cannot prove a spawn. Everything else stays hermetic: the whole run lives in a
throwaway `$HOME` + XDG sandbox (the `isolated_env` pattern of `tests/test_settings_app.py`),
so the machine's actual `~/.bashrc` is never in reach (BM1 non-goal 5), and the fixture files
are throwaway bytes — parsed by bash only via `-n`, never sourced.

BM2 (2026-12-14) retargets four surfaces (each NAMED in the chunk report, none weakened):
the capability key set (four keys stay, four arrive, all priority and classic-wire-safe);
the button grid and its PAINT pins (the BM1a technique — render the whole box, require the
label — now at the 80×20 floor and the sub-floor rungs); the source pane (Static → read-only
TextArea, same "the file is what it paints" assertion); and the edited-block refusal (now a
door that asks every time). New pins: Overwrite per-action semantics, the foreign-block
blacklist even through Overwrite, the uncomment warning line, whole-line selection expansion,
the insert last-wins warning, the builder's never-writes promise, the widen message below
the floor (opens anyway), live status repaint on Reload AND on focus return, and the mouse-
state line stated from terminfo.

Bare-mount classes (no desktop) prove the degrade path (`_syntax_pass` refuses without a
launcher), the derived hint strip, and the fold ladder at the (80, 20) floor plus the
sub-floor rungs (70×14, 46×13, 40×12) — the same resilience shape `PaneResilienceTest`
pins for the Control Panel.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
import unittest
from contextlib import suppress
from pathlib import Path
from unittest import mock

from textual.app import App
from textual.geometry import Region
from textual.widgets import Static, TextArea

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps.bashrc.editflow import OverwriteScreen
from nhsd.apps.bashrc.view import (
    MIN_CONTENT,
    REFUSAL_ABSENT,
    REFUSAL_CHANGED,
    REFUSAL_EDITED,
    REFUSAL_FOREIGN,
    REFUSAL_INSIDE_MANAGED,
    REFUSAL_NOT_UTF8,
    BashrcView,
    ScrollReviewScreen,
    layout_budget,
    mouse_note,
)
from nhsd.services import bashrc
from nhsd.util.i18n import _
from nhsd.widgets.dialog import ChoiceScreen, ConfirmScreen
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

#: The bytes `wm/window.py:Window.title_marker` paints for an ACTIVE window (`○` is an inactive
#: one). Wire-visible proof that the WM handed this window the keyboard — the pty legs wait on it.
ACTIVE_WINDOW = "●".encode()


def plain_block() -> str:
    return "\n".join(bashrc.render_block(bashrc.PROMPT_BLOCK, bashrc.PRESETS[0])) + "\n"


def shown(widget) -> str:
    """The painted text of a Static (the `tests/test_help.py::_text` reader, module-level)."""
    content = widget.content
    return str(getattr(content, "plain", None) or content)


def row_visible(widget) -> bool:
    """True only if the widget AND every container above it (to the view) are displayed.

    The fold ladder hides PANELS (`display: none` on the builder/backups containers), which
    leaves the child button's own `.display` flag True — a region probe must ask the whole
    chain or it reads folded-away controls as clipped ones.
    """
    node = widget
    while node is not None and not isinstance(node, BashrcView):
        if not node.display:
            return False
        node = node.parent
    return True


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
        """The SSH hard rule: no alt-chords, no bare digits — f-family and ctrl only (§7).

        BM1's four keys STAY (owner ruling F) and BM2 adds four; every one is a classic wire
        byte: `f7`/`f12` are CSI-tilde (`ESC[18~`/`ESC[24~`, the same family already pty-proven
        for this app), and ctrl+letter is a control byte. f12 is app-local — the editor binds
        the same key in its own focus subtree, and Textual only consults bindings above the
        focused widget, so two windows can never hear each other.

        BM3 retarget (named, strength kept): the set grows to NINE with `ctrl+s`, the Save door
        (owner ruling BM3-c — C2 R1 freed it at desktop level, and no widget mounted here binds
        it). Both extra clauses still bite: ctrl+s is a single control byte (0x13, proven on a
        real pty in `BashrcSaveKeysPtyTest`, not just in this table), and it is `priority` like
        every other door, so the source `TextArea` can never eat it.
        """
        self.assertEqual(
            {binding.key for binding in BashrcView.BINDINGS},
            {"f7", "ctrl+d", "ctrl+l", "ctrl+y", "f12", "ctrl+g", "ctrl+f", "ctrl+o", "ctrl+s"},
            "BashRC keys are exactly the measured-free classic-wire set (view module docstring)",
        )
        for binding in BashrcView.BINDINGS:
            self.assertNotIn("alt+", binding.key, "alt does not survive the SSH wire (§7)")
            self.assertFalse(binding.key.isdigit(), "no bare-digit door outside a dialog")
            # BM2: a TextArea now lives in this window and binds f7/ctrl+d/ctrl+y itself;
            # the view's doors must be priority bindings or focus in the pane eats them.
            self.assertTrue(binding.priority, f"{binding.key} must out-rank the source TextArea")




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
        """Retargeted (BM2 ruling D): the refusal is now a DOOR. The edited block still refuses
        by default — the first thing the user meets is the Overwrite question, and DECLINING it
        lands exactly where BM1's refusal sentence landed: bytes intact, note named."""
        tampered = SEED + plain_block().replace("PS1='\\w \\$ '", "PS1='\\w \\$ '  # mine now")
        self.file.write_text(tampered, encoding="utf-8")
        raw_before = self.file.read_bytes()
        view = await self._open()
        self.assertEqual(bashrc.plan_status(view.text), "edited")
        await self.pilot.press("f7")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, OverwriteScreen),
                                         self.pilot, timeout=10),
                        "the edited-block door did not open")
        self.assertNotIsInstance(self.app.screen, ScrollReviewScreen)  # refused BEFORE any diff
        await self.pilot.press("n")
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=10))
        self.assertEqual(view._note, REFUSAL_EDITED)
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

    # -- BM2: the Overwrite door (ruling D) --------------------------------------------------------

    async def _edited_block_file(self) -> bytes:
        tampered = SEED + plain_block().replace("PS1='\\w \\$ '", "PS1='oops by hand")
        self.file.write_text(tampered, encoding="utf-8")
        return tampered.encode("utf-8")

    async def test_overwrite_is_per_action_never_remembered(self) -> None:
        """Two refusals of the same kind ask the same question TWICE (ruling D's core): no
        answer is stored anywhere — `o` unlocks one pipeline, the next flow starts clean."""
        raw = await self._edited_block_file()
        view = await self._open()
        await self.pilot.press("f7")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, OverwriteScreen),
                                         self.pilot, timeout=10))
        await self.pilot.press("n")
        await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=10)
        await self.pilot.press("f7")  # asked AGAIN — a remembered answer would skip this
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, OverwriteScreen),
                                         self.pilot, timeout=10))
        self.assertEqual(view._overwrite_count, 2, "the door asked twice, as a door must")
        # `o` still runs the FULL pipeline: the review modal follows, and declining IT writes
        # nothing — the overwrite answer only unlocks planning, never the write itself.
        await self.pilot.press("o")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                                         self.pilot, timeout=10))
        self.assertEqual(self.file.read_bytes(), raw)  # untouched between the two modals
        await self.pilot.press("n")
        self.assertTrue(await wait_until(lambda: view.last_op == "cancel", self.pilot, timeout=10))
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertEqual(bashrc.list_backups(bashrc.backups_dir()), ())  # cancel: no copies

    async def test_overwrite_lands_and_rejects_nothing_foreign(self) -> None:
        """Choose `o`, confirm the diff: the edited block is REPLACED through the full gate —
        backup made, bash -n run once, the user's other lines byte-verbatim — and the file is
        honest again (`intact`)."""
        raw = await self._edited_block_file()
        view = await self._open()
        await self.pilot.press("f7")
        await wait_until(lambda: isinstance(self.app.screen, OverwriteScreen), self.pilot, timeout=10)
        await self.pilot.press("o")
        await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen), self.pilot, timeout=10)
        await self.pilot.press("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "replace", self.pilot, timeout=15),
                        view._note)
        text = self.file.read_text(encoding="utf-8")
        self.assertIn(bashrc.PRESETS[0].template, text)   # the chosen preset is in
        self.assertIn('PS1="\\u@\\h:\\w\\$ "', text)      # Debian's line survives
        self.assertNotIn("oops by hand", text)            # the hand-broken line is gone (was asked)
        self.assertEqual(bashrc.plan_status(text), "intact")
        self.assertEqual(view.checks, 1, "exactly one bash -n for one overwrite")
        self.assertEqual([Path(b.path).read_text(encoding="utf-8").encode("utf-8")
                          for b in bashrc.list_backups(bashrc.backups_dir())], [raw])

    async def test_overwrite_never_reaches_a_foreign_block(self) -> None:
        """The owner's hardest line: foreign blocks stay excluded EVEN VIA Overwrite. The door
        force-replans the MANAGED block; the OWUI-shaped region survives byte-for-byte, and a
        user-line edit inside it is still refused with its own named sentence."""
        owui = "# BEGIN NHSD-OWUI-ENV\nexport OWUI=1\n# END NHSD-OWUI-ENV\n"
        self.file.write_text(owui + SEED + plain_block().replace(
            "PS1='\\w \\$ '", "PS1='oops by hand"), encoding="utf-8")
        view = await self._open()
        await self.pilot.press("f7")
        await wait_until(lambda: isinstance(self.app.screen, OverwriteScreen), self.pilot, timeout=10)
        await self.pilot.press("o")
        await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen), self.pilot, timeout=10)
        await self.pilot.press("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "replace", self.pilot, timeout=15))
        self.assertIn(owui, self.file.read_text(encoding="utf-8"))  # the blacklist held
        # and touching it from the user-line door is refused by name, overwrite or not:
        area = view.query_one("#source", TextArea)
        area.selection = ((1, 0), (1, 4))
        await self.pilot.pause()
        await self.pilot.press("ctrl+g")
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=10))
        self.assertIn("foreign", view._note)

    # -- BM2: comment / uncomment (ruling C) --------------------------------------------------------

    async def test_comment_round_trip_and_the_activates_warning(self) -> None:
        """Comment lands with backup + diff confirm; the label flips dynamically; UNCOMMENT —
        the dangerous direction — carries its explicit warning line INSIDE the confirm modal,
        and the diff-confirm is present in both directions (never skipped)."""
        self.file.write_text("# head\necho one\necho two\n", encoding="utf-8")
        view = await self._open()
        area = view.query_one("#source", TextArea)
        area.selection = ((1, 2), (2, 6))  # mid-words of lines 1 and 2: WHOLE lines it touches
        await self.pilot.pause()
        self.assertEqual(str(view.query_one("#comment").label.plain), "Comment")
        await self.pilot.press("ctrl+g")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                                         self.pilot, timeout=10))
        texts = " ".join(str(s.content.plain) for s in self.app.screen.query(Static))
        self.assertNotIn("ACTIVATES", texts)  # the warning belongs to the other direction only
        await self.pilot.press("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "comment", self.pilot, timeout=15),
                        view._note)
        self.assertEqual(self.file.read_text(encoding="utf-8"),
                         "# head\n#echo one\n#echo two\n")
        self.assertEqual(len(bashrc.list_backups(bashrc.backups_dir())), 1)  # backed up first
        area = view.query_one("#source", TextArea)
        area.selection = ((1, 0), (2, 3))
        await self.pilot.pause()
        self.assertEqual(str(view.query_one("#comment").label.plain), "Uncomment",
                         "the label reads the selection, dynamically")
        await self.pilot.press("ctrl+g")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                                         self.pilot, timeout=10))
        texts = " ".join(str(s.content.plain) for s in self.app.screen.query(Static))
        self.assertIn("ACTIVATES", texts, "uncomment must WARN in the modal it confirms through")
        await self.pilot.press("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "uncomment", self.pilot, timeout=15))
        self.assertEqual(self.file.read_text(encoding="utf-8"), "# head\necho one\necho two\n")

    async def test_uncomment_still_passes_the_bash_gate(self) -> None:
        """The pipeline promise covers the user-line doors: uncommenting a line that makes the
        FILE unparseable (an unterminated quote the comment was hiding) is refused by bash -n
        verbatim, and the bytes stand — the gate is not apply-only."""
        self.file.write_text('# echo "unclosed\n', encoding="utf-8")
        view = await self._open()
        raw = self.file.read_bytes()
        area = view.query_one("#source", TextArea)
        area.selection = ((0, 0), (0, 3))
        await self.pilot.pause()
        await self.pilot.press("ctrl+g")
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=10),
                        f"the gate did not refuse the broken candidate: {view.last_op!r} {view._note!r}")
        self.assertIn("bash -n", view._note)
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertEqual(bashrc.list_backups(bashrc.backups_dir()), ())  # refused before backup

    async def test_comment_inside_the_managed_block_refuses_by_name(self) -> None:
        """Scope guard: the block interior answers through ITS doors (presets), not the
        user-line one; the refusal names itself and changes nothing."""
        self.file.write_text(SEED + plain_block(), encoding="utf-8")
        view = await self._open()
        lines = (SEED + plain_block()).split("\n")
        inner = next(i for i, line in enumerate(lines) if line.startswith("PS1='"))
        raw = self.file.read_bytes()
        area = view.query_one("#source", TextArea)
        area.selection = ((inner, 0), (inner, 2))
        await self.pilot.pause()
        await self.pilot.press("ctrl+g")
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=10))
        self.assertIn("its own doors", view._note)
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertEqual(REFUSAL_INSIDE_MANAGED, view._note)

    # -- BM2: insert before/after (ruling C, last-wins warning) --------------------------------------

    async def test_insert_before_lands_and_warns_about_last_wins(self) -> None:
        """The block lands at the CHOSEN position (moving an existing one — never two BEGINs);
        a PS1 assignment below the anchor warns inside the modal before the write is possible."""
        self.file.write_text(SEED, encoding="utf-8")
        view = await self._open()
        area = view.query_one("#source", TextArea)
        area.selection = ((1, 0), (1, 4))  # the Debian PS1 line itself
        await self.pilot.pause()
        await self.pilot.press("ctrl+o")   # AFTER it: ours is last, no warning expected
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                                         self.pilot, timeout=10))
        texts = " ".join(str(s.content.plain) for s in self.app.screen.query(Static))
        self.assertNotIn("OVERRIDES", texts)
        await self.pilot.press("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "insert", self.pilot, timeout=15),
                        view._note)
        text = self.file.read_text(encoding="utf-8")
        self.assertEqual(text.count("# BEGIN NHSD MANAGED"), 1)
        self.assertGreater(text.index("# BEGIN NHSD MANAGED"), text.index('PS1="\\u@\\h'))
        # Now insert ABOVE everything: the Debian line is below -> bash last-wins must warn.
        area = view.query_one("#source", TextArea)
        area.selection = ((0, 0), (0, 2))
        await self.pilot.pause()
        await self.pilot.press("ctrl+f")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                                         self.pilot, timeout=10))
        texts = " ".join(str(s.content.plain) for s in self.app.screen.query(Static))
        self.assertIn("OVERRIDES", texts, "the last-wins warning must be in the confirm modal")
        await self.pilot.press("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "insert", self.pilot, timeout=15))
        text = self.file.read_text(encoding="utf-8")
        self.assertEqual(text.count("# BEGIN NHSD MANAGED"), 1, "moved, never duplicated")
        self.assertTrue(text.startswith("# BEGIN NHSD MANAGED") or
                        text.splitlines()[0].startswith("# user"),
                        "the block now sits at the chosen anchor")
        self.assertEqual(bashrc.plan_status(text), "intact")

    # -- BM2: the builder never writes (ruling B) -----------------------------------------------------

    async def test_the_builder_previews_and_never_writes(self) -> None:
        """Segment toggles + colour dropdowns + Update: the Output row answers in REALTIME and
        the file bytes never move — not once — until the Apply pipeline confirms. The preview
        also stays pure data: BM1's `$(touch)` guarantee extends to builder output (the
        generator is a closed grammar; the probe re-aims at the whole panel)."""
        view = await self._open()
        raw = self.file.read_bytes()
        marker = Path(tempfile.gettempdir()) / "nhsd-bm2-builder-should-not-exist"
        self.assertFalse(marker.exists())
        # toggle a segment off, colour off, back on — no file touch, no preview commit yet
        seg = view.query_one("#seg-userhost")
        seg.value = False
        await self.pilot.pause()
        colour = view.query_one("#seg-colour")
        colour.value = False
        await self.pilot.pause()
        self.assertFalse(view.query_one("#colors").display, "colour OFF hides the dropdowns entirely")
        colour.value = True
        await self.pilot.pause()
        self.assertTrue(view.query_one("#colors").display)
        self.assertEqual(self.file.read_bytes(), raw)
        # Update commits the builder state to the IN-MEMORY override + realtime Output:
        path_sel = view.query_one("#color-path")
        path_sel.value = "bright blue"
        await self.pilot.pause()
        await self.pilot.click("#update")
        self.assertTrue(await wait_until(lambda: view.last_op == "built", self.pilot, timeout=10))
        self.assertEqual(self.file.read_bytes(), raw, "the builder wrote to the file — never")
        self.assertIn("plain", view.overrides, "Update edits the CURRENTLY SELECTED preset")
        out = str(view.query_one("#output").content.plain)
        self.assertIn("~/projects", out)
        self.assertNotIn("\\w", out.split("Output")[1].split("PS1=")[0])  # rendered, not echoed
        # Apply carries the BUILT template into the real block through the full pipeline:
        await self.pilot.press("f7")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                                         self.pilot, timeout=10))
        await self.pilot.press("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=15),
                        view._note)
        text = self.file.read_text(encoding="utf-8")
        self.assertIn(view.overrides["plain"].template, text)  # the BUILT template is what landed
        self.assertIn("# NHS Desktop BashRC Manager - prompt preset: plain (built:", text,
                      "the block line tells a human this body was built, not stock")
        self.assertNotIn("$(", text)  # substitution never entered anything we generated
        self.assertFalse(marker.exists(), "the builder's preview never executed anything")

    # -- BM2: live status and honest state (ruling E) -------------------------------------------------

    async def test_status_repaints_on_focus_return_without_relaunch(self) -> None:
        """The owner's hand-verify finding, killed: editing the file OUTSIDE the app must
        become visible when the window regains focus — no relaunch, no polling loop, no
        undiscoverable safety state. (ctrl+l already answered it; focus is the second seam.)"""
        view = await self._open()
        self.assertIn("block: absent", shown(view.query_one("#status")))
        await self.pilot.press("f7")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=15))
        self.assertIn("block: present", shown(view.query_one("#status")))
        # A shell (the test, honestly) hand-edits the block interior while another window has
        # the focus:
        await self.app.screen.context.open_app("about")
        await self.pilot.pause()
        text = self.file.read_text(encoding="utf-8")
        self.file.write_text(text.replace("PS1='\\w \\$ '", "PS1='oops by hand"), encoding="utf-8")
        app_screen_record = self.app.screen.window_manager.record_for_app("bashrc")
        self.app.screen.window_manager.focus(app_screen_record)  # the window comes back
        self.assertTrue(await wait_until(
            lambda: "EDITED BY USER" in shown(view.query_one("#status")), self.pilot, timeout=10),
            "the safety state stayed hidden after refocus — the BM1 defect")

    async def test_keys_answer_while_the_source_view_has_focus(self) -> None:
        """The BM2 binding hazard, pinned live: the source TextArea's OWN f7/ctrl+d/ctrl+y
        cannot eat the app's doors while it holds focus (priority beats the descendant)."""
        view = await self._open()
        area = view.query_one("#source", TextArea)
        area.focus()
        await self.pilot.pause()
        self.assertIs(self.app.focused, area)
        await self.pilot.press("ctrl+l")
        self.assertTrue(await wait_until(lambda: view.last_op == "reload", self.pilot, timeout=10))
        await self.pilot.press("f7")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                                         self.pilot, timeout=10),
                        "f7 died in the TextArea instead of reaching the apply pipeline")
        await self.pilot.press("n")

    async def test_enter_never_fires_the_insert_door_in_app_or_modal(self) -> None:
        """The reverse direction of owner ruling BM2-3, at the event-name layer: `enter` must
        NOT fire the insert-before binding, and inside the review modal `enter` must still
        CONFIRM (the modal's own priority row) without the view's door intruding.

        Why this layer matters: 8.2.8 decodes 0x0D as `enter` and 0x0A as `ctrl+j`/"newline"
        (`keys.py`), so a key NAME named "enter" can never route to a `ctrl+f`/former-ctrl+j
        binding — but the insert door used to sit on `ctrl+j` and the alias family is the
        reason it moved; this pin locks the separation at both focus depths, while the PTY leg
        (`BashrcKeysPtyTest`) locks the same promise on real wire bytes.
        """
        view = await self._open()
        area = view.query_one("#source", TextArea)
        area.focus()
        await self.pilot.pause()
        raw = self.file.read_bytes()
        # (1) plain enter with the view's tree focused: no flow may start.
        await self.pilot.press("enter")
        await self.pilot.pause()
        await self.pilot.pause()
        self.assertNotIsInstance(self.app.screen, ScrollReviewScreen)
        self.assertNotIsInstance(self.app.screen, OverwriteScreen)
        self.assertEqual(view.last_op, "reload", "enter started a flow")
        self.assertEqual(self.file.read_bytes(), raw)
        # (2) enter inside the review modal: confirms (the dialog's own binding), and the
        # confirm it runs is APPLY — not a second insert door fired alongside.
        await self.pilot.press("f7")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                                         self.pilot, timeout=10))
        await self.pilot.press("enter")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=15),
                        view._note)
        self.assertEqual(view.checks, 1, "enter-confirm ran the gate more than once")
        self.assertNotIsInstance(self.app.screen, ScrollReviewScreen)

    async def test_mouse_state_is_stated_from_terminfo(self) -> None:
        """Ruling E honesty: the note line states the LOCAL mouse truth. TERM=xterm claims
        kmous (probe asserts the claim too); a terminal with no mouse entry must READ
        'mouse support is off' without anyone guessing, and both wordings survive refresh."""
        self.assertIn(mouse_note("xterm"), ("yes", "legacy"))  # this box's real xterm claims it
        self.assertEqual(mouse_note("dumb"), "none")
        view = await self._open()
        note_line = shown(view.query_one("#status"))
        self.assertTrue("mouse" in note_line.lower() and "accelerators" in note_line,
                        f"no honest mouse line in the status: {note_line!r}")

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
        """Retargeted (BM2): the pane is now a read-only TextArea (ruling B: a plain widget,
        never the editor app's adapter), and the preview moved to the full-width Output row
        (the long-username overflow fix). Same assertions, new doors."""
        view = await self._open()
        await self.pilot.pause()
        area = view.query_one("#source", TextArea)
        self.assertTrue(area.read_only, "the source view must not be an editor")
        self.assertEqual(area.document.line_count, len(SEED.split("\n")),
                         "pane rows index the same lines the service plans on")
        source = area.text
        self.assertIn("Debian default", source)          # the pane paints the real file
        self.assertIn('PS1="\\u@\\h:\\w\\$ "', source)  # every line, verbatim, quoting intact
        self.assertNotIn("PS1='", source)                # no candidate text leaks into the pane
        preview = shown(view.query_one("#output"))
        self.assertIn("~/projects $", preview)           # plain preset, sample-substituted, not raw
        self.assertNotIn("\\w $", preview)               # escapes were RENDERED, not echoed
        self.assertIn("block: absent", shown(view.query_one("#status")))

    async def test_the_source_view_survives_typing_attempts(self) -> None:
        """Read-only means read-only: keys that would edit (TextArea's ctrl+d delete, typing)
        cannot change the pane's text — and the file behind it is never in reach anyway."""
        view = await self._open()
        area = view.query_one("#source", TextArea)
        before = area.text
        area.focus()
        await self.pilot.pause()
        await self.pilot.press("a", "b", "enter", "delete", "ctrl+d")
        await self.pilot.pause()
        self.assertEqual(area.text, before, "the read-only pane took an edit")
        # ctrl+d is the view's PRIORITY remove door — it opened a flow, not deleted a char:
        self.assertIn(view.last_op, ("refused", "remove"), "the pane swallowed the door key")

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
        """Derivation proof: unbind and the strip follows with no edit to the view (BM2 set,
        BM3 retarget: the surviving set grows by the one new door, `ctrl+s`)."""
        kept = [binding for binding in BashrcView.BINDINGS if binding.key != "ctrl+y"]
        self.assertLess(len(kept), len(BashrcView.BINDINGS))
        with mock.patch.object(BashrcView, "BINDINGS", kept):
            rows = BashrcView.hints()
        keys = {key for key, _what in rows}
        self.assertNotIn("ctrl+y", keys)
        self.assertEqual({"f7", "ctrl+d", "ctrl+l", "f12", "ctrl+g", "ctrl+f", "ctrl+o", "ctrl+s"}, keys,
                         "the surviving rows ride along")
        self.assertIn("Apply", " ".join(what for _key, what in rows))

    async def test_the_menu_bar_items_are_existing_doors(self) -> None:
        """§1's menu rule (the editor's, adopted whole): every row names an action this view
        already has, its chord comes from the live BINDINGS, and every chordless row has a
        button twin — no affordance is mouse-only (ruling A's keyboard-everywhere clause).

        BM3 retarget (named, strength KEPT — the promise is proven harder, not softer): the File
        menu grew two rows. `save_presets` arrives CHORDED (ctrl+s, so it takes the existing
        chord clause unchanged); `restore_presets` has no chord and no button, because BM3 rules
        only one key and §2's floor has no spare button row. The guard's actual promise — no
        affordance is mouse-only — is therefore pinned at its source instead of by proxy:
        `SHEET_ONLY` is asserted by EQUALITY (a second such row needs a named decision here), and
        `test_the_menu_sheet_reaches_the_save_and_restore_doors_by_keyboard` drives f12 → down →
        enter through the real widget and lands on BOTH confirm doors. A row that cannot be walked
        to by keyboard now fails a test that did not exist before.
        """
        view = await self._open()
        keys = {b.key for b in BashrcView.BINDINGS}
        twins = {"apply_preset": "apply", "remove_block": "remove", "reload_file": "reload",
                 "restore_backup": "restore", "toggle_comment": "comment",
                 "insert_before": "before", "insert_after": "after", "show_details": "details"}
        sheet_only = {"restore_presets"}  # BM3: keyboard route is the sheet itself, proven by name
        tables = view._menu_tables()
        self.assertEqual([title for title, _items in tables], ["File", "Edit", "View"])
        chordless = set()
        for _title, items in tables:
            for action, _label, chord, target in items:
                self.assertEqual(target, "view")
                self.assertTrue(hasattr(view, f"action_{action}"),
                                f"menu row {action!r} has no action on the view")
                if chord:
                    self.assertIn(chord, keys, f"menu advertises {chord!r} the bindings never claim")
                else:
                    chordless.add(action)
                    self.assertIn(action, set(twins) | sheet_only,
                                  f"chordless row {action!r} has neither a button twin nor a name")
        self.assertEqual(chordless, {"show_details"} | sheet_only,
                         "the chordless-row list is exactly the named two, no more")
        for action, button_id in twins.items():
            self.assertTrue(view.query_one(f"#{button_id}"), f"twin button #{button_id} absent")

    async def test_the_menu_sheet_reaches_the_save_and_restore_doors_by_keyboard(self) -> None:
        """BM3's half of the menu guard: the two config doors are WALKABLE, not clickable-only.

        f12 opens the bar, `down` moves the sheet cursor, `enter` runs the row through the same
        one executor a chord uses (`_run_menu_item` → `shell.actions.run`). The File rows in table
        order are Apply/Remove/Reload/Restore/Save presets.../Restore built-ins..., so four downs
        from the top lands on Save presets and a fifth on Restore built-ins; each must raise the
        config confirm, and declining it must write nothing to the config file AND nothing to
        `.bashrc` (ruling BM3-a: the doors are separate, the file is not touched by a save).
        """
        view = await self._open()
        config_file = self.app.screen.context.config_service.path
        before = config_file.read_bytes() if config_file.exists() else b""
        raw = self.file.read_bytes()
        # Dirty the working set first (an Update commit): the Save door confirms a CHANGE, and a
        # clean window answers "Nothing to save" without a dialog — which is its own pin below.
        view.query_one("#seg-dollar").value = False
        await self.pilot.pause()
        await self.pilot.click("#update")
        self.assertTrue(await wait_until(lambda: view.last_op == "built", self.pilot, timeout=10),
                        view._note)
        for presses, needle in ((4, "changed preset override"), (5, "Discard your edited presets")):
            await self.pilot.press("f12")
            self.assertTrue(await wait_until(lambda: view._menubar.is_open, self.pilot, timeout=5))
            for _ in range(presses):
                await self.pilot.press("down")
            await self.pilot.press("enter")
            self.assertTrue(
                await wait_until(lambda: isinstance(self.app.screen, ConfirmScreen),
                                 self.pilot, timeout=10),
                f"the sheet row after {presses} downs opened no confirm",
            )
            painted = " ".join(shown(widget) for widget in self.app.screen.query(Static))
            self.assertIn(needle, painted, f"the {presses}-down row did not open its own question")
            await self.pilot.press("n")
            self.assertTrue(await wait_until(lambda: view.last_save == "cancel", self.pilot, timeout=10),
                            view._note)
            self.assertEqual(self.file.read_bytes(), raw, "a declined config door touched .bashrc")
            self.assertEqual((config_file.read_bytes() if config_file.exists() else b""), before,
                             "a declined config door touched config.json")
        self.assertFalse(view._menubar.is_open, "close first, act second (the editor's order)")

    async def test_the_menu_bar_opens_by_key_and_runs_its_first_item(self) -> None:
        """f12 (plain wire byte ESC[24~, the editor's measured door) opens the strip; enter on
        the highlighted row routes through the SAME action the chord runs — one executor."""
        view = await self._open()
        await self.pilot.press("f12")
        self.assertTrue(await wait_until(lambda: view._menubar.is_open, self.pilot, timeout=5))
        self.assertIs(self.app.focused, view._menubar, "the bar owns the keyboard while open")
        await self.pilot.press("enter")  # first File row: Apply
        self.assertTrue(
            await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                             self.pilot, timeout=10),
            "the menu row did not reach the apply pipeline",
        )
        await self.pilot.press("n")
        self.assertTrue(await wait_until(lambda: view.last_op == "cancel", self.pilot, timeout=10))
        self.assertFalse(view._menubar.is_open, "close first, act second (the editor's order)")

    async def test_menu_chips_answer_the_mouse(self) -> None:
        """Mouse-clickable menubar (ruling A): a press on the Edit chip opens its sheet."""
        view = await self._open()
        edit_chip = view._menubar.chips[1]
        edit_chip.press()  # the scripted press — the widget's own documented surface
        self.assertTrue(await wait_until(lambda: view._menubar.open_index == 1, self.pilot, timeout=5))
        await self.pilot.press("escape")
        self.assertTrue(await wait_until(lambda: not view._menubar.is_open, self.pilot, timeout=5))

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
        """Retargeted (BM2) to the redesigned tree: the (78,17) content floor, then the
        sub-floor rungs. Every rung OPENS (ruling A: never a refusal) and every rung keeps
        the whole button grid visible; what folds (builder, hints, source, backups) is
        announced by the widen banner at the sub-floor rungs, never silently clipped."""
        full = await self._mount((80, 24))  # ≥ floor: no widen, presets + builder + source all in
        self.assertTrue(full.query_one("#presets").display)
        self.assertTrue(full.query_one("#builder").display)
        self.assertTrue(full.query_one("#source", TextArea).display)
        self.assertFalse(shown(full.query_one("#widen")))
        floor = await self._mount(MIN_CONTENT)  # (78, 17) exactly: full layout, compact folds
        self.assertFalse(floor.has_class("tiny"))
        self.assertTrue(floor.has_class("compact"))  # backups fold (Restore's chooser answers)
        self.assertFalse(floor.query_one("#backups").display)
        self.assertTrue(floor.query_one("#builder").display)  # the builder lives AT the floor
        self.assertTrue(floor.query_one("#presets").display)
        tiny = await self._mount((70, 14))  # below the floor: opens anyway, banner states the folds
        self.assertTrue(tiny.has_class("tiny"))
        self.assertTrue(tiny.query_one("#widen").display)
        self.assertIn("widen the window", shown(tiny.query_one("#widen")))
        self.assertIn("70×14", shown(tiny.query_one("#widen")))  # the honest actual numbers
        self.assertFalse(tiny.query_one("#builder").display)
        self.assertFalse(tiny.query_one("#hints").display)
        self.assertTrue(tiny.query_one("#presets").display)
        for button in tiny.query("Button"):
            if not row_visible(button):
                continue  # folded-away panels are announced by the banner, not clipped mid-row
            self.assertGreater(button.region.width, 0, f"{button.id} clipped at {tiny.size}")
        self.assertTrue(any(not row_visible(b) for b in tiny.query("Button")),
                        "the builder's Update should be folded at this rung, not hidden by luck")
        narrow = await self._mount((40, 12))  # deep rung: source folds too, keys still answer
        self.assertTrue(narrow.has_class("tiny") and narrow.has_class("narrow"))
        self.assertFalse(narrow.query_one("#source", TextArea).display)
        for rung, pilot_key in ((floor, floor._harness_pilot), (tiny, tiny._harness_pilot),
                                (narrow, narrow._harness_pilot)):
            raw = rung._path.read_bytes()
            await pilot_key.press("ctrl+l")
            self.assertTrue(await wait_until(
                lambda: rung.last_op == "reload", pilot_key, timeout=10),
                f"reload died at rung {rung.size}")
            await pilot_key.press("ctrl+d")
            self.assertTrue(await wait_until(
                lambda: rung.last_op in ("refused", "cancel"), pilot_key, timeout=10),
                f"remove door silent at rung {rung.size}")
            await pilot_key.press("ctrl+g")
            # narrow folds the source (refused by name); floor/tiny have the line under the
            # cursor already commented (an honest noop). Both are answers, not silence.
            self.assertTrue(await wait_until(
                lambda: rung.last_op in ("refused", "noop"), pilot_key, timeout=10),
                f"comment door silent at rung {rung.size}")
            self.assertEqual(rung._path.read_bytes(), raw, f"bytes moved at rung {rung.size}")
        # and the narrow rung says WHY, naming the fold rather than the empty selection:
        self.assertIn("folded away", narrow._note)
        self.assertIn("Nothing was changed", narrow._note)

    async def test_action_buttons_keep_a_readable_label_at_every_size(self) -> None:
        """BM1a pin, carried to the BM2 grid (the lesson the brief names: PAINT, not region).

        The old defect was size-without-labels — Textual's Button ships a tall border pair and
        `min-width: 16`, and a 1-row box over those paints glyph bars, no text. Every button in
        the redesigned tree (the eight doors plus the builder's Update) must paint its WHOLE
        label at the DEFAULT size, at the 80×20 FLOOR, and maximized — same render-the-box
        technique, same `height == 1` budget, same inside-the-row bound.
        """
        for size in ((90, 25), MIN_CONTENT, (100, 30)):  # default, floor, comfortable
            with self.subTest(size=size):
                view = await self._mount(size)
                # One extra settle: the Comment button's label is DYNAMIC (ruling C) and at
                # these sizes it flips to "Uncomment" over SEED's commented line 0 — the
                # auto-width re-layout must land before a paint probe, or we would measure a
                # box still sized for the old word (measured: ' Uncomme ' at width 9).
                await view._harness_pilot.pause()
                await view._harness_pilot.pause()
                buttons = list(view.query("Button"))
                self.assertEqual(len(buttons), 9, "the full button grid mounts at every size")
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
        """Labels stay `_()` literals (i18n guard) and never drift to icon-only or blank.

        Mounted over a file whose first line is NOT a comment: the Comment button's label is
        dynamic by design (ruling C), and the cursor lands on line 0 at mount — with SEED's
        commented line 0 it would honestly read "Uncomment" (the round-trip desktop test
        pins that flip). Here the static nine must read as bound.
        """
        view = await self._mount((90, 25), text="run me\n")
        labels = {button.id: str(button.label.plain) for button in view.query("Button")}
        self.assertEqual(
            labels,
            {"apply": _("Apply"), "remove": _("Remove"), "reload": _("Reload"),
             "restore": _("Restore"), "details": _("Details"), "comment": _("Comment"),
             "before": _("Before"), "after": _("After"), "update": _("Update")},
            "the nine doors keep their short bound labels at the default size",
        )
        # Every keyed action's button twin exists and names its BINDINGS row (hint/Help parity):
        keyed = {_("Apply"): "apply", _("Remove"): "remove",
                 _("Reload"): "reload", _("Restore"): "restore",
                 _("Comment"): "comment", _("Insert block before"): "before",
                 _("Insert block after"): "after"}
        described = {binding.description: binding for binding in BashrcView.BINDINGS}
        # BM3 retarget (named, strength kept): the exemption set grows from one name to two.
        # `f12`/Menu bar has never had a button (the bar row IS its control); `Save presets` is the
        # keyed door whose control is the File menu ROW plus its button-less chord, and that route is
        # pinned by `test_the_menu_sheet_reaches_the_save_and_restore_doors_by_keyboard` and by the
        # nine-key set pin above. The nine-button equality itself is UNCHANGED — no label moved, no
        # twin was dropped; only the list of bindings that are not buttons grew, by one named entry.
        no_button = {_("Menu bar"), _("Save presets")}
        self.assertEqual(set(keyed), set(described) - no_button,
                         "binding descriptions unchanged (f12 and ctrl+s are the strip's own doors)")
        self.assertTrue(all(labels.values()), "no blank label anywhere")

    async def test_the_builder_labels_paint_at_the_floor(self) -> None:
        """BM1a's lesson applied to the NEW pieces: the builder's word widgets (segment
        checkboxes, the colour switch label, the name line) must paint at the 78×17 floor —
        a control whose caption clipped there would be an undiscoverable door."""
        view = await self._mount(MIN_CONTENT)
        boxes = {
            "#seg-userhost": "user@host", "#seg-path": "path", "#seg-dollar": "$",
            "#colour-label": "Enable coloured prompt",
        }
        for selector, text in boxes.items():
            widget = view.query_one(selector)
            box = widget.render_lines(Region(0, 0, widget.region.width, widget.region.height))
            painted = "".join(seg.text for strip in box for seg in strip)
            self.assertIn(text, painted, f"{selector}: {text!r} not painted at the floor")
        name = view.query_one("#builder-name")
        self.assertIn("Builder:", shown(name))

    async def test_the_menu_bar_chips_paint_at_the_floor(self) -> None:
        """The menu row is 1 row of chips; the whole-or-absent rule (editor precedent) says
        File/Edit/View paint WHOLE at the floor (titles need 21 cells of 78) — never cut."""
        view = await self._mount(MIN_CONTENT)
        bar = view._menubar
        self.assertFalse(bar.collapsed)
        for chip, title in zip(bar.chips, ("File", "Edit", "View")):
            box = chip.render_lines(Region(0, 0, chip.region.width, chip.region.height))
            painted = "".join(seg.text for strip in box for seg in strip)
            self.assertIn(title, painted, f"{title} chip does not paint at the floor")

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


class SentenceAndBudgetTest(unittest.TestCase):
    """Module-level pins: every BM2 token has its sentence, every rung has its arithmetic."""

    def test_every_service_refusal_token_has_a_sentence(self) -> None:
        """The new refusal paths answer with named, 'nothing was changed' sentences — the BM1
        discipline extended to BM2's four new tokens (no bare enum reaches the user)."""
        from nhsd.apps.bashrc.view import _REFUSALS
        for token in (bashrc.REASON_BAD_RANGE, bashrc.REASON_INSIDE_MANAGED,
                      bashrc.REASON_FOREIGN_BLOCK, bashrc.REASON_UNSAFE_TEMPLATE):
            self.assertIn(token, _REFUSALS, f"{token} has no user sentence")
            sentence = _REFUSALS[token].lower()
            self.assertTrue("nothing was changed" in sentence or "file is unchanged" in sentence,
                            f"{token}'s sentence does not state the file stands: {_REFUSALS[token]}")
        # every BM1 token survived the split into editflow.py:
        for token in (bashrc.REASON_UNKNOWN_PRESET, bashrc.REASON_CHANGED, bashrc.REASON_EDITED,
                      bashrc.REASON_HAND_AUTHORED, bashrc.REASON_BLOCKED_FILE,
                      bashrc.REASON_NOT_UTF8, bashrc.REASON_BINARY, bashrc.REASON_TOO_LARGE,
                      bashrc.REASON_UNREADABLE, bashrc.REASON_BACKUP_FAILED,
                      bashrc.REASON_WRITE_FAILED, bashrc.REASON_ABSENT):
            self.assertIn(token, _REFUSALS)

    def test_layout_budget_closes_at_every_rung(self) -> None:
        """The row budget is arithmetic, not prose: the regions sum to the height, the floor
        leaves the columns exactly the four button rows, and the default leaves the whole
        controls column (4 buttons + label + 6 backups). If a CSS row changes without the
        budget, this test is the drift gate the brief demands."""
        floor = layout_budget(*MIN_CONTENT)                      # 78×17
        self.assertEqual(floor["menubar"] + floor["status"] + floor["lower"]
                         + floor["output"] + floor["hints"] + floor["main"], 17)
        self.assertEqual(floor["main"], 4, "the floor shows exactly the four button rows")
        self.assertEqual(floor["output"], 1, "the floor folds the template echo line")
        default = layout_budget(90, 25)                          # the (92, 28) window's content
        self.assertEqual(default["main"], 11, "buttons + backups label + six-row list")
        self.assertEqual(default["output"], 2)
        self.assertNotIn("widen", default)
        tiny = layout_budget(70, 14)
        self.assertEqual(tiny["widen"], 2, "below the floor the banner takes the freed rows")
        self.assertEqual(tiny["hints"], 0)
        self.assertGreaterEqual(tiny["main"], 3, "the controls column keeps its scroll space")
        self.assertEqual(tiny["menubar"], 1, "the menu bar row is always whole (editor rule)")

    def test_min_content_matches_the_window_floor(self) -> None:
        """MIN_CONTENT is the (80, 20) window minus the WM's CHROME_COLS/CHROME_ROWS — the two
        numbers may not drift apart silently (the SPEC pins 80×20 in test_registry)."""
        from nhsd.wm.geometry import CHROME_COLS, CHROME_ROWS
        from nhsd.apps.bashrc.view import MIN_WINDOW
        self.assertEqual(MIN_WINDOW, (80, 20), "ruling A's floor, stated as the window size")
        self.assertEqual(MIN_CONTENT, (MIN_WINDOW[0] - CHROME_COLS, MIN_WINDOW[1] - CHROME_ROWS))


def pty_wait_until(pty, needles, timeout: float) -> bool:
    """The pty form of `tests.helpers.wait_until`: poll the WIRE until every fact painted.

    `needles` are byte-needles searched in the escape-stripped stream (the same diff-aware read
    `_PtyNhsd.wait_for_text` uses), and the leg proceeds the moment the whole conjunction is
    true — a condition, never a fixed settle. This exists because a real pty boot has no
    observable clock: the window composes, the WM hands the keyboard over through `call_later`
    (`wm/manager.py:_keyboard_focus`), and the mount reload paints its first honest frame from
    disk at three different instants. Sleeping a number for all three is what made the leg
    load-sensitive; waiting for the frames themselves is not.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pty.pump(0.05)
        text = re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", bytes(pty.out))
        if all(needle in text for needle in needles):
            return True
    return False


class BashrcKeysPtyTest(unittest.TestCase):
    """The BM2 keys over a REAL pty at TERM=xterm (the `MenuBarPtyTest` standard of proof):
    raw `ESC[18~` (f7), `ESC[24~` (f12), `0x07` (ctrl+g) and `0x06` (ctrl+f) drive the shipped
    desktop — the doors answer on the wire, not just in `run_test` — and a raw CR (plain
    Enter) provably does NOT fire the insert door (the reverse direction of owner ruling
    BM2-3, the alias class that moved that door off ctrl+j/0x0A). The whole run lives in a
    sandboxed `$HOME`; the file under test is the sandbox's own, never the machine's (BM1
    non-goal 5).
    """

    def test_f7_f12_ctrl_g_and_ctrl_f_arrive_on_the_classic_wire(self) -> None:
        from tests.test_ai_region import _PtyNhsd

        root = Path(tempfile.mkdtemp(prefix="nhsd-pty-bashrc-"))
        self.addCleanup(shutil.rmtree, root, True)
        (root / ".bashrc").write_text("# pty seed\nrun=1\n", encoding="utf-8")
        pty = _PtyNhsd(root, cols=100, rows=30)
        try:
            pty.pump(6.0)
            pty.write(b"\x10")                       # ctrl+p — the palette (the C2 door)
            self.assertTrue(pty.wait_for_text(b"Search", 8.0), "the palette never opened")
            pty.out.clear()
            pty.write(b"bashrc")                     # the app row exists on the wire
            pty.pump(0.8)
            pty.write(b"\r")
            self.assertTrue(pty.wait_for_text(b"block: absent", 10.0),
                            "the BashRC window never painted its status")
            # BM3 harness fix (2026-12-18, the isolation race the report's §9 finding 3 records):
            # the line above proves NOTHING about readiness. `block: absent` is painted at COMPOSE
            # from `text=None` (`view.py:compose` → `_status_text`, which answers
            # `plan_status(None)` = absent before a single byte is read), and the mount reload is
            # still in flight — so the raw f7 below used to land while `_busy` was True, where
            # `_start` refuses it with "Busy — one operation at a time." Measured on this box: 2 of
            # 6 isolated legs died exactly that way, and the pre-BM3 control tree failed 4 of 7 —
            # pre-existing and load-sensitive. Wait instead for the facts the leg actually depends
            # on: the WM's ACTIVE marker (`Window.title_marker`, set by `wm.focus`), and the first
            # paint made FROM DISK — the seed line in the source pane, which only the reload's own
            # `_paint()` can put on the wire, and which runs after `_busy` drops and after the
            # queued `_keyboard_focus` handed the window the keyboard. A condition, not a settle.
            self.assertTrue(
                pty_wait_until(pty, (ACTIVE_WINDOW, b"# pty seed"), 20.0),
                "the BashRC window never finished booting: no active marker, or no first paint "
                "off disk (the mount reload never completed)",
            )
            pty.out.clear()
            pty.write(b"\x1b[18~")                   # ESC[18~ — f7 on the classic wire
            self.assertTrue(pty.wait_for_text(b"y/enter apply", 8.0),
                            "raw f7 never reached the apply pipeline")
            pty.write(b"\x1b")                       # esc — decline, nothing writes
            pty.pump(1.5)
            pty.out.clear()
            pty.write(b"\x1b[24~")                   # ESC[24~ — f12: the app-local menu bar
            pty.pump(0.6)
            pty.write(b"\x1b[C")                     # right arrow: walk File -> Edit (the bar owns
            pty.pump(0.6)                            # the keyboard ONLY while open — the pin)
            # the Edit sheet's row is a sheet-only string (the buttons spell "Comment"/"Remove"
            # too, and a cell already painted may not re-travel the wire — diff repaint)
            self.assertTrue(pty.wait_for_text(b"Comment /", 6.0),
                            "raw f12+right never painted the Edit sheet")
            pty.write(b"\x1b")
            pty.pump(1.0)
            pty.out.clear()
            pty.write(b"\x07")                       # BEL-byte ctrl+g — the comment door
            # the cursor rests on the seed's plain line: Comment opens the SAME review modal
            # (fresh after out.clear()), proving the chord reached THIS view's action and was
            # not eaten by the source TextArea's own key table.
            self.assertTrue(pty.wait_for_text(b"y/enter apply", 8.0),
                            "raw ctrl+g never reached the comment door")
            pty.write(b"\x1b")                       # decline — the modal must not have written
            pty.pump(1.0)
            self.assertEqual((root / ".bashrc").read_text(encoding="utf-8"), "# pty seed\nrun=1\n")
            pty.out.clear()
            # ctrl+l reload, proven by an EXTERNAL change the pane cannot show without it:
            (root / ".bashrc").write_text("# after-reload-marker\n", encoding="utf-8")
            pty.write(b"\x0c")                       # ctrl+l — BM1's key still lands
            self.assertTrue(pty.wait_for_text(b"after-reload-marker", 8.0),
                            "raw ctrl+l never re-read the file")
            pty.out.clear()
            pty.write(b"\x06")                       # ctrl+f (ACK) — insert-before, BM2's move
            self.assertTrue(pty.wait_for_text(b"y/enter apply", 8.0),
                            "raw ctrl+f never reached the insert-before door")
            pty.write(b"\x1b")                       # esc — decline the insert review
            pty.pump(1.5)
            pty.out.clear()
            # THE REVERSE DIRECTION ON THE WIRE (owner ruling BM2-3): a real CR — plain Enter —
            # must NOT fire the insert door. This is the alias class that moved the door off
            # ctrl+j (0x0A, the line-feed byte some clients send for Enter): enter decodes to
            # `enter`, never to `ctrl+f`.
            pty.write(b"\r")
            self.assertFalse(pty.wait_for_text(b"y/enter apply", 2.5),
                             "a wire Enter fired the insert door")
            self.assertEqual((root / ".bashrc").read_text(encoding="utf-8"),
                             "# after-reload-marker\n")
        finally:
            rc = pty.close()
        self.assertEqual(rc, 0, "the pty session exited unhealthy")


class PresetPersistenceTest(unittest.IsolatedAsyncioTestCase):
    """BM3: the config half of the window — read at mount, written only through the Save door.

    Same sandbox discipline as `DesktopBashrcTest` (throwaway `$HOME`/XDG, the real `~/.bashrc`
    never in reach). The live map is seeded on `context.config.bashrc.overrides` — the object the
    window reads at mount, which is exactly what the launch path and the presets applier both hand
    in — and the WRITE side is checked against the sandbox's own `config.json`, so the door is
    proven to persist, not merely to mutate memory. Every test here also pins the promise the
    rulings hinge on: saving presets never touches `.bashrc` and never runs `bash -n`.
    """

    size = (100, 30)
    seed = SEED
    GOOD = ("userhost=1;path=1;dollar=1;colour=1;userhost_color=green;path_color=blue;"
            "dollar_color=default")

    async def asyncSetUp(self) -> None:
        if shutil.which(bashrc.BASH) is None:  # pragma: no cover - a box with no bash
            self.skipTest("no bash on this box: the syntax gate cannot run")
        self._tmp = tempfile.mkdtemp(prefix="nhsd-bm3-app-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        root = Path(self._tmp)
        self.home = root / "home"
        self.home.mkdir()
        self.file = self.home / ".bashrc"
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

    async def _open(self, overrides: dict | None = None) -> BashrcView:
        if overrides is not None:
            self.app.screen.context.config.bashrc.overrides = dict(overrides)
        await self.app.screen.context.open_app("bashrc")
        await self.pilot.pause()
        record = self.app.screen.window_manager.record_for_app("bashrc")
        view = record.content
        self.assertIsInstance(view, BashrcView)
        self.assertTrue(await wait_until(lambda: view.last_op == "reload", self.pilot, timeout=10))
        return view

    def _config_file(self) -> Path:
        return self.app.screen.context.config_service.path

    def _written(self) -> dict:
        import json
        return json.loads(self._config_file().read_text(encoding="utf-8"))

    async def _answer(self, key: str = "y") -> None:
        self.assertTrue(
            await wait_until(lambda: isinstance(self.app.screen, ConfirmScreen), self.pilot,
                             timeout=10),
            f"the confirm door never opened ({self.app.screen.__class__.__name__})",
        )
        await self.pilot.press(key)
        await self.pilot.pause()

    async def _dirty(self, view: BashrcView) -> None:
        """One honest builder edit: toggle a segment and commit with Update (no file write)."""
        view.query_one("#seg-dollar").value = False
        await self.pilot.pause()
        await self.pilot.click("#update")
        self.assertTrue(await wait_until(lambda: view.last_op == "built", self.pilot, timeout=10),
                        view._note)

    # -- reading at mount -------------------------------------------------------------------------

    async def test_mount_applies_saved_overrides(self) -> None:
        view = await self._open({"slim": self.GOOD})
        state = bashrc.override_state_from_str(self.GOOD)
        built = bashrc.builder_template(**state)
        self.assertIn("slim", view.overrides, "a saved override did not arrive at mount")
        self.assertEqual(view.overrides["slim"].template, built)
        self.assertEqual(view.overrides["slim"].label,
                         bashrc.builder_label(userhost=True, path=True, dollar=True, colour=True))
        self.assertEqual(view.saved_map, {"slim": self.GOOD})
        self.assertEqual(view.pending_map, {"slim": self.GOOD})
        self.assertEqual(view.unsaved_count(), 0, "what was just read is not an unsaved edit")
        # and it is the override that APPLY uses, not the table:
        view.query_one("#presets").highlighted = 4  # slim
        await self.pilot.pause()
        self.assertEqual(view._effective_preset().template, built)
        self.assertIsNotNone(view._authored_copy(view._effective_preset()),
                             "a saved preset must reach the planner as an explicit object")

    async def test_mount_drops_invalid_entries_and_names_them(self) -> None:
        """The second door: a map that reached the live object without passing `validate`."""
        view = await self._open({"slim": self.GOOD, "plain": "userhost=1", "ghost": self.GOOD})
        self.assertEqual(sorted(view.overrides), ["slim"], "the bad entries survived")
        self.assertEqual(sorted(view.saved_map), ["slim"])
        self.assertIn("plain", view._note)
        self.assertIn("ghost", view._note)
        self.assertIn("skipped", view._note)
        self.assertEqual(view.notes, [view._note], "the refusal never reached the report route")

    async def test_no_live_reload_of_config_edits_after_mount(self) -> None:
        """Ruling BM3-d, pinned: the map is read ONCE. An external edit lands on the next open."""
        view = await self._open({"slim": self.GOOD})
        config = self.app.screen.context.config
        config.bashrc.overrides["plain"] = self.GOOD
        await self.pilot.pause()
        self.assertNotIn("plain", view.overrides, "the window reloaded a config edit live")
        self.assertEqual(view.unsaved_count(), 0, "an outside edit invented an unsaved state")
        # and the NEXT window does see it — the ruling's other half, through the real close door:
        self.assertTrue(self.app.screen.window_manager.close(
            self.app.screen.window_manager.record_for_app("bashrc")))
        await self.pilot.pause()
        second = await self._open()
        self.assertIsNot(second, view)
        self.assertIn("plain", second.overrides, "the next open did not read the saved map")
        self.assertEqual(second.unsaved_count(), 0)

    # -- the Save door ------------------------------------------------------------------------------

    async def test_save_door_confirms_then_writes_config_only(self) -> None:
        view = await self._open()
        raw = self.file.read_bytes()
        self.assertFalse(self._config_file().exists(), "the harness wrote a config before any save")
        await self._dirty(view)
        self.assertEqual(view.unsaved_count(), 1)
        await self.pilot.press("ctrl+s")
        await self._answer("y")
        self.assertTrue(await wait_until(lambda: view.last_save == "saved", self.pilot, timeout=15),
                        f"the save never completed: {view.last_save!r} {view._note!r}")
        self.assertEqual(view.last_op, "saved")
        written = self._written()
        self.assertEqual(list(written), ["bashrc"], f"only the override may land: {written}")
        self.assertEqual(written["bashrc"]["overrides"], view.pending_map)
        self.assertEqual(view.saved_map, view.pending_map)
        self.assertEqual(view.unsaved_count(), 0)
        # the promise, twice over: the file did not move, and no gate ran
        self.assertEqual(self.file.read_bytes(), raw, "saving presets touched ~/.bashrc")
        self.assertEqual(view.checks, 0, "saving presets ran bash -n")
        self.assertFalse(bashrc.list_backups(bashrc.backups_dir()), "a save made a backup")

    async def test_declining_the_save_door_writes_nothing(self) -> None:
        view = await self._open()
        await self._dirty(view)
        await self.pilot.press("ctrl+s")
        await self._answer("n")
        self.assertTrue(await wait_until(lambda: view.last_save == "cancel", self.pilot, timeout=10))
        self.assertFalse(self._config_file().exists(), "a declined save wrote config.json")
        self.assertEqual(self.file.read_bytes(), SEED.encode("utf-8"), "a declined save wrote the file")
        self.assertEqual(view.unsaved_count(), 1, "the edit must still read as unsaved")
        self.assertIn("1 unsaved", shown(view.query_one("#status")))

    async def test_save_with_nothing_changed_says_so_and_writes_nothing(self) -> None:
        view = await self._open({"slim": self.GOOD})
        await self.pilot.press("ctrl+s")
        await self.pilot.pause()
        self.assertNotIsInstance(self.app.screen, ConfirmScreen, "an empty save asked a question")
        self.assertIn("Nothing to save", view._note)
        self.assertEqual(view.last_save, "noop")
        self.assertFalse(self._config_file().exists())

    async def test_restore_builtins_clears_and_saves_the_empty_map(self) -> None:
        view = await self._open({"slim": self.GOOD})
        await self._dirty(view)
        await self.pilot.press("ctrl+s")
        await self._answer("y")
        self.assertTrue(await wait_until(lambda: view.last_save == "saved", self.pilot, timeout=15))
        self.assertIn("slim", self._written()["bashrc"]["overrides"])
        view.action_restore_presets()
        await self._answer("y")
        self.assertTrue(await wait_until(lambda: view.last_save == "saved", self.pilot, timeout=15),
                        view._note)
        self.assertEqual(view.overrides, {}, "the built-ins were not restored in memory")
        self.assertEqual(view.pending_map, {})
        self.assertEqual(view.saved_map, {})
        # `overrides_of` omits a section that equals its default: the key leaves the FILE entirely.
        self.assertNotIn("bashrc", self._written(), f"an empty map was written as litter: {self._written()}")
        self.assertEqual(self.file.read_bytes(), SEED.encode("utf-8"))

    async def test_declining_restore_builtins_keeps_the_working_set(self) -> None:
        view = await self._open({"slim": self.GOOD})
        await self._dirty(view)
        view.action_restore_presets()
        await self._answer("n")
        self.assertTrue(await wait_until(lambda: view.last_save == "cancel", self.pilot, timeout=10))
        self.assertIn("slim", view.overrides, "a declined restore cleared the working set")
        self.assertIn("plain", view.overrides)

    async def test_a_bare_mount_without_a_config_service_refuses_by_name(self) -> None:
        """No desktop, no service: the door says so and writes nothing (the `_load_refusal` shape)."""
        tmp = Path(tempfile.mkdtemp(prefix="nhsd-bm3-bare-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "home").mkdir()
        file = tmp / "home" / ".bashrc"
        file.write_text(SEED, encoding="utf-8")
        patches = mock.patch.dict(os.environ, isolated_env(tmp), clear=False)
        patches.start()
        self.addCleanup(patches.stop)

        class Harness(App[None]):
            ENABLE_COMMAND_PALETTE = False

            async def on_mount(self) -> None:
                await self.screen.mount(BashrcView(None, path=file, backups_dir=tmp / "b"))

        app = Harness()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            view = app.query_one(BashrcView)
            self.assertTrue(await wait_until(lambda: view.last_op == "reload", pilot, timeout=10))
            await pilot.click("#update")
            self.assertTrue(await wait_until(lambda: view.last_op == "built", pilot, timeout=10))
            await pilot.press("ctrl+s")
            self.assertTrue(
                await wait_until(lambda: isinstance(app.screen, ConfirmScreen), pilot, timeout=10),
                "the bare mount opened no confirm",
            )
            await pilot.press("y")
            self.assertTrue(await wait_until(lambda: view.last_save == "refused", pilot, timeout=10),
                            view._note)
            self.assertIn("config service", view._note)
            self.assertEqual(file.read_bytes(), SEED.encode("utf-8"))
            self.assertFalse(list((tmp / "config").rglob("config.json")), "a bare mount wrote config")

    # -- the status row (ruling BM3-a's honesty half) ------------------------------------------------

    async def test_unsaved_count_status_literals(self) -> None:
        view = await self._open()
        status = shown(view.query_one("#status"))
        self.assertNotIn("unsaved", status, "a clean window claimed unsaved edits")
        self.assertNotIn("saved", status)
        await self._dirty(view)                       # dollar off, Update
        await self.pilot.pause()
        self.assertIn(" · 1 unsaved", shown(view.query_one("#status")))
        await self.pilot.press("ctrl+s")
        await self._answer("y")
        self.assertTrue(await wait_until(lambda: view.last_save == "saved", self.pilot, timeout=15))
        after = shown(view.query_one("#status"))
        self.assertIn(" · 1 saved", after, after)
        self.assertNotIn("unsaved", after)
        # An edit that rebuilds EXACTLY the saved state is not an unsaved edit: the count compares
        # encoded states, not "did the user press Update". The saved state has dollar OFF; turning it
        # back ON dirties the slot again, and committing the OFF state a second time clears it.
        view.query_one("#seg-dollar").value = True
        await self.pilot.pause()
        await self.pilot.click("#update")
        self.assertTrue(await wait_until(lambda: view.last_op == "built", self.pilot, timeout=10))
        self.assertEqual(view.unsaved_count(), 1, "a change back away from the file did not count")
        self.assertIn(" · 1 unsaved", shown(view.query_one("#status")))
        view.query_one("#seg-dollar").value = False
        await self.pilot.pause()
        await self.pilot.click("#update")
        self.assertTrue(await wait_until(lambda: view.pending_map == view.saved_map, self.pilot,
                                         timeout=10), "the rebuilt state did not match the file")
        self.assertEqual(view.unsaved_count(), 0)
        self.assertNotIn("unsaved", shown(view.query_one("#status")))
        self.assertIn(" · 1 saved", shown(view.query_one("#status")))

    async def test_saved_state_survives_a_note_repaint(self) -> None:
        """The tag rides the BANNER line, not the note line: an operation note must not hide it
        (the same honesty rule as BM2's persistent `mouse off` tag)."""
        view = await self._open()
        await self._dirty(view)
        await self.pilot.press("ctrl+l")
        self.assertTrue(await wait_until(lambda: view.last_op == "reload", self.pilot, timeout=10))
        line = shown(view.query_one("#status")).splitlines()[0]
        self.assertIn(" · 1 unsaved", line, f"the tag left the banner line: {line!r}")


class BashrcSaveKeysPtyTest(unittest.TestCase):
    """BM3 ruling (c): `ctrl+s` arrives as a KEY on the classic wire — proven, not assumed.

    Three independent layers, because the interesting risk is not the name but the byte: 0x13 is
    XOFF, and a tty with IXON enabled eats it as flow control before any program sees it.

    1. `test_the_classic_decoder_names_ctrl_s_for_the_raw_byte` — Textual's own tables: the classic
       (non-kitty) decoder maps the single byte 0x13 to `ctrl+s`, and no widget this window mounts
       binds that name, so nothing can eat it before the view.
    2. `test_the_driver_clears_ixon_and_that_is_what_delivers_the_byte` — a REAL pty, measured twice:
       with IXON on the line discipline CONSUMES 0x13 (the reader gets the following byte only), with
       IXON cleared it ARRIVES. `LinuxDriver._patch_iflag` clears it (its own comment: "Don't capture
       Ctrl-S and Ctrl-Q"), which is why the chord is safe here and would not be in a canonical tty.
    3. `test_raw_ctrl_s_reaches_the_save_door_on_a_real_pty` — the shipped desktop at TERM=xterm,
       canonical launch (`python -m nhsd`), raw 0x13 written to the master: the Save door's own
       sentence paints, so the byte travelled wire → driver → decoder → binding → action. The pane
       keeps painting afterwards (no XOFF freeze) and nothing was written anywhere.

    The negative (0x13 inserts nothing into the source TextArea) is pinned at the `run_test` layer in
    `test_ctrl_s_inserts_nothing_into_the_source_pane`, where the document text can be read exactly.
    """

    def test_the_classic_decoder_names_ctrl_s_for_the_raw_byte(self) -> None:
        from textual._ansi_sequences import ANSI_SEQUENCES_KEYS
        from textual.keys import Keys

        self.assertEqual(ANSI_SEQUENCES_KEYS.get("\x13"), (Keys.ControlS,))
        self.assertEqual(Keys.ControlS.value, "ctrl+s")
        self.assertIn("ctrl+s", {b.key for b in BashrcView.BINDINGS})
        # No mounted widget owns the name: the inventory BM2 measured for its keys, re-run for this one.
        from textual.containers import VerticalScroll
        from textual.screen import Screen
        from textual.widgets import Button, Checkbox, Input, OptionList, Select, Static, Switch, TextArea
        owners = []
        for cls in (TextArea, Input, Select, OptionList, Button, Checkbox, Switch, Static,
                    VerticalScroll, Screen):
            owners += [cls.__name__ for b in getattr(cls, "BINDINGS", [])
                       if getattr(b, "key", "") == "ctrl+s"]
        from nhsd.widgets.menubar import MenuBar, MenuRow, MenuSheet
        for cls in (MenuBar, MenuSheet, MenuRow):
            owners += [cls.__name__ for b in cls.BINDINGS if getattr(b, "key", "") == "ctrl+s"]
        self.assertEqual(owners, [], "a mounted widget eats ctrl+s")

    def test_the_driver_clears_ixon_and_that_is_what_delivers_the_byte(self) -> None:
        import fcntl
        import termios
        import time
        from textual.drivers.linux_driver import LinuxDriver

        # (a) the driver's own patch, on the framework's own class:
        cleared = LinuxDriver._patch_iflag(termios.IXON | termios.IXOFF | termios.ICRNL
                                           | termios.INLCR | termios.IGNCR)
        self.assertEqual(cleared, 0, "Textual no longer clears XON/XOFF — the chord would be eaten")
        # the mask, not just the happy path: from EVERY input flag the driver drops these five and
        # keeps the rest (IXANY is what a shell may leave on, and must survive untouched).
        all_flags = (termios.IXON | termios.IXOFF | termios.ICRNL | termios.INLCR
                     | termios.IGNCR | termios.IXANY)
        patched = LinuxDriver._patch_iflag(all_flags)
        self.assertEqual(patched, termios.IXANY, f"_patch_iflag changed shape: {patched:#o}")

        # (b) the same fact, MEASURED on a real pty: IXON on swallows the byte, IXON off delivers it.
        def read_after_ctrl_s(clear_ixon: bool) -> bytes:
            master, slave = os.openpty()
            try:
                attrs = termios.tcgetattr(slave)
                attrs[3] = attrs[3] & ~(termios.ECHO | termios.ICANON | termios.IEXTEN | termios.ISIG)
                if clear_ixon:
                    attrs[0] = attrs[0] & ~(termios.IXON | termios.IXOFF)
                else:
                    attrs[0] = attrs[0] | termios.IXON
                termios.tcsetattr(slave, termios.TCSANOW, attrs)
                fcntl.fcntl(slave, fcntl.F_SETFL, fcntl.fcntl(slave, fcntl.F_GETFL) | os.O_NONBLOCK)
                os.write(master, b"\x13X")
                deadline = time.monotonic() + 2.0
                got = b""
                while time.monotonic() < deadline:
                    try:
                        chunk = os.read(slave, 64)
                    except BlockingIOError:
                        time.sleep(0.02)
                        continue
                    except OSError:
                        break
                    if not chunk:
                        break
                    got += chunk
                    if b"X" in got:
                        break
                return got
            finally:
                os.close(master)
                os.close(slave)

        with_ixon = read_after_ctrl_s(clear_ixon=False)
        without = read_after_ctrl_s(clear_ixon=True)
        self.assertNotIn(b"\x13", with_ixon, "IXON was expected to eat ^S and did not")
        self.assertIn(b"X", with_ixon)
        self.assertIn(b"\x13", without, "clearing IXON must deliver the raw byte")
        self.assertIn(b"X", without)

    def test_ctrl_s_inserts_nothing_into_the_source_pane(self) -> None:
        """The reverse direction: the chord is a DOOR, never a character.

        The source pane holds focus the way the WM hands the window over (`initial_focus`), so this
        is the exact state a user is in when they press it; the document must come back byte-equal
        and the view's action must be the thing that answered.
        """
        import asyncio

        async def drive() -> None:
            tmp = Path(tempfile.mkdtemp(prefix="nhsd-bm3-negative-"))
            self.addCleanup(shutil.rmtree, tmp, True)
            (tmp / "home").mkdir()
            file = tmp / "home" / ".bashrc"
            file.write_text("# keep me\n", encoding="utf-8")
            patches = mock.patch.dict(os.environ, isolated_env(tmp), clear=False)
            patches.start()
            self.addCleanup(patches.stop)
            app = NhsdApp()
            async with app.run_test(size=(100, 30)) as pilot:
                await pilot.pause()
                await app.screen.context.open_app("bashrc")
                await pilot.pause()
                view = app.screen.window_manager.record_for_app("bashrc").content
                self.assertTrue(await wait_until(lambda: view.last_op == "reload", pilot, timeout=10))
                area = view.query_one("#source", TextArea)
                area.focus()
                await pilot.pause()
                before = area.document.text
                self.assertIs(app.focused, area)
                await pilot.press("ctrl+s")
                await pilot.pause()
                self.assertEqual(area.document.text, before, "ctrl+s inserted into the source pane")
                self.assertEqual(file.read_text(encoding="utf-8"), "# keep me\n")
                self.assertIn("Nothing to save", view._note)
                await pilot.press("ctrl+s")  # again: still one door, no accumulation
                await pilot.pause()
                self.assertEqual(area.document.text, before)

        asyncio.run(drive())

    def test_raw_ctrl_s_reaches_the_save_door_on_a_real_pty(self) -> None:
        from tests.test_ai_region import _PtyNhsd

        root = Path(tempfile.mkdtemp(prefix="nhsd-pty-bm3-"))
        self.addCleanup(shutil.rmtree, root, True)
        (root / ".bashrc").write_text("# pty seed\nrun=1\n", encoding="utf-8")
        config_dir = root / "config" / "nhsd"
        config_dir.mkdir(parents=True)
        config_file = config_dir / "config.json"
        config_file.write_text('{"_note": "bm3 pty"}\n', encoding="utf-8")
        pty = _PtyNhsd(root, cols=100, rows=30)
        try:
            pty.pump(6.0)
            pty.write(b"\x10")                       # ctrl+p — the palette
            self.assertTrue(pty.wait_for_text(b"Search", 8.0), "the palette never opened")
            pty.out.clear()
            pty.write(b"bashrc")
            pty.pump(0.8)
            pty.write(b"\r")
            self.assertTrue(pty.wait_for_text(b"block: absent", 10.0),
                            "the BashRC window never painted its status")
            # BM3 ruling (2026-12-18, follow-up): the SAME readiness gate `BashrcKeysPtyTest` now
            # carries, applied to BM3's own wire proof. This leg had the identical boot window, and
            # an identical known race inside it makes any future failure ambiguous between harness
            # and feature. Measured exposure here differs from the f7 leg and is stated honestly:
            # `action_save_presets` writes its note and calls `_paint()` directly, and while
            # `_busy` that paint answers "working…" — so `Nothing to save` reaches the wire when the
            # reload's own `finally` repaints, i.e. this first chord largely SELF-HEALS. The leg
            # that hard-fails is the follow-on `ctrl+l`: `action_reload_file` refuses outright while
            # the view is busy ("Busy — one operation at a time.") and then the externally-written
            # marker is never re-read, which would read as "the session stopped painting after
            # ctrl+s (flow control ate it)" — a false XOFF accusation against the driver. Same
            # discipline as the other leg: the status gate stays, no assertion removed, relaxed or
            # reordered.
            self.assertTrue(
                pty_wait_until(pty, (ACTIVE_WINDOW, b"# pty seed"), 20.0),
                "the BashRC window never finished booting: no active marker, or no first paint "
                "off disk (the mount reload never completed)",
            )
            pty.out.clear()
            # THE CHORD, AS A RAW BYTE: 0x13 with nothing between it and the driver.
            pty.write(b"\x13")
            self.assertTrue(pty.wait_for_text(b"Nothing to save", 8.0),
                            "raw ctrl+s never reached the save door")
            pty.out.clear()
            # and the wire did NOT freeze: the pane keeps repainting after the byte (an XOFF that
            # had been honoured would have stopped the driver's output). ctrl+l re-reads a file
            # changed outside the app, which only paints if output is still flowing.
            (root / ".bashrc").write_text("# after-save-marker\n", encoding="utf-8")
            pty.write(b"\x0c")                       # ctrl+l
            self.assertTrue(pty.wait_for_text(b"after-save-marker", 8.0),
                            "the session stopped painting after ctrl+s (flow control ate it)")
            self.assertEqual(config_file.read_text(encoding="utf-8"), '{"_note": "bm3 pty"}\n',
                             "ctrl+s wrote config.json without a confirm")
            self.assertEqual((root / ".bashrc").read_text(encoding="utf-8"),
                             "# after-save-marker\n")
        finally:
            rc = pty.close()
        self.assertEqual(rc, 0, "the pty session exited unhealthy")


class PaneDesyncTest(unittest.IsolatedAsyncioTestCase):
    """The last honest corner of selection semantics: if the pane and the file ever STOP
    agreeing on line indices, the line doors refuse — they never edit a shifted target."""

    async def test_desynced_pane_refuses_instead_of_misaiming(self) -> None:
        import os
        import shutil
        import tempfile
        from pathlib import Path
        from unittest import mock
        tmp = Path(tempfile.mkdtemp(prefix="nhsd-bm2-desync-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "home").mkdir()
        file = tmp / "home" / ".bashrc"
        file.write_text("a\nb\nc\n", encoding="utf-8")
        patches = mock.patch.dict(os.environ, isolated_env(tmp), clear=False)
        patches.start()
        self.addCleanup(patches.stop)

        class Harness(App[None]):
            ENABLE_COMMAND_PALETTE = False

            async def on_mount(self) -> None:
                await self.screen.mount(BashrcView(None, path=file, backups_dir=tmp / "b"))

        app = Harness()
        async with app.run_test(size=(90, 25)) as pilot:
            await pilot.pause()
            view = app.query_one(BashrcView)
            self.assertTrue(await wait_until(lambda: view.last_op == "reload", pilot, timeout=10))
            area = view.query_one("#source", TextArea)
            area.load_text("only one line")  # force the pane out of step with the file
            await pilot.pause()
            raw = file.read_bytes()
            await pilot.press("ctrl+g")
            self.assertTrue(await wait_until(lambda: view.last_op == "refused", pilot, timeout=10))
            self.assertEqual(file.read_bytes(), raw, "a desynced pane still wrote")
            await pilot.press("ctrl+f")  # insert-before door: same desync guard applies
            self.assertTrue(await wait_until(lambda: view.last_op == "refused", pilot, timeout=10))
            self.assertEqual(file.read_bytes(), raw)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
