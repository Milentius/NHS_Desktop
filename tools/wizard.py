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
`SCHEMA` transcribes `nhsd/settings.py`'s `Config` (15 sections / 67 fields; W-R9's original
transcription was 13/60 at HEAD `eaa9600` on 2026-12-10, W1's `window` section grew it to 14/61,
BM3's `bashrc` section to 15/62, AI-1's `ai.protocol` field to 15/63, IDE-AI-1's two IDE-panel
prompt fields to 15/65 and FILEBAR-1's `files.tree_width` + `ide.tree_width` to 15/67) as of the
current tree, in
schema order, minus five named fields
(`EXCLUDED`) → 62 offered knobs. The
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
  (W-R8 — degrade, never brick; the wizard can never be the reason an install fails). W2/R2 changed
  this for the *interactive* run: below the floor, or on a `TERM` curses cannot drive, the wizard
  says so in plain text and asks — install anyway (the same one line) or cancel (exit 10, the install
  aborts). The non-interactive and `--defaults` lines are unchanged, byte for byte.

What chunk W2 changed (owner rulings R1–R5, 2026-12-27)
------------------------------------------------------
* **R1 — cancel means cancel.** Quitting an interactive run (Esc/`q`/the Cancel button, or Ctrl+C)
  exits **10**, and `install.sh` turns that into an aborted install: nothing installed, exit 0.
  Every other outcome still exits 0 (`EXIT_PROCEED`): written, nothing-to-write, a write that raised,
  a skipped run. Any other nonzero is a crash, which `install.sh` still contains (W-R8).
* **R2 — a too-small terminal is asked, not assumed.** Below the floor the wizard states the problem
  in plain text and offers `install anyway` / `cancel` on stdin BEFORE any curses call. Install-anyway
  is P2's exact skip-and-continue line; cancel exits 10. Non-interactive runs and `--defaults` keep
  P2's one-line skip byte-for-byte — a scripted install must never start answering prompts.
* **R3 — the look.** A centred ~76-column dialog on a background-filled screen, a coloured title bar,
  ACS box borders with an ASCII fallback, and a bottom row `[ < Back ] [ Next > ] [ Cancel ]`. Left/Right
  and Tab/Shift+Tab move focus across controls *and* buttons; Up/Down stay inside the fields; Enter
  activates. The editor overlay keeps P2's keys untouched (the "80100" lesson).
* **R4 — two tiers.** Welcome → essentials (theme, terminal, AI) → an advanced-settings door (default:
  skip) → the remaining sections in schema order → review → "Ready to install", whose `[ Install ]`
  `[ Cancel ]` decide the install outcome. The batch is still written at P2's point (the review/write
  act, overwrite gate and AI arming screen unchanged). All 62 knobs stay reachable; `SCHEMA`,
  `EXCLUDED` and the drift test did not move.
* **R5 — live theme preview.** The selected theme's JSON is read with stdlib `json` (never `nhsd`) and
  mapped to colour pairs: nearest-of-256-cube on a 256-colour terminal, the theme's own `ansi` map on
  an 8-colour one, plain when neither applies. Changing `theme.name` repaints immediately; a malformed
  or missing file degrades to the plain look instead of raising.

What W2-FIX added (owner ruling 2026-12-27: "cancel removes only what this session wrote")
------------------------------------------------------------------------------------------
A cancelled run leaves the state root as it was before the wizard started. `cancel_cleanup()` — called
from ONE place, `main()`'s cancel path before it prints, so every ABORT route and both Ctrl+C routes
are covered — removes a batch this run wrote, and restores the original bytes and mode of a batch this
run replaced (the original is read into memory before the replace, and the backup is dropped when the
user chooses Install). A batch that was already there and was never replaced is untouched. A write that
raised `OSError` (`FAILED`) still proceeds as before, with no cleanup. Cleanup failure never raises: it
costs one honest line naming what could not be removed or restored, and the exit code is still 10.
`cancel_notice()` now states which of those cases the user is looking at.

