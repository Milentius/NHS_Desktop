"""The desktop's action registry (C1 of the keybind/palette rethink, 2026-12-08).

One frozen list of what every desktop-wide key *is* — id, action, label, key, category, scope,
priority, target — so a later chunk changes a key in one place (C2), lists actions in the palette
from it (C3) and builds the Help app from it (C4). This module is the single source; it owns one
mechanism and no policy: since C3 the `run()` executor below is the desktop's ONE way any door
(chord, menu row, chip, palette entry) dispatches an action, so `check_action`/`SkipAction`
behave identically everywhere. `shell/workspace.py` generates `WorkspaceScreen.BINDINGS` from it; C1 proved the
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
the arrow above. C3 added exactly one function here — `run()`, the shared action executor — which
needs no application and no keymap machinery, only the Textual types of the two objects it hands
an action between.

C4 added the *help surface*: `binding_lines()`, `table()` and `chord_display()` are the whole
derivation `widgets/keyhelp.py` used to own, moved onto the spine they describe (owner ruling R3 —
the table does not disappear with the overlay, and the guards that read it are retargeted, never
weakened). They stay import-pure for the reason in the paragraph above: the classes whose `BINDINGS`
are read are **handed in** by the caller, so no `nhsd.app` / `nhsd.shell.workspace` import appears
here, the guarded arrow's allowed set is unchanged, and the cycle the overlay dodged with a lazy
import cannot recur. `apps/help/view.py` is the one runtime caller; `tests/test_wm.py`,
`tests/test_architecture.py`, `tests/test_tiling.py` and `tests/test_survival.py` hand in the same
two owners and assert the same facts the overlay did.

The id rule is the keymap's hinge: every entry carries `id =` its action name *unless* it is in
the fixed safety set (§14/§7 keys no remapping may move: `q`, `ctrl+q`, the dialog `escape`s,
`ctrl+pageup`/`ctrl+pagedown` and the six `ctrl+shift`+navigation tiling chords), which is
declared `id=""` and gets **no** `Binding.id` — `App.set_keymap` remaps bindings by id, so an
id-less binding is skipped by design. Labels reuse the existing description msgids verbatim; no
new strings are invented here (§11 P21's surface). `ctrl+p` is Textual-injected on the app
instance, not a class binding, and gets no entry.

`Action.category` and `Action.scope` are read by C3's palette (the group/help column and the
namespace the executor runs on); `Action.target` names the app an open-rail opens and is read by
the Help app (C4) — C1 assigned all three honest values and nothing more.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable

from textual.binding import Binding

from nhsd.util.i18n import _

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime
    from textual.app import App
    from textual.dom import DOMNode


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

#: P2 apps, P3 registry — the app-open rails. C2 ruling R1 left `ctrl+t` (terminal) alone: the
#: desktop's launch path becomes the palette (expanded in C3), the seven other chords are freed and
#: the matching `AppSpec.key` fields go empty in the registry; the workspace generates rails only
#: from specs that still carry one (§3's two places stay in agreement — C1's both-directions pin in
#: `tests/test_registry.py` shrinks with the list, it does not weaken). Every removal is recorded by
#: name in `tests/test_actions.py` (PRE_C2 list + explicit delta). The wire lesson the P15/search and
#: 2026-12-03 calculator notes recorded stands for any future rail: a desktop chord must be ONE
#: classic byte (§0 P6/P7, proven the way P8/P15/P20 proved theirs).
#:
#: C4 (owner ruling R1) is the first chunk to ADD a rail, and it adds no chord: the `?` that used to
#: push `widgets/keyhelp.py`'s overlay is re-pointed at the Help **app**, so the row moves out of
#: `GLOBAL_TAIL` (`show_key_help`) into here (`open_app('help')`) with its key unchanged — §3's
#: two-places rule applied to the same key, the app's half being `AppSpec(key="question_mark")`
#: (the binding-table spelling; `Binding("?")` would store `"?"`, which is a name the driver never
#: sends, and the both-directions pin compares the two fields). The generated delta — one entry's
#: action, and the rails-slot position that follows from this splice — is pinned by name in
#: `tests/test_actions.py::GoldenEvolutionC4Test`; no other desktop key moves.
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
    Action(
        "open_app('help')",
        "open_app('help')",
        _("Help"),
        "question_mark",
        "apps",
        "global",
        target="help",
    ),
)

#: The shell's own actions that follow the app-open rails in the binding list.
GLOBAL_TAIL: tuple[Action, ...] = (
    Action("run_command", "run_command", _("Run a command"), "ctrl+r", "launcher", "global"),
    # §11 P8: the session menu (restart / suspend / reboot / power off). Not `priority`:
    # no focusable widget in 8.2.8 binds ctrl+delete (measured — TextArea has `delete,
    # ctrl+d`, Input has neither), so the screen's own binding is reached whatever has
    # focus. C3 ruling R1 amended §14's "palette = app launcher only": since C3 this is a
    # palette door too, and an honest one under R3 — the entry opens the EXISTING session
    # dialog (whose power verbs keep their own confirmations), it never performs an act.
    # The top panel's `⏻ session` button (moved up from the taskbar on 2026-12-03,
    # `shell/panel.py:SessionButton`) is the mouse door to the same action.
    Action("session_menu", "session_menu", _("Session menu"), "ctrl+delete", "session", "global"),
    # C2 ruling R3: the `ctrl+b` tray chord is freed (it was the open `06`-vs-`13` contradiction —
    # §0 P6's addendum named tmux's prefix, P13 shipped the chord anyway). The taskbar's `▲ n`
    # chip stays the door (`shell/workspace.py:on_tray_button_clicked`); the palette entry landed
    # with C3 (ruling R6) — as a supplement in `shell/palette.py`, not a registry row, because a
    # freed chord must not sneak back into the keymap through the palette's derivation.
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
    # C4 ruling R1: the help row left this list — not freed, RE-HOMED. `question_mark` is now the
    # `open_app('help')` rail above (same key, new destination: the Help app's window replaces the
    # `KeyHelpScreen` overlay), and `WorkspaceScreen.action_show_key_help` is gone with the overlay.
    # The tail therefore ends where the hand-written list it transcribed ended before P8-era help.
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


# -- the help surface (C4): the derivation `widgets/keyhelp.py` retired with -----------------
#
# Three pieces, moved whole rather than rewritten, because four guard tests read this table and the
# post-P23 rule it exists to enforce (`architecture/CHANGELOG.md` 2026-12-01: "the help overlay is
# now DERIVED, not hand-typed"): a key the desktop does not bind may not be advertised here, and a
# binding the desktop has may not go undocumented. The sources are handed in — see the module note.

#: The lines no class `BINDINGS` list can carry, each tagged with the Help tab that shows it, moved
#: from `widgets/keyhelp.py`'s `_EXTRA_HELP` with the same reasons attached:
#:
#: * `ctrl+p` — Textual adds the palette key to the *instance* when the palette is enabled (§11 P3);
#:   exactly as real as a class binding, one layer down. C4 corrects its wording (parked by C3):
#:   since ruling R1 the palette answers apps *and* actions, so "open any app" under-described it.
#: * `ctrl+c` — the framework copy key, live whenever a text widget or a mouse selection owns it
#:   (P9; bounded OSC 52 out of the seam either way).
#: * the four `shift+` chords — the terminal surface's `_on_key` scrollback doors (P11: the surface
#:   *is* the keyboard there, no `Binding` objects). `tests/test_help.py` pins these four against the
#:   surface's live `_SCROLL_KEYS` table, which is what keeps this literal an *annotation* of a real
#:   table rather than a second key list.
#: * the click/drag doors — §7 keeps the mouse optional, but the affordances are real; the taskbar
#:   chips (`◆ start`, `▲ n`, the window buttons, the `[n]` workspaces) and the tiles' double-click
#:   are the mouse half of the doors C2/C3 moved off the keyboard.
#: * the keyless last row — §14's maximise, kept *visible* as "implemented, no trigger": an entry
#:   with an empty key is the statement that nothing is bound to it, and
#:   `tests/test_architecture.py::test_maximise_is_implemented_but_deliberately_unbound` reads it.
#:
#: `escape` replaced the overlay's own `dismiss_help` line: the chord is answered now by the dialog,
#: start-menu and tray screens (all of which bind it), not by a help modal, and the wording says so.
EXTRA_HELP: tuple[tuple[str, str, str], ...] = (
    ("ctrl+p", _("palette — apps and actions"), "desktop"),
    ("ctrl+c", _("copy selected text to the terminal clipboard"), "desktop"),
    ("shift+pageup", _("terminal: scroll back a page"), "terminal"),
    ("shift+pagedown", _("terminal: scroll forward a page"), "terminal"),
    ("shift+home", _("terminal: oldest held line"), "terminal"),
    ("shift+end", _("terminal: back to live"), "terminal"),
    ("escape", _("close a prompt, a dialog or a menu"), "desktop"),
    ("drag title bar", _("move a window"), "mouse"),
    ("drag corner", _("resize a window"), "mouse"),
    ("click title bar x", _("close a window"), "mouse"),
    ("click a window chip", _("focus or restore that window"), "mouse"),
    (
        "click a [n] chip",
        _("switch workspace — the same door as ctrl+pageup / ctrl+pagedown"),
        "mouse",
    ),
    ("click ◆ start", _("the categorised app menu — the same registry the palette lists"), "mouse"),
    ("click ▲ n", _("the notification history — the door C2 R3 left when it freed ctrl+b"), "mouse"),
    (
        "click a tile twice",
        _("open the app or folder the tile names — enter does the same on the focused tile"),
        "mouse",
    ),
    (
        "",
        _("maximise — implemented, deliberately unbound (§14): no key, no gesture"),
        "desktop",
    ),
)

#: Textual 8.2.8's own display table only renames `escape`, so the rest is spelled out here. Moved
#: from the retired overlay with `chord_display()` below it; the widget-layer twin in
#: `widgets/menubar.py` keeps its own copy for the reason recorded at that import (a widget must not
#: pull the app layer at import time), and both maps say the same two renames.
KEY_DISPLAY = {"question_mark": "?", "escape": "esc"}

def chord_display(key: str) -> str:
    """One binding key name as a human should read it (was `widgets/keyhelp.display`).

    The name now matches the identical helper the menu sheets derive their chords with
    (`widgets/menubar.py:chord_display`); `tests/test_help.py::DisplayMapTest` pins the two display
    maps against each other so they cannot drift apart.
    """
    return KEY_DISPLAY.get(key, key)


def binding_lines(*sources: type) -> list[tuple[str, str]]:
    """Every documented binding of the classes handed in, in `BINDINGS` order.

    The moved `_derived_lines()` pass, generalised: the two shell classes the desktop's table comes
    from, and any application view the Help app is describing, all answer the same question. A
    binding with no description is not a door, and a repeated key keeps its first line — exactly as
    the overlay did.

    The read is the class's **own** `BINDINGS`, not Textual's MRO merge, and that is the moved
    rule rather than an oversight: `Screen`/`App` carry `show=False` framework rows (`tab` →
    `app.focus_next`, `ctrl+q` → `quit`) that `WorkspaceScreen`'s and `NhsdApp`'s own lists
    overrule, so merging the bases would advertise the framework's words for keys the desktop
    answers differently. Every nhsd view declares its complete list on its own class, so nothing
    is missed by reading it directly.
    """
    lines: list[tuple[str, str]] = []
    seen: set[str] = set()
    for source in sources:
        for binding in getattr(source, "BINDINGS", ()):
            if not binding.description or binding.key in seen:
                continue
            seen.add(binding.key)
            lines.append((binding.key, binding.description))
    return lines


def table(*sources: type) -> list[tuple[str, str]]:
    """The desktop's key table: derived lines first, then the extras no binding list owns.

    `KEY_HELP`'s replacement (C4 ruling R3). Order is preserved from the overlay — the sources' own
    order decides, so `NhsdApp` first keeps `q` line one, the fact
    `tests/test_i18n.py`'s fresh-process proof reads — and a key already derived is never duplicated
    by an extra. Keys are the literal binding identifiers; render them with `chord_display()`.
    """
    derived = binding_lines(*sources)
    derived_keys = {key for key, _what in derived}
    return derived + [
        (key, what) for key, what, _family in EXTRA_HELP if key not in derived_keys
    ]


def extra_lines(family: str) -> list[tuple[str, str]]:
    """The extras of one Help tab's family, as `(key, description)` — the tabs' slice of the table."""
    return [(key, what) for key, what, item_family in EXTRA_HELP if item_family == family]


async def run(app: "App", action: str, namespace: "DOMNode") -> bool:
    """C3 — the desktop's ONE action executor: every door dispatches through here.

    A chord, a menu row, a bar chip and a palette command all end at the same
    `App.run_action(action, default_namespace=namespace)` call, and *that* is what makes them
    behave alike — §1's one-mechanism rule applied at the action layer, where C0 left its
    known `SkipAction` defect named for exactly this chunk:

    * a `check_action_<name>` hook still gates the action exactly as the key binding does;
    * `SkipAction` — the framework's "this action declines to run" signal — is caught inside
      `App._dispatch_action` (measured on 8.2.8, `textual/app.py:4285`), so a menu/palette
      `copy` over an empty selection is a clean no-op, not an exception. The hand-rolled
      `getattr(view, f"action_{name}")()` calls this replaced raised straight through;
    * a missing action method is a logged no-op, never a crash.

    The `namespace` is always handed in by the *caller* — the node the action was discovered
    on — and this function never consults focus, so no door can drift onto whatever widget
    holds the keyboard by the time the command runs (§14 as amended by C3 R2: capture at
    discovery, act on the captured target). `default_namespace` is exactly the parameter
    Textual's own key dispatch uses, which is what keeps the parity claim structural rather
    than aspirational.
    """
    return await app.run_action(action, default_namespace=namespace)


__all__ = [
    "ACTION_INDEX",
    "APP_RAILS",
    "EXTRA_HELP",
    "GLOBAL",
    "GLOBAL_HEAD",
    "GLOBAL_TAIL",
    "KEY_DISPLAY",
    "Action",
    "app_open_binding",
    "binding_lines",
    "chord_display",
    "extra_lines",
    "run",
    "table",
    "to_bindings",
]
