"""The BashRC Manager window: presets + live preview, status, backups, read-only source.

Every decision the UI can make is the service's (`nhsd/services/bashrc.py` — grammar, parse,
plan, preview, backup, atomic write); this module composes it and owns exactly three things
§2 leaves to the view: the widget tree, the confirmation modal, and the `bash -n` gate. The
gate is the spellcheck pattern carried over verbatim in spirit — `LauncherService` (the
desktop's only process parent, §5) runs `bash -n <temp>` on the CANDIDATE copy, the child is
one-shot and timeout-bounded, cancelled workers leave no child and no temp file, and a bash
that is missing or refuses turns into a REFUSED write with the child's verbatim stderr —
degrade, never brick (§6). `bash -n` parses; nothing in this feature ever executes the user's
file, and the preview is pure-Python token substitution against sample values (§9: no eval,
no exec anywhere).

The safety pipeline, in the order the user sees it:
plan (in memory, off-loop) → `bash -n` on the candidate → unified diff → explicit confirm
(`y`/`enter`, the dialog family's shape) → re-check on-disk snapshot → timestamped backup →
atomic swap preserving the file's own mode bits. Any refusal names itself and leaves the
file byte-unchanged.

Keys are app-local bindings in the editor's f-family precedent, verified free against the
live tables (development-notes 2026-12-05/06's key inventory): of f1–f12 the desktop binds
f2–f6 and f8–f10 and f12, `f1` collides with Textual's help, and `f11` is emulator-risk —
`f7` is the last classic-safe free key, and it travels the wire as `ESC[18~` (the same
single-tilde CSI family as f5/f12). The ctrl trio (`ctrl+d`/`ctrl+l`/`ctrl+y`) names no
desktop chord and no widget here consumes it (`OptionList` takes arrows/enter only, `Button`
only enter — measured on 8.2.8). Every action also has a plain mouse route: buttons and
lists, no alt-chord or bare-digit door anywhere (§7's SSH rule).

The hint strip is DERIVED from `BashrcView.BINDINGS` (the same rule the post-P23 help table
runs on — no second hand-maintained key list); the Help app's "This window" tab reads the
class table too, so one list governs both.

Small windows fold rather than clip: below 56 columns the source pane leaves (its full text
stays reachable through `Details`), below 14 rows the preview, sample, backups and hint strip
fold away — status, presets and the button row remain, and every capability still has its
key. Button rows stay label-readable at every rung (BM1a): the one-line box kills Textual's
button border/min-width instead of eating its label. `tests/test_bashrcview.py` measures the
ladder — and paints each button — at the window's floor.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from rich.markup import escape
from rich.text import Text
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

from nhsd.services import bashrc
from nhsd.shell import actions
from nhsd.util.i18n import _
from nhsd.util.text import human_bytes, strip_control
from nhsd.widgets.dialog import ChoiceScreen

LOG = logging.getLogger("nhsd.bashrc.view")

#: One-shot `bash -n` on a ≤256 KiB candidate is milliseconds; anything slower than this on an
#: SBC is a stalled child and gets killed (the spellcheck timeout rule, §8).
CHECK_TIMEOUT_SECONDS = 3.0

#: The inline source pane shows this many lines and says so; `Details` (a modal scroll) is the
#: whole file. One `Static` holds the text either way — never one widget per line (§8).
SOURCE_INLINE_LINES = 400


def _safe(text: str) -> str:
    """Control-free display text (§9): a pasted ANSI sequence in the user's file is data."""
    return strip_control(text)


def _word(text: str) -> str:
    """Markup-escaped AND control-free display word (§9: files are data, never markup)."""
    return escape(strip_control(text))


def _backup_when(name: str) -> str:
    """`bashrc-20261213T194637Z-00000.bak` → `2026-12-13 19:46Z`; foreign names pass through."""
    try:
        stamp = name[len(bashrc.BACKUP_PREFIX):].split("Z-")[0]
        return datetime.strptime(stamp, "%Y%m%dT%H%M%S").strftime("%Y-%m-%d %H:%MZ")
    except ValueError:
        return name


# -- user-facing text for every refusal path (the service answers in tokens; sentences live here) --

