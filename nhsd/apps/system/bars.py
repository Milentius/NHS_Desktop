"""The System monitor's visual layer (§11 post-release, 2026-12-04 pass 2: boxed, aligned columns).

Everything here remains a pure function — snapshot in, section text out — for the reason it always
was: the text is testable without a mounted widget, and the view stays a subscription with a
layout. Nothing in this file touches `/proc` or `/sys` (§1), nothing acquires anything (§8: no
timer, no worker, no thread — the only update input is a snapshot `SystemService` already
published), and nothing animates: every character is a function of one sample or one resize.

Pass 2 (the owner's sketch) turned the single text block into **boxed sections whose borders and
titles are Textual's own** — `Widget.border_title` painted on the box's rules, the mechanism
`apps/ide/view.py` already uses — so no hand-drawn box characters ever enter a content string.
Four sections: **System** (host, OS, model, IP, temp, uptime), **CPU & RAM** (the aggregate bars,
the per-core block, load, cores, RAM detail, swap), **Disk** (bar + total/used/free per mount),
**Network** (down/up rates with totals). The owner's own section list named the bars box "RAM"
while listing CPU bars in it; the title says both, because a "RAM"-titled box drawing `cpu0`
bars would be a label that lies (§6's honesty rule wins one word of the sketch).

**Alignment is the accepted defect fix, and it is structural.** Every section owns ONE label
gutter (its widest label, fixed, independent of what survives the fold) and bars in a section
share ONE cell count; a row is therefore `label | gutter-pad | bar | value`, and the aggregate
CPU bar starts at exactly the column `cpu0` starts at — the pass-1 line where load and cores
shared the aggregate row's tail is gone: load and cores have rows of their own. Tests measure
the column of every drawn bar in a section and assert they are identical at every width.

Why block characters stay, and `ProgressBar` stays refused (measured on the installed 8.2.8,
not from memory): `Bar.watch_percentage` sets `auto_refresh = 1 / 15` whenever its percentage is
`None` — a live 15 Hz timer per bar, and "no reading yet" is exactly this app's `n/a` state
(`widgets/_progress_bar.py:88-97`); `Bar` is not exported from `textual.widgets` at all; the
`Sparkline` family this desktop already ships renders `▁▂▃▄▅▆▇█`
(`renderables/sparkline.py:32`). One `Static` per section, diffed before every write, keeps that
record: zero timers, zero animation.

Colour stays a pure function of value — `< 60 %` green, `60–85 %` inclusive yellow, `> 85 %` red
(temperatures band at 70/85 °C); bare ANSI-16 names only, no truecolour, and state is never
colour-only: every bar row ends in its number, every gap says `?`/`n/a`.

The fold (pass-2 ladder, `FOLD_HIDDEN_FIRST`): the first collapse is *horizontal* — below
`TWO_COL_INNER` the 2×2 arrangement (System | Disk over CPU&RAM | Network) becomes a single
stack (System, CPU & RAM, Disk, Network) with nothing dropped yet. Height then removes units in
a fixed order — sparkline first, per-core rows next — and the WM's 32×8 floor still ends at
CPU, RAM and uptime (uptime, whose home is the System box, relocates into the bars box when that
is the only box left, so the floor never loses its last number).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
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

#: The ANSI-16 name each band paints in — the P2 markup family (`[yellow]` since §11 P2), present
#: on every tier from the 8-colour floor §0 measured. No hex, no rgb, no theme-variables-in-text.
COLOURS = {"normal": "green", "elevated": "yellow", "high": "red"}

#: The same rule for temperatures (degrees, not percent): SBC SoCs start passive mitigation near
#: 60–70 °C and hard-throttle at 80–85, so yellow warns with headroom and red means clocks are
#: already being taken away.
TEMP_ELEVATED_C = 70.0
TEMP_HIGH_C = 85.0

#: Block glyphs — the Unicode Blocks family Textual's own `Sparkline` renders with.
BAR_FULL = "█"
BAR_EMPTY = "░"

#: The bar's cell budget: 24 read at a glance on a wide box; 6 still distinguishes every band in
#: a 32-wide half-column, where the number beside it carries the precision.
BAR_CELLS_MAX = 24
BAR_CELLS_MIN = 6

#: Label gutter per section — the alignment invariant's single source. Every label in a section
#: is padded to this width, so every bar (and every value) in the section starts at one column
#: *regardless of what the fold removes* (the gutter is a constant of the section, not of its
#: surviving rows). Metrics is 8 to seat "per-cpu"/"cores"; System 6 to seat "model".
GUTTERS = {"system": 6, "metrics": 8, "disk": 7, "net": 6}

#: The value slot beside a bar: `100.0%` is the widest number a percent row prints (6), so the
#: right edge stays true at the 32-wide window's floor, where the box is 22 columns and every
#: cell counts against the bar's minimum.
VALUE_SLOT = 6

#: Box chrome: `border: round` is one cell per side, `padding: 0 1` one more — four cells of a
#: box's outer width never reach the text (measured against Textual 8.2.8 box model).
BOX_CHROME = 4

#: Row cost of a box's border alone (top rule + bottom rule) in the height budget; the title
#: rides the top rule and costs nothing extra (the IDE popup's finding, same mechanism).
BOX_BORDER = 2

#: View content width at which the 2×2 arrangement earns its two columns: each box needs its
#: gutter, a minimum bar and the value slot (`GUTTERS["metrics"] + BAR_CELLS_MIN + 2 +
#: VALUE_SLOT = 17`) plus chrome (4) — 21 minimum, doubled with a small margin. Below it the
#: sections stack and nothing has been lost yet.
TWO_COL_INNER = 54

#: The sparkline's footprint: its `margin-top: 1` plus its one row (`widgets/metric.py`'s CSS).
SPARK_COST = 2

#: The section titles ride Textual's border-title mechanism (`Widget.border_title`), never text.
#: The owner's sketch named the bars box "RAM" while listing per-core CPU rows in it; the title
#: names both because the rows do (a box titled RAM drawing cpu0 bars would be a label that lies).
SECTION_TITLES = {
    "system": _("System"),
    "metrics": _("CPU & RAM"),
    "disk": _("Disk"),
    "net": _("Network"),
}

#: Stack order for the one-column form (and for the pure-text flattening): identity, bars,
#: disk, network — the reading order of the priorities. The two-column pairing follows the
#: owner's sketch: System over CPU & RAM in the left column, Disk over Network in the right.
SECTION_ORDER: tuple[str, ...] = ("system", "metrics", "disk", "net")
COLUMNS: dict[str, tuple[str, ...]] = {"left": ("system", "metrics"), "right": ("disk", "net")}

#: The pass-2 fold ladder, hidden first: the history sparkline, then the per-core rows one at a
#: time (cpu15 before cpu0), the identity extras (IP, model), the temperature line, host and OS,
#: the network rates, the disk detail lines, the disk bars, swap, the RAM breakdown (cache, then
#: free), the core count and the load triple. The ladder's end IS the floor by construction:
#: the bars box with `cpu`, `mem` and the relocated `up` row is what remains, and 32×8 fits it
#: exactly (border 2 + 3 rows).
FOLD_HIDDEN_FIRST: tuple[str, ...] = (
    "spark", "core", "core-na", "ip", "model", "temp", "host", "os",
    "net", "disk-detail", "disk-bar", "swap", "cache", "free", "cores-count", "load",
)

#: The floor's keeps — deliberately NOT ladder keys, so the greedy loop cannot nibble past
#: them. Only the explicit height clamp below the ladder may remove one, in this surrender
#: order: uptime first, RAM next, the CPU bar last and never quietly.
ESSENTIAL_SURRENDER: tuple[str, ...] = ("up", "mem", "cpu")

#: Ladder positions for tests: a key earlier in the ladder is gone wherever a later key
#: survives — the fold order is a published contract, not an accident of the loop.
UNIT_PRIORITY: dict[str, int] = {name: index for index, name in enumerate(FOLD_HIDDEN_FIRST)}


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
    the caller's row: a bar is never the only carrier of a state.
    """
    if percent is None:
        # The gap text is *padded into the bar slot*: the row's value column stays the column,
        # so an `n/a` row and a reading row align identically (one gutter, one bar field, one
        # value edge — the alignment invariant includes the honest gaps).
        gap = "n/a"
        markup = f"[dim]{gap}{' ' * max(0, cells - len(gap))}[/dim]"
        return markup, gap + " " * max(0, cells - len(gap))
    filled = round(max(0.0, min(100.0, percent)) * cells / 100.0)
    colour = COLOURS[level(percent) or "normal"]
    markup = f"[{colour}]{BAR_FULL * filled}[/]" + f"[dim]{BAR_EMPTY * (cells - filled)}[/dim]"
    return markup, BAR_FULL * filled + BAR_EMPTY * (cells - filled)


