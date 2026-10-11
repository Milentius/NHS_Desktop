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

from nhsd.apps import AppSpec, about, editor, files, search, settings, system, terminal

if TYPE_CHECKING:  # pragma: no cover - typing only; see `AppCommandProvider._open` for the cycle note
    from nhsd.shell.context import DesktopContext

#: The registered apps, in the order the keyboard introduces them (§3).
APPS: tuple[AppSpec, ...] = (
    about.SPEC,
    system.SPEC,
    files.SPEC,
    search.SPEC,
    terminal.SPEC,
    editor.SPEC,
    settings.SPEC,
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


__all__ = ["APPS", "AppCommandProvider", "palette_label", "spec"]
