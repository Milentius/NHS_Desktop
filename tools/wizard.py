#!/usr/bin/env python3
"""The pre-install configuration wizard (`tools/wizard.py`) — P2, delivered 2026-12-10.

What this is
------------
A full-screen `curses` wizard that runs BEFORE nhsd exists on the box: `install.sh` invokes it after
its preflight refusals and before the staging build, the user picks the settings that matter to them,
and the wizard leaves one file — a P1 preset batch — in nhsd's own state root. The desktop applies
that batch once at next boot (`nhsd/services/presets.py`) through its own single validator. The
wizard never writes `config.json` and never starts the desktop.

Why it is stdlib-only (owner ruling W-R1)
-----------------------------------------
When this runs, the desktop is not installed: there is no `.venv`, no Textual, nothing but the Debian
system `python3` — which is also what `install.sh` has already verified. So this file imports
**nothing** from `nhsd` and nothing third-party. `tests/test_wizard.py` pins both facts by parsing
this file, and one of those tests cross-checks the schema mirror below against the live
`nhsd.settings.Config`, because a mirror nobody checks is a mirror that drifts.

The schema mirror (owner ruling W-R9)
-------------------------------------
`SCHEMA` transcribes `nhsd/settings.py`'s `Config` (15 sections / 65 fields; W-R9's original
transcription was 13/60 at HEAD `eaa9600` on 2026-12-10, W1's `window` section grew it to 14/61,
BM3's `bashrc` section to 15/62, AI-1's `ai.protocol` field to 15/63 and IDE-AI-1's two IDE-panel
prompt fields to 15/65) as of the current tree, in
schema order, minus five named fields
(`EXCLUDED`) → 60 offered knobs. The
panel's reserved-field precedent is `nhsd/apps/settings/categories.py::RESERVED_PANEL_FIELDS`. When the
schema grows, the drift test fails and this table grows with it — nothing else.

What it writes (owner rulings W-R3/R4/R5)
-----------------------------------------
Only `$XDG_STATE_HOME/nhsd/presets.json` (fallback `~/.local/state/nhsd/presets.json`), the P1
envelope verbatim, holding **only the pairs the user actually changed** from the schema defaults —
overrides-only, mirroring `nhsd.settings.overrides_of`. Directory 0700, file 0600, one atomic
`os.replace`. An existing batch is never clobbered without an explicit yes on its own screen.
`install.sh` itself still never touches the state root: the narrow D7 amendment lives in the
later-rulings table of `architecture/README.md`.

How little it decides (owner ruling W-R6)
-----------------------------------------
A dumb collector: shape-only sanity (a number field gets a number, a bool gets a bool). No ranges, no
membership, no existence checks — one validator lives in the desktop (T1) and answers at boot with the
batch named. The one thing that gets an extra screen is not validation but disclosure: `ai.enabled =
true` arms a network door, so it is confirmed with `base_url` shown and the owner's exact phrase
(W-R7).

Known limitations (recorded in `architecture/development-notes.md`, P2 entry)
-----------------------------------------------------------------------------
* **Strings are plain English literals.** `nhsd/util/i18n.py` is not importable here (W-R1), so the
  wizard is untranslated by necessity; P21's extraction covers `nhsd/` only, so nothing is missed.
* **Theme names come from filenames** (W-R2). Verified 2026-12-10: every built-in in `nhsd/themes/`
  has a `name` field equal to its filename stem. A *user* theme whose `name` differs from its filename
  would be listed under the filename; the desktop's T1 membership door then refuses that pair at boot
  rather than storing a phantom, so the worst case is a named refusal.
* Terminal below 60x20, no TTY, or no usable `curses`: one plain line, exit 0, install continues
  (W-R8 — degrade, never brick; the wizard can never be the reason an install fails).
"""

from __future__ import annotations

import argparse
import json
import os
import pwd
import sys
import tempfile
import time
from dataclasses import dataclass, field as dc_field
from pathlib import Path

try:  # stdlib, but not guaranteed on an exotic interpreter: the skip path must still work
    import curses
except ImportError:  # pragma: no cover - Debian's python3 ships curses
    curses = None  # type: ignore[assignment]

APP_NAME = "nhsd"
PRESETS_FILE_NAME = "presets.json"   # paths.py::PRESETS_FILE_NAME — the desktop's pending batch
PRESETS_VERSION = 1                  # services/presets.py::PRESETS_VERSION — the only envelope
MODE_PRIVATE_DIR = 0o700             # paths.py::MODE_PRIVATE_DIR (the state root's mode)
MODE_PRIVATE_FILE = 0o600            # every state file, as P1 R11 numbers them

#: The window floor under which the wizard declines to run (owner ruling W-R2, "~60x20").
MIN_COLS = 60
MIN_ROWS = 20

#: The one field painted as a choice list (W-R2); theme names are discovered, never hardcoded.
THEME_NAME_KEY = "theme.name"

#: The AI pair with its own screen: arming the door is a warn-before-write act (W-R7).
AI_ENABLED_KEY = "ai.enabled"

#: The literal the owner asked for on the arming screen, verbatim (W-R7).
AI_WARNING_PHRASE = "check carefully before proceeding"

#: Page-flow outcomes of the UI loop.
STAY = "stay"        # stay on the current page
ABORT = "abort"      # quit, nothing written
WRITTEN = "written"  # the batch landed
FAILED = "failed"    # the write raised OSError (reported as one line, exit 0)


# -- the schema mirror ---------------------------------------------------------------------

@dataclass(frozen=True)
class Field:
    """One knob: its `section.key` name, the control kind, the schema default, and a display label.

    `kind` picks the control (W-R2): `bool` → checkbox, `int`/`float`/`str` → text entry,
    `choice` → the theme list. `note` is a hint shown while editing — information, never a rule this
    program enforces (W-R6).
    """

    key: str
    label: str
    kind: str
    default: object
    note: str = ""

    @property
    def section(self) -> str:
        return self.key.split(".", 1)[0]

    @property
    def name(self) -> str:
        return self.key.split(".", 1)[1]


