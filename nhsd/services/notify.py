"""Notification service (§5: services/notify.py).

Holds a bounded history and fans out on a `textual.signal`, which §1 names as the only sanctioned
service → UI broadcast. The bridge to `App.notify` lives in the shell, not here: a service must not
know about the UI, and `textual.app` is on the import list that `tests/test_architecture.py` forbids
for `services/`.

No DBus and no `notify-send` (§5): over SSH there is no display server to notify, so in-app history is
the delivery mechanism.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Optional

from textual.signal import Signal

from nhsd.settings import NotifySettings

if TYPE_CHECKING:  # pragma: no cover - typing only: services stay UI-free at runtime (§2)
    from textual.dom import DOMNode


class Severity(str, Enum):
    """Our three levels; the shell maps them onto `App.notify`'s severities."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"

    @classmethod
    def coerce(cls, value: "Severity | str") -> "Severity":
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).lower())
        except ValueError:
            return cls.INFO


@dataclass(frozen=True)
class Notification:
    id: int
    title: str
    body: str
    severity: Severity
    source: str
    at: float

    def __str__(self) -> str:
        stamp = time.strftime("%H:%M:%S", time.localtime(self.at))
        prefix = f"[{self.severity.value}] " if self.severity is not Severity.INFO else ""
        tail = f" — {self.body}" if self.body else ""
        return f"{stamp} {prefix}{self.title}{tail}"


class NotifyService:
    """Queue-free notifications: push (or record), keep a bounded history, signal the UI.

    P13 grew the one thing the tray needed and the history could not express honestly: *read*
    state. It lives here, not in a view, because two surfaces (the taskbar tray button and the
    history modal) must count the same notifications the same way, and a notification arriving
    between their repaints may not make either stale. `unread` is the set of ids still in the
    history that the user has not marked read; it is bounded by the history itself — an entry
    evicted by the ring loses its unread flag with it, so `unread_count` can never outlive the
    entries it points at. Nothing persists: P7's session rules own the file, and this set lives
    and dies with the desktop, exactly as §5's row says it must.
    """

    def __init__(self, owner: "DOMNode", settings: Optional[NotifySettings] = None) -> None:
        settings = settings or NotifySettings()
        self._limit = max(1, settings.history_limit)
        # Bounded by construction (§10 A: deque ring buffers) — a desktop that runs for weeks on an
        # SBC must not accumulate a notification list.
        self._history: deque[Notification] = deque(maxlen=self._limit)
        self._unread: set[int] = set()
        self._next_id = 0
        # 8.2.8: a Signal's owner must be a DOMNode (publish() reads is_attached/_pruning), so the
        # screen that owns this service is handed in. See architecture.md §0 P1 addendum.
        # P13: the payload is the pushed `Notification`, or `None` for a state-only change
        # (mark-read / clear, and since POLISH-1 item 3 a `record` — history for a popup the shell
        # painted itself). §8's diff-before-signal holds for both: a change that changed
        # nothing publishes nothing. UI bridges must toast on a Notification and *not* on None.
        self.notifications_changed: Signal[Optional[Notification]] = Signal(
            owner, "notifications-changed"
        )

    @property
    def history(self) -> tuple[Notification, ...]:
        """Oldest first, capped at `notify.history_limit` (§5: bounded, never a growing log)."""
        return tuple(self._history)

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def unread_count(self) -> int:
        """How many of the held history entries no surface has marked read (§11 P13)."""
        return len(self._unread)

    def is_unread(self, notification: Notification) -> bool:
        return notification.id in self._unread

    def push(
        self,
        title: str,
        body: str = "",
        severity: "Severity | str" = Severity.INFO,
        *,
        source: str = "",
    ) -> Notification:
        """Record the notification and ask the shell to show it (the bridge toasts on the payload).

        This is the door every *desktop* fact uses; a popup that is already on screen comes in
        through `record` instead, so the two verbs never paint the same sentence twice.
        """
        notification = self._append(title, body, severity, source)
        self.notifications_changed.publish(notification)
        return notification

    def record(
        self,
        title: str,
        body: str = "",
        severity: "Severity | str" = Severity.INFO,
        *,
        source: str = "",
    ) -> Notification:
        """POLISH-1 item 3: history for a popup the shell has already painted.

        The owner's rule is that a toast the user sees is an entry the tray keeps. `shell/workspace.py`'s
        `ToastHistory` paints the popup and calls this, so the entry takes its id, its place in the
        bounded ring and its unread flag exactly as a pushed one does — and publishes the *state-only*
        `None` payload, which the bridge already treats as "repaint the tray, toast nothing". A
        recorded entry and a pushed one are indistinguishable in the history: that is the point.
        """
        notification = self._append(title, body, severity, source)
        self.notifications_changed.publish(None)
        return notification

    def _append(
        self,
        title: str,
        body: str,
        severity: "Severity | str",
        source: str,
    ) -> Notification:
        """The one ring mutation behind both verbs: id, bounded history, unread flag, no signal."""
        self._next_id += 1
        notification = Notification(
            id=self._next_id,
            title=str(title),
            body=str(body),
            severity=Severity.coerce(severity),
            source=source,
            at=time.time(),
        )
        # A full deque evicts silently; an evicted entry must stop being counted unread the
        # moment it is gone, or the tray would advertise a notification the history no longer
        # holds. Read *before* the append, because after it the oldest is already off.
        if len(self._history) == self._limit and self._history:
            self._unread.discard(self._history[0].id)
        self._history.append(notification)
        self._unread.add(notification.id)
        return notification

    def recent(self, limit: int = 10) -> tuple[Notification, ...]:
        """Newest first, for the in-app log view (and later, the tray panel)."""
        if limit <= 0:
            return ()
        return tuple(reversed(list(self._history)[-limit:]))

    def mark_read(self, notification: Notification) -> bool:
        """One row's `enter`. True means a flag actually moved, and the change was signalled."""
        if notification.id not in self._unread:
            return False  # diff-before-signal: an already-read entry changes nothing
        self._unread.discard(notification.id)
        self.notifications_changed.publish(None)
        return True

    def mark_all_read(self) -> int:
        """Mark every held entry read and return how many were. History is *not* emptied (§11 P13:
        "read" and "cleared" are two different questions, and `c` owns the second one)."""
        count = len(self._unread)
        if not count:
            return 0
        self._unread.clear()
        self.notifications_changed.publish(None)
        return count

    def clear(self) -> None:
        """Forget the history *and* its unread flags (P13; the pre-P13 method already discarded
        history, but a reader-count it left behind would have been a phantom).

        Semantics, fixed by tests: this drops what is held, nothing else. `_next_id` keeps
        climbing, so a notification pushed after a clear is a fresh entry with a fresh flag —
        clearing cannot swallow a later push, and it does not touch P7's restore (a re-boot
        pushes whatever the session says through `push`, like any other notification).
        """
        changed = bool(self._history) or bool(self._unread)
        self._history.clear()
        self._unread.clear()
        if changed:
            self.notifications_changed.publish(None)
