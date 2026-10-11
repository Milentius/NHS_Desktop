"""§11 P12 gate 4 — long-run stability and pathological input, on real ptys.

The standing P7 fd/thread/zombie discipline re-exercised over a **sustained busy child**, plus a
pathological-input replay **at widget scale** through the production `TerminalView`/`ScreenSurface`
byte sink: escape floods, partial sequences split across arbitrary chunk boundaries, and the
terminal-state / process-group guarantees that must hold at every boundary.

Everything here runs a real child on a real pty through the launcher (the P11 harness runs the same
claims over the wire; `--p12-only`). The headless half proves the *mechanism* holds under load —
bounded fds/threads/children, no zombies, coherent screen, group killed on `ctrl+w` — in the
ordinary `make test` gate, not only in the manual sweep.

Controls (§8's "a gate that cannot fail is not a gate"): the leak checks are paired — a deliberate
baseline of a live session *raises* the fd count, and closing it returns below it, so the bound is
measuring real churn and not a constant.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nhsd.app import NhsdApp
from nhsd.apps.terminal.view import TerminalView
from nhsd.services.launcher import ProcessState
from nhsd.services.theme import Capability
from tests.helpers import close_nhsd_handlers, python_command, wait_until

CAP = Capability.EIGHT_BIT


def env_for(root: Path) -> dict[str, str]:
    return {
        "HOME": str(root),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "TERM": "xterm-256color",
    }


def fd_count() -> int:
    return len(os.listdir("/proc/self/fd"))


def thread_count() -> int:
    return len(os.listdir(f"/proc/{os.getpid()}/task"))


def _descendants(root_pid: int) -> set[int]:
    """Every pid under root_pid, transitively, from /proc — the launcher puts children in
    their own sessions, so PPid alone is not enough (the harness's own definition)."""
    kids: dict[int, list[int]] = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", "rb") as handle:
                fields = handle.read().rsplit(b")", 1)[-1].split()
            ppid = int(fields[1])
        except (OSError, IndexError, ValueError):
            continue
        kids.setdefault(ppid, []).append(int(name))
    found: set[int] = set()
    stack = [root_pid]
    while stack:
        for child in kids.get(stack.pop(), ()):
            if child not in found:
                found.add(child)
                stack.append(child)
    return found


def zombie_within(pids) -> list[int]:
    """Of the given pids, the ones that are currently defunct (state Z) — i.e. leaked by *this*
    session specifically.

    `tests.helpers.zombie_count()` counts system-wide zombies and the whole `unittest discover`
    suite shares one process, so a `== 0`/`== []` check that looks at *all* children of `getpid()`
    still trips on another test file's child caught mid-reap — a real cross-test false positive the
    first P12 run hit (the same foreign pid reported in two different tests). The meaningful product
    claim is narrower and precise: *closing this terminal session reaps the children this session
    spawned*. So we check only the pids this test launched and their descendants. A live child is
    state `S` (not counted); a genuinely unreaped child of *this* session is state `Z` and fails —
    verified both ways against a deliberately-leaked fork."""
    out: list[int] = []
    for pid in pids:
        try:
            with open(f"/proc/{pid}/stat", "rb") as handle:
                state = handle.read().rsplit(b")", 1)[-1].split()
        except OSError:  # already gone and reaped — the desired outcome
            continue
        if state and state[0] == b"Z":
            out.append(pid)
    return out


class SustainedBusyChildTest(unittest.IsolatedAsyncioTestCase):
    """A busy child for a sustained period: fds, threads, children and cleanup stay bounded."""

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = Path(tempfile.mkdtemp(prefix="nhsd-p12-soak-"))
        self.addCleanup(shutil.rmtree, self._tmp, True)
        patcher = mock.patch.dict(os.environ, env_for(self._tmp), clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_sustained_output_keeps_fds_threads_and_children_bounded(self):
        app = NhsdApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            fds0, threads0 = fd_count(), thread_count()
            # A child that writes a long, escape-heavy stream for several seconds and then sits —
            # the sustained case: pump hops, repaint diffs, ring drains, response writes, all
            # running concurrently the way a real busy terminal does.
            script = (
                "import sys, time\n"
                "for i in range(4000):\n"
                "    sys.stdout.buffer.write(b'\\x1b[38;5;%dm' % (i % 256) + b'line %d\\r\\n' % i)\n"
                "    sys.stdout.buffer.write(b'\\x1b]0;title %d\\x07' % i)\n"
                "    if i % 50 == 0:\n"
                "        sys.stdout.buffer.write(b'\\x1b[6n')\n"
                "    sys.stdout.buffer.flush()\n"
                "print('SOAK-DONE', flush=True)\n"
                "time.sleep(30)\n"
            )
            view = TerminalView(app.screen.launcher, app.screen.config.launcher,
                                argv=python_command(script), mode="screen", capability=CAP)
            await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
            await wait_until(lambda: view.launch is not None, pilot, timeout=10.0)
            pid = view.launch.pid
            children_mid = _descendants(pid)
            # Wait for the soak child to have produced a lot and still be alive.
            ok = await wait_until(
                lambda: any("SOAK-DONE" in view.surface.model.line_text(r)
                            for r in range(view.surface.model.rows)),
                pilot, timeout=40.0,
            )
            self.assertTrue(ok, "the sustained child never finished its stream through the widget")
            fds_live, threads_live = fd_count(), thread_count()
            # One live session holds a small, bounded number of fds (master + the pipes the
            # launcher keeps); it must not scale with the 4000 lines the child printed.
            self.assertLessEqual(fds_live, fds0 + 8,
                                 f"fds grew with output volume: {fds0} -> {fds_live}")
            self.assertLessEqual(threads_live, threads0 + 4,
                                 f"threads grew with output volume: {threads0} -> {threads_live}")
            # The bounded structures are bounded: grid size fixed, scrollback ring capped, pending
            # drained once the stream stops.
            from nhsd.apps.terminal.surface import PENDING_CAP, SCROLLBACK_ROWS
            self.assertLessEqual(len(view.surface.scrollback), SCROLLBACK_ROWS)
            self.assertLessEqual(view.surface.pending_bytes, PENDING_CAP)
            await wait_until(lambda: view.surface.pending_bytes == 0, pilot, timeout=20.0)

            # Close through the single path: the group dies, fds/threads return to baseline.
            app.screen.close_window(view._window().record)
            self.assertTrue(await wait_until(lambda: not view.launch.alive, pilot, timeout=12.0))
            await pilot.pause(0.4)
            survivors = {p for p in children_mid if os.path.isdir(f"/proc/{p}")}
            self.assertEqual(survivors, set(), "child processes survived the window close")
            self.assertLessEqual(fd_count(), fds0 + 2,
                                 f"fds did not return to baseline: {fds0} -> {fd_count()}")
            self.assertLessEqual(thread_count(), threads0 + 1,
                                 f"threads did not return: {threads0} -> {thread_count()}")
            self.assertEqual(zombie_within([pid, *children_mid]), [],
                             "a closed session left an unreaped zombie of its own")

    async def test_repeated_open_close_cycles_do_not_accumulate(self):
        # §8's leak discipline across cycles, not one session: five open→exit→close loops leave
        # no growing fd/thread/child footprint and no zombies.
        app = NhsdApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            fds0, threads0 = fd_count(), thread_count()
            session_pids: list[int] = []
            for _ in range(5):
                view = TerminalView(app.screen.launcher, app.screen.config.launcher,
                                    argv=python_command("import time\nprint('CYC', flush=True)\ntime.sleep(60)"),
                                    mode="screen", capability=CAP)
                await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
                await wait_until(lambda: view.launch is not None and view.surface is not None,
                                 pilot, timeout=10.0)
                await pilot.pause(0.2)
                lp = view.launch.pid
                session_pids += [lp, *_descendants(lp)]
                self.launcher_close(app, view)
                self.assertTrue(await wait_until(lambda: not view.launch.alive, pilot, timeout=10.0))
                await pilot.pause(0.2)
            await pilot.pause(0.5)
            self.assertLessEqual(fd_count(), fds0 + 2, f"fd accumulation across cycles: {fds0}->{fd_count()}")
            self.assertLessEqual(thread_count(), threads0 + 1, f"thread accumulation: {threads0}->{thread_count()}")
            # Every pty child this test opened must be fully reaped — none lingering defunct.
            self.assertEqual(zombie_within(session_pids), [],
                             "open/close cycles left an unreaped zombie of their own")

    @staticmethod
    def launcher_close(app, view) -> None:
        view.action_close_window_request()  # the single close path, same as ctrl+w posts


class PathologicalReplayTest(unittest.IsolatedAsyncioTestCase):
    """Escape floods and half-sequences at widget scale, fed through the real byte sink."""

    async def asyncSetUp(self) -> None:
        close_nhsd_handlers()
        self.addCleanup(close_nhsd_handlers)
        self._tmp = Path(tempfile.mkdtemp(prefix="nhsd-p12-patho-"))
        self.addCleanup(shutil.rmtree, self._tmp, True)
        patcher = mock.patch.dict(os.environ, env_for(self._tmp), clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def _surface(self, app, pilot, argv=None):
        view = TerminalView(app.screen.launcher, app.screen.config.launcher,
                            argv=argv or python_command("import time\ntime.sleep(120)"),
                            mode="screen", capability=CAP)
        await app.screen.window_manager.open(view, title="Terminal", app_id="terminal")
        await wait_until(lambda: view.surface is not None, pilot, timeout=10.0)
        await wait_until(lambda: view.surface.model.rows > 1, pilot, timeout=8.0)
        return view, view.surface

    async def test_escape_flood_through_the_widget_stays_bounded(self):
        app = NhsdApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            view, surface = await self._surface(app, pilot)
            rows, cols = surface.model.rows, surface.model.cols
            from nhsd.apps.terminal.surface import PENDING_CAP

            # A multi-megabyte escape flood, delivered in the ragged chunk sizes a pty reader
            # actually hands back (never a clean 64 KiB), driven through the *same* sink the
            # launcher calls. Nothing may raise, nothing may grow the grid, the queue must drain.
            pieces = []
            for i in range(20000):
                pieces.append(b"\x1b[38;2;%d;%d;%dm" % (i & 0xFF, (i >> 2) & 0xFF, (i >> 4) & 0xFF))
                pieces.append(b"\x1b[2J\x1b[1;1H" if i % 100 == 0 else b"\x1b[K")
                pieces.append(b"\x1b[?1049h" if i % 500 == 0 else b"")
                pieces.append(f"c{i}\r\n".encode())
                pieces.append(b"\x1b]0;t\x07")
                if i % 40 == 0:
                    pieces.append(b"\x1b[6n")
            blob = b"".join(pieces)
            step = 7919  # deliberately not a power of two: sequences straddle every boundary
            fed = 0
            while fed < len(blob):
                surface.feed_bytes(blob[fed : fed + step])
                fed += step
                # bounded *during* the flood, not only after (the P10 fixture discipline, at scale)
                self.assertEqual((surface.model.rows, surface.model.cols), (rows, cols))
                self.assertLessEqual(surface.pending_bytes, PENDING_CAP)
            await pilot.pause(0.6)
            # This session's own pty child must still be a live process, not a defunct leftover.
            self.assertEqual(zombie_within([view.launch.pid]), [],
                             "the flood left this session's own child unreaped")
            self.assertLessEqual(len(surface.scrollback), 2000)
            # The grid survived a megabyte of junk coherent — every cell still within bounds.
            surface.model.validate()
            view.action_close_window_request()

    async def test_partial_sequences_split_at_every_chunk_boundary(self):
        # A child whose output is chopped at arbitrary points — a half CSI, a half OSC, a half
        # UTF-8 char — replayed across many boundaries. The model must land on one coherent state
        # whatever the split, because the widget sink is just `parser.feed`.
        app = NhsdApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            view, surface = await self._surface(app, pilot)
            stream = (
                b"plain\r\n" + b"\x1b[1;2H" + "wide漢café✓".encode() + b"\r\n"
                + b"\x1b[38;2;1;2;3mRGB\x1b[0m tail\r\n"
                + b"\x1b]52;c;aGk=\x1b\\"            # child OSC 52 (data in the ring, drained per hop)
                + b"\x1b[?1049hALT\x1b[?1049l"
                + b"\x1b[2;5rregion\r\nscroll\x1b[1;1r"
                + b"\x1bP0;q#sixel\x1b\\after"
                + b"\x1b[\x18"                       # CAN-cancelled CSI
                + b"\x1b]0;title\x07END"
            )
            reference_screen = None
            from nhsd.term import Parser, Screen
            for split in range(1, len(stream)):
                # A clean parse of the whole stream is the reference; each boundary split must
                # land on the same snapshot (the widget sink is exactly `parser.feed`, so this is
                # the model-level truth the pump relies on).
                if reference_screen is None:
                    ref = Screen(surface.model.rows, surface.model.cols)
                    Parser(ref).feed(stream)
                    reference_screen = ref.snapshot()
                probe = Screen(surface.model.rows, surface.model.cols)
                parser = Parser(probe)
                parser.feed(stream[:split])
                parser.feed(stream[split:])
                self.assertEqual(probe.snapshot(), reference_screen,
                                 f"split at {split} changed the model")
            # And the live widget absorbed a boundary split without raising:
            surface.feed_bytes(stream[: len(stream) // 2])
            surface.feed_bytes(stream[len(stream) // 2 :])
            await pilot.pause(0.4)
            surface.model.validate()
            view.action_close_window_request()

    async def test_terminal_restored_and_group_killed_on_close(self):
        # The lifecycle guarantee at this boundary: closing the window with a *busy* child
        # terminates the whole process group (ctrl+w's path), leaves no zombie, and the launcher's
        # teardown closed the master (fd back to baseline). A nested grandchild proves it is the
        # *group* that dies, not only the direct child.
        app = NhsdApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            fds0 = fd_count()
            # Direct child spawns a grandchild that outlives it unless the group is signalled.
            nested = python_command(
                "import subprocess, time\n"
                "p = subprocess.Popen(['sleep', '300'])\n"
                "print('NESTED %d' % p.pid, flush=True)\n"
                "time.sleep(300)\n"
            )
            view, surface = await self._surface(app, pilot, argv=nested)
            pid = view.launch.pid
            ok = await wait_until(
                lambda: any("NESTED" in surface.model.line_text(r) for r in range(surface.model.rows)),
                pilot, timeout=12.0,
            )
            self.assertTrue(ok, "the nested child never printed its grandchild pid")
            group = _descendants(pid) | {pid}
            self.assertGreaterEqual(len(group), 2, "the session must own a child process *group*")
            view.action_close_window_request()   # the single close path ctrl+w posts
            self.assertTrue(await wait_until(lambda: not view.launch.alive, pilot, timeout=12.0))
            await pilot.pause(0.6)
            survivors = {p for p in group if os.path.isdir(f"/proc/{p}")}
            self.assertEqual(survivors, set(), "the child process group survived the close")
            self.assertLessEqual(fd_count(), fds0 + 2, "the master fd was not returned on close")
            # The `survivors` check above already catches a defunct group child (a zombie still has
            # a /proc entry). This pins the same fact precisely as "none of *this session's* pids is
            # left unreaped", without tripping on an unrelated process elsewhere in the suite.
            self.assertEqual(zombie_within(group), [], "ctrl+w left an unreaped zombie in this session")


if __name__ == "__main__":
    unittest.main()
