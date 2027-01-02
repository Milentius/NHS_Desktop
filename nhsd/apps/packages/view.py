"""The package window (§11 P17: four read-only surfaces, three composed actions, no transactions).

Four rules from the architecture decide the shape of this widget:

* **the apt subprocess is never on the loop** (§8). Every query runs in a worker, and the service
  drives it through `LauncherService`'s batch/capture path, whose spawn, pumps and reaping already
  live off the loop; the parse of what the window holds is a thread hop for the same reason. There is
  no timer and no periodic refresh: `r` refreshes, and nothing else asks the machine (§7). A page the
  service has already answered is painted from that answer, so paging back costs no second
  subprocess.
* **rows are data, not widgets** (§8). The table materialises at most `page_rows` of the records the
  capture window held, whatever the host's package count, and the detail panel is one `Static` of
  bounded lines — never one widget per package, never the repository in memory.
* **untrusted text is escaped, not interpreted** (§9). `apt`'s names, versions, sections and
  descriptions pass through `plain()` — one helper that strips control characters and escapes *every*
  open bracket — before they reach Rich, so a real summary like `DHCP server [meta]`
  (`tests/fixtures/apt/detail_markup.txt`) prints as text instead of becoming markup, and a text
  `rich.markup.escape()` would have let through (`[1]`, `[<x>`) is inert here too. The composed
  command reaches `App.notify` with `markup=False`.
* **an action composes, confirms by name, and attempts at user privilege only** — §7's rule as P8
  applies it to power actions. Cancelling sends nothing; `apt`'s refusal (which is what Debian
  answers an unprivileged transaction) surfaces the exact `sudo apt …` command as a notification and
  keeps it on the window's own line, copyable with `c` through P9's clipboard seam. Never a silent
  swallow, never an elevation, never a password (§9).
"""

from __future__ import annotations

from typing import Optional, Sequence

from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Input, ProgressBar, Static
from textual.worker import NoActiveWorker, get_current_worker

from nhsd.services.apt import (
    ACTION_LABELS,
    PAGE_COUNT,
    ActionPlan,
    ActionReport,
    AptService,
    PackageDetail,
    PackageRow,
    QueryResult,
    action_outcome,
    action_plan,
    clip,
    installed_label,
)
from nhsd.util import osc52
from nhsd.util.i18n import _, ngettext
from nhsd.util.text import fit, strip_control
from nhsd.widgets.dialog import ConfirmScreen

#: Rows the table materialises per page. Not a settings key (§11 P16's "no new settings key" holds):
#: one number that leaves room for the status, filter, command and hint lines in a 24-row window.
PAGE_ROWS = 12

#: The shortest term the view will spend a subprocess on. `SEARCH_TERM` in the service is the
#: authority on what a term may contain; this is the view's "don't even start" guard (§8).
MIN_TERM = 2

STATUS_PENDING = "[dim]" + _("package information…") + "[/dim]"
#: The line under the rows: always visible, one breath at the window manager's 48-column default,
#: and the reason this app can be trusted at a glance (§17's "explain its safety model plainly").
SAFETY_NOTE = "[dim]" + _("read-only: commands, never transactions") + "[/dim]"

#: The longer statement, shown with the keys (`?`) and in every confirmation and refusal, so the
#: short line above never has to be the only place the rule is written down.
SAFETY_LONG = _(
    "nhsd never elevates, never prompts for a password, and runs no transaction you did not confirm."
)

KEY_HINT = (
    "[dim]"
    + _(
        "1 installed · 2 upgradable · 3 search · f filter · enter details · , . pages · "
        "i install · u upgrade · x remove · c copy command · r refresh · esc back · ? keys"
    )
    + "[/dim]\n"
    + f"[dim]{SAFETY_LONG}[/dim]"
)

#: The three surfaces, in the order the digits introduce them, with the columns each one answers.
#: `installed` browses dpkg's records in name ranges; `upgradable` shows what a *simulation* would
#: move; `search` lists what the package lists know, installed or not.
MODES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    # Element 0 is the mode id (compared against `self.mode` and the service results — never
    # translated); element 1 is the displayed label; element 2 is the DataTable column header set,
    # which doubles as column keys and stays machine-spelling too.
    ("installed", _("installed"), ("package", "version", "state", "arch", "section")),
    ("upgradable", _("upgradable"), ("package", "now", "candidate", "from")),
    ("search", _("search"), ("package", "summary")),
)
MODE_IDS = tuple(mode[0] for mode in MODES)


def mode_columns(mode: str) -> tuple[str, ...]:
    return next(columns for name, _label, columns in MODES if name == mode)


def mode_label(mode: str) -> str:
    return next(label for name, label, _columns in MODES if name == mode)


def build_service(desktop) -> AptService:
    """The view's service, from what the desktop already owns (§3: one launcher, one door).

    This app never builds a subprocess mechanism of its own: the desktop's `LauncherService` is the
    only place argv becomes a child (`tests/test_architecture.py` pins that file by file), so handing
    it over here is what keeps P17 inside P2's guarantees.
    """
    return AptService(desktop.launcher)


