"""Search app — the global file index (§11 P15).

One app = one subpackage (§2): the identity here, the window in `view.py` — two of the allowed
three files, because everything that touches the disk or the database lives in
`services/search.py`, where the architecture test says it belongs.

Opening a result is not invented here: it rides §11 P14's proven path — the registry's own
opener list, `DesktopContext.open_with(spec_id, path=…)` — so the search window names no
application, no argv, and no command string (§9: `ctrl+r` remains the desktop's only typed-
command door). A directory result is *browsed* inside the index rather than handed to another
app: an app may not name its neighbours (§2), and "where is that file?" is answered by the
index already open, not by a second browser.
"""

from nhsd.apps import AppSpec
from nhsd.apps.search.view import SearchView, build_service

TITLE = SearchView.window_title


def create(desktop) -> SearchView:
    """Build the view from the desktop context (§3: the only thing an app receives)."""
    return SearchView(build_service(desktop), desktop=desktop)


SPEC = AppSpec(
    id="search",
    title=TITLE,
    category="tools",
    glyphs=("s", "🔍"),
    factory=create,
    key="",  # C2 ruling R1: `ctrl+backslash` freed — the palette (C3) and the tiles are the doors
)

__all__ = ["SPEC", "TITLE", "SearchView", "build_service", "create"]
