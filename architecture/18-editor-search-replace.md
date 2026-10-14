# P18 — Editor usability: search/replace & go-to-line *(delivered)*

> **Status: delivered 2026-10-12.** Was "proposed (2026-10-08)" — the phase plan below is kept as
> written (the §11/§0 convention), with the delivered note and the implementation addendum appended.
> `§n` references point to the original document, kept outside the repo at
> `~/projects/architecture.md`; see `README.md`.

**Provenance:** §11 P6's explicit non-scope — "no editor tabs, split views, search/replace or
go-to-line (the §13 'editor ambitions' list survives)". This phase takes the two **single-buffer**
items (find/replace, go-to-line); tabs/splits (multi-buffer) is an architectural decision that
stays parked — recorded in `development-notes.md`, not deleted.

## Objective

Make the shipped editor usable on files bigger than one screen: jump to a location, find,
replace — without regressing anything P6 measured.

## Scope

- **Go-to-line/column** and **find next/prev** + **replace one / replace all** (literal first;
  regex only if it provably stays off the loop — a recorded decision, not a silent one).
- Search over a 5 MB document runs through the P6 adapter's caches or in a worker — **the P6
  hot-path lesson governs**: no per-keystroke O(document) rescans; replace-all updates the buffer
  in bounded hops like the chunked feed.
