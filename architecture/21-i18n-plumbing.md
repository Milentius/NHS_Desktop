# P21 — i18n extraction plumbing *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** §13 "i18n of the whole UI (`gettext` structure can be laid down cheaply early,
translations later — **do the extraction plumbing, not the 12 languages**)". §10 already lists
`gettext` and `locale` as aggressive-stdlib tools.

## Objective

Put the *mechanism* for translatable strings in place — markers, domain, lookup path — so a
translation can later be pure data with zero code change, and so an English user notices
**nothing at all**.

## Scope

- `util/i18n.py` (or equivalent small home): stdlib `gettext` helpers — `_()`, `ngettext()` —
  bound to the `nhsd` domain, resolved against locale dirs via §6's XDG rules (system
  `XDG_DATA_DIRS` share + user dir), with `gettext.NullTranslations` as the **default**, not an
  error state (no catalogues installed ⇒ identical behaviour).
- Mark strings at the defined surfaces only: binding descriptions and key-help, panel/taskbar
  labels, settings rows, dialog text, notification titles/severity names, about/dashboard labels.
  **Dynamic data is never marked** (paths, hostnames, argv — §9's escape-before-display order
  stays: translate templates, escape data).
- Extraction procedure **documented, not industrialised**: the recipe (stdlib `pygettext`-style
  run producing a `.pot`, and how a translator turns one `.po`→`.mo`) recorded in this file's
  delivered-note and the README — explicitly *no build system*, no Makefile contract change, no
  committed `.po` files beyond what a test fixture needs.
- Lazy domain init so startup import cost stays inside §8's shallow-import budget (measured).

## Components / files likely involved

`util/i18n.py`, mechanical wraps across `shell/`, `widgets/keyhelp.py`, `apps/settings/view.py`,
`apps/about/view.py`, `widgets/dialog.py`, the newer surfaces P13/P17/P19/P20 added, `tests/`.

## Prerequisites

Run **after the feature phases P13–P20** have settled their string surfaces — the original said
"cheaply early", but P8+ moved fast and re-marking churn is exactly what this ordering avoids;
the plumbing then covers a frozen string set once. (Ordering choice, recorded in the
roadmap-reorganisation mapping in `development-notes.md`.) No technical dependency on any
future phase otherwise.

## Explicit non-goals

- **No translations shipped. No language picker UI beyond respecting documented env vars**
  (`LANGUAGE`/`LC_MESSAGES` behaviour stated). Not 12 languages (§13 says so in words).
- No ICU, no RTL, no plural frameworks beyond `ngettext`, no per-app CSS/wallpaper (§13 parked).
- No new dependency, no codegen pipeline, no documentation build tooling.

## Acceptance gate

1. **Identity gate:** with no catalogues present the entire existing suite passes **unmodified**
   (a control test proves the NullTranslations path; any edited old test is a phase bug).
2. A test-built fixture `.mo` flips a marked subset (key-help, settings labels) — proves the
   end-to-end path; a grep-style architecture test proves no dynamic-data variable passes
   through `_()`.
3. Startup measured against the recorded P0-era import budget (within noise; §8); memory delta of
   domain load recorded.
4. Dependency/layering/architecture tests green; CHANGELOG line; README carries the translator
   recipe (docs only).

## Testing / validation expectations

`unittest` with temp locale dirs; the identity gate is the primary test; over-marking guard via
#2's negative check.

## Read before implementing

`future-expansion.md` (§13 wording verbatim), `dependencies.md` (§10: gettext is *the* stdlib
answer), `06-editor-settings-theme.md` (settings string surfaces), `performance.md` (§8 startup).

## Relationship to other phases

Near-last on purpose (string-set stability). P22's packaging can then ship the `.pot` artifact
with the package; nothing depends on this except hygiene.
