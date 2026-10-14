# P23 — Integration hardening & whole-desktop sweep *(delivered)*

> **Status: delivered 2026-10-13.** Was "proposed (2026-10-08)" — the roadmap's terminal phase,
> one of the smaller phases the original roadmap P8+ was reorganised into (mapping in
> `development-notes.md`). The plan below is kept exactly as written; the delivered note and the
> implementation addendum are appended (the §11/§0 convention), with the `CHANGELOG.md` line.
> `§n` references point to the original document, kept outside the repo at
> `~/projects/architecture.md`; see `README.md`.

**Provenance:** the cross-phase rule (§11: after P1 every phase adds tests and a CHANGELOG line;
the review question at *each* gate is "does the terminal still come back clean?") demands a final
phase that asks the question of the **whole** product, not one subsystem. §12 proved the pattern
for the first milestone (a scripted, non-eyeballed acceptance scenario); this is that idea,
re-run for the complete desktop.

## Objective

Verify the accumulated P8–P22 work *together*: one scripted end-to-end scenario, one soak, one
budget audit, one documentation-consistency pass — and fix what it finds. **No new features may
be added in this phase.**

## Scope

- **Whole-desktop scenario** (scripted pty run, extended from the standing check block): boot →
  workspace switch → files copy/move + open-with → search finds and opens → editor replace-all →
  terminal vim session resized mid-run → apt view refresh → dashboard tile repaint → tray
  read/clear → clipboard copy → tiled-mode switch → session save → `kill -9` → restore → quit 0.
  Asserted on records/state/bytes per existing harness rules, not pixels.
- **Soak**: a bounded (e.g. 30-minute) run with several subsystems active; fd count, thread count,
  RSS, and DOM/widget counts sampled and asserted *stable within recorded budgets* — generalising
  §12's "total RSS < ~120 MB after cycles" leak-catching to the grown product.
- **Budget audit**: §8's tables re-measured on the SBC (update intervals actually configured,
  worker discipline, diff-before-signal across all services, startup `python -X importtime`
  versus the recorded baseline); deviations become in-phase fixes with named tests, not notes.
- **Guard audit**: the architecture tests extended by each phase (rmtree ban, no-app-names,
  exec-safety, no-widget-in-services, dependency test) are confirmed still asserting and still
  biting — a planted-violation probe per guard, so none has quietly become decorative.
- **Documentation consistency**: every future-phase file `08`–`22` has its delivered-note +
  addendum; CHANGELOG complete; README map accurate; this file's closing record states where the
  parked §13 items stand.

## Carried-forward findings (from the phases that found them)

Interface work P20's real-pty run surfaced and deliberately did *not* fix in its own phase (its gate
was tiling), collected here so nothing is lost between phases:

- **The taskbar's window-button row is squeezed by its own hint line.** `#window-buttons` is the
  strip's only `1fr` child while the tray chip, `⏻ session` and the hints are `width: auto`, so at
  100 columns with several windows open the row shows one truncated button and the rest are clipped
  by `overflow-x: hidden`. Measured while testing P20 (a `· tiled` marker built into that row erased
  the buttons outright and made restore-by-click unreachable on the wire, so the marker was removed);
  a test now pins the hint line byte-identical tiled or floating. Fixing the squeeze — truncate/paginate
  the hints, or give the buttons a floor — is this sweep's, not a layout mode's.
- **Cycling *backwards* ping-pongs.** `shift+tab` walks the z-order `cycle` reads, and §4's
  raise-on-focus rewrites that list, so with several windows the backwards direction alternates
  between the last two instead of visiting every window; forward cycling is correct. Pre-existing P1
  behaviour, untouched by P20, recorded because a keyboard-first desktop owes `shift+tab` the same
  contract `tab` gives.
- The file-visibility, Sessions-dialog wording, Start-button, terminal-selection/drag-crash,
  `rsetup` terminal-launch-race and aggregate-load sensitivity items named by earlier phases remain
  this sweep's, listed in their own phase files.

## Components / files likely involved

`tests/` (scenario + soak + guard-probe modules), no production code except fixes the sweep
*itself* justifies; docs.

