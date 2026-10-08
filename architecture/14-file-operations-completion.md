# P14 — File operations completion *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** §11 P4's own non-scope list — "no rename of a file onto an existing name; no
copy/move actions (only trash and rename)" — plus §11 P6's "no file-manager→editor 'open with'
wiring (out of P6's three areas)". These are the explicitly-deferred completion items of P4, kept
together because they are one subsystem: the file manager's mutation surface.

## Objective

Finish the file manager's action set — copy, move, rename-collision, and "open with" — under the
same §9 confinement and §8 worker discipline P4 proved, with **no new deletion mechanism anywhere**.

## Scope

- **Copy** (file + directory): recursive walks run as bounded resumable workers reusing the
  `DirectoryScan` shape (§8: never on the loop; progress via the existing status pattern). Copy
  writes are confined by `paths.confine` exactly like mutations (§9).
- **Move**: `os.rename` when the pair shares a device; the **cross-device policy is an explicit,
  recorded decision** — either refuse (P4's `EXDEV` precedent) or copy-then-**trash** the source.
  Silent delete of a source is the one outcome that must not exist (DeletionSafetyTest stays green,
  its AST guard extended if new modules need it).
- **Rename onto an existing name**: collision detected, confirmed through the `ConfirmScreen`
  family, then one atomic `os.rename` — never a blind overwrite (the P4 contract was "never
  overwrite"; this phase replaces the refusal with a *confirmed* overwrite, keeping the guard).
- **"Open with…"**: action listing registered apps (`apps/registry.py` — the one source of truth,
  §3) plus the default **Open** = editor; the editor accepts the path through the already-declared
  `DesktopContext.open_app(spec_id, **kwargs)` channel (§3's sketch, honoured at last).

## Components / files likely involved

`services/files.py` (copy/move/confine extension), `apps/files/view.py` (actions + collision
dialog), `apps/editor/view.py` (open-with-path arg plumbing only), `widgets/dialog.py` (reuse),
`tests/test_files.py` / `tests/test_filemanager.py` / `tests/test_architecture.py` extensions.

## Prerequisites

P4 (`04-file-manager.md` — including the *full* P4 non-scope list), P6 (`06-editor-settings-theme.md`
— editor open path), P9 (`09-clipboard.md` — copy path/name to clipboard is the companion action;
P9 precedes this in the numbering).

## Explicit non-goals

- No paste-into-directory clipboard model beyond P9's text clipboard (no X11 primary selection —
  §13 keeps the clipboard *manager* parked).
- No permission/ownership editing, no extended-attribute UI, no compression/archive handling
  (never in the original plan).
- No tree virtualisation beyond P4's cap (§8's bound stands; revisit only if the capped view
  demonstrably fails a user — recorded as parked, not dropped).
- Directory copy must not grow a `shutil.copytree`-with-delete path: safety test proves it.

## Acceptance gate

1. Copy of a file and of a nested directory tree is byte-exact (fixtures); copying while watching
  does not wedge `DirectoryWatch` (coalesced refresh still holds); p95 during a big copy stays
  under `SLOW_THRESHOLD` (paired control test, §8 style).
2. Move same-device is one `os.rename`; the cross-device decision is *implemented as documented
   and tested both ways it could not go* (no silent source deletion — a planted zombie source fails
   the test).
3. Rename onto an existing name asks once (named in the dialog), overwrites only after
   confirmation, refuses with no side effects on cancel.
4. "Open with" → editor opens the file (dirty/close-veto flows untouched); launching by registry
   id only — the files app names no external command strings (§9 separation of typed commands
   stands; `ctrl+r` remains the only argv entry point).
5. `DeletionSafetyTest`, confinement tests, trash tests all still green, unmodified.

## Testing / validation expectations

Real-tmpfs fixtures (P4 harness style, `os.utime`+`poll` for watch assertions); one pty run:
copy → move → collision-rename → open-with, terminal restored; floor 80×24 and min-window cases.

## Read before implementing

`04-file-manager.md` (whole file, esp. the non-scope list + P4 addendum), `security.md` (§9
confinement/trash/EXDEV), `performance.md` (§8 workers/bounds), `09-clipboard.md`,
`06-editor-settings-theme.md`.

## Relationship to other phases

Completes P4's deferred surface before the search index (P15) — P15 reuses this phase's
"open a found file" path. P16 (.desktop discovery) may later extend the "Open with…" list with
discovered entries; that must not block this phase.
