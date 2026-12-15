"""The app registry (§1 subsystem table, §3 registration and launching).

The whole plugin system in v1 is the `APPS` tuple below plus one `textual.command.Provider`: Textual
ships the palette, the fuzzy matching and the search UI (§0), so this module only says which apps exist
and turns each one into a palette command. Adding an app touches two places — the app's own subpackage
and one line in `APPS` (§3) — and nothing else needs to change, because the palette, the keyboard
bindings and `DesktopContext.open_app` all read this same list.

It is also the one module allowed to know every app (§2), which is why the app-crossing import test in
`tests/test_architecture.py` deliberately excludes files that sit directly under `apps/`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from textual.command import DiscoveryHit, Hit, Hits, Provider

from nhsd.apps import (
    AppSpec,
    about,
    bashrc,
    calculator,
    dashboard,
    editor,
    files,
    help,
    ide,
    packages,
    search,
    settings,
    system,
    terminal,
)
from nhsd.services.applications import DesktopApp, terminal_wrapper_payload
from nhsd.util.i18n import _
from nhsd.widgets.process import ProcessOutput

# C2 ruling R7: the keymap override validator needs the terminal surface's encode table as its
# wire oracle. `shell/keymap.py` may not name an application package (§2/§3 — the guard in
# `tests/test_architecture.py`), so the surface it reads is re-exported through the registry,
# the one module allowed to know every app. This is *the same table* `apps/terminal` forwards
# child keys with, not a second key inventory.
from nhsd.apps.terminal import surface as terminal_key_surface

if TYPE_CHECKING:  # pragma: no cover - typing only; see `AppCommandProvider._open` for the cycle note
    from nhsd.shell.context import DesktopContext
    from nhsd.wm.record import WindowRecord

#: The registered apps, in the order §3 lists them. Since C2's ruling R1 the palette is every
#: app's door and only two specs still carry a chord — `terminal`'s `ctrl+t` and, since C4's
#: ruling R1, `help`'s `?` (the key the retired overlay used, re-pointed at a window); the keys and
#: the palette are two doors on the same `APPS` list, and inventing a global key for a viewer is
#: still not (§14's confirmed decisions own the keyboard; §11 P19's no-chord rule for the
#: dashboard is now the whole table's rule).
APPS: tuple[AppSpec, ...] = (
    about.SPEC,
    system.SPEC,
    files.SPEC,
    search.SPEC,
    terminal.SPEC,
    editor.SPEC,
    ide.SPEC,  # post-P23 enhancement: the lightweight IDE joins the tools family (palette/Start only)
    settings.SPEC,
    packages.SPEC,
    dashboard.SPEC,
    # Post-release enhancement (2026-12-03): the calculator joins the utilities family
    # (`category="tools"` renders as *Utilities* in the start menu). Like `about` it owns
    # no service — pure local arithmetic — and it keeps its own chord, the first app added
    # through §3's contract after the roadmap closed: the two places this line proves are
    # the subpackage and this tuple, nothing else.
    calculator.SPEC,
    # C4 (2026-12-09, owner ruling R1): the Help app joins the system family, replacing the
    # `widgets/keyhelp.py` overlay the `?` chord used to push. It is the second spec to carry a
    # chord after C2 freed six of the seven (`question_mark`, matched by the `open_app('help')` rail
    # in `shell/actions.py` — §3's two places, and `tests/test_registry.py`'s both-directions pin
    # covers both). One line here plus the subpackage: the palette row, the start-menu entry, the
    # desktop tile and `open_app` all follow from §3's contract with nothing else touched.
    help.SPEC,
    # BM1 (2026-12-13, layout redesigned in BM2 2026-12-14): the BashRC Manager — the prompt-
    # block editor for `~/.bashrc`. Every write, in every direction (apply, remove, restore,
    # comment/uncomment, insert, overwrite), is gated by backup + `bash -n` + diff + confirm
    # (the rules live in `services/bashrc.py`). No global chord (C2 R1's normal state): the
    # palette, Start menu and tiles are the doors; inside the window the app-LOCAL menu bar
    # (f12, the editor's precedent) plus `f7`/`ctrl+d`/`ctrl+l`/`ctrl+y`/`ctrl+g`/`ctrl+f`/
    # `ctrl+o` carry every capability (the view's docstring carries the free-key inventory
    # and the app-local f-key model: the shell binds no f-keys at all).
    # Its geometry is §14's audited-override kind — BM2 floors it at (80, 20) per the owner's
    # layout ruling — named with the measurement in `tests/test_registry.py`. One line here
    # plus the subpackage: §3's two places, exactly, verified by
    # `test_the_registry_and_the_app_packages_agree_in_both_directions`.
    bashrc.SPEC,
)


def spec(app_id: str) -> Optional[AppSpec]:
    """Look one app up by its stable id. `None` means it is not installed (§3)."""
    for candidate in APPS:
        if candidate.id == app_id:
            return candidate
    return None


def openers() -> tuple[AppSpec, ...]:
    """§11 P14: the apps that accept a file path — "Open with…" reads the registry here.

    The list is registry data filtered on the SPEC's own `accepts_path` declaration, never a
    second app list: a discovered P16 entry that declares the flag appears here with no other
    change (the same "one line registers it" gate as the palette and the keyboard).
    """
    return tuple(app_spec for app_spec in APPS if app_spec.accepts_path)


def palette_label(app_spec: AppSpec) -> str:
    """The text a command is matched and displayed by: expanded glyph, then title (§3)."""
    return f"{app_spec.glyphs[1]} {app_spec.title}"


class AppCommandProvider(Provider):
    """One palette entry per registered app — the launcher §11 P3 asks for, built on Textual's own."""

    async def discover(self) -> Hits:
        """The app list shown before the user types anything."""
        for app_spec in APPS:
            name = palette_label(app_spec)
            yield DiscoveryHit(name, self._open(app_spec.id), text=name, help=app_spec.category)

    async def search(self, query: str) -> Hits:
        """Fuzzy match the palette label, exactly the way Textual's own provider matches commands.

        Matching the whole label (glyph included) rather than just the title keeps the score, the
        highlight and the text that lands back in the input box describing one string — and avoids
        assembling a `Text` out of the highlight, which ``rich`` iterates as characters instead of
        parts (verified on 15.0.0).
        """
        matcher = self.matcher(query)
        for app_spec in APPS:
            name = palette_label(app_spec)
            score = matcher.match(name)
            if score > 0:
                yield Hit(
                    score,
                    matcher.highlight(name),
                    self._open(app_spec.id),
                    text=name,
                    help=app_spec.category,
                )

    def _open(self, app_id: str):
        """The palette callback for one app id.

        The desktop is resolved when the command *runs*, not when the provider is built: a provider is
        constructed per palette opening, while the window it is about to open belongs to whatever
        desktop is mounted at that moment (§3). `DesktopContext` is imported here rather than at module
        scope because `shell/context.py` imports this module to turn ids into specs, and a module-level
        import in both directions is a circular import.
        """

        async def open_app() -> None:
            from nhsd.shell.context import DesktopContext

            desktop: Optional["DesktopContext"] = DesktopContext.for_app(self.app)
            if desktop is None:
                # No workspace under the palette, so there is nothing that could own a window.
                return
            await desktop.open_app(app_id)

        return open_app


