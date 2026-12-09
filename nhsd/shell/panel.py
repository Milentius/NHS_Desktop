"""Top status strip (§2: panel.py).

One row, two sections. The left half proves what the desktop is — version, host, terminal
identity, and the load/mem/cpu numbers §12 asks the panel to show, pushed in by the workspace
from the system service's cached snapshot; the panel never reads `/proc` itself (§1: services
own the outside world). The right half is the session hint line: the `ws n/m · q quit · ? help
· ctrl+p apps+actions · ctrl+r run` sentence that led the bottom strip from P0 until the layout
refactor moved it up here — plus, since the 2026-12-03 relocation, the `⏻ session` door that
took the `cfg …` text's position at the row's far right (owner decision, recorded in
`architecture/development-notes.md`: a machine-power affordance belongs in the deliberate
corner of the top bar, not one stray click from the window buttons; the config-source *fact*
lives on in About's report and the Control Panel's status line).
`DesktopPanel` composes `#panel-info` (auto), `PanelHints` (`1fr`, `overflow-x: hidden`) and
`SessionButton` (auto): the hint line is the row's only stretchable child, so its *tail* is
what yields — inside its own box, exactly the discipline `#window-buttons` keeps in the strip
below (the old `#panel-gap` did the yielding job; the session door now needs it done *behind*
the chips' side, so the gap was retired rather than let the door clip).

Still one row of content, one write per change, normal flow, no dock (§4) — plus, since the
desktop-tiles enhancement, one row of *space* under it (`margin-bottom`): the panel and the
tile grid share `$panel`, and without the separator the top bar and the grid's first row
painted as one band.

Post-P23 enhancement: the clock left this row for the taskbar's bottom-right
(`shell/taskbar.py:ClockChip`) — moved, not duplicated. `shell.show_clock` gates the chip
there; the panel composes without it.
"""

from __future__ import annotations

import os
import socket

from typing import TYPE_CHECKING, Optional

from rich.markup import escape
from textual.containers import Horizontal
from textual.message import Message
from textual.widgets import Static

from nhsd.util.i18n import _
from nhsd.util.text import human_bytes, strip_control

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nhsd.services.system import SystemSnapshot


def terminal_identity() -> str:
    """What we know about the terminal, without trusting ``$TERM`` (§7)."""
    term = strip_control(os.environ.get("TERM", "")) or "?"
    color = strip_control(os.environ.get("COLORTERM", ""))
    return f"{term}+{color}" if color else term


# P3 turned the palette into the launcher (§11), so this names `ctrl+p` rather than the three app
# keys: one hint that reaches every app. C3 ruling R1 made it the desktop's *action* surface too —
# the palette now answers apps, shell doors and the focused window's own rows — so the hint says so
# (the wording C3 parked for C4, corrected here). The rest of the keys are documented in the Help
# app, which `?` opens since C4 ruling R1 retired the overlay.
# At the 80x24 floor the row also carries the config path, so the hint line has to stay short (§7).
HINTS = _("[b]q[/] quit · [b]?[/] help · [b]ctrl+p[/] apps+actions · [b]ctrl+r[/] run")


class PanelHints(Static):
    """The session hint line — the top bar's right section since the layout refactor.

    Moved from `taskbar.py` whole, not rewritten: the words changed owner, not content, and
    the two ways to update them stay the workspace's calls (`set_context` for the config
    source and the debug flag, `set_workspace` for the `ws n/m` marker — both event-driven,
    never polled, §8). Like every strip widget it writes only when something actually changed.

    The 2026-12-03 relocation dropped the ` cfg …` tail: `SessionButton` takes that position
    at the row's right end. `set_context` still *accepts and stores* the source (the P0
    surface is unchanged in signature), and the config-source fact is not lost — About
    reports it (`apps/about`: the `config_source` line of `build_report`) and the Control
    Panel prints the write target on its status line (`apps/settings/view.py:_status_text`,
    `saved to {path}`).
    """

    DEFAULT_CSS = """
    PanelHints {
        /* Since 2026-12-03 the row's *only* stretchable child, taking the squeeze so the
           session door behind it is reachable at every width the WM can deliver — the
           `#window-buttons` doctrine one storey up. `overflow-x: hidden` clips the text's
           tail inside this box (the head — `ws n/m`, `q quit` — survives), which is exactly
           how the old in-strip box behaved before the 2026-10-18 gap took over the job. */
        width: 1fr;
        height: 1;
        overflow-x: hidden;
    }
    """

    def __init__(self) -> None:
        super().__init__(HINTS)
        self._source = ""
        self._debug = False
        # P7: which workspace is on screen. None until the shell says so — a single-workspace
        # desktop (the WM default, and every pre-P7 test) shows no indicator at all.
        self._workspace: Optional[tuple[int, int]] = None

    def set_context(self, *, source: str | None, debug: bool) -> None:
        """Record the config source and the debug flag (the P0 surface, signature unchanged).

        Since 2026-12-03 the source is *stored but not painted* — the ` cfg …` tail became
        the `⏻ session` door's position (§1: what the panel shows is the screen's business;
        the path itself reaches the user through About and the Control Panel status line).
        The debug marker still lands here: `build_text` reads both, exactly as before.
        """
        # The path in `source` stays machine data (§9) — and since 2026-12-03 it is stored,
        # never painted here; only the fallback *word* is a fixed UI label.
        self._source = str(source) if source else _("defaults only")
        self._debug = debug
        self.refresh_text()

    def set_workspace(self, index: int, count: int) -> None:
        """Name the workspace the desktop is showing (§4: the hint follows the active one).

        §11 P20 tried adding a `· tiled` marker here and took it out again, measured: every
        word appended to the hint line is a cell taken from what the row can show — the
        arrangement is therefore said by the keys (`?`), by the notification when tiling is
        refused, and by the session file, not by this line (`test_tiling.py` keeps that pin).
        """
        self._workspace = (index, count) if count > 1 else None
        self.refresh_text()

    def build_text(self) -> str:
        marker = f" [yellow]{_('debug')}[/]" if self._debug else ""
        head = ""
        if self._workspace is not None:
            index, count = self._workspace
            head = _("[b]ws {current}/{total}[/b] · ").format(current=index + 1, total=count)
        # 2026-12-03: the ` · cfg:<path>` tail left this line — the session door took its
        # position (§11 record in development-notes.md); the source lives on in About and
        # the Control Panel status line, so nothing stored here is painted.
        return f"{head}{HINTS}{marker}"

    def refresh_text(self) -> None:
        self.update(self.build_text())


