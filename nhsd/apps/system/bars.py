"""The System monitor's visual layer (§11 post-release, 2026-12-04): block bars, thresholds, fold.

Everything here is a pure function — snapshot in, markup text out — for the same reason
`format_metrics` always was: the text is testable without a mounted widget, and the view stays a
subscription with a layout. Nothing in this file touches `/proc` or `/sys` (§1: the service owns
the outside world), nothing acquires anything (§8: no timer, no worker, no thread — the *only*
update input is a snapshot the `SystemService` already published), and nothing here animates:
every character on screen is a function of one sample, which is what "every visual change happens
on a data tick" means in code.

Why block characters and not `ProgressBar` (measured on the installed Textual 8.2.8, not from
memory): `Bar.watch_percentage` sets `auto_refresh = 1 / 15` whenever its percentage is `None` —
the indeterminate animation is a live 15 Hz timer *per bar*, and "no reading yet" is exactly this
app's `n/a` state (`widgets/_progress_bar.py:88-97`). `Bar` is also not exported from
`textual.widgets` (measured: `from textual.widgets import Bar` raises `ImportError`), its default
CSS is a fixed `width: 32`, threshold colour would need component-class juggling, and the render
glyphs are `╺━╸` line drawing rather than this desktop's existing block family
(`Sparkline`'s own symbols are `▁▂▃▄▅▆▇█`, `renderables/sparkline.py:32`). One `Static` whose text
is rebuilt only when a rendered value moved — P2's diff-before-write, unchanged — draws the same
bars with zero widgets, zero timers and zero animation.

Colour is a function of the value, never of the wall clock:

* below 60 % — green; 60–85 % inclusive — yellow; above 85 % — red. The bands are the common
  sysadmin triage numbers: under 60 % a box needs no attention, 60–85 % is "worth glancing at",
  above 85 % sustained is where an interactive SBC starts losing. The cut points live here, in
  one place (`NORMAL_LIMIT` / `HIGH_LIMIT`), so the colours, the tests and this file agree;
* the colours are the bare ANSI names `[green]/[yellow]/[red]` — the same family `format_metrics`
  has used since P2 (`[yellow]` for a dead mount) and what the 8-colour tier §0 measured already
  carries. No truecolour, and state is never colour-only: every bar sits beside its number.

The fold: at any size the report is what fits, chosen by a fixed priority so the answer is
deterministic and testable — the CPU bars, the RAM bars and uptime are what always survive; the
history sparkline is what hides first, then the per-core block, then everything in between.
"""

from __future__ import annotations

import math
from typing import Optional

from rich.markup import escape

from nhsd.services.system import SystemSnapshot
from nhsd.util.i18n import _
from nhsd.util.text import fit, human_bytes, strip_control
from nhsd.widgets.metric import format_load, format_rate, format_uptime

#: The threshold bands, as the two cut points (normal < NORMAL_LIMIT, elevated up to and
#: including HIGH_LIMIT, high above it). One place, so the colours and the tests agree.
NORMAL_LIMIT = 60.0
HIGH_LIMIT = 85.0

#: The ANSI-16 name each band paints in. Bare names, not theme variables: theme *roles* resolve
#: through the stylesheet, but this text is composed as markup (the P2 pattern, `[yellow]` since
#: §11 P2) and these three names are in every tier from the 8-colour floor up.
COLOURS = {"normal": "green", "elevated": "yellow", "high": "red"}

#: The same rule for temperatures (degrees, not percent). SBC-class SoCs throttle hard around
#: 80–85 °C and start passive mitigation near 60–70 °C, so yellow at 70 warns while there is
#: headroom and red at 85 means the clock is already being taken away.
TEMP_ELEVATED_C = 70.0
TEMP_HIGH_C = 85.0

#: Block glyphs — the same Unicode Blocks family Textual's own `Sparkline` renders with.
BAR_FULL = "█"
BAR_EMPTY = "░"

#: The bar's cell budget. 24 cells read at a glance on a wide terminal; 6 still distinguishes
#: every band at the WM's 32-column floor, where the number beside the bar carries the precision.
BAR_CELLS_MAX = 24
BAR_CELLS_MIN = 6

