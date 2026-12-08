"""The desktop's action registry (C1 of the keybind/palette rethink, 2026-12-08).

One frozen list of what every desktop-wide key *is* — id, action, label, key, category, scope,
priority, target — so a later chunk changes a key in one place (C2), lists actions in the palette
from it (C3) and builds the Help app from it (C4). This module is the single source; it owns no
behaviour. `shell/workspace.py` generates `WorkspaceScreen.BINDINGS` from it — same keys, same
priorities, same order, same descriptions as the hand-written list that preceded it, pinned
entry-for-entry by `tests/test_actions.py`. C1 changes nothing; that is the whole contract.

The guarded arrow (§2, enforced by `tests/test_actions.py::GuardedArrowTest` and the app-import
guards in `tests/test_architecture.py`): this file imports `textual.binding` (+ stdlib + the
`_` mark) and nothing from `nhsd.apps`. The app-open rails are *data* here (id, label, the key
each app carries today); the WORKSPACE generates their Bindings from `registry.APPS`, so the
registry stays the place that knows applications (§3's two places — app subpackage plus one
`APPS` line — unchanged, now with `AppSpec.key` as the app's half of the chord).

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
    key: str  # today's chord, transcribed unchanged (remapping is C2)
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
    # P7 workspaces (§4). `alt+1..4` is what §4 documented, and it works over the kitty
    # keyboard protocol; a classic xterm sends ESC + digit as *two separate keys* (no
    # `\x1b<digit>` entry exists in 8.2.8's ANSI table — measured, §0 P6's key-wire lesson
    # again), so `ctrl+pageup`/`ctrl+pagedown` are the classic-wire pair, sent as
    # `\x1b[5;5~`/`\x1b[6;5~` and confirmed by the real-pty run. Both spellings documented
    # in `widgets/keyhelp.py`. PRIORITY (the §0 P6 rule, caught here by the real-pty run on a
    # *restored* desktop): 8.2.8's `ScrollableContainer` — and `DataTable` is one, measured —
    # binds ctrl+pageup/pagedown as page-left/page-right, so a focused Files table silently
    # ate the workspace chord; a key §4 promises "works whatever is focused" cannot live
    # below a child's binding. Nothing in nhsd uses horizontal paging (Files pages on `,`/`.`).
    # FIXED SAFETY SET (§14: the classic-wire workspace pair is not remappable) — id-less.
    Action("", "prev_workspace", _("Previous workspace"), "ctrl+pageup", "workspace", "global", True),
    Action("", "next_workspace", _("Next workspace"), "ctrl+pagedown", "workspace", "global", True),
    # The `alt+digit` family, as it exists today. (Its removal behind the switcher is C2's
    # ruling, not this chunk's; transcription means transcription.)
    *(
        Action(
            f"switch_workspace({digit - 1})",
            f"switch_workspace({digit - 1})",
            _("Workspace {number}").format(number=digit),
            f"alt+{digit}",
            "workspace",
            "global",
            True,
        )
        for digit in range(1, 10)
    ),
)

#: P2 apps, P3 registry. The keys and the palette are two doors on the same `APPS` list (§3), and
#: every one of them is documented in `widgets/keyhelp.py` so nothing is undiscoverable over
#: SSH (§7). The ids here are strings on purpose: the registry is what turns them into views.
#: Each rail's key is what the app carries today — `AppSpec.key` is the app's half of §3's two
#: places, `tests/test_registry.py` pins that the two places say the same chord.
APP_RAILS: tuple[Action, ...] = (
    Action(
        "open_app('about')",
        "open_app('about')",
        _("About window"),
        "ctrl+a",
        "apps",
        "global",
        target="about",
    ),
    Action(
        "open_app('system')",
        "open_app('system')",
        _("System window"),
        "ctrl+s",
        "apps",
        "global",
        target="system",
    ),
    Action(
        "open_app('files')",
        "open_app('files')",
        _("Files window"),
        "ctrl+f",
        "apps",
        "global",
        target="files",
    ),
    # §11 P15: the search window. The first candidate was `ctrl+o` — and an existing
    # acceptance test caught it: `test_wm.KeyboardTest.test_ctrl_o_is_gone_with_the_p1_scaffolding`
    # pins that `ctrl+o` opens *no window* (P1's demo slot stays dead), and the editor
    # independently owns `ctrl+o` as its Open key. The chord here is therefore
    # `ctrl+backslash`: one classic byte (0x1C, mapped by 8.2.8's own table), bound by
    # nothing — measured against `Input`/`TextArea`/`DataTable` binding lists — and
    # proven on the real pty, the standard P8 set for `ctrl+delete`. The gate never
    # bends: the test stayed, the key moved.
    Action(
        "open_app('search')",
        "open_app('search')",
        _("Search window"),
        "ctrl+backslash",
        "apps",
        "global",
        target="search",
    ),
    Action(
        "open_app('terminal')",
        "open_app('terminal')",
        _("Terminal window"),
        "ctrl+t",
        "apps",
        "global",
        target="terminal",
    ),
    Action(
        "open_app('editor')",
        "open_app('editor')",
        _("Editor window"),
        "ctrl+l",
        "apps",
        "global",
        target="editor",
    ),
    Action(
        "open_app('settings')",
        "open_app('settings')",
        _("Settings window"),
        "ctrl+g",
        "apps",
        "global",
        target="settings",
    ),
    # Post-release enhancement (2026-12-03): the calculator's chord. `ctrl+@` is the
    # free one, measured the way P15 measured `ctrl+backslash`: Textual 8.2.8's classic
    # table maps the NUL byte (0x00 — Ctrl+Space on every keyboard, `Keys.ControlAt`
    # in `_ansi_sequences.py`) and no nhsd module or framework widget binds it — every
    # other classic-safe ctrl name is claimed (`ctrl+a/b/f/g/l/n/r/s/t/w` by this file,
    # `ctrl+o/j/_/^/]` by the editor/IDE, `ctrl+c/d/e/k/u/v/x/y/z` by Input/TextArea or
    # the App itself) or has no distinct byte (`ctrl+h/i/j/m` arrive as
    # backspace/tab/enter, §0 P6's key-wire lesson). No `priority` is needed and none
    # is wanted: nothing in 8.2.8's `Input`, `TextArea`, `DataTable`, `Tree`,
    # `ListView` or `Select` binding tables takes ctrl+@ (measured, the same list P13
    # and P15 checked), so the screen's binding is reached whatever has focus — the
    # `ctrl+delete` situation (P8), and the key survives a plain xterm because it is
    # one classic byte. Derived into the key-help table automatically (2026-12-01).
    Action(
        "open_app('calculator')",
        "open_app('calculator')",
        _("Calculator window"),
        "ctrl+@",
        "apps",
        "global",
        target="calculator",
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
    # §11 P13: the notification tray. `ctrl+b` is free (measured against 8.2.8's `Input`,
    # `TextArea` and `ListView` binding tables — none takes it), the palette stays the
    # registry's app list (§14 P3: the tray is not an application), and the taskbar's
    # `▲ n` chip is the optional mouse door to the same action. Documented in keyhelp.
    Action(
        "show_notifications",
        "show_notifications",
        _("Notification history"),
        "ctrl+b",
        "notifications",
        "global",
    ),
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
#: against the pre-refactor capture, field for field and in order.
GLOBAL: tuple[Action, ...] = GLOBAL_HEAD + APP_RAILS + GLOBAL_TAIL

#: The registry entries an id-bearing binding may be generated from — the keymap's lookup:
#: action id -> action. The fixed safety set is absent by construction (`id=""` entries carry no
#: id to look up), which is exactly how `App.set_keymap` will skip it in C2.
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
