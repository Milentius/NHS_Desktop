"""The only UI permitted below the minimum supported terminal size (§4, §14 decision 3).

Rather than letting the desktop render badly, the whole workspace is covered by this screen. Nothing
here knows about windows, so no widget ever has to reason about degenerate geometry.

The actual size is handed in by the app-level gate instead of being read back from ``Screen.size``:
that property needs a mounted screen with an active app, and this screen has to be able to build its
text before it is on screen at all.
"""

from __future__ import annotations

from textual.geometry import Size
from textual.screen import Screen
from textual.widgets import Static

from nhsd.util.i18n import _


class TooSmallScreen(Screen):
    """Shows required vs actual size and the keys that still work.

    The app's own priority binding on ``q`` covers quitting from here, so no screen bindings are
    declared: one quit path, one owner (§1).
    """

    DEFAULT_CSS = """
    TooSmallScreen {
        background: $surface;
    }
    TooSmallScreen > #too-small-body {
        width: 1fr;
        height: 1fr;
        align: center middle;
    }
    """

    def __init__(self, min_cols: int, min_rows: int, actual: Size | None = None) -> None:
        super().__init__()
        self._min_cols = min_cols
        self._min_rows = min_rows
        self._actual = actual
        self._last_text = ""

    def compose(self):
        yield Static(self.build_text(), id="too-small-body")

    def build_text(self) -> str:
        width = self._actual.width if self._actual else 0
        height = self._actual.height if self._actual else 0
        cols = width or "?"
        rows = height or "?"
        # P9's key audit: on 8.2.8 `ctrl+c` is the *copy* chord (App routes it to a quit hint,
        # never an exit), so the honest exit keys are the ones actually bound: `q` and `ctrl+q`.
        # The `{cols}`/`{rows}` slots are measured sizes (data); only the wording is marked.
        return (
            _("[b red]Terminal too small[/]\n\n")
            + _("  nhsd needs at least [b]{cols} x {rows}[/] columns x rows.\n").format(
                cols=self._min_cols, rows=self._min_rows
            )
            + _("  This terminal is [b]{cols} x {rows}[/].\n\n").format(cols=cols, rows=rows)
            + _("  Enlarge the window, or use a wider SSH client.\n")
            + _("  [b]q[/] quit    [b]ctrl+q[/] quit\n\n")
            + _("[dim]The desktop returns automatically once the terminal is large enough.[/]")
        )

    def on_resize(self, event) -> None:
        """Keep the reported size honest, but only write when the text changes (§8).

        Recovering past the floor is not this screen's decision — the app-level gate owns it (§7).
        """
        self._actual = event.size
        text = self.build_text()
        if text == self._last_text:
            return
        self._last_text = text
        self.query_one("#too-small-body", Static).update(text)

    def on_mount(self) -> None:
        self._last_text = self.build_text()
