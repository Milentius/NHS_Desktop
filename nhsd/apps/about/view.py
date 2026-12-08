"""The about / capabilities view (§2 apps/about, §9 auditability, §11 P13).

§9 asks for a panel that states what the desktop can touch, because "it runs as me on my machine"
is only reassuring when someone can read the list. It also earns its keep as the reference app: the
simplest thing that opens in a window, driven by the service boundary.

P13 closes the two rows §9 left open and adds the answer §7 wanted reachable from inside the app:

* **Watched directories** — read live from each open window's *actual* `DirectoryWatch` state
  through a generic duck hook (`watched_directories()`, the same protocol family as P7's
  `save_state`), never from config guesses and never a mirrored list.
* **Capabilities readout** — the detected colour tier *from the same source `--version` prints*
  (`services/theme.py`), plus mouse (terminfo `kmous`), synchronized output (Textual's own DEC
  2026 negotiation flag), and `TERM`/`COLORTERM` as this environment actually carries them. No
  new CLI flag (§14 decision 1): the debug answer lives here.

`build_report` stays pure — text in, text out — so the content is testable without mounting a
widget; `capability_rows`/`watched_rows` are the thin readers that turn live state into those
text arguments. Everything that came from outside is escaped: a hostname, a path or a distro
name is data, never markup (§9).

The panel is an audit *read-out*: it lists what this desktop is touching and thinks it can do,
which is not the same claim as an OS security boundary — it says so on its own footer, because
a list that overstates itself is worse than no list (§9's legibility, stated honestly).
"""

from __future__ import annotations

import os
import platform
import sys
from typing import TYPE_CHECKING, Optional, Sequence

from rich.markup import escape
from textual.widgets import Static

from nhsd import __version__
from nhsd.services.launcher import Launch
from nhsd.settings import Config
from nhsd.util import paths
from nhsd.util.i18n import _
from nhsd.util.text import fit, strip_control

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.services.system import SystemSnapshot
    from nhsd.services.theme import ThemeService
    from nhsd.wm.manager import WindowManager

HEADING = "[b]{}[/b]"
DIM = "[dim]{}[/dim]"

#: (label, value, note) triples for the capabilities section; the note names the *source*,
#: because "unknown" and "not applicable" must never read alike (§7).
CapabilityRow = tuple[str, str, str]
#: (path, where) pairs for the watched-directory section.
WatchedRow = tuple[str, str]

_mouse_state: dict[str, str] = {}


def safe_markup(text: object) -> str:
    """Data → markup-inert text, for rows built from anything this process did not author.

    Three rules, each bought by measurement: strip control characters first (§9 — a terminal
    acts on bytes), escape *every* square bracket, not Rich's tag-shaped subset — Rich 15's
    `escape()` leaves `[<` alone (the class after `[` is `[a-z#/@]`), and Textual 8.2.8's
    markup parser then swallows it and everything up to the following closing tag (measured:
    the `kmous` byte string broke the whole capability section); and stringify first,
    because an audit row may hand over a `Path`.
    """
    return strip_control(str(text)).replace("[", r"\[")


def mouse_capability(term: str) -> str:
    """What the terminal's own terminfo says about mouse reporting — the §7 `kmous` question.

    stdlib `curses` is the only thing that can answer it without trusting `$TERM`'s name or
    spawning `infocmp` (argv executes nowhere outside the launcher, §5). The read happens once
    per distinct `TERM` value per process and is memoised: ncurses keeps *global* state, so a
    second `setupterm` for a different terminal can silently retain the first one's tables —
    the honest shape is "this process read its environment once at presentation time", which
    is exactly what the desktop does (the environment never changes mid-run).

    Unknown or unreadable is reported as `unknown`, never guessed (§7).
    """
    if not term or term in ("dumb", "unknown"):
        return f"none (TERM={term or 'unset'})"
    cached = _mouse_state.get(term)
    if cached is not None:
        return cached
    result = "unknown (terminfo unreadable)"
    try:
        import curses

        curses.setupterm(term, 0)
        kmous = curses.tigetstr("kmous")
        if kmous is None:
            result = "no mouse entry in terminfo"
        elif b"\x1b[<" in kmous:
            result = r"SGR (kmous=\E[<)"
        else:
            result = "legacy (not SGR)"
    except Exception:  # noqa: BLE001 - a missing/broken terminfo is an answer, not a crash (§6)
        pass
    _mouse_state[term] = result
    return result


