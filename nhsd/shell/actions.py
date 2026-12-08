"""The desktop's action registry (C1 of the keybind/palette rethink, 2026-12-08).

One frozen list of what every desktop-wide key *is* — id, action, label, key, category, scope,
priority, target — so a later chunk changes a key in one place (C2), lists actions in the palette
from it (C3) and builds the Help app from it (C4). This module is the single source; it owns no
behaviour. `shell/workspace.py` generates `WorkspaceScreen.BINDINGS` from it; C1 proved the
generation against the hand-written list it replaced (pinned entry-for-entry by
`tests/test_actions.py`), and C2 — the owner-ruled key change of the same day — is the first
chunk to *move* keys through this one place: the seven launch rails except `ctrl+t` (terminal),
the `alt+digit` family and the `ctrl+b` tray chord are gone from `GLOBAL` and from the matching
`AppSpec.key` fields, every removal recorded by name (old list, new list, explicit delta) in
`tests/test_actions.py`. Palette expansion is C3, the Help app C4.

The guarded arrow (§2, enforced by `tests/test_actions.py::GuardedArrowTest` and the app-import
guards in `tests/test_architecture.py`): this file imports `textual.binding` (+ stdlib + the
`_` mark) and nothing from `nhsd.apps`. The app-open rails are *data* here (id, label, the key
each app carries today); the WORKSPACE generates their Bindings from `registry.APPS`, so the
registry stays the place that knows applications (§3's two places — app subpackage plus one
`APPS` line — unchanged, now with `AppSpec.key` as the app's half of the chord).

This file stays *data* after C2 too, and deliberately holds no keymap behaviour: the `keys.map`
override validation R7 asks for lives in `shell/keymap.py` (a pure helper the workspace calls
before `App.set_keymap`), which can reach the terminal surface's encode oracle without bending
the arrow above.

The id rule is the keymap's hinge: every entry carries `id =` its action name *unless* it is in
the fixed safety set (§14/§7 keys no remapping may move: `q`, `ctrl+q`, the dialog `escape`s,
`ctrl+pageup`/`ctrl+pagedown` and the six `ctrl+shift`+navigation tiling chords), which is
declared `id=""` and gets **no** `Binding.id` — `App.set_keymap` remaps bindings by id, so an
id-less binding is skipped by design. Labels reuse the existing description msgids verbatim; no
new strings are invented here (§11 P21's surface). `ctrl+p` is Textual-injected on the app
instance, not a class binding, and gets no entry.

`Action.category`, `Action.scope` and `Action.target` are declared-but-unconsumed today: they are
the shape C3/C4 read (palette groups, help sections, the app a rail opens). C1 assigns honest
values and nothing more.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from textual.binding import Binding

from nhsd.util.i18n import _


@dataclass(frozen=True)
class Action:
    """One desktop-wide action, exactly as the keymap and the help surfaces need it.

    Frozen because it is *declaration*, like `AppSpec` (§3): the bindings, the palette and the
    Help screen read the same instances and none may edit them. `id=""` marks the fixed safety
    set — an action the keymap must never remap (see the module note).
    """

    id: str  # the action's keymap identity — its existing action name; "" for the fixed safety set
    action: str  # the Textual action string (what the binding dispatches), unchanged by C1
    label: str  # the binding description, verbatim the existing msgid
    key: str  # the entry's chord — C1 transcribed today's, C2 R1/R2/R3 ruled it to this list
    category: str  # grouping for the palette (C3) and Help surfaces (C4)
    scope: str  # who answers it: every GLOBAL entry is desktop-wide today
    priority: bool = False  # §0 P6 rule, carried through unchanged — a promised key outranks a child
    target: str = ""  # the registry id an open-rail names ("" when nothing is targeted)


# -- the transcription: today's WorkspaceScreen.BINDINGS, in today's order ------------------
# The comments are the originals, moved with their keys (the §0 P6/P7/P8/P15/P20 measurement
# notes are the reason each key and priority is what it is — they belong beside the data).

#: The shell's own actions that precede the app-open rails in the binding list.
GLOBAL_HEAD: tuple[Action, ...] = (
    Action("cycle_windows(1)", "cycle_windows(1)", _("Next window"), "tab", "window", "global"),
    Action(
        "cycle_windows(-1)",
        "cycle_windows(-1)",
        _("Previous window"),
        "shift+tab",
        "window",
        "global",
    ),
    Action("close_active", "close_active", _("Close window"), "ctrl+w", "window", "global"),
    Action(
        "minimise_active", "minimise_active", _("Minimise window"), "ctrl+n", "window", "global"
    ),
    # P7 workspaces (§4), as C2 keeps them: the classic-wire pair `ctrl+pageup`/`ctrl+pagedown`
    # (sent as `\x1b[5;5~`/`\x1b[6;5~`, confirmed on the real pty) plus the taskbar's `[n]` chips.
    # The `alt+digit` family §4 also documented — kitty-protocol only, a classic xterm sends ESC +
    # digit as two separate keys (§0 P7's measurement) — is RETIRED by C2's owner ruling (§7's wire
    # lesson turned into a removal: a chord the primary SSH wire cannot carry was never a door).
    # PRIORITY (the §0 P6 rule, caught here by the real-pty run on a *restored* desktop): 8.2.8's
    # `ScrollableContainer` — and `DataTable` is one, measured — binds ctrl+pageup/pagedown as
    # page-left/page-right, so a focused Files table silently ate the workspace chord; a key §4
    # promises "works whatever is focused" cannot live below a child's binding. Nothing in nhsd
    # uses horizontal paging (Files pages on `,`/`.`).
    # FIXED SAFETY SET (§14: the classic-wire workspace pair is not remappable) — id-less.
    Action("", "prev_workspace", _("Previous workspace"), "ctrl+pageup", "workspace", "global", True),
    Action("", "next_workspace", _("Next workspace"), "ctrl+pagedown", "workspace", "global", True),
)

#: P2 apps, P3 registry — the app-open rails, as C2 leaves them: `ctrl+t` (terminal) alone.
#: Owner ruling R1: the desktop's launch path becomes the palette (expanded in C3), so the seven
#: other chords are freed and the matching `AppSpec.key` fields go empty in the registry; the
#: workspace generates rails only from specs that still carry one (§3's two places stay in
#: agreement — C1's both-directions pin in `tests/test_registry.py` shrinks with the list, it
#: does not weaken). Every removal is recorded by name in `tests/test_actions.py` (PRE_C2 list +
#: explicit delta). The wire lesson the P15/search and 2026-12-03 calculator notes recorded stands
#: for any future rail: a desktop chord must be ONE classic byte (§0 P6/P7, proven the way
#: P8/P15/P20 proved theirs).
APP_RAILS: tuple[Action, ...] = (
    Action(
        "open_app('terminal')",
        "open_app('terminal')",
        _("Terminal window"),
        "ctrl+t",
        "apps",
        "global",
        target="terminal",
    ),
)

#: The shell's own actions that follow the app-open rails in the binding list.
GLOBAL_TAIL: tuple[Action, ...] = (
    Action("run_command", "run_command", _("Run a command"), "ctrl+r", "launcher", "global"),
    # §11 P8: the session menu (restart / suspend / reboot / power off). Not `priority`:
    # no focusable widget in 8.2.8 binds ctrl+delete (measured — TextArea has `delete,
    # ctrl+d`, Input has neither), so the screen's own binding is reached whatever has
    # focus, without shadowing a child's future chord. It is deliberately *not* a palette
    # entry either (§14 P3: the palette is the app launcher; a restart is not an app),
    # and the top panel's `⏻ session` button (moved up from the taskbar on 2026-12-03,
    # `shell/panel.py:SessionButton`) is the mouse door to the same action.
    Action("session_menu", "session_menu", _("Session menu"), "ctrl+delete", "session", "global"),
    # C2 ruling R3: the `ctrl+b` tray chord is freed (it was the open `06`-vs-`13` contradiction —
    # §0 P6's addendum named tmux's prefix, P13 shipped the chord anyway). The taskbar's `▲ n`
    # chip stays the door (`shell/workspace.py:on_tray_button_clicked`); a palette entry arrives
    # with C3, and nothing here pre-empts it.
    # §11 P20: the tiling key map. Six chords, all of them the classic xterm *Ctrl+Shift*
    # encoding of a navigation key (`CSI 1;6A/B/H/F`, `CSI 5;6~`, `CSI 6;6~`) — the same family
    # the workspace pair (`5;5~`/`6;5~`) and P18's editor chords (`1;5H`/`1;5F`) ship on, and
    # proven the same way: raw bytes on a real pty (`.qwen/tmp/pty_p20.py`), because
    # `pilot.press` is not evidence that a key works on the wire (§0 P6/P7's rule).
    # Nothing in 8.2.8 binds Ctrl+Shift with up/down/home/end/pageup/pagedown — measured against
    # the `Input`, `TextArea`, `DataTable`, `Tree`, `ListView`, `DirectoryTree`, `Select` and
    # `ScrollableContainer` binding tables, which stop at `ctrl+shift+left/right/a/k` — and no
    # nhsd app binds them either, so the family is free without moving anything that exists.
    # PRIORITY for §0's rule: a tiled desktop is driven from the keyboard whatever has focus, so
    # a key the desktop promises cannot live below a child's binding. The cost is named in the
    # delivered note: while nhsd runs, a terminal *child* does not receive these six chords.
    # FIXED SAFETY SET (§14's tiling chords are not remappable) — id-less.
    Action(
        "", "toggle_layout", _("Tile / float this workspace"), "ctrl+shift+home", "tiling", "global", True
    ),
    Action(
        "", "tile_columns(1)", _("Grid: one more column"), "ctrl+shift+pageup", "tiling", "global", True
    ),
    Action(
        "", "tile_columns(-1)", _("Grid: one fewer column"), "ctrl+shift+pagedown", "tiling", "global", True
    ),
    Action("", "tile_swap(-1)", _("Grid: swap window back"), "ctrl+shift+up", "tiling", "global", True),
    Action(
        "", "tile_swap(1)", _("Grid: swap window forward"), "ctrl+shift+down", "tiling", "global", True
    ),
    Action(
        "",
        "tile_cycle(1)",
        _("Grid: cycle every window's tile"),
        "ctrl+shift+end",
        "tiling",
        "global",
        True,
    ),
    Action("show_key_help", "show_key_help", _("Help"), "question_mark", "help", "global"),
)

#: Every desktop-wide action, in the order today's binding list carries them: the shell's own
#: head, the app-open rails, the shell's tail. `tests/test_actions.py` pins this whole tuple
#: against the C2-retargeted list, field for field and in order, with the pre-C2 capture kept
#: beside it and the delta enumerated.
GLOBAL: tuple[Action, ...] = GLOBAL_HEAD + APP_RAILS + GLOBAL_TAIL

#: The registry entries an id-bearing binding may be generated from — the keymap's lookup:
#: id -> action. The fixed safety set is absent by construction (`id=""` entries carry no id to
#: look up), which is how `App.set_keymap` skips it; `shell/keymap.py` (C2 R7) refuses an
#: override that would move a remappable action onto one of those keys all the same, so the
#: set is protected from both directions.
ACTION_INDEX: dict[str, Action] = {entry.id: entry for entry in GLOBAL if entry.id}


def to_bindings(entries: Iterable[Action]) -> list[Binding]:
    """Turn registry entries into Textual `Binding`s, in order, fields carried straight through.

    Remappable actions arrive tagged: `id=` carries the registry id so the keymap (C2) can find
    the binding by identity, not by key. A fixed-safety action (`id=""`) is built with **no** id
    at all — `Binding.id` stays `None` and `set_keymap` skips it by design. This is the only
    place a registry entry becomes a binding, so no second list of keys can grow (§2's one
    mechanism, again).
    """
    return [
        Binding(
            entry.key,
            entry.action,
            entry.label,
            priority=entry.priority,
            id=entry.id or None,
        )
        for entry in entries
    ]


def app_open_binding(app_id: str, key: str) -> Binding:
    """The Binding for one app-open rail, generated by the workspace from registry data.

    Identity comes from the registry (`ACTION_INDEX[f"open_app('<id>')"]` carries the action
    string, the label msgid and the id — the transcription above is the single source for all
    three); the *key* is handed in by the caller, because `AppSpec.key` is the app's half of
    §3's two places. A rail asked for with no registry entry is a SPEC line that invented a
    chord nobody transcribed: the lookup raises at import, loudly, and the desktop does not
    boot on a silent mismatch.
    """
    entry = ACTION_INDEX[f"open_app('{app_id}')"]
    return Binding(
        key, entry.action, entry.label, priority=entry.priority, id=entry.id
    )


__all__ = [
    "ACTION_INDEX",
    "APP_RAILS",
    "Action",
    "GLOBAL",
    "GLOBAL_HEAD",
    "GLOBAL_TAIL",
    "app_open_binding",
    "to_bindings",
]