@dataclass(frozen=True)
class Section:
    """One page of the wizard, in `Config`'s field order (W-R2)."""

    name: str
    label: str
    blurb: str
    fields: tuple[Field, ...]


#: Pairs the wizard deliberately does NOT offer, each with its named reason (W-R6/W-R9).
EXCLUDED: dict[str, str] = {
    "ai.api_key": "secrets never travel through a presets file (the desktop's P1 R3 refuses it too); "
    "the wizard must not even offer it — §9's keyring trigger arms in its own phase",
    "launcher.terminal_mode": "a mirror the schema rewrites from terminal.mode at every load (P1 R4 "
    "refuses it); offering it would collect a value that silently vanishes",
    "keys.map": "the panel's own reserved field (RESERVED_PANEL_FIELDS): a dict[str, str] is not "
    "honest as a curses text entry, and the keymap editor is a later chunk",
    "window.sizes": "the panel's reserved per-app-sizes field (RESERVED_PANEL_FIELDS, W1): a "
    "dict[str, str] of app id -> 'COLSxROWS' is not honest as a single curses line, and the sizes "
    "editor is a later chunk — the field persists via the config file and reaches open_spec directly",
    "bashrc.overrides": "the panel's reserved saved-preset field (RESERVED_PANEL_FIELDS, BM3): a "
    "dict[str, str] of preset id -> 'builder state' is not honest as a single curses line, and the "
    "overrides editor is a later chunk — the field persists via the config file and the BashRC "
    "Manager's own Save door decodes and writes it, never this wizard",
}

#: The schema's `bool` knobs, spelled the way the dataclass annotations are.
BOOL = "bool"

_B = BOOL


def _f(key: str, label: str, kind: str, default: object, note: str = "") -> Field:
    return Field(key=key, label=label, kind=kind, default=default, note=note)


