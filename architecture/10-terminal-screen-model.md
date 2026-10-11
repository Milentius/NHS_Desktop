# P10 — VT screen model & parser, as a pure library *(delivered — terminal project, part 1 of 3)*

> **Status: delivered 2026-10-09.** Was "proposed (2026-10-08)" — the phase plan below is kept as
> written (§0-checklist discipline), with the delivered note, the subset table (the phase's
> contract), and the implementation addendum appended. The `§n` references in the plan point to
> the original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** original §5 "Real path" spec — "a minimal VT100/xterm screen-model parser (rows,
attrs, cursor, scroll region)"; §11 P5's 5b = "its own multi-session project with a documented
VT100 subset"; §13 "Real terminal emulator". **P10+P11+P12 together are that project**, split so
each session has a green gate and a natural stopping point instead of one enormous task.

## Objective

Build the VT100-subset **screen model + byte-stream parser as pure Python with zero Textual
imports and zero pty contact** — the testable core of the real terminal, done first and done right.

## Scope

- A documented subset table (the §11-P5 "documented VT100 subset"): cursor movement/origin modes,
  SGR (incl. 256-colour and truecolour attrs as *data*, not rendering), erase (char/line/screen),
  insert/delete line/char, scroll regions, tab stops, alternate screen + save/restore, key
  modifiers as they *arrive*, OSC handling (ignore-what-we-don't-know, pass-through titles),
  DEC private modes we honour vs those we deliberately ignore — each row justified.
- Screen model: rows × cols of cells (char + attrs), cursor, scroll region, wrap/auto-wrap,
  pending-bytes state machine; fixed-size, allocation-bounded by the model's own dimensions
  (§8's "no unbounded widget/DOM growth" applies to the model too).
- Parser fed by arbitrary chunking (bytes can arrive in any split — the core property test).
- `TERM` value the model claims to child processes is this subset (name it honestly, e.g. a
  documented `nhsd-vt` story or reuse `xterm` claims deliberately — the phase records the choice).

## Components / files likely involved

New pure subpackage (likely `nhsd/term/` — location decided in-phase per §2), unit tests only;
**no changes to `apps/terminal`, the WM, or any widget in this phase.**

## Prerequisites

None beyond P0–P7 (the P7 line-terminal `launch_pty` machinery informs, but P10 touches none of it).

## Explicit non-goals

- No widget, no rendering, no keyboard, no pty I/O (that is P11); no conformance sweep (P12).
- No sixel/images (§10 refuses pillow; §13 keeps them out), no mouse-reporting passthrough,
  no OSC 52 *interpretation* yet (P9 owns the wire; P12 wires child-emitted OSC 52 to it).
- Full xterm compliance is explicitly **not** the goal — the §13 item's honest minimum is the
  documented subset, and the subset table is this phase's contract.

## Acceptance gate

1. Every subset-table row has at least one golden byte-stream → asserted model-state test
  (states, not pixels).
2. Chunk-invariance property test: feeding the same stream in 1/7/4096-byte chunks and with
  pauses yields an identical model.
3. Recorded real-program streams (captured `vim`/`htop` output saved as fixture bytes) parse
  without unbounded memory growth and end in a coherent screen (no exception, bounded rows).
4. Measured throughput recorded in the phase's delivered-note (parse X MB/s on the SBC) with a
  failing-on-regression bound — §8 discipline: a gate that cannot fail is not a gate.
5. `python -c "import nhsd.term..."`-level purity check: no `textual` import in the new package
  (`tests/test_architecture.py` boundary tests extended).

## Testing / validation expectations

stdlib `unittest` only; table-driven golden tests; fuzz-ish random chunking. No pty harness yet —
if a test needs a tty, it belongs to P11.

## Read before implementing

`05-terminal-external-programs.md` (why 5b was deferred, honestly), `07-lifecycle-workspaces-session-terminal.md`
(P7 5b-lite facts: pty plumbing, `TERM=dumb` reasoning, escape filter), `performance.md` (§8),
`future-expansion.md` (§13 real-terminal bullet), `dependencies.md` (§10: no new deps earn a pass).

## Relationship to other phases

First of three; P11 cannot start until P10's gate is green. P12 after P11. After P12, §13's
"Real terminal emulator" item is considered delivered **minus** its named extras (sixel, full-xterm
compliance) — those stay explicitly deferred with unchanged reasons.

---

## P10 delivered (2026-10-09)

All five acceptance criteria met, each shown by the gate's own mechanism. What shipped:

* **`nhsd/term/`** — the pure subpackage §11-P10 predicted ("likely `nhsd/term/` — location
  decided in-phase per §2"): `screen.py` (model: rows × cols of `(char, attrs)` cells, cursor
  with deferred wrap, inclusive scroll region, tab stops, alternate buffer, save/restore slots,
  titles, bounded OSC ring and response queue), `parser.py` (the byte state machine fed with
  arbitrary chunking), `attrs.py` (colour and style **as data**: palette index, tagged RGB,
  style bitfield — no rendering, no approximations), `__init__.py` (the public surface and the
  `TERM` constant). Zero Textual imports, zero pty contact, zero new dependencies, no changes to
  `apps/terminal`, the WM, or any widget — the phase's own boundary, and now a test (§gate 5).
* **Tests**: `tests/test_term_model.py` (the golden subset table, one case per row plus the
  chunk-invariance/bounds/fuzz classes), `tests/test_term_fixtures.py` (recorded vim/htop streams,
  gate 3), `tests/test_term_bench.py` (throughput gate + its control, gate 4),
  `tests/test_architecture.py` +`TermPurityTest` (gate 5). Fixtures live in
  `tests/fixtures/term/` — static captured bytes; no pty code anywhere in P10's tests.
* **`make bench-term`** prints the measured throughput report; the gate itself runs inside
  `make test`, so every suite run re-checks it.

### Gate evidence (each criterion, how it was proven)

1. **Every subset-table row has a golden stream → asserted model state.** The table below is the
   contract; `GOLDEN` in `tests/test_term_model.py` carries at least one byte-stream case per
   row, and `SubsetTableRowCoverageTest` pins the two lists against each other in *both*
   directions — a table row without a case, or a case citing a row the table doesn't declare,
   fails the suite. Assertions are on states (`line_text`, `cell().attrs`, cursor/region/modes/
   titles/ring/responses), never pixels.
2. **Chunk-invariance.** `ChunkInvarianceTest` feeds every golden stream, a torture composite,
   and each recorded fixture whole, in 1-byte, 7-byte and 4096-byte chunks, and with empty
   "pause" feeds interleaved — all land on one `Screen.snapshot()`; every single byte-slice of
   the torture stream and of every UTF-8 test string is also checked at its split point.
   `FuzzTest` runs seeded random token streams (so a failure reproduces) through the same
   equality, with `validate()` holding at every boundary and random mid-stream resizes.
3. **Recorded real-program streams.** `vim` and `htop` were captured on this box via
   `script(1)` at 24×80, `TERM=xterm-256color` (exact commands in the addendum), trimmed to the
   wire bytes only, and checked in. `tests/test_term_fixtures.py` replays them whole/chunked/paused
   with `validate()` after every chunk (no exception, bounded grids, pending under the documented
   caps, ring never past its cap over 30 replays), and pins recognisable state: at each stream's
   final `?1049l` the model holds vim's status line (`"sample.txt" … lines written`) and htop's
   per-CPU meter rows, and vim's bright-blue tildes arrive as palette index 12 *as data*.
4. **Measured throughput with a failable bound.** Baseline **1.05 MB/s** (best of three,
   deterministic ~1 MB mixed text+SGR+cursor-addressing corpus) on this SBC — `aarch64`,
   Cortex-A55, Python 3.13.5 in the project `.venv`; the six calibration runs varied by 0.01 MB/s.
   The gate floor is **0.5 MB/s** — and it can fail: the pre-optimisation naive implementation
   measured 0.47 MB/s, *below* the floor (the addendum records what changed), and
   `test_the_floor_can_fail` asserts the same machinery rejects an impossible bound.
5. **Purity check at `python -c` level.** `TermPurityTest` scans every `nhsd/term` file against an
   exact import allow-list (a breach-shape probe proves the detector fires), *and* runs a fresh
   interpreter that imports the package, parses a stream and asserts `textual`/`rich`/`pty` never
   entered `sys.modules`.

Suite: **846 → 913 tests** (`test_term_model` 52, `test_term_fixtures` 8, `test_term_bench` 3,
`test_architecture` +4), all stdlib `unittest`, whole-suite green on this box.

---

## The subset table — P10's contract

"Documented VT100 subset" (§11-P5 5b), honoured row by row by the golden table. Legend:
**honoured** = acts on the model; **state** = stored for the input side (P11 encodes keys per it)
with no screen effect; **inert** = recognised and deliberately does nothing; **unanswered** = a
query parsed but not replied. Anything not listed here is *ignored as unknown* by construction —
and the ignores are listed because §11-P10 demands each justification, not because they are
surprises.

### C0 controls

| Sequence | Behaviour | Verdict / why |
|---|---|---|
| `LF` `VT` `FF` | down one line; scroll at region bottom | honoured — DEC treats all three as line feed |
| `CR` | column 0, clears deferred wrap | honoured — deferred wrap must be clearable by repositioning |
| `BS` | left one, clamped at 0 | honoured |
| `HT` | next tab stop, else last column | honoured |
| `BEL` | counted (`bell_count`), never sounded | state — the model has no speaker; P11 may flash |
| `SO` / `SI` | invoke G1 / G0 into GL | honoured — with the DEC Special Graphics designation below |
| `ESC` | enter escape state | honoured (the state machine itself) |
| `CAN` `SUB` | cancel any partial sequence | honoured — a corrupt sequence must not corrupt what follows |
| `NUL`, `ENQ`–`ACK`, `DC1`–`DC4`, `NAK`/`SYN`/`ETB`, `FS`/`GS`/`RS`/`US`, `DEL` | no effect | inert — flow control is the tty's, not the screen's; XON/XOFF never reach a pty's program output anyway |

### ESC / Fe sequences

| Sequence | Behaviour | Verdict / why |
|---|---|---|
| `ESC 7` / `ESC 8` (DECSC/DECRC) | save/restore cursor, pen, origin+wrap modes; restore-to-home when nothing was saved | honoured — xterm's fallback makes it total |
| `ESC D` IND / `ESC E` NEL / `ESC M` RI | line feed / CR+LF / reverse index (region scroll at top) | honoured — vim/htop streams use them |
| `ESC c` RIS | full reset: grids, cursor, pen, region, tabs, modes, save slots; titles survive | honoured — DEC power-on semantics; a child must be able to restore the device |
| `ESC H` HTS | tab stop at cursor | honoured — VT100's only setter besides `CSI 1 g` |
| `ESC # 8` DECALN | fill with `E`, default attrs | honoured — vttest alignment page; costs nothing |
| `ESC ( 0` / `ESC ) 0` (+ `B`) | designate DEC Special Graphics / ASCII for G0 / G1 | honoured — VT100 core; table from the VT100 Programmer Information §3-9 (cross-checked against this box's own `infocmp xterm` acsc); `#`/`?` intermediates and other designations parse but map to ASCII — national charmaps are out (deviation) |
| `ESC N` / `ESC O` (SS2/SS3) | lead consumed; following byte prints via ASCII G2/G3 | inert — we never designate G2/G3, so dropping the lead *is* the default-charset behaviour; on the output side they only precede key codes anyway |
| `ESC F` `ESC v` `ESC l` `ESC o` `ESC R`… | nothing | inert — VT52 hold-screen / cursor-save variants; no program in our fixture set emits them |

### CSI

| Sequence | Behaviour | Verdict / why |
|---|---|---|
| `A B C D` CUU/CUD/CUF/CUB | clamped to the **grid**, not the region; clear deferred wrap | honoured — xterm semantics; programs address lines outside a region all the time |
| `E` / `F` CNL/CPL | LF/RI `n` times (each step scrolls at the edge), then CR | honoured, count clamped to screen height |
| `G` and `Ps SP G` HPA/OH, `d` VPA | single-coordinate addressing; VPA obeys origin mode | honoured |
| `H` / `f` CUP/HVP | 1-based, defaults, clamped, origin-aware | honoured |
| `s` / `u` SCOSC/SCORC | the DECSC/DECRC pair, xterm vt52 reading | honoured — **because `CSI s` with params (DECSLRM left/right margins) is out of subset, `CSI s` is unambiguous here**; recording which reading we took is exactly what §11-P10 asks of the phase |
| `Z` CBT | back to previous tab stop | honoured |
| `r` DECSTBM | inclusive region; degenerate/absent → full screen; homes the cursor | honoured — the scope's "scroll regions" |
| `S` / `T` SU/SD | scroll region by count | honoured |
| `L` / `M` IL/DL | insert/delete lines inside the region at the cursor row; ignored outside it | honoured — VT100 rule, xterm agrees |
| `@` / `P` ICH/DCH | shift row right/left at cursor | honoured |
| `X` ECH | blank cells without moving | honoured |
| `J` ED 0/1/2/3, `K` EL 0/1/2/3 | screen/line erase with **background-colour erase**; ED 3 == ED 2 | honoured — BCE is xterm's behaviour and htop/vim rely on the bg surviving repaints; ED 3's "scrollback" does not exist in this model (P11's ring owns history) |
| `m` SGR | see the SGR table | honoured |
| `h` / `l` | ANSI modes: IRM (4) honoured; 12/20 and friends inert | see below |
| `? h` / `? l` | DEC private modes: see the modes table | honoured/inert per row |
| `n` 5 → `CSI 0 n`; `n` 6 → `CSI row;col R` (absolute); `? 6 n` → `CSI ? row;col R` | replies **queued as data** (`take_responses()`), never written — P10 has no channel and no right to one | honoured-as-data — vim sends CPR at startup; if nobody answers, P11 does, from this queue |
| `c` DA1, `> c` DA2 | parsed, **no reply** | unanswered — deliberately: answering means *claiming* a VT level we do not fully implement; programs fall back after their own timeouts; P12's conformance sweep may add honest answers once the table is proven |
| `> 4 ; 2 m`, `< … M`, `= …` | parsed as the keyboard-encoding family, inert | inert — htop sends modifyOtherKeys; and `CSI < 0;1;1M` (a mouse *event* shape) must never dispatch as DL — pinned by test |
| `! p` DECSTR | soft reset: modes/region/tabs/pen/cursor to defaults; grids, save slots, titles survive | honoured |
| `SP q` DECSCUSR, `t` window ops, `{` `}`, `$ p`, `* x`, `b` REP | inert | no cursor shape in a cell model; window manipulation is the *desktop's*; DECRQM media and repeat-last-graphic are beyond the subset |

### SGR (rendition *as data* — §11-P10's own words)

| Codes | Effect on the pen | Verdict / why |
|---|---|---|
| `0`, empty | full reset (bare `CSI m` **is** SGR 0) | honoured |
| `1 2 3 4 5 6 7 8 9` | bold, dim, italic, underline, blink (5/6 merged), reverse, invisible, strike | honoured as flags — the model stores the ask, never animates or fakes |
| `21 22 23 24 25 27 28 29` | off; `21` = bold-off (xterm legacy), not double-underline | honoured — recorded as a deviation from ECMA-48, matching what xterm-family programs send |
| `30–37` `40–47`, `90–97` `100–107`, `39` `49` | palette indices 0–7 / 8–15, fg/bg, defaults | honoured |
| `38;5;n` / `48;5;n`, `38:5:n` / `48:5:n` | 256-colour palette index stored as the number | honoured — `palette_rgb()` exists only so P11 can *resolve* it; the model never resolves |
| `38;2;r;g;b`, `48;2;r;g;b` (and colon forms) | truecolour stored as tagged int, untouched | honoured — "truecolour attrs as data, not rendering"; no nearest-colour approximation is representable here, which is what §11-P12's tiering needs |
| unknown (`53`, `58`/`68`, fonts `10–19`…) | skipped, following codes still apply | inert per code, xterm's rule |
| malformed extended colour (missing/nonnumeric args, >255 components) | rest of the sequence dropped, what came before stands | refusal as data — never half-apply a colour |

### DEC private modes — honoured vs deliberately ignored

| Mode | Verdict / why |
|---|---|
| `?1` DECCKM, `?2` DECKPAM | **state** — no screen effect; "key modifiers as they arrive" is *which bytes P11 must send* — the model tracks the promise, P11 keeps it |
| `?6` DECOM origin | honoured — CUP/VPA row math region-relative |
| `?7` DECAWM | honoured — the wrap/auto-wrap of the scope line |
| `?25` DECTCEM | honoured — `cursor_visible` (P11 paints or skips the cursor cell) |
| `?47` `?1047` | honoured — alternate buffer: fresh blank on entry, main untouched and *not* cleared on exit |
| `?1048` | honoured — cursor save/restore (DECSC slot) |
| `?1049` | honoured — cursor save/restore in its own slot + alternate + main preserved; the slot separation from `ESC 7` is pinned by test (a `?1049l` must never clobber a program's DECSC) |
| `?2004` bracketed paste | **state** — framing pasted input is P11's write; the child's `h`/`l` arrives on our wire, so we keep the answer |
| `?2026` synchronized output | **state** — Textual probes DEC 2026 (§7); P11 may use it to coalesce repaints |
| `?3` DECCOLM 132-col | **ignored** — the screen size is the *owner's* fact (P11 sets it from `TIOCSWINSZ`, §7's "never assume a size"); a program must not be able to resize the desktop's window by writing bytes. It also erases, which we certainly refuse |
| `?12` local cursor blink, `?4` smooth scroll, `?5` reverse video | ignored — presentation the model cannot express; blink already lives as a data flag in SGR |
| `?6?` `?9?` etc. light-pen, `?15` rects, `?1000`/`1002`/`1003`/`1006` mouse, `?1005` | ignored — §11-P10 non-goals ("no mouse-reporting passthrough"); htop *does* enable `?1006;1000` and the fixture proves the ignore path |
| `?2026` variants like `?1049` re-entered | idempotent | entering alternate twice does not double-save |

### OSC / DCS / APC

| Sequence | Verdict / why |
|---|---|
| `OSC 0/1/2` | **pass-through titles** — stored bounded (`MAX_TITLE_CHARS`); P11 decides what a title means in a window title bar |
| every completed OSC | kept as `OscEvent(code, data)` in the bounded ring (`take_osc_events()`) — "ignore what we don't know" means *refuse to act*, not hide; P12 wires OSC 52 from here |
| `OSC 52` | recorded as data only — P9 owns the clipboard wire (§11-P10: no OSC 52 *interpretation* yet) |
| OSC over `MAX_OSC_BYTES` | **refused whole**: consumed to its terminator (framing stays honest), event recorded `truncated=True` with empty data, title untouched — §11-P9's refusal discipline applied to a parser bound |
| BEL-terminated OSC | accepted (xterm's de-facto grammar); `ESC \` is the ST |
| DCS (incl. sixel `ESC P`), APC `ESC _`, PM `ESC ^` | consumed to ST and discarded — §13 keeps images out; the *bytes must still not desync the parser*, which is why they consume rather than abort |

### Deliberate omissions (named, not drifted)

| Item | Why out |
|---|---|
| DECSLRM left/right margins (`CSI s` w/ params), DECOM's left interplay | VT420-era; no fixture program uses it; with it out, `CSI s` is unambiguously SCOSC (documented above) |
| Rectangular ops (`DECRA`, `DECCFR`, `DECFRA`), `CSI Pa;Pb;Pc;Pd…` | VT4xx family; nothing in vim/htop's vocabulary |
| `DECCOLM ?3` resize, `DECRTL`-style 132/80 | owner decides size (above) |
| Sixel / ReGIS / kitty-image | §10 refuses pillow, §13 keeps images out |
| Mouse-reporting passthrough | §11-P10 non-goal |
| Full UTF-8 *grapheme* clustering | combining marks extend the previous cell capped at `MAX_COMBINING_CHARS`; no ZWJ-sequence composition — terminals that fake it create worse artifacts than a capped attach |
| Scrollback | P11's fixed ring (the scope's "no unbounded growth"); `scroll_out_hook` exists so it can capture rows as they leave |
| LF-to-CRLF (ANSI LNM), margin bell, soft/lights states | VT100 setup knobs, invisible to a screen model |
| E315/E316 switch, C1 controls (8-bit `0x9B` etc.) | we parse UTF-8 on the wire (E315 on permanently); C1 bytes are invalid UTF-8 leads and get the replacement char — documented deviation |

### Parser limits (the documented bounds; §8's "fixed-size, allocation-bounded")

| Limit | Value | Consequence when exceeded |
|---|---|---|
| `MAX_CSI_BYTES` | 128 | CSI param (or intermediate) buffer stops growing; the sequence lands in the ignore state and is discarded at its next final byte |
| `MAX_CSI_GROUPS` | 32 | sequence ignored whole |
| `MAX_PARAM_DIGITS` / `MAX_PARAM_VALUE` | 8 / 65535 | sequence ignored whole (never clamped — a clamped `CSI 70000;1H` would *move the cursor* on input that means nothing) |
| `MAX_OSC_BYTES` | 128 KiB | refused whole, ring records `truncated=True`; the number is §11-P9's clipboard cap expressed on the wire (~88 KiB base64 fits, a *malicious* flood does not) |
| `MAX_COMBINING_CHARS` | 8 per cell | further marks dropped |
| `MAX_TITLE_CHARS` | 256 | title truncated (titles are display text, not framing) |
| `MAX_OSC_EVENTS` | 32 (ring, newest wins) | oldest dropped before drain — the drainer is the bug, the ring is the bound |
| `MAX_RESPONSES` | 64 (oldest dropped) | ditto |
| Screen grids | exactly `rows × cols` × at most 2 buffers | the model cannot grow past its own dimensions, period; `validate()` asserts it after every feed |

Worst case OSC-ring arithmetic is on record: 32 events × ≤128 KiB ≈ 4 MiB if a consumer never
drains — bounded, documented, and expected to stay tiny because P11 drains per frame.

### The `TERM` decision (§11-P10's "name it honestly")

**`TERM = xterm-256color`, i.e. deliberately reuse xterm's claims**, exported as `nhsd.term.TERM`;
P11 sets it in the child's environment along with `COLORTERM` per the §6 tier (the model stores
truecolour as data regardless of what it advertises). Why not the `nhsd-vt` story: a custom TERM
only exists if terminfo does — installed on the machine where programs *run*, which for an SSH
desktop is this SBC — so the honest alternative means shipping a terminfo entry into the user's
environment, a packaging concern that belongs to P22's "good Debian citizen" scope, not to a
library. Meanwhile the table above *is* an xterm-family subset, so what `xterm-256color` promises
is what P10 mostly delivers; the deviations are named rows here (no DECSLRM, no `?3`, no
rectangles, unanswered DA1/DA2, `21`-as-bold-off, capped combining), and htop/vim — the two
programs §11 names — are the checked fixtures. The honest claim is therefore "xterm-256color,
documented subset", and P12's conformance sweep is where the mostly-vs-all becomes measured.

---

## P10 implementation addendum (verified in `.venv` against real input, 2026-10-09)

Facts P10 measured or settled against real bytes on this box; each changed how the phase was
built. The suite (`make test`) pins the important ones.

- **Memory is won by sharing one frozen blank cell, and it showed in the numbers.** The first
  working model measured **0.47 MB/s** on the SBC: every scroll and every erase rebuilt blank
  rows from fresh `Cell(" ", RESET)` allocations — ~1.1 M allocations per megabyte fed (profiled
  with `cProfile`). Sharing one interned `BLANK` (cells are frozen, so a grid of blanks is
  references), slice-filling erases instead of looping, a compiled bytes-regex for the ground-run
  scan, and an ASCII fast path in `put_text` that skips the width cache took it to **1.05 MB/s**
  with the identical 56 tests green. The floor sits at half the baseline *because* the naive
  version demonstrably falls under it — gate 4's "a gate that cannot fail is not a gate" holds
  with a real number on both sides.
- **The DEC Special Graphics table was looked up, not remembered.** Byte→code-point mapping taken
  from the VT100 Programmer Information Table 3-9 (vt100.net, retrieved 2026-10-09) and
  cross-checked against this box's own `infocmp xterm` acsc pairs — the corner/line glyphs
  (`j k l m n q t u v w x`) agree in both sources; only those carry real traffic (line-drawing is
  what a `TERM=xterm-256color` htop/vim session emits for split borders). Designations other
  than `0`/`B` (national charmaps, `#3`) fall back to ASCII — a documented deviation; the
  fixtures only ever designate `0` and `B`.
- **htop's own stream caught a real misdispatch before any test was written.** The recording
  contains `CSI > 4;2m` (modifyOtherKeys). Read as a plain `CSI … m` it would have applied SGR 4
  then SGR 2 — underlining and dimming *every subsequent cell*. The fix: the `0x3C..0x3F` private
  marker bytes route whole sequence *families* — `?` to the DEC branch, `<` `=` `>` inert — and
  the test now pins the sibling hazard too: an SGR-mouse-shaped `CSI < …M` must never dispatch as
  DL (the golden row "mouse-event inert"). This is the §11-P12 lesson in miniature: recorded
  streams find what happy-path tests cannot.
- **Deferred wrap is stored in the model, and that is what makes chunk-invariance real.** The
  cursor never parks "past" the last column: writing column `cols-1` sets `pending_wrap` and the
  *next graphic character* moves the line first. A chunk boundary between the two must not
  change the result, so `Parser.feed` deliberately does **not** treat pending-wrap as a slow-path
  boundary — `Screen.put_text` consumes it at the right character. Every single byte-slice of the
  torture stream and the recorded fixtures proves the equality; a model that moved the cursor
  eagerly could not represent "the edge cell is still readable" (the golden case checks exactly
  that).
- **`ESC M` scrolls; `LF` without `CR` staircases.** Two classic-terminal behaviours that read
  like bugs and are not: RI at the region top scrolls the region *down* — including the line the
  cursor is on — and bare `LF` keeps the column (so `"1\n2\n3"` walks down-right). Both are
  pinned by named tests, because a later phase "fixing" them would silently break htop's smooth
  scrolling and every shell's `printf` output.
- **`CSI m` with no parameters is SGR 0 — and the fixtures proved we needed to know.** The first
  smoke run left the pen red after `\x1b[m` because the parameter list was empty and the
  interpreter looped zero times. xterm reads the missing list as `[0]`; now `parse` defaults it,
  pinned by golden row `SGR-0`.
- **`?1049` keeps its own save slot.** Shared with `ESC 7`, vim's exit (`1049l`) would restore the
  *wrong* cursor after it had also DECSC/DECRC'd internally. The golden case `DEC-1049 slot`
  walks `ESC 7` → enter/leave alt → `ESC 8` and demands the ESC 7 position back.
- **The alternate screen is always blank on entry and gone on exit** (for 47, 1047 *and* 1049 —
  one mechanism). Programs that switch buffers expect a fresh canvas; "preserve the alternate
  across exits" is a tmux-style nicety no fixture relies on, and it would be a third buffer to
  bound. Main-screen content never changes while the alternate lives — checked by fixture replay
  (each recorded stream's `1049l` restores the pre-program screen exactly).
- **Erase never needs a full-row wide-pair rescan.** Analysis: EL/ED/ECH can only strand a
  continuation cell at the *first erased cell after a half-erased wide pair* — one targeted
  boundary check per operation instead of an O(cols) scan on every erase. The in-place repair
  (`_normalize_row_cells`) survives for the operations that genuinely shuffle pairs (ICH/DCH,
  insert mode, resize) — one mechanism, used where it is needed. Erase-with-pair-erasure
  behaviour is a recorded deviation from xterm's stricter left-half-clears-right-half; neither
  fixture exercises it, and P12 can revisit with the conformance data.
- **`feed` takes bytes, loudly.** A `str` raised a confusing comparison error inside the state
  machine before the explicit `TypeError` existed; the parser is a byte-stream machine and now
  says so (test `test_feed_rejects_str_loudly`).
- **ESC mid-OSC abandons the OSC payload but keeps its framing.** `\x1b]0…\x1b[2;2H` does not
  "finish" a half title; the string is dropped and a new CSI starts (xterm's reading), pinned.
  A partial OSC that never terminates holds at most `MAX_OSC_BYTES` — framing waits forever
  *within a bound*.
- **UTF-8 + charset shift composition:** the incremental codec holds at most 3 pending bytes
  (`_MAX_UTF8_PENDING` in `pending_bytes`); when the DEC Special charset is invoked, bytes under
  0x80 go through the table and bytes ≥0x80 still go through the same decoder — so `\xc3` + ESC +
  `\xa9` behaves identically whatever the chunking (every-slice tests prove it), even though a
  split invalid lead emits U+FFFD only when the *next* byte arrives to be judged against it.
  Documented: invalid-bytes reporting is byte-exact but not "immediate", and no input can make
  it differ between chunkings.
- **Fixtures were recorded, not synthesised**: `script -q <file> -c "…"` (util-linux 241) on this
  box with `TERM=xterm-256color COLUMNS=80 LINES=24`, the header/footer lines stripped to the
  wire bytes, keystrokes fed via a pipe (`vim -u NONE -i NONE -n sample.txt`, `htop --delay=15`
  killed by `q` after ~3 s). P10's tests read those files only — no pty, no `script`, no tty in
  the suite (§11-P10's boundary; P11 re-records on the real wire anyway).
- **What P11 must use (and nothing more):** `Screen(rows, cols)` + `Parser(screen)` +
  `parser.feed(bytes)` from the pty reader; `screen.resize(rows, cols)` on winsize changes
  (no-reflow rule above); `screen.take_responses()` written to the child after each read;
  `screen.take_osc_events()` (P12 will route OSC 52); `screen.scroll_out_hook` for the fixed
  scrollback ring; `parser.pending_bytes`/`state_name` for diagnostics; `nhsd.term.TERM` in the
  child's environment. The snapshot/validate API exists for tests; a widget rendering off
  `cell(r, c)` is the intended P11 path and is deliberately not a P10 concern.

## Deliberate non-goals and known limits (as shipped)

- No rendering, no widget, no keyboard, no pty I/O (P11); no conformance sweep (P12). The
  `apps/terminal` line-terminal stays exactly as P7 shipped it — P10 changed no desktop file.
- DA1/DA2 unanswered: programs that *require* a device-attributes reply will time out and fall
  back (vim does; htop doesn't ask). Recorded as a compatibility limitation, revisited by P12's
  evidence, not silently.
- Wide-character pairing after half-cell operations keeps *visible* consistency, not xterm's
  exact glyph-clearing semantics; combining marks are capped attachments, not clusters; East
  Asian *Ambiguous* is width 1. None of these is exercised by the fixtures; all are table rows.
- `TERM=xterm-256color` claims the xterm family; §6 capability downgrade (no raw RGB at the
  8-colour floor) is a *renderer* rule (P11) — the model stores everything.
- The one P7-era escape-filter behaviour P10 must *not* be judged against: the line terminal
  stripped sequences; the model parses them — that difference is the whole phase.
