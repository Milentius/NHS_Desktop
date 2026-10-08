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
from nhsd.services.config import ConfigService
from nhsd.services.files import FileService
from nhsd.services.launcher import LauncherService
from nhsd.services.notify import NotifyService, Severity
from nhsd.services.system import SystemService
from nhsd.services.theme import ThemeService
from nhsd.settings import Config
from nhsd.wm.manager import WindowManager

if TYPE_CHECKING:  # pragma: no cover - typing only, keeps this module light to import
    from nhsd.app import NhsdApp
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

    async def open_app(self, spec_id: str, **kwargs: Any) -> Optional["Window"]:
        """Open an app by id, or focus the window already showing it (§3).

        `kwargs` are window-level overrides understood by `WindowManager.open_spec` (`title`,
        `cols`, `rows`, and — P7 — `workspace`); they are *not* forwarded to the app factory,
        because §3 fixes that signature as `factory(context)`. An unknown id notifies rather than raising: the id can arrive from a config
        key or a palette entry that a later version removed, and §6 forbids bricking the only UI.
        """
        app_spec = registry.spec(spec_id)
        if app_spec is None:
            self.notify.push(
                "Unknown app", f"{spec_id} is not installed", "warning", source="shell"
            )
            return None
        workspace = kwargs.pop("workspace", None)
        record = await self.wm.open_spec(app_spec, self, workspace=workspace, **kwargs)
        return record.widget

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