#: Transcribed from nhsd/settings.py: 15 sections / 65 fields, five fields excluded by `EXCLUDED`
#: → 60 offered knobs. tests/test_wizard.py pins this table against the live schema, so a schema
#: change fails a test instead of quietly hiding a knob.
SCHEMA: tuple[Section, ...] = (
    Section("terminal", "Terminal windows", "The size floor windows obey, and the pty face.", (
        _f("terminal.min_cols", "Minimum columns", "int", 80, "the desktop clamps to the 80 floor"),
        _f("terminal.min_rows", "Minimum rows", "int", 24, "the desktop clamps to the 24 floor"),
        _f("terminal.mode", "Terminal face", "str", "screen", "screen | line"),
    )),
    Section("shell", "Shell & clock", "The top panel, the clock, and how many workspaces.", (
        _f("shell.clock_seconds", "Clock interval (s)", "float", 1.0, "seconds per tick"),
        _f("shell.show_clock", "Show the clock", _B, True),
        _f("shell.show_hostname", "Show the hostname", _B, True),
        _f("shell.show_terminal_info", "Show terminal info", _B, True),
        _f("shell.show_metrics", "Show metrics", _B, True),
        _f("shell.workspaces", "Workspaces", "int", 2, "the desktop keeps 1..4"),
        _f("shell.layout", "Boot arrangement", "str", "floating", "floating | tiled"),
    )),
    Section("workspace", "Workspace switcher", "The taskbar chips: whether they show, and their colours.", (
        _f("workspace.show_switcher", "Show the switcher", _B, True),
        _f("workspace.ws1_bg", "Workspace 1 background", "str", "ansi_red", "an ansi_* colour name"),
        _f("workspace.ws1_fg", "Workspace 1 text", "str", "ansi_white", "an ansi_* colour name"),
        _f("workspace.ws2_bg", "Workspace 2 background", "str", "ansi_blue", "an ansi_* colour name"),
        _f("workspace.ws2_fg", "Workspace 2 text", "str", "ansi_white", "an ansi_* colour name"),
        _f("workspace.ws3_bg", "Workspace 3 background", "str", "ansi_magenta", "an ansi_* colour name"),
        _f("workspace.ws3_fg", "Workspace 3 text", "str", "ansi_white", "an ansi_* colour name"),
        _f("workspace.ws4_bg", "Workspace 4 background", "str", "ansi_bright_black",
           "an ansi_* colour name"),
        _f("workspace.ws4_fg", "Workspace 4 text", "str", "ansi_white", "an ansi_* colour name"),
    )),
    Section("system", "System sampling", "How often the desktop reads /proc, and how much it keeps.", (
        _f("system.sample_seconds", "Sample interval (s)", "float", 2.0),
        _f("system.disk_seconds", "Disk interval (s)", "float", 30.0),
        _f("system.disk_timeout_seconds", "Disk timeout (s)", "float", 5.0),
        _f("system.history_samples", "History samples", "int", 60),
    )),
    Section("launcher", "Launcher", "Bounds on captured subprocess output.", (
        _f("launcher.output_lines", "Output lines", "int", 500),
        _f("launcher.output_line_bytes", "Line length (bytes)", "int", 512),
        _f("launcher.terminate_grace_seconds", "Terminate grace (s)", "float", 2.0),
    )),
    Section("files", "File manager", "Its boundary, its trash, and its enumeration limits.", (
        _f("files.max_entries", "Max entries", "int", 2000),
        _f("files.max_read_bytes", "Max read (bytes)", "int", 262144),
        _f("files.scan_batch", "Scan batch", "int", 1000),
        _f("files.page_rows", "Page rows", "int", 100),
        _f("files.root", "Allowed root", "str", "", "empty means your home directory"),
        _f("files.trash_dir", "Trash directory", "str", "", "empty means ~/.local/share/nhsd/trash"),
        _f("files.watch_seconds", "Watch interval (s)", "float", 1.5),
    )),
    Section("search", "Search index", "What the path index walks, how deep, how much it keeps.", (
        _f("search.roots", "Index roots", "str", "", "absolute dirs, colon-separated; empty = home"),
        _f("search.max_entries", "Max indexed paths", "int", 100000),
        _f("search.candidates", "Candidates per query", "int", 2000),
        _f("search.page_rows", "Result page rows", "int", 25),
        _f("search.max_depth", "Max depth", "int", 24),
    )),
    Section("notify", "Notifications", "How much history the tray keeps.", (
        _f("notify.history_limit", "History limit", "int", 100),
    )),
    Section("theme", "Theme", "Which theme file paints the desktop, and the colour tier.", (
        _f(THEME_NAME_KEY, "Theme", "choice", "nhsd-night", "discovered from the theme files"),
        _f("theme.color_system", "Colour tier", "str", "auto",
           "auto | none | standard | eight_bit | truecolor"),
    )),
    Section("editor", "Editor", "The standalone editor window's own defaults.", (
        _f("editor.soft_wrap", "Soft wrap", _B, False),
        _f("editor.show_line_numbers", "Show line numbers", _B, False),
        _f("editor.foreground", "Foreground colour", "str", "", "empty inherits the desktop theme"),
        _f("editor.background", "Background colour", "str", "", "empty inherits the desktop theme"),
        _f("editor.spellcheck", "Spellcheck", _B, False, "needs hunspell installed"),
        _f("editor.spellcheck_dictionary", "Dictionary", "str", "auto", "auto or a dictionary name"),
    )),
    Section("ide", "IDE", "The NHS IDE window's own defaults.", (
        _f("ide.show_file_tree", "Show the file tree", _B, True),
        _f("ide.show_line_numbers", "Show line numbers", _B, True),
        _f("ide.soft_wrap", "Soft wrap", _B, True),
        _f("ide.syntax_highlighting", "Syntax highlighting", _B, True, "needs the syntax extra"),
    )),
    Section("ai", "AI endpoint", "One local model endpoint. Off until you arm it.", (
        _f(AI_ENABLED_KEY, "Enable AI requests", _B, False, "arming it gets its own screen"),
        _f("ai.base_url", "Base URL", "str", "http://127.0.0.1:11434", "http(s)://host[:port]"),
        # AI-1 (2026-12-18): the field that took the schema from 62 to 63. A plain `str` entry,
        # deliberately NOT the `choice` kind — that overlay is theme-discovery-only (W-R2) and this
        # chunk does not generalise it. The note states the two words the validator accepts.
        _f("ai.protocol", "Provider dialect", "str", "ollama", "ollama or openai"),
        _f("ai.model", "Model name", "str", "", "an ollama tag, e.g. qwen3.5:4b"),
        _f("ai.num_predict", "Max answer tokens", "int", 1024, "64..8192"),
        _f("ai.inline_instruction", "Inline-edit prompt", "str",
           "You are a code editor. Return only the replacement code for the supplied text. "
           "No explanations, no markdown fences.", "the system prompt the f5 edit sends"),
        _f("ai.inline_context_lines", "Context lines", "int", 10, "0..200"),
        # IDE-AI-1 (docs/ai-integration.md §0m): the schema grew two fields, not a section — the
        # IDE panel's two per-mode prompts. Plain `str` the curses row CAN paint (the `ai.protocol`
        # precedent, owner ruling 1 of AI-1: grow the mirror in lockstep, not the `choice` kind),
        # so both counts move by two (63→65 fields, 58→60 offered knobs) and the per-field
        # kind/default comparison below catches any drift.
        _f("ai.ide_plan_instruction", "IDE plan prompt", "str",
           "You are a code assistant in an IDE. Answer the user's question about the supplied file. "
           "The file is read-only context: explain, do not output replacement code or an edit.",
           "the system prompt the IDE plan mode sends"),
        _f("ai.ide_build_instruction", "IDE build prompt", "str",
           "You are a code editor in an IDE. Return only the code to insert at the cursor for the "
           "supplied instruction and plan. No explanations, no markdown fences.",
           "the system prompt the IDE build mode sends"),
    )),
    # `keys` (KeymapSettings.map), `window` (WindowSettings.sizes) and `bashrc` (BashrcSettings.overrides)
    # are the three sections with no offered knob — each a dict[str, str] the curses row cannot paint
    # honestly — so none gets a page: their whole story is in EXCLUDED. The drift test is the proof
    # that dropping them is deliberate.
)


def offered_fields() -> tuple[Field, ...]:
    """Every offered knob, in schema order — the wizard's complete list of questions."""
    return tuple(f for section in SCHEMA for f in section.fields)


def default_values() -> dict[str, object]:
    """The starting answer for every knob: the schema's own defaults, untouched."""
    return {f.key: f.default for f in offered_fields()}


# -- the paths, mirrored from nhsd/util/paths.py in stdlib (owner ruling W-R4) --------------

def home_dir(env: dict | None = None) -> Path:
    """`$HOME` when it is set and absolute, else the passwd entry, else `/`.

    Mirrors `paths.home_dir()`, including the reason: a cron-ish or `ssh -t` environment can run
    without a usable `$HOME`.
    """
    environ = os.environ if env is None else env
    raw = environ.get("HOME", "")
    if raw and os.path.isabs(raw):
        return Path(raw)
    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:  # pragma: no cover - the running uid always has a passwd entry
        return Path("/")


def _user_dir(env_var: str, default_relative: str, env: dict | None = None) -> Path:
    """Mirrors `paths._user_dir`: a value that is set but not absolute is IGNORED, never relative.

    That is the XDG rule paths.py applies, and why the fallback is `os.path.join(".local", "state")`
    rather than a literal — the same platform separator the desktop uses.
    """
    environ = os.environ if env is None else env
    raw = environ.get(env_var, "")
    base = Path(raw) if raw and os.path.isabs(raw) else home_dir(env) / default_relative
    return base / APP_NAME


