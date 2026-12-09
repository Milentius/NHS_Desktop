"""The notification history tray view (§11 P13; §5's "bounded history the shell can show in a tray panel").

The unbuilt half of P2's queue: a `ModalScreen` — §4 reserves those for true overlays above the
whole desktop, and notification history is exactly that, readable whatever window was focused —
showing the `NotifyService`'s bounded history, newest first, severity as text (not colour, §6),
and one read/unread marker per row in the `WindowButton` glyph convention.

It reads the *service*, not a copy of it: the same `notifications_changed` signal that drives the
taskbar tray drives this view, so a notification pushed while the history is open lands in the
list and the header count in one delivery, and one pushed while it is closed lands in the tray
(§8: one event route, no second poller, no timer of its own).

Keys (§7: every function has a keyboard door; the mouse is a courtesy):
`up`/`down` move the row, `enter` marks that row read, `a` marks every held row read, `c` clears
the history (and its unread flags — what happens next is defined and tested in
`services/notify.py:clear`), `esc` closes. The dismiss value is `None`; the view never returns a
result because "looked" is not an answer.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Optional

from rich.markup import escape
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import ListItem, ListView, Static

from nhsd.util.i18n import _

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.services.notify import Notification, NotifyService

#: Row-state markers: filled = unread, ring = read. Same "marker character carries state so it
#: reads without colour" rule as `shell/taskbar.py:WindowButton`. A third glyph for "selected"
#: would compete with `ListView`'s own highlight; it does not need one.
UNREAD_MARKER = "●"
READ_MARKER = "○"

#: The hint line. It is also the documentation of the read/clear semantics in the place the user
#: is standing when the semantics apply (§7: self-describing over SSH).
TRAY_HINTS = _("up/down row · enter read · a all read · c clear · esc close")

#: Severity is shown as its full word, coloured for the terminals that have colour and *worded*
#: for the ones that do not (§6). `str` values double as the style names on purpose: a severity
#: that ever gains a fourth level paints dim-default rather than raising in a view.
_SEVERITY_STYLES = {"error": "bold red", "warning": "yellow", "info": "dim"}

#: §11 P21: what the severity word *looks like* on screen. The enum value stays the wire/API
#: word (it is the style key above and the stored value in the service); only the rendered name
#: is a marked UI string — "notification titles and severity names" is a defined surface. The
#: marks resolve per render, so a catalogue installed before the process started answers here.
def severity_word(value: str) -> str:
    return {"error": _("error"), "warning": _("warning"), "info": _("info")}.get(value, value)


def notification_row(notification: "Notification", unread: bool) -> str:
    """One history entry as display markup. Data in, escaped text out (§9)."""
    stamp = time.strftime("%H:%M:%S", time.localtime(notification.at))
    severity = notification.severity.value
    style = _SEVERITY_STYLES.get(severity, "dim")
    shown = severity_word(severity)
    marker = UNREAD_MARKER if unread else READ_MARKER
    source = f" [dim]({escape(notification.source)})[/dim]" if notification.source else ""
    body = f" [dim]{escape(notification.body)}[/dim]" if notification.body else ""
    return (
        f"{marker} [dim]{stamp}[/dim] [{style}]{shown:<7}[/] "
        f"[b]{escape(notification.title)}[/b]{body}{source}"
    )


class NotificationHistoryScreen(ModalScreen[None]):
    """The bounded history, the read/unread state, and their keys — one modal, one signal (§8)."""

    DEFAULT_CSS = """
    NotificationHistoryScreen {
        align: center middle;
    }
    NotificationHistoryScreen > #tray-box {
        width: 90%;
        min-width: 50;
        max-width: 100%;
        height: 75%;
        min-height: 9;
        padding: 0 1;
        border: round $primary;
        background: $surface;
    }
    NotificationHistoryScreen > #tray-box > Static {
        width: 1fr;
        height: auto;
    }
    NotificationHistoryScreen > #tray-box > ListView {
        width: 1fr;
        height: 1fr;
    }
    #tray-empty {
        visibility: hidden;
    }
    """

    # Not `priority` — the convention of the family this joins (`StartMenuScreen`, the dialog
    # trio): the app's own priority `q` still quits with the tray open, exactly as it does over
    # every other surface, and no key on this screen collides with anything a `ListView` row or
    # the desktop binds. `a`
    # and `c` are safe because 8.2.8's `ListView`/`ListItem` bind no letters (measured against
    # its BINDINGS: enter/up/down only).
    BINDINGS = [
        Binding("escape", "dismiss_tray", _("Close")),
        Binding("a", "mark_all_read", _("Read all")),
        Binding("c", "clear_history", _("Clear")),
    ]

    def __init__(self, service: "NotifyService") -> None:
        super().__init__()
        self._service = service
        self._notes: tuple["Notification", ...] = ()  # newest first, the screen's own order

    def compose(self):
        # Constructor children so `#tray-box > Static` matches — the same shape the dialog
        # family proved on 8.2.8 (§2 P2 note). The count header and the hint row are height
        # `auto`; the `ListView` between them is the 1fr that scrolls the bounded history.
        yield Vertical(
            Static("", id="tray-header"),
            ListView(id="tray-list"),
            Static(_("History is empty — nothing has been posted, or you cleared it. (0 unread)"),
                   id="tray-empty"),
            Static(f"[dim]{TRAY_HINTS}[/dim]", id="tray-help"),
            id="tray-box",
        )

    def on_mount(self) -> None:
        # The one existing signal is the whole update route (§8): a push, a mark-read or a clear
        # all land here, and the tray in the taskbar hears the same publish. Unsubscribed in
        # `on_unmount` — no subscription may outlive the view (§11 P2's teardown rule).
        self._service.notifications_changed.subscribe(self, self._changed)
        self._rebuild()

    def on_unmount(self) -> None:
        self._service.notifications_changed.unsubscribe(self)

    def _changed(self, _note: "Optional[Notification]") -> None:
        """Any state change repaints the whole bounded view; there is no per-row bookkeeping."""
        self._rebuild()

    # -- rendering --------------------------------------------------------------------

    def _rebuild(self) -> None:
        history = self._service.history
        self._notes = tuple(reversed(history))  # newest first: the tray reads like a log tail
        unread = self._service.unread_count
        header = self.query_one("#tray-header", Static)
        header.update(
            f"[b]{_('Notifications')}[/b]  [dim]"
            + _("{} in history (limit {}) · {} unread").format(
                len(self._notes), self._service.limit, unread
            )
            + "[/dim]"
        )
        listing = self.query_one(ListView)
        placeholder = self.query_one("#tray-empty", Static)
        if not self._notes:
            listing.display = False
            placeholder.display = True
            listing.clear()  # no rows to keep; the empty state is the answer
            return
        listing.display = True
        placeholder.display = False
        wanted = listing.index  # keep the cursor on the same *row position* across a live push
        listing.clear()
        listing.extend(
            ListItem(Static(notification_row(note, self._service.is_unread(note))))
            for note in self._notes
        )
        # `ListView` highlights nothing until its own cursor action lands (8.2.8 only seeds
        # `initial_index` at mount — before these rows exist), and a modal whose list opens
        # unpositioned makes `enter` a no-op. Land the cursor where it was, or on the newest
        # row: the list is mounted by `extend`, and `validate_index` clamps the reactive.
        target = wanted if (wanted is not None and 0 <= wanted < len(self._notes)) else 0
        listing.index = target

    # -- actions ----------------------------------------------------------------------

    def action_dismiss_tray(self) -> None:
        self.dismiss(None)

    def action_mark_all_read(self) -> None:
        # The service owns the semantics and the diff: zero unread publishes nothing and this
        # view therefore repaints nothing — an action with no effect must not cost bytes (§8).
        self._service.mark_all_read()

    def action_clear_history(self) -> None:
        self._service.clear()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        """`enter` on a row marks *that row* read; the mouse click reaches the same handler."""
        note = self._note_at(event.list_view.index)
        if note is not None:
            self._service.mark_read(note)

    # -- model reads ------------------------------------------------------------------

    def _note_at(self, index: Optional[int]) -> "Optional[Notification]":
        if index is None or index < 0 or index >= len(self._notes):
            return None
        return self._notes[index]
