"""The desktop screen (§4: shell/workspace.py).

Owns five things and nothing else: the strips (panel above, taskbar below), the `WindowLayer` the
windows live in, the *broker* role — messages from windows and taskbar buttons become
`WindowManager` calls here, so widgets never talk to each other (§1) — the services, which live on
the screen because a `textual.signal` needs a mounted DOMNode owner (§0, P1 addendum), and the
`DesktopContext` (§3) that is the only view of the desktop any application gets.

It does not know which apps exist. P2 had an id→record map and an if-chain that built each view by
hand; P3 replaced both with `apps/registry.py`, so this file reaches the apps layer through registry
*data* only — `DesktopContext.open_app` for launching, and since the post-P23 enhancement the
`APPS` tuple handed to `widgets/startmenu.group_apps` for the Start menu's rows and to
`widgets/tiles.tile_entries` for the desktop grid's — and never names an
application. P7 keeps that rule while
adding the things P7 owns: workspaces (mount the current subset, §4), the session file (restore at
start, save on change and on quit, §11), and the desktop shutdown path (§5: one exit, the guard
dialog is a veto of that same action, never a second mechanism). P8 grows the shutdown path with
the session menu — restart and machine power actions behind one door, argv executed by nobody but
the launcher and refusals printed as commands (§11 P8) — which is why the machine verbs live on
this screen too: they are the same lifecycle, asked by the same key.

Lifecycle is four generic body questions, asked by duck-typing the same way P6 asks
`close_requested()` and P4 asks `initial_focus()`: `save_state()` and `load_state(dict)` for the
session, `on_app_close()` for real close (as opposed to a workspace switch's unmount), and the P6
guard. The shell never names an app to ask any of them.

The P0 placeholder body and the P1 demo window are gone: P2 put real applications in their place
and `ctrl+o` was the scaffolding that held them up (§11).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Optional

from textual.screen import Screen
from textual.timer import Timer

from nhsd.apps import registry
from nhsd.apps.registry import ApplicationsCommandProvider
from nhsd.services.applications import ApplicationService
from nhsd.services.config import ConfigService, LoadedConfig
from nhsd.services.files import FileService
from nhsd.services.launcher import (
    HandoffUnavailable,
    LauncherService,
    ProcessState,
    power_argv,
)
from nhsd.services.notify import NotifyService, Notification, Severity
from nhsd.services.session import SCHEMA_VERSION, SessionService
from nhsd.services.system import SystemService
from nhsd.services.theme import ThemeService
from nhsd.settings import Config, tile_shortcuts
from nhsd.shell import actions, keymap, palette
from nhsd.shell.context import DesktopContext
from nhsd.shell.panel import DesktopPanel, SessionButton
from nhsd.shell.taskbar import (
    StartButton,
    Taskbar,
    TrayButton,
    WindowButton,
    WorkspaceSwitcher,
)
from nhsd.util.i18n import _
from nhsd.widgets.dialog import ChoiceScreen, ConfirmScreen, PromptScreen
# C4 (2026-12-09): `widgets/keyhelp.py` is gone, and with it the last reason this file imported an
# overlay lazily. The desktop's key sheet is now the registry's `help` app, reached through
# `DesktopContext.open_app` like every other application, so nothing here names it (the generated
# rails carry the chord, and `test_architecture.py` keeps this file app-blind).
from nhsd.widgets.notifications import NotificationHistoryScreen
from nhsd.widgets.process import ProcessOutput
from nhsd.widgets.startmenu import StartMenuScreen, group_apps
from nhsd.widgets.tiles import DesktopTiles, tile_entries
from nhsd.wm.geometry import FLOATING, TILED
from nhsd.wm.manager import WindowManager
from nhsd.wm.record import WindowRecord, WindowState
from nhsd.wm.select import drop_vanished_selection, release_dead_capture
from nhsd.wm.window import WindowLayer

if TYPE_CHECKING:  # pragma: no cover - typing only
    from contextlib import AbstractContextManager

    from nhsd.services.session import LoadedSession

LOG = logging.getLogger("nhsd.shell")

#: §11 P7: "write-on-change". Window changes are marked dirty and land in the file after this
#: debounce — a single burst of writes for a drag or a multi-window restore, not one per publish.
#: A one-shot timer fed by signals is not a polling loop (§8's distinction holds).
SESSION_SAVE_SECONDS = 2.0

#: §11 P8: what the session menu offers, in order. The first option is the affirmative
#: (`enter` picks it, `ChoiceScreen`'s convention): *restarting the desktop* is §7's "recover a
#: wedged UI without killing the SSH session" and touches no machine state — the rest are the
#: host's own actions, argv built by `launcher.POWER_ACTIONS` alone, each confirmed *naming the
#: machine* before anything is sent (§7's explicit requirement; §9's elevation ban).
SESSION_CHOICES: tuple[tuple[str, str, str], ...] = (
    ("restart", "r", _("Restart the desktop")),
    ("suspend", "s", _("Suspend the machine")),
    ("reboot", "b", _("Reboot the machine")),
    ("poweroff", "p", _("Power off the machine")),
)

#: How long to hold a power launch's outcome for the notification (§8: bounded wait, the
#: launcher's own report still covers a child that settles later).
POWER_SETTLE_SECONDS = 5.0


def _choice_label(value: str) -> str:
    """The menu's own wording for one choice id, reused in notifications so the toast and the
    dialog that produced it say the same thing."""
    return next((text for val, _key, text in SESSION_CHOICES if val == value), value)


def power_confirmation_text(action: str, hostname: str) -> tuple[str, str]:
    """The exact title and question for one machine action — §7: the dialog names the machine.

    Pure and module-level so a headless test can read the *words* a user is shown before any
    argv runs; the hostname arrives already stripped by `SystemService` and `ConfirmScreen`
    escapes for display (§9), so this text is data all the way down.
    """
    host = hostname or _("this host")
    if action == "suspend":
        return (
            _("Suspend {host}?").format(host=host),
            _(
                "{host} sleeps, and this desktop pauses right along with it — nothing is "
                "lost. nhsd sends the request and answers for nothing: polkit decides, and a "
                "refusal prints the exact command for you to run yourself."
            ).format(host=host),
        )
    if action == "reboot":
        return (
            _("Reboot {host}?").format(host=host),
            _(
                "{host} restarts: this SSH session and every window on it end with it. "
                "nhsd never elevates — if polkit refuses, the exact command is printed for you."
            ).format(host=host),
        )
    return (
        _("Power off {host}?").format(host=host),
        _(
            "{host} powers off: this SSH session and every window on it end with it. "
            "nhsd never elevates — if polkit refuses, the exact command is printed for you."
        ).format(host=host),
    )


class ToastHistory:
    """The one seam between a popup on screen and an entry in the tray's history (POLISH-1 item 3).

    The owner's rule (2026-12-31): *a toast the user sees is a notification the tray keeps* — the
    bounded in-memory list `services/notify.py` already holds, cleared by a restart and by the
    panel's `c`, both already ruled. The desktop had two display routes. `NotifyService.push`
    recorded and then painted, through `WorkspaceScreen._bridge_notification`; `App.notify` painted
    and forgot — the config-warning loop in `app.py` (which is what a broken theme in
    `config.json` reaches: measured 2026-12-31, the popup shows and the history stays empty), every
    app's no-context fallback, and Textual's own notices. This mixin closes the second route at the
    single door every popup passes through, so no call site is patched and none can be forgotten.

    Three measured facts hold the design up (all on this tree, 2026-12-31):

    * `App.notify` is the framework's only entry — 8.2.8's `Widget.notify` delegates here
      (`widget.py:4929-4936`) — so overriding it catches every popup nhsd or Textual raises.
    * The record goes through `NotifyService.record`, not `push`: the user is already looking at the
      popup, and `push` would ask the bridge to paint it a second time.
    * `NhsdApp.on_mount` runs while `WorkspaceScreen` is already on `screen_stack` (its
      `notify_service` is built in `__init__`), but *before* the screen's own mount sets
      `DesktopContext` — hence the two-step lookup in `_toast_history`, which lets the
      broken-theme warning be recorded where it is painted instead of needing a queue to carry it
      across the mount boundary.

    Nothing here persists across a restart, adds a binding, plays a sound or invents a config field
    (all four are out of the ruling), and no line of `app.py` was needed to install it: the file is
    pinned at 210 (§2's god-object guard), so the seam lives beside the bridge that paints it and
    `NhsdApp` simply puts it first in its bases.
    """

    def notify(
        self,
        message: str,
        *,
        title: str = "",
        severity: str = "information",
        timeout: "Optional[float]" = None,
        markup: bool = True,
    ) -> None:
        """Show the popup **and** keep it — the rule, at the door both routes already use.

        The signature is 8.2.8's `App.notify`'s (`message` positional, the rest keyword-only), so
        every existing call site lands here unchanged and keeps the timeout and markup it asked
        for; only the recording is new. `source="toast"` names the route, the way `"launcher"` and
        `"keymap"` name theirs.
        """
        self.display_toast(
            message, title=title, severity=severity, timeout=timeout, markup=markup
        )
        service = self._toast_history()
        if service is None:  # no desktop on the stack at all: paint, as before this chunk
            return
        service.record(title, message, severity, source="toast")

    def display_toast(
        self,
        message: str,
        *,
        title: str = "",
        severity: str = "information",
        timeout: "Optional[float]" = None,
        markup: bool = True,
    ) -> None:
        """Paint a popup and record nothing. The tray bridge's door, never an application's.

        `_bridge_notification` is the display half of a `push` that already made its own history
        entry; calling `notify` from there would record the same fact twice.
        """
        super().notify(
            message, title=title, severity=severity, timeout=timeout, markup=markup
        )

    def _toast_history(self) -> "Optional[NotifyService]":
        """The desktop's history service, as early in the boot as it exists.

        `DesktopContext` is §3's sanctioned hand and answers first. The screen's own field is the
        fallback for the window between the two mounts that `app.py`'s config warnings land in:
        `WorkspaceScreen.__init__` builds the service, so it is readable the moment the screen is
        on the stack, and publishing to it before it mounts is inert (8.2.8 `Signal.publish`
        returns when nothing has subscribed yet) while the taskbar's unread count is re-synced from
        the screen's own `on_mount` regardless.
        """
        context = DesktopContext.for_app(self)
        if context is not None:
            return context.notify
        for screen in getattr(self, "screen_stack", ()):
            service = getattr(screen, "notify_service", None)
            if isinstance(service, NotifyService):
                return service
        return None


class WorkspaceScreen(Screen):
    DEFAULT_CSS = """
    WorkspaceScreen {
        background: $surface;
    }
    WorkspaceScreen > WindowLayer {
        width: 1fr;
        height: 1fr;
    }
    """

    # §11 P16 + C3: the palette's screen-level providers, registered *here* — the app-level pin
    # is untouched (`NhsdApp.COMMANDS` stays the registry's single first-party provider, §3's pin
    # and R8 of the C3 rulings; the standing palette tests assert exactly that).
    # * `ApplicationsCommandProvider` — discovered `.desktop` entries (§11 P16).
    # * `ShellActionProvider` — every desktop-wide action, derived from `shell/actions.py`
    #   (C3 ruling A; §14's "palette = app launcher only" amended by the C3 R1 ruling row in
    #   `architecture/README.md`).
    # * `ContextActionProvider` — the focused window's own actions via the `palette_actions()`
    #   duck hook (C3 ruling B; R2's capture-at-discovery discipline lives in `shell/palette.py`).
    COMMANDS = {
        ApplicationsCommandProvider,
        palette.ShellActionProvider,
        palette.ContextActionProvider,
    }

    # C1 (keybind rethink, 2026-12-08): the desktop-wide keys live in `shell/actions.py` — one
    # registry of (id, action, label, key, category, scope, priority, target) entries. The list
    # below is GENERATED from it; C1 proved the generation equals the hand-written list it
    # replaced entry for entry, and C2's owner rulings then MOVED keys through that one place
    # (rails down to `ctrl+t`, alt-digits gone, `ctrl+b` freed — the named delta lives in
    # `tests/test_actions.py`, golden list included). The §0 P6 / P7 / P8 / P13 / P15 /
    # P20 / post-release measurement notes travel with the data in that file.
    # `question_mark` is now one of those generated rails (`open_app('help')`, C4 ruling R1) and the
    # help sheet's own table is `shell/actions.py:table()` — the derivation the retired
    # `widgets/keyhelp.py` owned, moved onto this registry (R3). §1's rule is unchanged — the shell
    # owns the global keys, and it owns them through this registry; `shell/keymap.py` validates any
    # `keys.map` override before it reaches Textual.
    #
    # The app-open rails are the §3 two-places rule made mechanical: their *keys* arrive from
    # `registry.APPS` (each app's `AppSpec.key` — since C2 R1 only `terminal` carried one, and
    # since C4 R1 `help` carries the `question_mark` the retired overlay used),
    # spliced at the position the hand-written list carried them, and their labels/ids from the
    # registry entries — `tests/test_registry.py` pins both directions.
    BINDINGS = [
        *actions.to_bindings(actions.GLOBAL_HEAD),
        *(
            actions.app_open_binding(app.id, app.key)
            for app in registry.APPS
            if app.key
        ),
        *actions.to_bindings(actions.GLOBAL_TAIL),
    ]

    def __init__(
        self,
        config: Config,
        *,
        debug: bool = False,
        config_source: str = "",
        config_service: Optional[ConfigService] = None,
        session_service: Optional[SessionService] = None,
        applications: Optional[ApplicationService] = None,
    ) -> None:
        super().__init__()
        self._config = config
        self._debug = debug
        self._config_source = config_source
        # P6: the running desktop saves settings through the service that loaded them (§6). The
        # launch path hands in the one `main()` built (it owns `--config`); a screen built straight
        # from a bare `Config` — every UI test, and any future caller — gets a service bound to the
        # §6 XDG locations instead of a settings app that could not persist. The service must then
        # save *this* config, not its own untouched default: one source of truth (§6).
        self.config_service = config_service
        if self.config_service is None:
            self.config_service = ConfigService()
            self.config_service.loaded = LoadedConfig(config=config)
        # P7: the session service is handed in by `main()` and is *absent* when it is not — tests
        # and embedders do not read or write the user's `~/.local/state/nhsd` by accident. No
        # service means no restore and no save: the desktop starts clean every time, which is the
        # honest default for anything that did not ask for a session.
        self.session_service = session_service
        # §11 P16: the same convention for `.desktop` discovery — `main()` builds the service, a
        # screen without one never reads a host directory, and the Applications provider simply
        # has no hits. Absence is the tested default; discovery is the launched desktop's state.
        self.applications = applications
        # The theme service owns no Signal and touches no widget (§5): pure data answers to the
        # shell's questions, and the shell is what registers and applies the result.
        self.theme_service = ThemeService(config.theme)
        self._clock: Optional[Timer] = None
        self._sweep: Optional[Timer] = None
        self._manager: Optional[WindowManager] = None
        self._session_save_timer: Optional[Timer] = None
        self._resize_active = False
        # §11 P20: the edge the "tiling is over capacity" notice fires on (see `_watch_tiling`).
        self._tiling_blocked = False
        self._restoring = False
        self._samples = 0
        # Counted, not read off the wall clock: the clock tests must be able to assert that ticking
        # started and that it stops behind the too-small screen without sleeping through a second (§8).
        self.ticks = 0
        # Built in `on_mount`, because both halves of it need a mounted screen: the services own Signals
        # and the window manager wraps the layer (§0 P1 addendum). `DesktopContext.for_app` reads this
        # attribute, which is how the palette finds the desktop it was opened from.
        self.context: Optional[DesktopContext] = None

        # Services. `owner=self` is the 8.2.8 Signal requirement, not a design preference: publish()
        # reads is_attached/_pruning off the owner, so a plain object cannot own one (§0 addendum).
        self.notify_service = NotifyService(self, config.notify)
        self.launcher = LauncherService(
            self, config.launcher, notify=self.notify_service, handoff=self._terminal_handoff
        )
        self.system = SystemService(self, config.system)
        self.files = FileService(config.files)

    def _terminal_handoff(self) -> "AbstractContextManager[object]":
        """The 5a gate: Textual's own terminal suspend, guarded by what the driver can do (§11 P5).

        `Driver.can_suspend` is the honest answer to "is there a real terminal to give up":
        `LinuxDriver` says yes, `HeadlessDriver` (tests) and the web drivers say no. The check
        happens here because entering `App.suspend()` without one would either raise
        `SuspendNotSupported` out of the app or — if `_driver` is still None — become a no-op
        `with` block that runs the program *on top of* an application-mode terminal, which is
        precisely the corruption §5 forbids (see §0 P5 addendum for the measured facts).

        The service gets this as an opaque callable and imports nothing from the UI layer (§2).
        Since P7 the desktop itself no longer opens this door: `apps/terminal` is an embedded
        window, and `run_interactive` is service machinery nothing in the shell reaches for.
        """
        driver = getattr(self.app, "_driver", None)  # textual 8.2.8 exposes no public accessor
        if driver is None or not driver.can_suspend:
            raise HandoffUnavailable(
                _("this terminal cannot be suspended (run nhsd on a real tty)")
            )
        return self.app.suspend()

    # -- surface -------------------------------------------------------------------

    @property
    def config(self) -> Config:
        return self._config

    @property
    def config_source(self) -> str:
        return self._config_source

    @property
    def window_manager(self) -> WindowManager:
        """Raises if asked before mount — there is no such thing as a half-built manager."""
        if self._manager is None:
            raise RuntimeError("WorkspaceScreen is not mounted yet")
        return self._manager

    @property
    def samples(self) -> int:
        """How many system sweeps have run. Tests assert on this rather than on wall-clock time."""
        return self._samples

    def compose(self):
        shell = self._config.shell
        yield DesktopPanel(
            show_hostname=shell.show_hostname,
            show_terminal_info=shell.show_terminal_info,
            show_metrics=shell.show_metrics,
        )
        # Post-P23 enhancement: the compact desktop tiles live *inside* the window layer, as
        # its first child, so every window stacks above them in §4's DOM-order z stack. The
        # grid's rows are registry data (§3) plus the settings' folder shortcuts — this file
        # hands over the two lists and never names an application or a path itself.
        yield WindowLayer(
            DesktopTiles(tile_entries(registry.APPS, tile_shortcuts()), id="desktop-tiles"),
            id="window-layer",
        )
        # Post-P23 enhancement: the clock moved with `shell.show_clock` to the taskbar's right
        # end; the panel no longer paints a time. The workspace switcher is always composed and
        # `workspace.show_switcher` gates its visibility (2026-12-01), so the settings section
        # object — the live one, §6 — travels with the strip.
        yield Taskbar(show_clock=shell.show_clock, workspace_settings=self._config.workspace)

    # -- wiring --------------------------------------------------------------------

    def on_mount(self) -> None:
        # C1 keymap plumbing + C2 R7 validation: the persisted remaps (`keys.map`, action id ->
        # key) reach Textual's binding machinery once, here, through the ids `shell/actions.py`
        # put on the generated bindings (the fixed safety set carries none, so it cannot be
        # remapped — by design). Before `set_keymap`, `shell/keymap.py` answers the semantic
        # questions the schema leaves open — unknown id, unparseable key, wire safety, the fixed
        # set, framework-widget collisions — and every refusal is a loud named note while the
        # desktop carries on with its default keys (§6). The shipped default is an empty dict,
        # so an untouched config costs nothing.
        accepted, keymap_notes = keymap.load_keymap(self._config.keys.map)
        self.app.set_keymap(accepted)
        for note in keymap_notes:
            LOG.warning("%s", note)
            self.notify_service.push(_("Keymap"), note, "warning", source="keymap")
        self._manager = WindowManager(
            self.query_one(WindowLayer),
            workspaces=self._config.shell.workspaces,
            layout=self._config.shell.layout,  # §11 P20: `shell.layout`, the mode a workspace boots in
        )
        # §5/§6: the config service owns the change Signal but needs a mounted DOMNode to own it —
        # the screen hands itself in, once, and every later consumer subscribes to `config.changed`.
        self.config_service.attach_owner(self)
        if self.config_service.changed is not None:
            self.config_service.changed.subscribe(self, self._on_config_changed)
        self.context = DesktopContext(
            app=self.app,
            config=self._config,
            config_service=self.config_service,
            theme=self.theme_service,
            wm=self._manager,
            launcher=self.launcher,
            system=self.system,
            files=self.files,
            notify=self.notify_service,
            applications=self.applications,
        )
        self._manager.windows_changed.subscribe(self, self._windows_changed)
        self.notify_service.notifications_changed.subscribe(self, self._bridge_notification)
        self._apply_theme()
        self._refresh_strips()
        # Layout refactor: the hint line is the panel's right section now — the config source and
        # debug flag are top-bar business, not strip business (§2).
        self.query_one(DesktopPanel).set_context(
            source=self._config_source or None, debug=self._debug)
        self._start_clock()
        self._start_sweep()
        self._sync_taskbar()
        self._restore_session()
        self._start_applications_scan()

    def on_unmount(self) -> None:
        """No timer, no subscription, no child process and no unsaved session may outlive the
        desktop (§7, §11 P2 + P7 gates)."""
        # Dropped before anything else so a palette command that was already queued cannot open a
        # window into a desktop that is being taken apart (§3).
        self.context = None
        if self._session_save_timer is not None:
            # `Timer.stop()` cancels the task *without* invoking the callback — dropping a
            # scheduled write here would be a quit that silently loses the last burst. So: stop
            # the timer, and run its save synchronously, before the session save below reads the
            # WM (the order makes the pending write land even if exit arrives mid-burst).
            self._session_save_timer.stop()
            self._session_save_timer = None
            self._save_session()
        if self._manager is not None:
            self._manager.windows_changed.unsubscribe(self)
        self.notify_service.notifications_changed.unsubscribe(self)
        if self.config_service.changed is not None:
            self.config_service.changed.unsubscribe(self)
        for timer in (self._clock, self._sweep):
            if timer is not None:
                timer.stop()
        self._clock = None
        self._sweep = None
        # P7: the session file is the answer to "what survives quitting", so it is written here,
        # on the *one* teardown path every quit route reaches (§5: sync on exit, small JSON).
        self._save_session()
        # Synchronous because `on_unmount` cannot await; the loop still runs long enough for asyncio's
        # child watcher to reap what we just signalled.
        self.launcher.shutdown_now()

    def _windows_changed(self, manager: WindowManager) -> None:
        """Signal callback: one refresh for every model change, never per widget (§8)."""
        self._sync_taskbar()
        self._watch_tiling(manager)
        if not self._restoring:
            self._mark_session_dirty()

    def _tiling_notice(self, sentence: str) -> None:
        """Name the arithmetic behind a tiling refusal — both numbers, never a silent no-op (§6).

        §11 P23 closes the word-order limit `architecture/21` recorded here: the notice is one
        whole msgid per case (the callers pass the translated sentence), not a template with a
        translated reason fragment composed into its slot. The numbers stay data slots.
        """
        if self._manager is None:
            return
        wanted, fits = self._manager.tiling_fit()
        min_cols, min_rows = self._manager.tile_floor()
        self.notify_service.push(
            _("Tiling"),
            sentence.format(fits=fits, cols=min_cols, rows=min_rows, wanted=wanted),
            Severity.WARNING,
            source="tiling",
        )

    def _watch_tiling(self, manager: WindowManager) -> None:
        """§11 P20: say once, not per event, when a tiled workspace no longer fits its layer.

        Edge-triggered on purpose. Opening the window that tips a workspace over `grid_capacity` is
        the refusal's one case the user did *not* ask for, and the model has already done the only
        legal thing (moved nothing). A repeat over the same state would be a toast per keystroke.
        """
        blocked = manager.is_tiled() and not manager.tiling_possible()
        if blocked == self._tiling_blocked:
            return
        self._tiling_blocked = blocked
        if blocked:
            self._tiling_notice(
                _(
                    "tiling is over capacity: this desktop tiles {fits} windows at the "
                    "{cols}×{rows} minimum and {wanted} are visible. Close or minimise one, "
                    "or grow the terminal — the grid applies itself on the next change. "
                    "Nothing was moved"
                )
            )

    def _sync_taskbar(self) -> None:
        if self._manager is None:
            return
        taskbar = self.query_one(Taskbar)
        current = self._manager.workspace
        # §11 P7: the taskbar shows the *active workspace's* windows. The model keeps all of them
        # (the WM is the authority); only the strip is workspace-filtered.
        visible = tuple(r for r in self._manager.records if r.workspace == current)
        taskbar.sync_windows(visible, getattr(self._manager.active, "id", None))
        # Layout refactor: the `ws n/m` marker rides the panel's hint line now (§2).
        self.query_one(DesktopPanel).set_workspace(current, self._manager.workspace_count)
        # Post-P23 enhancement (2026-12-01): the taskbar's switcher gets the same pair the panel
        # marker reads — one hand, one sync, the widget diffing labels and colours itself (§8).
        taskbar.sync_workspaces(current, self._manager.workspace_count)
        self._sync_tray(taskbar)

    def _sync_tray(self, taskbar: "Optional[Taskbar]" = None) -> None:
        """Hand the service's unread count to the strip (event-driven only — §8, and §11 P13's
        "no new interval for the tray"). Called from the notify signal and from start-up; the
        count itself is the service's, never a second tally kept here."""
        if taskbar is None:
            taskbar = self.query_one_optional(Taskbar)
            if taskbar is None:
                return  # pre-compose (the signal can land during the screen's own mount turn)
        taskbar.set_unread(self.notify_service.unread_count)

    def _bridge_notification(self, note: "Optional[Notification]") -> None:
        """§5: the service holds the history, the shell is what makes it visible.

        P13: a `None` payload is a *state-only* change (mark-read / clear) — the tray repaints,
        and nothing is toasted, because "3 notifications became read" is not a notification.
        POLISH-1 item 3 added a second `None` case: `NotifyService.record`, a popup
        `ToastHistory.notify` has already painted.

        The paint goes through `ToastHistory.display_toast`, NOT `notify`: this entry is in the
        history already (that is what `push` means), and `notify` would record it a second time.
        """
        self._sync_tray()
        if note is None:
            return
        severity = {
            Severity.INFO: "information",
            Severity.WARNING: "warning",
            Severity.ERROR: "error",
        }[note.severity]
        # markup=False: titles and bodies carry paths and argv, which may contain "[" (§9).
        self.app.display_toast(
            note.body or note.title,
            title=note.title or "nhsd",
            severity=severity,
            markup=False,
            timeout=6.0 if note.severity is Severity.INFO else 10.0,
        )

    # -- live configuration (§6, §11 P6: consumers react, nobody polls the filesystem) ----

    def _on_config_changed(self, config: Config) -> None:
        """One subscriber, one fan-out: re-arm what has an arm to re-apply, and repaint the theme.

        Settings the settings app tags "restart" or "new window" deliberately do *not* get chased
        here — a half-trusted hot-apply is worse than an honest label. Re-applying the theme,
        re-arming the two desktop timers, resizing the workspace set and re-seeding the boot layout
        cover everything §6 names as live.
        """
        self._rearm_clock()
        self._rearm_sweep()
        self._apply_theme()
        if self._manager is not None:
            self._manager.set_workspace_count(self._config.shell.workspaces)
            # §11 P20: `shell.layout` is the mode a workspace *boots* in, so a change follows the
            # workspaces nobody toggled and leaves a hand-tiled one alone, because a settings edit
            # must not quietly undo something the user did with the keyboard.
            self._manager.set_default_layout(self._config.shell.layout)
            # Post-P23 enhancement (2026-12-01): the taskbar switcher reads `workspace.*` straight
            # off the live section, so one strip sync after a config change lands the visibility
            # gate, the recolours and a grown/shrunk entry count — all LIVE, no restart, and the
            # widget diffs what actually changed before writing anything (§8). `set_workspace_count`
            # already publishes when the count moved; this covers the settings that moved without
            # touching the window model.
            self._sync_taskbar()

    def _apply_theme(self) -> None:
        """Register discovered themes and switch to the selected one — live (§11 P6)."""
        service = self.theme_service
        app = self.app
        # §5's split: the service builds `Theme` *data*; only here does anything touch the app.
        for theme in service.build_all().values():
            app.register_theme(theme)
        definition, resolve_warnings = service.resolve(self._config.theme.name)
        for problem in service.drain_warnings() + resolve_warnings:
            # Report through the notification service (§5): a bad user theme must be *said*, not
            # merely worked around silently (§6: never fail on a bad file — but never hide it).
            # `problem` is service-composed text (paths/notes), inserted as data, never marked.
            self.notify_service.push(_("Theme"), problem, Severity.WARNING, source="theme")
        if definition is not None and definition.name in app.available_themes:
            app.theme = definition.name

    # -- session persistence (§5, §11 P7) ------------------------------------------------

    def _restore_session(self) -> None:
        """Boot-time load: sync read of a small file (§5), then the windows open as a task (§8)."""
        if self.session_service is None:
            return
        loaded = self.session_service.load()
        for problem in loaded.warnings:
            # §6's rule for state files too: a broken session says so and the desktop starts.
            # `problem` is service-composed diagnostic text (paths, reprs of file data), never
            # a fixed UI string, so it is inserted as data and not marked.
            self.notify_service.push(_("Session"), problem, Severity.WARNING, source="session")
        if not loaded.windows:
            return
        # Not a worker: this is called from `on_mount` itself, and a worker scheduled *during*
        # mount has been observed (real-pty, §0 P7 addendum) to start before the screen's own
        # message processing is in a state that can support it. The coroutine drives itself with
        # awaits, so a plain loop task is both simpler and race-free; `_restoring` keeps the
        # autosave quiescent across it exactly as the worker did.
        asyncio.get_running_loop().create_task(self._restore_windows(loaded))

    async def _restore_windows(self, loaded: "LoadedSession") -> None:
        """Open every remembered window, then re-apply the desktop around them (§11 P7).

        The order is deliberate: entries come in the file's order — which is the WM's z-order —
        each opened through the *same* registry door a palette opening uses, so an app id that no
        longer resolves is skipped by `DesktopContext.open_app` with its own warning (§6's stale
        rule: the app may return in a later version). Geometry, workspace assignment, and
        minimise/maximise state are then applied through the window manager's single doors, never
        around them, and the saved workspace is shown last, with its remembered focus.
        """
        if self._manager is None or self.context is None:
            return  # pragma: no cover - the desktop was torn down mid-boot
        self._restoring = True
        try:
            manager = self._manager
            count = max(1, manager.workspace_count)
            # §11 P20 first, before a single window opens: an entry that arrives on a workspace
            # already in tiled mode is laid out by the same `open` path any window uses, so applying
            # the modes here means the restored desktop is tiled from the first window rather than
            # re-arranged under one window at a time. Out-of-range indexes are clamped like the
            # workspace field already is, and an unknown mode never reached this code at all —
            # `services/session.py` answered it with a warning and `floating` (§6).
            for saved in loaded.layouts:
                index = min(max(0, saved.workspace), count - 1)
                manager.set_layout(saved.mode, index)
                if saved.columns is not None:
                    manager.set_layout_columns(saved.columns, index)
            for entry in loaded.windows:
                if self.context is None:
                    return  # desktop torn down mid-restore; nothing left to open into
                if entry.app_state.get("dirty") and "text" not in entry.app_state:
                    # §11 P7, the other side of the quit veto: this window's unsaved changes did
                    # not fit the session file. Restoring it from disk would present old bytes as
                    # the user's work — the honest answer is to skip it and say so loudly.
                    self.notify_service.push(
                        _("Session"),
                        _(
                            "{app}: unsaved changes from the previous session were too "
                            "large to keep; the window was not restored"
                        ).format(app=entry.app_id),
                        Severity.WARNING,
                        source="session",
                    )
                    continue
                record = await self._restore_one(entry)
                if record is None:
                    continue
                workspace = min(max(0, entry.workspace), count - 1)
                if workspace != record.workspace:
                    manager.move_to_workspace(record, workspace)
                if entry.state == WindowState.MINIMISED.value:
                    manager.minimise(record)
                elif entry.state == WindowState.MAXIMISED.value:
                    manager.maximise(record)
                if entry.active:
                    manager.remember_active(workspace, record)
            # One reflow to finish: each window's saved *floating* rectangle was applied through
            # `apply_desired`, which is where a tiled workspace's last word would otherwise come from
            # — and the last window opened has not been re-tiled by a later `open` yet. The grid is
            # the arrangement's answer, so it gets the last word (§11 P20).
            manager.retile()
            target = min(max(0, loaded.workspace), count - 1)
            if target != manager.workspace:
                manager.switch_workspace(target)
            focused = manager.active_for(target)
            if focused is not None:
                manager.focus(focused)
        finally:
            self._restoring = False
        # The restored desktop is the truth now: one debounced write keeps the file equal to what
        # actually came back (clamped workspaces, skipped stale apps), not to what was written.
        self._mark_session_dirty()

    async def _restore_one(self, entry) -> Optional[WindowRecord]:
        """One window's restore, isolated: a failure skips *this* window, never the session (§6)."""
        if self.context is None:
            return None
        geometry = entry.geometry
        try:
            window = await self.context.open_app(
                entry.app_id,
                **({"cols": geometry[2], "rows": geometry[3]} if geometry else {}),
            )
            if window is None:
                return None  # unknown/stale app id: `open_app` has already said so
            record = window.record
            if geometry is not None:
                # Clamped like every other geometry (§4): a window remembered from a bigger
                # terminal comes back *inside* this one, not off it.
                self.window_manager.apply_desired(record, *geometry)
                # §11 P20: on a tiled workspace the reflow inside `open` already cached the cascade
                # slot as this window's floating rectangle. The file knows better — hand the answer
                # over, so leaving tiling after a restart returns the window where it actually was.
                self.window_manager.remember_floating_geometry(record, *geometry)
            loader = getattr(record.content, "load_state", None)
            if callable(loader) and entry.app_state:
                try:
                    loader(dict(entry.app_state))
                except Exception as error:  # noqa: BLE001 - one app's bad state is its own problem
                    LOG.warning("session: %s load_state raised %s", entry.app_id, type(error).__name__)
            return record
        except Exception as error:  # noqa: BLE001 - a failed window must not fail the session
            LOG.warning("session: cannot restore %s: %s", entry.app_id, type(error).__name__)
            self.notify_service.push(
                _("Session"),
                _("{app} could not be restored ({error}); skipped").format(
                    app=entry.app_id, error=type(error).__name__
                ),
                Severity.WARNING,
                source="session",
            )
            return None

    def _mark_session_dirty(self) -> None:
        """Write-on-change, debounced (§11 P7): one scheduled write per burst, never per event."""
        if self.session_service is None or self._session_save_timer is not None:
            return
        self._session_save_timer = self.set_timer(
            SESSION_SAVE_SECONDS, self._session_timer_save, name="nhsd-session-save"
        )

    def _session_timer_save(self) -> None:
        self._session_save_timer = None
        self._save_session()

    def _save_session(self) -> None:
        if self.session_service is None:
            return
        state = self._session_snapshot()
        if state is None:
            return
        if not self.session_service.save(state):
            # A session that will not write is a warning, not a crash: the desktop stays up (§6).
            self.notify_service.push(
                _("Session"),
                _("{path}: could not write the session file").format(path=self.session_service.path),
                Severity.WARNING,
                source="session",
            )

    def _session_snapshot(self) -> dict:
        """The desktop's model as plain data: records first, per-app state only where asked (§6).

        Windows with no `app_id` — the output of a launched command — are deliberately *not*
        persisted: a launch is run data, not an installed application (§3), and re-running the
        user's last `df -h` at boot would be inventing state the desktop never promised to keep.
        """
        if self._manager is None:
            return {}
        manager = self._manager
        windows: list[dict] = []
        for record in manager.z_order:
            if record.app_id is None:
                continue
            # §11 P20: on a tiled workspace the record's live geometry *is* the cell the grid gave it,
            # and a cell is derivable from the arrangement plus the layer — the floating rectangle is
            # not. So the file carries `floating_geometry` when the tiler has cached one, which is what
            # lets a tiled session restart tiled, come back with the same grid, and still hand every
            # window its original rectangle when the user leaves tiling. A floating workspace has no
            # cache and writes exactly what P7 wrote.
            x, y, cols, rows = record.floating_geometry or record.geometry
            entry: dict = {
                "app": record.app_id,
                "workspace": record.workspace,
                "x": x,
                "y": y,
                "cols": cols,
                "rows": rows,
                "state": record.state.value,
                "active": manager.active_for(record.workspace) is record,
            }
            app_state = self._app_state_for(record)
            if app_state:
                entry["app_state"] = app_state
            windows.append(entry)
        state: dict = {
            "version": SCHEMA_VERSION,
            "workspace": manager.workspace,
            "windows": windows,
        }
        # §11 P20's field, written only where it deviates (§6's `overrides_of` rule for the config
        # file, applied to state): a desktop with nothing but floating workspaces writes the same
        # three keys P7 wrote, and an older nhsd reads it as if this phase never happened.
        layouts = self._layout_snapshot(manager)
        if layouts:
            state["layouts"] = layouts
        return state

    def _layout_snapshot(self, manager: WindowManager) -> list[dict]:
        """Every workspace whose arrangement or grid shape differs from the shipped default."""
        entries: list[dict] = []
        for index in range(manager.workspace_count):
            mode = manager.layout(index)
            columns = manager.layout_columns(index)
            if mode == self._config.shell.layout and columns is None:
                continue
            entry: dict = {"workspace": index, "mode": mode}
            if columns is not None:
                entry["columns"] = columns
            entries.append(entry)
        return entries

    def _app_state_for(self, record: WindowRecord) -> dict:
        """Ask the body, generically (§3's `save_state` hook); a refusal or a bad shape is data (§6)."""
        saver = getattr(record.content, "save_state", None)
        if not callable(saver):
            return {}
        try:
            state = saver()
        except Exception as error:  # noqa: BLE001 - the app owns its state; its failure skips it
            LOG.warning("session: %s save_state raised %s", record.app_id, type(error).__name__)
            return {}
        if not isinstance(state, dict) or not state:
            return {}
        try:
            json.dumps(state, allow_nan=False)
        except (TypeError, ValueError):
            LOG.warning("session: %s returned state that is not JSON; dropped", record.app_id)
            return {}
        return state

    def _unpreserved_dirty(self) -> list[str]:
        """Titles of windows whose dirty content the session file will *not* carry back (§5 gate).

        A dirty body that can serialise its buffer text survives a quit honestly — restored dirty,
        never silently clean. What cannot: an oversized buffer the file cap will not hold. Those
        names are what the quit dialog must show before `q` may pass.
        """
        if self._manager is None or self.session_service is None:
            return []
        lost: list[str] = []
        for record in self._manager.records:
            state = self._app_state_for(record)
            if state.get("dirty") and "text" not in state:
                lost.append(record.title)
        return lost

    def quit_veto(self) -> bool:
        """The desktop's one shutdown path, asked before it may end (§11 P7, supersedes P6's note).

        True means "the dialog owns this decision now" — the same protocol shape as the P6
        `close_requested()` hook, applied at desktop scale: `q`, `ctrl+q`, and the menu-free every
        exit all route through `NhsdApp.action_quit_desktop`, which consults this veto and, if it
        clears, calls `App.exit()`. What exits: session save and child teardown already live on the
        single unmount path, so the veto's only job is the *dirty* question. Signals skip it — a
        dropped SSH link has nobody left to answer, and §7's rule is exit-with-last-state-saved —
        but they share the very same teardown, which is what keeps this one mechanism, not two.
        """
        lost = self._unpreserved_dirty()
        if not lost:
            return False
        if isinstance(self.app.screen, ConfirmScreen):
            return True  # a second quit gesture answers the dialog already up, it does not stack
        names = ", ".join(lost[:3]) + (" …" if len(lost) > 3 else "")
        self.app.push_screen(
            ConfirmScreen(
                _("Quit nhsd?"),
                _("These windows hold changes the session cannot bring back: {names}.").format(
                    names=names
                ),
                hint=_("y quit anyway · n/esc stay"),
            ),
            self._quit_answer,
        )
        return True

    def _quit_answer(self, proceed: bool) -> None:
        """The veto's single answer, from either gesture that raised it (§11 P7's callback).

        P8 adds the restart half: a restart gesture that the user answers "stay" *unasks* —
        one flag, one exit path, and "no" must not leave a pending re-exec waiting for the
        next unrelated `q`. Called, never awaited (§0 P7).
        """
        if not proceed:
            self.app.restart_requested = False
            return
        self._quit_now()

    def _quit_now(self) -> None:
        # The user answered the veto yes. Saving and exiting stay in this one order: the session
        # file captures the desktop as it was at the decision, then `App.exit` runs the single
        # teardown (§4.8) — the unmount flush and child reap behind it are idempotent, so this
        # early write is a guarantee, not a duplicate mechanism. Synchronous because a screen
        # callback may not be awaited: Textual calls it and drops a coroutine unrun.
        self._save_session()
        self.app.exit()

    # -- timers --------------------------------------------------------------------

    def _start_clock(self) -> None:
        if self._clock is not None:
            return
        self._clock_seconds = self._config.shell.clock_seconds
        self._clock = self.set_interval(
            self._clock_seconds, self._on_tick, name="nhsd-clock"
        )

    def _rearm_clock(self) -> None:
        """§11 P6: `shell.clock_seconds` is tagged live because *this* is the consumer."""
        if self._clock is not None and getattr(self, "_clock_seconds", None) != self._config.shell.clock_seconds:
            self._clock.stop()
            self._clock = None
        self._start_clock()

    def _start_sweep(self) -> None:
        """One interval driving the panel, not one per metric (§8)."""
        if self._sweep is not None:
            return
        self._sweep_seconds = self._config.system.sample_seconds
        self._sweep = self.set_interval(
            self._sweep_seconds, self._on_system_tick, name="nhsd-system"
        )

    def _start_applications_scan(self) -> None:
        """§11 P16: one background desktop-entry scan at mount, and only one.

        It runs on a worker (never on the loop, never per keystroke, and there is no interval
        and no periodic rewalk — §8). Absent service means absent scan. The provider reads the
        service's cache, so the palette is fully usable while this runs; a mid-scan open simply
        shows what is there (possibly nothing yet), which is a normal state, not an error.
        Malformed entries are reported through the notification service once (bounded, the
        theme/session precedent, §6) — a bad file says so and the valid ones still appear.
        """
        if self.applications is None:
            return
        self.run_worker(self._applications_scan(), exclusive=True, group="applications-scan")

    async def _applications_scan(self) -> None:
        try:
            await asyncio.to_thread(self.applications.refresh)
        except Exception as error:  # noqa: BLE001 - discovery must never brick the desktop (§6)
            LOG.warning("applications: scan failed (%s)", type(error).__name__)
            self.notify_service.push(
                _("Applications"),
                _(
                    "application discovery failed ({error}); first-party apps unaffected"
                ).format(error=type(error).__name__),
                "warning",
                source="applications",
            )
            return
        warnings = self.applications.drain_warnings()
        for problem in warnings[:3]:
            # A bounded set of the entries the service skipped — report, don't hide (§6). Paths
            # and names are untrusted text, so markup is off (§9). `problem` is service data.
            self.notify_service.push(
                _("Applications"), problem, "warning", source="applications"
            )
        if len(warnings) > 3:
            self.notify_service.push(
                _("Applications"),
                _("{count} more desktop entries were skipped").format(count=len(warnings) - 3),
                "info",
                source="applications",
            )

    def _rearm_sweep(self) -> None:
        if self._sweep is not None and getattr(self, "_sweep_seconds", None) != self._config.system.sample_seconds:
            self._sweep.stop()
            self._sweep = None
        self._start_sweep()

    def _on_tick(self) -> None:
        self.ticks += 1
        self._refresh_strips()

    async def _on_system_tick(self) -> None:
        self._samples += 1
        snapshot = await self.system.refresh()
        panel = self.query(DesktopPanel)
        for widget in panel:
            widget.set_metrics(snapshot)

    def _refresh_strips(self) -> None:
        """One tick, both strips (§8: the panel diff and the clock diff live in the widgets).

        Post-P23 enhancement: the clock's paint left the panel for the taskbar chip, so the one
        existing `nhsd-clock` interval now fans out to both — still one interval, still no poller
        in a strip (P13's rule, asserted in `test_tray.py` and `tests/test_architecture.py`).
        """
        # Query rather than query_one: a Resize can land before this screen has composed.
        for panel in self.query(DesktopPanel):
            panel.refresh_text()
        for taskbar in self.query(Taskbar):
            taskbar.refresh_clock()

    def on_resize(self, event) -> None:
        if self._resize_active:
            return  # a re-entrant Resize during our own clamp is the sweep storm; §8 says drop it
        self._resize_active = True
        try:
            self._refresh_strips()
            if self._manager is not None:
                # Shrink rather than orphan (§4). Returns 0 when the resize changed nothing, so a
                # drag that fires twenty events costs twenty cheap comparisons, not twenty repaints.
                self._manager.clamp_all_to_area()
        finally:
            self._resize_active = False

    def on_screen_suspend(self, event) -> None:
        """Stop ticking while covered by TooSmallScreen — no point burning CPU over SSH (§8)."""
        for timer in (self._clock, self._sweep):
            if timer is not None:
                timer.pause()
        # Every door the desktop pushes — the palette, the Start menu, the notification history,
        # a session or confirmation dialog, `TooSmallScreen` — takes the mouse with it: a
        # `MouseUp` is delivered to the covering screen, never to this one, and 8.2.8 lowers a
        # drag-select on nothing else. So the latch is broken here, on the one condition that is
        # exact — `_selecting` is True only while a drag is armed, and a *finished* selection
        # leaves it False, which is why a highlight the user made and kept is never touched.
        drop_vanished_selection(self, include_in_flight=True)

    def on_screen_resume(self, event) -> None:
        for timer in (self._clock, self._sweep):
            if timer is not None:
                timer.resume()
        self._refresh_strips()
        if self._manager is not None:
            # The area may have changed underneath us while the desktop was hidden.
            self._manager.clamp_all_to_area()
        # Coming back is also the moment to find a capture held by something the covered desktop
        # removed — a window closed from a save prompt is the ordinary route, and no mouse event
        # can report it any more: with a dead capturer `Screen._forward_event` fails its
        # `find_widget` and drops the event before any widget is asked.
        release_dead_capture(self.app)
        drop_vanished_selection(self)

    # -- window messages (broker role) ----------------------------------------------

    def on_window_activate_requested(self, event) -> None:
        self.window_manager.focus(event.window.record)

    def on_window_geometry_requested(self, event) -> None:
        self.window_manager.apply_desired(event.window.record, *event.desired)

    def on_window_close_requested(self, event) -> None:
        # Through `close_window`, never the manager directly: one close path is what keeps the taskbar,
        # the title-bar `x` and `ctrl+w` from drifting apart (§1 rule 3).
        self.close_window(event.window.record)

    def on_window_button_clicked(self, event: WindowButton.Clicked) -> None:
        record = self.window_manager.record(event.record_id)
        if record is not None:
            self.window_manager.focus(record)

    def on_session_button_clicked(self, event: SessionButton.Clicked) -> None:
        # The top panel's `⏻` is a click on the same door `ctrl+delete` opens (§1: the strip
        # reports, the screen acts; the door moved from the taskbar to the panel on
        # 2026-12-03 — the action and its confirmations did not change).
        self.action_session_menu()

    def on_tray_button_clicked(self, event: TrayButton.Clicked) -> None:
        # The taskbar's `▲ n` is the tray's door since C2 ruling R3 freed the `ctrl+b` chord
        # (§7: every tray function keeps a route; C3 ruling R6 added the palette entry —
        # `shell/palette.py`, derived outside the key registry by design).
        self.action_show_notifications()

    def on_workspace_switcher_switched(self, event: WorkspaceSwitcher.Switched) -> None:
        # Post-P23 enhancement (2026-12-01): the taskbar's `[n]` chip is the mouse door onto
        # *exactly* the action the retired `alt+N` bindings called — and, since C2 ruling R2
        # deleted that family, now its ONLY jump-index route (the workspace pair cycles; §1:
        # the strip reports, the screen acts; the WM's range check answers an out-of-range
        # index by doing nothing).
        self.action_switch_workspace(event.index)

    def on_start_button_clicked(self, event: StartButton.Clicked) -> None:
        # The taskbar's `◆ start` is the mouse door to the categorised menu — the same registry
        # list `ctrl+p` serves from the keyboard (post-P23 enhancement; §1: the strip reports,
        # the screen owns menus).
        self.action_show_start_menu()

    # -- actions ---------------------------------------------------------------------

    def action_cycle_windows(self, delta: int = 1) -> None:
        if self._manager is not None:
            self._manager.cycle(delta)

    def action_close_active(self) -> None:
        if self._manager is not None and self._manager.active is not None:
            self.close_window(self._manager.active)

    def action_minimise_active(self) -> None:
        if self._manager is not None and self._manager.active is not None:
            self.window_manager.minimise(self._manager.active)

    # -- tiling (§11 P20) -------------------------------------------------------------

    def action_toggle_layout(self) -> None:
        """Flip the workspace on screen between free-floating and the grid (§4's geometry, §20's mode).

        The screen's job is the door and the words; `WindowManager` decides where windows go, and this
        method never places a rectangle itself. Saying the limitation out loud is also the door's job:
        a set too large for the layer is refused by the manager (§11 P20's gate 1), and the honest
        answer is the two numbers, not silence (§6: a bad state says so and the desktop carries on).
        """
        if self._manager is None:
            return
        manager = self.window_manager
        asked = FLOATING if manager.is_tiled() else TILED
        mode = manager.toggle_layout()
        if mode == asked:
            return  # the mode took effect (or the workspace was already where the key asks)
        self._tiling_notice(
            _(
                "tiling refused: this desktop tiles {fits} windows at the {cols}×{rows} "
                "minimum and {wanted} are visible. Close or minimise one, or grow the "
                "terminal — the grid applies itself on the next change. Nothing was moved"
            )
        )

    def action_tile_columns(self, delta: int = 1) -> None:
        """The grid's one size axis: pin this workspace's column count one wider or narrower.

        §20 names three operations on that axis — ratio ±, shrink, expand — and a layout of identical
        cells has only the one: shrinking a window *is* adding a column to the grid, so the pair of
        keys below carries all three names and no second size knob was invented to make the list look
        complete. Deliberately silent in floating mode: there is no grid to reshape.
        """
        if self._manager is None:
            return
        self.window_manager.adjust_layout_columns(int(delta))

    def action_tile_swap(self, delta: int = 1) -> None:
        """Exchange the active window's tile with its neighbour in the grid (§20's "cycle swap")."""
        if self._manager is None:
            return
        self.window_manager.tile_swap(int(delta))

    def action_tile_cycle(self, delta: int = 1) -> None:
        """Rotate every window's tile by `delta` cells, focus staying on the same window."""
        if self._manager is None:
            return
        self.window_manager.tile_cycle(int(delta))

    def action_switch_workspace(self, index: int) -> None:
        """Jump to one workspace index. C2 ruling R2 retired the `alt+N` chord family that used
        to call this from the keyboard; the taskbar switcher's chips are the jump door now
        (§4). Out-of-range indexes do nothing — the WM's own range check answers."""
        if self._manager is not None:
            self._manager.switch_workspace(index)

    def action_next_workspace(self) -> None:
        if self._manager is not None:
            self._manager.switch_workspace(
                (self._manager.workspace + 1) % self._manager.workspace_count
            )

    def action_prev_workspace(self) -> None:
        if self._manager is not None:
            self._manager.switch_workspace(
                (self._manager.workspace - 1) % self._manager.workspace_count
            )

    async def action_open_app(self, app_id: str) -> Optional[WindowRecord]:
        """Open a registered app, or focus the window that is already showing it (§3).

        This is the keyboard's door to the same registry the palette uses; the id is resolved by
        `DesktopContext`, so the shell never names an application or builds a view itself.
        """
        window = await self.context.open_app(app_id)
        return window.record if window is not None else None

    def action_run_command(self) -> None:
        """Ask for one line, then let the launcher turn it into argv (§9)."""
        if isinstance(self.app.screen, PromptScreen):
            return
        self.app.push_screen(
            PromptScreen(
                _("Run a command"),
                _("Runs as you, with no shell: pipes, redirects and wildcards are arguments, not syntax."),
                placeholder="df -h",
                hint=_("enter to run · esc to cancel"),
            ),
            self._command_prompt_closed,
        )

    def _command_prompt_closed(self, text: str) -> None:
        if not text.strip():
            return  # cancelled, or nothing typed: no notification, no window
        # A sync callback cannot await, so the launch runs as a worker on this screen (§8).
        self.run_worker(self._launch_into_window(text), exclusive=False)

    async def _launch_into_window(self, text: str) -> None:
        launch = await self.launcher.launch(text)
        content = ProcessOutput(launch, self.launcher, self._config.launcher)
        await self.window_manager.open(content, title=content.window_title)

    def close_window(self, record: WindowRecord) -> bool:
        """The one way a window is closed (§1: widgets post up the DOM, they never reach sideways).

        There is no app bookkeeping here any more: the singleton map was P2's, and P3's replacement
        is `WindowRecord.app_id`, which disappears along with the record itself.

        P6 added one generic pre-step: a body that must not vanish silently declares
        `close_requested()`, and True means "the dialog owns this decision now". P7 adds the
        post-step, the same generic question in the other direction: `on_app_close()` is a body's
        teardown hook, fired *only here* — hiding the window for a workspace switch never calls
        it, so an app's child process ends with its window and not with its visibility
        (§3's lifecycle).
        Quit does not route through this method: running per-window dialogs during teardown would
        be a storm, and the desktop answers "what survives quitting" with the session file plus
        the launcher's kill list on the single unmount path; the one thing a dirty buffer can
        cost a quit is the veto in `quit_veto` (§11 P7: one shutdown mechanism, asked once).
        """
        guard = getattr(record.content, "close_requested", None)
        if callable(guard) and guard():
            return False  # intercepted: the view will re-run this path once the user has answered
        closer = getattr(record.content, "on_app_close", None)
        if callable(closer):
            closer()
        return self.window_manager.close(record)

    def action_show_notifications(self) -> None:
        """§11 P13: the tray's history view — one `ModalScreen` over the whole desktop (§4),
        reading the one `NotifyService` history (§5). Its doors: the taskbar `▲ n` click, and —
        since C3 ruling R6 — the `⌗ Notification history` palette row. C2 ruling R3 had freed
        the `ctrl+b` chord (the recorded 06-vs-13 contradiction); the palette row was always
        C3's place for it, and it lives in `shell/palette.py` outside the key registry by
        design — a freed chord must not sneak back into the keymap through the palette's
        derivation. The old "not a palette entry: the palette is the app list" reading of §14
        P3 was amended by C3 ruling R1 — see the ruling row in `architecture/README.md`."""
        if isinstance(self.app.screen, NotificationHistoryScreen):
            return
        self.app.push_screen(NotificationHistoryScreen(self.notify_service))

    # -- start menu (post-P23 enhancement) ----------------------------------------------

    def action_show_start_menu(self) -> None:
        """The categorised app menu: the taskbar `◆ start` door onto the *same* registry the
        palette serves (§3's one source — `group_apps` reads `APPS` and its `category` metadata,
        nothing here names an application or keeps a second list).

        Not a palette entry and not a new chord: `ctrl+p` stays the keyboard's launcher and §14's
        confirmed decisions own the keyboard, so this surface adds the mouse door and a keyboard-
        navigable menu *inside* it (↑↓ · enter · esc). A menu already up is not stacked; Escape,
        a click outside the box, or a launch all dismiss it, and a screen pushed above it (the
        palette, the too-small floor) keeps it waiting underneath — the
        `NotificationHistoryScreen` convention, §4. Discovered P16 `.desktop` entries are
        deliberately absent — arbitrary executables stay in the palette, visibly marked (§9's
        boundary; the Start menu launches registered apps)."""
        if isinstance(self.app.screen, StartMenuScreen):
            return
        # `registry.APPS` read at call time, like every other door: a registry line alone is
        # enough to appear in the menu (§3), and a test patching the tuple lands here too.
        self.app.push_screen(StartMenuScreen(group_apps(registry.APPS)), self._start_menu_closed)

    def _start_menu_closed(self, app_id: Optional[str]) -> None:
        """The menu's answer. A dismiss callback is *called*, not awaited (§0 P7)."""
        if app_id is None:
            return  # dismissed: nothing chosen, nothing opened
        # A sync callback cannot await, so the launch runs as a worker on this screen — the
        # exact bridge the run prompt's answer uses (§8).
        self.run_worker(self._open_from_menu(app_id), exclusive=False)

    async def _open_from_menu(self, app_id: str) -> None:
        """Launch through the registry's one door, and make a failure visible instead of fatal.

        `DesktopContext.open_app` is what `ctrl+p`, the direct keys and the session restore
        already run: ids resolve to specs, unknown ids notify, a singleton refocuses. What this
        wrapper adds is only §6's rule for the unexpected — a view that cannot be built lands a
        notification, the desktop stays up, and no click on a menu row can crash the shell.
        """
        if self.context is None:
            return  # the desktop was torn down while the menu was up; nothing could own a window (§3)
        try:
            await self.context.open_app(app_id)
        except Exception as error:  # noqa: BLE001 - one refused launch must not end the desktop
            LOG.warning("start menu: cannot open %s: %s", app_id, type(error).__name__)
            self.notify_service.push(
                _("Start menu"),
                _("{app} could not be opened ({error})").format(
                    app=app_id, error=type(error).__name__
                ),
                Severity.WARNING,
                source="shell",
            )

    # -- desktop tiles (post-P23 enhancement) -------------------------------------------

    def on_desktop_tiles_activated(self, event: DesktopTiles.Activated) -> None:
        """A tile was activated by double-click or **enter**: launch it through §3's one door.

        The message carries *entry data* (`app_id`, optional `path`), so this file never names
        an application or branches on one: a folder entry is the same `open_app` call with the
        P14 `path=` channel added, and the Files window's body answers `request_path`. A sync
        handler cannot await, so the launch rides a worker — the run prompt's bridge (§8)."""
        self.run_worker(self._open_from_tile(event.entry), exclusive=False)

    async def _open_from_tile(self, entry) -> None:
        """Same §6 shape as `_open_from_menu`: a refusal notifies, the desktop stays up."""
        if self.context is None:
            return  # the desktop was torn down mid-click; nothing could own a window (§3)
        try:
            if entry.path is None:
                await self.context.open_app(entry.app_id)
            else:
                await self.context.open_app(entry.app_id, path=entry.path)
        except Exception as error:  # noqa: BLE001 - one refused launch must not end the desktop
            LOG.warning("desktop tiles: cannot open %s: %s", entry.app_id, type(error).__name__)
            self.notify_service.push(
                _("Desktop tiles"),
                _("{app} could not be opened ({error})").format(
                    app=entry.app_id, error=type(error).__name__
                ),
                Severity.WARNING,
                source="shell",
            )

    # -- session menu: restart + power actions (§11 P8) ---------------------------------

    def action_session_menu(self) -> None:
        """One door for §7's survival verbs: restart the desktop, or ask the machine.

        Deliberately reachable two ways and *not* through the palette (§14 P3: the palette
        lists applications, and none of these is one): `ctrl+delete`, bound on this screen,
        and the top panel's `⏻ session` door (relocated there from the taskbar on
        2026-12-03). A dialog already on top owns the keys — the modal screens above this
        one keep its bindings out of their chains — but the guard
        says it plain rather than leaving it to the binding chain's structure.
        """
        if isinstance(self.app.screen, (ChoiceScreen, ConfirmScreen, PromptScreen)):
            return
        self.app.push_screen(
            ChoiceScreen(
                _("Session"),
                _(
                    "Restart the desktop or request a machine power action. Power actions "
                    "require individual confirmation and never use privilege escalation."
                ),
                SESSION_CHOICES,
                # §11 P23: a footer of its own. The `ChoiceScreen` default repeats every option
                # label a second time (lower-cased) under the row that just showed the same
                # keys and labels — the redundancy `architecture/23`'s sweep found on this
                # dialog. The row above is the list; the footer says only what the row cannot:
                # digits work, and `enter` takes the affirmative first option.
                hint=_("1-4 or letter picks · enter restarts · esc cancels"),
            ),
            self._session_menu_closed,
        )

    def _session_menu_closed(self, choice: Optional[str]) -> None:
        """The menu's answer. A dismiss callback is *called*, not awaited (§0 P7)."""
        if choice is None:
            return  # esc, or a quit above the dialog: nothing chosen, nothing sent
        if choice == "restart":
            self._request_restart()
            return
        try:
            argv = power_argv(choice)
        except ValueError:  # pragma: no cover - the dialog hands out the only ids that exist
            LOG.warning("session menu: unknown choice %r", choice)
            return
        title, question = power_confirmation_text(choice, self.system.hostname)
        self.app.push_screen(
            ConfirmScreen(title, question, hint=_("y send · n/esc stay")),
            lambda agreed: self._power_request(choice, argv) if agreed else None,
        )

    def _request_restart(self) -> None:
        """§7's "restart desktop": the standard save on the one quit path, then a re-exec.

        This raises nothing new — it *is* `action_quit_desktop` with a remembered answer.
        The dirty-changes veto still applies (a restart that ate unsavable changes would be
        the loss the veto exists to prevent), the session save runs on the decision, and
        `main()` re-execs nhsd after the clean teardown: fresh interpreter, same tty, the
        surrounding shell/SSH session untouched — under the tmux wrapper it does not even
        disturb the session (§11 P8's gate).
        """
        self.app.restart_requested = True
        self.app.action_quit_desktop()

    def _power_request(self, action: str, argv: tuple[str, ...]) -> None:
        """ConfirmScreen's "yes": send the argv. Sync callback → worker, the run prompt's bridge."""
        self.run_worker(self._run_power_action(action, argv), exclusive=False)

    async def _run_power_action(self, action: str, argv: tuple[str, ...]) -> None:
        """Run one power action through the launcher and make *every* outcome visible (§5/§9).

        The refusal path is the designed path, not an error state: polkit says no → the exact
        command lands in a notification for the user to run themselves, the desktop stays up,
        and there is never a retry, a password, or an elevation attempt (§9). Copy-to-clipboard
        of the printed command is P9's seam, named in the phase plan and not built here.
        """
        label = _choice_label(action)
        launch = await self.launcher.launch(list(argv), title=label.lower())
        settled = await self.launcher.await_exit(launch, timeout=POWER_SETTLE_SECONDS)
        if launch.state is ProcessState.FAILED:
            # Not on PATH, not executable: the user's own next command is the honest advice (§9).
            # `launch.command` is argv (a command the user runs) — external-interface data, inserted
            # after translation, never marked.
            self.notify_service.push(
                label,
                _("{detail} — run this yourself: {command}").format(
                    detail=launch.error or _("failed to start"), command=launch.command
                ),
                Severity.ERROR,
                source="power",
            )
        elif launch.exit_code:
            self.notify_service.push(
                label,
                _("{detail} — run this yourself: {command}").format(
                    detail=_("refused ({exit_text})").format(exit_text=launch.exit_text),
                    command=launch.command,
                ),
                Severity.WARNING,
                source="power",
            )
        elif launch.exit_code == 0:
            self.notify_service.push(
                label,
                _("{command} sent to the machine.").format(command=launch.command),
                Severity.INFO,
                source="power",
            )
        elif not settled:  # pragma: no cover - logind answers immediately; a hanging client is its
            # own story: the launcher's report will surface it whenever it settles (§8: bounded wait).
            LOG.warning("power action %s still running after %.0fs", launch.command, POWER_SETTLE_SECONDS)
