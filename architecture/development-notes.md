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
"let the desktop see the machine" and does not open the plugin door. P17+ remain plans.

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
| P17 | `17-package-management-app.md` | apt/dpkg read view + print-the-command actions |
| P18 | `18-editor-search-replace.md` | Editor find/replace + go-to-line (single buffer) |
| P19 | `19-widget-dashboard.md` | `widgets/metric.py` earned + dashboard composition |
| P20 | `20-tiling-layout.md` | Per-workspace tiling mode beside free-floating |
| P21 | `21-i18n-plumbing.md` | gettext extraction plumbing, zero behaviour change |
| P22 | `22-debian-packaging-system-config.md` | `.deb` + system drop-in + close the `/etc` decision |
| P23 | `23-integration-hardening-sweep.md` | Whole-desktop scenario, soak, budget + docs audit |

**Total: 16 future phases (P8–P23).** Every phase file states its own prerequisites, non-goals, and a
bounded, testable gate. Cross-phase rules (`performance.md`, `security.md`, `dependencies.md`,
`decisions.md`, `architecture-and-layout.md`) remain authoritative in place and are *read*, never
copied, by the future phases.
