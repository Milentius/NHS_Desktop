"""Compact desktop tiles — the launcher grid embedded in the desktop itself (post-P23 enhancement).

The owner direction after P23 named this surface "desktop tiles"; `19-widget-dashboard.md` kept
the word for windows, and the roadmap's tile ambitions (§13) stay parked. What is built here is
deliberately the smallest honest version: a grid of compact, terminal-native tiles sitting in
the window layer behind the windows, one per registered application plus one per configured
file/folder shortcut. There is no drag-and-drop, no arbitrary positioning, no icon management
and no per-tile state — the deferrals `development-notes.md` records by name.

The rules the surface honours:

* **One view, two data sources, no inventory.** App tiles are `AppSpec` data handed in by the
  shell — `apps/registry.py`, §3's single source, the same list the palette and the Start menu
  read — and folder tiles are `settings.TileShortcut` data. `tile_entries` is pure: specs and
  shortcuts in, entries out, so the composition is testable without a terminal. Nothing here
  names an application, builds a view, or keeps a second list.
* **Launch is somebody else's job.** A double-click or **enter** posts `DesktopTiles.Activated`
  carrying the entry up the DOM (§1: widgets report, the screen acts); `WorkspaceScreen` opens
  it through `DesktopContext.open_app` — §3's single door, so singletons refocus, a dead id
  notifies instead of raising (§6), and a folder entry simply rides the same channel with
  `path=` (the §11 P14 delivery hook, answered by the Files view).
* **Focus *is* selection.** One Tile widget per tile, in Textual's own focus chain (§0: never a
  second focus system); the highlight carries three cues — bold, background, and the `▸`
  marker drawn into the first line — because `Window.set_active`'s 8-colour rule says a
  colour-only state is invisible on the floor tier (§14).
* **The grid is Textual's layout engine.** `layout: grid` with `min_column_width` re-flows the
  columns at every resize and `grid_size` reports the shape back — the arrow keys and the
  painting therefore cannot drift apart, because they read the same number.
* **No timers.** The double-click is `events.Click.chain` (a measured 8.2.8 fact: chain counts
  consecutive clicks on the same widget), so §8's interval audit stays exactly as P23 closed it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable, NamedTuple, Optional

from rich.markup import escape
from textual.binding import Binding
from textual.containers import ItemGrid
from textual.message import Message
from textual.widgets import Static

from nhsd.util.i18n import _
from nhsd.util.text import strip_control

if TYPE_CHECKING:  # pragma: no cover - typing only: the grid reaches no app at runtime (§2)
    from nhsd.apps import AppSpec
    from nhsd.settings import TileShortcut

#: The glyph a folder shortcut's tile carries — the same one-character contract as
#: `AppSpec.glyphs[1]` (§3), text-presentation rather than emoji-wide where the font allows.
FOLDER_GLYPH = "🗀"

#: The narrowest cell the grid may hand a tile before it prefers another row. The number is
#: the tile's own arithmetic (label + path lines), not the window manager's; §14's 80-column
#: floor then guarantees at least four cells side by side on the supported desktop.
MIN_CELL_WIDTH = 18

class TileEntry(NamedTuple):
    """One tile's whole declaration — pure data, frozen all the way down.

    `app_id` is a registry id and `path` (when set) the §11 P14 delivery argument; the shell
    passes both to `DesktopContext.open_app` without ever asking *which* application this is.
    `title` and `sub` are display data (escaped at paint, never markup — §9), and `sub` is the
    honest second line: an app shows its registry category, a folder shows its configured path.
    """

    kind: str  # "app" | "folder" — the activation's one distinction
    app_id: str
    title: str
    sub: str
    glyph: str
    path: Optional[str] = None


def tile_entries(
    specs: "Iterable[AppSpec]",
    shortcuts: "Iterable[TileShortcut]",
) -> tuple[TileEntry, ...]:
    """Compose the grid's entries from registry data and shortcut data — apps first, folders
    after, each in the order it was handed over.

    Module-level and pure so a headless test reads the composition itself (`test_tiles.py`),
    the way `group_apps` lets the Start menu's categorisation be tested without a screen.
    Fields are read off duck, exactly as `group_apps` reads `AppSpec`: a registry line or a
    shortcut that appears tomorrow changes the output with no edit to this module.
    """
    entries: list[TileEntry] = [
        TileEntry("app", app_spec.id, app_spec.title, app_spec.category, app_spec.glyphs[1])
        for app_spec in specs
    ]
    entries += [
        TileEntry("folder", shortcut.launch_app, shortcut.label, shortcut.path, FOLDER_GLYPH,
                  shortcut.path)
        for shortcut in shortcuts
    ]
    return tuple(entries)


class Tile(Static):
    """One compact tile: `▸ 🗀 Label` on the glyph line, its data dim on the second.

    The widget holds no launch logic: keys and clicks turn into *messages* (§1). Clicking a
    tile focuses it — Textual 8.2.8 focuses a focusable widget under the pointer itself
    (measured), and `on_click` still re-asserts it so the selection never depends on the
    framework's convenience; a second click of the same chain (`chain == 2`) activates.
    """

    DEFAULT_CSS = """
    Tile {
        width: 100%;
        height: 2;
        padding: 0 1;
        background: $panel;
    }
    Tile:focus {
        /* Focus *is* selection: the primary background plus the `▸` marker and bold carried in
           the text itself — the three-cue rule §4 sets for any state the desktop must show on
           an 8-colour terminal, where the background variable may resolve to `default`. */
        background: $primary;
        text-style: bold;
    }
    """

    BINDINGS = [
        Binding("enter", "activate_tile", _("Open")),
        Binding("up", "tile_cursor('up')", "", show=False),
        Binding("down", "tile_cursor('down')", "", show=False),
        Binding("left", "tile_cursor('left')", "", show=False),
        Binding("right", "tile_cursor('right')", "", show=False),
    ]

    class Activated(Message):
        """One tile was activated by its own key or the double click; the grid answers for it."""

        def __init__(self, tile: "Tile") -> None:
            super().__init__()
            self.tile = tile

    def __init__(self, entry: TileEntry) -> None:
        super().__init__()
        self.entry = entry
        self.can_focus = True

    # -- painting --------------------------------------------------------------------

    def on_mount(self) -> None:
        self._paint()

    def watch_has_focus(self, has_focus: bool) -> None:
        """The selection marker rides the text, so a focus change repaints this one tile only.

        `has_focus` is Textual's own reactive (`Widget.has_focus`, the same one the `:focus`
        pseudo-class reads) — a watcher on it is using the framework's focus state, not
        keeping a second copy of it (§0).
        """
        self._paint()

    def _paint(self) -> None:
        entry = self.entry
        marker = "▸" if self.has_focus else " "
        line = f"{marker} {entry.glyph} {escape(entry.title)}"
        # `sub` is configured or registry text (a path, a category): data, escaped and shown
        # with control characters stripped, never markup (§9).
        sub = escape(strip_control(entry.sub))
        self.update(f"{line}\n[dim]{sub}[/dim]")

    # -- the doors -------------------------------------------------------------------

    def on_click(self, event) -> None:
        """Mouse door: single click selects, a double-click activates (§7's both-doors rule).

        `chain` is the number of clicks in the chain — measured on 8.2.8, `pilot.double_click`
        (and the real driver) deliver chain 1 then chain 2 to the same widget, so "exactly one
        activation per double-click" is assertable without a timer (§8).
        """
        if event.button != 1:
            return  # right/middle are inert: there is no context menu here yet
        if event.chain == 2:
            self._activate()
        else:
            self.focus()

    def action_activate_tile(self) -> None:
        """**enter** on the focused tile."""
        self._activate()

    def action_tile_cursor(self, direction: str) -> None:
        grid = self.parent
        if isinstance(grid, DesktopTiles):
            grid.move_focus(self, direction)

    def _activate(self) -> None:
        self.post_message(Tile.Activated(self))


class DesktopTiles(ItemGrid):
    """The grid itself: compact tiles in the window layer, behind every window.

    The composition belongs to `WorkspaceScreen` (§1: this widget imports no app, service, or
    shell type); the shell hands over `tile_entries(registry.APPS, settings.tile_shortcuts())`
    and answers the `Activated` message. `ItemGrid` is the framework's own grid container:
    `min_column_width` re-flows the columns at every layout pass — no hand-computed columns
    that could disagree with the painting — and `layout.grid_size` is what `move_focus` reads.

    Mounted as the *first* child of the `WindowLayer`, every window mounts above it in DOM
    order (§4: DOM order is the z stack), so the compositor hit-tests a covering window first
    and a click that lands on a window can never reach the tile painted underneath.
    """

    DEFAULT_CSS = """
    DesktopTiles {
        width: 100%;
        height: auto;
        layout: grid;
        grid-gutter: 1 1;
    }
    """

    class Activated(Message):
        """A tile entry was activated; `WorkspaceScreen` launches it through the registry door."""

        def __init__(self, entry: TileEntry) -> None:
            super().__init__()
            self.entry = entry

    def __init__(self, entries: Iterable[TileEntry], **kwargs) -> None:
        self._entries = tuple(entries)
        kwargs.setdefault("min_column_width", MIN_CELL_WIDTH)
        # Rows keep their natural (tile) height and the grid its `auto` height, so the tiles
        # pack at the top-left of the desktop instead of stretching over it like the tiler's
        # grid (§11 P20) — this is a launcher surface, not a window arrangement.
        kwargs.setdefault("stretch_height", False)
        # A remainder row is honest: 13 entries at 5 columns end 3 short, and `regular=True`
        # would rather squeeze the grid to one column than show that (§8's measured answer).
        kwargs.setdefault("regular", False)
        super().__init__(**kwargs)

    @property
    def entries(self) -> tuple[TileEntry, ...]:
        return self._entries

    @property
    def columns(self) -> int:
        """The column count the layout engine last used (1 before a first arrange)."""
        grid_size = self.layout.grid_size
        return max(1, grid_size[0]) if grid_size else 1

    def compose(self):
        for entry in self._entries:
            yield Tile(entry)

    def on_mount(self) -> None:
        # The keyboard's door opens where the chain already points: the grid is the desktop's
        # only focusable surface at boot, so focus starts on the first tile and arrows/enter
        # work with no ceremony (§0: the framework's focus, never a second one).
        first = next(iter(self.query(Tile)), None)
        if first is not None:
            first.focus()

    def on_tile_activated(self, event: Tile.Activated) -> None:
        """Answer for a tile: the grid forwards the *entry*, the shell never meets the widget."""
        self.post_message(DesktopTiles.Activated(event.tile.entry))

    def move_focus(self, tile: Tile, direction: str) -> None:
        """Arrow navigation: row-major over the painted grid, clamped at every edge.

        Up/down hold the column and move a whole row-step; left/right step within the row. A
        move that would leave the grid does nothing — predictable stopping, not wrap-around,
        because the remainder row is shorter and wrapping would teleport the cursor (§7's
        "keyboard answers the same way every time").
        """
        tiles = tuple(self.query(Tile))
        if not tiles or tile not in tiles:
            return
        index = tiles.index(tile)
        columns = self.columns
        row, column = divmod(index, columns)
        target: Optional[int] = None
        if direction == "left" and column > 0:
            target = index - 1
        elif direction == "right" and column + 1 < columns and index + 1 < len(tiles):
            target = index + 1
        elif direction == "up" and row > 0:
            target = index - columns
        elif direction == "down":
            candidate = index + columns
            if candidate < len(tiles):
                target = candidate
        if target is not None:
            tiles[target].focus()


__all__ = [
    "DesktopTiles",
    "FOLDER_GLYPH",
    "MIN_CELL_WIDTH",
    "Tile",
    "TileEntry",
    "tile_entries",
]
