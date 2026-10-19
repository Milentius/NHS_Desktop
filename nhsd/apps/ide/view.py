"""The NHS IDE window — a tree, a text area, and one bar of buttons (post-P23 enhancement).

The lightweight, terminal-native IDE the desktop was asked for after P23: `DirectoryTree` beside
a `TextArea`, with a double-height header bar carrying **New · Open · Save · Close** and nothing
else. Deliberately small (§14's "smallest thing that is discoverable" applied to scope): no LSP,
no integrated terminal, no project model, no refactoring. What it *does* borrow is the whole
existing architecture, unchanged:

* **One door to disk** (§1/§5/§9): every read goes through `FileService.read_document` and every
  write through `save_document` — the same bounded, strict-UTF-8, atomic, §9-confined doors the
  Editor uses. The tree is the framework's own widget and may *show* directories (it is rooted at
  the service boundary, so what it can name is exactly what the service can write), but no file
  content reaches disk or screen except through the service calls below.
* **I/O never on the loop** (§8): reads and writes run in workers, and the document hand-over to
  `TextArea` is chunked — the P6 measurement that made the Editor feed 128 KB per hop applies
  here in the same shape (the service's cap allows buffers big enough to stall the loop on one
  `load_text` call), so opening a large file stays responsive.
* **A dirty buffer is never silently lost** (§6, the P6 promise restated for this window): the
  close path runs through `close_requested()`, which the workspace consults on *every* close door
  (the bar's Close button, `ctrl+w`, the title-bar `x`, the taskbar), and New/Open over a dirty
  buffer ask the same three-way question through the existing `ChoiceScreen`. A save asked first
  then resumes the interrupted action; a *failed* save abandons it (§11 P14's rule).
* **Language is a declaration, not a dependency** (§10): the suffix table below sets
  `TextArea.language` for Python, Lua, Bash, C and C++ — Textual keeps the string and highlights
  when a tree-sitter grammar is present; this desktop ships exactly two dependencies, so today
  the status line names the language and the editing stays plain. No grammar is invented,
  vendored, or fetched here.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Optional, Union

from rich.markup import escape
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DirectoryTree, Static, TextArea

from nhsd.services.files import DocumentSave, FileService
from nhsd.services.notify import Severity
from nhsd.util.i18n import _
from nhsd.util.text import strip_control
from nhsd.widgets.dialog import ChoiceScreen, PromptScreen

#: Bytes of document handed to the `TextArea` per worker hop — the Editor's measured figure
#: (§11 P6: one `load_text` on the gate file costs seconds of dead loop; chunked hops keep every
#: stall inside Textual's own slow boundary). Copied as a constant, not imported across apps (§2).
FEED_CHUNK_BYTES = 128 * 1024

#: The five languages this IDE names, keyed by lower-cased suffix. `TextArea.language` stores
#: whatever string it is handed; highlighting engages when the matching tree-sitter grammar
#: exists (§10: it does not ship here, and nothing in this file cares either way).
LANGUAGE_BY_SUFFIX = {
    ".py": "python",
    ".lua": "lua",
    ".sh": "bash",
    ".bash": "bash",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
}

#: One dirty marker, one colour, in every window (§14: colour is never the only cue).
DIRTY_MARK = "[red]● " + _("modified") + "[/red]"
CLEAN_MARK = "[green]○ " + _("saved") + "[/green]"

#: The three-way answer every interrupted action accepts (the Editor's shape, §11 P6/P14).
KEEP_CHOICES: tuple[tuple[str, str, str], ...] = (
    ("save", "s", _("Save first")),
    ("discard", "d", _("Discard")),
    ("cancel", "c", _("Cancel")),
)


def language_for(path: Path) -> Optional[str]:
    """The declared language of one file name, or `None` for plain text. Pure, no I/O."""
    return LANGUAGE_BY_SUFFIX.get(path.suffix.lower())


class IdeView(Vertical):
    """The IDE window body: bar on top, tree left, editor right."""

    window_title = _("NHS IDE")

    DEFAULT_CSS = """
    IdeView {
        width: 1fr;
        height: 1fr;
    }
    IdeView > #ide-bar {
        height: 2;
        padding: 0 1;
        background: $panel;
        color: $text;
    }
    IdeView > #ide-bar > #ide-title {
        width: 1fr;
        height: 1;
    }
    IdeView > #ide-bar > Button {
        /* Textual's stock Button carries `width: auto; min-width: 16` (measured): four of them
           plus the `1fr` title overflow a 64-cell frame and clip the last button off the window
           (caught at 80×24). Zeroing the floor lets each chip take its label's width. And the
           `tall` border + line-pad need three rows this two-row bar cannot give — measured, the
           label rendered as nothing but its top border — so these buttons are styled as the
           house's own flat chips (the `StartButton`/`SessionButton` shape: no border, `$boost`
           on hover), same click semantics, one honest row. */
        width: auto;
        min-width: 0;
        height: 1;
        padding: 0 1;
        margin: 0 1;
        border: none;
        background: $panel;
        color: $text;
    }
    IdeView > #ide-bar > Button:hover {
        background: $boost;
    }
    IdeView > #ide-bar > Button:focus {
        text-style: bold;
    }
    IdeView > #ide-body {
        width: 1fr;
        height: 1fr;
    }
    IdeView > #ide-body > DirectoryTree {
        width: 26;
        height: 1fr;
        border: round $primary;
    }
    #ide-edit {
        width: 1fr;
        height: 1fr;
    }
    #ide-edit > TextArea {
        width: 1fr;
        height: 1fr;
    }
    #ide-edit > #ide-status {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    IdeView.dirty > #ide-status {
        text-style: bold;
    }
    """

    # `ctrl+w` is the WM's close key, and `TextArea` binds the same chord to cut-word-left — the
    # priority binding on the view wins the focused child exactly like the Editor's does (§0 P6
    # measurement, restated here because the same trap is live). Everything else in this window is
    # a button or a tree key: no new desktop chords (§14: the keyboard is a confirmed surface).
    BINDINGS = [
        Binding("ctrl+w", "close_request", _("Close"), priority=True),
    ]

    def __init__(self, service: FileService, *, desktop: object = None) -> None:
        super().__init__()
        self._service = service
        self._desktop = desktop
        # The facts tests and the close path read (§1: the view owns UI state, never disk state).
        self.path: Optional[Path] = None
        self.dirty = False
        self.opens = 0
        self.saves: list[DocumentSave] = []
        self.notes: list[str] = []
        self._loading = False
        self._feed_pending = 0  # `Changed` messages our own feed operations still owe the handler
        self._allow_close = False
        self._note: Optional[str] = None
        self._torn_down = False  # §0 P4 addendum: `is_mounted` is not a teardown guard
        # The interrupted-action state machine (§11 P14's shape, three facts): the name New was
        # given, the Open waiting on a keep/discard answer, and which action a finished save runs.
        self._pending_name: Optional[Path] = None
        self._external_open: Optional[Path] = None
        self._after_save: Optional[str] = None
        # Constructor children (the `#start-box > Static` lesson): the `>` selectors match and
        # the workspace/tests can reach every section before the first frame.
        self.bar = Horizontal(
            Static(f"[b]{escape(self.window_title)}[/b]", id="ide-title"),
            Button(_("New"), id="ide-new"),
            Button(_("Open"), id="ide-open"),
            Button(_("Save"), id="ide-save"),
            Button(_("Close"), id="ide-close"),
            id="ide-bar",
        )
        self.file_tree = DirectoryTree(service.boundary, id="ide-tree")
        self.area = TextArea("", show_line_numbers=True, id="ide-area")
        self.status = Static(self._status_text(), id="ide-status")
        self.edit = Vertical(self.area, self.status, id="ide-edit")
        self.body = Horizontal(self.file_tree, self.edit, id="ide-body")

    def compose(self):
        yield self.bar
        yield self.body

    def on_mount(self) -> None:
        self._paint_status()

    def on_unmount(self) -> None:
        self._torn_down = True
        for worker in self.workers:
            worker.cancel()

    def initial_focus(self) -> Optional[TextArea]:
        """The window's keyboard belongs to the text (§4 `Window.focus_content`, the Editor's rule)."""
        return self.area

    # -- the bar ----------------------------------------------------------------------

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """One handler for four buttons (§1: the bar reports, this view decides)."""
        action = {
            "ide-new": self.action_new,
            "ide-open": self.action_open,
            "ide-save": self.action_save,
            "ide-close": self.action_close_request,
        }.get(event.button.id)
        if action is not None:
            action()

    # -- status -----------------------------------------------------------------------

    def buffer_name(self) -> str:
        # NOT `_name`: `Widget._name` is a Textual internal (the Editor's §0 P1 note applies).
        return self._service.display_path(self.path) if self.path is not None else _("New file")

    def _status_text(self) -> str:
        lines = self.area.document.line_count if self.area is not None else 1
        mark = DIRTY_MARK if self.dirty else (CLEAN_MARK if self.path is not None or self.opens else "")
        language = _("plain text") if self.area is None or not self.area.language \
            else str(self.area.language)
        note = f" [yellow]{escape(self._note)}[/yellow]" if self._note else ""
        return (f"[b]{escape(self.buffer_name())}[/b]  {mark}  "
                f"[dim]{escape(language)} · {lines} lines[/dim]{note}")

    def _paint_status(self) -> None:
        if self._torn_down:
            return
        self.status.update(self._status_text())

    def _mark_dirty(self) -> None:
        if not self.dirty:
            self.dirty = True
            self.set_class(True, "dirty")
            self._paint_status()

    def _mark_clean(self) -> None:
        self.dirty = False
        self._allow_close = False
        self.set_class(False, "dirty")

    def on_text_area_changed(self, event) -> None:
        if self._feed_pending:
            # This `Changed` is one our own feed operations posted (counted exactly, one per
            # `load_text`/`insert`) — not a user edit. A counter, not a flag: the feed's messages
            # are queued on the text area's pump and bubble to this view's pump asynchronously,
            # so no inline flag flip can promise to still be set when they dispatch (the §11 P6
            # editor hits the same race; this view closes it by counting instead).
            self._feed_pending -= 1
            return
        self._mark_dirty()

    # -- open (via the tree, via the bar) ---------------------------------------------

    def action_open(self) -> None:
        """The bar's Open hands the keyboard to the tree — selecting a file *is* the dialog."""
        self.file_tree.focus()
        self._note = _("pick a file in the tree (enter opens)")
        self._paint_status()

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected) -> None:
        self.open_path(event.path)

    def open_path(self, target: Union[Path, str]) -> None:
        """Open a tree selection, asking first if the buffer holds unsaved work (§6)."""
        path = Path(str(target))
        if not self.dirty:
            self._run_open(path)
            return
        if self._external_open is not None or isinstance(self.app.screen, ChoiceScreen):
            self._report(_("answer the open's unsaved-changes dialog first"), severity="warning",
                         title=_("IDE Open"))
            return
        self._external_open = path
        self._after_save = None
        self.app.push_screen(
            ChoiceScreen(
                _("Unsaved changes"),
                _("Open {name}? {buffer} has changes that are not saved.").format(
                    name=path.name, buffer=self.buffer_name()
                ),
                KEEP_CHOICES,
            ),
            self._open_choice,
        )

    def _open_choice(self, value: Optional[str]) -> None:
        path = self._external_open
        if value == "save":
            self._after_save = "open"  # `_external_open` stays; the save worker consumes it
            self.action_save()
            return
        self._external_open = None
        if value == "discard" and path is not None:
            self._mark_clean()  # the user just chose to lose these bytes — for *this* open
            self._note = None
            self._run_open(path)
            return
        if path is not None:  # cancel or esc: say what happened, keep everything
            self._report(_("{name}: not opened — this buffer keeps its unsaved changes").format(
                name=path.name), severity="info", title=_("IDE Open"))

    def _run_open(self, path: Path) -> None:
        self.run_worker(self._open_worker(path), exclusive=True, group="ide-io")

    async def _open_worker(self, target: Path) -> None:
        read = await asyncio.to_thread(self._service.read_document, target)
        if self._torn_down:
            return  # pragma: no cover - the window closed mid-read
        if read.error is not None:
            self._note = strip_control(read.error)
            self._report(read.error, severity="warning", title=_("IDE Open"))
            self._paint_status()
            return
        self._loading = True
        await self._load_into_area(read.text)
        self.path = self._service.expand(target)
        # A declaration, kept for a grammar that may or may not exist (§10): no error path, ever.
        self.area.language = language_for(self.path)
        # The feed's `Changed` messages are still in flight when the worker returns — the
        # counted guard in `on_text_area_changed` absorbs them, so the clean mark here is safe
        # to apply inline (§11 P6's flag race, closed by counting instead of hoping in ordering).
        self._loading = False
        self._mark_clean()
        self._note = None
        self.opens += 1
        self._paint_status()

    async def _load_into_area(self, text: str) -> None:
        """Chunk the document build so no single hop blocks the loop (§8, §11 P6's measurement).

        Each `load_text`/`insert` posts exactly one `Changed` (8.2.8, `_text_area.py:1214/1701);
        `_feed_pending` counts them so the view's handler can absorb its own noise without
        trusting any queue ordering.
        """
        self._feed_pending += 1
        self.area.load_text("")
        for start in range(0, len(text), FEED_CHUNK_BYTES):
            self._feed_pending += 1
            self.area.insert(text[start:start + FEED_CHUNK_BYTES], location=self.area.document.end,
                             maintain_selection_offset=False)
            await asyncio.sleep(0)
        self.area.history.clear()  # a load is not undoable "unsaved edits" (the Editor's rule)
        self.area.move_cursor((0, 0))

    # -- new ---------------------------------------------------------------------------

    def action_new(self) -> None:
        """Clear for a new file — keep/discard first if dirty, then the name to save under."""
        if isinstance(self.app.screen, (PromptScreen, ChoiceScreen)):
            return
        if self.dirty:
            self.app.push_screen(
                ChoiceScreen(
                    _("Unsaved changes"),
                    _("Start a new file? {buffer} has changes that are not saved.").format(
                        buffer=self.buffer_name()),
                    KEEP_CHOICES,
                ),
                self._new_choice,
            )
            return
        self._ask_new_name()

    def _new_choice(self, value: Optional[str]) -> None:
        if value == "save":
            self._after_save = "new"
            self.action_save()
            return
        if value == "discard":
            self._mark_clean()
            self._ask_new_name()
            return
        # Cancel/esc: nothing cleared, nothing lost (§6: every answer is allowed to end it).

    def _ask_new_name(self) -> None:
        self.app.push_screen(
            PromptScreen(
                _("New file"),
                _("Name the file this buffer will save under — from {root} down. Escape "
                  "starts unnamed and asks at save time.").format(
                    root=self._service.display_path(self._service.boundary)),
                hint=_("enter starts the buffer · esc starts unnamed"),
            ),
            self._prompt_new_name,
        )

    def _prompt_new_name(self, text: str) -> None:
        # Esc answers "" — the buffer starts unnamed, and `action_save` asks for the name then.
        # A named start promises only *where save will write*; the service's §9 confine is what
        # decides whether that place exists to be written at all.
        self._pending_name = Path(text.strip()) if text.strip() else None
        self._loading = True  # the clear must not read as a user edit (§6 dirty honesty)
        self._feed_pending += 1  # `load_text("")` posts exactly one `Changed` to absorb
        self.area.load_text("")
        self.area.history.clear()
        self.area.language = None
        self._loading = False
        self.path = None
        self._mark_clean()
        self._note = _("new file — not created until you save")
        self._paint_status()

    # -- save ---------------------------------------------------------------------------

    def action_save(self) -> None:
        if self._loading:
            self._report(_("Still loading — saving now would write a partial buffer"),
                         severity="warning", title=_("IDE Save"))
            return
        if self.path is None:
            if self._pending_name is not None:
                self.save_to(self._pending_name)
                return
            self._ask_save_name()  # an unnamed buffer has no target; asking is the only honest save
            return
        self.save_to(self.path)

    def _ask_save_name(self) -> None:
        if isinstance(self.app.screen, PromptScreen):
            return
        self.app.push_screen(
            PromptScreen(
                _("Save as"),
                _("From {root} down; the folder must exist.").format(
                    root=self._service.display_path(self._service.boundary)),
                placeholder=str(self._pending_name) if self._pending_name is not None else "",
                hint=_("enter saves · esc cancels"),
            ),
            self._prompt_save_name,
        )

    def _prompt_save_name(self, text: str) -> None:
        if not text.strip():
            self._after_save = None  # a cancelled save must not strand the interrupted action
            return
        self.save_to(Path(text.strip()))

    def save_to(self, target: Union[Path, str]) -> None:
        self.run_worker(self._save_worker(Path(str(target))), exclusive=True, group="ide-io")

    async def _save_worker(self, target: Path) -> None:
        text = self.area.text
        result = await asyncio.to_thread(self._service.save_document, target, text)
        self.saves.append(result)
        if self._torn_down:
            return  # pragma: no cover - the window closed while the write ran
        if not result.ok:
            # A failed save says so; the buffer stays dirty and nothing continues (§11 P6/P14).
            self._after_save = None
            self._note = _("save failed")
            self._report(result.error or result.reason, severity="error", title=_("IDE Save"))
            self._paint_status()
            return
        self.path = result.path
        self._pending_name = None
        self.area.language = language_for(result.path)
        self._mark_clean()
        self._note = _("saved {time}").format(time=time.strftime("%H:%M:%S"))
        self._paint_status()
        resume, self._after_save = self._after_save, None
        if resume == "open" and self._external_open is not None:
            path = self._external_open
            self._external_open = None
            self._run_open(path)
        elif resume == "new":
            self._ask_new_name()
        elif resume == "close":
            self._permit_close()

    # -- close (§1: every door runs through the window's own message) --------------------

    def action_close_request(self) -> None:
        """The bar's Close — into `close_requested()`, the same single path as `ctrl+w`/the `x`."""
        if not self.close_requested():
            self._permit_close_now()

    def close_requested(self) -> bool:
        """Hook consulted by `WorkspaceScreen` before *any* close runs: True means intercepted.

        The Editor's §11 P6 promise, restated for this window: a dirty buffer is never lost
        quietly, a failed save leaves the window standing, and Cancel changes nothing. Clean
        buffers and already-permitted closes return False — the ordinary path, untouched."""
        if self._allow_close or not self.dirty:
            return False
        if isinstance(self.app.screen, ChoiceScreen):
            return True  # a second close gesture while the dialog is up does nothing
        self.app.push_screen(
            ChoiceScreen(
                _("Unsaved changes"),
                _("{buffer} has changes that are not saved.").format(buffer=self.buffer_name()),
                KEEP_CHOICES,
            ),
            self._close_choice,
        )
        return True

    def _close_choice(self, value: Optional[str]) -> None:
        if value == "save":
            self._after_save = "close"
            self.action_save()
            return
        if value == "discard":
            self._permit_close()
            return
        # Cancel/esc: the window stays exactly as it was.

    def _permit_close(self) -> None:
        """Permit, then post through the window's own close message — the one path (§1)."""
        self._allow_close = True
        self._permit_close_now()

    def _permit_close_now(self) -> None:
        window = self._window()
        if window is not None:
            self.post_message(window.CloseRequested(window))

    def _window(self):
        from nhsd.wm.window import Window  # local: the apps layer must not import the WM at scale

        return next((node for node in self.ancestors if isinstance(node, Window)), None)

    # -- reporting (§5/§9: the notification service is the user's channel) ----------------

    def _report(self, message: str, *, severity: str = "info", title: str = _("IDE")) -> None:
        level = Severity.coerce(severity)
        self.notes.append(strip_control(message))
        if self._desktop is not None:
            self._desktop.post_exit(strip_control(message), title=title, severity=level,
                                    source="ide")
            return
        self.app.notify(strip_control(message), title=title,
                        severity={"info": "information", "warning": "warning",
                                  "error": "error"}[level.value],
                        markup=False)

    # -- the public facts tests read -----------------------------------------------------

    def status_text(self) -> str:
        """The current status line as markup — public because the dirty indication is a contract."""
        return self._status_text()


__all__ = ["FEED_CHUNK_BYTES", "LANGUAGE_BY_SUFFIX", "IdeView", "language_for"]