def state_root(env: dict | None = None) -> Path:
    """`$XDG_STATE_HOME/nhsd`, else `~/.local/state/nhsd` — the desktop's own state root."""
    return _user_dir("XDG_STATE_HOME", os.path.join(".local", "state"), env)


def presets_path(env: dict | None = None) -> Path:
    """The one file this wizard may write — `paths.presets_file()`'s answer, re-derived."""
    return state_root(env) / PRESETS_FILE_NAME


def user_themes_dir(env: dict | None = None) -> Path:
    """Where users drop their own themes: `theme.py::user_themes_dir()`'s rule, stdlib form."""
    return _user_dir("XDG_CONFIG_HOME", ".config", env) / "themes"


def builtin_themes_dir(explicit: str = "", script: str | None = None) -> Path:
    """The packaged theme files — `nhsd/themes/` beside this checkout, never imported from nhsd.

    `theme.py::builtin_themes_dir()` resolves its own module's neighbour; the equivalent here is this
    script's location (`<root>/tools/wizard.py` → `<root>/nhsd/themes`), with `install.sh` able to
    name the directory outright through `--themes-dir`.
    """
    if explicit:
        return Path(explicit)
    origin = Path(script or __file__).resolve()
    return origin.parent.parent / "nhsd" / "themes"


def theme_names(builtin: Path, user: Path) -> tuple[str, ...]:
    """Theme names, filename-derived (W-R2): built-ins plus any user themes, sorted, deduped.

    `theme.py::discover()` reads each file's `name` field and lets later directories win, and
    `names()` sorts the result. This mirrors the sort and the dedupe using the filename stem, and
    degrades to whatever it can read: a missing or unreadable directory contributes nothing, so the
    choice list can be empty without the wizard ever failing (the field then stays a plain entry).
    """
    found: list[str] = []
    for directory in (builtin, user):
        try:
            candidates = sorted(Path(directory).glob("*.json"))
        except OSError:  # pragma: no cover - an unreadable directory is merely empty
            continue
        for path in candidates:
            if path.stem and path.stem not in found:
                found.append(path.stem)
    return tuple(sorted(found))


# -- the collected answers and the P1 envelope (owner ruling W-R4) --------------------------

def changed_pairs(values: dict) -> list[dict]:
    """The envelope's `presets` list: only pairs whose answer differs from the schema default.

    Overrides-only, which is what `nhsd.settings.overrides_of` means for config.json: a pair nobody
    changed costs nothing to leave out, and a batch full of defaults would bury the ones that mean it.
    """
    pairs = []
    for field in offered_fields():
        value = values[field.key]
        if value != field.default:
            pairs.append({"key": field.key, "value": value})
    return pairs


def envelope(pairs: list[dict]) -> dict:
    """The P1 envelope verbatim: `{"version": 1, "presets": [{"key", "value"} ...]}`."""
    return {"version": PRESETS_VERSION, "presets": pairs}


def envelope_text(pairs: list[dict]) -> str:
    """The bytes to write: native JSON values, two-space indent, trailing newline."""
    return json.dumps(envelope(pairs), indent=2, ensure_ascii=False) + "\n"


