# P20 — Tiling layout mode *(delivered)*

> **Status: delivered (2026-10-12).** Was "proposed (2026-10-08)" — the plan below is kept exactly as
> written (§11/§0 discipline), with the delivered note and the implementation addendum appended at the
> foot of this file. Verification (2026-10-12): the headless suite runs at **1561 tests**
> (working-tree baseline at phase start: 1495) — `tests/test_tiling.py` supplies 66 of them, all
> passing, and the only failures in two clean runs were pre-existing load-sensitive p95 gates from P6
> and P12 that pass when run on their own (last bullet of the addendum) —
> `tests/test_wm.py`'s 73 pass with **no edit at all** (gate 6: the free-floating contract is
> unchanged, dependency pins untouched). The arrangement is a uniform grid; the four geometry
> invariants hold at eleven layer sizes and the over-capacity refusal is asserted as the exact
> `grid_capacity` boundary. Re-tile measured at **0.03–0.36 ms/event** (unchanged and moving-area
> cases) against the **0.67–0.85 ms/event** floating clamp it replaces, with the existing §7 threshold gate untouched. Real pty at both
> required `TERM`s: **24 numbered checks**, geometry read from the embedded terminal's own child winsize, the tty
> restored and no surviving child. `§n` references point to the original document, kept outside the
> repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** §13 "Tiling layout mode (auto-arrange windows, splits, ratio adjust) — natural
next step *after* free floating works, and only then, because tiling changes the geometry model
everywhere." Free-floating works since P1 and survived P7's workspace amendments — §13's stated
precondition is met.

## Objective

Add tiling as a **second layout mode per workspace**, fitting the existing geometry model rather
than redesigning it: `WindowRecord` stays the single truth of geometry, `WindowManager` stays the
only placer.

## Scope

- `layout: floating | tiled` per workspace on `WindowManager` (it already owns per-workspace sets,
  §4); a binding to toggle, plus tile ops (master/stack ratio ±, cycle swap, shrink/expand) with
  classic-wire keys proven on the pty (P6/P7 rule).
- One documented arrangement (master/stack **or** uniform grid — pick, implement, record; no
  per-monitor-per-area framework). New windows insert by a stated rule; tiled geometry is computed
  **pure-function style in `wm/geometry.py`** alongside clamp/cascade, table-tested terminal-free.
- Tiling only arranges the *visible* set: off-workspace and minimised windows keep P7's
  `display:none` mechanism and are skipped; z-order bookkeeping stays `_stack`-based (P7 §4
  amendment respected — the DOM never gets reorganized around hidden windows).
- Switching tiled→floating restores each window's previous `normal` geometry via the same cache
  pattern maximise already uses (§4).
- Session file records layout state per workspace through §6/P7's version rules (a session
  without the field still boots; forward-compat like P7's `version` handling).

## Components / files likely involved

`wm/geometry.py` (placement functions), `wm/manager.py` (mode + reflow on open/close/focus/
minimise/workspace switch/resize), `wm/record.py` (layout state fields), `shell/workspace.py`
(keys), `settings.py` (`layout` default), `services/session.py` (version bump), `tests/`.

## Prerequisites

P1 (`01-window-manager.md` — the whole geometry contract), P7
(`07-lifecycle-workspaces-session-terminal.md` — visibility ≠ unmount, session forward-compat,
priority chords). Nothing else.

## Explicit non-goals

- No gap/border/animation cosmetics (§13 compositor effects parked), no autotiling rules engine,
  no per-app layout pinning beyond `AppSpec.workspace`'s existing pin, no cross-workspace groups.
- **No redesign of the geometry system** — §14 consequence #3 applies: defaults exist relative to
  the 80×24 floor; tiling must express itself *through* `WindowRecord`, never around it. If a
  sub-feature needs `WindowRecord` restructured, it dies in this phase's non-goals, not in code.
- No mouse-drag tiling gestures (keyboard-first per §7's mouse-optional rule; mouse may follow
  later as pure convenience).

