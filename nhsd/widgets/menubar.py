"""`MenuBar` — the editor window's one-row menu strip and its overlay sheets.

Three pieces, one door each, all in this file because they are one affordance:
`MenuBar` (the row: File / Edit / View / AI, or a collapsed single `Menu` chip),
`MenuOverlay` (the absolute sheet the popups hang from, and the click that puts
them away), and `MenuSheet` (the bordered list under the open title). The pattern
is the IDE's Shortcuts panel, ADAPTED, not imported (§1: no app — and no widget —
reaches sideways), and the two facts that pattern proved survive here: a press on
the backdrop is a dismissal and nothing else (the hit test lands on the overlay,
so no cursor moves and no control under the sheet is activated), and every entry
routes through the host's own `action_*` door — a menu item is another way to
press a key that already works, never a second implementation (§1: report up,
decide at the view).

Focus posture, deliberately different from the AI region (chunk F's lessons,
development-notes 2026-12-06): the keyboard while a menu is open sits on the
`MenuBar` itself, which is NEVER hidden — the sheets and the overlay hold no
focusable widget at all (rows are `Static` chrome, the way the IDE's `BarChip`s
are). So the defect that chunk F killed — hiding a subtree that holds the
focused widget, letting `Screen._reset_focus` pick an accident of the DOM —
is structurally unreachable here: `display = False` on the overlay can never
blur anything. The view's ONE shared restore (`EditorView._hand_back_keyboard`)
still runs BEFORE every close path, so the keyboard lands on the text input the
same way it does for the region, and a close that arrives with the focus already
elsewhere (a click into another window) never drags it back.

The label rule is the chunk E whole-or-absent discipline applied to the bar: the
four titles paint only while all four fit whole; below that measured width the
strip collapses to the single `Menu` chip (the door to the SAME sheets), and the
door-key hint chip appears only while it fits too. A title is never truncated —
and never hidden without a replacement door, so the menu is always reachable at
every window size the WM admits. The sheet's own width is derived from its
longest row (label + chord + padding), so no row can clip at any size the editor
window can have; within the sheet, entries scroll whole-row, they do not cut.

The widget owns no action, no buffer, no service, no timer: the menu table and
the derived chord strings arrive as data from the view (the view is the only
place that knows its own `BINDINGS`), and everything the user picks leaves as
one of three messages (`ChipPressed` is handled inside the bar for opening and
switching; `Activated` and `CloseRequested` bubble to the view, which closes,
hands the keyboard back, and runs the method the matching key already runs).
"""

from __future__ import annotations

from rich.cells import cell_len
from rich.markup import escape
from textual import events
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import Static

from nhsd.util.i18n import _

#: Rows the menu strip costs the window's body — the row the geometry re-derivation
#: accounts for (`apps/editor/view.py` adds it to the region-open floor; the WM's
#: global CHROME_ROWS is NOT touched — geometry.py's comment forbids it).
MENUBAR_ROWS = 1

#: Per-chip budget in the bar's own arithmetic: `padding: 0 1` makes the chip box
#: `label + 2`, and the row's `margin-right: 1` adds one after every title — the
#: last chip's margin falls into dead space, so counting it is the honest ceiling.
_CHIP_PAD = 2
_CHIP_GAP = 1


def chip_width(label: str) -> int:
    """The cells one chip paints: its label plus its own padding."""
    return cell_len(label) + _CHIP_PAD


#: Renames a binding IDENTIFIER's last segment to what the shipped hint line and
#: the classic wire actually call it (the same shape and role as the `KEY_DISPLAY` map that
#: moved to `shell/actions.py` when C4 retired the overlay — kept local here so this widget
#: never pulls the shell layer at import; a widget is presentation, the shell composes it, §1).
#: These are display renames of the derived key, never a second key table: the key
#: itself always comes from the real `Binding.key` (`tests/test_menubar.py` pins it, and
#: `tests/test_help.py` pins that the two maps never disagree where they overlap).
_KEY_DISPLAY = {
    "underscore": "/",        # ctrl+_ and ctrl+/ share byte 0x1F on the wire
    "right_square_bracket": "]",
    "circumflex_accent": "^",
    "question_mark": "?",
    "full_stop": ".",
    "comma": ",",
    "escape": "esc",
}


