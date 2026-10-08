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
    """Queue-free notifications: push, keep a bounded history, signal the UI."""

    def __init__(self, owner: "DOMNode", settings: Optional[NotifySettings] = None) -> None:
        settings = settings or NotifySettings()
        self._limit = max(1, settings.history_limit)
        # Bounded by construction (§10 A: deque ring buffers) — a desktop that runs for weeks on an
        # SBC must not accumulate a notification list.
        self._history: deque[Notification] = deque(maxlen=self._limit)
        self._next_id = 0
        # 8.2.8: a Signal's owner must be a DOMNode (publish() reads is_attached/_pruning), so the
        # screen that owns this service is handed in. See architecture.md §0 P1 addendum.
        self.notifications_changed: Signal[Notification] = Signal(owner, "notifications-changed")

    @property
    def history(self) -> tuple[Notification, ...]:
        """Oldest first, capped at `notify.history_limit` (§5: bounded, never a growing log)."""
        return tuple(self._history)

    @property
    def limit(self) -> int:
        return self._limit

    def push(
        self,
        title: str,
        body: str = "",
        severity: "Severity | str" = Severity.INFO,
        *,
        source: str = "",
    ) -> Notification:
        self._next_id += 1
        notification = Notification(
            id=self._next_id,
            title=str(title),
            body=str(body),
            severity=Severity.coerce(severity),
            source=source,
            at=time.time(),
        )
        self._history.append(notification)
        self.notifications_changed.publish(notification)
        return notification

    def recent(self, limit: int = 10) -> tuple[Notification, ...]:
        """Newest first, for the in-app log view (and later, the tray panel)."""
        if limit <= 0:
            return ()
        return tuple(reversed(list(self._history)[-limit:]))

    def clear(self) -> None:
        self._history.clear()
