"""Window geometry rules (§4: wm/geometry.py).

Pure integers in, tuples out — no Textual import — so the placement/clamping logic is testable without
a mounted app. The window manager owns *when* these run; this module owns *what* the numbers are.

Sizing convention: a window's ``cols``/``rows`` are its **outer** size, including the 1-cell border and
the 1-row title bar, because Textual sizes widgets with border-box semantics (verified on 8.2.8).

P20 adds the tiling algebra at the bottom of this file: the same rule, integers in and rectangles out,
table-tested without a terminal (`tests/test_tiling.py`). Nothing there mutates a window record, reads
the DOM, or knows a workspace exists — it answers "where do N visible windows go in this area".
"""

from __future__ import annotations

from typing import Optional

# Accepted P1 defaults (architecture.md §14, confirmed 2026-10-03): current values, not immutable
# forever — but the geometry system below is not to be redesigned around a change to them.
DEFAULT_SIZE = (48, 12)
MINIMUM_SIZE = (32, 8)

# Rows the window chrome eats: top border, title bar, bottom border.
CHROME_ROWS = 3
# Columns the window chrome eats: left border, right border.
CHROME_COLS = 2

# Stagger for cascading new windows, and how many steps before wrapping so a corner of the desktop
# does not drift off-screen on a small terminal.
CASCADE_STEP = 2
CASCADE_WRAP = 6


def content_size(cols: int, rows: int) -> tuple[int, int]:
    """What the app inside the window actually gets."""
    return max(0, cols - CHROME_COLS), max(0, rows - CHROME_ROWS)


def clamp_size(
    cols: int, rows: int, min_cols: int, min_rows: int, area_cols: int, area_rows: int
) -> tuple[int, int]:
    """Floor at the window's own minimum, ceiling at the desktop area.

    A window can never be smaller than its minimum even if the desktop is smaller — the 80x24 floor
    (§14) guarantees that case cannot arise while the desktop is shown, and the too-small screen
    handles everything below it.
    """
    cols = max(min_cols, min(cols, max(min_cols, area_cols)))
    rows = max(min_rows, min(rows, max(min_rows, area_rows)))
    return cols, rows


def clamp_position(
    x: int, y: int, cols: int, rows: int, area_cols: int, area_rows: int
) -> tuple[int, int]:
    """Keep the whole window inside the area, which keeps the title bar reachable (§4)."""
    max_x = max(0, area_cols - cols)
    max_y = max(0, area_rows - rows)
    return max(0, min(x, max_x)), max(0, min(y, max_y))


def clamp_geometry(
    x: int,
    y: int,
    cols: int,
    rows: int,
    min_cols: int,
    min_rows: int,
    area_cols: int,
    area_rows: int,
) -> tuple[int, int, int, int]:
    """Size first, then position: a shrunk window may fit in a spot the oversized one could not."""
    cols, rows = clamp_size(cols, rows, min_cols, min_rows, area_cols, area_rows)
    x, y = clamp_position(x, y, cols, rows, area_cols, area_rows)
    return x, y, cols, rows


def max_size(area_cols: int, area_rows: int, min_cols: int, min_rows: int) -> tuple[int, int]:
    return clamp_size(area_cols, area_rows, min_cols, min_rows, area_cols, area_rows)


def cascade(
    index: int, cols: int, rows: int, area_cols: int, area_rows: int
) -> tuple[int, int]:
    """Deterministic staircase placement for new windows, wrapped and clamped into the area."""
    step = index % CASCADE_WRAP
    return clamp_position(step * CASCADE_STEP, step * CASCADE_STEP, cols, rows, area_cols, area_rows)


def in_resize_zone(local_x: int, local_y: int, cols: int, rows: int, thickness: int = 2) -> bool:
    """True when a click landed in the bottom-right corner grip area (§4).

    The zone is ``thickness`` cells from each edge, which covers the border cell too — an invisible
    1-cell target would be nearly impossible to hit with a mouse over SSH.
    """
    return local_x >= cols - thickness and local_y >= rows - thickness


