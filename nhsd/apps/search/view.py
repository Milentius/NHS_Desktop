"""The search window (§11 P15: keyboard-first query over the path index, bounded/paged results).

Four rules from the architecture decide the shape of this widget:

* **the index is built off the loop** (§8). Cold builds, warm deltas, and queries all run as
  resumable hops — `asyncio.to_thread` per `IndexBuild`/`DeltaWalk`/`QueryWalk` batch — with
  the view's P4 supersession idiom (`_index_id`/`_query_id`) so a cancelled or replaced
  worker cannot paint into a state it no longer owns;
* **hits are data, not widgets** (§8). Ranking returns at most `search.candidates` rows and
  the table materialises at most `search.page_rows` of them; a 100,000-path index costs one
  page of rows on screen, not one widget per indexed path;
* **opening rides P14** (§3, §9). A file result opens through the registry's own opener list
  via `DesktopContext.open_with(spec_id, path=…)` — never a shell, never `find`, never an
  argv; a directory result browses *inside* this index (§2: an app names no other app);
* **the keyboard is the primary interface** (§7). The query box owns typing; `down`/`up`
  cross into the results table; every remaining key is one the table consumes none of —
  the exact P4 reachability rule. `?` lists the keys inside this window.
"""

from __future__ import annotations

import asyncio
import re
import time
from functools import partial
from pathlib import Path
from typing import Optional, Sequence

from rich.markup import escape
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Input, ProgressBar, Static
from textual.worker import NoActiveWorker, get_current_worker

from nhsd.services.files import DirectoryWatch
from nhsd.services.search import (
    BUILDING,
    READY,
    TRUNCATED,
    DeltaResult,
    IndexStatus,
    SearchRow,
    SearchService,
)
from nhsd.util import osc52
from nhsd.util import paths
from nhsd.util.i18n import _, ngettext
from nhsd.util.text import fit
from nhsd.widgets.dialog import ChoiceScreen

#: Repaint the build-progress line at most this often — the file manager measured that the
#: *painting* was the cost, not the walk (§8), and the same trap stands here with a bigger
#: tree. Deliberately a local copy: apps may not import each other (§2).
PROGRESS_MIN_SECONDS = 0.1

STATUS_PENDING = "[dim]" + _("index…") + "[/dim]"

KEY_HINT = (
    "[dim]"
    + _(
        "type to search · down/up results · enter open (dir: list it) · backspace leave dir · "
        "r rebuild · f query box · , . page · c copy path · O open with · esc clear · ? keys"
    )
    + "[/dim]"
)

_MARKUP_TAGS = re.compile(r"\[/?[a-z#/=0-9 ]*\]")


def plain_length(text: str) -> int:
    """Columns a marked-up segment will actually draw (`Static` clips at the *rendered* width)."""
    return len(_MARKUP_TAGS.sub("", text or ""))


def build_service(desktop) -> SearchService:
    """The view's service, assembled from what the desktop already owns (§3: one config file).

    The index walk reuses the *file service's* scanning discipline (`files.scan_batch` hops,
    P4's classification), so the two apps cannot disagree about how loudly they touch the
    disk. No second settings read and no second root list: `search.*` is the schema's, the
    exclusions are the service's."""
    config = getattr(desktop, "config", None)
    search = getattr(config, "search", None) if config is not None else None
    files = getattr(desktop, "files", None)
    return SearchService(search, files)


def freshness_word(status: Optional[IndexStatus]) -> str:
    """One phrase for how live the index is — the visible freshness indication P15 asks for."""
    if status is None:
        return _("index unknown")
    if status.state == BUILDING:
        return _("indexing {count} paths…").format(count=f"{status.entries:,}")
    if status.state == "error":
        # `last_error` is service/DB error text (data), inserted into the marked sentence.
        return _("index unavailable: {error}").format(error=status.last_error or _("error"))
    if status.state == "no-roots":
        return _("no usable search roots (search.roots)")
    stamp = ""
    if status.updated_at:
        stamp = f" · {time.strftime('%H:%M', time.localtime(status.updated_at))}"
    capped = _(" (capped)") if status.capped else ""
    return _("{count} paths indexed{capped}").format(count=f"{status.entries:,}", capped=capped) + stamp


