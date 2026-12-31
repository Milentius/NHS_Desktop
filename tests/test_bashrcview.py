"""BM1/BM2/BM3/BM4 view tests: pipelines, refusal doors, the fold ladder, the changes pane.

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

BM4 (2026-12-30, owner rulings Q1/Q2/Q3) deletes the source `TextArea` and with it the
selection seam, the three user-line doors and the `narrow` rung. Every retarget below is
NAMED with its reason; the deleted tests are listed in the chunk report against the ruling
that killed them, and where a deleted door's UNDERLYING promise survives (the syntax gate is
not apply-only; the foreign region is never touched) the promise was re-proven through a door
that still exists rather than dropped. New surface, new pins: the pending-changes pane paints
the plan's real diff and nothing else, its empty state teaches the flow, its lines clip to the
widget's own box and re-clip on resize, the Open-in-Editor door hands the path to the registry's
own first opener through a real desktop, a folded `Section` cannot make a door act on a row the
user cannot see, and the button/key/chordless equality sets read the new truth.

Bare-mount classes (no desktop) prove the degrade path (`_syntax_pass` refuses without a
launcher), the derived hint strip, and the fold ladder at the (80, 20) floor plus the
sub-floor rungs (70×14, 40×12) — the same resilience shape `PaneResilienceTest`
pins for the Control Panel.

BM4-FIX (owner screenshots 2026-12-31) moves NO door, NO key and NO widget; it corrects two
layout defects BM4 §6 shipped with, and pins both at the LARGE end of the size range rather
than only at the floor — which is the class of miss BM4 §6 records: `#row-ops1`/`#row-ops2`
inherited Textual's container default `height: 1fr` and swallowed every spare row (measured
1+1, 5+5, 8+8 rows at window heights 28/40/46), and the stock `Collapsible` top rule survived
`Section { border: none; }` at the ANSI tier, painting a stray ▔ line above every frame. The
fix is `height: auto` on both rows, `border: none !important` on `Section` (BM1a's cure for the
same `:ansi` fight) and one deliberate blank row above each frame except the first. The new
pins live in `SectionChromeStandardTest`/`SectionChromeTruecolorTest` (the REAL desktop, because
`Collapsible:ansi` only matches an ANSI theme and a bare `App` runs Textual's default one) and
in three added legs of `BareMountTest`. The equality pins — 6 keys, 7 buttons, the label dict,
the chordless rows, the row budget — pass UNCHANGED.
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
from textual.css.scalar import Unit
from textual.geometry import Region
from textual.widgets import Static

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps.bashrc.editflow import OverwriteScreen
from nhsd.apps.bashrc.view import (
    CHANGES_MIN_COLS,
    MIN_CONTENT,
    REFUSAL_ABSENT,
    REFUSAL_CHANGED,
    REFUSAL_EDITED,
    REFUSAL_FOREIGN,
    REFUSAL_INSIDE_MANAGED,
    REFUSAL_NOT_UTF8,
    BashrcView,
    ScrollReviewScreen,
    Section,
    layout_budget,
    mouse_note,
)
from nhsd.services import bashrc
from nhsd.settings import Config, ThemeSettings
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


#: The only two glyphs Textual's `hkey` edge family can paint (`_border.py` `BORDER_CHARS["hkey"]`:
#: top row U+2594 ▔, bottom row U+2581 ▁). BM4-FIX's paint pins look for exactly these, because the
#: stock `Collapsible` ships `border-top: hkey $background` (`_collapsible.py:111`) plus an
#: `&:ansi` variant (`:123`) — the stray line the owner screenshotted on 2026-12-31.
RULE_GLYPHS = "\u2594\u2581"


def rule_lines(widget) -> list[tuple[int, str]]:
    """The rows of `widget`'s OWN box that carry a border-rule glyph — empty is the claim.

    The widget's own layer, deliberately, not the screen and not the title row: a `Section`'s top
    rule is drawn by the `Section`, one row ABOVE its `CollapsibleTitle`, so rendering only the
    title passes on the unfixed tree while the line is still on screen. BM1a's render-the-box
    technique, and BM4-FIX's lesson stated in the permanent test rather than in a probe.
    """
    box = widget.render_lines(Region(0, 0, widget.region.width, widget.region.height))
    lines = ["".join(seg.text for seg in strip) for strip in box]
    return [(i, line) for i, line in enumerate(lines)
            if any(char in line for char in RULE_GLYPHS)]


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

        BM1's four keys STAY (owner ruling F), BM2 adds f12, BM3 adds ctrl+s, and BM4 (owner
        ruling Q1, 2026-12-30) DELETES three: `ctrl+g` (Comment/Uncomment), `ctrl+f` and
        `ctrl+o` (Insert block before/after) went with the doors the owner retired — *"let them
        die, they are not needed, this is what the open in editor is for"*. The Open-in-Editor
        door arrived WITHOUT a chord: no key was ruled for it, and a button plus a menu row plus
        a palette row is three routes, which is what the window's own rule demands.

        Every surviving key is a classic wire byte: `f7`/`f12` are CSI-tilde (`ESC[18~`/`ESC[24~`,
        the same family already pty-proven for this app), and ctrl+letter is a control byte. f12 is
        app-local — the editor binds the same key in its own focus subtree, and Textual only
        consults bindings above the focused widget, so two windows can never hear each other.

        BM4 retarget (named, strength KEPT): the set is six, not nine, and the priority clause
        still bites on all of them. What changed is the REASON it was measured: BM2 needed
        priority because the source `TextArea` bound f7/ctrl+d/ctrl+y, and that widget is gone.
        Re-measured on this box's 8.2.8 against every class this window mounts (`Button`,
        `Checkbox`, `Switch`, `Select`, `OptionList`, `Static`, `Vertical`/`Horizontal`/
        `VerticalScroll`, `Collapsible`/`CollapsibleTitle`, `Screen`, the menu-bar classes,
        `NhsdApp`, `WorkspaceScreen`) — none of the six names is bound by any of them. Priority
        is therefore kept as the door-answer guarantee (these keys answer from any focus in this
        tree, including a focusable child a later chunk adds), not as the workaround it was.
        """
        self.assertEqual(
            {binding.key for binding in BashrcView.BINDINGS},
            {"f7", "ctrl+d", "ctrl+l", "ctrl+y", "f12", "ctrl+s"},
            "BashRC keys are exactly the measured-free classic-wire set (view module docstring)",
        )
        for binding in BashrcView.BINDINGS:
            self.assertNotIn("alt+", binding.key, "alt does not survive the SSH wire (§7)")
            self.assertFalse(binding.key.isdigit(), "no bare-digit door outside a dialog")
            # BM4: measured free of every mounted table (docstring), and priority so they STAY
            # free of whatever is focused — the assertion BM2 pinned for the TextArea still holds.
            self.assertTrue(binding.priority, f"{binding.key} must answer from any focus")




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
        force-replans the MANAGED block; the OWUI-shaped region survives byte-for-byte.

        BM4 retarget (named, strength kept): the leg that also pressed the user-line door inside
        the foreign region went with that door (owner ruling Q1). What remains is the harder
        proof anyway — the only write direction that ever gets a force flag still cannot reach a
        foreign region, because the force applies to the MANAGED block and nothing else. The
        service-side refusal of an edit aimed AT a foreign line is pinned in
        `tests/test_bashrc.py` (`ForeignBlockTest`), which never needed the pane.
        """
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
        # and the surviving doors still refuse to name those lines as theirs:
        refused = bashrc.plan_user_comment(
            self.file.read_text(encoding="utf-8"), 1, 1, True)
        self.assertEqual(refused.reason, bashrc.REASON_FOREIGN_BLOCK)
        # BM4 reworded two sentences off the deleted pane; both still state the file stands, and
        # the managed-interior one now points at the door that replaced the selection seam.
        self.assertIn("Editor", REFUSAL_INSIDE_MANAGED)
        self.assertIn("Nothing was changed", REFUSAL_FOREIGN)

    # -- BM4: the retired user-line doors (owner ruling Q1, 2026-12-30) ------------------------------

    async def test_the_bash_gate_still_refuses_a_broken_candidate_before_backup(self) -> None:
        """Retargeted from `test_uncomment_still_passes_the_bash_gate` (the door died with ruling
        Q1; the PROMISE did not): `bash -n` is not an apply-only gate. Here the direction is
        RESTORE — a hand-broken backup must not become the user's new login, and the refusal
        happens BEFORE any copy is taken, so the backup dir still holds exactly what it held.
        """
        view = await self._open()
        await self.pilot.press("f7")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=15))
        self.assertEqual(len(bashrc.list_backups(bashrc.backups_dir())), 1)
        # Plant a second backup whose bytes bash cannot parse (an unterminated quote):
        broken = self.state / bashrc.BACKUP_DIR_NAME / bashrc._backup_name(None, 99)
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_text('if [ unclosed\n', encoding="utf-8")
        raw_before = self.file.read_bytes()
        await self.pilot.press("ctrl+l")  # the reload door: the view learns of the second copy
        self.assertTrue(await wait_until(
            lambda: view.last_op == "reload" and len(view.backups) == 2, self.pilot, timeout=10),
            f"the planted backup never reached the list: {view.last_op!r} {len(view.backups)}")
        await self.pilot.press("ctrl+y")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen),
                                         self.pilot, timeout=10))
        await self.pilot.press("enter")  # the newest row is the broken one (index 99 sorts first)
        # The gate's documented ORDER is part of the promise: `bash -n` runs on the candidate
        # BEFORE the diff is built, so a broken restore refuses with no modal at all. Asserting a
        # modal here would be asserting the wrong pipeline (BM1's `view.py` order, unchanged).
        self.assertTrue(await wait_until(lambda: view.last_op == "refused", self.pilot, timeout=15),
                        f"the gate did not refuse the broken candidate: {view.last_op!r} {view._note!r}")
        self.assertNotIsInstance(self.app.screen, ScrollReviewScreen,
                                 "a candidate bash refused still reached the confirm door")
        self.assertIn("bash -n", view._note)
        self.assertEqual(self.file.read_bytes(), raw_before)
        self.assertEqual(len(bashrc.list_backups(bashrc.backups_dir())), 2)  # refused before backup

    async def test_the_pane_is_gone_and_no_door_needs_a_line_selection(self) -> None:
        """Retargeted from `test_comment_inside_the_managed_block_refuses_by_name` and
        `test_insert_before_lands_and_warns_about_last_wins` (both deleted with owner ruling Q1).
        What survives is the scope rule they were guarding, stated at the surface the user has:
        the block interior answers through the preset doors, and no BINDINGS row in this window
        takes a line range any more — so there is nothing left to mis-aim.
        """
        self.file.write_text(SEED + plain_block(), encoding="utf-8")
        view = await self._open()
        self.assertEqual({binding.action for binding in BashrcView.BINDINGS},
                         {"apply_preset", "remove_block", "reload_file", "restore_backup",
                          "toggle_menu_bar", "save_presets"})
        self.assertFalse(hasattr(view, "action_toggle_comment"), "the comment door survived Q1")
        self.assertFalse(hasattr(view, "action_insert_before"), "insert-before survived Q1")
        self.assertFalse(hasattr(view, "action_insert_after"), "insert-after survived Q1")
        self.assertFalse(hasattr(view, "_selected_span"), "the selection seam survived the pane")
        raw = self.file.read_bytes()
        # the block's own doors still answer, and the file only moves through the confirm:
        view.query_one("#presets").highlighted = 1  # user@host, so this is a real change
        await self.pilot.pause()
        await self.pilot.press("f7")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                                         self.pilot, timeout=10),
                        "the surviving block door stopped answering")
        await self.pilot.press("n")
        self.assertEqual(self.file.read_bytes(), raw)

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

    async def test_keys_answer_while_any_child_holds_focus(self) -> None:
        """Retargeted from `test_keys_answer_while_the_source_view_has_focus` (the pane is gone,
        the promise is not): BM2 needed PRIORITY because its `TextArea` bound f7/ctrl+d/ctrl+y.
        BM4 re-measured the table (module docstring) and keeps priority, so this pins the same
        outcome against the widgets that ARE here now — the preset list, a colour dropdown and a
        `Section` title row, the three focus stops a user actually lands on.
        """
        view = await self._open()
        # the three focus stops a user actually lands on: the preset list, a colour dropdown,
        # and a Section's title row (a Collapsible is a container — its own focusable stop is the
        # fold title, measured on 8.2.8, so that is what the frame paints and what holds focus)
        stops = {"#presets": view.query_one("#presets"),
                 "#color-path": view.query_one("#color-path"),
                 "Section title": list(view.query_one("#section-builder").children)[0]}
        for label, target in stops.items():
            with self.subTest(focus=label):
                target.focus()
                await self.pilot.pause()
                self.assertIs(self.app.focused, target, f"{label} cannot hold the keyboard")
                await self.pilot.press("ctrl+l")
                self.assertTrue(await wait_until(lambda: view.last_op == "reload", self.pilot,
                                                 timeout=10),
                                f"ctrl+l died inside {label}")
                await self.pilot.press("f7")
                self.assertTrue(
                    await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                                     self.pilot, timeout=10),
                    f"f7 died inside {label} instead of reaching the apply pipeline",
                )
                await self.pilot.press("n")
                self.assertTrue(await wait_until(lambda: view.last_op == "cancel", self.pilot,
                                                 timeout=10))

    async def test_enter_starts_no_flow_in_app_or_modal(self) -> None:
        """Retargeted from `test_enter_never_fires_the_insert_door_in_app_or_modal` (owner ruling
        Q1 killed the insert door; the ALIAS hazard that moved it off `ctrl+j` did not die with it:
        0x0D still decodes to `enter`, and no write door of this window may answer a bare Enter.

        Why this layer matters: 8.2.8 decodes 0x0D as `enter` and 0x0A as `ctrl+j`/"newline"
        (`keys.py`), so a key NAME named "enter" can never route to a control chord — but the
        Enter family is exactly what a focused list or frame title answers, so the separation is
        pinned at both focus depths here and on the raw wire in `BashrcKeysPtyTest`.
        """
        view = await self._open()
        list_view = view.query_one("#presets",)
        list_view.focus()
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
        # confirm it runs is APPLY — not a second door fired alongside.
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

    # -- BM4: the open-in-Editor door (future-improvements item 1.4, delivered) ----------------------

    async def test_the_editor_door_hands_the_path_to_the_registry_opener(self) -> None:
        """The door is wired, not decorative: a real `open_app` on a real desktop, and the editor
        window's own body receives THIS path. The id comes from `open_path_targets()` — the
        registry's order, never a string this app types — so the test asserts the channel, not a
        name: whatever the registry puts first is what must have been asked."""
        view = await self._open()
        targets = self.app.screen.context.open_path_targets()
        self.assertTrue(targets, "this box registers no path-opener at all")
        raw = self.file.read_bytes()
        await self.pilot.click("#editor")  # the mouse twin, as every door here has one
        self.assertTrue(await wait_until(lambda: view.last_op == "editor", self.pilot, timeout=10),
                        view._note)
        self.assertEqual(view.last_open, targets[0][0], "the door named an app instead of the registry")
        record = self.app.screen.window_manager.record_for_app(targets[0][0])
        self.assertIsNotNone(record, "no window arrived from the door")
        content = record.content
        self.assertTrue(hasattr(content, "request_path"),
                        "the opener answers no path hook — the desktop would have reported it")
        # the path that reached the other window is this window's own file:
        self.assertTrue(await wait_until(
            lambda: str(getattr(content, "path", "") or getattr(content, "_pending_open_path", ""))
            == str(view._path), self.pilot, timeout=15),
            f"the editor never took the path: {getattr(content, 'path', None)!r} "
            f"{getattr(content, '_pending_open_path', None)!r}")
        self.assertEqual(self.file.read_bytes(), raw, "opening the file in another app wrote it")
        self.assertEqual(bashrc.list_backups(bashrc.backups_dir()), ())  # and made no copy
        self.assertEqual(view.checks, 0, "the door ran the syntax gate it does not own")

    async def test_the_editor_door_without_a_desktop_names_itself(self) -> None:
        """Bare mount (no `DesktopContext`): the door reports instead of raising, and the file
        stands — §6's degrade-not-brick rule at a door that reaches across windows."""
        tmp = Path(tempfile.mkdtemp(prefix="nhsd-bm4-editor-"))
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
            await pilot.click("#editor")
            self.assertTrue(await wait_until(lambda: view.last_op == "refused", pilot, timeout=10),
                            view._note)
            self.assertIn("nothing to open with", view._note)
            self.assertEqual(file.read_bytes(), SEED.encode("utf-8"))

    # -- BM4: the collapsible frames ---------------------------------------------------------------

    async def test_a_folded_frame_cannot_make_a_door_act_blind(self) -> None:
        """The backups list moved inside a `Section` frame. BM2's ladder set `display: none` on
        the list itself, so `list_view.display` was the truth; a folded FRAME leaves that flag
        True while the row is invisible. A highlighted row the user cannot see must therefore
        never be the row a restore acts on — the chooser answers instead, and it is a door.
        """
        view = await self._open()
        await self.pilot.press("f7")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=15))
        self.assertTrue(view.query_one("#section-backups").collapsed,
                        "the frame's shipped default is folded — that is the case this pins")
        list_view = view.query_one("#backups")
        self.assertTrue(list_view.display, "the widget's own flag should stay True inside a frame")
        self.assertFalse(view._shown(list_view), "the frame is not hiding it, so the guard is moot")
        list_view.highlighted = 0  # a row is highlighted that the user cannot see
        await self.pilot.pause()
        self.assertIsNone(view._selected_backup(), "a folded row was treated as a chosen one")
        await self.pilot.press("ctrl+y")
        self.assertTrue(await wait_until(lambda: isinstance(self.app.screen, ChoiceScreen),
                                         self.pilot, timeout=10),
                        "the folded door answered with no chooser either")
        await self.pilot.press("escape")
        # open the frame the way the user does, and the same row becomes a real selection
        # (highlighted AFTER the open, because `_render_backups` clears and re-adds the rows and
        # that drops the highlight — the same reason a repaint is not trusted to keep a choice):
        view.query_one("#section-backups").collapsed = False
        await self.pilot.pause()
        self.assertTrue(view._shown(list_view))
        list_view.highlighted = 0
        await self.pilot.pause()
        self.assertIsNotNone(view._selected_backup(), "an open frame still hides its own choice")
        await self.pilot.press("ctrl+y")
        self.assertTrue(
            await wait_until(lambda: isinstance(self.app.screen, ScrollReviewScreen),
                             self.pilot, timeout=10),
            "with the frame open the highlighted row should restore directly, through the confirm",
        )
        await self.pilot.press("n")

    async def test_the_frames_fold_and_reveal_their_contents(self) -> None:
        """The ►/▼ mark IS the state cue (§14: not colour), the title is focusable and answers
        `enter`, and folding changes the layout without deleting a single control."""
        view = await self._open()
        frame = view.query_one("#section-builder")
        title = list(frame.children)[0]
        painted = "".join(seg.text for strip in title.render_lines(
            Region(0, 0, title.region.width, title.region.height)) for seg in strip)
        self.assertIn("▼", painted, "an open frame must paint its open mark")
        self.assertIn("Builder", painted)
        self.assertTrue(view.query_one("#seg-userhost").display)
        frame.collapsed = True
        await self.pilot.pause()
        self.assertFalse(view._shown(view.query_one("#seg-userhost")),
                         "a folded frame still shows its controls")
        title = list(frame.children)[0]
        painted = "".join(seg.text for strip in title.render_lines(
            Region(0, 0, title.region.width, title.region.height)) for seg in strip)
        self.assertIn("►", painted, "a folded frame must paint its closed mark")
        frame.collapsed = False
        await self.pilot.pause()
        self.assertTrue(view._shown(view.query_one("#seg-userhost")), "the fold is not one-way")
        self.assertEqual(len(list(view.query("Button"))), 7, "folding deleted a control")

    async def test_the_changes_pane_and_preview_show_the_truth(self) -> None:
        """Retargeted (BM4): the source pane is deleted, and the right column now answers the
        question the pane never did — WHAT WOULD APPLY WRITE. Same discipline, harder promise:
        the pane paints the plan's real diff lines and nothing that is not in the plan, the
        Output row still shows the rendered prompt (the long-username overflow fix survives the
        redesign), and the status line states the block's truth."""
        view = await self._open()
        await self.pilot.pause()
        self.assertEqual(list(view.query("#source")), [], "a source pane survived BM4")
        head = shown(view.query_one("#changes-head"))
        self.assertIn("Changes to be applied", head)
        self.assertIn("pending", head)  # the verdict is a WORD, not only a colour (§14)
        body = shown(view.query_one("#changes-lines"))
        self.assertIn("--- current", body)      # the plan's own diff, from `bashrc.diff_lines`
        self.assertIn("+++ proposed", body)
        self.assertIn("# BEGIN NHSD MANAGED", body)
        self.assertIn('PS1="\\u@\\h:\\w\\$ "', body)  # the user's line, as diff CONTEXT, verbatim
        rows = " ".join(str(option.prompt) for option in view.query_one("#presets").options)
        self.assertNotIn("PS1='\\w \\$ '", rows)   # no candidate text leaked into the pick-list
        sentence = shown(view.query_one("#changes-sentences"))
        self.assertIn("prompt", sentence)       # one plain sentence per section
        self.assertIn("end of", sentence)
        preview = shown(view.query_one("#output"))
        self.assertIn("~/projects $", preview)           # plain preset, sample-substituted, not raw
        self.assertNotIn("\\w $", preview)               # escapes were RENDERED, not echoed
        self.assertIn("block: absent", shown(view.query_one("#status")))

    async def test_the_changes_pane_shows_the_landed_block_and_nothing_pending(self) -> None:
        """BM4's live half: after Apply the pane re-plans and says so. `noop` is not a square —
        it is the sentence that explains the file already matches the selection."""
        view = await self._open()
        await self.pilot.press("f7")
        await self._confirm("y")
        self.assertTrue(await wait_until(lambda: view.last_op == "append", self.pilot, timeout=15))
        await self.pilot.pause()
        head = shown(view.query_one("#changes-head"))
        self.assertIn("nothing pending", head)
        body = shown(view.query_one("#changes-lines"))
        self.assertIn("Nothing is pending", body)  # the empty state teaches, it does not go blank
        self.assertIn("Details shows the whole file", body)
        self.assertIn("Editor opens it", body)
        sentence = shown(view.query_one("#changes-sentences"))
        self.assertIn("already holds", sentence)
        self.assertIn("block: present", shown(view.query_one("#status")))

    async def test_the_clip_follows_the_box_when_the_window_grows(self) -> None:
        """The `on_resize` half of AI-4's rule (the defect class the brief names): a line cut while
        the column was narrow must be re-cut when it is wide, not keep the old freeze-frame."""
        view = await self._open()
        manager = self.app.screen.window_manager
        record = manager.record_for_app("bashrc")
        manager.apply_desired(record, record.x, record.y, 84, 26)
        await self.pilot.pause()
        narrow = view._cols_of("#changes-head")
        clipped = view._line("y" * 200, "#changes-head")
        self.assertEqual(len(clipped), narrow)
        manager.apply_desired(record, record.x, record.y, 110, 26)
        await self.pilot.pause()
        wide = view._cols_of("#changes-head")
        self.assertGreater(wide, narrow, "the column did not grow with the window")
        self.assertGreater(len(view._line("y" * 200, "#changes-head")), len(clipped),
                           "on_resize did not re-clip: the wide column still shows the old cut")
        # and the painted head itself followed:
        painted = shown(view.query_one("#changes-head"))
        self.assertLessEqual(len(painted), wide)
        self.assertIn("Changes to be applied", painted)

    async def test_nothing_in_the_main_layout_edits_the_file(self) -> None:
        """Retargeted from `test_the_source_view_survives_typing_attempts` (the read-only pane is
        gone; the promise that NOTHING here is an editor is now structural, and pinned that way):
        BM4 mounts no text-editing widget at all, so keys that would type cannot change a byte,
        and the file only ever moves through the confirm pipeline."""
        view = await self._open()
        raw = self.file.read_bytes()
        for selector in ("#presets", "#color-path", "#section-builder"):
            target = view.query_one(selector)
            target.focus()
            await self.pilot.pause()
            await self.pilot.press("a", "b", "enter", "delete", "ctrl+d", "x", "backspace")
            await self.pilot.pause()
        self.assertIn(view.last_op, ("reload", "refused", "cancel"),
                      "a typing key started an unexpected flow")
        self.assertEqual(self.file.read_bytes(), raw, "the main layout edited the file")
        # structural: no TextArea/Input remains anywhere in this window's tree
        from textual.widgets import Input, TextArea
        self.assertEqual(list(view.query(TextArea)), [], "an editable text widget is mounted")
        self.assertEqual(list(view.query(Input)), [], "an editable text widget is mounted")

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
        BM3 grew it to nine, BM4 retarget (named, strength kept): the set is SIX again because
        owner ruling Q1 deleted `ctrl+g`, `ctrl+f` and `ctrl+o` with their doors)."""
        kept = [binding for binding in BashrcView.BINDINGS if binding.key != "ctrl+y"]
        self.assertLess(len(kept), len(BashrcView.BINDINGS))
        with mock.patch.object(BashrcView, "BINDINGS", kept):
            rows = BashrcView.hints()
        keys = {key for key, _what in rows}
        self.assertNotIn("ctrl+y", keys)
        self.assertEqual({"f7", "ctrl+d", "ctrl+l", "f12", "ctrl+s"}, keys,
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

        BM4 retarget (named, each change justified): the Edit menu's three user-line rows are gone
        with their doors (owner ruling Q1), and the menu keeps ONE row in their place —
        `open_in_editor`, the door the ruling named as their replacement. It is chordless by
        ruling (no key was assigned) and it has a button twin (`#editor`), so it joins `twins`
        rather than `SHEET_ONLY`, and the chordless equality grows by exactly that one named
        name. The palette hook is asserted here too, because it is derived from these same rows.
        """
        view = await self._open()
        keys = {b.key for b in BashrcView.BINDINGS}
        twins = {"apply_preset": "apply", "remove_block": "remove", "reload_file": "reload",
                 "restore_backup": "restore", "show_details": "details",
                 "open_in_editor": "editor"}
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
        self.assertEqual(chordless, {"show_details", "open_in_editor"} | sheet_only,
                         "the chordless-row list is exactly the named three, no more")
        for action, button_id in twins.items():
            self.assertTrue(view.query_one(f"#{button_id}"), f"twin button #{button_id} absent")
        # the retired doors are gone from the tables, not merely unbound:
        actions = {action for _title, items in tables for action, _l, _c, _t in items}
        self.assertEqual(actions & {"toggle_comment", "insert_before", "insert_after"}, set(),
                         "a Q1 door still has a menu row")
        # and the palette's context rows are THESE rows (one source, no second list):
        self.assertEqual({action for action, _label, _scope in view.palette_actions()}, actions)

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
        """Retargeted (BM4) to the redesigned tree: the (78,17) content floor, then the sub-floor
        rungs. Every rung OPENS (ruling A: never a refusal) and every rung keeps the whole button
        grid visible; the BM2 `narrow` rung is GONE (it existed to fold the source pane, and the
        pane is deleted), so the ladder is two rungs where it was three. What folds (the hint
        strip below the floor) is announced by the widen banner; the groups that do not fit are
        frames the user folds and a column that scrolls — never a cut control."""
        full = await self._mount((80, 24))  # ≥ floor: no widen, presets + builder + changes all in
        self.assertTrue(full.query_one("#presets").display)
        self.assertTrue(full.query_one("#builder").display)
        self.assertTrue(full.query_one("#changes").display)
        self.assertTrue(full.query_one("#changes-lines").display)
        self.assertFalse(shown(full.query_one("#widen")))
        self.assertFalse(full.has_class("narrow"), "the narrow rung survived its own reason")
        self.assertFalse(full.has_class("tiny"))
        floor = await self._mount(MIN_CONTENT)  # (78, 17) exactly: full layout, compact folds
        self.assertFalse(floor.has_class("tiny"))
        self.assertTrue(floor.has_class("compact"))  # the output echo line shrinks
        self.assertTrue(floor.query_one("#builder").display)  # the builder lives AT the floor
        self.assertTrue(floor.query_one("#presets").display)
        for button in floor.query("Button"):  # the whole grid, at the floor, unclipped
            self.assertTrue(row_visible(button), f"{button.id} folded at the floor")
        tiny = await self._mount((70, 14))  # below the floor: opens anyway, banner states the folds
        self.assertTrue(tiny.has_class("tiny"))
        self.assertTrue(tiny.query_one("#widen").display)
        self.assertIn("widen the window", shown(tiny.query_one("#widen")))
        self.assertIn("70×14", shown(tiny.query_one("#widen")))  # the honest actual numbers
        self.assertIn("hint strip", shown(tiny.query_one("#widen")))
        self.assertIn("Details", shown(tiny.query_one("#widen")))
        self.assertIn("Editor", shown(tiny.query_one("#widen")))
        self.assertFalse(tiny.query_one("#hints").display)
        self.assertTrue(tiny.query_one("#presets").display)
        self.assertTrue(tiny.query_one("#changes").display)  # the pane folds NOTHING away
        for button in tiny.query("Button"):
            if not row_visible(button):
                continue  # folded-away panels are announced by the banner, not clipped mid-row
            self.assertGreater(button.region.width, 0, f"{button.id} clipped at {tiny.size}")
        narrow = await self._mount((40, 12))  # deep rung: both columns still on screen, keys answer
        self.assertTrue(narrow.has_class("tiny"))
        self.assertLess(narrow.query_one("#changes").region.x, narrow.size.width,
                        "the changes column was pushed off-screen at 40 columns")
        self.assertGreater(narrow.query_one("#changes").region.width, 0)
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
            self.assertEqual(rung._path.read_bytes(), raw, f"bytes moved at rung {rung.size}")

    async def test_the_button_rows_never_absorb_the_slack(self) -> None:
        """BM4-FIX D1's pin, measured at the LARGE end — the check BM4 §6 did not make.

        `Horizontal` ships `height: 1fr` (`containers.py:165`), and `#row-ops1`/`#row-ops2` were
        the only direct children of `#controls` with no height rule of their own (every `Section`
        states `height: auto`), so the two rows split the column's whole slack between them.
        Measured in the real desktop at window heights 28/40/46 they were **1+1, 5+5 and 8+8 rows
        tall**, the buttons anchored to the top of their own inflated boxes and the rows drifting
        apart as the window grew — the owner's "flapping in the ether" (2026-12-31).

        Why BM4 missed it, and why this pin is written the way it is: BM4's ladder legs assert at
        the FLOOR, where there is no slack to absorb, and they ask PRESENCE (`row_visible`,
        `region.width > 0`) rather than height. A 1fr defect is invisible to both. So this leg
        mounts wide content at three sizes well above the floor and pins the arithmetic instead:
        each row is exactly ONE row, the two are adjacent, the pitch between them is the same
        number at every size, and no button ever left the one-line budget of its own row.
        """
        pitches: dict[tuple[int, int], int] = {}
        for size in ((120, 28), (120, 40), (120, 46)):
            with self.subTest(size=size):
                view = await self._mount(size)
                first = view.query_one("#row-ops1")
                second = view.query_one("#row-ops2")
                self.assertEqual(first.region.height, 1,
                                 f"#row-ops1 absorbed {first.region.height} rows at {size}")
                self.assertEqual(second.region.height, 1,
                                 f"#row-ops2 absorbed {second.region.height} rows at {size}")
                self.assertEqual(first.styles.height.unit, Unit.AUTO,
                                 f"#row-ops1 still carries {first.styles.height}")
                self.assertEqual(second.styles.height.unit, Unit.AUTO,
                                 f"#row-ops2 still carries {second.styles.height}")
                self.assertEqual(second.region.y, first.region.bottom,
                                 "the two rows are not adjacent — something grew between them")
                pitches[size] = second.region.y - first.region.y
                for button in view.query("Button"):
                    self.assertEqual(button.region.height, 1,
                                     f"{button.id} left the one-line budget at {size}")
                    self.assertGreaterEqual(button.region.y, button.parent.region.y,
                                            f"{button.id} is not anchored in its own row at {size}")
                    self.assertLessEqual(button.region.bottom, button.parent.region.bottom,
                                         f"{button.id} overflows its row at {size}")
        self.assertEqual(set(pitches.values()), {1},
                         f"the distance between the rows moved with the window: {pitches}")

    async def test_no_direct_child_of_the_controls_column_is_flexible(self) -> None:
        """D1's audit, kept as a permanent pin.

        Textual's containers all ship `height: 1fr` (`Container`/`Vertical`/`Horizontal` at
        `containers.py:24`/`:127`/`:165`), so ANY group added to `#controls` without a height rule
        of its own silently starts eating the column's slack — exactly how the two button rows got
        there. Every direct child states `height: auto` at the floor and above, and the COUNT is
        pinned so a fifth frame or a second button row cannot arrive without this audit being
        re-run on it.
        """
        for size in (MIN_CONTENT, (120, 40)):
            with self.subTest(size=size):
                view = await self._mount(size)
                children = list(view.query_one("#controls").children)
                self.assertEqual(len(children), 6,
                                 "the controls column gained or lost a group — re-run the 1fr audit")
                for child in children:
                    with self.subTest(child=child.id):
                        self.assertIsNotNone(child.styles.height,
                                             f"#{child.id} states no height, so it inherits 1fr")
                        self.assertEqual(child.styles.height.unit, Unit.AUTO,
                                         f"#{child.id} carries {child.styles.height} and absorbs slack")

    async def test_the_controls_column_fits_or_reports_its_overflow(self) -> None:
        """BM4-FIX pin 3: the left column either shows everything or says it scrolls.

        D1 made the rows shorter and D2's gap made the frames further apart, so the column's
        content changed height at the floor; this leg proves the change stayed honest (ruling A:
        opens anyway, never a silent clip). The claim is a disjunction read off the live regions:
        either every direct child is whole inside the viewport, or the column MUST show its bar,
        MUST be able to reach an end, and the LAST group must be whole when it gets there. Nothing
        is ever cut with no way to scroll to it.
        """
        for size in (MIN_CONTENT, (80, 20), (120, 28)):
            with self.subTest(size=size):
                view = await self._mount(size)
                col = view.query_one("#controls")
                box = col.region
                hidden = [child.id for child in col.children
                          if not (child.region.y >= box.y and child.region.bottom <= box.bottom)]
                if not hidden:
                    continue  # everything fits at this rung: nothing to report
                self.assertTrue(col.show_vertical_scrollbar,
                                f"{hidden} are out of view at {size} and the bar is not shown")
                self.assertGreater(col.max_scroll_y, 0,
                                   f"{hidden} are out of view at {size} with nowhere to scroll")
                self.assertGreaterEqual(col.virtual_size.height, box.height,
                                        f"the column reports an overflow it does not have at {size}")
                last = col.children[-1]
                col.scroll_y = col.max_scroll_y
                await view._harness_pilot.pause()
                box = col.region
                self.assertGreaterEqual(last.region.y, box.y,
                                        f"scrolling to the end still cuts #{last.id} at {size}")
                self.assertLessEqual(last.region.bottom, box.bottom,
                                     f"#{last.id} is not whole at the end of the scroll at {size}")
                col.scroll_y = 0
                await view._harness_pilot.pause()
                self.assertLessEqual(col.children[0].region.bottom, col.region.bottom,
                                     f"the first group is not whole at the top of the scroll at {size}")

    async def test_the_changes_pane_clips_to_its_own_box(self) -> None:
        """AI-4's rule, pinned on the new pane: a line is cut to the widget's REAL width and the
        cut is marked. The clip is a property of the box, never of a hard-coded count, and what
        the pane painted is what the pane measures — including the fact that the head and the
        diff body have DIFFERENT widths (the body's scroll reserves a scrollbar column)."""
        view = await self._mount((78, 17))
        head = view.query_one("#changes-head")
        body = view.query_one("#changes-lines")
        head_cols = view._cols_of("#changes-head")
        body_cols = view._cols_of("#changes-lines")
        self.assertEqual(head_cols, head.content_region.width,
                         "the head clip is not the box it is painted into")
        self.assertEqual(body_cols, body.content_region.width,
                         "the diff clip is not the box it is painted into")
        self.assertLess(body_cols, head_cols, "the scrollbar column was not accounted for")
        clipped = view._line("x" * 200, "#changes-head")
        self.assertEqual(len(clipped), head_cols)
        self.assertTrue(clipped.endswith("…"), "the cut is not marked")
        self.assertEqual(view._line("short", "#changes-head"), "short")  # untouched when it fits
        painted = shown(body).splitlines()
        self.assertTrue(painted, "the pane painted nothing")
        for line in painted:
            self.assertLessEqual(len(line), body_cols, f"a diff line outgrew its box: {line!r}")

    async def test_the_changes_floor_is_the_css_floor(self) -> None:
        """CSS↔constant drift pin (the house `_WM_MIN_COLS` pattern): the pane's documented floor
        and the literal in its stylesheet are the same number, or the clip lies about the box."""
        rule = re.search(r"BashrcView #changes \{[^}]*min-width: (\d+)", BashrcView.DEFAULT_CSS)
        self.assertIsNotNone(rule, "the changes column lost its min-width")
        self.assertEqual(int(rule.group(1)), CHANGES_MIN_COLS,
                         f"CSS says {rule and rule.group(1)}, the constant says {CHANGES_MIN_COLS}")

    async def test_action_buttons_keep_a_readable_label_at_every_size(self) -> None:
        """BM1a pin, carried to the BM2 grid and the BM4 tree (the lesson the brief names: PAINT,
        not region).

        The old defect was size-without-labels — Textual's Button ships a tall border pair and
        `min-width: 16`, and a 1-row box over those paints glyph bars, no text. Every button in
        the redesigned tree must paint its WHOLE label at the DEFAULT size, at the 80×20 FLOOR,
        and comfortable — same render-the-box technique, same `height == 1` budget, same
        inside-the-row bound.

        BM4 retarget (named, strength kept): SEVEN buttons, not nine — `#comment`, `#before` and
        `#after` died with owner ruling Q1 and `#editor` arrived in their place. The count is now
        the whole GRID (Apply/Remove/Reload/Restore/Details/Editor plus the builder's Update); the
        `Section` title rows are `CollapsibleTitle`s, not Buttons, which is why folding a frame
        cannot change this number and why the pin still measures controls, not chrome.
        """
        for size in ((90, 25), MIN_CONTENT, (100, 30)):  # default, floor, comfortable
            with self.subTest(size=size):
                view = await self._mount(size)
                await view._harness_pilot.pause()
                await view._harness_pilot.pause()
                buttons = list(view.query("Button"))
                self.assertEqual(len(buttons), 7, "the full button grid mounts at every size")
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

        BM4 retarget (named, strength kept): the grid is SEVEN. The three deleted labels
        (`Comment`, `Before`, `After`) went with owner ruling Q1, and `Editor` arrived as a
        CHORDLESS button — it has no key by ruling, so it joins `details` in the set of button
        twins that no binding describes, and the equality clause below still pins every keyed
        action to a twin.
        """
        view = await self._mount((90, 25), text="run me\n")
        labels = {button.id: str(button.label.plain) for button in view.query("Button")}
        self.assertEqual(
            labels,
            {"apply": _("Apply"), "remove": _("Remove"), "reload": _("Reload"),
             "restore": _("Restore"), "details": _("Details"), "editor": _("Editor"),
             "update": _("Update")},
            "the seven controls keep their short bound labels at the default size",
        )
        # Every keyed action's button twin exists and names its BINDINGS row (hint/Help parity):
        keyed = {_("Apply"): "apply", _("Remove"): "remove",
                 _("Reload"): "reload", _("Restore"): "restore"}
        described = {binding.description: binding for binding in BashrcView.BINDINGS}
        # BM3 grew the exemption set to two names (`f12`/Menu bar has never had a button — the bar
        # row IS its control; `Save presets` is the button-less chord whose route is the File menu
        # row, pinned by `test_the_menu_sheet_reaches_the_save_and_restore_doors_by_keyboard`). BM4
        # adds a third, `Details`, because the door it names has no key by ruling Q1's design: the
        # window keeps its mouse route, its menu route and its palette row.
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


class SectionChromeCaseBase(unittest.IsolatedAsyncioTestCase):
    """BM4-FIX D2: the frames' chrome, on the REAL desktop, at one pinned colour tier.

    Why a desktop and not one of the bare mounts, which are cheaper: the rule the owner screenshotted
    is Textual's `Collapsible:ansi { border-top: hkey ansi_blue; }` (`_collapsible.py:123`), and the
    `:ansi` pseudo-class only matches when the app's theme is an ANSI one. A bare `App` runs Textual's
    default truecolour theme, where BM4's plain `Section { border: none; }` already wins — measured on
    the UNFIXED tree, a bare mount showed edge type `''` and painted no rule at all, so a pin written
    there would have passed while the defect was still on screen. The tier is therefore pinned rather
    than detected, the `tests/test_ai_region.py::RegionBlurredFrame*Test` shape, and both tiers are
    asserted: the one where the rule survived and the one where it did not.
    """

    size = (150, 50)  # room for a 120-column window plus the shell's own strips
    color_system = ""
    wants_ansi: bool = True

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="nhsd-bashrc-chrome-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        root = Path(self._tmp)
        self.home = root / "home"
        self.home.mkdir()
        self.file = self.home / ".bashrc"
        self.file.write_text(SEED, encoding="utf-8")
        patches = mock.patch.dict(os.environ, isolated_env(root), clear=False)
        patches.start()
        self.addCleanup(patches.stop)
        if self.color_system:
            self.app = NhsdApp(config=Config(theme=ThemeSettings(color_system=self.color_system)))
        else:
            self.app = NhsdApp()
        self._session = self.app.run_test(size=self.size)
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.addAsyncCleanup(self._close)
        await self.app.screen.context.open_app("bashrc")
        await self.pilot.pause()
        self.manager = self.app.screen.window_manager
        self.record = self.manager.record_for_app("bashrc")
        self.view = self.record.content
        self.assertIsInstance(self.view, BashrcView)
        self.assertTrue(await wait_until(lambda: self.view.last_op == "reload", self.pilot, timeout=10))

    async def _close(self) -> None:
        with suppress(Exception):
            await self._session.__aexit__(None, None, None)

    async def _resize(self, width: int, height: int) -> None:
        self.manager.apply_desired(self.record, self.record.x, self.record.y, width, height)
        for _ in range(10):
            await self.pilot.pause()

    # -- the shared legs (named by each subclass's tests, never run from here) ------------------

    async def _check_no_frame_paints_a_rule(self) -> None:
        await self._resize(120, 30)
        theme = self.app.current_theme
        self.assertEqual(theme.ansi, self.wants_ansi,
                         f"the harness did not land on the tier it claims ({self.color_system})")
        frames = list(self.view.query("Section"))
        self.assertEqual(len(frames), 4, "the left column lost or gained a frame")
        for frame in frames:
            with self.subTest(frame=frame.id):
                # computed: no edge declared, so no row charged to it either
                self.assertIn(frame.styles.border_top[0], ("", "none"),
                              f"{frame.id} carries a top rule: {frame.styles.border_top!r}")
                self.assertFalse(frame.styles.border,
                                 f"{frame.id} still carries a border: {frame.styles.border!r}")
                self.assertEqual(sum(frame.styles.border.spacing), 0,
                                 f"{frame.id}'s border charges a row: {frame.styles.border.spacing}")
                self.assertEqual(frame.region.height, frame.content_region.height,
                                 f"{frame.id} is taller than what it holds — a rule row survived")
                # painted: the frame's own box AND its title row. The frame is the half that
                # matters — the surviving rule was drawn by the `Section`, one row ABOVE the
                # `CollapsibleTitle`, so a title-only render passes on the unfixed tree.
                self.assertEqual(rule_lines(frame), [],
                                 f"{frame.id} paints a rule above its title: {rule_lines(frame)}")
                title = frame.query_one("CollapsibleTitle")
                self.assertIn(title.styles.border_top[0], ("", "none"),
                              f"{frame.id}'s title row carries a top rule: {title.styles.border_top!r}")
                self.assertFalse(title.styles.border, f"{frame.id}'s title row carries a border")
                self.assertEqual(rule_lines(title), [],
                                 f"{frame.id}'s title row paints a rule: {rule_lines(title)}")

    async def _check_the_gap_between_frames_is_even(self) -> None:
        """D2's other half: the rule is gone and what separates the frames now is deliberate.

        Exactly one blank row above every frame except the first, which is the top of the scroll
        and gets nothing — the same rhythm at the floor and at a tall window, so the separation
        cannot depend on how much slack the column happens to have.
        """
        for height in (28, 40, 46):
            with self.subTest(height=height):
                await self._resize(120, height)
                col = self.view.query_one("#controls")
                children = list(col.children)
                self.assertEqual(children[0].region.y, col.region.y,
                                 "the first frame is not at the top of the column")
                for previous, child in zip(children, children[1:]):
                    gap = child.region.y - previous.region.bottom
                    want = 1 if isinstance(child, Section) else 0
                    with self.subTest(below=previous.id, above=child.id):
                        self.assertEqual(gap, want,
                                         f"uneven spacing: {child.id} sits {gap} rows below {previous.id}")

    async def _check_the_button_rows_never_absorb_the_slack(self) -> None:
        """D1 through the WM's own resize door — the shape the owner actually screenshotted.

        The same three claims as the bare-mount leg (one row each, adjacent, a pitch that does not
        move with the window), measured on a real window the WM has resized rather than on a screen
        the view fills.
        """
        pitches = {}
        for height in (28, 40, 46):
            with self.subTest(height=height):
                await self._resize(120, height)
                first = self.view.query_one("#row-ops1")
                second = self.view.query_one("#row-ops2")
                self.assertEqual(first.region.height, 1,
                                 f"#row-ops1 absorbed {first.region.height} rows at height {height}")
                self.assertEqual(second.region.height, 1,
                                 f"#row-ops2 absorbed {second.region.height} rows at height {height}")
                pitches[height] = second.region.y - first.region.y
        self.assertEqual(set(pitches.values()), {1},
                         f"the distance between the two rows moved with the window: {pitches}")


class SectionChromeStandardTest(SectionChromeCaseBase):
    """The tier `$TERM=xterm` actually gives this box — 8 colours, `nhsd-night` with `ansi=True`,
    and the ONLY tier on which BM4's `border: none` lost the fight. This is the leg that fails
    verbatim on the unfixed tree with the owner's symptom."""

    color_system = "standard"
    wants_ansi = True

    async def test_no_frame_paints_a_rule_at_the_ansi_tier(self) -> None:
        await self._check_no_frame_paints_a_rule()

    async def test_the_frames_are_evenly_spaced_at_the_ansi_tier(self) -> None:
        await self._check_the_gap_between_frames_is_even()

    async def test_the_button_rows_stay_one_row_as_the_window_grows(self) -> None:
        await self._check_the_button_rows_never_absorb_the_slack()


