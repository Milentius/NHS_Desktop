"""The Help window (C4 of the keybind/palette rethink, 2026-12-09).

Owner ruling R1 retires the `?` **overlay** and replaces it with this app: help is reached from the
palette, and `?` — the chord that already existed — now opens a window instead of pushing a modal.
Six tabs, in the order the ruling names them:

* **Desktop** — the core shortcuts, including the palette doors. The lines are the table
  `shell/actions.py` now derives (R3: the derivation `widgets/keyhelp.py` owned moved onto the
  spine), with the families that have a tab of their own sliced out by the tag that same source
  carries. This tab cannot advertise a key the desktop does not bind, because it *is* the table the
  four guards read.
* **This window** — the keys of the window you came from (the top-most one in the WM's own z-order
  that is not this sheet), plus that app's `palette_actions()` rows — the same rows C3's context
  provider lists, from the same duck hook. The app-local `?` doors of Files, Search and Packages are
  KEPT by ruling R2, and they appear here as their own class-binding line.
* **Apps** — one row per registered app, read from `registry.APPS`: palette label, category, and the
  chord the desktop binds for it (`AppSpec.key`, §3's two places), with the palette named as the
  door for every app that has none (C2 ruling R1).
* **Terminal** — the live tables of the terminal surface: `NOT_FORWARDED`, the surface's own
  scrollback chords, and a probe of `encode_key` per family for what reaches the child. Read through
  `registry.terminal_key_surface`, the conduit C2 R7 opened so the keymap could ask the same
  question — the registry being §3's one module that may know an app.
* **Remap** — `keys.map` as its consumer sees it: the fixed safety set from `shell/keymap.py`'s
  derived `FIXED_KEYS`, the accepted overrides and the validator's own notes from
  `load_keymap()` (a pure function of the same mapping, so re-asking it cannot change anything
  `on_mount` already did), plus one line of the classic-wire rule the refusals are built on.
* **Mouse** — the click/drag family of the same `EXTRA_HELP` source, sliced rather than restated.

Two disciplines, both inherited from the surface this replaces:

* **One source per fact.** Every key line above is derived at render time from the table that
  decides the behaviour; where prose is unavoidable (the wire rules, the q-parity sentence) it is
  one short factual line, never a restated key list. `tests/test_help.py` is the drift guard: a
  binding that changes without the sheet following fails there, exactly as it did against the
  overlay's `KEY_HELP`.
* **Honest wording.** Ruling R4: the palette's `⌗ Quit nhsd` row is q-parity — instant when nothing
  is unsaved, the existing dirty-veto dialog when something is. The Desktop tab says that, because
  it is not a second shutdown path and must not read like one.

Presentation follows the Control Panel's shape (rail plus pane, both framework widgets the project
already uses, §0), the About view's content shape (pure builders plus a thin widget that diffs
before it writes, §8), and every window's geometry rule: the size is a *request*, the WM's clamp has
the last word on a small terminal (§7 — nothing here measures the screen).
"""

from __future__ import annotations

import textwrap
from typing import Iterable, Optional, Sequence

from rich.cells import cell_len
from textual import events
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from nhsd.shell import actions
from nhsd.util.i18n import _
from nhsd.util.text import strip_control

#: This app's registry id, kept here so the "This window" tab can refuse to describe itself.
APP_ID = "help"

#: Width of the tab rail — the Control Panel's `#settings-side` measure: the longest label
#: ("This window") plus its padding. The one number the stylesheet reads, so a rail that widens
#: widens from here.
RAIL_WIDTH = 17

#: The *ceiling* of the key column, not its width: `render_sheet` measures the rows it is about to
#: paint and takes the smallest column that shows them (`ctrl+shift+pagedown` is 19 cells; the mouse
#: tab's prose is wider than any chord, so it clips its own keys instead of pushing the pane).
KEY_COLUMN = 20