def value_text(value: Optional[float]) -> str:
    """A utilisation number for a bar's neighbour — `None` stays `?`, never a fabricated 0."""
    return "?" if value is None else f"{value:4.1f}%"


def label_slot(section: str, label: str) -> tuple[str, str]:
    """A padded label for the section's gutter. The pad is what one-gutter alignment means:
    every row of a section starts its bar/value at `GUTTERS[section]` columns in."""
    return f"{label:<{GUTTERS[section]}}", label


def bar_row(section: str, label: str, percent: Optional[float], box_width: int):
    """`label | bar | value` at the section's fixed columns — or the honest degradation.

    Returns (markup, plain) when there is room for label+bar+value; when the box is too narrow
    for the bar at its minimum, the *bar* is what goes, never the number or the alignment
    (rule 4: a value alone is still a reading; a bar alone is a colour-only lie).
    """
    slot, _label_plain = label_slot(section, label)
    number = value_text(percent)
    fixed = GUTTERS[section] + 2 + VALUE_SLOT  # gutter, the two single-space joins, the value slot
    cells = box_width - fixed
    if cells < BAR_CELLS_MIN:
        return (f"{slot} {number}", f"{slot} {number}")
    graphic, plain = bar(percent, min(cells, BAR_CELLS_MAX))
    return (f"{slot} {graphic} {number:>{VALUE_SLOT}}", f"{slot} {plain} {number:>{VALUE_SLOT}}")


