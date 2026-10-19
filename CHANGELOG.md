# Changelog

Lines for `nhsd`, by roadmap phase (`architecture.md` §11). §11's cross-phase rule is that every phase
after P1 leaves a line here; P0 and P1 are backfilled in P2 because the rule arrived with the phase that
first needed a history. Post-P23 entries (above the roadmap sections, newest first) record
enhancements delivered after the roadmap closed — the same discipline (tests, measured numbers,
dispositions), no new phase number and no rewrite of the historical entries.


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
