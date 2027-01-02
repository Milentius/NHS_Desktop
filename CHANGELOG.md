# Changelog

Lines for `nhsd`, by roadmap phase (`architecture.md` §11). §11's cross-phase rule is that every phase
after P1 leaves a line here; P0 and P1 are backfilled in P2 because the rule arrived with the phase that
first needed a history. Post-P23 entries (above the roadmap sections, newest first) record
enhancements delivered after the roadmap closed — the same discipline (tests, measured numbers,
dispositions), no new phase number and no rewrite of the historical entries.


## FILEBAR-1 — proportional Files/IDE trees, capped by config, with persisted `[`/`]` nudges (2027-01-02)

* **What and where.** `FilesSettings.tree_width = 48` (`nhsd/settings.py:202`) and
  `IdeSettings.tree_width = 36` (`:327`), validated through `_bounded` (14–64 / 18–64,
  reset-with-warning at `:971`/`:1020`). The Files PathTree and IDE DirectoryTree use
  `width: 35%` + their CSS `min-width` + a runtime `max-width` read from the configured cap
  (Textual 8.2.8 CSS has no `min()`/`max()` — measured `ScalarParseError`). Control Panel rows
  join the Files/IDE categories (`apps/settings/categories.py:172,221`) and `_APPLIES` as
  `NEW_WINDOW` (`apps/settings/view.py:570,597`); `[` / `]` nudge the cap by ±2 cells
  (`apps/files/view.py:948-990`, `apps/ide/view.py:2743-2785`) and save through the one door
  (`ConfigService.save()` in a thread, live section mutated only with the already-clamped value,
  refusal reported). Wizard mirror: **65→67 fields, 60→62 offered knobs**
  (`tools/wizard.py:289,321`), `EXCLUDED` stays five, the per-field drift loop is untouched.
  Drag-adjust remains unbuilt by permanent owner ruling ("we can just abandon drag adjust, no
  exist, no need to build it."). Named retargets: `tests/test_ide.py:1330` 26→25 (measured 35% of
  content 74), `tests/test_actions.py` golden extended by the two appended IDE chords; fixed pins
  `IDE_AI_MIN_COLS = 70` (`_IDE_TREE_COLS = 26` floor basis unchanged).
* **Pins.** +12 tests: `test_settings.py::TreeWidthSettingsTest` (3), `test_filemanager.py::
  TreeWidthTest` (4), `test_ide.py::IdeTreeWidthTest` (4), `test_actions.py::
  GoldenEvolutionFilebar1Test` (1), plus the honesty-table/wizard count retargets. Negative
  controls on baseline code: Files wide cap `AssertionError: 28 != 48`, IDE wide cap
  `AssertionError: 26 != 36`, Files `]` nudge `AssertionError: 28 != 30`.
* **Tests.** Targeted, alone+idle+env-stripped in tmux (first run: 1092/2837.316s, one failure —
  two extra IDE Shortcuts-sheet rows tripped the existing popup-height pin; rows removed, affected
  module rerun green, then the full targeted set rerun): **Ran 1092 tests in 2892.000s / OK**.
  Full roster: **Ran 3039 tests in 6950.712s / OK (skipped=1)**, exit 0; 3039 = 3027 + 12. Full
  log `~/team/reports/FILEBAR-1-suite.log`; report `~/team/reports/FILEBAR-1.md`.

## SEARCHBOX-1 — height-1 Inputs paint again in Search, Files and Packages (2027-01-02)

* **What and where.** Three apps forced an `Input` to `height: 1` without `-textual-compact`, so
  8.2.8's two-row `tall` border ate the content row: keystrokes updated `value` but typed letters never
  painted (§0 P7). Fixed at all three sites — `#search-query` (`nhsd/apps/search/view.py:289-294`),
  `#files-filter` (`nhsd/apps/files/view.py:425-429`) and `#packages-filter`
  (`nhsd/apps/packages/view.py:472-480`) — by constructing the widget into a local and calling
  `add_class("-textual-compact")` after it (the constructor silently drops `classes=`; Terminal's
  precedent at `terminal/view.py:221`). No CSS, id, placeholder, binding or focus change; Terminal
  and `PromptScreen` untouched.
* **Pins.** +3 paint pins in the existing test files: focus + pilot keystrokes, then both
  `content_region.height >= 1` and the typed letters in `render_lines` segments. Pre-fix discriminating
  failure captured for each by deleting its `add_class` line (`AssertionError: 0 not greater than or
  equal to 1`), restored byte-identically and re-run green.
* **Tests.** Targeted (`test_searchview`, `test_search`, `test_filemanager`, `test_files`,
  `test_packages`, `test_keymap`, alone+idle+env-stripped): **Ran 390 tests in 1100.178s / OK**.
  Full roster: **Ran 3027 tests in 6920.556s / FAILED (failures=1, skipped=1)** — 3027 = 3024 + 3;
  the failure was the untouched editor wall-clock gate
  `LargeFileTest.test_opening_editing_and_saving_5mb_keeps_the_loop_alive` (p95 553 ms vs 500 ms),
  standalone-green 3×; no threshold moved, no test weakened. Full log
  `~/team/reports/SEARCHBOX-1-suite.log`; report `~/team/reports/SEARCHBOX-1.md`.

## TASKMAN-1 — the dashboard window becomes the Task Manager (2027-01-01)

* **What this is.** Owner ruling 2027-01-01, executed as chunk **TASKMAN-1**: `apps/dashboard` is
  repurposed from P19's six-tile widget dashboard into the desktop's **task manager**. Full record:
  `architecture/development-notes.md` 2027-01-01 TASKMAN-1 entry; recon
  `~/team/reports/TASKMAN-1-RECON.md`; builder report `~/team/reports/TASKMAN-1.md`. Baseline
  `6da4b89` on `testing`, porcelain empty before the first edit. **The rename is cosmetic by ruling**:
  the package directory, `AppSpec(id="dashboard")` (the session file and `window.sizes` key on it), the
  `("d", "▦")` glyphs, `category="system"` and `tests/test_dashboard.py`'s filename all stay; the only
  identity field that moves is the window title → **Task Manager**, and the palette row and Start-menu
  row follow that one field (verified by test, not assumed). No new dependency, no new file, no settings
  field, no schema change, no new service, no new interval, no desktop-level key; `nhsd/app.py`
  untouched at **exactly 210 lines**; frozen records `00`–`23`, the root `architecture.md` mirror,
  `debian/`, `pyproject.toml`, `install.sh` and `docs/img/*.svg` untouched; no `git add`/commit/push and
  no `nhs-*` helper (the owner lands).
* **The rows.** One row per **open app window**, enumerated from `WindowManager.records` across all
  workspaces in opening order and joined through `WindowRecord.app_id` → `AppSpec` for the glyph and
  category. A row shows identity and state only — selection marker, glyph, the window's own title, the
  state **word** (`normal`/`minimised`/`maximised`), the workspace number (1-based, the taskbar's
  numbering) and the focused marker (`●`/`○`) — and **no geometry**. Nothing is colour-only (§14). A
  window with `app_id is None` is run data (§3: a launched command, a discovered `.desktop` program) and
  gets no row. An OSC title from a child program is `strip_control`-ed and markup-escaped before it is
  printed (§9), the rule P19 applied to a mount name, retargeted. Per-app CPU, RAM and child-process
  counts are **absent, not zero**: nothing in NHSD samples them, and the machinery to produce them would
  be a per-PID poller (§8, §11 P19's gate, the owner's apps-only ruling); `tests/test_dashboard.py`
  sweeps the package for the names so they cannot arrive later by accident.
* **The strip that stayed.** `up` / `load` / `mem` as `MetricTile`s, reading the desktop's existing
  `SystemService` snapshot through the existing `system_changed` signal, with P19's lifecycle and
  diff-before-write semantics intact. This is what keeps `widgets/metric.py`'s two-consumer rule true on
  merit rather than on a token import — the `TYPE_CHECKING` dodge the recon identified was **forbidden**
  by ruling — so `tests/test_architecture.py:1394` and `:1544` run **unmodified and green**, and
  `nhsd.services.system` remains the only service this app names. The CPU sparkline left with the tiles;
  it stays pinned where it is still used (`tests/test_metric.py`, `tests/test_apps.py:622`).