REFUSAL_UNKNOWN_PRESET = _("Unknown preset — nothing was changed.")
REFUSAL_CHANGED = _("The file changed on disk — reload and try again. Nothing was changed.")
REFUSAL_EDITED = _(
    "The nhsd block was edited by hand, so nhsd refuses to overwrite your lines. "
    "Delete the two marker lines yourself to hand it back, or restore a backup. "
    "Nothing was changed."
)
REFUSAL_HAND_AUTHORED = _(
    "A MANAGED block in this file was not written by nhsd (its header has no nhsd hash), "
    "so nhsd will not touch it. Nothing was changed."
)
REFUSAL_BLOCKED = _(
    "Marker blocks in this file are malformed, so nhsd will not write until you resolve "
    "them by hand. Nothing was changed."
)
REFUSAL_NOT_UTF8 = _(
    "The file is not valid UTF-8 — nhsd will not rewrite a file it cannot read exactly. "
    "Nothing was changed."
)
REFUSAL_BINARY = _(
    "The file contains NUL bytes, which bash cannot read as a script — nhsd will not "
    "write it. Nothing was changed."
)
REFUSAL_TOO_LARGE = _("The file is over 256 KiB — too large to manage safely. Nothing was changed.")
REFUSAL_UNREADABLE = _("The file could not be read (permissions?) — nothing was changed.")
REFUSAL_BACKUP = _(
    "The backup copy could not be written, so nhsd did not write the file. Nothing was changed."
)
REFUSAL_WRITE = _("The write failed — your file is unchanged.")
REFUSAL_ABSENT = _("There is no nhsd block in this file — nothing to remove.")

#: Service reason token → the sentence the user gets. Every refusal ends in the same clause on
#: purpose: "nothing was changed" is the promise this whole feature is built on.
_REFUSALS = {
    bashrc.REASON_UNKNOWN_PRESET: REFUSAL_UNKNOWN_PRESET,
    bashrc.REASON_CHANGED: REFUSAL_CHANGED,
    bashrc.REASON_EDITED: REFUSAL_EDITED,
    bashrc.REASON_HAND_AUTHORED: REFUSAL_HAND_AUTHORED,
    bashrc.REASON_BLOCKED_FILE: REFUSAL_BLOCKED,
    bashrc.REASON_NOT_UTF8: REFUSAL_NOT_UTF8,
    bashrc.REASON_BINARY: REFUSAL_BINARY,
    bashrc.REASON_TOO_LARGE: REFUSAL_TOO_LARGE,
    bashrc.REASON_UNREADABLE: REFUSAL_UNREADABLE,
    bashrc.REASON_BACKUP_FAILED: REFUSAL_BACKUP,
    bashrc.REASON_WRITE_FAILED: REFUSAL_WRITE,
    bashrc.REASON_ABSENT: REFUSAL_ABSENT,
}

#: The block-state vocabulary for the status line: present / absent / edited-by-user /
#: hand-authored / ambiguous, plus the file-level malformed tail.
STATUS_LABELS = {
    "absent": _("block: absent"),
    "intact": _("block: present (managed by nhsd)"),
    "edited": _("block: EDITED BY USER — nhsd will not overwrite it"),
    "hand-authored": _("block: markers not written by nhsd — left untouched"),
    "ambiguous": _("block: duplicate id — nhsd owns neither"),
}


# -- the modal screen (dialog-family shape; §2's rule, no second framework) ------------------------


