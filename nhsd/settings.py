"""Configuration schema and default values: the single source of default truth (§6).

Validation is intentionally modest — every key here must already have a consumer. Adding a knob
without a consumer is the creep §10 warns about.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence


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

#: The 16 ANSI colour names — Textual's `ansi_*` family, which *is* the ANSI-16 palette: each
#: name carries its terminal slot number and Textual paints it at every colour tier (the
#: documented CSS spellings `bright_black` etc. do not parse on 8.2.8; `ansi_bright_black` does —
#: measured this pass, and pinned by `tests/test_settings.py`). Offered as the workspace
#: switcher's colour choices. The list is deliberately closed (no free RGB, no hex) and the
#: reason is the §7 SSH rule the whole project runs on: NHSD paints into terminals nobody has
#: seen, an arbitrary RGB value can arrive as unreadable mud on an unknown palette, while these
#: sixteen names resolve to the exact slots that terminal already draws legibly, in its own
#: theme's own colours. `theme.color_system`'s tiers (§6) decide how they arrive; the names
#: never fail to render.
ANSI_16_COLOURS: tuple[str, ...] = (
    "ansi_black", "ansi_red", "ansi_green", "ansi_yellow", "ansi_blue",
    "ansi_magenta", "ansi_cyan", "ansi_white",
    "ansi_bright_black", "ansi_bright_red", "ansi_bright_green", "ansi_bright_yellow",
    "ansi_bright_blue", "ansi_bright_magenta", "ansi_bright_cyan", "ansi_bright_white",
)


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


@dataclass
class WorkspaceSettings:
    """The taskbar's workspace switcher widget (post-P23 enhancement, 2026-12-01).

    The switcher exists because §4's workspace feature was real but invisible: over SSH nobody
    remembered `ctrl+pageup`/`ctrl+pagedown`, and a help line nobody opens is not a manual. One
    entry per workspace, in the bottom-right cluster of the taskbar row, each a click door onto
    exactly the same `WorkspaceScreen.action_switch_workspace` the keyboard's workspace pair
    cycles — one mechanism, never two.

    Colours are *defaults, not constants*, and deliberately carry no contrast validation: the
    user fixes his own combinations. What the schema guarantees is only that every shipped
    default is a legible pair on an unknown ANSI-16 terminal — `ansi_red`/`ansi_white` and
    `ansi_blue`/`ansi_white` for the two default workspaces, `ansi_magenta` and
    `ansi_bright_black` backgrounds (white text) for workspaces three and four, so a box grown
    to four never opens on mud. The values are the closed `ANSI_16_COLOURS` list above (§7's SSH
    rule), never free RGB.

    The current workspace is identifiable without colour by the widget's own mechanism — the
    entry is bracketed — so this section can never paint a state the user cannot read; colour is
    the second signal, not the only one.

    Consumers: `shell/taskbar.py` (entries, colours, visibility) and `shell/workspace.py`
    (the live hand on `config.changed`); `workspace.show_switcher` and all eight colours are
    LIVE, `architecture/development-notes.md` 2026-12-01 records the wiring.
    """

    # Visibility of the whole widget. On by default: the widget *is* the discovery mechanism,
    # and a feature that ships switched off repeats the mistake it was built to fix.
    show_switcher: bool = True
    # Per-workspace background/text colour pairs, ANSI-16 names. Workspaces 3 and 4 keep values
    # even on a 2-workspace desktop — the schema is flat scalars (§6) and a grown count must
    # find its colours ready, not defaulted mid-session.
    ws1_bg: str = "ansi_red"
    ws1_fg: str = "ansi_white"
    ws2_bg: str = "ansi_blue"
    ws2_fg: str = "ansi_white"
    ws3_bg: str = "ansi_magenta"
    ws3_fg: str = "ansi_white"
    ws4_bg: str = "ansi_bright_black"
    ws4_fg: str = "ansi_white"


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
    """Cadence for the P2 system service (§8 update-interval table).

    2026-12-04: the default moved 3.0 → 2.0 for the visual System monitor (§8's own table allows
    "CPU / load | 2–3 s"; the owner asked for ~2 s, and one swept number drives the top panel, the
    System app and the Dashboard alike — no app got a timer of its own). Config-overridable as ever;
    `tests/test_architecture.py`'s pinned interval *names* are untouched, only this default value.
    """

    sample_seconds: float = 2.0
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
    # The widest the Files sidebar tree may become, in cells; the tree reaches it only on a
    # window wide enough to carry it (FILEBAR-1: 35% of the window, capped here).
    tree_width: int = 48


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
    #
    # The default flipped to **False** with §11 Phase B1: a first-time clone (or a rescue boot on
    # someone else's box) must not open with red underlines through every source file it looks
    # at — squiggles are opt-in now, a deliberate on-switch in the Editor category. Existing
    # users who never touched the key move from on-by-default to off-by-default; the CHANGELOG
    # names it, and one enter in Control Panel → Editor → Spelling puts them back.
    spellcheck: bool = False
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
    # The widest the IDE's file tree may become, in cells; the tree reaches it only on a window
    # wide enough to carry it (FILEBAR-1: 35% of the window, capped here).
    tree_width: int = 36


#: §11 Phase B2 (folded Chunk A) bounds, declared before the section because the dataclass
#: defaults ARE these values — the single-source rule `AI_DEFAULT_BASE_URL` states for the URL.
#:
#: `ai.num_predict`: 64..8192. The floor is a real floor — a smaller number truncates even a
#: one-line answer before it lands, so a request below it is a mistake, not a preference. The
#: ceiling is 8× the default: past it, a small local model spends minutes generating noise the
#: review overlay would then show whole (§8: cap the work; MAX_RESPONSE_CHARS still bounds the
#: read). Default 1024 is the Ollama engine default these requests have implicitly carried all
#: along, made explicit so the inline path can bound a replacement-code answer.
AI_NUM_PREDICT_DEFAULT = 1024
AI_NUM_PREDICT_MIN = 64
AI_NUM_PREDICT_MAX = 8192

#: `ai.inline_context_lines`: 0..200 lines either side of a collapsed cursor. 0 means "the cursor
#: line alone" — a legitimate ask; 200 already exceeds what the 4000-character capture cap
#: (`services/ai.py`) lets through in any ordinary file, so the top is the point where the
#: setting stops meaning anything the cap would honour — a bigger number is a typo, and §6 says
#: clamp with a warning, never trust. Default 10 as the B2 brief states.
AI_CONTEXT_LINES_DEFAULT = 10
AI_CONTEXT_LINES_MIN = 0
AI_CONTEXT_LINES_MAX = 200

#: `ai.inline_instruction`: the inline-edit system prompt, shipped as the working sentence the
#: B2 brief measured against 0.8b/2b models: small models return prose and fences unless told
#: not to, and the extraction seam (§0f) assumes exactly that shape. The cap (4000) is wide for
#: a system prompt and narrow against an unbounded blob (§8); the value must be printable text —
#: control characters are refused at validation because this string travels into a request body
#: and a settings `Input` row, neither of which can render them honestly.
AI_INLINE_INSTRUCTION_DEFAULT = (
    "You are a code editor. Return only the replacement code for the supplied text. "
    "No explanations, no markdown fences."
)
AI_INLINE_INSTRUCTION_MAX_CHARS = 4000

#: IDE-AI-1 (docs/ai-integration.md §0m): the two per-mode system prompts the **IDE AI panel**
#: sends. `ai.inline_instruction` is NOT repurposed — the editor keeps it; these are additive
#: fields earned by a new consumer (`apps/ide/view.py`'s panel, through `services/ai.py`'s
#: `plan_chat`/`build_edit` doors), following the section's own documented rule ("those join here
#: additively when they have consumers, exactly as the spelling pair once did",
#: `AiSettings` docstring). Each ships a working default AND has a floor fallback in
#: `services/ai.py` (`IDE_PLAN_INSTRUCTION_FLOOR`/`IDE_BUILD_INSTRUCTION_FLOOR`, the
#: `INLINE_INSTRUCTION_FLOOR` pattern) so a hand-built section that skipped `validate` still
#: sends a real instruction, never an empty one. Same shape rule as the inline prompt: printable,
#: bounded (4000), non-empty — an empty or control-bearing value resets to the shipped sentence.
#: * plan mode is a CHAT about the file (read-only context), so its prompt forbids emitting edits;
#: * build mode returns code to INSERT at the cursor, so its prompt asks for bare insertable text.
AI_IDE_PLAN_INSTRUCTION_DEFAULT = (
    "You are a code assistant in an IDE. Answer the user's question about the supplied file. "
    "The file is read-only context: explain, do not output replacement code or an edit."
)
AI_IDE_BUILD_INSTRUCTION_DEFAULT = (
    "You are a code editor in an IDE. Return only the code to insert at the cursor for the "
    "supplied instruction and plan. No explanations, no markdown fences."
)
AI_IDE_INSTRUCTION_MAX_CHARS = AI_INLINE_INSTRUCTION_MAX_CHARS

#: Chunk AI-1 (docs/ai-integration.md §0j): the two request **dialects** one endpoint can speak.
#: This is not a provider list — still one endpoint, one active model — it is the shape of the
#: wire that endpoint answers on. `ollama` is the shipped default and the reset target (every
#: B1/B2 request this desktop has ever sent), `openai` is the OpenAI-compatible
#: chat-completions shape that vLLM, LM Studio and the hosted APIs all speak. Declared before the
#: section because the dataclass default IS these values (the `AI_DEFAULT_BASE_URL` single-source
#: rule), and `apps/settings/view.py` cycles the row over this same tuple rather than restating
#: the words. Validation is membership, exactly `shell.layout`'s (`_one_of`): a third word is a
#: typo, and the honest degrade is the shipped dialect with one warning line, never a brick.
AI_PROTOCOL_DEFAULT = "ollama"
AI_PROTOCOL_OPENAI = "openai"
AI_PROTOCOLS: tuple[str, ...] = (AI_PROTOCOL_DEFAULT, AI_PROTOCOL_OPENAI)


@dataclass
class AiSettings:
    """One model endpoint, spoken in one of two dialects (§11 Phase B1: docs/ai-integration.md
    §0c; chunk AI-1's second dialect: §0j).

    The consumers are `services/ai.py` (the transport) reached through two UI doors: this panel
    and the editor window's `f9` chat region. Nothing else in the desktop asks an endpoint
    anything, and the section deliberately stops short of the deferred phases: no providers
    list, no per-task model choice, no streaming knob — those join here additively when they
    have consumers, exactly as the spelling pair once did.

    Phase B2 (folded Chunk A, docs/ai-integration.md §0f) added the three knobs the inline-edit
    path and the explicit generation bound need: `num_predict` (read by both request bodies),
    `inline_instruction` and `inline_context_lines` (read by the editor's f5 path per request,
    through the live section — the panel's LIVE tag). All three have consumers the day they
    land; none is a reserve.

    Chunk AI-1 (docs/ai-integration.md §0j) added `protocol`, the second request dialect, and
    turned `api_key` from a reserved shape into a field with a consumer. Still one endpoint, one
    active model, one transport: what changed is which path and which body that endpoint is asked
    through, and whether a bearer token rides with it.

    * **`enabled` defaults False on purpose.** A first-time clone, or a desktop booted just to
      fix something, must not knock on `127.0.0.1:11434` because a feature exists. With it off,
      every door refuses to touch the network before any request is built (`services/ai.py`
      gates there, and `tests/test_ai.py` proves it with an opener that fails the test if
      called). The editor's chat panel still opens while off — it says so in one line instead.
    * **`base_url` is one model-server origin.** `validate` checks *shape* only
      (`http(s)://host[:port]`, credentials refused outright — the desktop is local-first and
      unauthenticated by URL, so a URL that carries a password can only be a mistake or a leak
      vector, §9); whether the host *answers* and whether the named model exists are the
      endpoint's questions, asked per request and degraded with one status line — the §6
      `theme.name` split again. AI-1 left this validator **untouched**: what a second dialect
      changes is the path and the body, never the shape of an origin.
    * **`protocol` names the dialect `base_url` speaks** (chunk AI-1, docs/ai-integration.md §0j):
      `ollama` (the shipped default, `/api/tags` + `/api/chat`) or `openai` (`/v1/models` +
      `/v1/chat/completions`). It is one word selecting one request shape in one transport — not a
      provider list, not a per-task model, not a second HTTP path. `validate` checks membership
      (`_one_of`, the `shell.layout` mechanism verbatim); `services/ai.py` reads it live per
      request, so the row is LIVE.
    * **`model` names one pulled model** (`qwen3.5:4b`, `library/foo:latest`). The panel cycles
      the names the endpoint discovers — `/api/tags` on the Ollama dialect, `/v1/models` on the
      OpenAI one — and is free text when nothing answers: discovered, never hardcoded, the
      dictionaries/themes rule applied to models. Shape is checked here; existence is the
      endpoint's answer.
    * **`api_key` is a bearer token with a consumer since AI-1.** Nullable, persisted, and read by
      exactly one line in `services/ai.py`: on the **`openai` dialect only**, when it is a non-empty
      string, it goes out as `Authorization: Bearer …`. On the `ollama` dialect it is still never
      sent (`tests/test_ai.py` keeps B1's pin that no header leaves when the local endpoint is
      speaking Ollama), and credentials are still never embedded in the URL — the shape validator
      refuses that outright (§9). It is a real panel row now because the knob has a consumer: the
      B1 reservation (`RESERVED_PANEL_FIELDS`) was declared to flip exactly this way. §9's rule
      that config must not store secrets is unchanged and still true of the *default* install:
      writing a key here is the user arming a remote endpoint by hand, the presets doors still
      refuse to carry the pair, and the value is never logged nor echoed into a status line.
    """

    enabled: bool = False
    base_url: str = "http://127.0.0.1:11434"
    # AI-1: which dialect that origin answers on. Read by every `services/ai.py` request.
    protocol: str = AI_PROTOCOL_DEFAULT
    model: str = ""
    api_key: Optional[str] = None
    # §11 Phase B2 (folded Chunk A, docs/ai-integration.md §0f): how many tokens an answer may
    # run. Consumers are both `services/ai.py` doors — the `chat()` body and the `inline_edit()`
    # body each send `options.num_predict` from this key. 1024 is the Ollama default the B1
    # requests have been implicitly getting all along: an explicit number changes nothing for
    # well-behaved answers and bounds chatty ones (§8: cap the work; `truncated` stays honest).
    num_predict: int = AI_NUM_PREDICT_DEFAULT
    # Inline-edit system prompt (§9's narrow exception: this text is *user-authored on purpose*,
    # the one instruction channel the feature owns; the model's answer stays data). Read by
    # `apps/editor/view.py`'s f5 path per request through the live section — the panel row's
    # LIVE tag is that read, not a signal.
    inline_instruction: str = AI_INLINE_INSTRUCTION_DEFAULT
    # Collapsed-cursor context radius: lines taken above and below the cursor when f5 is pressed
    # with no selection. Consumer: the same f5 capture; the 4000-char hard cap lives beside it in
    # `services/ai.py` (`MAX_INLINE_CONTEXT_CHARS`), because the cap is a request bound.
    inline_context_lines: int = AI_CONTEXT_LINES_DEFAULT
    # IDE-AI-1 (docs/ai-integration.md §0m): the IDE panel's two per-mode system prompts. Read by
    # `apps/ide/view.py`'s panel per ask through the live section (the panel rows' LIVE tag), sent
    # by `services/ai.py`'s `plan_chat` (plan mode) and `build_edit` (build mode) doors. Additive
    # fields with consumers the day they land; `ai.inline_instruction` above is NOT repurposed.
    ide_plan_instruction: str = AI_IDE_PLAN_INSTRUCTION_DEFAULT
    ide_build_instruction: str = AI_IDE_BUILD_INSTRUCTION_DEFAULT


#: The one scheme `ai.base_url` accepts, and the reset target when its shape fails. The literal
#: is this section's own default — kept here so `validate` and the section never disagree.
AI_DEFAULT_BASE_URL = AiSettings.base_url  # the dataclass default is the single source

#: `ai.model` shape ceiling: an Ollama model tag (`name:tag`, optional `library/` prefix).
#: 128 characters is generous against any real tag; longer is not a typo, it is not a name.
AI_MODEL_MAX_CHARS = 128

#: `ai.api_key` shape ceiling — a bearer token is single-line ASCII; the bound exists so the
#: field can never become an unbounded blob store (§8), and so one header value stays one line.
AI_API_KEY_MAX_CHARS = 256


@dataclass
class KeymapSettings:
    """Persisted key remaps (C1 of the keybind rethink, 2026-12-08).

    One field, one shape: ``keys.map`` is a plain dict of **action id -> key string** — the
    ids `shell/actions.py` carries (``"close_active"``, ``"open_app('terminal')"`` …). The schema
    validates *shape only*, the settings convention for every structured field: the map must be
    an object and every entry a string-to-string pair, or the bad part is refused with a
    warning (§6: degrade, never brick). The semantic questions — is the id known (the fixed
    safety set carries no id and can never be named), is the key wire-safe on a classic xterm
    (§0's key-wire lessons), do two ids collide — are answered by the keymap consumer: C2 R7
    landed that validation in `shell/keymap.py`, run by `WorkspaceScreen.on_mount` before
    `App.set_keymap`; the palette grouping questions remain C3/C4's chunks.

    *v1 is file-only.* `apps/settings/categories.py` carries the "keys" category as a declared
    placeholder and the field rides the panel's reserved exemption (`RESERVED_PANEL_FIELDS`,
    the `ai.api_key` pattern — the pattern AI-1 later retired for that one field, once it had a
    consumer; `keys.map` still uses it, pinned by `tests/test_settings_app.py`): §10 refuses a row
    for a knob no consumer UI reads yet, so no row is invented. The consumers that DO read it are
    nhsd's validator and Textual: `WorkspaceScreen.on_mount` validates through
    `shell/keymap.load_keymap` and hands the accepted sub-map to `App.set_keymap` once — with
    the default empty dict that pass is a no-op, which was C1's whole behaviour story and still
    is the shipped default's.
    """

    map: dict[str, str] = field(default_factory=dict)


#: `window.sizes` shape bounds (W1, 2026-12-12). A value is a `"COLSxROWS"` string; the ceiling
#: is a TYPO guard, not a limit on real windows — a number past it cannot be an intended size, so
#: the entry is refused rather than trusted, exactly like every other ceiling on this desktop. The
#: window manager does the *real* fitting (§4: `clamp_size` floors the window at the app's own
#: `MINIMUM_SIZE` / the terminal's `min_cols`/`min_rows`, and ceilings it at the desktop area on the
#: next window opened), so "10x5" is valid config that lands clamped up — the schema never clamps
#: to the screen. Key max mirrors an app id's practical ceiling (§3 ids are short tokens).
WINDOW_COLS_MAX = 512
WINDOW_ROWS_MAX = 256
WINDOW_SIZE_KEY_MAX_CHARS = 64


@dataclass
class WindowSettings:
    """Per-application default window sizes (W1, 2026-12-12; the 14th config section).

    One field, one shape: ``window.sizes`` is a plain dict of **app id -> "COLSxROWS"** (e.g.
    ``{"terminal": "100x30"}``), the same flat-mapping convention ``keys.map`` established. An
    empty dict — the shipped default — means *today's behaviour exactly*: every app opens at its
    ``AppSpec.default_size``, falling back to the window manager's ``DEFAULT_SIZE`` when a spec
    declares none (§3, §4). A configured entry raises that default for the *next* window of that
    app; it never re-sizes a window already open, and the window manager's real-world fitting
    (clamp to the screen, floor at the app minimum) still has the last word (§5).

    The schema validates **shape only** — the settings convention for every structured field, and
    §6's split between shape (answered here) and meaning (answered by the consumer). Each value must
    read ``digits x digits`` with both numbers >= 1 and at most ``WINDOW_COLS_MAX`` x
    ``WINDOW_ROWS_MAX``; each key a non-empty ASCII token (letters/digits/``-``/``_``, <= 64 chars).
    A bad entry is refused with a warning that names *that entry*, and the good ones survive (§6:
    degrade, never brick, never silently — the ``keys.map`` entry-drop precedent, one bad line never
    drops the whole map).

    *No membership check happens here*, on purpose (§3, §11 P13's import-cost rule): ``settings.py``
    never imports the registry or the window manager, so it cannot know which app ids are installed
    on this box. An entry whose app id matches nothing is therefore **silently inert** — not a
    warning at open time either. That is deliberate portability, the same reason a preset survives
    crossing machines (§11 P3, solaris -> lesath): a config may legitimately carry sizes for apps
    that exist on another box, and the desktop must not nag about apps it has never heard of.

    v1 is file-only. The Control Panel reserves ``window.sizes`` the way it reserves ``keys.map``
    (`RESERVED_PANEL_FIELDS`): the row machinery cannot paint a mapping honestly (§10), so no dict
    row is invented and the field reaches its consumer (`WindowManager.open_spec`, the one read
    seam) straight from the file — no `config.changed` subscription and no restart are needed,
    because the next window simply reads the map when it opens.
    """

    sizes: dict[str, str] = field(default_factory=dict)


#: BM3 (2026-12-17): the saved-builder vocabulary, spelled here because the validator's closed
#: enumerations belong to the schema, not to the subsystem that reads them — the same split
#: `TERMINAL_MODES`, `LAYOUT_MODES` and `ANSI_16_COLOURS` already draw (§11 P13's import-cost rule:
#: this module is read by the CLI `--version` and must not grow a service import). `tests/test_bashrc.py`
#: and `tests/test_settings.py` pin all three lists against `nhsd/services/bashrc.py`'s live tables, so
#: the duplication cannot drift — the W1/`is_language_token` precedent, applied to a whole grammar.
#: The five ids are the shipped preset table (`bashrc.PRESETS`); BM3 persists OVERRIDES of those five
#: and nothing else (§13 keeps user-named slots parked).
BASHRC_PRESET_IDS: tuple[str, ...] = ("plain", "userhost", "twoline", "color", "slim")

#: The seven builder pairs, in the ONE order a saved value may state them (`;`-joined). The four
#: segment/colour switches are `0|1`; the three colour slots are a name from the list below.
BASHRC_STATE_KEYS: tuple[str, ...] = (
    "userhost", "path", "dollar", "colour",
    "userhost_color", "path_color", "dollar_color",
)
BASHRC_FLAG_KEYS: tuple[str, ...] = BASHRC_STATE_KEYS[:4]

#: The colour slot vocabulary: the literal `default` (no SGR codes at all) plus the classic 16,
#: spelled exactly as `bashrc.ANSI_16` names them — lowercase, `bright white` with its space.
BASHRC_COLOUR_NAMES: tuple[str, ...] = (
    "default", "black", "red", "green", "yellow", "blue", "magenta", "cyan", "white",
    "bright black", "bright red", "bright green", "bright yellow", "bright blue",
    "bright magenta", "bright cyan", "bright white",
)


@dataclass
class BashrcSettings:
    """Saved prompt-builder overrides for the BashRC Manager (BM3, 2026-12-17; the 15th section).

    One field, one shape: ``bashrc.overrides`` is a plain dict of **preset id -> builder state**,
    the same flat-mapping convention ``keys.map`` and ``window.sizes`` established. An empty dict —
    the shipped default — means *today's behaviour exactly*: the app applies the five compiled-in
    presets from `nhsd/services/bashrc.py` untouched. One entry raises that preset for the next
    window that opens; nothing here is ever written to `~/.bashrc` (the file still changes only
    through the app's Apply/Remove/Restore doors, and saving presets writes CONFIG only).

    **The format rule, in full** (owner ruling BM3-b, 2026-12-17 — the authoritative wording; the
    encoder and decoder live in `services/bashrc.py` as `override_state_to_str` /
    `override_state_from_str`, and `tests/test_bashrc.py` pins this schema check and that decoder
    against each other so the two spellings cannot drift):

    * **key** — exactly one of the five shipped preset ids (`BASHRC_PRESET_IDS`: ``plain``,
      ``userhost``, ``twoline``, ``color``, ``slim``). Any other key drops THAT entry with a warning
      naming it ("not a shipped preset id"). There are no user-named slots: custom presets stay
      parked under §13.
    * **value** — seven semicolon-joined pairs, each exactly once, in THIS order::

          userhost=<0|1>;path=<0|1>;dollar=<0|1>;colour=<0|1>;userhost_color=<NAME>;path_color=<NAME>;dollar_color=<NAME>

      where ``<0|1>`` is one ASCII digit and ``<NAME>`` is ``default`` or an exact
      `bashrc.ANSI_16` name (`BASHRC_COLOUR_NAMES` — lowercase, ``bright white`` included). The
      decode is STRICT: a missing pair, a repeated pair, a reordered pair, a flag spelled ``true``,
      a colour spelled ``Bright Green``, an empty segment or a stray ``=`` drops the WHOLE entry
      with a warning naming it. One bad entry never drops the map (the `keys.map` entry-drop rule).

    **A config value can never be a raw PS1 template.** That is the whole safety argument, and it is
    structural rather than a filter: the value holds *builder state*, and the only templates that
    exist are what `builder_template` produces from it. A hostile or mistyped `$(...)` cannot survive
    the strict decode as anything at all — it is not a colour name and not a flag, so the entry is
    dropped before any consumer sees it, and the same template the app previews is the one the
    planner re-checks with `template_is_safe`. Decoded values arrive in exactly the dict shape the
    app's `_builder_state()` produces, so `builder_template(**state)` and `builder_label(**state)`
    regenerate the edited preset byte-for-byte.

    *v1 is file-only and read at mount.* `apps/settings/categories.py` reserves the field the way it
    reserves ``keys.map`` and ``window.sizes`` (`RESERVED_PANEL_FIELDS` — the row machinery cannot
    paint a mapping honestly, §10), and the BashRC Manager window decodes the map when it OPENS.
    A later external edit of `config.json` takes effect on the NEXT open: there is no `config.changed`
    subscription here and no restart tag (§5, owner ruling BM3-d).
    """

    overrides: dict[str, str] = field(default_factory=dict)


@dataclass
class Config:
    terminal: TerminalSettings = field(default_factory=TerminalSettings)
    shell: ShellSettings = field(default_factory=ShellSettings)
    workspace: WorkspaceSettings = field(default_factory=WorkspaceSettings)
    system: SystemSettings = field(default_factory=SystemSettings)
    launcher: LauncherSettings = field(default_factory=LauncherSettings)
    files: FilesSettings = field(default_factory=FilesSettings)
    search: SearchSettings = field(default_factory=SearchSettings)
    notify: NotifySettings = field(default_factory=NotifySettings)
    theme: ThemeSettings = field(default_factory=ThemeSettings)
    editor: EditorSettings = field(default_factory=EditorSettings)
    ide: IdeSettings = field(default_factory=IdeSettings)
    ai: AiSettings = field(default_factory=AiSettings)
    keys: KeymapSettings = field(default_factory=KeymapSettings)
    window: WindowSettings = field(default_factory=WindowSettings)
    bashrc: BashrcSettings = field(default_factory=BashrcSettings)


def default_config() -> Config:
    """Fresh default instance — never a shared mutable."""
    return Config()


# Nested sections the validator knows how to build. A settings block missing from here is reported as
# "not a section", so the list must grow with `Config`.
SECTIONS: tuple[type, ...] = (
    TerminalSettings,
    ShellSettings,
    WorkspaceSettings,
    SystemSettings,
    LauncherSettings,
    FilesSettings,
    SearchSettings,
    NotifySettings,
    ThemeSettings,
    EditorSettings,
    IdeSettings,
    AiSettings,
    KeymapSettings,
    WindowSettings,
    BashrcSettings,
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


#: The pair description each schema mapping field uses in `_build`'s shape warnings, keyed by
#: ``section.key``, as an ``(object-hint, entry-hint)`` pair. The mapping branch is annotation-generic
#: (`_is_str_dict_type`), so `keys.map`, `window.sizes` and BM3's `bashrc.overrides` all flow through
#: it; this keeps each one's message honest about what IT pairs. `keys.map`'s strings are byte-for-byte
#: the test-pinned wording (`tests/test_settings.py`, `tests/test_presets.py`); an unlisted mapping
#: field falls back to the neutral phrasing rather than borrowing `keys.map`'s "action id".
MAPPING_SHAPE_HINTS: dict[str, tuple[str, str]] = {
    "keys.map": ('"action id": "key" entries', '"action id": "key" strings'),
    "window.sizes": ('"app id": "COLSxROWS" entries', '"app id": "COLSxROWS" strings'),
    "bashrc.overrides": (
        '"preset id": "builder-state" entries', '"preset id": "builder-state" strings'),
}


def _build(cls: type, data: dict, prefix: str, warnings: list[str]):
    kwargs: dict[str, object] = {}
    fields_by_name = {f.name: f for f in dataclasses.fields(cls)}
    field_types = {f.name: f.type for f in dataclasses.fields(cls)}
    for key, value in data.items():
        if is_note_key(key):
            continue
        if key not in field_types:
            warnings.append(f"{prefix}{key}: unknown setting (ignored)")
            continue
        expected = field_types[key]
        if _is_str_dict_type(expected):
            # The schema's mapping fields (`keys.map`, W1's `window.sizes`, BM3's `bashrc.overrides`),
            # handled by one generic branch because the shape — an object of string-to-string pairs — is
            # the same. Shape only, per the settings conventions: the value must be an object and every
            # entry a pair of strings; anything else is refused with a named warning and the default
            # stands (§6: degrade, never brick — and never silently, unlike a dropped scalar). The
            # wording names each field's own pair (`MAPPING_SHAPE_HINTS`); what a *well-shaped* map
            # means — known ids for `keys.map`, real apps and a legal size for `window.sizes`, the
            # shipped-pair grammar for `bashrc.overrides` — is the consumer's question, answered at
            # mount, at open and at mount respectively, never here.
            object_hint, entry_hint = MAPPING_SHAPE_HINTS.get(
                f"{prefix}{key}", ('"key": "value" entries', '"key": "value" strings')
            )
            if not isinstance(value, dict):
                warnings.append(
                    f"{prefix}{key}: expected an object of {object_hint} "
                    f"(got {type(value).__name__}); ignored"
                )
                continue
            entries: dict[str, str] = {}
            for map_key, map_value in value.items():
                if isinstance(map_key, str) and isinstance(map_value, str):
                    entries[map_key] = map_value
                else:
                    warnings.append(
                        f"{prefix}{key}: entries must be {entry_hint}; "
                        f"entry {map_key!r} ignored"
                    )
            kwargs[key] = entries
        elif dataclasses.is_dataclass(value) or isinstance(value, dict):
            nested_cls = _resolve_type(expected)
            if nested_cls is None:
                warnings.append(f"{prefix}{key}: not a section (ignored)")
                continue
            kwargs[key] = _build(
                nested_cls, value if isinstance(value, dict) else {}, f"{prefix}{key}.", warnings
            )
        elif value is None and fields_by_name[key].default is None:
            # An explicit JSON `null` on a nullable field IS its default (§11 B1 `ai.api_key`):
            # silence, not a type warning — the shape stays reserved rather than warning every
            # boot. A null on a non-nullable field still falls through to `_coerce`'s refusal.
            continue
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


def _is_str_dict_type(annotation) -> bool:
    """True for the schema's mapping shape, `dict[str, str]` (C1's `keys.map`). Annotations are
    strings under ``from __future__ import annotations``, the same reading `_resolve_type` does;
    nothing else matches, so every existing scalar/section field keeps its current path."""
    name = annotation if isinstance(annotation, str) else getattr(annotation, "__name__", "")
    return name.replace(" ", "") == "dict[str,str]"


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


def validate_pair(
    section: str, key: str, value: Any, *, theme_names: Sequence[str] = ()
) -> tuple[bool, Any, Optional[str]]:
    """The one-pair reject-on-warning rule — the Control Panel's door, shared (§6).

    Factored verbatim out of ``apps/settings/view.py::_validate`` for the P1 presets chunk
    (owner ruling R1: ONE validator, never two — the panel and the presets applier call this
    and nothing else). The candidate goes through ``validate({section: {key: value}})``, the
    same function that guards boot, and a warning naming this key's prefix REFUSES the pair:
    no clamp-and-accept, the default stays. Returns ``(accepted, coerced, reason)``; the
    coerced value is what to store (the validator's normalised form — colours lower-case;
    plain strings VERBATIM: the ``_coerce`` str branch does not strip, so a padded value
    fails its shape gate honestly rather than being trimmed into acceptance), the reason
    is the validator's warning *verbatim*.

    T1 (theme-membership chunk, 2026-12-09) adds an optional MEMBERSHIP door for
    ``theme.name``: when ``theme_names`` is NON-EMPTY and the pair is ``theme.name``, the
    coerced value must be one of the caller's discovered names or the pair is REFUSED — the
    reason names the problem and claims NO substitution, because a refusal keeps the current
    value (T-R1; "using X" wording is the loader's fallback warning, not this door's answer).
    An EMPTY ``theme_names`` SKIPS the membership check (T-R2, degrade-never-brick): shape
    validation still applies, and a broken or missing theme directory must never turn every
    ``theme.name`` pair into a refusal — the loader's own fallback (``services/theme.py``)
    stays the safety net. The list ARRIVES as a parameter and is not discovered here (T-R3):
    this schema module imports no theme service and stays data-free. ``validate(raw)`` — the
    boot path — does not gain this check at all (T-R4): a hand-edited config keeps today's
    warn-and-render-default behaviour; only the two interactive doors pass a list.

    ``section`` must be a ``Config`` field. The presets reader enforces that at parse time
    (R8 — which is what makes C1's tracked string-section ``_coerce`` hole unreachable from
    that side); the guard lives here too so no caller ever ``getattr``-s a section the schema
    does not have. Panel rows come from the schema, so for the panel this check is inert and
    the behaviour is byte-for-byte what ``_validate`` did before the factoring.
    """
    if section not in {f.name for f in dataclasses.fields(Config)}:
        return False, None, f"{section}.{key}: {section} is not a config section"
    candidate, warnings = validate({section: {key: value}})
    prefix = f"{section}.{key}"
    for warning in warnings:
        if warning.startswith(prefix) or f"{prefix}:" in warning or f"{prefix} " in warning:
            return False, None, warning
    coerced = getattr(getattr(candidate, section), key)
    if section == "theme" and key == "name" and theme_names and coerced not in theme_names:
        return False, None, f"theme.name: {coerced!r} is not a known theme"
    return True, coerced, None


#: §11 Phase A relocation: spellcheck settings moved from the (AI-category-era) `ai` section
#: into `editor`, renamed to read in their new context. A file written during the AI-tab window
#: keeps its values — silently reverting a user's setting to the default is a bug, not a
#: migration. The mapping is this table; the behaviour is `_migrate_legacy_spellcheck`. (When
#: §11 Phase B1 revived `ai` as a real section, this migration stayed: legacy spellcheck keys
#: belong to `editor` no matter what else the `ai` block holds.)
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
    _positive(config.system.sample_seconds, "system.sample_seconds", 2.0, config, warnings)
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
    # FILEBAR-1: the sidebar tree's ceiling. 14 is the CSS min-width floor, 64 keeps the table
    # pane at least about half a maximised window.
    _bounded(config.files, "tree_width", 14, 64, 48, warnings)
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
    # Post-P23 enhancement (2026-12-01): the workspace switcher's colours. The list is closed to
    # `ANSI_16_COLOURS` — not because other spellings are invalid CSS, but because an arbitrary
    # colour can arrive unreadable on an SSH terminal nobody has seen (§7's wire rule), while
    # these sixteen names are what that terminal already draws legibly. An unknown name is a
    # typo: warned about and reset to the shipped default for *that* field — never blocked, and
    # no contrast validation of any kind (the user fixes his own pairs; the defaults are what
    # must be readable, the choices are what must be renderable).
    _ws_defaults = WorkspaceSettings()
    for _ws_field in ("ws1_bg", "ws1_fg", "ws2_bg", "ws2_fg", "ws3_bg", "ws3_fg", "ws4_bg", "ws4_fg"):
        if getattr(config.workspace, _ws_field) not in ANSI_16_COLOURS:
            warnings.append(
                f"workspace.{_ws_field} must be an ANSI-16 colour name "
                f"({', '.join(ANSI_16_COLOURS)}); reset to {getattr(_ws_defaults, _ws_field)}"
            )
            setattr(config.workspace, _ws_field, getattr(_ws_defaults, _ws_field))
    # §11 P20: the arrangement a workspace boots in. An unknown word is a typo, and the desktop has
    # to start somewhere honest — P1's free-floating contract — the same way `terminal.mode` resets
    # to the shipped face (§6: degrade, never brick).
    _one_of(config.shell, "layout", LAYOUT_MODES, "shell.layout", warnings)
    # §6: a theme name is only validated to be a non-empty string here — whether it *exists* is the
    # theme service's question, because themes are discovered from files at run time, and an unknown
    # name falls back with a warning rather than rewriting the user's file (§11 P6). The two
    # INTERACTIVE doors (panel, presets) additionally refuse an unknown name when a non-empty
    # discovery list reaches `validate_pair(..., theme_names=...)` — T1, 2026-12-09; this boot-path
    # shape check stays exactly as §6 wrote it (T-R4: hand-edited configs keep the fallback answer).
    if not config.theme.name.strip():
        warnings.append("theme.name must not be empty; reset to nhsd-night")
        config.theme.name = "nhsd-night"
    _one_of(config.theme, "color_system", COLOR_SYSTEM_CHOICES, "theme.color_system", warnings)
    # Control Panel: the editor's own colours. Shape only — a colour *name* resolves (or not) inside
    # the widget that paints it, the same split §6 draws for theme names (§6: degrade, never brick).
    _colour_setting(config.editor, "foreground", "editor.foreground", warnings)
    _colour_setting(config.editor, "background", "editor.background", warnings)
    # FILEBAR-1: the IDE tree's ceiling. 18 is the CSS min-width floor, 64 the same table-pane cap.
    _bounded(config.ide, "tree_width", 18, 64, 36, warnings)
    # §11 Phase A (re-homed with the settings move): the dictionary name is shape-checked only —
    # a dictionary that is not installed is the consumer's degrading question, never a boot
    # failure (§6's `theme.name` split, restated for hunspell files discovered at run time by
    # `services/spellcheck.py`). A bad value resets to "auto" (pick a dictionary that exists),
    # so spellcheck degrades to sensible default behaviour or to no squiggles, never an error.
    _spellcheck_dictionary(config, warnings)
    # §11 Phase B1: the AI endpoint, shape-only like every address-shaped setting. The host
    # answering, and the model existing, are `services/ai.py`'s runtime questions (§6's split);
    # what fails here is syntax a request could never use — including credentials, which B1
    # refuses outright so the "no userinfo ever reaches an error string" rule starts at the door.
    _ai_base_url(config, warnings)
    # Chunk AI-1: the dialect is a closed two-word vocabulary, so it takes the same door
    # `shell.layout`, `terminal.mode` and `theme.color_system` take — `_one_of` warns once with
    # the whole list and resets to `AI_PROTOCOLS[0]`, which IS the section default. A third word
    # ("openAI", "azure", "mistral") is not a provider request, it is a typo for one of the two
    # shapes this desktop knows how to speak.
    _one_of(config.ai, "protocol", AI_PROTOCOLS, "ai.protocol", warnings)
    _ai_model(config, warnings)
    _ai_api_key(config, warnings)
    # §11 Phase B2 (folded Chunk A): the generation bound and the inline-edit pair. The two
    # numbers go through `_bounded` (the same clamp-and-warn door every ceiling on this desktop
    # uses — a boolean or a string where a count belongs is refused upstream by `_coerce`, so
    # what reaches here is an int-shaped value that may simply be out of range). The instruction
    # is the schema's one free-text prompt field: printable, bounded, non-empty — the defaults
    # are the working values, so an invalid edit degrades TO them rather than to nothing.
    _bounded(config.ai, "num_predict", AI_NUM_PREDICT_MIN, AI_NUM_PREDICT_MAX,
             AI_NUM_PREDICT_DEFAULT, warnings)
    _bounded(config.ai, "inline_context_lines", AI_CONTEXT_LINES_MIN, AI_CONTEXT_LINES_MAX,
             AI_CONTEXT_LINES_DEFAULT, warnings)
    _ai_inline_instruction(config, warnings)
    # IDE-AI-1 (docs/ai-integration.md §0m): the two IDE-panel prompts take the SAME shape door as
    # the inline instruction (printable, bounded, non-empty else the shipped default) — a new
    # shared helper, so `_ai_inline_instruction`'s pinned warning strings are not touched and the
    # three sentences cannot drift apart. Each names its own key in its warning line.
    _ai_prompt_field(config, warnings, "ide_plan_instruction",
                     AI_IDE_PLAN_INSTRUCTION_DEFAULT, "ai.ide_plan_instruction")
    _ai_prompt_field(config, warnings, "ide_build_instruction",
                     AI_IDE_BUILD_INSTRUCTION_DEFAULT, "ai.ide_build_instruction")
    # W1: the per-app default sizes. Shape only, and per entry (§6): a bad value or a bad app id is
    # refused with a warning that names THAT entry while the good ones survive — the `keys.map`
    # entry-drop pattern, never the whole map for one typo. Membership is NOT checked here (§3,
    # §11 P13): `settings.py` imports neither the registry nor the window manager, so an entry for an
    # app that does not exist on this box is silently inert, which is exactly what makes a preset
    # portable across machines. The real fitting is `clamp_size`'s, at open (§4).
    _window_sizes(config, warnings)
    # BM3: the saved prompt-builder overrides. Per entry again (§6), but here the schema DOES know the
    # closed vocabulary — the five shipped preset ids and the classic-16 colour names are compiled-in
    # tables declared above (`BASHRC_PRESET_IDS`, `BASHRC_COLOUR_NAMES`), not registry or filesystem
    # state, so membership costs this module nothing and a typo'd id can never reach the app.
    _bashrc_overrides(config, warnings)


def _ai_inline_instruction(config: "Config", warnings: list[str]) -> None:
    """`ai.inline_instruction`: printable bounded text, never empty — else the default.

    The value is a system prompt: it only has to survive being JSON-encoded into a request and
    read back. Controls would corrupt neither the wire (JSON escapes them) nor a row the user can
    edit honestly, so they are refused outright with the shipped sentence — §6's degrade-never-
    brick, the `_ai_model` shape-not-meaning split applied to prose. An empty instruction would
    make small models chat instead of edit, which is the one failure this field exists to
    prevent; resetting to the default is the useful degrade.
    """
    value = config.ai.inline_instruction
    if not isinstance(value, str):  # pragma: no cover - _coerce refused non-strings first
        config.ai.inline_instruction = AI_INLINE_INSTRUCTION_DEFAULT
        return
    text = value.strip()
    if not text:
        warnings.append(
            "ai.inline_instruction must not be empty; reset to the shipped instruction"
        )
        config.ai.inline_instruction = AI_INLINE_INSTRUCTION_DEFAULT
        return
    if len(text) > AI_INLINE_INSTRUCTION_MAX_CHARS or any(ord(char) < 32 for char in text):
        warnings.append(
            "ai.inline_instruction must be printable text of at most "
            f"{AI_INLINE_INSTRUCTION_MAX_CHARS} characters; reset to the shipped instruction"
        )
        config.ai.inline_instruction = AI_INLINE_INSTRUCTION_DEFAULT
        return
    config.ai.inline_instruction = text


def _ai_prompt_field(config: "Config", warnings: list[str], attr: str,
                     default: str, key: str) -> None:
    """IDE-AI-1: the shared shape door for the IDE panel's two per-mode prompts.

    Byte-for-byte the `_ai_inline_instruction` rule (printable, ≤ `AI_IDE_INSTRUCTION_MAX_CHARS`,
    non-empty — else reset to the *shipped* sentence with one warning naming the key), expressed
    once so a third prompt field costs one call, not a third copy that can drift. It reads and
    writes `config.ai.<attr>`; `key` is the display spelling in the warning line (`ai.xxx`). The
    empty/control-bearing reset goes to the shipped default, never to `""` — an empty system
    prompt is the chatty-failure mode both fields exist to prevent (§6: degrade, never brick).
    """
    value = getattr(config.ai, attr)
    if not isinstance(value, str):  # pragma: no cover - _coerce refused non-strings first
        setattr(config.ai, attr, default)
        return
    text = value.strip()
    if not text:
        warnings.append(f"{key} must not be empty; reset to the shipped instruction")
        setattr(config.ai, attr, default)
        return
    if len(text) > AI_IDE_INSTRUCTION_MAX_CHARS or any(ord(char) < 32 for char in text):
        warnings.append(
            f"{key} must be printable text of at most "
            f"{AI_IDE_INSTRUCTION_MAX_CHARS} characters; reset to the shipped instruction"
        )
        setattr(config.ai, attr, default)
        return
    setattr(config.ai, attr, text)


def _ai_base_url(config: "Config", warnings: list[str]) -> None:
    """`ai.base_url`: `http(s)://host[:port]` and nothing else — no path, no query, no userinfo.

    Hand-rolled rather than `urllib.parse` for the same reason `_colour_setting` is: the CLI
    reads this module (`--version`) and the validator stays import-light (§11 P13). A trailing
    slash is tolerated and stripped (the consumer appends `/api/…`); everything beyond the
    origin is refused with a warning and the local-Ollama default, so a malformed URL can never
    reach a request, a log line or a panel sentence (§6: degrade, never brick).
    """
    text = (config.ai.base_url or "").strip().rstrip("/")
    scheme, sep, rest = text.partition("://")
    host = ""
    port = ""
    ok = False
    if sep and scheme.lower() in ("http", "https") and rest:
        rest = rest.split("?", 1)[0].split("#", 1)[0]
        if "@" not in rest:  # userinfo: B1 is local and unauthenticated (§9), refuse it
            authority, slash, path = rest.partition("/")
            if not path and authority:
                if authority.startswith("["):  # IPv6 literal: [::1] or [::1]:port
                    close = authority.find("]")
                    if close != -1 and (
                        close == len(authority) - 1 or authority[close + 1] == ":"
                    ):
                        host = authority[: close + 1]
                        port = authority[close + 2:]
                elif ":" in authority:
                    host, _colon, port = authority.rpartition(":")
                else:
                    host = authority
                ok = bool(host) and _host_shape_ok(host) and _port_shape_ok(port)
    if ok:
        config.ai.base_url = f"{scheme.lower()}://{host.lower()}" + (f":{port}" if port else "")
        return
    warnings.append(
        "ai.base_url must be http(s)://host[:port] without credentials; "
        f"reset to {AI_DEFAULT_BASE_URL}"
    )
    config.ai.base_url = AI_DEFAULT_BASE_URL


def _host_shape_ok(host: str) -> bool:
    """ASCII hostname or IPv6 literal: letters, digits and `. _ - : [ ]` only."""
    if not host or len(host) > 128 or not host.isascii():
        return False
    return all(char.isalnum() or char in ".-_:[]" for char in host)


def _port_shape_ok(port: str) -> bool:
    return not port or (port.isascii() and port.isdigit() and 1 <= int(port) <= 65535)


def _ai_model(config: "Config", warnings: list[str]) -> None:
    """`ai.model`: one Ollama-style tag, or empty (= unset). Shape only.

    `qwen3.5:4b`, `library/foo:latest` are the shape: ASCII, no whitespace, one word's worth of
    characters. Whether such a name resolves on the endpoint is the service's runtime question,
    answered with the panel's one-line "model missing" note (§6's dictionary/theme split again).
    """
    value = config.ai.model
    if not isinstance(value, str):  # pragma: no cover - _coerce refused non-strings first
        config.ai.model = ""
        return
    text = value.strip()
    if not text:
        config.ai.model = ""
        return
    if (
        len(text) <= AI_MODEL_MAX_CHARS
        and text.isascii()
        and all(char.isalnum() or char in "._:-/" for char in text)
    ):
        config.ai.model = text
        return
    warnings.append(
        "ai.model must be a model tag like qwen3.5:4b (or empty); "
        "reset (pick it in Control Panel ▸ AI)"
    )
    config.ai.model = ""


def _ai_api_key(config: "Config", warnings: list[str]) -> None:
    """The token's shape: single-line ASCII of bounded length, or None (no auth sent).

    Since chunk AI-1 the value HAS a consumer — `services/ai.py` sends it as a bearer token on the
    `openai` dialect only — but this door is still not it: the bound exists so the field can never
    become an unbounded blob store (§8), and a multi-line or non-ASCII string could not survive
    being a single header value anyway. Empty-after-strip collapses to None so a user who clears
    the row stops sending a header rather than sending an empty one.
    """
    value = config.ai.api_key
    if value is None:
        return
    if not isinstance(value, str):  # pragma: no cover - _coerce refused non-strings first
        config.ai.api_key = None
        return
    text = value.strip()
    if not text:
        config.ai.api_key = None
        return
    if len(text) > AI_API_KEY_MAX_CHARS or not text.isascii() or any(
        char.isspace() for char in text
    ):
        warnings.append(
            "ai.api_key must be a single-line ASCII string of at most "
            f"{AI_API_KEY_MAX_CHARS} characters; reset (unused until a later phase)"
        )
        config.ai.api_key = None
    else:
        config.ai.api_key = text


def _window_sizes(config: "Config", warnings: list[str]) -> None:
    """`window.sizes`: drop the entries that fail shape, keep the ones that pass — by name.

    The map's *structure* (an object of string-to-string pairs) was already enforced upstream by
    `_build`'s generic mapping branch, so every key and value here is a `str`; this is the finer
    shape: a legal app id and a `"COLSxROWS"` value within the typo ceiling. Each refused entry names
    itself in its own warning (§6: degrade, never brick, never silently) while good entries survive —
    the `_ai_model` style applied entry-by-entry like `keys.map`. No membership test: whether an app
    id exists is the window manager's question at open (§3), and an unknown one is simply inert, which
    is what lets a config carry sizes for apps installed on a different box (§11 P3's cross-machine
    preset). The real floor/ceiling is `clamp_size`'s, applied to the next window, not here.
    """
    sizes = config.window.sizes
    if not sizes:
        return
    kept: dict[str, str] = {}
    for app_id, size in sizes.items():
        if not _window_app_id_ok(app_id):
            warnings.append(
                f"window.sizes: app id {app_id!r} must be ASCII letters, digits, '-' or '_' "
                f"(1-{WINDOW_SIZE_KEY_MAX_CHARS} chars); entry ignored"
            )
            continue
        if not _window_size_ok(size):
            warnings.append(
                f"window.sizes: size {size!r} for {app_id!r} must be COLSxROWS of at least 1x1 and "
                f"at most {WINDOW_COLS_MAX}x{WINDOW_ROWS_MAX} (e.g. 100x30); entry ignored"
            )
            continue
        kept[app_id] = size
    config.window.sizes = kept


def _window_app_id_ok(app_id: str) -> bool:
    """An app id is a non-empty ASCII token of letters, digits, ``-`` or ``_`` (like a registry id)."""
    if not app_id or len(app_id) > WINDOW_SIZE_KEY_MAX_CHARS or not app_id.isascii():
        return False
    return all(char.isalnum() or char in "-_" for char in app_id)


def _window_size_ok(size: str) -> bool:
    """``digits x digits`` (lowercase), each side ASCII digits within the typo ceiling, none zero.

    Hand-rolled, not a regex, for the same reason `_ai_base_url` and `_colour_setting` are: this
    module is read by the CLI (`--version`) and stays import-light (§11 P13). `.isdigit()` alone is
    not enough — it is True for non-ASCII and superscript digits `int()` then refuses — so each side
    is checked ASCII-first before the value bound.
    """
    cols_text, sep, rows_text = size.partition("x")
    if not sep or not cols_text or not rows_text:
        return False
    if not (cols_text.isascii() and cols_text.isdigit() and rows_text.isascii() and rows_text.isdigit()):
        return False
    cols, rows = int(cols_text), int(rows_text)
    return 1 <= cols <= WINDOW_COLS_MAX and 1 <= rows <= WINDOW_ROWS_MAX


def _bashrc_overrides(config: "Config", warnings: list[str]) -> None:
    """`bashrc.overrides`: drop the entries that fail the builder-state grammar, keep the rest — by name.

    The map's *structure* (an object of string-to-string pairs) was already enforced upstream by
    `_build`'s generic mapping branch, so every key and value here is a `str`; this is the finer shape,
    exactly the `_window_sizes` entry-drop pattern: a key must be one of the five shipped preset ids
    and a value must be the seven builder pairs in order (`BASHRC_STATE_KEYS`), each flag `0|1` and each
    colour slot `default` or an exact classic-16 name. Each refused entry names itself in its own
    warning (§6: degrade, never brick, never silently) while good entries survive — one typo never
    drops the map.

    What a *surviving* entry means is the consumer's question, and the consumer is this repo's own
    service: `apps/bashrc/view.py` decodes the map at mount through `bashrc.override_state_from_str`
    and regenerates the preset with `builder_template`/`builder_label`. The grammar is spelled twice on
    purpose — the schema must not import a service (§11 P13's import-cost rule, the same split
    `_spellcheck_dictionary` draws against `services/spellcheck.py::is_language_token`) — and
    `tests/test_bashrc.py` pins the two spellings accept and refuse the SAME strings, so they cannot
    drift. A config value is never a PS1 template, so nothing a user hand-writes can carry an
    executable shape past this door.
    """
    overrides = config.bashrc.overrides
    if not overrides:
        return
    kept: dict[str, str] = {}
    for preset_id, state in overrides.items():
        if preset_id not in BASHRC_PRESET_IDS:
            warnings.append(
                f"bashrc.overrides: preset id {preset_id!r} is not a shipped preset id "
                f"({', '.join(BASHRC_PRESET_IDS)}); entry ignored"
            )
            continue
        if not _bashrc_state_ok(state):
            warnings.append(
                f"bashrc.overrides: state {state!r} for {preset_id!r} must be the seven builder pairs "
                f"{_bashrc_state_example()}; entry ignored"
            )
            continue
        kept[preset_id] = state
    config.bashrc.overrides = kept


def _bashrc_state_ok(state: str) -> bool:
    """The strict decode: seven `key=value` pairs, each once, in `BASHRC_STATE_KEYS` order.

    Hand-rolled, not a regex, for the same reason `_window_size_ok` is (§11 P13: this module is read
    by the CLI). Every deviation refuses the WHOLE entry, as owner ruling BM3-b requires: a missing,
    repeated or reordered pair, a flag spelled `true`/`yes`/`2`, a colour spelled `Bright Green` or
    `ansi_green`, an empty segment, a stray `=`, or leading/trailing whitespace. Colour names are
    compared against the closed table verbatim — `bright white` carries its space and must keep it.
    """
    if not state:
        return False
    parts = state.split(";")
    if len(parts) != len(BASHRC_STATE_KEYS):
        return False
    for part, key in zip(parts, BASHRC_STATE_KEYS):
        name, sep, value = part.partition("=")
        if not sep or name != key:
            return False
        if key in BASHRC_FLAG_KEYS:
            if value not in ("0", "1"):
                return False
        elif value not in BASHRC_COLOUR_NAMES:
            return False
    return True


def _bashrc_state_example() -> str:
    """The shape sentence both BM3 warnings quote: the pairs, in order, with their value words."""
    halves = [f"{key}=<0|1>" for key in BASHRC_FLAG_KEYS]
    halves += [f"{key}=<name>" for key in BASHRC_STATE_KEYS[len(BASHRC_FLAG_KEYS):]]
    return "(e.g. " + ";".join(halves) + ")"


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
