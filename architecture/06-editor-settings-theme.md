# Editor, settings, theming (Phase P6)

> Verbatim split of `../architecture.md` — the original document, preserved unchanged and
> authoritative. This file copies: §6 "Configuration" (including theming), the §11 "P6"
> roadmap entry, and the §0 "P6 implementation addendum".
> "§n" references point to numbered sections of the original; see `README.md` for the map.

## 6. Configuration

### Locations (stdlib XDG resolver in `util/paths.py`)

Declared dependencies are `textual` + `rich` only (§10), so XDG paths come from `os.environ` + `pathlib`
rather than `platformdirs`. That is the whole resolver, per the desktop-entry spec — about 20 lines, and worth
owning given persistence is already stdlib `json`:

| Purpose | Rule | Resolves to here |
|---|---|---|
| User config | `$XDG_CONFIG_HOME` else `~/.config`, + `/nhsd` | `~/.config/nhsd/config.json` |
| System drop-in | `$XDG_CONFIG_DIRS` split on `:`, else `/etc/xdg`, + `/nhsd` each | `/etc/xdg/nhsd` (**not** `/etc/nhsd`) |
| App state / session | `$XDG_STATE_HOME` else `~/.local/state`, + `/nhsd` | `~/.local/state/nhsd/session.json` |
| Cache (indexes, logs) | `$XDG_CACHE_HOME` else `~/.cache`, + `/nhsd` | `~/.cache/nhsd/logs/nhsd.log` |
| Trash / persistent data | `$XDG_DATA_HOME` else `~/.local/share`, + `/nhsd` | `~/.local/share/nhsd` |

Resolver rules that are the actual footgun, and what its tests must cover: a value that is set but **relative**
(or empty) is invalid per spec — ignore it and fall back to the default rather than producing a path relative to
cwd; an unset `$HOME` needs a defined answer (fall back to `pwd.getpwuid(os.getuid()).pw_dir`) because cron and
some SSH-exec paths run without it; create dirs with `mode=0o700` for state and `0o755` for config, and never
follow a symlinked root without a warning (§9).

`platformdirs` is deliberately **not** a dependency here (it was, before the two-package stack was fixed in
§10/§14). If the resolver above starts needing more special cases than it saves, re-adding it is a legitimate
one-line decision — recorded in §10 E as a justified addition, not something to slip in.

Three roots, three meanings (decided; do not collapse them):

- `~/.config/nhsd` — user **preferences**. Worth keeping, small and predictable, editable in a pinch.
- `~/.local/state/nhsd` — transient **desktop state** (open windows, geometry, per-app state). Safe to delete
  to recover from a broken session; this is exactly why it must not live in the config dir.
- `~/.cache/nhsd` — **disposable**. Wiping it must never lose user data. Logs live here. `~/.local/share/nhsd`
  is separate again because it holds the trash, which is not disposable.

### Format: JSON for both config and session (decided)

`config.json` and `session.json` are both JSON, using stdlib `json`. Consequences worth naming:

- **Zero dependencies for persistence.** Read *and* write come from stdlib `json`, which is what lets the
  declared runtime set stay at **two packages: `textual`, `rich`** (§10). `PyYAML` may exist on the host but
  **no module may import it** — it is not installed in the venv, and a grep-based test should enforce that
  nothing imports `yaml`, so this choice is not silently reversed by a later model.
- **The cost is no comments.** JSON tolerates neither `#` nor trailing commas, so a hand-edited config cannot
  carry notes. Three mitigations, all cheap:
  1. **The settings app (P6) is the primary editor** — hand editing is a fallback for a rescue over SSH, not
     the design driver. Because defaults are invisible in a comment-free file, the effective configuration must
     be discoverable *in-app* (settings app shows default vs override per key).
  2. **Keys beginning with `_` are ignored by the validator**, giving users a legal place to write notes
     (`"_note": "battery saver off, see issue #3"`). Document this one line in the README; do not build a
     comment mechanism beyond it.
  3. Write with `indent=2`, `sort_keys=True`, `ensure_ascii=False`, `allow_nan=False`, and a trailing newline,
     so the file is diffable, stable across saves, and never emits the `NaN`/`Infinity` that Python's writer
     allows but JSON forbids.
- **Keep the shape shallow** (≤2 nesting levels, no arrays of objects in config) for the same reason one avoids
  deep YAML: a file edited under pressure over a flaky link must stay legible. Arrays only for enumerations of
  scalars (watched paths, disabled apps).
