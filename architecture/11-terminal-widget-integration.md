# P11 — Terminal widget integration *(delivered — terminal project, part 2 of 3)*

> **Status: delivered 2026-10-09.** Was "proposed (2026-10-08)" — the phase plan below is kept
> as written (§11/§0 discipline), with the delivered note, the phase's own contracts (the
> key-forwarding matrix, the capability tiers, the scrollback bound) and the implementation
> addendum appended. `§n` references point to the original document, kept outside the repo at
> `~/projects/architecture.md`; see `README.md`.
>
> **Verification status (2026-10-10): complete, all gates green.** The full real-pty sweep ran
> end to end on this box — **RESULT: all real-pty checks passed**, 162 PASS / 0 FAIL across
> checks 1–143, the P11 section **115–143** (29 numbered: 13 per required `TERM` × 2 + 3 on the
> 5b-lite session, plus per-session restore and final zero-zombie checks). Harness fd accounting
> printed flat across both P11 sessions (`4 → 4`), and the mid-session leak checks (fds/threads
> around open/resize/flood/close cycles) passed inside each. `--p11-only` reruns the P11 range
> alone. The complete headless suite is green too: **966 tests OK** (2026-10-10, this box),
> including the gate-2 replay + its paired control and both faces of the P7 window contract.

**Provenance:** original §5 "Real path" — "`pty.openpty()` + `loop.add_reader` … `termios` raw
mode, `TIOCSWINSZ` on resize" (the pty/reaping half already shipped in P7's `launch_pty`
machinery; this phase adds the screen-model half); §11 P5 5b.

## Objective

Make `apps/terminal` render the P10 screen model inside its window, so full-screen programs
work *as window content* — the outcome §13 called "a project in itself", now wired to the pty
plumbing P7 already proved.

## Scope

- Feed the existing pty reader bytes into the P10 parser; render model rows through one bounded
  widget path (rows = cells; §8: never per-cell widgets; repaint at most once per frame,
  diff-before-signal style).
- Keyboard → child stdin: full key encoding honesty per the P6/P7 lessons (classic bytes the wire
  can actually express; app-cursor-keys etc. per the P10 subset table); no binding is claimed
  below the terminal window that the desktop has promised globally unless priority-resolved and
  pty-proven.
- Resize → `TIOCSWINSZ` (plumbing exists from P7) → model reflow/resize per its own rules.
- Colour: child output attrs pass through, **downgraded to the §6 capability tier** — truecolour
  only when detected; nothing raw-RGB at `TERM=xterm`.
- Scrollback: fixed ring buffer (size recorded in the phase docs), bounded.
- 5b-lite behaviour (line mode) remains the honest fallback where the model is not started —
  decide in-phase whether it stays shipped or becomes a config path; either way `TERM=dumb`-style
  cooperative programs keep working.

## Components / files likely involved

`apps/terminal/view.py` (the change site), `nhsd/term/` (consumed, not modified unless a bug is
found — fixes carry their own regression tests), possibly `services/launcher.py` touches kept to
zero (the P7 API should already suffice; verify first).

## Prerequisites

**P10 gate green.** P7 pty machinery (`07-lifecycle-workspaces-session-terminal.md`).

## Explicit non-goals

- No conformance sweep against recorded fixtures (P12); no OSC 52 from children yet (P12);
  no mouse-report forwarding; no sixel; no tmux-pane scraping (permanently rejected by §5).
- No new dependencies. No changes to the WM/session schema in this phase.

## Acceptance gate

1. Real pty, both required `TERM`s: `vim` opens a recognizable editor screen (assert on model
  rows: title bar line, tilde column, typed text lands — not pixels), `htop` repaints, resize
  mid-run changes the size the child sees, `exit`/`ctrl+w` closes and the child group is gone
  (no zombies, fds flat — the standing P7 checks).
2. A 5 MB escape-heavy replay drives the widget without p95 loop reaction exceeding
  `SLOW_THRESHOLD` (§8 gate style from P2/P4/P6: paired control test that *can* fail).
