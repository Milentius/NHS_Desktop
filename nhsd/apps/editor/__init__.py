"""A text editor over textual's `TextArea` (§11 P6).

The app deliberately does three things and no more: opens UTF-8 text, edits it in `TextArea`, and
saves it **atomically** through `FileService.save_document` (§6's rule: temp file in the destination
directory, then `os.replace` — a failed write can destroy a temp file, never the user's original).
No tree-sitter, no LSP, no custom text widget: §10's trigger for `tree-sitter` ("beyond what
`TextArea` already does") is not pulled in P6, and the gate is met with `TextArea` plus a tiny
render-path adapter (`text_area.py`) that only caches two things Textual 8.2.8 recomputes per line.

Responsibility split follows §1/§5: the *service* touches the disk (`read_document` /
`save_document`, both bounded, both confined by §9 on the write side); the *view* owns widgets,
the dirty flag, and the close decision; and both run file I/O in a worker so a 5 MB file never
blocks the event loop (§8). Reads are unconfined like the file manager's (§9 confines changes).

Three files exactly (§2's cap): the identity here, the window in `view.py`, and the 8.2.8
compatibility adapter in `text_area.py`.
"""

from nhsd.apps import AppSpec
from nhsd.apps.editor.view import EditorView

TITLE = EditorView.window_title


def create(desktop) -> EditorView:
    """Build the view from the desktop context (§3: the only thing an app receives)."""
    return EditorView(desktop.files, desktop=desktop)


SPEC = AppSpec(
    id="editor",
    title=TITLE,
    category="tools",
    glyphs=("e", "✎"),
    factory=create,
)

__all__ = ["SPEC", "TITLE", "EditorView", "create"]
