"""The file manager (§11 P4: DataTable listing + Tree navigation + contextual actions + trash).

Four rules from architecture.md decide the shape of this widget:

* **the table is bounded and paged** (§8, §11). What is *kept* is capped by `files.max_entries`; what is
  *drawn* is capped again by `files.page_rows`. A 100,000-entry directory therefore costs ~100 rows, not
  100,000 — `os.scandir` results are data, never a widget list.
* **the walk is never on the event loop** (§8). The scan is advanced in `files.scan_batch` chunks with an
  `asyncio.to_thread` hop between each, so the loop paints, takes keys and runs timers *while* the
  directory is still being read. `progress_ticks` counts those hops; the indeterminate `ProgressBar` and
  the live status line are the visible progress.
* **nothing is deleted, only moved** (§9). `d` renames the entry into the trash, after a confirm that
  names the full path, and the service refuses anything outside `files.root` — including the boundary
  itself, `$HOME`, `/`, and any symlink that resolves out of it.
* **the keyboard is the primary interface** (§7). Every action below is a key; the mouse is a courtesy.
  `?` inside this window lists these keys rather than the desktop's, because a file manager whose
  bindings live only in the author's head is unusable over SSH.

Sorting and filtering are pure in-memory operations on the listing the worker already produced
(`visible_entries()`), which is what makes them instant and what keeps them off the disk.
"""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from typing import Optional, Sequence, Union

from rich.markup import escape
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Input, ProgressBar, Static
from textual.worker import NoActiveWorker, get_current_worker

from nhsd.apps.files.tree import PathTree
from nhsd.services.files import (
    DirectoryListing,
    DirectoryWatch,
    EntryKind,
    FileEntry,
    FileService,
    ScanBatch,
    TextPeek,
    TrashResult,
    is_directory,
    sort_entries,
)
from nhsd.services.notify import Severity
from nhsd.util import paths
from nhsd.util import osc52
from nhsd.util.i18n import _, ngettext
from nhsd.util.text import fit, human_bytes
from nhsd.widgets.dialog import ChoiceScreen, ConfirmScreen, PromptScreen

STATUS_PENDING = "[dim]" + _("listing…") + "[/dim]"
# Short on purpose: the status line is one row of a 48-column window, and a progress message that gets
# clipped off the right-hand end is a progress message nobody sees. Counts only, no percentages invented.
STATUS_SCANNING = "[dim]" + _("listing {seen} · kept {kept}…") + "[/dim]"
#: Repaint the progress line at most this often. Measured on a real pty: with a 100k directory the walk
#: is thousands of hops, and a status write on every one is a repaint storm — the *painting*, not the
#: filesystem, was what made the walk slow (§8: never repaint on a tick that produced no change worth
#: showing). Ten updates a second still counts up visibly.
PROGRESS_MIN_SECONDS = 0.1

#: FILEBAR-1: the Files sidebar tree's width window, in cells. `files.tree_width` is the CAP
#: (the CSS `max-width`), `TREE_WIDTH_MIN` the CSS `min-width` floor, and the rendered width is
#: 35% of the window between them — the AI-4 proven shape.
TREE_WIDTH_MIN = 14
TREE_WIDTH_MAX = 64
TREE_WIDTH_STEP = 2

#: `s` walks this list rather than toggling two switches: one key, predictable order.
SORT_CYCLE: tuple[tuple[str, bool], ...] = (
    ("name", False),
    ("name", True),
    ("size", True),
    ("size", False),
    ("modified", True),
    ("modified", False),
    ("type", False),
)

KEY_HINT = (
    "[dim]"
    + _(
        "enter open(editor) · O open with · backspace up · s sort(n s m t ↑↓) · r refresh · "
        "f filter · esc clear · t hidden · p peek · y copy · Y duplicate · v move · d trash · "
        "n new folder · "
        "m rename · h tree · [ ] · c copy path · C copy name · , . page"
    )
    + "[/dim]"
)


def format_row(name: str, kind: EntryKind, size: Optional[int], modified: Optional[float]) -> tuple:
    """One table row. The name is already sanitised by the service; this only lays it out."""
    stamp = "-" if modified is None else time.strftime("%Y-%m-%d %H:%M", time.localtime(modified))
    marker = kind.marker
    # A broken link keeps its marker so it is visible as a problem rather than looking like a file.
    suffix = "?" if kind is EntryKind.LINK and marker == "@" else ""
    return (f"{escape(fit(name, 40))}{suffix}", marker or "-", human_bytes(size), stamp)


def summarize(listing: DirectoryListing, service: FileService) -> str:
    """Status line under the table: where we are, how much of it we showed, and what went wrong."""
    path = escape(service.display_path(listing.path)) if listing.path else "?"
    if listing.error:
        return f"[yellow]{path}[/yellow]  [red]{escape(listing.error)}[/red]"
    directories, others = listing.counts
    shown = len(listing.entries)
    tail = (
        "  [dim]" + _("showing {shown} of {seen} (capped)").format(shown=shown, seen=listing.seen) + "[/dim]"
        if listing.truncated
        else ""
    )
    if shown == 0:
        return f"[b]{path}[/b]  [dim]{_('empty')}[/dim]{tail}"
    return (
        f"[b]{path}[/b]  "
        + _("{dirs} dir, {files} file").format(dirs=directories, files=others)
        + tail
    )


def sort_line(key: str, reverse: bool) -> str:
    """How the current sort is announced, so `s` is never a mystery."""
    # `{key}` is the sort field's own identifier (`name`/`size`/…): shown as-is, never translated.
    return f"[dim]{_('sort')} {key}{'↓' if reverse else '↑'}[/dim]"