def status_segments(
    status: Optional[IndexStatus],
    *,
    query: str,
    rows: int,
    page: int,
    pages: int,
    capped: bool,
    browsing: Optional[Path],
    query_ms: float,
) -> list[str]:
    """The status line as ordered segments, priority first (§0 P4's lesson: drop whole
    segments, never clip the tail). Where we are browsing, then the answer the user typed
    for, then paging, then index freshness behind it all."""
    segments: list[str] = []
    if browsing is not None:
        segments.append(f"[b]{escape(fit(paths.shorten(browsing), 24))}[/b]")
    if query:
        # Genuine singular/plural: `ngettext` chooses by row count; the count itself is a data slot.
        shown = ngettext("{count} match", "{count} matches", rows).format(count=f"{rows:,}")
        if capped:
            shown += _(" (capped)")
        if query_ms:
            shown += _(" · {ms}ms").format(ms=f"{query_ms:.0f}")
        segments.append(f"[cyan]{escape(shown)}[/cyan]")
    elif rows:
        segments.append(f"[cyan]{escape(_('{count} in folder').format(count=f'{rows:,}'))}[/cyan]")
    if rows and pages > 1:
        segments.append("[dim]" + _("page {page}/{pages}").format(page=page + 1, pages=pages) + "[/dim]")
    if status is not None and status.state == BUILDING:
        segments.append(f"[dim]{escape(freshness_word(status))}[/dim]")
    elif not query:
        segments.append(f"[dim]{escape(freshness_word(status))}[/dim]")
    return segments


def join_segments(segments: Sequence[str], width: int) -> str:
    """Drop the segments the window cannot carry, whole and in priority order (§7: a clipped
    page marker is worse than none). Local because apps do not import each other (§2)."""
    if not segments:
        return STATUS_PENDING
    if width <= 0:
        return "  ".join(segments)
    kept: list[str] = []
    used = 0
    for segment in segments:
        cost = plain_length(segment) + (2 if kept else 0)
        if used + cost > width and kept:
            break
        kept.append(segment)
        used += cost
    return "  ".join(kept)


