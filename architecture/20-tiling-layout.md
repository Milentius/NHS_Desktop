# P20 — Tiling layout mode *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** §13 "Tiling layout mode (auto-arrange windows, splits, ratio adjust) — natural
next step *after* free floating works, and only then, because tiling changes the geometry model
everywhere." Free-floating works since P1 and survived P7's workspace amendments — §13's stated
precondition is met.

## Objective

Add tiling as a **second layout mode per workspace**, fitting the existing geometry model rather
than redesigning it: `WindowRecord` stays the single truth of geometry, `WindowManager` stays the
only placer.

## Scope

- `layout: floating | tiled` per workspace on `WindowManager` (it already owns per-workspace sets,
  §4); a binding to toggle, plus tile ops (master/stack ratio ±, cycle swap, shrink/expand) with
  classic-wire keys proven on the pty (P6/P7 rule).
- One documented arrangement (master/stack **or** uniform grid — pick, implement, record; no
  per-monitor-per-area framework). New windows insert by a stated rule; tiled geometry is computed
  **pure-function style in `wm/geometry.py`** alongside clamp/cascade, table-tested terminal-free.
- Tiling only arranges the *visible* set: off-workspace and minimised windows keep P7's
  `display:none` mechanism and are skipped; z-order bookkeeping stays `_stack`-based (P7 §4
  amendment respected — the DOM never gets reorganized around hidden windows).
- Switching tiled→floating restores each window's previous `normal` geometry via the same cache
  pattern maximise already uses (§4).
- Session file records layout state per workspace through §6/P7's version rules (a session
  without the field still boots; forward-compat like P7's `version` handling).

## Components / files likely involved

`wm/geometry.py` (placement functions), `wm/manager.py` (mode + reflow on open/close/focus/
minimise/workspace switch/resize), `wm/record.py` (layout state fields), `shell/workspace.py`
(keys), `settings.py` (`layout` default), `services/session.py` (version bump), `tests/`.

## Prerequisites

P1 (`01-window-manager.md` — the whole geometry contract), P7
(`07-lifecycle-workspaces-session-terminal.md` — visibility ≠ unmount, session forward-compat,
priority chords). Nothing else.

## Explicit non-goals

- No gap/border/animation cosmetics (§13 compositor effects parked), no autotiling rules engine,
  no per-app layout pinning beyond `AppSpec.workspace`'s existing pin, no cross-workspace groups.
- **No redesign of the geometry system** — §14 consequence #3 applies: defaults exist relative to
  the 80×24 floor; tiling must express itself *through* `WindowRecord`, never around it. If a
  sub-feature needs `WindowRecord` restructured, it dies in this phase's non-goals, not in code.
- No mouse-drag tiling gestures (keyboard-first per §7's mouse-optional rule; mouse may follow
  later as pure convenience).

## Acceptance gate

1. Geometry algebra (pure, terminal-free): N tiled windows cover the layer **without overlap or
  out-of-bounds** at sizes 80×24 → 200×60 for the supported shapes; ratio ops preserve the
  invariants and the floor; 0 and 1 window cases defined.
2. Behaviour: open/close/minimise/maximise/restore under tiling keeps invariants; switching back
  to floating restores every prior geometry exactly (recorded-then-asserted, not eyeballed).
3. Resize storm (dragging the terminal through sizes, the P1 gate's own scenario) re-tiles on the
  existing threshold-gated `Resize` path — no per-event thrash, p95 unaffected.
4. Session round-trip: layout survives restart; a hand-written pre-P20 session file boots with a
  warning-free default (P7's garbage-boot tests extended).
5. **All pre-existing WM/workspace tests pass unmodified in floating mode** — the tiling phase may
  not change the free-floating contract; dependencies unchanged.

## Testing / validation expectations

Table-driven placement tests first (they're pure), then the pty block: tile 5 windows, run the
whole key map, switch back, assert records; the §7 question ("terminal still comes back") re-asked
at the end as always.

## Read before implementing

`01-window-manager.md` (whole file), `07-lifecycle-workspaces-session-terminal.md` (P7 §4
amendments + session versioning), `performance.md` (§8 relayout costs are named bottleneck #3),
`decisions.md` (confirmed geometry consequences).

## Relationship to other phases

Deliberately late: it's the change most likely to collide with everything P1–P7 proved about the
WM, so it lands after the additive phases and before only i18n/packaging/sweep. Independent of
the terminal project; P23's scenario includes a tiled run.