* **Interaction, and the troll fix.** A plain click or **enter** toggles an inline detail `Section`
  under that row showing geometry, state, workspace, running-since and category, **read at expand time**;
  `windows_changed` may refresh an open detail but is not relied on, and the staleness a drag leaves
  (`apply_desired` publishes nothing — recon B.3) is accepted by ruling rather than papered over with a
  new publish. **Ctrl**+click focuses that window: same workspace → `wm.focus(record)`; parked on another
  workspace → the desktop's existing open/re-focus door (`DesktopContext.open_app`, the §3 singleton path
  the palette uses), so the switch and the activation are one deliberate act and `wm.focus()`'s §4
  cross-workspace `False` is untouched. Rows **consume** their mouse presses, so a click inside the task
  manager never raises the task manager's own window (`Window.on_mouse_down` and shell routing are not
  touched, and §4's click-to-raise is pinned still passing for other windows); the frame's resize corner
  is deliberately handed back. Keyboard parity for every door: **up**/**down** select, **enter** toggles,
  **f** focuses — one app-local key, enumerated against `shell/actions.py`'s `GLOBAL` and `app.py` first
  and pinned collision-free; the window's `initial_focus()` answers with a row, because the
  `VerticalScroll` around the rows would otherwise take the arrows for itself (measured). No Exit/Kill
  buttons in v1 (owner: deferred); the code records that a future Exit must post `Window.CloseRequested`,
  the guarded `workspace.py` route, never a raw `wm.close()`.
* **The one §4 model change.** `WindowRecord.opened_at` (`nhsd/wm/record.py`), written once at
  `WindowManager.open` (`nhsd/wm/manager.py`), purely additive and defaulted `None`, so no polling and no
  transition after it rewrites the field — it exists so the detail can say *running since*. Session
  restore is unaffected (the file's own `SessionWindow` schema is unchanged; a restored window records its
  new open moment). Tested in `tests/test_wm.py`.
* **Chrome.** `Section` is copied app-locally from `apps/bashrc/view.py:332-377` (ruling 6b:
  rule-of-three, promotion to `widgets/` deferred, BM4's copy precedent governs; importing it across
  would breach §2). Every BM4-FIX finding is kept — `border: none !important` (the `Collapsible:ansi`
  tier outranks a type selector, so plain `none` loses and `hkey` charges a row), `margin-top: 1` with
  `first-child: 0`, `VerticalScroll`, and every column child stating its own height — plus this app's own
  permanent audit pin (child count + `Unit.AUTO` per child) and chrome asserted at the ANSI tier **and**
  the full-colour tier. One addition the copied class's rule demanded: `scrollbar-gutter: stable` on the
  rows column, because a row line sized to the full width loses its right-hand end the moment the bar
  appears (measured).
* **Size: inherited and audited, no override.** `SPEC` declares neither `default_size` nor `min_size`, so
  §14's confirmed 48×12 / 32×8 still governs. Measured: content 46×9 → a 1-row strip over an 8-row list,
  six windows whole with no scrollbar; the 32×8 floor → content 30×5, a 26-column row budget after the
  reserved 2-column gutter, every row exactly one row tall, four windows whole, and more reachable by the
  bar — never a silent clip, so no named override was needed and none was invented.
* **Tests.** `tests/test_dashboard.py` **30 defs / 39 executed → 73 defs / 87 executed** (+48; the
  `DashboardSecondSizePairTest` mechanism survives, now inheriting 14). Every retarget is named with its
  justification in the report; **no assertion was deleted or relaxed** — the tile-only claims whose
  subject left with the ruling are retargeted to the surviving equivalent (the escape rule moves from the
  disk mount name to the window title, the per-app-metric claim becomes a static absence pin), and the
  two whose claims belong to another app now name where they still live. New acceptance pins: (a) live
  row appears/removes through `windows_changed` with zero new timers, static leg untouched; (b) a click
  inside does not raise this window while §4's click-to-raise still passes elsewhere; (c) same-workspace
  ctrl-focus, cross-workspace switch-then-focus, and `wm.focus()`'s refusal unchanged; (d) the SGR packet
  proven at the parser (`ESC[<16;5;7M` → ctrl, `ESC[<16;5;7m` → a `MouseUp` with ctrl, legacy `ESC[M…` →
  **no event**) plus the widget leg with a constructed `MouseUp(ctrl=True)` — `Pilot.click` fakes the
  `Click` and is not presented as wire evidence; (e) geometry+running-since in the detail and neither in
  the row, pinned on both sides; (f) the `height:auto` audit and the chrome at both tiers; (g) the strip
  still imports `widgets/metric` and `services/system` with zero guard edits. Targeted, alone, idle box,
  env trio stripped: `tests.test_dashboard` **Ran 87 tests in 814.001s / OK** (an earlier run of the same
  module on the pre-`ROW_KEYS` tree was **87 / 838.407s / OK**, and the first was **87 / 842.840s /
  FAILED (failures=9)** — all nine in the new tests, disclosed with what they measured in
  `~/team/reports/TASKMAN-1.md`); `tests.test_wm` **Ran 108 tests in 435.429s / OK**; the seven-module
  guard set **Ran 358 tests in 1615.091s / OK** (the recon's 358 unchanged, zero guard edits), and the
  metric/workspace consumer modules **Ran 183 tests in 365.939s / OK**. A negative control deleted
  `!important` from this app's copied `Section` and failed the ANSI-tier leg verbatim
  (`'hkey' not found in ('', 'none') : task-detail-win-1 carries a top rule: ('hkey', Color(0, 0, 128,
  ansi=4))`), with the full-colour class green — BM4-FIX's asymmetry, reproduced on the copy.
  Full roster, tmux `taskman1-roster`, alone + idle (load 0.23 at launch), env trio stripped:
  **`Ran 3024 tests in 7578.832s / FAILED (failures=2, skipped=1)`**, exit 1, 14:26:15→16:32:37Z.
  3024 is the collected prediction exactly and the skip is `test_version.py:120`'s designed one. **Both
  failures are wall-clock gates in modules this chunk does not reach** —
  `test_instance_reap.ReapEndToEndTest` ("the reaped desktop did not exit after resume", a 12 s
  `poll_until` on a SIGCONT'd real child) and `test_term_replay.TerminalReplayP95Test` ("the replay never
  finished", a 240 s bound on a 5 MB pty flood). Neither is on the six-name known-flake roster, so both
  are explained rather than excused: order (both run long after `test_dashboard`; `InstanceEnvMixin`
  isolates XDG roots; no test here spawns a subprocess), contact-surface grep (`test_instance_reap`
  references nothing this chunk touched; `test_term_replay` reaches `wm.open`, which gained one keyword
  argument), additive diff (+6/−0 and +8/−0 in the WM), and standalone passes — the pair green 4×
  (`16.239s`, `15.833s`, `15.890s`, `16.069s`), `ReapEndToEndTest` green 3× alone on this tree and 1× on
  the stashed baseline, the replay gate green in every rerun. `development-notes.md:1230` records
  `TerminalReplayP95Test` failing the same way on the 2026-12-02 release roster and passing alone. The
  in-run cause is recorded **UNVERIFIED**: the same run printed healthy instruments (term throughput
  1.03 MB/s, search cold 11.94 s, packages p95 17.5 ms), so sustained slowness does not explain a 240 s
  timeout. No threshold moved, no test skipped or weakened, nothing edited to accommodate either result.

## POLISH-1 — the f9 panel aligns, the Help app drops its citations, and every popup becomes tray history (2026-12-31)

* **What this is.** The UI-polish bundle from the owner's live-session findings of 2026-12-30/31,
  five items in one chunk. Full record: `architecture/development-notes.md` 2026-12-31 POLISH-1
  entry; builder report `~/team/reports/POLISH-1.md`. Baseline `63f0dde`; no new dependency, no new
  file, no settings field, no schema change, no new binding, no persistence across restarts, no
  sound; frozen records `00`–`23` untouched; `nhsd/app.py` still **exactly 210 lines** (two lines
  modified, zero added).
* **1 — the f9 chat panel is one column wide.** Measured in the real desktop at a 120-column window:
  `#ai-prompt` x=81 w=35, `#ai-answer` **x=82 w=33**, `#ai-buttons` x=81 w=35 — the answer pane sat
  inset because `widgets/ai_chat.py:186` carried `margin: 0 1` on that one rule. The inset is gone;
  re-measured, all three boxes are x=81 w=35 at 120 columns, and equal at the panel floor (76) and at
  240. f9 chat only: the inline body and the IDE's copied panel have their own CSS and were not
  touched, and no colour, size or row-budget number moved. Pinned by `tests/test_ai.py::
  AiPanelAlignmentTest` (geometry at both rungs + the house CSS anti-drift leg); the negative control
  restores the one line and fails 3 legs.
* **2 — the Help app speaks plain user voice.** An AST sweep of every `_()` literal in
  `nhsd/apps/help/` (43 marked strings) found **six** carrying internal citations — the two the
  brief named (Remap header, Mouse tab) plus the Terminal tab's `(§11 P11)` note and the three
  internal terms inside the Remap header (`registry default`, `v1 is file-only`, `named note`); a
  seventh line (`{count} override(s) accepted; the table below is action id · key`) was rewritten in
  the same pass because its column names are the config file's vocabulary, not the user's — flagged
  in the report as a judgement call. Every one is rewritten in the user's language with its
  citation kept as a code comment above the string, so traceability stays for builders and
  disappears for users. Facts are unchanged: the 12 fixed keys are still derived live from
  `keymap.FIXED_KEYS` (re-verified: 12, same set), the refused families and the one-byte rule are the
  same list, and the remap sentence stays honest for today in the owner's words — *there is no screen
  for this yet; you edit keys.map in the config file* — with KEYS-1 named in the comment as the chunk
  that will change it. **No test retarget was needed**: no assertion quoted any old wording
  (`test_keymap.py:193` pins the validator's own note, not a Help string). `tests/test_help.py` runs
  its 36 tests unchanged.
* **3 — a toast always lands in the tray history.** STEP 0 enumerated every display and recording site
  (10 `App.notify` sites, 28 `push` sites; report §2). Exactly one leak reached the user on the mounted
  desktop: `nhsd/app.py:94`, the config-warning loop — which is what a broken theme in `config.json`
  arrives through (measured on the baseline tree: 2 popups shown, `history=[]`; the other theme route
  at `shell/workspace.py:548` already persisted). The fix is **one seam, not ten patches**:
  `shell/workspace.py::ToastHistory` now sits first in `NhsdApp`'s bases, so `notify()` paints *and*
  records — covering every nhsd call site and Textual's own, because 8.2.8's `Widget.notify`
  delegates to `App.notify` — while `_bridge_notification` was retargeted to the new paint-only
  `display_toast()` so a `push` cannot enter history twice. `NotifyService.record()` is the second
  verb: same id counter, same bounded ring, same unread flag, and the state-only `None` payload P13
  already defines (repaint the tray, toast nothing); `push`/`record` share one private `_append`, so
  the ring mutation exists once. Mount order is why no deferral machinery was needed: `App.on_mount`
  runs before the screen's, but the screen and its service already exist on the stack (measured).
  Pinned by `tests/test_tray.py::ToastRoutingTest` (5, real desktop, including the broken-theme site
  driven the way `__main__.py` drives it) and `tests/test_notify.py::RecordTest` (5); both negative
  controls bite (`2 != 1 : the same notification entered the history twice`). No new binding, nothing
  persisted, no sound, no config field.
* **4 — `test_ai.py:1416`.** The docstring clause named BM4's deleted `bashrc` comment door; it now
  names the IDE's own composer door (`apps/ide/editing.py:374`), which is the same proof — a chord in
  another window's tree is unreachable from this chain. Comment text only, no assertion touched.
* **5 — two stale docstrings.** `widgets/ai_chat.py:5-7` and `widgets/ai_region.py:11-12` still
  promised the IDE would consume the same class; owner ruling IDE-AI-1 (2026-12-24) ruled a copy
  instead. Both corrected, plus the one same-docstring sentence that carried the claim
  (`ai_chat.py:13-14`, flagged in the report). Docstrings only, zero behaviour change.
* **Reported, not changed.** Two user-visible citations live in `nhsd/shell/actions.py` and are painted
  *inside* the Help sheet (`:313` "the door C2 R3 left when it freed ctrl+b", `:321`
  "deliberately unbound (§14)") — outside item 2's file scope, and quoted by the C-era golden tables and
  the README's regenerated key tables, so they need a ruling rather than a polish. `README.md` carries
  `§`-citations on 150 lines and `docs/ai-integration.md` on 114; neither quoted a string this chunk
  rewrote, so no living doc went stale (checked by grep, not assumed).
* **Tests.** +12 collected (2961 → **2973**): `test_notify` 29 → **34**, `test_tray` 21 → **26**,
  `test_ai` 92 → **94**. No test deleted, renamed, skipped or relaxed, and no threshold moved.
  Targeted, alone, `env -u NO_COLOR -u FORCE_COLOR -u COLORTERM`: `test_help` **36 OK** (147.971 s),
  `test_apps` **85 OK** (47.580 s), `test_notify` **34 OK** (25.893 s), `test_tray` **26 OK**
  (63.721 s), `test_architecture` **66 OK** (15.375 s), plus the rest of the touched set and the
  alignment smoke (`test_ai` **94 OK** 214.923 s, `test_ai_region` **72 OK** 645.656 s,
  `test_bashrcview` **76 OK** 531.977 s) in the report — **651 targeted tests, zero failures, no rerun
  needed**. Roster, inside tmux, alone and idle, same env strip, venv interpreter:
  **`Ran 2973 tests in 8682.041s` / `OK (skipped=1)`**, exit 0 (19:10:50 → 21:35:35 UTC). The one skip
  is the standing `test_version.py:120` source-tree skip; **no known flake fired**, so no rerun pair
  exists and no threshold moved. The 8682 s against BM4-FIX's 6302 s on the same box is recorded in the
  report as an unexplained wall-clock difference, not smoothed over.

## BM4-FIX — the BashRC Manager's button rows stop inflating, and the stray rule above each frame goes (2026-12-31)

* **What this is.** The correction of BM4's layout section, from the owner's screenshots of
  2026-12-31. Full record: `architecture/development-notes.md` 2026-12-31 BM4-FIX entry; builder
  report `~/team/reports/BM4-FIX.md`; the section it fixes is `~/team/reports/BM4.md` §6.
* **D1 — the action rows were eating the column.** `#row-ops1` and `#row-ops2` had no height rule, so
  they carried Textual's container default `height: 1fr` and absorbed every spare row: measured in the
  real desktop at window heights 28/40/46 they were **1+1, 5+5 and 8+8 rows tall** while the frames
  stayed at their natural height, with the buttons anchored to the top of their own inflated boxes —
  the owner's "flapping in the ether". Both rows are now `height: auto`, and the rest of the column
  was audited rather than assumed: all six direct children of `#controls` state `height: auto`, pinned
  so the next group added there without a height rule fails a test instead of inflating.
* **D2 — the stray rule, and the separation it stood for.** `Collapsible` ships
  `border-top: hkey $background` plus an `&:ansi` variant, and BM4's `Section { border: none; }`
  outranked only the first: at the 8-colour tier — what `$TERM=xterm` detects on this box, and the tier
  in the screenshots — the rule painted a line of ▔ above every frame and charged it a row.
  `!important` is what kills it, BM1a's cure for the same fight with the same `:ansi` rules, because a
  pseudo-class cannot be out-argued by specificity. The separation it accidentally provided is replaced
  by a deliberate one: exactly one blank row above every frame except the first. Margin, not a painted
  edge, so no colour, token or theme branch is involved.
* **The lesson, pinned.** BM4's ladder legs asserted at the FLOOR and asked PRESENCE; a `1fr` defect is
  invisible there, because an over-full column has no slack to absorb. **Height pins belong at the
  large end.** The new legs measure at 120 columns and window heights 28/40/46, in a bare mount and in
  the real desktop through the WM's own resize door, and seven of the eight were run against the
  unfixed tree first — **32 failures**, quoted verbatim in the development-notes entry — before passing
  on the fixed one.
* **Nothing else moved.** No door, no key, no widget, no service, no row-budget change: three CSS
  declarations plus the two docstring sentences they made stale. The six-key set, the seven-button
  grid, the label dict, the chordless rows and the budget rungs pass UNCHANGED (`git diff` on the test
  module shows zero deleted lines), and the Editor key stays unbound by owner ruling. One cost is
  stated rather than hidden: the gap gives the column back one row of what the frames' rule rows used
  to take, and re-measuring the floor surfaced that BM4's "`Update` on screen at the (80, 20) floor"
  held only for a bare mount at the non-ANSI tier — in the real desktop `Update` was already two rows
  below the edge before this chunk and is one after. `view.py`'s own docs say so; the delivered BM4
  report stays as history and the correction lives here.
* **Tests.** `test_bashrcview.py` 68 → **76** (+8; no existing test edited, renamed, deleted or
  relaxed). Targeted alone: `test_bashrc` **114 OK** (0.230 s), `test_bashrcview` **76 OK**
  (567.923 s, both real-pty legs included), guard set **358 OK** (1589.413 s — BM4's number unchanged).
  Roster: the first certifying run came back **`Ran 2961 tests in 7737.616s` / `FAILED (failures=2,
  skipped=1)`** — two `wait_until(…, timeout=8)` timing gates in `test_ai_region.py::RegionModesTest`,
  a module that runs 4th in discovery (before this chunk's 11th) and never touches bashrc, both of
  which pass standalone (**`Ran 6 tests in 38.877s / OK`**, whole module **`Ran 72 tests in 640.158s /
  OK`**) and neither of which is one of the two known 5 MB gates; the same settled tree re-run alone
  then came back **`Ran 2961 tests in 6302.137s` / `OK (skipped=1)`**, exit 0, idle box, inside tmux,
  env trio stripped, zero failures and no threshold moved. Both runs are recorded.

## BM4 — the BashRC Manager loses its file pane (2026-12-31)

* **What this is.** Owner-directed redesign of the BashRC Manager window, chunk BM4 of the
  BM4/BM5 split (owner rulings Q1/Q2/Q3, 2026-12-30). Full record:
  `architecture/development-notes.md` 2026-12-31 BM4 entry; briefing recon
  `~/team/reports/BM4-RECON.md`; builder report `~/team/reports/BM4.md`.
* **The source pane is gone.** BM2 put a read-only `TextArea` of `~/.bashrc` in the right column
  so the user could select lines, and three doors existed only to edit that selection. Owner
  ruling Q1, verbatim: *"let them die, they are not needed, this is what the open in editor is
  for."* Deleted with it: `action_toggle_comment`, `action_insert_before`, `action_insert_after`,
  `_insert_anchored`, `_selected_span`, `_source_folded`, `_selection_is_commented`,
  `_render_source` and its snapshot guard, `on_text_area_selection_changed`, the dynamic
  Comment/Uncomment label, the `REFUSAL_NO_SOURCE` sentence, the chords `ctrl+g`/`ctrl+f`/`ctrl+o`
  (the binding table is **six**, not nine), and the `narrow` fold rung that existed to hide the
  pane. `Details` is now the only in-app whole-file view; the two refusal sentences that told the
  user to "select lines in the source view" now name `Editor` instead. The service kept its
  planners and their tokens — the doors went, not the contract.
* **The Editor door arrived** (future-improvements item 1.4, delivered). `Edit ▸ Open in Editor`,
  its `Editor` button twin, and the same row in the desktop palette: Files' chain copied verbatim —
  `open_path_targets()` → the registry's first path-opener → `open_with(id, path)` on a worker —
  so **no app names another app** (§2): the editor is the target because the registry says so.
  The dirty-buffer question stays the Editor's own door, measured rather than assumed, and the
  BashRC window reports only what its own channel told it. **§9 decision: the write boundary is
  not widened.** `~/.bashrc` is inside it while `files.root` is unset or `$HOME`; point
  `files.root` elsewhere and the file still *opens* (reads are not confined) but the Editor will
  refuse to *save* it — so the door names that consequence itself, through `FileService.guard`,
  instead of letting the user find out later.
* **The freed column became a pending-changes pane.** "Changes to be applied": a verdict word
  (`pending` / `nothing pending` / `refused` / `not readable` — a WORD, not a colour, §14), one
  plain sentence per managed section, and the live unified diff of exactly what Apply would
  write, built from the same `plan_apply` + `diff_lines` the confirm modal uses and memoised on
  the facts it reads (measured: 0.03 ms for a real-shaped file, ~15 ms at the service's 256 KiB
  cap). A refusal paints its named sentence, never a diff. The empty state teaches the flow in
  four sentences instead of showing a square. The renderer carries `widgets/ai_region.py` §0n's
  discipline across — no markup near file content, control-strip with **TAB preserved**, a row
  cap that counts and names its tail, and a clip that reads the widget's own box and re-clips on
  resize (measured here: a scroll child is laid out at full width until its 2-column scrollbar
  appears, so the gutter is reserved up front). **Apply is still an explicit step** (owner: *"we
  should stick with hitting apply as we want to be able to show the changes as we do"*) — the pane
  previews, it never writes.
* **The layout got room, and the ladder got shorter.** The tree now reserves **seven** fixed
  content rows where BM2 reserved fourteen, so the two columns get **11 rows at the (80, 20)
  floor** (was 4) and **18 at the default (92, 28)** (was 11); the widen banner still exists as
  the below-floor statement ruling A demands, but at the floor it paints nothing and the presets
  frame plus both button rows are whole without scrolling. The fold ladder is **two rungs**
  (`compact`, `tiny`) where BM2 had three. The left column keeps the sections as collapsible
  `Section` frames (`►`/`▼` — a glyph carries the state, §14; Textual's `Collapsible` with its
  four chrome rows taken back), the preset list and the builder, and the freed rows went to
  explanations. A folded frame is a real state, so a highlighted row inside a closed Backups
  frame is no longer a chosen row — `ctrl+y` opens its chooser instead of acting blind.
  **Ruling Q2 honoured:** no `[up]`/`[down]` reorder was built and none is promised — there is no
  ordering concept in the file or the parser, placement is line-anchored, and two adjacent blocks
  refuse every anchor.
* **The silent-corruption door closed** (the owner's one free fix). `block_lines` now validates
  the id against the parser's own grammar before it formats a line, and an id outside it raises
  naming the id — previously `My Aliases` or a 33-character name wrote a header `parse_file`
  cannot match, so the block was invisible, reported `absent`, and named in no finding. The
  validator is compiled **from** `_BLOCK_ID`, so there is one spelling of the grammar and the
  legal character class is unchanged (BM5 needs it). No view-side name field: that is BM5's door,
  booked at `future-improvements.md` 1.4b.
* **Tests.** 63 → **68** view tests, 108 → **114** service tests; the roster came back **Ran 2953
  tests in 6230.249s / OK (skipped=1)** (idle box, alone, inside tmux,
  `env -u NO_COLOR -u FORCE_COLOR -u COLORTERM`, venv interpreter, 20:58:47 → 22:42:40; zero
  failures, so neither 5 MB roster timing gate needed a standalone rerun and no threshold was
  moved). Six tests were
  deleted by ruling and are each named in the development-notes entry with the clause that killed
  them; ten were retargeted (each named, none weakened); the equality pins moved by name — the
  nine-key set → six, the nine-button grid → seven, the nine-label dict → seven, the chordless-row
  equality +`open_in_editor`, the row-budget rungs. The pane-dependent *behavioural* legs did not
  simply vanish: the syntax gate is now proven through **Restore** (a surviving door) and pins the
  documented order — `bash -n` refuses before any diff modal and before any second backup; the
  foreign-region blacklist is proven through Apply-through-Overwrite and service-side; the
  "nothing here is an editor" promise is proven structurally (the window mounts no `TextArea` and
  no `Input`). Both real-pty legs were retargeted: the readiness needle moved from the source pane
  to the pending diff's own context row, which carries the same off-disk guarantee.
* **Docs.** `architecture/future-improvements.md` item 1.4 marked delivered and new item 1.4b
  booked as BM5; two stale `§13` citations in `services/bashrc.py` fixed against the living
  register; `architecture/README.md`'s Later-rulings map +2 rows (the retired doors, the §0n
  renderer's second consumer); `docs/ai-integration.md` §0n amended in place, no new section;
  `README.md` needed nothing (verified: it does not mention this app).

## AI-4 — the AI docks grow with the window, and the unfocused frame stops going black (2026-12-30)

* **What this is.** Two owner-reported defects, both reproduced headlessly first, both fixed at
  their source. Full record: `docs/ai-integration.md` §0n and the 2026-12-30 development-notes entry.
* **Defect A — the dock was fixed-width.** The editor's AI region was `width: 40` and the IDE's AI
  panel `width: 30`, while the body beside each is `1fr` and absorbed every extra column — the
  owner's "the left adjusts, the right does not". Both docks are now `width: 35%` with the old
  figure as `min-width`, and no `max-width`: measured at window 120/160/200/240 the editor dock is
  41/55/69/83 columns (34.2–34.6 %) and the IDE panel 41/55/69/83, with the text area and the
  editor column growing too. Where 35 % is narrower than the floor **the min wins** (every window
  at ≤114 content columns for the editor, ≤85 for the IDE), so the blank-control rule — a control
  either paints its label whole or does not appear — rests on the same 40/30 it always did, and
  `RegionLabelsTest`'s sweep grew a 200-column rung to prove it survives growth. The constants are
  renamed `REGION_MIN_COLS` / `IDE_PANEL_MIN_COLS` (no alias kept); `AI_REGION_MIN_COLS` is still
  72, `IDE_AI_MIN_COLS` still 70, and every existing floor pin passes with the same numbers.
* **The follow-on, fixed in the same pass.** Two literals derived from a 40-wide dock would have
  made the change a regression in disguise: the region's status/head lines clipped at a hardcoded
  38 ("40 minus padding") and now read the widget's own `content_region.width` and re-clip on
  resize (a 69-column dock paints a 67-cell line where it painted 38), and `AI_PANEL_MIN_COLS`
  — exported, read by nothing, claiming 48 columns where the panel's box is 38 — was retargeted to
  the measured 38 and pinned, rather than enforced as a second decline door.
* **Defect B — "when I click away, the text and borders turn black".** Root cause is
  `$border-blurred`, not focus logic: the unfocused `TextArea`/scroll frame AND the
  `border_title`/`border_subtitle` words riding it went to colour 0 at 8 colours (`theme.py:96`
  hardcoded `ansi_black`, `:111` `ansi_white` — the invisible end of the palette) and to
  `#191919` on a `#1e1e1e` ground at truecolour (Textual's own `design.py:416`
  `surface.darken(0.025)` — a 4-level delta, i.e. invisible). The body text never changed. No
  widget CSS colour was added (the no-hardcoded-colour guard still passes): the two floor tables
  now say **`ansi_bright_black`** (colour 8 — grey on both grounds, distinct from the
  `ansi_magenta`/`ansi_blue` focused frame), and each of the five built-in theme files gained a
  `variables.border-blurred` in its own palette's direction (`#5a5a5a`, `#6a6a5f`, `#586e75`,
  `#a8a8a8`, `#93a1a1`).
* **The theme schema grew one field.** A file's `variables` merge over the whole ANSI dict, so a
  hex would be a tier lie below 256 colours; `ThemeDefinition` therefore gained **`ansi_variables`**
  — parsed with `_role_map`'s "malformed → warn, drop that entry, never fatal" posture plus `_note`
  tolerance, merged last on the ANSI branch only, values restricted to ANSI colour names and style
  keywords. The module-level tables stay the floor, so a third-party theme cannot resurrect the
  black frame by silence, and `border-blurred` was deliberately NOT added to `COLOR_ROLES` (it is a
  variable; that tuple feeds `Theme(...)` kwargs Textual has no field for). §14 holds: the frame,
  its words and the `:focus` rule still carry the state without hue, and blurred ≠ focused in every
  theme.
* **Measured.** Before/after width tables for both apps and focused/blurred cell colours at both
  tiers are in §0n, all read from `.region`/`render_lines`. Suite: **`Ran 2942 tests in 5059.374s`
  / `FAILED (failures=2, skipped=1)`** on the roster, and the two failures are `tests/test_editor.py`
  wall-clock gates (661 ms and 540 ms against Textual's own 500 ms `SLOW_THRESHOLD` on the 5 MB
  feed) that touch neither a dock nor a theme variable — both **pass standalone** (`Ran 2 tests in
  27.868s / OK`), and `tests.test_editor` passed as a whole module in a targeted run; the roster
  already has a recorded `LargeFile` flake of this class (§0k). Baseline was 2913, so the count is
  **+29** exactly (`test_ai_region` 58 → 72, `test_theme` 29 → 40, `test_ide_ai` 35 → 39), with no
  test deleted, skipped or weakened. Full receipts, both results verbatim:
  `~/team/reports/AI-4.md`.

## W2 — the installer wizard becomes the setup front-end (2026-12-27)

* **What this is.** The pre-install wizard (`tools/wizard.py`) is now a Win98-style centred curses
  dialog — boxed, title bar carrying `BRAND`, the row `[ < Back ] [ Next > ] [ Cancel ]` — on a
  two-tier flow: the owner's essentials (theme, terminal, AI), then a toggle page opening the rest in
  schema order (7 pages, 16 with the door open, all 60 knobs exactly once). The theme page previews
  live from the shipped theme JSONs, stdlib only — W-R1 (no `nhsd` import, AST-pinned) stands.
* **Install consent (owner rulings W2/R1–R2).** The seam is an exit code, pinned on both sides:
  **0** proceeds, **10** is a cancel — `install.sh` logs `installation cancelled — nothing was
  installed` and stops before the staging build's first write; any other nonzero stays one contained
  line, so a crash never fails an install. Below the 60x20 floor, or on a terminal `curses` cannot
  drive, a plain-text *install anyway* / *cancel* choice comes before any curses call; `--defaults`
  and a non-interactive run are byte-for-byte unchanged.
* **Cancel-cleanup (owner ruling, W2-FIX).** A cancelled run removes only what IT wrote: a batch it
  replaced is restored byte-for-byte (bytes and mode), a batch it never touched stays untouched.
* **Ruling A, and the dead terminal (W2-FIX5+6).** Tab jumps to the page's forward button, Shift+Tab
  to Back, by ACTION not index; no Back button means nothing moves. A wizard whose terminal died ends
  as a cancel (exit 10), not a spin — the 7.5-hour 100%-CPU orphan incident, measured and fixed.
* **The visual fixes (W2-FIX2/3/4).** The dialog's interior is filled with the theme's surface before
  anything is drawn; the editor's caret counts its `"> "` prompt, so it lands on the cell the line
  draws; the note line is full-strength warning colour, normal weight.
* **Measured.** Suite of record **`Ran 2913 tests in 5571.416s` / `OK (skipped=1)`** — the owner's
  certifying run, final tree, tmux, idle+alone, env-stripped. `tools/wizard.py` 1070 → 2286 lines,
  `tests/test_wizard.py` 36 → 137 tests, `tests/test_installer.py` 45 → 47; six files plus this
  CHANGELOG = seven in the commit. Full record: the 2026-12-27 W2 entry and its W2-FIX..FIX5+6
  subsections in `architecture/development-notes.md`.

## IDE-AI-1 — the NHS IDE gets its own AI panel: plan/build modes, one panel (2026-12-24)

* **What this is.** The IDE window's first AI surface: ONE docked panel, toggled between **plan**
  (a chat about the current file, passed as read-only context) and **build** (an instruction → the
  model proposes code → shown in a diff/review surface → an explicit accept lands it as ONE undo
  entry at the cursor), like OpenCode. Opened/closed on `f5`, flipped on `ctrl+b` / the split
  button's right half / a palette row. `f9` stays IDE Check — untouched. The full record is
  `docs/ai-integration.md` §0m.
* **Copy, don't import (owner ruling, §2).** The IDE gets its OWN adapted copies of the AI widgets
  (`IdeAiComposer`, `IdeAiPanel`, `ide_diff_text` in `apps/ide/`), not imports of the shared
  `widgets/ai_*` — the same route the search helpers took. The adaptation is also forced by this
  window's rule that no Textual `Button` survives here, so the region's framed Buttons became the
  IDE's one-row `BarChip`s. The live docs had planned the opposite ("the IDE re-uses the same
  class"); the owner's ruling supersedes it and the stale claim is corrected in the
  `architecture/README.md` Later-rulings map.
* **Apply contract (copied from the editor, §0f/§0h).** At build send the view captures the cursor,
  the buffer's pane id, and a `revision_pin` over the whole document + the empty range at the
  cursor. Accept re-checks the pin against the live document and refuses on ANY drift — a keystroke,
  a save, or a **buffer switch** — then runs `history.checkpoint()` + ONE `TextArea.replace` (one
  `ctrl+z` reverses the whole insert) and lands the caret at the end of what was applied. Plan mode
  has no write path at all: the accept door is inert outside build mode, and a test proves a plan
  answer leaves the buffer byte-identical.
* **Two new config keys.** `ai.ide_plan_instruction` and `ai.ide_build_instruction` — additive
  `AiSettings` fields, each with a shipped default and a floor fallback in `services/ai.py`, each a
  LIVE Control Panel row in a new **AI ▸ IDE panel** group (same str/PromptScreen treatment as the
  existing `ai.inline_instruction`; that key is not repurposed — the editor keeps it). `services/ai.py`
  grew `plan_chat` (chat 300 s bound, file framed read-only) and `build_edit` (inline 60 s bound,
  the plan transcript framed as context) on the SAME transport — still one HTTP path, no new
  dependency. `enabled=False` blocks all network on both IDE doors (recording-opener proof).
* **Keys verified first.** `f5` and `ctrl+b` are free in the IDE chain (`TextArea` binds neither;
  `ctrl+b` was freed at desktop level by C2 R3; `0x02` is not a termios special), both non-priority
  so they bubble from the focused text/composer. The panel floor is derived (30-column dock + the
  tree + an editor floor = 70×11) and opens on the default 76×22 window; below it `f5` declines with
  a note and the layout never moves.
* **Tests.** New `tests/test_ide_ai.py` (35): the copied composer's chords/box pinned equal to the
  shared widget; the plan/build doors' bounds, floors and pre-wire refusals; the two config keys
  validate/floor/round-trip with every existing `ai.*` key untouched; and the live window — f5
  open/close with the label correct on first open (default plan), ctrl+b / the split button / the
  palette all flipping the mode, plan mode reaching no write, build apply as one undo with the caret
  at the end, the drift pin refusing after an edit and after a buffer switch, the copied composer
  pasting once on LF/CR/CRLF through real dispatch, zero network when off, and f9 still firing Check
  with the panel open and the composer focused. Retargets (named, none weakened): the IDE binding
  golden (`test_actions.py`, +f5/+ctrl+b), the AI row lists (`test_settings_app.py`, eight→ten), the
  wizard mirror (`test_wizard.py`, 63→65 fields, 58→60 knobs), and the IDE BarChip count
  (`test_ide.py`, +the panel's three chips).

## Post-release fix — AI-3: the AI composer pasted every block TWICE, and the tall-paste note was blind to CR (2026-12-20)

* **What this is.** Two paste defects in `widgets/ai_composer.py`, both measured on the live
  SSH wire (owner pastes from PuTTY and Windows Terminal, plus a read-only driver-level
  capture: `~/team/reports/AI-PASTE-DIAG-report.md`, raw bytes in
  `~/team/diag/ai-paste-diag/logs/capture-owner-{putty2,wt}-*.jsonl`). No geometry, no key,
  no message-contract, no schema change. One code file.
* **Defect 1 — every paste inserted the block twice.** Right-click paste of a 6-line block
  into either AI door produced 12 lines, back-to-back; `Shift+Insert` and Windows Terminal
  `ctrl+v` behaved the same. The wire was innocent: 88 bytes arrive with `ESC[200~` once, the
  payload once, `ESC[201~` once, and the parser emits exactly **one** `events.Paste`. The
  doubling was in the widget. 8.2.8's `MessagePump._get_dispatch_methods` walks the widget's
  MRO and invokes `_on_paste` from **every** class that defines it in its own `__dict__`
  (the dedup set guards only the decorated-handler branch), and `MessagePump._on_message`
  awaits each yielded handler. `AiComposer.__mro__` defines `_on_paste` twice — `AiComposer`
  and `TextArea` — so the inherited insert ran once as the framework's own handler and once
  more through the explicit `await super()._on_paste(event)` in `AiComposer._on_paste`.
  **Fix: the explicit `super()` call is gone.** The insert is `TextArea`'s own behaviour,
  dispatched by the framework — exactly the rule this file already states for `enter`
  ("nothing here overrides it"). `AiComposer._on_paste` now posts `Pasted` and nothing else.
* **Defect 2 — the tall-paste note never fired for a CR paste.** The honesty note counts
  lines with `event.text.count("\n") + 1`. Measured on the wire: **PuTTY delivers LF,
  Windows Terminal delivers bare CR.** For the CR shape the count was 1, so a 6-line paste
  posted no `Pasted` at all while the document grew to six lines — the note the owner
  expected was silently missing, on exactly the client that uses CR. **Fix: normalise
  `\r\n` and `\r` to `\n` before counting.** Chosen over `len(text.splitlines())` because the
  document's own arithmetic (`Document.replace_range` splits with `splitlines()` and appends
  an empty line when the text ends in a newline) counts a trailing break as an extra line,
  and the normalise-then-count form reproduces `document.line_count` for all three shapes
  (measured: LF 6, CR 6, CRLF 6, trailing-LF 7 — each equal to the buffer's line count) while
  leaving the LF wording the owner already verified byte-identical. Threshold
  (`lines > COMPOSER_ROWS`, `COMPOSER_ROWS = 2`), the `Pasted(lines=, chars=)` shape and both
  consumers (`ai_chat.py on_ai_composer_pasted`, `ai_region.py on_ai_composer_pasted`) are
  UNCHANGED — this is a counting fix, not a contract change.
* **The method lesson, recorded because it cost a release.** Four AI-2 paste tests were green
  across the doubling because each called `await widget._on_paste(events.Paste(...))`
  **directly**. A direct call runs ONE handler; the defect lived in the interaction between
  two handlers that only the message pump dispatches. Tests now deliver pastes through
  `tests.helpers.paste_through_app`, which posts the event to the App's own queue and takes
  the route a terminal's bytes take (`App.on_event` → the `events.Paste` branch →
  `focused._forward_event` → the widget's pump → `_on_message` → the MRO walk), using public
  API only and asserting the focus it relies on.
* **Test retargets (every one NAMED, none deleted, none weakened).** `test_ai.py`
  `test_multiline_paste_lands_intact_and_says_so`, `test_a_paste_that_fits_the_box_is_not_announced`;
  `test_ai_region.py` `test_a_tall_paste_is_named_on_the_status_line`,
  `test_composer_edits_never_dirty_the_document` (paste step only). All four keep every
  assertion; only the delivery mechanism moved. Their two `from textual import events` imports
  became unused and were removed with them.
* **New pins (+8 tests).** On BOTH doors (chat `#ai-prompt`, inline `#region-ask`), through real
  dispatch, with the owner's verbatim canary block: pasted block lands EXACTLY once
  (defect 1, LF); CR shape lands once AND announces itself (defect 2); CRLF shape lands once
  and reads 6 lines, not 12; single-line paste lands once and stays silent. Proof the new
  tests bite: against the unfixed tree all 12 paste tests fail — 11 on the doubled buffer
  (`'one line onlyone line only'`, `'a\nb\nc\nda\nb\nc\nd'`) and, with defect 1 fixed alone,
  the CR leg fails on `AssertionError: '' != 'pasted'`, isolating defect 2.
* **Untouched, by ruling.** `RegionFloorsTest` and the default-window content-rows pins,
  every row constant, the `ctrl+g`/`ctrl+l` chords, the send paths, `services/ai.py`,
  `nhsd/app.py` (210/210, zero headroom), the wizard and schema, the frozen records `00`–`23`.
* **Verification.** Targeted: `tests/test_ai.py`, `tests/test_ai_region.py`,
  `tests/test_ai_inline.py`, `tests/test_architecture.py` — see the AI-3 entry in
  `architecture/development-notes.md` for the verbatim counts. Full suite: **CERTIFIED** on the
  final tree, owner-run idle+alone in tmux under `env -u NO_COLOR -u FORCE_COLOR -u COLORTERM`:
  **`Ran 2772 tests in 5382.452s` / `OK (skipped=1)`**, no failure and no flake fired.
  **2772 OK (skipped=1)** is the suite of record for this fix; 2764 stays the record for
  `7794a2d`. Log: `~/team/ai3-certify.out`.

## Post-release feature — AI-2: multiline AI composers, the `ctrl+g` send door, the f9 scroll parity, panel identity (2026-12-19)

* **What landed.** The owner's four hand-verify findings from AI-1, in order, plus the
  paste-honesty clause. (1) **Both AI composers are multi-line now.** `widgets/ai_composer.py`
  (new, shared): `AiComposer(TextArea)`, 2 content rows in a 4-row box — Textual is border-box,
  the `border: tall` rows live INSIDE the declared height (geometry.py:7, re-verified by
  row-dump). The root cause was measured at the venv source: 8.2.8's `Input._on_paste` keeps
  only `event.text.splitlines()[0]` — a pasted multiline ask lost everything after the first
  newline, silently. `TextArea` inserts the whole text; `enter` inserts a newline; a paste taller
  than the box is NAMED on the panel's note line / the region's status line
  (`pasted {lines} lines · ctrl+g sends all`) instead of hiding. (2) **The send chord is
  `ctrl+g` (0x07 BEL), owner-ruled after the full key inventory** — modified Enter does not exist
  on the classic wire (C2 deferred; BM2's raw-CR negative stands), alt doors are banned,
  `ctrl+s` is the editor's own save here, `ctrl+backslash` was REJECTED on the owner's
  measurement (0x1C is the pty default VQUIT and `apps/terminal/surface.py` encodes it
  deliberately — a termios special no BINDINGS-table enumeration can see; the recorded rule for
  the next inventory), `ctrl+b` is tmux's prefix (the product's own `run-tmux` wrapper would
  swallow it). `ctrl+g` is decoder-named with no alias fold, claimed by no table in this window's
  chain (bashrc's app-local comment door is the only nhsd claim — the BM2 coexistence model), and
  BM2 already pty-proved the byte arrives. Bound on the composer, NON-priority: it answers only
  while the composer holds the keyboard. (3) **The f9 answer scrolls.** `AiAnswerScroll
  (VerticalScroll)` wraps `#ai-response` (the f5 diff's class — the old answer was a plain
  `Static` and never COULD scroll: a capability gap, not a bindings gap), `ctrl+l` (owner ruling:
  dedicated toggle door, NOT tab — the desktop cycles windows with it — and NOT auto-focus) moves
  the keyboard composer↔answer both ways; the pane's `check_consume_key` consumes printables so
  the desktop's priority `q` cannot fire while it holds the keyboard (the terminal surface's
  contract, the vim-`:wq` precedent), scoped to the CHAT answer ONLY — the same filter on the
  inline diff would strip the region's `a`/`r`; the diff stays a plain `VerticalScroll` (pinned
  structurally). Focus is visible via the input affordance (`border: tall $border-blurred` →
  `:focus` `border: tall $border` — theme tokens, zero rows); arrival feedback rides the note
  line (`answered · ctrl+l scrolls`) without focus theft. (4) **The doors name themselves:** the
  f9 panel wears `AI CHAT` as `border_title` on a `border: round $primary` frame (the repo's own
  pattern — paints on existing rules, never as a text row, no colour literals); the f5 door's
  identity rides its EXISTING head Static (`AI inline edit · f5 closes`, kept verbatim) — one
  mechanism per door, no duplicate.
* **Row budget, every constant named, border-box honest:** `AI_PANEL_MIN_ROWS`/`PANEL_ROWS`
  8 → 13 (frame 2 + note 1 + composer 4 + answer 3 + buttons 3), `REGION_INLINE_MIN_ROWS`
  12 → 13 (composer +1), `AI_REGION_MIN_ROWS` derived 15 → **16** — which EQUALS the editor's
  default 76×19 window's content rows: ZERO slack, and the equality is PINNED not documented
  (`RegionFloorsTest.test_the_default_editor_window_meets_the_floor_exactly`, arithmetic +
  behavioural on an unresized window — owner ruling: the next added row fails a test, not
  first-use docking). `REGION_COLS`, `AI_PANEL_MIN_COLS`, `CHROME_ROWS`, `MINIMUM_SIZE`, the
  registry default: untouched; no rows were clawed from the diff/answer viewports or the
  three-row button boxes (owner clause).
* **Integration facts measured here (each pinned):** 8.2.8 messages carry no public `.sender`
  (the IDE's `.control` precedent) — the composer's messages carry their widget; `TextArea.Changed`
  BUBBLES, so the view's dirty handler is now scoped to the document area (`event.control is
  self.area`) or composer typing would dirty the buffer; `TextArea.render_line` is the document
  seam (the label sweep reads `render_lines` for frames now); `max_scroll_y` is stale inside the
  handler that grew the content (the arrival note compares lines to `content_region.height`);
  animated `scroll_home` leaves an asymptotic float residual (arrival uses `animate=False`).
* **Ground rule D, proven both ways:** the focused composer consumes its own table — including
  `f6`/`f7` (the BM2 collision class; the editor binds neither) — and `f5`/`f9`/`f12`/`escape`
  still bubble, headless AND over a real pty; the negative legs (document focused, modal up,
  terminal child) are pinned too. Key-help derivation (C4 R3): composer-local bindings are
  outside `table(NhsdApp, WorkspaceScreen)`; `test_wm`/`test_survival` run green, no retarget.
* **Retargets (all NAMED, none deleted, none weakened):** the brief's "UNCHANGED" pins could not
  stay literally unchanged where they query `#ai-prompt` as an `Input` — impossible by
  construction once item 1 lands; the owner's own ~1197 precedent (mechanical type/query/
  submit-path only, every assertion intact) was applied at every such site, each commented. The
  submit test RENAMED `test_enter_submits_…` → `test_send_key_submits_…` (the only name change);
  `RegionFloorsTest` grew the literal `REGION_INLINE_MIN_ROWS == 13` pin, `RegionLabelsTest.SWEEP`
  first rung 18 → 19 with the floor, `test_menubar.py` and `test_registry.py` floor docstrings
  re-derived (the registry's "dock opens on a default window" promise STANDS as written). The two
  original `RegionPtyTest` methods are byte-identical. Untouched as ruled: `nhsd/app.py`,
  `tools/wizard.py`, `tests/test_wizard.py`, `nhsd/settings.py` (no schema field — the mirror
  guard never fired), `OllamaLiveTest`, `services/ai.py`, the hint line + `test_menubar.py` hint
  pins (left together, said why: the line already clips at the desktop-minimum width — the AI
  doors sit in the clipped tail — so discoverability rides the composer frame, the note line, and
  the README).
* **Tests.** `tests/test_ai.py` 76 → 88 (+12, 1 renamed), `tests/test_ai_region.py` 41 → 54
  (+13: the zero-slack pin, `RegionComposerTest` 4, `RegionAnswerScrollTest` 3, survival +1,
  pty +3, and the AI-2-review negative pin `test_composer_edits_never_dirty_the_document` +1 —
  the multiline composer + send byte + f12-from-composer + `AI CHAT` on the wire, the
  scroll door + q-shield against a test-owned LOOPBACK endpoint, and the BM2 reverse pin: raw
  0x07/0x0C land in a terminal CHILD's file, the desktop steals nothing). Targeted totals on the
  final tree (session env): `test_ai` 88 OK / `test_ai_region` 54 OK / `test_ai_inline` 25 OK /
  `test_i18n` 41 OK / `test_menubar` 33 OK / `test_architecture` 66 OK / `test_wm` 105 OK /
  `test_keymap` 38 OK / `test_editor` 62 OK / `test_bashrcview` 63 OK / `test_settings_app` OK /
  `test_registry` 31 OK and `test_survival` 37 OK under `env -u NO_COLOR -u FORCE_COLOR -u
  COLORTERM` (both classes fail in-session ONLY on the recorded NO_COLOR terminal-render defect).
  Two E-era in-region tests were hardened to §0e's threading.Event gate (named, strength kept)
  after the transient-busy-window race was measured on this box. Full suite: **CERTIFIED** on the
  landed tree `7794a2d` — idle+alone, inside tmux, venv interpreter, under `env -u NO_COLOR -u
  FORCE_COLOR -u COLORTERM`: **`Ran 2764 tests in 5603.089s` / `OK (skipped=1)`**, exit 0, no
  failure and no flake fired so no rerun was needed. **+25** over the re-collected 2739 baseline
  (test_ai +12, test_ai_region +13). Wall-clock 14:30:40.218Z → 16:04:06.157Z = **5605.939s**.
  **2764 OK (skipped=1)** is the suite of record for `7794a2d`; the 2739 sentence below stays the
  record for AI-1/`266fd34`, and the `FAILED (failures=8, errors=37)` line below stays a
  REPRODUCTION, never a baseline.
* **Record note on the land step:** commit `7794a2d`'s message carries an unreplaced placeholder
  from the land step (`<reconciled> OK, skipped=1` where the certified number belongs) and is
  left as-is by design — amending four published refs across two remotes is not worth a cosmetic
  fix — so these doc lines, not the commit message, carry the true number.
* **A product finding outside this chunk (recorded, unfixed, not this chunk's file set), with
  the suite-of-record wording stated exactly:** the SUITE OF RECORD remains **2739 OK
  (skipped=1)** under `env -u NO_COLOR -u FORCE_COLOR -u COLORTERM` — unchanged by this chunk's
  measurement. A fresh session-env run of `266fd34` (the builder shell carries `NO_COLOR=1`)
  came back `Ran 2739 tests — FAILED (failures=8, errors=37, skipped=1)` — that is a
  REPRODUCTION of the defect below, not a baseline and not a suite of record: the count matched
  the record and every failing class passes standalone under `env -u NO_COLOR -u FORCE_COLOR -u
  COLORTERM`. The crash is real and product-side: the desktop
  booted with `NO_COLOR=1` raises `AttributeError: 'NoneType' object has no attribute 'color'`
  inside Textual 8.2.8's `filter.py:monochrome_style` when a TERMINAL window renders (the
  surface's render path hands the nocolor filter a `None` style). This advances
  `~/team/cards/NO_COLOR-render-crash.md` from needs-repro to REPRODUCED (blast-radius mapping
  stays with the card). Left to its own lane: AI-2 touches no terminal file.

## Post-release feature — AI-1: the second provider dialect (`ai.protocol`), and `api_key` earns its row (2026-12-18)

* **What landed.** Chunk AI-1, owner-briefed — one field, one branch, no new stack. `AiSettings`
  gains `protocol: str = "ollama"` (the schema's 63rd field; `AI_PROTOCOLS = ("ollama", "openai")`
  declared before the section so the default IS the table's first word), validated by the existing
  closed-vocabulary door `_one_of` — verbatim `shell.layout`/`terminal.mode` — so any other value
  (case, spacing, `azure-openai`, `vllm`, `null`) is refused with **one** line naming the whole set
  and the shipped default stands. `_ai_base_url` was **not touched**: a second dialect changes the
  path and the body, never the shape of an origin, and credentials in a URL stay refused outright (§9).
  `services/ai.py` now speaks the OpenAI-compatible shape **behind the doors it already had** —
  `_request`/`_call` are still the only transport, and `protocol` moves exactly four things: discovery
  (`/api/tags` → `GET /v1/models`, names from `data[].id`), completion (`/api/chat` →
  `POST /v1/chat/completions`, the same messages array), the body (`max_tokens` from the same clamped
  `ai.num_predict`; **`think` and `options` are not sent** — Ollama keys a strict server rejects;
  `"stream": false` stays explicit per owner ruling), and the reader (`choices[0].message.content`
  only — `usage`, `finish_reason`, a `reasoning` field and a second choice are ignored, a `delta` is
  not a `message`). Every bound crossed unchanged: 2 s status, 300 s chat, 60 s inline, 8 192 prompt,
  16 384 answer chars, **128 KiB read cap on both dialects** — no new number was invented.
  **`api_key` is a token now, not a reservation:** `_request` adds `Authorization: Bearer <key>` only
  when the dialect is `openai` **and** the key is a non-empty string (`None`/`""`/`"   "` send no
  header, not an empty one), and never on the `ollama` dialect — B1's
  `test_no_authorization_header_is_ever_built` stands exactly as written. The token never reaches a
  log line, an error detail or `origin()`.
  **The Control Panel:** the Endpoint group is `ai.base_url, ai.protocol, ai.model, ai.api_key`, all
  LIVE; `protocol` is a two-choice **cycle** row (`options = AI_PROTOCOLS`, the `shell.layout`
  mechanism — closed table, not a discovery), and `ai.api_key` **left `RESERVED_PANEL_FIELDS`** for the
  reason that exemption declared: the consumer landed. The pinned set moved four members → three, by
  equality. The panel has no masked-entry control and none was invented, so the token is an ordinary
  string row (visible while typed) — honest, because nothing writes it for the user, the presets doors
  still refuse the pair in **and** out, and the wizard still refuses to offer it. The model **picker
  needed no widget change**: it consumes the same `status().models` tuple on either dialect.
  **Behaviour change for existing users: none.** `enabled` still ships False, `base_url` still ships
  `http://127.0.0.1:11434`, `protocol` ships `ollama`, `api_key` ships `None`; a saved config gains
  nothing (the default word is never written), and every Ollama request is byte-identical to B1's.

* **Two owner rulings, taken before the code (2026-12-18).** (1) The **wizard mirror**: adding a schema
  field trips `tests/test_wizard.py`'s declared drift guard, whose own text says the mirror must grow
  in lockstep — ruled: grow it, paint `ai.protocol` as a plain `str` entry (the `choice` overlay is
  theme-discovery-only, W-R2, and this chunk does not generalise it), keep `ai.api_key` EXCLUDED
  unchanged, retarget 62→63 fields and 57→58 offered knobs **by name** in the W1/BM3 voice, and add a
  case proving the field round-trips through the wizard's write path. (2) **`stream`**: send
  `"stream": false` explicitly, and do not rely on the flag alone — add an adversarial fixture whose
  server ignores it and answers `text/event-stream` anyway. Non-streaming is a request we make **and**
  a response we validate.

* **What it does NOT do.** No streaming (a server that streams is a typed `BAD_RESPONSE`, never a
  partial paint); no conversation history, context management or token counting; **no cloud defaults**
  (a hosted endpoint is reachable only because the user typed an https URL and a token himself); no
  provider list, no per-task model, no second endpoint, no second transport — a third word is a typo,
  not a vendor; no new dependency (`urllib.request` already speaks https), no masked-entry widget, no
  retry, no proxy, no embeddings, no tool calling, no IDE wiring. Recorded limits: the nested OpenAI
  error object (`{"error":{"message":…}}`) is **not** parsed, so a remote 404 names the code rather
  than the vendor's sentence (the `model_missing` *kind* is identical on both dialects); the token row
  shows its value on screen; and no live OpenAI server exists on this box, so the dialect is proven on
  the exact wire and on real loopback sockets, with a real vLLM/LM Studio handshake left to the owner.

* **Tests.** `tests/test_ai.py` +28 (`OpenaiDialectTest` 27, `StreamingServerTest` 1 — the discovery
  URL/method/no-body, the Ollama tag list rejected on this dialect, `data[].id` skipping unusable
  entries, the pinned four-key body with `think`/`options` provably absent, `max_tokens` from the
  clamped bound, content-verbatim, six wrong shapes as `BAD_RESPONSE` with nothing painted, the inline
  round trip under the 60 s bound, four pre-wire refusals touching no socket, the header byte-exact
  when set on both paths and absent for three empty spellings, the token absent from a live log-capture
  and every error detail, 404 → `model_missing`, the other error kinds mapping identically, the read
  cap, `enabled=False` blocking **all** network on both dialects across all four doors, the default
  body pinned against B1's original, seven near-miss protocol spellings all speaking Ollama, and the
  nine-row validate/degrade table; the streaming liar runs on a **real socket** and the test first
  proves `"stream": false` was on the wire). `tests/test_settings_app.py` +1 and five existing AI
  assertions extended by name (refs tuple → eight rows, exemptions → three by equality, both new rows
  LIVE, the desktop pane cycles `ollama → openai` and persists a typed token through the one apply
  path, the 46×13 pin grows to eight). `tests/test_wizard.py` +1 (the write-path round trip) and the
  two count retargets. **Suite reconciliation:** the tree at `78dff44` measured **2709 collected**
  (matching the suite of record), and this tree measures **2739 collected** — +30, exactly the named
  additions, no renames and no removals. Targeted runs on this tree: `test_ai.py` non-live classes
  **73 OK**, `test_settings_app.SchemaDrivenRowsTest`/`GridTableTest`/`SectionHeadingUnitTest`/
  `PaneResilienceTest` **25 OK**, the three touched `SettingsDesktopTest` AI cases **3 OK**
  (145.7 s), `test_wizard` mirror/envelope/write classes **15 OK**, and `test_ai_inline` + `test_ai_region` +
`test_registry` **97 OK** (337.565 s, run with `NO_COLOR` cleared — that variable, set in this
session's environment and unknown to the project, trips Textual 8.2.8's `monochrome_style` on a
`None` style and fails the same two desktop tests on the untouched `78dff44` tree; recorded in
`architecture/development-notes.md`). **Full suite — certifying run (the gate):**
  `Ran 2739 tests in 5604.233s — OK (skipped=1)`, `EXIT=0`, tmux `ai1-certify`, alone on solaris,
  21:13:43Z→22:47:10Z (wall 1h33m27s), from an environment with all three agent-session variables
  stripped (`env -u NO_COLOR -u FORCE_COLOR -u COLORTERM`, verified on the running process: none
  present, `TERM=tmux-256color`). Pre-run proof 21:13:34Z: load `0.05` on 8 cores, 97–98% idle,
  6.8 Gi free, no tmux server, no code-server, no second agent; Ollama listening, so the live AI class
  **ran** rather than skipped. **2739 is exactly the predicted total** (2709 + 30 named additions, no
  renames, no removals) and the single skip is the baseline's own (`test_version`'s source skip).
  Duration sits inside the recorded band (6987 / 6710 / 5192 / 5187 / 5743 / 5343 / 5604). Post-run
  sweep: tmux server gone, no suite/pty process survives. **2739 OK (skipped=1) is the new gate.**
  *Earlier same-day gated run, kept as it happened:* `Ran 2739 tests in 5343.707s —
  FAILED (failures=1, skipped=1)` (tmux `ai1-suite`, 16:58:22Z→18:27:29Z). Its one failure was
  `test_terminal.PtyLauncherTest.test_child_term_and_env_overrides_reach_the_process`, caused by this
  agent session exporting `COLORTERM=` (present-but-empty) where the test asserts the pty child sees
  *no* `COLORTERM`: it failed byte-identically on the untouched `78dff44` tree and passed once the
  variable was unset; `test_terminal.py` and the launcher are untouched by this chunk. The certifying
  run above stripped the variable and came back green, which closes it. Zero AI-1-related failures in
  either run.

* **Files.** `nhsd/settings.py` (constants, the field, the `_one_of` line, three docstring corrections);
  `nhsd/services/ai.py` (the dialect branch, two parsers, the header line, four path constants, the
  scope docstring); `nhsd/apps/settings/categories.py` (two rows into Endpoint, `ai.api_key` out of the
  exemptions, the blurb and the deferred-features line); `nhsd/apps/settings/view.py` (the options
  branch, two LIVE tags, the header note); `tools/wizard.py` (the mirror knob + two count comments);
  `nhsd/services/presets.py` (the refusal **reason string** only — the rule and the refusal unchanged);
  `docs/ai-integration.md` §0j, `README.md`'s AI paragraphs, `CHANGELOG.md`, this note. No editor,
  region, widget, session, signal or key change; no new file; `apps/editor/` still three files.

* **Hand-verify — PASSED (owner, 2026-12-18, live LM Studio over LAN):** the owner walked the checklist
  below against a real LM Studio endpoint — openai dialect, LAN `base_url`, the `api_key` row, model
  discovery from `/v1/models`, and **both doors** (chat and inline) — and reported it clean, which is
  what moved AI-1 to certification. This closes the one gap the suite could not reach: fake openers and
  a loopback streaming liar prove the request shape and the degrade path, a vendor server proves it
  answers the same shape back.
  *Checklist as written and walked:* Control Panel → AI: the Endpoint group shows four rows; `enter` on
  **protocol** cycles `ollama` → `openai` → `ollama` with no prompt; the file gains
  `{"ai": {"protocol": "openai"}}` only while it is off-default; with a vLLM/LM Studio listening on
  e.g. `127.0.0.1:8000`, set `base_url` + `protocol=openai`, enable, and clicking **model** fills the
  picker from `/v1/models`; a typed `api_key` reaches that server's header (and a wrong key shows as
  the server's own 401/404 one-liner, not a traceback); with `protocol=ollama` and a key set, nothing
  is sent (B1's rule survives); `enabled` off still means no socket is opened by anything, on either
  dialect.

## Post-release feature — BashRC Manager BM3: saved presets (`bashrc.overrides`, the 15th config section), the Save door, `ctrl+s` (2026-12-17)

* **What landed.** BM3, owner-authorised — the persistence half BM2 parked. `settings.py` gains
  `BashrcSettings` (the 15th section, ONE field `overrides: dict[str, str]`, preset id → builder
  state; empty dict = today's behaviour exactly), `Config` gains `bashrc`, `SECTIONS` grows with it.
  Shape validation stays in `_build`'s generic `dict[str, str]` branch with per-field wording
  (`MAPPING_SHAPE_HINTS["bashrc.overrides"]`); semantics stay in the named `_bashrc_overrides`
  sanitiser, following `_window_sizes` entry-for-entry: **one bad entry drops with a warning that
  names it, its siblings survive**. The value grammar (ruling BM3-b) is seven `;`-joined pairs in one
  order — `userhost/path/dollar/colour` as `0|1`, then `userhost_color/path_color/dollar_color` as
  `default` or an exact classic-16 name (`bright white` with its space) — decoded STRICTLY, so a
  missing, repeated, reordered or misspelled pair drops the whole entry. Keys are the five shipped
  preset ids only; anything else is refused as **"not a shipped preset id"**. No user-named slots —
  custom presets stay parked under §13.
  `services/bashrc.py` gains the pure pair `override_state_to_str` / `override_state_from_str`
  (+ the vocabulary constants, all exported; UI-free, process-free, no file I/O).
  **Safety is by regeneration, not by filtering**: a config value is never a PS1 template — the
  seven pairs are the whole grammar, so `$(...)` has nowhere to live — and what the app applies is
  always `builder_template`'s product, which `template_is_safe` holds for by construction and the
  planners re-check anyway. Decoded values arrive in exactly the shape the builder's own
  `_builder_state()` produces, so a saved preset regenerates byte-for-byte.
  `apps/bashrc/view.py` reads the map **at mount** (the Editor's access route verbatim:
  `getattr(self._desktop, "config"/"config_service", None)`, no parallel mechanism), drops and NAMES
  anything that will not decode, and grows the File menu with **`Save presets...`** and
  **`Restore built-ins...`**, both confirm-first and both writing through the Control Panel's own
  door — `validate_pair` → live `Config` → `ConfigService.save()` off-loop. **`ctrl+s` opens the Save
  door** (C2 R1 freed it at desktop level). Nothing autosaves (ruling BM3-a): builder edits stay in
  memory until the door is used, and the status banner states the truth on its first line —
  ` · {n} unsaved` while the working map differs from what the window last read or wrote,
  ` · {n} saved` once it matches. Saved overrides are read at mount and NOT reloaded live
  (ruling BM3-d): a later external config edit takes effect on the next open; no `config.changed`
  subscription, no restart tag. **The Apply-to-`.bashrc` promise is untouched** — saving presets
  writes `config.json` and never the login file (pinned: bytes unchanged, `bash -n` never ran, no
  backup created, on both the confirm and the decline). `bashrc.overrides` joins
  `RESERVED_PANEL_FIELDS` (file-only, like `keys.map`/`window.sizes` — no Control Panel row and no
  dict editor in this chunk), and the wizard excludes it with the same named reason, so
  **offered knobs stay 57** (62 fields − 5 excluded: the excluded list grew in lockstep).

* **`ctrl+s` on the wire — proven, not assumed.** 0x13 is DC3/XOFF, so the real question was flow
  control, not the name. (1) Textual's classic decoder maps `"\x13"` → `Keys.ControlS` = `ctrl+s`.
  (2) No widget this window mounts binds it (measured across `TextArea`/`Input`/`Select`/
  `OptionList`/`Button`/`Checkbox`/`Switch`/`Static`/`VerticalScroll`/`Screen` and the menu-bar
  classes); the binding is `priority=True` like every other door here. (3) **IXON is a real risk and
  the driver is what removes it**: measured on a live `os.openpty()` pair, a raw-mode slave with
  IXON ON delivered `b'X'` for the write `b"\x13X"` — the line discipline ate the byte as XOFF —
  while with IXON CLEARED the same write delivered `b'\x13X'`. `LinuxDriver._patch_iflag` clears
  `IXON|IXOFF` before reading (its own comment: "Don't capture Ctrl-S and Ctrl-Q. (Like executing:
  stty -ixon.)"), asserted as a mask: `_patch_iflag(IXON|IXOFF|ICRNL|INLCR|IGNCR|IXANY) == IXANY`.
  (4) End-to-end: the shipped desktop on a real pty at `TERM=xterm` in a sandboxed `$HOME` answers
  the raw byte with the Save door's own sentence, keeps painting afterwards (a following `ctrl+l`
  re-reads a file changed outside the app — no XOFF freeze), writes nothing without a confirm, and
  exits 0; the negative is pinned too (with the source `TextArea` focused, `ctrl+s` leaves the
  document byte-equal). The proof passed, so no fallback key was needed.

* **Tests.** +40 (0 removed, 0 renamed): `test_bashrc.py` 97 → 108 (round trip over every colour and
  flag, the canonical spelling, `default` → `None`, identical regeneration, two drift pins — schema
  vocabulary == service tables and schema-accepts ⟺ decoder-accepts — a 22-shape refusal battery,
  and the end-to-end `$(touch)` pin through `validate` → `plan_apply`/`plan_insert_block`),
  `test_settings.py` 80 → 93 (`BashrcOverrideShapeTest`, mirroring W1's suite method-for-method,
  plus the named retarget of the shallow-shape exemption set from two mapping fields to three),
  `test_bashrcview.py` 47 → 63 (mount applies / drops-and-names saved overrides, no live reload +
  next open reads it, Save confirm → write with the file-untouched and no-gate pins, decline writes
  nothing, clean window says `Nothing to save`, Restore built-ins clears and leaves no `{}` litter,
  bare mount refuses by name, the ` · {n} unsaved` / ` · {n} saved` literals with the count comparing
  encoded states, the menu-sheet keyboard walk to both doors, and the `BashrcSaveKeysPtyTest` wire
  legs), `test_wizard.py` and `test_settings_app.py` retargeted in place (61 → 62 fields with an
  explicit 57-offered pin, pageless set grows to three, `RESERVED_PANEL_FIELDS` equality grows to
  four — all STRENGTHENED, none weakened). Five assertions retargeted by name with their reasons in
  `architecture/development-notes.md`.

* **Suite — two runs, and both are stated.** **First run: `Ran 2709 tests in 5692.767s` —
  `FAILED (failures=3, skipped=1)`** (tmux, solaris alone and idle, 05:56:59Z→07:31:55Z
  18-Dec-2026). **Count reconciled exactly**: 2669 + 11 + 13 + 16 = 2709, no renames, no removals,
  and no BM3 conditional fired (the one skip is the baseline's own). Three failures, each rerun
  standalone, none a BM3 defect, **no test edited to force that run green**: (1)
  `RegionInlineFlowTest.test_the_editor_keeps_working_while_the_request_runs` — the known
  double-Enter flake (in-suite `2 != 1`; standalone FAIL then OK); (2) `test_editor.LargeFileTest`
  5 MB p95 gate (`560 ms` vs the 500 ms budget in-suite; standalone **OK**) — **not** written off as
  a load flake: the box was at load 0.09 when it fired, so a repeat on a provably idle box is a
  genuine slow-hardware-class finding (the lesath shape), not a roster entry; (3)
  `BashrcKeysPtyTest` (BM2's real-pty leg, not on the known list) — fails at its first wire
  assertion in isolation, and **proved pre-existing by running the same test in a throwaway
  worktree at the baseline `7691264b` with no BM3 code: it fails there too** (control 3 pass / 4
  fail vs BM3 tree 2 pass / 4 fail in isolation; `test_bashrcview` **63 OK** twice as a full module).
  **Certifying run, after (3) was fixed in the harness as a named BM3 addition (below):
  `Ran 2709 tests in 5743.721s` — `OK (skipped=1)`, EXIT=0** (tmux `bm3-certify`, solaris idle,
  08:31:31Z→10:07:17Z 18-Dec-2026, zero `FAIL:`/`ERROR:` lines). **This is BM3's suite of record.**
  Same reconciliation, same single baseline skip, and none of the first run's three failures recurred;
  the only test-tree change between the two runs is the named harness fix. Durations 5692.767 s and
  5743.721 s both sit inside the prior band (5187.638 s at this commit, 6987.740 s at BM1) — recorded
  as measured.

* **BM3 addition (certifying phase, 2026-12-18): the pty boot-window race is fixed in the harness, in
  BOTH real-pty legs.** `tests/test_bashrcview.py` — new `pty_wait_until` helper plus a readiness gate
  in `BashrcKeysPtyTest` and, on the owner's follow-up ruling, the same gate in BM3's own
  `BashrcSaveKeysPtyTest.test_raw_ctrl_s_reaches_the_save_door_on_a_real_pty`: the legs used to fire
  their chord the moment `block: absent` painted, and that string is painted at **compose** from
  `text=None`, while the mount reload worker still holds the view `_busy` — so `_start` refused the
  chord with "Busy — one operation at a time." (measured: the refusal sentence was on the wire in
  exactly the 2 of 6 isolated legs that failed). Each leg now waits for the facts it depends on — the
  WM's active marker and the first paint made off disk — as a condition, not a sleep. Assertion
  strength kept and **proven by planted violations in scratch copies**: dropping the `f7` binding still
  fails the first leg at the door assertion and neutering `_render_source` fails it at the new gate;
  dropping the `ctrl+s` binding still fails the second at "raw ctrl+s never reached the save door" and
  the same `_render_source` neuter fails it at its new gate, with the leg passing again once `view.py`
  was restored byte-identical. Result 6 pass / 0 fail standalone (was 2/4) and `test_bashrcview`
  **63 OK** (409.824 s; re-run 63 OK after the extension). No product file changed, and **no suite
  rerun for the extension**: it adds no test, removes none and moves no assertion, so the certified
  **`Ran 2709 tests in 5743.721s` / `OK (skipped=1)`** stands as the record — stated plainly in
  `architecture/development-notes.md` so nobody reads it as a skipped gate.

* **Known-flake roster (owner ruling 2026-12-18): now 6.** `test_editor.LargeFileTest` 5 MB p95 gate
  added **as a watch item**, explicitly not as a load flake — the box was at load 0.09 when it fired,
  and the standing clause is that a repeat on a provably idle box leaves the roster and becomes a
  genuine slow-hardware-class finding, the shape of the dated fleet analysis of 10 Dec 2026 (fleet
  history in owner records, not a repo record). The pty boot window takes **no** entry: the race is
  closed in the harness. Full wording in `architecture/development-notes.md`.


## Post-release feature — BashRC Manager BM2: redesigned layout, preset builder, user-line editing, the promise evolves (2026-12-14)

* **What landed.** BM2, owner-authorised. `apps/bashrc/` (now three files, §2's cap) ships the
  owner's mockup: titlebar, an **app-local menu bar** (File/Edit/View — the editor's shared
  `widgets/menubar.py`; mouse-clickable, `f12` door, every entry an existing action with its
  chord derived from the live `BINDINGS`, one executor), controls beside a **selectable
  read-only plain `TextArea`** of the file (no editor-adapter import; selection semantics need
  no subclass — 8.2.8 measured), presets bottom-left, **preset builder** bottom-right (segments
  user@host/path/$ toggles, colour switch that HIDES the three ANSI-16 dropdowns when off —
  classic 16 only, no 256/truecolour), and a **full-width Output preview row** (the
  long-username overflow fix). Floor (80, 20), default (92, 28) as §14's audited pair; below
  the floor the window **opens anyway** with an honest "widen the window" banner — never a
  refusal; `layout_budget()` states the row arithmetic and a test pins it closes at every rung.
  **The promise evolved** (owner ruling): two-party ownership — nhsd owns its hash-tracked
  MANAGED block, the user owns everything else and may DIRECT edits: **Comment/Uncomment**
  (dynamic label from the selection, whole-line expansion, the ACTIVATES warning line inside
  the confirm modal, diff-confirm never skipped either direction) and **Insert before/after**
  (moves the single block, never stacks, warns when a later PS1 would override it — bash
  last-wins). Every directed edit runs the FULL pipeline: warning + backup + `bash -n` +
  diff confirm. The edited-block refusal gained the per-action **Overwrite** door (`o`; never
  automatic, never remembered — refused twice, asked twice, pinned), and the service gates
  force on `authored`: hand-authored and foreign-agent headers stay hard refusals. The
  foreign `NHSD-*` marker family (the owner's live OWUI block) and TAKEOVER interiors are
  BLACKLISTED from every user-line feature **even via Overwrite** (end-to-end pinned). The
  block comment sentence now states the new promise; the ownership-hash migration is the
  hash's self-consistency — BM1-era blocks stay `intact`, the first Apply replaces them with
  a comments-only diff (pinned against a frozen old-text fixture). **Live status**: the banner
  repaints on Reload AND on focus return (screen-focus watch, no poll loop); mouse honesty: no
  Control Panel toggle exists, so the status states the terminfo `kmous` truth and tags
  `mouse off` persistently when the terminal denies it. Keys: f7/ctrl+d/ctrl+l/ctrl+y STAY,
  f12/ctrl+g/ctrl+f/ctrl+o arrive — all app-local, all `priority=True` (the source TextArea
  binds f7/ctrl+d/ctrl+y and would eat them otherwise), all classic-wire-safe. Owner re-review
  mid-chunk (both rulings landed): insert-before MOVED ctrl+j→ctrl+f — 0x0A is the line-feed
  byte (`keys.py` decodes it `ctrl+j`/`newline`; enter is 0x0D), so an LF-sends-Enter client
  must never fire an edit door, and the repo's own C2 keymap ruling (`shell/keymap.py`) had
  already refused ctrl+j on that family; the f12 "collision" flag was a documentation phantom —
  the shell binds no f-keys at all, every nhsd f-key is app-local, BM1's sentence is corrected.
  The raw-pty leg drives f7/f12/ctrl+g/ctrl+f/ctrl+l over real bytes, a declined modal writes
  nothing on disk, and a raw CR provably does NOT fire the insert door (reverse pin).
  Builder state stays in-memory (persistence is BM3); no settings section, no Control Panel
  field, no desktop key, no dependency, `app.py` untouched.

* **Tests.** +64 (0 removed, 0 renamed): `test_bashrc.py` 56 → 97 (migration fixture, foreign
  grammar, comment/insert planners, force boundaries, exhaustive builder-grammar safety + the
  `$(touch)` probe re-aimed at builder output), `test_bashrcview.py` 24 → 47 (eight-key wire
  pins, menu-door pins, the Overwrite semantics incl. foreign-exclusion, the desktop comment
  round trip with the modal warning, the builder never-writes proof, focus-return repaint,
  keys answering under TextArea focus, the enter↛insert reverse pins (run_test + raw-CR wire),
  the row-budget and pane-desync guards, BM1a's PAINT technique carried to all nine buttons +
  builder words + menu chips at default/floor/max, and the real-PTY leg). Nine BM1-era
  assertions retargeted (eight view methods + the registry geometry test's two bashrc entries
  — each named in the dev-notes entry and the chunk report; every claim kept or strengthened).
  The PAINT pins caught two real relapses the suite had to
  fix: Checkbox/Switch tall borders (BM1a's disease, one CSS rule now covers the family) and
  the reactive label flip not re-laying-out its auto-width box. Full suite (tmux, alone, idle
  solaris): the pre-re-review tree measured **Ran 2668 in 5192.699s, OK (skipped=1)** (Run A —
  14 Dec, zero failures, exact prediction); the final tree after the owner's binding rulings
  measured **Ran 2669 tests in 5187.638s — OK (skipped=1)**, 19:08:22Z→20:34:53Z 14 Dec 2026,
  zero failures, zero errors, no known flake fired, prediction (2668 + 1 reverse-pin method)
  matched exactly. Termination note documented as lifecycle behaviour: SIGTERM is eaten by the
  suite's own installed handlers — killing a run needs SIGKILL, whose cost (skipped cleanups,
  one orphaned temp dir) is recorded in the dev-notes entry.

* **Docs.** README "later rulings" gained three BM2 rows (the promise evolution; the app-local
  menubar authorisation — with the honest finding that NO written no-menubar prohibition ever
  existed to reverse; the 3-file inventory); `architecture/development-notes.md` carries the
  full BM2 entry.

## Post-release feature — BashRC Manager: managed-block `~/.bashrc` editing + the PS1 app (2026-12-13)

* **What landed.** BM1: the desktop edits the user's prompt without ever owning their file.
  `services/bashrc.py` (pure logic, the `spellcheck.py` pattern — zero process contact, spawning
  stays exclusively with `LauncherService`) ships the marker grammar —
  `# BEGIN NHSD MANAGED (nhsd:bashrc:<id>; managed-by=nhsd; sha256=<hex>)` /
  `# END NHSD MANAGED (nhsd:bashrc:<id>)` plus the read-only `NHSD TAKEOVER` kind — and a
  parser that ONLY REPORTS: unclosed/orphan/mismatched/nested/duplicated markers and TAKEOVER
  wraps become named findings, a block whose body no longer matches its header hash is
  `edited-by-user`, a header with a foreign `managed-by` is not ours either; nothing is ever
  auto-fixed, adopted, or deleted. The planner appends our block AT END OF FILE (bash's
  last-PS1-wins overrides Debian's earlier default without touching a line of it), replaces
  in place ONLY an intact same-id block, re-applies byte-identically (`noop`), and on a
  missing `~/.bashrc` offers to create one holding ONLY our block. Five fixed PS1 presets
  (plain, user@host, two-line, colour, slim), single-quoted, static escapes with colours
  inside `\[ \]` — no `$(...)`, no backticks, anywhere we generate; the live preview is pure
  Python token substitution against sample user/host/path (the file is never sourced or
  evaluated, tests included). The write pipeline: plan → temp copy (XDG state, outside the
  repo) → REAL `bash -n` through the launcher (missing/stalled/refusing bash = refusal with
  the child's verbatim stderr, file untouched — degrade, never brick) → unified diff →
  explicit `y`/enter confirm → re-check disk sha ("changed on disk — reload") → timestamped
  backup FIRST (`~/.local/state/nhsd/bashrc-backups/`, 0700/0600, newest 10 of our names,
  foreign files untouchable) → atomic temp+fsync+`os.replace` preserving the file's own mode
  bits. `apps/bashrc/` (2 files, the 13th app, §3's two places: subpackage + one `APPS` line):
  preset list + live preview, block status (present / absent / EDITED BY USER / hand-authored /
  duplicate + malformed findings), Apply / Remove (intact-only, with the same refusal —
  "resolve it by hand") / Reload / Restore-from-backups / Details, and the read-only whole-file
  pane. Keys: app-local `f7` / `ctrl+d` / `ctrl+l` / `ctrl+y` — the last classic-safe free f-key
  (f1 help-collides, f11 emulator-risk, per the editor's measured inventory) plus ctrl chords,
  every action also a button, no alt/digit-only door anywhere (SSH rule); the hint strip is
  DERIVED from `BashrcView.BINDINGS` through `shell/actions.chord_display` — no hand-typed help
  rows. Folds instead of clipping: <56 cols the source pane moves into `Details`, <14 rows the
  preview/hints/backups fold away, and at the 40×12 floor status + presets + both button rows
  survive with every key still answering. No new settings field (v1 is file-only), no new
  service on the context, no chord on the rails, `app.py` untouched.
* **Tests.** +80 (0 renamed, 0 removed; BM1a amended +2 label pins on the same landing):
  `tests/test_bashrc.py` 56 (grammar round trips,
  idempotent re-apply, the full findings matrix, takeover read-only + never blocking,
  warn-not-undo hand-authoring, foreign-agent ownership refusal, preview purity — an
  `$(touch …)` shaped string provably never executes —, backups keep-10 + modes + foreign-file
  survival, the whole write pipeline including changed-on-disk in both directions, non-UTF-8
  bytes standing, and no-temp-litter); `tests/test_bashrcview.py` 24 (15 full-desktop flows on
  a real `LauncherService` and the real `bash -n` in a sandboxed `$HOME` — append/replace/noop/
  remove/restore, every refusal path byte-checked, the stale-plan door proven after
  confirmation, the missing-bash degrade, both hint-strip derivation proofs — plus the bare-
  mount fold ladder at 80×24, 46×13 and the 40×12 floor and the no-launcher refuse; BM1a's two
  label pins — every button painted whole at 64×18 / 40×12 / 100×30, and the five `_()`-short
  keys never drifting to blank or icon).
  Guards retargeted (all ADDITIVE, named in the dev-notes entry): `test_registry`
  `audited_overrides` +`bashrc: (64, 18)` and `audited_minimums` +`bashrc: (40, 12)`;
  `test_tiles` serpentine route + short-row probe generalized (strength kept, the 12-app
  exact-rectangle artifact retired by arithmetic). Everything else — both-directions registry
  equality, id==package, one-exec-door AST, services purity, `app.py` ≤190, i18n marks, the
  8.2.8 pin — passed UNTOUCHED. Real bugs the suite caught (fixed here, disclosed): a refused
  non-UTF-8 load could have been mistaken for an absent file and entered the create path
  (now gated by `_load_refusal`), `OptionList.clear()` does not exist on 8.2.8 (repaints froze
  behind the guard), and the original single five-button row clipped `Details` at the floor.
  One more the suite did NOT catch, found by the owner live (BM1a, 2026-12-14, same landing):
  the compact one-line-button rule painted BLANK COLOURED BARS — Textual's `Button` ships
  `min-width: 16` and tall top/bottom borders, so a `height: 1` box had zero label lines at
  EVERY size and the third action button sat outside the 28-cell pane; fixed in view CSS
  (border none, min-width 0), pinned by rendering each button and asserting its label is in
  the painted strip at default/floor/comfortable — the old `region.width > 0` ladder assert
  proved a box existed, not that a label painted.
  Carried one-liners: settings.py / shell/actions.py were **already fixed by P3's E-R8** —
  verified in place, not re-edited. Suite (BM1a-amended): 2525 + 56 + 24 = **predicted 2605
  OK**; measured full-suite: **Ran 2605 in 6710.674s, OK (skipped=1)** — solaris idle, tmux,
  14 Dec 2026, zero failures, no flake fired (BM1's first measurement, 2603 in 6987.740s on
  13 Dec, predates BM1a's two label pins; the arithmetic delta is exactly those two); the skip
  delta 2→1 is the `test_tiles`
  short-row guard's rectangle-skip converting to a RUN (16 tiles are no longer an exact
  3×5 — the retargeted general probe passes; no guard weakened), and BM1's own no-bash
  conditional never fired on this box.
* **Docs.** `architecture/development-notes.md` 2026-12-13 BM1 entry (design, both guard
  retargets, deviations; amended 2026-12-14 with the BM1a blank-label diagnosis+fix under the
  same entry — one landing, no separate heading); this file gains the P3 retro entry the F2 review flagged (the
  export/import doors chunk never left a CHANGELOG line) AND the W1 pending-line amendment;
  the §2 map update lives in `architecture/README.md`'s later-rulings table row per the
  split-file rule (the frozen mirror body is not edited — recorded as a deviation from the
  brief's wording, resolved by the README's own disagreement clause).


## Post-release enhancement — per-app default window size: `window.sizes`, the 14th config section (2026-12-12)

* **What landed.** W1: a new `WindowSettings` section with one field `window.sizes`, a `dict`
  of **app id → "COLSxROWS"** (e.g. `{"terminal": "100x30"}`). The shipped default is empty, so an
  untouched config behaves exactly as before. The schema validates **shape only** — value `digits
  x digits`, both ≥ 1, within a 512×256 typo ceiling; key a non-empty ASCII token ≤ 64 — and refuses
  a bad **entry** by name while the good ones survive (one typo never drops the whole map, the
  `keys.map` precedent). It never checks membership: `settings.py` imports neither the registry nor
  the window manager, so an id for an app on another box is silently inert — which is what keeps a
  preset portable solaris→lesath. The one read seam is `WindowManager.open_spec`, precedence caller
  size > config `window.sizes[spec.id]` > `AppSpec.default_size` > `DEFAULT_SIZE`; the WM's existing
  `clamp_size` still does the real fitting (so `"10x5"` lands floored, not broken), no window is
  resized retroactively, and session restore's saved geometry — which arrives as the caller's
  explicit size — outranks the config default. **File-only v1:** `window.sizes` joins the Control
  Panel's `RESERVED_PANEL_FIELDS` exactly like `keys.map` — no fake dict row (§10) — and rides the
  presets engine with zero edits to it (R8 accepts the section the moment `Config` has it; the batch
  engine already carries `dict` values). Geometry authority unchanged (§4).
* **Tests.** +24 (0 renamed, 0 removed): `tests/test_settings.py` `WindowSizeShapeTest` (13, the
  shape matrix + entry-drop-not-map-drop + unlisted-id-inert + round trip) and the shallow-shape
  guard grown to name both mapping fields; `tests/test_wm.py` `PerAppSizeTest` (8, the precedence
  chain, clamp floor, no-retroactive-resize, and the **real** `_restore_one` path proving saved
  geometry beats config); `tests/test_presets.py` `WindowSizeRoundTripTest` (3, apply-vs-hand-edit
  byte parity + verbatim entry-shape refusal); `tests/test_settings_app.py` `RESERVED_PANEL_FIELDS`
  equality pin grown by one named member. Suite: 2501 + 24 = **predicted 2525 OK (skipped=2)**;
  measured full-suite: **2525 OK (skipped=2) in 5062.673s**, solaris idle box, 2026-12-12
  (amended at BM1 land — the pending step skipped twice before; it is now a checklist item).
  One failure in that run was the known load-sensitive flake
  `tests/test_searchperf.WarmQueryGate.test_candidate_bound_caps_the_work_not_just_the_page`
  (556.4 ms vs the 400 ms warm budget), passed standalone idle (4 OK, 8.275 s, p95 176 ms) —
  recorded, harness lane, not a W1 defect.
* **Deviation (disclosed).** Adding the 14th section takes the live schema to 61 fields, which turned
  `tests/test_wizard.py::SchemaMirrorTest` (pinned at 60; `test_wizard` was outside W1's run list) red.
  "no wizard changes" is the W1 rule, so this was surfaced to the owner and, on approval, resolved with
  the minimal in-kind mirror sync that C1 used for `keys.map`: `"window.sizes"` added to the wizard's
  `EXCLUDED`, the `window` section given no curses page, and the two `60` literals retargeted to `61`
  (offered knobs stay 57). `tests/test_wizard.py` 35 OK. `tools/wizard.py` and `tests/test_wizard.py`
  were touched ONLY for that sync, with the owner's ruling; nothing else in the wizard changed.


## Post-release feature — presets export/import doors in the Control Panel (2026-12-11; retro entry, added 2026-12-13)

* **What landed.** P3 (installer-wizard groundwork 3/4, commit `985860d`): the two preset doors
  inside the Control Panel — **Export** (`PromptScreen` path, blank = `~/nhsd-presets.json` with a
  confirm that names it; an existing file answers `ChoiceScreen` where enter KEEPS and `r` replaces)
  and **Import** (`read_batch` off-loop, corrupt/empty/oversize a named refusal that keeps the file
  bytes whole, then a new `PresetReviewScreen` modal listing every pair with the armed `ai.enabled`
  door stated and the owner's phrase, decline = zero setattrs/saves/renames, confirm = apply to the
  LIVE config + one `ConfigService.save()` for the batch). E-R1: boot's batch applier was promoted
  to the single shared engine `presets.apply_pairs` — the door and the boot path run THE SAME
  engine (boot-parity round trip proven byte-for-byte, not assumed); E-R4: `ai.api_key` is
  stripped at export (never crosses machines) and refused at import behind it (defence in depth);
  E-R2: every non-live knob is named by the panel's own `_APPLIES` buckets (restart/new-window/
  new-launch, `keys.map` honestly under restart — no hot-reload invented). The rail grows an 11th
  category "presets" (`Category.doors`, data-only) with the coverage partition untouched. No new
  app, no new keybinding, no new dependency; `app.py`, `install.sh`, `tools/wizard.py` untouched;
  the envelope FORMAT stays P1's version 1.
* **Tests.** +30 (2471 + 16 + 14 = **predicted 2501 OK (skipped=2)**; measured full-suite 2501 OK
  in 5256 s, solaris idle, 2026-12-12 — the figure carried in the commit message): `test_presets.py`
  30 → 46 (BatchEngineShared, ExportEnvelope, ExportWrite, DoorRead, DoorPath, RoundTrip — P1/T1's
  30 UNTOUCHED is the refactor's proof); `test_settings_app.py` 70 → 84 (a dispatch pin plus
  `PresetDoorsFlowTest` 13 on the file's own full-desktop pattern). Guards retargeted: none —
  nothing weakened, deleted or renamed. Deviations 1–7 are recorded in
  `architecture/development-notes.md` (2026-12-11 P3 entry), including the boot-parity-not-in-memory
  round trip (deviation 3) and the blank-path confirm fixed in the product to the safe reading
  (deviation 2).

## Post-release rework — the keybind & palette rethink: one action spine, the palette as the action surface, the Help app (2026-12-08/09)

* **What landed.** Five owner-ruled chunks (C0–C4, 2026-12-08/09) plus this documentation landing (C5,
  2026-12-09), on the single mechanism §1 asks for: **one registry of desktop-wide actions** now decides
  every chord, every palette shell row and every help line. C0 (`d184e8a`) was the pre-merge menubar
  hotfix — mouse row activation (press posts `Pressed` before the blur-close; `on_click` removed so a
  real-terminal click can never double-fire; bubbling left byte-identical, deviation from the sketch
  measured and named). C1 (`78b6f72`) added `nhsd/shell/actions.py`: frozen `Action` records (`id`,
  `action`, `label`, `key`, `category`, `scope`, `priority`, `target`), `GLOBAL` as a faithful
  transcription of `WorkspaceScreen.BINDINGS`, and the generation wired **provably no-op** — the golden
  lists (`EXPECTED_WORKSPACE_BINDINGS`/`EXPECTED_APP_BINDINGS`) were captured from the live
  pre-refactor classes and AST-compared before the hand-written list was replaced, so C1 changed no
  behaviour, and it left `app.py` untouched at its 190-line cap. C2 (`e831579`) is the owner-ruled key
  change through that one place: **seven launch chords freed** (`ctrl+a/s/f/l/g/backslash/@`; `AppSpec.key=""`),
  `ctrl+t` kept by name, the `alt+1..9` family **retired** (the §0 P7 wire lesson — kitty-only bytes —
  turned into a removal), `ctrl+b` freed (the `▲ n` chip stays the door; the `06`-vs-`13` tmux-prefix
  contradiction resolved by ruling), `ctrl+w` reclaimed with priority inside Files/Search/Packages/
  Settings (+15 each, the Editor pattern), and `ctrl+f` **re-homed app-local** as Editor/IDE Find (R5).
  C2 also added the `keys.map` route: `nhsd/shell/keymap.py` (405 lines) validates every override —
  unknown ids warned per entry, the fixed safety set refused (alias-folded, wire-checked against the
  terminal surface's own encoder), framework-table collisions refused — with `handle_bindings_clash`
  bounded (cap 32, one notify per probe) and the app.py guard raised 190→210 as the named, owner-approved
  third step. C3 (`eb081d0`) amended §14's "palette = app launcher only": `nhsd/shell/palette.py`
  (315 lines) adds `ShellActionProvider` (every desktop-wide door, derived from `GLOBAL`; rails excluded
  — the launcher already lists them) and `ContextActionProvider` (the focused window's own rows via the
  `palette_actions()` duck hook), with targets **captured at discovery** and refused loudly if the window
  closed — never "whatever is focused now" — and **one executor** (`actions.run()` → `App.run_action`
  with a caller-handed `default_namespace`), through which chords, menu rows, chips and palette commands
  now dispatch identically (`SkipAction` verified as a clean no-op where the hand-rolled `getattr` path
  used to raise). C4 (`a83d176`) retired the `?` overlay: the registered `apps/help` app (2
  files, six derived tabs — Desktop / This window / Apps / Terminal / Remap / Mouse) opens on the
  **same key, new destination**; `widgets/keyhelp.py` is deleted and its derivation moved onto the
  spine (`actions.table()`/`EXTRA_HELP`/`chord_display()`), so the post-P23 rule — the help table is
  DERIVED, never hand-typed — survives the surface it was written for.
* **The keyboard today (derived, not retyped).** `actions.GLOBAL` is 16 entries: the window four
  (`tab`/`shift+tab`/`ctrl+w`/`ctrl+n`), the fixed classic-wire workspace pair, the two rails
  (`ctrl+t` terminal — C2's named exception — and `?` help — C4's re-point), `ctrl+r` run,
  `ctrl+delete` session, and the six priority `Ctrl+Shift` tiling chords. Every README table, the palette's
  shell block and the Help sheet are generated from this list plus `registry.APPS`; the golden deltas are
  enumerated by name at each step (`tests/test_actions.py`, `PRE_C2`/`PRE_C3`/C4 captures), none weakened.
* **Docs landing (C5, owner ruling R1: incremental, never big-bang).** Root `README.md`: every keys
  table checked or regenerated against the live derivation, and the prose the rethink made stale is
  corrected at the named sites (panel hint sentence, `?`-overlay wording, freed-rail openers, palette
  scope, IDE `ctrl+w`, Layout inventory); `architecture/README.md` carries the §2 inventory row C3/C4
  deferred plus the C4 row's landed note; `docs/img/keyhelp.svg` is gone — `help.svg`, captured from the
  real app by `tools/make_screenshots.py` (its `frame_keyhelp` became `frame_help` at C4), replaces it;
  frozen records `00`–`23` and the topic mirrors are untouched, as always.
* **Tests, measured.** Suites of record on the owner's box, idle+alone, explicit `.venv/bin/python`:
  C0 **Ran 2269** (`failures=1` — the `test_editor` 5 MB perf envelope test, first firing, now the named
  known flake; standalone idle rerun OK 19.543 s), C1 **Ran 2286 OK (skipped=1)** (= 2269 + 9 actions +
  7 keymap-shape + 1 keys-category), C2 **Ran 2326 OK (skipped=1)** (+37 keymap, +2 actions, +1
  term_widget; 0 removed, 6 renamed), C3 **Ran 2350 OK (skipped=1)** (+8 `test_actions`, +14 new
  `test_palette`, +1 `test_menubar`, +1 `test_keymap`; 0 removed, 3 renamed), C4 **Ran 2394 OK
  (skipped=2)** (+5 `GoldenEvolutionC4Test`, +3 `PanelHintTest`, +36 new `tests/test_help.py`; 0 removed,
  4 renamed; the two skips named: the source-tree condition and the tiles exact-rectangle precondition
  that 12 apps now satisfy). C5 changed no code: 2394 is the arithmetic expectation, 0 added, 0 removed.
* **Not done here (named).** `debian/changelog` gets **no** entry: a deb-version bump is a release
  decision, and the rethink is untagged work on `testing` — the release pass owns it (see
  `architecture/versioning.md`). The keymap **UI** in the Control Panel (`keys` is the 10th category,
  reachable by rail/arrows, no digit shortcut) stays C1's tracked debt. The tiles ragged-row test's
  synthetic-list upgrade stays in the harness lane.

## Post-release feature — the editor menu bar: one-row strip, overlay sheets, `f12` door, the layout re-derivation (2026-12-06)

* **What shipped.** The editor window gained a one-row menu strip — `File / Edit / View / AI`
  as mouse-clickable chips plus `f12` as the keyboard door — and its menus are OVERLAY SHEETS
  (the IDE Shortcuts panel's dismissal pattern adapted into the new shared widget
  `nhsd/widgets/menubar.py`; no app imports another app, §1 rule 4). `f12` opens/closes,
  `↑`/`↓` walk entries, `←`/`→` walk menus, `enter` runs, `esc` closes. Every entry CALLS AN
  EXISTING ACTION DOOR — the same `action_*` method the shipped chord runs (18 entries: Open/
  Save/Save As/Close window; Cut/Copy/Paste/Undo/Redo/Find/Find next/Find previous/Replace/
  Go to line; Word wrap/Spelling; Inline edit/AI chat) — and the chord each sheet line prints
  is READ BACK from the live `EditorView.BINDINGS` / `EditorTextArea.BINDINGS` tables
  (`menu_tables()`/`_first_chord`), never hand-typed: a rebound key renames the line, a
  deleted binding leaves an empty chord, and the shift-skip rule means the sheet only ever
  advertises classic-wire chords (`Save As…` shows `ctrl+j`, not the kitty-only `ctrl+shift+s`
  that sits earlier in the same table). No new action, no new feature, no new settings key.
* **The door key, by live inventory (Phase 0).** The brief's expected candidates were ruled
  out from the tree, not from memory: an AST scan of every `BINDINGS` list in `nhsd/`, all
  30 `textual.widgets` classes with bindings, `TextArea`'s own table (f6/f7 only), and 8.2.8's
  `_ansi_sequences.py`. The surprise: **`ctrl+p` is taken** — Textual injects it as the
  *priority* command-palette binding whenever `ENABLE_COMMAND_PALETTE` is on, and `nhsd/app.py`
  turns it on; pressing it in a live editor window opened `CommandInput` and stole the text
  area's keyboard (measured this session). With `ctrl+@` (calculator), the whole classic
  control-byte space claimed, and the owner-listed f2/f4/f5/f6/f7/f8/f9/f10/f11 taken, the
  free classic-SSH-safe keys were f1 and f12. **f12 won**: its wire is the bare CSI-tilde
  `ESC[24~` — 8.2.8's own table, the same entry class as the shipped pty-proven f5
  (`ESC[15~`)/f9 (`ESC[20~`) — while f1 arrives as SS3 `ESC OP` (keypad-application-mode
  family). Both legs proven live before the binding was written: a minimal app on a real pty
  at TERM=xterm with a focused `TextArea` delivered raw `ESC[24~` to a PLAIN (non-priority)
  container-level f12 binding, and the same bytes into the real `python -m nhsd` were inert
  (no palette, no state change, app healthy afterwards, clean exit).
* **Focus, per the chunk F rules, closed STRUCTURALLY.** The only focusable piece of the
  affordance is the strip itself, which is never hidden — the overlay and sheets hold no
  focusable widget at all — so the F defect (hiding a subtree that holds the focused widget
  and letting `Screen._reset_focus` pick an accident of the DOM) is unreachable here, not
  merely ordered around. Every close path (key, `esc`, outside click, entry press, resize,
  focus loss) still runs the view's ONE shared `_hand_back_keyboard()` first — the structural
  pin that the view holds exactly one `.screen.set_focus(` is re-checked, extended to the
  widget file, and the closed strip sets `can_focus=False` so it can never park the keyboard
  on an inert widget (the same parked-focus class F killed in the dock). `f5`/`f9` put any
  open sheet away first; the blur door closes the menu WITHOUT dragging the keyboard back.
* **No user trapped by the overlay.** The known hazard of the IDE pattern (an absolute sheet
  hiding the controls beneath): the dismissal overlay starts BELOW the strip (the bar's titles
  stay clickable while a menu is open — press a title to switch, the open title to close), a
  press anywhere else in the body lands on the sheet and means ONLY "close" (nothing under it
  is hit-tested: no cursor move, no button fired — pinned by click test), presses inside the
  sheet stop at the sheet, and the overlay's height is trimmed by the strip's row so it never
  reaches the window's bottom border / resize grip (absolute-child regions are NOT
  parent-clipped — measured: untrimmed `height:100%` + `offset:0 1` bled one row onto the
  border). Zero timers, zero pushed screens, zero lingering state after any close (pinned).
* **Layout pass, re-derived from the live post-E/F tree.** The strip costs the editor body
  ONE row, accounted INSIDE the editor (`MENUBAR_ROWS` from the widget): `AI_REGION_MIN_ROWS`
  14 → **15** (= inline body 12 + status/hint 2 + strip 1), the width floor unchanged 72, and
  the WM's `CHROME_ROWS`/`MINIMUM_SIZE` untouched (geometry.py's comment honoured; both
  re-pinned in the moved test). Default 76×18 → **76×19** so the text area keeps its 13 rows
  (measured: bar 1, text 13 at default, content 74×16 = floor+margin; 19 − 3 WM chrome − 3
  bar/status/hint = 13 = what 18 − 3 − 2 was) and the default keeps a row of margin ABOVE the
  floor instead of sitting on it (E's rejected posture). The strip is always present —
  collapsing, never hideable: below `titles_width` (26 for the four English titles, measured
  from the table) it yields the whole labels for a single `Menu` chip door to the SAME sheets;
  whole-or-absent, never a truncated word (pinned by a width sweep across every reachable
  window width plus a forced-threshold collapse leg, since the 30-column WM floor currently
  keeps 26 above it — the branch is live for longer locales and the IDE port).
* **A DOM experiment that FAILED and why the shape is pinned (measured, not theorised).**
  Wrapping `#editor-main`/status/hint in a `#editor-body` container (to scope the overlay)
  added a THIRD hop to the bubbled `Changed` path (area→main→body→view), while E's settle
  chain (`area.call_later → view.call_later`) only ever outlasts TWO hops — a late `Changed`
  landed after `_load_settled` and a freshly opened buffer lied "modified" (reproduced: the
  region's own `test_opening_always_lands_clean` failed). The strip is therefore a SIBLING
  row and the overlay an absolute sibling positioned by `offset: 0 1`, leaving the settle
  machine the exact pump shape E's fix was written for (the CSS comment in `view.py` records
  this; 8.2.8 has no `top`/`left` for widget CSS — measured).
* **Tests.** `tests/test_menubar.py` NEW, 28 tests: geometry (floor arithmetic + untouched WM
  constants, one-row strip, 13 text rows at default, dock opens at the new floor and refuses
  one row below naming the raise, zero columns cost); the width sweep (whole-or-absent titles/
  Menu/hint at every reachable width + forced collapse + anchored door; sheet rows whole; the
  sheet's width derived from the table); the key routing (closed menu is DARK: document keys,
  f5/f9, esc-note exactly as shipped, the closed bar not even focusable; open: arrows walk +
  wrap + clamp, enter runs the mapped action, esc closes; every close door lands the keyboard
  on the text and the next f12/f5/printable reaches the window — the owner-repro pattern;
  outside click dismisses with cursor/text/region untouched, hit-tested through
  `get_widget_at`; title press switches/toggles; the structural pin that the sheet holds no
  focusable widget); the action map (every item names a real `action_*` on its table, every
  chord derived — shift-skip live — activation spied to the SAME method, chordless browsing
  touches no buffer/dirty/history); hygiene (the widget source holds no timer/worker/import-
  acquisition/push_screen; exactly one `.screen.set_focus(` in the view and none in the
  widget; all five close doors leave no overlay/selection/tabbable state; a modal declines the
  door); hint-consistency (every `ctrl+X word` claim in the hint line must match a real
  `EditorView.BINDINGS` entry through the same derivation, plus the §23-shape planted-drift
  probe — the class written against the pre-fix string, which it catches); and the real-pty
  leg (raw `ESC[24~` opens the File sheet — asserted with the sheet-only needle
  `Save As`, negative-checked before the press — `ESC` closes, printables paint in the
  document after the close, the palette still answers, exit 0). Retargeted pins,
  by name, none deleted or weakened: `test_ai_region.RegionFloorsTest.
  test_the_floor_arithmetic_matches_its_two_sources` (14 → derived 15, now also pinning
  `CHROME_ROWS=3` and `MENUBAR_ROWS=1`), `test_registry`'s audited `editor` default (76,18 →
  76,19, docstring rewritten to name the strip's row) and
  `test_terminal_and_editor_open_at_their_spec_sizes_fully_on_screen` (same number). Targeted
  runs, this tree, Ollama listening: arch+registry+menubar+ide **Ran 203, OK** (670 s);
  editor+ai+ai_inline+settings_app+apps+session+i18n **Ran 362, OK** (1142 s);
  wm+workspace+settings+ssh_caps+tiles+calculator **Ran 299, OK** (1305 s). The owner-gated
  full pass, idle box, Ollama left listening:
  **`Ran 2263 tests in 4069.950s — OK (skipped=1)`** — the skip is the pre-existing
  `test_version` source-tree entry alone; the known region flake did NOT fire on the idle
  pass. Reconciliation: **2237** (the chunk-F commit-message total, named as remembered —
  the pre-change full suite was deliberately NOT re-measured, per the owner's ruling; my own
  first baseline attempt overlapped concurrent edits and was discarded as contaminated)
  **+ 26** new menubar tests **= 2263, exact**; 2 hint-consistency tests then landed after
  that pass (with a one-string hint fix below and one stale comment), re-verified targeted:
  menubar+editor+i18n+architecture **Ran 197, OK** (650 s). A confirming full-suite pass on
  the final tree (expected 2265) is the owner's call.
* **A pre-existing user-visible lie found BY the derivation, fixed with a pin.** The
  hand-typed hint line said `ctrl+] prev · ctrl+6 next` while the live BINDINGS run
  `ctrl+] → find_next` and `ctrl+6/^ (0x1E) → find_previous` — two chords, both words
  swapped; the sheet, deriving from the table, could not print the same lie, which is what
  exposed it. Corrected to `ctrl+] next · ctrl+6/^ prev`; the README editor-keys row re-worded
  to match; `MenuBarHintConsistencyTest` guards every hint claim against the bindings (the
  hint must stay one marked literal per §21, so this consistency is test-guarded, not
  derived-by-construction — the probe case proves the guard bites on the exact old string).
* **Pre-existing flake found, recorded, NOT papered over.** During the region re-runs,
  `RegionInlineFlowTest.test_the_editor_keeps_working_while_the_request_runs` (and once
  `test_apply_refuses_after_any_change_and_names_the_fix`) failed INTERMITTENTLY. Proven NOT
  this chunk: with the strip's `yield` line removed the failure still fired (2/12), and on the
  **untouched HEAD tree** (`git show HEAD:...` files swapped in, then restored) it fired 1/12.
  Mechanism (headless, standalone): the send-time double-Enter guard is a *pump-order*
  invariant under `IsolatedAsyncioTestCase`'s debug-mode scheduling pressure — the same
  class as the recorded 2026-12-05 `test_wm` mount race (UNFIXED, future chunk, test-harness
  lane). Instrumented runs (14×, tracing `on_input_submitted`/`on_ai_region_inline_sent`)
  always showed the guard holding (`sub, busy=True, 'second'` blocked) yet the failure still
  fired uninstrumented — a heisenbug on the harness side. Disposition: recorded here with
  reproduction odds, no assertion changed, no sleep added; the inline latch is E/F chunk
  territory and out of this chunk's scope.
* **Out of scope, found and NOT built (no existing action path exists to call):** New buffer/
  window file (`EditorView` has no `action_new` — the IDE app does), **maximise** (WM-implemented but
  deliberately unbound — `test_architecture` pins that ruling; a menu item would silently undo
  it), font/zoom, show-line-numbers toggle (a compose-time face setting, no live action), tabs/
  buffers, and anything reaching another app (settings/theme) — §1 rule 4: no app-to-app calls.


## Post-release defect fix — the AI region's close-focus loss: one shared hand-back, the decision caret, the variant audit (2026-12-06)

* **The defect, measured.** Owner report: `f9` chat → `f9` close → the window answers NOTHING —
  the border paints active but f-keys, typing and the editor all ignore the keyboard; closing
  `f5` inline did not show it. Reproduced headless and traced into the 8.2.8 sources: both doors
  run the same `_close_region()`; the asymmetry is Textual's hide-then-blur rescue —
  `Widget._on_hide` → `blur()` → `Screen._reset_focus` — which after a CHAT close ends in
  `set_focus(None)` (no focusable siblings in the panel) and after an INLINE close parks the
  keyboard on the hidden diff `VerticalScroll` (sibling `display` is checked, ancestors' never
  is). `focused is None` drops `EditorView` out of every binding chain (the chain is
  `(Screen, App)`), so no key reaches the window at all; the active border is WM bookkeeping,
  not focus. The inline leg was half-dead too: keys bubbled through the parked scroll,
  printables vanished. Same probe also caught `AiChatPanel.on_mount` focusing the prompt while
  the dock is hidden — B1 below-dock residue since E made the panel a permanent child.
* **One shared restore, run first.** `EditorView._hand_back_keyboard()` — the view's single
  synchronous `screen.set_focus` — puts the keyboard on the text input BEFORE any path hides or
  switches region bodies: toggle-close (both modes), `esc`, the floor-shrink door, a mode switch
  (which then keeps B1's open rule: the new mode's field takes the keyboard), Apply, and Reject.
  Every later `_reset_focus` is a no-op. `tests/test_ai_region.py::RegionKeyboardSurvivalTest`
  pins the owner's exact repro (f9, f9, then f9/printables — and the f5, esc, shrink and switch
  variants) and structurally counts the restore so a second copy fails the test, not the user.
  `test_the_f9_f9_f9_repro_survives_the_real_wire` carries the repro over a real pty at
  TERM=xterm (measured failing before the fix, green after).
* **The decision caret (owner ruling — continuous flow).** `_InlineEntry` now carries the
  send-time capture point. A successful Apply lands the caret at the END of the applied edit
  (`_edit_end_location`, character coordinates, one- and multi-line) with the keyboard back in
  the text; Reject and a plain close restore the capture point exactly — guarded so an
  untouched caret performs no edit at all (the one-undo invariant crosses byte-identical); an
  open/close with no send never moves the caret. `RegionDecisionCursorTest` pins all three.
* **Theme audit.** `#region-apply` is now the `primary` variant — what chat's `Insert` wears
  (one variant per decision class; `Reject`/`Clear` stay `default`); no region CSS carries a
  hex or `rgb()` colour (pinned). The panel's mount focus fires only when actually on screen.
* **Suite.** `tests/test_ai_region.py` 26 → 41 (new classes named above + the pty leg). All
  §11 A/B1/B2/E inline invariants — pin, one-undo, timeouts, `num_predict`, exact-group cancel,
  floors, labels — untouched; `services/ai.py` again zero changes; no new settings keys, no new
  dependencies; no existing focus test weakened. Record: docs/ai-integration.md §0h,
  `architecture/development-notes.md` (2026-12-06).


## Post-release feature — the right-docked AI region: one column, two modes, the blank-control fix (2026-12-05)

* **What shipped.** `widgets/ai_region.py` — the editor's AI presentation is now ONE region
  docked right of the text (`#editor-main` hosts text + region side by side; status and hint
  keep their rows and the text keeps every row it had). `f5` opens it in **inline** mode,
  `f9` in **chat** mode; the same key closes, `esc` closes, and a switch cancels the other
  mode's in-flight worker by exact group (`editor-ai`, `editor-ai-status`,
  `editor-ai-inline`). The chat body is the unchanged `AiChatPanel` (same messages, same
  host-side `Insert` seam, same one undo); the inline body is an instruction field (Enter
  sends — capture and revision pin are taken AT SEND), a one-line status, the stdlib-`difflib`
  unified diff in-region, and whole-labelled `Apply`/`Reject` buttons plus `a`/`r` priority
  keys while the region holds the keyboard — keys and buttons post the SAME message into the
  SAME handler. All B2 invariants crossed unchanged (4000-char cut with the coordinates,
  pin-refusal by notification naming the re-invoke, one `TextArea.replace` = one undo, 60 s
  bound, `options.num_predict`, worker-drop on close/switch/buffer-move,
  data-not-instructions); `services/ai.py`'s request logic took zero changes, as ruled. The
  fullscreen inline prompt + review modal are retired and `widgets/ai_review.py` deleted (no
  consumer after E — §2's rule; the region is the piece the IDE port will mount).
* **The blank-control fix, at its source.** The owner's screenshot had a real structural
  cause: B1's `AiChatPanel` banded its `Button`s (three-row boxes: block borders + centred
  label) in a `height: 1` row — the label survived by layout luck. Both bodies now reserve
  the full button box (panel floor 7 → 8), the dock's fixed 40 columns size the row so two
  labelled buttons always fit (33 ≤ 38 usable), and a sweep test pins the rule for every
  size the floors admit: a control paints its label whole or does not appear.
* **Two races the harness caught and the chunk fixed.** The post-load settle chained on the
  wrong pump (area vs view) and could leave a freshly-opened buffer lying "modified" — now
  chained through both; and the region's one-in-flight latch now closes synchronously at
  send, not downstream in the view (the token/entry gates always kept the BUFFER safe; the
  fix makes "one request" a guarantee instead of queue luck).
* **Derived floors, one default moved.** Opening needs view content ≥ 72×14 — `REGION_COLS`
  (40) + §14's 32-wide window minimum (restated in the view, the pair pinned by test), and
  the inline body's whole-box 12 + status/hint. The editor's `default_size` moved 64×16 →
  76×18 (registry audit table moved with it): a default window whose first f5 answers "widen"
  ships the feature closed. No settings keys joined.
* **Tests.** New `tests/test_ai_region.py` (26: floors and their arithmetic, no-vertical-
  squeeze, mode switches and exact-group cancellation, send-time capture, key/button shared
  paths, one undo, pin refusal, the label sweep, the real-pty f5/f9 leg);
  `tests/test_ai_inline.py` 47 → 25 (the pure/transport half kept untouched, the retired
  surface classes replaced by name in the region suite); `tests/test_ai.py`'s panel desktop
  class and two neighbours ported to the region contract (extended by name, none deleted).
  Full suite: reported with the chunk's tail below, gated on the owner's idle-box go-ahead.


## Post-release feature — inline AI edits in the editor: f5, the diff review, the folded Chunk A (2026-12-05)

* **What shipped.** `f5` in the editor window is the inline AI door. It captures the target — the
  live selection, or (collapsed cursor) the cursor line ± `ai.inline_context_lines`, hard-cut at
  4000 characters with the range end cut alongside the text — pins the document (hash of
  buffer identity + whole text + range), asks one `PromptScreen` for the instruction (esc sends
  **nothing**), and puts the request on a worker: the editor paints, takes keys, and saves while
  the model thinks. The answer **never** applies itself: fences are stripped when a small model
  wraps them, and a modal diff review (`difflib`, stdlib) shows exactly what would change —
  `a` applies, `r` rejects, `esc` cancels, and `q` cannot leave through it. Apply re-checks the
  revision pin — any drift since capture **refuses** with one notification naming the fix — then
  replaces the range through the same `TextArea` edit door as typing: one `Edit`, one undo batch
  (a history `checkpoint()` isolates it), dirty like a keystroke. Chunk A was folded in by the
  owner's ruling after the chunk's STOP-and-report proved its premises absent: `ai.num_predict`
  (default 1024, bounds 64–8192) now rides **both** request bodies, `ai.inline_instruction` and
  `ai.inline_context_lines` joined the Control Panel's AI category (Assistant + a new Inline
  edits group, all LIVE), and the inline door carries its own **60 s** bound
  (`INLINE_REQUEST_TIMEOUT_SECONDS`) while chat keeps the §0c-measured 300 s ceiling untouched.
* **The key ruling, measured.** The brief asked for `f4`; `f4` is the IDE's *Next buffer* (bound,
  menu-listed, and proven by pressing it), and the brief's fallback class `f6/f7` belongs to the
  focused `TextArea` (`select_line`/`select_all`) — inert-to-harmful in an editor. `f5` is free at
  every layer the key travels through (8.2.8's f5 binding is a *commented-out* `select_word`,
  correcting a stale comment this file's own view carried), and over a **real pty at
  `TERM=xterm`** the classic byte `ESC[15~` arrives named `f5` and opens the inline prompt in the
  product — kept in the suite as `tests/test_ai_inline.py::InlinePtyTest`.
* **Measured on this box (live Ollama, 2026-12-05).** Inline asks: `0.8b` cold 10.4 s / warm
  4.0–7.2 s; `2b` cold 40.0 s / warm 6.4–6.7 s; all six replies arrived **bare** (no fences) —
  the extraction seam stands as the shape the brief mandates, not an observation forced this run.
  A cold 2B sits inside the 60 s bound but close enough to it that the timeout's wording
  ("it may be loading; try again") is the designed, tested outcome for the evicted-model case.
* **Files.** `nhsd/services/ai.py` (the inline door + pure capture/extract/pin helpers),
  `nhsd/settings.py` (three keys, shape rules, one constant source),
  `nhsd/widgets/ai_review.py` (new shared modal, §2's editor cap), `nhsd/apps/editor/view.py`
  (the f5 flow, one entry point `action_inline_ai` for the incoming menubar chunk),
  `nhsd/apps/settings/{categories,view}.py` (rows + LIVE tags). No new dependency, no git state,
  no session field, no new signal; model output stayed data at every step, and the editor
  package stayed three files.


## Post-release refinement — the System monitor gets boxed sections, one gutter, two columns (2026-12-04)

* **What.** Pass 2 on the same day, the owner's sketch: the four sections (**System**, **CPU &
  RAM**, **Disk**, **Network**) became bordered boxes drawn with *Textual's own* `border: round` +
  `border_title` (the IDE shortcut sheet's mechanism — zero hand-drawn box characters in content),
  arranged 2×2 (System | Disk over CPU & RAM | Network) and stacking to one column below the
  threshold *before any row is lost*. The sketch's bars box was titled "RAM" while listing CPU
  bars in it; the title says CPU & RAM, because a frame must not mislabel its own contents.
* **The alignment fix, structural.** The reported defect — the aggregate cpu bar starting at a
  different column than the `cpuN` rows because load/cores shared its line — is retired by design:
  load and core count got rows of their own, and every section now owns ONE label gutter, ONE bar
  cell count and ONE right-aligned value slot, so every bar in a box (and every padded `n/a` gap)
  starts and ends at the same column. Tests measure the first block glyph of every drawn bar row
  per section at seven widths — the invariant is asserted, not promised.
* **The fold, redefined and rung-tested.** Sparkline folds first, then per-core rows one at a time
  (newest first), IP, model, temp, host/OS, network, disk detail/bars, swap, RAM breakdown, load,
  core count; the 32×8 floor is the bars box alone with CPU, RAM and uptime — uptime relocates
  from the folded System box rather than being dropped. Rows that would wrap degrade their tail
  segment (buffers, net totals, disk segments) or the bar itself instead of pushing rows around.
  The declared default moves to the audited (64, 26); the interval names and the app's
  three-file cap are untouched.
* **Two service fields, and only those.** `cpu_model` (one cached `/proc/cpuinfo` read:
  `model name`/`Hardware`/`Model`, absent → `n/a`) and `ip_address` (UDP `connect()` to a literal
  address — a kernel FIB lookup, no packet, no DNS, cannot block; measured 0.03–0.12 ms; injected
  seam keeps every hermetic test off the network stack; cached on success, retried after a boot
  without a route). Disk read/write rates: **declined** — the service samples usage, not I/O
  counters, and this chunk's budget was two fields.
* **Tests.** `tests/test_apps.py` 82 → **85** and `tests/test_system.py` 80 → **92**; the pass-1
  layout pins were retargeted *by name* (the every-metric list, the missing-metric rows, the disk
  row's three segments at wide/degraded widths, the mounted box queries, the n/a-slot test, the
  fold ladder rewritten for `Report`, the live window rungs at 64×26 / 32×8 / 64×30) — none
  weakened, several strengthened (exact floor row lists, box visibility per rung, gap-row widths).
  Targeted runs: apps 85 OK; system+metric+dashboard+architecture+registry 242 OK; workspace +
  tray + session + tiles + startmenu + cli + version 181 OK (1 pre-existing skip); settings_app
  69 OK. The pass-1 timer guard passes over the new view unchanged; the pinned interval set is
  untouched. Full suite not run again for the same recorded reason: a concurrent installer agent
  works in this tree (`install.sh`, `tests/test_installer.py` carry their uncommitted edits).


## Post-release enhancement — the System app becomes a visual monitor (2026-12-04)

* **What shipped.** `ctrl+s` now opens bars, not a list: an aggregate CPU bar, a labelled bar per
  logical core, a RAM bar with a used / cache / free breakdown, swap, load, uptime, the P2 disk and
  net lines, and the hottest thermal zone. The app still samples nothing itself — one `SystemService`
  snapshot, one `system_changed` signal, and the app owns no timer (guarded statically *and* against
  the live message pump, §8). The service grew the missing metrics into the same sweep: per-core
  deltas from the `/proc/stat` buffer already read, swap and detail from the meminfo table already
  parsed, and `/sys/class/thermal` zones enumerated through their own `type` files — an absent
  machine says `n/a` (or `none` for real zero swap), never a fabricated zero bar.
* **Thresholds, not tweens.** Colour is a pure function of value: <60 % green, 60–85 % yellow,
  >85 % red; 70 °C / 85 °C for temperature — the bands where an interactive SBC starts losing
  clocks. Every bar sits beside its number (state is never colour-only), the palette is the bare
  ANSI-16 names P2 already used, and `ProgressBar`/`Bar` were measured and refused on the installed
  8.2.8: a `None` percentage bar is a live `auto_refresh = 1/15` animation timer per bar — exactly
  the `n/a` state this app must draw — and `Bar` is not even a public export.
* **Cadence, one number.** `system.sample_seconds` defaults 3.0 → 2.0 (inside §8's own "2–3 s"
  band, the owner's ask); the validator's repair fallback moved with it. The top panel, the System
  app and the Dashboard all ride this one clock — no app got a timer, the pinned interval *names*
  (`nhsd-clock`, `nhsd-system`) are untouched, and while the desktop is covered the sweep pauses
  and the monitor goes still with it.
* **The fold.** The app declares an audited `default_size` of (56, 23) (`test_registry.py`'s named
  list, the calculator's route) and the view folds by row budget: at the 32×8 floor the surviving
  shape is the CPU bar, the RAM bar and uptime; hidden first: sparkline, per-core block, host,
  temp, net, disk, load, RAM detail, swap. Rows are budgeted at their wrapped height, so the fold
  is honest at every width, and the two pinned assertions that name old numbers (the settings
  rejection test's default, the registry override list) were updated by name, not weakened.


## Post-release refinement — the Calculator's layout becomes a grid of keys (2026-12-03)

* **The finding.** Seen side by side with Windows Calculator, the app read as a text list where a
  calculator has a grid of keys. The cause was two CSS lines (`border: none; height: 1`), not the
  model: the core — four functions, `Decimal`, the §9 no-eval choke, the key contract — was right.
  **This is a view-only change**: `CalculatorModel`, `classify`/`press`, the Decimal context, the
  keybindings and the `SPEC`/registry/binding rows are untouched, and the AST/tokenize security scan
  passes with no edit to itself.
* **The grid.** Four columns, five rows, eighteen bordered keys, no empty cell: `C ⌫ ÷` / `7 8 9 ×` /
  `4 5 6 −` / `1 2 3 +` / `0 . =`, with `C` and `0` spanning two cells each and the operators down the
  right column in Windows' order (`÷ × − + =`). No memory keys, no ±, no percent, no scientific: the
  owner's feature set stays closed, so the top and bottom rows are completed by widening the two keys
  that earn the room rather than by inventing a fifth function. A span is a CSS width on the same
  button, so the columns line up and a click stays identical to a keystroke.
* **Keys stay the contract.** Buttons remain `can_focus = False` — a focusable button would steal
  `enter` from equals, and the view answers `initial_focus()` with itself — so the highlight is hover
  plus Textual's own pressed state, not a focus ring. Every button is tested against its own key from
  the same starting state, and the test also asserts the key *moved* something, so an inert button
  cannot pass by matching an inert key.
* **The folds.** `GRID_ROWS = 18` (2 display + 5 × 3 + 1 hint) chooses the shape: the grid at or above
  it, the previous flat text pad between `COMPACT_ROWS` and 17 (compact mode is a future feature, so
  it keeps working — the hint line returns with it), and display-plus-keyboard below 8, which is the
  32×8 floor case unchanged. The decision is one function reading the settled height, re-read through
  `call_after_refresh` — the fix for the mount-time latch this file already records.
* **Room, via the app's own `SPEC` line.** The grid's 18 content rows (plus the strip's 3) do not fit
  §14's 48×12, so the app declares `default_size=(48, 24)` and joins `test_registry.py`'s named
  `audited_overrides` list beside `ide`/`settings`/`terminal`/`editor`, with the measured reason written
  there and `min_size` left `None` so §14's 32×8 floor stays the WM's. The view negotiates nothing.
  Measured: 100×30 gives 48×24; the 80×24 floor clamps to 48×21 — 18 rows, exactly the grid — where the
  history strip is what declines, never the keys or the pad. One existing assertion was retargeted for
  it (the registry-shape test's `assertIsNone(app_spec.default_size)` → the exact audited number, still
  alongside `min_size is None` and still refusing a bare restatement of the default): a justified
  retarget, not a weakened guard.
* **Scope note, kept because it was a mistake.** This change briefly grew a WM hook (`initial_size()`
  consulted by `WindowManager.open`, plus tests for it) because the brief froze the `SPEC` line while
  also demanding a bigger window — two constraints that cannot both hold. The right move was to stop
  and ask; instead the scope widened, and it was reverted in full before commit (`nhsd/wm/manager.py`
  and `tests/test_wm.py` are byte-identical to the focus-fix commit). The reason a view-side resize
  cannot work is recorded in `architecture/development-notes.md` (2026-12-03): `open` applies the
  window's geometry *after* `mount` returns, so it can silently take the stock size back at a height
  the view already had — no `Resize`, nothing for the view to observe — which is also why the fix
  belongs in the registry, where the other four oversized apps already declare it.

* **History, ten lines, memory only.** `h` toggles a three-line strip of the last ten calculations,
  newest first, showing three and naming the rest. Nothing is written and nothing is restored: no
  file, no session field, and the app still has no `save_state` door at all (a test pins that). The
  bound is a trimmed list rather than `collections.deque(maxlen=10)` because `SecurityTest`'s import
  allow-list is a §9 guard and a layout change does not get to widen it. The trigger is the model's
  own settled line, so a divide-by-zero records nothing and a repaint is not a second calculation.
  Clicking a line to re-load a result was deliberately not done: it needs a model door (frozen here)
  or keystroke simulation, and simulation is wrong on exactly the interesting case — `-2` would type
  back as `2` with a pending subtraction.
* **Targeted runs.** <!--B_COUNTS-->


## Post-release fix — clicking inside the active window stopped stealing the keyboard (2026-12-03)

* **The report.** The editor's `f9` chat prompt works, until you click away from it — after that it
  can never be clicked back: the caret appears for a moment and the keyboard is in the document again.
  §0e (2026-12-01) had investigated the same symptom arriving after a resize and reported it as the
  general WM behaviour it is, deliberately not patched. `8b43d28` fixed it the next day; the hardening
  follow-ups (the Files control case, the negative predicate test, the corrected comment, this record)
  land with it here.
* **Cause, and the one-line fix.** `Window.on_mouse_down` posts `ActivateRequested` for *every* press
  inside a window, and `WindowManager.focus`'s already-active branch re-asserted `initial_focus()` on
  all of them. Textual 8.2.8 has already focused the clicked widget while routing the event
  (`Screen._forward_event` → `get_focusable_widget_at`), so a deliberate click inside the active window
  was being overruled by the window manager. The branch now re-asserts only when the press did **not**
  choose a focusable descendant of that window.
* **Measured correction.** §0e phrased the condition as "focus was actually lost (`app.focused is
  None`)"; in this harness a chrome press does not lose focus, it lands on the **`Window` frame**
  (`Window.can_focus` is True, so the border, the title bar and a non-focusable body region all resolve
  to it) — `None` is the classic-pty case. Both belong on the re-asserting side, so §4's border-click
  promise is intact either way; the code comment now states the invariant as measured.
* **It was never about the AI panel.** `Files` has no panel, no `Input` and no Phase B1 code, and its
  `initial_focus()` names the `DataTable` — so focusing `#files-tree` and clicking it used to hand the
  keyboard to the table. That control case is now a test (`tests/test_filemanager.py`), which is what
  makes the fix a WM fix rather than a panel accommodation.
* **Tests: 7 new, 0 changed.** `tests/test_wm.py` gains `TwoTargetBody` (the minimum shape that can
  distinguish the two branches — a body with two focusable children and an `initial_focus()`; the
  placeholder body cannot) and `ActiveWindowFocusTest`, whose five cases are the predicate's whole
  truth table: descendant (kept), frame (re-asserted, from three real chrome presses), `None`
  (re-asserted, §4 P7's measurement) and another window's child (re-asserted).
  `tests/test_filemanager.py::ActiveWindowFocusTest` pins the control case on the live desktop — click
  the tree, click a table row, click back, and the tree keeps the keyboard *and* answers `space` while
  the table's cursor does not move — plus the chrome press and the window-to-window activation.
  `tests/test_ai.py`'s owner-report case from `8b43d28` is unchanged. No existing assertion was edited
  or weakened anywhere: the numbers are in the runs bullet below.
* **Targeted runs.** `test_ai` 48 + `test_wm` 93 + `test_session` 32 + `test_filemanager` 98 in one
  process: **271 tests OK** (1 637.770 s). `test_wm` re-run whole after its new class was restructured
  into the module's own `async with` idiom and gained the call-counting case: **94 tests OK**
  (257.566 s). Negative control with the pre-fix branch restored: **7 of the 8 new cases fail
  verbatim** (`Ran 8 tests in 54.847s — FAILED (failures=7)`); the one survivor is §4's
  `set_focus(None)` guard, which must hold on both sides. No full suite — concurrent docs work in the
  tree makes a whole-tree number misleading.


## Post-release enhancement — the Calculator app and its chord (2026-12-03)

* **What ships.** `apps/calculator` — a four-function calculator (`+ - * /`, equals, clear, decimal
  point, backspace), registered as a proper `AppSpec` (`id` `calculator`, title `Calculator`, category
  `tools` — the registry key the start menu renders as **Utilities**) and reachable from the palette,
  the start menu, the desktop tiles and a new desktop chord, `ctrl+@` (Ctrl+Space sends the same key).
  The whole addition touched **exactly the two places §3 names**: the app's own subpackage (two files,
  under §2's cap) and one line in `APPS`. Nothing else was edited to make it appear — the menu buckets,
  the tile rows and the palette commands all read the registry, and the `ctrl+@` key-help row arrived
  by the 2026-12-01 derivation, unhandwritten. This is the first application added after the 0.1.0
  release, i.e. the first real exercise of the full app contract.
* **Keyboard-first, mouse-optional.** With the window focused, digits/operators/`.` type directly,
  `enter` equals, `c`/`esc` clear, `backspace` deletes the last entry — every action is a key. The
  button pad clicks route through the *same* state machine as the keys, and folds away below its own
  height, so the view stays keyboard-usable at the WM's 32×8 window minimum; the default 48×12 shows
  expression line, display line and full pad. Non-calculator keys (`?`, `tab`, `q`) are deliberately
  *not* swallowed — the desktop keeps its bindings while the window is open.
* **§9's hard rule: arithmetic, never Python.** No `eval`, no `exec`, no `compile`, no `ast`, no
  name-based dispatch (`getattr` included) anywhere in the package: input is a keystroke-keyed
  immediate-execution state machine whose entire reach is six methods behind two fixed lookup tables,
  so `__import__('os')` or `1+1; print(2)` can only arrive as *rejected characters* — reported, never
  executed. Divide by zero is a visible state answered in words (`Error` / `Cannot divide by zero`),
  exited by clear alone.
* **Decimal arithmetic.** Entries convert with `Decimal("…")` from digit keys — never `float` — under
  a fixed 16-significant-digit context, so the owner's named defect is gone: `0.1 + 0.2` shows `0.3`,
  `1.50 + 0` shows `1.5`, `2 + 3 * 4 =` chains immediately to `20` as on a real four-function
  calculator.
* **Key choice, measured not assumed.** `ctrl+@` is the only classic-wire (`0x00`, NUL —
  `Keys.ControlAt` in 8.2.8's own table) ctrl key bound by nothing: every letter `a–z` is taken by the
  desktop (`a/b/f/g/l/n/r/s/t/w`), the editor/IDE chords (`o/j/^/]/_`), or the framework (`Input`/
  `TextArea`: `c/d/e/k/u/v/x/y/z`; App: `q`), or has no distinct byte (`h`/`i`/`j`/`m` arrive as
  backspace/tab/enter — §0 P6's key-wire lesson again); ctrl+digit and ctrl+shift+letter do not exist
  as classic keys. `pilot.press("ctrl+@")` fired through the real binding machinery before the choice
  was made, and the documented-keys guards in `test_wm.py` pass over the new binding unchanged.
* **Tests.** `tests/test_calculator.py` (39): arithmetic incl. the `0.1+0.2` case, divide-by-zero and
  its single exit, chaining, clear, backspace, decimal handling, the entry cap; the security property
  pinned twice (AST scan of the package, and the payloads through the live choke with an exact
  accepted/rejected partition); the registry contract (spec fields, menu bucket, tile row, the one
  chord, the derived help row); the desktop harness — launch *through the registry*, type `2+2=`, the
  display answers `4` — incl. a real click on the pad and the 80×24 floor. Pre-existing guards
  unmodified and green: `test_registry` + `test_architecture` + `test_settings_app` (**166 tests,
  OK**), `test_wm` + `test_startmenu` + `test_tiles` (**139 tests, OK** — full outputs in the
  dated record in `architecture/development-notes.md`). One defect the suite caught and the app
  fixed: a size-driven
  `display: none` could latch from a pre-layout mount — the fold now re-reads the settled size via
  `call_after_refresh` (the same lesson `settings/view.py` records).
* **Dependencies, CLI, settings: unchanged.** Still textual+rich, still four flags, no new config
  key, no new service, no new interval (§8: one Decimal operation per keystroke, by construction).


## Release 0.1.0 — first versioned release; main/testing channels (2026-12-02)

* **Version 0.0.0 → 0.1.0.** `nhsd/__init__.py::__version__` is the single hand-edited source for
  the Python side; `pyproject.toml` derives it (`dynamic` + `attr`, so no second literal), and
  `debian/changelog` carries the same version as the package's sole source. `--version` and the
  top-bar/About identity read `__version__` directly — `importlib.metadata.version("nhsd")` is
  NOT usable from the development tree (nhsd is not installed into `.venv`; it raises
  `PackageNotFoundError` there), which is why the runtime sites read the module attribute. The
  agreement of the two hand-edited sites is guarded by tests (`test_packaging.py`'s existing pin
  plus the new `test_version.py`: SemVer validity, dpkg-version validity, `--version` output).
* **Channels.** `main` = proven work only; every release is an annotated tag `vX.Y.Z` on main,
  pushed to both remotes (GitHub `origin`, Gitea `gitea`). `testing` = where the builder lands new
  work; pre-releases from it are NOT tagged as releases. Debug is not a branch — `--debug` is a
  flag on the same code (§14). Fact, not a fix: `start_nhsd.sh --testing` exports
  `NHSD_TESTING=1` and nothing in `nhsd/` reads it; worse, the script passes its own flags through
  (`exec python -m nhsd "$@"`), so `--testing` reaches the four-flag CLI and nhsd exits 2 with
  "unrecognized arguments". Left wired as-is by instruction; recorded in
  `architecture/development-notes.md`.
* **Pre-release naming rule (verified, not assumed).** Debian orders a hyphenated pre-release
  ABOVE the release: `dpkg --compare-versions 0.2.0 lt 0.2.0-alpha.1` succeeds, so
  `0.2.0-alpha.1` would "upgrade" itself out of existence. The tilde form sorts BELOW
  (`dpkg --compare-versions 0.2.0~alpha.1 lt 0.2.0` succeeds) and orders `~alpha < ~beta`.
  Rule: Debian versions and `__version__` use `X.Y.Z~alpha.N` for pre-releases; the git tag stays
  SemVer (`vX.Y.Z-alpha.N`), the two spaces are mapped at the boundary. Plain releases
  (`0.1.0`) are identical strings in both.
* **No new dependencies.** setuptools-scm / bump2version / tbump are refused under §10's
  two-package policy (the version stays declared; consistency is enforced by a test, not a tool).


## Post-P23 enhancement — the taskbar workspace switcher & a derived help overlay (2026-12-01)

* **What ships.** A bottom-right **workspace switcher** joins the taskbar's right cluster (between
  the tray and the clock): one `Button` per workspace showing its number, the current one **bracketed**
  — `[1] 2 3 4` — so which workspace is on screen reads with **no colour at all**. This is the
  discoverability half of a feature that worked silently all along: the owner verified on solaris that
  `ctrl+pageup`/`ctrl+pagedown` switch workspaces, windows survive the round trip, and new windows
  inherit the current workspace. A click on a chip runs **exactly** `WorkspaceScreen.action_switch_workspace`
  — the keyboard's own action, one mechanism (the widget posts `Switched`, the screen handles it, §1:
  the strip reports, the screen acts). An empty workspace's number is still painted and still a door
  back; a single-workspace desktop renders one bracketed `1` (inert-but-visible — the honest state, not
  a hidden or false choice). The switcher is **ON by default** and the default desktop is **two
  workspaces**, because the widget *is* the discovery mechanism.
* **Control Panel → Desktop → Workspace switcher.** A new `workspace` config section: a boolean
  `show_switcher` and eight per-workspace colours (`ws1_bg`/`ws1_fg` … `ws4_bg`/`ws4_fg`), all **LIVE**
  — the strip re-syncs on `config.changed`, flips `display`, and repaints. Colours are offered as the
  closed **ANSI-16** table (`ansi_black` … `ansi_bright_white`), never a free RGB picker, for the §7
  SSH reason: an arbitrary RGB can arrive as unreadable mud on a terminal nobody has seen, the sixteen
  names are what that terminal already draws legibly. **No contrast validation** — an unreadable pair
  is the user's to choose and fix; only the shipped *defaults* are guaranteed legible (red/white,
  blue/white, and magenta + `ansi_bright_black` for 3–4). Persisted through the normal `Settings →
  ConfigService.save → config.changed` path, never `session.json`.
* **The help overlay is now DERIVED, not hand-typed (the root cause).** `widgets/keyhelp.py` builds its
  key column from `NhsdApp.BINDINGS` + `WorkspaceScreen.BINDINGS` at import, so a binding and its help
  line can no longer disagree — the exact class of drift that let the old table advertise `alt+2` as a
  workspace binding to terminals whose classic wire cannot even send `alt+digit` (the §0 P7 addendum:
  ESC-then-digit arrives as the bare digit; nothing binds bare digits on the desktop, so a bare `2`
  does nothing — measured). The `alt+digit` family is grouped onto **one** derived line that says
  "kitty-protocol terminals only; over SSH use ctrl+pageup / ctrl+pagedown"; the classic pair and the
  new `[n]` chip are documented as the real doors. This is a small, contained change (one module, no
  BINDINGS refactor), so scope item 4 shipped rather than stopping.
* **Textual 8.2.8 facts measured this pass.** The documented CSS colour spellings `bright_black`/
  `bright_red` **do not parse** (`Color.parse('bright_black')` raises; it suggests `ansi_bright_black`);
  the ANSI-16 list therefore uses the `ansi_*` family (all sixteen parse, each carries its palette slot
  so it survives every `color_system` tier). A framework `Button` renders three-to-five rows out of the
  box (`-style-default` ships a `tall` top+bottom border); `border: none !important` + zero padding +
  `min-width: 0` collapses it to the strip's one row — measured, so no bespoke widget was authored.
* **Landmines respected.** `taskbar.py` stays a `TRAY_SURFACES` member with zero `set_interval` (the
  widget is push-driven from `_sync_taskbar`); `workspace.py` still holds exactly `["nhsd-clock",
  "nhsd-system"]`; `apps/settings/` stays three files; `settings.py` imports no textual/rich; every new
  label is a literal `_()`. The one affordance-set pin (`test_taskbar_carries_the_documented_affordance_set`)
  and the schema-coverage pins were **updated to the new expected list**, not deleted or weakened.
* **Evidence.** 16 new tests (`test_workspace.WorkspaceSwitcherTest` ×10,
  `test_settings.WorkspaceSectionTest` ×4,
  `test_wm.KeyHelpTest.test_the_help_table_is_derived_from_the_real_bindings`,
  `test_settings_app.test_the_switcher_visibility_row_reaches_the_taskbar_live`); 3 pins updated by
  name. Full suite: **1995 tests, `OK`, zero failures, ~33.5 min**.
* **Refused / not done.** No window-move-to-another-workspace gesture (non-goal 2; it is already trivial —
  `WindowManager.move_to_workspace` exists and is session-tested — but it was not asked for, so it is
  left alone), no popup/overview, no workspace-count clamp work, no renaming/labels. No STOP was needed:
  `Button` collapses, and `apps/settings/` absorbed the rows inside its existing three files.

## Post-P23 refinement — model picker: `ai.model` selects, plus the resize-focus finding (2026-12-01)

* **What ships.** The Control Panel's AI **model row** became a discovered **selection**: one
  physical left-click selects the row and opens `ModelPickerScreen` — the house dialog shape
  (`ModalScreen`, bordered box, esc cancels at priority) with the framework's own `OptionList`
  as its body, so arrows/enter/click behave like the rail and the Start menu (§0: no second
  selection system). The lines are the endpoint's names **verbatim** (`qwen3.5:0.8b` on Ollama,
  `qwen/qwen3.5:0.8b` on a LAN LM Studio): the user never types a name the server could list,
  and provider spelling differences disappear because the list *is* the server's answer. The
  theme/dictionary mechanism stands untouched: `build_rows` still receives `ai_models` from the
  caller's mount-time probe (markers, the validate clamp, the yellow safety line all read that),
  and the caller — never the schema — owns discovery (§6, third application of the rule).
* **The accepted wait.** Opening the picker re-probes the endpoint so the dropdown is the
  server's *now*, and it reads as a load: the busy line (`contacting {endpoint}…` over the
  `waiting for the endpoint…` hint) stands until the answer lands. The wait is bounded by
  `STATUS_TIMEOUT_SECONDS` (2.0 s, unchanged), runs off the loop (`asyncio.to_thread` — a real
  `threading.Event`-gated test proves the loop stays live), and `ai.enabled` False answers
  instantly without touching a socket (the service's own gate). No `REQUEST_TIMEOUT_SECONDS`
  change, no new constant.
* **The fallback says why.** Off / unreachable / reachable-but-empty: the picker hands off to the
  **existing** free-text prompt so offline config editing still works, with the one-line reason
  above the ordinary question (`cannot reach {endpoint} — type the model name` etc.), and the
  typed value rides the same `validate → _apply → save → changed` path. A silent re-probe also
  clears the cached option list — the last real answer is the truth, so a stale list cannot veto
  a fallback-typed name — and `test_the_ai_pane_flags_a_model_the_endpoint_does_not_have` (the
  §0d model guard, untouched) keeps surfacing a stale saved name.
* **Apply tag: LIVE stands, decided.** Curating the value changed what can be chosen, not when a
  choice lands: the consumer (`services/ai.py`) reads the live `config.ai` section per request,
  and the open `f9` panel re-probes its status through the existing `config.changed` subscription
  (pinned by `test_config_changes_move_the_open_panels_line_without_a_restart`). An editor-panel
  refresh needs nothing new; `NEW_WINDOW` would state the false half — that the open window
  keeps the old name. Recorded in docs/ai-integration.md §0e.
* **The click guard now covers this feature too.** The new tests drive **physical**
  `Pilot.click`s (button 1) on the model row, not enter: with the `event.stop()` fix in place one
  click opens **exactly one** picker; remove the fix and the queued second `Selected` stacks a
  second `ModelPickerScreen`, and `test_one_real_click_on_the_model_row_opens_the_picker_once`
  fails on its count assertion. (The double-fire was previously only visible on bool rows, which
  cancel themselves; here the modal cannot absorb the already-queued message, so the picker is
  honest evidence for the fix.)
* **Resize focus: investigated, reported, NOT patched (stop rule).** The box's repro — f9 (the
  prompt holds focus), resize the window, and the prompt can never be clicked back — reproduces.
  Measured cause, with a headless evidence script (`tmp_repro/repro_focus2.py`): it is **general
  window-manager behaviour, not the panel's, and not the resize path's**. A plain click on
  `#ai-prompt` already snapped focus to the text area *without any resize*; the layout doors
  themselves (`apply_desired`, workspace `Resize` → `clamp_all_to_area`) leave focus alone; a
  grip-drag "resize" resets focus because its first act is a mouse **press**, and so does any
  other click in the window, including the title bar. The chain is
  `Window.on_mouse_down → ActivateRequested → WindowManager.focus` (already-active branch)
  `→ _keyboard_focus → Window.focus_content → EditorView.initial_focus → TextArea.focus` — the
  §4 border-click re-assert, deliberately introduced with the P8-era WM (git: `bb5e75c`),
  overriding the `Input` focus Textual set earlier in the same event (`Screen._forward_event`).
  Every window with more than one focusable destination is affected — measured as a control in
  the pre-B1 **Files** app: focus `#files-tree`, click it, focus lands on `#files-table`
  (`initial_focus()` stole it; `tmp_repro/repro_files_control.py`). The f9 panel merely *exposed*
  it in the editor, which previously had one focusable child. Per the brief's own instruction
  this is delivered as a separately-filed finding, not
  silently fixed inside this feature; the candidate fix is recorded in §0e: re-assert in the
  already-active branch **only when focus was actually lost**.
* **Files.** `nhsd/apps/settings/view.py` (picker screen, click-time probe worker, fallback
  door, docstrings), `nhsd/apps/settings/categories.py` (category comment only),
  `tests/test_settings_app.py`, `README.md`, `docs/ai-integration.md` §0e, this file. No service,
  schema, widget-package, editor, geometry, or timeout change.
* **Assertions modified (superseded, in place).**
  `test_the_ai_model_row_cycles_endpoint_models_when_the_probe_answers` →
  `test_the_model_row_opens_the_picker_and_applies_the_picked_name` (the row's truth is a picker
  now; the same seams and the same persistence checks remain, plus verbatim-name and
  one-modal checks); the pure `build_rows` test's docstring reworded (its assertions are
  unchanged — the threading mechanism is intact). Four new tests: the physical-click one, the
  busy-wait one, the two-reason fallback one, the esc-cancels one. Nothing deleted or weakened;
  §0d's bool-click test and the model-guard test pass unmodified.
* **Numbers.** Focused on this tree: settings-app 68 / 530.8 s OK (64 → 68, exactly the four new
  tests); ai + editor + architecture run green apart from two pre-existing load-sensitive editor
  perf-envelope cases on this box (5 MB timing, unrelated to this change, failing identically
  before the patch). Full suite: **1 979 tests** — baseline 1 975, one test replaced in place
  (the cycles test becomes the picker test; still one test), four new = +4; nothing removed.


## Post-P23 refinement — B1 field fixes: the click double-fire, one real round trip, the model guard (2026-12-01)

* **What the box found.** B1 shipped green in the harness and broken in the hand: on the real
  desktop the Control Panel's **AI → enable** toggle could not be turned on — the "saved"
  notification fired, the value stayed `off`, and the file never grew an `enabled` key (only the
  hand-typed `model` persisted). `f9` therefore always said "AI is off", and no human had yet
  completed a real chat. Three findings, one root cause plus one gap:
* **Root cause (named, with evidence — not the bool/int trap).** One `pilot.click` on a
  `SettingRow` (and one physical burst — the 8.2.8 double-delivery documented since the reset
  dialog) produced **two** `ListView.Selected` messages for **one** `SettingRow._on_click`:
  `events.Click` has `bubble=True`, the left-button path called `super()._on_click(event)`
  without `event.stop()`, and the un-stopped click was re-delivered to the inherited
  `ListItem._on_click` (`_list_item.py:30`) — a second `_ChildClicked`, a second `edit()`. For a
  bool row that is toggle-then-untoggle: net no change; `overrides_of` then *correctly* omitted
  `enabled` because `False == default`, which is exactly the box's file (`model` present — a
  single apply — `enabled` absent). String/enum rows were masked because the first `Selected`
  opens a modal that absorbs the second, so no pre-existing test ever caught it; the B1 tests
  drove bool rows with **enter** (one `Selected`, clean). Each candidate trap was checked and
  cleared before the fix: `_coerce` returns real `True`/`False`, `validate({"ai":{"enabled":
  True}})` warns nothing, `overrides_of` writes `{'ai': {'enabled': True}}` when the value is
  really True, and the null-on-None-default branch cannot match a field whose default is False.
* **The fix** (one guard, `nhsd/apps/settings/view.py::SettingRow._on_click`): the left path now
  `event.stop()` + `event.prevent_default()` before `super()._on_click(event)` — mirroring the
  button-3 path that already did — so one gesture is exactly one edit for **every** row kind.
  The new test `tests/test_settings_app.py::test_a_single_click_on_the_bool_row_toggles_once`
  drives the full chain through the real event path — one click → one recorded change → the
  Value cell renders `on` → the file holds `enabled: true` → a **freshly opened editor window**
  reads the flip (its `f9` note is `unreachable`/`ready`, never `disabled`) → a restart's loader
  sees it too. It fails verbatim (`changes` has two entries, the cell stays `off`, the file
  never gains the key) with the `event.stop()` lines removed, and passes with them.
* **One real round trip, on screen, no mocks.** With the toggle fixed, on this box (live Ollama,
  `qwen3.5:0.8b`, correct name): click-enable → `{'ai': {'enabled': true, 'model':
  'qwen3.5:0.8b'}}` on disk → fresh editor → `f9` → panel status `ready · qwen3.5:0.8b` → prompt
  "Reply with exactly this word and nothing else: CHAIN_OK" → **`CHAIN_OK` rendered in the panel
  in 4.6 s** (warm; the cold-load first run measured 9.2 s), `Insert` placed it at the cursor,
  `dirty` flipped. The chat feature works end to end for a human path, not just a harness one.
* **The model guard (minimal, no new UI).** Box finding #3 — the typed `qwen3.5:0:8b` persisted
  with no indication it is unusable. The `f9` panel already names it (`model … is not on that
  endpoint — pick one in Control Panel ▸ AI`, via the service's `MODEL_MISSING`); what was
  missing was the pane where the name is set. The existing status line of the AI pane now shows
  **one yellow segment** when — and only when — the last probe returned a non-empty discovered
  list that excludes the configured name (`_ai_model_problem`). An endpoint down or holding zero
  models produces no list, so hand-typed names stay unflagged and editable offline: discovery is
  a check, never a requirement. No row added, no widget added, no modal, no traceback. Covered
  by `tests/test_settings_app.py::test_the_ai_pane_flags_a_model_the_endpoint_does_not_have`
  (reachable-list flags; valid name does not; silent endpoint does not).
* **What was NOT changed, deliberately.** `REQUEST_TIMEOUT_SECONDS` stays 300 s — the real
  measurements (0.7 s warm, 4.6–9.2 s cold for the 0.8B) show it is a stall guard with a wide
  margin, not a live bottleneck. No schema/service/panel/geometry edits; spellcheck untouched;
  the malformed `qwen3.5:0:8b` still passes the *shape* validator on purpose — the schema cannot
  know real names, only the endpoint does, so the discovery-list check is the guard (§6's split
  again), not a stricter regex that would reject legitimate registry-tagged names.
* **Assertions modified: none.** This entry only *adds* tests; every pre-existing assertion
  stands (the click-split tests for right-click and str rows pass unmodified — one `Selected`
  per gesture is what they always assumed).
* **Numbers.** Focused on the fixed tree: settings 46 / 0.04 s OK; architecture 66 / 11.4 s OK;
  ai 47 / 83.7 s OK; editor 62 / 310.4 s OK; settings-app 64 / 477.5 s OK (62 → 64: the two new
  bugfix tests; no test removed or weakened). Full suite on the fixed tree: **1 975 tests in
  4 432.7 s — OK, 0 failures / 0 errors / 0 skips** (baseline 1 912 → B1 1 973 → +2 = 1 975;
  drift is exactly the two new tests named above — the live Ollama round trip ran inside the
  suite without skipping because the `think:false` request shape answers well inside its bound).


## Post-P23 refinement — Phase B1: local AI chat — service, settings, and the editor's f9 panel (2026-11-30)

* **What ships.** The §11 Phase B1 slice of `docs/ai-integration.md`, recorded there as §0c with
  its measured findings: `nhsd/services/ai.py` (stdlib-`urllib.request` transport to a local
  Ollama, worker-thread blocking calls, typed errors, hard bounds — **no new dependency**, no
  child process, no streaming yet); a real `AiSettings` section (`enabled` **False**, `base_url`,
  `model`, plus the reserved-and-unread nullable `api_key` that makes a later auth phase additive
  rather than a refactor); the Control Panel's **AI** category converted from declared reserve to
  provider rows through the exact spellcheck pattern (`build_rows → validate → _apply →
  ConfigService.save → config.changed`), the model row cycling **discovered** names from
  `/api/tags` when the endpoint answers and falling back to a free-text prompt when it does not;
  `nhsd/widgets/ai_chat.py` — the shared chat panel living outside both app packages (§2's
  three-file cap on `apps/editor` holds; the deferred IDE pane re-uses the same widget); and the
  editor wiring: `f9` toggles the panel region (app-local like f2/f8 — no desktop keybinding, no
  menu bar, no new window class), the hint line gained `f9 ai`, `Insert` places the answer at the
  cursor through the same edit door typing uses (**one undo step**, character offsets that hold
  in multibyte buffers), `Clear` empties the region and cancels the in-flight worker, busy state
  ignores further submits, and a second `f9` closes mid-request. Per-app window defaults joined
  the terminal and editor SPECs only — `terminal (72, 20)`, `editor (64, 16)` — with
  `geometry.DEFAULT_SIZE`/`MINIMUM_SIZE` untouched; at the 80×24 floor the two windows open whole
  and tile side by side (clamping is shrink-to-fit plus position cascade:
  `clamp_size`→`clamp_position` in `manager.open`, never a trade of the 32×8 floor), and the
  panel correctly *declines* inside a 40-column half-cell with one notification naming the fix.
* **The panel's own floor.** 48×7 content plus 4 rows of editor chrome (status, hint, two of
  text): below it the toggle does not open — no overlay, no hidden control, one one-line
  notification ("widen and raise this editor window"); an open panel whose window shrinks below
  the floor closes itself for the same reason. `MINIMUM_SIZE (32, 8)` and the 46×13 resilience
  cases stay exactly as they were, and now also prove the decline.
* **Behaviour change, called out: `editor.spellcheck` now defaults to False.** The same change
  flips the spelling default — a first-time clone must not open with red underlines through every
  source file it looks at. **Existing users who never touched the key lose their squiggles**:
  one enter in Control Panel → Editor → Spelling (or `editor.spellcheck: true` in the config)
  puts them back; the §0b legacy `ai.spellcheck_*` migration is untouched and still wins for
  files that carry the old key. The feature's own tests opt in explicitly now — the assertions
  after the opt-in are the Phase A ones, unchanged.
* **The bounds, chosen and justified at their definitions** (`services/ai.py`): status probe
  2.0 s (localhost: milliseconds when up, instant-refused when down — the cap is for the
  pathological hang only); chat request 300 s (measured twice: a cold 2B model load costs ~43 s
  and a one-word completion ~44 s, and a cold 4B reloaded under suite load blew a first 120 s
  ceiling outright — the live test's own recorded failure moved the number; non-streaming
  answers arrive whole or not at all, so the ceiling is generous and absolute; past it: typed
  TIMEOUT) — and one deviation the measurement forced: the chat body carries `think: false`
  (four keys total, pinned by test), because these box models are reasoning models and one cold
  0.8B otherwise blew even the 300 s ceiling answering a single word — first as a recorded live
  failure, fixed at the request, not by another ceiling raise; the panel renders no thinking
  trace, so asking for one was pointless as well as slow; prompt cap 8 192 characters
  (B1 asks a *question*; also the no-unbounded-body rule — refused before any socket opens);
  response cap 16 384 characters *displayed* (truncation reported, never silent — the
  `Launch.dropped` honesty pattern restated for HTTP) against a 128 KiB socket-read ceiling
  (a flooding server cannot grow the desktop's memory). Every failure answers as a typed
  `AiError` the panel renders in one line — off, unreachable, model missing, timed out, answered
  badly — never a traceback, never a per-keystroke modal; an unexpected transport exception is
  caught and typed too (the no-raise promise is total, and tested against five exception
  shapes). Nothing user-written — prompt, answer, URL credentials — is ever written to disk (the
  service imports no filesystem; a canary test proves it) or reaches the log (kind and origin
  only; the URL is displayable without userinfo and the schema refuses credential-bearing URLs
  at the door).
* **Cancellation, stated honestly.** A thread blocked in `urllib` cannot be killed in stdlib
  Python; what B1 delivers and measures is the whole of what "cancellable" can mean here: the
  worker is cancelled on panel/window close and its result is discarded at the gate (a closed
  panel never repaints), the parked thread drains on its own within the socket bound (a real
  stalled opener + a window closed mid-request, timed in-test), and because the feature spawns
  **no process**, the launcher table is provably untouched — asserted, not assumed.
* **Assertions updated (superseded expectations, retargeted in place — none deleted, none
  weakened).** `tests/test_settings.py`: `EditorSpellcheckTest::test_defaults` (spellcheck now
  False; the "no `ai` section" half moved into the new ten-test `AiSectionTest`, which pins the
  section *exists and ships off*), the override round trip (the interesting override is now
  `True`), the unrelated-`ai`-keys test (stray keys report inside the revived section as
  `ai.provider: unknown setting`), and the legacy-bool-garbage test ("the default stands" is
  False now). `tests/test_settings_app.py`: the AI placeholder schema test became
  `test_the_ai_category_carries_the_provider_rows_and_nothing_fake`; the partition test gained
  the one **named** exemption the design demands — `RESERVED_PANEL_FIELDS`, exactly
  `{"ai.api_key"}`, a row-less reserved field rather than a fake row (§10) — now checked as
  `listed ∪ reserved == fields`, disjoint; the apply-tags test gained three `LIVE` lines; the
  desktop reserve test became `test_the_ai_category_carries_the_real_rows_and_persists_them` and
  gained the discovered-model cycling test (patched `AiService.models` only — the real probe
  path runs); the moved-spelling desktop test's enter-toggle flipped with the default; the
  no-headings heading test became `test_the_ai_pane_heads_its_two_groups`; and `PaneResilienceTest`
  now demands **three real rows** from the AI pane at 80×24 and 46×13 instead of an info-only
  pane. `tests/test_registry.py`: the audited geometry-override list grew from two apps to four
  (terminal/editor) and two new geometry tests cover the spec sizes, the floor clamp, and the
  tiled side-by-side audit. `tests/test_spellcheck.py`: `_open_editor` opts in explicitly.
* **Numbers.** Focused on the final tree: settings 46 / 0.04 s OK; architecture 66 / 11.0 s OK;
  spellcheck 24 / 35.8 s OK (real processes, zero skips); **ai 47 / 68.5 s OK** (offline fakes +
  a real stalled socket server + live Ollama: model discovery, a 0.7 s real completion after the
  `think:false` fix, a typed live `MODEL_MISSING`); registry 31 / 115.9 s OK; editor 62 / 314.2 s
  OK (unchanged suite); settings-app 62 / 461.9 s OK. Test count vs the 1 912 baseline: **+61 →
  1 973** — `tests/test_ai.py` adds 47 (7 bounds/shape, 15 typed-mapping, 2 real-socket timeout,
  3 live-Ollama, 6 widget, 14 desktop-panel); settings 36→46 (the ten `AiSectionTest` methods);
  settings-app 60→62 (the discovered-model options test + the discovered-model desktop test —
  the two former AI-reserve tests were rewritten in place, not deleted); registry 29→31 (the two
  new geometry tests). Nothing removed, nothing skipped. Full suite on the delivered tree:
  **1 973 tests in 4 581.2 s — OK, 0 failures / 0 errors / 0 skips.** One live-run failure was
  recorded and fixed during delivery (the 4B/2B reasoning-model timeout story, §0c) — not
  dismissed: the first ceiling was raised by measurement, the request shape corrected, and both
  the bound and the flag now have their own tests.


## Post-P23 refinement — spellcheck settings move home: the AI category yields to Editor (2026-11-30)

* **Why.** Phase A (entry below, 2026-11-29) shipped the spelling controls in the AI category
  because the category existed and the phase needed a home. The next day's reading was clearer:
  word spellcheck is *dictionary* checking — hunspell, no model, no network — and §2 defines the
  `editor`/`ide` sections as per-application defaults read by their windows, which is precisely
  what `spellcheck_enabled`/`spellcheck_language` are. The controls move to **Editor** (`editor.spellcheck`,
  `editor.spellcheck_dictionary` — the `_enabled` suffix drops as redundant in context), and the AI
  tab clears for the provider/model/connection settings that follow.
* **Behaviour unchanged on purpose.** Same defaults (on / `auto`), same live apply through the one
  `config.changed` path, same discovered-dictionary options (the `theme_names` mechanism), same
  `f8` suggestions, same service, debounce, render seam and hunspell argv — none of those files
  changed. Only the schema, the category table, the panel hooks (`build_rows`'s options entry, the
  two `LIVE` tags which moved with the keys and stayed `LIVE`), and the view's one settings reader
  (`_ai_settings` deleted; the pair now rides the existing `_editor_settings()`).
* **Migration, not reversion.** A config written during the Phase A window can hold
  `ai.spellcheck_*`; silently defaulting a user's written setting is a bug, so `validate()` grew
  `_migrate_legacy_spellcheck` — raw-mapping (pre-merge, so user-set defaults are distinguishable),
  copy-not-mutate, legacy keys rewritten into the `editor` block under the new names, each step
  reported through the ordinary boot-warning channel. A new-spelling `editor` key in the same file
  *wins* (the panel writes only new names since the move, so it is the latest statement) and the
  superseded legacy line says so; an `ai` block still holding other entries stays visible to the
  normal unknown-key warning; the next `save()` writes the new spelling only, so files self-heal.
  `AiSettings`/`Config.ai`/`SECTIONS` entry deleted; site-defaults shipped none, verified.
* **The panel machinery, vindicated.** The categories-table round trip — placeholder → real group
  → back to reserve — was absorbed with no change to the rail, the pane slicing, the partition
  coverage test or the apply path: §7's "accommodate later without redesigning" now has a
  delivered, reverted example, and the AI placeholder lines no longer claim spelling is there
  (they point at the Editor category instead — a reserve that goes stale is also a lie).
* **Assertions updated (changed expectations, no removals, no weakening).**
  `tests/test_settings.py`: `AiSectionTest` → `EditorSpellcheckTest` — the five former methods
  retargeted to `editor.spellcheck`/`editor.spellcheck_dictionary` (defaults now also pin that no
  `ai` section exists; the shape resets, keep-list, drift pin and override round trip all survive
  under new key names) plus **six new** migration tests (values migrate with warnings; new key
  wins; untouched sibling fields; unrelated `ai` entries still reported; caller dict immutable;
  legacy bool garbage degrades like the new key). `tests/test_settings_app.py`: the schema-
  partition test is untouched (it reads the schema, so it re-partitions automatically);
  `test_the_ai_category_carries_the_spelling_controls_and_nothing_fake` →
  `test_the_ai_category_holds_no_settings_after_the_spelling_move` (groups empty again, no `ai`
  section, and *new* assertions that the placeholder names the Editor move and that the Editor
  category carries exactly the six refs in order); the apply-tags test's two `ai` LIVE lines →
  `editor.spellcheck`/`editor.spellcheck_dictionary` LIVE (the four face rows stay NEW_WINDOW —
  the contrast is the point); the discovered-dictionaries options test retargeted to the new key;
  the desktop AI-pane test rewritten to what-is-now (info-only pane, nothing selectable, nothing
  written, the pointer line present) and a **new** desktop test
  `test_the_editor_category_carries_the_moved_spelling_rows` drives the real pane: bool flips in
  place → `changes` + persisted file contents asserted, dictionary cycles `auto`→discovered;
  `PaneResilienceTest` now proves rows-present for general/appearance/editor *and* the emptied ai
  pane still renders its lines at 80×24 and 46×13 without raising. `tests/test_spellcheck.py`:
  the two live-toggle and one fallback tests retargeted to `config.editor.*` (the assertions
  themselves — spans cleared without restart, once-note fallback — unchanged).
* **Numbers.** Focused on the moved tree: settings 36 / 0.03 s OK; spellcheck 24 / 33.9 s OK
  (real processes, zero skips); architecture 66 / 10.5 s OK; settings-app 60 / 343.3 s OK;
  editor 62 / 268.4 s OK. Test count vs Phase A's 1 905: **+7 → 1 912** (settings 30→36: five
  migration tests + one split case; settings-app 59→60: the new Editor-pane desktop test),
  −0 removed; the AI/desktop pane test was rewritten in place, not deleted. Full suite on the
  delivered tree: **1 912 tests in 2 722.2 s — OK, 0 failures / 0 errors / 0 skips** (the two
  intermediate runs' single searchperf-gate failure is the repair described in the next bullet;
  in the final run the warm gate read median 53 ms / p95 140 ms inside the suite context).
* **One out-of-scope repair, with evidence and a paired control (revert if the owner prefers).**
  Two consecutive moved-tree full-suite runs failed
  `tests/test_searchperf.py::WarmQueryGate::test_query_battery_latency_p95_and_correctness` at
  p95 **556.7 ms / 558.5 ms** vs the 400 ms budget — while the same file standalone (234 ms) and
  with its direct neighbour (179 ms) passed. Root-caused, not blamed on environment: the file's
  OWN sibling test documents this exact mode — a gen-2 collection of the process-wide suite heap
  costs 400–600 ms on this box (`tests/helpers.py`'s recorded measurement) and lands on whichever
  query allocates; the sibling was quiesced after failing twice at 397–400 ms, the battery never
  was. Signature fits: two near-identical p95s (one ~557 ms pause deciding sample 68-of-72),
  median untouched, and ≥0.5 s loop-starvation notices were as frequent in a GREEN Phase A suite
  run (86) as in the failing ones (87). Causally unrelated to this move: `test_searchperf` runs
  alphabetically BEFORE every file this change touched, and the pre-searchperf suite prefix is
  byte-identical to Phase A's green run. The repair applies the file's established method verbatim
  (`gc.disable()` around the timing loop; `gc.enable()` + `gc.collect()` in `finally`), changes no
  budget and no assertion, and is paired-controlled: with a real 450 ms-per-query injection the
  quiesced gate FAILS (`CONTROL: failures = 1`) — the guard still bites.

## Post-P23 enhancement — the editor's live spellcheck: AI Phase A on the system hunspell (2026-11-29)

* **Why.** The Control Panel shipped the AI category as an honest placeholder with the recorded
  promise that its settings section would "join this panel as one category line — not a redesign".
  Phase A of that design (`docs/ai-integration.md`, written from the pre-implementation inspection
  of the editor, the settings schema, the categories table, the launcher and the AST guard) is that
  line landing, with one real consumer behind it: word-level spellcheck in the editor. Scope stayed
  deliberately tiny — no LLM, no Ollama, no HTTP, no context-error detection, no IDE wiring, no new
  app, no fourth editor file (§2), no desktop-level keybinding.
* **What.** `services/spellcheck.py` (new; never spawns — argv builders, dictionary discovery, the
  tmpfs rule, pure parsers), `settings.AiSettings` (`spellcheck_enabled`, `spellcheck_language`,
  shape-validated like `theme.name`), the converted AI category (a Spelling group; the dictionary
  cycles over `auto` + the dictionaries actually installed, the `theme_names` mechanism reused), and
  the editor drive: one debounced (0.30 s) one-shot `hunspell -l` per settled buffer revision
  through `LauncherService.launch()` against a tmpfs snapshot of the **current buffer**, results
  painted through `TextArea.get_line` — Textual 8.2.8's documented styling seam (measured: this
  version has no `DocumentMatch`/`update_matches` API, and the strip cache key excludes external
  style state, so the seam clears `_line_cache` on change) — straight red underline (Rich has no
  curly; the shape carries the §14 non-colour cue, the status line names the count in words). `f8`
  asks suggestions for the word under the cursor — a per-view binding like the editor's own `f2`,
  free at both layers (verified against 8.2.8's `TextArea.BINDINGS` and the desktop table), one
  word through the existing `ChoiceScreen` family, the artefacts measured on real output (`Luik`,
  `jump d`, `t eh`, `Neh`) filtered out of the list, and the replacement running through the same
  edit door as typing. Bounded every way: 512 KiB document cap, 3.0 s child timeout, one check in
  flight per buffer (exclusive group), revision gate so a verdict only ever paints for the exact
  text it was computed from. `config.changed` makes the toggle live in open windows — squiggles off
  without a restart — through the unchanged apply path (validate → _apply → save → changed), no new
  signal, no session field, no second settings list.
* **Measured, not assumed.** The locale finding that shaped the protocol: hunspell 1.7.2's `-a`
  offsets are **byte offsets under `LANG=C` and character offsets under a UTF-8 locale** (measured:
  `quik` at 5 vs 4 in `Thé quik café jumpd`; the C run also splits `café` into garbage), and nhsd's
  SSH children inherit a C locale — so every spawn passes `-i utf8` (the alias table wants
  lower-case; `-i UTF-8` errors) and the live check reads **words (`-l`), not offsets**: positions
  come from this project's own character-indexed token scan, exact-text membership making any
  tokeniser disagreement miss-safe (a missed underline, never a misplaced one). `-a` per-word was
  also *provably* unusable through the batch path regardless of locales: it prints one line per
  word and `Launch.stdout` is a 500-line ring (silent head-loss). Exit codes measured (`-l` exits
  0 clean/dirty/empty; missing dictionary exits 1). `/tmp` verified tmpfs on this box, decided at
  run time from `/proc/mounts` (no `findmnt` spawn — §5's AST guard), `/dev/shm` fallback, no tmpfs
  → no spawn. hunspell joins `tmux` as a debian `Recommends` (`hunspell`, plus an `hunspell-en-* |`
  set), never a hard Dep: without it the editor simply shows no squiggles.
* **Lifecycle.** No new process mechanism: the child rides the existing batch path (own session,
  `PR_SET_PDEATHSIG`, group-kill), completion awaited through the service's public `await_exit`,
  stalls killed through `kill()`, and the worker's `finally` re-runs the kill *shielded* so a
  cancelled worker — the window closing mid-check — still stops its child (tested with a real
  60-second stall binary: after `close_window` the pid is gone and no snapshot file remains). The
  desktop-quit backstop is the launcher's existing `shutdown`/`shutdown_now` sweep.
* **Tests.** `tests/test_spellcheck.py` — 24 tests, real hunspell processes at all three layers
  (service argv/parsers, the binary through the real `LauncherService` under a C locale, and the
  editor through the real desktop: flag/clean, multibyte-before-misspelling spans, single in-flight
  child, no-survivor-on-close, stalled-child-can't-block-the-loop, missing binary/dictionary/tmpfs
  degradations (one attempt, one note; a stale-dictionary fallback notifies *once*, not per pause),
  empty/oversized caps, live toggle off→on via the real `save() → config.changed` path, and the `f8`
  dialog replacing `quik`→`quick`), green in 31.4 s standalone. `tests/test_settings.py`:
  `AiSectionTest` (defaults, shape resets, override round trip, the schema/service shape-rule drift
  pin). `tests/test_settings_app.py`: the four assertions that pinned the AI *placeholder* updated
  to the converted category — the schema-partition invariant, the apply tags (both `live`), the
  discovered-dictionary options, the pane kinds at 80×24 and 46×13, and the desktop pane now
  asserting rows-present-but-viewing-writes-nothing; no assertion deleted, no guard weakened.
* **On `f8` (the brief's keybinding constraint).** No *desktop-level* keybinding was added — the
  brief forbids those unless unavoidable, and it is avoidable. `f8` is an app-local binding on
  `EditorView` only, the identical mechanism and precedent as the editor's `f2` word-wrap toggle
  and the five `ctrl` search chords: none is a desktop key, none is in `KEY_HELP`, and none touches
  §14's confirmed bindings. Its discoverability is the same three doors the editor already uses for
  its local keys — the hint line (`… · f8 spell`), the README key table (a dedicated Editor
  spellcheck row), and the Control Panel AI pane's first info line. Verified `f8` is bound at
  neither `TextArea` (owns f5/f6/f7) nor the workspace, so it bubbles from the focused text area
  like every other editor chord; the IDE's own `f8` lives in the IDE view, a different window, so
  the two never compete.
* **Numbers.** Focused on the delivered tree: `tests/test_spellcheck.py` 24 tests / 34.9 s OK
  (zero skips — hunspell is present here); `tests.test_editor` + `tests.test_architecture`
  128 tests / 291.0 s OK; the rewritten settings-app classes (`SchemaDrivenRowsTest`,
  `SettingsDesktopTest`, `PaneResilienceTest`) 43 tests / 221.3 s OK. Full suite, one unattended
  run on the final tree: **1 905 tests in 2 868.6 s — OK, 0 failures / 0 errors / 0 skips**
  (baseline on this same tree before the work: 1 875 in 3 110.9 s; the delta is exactly the 30
  tests added: spellcheck 24, `AiSectionTest` 5, the discovered-dictionaries row test 1).
  An intermediate full run (1 905, 2 767.3 s) carried a single ERROR from the no-survivor test —
  root-caused to the test predicate, not the product: the launcher publishes a `Launch` as
  RUNNING *before* its spawn `await` completes, so `alive` is briefly true with `pid is None`;
  the test now gates on `pid` (the field's declared Optional shape), reproduced green 6/6 on a
  CPU-saturated box, and the fact is recorded in `docs/ai-integration.md` §0. No hunspell module
  entered `.venv` — the declared dependencies remain exactly `textual` and `rich` (§10).

## Post-P23 audit — the orphan containment: parent-death signal, identity reap, and P8's question closed (2026-11-29)

* **Why.** The driver lifecycle seam (entry below, 2026-11-28) answered the field orphan; this
  pass verified that seam properly, answered the question `architecture/08` left to P23's audit
  (P23's record carries no orphan item — re-verified 2026-11-29), and shipped what the answer
  implies. Verdict first, from measurements: P8's harness orphan (mid-exit, hot `R`,
  SIGTERM-ignoring) and the 2026-11-28 field orphan (`Sl`, two `textual-input` threads,
  ~147 % CPU, `/dev/pts/0 (deleted)`) are **one failure at two stages** — the same 8.2.8 EOF
  spin plus the same unguarded application-mode re-entry. Measured again today on this kernel:
  a pty slave whose master is closed reads `b''` **forever, as EOF, not an exception**, and
  8.2.8's inner-only `break` turns that into one core per live input thread;
  `Driver._auto_restart` is True **from the constructor**, so *any* stray SIGCONT re-enters
  `start_application_mode` and leaks a pair (`disable_input` set-joins-**clears** the shared
  event — a leaked thread straddling the clear is never signalled again, and non-daemon threads
  then hold `threading._shutdown` open). Who sent the field SIGCONT remains **unestablished**
  and is recorded as such — the guard refuses every unbalanced re-entry, which makes the sender
  moot. SIGCONT had never been written into `architecture/` at all; it now has its record.
* **Verification, not assertion.** `tests/test_driver_lifecycle.py` 12 tests, 22.0 s green
  standalone (19.2 s in-suite); the negative control **re-run today** with only the single
  `driver_class=` kwarg removed from `app.py`: hangup exits never (rc None), two stray SIGCONTs
  grow the thread inventory **4 → 8**, SIGCONT+hangup orphans, worst per-thread CPU 0.68
  against the 0.5 limit — then `app.py` restored byte-identically (sha256, real `git diff`
  back to exactly +2/−1, 190 lines). Two genuine test-side races fixed while auditing — the
  teardown `IndexError` when a thread vanishes between `/proc/task` listing and its stat read,
  and the piped-run's unclosed PIPE — no assertion weakened. CPU measurement was audited as
  asked: it is **already rate-based** (per-tid utime+stime deltas ÷ monotonic windows; `ps`
  lifetime %CPU appears nowhere), thread accounting reads real kernel tids and fails on any
  growth. Full suite on the delivered tree, one unattended `setsid nohup` run:
  **1 863 tests, 3 399.5 s, OK — 0 fail / 0 err / 0 skip** (slowest five: filemanager 796.7 s,
  editor 322.2 s, settings-app 260.9 s, IDE 247.5 s, WM 197.2 s; vs the P23 baseline 1 652 in
  3 423.6 s: 211 more tests, slightly less time, no drift). `pty_validate.py` after it:
  **195 PASS, 7 FAIL, 0 zombies** — all seven classified as stale expectations of the scratch
  harness against the post-P23 redesigns (five wait on the literal "Settings" the Control Panel
  renamed; two drag a hardcoded corner coordinate pre-dating the current window geometry — the
  same run's check 39 proves resize→TIOCSWINSZ live), not product regressions.
* **Kernel-guaranteed child containment, zero dependencies, zero intervals.** All three
  LauncherService spawn sites (capture `create_subprocess_exec`, the 5a interactive
  `subprocess.run`, the terminal's `_exec_on_slave`) now pass one shared `preexec_fn` setting
  `PR_SET_PDEATHSIG(SIGKILL)` — a desktop that dies *without running anything* (SIGKILLed,
  OOM-killed, wedged) cannot leave a child behind. Honest limits recorded at the hook: the
  promise binds to the forking **thread** (proven with a real process: the thread dies, the
  child dies, the parent process lives), is cleared by the child's own fork (a shell's jobs stay
  covered the existing way — group signals, then the dying pts), and on credential change — a
  branch §9's never-elevate rule makes unreachable. An AST pin fails the suite if any future
  spawn site forgets the hook; removing it from the capture site today made the real-desktop
  `sleep 120` (stdin DEVNULL — nothing else can reach it) survive a SIGKILLed desktop, exactly
  as the control requires.
* **A bounded, identity-based startup reap.** `nhsd/services/instance.py` + two calls in
  `__main__.main`: every startup records itself (pid, uid, boot id, kernel starttime, full
  argv — all `/proc` facts, 0600 in the state root, ring of ≤8, the session's atomic
  temp+fsync+`os.replace` discipline); the next startup may SIGTERM a recorded predecessor
  **only** with the identity fully proven (same boot, matching starttime against pid reuse,
  token-for-token cmdline equality — no name or prefix matching anywhere, no process scanning)
  **and** the orphan fingerprint `/proc/<pid>/fd/0 → /dev/pts/N (deleted)`: the terminal is
  provably, irrecoverably gone — §7's own exit condition. A second desktop on a live pts can
  never match; no single-instance policy was invented. One pass, one SIGTERM, no escalation, no
  wait, no retry. Nine tests: five refusals against live processes (own pid = P8's re-exec, an
  otherwise-perfect forgery with a wrong cmdline, a reused pid slot, a running second desktop,
  an empty file), the ring prune/cap, and the acceptance path on the real field fingerprint —
  stopped desktop, destroyed pts, reaped (TERM observed queued in **ShdPnd**, the shared
  pending set a multithreaded target really uses), resumed, ended: exit 0 with the session
  written, or −15 when TERM and the EOF shutdown race past each other — both containment,
  survival the only forbidden outcome. `nhsd-tmux` stays *the* recommended SSH launch path
  (the wrapper remains the survival answer; the reaper is hygiene); a `start_nhsd.sh`
  SSH-without-tmux advisory is **proposed, not applied** (awaiting owner). **No watchdog**:
  with EOF-exit, re-entry refusal, the parent-death signal and the bounded reap, no
  accumulation path this project has measured remains — a poller against §8's never-polled
  rule would cost a loop and P5's frozen-loop finding says it could not fire in precisely the
  case it would watch; the disposition is recorded, the proposal returns only with a measured
  orphan that survived all four layers.
* **Suite after the containment** (all changes in, one unattended run, delivered 2026-11-29):
  **1 875 tests, 2 812.5 s, OK — 0 fail / 0 err / 0 skip** — the 1 863 of the delivered tree
  plus the 12 new containment/reap tests (3.1 s and 4.0 s in-suite; the lifecycle file re-verified
  12 green in 22.4 s standalone afterwards). Slowest five became filemanager 475.0 s,
  settings-app 245.3 s, IDE 223.4 s, editor 209.2 s, WM 190.1 s; the run-to-run spread
  (P23's own two logged totals differed by 159 s) stays within this box's thermal range and
  every timing gate passed in both runs. 12 new tests (`tests/test_orphan_containment.py` 3,
  `tests/test_instance_reap.py` 9), 372 targeted re-runs over every affected module
  (architecture guards, CLI, paths, launcher, terminal, survival, packaging, apps,
  settings-app) green; the dependency count stayed at two, no new interval, setting or poll
  loop entered the tree.


## Post-P23 refinement — the driver lifecycle seam: terminal EOF and driver re-entry (2026-11-28)

* **Why.** An orphaned desktop was investigated end-to-end on 2026-11-28: NHSD survived a closed
  terminal (`Sl`, PPID 1, two `textual-input` threads, ~147 % CPU, fds to `/dev/pts/0 (deleted)`),
  and the investigation measured both halves of the cause in Textual 8.2.8 itself. First,
  `LinuxDriver.run_input_thread` treats an empty read with a `break` that leaves only the *inner*
  selector loop, so once stdin reaches EOF — a terminal that died without delivering SIGHUP, or a
  piped stdin — the input thread re-`select`s on the permanently readable fd forever at one core
  per thread (upstream issue #6737, PR #6690; both open, and 8.2.8 is the newest release). Second,
  `start_application_mode` has no re-entry guard: a SIGCONT that did not follow a stop re-runs
  `resume_application_mode`, overwriting `_key_thread`/`_writer_thread` and leaking the previous
  pair — which is why the orphan had *two* input threads on a single app run, and why
  `architecture/08`'s measured "signal-ignoring spin, collectable only by SIGKILL" happens (a
  leaked non-daemon thread outlives `disable_input`'s join of the newest thread alone, and the
  writer's queue eventually wedges the loop thread in `Queue.put`).
* **One seam, two corrections, zero dependencies.** `nhsd/driver.py` subclasses 8.2.8's
  `LinuxDriver` and reaches the app through the constructor argument Textual documents
  (`App(driver_class=...)`, one import + one kwarg in `app.py`, which stays at its 190-line cap;
  headless `run_test` never builds a terminal driver, so the suite is untouched). EOF now ends the
  *outer* loop — the thread exits, and on an interactive terminal the driver posts
  `messages.ExitApp`, the very message `App.exit()` posts, so a gone terminal routes through nhsd's
  one shutdown path (session save, child reap, terminal restore, exit 0). Non-interactive EOF
  (piped, `/dev/null`) is the narrower, documented intent: the thread ends so no core burns, and
  the app is left to its own lifecycle. A writer-reference identity check makes
  `start_application_mode` idempotent while application mode is live (and refuses starts once
  `App._exit` is set, which 8.2.8's own `run_async` already honours), while every designed resume —
  Ctrl+Z via `suspend_application_mode`, and `App.suspend()`'s handoff window — passes, because
  each is preceded by `stop_application_mode`, which releases the guard. Nothing in `.venv` is
  modified; the module docstring records the deletion condition (a Textual release containing
  #6690: remove `nhsd/driver.py` and the wiring, keep the tests).
* **Proven with real processes, not mocked exits.** `tests/test_driver_lifecycle.py` runs the real
  `python -m nhsd` on real ptys in their own sessions — the field condition where no SIGHUP
  arrives — and reads the kernel's answers (`/proc/<pid>/task` inventory, per-thread jiffies,
  exit codes, master bytes): hangup-exit-0-without-a-spinner, two stray SIGCONTs with an unchanged
  thread inventory, SIGCONT-then-hangup (the exact field fingerprint), piped stdin idle-but-
  signalable, a SIGTSTP/SIGCONT round-trip that must still stop, re-paint and accept `q` (the
  guard's tripwire against swallowing a legitimate restart), and `q` restoring alt-screen, cursor
  and cooked mode while still writing the session file. Standalone unit checks pin the loop and
  guard semantics on pipe fds. The same scenarios reproduced the bug on the unfixed 8.2.8 driver
  during the investigation, so each check is known to discriminate.

## Post-P23 refinement — the Control Panel's section headings get rule + underline (2026-11-28)

* **Why.** The pane's group headings were still the old list's line: `[b]Taskbar & clock[/b]`,
  a bare bold word among bold keys — the last remnant of the flat list inside the new panel.
  The owner's ask: the two proposed treatments together — a subtle horizontal separator above
  each heading, the heading text underlined — understated, theme-driven, nothing else moved.
* **One builder, two cells, zero new structure.** `_section_head_text(label)` renders each group
  heading as one disabled `ListItem` over two lines: line 1 a `dim` rule of `─` spanning exactly
  the table's planned width (`_compute_grid` gained one `"total"` fact), line 2 the group name in
  `bold underline`. The heading label enters as plain text (the `PaneEntry("header")` label is now
  the name, not prebuilt markup — a translated group name is data, and the `Text` cannot parse
  markup out of it), and `_paint` repaints heading lines with the plan, so a resize re-measures
  the rule like every column. The underline is the heading's one distinction above the bold
  setting keys — no colour, no heavier chrome, no extra blank line: the first setting follows
  immediately, so heading-to-row spacing stays uniform.
* **The rule survives the style's future disappearance.** The separator belongs to the *heading*,
  never to the column grid: it spans the table's width in grid mode, in the borderless style
  (`GRID_SEP = " "`) and in `narrow` mode alike — hiding the grid moves no column and hides no
  rule. Underline is SGR 4, classic and terminal-universal; on a tier that cannot draw it the
  heading degrades to the plain bold label and the rule + position still separate the section
  (§14's colour-is-never-the-only-cue rule, applied to decoration).
* **Evidence.** `SectionHeadingUnitTest` (+6: every category's headings are rule-over-name, the
  rule spans the plan and carries only `dim` / the name only `bold underline`, rules stay within
  the 24/21/18-cell panes, the heading outranks a key with no colour anywhere in either line,
  the first heading follows the column header directly, the AI pane renders no headings) and a
  live `_paint` sweep of all nine categories through the real desktop (two-cell rules verified
  on the mounted widgets; search and AI correctly render none). One honest layout consequence:
  the general pane's content now exceeds the 80×24-fold by one cell — the click-path tests park
  the cursor first (`watch_index` → `scroll_to_widget`), exactly what a keyboard user's arrow
  does, and the right-click routes re-pass. `test_settings_app` 52 → 58, `test_i18n` still green
  on the pinned ids/keys. Full suite on the delivered tree: **1 845 → 1 851 tests, 1 failure** —
  the same wall-clock `test_searchperf.ColdIndexGate` budget under the same ~2.6 load average
  this box has carried for days (the unrelated long-running desktop still at ~147 % CPU);
  re-failed identically from pristine `HEAD` in the previous pass's controlled check, and this
  pass touches no search, settings-persistence, or timing path. Everything else green.


## Post-P23 refinement — the Control Panel becomes a table with state markers (2026-11-27)

* **Why.** The rail-and-pane redesign worked, but the pane rows were still the old list's
  free-text lines — keys, values and tags at ragged columns, one `*` glued to the row's start.
  The owner's ask: a consistently aligned table with a narrow right-aligned State area, the
  `*`/`-`/reserved-`+` origin markers, and a right-click reset behind a confirm — the final visual
  pass before the AI phase. Overall design untouched: rail, categories, ids, keys, machinery.
* **The table is arithmetic, not widgets.** Each row is one padded `Text` joined by a single
  module constant (`GRID_SEP = "│"`): Setting / Value / Applies / State columns computed once per
  pane and per width from content (header words as floors, caps as ceilings), a `when`-column-drop
  and a glyph-free `narrow` mode as the ladder, and a final trim that guarantees no row can wrap.
  Measured on 8.2.8: the first cut *filled to the measured pane width* and fed a scrollbar
  feedback loop (planning against a scrollbar-short width, then filling it, wrapped every row to
  two cells) — content-width columns with the quiet kept to the table's right is the stable shape.
  Hiding the grid (`GRID_SEP = " "`) moves no column by a cell; a test proves it by string
  equality. Controls stay typed: booleans flip, enums cycle, numbers/paths/colours prompt, theme
  lines select — no setting became a text field to fit the table.
* **State = origin, derived, stored nowhere.** Empty for the default; `*` for a non-default value
  that *is* one of the setting's included alternatives (both boolean words, enum words, and —
  through the theme service's discovered paths — a theme shipped in `nhsd/themes/`); `-` for
  user-authored content (typed numbers, paths, colours, and any theme answered by a file under
  `~/.config/nhsd/themes/`, *including* a user file shadowing the default name — origin outranks
  comparison). `ConfigService.save()` already writes exactly the keys that differ from the
  defaults, so the config file is the whole record: indicators survive change, close/reopen,
  restart and hand-edit with no new state store (§3's request not to duplicate). `"+"` is
  reserved by the brief and produced by nothing — a test sweeps every non-default class to prove
  no row renders it. No legend: the panel explains no symbols (§5); the note line lost its old
  `* means not the default` clause and the README carries the convention instead.
* **Right-click reset, through the one path.** `SettingRow(ListItem)` splits the mouse buttons —
  measured: the framework's `ListItem._on_click` answers *every* button with a `ChildClicked`, so
  an ordinary row would open the edit prompt on a right-click, the exact collision the brief
  forbids. Button 3 stops there and posts a bubbling `ResetRequested`; the view maps it back to
  its pane entry and opens the house `ConfirmScreen` naming `section.key · currently X · reset to
  default Y`; `y`/`enter` runs `self._apply(row, default)` — the same validate → live → save →
  `config.changed` route as any edit, which is why the marker clears and the key leaves the file;
  `n`/`esc` changes nothing; defaults, headers and unselected theme lines are inert. One question
  in flight (the Start-menu one-shot pattern): measured on 8.2.8, the pilot posts an explicit
  Click *and* `App.on_event` synthesizes one from the press/release pair, so a test gesture
  delivers twice — a live terminal delivers the synthesized click once — and the guard keeps
  exactly one dialog per gesture either way.
* **Evidence.** `tests/test_settings_app.py` 35 → 52: origin-classification sweeps (bool/enum →
  `*`; numbers/paths/colours → `-`; built-in vs user-file vs default-shadowing themes; the
  reserved `+` produced by nothing), reopen and fresh-service-restart persistence, column
  alignment swept at 62/48/44/36/24/21 cells with the separator-count invariant, the borderless
  parity test, the every-category floor-width gate, and the five click routes (default inert,
  ask-without-editing, cancel-nothing, confirm-restores-and-clears-the-file, theme lines answer
  only when selected, left-click still edits) through `Pilot.click(button=…)` — the same
  hit-test path a live terminal's mouse reports drive. `test_i18n`'s pinned ids/keys still hold
  (`SettingItem`→`SettingRow` keeps the `row-` ids; the ListView/ListItem surface is unchanged);
  `test_registry`, `test_architecture`, `test_theme`, `test_editor`, `test_ide` re-passed.
  Full suite on the delivered tree: **1 845 tests, 1 failure** — the wall-clock
  `test_searchperf.ColdIndexGate` budget (100k paths inside 30 s), which failed *identically*
  (37.2 s, same assertion) minutes later from a pristine `HEAD` worktree under the same load:
  the box has carried an unrelated 42-hour `python -m nhsd` desktop at ~147 % CPU throughout, and
  the same gate measured 11.65–23.39 s on this very tree while the machine was quieter earlier
  the same day. The search service is byte-identical to HEAD — the failure is the box, recorded
  as such rather than papered over. No new dependency, service, signal, interval, setting, or
  stored key.


## Post-P23 refinement — Settings becomes the Control Panel (2026-11-27)

* **Why.** P6's settings screen is one continuous `ListView` of every schema field; the schema has
  since grown past forty keys and the AI phase will grow it further. The owner's ask: a proper,
  expandable control panel — organised, not a long list — while §6's rules (one schema, one
  validator, one writer, one app) stay exactly where they were. Still one authoritative settings
  application: registry id `settings`, key `ctrl+g`, session-safe.
* **Rail and pane, both the framework's own.** The window is now `General · Appearance · Desktop ·
  Files · Search · Editor · IDE · System · AI`: a left `OptionList` (the `startmenu.py` widget, the
  startmenu's disabled-header/cursor rules reused) drives a right `ListView` of the selected
  category's rows. The rail cursor switches categories live (arrows browse the panel like the rest
  of the desktop does); digits **1–9** jump; **f6** moves the keyboard between rail and rows;
  **esc** parks it on the rail; `enter` edits exactly the way P6 taught — bool flips, enum cycles,
  number/path/colour prompts through `PromptScreen`. `tab` stays the WM's window cycle on purpose:
  an application must not quietly tax a §14 chord. The cursor is remembered per category, so
  leaving a pane mid-list and returning lands where the user left it. Opens on General (pinned by
  data and by screen test).
* **Categories are a table, not a rewrite.** `apps/settings/categories.py` (the third file of the
  §2 three-file cap) is pure data: `section.key` references, resolved against the same
  `build_rows`/`Row` projection P6 shipped — kinds, option tables, default markers and applies
  tags unchanged. `test_categories_partition_the_schema_exactly_once` is the coverage seam: every
  schema field lands in exactly one category (the mirrored `launcher.terminal_mode` row included,
  because the old list showed it), a field shown twice fails as loudly as a field lost, and a
  future application joins the panel with one config section plus one `Category` line. The window
  title became `Control Panel` (the i18n e2e fixture follows the renamed msgid); ids, keys and the
  machine-facing half did not move.
* **Two new schema sections, both with real consumers.** `EditorSettings` (`soft_wrap`,
  `show_line_numbers`, `foreground`, `background`) and `IdeSettings` (`show_file_tree`,
  `show_line_numbers`, `soft_wrap`, `syntax_highlighting`). The shipped defaults are *literally*
  the values those views hardcoded before (editor wrap/numbers off, IDE tree on, numbers on,
  Textual's own wrap default, per-file language declaration), so the pre-panel window reproduces
  byte-for-byte. Consumers: `EditorView.compose` builds the text area from its section — colours
  are set as **widget styles** on the area and nowhere else, so green-on-black notes never repaint
  the desktop, asserted from both sides (`editor_colours_persist_reach_the_editor_and_never_touch_
  the_desktop`, and the schema reload proving the theme keys stayed defaults); `IdeView` composes
  its tree (absent when configured off — the Open chip then prompts for a path, the editor's own
  door), buffers, and the `apply_language` declaration from its section. Every new row is tagged
  `new window`, honestly: the next window reads the values, the open one keeps what it mounted.
  Colour strings validate by *shape* in the schema (`#rgb/#rgba/#rrggbb/#rrggbbaa` hex or one
  bare name, lower-cased; `settings.py` stays textual-free) and resolve-or-skip at the widget —
  the same split §6 draws for theme names.
* **Appearance is a picker over discovered files.** The `theme.name` row renders as a list of
  every installed theme — name, dark/light word, and a three-cell swatch built from
  `ThemeDefinition.theme_for(capability)` itself, the same build path the desktop paints with, so
  the swatch is honest at truecolour, 256, ANSI-name and monochrome alike (measured on 8.2.8; no
  second colour path exists). Selecting applies through the untouched `_apply → validate →
  ConfigService.save → config.changed` route — live repaint, override-only file, cursor and
  category preserved. The panel rescans the theme directories on mount, so **custom themes are
  one JSON file deep**: drop a file in `~/.config/nhsd/themes/`, open the panel, pick it — the
  user-theme file `test_a_user_theme_file_rescans_into_the_picker_when_the_panel_opens` paints
  the desktop with. Three new built-ins ship as ordinary theme files, `monokai`,
  `solarized-dark`, `solarized-light`, each with its explicit ANSI downgrade map like the house
  pair; `BuiltinThemeFilesTest` proves every built-in builds at every tier. No theme *editor*
  was built (the brief says the foundation, not the cathedral), and `theme.color_system` keeps
  its cycling row and its live effect on the swatches.
* **The AI category is honest.** A rail entry, four marked information lines (providers local and
  network, models per task, connection state, and what its arrival will take), zero controls and
  zero config — `test_the_ai_category_carries_no_settings_and_no_fake_section` refuses an `ai`
  section in the schema, and `test_the_ai_category_is_present_configures_nothing` proves visiting
  the pane writes nothing. When the AI phase lands, `AiSettings` plus one table line lights it;
  the rail, pane, prompts, tags and coverage test are already built for it.
* **Preserved, and re-pinned where the shape moved.** Every old key, default, applies tag, and the
  whole persistence path: `build_rows`' flat projection is untouched (the pane slices it), the
  note/status/config-path surfaces keep their ids (`#settings-note`, `#settings-list`,
  `#settings-status`, `row-<section>-<key>`), the numeric/bool/path/rejection/live-re-arm/restart
  tests all survived into the rewritten `test_settings_app.py`, and `test_i18n.py`'s
  catalogue-surface test still finds its ids and keys. The status line's template is byte-identical.
  `AppSpec` now declares `default_size=(64, 18)` / `min_size=(40, 12)` for the panel — the second
  audited override in `test_registry.py`'s geometry pin, after the IDE's; the WM's clamp still
  has the last word, and a desktop test at exactly **80×24** opens every category and persists an
  edit there, so the SSH floor is behaviour-tested, not assumed.
* **Evidence.** `tests/test_settings_app.py` 16 → 35 (schema-partition, AI-honesty, opens-on-
  General, navigation/cursor-memory, keys, picker select + live repaint + persist, row-API
  cycling still works, user-theme rescan paints the desktop, colour-shape refusal, editor/IDE
  separation both directions, 80×24 whole-desktop floor, bare-mount 46×13 and 80×24 resilience,
  every §11 P6 gate kept); `tests/test_settings.py` 19 → 25 (new-section defaults, colour shapes,
  override round trip); `tests/test_editor.py` +2, `tests/test_ide.py` +4 (configured face
  reaches real windows); `tests/test_theme.py`/`tests/test_registry.py`/`tests/test_i18n.py`
  updated where the shape legitimately moved (three new built-ins, the audited geometry entry,
  the renamed title msgid); full suite on the delivered tree **1 828 tests** — every functional
  gate green across three complete runs; the two wall-clock budget gates (`test_filemanager`
  copy-p95, `test_searchperf` cold-index) each flaked *in-suite* while the box carried an
  unrelated 38-hour `python -m nhsd` desktop at ~147 % CPU, and both pass standalone on the
  delivered tree (cold index measured 11.65 / 12.27 / 23.39 s against its 30 s budget, p95
  overshoot ≤ 41 ms against 500 ms, with its paired control passing — the sampler still bites).
  No new dependency, no new service, no new signal, no new interval, no new keybinding on
  the desktop's own board, and no second settings system anywhere.


## Post-P23 refinement — the IDE's controls return to chips (2026-11-27)

* **Why.** The framed-toolbar pass left `Textual` `Button`s — three rows, borders, a 16-cell
  width floor — in a window whose every other control is one row of clickable text. The owner's
  ask: keep the compact terminal aesthetic, keep every control clickable, take the desktop
  buttons out. One file changed (`apps/ide/view.py`, plus the SPEC's comment and the tests); no
  action, chord, door or lifecycle was rewritten.
* **`BarChip` is the whole change.** The taskbar's own control shape (`StartButton`,
  `WindowButton`): a `Static` at `height: 1`, `padding: 0 1`, `ALLOW_SELECT = False`, posting one
  bubbling `Clicked` on the synthesised `Click` — the exact `Button._on_click` contract the
  popup's dismissal was built against, so the backdrop/panel/toggle event plumbing is untouched.
  The toolbar's six chips, the `Shortcuts` toggle, the sheet's fourteen entries and the dock's
  `x close` are all chips now; `Button` no longer appears in the window at all (a test counts
  them: 22 chips, zero buttons). Styling is the theme's own vocabulary: rest `$surface`, hover
  `$panel-lighten-1` (measured: `$boost` is *transparent* in both house themes, so it is a hole,
  not a lift — its direction depends on the ground behind it), active `$primary` with bold —
  the NHS accent, and the one state cue an 8-colour SSH terminal still answers (§14).
* **The rows framing cost came back.** Toolbar 3 → 1, shortcut strip 3 → 1, each sheet entry
  4 → 1: fourteen entries now lay as five columns and three rows at the intended width (and the
  sheet re-flows and scrolls like before, so one more `SHORTCUTS` line is still a line in one
  table). `default_size` stays 76×22 — the reclaimed rows are the editor's gain. The toolbar grid
  gained a `max_column_width` so six chips stay a row at any width instead of floating a dozen
  cells apart, and the chips' floors re-derived: `label + 4` (toolbar) and `widest entry + 2`
  (entries) — one-row `width: auto` chips cannot clip inside cells the grid guarantees are at
  least the floor.
* **Check status lifecycle — reviewed, kept.** The previous pass's process-driven verdicts
  (`Launch.watch` + `exec_verdict` + generation token; **Running… / Passed / Failed / Error /
  Stopped**, no timer anywhere) already satisfy the lifecycle, staleness and cancel/stop
  requirements; this pass re-verified them by test and changed only the close control's skin.
* **Evidence.** `tests/test_ide.py` 74 → 76: a paint-level pin of the three chip states via
  `screen.get_style_at` on a forced-`truecolor` desktop (the standard-tier answer is surfaces
  transparent by design), the no-`Button` count, and floors rewritten for one-row chips; every
  functional contract from the previous pass — toggle round-trip, outside-click dismissal with
  the toggle following, inside-click survival, entry-runs-action, no widget growth, verdict
  lifecycles on real children, dock cycles without drift, narrow-toolbar wrap — re-asserted
  green. See `architecture/development-notes.md` (2026-11-27) for the measured Textual facts.


## Post-P23 — The NHS IDE's interface: shortcut popup, check verdicts, framed toolbar (2026-11-26)

* **Why.** The owner's three-part ask on the IDE window: (1) the permanent hint line had grown
  past any terminal — fourteen chords did not fit even maximised, and the row they occupied was
  wasted space when nobody was reading them; (2) after `f9` the results panel could not be
  dismissed and its status stayed `Running…` forever; (3) the header was a two-row bar that
  repeated the window title and then painted an empty line under it. Smallest clean changes in
  `apps/ide/view.py` (+ one SPEC geometry line); no new dependency, no new binding, no second
  implementation of any action.
* **A real bug hunt first.** The dock's `hide` chip *existed* and was wired — it was laid out at
  `x=65` of a bar that ended at column 64, because a `Static` is `1fr` and in a one-row
  `Horizontal` it took the whole width and pushed the button out of the window. That is the
  entire reason "there is no way to close it": the control was unreachable by mouse, and the hit
  test at its own centre answered the desktop tiles underneath. `#ide-output-bar > Static` is
  `width: auto` now, and the chip reads `x close`, sits inside the bar, and is what
  `get_widget_at` answers. `tests/test_ide.py` pins the region *and* the hit test, because a
  layout assertion alone is what let this through.
* **Verdicts come from the process, not from a clock.** `_exec_worker` now awaits the launcher's
  own reaper task (`Launch.watch`, shielded so cancelling the worker can never cancel the
  reaping) and repaints when it lands; `exec_verdict(launch)` is the whole lifecycle in one pure
  function — **Running…** while the child lives, **Passed** on a zero exit, **Failed** on a
  non-zero one, **Error** for a program that never started (and for an exit that carried no
  status), **Stopped** for a child this window put down. A generation token (`_exec_token`,
  bumped by both a new run and a hide) means an older launch can never paint over a newer one,
  and hiding the dock clears the verdict instead of leaving it hanging.
* **The popup replaced the hint line.** One `SHORTCUTS` table (action, word, chord) drives the
  grid, the ids and the dispatch; the entries are `Button`s in the framework's own `ItemGrid`
  (`min_column_width` re-flows on every layout pass, nothing hard-coded: five columns and three
  rows at the default window, seven and two when it is wide, two columns and a scroll at 44), and
  pressing one runs the *same* `action_*` method its chord
  runs, after putting the sheet away. `BAR_ACTIONS` is the one dispatch table for the toolbar,
  the dock chip and the toggle.
* **How the overlay was actually made to float (measured on 8.2.8).** `position: absolute` alone
  is not an overlay here: an absolute child still takes part in its parent's height budget, and
  `resolve_box_models` only skips children whose `overlay` is `screen` — measured, opening the
  panel shrank the editor from twelve rows to one. With `overlay: screen` the sheet costs the
  editor nothing, and `left`/`top`/`bottom` do not exist as Textual properties at all (the parser
  rejects them: "Invalid CSS property 'left'") — bottom-anchoring is the backdrop's own
  `align: center bottom`, the same mechanism `StartMenuScreen` uses.
* **Dismissal cannot act.** The backdrop is the deepest hit-tested widget everywhere the panel is
  not, so an outside click closes the sheet without moving the cursor, arming a selection or
  pressing a chip (the test asserts the cursor position is unchanged afterwards); the panel stops
  presses and clicks inside itself, so its border and padding are not "outside"; and the toggle's
  look is painted from the one piece of state (`show-shortcuts`) by every door that changes it.
  Repeated opening adds no widgets and no handlers — the sheet is composed once and only
  `display` flips.
* **The header.** The window's title bar is the WM's and is untouched; the duplicate title
  `Static` is gone, replaced by one empty separation row, and the toolbar is stock framed
  `Button`s in a wrapping grid. `default_size` moved 66×18 → 76×22: the framed toolbar and the
  shortcut strip cost four rows over the old bar, and 19 content rows are what leaves the editor
  twelve rows with the dock shut and two with it open — the exact space the pre-toolbar window
  had. The registry's audited-override pin moved with it.
* **Evidence.** `tests/test_ide.py` grows 38 → 74 tests: the verdict table (six pure cases), the
  shortcut table (chords advertised must be chords bound, unique ids, the column floor derived
  from the labels), open/close/reopen with the toggle's state asserted, outside click versus
  inside click, zero cost to the editor's rows, an entry running its own action, no widget
  accumulation over five cycles, `f9`→Failed / `f9`→Passed / `f8`→Passed / cannot-spawn→Error,
  hide-mid-run leaving no stale verdict, a newer run owning the panel, the close chip's region
  *and* its hit test, three dock open/close cycles with no drift, the toolbar's actions still
  theirs, and the floor: separation row, framed buttons, wrapped narrow toolbar, popup inside the
  window, and no entry splitting a word at four different widths. Full suite: **1795 tests**, the
  only three failures being the pre-existing timing gates (`test_editor`'s 5 MB key latency,
  `test_filemanager`'s copy-refresh, `test_searchperf`'s warm-query p95) that a packed run
  overshoots: those classes re-run alone are **7 tests, 0 failures** (median 62 ms, p95 250 ms
  against the 400 ms budget) — the same disposition §11 P23/P24 recorded for the same gates. The
  IDE and its neighbours — `test_architecture`, `test_registry`, `test_wm`, `test_workspace`,
  `test_apps`, `test_tiles`, `test_session`, `test_editor` — ran clean: **400 tests, 0 failures**,
  and `tests/test_ide.py` on its own is **74 tests, 0 failures**.


## Post-P23 — The NHS IDE grows up: tabs, real highlighting, run/check (2026-11-24)

* **Why.** The owner's ask: the IDE opened fine but was "just a notepad"; expand it toward a
  real IDE focused on **Python and Bash** — the two languages used with it most. One correction
  to the premise written into `apps/ide/editing.py`'s docstring: `TextArea` highlighting is
  *tree-sitter*, not Rich/Pygments (Pygments colours the `Syntax`/`Markdown` renderables; the
  editable area loads a `tree_sitter_<name>` wheel and Textual's own bundled `.scm` queries).
  Textual 8.2.8's `syntax` extra includes both `tree-sitter-python` and `tree-sitter-bash`, and
  ships highlight queries for exactly fifteen languages — bash and python among them, c/cpp and
  lua **not**. Python/Bash are therefore the best-supported pair the framework can give.
* **Buffers in tabs.** `TabbedContent` (one pane per file, each with its own `TextArea`, undo
  history and wrap state); opening the same file activates its tab (clean tabs reload from
  disk — the Editor's rule), the starter buffer is *filled* rather than stacked behind, the
  cap is `MAX_BUFFERS = 10` and refuses with words. `ctrl+w` closes the current buffer and,
  on the last one, the window — the grown-up form of the same close door. Tab labels carry the
  one house dirty marker; the window-close question now names **all** dirty buffers and
  "Save first" saves them in sequence through the same atomic service call, a failed save
  abandoning the close (§11 P14's rule). An interrupted exclusive-worker read rolls its own
  tab back, and an interrupted *reload* marks the half-buffer dirty rather than lying clean
  (§6). 8.2.8 fact (`_tabbed_content.py::TabbedContent.__init__`): the constructor takes title
  strings only — a `TabPane` handed positionally dies in `render_str` — so panes enter via
  `await add_pane`, seeded from `on_mount` ahead of the WM's queued `focus_content`.
* **Highlighting earned its keep.** `pyproject.toml` gains an **optional extra**,
  `[project.optional-dependencies] syntax = ["textual[syntax]==8.2.8"]` — §10's *two declared
  runtime dependencies are unchanged*, nothing in `nhsd` imports tree-sitter, and the Debian
  vendor manifest still ships only the two pinned wheels. With the extra installed (`make
  venv-ide`, `.venv` only per §0) the IDE colours real code; without it, `apply_language`'s
  guard lands plain text and the status says "plain text", as before (§6). `LANGUAGE_BY_SUFFIX`
  now names only languages Textual bundles queries for (python, bash + the config family
  json/yaml/toml/markdown/html/css/javascript/…); the old `c`/`cpp`/`lua` rows are dropped —
  they could never paint, and honest plain text says the same thing.
* **Run and Check ride the one door.** `f8`/`f9` (or bar chips) build a **fixed argv** —
  `python3 file`, `python3 -m py_compile file`, `bash file`, `bash -n file` — and hand it to
  `LauncherService.launch`, the desktop's single spawn seam (§5, §9: no shell, no typed
  command, nothing new executed anywhere else); output streams into the window's own dock via
  the shared `ProcessOutput` widget (live signal, bounded log, exit line). f10 (or the dock's
  chip) hides the dock, and hiding **stops** a still-running child: the dock is the ownership
  window, so a closed dock leaves no unwatched process. Running over a dirty buffer asks first
  (Save first / Run the disk copy / Cancel) and the disk answer runs the disk bytes without
  touching the buffer.
* **Editing face.** `IdeTextArea` carries the Editor's two measured document caches (copied per
  §2's no-crossing rule, same proof test) and **auto-indent on Enter**: a newline keeps the
  line's indent, and a `:`-terminated header (`def f():`, `if x:`, a bash `case` arm) opens one
  further level — one `_replace_via_keyboard` edit, so undo is one step and dirtiness is a real
  keystroke. Find/replace/go-to/word-wrap move over from the editor on the editor's own
  wire-verified chords (`ctrl+/`, `ctrl+]`, `ctrl+^`, `ctrl+end`, `ctrl+home`, `f2`) plus `f3`
  find-next; `f4` cycles buffers. The five new keys are **plain function keys** — measured
  against `textual/_ansi_sequences.py`: `f3`/`f4`/`f8`/`f9`/`f10` each have one unmodified
  SS3/CSI sequence, while modified families collide with xterm's legacy encodings (`ESC [ 1 ; 2 S`
  is F16, not shift+f4), so no modified key is bound. No global chord is invented (§14); all are
  window-local and bubble from the text area, which owns none of them.
* **The IDE opens files from outside.** `accepts_path=True` on the SPEC: "Open with… → NHS IDE"
  from Files (and the Search app's `O`) lands the file in a tab through the §11 P14 `request_path`
  hook; registration order keeps the Editor the *default* opener, so both openers-list tests
  (they build their expectation from `registry.openers()`) pass untouched.
* **Evidence.** `tests/test_ide.py` grows 13 → 38 tests: language table + bundled-query pin,
  `exec_argv` pure, apply-guard/prompt-shape tests carried over, auto-indent on the real widget
  ×2, tabs (open/activate/fill/reload/cap/rollback), per-buffer dirty honesty, `ctrl+w`
  tab-vs-window, save-all close, find/goto, live run (`echo hello` lands), live check (a real
  syntax error exits non-zero), the dirty-run dialog, dock hide, and `request_path`. The 80×24
  floor test re-pins bar/pane/button regions around the tab strip. Full suite (1759 tests,
  syntax extra installed): 1757 pass in the run itself; the two failures — `test_searchperf`'s
  warm-query p95 (548 ms against the 400 ms budget) and one pty line-mode read in
  `test_terminal` — are load flakes of the packed run, each proven passing on a quiet
  re-run (warm gate: median 52 ms, **p95 227 ms under the 400 ms budget**; the pty module
  whole, OK). No new settings key, interval, signal, session field or privilege
  surface; the launcher's monopoly and the two runtime dependencies are untouched.

## Post-P23 — Window drags stopped dragging selections (2026-11-23)

* **Symptom, in the owner's words.** Dragging a window (and sometimes merely opening one) "starts a
  drag-select but never releases it, so as I move the mouse around it selecting things"; and "if I
  close a window that has text selected, it seems to crash the app, likely because it got a selection
  that has effectively vanished". Both are one gap in how the desktop uses Textual's mouse machinery,
  and both reproduce headless.
* **The four 8.2.8 facts behind it, each measured on this tree.**
  1. A `MouseDown` whose widget allows selection arms a **screen-wide** drag-select, and only a
     `MouseUp` that reaches *that same screen* lowers it. Every dialog, the palette, the Start menu,
     the notification history and `TooSmallScreen` push a screen over the desktop: the release is
     delivered to the top one (measured), and the desktop's latch stayed armed forever — every later
     pointer move re-selected whatever it swept.
  2. The window chrome is a `Static`, so grabbing a title bar armed a selection on the spot: one
     title-bar drag put **16 entries** in `screen.selections` while the window moved.
  3. `Screen.selections` (and the `_select_state` behind it) are pruned by nobody when the widgets
     they name are removed. Closing a window that held text left a detached widget as a highlight key
     — measured: 8 entries, several detached, after one close — and `Widget.text_selection` *is*
     `self.screen.selections.get(self)`, which on a detached widget raises
     `NoScreen: node has no screen`. That read happens in Textual's own render path
     (`visual.get_strips`), so a vanished selection was an unhandled exception waiting for a repaint:
     exactly the owner's guess about the crash.
  4. `App.capture_mouse` holds a reference to the capturing widget, and this window released it only
     from `on_mouse_up`. A window removed (or minimised, or workspace-hidden) while it held the
     capture kept it: measured, after closing a window mid-drag, `app.mouse_captured` still named
     that dead `Window` across six further clicks. With a dead capturer, `Screen._forward_event`
     fails its `find_widget`, answers `set_focus(None)` and **drops every later mouse event** — the
     mouse stops working for the rest of the session.
* **The fix.** `nhsd/wm/window.py`: `TitleBar` and `CloseButton` declare `ALLOW_SELECT = False`
  (chrome is not content, so a chrome press never arms a text drag); every drag ends through one
  `_end_drag`, reached from the `MouseUp`, from the `MouseRelease` Textual sends a *replaced*
  capturer, from `set_minimised`/`set_offscreen` and from `on_unmount`; a press that finds a drag
  already in flight is proof the previous release never arrived — the SGR protocol reports one press
  per release — and ends it; `_begin_drag` drops the in-flight select the *corner* press still arms
  (the grip covers the border, which is the `Window`, which is selectable); and `on_unmount` prunes
  the selection its own widgets were part of, so a closed window can never leave a detached
  highlight key behind.
  `nhsd/shell/workspace.py`: `on_screen_suspend` breaks the drag latch — the covering screen owns
  the release now and this one will never see it — and `on_screen_resume` hands the mouse back
  whenever a removed widget still holds it. Both live on screen transitions deliberately: the first
  attempt put these rules in `WorkspaceScreen.on_mouse_down`/`on_mouse_up` instead, and that broke
  §11 P12's `test_mouse_drag_over_the_terminal_selects_without_raising`, because a screen-level
  handler runs twice for one press on that door (the posted event, then the bubble back from
  `_forward_event`) and cleared the selection the press had just made. The desktop's event flow is
  therefore unchanged; only the transitions act.
  `nhsd/wm/select.py` is new and holds the two shared rules (`drop_vanished_selection`,
  `release_dead_capture`) — §2's second-consumer rule: the window view and the desktop screen both
  need them. Neither assigns a Textual internal; `clear_selection`, `capture_mouse` and the public
  `selections` var are the only doors used, and the sole private *read* is the `_selecting` latch,
  guarded so the helpers degrade instead of crashing if 8.2.8's successor renames it.
* **What is deliberately *not* changed.** Selecting text in a window body still works exactly as
  before (`test_the_body_is_still_selectable_content`, green on the old code too — it exists to keep
  the fix from becoming a feature removal), `ctrl+c` still copies through P9's seam, and a finished
  selection is left alone when the user merely grabs the title bar: `drop_vanished_selection`'s
  `include_in_flight` flag is the only thing allowed to end a running drag, and it is passed only
  where the release provably cannot arrive.
* **Guards.** `tests/test_wm.MouseHygieneTest`, twelve tests: title-bar drag selects nothing, corner
  drag selects nothing, a chrome grab leaves a finished selection untouched but never extends it,
  closing a window drops the selection it held (and no detached key survives in the map), closing a
  window mid-drag gives the mouse back, minimising mid-drag gives the mouse back, a press that finds
  an unreleased drag ends it, a displaced capturer ends its drag on the `MouseRelease` it is sent,
  a release delivered to another screen does not latch the desktop, the body is still selectable,
  and the chrome still declares itself not selectable. **Eleven of the twelve fail on the pre-fix
  code** (verified by running the new file against a copy of the tree with
  `wm/window.py` at HEAD and the screen hooks removed); the tenth is the no-regression guard.
  Behavioural evidence beyond them: a 120-step randomised mouse/keyboard driver over four seeds —
  random presses, **deliberately missing releases**, screen pushes, opens and closes — recorded
  **20** drags still latched after the release, **5** captures held by a widget that no longer
  existed, **7** steps whose highlight map named a detached widget and **34** orphaned window drags on the
  pre-fix tree, and **none of those four categories** on the fixed tree (the same driver, the same
  seeds; what is left are the harness's own out-of-bounds coordinate retries). §11 P12's
  `DragSelectionRegressionTest` — three tests that drive the close-while-selected crash through
  Textual's real mouse pipeline — passes unmodified, which is the proof that the fix does not simply
  switch selection off.
* **The owner's own path, before and after.** Double-click a desktop tile to open Files, drag the
  window by its title bar, release over the desktop, select text inside it, close it with the `x`,
  keep moving the mouse — driven headless through the pilot on both trees. Pre-fix the drag held
  **16** entries in `screen.selections` while the window moved and left **3** stale highlights
  painted after the release; post-fix the same script reports **0** at both steps, the deliberate
  text selection inside the window still works (1 entry, then dropped whole when its window
  closes), and no step leaves the mouse captured or a detached widget in the map.

  Full suite on this tree: **1739 tests, `OK`, zero failures** — 1727 before the fix plus the
  twelve guards, run alone on the box (the §11 P23 note about the warm-query perf gate flaking
  under load stands: it failed the pre-fix baseline run while two suites shared the CPU, and it
  passed here).

## Post-P23 — Start-menu launch fix (2026-10-18)

* **Symptom and rule.** Selecting a Start-menu row with the mouse closed the menu and launched
  nothing — silently, with no notification and no traceback; the keyboard route worked, and the
  suite was green because it had only ever tested the keyboard route and screen-coordinate
  background clicks. Root cause: the outside-box guard in `StartMenuScreen.on_click` hit-tested
  the bubbled `events.Click` with `event.x/y` — which `Screen._forward_event` had already made
  relative to the clicked `OptionList` (`Message._bubble_to` never re-offsets) — against the
  screen-space `#start-box` region. Measured: a row click at screen `(5,16)` arrived as `(2,1)`
  while the box began at `y=13`, so the guard answered `None` first and the menu's one-shot
  swallowed the real selection that followed.
* **Fix.** One line: the guard compares `event.screen_x, event.screen_y`. `widgets/startmenu.py`.
* **What the fix taught.** The suite's stated reason for not testing the row click — "the
  headless pilot's synthetic Click carries no rendered-style meta" — was false: pilot mouse
  events travel `Screen._forward_event`, hit-test and compositor style meta included, exactly the
  live path. The stale docstring is corrected, and the door is pinned:
  `test_a_row_click_launches_the_same_as_enter` (fails on the old guard, passes on the fixed one),
  `test_clicks_on_the_menu_chrome_are_inert_background_dismisses` (title/border/disabled-header
  clicks neither dismiss nor launch — behaviour the old guard also got wrong; the background
  still dismisses with nothing opened), and the Escape test now asserts "dismissed without
  launching". The fixed door is green on the live desktop headless, and so is the rest of the
  module; the full suite ran green on the tree with the fix and these pins.

## Post-P23 — Strip layout: hints up top, tray and clock below (2026-10-18)

* **The owner's layout, two strips doing two jobs.** Top bar: system identity **left**, the
  session/key hint line **right**. Bottom bar: `◆ start` left, window buttons in the stretch,
  and — new adjacency — `⏻ session · ▲ n · clock` closing the right end, notifications beside
  the clock as directed.
* **Mechanics.** `TaskbarHints` moved whole from `shell/taskbar.py` into `shell/panel.py` as
  `PanelHints` and `DesktopPanel` became a `Horizontal` (`#panel-info` · `1fr` `#panel-gap` ·
  `PanelHints`): flush right when it fits, tail-first clipping at the screen edge when it does
  not — the yielding priority the strip line always had. `#window-buttons` is again the row's
  only `1fr` child. The workspace speaks the hint through the panel (its two calls); the clock
  and the one `nhsd-clock` interval are untouched — `taskbar.py` still holds no timer.
* **Measured at the floor.** Five windows open: the buttons area keeps 43 cells against the
  28-cell two-button floor at 80 columns (63 at 100, 103 at 140, 163 at 200); every chip inside
  the row; clock flush right; one row per strip, no wrap, no overlap, at 80/100/140/200.
* **Guards retargeted, none weakened.** `tests/test_architecture.py` now pins *both* bars: the
  taskbar's documented affordances are `[StartButton, WindowButtons, SessionButton, TrayButton,
  ClockChip]` and the panel's are `[info, gap, hints]`. The hint-reading tests
  (`test_workspace.py` config-source/defaults/debug, `test_session.py` `ws n/m`, `test_tiling.py`
  P20's "no `tiled` word", `test_wm.py` floor and P0-surface) query the panel; `test_startmenu.py`
  asserts the new right cluster (tray behind the buttons, beside the clock). Full suite:
  **1682 tests, OK** (the one intermediate run flaked two timing-unrelated-to-this-change gates,
  `test_filemanager` cursor-read and the search warm-budget gate, each green in isolation and
  green again in the confirming run).

## Post-P23 — NHS IDE & editor word wrap (2026-10-19)

* **`ide` / "NHS IDE" — a tenth registry line, nothing else new.** `apps/ide/` declares its
  `SPEC` (`category="tools"`, glyphs `n`/`▩`, `default_size=(66, 18)` for the three-pane shape)
  and `registry.APPS` gains one line; palette, Start menu (Utilities bucket) and
  `DesktopContext.open_app` pick it up as they pick up every app (§3's two places, both
  directions pinned by `test_architecture`). No keyboard chord is invented: the mouse and the
  palette are its doors.
* **The window is Textual's parts with nhsd's discipline.** A two-row header bar carries the
  title and `New · Open · Save · Close`; below, a native `DirectoryTree` (rooted at the
  `FileService` boundary — what the tree can name is exactly what the service can write) beside
  a native `TextArea` with line numbers and a status line. Opens and saves run on workers
  through `read_document`/`save_document` — atomic, bounded, strict-UTF-8, §9-confined, the
  Editor's doors unchanged — and the document hand-over is chunked at the Editor's measured
  128 KB. Close is the workspace's single `close_requested()` door: a dirty buffer raises Save /
  Discard / Cancel from the existing dialog family, Save-then-close lands the bytes first, Cancel
  changes nothing, and a failed save leaves the window standing.
* **Language is a declaration, per §10.** `.py`, `.lua`, `.sh`/`.bash`, `.c`/`.h`,
  `.cpp`/`.cc`/`.cxx`/`.hpp` map to python/lua/bash/c/cpp and are stored on
  `TextArea.language`; highlighting would need tree-sitter grammars, which are not among the two
  declared dependencies and are not vendored, fetched or pretended — the status names the
  language either way and nothing fails when a grammar is absent.
* **The dirty law, measured.** A freshly opened file must start clean: the P6 editor learned that
  the feed's `Changed` messages queue behind the worker's flag flip, and this view closes that
  race by *counting* the posts (`load_text`/`insert` each post exactly one, verified against
  8.2.8) instead of trusting cross-pump ordering. Loads, clears and wrap-keystrokes separate
  exactly; the undo history is cleared on load, so a load is not an undoable edit.
* **Editor word wrap.** `f2` — bound at neither layer (the `TextArea` owns f5/f6/f7) so it
  bubbles from the focused text — flips Textual's own `soft_wrap` reactive; the adapter's height
  cache invalidates with the wrap; the status line carries a `· wrap` marker while it is on and
  the flip never dirties the buffer. Keys are documented in the hint line and the README table.
* **New tests.** `tests/test_ide.py` — 13: the suffix table pure; on the live desktop,
  registry/Utilities membership, a tree selection loading text + language **clean**, a refused
  read reported with the buffer untouched, save through the service, the unnamed-save prompt
  reaching disk, New starting clean with a pending name, the close chip's Save/Discard/Cancel
  paths (Save-then-close byte-verified on disk), and bar/pane/button geometry at the §7 floor.
  `tests/test_editor.py` gains the `f2` toggle test. No new dependency, interval, signal,
  settings key or session-file field; LSP/terminal/multi-buffer stay parked by name.

## Post-P23 — Categorised start menu & bottom-right clock (2026-10-17)

* **§11 P23 item C's condition met the way it named: by a documented decision, not drift.** The
  decision is the dated record appended to `architecture/development-notes.md`; this is what it
  shipped. The taskbar gained `◆ start` at the bottom-left — the mouse door to a categorised
  `ModalScreen` menu over the registry's app list — and the clock moved from the top panel to a
  bottom-right chip: `[ Start ] …window buttons… [ ⏻ session · hints · clock ]`, one row, still
  normal flow, no dock (§4). `apps/widgets: nhsd/widgets/startmenu.py` (new), `shell/taskbar.py`,
  `shell/panel.py`, `shell/workspace.py`; one settings key kept its meaning (`shell.show_clock`
  now gates the chip, still restart-only), zero new settings keys, zero new intervals, zero new
  dependencies.
* **The menu is a view of §3's one list, never a second inventory.** `group_apps` reads
  `AppSpec.category` — `tools`/`system` become the display buckets Utilities/System, the
  registry's expanded-glyph + title label shape is reused, entries keep registry order, and
  blank/unknown/future categories land in a fallback "Other" bucket so every registered app is
  discoverable whatever its SPEC line declares. Duplicate ids appear once. Discovered P16
  `.desktop` entries are deliberately *absent*: this launcher launches registered NHSD
  applications; arbitrary system executables stay in the palette, visibly marked. A row answers
  a registry **id**, launched through `DesktopContext.open_app` — the same door `ctrl+p`, the
  direct keys and the session restore use (no argv, no command string, no new execution seam;
  the future run dialog and desktop tiles remain unbuilt by name).
* **Keyboard-first kept, keyboard *owned* unchanged (§14).** No new chord: `ctrl+p` stays the
  keyboard's launcher (P23 item C's contract about the keyboard is untouched — the chip adds the
  mouse door, the menu itself is fully navigable by ↑↓/home/end/page keys/`enter`/`esc` inside
  Textual's own `OptionList`, disabled headers skipped by the cursor, no second focus system).
  Dismissal: `esc`, a click outside the box, or the launch itself; a screen pushed above the
  menu keeps it waiting underneath, the `NotificationHistoryScreen` convention — measured on
  8.2.8, `Screen.dismiss` pops the *top* screen, so a modal dismissing on `ScreenSuspend` would
  pop the palette instead of itself; the one-shot `_answer` flag makes every later answer inert
  after the first. A refused launch is a notification: an unknown id lands on `open_app`'s own
  "not installed" warning, a raising view lands on a `Start menu` warning with the error named,
  the desktop stays up (§6).
* **Layout measured, not assumed.** Making the clock the last normal-flow child would have run
  the hint line (~95 cells with a long config path) past the screen edge and off it, so
  `TaskbarHints` became the row's second `1fr` child and yields inside its own box (the P23
  two-button floor's spirit, one stop earlier). Measured at the §7 floor with five windows:
  window-button region holds ≥ 2×14 at 80/100/140 columns (28 cells at 80), start, tray, session
  and clock chips all stay inside the row, the clock is flush with the strip's right padding.
  The clock rides the one existing `nhsd-clock` interval pushed through `Taskbar.refresh_clock`
  with the panel's own diff-before-write and `updates` counter — `taskbar.py` still contains no
  `set_interval` and the workspace still owns exactly the two shipped intervals (P13's guards,
  unmodified and green).
* **Tests.** New `tests/test_startmenu.py` (25 tests: grouping pure-data cases incl. fallback,
  dedupe, empty registry, order preservation; modal open/close/not-stacked/click-outside, header
  skip, registry-door launch, singleton refocus, palette-above/menu-underneath, resize and
  too-small-floor survival, unknown-id and raising-view notifications, no discovered apps in the
  rows; chip geometry at 80/100/140). `tests/test_architecture.py`: P23's *absence* pin
  (previously defined twice — a cleanup artifact; the dead copy removed) rewritten as the new
  documented affordance set `[StartButton, TrayButton, WindowButtons, SessionButton, TaskbarHints,
  ClockChip]`, the modal family extended with `StartMenuScreen`, and the shell-only import guard
  extended to `widgets/startmenu`. `tests/test_workspace.py::ClockTest` retargeted with the clock
  (tick/pause/diff assertions now read `ClockChip`, the `strftime` mock moved to
  `nhsd.shell.taskbar`, bottom-right geometry and `show_clock=False` composition asserted);
  `tests/test_wm.py`'s floor test extended over the start and clock chips. Focused set:
  **270 tests OK** (architecture, wm, workspace, tray, survival, registry), with the same
  modules' **490-test baseline re-recorded green before the change**. Full suite (`make test`)
  on the delivered tree: **1680 tests, OK** (1652 + the 25 new start-menu tests + 2 net-new
  clock assertions + 1 new import guard) — with one honest qualification: the run happened as
  *two overlapping* suite executions on the SBC, and the first of them flaked one
  real-process pty-timing gate unrelated to this change
  (`test_term_widget.ModeWiringTest.test_screen_mode_child_sees_the_tiered_term` — the 20 s
  wall-clock child-output budget, empty under double load); that same gate passed within the
  second, green run and passed again on a quiet dedicated re-run of the module (41 tests OK).
  Every clock/panel assertion passed before and after; none deleted.
* **Deferred by name, unchanged:** desktop tiles/icon persistence/drag-and-drop, the run-style
  command dialog, and every §13 parked item — this enhancement implements the Start menu and the
  clock move, nothing else. No new dependency, no privilege-boundary change, no window-manager
  or decoration change, session files and settings load exactly as before.


## P23 — Final integration hardening & whole-desktop sweep (2026-10-13)

* **The roadmap's sweeping phase: the accumulated P8–P22 desktop proven as one product, end
  to end, on the wire.** The scripted whole-desktop scenario (`.qwen/tmp/pty_p23.py`, standing
  harness rules — live-screen needles after a forced repaint, file bytes, the session file as
  the state oracle, `--debug` log lines, /proc, per-session termios baselines) walks the §11
  P23 gate verbatim: boot → workspace switch → Files copy/move **byte-verified** → open-with →
  search finds and opens → editor replace-all (exact saved bytes) → terminal **vim** session →
  the terminal resized **under vim** 80×24 → large → 80×24 (proved from the child's own
  `:set columns?` echo, grip found against the session-file geometry) → packages refresh →
  dashboard tile repaint → tray read/all-read/clear/unread-again → OSC 52 clipboard byte-exact
  → tiled switch + column/float transitions → session save → **kill -9** → restore → **quit 0**.
  **PASS at `TERM=xterm` and `TERM=xterm-256color`**, zero zombies, termios restored at every
  clean exit boundary (the kill -9 boundary documented raw-mode since §7). The bounded soak
  (30.1 min, 61 samples at 30 s, real desktop headless with clock + sweep + pty streaming +
  watched Files + re-queried Search + notification churn + workspace/tile activity): RSS peak
  54 MiB < §12's 120, growth +3.0 MiB inside the calibration-set budget, fds/threads/widgets
  flat, **and the structural bounds proven from inside** — scrollback ≤ 2000 observed 88,
  pending ≤ 1 MiB observed 0, `cpu_history` at exactly its 60 maxlen, notify 8 ≤ 100 —
  teardown fds 9→7, children 0. **SOAK PASS.** The §8 interval table re-measured and recorded
  row-by-row (consolidations named, nothing moved); every architecture guard re-verified with
  planted-violation probes — six new (services-UI import, shadowed internals, pump flags,
  OSC-52 seam, dependency scan, publisher + tray timers) sharing their predicates with the
  live guards so none can be decorative.
* **The two carried load-sensitive gates fixed at the root, thresholds untouched.**
  The P6/P12/P18 5 MB p95 gates' aggregate-load sensitivity (recorded by five phases,
  never owned) measured to its mechanism: the full-suite process's own gen-2 heap —
  a controlled 250 MB resident-heap simulation swings `LargeFileTest` p95 271 → 608 ms
  with the *product untouched*, the gc-callback trace naming the 475–530 ms pauses —
  the environment, not the loop's reaction. The fix is `architecture/15`'s own bug-8
  discipline generalised: `tests/helpers.py::quiesced_gc()` moves the inherited objects out
  of the scan for each measured window (the product's own allocations and collections stay
  fully measured), with noise-free structural partners added — the 5 MB open asserted to
  feed exactly 40 × `FEED_CHUNK_BYTES` inserts, replace-all's applied spans asserted equal
  to the pure window plan. Sample floors, p95-vs-`SLOW_THRESHOLD` bounds and every paired
  control are byte-for-byte what the phases wrote; the final authoritative suite —
  **1652 tests, 3423.6 s, OK, zero failures** (1622 baseline + the 30 named tests this phase
  added) — is green with them, the load-sensitive 5 MB gates included, replay p95 measured at
  21 ms inside that run. The chronicle honestly: the first full-suite run with this fix still
  tipped one P6 *keystroke* at 503 ms — the scheduler landing a gen-2 scan of the gate file's
  own line store on a single press — the one risk P18 had already settled for its identical
  phase, so P6's four measured presses now run under that same recorded discipline
  (quiesce the collector across them; per-key 500 ms bound untouched) and the re-run reached
  green.
* **Eight carried interface findings closed or dispositioned, each with a named test.**
  The **file browser** complaint and the **terminal selection/close crash** did not
  reproduce — both were fixed in earlier phases (P14's open wiring; P12's
  `scrollback_offset` rename, whose crash signature the sweep traced through Textual's
  `pointer_start_offset` arithmetic) and are now *pinned*: a mixed-directory listing/select
  gate, two close-while-selected lifecycle gates, and wire legs. **Sessions-dialog wording**
  rewritten concise, with the `ChoiceScreen` footer's verbatim label re-listing replaced by
  what the row cannot say — asserted on the rendered dialog, not pixels. The **Start-button**
  question resolved as documented-abence: the contract (README Known limits) is clear, the
  implementation matches, and the absence is now itself pinned. The **taskbar squeeze**
  (measured: the button strip at 1 cell wide at 80 columns) got a two-button `min-width`
  floor — restore-by-click reachable at every width, hint line yielding its tail it already
  lost at the floor. **Backwards `shift+tab`** now walks the stable order-of-opening instead
  of the raise-mutated z-order (the §4 raise itself untouched): every window exactly once
  per lap, forward still exact, pinned headless and read from the session file on the wire.
  **`rsetup`'s launch** diagnosed as its upstream `.desktop` entry (`Exec=x-terminal-emulator
  -e rsetup`, no `Terminal` key — an external-terminal expectation, not an NHSD race):
  `terminal_wrapper_payload()` now reads that documented wrapper idiom at the one launch seam
  and routes the *wrapped program* through the existing `Terminal=true` door — interactive
  commands reach NHSD's own terminal instead of an absent emulator, ordinary GUI entries
  byte-for-byte unaffected; proven against the real file on this box and through the palette
  with no terminal open.
* **P21's recorded word-order limits closed:** the Copy/Move job sentences, the settings
  applies-tag prompt and the tiling notices became **whole msgids per case** — English
  rendering byte-identical (pinned by equality tests and read verbatim off the wire), with a
  standing AST guard refusing `{verb}`/`{applies}` fragment slots package-wide and a
  fresh-catalogue test proving the full sentences are the lookup keys. `ngettext` handling
  and the literal-only marking rule untouched.
* **Records completed and reconciled (the documentation gate):** every future-phase file
  `08`–`22` carries its delivered note and addendum (audited complete); the development-notes
  index dates for P14/P15/P16 corrected to the phase files' and CHANGELOG's 2026-10-11; the
  P12→P13 test-count delta noted honestly as unreconciled-by-record; README's Known-limits
  entries for the taskbar squeeze, the cycle order and the i18n fragments rewritten to the
  fixed contract, the P16 section and Configuration layering updated for items E and J, and
  §14's still-open-item mirror left verbatim per the split-doc rules. Pins unchanged
  (`textual==8.2.8`, `rich==15.0.0` — verified in `.venv`, `/opt/nhsd` and `pyproject`), the
  installed package and site drop-in untouched and dpkg-verified, no new dependency, no
  feature, no gate loosened. **The reorganised P8+ roadmap — sixteen phases, P8 through
  P23 — is delivered: every acceptance gate above passed on this box with the suite
  green (1652 tests, 3423.6 s, OK), the §13 parked list stands exactly as recorded, and
  §23's addendum carries the full dispositions.** Explicitly deferred by name, not silently:
  the copy-from-history gesture (P9/P13), the visual-bell flash (P11's polish note), the
  cosmetic `SUB_TITLE`/`label.lower()` wordings P21 flagged, rebuilding/releasing the `.deb`
  with the final P23 source (the fixes ride the source tree — the installed 0.0.0 artifact
  predates them), package versioning/release policy and CI/autopkgtest, and every §13 parked
  item — the roadmap closing implements none of these; each stands recorded.

## P22 — Debian packaging & system configuration (2026-10-13)

* **§14's last still-open item is recorded closed: the system drop-in is
  `/etc/xdg/nhsd/config.json`, and the package ships it.** The decision goes where the §6
  resolver has always looked — `$XDG_CONFIG_DIRS` (spec default `/etc/xdg`) + `/nhsd/` — so
  the packaged site layer needed **zero** resolver change, only a conffile. A plain
  `/etc/nhsd` would have forced a second mechanism (a resolver extension or an injected
  `XDG_CONFIG_DIRS`) for one package's taste; measured evidence and rationale:
  `architecture/22`'s delivered note. Layering proven at the packaged path, defaults → site →
  user → `--config` (replaces, skips system, §14-confirmed): fresh user gets the site file, the
  user wins key-by-key, malformed site file degrades with a path-naming warning, out-of-range
  admin values clamp like the user's, `--config` sees neither layer — `tests/test_packaging.py`
  (new, P22's subject file) and two added `test_paths.py` cases, no existing assertion touched.
* **The dependency route was decided by crashing the alternative, not by taste.** `apt-cache
  policy`: trixie ships `python3-textual` **2.1.2** / `python3-rich` **13.9.4** against §14's
  pins `8.2.8`/`15.0.0`. Unpacked Debian's own closure and ran the *current* app on it:
  importable, then crash-boots mid-mount — `AttributeError: 'WorkspaceScreen' object has no
  attribute 'query_one_optional'` (and `textual.command.SystemCommandsProvider` simply is not
  in 2.1.2). So `Depends: python3-textual` ships a desktop that dies and `Recommends` merely
  hides where it dies; the chosen route is a **controlled vendored bootstrap**: the `.deb`
  carries the verified closure — the two declared deps plus the seven pure-Python wheels they
  resolve to (`pip freeze` of the tested `.venv`, pinned in `debian/vendor-requirements.txt`) —
  as a self-contained venv-layout prefix under `/opt/nhsd`, launched through
  `/usr/bin/nhsd`/`nhsd-tmux` running the canonical `python -m nhsd` doors (§0) on
  `/opt/nhsd/bin/python3`. **What runs when installed: textual 8.2.8, rich 15.0.0, python
  3.13.5** — venv semantics exclude Debian's `dist-packages` *and* `~/.local` (`ENABLE_USER_SITE
  False`, import paths asserted in the pty gate), so system drift is now irrelevant to the
  packaged app; the dev `.venv` workflow is untouched, `pyproject.toml` still declares exactly
  two runtime deps (§10's policy survives packaging, it did not bend it). Consequences named:
  vendored wheels update by pin-bump + rebuild, not `apt upgrade`; a Debian python minor jump
  (3.13→3.14) forces a rebuild — `debian/control` pins `(<< 3.14~)` and `debian/rules` fails
  loudly; `Architecture: all` is honest because every wheel is `py3-none-any` (guarded).
* **Built, inspected, installed, launched and removed on this SBC.** Recipe (README +
  `debian/README.source`): `apt install debhelper python3-venv`; `pip download -r
  debian/vendor-requirements.txt -d debian/vendor`; `dpkg-buildpackage -us -uc -b` →
  `nhsd_0.0.0_all.deb` (4,616,216 bytes ≈ 4.4 MiB, sha256 `3def4dbc…`, 2035 paths,
  Installed-Size 22,055 KiB:
  two launchers, the prefix, the conffile, `nhsd(1)`/`nhsd-tmux(1)` man pages, README/changelog/
  copyright). `apt install ./nhsd_0.0.0_all.deb` then the **real-PTY gate on the installed
  binary** (`.qwen/tmp/pty_p22.py`, 9/9): fresh user boots under the site defaults (panel paints,
  `ws 1/2`, the site's deliberate `show_terminal_info: false` visibly hides the terminal-ID
  segment, `q` exit 0, tty restored); the user's own config re-enables it (per-key win) with
  session 0600 inside a 0700 state dir (§9 modes hold packaged); `--config` renders fixture-only
  values with the site file skipped outright; `nhsd-tmux` wraps the *packaged* desktop in real
  tmux and the pane's `/proc/<pid>/environ` carries **no PYTHONPATH** — the self-contained
  prefix survives tmux's server-env rule (the reason for the venv layout over a shim);
  kill-session leaves no survivors, no zombies. Admin round-trip, live on the box: `sudo sed`
  conffile → `workspaces: 4` → fresh boot shows `ws 1/4` (exit 0); same-version reinstall keeps
  the edit, `dpkg -V` names it (`??5?????? c`), `dpkg -r` deletes `/opt/nhsd` but preserves the
  modified conffile, `dpkg -P` drops it — and the real user's `~/.config/nhsd` / state files
  stayed byte-identical (sha256) across the whole cycle. Multi-user is exactly the documented
  layering — admin conffile, independent per-user XDG roots, `--config` escape; **no** RBAC,
  roles or shared sessions were invented (the phase's own non-goal). No systemd unit, no apt
  repo, no CI (non-goals), and the `.pot` deliberately does not ship — extraction stayed
  P21's documented recipe, not a build step.
* **Lintian triaged, not glorified:** first run 2012×`dir-or-file-in-opt` +
  65×`package-installs-python-pycache-dir` (both *are* the recorded design — `/opt` is what the
  FHS reserves for a self-contained vendor tree; the `.pyc` are deliberate build-time
  byte-compilation with install-path `co_filename`, keeping first-boot cheap on this SBC), plus
  `no-manual-page` (fixed for real: two man pages) and two vendored-file script warnings (the
  wheels' own bits). Final run: **zero findings** with exactly four documented overrides. Build
  lessons recorded in the addendum (`dh_prep` wiping build-time staging, native format string,
  `dh_install`'s directory-only destinations, lintian override grammar). Suite: **1603 → 1622
  tests** with the pre-existing ones untouched (dependency/architecture/CLI guards green
  unmodified) — the authoritative final-tree full run (3115.4 s) failed only on the two
  load-sensitive P6/P12 5 MB p95 gates that fail identically on the pre-P22 tree under suite
  load and pass in isolation on an idle box (re-verified: 3 tests, OK, 31 s), exactly as
  `architecture/21` recorded; no packaging-related failure.


## P21 — i18n extraction plumbing (2026-10-13)

* **The mechanism, not the twelve languages — §13 read literally, and an English user notices
  nothing.** `util/i18n.py`: stdlib `gettext`, the `nhsd` domain, `_()`/`ngettext()`, resolved
  against §6's XDG rules — `$XDG_DATA_HOME/locale/<lang>/LC_MESSAGES/nhsd.mo` first, then each
  `$XDG_DATA_DIRS` entry's `locale/` — with `gettext.NullTranslations` as the **default**, not an
  error state: no catalogue installed (or `C`/POSIX requested, or a `.mo` that is empty, garbage,
  truncated or wrong-magic) and every marked string behaves exactly as it did before it was
  marked, asserted strictly (`type(...) is NullTranslations` — `GNUTranslations` subclasses it,
  so `isinstance` alone would prove nothing; the first test round caught that trap). Language
  selection is Python's own documented chain (`LANGUAGE` > `LC_ALL` > `LC_MESSAGES` > `LANG`,
  alias expansion included, `C` never loading a catalogue) plus one addition of ours: a C/POSIX
  fast path that resolves identity without importing `locale` or touching the filesystem.
  **1561 → 1603 tests**, every original test file **untouched** (the only pre-existing one edited
  at all is `test_architecture.py`, purely additively); the final full-suite run's only 2
  failures are the P6/P12 5 MB p95 gates, which fail **identically on the unmodified tree** under
  suite load and pass in isolation on an idle box (re-verified: OK, 32 s) — the documented
  behaviour P20 recorded for its own runs. No new dependency; `pyproject` still declares two.
* **Lazy in the way §8's shallow-import rule means:** importing the helper loads nothing — the
  first lookup resolves once and caches. Startup measured per §8's own procedure (`python -X
  importtime`), with the limitation stated rather than papered over: `performance.md` records no
  absolute P0-era import-ms budget (qualitative "keep the graph shallow" + §12's 120 MB RSS),
  so the phase reports its *marginal* cost — `gettext` (nothing else in the graph imported it)
  plus the ~90-line helper ≈ **2.0 ms of the ~566 ms `import nhsd.app` total (0.35%, under the
  2.4 ms run-to-run spread)**; first lookup ~5 µs identity fast path / ~134 µs real-language
  scan with no catalogue / ~64 µs resolving a 200-entry catalogue; cached lookups ~0.45 µs;
  `VmRSS` delta around the identity load and around a catalogue load **identical (+2,816 KiB
  one-time; 0 KiB attributable to the catalogue itself)**, full-import RSS 37.6 MiB well inside
  §12's budget; `--version`/`--help` byte-identical. Procedure and numbers: `architecture/21`.
* **Marked at the defined surfaces, consistently:** every binding description and the whole
  key-help table; panel/taskbar labels (the hint line, `ws n/m`, `cfg:`, `debug`, `session`,
  the metric labels); the settings tags (`live`/`new window`/`new launch`/`restart`), option
  labels (`on`/`off`), capability words and every dialog/notification/prompt string of the three
  dialog screens and their call sites; notification **titles** and the tray's severity **names**;
  the About report and Dashboard tiles; and the newer surfaces the phase names — search
  (`N match/matches` is now `ngettext`), P14's file operations (Copy/Move done/cancelled/refused
  as whole sentences, the trash/rename/overwrite dialogs), package management (confirmation
  templates with the composed command as an inert slot; apt/dpkg field names and the command
  itself stay verbatim), editor find/replace (`Replaced {n} occurrence(s)` via `ngettext`) and
  tiling. Dynamic data is never a lookup key: translate the template, then insert the
  `escape`/`fit`/`strip_control`-ed value — asserted with a path carrying `[b]`, `%s` and
  `{}` surviving the whole chain byte-for-byte.
* **Gate 2's negative check is an AST, not a grep, and it proves itself:**
  `I18nMarkingTest` pins every `_()`/`ngettext()` msgid to a string literal (f-strings, names,
  calls, subscripts and concatenations all offend), with nine breach-shape probes and eight
  clean-shape controls; its documented limits (aliasing, late-bound names, per-file scope) are
  carried by the runtime tests instead. `tests/test_i18n.py` is 37 tests: the XDG/locale
  precedence matrix, corrupt-catalogue fallbacks including "a corrupt user catalogue must not
  hide a healthy system one", host-isolation preconditions, rendered surfaces keeping every id,
  key, schema name and machine command untouched while their prose translates — and a
  stdlib-built `.mo` (no build dependency) proven end-to-end in a **fresh interpreter**, where
  the real `KeyHelpScreen` renders translated while `ctrl+shift+home` and the `#key-help` id do
  not move: import-time marks belong to the launched process's environment, which is exactly
  how a translated desktop actually comes up.
* **Documentation is the pipeline (§13's "can be laid down cheaply"):** the README carries the
  translator recipe — extraction with the stdlib `pygettext3.13` (command run and verified: one
  msgid per marked `_()` string; pygettext's scanner is single-string, so the four `ngettext`
  pairs are listed for manual `msgid_plural` addition or GNU `xgettext --keyword=ngettext:1,2`),
  the `{placeholder}`/markup/name rules a translator must keep, `msgfmt` **or** a pure-stdlib
  `po2mo.py` (extracted from the README verbatim and executed green), the `LANGUAGE=fr make run`
  loop, and the exact drop paths (`~/.local/share/locale/…`
  for an experiment, `/usr/share/locale/…` for P22's `.deb`). Nothing ships: no `.po`, no `.mo`
  beyond runtime temp fixtures, no Makefile contract, no language picker. Deliberately unmarked and
  said so in `architecture/21`: the CLI's own output, service diagnostics that echo machine
  values, settings keys, DataTable column headers (they *are* the keys), glyphs and unit
  spellings. P22 may now ship the `.pot`; P23 inherits the recorded hygiene notes.


## P20 — Tiling layout mode (2026-10-12)

* **A workspace now has two arrangements, and the grid is the one that fits the hardware
  §14 committed to.** `layout: floating | tiled` lives per workspace on `WindowManager` (it already
  owned the per-workspace sets), with `WindowRecord` still the single truth of geometry and
  `WindowManager` still the only thing that places a window — §20's own precondition, and §14
  consequence #3 honoured: the new mode speaks *through* `(x, y, cols, rows)`, never around it. The
  arrangement chosen is a **uniform grid** (row-major, a short last row stretched to the full layer
  width), picked over master/stack by arithmetic the delivered note records: a single stack column
  holds `⌊rows/8⌋` windows, so five tiled windows would need a 34-row terminal, while the grid's
  `⌊cols/32⌋ × ⌊rows/8⌋` is 4 at the 80×24 floor, 9 at the harness's 100×30 and 42 at 200×60 — and
  it needs no privileged slot, leaving §14's "maximise stays unbound" and P7's one-active-window rule
  untouched. **1495 → 1561 tests**, with `tests/test_wm.py`'s 73 passing **unmodified** in floating
  mode and the dependency pins unchanged; the only failures in two clean full runs were P6's and P12's
  load-sensitive 5 MB p95 gates, each of which passes on its own and neither of which this phase's
  code is on the path of.
* **The placement is a pure function in `wm/geometry.py`, table-tested without a terminal**, beside
  the clamp/cascade rules that have always been there: `tile_grid`, `grid_columns`, `grid_capacity`,
  `_span`, `_fits`. Four invariants hold for everything it returns — in bounds, no shared cell, the
  union **exactly** the layer, every cell at least `tile_floor()`'s largest minimum in the placed set
  — and both cases the gate names are defined rather than incidental: zero windows is an empty layer,
  one window is the whole layer at any size and any shape request. Capacity is tested as the *exact*
  feasibility boundary at eleven layer sizes from 80×22 to 200×58, including the wide-short and
  tall-narrow corners.
* **Where it cannot fit, it says so instead of drawing it.** Beyond `grid_capacity` there is no legal
  grid, and `tile_grid` answers `None`: `set_layout` refuses the toggle whole (mode unchanged, no
  geometry touched) and the shell names both numbers from `manager.tiling_fit()` — five windows at
  the 80×24 floor is arithmetic, not taste, and following `clamp_size`'s existing precedent that a
  window's minimum is not tradeable against the desktop. A mid-session overflow cannot refuse the
  window that opened, so the mode stays, the last valid cells stay, and `_watch_tiling` reports the
  transition once rather than per event.
* **Keys that survive the wire, and a cost named for taking them.** `ctrl+shift+home` toggles,
  `pageup`/`pagedown` walk the grid's column count, `up`/`down` swap this window with its neighbour,
  `end` cycles every window's cell — six chords, every one the classic xterm
  `CSI 1;6<final>` / `CSI 5;6~` / `CSI 6;6~` encoding of Ctrl+Shift with a navigation key (the family
  the workspace pair and P18's editor chords already ship on), each `priority` per §0's P6/P7 rule so
  a tiled desktop is driven whatever has focus, each documented in `widgets/keyhelp.py`, none claimed
  by any Textual widget or nhsd view (pinned by a test over those binding tables), and **all six
  proven as raw bytes on a real pty at both required `TERM`s** — because `pilot.press` is not
  evidence. The trade-off is recorded, not hidden: while nhsd runs, a terminal *child* does not
  receive these six, as P7 accepted for `ctrl+pageup`.
* **Back to floating is exact, and the two caches do not corrupt each other.** The tiler writes
  `WindowRecord.floating_geometry` once — §4's maximise cache pattern, one field, one owner — and
  leaving tiling replays those rectangles and clears them: recorded-then-asserted, never a re-cascade.
  A window *maximised while tiled* is the case that had to be thought through: it is skipped by the
  placement (§4's maximised geometry **is** the layer, which it keeps filling through resizes —
  something the pre-P20 clamp path could not do, left as it was in floating mode and answered for only
  under tiling), its cache survives the maximise, and on the way out the rectangle is handed to
  `restore_geometry` instead of painted over a maximised window, so collapsing later lands on the
  floating slot. Tile order is its own list, independent of `_stack`, because §4's raise-on-focus must
  not reshuffle a grid: `focus()` never re-tiles, new windows join the **end** of the order so opening
  one never moves what is placed, swap/cycle are permutations, and swaps **clamp at the ends** instead
  of wrapping (measured on the wire, where an edge press moved nothing and the reverse moved back).
* **The visible set only, with §7's mechanism untouched.** Minimised and off-workspace windows stay
  mounted-and-hidden by `display:none` and are skipped by the tiler; the DOM is never reorganised
  around them (P7 §4's amendment respected); only the workspace on screen is re-tiled, a hidden tiled
  workspace is arranged on the way in, and a window moved off a tiled workspace takes its floating
  rectangle with it. A mouse drag under tiling stays provisional by design: the next reflow
  re-absorbs it, the cached rectangle survives — per-window sizing would need a non-uniform
  arrangement, which is this phase's own "no redesign of the geometry system" non-goal.
* **§8's bottleneck #3 measured, not asserted: the re-tile is cheaper than the clamp it replaces.**
  Resize reaches tiling through the existing threshold-gated `Resize` path and nothing else — 40
  events at 5 windows / 120×40, inside one running app, across two clean runs: floating clamp
  **0.67–0.85 ms/event**, re-tile with nothing to move **0.03–0.08 ms/event**, re-tile with a moving
  area **0.09–0.36 ms/event**, against Textual's 500 ms slow-callback boundary — and the assertion is
  on absolute cost plus the behaviour that matters (an unchanged grid writes no geometry at all),
  never on the order of two sub-millisecond timings, which is noise under a loaded suite. No threshold loosened: a storm crossing nothing leaves
  `size_actions` empty and the screen stack one deep, one crossing costs one push, ten identical
  events cost zero publishes and zero writes, and the window count never changes because tiling
  mounts nothing.
* **Session state per §6/P7's rules, growing additively.** `version` 1 → 2 for one optional field,
  `layouts`, written — §6's `overrides_of` rule for config applied to state — only where a workspace
  deviates from `shell.layout`, so an all-floating desktop still writes exactly `{version, workspace,
  windows}` and P7's own shape test stands unmodified; per-window `x/y/cols/rows` records
  `floating_geometry or geometry`, so a tiled session restarts tiled *and* still has its original
  rectangles to float back into. A hand-written pre-P20 file loads with **no warning at all** (gate
  5); an unknown mode degrades to `floating` with a warning the way an unknown window state does, a
  bad `columns` loses only the pin, one bad element never eats the window list, and a session naming
  more windows than the layer holds boots with every rectangle still legal. New settings key
  `shell.layout` (default `floating`, `LIVE` for the workspaces nobody toggled, cycling in the
  settings app), and `set_default_layout` deliberately leaves a hand-tiled workspace alone.
* **Two findings the real terminal produced, both recorded rather than absorbed.** A taskbar
  `· tiled` marker was built, taken to the pty, and **removed**: `#window-buttons` is the strip's
  only `1fr` child, so words appended to the auto-sized hint line are taken from the window buttons —
  at 100 columns the row already showed one truncated button and the marker erased it, which also put
  the taskbar-restore click out of reach on the wire. A test now pins the hint line byte-identical
  tiled or floating, the squeeze is recorded for §11 P23, and the mode is said by the key help, the
  refusal notification and the session file instead. And cycling *backwards* ping-pongs between the
  last two windows because raise-on-focus rewrites the z-order `cycle` walks — pre-existing P1
  behaviour, forward cycling unaffected, left untouched and recorded for P23 rather than fixed inside
  this phase. No gaps, borders, animations, compositor effects, autotiling rules, per-app layout
  pinning beyond `AppSpec.workspace`, cross-workspace groups, per-monitor areas, mouse tiling
  gestures, `WindowRecord` restructuring or new dependency: §20's non-goals, verbatim.

## P19 — Widget/dashboard framework (2026-10-12)

* **`widgets/metric.py` exists because §2's own rule said it must: two real consumers
  shipped in this phase.** The sparkline presentation was extracted out of
  `apps/system/view.py` into `MetricSparkline` (Textual's `Sparkline`, P2's
  `summary_function=max`, diff-before-write), beside a new one-line `MetricTile`, and the
  three formatters P2 kept private (`format_load`/`format_rate`/`format_uptime`) moved
  verbatim so every screen says the same words for the same numbers. `apps/system` and
  `apps/dashboard` both render through the file;
  `tests/test_architecture.py::WidgetMetricRuleTest` now enforces the earned rule (every
  runtime importer scanned, both named consumers required, relative-import spelling
  probed) in place of the P2-era "not built" expectation — the old note stays in
  `architecture/02` as the history that produced this one, superseded by its own
  condition, not rewritten. **P2's System-app tests pass unmodified** (`#system-metrics`,
  `#system-spark`, the `paints` semantics, the unchanged-sample control — same strings,
  same ids, one shared widget less code). `Digits` was measured and deliberately not used:
  8.2.8's `Digits` is 3 rows tall and its glyph set has no `%`, no unit letters and no
  `d/h/m`, so it can neither render these values nor fit a one-line tile in the 5-row
  minimum window — a recorded decision (a `Static` that diffs is what tiles are).
* **`apps/dashboard` — the composed view of what P2 already samples, and a standalone app,
  not a System mode** (§19 left the choice in-phase; the reasons are §3's: an app is what
  the registry, the taskbar and the session persist by id, and composing a *second* app
  from the widgets is the proof the phase exists to make — a mode inside the first
  consumer would compose nothing). Two files (§2 cap: 3): six tiles from the compiled-in
  declarative `(label, source-key)` tuple — cpu→`cpu_percent`, load→`load[0]`,
  mem→`memory_available`/`memory_total`, disk→first mount of `disks`, up→`uptime_seconds`,
  net→`net_rx_rate`/`net_tx_rate` — plus the CPU sparkline riding the one history the
  service actually keeps. No scripting surface, no widget-plugin API, no entry points, no
  new metric, no panel-resident anything: §1's rejections and §13's parked list are
  untouched, and the widget file imports no service, shell or app at runtime (AST-pinned).
* **Presentation, never acquisition — every tile update is *allowed* to come only from the
  signal that already exists.** Same lifecycle as the System app: subscribe
  `system_changed` on mount, unsubscribe on unmount, compose from the cached snapshot so a
  sample taken before the window opened is on screen at open. The guards are the P13 pair:
  statically, `apps/dashboard/*` and `widgets/metric.py` hold zero
  `set_interval`/`set_timer`/`run_worker`/`create_task`/`to_thread`/subprocess calls (with
  a probe file full of each shape proving the detector fires); behaviourally, with the
  dashboard open and twelve samples driven through the service, the workspace's timer set
  never grows, `samples`/`ticks` never move, and the view itself owns zero timers — opening
  the dashboard duplicates no polling because the service object is shared, one snapshot,
  one signal, two consumers.
* **Unchanged samples cost nothing, and one changed metric costs one tile.** The control
  test uses the project's own change semantics (`SystemSnapshot.display_key`), not an
  invented comparison: four further identical ticks publish nothing at all, a
  hand-republished identical snapshot writes zero tiles, and a `meminfo` change writes
  exactly the memory tile — the other five tiles and the sparkline counters provably
  unmoved. P2's matching System-app control test still passes, unmodified, beside it.
* **Geometry at both required pairs, clamped like every other window.** Every live-desktop
  case runs at 80×24 **and** 100×30 through the real registry door: valid in-area geometry
  at open; `apply_desired(…, 5×3)` clamps to exactly the 32×8 minimum with content still
  positive and tiles still repainting at the floor; a terminal shrink (100×30 → 85×27)
  re-clamps the window inside the new area; at 79×23 `TooSmallScreen` owns the screen and
  the dashboard simply is not mounted there, opening normally after crossing back
  (P1's rule cost this phase zero special-case code). All six tile lines fit the ~15-column
  cell for ordinary values by construction; longer ones clip inside a height-1 `Static` —
  clipped, never wrapped, never a layout error.
* **Bounded by measurement, not by the words "ring buffer" (P2's lesson, applied).** A
  150-cycle soak publishes a *changing* signal every tick (alternating `/proc/stat` deltas
  into a `history_samples=5` ring) and asserts every cycle: `len(cpu_history) ≤ 5`,
  `maxlen == 5`, the shown sparkline ≤ 5, tile/row/child counts fixed, and the signal's
  subscriber *nodes* **and callback lists** un-growing (a duplicate subscription per update
  fails here); threads and `/proc/self/fd` (P12's soak metrics) stay at their post-priming
  baseline — 149 further ticks spawn nothing — and the sparkline's total writes stop at
  five once the ring fills with equal values. Close/reopen: subscriptions 1 → 0 → 1, a
  fresh live view, no timers.
* **Suite: 1437 → 1495 tests** (`tests/test_metric.py` +14 — formatters byte-for-byte,
  diff-before-write, shown history never outgrowing the caller's bound, the widget owning
  no timer, `SystemView` really composing the shared sparkline; `tests/test_dashboard.py`
  +39 — tile mapping and `?` semantics, escaped mount/error text, cache-first initial
  render, signal-during-mount, unchanged/republished/single-tile repaint controls, the
  150-cycle bounded soak, close/reopen, and the whole live-desktop geometry + no-tick suite
  run at both size pairs; `tests/test_architecture.py` +5 — the two-consumer rule,
  presentation-only widget imports, the no-interval scan with its can-fail probe, §2's
  file cap, and "dashboard touches `system` and *only* `system`"). Registry, boundary,
  dependency, palette and session suites ran unchanged and green; `apps/registry.py` grew
  exactly one `APPS` line (§3's two-place rule). A **real-PTY spot run** (7/7 checks:
  boot at 100×30 with an isolated `$HOME`, `ctrl+p`+typed `dash`+enter opened the window,
  all six tile labels painted, the sweep repainted with no keystrokes, `q` exit 0, slave
  termios byte-identical to baseline, no survivors) answered §11's standing "does the
  terminal still come back clean?" with the dashboard on the wire. **Dependencies unchanged
  (`textual==8.2.8`, `rich==15.0.0`), no new settings key, no new CLI flag, no new global
  chord** — the dashboard opens from `ctrl+p` like `packages` does. Notification-count
  tiles stay the later addition P13 recorded; plugins, transparency and compositor
  cosmetics stay parked with their unchanged reasons.


## P18 — Editor search/replace & go-to-line (2026-10-12)

* **The editor is usable on a file bigger than one screen — single buffer only.** Go to
  line/column (`ctrl+home`), find (`ctrl+/`) and step **next/previous** with **wrap at both document
  edges** (`ctrl+^` / `ctrl+]`), and **replace** — one occurrence or **all** (`ctrl+end`, then the
  existing `PromptScreen`→`PromptScreen`→`ChoiceScreen` chain; the replace-all count is reported
  through the one notify channel). An absent term reports **"not found"** honestly and moves
  nothing; a **miss never loops** and an empty query is refused rather than matching everywhere.
  Tabs/split views (multi-buffer) stay **parked** behind their own design decision — this phase ships
  only the two §13 single-buffer items P6 deferred.
* **Search is literal — no regex, a recorded decision not a silent one.** §11 P18 allowed regex
  "only if it provably stays off the loop"; it does not. A user-supplied pattern is unbounded
  backtracking (ReDoS) on a single core, and a worker thread cannot be interrupted out of a
  catastrophic `re.match` without a real time-boxed engine — so regex stays a separate future step
  with its own proof, and literal search/replace is complete regardless (§9: pattern text would be
  data, never eval; here it is matched with `str.find`/`str.replace` and echoed only through
  escaped, `markup=False` surfaces, so a `[red]` or `$(…)` query can never colour the desktop or run).
* **Dirty exactly like typing, and not otherwise.** Find and go-to move only the cursor/selection, so
  they post no `Changed` and never dirty; a replacement runs through `TextArea.replace` — the same
  edit machinery a keystroke uses — so it dirties and stays undoable, and a replacement that changes
  nothing (query absent, or replacement equal to the query) is skipped and leaves the buffer clean.
  The session dirty-cap and quit-veto are untouched (P7's rules still hold, unmodified).
* **The P6 adapter contract held, provably.** Search reads the cached line store
  (`Document.lines`/`get_line`) and never the whole-document `text` join; a **regression guard fails
  if the scan bypasses the adapter** (it spies the join and `load_text` and asserts a find touches
  neither and a replace-all reloads nothing); and P6's `AdapterTest` cache-equality check is
  **extended to a scripted replace-all** — height and width multiset stay exactly equal to Textual's
  own formulas after the hops, and `nhsd_total_length` matches the sum of expanded widths.
* **Replace-all in bounded hops, and the gate can fail.** §11 P6's hot-path lesson ("no
  per-keystroke O(document) rescan; replace-all updates the buffer in bounded hops like the chunked
  feed") drove the design: the plan is built off the loop over a frozen line snapshot, then applied as
  whole-line `TextArea.replace` windows inside `async with area.batch()` (which coalesces the repaint
  and the wrap across the yields), pausing between hops and checking cancellation at each — a cancel
  or teardown leaves a fully consistent prefix. Measured on the 5 MB / ~314k-line gate file (Textual's
  own `SLOW_THRESHOLD` = 500 ms, heartbeat task, asyncio debug off for the measured phases): find a
  hit **~1.6 ms**, a full-miss scan **~50 ms**, replace-one **~1.8 ms**, and replace-all of **104,858
  matches** in wall ~1.5–3.4 s with **loop p95 12–113 ms** (max hop ~380 ms) and buffers/caches
  provably consistent; keystrokes in a found-word context **102–331 ms**, inside the adapter's
  recorded 0.13–0.26 s envelope. The **paired control** — the same replace-all as one synchronous
  whole-document `load_text` — blows the same boundary, so the hop assertion measures something. The
  pathological replace-every-line case is the framework's floor (as P6 records for pathological
  content); realistic replace-alls are two to three orders smaller.
* **Five chords, chosen for the wire and proven on it.** Every conventional Ctrl+letter is already
  claimed — `ctrl+f`/`ctrl+g` are the desktop's app keys (Files/Settings, not shadowed here), and
  `ctrl+a/e/d/k/u/v/w/x/y/z` are the focused `TextArea`'s own editing chords. So the search keys are
  the classic control bytes nothing else binds — `ctrl+/` (0x1F), `ctrl+^` (0x1E), `ctrl+]` (0x1D) —
  plus the xterm `1;5` navigation pair `ctrl+home`/`ctrl+end`; none is a `TextArea` binding, so each
  *bubbles* to the view the way `ctrl+s` already does (no `priority`, printables untouched). All five
  round-trip on a **real pty at both `TERM=xterm` and `TERM=xterm-256color`** (`pty_p18.py`, 19
  checks: open a real file, find to `1:7`, step next/previous with wrap, an honest not-found,
  go-to-line that **clamps** out-of-range, replace-all reporting its count and dirtying, `ctrl+s`
  writing it off-loop, and a clean `ctrl+q` quit with the terminal restored and no survivors). The
  harness also re-learned two wire facts: a focused text widget eats `q` (quit is `ctrl+q`), and the
  one-line status note falls off a 48-col window's right edge (drag it wide to assert on it).
* **No new framework, no new dependency, no shell change.** Search is stdlib string work over
  `TextArea`'s document; the two new functions live in `text_area.py` and the flow in `view.py` (the
  app package stays 3 files, §2's cap). `apps/registry.py`, the CLI, `widgets/dialog.py` and the
  session layer are untouched. **Suite: 1414 → 1437 tests** (`tests/test_editor.py` +23 — the search
  primitives, the goto parser, the full find/replace/goto desktop flow incl. clamp/empty/malformed/
  adjacent/boundary/no-op-not-dirty/replace-dirties/notify-count/markup-injection, the adapter-bypass
  regression guard, the cache-equality-after-replace check, and the 5 MB latency gate with its paired
  control).


## P17 — Package-management app (2026-10-12)

* **The desktop can read its own package system — and still cannot touch it.** `services/apt.py`
  asks this box's real tools through `LauncherService`'s existing capture path and turns what they
  print into bounded data: installed packages (`dpkg-query --no-pager --show --showformat=…`, one
  record per line, `${db:Status-Abbrev}` mapped through `dpkg-query(1)`'s own want/status/error
  table), upgradable packages (`apt-get --no-color --quiet --quiet --simulate upgrade`, whose
  `Inst`/`Conf`/`Remv` grammar `apt-get(8)` documents), name search (`apt-cache search --names-only`,
  the term escaped into one bracket expression per character so what the user typed stays *data* to
  the regex engine and can never look like an option), and details (`apt-cache show`'s
  `deb-control(5)` stanzas plus one `dpkg-query` for what is actually installed). **No `python-apt`
  import anywhere** — the two-package stack and the §9 argv discipline stay provable by the same
  standing tests, which run unchanged. Every "is this empty or is this broken" decision is made on a
  **documented exit code** (`dpkg-query(1)` 0/1/2, `apt-get(8)` 0/100), never on a translated
  sentence, and the states a query returns are `ok` / `empty` / `capped` / `failed` / `timeout` /
  `absent` — a box without `apt` is a window that keeps taking keys, not a crash
  (`tests/fixtures/apt/`, whose README records the exact argv and exit code of every real capture).
* **Untrusted output, sanitised at the source, bounded so the host cannot blow it.** Control
  characters and C1 are stripped twice (per line by the capture path, per field by `clip()`),
  undecodable bytes arrive as U+FFFD instead of an exception, and every volume has a number on it:
  `MAX_ROWS` 4 000 records per query, 160 characters per field, 240 per summary, a description body
  at most 40 lines / 4 KiB, `MAX_STANZAS` 4 version records, 24 dependency entries. A capture window
  that dropped lines says so — `apt-cache search --names-only '[l][i][b]'` really prints 30 038
  lines here, and the status line reports "window holds 500 of 30,038 lines" rather than pretending.
  Markup is *not* stripped from the data (`DHCP server [meta]` is what Debian says about `kea`, and
  the user should see it): the view escapes it with a total `plain()` that neutralises every `[`,
  because `rich.markup.escape()` leaves `[1]` and `[<x>` to Textual's parser — the same lesson the
  About panel records. A measured consequence worth keeping: the field separator is the printable
  `%%` and **not** a tab, because `launcher._absorb` strips control characters from every captured
  line, and a tab-separated page of 139 real records arrives as 139 malformed ones.
* **Browse the installed set at the source, not in memory.** One subprocess per page over documented
  name ranges (`[a-c]*` … `[0-9]*`, `[^a-z0-9]*`), because the capture path keeps the *last* lines a
  command prints and a "list everything" query would open on the tail of the alphabet; a page the
  service already answered is repainted from that answer, so `.` then `,` costs no second subprocess
  and only `r` asks again — a keystroke, never a timer (§7/§8). dpkg's pattern mode also answers
  virtual and provided names, so the 139 records of the `a–c` page are 46 installed plus 93 counted
  as `skipped` and said out loud, not quietly dropped.
* **Install, upgrade, remove: composed, confirmed by name, attempted at user privilege — never
  elevated.** The key composes argv from a constant verb plus a name that passed Debian policy's
  package-name grammar (so `-y`, `curl=8.0`, `curl; rm -rf /` and markup-shaped junk are refused
  *before* a dialog exists), then a `ConfirmScreen` **names the verb and the package** — and, for an
  upgrade, the current → candidate versions it already holds (P8's rule for power actions, reused).
  Yes runs `("apt", "install", "curl")` through the same non-elevating batch path: no `sudo`, no
  shell, no `-c`, no `--assume-yes`, stdin closed, so no password can be asked and no prompt answered.
  On Debian that attempt cannot become a transaction — `apt` takes the dpkg frontend lock first and an
  unprivileged process cannot open it, answering `Error: … are you root?` and exiting 100 in ~90 ms
  having downloaded and changed nothing (recorded verbatim from this box) — so the refusal *is* the
  product: the notification and the window's own command line carry the exact **`sudo apt install
  curl`** text, copyable with `c` through P9's bounded OSC 52 seam. That elevated string is display
  text in every branch and provably never reaches an execution API; cancelling attempts nothing; and
  **a desktop running as root is refused the attempt outright** (`may_attempt()`), because there an
  "attempt at user privilege" would be the privileged transaction §9 forbids. No apt job is left
  running: a child past its budget is stopped, and every finished capture is forgotten from the
  launcher's table.
* **The window, and how little the shell had to change.** `apps/packages` is two files registered by
  exactly one line in `APPS` — §3's two-place rule, opened from the palette with **no new global
  chord invented** (§14's confirmed decisions own the keyboard), its own `?` line carrying
  `1`/`2`/`3` surfaces, `f` filter, `enter` details, `,`/`.` pages, `i`/`u`/`x` actions, `c` copy,
  `r` refresh, `esc` back. Two Textual behaviours had to be measured rather than assumed:
  `DataTable(cursor_type="row")` swallows `enter` (the default cell cursor is back, as in Files and
  Search), and a hidden subtree cannot hold focus, so the container is `can_focus` and re-arms the
  keyboard after every paint — otherwise an empty page or an open detail panel leaves the window
  answering nothing but `esc`. And because §14 fixes 48×12 as the window default (a test pins that no
  `AppSpec` restates it), the layout was compacted until the rows actually render: one status line,
  one filter line, a four-row body, and a one-line promise underneath —
  "read-only: commands, never transactions" — with the full statement in the key list, every
  confirmation and every refusal.
* **Suite: 1414 tests, all green** (1294 → 1414): `tests/test_apt.py` +78 (parsing of every recorded
  shape — installed rows, simulated plans with spaces and nested brackets in the origin, search
  lines, control stanzas — plus empty, missing-field, translated-heading, invalid-UTF-8,
  control-character, markup-looking, oversized-field and 10 000-row cases; the exit-code contract;
  every bound; exact argv per query; paging; missing executables; spawn failure; timeout;
  cancellation; the action argv and every refusal branch; "no `sudo`/`sh`/`-c`/`--assume-yes` in any
  vector"), `tests/test_packages.py` +37 (states and their words, keyboard and focus through every
  state, bounded pages, cache reuse, escaping, the confirmation gate, cancel-attempts-nothing,
  notification and clipboard, registry open/close on a live desktop) and `tests/test_packagesperf.py`
  +5 — a real `LauncherService` streaming a 10 000-row recorded capture through the mounted window
  keeps the loop's p95 overshoot at **14–23 ms against Textual's own 500 ms boundary**, and the
  **paired control** (the same recorded child awaited synchronously *on* the loop) blows it at
  **872–881 ms**, so that assertion can fail. Measured on this box: installed page 34–53 ms,
  `apt-cache search` 252–841 ms, details 136–176 ms, `--simulate upgrade` 1.7 s, an unprivileged
  refusal ~90 ms — against budgets of 20 s / 90 s / 10 s. A real-PTY session
  (`.qwen/tmp/pty_p17.py`, 14 checks, all passing) opened the window against the machine's own apt,
  paged `a–c` → `d–f`, took the simulated plan's honest empty answer, searched `kea`, read its
  details, confirmed an install and surfaced its `sudo apt install kea-admin` refusal in the
  notification history under source `packages`, cancelled a removal with no child and no argv, took a
  keystroke while apt was still answering, exited 0 with the tty restored and no survivors or
  zombies — and digested `/var/lib/dpkg/status` before and after: byte-identical. Dependencies
  unchanged (two), CLI unchanged (four flags), no new settings key, no new timer, no repository or
  pinning editor, no dependency graph, no upgrade automation, no app store — all still recorded
  non-goals.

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