def value_row(section: str, label: str, value_markup: str, value_plain: str):
    """A plain `label | value` row on the same gutter (no bar of its own)."""
    slot, _label_plain = label_slot(section, label)
    return (f"{slot} {value_markup}", f"{slot} {value_plain}")


# -- section row builders ---------------------------------------------------------------

def _system_units(
    snapshot: SystemSnapshot, history: tuple[float, ...], box_width: int
) -> list[tuple[str, list[tuple[str, str]]]]:
    """The System box: identity lines, each its own fold unit (ids match the ladder)."""
    units: list[tuple[str, list[tuple[str, str]]]] = []
    host = f"[b]{escape(snapshot.hostname)}[/b]"
    units.append(("host", [value_row("system", _("host"), host, escape(snapshot.hostname))]))
    # `plain` is always the RENDERED text (costed and asserted as drawn): the fit happens once,
    # and the row's wrapped-row cost counts the line the box actually shows, not the raw data.
    name = fit(strip_control(snapshot.system_name), box_width - GUTTERS["system"] - 1)
    units.append(("os", [value_row("system", _("os"), escape(name), name)]))
    if snapshot.cpu_model:
        model = fit(snapshot.cpu_model, box_width - GUTTERS["system"] - 1)
        units.append(("model", [value_row("system", _("model"), escape(model), model)]))
    else:
        units.append(("model", [value_row("system", _("model"), "[dim]n/a[/dim]", "n/a")]))
    if snapshot.ip_address:
        units.append(("ip", [value_row("system", _("ip"), escape(snapshot.ip_address), snapshot.ip_address)]))
    else:
        units.append(("ip", [value_row("system", _("ip"), "[dim]n/a[/dim]", "n/a")]))
    units.append(("temp", _temp_lines(snapshot)))
    units.append(("up", _up_lines(snapshot, history, room=box_width)))
    return units