class SearchView(Vertical):
    window_title = _("Search")

    DEFAULT_CSS = """
    SearchView {
        width: 1fr;
        height: 1fr;
    }
    SearchView > #search-status {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    SearchView > #search-progress {
        width: 1fr;
        height: 1;
        padding: 0 1;
        display: none;
    }
    SearchView.busy > #search-progress {
        display: block;
    }
    SearchView > #search-query {
        width: 1fr;
        height: 1;
    }
    SearchView > #search-body {
        width: 1fr;
        height: 1fr;
    }
    SearchView > #search-body > DataTable {
        width: 1fr;
        height: 1fr;
    }
    SearchView > #search-body > #search-hint {
        width: 1fr;
        height: 1fr;
        padding: 1 2;
        display: none;
    }
    SearchView.hintshown > #search-body > DataTable {
        display: none;
    }
    SearchView.hintshown > #search-body > #search-hint {
        display: block;
    }
    SearchView > #search-help {
        width: 1fr;
        height: 1;
        padding: 0 1;
        display: none;
    }
    SearchView.helping > #search-help {
        display: block;
    }
    """

    # `down`/`up` reach the view only while the *input* holds focus (the table binds both
    # itself, and bindings resolve from the focused widget outward — §0 P4's rule again).
    # Letters are unreachable while typing, which is correct: in a query box, letters are
    # the query; `r`,`c`,`,`,`.`,`O` work in the results table exactly like in Files.
    BINDINGS = [
        # C2 ruling R4: the priority `ctrl+w` close, the Files mechanism verbatim — the query
        # `Input` binds ctrl+w (cut-word-left) and would otherwise eat the window's close (§1:
        # one close path, posted as the window's own message).
        Binding("ctrl+w", "close_window_request", _("Close"), priority=True),
        Binding("enter", "open_result", _("Open")),
        Binding("backspace", "leave_directory", _("Up")),
        Binding("down", "focus_results", _("Results")),
        Binding("up", "focus_results_last", _("Results")),
        Binding("escape", "clear_query", _("Clear")),
        Binding("r", "refresh_index", _("Rebuild")),
        Binding("f", "focus_query", _("Query")),
        Binding("comma", "page_prev", _("Prev page")),
        Binding("full_stop", "page_next", _("Next page")),
        Binding("O", "open_with", _("Open with")),
        Binding("c", "copy_path", _("Copy path")),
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

    def __init__(self, service: SearchService, *, desktop: object = None) -> None:
        super().__init__()
        self._service = service
        self._desktop = desktop
        # What the workers have produced. The view renders facts the service already holds (§1).
        self.status: Optional[IndexStatus] = None
        self.rows: list[SearchRow] = []
        self.page = 0
        self.page_rows = max(1, service.settings.page_rows)
        self.selected: Optional[SearchRow] = None
        self.query_text = ""
        self.browsing: Optional[Path] = None
        self.last_query_ms = 0.0
        self.last_batch_capped = False
        # Counters, never wall-clock assertions: the suite must not depend on this box's speed.
        self.build_ticks = 0
        self.query_ticks = 0
        self.delta_ticks = 0
        self.delta_results: list[DeltaResult] = []
        self.opened: list[str] = []  # standalone fallback: what *would* have opened (tests)
        self._index_id = 0
        self._active_index = 0
        self._query_id = 0
        self._active_query = 0
        self._torn_down = False
        self._last_progress_paint = 0.0
        self._pending_deltas: set[str] = set()
        self._delta_running = False
        self._root_watches: list[DirectoryWatch] = []
        self._browse_watch: Optional[DirectoryWatch] = None

    # -- structure --------------------------------------------------------------------

    def compose(self):
        yield Static(STATUS_PENDING, id="search-status")
        # Indeterminate: a cold build cannot know its total before walking it, and a bar that
        # invents a percentage would be a lie — the *numbers* in the status line carry it (§11 P4).
        yield ProgressBar(total=None, show_percentage=False, show_eta=False, id="search-progress")
        # A height-1 Input inside a tall-bordered box leaves zero content rows unless it carries
        # `-textual-compact`; 8.2.8 drops `classes=` in the constructor, so add it after (§0 P7;
        # SEARCHBOX-1).
        query_input = Input(placeholder=_("search file names and paths…"), id="search-query")
        query_input.add_class("-textual-compact")
        yield query_input
        yield Horizontal(
            # `cursor_color` aside, 8.2.8 renders str cells as markup: every name/path below
            # goes through `escape()` before it reaches a row (§9).
            DataTable(zebra_stripes=True, id="search-results"),
            Static("", id="search-hint"),
            id="search-body",
        )
        yield Static(KEY_HINT, id="search-help")

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("name", "type", "path")
        self.start_index()
        box = self.query_one_optional(Input)
        if box is not None:
            box.focus()

    def initial_focus(self) -> Input:
        """The window's keyboard starts in the query box (§4's `focus_content` hand-over):
        a search app that swallows the first keystroke into a table is a search app whose
        first keystroke is lost."""
        return self.query_one(Input)

    def on_unmount(self) -> None:
        """No timer, no watcher, and no finishing worker may outlive the window (§7).

        `is_mounted` is not the guard (measured, §0 P4): children are removed before the
        parent is told, so the view keeps its own teardown flag, every paint path checks it,
        and the watchers are stopped *here*, explicitly, rather than left to the framework."""
        self._torn_down = True
        for watch in self._root_watches:
            watch.stop()
        if self._browse_watch is not None:
            self._browse_watch.stop()
        for worker in self.workers:
            worker.cancel()

    def _can_paint(self) -> bool:
        return self.is_mounted and not self._torn_down

    def _worker(self):
        try:
            return get_current_worker()
        except NoActiveWorker:
            return None

    # -- the index build (§8: resumable hops, one worker owns the view) --------------------

    def start_index(self) -> None:
        """Plan the walk and run every owed root build in one exclusive worker."""
        self._index_id += 1
        self.run_worker(self._index_worker(self._index_id), exclusive=True, group="search-index")

    def _index_busy(self) -> bool:
        return self._index_id > 0 and self._active_index == self._index_id

    async def _index_worker(self, index_id: int) -> None:
        self._active_index = index_id
        self.set_class(True, "busy")
        self._paint_status()
        try:
            plan = await asyncio.to_thread(self._service.plan)
            if self._superseded(index_id):
                return
            for warning in plan.warnings:
                self._report(warning, severity="warning", title=_("Search roots"))
            self.status = plan.status
            if plan.status is not None and plan.status.last_error:
                # §6: recovery is silent by outcome and loud by report — the user learns the
                # index was unusable and rebuilt, and no dialog stands between them and it.
                self._report(plan.status.last_error, severity="warning", title=_("Search index"))
            self._paint_status()
            for root in plan.builds:
                # An abandoned root keeps its `building` row; the next plan re-queues it (§8).
                if self._superseded(index_id):
                    return
                build = await asyncio.to_thread(self._service.start_build, root)
                if self._superseded(index_id):
                    return
                if build is None:
                    self._report(
                        _("{root}: the index store could not open — check the cache directory").format(
                            root=paths.shorten(root.written)
                        ),
                        severity="error", title=_("Search index"),
                    )
                    continue
                try:
                    while not build.exhausted:
                        worker = self._worker()
                        if worker is not None and worker.is_cancelled:
                            return  # the window is going away, or a rebuild replaced this one
                        batch = await asyncio.to_thread(build.next_batch, self._batch_size())
                        self.build_ticks += 1
                        if self._superseded(index_id):
                            return
                        now = time.monotonic()
                        if now - self._last_progress_paint >= PROGRESS_MIN_SECONDS:
                            self._last_progress_paint = now
                            self._paint_build_progress(batch)
                finally:
                    build.close()  # the open scandir is released on every exit path (§8)
                settled = await asyncio.to_thread(self._service.finish_build, root, build)
                if self._superseded(index_id):
                    return
                self.status = settled
            # Explicit on-demand refresh (§11 P15: "on-demand elsewhere"): a change made while
            # this window was closed is invisible to a fresh watcher, so every *ready* root's
            # top level queues one bounded delta. Enumeration is capped and hop-driven; this
            # is on-open work, not a timer — nothing here re-walks on the clock.
            if self.status is not None:
                for state in self.status.roots:
                    if state.status in (READY, TRUNCATED):
                        self._pending_deltas.add(state.path)
        finally:
            # Close the bookkeeping even on cancellation: a cancelled hop leaves no lock, no
            # open scandir, and the root's `building` row that `plan()` will re-queue (§8).
            if self._active_index == index_id:
                self._active_index = 0
                if self._can_paint():
                    self.set_class(False, "busy")
                    self._paint_status()
        if not self._can_paint() or self._superseded(index_id):
            return
        self._start_watchers()
        self._flush_pending_deltas()

    def _batch_size(self) -> int:
        """Hop size rides the *file service's* `files.scan_batch` (§8: one walking rhythm;
        this feature does not get to raise a global cap to suit itself)."""
        return max(50, self._service.files.settings.scan_batch)

    def _superseded(self, index_id: int) -> bool:
        return self._index_id != index_id or not self._can_paint()

    def _paint_build_progress(self, batch) -> None:
        status = self.query_one_optional("#search-status", Static)
        if status is None:
            return
        text = (
            f"[dim]indexing {batch.total:,} · queued {batch.queued} dirs"
            + (" · capped[/dim]" if batch.truncated else "[/dim]")
        )
        status.update(text)

    # -- watchers (§8: notification, never a poll over the tree) ------------------------------

    def _start_watchers(self) -> None:
        """One `DirectoryWatch` per accepted root, plus at most one for the browsed directory.

        The cap is structural, not polite: each watch holds exactly *one* path (P4's wrapper
        refuses `add_paths` accumulation by replacing the monitor), the accepted roots are
        already capped at `MAX_SEARCH_ROOTS` by the schema, and the browse watch re-points
        instead of stacking. Every one of them is stopped in `on_unmount` (§7)."""
        for watch in self._root_watches:
            watch.stop()
        self._root_watches = []
        for index, root in enumerate(self._service.roots().accepted):
            watch = DirectoryWatch(
                self,
                root.written,
                partial(self._on_directory_changed, root.written),
                seconds=self._service.files.settings.watch_seconds,
                name=f"search-watch-root-{index}",
            )
            watch.start()
            self._root_watches.append(watch)

    def _ensure_browse_watch(self) -> None:
        if self.browsing is None:
            if self._browse_watch is not None:
                self._browse_watch.stop()
            return
        if self._browse_watch is None:
            self._browse_watch = DirectoryWatch(
                self,
                self.browsing,
                partial(self._on_directory_changed, self.browsing),
                seconds=self._service.files.settings.watch_seconds,
                name="search-watch-browse",
            )
        else:
            self._browse_watch.set_path(self.browsing)  # re-point, never stack (§8)
        self._browse_watch.start()

    def watched_directories(self) -> tuple[str, ...]:
        """§11 P13 / §9: what this window's watchers will actually `os.stat()` — the same
        read-only audit hook the Files window answers, so the About panel reports the search
        watcher truthfully while this window is open, with no second watcher and no poller."""
        watched: list[str] = []
        for watch in self._root_watches:
            if watch.running:
                watched.extend(str(path) for path in watch.watched)
        if self._browse_watch is not None and self._browse_watch.running:
            watched.extend(str(path) for path in self._browse_watch.watched)
        return tuple(watched)

    def _on_directory_changed(self, directory: Path) -> None:
        """A watched root (or the browsed directory) moved. Coalesced, never concurrent:
        a change during running work folds into that work's end — Files' idiom verbatim
        (§8: one refresh, not one per notification)."""
        self._pending_deltas.add(str(directory))
        if self._index_busy() or self._delta_running:
            return  # the running worker's own end will flush this set
        self._flush_pending_deltas()

    def _flush_pending_deltas(self) -> None:
        if not self._pending_deltas or self._delta_running or not self._can_paint():
            return
        self.run_worker(self._delta_worker(), exclusive=True, group="search-delta")

    async def _delta_worker(self) -> None:
        self._delta_running = True
        self.set_class(True, "busy")
        changed = False
        try:
            while self._pending_deltas:
                directory = Path(self._pending_deltas.pop())
                walk = self._service.start_delta(directory)
                try:
                    while True:
                        worker = self._worker()
                        if worker is not None and worker.is_cancelled:
                            return
                        batch = await asyncio.to_thread(walk.next_batch, self._batch_size())
                        self.delta_ticks += 1
                        if not self._can_paint():
                            return
                        if batch.error or batch.truncated:
                            if batch.result is not None:
                                self.delta_results.append(batch.result)
                            if batch.truncated:
                                self._report(
                                    _("{dir} changed more than the index can hold — press r after "
                                      "shrinking, or raise search.max_entries").format(
                                        dir=paths.shorten(directory)
                                    ),
                                    severity="warning", title=_("Search index"),
                                )
                            else:
                                self._report(batch.error, severity="warning", title=_("Search index"))
                            break
                        if batch.done:
                            if batch.result is not None:
                                self.delta_results.append(batch.result)
                                changed = changed or bool(
                                    batch.result.added or batch.result.removed
                                )
                            break
                finally:
                    walk.close()
            settled = await asyncio.to_thread(self._service.status)
            if not self._can_paint():
                return
            self.status = settled
            self._paint_status()
            if self._current_query() and changed:
                # The visible answer to "where is that file?" just changed under the user:
                # re-run the query so the page matches the delta. It re-queries; it never
                # re-walks (§8).
                self.run_query()
        finally:
            self._delta_running = False
            if self._can_paint() and not self._index_busy():
                self.set_class(False, "busy")
            # An event that landed between the loop's last pop and this flag flip would
            # otherwise wait for a notification that already happened: flush once more.
            if self._pending_deltas:
                self._flush_pending_deltas()

    # -- the query (§8: bound, paged, off the loop) -------------------------------------------

    def _current_query(self) -> str:
        return self.query_text.strip()

    def run_query(self) -> None:
        """Re-run the current query (after a delta) without touching the input box."""
        self._search(self._current_query())

    def _search(self, text: str) -> None:
        self._query_id += 1
        self.run_worker(self._query_worker(self._query_id, text), exclusive=True, group="search-query")

    async def _query_worker(self, query_id: int, text: str) -> None:
        self._active_query = query_id
        started = time.perf_counter()
        # Constructing the walk touches nothing; every hop below is one bounded to_thread
        # call, so even a cold cache-size miss cannot freeze the loop (§8).
        walking = self._service.query(text, browse=self.browsing)
        try:
            while True:
                worker = self._worker()
                if (worker is not None and worker.is_cancelled) or self._query_id != query_id:
                    return  # a newer keystroke owns the answer now (§8: superseded, not queued)
                batch = await asyncio.to_thread(walking.next_batch)
                self.query_ticks += 1
                if self._query_id != query_id or not self._can_paint():
                    return
                self.last_batch_capped = batch.capped
                if batch.error:
                    self.rows = []
                    self._report(batch.error, severity="error", title=_("Search index"))
                    self._paint()
                    return
                if batch.done:
                    break
                self._paint_status()
        finally:
            walking.close()
        if self._query_id != query_id or not self._can_paint():
            return
        self._active_query = 0
        self.rows = list(batch.ranked)
        self.last_query_ms = (time.perf_counter() - started) * 1000.0
        self.page = 0
        self._paint()

    # -- rendering (§8: bounded, paged) -----------------------------------------------------

    def page_slice(self) -> list[SearchRow]:
        start = self.page * self.page_rows
        return self.rows[start : start + self.page_rows]

    def row_at(self, index: Optional[int]) -> Optional[SearchRow]:
        window = self.page_slice()
        if index is None or not window or index < 0 or index >= len(window):
            return None
        return window[index]

    def current(self) -> Optional[SearchRow]:
        """Whichever row the cursor is actually on — actions read the live cursor, never a
        stale cache (the Files lesson: a cache goes stale exactly while a repaint runs)."""
        if not self._can_paint():
            return self.selected
        table = self.query_one_optional(DataTable)
        if table is None:
            return self.selected
        return self.row_at(table.cursor_row)

    def _paint(self) -> None:
        if not self._can_paint():
            return
        pages = max(1, (len(self.rows) + self.page_rows - 1) // self.page_rows)
        self.page = min(max(0, self.page), pages - 1)
        window = self.page_slice()
        wanted = self.selected.path if self.selected else None
        table = self.query_one_optional(DataTable)
        if table is None:
            return
        hint = self._hint_text()
        if hint is not None:
            # The empty state and the no-results state: one Static replaces the table for
            # the duration — a widget per row is banned either way (§8), and *zero* rows
            # with a clear sentence beats a spinner over nothing.
            box = self.query_one_optional("#search-hint", Static)
            if box is not None:
                box.update(hint)
            self.set_class(True, "hintshown")
            self._paint_status()
            return
        self.set_class(False, "hintshown")
        table.clear()
        for row in window:
            table.add_row(*self._row_cells(row), key=row.path)
        if window:
            present = [row.path for row in window]
            index = present.index(wanted) if wanted in present else 0
            table.move_cursor(row=index)
        self._paint_status()

    def _row_cells(self, row: SearchRow) -> tuple:
        name = escape(fit(row.display, 32))
        if row.marker:
            name += f" {row.marker}"
        kind = "dir" if row.is_dir else ("link" if row.is_link else "file")
        parent = row.path.rsplit("/", 1)[0] or "/"
        where = escape(fit(paths.shorten(Path(parent)), 30))
        return (name, kind, where)

    def _hint_text(self) -> Optional[str]:
        """The empty state and the no-results state, in one honest place (§6: never blank)."""
        if not self._current_query() and self.browsing is None:
            if self.status is None:
                return "[dim]" + _("opening the file index…") + "[/dim]"
            if self.status.state == BUILDING:
                return (
                    "[dim]"
                    + _(
                        "indexing files in the background — keep typing; results appear "
                        "as the index grows"
                    )
                    + "[/dim]"
                )
            if self.status.state == "no-roots":
                return (
                    "[yellow]" + _("no usable search roots") + "[/yellow]\n"
                    + "[dim]"
                    + _(
                        "search.roots names the directories the index may walk; the "
                        "default is $HOME"
                    )
                    + "[/dim]"
                )
            return "[dim]" + escape(freshness_word(self.status)) + _(" — type above to search") + "[/dim]"
        if not self.rows:
            shown = escape(fit(self._current_query(), 24))
            if self.browsing is not None:
                return "[dim]" + _("nothing in this directory matches {query}").format(query=shown) + "[/dim]"
            if self.status is not None and self.status.state == BUILDING:
                return (
                    "[dim]"
                    + _("nothing indexed matches {query} yet — the index is still building").format(query=shown)
                    + "[/dim]"
                )
            return (
                "[dim]" + _("no indexed path matches {query}").format(query=shown) + "[/dim]\n"
                + "[dim]"
                + _(
                    "try fewer letters: the index covers names and paths under the "
                    "configured roots only, by design"
                )
                + "[/dim]"
            )
        return None

    def _paint_status(self) -> None:
        if not self._can_paint():
            return
        status = self.query_one_optional("#search-status", Static)
        if status is None:
            return
        pages = max(1, (len(self.rows) + self.page_rows - 1) // self.page_rows)
        segments = status_segments(
            self.status,
            query=self._current_query(),
            rows=len(self.rows),
            page=self.page,
            pages=pages,
            capped=self.last_batch_capped,
            browsing=self.browsing,
            query_ms=self.last_query_ms,
        )
        status.update(join_segments(segments, self.region.width))

    def on_resize(self, event) -> None:
        # The first paint can land before the widget knows its own width; a narrower window
        # must drop whole segments, not clip the page marker off the tail (§7, §0 P4).
        self._paint_status()

    # -- actions -------------------------------------------------------------------------------

    def action_focus_query(self) -> None:
        box = self.query_one_optional(Input)
        if box is not None:
            box.focus()

    def action_focus_results(self) -> None:
        self._focus_table(0)

    def action_focus_results_last(self) -> None:
        self._focus_table(max(0, len(self.page_slice()) - 1))

    def _focus_table(self, row: int) -> None:
        if not self.rows:
            return
        # The hint state may have hidden the table; restoring rows and focus must happen in
        # one shot, and focusing a widget only takes effect once layout has landed (§0 P4).
        self.set_class(False, "hintshown")
        self._paint()
        table = self.query_one_optional(DataTable)
        if table is None:
            return
        table.focus()
        table.move_cursor(row=min(max(0, row), max(0, len(self.page_slice()) - 1)))

    def action_page_prev(self) -> None:
        self._move_page(-1)

    def action_page_next(self) -> None:
        self._move_page(1)

    def _move_page(self, delta: int) -> None:
        pages = max(1, (len(self.rows) + self.page_rows - 1) // self.page_rows)
        self.page = min(max(0, self.page + delta), pages - 1)
        self._paint()

    def action_clear_query(self) -> None:
        """`esc` cycles focus without a mouse: clear text → leave a browsed directory →
        results table → query box. A keyboard user must never be trapped in the text
        widget — that is how the desktop's `q` starts looking broken (§7)."""
        box = self.query_one_optional(Input)
        if box is not None and box.value:
            box.value = ""  # fires Input.Changed → the empty state repaints through one path
            return
        if self.browsing is not None:
            self.action_leave_directory()
            return
        table = self.query_one_optional(DataTable)
        if table is not None and table.has_focus:
            self.action_focus_query()
            return
        # From the box with nothing to clear: `esc` hands the keyboard to the results —
        # otherwise focus could never leave the text widget without a mouse, and §7 says
        # the desktop's `q` (which a focused input legitimately swallows as text) has to
        # stay reachable by keys alone.
        if self.rows:
            self._focus_table(0)

    def action_toggle_keys(self) -> None:
        self.set_class(not self.has_class("helping"), "helping")

    def action_refresh_index(self) -> None:
        """`r`: re-plan and rebuild what is *owed* — never an unconditional full rewalk.

        `plan()` re-queues pending/interrupted roots and leaves `ready` ones alone (§8: no
        periodic full rewalks, and this key is not a timer in disguise either); roots whose
        watched directories moved were already updated by the deltas."""
        self.start_index()
        self._report(_("index rebuild started"), severity="info")

    def action_copy_path(self) -> None:
        row = self.current()
        if row is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        outcome = osc52.emit(self.app, row.path)
        if outcome.status is osc52.Status.COPIED:
            self._report(_("Copied path of {name}").format(name=row.display), title=_("Clipboard"))
        elif outcome.status is osc52.Status.TOO_LARGE:
            self._report(
                _("{size} bytes is over the clipboard limit of {limit}; nothing was copied").format(
                    size=f"{outcome.payload_bytes:,}", limit=f"{osc52.MAX_CLIPBOARD_BYTES:,}"
                ),
                severity="warning", title=_("Clipboard"),
            )

    # -- opening (§11 P14: the registry's own door, the only one this app may knock on) ---------

    def action_open_result(self) -> None:
        row = self.current()
        if row is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        self.run_worker(self._open_worker(row), exclusive=False)

    async def _open_worker(self, row: SearchRow) -> None:
        # A link follows its target first, then takes the same door — the file manager's rule
        # (P4/P14), answered with the same two helpers: resolve, then the open-time truth.
        target = paths.resolve(row.path) or paths.absolute(row.path)
        exists, is_dir = await asyncio.to_thread(self._service.check_target, target)
        if not exists:
            # The index raced reality; reality wins. Say so, forget the row (and its subtree
            # if the database still believed it was a directory), and re-paint from truth.
            await asyncio.to_thread(self._service.forget_path, row.path)
            self.rows = [candidate for candidate in self.rows if candidate.path != row.path]
            if self._can_paint():
                self._report(
                    _("{name} no longer exists — removed from the index").format(name=row.display),
                    severity="warning",
                    title=_("Gone"),
                )
                self._paint()
            return
        if is_dir:
            if row.is_link:
                # A link to a directory: stored, never walked (the §9/§11 P15 rule), so the
                # index genuinely has no children of it to list. Say the true thing.
                self._report(
                    _("{name} is a link to a directory — the index stores links but "
                      "never walks them, so it has no contents to list").format(name=row.display),
                    severity="info",
                    title=_("Search"),
                )
                return
            if self._can_paint():
                self.enter_directory(row.path)
            return
        self._open_file(str(target))

    def _open_file(self, path: str) -> None:
        """Hand the path to the desktop through the open-with door (registry id only, §9).

        Standalone — no desktop context, the window-mounted unit tests — there is no app to
        open with, so the honest fallback records the open intent where a test can read it,
        exactly like the file manager's preview fallback records its bounded read."""
        if self._desktop is None:
            self.opened.append(path)
            return
        targets = self._desktop.open_path_targets()
        if not targets:
            self._report(_("no registered app opens files yet"), severity="warning", title=_("Open"))
            return
        self._open_with(targets[0][0], path)

    def _open_with(self, app_id: str, path: str) -> None:
        self.run_worker(self._open_with_worker(app_id, path), exclusive=False)

    async def _open_with_worker(self, app_id: str, path: str) -> None:
        await self._desktop.open_with(app_id, Path(path))

    def action_open_with(self) -> None:
        """`O` — the same registry-filtered choice list the file manager shows (§3: one app
        list, two doors). The ids are registry data; this window names no application."""
        row = self.current()
        if row is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        if self._desktop is None:
            self._report(_("Open with needs the desktop"), severity="warning", title=_("Open with"))
            return
        targets = self._desktop.open_path_targets()
        if not targets:
            self._report(_("no registered app opens files"), severity="warning", title=_("Open with"))
            return
        options = tuple(
            (app_id, str(index + 1), title) for index, (app_id, title) in enumerate(targets)
        )
        self.app.push_screen(
            ChoiceScreen(
                _("Open {name} with").format(name=escape(fit(row.display, 24))),
                _("Opens in a desktop application window — never a shell command (§9)."),
                options,
            ),
            lambda value: self._open_with_choice(value, row.path),
        )

    def _open_with_choice(self, value: Optional[str], path: str) -> None:
        if value is None:
            return
        self._open_with(value, path)

    # -- browsing directories (inside this index; no app is named, §2) -------------------------

    def enter_directory(self, path: str) -> None:
        self.browsing = Path(path)
        self._ensure_browse_watch()
        # Entering a directory answers "show me what's in here": the query that found the
        # directory has usually nothing to match its children with, so the box is cleared —
        # and clearing the box re-runs the query through the one path (`Input.Changed`),
        # it does not start a second mechanism.
        box = self.query_one_optional(Input)
        if box is not None:
            box.value = ""  # fires Input.Changed → the browse listing
        else:  # pragma: no cover - only before the first compose
            self.query_text = ""
            self.run_query()
        self._focus_table(0)

    def action_leave_directory(self) -> None:
        if self.browsing is None:
            self._report(_("Already at the top of the index"), severity="warning")
            return
        parent = self.browsing.parent
        # Leave back to the containing directory while it still sits inside a configured
        # root — above the boundary the index has no business answering from rows it should
        # not carry, so the top of a browse is the root, then the whole index (§9).
        accepted = self._service.roots().accepted
        inside = any(
            paths.within(root.written, parent) or paths.within(root.real, parent)
            for root in accepted
        )
        self.browsing = parent if inside and str(parent) != str(self.browsing) else None
        self._ensure_browse_watch()
        self.run_query()

    # -- input events ---------------------------------------------------------------------------

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "search-query":
            return
        self.query_text = event.value
        self._search(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "search-query":
            return
        # `enter` in the box moves *into* the results, like the palette's own hand-over;
        # `enter` on a row then opens it. Nothing opens on trust from the box alone (§9).
        self._focus_table(0)

    def on_data_table_row_highlighted(self, event) -> None:
        table = self.query_one_optional(DataTable)
        if table is None:
            return
        row = self.row_at(table.cursor_row)
        if row is not None:
            self.selected = row

    def on_data_table_cell_selected(self, event) -> None:
        """`enter` on a row is the same action as clicking it (§7: keys first)."""
        self.action_open_result()

    # -- session state (§11 P7: the query is the only state this window owns) -------------------

    def save_state(self) -> dict:
        state: dict = {}
        if self.query_text:
            state["query"] = self.query_text
        if self.browsing is not None:
            state["browse"] = str(self.browsing)
        return state

    def load_state(self, state: dict) -> None:
        if not isinstance(state, dict):
            return
        browse = state.get("browse")
        if isinstance(browse, str) and browse:
            self.browsing = Path(browse)
            self._ensure_browse_watch()
        box = self.query_one_optional(Input)
        query = state.get("query")
        if isinstance(query, str) and box is not None:
            box.value = query  # triggers Input.Changed → the query runs through the one path

    # -- reporting (§9: the user finds out, and it lands in the notification history) ------------

    def _report(self, message: str, *, severity: str = "info", title: str = _("Search")) -> None:
        if self._desktop is not None:
            self._desktop.post_exit(message, title=title, severity=severity, source="search")
            return
        self.app.notify(message, title=title, severity=_NOTIFY[severity], markup=False, timeout=6.0)


#: `App.notify`'s severity words are not `services.notify.Severity`'s values (the P4 note, twice learned).
_NOTIFY = {"info": "information", "warning": "warning", "error": "error"}
