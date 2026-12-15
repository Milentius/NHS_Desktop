# NHS Desktop (`nhsd`) — architecture documentation

This directory holds the project's architecture, split by topic and phase so that one coding
task can read a small, relevant slice instead of the ~1,900-line monolith.

**The original master document lives in this repo, at [`../architecture.md`](../architecture.md).**
It was committed at `b5781d6` (2026-12-02) and is byte-identical — sha256
`cd9db50098886604c8dd40ad58326e0f351a95e756c4972eabe67e06b40412b7` — to the one copy that survived
outside the tree, `~/projects/old_architecture.md`: 1,927 lines (`wc -l`; the file ends without a
trailing newline), last edited 2026-10-07. It is **FROZEN — a historical snapshot of the plan,
containing nothing after P7** (its §11 delivered notes stop at P7; the only post-P7 text in it is
the single unsplit "P8 — Post-core" roadmap bullet and the §13 list that predates the phase split) —
**not a living document**: nothing is appended to it and no phase record edits it. It is preserved
unchanged and is authoritative for the *original project intent and plan*; later rulings and
current-state corrections live in the map table at the end of this file. The files here are
authoritative for *what has actually been built* (history), *what is planned next* (future phases),
and *cross-phase rules*.

The path `~/projects/architecture.md` that this file used to name — and that twelve numbered phase
records (`08`–`12`, `16`–`18`, `20`–`23`) still name in their headers — **never existed under that
name**; those numbered mentions are frozen history, left exactly as written. The provenance audit is
recorded in `development-notes.md` (2026-12-03).

## Three kinds of document

1. **Completed phase records** — the numbered files `00`–`23`, frozen as one set: historical and
   immutable. `00`–`08` are the records the original roadmap already had (P0–P8; `08` joined on
   delivery, 2026-10-08, by the convention below), and `09`–`23` reached the same status as each
   phase delivered, so the whole numbered range is now a single frozen set of records. They
   document what was built, every acceptance gate that was passed, and the implementation
   discoveries (the §0 "implementation addendum" for each phase lives inside its phase file).
   **Never modify any of `00`–`23`.**
   Superseded-looking material in them is deliberately preserved development history — including
   the twelve `~/projects/architecture.md` path references, a location that never existed under
   that name (see the provenance note above).
2. **Future phase plans (P9+)** — `09`–`23`: proposals, created 2026-10-08 when the original
   roadmap's single "P8 — Post-core" bullet and the §13 postponed list were reorganised into
   smaller phases, each with one objective and a bounded gate. They are *plans, not records*:
   when a phase ships, its delivered-note and implementation addendum are appended **to that
   phase's own file** (the §11/§0 convention) — the file then becomes one of the frozen records
   `00`–`23`.
   The full original-item → new-phase mapping (including parked/never items, with reasons) is
   the reorganisation record in `development-notes.md`.
3. **Cross-phase authoritative topics** — `architecture-and-layout.md`, `performance.md`,
   `security.md`, `dependencies.md`, `future-expansion.md`, `decisions.md`: rules that apply to
   many phases stay here, verbatim from the original and authoritative *for intent* in place; where
   shipped reality has moved past a claim, the correction is recorded in the later-rulings table at
   the end of this file, never by editing the mirror. Phase files *read* them, never copy them.
   `decisions.md` (§14) is the stated authority when documents disagree;
   do not "resolve" contradictions elsewhere.

## How to work with this

- Implementing or continuing a future phase: read **that phase's file** (it names its own
  prerequisites and reading list), plus `development-notes.md`, plus the topic files it points
  to. Then verify the original text behind its `§` references at
  [`../architecture.md`](../architecture.md) — the frozen master, in this repo since `b5781d6` —
  if in doubt: the original wins on intent, the completed phase files win on implemented reality,
  and the later-rulings table below wins on what the shipped desktop does today.
- Do not treat the split/reorganisation as permission to reinterpret architectural decisions.
- Future work updates the relevant small file; do not rebuild a monolithic document, and do not
  edit the original or any of the frozen records `00`–`23`.

## Historical phase records (completed)

| File | Original sections | Covers |
|---|---|---|
| `00-foundation.md` | header, §0 (baseline, Textual 8.2.8 facts, `.venv`), §11 P0, §0 P0 addendum, §12 | P0: environment, minimum size, config/logging skeleton, first milestone |
| `01-window-manager.md` | §4, §11 P1, §0 P1 addendum | Window/panel architecture; P1 (WM) |
| `02-services-and-first-apps.md` | §5, §11 P2, §0 P2 addendum | Desktop services; P2 (system stats, launcher, notify, first apps) |
| `03-app-registry-launcher.md` | §3, §11 P3, §0 P3 addendum | Application architecture, AppSpec, registry, palette; P3 |
| `04-file-manager.md` | §11 P4, §0 P4 addendum | P4 file manager (fs rules live in the topic files) |
| `05-terminal-external-programs.md` | §11 P5, §0 P5 addendum | P5 terminal/external programs (5a suspend path) |
| `06-editor-settings-theme.md` | §6, §11 P6, §0 P6 addendum | Configuration & theming; P6 editor, settings, themes |
| `07-lifecycle-workspaces-session-terminal.md` | §7, §11 P7, §0 P7 addendum | SSH considerations; P7 lifecycle, workspaces, session, 5b-lite terminal |
| `08-session-survival-and-power.md` | §7 mitigations 1–2, §7 power actions, §11 old-P8-era items, §13 power management; §0 P8 addendum (appended on delivery 2026-10-08) | P8: `nhsd-tmux` survival wrapper, restart-desktop, loginctl/systemctl power actions — no elevation |

## Future phase plans (P9+)

