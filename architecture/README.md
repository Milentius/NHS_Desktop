# NHS Desktop (`nhsd`) — architecture documentation

This directory holds the project's architecture, split by topic and phase so that one coding
task can read a small, relevant slice instead of the ~1,900-line monolith.

**The original master document lives outside this repo, deliberately, at
`~/projects/architecture.md`.** It is preserved unchanged and is authoritative for the
*original project intent and plan*. The files here are authoritative for *what has actually
been built* (history), *what is planned next* (future phases), and *cross-phase rules*.

## Three kinds of document

1. **Completed phase records (P0–P8)** — `00`–`08`: historical, immutable. They document what
   was built, every acceptance gate that was passed, and the implementation discoveries (the
   §0 "implementation addendum" for each phase lives inside its phase file; `08` joined on
   delivery, 2026-10-08, by the convention below). **Never modify these files.**
   Superseded-looking material in them is deliberately preserved development history.
2. **Future phase plans (P9+)** — `09`–`23`: proposals, created 2026-10-08 when the original
   roadmap's single "P8 — Post-core" bullet and the §13 postponed list were reorganised into
   smaller phases, each with one objective and a bounded gate. They are *plans, not records*:
   when a phase ships, its delivered-note and implementation addendum are appended **to that
   phase's own file** (the §11/§0 convention) — the file then becomes a record like `00`–`07`.
   The full original-item → new-phase mapping (including parked/never items, with reasons) is
   the reorganisation record in `development-notes.md`.
3. **Cross-phase authoritative topics** — `architecture-and-layout.md`, `performance.md`,
   `security.md`, `dependencies.md`, `future-expansion.md`, `decisions.md`: rules that apply to
   many phases stay here, verbatim from the original, authoritative in place. Phase files *read*
   them, never copy them. `decisions.md` (§14) is the stated authority when documents disagree;
   do not "resolve" contradictions elsewhere.

## How to work with this

- Implementing or continuing a future phase: read **that phase's file** (it names its own
  prerequisites and reading list), plus `development-notes.md`, plus the topic files it points
  to. Then verify the original text behind its `§` references at
  `~/projects/architecture.md` if in doubt — the original wins on intent, the completed phase
  files win on implemented reality.
- Do not treat the split/reorganisation as permission to reinterpret architectural decisions.
- Future work updates the relevant small file; do not rebuild a monolithic document, and do not
  edit the original or the `00`–`07` records.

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

*(P9–P15 are now **delivered** — each file carries its delivered-note and is a record like `00`–`07`
below; the **terminal project P10→P11→P12 is complete**, sixel and full-xterm still parked; P13
closed the notification-tray and audit/capability gaps (DBus/daemon/toasts/tray-icons remain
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
it and no record `00`–`23` was rewritten; desktop tiles and the run-style command dialog the
direction mentions stay **unimplemented and unphased**.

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

Files cite the *original* section numbers (of `~/projects/architecture.md`); they resolve here:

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