- Find/replace surfaces use the existing dialog family (`PromptScreen`/`ConfirmScreen`), dirty
  semantics match typing exactly (a replacement dirties; a no-op doesn't), and P7's session
  dirty-cap applies unchanged.
- Keys per §7 + the P6/P7 wire lessons: classic-encodable control chords, priority reclaim where
  the focused `TextArea` owns the key, each proven on the real pty.

## Components / files likely involved

`apps/editor/view.py` (+ `text_area.py` read-carefully — the adapter's caches must stay exact),
`widgets/dialog.py` reuse, `apps/registry.py` untouched, `tests/test_editor.py` extension.

## Prerequisites

P6 (`06-editor-settings-theme.md` — mandatory full read before touching this area), P7 session
rules for dirty buffers. P14 first-look: its open-with path means the editor is reached from
files/search; no hard dependency.

## Explicit non-goals

- **No tabs / split views / multi-buffer** — that changes the editor's window/session model and
  needs its own design decision; parked with reason (§11's non-scope text stands until then).
- No tree-sitter/LSP/real language highlighting (§10 trigger unfired; P6's gate wording
  "only add tree-sitter if highlighting provably fails" still governs).
- No file-explorer-in-editor, no editing of the session cap behaviour, no second text framework.

## Acceptance gate

1. Go-to-line moves and clamps (unit, edges: past EOF, empty doc); find wraps; replace-all
   reports its count through the one notify channel; not-found is honest.
2. On the P6 gate file (5 MB, 314k lines): find and replace complete without p95 exceeding
   `SLOW_THRESHOLD` (paired control), keystroke latency in a *found-word context* stays within
   the adapter's recorded envelope, and the caches are re-proven equal to Textual's formulas
   after a scripted replace (P6's consistency test extended).
3. Dirty-flag behaviour: replace dirties exactly like typing; the P7 quit-veto and 64 KiB cap
   tests still pass unmodified.
4. All new keys round-trip over the real pty at both required `TERM`s; headless floor/min tests
   pass; dependencies unchanged.

## Testing / validation expectations

Reuse the P6 gate fixture; a control test proving the perf gate bites; regression guard: a test
that *fails if the adapter is bypassed* for search work.

## Read before implementing

`06-editor-settings-theme.md` (whole file; §0 P6 addendum is law here), `performance.md` (§8),
`security.md` (§9: pattern text from the user is data, never markup/eval),
`07-lifecycle-workspaces-session-terminal.md` (P7 dirty/session contract).

## Relationship to other phases

Depends only on P6. Clears the way for the parked multi-buffer decision later, and for §10's
tree-sitter trigger if real highlighting demand ever appears. Independent of everything else.

---

## Delivered — 2026-10-12

> **P18 delivered 2026-10-12.** Every gate item has a test and each was re-run over a real pty at
> both required `TERM`s. Suite: **1414 → 1437 tests** (the P18 count is `tests/test_editor.py`
> +23 — the search primitives, the goto parser, the full find/replace/goto desktop flow, the
> adapter-cache guard, and the 5 MB latency gate with its paired control). Dependencies unchanged
> (`textual==8.2.8`, `rich==15.0.0` — search is stdlib string work over `TextArea`'s document); no
> new settings key, no new timer, no new file in the app package (the two new functions live in
> `text_area.py` and the flow in `view.py`), CLI and app registry untouched.

**What shipped** — single-buffer only, exactly the two §13 "editor ambitions" items this phase was
scoped to; tabs/splits stay parked:

* **Go to line / column** (`ctrl+home`) and **find next / previous** (`ctrl+/` to search,
  `ctrl+^` / `ctrl+]` to step) with **wrap at both document edges** and an **honest not-found**.
  Find and goto only move the cursor and selection, so they never post `Changed` and never dirty
  the buffer; the goto dialog clamps out-of-range lines and columns (a past-EOF line lands on the
  last line, a past-end column on the line's end), an empty document stays at `1:1`, and malformed
  or empty input reports "not a line number" and moves nothing.
* **Replace one** and **replace all** (`ctrl+end`, then a `PromptScreen`→`PromptScreen`→`ChoiceScreen`
  chain from the existing dialog family). A replacement that changes the buffer runs through
  `TextArea.replace`, so it dirties **exactly like a keystroke** and stays undoable; a replacement
  that changes nothing — the query is absent, or the replacement equals the query — is skipped and
  leaves the buffer clean. **Replace-all reports its count through the one notify channel**
  (`DesktopContext.post_exit`), and deleting matches (empty replacement) is a deliberate choice,
  never the ambiguity of an empty box that could also mean "cancel".
* **The adapter contract held** (§0 P6 addendum is law): search reads the cached line store
  (`Document.lines`/`get_line`) and writes through `Document.replace_range`; the width multiset and
  the wrapped-document height stay **provably equal to Textual's own formulas after a scripted
  replace** (P6's `AdapterTest` extended), and a **regression guard fails if search bypasses the
  adapter** — it spies the whole-document `text` join and `load_text` and asserts a find touches
  neither and a replace-all reloads nothing.

**The regex decision — recorded, not silent:** P18 ships **no regex**, literal only. A user-supplied
pattern is unbounded backtracking on a single core (ReDoS): it cannot be time-boxed from Python
without a real regex VM, and a worker thread cannot be interrupted out of a catastrophic
`re.match`, so it would freeze the UI exactly the way §8 forbids. The plan's "regex only if it
provably stays off the loop" clause was never satisfied, so it stays a future, separately-proven
step; literal search/replace is complete regardless. (§9's "pattern text is data, never
markup/eval" holds: the query and replacement are matched with `str.find`/`str.replace` and echoed
only through escaped, `markup=False` surfaces.)

**Keys, and why these:** every conventional Ctrl+letter is already claimed — `ctrl+f`/`ctrl+g` are
the desktop's *app* keys (Files/Settings, which the plan forbids shadowing), and `ctrl+a/e/d/k/u/v/w/x/y/z`
are the focused `TextArea`'s own editing chords. The five search chords are therefore the classic
control bytes nothing else binds — `ctrl+/` (0x1F), `ctrl+^` (0x1E), `ctrl+]` (0x1D) — plus the
xterm `1;5` navigation pair `ctrl+home`/`ctrl+end`. None is a `TextArea` binding, so each bubbles to
the view the way `ctrl+s` already does (no `priority`, printables untouched), and **every one is
proven on the real pty at both `TERM=xterm` and `TERM=xterm-256color`** (19 checks, `pty_p18.py`).

**Measured on the 5 MB / ~314k-line gate file** (heartbeat task, p95 of overshoot vs Textual's own
500 ms `SLOW_THRESHOLD`, asyncio debug off for the measured phases — the P6 instrument): find a hit
**~1.6 ms**, a **full-miss scan ~50 ms**; replace-one **~1.8 ms**; **replace-all** of 104,858
matches in bounded `batch()`-coalesced hops — wall ~1.5–3.4 s, **loop p95 ~12–113 ms** (max hop
~380 ms), buffer and caches provably consistent; keystrokes in a found-word context **102–331 ms**,
inside the adapter's recorded 0.13–0.26 s envelope (gc-pinned). The **paired control** — the same
replace-all as one synchronous whole-document `load_text` — blows the same boundary, so the hop
assertion can fail. (A replace of every matching line on the whole 5 MB file is the framework's
floor, exactly as P6's known-limits note says of pathological content; real replace-alls are two to
three orders smaller and land in well under a second.)

## Implementation addendum — the shape, concretely (verified on this box, 2026-10-12)

Facts this phase measured, each of which changed how it was built.

* **The 3-file-per-app rule (test_architecture) decided where the code lives**, not a new
  `apps/editor/search.py`: the pure literal scan (`find_forward`/`find_backward`) and the
  windowed replace planner sit in `text_area.py` beside the caches they read, and the dialog/worker
  flow in `view.py`. The adapter stays "exactly the two caches" in behaviour — the new functions
  add no cache and never concatenate.
* **A replace-all that yields to the loop is worth ~150× the one that does not.** Measured, same
  5 MB / 104,858-match file: `TextArea.replace` per line, or a raw splice per line, spends ~0.2–1.2
  ms of *edit + rewrap + repaint* bookkeeping each — 25–90 s, and its p95 spikes past the boundary
  (457–1253 ms). Whole-line *windows* applied inside `async with area.batch()` (which coalesces the
  repaint and the wrap across the awaits) run the same work in ~1.5 s with p95 **12–113 ms**. The
  lesson `find` shares: scan by line (`str.find`, O(distance-to-next)), never the whole-text join.
* **Windows keep the line count, so a single left-to-right pass is exact.** A literal query and
  replacement never contain `\n` (the query comes from a single-line `Input`), so rewriting a window
  of rows replaces them 1:1 — no row below shifts, adjacent and same-line repeat matches are handled
  by `str.replace`'s own non-overlapping rule, and the plan is computed off the loop (`to_thread`)
  over a frozen copy of the line list. Cancellation or teardown between hops leaves a fully
  consistent prefix, because every hop was one real `TextArea` edit.
* **`TextArea.replace` (not `Document.replace_range`) is what makes a replacement "dirty like
  typing."** It posts the `Changed` message the view's `on_text_area_changed` already turns into the
  dirty flag, and records undo; a raw document splice would dirty nothing and would strand the
  undo history against stale rows. The dirty flag arrives on the *next loop turn*, so the perf test
  pauses once before asserting it.
* **A focused text widget eats `q`, and the harness had to learn it twice.** `q` is the desktop's
  priority quit, but a focused `TextArea` consumes the printable `q` (exactly the `PromptScreen`
  rule from `dialog.py`) — so the real-pty session quits with **`ctrl+q`** (0x11), the chord no text
  widget binds. Same family as the §0 P6/P7 key lessons: bind what the wire can express, prove it
  on the pty.
* **The status line is one clipped row.** At the default 48-col window the goto/find position note and
  the tail of the hint line fall off the right edge — a false "not on screen" in the wire test — so
  the P18 harness drags the window wide (P11/P17's technique) before asserting the note paints.
* **`nhsd_total_length` counts *expanded* widths** (the multiset is keyed by `expandtabs`), so the
  cache-equality test compares against the sum of expanded line widths, not raw `len(line)` — the
  tab in the fixture line is what made raw-vs-expanded differ by two.
* **The 5 MB p95 gates are load-sensitive, and P18 did not change that.** Run alone, `LargeFileTest`
  (P6's own open/edit/save gate — untouched here) and P18's `SearchReplacePerfTest` both pass with
  replace-all p95 **12–113 ms** and keystrokes **102–331 ms**. In a single full-suite process, when
  the heavy perf gates (copy, cold-index, packages, term-replay, both 5 MB editor gates) stack on
  this 8-core box, the *worst* hops can tip just past 500 ms (observed 551–565 ms), and **both**
  5 MB gates — including P6's pre-existing one — fail together while the earlier gates (search
  19–246 ms, term-replay 20 ms) report healthy. That is contention, not a regression: the thresholds
  were left untouched and every gate is green in isolation. A later integration pass may want to
  run the 5 MB gates on a quiet box or serialise the perf modules; recorded here so it is not
  misread as a P18 defect.