def _desktop_for(app) -> Optional["DesktopContext"]:
    """The live desktop behind a provider, resolved *when the command runs* (§3's cycle note).

    `DesktopContext` is imported here, not at module scope: `shell/context.py` imports this
    module to turn ids into specs, and a module-level import in both directions is a cycle.
    """
    from nhsd.shell.context import DesktopContext

    return DesktopContext.for_app(app)


async def launch_application(desktop: "DesktopContext", entry: DesktopApp) -> "Optional[WindowRecord]":
    """Launch one discovered application through the desktop's *existing* doors (§11 P16).

    There is no second subprocess mechanism here: the argv produced by `entry.argv()` (field
    codes resolved at launch, no shell, no interpolation, §9) rides either the
    `LauncherService` capture path — the same `launch(argv)` + `ProcessOutput` window `ctrl+r`
    opens — or, for `Terminal=true` entries, the desktop's own terminal window built around the
    same argv (`terminal.create_with_argv`, the established `launch_pty` PTY lifecycle). The
    window is opened through `WindowManager.open`, so taskbar, focus and teardown are the WM's
    ordinary single paths, and `app_id` stays `None`: a discovered application is launched data,
    §3's rule for external programs, not a registered app.

    A refusal is visible and safe: an entry whose argv cannot be produced notifies and opens
    nothing; a program that cannot spawn settles as a `FAILED` launch the launcher already
    reports (notification + the error stays on screen in the window it describes).
    """
    argv = entry.argv()
    if not argv:
        desktop.notify.push(
            _("Applications"),
            _("{name}: cannot be launched safely (no usable Exec argv)").format(name=entry.name),
            "warning",
            source="applications",
        )
        return None
    title = entry.name
    # §11 P23 (item E): an entry whose Exec is the `x-terminal-emulator -e <program>` idiom is
    # an interactive command wearing a GUI label — Debian's wrapper convention. On a headless
    # box the wrapper is absent or X-bound, so the honest routing is the wrapped program into
    # NHSD's own terminal window — the same `Terminal=true` door, the same `launch_pty`
    # lifecycle, no new mechanism. An ordinary GUI entry answers `None` here and is untouched.
    wrapped = terminal_wrapper_payload(argv)
    if wrapped is not None:
        argv = wrapped
    if entry.terminal or wrapped is not None:
        content = terminal.create_with_argv(desktop, argv, title=title)
        return await desktop.wm.open(content, title=title)
    launch = await desktop.launcher.launch(argv, title=title)
    content = ProcessOutput(launch, desktop.launcher, desktop.config.launcher)
    return await desktop.wm.open(content, title=content.window_title)