#: The six tabs, `(id, label)` in listing order. The ids are what `select_tab` and the tests speak;
#: the labels are the marked UI surface (§11 P21).
TABS: tuple[tuple[str, str], ...] = (
    ("desktop", _("Desktop")),
    ("window", _("This window")),
    ("apps", _("Apps")),
    ("terminal", _("Terminal")),
    ("remap", _("Remap")),
    ("mouse", _("Mouse")),
)

#: The default page — ruling R1: "default page = core desktop shortcuts INCLUDING the palette".
DEFAULT_TAB = "desktop"

#: Row shapes. `HEADING` is the tab's title, `NOTE` the dim prose under a block; both are the
#: markup the other nhsd surfaces already use, and only *headings and notes* carry tags — every key
#: and description is escaped data by the time it reaches a line.
HEADING = "[b]{}[/b]"
NOTE = "[dim]{}[/dim]"

#: The encoder families the terminal surface forwards, each resolved by asking the LIVE table for
#: its own members. The label is the only prose here; the member count and the verdict are the
#: tables'. The third field is the key spelling `encode_key` needs: the surface answers a control
#: punctuation name only as `ctrl+<name>` (its own branch order), so a probe without the modifier
#: would report a forwarded family as refused — the one way this tab could lie.
TERMINAL_FAMILIES: tuple[tuple[str, str, str], ...] = (
    ("_SIMPLE", _("enter, tab, backspace, escape, space"), ""),
    ("_ARROW_LIKE", _("arrows, home, end"), ""),
    ("_TILDE", _("insert, delete, pageup, pagedown"), ""),
    ("_SS3", _("f1 – f4"), ""),
    ("_FUNCTION_TILDE", _("f5 – f12"), ""),
    ("_KEYPAD", _("keypad digits, and the application-mode letters"), ""),
    ("_CTRL_PUNCT", _("ctrl + punctuation"), "ctrl+"),
)


def pad_to(value: str, width: int) -> str:
    """Clip to `width` DISPLAY cells (marking a cut) and pad to the column.

    `util.text.fit` counts characters; the Apps tab's rows begin with a palette glyph that is two
    cells wide on a modern terminal, so a character count shifts every following column by one (the
    same distinction `widgets/menubar.py` measures its chip widths with, and the reason this sheet
    pads with `rich.cells.cell_len`).
    """
    if width <= 0:
        return ""
    cells = cell_len(value)
    if cells <= width:
        return value + " " * (width - cells)
    out: list[str] = []
    taken = 0
    for char in value:
        size = cell_len(char)
        if taken + size > width - 1:
            break
        out.append(char)
        taken += size
    return "".join(out) + "…"


def plain(value: object) -> str:
    """Data → markup-inert text (§9): control bytes out, every bracket escaped.

    The sheet prints window titles, action ids, config paths and validator notes — none of them
    authored by this file. Rich 15's `escape()` leaves `[<` alone, and Textual then swallows the
    tag-shaped text (`apps/about`'s measured lesson, restated here because §2 forbids one app
    importing another), so the bracket is escaped whole.
    """
    return strip_control(str(value)).replace("[", r"\[")


def chord(key: str) -> str:
    """One binding key as a human reads it — and a keyless row stated as what it is.

    `actions.chord_display` is the moved map (C4 R3); the empty string means "nothing is bound",
    which is §14's maximise statement and must not read as a formatting bug.
    """
    return actions.chord_display(key) if key else _("(no key)")


def desktop_sources(app: object) -> tuple[type, ...]:
    """The classes that own the desktop's keys, read off the running app.

    Imported *here*, not at module scope, for the reason `widgets/keyhelp.py` recorded when its
    derivation was written: `shell/workspace.py` imports the registry, and the registry imports
    every app package — including this one — so the safe direction is surface → workspace, never the
    reverse. The app class arrives through the widget's own `.app`, so no `nhsd.app` import appears
    in this file at all, and `NhsdApp`/`WorkspaceScreen` are named by nothing but the objects.
    """
    from nhsd.shell.workspace import WorkspaceScreen

    return (type(app), WorkspaceScreen)


