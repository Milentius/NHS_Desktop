# P18 — Editor usability: search/replace & go-to-line *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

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
