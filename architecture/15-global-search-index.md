# P15 — Global file search index *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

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