class ScrollReviewScreen(ModalScreen[bool]):
    """The explicit-apply door: the unified diff, the check result, y/enter or n/esc.

    One class answers apply, remove and restore because all three are the same act: candidate
    text that already passed `bash -n`, shown verbatim against the current file.
    `confirm=False` turns it into a read-only viewer (the `Details` door) whose only answer is
    close — the folded source pane's replacement. Diff lines carry the user's own file text,
    so every line is control-stripped and markup-escaped before it reaches the screen (§9).
    """

    DEFAULT_CSS = """
    ScrollReviewScreen {
        align: center middle;
    }
    ScrollReviewScreen > #review-box {
        width: 90%;
        max-width: 100;
        min-width: 40;
        height: 80%;
        padding: 0 1;
        border: round $warning;
        background: $surface;
    }
    ScrollReviewScreen > #review-box > #review-body {
        height: 1fr;
    }
    """

    # 8.2.8 collects bindings from the CLASS __dict__ (the ChoiceScreen lesson, widgets/dialog.py):
    # priority so the dialog answers its keys, not whatever window it rides above.
    BINDINGS = [
        Binding("y", "review_yes", _("Apply"), priority=True),
        Binding("enter", "review_yes", _("Apply"), priority=True),
        Binding("n", "review_no", _("Cancel"), priority=True),
        Binding("escape", "review_no", _("Cancel"), priority=True),
    ]

    def __init__(self, headline: Text, note: str, lines: Sequence[str], *, confirm: bool = True) -> None:
        super().__init__()
        self._headline = headline
        self._note = note
        self._confirm = confirm
        body = Text()
        for line in lines[: SOURCE_INLINE_LINES * 2]:  # modal ceiling; the note states the cut
            colour = "green" if line.startswith("+") else "red" if line.startswith("-") else ""
            body.append(_safe(line) + "\n", style=colour)
        self._body = body

    def compose(self):
        hint = _("y/enter apply · n/esc cancel") if self._confirm else _("esc closes")
        yield Vertical(
            Static(self._headline),
            Static(Text(_word(self._note), style="dim")),
            VerticalScroll(Static(self._body), id="review-body"),
            Static(Text(hint, style="dim"), id="review-hint"),
            id="review-box",
        )

    def action_review_yes(self) -> None:
        if self._confirm:
            self.dismiss(True)

    def action_review_no(self) -> None:
        self.dismiss(False)


# -- the window body --------------------------------------------------------------------------------