# -- tiling (§11 P20) -----------------------------------------------------------------
#
# One arrangement, documented in `architecture/20-tiling-layout.md`: a **uniform grid**, filled
# row-major (left to right, then top to bottom), whose last row may be short and is stretched across
# the whole layer width so the grid still covers the desktop exactly. The rectangle shape is
# deliberately the same `(x, y, cols, rows)` the records and `clamp_geometry` already speak, so tiling
# is *another producer of the numbers the window manager already applies*, never a second model of
# them (§14 consequence #3, §20's "no redesign" non-goal).
#
# Four invariants, and nothing is returned unless all four hold:
#
# 1. **in bounds**   — `0 <= x`, `x + cols <= area_cols`, the same on y;
# 2. **no overlap**  — no two rectangles share a cell;
# 3. **exact coverage** — for a non-empty set the union *is* the layer: no dead strip at the bottom
#    or the right edge;
# 4. **the floor**   — every rectangle is at least `min_cols` × `min_rows`, the minimum sizes §14
#    confirmed in P1 (or the largest of the windows' own minima — the caller passes that), because
#    the column count is only ever chosen from the counts that satisfy it.
#
# When no arrangement can satisfy all four — the visible set is bigger than `grid_capacity` — the
# answer is `None`, not a set of rectangles that breaks one of them. That refusal is the limitation
# §11 P20 asks to be made *explicit*: the window manager then touches nothing and says why, following
# `clamp_size`'s existing precedent that a window's minimum is not tradeable against the size of the
# desktop. It cannot be reached by the keys, either: `grid_columns` only ever answers with a legal
# count, so a ratio press cannot walk the grid into an illegal shape.

#: The two layout modes a workspace can be in (§20's `layout:` field). Plain strings, because
#: `shell.layout`, the session file and `WindowState`'s values all speak JSON scalars (§6).
FLOATING = "floating"
TILED = "tiled"
LAYOUT_MODES: tuple[str, ...] = (FLOATING, TILED)

#: What an *automatic* cell aims at: twice as wide as it is tall in character cells, which is roughly
#: square on a terminal (a glyph cell is about 1:2). `grid_columns` scores every legal column count
#: against it with cross-multiplication — no float, no division by zero, same inputs same answer — and
#: takes the closest, so an untouched grid of N windows is "N square-ish cells, as evenly packed as the
#: floor allows" and a wide-short layer gets rows instead of columns.
AUTOMATIC_CELL_ASPECT = (2, 1)

#: The most columns a grid may have, automatic or pinned. Past a dozen columns every cell on a
#: 200-wide terminal is at the floor anyway; the cap costs nothing, keeps `grid_columns`' search and
#: the ratio key's walk short, and bounds what the shape request can ask for.
MAX_COLUMNS = 12


def grid_capacity(
    area_cols: int,
    area_rows: int,
    min_cols: int = MINIMUM_SIZE[0],
    min_rows: int = MINIMUM_SIZE[1],
) -> int:
    """How many windows this layer tiles at the floor — 0 when it cannot tile even one.

    The count is `⌊area_cols / min_cols⌋ × ⌊area_rows / min_rows⌋`: cells are the floor's size at
    best, so that product is both necessary and sufficient — a set that fits it has a legal column
    count (`_legal_columns` returns at least one) and a larger set has none. It is the number the
    window manager names when it refuses, and the number the 80×24 floor is judged by: the layer at
    §14's minimum is 80×22, so four windows tile there and five never will.

    0 means the layer is narrower or shorter than one minimum window. While the desktop is shown §14
    makes that impossible — below the floor `TooSmallScreen` owns the terminal and no window geometry
    is computed at all — but the answer is defined rather than left to a crash, exactly as
    `clamp_size` defines what happens in a case its own docstring says cannot arise.
    """
    if min_cols < 1 or min_rows < 1:
        return 0
    columns = area_cols // min_cols
    rows = area_rows // min_rows
    if columns < 1 or rows < 1:
        return 0
    return columns * rows