- **Never fail on a bad config file.** `config.py` reads with a size cap, catches `json.JSONDecodeError`,
  reports the path plus `e.lineno`/`e.colno` through a notification and the log, then **starts with defaults**.
  On a headless SBC the desktop is often the only UI, and bricking it on a stray comma is unrecoverable.

### Layering and round-trip rules

```
dataclass defaults (in code, settings.py)
   <- site_config_path drop-in (e.g. /etc/xdg/nhsd/config.json)   (system admin, optional)
      <- ~/.config/nhsd/config.json                                (user)
         <- --config PATH                                          (replaces the user layer, not merged)
```

- `Config` is a tree of dataclasses with typed defaults; `settings.py` is the single source of default truth.
- Merge = recursive dict merge on `asdict(defaults)`, user wins. Then validate into dataclasses and **reject
  unknown keys with a warning, not a crash** (forward compatibility matters when the SBC is headless and a bad
  config locks you out of the only UI).
- **Save only explicit overrides.** Write back only keys whose value differs from the default, so the user's
  file stays readable and upgrades do not accumulate stale settings.
- **Atomic write**: `tempfile.NamedTemporaryFile(dir=<same dir>)` + flush + `os.replace`. Never truncate in
  place — a power cut on an SBC mid-write is a realistic failure mode.
- Settings app edits live values and calls `config.save()`; every consumer subscribes to `config.changed`.
- `theme`, `workspaces`, `refresh` intervals, `animations` level, `mouse_enabled`, `terminal.*` are the
  config surface that actually matters; resist adding knobs without a consumer.

### Theming

- Represent themes as `textual.theme.Theme` objects built from a colour set; register via
  `App.register_theme`; ship user themes as files under `themes/` discovered by the theme service. Theme files
  are **JSON too** (same persistence decision, one parser, no second format in the codebase); a theme file is
  just a flat map of the semantic colour names below.
- **Capability-aware colour.** With `TERM=xterm` at 8 colours and `COLORTERM` unset, a truecolour-only palette
  will look broken. `theme.py` must read the detected colour system (Textual's `COLOR_SYSTEM='auto'`,
  `Theme.to_color_system()`) and provide a downgrade path: define every theme as (a) a set of semantic names
  — `bg`, `panel`, `accent`, `muted`, `danger` — and (b) per-capability values. UI code references semantic
  names through CSS variables (`App.get_css_variables()`), never raw hex. That single rule makes 8-colour,
  256-colour and truecolour look correct from one codebase.

