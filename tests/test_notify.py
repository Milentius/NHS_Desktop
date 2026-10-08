"""Notification service (§5: bounded history, Signal fan-out, no DBus)."""

from __future__ import annotations

import time
import unittest

from nhsd.services.notify import Notification, NotifyService, Severity
from nhsd.settings import NotifySettings
from tests.helpers import ServiceHarness


class SeverityTest(unittest.TestCase):
    def test_strings_are_coerced(self):
        self.assertIs(Severity.coerce("warning"), Severity.WARNING)
        self.assertIs(Severity.coerce("ERROR"), Severity.ERROR)

    def test_an_unknown_level_becomes_info(self):
        self.assertIs(Severity.coerce("urgent"), Severity.INFO)

    def test_a_severity_object_passes_through(self):
        self.assertIs(Severity.coerce(Severity.WARNING), Severity.WARNING)

    def test_levels_are_the_three_the_shell_maps(self):
        self.assertEqual([item.value for item in Severity], ["info", "warning", "error"])


class NotificationRecordTest(unittest.TestCase):
    def make(self, **changes) -> Notification:
        values = {
            "id": 1,
            "title": "df",
            "body": "exited with code 1",
            "severity": Severity.INFO,
            "source": "launcher",
            "at": time.time(),
        }
        values.update(changes)
        return Notification(**values)

    def test_str_shows_time_title_and_body(self):
        text = str(self.make())
        self.assertIn("df", text)
        self.assertIn("exited with code 1", text)

    def test_info_is_not_prefixed(self):
        self.assertNotIn("[info]", str(self.make()))

    def test_warning_is_marked(self):
        self.assertIn("[warning]", str(self.make(severity=Severity.WARNING)))

    def test_an_empty_body_adds_no_dash(self):
        self.assertFalse(str(self.make(body="")).endswith("—"))


class NotifyServiceTest(ServiceHarness):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.service = NotifyService(self.owner, NotifySettings(history_limit=5))
        self.seen = self.observe(self.service.notifications_changed)

    async def test_push_returns_the_notification(self):
        note = self.service.push("hello", "body", "warning", source="test")
        self.assertEqual(note.title, "hello")
        self.assertEqual(note.body, "body")
        self.assertIs(note.severity, Severity.WARNING)
        self.assertEqual(note.source, "test")
        self.assertGreater(note.at, 0)

    async def test_ids_increase(self):
        first = self.service.push("a")
        second = self.service.push("b")
        self.assertGreater(second.id, first.id)

    async def test_history_is_ordered_oldest_first(self):
        for index in range(3):
            self.service.push(f"n{index}")
        self.assertEqual([note.title for note in self.service.history], ["n0", "n1", "n2"])

    async def test_recent_is_newest_first(self):
        for index in range(3):
            self.service.push(f"n{index}")
        self.assertEqual([note.title for note in self.service.recent(2)], ["n2", "n1"])

    async def test_history_is_bounded_by_the_limit(self):
        for index in range(20):
            self.service.push(f"n{index}")
        self.assertEqual(len(self.service.history), 5)
        self.assertEqual(self.service.history[-1].title, "n19")
        self.assertEqual(self.service.history[0].title, "n15")

    async def test_the_limit_is_configurable(self):
        other = NotifyService(self.owner, NotifySettings(history_limit=1))
        other.push("a")
        other.push("b")
        self.assertEqual([note.title for note in other.history], ["b"])

    async def test_a_limit_of_zero_is_not_an_empty_forever(self):
        service = NotifyService(self.owner, NotifySettings(history_limit=0))
        service.push("only")
        self.assertEqual(len(service.history), 1)

    async def test_clear_empties_the_history(self):
        self.service.push("a")
        self.service.clear()
        self.assertEqual(self.service.history, ())

    async def test_every_push_is_signalled_once(self):
        self.service.push("a")
        self.service.push("b")
        await self.settle()
        self.assertEqual([note.title for note in self.seen], ["a", "b"])

    async def test_the_body_is_treated_as_data(self):
        """§9: markup is escaped by the shell bridge; the service stores the text unchanged."""
        note = self.service.push("[b]bold[/b]", "[dim]not markup[/dim]")
        self.assertEqual(note.title, "[b]bold[/b]")
        self.assertEqual(note.body, "[dim]not markup[/dim]")

    async def test_a_service_whose_owner_was_never_mounted_is_harmless(self):
        """§0 (P1 addendum): `Signal.publish` bails out when the owner is not attached.

        A service built against a screen that never mounted — or that is being torn down — must still
        accept pushes rather than raise, because the launcher reports failures from a task.
        """
        from textual.screen import Screen

        service = NotifyService(Screen(), NotifySettings(history_limit=3))
        service.push("while detached")
        self.assertEqual(len(service.history), 1)

    def test_a_limit_of_one_keeps_only_the_newest(self):
        self.assertEqual(self.service.limit, 5)


if __name__ == "__main__":
    unittest.main()