def chord_display(key: str) -> str:
    """One binding key -> its human spelling, derived from the binding itself.

    Multi-name bindings (`"ctrl+c,super+c"`) take the first — the classic-wire name,
    which is the one the desktop documents. A `shift` sibling is never chosen while a
    plain match exists: classic control bytes cannot carry Ctrl+Shift+letter (§0 P6),
    so the menu advertises only chords that survive plain SSH.
    """
    first = key.split(",")[0].strip()
    family, sep, last = first.rpartition("+")
    shown = _KEY_DISPLAY.get(last, last)
    return f"{family}{sep}{shown}" if sep else shown


def titles_width(labels: list[str]) -> int:
    """Cells the full title row needs: every chip plus a gap after each.

    The collapse decision reads exactly this number, so what the CSS reserves and
    what the code decides cannot drift apart (and a pin test re-adds the strings).
    """
    return sum(chip_width(label) + _CHIP_GAP for label in labels)


class MenuChip(Static):
    """One clickable word in the strip — the house chrome chip (the IDE `BarChip`
    shape restated here; `Static`, one row, `padding: 0 1`, never copyable)."""

    ALLOW_SELECT = False

    DEFAULT_CSS = """
    MenuChip {
        width: auto;
        height: 1;
        padding: 0 1;
        background: $panel;
        color: $text;
    }
    MenuChip:hover {
        background: $panel-lighten-1;
    }
    MenuChip.open {
        background: $primary;
        color: $text;
        text-style: bold;
    }
    """

    class Clicked(Message):
        """Pressed: the bar routes `index` (None = the collapsed `Menu` chip)."""

        def __init__(self, chip: "MenuChip", index: "int | None") -> None:
            super().__init__()
            self.chip = chip
            self.index = index

    def __init__(self, label: str, index: "int | None" = None, **kwargs) -> None:
        self.label_text = label
        self.index = index
        super().__init__(label, **kwargs)

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.post_message(self.Clicked(self, self.index))

    def press(self) -> "MenuChip":
        """The scripted press — `Button.press()`'s idiom, the same one the IDE's
        chips kept for their surface tests."""
        self.post_message(self.Clicked(self, self.index))
        return self


class MenuRow(Static):
    """One entry row inside a sheet: label, derived chord, and the `sel` paint."""

    ALLOW_SELECT = False

    DEFAULT_CSS = """
    MenuRow {
        width: 100%;
        height: 1;
        padding: 0 1;
        background: $surface;
        color: $text;
    }
    MenuRow:hover {
        background: $panel-lighten-1;
    }
    MenuRow.sel {
        /* The accent ground plus bold: §14's rule that colour is never the only
           cue — the selected row also changes weight, so it reads on an ANSI tier. */
        background: $primary;
        color: $text;
        text-style: bold;
    }
    """

    class Pressed(Message):
        """Mouse-down (or the key's activation mapped here): carries the item tuple
        it shows, so the view needs no index math."""

        def __init__(self, item: tuple) -> None:
            super().__init__()
            self.item = item

    def __init__(self, item: tuple | None, **kwargs) -> None:
        self.item = item
        super().__init__("", **kwargs)

    def show(self, item: tuple | None) -> None:
        """Paint the row from `(label, chord)` data — whole, or blank-and-hidden."""
        self.item = item
        if item is None:
            self.display = False
            return
        self.display = True
        _action, label, chord, _target = item
        self.update(f"{escape(label)}{' ' + escape(chord) if chord else ''}")

    def on_mouse_down(self, event: events.MouseDown) -> None:
        """ACTIVATE ON PRESS, not on click. The press's own click-to-focus (rows are
        non-focusable, so Textual walks up to the Window) blurs the bar and the blur
        close hides the sheet before a Click can ever be delivered to this row — the
        press itself is already queued HERE, so posting from it is the only mouse
        route that survives. Bubbling is left to run (NOT stopped): the
        `Window.on_mouse_down` activation it drives is the shipped keyboard hand-back
        for this click. No `on_click`: this press is the one activation route; a
        trailing Click would post `Pressed` a second time."""
        if self.item is None:
            return
        self.post_message(self.Pressed(self.item))


