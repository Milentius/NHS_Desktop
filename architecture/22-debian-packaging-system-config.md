# P22 — Debian packaging & system/multi-user configuration *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** §11 P8 items "packaging (`deb`)" and "multi-user/role config"; §0 ("Debian
packaging conventions apply later"); §14 **Still open** — "`/etc/xdg/nhsd` vs `/etc/nhsd` for the
system drop-in … decide in P8, not now." Packaging *is* the moment that open decision becomes
real, so they share a phase.

## Objective

Make `nhsd` a first-class citizen of its Debian host: an installable `.deb`, and a system-layer
configuration story that is actually exercised rather than merely spec'd — and close the §14
open item with a recorded decision.

## Scope

- **`deb` packaging**: a `debian/` tree building a package that runs on Debian 13 — dependency
  handling decided honestly and *measured*: `textual==8.2.8`/`rich==15.0.0` are pip-pinned (§0/§14),
  Debian ships its own python3-textual status which the phase documents; the chosen route (Recommends
  vs vendored-bootstrap vs python3-textual dep) is recorded with the version-drift consequence
  spelled out, and §14's `.venv` decision for *development* is untouched either way.
- **System drop-in, exercised**: a shipped example `/etc/xdg/nhsd/config.json` (site defaults —
  panel toggles, workspace count, theme choice), precedence + "user wins" verified as a packaged
  behaviour, not just a unit test.
- **The open decision closes**: `/etc/xdg/nhsd` vs `/etc/nhsd` is decided **here** per §14's own
  instruction, with rationale (the resolver already implements the XDG-spec route, §6; a plain
  `/etc/nhsd` would need an explicit `XDG_CONFIG_DIRS` story). The decision is recorded in this
  file's delivered-note + CHANGELOG — `decisions.md` stays verbatim (it mirrors the original doc).
- **Multi-user/role configuration, de-risked**: interpret the old item strictly as §6's existing
  layering made real (admin layer + user layer + `--config` escape hatch) — documented admin
  workflow, per-user XDG roots already independent. **No invented role/RBAC system** (§1/§13
  anti-framework; single-user scope §9 unchanged). If a genuine role feature emerges later it
  re-proposes, it isn't smuggled in here.

## Components / files likely involved

`debian/` (new), `docs/` (admin/packaging notes), `util/paths.py` (drop-in path stays as spec'd —
change only if the recorded decision says so, with resolver tests updated), README, `tests/`
(a resolver test that drives `XDG_CONFIG_DIRS` against a fixture system dir already exists per P0
gate; extend for packaged paths).

## Prerequisites

P0 (`00-foundation.md`: resolver + layering + `--config` semantics), the feature set roughly
settled (P8–P21) so the package ships a complete app. i18n (P21) first if a `.pot` ships inside.

## Explicit non-goals

- No apt repository hosting infra, no PPA machinery, no CI pipeline (a build recipe, not a
  release-engineering project), no systemd unit installation (§13 power management stays out of
  *packaging* even though P8 offers in-app actions).
- No multi-tenancy, no file/permission separation beyond the XDG roots + 0600/0700 already
  mandated (§9). No Windows/macOS packaging (anti-goals).
- No changing the two-declared-dependency policy to make packaging convenient (§10's review rule
  applies to the control file too — deviations are the recorded decision, not an accident).

## Acceptance gate

1. `dpkg-buildpackage` (or equivalent documented command) produces a .deb **on this SBC**, which
   installs in a clean user and launches the same desktop (pty spot run); the dependency route's
   version behaviour is *measured and stated* (if Debian's textual ≠ 8.2.8, the gate documents
   exactly what runs and why that is acceptable or what the fallback is).
2. A packaged example drop-in demonstrably changes the defaults for a fresh user, and that user's
   own config wins — proven by tests using a faked `XDG_CONFIG_DIRS`, and once by a real install.
3. The §14 still-open item is **recorded closed** with its rationale in this file + CHANGELOG.
4. `--config` and venv-dev workflows unchanged and green (all old tests pass untouched); README
   and §6 tables reflect whatever the packaging decision was, *by pointer to this phase's record*
   (the original doc stays verbatim).

## Testing / validation expectations

Build-in-place on the SBC; lintian-style findings triaged but not glorified into a gate; the drop-in
precedence tests are the real regression protection for the resolver (`test_paths.py` extended).

## Read before implementing

`00-foundation.md` (§6 resolver rules, P0 gate), `dependencies.md` (§10 rule + §14 pins),
`decisions.md` (still-open item verbatim), `architecture-and-layout.md` (§2 version control — the
`debian/` additions must respect the no-dumping-ground and committed-artifacts rules).

## Relationship to other phases

After features, before the final sweep. P23 verifies the packaged build is what gets swept —
packaging without a following integration pass would leave the .deb and the .venv dev loop
diverging, which is exactly the drift §0 warns about.
