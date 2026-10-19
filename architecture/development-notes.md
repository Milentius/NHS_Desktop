# Development notes — roadmap rules, deferred work, document status

> Verbatim split of `../architecture.md` — the original document, preserved unchanged and
> authoritative. This file copies: the §11 "Development roadmap" introduction, the §11 "P8"
> roadmap entry, the §11 cross-phase rule, and the original document-status trailer.
> Phase-specific discoveries (the §0 implementation addenda) live inside each phase file;
> open and confirmed decisions live in `decisions.md`.
> "§n" references point to numbered sections of the original; see `README.md` for the map.
> **Appended 2026-10-08 (new content, not from the original document):** the roadmap
> reorganisation record below the verbatim material.

## 11. Development roadmap

Each phase ends with something runnable over SSH and a green test gate. Do not start a phase whose gate is
unmet.

*Roadmap entry — original §11:*

**P8 — Post-core (opportunistic, only when core is stable)**
Clipboard/selection integration, `notify` history tray, widget/dashboard framework, plugins-with-entry-points,
multi-user/role config, packaging (`deb`), package-manager app (note `python-apt` is already installed on
this box), app-manifest discovery from `.desktop` files (a *real* compatibility win on Linux — parse them
with stdlib rather than adding a dep).

**Cross-phase:** after P1, every phase adds tests and a `CHANGELOG` line; the review question at each gate is
"does the terminal still come back clean?" — that is the feature most likely to be broken by any new
subsystem.

*Document status: the living design document. §11 records what each delivered phase actually built —
P0 (2026-10-02), P1 (2026-10-03), P2 (2026-10-04), P3 (2026-10-05), P4/P5 (2026-10-05) and P6
(2026-10-07) are implemented and gated, so the
"planning only" trailer that used to sit here is no longer true; the phase notes and the §0 addenda are.
The environment facts in §0 were verified read-only on this machine and re-checked inside the project
`.venv` as each phase began: the `EXTERNALLY-MANAGED` marker, `python3-venv`/`python3.13-venv`/
`python3-pip-whl` being installed, `venv`+`ensurepip` importing, the absence of pytest/psutil/watchdog/
pillow/httpx/orjson/tomli-w, `App.run_test`'s default size, the terminfo colour floor, and every Textual
API name cited. Textual claims must still be re-checked against the venv before code depends on them
(§0 checklist), because a version drift is the one way this document silently becomes wrong.*

---

## Roadmap reorganisation — 2026-10-08 *(new content; not from the original document)*

**What happened.** The original roadmap (now at `~/projects/architecture.md`) put *all* post-P7
work in a single §11 "P8 — Post-core" bullet plus the §13 "deliberately postponed" list. P7 itself
was large enough to become the cautionary example, so P8+ has been split into **16 smaller phases
(P8–P23)**, each with one objective, a bounded acceptance gate, and explicit non-goals. Nothing was
dropped: every original item is either scheduled as a phase below or listed as **parked/never** with
the reason. The completed P0–P7 records (`00`–`07`) are untouched; the *future* plans are the new
numbered files `08`–`23`.

**Reading the history vs the plan.** `00`–`07` are authoritative for what was *built* and the
discoveries made; the original doc is authoritative for the *intended destination*. Where the old P8
boundaries conflict with P0–P7 reality (e.g. 5a is now dead-unwired, `App.suspend` measured bad), the
newer discovery governs while the original feature is preserved. That is exactly what the terminal
phases do: the original "5b real path" survives, re-scoped onto P7's already-shipped `launch_pty`
machinery instead of the abandoned 5a suspend door.

### Original item → new phase (or parked/never), with reason

From §11 **P8 — Post-core**:
- Clipboard/selection integration → **P9** (`09-clipboard.md`).
- `notify` history tray → **P13** (`13-notifications-tray-audit.md`).
- Widget/dashboard framework → **P19** (`19-widget-dashboard.md`).
- Multi-user/role config → **P22** (`22-debian-packaging-system-config.md`) — grouped with packaging
  because both are the "become a good Debian citizen" concern; §14's still-open `/etc` decision
  ("decide in P8") closes here.