class MenuSheet(Vertical):
    """The bordered popup: one menu's rows, sized by its own longest entry.

    The width is computed from the WHOLE table (every menu), not the open one, so
    switching menus sideways never resizes the sheet — and the fixed number means
    the whole-or-absent property is structural: a row can only paint shorter than
    its box, never wider (no truncation path exists at any admitted size).
    """

    ALLOW_SELECT = False

    DEFAULT_CSS = """
    MenuSheet {
        height: auto;
        max-height: 100%;
        overflow-y: auto;
        border: round $primary;
        background: $surface;
    }
    """

    def __init__(self, menus: tuple[tuple[str, tuple[tuple, ...]], ...], **kwargs) -> None:
        super().__init__(**kwargs)
        self._menus = menus
        self._rows: list[MenuRow] = []
        widest = 0
        for _title, items in menus:
            for action, label, chord, target in items:
                widest = max(widest, cell_len(label) + 1 + cell_len(chord))
        self._body_width = widest + 2  # the rows' own `padding: 0 1`
        self.styles.width = self._body_width + 2  # plus the border's two columns
        self.row_count = max(len(items) for _title, items in menus)

    def compose(self):
        # Every row `any menu needs`, mounted once and reused — the popup is never
        # rebuilt (§8: toggling must not accumulate widgets or handlers).
        for _ in range(self.row_count):
            row = MenuRow(None)
            self._rows.append(row)
            yield row

    def on_click(self, event: events.Click) -> None:
        # A press inside the sheet — its border, its title rail, its padding — is sheet
        # business, not a dismissal (the IDE popup's contract, kept whole).
        event.stop()

    def show_menu(self, index: int, selected: int) -> None:
        title, items = self._menus[index]
        self.border_title = title
        for position, row in enumerate(self._rows):
            row.show(items[position] if position < len(items) else None)
            row.set_class(position == selected, "sel")

    @property
    def sheet_width(self) -> int:
        """The sheet's own column count: rows' widest entry + its padding + border.
        Derived at construction from the table, and pinned by a test to the CSS."""
        return self._body_width + 2


class MenuOverlay(Vertical):
    """The invisible sheet the popups hang from, and the dismissal click's landing.

    Covers the body from the row BELOW the strip down (`offset: 0 1` — 8.2.8 has no
    `top`/`left` for widget CSS; `offset` is the absolute child's position, measured on
    this tree): the bar itself is never
    under it, so the titles stay clickable while a menu is open (press a title:
    the sheet follows, press the open title again: it closes) and the user can
    always reach the door key, the other titles, and every escape path while the
    sheet is up — the overlay cannot trap anyone inside itself. A press anywhere
    else in the body lands HERE and means exactly one thing: put the menu away.
    Nothing below is hit-tested, so dismissal never moves a cursor, opens a
    region, or presses a control the sheet happens to cover.
    """

    ALLOW_SELECT = False

    DEFAULT_CSS = """
    MenuOverlay {
        position: absolute;
        offset: 0 1;
        width: 100%;
        height: 100%;
        display: none;
    }
    """

    class Dismissed(Message):
        """The sheet outside a popup was pressed; the menu asked to be put away."""

    def __init__(self, sheet: MenuSheet, **kwargs) -> None:
        super().__init__(**kwargs)
        self.sheet = sheet

    def compose(self):
        yield self.sheet

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.post_message(self.Dismissed())