def _temp_lines(snapshot: SystemSnapshot) -> list[tuple[str, str]]:
    """The hottest zone, named by its own `type` file — or an honest `n/a`. No bar: temperature
    has no percent scale here, and drawing one over an invented axis is the fabricated-zero
    rule broken the other way. Colour is the band; the number is always shown."""
    readings = [zone for zone in snapshot.thermal if zone.celsius is not None]
    if not readings:
        return [value_row("system", _("temp"), "[dim]n/a[/dim]", "n/a")]
    hottest = max(readings, key=lambda zone: zone.celsius or 0.0)
    colour = COLOURS[temp_level(hottest.celsius) or "normal"]
    value = f"{hottest.celsius:.1f}°C"
    zone = escape(fit(hottest.name, 16))
    slot, _label = label_slot("system", _("temp"))
    return [(f"{slot} [{colour}]{value}[/] {zone}", f"{slot} {value} {hottest.name}")]


def _up_lines(
    snapshot: SystemSnapshot,
    history: tuple[float, ...],
    room: int = 999,
    section: str = "system",
) -> list[tuple[str, str]]:
    """Uptime — the last row standing. The sample count rides it only while the box has room.

    `section` picks the gutter: its home is the System box (6); on the floor it relocates to the
    bars box (8) re-padded, so the row still aligns with the bars beside it — one gutter per
    box, invariant included even for the moved row.
    """
    uptime = format_uptime(snapshot.uptime_seconds)
    slot, _label = label_slot(section, _("up"))
    row = f"{slot} {uptime}"
    plain = f"{slot} {uptime}"
    if history and len(row) + 3 + len(f"{len(history)} cpu samples") <= room:
        row += "   " + _("[dim]{count} cpu samples[/dim]").format(count=len(history))
        plain += f"   {len(history)} cpu samples"
    return [(row, plain)]


def _metrics_units(
    snapshot: SystemSnapshot, history: tuple[float, ...], box_width: int
) -> list[tuple[str, list[tuple[str, str]]]]:
    """The bars box: cpu line, load, core count, per-core rows, mem line, RAM detail, swap.

    The load triple and the core count have rows of their own (the pass-1 defect was exactly
    their sharing the aggregate cpu row's tail: bars started at two different columns). Here
    every bar in the section is built by the same `bar_row` on the same gutter and the same
    cell count, so the invariant is structural, not an alignment fix per row.
    """
    units: list[tuple[str, list[tuple[str, str]]]] = []
    units.append(("cpu", [bar_row("metrics", _("cpu"), snapshot.cpu_percent, box_width)]))
    load = format_load(snapshot)
    units.append(("load", [value_row("metrics", _("load"), load, load)]))
    cores = "?" if snapshot.cores is None else str(snapshot.cores)
    units.append(("cores-count", [value_row("metrics", _("cores"), cores, cores)]))
    per_core = snapshot.cpu_per_core
    if per_core is None:
        units.append(("core-na", [value_row("metrics", _("per-cpu"), "[dim]n/a[/dim]", "n/a")]))
    else:
        for index, value in enumerate(per_core):
            units.append(("core", [bar_row("metrics", f"cpu{index}", value, box_width)]))
    units.append(("mem", [bar_row("metrics", _("mem"), snapshot.memory_percent, box_width)]))
    avail = human_bytes(snapshot.memory_available)
    total = human_bytes(snapshot.memory_total)
    sizes = _("{avail} of {total}").format(avail=avail, total=total)  # words marked, bytes slots
    units.append(("free", [value_row("metrics", _("free"), escape(sizes), sizes)]))
    units.append(("cache", [_cache_row(snapshot, box_width)]))
    units.append(("swap", _swap_lines(snapshot, box_width)))
    return units


