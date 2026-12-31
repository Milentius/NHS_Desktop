"""BashRC Manager (BM1, layout redesigned in BM2): the app half of the ~/.bashrc prompt feature.

§3's two places, the second one: this subpackage plus exactly one `APPS` line in
`apps/registry.py`. Three files (§2's cap, used whole): this identity, `view.py` — the window
body, the app-local menu bar, the preset builder, the collapsible section frames, the
pending-changes pane and the open-in-Editor door — and `editflow.py`, the dialog family it
confirms through (the review modal, the Overwrite door, the refusal sentences).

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
route. BM1's four keys STAY (`f7`, `ctrl+d`, `ctrl+l`, `ctrl+y` — `priority`, a rule BM4
re-measured rather than inherited), BM2 adds `f12` (the app-local menu bar door, the editor's
measured precedent), BM3 adds `ctrl+s` (the Save door for saved preset overrides, by owner
ruling 2026-12-17 — C2 R1 freed the chord at desktop level, and the wire proof for 0x13 is in
`tests/test_bashrcview.py::BashrcSaveKeysPtyTest`). BM4 (owner ruling Q1, 2026-12-30) DELETES
the three BM2 added — `ctrl+g` (Comment/Uncomment), `ctrl+f`/`ctrl+o` (Insert block
before/after) — together with the doors they opened, in the owner's words: *"let them die, they
are not needed, this is what the open in editor is for."* The door that replaced them,
`Open in Editor`, was given NO key, so the table is SIX bindings, every one classic-wire safe
(no alt, no bare digit). BM4 re-derived the key situation instead of assuming the deleted pane
freed the names: none of the six is bound by any class this window mounts — Input/Select/
Checkbox/Switch/OptionList/Button/Static/the containers/`Collapsible`+`CollapsibleTitle`, plus
Screen, the menu-bar classes and the shell tables (the inventory is in `view.py`'s docstring and
`tests/test_bashrcview.py` re-runs it) — and the shell layer binds NO function keys at all
(every nhsd f-key is app-local, resolved per focused window; `view.py`'s docstring carries the
full inventory and this model). No door is alt-only or digit-only: over NHSD's SSH wire those
cannot be trusted to arrive, and no desktop-level key is claimed (the menu bar is APP-LOCAL).

The window presents the file's managed SECTIONS as collapsible frames (►/▼ — a GLYPH carries the
state, so it survives a monochrome terminal, §14) beside a PENDING-CHANGES pane: the live unified
diff of what Apply would write, one plain sentence per section, and an empty state that teaches the
flow instead of showing a square. Apply stays an explicit step by owner ruling (2026-12-30) —
nothing autosaves, nothing live-applies; the preview-before-write pipeline IS the product. There is
no source-text pane any more: `Details` is the whole-file viewer and `Editor` is the hand-editing
door (`architecture/future-improvements.md` item 1.4, delivered here through the registry's own
path-opener — this app names no other app, §2). No drag gesture is used or promised (owner ruling:
buttons and keys only, BM4 and BM5 alike).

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
    # (owner ruling A) re-derived both against its redesigned tree. BM4 (owner ruling 2026-12-30)
    # KEEPS both numbers and changes what they buy: deleting the source pane and the bottom
    # presets/builder band drops the fixed reservation from 14 content rows to 7 — menu bar (1) +
    # status (2) + full-width output (2) + derived hints (2) — so the two columns get 11 rows at
    # the (80, 20) floor (every control on screen at once: six action buttons, Update, the presets
    # list and the builder; only the folded Backups frame sits below the edge) and 18 at (92, 28), which
    # adds the builder as well. The fold ladder is two rungs where BM2 had three: `narrow` existed
    # only to fold the source pane and was deleted with it. A user `window.sizes` entry
    # (settings.py's 14th section) still outranks this at the one seam `wm/manager.py:open_spec`
    # already owns — no second sizing mechanism exists here.
    default_size=(92, 28),
    min_size=(80, 20),
    key="",  # no chord: the palette (C3), the Start menu and the tiles open it
)

__all__ = ["SPEC", "TITLE", "BashrcView", "create"]