def render(value: object) -> str:
    """A value as the wizard shows it: `on`/`off` for booleans, `""` for an empty string."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if value is None:
        return "(none)"
    if value == "":
        return '""'
    return str(value)


def review_lines(pairs: list[dict]) -> list[str]:
    """One line per chosen pair for the review page: name, new answer, schema default."""
    by_key = {f.key: f for f in offered_fields()}
    lines = []
    for pair in pairs:
        field = by_key.get(pair["key"])
        tail = f"(default {render(field.default)})" if field else "(not a schema field)"
        lines.append(f"{pair['key']} = {render(pair['value'])}  {tail}")
    return lines


def parse_value(field: Field, text: str) -> tuple[bool, object, str]:
    """Shape-only sanity on a typed answer (W-R6): int fields get ints, numbers get numbers.

    Returns `(ok, value, message)`. Nothing here asks whether a colour name resolves, whether a
    number sits inside the range the desktop clamps to, or whether a theme exists: the desktop's one
    validator owns all of that and answers at boot with the batch named.
    """
    stripped = text.strip()
    if field.kind == "int":
        try:
            return True, int(stripped), ""
        except ValueError:
            return False, None, "enter a whole number, e.g. 80"
    if field.kind == "float":
        try:
            number = float(stripped)
        except ValueError:
            return False, None, "enter a number, e.g. 1.5"
        if number != number or number in (float("inf"), float("-inf")):
            # NaN/Infinity are refused here too (P1 refuses them at parse): the envelope's JSON
            # writer would otherwise emit literals the desktop retires to presets.corrupt.json.
            return False, None, "enter a finite number"
        return True, number, ""
    return True, stripped, ""


def batch_description(path: Path) -> str:
    """How the overwrite screen names an existing batch: the path, its size, its mtime (W-R5)."""
    try:
        info = Path(path).stat()
    except OSError as error:
        return f"{path} (cannot be read: {error.strerror or error})"
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(info.st_mtime))
    return f"{path}  ·  {info.st_size} bytes  ·  modified {stamp}"


def write_action(exists: bool, confirmed: bool) -> str:
    """The overwrite decision (W-R5): `write` or `abort` — an existing file needs an explicit yes.

    Factored out of the UI so a test can prove the default is refusal: with a file present and no
    confirmation this answers `abort`, so a hand-dropped batch is never silently clobbered.
    """
    return "abort" if (exists and not confirmed) else "write"


def write_batch(path: Path, pairs: list[dict]) -> None:
    """Write the batch: state directory 0700, file 0600, one atomic `os.replace` (W-R4).

    The same discipline as the desktop's own writers (`services/config.py::save`, the presets report):
    temp file inside the target directory so the rename is atomic on one filesystem, fsync, chmod,
    replace, and never a half-written temp file left behind. An existing directory keeps the mode the
    user set — `paths.ensure_dir()`'s rule — so this creates the directory and does nothing else.
    """
    path = Path(path)
    directory = path.parent
    os.makedirs(directory, exist_ok=True, mode=MODE_PRIVATE_DIR)
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=str(directory),
        prefix=".presets-wizard-", suffix=".json", delete=False,
    )
    try:
        with handle:
            handle.write(envelope_text(pairs))
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(handle.name, MODE_PRIVATE_FILE)
        os.replace(handle.name, path)
    except BaseException:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise


def ai_warning_required(values: dict) -> bool:
    """W-R7: the arming screen is required exactly when the collected answer says AI is on."""
    return values.get(AI_ENABLED_KEY) is True


# -- the skip decision (owner ruling W-R8) ---------------------------------------------------

#: install.sh and this file make the SAME decision in the same order. `""` means "run the wizard";
#: anything else is the one plain line printed instead. install.sh owns the first two branches (its
#: flags, its source tree); the last two belong to this file, which is the only one that can ask
#: `curses`. The bash side is pinned by tests/test_installer.py, this function by test_wizard.py.
def wizard_skip(defaults_flag: bool, stdin_tty: bool, stdout_tty: bool,
                script_present: bool = True, curses_present: bool = True) -> str:
    if defaults_flag:
        return "wizard skipped (--defaults)"
    if not script_present:
        return "wizard skipped (no tools/wizard.py in the source tree)"
    if not (stdin_tty and stdout_tty):
        return "wizard skipped (non-interactive)"
    if not curses_present:
        return "wizard skipped (terminal unavailable)"
    return ""


def terminal_too_small(rows: int, cols: int) -> str:
    """The window floor (W-R2): a one-line reason, or `""` when the screen can hold the pages."""
    if rows < MIN_ROWS or cols < MIN_COLS:
        return (f"wizard skipped (terminal {cols}x{rows} is below the "
                f"{MIN_COLS}x{MIN_ROWS} floor — continuing without presets)")
    return ""


# -- the curses UI (owner hand-verifies this on a real terminal; W-R10) ---------------------

BRAND = "NHS DESKTOP  ·  pre-install configuration"
HINT = "Tab next   Shift+Tab back   Up/Down focus   Enter edit   q quit"
REVIEW_HINT = "Tab/Enter write the batch   Shift+Tab back to a section   q quit"

# Row plan inside the border: 1 blurb, 2 blank, 3.. fields, then note / spacer / hint.
FIRST_FIELD_ROW = 3


@dataclass
class Session:
    """The wizard's mutable state: the answers, the focus, and the one-shot AI-warning flag."""

    values: dict
    themes: tuple
    target: Path
    page: int = 0
    cursor: int = 0
    review_scroll: int = 0
    ai_warned: bool = False
    pairs: list = dc_field(default_factory=list)
    error: str = ""

    @property
    def page_count(self) -> int:
        return len(SCHEMA) + 1  # the sections, then the review page

    @property
    def on_review(self) -> bool:
        return self.page >= len(SCHEMA)

    def fields(self) -> tuple:
        return () if self.on_review else SCHEMA[self.page].fields

    def clamp(self) -> None:
        count = len(self.fields())
        self.cursor = max(0, min(self.cursor, count - 1)) if count else 0


def _safe_curs_set(value: int) -> None:
    try:
        curses.curs_set(value)
    except Exception:  # curses.error, or a terminal with no cursor to hide
        pass


def _init_colours() -> dict:
    """Colour is decoration only: every page reads correctly when `has_colors()` is false."""
    if curses is None or not curses.has_colors():
        return {}
    try:
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_CYAN, -1)
        curses.init_pair(2, curses.COLOR_YELLOW, -1)
        return {"title": curses.color_pair(1), "hint": curses.color_pair(2)}
    except Exception:
        return {}


def _bold(mask: int) -> int:
    return mask | (curses.A_BOLD if curses else 0)


def _reverse(mask: int) -> int:
    return mask | (curses.A_REVERSE if curses else 0)


def _dim(mask: int) -> int:
    return mask | (curses.A_DIM if curses else 0)


def _text(win, row: int, col: int, text: str, mask: int = 0) -> None:
    """`addnstr` that cannot brick the screen: clip to the window, never write the corner cell.

    curses raises when a write touches the bottom-right cell (it would force a scroll), and this is a
    program that must not die partway through painting a page.
    """
    try:
        height, width = win.getmaxyx()
    except Exception:  # pragma: no cover - a window that cannot size itself is already gone
        return
    if row < 0 or row >= height or col >= width - 1:
        return
    if col < 0:
        text = text[-col:] if -col < len(text) else ""
        col = 0
    limit = (width - 1 - col) if row == height - 1 else (width - col)
    if limit > 0 and text:
        win.addnstr(row, col, text, limit, mask)


def _frame(stdscr, colours: dict, subtitle: str) -> None:
    """Erase, border, brand line, page counter, bottom hint. Content rows start at 1."""
    height, width = stdscr.getmaxyx()
    stdscr.erase()
    try:
        stdscr.box()
    except Exception:  # pragma: no cover - a border-less terminal still gets its text
        pass
    _text(stdscr, 0, 2, BRAND, _bold(colours.get("title", 0)))
    if subtitle:
        _text(stdscr, 0, max(2, width - len(subtitle) - 3), subtitle)
    _text(stdscr, height - 2, 2, "", colours.get("hint", 0))
    _text(stdscr, height - 3, 2, HINT, colours.get("hint", 0))