#: Content width under which the wordy P2 templates split (`plan_report` passes the view's real
#: width; the pinned pure-text callers get the wide form, so P2's assertions stay meaningful).
NARROW_WIDTH = 46


def level(percent: Optional[float]) -> Optional[str]:
    """The band name for a utilisation, or None when there is no number to band.

    Boundaries: 59.9 normal, 60.0 elevated, 85.0 elevated, 85.1 high — the bands' edges written
    down so a test can pin them exactly.
    """
    if percent is None:
        return None
    if percent > HIGH_LIMIT:
        return "high"
    if percent >= NORMAL_LIMIT:
        return "elevated"
    return "normal"


def temp_level(celsius: Optional[float]) -> Optional[str]:
    """The same three bands for a temperature (°C, not a percentage of anything)."""
    if celsius is None:
        return None
    if celsius > TEMP_HIGH_C:
        return "high"
    if celsius >= TEMP_ELEVATED_C:
        return "elevated"
    return "normal"


def bar_cells(fixed: int, width: int) -> int:
    """How many cells a bar gets when the rest of its row takes `fixed` columns at `width`."""
    return max(BAR_CELLS_MIN, min(BAR_CELLS_MAX, width - fixed))


def bar(percent: Optional[float], cells: int) -> tuple[str, str]:
    """One threshold-coloured block bar as (markup, plain).

    `None` renders the honest `[dim]n/a[/dim]` — never an empty bar, because an empty bar reads
    "0 % used" and that is a lie about a machine the sample could not ask. The number belongs to
    the caller's row: a bar is never the only carrier of a state (rule 4).
    """
    if percent is None:
        return "[dim]n/a[/dim]", "n/a"
    filled = round(max(0.0, min(100.0, percent)) * cells / 100.0)
    colour = COLOURS[level(percent) or "normal"]
    markup = f"[{colour}]{BAR_FULL * filled}[/]" + f"[dim]{BAR_EMPTY * (cells - filled)}[/dim]"
    return markup, BAR_FULL * filled + BAR_EMPTY * (cells - filled)


def value_text(value: Optional[float]) -> str:
    """A utilisation number for a bar's neighbour — `None` stays `?`, never a fabricated 0."""
    return "?" if value is None else f"{value:4.1f}%"


def _wide(width: int) -> bool:
    return width >= NARROW_WIDTH


def cpu_rows(snapshot: SystemSnapshot, width: int) -> list[tuple[str, str]]:
    """The aggregate CPU row and its threshold bar underneath.

    At wide widths this is P2's line verbatim (`cpu   {cpu}%   load …   cores …`), the string
    `tests/test_apps.py` has pinned since the first phase; at narrow widths the load triple
    splits into its own fold unit (`load_row`) so the line survives the 32-column floor whole.
    """
    cpu = value_text(snapshot.cpu_percent)
    shown = "?" if snapshot.cpu_percent is None else f"{snapshot.cpu_percent:4.1f}"
    if _wide(width):
        row = _("cpu   {cpu}%   load {load}   cores {cores}").format(
            cpu=shown,
            load=format_load(snapshot),
            cores=snapshot.cores or "?",
        )
        rows = [(row, row)]
    else:
        row = _("cpu   {cpu}%   cores {cores}").format(
            cpu=shown,
            cores=snapshot.cores or "?",
        )
        rows = [(row, row)]
    cells = bar_cells(6 + 2 + 7, width)
    graphic, plain = bar(snapshot.cpu_percent, cells)
    rows.append((f"      {graphic}  {cpu}", f"      {plain}  {cpu}"))
    return rows


def load_row(snapshot: SystemSnapshot) -> list[tuple[str, str]]:
    """The load triple on its own line at narrow widths (empty at wide: it rides the cpu row)."""
    row = _("load  {load}").format(load=format_load(snapshot))
    return [(row, row)]


