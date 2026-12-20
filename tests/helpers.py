"""Shared test scaffolding (§0: stdlib unittest, no pytest)."""

from __future__ import annotations

import contextlib
import gc
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING
from unittest import mock

from textual.app import App
from textual.screen import Screen
from textual.signal import Signal
from textual.widgets import Static

if TYPE_CHECKING:  # pragma: no cover - typing only
    from textual.dom import DOMNode

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def close_nhsd_handlers() -> None:
    """Detach the package logger's real sinks, leaving the NullHandler in place.

    ``setup_logging`` is idempotent per process, so without this a test would inherit the previous
    test's file handler and write into a temp directory that has already been deleted.
    """
    import logging

    logger = logging.getLogger("nhsd")
    for handler in list(logger.handlers):
        if isinstance(handler, logging.NullHandler):
            continue
        logger.removeHandler(handler)
        handler.close()


class XDGTestCase(unittest.TestCase):
    """Every path/config test runs inside a throwaway HOME with the XDG vars pointed at it.

    Nothing is ever written to the real ``~/.config/nhsd`` during the suite.
    """

    def setUp(self) -> None:
        super().setUp()
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = tempfile.mkdtemp(prefix="nhsd-test-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        root = Path(self._tmp)
        self.home = root / "home"
        self.home.mkdir()
        env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(root / "config"),
            "XDG_STATE_HOME": str(root / "state"),
            "XDG_CACHE_HOME": str(root / "cache"),
            "XDG_DATA_HOME": str(root / "data"),
            "XDG_CONFIG_DIRS": str(root / "etc" / "xdg"),
        }
        patcher = mock.patch.dict(os.environ, env, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.env_root = root

    def config_path(self) -> Path:
        from nhsd.util import paths

        return paths.config_file()

    def write_config(self, text: str, path: Path | None = None) -> Path:
        target = path if path is not None else self.config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def clear_env(self, *names: str) -> None:
        for name in names:
            os.environ.pop(name, None)


class ServiceApp(App[None]):
    """A bare running app whose screen can own service Signals.

    textual 8.2.8 requires a Signal's *owner* to be a DOMNode (`publish()` reads `is_attached` and
    `_pruning`), so a service under test needs a real app rather than a mock — see architecture.md §0
    (P1 addendum). Nothing desktop-specific is imported here: the services are tested as services.
    """

    ENABLE_COMMAND_PALETTE = False

    def get_default_screen(self) -> Screen:
        return Screen()


class ServiceHarness(unittest.IsolatedAsyncioTestCase):
    """Base for service tests that need a mounted DOMNode and a running event loop."""

    app_size = (80, 24)

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self.app = ServiceApp()
        self._context = self.app.run_test(size=self.app_size)
        self.pilot = await self._context.__aenter__()
        await self.pilot.pause()
        self.owner = self.app.screen
        self.addAsyncCleanup(self._stop_app)

    async def _stop_app(self) -> None:
        with suppress(Exception):
            await self._context.__aexit__(None, None, None)

    async def settle(self, turns: int = 3) -> None:
        """Let `Signal` fan-out land: subscribers are invoked via `call_next`, one loop turn later."""
        for _ in range(max(1, turns)):
            await self.pilot.pause(0.01)

    def observe(self, signal: Signal, node: "DOMNode | None" = None) -> list:
        """Subscribe a node to a signal and return the list deliveries are appended to."""
        subscribed = node if node is not None else self.app.screen
        received: list = []
        signal.subscribe(subscribed, lambda value: received.append(value))
        return received


# -- test content for window-manager tests -----------------------------------------


class PlaceholderBody(Static):
    """Inert window content for WM tests.

    P1 shipped this as production scaffolding behind `ctrl+o`; P2 replaced it with real apps, so it
    lives here now. It renders nothing dynamic on purpose — a window whose text changes on a timer
    would make the geometry tests time-dependent.
    """

    def __init__(self, label: str) -> None:
        super().__init__(f"[dim]{label}[/dim]\n[dim]drag the title bar · drag the corner[/dim]")


# -- process helpers (launcher tests) ------------------------------------------------


def python_command(script: str, *args: str) -> list[str]:
    """argv for a harmless Python one-liner, run by the venv interpreter itself.

    Nothing here touches the user's home directory or their PATH, and `sys.executable` is guaranteed to
    exist inside the project venv (§0), which is what keeps the process tests portable.
    """
    return [sys.executable, "-c", script, *args]


def pid_alive(pid: int) -> bool:
    """Is there a live (non-zombie) process with this pid? Uses /proc, not `kill(pid, 0)`."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            fields = handle.read().rsplit(b")", 1)[-1].split()
    except OSError:
        return False
    return bool(fields) and fields[0] != b"Z"


def zombie_count() -> int:
    """How many zombie children this process has left. The reaping gate counts on this (§11 P2)."""
    total = 0
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", "rb") as handle:
                state = handle.read().rsplit(b")", 1)[-1].split()
        except OSError:  # the process vanished between the listing and the read
            continue
        if state and state[0] == b"Z":
            total += 1
    return total


def is_reaped(pid: int) -> bool:
    """True when the child is gone *and* already waited for.

    `waitpid` on a pid asyncio has reaped raises `ChildProcessError`; on a zombie it returns the status,
    which is exactly the leak the P2 gate forbids.
    """
    try:
        result = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return True
    except OSError:
        return False
    return result == (0, 0)


async def wait_until(predicate, pilot, timeout: float = 5.0) -> bool:
    """Poll a condition through the pilot so no test depends on a single fixed sleep.

    The budget is wall-clock time, not a count of pauses: on this box a `pilot.pause`
    costs far more than its 0.05 s floor (headless `wait_for_idle` sleeps up to 1 s per
    key), and a tick-counted timeout therefore cut waits short purely because the
    harness ran slow. Real seconds are what the condition gets.
    """
    import time as _time
    deadline = _time.monotonic() + timeout
    while _time.monotonic() < deadline:
        if predicate():
            return True
        await pilot.pause(0.05)
    return bool(predicate())


#: The owner's live-paste canary, verbatim from the AI-PASTE-DIAG captures
#: (~/team/reports/AI-PASTE-DIAG-report.md §6, `logs/capture-owner-{putty2,wt}-*.jsonl`):
#: five CANARY lines plus the reply instruction, 133 characters. Paste tests use it so the
#: shape under test is the shape that was measured doubling on real terminals, not an
#: invented one. The wire variants are made from it by replacing `\n` with `\r` (Windows
#: Terminal) or `\r\n`; the document normalises all three to `\n` (measured, AI-3).
CANARY_BLOCK = (
    "CANARY-1 alpha\n"
    "CANARY-2 bravo\n"
    "CANARY-3 charlie\n"
    "CANARY-4 delta\n"
    "CANARY-5 echo\n"
    "Reply with only the five CANARY numbers, comma-separated."
)


async def paste_through_app(app, pilot, widget, text: str) -> None:
    """Deliver a bracketed paste the way the driver does — through MessagePump dispatch.

    **AI-3's method rule for paste tests.** `AiComposer`'s paste behaviour lives in TWO
    handlers: its own `_on_paste` (the honesty note) and the inherited `TextArea._on_paste`
    (the insert), and 8.2.8's `MessagePump._get_dispatch_methods` walks the widget's MRO and
    invokes `_on_paste` from *every* class that defines it in its own `__dict__`. A direct
    `await widget._on_paste(event)` call runs exactly ONE of them, so it cannot see the
    interaction between them — that blind spot is why the AI-2 double insert shipped with
    four green paste tests and was only caught on a live wire.

    The route here is the one a terminal's bytes actually take, in the same order:
    the App's message queue → `App.on_event` → its `events.Paste` branch
    (`app.py:4142-4146`) → `focused._forward_event` → the widget's queue →
    `_dispatch_message` → `on_event` → `_on_message` → the MRO walk. Only public API is
    called, and the focus the test set is asserted rather than assumed.
    """
    from textual import events

    if app.focused is not widget:
        raise AssertionError(
            f"the paste would not reach the intended widget: focus is {app.focused!r}"
        )
    app.post_message(events.Paste(text=text))
    await pilot.pause()  # App.on_event routes the paste to the focused widget
    await pilot.pause()  # the widget's pump runs the MRO walk (every _on_paste in it)


@contextlib.contextmanager
def quiesced_gc():
    """§11 P15 bug-8's method discipline, shared by §11 P23 for the aggregate-load gates.

    A full-suite process carries hundreds of megabytes of *other modules'* objects; one gen-2
    collection of that shared heap costs 400–600 ms on this box (P15 measured 397–400 ms and
    fixed it this way; P23 measured 475–530 ms landing inside the 5 MB editor gates, and a
    250 MB resident heap alone swings the gate from p95 271 ms to 608 ms with the product
    unchanged). That pause is the harness's heap, not the product's loop: the shipped desktop
    never carries other features' unreachable objects, and §8 budgets what it may hold.

    The method: settle the heap, move everything inherited out of the scan (`gc.freeze`),
    measure, and restore in `finally` (`gc.unfreeze` + `gc.collect`, so the next test
    inherits a tidy heap — P15's own accounting). Objects the *product* allocates inside the
    window stay generational: its own collection cost is still measured. Thresholds,
    instruments, and paired controls are exactly as their phases wrote them; only the
    environment's contribution is removed.
    """
    gc.collect()
    gc.collect()
    gc.freeze()
    try:
        yield
    finally:
        gc.unfreeze()
        gc.collect()
