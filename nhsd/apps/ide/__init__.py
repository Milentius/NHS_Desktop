"""NHS IDE — the lightweight tree-plus-editor window (post-P23 enhancement).

The identity file follows §3 exactly: one `AppSpec` line naming what the IDE is, a factory of
the fixed `factory(context)` shape, and everything else lives in `view.py`. No keyboard chord is
invented here (§14: the confirmed decisions own the keyboard) — the palette and the Start menu
are the doors, both reading this same registry line, and the utilities bucket is where
`category="tools"` puts it (`widgets/startmenu.py`).
"""

from nhsd.apps import AppSpec
from nhsd.apps.ide.view import IdeView

TITLE = IdeView.window_title


def create(desktop) -> IdeView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    The tree takes the file service's boundary as its root and every read/write goes through
    that same service — the factory stays the window's only entrance to the desktop.
    """
    return IdeView(desktop.files, desktop=desktop)


SPEC = AppSpec(
    id="ide",
    title=TITLE,
    category="tools",
    glyphs=("n", "▩"),
    factory=create,
    # Three panes need more than the WM's 48-column default keeps usable (the tree's 26 cells
    # leave the editor pane about a dozen text cells); 66×18 is the measured size at which bar,
    # tree and editor all work on the §7 80-column desktop, and the WM clamps it down from
    # there. The override is audited in `tests/test_registry.py`'s geometry pin.
    default_size=(66, 18),
)

__all__ = ["SPEC", "TITLE", "IdeView", "create"]