def _page_section(stdscr, colours: dict, session: Session) -> None:
    section = SCHEMA[session.page]
    _frame(stdscr, colours, f"{section.name}  {session.page + 1}/{len(SCHEMA)}")
    _text(stdscr, 1, 2, section.blurb, _dim(colours.get("title", 0)))
    fields = section.fields
    room = max(1, stdscr.getmaxyx()[0] - FIRST_FIELD_ROW - 3)
    start = max(0, min(session.cursor - room + 1, max(0, len(fields) - room)))
    for offset, index in enumerate(range(start, min(len(fields), start + room))):
        field = fields[index]
        focused = index == session.cursor
        box = f"[{'x' if session.values[field.key] else ' '}]" if field.kind == BOOL else ""
        value = box or render(session.values[field.key])
        room_value = max(8, stdscr.getmaxyx()[1] - 34)
        if len(value) > room_value:
            value = value[: max(0, room_value - 3)] + "..."
        label = field.label if len(field.label) <= 28 else field.label[:27] + "…"
        line = f"{'> ' if focused else '  '}{label:<28} {value}"
        _text(stdscr, FIRST_FIELD_ROW + offset, 2, line, _reverse(0) if focused else 0)
    note = fields[session.cursor].note if fields else ""
    if note:
        _text(stdscr, stdscr.getmaxyx()[0] - 4, 2, f"note: {note}", colours.get("hint", 0))


def _page_review(stdscr, colours: dict, session: Session) -> None:
    session.pairs = changed_pairs(session.values)
    lines = review_lines(session.pairs)
    _frame(stdscr, colours, f"review {session.page_count}/{session.page_count}")
    _text(stdscr, 1, 2, f"{len(lines)} pair(s) differ from the defaults — nothing is written yet",
          _bold(0))
    _text(stdscr, 2, 2, f"target: {session.target}")
    room = max(1, stdscr.getmaxyx()[0] - FIRST_FIELD_ROW - 3)
    if not lines:
        _text(stdscr, FIRST_FIELD_ROW, 2, "Nothing to write: your desktop keeps its shipped defaults.")
    else:
        session.review_scroll = max(0, min(session.review_scroll, max(0, len(lines) - room)))
        for offset, line in enumerate(lines[session.review_scroll:session.review_scroll + room]):
            _text(stdscr, FIRST_FIELD_ROW + offset, 2, line)
        if len(lines) > room:
            _text(stdscr, stdscr.getmaxyx()[0] - 4, 2,
                  f"rows {session.review_scroll + 1}-"
                  f"{min(len(lines), session.review_scroll + room)} of {len(lines)} "
                  "(PageUp/PageDown scroll)", colours.get("hint", 0))
    height, width = stdscr.getmaxyx()
    _text(stdscr, height - 3, 2, REVIEW_HINT[: max(0, width - 4)], colours.get("hint", 0))


def _title_box(stdscr, colours: dict, title: str, lines: list, footer: str) -> None:
    """A dedicated screen (warnings, confirms): the same branded frame, title, body, footer."""
    height, width = stdscr.getmaxyx()
    stdscr.erase()
    try:
        stdscr.box()
    except Exception:  # pragma: no cover - border is decoration
        pass
    _text(stdscr, 0, 2, BRAND, _bold(colours.get("title", 0)))
    _text(stdscr, 1, 2, title, _bold(colours.get("title", 0)))
    for offset, line in enumerate(lines):
        if 3 + offset >= height - 3:
            break
        _text(stdscr, 3 + offset, 2, line[: max(4, width - 4)])
    _text(stdscr, height - 3, 2, footer[: max(0, width - 4)], colours.get("hint", 0))


def _confirm(stdscr, colours: dict, title: str, lines: list, yes: str, no: str,
             default_yes: bool = False) -> bool:
    """A yes/no screen. Enter takes the named default; only an explicit answer overrides it.

    `q` means the negative answer here (not a second abort path): on the write screens it lands on
    "quit without writing", which is what W-R5/W-R8 both want from it.
    """
    footer = f"y = {yes}     n or Esc = {no}     Enter = default ({'yes' if default_yes else 'no'})"
    while True:
        _title_box(stdscr, colours, title, lines + ["", "Confirm:"], footer)
        stdscr.refresh()
        key = stdscr.getch()
        if key in (ord("y"), ord("Y")):
            return True
        if key in (ord("n"), ord("N"), ord("q"), ord("Q"), 27):
            return False
        if key in (10, 13, curses.KEY_ENTER if curses else 10):
            return default_yes


def _close_edit(result: tuple) -> tuple:
    """Leave the editor with the terminal as the page loop expects it (noecho, cursor hidden)."""
    curses.noecho()
    _safe_curs_set(0)
    return result


def _edit_text(stdscr, colours: dict, field: Field, current: object) -> tuple:
    """The single-line editor: prefill, left/right, insert, backspace, Delete, Home, End.

    Enter commits after shape-only sanity (W-R6 — a number field refuses letters, says so in one
    line, and keeps the cursor where it was so the answer is fixable). Esc abandons the edit. Both
    exits restore echo/cursor, because the page loop paints with `noecho` and a hidden cursor.
    """
    buffer = list(str(current if current is not None else ""))
    caret = len(buffer)
    message = ""
    # Type-to-replace: the shipped value is prefilled so Enter alone keeps it, but the first key the
    # user types replaces it — prefill-and-append is how a "80100" gets written by accident. Any
    # cursor or backspace key cancels the replacement, so editing an existing answer stays possible,
    # and the old value stays on screen (`was:`) so a replace is never invisible.
    replace = True
    curses.echo()
    _safe_curs_set(1)
    while True:
        height, width = stdscr.getmaxyx()
        stdscr.erase()
        try:
            stdscr.box()
        except Exception:  # pragma: no cover - decoration
            pass
        _text(stdscr, 0, 2, f"EDIT  {field.key}", _bold(colours.get("title", 0)))
        _text(stdscr, 2, 2, field.label)
        if field.note:
            _text(stdscr, 3, 2, f"hint: {field.note}", colours.get("hint", 0))
        row = 5
        _text(stdscr, row + 1, 2, "Enter = keep     Esc = cancel     typing replaces the value")
        _text(stdscr, row + 2, 2, f"was: {render(current)}"[: max(4, width - 4)],
              _dim(colours.get("title", 0)))
        if message:
            _text(stdscr, row + 3, 2, f"not accepted: {message}", _bold(0))
        room = max(1, width - 7)
        window = max(0, caret - room + 1)
        _text(stdscr, row, 2, "> " + "".join(buffer[window:window + room]))
        try:
            stdscr.move(row, min(width - 1, 4 + (caret - window)))
        except Exception:  # pragma: no cover - a terminal without cursor addressing
            pass
        stdscr.refresh()
        key = stdscr.getch()
        if key in (10, 13, curses.KEY_ENTER):
            ok, value, why = parse_value(field, "".join(buffer))
            if ok:
                return _close_edit((True, value))
            message = why
        elif key == 27:
            return _close_edit((False, current))
        elif key in (curses.KEY_BACKSPACE if curses else 127, 127, 8):
            replace = False
            if caret:
                caret -= 1
                del buffer[caret]
            message = ""
        elif curses and key == curses.KEY_DC:
            replace = False
            if caret < len(buffer):
                del buffer[caret]
            message = ""
        elif curses and key == curses.KEY_LEFT:
            replace = False
            caret = max(0, caret - 1)
        elif curses and key == curses.KEY_RIGHT:
            replace = False
            caret = min(len(buffer), caret + 1)
        elif curses and key == curses.KEY_HOME:
            replace = False
            caret = 0
        elif curses and key == curses.KEY_END:
            replace = False
            caret = len(buffer)
        elif 32 <= key < 127:
            if replace:
                buffer, caret, replace = [chr(key)], 1, False
            else:
                buffer.insert(caret, chr(key))
                caret += 1
            message = ""


