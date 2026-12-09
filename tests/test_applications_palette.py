"""§11 P16 — Applications palette provider, launch routing, and desktop resilience.

Two halves:

* **Pure launch route** (`LaunchRouteTest`) — `registry.launch_application` is called with a
  minimal stub desktop, so the *exact argv vector* that reaches `LauncherService.launch` /
  `launch_pty` is asserted with no process spawned and no window mounted. This is the phase's
  core safety claim: parsed data arrives as data, one argument per slot, no `-c`, no shell, and
  `Terminal=true` reaches the terminal view's own argv (not `$SHELL`).
* **Live desktop** (`ApplicationsPaletteTest`) — a real `NhsdApp` with an injected
  `ApplicationService` pointing at a throwaway fixture tree (never the host). The palette lists
  discovered apps under the second provider, visibly separate from first-party apps; choosing
  one opens an `app_id = None` window; a garbage entry, a missing binary, an empty directory and
  a repeated keystroke all degrade the way §6/§8 demand.

Fixture `.desktop` files are the phase's own test content; the interpreter path (`sys.executable`)
is a real, safe program so the argv equality proves out without depending on host applications.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from collections import deque
from pathlib import Path
from typing import Optional
from unittest import mock

from textual.widgets import OptionList

from nhsd.app import NhsdApp
from nhsd.apps import registry
from nhsd.apps.registry import ApplicationsCommandProvider, launch_application
from nhsd.apps.terminal import TerminalView
from nhsd.services.applications import ApplicationService, DesktopApp, parse_exec
from nhsd.services.launcher import Launch, LauncherService, ProcessState
from nhsd.settings import default_config
from nhsd.shell.context import DesktopContext
from nhsd.widgets.process import ProcessOutput
from tests.test_registry import open_palette, palette_options, wait_until


def build_entry(exec_line: str, *, name: str = "Probe", terminal: bool = False,
                icon: str = "", path: Optional[Path] = None) -> DesktopApp:
    """A `DesktopApp` assembled straight from an Exec line — the launcher boundary under test."""
    return DesktopApp(
        desktop_id=name.lower().replace(" ", "-"),
        path=path or Path("/fixtures/probe.desktop"),
        name=name,
        icon=icon,
        glyph="▸_" if terminal else "◇",
        categories=(),
        terminal=terminal,
        tokens=parse_exec(exec_line),
    )


def _has(hits, needle: str) -> bool:
    """Does any discovered hit's label contain `needle`? (labels are glyph-prefixed)."""
    return any(needle in (h.text or "") for h in hits)


def _one(hits, needle: str):
    for hit in hits:
        if needle in (hit.text or ""):
            return hit
    raise AssertionError(f"no hit labelled with {needle!r} in {[h.text for h in hits]}")


class RecordingLauncher(LauncherService):
    """A launcher that records argv and returns an inert, already-finished `Launch`.

    Subclasses the real service so every other attribute (Signal, forget, get) behaves; only
    `launch`/`launch_pty` are overridden to capture the vector and *not* spawn. Nothing here
    starts a process, so no reaping is owed and the argv assertion is unambiguous (§9).
    """

    def __init__(self, owner, settings=None) -> None:  # noqa: ANN001 - mirrors the service
        super().__init__(owner, settings)
        self.exec_calls: list[tuple[str, ...]] = []
        self.pty_calls: list[tuple[str, ...]] = []

    async def launch(self, argv, *, title: str = "") -> Launch:  # type: ignore[override]
        vector = tuple(str(part) for part in argv)
        self.exec_calls.append(vector)
        return Launch(
            id=len(self.exec_calls),
            argv=vector,
            title=title or "probe",
            state=ProcessState.EXITED,
            stdout=deque(maxlen=10),
            stderr=deque(maxlen=10),
        )

    async def launch_pty(self, argv, **kwargs) -> Launch:  # type: ignore[override]
        vector = tuple(str(part) for part in argv)
        self.pty_calls.append(vector)
        return Launch(
            id=1000 + len(self.pty_calls),
            argv=vector,
            title=kwargs.get("title", "probe"),
            state=ProcessState.FAILED,
            error="stubbed (no pty in this test)",
            stdout=deque(maxlen=10),
            stderr=deque(maxlen=10),
        )


