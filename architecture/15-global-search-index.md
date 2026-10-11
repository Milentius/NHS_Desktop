# P15 — Global file search index *(delivered)*

> **Status: delivered (2026-10-11).** Was "proposed (2026-10-08)" — the phase plan below is kept
> as written (§11/§0 discipline), with the delivered note and the implementation addendum
> appended. See `CHANGELOG.md` for the summary line and the addendum for the record.
>
> **Verification (2026-10-11): the headless suite is green at **1206 tests** (working-tree
> baseline at the phase's first green measurement: 1122); every acceptance-gate item below has
> named tests in `tests/test_search.py` (49: roots, confinement, schema/recovery, deltas,
> queries, metrics), `tests/test_searchview.py` (29: bounded pages, keyboard, watcher cap and
> coalescing, P14-open through the real desktop, dirty-guard intact, audit hook) and
> `tests/test_searchperf.py` (6: the 100k cold gate with its paired blocking-loop control,
> the warm-query battery, the candidate bound, the max_entries cap at scale). Measured on
> this SBC (aarch64, tmpfs `/tmp`): **cold 100,000 paths in 6.8–15.0 s wall through the
> view across repeated runs (budget 30 s — ~2× the worst measured run; the spread is
> thermal, and a synchronously-committed regression costs minutes at that bound), p95
> loop overshoot 11.5–32.9 ms against Textual's own 500 ms boundary,
> peak-RSS growth +7.1–7.6 MiB (budget 120 MiB), cache file 59.5 MB (budget 96 MB), 101
> worker hops; warm queries: median 54–62 ms, p95 230–316 ms (battery budget 400 ms;
> the rank chunking asserted structurally — hop count = ceil(candidates ÷ RANK_CHUNK),
> noise-free by construction — with rank-hop wall guarded at p95 < 120 ms *with
> collections quiesced* (a shared-heap gen-2 GC pause costs ~400 ms and is not a P15
> design property; see bug 8); the paired control stalls
> the loop for 3.4 s and the same sampler catches it.** A real-PTY run drove the exact
> workflow on a live `python -m nhsd` terminal: `ctrl+backslash` (raw 0x1c, classic wire) opened
> Search, typing produced the match counts on screen, `down` + `enter` opened the found
> file in the editor — its content reached the real screen through the registry door — and
> `ctrl+q` ended the desktop with exit code 0, termios restored. Dependencies unchanged
> (`textual==8.2.8`, `rich==15.0.0`; `sqlite3` is stdlib and was added because §10's
> "only if history/search demands an index" condition is now met); the CLI is still exactly
> four flags; no periodic rewalk, poller, or new desktop-level interval was added anywhere.
>
> **Recorded policies:** path/name search only — **content search / FTS is a recorded split**
> (§13's option stays open, see "Where the record differs from the plan"); the index is
> cache (`~/.cache/nhsd/search/index.sqlite3`, disposable, delete-to-recover); `/` is never a
> root and defaults never index the whole system; the trash and nhsd's own cache are never
> walked; symlinks are stored, never descended.

**Provenance:** §13 "global search index (`sqlite3` FTS)"; §11 P4's non-scope "no system-wide
indexer (`locate -d` is P8's trigger, and nothing here walks a tree)" — the named trigger for
this phase; §10 lists `sqlite3` under stdlib-to-use "**only if history/search demands an index**"
— a global index is exactly that demand, so no new dependency is involved.

## Objective

Answer "where is that file?" over SSH without a terminal-and-`find`: a bounded, background,
path-name index with a query UI that opens results through P14's already-proven open path.

## Scope

- `services/search.py`: builds/refreshes an index of file paths (and names) under configured
  roots, stored in stdlib `sqlite3`; the walk reuses the **resumable bounded `DirectoryScan`**
  shape in a worker (§8), never a single blocking tree walk.
- Refresh is **event-driven where possible** (`DirectoryWatch` deltas on recently-visited roots)
  and **explicit/on-demand otherwise** — *no* periodic full rewalk (§8 "directory listing: on
  demand + on notification, never periodic").
- `apps/search` (`AppSpec`, ≤3 files): query box + bounded/paged results; **`textual.fuzzy`**
  (§10 B: it ships with Textual — use it, build no second search engine); Enter opens via the P14
  path; selection keys follow §7 rules (classic bytes, pty-proven).
- Index file lives in the **cache root** (§6: disposable, wiping loses nothing user-visible);
  roots + max entries are config keys with defaults that never index `/` (§8's watched-dirs rule,
  same spirit).

## Components / files likely involved

`services/search.py`, `apps/search/__init__.py` + `view.py` (+ one file max), `apps/registry.py`
one line, `settings.py` (`search` section), `util/paths.py` (cache-dir index path), `tests/`.

## Prerequisites

P4 (scan/watch patterns), P14 (open-with path), P3 (registry). Content-FTS is out (below), so
nothing from P10–P12 is required.

## Explicit non-goals

- **Content search / `sqlite3` FTS full-text is deliberately not in this phase.** The named win
  (and the §8-honest scope) is path/name search; §13 keeps FTS as the *option* — if a stated need
  for content search ever appears, it splits out as its own phase. Recorded split, not a drop.
- No `locate`/`plocate`/`updatedb` subprocess dependency (indexing is our worker, stdlib only).
- No indexing outside configured roots; never index trash or other nhsd cache dirs (recursion
  hazard); no multi-user indexing (§9 single-user scope).

## Acceptance gate

1. Cold-index a fixture tree of 100k paths: completes in the background with the UI responsive
   (p95 < `SLOW_THRESHOLD`, paired control) and bounded memory/RSS recorded; wall time is measured
   on this SBC and asserted against a recorded budget that *can fail*.
2. Query latency bounded on the warm index (measured, asserted); fuzzy ranking from
   `textual.fuzzy`; result table paged (§8: never one widget per hit).
3. Create/delete under a watched root updates the index **without a full rewalk** (delta test);
   deleting the cache index file is a clean-slate recovery, not a crash (§6 cache rules).
4. Opening a result goes through the P14 "open with" path (editor test reused); registry names the
   app, architecture boundary tests green; dependencies unchanged (`sqlite3` is stdlib).

## Testing / validation expectations

Fixture trees (not `/`), tmpfs where possible; the "cannot fail is not a gate" convention: one
control test that deliberately builds the index on the loop to show the p95 assertion bites.

## Read before implementing

`04-file-manager.md` (scan/watch/cap discipline), `14-file-operations-completion.md` (open path),
`performance.md` (§8: workers, on-demand-only listing rule, `FileMonitor` watch caps),
`security.md` (§9 roots), `dependencies.md` (§10: sqlite3 *only because this feature demands it*).

## Relationship to other phases

Follows P14. Independent of the terminal project; parallel-safe with P8/P9/P13. Its palette/
registry integration reuses P3's one-provider structure — no new search UI anywhere else.

---

## Delivered note — what shipped (2026-10-11)

Everything in Scope, in the shape the plan asked for; the non-goals stayed non-goals.

* **The doors**: `ctrl+backslash` (or `search` in the palette) opens the Search window — a query box,
  a bounded/paged results table (`name · type · path`), an indeterminate progress bar and a
  live status line carrying counts/freshness, `?` key help, and empty/no-results states in
  words. `down`/`up` cross from the box into the table; `enter` opens a file through §11 P14's
  proven path — `DesktopContext.open_path_targets()` (registry data, never a second list) and
  `open_with(spec_id, path=…)`; `O` offers the same registry-filtered choice as Files' `O`;
  `enter` on a *directory* browses it inside the index (one directory level, paged, §2's "an
  app names no other app" rule honoured, so no Files window is conjured from search). `r`
  re-plans, `,` `.` page, `f` focuses the box, `esc` clears, `c` copies the row's path (P9's
  seam), `backspace` leaves the browsed directory toward the root and then the whole index.
* **The service** (`services/search.py`): `SearchService` owns the SQLite cache file, the
  schema, the plan/status bookkeeping, the delta, and the query. The tree walk is
  **`IndexBuild` — P4's `DirectoryScan` shape applied across directories**: one open `scandir`
  iterator per hop, breadth-first with name-sorted queueing, rows written and *dropped* inside
  the hop that read them (the scan keeps a `kept` list because a view needs a listing; an
  index needs each row exactly once, and 100,000 names never sit in a Python list at once —
  the measured proof is the cold gate's +7.6 MiB peak growth). Every method is synchronous
  and opens-its-own-connection: **no SQLite connection ever crosses a thread boundary**,
  because none outlives the hop that used it (§8's worker discipline, applied literally).
* **The query is two-stage, bound before ranked**: one parameterised `LIKE` *subsequence*
  pattern (`%q1%q2%…`, metacharacters escaped character-by-character, bound as a parameter —
  user text is never SQL syntax, §9) against a case-folded `path_lc`, ordered by the
  expression index `(LENGTH(path_lc), path_lc)` so the candidate ceiling stops the scan early
  (measured: 4–35 ms fetch against the warm 100k, no sort ever materialising the table);
  then `textual.fuzzy.FuzzySearch` — Textual's engine, §10 B, no second one — ranks the ≤
  `search.candidates` rows in `RANK_CHUNK = 250` hops, name first with path as the discounted
  fallback, deterministic tie-break on (score desc, path length, path). Empty query is *no
  query* (and must be, since `FuzzySearch.match("")` raises — measured).
* **Incremental refresh, event-driven where the watcher can be**: one `DirectoryWatch` (§11
  P4's wrapper — one path, replaces rather than accumulates) per accepted root while the
  window is open, plus one for the browsed directory, all stopped on unmount; a notification
  triggers `DeltaWalk` — enumerate that one directory level in hops, diff against the stored
  children, apply — and a *removed directory* takes its whole subtree with it through the
  indexed `parent` chain (chunked BFS deletes; the Unicode-safe path-prefix range idea was
  measured to be wrong and was dropped for the chain). During running work, events coalesce
  into that work's single end-of-run pass (Files' idiom, verbatim). There is **no periodic
  rewalk anywhere** (§8's on-demand rule): `r` re-plans (re-queues interrupted/pending roots,
  queues one bounded top-level delta per ready root — the "explicit/on-demand elsewhere" the
  plan named), opening the window does the same, and nothing else touches the tree.
* **Recovery, all of it as data**: a missing index file is an empty index; a corrupt one (or
  a schema version this build does not understand) is deleted-and-rebuilt *by the service
  itself* — `os.unlink` on its own four named cache files, never a directory removal, never
  user data — and the one-shot `status().last_error` note says so once through the P13
  history; an interrupted build leaves its root `building`, and the next `plan()` re-queues
  it instead of trusting it (§8: interrupted ≠ completed; re-walks land via upsert without
  duplicating rows). `search.max_entries` caps the walk and the state says `truncated` — a
  capped walk is never reported as finished.
* **Settings** (`search` section, all validated/clamped in `settings.py`):
  `roots` (colon-separated absolute dirs like `$PATH`, default empty = `$HOME`, `/`
  and cache/trash subtrees refused with a warning), `max_entries` (default 100,000, clamped
  1,000–1,000,000), `candidates` (2,000, clamped 50–20,000), `page_rows` (25, clamped 5–200),
  `max_depth` (24, clamped 1–64). Roots are re-validated against the live filesystem every
  plan; at most `MAX_SEARCH_ROOTS = 8` are accepted (the watcher's per-tick stat budget, §8).

### Bugs the phase found by taking its own bounds seriously

1. **The `LIKE` escape joined itself apart.** `"%".join(escaped)` over a string in which `%`
   had already become the two characters `\%` split every escape mid-pair — the pattern
   looked right and matched *nothing* (a whole pre-filter silently answering "zero results"
   over 100k rows). Found by the first fixture query for a file literally named
   `100%_sure.txt`, fixed by escaping per character *before* joining, pinned by two tests.
2. **`SLOW_THRESHOLD` units.** `textual.constants.SLOW_THRESHOLD` is **milliseconds**
   (500.0), not the file-manager suite's local 0.5-seconds alias. The gate's first paired
   control failed loudly because of it — exactly what the control exists to prove — and the
   budgets now name their unit in the file.
3. **A file root would have rooted a walk.** `resolve(strict=False)` answers ELOOP by
   returning the written path (§0 P4's measured fact), so the symlink-loop refusal the plan
   assumed would come from `resolve` never arrives; the refusal that works is the `stat`
   that *follows* — the gate now does both checks and a file-or-loop root is refused.
4. **Nested-root collapse was order-dependent** until the post-pass made "inner under
   accepted outer" drop regardless of which spelling came first in the setting.
5. **An empty query crashes `FuzzySearch`** (`match("")` unpacks zero offsets), so the
   empty-query guard is not politeness — it is the one thing standing between a user pressing
   `backspace` in the box and a worker exception. Pinned as a test that *expects* the
   framework to raise, and asserts we never hand it that call.
6. **The obvious key was taken, twice over, and the pinned test caught it.** The phase first
   handed Search the desktop chord `ctrl+o` — the slot P1's removed demo scaffolding vacated.
   `tests/test_wm.py` (`KeyboardTest.test_ctrl_o_is_gone_with_the_p1_scaffolding`) asserts
   `ctrl+o` opens *no window* — a deliberate dead slot — and the editor independently binds
   `ctrl+o` as its Open key. The correct move per "a test that cannot fail is not a gate":
   the test stayed, the key moved. The chord is now `ctrl+backslash` — one classic byte
   (0x1C, mapped in 8.2.8's own table), bound by `Input`/`TextArea`/`DataTable` by nothing
   (measured against their real binding lists, the P8 `ctrl+delete` standard), and confirmed
   on the real pty: the raw byte opens the window on a live terminal.
7. **A focused query box eats `q` — as it must.** The desktop's quit key is a printable, and
   a search window whose box has focus legitimately types into it. The §7 escape hatch is the
   app-level `ctrl+q` (measured reaching the desktop from the box), and the view's `esc` now
   walks focus box → cleared → results table → box in a cycle, so no keyboard-only path can
   trap the user in the text widget. Found by driving the real pty, not by the headless suite.
8. **The gate that measured `max()` failed on busy days and was measuring the wrong thing.**
   The first per-hop timing gate asserted the *worst* rank-chunk hop; under full-suite load a
   ~400 ms inter-generational GC pause (heap shared across the whole run, other tests' objects
   included) landed on whatever operation happened to be timing, twice in a row at 398/400 ms,
   while the same test in isolation measured 0.4–25 ms chunks. The fix was not a bigger number:
   the chunking is now asserted *structurally* (hop count must equal `ceil(candidates ÷
   RANK_CHUNK)` — noise cannot fake or break it), and the wall-time half runs with generational
   collection quiesced and restored in `finally`, because a GC pause of a shared process heap
   is not a property P15 can be made to answer for. The p95 statistic stays, for the same
   reason P2/P4/P14 chose it for the loop-responsiveness gates.

### Where the record differs from the plan

* **Directories do not open in the Files window.** The plan's Enter path was "opens via the
  P14 path"; files and links do exactly that. A *directory* has no P14 declared opener
  (`accepts_path` is a file-path contract; adding Files to the openers list would make
  "Open with → Files" a menu option for ordinary files), so Enter on a directory browses its
  indexed children **inside** the search window. Recorded as a shape decision, reversible
  without touching any of the machinery above.
* **The watcher granularity is one directory level per notification.** `FileMonitor` is
  mtime-of-listed-paths only (§0 P4 addendum), so a change under a watched root updates that
  root's *direct* children; a brand-new subdirectory is indexed as a name, and its contents
  land when its own level is next refreshed (browse watch, `r`, or rebuild) — the bounded
  explicit refresh the plan asked for when "the existing watcher cannot provide enough
  information". A full-system sweep is never scheduled for it (§8).
* **Content search / FTS: recorded split, unchanged.** Nothing here reads file contents; the
  §13 FTS option remains its own future phase if a real requirement appears.
* `widgets/dialog.py` grew nothing (the existing `ChoiceScreen` covered `O`), the registry
  grew one line, and §2's "one app = three files" held at *two*: `apps/search/` is
  `__init__.py` + `view.py`; the disk, the database, and every decision about them are in
  `services/search.py`.

## Implementation addendum — the shape, concretely

* **`services/search.py`** (single new module, §11 P15's named file):
  `normalise_roots(raw, excluded=…)` → `NormalisedRoots(accepted, refused)` with reasons
  (`relative path`, `the whole filesystem is never indexed`, `it cannot be resolved`,
  `it is not a readable directory`, `it is inside nhsd's cache or trash`, `an outer root
  already covers it`, `duplicate root`, `more than 8 roots`); `SearchService.plan()` →
  `Plan(builds, forgotten, status, warnings)` reconciling the `roots` table against the live
  configuration (new roots pending; `building`/`error`/`missing` re-queued; roots that left
  the config deleted by `root = ?`; vanished ready roots forgotten with a warning; orphan
  rows under unknown `root` values swept); `start_build`/`finish_build` bracket the `building`
  state and record `entries`, `updated`, `build_seconds`, `build_rss_kb`
  (`resource.getrusage(RUSAGE_SELF).ru_maxrss`) into `meta`; `IndexBuild.next_batch(size)` →
  `BuildBatch(written, seen, total-estimate, queued, exhausted, truncated, error)`;
  `DeltaWalk.next_batch(size)` → `DeltaBatch(done, truncated, error, result)` staging
  stored→observe→apply; `apply_delta`/`search_sync` are the synchronous whole-walk drivers for
  callers and tests — the view *must* hop instead (§8); `query()` → `QueryWalk`;
  `forget_path`, `check_target` (lstat — a dangling link is an entry fact, not a disappearance),
  `page_of`, `reset`. The schema: `meta(key, value)`, `roots(path PK, status, error,
  updated_at)` with statuses `pending|building|ready|truncated|missing|error`, and
  `entries(id, path UNIQUE, name, display, parent, is_dir, is_link, path_lc, name_lc, root)`
  plus indexes on `parent`, `name_lc`, and the ranking expression index
  `(LENGTH(path_lc), path_lc)`. `SCHEMA_VERSION` mismatch (older *or* newer) → rebuild, never
  half-read (§6's cache contract; the migration strategy for a disposable file).
* **`apps/search/view.py`**: the P4 idiom set intact — `PROGRESS_MIN_SECONDS = 0.1` status
  throttle, supersession ids (`_index_id`/`_query_id`), `_torn_down` + `query_one_optional`
  on every paint path, watchers stopped and workers cancelled in `on_unmount`, coalesced
  pending-delta set flushed at the end of whichever worker was running, selection preserved
  across a repaint by the row's path, and `watched_directories()` answering §11 P13's audit
  hook so the About panel states the search watchers truthfully with no second mechanism.
  Opening a result that the filesystem has since deleted answers "Gone", forgets the row (and
  its subtree), and re-paints — the deleted-result handling the gate asked for.
* **`util/paths.py`**: `search_index_dir()` / `search_index_file()` →
  `~/.cache/nhsd/search/index.sqlite3` (cache root, §6, mode 0700 dir; journals live beside it
  and are covered by the whole-directory exclusion). `CHANGELOG.md` records the counts; the
  README has the keys, the table, and the limits.
* **Why `INSERT … ON CONFLICT(path) DO UPDATE` rather than OR REPLACE**: an interrupted root
  re-walks over its own rows; upsert keeps the row's identity (`id` stable for the page-order
  tie-break) and refreshes its facts, and the *exact* count always comes from
  `SELECT count(*)` at `finish_build`, never from a per-hop guess about writes-vs-updates.
* **Tests**: `tests/test_search.py` 49 (roots/refusals/cap, exclusion of cache+trash with a
  $HOME-wide real walk, symlink stored-not-descended, loop roots, unreadable directories,
  disappearing files mid-walk, depth and max_entries caps, schema create/corrupt/newer-schema/
  deleted-file/interrupted-requeue paths, exact subtree delete via delta, budget-exhausted
  refusal, status-count truth, query semantics incl. `100%_sure.txt`, `%`, `\`, unicode,
  spaces, path-separator queries, a SQL-injection-shaped query seen only as a bound
  parameter, browse listing, metrics recording); `tests/test_searchview.py` 29 (multi-hop
  background build visible, unmount stops every timer, watcher cap one path per watch +
  re-pointing browse watch, coalescing into one delta, create/delete under a watched root
  with **no change to the build-hop counter**, bounded table across `r`, paging with `,` `.`,
  stable selection across repaint, `down`/`up` focus crossing, escape states, empty/no-results
  wording, standalone copy/`O` refusal, session save/load round trip, and the desktop series:
  `ctrl+backslash` opens the registered app, **enter opens the found file in the editor with content
  and clean buffer, the dirty-close ChoiceScreen veto still intercepts**, `O` lists exactly
  `registry.openers()`, a deleted result is reported "Gone" and forgotten with no editor
  window, the About hook lists the search watchers, and a vanished root settles into an
  honest state); `tests/test_searchperf.py` 6 (the gates above with their recorded budgets,
  the paired control, the candidate-bound proof, and the below-ceiling cap at scale).
