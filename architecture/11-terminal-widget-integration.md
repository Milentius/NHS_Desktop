# P11 — Terminal widget integration *(future — terminal project, part 2 of 3)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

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