class MenuBar(Horizontal):
    """The strip: title chips, the collapsed `Menu` chip, the door hint — and the
    keyboard owner while a menu is open.

    It is the ONLY focusable piece of the affordance, and it is never hidden, so
    focus cannot be parked inside a subtree that is about to disappear (the chunk
    F defect, closed structurally rather than by ordering luck). Opening moves
    the keyboard HERE; every close path hands it back through the view's one
    shared restore before the overlay goes dark.
    """

    DEFAULT_CSS = """
    MenuBar {
        width: 100%;
        height: 1;
        background: $panel;
    }
    MenuBar > MenuChip {
        margin-right: 1;
    }
    """

    #: Navigation is PLAIN-to-the-chain but marked priority like the region's keys (the
    #: chunk-F dialog posture): live only while the BAR holds the keyboard — which happens
    #: only with a menu open. Closed, this widget is not in the focus chain at all (`can_
    #: focus` is False and no child is focusable), so no document key is affected (pinned).
    BINDINGS = [
        Binding("up", "menu_move(-1)", _("Previous"), priority=True, show=False),
        Binding("down", "menu_move(1)", _("Next"), priority=True, show=False),
        Binding("left", "menu_menu(-1)", _("Previous menu"), priority=True, show=False),
        Binding("right", "menu_menu(1)", _("Next menu"), priority=True, show=False),
        Binding("enter", "menu_activate", _("Run"), priority=True, show=False),
        Binding("escape", "menu_close", _("Close"), priority=True, show=False),
    ]

    class Activated(Message):
        """The chosen `(action, label, chord, target)` entry — the view runs it."""

        def __init__(self, item: tuple) -> None:
            super().__init__()
            self.item = item

    class CloseRequested(Message):
        """Escape (or a focus loss) asks the view to close the open menu."""

        def __init__(self, reason: str) -> None:
            super().__init__()
            self.reason = reason

    def __init__(self, menus, overlay: MenuOverlay, door_hint: str = "") -> None:
        super().__init__()
        self._menus = menus
        self._overlay = overlay
        self._sheet = overlay.sheet
        # Titles are ALREADY-translated data from the view (the i18n guard allows
        # only literal `_(...)` lookups, and they live with the table), and the
        # collapse arithmetic must measure what the chips will actually paint.
        self._titles = [title for title, _items in menus]
        self._needed = titles_width(self._titles)
        self._hint_text = door_hint
        self._open: "int | None" = None
        self._selected = 0
        self._collapsed = False
        self._chips: list[MenuChip] = []
        self._menu_chip: "MenuChip | None" = None
        self._hint: "Static | None" = None
        self._hint_width = 0
        #: Inert while closed: a bar that tab could land on without a menu open
        #: would park the keyboard on a widget that answers nothing — the same
        #: parked-focus class chunk F killed in the dock. `toggle` arms it, `close`
        #: disarms; while open it is the keyboard owner the arrows/enter/esc ride.
        self.can_focus = False

    # -- structure ------------------------------------------------------------------------

    def compose(self):
        # `self._titles` are the view's already-translated literals (the `_()` calls are
        # literal at the table); re-wrapping a variable here would break the i18n guard.
        for index, title in enumerate(self._titles):
            chip = MenuChip(title, index, id=f"menubar-{index}")
            self._chips.append(chip)
            yield chip
        menu_chip = MenuChip(_("Menu"), None, id="menubar-collapsed")
        self._menu_chip = menu_chip
        menu_chip.display = False
        yield menu_chip
        if self._hint_text:
            hint = Static(f"[dim]{escape(self._hint_text)}[/dim]", id="menubar-hint")
            # The hint is chrome, not content: never selectable, like the chips.
            hint.ALLOW_SELECT = False
            self._hint = hint
            self._hint_width = chip_width(self._hint_text)
            yield hint

    def on_mount(self) -> None:
        self._relayout()

    def on_resize(self, event) -> None:
        self._relayout()

    def _relayout(self) -> None:
        """Whole-or-absent, decided from the CSS-reserved arithmetic, never from taste:
        four titles only while ALL of them fit, else the single `Menu` chip; the hint
        only while IT also still fits."""
        width = self.container_size.width
        if width <= 0:
            return  # not laid out yet (mount-time): nothing to decide until a real width
        full = width >= self._needed
        for chip in self._chips:
            chip.display = full
        if self._menu_chip is not None:
            self._menu_chip.display = not full
        self._collapsed = not full
        if self._hint is not None:
            room = (self._needed if full
                    else chip_width(_("Menu")) + _CHIP_GAP)  # the collapsed chip's box
            self._hint.display = width >= room + self._hint_width + _CHIP_GAP

    # -- the open state (presentation; actions belong to the view) --------------------------

    @property
    def open_index(self) -> "int | None":
        return self._open

    @property
    def is_open(self) -> bool:
        return self._open is not None

    def toggle(self, index: "int | None" = None) -> None:
        """The door: press a title (or the collapsed chip, or the key) — if THAT
        menu is already open it closes; otherwise the sheet shows `index` (the
        first menu for the collapsed door, and any press while open SWITCHES)."""
        if index is None:
            index = 0 if self._collapsed or self._open is None else self._open
        if self._open == index:
            self.post_message(self.CloseRequested("toggle"))
            return
        if self._open is None:
            # `Screen.set_focus` refuses a non-focusable widget (measured 8.2.8),
            # so the bar is armed for the keyboard exactly while a menu is up.
            self.can_focus = True
            self.focus()
        self._open = index
        self._selected = 0
        self._paint()
        self._overlay.display = True
        # Trim the overlay to end at the body's last row: an absolute child at
        # `height: 100%` + `offset: 0 1` reaches one row PAST the view (regions are
        # not parent-clipped — measured), and that row is the window's bottom-border
        # line — the resize grip's first cell. A menu must not eat the grip.
        # (`container_size` is the BAR's own one-row box — measured; the view's
        # content height is `parent.content_size.height`.)
        parent = self.parent
        body_rows = parent.content_size.height if parent is not None else 0
        self._overlay.styles.height = max(0, body_rows - MENUBAR_ROWS)
        self._anchor()

    def close(self) -> None:
        """Put everything away. Idempotent, and it touches NO focus — the view's
        close path has already run the shared keyboard hand-back (or deliberately
        skipped it when focus moved elsewhere on its own)."""
        was = self._open is not None
        self._open = None
        self._selected = 0
        self.can_focus = False  # closed: untabbable, inert, out of every chain
        if was:
            self._paint()
        self._overlay.display = False

    def _anchor(self) -> None:
        """Hang the sheet under its own title chip, clamped inside the body.

        Measured HERE, at open, from the chip's live region: the same numbers a mouse
        press and the key reach alike, and stale-by-construction is impossible after a
        window move (the view closes menus on resize anyway — one door, no drift).
        """
        if self._open is None:
            return
        x = self._chips[self._open].region.x - self.region.x
        limit = max(0, self.container_size.width - self._sheet.sheet_width)
        self._sheet.styles.offset = (max(0, min(int(x), limit)), 0)

    def _paint(self) -> None:
        for position, chip in enumerate(self._chips):
            chip.set_class(position == self._open, "open")
        if self._menu_chip is not None:
            self._menu_chip.set_class(self._open is not None and self._collapsed, "open")
        if self._open is not None:
            self._sheet.show_menu(self._open, self._selected)

    # -- input ------------------------------------------------------------------------------

    @property
    def chips(self) -> list[MenuChip]:
        """The title chips, left to right — the view measures their regions to anchor
        the sheets; only the view knows the window region they sit inside."""
        return list(self._chips)

    @property
    def sheet_width(self) -> int:
        return self._sheet.sheet_width

    def on_menu_chip_clicked(self, event: MenuChip.Clicked) -> None:
        self.toggle(event.index)

    def action_menu_move(self, delta: int) -> None:
        if self._open is None:
            return
        count = len(self._menus[self._open][1])
        self._selected = (self._selected + delta) % count  # wrap, never off the end
        self._paint()

    def action_menu_menu(self, delta: int) -> None:
        if self._open is None:
            return
        self._open = (self._open + delta) % len(self._menus)
        self._selected = min(self._selected, len(self._menus[self._open][1]) - 1)
        self._paint()
        self._anchor()

    def action_menu_activate(self) -> None:
        if self._open is None:
            return
        self.post_message(self.Activated(self._menus[self._open][1][self._selected]))

    def action_menu_close(self) -> None:
        if self._open is None:
            return  # closed: the bar does not invent a second escape
        self.post_message(self.CloseRequested("escape"))

    def on_blur(self) -> None:
        if self._open is not None:
            # The keyboard left on its own (a click into another window, a tab
            # press): the menu follows it down. The view will NOT re-take focus —
            # the hand-back rule is for closings the document asked for.
            self.post_message(self.CloseRequested("blur"))

    # -- untrusted surfaces never reach here; rows post for the view --------------------------

    @property
    def collapsed(self) -> bool:
        return self._collapsed


__all__ = ["MENUBAR_ROWS", "MenuBar", "MenuChip", "MenuOverlay", "MenuRow", "MenuSheet",
           "chord_display", "chip_width", "titles_width"]