def _choose(stdscr, colours: dict, title: str, options: tuple, current: str) -> tuple:
    """The choice-list overlay (W-R2, for `theme.name`): arrows move, Enter picks, Esc cancels."""
    if not options:
        return False, current
    index = options.index(current) if current in options else 0
    while True:
        height, width = stdscr.getmaxyx()
        stdscr.erase()
        try:
            stdscr.box()
        except Exception:  # pragma: no cover - decoration
            pass
        _text(stdscr, 0, 2, title, _bold(colours.get("title", 0)))
        _text(stdscr, 2, 2, "Up/Down choose     Enter pick     Esc cancel")
        room = max(1, height - 6)
        start = max(0, min(index - room + 1, max(0, len(options) - room)))
        for offset, name in enumerate(options[start:start + room]):
            focused = (start + offset) == index
            marker = ">" if focused else " "
            _text(stdscr, 3 + offset, 3, f"{marker} {name}"[: width - 4],
                  _reverse(0) if focused else 0)
        if len(options) > room:
            _text(stdscr, height - 3, 2, f"  {index + 1} of {len(options)}",
                  colours.get("hint", 0))
        stdscr.refresh()
        key = stdscr.getch()
        if key in (10, 13, curses.KEY_ENTER if curses else 10):
            return True, options[index]
        if key in (27,):
            return False, current
        if key in (curses.KEY_UP if curses else 0, ord("k")):
            index = max(0, index - 1)
        elif key in (curses.KEY_DOWN if curses else 0, ord("j")):
            index = min(len(options) - 1, index + 1)


def _toggle_or_edit(stdscr, colours: dict, session: Session) -> None:
    """Enter on a focused control: flip a checkbox, open the editor, or open the theme list."""
    field = session.fields()[session.cursor]
    if field.kind == BOOL:
        session.values[field.key] = not bool(session.values[field.key])
        return
    if field.key == THEME_NAME_KEY:
        if not session.themes:
            # No theme files could be read at all: fall back to a plain entry rather than an
            # empty list. Whatever is typed still has to survive the desktop's T1 membership door,
            # which skips the check when its own discovery comes back empty.
            ok, value = _edit_text(stdscr, colours, field, session.values[field.key])
        else:
            ok, value = _choose(stdscr, colours,
                                "THEME  (built-in files, plus your themes directory)",
                                session.themes, str(session.values[field.key]))
        if ok:
            session.values[field.key] = value
        return
    ok, value = _edit_text(stdscr, colours, field, session.values[field.key])
    if ok:
        session.values[field.key] = value


def _ai_screen(stdscr, colours: dict, session: Session) -> None:
    """W-R7: the arming screen, base_url shown, the owner's phrase verbatim, decline keeps it off."""
    keep = _confirm(
        stdscr, colours,
        "AI WOULD BE ENABLED",
        ["You switched on the AI endpoint setting.",
         "",
         f"   ai.base_url = {render(session.values.get('ai.base_url'))}",
         "",
         "The desktop will open a network door to that address when it starts.",
         "This wizard sends nothing — but from your first boot onward, every request",
         "the editor's AI doors make will go there. " + AI_WARNING_PHRASE + "."],
        yes="keep AI enabled", no="leave AI off", default_yes=False,
    )
    if not keep:
        session.values[AI_ENABLED_KEY] = False
    session.ai_warned = True


def _advance(stdscr, colours: dict, session: Session) -> str:
    """Tab / forward: leave this section, arming the AI gate first if it is owed (W-R7)."""
    if session.page == len(SCHEMA) - 1:
        if ai_warning_required(session.values) and not session.ai_warned:
            _ai_screen(stdscr, colours, session)
    session.page = min(session.page + 1, len(SCHEMA))  # the last page is the review
    session.cursor = 0
    session.review_scroll = 0
    return STAY


def _retreat(session: Session) -> None:
    """Shift+Tab: the previous section (classic-wire-safe; W-R2 forbids ctrl/shift+Enter)."""
    if session.page:
        session.page -= 1
        session.cursor = 0


