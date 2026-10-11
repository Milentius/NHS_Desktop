# P16 — `.desktop` application discovery *(delivered)*

> **Status: delivered (2026-10-11).** Was "proposed (2026-10-08)" — the phase plan below is kept
> as written (§11/§0 discipline), with the delivered note and the implementation addendum
> appended. See `CHANGELOG.md` for the summary line and the addendum for the record. `§n`
> references point to the original document, kept outside the repo at `~/projects/architecture.md`;
> see `README.md`.
>
> **Verification (2026-10-11):** the headless suite is green at **1294 tests** (the 1206-test
> pre-phase baseline plus 88 P16 cases); the full architecture/security suite (46) is unchanged
> and green, and the standing exec-safety test was neither weakened nor edited. A real-PTY run booted `python -m nhsd` against a fixture
> `XDG_DATA_DIRS` tree *plus* the machine's real `/usr/share/applications`: the palette listed the
> host's actual applications (Htop and the rest) under the new provider, marked `system app`; a
> capture-path entry ran a real `/bin/echo` whose marker line reached a real capture window; a
> `Terminal=true` entry opened NHSD's own terminal window running real htop, and `ctrl+w` killed
> the child with the window while the desktop kept its keys; garbage entries degraded to bounded
> notifications without hiding anything valid; `q` exited 0 with the terminal restored, no
> survivors, no zombies. Measured discovery cost on this box: **7 files → 6 launchable apps in
> ~3 ms, on one background worker** — the UI never waits on it. Dependencies unchanged; no new
> config key; no new interval; no new CLI flag.

**Provenance:** §11 P8 item "app-manifest discovery from `.desktop` files (a *real* compatibility
win on Linux — parse them with stdlib rather than adding a dep)". This is the honest,
data-driven form of the §13 "third-party apps / plugin system" item: it surfaces *installed*
Linux apps without an entry-point API (which stays parked).

## Objective

Let the desktop see the machine: enumerate the system's `.desktop` entries as launchable items
with stdlib parsing, so the launcher/palette reflects real installed applications.

## Scope

- `services/applications.py`: discover `*.desktop` under `XDG_DATA_DIRS` +
  `~/.local/share/applications`; parse a documented subset of keys — `Name`, `Exec`, `TryExec`,
  `Icon`, `Categories`, `Terminal`, `NoDisplay`/`Hidden` — with a tolerant stdlib reader
  (`configparser`-ish, `.desktop`-aware), **never** raising on a malformed file (§6/§9 degrade rule).
- Resolve the `Exec` field codes (`%f %U %u` …) into a **argv list** at launch time via
  `LauncherService` (§9: never `shell=True`, never interpolated `-c`); honour `TryExec` existence
  and skip `NoDisplay`/`Hidden`.
- Surface discovered apps as an *additional* palette provider (the P3 registry is the sole source
  for **first-party** apps; discovered entries are runtime data, `app_id = None` like launched
  commands, §3) — one `textual.command.Provider` for "Applications", kept visibly separate from
  the app registry (the §3/§9 "separate from app entries" spirit).
- Icons map to a glyph only (no image decoding — §10 refuses pillow).

## Components / files likely involved

`services/applications.py`, `apps/registry.py` (palette provider wiring), `shell/context.py`
(`open_external`/launch route), `util/` if a small `Exec`-parser is genuinely shared, `tests/`.

## Prerequisites

P3 (`03-app-registry-launcher.md`), P2 (§5 launcher), `security.md` (§9 argv + untrusted-text
rules — `.desktop` content is untrusted input per §9's "never auto-execute anything that arrived
as data" only in the sense that it must be *parsed*, not evaluated; the Exec is run only on an
explicit user launch).

## Explicit non-goals

- **Not** the §13 "plugin system with entry points / third-party apps / app store" — discovered
  `.desktop` apps are external programs, not nhsd plugins; the registry stays the plugin system
  for first-party code. That larger item remains parked (see `development-notes.md`).
- No `.desktop` **writing/installing**, no icon rendering, no MIME/file-association engine beyond
  what a launch needs, no menu hierarchy UI.
- No launching as another user / no privilege; `Terminal=true` routes to the terminal window,
  nothing exotic.

## Acceptance gate

