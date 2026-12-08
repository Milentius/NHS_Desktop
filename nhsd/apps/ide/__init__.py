"""NHS IDE — the tree-plus-tabs Python/Bash window (post-P23 "make it an IDE" pass).

The identity file follows §3 exactly: one `AppSpec` line naming what the IDE is, a factory of
the fixed `factory(context)` shape, and everything else lives in `view.py` and `editing.py` —
still the §2 three-file package. No keyboard chord is invented here (§14: the confirmed
decisions own the keyboard) — the palette and the Start menu are its doors, both reading this
same registry line, and the utilities bucket is where `category="tools"` puts it
(`widgets/startmenu.py`).

The grown-up identity: buffers in tabs, tree-sitter highlighting for the languages Textual
ships queries for (Python and Bash lead), find/replace/goto on the editor's verified chords,
auto-indent on Enter, and Run/Check through the desktop's one launcher door into an in-window
output dock. `accepts_path=True` joins the §11 P14 opener list: **Open with… → NHS IDE** now
lands a file in a new tab (the registry's order keeps the Editor the *default* opener — Files
opens `open_path_targets()[0]`, and `editor` is registered first).
"""

from nhsd.apps import AppSpec
from nhsd.apps.ide.view import IdeView

TITLE = IdeView.window_title


def create(desktop) -> IdeView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    The tree takes the file service's boundary as its root and every read/write goes through
    that same service; run/check ride the same context's launcher. The factory stays the
    window's only entrance to the desktop.
    """
    return IdeView(desktop.files, desktop=desktop)


SPEC = AppSpec(
    id="ide",
    title=TITLE,
    category="tools",
    glyphs=("n", "▩"),
    factory=create,
    # Three panes plus a chip toolbar need more than the WM's 48-column default keeps usable
    # (the tree's 26 cells leave the editor pane about a dozen text cells). 76×22 is the measured
    # size of the redesigned window: 74 content columns are what the toolbar's six one-row chips
    # and the shortcut sheet's five re-flowing columns ask for — the column floor is the longest
    # entry's cells plus its padding, so a wide window shows three entry rows and a narrow one
    # drops to a scrolling column pair (§7: no hard-coded terminal size). 19 content rows leave
    # the editor twelve rows with the dock shut and two with the ten-row dock open, with the
    # separation row, the toolbar row and the shortcut chip row each costing one. The WM clamps
    # both numbers down from here on a smaller terminal. Audited in `tests/test_registry.py`'s
    # geometry pin; measured in `tests/test_ide.py`.
    default_size=(76, 22),
    accepts_path=True,  # §11 P14: "Open with…" lists this IDE; the window answers request_path()
    key="",  # C1: no chord — the palette and the Start menu are its doors (§3's two places)
)

__all__ = ["SPEC", "TITLE", "IdeView", "create"]
