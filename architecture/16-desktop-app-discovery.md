# P16 — `.desktop` application discovery *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** §11 P8 item "app-manifest discovery from `.desktop` files (a *real* compatibility
win on Linux — parse them with stdlib rather than adding a dep)". This is the honest,
data-driven form of the §13 "third-party apps / plugin system" item: it surfaces *installed*
Linux apps without an entry-point API (which stays parked).

## Objective

Let the desktop see the machine: enumerate the system's `.desktop` entries as launchable items
with stdlib parsing, so the launcher/palette reflects real installed applications.

## Scope

- `services/applications.py`: discover `*.desktop` under `XDG_DATA_DIRS` +
  `~/.local/share/applications`; parse a documented subset of keys — `Name`, `Exec`, `TryExec`,
  `Icon`, `Categories`, `Terminal`, `NoDisplay`/`Hidden` — with a tolerant stdlib reader
  (`configparser`-ish, `.desktop`-aware), **never** raising on a malformed file (§6/§9 degrade rule).
- Resolve the `Exec` field codes (`%f %U %u` …) into a **argv list** at launch time via
  `LauncherService` (§9: never `shell=True`, never interpolated `-c`); honour `TryExec` existence
  and skip `NoDisplay`/`Hidden`.
- Surface discovered apps as an *additional* palette provider (the P3 registry is the sole source
  for **first-party** apps; discovered entries are runtime data, `app_id = None` like launched
  commands, §3) — one `textual.command.Provider` for "Applications", kept visibly separate from
  the app registry (the §3/§9 "separate from app entries" spirit).
- Icons map to a glyph only (no image decoding — §10 refuses pillow).

## Components / files likely involved

`services/applications.py`, `apps/registry.py` (palette provider wiring), `shell/context.py`
(`open_external`/launch route), `util/` if a small `Exec`-parser is genuinely shared, `tests/`.

## Prerequisites

P3 (`03-app-registry-launcher.md`), P2 (§5 launcher), `security.md` (§9 argv + untrusted-text
rules — `.desktop` content is untrusted input per §9's "never auto-execute anything that arrived
as data" only in the sense that it must be *parsed*, not evaluated; the Exec is run only on an
explicit user launch).

## Explicit non-goals

- **Not** the §13 "plugin system with entry points / third-party apps / app store" — discovered
  `.desktop` apps are external programs, not nhsd plugins; the registry stays the plugin system
  for first-party code. That larger item remains parked (see `development-notes.md`).
- No `.desktop` **writing/installing**, no icon rendering, no MIME/file-association engine beyond
  what a launch needs, no menu hierarchy UI.
- No launching as another user / no privilege; `Terminal=true` routes to the terminal window,
  nothing exotic.

## Acceptance gate

1. Parsing a fixture directory (valid, unknown keys, broken quoting, missing `Exec`, a field-code
   storm, `Hidden=true`) yields correct launches, skips the rest, and **raises nothing** — a bad
   file degrades to a warning, never a crash or a silent desktop absence.
2. `Exec` → argv is proven by a test asserting the exact argv list reaching the launcher (no
   `shell=True`, no string interpolation; the standing `test_architecture` exec-safety test passes).
3. Discovered apps appear in the palette under their own provider and are clearly distinguishable
   from first-party apps; first-party registry tests are unchanged and still green.
4. A real-pty spot run lists this machine's actual apps and launches one to a capture/terminal
   window cleanly; dependencies unchanged.

## Testing / validation expectations

Fixture `.desktop` files; a fuzz-ish malformed-file case; an argv-equality assertion; the
"never brick the only UI" control (drop a garbage file in and boot).

## Read before implementing

`03-app-registry-launcher.md` (§3 registry/palette, launched-command treatment),
`02-services-and-first-apps.md` (§5 launcher), `security.md` (§9), `dependencies.md` (§10
stdlib-first; no freedesktop lib).

## Relationship to other phases

Natural sibling of P15 (both read system state) and a prerequisite-feeling but *not* hard
dependency of P17 (the apt app can point at "launch this tool" once discovered apps exist). Runs
independently of the terminal project.
