"""The `keys.map` override validator (C2 R7 of the keybind rethink, 2026-12-08).

`shell/actions.py` stays pure data (§2's arrow, pinned by `tests/test_actions.py`), so the
loader lives here: `WorkspaceScreen.on_mount` calls `load_keymap()` on the persisted map
*before* `App.set_keymap`, and every refusal or warning is a named note (§6: loud, named,
the desktop carries on with its default keys). The schema in `nhsd/settings.py` keeps its
shape-only contract — this module answers the semantic questions it deliberately left open.

The checks, one per ruling bullet, each returning its own note text:

1. **Unknown action id** -> warn, naming the id; the action keeps its default key. Only ids in
   `actions.ACTION_INDEX` remap at all — the fixed safety set carries no id (C1's rule), and the
   C2 list retired `switch_workspace(n)` with the `alt+digit` family (R2).
2. **Unparseable key string** -> warn; a key Textual can never name on an event is a dead door
   (8.2.8 stores any string `set_keymap` is given and simply never fires it — the silent-dead-
   key case this refuses instead).
3. **Wire safety** — a key with *no distinct classic byte* is refused as a sole global binding:
   `ctrl+shift+<letter>`, `alt+<char>`, `ctrl+h/i/j/m`, `super+*` and kitty-only names all fail.
   The oracle is 8.2.8's own decode table (`textual._ansi_sequences.ANSI_SEQUENCES_KEYS` — the
   names the classic parser actually emits) plus `unicodedata` for bare printables, the exact
   instruments §0 P6/P7, P15, P20 and the menu-bar chunk measured with. `tests/test_keymap.py`
   cross-pins it against the terminal surface's *encode* tables (`apps/terminal/surface.py`,
   reached through the registry — §3's one module that may know an app): encoder and decoder
   must agree on every name the surface forwards, so there is one oracle, not a hand-kept list.
   The owner ruling also names `ctrl+j` refused although 0x0A decodes to it (measured this
   chunk): it is the LINE FEED byte the enter family shares, so §0 P6's lesson decides it, not
   the table — the ruling's `ctrl+h/i/j/m` set is checked on the raw spelling too, so the
   Textual alias spellings (`ctrl+i` for tab, `ctrl+m` for enter) cannot step around it.
4. **Fixed safety keys** (R7: `q`, `ctrl+q`, the dialog `escape`s, `ctrl+pageup`/`ctrl+pagedown`,
   the six tiling chords, `ctrl+p`) -> refusal, always. The tiling/workspace members are *derived*
   from the id-less entries of `actions.GLOBAL`; the four outside that list are the ruling's
   named set. Alias spellings fold onto the primary name first (`ctrl+[` is `escape`).
5. **Framework widget tables** — a GLOBAL override landing on a chord `TextArea`, `Input`,
   `DataTable`, `Tree`, `ListView`, `DirectoryTree`, `Select`, `OptionList`, `Button`,
   `ScrollableContainer` or `ScrollView` binds -> refused with the key named. The tables are read
   live from 8.2.8 at import, so the guard follows a framework upgrade by itself.
6. **Terminal-child cost** — an accepted override that moves a *priority* global action onto a
   key the terminal surface forwards today -> one warn naming it: what the desktop takes with
   `priority` the child no longer receives (§11 P11's promise, kept visibly).

Two ids on one key is *not* refused here: Textual discovers that clash at dispatch, per
keypress. `clash_note()` holds the edge-triggered, bounded bookkeeping that
`NhsdApp.handle_bindings_clash` calls (the `workspace._watch_tiling` pattern), so one clashing
edge notifies once, never per press.
"""

from __future__ import annotations

import unicodedata
from typing import Iterable, Mapping, Optional

from textual._ansi_sequences import ANSI_SEQUENCES_KEYS
from textual.binding import Binding
from textual.containers import ScrollableContainer
from textual.keys import KEY_ALIASES, Keys
from textual.widgets import (
    Button,
    DataTable,
    DirectoryTree,
    Input,
    ListView,
    OptionList,
    Select,
    TextArea,
    Tree,
)
from textual.scroll_view import ScrollView  # lives outside `widgets/` in 8.2.8

from nhsd.apps import registry  # the sanctioned conduit to the terminal surface's encode table
from nhsd.shell import actions
from nhsd.util.i18n import _