- Packaging (`deb`) → **P22** (same reason).
- Package-manager app → **P17** (`17-package-management-app.md`) — via the `apt` CLI, *not* the
  venv-invisible `python-apt` (§10 keeps the two-package stack).
- App-manifest discovery from `.desktop` files → **P16** (`16-desktop-app-discovery.md`), stdlib parse.
- Plugins-with-entry-points → **parked** (see below): the §13 condition "the registry list is the
  plugin system until a real third party exists" is unchanged; P16's read-only discovery does not
  require it. Kept so it cannot silently disappear.

From §13 **future expansion**:
- Real terminal emulator → **P10 + P11 + P12** (the original "its own multi-session project", split
  into pure model / widget integration / conformance so each has a green stopping point). **Delivered
  2026-10-10: all three phases green, so §13's "Real terminal emulator" item is closed** — the
  documented xterm-family subset, 24-bit colour passthrough at the truecolour tier (degraded
  correctly at 256/8), and OSC 52 from children (P9 desktop copy + P12 child-emitted) all land;
  **except** the two named extras below, which remain parked with unchanged reasons.
  - Sixel/24-bit image output and *full* xterm compliance → **parked** beyond P12 (P12 finalises the
    documented subset; pillow refused by §10). Recorded, not dropped — still parked after delivery.
  - OSC 52 clipboard → **P9** (desktop copy) + **P12** (child-emitted), so §13's terminal bullet's
    "OSC 52 clipboard" clause lands. **Closed 2026-10-10.**
- Tiling layout mode → **P20** (`20-tiling-layout.md`), placed late: it "changes the geometry model
  everywhere", so it goes after the additive phases and its precondition (free-floating works) is met.
- Notification daemon / DBus integration → **parked**: §5 says over SSH there is no display server to
  notify; **P13** ships the *in-app* tray that makes the daemon trigger unlikely to fire.
- Global search index (`sqlite3` FTS) → **P15** (`15-global-search-index.md`); the *path* index ships
  first and **content FTS is a recorded split**, not dropped.
