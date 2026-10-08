# P9 — Clipboard integration *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** original §11 P8 item "Clipboard/selection integration"; §13's "OSC 52 clipboard"
(with the real-terminal bullet); explicitly deferred inside P4 ("no clipboard integration — §14's
deferred decision") and P6 ("no clipboard").

## Objective

Get text between `nhsd`'s apps and the *user's* terminal clipboard, correctly, over the wire
model §7 mandates — no X11, no daemon, no new dependency.

## Scope

- **Transport: OSC 52** (`CSI ] 52 ; c ; <base64> ST`) written through Textual's own output path —
  never raw writes to stdout (Textual owns it, §0/§1 process model). Chunked with an explicit size
  cap; behaviour on oversized payloads is a stated, tested refusal-or-truncate, not an accident.
- **Copy sources wired first:** Files (path, name — the action set P4 left incomplete), a selected
  region in the editor (see investigation below), prompt/dialog text where useful.
- **Investigation step (before any product code, §0-checklist discipline):** measure what textual
  8.2.8 actually offers for *selection* (`TextArea` selection API, `Input` selection, whether
  `Static`/`DataTable` rows are selectable at all) **in the `.venv`**, and record findings here.
  The phase wires copy from whatever selection exists; it does not invent a selection framework.
- **Paste:** arrives as ordinary terminal input and already lands in the focused `Input`/`TextArea`.
  Verify and document; do not build a paste mechanism.
- Key choices follow §7's keyboard rules and the P6/P7 wire lessons: classic-encodable control
  bytes, `priority` reclamation only where a focused child owns the chord, and every new key
  proven over the pty harness, not just `pilot.press`.

## Components / files likely involved

New small module (likely `util/osc52.py` or a service-side helper — the phase decides; §2's
"created when needed" rule), `apps/files/view.py`, `apps/editor/view.py` + `text_area.py`,
`widgets/dialog.py` reuse for confirmations, `services/notify.py` for user-visible refusals, `tests/`.

## Prerequisites

P4 (`04-file-manager.md`), P6 (`06-editor-settings-theme.md`), §7 key-table lessons.
P8 not required — the two phases are independent; P8's optional "copy the printed command"
nicety simply uses this phase's seam once both exist.

## Explicit non-goals

- **No clipboard manager/history daemon** — §13 keeps that deferred (mapping records this).
- No `pyperclip`/X11/Wayland tooling; no OSC 52 *query* (read-back) unless the pty harness proves
  the client round-trip works, in which case it is a recorded, tested addition — not an assumption.
- No mouse-drag selection semantics beyond what 8.2.8 already provides.

## Acceptance gate

1. Headless + unit: well-formed base64 OSC 52 emission per copy action; chunking and cap tests
  (oversized input cannot wedge the loop or flood the wire — §8's cap-output rule).
2. Real pty: a copy action in Files and in the editor is observed emitting the sequence with the
   exact intended bytes; `TERM=xterm` floor emits no truecolour; desktop stays responsive through
   a max-size copy (p95 vs `SLOW_THRESHOLD`).
3. `q`/session/terminal-restore regressions all still green; dependencies unchanged
   (`textual==8.2.8`, `rich==15.0.0`).

## Testing / validation expectations

Assert on bytes in the output channel (the P4/P7 harness lessons: diff streams, clear-before-action),
not on pixels. The escape-encoding test must fail if the base64 is wrong — prove it with a control.

## Read before implementing

`07-lifecycle-workspaces-session-terminal.md` (§7 wire rules + P7 key lessons),
`06-editor-settings-theme.md` (P6 priority-binding lesson), `04-file-manager.md`,
`performance.md` (§8 output caps), `security.md` (§9: clipboard content is user data, not markup).

## Relationship to other phases

Feeds P12 (child programs emitting OSC 52 into the same plumbing) and P8's
"print the command, copy it" nicety. Independent of the terminal trio otherwise.