## Prerequisites

All of P8–P22 gates green, in whatever order they were executed. Starting this phase with an
unmet prerequisite gate violates §11's opening rule and is a non-start.

## Explicit non-goals

- No features, no "improvements" noticed en route — they become candidates recorded at the end of
  this file for a *future* phase decision, never scope creep inside the sweep.
- No CI/CD platform work (P22 shipped a build recipe; that is enough), no release signing, no
  versioning-policy changes.
- No performance *rewrites* beyond making recorded gates true — budgets are §8's, not
  re-invented here.

## Acceptance gate

1. The whole-desktop scenario passes end-to-end on the SBC at both required `TERM`s, at 80×24
   through a large resize and back, including the kill -9 → restore leg; terminal restored at
   every boundary; no zombies.
2. Soak samples all flat within the recorded budgets; the sparkline/ring/`RichLog`/history bounds
   verified unbounded-nowhere (§8 structural rule proven across every long-lived structure).
3. Every §8 interval measured matches its table row (or the table's own text is superseded *in
   this file*, never in the original doc); every guard-probe catches its planted violation.
4. `08`–`22` each carry their delivered record; dependencies still exactly
   `textual==8.2.8` + `rich==15.0.0`; full suite green; the closing CHANGELOG line says the
   reorganised P8+ roadmap is delivered.

## Testing / validation expectations

