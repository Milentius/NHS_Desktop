"""The categorised start menu (post-P23 enhancement: what the taskbar's `◆ start` chip opens).

§11 P23 pinned the *absence* of a start-style launcher and named the condition: "a Start-style
button requires a documented decision, never drift". That decision is the post-P23 record in
`architecture/development-notes.md`, and this module is its implementation — the mouse door onto
the same registry the palette already serves:

* **One source, no inventory.** The rows are `AppSpec` data (`apps/registry.py`, §3's single
  source), grouped by each spec's own `category` field and read when the menu opens. Nothing here
  names an application, keeps a second list, or touches P16's *discovered* `.desktop` entries:
  the Start menu launches registered NHSD apps — arbitrary system executables stay where §11 P16
  put them, in the palette, visibly marked `system app`.
* **Predictable buckets.** `CATEGORY_LABELS` maps the registry's category *keys* to display names
  and defines the menu's order; an empty, unknown or future category lands in the fallback bucket,
  so every registered app is discoverable whatever its SPEC line says. Duplicate ids — impossible
  through `APPS` (guarded in `test_registry.py`), cheap to refuse here — appear once.
* **§4's overlay rule.** A `ModalScreen` like the tray view, keyhelp and dialogs: above the whole
  desktop, its own focus chain (the `OptionList`'s up/down/enter), no second focus system. The
  box is anchored bottom-left above the Start chip rather than centred like a dialog.
* **§9's boundary.** The screen returns a registry *id* (or `None` on a dismiss); the workspace
  launches it through `DesktopContext.open_app` — the same door `ctrl+p`, the direct keys and the
  session restore already use. No argv, no command string, no execution here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable, NamedTuple, Optional

from rich.markup import escape
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from nhsd.util.i18n import _

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.apps import AppSpec

#: The registry's category *keys*, in menu order, with the label the menu shows for each. This
#: is presentation over `AppSpec.category` — the metadata P3 shipped and the palette shows as
#: help text — not a second application inventory: adding or recategorising an app still touches
#: only its own SPEC line and `apps/registry.py` (§3's two-place rule, unmodified by this phase).
CATEGORY_LABELS: tuple[tuple[str, str], ...] = (
    ("tools", _("Utilities")),
    ("system", _("System")),
)

#: Where an app whose category is blank, unknown or from a future version lands. The requirement
#: is discoverability, not taxonomy: the fallback never hides an entry for having surprised us.
FALLBACK_LABEL = _("Other")

#: The menu's own keys, worded where the user is standing — the `TRAY_HINTS` convention.
MENU_HINTS = _("up/down pick · enter open · esc close")


class MenuEntry(NamedTuple):
    """One selectable row: the stable registry id and the text on screen."""

    app_id: str
    label: str


class MenuGroup(NamedTuple):
    """One category heading and its entries, in registry order."""

    label: str
    entries: tuple[MenuEntry, ...]


def group_apps(specs: "Iterable[AppSpec]") -> tuple[MenuGroup, ...]:
    """Turn the registry's specs into the menu's categories — pure data, so a headless test can
    read the categorisation itself without a screen.

    Entries within a bucket keep registry order (the order §3's `APPS` tuple is already
    introduced in); buckets follow `CATEGORY_LABELS`, fallback last; empty buckets are not
    announced; row labels reuse the palette's expanded-glyph + title shape (§3's one naming),
    with the title escaped like every other strip paints app-supplied text (§9).
    """
    buckets: dict[str, list[MenuEntry]] = {key: [] for key, _label in CATEGORY_LABELS}
    fallback: list[MenuEntry] = []
    seen: set[str] = set()
    for app_spec in specs:
        if app_spec.id in seen:
            continue  # the menu is a view, not a ledger: one row per app, whatever it is handed
        seen.add(app_spec.id)
        entry = MenuEntry(app_spec.id, f"{app_spec.glyphs[1]} {escape(app_spec.title)}")
        bucket = buckets.get((app_spec.category or "").strip().lower())
        (fallback if bucket is None else bucket).append(entry)
    groups = tuple(
        MenuGroup(label, tuple(buckets[key]))
        for key, label in CATEGORY_LABELS
        if buckets[key]
    )
    if fallback:
        groups += (MenuGroup(FALLBACK_LABEL, tuple(fallback)),)
    return groups


class StartMenuScreen(ModalScreen[Optional[str]]):
    """The categorised app menu. Dismiss value: the chosen app's registry id, or `None`.

    Keys are the `OptionList`'s own (§0: use the framework's focus system, do not build a second
    one): `up`/`down`/`home`/`end`/page keys move between *selectable* rows — disabled category
    headers are skipped, never land on, never selectable — `enter` (or a click on a row) dismisses
    with that row's id, and `esc` dismisses with `None`. A click on the dimmed background closes
    the menu the way a click outside a real Start menu does.

    Two dismissal facts are the modal family's own rules, not inventions (§0 measurements):
    `Screen.dismiss` pops the **top** screen (it does not remove itself if something is above
    it), so this screen never dismisses on `ScreenSuspend` — the palette, a `TooSmallScreen` and
    the tray view all sit above it, and the established behaviour there is the
    `NotificationHistoryScreen` precedent: the menu waits underneath and reclaims the top when
    that screen closes. And every answer route runs through the one-shot `_answer`, because
    `dismiss` has no internal guard: a second answer (a double `esc` mid-pop, a row click that
    also bubbles to `on_click`) would pop whatever screen was next and call the callback twice.
    """

    DEFAULT_CSS = """
    StartMenuScreen {
        align: left bottom;
    }
    StartMenuScreen > #start-box {
        /* `margin-bottom: 1` seats the box directly above the taskbar row its Start chip leads
           (measured at 80×24: box x=1, its last border row one above the screen's final line),
           so the menu grows out of the corner the button sits in, not across the desktop. The
           `max-height` caps the box inside the screen if the registry ever outgrows it — the
           `OptionList` between title and hint is a ScrollView and starts scrolling (§8's
           bounded-everything habit). */
        width: 28;
        height: auto;
        max-height: 90%;
        margin: 0 0 1 1;
        padding: 0 1;
        border: round $primary;
        background: $surface;
    }
    StartMenuScreen > #start-box > Static {
        width: 1fr;
        height: auto;
    }
    StartMenuScreen > #start-box > OptionList {
        width: 1fr;
        background: $surface;
    }
    """

    # Not `priority`, the convention of the family this joins (`KeyHelpScreen`,
    # `NotificationHistoryScreen`): the app's own `q` still quits with the menu open, exactly as
    # it does over the help overlay, and `esc` is bound by nothing inside an `OptionList`.
    BINDINGS = [
        Binding("escape", "dismiss_menu", _("Close")),
    ]

    def __init__(self, groups: tuple[MenuGroup, ...]) -> None:
        super().__init__()
        self._groups = groups
        # The menu can be answered by `enter`/row click, `esc`, or a background click — and the
        # *pop itself* dispatches `ScreenSuspend` at the screen being removed (measured on
        # 8.2.8), so a handler-free second `dismiss` would pop whatever screen had become top
        # and re-call the callback. One-shot flag: the first answer wins, every later route is
        # inert.
        self._answered = False

    def _answer(self, app_id: Optional[str]) -> None:
        """Dismiss at most once, whichever door got there first."""
        if self._answered:
            return
        self._answered = True
        self.dismiss(app_id)

    def compose(self):
        # Constructor children so `#start-box > Static` matches — the shape the dialog family
        # proved on 8.2.8 (§2 P2 note). Headers are disabled options: they are seen by the list,
        # skipped by its cursor, and cannot be answered.
        options: list[Option] = []
        for group in self._groups:
            options.append(Option(f"[b]{escape(group.label)}[/b]", disabled=True))
            for entry in group.entries:
                options.append(Option(entry.label, id=entry.app_id))
        yield Vertical(
            Static(f"[b]{escape(_('Start'))}[/b]"),
            OptionList(*options, compact=True, id="start-list"),
            Static(f"[dim]{MENU_HINTS}[/dim]"),
            id="start-box",
        )

    def on_mount(self) -> None:
        # Focus the list, not the screen: its own cursor is the selection (`OptionList` anchors
        # the highlight on the first enabled option at construction, measured on 8.2.8), so the
        # menu opens keyboard-ready without a second focus mechanism (§0).
        self.query_one(OptionList).focus()

    # -- answering ------------------------------------------------------------------

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        """`enter` or a row click: hand the registry id back and get out of the way (§3: the
        menu names no application and launches nothing itself)."""
        self._answer(event.option_id)

    def action_dismiss_menu(self) -> None:
        self._answer(None)

    def on_click(self, event) -> None:
        """A click outside the menu box dismisses it — the Start-menu convention the §4 overlay
        does not give for free. Clicks on a row are answered by `OptionList._on_click` itself:
        the pilot's synthetic mouse events travel the live mouse path — `Screen._forward_event`
        hit-tests them and stamps `event.style` from the compositor, option meta included — so
        the headless suite can and does assert this door
        (`test_a_row_click_launches_the_same_as_enter`). The region guard's only job is keeping
        the bubbling copy of a row click inert, and it can only do that in absolute
        coordinates; see the note below."""
        # `screen_x/screen_y`, not `x/y`: a row click bubbles up to this handler with
        # coordinates still relative to the OptionList (`Message._bubble_to` posts the same
        # event object without re-offsetting), so target-local x/y misread as *outside* the
        # screen-space box region — `_answer(None)` then won the one-shot race before the
        # pending `OptionSelected` and the menu closed without launching (post-P23 fix).
        region = self.query_one("#start-box").region
        if not region.contains(event.screen_x, event.screen_y):
            self._answer(None)


__all__ = [
    "CATEGORY_LABELS",
    "FALLBACK_LABEL",
    "MENU_HINTS",
    "MenuEntry",
    "MenuGroup",
    "StartMenuScreen",
    "group_apps",
]