class SectionChromeTruecolorTest(SectionChromeCaseBase):
    """The full-colour tier, where the plain type-selector rule already won: pinned anyway, because
    the claim is 'no Section paints a rule AT EITHER TIER' and a fix that only holds on the tier it
    was tested on is the mistake BM1a recorded for the `Button:ansi` borders."""

    color_system = "truecolor"
    wants_ansi = False

    async def test_no_frame_paints_a_rule_at_the_full_colour_tier(self) -> None:
        await self._check_no_frame_paints_a_rule()

    async def test_the_frames_are_evenly_spaced_at_the_full_colour_tier(self) -> None:
        await self._check_the_gap_between_frames_is_even()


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
        """The row budget is arithmetic, not prose: the regions sum to the height, and the numbers
        are BM4's tree, not BM2's. If a CSS row changes without the budget, this test is the drift
        gate the brief demands.

        Retarget (named, strength kept — every rung is still closed by equality, and two NEW
        clauses are added): the `lower` key is GONE with the band it measured, so the fixed
        reservation drops from BM2's fourteen rows to SEVEN and the columns go from 4 rows at the
        floor to 11. The widen banner survives only as the below-floor statement it always was,
        and the budget now proves the claim the redesign was for: at the (80, 20) floor the
        columns are wider than the banner BM2 needed to apologise for."""
        floor = layout_budget(*MIN_CONTENT)                      # 78×17
        self.assertEqual(floor["menubar"] + floor["status"] + floor["output"]
                         + floor["hints"] + floor["main"], 17)
        self.assertNotIn("lower", floor, "the bottom band survived the redesign")
        self.assertEqual(floor["main"], 11,
                         "the floor holds the presets frame, both button rows and the builder top")
        self.assertEqual(floor["output"], 1, "the floor folds the template echo line")
        self.assertNotIn("widen", floor, "the floor still needs the widen banner")
        default = layout_budget(90, 25)                          # the (92, 28) window's content
        self.assertEqual(default["main"], 18, "presets + buttons + builder, all whole")
        self.assertEqual(default["output"], 2)
        self.assertEqual(default["hints"], 2)
        self.assertNotIn("widen", default)
        tiny = layout_budget(70, 14)
        self.assertEqual(tiny["widen"], 2, "below the floor the banner takes the freed rows")
        self.assertEqual(tiny["hints"], 0)
        self.assertEqual(sum(v for k, v in tiny.items() if k != "main") + tiny["main"], 14)
        self.assertGreaterEqual(tiny["main"], 3, "the controls column keeps its scroll space")
        self.assertEqual(tiny["menubar"], 1, "the menu bar row is always whole (editor rule)")
        # the ladder is two rungs, and the budget says so: BM2's third branch was a WIDTH test
        # (`narrow`, under 46 columns) and no width threshold below the 78-column floor changes
        # the arithmetic any more — 40, 46 and 77 columns all budget identically.
        self.assertEqual(layout_budget(40, 30), layout_budget(46, 30))
        self.assertEqual(layout_budget(46, 30), layout_budget(77, 30))
        self.assertNotEqual(layout_budget(77, 30), layout_budget(78, 30),
                            "the width floor itself stopped mattering — that is the tiny rung")
        self.assertEqual(layout_budget(46, 30)["widen"], 2, "a 46-column window lost the banner")
        self.assertEqual(layout_budget(46, 30)["hints"], 0)
        self.assertNotIn("widen", layout_budget(78, 30))
        self.assertEqual(layout_budget(78, 30)["hints"], 2)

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
    """The surviving keys over a REAL pty at TERM=xterm (the `MenuBarPtyTest` standard of proof):
    raw `ESC[18~` (f7), `ESC[24~` (f12), `0x04` (ctrl+d) and `0x0c` (ctrl+l) drive the shipped
    desktop — the doors answer on the wire, not just in `run_test` — and a raw CR (plain Enter)
    provably does NOT fire a write door (the reverse direction of owner ruling BM2-3, the alias
    class that moved insert-before off ctrl+j/0x0A; BM4 deleted that door and kept the proof).
    BM4 retarget (named): the `ctrl+g` and `ctrl+f` legs went with their doors (owner ruling Q1),
    and the readiness gate no longer reads a source pane — it reads the seed line as the pending
    diff paints it, which only the reload's own `_paint()` can put on the wire. The whole run
    lives in a sandboxed `$HOME`; the file under test is the sandbox's own, never the machine's
    (BM1 non-goal 5).
    """

    def test_f7_f12_ctrl_d_and_ctrl_l_arrive_on_the_classic_wire(self) -> None:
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
            # BM3 harness fix (2026-12-18, the isolation race the report's §9 finding 3 records),
            # BM4 retarget of the second needle (named, strength kept): the line above proves
            # NOTHING about readiness. `block: absent` is painted at COMPOSE from `text=None`
            # (`view.py:compose` → `_status_text`, which answers `plan_status(None)` = absent
            # before a single byte is read), and the mount reload is still in flight — so the raw
            # f7 below used to land while `_busy` was True, where `_start` refuses it with "Busy —
            # one operation at a time." Measured on this box: 2 of 6 isolated legs died exactly
            # that way, and the pre-BM3 control tree failed 4 of 7 — pre-existing and
            # load-sensitive. Wait instead for the facts the leg actually depends on: the WM's
            # ACTIVE marker (`Window.title_marker`, set by `wm.focus`), and the first paint made
            # FROM DISK. BM2 read that from the source pane; the pane is gone, and the pending
            # diff carries the same proof better — the seed line appears on the wire ONLY as a
            # `bashrc.diff_lines` context row, which needs the loaded text, so it cannot paint
            # before the reload lands. A condition, not a settle.
            self.assertTrue(
                pty_wait_until(pty, (ACTIVE_WINDOW, b" # pty seed"), 20.0),
                "the BashRC window never finished booting: no active marker, or no first paint "
                "off disk (the mount reload never completed)",
            )
            pty.out.clear()
            pty.write(b"\x1b[18~")                   # ESC[18~ — f7 on the classic wire
            self.assertTrue(pty.wait_for_text(b"y/enter apply", 8.0),
                            "raw f7 never reached the apply pipeline")
            pty.write(b"\x1b")                       # esc — decline, nothing writes
            pty.pump(1.5)
            self.assertEqual((root / ".bashrc").read_text(encoding="utf-8"), "# pty seed\nrun=1\n")
            pty.out.clear()
            pty.write(b"\x1b[24~")                   # ESC[24~ — f12: the app-local menu bar
            pty.pump(0.6)
            pty.write(b"\x1b[C")                     # right arrow: walk File -> Edit (the bar owns
            pty.pump(0.6)                            # the keyboard ONLY while open — the pin)
            # BM4: the Edit sheet's one row is the door that replaced the three Q1 retired, and
            # its label appears nowhere else in this window (a cell already painted may not
            # re-travel the wire — diff repaint), so it is a clean needle.
            self.assertTrue(pty.wait_for_text(b"Open in Editor", 6.0),
                            "raw f12+right never painted the Edit sheet")
            pty.write(b"\x1b")
            pty.pump(1.0)
            pty.out.clear()
            pty.write(b"\x04")                       # EOT-byte ctrl+d — BM1's remove door
            # No block in the file yet, so the chord's arrival is PROVEN by the named refusal
            # painting on the status line: the door answered, and answered without writing.
            self.assertTrue(pty.wait_for_text(b"nothing to remove", 8.0),
                            "raw ctrl+d never reached the remove door")
            pty.pump(1.0)
            self.assertEqual((root / ".bashrc").read_text(encoding="utf-8"), "# pty seed\nrun=1\n")
            pty.out.clear()
            # ctrl+l reload, proven by an EXTERNAL change the pane cannot show without it:
            (root / ".bashrc").write_text("# after-reload-marker\n", encoding="utf-8")
            pty.write(b"\x0c")                       # ctrl+l — BM1's key still lands
            self.assertTrue(pty.wait_for_text(b"after-reload-marker", 8.0),
                            "raw ctrl+l never re-read the file")
            pty.out.clear()
            # THE REVERSE DIRECTION ON THE WIRE (owner ruling BM2-3, kept by BM4 because the
            # hazard is the BYTE, not the door): a real CR — plain Enter — must NOT fire a write
            # door. This is the alias class that moved insert-before off ctrl+j (0x0A, the
            # line-feed byte some clients send for Enter): enter decodes to `enter`, never to a
            # control chord, and no surviving door answers it.
            pty.write(b"\r")
            self.assertFalse(pty.wait_for_text(b"y/enter apply", 2.5),
                             "a wire Enter fired a write door")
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

    The negative (0x13 is a door, never a character, wherever the keyboard sits) is pinned at the
    `run_test` layer in `test_ctrl_s_is_a_door_and_inserts_nothing_wherever_the_keyboard_is`,
    retargeted by BM4 from the deleted source pane to the focus stops this window now has.
    """

    def test_the_classic_decoder_names_ctrl_s_for_the_raw_byte(self) -> None:
        from textual._ansi_sequences import ANSI_SEQUENCES_KEYS
        from textual.keys import Keys

        self.assertEqual(ANSI_SEQUENCES_KEYS.get("\x13"), (Keys.ControlS,))
        self.assertEqual(Keys.ControlS.value, "ctrl+s")
        self.assertIn("ctrl+s", {b.key for b in BashrcView.BINDINGS})
        # No mounted widget owns the name: the inventory BM2 measured for its keys, re-run for
        # this one, and BM4 re-derived for the BM4 tree (named): `TextArea` is OUT (the pane is
        # deleted) and the classes that ARE mounted now — `Collapsible` and its `CollapsibleTitle`
        # (the new `Section` frames) plus `Vertical`/`Horizontal` — are in. `Input` stays in the
        # list even though nothing mounts one, because the answer is still "nothing here".
        from textual.containers import Horizontal, Vertical, VerticalScroll
        from textual.screen import Screen
        from textual.widgets import (Button, Checkbox, Collapsible, Input, OptionList, Select,
                                     Static, Switch)
        from textual.widgets._collapsible import CollapsibleTitle
        owners = []
        for cls in (Input, Collapsible, CollapsibleTitle, Select, OptionList, Button, Checkbox,
                    Switch, Static, Vertical, Horizontal, VerticalScroll, Screen):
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

    def test_ctrl_s_is_a_door_and_inserts_nothing_wherever_the_keyboard_is(self) -> None:
        """Retargeted from `test_ctrl_s_inserts_nothing_into_the_source_pane` (named, strength
        kept): the promise was never about the pane, it was that 0x13 is a DOOR and not a
        character. With no text widget left in the window the structural half is now pinned at the
        source (`test_nothing_in_the_main_layout_edits_the_file`), and the behavioural half is
        re-proven from each focus stop BM4 actually has — the preset list and a `Section` title.
        """
        import asyncio

        async def drive() -> None:
            tmp = Path(tempfile.mkdtemp(prefix="nhsd-bm4-negative-"))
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
                stops = {"#presets": view.query_one("#presets"),
                         "Section title": list(view.query_one("#section-builder").children)[0]}
                for label, target in stops.items():
                    with self.subTest(focus=label):
                        target.focus()
                        await pilot.pause()
                        self.assertIs(app.focused, target)
                        await pilot.press("ctrl+s")
                        await pilot.pause()
                        self.assertIn("Nothing to save", view._note,
                                      f"ctrl+s was not the door while {label} held focus")
                        self.assertEqual(view.last_save, "noop")
                        self.assertEqual(file.read_text(encoding="utf-8"), "# keep me\n")
                await pilot.press("ctrl+s")  # again: still one door, no accumulation
                await pilot.pause()
                self.assertEqual(file.read_text(encoding="utf-8"), "# keep me\n")
                self.assertEqual(list(view.query("TextArea")), [], "a text widget came back with the pane")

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
            # reordered. BM4 retarget of the second needle (named): it used to read the seed line
            # off the source pane; the pane is deleted, and the leading space below pins that the
            # line arrived as a `bashrc.diff_lines` CONTEXT row of the pending-changes pane — which
            # only the reload's own `_paint()` can emit.
            self.assertTrue(
                pty_wait_until(pty, (ACTIVE_WINDOW, b" # pty seed"), 20.0),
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


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