def capability_rows(
    theme: Optional["ThemeService"],
    *,
    app: object = None,
    env: Optional[dict[str, str]] = None,
    config: Optional[Config] = None,
) -> list[CapabilityRow]:
    """The live capability readout, from the sources that are already authoritative (§7, P13).

    Pure of side effects except the `kmous` memoisation; every value names where it came from,
    so "detected", "configured" and "not negotiated" stay three different words. `app` is
    duck-typed for the two facts only Textual owns — the driver class and its DEC 2026 flag —
    via `getattr`, the same measured access `WorkspaceScreen._terminal_handoff` uses.
    """
    environ = os.environ if env is None else env
    term = strip_control(environ.get("TERM", ""))
    colorterm = strip_control(environ.get("COLORTERM", ""))

    # One source of truth for the tier (§11 P13): the theme service's answer — override first,
    # else Rich's detection — *is* what `--version` prints (`__main__.detected_colour_system`
    # calls the same `detect_capability`), and what the renderer downgrades against.
    if theme is None:
        tier, tier_note = "unknown", _("no theme service mounted")
    else:
        tier = theme.capability.value
        override = theme.color_system_override
        if override:
            tier_note = _("configured override {value} (theme.color_system)").format(value=override)
        else:
            tier_note = _("detected via Rich; `--version` prints this value")

    driver_name = type(getattr(app, "_driver", None)).__name__ if app is not None else ""
    headless = "Headless" in driver_name
    if getattr(app, "_sync_available", False):
        sync = _("supported (DEC 2026 answered)")
    elif headless or app is None:
        sync = _("not negotiated (headless driver)")
    else:
        sync = _("not confirmed (no DEC 2026 answer yet)")

    rows: list[CapabilityRow] = [
        (_("colour tier"), tier, tier_note),
        (_("mouse (kmous)"), mouse_capability(term), _("terminfo read of this desktop's TERM")),
        (_("synchronized out"), sync, _("Textual's DEC 2026 capability reply")),
        ("TERM", term or "unset", _("desktop environment (as seen)")),
        ("COLORTERM", colorterm or "unset", _("desktop environment (as seen)")),
    ]
    if config is not None:
        # §14: `terminal.mode` decides which *face* a child terminal gets; its TERM claim is
        # per-tier by `child_terminal` and shown next to any open Terminal window below.
        rows.append((_("terminal mode"), config.terminal.mode, _("config: which face ctrl+t opens")))
    return rows


def child_capability_rows(manager: Optional["WindowManager"]) -> list[CapabilityRow]:
    """What each open Terminal window tells *its* pty child — read through the generic hook.

    Duck-typed like `save_state`/`close_requested` (§3): the shell never names an app, a body
    that can answer `child_environment()` answers. An empty list is the honest "no terminal
    window is open", never a guess about what one would say.
    """
    if manager is None:
        return []
    rows: list[CapabilityRow] = []
    for record in manager.records:
        reporter = getattr(record.content, "child_environment", None)
        if callable(reporter):
            try:
                # Raw data out of the hook; `build_report` applies `safe_markup` on display (§9).
                rows.append(
                    (_("child: {title}").format(title=record.title), str(reporter()), _("this window's pty claim"))
                )
            except Exception:  # noqa: BLE001 - a broken audit hook reads as unknown (§6)
                rows.append((_("child: {title}").format(title=record.title), _("unknown"), _("hook raised")))
    return rows


def watched_rows(manager: Optional["WindowManager"]) -> list[WatchedRow]:
    """The §9 row P4 left unfinished: directories *actually* watched, read live from each
    window's `DirectoryWatch` through the generic `watched_directories()` hook.

    No watcher, poller or copy exists for this display — it reads the state the file monitor
    itself holds, at every repaint the view already does.
    """
    if manager is None:
        return []
    rows: list[WatchedRow] = []
    for record in manager.records:
        reporter = getattr(record.content, "watched_directories", None)
        if callable(reporter):
            try:
                for path in reporter():
                    rows.append((str(path), record.title))
            except Exception:  # noqa: BLE001 - a broken audit hook reads as unknown (§6)
                rows.append((f"{record.title}: unknown (hook raised)", record.title))
    return rows


