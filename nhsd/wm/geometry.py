"""Window geometry rules (§4: wm/geometry.py).

Pure integers in, tuples out — no Textual import — so the placement/clamping logic is testable without
a mounted app. The window manager owns *when* these run; this module owns *what* the numbers are.

Sizing convention: a window's ``cols``/``rows`` are its **outer** size, including the 1-cell border and
the 1-row title bar, because Textual sizes widgets with border-box semantics (verified on 8.2.8).
"""

from __future__ import annotations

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