def page_line(total: int, page_rows: int, page: int) -> str:
    """The paging state. `total` is the number of entries the current filter left."""
    pages = max(1, (total + page_rows - 1) // page_rows)
    if pages == 1:
        return "[dim]" + _("{total} shown").format(total=total) + "[/dim]"
    return (
        "[dim]"
        + _("page {page}/{pages} · {rows}/page").format(page=page + 1, pages=pages, rows=page_rows)
        + "[/dim]"
    )


def scan_line(batch: ScanBatch) -> str:
    """Live progress while a directory is still being read (§11 P4 gate: shows progress)."""
    return STATUS_SCANNING.format(seen=f"{batch.seen:,}", kept=f"{batch.kept:,}")


#: Below this many columns the verbose status line is clipped by the window itself, and what gets lost
#: is the tail — the sort field and the page position, i.e. the two things that tell a keyboard user
#: what their last keypress did. Measured on a real pty at the 48×12 default window size.
STATUS_COMPACT_BELOW = 62
_MARKUP_TAGS = re.compile(r"\[/?[a-z#/=0-9 ]*\]")


def plain_length(text: str) -> int:
    """Columns a marked-up string will occupy. `Static` clips at the *rendered* width, not the
    source length, so fitting has to count what the terminal draws."""
    return len(_MARKUP_TAGS.sub("", text))


def fit_segments(segments: Sequence[str], width: int) -> str:
    """Join the leading segments that fit; drop the rest whole.

    Textual clips a `Static` at the right edge mid-word and without warning, so a long line does not
    degrade gracefully — it loses whatever was last. Ordering the segments by priority and dropping
    whole ones is what makes "the page marker is invisible on a narrow window" impossible rather than a
    matter of luck (§7: the 80×24 floor has to stay usable, not merely start).
    """
    if width <= 0:
        return "  ".join(segments)  # not laid out yet; `on_resize` recomputes once it is
    kept: list[str] = []
    used = 0
    for segment in segments:
        cost = plain_length(segment) + (2 if kept else 0)
        if used + cost > width:
            break
        kept.append(segment)
        used += cost
    return "  ".join(kept or segments[:1])  # always at least the path


#: The sort field, one letter each: at the 48-column default there is room for the path, the cap notice
#: and the marker only if the field is coded — and a marker without the field cannot show that `s`
#: cycled from name to size at all, which is the feedback §11 P4 asks the keyboard to have.
SORT_CODES = {"name": "n", "size": "s", "modified": "m", "type": "t"}


def compact_status(
    listing: DirectoryListing,
    service: FileService,
    *,
    sort_key: str,
    sort_reverse: bool,
    page: int,
    page_rows: int,
    shown_total: int,
    width: int = 0,
    filter_text: str = "",
) -> str:
    """The status line for a window too narrow for the long form, in priority order.

    Path, then how much of the directory is actually here (including the cap — the one fact that must
    never be silently clipped), then direction and page, then the field name, then the filter echo.
    Each is a segment that survives or disappears whole; see `fit_segments`.
    """
    path = escape(service.display_path(listing.path)) if listing.path else "?"
    if listing.error:
        return f"[b]{path}[/b]  [red]{escape(listing.error)}[/red]"
    pages = max(1, (shown_total + page_rows - 1) // page_rows)
    kept = len(listing.entries)
    if kept == 0:
        counts = "[dim]" + _("empty") + "[/dim]"
    elif listing.truncated:
        counts = "[dim]" + _("{kept}/{seen} capped").format(kept=f"{kept:,}", seen=f"{listing.seen:,}") + "[/dim]"
    else:
        directories, others = listing.counts
        counts = _("{dirs} dir, {files} file").format(dirs=directories, files=others)
    arrow = "↓" if sort_reverse else "↑"
    # Field, direction and page in one segment: either all of it is readable or none of it is, rather
    # than a page number that cannot say which field it is paginating.
    code = SORT_CODES.get(sort_key, "n")
    marker = f"[dim]{code}{arrow}{page + 1}/{pages}[/dim]"
    if filter_text.strip():
        # A filter makes "0 dir, 2 file" an outright lie — that is the whole directory, not what is on
        # screen. The match count replaces the type counts rather than competing with them for columns,
        # because at 48 columns an extra segment is a segment somebody does not see.
        counts = "[dim]" + _("{shown} of {total} match").format(shown=shown_total, total=len(listing.entries)) + "[/dim]"
    segments = [f"[b]{path}[/b]", counts, marker]
    return fit_segments(segments, width)


def scanning_status(service: FileService, path: str, batch: ScanBatch, width: int = 0) -> str:
    """The status line while a directory is still being walked: where we are, and how far we got.

    Only those two segments. The sort field, the page position and the type counts all describe a
    listing that is not finished — and at the 48-column default they are what pushes the live counts
    past the right-hand edge, which is the one number the user is watching (§11 P4: shows progress).
    """
    shown = escape(service.display_path(path))
    return fit_segments([f"[b]{shown}[/b]", scan_line(batch)], width)


class FilesView(Vertical):
    window_title = _("Files")

    DEFAULT_CSS = """
    FilesView {
        width: 1fr;
        height: 1fr;
    }
    FilesView > #files-status {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    FilesView > #files-progress {
        width: 1fr;
        height: 1;
        padding: 0 1;
        display: none;
    }
    FilesView.busy > #files-progress {
        display: block;
    }
    FilesView > #files-filter {
        width: 1fr;
        height: 1;
        display: none;
    }
    FilesView.filtering > #files-filter {
        display: block;
    }
    FilesView > #files-help {
        width: 1fr;
        height: 1;
        padding: 0 1;
        display: none;
    }
    FilesView.helping > #files-help {
        display: block;
    }
    FilesView > #files-body {
        width: 1fr;
        height: 1fr;
    }
    FilesView > #files-body > PathTree {
        /* FILEBAR-1: the percent is the growth, the config is the ceiling — `max-width` is
           read from `files.tree_width` at mount and applied as a runtime style (Textual 8.2.8
           CSS has no min()/max() function, measured ScalarParseError). */
        width: 35%;
        min-width: 14;
        height: 1fr;
    }
    FilesView.collapsed > #files-body > PathTree {
        display: none;
    }
    FilesView > #files-body > DataTable {
        width: 1fr;
        height: 1fr;
    }
    FilesView.peeking > #files-body > DataTable {
        display: none;
    }
    FilesView > #files-body > #files-detail {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
        overflow-y: auto;
        display: none;
    }
    FilesView.peeking > #files-body > #files-detail {
        display: block;
    }
    """

    # `,` and `.` are textual's `comma` and `full_stop` (§0 P2 addendum: guessing punctuation key names
    # produces silent no-input tests). `pagedown`/`pageup` stay with the DataTable, which scrolls the
    # loaded page; these two move between pages.
    BINDINGS = [
        # C2 ruling R4: `ctrl+w` closes THIS window from wherever the keyboard sits — the global
        # `close_active` never fired from inside a Files window anyway, because the focused `Input`
        # (query filter) binds ctrl+w as cut-word-left and wins the normal chain. The priority
        # reclaim is the Editor/Terminal mechanism (§0 P6's lesson), and it posts the window's own
        # close message — the single path §1 mandates, not a second one.
        Binding("ctrl+w", "close_window_request", _("Close"), priority=True),
        Binding("enter", "open_entry", _("Open")),
        Binding("backspace", "go_up", _("Up")),
        Binding("s", "cycle_sort", _("Sort")),
        Binding("r", "refresh", _("Refresh")),
        Binding("f", "show_filter", _("Filter")),
        Binding("escape", "clear_filter", _("Clear")),
        Binding("t", "toggle_hidden", _("Hidden")),
        Binding("p", "toggle_preview", _("Peek")),
        Binding("d", "trash_entry", _("Trash")),
        Binding("n", "new_folder", _("New folder")),
        Binding("m", "rename_entry", _("Rename")),
        # §11 P14: the mutation surface P4 deferred. `y` copies (file or tree, bounded worker),
        # `v` moves (one `os.rename`; cross-device refused), `O` opens the row with a registered
        # app — the default `enter` goes to the editor without asking. Letters the table
        # consumes none of, same reachability rule as the rest of this keyboard (§7).
        Binding("y", "copy_entry", _("Copy")),
        # `Y` is the copy with no prompt at all: the same directory, a fresh `(copy)` name.
        # Nothing can collide by construction, so nothing needs confirming — the one mutation
        # that is always safe to reach for.
        Binding("Y", "duplicate_entry", _("Duplicate in place")),
        Binding("v", "move_entry", _("Move")),
        Binding("O", "open_with", _("Open with")),
        Binding("h", "toggle_tree", _("Tree")),
        # FILEBAR-1: in-app width nudges, persisted through the one save door (ConfigService.save).
        Binding("[", "tree_narrow", _("Tree narrower")),
        Binding("]", "tree_widen", _("Tree wider")),
        # §11 P9: copy is what P4 left incomplete. `c` takes the cursor row's path, `C` its name —
        # plain printable chords because the table consumes no letters (the same reachability the
        # whole Files key set relies on). Measured in 8.2.8: a classic terminal sends Shift+C as the
        # byte 'C', which the parser names `"C"` — *not* `"upper_c"` (that name only arrives from
        # kitty-protocol clients) — so the binding is the capital letter itself (§0 P6's wire rule:
        # ask what byte the terminal sends, then what name the parser gives it).
        Binding("c", "copy_path", _("Copy path")),
        Binding("C", "copy_name", _("Copy name")),
        Binding("comma", "page_prev", _("Prev page")),
        Binding("full_stop", "page_next", _("Next page")),
        Binding("question_mark", "toggle_keys", _("Keys")),
    ]

    def _window(self):
        from nhsd.wm.window import Window  # local: the apps layer must not import the WM at scale

        return next((node for node in self.ancestors if isinstance(node, Window)), None)

    def action_close_window_request(self) -> None:
        """`ctrl+w` reaches this action (priority) and closes through the WM's one path (§1)."""
        window = self._window()
        if window is not None:
            self.post_message(window.CloseRequested(window))

    def __init__(
        self,
        service: FileService,
        path: Union[Path, str],
        *,
        desktop: object = None,
    ) -> None:
        super().__init__()
        self._service = service
        self._desktop = desktop
        # FILEBAR-1: the FileService already carries the live `FilesSettings` section, so the
        # view reads the configured tree-width cap from there (the one carrier, no parallel route).
        self._tree_width = max(TREE_WIDTH_MIN, min(TREE_WIDTH_MAX, service.settings.tree_width))
        self._path = Path(str(path))
        # What the worker has produced so far. A view renders what a service already holds (§1).
        self.listing: Optional[DirectoryListing] = None
        self.loads = 0
        # Counters, never wall-clock assertions: the suite must not depend on how fast this box is.
        self.progress_ticks = 0
        self.watch_changes = 0
        self.sort_key = "name"
        self.sort_reverse = False
        self.show_hidden = False
        self.filter_text = ""
        self.page = 0
        self.page_rows = max(1, service.settings.page_rows)
        self.selected: Optional[FileEntry] = None
        self.peek: Optional[TextPeek] = None
        self.results: list[TrashResult] = []
        self._pending_refresh = False
        self._watch = None
        # Set by `on_unmount`: 8.2.8's `is_mounted` is not enough to decide whether a DOM write is safe.
        self._torn_down = False
        # The last fully-computed status text, so a progress tick can append to it without re-sorting
        # the listing just to paint a line (§8: don't do the expensive thing for a label).
        self._base_status = STATUS_PENDING
        # The most recent batch, so a resize can repaint the status line in the shape that fits without
        # going back to the disk (§8: a size change is not a reason to re-read a directory).
        self._last_batch: Optional[ScanBatch] = None
        self._last_progress_paint = 0.0
        # A scan carries the id `reload()` handed it. `busy` may only be cleared by the *current* one:
        # an `exclusive` worker is cancelled, but its `finally` still runs, and a stale clear would hide
        # the progress bar of the scan that replaced it.
        self._scan_id = 0
        self._active_scan = 0
        # §11 P14: the copy/move job in flight (one at a time, like the scan). `_copy_id`
        # supersedes exactly the way `_scan_id` does: a cancelled worker's finally may only
        # clear the progress state the *current* job set. `_last_job_paint` throttles the
        # hop status line the same way PROGRESS_MIN_SECONDS throttles the scan's.
        self._job = None
        self._copy_id = 0
        self._active_copy = 0
        self._last_job_paint = 0.0
        self.job_reports: list = []  # CopyResult / MoveResult of the last finished job

    # -- structure --------------------------------------------------------------------

    def compose(self):
        status = Static(STATUS_PENDING, id="files-status")
        # Indeterminate on purpose (§0 P4 addendum): the total is unknown until the walk ends, and a bar
        # that invents a percentage for a directory it has not finished reading would be a lie.
        progress = ProgressBar(total=None, show_percentage=False, show_eta=False, id="files-progress")
        # A height-1 Input inside a tall-bordered box leaves zero content rows unless it carries
        # `-textual-compact`; 8.2.8 drops `classes=` in the constructor, so add it after (§0 P7;
        # SEARCHBOX-1).
        filter_input = Input(placeholder=_("filter — type a name; escape clears it"), id="files-filter")
        filter_input.add_class("-textual-compact")
        body = Horizontal(
            PathTree(self._service, self._path, id="files-tree"),
            # 8.2.8's DataTable takes `zebra_stripes` but no zebra style kwarg, and str cells are
            # rendered *as markup*, which is why every name below goes through `escape()` first (§9).
            DataTable(zebra_stripes=True, id="files-table"),
            Static("", id="files-detail"),
            id="files-body",
        )
        yield status
        yield progress
        yield filter_input
        yield body
        yield Static(KEY_HINT, id="files-help")

    def on_mount(self) -> None:
        tree = self.query_one_optional(PathTree)
        if tree is not None:
            tree.styles.max_width = self._tree_width
        table = self.query_one(DataTable)
        table.add_columns("name", "type", "size", "modified")
        # A worker, because a filesystem walk is exactly what §8 says must never run on the loop;
        # Textual cancels it if the window goes away mid-scan.
        self.reload()
        self._start_watch()
        table.focus()

    def initial_focus(self) -> DataTable:
        """The child the desktop should hand the keyboard to (§4 `Window.focus_content`).

        Naming it rather than leaving it to DOM order matters here: the tree is the first child and the
        table is the one that lists things, and a file manager that starts with its sidebar focused is a
        file manager where `s`, `f` and `d` feel broken on the first keystroke.
        """
        return self.query_one(DataTable)

    def on_resize(self, event) -> None:
        """Re-choose the status line's shape when the window's width changes.

        Two reasons this is not optional: the first paint can land before the widget knows its own
        width (so the compact/verbose decision was made with nothing to measure), and a window dragged
        under `STATUS_COMPACT_BELOW` would otherwise lose the sort field and the page position off the
        right-hand edge — the two facts a keyboard user needs after pressing a key (§7).
        """
        self._base_status = self._status_line()
        self._paint_status(self._status_with_progress(self._last_batch))

    def on_unmount(self) -> None:
        """No timer, and no finishing worker, may outlive the window (§7).

        `Widget.is_mounted` is not the guard to trust here: measured on 8.2.8, `on_unmount` has fired
        while `is_mounted` still reports True for the same widget, and a scan that completes in that
        window queries children that have already been removed (`NoMatches`). So the view keeps its own
        teardown flag, cancels its workers explicitly, and every paint path checks the flag.
        """
        self._torn_down = True
        if self._watch is not None:
            self._watch.stop()
        for worker in self.workers:
            worker.cancel()

    def _can_paint(self) -> bool:
        return self.is_mounted and not self._torn_down

    # -- the bounded scan (§8) ------------------------------------------------------------

    def reload(self) -> None:
        """Re-scan the current directory in a worker, cancelling whichever scan is in flight."""
        self._scan_id += 1
        self.run_worker(self._load(self._scan_id), exclusive=True, group="files-scan")

    async def _load(self, scan_id: int) -> None:
        self._active_scan = scan_id
        self.set_class(True, "busy")
        self._base_status = STATUS_PENDING
        self._paint_status(self._status_with_progress(None))
        scan = self._service.open_scan(self._path, include_hidden=self.show_hidden)
        try:
            while not scan.exhausted:
                worker = self._worker()
                if worker is not None and worker.is_cancelled:
                    return  # superseded by a newer scan, or the window is going away
                batch = await asyncio.to_thread(scan.next_batch, self._service.settings.scan_batch)
                self.progress_ticks += 1
                self._last_batch = batch
                if not self._can_paint():
                    return  # pragma: no cover - the window closed during the scan
                if self.progress_ticks == 1:
                    # Something on screen immediately, so the window is visibly alive rather than blank.
                    self.listing = scan.listing()
                    self._paint(batch)
                elif batch.exhausted:
                    self.listing = scan.listing()
                    self._paint(batch)
                else:
                    # Status only. Rebuilding the table on every hop was the single most expensive thing
                    # in the walk, and a page of rows that is about to be re-sorted is not information.
                    now = time.monotonic()
                    if now - self._last_progress_paint >= PROGRESS_MIN_SECONDS:
                        self._last_progress_paint = now
                        self._paint_status(self._status_with_progress(batch))
            self.listing = scan.listing()
        finally:
            scan.close()
            if self._can_paint() and self._scan_id == scan_id:
                self.set_class(False, "busy")
                self._active_scan = 0
        if not self._can_paint():
            return  # the window is gone: no count, no repaint, no notification into a closed body (§8)
        self.loads += 1
        self._paint()
        if self._pending_refresh:
            # A change landed while the walk was running: honour it once, not three times.
            self._pending_refresh = False
            self.reload()

    def _start_watch(self) -> None:
        """Watch this one directory and nothing else (§8: watched dirs only, 1–2 s poll)."""
        self._watch = DirectoryWatch(
            self,
            self._path,
            self._on_directory_changed,
            seconds=self._service.settings.watch_seconds,
            name="files-watch",
        )
        self._watch.start()

    def _on_directory_changed(self) -> None:
        self.watch_changes += 1
        self._rebase_watch()
        if self._scanning() or self._job_running():
            # A change during a walk — or during a copy/move, whose own completion ends in a
            # refresh — coalesces into that one refresh instead of starting a scan per batch
            # (§8: a change coalesces into one refresh if work is already running).
            self._pending_refresh = True
        else:
            self.reload()

    def _scanning(self) -> bool:
        return self._active_scan == self._scan_id and self._scan_id > 0

    def _job_running(self) -> bool:
        """A P14 job whose worker still owns the view's state.

        The worker sets the ids before its first (possibly slow) `open_job` hop and clears the
        active id only in `_finish_job`, so "a newer job superseded me" and "I am in flight"
        are both answered without pretending the opening hop is idle (§8's busy rule)."""
        return self._copy_id > 0 and self._active_copy == self._copy_id

    def _rebase_watch(self) -> None:
        """Accept the current mtime as the baseline.

        Used after a change *we* made, so the watcher does not report our own rename back to us as a
        third-party edit and start a second scan of the same directory (§8: no repaint without a change).
        """
        if self._watch is not None:
            self._watch.rebase()

    def _worker(self):
        try:
            return get_current_worker()
        except NoActiveWorker:
            return None

    # -- rendering (§8: bounded, paged) ----------------------------------------------------

    def visible_entries(self) -> list[FileEntry]:
        """Sorted and filtered view of what the worker kept. Pure, in-memory, no I/O (§8)."""
        entries: Sequence[FileEntry] = self.listing.entries if self.listing else ()
        ordered = sort_entries(entries, key=self.sort_key, reverse=self.sort_reverse)
        needle = self.filter_text.strip().casefold()
        if needle:
            ordered = [entry for entry in ordered if needle in entry.display.casefold()]
        return ordered

    def page_slice(self) -> list[FileEntry]:
        entries = self.visible_entries()
        start = self.page * self.page_rows
        return entries[start : start + self.page_rows]

    def entry_at(self, index: Optional[int]) -> Optional[FileEntry]:
        window = self.page_slice()
        if index is None or not window or index < 0 or index >= len(window):
            return None
        return window[index]

    def current(self) -> Optional[FileEntry]:
        """Whichever row the cursor is actually on. Actions use this, never a cached copy.

        `self.selected` is a cache kept for cursor preservation across a refresh, and a cache is exactly
        the thing that goes stale while a scan repaints underneath the user (§1: views hold no state that
        the model can contradict). Reading the live cursor instead means a `d` press always acts on the
        row that is highlighted on screen.
        """
        if not self._can_paint():
            return self.selected
        table = self.query_one_optional(DataTable)
        if table is None:
            return self.selected
        return self.entry_at(table.cursor_row)

    def _paint(self, batch: Optional[ScanBatch] = None) -> None:
        if not self._can_paint():
            return
        entries = self.visible_entries()
        pages = max(1, (len(entries) + self.page_rows - 1) // self.page_rows)
        self.page = min(max(0, self.page), pages - 1)
        window = self.page_slice()
        wanted = self.selected.name if self.selected else None
        # `query_one_optional` rather than `query_one` in every paint path: during a teardown Textual
        # removes the children before the parent is told, so the parent still reports itself as mounted
        # while its own widgets are already gone (measured on 8.2.8) — and a `NoMatches` raised from a
        # worker is a crash screen over what should have been a silent goodbye (§8).
        table = self.query_one_optional(DataTable)
        if table is None:
            return
        table.clear()
        for entry in window:
            table.add_row(*self._row(entry), key=entry.name)
        if window:
            names = [entry.name for entry in window]
            index = names.index(wanted) if wanted in names else 0
            table.move_cursor(row=index)
        # `selected` is left to the highlight event rather than assigned here: this method may run while
        # a scan is still filling the listing, and a row picked out of a partial page is not a choice.
        self._base_status = self._status_line(entries)
        self._paint_status(self._status_with_progress(batch))

    def _row(self, entry: FileEntry) -> list:
        note = "  [red]" + _("(unreadable)") + "[/red]" if entry.error else ""
        name = entry.display if not entry.link_broken else f"{entry.display} ->"
        row = list(format_row(name, entry.kind, entry.size, entry.modified))
        # format_row escaped the name, so the markup note is appended after that step.
        row[0] = row[0] + note
        return row

    def _status_line(self, entries: Optional[list[FileEntry]] = None) -> str:
        listing = self.listing or DirectoryListing(path=str(self._path))
        shown = entries if entries is not None else self.visible_entries()
        return self._status_text(listing, len(shown))

    def _status_text(self, listing: DirectoryListing, shown_total: int) -> str:
        """The status without the table repaint calling it twice, so the progress line can reuse it.

        One place decides, so the busy line and the settled line cannot disagree about which facts the
        window's width can actually carry.
        """
        width = self.region.width
        if 0 < width < STATUS_COMPACT_BELOW:
            # The window is too narrow for the long form: everything the keyboard needs still has to be
            # readable, so segments drop by priority rather than the tail being clipped away (§7).
            return compact_status(
                listing,
                self._service,
                sort_key=self.sort_key,
                sort_reverse=self.sort_reverse,
                page=self.page,
                page_rows=self.page_rows,
                shown_total=shown_total,
                width=width,
                filter_text=self.filter_text,
            )
        text = summarize(listing, self._service)
        text += f"  {sort_line(self.sort_key, self.sort_reverse)}  "
        text += page_line(shown_total, self.page_rows, self.page)
        if self.filter_text.strip():
            text += f"  [cyan]filter {escape(fit(self.filter_text, 16))}[/cyan]"
        return text

    def _status_with_progress(self, batch: Optional[ScanBatch]) -> str:
        """The status line, with the live counts in it while a scan is running.

        While busy the line is *path plus counts* and nothing else. The type totals, the sort field and
        the page position all describe a listing that is still being built, and on a 48-column window
        putting them first pushes the one thing the user needs mid-scan off the end of the line — a
        progress message nobody can read is not a progress message. It shares the line the table paint
        writes rather than being a second widget the next repaint overwrites (§11 P4: shows progress).
        """
        if batch is None or not self.has_class("busy"):
            return self._base_status or STATUS_PENDING
        return scanning_status(self._service, str(self._path), batch, self.region.width)

    def _paint_status(self, text: str) -> None:
        if not self._can_paint():
            return
        status = self.query_one_optional("#files-status", Static)
        if status is not None:
            status.update(text)

    def _paint_detail(self) -> None:
        if not self._can_paint():
            return
        detail = self.query_one_optional("#files-detail", Static)
        if detail is None:
            return
        if self.peek is None:
            detail.update("")
            return
        header = f"[b]{escape(self._service.display_path(self.peek.path))}[/b]"
        if self.peek.error:
            detail.update(f"{header}\n[red]{escape(self.peek.error)}[/red]")
            return
        note = "[dim]" + _("(truncated)") + "[/dim]\n" if self.peek.truncated else ""
        detail.update(f"{header}\n{note}{escape(self.peek.text)}")

    # -- navigation -----------------------------------------------------------------------

    @property
    def path(self) -> Path:
        return self._path

    # -- session state (§11 P7: navigation is the only state a listing owns) -------------

    def save_state(self) -> dict:
        """The directory on screen. Nothing else: listings re-scan themselves on open, and the
        §6 rule is that the session file carries no state the desktop can cheaply re-derive."""
        return {"path": str(self._path)}

    def load_state(self, state: dict) -> None:
        """Re-open where the last desktop was. Stale paths are the §11 P7 case in miniature: a
        vanished directory gets the view's own refusal report on the next scan, never a crash."""
        if not isinstance(state, dict):
            return
        path = state.get("path")
        if isinstance(path, str) and path:
            self.navigate(Path(path))

    def request_path(self, path: str) -> None:
        """§11 P14's delivery hook, answered for directories too (post-P23 desktop tiles).

        `DesktopContext.open_app(id, path=…)` asks this on the window's body *after* the window
        exists — so activating a folder tile on an already-open singleton re-navigates it
        instead of only refocusing (§3's one path channel). The string arrives as data and
        `navigate` expands it through the service; a vanished or non-directory path meets the
        view's own honest refusal on the next scan, exactly like `load_state`'s stale path (§6).
        """
        self.navigate(path)

    def navigate(self, path: Union[Path, str]) -> None:
        """Point the whole view at another directory. Reads are not confined (§9 confines *changes*)."""
        resolved = self._service.expand(path)
        if resolved == self._path:
            return
        self._path = resolved
        self.page = 0
        self.filter_text = ""
        self.selected = None
        self.peek = None
        self.set_class(False, "peeking")
        if self._can_paint():
            filter_box = self.query_one_optional("#files-filter", Input)
            tree = self.query_one_optional(PathTree)
            if filter_box is not None:
                filter_box.value = ""
            self.set_class(False, "filtering")
            if tree is not None:
                tree.set_root(resolved, include_hidden=self.show_hidden)
        if self._watch is not None:
            # Re-rooting the watch *is* the rebase: the new directory's mtime becomes the baseline.
            self._watch.set_path(resolved)
        self.reload()

    def selected_path(self) -> Optional[Path]:
        entry = self.selected
        return None if entry is None else self._path / entry.name

    def watched_directories(self) -> tuple[str, ...]:
        """§11 P13 / §9: what this window's `DirectoryWatch` will actually `os.stat()`.

        A read-only audit hook, answered from the watcher's own `watched` property — which reads
        `FileMonitor._paths`, not a copy — so the about panel can state the truth while Files is
        open, with no second watch, no poller and no mirrored state. The window title is the
        caller's (`WindowRecord.title`), never invented here.
        """
        if self._watch is None:
            return ()
        return tuple(str(path) for path in self._watch.watched)

    # -- contextual actions (§11 P4) ---------------------------------------------------------

    def action_open_entry(self) -> None:
        """§11 P14's default: directories enter, **files open in the editor**.

        A link follows its target first (the P4 rule) and then takes the same door. The bounded
        *preview* did not vanish with this change — it is `p` now, which is where P4's own key
        table always kept it; what moved is `enter`, from peeking to opening, because "open"
        that only shows a truncated read was the thing P4 left unfinished.
        """
        entry = self.current()
        if entry is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        target = self._path / entry.name
        if entry.kind is EntryKind.DIRECTORY:
            self.navigate(target)
            return
        if entry.kind is EntryKind.LINK:
            resolved = paths.resolve(target)
            if resolved is None:
                self._report(
                    _("{name} is a link that cannot be resolved").format(name=entry.display),
                    severity="error",
                )
                return
            if is_directory(resolved):
                self.navigate(resolved)
                return
            target = resolved
        self._open_in_editor(target)

    def _open_in_editor(self, target: Path) -> None:
        """Open through the desktop's **Open with…** door — registry id, never a command (§9).

        The default is the first app the registry declares as a path-opener (§3's one source),
        which today means the editor. Standalone (no desktop context, the WM-free unit tests)
        there is no app to open with, so the honest fallback is the old behaviour: a preview."""
        if self._desktop is None:
            self._preview(target)
            return
        targets = self._desktop.open_path_targets()
        if not targets:
            self._report(_("no registered app opens files yet"), severity="warning", title=_("Open"))
            return
        self._open_with(targets[0][0], target)

    def _open_with(self, app_id: str, target: Path) -> None:
        """One await on the context's `open_with` — the worker rule is P4's (`run_worker` needs
        the pump, and an action may run while the window is going away)."""
        self.run_worker(self._open_with_worker(app_id, target), exclusive=False)

    async def _open_with_worker(self, app_id: str, target: Path) -> None:
        await self._desktop.open_with(app_id, target)

    def action_go_up(self) -> None:
        parent = self._path.parent
        if parent == self._path:
            self._report(_("Already at the top of the filesystem"), severity="warning")
            return
        self.navigate(parent)

    def action_refresh(self) -> None:
        """`r`: re-read the directory and the open tree nodes (§11 P4: refresh by keyboard)."""
        self.reload()
        tree = self.query_one_optional(PathTree) if self._can_paint() else None
        if tree is not None:
            tree.reload()
        self._rebase_watch()

    def action_cycle_sort(self) -> None:
        try:
            index = SORT_CYCLE.index((self.sort_key, self.sort_reverse))
        except ValueError:
            index = -1
        self.sort_key, self.sort_reverse = SORT_CYCLE[(index + 1) % len(SORT_CYCLE)]
        self.page = 0
        self._paint()

    def action_toggle_hidden(self) -> None:
        self.show_hidden = not self.show_hidden
        tree = self.query_one_optional(PathTree) if self._can_paint() else None
        if tree is not None:
            tree.set_root(self._path, include_hidden=self.show_hidden)
        self.reload()
        self._report(
            _("Hidden entries shown") if self.show_hidden else _("Hidden entries hidden"),
            severity="info",
        )

    def action_show_filter(self) -> None:
        self.set_class(True, "filtering")
        self.query_one("#files-filter", Input).focus()

    def action_clear_filter(self) -> None:
        if self.has_class("filtering"):
            self.filter_text = ""
            self.page = 0
            self.query_one("#files-filter", Input).value = ""
            self.set_class(False, "filtering")
            self.query_one(DataTable).focus()
            self._paint()
            return
        if self.has_class("peeking"):
            self.set_class(False, "peeking")
            self.peek = None
            self.query_one(DataTable).focus()
            return
        if self.has_class("helping"):
            self.set_class(False, "helping")

    def action_page_prev(self) -> None:
        self._move_page(-1)

    def action_page_next(self) -> None:
        self._move_page(1)

    def _move_page(self, delta: int) -> None:
        entries = self.visible_entries()
        pages = max(1, (len(entries) + self.page_rows - 1) // self.page_rows)
        self.page = min(max(0, self.page + delta), pages - 1)
        self._paint()

    def action_toggle_tree(self) -> None:
        self.set_class(not self.has_class("collapsed"), "collapsed")

    async def action_tree_narrow(self) -> None:
        await self._nudge_tree_width(-TREE_WIDTH_STEP)

    async def action_tree_widen(self) -> None:
        await self._nudge_tree_width(TREE_WIDTH_STEP)

    async def _nudge_tree_width(self, delta: int) -> None:
        """`[` / `]` — move the cap by one step, clamped, then persist through the one door.

        Same shape as BashRC Manager's save (`apps/bashrc/view.py`): the live config section is
        mutated and `ConfigService.save()` runs in a thread because it fsyncs. A nudge that cannot
        save reports rather than silently pretending it did (§9).
        """
        new = max(TREE_WIDTH_MIN, min(TREE_WIDTH_MAX, self._tree_width + delta))
        self._tree_width = new
        tree = self.query_one_optional(PathTree) if self._can_paint() else None
        if tree is not None:
            tree.styles.max_width = new
        service = getattr(self._desktop, "config_service", None)
        config = getattr(self._desktop, "config", None)
        if service is None or config is None:
            self._report(
                _("Tree width {width} not saved — no config service on this desktop").format(width=new),
                severity="warning",
            )
            return
        section = getattr(config, "files", None)
        if section is None:
            self._report(
                _("Tree width {width} not saved — no files config section").format(width=new),
                severity="warning",
            )
            return
        setattr(section, "tree_width", new)
        saved = await asyncio.to_thread(service.save)
        if self._torn_down:
            return
        if not saved:
            self._report(
                _("Tree width {width} not saved — the config file was not written").format(width=new),
                severity="warning",
            )

    def action_toggle_keys(self) -> None:
        self.set_class(not self.has_class("helping"), "helping")

    def action_toggle_preview(self) -> None:
        if self.has_class("peeking"):
            self.set_class(False, "peeking")
            self.peek = None
            self.query_one(DataTable).focus()
            return
        entry = self.current()
        if entry is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        self._preview(self._path / entry.name)

    def _preview(self, target: Path) -> None:
        """Bounded text read in a worker (§9: never an unbounded `open().read()`)."""
        self.run_worker(self._preview_worker(target), exclusive=True, group="files-peek")

    async def _preview_worker(self, target: Path) -> None:
        peek = await asyncio.to_thread(self._service.read_text, target)
        if not self._can_paint():
            return
        self.peek = peek
        self.set_class(True, "peeking")
        self._paint_detail()
        if peek.error:
            self._report(peek.error, severity="warning")

    # -- clipboard (§11 P9: the copy actions P4 deferred) -------------------------------------

    def action_copy_path(self) -> None:
        """`c` — the cursor row's full path, as data, onto the user's terminal clipboard."""
        entry = self.current()
        if entry is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        target = self._path / entry.name
        self._copy_osc52(str(target), _("path {value}").format(value=self._service.display_path(target)))

    def action_copy_name(self) -> None:
        """`C` — the row's name alone (the same truth the table shows, unsanitised: §9 confines
        *display* to the screen; the clipboard carries what the filesystem holds)."""
        entry = self.current()
        if entry is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        self._copy_osc52(entry.name, _("name {value}").format(value=entry.display))

    def _copy_osc52(self, text: str, subject: str) -> None:
        """One seam for every copy (§11 P9): the bounded OSC 52 helper writes through the app's
        own output channel, and the notification names the decision and the size — the subject
        line below is the row's already-on-screen display form, never raw clipboard text (§9)."""
        outcome = osc52.emit(self.app, text)
        if outcome.status is osc52.Status.COPIED:
            self._report(_("Copied {subject}").format(subject=subject), title=_("Clipboard"))
        elif outcome.status is osc52.Status.TOO_LARGE:
            self._report(
                _("{size} bytes is over the clipboard limit of {limit}; nothing was copied").format(
                    size=f"{outcome.payload_bytes:,}", limit=f"{osc52.MAX_CLIPBOARD_BYTES:,}"
                ),
                severity="warning", title=_("Clipboard"),
            )
        else:  # EMPTY: a row always has a name, but a view handed a blank says so rather than lying
            self._report(_("Nothing to copy"), severity="warning", title=_("Clipboard"))

    # -- changes: trash, rename, mkdir (§9) -----------------------------------------------------

    def action_trash_entry(self) -> None:
        """`d` — refuse first, confirm second, act third. Never `rmtree`, never a silent delete."""
        entry = self.current()
        if entry is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        target = self._path / entry.name
        verdict = self._service.guard(target)
        if not verdict:
            # §9: the boundary is a correctness requirement, so this is a refusal, not a warning shot.
            self._report(_("not allowed: {detail}").format(detail=verdict.detail), severity="error", title=_("Refused"))
            return
        shown = self._service.display_path(target)
        trash = self._service.display_path(self._service.trash_dir)
        self.app.push_screen(
            ConfirmScreen(_("Move to trash"), f"{shown}  →  {trash}"),
            lambda answer: self._confirm_trash(answer, target),
        )

    def _confirm_trash(self, answer: Optional[bool], target: Path) -> None:
        if not answer:
            self._report(_("Nothing was deleted"), severity="info")
            return
        self.run_worker(self._trash_worker(target), exclusive=True, group="files-change")

    async def _trash_worker(self, target: Path) -> None:
        result = await asyncio.to_thread(self._service.move_to_trash, target)
        self.results.append(result)
        if not self._can_paint():
            return  # pragma: no cover
        if result.ok:
            self.selected = None
            self._report(
                _("{name} moved to the trash").format(name=target.name), severity="info", title=_("Trashed")
            )
            self.reload()
        else:
            self._report(result.error or result.reason, severity="error", title=_("Not deleted"))
        self._rebase_watch()

    def action_new_folder(self) -> None:
        self.app.push_screen(
            PromptScreen(
                _("New folder"),
                _("Inside {dir}").format(dir=self._service.display_path(self._path)),
                hint=_("enter creates · esc cancels"),
            ),
            self._prompt_new_folder,
        )

    def _prompt_new_folder(self, name: str) -> None:
        if not name.strip():
            return  # cancelled, or nothing typed
        self.run_worker(
            self._change_worker(self._service.create_directory, self._path, name.strip()),
            exclusive=True,
            group="files-change",
        )

    def action_rename_entry(self) -> None:
        entry = self.current()
        if entry is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        self.app.push_screen(
            PromptScreen(
                _("Rename"),
                f"{self._service.display_path(self._path / entry.name)} →",
                placeholder=entry.name,
                hint=_("enter renames · esc cancels"),
            ),
            lambda text: self._prompt_rename(text, entry),
        )

    def _prompt_rename(self, text: str, entry: FileEntry) -> None:
        new_name = text.strip()
        if not new_name or new_name == entry.name:
            return
        source = self._path / entry.name
        # §11 P14: a rename onto an existing name is the one collision this phase confirms
        # rather than refuses. The collision is detected *before* anything mutates, the dialog
        # names the destination the user is about to overwrite, and the affirmative carries
        # that destination's identity — so `rename_over` re-checks it at the rename instant and
        # a path substituted while the dialog was up is refused, never destroyed. A free name
        # takes P4's ordinary unconfirmed path unchanged.
        collision = self._service.collision_for(self._path, new_name)
        if collision is not None:
            self._confirm_rename_overwrite(source, new_name, collision)
            return
        self.run_worker(
            self._change_worker(self._service.rename_entry, source, new_name),
            exclusive=True,
            group="files-change",
        )

    def _confirm_rename_overwrite(self, source: Path, new_name: str, collision) -> None:
        shown = self._service.display_path(collision.destination)
        kind = _("directory") if collision.is_dir else _("file")
        self.app.push_screen(
            ConfirmScreen(
                _("Replace {name}?").format(name=escape(new_name)),
                _("{path} is already a {kind}. Renaming over it replaces that name in one "
                  "atomic step — the existing {kind}'s contents are gone (a non-empty "
                  "directory refuses instead). Cancel changes nothing.").format(path=shown, kind=kind),
                hint=_("y replace · n/esc cancel"),
            ),
            lambda answer: self._rename_overwrite_choice(answer, source, new_name, collision),
        )

    def _rename_overwrite_choice(self, answer, source: Path, new_name: str, collision) -> None:
        if not answer:
            self._report(
                _("rename cancelled — the existing name stands untouched"),
                severity="info", title=_("Not changed"),
            )
            return
        # One affirmative, one worker: the identity the user was shown is the identity the
        # service re-checks before it dares to rename.
        self.run_worker(
            self._change_worker(
                self._service.rename_over, source, new_name, confirmed_to=collision.identity
            ),
            exclusive=True,
            group="files-change",
        )

    async def _change_worker(self, operation, *arguments, **keywords) -> None:
        """mkdir, rename, and the confirmed rename-over share the change path: a confined
        service call on a worker thread, then one refresh (§9: never on the loop, never silent)."""
        result = await asyncio.to_thread(operation, *arguments, **keywords)
        self.results.append(result)
        if not self._can_paint():
            return  # pragma: no cover
        if result.ok:
            self.reload()
        else:
            self._report(result.error or result.reason, severity="error", title=_("Not changed"))
        self._rebase_watch()

    # -- messages ---------------------------------------------------------------------------

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "files-filter":
            return
        self.filter_text = event.value
        self.page = 0
        self._paint()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "files-filter":
            self.query_one(DataTable).focus()

    def on_data_table_row_highlighted(self, event) -> None:
        table = self.query_one_optional(DataTable)
        if table is None:
            return
        entry = self.entry_at(table.cursor_row)
        if entry is not None:
            self.selected = entry

    def on_data_table_cell_selected(self, event) -> None:
        """`enter` on a row is the same action as clicking it (§7: keys first)."""
        self.action_open_entry()

    def on_tree_node_selected(self, event) -> None:
        path = event.node.data
        if path is not None and Path(str(path)) != self._path:
            self.navigate(path)

    # -- copy, move, open with (§11 P14: the mutation surface P4 deferred) -----------------------

    def action_copy_entry(self) -> None:
        """`y` — copy the row (file, or tree recursively) into a directory the prompt names."""
        self._begin_job("copy")

    def action_move_entry(self) -> None:
        """`v` — move the row into a directory the prompt names.

        Same-device, one `os.rename`. Cross-device is **refused** — P4's `EXDEV` precedent,
        recorded as P14's policy in `architecture/14` — because the convenient fallback
        (copy, then remove the source) is the unrestricted-delete shape §9 forbids, and a
        half-finished version of it is exactly how a file manager eats a user's data.
        """
        self._begin_job("move")

    def action_duplicate_entry(self) -> None:
        """`Y` — copy the row *into its own directory* under a fresh `(copy)` name.

        The one mutation whose destination is never typed: `unique_destination` owns the name,
        so this cannot clobber anything by construction, and no prompt (and no confirmation)
        stands between the user and a copy of their own file. `p4-gate`'s answer to "what does
        a copy *look like* when nothing exists yet to collide with".
        """
        entry = self.current()
        if entry is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        self._start_job("copy", self._path / entry.name, self._path, unique=True)

    def _begin_job(self, mode: str) -> None:
        """`y`/`v`: ask for the destination directory first; the job starts only on `enter`.

        An empty line or `esc` cancels *before* anything exists — the prompt is the consent,
        so there is no in-place copy hidden behind Enter (that is `Y`, its own key)."""
        entry = self.current()
        if entry is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        if self._job_running():
            self._report(_("the file manager is already copying or moving"), severity="warning",
                         title=_("Busy"))
            return
        self.app.push_screen(
            PromptScreen(
                (_("Copy {name}") if mode == "copy" else _("Move {name}")).format(name=entry.display),
                _("Destination directory for {path}:").format(
                    path=self._service.display_path(self._path / entry.name)
                ),
                placeholder=self._service.display_path(self._path),
                hint=_("type a directory · enter starts · esc cancels"),
            ),
            lambda text: self._prompt_job(text, mode, entry),
        )

    def _prompt_job(self, text: str, mode: str, entry: FileEntry) -> None:
        if not text.strip():
            return  # cancelled or empty: the job never started, nothing was touched
        self._start_job(mode, self._path / entry.name, self._service.expand(text.strip()))

    def _start_job(self, mode: str, source: Path, directory: Path, *, unique: bool = False) -> None:
        """Hand the worker its source and destination *directory*; naming the landing path is
        the service's job (`copy_into`/`unique_destination`), never string concatenation here."""
        self.run_worker(
            self._job_worker(mode, source, directory), exclusive=True, group="files-change"
        )

    async def _job_worker(self, mode: str, source: Path, directory: Path) -> None:
        """One job at a time, one hop per `to_thread` (§8: the walk never runs on the loop).

        The hop shape is the scan's: work in bounded batches, repaint the status line through
        the same throttle, honour cancellation at the top of every hop. The job — and, for a
        cancelled copy, its rollback (own partial tree only, into the trash) — lives in the
        service; this loop only stops feeding hops and closes the job exactly once.
        """
        service = self._service
        self._copy_id += 1
        job_id = self._copy_id
        self._active_copy = job_id
        job = None
        try:
            job = await asyncio.to_thread(service.open_job, mode, source, directory)
            if not getattr(job, "ok", False):
                self._finish_job(job, refused=True)
                return
            self._job = job
            self.set_class(True, "busy")
            while not job.exhausted:
                worker = self._worker()
                if (worker is not None and worker.is_cancelled) or self._copy_id != job_id:
                    # Superseded by a newer job, or the window is going away: a copy rolls
                    # back its own partial tree; a refused move wrote nothing at all.
                    self._finish_job(job, cancelled=True)
                    return
                batch = await asyncio.to_thread(job.next_batch)
                if self._copy_id != job_id:
                    # A newer job owns the state now. Close *this* one first: a job abandoned
                    # mid-copy still owes a rollback, or its half-written tree sits there with
                    # nobody watching it — and `close()` on an unfinished job performs exactly
                    # that rollback (its own output, through the trash, once).
                    job.close()
                    return  # the busy flag and the refresh belong to the newer job now
                self.progress_ticks += 1
                if self._can_paint():
                    now = time.monotonic()
                    if batch.exhausted or now - self._last_job_paint >= PROGRESS_MIN_SECONDS:
                        self._last_job_paint = now
                        self._paint_status(self._job_line(job, batch))
            self._finish_job(job)
        except Exception as error:  # noqa: BLE001 - a job must never take the window down (§6)
            LOG.exception("%s job failed", mode)
            self._finish_job(job, failed=True, error=f"{type(error).__name__}")

    def _finish_job(self, job, *, cancelled: bool = False, refused: bool = False,
                    failed: bool = False, error: str = "") -> None:
        """The one close path for both modes and all endings.

        The job's `close()` runs exactly once (idempotent by design — `result()` delegates to
        it); the busy flag drops only for the job that set it; every settled outcome — success,
        collision cancel, refusal, failure — lands in `job_reports` and the status report; and
        the listing refreshes once, so the watcher's coalesced pending refresh rides that same
        reload (§8)."""
        if job is not None and self._job is job:
            self._job = None
        if not self._can_paint():
            if job is not None:
                job.close()  # pragma: no cover - the window is gone; the fds still close
            return
        result = None
        if self._active_copy and job is not None:
            result = job.close()
            self.job_reports.append(result)
        if self._active_copy:
            self.set_class(False, "busy")
            self._active_copy = 0
        is_copy = job is not None and job.mode == "copy"
        # §11 P23 / P21's recorded word-order limit, now closed: the Copy/Move result sentences
        # are whole msgids per verb, not one template with a translated fragment in a slot —
        # a translator can reorder the full sentence. The title stays the standalone word
        # (`_("Copy")`/`_("Move")` are complete labels there, never embedded in grammar).
        verb = _("Copy") if is_copy else _("Move")
        if failed:
            self._report(error or _("the job failed; nothing was reported complete"),
                         severity="error", title=verb)
        elif cancelled:
            outcome = result.reason if result is not None and result.reason else ""
            self._report(
                (_("Copy cancelled{detail}; nothing was completed")
                 if is_copy else _("Move cancelled{detail}; nothing was completed")).format(
                    detail=": " + outcome if outcome else ""
                ),
                severity="info", title=verb,
            )
        elif result is not None:
            if refused and not result.ok:
                if not self._confirm_collision(job, result):
                    # nothing to confirm against (a refusal without collision facts): the
                    # honest answer is the refusal's own sentence, not a swallowed dialog.
                    self._report(result.error or result.reason, severity="error", title=verb)
            elif result.ok:
                self.selected = None
                # Genuine singular/plural: `ngettext` chooses by the file count, the count itself
                # stays a data slot (never a lookup key). §11 P21.
                files = ngettext("{count} file", "{count} files", result.files).format(count=result.files)
                self._report(
                    (_("Copy done — {files}, {bytes} bytes")
                     if is_copy else _("Move done — {files}, {bytes} bytes")).format(
                        files=files, bytes=f"{result.bytes:,}"
                    ),
                    severity="info", title=verb,
                )
            else:
                self._report(result.error or result.reason, severity="error", title=verb)
        # The job may have written entries the listing has not seen: one refresh covers it.
        self._pending_refresh = False
        self.reload()
        self._rebase_watch()

    def _confirm_collision(self, job, result) -> None:
        """The §11 P14 confirmation, raised by the service's refusal, not by a guess here.

        The collision the service refused against *is* the destination the user meant
        (directory arguments land under the entry's own name): the dialog names it and the
        facts, and a `y` re-runs the job with the destination identity the user just saw —
        the belt the service re-checks at the rename/publish instant (§9)."""
        collision = result.collision
        if collision is None:
            return False  # not a confirmable refusal (type mismatch, bounds): report it
        target = self._service.expand(job.destination)
        name = target.name
        if job.mode == "move":
            # A move is one rename: it replaces a file outright, and a directory only if the
            # target is empty — say exactly that, not "merge", which is a copy's word.
            consequence = (
                _("its contents are replaced") if not collision.is_dir
                else _("it must be empty to be replaced")
            )
        else:
            consequence = (
                _("the copy will merge into it") if collision.is_dir else _("its contents are replaced")
            )
        shown = self._service.display_path(collision.destination)
        self.app.push_screen(
            ConfirmScreen(
                _("Overwrite {name}?").format(name=escape(name)),
                _("{path} already exists — {consequence}. Cancel keeps both trees exactly as "
                  "they are.").format(path=shown, consequence=consequence),
                hint=_("y replace · n/esc cancel"),
            ),
            lambda answer: self._confirm_overwrite(answer, job, collision, target),
        )
        return True

    def _confirm_overwrite(self, answer, job, collision, target) -> None:
        if not answer:
            verb = _("Copy") if job.mode == "copy" else _("Move")
            self._report(
                _("cancelled — the destination already had that name; nothing was written"),
                severity="info", title=verb,
            )
            return
        # One retry through the same door, with the identity the user just confirmed.
        self.run_worker(
            self._overwrite_worker(job, collision.identity), exclusive=True, group="files-change"
        )

    async def _overwrite_worker(self, job, identity) -> None:
        service = self._service
        try:
            if job.mode == "move":
                result = await asyncio.to_thread(
                    service.move, job.source, job.destination, confirmed_to=identity
                )
                self.job_reports.append(result)
                ok, reason = result.ok, result.reason
                verb = _("Move")
                done_msg = _("Move done — replaced after confirmation")
                refused_msg = _("Move refused")
                detail = f"{job.destination}"
            else:
                result = await asyncio.to_thread(
                    self._confirm_copy_job, job, identity
                )
                self.job_reports.append(result)
                ok, reason = result.ok, result.reason
                verb = _("Copy")
                done_msg = _("Copy done — replaced after confirmation")
                refused_msg = _("Copy refused")
                detail = ""
        except Exception as error:  # noqa: BLE001 - report, never crash (§6)
            ok, reason = False, type(error).__name__
            verb, detail = _("Copy"), ""
            done_msg = _("Copy done — replaced after confirmation")
            refused_msg = _("Copy refused")
        if not self._can_paint():
            return
        if ok:
            self.selected = None
            self._report(done_msg, severity="info", title=verb)
        else:
            self._report(reason or refused_msg, severity="error", title=verb)
        self.reload()
        self._rebase_watch()

    def _confirm_copy_job(self, job, identity) -> CopyResult:
        """Re-drive the refused *exact-path* copy with the identity the user confirmed."""
        service = self._service
        retry = service._open_copy_job(job.source, job.destination, merge=True,
                                       confirmed_to=identity)
        if not getattr(retry, "ok", False):
            return retry.result()
        while not retry.exhausted:
            retry.next_batch()
        return retry.close()

    def _job_line(self, job, batch) -> str:
        """The in-flight copy/move status, built from the job's own counters (§8: no second
        progress framework — the busy flag and the one status line are the framework)."""
        shown = self._service.display_path(job.destination)
        progress = job.progress
        total = job.planned_files or progress.total_files
        pct = f" {progress.files * 100 // total}%" if total else ""
        return (
            f"[b]{escape(_('Copy') if job.mode == 'copy' else _('Move'))}[/b]  {escape(shown)}  "
            f"[dim]{progress.files}/{total} files · {progress.bytes:,} B{pct}[/dim]"
        )

    # -- open with… (§11 P14: the registry is the one app list, §3) ------------------------------

    def action_open_with(self) -> None:
        """`O` — list the registered apps that accept a path, and pick one.

        The candidates come from `DesktopContext.open_path_targets()` — the registry filtered
        on each app's own SPEC declaration — so this list is the registry's, never a second
        one (P16 can add discovered openers without touching this line), and launching happens
        by **registry id only**: the files app names no argv, no command strings, no shells (§9;
        `ctrl+r` remains the desktop's single typed-command door).
        """
        entry = self.current()
        if entry is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        if self._desktop is None:
            self._report(_("Open with needs the desktop"), severity="warning", title=_("Open with"))
            return
        targets = self._desktop.open_path_targets()
        if not targets:
            self._report(_("no registered app opens files"), severity="warning", title=_("Open with"))
            return
        target = self._path / entry.name
        if entry.kind is EntryKind.LINK:
            resolved = paths.resolve(target)
            if resolved is None:
                self._report(
                    _("{name} is a link that cannot be resolved").format(name=entry.display),
                    severity="error",
                )
                return
            target = resolved
        options = tuple((app_id, str(index + 1), title)
                        for index, (app_id, title) in enumerate(targets))
        self.app.push_screen(
            ChoiceScreen(
                _("Open {name} with").format(name=entry.display),
                _("Opens in a desktop application window — never a shell command (§9)."),
                options,
            ),
            lambda value: self._open_with_choice(value, target),
        )

    def _open_with_choice(self, value: Optional[str], target: Path) -> None:
        if value is None:
            return  # esc: nothing opens
        self._open_with(value, target)

    # -- reporting (§9: the user finds out, and it lands in the notification history) -------------

    def _report(self, message: str, *, severity: str = "info", title: str = _("Files")) -> None:
        """Route through the notification service when there is one (§5)."""
        level = Severity.coerce(severity)
        if self._desktop is not None:
            self._desktop.post_exit(message, title=title, severity=level, source="files")
            return
        self.app.notify(message, title=title, severity=_NOTIFY[severity], markup=False, timeout=6.0)


#: `App.notify`'s severity words are not `services.notify.Severity`'s values.
_NOTIFY = {"info": "information", "warning": "warning", "error": "error"}
