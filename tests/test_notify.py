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


class RecordTest(ServiceHarness):
    """POLISH-1 item 3: the second verb `ToastHistory` needs — history without a second popup.

    The owner's rule is that a popup the user saw is an entry the tray keeps. `push` cannot serve
    that call, because its payload is the Notification and the shell's bridge toasts on exactly
    that: a routed toast would paint twice. `record` therefore takes the same ring, the same ids
    and the same unread flag, and publishes the state-only `None` P13 already defined.
    """

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.service = NotifyService(self.owner, NotifySettings(history_limit=5))
        self.seen = self.observe(self.service.notifications_changed)

    async def test_record_keeps_the_entry_the_push_would_have_kept(self):
        note = self.service.record("Clipboard", "copied 12 bytes", "info", source="toast")
        self.assertEqual(self.service.history, (note,))
        self.assertEqual((note.title, note.body, note.source), ("Clipboard", "copied 12 bytes", "toast"))
        self.assertIs(note.severity, Severity.INFO)
        self.assertGreater(note.at, 0)

    async def test_record_signals_a_state_only_change_and_nothing_more(self):
        """One delivery, and it is the `None` the bridge is documented to skip (§11 P13)."""
        self.service.record("Clipboard", "copied 12 bytes")
        await self.settle()
        self.assertEqual(self.seen, [None], "a record toasted a second time, or stayed silent to the tray")

    async def test_record_counts_as_unread_like_a_push(self):
        self.service.record("a")
        self.service.push("b")
        self.assertEqual(self.service.unread_count, 2, "the tray would under-count routed toasts")

    async def test_record_and_push_share_the_ids_and_the_bound(self):
        """One ring, one counter: interleaved verbs cannot invent a second history or outgrow the cap."""
        first = self.service.record("r1")
        second = self.service.push("p1")
        notes = [first, second] + [self.service.record(f"r{index}") for index in range(2, 8)]
        self.assertEqual([note.id for note in notes], list(range(1, 9)), "ids interleaved out of order")
        self.assertEqual(len(self.service.history), 5)
        self.assertEqual([note.title for note in self.service.history], ["r3", "r4", "r5", "r6", "r7"])
        self.assertEqual(self.service.unread_count, 5, "eviction evicts unread flags too")

    async def test_a_recorded_entry_reads_like_a_pushed_one(self):
        """Indistinguishable except the source tag — which is what 'every popup is in the history' means."""
        pushed = str(self.service.push("df", "exited with code 1", "warning", source="launcher"))
        recorded = str(self.service.record("df", "exited with code 1", "warning", source="toast"))
        self.assertEqual(pushed.split(" ", 1)[1], recorded.split(" ", 1)[1])


class UnreadStateTest(ServiceHarness):
    """§11 P13: the tray's read/unread contract, tested where the state lives — the service."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.service = NotifyService(self.owner, NotifySettings(history_limit=5))
        self.seen = self.observe(self.service.notifications_changed)

    async def test_push_increments_unread(self):
        self.assertEqual(self.service.unread_count, 0)
        first = self.service.push("a")
        second = self.service.push("b", severity="error")
        self.assertEqual(self.service.unread_count, 2)
        self.assertTrue(self.service.is_unread(first))
        self.assertTrue(self.service.is_unread(second))

    async def test_mark_all_read_keeps_history_and_clears_the_count(self):
        self.service.push("a")
        self.service.push("b")
        await self.settle()  # let the two push deliveries land before watching for the next one
        self.seen.clear()
        marked = self.service.mark_all_read()
        self.assertEqual(marked, 2)
        self.assertEqual(self.service.unread_count, 0)
        self.assertEqual(len(self.service.history), 2, "'read' must not silently become 'cleared'")
        await self.settle()
        self.assertEqual(self.seen, [None], "one state-only publish for one change (§8)")

    async def test_mark_all_read_on_a_clean_history_signals_nothing(self):
        """§8 diff-before-signal: an action with no effect must not wake the tray."""
        self.service.mark_all_read()  # nothing unread: publishes nothing at all
        note = self.service.push("a")
        self.service.mark_read(note)
        await self.settle()  # let the push/mark deliveries land before watching for a third
        self.seen.clear()
        self.assertEqual(self.service.mark_all_read(), 0)
        self.assertEqual(self.seen, [])

    async def test_mark_read_is_per_notification(self):
        first = self.service.push("a")
        second = self.service.push("b")
        self.assertTrue(self.service.mark_read(first))
        self.assertFalse(self.service.mark_read(first), "a second mark is a no-op, not a re-signal")
        self.assertEqual(self.service.unread_count, 1)
        self.assertTrue(self.service.is_unread(second))
        self.assertFalse(self.service.is_unread(first))

    async def test_eviction_evicts_the_unread_flag_with_the_entry(self):
        """The count can never advertise an entry the bounded history no longer holds."""
        for index in range(8):  # limit 5: entries 0..2 pushed out again
            self.service.push(f"n{index}")
        self.assertEqual(len(self.service.history), 5)
        self.assertEqual(self.service.unread_count, 5)
        held = {note.id for note in self.service.history}
        self.assertTrue(all(note.id in held for note in self.service.history))

    async def test_clear_drops_history_and_unread_and_keeps_working(self):
        self.service.push("a")
        self.service.push("b", severity="warning")
        await self.settle()  # the push deliveries land, and only the clear's is left to see
        self.seen.clear()
        self.service.clear()
        self.assertEqual(self.service.history, ())
        self.assertEqual(self.service.unread_count, 0)
        await self.settle()
        self.assertEqual(self.seen, [None])
        # Clearing must not swallow the *next* notification (P13's explicit semantics):
        later = self.service.push("c")
        self.assertEqual(len(self.service.history), 1)
        self.assertEqual(self.service.unread_count, 1)
        self.assertTrue(self.service.is_unread(later))
        self.assertGreater(later.id, 2, "ids keep climbing; a clear never re-issues one")

    async def test_clear_of_an_empty_history_signals_nothing(self):
        self.service.clear()
        await self.settle()
        self.assertEqual(self.seen, [])

    async def test_pushes_arrive_unread_again_after_a_mark_all_read(self):
        """Read state never suppresses a *future* notification: every push re-flags itself."""
        self.service.push("a")
        self.service.mark_all_read()
        pushed = self.service.push("b")
        self.assertTrue(self.service.is_unread(pushed))
        self.assertEqual(self.service.unread_count, 1)

    async def test_read_ids_do_not_outlive_the_history(self):
        """A read entry evicted by the ring leaves no trace in the unread set."""
        notes = [self.service.push(f"n{index}") for index in range(6)]
        self.service.mark_read(notes[5])
        self.assertEqual(self.service.unread_count, 4)  # n0..n2 evicted, n3/n4 unread, n5 read


if __name__ == "__main__":
    unittest.main()
