# P19 — Widget/dashboard framework *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** §11 P8 item "widget/dashboard framework"; §2's standing note that
`widgets/metric.py` was *not built in P2* because "a second consumer decides if this file
exists" — **this phase is that second consumer**, which is §2's own rule granting existence.
§13's "compositor-like effects" stays parked: the framework ships without cosmetics.

## Objective

Promote the one-off metric presentation into a genuinely reusable widget set, and compose a
dashboard app from it — proving the "widgets" idea with the data services already provide, and
adding no new data sources.

## Scope

- `widgets/metric.py`: extract the sparkline/digits presentation from
  `apps/system/view.py` into a reusable widget (the §2 condition: two real consumers —
  `apps/system` and the dashboard — or the file does not exist; both are in this phase).
- `apps/dashboard` (or a mode of `apps/system`, decided in-phase; ≤3 files): a composed view of
  cpu / load / memory / disk / uptime / network tiles, fed **only** from `SystemService`'s
  existing cached snapshots and signals — no new polling, no new subprocesses, no new service.
- Tiles are declarative (a small list of (name, source-key) entries), not a scripting surface —
  data-driven layout, no widget-plugin API (§13 keeps that parked; §1 rejects the framework-creep
  alternatives).
- The dashboard obeys §4 geometry (min sizes, clamping) and the §8 update-interval table (same
  source cadences; sparkline ring buffers stay fixed-size).

## Components / files likely involved

`widgets/metric.py` (finally earned), `apps/dashboard/*` or `apps/system/view.py` restructure,
`apps/registry.py` line, `tests/`.

## Prerequisites

P1 (geometry), P2 (`02-services-and-first-apps.md`: `SystemService` snapshots + signals +
Sparkline), P13 (its notification count is a natural tile *later*, not a blocker), §8 rules.

## Explicit non-goals

- **No third-party/custom widgets, no entry points** — the tile list is compiled-in data; §13's
  plugin-system condition ("until a real third party exists") is unchanged and recorded.
- No transparency/animation/custom drawing beyond what `Sparkline`/`Digits` already do (§13
  compositor effects parked).
- No new metrics (no network daemon, no temperature probing) — presentation over P2's data only.
- No panel-resident widgets (panel stays one `set_interval`, §8); the dashboard is a window.

## Acceptance gate

1. `widgets/metric.py` has ≥2 consumers (architecture test enforces §2's rule, replacing the
   P2-era "not built" note with the earned one); `apps/system`'s existing tests pass unmodified
   through the refactor (behaviour-preserving extraction).
2. The dashboard renders at 80×24, clamps at min window sizes, and adds **no new interval or
   poll loop** (asserted — every tile reads the existing signals; diff-before-signal: an
   unchanged sample repainted nothing, P2's control-test style).
3. A long run (existing soak-style test) shows fixed ring-buffer sizes and no widget growth
   (§8 structural rule; the sparkline history bound is proven, not assumed).
4. Registry/boundary/dependency tests green; no new dependency; CHANGELOG line.

## Testing / validation expectations

Headless render/resize tests at both size pairs; the "no new interval" guard mirrors P13's
assertion style; refactor guarded by leaving P2's system tests untouched.

## Read before implementing

`02-services-and-first-apps.md` (§5 + P2 addendum — including the `metric.py` "not built" note it
supersedes), `architecture-and-layout.md` (§2 widget rules, §1 rejections), `performance.md` (§8).

## Relationship to other phases

Independent of the terminal project and of P14–P18. P23's integration sweep is where the
dashboard joins the whole-desktop scenario. Placed after the higher-value deferred features
because "nice desktop" ranks below "missing promised capability".
