"""The editor window (§11 P6: open/edit/save, dirty flag, atomic save, unsaved-changes prompt).

Rules this file exists to satisfy, each with its mechanism named:

* **I/O is never on the event loop** (§8): reads and writes go through `FileService` inside
  `asyncio.to_thread` hops from a worker. The *document* side of opening — handing a big string to
  `TextArea` — is chunked, because Textual 8.2.8's document build is O(document) per call and the
  §11 P6 gate is a 5 MB file staying responsive; feeding 256 KB at a time with `await`s between
  chunks keeps every single stall small and lets the loop paint, take keys and run timers mid-load.
* **Saving is atomic** (§6/§11 P6): `save_document` writes a temp file in the destination directory,
  fsyncs it, takes the original's permissions, and `os.replace`s — the view never truncates anything.
* **Dirty is visible, and closing a dirty editor needs an explicit decision** (§11 P6): the status
  line carries the modified marker, and `close_requested()` is the hook `WorkspaceScreen` consults
  on every close path (`ctrl+w`, the title-bar `x`, the taskbar) before `WindowManager.close` runs.
  The decision itself — Save / Don't Save / Cancel — is a `ChoiceScreen` from the existing dialog
  framework; cancel leaves the window exactly as it was, and a *failed* save also leaves it open.
* **UTF-8, preserved** (§11 P6): strict decode on open (an invalid file is refused rather than
  mangled and re-saved broken), and a CRLF file is normalised for editing and restored on save —
  round-trip tested.

Keys (also on the hint line): `ctrl+o` open, `ctrl+s` save, `ctrl+j` save as
(`ctrl+shift+s` also answers on kitty-protocol terminals; classic control bytes cannot express
Ctrl+Shift+letter — §0 P6 addendum). `ctrl+s` is the
editor's while the editor has focus and still the desktop's System-app key everywhere else (§14's
confirmed bindings are untouched; the palette opens System either way).
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Union

from rich.markup import escape
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Static

from nhsd.apps.editor.text_area import EditorTextArea
from nhsd.services.files import DocumentSave, FileService
from nhsd.services.notify import Severity
from nhsd.util import osc52
from nhsd.widgets.dialog import ChoiceScreen, PromptScreen

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.wm.window import Window

#: Bytes handed to the document per worker hop. Measured on the §11 P6 gate file (5 MB, 314k lines):
#: a hop costs roughly its byte share of the ~2.4 s build, so 128 KB keeps every single stall far
#: inside Textual's own 500 ms "slow" boundary while ~40 hops keep the load visibly alive rather
#: than one multi-second freeze. 256 KB hops measured worse on both counts.
FEED_CHUNK_BYTES = 128 * 1024

#: §11 P7: the most buffer text the session file may carry. The session file has its own size cap
#: in `services/session.py`; this is the per-window one — big enough for the config file, the
#: notes, the dotfiles an editor window actually holds, small enough that the JSON write stays in
#: §8's "over 1 ms is slow I/O" budget. Beyond it a dirty buffer is honestly reported as
#: un-restorable (the close and quit vetoes name it) rather than silently truncated into the
#: session. `save_state` bounds the *measurement* the same way: the document's cached size product
#: is the gate that decides whether reading the text is cheap enough to be worth asking.
SESSION_TEXT_CAP = 64 * 1024

#: One dirty marker, one colour, in every window of every size (§14: colour is never the *only* cue,
#: so the word "modified" is written out, not just a dot).
DIRTY_MARK = "[red]● modified[/red]"
CLEAN_MARK = "[green]○ saved[/green]"

#: The unsaved-changes dialog's three answers, affirmative first (§11 P6: "Save / Don't Save / Cancel").
CLOSE_CHOICES: tuple[tuple[str, str, str], ...] = (
    ("save", "s", "Save"),
    ("discard", "d", "Don't Save"),
    ("cancel", "c", "Cancel"),
)

#: §11 P14: the same three-way decision, worded for an **open** that arrives from outside the
#: window. "Don't Save" is the close question's phrasing; here the alternative to saving is
#: discarding *this* buffer to take *that* file, and it must read that way.
OPEN_CHOICES: tuple[tuple[str, str, str], ...] = (
    ("save", "s", "Save first"),
    ("discard", "d", "Discard"),
    ("cancel", "c", "Cancel"),
)

HINT = "[dim]ctrl+o open · ctrl+s save · ctrl+j save as · ctrl+c copy · ctrl+x cut[/dim]"


class EditorView(Vertical):
    """One file buffer in a desktop window, with the decision path for closing it."""

    window_title = "Editor"

    DEFAULT_CSS = """
    EditorView {
        width: 1fr;
        height: 1fr;
    }
    EditorView > EditorTextArea {
        width: 1fr;
        height: 1fr;
    }
    EditorView > #editor-status {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    EditorView > #editor-hint {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    EditorView.dirty > #editor-status {
        text-style: bold;
    }
    """

    # The printables and cursor keys stay with the TextArea; these chords are unbound by it
    # (checked against 8.2.8's `TextArea.BINDINGS`), so they resolve from the focused text area up
    # to this view — no `priority` needed. Outside the editor, `ctrl+s` is still the System app (§14).
    BINDINGS = [
        # `ctrl+w` is the WM's close key, but `TextArea` binds the same chord to cut-word-left and
        # the focused child would win the normal chain (measured on a real pty: the close simply
        # never fired from the editor). A *priority* binding on the view beats the focused child's
        # (the same mechanism dialog.py's esc-cancel relies on) and posts the window's own close
        # message — the single path §1 mandates, not a second one.
        Binding("ctrl+w", "close_window_request", "Close", priority=True),
        Binding("ctrl+s", "save", "Save"),
        # Save As is `ctrl+j` (0x0A — a distinct classic control byte), *not* ctrl+shift+s: an
        # ordinary Ctrl+letter+Shift is unrepresentable when the terminal only sends control bytes
        # (§0 P6 addendum: the pty run caught the key that pilot.press had blessed). ctrl+shift+s
        # still works on kitty-protocol clients, so both are bound.
        Binding("ctrl+shift+s", "save_as", "Save As"),
        Binding("ctrl+j", "save_as", "Save As"),
        Binding("ctrl+o", "open_prompt", "Open"),
        # §11 P9: `ctrl+x` belongs to the TextArea (cut), but cut copies *after* deleting — an
        # oversized selection would leave the buffer for a clipboard that refused it. The view
        # reclaims the chord (priority, the delivered `ctrl+w` mechanism) to ask the size question
        # first; every other part of the cut stays the text widget's own.
        Binding("ctrl+x", "cut_guarded", "Cut", priority=True),
        # Escape parks the one-off status note (busy/errors); keys stay with the TextArea otherwise.
        Binding("escape", "clear_note", "Clear"),
    ]

    def __init__(self, service: FileService, *, desktop: object = None) -> None:
        super().__init__()
        self._service = service
        self._desktop = desktop
        self.path: Optional[Path] = None
        # The facts tests and the close path read (§1: the view owns UI state, never disk state).
        self.dirty = False
        self.opens = 0
        self.saves: list[DocumentSave] = []
        self.notes: list[str] = []  # every report sent to the notification service
        self._crlf = False
        self._loading = False
        # The compose-cached text area (§11 P7): `save_state` must work even when the DOM has
        # already been pruned out from under the view, because session save happens exactly then.
        self._area: Optional[EditorTextArea] = None
        self._allow_close = False
        self._close_after_save = False
        # §11 P7: the user answered "Don't Save" once — the desktop vetoes read this through
        # `save_state` ("confirmed") and do not ask a second question about the same bytes.
        self._discard_confirmed = False
        self._note: Optional[str] = None
        # §11 P7 session restore: a buffer fed from the session file comes back *dirty* — dirty
        # state is never restored as clean (§6) — and the cursor comes back where it was.
        self._restored_dirty = False
        self._restored_cursor: Optional[list] = None
        # A restore handed over before this view has a running message pump (session boot opens
        # the window, then pushes state) is queued here and started by `on_mount`.
        self._pending_worker = None
        # §0 P4 addendum: `is_mounted` is not a teardown guard, so every paint path checks this.
        self._torn_down = False
        # §11 P14: an `open_app(..., path=…)` delivery may arrive while this view is mounted
        # but its pump has not started (the same P7 window). Queue it; `on_mount` starts the
        # read. One queue, fed by `request_path` alone — the factory never sees the path.
        self._pending_open_path: Optional[str] = None
        # §11 P14: the external open waiting on the unsaved-changes answer, and whether a
        # finished save should release it. Both are cleared by every answer — an open guard
        # that outlives its dialog is a trap.
        self._external_open: Optional[Path] = None
        self._open_after_save = False

    # -- structure --------------------------------------------------------------------

    def compose(self):
        area = EditorTextArea(soft_wrap=False, show_line_numbers=False, id="editor-area")
        # §11 P7: the reference is cached because the *session* may ask for `save_state` while
        # the desktop is tearing down — by then the screen's own prune has emptied this view's
        # DOM, and a query would answer None where the buffer (still alive as an object) is
        # exactly the thing the session file must not lose. Re-compose refreshes the cache.
        self._area = area
        yield area
        yield Static(self._status_text(), id="editor-status")
        yield Static(HINT, id="editor-hint")

    def on_mount(self) -> None:
        self._paint_status()
        if getattr(self, "_pending_worker", None) is not None:
            work, self._pending_worker = self._pending_worker, None
            self.run_worker(work, exclusive=True, group="editor-io")
        if self._pending_open_path is not None:
            path, self._pending_open_path = self._pending_open_path, None
            self.open_document(path)  # the buffer cannot be dirty pre-first-load; the guard
            # lives in `open_document` anyway, so this stays one door for every arrival

    def on_unmount(self) -> None:
        self._torn_down = True
        for worker in self.workers:
            worker.cancel()

    def initial_focus(self) -> Optional[EditorTextArea]:
        """The window's keyboard belongs to the text (§4 `Window.focus_content`)."""
        return self.area

    @property
    def area(self) -> Optional[EditorTextArea]:
        if self._area is not None:
            return self._area
        return self.query_one_optional(EditorTextArea)

    # -- the dirty flag (§11 P6: visible, and never silently discarded) -----------------

    def on_text_area_changed(self, event) -> None:
        if self._loading:
            return  # the feed is our own doing, not the user's edit
        if not self.dirty:
            self.dirty = True
            self.set_class(True, "dirty")
            self._paint_status()

    def _mark_saved(self) -> None:
        self.dirty = False
        self.set_class(False, "dirty")
        self._note = f"saved {time.strftime('%H:%M:%S')}"

    def buffer_name(self) -> str:
        # NOT `_name`: textual's `Widget._name` is an internal attribute, and a method shadowing it
        # breaks compose (§0 P1 addendum's ban on shadowed internals, learned again the hard way).
        return self._service.display_path(self.path) if self.path is not None else "New file"

    # -- status line --------------------------------------------------------------------

    def _status_text(self) -> str:
        area = self.area
        lines = area.document.line_count if area is not None else 1
        mark = DIRTY_MARK if self.dirty else (CLEAN_MARK if self.path is not None or self.opens else "")
        note = f" [yellow]{escape(self._note)}[/yellow]" if self._note else ""
        # Path first — it is the fact a user checks before trusting a save (§9: names, not vibes).
        # The Static clips at the window edge, so the order is the priority (§0 P4 lesson).
        return f"[b]{escape(self.buffer_name())}[/b]  {mark}  [dim]{lines} lines[/dim]{note}"

    def status_text(self) -> str:
        """The current status line as markup — public because the dirty indication is a contract."""
        return self._status_text()

    def _paint_status(self) -> None:
        if self._torn_down:
            return
        status = self.query_one_optional("#editor-status", Static)
        if status is not None:
            status.update(self._status_text())

    # -- open (§11 P6: including a name that does not exist yet) -------------------------

    def action_open_prompt(self) -> None:
        if isinstance(self.app.screen, PromptScreen):
            return  # ctrl+o twice in a row re-answers the dialog that is already up
        self.app.push_screen(
            PromptScreen(
                "Open file",
                "An absolute path, or one relative to the desktop's home. A name that does not "
                "exist yet opens empty for creation.",
                hint="enter opens · esc cancels",
            ),
            self._prompt_open,
        )

    def _prompt_open(self, text: str) -> None:
        if not text.strip():
            return  # cancelled
        self.open_path(Path(text.strip()))

    def open_path(self, target: Union[Path, str]) -> None:
        """Queue the read on a worker; only one open runs at a time (§8: latest wins)."""
        work = self._open_worker(Path(str(target)))
        if self.is_mounted:
            self.run_worker(work, exclusive=True, group="editor-io")
        else:
            # Session boot hands state over while the view is mounted but its pump has not
            # started; `run_worker` needs the pump, so queue for `on_mount` to start.
            self._pending_worker = work

    def request_path(self, path: str) -> None:
        """§11 P14: the external-open door the desktop calls on this window (§3 duck-hook family).

        `DesktopContext.open_with` hands the path here once the window exists; `path` arrives as
        a plain string from the registry channel, and every failure (missing, unreadable,
        binary, over-cap) is answered by the worker's own `DocumentRead` data — reported, never
        raised. An already-open clean buffer re-reads from disk exactly as `ctrl+o` does (the
        file on disk is the truth); the unsaved-changes dialog is the close path's to ask."""
        if self.is_mounted:
            self.open_document(path)
        else:
            self._pending_open_path = str(path)

    def open_document(self, target: Union[Path, str]) -> None:
        """§11 P14: open a file handed over from outside the window — Files' **enter**/**O**.

        The buffer is asked about *before* it is replaced, because a dirty document may not be
        discarded silently (P6's promise, restated for an open the user did not type). The
        dialog answers three ways, and every answer ends the exchange — nothing re-asks:

        * **Save first** → the existing save worker runs; the open is its completion's job,
          and a *failed* save abandons the open too (the buffer stays dirty, never overwritten);
        * **Discard** → the buffer is marked clean by this choice, then the read runs;
        * **Cancel/esc** → the open is abandoned with a report; the buffer stands exactly as
          it was. A guard that reopened its own dialog on cancellation is the trap this
          shape exists to avoid (§6: every answer must be allowed to end the exchange).

        An oversize, binary, or missing target is no different here than through `ctrl+o`:
        the read worker answers with facts, it never raises.
        """
        path = Path(str(target))
        if not self.dirty:
            self.open_path(path)
            return
        if self._pending_open_path is not None or isinstance(self.app.screen, ChoiceScreen):
            self._report("answer the open's unsaved-changes dialog first", severity="warning",
                         title="Open with")
            return
        self._external_open = path
        self._open_after_save = False
        self.app.push_screen(
            ChoiceScreen(
                "Unsaved changes",
                f"Open {path.name}? {self.buffer_name()} has changes that are not saved.",
                OPEN_CHOICES,
            ),
            self._open_choice,
        )

    def _open_choice(self, value: Optional[str]) -> None:
        path = self._external_open
        if value == "save":
            self._open_after_save = True  # `_external_open` stays; the save worker releases it
            self.action_save()            # nameless buffer: save-as, and the same completion
            return
        self._external_open = None
        self._open_after_save = False
        if value == "discard" and path is not None:
            self.dirty = False  # the user just chose to lose these bytes — for *this* open
            self.set_class(False, "dirty")
            self._note = None
            self.open_path(path)
            return
        if path is not None:  # cancel or escape: say what happened, keep everything
            self._report(
                f"{path.name}: not opened — this buffer keeps its unsaved changes",
                severity="info", title="Open with",
            )

    async def _open_worker(self, target: Path) -> None:
        read = await asyncio.to_thread(self._service.read_document, target)
        if self._torn_down:
            return  # pragma: no cover - the window closed mid-read
        if read.error is not None:
            self._fail(read.error, title="Open")
            self._paint_status()
            return
        self._crlf = "\r\n" in read.text
        await self._load_into_area(read.text)
        self.path = self._service.expand(target)
        if not read.exists:
            self._note = "new file — not created until you save"
        elif self._crlf:
            self._note = "CRLF preserved"

    async def _load_into_area(self, text: str) -> None:
        """Chunk the document build so no single hop blocks the loop (§8, §11 P6 gate).

        `TextArea.load_text` builds the document *and* its wrap state in one O(document) call —
        3.1 s on the gate file, measured. Handing the same text to `insert` in `FEED_CHUNK_BYTES`
        hops with an `await` between each lets the loop paint and take keys the whole way through,
        and keeps every single stall well inside Textual's own 500 ms slow boundary.

        Loading posts `Changed` messages like any edit, and they are queued on the *text area's*
        message pump — so the "clean" reset runs through `area.call_later`, which lands behind every
        already-queued `Changed` in that same queue. A bare flag flip would race the queue and mark
        a freshly loaded buffer dirty (§11 P6: opening a file must start clean).
        """
        area = self.area
        if area is None:
            return
        self._loading = True
        body = text.replace("\r\n", "\n") if self._crlf else text
        # `load_text("")` clears in one cheap pass while empty, and replaces an old buffer
        # exactly when a second file is opened over the first.
        area.load_text("")
        for start in range(0, len(body), FEED_CHUNK_BYTES):
            chunk = body[start : start + FEED_CHUNK_BYTES]
            area.insert(chunk, location=area.document.end, maintain_selection_offset=False)
            await asyncio.sleep(0)
        area.history.clear()  # loading is not "unsaved edits" the user can undo (§11 P6)
        area.move_cursor((0, 0))
        area.call_later(self._load_settled)

    def _load_settled(self) -> None:
        """Runs after the load's own `Changed` messages have been processed: the buffer is clean."""
        if self._torn_down:
            return  # pragma: no cover
        self._loading = False
        self._mark_clean()
        self.opens += 1
        self._apply_restored()
        self._paint_status()
        area = self.area
        if area is not None:
            area.focus(scroll_visible=False)

    def _apply_restored(self) -> None:
        """§11 P7: after a session restore the buffer comes back as it was — dirty stays dirty.

        `_load_into_area` ends every load clean (it must: a normal open is clean); this is the
        one case where *not* being clean is the correct result. A restored dirty buffer is
        honestly marked, carries the user's own edits, and re-arms the close guard; the cursor
        lands where the session left it if the buffer still has that line.
        """
        area = self.area
        cursor = self._restored_cursor
        self._restored_cursor = None
        if area is not None and cursor and len(cursor) == 2:
            row, col = int(cursor[0]), int(cursor[1])
            if 0 <= row < area.document.line_count:
                area.move_cursor((row, max(0, col)))
        if not self._restored_dirty:
            return
        self._restored_dirty = False
        self.dirty = True
        self.set_class(True, "dirty")
        self._note = "unsaved changes restored from the session"

    def _mark_clean(self) -> None:
        self.dirty = False
        self._allow_close = False
        self._close_after_save = False
        self._discard_confirmed = False  # a new dirty episode is a new decision to make (§11 P7)
        self.set_class(False, "dirty")

    # -- save / save as (§11 P6: atomic through the service, errors reported) ------------

    def action_save(self) -> None:
        if self._loading:
            self._report("Still loading — saving now would write a partial buffer", severity="warning")
            return
        if self.path is None:
            self.action_save_as()  # a nameless buffer has no target; asking is the only honest save
            return
        self.save_to(self.path)

    def action_save_as(self) -> None:
        if isinstance(self.app.screen, PromptScreen):
            return
        self.app.push_screen(
            PromptScreen(
                "Save as",
                f"From {self._service.display_path(self._service.boundary)} down; the folder must exist.",
                placeholder=str(self.path) if self.path is not None else "",
                hint="enter saves · esc cancels",
            ),
            self._prompt_save_as,
        )

    def _prompt_save_as(self, text: str) -> None:
        if not text.strip():
            self._close_after_save = False  # a cancelled save-as must not strand the close flow
            return
        self.save_to(Path(text.strip()))

    def save_to(self, target: Union[Path, str]) -> None:
        self.run_worker(self._save_worker(Path(str(target))), exclusive=True, group="editor-io")

    async def _save_worker(self, target: Path) -> None:
        area = self.area
        if area is None:  # pragma: no cover - the window is gone
            return
        text = area.text
        if self._crlf:
            text = text.replace("\n", "\r\n")
        result = await asyncio.to_thread(self._service.save_document, target, text)
        self.saves.append(result)
        if self._torn_down:
            return  # pragma: no cover - the window closed while the write ran
        if result.ok:
            self.path = result.path
            self._mark_saved()
            self.dirty = False
            self.set_class(False, "dirty")
            # NOT `_mark_clean()`: that resets the whole close state machine and would swallow the
            # very close this save was asked to unlock. A clean buffer needs no permission anyway —
            # `close_requested()` falls through on `not dirty` — but the posted message is what
            # actually runs the close path.
            want_close = self._close_after_save
            self._close_after_save = False
            want_open = self._open_after_save and self._external_open is not None
        else:
            # A failed save says so and the buffer *stays dirty* — the original is intact (§11 P6).
            self._close_after_save = False
            self._note = "save failed"
            self._report(result.error or result.reason, severity="error", title="Save")
            want_close = False
            want_open = False
        if self._open_after_save and not want_open:
            # the save did not land (or nothing was waiting): the external open died with it
            self._open_after_save = False
            self._external_open = None
        self._paint_status()
        if want_close:
            self._permit_close()
        if want_open:
            pending, self._external_open = self._external_open, None
            self._open_after_save = False
            self.open_path(pending)

    # -- clipboard (§11 P9) ---------------------------------------------------------------

    def action_cut_guarded(self) -> None:
        """Size-checked cut. 8.2.8's `TextArea.action_cut` deletes *first* and hands the removed
        text to the clipboard after — with a cap on the clipboard, an oversized selection would
        have vanished from the buffer for a copy that never happened. The guard asks the seam's
        exact size question before any edit runs: within cap, the framework's own cut proceeds
        (undo history, cursor, the lot); over it, a notification names the bytes and nothing in
        the buffer changes. Copy needs no guard of its own — `ctrl+c` is the text widget's, and
        its `app.copy_to_clipboard` call is already the bounded seam."""
        area = self.area
        if area is None or self._loading:
            return
        candidate = area.selected_text
        if not candidate:
            # No selection: the framework's cut takes the whole line plus its newline. Measure
            # exactly that, so "refused" still means "the buffer was not touched".
            row = area.cursor_location[0]
            candidate = area.document.get_line(row) + "\n"
        probe = osc52.payload_for(candidate)
        if probe.status is osc52.Status.TOO_LARGE:
            self._report(
                f"Cut would copy {probe.payload_bytes:,} bytes over the clipboard limit of "
                f"{osc52.MAX_CLIPBOARD_BYTES:,}; the buffer was not touched",
                severity="warning", title="Clipboard",
            )
            return
        area.action_cut()  # the copy half of this lands in the app's bounded seam

    # -- the close decision (§11 P6: a dirty editor cannot be closed silently) -----------

    def close_requested(self) -> bool:
        """Hook consulted by `WorkspaceScreen.close_window` before anything is torn down.

        True means "intercepted — the dialog will re-run the close later through the same single
        path (§1: widgets post up, they never reach sideways)". False means the shell may close
        this window right now: clean buffers, already-permitted closes, and any view without the
        hook at all take that branch unchanged, which is why P0–P5 windows keep closing exactly as
        before.
        """
        if self._allow_close or not self.dirty:
            return False
        if isinstance(self.app.screen, ChoiceScreen):
            return True  # a second close gesture while the dialog is up does nothing
        self.app.push_screen(
            ChoiceScreen(
                "Unsaved changes",
                f"{self.buffer_name()} has changes that are not saved.",
                CLOSE_CHOICES,
            ),
            self._close_choice,
        )
        return True

    def _close_choice(self, value: Optional[str]) -> None:
        if value == "discard":
            self._permit_close()
            return
        if value == "save":
            self._close_after_save = True
            self.action_save()  # a nameless buffer falls through to the Save As prompt
            return
        self._close_after_save = False  # Cancel, or Escape: the window stays exactly as it was

    def _permit_close(self) -> None:
        """Let the *next* pass through `close_requested`, then ask the WM via the window's own
        message — the same one the title-bar `x` posts, so the taskbar/ctrl+w/x/dialog all close
        through one door (§1)."""
        self._allow_close = True
        # P7: the user has now chosen, explicitly, to lose this buffer. The desktop's close and
        # quit vetoes read that choice through `save_state` ("confirmed") instead of asking again.
        self._discard_confirmed = True
        window = self._window()
        if window is not None:
            self.post_message(window.CloseRequested(window))

    # -- session state (§11 P7: the editor's own serializable slice, nothing else) -------

    def save_state(self) -> dict:
        """Path, cursor, and — when it fits — the unsaved buffer itself (§6's rule, made concrete).

        "Dirty state is never restored as clean": a dirty buffer small enough for the session file
        carries its text and comes back dirty; one too big is recorded as `oversize` so the desktop
        can *name* it before quitting rather than let it vanish silently (§11 P7 gate). Nothing
        here writes the user's file: an unsaved buffer stays unsaved until the user says save.
        """
        state: dict = {}
        if self.path is not None:
            state["path"] = str(self.path)
        area = self.area
        if self.dirty:
            state["dirty"] = True
            # The user already answered "Don't Save" once (P6 dialog): the desktop's close and quit
            # vetoes read this through `save_state` ("confirmed") and do not ask twice (§11 P7).
            if self._discard_confirmed:
                state["confirmed"] = True
            # O(1) questions only: the adapter's width multiset carries the document's exact
            # character count as well as its max width, so "can this buffer ride in the session
            # file?" is answered without ever concatenating the document the cap exists to skip.
            # A cold cache falls back to the width×height bound, which is exact-or-over — and
            # anything it rejects could not have fit under the cap anyway.
            doc = area.document if area is not None else None
            total = doc.nhsd_total_length() if doc is not None else None
            if total is not None:
                fits = total <= SESSION_TEXT_CAP
            elif doc is not None:
                size = doc.get_size(area.indent_width)
                fits = size.height * (size.width + 1) <= SESSION_TEXT_CAP
            else:
                fits = False
            if fits:
                text = area.text
                if len(text) <= SESSION_TEXT_CAP:
                    state["text"] = text
                    state["crlf"] = self._crlf
                else:
                    state["oversize"] = True
            else:
                state["oversize"] = True
        cursor = area.cursor_location if area is not None else None
        if isinstance(cursor, tuple) and len(cursor) == 2:
            state["cursor"] = [int(cursor[0]), int(cursor[1])]
        return state

    def load_state(self, state: dict) -> None:
        """Restore a saved buffer, or re-open the remembered path — never both, never from disk
        when the session says there are unsaved edits (§11 P7: a disk read cannot invent them)."""
        if not isinstance(state, dict):
            return
        text = state.get("text")
        path = state.get("path")
        cursor = state.get("cursor")
        self._restored_cursor = cursor if isinstance(cursor, list) else None
        if isinstance(text, str):
            self._restored_dirty = True
            self._crlf = bool(state.get("crlf"))
            target = str(path) if isinstance(path, str) else ""
            work = self._restore_worker(target, text)
            if self.is_mounted:
                self.run_worker(work, exclusive=True, group="editor-io")
            else:
                self._pending_worker = work
        elif isinstance(path, str) and path:
            self.open_path(Path(path))

    async def _restore_worker(self, path_text: str, text: str) -> None:
        if path_text:
            self.path = self._service.expand(Path(path_text))
        await self._load_into_area(text)

    def _window(self):
        from nhsd.wm.window import Window  # local: the apps layer must not import the WM at scale

        return next((node for node in self.ancestors if isinstance(node, Window)), None)

    # -- housekeeping ---------------------------------------------------------------------

    def action_close_window_request(self) -> None:
        """`ctrl+w` reaches this action (priority) and closes through the WM's one path (§1)."""
        window = self._window()
        if window is not None:
            self.post_message(window.CloseRequested(window))

    def action_clear_note(self) -> None:
        if self._note is not None:
            self._note = None
            self._paint_status()

    def _fail(self, message: str, *, title: str) -> None:
        self._note = message
        self._report(message, severity="warning", title=title)

    def _report(self, message: str, *, severity: str = "info", title: str = "Editor") -> None:
        """§5/§9: the user finds out through the notification service, and history keeps it."""
        level = Severity.coerce(severity)
        self.notes.append(message)
        if self._desktop is not None:
            self._desktop.post_exit(message, title=title, severity=level, source="editor")
            return
        # Standalone (the WM-free unit tests): fall back to the app's own notifier surface.
        self.app.notify(message, title=title, severity=_NOTIFY[level.value], markup=False)


#: `App.notify`'s severity words are not `services.notify.Severity`'s values (same map as files).
_NOTIFY = {"info": "information", "warning": "warning", "error": "error"}

__all__ = ["FEED_CHUNK_BYTES", "EditorView"]