## Acceptance gate

1. Geometry algebra (pure, terminal-free): N tiled windows cover the layer **without overlap or
  out-of-bounds** at sizes 80×24 → 200×60 for the supported shapes; ratio ops preserve the
  invariants and the floor; 0 and 1 window cases defined.
2. Behaviour: open/close/minimise/maximise/restore under tiling keeps invariants; switching back
  to floating restores every prior geometry exactly (recorded-then-asserted, not eyeballed).
3. Resize storm (dragging the terminal through sizes, the P1 gate's own scenario) re-tiles on the
  existing threshold-gated `Resize` path — no per-event thrash, p95 unaffected.
4. Session round-trip: layout survives restart; a hand-written pre-P20 session file boots with a
  warning-free default (P7's garbage-boot tests extended).
5. **All pre-existing WM/workspace tests pass unmodified in floating mode** — the tiling phase may
  not change the free-floating contract; dependencies unchanged.

## Testing / validation expectations

Table-driven placement tests first (they're pure), then the pty block: tile 5 windows, run the
whole key map, switch back, assert records; the §7 question ("terminal still comes back") re-asked
at the end as always.

## Read before implementing

`01-window-manager.md` (whole file), `07-lifecycle-workspaces-session-terminal.md` (P7 §4
amendments + session versioning), `performance.md` (§8 relayout costs are named bottleneck #3),
`decisions.md` (confirmed geometry consequences).

## Relationship to other phases

Deliberately late: it's the change most likely to collide with everything P1–P7 proved about the
WM, so it lands after the additive phases and before only i18n/packaging/sweep. Independent of
the terminal project; P23's scenario includes a tiled run.


> **P20 delivered 2026-10-12.** The arrangement picked, implemented and recorded is a **uniform
> grid** — the phase's own "master/stack **or** uniform grid, pick one" fork, decided by arithmetic
> rather than taste: a single stack column can hold only `⌊layer_rows / 8⌋` windows, so five tiled
> windows need a 34-row terminal, while the grid's capacity `⌊cols/32⌋ × ⌊rows/8⌋` is 4 at the 80×24
> floor, 9 at the 100×30 the pty harness runs on and 42 at 200×60. The grid also needs no privileged
> slot (so §14's "maximise stays unbound" and P7's "one active window per workspace" are both
> untouched by it), and it makes the phase's own five-window gate pass on an ordinary terminal.
> Everything the scope promised shipped: per-workspace `layout: floating | tiled` on `WindowManager`,
> one toggle chord plus ratio/swap/cycle operations on classic-wire keys proven on a real pty; the
> placement as a pure function in `wm/geometry.py`, table-tested terminal-free; only the *visible*
> set arranged, with §4's and §7's `display:none` mechanism skipped rather than reorganised;
> `WindowRecord` still the single truth of geometry and `WindowManager` the only placer; restoration
> that is exact, through the maximise cache's pattern; the session file carrying the arrangement
> through §6/P7's version rules; and every pre-existing WM/workspace test passing unmodified in
> floating mode (§14 consequence #3 honoured: tiling speaks *through* `WindowRecord`, never around
> it). Suite: **1495 → 1561 tests**, the 73-test window-manager file unedited; the only failures in
> two clean runs were pre-existing load-sensitive p95 gates from P6 and P12, each of which passes when
> run on its own — the addendum's last bullet records them, and no P20 test failed. Re-tile measured
> at **0.03–0.36 ms/event against the 0.67–0.85 ms/event** floating clamp it replaces. Real pty:
> **24 numbered checks** — 12 at `TERM=xterm` and 12 at `TERM=xterm-256color` — plus the standing
> tty-restore and zombie assertions (27 PASS lines in all), with the grid geometry read from a *real
> child pty's* winsize rather than from painted pixels, the terminal restored at every boundary and no
> surviving child. Deliberately undone: no gaps, borders, animations, compositor
> effects, autotiling rules, per-app layout pinning, cross-workspace groups, per-monitor areas,
> mouse-tiling gestures, no `WindowRecord` restructuring, no new dependency.

### P20 implementation addendum (verified in `.venv` against real input, 2026-10-12)

Facts P20 measured — against textual 8.2.8 headless, against a real pty at both required `TERM`s,
and against a real child process's own winsize. Each one shaped the phase.

- **The algebra, and the four things it promises.** `wm/geometry.py` gained `tile_grid`,
  `grid_columns`, `grid_capacity` and the pure helpers `_fits`, `_legal_columns`, `_aspect_gap`,
  `_span` — integers in, `(x, y, cols, rows)` out, beside `clamp_*` and `cascade`, no Textual, no
  record touched. For every arrangement it returns: in bounds, no two cells sharing a square, the
  union *exactly* the layer (the remainder of an uneven division lands on the leading cells, and a
  short last row is stretched to the full width — the stretch is what makes coverage exact instead of
  leaving a dead strip), and every cell ≥ the floor it was given. The cases the gate names are
  defined, not incidental: `count <= 0` → `[]` (an empty tiled workspace is an empty layer, which is
  what gives minimise, close and restore somewhere deterministic to come back to); `count == 1` →
  the whole layer at any size and any shape request; `count >= 2` → row-major cells. The shape choice
  uses cross-multiplication against `AUTOMATIC_CELL_ASPECT = (2, 1)` — square-ish *on screen*, since
  a glyph cell is about 1:2 — so no float comparison decides a layout.
- **Refusal, taken literally: the limitation is said, never drawn.** When no column count can give
  every window its minimum (`count > grid_capacity`) the answer is `None` and nothing is applied.
  That follows the convention the same file already encodes — `clamp_size` floors at a window's own
  minimum *even when the desktop is smaller* — so "the floor is not tradeable against the
  arrangement" is honoured, not inverted. `set_layout` therefore refuses a toggle whole (mode
  unchanged, no geometry touched) and the shell names both numbers from `manager.tiling_fit()`: five
  windows at the 80×24 floor is arithmetic, not taste. A *mid-session* overflow cannot be refused
  (the user's window opened), so there the mode stays, the last valid cells stay, and the shell says
  it once — edge-triggered in `_watch_tiling`, not per event.
- **Capacity is asserted as the exact boundary, not described.** `grid_capacity = ⌊cols/min_cols⌋ ×
  ⌊rows/min_rows⌋` is tested at eleven layer sizes (80×22 → 200×58, including the wide-short 200×22
  and the tall-narrow 80×58 corners): every count up to it tiles with all four invariants, every
  count above it is refused, at every shape the keys can reach. `tile_floor()` takes the *largest*
  minimum in the placed set, so an `AppSpec.min_size` override on one app cannot be undercut by the
  arrangement of the others.
- **Tile order is not z-order, and it had to be that way.** The manager keeps its own
  `list[record_id]`: §4's raise-on-focus is a *stacking* operation and must not reshuffle an
  arrangement, and in a grid there is nothing to raise over anything. So `focus()` never re-tiles
  (gate 2's "focusing where the arrangement requires it" is an empty set here, measured), `tab` still
  walks the windows, and swap/cycle are permutations of a list — no `move_child` dance around hidden
  windows, which is exactly what P7's §4 amendment forbids. **Insertion rule: a new window joins the
  end of the order**, so opening never moves what is already placed, and the rectangle it returns to
  is the cascade slot it was mounted at.
- **The swap keys clamp at the ends of the set instead of wrapping** — measured on the wire, where
  the newest window (last cell, and the active one) pressed "swap forward" and moved nothing, then
  "swap back" moved it, and reversing it landed the window home. A wrap would make a press at the
  edge look like a jump across the desktop.
- **`floating_geometry` is §4's maximise cache pattern, and the two had to be kept from fighting.**
  The tiler writes the field once, on the rectangle it first overrides; leaving tiling replays every
  one exactly and clears them, so gate 3 is a replay, not a re-cascade. A window *maximised while
  tiled* is the case that would corrupt a saved geometry: it is excluded from the placement (§4's
  maximised geometry *is* the layer), its cache survives the maximise untouched, and on the way out of
  tiling the cached rectangle is handed to `restore_geometry` rather than painted over a maximised
  window — so collapsing the maximise afterwards lands on the floating slot, §4's own contract intact.
  The same loop also re-fills a maximised window against a *new* layer on resize, which the pre-P20
  clamp path could not do (its `maximise` call returns False for an already-maximised record — a
  pre-existing quirk, left exactly as it was in floating mode and answered for only under tiling).
- **The shape knob is a count, not a fraction — and the request is remembered while the answer obeys
  the floor.** `columns=None` is the automatic shape; the ratio keys pin it ±1 from where it stands.
  Because `grid_columns` only ever answers with a *legal* count, a key press cannot walk a cell below
  the floor and a ± pair round-trips (an automatic 3 asks 4 and back; a wild 40 clamps to 3). A pinned
  count survives a resize that makes it unreachable and returns when the terminal grows. **Leaving
  tiling forgets the pin** — the shape belongs to the arrangement, not to the desktop — which is also
  the documented way back to automatic.
- **Resize stayed on §7's existing threshold-gated path, and the numbers are the proof.**
  `clamp_all_to_area()` *is* the reflow for the workspace on screen (its cells are inside the new
  area by construction, so the per-window clamp has nothing left to add) while every other workspace
  keeps P1's pass exactly as written; `retile()` applies only rectangles that differ. Measured inside
  one running app, 5 windows at 120×40, 40 events each, across two clean runs: floating clamp
  **0.67–0.85 ms/event**, re-tile with nothing to move **0.03–0.09 ms/event**, re-tile with a moving
  area **0.09–0.36 ms/event** — a re-tile is *cheaper* than the clamp it replaces, and three to four
  orders of magnitude under Textual's 500 ms slow-callback boundary. The assertion is on the absolute
  cost and on the *behaviour* (an unchanged grid performs zero geometry writes); the ordering of two
  sub-millisecond timings is deliberately not asserted, because under a loaded suite that comparison
  is noise — it failed exactly that way once, and relaxing a gate is not how it gets fixed.
  No threshold was loosened: a storm that crosses nothing leaves `size_actions` empty and the screen
  stack one deep, one crossing costs exactly one push, ten identical events cost zero publishes and
  zero writes, and the window count never moves because tiling mounts and unmounts nothing.
- **Hidden workspaces cost nothing until they are shown.** Only the workspace on screen is re-tiled;
  a tiled workspace that is not showing keeps its cells, is re-laid out on the way in by the existing
  `switch_workspace → clamp_all_to_area` path, and its minimised members keep their slot in the order
  so they come back into the same place. §4's/§7's `display:none` mechanism is reused unchanged.
- **Keys: six chords, all classic, all priority, all paid for.** `ctrl+shift+home` toggle ·
  `pageup`/`pagedown` one more/fewer column · `up`/`down` swap this window back/forward · `end` cycle
  every window's cell. Each is the xterm `CSI 1;6<final>` / `CSI 5;6~` / `CSI 6;6~` encoding of
  Ctrl+Shift with a navigation key (modifier 6 = shift+ctrl) — the family the workspace pair
  (`5;5~`/`6;5~`) and P18's editor chords (`1;5H`/`1;5F`) already ship on, each mapped by 8.2.8's own
  ANSI table to exactly one key name, and claimed by nothing in `Input`, `TextArea`, `DataTable`,
  `Tree`, `ListView`, `DirectoryTree`, `Select`, `ScrollableContainer` or any nhsd view (a test walks
  every one of those binding tables to keep it true). `Ctrl+Shift+letter` was avoided entirely: on a
  classic wire a shifted control letter is indistinguishable from its unshifted form, which is the
  §0 P6 lesson that already moved `alt+1..9`. The cost of `priority` is named rather than hidden:
  while nhsd runs, a terminal *child* does not receive these six — the trade P7 took for
  `ctrl+pageup` and P8 for `ctrl+delete`.
- **The session file grew one optional field and kept its old shape.** `version` goes 1 → 2 for
  `layouts`, and — §6's `overrides_of` rule for the config file applied to state — the key is written
  only when some workspace deviates from `shell.layout`, so an all-floating desktop still writes
  exactly `{version, workspace, windows}` and P7's "the file carries only the documented shape" test
  stands unmodified. Per-window `x/y/cols/rows` carries `floating_geometry or geometry`: the
  rectangles to return to, since a grid cell is derivable from the mode plus the layer while a
  floating slot is not — that is what lets a tiled session restart tiled *and* still float back to
  where it was. An unknown `mode` degrades to `floating` with a warning exactly as an unknown window
  `state` does; a bad `columns` loses only the pin; one bad element never eats the window list; a
  newer version is still read for what it describes; and a hand-written pre-P20 file loads with **no
  warning at all** (gate 5). `set_default_layout` re-seeds only the workspaces nobody toggled, so a
  settings edit never quietly untiles a hand-tiled one.
- **Geometry evidence came from a real child process, not from pixels.** The harness types
  `stty size > <file>` into the shell inside the embedded terminal and reads the file: that is the
  winsize the kernel gave a live process, and nhsd sets it only from a window's content area, so the
  `(10, 48)` the shell reported *is* the model's prediction for five windows in a 100×30 layer, the
  ratio keys moved it to `(5, 98)` and back, the cycle and swap walked it through other legal cells,
  and floating again returned the exact `(7, 46)` of the pre-tiling 48×12 window — while the session
  file's five rectangles came back byte-equal and a corner grab at the window's *pre-tiling*
  coordinates still resized it, so the position was back as well as the size. The same probe doubles
  as the focus oracle (the file only appears when a shell receives the line), so the harness never
  assumes which window owns the keyboard.
- **Two things the wire taught, both recorded against later phases.** (1) A taskbar `· tiled` marker
  was built, taken to the pty, and **removed**: `#window-buttons` is the strip's only `1fr` child, so
  every word appended to the auto-sized hint line is a cell taken from the window buttons — at 100
  columns the row already showed one truncated button, and the marker erased it outright (which also
  made the taskbar-restore click unreachable on the wire, caught only by the real run). The mode is
  now said by the key help, by the refusal notification and by the session file; a test pins the hint
  line byte-identical tiled or floating, and the squeeze itself is recorded for §11 P23. (2) Cycling
  *backwards* (`shift+tab`) ping-pongs between the last two windows, because raise-on-focus rewrites
  the z-order `cycle` walks; P1's forward contract visits every window and is untouched, so the
  asymmetry is recorded for P23 rather than quietly fixed inside this phase.
- **The only failures in the full runs are the box's, and they are not this phase's.** `make test` at
  1561 tests, run clean and alone twice: 1560 and 1559 passing, with the failures landing on
  load-sensitive p95 gates from earlier phases — §11 P6's `LargeFileTest` / `SearchReplacePerfTest`
  (526–576 ms against Textual's 500 ms boundary on a 5 MB file) and §11 P12's 5 MB terminal-replay
  gate. Each passes when run on its own (verified: `LargeFileTest` 4.3 s OK, `SearchReplacePerfTest`
  OK, `TerminalReplayP95Test` 11.9 s OK at 19–20 ms p95), the failing set moved between runs, and the
  same family failed the *pre-P20* baseline the same way when the machine was busy — this is a
  single-core SBC sharing itself with the suite. No P20 test failed in either run, and no threshold
  was loosened: a floating workspace short-circuits `retile()` on one dict lookup, so nothing here is
  on those paths. Recorded rather than re-run until lucky.