- Package management → **P17** (see above).
- Power management → **P8** (`08-session-survival-and-power.md`).
- Lock screen → **not scheduled by decision, not by deferral**: §14 decision #4 (`nhsd` owns no
  authentication); reopens only by revisiting that decision. (Unchanged from the original's own note.)
- i18n of the whole UI → **P21** (`21-i18n-plumbing.md`) — "do the extraction plumbing, not the 12
  languages", exactly as §13 words it.
- Accessibility framework beyond Textual's own → **deferred to Textual** (§13); no nhsd phase, revisited
  only against a concrete need. Flagged, not dropped.
- Compositor-like effects, theming marketplace, per-app CSS, wallpaper/ASCII-art background → **parked**
  (§13 "expensive over SSH, invisible on many terminals" / "cosmetic, post-stability").
- Multiple physical monitors → **never** (§0: no framebuffer; §13: "would require leaving the terminal
  model ... Do not design for it").
- Server/client split, multi-session, web front-end → **never** (§13 "resist; that is a remote-access
  product decision, not an architecture improvement").
- Async I/O / image / HTTP libraries → **not scheduled** (§10: none has earned its place).

From §7 (SSH), surfaced into phases:
- tmux session-survival wrapper + `ServerAlive` README advice + separate "restart desktop" (recover a
  wedged UI without killing SSH) → **P8**.
- `TEXTUAL_DRIVER=linux_inline_driver` "embedded in my shell" mode → **parked** (explicitly "later" in
  §7; needs no phase until there is a stated use; recorded so it is not lost).

From §11 P4/P5/P6/P7 delivered-notes (in-phase deferrals, honoured here):
- P4 "no rename onto existing name; no copy/move actions" → **P14** (`14-file-operations-completion.md`).
- P4 §9 "file manager does not own the window title" → left as-is (not a promised feature; noted).
- P5/P7 "5b real path" → **P10–P12** (above).
- P6 "editor tabs, split views, search/replace, go-to-line" → **P18** ships the single-buffer items
  (search/replace, go-to-line); **tabs/split views (multi-buffer) is a recorded split parked** behind a
  design decision, not deleted.
- P6 "no file-manager→editor open-with wiring" → **P14**.
- P6 "tree-sitter only if highlighting provably fails" → §10 trigger; **not scheduled** (unchanged).
- P7 dirty-buffer / session rules → respected throughout (no phase reopens them).

### Future phase index (recommended order; P10→P11→P12 must stay sequential)

**Terminal project (P10→P11→P12) delivered 2026-10-10** — the three files each carry their
delivered-note; P12's records the conformance subset and the two still-parked extras (sixel,
full-xterm). P8 (survival/power) and P9 (clipboard) delivered 2026-10-08. **P13 (notification
tray & capabilities/audit closeout) delivered 2026-10-10** — `13-notifications-tray-audit.md`
carries the delivered note and addendum; its "Notification daemon / DBus integration" mapping
row above stays **parked** exactly as written (P13 shipped the in-app half, which is what made
the trigger unlikely). **P14 (file operations completion) delivered 2026-10-11** —
`14-file-operations-completion.md` carries the delivered note and addendum; the two mapping
rows feeding it (P4's "no rename-onto-existing / no copy-move", P6's "no open-with wiring") are
now closed, the cross-device *refusal* is recorded policy there, and the "paste-into-directory
clipboard model" line above stays **parked** exactly as written. **P15 (global file search
index) delivered 2026-10-11** — `15-global-search-index.md` carries the delivered note and
addendum; the "Global search index (`sqlite3` FTS)" mapping row above is closed on its *path*
half exactly as reorganised ("the *path* index ships first and content FTS is a recorded
split"), and that split stays **recorded, not dropped**. **P16 (`.desktop` application discovery)
delivered 2026-10-11** — `16-desktop-app-discovery.md` carries the delivered note and addendum;
the "App-manifest discovery from `.desktop` files" mapping row above is closed, and the §13
plugin-system / entry-point line stays **parked** exactly as written — P16 ships read-only
discovery of *external* programs as runtime data (`app_id = None`), which is the honest form of
"let the desktop see the machine" and does not open the plugin door. **P17 (package-management app)
delivered 2026-10-12** — `17-package-management-app.md` carries the delivered note and addendum. It
is the apt-CLI app the mapping row promised: `services/apt.py` asks `dpkg-query`/`apt-cache`/
`apt-get` through P2's capture path and parses by documented format *and documented exit code*, and
`apps/packages` (two files, one registry line) shows installed/upgradable/search/details with
install/upgrade/remove **composed and confirmed, attempted only at this desktop's own privilege** —
so the "print the command, never elevate" shape P8 built for power actions is now the shape for
packages too. `python-apt` remains unused (§10 D honoured in the negative); the upgrade-automation,
repository/pinning, dependency-graph and app-store forms of "package management" stay **parked**
exactly as §13 postponed them. **P18 (editor search/replace & go-to-line) delivered 2026-10-12** —
`18-editor-search-replace.md` carries the delivered note and addendum. It ships the two §13 single-
buffer items P6 deferred — go-to-line/column and literal find/replace (next, previous, wrap, replace
one/all with the count on the one notify channel) — and honours the §0 P6 hot-path law: search reads
the adapter's cached line store and replace-all runs in bounded `batch()`-coalesced hops, with a
regression guard that *fails if the scan bypasses the adapter* and P6's cache-equality test extended
to a scripted replace. **No regex ships, and that is a recorded decision, not a silent one** (a user
pattern is unbounded backtracking a worker cannot time-box — §8/§9). The five new chords are classic
control bytes nothing else binds (the conventional Ctrl+F/G/R are desktop app keys; Ctrl+A/E/… are
the `TextArea`'s), each proven on the real pty at both required `TERM`s. Editor tabs/split views
(multi-buffer) stay **parked** behind their own design decision, exactly as the mapping row says.
**P19 (widget/dashboard framework) delivered 2026-10-12** — `19-widget-dashboard.md` carries the
delivered note and addendum. §2's condition finally executed: `widgets/metric.py` exists because
*two real consumers* use it (the System app, whose P2 tests pass unmodified through the extraction,
and the new `apps/dashboard` — a standalone app, not a System mode, decided and documented in-phase),
fed **only** by `SystemService`'s cached snapshot and existing signal — no new interval, poll loop,
subprocess or service, guarded statically and behaviourally P13-style; tiles are compiled-in
declarative data (no scripting surface, no widget plugins); unchanged samples write nothing; a
150-cycle soak proves the ring buffer, widget counts, subscriptions, threads and fds stay fixed. The
WidgetMetricRuleTest in `tests/test_architecture.py` now enforces the two-consumer rule in place of
the P2-era "not built" expectation — the old note stays in `02-services-and-first-apps.md` as the
history that produced this one, superseded by its own condition, not rewritten. Plugins/third-party
widgets, panel-resident widgets, notification-count tiles and compositor cosmetics stay **parked**
exactly as written (P13's notification count remains the recorded later addition). **P20 (tiling layout mode) delivered 2026-10-12** — `20-tiling-layout.md` carries the delivered note and addendum. Each workspace now has a second arrangement, `layout: floating | tiled`, owned by the window manager, and the picked shape is a **uniform grid** (row-major, last row stretched to the full width) chosen over master/stack by a measured capacity argument: one stack column holds `⌊rows/8⌋` windows, so five tiled windows would need a 34-row terminal, where the grid holds 4 at the 80×24 floor, 9 at 100×30 and 42 at 200×60. The placement is a pure function in `wm/geometry.py` with four invariants asserted at eleven layer sizes — in bounds, no overlap, the union *exactly* the layer, every cell at §14's floor — and beyond `grid_capacity` it answers `None`: the toggle is *refused*, both numbers named, nothing drawn illegally. Six classic `Ctrl+Shift`+navigation chords, all priority, all proven as raw bytes on a real pty at both required `TERM`s; tile order is its own list so raise-on-focus cannot reshuffle a grid; `WindowRecord.floating_geometry` (§4's maximise cache pattern, one field, one owner) makes tiled→floating an exact replay, including across a restart, because the session file now records the floating rectangle and a `layouts` entry per deviating workspace (`version` 1 → 2, written only where it deviates, so a floating desktop still writes P7's exact shape and a pre-P20 file boots warning-free). Re-tile measured at 0.08–0.36 ms/event against the 0.67–0.85 ms/event floating clamp it replaces, on §7's untouched threshold-gated `Resize` path; `tests/test_wm.py`'s 73 tests pass unmodified. §20's non-goals held verbatim: no gaps, borders, animations, autotiling rules, per-app pinning, cross-workspace groups, per-monitor areas, mouse tiling, `WindowRecord` restructuring or new dependency — and the two things the real terminal taught (the taskbar marker squeezing the window-button row, removed again; the `shift+tab` ping-pong from raise-on-focus) are recorded below for this sweep rather than quietly fixed here. **P21 (i18n extraction plumbing) delivered 2026-10-13** — `21-i18n-plumbing.md` carries the delivered note and addendum. The mechanism, not the languages: `util/i18n.py` (stdlib `gettext`, the `nhsd` domain, `NullTranslations` as the default, lazy init), `_()`/`ngettext()` marks at the phase's defined surfaces across shell/widgets/apps with dynamic data confined to template slots, catalogue resolution from §6's XDG rules (user `locale/` before `$XDG_DATA_DIRS`) on Python's own `LANGUAGE`/`LC_ALL`/`LC_MESSAGES`/`LANG` chain, the AST guard proving no dynamic value is ever a translation key, and a stdlib-built `.mo` proven end-to-end in a fresh interpreter. The existing **1561 tests passed unmodified**; no catalogue ships, no picker ships, no dependency ships. `architecture/21` records the surface list, the deliberate unmarks, and the startup/memory numbers against §8's import-budget procedure. **P22 (Debian packaging & system
configuration) delivered 2026-10-13** — `22-debian-packaging-system-config.md` carries the delivered
note and addendum. The `.deb` builds on the SBC (`dpkg-buildpackage -us -uc -b`, debhelper 13, native
3.0 source) and installs the desktop as a self-contained `/opt/nhsd` venv-layout prefix carrying §14's
verified pins — `textual==8.2.8` + `rich==15.0.0` plus the seven pure-Python wheels they resolve to,
unpacked from a re-fetchable `pip download` prerequisite and MANIFEST-guarded at build; the route was
decided by *crashing* the alternative (trixie's `python3-textual` 2.1.2 boots the current app into
`AttributeError: query_one_optional`, measured, recorded) rather than by Recommends-shaped hope.
`/usr/bin/nhsd` + `nhsd-tmux` run the canonical `python -m nhsd` doors on that interpreter; the pane
inside tmux needs no PYTHONPATH (proved via `/proc/<pid>/environ`) because the venv prefix is
self-contained. The site drop-in ships as root-owned conffile `/etc/xdg/nhsd/config.json` — §14's
still-open `/etc` item, **recorded closed at the XDG-spec path** with resolver evidence, and proven
live: fresh-user boot reflects the site file, user config wins per key, `--config` replaces both,
admin edits survive reinstall and removal (kept on `-r`, dropped on `-P`), and real user files stayed
byte-identical through the whole install/remove cycle. §10's two declared dependencies, §14's pins,
the `.venv` dev loop, the Makefile and `pyproject.toml` are all untouched; `tests/test_packaging.py`
(new) + two added `test_paths.py` cases guard the shipped file's schema-cleanliness and the metadata's
internal consistency. No roles/RBAC, no systemd unit, no apt repo, no CI, no shipped `.pot` — the
plan's own non-goals, held. **P23 (integration hardening & whole-desktop sweep) delivered
2026-10-13** — `23-integration-hardening-sweep.md` carries the delivered note, the stage-by-stage
results and the implementation addendum. The whole-desktop scripted scenario passed at
`TERM=xterm` and `TERM=xterm-256color` (boot → workspace → byte-verified copy/move → open-with →
search → replace-all → vim resized 80×24→large→80×24 → apt refresh → dashboard repaint → tray
read/clear → clipboard → tiling → session → kill -9 → restore → quit 0); the bounded 30-minute
soak held every §8/§12 budget with each ring proven bounded at its own cap; the interval table,
import budget and every architecture guard (six new planted-violation probes) were re-verified;
and all ten carried-forward findings closed or were given recorded dispositions — the file-
browser and terminal-crash reports proved already-fixed (now pinned by named tests), the
sessions-dialog wording was rewritten, the taskbar got its two-button floor, backwards
`shift+tab` walks the stable opening order, `rsetup`'s wrapper-shaped `.desktop` entry reaches
NHSD's own terminal, the i18n fragment slots became whole msgids, and the P6/P12/P18 5 MB gates' aggregate-load sensitivity was measured to its root (the suite process's own gen-2 heap —
the P15 bug-8 method, thresholds untouched) and passes under the full-suite load. No feature,
no dependency, no loosened gate; the §13 parked list and every parked mapping row above stand
exactly as written, and the deferrals the sweep itself named — copy-from-history gesture,
visual-bell flash, the cosmetic `SUB_TITLE`/`label.lower()` wordings, rebuilding/releasing the
`.deb` with the final P23 source, version policy and CI — are recorded unimplemented in that
file's Dispositions.

| # | File | Objective (one line) |
|---|---|---|
| P8 | `08-session-survival-and-power.md` | tmux survive-a-drop wrapper, restart-desktop, power actions (no elevation) |
| P9 | `09-clipboard.md` | OSC 52 clipboard copy to the user's terminal, no daemon/deps |
| P10 | `10-terminal-screen-model.md` | VT100-subset screen model + parser, pure & tested |
| P11 | `11-terminal-widget-integration.md` | Render the model in `apps/terminal` over the P7 pty |
| P12 | `12-terminal-conformance-hardening.md` | xterm-ops subset, truecolour, OSC 52 from children, soak |
| P13 | `13-notifications-tray-audit.md` | Notification tray + capabilities/audit closeout |
| P14 | `14-file-operations-completion.md` | Copy / move / rename-collision / open-with — **delivered** |
| P15 | `15-global-search-index.md` | Bounded background file-name index + search app — **delivered** |
| P16 | `16-desktop-app-discovery.md` | `.desktop` manifest discovery (stdlib parse) — **delivered** |
| P17 | `17-package-management-app.md` | apt/dpkg read view + print-the-command actions — **delivered** |
| P18 | `18-editor-search-replace.md` | Editor find/replace + go-to-line (single buffer) — **delivered** |
| P19 | `19-widget-dashboard.md` | `widgets/metric.py` earned + dashboard composition — **delivered** |
| P20 | `20-tiling-layout.md` | Per-workspace tiling mode beside free-floating — **delivered** |
| P21 | `21-i18n-plumbing.md` | gettext extraction plumbing, zero behaviour change — **delivered** |
| P22 | `22-debian-packaging-system-config.md` | `.deb` + system drop-in + close the `/etc` decision — **delivered** |
| P23 | `23-integration-hardening-sweep.md` | Whole-desktop scenario, soak, budget + docs audit — **delivered** |

**Total: 16 future phases (P8–P23), all delivered (P23 closed the roadmap 2026-10-13).** The
closed roadmap is the complete *plan*, not a claim that deferred work exists: the deferrals named
in `23-integration-hardening-sweep.md`'s Dispositions and every §13 parked row above stay open
work (or deliberate nevers), and future release work — a `.deb` rebuild with the final source,
version policy, CI — is not implemented by the close. Every phase file states its own prerequisites, non-goals, and a
bounded, testable gate. Cross-phase rules (`performance.md`, `security.md`, `dependencies.md`,
`decisions.md`, `architecture-and-layout.md`) remain authoritative in place and are *read*, never
copied, by the future phases.

---

## Post-P23 enhancement — categorised start menu & bottom-right clock — 2026-10-17
*(new content; not from the original document)*

**What happened.** After the roadmap closed, the owner directed one enhancement: a categorised
Start menu on the taskbar and the clock at the bottom-right, as the first pieces of the
Windows-95-style interaction model this desktop is evolving toward. This record **is** the
documented decision §11 P23 item C required ("a Start-style button requires a documented
decision, never drift"): P23's disposition stood exactly as written until this decision was
made deliberately, and it is amended here — not rewritten there — because `00`–`23` are records
of what each phase did.

**What shipped** (full detail in `CHANGELOG.md` "Post-P23" and README "Start menu & taskbar
clock (post-P23)"): `◆ start` leads the taskbar row at the bottom-left and opens a
`ModalScreen` menu grouped from `AppSpec.category` (the registry's existing metadata — display
names map the keys `tools`/`system` to Utilities/System; blank/unknown/future categories fold
into an "Other" fallback; registry order within buckets; one row per id). Choosing a row answers
a registry id launched through `DesktopContext.open_app` — §3's single door, so availability,
singleton refocus and error notification are existing behaviour. The clock moved from
`shell/panel.py` into a taskbar `ClockChip` painted by the one existing `nhsd-clock` interval
(`shell.show_clock` moves with it, still restart-only); `TaskbarHints` became the row's second
`1fr` child so the hint yields inside its box and the clock holds the right edge at the §7 floor
(measured 80/100/140 columns, five windows: button region ≥ the P23 two-button floor, every
chip inside the row).

**Rules the enhancement honoured.** No new dependency; no new settings key; no new interval
(`taskbar.py` still contains no `set_interval`); no new global chord (§14's confirmed decisions
own the keyboard — the menu is the mouse door, keyboard-navigable inside, `ctrl+p` stays the
keyboard launcher); no second focus system (Textual `OptionList` with disabled headers); no
arbitrary command execution and no discovered `.desktop` entries in the menu (§9's boundary —
those stay marked `system app` in the palette); §4's overlay rule (true modals are
`ModalScreen`s, strips stay normal flow, no dock); measured 8.2.8 fact recorded: `Screen.dismiss`
pops the *top* screen, so the menu never answers its own `ScreenSuspend` — a screen pushed above
it keeps it waiting underneath, the `NotificationHistoryScreen` convention.

**Explicitly NOT in scope, still unimplemented:** desktop tiles/icon persistence/drag-and-drop;
the run-style command dialog for selected utilities; anything else §13 parks. Future work may
build on the menu (`widgets/startmenu.py` takes registry data) but nothing here pretends at those
phases.

**Guards amended (not weakened).** `tests/test_architecture.py`'s P23 absence-pin is rewritten
as the new documented affordance set (the pin's *purpose* — the row is exactly the decided set —
carries over unchanged; the duplicate dead copy of that test left by the cleanup run was
removed); the modal-family list and the shell-only-import guard now name `StartMenuScreen`;
`tests/test_workspace.py::ClockTest` retargeted with the clock it tests; the P23 two-button-floor
test extended over the two new chips. Focused set 270 tests OK; full suite recorded in the CHANGELOG.

## Post-P23 enhancements — launch fix, strip layout, NHS IDE & word wrap — 2026-10-18/19
*(new content; not from the original document)*

**What happened.** Three follow-ons to the 2026-10-17 enhancement, in order: a user-reported
defect (selecting a Start-menu row closed the menu but launched nothing), the owner's two-strip
layout directive, and two feature requests (word wrap in the Editor; a lightweight IDE window).
All recorded here as they landed — each is an enhancement decision, not a new phase, and the
`00`–`23` records stand unchanged.

**1. The Start-menu row-click fix (2026-10-18).** Diagnosis: the keyboard route (Enter) launched
correctly through the whole chain `OptionList → OptionSelected → _answer → dismiss →
_start_menu_closed → run_worker → DesktopContext.open_app`, and the suite was green — but the
mouse row-click never reached the launch. `StartMenuScreen.on_click` (the background-dismiss
guard) hit-tested the bubbled `events.Click` against the `#start-box` region **in screen space**
using `event.x/y`, which `Screen._forward_event` had already offset to be **relative to the
`OptionList`** (`Message._bubble_to` posts the same event object up the DOM without re-offsetting;
only `screen_x/screen_y` stay absolute). Measured at 100×30: a click on row 1 arrives as `(2,1)`
while the box begins at `y=13`, so the guard read a row click as a background click and answered
`None` first; the menu's one-shot `_answer` then correctly swallowed the later real selection —
the dismissal was the silent failure. Fix: compare `event.screen_x, event.screen_y`
(`widgets/startmenu.py`). Regression pins added: `test_a_row_click_launches_the_same_as_enter`
(fails on the old code, passes on the new) and
`test_clicks_on_the_menu_chrome_are_inert_background_dismisses` (title/border/disabled-header
clicks neither dismiss nor launch; background still dismisses-clean); the Escape test now also
asserts nothing launched. Recorded 8.2.8 fact: the headless pilot forwards its synthetic mouse
events through `Screen._forward_event`, so hit-testing and the compositor's style meta (the
`OptionList` option id) are exactly the live path — the old docstring claim that headless clicks
carry no meta was false, and that false claim is why the door had no test. The docstring now
states the measured behaviour.

**2. The strip layout (2026-10-18).** Top bar = identity left, session hint line right; bottom
bar = Start left, window buttons in the stretch, `⏻ session` + `▲ n` + clock right —
notifications beside the clock as directed. Mechanically: `TaskbarHints` moved from
`shell/taskbar.py` to `shell/panel.py` as **`PanelHints`** (renamed honestly; surface unchanged:
`set_context`/`set_workspace`/`build_text`/`refresh_text`), `DesktopPanel` became a `Horizontal`
with constructor children `#panel-info` (auto) · `#panel-gap` (1fr) · `PanelHints` (auto), so the
line is flush right when it fits and clips **tail-first at the screen edge** when it does not —
the same yielding priority it had in the strip. The taskbar row lost the hint and gained nothing:
`#window-buttons` is again its only `1fr` child, the fixed right-hand cluster claims ~26 cells,
and with the two-button floor the whole row fits ~39+28 of the §7 80 columns (measured with five
windows: 43 cells for the buttons area at 80, 63 at 100, 103 at 140, 163 at 200; clock flush
right; tray immediately left of it; one row, no wrap). `WorkspaceScreen` speaks the hint line
through `DesktopPanel` now (two call sites), and `ClockChip`/`nhsd-clock` are untouched — no new
timer, no new interval. Guards: `tests/test_architecture.py`'s affordance pin rewritten to the
new taskbar set **and extended to pin the panel's** `[info, gap, hints]`; the floor/geometry
tests in `tests/test_startmenu.py`, `tests/test_wm.py`, `tests/test_workspace.py`,
`tests/test_session.py` and `tests/test_tiling.py` retargeted with the hint line (their facts —
config source, `ws n/m`, "no `tiled` word", the two-button floor — unchanged), and the P20
history docstrings now say which row they measured when.

**3. NHS IDE & Editor word wrap (2026-10-19).** `apps/ide/` adds the registry's tenth app,
`ide` / **"NHS IDE"**, `category="tools"` — two places, nothing else (§3). Its window: a
two-row `#ide-bar` (title + `New`/`Open`/`Save`/`Close` as Textual `Button`s, restyled as
house-flat one-row chips because the stock button needs three rows and its `min-width: 16`
clipped the last chip off a 64-cell frame — measured), over a `Horizontal` of native
`DirectoryTree` (rooted at the `FileService` boundary, 26 cells) + native `TextArea` with its
status line. Open is the tree (`FileSelected` → read worker); Save/`Save as` run through
`save_document` (atomic, §9-confined); New asks the name to save under after the keep/discard
question; Close is the single `close_requested()` door the workspace already consults, dirty
buffer included; language is the suffix table stored on `TextArea.language` — a **declaration**,
not tree-sitter (§10: the two declared dependencies stand; nothing was vendored or fetched).
No LSP, no terminal, no project model. The feed counts the `Changed` messages its own
`load_text`/`insert` calls post, so loads/clears never read as user edits — the §11 P6 queue race
closed by counting rather than by hoping in pump ordering. Editor word wrap: `f2` on the Editor
(bound at neither layer — the `TextArea` owns f5/f6/f7 — so it bubbles), flipping Textual's own
`soft_wrap` reactive; the adapter's height cache invalidates with the wrap, the status carries a
`· wrap` marker, and the flip never dirties. New tests: `tests/test_ide.py` (13: suffix table
pure; live desktop — registry/Utilities membership, tree-open clean + language, refused read
reported, save through the service, unnamed-save prompt, New clean-and-named, the close chip's
three answers with bytes-on-disk for Save-then-close, and bar/pane/button regions at the 80×24
floor) and `tests/test_editor.py::test_f2_toggles_word_wrap_without_dirtying`.

**Rules all three honoured.** No new dependency, settings key, interval, signal, session field,
execution seam or privilege surface; no new global chords (§14 — the IDE has no key of its own,
the palette and Start menu are its doors); no second inventory, no second focus system, no second
wrapping or file-read machinery; §4's overlay rule and §1's post-up-only movement unchanged.

**Explicitly NOT in scope, still unimplemented:** LSP/diagnostics/formatting/terminal-in-editor
for the IDE; multi-file buffers or splits in the Editor (the IDE is the multi-file story);
project/workspaces in the IDE tree beyond the boundary root; desktop tiles and the run-style
command dialog (the 2026-10-17 record's deferrals stand).