#: Modifier names Textual uses in key strings, in the canonical order the decoder spells them
#: (`ANSI_SEQUENCES_KEYS` only ever emits `ctrl+shift+<nav>` for two-modifier names — measured
#: this chunk, which is why the order below matches the wire).
_MODIFIERS = ("ctrl", "alt", "shift", "super", "meta")

#: Keys the owner ruling refuses even where the decoder table has a name (§0 P6's lesson:
#: `ctrl+h/i/m` never arrive as themselves — they decode as backspace/tab/enter — and `ctrl+j`
#: arrives on the 0x0A LINE FEED byte, shared with the enter family. A desktop door that can
#: arrive as *another key* is not a distinct classic byte.)
_RULING_REFUSED = frozenset({"ctrl+h", "ctrl+i", "ctrl+j", "ctrl+m"})

#: `q`/`ctrl+q` (the shutdown doors, §14), `escape` (every dialog's cancel) and `ctrl+p`
#: (Textual's injected palette key) sit outside `actions.GLOBAL`; the workspace pair and the
#: six tiling chords of R7's fixed set are *derived* below from the id-less entries there, so
#: this literal part stays exactly the four names the ruling states and nothing can drift.
_FIXED_LITERALS = frozenset({"q", "ctrl+q", "escape", "ctrl+p"})

#: alias spelling -> primary name (the inverse of Textual's `KEY_ALIASES`), so writing `ctrl+[`
#: cannot step around the refusal of `escape`. `ctrl+at`/`ctrl+@` are the two spellings of the
#: one 0x00 name; the decoder table spells it `ctrl+@`, so the enum name folds onto that.
_ALIAS_TO_PRIMARY: dict[str, str] = {}
for _primary, _aliases in KEY_ALIASES.items():
    for _alias in _aliases:
        _ALIAS_TO_PRIMARY[_alias] = _primary
_ALIAS_TO_PRIMARY.setdefault("ctrl+at", "ctrl+@")


def _event_name(value: str | Keys) -> str:
    """The event-name string of one decoder-table value (`Keys` is a str-subclass enum).
    Not `_name` — the framework-shadow guard (`BANNED_SHADOWS`) bans that spelling package-wide."""
    return value.value if isinstance(value, Keys) else str(value)


def _decoder_names() -> frozenset[str]:
    """Every key name 8.2.8's classic decoder can emit, straight from its own table."""
    names: set[str] = set()
    for values in ANSI_SEQUENCES_KEYS.values():
        for value in values if isinstance(values, tuple) else (values,):
            if isinstance(value, (str, Keys)):  # IgnoredSequence entries carry no name
                names.add(_event_name(value))
    return frozenset(names)


#: The oracle's first limb, computed once from the framework table (no second list — see module).
_CLASSIC_NAMES = _decoder_names()


def _is_classic_name(name: str) -> bool:
    """True when the classic wire can carry one key *name* as its own distinct encoding.

    Three limbs, all framework tables: the decode table itself; a bare printable character (its
    UTF-8 text is its byte); a bare character's unicode-name spelling (`question_mark` = `?` —
    the reverse of the very `_character_to_key` the driver uses to name events). `super+*`,
    `alt+<char>`, `ctrl+shift+<letter>` and the kitty-only names fail every limb, which is what
    §0 P6/P7's measurements found on the real wire.
    """
    if name in _CLASSIC_NAMES:
        return True
    if len(name) == 1:
        return name.isprintable()
    try:
        character = unicodedata.lookup(name.replace("_", " ").upper())
    except KeyError:
        return False
    return len(character) == 1 and character.isprintable()


def widget_bound_keys() -> frozenset[str]:
    """The union of the framework widget BINDINGS tables R7 names.

    Read live from 8.2.8 (the classes P13/P15/P20's notes list by name, plus `Button`,
    `OptionList`, `ScrollableContainer` and `ScrollView` — the full focused-widget family): a
    focused widget answers its table before the screen, so a *global* door placed on one of
    these keys is a door a text area silently eats. Compound `"a,b"` rows are split.
    """
    classes = (
        TextArea,
        Input,
        DataTable,
        Tree,
        ListView,
        DirectoryTree,
        Select,
        OptionList,
        Button,
        ScrollableContainer,
        ScrollView,
    )
    names: set[str] = set()
    for widget_class in classes:
        for binding in getattr(widget_class, "BINDINGS", ()):
            for part in str(binding.key).split(","):
                names.add(part.strip())
    return frozenset(names)


#: The refuse-on-collision table, computed once (see `widget_bound_keys`).
WIDGET_BOUND_KEYS = widget_bound_keys()