def _dependency_versions() -> str:
    from importlib import metadata

    parts = []
    for package in ("textual", "rich"):
        try:
            parts.append(f"{package} {metadata.version(package)}")
        except metadata.PackageNotFoundError:  # pragma: no cover - impossible in the venv
            parts.append(f"{package} not installed")
    return ", ".join(parts)


def build_report(
    config: Config,
    snapshot: Optional["SystemSnapshot"] = None,
    children: Sequence[Launch] = (),
    *,
    config_source: str = "",
    watched: Sequence[WatchedRow] = (),
    capabilities: Sequence[CapabilityRow] = (),
) -> str:
    """The whole about text. Markup-safe: every external value is escaped first."""
    lines: list[str] = [HEADING.format(f"nhsd {escape(__version__)}")]
    lines.append(
        DIM.format(
            f"python {escape(platform.python_version())} on {escape(sys.platform)} "
            f"({escape(platform.machine())})"
        )
    )
    lines.append(DIM.format(f"deps: {escape(_dependency_versions())} — two declared, nothing else"))
    lines.append("")

    lines.append(HEADING.format(_("This machine")))
    if snapshot is None:
        lines.append(DIM.format(_("no sample taken yet")))
    else:
        lines.append(f"  {escape(snapshot.system_name)} on {escape(snapshot.hostname)}")
        lines.append(
            "  " + _("{cores} cores, load {load}").format(
                cores=snapshot.cores or "?", load=escape(_format_load(snapshot))
            )
        )
        if snapshot.uptime_seconds is not None:
            lines.append("  " + _("up {uptime}").format(uptime=_format_uptime(snapshot.uptime_seconds)))
    lines.append("")

    lines.append(HEADING.format(_("What nhsd reads and writes (§9)")))
    lines.append(f"  config   {escape(str(config_source or paths.config_file()))}")
    lines.append(f"  system   {escape(_system_config_note())}")
    lines.append(f"  state    {escape(str(paths.user_state_dir()))} (session, P7)")
    lines.append(f"  cache    {escape(str(paths.user_cache_dir()))} (logs, owner-only)")
    lines.append(f"  data     {escape(str(paths.user_data_dir()))} (trash, P4)")
    lines.append(DIM.format(_("  it runs as you, never elevated, and owns no login or authentication (§7)")))
    lines.append("")

    lines.append(HEADING.format(_("Watched directories (§9)")))
    if not watched:
        lines.append(DIM.format(_("  none right now — no open Files window is watching a directory")))
    for path, where in watched:
        # §9 sanitised at display: a filename *is* untrusted input, and unlike argv there is no
        # service-side strip for it (`FilesView.watched_directories` reports raw paths), so the
        # audit row goes through `safe_markup` — strip, escape every bracket, never render (§9).
        lines.append(f"  {fit(safe_markup(path), 38):<38} {DIM.format(safe_markup(where))}")
    lines.append(
        DIM.format(
            _(
                "  one `DirectoryWatch` per Files window, the directory in view only (§8); "
                "this row reads the watcher's own state"
            )
        )
    )
    lines.append("")

    if capabilities:
        lines.append(HEADING.format(_("Terminal capabilities (§7 — in-app, not a new flag)")))
        for label, value, note in capabilities:
            # Same rule as the watched rows above: labels/values reach the screen as data, and
            # a duck hook (P16's future bodies included) is an untrusted producer (§9).
            lines.append(
                f"  {safe_markup(label):<16} {safe_markup(value)}  "
                f"{DIM.format(safe_markup(note))}"
            )
        lines.append(
            DIM.format(
                _(
                    "  the colour tier is the value `nhsd --version` prints and the theme downgrade "
                    "applies — one detection (§7)"
                )
            )
        )
        lines.append("")

    lines.append(HEADING.format(_("Keys")))
    lines.append(
        DIM.format(
            _(
                "  ? for the full list · ctrl+r runs a command · ctrl+w closes a window · "
                "the taskbar ▲ chip opens the notification history"
            )
        )
    )
    lines.append("")

    lines.append(HEADING.format(_("Children this desktop started")))
    if not children:
        lines.append(DIM.format(_("  none right now")))
    for launch in children:
        state = escape(launch.state.value)
        pid = launch.pid if launch.pid is not None else "-"
        lines.append(f"  {pid:>7}  {state:<8} {escape(launch.command)}")
    lines.append(DIM.format(_("  argv is stored as given; no shell is involved (§9)"))
    )
    lines.append(
        DIM.format(
            _(
                "  this is the desktop's own read-out of what it touches and detects — not an OS "
                "security boundary; everything here runs with your full rights (§9)"
            )
        )
    )
    return "\n".join(lines)


