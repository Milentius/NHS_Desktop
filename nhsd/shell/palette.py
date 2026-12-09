"""The palette's shell-level providers (C3 of the keybind/palette rethink, 2026-12-08).

§14's P3 confirmation — "the palette has exactly one provider, the app launcher" — is amended by
owner ruling C3 R1: the palette is the desktop's *primary, context-aware action surface*. The
app-launcher pin itself is untouched (R8): `NhsdApp.COMMANDS` still holds exactly
`AppCommandProvider`, and everything new in this file attaches at **screen** level, on
`WorkspaceScreen.COMMANDS`, beside P16's `ApplicationsCommandProvider`.

Two providers live here, and each gets its whole entry list *per palette opening* — Textual's
own discovery model, which is what keeps the surfaces live without a single timer or cache (§8):

* `ShellActionProvider` derives one door per `shell/actions.py` `GLOBAL` entry (ruling A: the
  registry is the single source, no second hand-maintained list). The app-open rails are the
  named exclusion — `AppCommandProvider` already lists that application (§3's two places), and a
  second line for the same door is taxonomy noise, not a coverage gap. The supplements are
  actions the *keymap* lost but the rulings keep as doors: the `ctrl+b`-freed notification
  history (R6), the `alt+digit`-freed per-workspace jumps (R5 — the taskbar `[n]` chips' own
  action), and Quit (R3), which lives on `NhsdApp.BINDINGS`, not on the workspace registry.

* `ContextActionProvider` asks the *focused window's* body for its actions through one duck
  hook — `palette_actions()`, answered by `apps/editor/view.py` and `apps/ide/view.py`, and by
  nobody else today. Apps without the hook contribute nothing (ruling B). No application is
  named here (§2's arrow — the same rule `shell/workspace.py` lives under), and no 4th file was
  added to any app.

R2 is the whole discipline of this file: a palette command runs *after* the palette has closed,
so the context entries capture the target window's **record id at discovery**, resolve it again
at run through `WindowManager.record()` — and if that window is gone, refuse with a bounded
notification and touch nothing else. The executor never consults focus; "whatever is focused
now" is not a target (a window closed and a different one focused by command time cannot be
acted through). Both providers dispatch through `shell/actions.py:run`, the same executor the
chords, menu rows and chips use, so `check_action`/`SkipAction` behave identically everywhere.

The taxonomy (ruling E) makes the flat list readable: registered apps keep their
glyph+title (`registry.palette_label`, unchanged), discovered `.desktop` entries keep their
`system app · <id>` marker (`services/applications.py`, unchanged), shell doors carry `⌗ ` —
the row-marker reading "this is a desktop action, not an application" — and context entries
read `<Window> ▸ <action>`, the divider `widgets/dialog`-adjacent surfaces already use in
`apps/editor` status text ("Control Panel ▸ AI"). Workspace jumps are numbered: `⌗ Workspace 1`
up to the live workspace count, read at each discovery.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from textual.command import DiscoveryHit, Hit, Hits, Provider

from nhsd.shell import actions
from nhsd.util.i18n import _

LOG = logging.getLogger("nhsd.shell")

#: Row marker for the shell's own doors (ruling E). A data marker, never translated — like the
#: app providers' glyphs, it is the *shape* of the list, not prose.
SHELL_PREFIX = "⌗ "

#: Separator between the window's title and its action in context rows (ruling E).
CONTEXT_DIVIDER = " ▸ "

#: The help word context rows carry; shell rows help with their registry `category` (existing
#: data), as `AppCommandProvider` passes `AppSpec.category`.
CONTEXT_HELP = "window action"

#: The one registry family *not* mirrored into the palette: an app-open rail is the app's door,
#: and the pinned `AppCommandProvider` already lists the app itself (§14's launcher half, R8).
RAIL_ACTION = "open_app("


@dataclass(frozen=True)
class ShellEntry:
    """One desktop-wide palette door: the action to run, the text to match, and where it runs."""

    name: str  # the full palette text, prefix included — the one string matched and shown (§0)
    action: str  # the Textual action string, verbatim from the registry or the supplement
    help: str  # the help column (registry category data; no new UI prose)
    namespace: str  # "screen" (the workspace) or "app" (only Quit lives there, §7's one path)


def shell_supplements(workspace_count: int) -> tuple[ShellEntry, ...]:
    """The ruled doors no `GLOBAL` row carries, in list order (rulings R5/R6/R3).

    Named as data so the drift test can assert *exactly* this set — every derived row from the
    registry, plus exactly these. A freed chord's action (notification history, workspace jump)
    must not re-enter `GLOBAL` through the palette: `GLOBAL` is the key registry and the golden
    list; the palette is allowed doors for actions the keyboard no longer binds.
    """
    entries = [
        # R6: the C2-freed `ctrl+b` door. Opens the EXISTING notification history screen
        # (`WorkspaceScreen.action_show_notifications`), the same one the `▲ n` chip pushes.
        ShellEntry(f"{SHELL_PREFIX}{_('Notification history')}", "show_notifications",
                   "tray", "screen"),
    ]
    # R5 + ruling A: the per-workspace jumps, numbered, for every workspace the WM actually
    # has. `switch_workspace(index)` is the unbound action the taskbar `[n]` chips call (C2 R2
    # retired the chord, not the mechanism), and it answers out-of-range indexes by doing
    # nothing — listing exactly `workspace_count` rows keeps the promise honest either way.
    for index in range(workspace_count):
        entries.append(
            ShellEntry(
                f"{SHELL_PREFIX}{_('Workspace {number}').format(number=index + 1)}",
                f"switch_workspace({index})",
                "workspace",
                "screen",
            )
        )
    # R3: Quit opens the EXISTING shutdown path — `NhsdApp.action_quit_desktop`, whose dirty
    # veto (`WorkspaceScreen.quit_veto`) is §11 P7's confirmation dialog. No new dialog here,
    # and §7's "logout means exit nhsd" stays the single mechanism.
    entries.append(
        ShellEntry(f"{SHELL_PREFIX}{_('Quit nhsd')}", "quit_desktop", "session", "app")
    )
    return tuple(entries)


def shell_entries(workspace_count: int) -> tuple[ShellEntry, ...]:
    """The whole shell block: every `GLOBAL` row except the rails, then the supplements.

    Derived on every call — this is the single-source rule made mechanical: a new id-bearing
    `GLOBAL` action surfaces in the palette with no edit to this file, and `tests/test_actions.py`
    pins that claim (a synthetic registry row must appear in the listing).
    """
    derived = tuple(
        ShellEntry(f"{SHELL_PREFIX}{entry.label}", entry.action, entry.category, "screen")
        for entry in actions.GLOBAL
        if not entry.action.startswith(RAIL_ACTION)
    )
    return derived + shell_supplements(workspace_count)


def context_entries(record, items) -> tuple["ContextEntry", ...]:
    """Turn one window's `palette_actions()` rows into captured-identity entries (ruling B/R2).

    `record` is the `WindowRecord` the rows were discovered on; its id is what every later run
    resolves against. Malformed rows (shape, unknown scope, empty text) are skipped — a broken
    hook is the app's bug and must not brick the palette (§6: the desktop carries on). The
    provider calls the hook inside its own guard, so this function only validates data.
    """
    entries: list[ContextEntry] = []
    for item in items:
        try:
            action, label, scope = item
        except (TypeError, ValueError):
            continue
        if (
            not isinstance(action, str) or not action
            or not isinstance(label, str) or not label
            or scope not in ("view", "area")
        ):
            continue
        entries.append(
            ContextEntry(
                record_id=record.id,
                title=record.title,
                name=f"{record.title}{CONTEXT_DIVIDER}{label}",
                action=action,
                scope=scope,
            )
        )
    return tuple(entries)


@dataclass(frozen=True)
class ContextEntry:
    """One app action, frozen against the window it was discovered on (ruling R2)."""

    record_id: str  # the captured identity — resolved again at run time, never "current focus"
    title: str  # the window's title at discovery (for the refusal text; records die, titles are data)
    name: str  # the palette text: `<Window> ▸ <action>`
    action: str
    scope: str  # "view" (run on the window's body) or "area" (run on its text area)


class ShellActionProvider(Provider):
    """Every desktop-wide action as a `⌗` door (ruling A), derived from the action registry."""

    def _entries(self) -> tuple[ShellEntry, ...]:
        manager = getattr(self.screen, "_manager", None)
        return shell_entries(manager.workspace_count if manager is not None else 0)

    async def discover(self) -> Hits:
        for entry in self._entries():
            yield DiscoveryHit(entry.name, self._run(entry), text=entry.name, help=entry.help)

    async def search(self, query: str) -> Hits:
        matcher = self.matcher(query)
        for entry in self._entries():
            score = matcher.match(entry.name)
            if score > 0:
                yield Hit(
                    score,
                    matcher.highlight(entry.name),
                    self._run(entry),
                    text=entry.name,
                    help=entry.help,
                )

    def _run(self, entry: ShellEntry):
        """The palette callback for one shell door.

        The screen is the one handed to the constructor — the workspace the palette was opened
        from — so the namespace is fixed at discovery, like every other target here. The Quit
        row runs on the app (its action is §7's single shutdown path, `q`/`ctrl+q`'s own method);
        everything else runs on the screen, which owns the methods the registry names.
        """
        app = self.app
        screen = self.screen

        async def run() -> None:
            namespace = app if entry.namespace == "app" else screen
            await actions.run(app, entry.action, namespace)

        return run


class ContextActionProvider(Provider):
    """The focused window's own actions as `<Window> ▸ <action>` rows (ruling B).

    Discovery asks the WM for its **active record** — the window the keyboard was on when the
    palette opened; the WM's pointer is not moved by the palette screen itself (a modal above
    the desktop changes no window's active state), so this *is* the focused app, captured. No
    record, or a body that answers no `palette_actions()`, yields no hits: the bare desktop and
    every app without the hook list nothing here (both states are guard-tested).
    """

    def _entries(self) -> tuple[ContextEntry, ...]:
        screen = self.screen
        manager = getattr(screen, "_manager", None)
        record = manager.active if manager is not None else None
        if record is None or record.content is None:
            return ()
        hook = getattr(record.content, "palette_actions", None)
        if not callable(hook):
            return ()  # the app contributes nothing — the duck-hook contract, ruling B
        try:
            items = hook()
        except Exception as error:  # noqa: BLE001 - a bad hook is the app's bug, not the palette's
            LOG.warning("palette: %s palette_actions raised %s", record.app_id, type(error).__name__)
            return ()
        return context_entries(record, items)

    async def discover(self) -> Hits:
        for entry in self._entries():
            yield DiscoveryHit(entry.name, self._run(entry), text=entry.name, help=CONTEXT_HELP)

    async def search(self, query: str) -> Hits:
        matcher = self.matcher(query)
        for entry in self._entries():
            score = matcher.match(entry.name)
            if score > 0:
                yield Hit(
                    score,
                    matcher.highlight(entry.name),
                    self._run(entry),
                    text=entry.name,
                    help=CONTEXT_HELP,
                )

    def _refuse(self, entry: ContextEntry, reason: str) -> None:
        """One bounded notification per refused run — loud, named, and it acts on nothing (§6).

        `reason` is the translated sentence; the window title is data inserted into it (titles
        carry user paths, so the notification bridge keeps `markup=False` as always, §9).
        """
        self.screen.notify_service.push(_("Palette"), reason, "warning", source="palette")

    def _run(self, entry: ContextEntry):
        """The palette callback: resolve the CAPTURED window, then run on it or refuse.

        The closed case is real because palette commands run after the palette closes: close
        the editor window and open something else, and the queued "Editor ▸ Copy" must find no
        record — refuse by name, never act through whatever holds the keyboard instead (R2).
        """
        app = self.app
        screen = self.screen

        async def run() -> None:
            manager = getattr(screen, "_manager", None)
            record = manager.record(entry.record_id) if manager is not None else None
            if record is None or record.content is None:
                self._refuse(
                    entry,
                    _("the {window} window closed before the command ran — nothing was done")
                    .format(window=entry.title),
                )
                return
            view = record.content
            namespace = getattr(view, "area", None) if entry.scope == "area" else view
            if namespace is None:
                # The window stands but the surface the row was discovered on is gone (an app
                # that rebuilt its text area): same honesty, different sentence.
                self._refuse(
                    entry,
                    _("{window} no longer has a text area — nothing was done")
                    .format(window=entry.title),
                )
                return
            await actions.run(app, entry.action, namespace)

        return run


__all__ = [
    "CONTEXT_DIVIDER",
    "CONTEXT_HELP",
    "ContextActionProvider",
    "RAIL_ACTION",
    "SHELL_PREFIX",
    "ShellActionProvider",
    "ShellEntry",
    "context_entries",
    "shell_entries",
    "shell_supplements",
]