def _registry():
    """The app registry, imported at CALL time and never at module scope.

    The rule every other app view follows and this one has to as well: `apps/registry.py` imports
    every app package, `apps/help/__init__.py` imports this module, so a module-scope import back
    into the registry is a cycle that boots on import order (`import nhsd.apps.help` first and
    `registry.py` reads `help.SPEC` off a half-initialised module). The functions below run long
    after the registry is loaded, which is the only reason the lazy direction is safe (§2's arrow is
    unchanged: the registry is still the one module that may know every app).
    """
    from nhsd.apps import registry

    return registry


def _surface() -> object:
    """The terminal surface's key tables, through the registry — the module allowed to know an app.

    A function, not an import: `apps/help` is loaded *by* the registry, so importing it back at
    module scope is a cycle. `registry.terminal_key_surface` is C2 R7's re-export — the same object
    `shell/keymap.py` asks about wire safety, so this sheet and the validator read one table.
    """
    return getattr(_registry(), "terminal_key_surface", None)


# -- the six tabs, as pure readers ---------------------------------------------------------------


def desktop_rows(sources: Sequence[type]) -> list[tuple[str, str]]:
    """Every derived desktop binding, then the desktop's own extras (the terminal/mouse families
    belong to their tabs, so they are sliced out of this one by the tag their source carries)."""
    return actions.binding_lines(*sources) + actions.extra_lines("desktop")


def window_rows(record: Optional[object]) -> tuple[str, list[tuple[str, str]], list[str]]:
    """The focused window's own keys: `(title, rows, notes)`, or the sensible empty state.

    The rows are the content widget's declared `BINDINGS` — the identical derivation the desktop
    half uses, applied to the view class — so an app-local `?` door (R2's kept overlays) appears as
    its own line and cannot be hidden from this sheet. `palette_actions()`, when the app answers it,
    contributes the same rows the C3 palette lists, with the scope the hook declared.
    """
    if record is None:
        return "", [], [
            NOTE.format(_("no other window is open")),
            NOTE.format(_("ctrl+p lists apps and actions — open one and this tab follows it")),
        ]
    view = getattr(record, "content", None)
    title = plain(getattr(record, "title", "") or _("(window)"))
    if view is None:  # pragma: no cover - an unmounted record has no keys to read
        return title, [], [NOTE.format(_("this window is closed"))]
    rows = actions.binding_lines(type(view))
    notes: list[str] = []
    if any(key == "question_mark" for key, _what in rows):
        notes.append(
            NOTE.format(
                _("? lists this window's keys inside the window — the app's own door, kept on purpose")
            )
        )
    hook = getattr(view, "palette_actions", None)
    if callable(hook):
        try:
            items = list(hook())
        except Exception:  # noqa: BLE001 - a broken hook is the app's bug, not this sheet's (§6)
            items = []
        for item in items:
            try:
                action, label, scope = item
            except (TypeError, ValueError):
                continue  # the palette's own shape rule, applied to the same rows
            if not isinstance(label, str) or not label:
                continue
            rows.append((plain(action), f"{plain(label)} ({plain(scope)})"))
    return title, rows, notes


def app_rows(specs: Iterable[object]) -> list[tuple[str, str]]:
    """One line per registered app — `palette label` against `category · chord`, straight from §3.

    The chord column is the app's half of §3's two places; `registry.palette_label` is the same
    function the palette matches and paints with, so the glyph in this sheet is the glyph in the
    palette, not a copy of it. An empty `AppSpec.key` is what C2 ruling R1 left nearly every app
    with, and the honest rendering of that is the door's name, not a blank.
    """
    rows: list[tuple[str, str]] = []
    registry = _registry()
    for app_spec in specs:
        # `chord()` renders the binding identifier the way the sheet renders every key, so the
        # help app's own row says `?` and not `question_mark`; an empty `AppSpec.key` (C2 R1 left
        # every app but two like that) is named by its door instead of shown blank.
        door = chord(app_spec.key) if app_spec.key else _("palette · start menu")
        rows.append((registry.palette_label(app_spec), f"{plain(app_spec.category)} · {door}"))
    return rows