class ApplicationsCommandProvider(Provider):
    """Discovered system applications as their own palette provider (§11 P16).

    Deliberately separate from `AppCommandProvider` in every way the phase names: it lists
    runtime data from `ApplicationService`, never `APPS` (the registry stays the sole source of
    first-party apps, §3); every hit says `system app · <desktop-id>` so an external program is
    visibly not an nhsd application; choosing one routes through `launch_application` with an
    `app_id = None` window. It registers on the **workspace screen** (`WorkspaceScreen.COMMANDS`),
    which is what keeps `NhsdApp.COMMANDS` — the registry's one provider — exactly as P3 pinned
    it. The provider reads the service's cache only: no keystroke touches the filesystem
    (§8), and an unscanned or empty desktop is the normal no-hits state, not an error.
    """

    def _entries(self) -> tuple[DesktopApp, ...]:
        desktop = _desktop_for(self.app)
        if desktop is None or desktop.applications is None:
            return ()
        return desktop.applications.apps

    async def discover(self) -> Hits:
        """The cached applications, shown before the user types anything."""
        for entry in self._entries():
            name = entry.palette_label
            yield DiscoveryHit(
                name, self._launch(entry), text=name, help=entry.help_text
            )

    async def search(self, query: str) -> Hits:
        """Fuzzy-match the palette label the way Textual's own providers do (§0: one string)."""
        matcher = self.matcher(query)
        for entry in self._entries():
            name = entry.palette_label
            score = matcher.match(name)
            if score > 0:
                yield Hit(
                    score,
                    matcher.highlight(name),
                    self._launch(entry),
                    text=name,
                    help=entry.help_text,
                )

    def _launch(self, entry: DesktopApp):
        """The palette callback for one discovered application, late-bound like `_open`."""

        async def run() -> None:
            desktop = _desktop_for(self.app)
            if desktop is None:
                # No workspace under the palette: nothing could own the window (§3).
                return
            await desktop.launch_application(entry)

        return run


__all__ = [
    "APPS",
    "AppCommandProvider",
    "ApplicationsCommandProvider",
    "launch_application",
    "palette_label",
    "spec",
]