def _rows_for(count: int, columns: int) -> int:
    return -(-count // columns)  # integer ceil: no float enters the combinatorics


def _fits(
    columns: int, count: int, area_cols: int, area_rows: int, min_cols: int, min_rows: int
) -> bool:
    """True when a `columns`-wide grid gives every one of `count` windows at least its own cell.

    The cell is the *floor* of the division on each axis, which is the smallest a cell in that shape
    can be: the shortest row is an even split of the height, and a short last row is only ever wider
    than a full one. So passing this test is what invariants 1–4 are made of.
    """
    return (
        1 <= columns
        and area_cols // columns >= min_cols
        and area_rows // _rows_for(count, columns) >= min_rows
    )


def _legal_columns(
    count: int, area_cols: int, area_rows: int, min_cols: int, min_rows: int
) -> list[int]:
    """Every column count that keeps all four invariants, smallest first. Empty means "cannot tile"."""
    ceiling = min(max(count, 0), MAX_COLUMNS, max(area_cols, 0))
    return [
        columns
        for columns in range(1, ceiling + 1)
        if _fits(columns, count, area_cols, area_rows, min_cols, min_rows)
    ]


def _aspect_gap(columns: int, count: int, area_cols: int, area_rows: int) -> int:
    """How far this shape's cell is from `AUTOMATIC_CELL_ASPECT`, in cross-multiplied cells."""
    cell_cols = area_cols // columns
    cell_rows = area_rows // _rows_for(count, columns)
    target_cols, target_rows = AUTOMATIC_CELL_ASPECT
    return abs(cell_cols * target_rows - cell_rows * target_cols)


def grid_columns(
    count: int,
    area_cols: int,
    area_rows: int,
    columns: Optional[int] = None,
    min_cols: int = MINIMUM_SIZE[0],
    min_rows: int = MINIMUM_SIZE[1],
) -> Optional[int]:
    """How many columns a tiled grid of `count` windows gets — or None when it cannot have any.

    * `columns=None` — the automatic shape: the legal count whose cell is closest to
      `AUTOMATIC_CELL_ASPECT` (a tie goes to the *fewer* columns, because the wider cell is the
      friendlier mistake on a small terminal). Recomputed on every reflow, so an untouched workspace
      keeps adapting to the terminal it is in.
    * `columns=n` — the shape a ratio key pinned. `n` is never obeyed blindly: it is moved to the
      **nearest legal count**, so a key press can widen the grid but cannot push a cell below the
      floor or a window outside the layer. That is also why ± round-trips: from an automatic 2, +1
      asks for 3 and −1 asks for 1 again, and both answers are legal-or-nearest-legal.
    * `count <= 0` — None. There is no grid to have an opinion about; `tile_grid` answers `[]` before
      it ever asks.
    * `count > grid_capacity(...)` — None: no count is legal, so the arrangement is refused rather
      than faked with rectangles that break the floor or the bounds.
    """
    if count <= 0:
        return None
    legal = _legal_columns(count, area_cols, area_rows, max(1, min_cols), max(1, min_rows))
    if not legal:
        return None
    if columns is None:
        return min(
            legal, key=lambda candidate: (_aspect_gap(candidate, count, area_cols, area_rows), candidate)
        )
    wanted = max(1, min(int(columns), MAX_COLUMNS))
    return min(legal, key=lambda candidate: (abs(candidate - wanted), candidate))


def _span(total: int, parts: int) -> list[int]:
    """Divide `total` cells into `parts` pieces as evenly as integers allow.

    The remainder lands on the *leading* pieces and the pieces always sum to `total`. That sum is
    invariants 1–3: the widths in a row fill the layer exactly, the row heights fill it exactly, so
    nothing overlaps, nothing falls outside and nothing is left uncovered — with no float anywhere.
    """
    if parts <= 0:
        return []
    base, extra = divmod(total, parts)
    return [base + (1 if index < extra else 0) for index in range(parts)]


def tile_grid(
    count: int,
    area_cols: int,
    area_rows: int,
    columns: Optional[int] = None,
    min_cols: int = MINIMUM_SIZE[0],
    min_rows: int = MINIMUM_SIZE[1],
) -> Optional[list[tuple[int, int, int, int]]]:
    """Where `count` visible windows go: one `(x, y, cols, rows)` per window, in tile order.

    The caller lists its windows in tile order and reads the rectangles back in the same order, so
    this function never needs to know a window exists: it is the arrangement, the window manager is
    the placement. The cases §11 P20's gate names are defined rather than incidental:

    * ``count <= 0`` → ``[]``. An empty tiled workspace is an empty layer — which is what gives
      minimise, restore and close somewhere deterministic to come back to, and what lets the manager
      call this unconditionally instead of special-casing "no windows".
    * ``count == 1`` → the whole layer, whatever the shape request says. One window *is* the grid:
      there is no second cell to trade width with, so the request cannot mean anything yet, and it is
      simply remembered for when a second window arrives. A layer that cannot hold even one window at
      its floor is the exception, and it is refused like any other impossibility — "fill the layer"
      is not a legal rectangle when the layer is smaller than the minimum.
    * ``count >= 2`` → `grid_columns` picks the shape, the layer is divided exactly, cells are filled
      row-major, and the short last row — when `count` is not a whole number of rows — is stretched
      across the full width so the union is still the whole layer.
    * ``None`` → this area cannot tile this many windows at their floors (`grid_capacity` says how
      many it can). No rectangle is produced, because every rectangle that would fit the count breaks
      the floor, the bounds or the non-overlap rule.
    """
    if count <= 0:
        return []
    chosen = grid_columns(count, area_cols, area_rows, columns, min_cols, min_rows)
    if chosen is None:
        return None
    heights = _span(area_rows, _rows_for(count, chosen))
    rectangles: list[tuple[int, int, int, int]] = []
    y = 0
    placed = 0
    for height in heights:
        in_row = min(chosen, count - placed)
        x = 0
        for width in _span(area_cols, in_row):
            rectangles.append((x, y, width, height))
            x += width
        placed += in_row
        y += height
    return rectangles