def _fixed_keys() -> frozenset[str]:
    """R7's fixed safety set: the four named doors plus every id-less `GLOBAL` key, derived."""
    keys = set(_FIXED_LITERALS)
    keys.update(
        entry.key for entry in actions.GLOBAL if not entry.id
    )  # workspace pair + six tiling chords
    return frozenset(_ALIAS_TO_PRIMARY.get(key, key) for key in keys)


#: Checked against canonical (alias-folded) spellings — `ctrl+[` cannot smuggle past `escape`.
FIXED_KEYS = _fixed_keys()


def _fold(name: str) -> str:
    """Alias-fold a whole key name, following the chain to its primary spelling
    (`ctrl+space` -> `ctrl+at` -> `ctrl+@`; `ctrl+[` -> `escape`)."""
    for _ in range(4):  # the shipped alias graph is two links deep; four is margin, not magic
        folded = _ALIAS_TO_PRIMARY.get(name, name)
        if folded == name:
            break
        name = folded
    return name


def normalize_key(name: str) -> Optional[str]:
    """One key string to its canonical event spelling, or None when it cannot be one.

    Folds whole-name aliases first (so `ctrl+[` cannot step around the refusal of `escape`),
    splits modifiers from the base, rejects unknown words, empty parts and stray pluses, and
    re-joins in the decoder's modifier order. "Canonical" is all this decides; whether the
    *wire* can carry the name is `_is_classic_name`'s question.
    """
    name = _fold(name.strip().lower())
    if not name:
        return None
    parts = [part.strip() for part in name.split("+")]
    if any(not part for part in parts):
        return None
    base = parts[-1]
    modifiers = parts[:-1]
    if any(modifier not in _MODIFIERS for modifier in modifiers):
        return None
    ordered = [modifier for modifier in _MODIFIERS if modifier in modifiers]
    return "+".join(ordered + [base])


def parse_key_string(key: str) -> Optional[list[str]]:
    """A `keys.map` value into canonical part names; None when any part is not a key string.

    A comma list is the one shape Textual supports besides a single chord ("a,b" binds both);
    every part must canonicalise. This is the *parse* step only — refusal reasons for parseable
    but unwireable names live in `load_keymap`.
    """
    if not isinstance(key, str) or not key.strip():
        return None
    parts: list[str] = []
    for raw in key.split(","):
        canonical = normalize_key(raw)
        if canonical is None:
            return None
        parts.append(canonical)
    return parts or None


def _entry_note(action_id: str, key: str, reason: str) -> str:
    return _("keymap override {id} -> {key} refused: {reason}. The default key stays").format(
        id=f"'{action_id}'", key=f"'{key}'", reason=reason
    )


def _wire_reason(raw: str, canonical: str) -> str:
    """The named reason for a name the classic wire cannot carry (per ruling family)."""
    if raw in _RULING_REFUSED or canonical in _RULING_REFUSED:
        return _(
            "ctrl+h/i/j/m are not distinct classic bytes — they arrive as backspace, tab, the "
            "shared 0x0A line feed and enter (§0 P6's key-wire lesson, owner ruling)"
        )
    modifiers = canonical.split("+")[:-1]
    if "super" in modifiers or "meta" in modifiers:
        return _("no classic terminal sends a super or meta chord at all")
    if "alt" in modifiers:
        return _(
            "alt chords arrive on a classic wire as ESC plus a separate key, never as {canonical}"
        ).format(canonical=canonical)
    if "ctrl" in modifiers and "shift" in modifiers:
        return _(
            "ctrl+shift with a letter or punctuation has no classic byte — it arrives as the "
            "plain ctrl chord (§0 P6 addendum)"
        )
    if "ctrl" in modifiers:
        return _(
            "that name only exists on a kitty-protocol client; 8.2.8's classic decoder never "
            "emits it"
        )
    return _("8.2.8's classic decoder has no name {canonical} — nothing on the wire "
             "produces it").format(canonical=canonical)


def _terminal_child_gets(canonical_key: str) -> bool:
    """Would the terminal surface forward this key to its child today? The surface's own
    encoder answers — the same table the child's bytes are built with, not a copy (§11 P11)."""
    surface = registry.terminal_key_surface
    if canonical_key in surface.NOT_FORWARDED or canonical_key in surface._SCROLL_KEYS:
        return False
    return surface.encode_key(canonical_key, None) is not None