def _swap_lines(snapshot: SystemSnapshot, box_width: int) -> list[tuple[str, str]]:
    """Swap as an aligned bar row, or `none`, or `n/a` — the service's three-state answer kept.

    `SwapTotal: 0` is the machine saying it has no swap; an absent meminfo line is the sample not
    answering. Both are honest, neither is a zero-filled bar.
    """
    if snapshot.swap_total is None:
        return [value_row("metrics", _("swap"), "[dim]n/a[/dim]", "n/a")]
    if snapshot.swap_total <= 0:
        return [value_row("metrics", _("swap"), "[dim]none[/dim]", "none")]
    used = snapshot.swap_used or 0
    percent = 100.0 * used / snapshot.swap_total
    return [bar_row("metrics", _("swap"), percent, box_width)]


def _fits(box_width: int, section: str, plain: str) -> bool:
    """Does a `label | content` row of this section stay on one line inside this box?"""
    return GUTTERS[section] + 1 + len(plain) <= box_width


def _cache_row(snapshot: SystemSnapshot, box_width: int) -> tuple[str, str]:
    """The RAM detail: cache, plus buffers while it fits — degraded before it ever wraps.

    A wrapped secondary row would push the history sparkline out of a 64-column window for no
    information gain (the buffers tail is context, the cache number is the content), so the
    tail gives way to width exactly like the net totals do.
    """
    cache = human_bytes(snapshot.memory_cached)
    buffers = human_bytes(snapshot.memory_buffers)
    full = _("{cache}  buffers {buffers}").format(cache=cache, buffers=buffers)
    plain = full if _fits(box_width, "metrics", full) else _("{cache}").format(cache=cache)
    return value_row("metrics", _("cache"), escape(plain), plain)


def _disk_units(snapshot: SystemSnapshot, box_width: int) -> list[tuple[str, list[tuple[str, str]]]]:
    """Per mount: a bar row labelled by the mount, then its total/used/free detail line.

    The rates the owner's sketch named (disk read/write) are not what the service samples —
    the 30-second disk cadence answers *usage*; I/O rates would need `/proc/diskstats` deltas,
    a new data class this chunk's service budget forbids. Usage lines ship; the rates are
    reported as declined, not faked (§6).
    """
    units: list[tuple[str, list[tuple[str, str]]]] = []
    for disk in snapshot.disks:
        label = fit(disk.mount, GUTTERS["disk"] - 1)
        if disk.error:
            # An error row is not a bar row — it owes nothing to the bar column, so the mount
            # gets its real room here (§6: the error is the most important text in the box).
            units.append(("disk-bar", [value_row(
                "disk", escape(fit(disk.mount, 14)), f"[yellow]{escape(disk.error)}[/yellow]",
                f"{fit(disk.mount, 14)} {disk.error}",
            )]))
            continue
        units.append(("disk-bar", [bar_row("disk", escape(label), disk.percent, box_width)]))
        total, used, free = human_bytes(disk.total), human_bytes(disk.used), human_bytes(disk.free)
        # The three numbers the owner named, degraded segment by segment instead of wrapping:
        # `used` is the segment that must always survive a narrow box. Every wording is a
        # marked template carrying the byte strings as data slots (§11 P21).
        candidates = (
            _("total {total}  used {used}  free {free}").format(total=total, used=used, free=free),
            _("total {total}  used {used}").format(total=total, used=used),
            _("used {used}  free {free}").format(used=used, free=free),
            _("used {used}").format(used=used),
        )
        plain = next((text for text in candidates if _fits(box_width, "disk", text)), candidates[-1])
        units.append(("disk-detail", [value_row("disk", "", escape(plain), plain)]))
    return units


