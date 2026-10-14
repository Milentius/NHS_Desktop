"""`DesktopContext` — the single object handed to every application (§3, §2 tree: shell/context.py).

Explicit fields, no magic: an app gets the services it may use, the window manager it may not need, and
two ways of talking to the desktop that do not require it to know anything about the shell
(`open_app` and `post_exit`). That is the whole interface §3 promises, and the reason an app subpackage
never has to import `nhsd.shell` to do its job.

Constructed by `WorkspaceScreen.on_mount`, not by the app object: the services need a mounted DOMNode to
own their Signals (§0 P1 addendum) and the window manager only exists once the layer is mounted, so the
context cannot be complete before mount either.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

from nhsd.apps import registry
from nhsd.services.applications import ApplicationService
from nhsd.services.config import ConfigService
from nhsd.services.files import FileService
from nhsd.services.launcher import LauncherService
from nhsd.services.notify import NotifyService, Severity
from nhsd.services.system import SystemService
from nhsd.services.theme import ThemeService
from nhsd.settings import Config
from nhsd.util.i18n import _
from nhsd.wm.manager import WindowManager

if TYPE_CHECKING:  # pragma: no cover - typing only, keeps this module light to import
    from nhsd.app import NhsdApp
    from nhsd.services.applications import DesktopApp
    from nhsd.wm.window import Window


class DesktopContext:
    """Everything an application is allowed to reach (§3)."""

    def __init__(
        self,
        *,
        app: "NhsdApp",
        config: Config,
        config_service: ConfigService,
        theme: ThemeService,
        wm: WindowManager,
        launcher: LauncherService,
        system: SystemService,
        files: FileService,
        notify: NotifyService,
        applications: Optional[ApplicationService] = None,
    ) -> None:
        self.app = app
        self.config = config
        # P6 additions, both named in §3's own contract for this phase: the settings app must reach
        # the config *service* (load/save/changed — the `Config` dataclass alone cannot persist),
        # and the theme list is discovered from files at run time (§6), so `theme` is its query.
        self.config_service = config_service
        self.theme = theme
        self.wm = wm
        self.launcher = launcher
        self.system = system
        self.files = files
        self.notify = notify
        # §11 P16: discovered desktop entries are runtime data the Applications palette provider
        # reads. Optional and *not scanned by default* — the P7 `session_service` convention: a
        # context built without one (tests, embedders) sees no host directory at all, so nothing
        # on the machine is read unless the launch path asked for it.
        self.applications = applications

    @classmethod
    def for_app(cls, app: "NhsdApp") -> Optional["DesktopContext"]:
        """The live desktop of a running app, or `None` when no workspace is mounted.

        The screen stack is searched from the bottom because the palette is a screen pushed *on top of*
        the workspace, and `ctrl+p` is a priority binding that can also be pressed above a modal (§4) —
        so the caller's screen is never a reliable place to look for the desktop.
        """
        for screen in getattr(app, "screen_stack", ()):
            candidate = getattr(screen, "context", None)
            if isinstance(candidate, cls):
                return candidate
        return None

    def open_path_targets(self) -> tuple[tuple[str, str], ...]:
        """§11 P14: the registered apps that can take a file path, as `(id, title)` pairs.

        The list is the registry's own (`accepts_path` is declared by each app's SPEC line,
        §3's single source), ordered by registration; it is the *only* way an app discovers
        what "Open with…" may offer, so no application ever names another (§2).
        """
        return tuple((app_spec.id, app_spec.title) for app_spec in registry.openers())

    async def open_app(self, spec_id: str, **kwargs: Any) -> Optional["Window"]:
        """Open an app by id, or focus the window already showing it (§3).

        `kwargs` are window-level overrides understood by `WindowManager.open_spec` (`title`,
        `cols`, `rows`, and — P7 — `workspace`); they are *not* forwarded to the app factory,
        because §3 fixes that signature as `factory(context)`. An unknown id notifies rather than raising: the id can arrive from a config
        key or a palette entry that a later version removed, and §6 forbids bricking the only UI.

        §11 P14: `path=` joins the keyword list as the channel **Open** and **Open with…**
 use — the file manager names a registry id and a path, nothing else. The path is
        deliberately *not* a factory argument: it is handed to the window's own body through a
        generic duck hook (`request_path`, §3's protocol family, the same one `save_state` and
        `close_requested` speak) *after* the window exists — so a re-opened singleton gets the
        new file instead of only a refocus, and no factory is ever handed a keyword it would
        ignore in silence. A body that answers no such hook is reported, not dropped (§6).
        """
        app_spec = registry.spec(spec_id)
        if app_spec is None:
            # `spec_id` is a registry id (data, deliberately shown so a stale config key names
            # itself); only the surrounding sentence is a marked UI string.
            self.notify.push(
                _("Unknown app"),
                _("{app_id} is not installed").format(app_id=spec_id),
                "warning",
                source="shell",
            )
            return None
        workspace = kwargs.pop("workspace", None)
        path = kwargs.pop("path", None)
        record = await self.wm.open_spec(app_spec, self, workspace=workspace, **kwargs)
        if path is not None:
            self._deliver_path(record, spec_id, path)
        return record.widget

    def _deliver_path(self, record: Any, spec_id: str, path: Any) -> None:
        """The §11 P14 hand-over: ask the window's body to open, or say plainly why it will not."""
        content = getattr(record, "content", None)
        requester = getattr(content, "request_path", None)
        if callable(requester):
            requester(str(path))
            return
        title = record.title if record is not None else spec_id
        self.notify.push(_("Open with"), _("{title} cannot open files").format(title=title), "warning", source="shell")

    async def open_with(self, spec_id: str, path: Any) -> Optional["Window"]:
        """§11 P14: the named door the file manager knocks on — `open_app(id, path=…)`.

        A thin alias, on purpose: there is exactly one path channel (§3's single door), and
        what it guarantees is that an application is addressed by registry id only — no argv,
        no shell string, no path assembled into a command (§9: `ctrl+r` stays the desktop's
        only typed-command point)."""
        return await self.open_app(spec_id, path=path)

    async def launch_application(
        self, entry: "DesktopApp"
    ) -> Optional["Window"]:
        """§11 P16: the launch door for a *discovered* `.desktop` application.

        This is `open_app`'s sibling for the external kind: §3's "a launched command is a
        *window*, managed like an app but not an `AppSpec`". The argv is produced by the
        entry's own field-code expansion at launch time (never during discovery) and handed to
        `LauncherService` as a list — no shell, no interpolation — while the actual widget
        building and `Terminal=true` routing live in `apps/registry.py::launch_application`, the
        one module allowed to name the terminal app (§2). Returning the `Window` (or `None` on a
        refusal) keeps the provider's contract identical to `open_app`'s.
        """
        record = await registry.launch_application(self, entry)
        return record.widget if record is not None else None

    def post_exit(
        self,
        message: str,
        *,
        title: str = "nhsd",
        severity: "Severity | str" = Severity.INFO,
        source: str = "app",
    ) -> None:
        """Say something to the user through the notification service (§5).

        The name is §3's, confirmed 2026-10-05 to mean "post" in Textual's sense (hand a message to the
        desktop), not "exit the desktop": `App.notify` takes `(message, title=…, severity=…)` and this
        mirrors it. It exists so an app never imports the shell to report a problem.
        """
        self.notify.push(title, message, severity, source=source)


__all__ = ["DesktopContext"]
