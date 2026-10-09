# P9 — Clipboard integration *(delivered)*

> **Status: delivered 2026-10-08.** Was "proposed (2026-10-08)" — the phase plan below is kept as
> written (§0-checklist discipline), with the delivered note, the selection investigation the plan
> demanded before any product code, and the implementation addendum appended. The `§n` references
> in the plan point to the original document, kept outside the repo at `~/projects/architecture.md`;
> see `README.md`.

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

---

## P9 delivered (2026-10-08)

The gate's three lines are met, each measured before believed, and nothing beyond the plan shipped.
What was built:

* **`nhsd/util/osc52.py`** — pure stdlib (`base64`), no Textual import (§2 purity, now pinned by
  the architecture test's util list): exact `ESC ] 52 ; c ; <base64> ST` encoding, the cap as a
  data-valued `Outcome` (`COPIED / EMPTY / TOO_LARGE`), and `emit(app, text)` which writes solely
  through the app's own driver. UTF-8 with `surrogateescape`, so the bytes a `str`-with-undecodable-
  bytes filename carried in are the bytes that leave — data in, data out (§9).
* **One seam for everything**: `NhsdApp.copy_to_clipboard` *overrides* 8.2.8's own method, which
  every framework-originated copy already calls — the focused `TextArea`/`Input`'s `ctrl+c`, the
  screen-level mouse-selection `copy_text`, and the widgets' `super+c` names. Textual's version
  writes an **unbounded BEL-terminated** sequence; NHSD's is capped and ST-terminated. Refusals
  report sizes through the notification service, never content.
* **Files grew the copy actions P4 deferred**: `c` copies the cursor row's absolute path, `C` its
  name — built on the row cursor (§4's existing selection model), not on an invented text-selection
  framework.
* **The editor copies the real thing**: `TextArea.selected_text` through the seam is byte-exact —
  newlines, whitespace, Unicode, empty-selection-is-nothing. One guard added: 8.2.8's cut
  (`ctrl+x`) copies *after* deleting, so with a cap, an oversized cut would destroy what it refuses
  to carry; `EditorView` reclaims the chord (the P6 `ctrl+w` priority mechanism) to ask the size
  question first — refused means the buffer is untouched.
* **Prompt/dialog copy** rides the same seam with no new code: `PromptScreen`'s `Input` has a real
  selection API and `ctrl+c` binding, proven over the wire.
* **No chunking** — decided against, deliberately: OSC 52 has no standard append-chunk framing the
  harness could rely on (consecutive sequences *replace*), and the cap chosen (§ below) makes one
  bounded sequence enough. The plan's "chunked with an explicit size cap" resolves to "capped,
  refusal-bounded": the alternative to refusing is a protocol nobody on the other end agrees to.

## Investigation: what textual 8.2.8 actually offers for selection

Measured in the project `.venv` (8.2.8, Python 3.13) against real widgets in a running headless
app — a probe, not documentation reading. These findings decided the phase's shape.

* **`TextArea`** — `selection` is a public reactive holding
  `textual.document._document.Selection`, an ordered-by-convention `NamedTuple(start, end)` of
  `(row, column)` locations (`start` = drag anchor, `end` = cursor); `Selection.cursor(location)`
  and `Selection.is_empty` exist. `selected_text` (public property) returns `get_text_range(start,
  end)`, which **sorts the endpoints itself** — a backward selection returns the same text (measured:
  anchor `(0,12)` → cursor `(0,6)` gives `'wörld'`), multiline selections keep the interior `\n`,
  Unicode survives, and an empty selection gives `''` — all without touching the document, so
  querying is side-effect-free. `select_all()` is public (its keyboard chord is **F7** — there is
  no ctrl/alt select-all binding in 8.2.8, and §7's function-key caveat is why the cap checks also
  exist headless).
* **`Input`** — `selection` is a public reactive `NamedTuple(start, end)` of integer *offsets*
  into `value` (`Selection.cursor`, `is_empty` likewise); `selected_text` is the public exact
  substring (measured: `value="abcdef"`, `selection=(1,4)` → `'bcd'`). Practical to copy directly.
* **`Static`** — no widget-level selection API of its own, *but* 8.2.8 ships a screen-level mouse
  text-selection mechanism: `Widget.ALLOW_SELECT` defaults to `True`, `Widget.get_selection()`
  extracts from the widget's rendered `Text`/`Content`, `Screen.selections`/`get_selected_text()`
  aggregate what the pointer dragged across, and `Screen` binds `ctrl+c,super+c` to
  `screen.copy_text`, which feeds the same `App.copy_to_clipboard`. So Static text *is* copyable —
  by mouse drag only, and it is the *rendered* text (styles stripped, markup already resolved).
* **`DataTable` — `ALLOW_SELECT = False` in 8.2.8, and `Tree` too.** Rows/cells have no
  selectable-text API at all; the widget's model is a cursor (`cursor_row`/`cursor_cell` +
  highlight/select messages), which is exactly what the Files view already treats as its selection
  (`current()` reads the live cursor row). So Files copy = path/name of the cursor row. No custom
  text-selection system was built for it; none is possible through the table anyway.
* **The framework already spoke OSC 52 — imperfectly.** `App.copy_to_clipboard` exists in 8.2.8
  (app.py:1786): `f"\x1b]52;c;{b64}\a"` through `self._driver.write`. BEL-terminated, **uncapped**,
  and it stores the text in `app._clipboard`. `TextArea`/`Input` bind `ctrl+c/ctrl+x/ctrl+v` to
  that method today. NHSD's override replaces the *emit* with the bounded ST sequence; on an
  accepted copy it keeps the `_clipboard` assignment — that in-memory register is what the P6-
  delivered `ctrl+v` pastes, and refusing to maintain it would have been a quiet regression;
  refused (oversized) text never enters it.
* **No public driver accessor** — 8.2.8 exposes `App._driver` only (the same conclusion the P7
  terminal handoff reached); using it from the seam is documented precedent, and it is the very
  attribute 8.2.8's own clipboard writer writes through.

## P9 implementation addendum (verified in `.venv` against real input, 2026-10-08)

Facts this phase measured — headless against textual 8.2.8, and on real ptys at both required
`TERM`s — each of which changed what shipped.

- **The output seam is `app._driver.write`** — Textual's single application-owned channel. Every
  frame the compositor emits goes through it (app.py's render loop holds `write =
  self._driver.write`), and so did 8.2.8's own `copy_to_clipboard` — the driver hands each string
  to the `textual-output` `WriterThread` (`queue.put` → one `write()` call per item), so an OSC 52
  sequence is atomic *within* its queue item and cannot be torn by a concurrent repaint. Because
  the base64 alphabet contains no CR/LF/ESC, copied content cannot forge the framing or move the
  cursor; a refused copy writes nothing at all. `print`, `sys.stdout.write` and `os.write` are
  absent from the module by construction *and* pinned absent by an architecture test that also
  greps the whole package to prove no second OSC 52 builder exists beside the seam.
- **The cap is 64 KiB of UTF-8 payload** (`MAX_CLIPBOARD_BYTES = 65536`), measured on the *bytes*
  the copy carries (`text.encode("utf-8", "surrogateescape")`), not characters. It is not a new
  number: §11 P7's `SESSION_TEXT_CAP` is the desktop's existing verdict on what one bounded burst
  over this wire may carry, and the base64 wire form (~87 KiB worst case) is one queue item the
  WriterThread drains in one `write()` — §8's "cap output volume everywhere" satisfied by
  construction, with no chunking protocol invented. **Oversized behavior: refuse whole** — the
  task's preferred branch, because a truncated selection lands a *silently surprising* clipboard.
  The refusal is deterministic (no sequence exists to send at all), reported by size through the
  notification service, and — for the cut chord — consulted *before* the buffer is edited.
- **Byte-exactness end-to-end, proven with a control.** The encoder test pins the complete sequence
  for `"Hello, world!"` (`\x1b]52;c;SGVsbG8sIHdvcmxkIQ==\x1b\\`) with the base64 derived by hand,
  so a wrong alphabet, missing pad or reordered framing fails the assertion rather than agreeing
  with the bug; the ST-vs-BEL check pins the *terminator* 8.2.8's writer gets differently. Filenames
  with undecodable bytes round-trip via `surrogateescape` (a `b"bad-\xff-name"` enters as that `str`
  and leaves as exactly those bytes).
- **Shift+C is the byte `'C'`, and 8.2.8 names that key `"C"` — not `"upper_c"`.** Measured with a
  dispatch probe: the classic wire's `Key` event for the byte 'C' carries key `"C"`, while a binding
  written `upper_c` only fires from a kitty-protocol client's synthetic name. The Files name-copy
  binding is `Binding("C", …)` because that is what the wire can express (§0 P6's rule, caught —
  again — before it could ship broken).
- **`ctrl+c` (byte 0x03) is real copy input, not a signal, while the desktop runs.** The Linux
  driver clears `ISIG` (unless `TEXTUAL_ALLOW_SIGNALS`), so 0x03 arrives as keystrokes and the
  focused widget's binding answers it — proven through the pty harness, not from the docs. With no
  selection anywhere the key lands on App's `help_quit` system binding, which *notifies* how to
  quit rather than quitting. The phase's key audit found the repo lying about this twice — the
  README's "`ctrl+c` also quits" and `TooSmallScreen`'s "ctrl+c quit" — both stale from Textual's
  pre-copy era, both corrected: the desktop's exit chords are `q` and `ctrl+q`.
- **The guard cut, and why copy needs none.** `TextArea.action_copy` raises `SkipAction` on an
  empty selection (so an empty copy reaches neither the seam nor the wire), but
  `action_cut`/`Input.action_cut` delete *first* and copy after. The editor's `ctrl+x` is therefore
  a priority binding on `EditorView` that asks `osc52.payload_for` the same question the seam will
  ask — over cap: refuse, notify, buffer untouched (pinned headless and on the wire); within cap:
  the framework's own cut runs. Dialog `Input` cut was left framework-direct: single-line widgets,
  P9 adds no dialog editing semantics — recorded as a known limit, not papered over.
- **Clipboard text is data all the way down (§9).** The sequence payload never passes through Rich
  markup — it is base64 at that point — and nothing echoes the *content*: success notifications
  name the byte count ("Copied 65,536 bytes"), refusals name size and limit, and the only
  contents-adjacent toast is the Files row copy, which names the path the table was already
  displaying, through `markup=False` channels (`post_exit` → `NotifyService` → shell bridge).
  `osc52` holds no logger at all — pinned by a test that asserts the whole emit path produces zero
  log records. Nothing is written to disk, the session file, or any state: the only retention is
  8.2.8's own in-memory paste register, on accepted copies only.
- **Paste verified, nothing built (§11's "do not build a paste mechanism").** The driver enables
  bracketed paste at startup; the harness sends real `\x1b[200~…\x1b[201~` frames into the pty's
  *input* channel and the text lands in the focused `TextArea` as ordinary input (marker painted,
  buffer marked dirty, disk untouched until the user saves; and the same for `Input` in a prompt).
  No OSC 52 query round-trip was attempted or trusted: the harness has no external terminal
  clipboard to ask, so *reading* the user's clipboard stays exactly as unbuilt as the plan says.
- **Responsiveness measured (§13), inline by decision.** A maximum-size copy is one UTF-8 encode +
  one `b64encode` + one `queue.put`: measured inside a real running app (asyncio tracing off, §0
  P6's lesson) at **1.31 ms for one 65,536-byte copy (87,393 bytes of wire), 0.93 ms median /
  1.03 ms max across a 20-copy burst**, with the loop's worst heartbeat gap **11.0 ms** — roughly
  forty-five times inside Textual's own 500 ms `SLOW_THRESHOLD`. No worker, no thread, no
  unbounded loop: §8's "keep tiny bounded operations inline where the architecture says they are
  safe" applies verbatim. The wire run's own proof is behavioural: right after the 64 KiB copy the
  palette opens and closes from real keystrokes.
- **Real-pty gate:** **92 → 129 checks** across both required `TERM`s (30 numbered checks +
  6 terminal-restore/disk sub-annotations + the closing zombie gate), each one asserting on bytes *received on
  the PTY output channel*: buffer cleared before the action, the OSC 52 sequences located in the
  raw stream (a BEL-tolerant finder, so a regression to 8.2.8's own BEL writer would *not* pass
  silently), base64-decoded, compared byte-exact. Covered: Files path/name copies with Unicode and
  spaces, the exact multiline+Unicode editor selection, the guarded cut (wire bytes *and* the disk
  file left unmodified), bracketed paste landing in the focused `TextArea` and the Don't-Save
  goodbye, a prompt `Input` copy selected with shift-arrows, the 64 KiB cap carried whole with the
  palette answering keys right after, one byte over refused with zero sequences on the wire and
  both sizes named on screen, the oversized cut refusing with the buffer intact, twenty keyboard
  copies with no fd growth and no thread growth on the desktop process (7→7 fds; threads 5→5 and 5→4 — never more), `q` → 0 →
  session file → restart → restored Files window → `q` → 0, terminal restored at every boundary,
  no truecolour at the floor, no zombies. Two harness lessons, earned the way every other phase's
  were: the finder's regex must escape ST as **one** backslash (`\x1b\\`, not `\x1b\\\\`) —
  a double-escaped pattern matches nothing and made the first P9 run "prove" the opposite of what
  the raw stream plainly contained; and `home` collapses to *the cursor's own line*, so a
  selection started right after a copy needs `up` first — the cut took line two where the harness
  had assumed line one (the product was right; the key story was wrong). The harness gained a
  `--p9-only` entry so the section re-runs in minutes without the full sweep.
- **Suite: 816 → 846 tests.** `tests/test_clipboard.py` (29: exact-byte encoding and its control
  case, cap boundary/refusal/empty semantics, `surrogateescape` round-trip, driver-contract `emit`
  tests, and every copy source against the real desktop with `app._driver.write` captured — Files
  row path/name, `TextArea` selection via real `shift+down`/`shift+end` + `ctrl+c` chords,
  empty-selection silence, at-cap accepted, over-cap refused with no bytes and no `_clipboard`
  store, guarded cut both ways, `PromptScreen` `Input` copy, refusal notifications naming sizes
  not content, and a zero-log-records pin); `test_architecture` +1 (one-seam guard: `osc52.py`
  names no stdout/print/`os.write`, and no module builds an OSC 52 prefix by hand) plus the util
  purity list and the app.py size-guard line it documents; the keyhelp table grew its honest
  `ctrl+c` line.

## Deliberate non-goals and known limits

- No OSC 52 *query* (read-back) — the harness has no real terminal clipboard to prove a round trip
  against, and the plan allows only proven mechanisms. No clipboard history/daemon (§13 defers),
  no X11/Wayland, no new dependency: `textual==8.2.8`, `rich==15.0.0` unchanged.
- Mouse-drag selection copy over Static/panel text works through the screen's own mechanism and
  the same bounded seam, but P9 added no *new* drag semantics (the plan's non-goal stands) and
  `DataTable`/`Tree` are not text-selectable in 8.2.8 — Files copy is row-based, which is the
  widget's actual model.
- The prompt `Input`'s framework cut (`ctrl+x`) still deletes-then-copies without the editor's
  guard; over-cap there is a corner of framework behaviour, documented, not silently altered.
  `super+c`/`super+x` on kitty clients bypass the editor's cut guard (`ctrl+x` is the guarded
  chord; the super aliases belong to the `TextArea` itself).
- F7 — the TextArea's only select-all chord — is exactly the key §7 warns clients swallow; big
  selections therefore realistically come from shift-cursor chords (wire-proven) or the mouse, and
  the at-cap checks reach F7 only because the harness *is* the terminal.
- A copy into the *user's* clipboard is best-effort by the protocol itself: a terminal that
  ignores OSC 52 (or `clipboard.set` protections in tmux configurations) silently keeps its old
  contents. NHSD's contract is "the exact bytes left through the app's channel" — everything
  further is the client's policy, the same way §7's mouse truth is the client's.
- P8's "copy the power-refusal command" nicety: the seam now exists, but the printed command lives
  in a notification toast, which 8.2.8 gives no copy-from hook; wiring it means the notification
  history growing an action, which belongs to P13 (notifications/tray/audit), not to P9.
- **P10, P11 and P12 remain future work**: the VT screen model, terminal-widget integration and
  conformance hardening are untouched here — P9 only guarantees that when P12's child programs
  want to emit OSC 52 into "the same plumbing", the plumbing exists and is one bounded seam.
