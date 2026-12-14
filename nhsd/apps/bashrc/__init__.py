"""BashRC Manager (BM1): the app half of the ~/.bashrc prompt feature.

§3's two places, the second one: this subpackage plus exactly one `APPS` line in
`apps/registry.py`. Two files (§2's cap of three, the calculator/about shape): this identity,
and `view.py` — the window body, the confirmation modal, and the launcher-driven apply flow.

What the app *is* is decided by the service (`nhsd/services/bashrc.py`): nhsd writes only its
own hash-tagged MANAGED block, appended at end of file so bash's last-PS1-wins behaviour
makes the chosen prompt effective without touching Debian's earlier assignment; it backs up
before every write, prunes to the newest 10 copies, refuses (never repairs) anything it finds
edited or malformed, and never executes the user's file. The syntax gate runs `bash -n`
through `LauncherService` — the desktop's one process parent (§5) — on a throwaway temp file,
driven from this view exactly the way the Editor drives spellcheck; the file's own lines are
parsed, never sourced, anywhere including the tests (non-goal 5 of the chunk).

The category is `tools` — the start-menu bucket calculator joined (Utilities). The SPEC
carries no chord (C2 ruling R1's normal state: the palette, Start menu and tiles are the
doors); every *capability inside* the window has a mouse route and a ctrl/f-key route
(`f7`, `ctrl+d`, `ctrl+l`, `ctrl+y` — the app-local f-family precedent, each verified free
against the live BINDINGS tables in `view.py`), and no door is alt-only or digit-only:
over NHSD's SSH wire those cannot be trusted to arrive.

`default_size`/`min_size` are §14's audited-override kind and are named in
`tests/test_registry.py`'s lists with their measurement; at the floor the view folds to one
column (the source pane moves to a modal) and, when rows run out, keeps status, presets and
the action buttons — the degradation ladder `tests/test_bashrcview.py` pins at 80×24 and 46×13.
"""

from nhsd.apps import AppSpec
from nhsd.apps.bashrc.view import BashrcView

TITLE = "BashRC Manager"


def create(desktop) -> BashrcView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    The view reads two existing services off the context — `launcher` for the one-shot
    `bash -n` (never a private subprocess, §5) and `system` for the hostname sample in the
    live preview — and owns no new service, interval, or setting.
    """
    return BashrcView(desktop)


SPEC = AppSpec(
    id="bashrc",
    title=TITLE,
    category="tools",  # start-menu label "Utilities" — the calculator/files/search family
    glyphs=("b", "❯"),  # (collapsed, expanded): the palette reads this as `❯ BashRC Manager`
    factory=create,
    # Audited override (§14/§11, named in test_registry): two columns — a 24-cell preset/
    # action column beside the read-only source pane — plus status, preview, backups and the
    # hint strip need 16 content rows; the WM's 48x12 default (46x9 content) cannot carry the
    # ladder without the fold chain starting immediately. The floor (40, 12) is the settings
    # panel's proven minimum: at 38x9 the fold is status + presets + buttons, everything else
    # reachable through buttons and modals (measured, tests/test_bashrcview.py).
    default_size=(64, 18),
    min_size=(40, 12),
    key="",  # no chord: the palette (C3), the Start menu and the tiles open it
)

__all__ = ["SPEC", "TITLE", "BashrcView", "create"]
