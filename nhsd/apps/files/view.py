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
from nhsd.util.text import fit, human_bytes
from nhsd.widgets.dialog import ConfirmScreen, PromptScreen

STATUS_PENDING = "[dim]listing…[/dim]"
# Short on purpose: the status line is one row of a 48-column window, and a progress message that gets
# clipped off the right-hand end is a progress message nobody sees. Counts only, no percentages invented.
STATUS_SCANNING = "[dim]listing {seen} · kept {kept}…[/dim]"
#: Repaint the progress line at most this often. Measured on a real pty: with a 100k directory the walk
#: is thousands of hops, and a status write on every one is a repaint storm — the *painting*, not the
#: filesystem, was what made the walk slow (§8: never repaint on a tick that produced no change worth
#: showing). Ten updates a second still counts up visibly.
PROGRESS_MIN_SECONDS = 0.1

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
    "[dim]enter open · backspace up · s sort(n s m t ↑↓) · r refresh · f filter · esc clear · t hidden · "
    "p peek · d trash · n new folder · m rename · h tree · c copy path · C copy name · , . page[/dim]"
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
    tail = f"  [dim]showing {shown} of {listing.seen} (capped)[/dim]" if listing.truncated else ""
    if shown == 0:
        return f"[b]{path}[/b]  [dim]empty[/dim]{tail}"
    return f"[b]{path}[/b]  {directories} dir, {others} file{tail}"


def sort_line(key: str, reverse: bool) -> str:
    """How the current sort is announced, so `s` is never a mystery."""
    return f"[dim]sort {key}{'↓' if reverse else '↑'}[/dim]"