What W2-FIX5/FIX6 added (owner rulings of 2026-12-27)
-----------------------------------------------------
**FIX5 — owner ruling A, on Tab/Shift+Tab.** Tab jumps the focus DIRECTLY to the page's advancing
button (`NEXT`, or `INSTALL` on the ready screen) and Shift+Tab DIRECTLY to its `< Back`; a page with no
Back button makes Shift+Tab a no-op — nothing moves, no fallback to the previous control. The target is
found by ACTION (`FORWARD_ACTIONS`/`BACKWARD_ACTIONS` looked up over `page.buttons`), never by index
arithmetic, and the on-screen key hint is derived from the same lookup, so each page states what its own
two keys do. Arrows keep R3's behaviour exactly: Left/Right walk the controls and clamp, Up/Down stay
inside the fields, Enter activates. The consequence the owner accepted with the ruling: Tab+Enter on the
ready screen installs.
**FIX6 — a dead terminal ends the run instead of spinning.** `getch()` on a terminal whose master has
gone answers `curses.ERR` (-1) IMMEDIATELY, and the four input loops used to treat an unknown key as
"paint again", so a wizard whose SSH tab was closed repainted at 100% CPU for 7.5 hours. Now `-1` means
the terminal is gone and every loop leaves at once: the page loop returns `ABORT` (so the cancel ledger
runs, exactly as a user cancel), the editor and the chooser return their cancel result, and the confirm
returns the negative — a dead terminal must never confirm a write. Two more dead-terminal paths in the
same exit path are contained with it: `curses.wrapper`'s teardown raises on a lost terminal (so the
loop's answer is recorded on the session, and `main()` honours it), and `print()` raises `OSError` on a
dead stdout (so the report cannot turn the run into a traceback). No traceback, one honest exit.
"""

from __future__ import annotations

import argparse
import json
import os
import pwd
import shutil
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
ABORT = "abort"      # the user cancelled — the only outcome that is not `EXIT_PROCEED` (W2/R1)
WRITTEN = "written"  # the batch landed and the user chose Install
DONE = "done"        # nothing to write and the user chose Install
FAILED = "failed"    # the write raised OSError (reported as one line, exit 0)

#: The seam contract with `install.sh` (owner ruling W2/R1, 2026-12-27). 0 means "proceed with the
#: install": written, skipped, install-anyway, and every wizard-internal non-fatal outcome — exactly
#: the cases P2 exited 0 for. 10 means "the user cancelled; abort the install". Anything else is a
#: crash, and `install.sh`'s existing containment still continues the install unchanged.
EXIT_PROCEED = 0
EXIT_CANCELLED = 10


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


#: Transcribed from nhsd/settings.py: 15 sections / 67 fields, five fields excluded by `EXCLUDED`
#: → 62 offered knobs. tests/test_wizard.py pins this table against the live schema, so a schema
#: change fails a test instead of quietly hiding a knob.
#: The three path knobs (`files.root`, `files.trash_dir`, `search.roots`) say in their note that ~ is
#: not expanded (owner ruling W2-FIX, 2026-12-27). That is NOTE TEXT ONLY: the wizard still validates
#: shape and nothing else (W-R6), it expands nothing, and the defaults stay the empty strings they were.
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
        _f("files.root", "Allowed root", "str", "",
           "empty means your home directory; ~ is not expanded"),
        _f("files.trash_dir", "Trash directory", "str", "",
           "empty means ~/.local/share/nhsd/trash; ~ is not expanded"),
        _f("files.watch_seconds", "Watch interval (s)", "float", 1.5),
        # FILEBAR-1: the sidebar tree's ceiling, a plain int knob (clamped 14..64).
        _f("files.tree_width", "Tree width", "int", 48, "14..64; the widest the tree may become"),
    )),
    Section("search", "Search index", "What the path index walks, how deep, how much it keeps.", (
        _f("search.roots", "Index roots", "str", "",
           "absolute dirs, colon-separated; empty = home; ~ is not expanded"),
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
        # FILEBAR-1: the IDE tree's ceiling, a plain int knob (clamped 18..64).
        _f("ide.tree_width", "Tree width", "int", 36, "18..64; the widest the tree may become"),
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


def restore_batch(path: Path, data: bytes, mode: int) -> None:
    """Put a backed-up batch back (owner ruling W2-FIX), with `write_batch`'s atomic discipline.

    The bytes being put back are the USER's file, so this is a temp write in the same directory and one
    `os.replace`: a run that dies halfway leaves the batch that was there, never a truncated one. The
    mode is the one the original had — 0600 for every batch nhsd or this wizard wrote — not the mode
    the temp file came with.
    """
    path = Path(path)
    handle = tempfile.NamedTemporaryFile(
        mode="wb", dir=str(path.parent),
        prefix=".presets-restore-", suffix=".json", delete=False,
    )
    try:
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(handle.name, mode)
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
    """The window floor (W-R2): a one-line reason, or `""` when the screen can hold the pages.

    Kept byte-for-byte from P2 for the case it was written for: the terminal SHRINKS below the floor
    while a curses run is already painting. Owner ruling W2/R2 adds the case that comes first — the
    terminal is already too small before curses is ever asked — and that is the plain-text prompt
    built by `floor_lines` below.
    """
    if rows < MIN_ROWS or cols < MIN_COLS:
        return (f"wizard skipped (terminal {cols}x{rows} is below the "
                f"{MIN_COLS}x{MIN_ROWS} floor — continuing without presets)")
    return ""


# -- the terminal floor, asked before curses (owner ruling W2/R2) ----------------------------

#: The prompt's last line, printed without a newline, so the answer lands on the same row.
FLOOR_PROMPT = "Your choice [1]: "

#: How many unparsable answers are tolerated before the prompt takes its default (never a hang).
FLOOR_RETRIES = 5

#: Every spelling of the two answers R2 names. Anything else re-prompts; blank is the default.
FLOOR_ANSWERS = {
    "": "install", "1": "install", "i": "install", "y": "install", "yes": "install",
    "install": "install", "anyway": "install",
    "2": "cancel", "c": "cancel", "n": "cancel", "no": "cancel", "q": "cancel",
    "quit": "cancel", "cancel": "cancel",
}

#: The wizard's own line for a cancelled run; `install.sh` logs the same words before it exits 0.
CANCEL_LINE = "installation cancelled — nothing was installed"


def below_floor(rows: int, cols: int) -> bool:
    """The same floor as a yes/no, for the pre-curses branch (W2/R2)."""
    return rows < MIN_ROWS or cols < MIN_COLS


#: `TERM` values where curses cannot address a cursor: it either refuses to start (unset) or paints
#: a screenful of spaces (dumb). Both are R2's "unusable curses", so both get the plain prompt.
UNUSABLE_TERMS = ("", "dumb", "unknown", "none")


def unusable_terminal(term: object) -> bool:
    """Is this `TERM` one the dialog cannot be drawn on at all?"""
    return str(term or "").strip().lower() in UNUSABLE_TERMS


def unusable_problem(term: object) -> str:
    """The plain words for an unusable `TERM` (W2/R2)."""
    name = str(term or "").strip() or "(unset)"
    return (f"TERM={name} cannot show a screenful of text, so the wizard cannot draw "
            "its dialog here.")


def floor_problem(rows: int, cols: int) -> str:
    """The plain words for a window below the floor (W2/R2)."""
    return f"Your terminal is {cols}x{rows}; the wizard needs at least {MIN_COLS}x{MIN_ROWS}."


def terminal_size() -> tuple:
    """`(rows, cols)` as the terminal itself says — asked WITHOUT curses, so R2's prompt can come
    first and still work on a box where `curses.wrapper` would die.

    `os.get_terminal_size` is stdlib and needs no terminal initialisation. stdin is tried before
    stdout (the answer is read from stdin), then `shutil` (which honours `$LINES`/`$COLUMNS`), and
    failing both the floor itself: a size this function cannot learn must not decline a run that
    would have worked.
    """
    for stream in (sys.stdin, sys.stdout):
        try:
            size = os.get_terminal_size(stream.fileno())
        except (OSError, ValueError, AttributeError):
            continue
        if size.columns > 0 and size.lines > 0:
            return int(size.lines), int(size.columns)
    try:
        width, height = shutil.get_terminal_size(fallback=(MIN_COLS, MIN_ROWS))
    except OSError:  # pragma: no cover - no terminal and no environment at all
        return MIN_ROWS, MIN_COLS
    return int(height or MIN_ROWS), int(width or MIN_COLS)


def prompt_lines(problem: str) -> list:
    """The plain-text statement R2 asks for: what is wrong, in words, and what is offered.

    Deliberately free of the wizard's brand text: a test pins that a run which never painted a
    screen also never painted a title bar.
    """
    return [
        "",
        "The configuration wizard cannot run in this terminal.",
        f"   {problem}",
        "   Nothing has been written, and the wizard has not started.",
        "",
        "   [1] Install anyway — continue the install without presets (the default)",
        "   [2] Cancel — abort the installation; nothing is installed",
        "",
    ]


def floor_lines(rows: int, cols: int) -> list:
    """The too-small window, in words (the common case of `prompt_lines`)."""
    return prompt_lines(floor_problem(rows, cols))


def parse_floor_answer(text: object) -> str:
    """`"install"` / `"cancel"` / `""` (not one of those). Blank takes the default, `install`."""
    return FLOOR_ANSWERS.get(str(text).strip().lower(), "")


def ask_floor_choice(readline, attempts: int = FLOOR_RETRIES) -> str:
    """Reads the R2 answer from a caller-supplied stream — no curses, no TTY assumptions.

    EOF, an unreadable stream, or `attempts` unparsable answers all answer `install`: the wizard must
    never be the reason an install stops, and a terminal that cannot answer has not chosen to cancel.
    Only an explicit answer cancels.
    """
    for _ in range(max(1, int(attempts))):
        try:
            line = readline()
        except (EOFError, OSError):
            return "install"
        if not line:
            return "install"
        answer = parse_floor_answer(line)
        if answer:
            return answer
        print("   That is not 1 or 2. Press Enter for the default (install anyway).")
    return "install"


# -- the page flow (owner ruling W2/R4) -------------------------------------------------------

#: Page kinds. `door` is the advanced-settings gate, and the only page with a toggle.
WELCOME = "welcome"
SECTION = "section"
DOOR = "door"
REVIEW = "review"
READY = "ready"

#: Button actions — a button is a label plus what Enter on it does.
BACK = "back"
NEXT = "next"
CANCEL = "cancel"
INSTALL = "install"

#: `_write_act`'s fourth answer: the ready screen may open.
ADVANCE = "advance"

#: The sections the first tier asks, in the order the owner named them (W2/R4). Every other section
#: is advanced, in schema order — so a schema that grows lands in tier two by itself.
ESSENTIAL_SECTIONS = ("theme", "terminal", "ai")


@dataclass(frozen=True)
class Button:
    """One button in the bottom row (W2/R3): the label, painted as `[ label ]`, and its action."""

    label: str
    action: str

    def word(self) -> str:
        """The label without its arrow decoration — the word the key hint prints (ruling A).

        Derived from the same constant the button row is painted from, so the hint line cannot promise
        a button the page does not have: `"Next >"` -> `Next`, `"< Back"` -> `Back`, and a plain label
        like `Install` is already the word.
        """
        return self.label.strip("<> ")


#: R3's button row, plus the two pages that deviate for a stated reason: the welcome screen has no
#: `< Back` (nothing precedes it) and the last screen acts instead of advancing (R4).
NAV_BUTTONS = (Button("< Back", BACK), Button("Next >", NEXT), Button("Cancel", CANCEL))
START_BUTTONS = (Button("Next >", NEXT), Button("Cancel", CANCEL))
FINAL_BUTTONS = (Button("Install", INSTALL), Button("Cancel", CANCEL))

#: Owner ruling A (2026-12-27): **Tab** jumps the focus DIRECTLY to the page's advancing button and
#: **Shift+Tab** DIRECTLY to its Back button. The two tuples below are the whole lookup — a button is
#: a target because of the ACTION it carries, never because of the index it happens to sit at, so a
#: page that reorders or grows its button row cannot send Tab somewhere else. `INSTALL` is in the
#: forward set because the ready screen acts instead of advancing (R4); a page with no advancing button
#: (none today) and a page with no Back button (welcome, ready) are no-ops, per the owner's
#: clarification — nothing moves, no fallback to the previous control.
FORWARD_ACTIONS = (NEXT, INSTALL)
BACKWARD_ACTIONS = (BACK,)

WELCOME_LINES = (
    "This wizard asks a few questions before NHS Desktop is installed, and",
    "leaves one file — a pending preset batch in nhsd's own state directory.",
    "The desktop applies it once, at next boot, through its own validator.",
    "",
    "Nothing is written to config.json. Nothing is installed or changed by",
    "answering; the batch lands only when you say so on the review screen.",
    "",
    "First the essentials — theme, terminal, and the AI endpoint. Then a door",
    "to the remaining settings, if you want to see them.",
)

DOOR_LINES = (
    "The essentials are set. The sections behind this door cover the shell,",
    "the workspaces, the apps, the editor, the IDE, the sampling intervals.",
    "",
    "Leaving this off finishes here: your desktop keeps its shipped defaults",
    "for all of it. Turning it on walks every one, in the schema's own order.",
)

REVIEW_LINES = (
    "Every pair that differs from the shipped default, and the one file that",
    "will hold it. Next writes the batch; Back goes and changes an answer.",
)

READY_LINES = (
    "The installer continues from here. Install lets the install run; Cancel",
    "aborts it and installs nothing.",
)


def essential_sections() -> tuple:
    """The tier-one sections, in the order the owner named (W2/R4)."""
    return tuple(section for name in ESSENTIAL_SECTIONS
                 for section in SCHEMA if section.name == name)


def advanced_sections() -> tuple:
    """Everything else, in schema order — a schema that grows joins this tier automatically."""
    return tuple(section for section in SCHEMA if section.name not in ESSENTIAL_SECTIONS)


@dataclass(frozen=True)
class Page:
    """One screen of the flow: what it is, what it says, what it asks, what its buttons do."""

    kind: str
    heading: str
    lines: tuple = ()
    section: Section | None = None
    buttons: tuple = NAV_BUTTONS

    def fields(self) -> tuple:
        return () if self.section is None else self.section.fields

    def head_count(self) -> int:
        """How many controls sit above the buttons: a section's fields, or the door's toggle."""
        if self.kind == SECTION:
            return len(self.fields())
        return 1 if self.kind == DOOR else 0

    def button_for(self, actions: tuple) -> Button | None:
        """The first button whose action is one of `actions`, or `None` (ruling A's lookup)."""
        for button in self.buttons:
            if button.action in actions:
                return button
        return None

    def focus_for(self, actions: tuple) -> int:
        """The `controls()` index ruling A gives `actions`, or -1 when this page has no such button.

        `head_count() +` the button's own index, because the buttons are the tail of the control tuple —
        the same offset `_buttons()` paints the highlight with, so the jump and the drawing agree.
        """
        for index, button in enumerate(self.buttons):
            if button.action in actions:
                return self.head_count() + index
        return -1

    def controls(self) -> tuple:
        """The focusable things, in order (W2/R3): fields (or the toggle), then the buttons.

        Left/Right walk this tuple; Up/Down stay inside its first `head_count()` entries, which is why
        an arrow that means "next field" can never land on a button. Tab/Shift+Tab no longer walk it —
        since owner ruling A (2026-12-27) they JUMP straight to a button, by `focus_for` below.
        """
        head = (tuple(("field", index) for index in range(len(self.fields())))
                if self.kind == SECTION
                else (("toggle", 0),) if self.kind == DOOR else ())
        return head + tuple(("button", index) for index in range(len(self.buttons)))


def flow_pages(advanced: bool = False) -> tuple:
    """The two-tier order (W2/R4): welcome → essentials → the door → [advanced] → review → ready.

    Pure, and the reason the flow is testable without a terminal: `Session` indexes this tuple and
    nothing in it touches curses. With `advanced` false the door's `Next >` lands on the review
    page, which is R4's default (skip).
    """
    pages = [Page(WELCOME, "Welcome to NHS Desktop", WELCOME_LINES, buttons=START_BUTTONS)]
    pages += [Page(SECTION, section.label, (section.blurb,), section, NAV_BUTTONS)
              for section in essential_sections()]
    pages.append(Page(DOOR, "Advanced settings", DOOR_LINES, buttons=NAV_BUTTONS))
    if advanced:
        pages += [Page(SECTION, section.label, (section.blurb,), section, NAV_BUTTONS)
                  for section in advanced_sections()]
    pages.append(Page(REVIEW, "Review your choices", REVIEW_LINES, buttons=NAV_BUTTONS))
    pages.append(Page(READY, "Ready to install", READY_LINES, buttons=FINAL_BUTTONS))
    return tuple(pages)


def exit_code(outcome: object) -> int:
    """The seam contract (W2/R1): only a cancelled run leaves anything but 0.

    Written, nothing-to-write, a failed write, a skipped run and a terminal that shrank mid-run all
    proceed exactly as they did before W2; `ABORT` is the user's decision to stop, and `install.sh`
    turns it into an aborted install.
    """
    return EXIT_CANCELLED if outcome == ABORT else EXIT_PROCEED


def cancel_notice(session: Session) -> str:
    """The one line a cancelled run prints (W2/R1), honest about what the run left behind.

    W2-FIX (owner ruling 2026-12-27): a cancel removes only what this session wrote, so the line states
    which case actually happened — removed, restored, an existing batch untouched, nothing written — or
    names the one thing cleanup could not do. `main()` runs `cancel_cleanup()` before it prints this.
    """
    if session.cleanup_error:
        return f"installation cancelled — {session.cleanup_error}"
    if session.undone == "restored":
        return ("installation cancelled — the batch this wizard replaced is restored at "
                f"{session.target}, and nothing was installed")
    if session.undone == "removed":
        return (f"installation cancelled — the preset batch this wizard wrote was removed from "
                f"{session.target}, and nothing was installed")
    if session.written:
        # Cleanup never ran (or never reached the file): say what is on disk rather than claim nothing is.
        return (f"installation cancelled — the preset batch at {session.target} is still there, and "
                "nhsd will apply it at next boot")
    if session.preexisting:
        return ("installation cancelled — nothing was written, and the batch already at "
                f"{session.target} was left untouched")
    return CANCEL_LINE


def cancel_cleanup(session: Session) -> None:
    """Undo this session's write (owner ruling 2026-12-27): cancel removes only what it wrote.

    Called from ONE place — `main()`'s cancel path, before it prints — so every ABORT route (the
    overwrite gate, the fresh-batch confirm, the quit confirm on any page, the ready screen's Cancel,
    Ctrl+C inside the loop and Ctrl+C around the wrapper) is covered without scattering `unlink` calls.
    The three states a cancelled run can be in:

    * nothing was written → nothing is touched, so a batch that was already there survives byte-for-byte;
    * this run wrote a batch into a slot that was empty → that batch is removed;
    * this run replaced a batch the user told it to replace → the original bytes and mode come back.

    A write that raised (`FAILED`) never reaches this function: ruling 4 leaves it as it was.
    A cleanup `OSError` never raises and never changes the exit code: it costs one honest line, which
    `cancel_notice()` prints, and the run still leaves 10 for `install.sh`.
    """
    if not session.written:
        return
    if session.replaced and session.backup is not None:
        try:
            restore_batch(session.target, session.backup, session.backup_mode)
        except OSError as error:
            session.cleanup_error = (f"the original batch at {session.target} could not be restored "
                                     f"({error.strerror or error}); the batch this wizard wrote is "
                                     "what is there now")
            return
        session.backup = None
        session.undone = "restored"
        return
    try:
        os.unlink(session.target)
    except FileNotFoundError:
        pass  # it is not there, which is exactly the state the ruling asks for
    except OSError as error:
        session.cleanup_error = (f"the preset batch this wizard wrote at {session.target} could not "
                                 f"be removed ({error.strerror or error}); it is still there and nhsd "
                                 "will apply it at next boot")
        return
    session.undone = "removed"


# -- the flow's mutable state -----------------------------------------------------------------

@dataclass
class Session:
    """The wizard's mutable state: the answers, the focus, the tier, and the one-shot AI flag.

    `capability` and `allocator` are filled by the curses loop (they are only knowable once curses is
    up); everything else here is plain data, which is what makes the flow testable without a terminal.
    The W2-FIX fields are the cancel-cleanup ledger: `preexisting` is what the state root held before
    the wizard started, `replaced`/`backup`/`backup_mode` are what a replace must undo, and
    `undone`/`cleanup_error` are what `cancel_cleanup()` actually achieved. `outcome` (W2-FIX6) is the
    loop's own answer, kept so a terminal that dies on the way out cannot turn a cancel into a skip.
    """

    values: dict
    themes: tuple
    target: Path
    theme_dirs: tuple = ()
    page: int = 0
    cursor: int = 0
    review_scroll: int = 0
    ai_warned: bool = False
    advanced: bool = False
    written: bool = False
    pairs: list = dc_field(default_factory=list)
    error: str = ""
    capability: object = None
    allocator: object = None
    preexisting: bool = False
    replaced: bool = False
    backup: bytes | None = None
    backup_mode: int = MODE_PRIVATE_FILE
    undone: str = ""
    cleanup_error: str = ""
    # W2-FIX6: the loop's own answer, recorded as it is decided. `curses.wrapper`'s teardown raises on
    # a dead terminal (`nocbreak() returned ERR`), and an exception raised in a `finally` replaces the
    # value the loop returned — so `main()` reads this when that happens. See `_session_body`.
    outcome: str = ""

    def pages(self) -> tuple:
        return flow_pages(self.advanced)

    @property
    def page_count(self) -> int:
        return len(self.pages())

    def current(self) -> Page:
        pages = self.pages()
        return pages[min(self.page, len(pages) - 1)]

    def fields(self) -> tuple:
        return self.current().fields()

    def controls(self) -> tuple:
        return self.current().controls()

    def focused(self):
        """The control the arrows point at, as `("field"|"toggle"|"button", index)`, or `None`."""
        controls = self.controls()
        if not controls:
            return None
        return controls[max(0, min(self.cursor, len(controls) - 1))]

    def clamp(self) -> None:
        """Keep the page and the focus inside the flow after any structural change (a new tier)."""
        self.page = max(0, min(self.page, len(self.pages()) - 1))
        count = len(self.controls())
        self.cursor = max(0, min(self.cursor, count - 1)) if count else 0

    def move_focus(self, delta: int, wrap: bool = False) -> None:
        """Left/Right: one control at a time, clamped at both ends (W2/R3).

        `wrap` is what Tab/Shift+Tab used to do (W2/R3). Owner ruling A (2026-12-27) took those two
        keys to `jump_focus`, so no caller wraps any more; the parameter stays because the arrows'
        clamped walk is the shipped behaviour this chunk must not change.
        """
        controls = self.controls()
        if not controls:
            self.cursor = 0
            return
        target = self.cursor + delta
        if wrap:
            target %= len(controls)
        self.cursor = max(0, min(target, len(controls) - 1))

    def jump_focus(self, actions: tuple) -> None:
        """Ruling A (2026-12-27): Tab/Shift+Tab put the focus DIRECTLY on a nav button.

        The target comes from `Page.focus_for`, i.e. from the button's ACTION, and a page that has no
        such button does not move at all — the owner's explicit no-Back clause: Shift+Tab on the welcome
        or ready screen is a no-op, with no fallback to the previous control.
        """
        target = self.current().focus_for(actions)
        if target >= 0:
            self.cursor = target

    def move_field(self, delta: int) -> None:
        """Up/Down stay inside the page's fields (R3). From a button, Up enters the last field."""
        head = self.current().head_count()
        if head <= 0:
            return
        if self.cursor >= head:
            if delta < 0:
                self.cursor = head - 1
            return
        self.cursor = max(0, min(self.cursor + delta, head - 1))


# -- the theme colours (owner ruling W2/R5) ---------------------------------------------------

#: The roles the dialog paints, in the order the theme files spell them.
THEME_ROLES = ("primary", "accent", "warning", "error", "success",
               "foreground", "background", "surface", "panel")

#: The eight names a theme's own `ansi` map may use (anything else means the terminal's default).
ANSI_NAMES = ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")

#: The 6x6x6 colour cube occupies indices 16..231 of a 256-colour terminal.
CUBE_BASE = 16
CUBE_BLACK = CUBE_BASE
CUBE_WHITE = CUBE_BASE + 215

_HEX_DIGITS = "0123456789abcdefABCDEF"


def _hex_rgb(value: object):
    """`#rgb` / `#rrggbb` -> `(r, g, b)`, or `None` when the string is not a hex colour."""
    text = str(value).strip().lstrip("#")
    if len(text) == 3:
        text = "".join(character * 2 for character in text)
    if len(text) != 6 or any(character not in _HEX_DIGITS for character in text):
        return None
    return tuple(int(text[index:index + 2], 16) for index in (0, 2, 4))


def hex_to_cube(value: object) -> int:
    """The nearest of the 256-colour cube for a hex colour (W2/R5), or -1 when there is none.

    Determinism is the whole point: each channel takes the round-HALF-UP level `(v * 5 + 127) // 255`,
    so the answer depends on nothing but the bytes of the string — no floating point, no locale, no
    terminal, and no `nhsd.theme` import (W-R1). The palette is never rewritten either:
    `can_change_color()` is not required, this only picks among the 256 colours that already exist.
    """
    rgb = _hex_rgb(value)
    if rgb is None:
        return -1
    red, green, blue = ((channel * 5 + 127) // 255 for channel in rgb)
    return CUBE_BASE + 36 * red + 6 * green + blue


def contrast_index(value: object) -> int:
    """The cube index of the ink that stays legible ON a hex background (light themes, W2/R5).

    Integer luminance, and the answer is always the cube's black or its white — never a hue that
    could vanish into the bar it sits on. `nhsd-day` and `solarized-light` are the reason this
    exists: their title bars are mid-blue, which wants white ink, while their grounds want black.
    """
    rgb = _hex_rgb(value)
    if rgb is None:
        return -1
    red, green, blue = rgb
    return CUBE_BLACK if (red * 299 + green * 587 + blue * 114) // 1000 > 127 else CUBE_WHITE


def ansi_colour(value: object) -> int:
    """A theme's own ansi name -> a curses colour index; anything else -> -1 (the terminal's own).

    `default` is what the shipped themes write for foreground and background, and it means exactly
    that: do not paint over the colour the user's terminal already has.
    """
    name = str(value).strip().lower()
    if curses is not None and name in ANSI_NAMES:
        return getattr(curses, f"COLOR_{name.upper()}", -1)
    return -1


def theme_document(name: object, directories: tuple) -> dict:
    """The selected theme's JSON, read with stdlib `json` (W2/R5) — never an `nhsd` import.

    `directories` is ordered low precedence first, the way `theme_names(builtin, user)` takes it, and
    the LAST one that has the file wins — mirroring `theme.py::discover()`, where a user theme shadows
    the built-in of the same name. A missing file, an unreadable file, or a file that is not a JSON
    object answers `{}`: colour is decoration, so a broken theme may only ever cost decoration.
    """
    stem = str(name or "").strip()
    if not stem or "/" in stem or "\\" in stem or stem in (".", ".."):
        return {}
    for directory in reversed(tuple(directories or ())):
        try:
            with open(Path(directory) / f"{stem}.json", encoding="utf-8") as handle:
                document = json.load(handle)
        except (OSError, ValueError):
            continue
        if isinstance(document, dict):
            return document
    return {}


def theme_colours(document: dict) -> dict:
    """role -> hex, for the roles this wizard paints. Anything malformed is simply absent."""
    raw = document.get("colors") if isinstance(document, dict) else None
    if not isinstance(raw, dict):
        return {}
    return {role: raw[role] for role in THEME_ROLES
            if isinstance(raw.get(role), str) and _hex_rgb(raw[role]) is not None}


def theme_ansi(document: dict) -> dict:
    """role -> the theme's own ansi downgrade, for terminals with 8 colours (W2/R5)."""
    raw = document.get("ansi") if isinstance(document, dict) else None
    if not isinstance(raw, dict):
        return {}
    return {role: raw[role] for role in THEME_ROLES if isinstance(raw.get(role), str)}


# -- the curses UI (owner hand-verifies this on a real terminal; W-R10) ----------------------

BRAND = "NHS DESKTOP  ·  pre-install configuration"
# The page loop's key line (W2/R3), and since ruling A it is BUILT, not written: the fixed parts below
# plus one clause per Tab key this page actually answers. `HINT` was the old single string, whose
# "Tab/Shift+Tab" said nothing about where the keys went; the derived line says exactly what the loop
# does on the page it is painted on, from the same `FORWARD_ACTIONS`/`BACKWARD_ACTIONS` constants.
HINT_SEP = "   "
HINT_MOVES = "Arrows move"
HINT_ACTIVATES = "Enter activates"
HINT_QUITS = "Esc quits"
REVIEW_HINT = "Next writes the batch   Back edits   PageUp/PageDown scroll   Esc quits"


def hint_line(page: Page) -> str:
    """The key hint for one page (W2-FIX5, owner ruling A), derived from that page's own buttons.

    A page with no advancing button gets no Tab clause and a page with no Back button gets no
    Shift+Tab clause, because on those pages those keys are no-ops — the screen cannot promise a jump
    the loop does not make. Measured longest line: 69 characters, inside the 72 the dialog's interior
    gives a row that starts at column 2 (`_dtxt`'s own clip), which is what the width pin asserts.
    """
    parts = [HINT_MOVES, HINT_ACTIVATES]
    forward = page.button_for(FORWARD_ACTIONS)
    back = page.button_for(BACKWARD_ACTIONS)
    if forward is not None:
        parts.append(f"Tab→{forward.word()}")
    if back is not None:
        parts.append(f"Shift+Tab→{back.word()}")
    parts.append(HINT_QUITS)
    return HINT_SEP.join(parts)

# The dialog's own row plan (W2/R3), relative to the dialog's top row: border, coloured title bar,
# heading, body lines, fields, note, key hint, button row, border.
TITLE_ROW = 1
HEADING_ROW = 3
FIRST_FIELD_ROW = 5
NOTE_OFFSET = 6    # the note/scroll line sits this many rows above the bottom border
HINT_OFFSET = 4    # the key hint sits this many rows above it
BUTTON_OFFSET = 2  # the button row is the last row inside the border

# The editor overlay's value line (W2-FIX3). The prompt is DRAWN as the first characters of the line,
# so the first value character does not sit on the line's own column — it sits `len(EDIT_PROMPT)`
# columns to the right of it. The caret's column is derived from the same two numbers the line is
# drawn from, so the cursor lands on the character it points at instead of two cells to its left.
EDIT_COL = 2                       # the value line starts where every dialog line does
EDIT_PROMPT = "> "                 # drawn, not assumed: this is what shifts the text right
EDIT_TEXT_COL = EDIT_COL + len(EDIT_PROMPT)   # 4 — the box column of `buffer[window]`

#: The dialog's preferred size (R3, "~76 cols"); a smaller terminal gets what it has.
DIALOG_COLS = 76
DIALOG_ROWS = 24

#: Pairs are allocated lazily and capped: the dialog uses a fixed vocabulary of them, a terminal
#: with 64 pairs must not be asked for more, and a theme change must not leak a pair per repaint.
MAX_PAIRS = 32


def _bold(mask: int) -> int:
    return mask | (curses.A_BOLD if curses else 0)


def _reverse(mask: int) -> int:
    return mask | (curses.A_REVERSE if curses else 0)


def _dim(mask: int) -> int:
    return mask | (curses.A_DIM if curses else 0)


def _safe_curs_set(value: int) -> None:
    try:
        curses.curs_set(value)
    except Exception:  # curses.error, or a terminal with no cursor to hide
        pass


@dataclass(frozen=True)
class Paint:
    """One repaint's attributes. Every default is P2's plain look, so a terminal (or a theme) that
    cannot supply colour gets exactly the presentation that shipped before W2."""

    screen: int = 0
    body: int = 0
    heading: int = 0
    title: int = 0
    border: int = 0
    focus: int = 0
    button: int = 0
    hint: int = 0
    note: int = 0
    error: int = 0


#: The attributes with no colour in them at all: bold bars, reverse video for focus, dim hints.
PLAIN = Paint(heading=_bold(0), title=_bold(0), focus=_reverse(0), hint=_dim(0),
              note=_dim(0), error=_bold(0))


@dataclass(frozen=True)
class Capability:
    """What the terminal can do, asked AFTER `start_color()` — `COLORS` does not exist before it."""

    mode: str = "plain"     # `cube` (256 colours+), `ansi` (8+), or `plain`
    pairs: int = 0
    defaults: bool = False  # may a pair name "the terminal's own colour" (-1)?


class _Pairs:
    """Lazy, cached, capped `init_pair` allocation. A pair that cannot be made stays None, and the
    role that asked for it keeps its plain attribute."""

    def __init__(self, limit: int):
        self.limit = max(0, min(int(limit), MAX_PAIRS)) if limit else 0
        self.next = 1
        self.cache: dict = {}

    def get(self, foreground: int, background: int):
        key = (foreground, background)
        if key in self.cache:
            return self.cache[key]
        if self.next > self.limit:
            return None
        index = self.next
        try:
            curses.init_pair(index, foreground, background)
            pair = curses.color_pair(index)
        except Exception:  # curses.error: an index, a colour, or a terminal that said no
            self.cache[key] = None
            return None
        self.next += 1
        self.cache[key] = pair
        return pair


def colour_capability() -> Capability:
    """The colour tier, in the order curses demands: `has_colors()`, `start_color()`, THEN `COLORS`.

    `use_default_colors()` is a bonus, not a requirement: when it fails, a pair that would name the
    terminal's own colour is refused instead, and that role falls back to the plain look.
    """
    if curses is None or not curses.has_colors():
        return Capability()
    try:
        curses.start_color()
        defaults = True
        try:
            curses.use_default_colors()
        except Exception:
            defaults = False
        colours, pairs = int(curses.COLORS), int(curses.COLOR_PAIRS)
    except Exception:  # pragma: no cover - curses is up, but the terminal will not say
        return Capability()
    if pairs < 2:
        return Capability()
    if colours >= 256:
        return Capability("cube", pairs, defaults)
    if colours >= 8:
        return Capability("ansi", pairs, defaults)
    return Capability()


def build_paint(capability: Capability, allocator: _Pairs, document: dict) -> Paint:
    """The attributes for one theme on one terminal (W2/R5). Never raises; degrades role by role.

    On a 256-colour terminal the theme's `colors` hex map is approximated to the nearest cube colour;
    on an 8-colour terminal the theme's own `ansi` map is used, which is what the shipped themes mean
    by a downgrade; anything else keeps P2's plain presentation.
    """
    if capability.mode == "plain" or curses is None:
        return PLAIN
    colours = theme_colours(document)
    ansi = theme_ansi(document)
    if not colours and not ansi:
        return PLAIN

    def pair(fg_role: str, bg_role: str, bold: bool = False, dim: bool = False,
             ink: str = ""):
        """One attribute pair, or None when this terminal/theme combination cannot supply it."""
        if capability.mode == "cube":
            background = hex_to_cube(colours.get(bg_role, "")) if bg_role else -1
            foreground = (contrast_index(colours.get(ink, "")) if ink
                          else hex_to_cube(colours.get(fg_role, "")) if fg_role else -1)
        else:
            background = ansi_colour(ansi.get(bg_role)) if bg_role else -1
            foreground = ansi_colour(ansi.get(fg_role)) if fg_role else -1
        if not capability.defaults and -1 in (foreground, background):
            return None
        attr = allocator.get(foreground, background)
        if attr is None:
            return None
        if bold:
            attr |= _bold(0)
        if dim:
            attr |= _dim(0)
        return attr

    screen = pair("foreground", "background")
    body = pair("foreground", "surface")
    title = pair("", "primary", bold=True, ink="primary")
    focus = pair("", "accent", ink="accent")
    button = pair("foreground", "panel")
    border = pair("primary", "background")
    hint = pair("accent", "surface")
    note = pair("warning", "surface")
    error = pair("error", "surface", bold=True)
    return Paint(
        screen=PLAIN.screen if screen is None else screen,
        body=PLAIN.body if body is None else body,
        heading=PLAIN.heading if body is None else body | _bold(0),
        title=PLAIN.title if title is None else title,
        border=PLAIN.border if border is None else border,
        focus=PLAIN.focus if focus is None else focus,
        button=PLAIN.button if button is None else button,
        hint=PLAIN.hint if hint is None else hint,
        note=PLAIN.note if note is None else note,
        error=PLAIN.error if error is None else error,
    )


def dialog_box(rows: int, cols: int) -> tuple:
    """`(top, left, height, width)` of the centred dialog (W2/R3): ~76 columns, or what fits.

    A 60x20 terminal — the floor — still gets a usable box: the width gives up two columns to the
    margins and the height gives up two rows, and every page painter clips to the box it is handed.
    """
    width = min(DIALOG_COLS, max(20, cols - 2))
    height = min(DIALOG_ROWS, max(12, min(rows - 2, rows)))
    return max(0, (rows - height) // 2), max(0, (cols - width) // 2), height, width


def _altcharset() -> bool:
    """Does this terminal actually have line-drawing characters? (`TERM=dumb` says no.)"""
    if curses is None:
        return False
    try:
        return bool(curses.termattrs() & curses.A_ALTCHARSET)
    except Exception:  # pragma: no cover - an interpreter that will not answer
        return False


def box_chars(altcharset: bool) -> tuple:
    """The six box characters (W2/R3): ACS line drawing when the terminal has it, ASCII when not.

    ACS values are curses pseudo-characters — they go to `addch`, never to `addstr`, which is why the
    border is drawn cell by cell.
    """
    if altcharset and curses is not None:
        try:
            return (curses.ACS_HLINE, curses.ACS_VLINE, curses.ACS_ULCORNER, curses.ACS_URCORNER,
                    curses.ACS_LLCORNER, curses.ACS_LRCORNER)
        except AttributeError:  # pragma: no cover - built without the ACS constants
            pass
    return ("-", "|", "+", "+", "+", "+")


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


def _put(win, row: int, col: int, char, mask: int = 0) -> None:
    """One character, with the same cannot-die rule as `_text`."""
    try:
        height, width = win.getmaxyx()
    except Exception:  # pragma: no cover
        return
    if row < 0 or row >= height or col < 0 or col >= width:
        return
    if row == height - 1 and col == width - 1:
        return
    try:
        win.addch(row, col, char, mask)
    except Exception:  # pragma: no cover - decoration is never fatal
        pass


def _dtxt(stdscr, box: tuple, row: int, col: int, text: str, mask: int = 0) -> None:
    """`_text` clipped to the DIALOG's interior, so a long value never eats the border."""
    top, left, height, width = box
    limit = width - col - 2
    if limit <= 0:
        return
    if len(text) > limit:
        text = text[:limit]
    _text(stdscr, top + row, left + col, text, mask)


def _dfill(stdscr, box: tuple, row: int, mask: int) -> None:
    """Paint one interior row end to end (the dialog's ground, the title bar, a button's colour)."""
    top, left, height, width = box
    if width <= 3:
        return
    _text(stdscr, top + row, left + 1, " " * (width - 2), mask)


def _frame(stdscr, box: tuple, paint: Paint, subtitle: str = "") -> None:
    """Background-filled screen, bordered dialog, coloured title bar (W2/R3).

    W2-FIX2: the dialog's INTERIOR is filled with the body attribute before anything else is drawn,
    so a text line sits on the theme's surface rather than on the terminal's own ground — without it
    only the painted characters carry the body colour and every line reads as a strip of selection.
    The fill is the rectangle the border does not claim (rows `top+1` .. `top+height-2`, columns
    `left+1` .. `left+width-2`), drawn with `_dfill`, so it inherits `_text`'s cannot-die rule and
    never touches the bottom-right cell. In the plain look `paint.body` is 0, which is what `erase()`
    already left there, so an uncoloured terminal is painted exactly as it was before.
    """
    try:
        stdscr.bkgdset(paint.screen)
    except Exception:  # pragma: no cover - a terminal without background erasing
        pass
    stdscr.erase()
    horizontal, vertical, upper_left, upper_right, lower_left, lower_right = box_chars(_altcharset())
    top, left, height, width = box
    for row in range(1, max(1, height - 1)):
        _dfill(stdscr, box, row, paint.body)
    for column in range(max(0, width - 2)):
        _put(stdscr, top, left + 1 + column, horizontal, paint.border)
        _put(stdscr, top + height - 1, left + 1 + column, horizontal, paint.border)
    for row in range(max(0, height - 2)):
        _put(stdscr, top + 1 + row, left, vertical, paint.border)
        _put(stdscr, top + 1 + row, left + width - 1, vertical, paint.border)
    _put(stdscr, top, left, upper_left, paint.border)
    _put(stdscr, top, left + width - 1, upper_right, paint.border)
    _put(stdscr, top + height - 1, left, lower_left, paint.border)
    _put(stdscr, top + height - 1, left + width - 1, lower_right, paint.border)
    _dfill(stdscr, box, TITLE_ROW, paint.title)
    _dtxt(stdscr, box, TITLE_ROW, 2, BRAND, paint.title)
    if subtitle:
        _dtxt(stdscr, box, TITLE_ROW, max(2, width - len(subtitle) - 4), subtitle, paint.title)


def _page_body(stdscr, box: tuple, paint: Paint, page: Page) -> int:
    """Heading + body lines. Returns the first row the page may use for its own content."""
    _dtxt(stdscr, box, HEADING_ROW, 2, page.heading, paint.heading)
    for offset, line in enumerate(page.lines):
        _dtxt(stdscr, box, HEADING_ROW + 2 + offset, 2, line, paint.body)
    return HEADING_ROW + 2 + len(page.lines) + 1


def _buttons(stdscr, box: tuple, paint: Paint, session: Session, page: Page) -> None:
    """The bottom row: `[ < Back ]  [ Next > ]  [ Cancel ]`, the focused one in the focus colour."""
    labels = [f"[ {button.label} ]" for button in page.buttons]
    if not labels:
        return
    total = sum(len(label) for label in labels) + 3 * (len(labels) - 1)
    column = max(2, min((box[3] - total) // 2, max(2, box[3] - len(labels[0]) - 2)))
    head = page.head_count()
    for index, label in enumerate(labels):
        focused = session.cursor == head + index
        _dtxt(stdscr, box, box[2] - BUTTON_OFFSET, column, label,
              paint.focus if focused else paint.button)
        column += len(label) + 3


def _note(stdscr, box: tuple, paint: Paint, text: str) -> None:
    if text:
        _dtxt(stdscr, box, box[2] - NOTE_OFFSET, 2, text, paint.note)


def _hint(stdscr, box: tuple, paint: Paint, text: str) -> None:
    _dtxt(stdscr, box, box[2] - HINT_OFFSET, 2, text, paint.hint)


def field_line(field: Field, value: object, focused: bool, width: int) -> str:
    """One knob as a row: marker, label, answer (a checkbox for a bool, clipped text otherwise)."""
    box_label = f"[{'x' if value else ' '}]" if field.kind == BOOL else ""
    text = box_label or render(value)
    room = max(8, width - 35)
    if len(text) > room:
        text = text[: max(0, room - 3)] + "..."
    label = field.label if len(field.label) <= 28 else field.label[:27] + "…"
    return f"{'> ' if focused else '  '}{label:<28} {text}"


def _page_section(stdscr, box: tuple, paint: Paint, session: Session, page: Page) -> None:
    """A knobs page: the section's fields in a scrollable window, then the button row."""
    height, width = box[2], box[3]
    _frame(stdscr, box, paint, f"{page.section.name}  {session.page + 1}/{session.page_count}")
    first = max(FIRST_FIELD_ROW, _page_body(stdscr, box, paint, page) + 1)
    fields = page.fields()
    last = height - NOTE_OFFSET - 1
    room = max(1, last - first + 1)
    anchor = min(session.cursor, max(0, len(fields) - 1)) if fields else 0
    start = max(0, min(anchor - room + 1, max(0, len(fields) - room)))
    row = first
    for index in range(start, min(len(fields), start + room)):
        field = fields[index]
        _dtxt(stdscr, box, row, 2,
              field_line(field, session.values[field.key], index == session.cursor, width),
              paint.focus if index == session.cursor else paint.body)
        row += 1
    note = ""
    if fields and session.cursor < len(fields) and fields[session.cursor].note:
        note = f"note: {fields[session.cursor].note}"
    if len(fields) > room:
        note = f"{note}   " if note else ""
        note += f"knobs {start + 1}-{start + room} of {len(fields)} (Up/Down)"
    _note(stdscr, box, paint, note)
    _hint(stdscr, box, paint, hint_line(page))


def _page_door(stdscr, box: tuple, paint: Paint, session: Session, page: Page) -> None:
    """The advanced-settings door (W2/R4). Off is the default: Next goes straight to the review."""
    _frame(stdscr, box, paint, f"door  {session.page + 1}/{session.page_count}")
    first = _page_body(stdscr, box, paint, page)
    state = "x" if session.advanced else " "
    _dtxt(stdscr, box, first + 1, 2,
          f"{'> ' if session.cursor == 0 else '  '}[{state}] Explore the advanced settings",
          paint.focus if session.cursor == 0 else paint.body)
    _note(stdscr, box, paint, "Enter toggles it. Off means the review screen is next.")
    _hint(stdscr, box, paint, hint_line(page))


def _page_welcome(stdscr, box: tuple, paint: Paint, session: Session, page: Page) -> None:
    _frame(stdscr, box, paint, f"step 1/{session.page_count}")
    _page_body(stdscr, box, paint, page)
    _hint(stdscr, box, paint, hint_line(page))


def _page_review(stdscr, box: tuple, paint: Paint, session: Session, page: Page) -> None:
    """The review page: the pairs, the target, and the write act's buttons. Behaviour is P2's."""
    session.pairs = changed_pairs(session.values)
    lines = review_lines(session.pairs)
    _frame(stdscr, box, paint, f"review  {session.page + 1}/{session.page_count}")
    first = _page_body(stdscr, box, paint, page)
    height = box[2]
    _dtxt(stdscr, box, first, 2,
          f"{len(lines)} pair(s) differ from the defaults — nothing is written yet", paint.heading)
    _dtxt(stdscr, box, first + 1, 2, f"target: {session.target}", paint.body)
    row = first + 3
    room = max(1, height - NOTE_OFFSET - 1 - row + 1)
    if not lines:
        _dtxt(stdscr, box, row, 2,
              "Nothing to write: your desktop keeps its shipped defaults.", paint.body)
    else:
        session.review_scroll = max(0, min(session.review_scroll, max(0, len(lines) - room)))
        for offset, line in enumerate(lines[session.review_scroll:session.review_scroll + room]):
            _dtxt(stdscr, box, row + offset, 2, line, paint.body)
        if len(lines) > room:
            _note(stdscr, box, paint,
                  f"rows {session.review_scroll + 1}-"
                  f"{min(len(lines), session.review_scroll + room)} of {len(lines)} "
                  "(PageUp/PageDown scroll)")
    _hint(stdscr, box, paint, REVIEW_HINT)


def _page_ready(stdscr, box: tuple, paint: Paint, session: Session, page: Page) -> None:
    """The last screen (W2/R4): its two buttons decide the INSTALL outcome, not just the batch."""
    pairs = changed_pairs(session.values)
    _frame(stdscr, box, paint, f"ready  {session.page + 1}/{session.page_count}")
    first = _page_body(stdscr, box, paint, page)
    if session.written:
        _dtxt(stdscr, box, first + 1, 2,
              f"The preset batch is written: {len(pairs)} pair(s) → {session.target}", paint.body)
        _dtxt(stdscr, box, first + 2, 2,
              "Start nhsd: it applies the batch once, at boot, through its own",
              paint.body)
        _dtxt(stdscr, box, first + 3, 2,
              "validator, and writes presets-report.json beside it.", paint.body)
    elif pairs:
        _dtxt(stdscr, box, first + 1, 2,
              f"{len(pairs)} pair(s) are still waiting on the review screen.", paint.body)
    else:
        _dtxt(stdscr, box, first + 1, 2,
              "Nothing differs from the defaults, so no preset batch is written.", paint.body)
    _dtxt(stdscr, box, box[2] - NOTE_OFFSET, 2,
          f"theme: {render(session.values.get(THEME_NAME_KEY))}   "
          f"advanced settings: {'walked' if session.advanced else 'skipped'}", paint.note)
    _hint(stdscr, box, paint, hint_line(page))


def _paint_page(stdscr, paint: Paint, session: Session) -> None:
    """Dispatch on the current page kind — the one place the flow becomes pixels."""
    page = session.current()
    box = dialog_box(*stdscr.getmaxyx())
    if page.kind == SECTION:
        _page_section(stdscr, box, paint, session, page)
    elif page.kind == REVIEW:
        _page_review(stdscr, box, paint, session, page)
    elif page.kind == READY:
        _page_ready(stdscr, box, paint, session, page)
    elif page.kind == DOOR:
        _page_door(stdscr, box, paint, session, page)
    else:
        _page_welcome(stdscr, box, paint, session, page)
    _buttons(stdscr, box, paint, session, page)


def _title_box(stdscr, paint: Paint, title: str, lines: list, footer: str) -> tuple:
    """A dedicated screen (warnings, confirms, the chooser): the same dialog frame, own title."""
    box = dialog_box(*stdscr.getmaxyx())
    _frame(stdscr, box, paint, title[: max(4, box[3] - 6)])
    _dtxt(stdscr, box, HEADING_ROW, 2, title, paint.heading)
    for offset, line in enumerate(lines):
        _dtxt(stdscr, box, HEADING_ROW + 2 + offset, 2, line, paint.body)
    _dtxt(stdscr, box, box[2] - HINT_OFFSET, 2, footer, paint.hint)
    return box


def _confirm(stdscr, paint: Paint, title: str, lines: list, yes: str, no: str,
             default_yes: bool = False) -> bool:
    """A yes/no screen. Enter takes the named default; only an explicit answer overrides it.

    `q` means the negative answer here (not a second abort path): on the write screens it lands on
    "quit without writing", which is what W-R5 wants from it.
    """
    footer = f"y = {yes}   n/Esc = {no}   Enter = {'yes' if default_yes else 'no'}"
    while True:
        _title_box(stdscr, paint, title, lines + ["", "Confirm:"], footer)
        stdscr.refresh()
        key = stdscr.getch()
        if key == -1:  # W2-FIX6: a dead terminal must never confirm a write — the answer is NO
            return False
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


def _edit_text(stdscr, paint: Paint, field: Field, current: object) -> tuple:
    """The single-line editor: prefill, left/right, insert, backspace, Delete, Home, End.

    Enter commits after shape-only sanity (W-R6 — a number field refuses letters, says so in one
    line, and keeps the cursor where it was so the answer is fixable). Esc abandons the edit. Both
    exits restore echo/cursor, because the page loop paints with `noecho` and a hidden cursor.

    W2/R3 restyles this overlay as a dialog and changes NOTHING ELSE: the keys are the ones P2
    shipped, type-to-replace included — that is the lesson the "80100" defect taught, and R3 names it.

    W2-FIX3 fixes the cursor only: the prompt is part of the drawn line, so the caret's column is
    `EDIT_TEXT_COL + (caret - window)` — the same offset the line is painted from, which puts it on
    the character it points at, and one cell past the last character at end-of-word.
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
        box = dialog_box(*stdscr.getmaxyx())
        _frame(stdscr, box, paint, f"EDIT  {field.key}")
        _dtxt(stdscr, box, HEADING_ROW, 2, field.label, paint.heading)
        if field.note:
            _dtxt(stdscr, box, HEADING_ROW + 2, 2, f"hint: {field.note}", paint.hint)
        row = HEADING_ROW + 4
        _dtxt(stdscr, box, row + 1, 2,
              "Enter = keep     Esc = cancel     typing replaces the value", paint.body)
        _dtxt(stdscr, box, row + 2, 2, f"was: {render(current)}", paint.note)
        if message:
            _dtxt(stdscr, box, row + 3, 2, f"not accepted: {message}", paint.error)
        # W2-FIX3: ONE geometry, three users — the drawn line, the scroll window and the cursor.
        # `room` is what the interior still has after the prompt is spent (`EDIT_TEXT_COL` columns
        # taken off the left) and the caret's own column is kept clear on the right: the last interior
        # column is `box[3] - 2`, which is both the cursor's clamp and the column `_dtxt` never
        # writes, so the value ends one before it and nothing ever needs clamping. `window` holds
        # `caret - window` inside 0..room-1 by construction, so the caret is always on a cell of the
        # drawn slice — and at end-of-buffer that cell is the blank one just past the last character.
        room = max(1, box[3] - 2 - EDIT_TEXT_COL - 1)
        window = max(0, caret - room + 1)
        _dtxt(stdscr, box, row, EDIT_COL,
              EDIT_PROMPT + "".join(buffer[window:window + room]), paint.body)
        caret_col = min(box[1] + box[3] - 2, box[1] + EDIT_TEXT_COL + (caret - window))
        try:
            stdscr.move(box[0] + row, caret_col)
        except Exception:  # pragma: no cover - a terminal without cursor addressing
            pass
        stdscr.refresh()
        key = stdscr.getch()
        if key == -1:  # W2-FIX6: the terminal is gone — abandon the edit, keep the value it had
            return _close_edit((False, current))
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


def _choose(stdscr, paint: Paint, session: Session, title: str, options: tuple,
            current: str) -> tuple:
    """The choice-list overlay (W-R2, for `theme.name`): arrows move, Enter picks, Esc cancels.

    W2/R5 makes it a live preview: the highlighted row is painted WITH that theme, so the row the
    user is pointing at shows the colours it would give the wizard. The caller repaints the whole
    flow from the answer returned, which is what "changing theme.name repaints immediately" means.
    """
    if not options:
        return False, current
    index = options.index(current) if current in options else 0
    while True:
        box = dialog_box(*stdscr.getmaxyx())
        preview = build_paint(session.capability, session.allocator,
                              theme_document(options[index], session.theme_dirs))
        _frame(stdscr, box, preview, title[: max(4, box[3] - 6)])
        _dtxt(stdscr, box, HEADING_ROW, 2, title, preview.heading)
        _dtxt(stdscr, box, HEADING_ROW + 2, 2, "Up/Down choose     Enter pick     Esc cancel",
              preview.body)
        room = max(1, box[2] - (HEADING_ROW + 4) - HINT_OFFSET - 1)
        start = max(0, min(index - room + 1, max(0, len(options) - room)))
        for offset, name in enumerate(options[start:start + room]):
            focused = (start + offset) == index
            marker = ">" if focused else " "
            _dtxt(stdscr, box, HEADING_ROW + 4 + offset, 3, f"{marker} {name}",
                  preview.focus if focused else preview.body)
        _dtxt(stdscr, box, box[2] - NOTE_OFFSET, 2,
              "The wizard repaints in the theme you pick.", preview.note)
        _dtxt(stdscr, box, box[2] - HINT_OFFSET, 2,
              f"theme {index + 1} of {len(options)}", preview.hint)
        stdscr.refresh()
        key = stdscr.getch()
        if key == -1:  # W2-FIX6: the terminal is gone — cancel the choice, keep the current theme
            return False, current
        if key in (10, 13, curses.KEY_ENTER if curses else 10):
            return True, options[index]
        if key in (27,):
            return False, current
        if key in (curses.KEY_UP if curses else 0, ord("k")):
            index = max(0, index - 1)
        elif key in (curses.KEY_DOWN if curses else 0, ord("j")):
            index = min(len(options) - 1, index + 1)


def _toggle_or_edit(stdscr, paint: Paint, session: Session, field: Field) -> None:
    """Enter on a focused knob: flip a checkbox, open the editor, or open the theme list."""
    if field.kind == BOOL:
        session.values[field.key] = not bool(session.values[field.key])
        return
    if field.key == THEME_NAME_KEY:
        if not session.themes:
            # No theme files could be read at all: fall back to a plain entry rather than an
            # empty list. Whatever is typed still has to survive the desktop's T1 membership door,
            # which skips the check when its own discovery comes back empty.
            ok, value = _edit_text(stdscr, paint, field, session.values[field.key])
        else:
            ok, value = _choose(stdscr, paint, session,
                                "THEME  (built-in files, plus your themes directory)",
                                session.themes, str(session.values[field.key]))
        if ok:
            session.values[field.key] = value
        return
    ok, value = _edit_text(stdscr, paint, field, session.values[field.key])
    if ok:
        session.values[field.key] = value


def _ai_screen(stdscr, paint: Paint, session: Session) -> None:
    """W-R7: the arming screen, base_url shown, the owner's phrase verbatim, decline keeps it off."""
    keep = _confirm(
        stdscr, paint,
        "AI WOULD BE ENABLED",
        ["You switched on the AI endpoint setting.",
         "",
         f"   ai.base_url = {render(session.values.get('ai.base_url'))}",
         "",
         "The desktop will open a network door to that address when it starts.",
         "This wizard sends nothing — but from your first boot onward, every",
         "request the editor's AI doors make will go there.",
         "",
         "   " + AI_WARNING_PHRASE + "."],
        yes="keep AI on", no="leave AI off", default_yes=False,
    )
    if not keep:
        session.values[AI_ENABLED_KEY] = False
    session.ai_warned = True


def _advance(stdscr, paint: Paint, session: Session) -> None:
    """`Next >`: the following page, arming the AI gate first if it is owed (W-R7, W2/R4).

    The gate sits where P2 put it — leaving the last section before the answers are acted on, once.
    In the two-tier flow that is the last essentials page, because `ai` is tier one and the door
    follows it whether or not the advanced tier is walked.
    """
    pages = session.pages()
    following = session.page + 1
    if (session.current().kind == SECTION and following < len(pages)
            and pages[following].kind == DOOR):
        if ai_warning_required(session.values) and not session.ai_warned:
            _ai_screen(stdscr, paint, session)
    session.page = min(following, len(pages) - 1)
    session.cursor = 0
    session.review_scroll = 0


def _retreat(session: Session) -> None:
    """`< Back`: the previous page (classic-wire-safe; W-R2 forbids ctrl/shift+Enter)."""
    if session.page:
        session.page -= 1
        session.cursor = 0
        session.review_scroll = 0


def _write_act(stdscr, paint: Paint, session: Session) -> str:
    """The review page's write act: the overwrite gate (W-R5), the atomic write, then the door.

    Same screens, same defaults, same point in the flow as P2. What changed is what happens after a
    successful write: the run continues to the ready screen, whose Install/Cancel decides the
    install (W2/R4) — the batch is no longer the last word. And since W2-FIX a replace keeps the
    original bytes first, because the ready screen's Cancel has to be able to put them back.
    """
    session.pairs = changed_pairs(session.values)
    if not session.pairs:
        continue_to_ready = _confirm(
            stdscr, paint, "NOTHING TO WRITE",
            ["No pair differs from the schema default, so no batch is written.",
             "Your desktop will start with its shipped defaults.",
             "",
             "y (or Enter) continues to the ready screen; n stays here."],
            yes="continue to ready", no="stay and edit", default_yes=True,
        )
        return ADVANCE if continue_to_ready else STAY
    exists = session.target.exists()
    if exists:
        allowed = _confirm(
            stdscr, paint,
            "A PRESET BATCH IS ALREADY THERE",
            ["This file already exists:",
             "",
             f"   {batch_description(session.target)}",
             "",
             f"Writing now REPLACES it with the {len(session.pairs)} pair(s) you just chose.",
             "If you dropped that file in by hand, cancel and keep it."],
            yes="replace and write", no="quit without writing", default_yes=False,
        )
        if write_action(True, allowed) != "write":
            return ABORT
        # Owner ruling 2026-12-27 (W2-FIX): a replace is only honest if cancel can undo it, so the
        # original is read BEFORE anything is written. A batch that cannot be read cannot be put back,
        # so it is not replaced at all: the write is refused, the user's file stays as it is, and the
        # run takes the same one-line FAILED report it has always taken (exit 0, install proceeds).
        try:
            session.backup = session.target.read_bytes()
            session.backup_mode = session.target.stat().st_mode & 0o777
        except OSError as error:
            session.backup = None
            session.error = (f"{session.target}: the batch already there could not be read back "
                             f"({error.strerror or error})")
            return FAILED
    else:
        allowed = _confirm(
            stdscr, paint,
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
        # Nothing landed (`write_batch` replaces atomically), so there is nothing to undo (ruling 4).
        session.backup = None
        session.error = f"{session.target}: {error.strerror or error}"
        return FAILED
    session.written = True
    session.replaced = exists
    return ADVANCE


def _abandon(stdscr, paint: Paint, session: Session) -> bool:
    """Esc/q/the Cancel button: confirm, and a confirmed cancel aborts the WHOLE install (W2/R1).

    P2's screen promised the install would continue either way. R1 retires that promise, so the
    screen says what is now true — and keeps asking first, because a cancel is a decision, not a
    keystroke to lose. Since W2-FIX the batch half is true too: cancelling removes what this run
    wrote, and puts back what this run replaced.
    """
    if session.written and session.replaced:
        lines = [f"This wizard replaced the batch already at {session.target}",
                 "",
                 "Cancelling now aborts the installation, and the file you had there is",
                 "restored — the same bytes and the same mode it held before this run."]
    elif session.written:
        lines = [f"The preset batch is already written: {session.target}",
                 "",
                 "Cancelling now aborts the installation, and the batch this wizard",
                 "wrote is removed — nhsd will find nothing pending at its next boot."]
    else:
        lines = ["Cancelling now aborts the installation: nothing is installed.",
                 "Nothing has been written, and no preset batch will be."]
    return _confirm(stdscr, paint, "QUIT THE WIZARD?", lines,
                    yes="cancel the install", no="keep going", default_yes=False)


def _press(stdscr, paint: Paint, session: Session, action: str) -> str:
    """Enter on a focused button (W2/R3): the button's action, and whether the loop should end."""
    if action == CANCEL:
        return ABORT if _abandon(stdscr, paint, session) else STAY
    if action == BACK:
        _retreat(session)
        return STAY
    if action == INSTALL:
        # W2-FIX: Install is the point a replace stops being undoable, so the backup goes with it.
        session.backup = None
        return WRITTEN if session.written else DONE
    if action == NEXT:
        if session.current().kind == REVIEW:
            outcome = _write_act(stdscr, paint, session)
            if outcome == ADVANCE:
                session.page = min(session.page + 1, session.page_count - 1)
                session.cursor = 0
                return STAY
            if outcome != STAY:
                return outcome
            return STAY
        _advance(stdscr, paint, session)
    return STAY


def _activate(stdscr, paint: Paint, session: Session) -> str:
    """Enter on whatever has focus: a knob edits, the door toggles, a button acts (W2/R3)."""
    control = session.focused()
    if control is None:
        return STAY
    kind, index = control
    if kind == "button":
        return _press(stdscr, paint, session, session.current().buttons[index].action)
    if kind == "toggle":
        session.advanced = not session.advanced
        session.clamp()
        return STAY
    _toggle_or_edit(stdscr, paint, session, session.current().fields()[index])
    return STAY


def _ui(stdscr, session: Session) -> str:
    """The page loop. Returns WRITTEN / DONE / ABORT / FAILED / `skip:<line>`; it never raises out."""
    curses.noecho()
    curses.cbreak()
    curses.nonl()
    stdscr.keypad(True)
    _safe_curs_set(0)
    session.capability = colour_capability()
    session.allocator = _Pairs(session.capability.pairs)
    while True:
        height, width = stdscr.getmaxyx()
        reason = terminal_too_small(height, width)
        if reason:
            return "skip:" + reason
        session.clamp()
        # R5: the palette is rebuilt from the CURRENT answer every pass, so choosing a theme
        # repaints the wizard on the next frame. The pair allocator caches, so this is cheap.
        paint = build_paint(session.capability, session.allocator,
                            theme_document(session.values.get(THEME_NAME_KEY), session.theme_dirs))
        _paint_page(stdscr, paint, session)
        stdscr.refresh()
        key = stdscr.getch()
        if key == -1:                            # W2-FIX6: curses.ERR — the terminal is gone
            # A dead terminal answers getch with ERR IMMEDIATELY, so treating it as "a key we do not
            # know" repaints and blocks on nothing forever: the owner's incident was a wizard spinning
            # at 100% CPU for 7.5 hours after its SSH tab closed. Leave, and leave as a cancel: the
            # run's own ledger (`cancel_cleanup`, one line, exit 10) runs on the way out.
            return ABORT
        page = session.current()
        if key == curses.KEY_RESIZE:
            continue
        if key in (ord("q"), ord("Q"), 27):
            if _abandon(stdscr, paint, session):
                return ABORT
        elif key == curses.KEY_BTAB:              # Shift+Tab -> this page's Back button (ruling A)
            session.jump_focus(BACKWARD_ACTIONS)
        elif key == 9:                            # Tab is HT (9); curses has no KEY_TAB constant
            session.jump_focus(FORWARD_ACTIONS)
        elif key in (10, 13, curses.KEY_ENTER):
            outcome = _activate(stdscr, paint, session)
            if outcome != STAY:
                return outcome
        elif key == curses.KEY_LEFT:
            session.move_focus(-1)
        elif key == curses.KEY_RIGHT:
            session.move_focus(1)
        elif key == curses.KEY_UP:
            session.move_field(-1)
        elif key == curses.KEY_DOWN:
            session.move_field(1)
        elif page.kind == REVIEW and key in (curses.KEY_NPAGE, curses.KEY_PPAGE):
            step = 8 if key == curses.KEY_NPAGE else -8
            session.review_scroll = max(0, session.review_scroll + step)


def _session_body(stdscr, session: Session) -> str:
    """The wrapper's body: run the page loop, and RECORD the answer (W2-FIX6).

    W2/R1: Ctrl+C is the user pressing stop. Nothing is installed, and it is not a crash.

    The record is not decoration. `curses.wrapper`'s teardown is a bare `finally` that calls
    `keypad(0)`/`echo()`/`nocbreak()`/`endwin()` unguarded, and on a terminal that has died `nocbreak()`
    raises `curses.error: nocbreak() returned ERR` (measured, W2-FIX6) — an exception raised there
    REPLACES the value the loop just returned. Without this line a lost terminal would turn the loop's
    own ABORT into `wizard skipped (terminal unavailable: …)` and exit 0, letting the install run past a
    cancel and skipping the cleanup ledger. `main()` reads `session.outcome` when that happens.
    """
    try:
        outcome = _ui(stdscr, session)
    except KeyboardInterrupt:
        outcome = ABORT
    session.outcome = outcome
    return outcome


def _plain_choice(problem: str, skip: str) -> int:
    """R2: the plain-text fork that runs BEFORE any curses call, and its two outcomes.

    `install anyway` prints the one plain line P2 printed and proceeds; `cancel` prints the cancel
    line and leaves 10 for `install.sh`. A Ctrl+C here is the same answer as 2 — the user said stop.
    """
    for line in prompt_lines(problem):
        print(line)
    sys.stdout.flush()
    try:
        answer = ask_floor_choice(sys.stdin.readline)
    except KeyboardInterrupt:
        answer = "cancel"
    if answer == "cancel":
        print(CANCEL_LINE)
        return EXIT_CANCELLED
    print(skip)
    return EXIT_PROCEED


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
    """Entry point. Exit 0 lets the install run; exit 10 cancels it (W2's seam contract).

    Everything the wizard itself cannot finish — no TTY, no curses, a lost terminal, a write that
    raised — is still one plain line and exit 0 (W-R8: the wizard is never why an install fails).
    What changed in W2 is that a DECISION to stop leaves 10, and `install.sh` obeys it. What changed
    in W2-FIX is that this is the ONE place a cancelled run cleans up after itself (owner ruling
    2026-12-27): `cancel_cleanup()` runs before the notice is printed, on every route that lands here.
    """
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))
    if args.print_path:  # the cheap door tests and the report line use; writes nothing
        print(presets_path())
        return EXIT_PROCEED
    target = presets_path()
    session = Session(
        values=default_values(),
        themes=theme_names(builtin_themes_dir(args.themes_dir), user_themes_dir()),
        target=target,
        theme_dirs=(builtin_themes_dir(args.themes_dir), user_themes_dir()),
        # W2-FIX: the ruling's frame is the state root "as it was before the wizard started", so what
        # was already there is recorded once, here, and never re-guessed at cancel time.
        preexisting=target.exists(),
    )
    reason = wizard_skip(False, sys.stdin.isatty(), sys.stdout.isatty(), True,
                         curses_present=curses is not None)
    if reason:
        print(reason)
        return EXIT_PROCEED
    term = os.environ.get("TERM", "")
    if unusable_terminal(term):  # R2: curses cannot draw here, so it is never asked
        return _plain_choice(unusable_problem(term),
                             f"wizard skipped (terminal unavailable: TERM={term or 'unset'})")
    rows, cols = terminal_size()
    if below_floor(rows, cols):  # R2: the prompt comes first, and curses is never asked
        return _plain_choice(floor_problem(rows, cols), terminal_too_small(rows, cols))
    if curses is None:  # pragma: no cover - wizard_skip already declines this shape
        print("wizard skipped (terminal unavailable)")
        return EXIT_PROCEED
    try:
        outcome = curses.wrapper(_session_body, session)
    except KeyboardInterrupt:  # W2/R1, before the wrapper is even up
        # W2-FIX: this is the same decision as the loop's own Ctrl+C, so it takes the same route —
        # one cleanup call, one honest line, exit 10 — instead of printing straight past both.
        outcome = ABORT
    except Exception as error:  # a lost terminal, a broken terminfo, anything: never fatal (W-R8)
        if session.outcome == ABORT:
            # W2-FIX6: the loop ANSWERED before the terminal died and only `curses.wrapper`'s teardown
            # failed (see `_session_body`). A cancel is the user's decision, not the terminal's, so the
            # run takes the cancel route below — the ledger, one line, exit 10 — instead of the skip
            # line, which would let `install.sh` install past a cancelled run.
            outcome = ABORT
        else:
            print(f"wizard skipped (terminal unavailable: {type(error).__name__}: {error})")
            return EXIT_PROCEED
    try:
        if outcome == WRITTEN:
            print(f"presets written: {session.target} ({len(session.pairs)} pair(s)) — "
                  "nhsd applies them once at next boot")
        elif outcome == DONE:
            print("no preset batch to write — every knob kept its shipped default")
        elif outcome == FAILED:
            print(f"wizard wrote nothing ({session.error}) — continuing without presets")
        elif isinstance(outcome, str) and outcome.startswith("skip:"):
            print(outcome[5:])
        elif outcome == ABORT:
            cancel_cleanup(session)  # owner ruling 2026-12-27, the ONE call site (see its docstring)
            print(cancel_notice(session))
        else:  # pragma: no cover - the loop always answers with one of the outcomes above
            print("wizard quit — no presets were written")
    except OSError:
        # W2-FIX6: the report goes to a terminal that may already be gone, and `print` answers that with
        # `OSError: [Errno 5] Input/output error` (measured). A traceback here would replace this run's
        # honest exit with a crash. Dropping the stream is part of the fix, not tidiness: the unwritable
        # bytes stay in it, and the interpreter's exit-time flush of a stream that cannot flush turns the
        # process's code into Python's own 120 (measured on this tree) — which `install.sh` reads as a
        # crash instead of the cancel it is. Nothing prints after this point.
        sys.stdout = None
    return exit_code(outcome)


if __name__ == "__main__":
    sys.exit(main())
