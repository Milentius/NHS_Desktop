# P19 — Widget/dashboard framework *(delivered)*

> **Status: delivered (2026-10-12).** Was "proposed (2026-10-08)" — the phase plan below is kept
> as written (§11/§0 discipline), with the delivered note and the implementation addendum
> appended. Verification (2026-10-12): the headless suite is green at **1495 tests**
> (working-tree baseline at phase start: 1437) — `tests/test_metric.py` 14,
> `tests/test_dashboard.py` 39, `tests/test_architecture.py::WidgetMetricRuleTest` 5 added,
> everything else unmodified. `widgets/metric.py` is present with **two real consumers**
> enforced by that architecture test (P2's "not built" expectation replaced by its earned
> form, exactly as §2's own rule foresaw); P2's System-app tests in `tests/test_apps.py`
> (59) pass **unmodified** through the extraction (gate 1); the dashboard renders at both
> required pairs (80×24 / 100×30) and clamps to the 32×8 minimum (every live-desktop case
> runs at both sizes); the unchanged-sample control proves zero tile writes on a no-change
> delivery, and the static + behavioural guards prove **no new interval, poll loop,
> subprocess or service** (P13's assertion style); the 150-cycle long run proves the
> sparkline ring, the widget/child counts, the signal callbacks and even fds/threads stay
> fixed, and close/reopen releases the subscription. Dependencies unchanged
> (`textual==8.2.8`, `rich==15.0.0`); the CLI remains exactly four flags; no new settings
> key; no key chord invented (the palette is the door). §13's compositor/plugin decisions
> stay parked, unchanged by this phase. **Real-PTY spot run (7/7):** `pty.openpty()` at
> 100×30, `TERM=xterm`, throwaway `$HOME`/XDG (P13's harness law), the desktop booted,
> `ctrl+p` + typed `dash` + enter opened the Dashboard through the palette door, all six
> tile labels (`cpu load mem disk up net`) appeared in the painted stream, the sweep tick
> kept repainting **with no keystrokes**, `q` exited 0, the slave termios came back
> byte-identical to the pre-session baseline, and no `nhsd` process survived.

**Provenance:** §11 P8 item "widget/dashboard framework"; §2's standing note that
`widgets/metric.py` was *not built in P2* because "a second consumer decides if this file
exists" — **this phase is that second consumer**, which is §2's own rule granting existence.
§13's "compositor-like effects" stays parked: the framework ships without cosmetics.

## Objective

Promote the one-off metric presentation into a genuinely reusable widget set, and compose a
dashboard app from it — proving the "widgets" idea with the data services already provide, and
adding no new data sources.

## Scope

- `widgets/metric.py`: extract the sparkline/digits presentation from
  `apps/system/view.py` into a reusable widget (the §2 condition: two real consumers —
  `apps/system` and the dashboard — or the file does not exist; both are in this phase).
- `apps/dashboard` (or a mode of `apps/system`, decided in-phase; ≤3 files): a composed view of
  cpu / load / memory / disk / uptime / network tiles, fed **only** from `SystemService`'s
  existing cached snapshots and signals — no new polling, no new subprocesses, no new service.
- Tiles are declarative (a small list of (name, source-key) entries), not a scripting surface —
  data-driven layout, no widget-plugin API (§13 keeps that parked; §1 rejects the framework-creep
  alternatives).
- The dashboard obeys §4 geometry (min sizes, clamping) and the §8 update-interval table (same
  source cadences; sparkline ring buffers stay fixed-size).

## Components / files likely involved

`widgets/metric.py` (finally earned), `apps/dashboard/*` or `apps/system/view.py` restructure,
`apps/registry.py` line, `tests/`.

## Prerequisites

P1 (geometry), P2 (`02-services-and-first-apps.md`: `SystemService` snapshots + signals +
Sparkline), P13 (its notification count is a natural tile *later*, not a blocker), §8 rules.

## Explicit non-goals

- **No third-party/custom widgets, no entry points** — the tile list is compiled-in data; §13's
  plugin-system condition ("until a real third party exists") is unchanged and recorded.
- No transparency/animation/custom drawing beyond what `Sparkline`/`Digits` already do (§13
  compositor effects parked).
- No new metrics (no network daemon, no temperature probing) — presentation over P2's data only.
- No panel-resident widgets (panel stays one `set_interval`, §8); the dashboard is a window.

## Acceptance gate

1. `widgets/metric.py` has ≥2 consumers (architecture test enforces §2's rule, replacing the
   P2-era "not built" note with the earned one); `apps/system`'s existing tests pass unmodified
   through the refactor (behaviour-preserving extraction).
2. The dashboard renders at 80×24, clamps at min window sizes, and adds **no new interval or
   poll loop** (asserted — every tile reads the existing signals; diff-before-signal: an
   unchanged sample repainted nothing, P2's control-test style).
3. A long run (existing soak-style test) shows fixed ring-buffer sizes and no widget growth
   (§8 structural rule; the sparkline history bound is proven, not assumed).
4. Registry/boundary/dependency tests green; no new dependency; CHANGELOG line.

## Testing / validation expectations

Headless render/resize tests at both size pairs; the "no new interval" guard mirrors P13's
assertion style; refactor guarded by leaving P2's system tests untouched.

## Read before implementing

`02-services-and-first-apps.md` (§5 + P2 addendum — including the `metric.py` "not built" note it
supersedes), `architecture-and-layout.md` (§2 widget rules, §1 rejections), `performance.md` (§8).

## Relationship to other phases

Independent of the terminal project and of P14–P18. P23's integration sweep is where the
dashboard joins the whole-desktop scenario. Placed after the higher-value deferred features
because "nice desktop" ranks below "missing promised capability".

## P19 implementation addendum (verified in `.venv` against real input, 2026-10-12)

Facts P19 measured — headless against textual 8.2.8 on this box. Each changed how a part of
the phase was built or recorded.

- **The decision §11 P19 left in-phase: standalone app, not a System-app mode.** Three
  architecture-named reasons: (1) §3's `AppSpec` is the whole contract and P7's session
  persists windows *by app id* — a "mode" has no id to save, restore, or singleton-focus;
  (2) the gate pins P2's System tests as the refactor guard **unmodified**, and a mode would
  edit the very view they pin — the extraction into `widgets/metric.py` keeps them honest
  instead; (3) the phase exists to prove the widget idea *by composition*: a second
  application built from the shared widgets is the proof, and a mode inside the first
  consumer would have composed nothing. `apps/dashboard` shipped as two files (§2 cap: 3).
- **§2's rule executed literally: the file exists because two real apps use it.**
  `widgets/metric.py` holds `MetricSparkline` (Textual's `Sparkline` + P2's
  `summary_function=max` convention + diff-before-write), `MetricTile` (one labelled value
  line, diff-before-write), and the three formatters P2 had kept as private helpers of
  `apps/system/view.py` (`format_load` / `format_rate` / `format_uptime`, moved verbatim so
  the dashboard says the System app's words for the same numbers). `WidgetMetricRuleTest`
  in `tests/test_architecture.py` scans every runtime import of the module and requires both
  `nhsd/apps/system/view.py` *and* `nhsd/apps/dashboard/view.py` among the consumers — the
  earned form of the rule, with its own probe file proving the detector fires on any import
  spelling (absolute, dotted, relative). P2's "not built" note stays in `02-services-and-first-apps.md`
  as the history that produced this rule; nothing was rewritten, only *superseded by the
  rule's own condition*, exactly as §2 worded it.
- **The extraction is byte-preserving where it matters.** `format_metrics` keeps its exact
  strings (`?  ?  ?` for no load triple, `1.0K/s` rates, `1d 1h 1m`, the "no sample taken
  yet" dim line), `#system-metrics` and `#system-spark` keep their ids (the inner
  `Sparkline` now lives inside the shared widget — `query_one("#system-spark", Sparkline)`
  still finds it, and P2's tests that assert exactly that ran unmodified and green), and the
  one blank line the old `#system-spark` margin produced is produced by the widget's own
  `margin-top: 1` instead. The `paints` counter still counts *signal* DOM writes only.
- **`Digits` was measured and deliberately not used, and that is a recorded decision, not an
  omission.** §2's tree line calls metric.py "Sparkline/Digits helpers", but Textual 8.2.8's
  `Digits.get_content_height` returns **3** (a three-row half-block font) and its glyph set is
  `" 0123456789+-^x:ABCDEF$£€()"` — no `%`, no unit letters (`K/M/G`), no `d/h/m` — so it can
  neither render the snapshot's actual value strings nor fit a one-line tile inside the
  5-content-row minimum window. The Sparkline half of the line was reused exactly where it was
  already used; the digits half ships as `MetricTile`, a one-line diffing `Static`. P2's
  System view never used `Digits` either; nothing changed visually anywhere.
- **Tile → source mapping, against the real `SystemSnapshot` schema (no invented fields):**

  | tile | source key | actual fields read | state notes |
  |---|---|---|---|
  | `cpu` | `cpu` | `cpu_percent` | `?` until a *previous* `/proc/stat` sample exists — §5's semantics, shown not hidden |
  | `load` | `load` | `load[0]` (1-minute) | the triple needs ~20 columns; the tile cell is ~15 at the minimum window. Full triple stays in the System app — documented width limitation, not missing data |
  | `mem` | `memory` | `memory_available` / `memory_total` | human-bytes wording shared with `format_metrics` |
  | `disk` | `disk` | `disks[0]` (the service's default mount list is `/` only) | a configured multi-mount list folds to the first entry here (every mount is listed by the System app); an unreadable mount shows the kernel error word, `[yellow]`-marked, escaped |
  | `up` | `uptime` | `uptime_seconds` | via the shared `format_uptime` |
  | `net` | `network` | `net_rx_rate` / `net_tx_rate` | `?` until the second sample makes a delta computable (the service's own rule); totals are counters, not a tile trend |

  `TILES` is a compiled-in tuple of `(label, source-key)` and `_READERS` a dict key → pure
  reader — no scripting surface, no entry points, no plugin API, nothing user-editable (§1's
  rejections, §13's parked plugin rule unchanged). `tile_value(key, snapshot)` is module-level
  and pure so the mapping is asserted without a mounted widget, the way `format_metrics`
  always was.
- **Update semantics, pinned at three layers.** The view subscribes to `system_changed` in
  `on_mount` and unsubscribes in `on_unmount` — P2's exact lifecycle; composes from the
  cached `service.snapshot` so a sample taken *before* the window opens is on screen *at*
  open; delivers per-tile diff on the signal callback. The service's own diff-before-publish
  (`display_key`, the project's definition of a *meaningful* change) is untouched, so the
  unchanged-sample control test asserts both halves: four further identical ticks **publish
  nothing** (delivery list empty) *and* a hand-republished identical snapshot writes **zero
  tiles** — while a single `meminfo` change writes exactly **one** tile (per-tile `writes`
  counters, the CPU sparkline and the other five tiles provably untouched). P2's own
  `test_an_unchanged_sample_does_not_repaint` still passes unmodified alongside it.
- **The "no new interval" claim is guarded the way P13 guards the tray — statically and
  behaviourally.** Static: `WidgetMetricRuleTest` AST-scans `widgets/metric.py` and
  `apps/dashboard/*.py` for `set_interval`/`set_timer`/`set_repeating_timer`/`run_worker`/
  `run_async`/`create_task`/`to_thread`/`create_subprocess_*` calls and for
  `asyncio`/`subprocess`/`threading` imports — zero offences allowed, with a probe file
  stuffed with every forbidden shape proving the detector fires. Behavioural: with the
  dashboard open and twelve samples driven through the service, the workspace's timer-name
  set never grows (the two shipped intervals unchanged — P13's pin, re-ran green — plus
  Textual's own repaint timer, which predates this phase), `workspace.samples`/`ticks` never
  move while tiles repaint, and the view's own `MessagePump._timers` stays empty. Opening the
  dashboard does not duplicate polling: the service is one object shared by both views, and
  the sweep is the desktop's single existing interval.
- **Geometry, measured at both required pairs.** Every live-desktop case runs twice — at the
  80×24 floor and at 100×30 — through the real registry door (`open_app`, palette, taskbar).
  Asserted: window inside the area at open; `apply_desired(…, 5, 3)` clamps to exactly
  32×8 (`MINIMUM_SIZE`, never below, never negative, content stays positive and the tiles
  still repaint on a signal at that floor); a terminal shrink (100×30 → 85×27) re-clamps the
  window fully inside the new area; below the floor (79×23) `TooSmallScreen` owns the screen
  and the dashboard simply is not there — crossing back to 80×24 opens it normally (the §4
  "replace, do not degrade" rule needed no dashboard-specific code because no window mounts
  down there). Tile readability at the floor: all six value strings fit the ~15-column cell
  for ordinary numbers by construction; anything longer clips inside a height-1 `Static` —
  clipped, never wrapped, never a layout error (a documented cosmetic limit at extreme
  widths, e.g. two 7-character byte-rate mantissas).
- **The long run measures, it does not infer.** A 150-cycle soak drives a *changing* signal
  every tick (alternating `/proc/stat` deltas against a fixed-maxlen ring of 5): every cycle
  asserts `len(cpu_history) ≤ 5`, `cpu_history.maxlen == 5`, the sparkline's own shown
  history ≤ 5, and constant counts of tiles (6), rows (3), view children, signal subscriber
  *nodes* **and callback entries** (a re-subscribe per update would fail here), plus zero
  view timers; across the whole run thread count and `/proc/self/fd` count (P12's soak
  metrics) stay at their post-warm-up baseline — the executor thread the first disk read
  spawns is a one-time constant, so the baseline is taken after priming, and the assertion is
  that the remaining 149 ticks add nothing. When the ring fills with equal values the
  sparkline's total writes stop (≤ 6 for the run: the five fill steps, not 150 ticks).
  Close/reopen: subscriptions go 1 → 0 → 1, the reopened view is a fresh object that paints,
  and it owns no timers.
- **The wire check answered §11's standing question for this phase.** A real-pty run
  (`pty.openpty()`, 100×30, `TERM=xterm`, isolated `$HOME` per P13's harness law) opened the
  Dashboard from the palette over raw bytes — `ctrl+p`, typed `dash`, one `enter` (measured:
  one enter selects *and* runs a unique palette hit on the live wire; the headless "press
  enter until the palette closes" habit is a harness artefact) — painted all six tile labels
  on the real screen, kept repainting them from the sweep tick with **no keystrokes at all**
  (the signal route, seen as bytes on an actual terminal), and `q` exited 0 with the slave
  termios returned exactly to the pre-session baseline and no surviving process. 7/7 checks.
- **What the extraction left untouched, deliberately:** `SystemService`'s schema, cadences and
  `display_key`; the panel's single `set_interval` model; the CLI; `settings.py` (no new key —
  the dashboard renders fields already sampled); P2's `tests/test_apps.py` and
  `tests/test_system.py` (unmodified, green); every other app. P13's notification count stays
  the *later* addition its phase recorded — not a tile today.
- **Recorded limits (honest list):** 1-minute load only on the tile (width); multi-mount disk
  folds to the first mount (width); `net` prints rates without the `/s` suffix on the tile
  (width; the full wording is the System app's line); extreme values clip at the 32-column
  floor rather than reflow; the dashboard has no keyboard chord — the palette is its door
  (the `packages` precedent, §14 owns the keyboard); and the widget keeps the *given*
  history's bound rather than inventing one of its own (the service's deque is the single
  ring — a second buffer would be a second truth).