def page_line(total: int, page_rows: int, page: int) -> str:
    """The paging state. `total` is the number of entries the current filter left."""
    pages = max(1, (total + page_rows - 1) // page_rows)
    if pages == 1:
        return f"[dim]{total} shown[/dim]"
    return f"[dim]page {page + 1}/{pages} · {page_rows}/page[/dim]"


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
        counts = "[dim]empty[/dim]"
    elif listing.truncated:
        counts = f"[dim]{kept:,}/{listing.seen:,} capped[/dim]"
    else:
        directories, others = listing.counts
        counts = f"{directories} dir, {others} file"
    arrow = "↓" if sort_reverse else "↑"
    # Field, direction and page in one segment: either all of it is readable or none of it is, rather
    # than a page number that cannot say which field it is paginating.
    code = SORT_CODES.get(sort_key, "n")
    marker = f"[dim]{code}{arrow}{page + 1}/{pages}[/dim]"
    if filter_text.strip():
        # A filter makes "0 dir, 2 file" an outright lie — that is the whole directory, not what is on
        # screen. The match count replaces the type counts rather than competing with them for columns,
        # because at 48 columns an extra segment is a segment somebody does not see.
        counts = f"[dim]{shown_total} of {len(listing.entries)} match[/dim]"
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
    window_title = "Files"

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
        width: 33%;
        min-width: 14;
        max-width: 28;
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
        Binding("enter", "open_entry", "Open"),
        Binding("backspace", "go_up", "Up"),
        Binding("s", "cycle_sort", "Sort"),
        Binding("r", "refresh", "Refresh"),
        Binding("f", "show_filter", "Filter"),
        Binding("escape", "clear_filter", "Clear"),
        Binding("t", "toggle_hidden", "Hidden"),
        Binding("p", "toggle_preview", "Peek"),
        Binding("d", "trash_entry", "Trash"),
        Binding("n", "new_folder", "New folder"),
        Binding("m", "rename_entry", "Rename"),
        Binding("h", "toggle_tree", "Tree"),
        # §11 P9: copy is what P4 left incomplete. `c` takes the cursor row's path, `C` its name —
        # plain printable chords because the table consumes no letters (the same reachability the
        # whole Files key set relies on). Measured in 8.2.8: a classic terminal sends Shift+C as the
        # byte 'C', which the parser names `"C"` — *not* `"upper_c"` (that name only arrives from
        # kitty-protocol clients) — so the binding is the capital letter itself (§0 P6's wire rule:
        # ask what byte the terminal sends, then what name the parser gives it).
        Binding("c", "copy_path", "Copy path"),
        Binding("C", "copy_name", "Copy name"),
        Binding("comma", "page_prev", "Prev page"),
        Binding("full_stop", "page_next", "Next page"),
        Binding("question_mark", "toggle_keys", "Keys"),
    ]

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

    # -- structure --------------------------------------------------------------------

    def compose(self):
        status = Static(STATUS_PENDING, id="files-status")
        # Indeterminate on purpose (§0 P4 addendum): the total is unknown until the walk ends, and a bar
        # that invents a percentage for a directory it has not finished reading would be a lie.
        progress = ProgressBar(total=None, show_percentage=False, show_eta=False, id="files-progress")
        filter_input = Input(placeholder="filter — type a name; escape clears it", id="files-filter")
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
        if self._scanning():
            self._pending_refresh = True
        else:
            self.reload()

    def _scanning(self) -> bool:
        return self._active_scan == self._scan_id and self._scan_id > 0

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
        note = "  [red](unreadable)[/red]" if entry.error else ""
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
        note = "[dim](truncated)[/dim]\n" if self.peek.truncated else ""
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

    # -- contextual actions (§11 P4) ---------------------------------------------------------

    def action_open_entry(self) -> None:
        """Directories in, files into the preview — the one action whose meaning follows the entry."""
        entry = self.current()
        if entry is None:
            self._report("Nothing selected", severity="warning")
            return
        target = self._path / entry.name
        if entry.kind is EntryKind.DIRECTORY:
            self.navigate(target)
            return
        if entry.kind is EntryKind.LINK:
            resolved = paths.resolve(target)
            if resolved is None:
                self._report(f"{entry.display} is a link that cannot be resolved", severity="error")
                return
            if is_directory(resolved):
                self.navigate(resolved)
                return
            self._preview(resolved)
            return
        self._preview(target)

    def action_go_up(self) -> None:
        parent = self._path.parent
        if parent == self._path:
            self._report("Already at the top of the filesystem", severity="warning")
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
            "Hidden entries shown" if self.show_hidden else "Hidden entries hidden",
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
            self._report("Nothing selected", severity="warning")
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
            self._report("Nothing selected", severity="warning")
            return
        target = self._path / entry.name
        self._copy_osc52(str(target), f"path {self._service.display_path(target)}")

    def action_copy_name(self) -> None:
        """`C` — the row's name alone (the same truth the table shows, unsanitised: §9 confines
        *display* to the screen; the clipboard carries what the filesystem holds)."""
        entry = self.current()
        if entry is None:
            self._report("Nothing selected", severity="warning")
            return
        self._copy_osc52(entry.name, f"name {entry.display}")

    def _copy_osc52(self, text: str, subject: str) -> None:
        """One seam for every copy (§11 P9): the bounded OSC 52 helper writes through the app's
        own output channel, and the notification names the decision and the size — the subject
        line below is the row's already-on-screen display form, never raw clipboard text (§9)."""
        outcome = osc52.emit(self.app, text)
        if outcome.status is osc52.Status.COPIED:
            self._report(f"Copied {subject}", title="Clipboard")
        elif outcome.status is osc52.Status.TOO_LARGE:
            self._report(
                f"{outcome.payload_bytes:,} bytes is over the clipboard limit of "
                f"{osc52.MAX_CLIPBOARD_BYTES:,}; nothing was copied",
                severity="warning", title="Clipboard",
            )
        else:  # EMPTY: a row always has a name, but a view handed a blank says so rather than lying
            self._report("Nothing to copy", severity="warning", title="Clipboard")

    # -- changes: trash, rename, mkdir (§9) -----------------------------------------------------

    def action_trash_entry(self) -> None:
        """`d` — refuse first, confirm second, act third. Never `rmtree`, never a silent delete."""
        entry = self.current()
        if entry is None:
            self._report("Nothing selected", severity="warning")
            return
        target = self._path / entry.name
        verdict = self._service.guard(target)
        if not verdict:
            # §9: the boundary is a correctness requirement, so this is a refusal, not a warning shot.
            self._report(f"not allowed: {verdict.detail}", severity="error", title="Refused")
            return
        shown = self._service.display_path(target)
        trash = self._service.display_path(self._service.trash_dir)
        self.app.push_screen(
            ConfirmScreen("Move to trash", f"{shown}  →  {trash}"),
            lambda answer: self._confirm_trash(answer, target),
        )

    def _confirm_trash(self, answer: Optional[bool], target: Path) -> None:
        if not answer:
            self._report("Nothing was deleted", severity="info")
            return
        self.run_worker(self._trash_worker(target), exclusive=True, group="files-change")

    async def _trash_worker(self, target: Path) -> None:
        result = await asyncio.to_thread(self._service.move_to_trash, target)
        self.results.append(result)
        if not self._can_paint():
            return  # pragma: no cover
        if result.ok:
            self.selected = None
            self._report(f"{target.name} moved to the trash", severity="info", title="Trashed")
            self.reload()
        else:
            self._report(result.error or result.reason, severity="error", title="Not deleted")
        self._rebase_watch()

    def action_new_folder(self) -> None:
        self.app.push_screen(
            PromptScreen(
                "New folder",
                f"Inside {self._service.display_path(self._path)}",
                hint="enter creates · esc cancels",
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
            self._report("Nothing selected", severity="warning")
            return
        self.app.push_screen(
            PromptScreen(
                "Rename",
                f"{self._service.display_path(self._path / entry.name)} →",
                placeholder=entry.name,
                hint="enter renames · esc cancels",
            ),
            lambda text: self._prompt_rename(text, entry),
        )

    def _prompt_rename(self, text: str, entry: FileEntry) -> None:
        if not text.strip() or text.strip() == entry.name:
            return
        self.run_worker(
            self._change_worker(self._service.rename_entry, self._path / entry.name, text.strip()),
            exclusive=True,
            group="files-change",
        )

    async def _change_worker(self, operation, *arguments) -> None:
        """mkdir and rename share the change path: confined service call, then one refresh (§9)."""
        result = await asyncio.to_thread(operation, *arguments)
        self.results.append(result)
        if not self._can_paint():
            return  # pragma: no cover
        if result.ok:
            self.reload()
        else:
            self._report(result.error or result.reason, severity="error", title="Not changed")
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

    # -- reporting (§9: the user finds out, and it lands in the notification history) -------------

    def _report(self, message: str, *, severity: str = "info", title: str = "Files") -> None:
        """Route through the notification service when there is one (§5)."""
        level = Severity.coerce(severity)
        if self._desktop is not None:
            self._desktop.post_exit(message, title=title, severity=level, source="files")
            return
        self.app.notify(message, title=title, severity=_NOTIFY[severity], markup=False, timeout=6.0)


#: `App.notify`'s severity words are not `services.notify.Severity`'s values.
_NOTIFY = {"info": "information", "warning": "warning", "error": "error"}
