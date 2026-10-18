"""Top status strip (§2: panel.py).

One row, one line, one write per change. P0 laid out hostname, clock and terminal identity; P2 adds the
load average and free memory that §12 asks the panel to show, pushed in by the workspace from the system
service's cached snapshot — the panel never reads `/proc` itself (§1: services own the outside world).

Post-P23 enhancement: the clock left this row for the taskbar's bottom-right (`shell/taskbar.py:ClockChip`)
— moved, not duplicated. `shell.show_clock` gates the chip there; the panel composes without it.
"""

from __future__ import annotations

import os
import socket

from typing import TYPE_CHECKING, Optional

from rich.markup import escape
from textual.widgets import Static

from nhsd.util.i18n import _
from nhsd.util.text import fit, human_bytes, strip_control

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.services.system import SystemSnapshot


def terminal_identity() -> str:
    """What we know about the terminal, without trusting ``$TERM`` (§7)."""
    term = strip_control(os.environ.get("TERM", "")) or "?"
    color = strip_control(os.environ.get("COLORTERM", ""))
    return f"{term}+{color}" if color else term


class DesktopPanel(Static):
    """One non-wrapping line. ``refresh_text`` only writes when the text actually changed (§8).

    The panel is a normal-flow widget at the top of the screen (§4: no dock layout in 8.2.8, and
    overlaying the panel would force every window to recompute its height).
    """

    DEFAULT_CSS = """
    DesktopPanel {
        height: 1;
        padding: 0 1;
        background: $panel;
        color: $text;
    }
    """

    def __init__(
        self,
        *,
        show_hostname: bool,
        show_terminal_info: bool,
        show_metrics: bool = True,
    ) -> None:
        super().__init__("nhsd")
        self._show_hostname = show_hostname
        self._show_terminal_info = show_terminal_info
        self._show_metrics = show_metrics
        self._hostname = strip_control(socket.gethostname()).split(".")[0] or _("host")
        self._metrics: "Optional[SystemSnapshot]" = None
        self._last_text = ""
        self.updates = 0

    def set_metrics(self, snapshot: "Optional[SystemSnapshot]") -> None:
        """Called by the workspace on each sample. Nothing is fetched here (§1)."""
        self._metrics = snapshot
        self.refresh_text()

    def build_text(self) -> str:
        parts = [f"[b]nhsd[/] {escape(self._version())}"]
        if self._show_hostname:
            parts.append(escape(self._hostname))
        if self._show_terminal_info:
            parts.append(escape(terminal_identity()))
        parts.extend(self.build_metrics())
        return "  ".join(parts)

    def build_metrics(self) -> list[str]:
        """Load and free memory, or nothing at all until the first sample lands."""
        if not self._show_metrics or self._metrics is None:
            return []
        snapshot = self._metrics
        out = []
        # Each entry is a fixed label template with one measured number inserted after
        # translation — the number is data, the words are the marked surface (§13).
        if snapshot.load is not None:
            out.append(_("load {value}").format(value=f"{snapshot.load[0]:.2f}"))
        if snapshot.memory_available is not None:
            out.append(_("mem {value}").format(value=human_bytes(snapshot.memory_available)))
        if snapshot.cpu_percent is not None:
            out.append(_("cpu {value}").format(value=f"{snapshot.cpu_percent:.0f}%"))
        return out

    @staticmethod
    def _version() -> str:
        from nhsd import __version__  # local import keeps module import cost low (§8)

        return __version__

    def refresh_text(self) -> None:
        text = self.build_text()
        if text == self._last_text:
            return  # diff-before-update: a tick that changed nothing emits no bytes
        width = max(1, self.size.width or 80)
        self._last_text = text
        self.updates += 1
        self.update(fit(text, width))