def _system_config_note() -> str:
    dirs = paths.system_config_dirs()
    return ", ".join(str(directory) for directory in dirs)


def _format_load(snapshot: "SystemSnapshot") -> str:
    if snapshot.load is None:
        return "?"
    return " ".join(f"{value:.2f}" for value in snapshot.load)


def _format_uptime(seconds: float) -> str:
    minutes = int(seconds // 60)
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


class AboutView(Static):
    """Re-renders when the launcher's child list changes — the only live part of this view.

    P13 adds two more existing-signal triggers to that contract: the window manager's
    `windows_changed` (open/close is exactly what adds or removes a watched directory) and
    the notify service is *not* subscribed — an audit panel does not repaint on notifications,
    and the system tick already repaints it anyway.
    """

    window_title = _("About nhsd")

    DEFAULT_CSS = """
    AboutView {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
        overflow-y: auto;
    }
    """

    def __init__(
        self,
        config: Config,
        *,
        system=None,
        launcher=None,
        theme=None,
        manager: Optional["WindowManager"] = None,
    ) -> None:
        super().__init__("")
        self._config = config
        self._system = system
        self._launcher = launcher
        # P13: the two things the audit rows are read *from* — the capability source of truth
        # and the live window set. Both are handed in by the factory (§3: the context is an
        # app's only view of the desktop); neither is re-derived or cached beyond one render.
        self._theme = theme
        self._manager = manager
        self._last_text = ""

    def on_mount(self) -> None:
        self.render_report()
        # Services fan out through Signal and the owner must be a DOMNode (§1 rule 2, §0 addendum).
        # Each subscription is independent so one missing service never silences the other.
        if self._launcher is not None:
            self._launcher.processes_changed.subscribe(self, self._changed)
        if self._system is not None:
            self._system.system_changed.subscribe(self, self._changed)
        if self._manager is not None:
            # An *existing* signal, not a new watch: opening/closing Files changes the watched set,
            # and the WM already signals that for the taskbar (§8: consumers react).
            self._manager.windows_changed.subscribe(self, self._changed)

    def on_unmount(self) -> None:
        if self._launcher is not None:
            self._launcher.processes_changed.unsubscribe(self)
        if self._system is not None:
            self._system.system_changed.unsubscribe(self)
        if self._manager is not None:
            self._manager.windows_changed.unsubscribe(self)

    def _changed(self, _value: object) -> None:
        self.render_report()

    def render_report(self) -> None:
        snapshot = self._system.snapshot if self._system is not None else None
        children = self._launcher.launches if self._launcher is not None else ()
        text = build_report(
            self._config,
            snapshot,
            children,
            config_source=self._config_source(),
            watched=watched_rows(self._manager),
            capabilities=self._capability_rows(),
        )
        if text == self._last_text:
            return  # §8: a tick that changed nothing must emit no bytes
        self._last_text = text
        self.update(text)

    def _capability_rows(self) -> list[CapabilityRow]:
        rows = capability_rows(
            self._theme, app=self.app if self.is_mounted else None, config=self._config
        )
        rows.extend(child_capability_rows(self._manager))
        return rows

    def _config_source(self) -> str:
        screen = self.screen
        return getattr(screen, "config_source", "") or ""