def forwarded_note(surface: object, members: Iterable[str], prefix: str = "") -> str:
    """Does the live encoder still answer for this family? Probed, not assumed.

    One `encode_key` call is the whole proof, with the family's own key spelling (`TERMINAL_FAMILIES`
    names it): modifiers and application modes change the bytes, not the fact that the name is
    forwarded, so the first member is enough. A family that stopped encoding says so here instead of
    promising a door the surface no longer opens.
    """
    encode = getattr(surface, "encode_key", None)
    if not callable(encode):  # pragma: no cover - the surface always answers
        return _("encoder absent")
    for name in members:
        return (
            _("forwarded to the child")
            if encode(prefix + name) is not None
            else _("not forwarded — the encoder refuses it")
        )
    return _("no members")  # pragma: no cover - the caller skips empty tables


def terminal_rows(surface: object, table: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """The terminal tab: what the desktop keeps, what the surface answers, what the child gets.

    Every name comes from `apps/terminal/surface.py`'s own tables through the registry conduit, and
    each desktop-owned key is *described* by the help table it appears in — so a chord renamed in
    `shell/actions.py` renames here with it.
    """
    if surface is None:  # pragma: no cover - the registry always carries the surface
        return []
    described = dict(table)
    rows: list[tuple[str, str]] = [
        (
            key,
            _("never forwarded — the desktop keeps it: {what}").format(
                what=plain(described.get(key, _("a desktop chord")))
            ),
        )
        for key in sorted(getattr(surface, "NOT_FORWARDED", frozenset()))
    ]
    rows.extend(actions.extra_lines("terminal"))
    for attribute, label, prefix in TERMINAL_FAMILIES:
        members = list(getattr(surface, attribute, {}) or ())
        if members:
            rows.append(
                (
                    _("{count} keys").format(count=len(members)),
                    f"{label} · {forwarded_note(surface, members, prefix)}",
                )
            )
    return rows


def remap_rows(mapping: Iterable[tuple[str, str]]) -> tuple[str, list[tuple[str, str]], list[str]]:
    """The remap tab as its consumer sees it: `(fixed keys, accepted overrides, validator notes)`.

    `shell/keymap.py` decides what a `keys.map` entry means — `FIXED_KEYS` is derived there from the
    id-less `GLOBAL` rows plus the four doors R7 names, and `load_keymap` returns the accepted
    sub-map with one named note per refusal. Asking both again is read-only, which is what lets this
    sheet show the truth without a second store of it (§7).
    """
    from nhsd.shell import keymap

    fixed = ", ".join(sorted(keymap.FIXED_KEYS))
    accepted, notes = keymap.load_keymap(dict(mapping))
    rows = [(plain(action_id), plain(key)) for action_id, key in sorted(accepted.items())]
    return fixed, rows, [plain(note) for note in notes]


def mouse_rows() -> list[tuple[str, str]]:
    """The mouse tab: the click/drag family of the one extras table — no second list."""
    return actions.extra_lines("mouse")


def sheet_lines(
    tab: str,
    *,
    sources: Sequence[type] = (),
    record: Optional[object] = None,
    specs: Iterable[object] = (),
    surface: object = None,
    mapping: Iterable[tuple[str, str]] = (),
) -> tuple[str, list[tuple[str, str]], list[str]]:
    """The whole content of one tab as `(heading, rows, notes)` — pure, so it reads flat in tests.

    Nothing here touches the screen, the app or the filesystem: the caller hands over the live
    objects, the way `apps/about`'s `build_report` takes its snapshot and window list. A tab with
    nothing to say says so in its own notes, never with an empty box (§6).
    """
    labels = dict(TABS)
    if tab == "window":
        title, rows, notes = window_rows(record)
        heading = f"{labels['window']} · {title}" if rows else labels["window"]
        return heading, rows, notes
    if tab == "apps":
        return (
            labels["apps"],
            app_rows(specs),
            [NOTE.format(_("every row is a ctrl+p door; the chord column is the desktop key, if any"))],
        )
    if tab == "terminal":
        rows = terminal_rows(surface, actions.table(*sources))
        return labels["terminal"], rows, [
            # Citation for the builder, kept out of the user's sentence (POLISH-1 item 2): the
            # never-forwarded rule is `architecture/11-terminal-widget-integration.md` / §11 P11.
            NOTE.format(_("the child receives text, keys and the classic encodings, never a chord "
                          "the desktop claimed")),
            NOTE.format(_("the scrollback the surface holds is bounded by its own model, not by this "
                          "sheet")),
        ]
    if tab == "remap":
        fixed, rows, notes = remap_rows(mapping)
        # Every citation below is a builder's trace, not a user's sentence (POLISH-1 item 2, owner
        # ruling 2026-12-31): the fixed set is `shell/keymap.py::FIXED_KEYS` (C2 R7, §14/§7), the
        # file-only posture is §0 C1's `keys.map` v1 (KEYS-1 will change the third sentence), and
        # the refused families are the §0 P6/P7 wire measurements. The FACTS stand as they were.
        header = [
            NOTE.format(
                _("nothing is remapped yet — every key is the one the desktop ships with")
                if not rows
                else _("{count} remap(s) in use; each row below is an action and the key you "
                       "gave it").format(count=len(rows))
            ),
            NOTE.format(_("these keys cannot be remapped — they stay exactly as the desktop "
                          "ships them: {fixed}").format(fixed=plain(fixed))),
            NOTE.format(_("there is no screen for this yet: you edit keys.map in the config file, "
                          "one action and one key per entry. A refused entry keeps its default key, "
                          "and the reason is listed under the table")),
            NOTE.format(_("a key has to be something your terminal can actually send, so alt "
                          "chords, super, ctrl+shift with a letter, and ctrl+h/i/j/m are refused")),
        ]
        return labels["remap"], rows, [*header, *(NOTE.format(plain(note)) for note in notes)]
    if tab == "mouse":
        # §7 keeps the mouse optional; the chips carry what C2 R2/R3 freed (builder trace only).
        return labels["mouse"], mouse_rows(), [
            NOTE.format(_("the mouse is optional here: every door above has a keyboard equivalent, "
                          "and where a key was freed the taskbar chip is the door")),
        ]
    return labels[DEFAULT_TAB], desktop_rows(sources), [
        NOTE.format(_("ctrl+p is the desktop's action surface: apps, desktop actions, and the "
                      "focused window's own rows")),
        NOTE.format(_("q and the palette's Quit row are one door: instant when nothing is unsaved, "
                      "the existing dialog asks first when a buffer has changes")),
        NOTE.format(_("1-6 pick a tab · up/down browse the rail · esc parks the keyboard on it · "
                      "ctrl+w closes this window")),
    ]


def render_sheet(
    tab: str,
    width: int,
    *,
    sources: Sequence[type] = (),
    record: Optional[object] = None,
    specs: Iterable[object] = (),
    surface: object = None,
    mapping: Iterable[tuple[str, str]] = (),
) -> str:
    """One tab as the lines a `Static` paints: a key column, then the description, wrapped.

    The column is measured from the rows actually being rendered and capped at `KEY_COLUMN`, never
    fixed per tab: 19 cells for the desktop's `ctrl+shift+pagedown`, 10 for the terminal tab's chord
    names, 19 for the mouse affordances — so no tab pays for the widest thing another tab says, and
    the Apps tab's `⚙ Control Panel` label sets its own. Under the WM's clamp the column shrinks to
    what is left of the pane and the description `textwrap`s to continuation lines instead of being
    cut: a help sheet that loses a word is worse than one that is tall (§7's floor, §6's honesty).
    """
    heading, rows, notes = sheet_lines(
        tab, sources=sources, record=record, specs=specs, surface=surface, mapping=mapping
    )
    keys = [chord(key) for key, _what in rows]
    wanted = max((cell_len(name) for name in keys), default=KEY_COLUMN)
    indent = 2
    gap = 2
    key_width = max(6, min(wanted, KEY_COLUMN, max(6, width - indent - gap - 12)))
    room = max(12, width - indent - key_width - gap)
    lines = [HEADING.format(heading), ""]
    for (key, what), name in zip(rows, keys):
        wrapped = textwrap.wrap(what, width=room) or [""]
        hanging = " " * (indent + key_width + gap)
        lines.append(f"{' ' * indent}{pad_to(plain(name), key_width)}  {wrapped[0]}")
        lines.extend(f"{hanging}{part}" for part in wrapped[1:])
    lines.append("")
    lines.extend(notes)
    return "\n".join(lines)


class HelpView(Horizontal):
    """The Help window: a tab rail, a pane, and nothing else.

    It owns no data. Every line is re-derived from the spine when a tab opens or the window set
    moves, and the only subscription is the window manager's existing `windows_changed` signal —
    the one the taskbar and the About panel already use (§8: consumers react, nothing polls).
    """

    window_title = _("Help")

    #: App-local keys, none of them §14's. `ctrl+w` is the priority close every window binds (C2
    #: R4's family — a focused `Input` would otherwise eat it); the bare digits are the rail's speed
    #: keys, the Control Panel's convention; `escape` parks the keyboard on the rail. `tab` stays the
    #: WM's window-cycle chord on purpose, and `?` deliberately does NOT appear here: the desktop
    #: answers it, this app is a singleton, and pressing it inside the sheet keeps the sheet — the
    #: same answer the overlay gave, with one fewer screen on the stack.
    BINDINGS = [
        Binding("ctrl+w", "close_window_request", _("Close"), priority=True),
        Binding("escape", "focus_rail", _("Tab rail")),
        *(
            Binding(str(number), f"select_tab({number})", _("Tab {number}").format(number=number))
            for number in range(1, len(TABS) + 1)
        ),
    ]

    DEFAULT_CSS = f"""
    HelpView {{
        width: 1fr;
        height: 1fr;
    }}
    HelpView > #help-side {{
        width: {RAIL_WIDTH};
        height: 1fr;
        background: $panel;
    }}
    HelpView > #help-side > #help-rail {{
        width: 1fr;
        height: 1fr;
        padding: 0 1;
        border: none;
        background: $panel;
    }}
    HelpView > #help-pane {{
        width: 1fr;
        height: 1fr;
    }}
    HelpView > #help-pane > #help-body {{
        width: 1fr;
        height: auto;
        max-height: 100%;
        padding: 0 1;
        overflow-y: auto;
    }}
    """

    def __init__(self, desktop: object) -> None:
        super().__init__()
        self._desktop = desktop
        self._manager = getattr(desktop, "wm", None)
        self._tab = DEFAULT_TAB
        self._last_text = ""

    # -- structure --------------------------------------------------------------------

    def compose(self):
        yield Vertical(
            OptionList(*(Option(label, id=tab_id) for tab_id, label in TABS), id="help-rail"),
            id="help-side",
        )
        yield Vertical(Static("", id="help-body"), id="help-pane")

    def on_mount(self) -> None:
        rail = self.query_one_optional("#help-rail", OptionList)
        if rail is not None:
            rail.focus()
        if self._manager is not None:
            self._manager.windows_changed.subscribe(self, self._windows_changed)
        self.render_tab(self._tab)

    def on_unmount(self) -> None:
        if self._manager is not None:
            self._manager.windows_changed.unsubscribe(self)

    def _windows_changed(self, _value: object) -> None:
        # `window` is the only tab whose facts move with the window set; re-deriving it on the
        # existing signal keeps the sheet true without a timer, and the diff keeps it free.
        if self._tab == "window":
            self.render_tab("window")

    def on_resize(self, event: events.Resize) -> None:
        # The key column is arithmetic on the pane's width, so a resize repaints text and nothing
        # else — the Control Panel's rule, one storey down (§7: no rebuild, no timer).
        self.render_tab(self._tab)

    # -- the pane ---------------------------------------------------------------------

    def render_tab(self, tab: str) -> None:
        """Re-derive one tab and write it, diff-before-write (§8: unchanged text emits no bytes)."""
        body = self.query_one_optional("#help-body", Static)
        if body is None:  # pragma: no cover - compose has not run yet
            return
        width = body.content_region.width or body.container_size.width or 44
        text = render_sheet(
            tab,
            width,
            sources=desktop_sources(self.app),
            record=self._record(),
            specs=_registry().APPS,
            surface=_surface(),
            mapping=dict(getattr(self._desktop.config.keys, "map", {}) or {}),
        )
        if text == self._last_text:
            return
        self._last_text = text
        body.update(text)

    def _record(self) -> Optional[object]:
        """The window this sheet describes: the top-most one that is not this sheet.

        `WindowManager.z_order` is bottom-first and focusing raises, so the record immediately under
        this one is exactly the window the user pressed `?` in — no second focus tracker, and the
        bare desktop has none, which is what the tab's empty state is for. Windows parked on
        another workspace are skipped: this tab follows what the user can see.
        """
        if self._manager is None:
            return None
        active = self._manager.active
        workspace = getattr(active, "workspace", 0)
        for record in reversed(self._manager.z_order):
            if record.app_id == APP_ID or record.workspace != workspace:
                continue
            return record
        return None

    # -- the doors --------------------------------------------------------------------

    def action_select_tab(self, number: int) -> None:
        """`1`-`6` pick a tab; out of range is a no-op, not a crash (§6)."""
        if 1 <= number <= len(TABS):
            self._show(number - 1)

    def action_focus_rail(self) -> None:
        rail = self.query_one_optional("#help-rail", OptionList)
        if rail is not None:
            rail.focus()

    def _window(self):
        from nhsd.wm.window import Window  # local: the apps layer must not import the WM at scale

        return next((node for node in self.ancestors if isinstance(node, Window)), None)

    def action_close_window_request(self) -> None:
        """`ctrl+w` reaches this action (priority) and closes through the WM's one path (§1)."""
        window = self._window()
        if window is not None:
            self.post_message(window.CloseRequested(window))

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        # The rail *is* the navigation, the Control Panel's rule: arrows browse the tabs and the
        # pane follows the cursor, so nothing needs an extra keystroke to look around.
        self._tab_at(event.option_index)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self._tab_at(event.option_index)

    def _tab_at(self, index: Optional[int]) -> None:
        if index is not None and 0 <= index < len(TABS):
            self._show(index)

    def _show(self, index: int) -> None:
        self._tab = TABS[index][0]
        rail = self.query_one_optional("#help-rail", OptionList)
        if rail is not None and rail.highlighted != index:
            rail.highlighted = index
        self.render_tab(self._tab)

    def select_tab(self, tab_id: str) -> None:
        """The named door for tests and callers: open a tab by its stable id (the panel's rule)."""
        for index, (candidate, _label) in enumerate(TABS):
            if candidate == tab_id:
                self._show(index)
                return


__all__ = [
    "APP_ID",
    "DEFAULT_TAB",
    "KEY_COLUMN",
    "RAIL_WIDTH",
    "TABS",
    "TERMINAL_FAMILIES",
    "HelpView",
    "app_rows",
    "chord",
    "desktop_rows",
    "desktop_sources",
    "forwarded_note",
    "mouse_rows",
    "pad_to",
    "plain",
    "remap_rows",
    "render_sheet",
    "sheet_lines",
    "terminal_rows",
    "window_rows",
]