- **Delivered 2026-10-07 (P6), concretely.** A theme file is flat JSON: `name`, `dark`, a `colors` map and an
  `ansi` map over Textual's own role names (`primary, secondary, accent, success, warning, error, foreground,
  background, surface, panel, boost`) plus an optional `variables` passthrough — the repo's CSS already reads
  those through `$variables`, so the role vocabulary is §6's rule with *zero* invented names, and semantic
  roles like "muted"/"selection" are served through `variables` (`foreground-muted`,
  `input-selection-background`) rather than a second table. Built-ins are `nhsd/themes/*.json`; user themes
  are `~/.config/nhsd/themes/*.json` and win by name. `theme.py` answers capability from Rich's detection
  (`TERM` + `COLORTERM`, never `TERM` alone; `theme.color_system` can force any tier) and builds the ANSI
  `Theme(ansi=True)` variant below 256 colours from the file's own `ansi` map — the downgrade is an explicit
  table per theme, not Rich's nearest-hue guess, and it also guarantees no raw RGB escapes reach a terminal
  that only claims 256. A malformed theme file is skipped with a warning; an unknown configured name falls
  back to `nhsd-night` with one (§6's never-brick-the-only-UI rule, applied to themes). Live switching is
  `config.changed` → shell re-registers and `app.theme = name` — widgets poll nothing and services build no
  widgets; §0's P6 addendum records the ansi-theme variable requirement (missing them dies at CSS parse).

*Roadmap entry — original §11:*

**P6 — Editor + settings + theming**
Objective: text editing and user-visible configuration.
Components: `apps/editor` over `TextArea` (open/save, dirty flag, atomic save, no tree-sitter), `apps/settings`
driven by the config schema with live apply, `services/theme.py` with the 8-colour downgrade and semantic
colour names, themes-as-files discovery.
Deps: none new. (Only add `tree-sitter` if highlighting provably fails.)
Gate: editing a 5 MB file does not block the loop; unsaved-changes prompt on close; a theme looks correct at
`TERM=xterm` **and** `xterm-256color` (test both by driving `TERM` in the harness); settings changes persist
across restart and hot-apply without restart.

> **P6 delivered 2026-10-07.** Every gate item has a test *and* was re-run over a real pty at both required
> `TERM`s (§0's P6 addendum records the measurements; the CHANGELOG entry carries the phase narrative).
> Suite: **649 → 730 tests**, dependencies unchanged (`textual==8.2.8`, `rich==15.0.0` — themes are stdlib
> `json`, and `tree-sitter` was not needed: everything the gate asks lives in `TextArea`).
> What shipped: `apps/editor` (`TextArea` + the two-cache 8.2.8 adapter; chunked 5 MB-safe feed; atomic
> `save_document`; the `close_requested()` hook on the shell's single close path; a `ChoiceScreen` grown
> from the existing dialog family — Save / Don't Save / Cancel); `apps/settings` (rows generated from the
> `Config` dataclasses, validated by `settings.validate()`, persisted only through `ConfigService.save()`;
> a live/new-window/restart tag per row naming its consumer); `services/theme.py` (themes as flat JSON
> files of semantic colour names — Textual's own role vocabulary — with an explicit per-theme ANSI map as
> the 8-colour downgrade, Rich-based capability detection behind `theme.color_system` overrides, user-dir
> precedence, and skip-with-warning for anything malformed); `nhsd/themes/*.json` built-ins; a `theme`
> section in the schema; `ConfigService.changed` (the §5/§6 Signal) with the shell re-arming clock,
> sweep and theme on it; `DesktopContext` grew `config_service` and `theme` (§3's fields, not a new
> pattern); registry lines for `editor`/`settings` with `ctrl+l`/`ctrl+g` (and the editor's `ctrl+w` priority reclaim of the WM close key — §0 addendum).
> Deliberate non-scope, all of it belonging to later phases or to §13: no tree-sitter/LSP/highlighting
> beyond what `TextArea` gives plain documents; no editor tabs, split views, search/replace or go-to-line
> (the §13 "editor ambitions" list survives); no second dialog/notify/config framework anywhere; no
> session save on quit behind a dirty editor (P7 owns "what survives quitting" and took the hand-off
> in §11 P7: the veto + the session file; the per-window guard remains the P6 contract); no clipboard;
> no file-manager→editor "open with" wiring (out of P6's three areas);
> and 5b-lite (the embedded line-mode terminal) was pulled forward into P7 by §11's "no obvious way
> back" problem — the full 5b VT screen model still waits, exactly as §11 always said it would. Known limits worth the
> read: pathologically long single lines stay slow to edit (8.2.8 cursor math is O(line) — `Terminal`→vim
> is the answer), undo granularity is the `TextArea`'s own, and the panel's show-* toggles plus the
> history bound are restart settings — the settings app says so per row.

### P6 implementation addendum (verified in `.venv` against real input, 2026-10-07)

Facts P6 measured against textual 8.2.8 / rich 15.0.0 in the project `.venv`, on the §11 P6 gate file
(5 MB of 16-byte lines — 314,573 lines, the shape that punishes per-line recomputation hardest), or on a
real pty at both required `TERM`s. They changed how the phase was built, so they are recorded in full.

- **`TextArea.load_text` on the gate file costs 3.14 s on the event loop with `soft_wrap=False` (8.07 s
  with wrapping on)** — one O(document) build call. The editor therefore never loads a real file through
  it: the read runs in `asyncio.to_thread` (`FileService.read_document`), and the buffer is *fed* in
  128 KB `insert` hops with `await asyncio.sleep(0)` between them, so the loop paints, takes keys and
  runs timers the whole way. Measured: open ends in ~2.4 s with p95 loop reaction a few ms and no single
  hop over Textual's own 500 ms `SLOW_THRESHOLD`; at 256 KB hops the periodic spikes reached ~490 ms,
  which is why the hop is smaller. `load_text("")` is still used — to clear an empty or stale buffer,
  which is where it is cheap.
- **Two of 8.2.8's hot paths are O(document) per keystroke** (each measured): `WrappedDocument.height`
  is a full re-sum of per-line wrap offsets and `TextArea._render_line` consults it *for every rendered
  line* (≈22× per frame — ~0.9 s/key on the gate file), and `DocumentBase.get_size` re-scans the widest
  line through every `expandtabs` on each `_refresh_size` (~0.26 s/key). The phase's permitted "very
  small adapter" caches exactly those two (height recomputed once per change; widths in an incremental
  multiset updated by the rows an edit actually touches), installed by `__class__` upgrade after
  `_set_document` with exact-type guards so a future Textual that fixes the paths makes the adapter a
  silent no-op. With the adapter: 0.13–0.26 s per key on the gate file, and the caches are pinned equal
  to Textual's own formulas after a scripted edit sequence (type/newline/multi-line/delete/undo).
- **A pathologically long single line is the framework's floor, not ours.** A 5 MB *one-line* file costs
  8.4 s to feed and ~0.5–0.7 s per keystroke even with both caches: 8.2.8's `location_to_offset`/
  `wrap_range` do O(line-length) cursor and tab-width math per change on a huge line, and no caching at
  our layer fixes that without reimplementing the document model — the "custom text editor widget" the
  phase forbids. Recorded as a known limit; `Terminal`→vim is the honest answer for minified blobs.
- **`Trailing newline` and CRLF survived a round trip through the feed.** `Document` text always ends
  without a phantom newline split, and `load_text("a\nb\n")` round-trips exactly; the chunked feed
  preserves the trailing newline too (the empty final line survives `insert`). CRLF is the feed's one
  text rewrite: `Document` only adopts `\r\n` as its *newline* when constructed with the whole text, so
  the view normalises `\r\n`→`\n` on load, remembers the file was CRLF, and restores it on save —
  round-trip asserted byte-exact.
- **`TextArea` consumes printables and *does not* bind `ctrl+end`.** Editor chords must be ctrl/alt
  combos (an `s`/`o` binding would never fire — the text area eats the letter), and the tests pressed
  `ctrl+end` until the real binding table (`end`, `ctrl+e`) said otherwise (§0 P2's key-name lesson
  again). `ctrl+s`/`ctrl+o`/`ctrl+shift+s` are unbound by the TextArea and bubble from the focused
  text area up to the view's bindings — verified against the running app, not assumed from the docs.
- **Bindings are collected from the *class* `__dict__`.** `ChoiceScreen` first set `self.BINDINGS` per
  instance (dynamic keys per option): Textual never saw them, and the dialog answered nothing — tests
  "passed" around the dead dialog for a while. The fix is ConfirmScreen's pattern: a static class
  binding set (digits/enter/escape) plus an `on_key` for per-option letters. `test_architecture.py` now
  also forbids shadowing `Widget._name`, which bit the same way (`EditorView._name()` → compose-time
  `NoneType is not callable`, because `Widget._name` is an internal attribute, not a method slot).
- **Signal-ordering races are real on the load path.** `load_text`/`insert` post `Changed` messages like
  user edits do; flipping a "loading" flag in a `finally` let a queued `Changed` re-mark a freshly
  opened file dirty (and the inverse lost real edits). The settle runs through `area.call_later`, which
  lands in the *text area's own queue* — behind every `Changed` already posted — and only then clears
  the flag and the history. Opening is asserted idempotent-clean by the tests that found this.
- **`IsolatedAsyncioTestCase` runs its loop with asyncio *debug mode* on** (3.13; measured: the same
  keystroke flows cost ~8× more with the task tracing active — 1.5–2.1 s vs 0.15–0.2 s). The timing
  gate therefore calls `loop.set_debug(False)` for its measured phases: the assertion is about the
  product's loop, and production never runs traced. Slow-callback logging keeps `SLOW_THRESHOLD` as its
  threshold so a genuine stall would still print.
- **Colour capability detection and the ANSI floor.** `Console(force_terminal=True, _environ=env)`
  answers `standard` for `TERM=xterm`, `256` for `xterm-256color`, `truecolor` only with
  `COLORTERM=truecolor`, and `None` (→ `standard`) for anything unknown — the same instrument `--version`
  prints. `Theme(ansi=True)` requires the *variables* Textual's own stylesheets reference in ansi mode
  (`ansi-background`, `ansi-foreground`, cursor/selection names — the set `BUILTIN_THEMES["ansi-dark"]`
  carries); a theme that ships `ansi=True` without them dies at CSS resolution with
  `UnresolvedVariableError` (measured). The theme service merges those defaults into every downgraded
  build, and the pty run asserts no `38;2;`/`48;2;` sequence ever appears at `TERM=xterm` *or* at
  `TERM=xterm-256color` (claimed-256 terminals get cube-safe colours, not raw RGB — §6's warning).
- **The config service must own the *live* Config object.** The first live-theme test wrote `{}`:
  `ConfigService.save()` diffs `self.loaded.config`, so a screen-constructed fallback service saving its
  own untouched default while the desktop ran a different `Config` persisted nothing. The fallback now
  adopts the screen's config (`LoadedConfig(config=...)`) — one source of truth (§6), and the launch
  path already shared `main()`'s loaded object.
- **8.2.8 ListView trivia (the P5 list keeps growing):** there is no `move_cursor` (the `index`
  *reactive* is the cursor), no `get_child_at` on any container (index `list(children)`), and the
  cursor lands on the first *enabled* row at mount — disabled group headers are skipped, which the
  settings list leans on for its §6 section grouping.
- **Key names that `Pilot.press` blesses and a real terminal never sends.** `ctrl+comma` is only a
  *kitty-keyboard-protocol* name — plain xterm encodes Ctrl+comma as byte 0x1C, which textual calls
  `ctrl+backslash` — and Ctrl+Shift+<letter> has no classic byte at all (it arrives as the bare
  Ctrl+letter). `pilot.press("ctrl+comma")` passes every headless test while the binding is dead on
  hardware, and `ctrl+b` is tmux's prefix (§7: the launch script wraps nhsd in tmux). Both app keys
  moved to classic, round-trip-verified control bytes: `ctrl+l` editor, `ctrl+g` settings, `ctrl+j`
  save-as (with `ctrl+shift+s` kept alongside for kitty clients). The pty harness is what caught this
  — the headless suite had blessed all three keys. Recorded per §7's "check the key table rather
  than assume muscle memory": when adding a binding, ask what byte the terminal actually sends.
- **`ctrl+w` is the `TextArea`'s cut-word-left chord, so the WM's close key died inside the editor**
  — on a real pty. Headless tests had missed it for the same reason they miss every nearest-wins
  subtlety: they call `close_window`/`close_active` directly. The first fix tried an `alt+w`
  alternative — which the pty *also* rejected: classic `ESC`+letter arrives as the plain letter on
  this stack (verified with a key-name probe), so §7's "alternative binding" needs to be a binding
  the wire can actually express. What works is a **priority** binding on `EditorView` itself: 8.2.8
  resolves priority bindings ahead of the focused child's normal ones (the same mechanism
  `PromptScreen`'s esc-cancel depends on), so `ctrl+w` closes, printables still type, and the close
  runs the one path (§1). Pinned by `test_ctrl_w_closes_the_editor_not_cuts_a_word` and by pty
  check 49. The general rule for later phases: *a binding claimed by a focused child is only
  reclaimed with priority*, and *test keys over a pty, because `pilot.press` speaks to the resolver,
  not to the wire*.
- **Real-pty gate, re-run in P6**: 45 → 58 checks across three fresh desktops. At `TERM=xterm`: the
  editor really opens a file typed through `PromptScreen` into the window, the dirty marker paints,
  `ctrl+s` lands bytes on disk, `ctrl+w` raises Save/Don't Save/Cancel (the priority reclaim in action), Cancel keeps the window alive
  and the desktop taking keys, Don't Save writes nothing, the 5 MB file loads (waited on its
  five-digit line count — the bare word "lines" matches the *pre-load* status, a false pass this
  harness caught in its own checks) and the *clean* buffer closes with no dialog, and no truecolour
  escape appears anywhere in the session's output. Settings navigation seeks rows by the labels on
  screen rather than computed indexes (the index arithmetic toggled the row *below* the target once,
  off by one, and the screen does not lie). At
  `TERM=xterm-256color`: the settings list reports `256`, toggling `shell.show_clock` writes only the
  override through the service, the theme row cycles live, and — the gate's restart clause, run as an
  actual restart — the third boot comes up with no clock drawn and quits 0. Terminal restored at every
  boundary, no fd/thread growth, no zombies.
- **§2's `themes/` line lands inside the package.** Built-in themes are `nhsd/themes/*.json` (a package
  directory so `include = ["nhsd*"]` + `package-data` carry them), and *user* themes are
  `~/.config/nhsd/themes/*.json` — the repo tree stays free of user data (§2's version-control rule), so
  the sketch's top-level `themes/` would have been exactly the local config copy §2 forbids.