def _finish(stdscr, colours: dict, session: Session) -> str:
    """The review page's write act: the overwrite gate (W-R5), the atomic write, the note."""
    session.pairs = changed_pairs(session.values)
    if not session.pairs:
        _confirm(stdscr, colours, "NOTHING TO WRITE",
                 ["No pair differs from the schema default, so no batch is written.",
                  "Your desktop will start with its shipped defaults.",
                  "",
                  "Enter goes back to the sections; q quits the wizard."],
                 yes="back to the sections", no="quit the wizard", default_yes=True)
        session.page = 0
        session.cursor = 0
        return STAY
    exists = session.target.exists()
    if exists:
        allowed = _confirm(
            stdscr, colours,
            "A PRESET BATCH IS ALREADY THERE",
            ["This file already exists:",
             "",
             f"   {batch_description(session.target)}",
             "",
             f"Writing now REPLACES it with the {len(session.pairs)} pair(s) you just chose.",
             "If you dropped that file in by hand, quit and keep it."],
            yes="replace it and write", no="quit without writing", default_yes=False,
        )
        if write_action(True, allowed) != "write":
            return ABORT
    else:
        allowed = _confirm(
            stdscr, colours,
            "WRITE THE BATCH",
            [f"{len(session.pairs)} pair(s) go to:",
             "",
             f"   {session.target}",
             "",
             "The desktop applies them once at next boot and reports what it accepted.",
             "This wizard never writes config.json."],
            yes="write it", no="quit without writing", default_yes=True,
        )
        if not allowed:
            return ABORT
    try:
        write_batch(session.target, session.pairs)
    except OSError as error:
        session.error = f"{session.target}: {error.strerror or error}"
        return FAILED
    _confirm(stdscr, colours, "BATCH WRITTEN",
             [f"{len(session.pairs)} pair(s) → {session.target}",
              "",
              "Start nhsd: the desktop applies the batch once, at boot, through its own",
              "validator, and writes presets-report.json beside it."],
             yes="finish", no="finish", default_yes=True)
    return WRITTEN


def _abandon(stdscr, colours: dict, session: Session) -> bool:
    """Esc/q = abort with confirm (W-R2): confirming writes nothing, declining keeps editing."""
    return _confirm(stdscr, colours, "QUIT THE WIZARD?",
                    ["Nothing has been written.",
                     "Quitting now leaves your desktop on its shipped defaults — and the",
                     "install continues either way: this wizard is optional by design."],
                    yes="quit without writing", no="keep editing", default_yes=False)


def _ui(stdscr, session: Session) -> str:
    """The page loop. Returns WRITTEN / ABORT / FAILED / `skip:<line>`; it never raises out."""
    curses.noecho()
    curses.cbreak()
    curses.nonl()
    stdscr.keypad(True)
    _safe_curs_set(0)
    colours = _init_colours()
    while True:
        height, width = stdscr.getmaxyx()
        reason = terminal_too_small(height, width)
        if reason:
            return "skip:" + reason
        session.clamp()
        if session.on_review:
            _page_review(stdscr, colours, session)
        else:
            _page_section(stdscr, colours, session)
        stdscr.refresh()
        key = stdscr.getch()
        if key == curses.KEY_RESIZE:
            continue
        if key in (ord("q"), ord("Q"), 27):
            if _abandon(stdscr, colours, session):
                return ABORT
        elif key == curses.KEY_BTAB:              # Shift+Tab, the classic-wire-safe back step
            _retreat(session)
        elif key == 9:                            # Tab is HT (9); curses has no KEY_TAB constant
            if session.on_review:
                outcome = _finish(stdscr, colours, session)
                if outcome is not STAY:
                    return outcome
            else:
                _advance(stdscr, colours, session)
        elif key in (10, 13, curses.KEY_ENTER):
            if session.on_review:
                outcome = _finish(stdscr, colours, session)
                if outcome is not STAY:
                    return outcome
            else:
                _toggle_or_edit(stdscr, colours, session)
        elif key == curses.KEY_UP:
            session.cursor = max(0, session.cursor - 1)
        elif key == curses.KEY_DOWN:
            session.cursor = min(max(0, len(session.fields()) - 1), session.cursor + 1)
        elif session.on_review and key in (curses.KEY_NPAGE, curses.KEY_PPAGE):
            step = 8 if key == curses.KEY_NPAGE else -8
            session.review_scroll = max(0, session.review_scroll + step)


def _session_body(stdscr, session: Session) -> str:
    try:
        return _ui(stdscr, session)
    except KeyboardInterrupt:
        return ABORT  # Ctrl+C is an abort, not a crash: nothing was written, the install proceeds


def _parse_args(argv: list) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="wizard.py",
        description="Pre-install configuration wizard for NHS Desktop (nhsd). Writes only the "
        "pending preset batch in nhsd's state directory; never writes config.json.",
    )
    parser.add_argument("--themes-dir", default="",
                        help="built-in theme files (default: nhsd/themes beside this checkout)")
    parser.add_argument("--print-path", action="store_true",
                        help="print the batch path this wizard would write, and exit")
    return parser.parse_args(argv)


def main(argv: list | None = None) -> int:
    """Entry point. Every handled outcome is one plain line and exit 0 (W-R8): never a failed install."""
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))
    if args.print_path:  # the cheap door tests and the report line use; writes nothing
        print(presets_path())
        return 0
    session = Session(
        values=default_values(),
        themes=theme_names(builtin_themes_dir(args.themes_dir), user_themes_dir()),
        target=presets_path(),
    )
    reason = wizard_skip(False, sys.stdin.isatty(), sys.stdout.isatty(), True,
                         curses_present=curses is not None)
    if reason:
        print(reason)
        return 0
    try:
        outcome = curses.wrapper(_session_body, session)
    except Exception as error:  # a lost terminal, a broken terminfo, anything: never fatal (W-R8)
        print(f"wizard skipped (terminal unavailable: {type(error).__name__}: {error})")
        return 0
    if outcome == WRITTEN:
        print(f"presets written: {session.target} ({len(session.pairs)} pair(s)) — "
              "nhsd applies them once at next boot")
        return 0
    if outcome == FAILED:
        print(f"wizard wrote nothing ({session.error}) — continuing without presets")
        return 0
    if isinstance(outcome, str) and outcome.startswith("skip:"):
        print(outcome[5:])
        return 0
    print("wizard quit — no presets were written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