def core_rows(snapshot: SystemSnapshot, width: int) -> list[list[tuple[str, str]]]:
    """One labelled bar per core, in the kernel's own order and numbering.

    Each core row is its own fold unit (see `plan_report`): on a 16-thread box in a short window
    the cores that fit are the cores you see, in order, and the section simply ends — never a
    mid-row clip. Without per-core data (the first sample, an unreadable `/proc/stat`) the
    section states it once: `per-cpu  n/a`.
    """
    per_core = snapshot.cpu_per_core
    if per_core is None:
        missing = _("per-cpu  n/a")
        return [[(f"[dim]{missing}[/dim]", missing)]]
    rows: list[list[tuple[str, str]]] = []
    for index, value in enumerate(per_core):
        label = f"cpu{index}"
        number = value_text(value)
        cells = bar_cells(len(label) + 4 + len(number), width)
        graphic, plain = bar(value, cells)
        rows.append([(f"  {label}  {graphic}  {number}", f"  {label}  {plain}  {number}")])
    return rows


def memory_rows(snapshot: SystemSnapshot, width: int) -> list[tuple[str, str]]:
    """The RAM value row and its bar.

    Wide keeps P2's exact wording (`mem   {free} free of {total}  {percent}%`); narrow shortens
    to `mem   {percent}%  {avail}/{total}` so the value and the bar both survive the floor.
    `used` stays `total − available` — the same arithmetic `memory_percent` reports, drawn
    twice, never sampled twice.
    """
    percent = value_text(snapshot.memory_percent)
    if _wide(width):
        row = _("mem   {free} free of {total}  {percent}%").format(
            free=human_bytes(snapshot.memory_available),
            total=human_bytes(snapshot.memory_total),
            percent="?" if snapshot.memory_percent is None else f"{snapshot.memory_percent:4.1f}",
        )
    else:
        row = _("mem   {percent}%  {avail}/{total}").format(
            percent="?" if snapshot.memory_percent is None else f"{snapshot.memory_percent:4.1f}",
            avail=human_bytes(snapshot.memory_available),
            total=human_bytes(snapshot.memory_total),
        )
    cells = bar_cells(6 + 2 + len(percent), width)
    graphic, plain = bar(snapshot.memory_percent, cells)
    return [(row, row), (f"      {graphic}  {percent}", f"      {plain}  {percent}")]


def memory_detail_row(snapshot: SystemSnapshot) -> list[tuple[str, str]]:
    """The RAM breakdown: used / cache / free, each component degrading on its own.

    `used` is `total − available` (`memory_percent`'s own arithmetic); cache and free are the
    meminfo lines the service already parsed. An absent component prints `?` through
    `human_bytes`, never a zero — the bar above it already carries the one number that matters.
    """
    if snapshot.memory_total is None or snapshot.memory_available is None:
        used = "?"
    else:
        used = human_bytes(max(0, snapshot.memory_total - snapshot.memory_available))
    cache = human_bytes(snapshot.memory_cached)
    free = human_bytes(snapshot.memory_free)
    row = _("      {used} used   {cache} cache   {rest} free").format(
        used=used, cache=cache, rest=free
    )
    return [(row, row)]


def swap_row(snapshot: SystemSnapshot, width: int) -> list[tuple[str, str]]:
    """Swap as `swap  ▮bar▮  used of total  percent%`, or `none`, or `n/a`.

    `SwapTotal: 0` is a real kernel answer — the machine has no swap — and says `none`; an
    absent line (meminfo never read) says `n/a`. The distinction is `swap_summary`'s, carried
    to the screen: both states are honest, neither is a zero-filled bar.
    """
    if snapshot.swap_total is None:
        missing = _("swap  n/a")
        return [(f"[dim]{missing}[/dim]", missing)]
    if snapshot.swap_total <= 0:
        none = _("swap  none")
        return [(f"[dim]{none}[/dim]", none)]
    used = snapshot.swap_used or 0
    percent = 100.0 * used / snapshot.swap_total
    sizes = _("{used} of {total}  {percent}%").format(
        used=human_bytes(used), total=human_bytes(snapshot.swap_total), percent=f"{percent:4.1f}"
    )
    cells = bar_cells(6 + 2 + len(sizes), width)
    graphic, plain = bar(percent, cells)
    row = _("swap  {bar}  {sizes}").format(bar=graphic, sizes=sizes)
    return [(row, f"swap  {plain}  {sizes}")]