3. Session/quit paths unchanged and green: the terminal window behaves like the P7 one for the
  dirty-veto, workspaces, and `display:none` visibility (P7's `remove()` lesson respected).
4. Headless suite extended (parser-fed render tests); dependencies unchanged.

## Testing / validation expectations

pty harness additions with numbered checks (continue the 82+ sweep); every key path tested over
the real wire — `pilot.press` is not evidence of a working key (P6/P7 lesson, recorded again).

## Read before implementing

`10-terminal-screen-model.md` (the subset contract), `07-lifecycle-workspaces-session-terminal.md`
(§7 + P7 pty facts), `05-terminal-external-programs.md` (5a/5b history), `performance.md` (§8),
`06-editor-settings-theme.md` (P6 colour-tier facts).

## Relationship to other phases

Consumes P10, hands off to P12 (hardening). P9 (clipboard) can precede or follow; P12 connects
child-emitted OSC 52 to P9's wire plumbing.

---

## P11 delivered (2026-10-09)

All four acceptance criteria met, each shown by the gate's own mechanism. What shipped:

* **`apps/terminal/surface.py` — `ScreenSurface`**: the model as *one* widget. One `Strip` per
  row (rows are cells, never per-cell widgets — pinned by a test that counts the surface's
  children: zero); diff-before-signal via the model's own `snapshot()` compared to what was
  last shown (unchanged bytes never call `refresh()`; Textual coalesces the refreshes that
  *are* made — "at most once per frame" is the framework's ceiling, used, not reinvented); the
  classic key encoder (§below); the fixed scrollback ring; the §6-tier colour renderer; the
  `?25`/`?1`/`?2`/`?2004` states honoured where P10 tracked them; a latched-model degrade path
  (notification + frozen readable screen + status, never a lost desktop, §6-style).
* **`apps/terminal/view.py`** — the window's second face. `terminal.mode` (`"screen"` default,
  `"line"` = the untouched P7 window) selects it at open; the screen face spawns the pty at the
  size the window record promises, feeds `parser.feed(bytes)` from the reader's sink, drives
  `TIOCSWINSZ` and `Screen.resize` in one synchronous step, carries the child's OSC title into
  `WindowRecord.title` (title bar + taskbar, via the new one-line `WindowManager.set_title`),
  and answers `take_responses()` back over the pty after every read. Lifecycle is P7's verbatim:
  `exit` closes through the session-end path, `ctrl+w` (the view's priority binding, unchanged)
  closes through the single path, `on_app_close` ends the group, failures stay a status line.
* **`services/launcher.py`** — the *minimum* the architecture allowed after verifying the P7 API
  was insufficient (the reader scrubbed escapes before any consumer could see them): three
  opt-in `launch_pty` keywords (`term`, `env_extra`, `on_bytes`) that reproduce P7 byte-for-byte
  when omitted (pinned by `test_line_mode_behaviour_is_untouched_by_the_raw_route`),
  `write_pty_bytes` (keys/responses are bytes, not lines), the `pty_raw` sink dropped by
  `close_pty` before teardown, and two fd-lifetime fixes the wire measured (§addendum).
  Argv still executes nowhere else; reaping, group-kill and the P7 gates are untouched.
* **Settings**: `terminal.mode` joins the schema as an enumerated key (`TERMINAL_MODES`,
  validated like every §6 choice: unknown → warning + reset to `screen`), the settings app
  cycles it as a row tagged **new window** — the honest consumer.
* **Tests**: `tests/test_term_widget.py` (35 parser-fed headless cases: render path, attributes
  surviving as data to the strip, cursor/focus rules, wrap invariance, alternate buffer, the
  key table, routing through real key events, DECCKM/bracketed paste, scrollback bounds, tiers,
  the model-failure latch, the 5b-lite fallback face); `tests/test_term_replay.py` (gate 2:
  5 MB escape-heavy replay through the real widget path with the `SLOW_THRESHOLD` p95 gate and
  its paired, demonstrably-failing control); `tests/test_terminal.py` (the whole P7 window
  contract now runs twice — `TerminalWindowLineModeTest` keeps every P7 assertion on the
  fallback face, `TerminalWindowScreenModeTest` re-runs the identical contract on the model
  face — plus the launcher's raw-route/child-env/byte-write cases); the pty harness continues
  the numbered sweep (checks 115–143, §gate evidence). Suite: **913 → 966 tests**, whole-suite
  green on this box; dependencies unchanged (`textual==8.2.8`, `rich==15.0.0`).

### The key-forwarding matrix (§11 P11's "full key encoding honesty", concretely)

Encodings taken from this box's `infocmp xterm-256color` (the instrument P10 used for its
charset table); unmodified keys land on the terminfo `k*` values, modified ones on the xterm
`CSI …;1;<mod>` family (`<mod>` = 1 + shift(1) + alt(2) + ctrl(4)). Every forwarded row is
proven over the real wire in the harness; the headless `pilot.press` routing pins only the
event→encoder path. *Forwarded:* every printable key as its UTF-8 text; `enter`→CR (what a real
terminal sends; the tty's ICRNL makes it a line for canonical readers — measured); `tab`→0x09;
`backspace`→0x7F (and `ctrl+h`→0x08 for programs claiming the legacy); `escape`→ESC immediate
(no timer-modals depend on it, §7); arrows/home/end as `CSI A–D/H/F`, **`SS3 O A–D/H/F` while the
child holds DECCKM (`?1`) on** — the model's state drives the flip; `insert/delete/pageup/
pagedown` and `f1`–`f12` in the xterm tilde/SS3 families with the modifier parameter where the
terminal would send one; `ctrl+<letter>`→0x01–0x1A and the classic control punctuation
(0x1C–0x1F — `ctrl+backslash` is 0x1C whatever a kitty name says, §0 P6); `alt+<key>`→ESC+key
(the classic meta shape; §7's lesson that a plain terminal may deliver only the bare key
stands — the harness is the judge); paste framed with `CSI 200~ … 201~` **only when the child
asked for `?2004`**. *Not forwarded, by rule:* `ctrl+w` (the WM's close chord, priority-resolved
since P6), `ctrl+delete` (P8 session menu), `ctrl+pageup`/`ctrl+pagedown` (workspaces, priority),
`shift+tab` (the desktop's reverse window cycle) and every palette/app key the screen binds
*above* the window (`ctrl+p` etc. — priority checks run before a focused widget sees the key).
`shift+pageup/pagedown/home/end` are the surface's own scrollback navigation, consumed before the
encoder; at the ring's edges they bubble instead. *The printable keys, concretely:* the app binds
`q` at `priority=True`, and 8.2.8 runs priority bindings before the focused widget — so a plain
`Widget` surface would lose every `q` to the desktop quit (measured: vim's `:wq` closed NHSD, the
word "quit" never reached the child). `ScreenSurface` therefore overrides `check_consume_key` to
claim printable characters, exactly as the line-mode `Input` and the editor `TextArea` already do;
the key then leaves the app's binding map and arrives at the surface to be encoded. *Recorded
limits, not pretended at:* modified
application-keypad keys have no classic shape (returned unforwarded); 8.2.8's classic decoder
delivers no `numpad*` names at all (measured — none exist in `keys.py`), so DECKPAM is honoured
in the encoder for clients that *can* deliver the names (kitty-protocol, headless pilots) and
the mode is kept, not invented; `alt+enter` likewise has no classic bytes and bubbles.

### The capability tiers (§11 P11 Scope ∩ §11 P10's `TERM` decision)

P10 recorded `TERM = xterm-256color` as **the model's claim ceiling** and left the tiering to
P11 — "the §6 capability downgrade … is a *renderer* rule (P11); the model stores everything".
The conflict resolves explicitly, per tier of the *host* terminal (the theme service's detected
`Capability`, `theme.color_system` override included — never `TERM` alone, §7):

| host tier | child `TERM` | `COLORTERM` | renderer |
| --- | --- | --- | --- |
| truecolour | `xterm-256color` (the model's claim) | `truecolor` | palette indices travel as indices; truecolour passes through |
| 256 | `xterm-256color` | *(unset)* | palette indices travel; **RGB is downgraded to the nearest of the 256 — nothing raw-RGB on a 256 wire (P6's standing rule, applied to the child's paints)** |
| 8/16 | `xterm` (a strict subset of the same family's claims — line-drawing, addressing, alt-screen all still honoured) | *(unset)* | everything lands on the nearest of the 16 ANSI colours; the child never even emits what cannot be shown |
| mono | `xterm` | *(unset)* | colours drop; styles remain |

The model still *stores* what the child asked for (indices as indices, RGB tagged); the tier
decision happens once, in the renderer's `Attrs → Style` map, cached under the P10 width-cache
rule. The child claim is computed once per session (`child_terminal`, shown in the status line —
`7×46 · xterm→8-colour` — so "the UI looks wrong over ssh" is answerable by reading the window,
§7's `capabilities` idea surfaced where it is used). `nhsd.term` itself is unchanged: this is
*consumption* of P10's contract, not amendment of it.

### Scrollback, and the 5b-lite decision

The ring is **2000 rows**, fixed (`SCROLLBACK_ROWS`, §11 P11: "size recorded in the phase
docs"), fed through the model's documented `scroll_out_hook` and **main-screen only** — the
alternate screen is a program's canvas and none of that is the user's history (xterm's own rule;
pinned: 20 alt-screen scrolls leave the ring untouched). Ring rows are tuples of the model's
frozen cells, so a row costs a column-width pointer array; rows captured before a resize keep
their width and pad/truncate at render (P10's no-reflow rule). `shift+PageUp/PageDown` page it,
`shift+Home/End` jump it, any forwarded key snaps back to live (xterm's behaviour), and new
output never moves a parked view. The queue in front of the parser is bounded by `PENDING_CAP`
(1 MiB) with a synchronous bounded drain — bytes are never dropped to keep a cap (a partial
sequence would corrupt the stream); the cap exists to make a hung loop *backpressure*, not lose.

**5b-lite stays shipped** — as the config path it was always going to be: `terminal.mode =
"line"` opens the P7 window to the byte (log, Input, `TERM=dumb`), the whole P7 window contract
runs green against both faces, and §11 P11's cooperative-programs clause is proven on the real
wire (the 5b-lite harness session: `echo $TERM` → `dumb`, vim bounded *as content*, clean quit).
The model face needs no fallback ladder for dumb programs either — plain-line children simply
print lines and the model renders lines (that is what `ls` is to a terminal) — but the fallback
matters to *sessions that must not parse at all* (serial-console habits, `TERM=dumb` programs
that behave differently), and a shipped path is honest; a deleted one is a promise broken.

### Gate evidence (each criterion, how it was proven)

1. **Real pty, both required `TERM`s** (harness `--p11-only`, 29 numbered checks 115–143 — all
   green on the full 2026-10-10 sweep): under a `TERM=xterm` desktop *and* a
   `TERM=xterm-256color` desktop, `vim` opens with its status line (`"p11-sample.txt"`) and tilde
   column **asserted on rendered model rows** (never pixels), typed text lands on the screen and
   on disk after `:wq` — which is the check that caught the priority-`q` ownership bug below;
   `htop` repaints (at the test window's width its function bar reads up to `F8` — measured; the
   needle is `F1Help`) and `q` returns the main screen; a window resize mid-run changes the size
   **the child itself reports** (`stty size` before/after over the wire: 7×46 → 17×64);
   `exit` closes the window with no surviving shell (scoped to *this* desktop's children) and the
   palette taking keys, `ctrl+w` ends a running `sleep` group with zero zombies; the child's
   `TERM` is the tier's claim (`xterm` on the 8-colour desktop, `xterm-256color` on the 256 one)
   with no `COLORTERM` advertised; every key path is fed as real wire bytes and asserted *at the
   child*: plain arrows arrive as `ESC [ C`, and after the child enables DECCKM the same wire
   arrow arrives as `ESC O C` — the model state drove the encoder end to end, and the child's own
   `?1l` resets it back; the full table — text, CR, TAB, DEL, lone ESC, ctrl+A, `shift+up`, `F5`,
   CAN — lands byte-exact at a raw reader. Scrollback rows (`sb1`) appear only after `shift+PgUp`
   paging and vanish on `shift+End` (the check that caught the paint-signal bug). The wire
   5 MB replay (`cat` through the real widget path) leaves the desktop responsive — it re-opens
   its own window first, since the lifecycle checks closed it. Harness fd counts flat per session
   and no zombies at the end (the standing P7 checks). The headless suite mirrors
   every one of these over real ptys *inside* `run_test` (the window tests run real children),
   so CI asserts the mechanism even where the wire sweep is a manual gate.
2. **The 5 MB replay**: `tests/test_term_replay.py` writes the deterministic P10 benchmark
   corpus to a file, a **real child cats it through a real pty** into `TerminalView` (the same
   `_on_pty_bytes` sink the launcher calls), and measures the overshoot of a 5 ms heartbeat task
   while 5 MB of cursor-addressing, SGR, alternate-screen flips, OSC titles and CPR requests
   stream through the widget: **p95 20 ms against Textual's own `SLOW_THRESHOLD` = 500 ms** on
   this box (469–479 samples per run; end-to-end 0.57–0.61 MB/s, parser-bound as P10 measured). The
   paired control installs four `SLOW_THRESHOLD`+100 ms blocking callbacks through a timer and
   demands the same sampler notice — the measurement demonstrably can fail.
3. **P7 lifecycle green**: the `TerminalWindowTest` contract runs the whole P7 list — open,
   round-trip, `ctrl+w`, shell-exit close, failed-spawn visibility, the hidden-workspace keep-
   alive, taskbar absence, desktop-keys-after-close — **twice**, once per face; `test_session`,
   `test_survival`, `test_workspace`, `test_wm`, `test_registry` and `test_apps` pass unchanged
   (the dirty-veto, `display:none` visibility, `remove()` lesson, quit paths); `launcher.shutdown`
   and `shutdown_now` keep their kill-then-close ordering (the P11 fix made them *more* correct,
   pinned by the existing fd-flat checks).
4. **Headless parser-fed render tests + dependencies**: 35 new `test_term_widget` cases plus the
   mirrored window contract; `test_architecture`'s P10 purity gate still green (`nhsd/term`
   untouched and still importing nothing), the two-package stack unchanged, `make smoke` green;
   a new boundary test pins the *other* direction — the surface must not import `pty`/`asyncio`/
   `fcntl`/`termios` and the terminal's view+surface files stay free of `subprocess`/`fork`/
   `suspend`, so the process owner remains exactly one module.

## Deliberate non-goals and known limits (as shipped)

- No OSC 52 from children, no mouse-report forwarding, no sixel, no conformance sweep — P12's,
  unchanged from the plan. Child-emitted OSC lands in the ring and is **drained** every pump
  hop (P10: "the drainer is the bug"); titles are the only interpretation until P12 routes 52.
- The model's `bell_count` is tracked but not surfaced (no audio exists to honor — §7; a visual
  flash can join P12's polish list honestly).
- `?2026` (synchronized output) is *tracked* by the model and deliberately **not** used to defer
  repaints here: the pump already coalesces per frame and the cases where 2026 matters (huge
  atomic repaints) are exactly what the 5 MB replay measured as fine. Recorded, not ignored.
- Text selection/copy of *terminal content* is not wired to P9 (no selection UI yet — P12).
- `ctrl+w` inside a terminal window closes the window; a child that wants 0x17 must be given it
  by another chord. That is the desktop's P6/P7 promise standing, named not hidden.
- The window's own `ContentSwitch`: a running child may print before the first layout lands;
  the model starts at the record's promised size so early lines are painted, not scrolled into
  the ring (the §addendum bug P11 found and fixed).

## P11 implementation addendum (verified in `.venv` against real input, 2026-10-09)

Facts P11 measured — against textual 8.2.8 headless, against real ptys at both required
`TERM`s, and against real child processes on this box. Each changed how the phase was built.

- **The vanishing first line was a spawn-size bug, and the model made it visible.** P7 spawned
  the pty at a 1×20 placeholder and reclaimed the real size after layout; on a one-row grid a
  fast child's first `print()` is **scrolled off the model permanently** by its own newline —
  line mode could not lose it (the ring keeps lines), the screen model could (P10's resize rule
  keeps the *current* grid, and the vanished row lives only in the ring). Measured as
  intermittently-empty models whose pump had consumed everything correctly; fixed by spawning
  at the size the window record promises (and never letting a 0-sized region resize anything).
  Pinned by `test_initial_size_comes_from_the_window_record`.
- **A cancelled spawn must not free its fds into the next session** — and P7's line mode had
  been quietly eating that bug for exactly the same reason it hid the one above. CPython forks
  subprocesses on an internal worker thread; cancellation during `create_subprocess_exec`
  unwinds `launch_pty` while the *fork is still in flight*, and a `finally` that closes the
  master + slave frees the numbers — which the next `pty.openpty()` recycles, so the first
  reader callback of the *new* session is an EBADF/EIO and the session dies as `FAILED`.
  `launch_pty` now shields the in-flight spawn: cancellation waits for the handoff, then reaps
  the orphan itself (group-kill + close, `STOPPED`), so no fd is ever freed while the loop can
  still fire it. Reproduced at ~30% under headless load, fixed to 0/18 (the `test_closing_*`
  flake hunt; the control-side traces are what pinned the mechanism).
- **Close the master *after* signalling; tear down after the last read.** `close_pty`/
  `shutdown`/`shutdown_now` used to close the master before the group-kill: a child racing to
  its death prints a last line that lands on a closed/recycled number, and `_pty_teardown` set
  `pty_master = None` before `remove_reader(fd)` — for one loop turn a live selector pointed at
  a closed fd. The order is now: drop the sink, signal, then unregister and close, last. Same
  lesson as P7's "`remove()` is terminal": an fd number is not a handle, and the kernel recycles
  the number the moment you free it.
- **8.2.8 delivers `shift+pageup`/`shift+end` as named keys** — `\x1b[5;2~` and `\x1b[1;2F`
  decode through `_ANSI_SEQUENCES_KEYS` to exactly the names `_SCROLL_KEYS` listens for (the
  tilde-with-modifier table is complete in 8.2.8), so the ring chords need no special input
  handling on the wire. What *was* broken, and only the wire caught it: the diff-before-signal
  comparison treated the scroll offset as "focus/size churn" and skipped the paint — headless
  `render_line` answered the moved offset while the compositor never refreshed, so paging the
  ring showed nothing on a real terminal. The offset is content (the view draws a *different
  buffer* for the same model) and now belongs to the compared triple; the headless test gained
  a paint spy to pin it (the control without the fix: zero paints).
- **The app's priority `q` ate every printable `q` from the terminal — `check_consume_key`
  is the terminal's right to the keyboard.** 8.2.8 runs priority bindings before the focused
  widget, and it strips them from the map only for widgets whose `check_consume_key` says the
  key is text. The P7 line `Input` inherited that protection; `ScreenSurface`, a plain
  `Widget`, did not — measured on the wire: `:wq` in vim closed the DESKTOP, the shell never
  saw the word "quit". The surface now consumes printable characters exactly as `Input` does
  (chords without a character — `ctrl+w`, `ctrl+pageup`, the palette — stay the desktop's, as
  the matrix promises). Pinned by `test_q_typed_into_the_session_is_text_not_a_desktop_quit`,
  which runs in both faces and failed before the fix.
- **The status row wraps, and Rich wraps words — not columns.** The screen face's shape string
  began with the word `running` beside the ● marker; with `xterm-256color→256` that pushed the
  claim past the 46-column row and Rich dropped the *whole word* to an invisible second line —
  the 256-tier status rendered `… 7×46 · ` and nothing else. The detail is now the shape alone
  (`7×46 · xterm-256color→256`), which is also exactly what §11's status claim and the
  CHANGELOG line document. Same family, smaller sibling: htop at width 46 prints its function
  bar up to `F8` — `F10` only exists wide enough, so the harness's htop needle is `F1Help`.
- **Segment styles are Rich's, not Textual's** — measured on the first paint: feeding
  `textual.style.Style` into `Strip`/`Segment` crashes `ANSIToTruecolor`
  (`'Style' object has no attribute 'color'`) because the compositor's filters and the SGR writer
  read Rich's API. The renderer therefore builds `rich.style.Style` over
  `rich.color.Color.from_ansi(index)` / `Color.from_triplet(...)` — which also happens to keep
  the tier honest structurally: an *index* cannot leak raw RGB, the way §6 demands.
- **`self.screen` is a property, and properties are landmines** (§0's family, one more member):
  the surface's model field starting life as `self.screen` explodes at compose time with
  `property 'screen' of 'ScreenSurface' object has no setter` — the model is now `self.model`,
  and the architecture guard grew the name to the banned-assignment list so it stays learned.
- **`call_later` hops are invisible to `wait_for_idle` — so prompts are fed inline.** The first
  pump design deferred every reader event to a queued hop; `Pilot.press`'s idle-detector kept
  re-arming against the queue and every press became a full second, and prompts felt the loop
  hop they never needed. `feed_bytes` now drains the event's own bytes synchronously (one hop of
  ≤64 KiB ≈ 60 ms at P10's measured parse rate), and the deferred chain exists only for the
  cap-forced flood case. `test_the_pump_never_defers_a_whole_event` pins both halves with its
  own can-fail control.
- **The tty's line discipline is part of the wire**: Enter is `CR` (canonical readers see the
  line via ICRNL — measured `os.read` returning `b'\x1bO\n'` for a written `ESC O A CR` run),
  DEL is what backspaces send (`kbs=^H` is the legacy byte — both are forwarded, each under its
  own key name), and the pty slave the terminal hands every child starts in canonical mode with
  ICRNL|IXON|OPOST|ONLCR — the harness's DECCKM check proves the *modes children set* are the
  ones that round-trip.
- **The 5 MB replay is parser-bound, exactly as P10 predicted, and the widget adds nothing
  measurable**: end-to-end 0.57–0.61 MB/s against P10's 1.05 MB/s parser baseline (the gap is
  the cat→pty→reader→paint pipeline's own flow control — the writer blocks when the pty buffer
  fills, which *is* the bound), p95 loop reaction steady at 18–20 ms across runs — a 25× margin
  under `SLOW_THRESHOLD`, with the control failing on a 600 ms stall.
- **Headless `pilot.press` costs ~1.8 s per key on this box** (Textual's
  `wait_for_idle(0)` ×2 + animation wait; measured on a *bare* desktop too — the suite's
  existing baseline, which is why P8's wire checks and the generous `PROCESS_WAIT` budgets here
  are the right shape and the 5 s default is not). Real-pty round-trip waits in this module use
  15–25 s; none of them changed an assertion's meaning.
- **The harness sweep:** checks 115–143 (29 numbered, both required TERMs + the 5b-lite session)
  — `--p11-only` reruns it without the hour the full sweep costs. Harness fd accounting printed
  per session; the standing zombie check after every session. Three wire-only lessons about the
  harness itself: the P5 section had to move to a **dedicated home pinned to the line face** (its
  needles are line-face needles, and P11 changed the default; a shared-home pin would have leaked
  into the later capability checks); the 5 MB flood check must **re-open a terminal window** (the
  lifecycle checks before it close theirs); and padded rows plus window-border framing make raw
  substring needles fragile — the sweep compares **squashed** screens and lets `expect` do the
  waiting, never anchored regexes against a framed grid.