class BashrcView(Vertical):
    """The BashRC Manager window: pick a preset, watch the preview, apply through the pipeline."""

    window_title = "BashRC Manager"

    DEFAULT_CSS = """
    BashrcView {
        padding: 0 1;
        height: 1fr;
    }
    BashrcView #status { height: 2; }
    BashrcView #cols { height: 1fr; }
    BashrcView #left { width: 28; min-width: 24; height: 1fr; }
    BashrcView #presets { height: 7; margin-bottom: 0; }
    BashrcView #preview { height: 2; }
    BashrcView #sample { height: 1; }
    BashrcView #actions { height: auto; }
    BashrcView #ops { height: auto; }
    BashrcView #actions Button, BashrcView #ops Button {
        /* BM1a: Textual's Button brings `border-top/bottom: tall` (two border rows) and a
           `min-width: 16` floor; a one-line box over those paints ▔▔/▁▁ glyphs and NO label,
           and 3x16 cannot fit the 28-cell left pane. Clear both: `height: 1` with no vertical
           border gives one real content line, and auto width (label + the class's 1-cell
           inset) keeps all three buttons whole. `!important` matches the ansi theme's
           `:active`/`:disabled` border rules, which would otherwise re-add two border rows
           mid-press. */
        margin-right: 1;
        padding: 0;
        height: 1;
        min-width: 0;
        border: none !important;
    }
    BashrcView #hints { height: 1; }
    BashrcView #right { width: 1fr; min-width: 16; height: 1fr; padding-left: 1; }
    BashrcView #source-label { height: 1; }
    BashrcView #srcscroll { height: 1fr; border: round $panel; }
    BashrcView #backup-label { height: 1; }
    BashrcView #backups { height: 6; }
    BashrcView.folded #right { display: none; }
    BashrcView.folded #left { width: 1fr; padding-left: 0; }
    BashrcView.short #preview, BashrcView.short #sample,
    BashrcView.short #hints, BashrcView.short #right { display: none; }
    BashrcView.short #left { width: 1fr; padding-left: 0; }
    BashrcView.short #presets { height: 6; }
    BashrcView.short #status { height: 1; }
    """

    #: App-local doors (editor f-family precedent; the module docstring carries the free-key
    #: measurement). Every action here also has its button twin in `#actions`.
    BINDINGS = [
        Binding("f7", "apply_preset", _("Apply preset")),
        Binding("ctrl+d", "remove_block", _("Remove block")),
        Binding("ctrl+l", "reload_file", _("Reload")),
        Binding("ctrl+y", "restore_backup", _("Restore backup")),
    ]

    def __init__(
        self,
        desktop: object = None,
        *,
        path: Optional[Path] = None,
        backups_dir: Optional[Path] = None,
    ) -> None:
        super().__init__()
        self._desktop = desktop
        # Test seams first, live defaults second: nothing here ever touches the REAL
        # ~/.bashrc unless no path was passed (BM1 non-goal 5 — tests use throwaway files).
        self._path = Path(path) if path is not None else bashrc.default_file()
        self._backups_dir = Path(backups_dir) if backups_dir is not None else None
        # Loaded state (facts the tests and the flows read; the view owns UI state only).
        self.text: Optional[str] = None
        self.snapshot: str = bashrc.MISSING_SNAPSHOT
        self.mode: Optional[int] = None
        self.reason: str = ""
        self.parsed: bashrc.Parse = bashrc.Parse()
        self.backups: tuple[bashrc.Backup, ...] = ()
        self.notes: list[str] = []  # every report handed to the notification route (§5)
        self.last_op: str = ""      # apply|remove|restore|reload|cancel|noop|refused — test seam
        self.checks: int = 0        # bash -n runs so far (the "did it go through the gate" pin)
        self._busy = False
        self._modal_open = False
        self._torn_down = False
        self._note = ""

    # -- composition --------------------------------------------------------------------------

    def compose(self):
        presets = OptionList(id="presets")
        for preset in bashrc.PRESETS:
            presets.add_option(Option(_word(preset.label)))
        yield Static(self._status_text(), id="status")
        yield Horizontal(
            Vertical(
                presets,
                Static("", id="preview"),
                Static("", id="sample"),
                Horizontal(
                    Button(_("Apply"), id="apply", variant="success"),
                    Button(_("Remove"), id="remove"),
                    Button(_("Reload"), id="reload"),
                    id="actions",
                ),
                Horizontal(
                    Button(_("Restore"), id="restore"),
                    Button(_("Details"), id="details"),
                    id="ops",
                ),
                Static(self._hints_line(), id="hints"),
                id="left",
            ),
            Vertical(
                Static(Text(_("(read-only) {file}").format(file=_word(str(self._path)))),
                       id="source-label"),
                VerticalScroll(Static("", id="source"), id="srcscroll"),
                Static(_("Backups (newest first)"), id="backup-label"),
                OptionList(id="backups"),
                id="right",
            ),
            id="cols",
        )

    @classmethod
    def hints(cls) -> tuple[tuple[str, str], ...]:
        """The DERIVED key rows: `BashrcView.BINDINGS` is the one list; nothing hand-typed.

        The Help app's "This window" tab reads the same class table through the same
        derivation, so this footer strip and the desktop's help cannot drift from the bindings
        (the post-P23 rule, applied inside one window).
        """
        return tuple(
            (actions.chord_display(binding.key), _safe(binding.description or ""))
            for binding in cls.BINDINGS
        )

    def _hints_line(self) -> Text:
        rows = " · ".join(f"[b]{_word(key)}[/b] {_word(what)}" for key, what in self.hints())
        return Text.from_markup(rows) if rows else Text("")

    # -- lifecycle -------------------------------------------------------------------------------

    def on_mount(self) -> None:
        with contextlib.suppress(Exception):  # pragma: no cover - mid-teardown mount races
            self.query_one("#presets", OptionList).focus()
        self.run_worker(self._reload(), exclusive=True, group="bashrc-io")

    def on_unmount(self) -> None:
        self._torn_down = True
        for worker in self.workers:
            worker.cancel()

    def on_resize(self, event) -> None:
        self._fold()

    def _fold(self) -> None:
        """The degradation ladder (module docstring): fold, do not clip."""
        if self._torn_down:
            return
        self.set_class(self.size.width < 56, "folded")
        self.set_class(self.size.height < 14, "short")

    # -- input plumbing: every action has a button twin (mouse) and a key (BINDINGS above) ------

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button = event.button.id
        if button == "apply":
            self.action_apply_preset()
        elif button == "remove":
            self.action_remove_block()
        elif button == "reload":
            self.action_reload_file()
        elif button == "restore":
            self.action_restore_backup()
        elif button == "details":
            self._open_details()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "presets":
            self._render_preview()  # selecting a row previews it; applying is the button/f7's job
        elif event.option_list.id == "backups":
            self.action_restore_backup()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id == "presets":
            self._render_preview()

    # -- actions ----------------------------------------------------------------------------------

    def action_reload_file(self) -> None:
        if self._busy:
            self._note = _("Busy — one operation at a time.")
            self._paint()
            return
        self.run_worker(self._reload(), exclusive=True, group="bashrc-io")

    def action_apply_preset(self) -> None:
        preset = self._selected_preset()
        if preset is None:
            self._note = _("Pick a preset first.")
            self._paint()
            return
        self._start(self._apply(preset.id))

    def action_remove_block(self) -> None:
        self._start(self._remove())

    def action_restore_backup(self) -> None:
        selected = self._selected_backup()
        if selected is not None:
            self._start(self._restore(selected))
            return
        if not self.backups:
            self._note = _("No backups yet — nhsd writes one before every change.")
            self._paint()
            return
        # Nothing highlighted (folded list, or fresh focus): the dialog family answers the
        # pick — mouse and enter, never a digit-only door.
        options = [
            (backup.name, str(index + 1), f"{_backup_when(backup.name)} · {human_bytes(backup.size)}")
            for index, backup in enumerate(self.backups[:9])
        ]
        more = "" if len(self.backups) <= 9 else _("(9 of {n} newest listed)").format(n=len(self.backups))
        self._start(
            self._restore_chosen(_("Restore backup"), _("Which backup to restore?") + more, options)
        )

    # -- the flows (plan -> bash -n -> diff -> confirm -> re-check -> backup -> swap) --------------

    def _start(self, coro) -> None:
        if self._busy or self._modal_open:
            coro.close()
            self._note = _("Busy — one operation at a time.")
            self._paint()
            return
        self._busy = True
        self.run_worker(self._guard(coro), exclusive=True, group="bashrc-io")

    async def _guard(self, coro):
        try:
            return await coro
        finally:
            self._busy = False
            if not self._torn_down:
                self._paint()

    async def _load_state(self) -> None:
        """Fresh facts off disk. Hashing and parsing run in a thread — §8 names both."""
        loaded = await asyncio.to_thread(bashrc.load_file, self._path)
        backups = await asyncio.to_thread(
            bashrc.list_backups, self._backups_dir if self._backups_dir else bashrc.backups_dir()
        )
        self.text = loaded.text
        self.snapshot = loaded.snapshot
        self.mode = loaded.mode
        self.reason = loaded.reason
        self.parsed = (
            await asyncio.to_thread(bashrc.parse_file, loaded.text or "")
            if loaded.ok
            else bashrc.Parse()
        )
        self.backups = backups

    async def _reload(self) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            await self._load_state()
            self.last_op = "reload"
        finally:
            self._busy = False
            if not self._torn_down:
                self._paint()

    def _load_refusal(self) -> bool:
        """A file that exists but refused to load is NOT the same as no file (§9: never clobber).

        `self.text` is None in both cases; acting on None as "absent" would walk straight into
        the create path and replace an unreadable file blind. Every flow checks this first.
        """
        if self.reason:
            self._note = _REFUSALS.get(self.reason, REFUSAL_UNREADABLE)
            self.last_op = "refused"
            self._report(self._note, severity="warning")
            return True
        return False

    async def _apply(self, preset_id: str) -> None:
        if self._load_refusal():
            return
        plan = await asyncio.to_thread(bashrc.plan_apply, self.text, preset_id)
        if not plan.ok:
            self._refuse(plan)
            return
        if plan.action == "noop":
            self._note = _("That preset is already applied — the file is byte-identical.")
            self.last_op = "noop"
            return
        headline = Text.from_markup(
            "[b]" + _word(_("Apply preset {preset} to the managed block").format(preset=preset_id)) + "[/b]"
        )
        await self._confirm_and_write(plan, headline)

    async def _remove(self) -> None:
        if self._load_refusal():
            return
        plan = await asyncio.to_thread(bashrc.plan_remove, self.text)
        if not plan.ok:
            self._refuse(plan)
            return
        headline = Text.from_markup(
            "[b]" + _word(_("Remove the nhsd block from this file")) + "[/b]"
        )
        await self._confirm_and_write(plan, headline)

    async def _restore(self, backup: bashrc.Backup) -> None:
        if self._load_refusal():
            return
        snapshot = self.snapshot  # what write_file must still see on disk (stale -> refuses)
        text = self.text
        loaded = await asyncio.to_thread(bashrc.load_file, self._path)  # freshest facts for the diff
        if loaded.ok:
            snapshot, text = loaded.snapshot, loaded.text
        candidate = await asyncio.to_thread(bashrc.load_file, backup.path)
        if not candidate.ok or candidate.text is None:
            self._note = _REFUSALS.get(candidate.reason, REFUSAL_UNREADABLE)
            self.last_op = "refused"
            return
        headline = Text.from_markup(
            "[b]" + _word(_("Restore this backup over the current file")) + "[/b] · "
            + _word(_backup_when(backup.name))
        )
        # The same gate as an apply: a backup is a candidate file too — one broken copy out of
        # ten must not become the user's new login without even a parse check.
        plan = bashrc.Plan(True, "restore", candidate.text, "", (), snapshot, bashrc.PROMPT_BLOCK)
        await self._confirm_and_write(plan, headline, restore_from=backup, current=text)

    async def _restore_chosen(self, title: str, question: str, options) -> None:
        self._modal_open = True
        try:
            answer = await self.app.push_screen_wait(ChoiceScreen(title, question, options))
        finally:
            self._modal_open = False
        if self._torn_down:
            return
        if answer is None:
            self._note = _("Cancelled — nothing was changed.")
            self.last_op = "cancel"
            return
        for backup in self.backups:
            if backup.name == answer:
                await self._restore(backup)
                return

    async def _confirm_and_write(
        self,
        plan: bashrc.Plan,
        headline: Text,
        *,
        restore_from: Optional[bashrc.Backup] = None,
        current: Optional[str] = None,
    ) -> None:
        candidate = plan.candidate
        assert candidate is not None  # every caller passes an ok plan with a candidate
        passed, detail = await self._syntax_pass(candidate)
        if not passed:
            self._note = detail or _("The syntax check could not run — your file is untouched.")
            self.last_op = "refused"
            self._report(_("The syntax check refused the change — your file is untouched."),
                         severity="warning")
            return
        base = current if current is not None else self.text
        diff = await asyncio.to_thread(bashrc.diff_lines, base, candidate)
        note = _("bash -n passed — the file itself is never executed.")
        self._modal_open = True
        try:
            approved = await self.app.push_screen_wait(
                ScrollReviewScreen(headline, note, diff)
            )
        finally:
            self._modal_open = False
        if self._torn_down:
            return
        if not approved:
            self._note = _("Cancelled — nothing was changed.")
            self.last_op = "cancel"
            return
        if restore_from is not None:
            result = await asyncio.to_thread(
                bashrc.restore_backup, restore_from.path, plan.snapshot, self._path,
                backup_dir=self._backups_dir,
            )
        else:
            result = await asyncio.to_thread(
                bashrc.write_file, candidate, plan.snapshot, self._path,
                backup_dir=self._backups_dir, preserve_mode=self.mode,
            )
        if not result.ok:
            self._note = _REFUSALS.get(result.reason, REFUSAL_WRITE)
            self.last_op = "refused"
            return
        await self._load_state()
        self.last_op = plan.action
        if result.backup is not None:
            self._note = _("Applied — previous file backed up as {name}.").format(name=result.backup.name)
        else:
            self._note = (_("Created {path} with only the nhsd block.").format(path=self._path.name)
                          if plan.action == "create"
                          else _("Applied — no previous copy existed to back up."))

    async def _syntax_pass(self, candidate: str) -> tuple[bool, str]:
        """Run `bash -n` on the candidate COPY through the launcher (§5: one process parent).

        Returns (ok, verbatim detail). Every failure direction — no state dir, no launcher,
        temp write refused, bash missing, child stalled, non-zero exit — is a named refusal
        and the caller writes nothing; the user's real file is never in play here, only a
        temp copy outside the repo (§: `bash -n` parses, never executes). The `finally` is the
        editor spellcheck discipline: shielded kill of a live child and removal of the temp
        on every exit path, cancellation included (§8: a check that died leaves no litter).
        """
        launcher = getattr(self._desktop, "launcher", None) if self._desktop is not None else None
        if launcher is None:
            return False, _("No launcher on this desktop — the syntax check cannot run. Nothing was changed.")
        directory = await asyncio.to_thread(bashrc.check_dir)
        if directory is None:
            return False, _("No usable state directory for the syntax-check temp file — nothing was changed.")
        temp = await asyncio.to_thread(bashrc.write_check_file, candidate, directory)
        if temp is None:
            return False, _("The syntax-check temp file could not be written — nothing was changed.")
        launch = None
        try:
            self.checks += 1
            launch = await launcher.launch(bashrc.syntax_argv(temp), title="bashrc check")
            if launch.watch is None:  # never started: bash absent or unrunnable — verbatim reason
                return False, (
                    _("The syntax check could not run ({error}) — your file is untouched.").format(
                        error=_safe(launch.error or _("failed to start")))
                )
            if not await launcher.await_exit(launch, timeout=CHECK_TIMEOUT_SECONDS):
                await launcher.kill(launch)
                return False, _("The syntax check timed out — your file is untouched.")
            if launch.exit_code not in (0, None):
                lines = [_safe(line) for line in launch.stderr]
                detail = "\n".join(lines).strip() or _safe(launch.exit_text)
                return False, (
                    _("bash -n refused the candidate — your file is untouched.\n{detail}").format(
                        detail=detail[: 80 * 10])
                )
            return True, ""
        finally:
            if launch is not None and getattr(launch, "alive", False):
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.shield(launcher.kill(launch))
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(asyncio.to_thread(bashrc.remove_check_file, temp))

    # -- rendering -------------------------------------------------------------------------------

    def _selected_preset(self) -> Optional[bashrc.Preset]:
        try:
            list_view = self.query_one("#presets", OptionList)
        except Exception:
            return None
        index = list_view.highlighted
        if index is None:
            # 8.2.8 API: `highlighted` is the reactive (there is no `highlight` to set — an
            # assignment to the wrong name silently creates an instance attribute and the
            # list never moves).
            index = self._active_preset_index()
            list_view.highlighted = index
        if 0 <= index < len(bashrc.PRESETS):
            return bashrc.PRESETS[index]
        return None

    def _active_preset_index(self) -> int:
        """Which preset the intact block was written from — read back from our own body line."""
        block = self.parsed.block(bashrc.PROMPT_BLOCK)
        if block is not None and block.intact:
            for index, preset in enumerate(bashrc.PRESETS):
                if block.body and f"preset: {preset.id} " in block.body[0]:
                    return index
        return 0

    def _selected_backup(self) -> Optional[bashrc.Backup]:
        try:
            list_view = self.query_one("#backups", OptionList)
        except Exception:
            return None
        index = list_view.highlighted
        if list_view.display and index is not None and 0 <= index < len(self.backups):
            return self.backups[index]
        return None

    def _sample_host(self) -> str:
        system = getattr(self._desktop, "system", None)
        return getattr(system, "hostname", "") or "host"

    def _sample_user(self) -> str:
        return os.environ.get("USER") or os.environ.get("LOGNAME") or self._path.parent.name or "user"

    def _render_preview(self) -> None:
        preset = self._selected_preset()
        if preset is None:
            return
        segments = bashrc.preview_segments(
            preset.template, user=self._sample_user(), host=self._sample_host(), cwd="~/projects"
        )
        preview = Text()
        for style, chunk in segments:
            preview.append(chunk.replace("\n", " ⏎ ") if "\n" in chunk else chunk, style=style)
        try:
            self.query_one("#preview", Static).update(preview)
            self.query_one("#sample", Static).update(Text.from_markup(
                "[dim]" + _word(_("sample: user {user} · host {host} · path ~/projects")).format(
                    user=_safe(self._sample_user()), host=_safe(self._sample_host())) + "[/dim]"
            ))
        except Exception:  # pragma: no cover - pre-mount / torn frames are not faults
            pass

    def _open_details(self) -> None:
        """The read-only whole-file door — also the folded source pane's replacement."""
        body = [_safe(line) for line in (self.text or "").splitlines()[: SOURCE_INLINE_LINES * 2]]
        if not self.text:
            body = [_REFUSALS.get(self.reason, REFUSAL_UNREADABLE) if self.reason
                    else _("(no file yet)")]
        findings = [f"{finding.kind} · line {finding.line} · {_safe(finding.detail)}"
                    for finding in self.parsed.findings]
        head = Text.from_markup(
            "[b]" + _word(_("Your {file} — nhsd never rewrites lines outside its block").format(
                file=self._path.name)) + "[/b]"
        )
        note = ""
        if findings:
            note = _("findings: {kinds}").format(kinds=", ".join(
                f"{finding.kind}@{finding.line}" for finding in findings[:6]))
        lines = (["— findings (report only, nothing is auto-fixed) —", *findings, ""]
                 if findings else []) + body
        self._start(self._show(head, note, lines))

    async def _show(self, head: Text, note: str, lines: Sequence[str]) -> None:
        self._modal_open = True
        try:
            await self.app.push_screen_wait(ScrollReviewScreen(head, note, lines, confirm=False))
        finally:
            self._modal_open = False
        self.last_op = "details"

    # -- the status/paint layer ---------------------------------------------------------------------

    def _status_text(self) -> Text:
        status = Text()
        if self._busy:
            status.append(_("working…"), style="bold")
            return status
        if self.reason:
            status.append(_REFUSALS.get(self.reason, REFUSAL_UNREADABLE), style="bold red")
            return status
        state = bashrc.plan_status(self.text)
        status.append(f"{self._path.name}: ", style="dim")
        status.append(STATUS_LABELS.get(state, state),
                      style="bold red" if state in ("edited", "ambiguous", "hand-authored") else "")
        if self.parsed.blocked:
            kinds = ", ".join(f"{finding.kind}@{finding.line}" for finding in self.parsed.findings[:3])
            status.append(_(" · malformed: {kinds}").format(kinds=_safe(kinds)), style="yellow")
        if self._note:
            status.append("\n" + _safe(self._note), style="cyan")
        return status

    def _paint(self) -> None:
        """Push state to the widgets. Every path that mutates facts ends here; widgets diff."""
        if self._torn_down:
            return
        try:
            self.query_one("#status", Static).update(self._status_text())
            self._render_backups()
            self._render_preview()
            source = self.query_one("#source", Static)
            if self.text is None:
                message = _REFUSALS.get(self.reason, _("The file could not be read.")) if self.reason \
                    else _("(no file yet)")
                source.update(Text(_safe(message), style="dim"))
            else:
                lines = [_safe(line) for line in self.text.splitlines()]
                cut = lines[:SOURCE_INLINE_LINES]
                if len(lines) > len(cut):
                    cut.append(_("… {n} more lines (Details shows the whole file)").format(
                        n=len(lines) - len(cut)))
                source.update(Text("\n".join(cut)))
            self.query_one("#hints", Static).update(self._hints_line())
        except Exception as error:  # noqa: BLE001 - a lost frame must never raise at the user (§6)
            LOG.debug("bashrc repaint degraded: %s", error)
        self._fold()

    def _render_backups(self) -> None:
        try:
            list_view = self.query_one("#backups", OptionList)
        except Exception:
            return
        list_view.clear_options()  # 8.2.8: the method is clear_options(), there is no clear()
        for backup in self.backups:
            list_view.add_option(Option(_word(f"{_backup_when(backup.name)} · {human_bytes(backup.size)}")))

    # -- reporting (§5: the notification route; the history keeps it) ------------------------------

    def _refuse(self, plan: bashrc.Plan) -> None:
        message = _REFUSALS.get(plan.reason, _("nhsd refused this change. Nothing was changed."))
        if plan.reason == bashrc.REASON_BLOCKED_FILE and plan.findings:
            kinds = ", ".join(f"{finding.kind}@{finding.line}" for finding in plan.findings[:4])
            message = f"{message} ({_safe(kinds)})"
        self._note = message
        self.last_op = "refused"
        self._report(message, severity="warning")

    def _report(self, message: str, *, severity: str = "info") -> None:
        self.notes.append(message)
        poster = getattr(self._desktop, "post_exit", None)
        if callable(poster):
            poster(message, title=_("BashRC Manager"), severity=severity, source="bashrc")
            return
        with contextlib.suppress(Exception):  # standalone mounts keep the note, not a crash
            self.app.notify(message, title=_("BashRC Manager"),
                            severity="warning" if severity == "warning" else "information",
                            markup=False)


__all__ = ["BashrcView", "ScrollReviewScreen", "SOURCE_INLINE_LINES", "CHECK_TIMEOUT_SECONDS"]