def disk_rows(snapshot: SystemSnapshot) -> list[tuple[str, str]]:
    """The P2 disk lines, verbatim wording (errors stay yellow, numbers stay shown)."""
    rows: list[tuple[str, str]] = []
    for disk in snapshot.disks:
        if disk.error:
            markup = (
                _("disk  {mount}").format(mount=escape(fit(disk.mount, 18)))
                + f" [yellow]{escape(disk.error)}[/yellow]"
            )
            rows.append((markup, f"disk  {disk.mount} {disk.error}"))
        else:
            row = _("disk  {mount} {free} free of {total}  {percent}%").format(
                mount=escape(fit(disk.mount, 18)),
                free=human_bytes(disk.free),
                total=human_bytes(disk.total),
                percent=f"{disk.percent:4.1f}",
            )
            rows.append((row, row))
    return rows


def net_row(snapshot: SystemSnapshot) -> list[tuple[str, str]]:
    row = _("net   down {rx}   up {tx}").format(
        rx=format_rate(snapshot.net_rx_rate), tx=format_rate(snapshot.net_tx_rate)
    )
    return [(row, row)]


def temp_row(snapshot: SystemSnapshot) -> list[tuple[str, str]]:
    """The hottest thermal zone, named by its own `type` file — or an honest `n/a`.

    One line, not a table: what an SBC owner asks is "is it hot", and the answer is the maximum.
    No bar (temperature has no honest percent scale here; drawing one over an invented axis would
    be the fabricated-zero rule broken in the other direction). Colour is the band; the number
    and the zone name are always beside it.
    """
    readings = [zone for zone in snapshot.thermal if zone.celsius is not None]
    if not readings:
        missing = _("temp  n/a")
        return [(f"[dim]{missing}[/dim]", missing)]
    hottest = max(readings, key=lambda zone: zone.celsius or 0.0)
    colour = COLOURS[temp_level(hottest.celsius) or "normal"]
    value = f"{hottest.celsius:.1f}°C"
    row = _("temp  {value}  {zone}").format(value=f"[{colour}]{value}[/]", zone=escape(hottest.name))
    return [(row, f"temp  {value}  {hottest.name}")]


def up_row(snapshot: SystemSnapshot, history: tuple[float, ...], width: int) -> list[tuple[str, str]]:
    """Uptime — the last row standing. The sample count rides it only at wide widths."""
    line = _("up    {uptime}").format(uptime=format_uptime(snapshot.uptime_seconds))
    plain = f"up    {format_uptime(snapshot.uptime_seconds)}"
    if _wide(width):
        line += "   " + _("[dim]{count} cpu samples[/dim]").format(count=len(history))
        plain += f"   {len(history)} cpu samples"
    return [(line, plain)]


# -- the fold (§8's legibility rule, the calculator's tiered-fold precedent) --------------

#: The fold ladder, hidden first: the sparkline gives way before the per-core block, the per-core
#: block before host identity, then temp, net, the disk lines, the load triple, the RAM detail,
#: the swap bar, the RAM value + bar, the CPU value + bar — and uptime is the last row standing.
#: At the WM's 32×8 floor (content height 5, any width) the surviving shape is exactly
#: `cpu + bar`, `mem + bar`, `up`: the monitor's irreducible state, every number shown.
#:
#: The order says *what hides first*; each id also has its natural display place (below).
FOLD_HIDDEN_FIRST: tuple[str, ...] = (
    "spark", "cores", "header", "temp", "net", "disk", "load", "detail", "swap", "mem", "cpu", "up",
)

#: Where the units sit on screen, top to bottom — identity first, detail last, as P2 drew it.
DISPLAY_ORDER: tuple[str, ...] = (
    "header", "cpu", "load", "cores", "mem", "detail", "swap", "disk", "net", "temp", "up",
)

#: The sparkline's footprint: its `margin-top: 1` plus its one row (measured against
#: `widgets/metric.py`'s CSS, the same lines P19 preserved).
SPARK_COST = 2


