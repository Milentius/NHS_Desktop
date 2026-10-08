# P10 — VT screen model & parser, as a pure library *(future — terminal project, part 1 of 3)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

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