class SessionButton(Static):
    """§11 P8: the door to the session menu (restart / suspend / reboot / power off).

    Moved from `shell/taskbar.py` whole on 2026-12-03 (owner decision, recorded in
    `architecture/development-notes.md`): on the bottom row the machine-power door sat one
    stray click away from the window buttons; the top panel's far corner — where the `cfg …`
    text used to sit — is deliberate access. The relocation moved the *position*, not the
    policy: one small button, because the actions behind it are *chosen in a menu and
    confirmed naming the machine* (§9's individual confirmations and elevation ban are
    untouched), `ctrl+delete` opens the same menu without the mouse (§7: mouse optional),
    and the Help app's Desktop tab names the chord (`?` opens that window since C4 ruling R1
    retired the overlay it used to push).
    """

    DEFAULT_CSS = """
    SessionButton {
        width: auto;
        height: 1;
        padding: 0 1;
    }
    SessionButton:hover {
        background: $boost;
    }
    """

    LABEL = "⏻ " + _("session")

    class Clicked(Message):
        """Post up, never act sideways (§1): the screen owns menus, the strip owns clicks."""

    def __init__(self) -> None:
        super().__init__(self.LABEL)

    def on_mouse_down(self, event) -> None:
        self.post_message(SessionButton.Clicked())


class DesktopPanel(Horizontal):
    """One non-wrapping row: identity left, the hint line stretching, the session door right.

    ``refresh_text`` only writes when the text actually changed (§8); the hint child writes
    only when the shell says something changed. The panel is a normal-flow widget at the top
    of the screen (§4: no dock layout in 8.2.8, and overlaying the panel would force every
    window to recompute its height).

    Constructor children since the 2026-12-03 relocation: `#panel-info` (auto), `PanelHints`
    (`1fr`, the child that takes the squeeze) and `SessionButton` (auto, the far-right door).
    The old `#panel-gap` is retired — with a machine-power door at the row's end, the hint
    line itself must be what yields (the bottom strip's own doctrine, one storey up), and a
    gap plus an auto hint line would have clipped the door off the edge at the §7 floor
    (measured: a trailing `width: auto` child lands at row width 0 when the row is tight).
    """

    DEFAULT_CSS = """
    DesktopPanel {
        height: 1;
        padding: 0 1;
        /* Post-P23 enhancement: one row of screen background between the strip and the
           desktop body. Both the panel and the tile grid wear `$panel`, so without a gap
           the top bar and the first tile row painted as one band and the strip stopped
           reading as a strip. The separator is an empty row — margin is not content, the
           panel stays one row, and the `1fr` window layer absorbs the cell. */
        margin-bottom: 1;
        background: $panel;
        color: $text;
    }
    DesktopPanel > #panel-info {
        width: auto;
        height: 1;
    }
    """

    def __init__(
        self,
        *,
        show_hostname: bool,
        show_terminal_info: bool,
        show_metrics: bool = True,
    ) -> None:
        super().__init__()
        self._show_hostname = show_hostname
        self._show_terminal_info = show_terminal_info
        self._show_metrics = show_metrics
        self._hostname = strip_control(socket.gethostname()).split(".")[0] or _("host")
        self._metrics: "Optional[SystemSnapshot]" = None
        self._last_text = ""
        self.updates = 0
        # Constructor children (the `#start-box > Static` lesson): the `>` selectors match and
        # the workspace can reach both sections before the first frame.
        self.info = Static("", id="panel-info")
        self.hints = PanelHints()
        self.session = SessionButton()

    def compose(self):
        yield self.info
        yield self.hints
        yield self.session

    # -- P0-compatible surface -------------------------------------------------------

    def set_context(self, *, source: Optional[str], debug: bool) -> None:
        """The hint line's context, handed down from the workspace (§1: the screen speaks).

        The source arrives for the panel to *hold* (P0 surface); since 2026-12-03 the hint
        line no longer paints it — the session door took that position.
        """
        self.hints.set_context(source=source, debug=debug)

    def set_workspace(self, index: int, count: int) -> None:
        self.hints.set_workspace(index, count)

    def set_metrics(self, snapshot: "Optional[SystemSnapshot]") -> None:
        """Called by the workspace on each sample. Nothing is fetched here (§1)."""
        self._metrics = snapshot
        self.refresh_text()

    def build_text(self) -> str:
        """The left section's identity line — version, host, terminal, metrics; never the hints."""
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
        self._last_text = text
        self.updates += 1
        self.info.update(text)