def _unit_rows(
    name: str, snapshot: SystemSnapshot, history: tuple[float, ...], width: int
) -> list[list[tuple[str, str]]]:
    """The fold units of one section: a list of atomic pieces (one row, except the value+bar pairs).

    `cores` is the one section that splits per row; every other section is a single unit, so a
    half-drawn metric is impossible except where the design says detail may come apart cleanly.
    """
    if name == "spark":
        return []
    if name == "header":
        markup = (
            f"[b]{escape(snapshot.hostname)}[/b]  "
            f"{escape(strip_control(snapshot.system_name))}"
        )
        plain = f"{snapshot.hostname}  {strip_control(snapshot.system_name)}"
        return [[(markup, plain)]]
    if name == "cpu":
        return [cpu_rows(snapshot, width)]
    if name == "load":
        return [load_row(snapshot)] if not _wide(width) else []
    if name == "cores":
        return core_rows(snapshot, width)
    if name == "mem":
        return [memory_rows(snapshot, width)]
    if name == "detail":
        return [memory_detail_row(snapshot)]
    if name == "swap":
        return [swap_row(snapshot, width)]
    if name == "disk":
        return [[row] for row in disk_rows(snapshot)]
    if name == "net":
        return [net_row(snapshot)]
    if name == "temp":
        return [temp_row(snapshot)]
    if name == "up":
        return [up_row(snapshot, history, width)]
    raise AssertionError(f"unknown fold unit {name!r}")  # pragma: no cover - table-driven


def _cost(rows: list[tuple[str, str]], width: int) -> int:
    """Screen rows a unit needs at this width — a row that wraps costs what it wraps to (§8)."""
    if width <= 0:  # pragma: no cover - defensive: a zero-width box renders nothing anyway
        return len(rows)
    return sum(max(1, math.ceil(len(plain) / width)) for _markup, plain in rows)


def plan_report(
    snapshot: Optional[SystemSnapshot],
    history: tuple[float, ...] = (),
    *,
    width: int = 78,
    height: int = 99,
) -> tuple[str, bool]:
    """The whole report for one size: (text, sparkline_visible).

    Pure and deterministic: units are kept greedily, highest fold priority first, until the
    height budget is spent; the text then re-emits them in display order. `width` shapes the
    bar cells and the row templates, and enters the budget as real wrapped-row counts, so a
    row that would clip is *costed* at its wrap — the fold answer is honest at every size.
    The sparkline is a unit like any other; its visibility returns so the view can fold the
    widget itself (CSS `display`, not DOM churn).
    """
    if snapshot is None:
        # P2's empty state, unchanged: one honest line, and no sparkline to buy rows for.
        return "[dim]" + _("no sample taken yet") + "[/dim]", False
    units: list[tuple[str, list[tuple[str, str]], int]] = []
    for name in reversed(FOLD_HIDDEN_FIRST):  # kept first = hidden last = most essential
        if name == "spark":
            units.append((name, [], SPARK_COST))
            continue
        for piece in _unit_rows(name, snapshot, history, width):
            units.append((name, piece, _cost(piece, width)))
    budget = max(0, height)
    kept: list[tuple[str, list[tuple[str, str]]]] = []
    for name, piece, cost in units:
        if cost > budget:
            continue
        budget -= cost
        kept.append((name, piece))
    text_rows: list[str] = []
    for section in DISPLAY_ORDER:
        for name, piece in kept:
            if name == section:
                text_rows.extend(markup for markup, _plain in piece)
    return "\n".join(text_rows), any(name == "spark" for name, _piece in kept)


def format_metrics(snapshot: Optional[SystemSnapshot], history: tuple[float, ...] = ()) -> str:
    """The full-fold report text — P2's entry point, same signature, now with bars.

    The pinned P2 assertions hold through it: every label wording, every `?` gap, every escape
    is the string the old readout printed, with the visual lines added beside them. Size-free by
    design (`width=78, height=999`: every unit fits, so this is the whole report): the pure-text
    tests and the panel-agreement tests call it without a mounted widget, while the view reaches
    for `plan_report` for the size-aware fold.
    """
    if snapshot is None:
        return "[dim]" + _("no sample taken yet") + "[/dim]"
    return plan_report(snapshot, history, width=78, height=999)[0]