def plain(text: str) -> str:
    """Untrusted text → markup-inert text, escaping *every* open bracket (§9).

    `rich.markup.escape()` only rewrites what it recognises as a tag, and Textual's parser accepts
    more than that: `[<x>` and `[1]` survive `escape()` untouched (measured, and the same lesson
    `apps/about` records for the `kmous` byte string), then swallow everything up to the next closing
    bracket. Package names, versions, sections, summaries and dependency lists all come out of a
    repository this machine chose to trust for *content* and nothing else, so this window escapes
    every `[` rather than a pattern-matched subset — and does it in one place, so a row and a detail
    line cannot disagree about what was rendered.
    """
    return strip_control(text).replace("[", r"\[")


def value_or_missing(text: str) -> str:
    """An absent field prints `?`, never an invented value (§6: make it explicit)."""
    return plain(text) if text else "[dim]?[/dim]"


def row_cells(row: PackageRow, mode: str) -> tuple:
    """One table row: every field escaped and fitted (§9: apt's text is untrusted data)."""
    name = plain(fit(row.name, 34))
    if mode == "search":
        return (name, plain(fit(row.summary or "—", 60)))
    if mode == "upgradable":
        return (
            name,
            plain(fit(row.version or "?", 22)),
            plain(fit(row.candidate or "?", 22)),
            plain(fit(row.origin or "?", 24)),
        )
    return (
        name,
        plain(fit(row.version or "?", 22)),
        plain(fit(row.state or "?", 18)),
        plain(fit(row.arch or "?", 8)),
        plain(fit(row.section or "?", 16)),
    )


def status_segments(
    *,
    mode: str,
    result: Optional[QueryResult],
    page: int,
    pages: int,
    selected: Optional[PackageRow],
    duration_ms: float,
) -> list[str]:
    """The status line as ordered segments, priority first (§0 P4's rule: drop whole segments).

    Where the user is — surface and, for the installed list, which **name range** was fetched — then
    what the answer cost, then paging, then the bounds that explain a short list. A capped query that
    does not say it was capped is the failure §8 names, and an installed page whose range is invisible
    would make `.`/`,` look like magic.
    """
    label = mode_label(mode)
    if mode == "installed" and result is not None and result.label:
        label = _("installed {range}").format(range=result.label)
    segments: list[str] = [f"[b]{plain(label)}[/b]"]
    if result is None:
        segments.append("[dim]" + _("reading…") + "[/dim]")
        return segments
    if not result.usable:
        segments.append(f"[yellow]{plain(fit(result.state, 20))}[/yellow]")
        if result.error:
            segments.append(f"[red]{plain(fit(result.error, 70))}[/red]")
        return segments
    count = len(result.rows)
    # Genuine singular/plural on the package count: `ngettext` selects by the count, which stays a
    # data slot. §11 P21.
    shown = ngettext("{count} package", "{count} packages", count).format(count=f"{count:,}")
    if duration_ms:
        shown += _(" · {ms}ms").format(ms=f"{duration_ms:.0f}")
    segments.append(f"[cyan]{plain(shown)}[/cyan]")
    if result.dropped:
        segments.append("[dim]" + _("window holds {held} of {total} lines").format(held=f"{result.held:,}", total=f"{result.total:,}") + "[/dim]")
    if result.skipped:
        segments.append("[dim]" + _("{count} not installed").format(count=f"{result.skipped:,}") + "[/dim]")
    if result.malformed:
        segments.append("[dim]" + _("{count} unreadable line(s)").format(count=f"{result.malformed:,}") + "[/dim]")
    if pages > 1:
        segments.append("[dim]" + _("page {page}/{pages}").format(page=page + 1, pages=pages) + "[/dim]")
    if selected is not None:
        segments.append(f"[dim]{plain(fit(selected.name, 28))}[/dim]")
    return segments


def join_segments(segments: Sequence[str], width: int) -> str:
    """Drop the segments a narrow window cannot carry, whole and in priority order (§7)."""
    if not segments:
        return STATUS_PENDING
    if width <= 0:
        return "  ".join(segments)
    kept: list[str] = []
    used = 0
    for segment in segments:
        cost = len(_plain(segment)) + (2 if kept else 0)
        if used + cost > width and kept:
            break
        kept.append(segment)
        used += cost
    return "  ".join(kept)


def _plain(markup: str) -> str:
    """The columns a marked-up segment will actually draw (`Static` clips the rendered width)."""
    out: list[str] = []
    depth = 0
    for char in markup:
        if char == "[":
            depth += 1
            continue
        if char == "]":
            depth = max(0, depth - 1)
            continue
        if depth == 0:
            out.append(char)
    return "".join(out)


