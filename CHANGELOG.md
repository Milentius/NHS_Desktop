# Changelog

Lines for `nhsd`, by roadmap phase (`architecture.md` §11). §11's cross-phase rule is that every phase
after P1 leaves a line here; P0 and P1 are backfilled in P2 because the rule arrived with the phase that
first needed a history.

## P16 — `.desktop` application discovery (2026-10-11)

* **The desktop now sees the machine.** `services/applications.py` (stdlib only — §10 refused a
  freedesktop library) discovers the system's `.desktop` entries from `$XDG_DATA_DIRS` (default
  `/usr/local/share:/usr/share`) and `~/.local/share/applications`, with the desktop-file
  precedence the spec expects: the user directory shadows a system entry, the first data dir wins
  over later ones, and each desktop id appears exactly once. A tolerant line parser reads the
  documented subset (`Name`, `Exec`, `TryExec`, `Icon`, `Categories`, `Terminal`, `NoDisplay`,
  `Hidden` — `[Desktop Entry]` group only, so a `[Desktop Action]` second `Exec` never overwrites
  the real one), and **never raises**: invalid UTF-8, broken quoting, stray lines, missing keys
  and unreadable files degrade to bounded, per-(path, reason) deduplicated warnings; a garbage
  file cannot hide a valid application or cost the desktop a keystroke. `TryExec` is honoured by
  *resolution* — `PATH` semantics for a name, a runnable-file check for an absolute path — and is
  never executed, pinned by a probe script whose marker file provably never appears. `Hidden`/
  `NoDisplay` skip; empty `Name`/`Exec` skip. Discovery never writes, never shells, never blocks:
  measured on this box at **~3 ms for 7 files**, on exactly one background worker at mount (no
  interval, no periodic rewalk, no keystroke rescans — the provider reads the cache).
* **`Exec` is parsed, never evaluated — the phase's critical boundary.** A separate desktop-entry
  grammar (not `shlex`, not a shell): spec quoting, the eight backslash escapes, `%%`, and field
  codes recognised *as codes* even inside quotes; `$()`, backticks, `;`, `|`, `*` and `$HOME` are
  literal bytes of one argument and stay that way. `%f %F %u %U` expand from launch context NHSD
  *has*; with none — the palette case — they are removed (never a fabricated path, never a URL
  reinterpreted as a command). `%i` is the documented `--icon <name>` pair for a bare themed name
  (a path icon expands to nothing); `%c`/`%k` stay whole single arguments; the deprecated
  `%d %D %n %N %v %m` expand to nothing. Unknown codes, unterminated quotes, a bare trailing `%`,
  an invalid escape, a code-led/interpolated program word, and a list-code glued inside a larger
  token are refused predictably; the argv is bounded at 128 slots, so a field-code storm collapses
  safely. Expansion happens **at launch time**, and the result reaches `LauncherService` as an
  argv list — `tests/test_applications_palette.py` asserts the exact vector that would hit
  `create_subprocess_exec`/`launch_pty`, with no `sh`, no `-c`, and no unresolved code anywhere;
  the standing exec-safety architecture test runs unchanged.
* **A separate palette provider, the existing doors, `app_id = None`.** Discovered apps surface as
  a second `textual.command.Provider` registered at *screen* level (`WorkspaceScreen.COMMANDS`),
  which is what lets the P3 pin stand untouched: `NhsdApp.COMMANDS` is still exactly
  `{AppCommandProvider}`, the first-party registry keeps one provider and all its semantics, and
  every discovered hit reads `system app · <desktop-id>` next to its glyph so external programs
  are visibly not nhsd apps. Icons map to a single text glyph (no image decoding — §10 holds).
  Selection launches only on the explicit act, through the established routes: batch output rides
  `LauncherService.launch` into the same `ProcessOutput` capture window `ctrl+r` builds;
  **`Terminal=true` routes through NHSD's own terminal window** (`apps/terminal.create_with_argv`
  hands the entry's argv to the unchanged `launch_pty` PTY lifecycle instead of `$SHELL`) — proven
  live with a recording launcher and on the real pty with htop. Windows open via `WindowManager.open`
  with `app_id = None`: a launched application is run data, §3's rule for external programs, never
  a registry registration.
* **Resilience, as the degrade rule demands.** An empty or unscanned discovery is a normal state
  (the provider yields nothing); a missing binary or a stale entry that vanished since the scan
  settles as a `FAILED` launch with the launcher's ordinary notification — no crash, no orphan,
  no half-registered app; garbage in the scan tree does not prevent boot (asserted headless and
  on the real pty, whose notification history carried exactly one bounded set of warnings). The
  service is *injected at the launch path* (`main()` builds it; a bare `NhsdApp()` — every test,
  every embedder — reads no host directory), following P7's `session_service` convention, which is
  also what keeps the deterministic suite off the machine's real `/usr/share/applications`.
* **Suite: 1206 → 1294 tests:** `tests/test_applications.py` +68 (parser keys/unknowns,
  skip rules, malformed lines, invalid UTF-8, unreadable file, `TryExec` found/missing/
  non-executable/never-run, multi-root precedence and user-shadow, garbage beside valid,
  field-code grammar and safety cases, cache and warning non-accumulation, bounds) and
  `tests/test_applications_palette.py` +20 (exact-argv-at-the-launcher with metacharacters and
  Unicode, no shell/`-c` wrapper, no unresolved codes, `Terminal=true` routing stub + live
  `launch_pty` proof, provider separation and `app_id=None`, empty/garbage/missing/stale
  resilience, no-rescan-per-keystroke, the provider-registration pins). Existing registry,
  palette, launcher, terminal and architecture-boundary suites run unchanged and green. A
  real-PTY session (`.qwen/tmp/pty_p16.py`) listed this machine's actual apps, launched a real
  `echo` to a real capture window, ran and killed real htop through the terminal window, degraded
  its garbage fixtures to bounded warnings, and exited 0 with the tty restored, no survivors and
  no zombies. Dependencies unchanged; the CLI is still exactly four flags; no new settings key,
  no MIME engine, no menu hierarchy, no plugin system — those stay recorded non-goals.

## P15 — Global file search index (2026-10-11)

* **"Where is that file?" over SSH, without a terminal-and-`find`.** `services/search.py` keeps a
  bounded background index of file and directory *paths* under configured roots in a stdlib
  `sqlite3` cache — `~/.cache/nhsd/search/index.sqlite3`, disposable per §6 (delete the file and
  the next open rebuilds; a corrupt file or a foreign schema is deleted-and-rebuilt by the service
  itself, with a one-shot notification naming the recovery, never a crash). The tree walk is P4's
  resumable `DirectoryScan` shape applied across directories (`IndexBuild`: one open `scandir` per
  hop, BFS with name-sorted queueing, rows written and dropped inside the hop that read them —
  a 100k tree never stands in a Python list at once; measured +7.6 MiB peak growth). **No SQLite
  connection ever crosses a thread**: every method opens, transacts, and closes inside one hop, so
  a cancelled worker leaves no lock and no orphan. `ctrl+backslash` (or `search` in the palette — one
  registry line, §3) opens the Search window: query box, bounded paged table, `down`/`up` into the
  results, indeterminate bar + live counts while indexing, freshness in the status line, `?` keys,
  session save/load of query + browsed directory.