class _StubNotify:
    def __init__(self) -> None:
        self.pushes: list[tuple] = []

    def push(self, title, body="", severity="info", *, source=""):
        self.pushes.append((title, body, severity, source))


class _StubWM:
    def __init__(self) -> None:
        self.opened: list = []

    async def open(self, content, title, **kwargs):
        self.opened.append((content, title))

        class Record:
            widget = content
            app_id = None

        return Record()


class _StubConfig:
    launcher = default_config().launcher
    terminal = default_config().terminal


class _StubDesktop:
    """The smallest object `launch_application` needs: launcher, wm, notify, config, theme."""

    def __init__(self, owner, settings) -> None:  # noqa: ANN001
        self.launcher = RecordingLauncher(owner, settings)
        self.wm = _StubWM()
        self.notify = _StubNotify()
        self.config = _StubConfig()
        self.theme = mock.Mock(capability=None)


class LaunchRouteTest(unittest.IsolatedAsyncioTestCase):
    """The Exec→argv boundary proven at the launcher's door, apart from any window.

    These run against a stub desktop whose launcher records argv without executing (§9: the
    assertion is what argv *would* reach `create_subprocess_exec`, and no `-c`/shell ever
    appears — the standing `test_architecture` exec-safety test remains the second lock).
    """

    async def asyncSetUp(self) -> None:
        from textual.app import App
        from textual.screen import Screen

        class Host(App[None]):
            ENABLE_COMMAND_PALETTE = False

            def get_default_screen(self) -> Screen:
                return Screen()

        self._app = Host()
        self._session = self._app.run_test(size=(80, 24))
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.addAsyncCleanup(self._teardown)

    async def _teardown(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover
            pass

    async def _route(self, entry: DesktopApp) -> _StubDesktop:
        desktop = _StubDesktop(self._app.screen, default_config().launcher)
        record = await launch_application(desktop, entry)
        await self.pilot.pause()
        self._last_record = record
        return desktop

    async def test_exact_argv_reaches_the_launcher(self):
        entry = build_entry(f"{sys.executable} -c pass --flag 'two words'")
        desktop = await self._route(entry)
        self.assertEqual(desktop.launcher.exec_calls, [(sys.executable, "-c", "pass", "--flag", "two words")])

    async def test_program_never_wrapped_in_a_shell(self):
        # The whole point: the parsed Exec becomes argv[0..n] verbatim. No `sh`, no `-c`,
        # no re-interpolated command string reaches the service.
        entry = build_entry("firejail firefox http://x | tee")
        desktop = await self._route(entry)
        argv = desktop.launcher.exec_calls[0]
        self.assertEqual(argv[0], "firejail")  # the program the entry named, not a shell
        self.assertNotIn("sh", argv)
        self.assertNotIn("-c", argv)

    async def test_metacharacters_stay_separate_data_arguments(self):
        entry = build_entry('tool "a;b|c&d" "$HOME" "`id`"')
        desktop = await self._route(entry)
        argv = desktop.launcher.exec_calls[0]
        self.assertEqual(argv, ("tool", "a;b|c&d", "$HOME", "`id`"))

    async def test_no_unresolved_field_codes_reach_the_launcher(self):
        entry = build_entry(f"{sys.executable} --version %f %F %u %U %i")
        desktop = await self._route(entry)
        argv = desktop.launcher.exec_calls[0]
        self.assertTrue(all("%" not in part for part in argv), f"unresolved code: {argv}")

    async def test_terminal_true_reaches_the_terminal_view_argv(self):
        # The routing decision itself: a Terminal=true entry builds the desktop's OWN terminal
        # view around the entry's exact argv — never the capture path, and never `$SHELL`.
        # (The pty spawn fires when the real window mounts; the live suite below proves the
        # vector reaching `launch_pty`.)
        entry = build_entry("htop -d 1", name="Htop", terminal=True)
        desktop = await self._route(entry)
        content, title = desktop.wm.opened[0]
        self.assertIsInstance(content, TerminalView)
        self.assertEqual(content._argv, ("htop", "-d", "1"))
        self.assertEqual(title, "Htop")
        self.assertEqual(desktop.launcher.exec_calls, [])  # NOT the batch/capture path

    # -- §11 P23 item E: the external-terminal wrapper, routed to its intended terminal --------

    async def test_wrapper_entry_runs_the_wrapped_program_in_nhsds_terminal(self):
        """`x-terminal-emulator -e rsetup` (the real rsetup.desktop on this box) is an
        interactive command wearing a GUI label: the wrapped program reaches NHSD's own
        terminal door with NO terminal window open first — the wrapper itself never spawns."""
        entry = build_entry("x-terminal-emulator -e rsetup", name="rsetup")
        desktop = await self._route(entry)
        content, title = desktop.wm.opened[0]
        self.assertIsInstance(content, TerminalView)
        self.assertEqual(content._argv, ("rsetup",))
        self.assertEqual(title, "rsetup")
        self.assertEqual(desktop.launcher.exec_calls, [])  # never the batch/capture path

    async def test_wrapper_options_before_e_are_dropped_with_the_wrapper(self):
        """The wrapper's own configuration arguments configured an emulator that never runs."""
        entry = build_entry("x-terminal-emulator -geometry 80x24 -e rsetup --flag two", name="rsetup2")
        desktop = await self._route(entry)
        content, _ = desktop.wm.opened[0]
        self.assertEqual(content._argv, ("rsetup", "--flag", "two"))

    async def test_wrapper_without_payload_stays_on_the_batch_path(self):
        """`-e` with nothing after it asked for nothing; the bare wrapper name alone is not a
        rewritable request either — the ordinary (visible, honest) launch path stands."""
        for exec_line in ("x-terminal-emulator", "x-terminal-emulator -e",
                          "x-terminal-emulator --name t"):
            with self.subTest(exec_line):
                entry = build_entry(exec_line, name="Bare")
                desktop = await self._route(entry)
                content, _ = desktop.wm.opened[0]
                self.assertNotIsInstance(content, TerminalView)
                self.assertTrue(desktop.launcher.exec_calls, "the batch path ran as before")

    async def test_gui_entries_never_touch_the_wrapper_rule(self):
        """Ordinary applications keep the P16 behaviour exactly: argv[0] must *be* the wrapper
        name — a lookalike prefix, or any other program with an `-e` argument, is untouched."""
        entry = build_entry("x-terminal-emulatorx -e nope", name="Fakeout")
        desktop = await self._route(entry)
        self.assertEqual(desktop.launcher.exec_calls,
                         [("x-terminal-emulatorx", "-e", "nope")])
        entry = build_entry("mytool -e config", name="Mytool")
        desktop = await self._route(entry)
        self.assertEqual(desktop.launcher.exec_calls, [("mytool", "-e", "config")])
        self.assertNotIsInstance(desktop.wm.opened[0][0], TerminalView)

    async def test_non_terminal_opens_the_capture_window(self):
        entry = build_entry(f"{sys.executable} --version", name="Py")
        desktop = await self._route(entry)
        content, title = desktop.wm.opened[0]
        self.assertIsInstance(content, ProcessOutput)
        self.assertIn("Py", title)

    async def test_window_has_no_app_id(self):
        # §3: a launched command is run data, not a registered app — `app_id` stays None.
        entry = build_entry(f"{sys.executable} --version")
        await self._route(entry)
        self.assertIsNone(getattr(self._last_record, "app_id", "sentinel"), "app_id must be None")

    async def test_unlaunchable_entry_notifies_and_opens_nothing(self):
        # An entry whose argv cannot be produced is refused with a notification, not a spawn.
        # The template is a bare `%F` (a whole-argument list code): with no file context the
        # expansion is empty, and an empty vector must never reach the launcher.
        from nhsd.services.applications import FieldCode

        entry = DesktopApp(
            desktop_id="ctx", path=Path("/x/ctx.desktop"), name="Ctx", icon="", glyph="◇",
            categories=(), terminal=False, tokens=((FieldCode.FILES,),),
        )
        desktop = await self._route(entry)
        self.assertEqual(desktop.launcher.exec_calls, [])
        self.assertEqual(desktop.wm.opened, [])
        self.assertTrue(any("cannot be launched" in str(p) for p in desktop.notify.pushes))


class ApplicationsPaletteTest(unittest.IsolatedAsyncioTestCase):
    """The live desktop with an injected `ApplicationService` over a throwaway fixture tree."""

    size = (100, 30)

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="nhsd-p16-live-")
        self.data = Path(self._tmp) / "apps" / "applications"
        self.data.mkdir(parents=True)
        # Host-independence: the service always *also* scans the user's applications directory,
        # so HOME and XDG_DATA_HOME are pinned into the throwaway tree — the suite never reads
        # the machine's real ~/.local/share/applications (deterministic per the phase brief).
        patcher = mock.patch.dict(
            os.environ,
            {
                "HOME": str(Path(self._tmp) / "home"),
                "XDG_DATA_HOME": str(Path(self._tmp) / "xdgdata"),
                "XDG_DATA_DIRS": "",  # unset semantics: defaults, but data_dirs override wins
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name: str, text: str) -> Path:
        path = self.data / name
        path.write_text(text, encoding="utf-8")
        return path

    async def _boot(self) -> NhsdApp:
        app = NhsdApp(default_config())
        service = ApplicationService(data_dirs=[str(Path(self._tmp) / "apps")])
        app.applications_service = service
        self.service = service
        self._session = app.run_test(size=self.size)
        self.app = app
        self.pilot = await self._session.__aenter__()
        await self.pilot.pause()
        self.workspace = self.app.screen
        self.manager = self.workspace.window_manager
        self.addAsyncCleanup(self._teardown)
        return app

    async def _teardown(self) -> None:
        try:
            await self._session.__aexit__(None, None, None)
        except Exception:  # pragma: no cover - cleanup of a torn-down app is best effort
            pass

    async def test_discovered_apps_appear_under_their_own_provider(self):
        self.write(
            "htop.desktop",
            "[Desktop Entry]\nName=Htop\nExec=htop\nTerminal=true\nIcon=htop\n",
        )
        await self._boot()
        await self._wait_scanned()
        hits = await self._provider_hits()
        self.assertTrue(_has(hits, "Htop"), [h.text for h in hits])
        # Separate from first-party: help says "system app", and it is not in the registry list.
        hit = _one(hits, "Htop")
        self.assertIn("system app", hit.help)
        self.assertNotIn("htop", {app_spec.id for app_spec in registry.APPS})

    async def test_palette_lists_both_providers_visibly_separate(self):
        self.write(
            "pyprobe.desktop",
            f"[Desktop Entry]\nName=PyProbe\nExec={sys.executable} --version\n",
        )
        await self._boot()
        await self._wait_scanned()
        palette = await open_palette(self.pilot)
        listing = palette.query_one(OptionList)
        self.assertTrue(
            await wait_until(
                lambda: listing.option_count >= len(registry.APPS) + 1, self.pilot
            ),
            "the discovered app never reached the palette",
        )
        options = "\n".join(palette_options(palette))
        self.assertIn("PyProbe", options)
        self.assertIn("system app", options, "the external marker must distinguish it")

    async def test_selecting_a_discovered_app_opens_an_app_id_none_window(self):
        self.write(
            "pyprobe.desktop",
            f"[Desktop Entry]\nName=ZPyProbe\nExec={sys.executable} --version\n",
        )
        await self._boot()
        await self._wait_scanned()
        # Route through the provider's own launch (no subprocess) by capturing argv.
        recorder = RecordingLauncher(self.workspace, default_config().launcher)
        self.workspace.context.launcher = recorder
        hits = await self._provider_hits()
        hit = _one(hits, "ZPyProbe")
        await hit.command()  # the palette callback
        await self.pilot.pause()
        self.assertEqual(recorder.exec_calls, [(sys.executable, "--version")])
        self.assertEqual(self.manager.count, 1)
        self.assertIsNone(self.manager.active.app_id)

    async def test_empty_discovery_is_a_normal_state(self):
        # A scanned-but-empty tree is a normal desktop, not an error: the provider yields
        # nothing and raises nothing (§11 P16). This is §11 P16's "empty discovery is normal".
        await self._boot()
        await self._wait_scanned()
        self.assertEqual(self.service.apps, ())
        hits = await self._provider_hits()
        self.assertEqual(hits, [])
        # C3 retarget (named): with discovery empty the palette still lists the first-party
        # apps *plus* the shell block — the P16 sentence pinned `== len(APPS)` while the palette
        # was only a launcher; §14's amendment (C3 ruling R1) adds the derived doors, and this
        # pin keeps counting everything the palette actually owns, from live data.
        from nhsd.shell import palette as palette_module

        palette = await open_palette(self.pilot)
        listing = palette.query_one(OptionList)
        expected = len(registry.APPS) + len(
            palette_module.shell_entries(self.workspace.window_manager.workspace_count)
        )
        self.assertTrue(
            await wait_until(lambda: listing.option_count == expected, self.pilot),
            f"the palette showed {listing.option_count}, expected {expected}",
        )

    async def test_garbage_entry_does_not_prevent_boot_or_valid_apps(self):
        self.write("garbage.desktop", "[Desktop Entry]\nName=\x00\x01\nExec=oops'\nno equals here\n")
        self.write("good.desktop", "[Desktop Entry]\nName=GoodApp\nExec=goodapp\n")
        await self._boot()
        await self._wait_scanned()
        self.assertIsInstance(self.workspace.context, DesktopContext)
        hits = await self._provider_hits()
        self.assertTrue(_has(hits, "GoodApp"), [h.text for h in hits])

    async def test_launch_of_a_missing_executable_does_not_crash(self):
        self.write(
            "missing.desktop",
            "[Desktop Entry]\nName=NotInstalled\nExec=nhsd-no-such-app-xyz\n",
        )
        await self._boot()
        await self._wait_scanned()
        hits = await self._provider_hits()
        hit = _one(hits, "NotInstalled")
        await hit.command()  # real launcher path: the program is absent → a FAILED Launch
        await self.pilot.pause()
        self.assertTrue(self.app.is_running, "a missing executable crashed the desktop")
        # The window still opened (capture view); the launcher reports the failure in the log.
        self.assertEqual(self.manager.count, 1)
        launch = self.workspace.context.launcher.launches[-1]
        self.assertIs(launch.state, ProcessState.FAILED)

    async def test_terminal_true_reaches_launch_pty_with_exact_argv(self):
        # The live half of the Terminal=true contract: the discovered entry opens a *terminal
        # window* (not the capture view), and the argv that reaches `launch_pty` is the entry's
        # own vector — the shell default is never substituted. A recording launcher stands in
        # so no pty is spawned.
        self.write(
            "tty.desktop",
            f"[Desktop Entry]\nName=ZTty\nExec={sys.executable} --version\nTerminal=true\n",
        )
        await self._boot()
        await self._wait_scanned()
        recorder = RecordingLauncher(self.workspace, default_config().launcher)
        self.workspace.context.launcher = recorder  # create_with_argv captures *this* launcher
        hits = await self._provider_hits()
        hit = _one(hits, "ZTty")
        await hit.command()
        await self.pilot.pause()  # the window mounts; the view's spawn task lands
        await self.pilot.pause()
        self.assertEqual(recorder.pty_calls, [(sys.executable, "--version")])
        self.assertEqual(recorder.exec_calls, [])  # not the capture path
        self.assertEqual(self.manager.count, 1)
        self.assertIsInstance(self.manager.active.content, TerminalView)
        self.assertIsNone(self.manager.active.app_id)

    async def test_no_rescan_on_every_keystroke(self):
        self.write("htop.desktop", "[Desktop Entry]\nName=Htop\nExec=htop\n")
        await self._boot()
        await self._wait_scanned()
        with mock.patch.object(
            self.workspace.applications, "refresh", wraps=self.workspace.applications.refresh
        ) as spy:
            palette = await open_palette(self.pilot, "h", "t", "o", "p")
            listing = palette.query_one(OptionList)
            await wait_until(lambda: listing.option_count >= 1, self.pilot)
            await self.pilot.press("escape")
        spy.assert_not_called(), "searching the palette rescanned the filesystem (§8)"

    async def test_stale_removed_entry_fails_gracefully_at_launch(self):
        # Simulate a discovered entry whose binary is gone by launch time: the real launcher's
        # `create_subprocess_exec` raises FileNotFoundError, which settles as a FAILED Launch —
        # the window opens, the desktop survives, nothing hangs.
        self.write(
            "stale.desktop",
            "[Desktop Entry]\nName=ZStale\nExec=nhsd-definitely-absent-xyz\n",
        )
        await self._boot()
        await self._wait_scanned()
        hits = await self._provider_hits()
        hit = _one(hits, "ZStale")
        await hit.command()
        await self.pilot.pause()
        self.assertTrue(self.app.is_running)
        self.assertIs(self.workspace.context.launcher.launches[-1].state, ProcessState.FAILED)

    async def test_bounded_warnings_headless(self):
        # The exact bounded count the PTY run cannot measure from a repaint stream: two broken
        # files yield three distinct warnings, surfaced once each through the notification
        # service, and a repeated scan of the same broken files says nothing new (§8: the
        # warning ledger dedups; §6: every failure is reported, none is hidden).
        (self.data / "garbage.desktop").write_bytes(
            b"[Desktop Entry]\nName=\xff\xfe broken\n"
        )
        self.write(
            "badquote.desktop",
            "[Desktop Entry]\nName=BadQuote\nExec=oops 'unclosed\nstray line\n",
        )
        self.write("good.desktop", "[Desktop Entry]\nName=GoodApp\nExec=goodapp\n")
        await self._boot()
        notes = self.workspace.notify_service
        self.assertTrue(
            await wait_until(
                lambda: len([n for n in notes.history if n.source == "applications"]) == 3,
                self.pilot,
            ),
            f"applications warnings: {[n.body for n in notes.history if n.source == 'applications']}",
        )
        bodies = [n.body for n in notes.history if n.source == "applications"]
        self.assertEqual(len(set(bodies)), 3, "the same warning was pushed twice")
        # A second scan of the identical broken files adds nothing new (dedup ledger).
        self.service.refresh()
        self.assertEqual(self.service.drain_warnings(), [])
        self.assertIsInstance(self.workspace.context, DesktopContext)

    # -- helpers --------------------------------------------------------------------

    async def _wait_scanned(self) -> None:
        self.assertTrue(
            await wait_until(lambda: self.service.scanned, self.pilot),
            "the background desktop-entry scan never finished",
        )

    async def _provider_hits(self):
        provider = ApplicationsCommandProvider(self.workspace, None)
        hits: list = []
        async for hit in provider.discover():
            hits.append(hit)
        return hits


class ProviderRegistrationTest(unittest.TestCase):
    """§11 P16 keeps the app-level provider set at first-party only (§3's pin).

    C3 retarget (named, ruling R1/R8): `NhsdApp.COMMANDS` is asserted EXACTLY as before — the
    app-level launcher pin is unchanged. What moves is the *screen* pin: `WorkspaceScreen.COMMANDS`
    was `== {ApplicationsCommandProvider}` while §14 still read "palette = launcher"; with the
    amendment the workspace registers the shell and context providers beside it, and the pin
    grows to the exact three — no silent fourth may join, and the old one must not leave."""

    def test_app_level_commands_are_unchanged(self):
        self.assertEqual(NhsdApp.COMMANDS, {registry.AppCommandProvider})

    def test_discovered_provider_is_screen_level(self):
        from nhsd.shell.palette import ContextActionProvider, ShellActionProvider
        from nhsd.shell.workspace import WorkspaceScreen

        self.assertEqual(
            WorkspaceScreen.COMMANDS,
            {ApplicationsCommandProvider, ShellActionProvider, ContextActionProvider},
        )


if __name__ == "__main__":
    unittest.main()