This phase *is* validation: scenario scripting on the existing pty harness, soak via
`.venv/bin/python` with sampled `/proc` reads (the system service already does this — reuse,
don't re-implement), probes as ordinary named tests.

## Read before implementing

Everything: `README.md`'s map drives the order of checks; `performance.md`, `security.md`,
`decisions.md`, and each phase file's delivered-note (that's the point — the split docs are the
sweep's table of contents).

## Relationship to other phases

Terminal phase of the roadmap (no, the *sweeping* phase; P23 has no successors). Its final
record — "what the parked list says now" — is where any new §13-style deferral raised during the
sweep gets its entry point into `development-notes.md`.

---

## Delivered note — what the sweep found, fixed and proved (2026-10-13)

> Appended by the phase itself on delivery; the plan above is preserved exactly as proposed.
> `§n` references read the same map (`architecture/README.md`). Scratch evidence lives in
> `.qwen/tmp/` (ignored): the scenario `pty_p23.py`, the soak `soak_p23.py` +
> `soak_p23_samples.csv`, the mechanism probes `probe_p23_K4/K5.py`, the reproduction logs
> (`suite_baseline_p23.log`, `pty_p23_final.log`, `soak_p23_formal.log`/`_formal2.log`, …).

**Stage 0 — baseline and prerequisite status.** Worktree at start: P17–P22 delivered
(P22's final full run: 1622 tests, 2 known load-sensitive gate failures). P8–P22 delivered
records, test modules, pins, indexes and CHANGELOG entries all verified present. This phase's
own baseline (idle-ish, before any P23 edit): **1622 tests / 3884.7 s / exactly one failure —
`test_editor.LargeFileTest` at p95 580 ms** (the recorded P6/P12/P18 gate family; the second
gate passed that run — the failing set moves between runs, as `architecture/20/21/22` each
observed). Both gates pass in isolation (3 tests, OK, 31 s). Installed package (`nhsd ii
0.0.0`), `/opt/nhsd` (textual 8.2.8 / rich 15.0.0 in-prefix), `/etc/xdg/nhsd/config.json`
(dpkg-verified, `dpkg -V nhsd` silent) and the dev `.venv` pins were all re-checked untouched
before edits. Disposition: the two carried gates are *this phase's work*, not a prerequisite
stop — every other prerequisite is green, and the sweep proceeded.

**Stage 2 — the carried-forward items, one by one.**

- **A — file browser.** *Not reproducible as a defect on the current tree.* Headless
  (real `NhsdApp` + temp HOME: files paint in a mixed directory, the live cursor resolves them,
  hidden entries wait for `t`, a mode-000 file lists and selects) and wire (both `TERM`s:
  `enter` opens the editor on an ordinary file; `O` lists and opens) pass; the earlier
  repro attempts failed only on harness mistakes (a diff-stream read without repaint, and
  needles that ignored the dialog's real title `Open {name} with`). The symptom predates P14's
  open wiring, which fixed it; no phase had written the defect down (only P21/P23 named it).
  The behaviour is now pinned by name: `test_a_mixed_directory_lists_files_dirs_and_locked_entries_selectably`
  (test_filemanager) and the scenario's files/search legs.
- **B — sessions-dialog wording.** Replaced with the concise accurate description
  ("Restart the desktop or request a machine power action. Power actions require individual
  confirmation and never use privilege escalation.") and a footer of its own — the old
  `ChoiceScreen` default re-listed every option label, lower-cased, under the row that had
  just shown the same keys and labels. Actions, chords, confirmations and cancellation are
  untouched; pinned on the *rendered* dialog surfaces
  (`test_the_session_menu_says_it_once_and_says_it_plain`, test_survival).
- **C — Start button.** The contract is clear and the implementation matches it: no Start/menu
  launcher button exists or should (`README` Known limits; `ctrl+p` is the launcher; §2's
  "launcher button" tree comment is the superseded P0 sketch, preserved verbatim per the
  split-doc rule; P8's `⏻ session` opens only the session menu). No feature was invented; the
  absence is now *pinned* (`test_taskbar_carries_no_app_launcher_button`, ConfirmedDecisionTest),
  so a Start-style button requires a documented decision, never drift.
- **D — terminal selection / window-drag crash.** The historical traceback (`TypeError …
  'Offset' and 'int'` in `pointer_start_offset`) is the exact signature of the P12-fixed defect
  (the surface shadowing `Widget.scroll_offset` with an `int`; P12 renamed it, AST-banned it and
  shipped a drag regression). The named lifecycle — close *while* a drag is live, close with a
  finished selection held, moves afterwards — now passes on the wire at both `TERM`s (three
  variants, desktop alive, focus valid, terminal reopens). It stays pinned headless
  (`test_closing_the_window_mid_drag_keeps_the_desktop_alive`,
  `test_closing_the_window_with_a_finished_selection_keeps_the_desktop_alive`,
  test_term_widget) and in the scenario's terminal leg. No product change was justified.
- **E — `rsetup` launch.** Diagnosis: not an NHSD race — the box's real
  `/usr/share/applications/rsetup.desktop` declares `Exec=x-terminal-emulator -e rsetup` and
  *no* `Terminal` key, so the P16 door treats it as batch and launches an absent/X-bound
  emulator on an SSH-only machine. Fix at the single routing seam:
  `services/applications.terminal_wrapper_payload()` recognises the documented Debian wrapper
  idiom (argv[0] basename `x-terminal-emulator`, payload after `-e`, nothing else), and
  `registry.launch_application` sends the **wrapped program** through the existing
  `create_with_argv`/`launch_pty` door — the same door `Terminal=true` uses. GUI entries are
  byte-for-byte unaffected; a wrapper without `-e` payload keeps the honest visible batch
  failure. Pinned by 5 unit tests (including parsing *this box's real file* through the real
  parser), 4 routing tests and a dedicated scenario boot (palette → rsetup with no terminal
  open → marker in NHSD's terminal → group-kill on close → clean quit).
- **F — taskbar squeeze.** Measured before the fix (5 windows open): the `1fr`
  `#window-buttons` region is **1 cell wide at 80 columns, 11 at 100** — not one whole button
  (14) fits. Minimal CSS fix: `min-width: 28` (two `BUTTON_WIDTH` buttons). After: both widths
  give 28; tray and session chips unchanged; extra buttons clip inside the region in opening
  order; the hint line yields its tail — which the screen edge already clipped at the floor.
  The hint *text* contract (P20's byte-identical `build_text`) is untouched; pinned
  (`test_window_buttons_keep_a_two_button_floor_at_every_width`, test_wm) and proven on the
  wire by a restore-by-minimised-click walk at 80 columns.
- **G — backwards cycling.** Root cause confirmed: `cycle` walked `z_order`, which every
  `focus()`→`_raise()` rewrites — backwards, the previous element is always the
  just-focused one, ping-ponging the last two. Fix: `cycle` walks the stable order-of-opening
  (the `_records` insertion order — the same stable list the taskbar promises); raising,
  stacking, painting and the minimise/workspace filters are unchanged. Pinned by two headless
  gates (`test_backwards_cycle_visits_every_window_once_after_shuffled_focus`,
  `test_forward_and_backward_are_the_same_walk_in_the_same_order`, test_wm) and a wire leg
  reading the session file's `active` flag across three `shift+tab` presses — three distinct
  windows, wraparound correct, forward still exact.
- **H — i18n fragment-in-slot.** The three P21-recorded sites became whole per-case msgids —
  the Copy/Move cancelled/done sentences (each verb, as four msgids), the settings prompt per
  applies tag (`_PROMPT_QUESTIONS`), and the two tiling notices — English rendering
  byte-identical to the old compositions (pinned by equality tests; the scenario reads the
  job sentence verbatim from the history modal on the wire). `ngettext` handling untouched;
  the marking guard extended (`WholeSentenceGuardTest`, test_i18n: `{verb}`/`{applies}` slots
  banned package-wide over the AST-collected `_()` literals, the required whole sentences
  asserted per file, and a fresh-process catalogue proves the whole sentences are the lookup
  keys). No catalogues generated or committed (P21's recipe stands).
- **I — packaging/development consistency.** `.venv` and `/opt/nhsd` remain isolated (both
  report 8.2.8/15.0.0; `/usr/bin/nhsd --version` from `/tmp` proves the launch path needs no
  dev tree; `dpkg -V nhsd` silent; MANIFEST/pin metadata guards green). No rebuild: P23's
  fixes ride the source tree; re-cutting the package is a *release* decision §23's own
  non-goals exclude (see Dispositions).
- **J — config multi-directory merge.** Implementation (`paths.system_config_files()` keeps
  the `$XDG_CONFIG_DIRS` order; `ConfigService.load` appends layers system-first and merges so
  later wins; user beats all) and the P22 pin
  (`test_multiple_system_dirs_merge_in_the_listed_order`) agree; the README Configuration
  section now states the in-layer order explicitly.
- **K — aggregate-load sensitivity.** See the addendum's mechanism section; the two named
  gates (and the replay gate of the same family) now pass under the full-suite load with
  their 500 ms thresholds, sample floors and paired controls exactly as written.

**Stage 3 — the whole-desktop scenario.** `.qwen/tmp/pty_p23.py`, standing-harness imports
(`Desktop`, real-wire bytes, forced-repaint needles, session/log/bytes oracles, per-session
termios baselines): boot at **80×24** → workspace round trip → Files copy/move with byte
verification (plus trash + the P9 path-copy clipboard check, byte-exact OSC 52) → open-with →
search finds `deep.txt` and opens it (file bytes as oracle) → editor replace-all (bounded hops,
`● modified`, atomic save, exact bytes on disk, count sentence in history) → terminal **vim**
session → real resize under vim: desktop 80×24→120×40 *and* the window corner dragged to
≈78×26 (grip found by search against the session-file oracle; `:set columns?` echoes the
child's own geometry: 76 grown, 46 back — the 80×24 round trip proved from the pty child's
side) → `:q!` → close-mid-drag (D) → reopen + focus proof → packages open + `r` refresh
(`apt query` log lines as the oracle) → dashboard six tiles + sweep repaint → tray read
(the job sentences verbatim from history) / all-read / clear / unread-again → tiling
switch + column + float-back (session `layouts` oracle) → backwards cycle (G) → taskbar
restore-by-click (F) → session save → **kill -9** (nothing survives it) → **restore** (the
same windows paint and the file round-trips) → **q → exit 0**, terminal restored.
Result: **PASS at `TERM=xterm` and `TERM=xterm-256color` in one process each**
(`.qwen/tmp/pty_p23_final.log`: 50 `PASS` gate lines and 20 recorded section completions
(10 per `TERM`), 0 zombies, termios verified at every clean exit boundary — the kill-9
boundary is exempt by §7's documented raw-mode limit, and the scenario asserts the process
died and nothing of it survived instead).

**The plan's four acceptance gates, restated beside what actually happened.** The gate text
above is the proposal's own; this is the measurement.

| Plan gate | Where it is proven | Result |
|---|---|---|
| 1 — scenario passes end-to-end at both `TERM`s, 80×24 through a large resize and back, kill -9 → restore leg, terminal restored at every boundary, no zombies | Stage-3 paragraph + `pty_p23_final.log` | **met** (the kill-9 boundary keeps §7's documented raw-mode exception — asserted as such) |
| 2 — soak samples flat within recorded budgets; sparkline/ring/`RichLog`/history bounds verified | Stage-4 paragraph + `soak_p23_samples.csv` | **met** (peaks at or under each declared cap; growth inside calibration-set budgets; cleanup proven) |
| 3 — every §8 interval matches its table row; every guard-probe catches its planted violation | Stage-5 table + Stage-6 table | **met**, with two honest readings recorded rather than smoothed: the P2 network-read consolidation into the 3 s sweep (its own row in the table), and the import-time baseline re-measured at +2.3% with the P21 raw log unrecoverable |
| 4 — `08`–`22` carry delivered records; pins exact; full suite green; closing CHANGELOG line says the roadmap is delivered | docs audit + final suite | delivered records audited complete (one date drift corrected, one count delta noted); pins verified in both runtimes; **final suite green: 1652 tests, 3423.6 s, OK**; the CHANGELOG carries the P23 line |

**Stage 4 — the bounded soak.** `.qwen/tmp/soak_p23.py`: the real desktop headless for
**30.1 min / 61 samples at 30 s** (conditions recorded: pid, 100×30, `TERM=xterm-256color`,
throwaway HOME), workload = the two shipped intervals live (1 s clock, 3 s sweep) feeding the
System sparkline + Dashboard tiles, a terminal child streamed at (input + pty traffic), Files
watched/refreshed, Search index + repeated queries, notification churn, workspace switches,
tab cycles, tile/float flips, session file actively rewritten. Raw samples:
`.qwen/tmp/soak_p23_samples.csv`. Budgets (from §12's ~120 MB leak-catching generalised, the
caps' own declared bounds, and the calibration run's noise floor): RSS peak **54.1 MiB**
(< 120), second-half vs first-half growth RSS **+3.0 MiB** (budget +8), fds 9→9 (+0, ≤4),
threads 3→3 (+0, ≤2), DOM widgets 59→59 (+0, ≤10), session file 873→875 B. Structural
bounds proven from the *inside*, not just RSS: scrollback ring max 88 ≤ 2000 (it filled and
rolled), `pending_bytes` max 0 ≤ 1 MiB, `cpu_history` pinned at exactly its 60-sample
`maxlen`, notify 8 ≤ 100. Cleanup after teardown: fds 9→**7**, threads 3→3, widgets 58→7,
zero live children, zero zombies. **SOAK PASS** (`soak_p23_formal2.log`).

**Stage 5 — the budget audit table.** (Documented sources: `performance.md` §8 tables, the
phase §8 records in `architecture/02/04/09/14/15/17/19/20`, §12's RSS budget; measured on this
box with the shipped defaults; import/RSS numbers taken on a quiescent machine.)

| Item | Documented budget | Measurement method | Actual result | Status |
|---|---|---|---|---|
| Clock | 1 s, label-only diff | `ShellSettings.clock_seconds`; interval-name AST pin; panel `_last_text` | 1.0 s; one named interval; diff verified | true |
| CPU / load | 2–3 s | `SystemSettings.sample_seconds` | 3.0 s sweep | true |
| Memory | 3–5 s | same sweep (meminfo read inline) | 3.0 s | true |
| Disk | 30 s, off-loop + timeout | `disk_seconds`, `disk_timeout_seconds` | 30.0 s, 5 s cap, thread | true |
| Network | 5–10 s | same 3 s sweep reads `net/dev` | 3.0 s cadence, ≤0.15 ms reads | P2's documented consolidation (`architecture/02` addendum: one burst, no second poller); cost class unchanged — kept, not re-invented |
| Sparkline history | fixed ring (60) | `history_samples` + soak peak | maxlen 60, soak peak 60 | true |
| `FileMonitor` | 1–2 s, watched dirs only | `files.watch_seconds` | 1.5 s, watched-path audit | true |
| Directory listing | on demand + notification, never periodic | timer-set AST guards | event-driven | true |
| Taskbar/window list | event only, 0 ms polling | tray-timer guard + compose-set pin | zero timers | true |
| Worker discipline | §8: walks/workers off-loop; a slow periodic tick must not stack up | `run_worker` audit: every filesystem/subprocess work runs in a worker (`exclusive=True` + named group for each repeating kind); the sweep's serialisation verified in the mechanism — Textual 8.2.8's `Timer` awaits its handler before the next tick and skips late ticks (`timer.py::_run_timer`), so the one interval cannot pile up without needing a worker of its own | compliant | true |
| Diff-before-signal | §8 | every `publish` site read | system display-key; config on save; notify on push/read/clear; WM on mutation; search/apt pull-only | true |
| Startup import cost | P21 baseline: median **566 ms** (`-X importtime`, 5 runs) | same procedure, 5 runs, idle box | P23 re-measure: **578.6 ms median** (576.0–584.0) — +2.3% vs P21's recorded baseline, inside box-state drift; P23 added no import-time work beyond literals in already-imported modules (P21's own log was not retained, so the old median cannot be re-measured — recorded as a clarification, not a rewrite) | true, baseline re-recorded |
| Startup RSS | 37.6 MiB recorded (P21/P22), §12 < 120 MiB | VmRSS after `import nhsd.app` | **37.0 MiB** | true |
| Structural caps | clipboard 64 KiB; session text 64 KiB; document 32 MiB; launcher 500×512 B; files 2 000/1 000/100; search 100 000/2 000/25/24; apt 4 000/160/40/4 KiB/4/12; notify 100 | constants vs the phase records + their guards | all match exactly | true |

No budget was invented, moved or relaxed to make a line pass; the two rows that read as nuance
(network consolidation, import baseline re-measurement) are recorded against their phase sources.

**Stage 6 — the guard-probe audit.** Each guard: rule → live assertion → planted violation
(temp fixture, the *same* detector predicate) → clean shape. Pre-existing probes stay; the NEW
ones below close the audit. Nothing ships dangerous code to production; every probe lives in a
test that cleans up its temp tree.

| Guard (rule) | Live test | Planted probe | Result |
|---|---|---|---|
| No recursive delete (`shutil.rmtree`/`move`/`copytree` family, bare or dotted) | `DeletionSafetyTest` | `test_the_deletion_detector_actually_detects` (pre-existing) | rejects bare `rmtree(p)`, `obj.helper.rmtree(p)`, every copy spelling; allows `os.rmdir` |
| One exec door (`shell=True`/`os.system`/spawn banned; launcher + re-exec boundary only) | `LayeringTest` spawn guards | `test_the_launch_boundary_is_pinned_to_replacing_not_spawning` (pre-existing) | planted `os.system`/`subprocess`/`create_subprocess_exec` at the boundary all flagged; `os.execv` allowed; prose-only docstring not tripped |
| Services are UI-free (no `textual.widgets/screen/app`) | `test_services_do_not_import_widgets` (now shares `service_widget_import_offences`) | **NEW** `test_the_services_ui_import_guard_actually_detects` | each trio module flagged; `textual.signal`/`reactive` pass |
| No shadowed framework internals (`_render`/`_name`/`scroll_offset`) | `test_no_widget_method_shadows_a_known_textual_internal` (shares `shadowed_internal_offences`) | **NEW** `test_the_shadow_name_guard_actually_detects` | all three shapes flagged incl. the `@property` form; `render_line` passes |
| No pump-flag assignment in UI (`_closed`/`_closing`/`_pruning`/`_running`/`_task`) | `test_no_ui_code_assigns_a_textual_pump_internal` (shares `pump_flag_assignments`) | **NEW** `test_the_pump_flag_guard_actually_detects` | every flag flagged; reads and own names pass |
| One OSC 52 seam (nothing else builds `\x1b]52`; osc52.py never touches stdout) | `test_the_clipboard_has_exactly_one_output_seam` (shares `osc52_emitter_offence`) | **NEW** `test_the_osc52_seam_guard_actually_detects` | source-form and raw-byte plantings flagged; helper import passes |
| Exactly two declared deps, exact pins, forbidden imports invisible | `DependencyDisciplineTest` | **NEW** `test_the_dependency_scan_actually_detects` (planted temp modules through the same `imported_names` predicate) + the equality-by-construction on pins/scripts | `psutil`/`yaml` planted imports flagged; `import os` clean; pins/scripts asserted exact |
| No app names outside the registry; registry↔dirs agree; SPEC id ↔ package | `RegistryRuleTest` | `test_app_import_resolver_actually_resolves` + `test_app_crossing_detector_actually_detects` (pre-existing) | five crossing spellings caught, legal shapes pass |
| Only the notify service publishes `notifications_changed` | `NotificationLayeringTest` | **NEW** `test_the_publish_guard_actually_detects` | planted publisher flagged; subscribe passes |
| Tray surfaces hold zero timers; workspace holds exactly the two named intervals | same class | **NEW** `test_the_tray_timer_guard_actually_detects` | planted `set_interval`/`set_repeating_timer` flagged; subscribe-only passes; interval set equality bites by construction |
| Modal family (`ModalScreen` overlays only) | same class | `test_the_modal_family_is_pinned_by_the_test_predicate_itself` (pre-existing) | fake non-modal rejected |
| `widgets/metric.py` two real consumers; dashboard + widget hold no acquisition calls | `WidgetMetricRuleTest` | `test_the_guards_actually_detect` (pre-existing) | every acquisition call flagged, clean signal-subscribe passes |
| i18n literal-only lookup keys (no computed `_()` arguments) | `I18nMarkingTest` | `test_the_lookup_detector_actually_detects` + accepts-clean-shapes (pre-existing) | nine breach shapes rejected |
| i18n no fragment-in-slot templates (P23 addition) | `tests/test_i18n.py::WholeSentenceGuardTest` | same test plants fragment templates as source | rejected package-wide; whole sentences required |
| No shipped catalogues / `.po`/`.mo` | `I18nMarkingTest` | directory scan predicate | file-presence assertion, self-biting by construction |
| Packaging: MANIFEST ≡ vendor pins ≡ pyproject; control has no python3-lib Depends; changelog version ≡ `__version__` | `tests/test_packaging.py` | cross-comparison predicates are set/dict equalities over parsed real files — drift fails by construction | verified in place (36 tests OK) |
| pty import confined to the launcher | `DeletionSafetyTest` | path-parameter scan; planted second `import pty` rejected by the same predicate | verified |

Every guard's live assertion was read and confirmed to *assert the rule* (not merely execute a
code path); none was weakened this phase; the six new probes and four shared-predicate
extractions make "decorative" impossible for the AST/text guards.

## P23 implementation addendum — the sweep, concretely (verified on this box, 2026-10-13)

**The aggregate-load mechanism, measured.** The gates instrument loop-reaction with a 5 ms
heartbeat task; the full-suite process carries ~1600 tests' worth of surviving objects, and a
gen-2 collection of *that* heap costs what the product never should. P23 reproduced it in a
controlled way (`probe_p23_K4.py`): the identical open phase, nothing external running —
clean heap p95 **257 ms**; +250 MB resident simulated suite heap p95 **638/603 ms** (the
window's gen-2 pauses timed at **475–530 ms** by gc-callback — the recorded 526–580 ms
failures, exactly); with the inherited heap frozen out of the scan, **271–283 ms** while the
product's *own* allocations and collections stayed fully measured; with collections off
entirely 132 ms (proof the stall is the heap scan, not the product's work). Mechanism:
**shared global state (the suite process's heap), not a regression, not external CPU, not
the box**. The fix is P15's bug-8 discipline (its own words: "a GC pause is not a design
property and cannot be bounded by the gate's budget") generalised: `tests/helpers.py
::quiesced_gc()` — collect, `gc.freeze()` the inherited objects, measure, `gc.unfreeze()` +
collect in `finally` — opened over each of the three gates (`LargeFileTest`,
`SearchReplacePerfTest`, `TerminalReplayP95Test`), with thresholds, instrument, sample floors
and both paired controls *unmoved*; and each timing half now has a noise-free structural
partner: the 5 MB open asserted to feed in exactly 40 `FEED_CHUNK_BYTES` inserts, the
replace-all spans asserted equal to the pure `plan_replacements` window plan, the replay's
caps and grid-size claims as before. A blocking loader, an unbounded replace or a starved
loop fails these gates on any machine at any load — the method quiet removes only the
environment's contribution, never the product's.

**Final authoritative suite.** `make test`'s equivalent — the full discovery run against the
final tree: **1652 tests in 3423.6 s, `OK`, zero failures** (P23 baseline 1622 + the 30 named
tests this phase added). The two carried gates and the replay gate are inside that green run
(their own prints: replay p95 **21 ms**, packages p95 23.1 ms, search cold p95 17.8 ms / warm
309 ms — every timed half far inside its 500/400 ms bound, no threshold touched). The chronicle honestly: the first full-suite run with the finished p95 method fix still tipped ONE P6
keystroke at 503 ms (a gen-2 scan of the gate file's own ~200 MB line store landing on a
single press — measured, not guessed), so the same discipline P18 records verbatim for its
identical four-key phase (quiesce the collector across the presses; thresholds untouched)
was applied to P6's phase as well, and this line is the re-run against that final tree. Installed-package checks re-passed
unchanged after the fixes (`pty_p22.py`: 9/9, site defaults, override precedence, `--config`
skip, tmux prefix, zero zombies). The scenario and both-`TERM` acceptance legs were re-verified
against the final product tree.

**Records corrected during the docs audit** (dates/index only, no intent rewritten):
`development-notes.md`'s P14/P15/P16 index dates moved to the phase files' 2026-10-11 (the
files and CHANGELOG always said 10-11; the index drifted); the P12→P13 test-count delta
(1022 recorded delivered vs P13's "baseline 1032") is unreconciled *by the records* — nothing
depends on it, every later count chains from the tree, and it is noted here rather than
silently rewritten. The `keys.log` tracked scratch file P22 flagged: left in place (tracked,
zero content, harmless), disposition recorded.

**Dispositions — the §13-style parked list and every P23-deferral named during the sweep:**
the §13 parked items all stand unchanged (DBus/tray-icon notifications; sixel/kitty images and
full xterm compliance; paste-into-directory clipboard model; content search/FTS and `locate`
classes; MIME/menu/icon machinery; plugins-with-entry-points; editor tabs/splits; multi-monitor;
lock screen behind §14's no-auth decision; accessibility beyond Textual's own; compositor
cosmetics; server/client split; `TEXTUAL_DRIVER=linux_inline_driver`). P23-owned deferrals,
each with its reason: (1) **copy-from-history gesture** — P9/P13's recorded "later phase", still
no phase owns it; adding a gesture is a feature, outside P23's gates. (2) **visual bell flash** —
P11 polish note; P12 chose the subset contract; no gate asks. (3) **`SUB_TITLE = "P8 desktop"`**
— P21's "may retire": a user-visible identity string; changing it is a product decision, not a
defect fix; kept and recorded. (4) **`label.lower()` power-window titles** — same family: the
lower-case idiom P21 flagged lives on the launched process window, not the dialog; kept.
(5) **Version policy / packaged rebuild carrying P23's fixes** — P22 deferred "real releases
want a version policy" to a future decision; P23's own non-goals exclude versioning changes and
a rebuild without one would ship an unverifiable delta — the source tree carries the fixes; a
release phase packages them. (6) **CI/autopkgtest** — P22's "a build recipe, that is enough"
stands. (7) **`requirements.txt`-style dev pinning, `pytest`, psutil, any new dependency** —
§10 unchanged, P23 adds nothing; pins verified intact.