def _net_units(snapshot: SystemSnapshot, box_width: int) -> list[tuple[str, list[tuple[str, str]]]]:
    """Down and up: the current rate, and since-boot totals when the row has room.

    One atomic unit: the Network box shows both rates or none — half a link pair is the kind of
    half-answer the §6 rule refuses. The `(total)` tail is per-row degradation, handled by width.
    """
    rows: list[tuple[str, str]] = []
    for label, rate, total in (
        (_("down"), snapshot.net_rx_rate, snapshot.net_rx_bytes),
        (_("up"), snapshot.net_tx_rate, snapshot.net_tx_bytes),
    ):
        shown = format_rate(rate)
        tail = f"  ({human_bytes(total)})" if total is not None else ""
        room = box_width - GUTTERS["net"] - 1
        keep_tail = bool(tail) and len(shown + tail) <= max(room, len(shown))
        text = shown + (tail if keep_tail else "")
        rows.append(value_row("net", label, escape(shown) + (escape(tail) if keep_tail else ""), text))
    return [("net", rows)]


# -- the plan ---------------------------------------------------------------------------


@dataclass
class Report:
    """The whole monitor for one size: per-section rows, layout mode, sparkline visibility.

    The view renders this literally — `display` per box, `layout` direction per mode, text only
    when a section's rows moved — so the fold logic lives once, in a pure structure a test can
    read field by field.
    """

    sections: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    columns: bool = False
    spark: bool = False

    def text(self, section: str) -> str:
        return "\n".join(markup for markup, _plain in self.sections.get(section, []))


def _rows_cost(rows: list[tuple[str, str]], box_width: int) -> int:
    """Screen rows a set of rows costs: every row, every wrap, honest (§8's budget discipline)."""
    if box_width <= 0:  # pragma: no cover - defensive
        return len(rows)
    return sum(max(1, math.ceil(len(plain) / box_width)) for _markup, plain in rows)


def _section_rows(units: list[tuple[str, list[tuple[str, str]]]]) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for _key, rows_of_unit in units:
        rows.extend(rows_of_unit)
    return rows


def _layout_cost(
    kept: dict[str, list[tuple[str, list[tuple[str, str]]]]],
    columns: bool,
    box_widths: dict[str, int],
    spark: bool,
) -> int:
    """Rows the kept sections occupy at this mode: boxes (chrome + rows), columns take max."""
    def column_total(names: tuple[str, ...]) -> int:
        total = 0
        for name in names:
            units = kept.get(name) or []
            if not units:
                continue
            total += BOX_BORDER + _rows_cost(_section_rows(units), box_widths[name])
        return total

    if columns:
        body = max(column_total(COLUMNS["left"]), column_total(COLUMNS["right"]))
    else:
        body = column_total(SECTION_ORDER)
    return body + (SPARK_COST if spark else 0)


def _relocate_uptime(
    kept: dict[str, list[tuple[str, list[tuple[str, str]]]]], snapshot: SystemSnapshot, history: tuple[float, ...],
    box_widths: dict[str, int]
) -> None:
    """Floor rule: when only the identity-poor System row is up, it rides the bars box.

    The ladder ends at CPU + RAM + uptime (owner's floor). Uptime lives in System; when every
    other System row has folded away, keeping a whole box (2 border rows) to show one line
    would *cost* the floor its bars — so the line moves into the bars box instead. Same value,
    same label, one fewer box.
    """
    system_units = kept.get("system") or []
    if [key for key, _rows in system_units] != ["up"]:
        return
    kept["system"] = []
    metrics_units = kept.setdefault("metrics", [])
    up_rows = _up_lines(snapshot, history, room=box_widths["metrics"], section="metrics")
    metrics_units.append(("up", up_rows))


