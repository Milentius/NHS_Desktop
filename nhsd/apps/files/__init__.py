"""Files app — the file manager (§11 P4).

P2 shipped this subpackage as a read-only listing whose only job was to prove the worker discipline. P4
makes it a real file manager: bounded/paged table, hand-populated tree, keyboard sorting/filtering/
refresh, and contextual actions that move things to the trash inside the §9 boundary rather than deleting
them.

One app = one subpackage of at most three files (§2): the identity here, the window body in `view.py`,
and the navigation tree in `tree.py`. Everything that touches the disk lives in `services/files.py`.
"""

from pathlib import Path

from nhsd.apps import AppSpec
from nhsd.apps.files.view import FilesView
from nhsd.util import paths

TITLE = FilesView.window_title
#: Resolved per call, not per import: `$HOME` is something the process is entitled to be told about.
DEFAULT_PATH = Path.home()


def start_path(desktop) -> Path:
    """Where the window opens: the configured boundary if there is one, else `$HOME`.

    Starting a file manager inside the directory it is allowed to change means the user never has to
    wonder whether the path on screen is deletable (§9).
    """
    config = getattr(desktop, "config", None)
    files = getattr(config, "files", None) if config is not None else None
    root = getattr(files, "root", "") if files is not None else ""
    return Path(root) if root else paths.home_dir()


def create(desktop) -> FilesView:
    """Build the view from the desktop context (§3: the only thing an app receives)."""
    return FilesView(desktop.files, start_path(desktop), desktop=desktop)


SPEC = AppSpec(
    id="files",
    title=TITLE,
    category="tools",
    glyphs=("f", "▤"),
    factory=create,
    key="",  # C2 ruling R1: `ctrl+f` freed (R5 re-homes it as Find inside Editor/IDE) — the
    # palette (C3) and the Start menu are this app's doors
)

__all__ = ["DEFAULT_PATH", "SPEC", "TITLE", "FilesView", "create", "start_path"]
