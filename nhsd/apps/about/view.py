"""The about / capabilities view (§2 apps/about, §9 auditability).

§9 asks for a panel that states what the desktop can touch, because "it runs as me on my machine" is
only reassuring when someone can read the list. It also earns its keep as the reference app: the
simplest thing that opens in a window, driven by the service boundary.

`build_report` is pure — text in, text out — so the content is testable without mounting a widget.
Everything that came from outside is escaped: a hostname, a path or a distro name is data, never markup
(§9).
"""

from __future__ import annotations

import platform
import sys
from typing import TYPE_CHECKING, Optional, Sequence

from rich.markup import escape
from textual.widgets import Static

from nhsd import __version__
from nhsd.services.launcher import Launch
from nhsd.settings import Config
from nhsd.util import paths

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.services.system import SystemSnapshot

HEADING = "[b]{}[/b]"
DIM = "[dim]{}[/dim]"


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

    lines.append(HEADING.format("This machine"))
    if snapshot is None:
        lines.append(DIM.format("no sample taken yet"))
    else:
        lines.append(f"  {escape(snapshot.system_name)} on {escape(snapshot.hostname)}")
        lines.append(f"  {snapshot.cores or '?'} cores, load {escape(_format_load(snapshot))}")
        if snapshot.uptime_seconds is not None:
            lines.append(f"  up {_format_uptime(snapshot.uptime_seconds)}")
    lines.append("")

    lines.append(HEADING.format("What nhsd reads and writes (§9)"))
    lines.append(f"  config   {escape(str(config_source or paths.config_file()))}")
    lines.append(f"  system   {escape(_system_config_note())}")
    lines.append(f"  state    {escape(str(paths.user_state_dir()))} (session, P7)")
    lines.append(f"  cache    {escape(str(paths.user_cache_dir()))} (logs, owner-only)")
    lines.append(f"  data     {escape(str(paths.user_data_dir()))} (trash, P4)")
    lines.append(DIM.format("  it runs as you, never elevated, and owns no login or authentication (§7)"))
    lines.append("")

    lines.append(HEADING.format("Keys"))
    lines.append(DIM.format("  ? for the full list · ctrl+r runs a command · ctrl+w closes a window"))
    lines.append("")

    lines.append(HEADING.format("Children this desktop started"))
    if not children:
        lines.append(DIM.format("  none right now"))
    for launch in children:
        state = escape(launch.state.value)
        pid = launch.pid if launch.pid is not None else "-"
        lines.append(f"  {pid:>7}  {state:<8} {escape(launch.command)}")
    lines.append(DIM.format("  argv is stored as given; no shell is involved (§9)"))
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
    """Re-renders when the launcher's child list changes — the only live part of this view."""

    window_title = "About nhsd"

    DEFAULT_CSS = """
    AboutView {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
        overflow-y: auto;
    }
    """

    def __init__(self, config: Config, *, system=None, launcher=None) -> None:
        super().__init__("")
        self._config = config
        self._system = system
        self._launcher = launcher
        self._last_text = ""

    def on_mount(self) -> None:
        self.render_report()
        # Services fan out through Signal and the owner must be a DOMNode (§1 rule 2, §0 addendum).
        # Each subscription is independent so one missing service never silences the other.
        if self._launcher is not None:
            self._launcher.processes_changed.subscribe(self, self._changed)
        if self._system is not None:
            self._system.system_changed.subscribe(self, self._changed)

    def on_unmount(self) -> None:
        if self._launcher is not None:
            self._launcher.processes_changed.unsubscribe(self)
        if self._system is not None:
            self._system.system_changed.unsubscribe(self)

    def _changed(self, _value: object) -> None:
        self.render_report()

    def render_report(self) -> None:
        snapshot = self._system.snapshot if self._system is not None else None
        children = self._launcher.launches if self._launcher is not None else ()
        text = build_report(
            self._config, snapshot, children, config_source=self._config_source()
        )
        if text == self._last_text:
            return  # §8: a tick that changed nothing must emit no bytes
        self._last_text = text
        self.update(text)

    def _config_source(self) -> str:
        screen = self.screen
        return getattr(screen, "config_source", "") or ""