* **Confinement is the design, not a mode.** `search.roots` (colon-separated absolute dirs like
  `$PATH`; default empty = `$HOME`) is validated before anything walks: `/` is refused in any
  spelling, relative items are ignored with a warning (the §6 rule), a symlink-loop or file root
  is refused by the `stat` that *follows* (`resolve(strict=False)` answers ELOOP with the written
  path — §0 P4's fact, and this phase tripped on it), nested roots collapse outer-wins, at most
  8 roots (the watcher budget), and the trash plus nhsd's own cache directory — where the index
  file itself lives — are never entered: indexing the index is the recursion hazard the plan
  named, cut where it starts. Symlinks are stored as entries and never descended, so traversal
  loops are unrepresentable and no path outside a root is ever walked; names that are not valid
  UTF-8 are skipped and counted, never a crash. `search.max_entries` (default 100,000, clamped)
  caps the walk and the state says `truncated` — a capped walk is never reported finished.
* **Event-driven where the watcher can answer, bounded refresh where it cannot.** Each accepted
  root (and the browsed directory) holds one §11 P4 `DirectoryWatch` — one path, replaced never
  accumulated — while the window is open, all stopped on unmount; a notification runs `DeltaWalk`:
  enumerate that one directory level in hops, diff stored-vs-observed children, apply — and a
  *removed directory* takes its whole subtree through the indexed `parent` chain (chunked BFS
  deletes; the Unicode-unsafe path-byte-range trick was measured wrong and dropped). Events during
  running work coalesce into that work's end (Files' idiom). There is **no periodic rewalk, no
  poller, no new desktop interval** (§8's on-demand rule kept): `r` re-plans — re-queueing
  interrupted roots and queuing one bounded top-level delta per ready root — and interrupted
  builds stay `building` until a plan re-queues them, never lying as completed.
* **Two-stage queries, Textual's fuzzy, nothing else's.** `QueryWalk` fetches at most
  `search.candidates` (2,000) rows with one parameterised `LIKE` *subsequence* pattern (escaped
  character by character and bound — a query of `x' OR 1=1; --` is a string, never syntax) over
  a case-folded path column ordered by the expression index `(LENGTH(path_lc), path_lc)`, which
  stops the scan at the ceiling (measured 4–35 ms fetch against the warm 100k); then
  `textual.fuzzy.FuzzySearch` (§10 B — the engine ships with Textual, and no second one was
  built) ranks in `RANK_CHUNK = 250`-row hops with the name first and the path as the discounted
  fallback, deterministic ties, bounded pages of `search.page_rows` (25). `search_sync("")` is
  *no query* — and must be, since `FuzzySearch.match("")` raises (measured); the guard is pinned.
* **Results open through P14's proven door, only.** `enter` on a file/link takes
  `DesktopContext.open_path_targets()` (the registry's own `accepts_path` list) and
  `open_with(spec_id, path=…)` — the editor test reused: content arrives clean, and the dirty
  buffer's Save/Don't-Save/Cancel veto still intercepts the close; `O` shows the same registry
  list. No shell, no `find`, no argv, no second registry or search UI (§9's boundary holds,
  `ctrl+r` stays the desktop's only typed-command door). A result whose path the filesystem has
  since deleted answers "Gone", forgets the row (subtree included) and opens nothing; `enter` on
  a directory browses its indexed children inside this window — an app names no other app (§2).
* **§8 measured as an acceptance gate, with its paired control.** Cold-indexing a deterministic
  100,000-path tmpfs tree through the real view: **6.8–15.0 s wall across repeated runs (budget
  30 s — ~2× the worst measured run, assertable; the spread is this box's thermal state), p95
  loop overshoot 11.5–32.9 ms against Textual's own 500 ms boundary, peak RSS +7.1–7.6 MiB
  (budget 120 MiB), db 59.5 MB (budget 96 MB), 101 hops** — and the same sampler, with the same
  100k walk deliberately performed *on* the event loop in one call, blows the boundary with a
  3.4 s stall ("cannot fail is not a gate"). Warm battery (8 queries × 3 over the 100k index):
  median 54–62 ms, p95 254–316 ms (battery budget 400 ms; the chunking itself asserted
  structurally — hop count must equal ceil(candidates ÷ RANK_CHUNK) — with rank-hop wall
  guarded at p95 < 120 ms under quiesced GC, a shared-heap collection pause being no part
  of what P15 can be made to answer for), correctness asserted in the same loop. A cap below
  the tree size still indexes exactly the ceiling and reports `truncated`.
  One units trap caught by the control: `textual.constants.SLOW_THRESHOLD` is **milliseconds**,
  not the P4 suite's local 0.5 s alias — the budget names its unit in the file now.
* **Suite: 1122 → 1206 tests:** `tests/test_search.py` +49 (roots, refusals, exclusions with a
  $HOME-wide real walk, symlink stored-not-descended, caps, schema/corrupt/interrupted recovery,
  delta and subtree facts, query semantics and safety, metrics), `tests/test_searchview.py` +29
  (background build across hops, watcher caps/coalescing/no-rewalk, paging and selection, the
  desktop open-with-editor and dirty-veto series, gone results, the audit hook, the 80×24 floor
  case of the window), `tests/test_searchperf.py` +6 (the gates above). A real-PTY run drove
  the workflow on a live `python -m nhsd` terminal — `ctrl+backslash` (0x1c) opened Search, typing
  produced match counts, `down` + `enter` opened the found file in the editor with its content
  on the real screen, `ctrl+q` quit with exit 0 and termios restored. Existing registry,
  file-manager, editor, terminal and architecture-boundary suites run unchanged and green.
  Dependencies unchanged (`sqlite3` is stdlib, taken because §10's named condition —
  "only if history/search demands an index" — is now met); still exactly four CLI flags;
  content search/FTS, system-wide indexing, and external `locate`-class tools remain
  explicitly out — recorded splits, not accidental omissions.
* **One recorded collision, and the pinned test that caught it:** the phase first claimed
  `ctrl+o` — vacated by P1's demo scaffolding — but `test_wm` asserts that key opens *no*
  window (a deliberate dead slot) and the editor owns it as Open. The test stayed, the key
  moved: the chord is now `ctrl+backslash` (classic byte 0x1C, bound by nothing measured
  against `Input`/`TextArea`/`DataTable`, pty-proven). No existing acceptance test was
  weakened or removed to get green — the esc focus-cycle change (a focused query box eats
  `q` by design, `ctrl+q` is the §7 hatch) came out of driving the real terminal.

## P14 — File operations completion (2026-10-11)

* **The mutation surface P4 deferred, shipped without a new deletion mechanism anywhere.**
  `y` copies a file or a whole tree into a *prompted* directory through a bounded resumable
  worker (`open_job`/`next_batch` on threads, the scan's own progress idiom), `Y` duplicates
  in place, `v` moves, `m` onto a taken name confirms, `enter` on a file opens the editor,
  `O` opens with a registry-declared app. Confined writes ride P4's `guard` unchanged; the
  trash remains the only deletion in `nhsd/`, and a cancelled or failed copy rolls back
  *its own* partial output through that same door with a `rollback` manifest.
* **Copy collision policy: it renames, never replaces.** A taken landing name becomes the
  free `name (copy).txt` slot (dotfile- and suffix-correct: `.bashrc (copy)`,
  `a.tar (copy).gz`); type mismatch is a sentence, not a question. Because a copy cannot
  overwrite, it never needs confirming — the confirmation belongs to the two acts that can
  destroy: rename-onto and move-onto. Both name the actual destination in a `ConfirmScreen`
  and carry its `destination_identity` — `(is_dir, dev, ino, mtime_ns, size)` via `lstat` —
  into the service call, where it is re-checked at the rename instant: a destination
  substituted since the answer is refused (`identity-changed`), never destroyed, and cancel
  changes nothing on either side. P4's unconfirmed `rename_entry` refusal stands untouched.
* **Cross-device moves are refused — recorded policy, P4's `EXDEV` precedent kept.** The
  convenient fallback (copy the tree, then remove the source) is the desktop performing a
  large destructive act behind a rename's word, with two fresh mid-flight failure modes;
  `shutil.move` is banned by the deletion guard because it hides exactly that sequence. The
  refusal names both paths and the alternative (copy, then trash — both visible, both
  theirs), and the test plants a zombie source precisely to fail an implementation that fakes
  it, in the mocked branch and, when the box offers a second device, for real. Same-device
  move is **one** `os.rename` — a spy counts it.
* **"Open with…" is registry data end to end.** `AppSpec.accepts_path` declares it,
  `registry.openers()` filters it, `DesktopContext.open_path_targets()` is the only view an
  app may see (the Files app names no application, no argv, no command string — `ctrl+r`
  stays the desktop's sole typed-command point), and §3's long-promised `open_app(spec_id,
  **kwargs)` channel finally exists: `path=` rides that door and is delivered to the
  window's body via a generic `request_path()` — the same duck-hook family as `save_state`/
  `close_requested` — so the factory signature stands as §3 fixes it and a re-opened
  singleton editor is *re-targeted*, not merely refocused. The editor's dirty guard rides
  the open too: `OPEN_CHOICES` (Save first / Discard / Cancel) worded for opening, Save
  chaining through the existing save worker, and — found while writing its test — a Cancel
  that *ends* the exchange with a report rather than re-asking: a guard that reopens its own
  dialog is a trap.
* **§8 measured, §9 structural.** A 120-file/60 MiB copy driven through the view's real
  worker holds the loop inside Textual's 500 ms boundary (p95 with the paired blocked-loop
  control, the workspace gate's own sampler), and watcher changes under an in-flight job
  coalesce into the job's one end-of-run refresh without wedging the monitor. The deletion
  guard grew: the whole `shutil` copy family is now `FORBIDDEN` with detector-probe proof,
  and a job-class AST test pins that the copy jobs' only removal is *their own*
  `.nhsd-copy-*.tmp`, inside the single helper whose name says so. Three real bugs fell out
  of taking the bounds seriously — straddling a hop boundary orphaned temp files while the
  copy "succeeded", the resumed landing forgot to pop its queue entry and tripped the
  walk's own overwrite belt, and a directory copied into its own subtree recursed forever
  (each one has a named regression test).
* **Suite: 1081 → 1122 tests:** `tests/test_files.py` +18 (byte-exact file/tree copies,
  the straddle-resume census with leftover-temp check, vanished-file refusal and rollback,
  cancel, `(copy)` naming, confinement, EXDEV both ways, one-rename, stale confirmations),
  `tests/test_filemanager.py` +23 (`FileMutationUiTest` key-driven prompts and both confirm
  answers; `FileOperationsDesktopTest` enter/O→editor through the real context, the dirty
  matrix, the P13 history route, the 80×24 floor; `CopyResponsivenessTest` p95 + control).
  A real-PTY run drove the whole **copy → move → collision-rename → open-with** workflow on
  a live terminal and checked the bytes on disk after every step: 20/20 checks, exit 0,
  termios restored, no survivors. Dependencies unchanged; the CLI is still exactly four
  flags; no interval, poller or timer was added.

## P13 — Notification tray & capabilities/audit closeout (2026-10-10)

* **The tray is the unbuilt half of §5's history, and it rides the one signal that already
  existed.** `NotifyService` grew the read state the tray genuinely needed — an unread-id set
  bounded by the history itself (eviction evicts the flag with the entry, so the chip can never
  advertise what the deque dropped) — and `notifications_changed` now carries `Notification`
  for a push and `None` for a state-only change (mark-read/clear): one event route, no second
  poller, no new interval. The shell's existing §5 bridge syncs the taskbar chip on every
  delivery, `TrayButton` diffs before it writes, and the regression test pins the workspace
  tick counter across a push so "signal-driven" is a measured word, not a claim.
  `test_architecture` holds the static half: the tray surfaces contain zero `set_interval`
  calls and the desktop still runs exactly the two shipped timers.
* **`ctrl+b` opens a `ModalScreen` (`widgets/notifications.py`) — the history newest-first,
  severity as a *word* plus colour, one marker per row (● unread / ○ read, the taskbar's
  state-without-colour convention), source and body retained.** `enter` marks the row read, `a`
  marks all held rows read, `c` clears the history, `esc` closes — semantics defined and unit-
  tested at the service: *read* never empties, *clear* drops the history and its flags but can
  never swallow the next push (ids climb), and an empty history / zero-unread states are stated,
  not hidden. It is the fourth member of the dialog/keyhelp family, so §4's modal and focus
  rules apply unchanged: focus returns to the widget that held it, a second `ctrl+b` guards
  rather than stacks, and the palette keeps listing the registry's apps and nothing else
  (§14 P3's boundary; the taskbar chip is the optional mouse door to the same action).
* **P7's boot-restored notifications landed in the tray with zero new mechanism** — the restore
  warnings were always pushes into the one service; a torn `session.json` now shows up as
  `▲ n` on the chip and a `Session · invalid JSON` row in the history (named test), which is the
  whole integration: no parallel history, no boot-only UI.
* **§9's auditability row closed: About now lists the directories actually watched.** Each open
  window's real `DirectoryWatch` state (`FileMonitor._paths` — the set handed to the thing that
  stats) is read through a generic `watched_directories()` duck hook — the same §3 protocol
  family as `save_state`/`close_requested`, so nobody names the files app and no watcher, poller
  or mirrored list exists for display. The row repaints on signals the desktop already fires
  (`windows_changed`, plus the child/system signals About already had); the recorded limit is
  that a Files navigation without a window event lands on the next repaint. The footer states
  what the panel is *not*: a desktop read-out of what it touches, not an OS security boundary.
* **Live capabilities inside the app (§7's debug answer, still exactly four CLI flags).** A
  Terminal-capabilities section reports the detected colour tier, mouse (terminfo `kmous` via
  stdlib `curses` — no `infocmp` spawn, read once per process because ncurses keeps global
  state), synchronized output (three honest states from Textual's own DEC 2026 flag: answered /
  not negotiated under the headless driver / no answer yet), and `TERM`/`COLORTERM` as
  strip_control'd by the same code that renders them — each row naming its source, unknown
  printed as unknown. Open Terminal windows add their *child's* claim (`child_environment()`:
  per-tier `TERM`/`COLORTERM` for the screen face, `TERM=dumb` for the line face — the spawn's
  own truth, not the tier table's).
* **One source of truth for the colour tier: About and `--version` are now literally the same
  call.** `detected_colour_system()` delegates to `detect_capability` from `services/theme.py`
  — and `services/theme.py` moved its two Textual imports inside the theme-building functions,
  so `--version` answers the tier question without loading the framework (the P0 gate re-runs
  green: 0 textual modules after `main(["--version"])`). The CLI's tier word is now the same
  vocabulary as the theme downgrade and About (`eight_bit` where Rich's raw name was `256`,
  `standard` on a pipe where the old non-tty answer was `none`) — deliberate, because a
  *reported* tier should be the tier the desktop will paint with. New named tests pin the
  equality across the full tier table and assert About's rendered tier equals what
  `--version` prints, on the live desktop, from the same process environment.
* **Rich 15's `escape()` gap, found by a real desktop render and closed.** `escape()` only
  brackets tag-shaped sequences (`[a-z#/@]`-prefixed); Textual's markup parser opens tags far
  more widely, so the `kmous` value `\E[<` rendered into About raised `MarkupError` on the
  first mounted-desktop test (string-only tests could not see it). The about view's rows now
  pass untrusted audit fields through `safe_markup` — strip control bytes (§9), escape *every*
  `[` — pinned by markup-injection tests for paths, window titles and capability triples.
* **Real-PTY spot run:** 12 checks — desktop boots with the chip at `△ 0`, `ctrl+r` + a typed
  `false` runs the launcher's real argv path, the failure notification drives the painted chip
  to `▲ 1` with the modal still closed, `ctrl+b` lists it with its severity word, `a` returns
  the chip to zero while the row stays (read ≠ cleared), `esc`/`q` exit rc 0 with ISIG restored
  and no surviving process group. Harness facts recorded in `architecture/13`: assertions read
  the *painted grid* through `nhsd.term`'s own model (differential repaint makes the raw byte
  stream meaningless), and the check isolates `$HOME` — a real user session restoring a real
  Terminal window legitimately owns the keystrokes, and the first run's "input dead" failure was
  the desktop behaving correctly.
* **Suite: 1032 → 1081 tests** (the working tree's measured baseline at phase start → the final
  green run): `tests/test_tray.py` 21 (tray chip, signal-driven repaint with the tick counter
  pinned, modal family and semantics, bounded newest-first rows, boot-restored notifications,
  focus return, floor pair, mouse courtesy, subscription-leak and stale-count checks),
  `tests/test_notify.py` +10 (unread state: push, per-row mark, all-read, clear keeps working,
  eviction evicts, no-signal-without-change), `tests/test_apps.py` +21 (audit rows, capability
  rows, `safe_markup` injection cases, duck-hook readers, the live-desktop watched/clear/
  subscription tests, and the About-tier-equals-`--version` desktop test), `tests/test_ssh_caps.py`
  +2 (the tier-source equality across the terminal table, and the exact CLI line shape),
  `tests/test_architecture.py` +7 (`NotificationLayeringTest`: one publisher of
  `notifications_changed`, no poll loops on any tray surface, exactly the two shipped intervals,
  the modal family pinned — with a probe proving the predicate can fail — and the no-parallel-
  channel guard for boot notifications), plus the two About panel repaint-discipline tests. The
  floor pairs are covered (80×24 works; 79×23 refuses cleanly like every other surface), and
  `ctrl+b` enters the documented-keys guard with no edit to it. Full-suite run note: the last
  timing-gated editor test flaked twice under concurrent suite load on this box (a second agent
  session was verifying at the same time); it passes in isolation and in the final 1081-test
  clean run. **Dependencies unchanged: `textual==8.2.8`, `rich==15.0.0`.** DBus/notification-daemon integration, toasts/animations
  and tray-icon protocols stay **parked** (§5's reasoning unchanged — this phase is what makes
  the daemon trigger unlikely to fire); there is no per-app grouping or filter by design (the
  history is bounded small, and inventing navigation for ≤100 rows is the second framework §13
  refuses).

## P12 — Terminal conformance & hardening (2026-10-10)

* **The xterm-ops conformance subset is now a recorded, executable contract**
  (`tests/test_term_conformance.py`: 31 named rows, driven by 15 test methods): each is a byte
  stream → asserted *model
  state* (P10's golden harness reused verbatim), re-run chunked (1/2/7/4096 + empty-feed pauses)
  **and sliced at every byte boundary**, so "any split lands on one model" holds per-case, not just
  in aggregate. `SubsetRowCoverageTest` pins the case list against the declared row ids both ways
  (the table cannot silently shrink); `EscapeFloodTest` replays a seeded escape/half-sequence flood
  at model scale (bounded grids, `pending_bytes` under cap, `reset()`→GROUND, chunk-invariant);
  and a paired control (`TheSubsetDetectsABrokenParserTest`) *fails* if a consuming parser regressed
  to a leaking one. A colour program was **recorded from a live PTY** on this box
  (`tests/fixtures/term/colour-program.raw`) and pinned to replay chunk-invariant with truecolour and
  256 claims intact as data.
* **Two parser/model defects, fixed in `nhsd/term`, not the renderer.** **SGR `58`/`68`
  (underline foreground/background colour) did not consume their extended-colour arguments** — real
  xterm parses `58;5;n`/`58;2;r;g;b` as an argument group and applies nothing the cell model stores,
  but the pre-P12 parser skipped only the lead and then mis-read the trailing numbers as
  **blink/italic/dim on every following cell** — the exact corruption class the recorded htop stream
  taught for `> 4;2m`. Fixed by routing `58`/`68` through the *same* `_sgr_extended` consume-and-
  validate walk as `38`/`48` (a `discard=` flag), with four named regression rows and the colon form
  confirmed already-correct. Malformed args drop the rest of the sequence — one grammar, one refusal
  rule, seen from the ignore side too.
* **Truecolour and the colour tiers, proven against the recorded stream**
  (`tests/test_term_colour_tiers.py`, 19 cases): the model stores every claim as data (an off-cube
  triple like `(255,128,0)` survives untouched — no approximation is even representable); the
  renderer passes a triple through **only** at the truecolour tier, maps it to the exact squared-RGB
  **argmin of 256** at `EIGHT_BIT`, and collapses everything to the **nearest of 16** at the 8-colour
  floor — never producing a raw-RGB `ColorType` below truecolour (P6's standing wire rule, applied to
  the *child's* paints, asserted over every cell). `child_terminal` is pinned to the §11-P11 tier
  table; a control distinguishes an index answer from a leaked triplet so the downgrade gate can
  fail.
* **A child's OSC 52 now reaches P9's clipboard — through the same single bounded seam, validated as
  untrusted input first** (§9). `osc52.decode_request` is the seam's read half (still no second
  `\x1b]52` writer — the architecture guard proves it): it refuses a query (`?`), malformed base64,
  a bad clipboard selection or an empty payload *before* forwarding, and decodes valid text with
  `surrogateescape` so binary content round-trips byte-exact. The surface drains the model's OSC ring
  each hop and hands only a validated text to the view → the unchanged `app.copy_to_clipboard`; the
  64 KiB cap and refusal-by-size stay the seam's *single* decision, so a 70 KiB child request (valid
  under the parser's 128 KiB frame bound, over the clipboard cap) is refused whole, never flooded.
  `tests/test_term_child_osc52.py` (13 cases) covers decode, routing, a bounded burst, and a **real
  pty child** writing valid/oversized/query/malformed requests through the actual `TerminalView`.
* **A real P11 integration regression, caught by the wire and fixed: dragging a text selection over
  the terminal crashed in Textual's compositor.** The surface's scrollback counter was a public
  `scroll_offset` property returning an `int`, but `Widget.scroll_offset` is a contract returning an
  `Offset` that feeds the drag-selection maths — a selection drag raised `TypeError: … 'Offset' +
  'int'` inside Textual's reactive watcher (reproduced on the real PTY, and *only* for this widget:
  the panel, Files/System and the editor drag-select cleanly). The count is renamed
  `scrollback_offset`; the inherited property is left intact, `test_architecture`'s
  shadowed-internals guard now bans the `scroll_offset` name beside `_render`/`_name`, and
  `test_term_widget` gained a real-mouse drag-and-copy regression test plus a property-contract test.
* **Long-run stability and pathological input, on the wire.** The harness's `p12_section`
  (`--p12-only`, checks **144–178**) runs a sustained busy child, a **676 KiB escape-flood +
  half-sequences** through the real widget, and `ctrl+w` group termination at **both required
  `TERM`s**, plus the three-tier colour run and the four-way child OSC 52 — asserting fd/thread
  bounds, terminal restored at every boundary, `q` exit 0 and zero zombies. `tests/test_term_stability.py`
  (5 cases) mirrors the sustained/pathological/leak/group claims with real ptys inside `make test`
  (open→close cycles leak nothing; the flood stays bounded and the shell returns functional; `ctrl+w`
  kills a nested process group and the master fd comes back).
* **Suite: 966 → 1022 tests** (conformance 15, colour tiers 19, child OSC 52 13, stability 5, widget
  +4), whole-suite green on this box; the full real-PTY sweep (checks 1–178) is green with no
  zombies. **Dependencies unchanged: `textual==8.2.8`, `rich==15.0.0`; no new dependency.**
  Image protocols (sixel/kitty) and *full* xterm compliance stay **parked** (P10 refuses pillow; the
  subset table is the contract); the §13 "Real terminal emulator" item is **delivered** except those,
  finalising the P10/P11/P12 terminal project.

## P11 — Terminal widget integration (2026-10-09)

* **The window learns to read a screen: `ctrl+t` is now the P10 model, painted.** `apps/terminal/
  surface.py` mounts `nhsd.term` as **one bounded widget** — the pty reader's bytes go to
  `Parser.feed()` verbatim (no scrubber in front of a parser), rows render as `Strip`s through
  `render_line` (rows are cells, never per-cell widgets — a test counts the surface's children:
  zero), and a repaint is *diffed* against the model's own `snapshot()` before anything is
  signalled: bytes that change nothing never wake the compositor, Textual coalesces the rest into
  one repaint per frame (§8, §11 P11's own wording). Attributes keep their styles and palette/
  truecolour data on the strip, `?25`/DECCKM/DECKPAM/bracketed-paste states are *honoured* (P10
  tracked them for this), the alternate buffer renders as its own canvas, and the child's OSC 0/1/2
  title becomes the window title (record → title bar → taskbar; an empty title restores
  "Terminal"). The whole P7 window contract — open, `ctrl+w` close through the single path, the
  shell's `exit` closing the window, failed-spawn visibility, the hidden-workspace keep-alive —
  now runs **twice per test**, pinned identically on both faces (`TerminalWindowScreenModeTest` /
  `TerminalWindowLineModeTest`).
* **Keys leave as the classic bytes the wire can carry** (§7's lesson, applied): CR for Enter,
  0x7F for Backspace, `ESC O A` for an arrow in DECCKM application mode and `ESC [ 1 ; 2 A` under
  Shift, the xterm tilde/SS3 families for insert/delete/page/`f1`–`f12`, control bytes for
  `ctrl+letter` and the classic 0x1C–0x1F punctuation, UTF-8 for printables, `ESC [ 200~ … 201~`
  paste **only when the child asked**. What the desktop promised globally stays the desktop's —
  `ctrl+w`, `shift+tab`, the workspace pair, `ctrl+delete` — and the phase records every key it
  does not forward rather than quietly swallowing it. `pilot.press` proves routing; the harness
  proves the wire (its DECCKM check feeds real terminal bytes and asserts what the *child*
  receives). Two ownership facts the wire, not the pilot, discovered: the app's priority `q`
  stole every printable `q` from the surface until `ScreenSurface.check_consume_key` claimed
  printables exactly as the line `Input` and the editor `TextArea` do (vim's `:wq` had been
  quitting the *desktop*); and 8.2.8 delivers the ring's chords natively — `\x1b[5;2~`/
  `\x1b[1;2F` decode to `shift+pageup`/`shift+end` — so paging needs no special input path,
  only a paint signal that counts the offset as content (the diff-before-signal comparison
  originally treated it as focus churn; headless `render_line` answered while the real screen
  never moved — now pinned by a paint spy).
* **Resize is one fact:** the surface's measured geometry drives `TIOCSWINSZ` and `Screen.resize`
  in one synchronous step, and the spawn takes its initial size from the window's record — the
  phase caught and fixed a **vanishing-first-line bug** (a 1×20 placeholder scrolls a fast child's
  opening `print` off a one-row model permanently; the same cancellation race quietly eats P7's
  fds too: a spawn cancelled mid-fork closed master/slave into numbers the *next* launch
  recycles — `launch_pty` now shields the handoff, `close_pty`/`shutdown` signal before closing,
  and teardown unregisters before it closes). `stty size` follows a drag on the wire, measured.
* **Colour and `TERM` per the §6 tier, honestly:** the renderer downgrades the child's attrs to
  the host's detected capability — truecolour passes through only when detected, RGB becomes the
  nearest of 256 at the 256 tier and the nearest ANSI at the 8/16 floor, and the child's `TERM`
  is capped by the same rule (`xterm-256color` at 256-and-up, `xterm` at the floor, `COLORTERM`
  only at truecolour) — P10's "the model claims xterm-256color, the tier is P11's" resolved
  explicitly, nothing raw-RGB below a truecolour host (P6's standing wire rule, one layer down).
  The claim is readable in the status line (`7×46 · xterm→8-colour`, §7's capabilities idea
  surfaced where it is used).
* **Scrollback is a fixed 2000-row ring** fed through the model's documented `scroll_out_hook`,
  main-screen only (the alternate screen is not history — pinned), paged by `shift+PageUp/
  PageDown`, jumped by `shift+Home/End`, and any forwarded keystroke returns to live; the pump
  queue is capped (1 MiB, bounded synchronous drain, bytes never dropped) and §11 P11's 5 MB
  escape-heavy replay runs through the actual widget path: **p95 loop reaction ~20 ms against
  Textual's own `SLOW_THRESHOLD` (500 ms)**, with the paired control that blocks the loop and
  *must* be noticed.
* **5b-lite stays shipped** as `terminal.mode = "line"` — the untouched P7 window (bounded log,
  escape filter, `TERM=dumb`), proven on the real wire as the config path; the phase's decision,
  as required, recorded either-way-honest. `nhsd/term/` stayed pure (its own boundary tests
  green; nothing outside it imported pty/asyncio — the *consumer* holds that side) and P10 shipped
  no defect that blocked integration, so `nhsd/term/` has no source changes in this phase.
  Suite: **913 → 966 tests** (the window contract doubled across faces, the raw-route/child-env/
  byte-write launcher cases, 35 headless widget cases, the replay gate + control); the real-pty
  harness continues the numbered sweep with checks **115–143** (`--p11-only`), both required
  `TERM`s + the 5b-lite session — the full sweep (checks 1–143, 162 PASS / 0 FAIL) is green on
  this box with fds flat and no zombies. Dependencies unchanged:
  `textual==8.2.8`, `rich==15.0.0`.

## P10 — VT screen model & parser (2026-10-09)

* **The terminal project's pure core ships: `nhsd/term/`** — §11-P5's 5b "documented VT100
  subset", part 1 of the P10/P11/P12 split: a **screen model + byte-stream parser in pure
  Python, zero Textual imports, zero pty contact, zero new dependencies** (§10's stack is still
  exactly `textual==8.2.8` + `rich==15.0.0`). `attrs.py` keeps rendition **as data** (palette
  index, tagged truecolour, style bits — `38;2` stores the triple, resolves nothing);
  `screen.py` is fixed `rows × cols` grids of frozen cells × two buffers — cursor with the
  VT100's **deferred wrap**, inclusive scroll region, tab stops, alternate screen, separate
  DECSC/DECRC and `?1049` save slots, background-colour erase, titles, bounded OSC ring and
  response queue; `parser.py` runs the state machine (C0/ESC/CSI/SGR/OSC/DCS/APC, incremental
  UTF-8, DEC special graphics from the VT100 guide's Table 3-9, cross-checked against this box's
  own `infocmp` acsc). No `apps/terminal`, WM, or widget file was touched — P11's contract.
* **The subset table is the contract, and it is executable** (`architecture/10-terminal-screen-model.md`):
  every row — cursor modes, SGR incl. 256/truecolour, erase/insert/delete, regions, tabs,
  alt-screen + save/restore, key-modifier *state* (DECCKM/DECKPAM/2004/2026 for P11), OSC
  titles + ring pass-through, DEC modes honoured vs deliberately ignored (no `?3` resize, no
  mouse, no DECSLRM, DA1/DA2 unanswered — each justified) — has a golden byte-stream →
  asserted-model-state case in `tests/test_term_model.py`, and `SubsetTableRowCoverageTest`
  fails the suite if the table and the golden cases drift apart in either direction.
* **Chunk-invariance, the phase's core property, proven four ways:** every golden stream, a
  torture composite and each recorded fixture fed whole, in 1/7/4096-byte chunks and with
  empty "pause" feeds lands on one `Screen.snapshot()`; every single-byte split point of the
  torture stream and of UTF-8 strings is checked; seeded `FuzzTest` streams keep the equality
  with `validate()` after every chunk and random mid-stream `resize` calls. Malformed input is
  refused, never raised: over-limit params/floods ignore the sequence whole, an over-cap OSC
  is **consumed to its terminator but refused entirely** (§11-P9's discipline as a parser
  bound), CAN/SUB cancel, ESC mid-string re-frames, invalid UTF-8 replaces.
* **Memory bounded by the model's own dimensions** (§8): grids are `rows × cols × 2 buffers`
  and never more; caps on CSI bytes/groups/values, OSC (128 KiB — P9's clipboard cap on the
  wire so P12 fits), combining marks (8/cell), title (256), ring (32), responses (64), and the
  width cache self-clears at 4096 keys. `Screen.validate()` asserts them all after every feed;
  `parser.pending_bytes` states the transport's bound honestly.
* **Real programs, recorded not pretended:** `vim` (startup, 30-line insert, `:set number`)
  and `htop` captured through `script(1)` on this box at 24×80 `TERM=xterm-256color`, trimmed
  to wire bytes, checked into `tests/fixtures/term/` — P10's tests open no pty. They replay
  bounded and coherent in every chunking; at each stream's final `?1049l` the model holds
  vim's status line and bright-blue tilde rows (palette 12 *as data*), htop's per-CPU meters.
  The capture caught a real misdispatch before any test: htop's `CSI > 4;2m` would have applied
  SGR 4+2 underline-dim to everything after — now the `<>?=` marker bytes route whole sequence
  families (`CSI < …M` can never execute as DL, pinned).
* **`TERM` decided, honestly: `xterm-256color`** — the plan's "reuse xterm claims deliberately"
  branch, because a bespoke `nhsd-vt` needs terminfo installed where children run, a packaging
  concern that is P22's, not a library's; the table *is* the xterm-family subset, and every
  deviation is a named row (no DECSLRM/rectangles/`?3`, unanswered DA, `21`-as-bold-off,
  capped combining). Exported as `nhsd.term.TERM`; P11 sets it plus `COLORTERM` per the §6 tier.
* **Gate 4 measured on the SBC** (aarch64 Cortex-A55, Python 3.13.5): **1.05 MB/s** best-of-3
  on a deterministic ~1 MB text+SGR+addressing corpus, floor **0.5 MB/s** — and it can fail:
  the naive first implementation measured **0.47** below it (profiled: a million blank-cell
  allocations per megabyte; shared frozen blanks + slice-fill erases + a C-speed ground scan +
  an ASCII fast path doubled it with the identical tests green), `make bench-term` re-measures,
  and `test_the_floor_can_fail` asserts the machinery rejects an impossible bound (§8: a gate
  that cannot fail is not a gate).
* **Purity pinned at both layers** (gate 5): `TermPurityTest` scans every `nhsd/term` file
  against an exact import allow-list and bans `open`/`eval`-class calls — with a breach-shape
  probe proving the detector fires — *and* runs a fresh interpreter that imports the package
  and asserts `textual`/`rich`/`pty` never entered `sys.modules`: the gate's own `python -c`
  words, executed literally. Static scans read what an import line says; the clean-process
  check reads what importing actually loads — the two can disagree (dynamic imports), so both
  run.
* **Suite: 846 → 913 tests.** `tests/test_term_model.py` (52), `tests/test_term_fixtures.py`
  (8), `tests/test_term_bench.py` (3), `test_architecture` +4 (`TermPurityTest`). Whole suite
  green on this box; dependencies unchanged; `make bench-term` joins the Makefile targets.
* **Deliberately not here:** no widget, no rendering, no keyboard path, no pty I/O, no
  scrollback (P11's fixed ring; `scroll_out_hook` is its feed), no sixel/images, no mouse
  reporting, no OSC 52 *interpretation* from children (P12 wires the ring to P9's seam), no
  conformance sweep (P12). **P11 (widget integration) and P12 (conformance/hardening) remain
  future work** — P11's gate opens because P10's is green.

## P9 — Clipboard integration (2026-10-08)

* **One bounded OSC 52 seam, and it is Textual's own channel.** `nhsd/util/osc52.py` (pure stdlib
  `base64`, no Textual import, added to the architecture test's util-purity list) builds the exact
  `ESC ] 52 ; c ; <base64> ST` sequence and writes it through `app._driver.write` — the same
  driver queue 8.2.8's renderer and its own (unbounded, **BEL**-terminated) `App.copy_to_clipboard`
  use. `NhsdApp.copy_to_clipboard` therefore *overrides* the framework method, which is what every
  framework-originated copy already calls (the focused `TextArea`/`Input`'s `ctrl+c`, the screen's
  mouse-selection `copy_text`, the `super+c` aliases): capped, ST, and an oversized payload is
  **refused whole** — no sequence exists to send, nothing truncates into the user's clipboard
  (§11's "stated, tested refusal"). An architecture test greps the package to prove no *second*
  OSC 52 emitter can grow beside the seam, and pins that `osc52` names no stdout, no `print`, no
  `os.write`. UTF-8 with `surrogateescape`: the odd byte a filename carried in is the byte that
  leaves; the base64 alphabet carries no CR/LF/ESC, so copied content cannot forge the framing.
* **The cap is 64 KiB of payload** (`MAX_CLIPBOARD_BYTES`) — not a new number: §11 P7's
  `SESSION_TEXT_CAP` is the desktop's existing verdict on one bounded burst over this wire, and
  §8's cap-output rule is satisfied by construction (one WriterThread item, worst case ~87 KiB on
  the link; measured in a running app at **1.31 ms** to build and emit one maximum copy — 87,393
  bytes of wire — **0.93 ms median / 1.03 ms max** across a 20-copy burst, worst loop heartbeat
  gap **11 ms** against Textual's 500 ms slow boundary — §13's "keep tiny bounded operations
  inline where the architecture says they are safe"). Refusals and successes notify
  through the **notification service**, by *size* only ("Copied 65,536 bytes", "Selection is
  65,553 bytes; the clipboard carries at most 65,536") — clipboard content never enters a toast
  body, a log (`osc52` produces zero log records, pinned by test), the session file or any disk
  state; accepted text still lands in 8.2.8's own in-memory paste register so the delivered
  `ctrl+v` keeps working, refused text does not.
* **Copy sources are exactly the selections 8.2.8 really has** (the investigation the plan
  demanded, recorded in full in `architecture/09-clipboard.md`): `TextArea.selected_text` (public,
  endpoint-order-independent, newline/Unicode exact, `''` when empty), `Input.selected_text`, the
  screen's drag-selection over `ALLOW_SELECT` content — and *no* text selection on `DataTable` or
  `Tree`, because 8.2.8 sets `ALLOW_SELECT = False` on both, which is why Files copies the
  **cursor row** P4 already models: `c` the path, `C` the name, measured to bind on `"C"` — the
  classic wire's Shift+C is the byte `'C'` and that is the key name, not `upper_c` (§0 P6's rule
  caught this one *before* shipping). No selection framework was invented; no editor chord was
  re-made either — `ctrl+c` in the editor is the `TextArea`'s own binding feeding the seam. The
  one addition is a guard on `ctrl+x`: 8.2.8's cut deletes *then* copies, so with a cap an
  oversized cut would destroy what it refuses to carry; `EditorView` reclaims the chord (the P6
  priority mechanism) and asks the seam's size question first — refused means the buffer is
  untouched, proven headless and on the wire.
* **Paste stayed paste (§11's own rule).** The driver's bracketed-paste frames (`ESC [ 200 ~ …
  ESC [ 201 ~`) written into a real pty's input channel land in the focused `TextArea`/`Input` as
  ordinary text — verified in the harness, asserted down to the disk file the dirty buffer did
  *not* touch. No OSC 52 query, no clipboard polling, no daemon, no X11/Wayland, no `pyperclip`:
  the dependency set is still exactly `textual==8.2.8` + `rich==15.0.0`. The phase's key audit
  also corrected two stale *quit* claims (README, `TooSmallScreen`): on this Textual, `ctrl+c`
  copies or hints, it does not quit — `q`/`ctrl+q` do.
* **Suite: 816 → 846 tests.** `tests/test_clipboard.py` (29): the encoding asserted as complete
  byte sequences with a hand-derived control case, ST-vs-BEL pinned, sizes/cap-boundary/oversize
  as data, the `emit` contract against a real `Driver.write`, and every copy source driven through
  the real desktop with `app._driver.write` captured — the escape test *fails if the base64 is
  wrong*, which is the §11 gate's own wording. `test_architecture` +1 (the one-seam guard), the
  app.py size floor moved 160 → 190 for the one method that must live on the `App` class, and the
  keyhelp table grew its honest `ctrl+c` line.
* **Real-pty harness: 92 → 129 checks** (fifteen numbered checks per required `TERM`, plus
  terminal-restore and no-write-to-disk annotations and the closing zombie gate): every
  clipboard claim is decided on the **raw bytes received on the PTY output channel** — clear
  before the action, locate the OSC 52 sequences (a BEL-tolerant finder, so a regression to 8.2.8's
  BEL writer cannot pass silently), base64-decode, compare byte-exact. Files path/name copies with
  Unicode and spaces; the editor selection with its newline; the guarded cut's bytes *and* an
  unchanged file on disk; a prompt `Input` copy; the 64 KiB maximum payload carried whole with the
  palette answering keys right after; one byte over refused with **zero** sequences on the wire
  and the size named on screen; an oversized cut refusing with the buffer intact; twenty keyboard
  copies flat on the desktop's fd/thread counts; `q` → 0 → session file → restart → restored Files
  window → `q` → 0; terminal restored at every boundary; no truecolour at the floor; no zombies.
  The harness also gained a `--p9-only` entry so the section can re-run without the full sweep.
* **Deliberately not here:** no OSC 52 read-back (nothing could prove the round trip), no
  clipboard history (§13 keeps that deferred), no copy-from-toast (P8's printed power command
  waits for the notification history to grow an action — P13's seam), no drag-selection beyond
  what 8.2.8 already provides. **P10 (VT screen model), P11 (terminal-widget integration) and
  P12 (conformance hardening) remain future work** — P9 only guarantees that when P12's child
  programs want OSC 52 in "the same plumbing", the plumbing exists and is one bounded seam.

## P8 — Session survival & power (2026-10-08)

* **§7 mitigation 1 is now a command: `nhsd-tmux`.** `nhsd/tmux_wrapper.py` (the second declared
  `[project.scripts]` entry — `tests/test_architecture.py` pins the two-door set exactly) execs
  `tmux new-session -A -s nhsd -- <this interpreter> -m nhsd`, *only* when tmux is on PATH and
  `TMUX` is unset; every other case (no tmux, already in a pane, or an exec that fails) simply
  runs nhsd, so the wrapper is insurance, never a point of failure (§6's degrade rule). `-A` is
  the resume: re-running the wrapper after a drop — or after a killed desktop — re-joins the
  live session instead of stacking a second one. The desktop command is `sys.executable -m nhsd`,
  not PATH's `nhsd`: inside a tmux server the pane's environment is the server's, and §14's
  consequence 9 (the two doors must not disagree about the interpreter) outranks the literal
  word after `--`. Measured on the real wire: detach ends the client 0 with the tty restored
  while the pane process goes on living; the next attach finds the *same pid* painting the same
  desktop — no session file involved, nothing killed, nothing nested (`make run-tmux` too).
  `ServerAlive` client advice was already in the README (§7's mitigation 2; verify, don't
  rewrite — now pinned by a test that reads the README).
* **Restart desktop is the quit path with a remembered answer.** `NhsdApp.restart_requested` is
  the whole new mechanism: the session menu's affirmative arms it, `action_quit_desktop` runs
  unchanged (dirty-changes veto included — "stay" *unarms* the restart, a quit-any-way saves
  first), and `__main__` then re-execs `sys.executable -m nhsd` with the original argv after the
  clean exit: fresh interpreter on the same tty, windows restored from the session file, the
  surrounding shell/SSH/tmux session untouched — §7's stated purpose, tested inside a live tmux
  session (the proof the image is new is a second debug boot marker in the cache log;
  `os.execv` keeps the pid). Not a palette entry (§14 P3: the palette lists apps; the doc says
  palette-free): `ctrl+delete` — verified to reach the screen past TextArea, Input and the
  workspace's own key history, measured: 8.2.8 binds that chord nowhere (`_ansi_sequences.py`
  maps `\x1b[3;5~`; the classic wire carries it) — plus the taskbar's `⏻ session` button.
* **Power actions without power.** Suspend/reboot/power off are argv data in one table
  (`launcher.POWER_ACTIONS`: `loginctl suspend`, `systemctl reboot`, `systemctl poweroff`),
  executed by the launcher like any other batch child. The confirmation dialog *names the
  machine* (§7) in title and question; a refusal — forced in tests with a scripted-PATH
  `systemctl` that exits 1 and a PATH nothing can be found in — lands as a notification
  printing the exact command for the user ("run this yourself: systemctl reboot"), the desktop
  staying up and taking keys. Never a retry, never elevation, never a password prompt (§9);
  copy-to-clipboard of the printed command is P9's seam and was left exactly there. One
  read-only run of the *real* `systemctl` (`is-system-running`) proves the plumbing against the
  actual binary; nothing on this box was asked to change state.
* **The architecture guard gained its first amendment, pinned per name.** §5's "argv is executed
  in exactly one place" is about the desktop's *children*; the launch boundary (`__main__.py`,
  `tmux_wrapper.py`) may `os.exec*` — a replace, not a spawn, nothing to track or reap — and
  nothing else: `os.system`, `os.popen`, `spawn*`, `create_subprocess*` and `import subprocess`
  still offend in those same files (a new probe test proves the exemption cannot smuggle a
  child in, and that `os.execv` outside the boundary still fails the build). `app.py`'s size
  guard moved 150 → 160 with one documented line added to `NhsdApp`; the `python -m nhsd` door,
  the `make` targets, the README ("Surviving a dropped session" is the section §0-P7 pointed at
  and did not exist) and `widgets/keyhelp.py` grew the P8 lines.
* **Suite: 779 → 816 tests**, all stdlib `unittest`: `tests/test_survival.py` (36 — the wrapper's
  exact argv and every decision branch with exec mocked and one real fallback subprocess run that
  never touches a live tmux server, the menu key from every focus sink, restart's save/veto/flag
  dance against the real app and the real session file, forced refusals against real child
  processes, the README docs that must not drift); `test_architecture` +1 (the boundary probe);
  floor cases `(80, 24)` / `(79, 23)` unchanged. Real-pty harness: P8 section, checks 77–84
  (whole-run total 82 → 92; the P8 section runs at the `TERM=xterm` floor) —
  wrapper boot into a real session named `nhsd`, detach survives, live re-attach (same pane pid),
  restart inside the session, refusal printed on the wire with keys still arriving, a SIGKILLed
  client (the dropped link, finally-blocks and all) leaving the desktop re-attachable and `q`
  then ending cleanly with the tty restored, no nesting inside a pane, no zombies; terminal
  restored at every boundary. Dependencies: still exactly two.

## P7 — Desktop lifecycle, workspaces, session persistence + terminal (2026-10-07)

* **The terminal is now a window, not a door.** Selecting Terminal opens an ordinary NHSD window
  (`apps/terminal`, rewritten) with a real shell running on a real pty behind it: `LauncherService` grew
  `launch_pty`/`write_pty`/`resize_pty`/`close_pty` (`pty.openpty()`, master on the event loop's
  `add_reader`, child in its own session and process group, `TERM=dumb`), so argv still executes in
  exactly one place and pty launches are tracked, group-killed and reaped by the same `Launch`
  machinery as every other run (§5). Output is scrubbed of escapes into a capped `RichLog`, input is a
  line at a time, and a resize re-issues `TIOCSWINSZ` — this is a *line* terminal by decision, not a
  half-built VT emulator (§0's P7 addendum owns the cost arithmetic). The child exiting closes the
  window through the single close path; closing the window SIGTERM→SIGKILLs the whole group and
  releases the master fd — no orphans, no zombies, verified over a real pty and by `/proc` in the
  tests. Measured against the box's real
  programs: `htop` and `vim` do not politely refuse `TERM=dumb`, they paint cell-diffs that arrive as
  bounded line *content inside the window* — the desktop frame never leaves the screen either way, and
  `App.suspend` appears nowhere in `apps/` or `shell/` (architecture test pins it), so selecting
  Terminal can no longer abandon the desktop.
* **Workspaces are real, and switching is one visibility pass.** `WindowRecord.workspace` + `WindowManager.switch_workspace`/
  `move_to_workspace`/`set_workspace_count`/`windows_on`; the taskbar shows the active workspace's
  windows with a `ws n/N` indicator; `alt+1..9` switches on kitty-protocol clients and
  `ctrl+pageup`/`ctrl+pagedown` on the classic wire (measured: `alt+digit` has no classic encoding,
  §0); `shell.workspaces` (1–4) is a live setting through the existing config bridge. The mechanism is
  §4's minimise (`display: none`), not mount/unmount — 8.2.8's `remove()` destroys composed children
  and leaves `is_mounted` stale-True, so unmounting would delete exactly the state the switch promises
  to keep. Z-order survives hidden (a WM-side `_stack`), focus is remembered per workspace, and the WM
  remains the only authority: the DOM learns visibility and nothing else.
* **The session file: `~/.local/state/nhsd/session.json`, and it is trusted like any other input.**
  `services/session.py` writes atomically (temp + `os.replace`, 0600 file in a 0700 directory), reads
  under a 256 KiB size cap, and re-validates every element — unknown app, wrong type, broken half,
  newer schema version — before it can affect a boot; garbage degrades to an empty desktop with a
  warning, never a crash (tests boot the desktop from six kinds of broken file). Save is write-on-change
  on a 2 s debounce plus a synchronous write on the quit decision and on unmount — the *decision* is
  what the §11 gate measures, so no debounce window can eat it. Windows whose body implements
  `save_state`/`load_state` (§3's hook protocol, duck-typed like `close_requested`) carry their state:
  the editor persists path, cursor and — up to 64 KiB — the dirty buffer itself, restored dirty.
  Oversize dirty buffers cannot ride silently: the quit dialog names them, quitting anyway says so in
  the next boot's notifications. Launched-command windows are run output, not state, and never persist.
  `AppSpec.workspace` (P2's pin) is honoured: a restored pinned window lands in its workspace.
* **One shutdown path, one veto.** `NhsdApp.action_quit_desktop` is where `q`, `ctrl+q`, SIGINT-adjacent
  signals and every future "logout" arrive; the active screen may veto (the dirty-changes dialog —
  §5's per-window guard grown to desktop scale), and its "yes" runs the save-then-exit the same
  function describes. Signals (`SIGHUP`/`SIGTERM`, e.g. a dropped SSH link already wrapped in tmux)
  skip the dialog — nobody is left to answer — but share the identical teardown, which is what keeps
  the mechanism one, not two. Tests killed the real harness process with `kill -9` and relaunched:
  same windows, same dirty text, exit 0 — §11's gate wording followed literally.
* **Suite: 730 → 779 tests**, all stdlib `unittest`, none touching the real `$HOME` (session suites
  point XDG at throwaway dirs); `test_session.py` (32: service discipline, restore, veto, caps) and a
  rewritten `test_terminal.py` (34: real pty children + the window's lifecycle, including the close-
  during-spawn race and the switched-workspace kill attempt that must *not* kill) join the architecture
  guards (no `pty`/`subprocess` outside the launcher service, `App.suspend` unreachable from UI, the
  banned-widget-attribute list grown by `_closed`). Real-pty harness: 58 → 82 checks at `TERM=xterm`
  and `TERM=xterm-256color`, terminal restored at every boundary, fd/thread counts flat (the harness's
  own included), no zombies.
* **The real-pty run earned its keep: it caught three product bugs the headless suite structurally
  could not see**, and each is fixed and pinned. (1) A focused Files `DataTable` — which *is* a
  `ScrollableContainer` in 8.2.8 — bound `ctrl+pageup`/`ctrl+pagedown` as page-left/right and silently
  ate the workspace chords; they are priority screen bindings now
  (`test_workspace_chords_survive_a_focused_table`). (2) Pressing the *already-active* window's border
  made Textual drop keyboard focus while the WM's active-window early-return skipped re-asserting it —
  the branch re-focuses now (`test_clicking_the_border_of_the_active_window_keeps_the_keyboard`).
  (3) The cascade counter never rewound, so windows after the first round landed further down-right
  than §4's geometry describes; an empty desktop restarts it (`test_cascade_restarts_when_the_desktop_empties`).
  The harness's own drag encoding was wrong too — mode-enable bytes written into the app's *input* are
  keystrokes, not a protocol switch — now raw SGR events only, and the corner drag measurably resizes
  the pty (the child's `stty size`: 6 46 → 12 54). The terminal's `Input` needed 8.2.8's
  `-textual-compact` class (via `add_class`; the constructor kwarg is dropped): with the tall border
  and a `height: 1` override, its content region was zero rows and the hint line never painted on a
  real terminal at all.
* **Docs:** README gains the P7 sections — workspaces, terminal limits, session recovery, and the §7
  disconnect-survival docs (tmux + `ServerAliveInterval`) the phase asked for; `architecture.md` §0's
  P7 addendum carries every measurement above, §3/§4/§5/§6/§7/§11 carry the delivered-shape notes.

## P6 — Editor, settings, theming (2026-10-07)

* **`apps/editor` is textual's `TextArea`, not a re-derivation of one.** Open (`ctrl+o` + the existing
  `PromptScreen`), edit, save (`ctrl+s`), save-as (`ctrl+shift+s`), new-file-on-name-that-does-not-exist
  yet — the whole phase with no tree-sitter, no LSP, no custom text widget (§10's trigger for
  `tree-sitter` was not pulled). The §11 P6 gate — *editing a 5 MB file does not block the UI event
  loop* — measured honestly first and only then shipped: `load_text` on the gate file (5 MB, 314k
  lines) costs **3.1 s on the loop**, and two of textual 8.2.8's hot paths turn out to be O(document)
  *per keystroke*: `WrappedDocument.height` re-summed by every rendered line (~0.9 s/key) and
  `DocumentBase.get_size` re-scanning max line width every refresh (~0.26 s/key). The phase's "very
  small adapter" is exactly those two caches (`apps/editor/text_area.py`, ~100 lines: a height cache
  invalidated with the wrap, and an incremental width multiset), installed by `__class__` upgrade with
  exact-type guards so a future Textual that fixes them turns the adapter into a no-op. With it:
  ~0.15 s keys on the gate file; the chunked feed (128 KB/hop) keeps p95 loop reaction inside
  Textual's own 500 ms `SLOW_THRESHOLD` throughout open and save — asserted with the §8 heartbeat
  instrument, and the save side additionally proves the write runs on a worker thread against a
  simulated slow (0.3 s) disk.
* **Saving is atomic by §6's rule, and a failed save cannot eat the original.** `FileService.save_document`
  writes `.nhsd-save-*` in the destination directory, fsyncs, restores the original's permissions
  (0644 for new files), and `os.replace`s — truncation never happens, the temp file never survives a
  failure, and the write is guarded by §9's boundary like every other change (reads stay unconfined;
  a link inside the boundary writes through to its target, the link itself untouched). A dirty buffer
  closing (`ctrl+w`, the title-bar `x`, the taskbar) runs `WorkspaceScreen.close_window`'s single path,
  which now consults a generic `close_requested()` hook on the window body — the Save / Don't Save /
  Cancel decision is a `ChoiceScreen`, the existing dialog family grown to N answers rather than a
  second framework. Cancel leaves the window and the buffer exactly as they were; a failed Save does
  too. Opening a file that does not exist yet yields an empty named buffer that creates on first save;
  UTF-8 is strict (invalid bytes are refused, not mangled), and CRLF files normalise in the buffer and
  restore on save — round-trip tested.
* **`apps/settings` is the config schema wearing a UI (§6's "the settings app is the primary
  editor").** Rows come from `Config`'s dataclasses — every field gets one, grouped by section, each
  marked with its default-vs-override state; validation is `settings.validate()` itself, so the app
  cannot write a config file the next boot would not accept, and a refused edit touches nothing.
  Writes go through `ConfigService.save()` (overrides only, atomic, 0600), never hand-rolled JSON.
  `theme.name` cycles the discovered theme files; `theme.color_system` cycles the capability tiers.
  Live-apply is declared per row with its consumer named (`live` / `new window` / `new launch` /
  `restart`): clock/sweep intervals re-arm and the theme repaints on `config.changed` (the new Signal
  the config service owns, `attach_owner`-ed by the screen); panel toggles and the bounded history are
  honestly marked restart, and the Files paging knobs are marked for the *next* window.
* **`services/theme.py` makes themes files and the 8-colour downgrade real.** A theme is a flat JSON
  map of semantic colour names — Textual's own field names (`primary`, `surface`, `panel`, …), because
  the repo's CSS already speaks them through `$variables` and a second vocabulary would be a second
  system — with a *separate explicit ANSI map* per theme: on a standard/8-colour terminal the service
  builds the `Theme(ansi=True)` variant from that table, so no RGB approximation reaches a terminal
  that cannot show it. Built-ins live in `nhsd/themes/*.json`, user themes in
  `~/.config/nhsd/themes/*.json` and win by name; a malformed file is skipped with a warning, and an
  unknown configured name resolves to the default with one — never a crash, never a colourless desktop.
  Capability comes from Rich's detection (`TERM` *and* `COLORTERM`, via `Console.color_system`, same
  instrument as `--version`) and `theme.color_system` can force any tier; `TERM=xterm` now ships
  ANSI-named themes and the pty run proves no `38;2` truecolour sequence ever appears in its output.
* **The registry grew by exactly two lines (§3's rule, still true).** `editor` and `settings` are
  ordinary apps: specs in their own packages, palette entries, `ctrl+l`/`ctrl+g` (classic control bytes — the pty run rejected `ctrl+comma`, which only exists over the kitty keyboard protocol, and `ctrl+b`, which is tmux's prefix; §0 P6 addendum), the editor's priority-reclaimed `ctrl+w` (focused, that chord belongs to the `TextArea` — cut-word-left — and classic `alt+letter` proved equally unavailable on the wire; §0 P6 addendum), singleton
  windows. `DesktopContext` grew `config_service` and `theme` — §3's list of what an app may reach,
  not a new pattern; `NhsdApp` is still 149 lines and `main()` still owns `--config` (the running
  desktop saves through the service that loaded it).
* **Two 8.2.8 API facts landed in §0's addendum the hard way:** bindings are collected from the
  *class* `__dict__` — an instance-assigned `self.BINDINGS` is invisible and a dialog built that way
  answers nothing (caught in tests, not in the field), and `Widget._name` is an internal attribute
  whose shadow silently explodes in `compose()`. Also recorded: `IsolatedAsyncioTestCase` starts its
  loop with asyncio debug mode, which inflates every measured latency ~8× on the hot document paths —
  the timing gate runs the loop the way production does.
* **Deliberate limits (all of them §0's measurements, none of them accidents):** pathologically long
  single lines (>1 MB/line) stay slow *to edit* — 8.2.8's cursor math is O(line) and that is the
  framework's floor, so the advice is `Terminal`→vim; undo granularity is the `TextArea`'s own batching
  (its 2 s / 100-character / edit-kind checkpoints from `textual.document._history`); `Ctrl-Z`/job-control inside editor windows is
  P5's known sharp edge unchanged; the desktop's `q` does not run the per-window close guard (P7
  session-save is the phase that owns "what survives quitting", §11). Suite: **649 → 730 tests**
  (editor 35, settings-app 16, themes 29, an architecture shadow-guard, and the phase-marker subtitle pin),
  real-pty checks **45 → 58** —
  both required `TERM`s included, terminal restored at every boundary, no fd/thread/zombie growth.
  **No new dependencies**: `textual==8.2.8`, `rich==15.0.0` are still the whole list, themes are
  stdlib `json`, and the no-`yaml`/no-`platformdirs` guard tests pass untouched.

## P5 — Terminal / external programs (2026-10-05)

* **The phase's decision point resolved to 5a, and only 5a shipped.** `App.suspend()` hands the *real*
  terminal to one interactive program at a time; the desktop freezes for the duration and resumes when
  the program exits. No pty emulator, no VT100 parser, no tmux pane scraping was written — §11 keeps 5b
  (the `Terminal` widget) after P6 as its own multi-session project, and this phase did not pretend
  otherwise. §0's P5 addendum records every measured fact behind the choice.
* **`LauncherService.run_interactive` is now the only synchronous `subprocess.run` in the codebase**,
  and argv still executes nowhere else (§5, still enforced by `test_architecture.py`). The blocking call
  is the design: the event loop is *not running* while the child owns the tty, and there is no other
  honest way to give a TUI the terminal it talks to directly. The child inherits stdio (no pipes, no
  pump, nothing to cap), shares the desktop's process group (it must read *our* tty), and is reaped by
  `run` itself — a zombie cannot be represented in the result.
* **Everything inside the suspend window becomes an `InteractiveRun` result — nothing may raise out of
  it.** Measured: textual 8.2.8's `App.suspend` has no `finally` around its `yield`, so one escaping
  `KeyboardInterrupt` — which is what ^C *is* there, because the restored termios puts `ISIG` back on
  and the foreground group contains nhsd — would strand the desktop mid-suspend with no way back.
  Ctrl-C maps to `STOPPED`, exec failures to `FAILED`, and a `which` pre-check refuses missing programs
  *before* the desktop blinks out.
* **The capability check lives in the shell, the service stays UI-free.** `WorkspaceScreen` injects
  `_terminal_handoff` as an opaque callable: it checks `Driver.can_suspend` (False for the headless/web
  drivers, so the refusal is deterministic under `run_test`) *before* entering `App.suspend`, because
  the no-driver case no-ops silently and would otherwise run the child over an owned terminal. The
  refusal crosses the service boundary as the service's own `HandoffUnavailable` — `services/` still
  imports no `textual.app` (§2's test still passes, unchanged).
* **`apps/terminal` is a picker, not an emulator**: shell (`$SHELL`), htop, vim — three rows, missing
  programs `disabled` so the cursor cannot land on them (8.2.8 `ListView`/`ListItem`, verified), one
  note line that says plainly what will happen, and a status row for the outcome. Registered via the
  registry (`ctrl+t`), singleton like every other window. The first pty run caught the P4 trap
  repeated: a wrapped `height: auto` note silently clipped the third program row at the default
  48×12 — every widget in the view is now `height: 1` or `1fr`, which also fits the 32×8 minimum.
  And the shell check learned that Debian's `/etc/bash.bashrc` rewrites `PS1` even under a throwaway
  `$HOME`: what proves a shell runs on a pty is the line discipline's echo and the child pid in the
  process table, not prompt text. `NotifyService` and the system/files services were not needed by
  the gate and are unchanged; `session`/`theme` stay reserved.
* **Resize mid-run resumes coherently by construction**: the SIGWINCH handler is default while suspended
  (the *child* gets it and repaints), and `start_application_mode` posts a `Resize` from the real
  `shutil.get_terminal_size()` on resume — so §4's clamping runs against the size the user dragged to.
  SIGHUP during a run is deferred (the frozen loop cannot fire `add_signal_handler` callbacks) and exits
  cleanly the moment the child ends — asserted on a real pty. §11's "session file valid" gate item is
  N/A until P7: there is no session file yet, and the harness says so rather than testing nothing.
* **No new dependencies** (`textual==8.2.8`, `rich==15.0.0` — `pty`/`termios`/`fcntl` stayed in the
  harness, not in the app). Tests: 629 → **649** (`tests/test_terminal.py`, 20 — suspend/resume
  window bookkeeping, exit codes, not-found-before-handoff, busy guard, ^C/OSError/
  exception-inside-window all resume, a handoff whose `__enter__`/`__exit__` fails is still a result,
  gate refusals as data, reaping/no-zombie via `/proc`, batch-path isolation on signal and table,
  headless refusal through the real wiring, picker UI with disabled-skip and `$SHELL` handling).
  Real-pty checks: 34 → **45** (shell runs as a child pid with the pty's own echo, `exit` returns a
  repainted key-taking desktop, htop takes the tty with canonical mode off measured on the slave,
  `TIOCSWINSZ` mid-run resumes at the new size with the palette working, two cycles with no
  fd/thread growth, SIGHUP mid-run deferred-then-clean-exit-0, terminal restored, no zombies at any
  boundary).

## P4 — File manager (2026-10-05)

* **`services/files.py` grew into the phase's real service.** `DirectoryScan` is a resumable, bounded walk
  (`next_batch(n)` holds one open `os.scandir`; entries past `files.max_entries` are *counted*, not stat-ed,
  so the total stays truthful while memory and rows stay bounded — measured on a real 100,000-entry
  directory: 0.11 s for the whole pass, 2.9 s to create it, 0.57 s for the `rmtree` the trash avoids).
  `list_directory` is now the same code path with `count_rest=False`, so the one-pass and batched forms can
  no longer disagree about the cap.
* **§9 confinement as pure functions** in `util/paths.py`: `absolute`, `resolve`, `shorten`, `within`, and
  `confine(target, root, protected=…)` returning a `Confine` verdict with a *reason*
  (`outside` / `symlink` / `unresolvable` / `root` / `home` / `system`). Two comparisons, not one: the
  written path against the written boundary (refuses `..` traversal) and the resolved path against the
  resolved boundary (refuses a symlink that leaves) — comparing only the resolved pair would make every
  entry of a symlinked `$HOME` look like an escape. `FileService.guard()` is applied to every mutation
  (trash, rename, new folder, restore destination) and to no read: browsing is not confined, changing is.
* **The trash, not `rmtree`.** `move_to_trash` is `os.rename` into `~/.local/share/nhsd/trash/<stamp>-N/`
  with an `info.json` manifest (name, original path, kind, time), so a directory moves as one link update
  and its subtree is never walked. Cross-filesystem (`EXDEV`) is a refusal, not a copy — `shutil.move`'s
  fallback is exactly the recursive delete §11 forbids, and it is now banned by name in
  `tests/test_architecture.py::DeletionSafetyTest`, which parses every module in `nhsd/` and has its own
  probe test. `restore_from_trash`, `purge_trash_entry` (file → `os.unlink`, *empty* directory →
  `os.rmdir`, non-empty directory → **refused**) and `empty_trash` complete it. `create_directory` and
  `rename_entry` validate names (`.`/`..`/`/`/NUL/control chars/300 chars are refused) and never overwrite.
* **`DirectoryWatch`** — Textual's `FileMonitor` on **exactly one** directory: `set_path` replaces the
  monitor rather than calling `add_paths` (which only ever adds, and would quietly become a tree poll),
  `poll()` is drivable by a test, `rebase()` accepts the mtime step our own rename caused so it is not
  reported back as a third-party edit, and `stop()` runs on unmount. One `os.stat` per tick, asserted.
* **`apps/files/` is now the file manager** and still exactly three files (§2's cap). `view.py`: a
  `DataTable` that is bounded *and* paged (`files.page_rows` rows materialised, `,`/`.` between pages),
  sorting and filtering done in memory over what the worker already returned (2,000 entries sort in 1 ms),
  a scan advanced in `files.scan_batch` chunks with an `asyncio.to_thread` hop between each so the loop
  paints and takes keys throughout, and fifteen key bindings. `tree.py`: the navigation tree Textual does
  not give us — plain `Tree`, children added by hand on expand, one bounded scan per expansion,
  generation-stamped so a load that lands after navigation cannot write to the DOM, and labels built as
  `Text` because 8.2.8's `Tree.process_label` would render a file named `[b]bold` as `bold`.
* **`widgets/dialog.py` gained `ConfirmScreen`**, which §2 had reserved for this phase: a delete asks, and
  the question names the full path and the trash it is going to. A refusal happens *before* the dialog:
  asking permission for an action that will be refused trains the user to press `y`.
* **New settings**: `files.root` (the mutation boundary — absolute or ignored with a warning, the §6 rule,
  and the window opens inside it), `files.trash_dir`, `files.page_rows`, `files.scan_batch`,
  `files.watch_seconds`.
* **One P1 integration change, deliberately small.** `Window.focus_content()` gives the keyboard to a
  window's content (its `initial_focus()` widget, else its first focusable descendant, else the frame as
  before). Bindings resolve *upward* from the focused widget, so while the WM focused the frame every
  app-declared key sat below the focus and was unreachable; no earlier app read a key from inside its
  window, which is why four phases of tests could not have caught it. `AppSpec` geometry, the registry,
  stacking, clamping and the taskbar are unchanged, and `files` keeps `default_size = None`.
* **Measured corrections, all in §0's P4 addendum**: `is_mounted` is not a teardown guard (children go
  before the parent is told → `NoMatches` out of a worker); `Path.is_dir()`/`exists()` re-raise `EACCES`
  on 3.13; `resolve(strict=False)` neither raises *nor* resolves on an unsearchable component or a symlink
  loop, so §9 gates the operation rather than trusting the guard there; `Pilot` has no `type()`;
  `DirectoryTree` stats every entry on the event loop; the 100k walk was slow because of *our* repaints,
  not `scandir`; and a one-row `Static` silently clipped the sort and page markers at the default 48×12
  window, which is why the status line now picks its segments by measured width and drops whole ones.
* Tests: 487 → **629**, of which the P4 cases are `tests/test_files.py` (118 — scans, boundary, trash,
  watch, mutations), `tests/test_filemanager.py` (69, new — table bounds, keyboard, tree, watcher, trash
  through the UI, worker discipline, registry integration, and `LargeDirectoryGateTest` over 100,000 real
  files), `tests/test_architecture.py`'s new `DeletionSafetyTest` (30 in that module) and
  `tests/test_paths.py` (17). Real-pty checks: 21 → **34** (`ctrl+f` opens, the 100k walk is incremental
  and bounded, sort/page/filter/refresh/trash/restore/refusals all exercised on a real tty, no fd or
  thread growth over six refreshes, terminal restored, `q` exits 0). Three consecutive full-suite runs
  green; one test that typed into a prompt before Textual's deferred focus had landed was found flaking
  under full-suite load and now waits for the focus instead.

## P3 — Launcher, registry, app lifecycle (2026-10-05)

* **`apps/registry.py`** — `APPS` (a tuple of `AppSpec`) plus `spec(id)`, and one
  `textual.command.Provider` that turns every entry into a palette command. The list *is* the plugin
  system (§3): no discovery, no entry points, no second search UI.
* **`AppSpec`** (`nhsd/apps/__init__.py`) — frozen declaration: id, title, category, `(collapsed,
  expanded)` glyphs, factory, `default_size`/`min_size` (both `None` = the §14-confirmed `wm/geometry.py`
  numbers), `singleton`, `workspace` (P7 reads it). It cannot live in `registry.py` without a circular
  import, and `tests/test_architecture.py` now pins that: registry names apps, nothing outside `apps/`
  may (`test_only_the_registry_names_an_app`, with a probe for the relative-import spelling).
* **`shell/context.py::DesktopContext`** — the single object an app receives (§3): `app`, `config`,
  `launcher`, `system`, `files`, `notify`, `wm`, plus `open_app(id)` and `post_exit(message, …)`.
  Built on `WorkspaceScreen.on_mount` because both the services and the window manager need a mounted
  screen; `DesktopContext.for_app(app)` is how the palette finds it, since `ctrl+p` is a priority binding
  that also fires above a modal.
* **Command palette enabled** — `ENABLE_COMMAND_PALETTE = True`, `COMMANDS = {AppCommandProvider}`, so
  `ctrl+p` is the launcher: fuzzy matching over the registry, `enter` opens the app, `esc` does nothing.
  The palette is switched off below the 80×24 floor (§4: nothing there can own a window), so the key is
  honestly dead rather than offering apps that cannot open.
* **Singleton semantics moved into the WM** — `WindowManager.open_spec(spec, context)` +
  `record_for_app(spec.id)` + `WindowRecord.app_id`. The shell's `_app_records` map and `_build_app`
  if-chain are deleted; closing a window forgets the app with the record, so reuse cannot go stale.
* `workspace.py` no longer imports an application; the three app keys (`ctrl+a/s/f`) are now three
  strings that name registry ids, and each `apps/<name>/__init__.py` exports `SPEC` + `create(desktop)`.
* Taskbar hint names `ctrl+p` (`ctrl+a/s/f` remain bound and remain documented in `?`); `?` gained the
  palette key, and `tests/test_wm.py` reads the app's *instance* bindings because textual adds `ctrl+p`
  there, not to `App.BINDINGS`.
* **No new dependencies.** `textual==8.2.8` + `rich==15.0.0`, unchanged (§10).
* Tests: 453 → **487** (`tests/test_registry.py` 29, five new registry rules in `test_architecture.py`).
  Real-pty validation re-run end to end: all 21 checks pass, including palette-from-real-bytes,
  close-and-reopen, and a `TIOCSWINSZ` shrink/grow through the floor — the harness had to stop exporting
  `LINES`/`COLUMNS` for that check to mean anything (§0 P3 addendum: Textual reads them before the device).

## P2 — Services, first apps, real processes (2026-10-04)

* **Launcher** (`nhsd/services/launcher.py`) — the only place argv is executed. `asyncio.create_subprocess_exec`
  with the typed line split by `shlex` (never `shell=True`), stdin `/dev/null`, both pipes captured into bounded
  ring buffers, each child in its own session so stop/kill reaches the whole process group, SIGTERM escalating
  to SIGKILL, and one reaping task per child. `tests/test_workspace.py::RunCommandTest` and the real-pty pass
  both confirm a child cannot outlive the desktop.
* **System service** (`nhsd/services/system.py`) — `/proc/stat`, `/proc/meminfo`, `/proc/uptime`,
  `/proc/net/dev`, `os.getloadavg()`, `shutil.disk_usage()`, `/etc/os-release`. Parsers are pure and take text,
  so a truncated or nonsense `/proc` file is a unit test rather than a monkeypatch. Snapshot publishes only when
  a *displayed* value moved (§8 diff-before-signal); disk usage runs in a thread with a timeout on its own
  slower cadence.
* **Files service** (`nhsd/services/files.py`) — bounded `os.scandir` enumeration with kind classification
  (dir/file/link/other, broken links marked), `~`/relative path expansion via the §6 resolver, and a byte-budgeted
  read that cannot be tricked by a pseudo-file claiming size 0. Missing, unreadable, deleted-mid-scan and
  non-UTF-8 names come back as data, never as exceptions. `scan()` is the off-loop form the UI must call.
* **Notify service** (`nhsd/services/notify.py`) — bounded history and a `Signal`; the shell bridges it to
  `App.notify`. No DBus, no `notify-send` (§5).
* **Apps** — `apps/about` (incl. the §9 "what nhsd can touch" panel), `apps/system` (metrics + CPU sparkline),
  `apps/files` (read-only `DataTable` listing, scanned in a worker). Keys `ctrl+a` / `ctrl+s` / `ctrl+f`;
  re-opening an app focuses its window.
* **Run a command** — `ctrl+r` → `PromptScreen` → a `ProcessOutput` window (`widgets/process.py`) with stdout,
  `[err]`-labelled stderr, exit status, and a "n more lines not shown" counter.
* **Panel** now shows load, free memory and CPU, pushed from the service; it writes only when the line changed.
* `ctrl+o` and the P1 demo window removed; `PlaceholderBody` moved to `tests/helpers.py` (§14 amendment).
* **§9 sanitising** — control characters stripped at the source for anything that reaches the screen or the log
  (`Launch.command`, `Launch.error`, service hostname), and the in-app log ring now redacts secret-shaped
  arguments like the file sink does. The argv that is *executed* is never rewritten.
* **`docs/psutil-memo.md`** — the measured dependency verdict. **No new dependencies**: psutil is not added
  (it is not faster at per-process tables either, because it reads the same `/proc` files).
* Tests: 223 → **453**, including the §8 p95 reaction-time gate (`ResponsivenessTest`, with a control test that
  blocks the loop on purpose to prove the measurement can fail). Fixed two latent test bugs found while wiring
  P2: the app-crossing detector read the wrong AST index and missed three import spellings, and one P1 test
  asserted on a clock-written counter without parking the clock.

## P1 — Window manager (2026-10-03)

Free-floating windows on one screen: `wm/geometry.py` (pure rules), `wm/record.py` (model),
`wm/window.py` (`WindowLayer`/`TitleBar`/`Window` + messages), `wm/manager.py`; focus broker on
`WorkspaceScreen`, taskbar buttons, title-bar drag, corner resize, minimise, z-order by DOM order,
`?` help overlay, Resize clamping, 223 tests, real-pty drag/resize verified.

## P0 — Skeleton and terminal honesty (2026-10-02)

Project `.venv`, `python -m nhsd` with the four reserved flags, layered JSON config over a stdlib XDG
resolver, rotating + ring logging with redaction, the 80×24 minimum-size gate (`TooSmallScreen`,
threshold-crossing only), desktop shell with panel and taskbar, `SIGHUP`/`SIGTERM` routed through
`App.exit()` so the tty always comes back, and `tests/test_architecture.py` guarding the dependency and
layering decisions.