def detail_lines(detail: PackageDetail) -> list[str]:
    """The detail panel as plain, escaped, bounded lines (§6: nothing invented, nothing hidden).

    Fields the queries answered are printed; fields they did not are `?`. Repository records appear in
    the order `apt-cache show` printed them, capped by `MAX_STANZAS` in the service, and the panel
    says when a bound or a failure shortened the answer.
    """
    lines: list[str] = [f"[b]{plain(detail.name)}[/b]"]
    if not detail.usable:
        reason = detail.error or detail.state
        lines.append(f"[yellow]{plain(fit(reason, 220))}[/yellow]")
        if detail.records:
            lines.append("[dim]" + _("the records above came back with that answer") + "[/dim]")
        return lines
    installed = detail.installed
    if installed is not None:
        state = installed.state + (f" ({installed.abbrev})" if installed.abbrev else "")
        lines.append(
            _("installed  [green]{state}[/green]  {version}  {arch}").format(
                state=plain(fit(state, 44)),
                version=value_or_missing(installed.version),
                arch=value_or_missing(installed.arch),
            )
        )
    else:
        lines.append("[dim]" + _("installed  —  not on this system") + "[/dim]")
    if not detail.records:
        lines.append("[dim]" + _("repository  —  no record in any package list") + "[/dim]")
    for index, record in enumerate(detail.records, start=1):
        head = _("[b]record {number}[/b]  {version}").format(
            number=index, version=value_or_missing(record.version)
        )
        if record.origin:
            head += "  " + _("from {origin}").format(origin=plain(record.origin))
        lines.append(head)
        facts = (
            ("arch", record.arch),
            ("section", record.section),
            ("priority", record.priority),
            ("size", record.size),
            ("installed size", record.installed_size),
            ("source", record.source),
            ("maintainer", record.maintainer),
            ("homepage", record.homepage),
        )
        # The field labels above are dpkg Control field names — apt's own vocabulary, displayed
        # as spelled (§9's audit panel must match what `apt-cache show` printed).
        for label, field in facts:
            if field:
                lines.append(f"  {label:<15}{plain(fit(field, 120))}")
        if record.summary:
            lines.append(f"  {'description':<15}{plain(fit(record.summary, 200))}")
        for body in record.body:
            lines.append(f"  {'':<15}{plain(fit(body, 200))}")
        if record.body_lines > len(record.body):
            lines.append(
                "  [dim]" + _("…{count} more description line(s) not shown").format(
                    count=record.body_lines - len(record.body)
                ) + "[/dim]"
            )
        if record.depends:
            lines.append(f"  {'depends':<15}{plain(fit(', '.join(record.depends), 200))}")
            if record.dropped:
                lines.append("  [dim]" + _("…and {count} more dependency entries").format(count=record.dropped) + "[/dim]")
    for note in detail.notes:
        lines.append(f"[yellow]{plain(fit(note, 180))}[/yellow]")
    if detail.malformed:
        lines.append("[dim]" + _("{count} unreadable line(s) in the answer").format(count=detail.malformed) + "[/dim]")
    if detail.duration_ms:
        lines.append("[dim]" + _("{ms}ms · {queries} query(ies)").format(ms=f"{detail.duration_ms:.0f}", queries=len(detail.argvs)) + "[/dim]")
    return lines