1. Parsing a fixture directory (valid, unknown keys, broken quoting, missing `Exec`, a field-code
   storm, `Hidden=true`) yields correct launches, skips the rest, and **raises nothing** — a bad
   file degrades to a warning, never a crash or a silent desktop absence.
2. `Exec` → argv is proven by a test asserting the exact argv list reaching the launcher (no
   `shell=True`, no string interpolation; the standing `test_architecture` exec-safety test passes).
3. Discovered apps appear in the palette under their own provider and are clearly distinguishable
   from first-party apps; first-party registry tests are unchanged and still green.
4. A real-pty spot run lists this machine's actual apps and launches one to a capture/terminal
   window cleanly; dependencies unchanged.

## Testing / validation expectations

Fixture `.desktop` files; a fuzz-ish malformed-file case; an argv-equality assertion; the
"never brick the only UI" control (drop a garbage file in and boot).

## Read before implementing

`03-app-registry-launcher.md` (§3 registry/palette, launched-command treatment),
`02-services-and-first-apps.md` (§5 launcher), `security.md` (§9), `dependencies.md` (§10
stdlib-first; no freedesktop lib).

## Relationship to other phases

Natural sibling of P15 (both read system state) and a prerequisite-feeling but *not* hard
dependency of P17 (the apt app can point at "launch this tool" once discovered apps exist). Runs
independently of the terminal project.

---

## Delivered note — what shipped (2026-10-11)

Everything in Scope, in the shape the plan asked for; the non-goals stayed non-goals.

* **The door**: `ctrl+p` now carries a **second, screen-level palette provider** —
  "Applications" — alongside the registry's first-party list. Discovered entries are labelled
  with a glyph and a `system app · <desktop-id>` help line so an external program is *visibly*
  not an nhsd application (§3's "separate from app entries"). Choosing one launches the real
  program through the desktop's existing doors; a launched window keeps `app_id = None` (§3's
  rule for external programs), and nothing about the P3 registry, its single app provider, or its
  tests changed (`NhsdApp.COMMANDS` is still `{AppCommandProvider}`; the Applications provider is
  pinned on `WorkspaceScreen.COMMANDS`).
* **The service** (`services/applications.py`, stdlib only — no freedesktop library, §10):
  discovery walks `~/.local/share/applications` (from `$XDG_DATA_HOME`) *first*, then each entry
  of `$XDG_DATA_DIRS` (default `/usr/local/share:/usr/share`) plus `applications`; a missing or
  unreadable root is an ordinary fact, not an error. Parsing reads a documented subset —
  `Name`, `Exec`, `TryExec`, `Icon`, `Categories`, `Terminal`, `NoDisplay`, `Hidden` — with a
  tolerant, `.desktop`-aware line reader (comments, whitespace, section headers, `key=value`,
  UTF-8 size-capped reads), and **never raises**: a malformed file yields reasons and the valid
  entries in the same directory are completely unaffected (§6/§9 degrade rule).
* **Skip rules**: `Hidden=true` / `NoDisplay=true` never surface; a missing or empty `Name`/`Exec`
  never surfaces; `TryExec` is resolved by `PATH`/path semantics (an absolute path must be a
  runnable file, a bare name must be found on `PATH`, a relative path-with-slash is not runnable)
  and the `TryExec` value is **never executed** — proven by a test that plants a runnable
  `TryExec` script and asserts its marker file never appears.
* **Duplicates**: the desktop id (filename minus `.desktop`) resolves by highest-precedence root:
  the user directory shadows a system entry, and the first data dir wins over later ones; each id
  appears exactly once, and the surviving entry is the user/system override — asserted over a
  multi-root fixture and on the real PTY.
* **Icons are a glyph only** (`icon_glyph`): the `Icon` name plus the categories map onto one
  printable character (`▸_`, `✎`, `▤`, `◍`, `⚙`, `♫`, …, default `◇`). No image is opened or
  decoded; §10's refusal of pillow is untouched.

### The `Exec` boundary — supported subset and refusal policy

`Exec` is parsed into a **token template** at discovery and expanded to an **argv at launch**
(`parse_exec` / `expand_exec`); nothing is ever handed to a shell.