def plan_report(
    snapshot: Optional[SystemSnapshot],
    history: tuple[float, ...] = (),
    *,
    width: int = 78,
    height: int = 99,
) -> Report:
    """The boxed report for one size — pure, deterministic, testable rung by rung.

    `width` picks the arrangement (two columns at/above `TWO_COL_INNER`, otherwise one stack —
    the horizontal fold happens *before* any row is lost); `height` then removes fold units in
    `FOLD_HIDDEN_FIRST` order — the sparkline first, per-core rows next (cpu15 before cpu0) —
    re-costing the real layout (boxes, chrome, wrapped rows, column max) after every single
    drop. If the ladder bottoms out above the floor, the rows give way inside the bars box
    itself: uptime, then RAM, and the CPU bar is the last row the monitor ever gives up.
    """
    if snapshot is None:
        # P2's empty state, boxed: the bars box alone says it, nothing else composes.
        line = "[dim]" + _("no sample taken yet") + "[/dim]"
        return Report(sections={"metrics": [(line, line)]}, columns=False, spark=False)

    columns = width >= TWO_COL_INNER
    box_width = (width // 2 if columns else width) - BOX_CHROME
    box_widths = {name: max(8, box_width) for name in SECTION_ORDER}

    kept: dict[str, list[tuple[str, list[tuple[str, str]]]]] = {
        "system": _system_units(snapshot, history, box_widths["system"]),
        "metrics": _metrics_units(snapshot, history, box_widths["metrics"]),
        "disk": _disk_units(snapshot, box_widths["disk"]),
        "net": _net_units(snapshot, box_widths["net"]),
    }
    spark = True

    def cost(show_spark: Optional[bool] = None) -> int:
        return _layout_cost(kept, columns, box_widths, spark if show_spark is None else show_spark)

    def drop_unit(key: str) -> bool:
        """Remove the first (or for cores, last) unit of this fold id. True if one went."""
        for units in kept.values():
            positions = range(len(units) - 1, -1, -1) if key == "core" else range(len(units))
            for position in positions:
                if units[position][0] == key:
                    del units[position]
                    return True
        return False

    while cost() > height:
        if spark:
            spark = False  # the history row is the first thing a short window drops
            continue
        moved = False
        for key in FOLD_HIDDEN_FIRST:
            if key == "spark":
                continue
            if drop_unit(key):
                moved = True
                break
        if not moved:
            break  # nothing foldable remains; the clamp below shaves the bars box itself
    _relocate_uptime(kept, snapshot, history, box_widths)
    if not spark and cost() <= height - SPARK_COST:
        spark = True  # the relocation freed rows; the history row earns its place back
    if cost() > height:
        # Harder than the floor: shave inside the bars box, uptime first, RAM next; the CPU
        # bar row is the last thing on this screen.
        for units_key in ("up", "mem"):
            while cost() > height:
                if not drop_unit(units_key):
                    break
        while cost() > height:
            for units in kept.values():
                if units and units[0][0] == "cpu":
                    del units[0]
                    break
            else:
                break
    sections = {name: _section_rows(units) for name, units in kept.items() if units}
    return Report(sections=sections, columns=columns, spark=spark)


def format_metrics(snapshot: Optional[SystemSnapshot], history: tuple[float, ...] = ()) -> str:
    """The full stacked report as one text block — P2's pure entry point, kept alive.

    The boxed borders are the *view's* chrome (Textual paints them), so this flattened form
    carries plain title lines where the boxes' would be; every row template, gutter, threshold
    and degradation rule is the mounted one, byte for byte — what the tests read here is what
    the screen shows there.
    """
    if snapshot is None:
        return "[dim]" + _("no sample taken yet") + "[/dim]"
    report = plan_report(snapshot, history, width=78, height=999)
    blocks: list[str] = []
    for name in SECTION_ORDER:
        rows = report.sections.get(name)
        if not rows:
            continue
        head = f"[b]{escape(SECTION_TITLES[name])}[/b]"
        blocks.append("\n".join([head] + [markup for markup, _plain in rows]))
    return "\n".join(blocks)
