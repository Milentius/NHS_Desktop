"""BashRC Manager (BM1, layout redesigned in BM2): the app half of the ~/.bashrc prompt feature.

§3's two places, the second one: this subpackage plus exactly one `APPS` line in
`apps/registry.py`. Three files (§2's cap, used whole): this identity, `view.py` — the window
body, the app-local menu bar, the preset builder, the selection-driven edit doors — and
`editflow.py`, the dialog family it confirms through (the review modal, the Overwrite door,
the refusal sentences).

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
doors); every *capability inside* the window has a mouse route, a menu route and a ctrl/f-key
route. BM1's four keys STAY (`f7`, `ctrl+d`, `ctrl+l`, `ctrl+y` — now `priority`, because the
BM2 source `TextArea` binds `f7`/`ctrl+d`/`ctrl+y` itself and plain ancestor bindings would be
eaten); BM2 adds `f12` (the app-local menu bar door, the editor's measured precedent),
`ctrl+g` (Comment/Uncomment the selection), `ctrl+f`/`ctrl+o` (Insert block before/after —
ctrl+f by owner ruling 2026-12-14, replacing ctrl+j, which is the line-feed byte and sits in
the Enter family the C2 keymap ruling already refused); BM3 adds `ctrl+s` (the Save door for
saved preset overrides, by owner ruling 2026-12-17 — C2 R1 freed the chord at desktop level, and
the wire proof for 0x13 is in `tests/test_bashrcview.py::BashrcSaveKeysPtyTest`). All NINE were
verified free against the live 8.2.8 tables (TextArea/Input/Select/Checkbox/Switch/OptionList/
Button, plus Screen and the menu-bar classes) and the shell layer binds NO function keys at all
(every nhsd f-key is app-local, resolved per focused window; `view.py`'s docstring carries the
full inventory and this model). No door is alt-only or digit-only: over NHSD's SSH wire those
cannot be trusted to arrive, and no desktop-level key is claimed (the menu bar is APP-LOCAL).

Persistence arrived with BM3 (the chunk BM2 parked it for): the builder's edited presets are read
from `config.bashrc.overrides` at MOUNT and reach the file only through the File menu's
`Save presets...` / `ctrl+s` door, which confirms first; `Restore built-ins...` clears them and
saves the empty map. Nothing autosaves, nothing reloads live, and saving writes `config.json`
ONLY — `~/.bashrc` still changes through Apply/Remove/Restore and nothing else.

`default_size`/`min_size` are §14's audited-override kind and are named in
`tests/test_registry.py`'s lists with their measurement. BM2 (owner ruling A) raises the floor
to (80, 20) and the default to (92, 28): the redesigned layout — menu bar row, controls beside
a selectable read-only source view, presets bottom-left, builder bottom-right, full-width
Output along the bottom — costs 14 fixed content rows before the two columns (row budget:
`view.layout_budget`), and the floor is where the four button rows, the presets list and the
output line still paint whole. BELOW the floor the window still OPENS (ruling A: never a
refusal) and shows the honest "widen the window" banner with the builder folded; the fold
ladder is pinned in `tests/test_bashrcview.py` at the 80×20 floor and the rungs under it.
"""

from nhsd.apps import AppSpec
from nhsd.apps.bashrc.view import BashrcView

TITLE = "BashRC Manager"


def create(desktop) -> BashrcView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    The view reads existing services off the context and owns nothing new: `launcher` for the
    one-shot `bash -n` (never a private subprocess, §5), `system` for the hostname sample in the
    live preview, and — since BM3 — `config` (the saved preset overrides, read once at mount) and
    `config_service` (the only writer of `config.json`, reached through the Control Panel's own
    validate → save door). No new service, no interval, no setting of its own.
    """
    return BashrcView(desktop)


SPEC = AppSpec(
    id="bashrc",
    title=TITLE,
    category="tools",  # start-menu label "Utilities" — the calculator/files/search family
    glyphs=("b", "❯"),  # (collapsed, expanded): the palette reads this as `❯ BashRC Manager`
    factory=create,
    # Audited override (§14/§11, named in test_registry). BM1 shipped (64,18)/(40,12); BM2
    # (owner ruling A) re-derives both against the redesigned tree: menu bar (1) + status (2)
    # + presets/builder band (7) + full-width output (2) + derived hints (2) = 14 fixed rows,
    # leaving the two columns 11 rows at (92,28) — four button rows, the backups pair and a
    # source view with visible lines all whole — and 4 rows at the (80,20) floor, which is
    # exactly the four button rows (backups/output fold by rule, modals answer). A user
    # `window.sizes` entry (settings.py's 14th section) still outranks this at the one seam
    # `wm/manager.py:open_spec` already owns — no second sizing mechanism exists here.
    default_size=(92, 28),
    min_size=(80, 20),
    key="",  # no chord: the palette (C3), the Start menu and the tiles open it
)

__all__ = ["SPEC", "TITLE", "BashrcView", "create"]