*(P9–P15 are now **delivered** — each file carries its delivered-note and is now one of the frozen
records `00`–`23`; the **terminal project P10→P11→P12 is complete**, sixel and full-xterm still
parked; P13 closed the notification-tray and audit/capability gaps (DBus/daemon/toasts/tray-icons remain
parked, recorded in `13-notifications-tray-audit.md`); P14 completed the file manager's mutation
surface — copy, move with a recorded cross-device refusal, confirmed rename-collision, and
registry-driven open-with (the paste-into-directory clipboard model stays parked, recorded in
`14-file-operations-completion.md`); P15 shipped the global file-*path* index and the Search app
— bounded background walk, disposable SQLite cache, event-driven deltas, `textual.fuzzy` ranking
(content search/FTS is the recorded split, recorded in `15-global-search-index.md`). **P16 through P22 are
delivered too** (their records carry the delivered notes above), and **P23 — the terminal
phase of the roadmap — is delivered** (2026-10-13): the whole-desktop scenario passed at both required
`TERM`s, the bounded soak held every budget, the guard probes and interval audit are in its
record, and the reorganised P8+ roadmap is closed. Closing the roadmap delivers the *plan*, not
the deferrals: what P23 deferred by name (copy-from-history gesture, visual-bell flash, the
cosmetic `SUB_TITLE`/`label.lower()` wordings, rebuilding/releasing the `.deb` with the final P23
source, version policy and CI) and every §13 parked item remain unimplemented — recorded, with
reasons, in `23-integration-hardening-sweep.md`'s Dispositions and `future-expansion.md`.
P19 shipped `widgets/metric.py` with its two real consumers (System + the new Dashboard app)
and no new data source, interval or dependency — see `19-widget-dashboard.md` for what was
measured, including the `Digits` non-use and the tile-width limits. **P20 added the second layout
mode**: `layout: floating | tiled` per workspace on the window manager, a uniform grid placed by a
pure function in `wm/geometry.py` (in bounds, no overlap, the layer covered exactly, every cell at
§14's floor — and *refused, both numbers named, past `grid_capacity`*), six classic-wire
`Ctrl+Shift`+navigation chords proven on a real pty at both required `TERM`s, exact tiled→floating
restoration through a §4-style `WindowRecord.floating_geometry` cache, and a session `layouts` field
(`version` 2) a pre-P20 file still loads without a word — see `20-tiling-layout.md` for the capacity
argument that picked the grid over master/stack, the measured 0.08–0.36 ms/event re-tile against the
0.67–0.85 ms/event clamp it replaces, and the taskbar marker that was built, measured and removed.
**P22 made nhsd a Debian citizen**: `dpkg-buildpackage -us -uc -b` on the SBC produces
`nhsd_0.0.0_all.deb`, which ships the desktop as a self-contained `/opt/nhsd` interpreter prefix
carrying the §14-verified textual/rich pins (measured reason: trixie's `python3-textual` 2.1.2
crash-boots this desktop — the route comparison and the crash are recorded in
`22-debian-packaging-system-config.md`), plus `/usr/bin/nhsd`/`nhsd-tmux`, man pages, and the
root-owned site drop-in `/etc/xdg/nhsd/config.json` — §14's still-open `/etc` question, recorded
closed at the XDG-spec path. Multi-user stayed the documented layering (admin conffile + per-user
XDG roots + `--config`); no roles, RBAC, systemd unit or apt repo were invented, and the dev
`.venv` workflow is untouched.)*

**Post-P23 enhancements (new content, not roadmap phases).** After the close, the owner directed
the categorised start menu and the bottom-right taskbar clock (2026-10-17) — the documented
decision §11 P23 item C set as the condition for a Start-style button. It is recorded as a dated
appendix in `development-notes.md`, and its delivered detail lives in `CHANGELOG.md` /
`README.md` ("Start menu & taskbar clock (post-P23)"). No numbered phase file was invented for
it and no record `00`–`23` was rewritten.

**Correction (2026-12-03) to the last clause of that paragraph.** The two items it recorded as
"unimplemented and unphased" have both shipped; the wording above is the 2026-10-17 state, kept as
written, and this is the record of the change:

- **Desktop tiles — shipped, still unphased.** `widgets/tiles.py` (`Tile`, `DesktopTiles`,
  `tile_entries`) is mounted as the window layer's first child (`shell/workspace.py:77,359-364`),
  fed by registry data plus the folder shortcuts in `settings.py:116-148` (`TileShortcut`/
  `DEFAULT_TILE_SHORTCUTS`: Home, Downloads, Documents), and guarded by
  `tests/test_tiles.py`. It arrived in commit `1dfb80e` (2026-11-29) with no numbered phase file —
  a post-P23 enhancement, which is why no record names it.
- **The run-style command dialog — shipped since P3.** `ctrl+r` →
  `WorkspaceScreen.action_run_command` (`shell/workspace.py:214,1158-1163`) pushes the
  `PromptScreen` family (`widgets/dialog.py:30`) and hands the line to `LauncherService` as argv.
  `03-app-registry-launcher.md` (delivered 2026-10-05) records it, and §9 states the same shape
  ("P3 delivers this as `ctrl+r` + `PromptScreen` rather than a palette entry", `security.md`).

| # | File | Objective | Prerequisites |
|---|---|---|---|
| P9 | `09-clipboard.md` | OSC 52 clipboard copy/paste integration | P4, P6 |
| P10 | `10-terminal-screen-model.md` | VT100-subset screen model + parser (pure library, no UI) — **delivered** | P0–P7 |
| P11 | `11-terminal-widget-integration.md` | Wire the model into `apps/terminal` over P7's pty machinery — **delivered** | P10 |
| P12 | `12-terminal-conformance-hardening.md` | xterm-ops subset, truecolour passthrough, child OSC 52, soak — **delivered** | P11, P9 |
| P13 | `13-notifications-tray-audit.md` | Notification history tray + capabilities/audit-panel closeout — **delivered** | P2–P7 |
| P14 | `14-file-operations-completion.md` | Copy / move / rename-collision / open-with (completes P4's non-scope) — **delivered** | P4, P6, P9 |
| P15 | `15-global-search-index.md` | Bounded background file-name index + search app (sqlite3, stdlib) — **delivered** | P3, P4, P14 |
| P16 | `16-desktop-app-discovery.md` | `.desktop` application-manifest discovery, stdlib parse — **delivered** | P2, P3 |
| P17 | `17-package-management-app.md` | Read-mostly apt/dpkg view; compose-only actions, never elevate — **delivered** | P2, P3, P8, P9 |
| P18 | `18-editor-search-replace.md` | Editor find/replace + go-to-line (single buffer; no regex — recorded) — **delivered** | P6 |
| P19 | `19-widget-dashboard.md` | `widgets/metric.py` earned by its second consumer + dashboard — **delivered** | P1, P2 |
| P20 | `20-tiling-layout.md` | Per-workspace tiling mode beside free-floating (geometry model untouched) — **delivered** | P1, P7 |
| P21 | `21-i18n-plumbing.md` | gettext extraction plumbing only — zero behaviour change — **delivered** | P13–P20 |
| P22 | `22-debian-packaging-system-config.md` | `.deb` + system drop-in exercised; closes §14's `/etc` open item — **delivered** | P0, P8–P21 |
| P23 | `23-integration-hardening-sweep.md` | Whole-desktop scripted scenario, soak, budget/guard/doc audit — **delivered** | all green |

Terminal project note: **P10→P11→P12 must run in order** (they are the original §11-P5 "5b",
§13's "own multi-session project", split for natural stopping points). All other numbering is
recommended order; phases may be reordered when their prerequisites are met.

## Cross-phase authoritative topics

| File | Original section | Contents |
|---|---|---|
| `architecture-and-layout.md` | §1, §2 | Layers, subsystems, communication rules, directory structure, CLI, version control |
| `performance.md` | §8 | Event-loop blocking rules, workers, polling/event-driven, update intervals, structural limits |
| `security.md` | §9 | Subprocess, untrusted input, confinement, trash, config, logging rules |
| `dependencies.md` | §10 | Two-package policy, stdlib list, refused deps, future trigger list |
| `future-expansion.md` | §13 | Postponed-work list and anti-goals (the new phases reorganise *from* it; the original text stays) |
| `decisions.md` | §14 | Authoritative decision table, confirmed follow-ups, still-open item (the `/etc` open item is **recorded closed by `22-debian-packaging-system-config.md`** — the verbatim mirror in `decisions.md` stays as the original wrote it, per the split-file rule) |
| `development-notes.md` | §11 intro/P8/cross-phase, trailer | Roadmap gates, cross-phase dev rules, document status — **plus** the 2026-10-08 P8+ reorganisation record and full original→new mapping |
| `versioning.md` | — (**new 2026-12-02, not a split of the original**) | Release scheme: main/testing channels, the single declared source + guard tests, the tilde pre-release naming rule (dpkg-verified), the no-release-tooling decision |
| `future-improvements.md` | — (**new 2026-12-03, not a split of the original**) | The post-release successor to §13's postponed list: owner-discussed apps/features and verified known debt (2026-12-03), all **PROPOSED**, with needs-owner-input flags; *references* `future-expansion.md`, never edits it |
| `installer-plan.md` | — (**new 2026-12-04, not a split of the original**) | **PLAN, not a phase record:** the offline `install.sh` — approved decisions (prefix layout, venv + `zipfile` offline closure, `-P -E` launcher, upgrade/refusal discipline) with owner amendments of 2026-12-04; chunks C1–C4 delivered, C5–C7 specified for a future session |

## `§n` reference map

Files cite the *original* section numbers (of the frozen master, in-repo at
[`../architecture.md`](../architecture.md) — see the provenance note at the top of this file); they
resolve here:

- §0 baseline / `.venv` → `00-foundation.md`. **§0 "implementation addendum" (P0–P8) → the
  corresponding historical phase file** (e.g. "§0 P4 addendum" is in `04-file-manager.md`;
  P8's is in `08-session-survival-and-power.md`, appended on delivery).
- §1, §2 → `architecture-and-layout.md` · §3 → `03-app-registry-launcher.md`
- §4 → `01-window-manager.md` · §5 → `02-services-and-first-apps.md`
- §6 → `06-editor-settings-theme.md` · §7 → `07-lifecycle-workspaces-session-terminal.md`
  (the §7 mitigation-1 wrapper itself, restart and power verbs shipped in `08-…` on 2026-10-08)
- §8 → `performance.md` · §9 → `security.md` · §10 → `dependencies.md`
- §11: intro, old P8, cross-phase → `development-notes.md`; **P0–P7 entries → their historical
  phase files**; *new* P8–P23 entries → the future phase files · §12 → `00-foundation.md`
- §13 → `future-expansion.md` · §14 → `decisions.md`

### Later rulings and current-state corrections

The topic mirrors' bodies are verbatim from the original and are **not** edited — the split-file
rule. This table is where a mirror claim that the shipped desktop or a later ruling has moved past
gets corrected instead. Citations are code at HEAD `d25086f` (v0.1.0) unless a phase file is named;
the `:nn` references are the mirror lines as they stand in this pass's edited files (each header grew
by two lines).

| Mirror file + section | The original claim (abridged) | Current reality | Code / record citation |
|---|---|---|---|
| `decisions.md` §14, Confirmed 2026-10-05 item 4 (:109) | "The palette has exactly one provider: `AppCommandProvider`" | **Two providers** since P16: `NhsdApp.COMMANDS` still holds exactly the one first-party provider, and `WorkspaceScreen.COMMANDS` adds the discovered `.desktop` entries at *screen* level — the "add the provider there" route §14 itself left open, taken at the screen rather than the app | `nhsd/app.py:31`; `nhsd/shell/workspace.py:164-168`; `nhsd/apps/registry.py:81,186`; `16-desktop-app-discovery.md` (delivered 2026-10-11); `tests/test_applications_palette.py` |
| `decisions.md` §14, "Still open" (:121-123) | `/etc/xdg/nhsd` vs `/etc/nhsd` — "decide in P8, not now" | **Closed at the XDG-spec path by P22**: the site layer ships as the root-owned dpkg conffile `/etc/xdg/nhsd/config.json`, proven on the installed package | `22-debian-packaging-system-config.md:169` (delivered 2026-10-13); `debian/rules:82` + `debian/config/site-defaults.json`; `development-notes.md:191-192`; `/etc/xdg/nhsd/config.json` on this box |
| `architecture-and-layout.md` §2 tree, `app.py` line (:74) | "`app.py` … ~150 lines max" | The guard is **≤190 lines**, raised in two documented steps (P8: 150→155, P9: →190); `app.py` is exactly **190** today | `tests/test_architecture.py:1012` (and the comment at :1006-1011); `wc -l nhsd/app.py` = 190 |
| `architecture-and-layout.md` §1, Subsystems table, Widgets row (:34) | "Reusable presentation pieces: `Window`, `TitleBar`, `Panel`, `StatusDot`, `MetricSparkline`" | `StatusDot` **never existed** — not in any commit of any `.py` file (`git log --all -S StatusDot -- '*.py'` is empty; the name lives only in this document and its master). The real names are `Window`/`TitleBar`/`CloseButton`/`WindowLayer`, `DesktopPanel`/`PanelHints`, `MetricSparkline`/`MetricTile`, `PromptScreen`/`ConfirmScreen`/`ChoiceScreen`, `StartMenuScreen`, `DesktopTiles`/`Tile`, `NotificationHistoryScreen`, `AiChatPanel`, `ProcessOutput` (`KeyHelpScreen` was in this list when the row was written and is **retired** by C4 R1, 2026-12-09 — see the `widgets/keyhelp.py` row below) | `nhsd/wm/window.py:40,52,72,114`; `nhsd/shell/panel.py:54,114`; `nhsd/widgets/{metric,dialog,startmenu,tiles,notifications,ai_chat,process}.py` |
| `architecture-and-layout.md` §2, Version control (:159) | "There is no git repo in this directory yet (verified)" | **The repo exists**: 15 commits (`bb5e75c` 2026-10-08 … `d25086f` 2026-12-02), `main` + `testing`, annotated tag `v0.1.0`, two remotes (`origin` GitHub, `gitea`), `.gitignore` committed and `.venv/` + `__pycache__/` excluded exactly as this section requires | `git log`/`git remote -v`/`git tag` in this checkout; `.gitignore` |
| `dependencies.md` §10 C, transitive list (:45-46) | "`Pygments` (arrives with Rich, so **editor syntax highlighting works today**)" | Pygments **is** installed (2.21.0, transitive, in `.venv` and in the packaged prefix), but nothing in `nhsd/` imports it and the **Editor has no syntax highlighting** — it is a plain `TextArea` and says so. Highlighting exists only in the **NHS IDE**, and there through **tree-sitter, not Rich/Pygments**, via the *optional* `syntax` extra | `nhsd/apps/editor/view.py:448`; `nhsd/apps/ide/editing.py:8-9`, `nhsd/apps/ide/view.py:15`; `pyproject.toml` `[project.optional-dependencies]` + `make venv-ide`; `debian/vendor-requirements.txt` (no grammar wheels) |
| `dependencies.md` §10 C, refused table (:52) | "`platformdirs` (currently in `~/.local`, **invisible to the venv**)" | **`platformdirs` is inside `.venv`** (4.12.2) — and inside the packaged `/opt/nhsd` — because Textual requires it. Unchanged, and still the point of the row: it is not a *declared* dependency and nhsd never imports it; the ban is machine-enforced and XDG resolution is still the stdlib resolver | `tests/test_architecture.py:26-39` (`FORBIDDEN_IMPORTS`, includes `platformdirs`); `nhsd/util/paths.py`; `.venv/bin/python -c "import platformdirs"` → 4.12.2 |
| `performance.md` §8, measurement tools (:54-55) | "…and Textual's devtools (`TEXTUAL_DEBUG`, `127.0.0.1:8081`) for frame time" | **Devtools is a dead end here**: `textual-dev` is not installed and 8.2.8 ships no `textual/devtools` package, so nothing ever listens on 8081 — no port-forward changes that. `TEXTUAL_DEBUG` itself still exists as a constant, with no consumer. `--debug` = verbose file logging + the shell marker, as §14 already ruled | `textual/constants.py:110` (env var); absent `textual/devtools/` and `textual_dev` in `.venv`; `decisions.md` §14 Confirmed 2026-10-03 item 7; README "Known limits" |
| `performance.md` §8, lazy-import advice (:53) | "keep `sys.path` imports lazy for apps not yet opened (Textual's `lazy` module exists — check its API before adopting)" | **Checked — and the advice is accurate, so nothing here is stale.** `textual/lazy.py` **exists** in 8.2.8 (141 lines, exporting `Lazy` at :10 and `Reveal` at :66) and is **unused by nhsd**: no module imports it; the deferred-loading the desktop does use is ordinary in-function imports. This row also closes the recon claim that `lazy.py` is *absent* from 8.2.8 — that claim is false and must not be re-raised | `.venv/lib/python3.13/site-packages/textual/lazy.py` (141 lines); `grep -rn "textual\.lazy" nhsd/` → zero hits; the pattern actually used: `nhsd/services/theme.py:201`, `nhsd/shell/workspace.py:1209`, `nhsd/__main__.py:116-117` |
| `future-expansion.md` §13, postponed list (:12-34) | "Hold these until the architecture is stable (post-P7)…" | **Several of these have shipped** — power management **P8**, OSC 52 clipboard **P9**, the terminal's own screen model/widget/conformance **P10→P12** (full xterm + sixel/kitty-image still parked), notification history tray **P13** (DBus/daemon/tray icons parked), global search index **P15** (as a file-*path* index; content FTS parked), `.desktop` discovery **P16**, package management **P17**, widget/dashboard framework **P19**, tiling layout **P20** (uniform grid; splits/ratio-adjust not), i18n extraction plumbing **P21** (no catalogues), Debian packaging **P22**. Still genuinely unimplemented: plugin entry points / third-party apps, multiple monitors, compositor effects, server/client split, clipboard manager, lock screen (out of scope by §14 decision 4, not deferred), async-IO/image/HTTP libraries | The phase files named (`08`–`22`), their delivered notes, and `23-integration-hardening-sweep.md`'s Dispositions; the P9+ table above |
| `security.md` §9, config rule (:58-59) | "Config must never store secrets; if a feature wants a token, that is the trigger for `keyring` (§10), not a `config.json` key" | `ai.api_key` is a reserved, **UNREAD** schema shape — §9-compliant because no secret is stored or sent: `services/ai.py` never reads it and builds no `Authorization` header, whatever the field holds; §9's keyring trigger arms when a phase first writes a real value | `nhsd/services/ai.py:20,283-284`; `nhsd/settings.py:342-354` (and `:723-748`, whose validator bounds the shape but is not a consumer — "Validation is *not* a consumer — the value is stored and never read in B1"); `docs/ai-integration.md` Phase B1 record |
| `06-editor-settings-theme.md` §0 P6 addendum (:229-235) vs `13-notifications-tray-audit.md` (:121-124) | P6: "`ctrl+b` is tmux's prefix (§7: the launch script wraps nhsd in tmux) — when adding a binding, ask what byte the terminal actually sends"; P13: "`ctrl+b` is collision-free — measured against the binding tables of `Input`, `TextArea`, `ListView` and the base `Screen` (none takes it)" | **The contradiction between the two records is resolved by owner ruling C2 R3 (2026-12-08): the chord is freed.** P13's measurement was about *widget* collisions and true as far as it went; P6's tmux-prefix objection is what the ruling honours — inside `nhsd-tmux` a stray `ctrl+b` is the prefix, not the tray. `show_notifications` keeps no global key: the taskbar `▲ n` chip stays the shipped door, and the palette entry is C3's work (deliberately not added in C2). | `nhsd/shell/actions.py` (GLOBAL_TAIL's R3 note; the chord is absent from `GLOBAL`), `tests/test_actions.py::C2_REMOVED` (the named 17-tuple delta), `tests/test_tray.py` (`open_tray` now posts the `TrayButton.Clicked` door; the too-small/stacking pins retargeted by name) |
| `decisions.md` §14 Confirmed 2026-10-03 item 1 (:71-77) — "the window manager is now exercised through `ctrl+a`/`ctrl+s`/`ctrl+f`/`ctrl+r`" (and the §11 P1/P2 app-key rulings it records) | The launch chords `ctrl+a` about, `ctrl+s` system, `ctrl+f` files, `ctrl+l` editor, `ctrl+g` settings, `ctrl+backslash` search, `ctrl+@` calculator are the confirmed keyboard | **Superseded for the keyboard by owner ruling C2 R1/R5 (2026-12-08), on the owner's own authority over §14's P1-era rulings**: the desktop's launch path is the palette (C3 expands it; the Start menu and tiles already carry the mouse half). All seven chords are freed (`AppSpec.key=""`, rails deleted) — `ctrl+t` terminal is the named exception and stays, `ctrl+r` stays the run door — and `ctrl+f` is re-homed **app-local**: a priority `find_prompt` reclaim on the Editor and the IDE (R5; `ctrl+/` kept as alias, no Files window opens from any global key any more). `test_architecture.py`'s bound+documented pin was retargeted to this set and asserts the freed chords ABSENT. | `nhsd/shell/actions.py` (`APP_RAILS`), `nhsd/apps/{about,system,files,search,editor,settings,calculator}/__init__.py` (`key=""`), `nhsd/apps/editor/view.py` + `nhsd/apps/ide/view.py` (the priority `ctrl+f`), `tests/test_actions.py::GoldenEqualityTest`, `tests/test_keymap.py::FindReclaimTest`, `tests/test_architecture.py::ConfirmedDecisionTest::test_p2_app_and_launcher_keys_are_bound`, README "Windows (P1)" keys table |
| `07-lifecycle-workspaces-session-terminal.md` §0 P7 addendum (:165-176) | "The workspace chord therefore ships twice: `alt+1..9` for capable clients and `ctrl+pageup`/`ctrl+pagedown` … for everyone else" | **Retired by owner ruling C2 R2 (2026-12-08): the alt-digit family is gone**, and with it the derivation's one grouping policy in `widgets/keyhelp.py` (the honest annotation is moot when the chord cannot arrive on NHSD's primary SSH wire at all — the addendum's own measurement). Workspace switching is `ctrl+pageup`/`ctrl+pagedown` (the priority classic-wire pair, unchanged) plus the taskbar `[n]` chips; `action_switch_workspace(n)` stays as the chips' mechanism, unbound. | `nhsd/shell/actions.py` (`GLOBAL_HEAD`), `nhsd/widgets/keyhelp.py` (no `_ALT_DIGIT` case), `tests/test_actions.py::C2_REMOVED` (the nine rows), `tests/test_wm.py::test_the_help_table_is_derived_from_the_real_bindings` (alt loop deleted by name; general + pair pins kept), `tests/test_terminal.py::test_workspace_bindings_are_on_the_screen` |
| `decisions.md` §14, Confirmed 2026-10-05 item 4 (:109-115) | "**The palette has exactly one provider: `AppCommandProvider`.** … the palette is the app launcher" (§9/§11-P3 carry the same reading: run-dialog, session menu and tray deliberately *not* palette entries) | **Amended by owner ruling C3 R1 (2026-12-08): the palette is the desktop's primary, context-aware action surface.** The app-launcher half is kept exactly as pinned — `NhsdApp.COMMANDS == {AppCommandProvider}` is unchanged (R8) and P16's screen-level `ApplicationsCommandProvider` stays — and `WorkspaceScreen.COMMANDS` grows the two C3 providers: `ShellActionProvider` (every desktop-wide door, derived from the `shell/actions.py` registry — window cycling/close, tiling six, workspace pair + numbered jumps, notifications (R6, the `ctrl+b`-freed door), help (R7, the existing `KeyHelpScreen`), run (R3, the existing `ctrl+r` door), quit (R3, routed through §7's one shutdown path and its existing veto) — rails excluded because the launcher already lists those apps) and `ContextActionProvider` (the focused window's own rows via the `palette_actions()` duck hook — Editor and IDE today). Discovery happens per palette-open; commands run *after* the palette closes, so targets are captured at discovery (window record id) and REFUSED with one bounded notification if that window closed (R2 — never "whatever is focused now"). All rows are doors, never irreversible acts (R3). The IDE's `ctrl+w` moved to the window close and `close_buffer` keeps chip + palette doors (R4, the row above §14's P1-era keyboard rulings it amends). Taxonomy (chunk scope E): apps keep glyph+title, shell rows `⌗ `, context rows `Window ▸ action`, discovered entries keep `system app · id`. | `nhsd/shell/palette.py` (both providers + the capture/refuse discipline), `nhsd/shell/workspace.py:WorkspaceScreen.COMMANDS`, `nhsd/shell/actions.py:run` (the one executor), `nhsd/apps/{editor,ide}/view.py` (`palette_actions()` hooks; the IDE `ctrl+w` reclaim), `tests/test_actions.py::ShellPaletteDriftTest` (+ the C3 IDE golden pair), `tests/test_palette.py` (floor-dead, closed-window refusal, bare-desktop, executor parity), `tests/test_applications_palette.py::ProviderRegistrationTest` (the screen-pin retarget) |
| `architecture-and-layout.md` §2 tree, `widgets/keyhelp.py` line (:117) | "`keyhelp.py` — overlay listing bindings" (and §14 Confirmed 2026-10-03's note that Textual's `HelpPanel` was "replaced with `widgets/keyhelp.py` in P1") | **Retired by owner ruling C4 R1 (2026-12-09); the file no longer exists.** Help is now the registered `help` **app** (`apps/help`, 2 files, category `system`, singleton) opened from the palette and by the desktop's `?` chord — **same key, new destination**: the chord left `GLOBAL_TAIL`'s `show_key_help` row and became the `open_app('help')` rail in `APP_RAILS` (§3's two places, the app's half being `AppSpec(key="question_mark")` — canonical spelling, because `Binding("?").key` stays `"?"` while the driver sends `question_mark`). The *derivation* did not disappear with the modal (R3): `KEY_HELP`/`_EXTRA_HELP`/`display` moved into `shell/actions.py` as `table()`/`EXTRA_HELP`/`chord_display()`, the classes whose `BINDINGS` are read being handed in by the caller so the module stays import-pure and the guarded arrow's allowed set is unchanged. Six tabs (Desktop default / This window / Apps / Terminal / Remap / Mouse), every line derived from `GLOBAL`, `registry.APPS`, the terminal surface's own tables and `keys.map` — no second hand-maintained key list. The app-local `?` overlays of Files, Search and Packages are **kept** (R2) and are documented by the "This window" tab; the palette's `⌗ Help` shell row became the `? Help` app row, because rails are the launcher's exclusion (C3 R8), so the door survives and the duplicate goes; palette Quit stays q-parity (R4) and the sheet says so. The eight generated tail rows shifted one index when the rail took the splice slot — fields byte-identical, order otherwise intact, accepted by the owner and enumerated row by row. | `nhsd/shell/actions.py:135-154` (the rail), `:265-386` (`EXTRA_HELP`, `KEY_DISPLAY`, `chord_display`, `binding_lines`, `table`, `extra_lines`), `nhsd/apps/help/__init__.py:49-64` + `nhsd/apps/help/view.py:1-648` (the 2-file app), `nhsd/apps/registry.py:26,72-79`, `nhsd/shell/workspace.py:69-72,185-193` (the import note and the generated-rails note) and `:1177-1185` (where `action_show_key_help` sat — deleted; the file's next method is now `action_show_notifications`), `nhsd/shell/panel.py:55-61` (the corrected `ctrl+p apps+actions` hint, ruling E); deleted: `nhsd/widgets/keyhelp.py` (140 lines); `tests/test_actions.py:478` (`GoldenEvolutionC4Test`: the C4 pair, the named delta, the exhaustive tail-shift enumeration), `tests/test_wm.py:1353` (`HelpAppTest`: documented⇔bound + derived-table guards retargeted, overlay tests → window tests), `tests/test_wm.py:1492` (`PanelHintTest`: the reused menu-hint pin on the panel line), `tests/test_architecture.py:902,919,953,1306` (`_all_bindings`, the maximise pin via the table's keyless §14 row + "help is not a modal", the documented-set pin, the modal-family pin), `tests/test_tiling.py:913,947` (`HelpView` in the claimant list, `table()`), `tests/test_registry.py:150,232` (two rails both directions; `help` in the audited geometry list), `tests/test_help.py` (36 tests, incl. the spine-patch drift guard and the import-order pin), `tests/test_calculator.py:383,495`, `tests/test_survival.py:620`, `tests/test_i18n.py:629,681` (retargeted); `docs/img/keyhelp.svg` + `README.md`'s key tables are C5's documentation landing — **landed 2026-12-09**: the README key tables were regenerated from `table()`/`registry.APPS`/`chord_display()`, stale `?`-overlay prose corrected, `keyhelp.svg` deleted and `help.svg` captured from the real app |
| `architecture-and-layout.md` §2 tree, `shell/`/`apps/`/`widgets/` rows (:69-74, :95-110, :111-123) | The tree's shell layer is `workspace.py`/`panel.py`/`taskbar.py`/`toosmall.py`/`context.py`; `apps/` ends at `settings/` (the phase dirs); `widgets/` carries `keyhelp.py` — "overlay listing bindings" (:117) | **Keybind/palette-rethink inventory (2026-12-09, C5) — the row C3/C4 deferred:** the spine `shell/actions.py` (the action registry, C1; the help derivation, C4), `shell/keymap.py` (the `keys.map` override validator, C2) and `shell/palette.py` (the `ShellActionProvider`/`ContextActionProvider` pair, C3) exist, the registered `apps/help/` subpackage exists (C4), and `widgets/keyhelp.py` does not (its retirement is the row above). The frozen mirror keeps its verbatim text per the split-file rule; files arriving beyond the original tree is §2's own rule ("files arrive when a phase needs them"), this row is its current-state inventory | C1 `78b6f72` (`shell/actions.py`), C2 `e831579` (`shell/keymap.py`), C3 `eb081d0` (`shell/palette.py`), C4 `a83d176` (`apps/help/` 2 files; `widgets/keyhelp.py` deleted); C0 `d184e8a` changed no inventory (menubar-only hotfix); `ls nhsd/shell nhsd/apps nhsd/widgets` on this tree |
| `architecture-and-layout.md` §2 tree, apps/services rows (:86-110) | "Start with this and no more. Files are created when a phase needs them" — the verbatim mirror's tree stops at P6's dirs and P2's services | **Current-state inventory (2026-12-13, BM1)**: `services/bashrc.py` (managed-block parser/planner/preview/backups — pure logic, zero process contact, the `spellcheck.py` pattern) and the thirteenth app `apps/bashrc/` (2 files, `registry.py` +1 line, category tools) joined the live tree through §3's two places. Both sit among the many §2-arrived files the frozen mirror predates (`apps/{ide,packages,search,dashboard,help,calculator}`, `services/{spellcheck,presets,ai,applications}.py` — the 2026-12-09 inventory row above carries the shell-side half); this row is the map update the split-file rule prescribes — the mirror body stays verbatim, corrections live here | `nhsd/services/bashrc.py`, `nhsd/apps/bashrc/{__init__,view}.py`, `nhsd/apps/registry.py:79-89`; `tests/test_bashrc.py` (56), `tests/test_bashrcview.py` (22, real-process `bash -n` through `LauncherService` only — §5's one-exec-door passed `test_architecture` untouched); `architecture/development-notes.md` 2026-12-13 BM1 entry; `CHANGELOG.md` BM1 |
| `services/bashrc.py` BM1 contract (block-comment sentence, `block_body()`; dev-notes 2026-12-13 wording "nhsd never deletes or rewrites lines it did not write") | The BM1 promise: nhsd touches ONLY its own hash-tagged MANAGED block; everything else was absolute-untouched. | **Evolved by owner ruling BM2-C/D (2026-12-14) to TWO-PARTY OWNERSHIP.** nhsd still owns only MANAGED blocks (hash as BM1 built — no grammar or hash change), and the user owns everything else, **but may DIRECT nhsd to edit their own lines**: comment/uncomment a whole-line selection, and insert the managed block before/after it. Every directed edit runs the FULL pipeline (explicit warning — including the uncomment ACTIVATES warning and the bash-last-wins later-PS1 warning — backup, `bash -n` on the candidate, unified-diff confirm; the diff-confirm is never skipped in either direction). The edited-block refusal gained a per-action **Overwrite** door (`o` in the dialog; never automatic, never remembered, no “don’t ask again”) that repairs a hand-broken block — and the door **cannot reach foreign blocks**: `NHSD TAKEOVER` interiors and the foreign `NHSD-*` marker family (the owner’s `# BEGIN NHSD-OWUI-ENV` block) are blacklisted from every BM2 feature, overwrite included, until a later chunk proves them working with their own backup/restore story. The in-file comment sentence was reworded to state the new promise; the hash migration is the hash’s own self-consistency — an existing BM1-era block still parses `intact` (pinned against a frozen old-text fixture), and the first post-BM2 Apply replaces it with a comments-only diff through the normal pipeline. **Mid-chunk owner re-review (2026-12-14) changed two bindings:** insert-before moved `ctrl+j`→`ctrl+f` because 0x0A is the line-feed byte (`keys.py` decodes it `ctrl+j`/`newline`; enter is 0x0D), so an LF-sends-Enter client must never fire an edit door — the repo’s own C2 keymap ruling had already refused ctrl+j on that family (`shell/keymap.py:_RULING_REFUSED`) — and reverse-direction pins landed with the move (run_test enter-cannot-fire-the-door app+modal, raw-CR negative on the wire, raw-0x06 arrival); the `f12` “desktop collision” flag proved a documentation phantom — the shell layer binds NO f-keys, every nhsd f-key is app-local resolved per focused tree — BM1’s wording is corrected and f12 stays as BashRC’s menu door (owner ruling BM2-1). Nothing else in the BM1 contract moved: never executed, never lossy, backup-first, atomic swap, every refusal byte-unchanged. | `nhsd/services/bashrc.py` (`block_body` reword + migration note, `foreign_spans`, `owned_region`, `plan_user_comment`, `plan_insert_block`, `force=` gates on `plan_apply`/`plan_remove`, `builder_template`, `ANSI_16`, `template_is_safe`, `REASON_*` +4 new tokens); `nhsd/apps/bashrc/view.py` (doors, warnings into the modal, `OverwriteScreen` flow); `architecture/development-notes.md` 2026-12-14 BM2 entry; `CHANGELOG.md` BM2; `tests/test_bashrc.py` (foreign/comment/insert/force classes), `tests/test_bashrcview.py` (per-action-overwrite, foreign-even-via-overwrite, activates-warning, whole-line-expansion, last-wins pins) |
| `architecture-and-layout.md` §2/§14-era posture (no repo-text ruling found — see reality) vs dev-notes 2026-12-06 (editor menu bar) | A prior ruling of “no app-local menu bar” was carried in early BM-era briefs, while the editor had already shipped one. **Search of the repo docs (2026-12-14, BM2 Phase 0) found NO such ruling recorded anywhere**: the only “no menu” text in the frozen records is P16’s “no menu hierarchy UI” (`16-desktop-app-discovery.md:65` — the system `.desktop` menu tree, untouched by this). | **Owner authorisation BM2 (2026-12-14): app-local menu bars are legitimate UI** (the editor’s `widgets/menubar.py` precedent generalises): the BashRC Manager window carries File/Edit/View rows under the titlebar, mouse-clickable, `f12` keyboard door (the editor’s measured wire byte, app-local — each window binds its own tree), every entry routing to an EXISTING action with its chord DERIVED from the live `BINDINGS` (the sheet cannot advertise a key the window does not answer), whole-or-absent chip collapse, and the same focus posture chunk F/2026-12-06 proved. **Desktop-level menu bars remain not-adopted** (the shell has panel/taskbar/palette, unchanged); no desktop key was touched. The ruling this row records is the authorisation itself; had a written prohibition existed, this would read “reversed” instead. | `nhsd/apps/bashrc/view.py` (`_menu_tables`, `action_toggle_menu_bar`, the one-executor `_run_menu_item` via `shell.actions.run`); `nhsd/widgets/menubar.py` (unmodified shared widget); `tests/test_bashrcview.py::test_the_menu_bar_items_are_existing_doors` (+ the chip/f12/enter pins); dev-notes 2026-12-14 BM2 entry |
| `architecture-and-layout.md` §2 tree, apps/services rows (:86-110), BM1 row above | The BM1 row recorded `apps/bashrc/` as “2 files”. | **Current-state inventory (2026-12-14, BM2)**: `apps/bashrc/` is now THREE files (§2’s cap used, not exceeded): `__init__.py` (SPEC, geometry re-audited to default (92, 28) / floor (80, 20) per ruling A), `view.py` (the redesigned window: menu bar, controls, read-only `TextArea` source view, presets, builder, full-width Output, fold ladder, live status/mouse line), `editflow.py` (dialog family: the review modal with warning lines, the `OverwriteScreen`, the refusal-sentence table — `view.py` re-exports the BM1 names so every old import path stays a door). The read-only source view is a plain Textual `TextArea` — NOT the editor app’s adapter (the no-app-imports guard `LayeringTest::test_no_app_imports_another_app` holds unchanged); selection semantics needed no widget subclass (8.2.8 measured: `read_only` keeps cursor/selection/`SelectionChanged`, document lines == `split("\n")`). BM1’s “2 files” sentence above stays as the history it was. | `nhsd/apps/bashrc/{__init__,view,editflow}.py`; `tests/test_registry.py` (both bashrc audit lines); `tests/test_bashrcview.py` (floor ladder, paint pins, budget, desync guard); dev-notes 2026-12-14 BM2 entry; `CHANGELOG.md` BM2 |
| `installer-plan.md` D7, never-touch list (:241-249) | "**never-touch list (enforced by what the script contains; grep-asserted by tests)** — … the user's `~/.config/nhsd`, `~/.local/state/nhsd`, `~/.cache/nhsd`, trash; …" (D5 adds "Never deleted, ever" for the same three, :191-192) | **Amended narrowly by owner ruling W-R3 (P2, 2026-12-10): the wizard step (`tools/wizard.py`, invoked by `install.sh`) MAY write `~/.local/state/nhsd/presets.json` — and only that file; the installer proper still NEVER touches the state root.** `install.sh` itself still writes nothing there — it only invokes a stdlib-`curses` program that cannot import `nhsd` (the desktop is not installed yet, which is the entire point of the wizard), and that program's one output is the P1 batch: overrides-only, atomic (`temp` + `os.replace`), directory 0700, file 0600, never `config.json`, never a silent clobber of a batch that is already there, and an explicit warning screen before `ai.enabled` can be armed. The step is optional end-to-end — `--defaults` skips it, a run without a terminal on both stdin and stdout prints `wizard skipped (non-interactive)`, and an abort, a sub-60x20 terminal or a crash each print one line and let the install proceed byte-for-byte as before; the uninstall path never reaches it. Everything else in D5/D7 stands as written, and the plan file itself (a living PLAN document, not one of the frozen records `00`–`23`) was deliberately left unedited: this row is the amendment, per the split-file rule. | `install.sh:474-486` (the hook — after D6/7's last refusal at :456, before the first staging write at :492), `:240-245` (`--defaults`), `:176-183` (usage); `tools/wizard.py` (NEW, 1040 lines); `architecture/development-notes.md` 2026-12-10 P2 entry; `tests/test_installer.py::WizardHookTest` (6: seam order, the state-root grep pin, both skip lines, `--defaults`, the live-pty abort, and live-pty crash containment) and `tests/test_wizard.py` (35, incl. the schema-mirror drift pin against `nhsd.settings.Config`) |
