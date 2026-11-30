"""Configuration schema and default values: the single source of default truth (§6).

Validation is intentionally modest — every key here must already have a consumer. Adding a knob
without a consumer is the creep §10 warns about.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field


@dataclass
class TerminalSettings:
    """Minimum-size policy (§14 decision 3) and the P11 render-mode choice."""

    min_cols: int = 80
    min_rows: int = 24
    # §11 P11: the window's two faces. "screen" parses the pty stream into the P10 model and
    # renders it (full-screen programs work *as window content*); "line" is the P7 5b-lite
    # window — bounded log, TERM=dumb — kept shipped as the honest fallback where the model is
    # not started. Anything else is a typo and is reset (§6: degrade, never brick).
    mode: str = "screen"


#: Accepted values of `terminal.mode` (§11 P11; the validator's enumeration, §6 style).
TERMINAL_MODES: tuple[str, ...] = ("screen", "line")

#: Accepted values of `shell.layout` (§11 P20). Declared here for the same reason `TERMINAL_MODES`
#: is: the validator's enumeration belongs to the schema, not to the subsystem that reads it — and
#: `wm/geometry.py` must not become a settings.py dependency. `tests/test_tiling.py` pins the two
#: spellings against each other, so the duplication cannot drift.
LAYOUT_MODES: tuple[str, ...] = ("floating", "tiled")


@dataclass
class ShellSettings:
    """The P0 shell's visible surface (§8 clock cadence) and §4's workspace count."""

    clock_seconds: float = 1.0
    show_clock: bool = True
    show_hostname: bool = True
    show_terminal_info: bool = True
    show_metrics: bool = True
    # §4: N workspaces, default 2, configurable 1–4. The consumer is the window manager's mount
    # set (`WindowManager.workspaces`), live through `WorkspaceScreen._on_config_changed` (§11 P7).
    workspaces: int = 2
    # §11 P20: the arrangement a workspace *boots in*. `floating` is P1's contract and the shipped
    # default; `tiled` starts every untouched workspace on the grid. The consumer is the window
    # manager (`WindowManager.set_default_layout`), live for the workspaces nobody has toggled.
    layout: str = "floating"


@dataclass(frozen=True)
class TileShortcut:
    """One configured file/folder shortcut shown as a compact tile on the desktop.

    Post-P23 enhancement (compact desktop tiles): this is *data*, not a section of `Config` —
    `label` and `path` are user-configured strings rendered escaped and never marked (§9), and
    `path` keeps the ``~`` spelling because expansion is the consumer's job
    (`FileService.expand` / `paths.absolute` — the one home-dir rule, §6). `launch_app` is a
    registry *id*: the tile grid launches through `DesktopContext.open_app` and nothing here
    names a view or builds a command (§3, §9).

    Frozen because a desktop-tile entry is declaration; the widgets layer must not edit it.
    """

    label: str
    path: str
    launch_app: str = "files"


#: The shipped shortcuts (§11's proof-of-concept set). Home always exists; the two standard
#: user directories are the ones a fresh desktop most often wants a door to. Deliberately not
#: yet a JSON-editable `Config` section: `tile_shortcuts()` is the seam that a later version
#: re-points at the settings file without the widget or the shell changing.
DEFAULT_TILE_SHORTCUTS: tuple[TileShortcut, ...] = (
    TileShortcut("Home", "~"),
    TileShortcut("Downloads", "~/Downloads"),
    TileShortcut("Documents", "~/Documents"),
)


def tile_shortcuts() -> tuple[TileShortcut, ...]:
    """The folder shortcuts the desktop tiles compose. The one read path, so a later version
    has exactly one door to widen (§6's pattern: consumers call, they do not re-derive)."""
    return DEFAULT_TILE_SHORTCUTS


@dataclass
class SystemSettings:
    """Cadence for the P2 system service (§8 update-interval table)."""

    sample_seconds: float = 3.0
    disk_seconds: float = 30.0
    disk_timeout_seconds: float = 5.0
    history_samples: int = 60


@dataclass
class LauncherSettings:
    """Limits for captured subprocess output (§8: cap output volume everywhere)."""

    output_lines: int = 500
    output_line_bytes: int = 512
    terminate_grace_seconds: float = 2.0
    # §11 P11: the terminal's face travels with the settings the view already receives, so
    # a directly-constructed `TerminalView(launcher, config.launcher)` honours
    # `terminal.mode` exactly like the registry door. The validator mirrors the real
    # `terminal.mode` in here at load time; nothing reads it as a second source of truth.
    terminal_mode: str = "screen"


@dataclass
class FilesSettings:
    """Bounds for filesystem enumeration (§8: "bounds + depth limits mandatory")."""

    max_entries: int = 2000
    max_read_bytes: int = 262144
    # How many entries one worker hop enumerates. The scan is incremental so the UI can paint between
    # batches (§8: a 100k directory must not be one blocking call).
    scan_batch: int = 1000
    # Rows materialised in the table at a time. `max_entries` bounds what is *kept*; this bounds what
    # is *drawn* — the §11 P4 rule that a directory listing is not a widget list.
    page_rows: int = 100
    # §9's mutation boundary: deletes, renames and new folders are only allowed at or below here.
    # Empty means `$HOME`; a relative value is invalid and ignored (§6's rule for every path setting).
    root: str = ""
    # Where the trash lives. Empty means the XDG data dir (§6), i.e. ~/.local/share/nhsd/trash.
    trash_dir: str = ""
    # §8: FileMonitor is a poller, watched directories only, 1–2 s.
    watch_seconds: float = 1.5


@dataclass
class NotifySettings:
    """§5: the notification history is bounded, never a growing log."""

    history_limit: int = 100


@dataclass
class SearchSettings:
    """Bounds for the §11 P15 path index. The index is disposable cache (§6), and the walk is
    bounded (§8), so every number here is a *ceiling*, not a promise of work."""

    # Colon-separated absolute directories to index — the same shape as `$PATH`/`XDG_CONFIG_DIRS`
    # (§6's rule for path lists). Empty means `$HOME`, like `files.root`; `/` is never accepted,
    # so no default can index the whole system (§11 P15: "defaults must never index /").
    # Items are validated by `services/search.py` when the index is planned, not here: knowing
    # which roots *exist* and what they resolve through is the filesystem's answer, not the
    # schema's.
    roots: str = ""
    # Hard ceiling on indexed paths. The walk stops at it and says "capped" rather than lying
    # that the tree is small (§8's bound-and-be-honest rule, `files.max_entries` for the whole
    # index). 100,000 is the phase's own gate size, so the default covers the promised use.
    max_entries: int = 100000
    # Rows the candidate filter may hand to `textual.fuzzy` for one query. The ranking cost is
    # linear in this number, which is why it is a setting and not an unbounded fetch.
    candidates: int = 2000
    # Result rows materialised in the table at a time — P4's rule again: hits are data, not
    # one widget per hit.
    page_rows: int = 25
    # Recursion ceiling below each root. Symlinks are never followed, so a walk cannot loop;
    # depth bounds the pathological deep-chain case and the delete-the-subtree work instead.
    max_depth: int = 24


@dataclass
class ThemeSettings:
    """§6: which theme is selected, and the capability override for lying terminals (§7)."""

    # The id of a theme file (§6 "Themes as files"). A name that does not resolve falls back to the
    # service's default with a warning — the desktop must never fail to paint over a typo.
    name: str = "nhsd-night"
    # "auto" trusts the detection (Rich's `$TERM`/`$COLORTERM` read); anything else forces the
    # downgrade tier — "standard" pins the 8-colour ANSI presentation even on a truecolour terminal.
    color_system: str = "auto"


#: Accepted values of `theme.color_system`; anything else is warned about and reset (§6).
COLOR_SYSTEM_CHOICES: tuple[str, ...] = ("auto", "none", "standard", "eight_bit", "truecolor")


@dataclass
class EditorSettings:
    """The standalone editor window's own face and behaviour (Control Panel redesign).

    These are *not* desktop-theme settings, and that separation is the point: the desktop paints
    from `ThemeSettings` through Textual's registered themes, while everything here is read by
    `apps/editor/view.py` — the face fields when it constructs its text area, the spelling pair
    live through its `config.changed` subscription — for that window only. A user can keep the
    NHS desktop colours and still work in green-on-black text (§11 P6's editor stays the
    plain-text half of the editor/IDE pair — a colour knob does not change that).

    Empty colour strings mean "inherit the desktop theme" — the shipped defaults therefore
    reproduce the pre-Control-Panel editor exactly (`soft_wrap=False, show_line_numbers=False`,
    colours inherited; the same values `EditorView.compose` hardcoded before this section
    existed, and `f2` still toggles wrap per window on top of the configured default).

    The spelling pair joined the section when §11 Phase A's controls moved home from the AI
    category: dictionary-based spellcheck is an editor behaviour, not an AI provider (§2's rule
    — the `editor`/`ide` sections are per-application defaults their windows read — decides it),
    and `validate()` migrates the old `ai.spellcheck_*` keys rather than let them die silently.
    """

    soft_wrap: bool = False
    show_line_numbers: bool = False
    # Shape is checked here (empty, #rgb/#rgba/#rrggbb/#rrggbbaa hex, or one bare colour name);
    # whether the name *resolves* is Textual's question, asked once by the widget that paints it
    # — the same split §6 draws for `theme.name` (the schema cannot see the colour table).
    foreground: str = ""
    background: str = ""
    # §11 Phase A (re-homed): live word spellcheck, run by the *system* hunspell
    # (`services/spellcheck.py` discovers the dictionaries; the launcher runs one-shot checks).
    # Both are read live — `spellcheck` off removes the squiggles from open windows through
    # `config.changed`, no restart. `spellcheck_dictionary` names a dictionary; the panel offers
    # only the ones installed on this box plus `auto`, and `validate` checks *shape* — whether a
    # hand-edited name still resolves is the consumer's question (§6's split, same as
    # `theme.name`), answered by degrading to no squiggles with a status note, never an error.
    spellcheck: bool = True
    spellcheck_dictionary: str = "auto"


#: The only shape-valid special value of `editor.spellcheck_dictionary` besides a dictionary
#: token; `services/spellcheck.AUTO_LANGUAGE` is the consumer's spelling of the same word,
#: pinned equal by `tests/test_settings.py` (the schema must not import services — consumers
#: align to the schema, not the other way around).
SPELLCHECK_DICTIONARY_SPECIAL: tuple[str, ...] = ("auto",)


@dataclass
class IdeSettings:
    """The IDE window's own defaults (Control Panel redesign).

    Same rule as `EditorSettings`: this configures the NHS IDE window, never the desktop. The
    consumer is `apps/ide/view.py`, which reads every field when the window builds its panes and
    buffers, so a change lands in the *next* IDE window — the defaults here reproduce exactly what
    the window hardcoded before this section existed (tree shown, line numbers on, Textual's own
    `soft_wrap=True` default, highlighting declared per file).
    """

    show_file_tree: bool = True
    show_line_numbers: bool = True
    soft_wrap: bool = True
    # When off, the IDE declares no language: buffers open plain text even where a grammar is
    # installed (`apps/ide/editing.py::apply_language` is the one door, asked with `None`).
    syntax_highlighting: bool = True


@dataclass
class Config:
    terminal: TerminalSettings = field(default_factory=TerminalSettings)
    shell: ShellSettings = field(default_factory=ShellSettings)
    system: SystemSettings = field(default_factory=SystemSettings)
    launcher: LauncherSettings = field(default_factory=LauncherSettings)
    files: FilesSettings = field(default_factory=FilesSettings)
    search: SearchSettings = field(default_factory=SearchSettings)
    notify: NotifySettings = field(default_factory=NotifySettings)
    theme: ThemeSettings = field(default_factory=ThemeSettings)
    editor: EditorSettings = field(default_factory=EditorSettings)
    ide: IdeSettings = field(default_factory=IdeSettings)


def default_config() -> Config:
    """Fresh default instance — never a shared mutable."""
    return Config()


# Nested sections the validator knows how to build. A settings block missing from here is reported as
# "not a section", so the list must grow with `Config`.
SECTIONS: tuple[type, ...] = (
    TerminalSettings,
    ShellSettings,
    SystemSettings,
    LauncherSettings,
    FilesSettings,
    SearchSettings,
    NotifySettings,
    ThemeSettings,
    EditorSettings,
    IdeSettings,
)


def default_map() -> dict:
    """Defaults as a plain dict, which is what the JSON layer merges against."""
    return dataclasses.asdict(default_config())


def is_note_key(key: str) -> bool:
    """Keys starting with ``_`` are the documented comment slot (§6)."""
    return key.startswith("_")


def _coerce(value: object, kind: type, path: str, warnings: list[str]) -> object:
    if kind is bool:
        if isinstance(value, bool):
            return value
        warnings.append(f"{path}: expected true/false, got {type(value).__name__}")
        return None
    if kind is int:
        # bool is an int subclass, but "true" is not a number of columns.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            warnings.append(f"{path}: expected a number, got {value!r}")
            return None
        return int(value)
    if kind is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            warnings.append(f"{path}: expected a number, got {value!r}")
            return None
        return float(value)
    if kind is str:
        if isinstance(value, str):
            return value
        warnings.append(f"{path}: expected a string, got {value!r}")
        return None
    warnings.append(f"{path}: unhandled type {kind}")  # pragma: no cover - schema has no such field
    return None


def _build(cls: type, data: dict, prefix: str, warnings: list[str]):
    kwargs: dict[str, object] = {}
    field_types = {f.name: f.type for f in dataclasses.fields(cls)}
    for key, value in data.items():
        if is_note_key(key):
            continue
        if key not in field_types:
            warnings.append(f"{prefix}{key}: unknown setting (ignored)")
            continue
        expected = field_types[key]
        if dataclasses.is_dataclass(value) or isinstance(value, dict):
            nested_cls = _resolve_type(expected)
            if nested_cls is None:
                warnings.append(f"{prefix}{key}: not a section (ignored)")
                continue
            kwargs[key] = _build(
                nested_cls, value if isinstance(value, dict) else {}, f"{prefix}{key}.", warnings
            )
        else:
            coerced = _coerce(value, _resolve_scalar(expected), f"{prefix}{key}", warnings)
            if coerced is not None:
                kwargs[key] = coerced
    return cls(**kwargs)


def _resolve_type(annotation):
    """Field annotations are strings under ``from __future__ import annotations``."""
    name = annotation if isinstance(annotation, str) else getattr(annotation, "__name__", "")
    for candidate in SECTIONS:
        if candidate.__name__ == name:
            return candidate
    return None


def _resolve_scalar(annotation) -> type:
    name = annotation if isinstance(annotation, str) else getattr(annotation, "__name__", "")
    return {"int": int, "float": float, "bool": bool, "str": str}.get(name, str)


def validate(raw: dict) -> tuple[Config, list[str]]:
    """Merge a raw mapping over the defaults and report problems without raising (§6)."""
    warnings: list[str] = []
    if not isinstance(raw, dict):
        return default_config(), ["config file must contain a JSON object; using defaults"]
    raw = _migrate_legacy_spellcheck(raw, warnings)
    merged = _deep_merge(default_map(), raw)
    config = _build(Config, merged, "", warnings)
    _sanitise(config, warnings)
    return config, warnings


#: §11 Phase A relocation: spellcheck settings moved from the (removed) `ai` section into
#: `editor`, renamed to read in their new context. A file written during the AI-tab window
#: keeps its values — silently reverting a user's setting to the default is a bug, not a
#: migration. The mapping is this table; the behaviour is `_migrate_legacy_spellcheck`.
LEGACY_AI_SPELLCHECK_KEYS: dict[str, str] = {
    "spellcheck_enabled": "spellcheck",
    "spellcheck_language": "spellcheck_dictionary",
}


def _migrate_legacy_spellcheck(raw: dict, warnings: list[str]) -> dict:
    """Rewrite old `ai.spellcheck_*` entries as `editor.spellcheck*` before the merge.

    Runs on the raw mapping (the merged one cannot distinguish "user set the default" from
    "default stands"), copies rather than mutating the caller's dict, and reports every step
    through the ordinary warnings channel (§6: a degrade or a move says so; `nhsd --version`
    and the boot path already print them). Precedence: a new-spelling `editor` entry wins over
    the legacy one — the Control Panel only ever writes the new names since the move, so the
    newer statement of intent is the new key, and the legacy line is reported as superseded.
    An `ai` block emptied by the move disappears (its values now live); one still holding
    other entries stays, where the normal unknown-key warning reports it (§6: no silent drops).
    """
    legacy = raw.get("ai")
    if not isinstance(legacy, dict):
        return raw
    moved = {k: v for k, v in legacy.items() if k in LEGACY_AI_SPELLCHECK_KEYS}
    if not moved:
        return raw
    out = dict(raw)
    editor_block = dict(out["editor"]) if isinstance(out.get("editor"), dict) else {}
    for old_key, value in moved.items():
        new_key = LEGACY_AI_SPELLCHECK_KEYS[old_key]
        if new_key in editor_block:
            warnings.append(
                f"ai.{old_key}: superseded by editor.{new_key} in the same file (ignored)"
            )
        else:
            editor_block[new_key] = value
            warnings.append(
                f"ai.{old_key}: moved to editor.{new_key} (spellcheck settings changed section)"
            )
    out["editor"] = editor_block
    remaining = {k: v for k, v in legacy.items() if k not in moved and not is_note_key(k)}
    if remaining:
        out["ai"] = remaining
    else:
        del out["ai"]
    return out


def _sanitise(config: Config, warnings: list[str]) -> None:
    """Keep values inside the range the shell can actually render."""
    if config.shell.clock_seconds <= 0:
        warnings.append("shell.clock_seconds must be > 0; reset to 1")
        config.shell.clock_seconds = 1.0
    # §11 P11: the terminal's render mode is an enumerated string; an unknown value is a typo and
    # the window still has to open on something honest — the model, the phase's shipped default.
    _one_of(config.terminal, "mode", TERMINAL_MODES, "terminal.mode", warnings)
    config.launcher.terminal_mode = config.terminal.mode
    # 80x24 is the supported floor; a lower value would draw the desktop on terminals the
    # architecture declares unsupported, so it is clamped up rather than trusted.
    if config.terminal.min_cols < 80 or config.terminal.min_rows < 24:
        warnings.append("terminal.min_cols/min_rows cannot go below the supported 80x24 floor; clamped")
        config.terminal.min_cols = max(80, config.terminal.min_cols)
        config.terminal.min_rows = max(24, config.terminal.min_rows)
    # Service cadences: a zero or negative interval would spin the event loop, and an unbounded
    # buffer is the memory failure §8 calls out, so both are clamped rather than honoured.
    _positive(config.system.sample_seconds, "system.sample_seconds", 3.0, config, warnings)
    _positive(config.system.disk_seconds, "system.disk_seconds", 30.0, config, warnings)
    _positive(config.system.disk_timeout_seconds, "system.disk_timeout_seconds", 5.0, config, warnings)
    _bounded(config.system, "history_samples", 2, 600, 60, warnings)
    _bounded(config.launcher, "output_lines", 10, 5000, 500, warnings)
    _bounded(config.launcher, "output_line_bytes", 40, 4096, 512, warnings)
    _positive(config.launcher.terminate_grace_seconds, "launcher.terminate_grace_seconds", 2.0, config, warnings)
    _bounded(config.files, "max_entries", 1, 20000, 2000, warnings)
    _bounded(config.files, "max_read_bytes", 1024, 8 * 1024 * 1024, 262144, warnings)
    _bounded(config.files, "scan_batch", 50, 20000, 1000, warnings)
    _bounded(config.files, "page_rows", 10, 2000, 100, warnings)
    _positive(config.files.watch_seconds, "files.watch_seconds", 1.5, config, warnings)
    _path_setting(config.files, "root", "files.root", warnings)
    _path_setting(config.files, "trash_dir", "files.trash_dir", warnings)
    # §11 P15: the search index is a bounded cache. Every ceiling is clamped rather than trusted —
    # an unbounded `max_entries` is the unbounded-memory failure §8 names, and the roots *items*
    # are checked by the service when it plans the walk (the schema cannot ask the filesystem).
    _bounded(config.search, "max_entries", 1000, 1_000_000, 100_000, warnings)
    _bounded(config.search, "candidates", 50, 20_000, 2_000, warnings)
    _bounded(config.search, "page_rows", 5, 200, 25, warnings)
    _bounded(config.search, "max_depth", 1, 64, 24, warnings)
    _bounded(config.notify, "history_limit", 1, 1000, 100, warnings)
    # §4: workspaces are 1..4. Outside that range the desktop would either promise switching it
    # cannot show or refuse a configured single-workspace box, so out-of-range is clamped with a
    # warning, never honoured (§6: a bad value degrades, it does not brick the only UI).
    _bounded(config.shell, "workspaces", 1, 4, 2, warnings)
    # §11 P20: the arrangement a workspace boots in. An unknown word is a typo, and the desktop has
    # to start somewhere honest — P1's free-floating contract — the same way `terminal.mode` resets
    # to the shipped face (§6: degrade, never brick).
    _one_of(config.shell, "layout", LAYOUT_MODES, "shell.layout", warnings)
    # §6: a theme name is only validated to be a non-empty string here — whether it *exists* is the
    # theme service's question, because themes are discovered from files at run time, and an unknown
    # name falls back with a warning rather than rewriting the user's file (§11 P6).
    if not config.theme.name.strip():
        warnings.append("theme.name must not be empty; reset to nhsd-night")
        config.theme.name = "nhsd-night"
    _one_of(config.theme, "color_system", COLOR_SYSTEM_CHOICES, "theme.color_system", warnings)
    # Control Panel: the editor's own colours. Shape only — a colour *name* resolves (or not) inside
    # the widget that paints it, the same split §6 draws for theme names (§6: degrade, never brick).
    _colour_setting(config.editor, "foreground", "editor.foreground", warnings)
    _colour_setting(config.editor, "background", "editor.background", warnings)
    # §11 Phase A (re-homed with the settings move): the dictionary name is shape-checked only —
    # a dictionary that is not installed is the consumer's degrading question, never a boot
    # failure (§6's `theme.name` split, restated for hunspell files discovered at run time by
    # `services/spellcheck.py`). A bad value resets to "auto" (pick a dictionary that exists),
    # so spellcheck degrades to sensible default behaviour or to no squiggles, never an error.
    _spellcheck_dictionary(config, warnings)


def _spellcheck_dictionary(config: "Config", warnings: list[str]) -> None:
    """`editor.spellcheck_dictionary`: the literal "auto" or one dictionary-shaped name; else reset.

    The shape rule is duplicated in `services/spellcheck.py::is_language_token` (the consumer must
    not import the schema, and the schema must not see the filesystem — §11 P13's import-cost rule
    and §6's one-knob rule pull in opposite directions here, the same split `shell.layout` draws
    against `wm/geometry.py`). `tests/test_settings.py` pins the two spellings agree, so the
    duplication cannot drift.
    """
    value = config.editor.spellcheck_dictionary
    if not isinstance(value, str):
        warnings.append("editor.spellcheck_dictionary: expected a string; reset to auto")
        config.editor.spellcheck_dictionary = SPELLCHECK_DICTIONARY_SPECIAL[0]
        return
    text = value.strip()
    if text in SPELLCHECK_DICTIONARY_SPECIAL:
        config.editor.spellcheck_dictionary = text
        return
    if text and _language_shape_ok(text):
        config.editor.spellcheck_dictionary = text
        return
    warnings.append(
        "editor.spellcheck_dictionary must be 'auto' or a dictionary name (e.g. en_AU); reset to auto"
    )
    config.editor.spellcheck_dictionary = SPELLCHECK_DICTIONARY_SPECIAL[0]


def _language_shape_ok(text: str) -> bool:
    """ASCII dictionary-name shape: starts with a letter, alphanumerics with single `_`/`-`."""
    if not text or len(text) > 32 or not text.isascii():
        return False
    if not text[0].isalpha():
        return False
    previous_sep = False
    for char in text:
        if char in "_-":
            if previous_sep:
                return False
            previous_sep = True
        elif not char.isalnum():
            return False
        else:
            previous_sep = False
    return not previous_sep


def _colour_setting(section, name: str, path: str, warnings: list[str]) -> None:
    """An inherit-empty colour: ``#rgb``/``#rgba``/``#rrggbb``/``#rrggbbaa`` hex or one bare name.

    Anything else is warned about and reset to the empty string (= inherit the desktop theme), so
    a typo in a colour can never reach a widget — whether the *name* resolves is the consumer's
    question, answered with its own try/except, and a wrong answer is inheritance, not a crash.
    Deliberately textual-free: `settings.py` is read by the CLI (`--version`) and the validator
    must not grow a framework import (§11 P13's import-cost rule).
    """
    value = getattr(section, name)
    if not isinstance(value, str):
        warnings.append(f"{path}: expected a string, ignored")
        setattr(section, name, "")
        return
    text = value.strip()
    if not text:
        setattr(section, name, "")
        return
    if text.startswith("#"):
        digits = text[1:]
        if len(digits) in (3, 4, 6, 8) and all(c in "0123456789abcdefABCDEF" for c in digits):
            setattr(section, name, text.lower())
            return
    elif text.isascii() and text[0].isalpha() and all(
        c.isalnum() or c in "_-" for c in text
    ) and len(text) <= 32:
        setattr(section, name, text.lower())
        return
    warnings.append(f"{path} must be #rgb/#rrggbb hex or a colour name; ignored")
    setattr(section, name, "")


def _path_setting(section, name: str, path: str, warnings: list[str]) -> None:
    """A configured directory must be absolute or absent, exactly the §6 rule for the XDG variables.

    A relative root would be measured against whatever cwd the desktop happened to start in, and §9's
    mutation boundary must not depend on that.
    """
    value = getattr(section, name)
    if not isinstance(value, str):
        warnings.append(f"{path}: expected a string, ignored")
        setattr(section, name, "")
        return
    if value and not value.startswith("/"):
        warnings.append(f"{path} must be an absolute path; ignored")
        setattr(section, name, "")


def _bounded(section, name: str, low: int, high: int, fallback: int, warnings: list[str]) -> None:
    value = getattr(section, name)
    if isinstance(value, int) and low <= value <= high:
        return
    section_name = type(section).__name__.removesuffix("Settings").lower()
    warnings.append(f"{section_name}.{name} must be between {low} and {high}; reset to {fallback}")
    setattr(section, name, fallback)


def _one_of(section, name: str, choices: tuple[str, ...], path: str, warnings: list[str]) -> None:
    """An enumerated string: anything outside the list is warned about and reset (§6)."""
    value = getattr(section, name)
    if value in choices:
        return
    warnings.append(f"{path} must be one of {', '.join(choices)}; reset to {choices[0]}")
    setattr(section, name, choices[0])


def _positive(value: float, path: str, fallback: float, config: Config, warnings: list[str]) -> None:
    if value > 0:
        return
    warnings.append(f"{path} must be > 0; reset to {fallback}")
    section_name, field_name = path.split(".")
    setattr(getattr(config, section_name), field_name, fallback)


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursive dict merge where the override wins (§6)."""
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def overrides_of(config: Config) -> dict:
    """Only the keys whose value differs from the default (§6: keep the user file readable)."""
    full = dataclasses.asdict(config)
    defaults = default_map()

    def diff(actual: dict, base: dict, prefix: str = "") -> dict:
        changed: dict = {}
        for key, value in actual.items():
            if key not in base:
                changed[key] = value
            elif isinstance(value, dict) and isinstance(base[key], dict):
                nested = diff(value, base[key], f"{prefix}{key}.")
                if nested:
                    changed[key] = nested
            elif value != base[key]:
                changed[key] = value
        return changed

    return diff(full, defaults)
