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
compatibility adapter in `text_area.py`. §11 Phase B1's `f9` chat panel does **not** add a fourth:
the panel is the desktop's shared widget (`nhsd/widgets/ai_chat.py`), built to be re-used by the
IDE pane in a later phase, and this app only wires it in.
"""

from nhsd.apps import AppSpec
from nhsd.apps.editor.view import EditorView

TITLE = EditorView.window_title


def create(desktop) -> EditorView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    §11 P14 deliberately does *not* widen this signature: §3 fixes `factory(context)`, and
    the file to open arrives later through `DesktopContext.open_app("editor", path=…)` —
    once a window exists, its body answers the generic `request_path()` (§3's duck-hook
    family, like `save_state`), so the path has a pump to read on and a screen to paint into.
    """
    return EditorView(desktop.files, desktop=desktop)


SPEC = AppSpec(
    id="editor",
    title=TITLE,
    category="tools",
    glyphs=("e", "✎"),
    factory=create,
    accepts_path=True,  # §11 P14: "Open with…" lists this app; the window answers request_path()
    # §11 Phase B1: 64×16 was the size at which the *window's own parts* read together (text,
    # status, hint, the f9 panel). §11 Phase E re-audited it: the right-docked region needs
    # AI_REGION_MIN_COLS (72) × AI_REGION_MIN_ROWS (14) of VIEW content, and a default window
    # whose first f5/f9 is a refusal is a default that ships its feature closed. 76×18 = the
    # dock floor with a two-column/two-row margin, still inside §14's 80×24 desktop floor and
    # above the WM's 32×8 minimum; the WM clamp still owns small terminals, and this changes
    # no geometry constant (§7's one place). The audited table in tests/test_registry.py moves
    # with it — the pair is pinned there exactly as B1's 64×16 was.
    # MENU BAR CHUNK: 76×19. The menu strip costs the body exactly ONE row (the editor's own
    # +1 chrome-equivalent, `MENUBAR_ROWS` — the WM's global `CHROME_ROWS` stays 3 and
    # `MINIMUM_SIZE` stays 32×8, as geometry.py's comment demands). Left at 18 the default
    # window would sit EXACTLY on the region's new 15-row floor (12+2+1): a default whose
    # first f5/f9 has zero margin is the posture E rejected. At 19 the content is 74×16 —
    # floor 15 plus the same one-row margin E's 76 kept over 72 — and the text area keeps
    # the 13 rows it had pre-strip: 19 − 3 (WM chrome) − 3 (bar+status+hint) = 13, exactly
    # what 18 − 3 − 2 was. Measured by `tests/test_menubar.py` (bar 1 row, text 13 at the
    # new default, region opens at default, refuses below the new floor); the 80×24 desktop
    # case is pinned in `tests/test_registry.py` (area 80×21: the cascaded window at y=2
    # still lands fully on screen, 2 + 19 = 21, and the tiled cell keeps content ≥ 36×16).
    # AI-2 CHUNK: the multiline composer moves the floor 15 → 16 (inline body 12 → 13; the
    # 2-content-row `AiComposer` is a 4-row box — Textual is border-box, the `border: tall`
    # rows live INSIDE the declared height, geometry.py:7's convention verified by row-dump).
    # The default STAYS 76×19 by owner ruling: content 16 now EQUALS the floor — zero slack,
    # first-use docking preserved — and that equality is PINNED by
    # `tests/test_ai_region.py::RegionFloorsTest.test_the_default_editor_window_meets_the_floor_exactly`,
    # so the next row added to either body fails a test instead of silently closing the dock.
    default_size=(76, 19),
    key="",  # C2 ruling R1: `ctrl+l` freed — the palette (C3), the Start menu and the tiles open it
)

__all__ = ["SPEC", "TITLE", "EditorView", "create"]