def load_keymap(
    overrides: Mapping[str, str],
    *,
    index: Optional[Mapping[str, actions.Action]] = None,
) -> tuple[dict[str, str], list[str]]:
    """Validate a persisted `keys.map` before it reaches `App.set_keymap` (R7).

    Returns `(accepted, notes)`: `accepted` is the sub-map safe to hand to Textual, `notes` one
    loud named line per refusal or warning — the caller shows them (§6: degrade, never brick,
    never silently). An unaccepted entry simply keeps its registry default key.
    """
    index = actions.ACTION_INDEX if index is None else index
    accepted: dict[str, str] = {}
    notes: list[str] = []
    for action_id, key in overrides.items():
        # Schema work (mapping of string pairs) belongs to `settings.py`; a non-string key is
        # refused here too so every public entry point of this module is self-contained (§6).
        if not isinstance(action_id, str) or not isinstance(key, str):
            notes.append(
                _("keymap override {id} -> {key} refused: a keymap entry is an action id "
                  "mapped to a key string, not {value}. The default keys stay").format(
                    id=repr(action_id), key=repr(key), value=type(key).__name__
                )
            )
            continue
        if action_id not in index:
            notes.append(
                _(
                    "keymap override for unknown action '{id}' ignored: no desktop action "
                    "answers that id (the fixed safety set carries no id by design, and C2 "
                    "retired the workspace-digit chords). The default keys carry on"
                ).format(id=action_id)
            )
            continue
        raw_parts = [raw.strip().lower() for raw in str(key).split(",")]
        parts = parse_key_string(str(key))
        if parts is None:
            notes.append(_entry_note(action_id, str(key), _("not a parseable key string")))
            continue
        if any(part in FIXED_KEYS for part in parts):
            fixed = next(part for part in parts if part in FIXED_KEYS)
            notes.append(
                _entry_note(
                    action_id,
                    str(key),
                    _("'{fixed}' is fixed safety — a door the desktop may never move (R7)").format(
                        fixed=fixed
                    ),
                )
            )
            continue
        unsafe = next(
            (
                (raw, canonical)
                for raw, canonical in zip(raw_parts, parts)
                if raw in _RULING_REFUSED or canonical in _RULING_REFUSED or not _is_classic_name(canonical)
            ),
            None,
        )
        if unsafe is not None:
            notes.append(_entry_note(action_id, str(key), _wire_reason(*unsafe)))
            continue
        if any(part in WIDGET_BOUND_KEYS for part in parts):
            owner = next(part for part in parts if part in WIDGET_BOUND_KEYS)
            notes.append(
                _entry_note(
                    action_id,
                    str(key),
                    _(
                        "a framework widget binds '{key}' — a focused child would eat the "
                        "global door (R7)"
                    ).format(key=owner),
                )
            )
            continue
        accepted[action_id] = key
        entry = index[action_id]
        if entry.priority and _terminal_child_gets(parts[0]):
            notes.append(
                _(
                    "keymap override {id} -> {key} accepted: a priority desktop binding "
                    "outranks the terminal surface's forwarding, so the terminal child stops "
                    "receiving that key (§11 P11's promise, paid here by ruling)"
                ).format(id=f"'{action_id}'", key=f"'{key}'")
            )
    return accepted, notes


def clash_note(
    seen: set[tuple[int, str]],
    clashed_bindings: Iterable[Binding],
    node: object,
    *,
    limit: int = 32,
) -> Optional[str]:
    """Edge-triggered, bounded bookkeeping for `NhsdApp.handle_bindings_clash` (R7).

    Textual calls that hook on *every keypress* through the clashing chain; this turns the
    stream into one note per (node, key) edge — the `_watch_tiling` pattern from §11 P20.
    `seen` is caller-owned (one set per app instance) and capped: past `limit` edges the slate
    clears rather than growing with how often the keys are pressed.
    """
    keys = "+".join(sorted({binding.key for binding in clashed_bindings}))
    if not keys:  # pragma: no cover - Textual always names the clashed key
        return None
    edge = (id(node), keys)
    if edge in seen:
        return None
    if len(seen) >= limit:
        seen.clear()
    seen.add(edge)
    return _(
        "keymap clash on {keys}: two actions answer the same key once keys.map is applied. "
        "The most focused binding wins — edit keys.map so each action keeps its own key"
    ).format(keys=keys)


__all__ = [
    "FIXED_KEYS",
    "WIDGET_BOUND_KEYS",
    "clash_note",
    "load_keymap",
    "normalize_key",
    "parse_key_string",
    "widget_bound_keys",
]