* **Grammar** (desktop-entry spec, implemented): ASCII-whitespace token separation; single and
  double quotes group a token; the spec's eight backslash escapes (` \t\n\r\\ ' " ~`) work inside
  and outside quotes; `%%` is a literal percent. Field codes are recognised *inside quotes too*
  and expand as a whole argument (the quotes around a code drop, its value is never re-tokenised).
* **Supported field codes**: `%f`/`%F` (file / file list), `%u`/`%U` (URL / URL list), `%i` (the
  `--icon <name>` pair, only when `Icon` is a bare themed name — a path icon expands to nothing),
  `%c` (the entry's name, one argument), `%k` (the desktop file path, one argument), and the
  deprecated `%d %D %n %N %v %m`, which expand to nothing.
* **Missing launch context is the spec's removal rule, never an invention**: a palette launch
  supplies no file or URL, so `%f/%F/%u/%U` leave the argv (an entry whose expansion leaves no
  program is refused as `None` and notified — it is not launched wrongly). NHSD never fabricates a
  target path and never reinterprets a URL as a command.
* **Predictable refusals** (all raise `ExecError`, which degrades the entry to a warning, never a
  crash): an unterminated quote, a trailing bare `%`, a backslash before a non-escape character,
  an unknown field code, a program token that is not one bare literal (no code-led or interpolated
  argv[0]), a list/`%i` code glued inside a larger token (it could split or multiply an argument),
  and any vector longer than the `MAX_ARGS = 128` bound (a field-code storm collapses to the bare
  program, or is refused past the bound). No environment expansion, no tilde expansion, no command
  substitution: `$HOME`, `$(id)`, backticks, `;`, `|`, `*` are literal argument bytes.
* **Proof**: `tests/test_applications.py` asserts the exact `argv` for quoting, metacharacters,
  Unicode, and every field code independently of process creation; `tests/test_applications_palette.py`
  asserts the vector that reaches `LauncherService.launch` / `launch_pty` is exactly that argv,
  never wrapped in `sh` or a `-c`. The standing architecture exec-safety test
  (`test_architecture.py::test_no_shell_execution_anywhere`) is unchanged and green.

### `Terminal=true` routing

A `Terminal=true` entry opens the desktop's **own embedded terminal window**
(`apps/terminal.create_with_argv`) running the entry's argv on a real pty — the same `launch_pty`
PTY lifecycle, resize discipline and close-with-window teardown every other terminal window has
— instead of opening an unrelated emulator or launching silently without a terminal. The
non-terminal path reuses the batch/capture door (`LauncherService.launch` → `ProcessOutput`), the
exact widget `ctrl+r` already builds. Both doors open through `WindowManager.open` (never around
it), so taskbar/focus/close are the WM's single paths.

### Where the record differs from the plan

* **`open_external` became `DesktopContext.launch_application`.** §3/§9's boundary is one door
  per kind: `open_app` for first-party ids, this for discovered external programs (and `ctrl+r`
  stays the only typed-command door). It delegates the widget-building — the only place an app is
  named — to `apps/registry.py::launch_application`, the one module allowed to know every app.
* **The provider is screen-level, not app-level.** Registering it on `WorkspaceScreen.COMMANDS`
  keeps `NhsdApp.COMMANDS` at the registry's single first-party provider (the P3 pin and its
  standing palette test), so no first-party test had to change. Consequence: discovered apps
  appear wherever the desktop itself is the palette's calling screen; a palette opened *above* a
  modal (e.g. over KeyHelp, whose screen owns the command set) shows the first-party list, as
  before. Recorded, not a regression.
* **Discovery is opt-in per desktop.** `main()` builds the service; a bare `NhsdApp()` (every
  headless test, every embedder) has none and so reads no host directory — the P7
  `session_service` convention, which is what keeps the suite deterministic and off the machine's
  real `/usr/share/applications`. The palette reading an unscanned cache is the normal empty
  state, not an error.

## Implementation addendum — the shape, concretely

