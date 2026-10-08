# P12 — Terminal conformance & hardening *(future — terminal project, part 3 of 3)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** §13 "Real terminal emulator" acceptance clauses — the xterm-ops test-subset,
"24-bit colour passthrough" and "OSC 52 clipboard" bullets; the 5b gate line in §11 P5
("xterm-ops test suite subset passes; `vim` usable; `TIOCSWINSZ` on Resize").

## Objective

Harden the P11 integration into something trustworthy: prove the subset against a known suite,
close the two named capability gaps, and run the standing real-terminal sweep. This is the
phase that *declares §13's terminal project delivered*, minus what it explicitly leaves parked.

## Scope

- A curated **xterm-ops subset** as recorded byte streams → expected model state (reuse the P10
  golden harness; add the cases that real programs hit but P10's happy-path tests missed).
- **24-bit passthrough**: truecolour child output renders at the truecolour tier (no invented
  nearest-colouring) and degrades correctly at 256/8 — §6's capability rule applied to the child.
- **OSC 52 from children**: a program's OSC 52 sequence drives P9's clipboard plumbing — child
  request is data, bounded, size-capped (§9: an attacker-controlled string reaching the wire).
- Long-run stability: the P7 fd/thread/zombie discipline over a sustained busy child, and a
  pathological-input replay (ESC floods, half-sequences across chunk boundaries at widget scale).

## Components / files likely involved

`nhsd/term/` (parser edge fixes with their own regression tests), `apps/terminal/view.py`
(colour/OSC-52 wiring), `services/launcher.py` reader path (chunk boundary handling only if a bug
surfaces), the pty harness (extended check block), fixture directory for recorded streams.

## Prerequisites

**P10 + P11 green.** P9 (clipboard) strongly preferred before wiring OSC 52; if P9 has not run,
this phase implements the child→OSC-52 plumbing against the same bounded emitter and cross-references.

## Explicit non-goals

- No sixel/kitty-image protocol (pillow refused by §10; §13 keeps images out) — recorded as still
  parked, not silently dropped.
- No mouse-reporting passthrough to children (the WM owns the mouse; a program's mouse mode is
  ignored honestly and noted in the subset table).
- No claim of *full* xterm compliance — the subset table remains the contract.

## Acceptance gate

1. Recorded xterm-ops subset suite passes (each case a named test; failures fixed in `nhsd/term`
  with regression coverage, not special-cased in the renderer).
2. Truecolour / 256 / 8 tiers each proven by a fixture + a real-pty colour-program run at both
  required `TERM`s; `TERM=xterm` shows no raw `38;2;`/`48;2;` (the standing P6/P7 assertion).
3. A child's OSC 52 sets the clipboard through the bounded path; an oversized one is refused, not
  flooded; the desktop survives both.
4. The full P7→P11 real-pty check block still passes (now N+ checks) — terminal restored at every
  boundary, no fd/thread growth, no zombies, `ctrl+w` kills the child group.
5. Dependencies unchanged; the `§13` terminal item is marked delivered-except-sixel in this file's
  delivered-note.

## Testing / validation expectations

Everything over the real wire; the headless suite backs the parser. A conformance test that only
passes on the happy path is not conformance — include adversarial chunking and escape floods.

## Read before implementing

`10-terminal-screen-model.md`, `11-terminal-widget-integration.md`, `09-clipboard.md`,
`06-editor-settings-theme.md` (§6 colour tiers + P6 pty key/colour facts), `security.md` (§9),
`future-expansion.md` (§13 exact wording).

## Relationship to other phases

Finalizes the terminal project. After it, no further terminal work is scheduled — sixel and
full-xterm stay in the parked list in `development-notes.md`.