class PackagesView(Vertical, can_focus=True):
    """Installed / upgradable / search / details, plus the three command-composition actions.

    `can_focus` is load-bearing, not decoration: this window's two focus sinks (the results table and
    the filter box) are each hidden at some point — the table while a hint or the detail panel is
    showing — and Textual will not keep focus on an unfocusable subtree. A view that lost the keyboard
    would answer nothing but `esc`, so the container holds it itself when neither sink can, and hands
    it to whichever one the state makes visible again (`_keep_focus`).
    """

    window_title = _("Packages")

    DEFAULT_CSS = """
    PackagesView {
        width: 1fr;
        height: 1fr;
    }
    PackagesView > #packages-status {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    PackagesView > #packages-progress {
        width: 1fr;
        height: 1;
        padding: 0 1;
        display: none;
    }
    PackagesView.busy > #packages-progress {
        display: block;
    }
    PackagesView > #packages-filter {
        width: 1fr;
        height: 1;
    }
    PackagesView > #packages-body {
        width: 1fr;
        height: 1fr;
        /* The rows are the point: at the WM's 48x12 default the chrome above and below has to
        * leave room, so the body gets a minimum and everything else is one line each. */
        min-height: 4;
    }
    PackagesView > #packages-body > DataTable {
        width: 1fr;
        height: 1fr;
    }
    PackagesView > #packages-body > #packages-hint,
    PackagesView > #packages-body > #packages-detail {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
        overflow-y: auto;
        display: none;
    }
    PackagesView.hintshown > #packages-body > DataTable {
        display: none;
    }
    PackagesView.hintshown > #packages-body > #packages-hint {
        display: block;
    }
    PackagesView.detailshown > #packages-body > DataTable,
    PackagesView.detailshown > #packages-body > #packages-hint {
        display: none;
    }
    PackagesView.detailshown > #packages-body > #packages-detail {
        display: block;
    }
    PackagesView > #packages-command {
        width: 1fr;
        height: 1;
        padding: 0 1;
    }
    PackagesView > #packages-help {
        width: 1fr;
        /* Two lines by design: the keys, then the safety statement behind them (`?` is the place a
        * user looks when the one-line reminder under the rows is not enough). */
        height: auto;
        padding: 0 1;
        display: none;
    }
    PackagesView.helping > #packages-help {
        display: block;
    }
    """

    # `down`/`up` reach the view only while the filter box holds focus (the table binds both itself,
    # and bindings resolve outward from the focused widget — §0 P4's reachability rule, unchanged).
    # Digits and letters belong to the query while the box has focus and to the view while the table
    # does: the same contract Files and Search keep, and the reason `initial_focus` is the table.
    BINDINGS = [
        # C2 ruling R4: the priority `ctrl+w` close, the Files mechanism verbatim — a focused
        # `Input` (the filter box) binds ctrl+w as cut-word-left and would otherwise eat the
        # window's close (§1: one close path, posted as the window's own message).
        Binding("ctrl+w", "close_window_request", _("Close"), priority=True),
        Binding("enter", "activate", _("Details / run")),
        Binding("down", "focus_results", _("Results")),
        Binding("up", "focus_results_last", _("Results")),
        Binding("escape", "leave", _("Clear / back")),
        Binding("1", "mode_installed", _("Installed")),
        Binding("2", "mode_upgradable", _("Upgradable")),
        Binding("3", "mode_search", _("Search")),
        Binding("f", "focus_filter", _("Filter")),
        Binding("comma", "page_prev", _("Prev page")),
        Binding("full_stop", "page_next", _("Next page")),
        Binding("r", "refresh", _("Refresh")),
        Binding("i", "install", _("Install")),
        Binding("u", "upgrade", _("Upgrade")),
        Binding("x", "remove", _("Remove")),
        Binding("c", "copy_command", _("Copy")),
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

    def __init__(self, service: AptService, *, desktop: object = None) -> None:
        super().__init__()
        self._service = service
        self._desktop = desktop
        # What the workers have produced. The view renders facts the service already holds (§1).
        self.mode = "installed"
        self.page = 0
        self.page_rows = PAGE_ROWS
        self.rows: tuple[PackageRow, ...] = ()
        self.result: Optional[QueryResult] = None
        self.selected: Optional[PackageRow] = None
        self.detail: Optional[PackageDetail] = None
        self.filter_text = ""
        self.composed: Optional[ActionReport] = None
        self._focus_after_answer = False
        self.last_duration_ms = 0.0
        # The three text surfaces, kept as data so a test can read what the window *showed*.
        self.status_text = STATUS_PENDING
        self.hint_text = ""
        self.command_text = SAFETY_NOTE
        self.detail_text = ""
        # Counters, never wall-clock assertions: the suite must not depend on this box's speed.
        self.queries = 0
        self.worker_hops = 0
        self.composed_actions = 0
        self.cancels = 0
        self.attempts: list[ActionPlan] = []  # what confirmation handed to the service
        self.columns_shown: tuple[str, ...] = ()
        self._query_id = 0
        self._active_query = 0
        self._torn_down = False

    # -- structure --------------------------------------------------------------------

    def compose(self):
        yield Static(STATUS_PENDING, id="packages-status")
        # Indeterminate: a query cannot know its own size before apt answers, and a bar that invented
        # a percentage would be a lie — the numbers in the status line carry it (§11 P4).
        yield ProgressBar(total=None, show_percentage=False, show_eta=False, id="packages-progress")
        # A height-1 Input inside a tall-bordered box leaves zero content rows unless it carries
        # `-textual-compact`; 8.2.8 drops `classes=` in the constructor, so add it after (§0 P7;
        # SEARCHBOX-1).
        filter_input = Input(
            placeholder=_("filter installed names · enter to ask · 3 for the available list"),
            id="packages-filter",
        )
        filter_input.add_class("-textual-compact")
        yield filter_input
        yield Horizontal(
            # `cursor_color` aside, 8.2.8 renders `str` cells as markup: `row_cells` escapes every
            # field before it can reach a row, and a row key is an id, never display text (§9).
            DataTable(zebra_stripes=True, id="packages-table"),
            Static("", id="packages-hint"),
            Static("", id="packages-detail"),
            id="packages-body",
        )
        yield Static(SAFETY_NOTE, id="packages-command")
        yield Static(KEY_HINT, id="packages-help")

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns(*mode_columns(self.mode))
        self.columns_shown = mode_columns(self.mode)
        self.refresh_query()
        # The keyboard belongs to the *results*: this is a viewer, and browsing is what it is for.
        # `f` is the door to the filter box, exactly as Files opens in its listing (§7).
        table.focus()

    def initial_focus(self) -> DataTable:
        """§4's `focus_content` hand-over: rows first, filter on request."""
        return self.query_one(DataTable)

    def on_unmount(self) -> None:
        """No worker, no cache, no child outlives the window (§7).

        `is_mounted` is not the guard (§0 P4: children are removed before the parent is told), so the
        view keeps its own teardown flag and every paint path checks it. The service's result cache
        goes with the window: a bounded cache is not a growing one.
        """
        self._torn_down = True
        self._service.forget_cache()
        for worker in self.workers:
            worker.cancel()

    def _can_paint(self) -> bool:
        return self.is_mounted and not self._torn_down

    def _worker(self):
        try:
            return get_current_worker()
        except NoActiveWorker:
            return None

    # -- the query (§8: one worker, superseded not queued, bounded rows) ------------------

    def refresh_query(self) -> None:
        """Re-run the current surface's query — the only door in this app that reaches apt."""
        self._run(self.mode, self.page, self.filter_text, force=True)

    def _cache_key(self, mode: str, page: int, term: str) -> str:
        """The service's own label for one answer, so a repaint can reuse it and `r` cannot."""
        if mode == "upgradable":
            return "upgradable"
        if mode == "search":
            return f"search:{(term or '').strip()}"
        return f"installed:{installed_label(page, (term or '').strip())}"

    def _run(self, mode: str, page: int, term: str, *, force: bool = False) -> None:
        self.mode = mode
        if mode == "search" and len((term or "").strip()) < MIN_TERM:
            # One letter over ~70 000 available names is a dump, not a question, and a keystroke must
            # not start an apt subprocess (§8). Say what is needed, and ask for `enter`.
            self.result = None
            self.rows = ()
            self._paint_short_term()
            return
        key = self._cache_key(mode, page, term)
        if not force:
            # A page the service already answered is painted from that answer: `.` then `,` costs no
            # second subprocess, and only `r` (or a range never asked for) goes back to apt (§8).
            cached = self._service.cached(key)
            if cached is not None:
                self._query_id += 1
                self.result = cached
                self.rows = cached.rows
                self.last_duration_ms = cached.duration_ms
                self.selected = None
                self._paint()
                return
        self._query_id += 1
        self.set_class(True, "busy")
        self._paint_status()
        self.run_worker(
            self._query_worker(self._query_id, mode, page, term),
            exclusive=True,
            group="packages-query",
        )

    def _paint_short_term(self) -> None:
        """The search surface's "type more" state, with no subprocess and no false answer."""
        self.hint_text = (
            "[dim]" + _("type at least two characters of a package name, then enter") + "[/dim]\n"
            + "[dim]"
            + _("one `apt-cache search` per submit — never one per keystroke (§8)")
            + "[/dim]"
        )
        box = self.query_one_optional("#packages-hint", Static)
        if box is not None and self._can_paint():
            box.update(self.hint_text)
        self.set_class(True, "hintshown")
        self.set_class(False, "detailshown")
        self._paint_status()
        self._keep_focus(self.query_one_optional(DataTable))

    async def _query_worker(self, query_id: int, mode: str, page: int, term: str) -> None:
        self._active_query = query_id
        if mode == "installed":
            result = await self._service.installed(page, term)
        elif mode == "upgradable":
            result = await self._service.upgradable()
        else:
            result = await self._service.search(term)
        if self._superseded(query_id) or not self._can_paint():
            return
        self.worker_hops += 1
        self.queries += 1
        self._active_query = 0
        self.result = result
        self.rows = result.rows
        self.last_duration_ms = result.duration_ms
        if mode != "installed":
            self.page = 0
        self.selected = None
        self._paint()
        if self._focus_after_answer:
            self._focus_after_answer = False
            self._focus_table(0)
        self._report_state(result)

    def _superseded(self, query_id: int) -> bool:
        worker = self._worker()
        if worker is not None and worker.is_cancelled:
            return True
        return self._query_id != query_id or self._active_query != query_id

    def _report_state(self, result: QueryResult) -> None:
        """A query that could not run is said out loud, not left as a blank table (§5, §6)."""
        if result.usable or not result.error:
            return
        severity = "error" if result.state in ("failed", "timeout") else "warning"
        self._report(
            _("{mode}: {error}").format(mode=mode_label(result.kind), error=result.error),
            severity=severity, title=_("Packages"),
        )

    # -- rendering (§8: bounded, paged, escaped) -----------------------------------------

    def page_slice(self) -> tuple[PackageRow, ...]:
        start = self.page * self.page_rows
        return self.rows[start : start + self.page_rows]

    def page_count(self) -> int:
        return max(1, (len(self.rows) + self.page_rows - 1) // self.page_rows)

    def row_at(self, index: Optional[int]) -> Optional[PackageRow]:
        window = self.page_slice()
        if index is None or not window or index < 0 or index >= len(window):
            return None
        return window[index]

    def current(self) -> Optional[PackageRow]:
        """Whichever row the cursor is actually on — actions read the live cursor, never a cache
        (the Files lesson: a cache goes stale exactly while a repaint runs)."""
        if not self._can_paint():
            return self.selected
        table = self.query_one_optional(DataTable)
        if table is None or self.has_class("detailshown"):
            return self.selected
        return self.row_at(table.cursor_row)

    def _paint(self) -> None:
        if not self._can_paint():
            return
        # Two different paging spaces, so an in-flight query cannot move the cursor backwards: the
        # installed list's page *is* a name range (0…PAGE_COUNT-1, whatever it holds), while search
        # and upgradable pages count rows inside the answer the window already holds (§8).
        if self.mode == "installed":
            self.page = min(max(0, self.page), PAGE_COUNT - 1)
        elif self.result is not None:
            self.page = min(max(0, self.page), self.page_count() - 1)
        table = self.query_one_optional(DataTable)
        if table is None:
            return
        self.set_class(False, "detailshown")
        hint = self._hint_text()
        self.hint_text = hint or ""
        if hint is not None:
            # The empty, no-results, unavailable and error states: one Static replaces the table for
            # the duration — a widget per row is banned either way, and zero rows with a clear
            # sentence beats a spinner over nothing (§8, §6).
            box = self.query_one_optional("#packages-hint", Static)
            if box is not None:
                box.update(hint)
            self.set_class(True, "hintshown")
            self._paint_status()
            self._paint_command()
            self._keep_focus(table)
            return
        self.set_class(False, "hintshown")
        columns = mode_columns(self.mode)
        if columns != self.columns_shown:
            table.clear(columns=True)
            table.add_columns(*columns)
            self.columns_shown = columns
        wanted = self.selected.name if self.selected else None
        table.clear()
        for row in self.page_slice():
            table.add_row(*row_cells(row, self.mode), key=f"{self.mode}:{row.name}:{row.version}")
        if self.page_slice():
            present = [row.name for row in self.page_slice()]
            index = present.index(wanted) if wanted in present else 0
            table.move_cursor(row=index)
        self._paint_status()
        self._paint_command()
        self._keep_focus(table)

    def _keep_focus(self, table: DataTable) -> None:
        """Re-arm the keyboard after a repaint, or the window stops taking keys (§7).

        Hiding the table for a hint or the detail panel moves focus out of it — Textual will not keep
        focus on an unfocusable subtree — and a view that lost the keyboard answers nothing but `esc`.
        So each paint hands the keys back: to the rows when they are visible, to the filter box in the
        search surface, and to this container itself (which is why `PackagesView` is `can_focus`) when
        neither sink can hold them. A dialog or another window that already owns the keyboard is never
        overridden.
        """
        if not self._can_paint():
            return
        box = self.query_one_optional(Input)
        focused = getattr(self.app, "focused", None)
        if focused is not None and not self._holds(focused):
            return
        if self.has_class("detailshown"):
            # Reading state: the keys that matter here are the panel's own (`esc`, `i`, `x`, …), not
            # more typing, so the container keeps them instead of the filter box.
            if not self.has_focus:
                self.focus()
            return
        rows_visible = (
            table is not None
            and not self.has_class("hintshown")
            and bool(self.page_slice())
        )
        if rows_visible and not table.has_focus:
            table.focus()
            return
        if self.mode == "search" and box is not None and not box.has_focus:
            box.focus()
            return
        if not self.has_focus:
            self.focus()

    def _holds(self, node) -> bool:
        """Is this widget inside this view (so its focus is this window's business)?"""
        current = node
        while current is not None:
            if current is self:
                return True
            current = getattr(current, "parent", None)
        return False

    @property
    def keyboard_is_here(self) -> bool:
        """Does the keyboard sit in this window — container, rows or filter box?

        Tests assert on this instead of on one specific sink: which of them can hold focus depends on
        what is visible (the table is hidden while a hint or the detail panel is shown), and §7's rule
        is about the window answering keys, not about which child happens to own them.
        """
        if not self._can_paint():
            return False
        if self.has_focus:
            return True
        table = self.query_one_optional(DataTable)
        box = self.query_one_optional(Input)
        return bool((table is not None and table.has_focus) or (box is not None and box.has_focus))

    def _hint_text(self) -> Optional[str]:
        """The states that have no rows, each in the words the service actually answered (§6)."""
        result = self.result
        if result is None:
            return "[dim]" + _("reading package information…") + "[/dim]"
        if result.state == "absent":
            return (
                "[yellow]" + _("package tooling is not available") + "[/yellow]\n"
                f"[dim]{plain(fit(result.error, 220))}[/dim]\n"
                "[dim]"
                + _(
                    "the window stays up and keeps taking keys: nothing to list, nothing to "
                    "compose, no crash"
                )
                + "[/dim]"
            )
        if result.state == "failed":
            return (
                "[yellow]" + _("the query was refused") + "[/yellow]\n"
                f"[dim]{plain(fit(result.error, 240))}[/dim]\n"
                "[dim]" + _("press r to ask again — the answer may have changed since") + "[/dim]"
            )
        if result.state == "timeout":
            return (
                "[yellow]" + _("the query did not answer in time") + "[/yellow]\n"
                + "[dim]"
                + _(
                    "nhsd stopped it rather than wait: no apt process is left running behind "
                    "this window"
                )
                + "[/dim]"
            )
        if self.rows:
            return None
        if self.mode == "search":
            return (
                "[dim]"
                + _("no available package name contains {term}").format(term=plain(fit(self.filter_text, 40)))
                + "[/dim]\n"
                + "[dim]" + _("try fewer letters, or press 1 to browse what is installed") + "[/dim]"
            )
        if self.mode == "upgradable":
            return (
                "[green]" + _("nothing is upgradable") + "[/green]\n"
                "[dim]"
                + _("`apt-get --simulate upgrade` answered cleanly: an empty list, not a failure")
                + "[/dim]"
            )
        if self.filter_text:
            return (
                "[dim]" + _("no installed package matches {term}").format(term=plain(fit(self.filter_text, 40))) + "[/dim]\n"
                "[dim]" + _("the filter is a package-name substring of dpkg's own records") + "[/dim]"
            )
        return (
            "[dim]" + _("no installed packages in this name range") + "[/dim]\n"
            + "[dim]"
            + _("`,` and `.` move between ranges; empty ranges are the ones a Debian box usually has")
            + "[/dim]"
        )

    def _paint_status(self) -> None:
        if not self._can_paint():
            return
        segments = status_segments(
            mode=self.mode,
            result=self.result,
            page=self.page,
            pages=self.page_count(),
            selected=None if self.has_class("detailshown") else self.current(),
            duration_ms=self.last_duration_ms,
        )
        self.status_text = join_segments(segments, self.region.width)
        status = self.query_one_optional("#packages-status", Static)
        if status is not None:
            status.update(self.status_text)

    def _paint_command(self) -> None:
        """The composed command, kept visible after the toast has gone (§11 P13: seen, not swallowed)."""
        report = self.composed
        if report is None:
            self.command_text = SAFETY_NOTE
        else:
            tone = {"error": "red", "warning": "yellow", "info": "cyan"}.get(report.tone, "dim")
            self.command_text = (
                f"[{tone}]{plain(fit(report.body, 200))}[/]  [b]{plain(report.command)}[/b]  "
                + "[dim]" + _("c copies it") + "[/dim]"
            )
        box = self.query_one_optional("#packages-command", Static)
        if box is not None and self._can_paint():
            box.update(self.command_text)

    def _paint_detail(self, detail: PackageDetail) -> None:
        if not self._can_paint():
            return
        self.detail_text = "\n".join(detail_lines(detail))
        box = self.query_one_optional("#packages-detail", Static)
        if box is None:
            return
        box.update(self.detail_text)
        self.set_class(True, "detailshown")
        self.set_class(False, "hintshown")
        self._paint_status()
        self._keep_focus(self.query_one_optional(DataTable))

    def on_resize(self, event) -> None:
        # The first paint can land before the widget knows its own width; a narrower window drops
        # whole segments rather than clipping the bound markers off the tail (§7, §0 P4).
        self._paint_status()

    # -- surfaces and paging -------------------------------------------------------------

    def _set_mode(self, mode: str) -> None:
        if mode not in MODE_IDS or mode == self.mode:
            return
        self.mode = mode
        self.page = 0
        self.detail = None
        self.result = None
        self.rows = ()
        self.selected = None
        self._paint()
        self._run(mode, 0, self.filter_text)

    def action_mode_installed(self) -> None:
        self._set_mode("installed")

    def action_mode_upgradable(self) -> None:
        self._set_mode("upgradable")

    def action_mode_search(self) -> None:
        was_search = self.mode == "search"
        self._set_mode("search")
        if was_search:
            self.action_focus_filter()

    def action_page_prev(self) -> None:
        self._move_page(-1)

    def action_page_next(self) -> None:
        self._move_page(1)

    def _move_page(self, delta: int) -> None:
        if self.mode != "installed":
            # Search and upgradable answers are pages over the rows the window *holds*; the
            # installed list pages by name range at the source, which is the only way to stay inside
            # a capture window whose size is not this app's to choose.
            self.page = min(max(0, self.page + delta), self.page_count() - 1)
            self._paint()
            return
        if not 0 <= self.page + delta < PAGE_COUNT:
            self._report(_("that is the edge of the name ranges"), severity="info")
            return
        self.page += delta
        self.rows = ()
        self.result = None
        self._paint()
        self._run(self.mode, self.page, self.filter_text)

    def action_refresh(self) -> None:
        """`r` — ask again. The only timer this application has is the user pressing it (§8)."""
        self.refresh_query()

    def action_focus_filter(self) -> None:
        box = self.query_one_optional(Input)
        if box is not None:
            box.focus()

    def action_focus_results(self) -> None:
        self._focus_table(0)

    def action_focus_results_last(self) -> None:
        self._focus_table(max(0, len(self.page_slice()) - 1))

    def _focus_table(self, row: int) -> None:
        if not self.page_slice():
            return
        # The hint state may have hidden the table; rows and focus are restored in one shot, because
        # focusing a widget only takes effect once layout has landed (§0 P4).
        self.set_class(False, "hintshown")
        self.set_class(False, "detailshown")
        self._paint()
        table = self.query_one_optional(DataTable)
        if table is None:
            return
        table.focus()
        table.move_cursor(row=min(max(0, row), max(0, len(self.page_slice()) - 1)))

    def action_leave(self) -> None:
        """`esc` cycles focus and state without a mouse, so the desktop's `q` stays reachable (§7)."""
        if self.has_class("detailshown"):
            self.set_class(False, "detailshown")
            self.detail = None
            self.detail_text = ""
            self._paint()
            return
        box = self.query_one_optional(Input)
        if box is not None and box.value:
            box.value = ""  # fires Input.Changed → the unfiltered page, through the one path
            return
        table = self.query_one_optional(DataTable)
        if box is not None and box.has_focus:
            # The box is empty and holds the keyboard: `esc` gives it to the rows, which is what makes
            # the surface keys (`1`, `2`, `3`) reachable again without touching the mouse.
            if table is not None and self.rows:
                self._focus_table(0)
            else:
                self._keep_focus(table)
            return
        if table is not None and table.has_focus:
            self.action_focus_filter()
            return
        if self.rows:
            self._focus_table(0)

    def action_toggle_keys(self) -> None:
        self.set_class(not self.has_class("helping"), "helping")

    # -- details (§8: two queries per selection, never one per row) --------------------------

    def action_activate(self) -> None:
        """`enter` in the box submits; `enter` on a row opens its details; `enter` on details closes."""
        if self.has_class("detailshown"):
            self.action_leave()
            return
        box = self.query_one_optional(Input)
        if box is not None and box.has_focus:
            if not self.filter_text:
                self._focus_table(0)
                return
            self._run(self.mode, self.page, self.filter_text)
            return
        row = self.current()
        if row is None:
            self._report(_("Nothing selected"), severity="warning")
            return
        self.selected = row
        self.run_worker(self._detail_worker(row.name), exclusive=False, group="packages-detail")

    async def _detail_worker(self, name: str) -> None:
        detail = await self._service.detail(name)
        if not self._can_paint():
            return
        self.detail = detail
        self._paint_detail(detail)

    def selected_row(self) -> Optional[PackageRow]:
        """The row an action would name. Public because the tests assert through it."""
        return self.current()

    # -- the actions: compose, confirm by name, attempt at user privilege (§9) -----------------

    def action_install(self) -> None:
        self._compose_action("install")

    def action_upgrade(self) -> None:
        self._compose_action("upgrade")

    def action_remove(self) -> None:
        self._compose_action("remove")

    def compose_for(self, action: str, row: PackageRow) -> ActionPlan:
        """Compose one action for one row — the door the keys and the tests both use.

        The name comes out of `apt`'s own output and must pass the service's grammar here: if a
        repository ever prints something that is not a package name, the app says so and composes
        nothing (§9).
        """
        return action_plan(action, row.name, row)

    def _compose_action(self, action: str) -> None:
        """Validate and compose, then ask. Nothing has reached an execution API yet."""
        row = self.current()
        if row is None:
            self._report(_("Nothing selected"), severity="warning", title=_("Packages"))
            return
        try:
            plan = self.compose_for(action, row)
        except ValueError as error:
            # An unvalidated name is exactly what §9 refuses to compose: reported, never launched.
            # `error` is the service's own refusal text (data).
            self._report(str(error), severity="error", title=ACTION_LABELS[action])
            return
        self.composed_actions += 1
        self.app.push_screen(
            ConfirmScreen(plan.title, plan.question, hint=plan.hint),
            lambda agreed: self._confirmed(plan) if agreed else self._cancelled(),
        )

    def _confirmed(self, plan: ActionPlan) -> None:
        """ConfirmScreen's "yes". A dismiss callback is *called*, not awaited (§0 P7)."""
        self.attempts.append(plan)
        self.run_worker(self._action_worker(plan), exclusive=False, group="packages-action")

    def _cancelled(self) -> None:
        """`n`/`esc`: nothing was composed into a launch, and no answer is not an event (§7)."""
        self.cancels += 1

    async def _action_worker(self, plan: ActionPlan) -> None:
        """Attempt the composed argv at *this* privilege, then make every outcome visible.

        Refusal is the designed outcome on Debian, so the notification *is* the product here: the
        exact `sudo apt …` text with the reason apt gave, kept on the window's own command line for
        as long as the window is open, and copyable with `c`. Never a retry, never a password, never
        an elevation (§9), and a child that will not answer is stopped rather than left running (§7).
        """
        run = await self._service.attempt(plan)
        try:
            report = action_outcome(plan, run)
        except Exception as error:  # noqa: BLE001 - a broken report still shows the command (§6)
            report = ActionReport(
                plan=plan,
                tone="error",
                body=_(
                    "the answer could not be read ({error}) — run it yourself: {command}"
                ).format(error=type(error).__name__, command=plan.command),
            )
        self.composed = report
        if self._can_paint():
            self._paint_command()
            self._paint_status()
        self._report(report.body, severity=report.tone, title=_("{label} {name}").format(label=plan.label, name=plan.name))

    def action_copy_command(self) -> None:
        """`c` — P9's clipboard seam, handed the composed *text* (§11 P9: contents are data)."""
        report = self.composed
        if report is None:
            self._report(
                _("No command has been composed yet"), severity="warning", title=_("Clipboard")
            )
            return
        outcome = osc52.emit(self.app, report.command)
        if outcome.status is osc52.Status.COPIED:
            self._report(_("Copied: {command}").format(command=clip(report.command, 120)), title=_("Clipboard"))
        elif outcome.status is osc52.Status.TOO_LARGE:
            self._report(
                _("{size} bytes is over the clipboard limit of {limit}; nothing was copied").format(
                    size=f"{outcome.payload_bytes:,}", limit=f"{osc52.MAX_CLIPBOARD_BYTES:,}"
                ),
                severity="warning",
                title=_("Clipboard"),
            )
        else:
            self._report(_("There was nothing to copy"), severity="warning", title=_("Clipboard"))

    # -- input events ------------------------------------------------------------------------

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "packages-filter":
            return
        self.filter_text = event.value
        # Typing does NOT start an apt subprocess (§8: no per-keystroke spawn) — `enter` submits.
        # Emptying the box is the one immediate answer: it returns the view to the page it was
        # already showing, and that return re-runs through the single query path.
        if not event.value:
            if self.mode == "installed":
                self._run("installed", self.page, "")
            else:
                self.result = None
                self.rows = ()
                self._paint()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "packages-filter":
            return
        # The answer decides where the keyboard goes: a submitted query that produced rows moves the
        # cursor into them (`_focus_after_answer`), because focusing a table that is still empty is how
        # a keystroke gets swallowed. An empty box keeps the focus in the box.
        self._focus_after_answer = bool((event.value or "").strip())
        self._run(self.mode, self.page if self.mode == "installed" else 0, event.value)
        if not self._focus_after_answer:
            self._focus_table(0)

    def on_data_table_row_highlighted(self, event) -> None:
        table = self.query_one_optional(DataTable)
        if table is None:
            return
        row = self.row_at(table.cursor_row)
        if row is not None:
            self.selected = row
            self._paint_status()

    def on_data_table_cell_selected(self, event) -> None:
        """`enter` on a row is the same action as clicking it (§7: keys first)."""
        self.action_activate()

    # -- reporting (§5/§13: the user finds out, and it lands in the notification history) -------

    def _report(self, text: str, *, severity: str = "info", title: str = _("Packages")) -> None:
        message = strip_control(text)[:600]
        if self._desktop is not None:
            self._desktop.post_exit(message, title=title, severity=severity, source="packages")
            return
        self.app.notify(
            message,
            title=title,
            severity=_NOTIFY.get(severity, "information"),
            markup=False,
            timeout=8.0,
        )


#: `App.notify`'s severity words are not `services.notify.Severity`'s values (the P4 note, twice
#: learned): a standalone window has no desktop to route through, so the words are translated here.
_NOTIFY = {
    "info": "information",
    "information": "information",
    "warning": "warning",
    "error": "error",
}
