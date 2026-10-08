# P23 — Integration hardening & whole-desktop sweep *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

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
