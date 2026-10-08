# P17 — Package-management app *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** §11 P8 item "package-manager app (note `python-apt` is already installed on this
box)"; §10 D on `python-apt`: "Interesting for a future package-manager app (P8), **not a
dependency we can assume elsewhere**." §13 "package management" (postponed list).

## Objective

A read-mostly view of what's installed/upgradable on this Debian box and a safe way to act on
it — using the **apt CLI through the launcher**, not `python-apt`, keeping the two-package stack
intact and the app portable.

## Scope

- `apps/packages` (≤3 files): installed list, upgradable list, and package search/detail, fed by
  `apt`/`apt-cache`/`dpkg-query` invocations through `LauncherService`'s **batch/capture path**
  (P2's machinery), parsed as **untrusted output** (§9: strip control chars, render escaped).
- Operations are the same honest class as P8's power actions: install/upgrade/remove compose an
  argv, require the naming confirmation dialog, and **only ever run at user privilege** — on
  refusal (`apt` needs root) the app prints the exact `sudo apt …` command (and copies it via
  P9's clipboard if wired). The app never elevates, never prompts for a password (§9).
- `apt`'s JSON-ish/plain output formats pinned to what this Debian (trixie) `apt` emits, with
  parsing kept in the service layer so it's testable without widgets.
- Optional "peek": a long-running `apt` job (none in this app's scope — it *prints* the command
  instead) stays out so the one-program-at-a-time discipline is never bent (§7).

## Components / files likely involved

`apps/packages/__init__.py` + `view.py` (+ one max), `services/` extension or a small
`services/apt.py` (decided in-phase; §2's rules), `apps/registry.py` line, `tests/`.

## Prerequisites

P2 (§5 launcher/capture path), P3 (registry), P8 (`08-session-survival-and-power.md`'s
naming-confirmation + print-the-command pattern), P9 (`09-clipboard.md`) for the copy nicety.

## Explicit non-goals

- **No `python-apt` import** — §10: present on the box but *not declared, not assumed*. The CLI
  boundary also keeps the two-package rule and the §9 argv discipline provable by the same tests.
- No repository/pinning management UI, no upgrade-automation/daemon, no actual privileged
  transaction driving (that stays "run this yourself"), no dependency-graph visualization.
- No new dependency. If the phase ever finds it *needs* `python-apt`, that is §10's documentary
  trigger to decide, not an accident.

## Acceptance gate

1. Headless: parsed outputs of recorded `apt list` / `apt-cache show` fixtures (including control
   characters, non-UTF-8, and a huge package count) produce bounded, escaped views — no markup
   injection, no crash on garbage (§9 sanitisation at the source, like P2's Launch fields).
2. A search over the fixture package set is bounded/paged and does **not** block the loop
   (subprocess runs off-loop; p95 control test as in P2).
3. Install/upgrade/remove paths prove: argv only, naming confirmation required, privilege failure
   → exact command surfaced as a notification (never a silent swallow); a dry-run harness verifies
   the argv.
4. The app installs via the P3 registry (two-place rule holds); dependencies unchanged;
   cross-phase question (terminal comes back clean) re-verified in a pty spot run.

## Testing / validation expectations

Recorded fixture outputs from real `apt` on this box; a test that an empty/absent `apt` degrades
honestly; escaped-render assertions mirroring P2's hostname/prompt tests.

## Read before implementing

`02-services-and-first-apps.md` (§5 + P2 addendum: capture path, untrusted text handling),
`08-session-survival-and-power.md` (confirmation + print-command pattern), `security.md` (§9),
`dependencies.md` (§10 D/E).

## Relationship to other phases

Follows P8/P9 patterns rather than inventing new ones; independent of the terminal project and of
P14/P15. A natural late addition; no later phase depends on it.
