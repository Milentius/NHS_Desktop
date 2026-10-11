# P14 — File operations completion *(delivered)*

> **Status: delivered (2026-10-11).** Was "proposed (2026-10-08)" — the phase plan below is kept
> as written (§11/§0 discipline), with the delivered note and the implementation addendum
> appended. See `CHANGELOG.md` for the summary line and the addendum for the record.
>
> **Verification (2026-10-11): the headless suite is green at **1122 tests** (working-tree baseline at the phase's first green measurement: 1081); every acceptance-gate item below has named tests in
> `tests/test_files.py` (byte-exact copy/tree copy, collision facts, EXDEV refusal both ways, the
> one-`os.rename` move, confirmed `rename_over`, cancellation, rollback-through-trash, the AST
> deletion guard for the new job classes), `tests/test_filemanager.py` (key-driven prompts, the
> collision `ConfirmScreen` both answers, watcher coalescing during a copy, the p95 large-copy
> gate with its paired control, the 80×24 floor) and `tests/test_architecture.py` (the guard
> extended to the whole `shutil` copy family, registry-as-only-opener invariants). A real-PTY
> run drove the exact **copy → move → collision-rename → open-with** workflow on a live
> `python -m nhsd` terminal and checked the filesystem after every step — 20/20 checks green, clean exit,
> termios restored. Dependencies unchanged (`textual==8.2.8`, `rich==15.0.0`); the CLI is still
> exactly four flags; no new interval or poller was added anywhere.
>
> **Recorded policies:** cross-device moves are **refused** (P4's `EXDEV` precedent kept — §3);
> a copy that collides **renames itself** to a free ` (copy)` slot (it never overwrites, so it
> never asks); renaming *onto* a name asks once, through `ConfirmScreen`, and the confirmation
> carries a destination *identity* the service re-checks at the rename instant (§5).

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

---

## Delivered note — what shipped (2026-10-11)

Everything in Scope, in the shape the plan asked for; the non-goals stayed non-goals.

* **Keys**: `y` copy-to-a-prompted-directory, `Y` duplicate-in-place (the one mutation with no
  prompt — a free `(copy)` name is collision-proof by construction), `v` move-to-a-prompted-
  directory, `m` unchanged *unless* the name is taken, which now confirms; `enter` on a file
  opens the editor (the bounded preview moved to `p`, where P4's table always kept it), `O`
  opens the registry's opener list. `KEY_HINT` and the view's `helping` overlay carry them.
* **The doors**: `FileService.open_job(mode, source, destination, …)` is the single place every
  copy/move refusal is decided (confinement via the unchanged `guard`, collision facts via
  `collision_for`, `(copy)` naming via `unique_destination`); the view's worker just hops the
  returned job — `next_batch()` on a thread, status line via the one existing progress idiom,
  `close()` exactly once. The `copy_file`/`copy_into`/`move`/`rename_over` sync doors exist for
  service-level callers and share that machinery verbatim.
* **Copy policy**: never overwrites, so it never asks — a taken landing name becomes the free
  `name (copy).txt` / `name (copy 2).txt` slot (dotfile-aware: `.bashrc (copy)`, suffix kept:
  `a.tar.gz → a.tar (copy).gz`); type mismatch (file onto directory and vice versa) is a
  refusal with a sentence, not a question. Tree copies measure first (so the progress numbers
  are facts), stream each file through a temp sibling + `os.replace`, and on cancel or failure
  roll back **only their own output, through the trash** — there is no recursive delete in this
  phase, and `test_copy_never_grows_a_deletion_path` proves the job classes call exactly one
  removal by name: their own `.nhsd-copy-*.tmp` file, inside the single helper that holds it.
* **Move policy (recorded)**: same-device is **one `os.rename`**, proven by spy-counting the
  call; cross-device is **refused** with the source provably untouched — P4's `EXDEV` precedent
  kept, exactly as the plan offered. The auto-copy-then-trash fallback was *rejected*: it is the
  desktop performing a large destructive act the user asked for as a rename, with two more ways
  to lose data mid-flight, and the test planted a zombie source precisely to fail an
  implementation that fakes it — the refusal answers `cross-device`, names both paths and says
  what to do instead (copy, then trash, both visible).
* **Confirmed replace**: `destination_identity(path)` — `(is_dir, dev, ino, mtime_ns, size)`
  via `lstat` — is captured when the dialog names the destination and re-checked before
  `os.rename` runs. A destination replaced, recreated or removed since the confirmation answers
  `identity-changed`/`missing` and changes *nothing*: a stale "yes" never destroys a path the
  user was not shown. Cancel answers with a report and both trees exactly as they were.
* **Open with**: `AppSpec.accepts_path` is a SPEC-declared fact, `registry.openers()` filters
  `APPS` on it, `DesktopContext.open_path_targets()` is the only view of that list an app may
  see, and `open_app(spec_id, path=…)` grew the documented `**kwargs` channel: the path is
  **not** a factory argument (§3's `factory(context)` stands) — it is handed to the mounted
  window's body through `request_path()`, §3's duck-hook family like `save_state`/
  `close_requested`. A re-opened singleton editor is *re-targeted*, not merely refocused; an app
  that declares itself an opener but answers no hook gets a visible notification. The files app
  names no argv anywhere; `ctrl+r` remains the desktop's only typed-command point.
* **Editor**: `open_document` re-checks the buffer *before* an outside open replaces it — clean
  buffers re-read from disk, dirty ones answer Save-first / Discard / Cancel through the existing
  `ChoiceScreen`, Save chaining through the save worker's completion. Cancel **ends** the
  exchange with a report (an early revision re-asked on cancel — the loop the guard must not
  become; found while writing its own test).
* **§8 measured on this box**: a 120-file/60 MiB copy driven through the view worker kept the
  event loop under Textual's 500 ms boundary (p95 gate with the paired blocked-loop control, the
  workspace gate's exact sampler); watcher changes under an in-flight job coalesce into the
  job's one end-of-run refresh and the watcher comes out alive.

### Bugs the phase found by being honest with itself

1. **Straddling a hop boundary lost temp files.** A file whose bytes ran past the batch budget
   was *resumed* by the loop but `next_batch` re-opened it (new temp, source from byte zero),
   abandoning the written-but-unlanded temp: 15 orphan `.nhsd-copy-*.tmp` files after a clean
   "successful" 60 MiB copy. The temp leak only appears when the walk is byte-bounded — i.e.
   under the responsiveness gate, not the correctness fixtures. Fix: the job opens once
   (`_src is None` guard), tracks cumulative bytes across hops, and the regression test now
   counts leftovers.
2. **A resumed landing forgot to pop its queue entry** — the same straddling file, re-queued,
   tripped the copy's own "never silently overwrite" temp-publish belt refusing a file the walk
   had itself just landed. Fix: the resume branch pops and budgets like the drain branch does.
3. **A directory copied into its own subtree recursed forever.** `dst in src.parents` guarded
   one direction; `src in dst.parents` (the walk listing what it is writing) was unguarded —
   found as a hang, refused in one sentence now.

### Where the record differs from the plan

* The plan offered cross-device as "refuse **or** copy-then-trash"; the phase implemented the
  refusal only. Nothing forbids a later phase adding the fallback *as a designed, tested flow*
  — §3's reasoning is why it is not this phase's.
* `widgets/dialog.py` grew nothing: `ConfirmScreen`/`ChoiceScreen`/`PromptScreen` as P4–P6 shipped
  them covered every question P14 asks.
* P4's tree cap and the "no tree virtualisation" line stand — nothing this phase built needed
  to revisit them; they remain **parked**, recorded above, not dropped.

## Implementation addendum — the shape, concretely

* **`services/files.py`** (the P14 section sits under `# -- copy, move, and the collision rules`):
  reasons `is-directory` / `invalid-name` / `identity-changed` / `cancelled` join P4's vocabulary;
  pure naming (`split_name`, `unique_name`, `FileService.unique_destination`) — the `(copy)` walk
  is dotfile- and suffix-correct; `destination_identity` (§9's revalidation fact); `Collision`
  (path, kind, size, mtime, identity) and `CopyReport`/`CopyResult` (`files` counts files only —
  directories spend batch budget but the UI says "N/M files", so the units never mix);
  `_FileCopyJob` (streaming temp+`os.replace`, chunk 256 KiB, opens once, resumes cumulatively),
  `_TreeCopyJob` (measure-then-copy; natural end `_finished` vs cancel `_done` — `close()` demands
  natural completion *and* every planned file accounted for, or it rolls back and answers
  `missing`), `_MoveJob` (one rename, counts it), `_RefusedJob` (a refusal in job shape, carrying
  `source`/`destination`/`collision` so the retry needs nothing else); `FileService.open_job` is
  the single door both `move()`/`copy_*()` and the view's worker pass through. Move's
  directory-argument rule: append the landing name **unless** the named directory *is* the
  collision path (`mv a b` → `b/a`, `mv a b/a` → the exact replace the confirmation asked about)
  — the double-append this avoids was a live bug the collision UI walked straight into.
  Rollback (`_rollback_created`) renames the job's own created paths — files, then directories
  leaf-first — into one trash folder with a `rollback` manifest: cancelled debris is restorable,
  exactly like deleted files.
* **`apps/files/view.py`**: job state is the scan's supersession idiom (`_copy_id`/`_active_copy`
  /`_job`, `_job_running()` = "a worker owns the view"); `_job_worker` hops with the same
  `PROGRESS_MIN_SECONDS` throttle and `_worker().is_cancelled` checkpoint as the scan;
  `_finish_job` is the single close path (close once, report by result, one refresh + `_rebase_watch`,
  `refused` re-raising through `_confirm_collision` — which *answers whether it showed a dialog*,
  so a refusal with no confirmable collision is still reported, never swallowed). Rename
  collisions go `_prompt_rename` → `collision_for` → `ConfirmScreen` → `rename_over(confirmed_to=…)`
  on the same `_change_worker` change path P4 built. The watcher's `_on_directory_changed` coalesces
  during a job exactly as it coalesces during a scan.
* **`shell/context.py`**: `open_app` pops `path` (and `workspace`) before the WM door, delivers
  after the record exists via `_deliver_path`; `open_with` is its named alias;
  `open_path_targets()` reads `registry.openers()` — the one filtered view of §3's one list.
* **`apps/editor/view.py`**: `request_path` (pre-mount queues, like P7's pump rule),
  `open_document` (the dirty guard, `OPEN_CHOICES` worded for opening), the save worker releasing
  a chained open only on a *successful* save.
* **Tests**: `tests/test_files.py` adds `CopyServiceTest` (byte-exact file/tree, `(copy)` naming,
  straddle-resume with a leftover-temp census, vanished-file refusal + rollback-through-trash,
  cancel, confinement, the AST guard), `MoveServiceTest` (one rename by spy, planted-EXDEV, the
  real second-filesystem claim skipped honestly where the box has one device, confirmed replace,
  stale-identity, wrong-kind refusal), `RenameOverTest`-style cases inside those;
  `tests/test_filemanager.py` adds `FileMutationUiTest` (key-driven prompts, both confirm answers,
  the stale-confirmation race end to end, the coalescing state machine, the watcher's live proof),
  `FileOperationsDesktopTest` (enter/O → editor through the real context, `open_app(path=)`
  retargeting a singleton, the dirty-guard matrix, the copy's notification reaching the P13
  history, the 80×24 floor) and `CopyResponsivenessTest` (p95 + paired control);
  `tests/test_architecture.py` extends `DeletionSafetyTest.FORBIDDEN` with the `shutil` copy
  family and its detector probe with the bare-name spellings.