* **`services/applications.py`** (single new module, §11 P16's named file): `DesktopApp`
  (frozen: id, path, name, icon, glyph, categories, terminal, and the `Exec` *token template*,
  plus `argv()`/`palette_label`/`help_text`); `parse_exec`/`expand_exec`/`_inline_value` (the
  grammar above); `FieldCode` (a plain `Enum`, deliberately **not** a `str`-mixin — a member that
  *is* a string passed every `isinstance(piece, str)` literal check and joined its letter into an
  argument; measured during this phase before the tests existed); `icon_glyph`;
  `parse_desktop_file` (never raises); `discover`/`application_roots`/`data_applications_dirs`/
  `user_applications_dir`; `ApplicationService` (cached `apps`, a single synchronous `refresh`,
  `drain_warnings` in the P6 theme-service pattern). Bounds, all named: `MAX_FILE_BYTES = 128 KiB`,
  `MAX_NAME_CHARS = 120`, `MAX_ICON_CHARS = 256`, `MAX_ARGS = 128`, `MAX_APPS = 4096`,
  `MAX_WARNED_KEYS = 512` (the warning ledger dedups per path+reason and is capped — a broken file
  on a rescanned directory says nothing new).
* **Provider + launch route** (`apps/registry.py`): `ApplicationsCommandProvider` reads the
  context's service cache in `discover`/`search` (no filesystem on a keystroke, §8);
  `launch_application(desktop, entry)` resolves the argv at launch, chooses the terminal or the
  capture door, and opens through `wm.open`. `DesktopContext.launch_application` is the thin door
  apps and the provider reach; `apps/terminal/__init__.py::create_with_argv` builds the terminal
  view around the entry's argv (the view spawns nothing itself — it talks only to the launcher).
* **Lifecycle** (`shell/workspace.py`): one `_start_applications_scan` at mount → a single
  `run_worker` doing `asyncio.to_thread(service.refresh)` (exclusive group, no interval, no
  periodic rewalk — the standing two-interval test is unchanged); its warnings surface as a
  bounded (≤3 + one summary) set of `Applications` notifications; a scan exception is reported and
  the desktop stays up. Service injection follows P6/P7 (`NhsdApp.applications_service`,
  `WorkspaceScreen(applications=…)`, built in `main()`).
* **Tests**: `tests/test_applications.py` (parser/discovery/Exec — 68 cases: valid/unknown keys,
  missing Name/Exec, broken quoting, invalid UTF-8, `Hidden`/`NoDisplay`, `TryExec` found/missing/
  non-executable/never-executed, unreadable file, multi-root precedence, malformed beside valid,
  field-code storm, whitespace/escaping/Unicode, cache + warning non-accumulation) and
  `tests/test_applications_palette.py` (20 cases: exact-argv-to-launcher, no shell/`-c` wrapper, no
  unresolved codes, `Terminal=true` routing (stub + live `launch_pty`), palette provider
  separation, `app_id = None`, empty/garbage/missing-executable/stale-entry resilience,
  no-rescan-per-keystroke, and the registration pins).
* **A real bug the phase's own guard caught**: `FieldCode` was first written as `str, Enum`, so
  mixed-token expansion silently inserted the code's *letter* as text instead of its value
  (`"%f"`-in-quotes → `"f"`). Rewritten as a plain `Enum` with a dedicated `_inline_value` joiner;
  pinned by `test_joinable_code_inside_a_token_stays_one_argument`. No product behaviour shipped
  wrong — the tests were written the same day as the code.
* **Pre-existing timing gates under contention, recorded honestly.** During validation, two full
  runs that shared the box with concurrent work each saw one *existing* load-sensitive test exceed
  its budget by ~10% — the P6 editor 5 MB loop-reaction gate (553/500 ms) and the P15 warm-query
  p95 gate (442/400 ms; in the first of those runs a filemanager cursor-settle ordering test also
  slipped) — and a third, quiet full run passed **everything (1294 OK)**, which is the number the
  verification block records. Every one of those tests passes in isolation (re-verified:
  `test_editor` 35 OK; `test_searchperf` warm p95 239–263 ms; the filemanager case OK), and **no
  P16 code runs in any of them** — they inject no `ApplicationService`, so the mount scan never
  fires and the screen-level provider never even instantiates. This is the same shared-heap/thermal
  sensitivity P15's own addendum (bug 8) records; the pre-existing gates were left exactly as
  written — unweakened, budgets untouched.
* Dependencies unchanged (`textual==8.2.8`, `rich==15.0.0`); no new module under `util/` (the Exec
  parser stayed in `applications.py` because nothing else shares it yet — §2's "create when needed").
