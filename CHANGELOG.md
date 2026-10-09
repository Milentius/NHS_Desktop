# Changelog

Lines for `nhsd`, by roadmap phase (`architecture.md` §11). §11's cross-phase rule is that every phase
after P1 leaves a line here; P0 and P1 are backfilled in P2 because the rule arrived with the phase that
first needed a history.

## P9 — Clipboard integration (2026-10-08)

* **One bounded OSC 52 seam, and it is Textual's own channel.** `nhsd/util/osc52.py` (pure stdlib
  `base64`, no Textual import, added to the architecture test's util-purity list) builds the exact
  `ESC ] 52 ; c ; <base64> ST` sequence and writes it through `app._driver.write` — the same
  driver queue 8.2.8's renderer and its own (unbounded, **BEL**-terminated) `App.copy_to_clipboard`
  use. `NhsdApp.copy_to_clipboard` therefore *overrides* the framework method, which is what every
  framework-originated copy already calls (the focused `TextArea`/`Input`'s `ctrl+c`, the screen's
  mouse-selection `copy_text`, the `super+c` aliases): capped, ST, and an oversized payload is
  **refused whole** — no sequence exists to send, nothing truncates into the user's clipboard
  (§11's "stated, tested refusal"). An architecture test greps the package to prove no *second*
  OSC 52 emitter can grow beside the seam, and pins that `osc52` names no stdout, no `print`, no
  `os.write`. UTF-8 with `surrogateescape`: the odd byte a filename carried in is the byte that
  leaves; the base64 alphabet carries no CR/LF/ESC, so copied content cannot forge the framing.
* **The cap is 64 KiB of payload** (`MAX_CLIPBOARD_BYTES`) — not a new number: §11 P7's
  `SESSION_TEXT_CAP` is the desktop's existing verdict on one bounded burst over this wire, and
  §8's cap-output rule is satisfied by construction (one WriterThread item, worst case ~87 KiB on
  the link; measured in a running app at **1.31 ms** to build and emit one maximum copy — 87,393
  bytes of wire — **0.93 ms median / 1.03 ms max** across a 20-copy burst, worst loop heartbeat
  gap **11 ms** against Textual's 500 ms slow boundary — §13's "keep tiny bounded operations
  inline where the architecture says they are safe"). Refusals and successes notify
  through the **notification service**, by *size* only ("Copied 65,536 bytes", "Selection is
  65,553 bytes; the clipboard carries at most 65,536") — clipboard content never enters a toast
  body, a log (`osc52` produces zero log records, pinned by test), the session file or any disk
  state; accepted text still lands in 8.2.8's own in-memory paste register so the delivered
  `ctrl+v` keeps working, refused text does not.
* **Copy sources are exactly the selections 8.2.8 really has** (the investigation the plan
  demanded, recorded in full in `architecture/09-clipboard.md`): `TextArea.selected_text` (public,
  endpoint-order-independent, newline/Unicode exact, `''` when empty), `Input.selected_text`, the
  screen's drag-selection over `ALLOW_SELECT` content — and *no* text selection on `DataTable` or
  `Tree`, because 8.2.8 sets `ALLOW_SELECT = False` on both, which is why Files copies the
  **cursor row** P4 already models: `c` the path, `C` the name, measured to bind on `"C"` — the
  classic wire's Shift+C is the byte `'C'` and that is the key name, not `upper_c` (§0 P6's rule
  caught this one *before* shipping). No selection framework was invented; no editor chord was
  re-made either — `ctrl+c` in the editor is the `TextArea`'s own binding feeding the seam. The
  one addition is a guard on `ctrl+x`: 8.2.8's cut deletes *then* copies, so with a cap an
  oversized cut would destroy what it refuses to carry; `EditorView` reclaims the chord (the P6
  priority mechanism) and asks the seam's size question first — refused means the buffer is
  untouched, proven headless and on the wire.
* **Paste stayed paste (§11's own rule).** The driver's bracketed-paste frames (`ESC [ 200 ~ …
  ESC [ 201 ~`) written into a real pty's input channel land in the focused `TextArea`/`Input` as
  ordinary text — verified in the harness, asserted down to the disk file the dirty buffer did
  *not* touch. No OSC 52 query, no clipboard polling, no daemon, no X11/Wayland, no `pyperclip`:
  the dependency set is still exactly `textual==8.2.8` + `rich==15.0.0`. The phase's key audit
  also corrected two stale *quit* claims (README, `TooSmallScreen`): on this Textual, `ctrl+c`
  copies or hints, it does not quit — `q`/`ctrl+q` do.
* **Suite: 816 → 846 tests.** `tests/test_clipboard.py` (29): the encoding asserted as complete
  byte sequences with a hand-derived control case, ST-vs-BEL pinned, sizes/cap-boundary/oversize
  as data, the `emit` contract against a real `Driver.write`, and every copy source driven through
  the real desktop with `app._driver.write` captured — the escape test *fails if the base64 is
  wrong*, which is the §11 gate's own wording. `test_architecture` +1 (the one-seam guard), the
  app.py size floor moved 160 → 190 for the one method that must live on the `App` class, and the
  keyhelp table grew its honest `ctrl+c` line.
* **Real-pty harness: 92 → 129 checks** (fifteen numbered checks per required `TERM`, plus
  terminal-restore and no-write-to-disk annotations and the closing zombie gate): every
  clipboard claim is decided on the **raw bytes received on the PTY output channel** — clear
  before the action, locate the OSC 52 sequences (a BEL-tolerant finder, so a regression to 8.2.8's
  BEL writer cannot pass silently), base64-decode, compare byte-exact. Files path/name copies with
  Unicode and spaces; the editor selection with its newline; the guarded cut's bytes *and* an
  unchanged file on disk; a prompt `Input` copy; the 64 KiB maximum payload carried whole with the
  palette answering keys right after; one byte over refused with **zero** sequences on the wire
  and the size named on screen; an oversized cut refusing with the buffer intact; twenty keyboard
  copies flat on the desktop's fd/thread counts; `q` → 0 → session file → restart → restored Files
  window → `q` → 0; terminal restored at every boundary; no truecolour at the floor; no zombies.
  The harness also gained a `--p9-only` entry so the section can re-run without the full sweep.
* **Deliberately not here:** no OSC 52 read-back (nothing could prove the round trip), no
  clipboard history (§13 keeps that deferred), no copy-from-toast (P8's printed power command
  waits for the notification history to grow an action — P13's seam), no drag-selection beyond
  what 8.2.8 already provides. **P10 (VT screen model), P11 (terminal-widget integration) and
  P12 (conformance hardening) remain future work** — P9 only guarantees that when P12's child
  programs want OSC 52 in "the same plumbing", the plumbing exists and is one bounded seam.

## P8 — Session survival & power (2026-10-08)

* **§7 mitigation 1 is now a command: `nhsd-tmux`.** `nhsd/tmux_wrapper.py` (the second declared
  `[project.scripts]` entry — `tests/test_architecture.py` pins the two-door set exactly) execs
  `tmux new-session -A -s nhsd -- <this interpreter> -m nhsd`, *only* when tmux is on PATH and
  `TMUX` is unset; every other case (no tmux, already in a pane, or an exec that fails) simply
  runs nhsd, so the wrapper is insurance, never a point of failure (§6's degrade rule). `-A` is
  the resume: re-running the wrapper after a drop — or after a killed desktop — re-joins the
  live session instead of stacking a second one. The desktop command is `sys.executable -m nhsd`,
  not PATH's `nhsd`: inside a tmux server the pane's environment is the server's, and §14's
  consequence 9 (the two doors must not disagree about the interpreter) outranks the literal
  word after `--`. Measured on the real wire: detach ends the client 0 with the tty restored
  while the pane process goes on living; the next attach finds the *same pid* painting the same
  desktop — no session file involved, nothing killed, nothing nested (`make run-tmux` too).
  `ServerAlive` client advice was already in the README (§7's mitigation 2; verify, don't
  rewrite — now pinned by a test that reads the README).
* **Restart desktop is the quit path with a remembered answer.** `NhsdApp.restart_requested` is
  the whole new mechanism: the session menu's affirmative arms it, `action_quit_desktop` runs
  unchanged (dirty-changes veto included — "stay" *unarms* the restart, a quit-any-way saves
  first), and `__main__` then re-execs `sys.executable -m nhsd` with the original argv after the
  clean exit: fresh interpreter on the same tty, windows restored from the session file, the
  surrounding shell/SSH/tmux session untouched — §7's stated purpose, tested inside a live tmux
  session (the proof the image is new is a second debug boot marker in the cache log;
  `os.execv` keeps the pid). Not a palette entry (§14 P3: the palette lists apps; the doc says
  palette-free): `ctrl+delete` — verified to reach the screen past TextArea, Input and the
  workspace's own key history, measured: 8.2.8 binds that chord nowhere (`_ansi_sequences.py`
  maps `\x1b[3;5~`; the classic wire carries it) — plus the taskbar's `⏻ session` button.
* **Power actions without power.** Suspend/reboot/power off are argv data in one table
  (`launcher.POWER_ACTIONS`: `loginctl suspend`, `systemctl reboot`, `systemctl poweroff`),
  executed by the launcher like any other batch child. The confirmation dialog *names the
  machine* (§7) in title and question; a refusal — forced in tests with a scripted-PATH
  `systemctl` that exits 1 and a PATH nothing can be found in — lands as a notification
  printing the exact command for the user ("run this yourself: systemctl reboot"), the desktop
  staying up and taking keys. Never a retry, never elevation, never a password prompt (§9);
  copy-to-clipboard of the printed command is P9's seam and was left exactly there. One
  read-only run of the *real* `systemctl` (`is-system-running`) proves the plumbing against the
  actual binary; nothing on this box was asked to change state.
* **The architecture guard gained its first amendment, pinned per name.** §5's "argv is executed
  in exactly one place" is about the desktop's *children*; the launch boundary (`__main__.py`,
  `tmux_wrapper.py`) may `os.exec*` — a replace, not a spawn, nothing to track or reap — and
  nothing else: `os.system`, `os.popen`, `spawn*`, `create_subprocess*` and `import subprocess`
  still offend in those same files (a new probe test proves the exemption cannot smuggle a
  child in, and that `os.execv` outside the boundary still fails the build). `app.py`'s size
  guard moved 150 → 160 with one documented line added to `NhsdApp`; the `python -m nhsd` door,
  the `make` targets, the README ("Surviving a dropped session" is the section §0-P7 pointed at
  and did not exist) and `widgets/keyhelp.py` grew the P8 lines.
* **Suite: 779 → 816 tests**, all stdlib `unittest`: `tests/test_survival.py` (36 — the wrapper's
  exact argv and every decision branch with exec mocked and one real fallback subprocess run that
  never touches a live tmux server, the menu key from every focus sink, restart's save/veto/flag
  dance against the real app and the real session file, forced refusals against real child
  processes, the README docs that must not drift); `test_architecture` +1 (the boundary probe);
  floor cases `(80, 24)` / `(79, 23)` unchanged. Real-pty harness: P8 section, checks 77–84
  (whole-run total 82 → 92; the P8 section runs at the `TERM=xterm` floor) —
  wrapper boot into a real session named `nhsd`, detach survives, live re-attach (same pane pid),
  restart inside the session, refusal printed on the wire with keys still arriving, a SIGKILLed
  client (the dropped link, finally-blocks and all) leaving the desktop re-attachable and `q`
  then ending cleanly with the tty restored, no nesting inside a pane, no zombies; terminal
  restored at every boundary. Dependencies: still exactly two.

## P7 — Desktop lifecycle, workspaces, session persistence + terminal (2026-10-07)

* **The terminal is now a window, not a door.** Selecting Terminal opens an ordinary NHSD window
  (`apps/terminal`, rewritten) with a real shell running on a real pty behind it: `LauncherService` grew
  `launch_pty`/`write_pty`/`resize_pty`/`close_pty` (`pty.openpty()`, master on the event loop's
  `add_reader`, child in its own session and process group, `TERM=dumb`), so argv still executes in
  exactly one place and pty launches are tracked, group-killed and reaped by the same `Launch`
  machinery as every other run (§5). Output is scrubbed of escapes into a capped `RichLog`, input is a
  line at a time, and a resize re-issues `TIOCSWINSZ` — this is a *line* terminal by decision, not a
  half-built VT emulator (§0's P7 addendum owns the cost arithmetic). The child exiting closes the
  window through the single close path; closing the window SIGTERM→SIGKILLs the whole group and
  releases the master fd — no orphans, no zombies, verified over a real pty and by `/proc` in the
  tests. Measured against the box's real
  programs: `htop` and `vim` do not politely refuse `TERM=dumb`, they paint cell-diffs that arrive as
  bounded line *content inside the window* — the desktop frame never leaves the screen either way, and
  `App.suspend` appears nowhere in `apps/` or `shell/` (architecture test pins it), so selecting
  Terminal can no longer abandon the desktop.
* **Workspaces are real, and switching is one visibility pass.** `WindowRecord.workspace` + `WindowManager.switch_workspace`/
  `move_to_workspace`/`set_workspace_count`/`windows_on`; the taskbar shows the active workspace's
  windows with a `ws n/N` indicator; `alt+1..9` switches on kitty-protocol clients and
  `ctrl+pageup`/`ctrl+pagedown` on the classic wire (measured: `alt+digit` has no classic encoding,
  §0); `shell.workspaces` (1–4) is a live setting through the existing config bridge. The mechanism is
  §4's minimise (`display: none`), not mount/unmount — 8.2.8's `remove()` destroys composed children
  and leaves `is_mounted` stale-True, so unmounting would delete exactly the state the switch promises
  to keep. Z-order survives hidden (a WM-side `_stack`), focus is remembered per workspace, and the WM
  remains the only authority: the DOM learns visibility and nothing else.
* **The session file: `~/.local/state/nhsd/session.json`, and it is trusted like any other input.**
  `services/session.py` writes atomically (temp + `os.replace`, 0600 file in a 0700 directory), reads
  under a 256 KiB size cap, and re-validates every element — unknown app, wrong type, broken half,
  newer schema version — before it can affect a boot; garbage degrades to an empty desktop with a
  warning, never a crash (tests boot the desktop from six kinds of broken file). Save is write-on-change
  on a 2 s debounce plus a synchronous write on the quit decision and on unmount — the *decision* is
  what the §11 gate measures, so no debounce window can eat it. Windows whose body implements
  `save_state`/`load_state` (§3's hook protocol, duck-typed like `close_requested`) carry their state:
  the editor persists path, cursor and — up to 64 KiB — the dirty buffer itself, restored dirty.
  Oversize dirty buffers cannot ride silently: the quit dialog names them, quitting anyway says so in
  the next boot's notifications. Launched-command windows are run output, not state, and never persist.
  `AppSpec.workspace` (P2's pin) is honoured: a restored pinned window lands in its workspace.
* **One shutdown path, one veto.** `NhsdApp.action_quit_desktop` is where `q`, `ctrl+q`, SIGINT-adjacent
  signals and every future "logout" arrive; the active screen may veto (the dirty-changes dialog —
  §5's per-window guard grown to desktop scale), and its "yes" runs the save-then-exit the same
  function describes. Signals (`SIGHUP`/`SIGTERM`, e.g. a dropped SSH link already wrapped in tmux)
  skip the dialog — nobody is left to answer — but share the identical teardown, which is what keeps
  the mechanism one, not two. Tests killed the real harness process with `kill -9` and relaunched:
  same windows, same dirty text, exit 0 — §11's gate wording followed literally.
* **Suite: 730 → 779 tests**, all stdlib `unittest`, none touching the real `$HOME` (session suites
  point XDG at throwaway dirs); `test_session.py` (32: service discipline, restore, veto, caps) and a
  rewritten `test_terminal.py` (34: real pty children + the window's lifecycle, including the close-
  during-spawn race and the switched-workspace kill attempt that must *not* kill) join the architecture
  guards (no `pty`/`subprocess` outside the launcher service, `App.suspend` unreachable from UI, the
  banned-widget-attribute list grown by `_closed`). Real-pty harness: 58 → 82 checks at `TERM=xterm`
  and `TERM=xterm-256color`, terminal restored at every boundary, fd/thread counts flat (the harness's
  own included), no zombies.
* **The real-pty run earned its keep: it caught three product bugs the headless suite structurally
  could not see**, and each is fixed and pinned. (1) A focused Files `DataTable` — which *is* a
  `ScrollableContainer` in 8.2.8 — bound `ctrl+pageup`/`ctrl+pagedown` as page-left/right and silently
  ate the workspace chords; they are priority screen bindings now
  (`test_workspace_chords_survive_a_focused_table`). (2) Pressing the *already-active* window's border
  made Textual drop keyboard focus while the WM's active-window early-return skipped re-asserting it —
  the branch re-focuses now (`test_clicking_the_border_of_the_active_window_keeps_the_keyboard`).
  (3) The cascade counter never rewound, so windows after the first round landed further down-right
  than §4's geometry describes; an empty desktop restarts it (`test_cascade_restarts_when_the_desktop_empties`).
  The harness's own drag encoding was wrong too — mode-enable bytes written into the app's *input* are
  keystrokes, not a protocol switch — now raw SGR events only, and the corner drag measurably resizes
  the pty (the child's `stty size`: 6 46 → 12 54). The terminal's `Input` needed 8.2.8's
  `-textual-compact` class (via `add_class`; the constructor kwarg is dropped): with the tall border
  and a `height: 1` override, its content region was zero rows and the hint line never painted on a
  real terminal at all.
* **Docs:** README gains the P7 sections — workspaces, terminal limits, session recovery, and the §7
  disconnect-survival docs (tmux + `ServerAliveInterval`) the phase asked for; `architecture.md` §0's
  P7 addendum carries every measurement above, §3/§4/§5/§6/§7/§11 carry the delivered-shape notes.

## P6 — Editor, settings, theming (2026-10-07)

* **`apps/editor` is textual's `TextArea`, not a re-derivation of one.** Open (`ctrl+o` + the existing
  `PromptScreen`), edit, save (`ctrl+s`), save-as (`ctrl+shift+s`), new-file-on-name-that-does-not-exist
  yet — the whole phase with no tree-sitter, no LSP, no custom text widget (§10's trigger for
  `tree-sitter` was not pulled). The §11 P6 gate — *editing a 5 MB file does not block the UI event
  loop* — measured honestly first and only then shipped: `load_text` on the gate file (5 MB, 314k
  lines) costs **3.1 s on the loop**, and two of textual 8.2.8's hot paths turn out to be O(document)
  *per keystroke*: `WrappedDocument.height` re-summed by every rendered line (~0.9 s/key) and
  `DocumentBase.get_size` re-scanning max line width every refresh (~0.26 s/key). The phase's "very
  small adapter" is exactly those two caches (`apps/editor/text_area.py`, ~100 lines: a height cache
  invalidated with the wrap, and an incremental width multiset), installed by `__class__` upgrade with
  exact-type guards so a future Textual that fixes them turns the adapter into a no-op. With it:
  ~0.15 s keys on the gate file; the chunked feed (128 KB/hop) keeps p95 loop reaction inside
  Textual's own 500 ms `SLOW_THRESHOLD` throughout open and save — asserted with the §8 heartbeat
  instrument, and the save side additionally proves the write runs on a worker thread against a
  simulated slow (0.3 s) disk.
* **Saving is atomic by §6's rule, and a failed save cannot eat the original.** `FileService.save_document`
  writes `.nhsd-save-*` in the destination directory, fsyncs, restores the original's permissions
  (0644 for new files), and `os.replace`s — truncation never happens, the temp file never survives a
  failure, and the write is guarded by §9's boundary like every other change (reads stay unconfined;
  a link inside the boundary writes through to its target, the link itself untouched). A dirty buffer
  closing (`ctrl+w`, the title-bar `x`, the taskbar) runs `WorkspaceScreen.close_window`'s single path,
  which now consults a generic `close_requested()` hook on the window body — the Save / Don't Save /
  Cancel decision is a `ChoiceScreen`, the existing dialog family grown to N answers rather than a
  second framework. Cancel leaves the window and the buffer exactly as they were; a failed Save does
  too. Opening a file that does not exist yet yields an empty named buffer that creates on first save;
  UTF-8 is strict (invalid bytes are refused, not mangled), and CRLF files normalise in the buffer and
  restore on save — round-trip tested.
* **`apps/settings` is the config schema wearing a UI (§6's "the settings app is the primary
  editor").** Rows come from `Config`'s dataclasses — every field gets one, grouped by section, each
  marked with its default-vs-override state; validation is `settings.validate()` itself, so the app
  cannot write a config file the next boot would not accept, and a refused edit touches nothing.
  Writes go through `ConfigService.save()` (overrides only, atomic, 0600), never hand-rolled JSON.
  `theme.name` cycles the discovered theme files; `theme.color_system` cycles the capability tiers.
  Live-apply is declared per row with its consumer named (`live` / `new window` / `new launch` /
  `restart`): clock/sweep intervals re-arm and the theme repaints on `config.changed` (the new Signal
  the config service owns, `attach_owner`-ed by the screen); panel toggles and the bounded history are
  honestly marked restart, and the Files paging knobs are marked for the *next* window.
* **`services/theme.py` makes themes files and the 8-colour downgrade real.** A theme is a flat JSON
  map of semantic colour names — Textual's own field names (`primary`, `surface`, `panel`, …), because
  the repo's CSS already speaks them through `$variables` and a second vocabulary would be a second
  system — with a *separate explicit ANSI map* per theme: on a standard/8-colour terminal the service
  builds the `Theme(ansi=True)` variant from that table, so no RGB approximation reaches a terminal
  that cannot show it. Built-ins live in `nhsd/themes/*.json`, user themes in
  `~/.config/nhsd/themes/*.json` and win by name; a malformed file is skipped with a warning, and an
  unknown configured name resolves to the default with one — never a crash, never a colourless desktop.
  Capability comes from Rich's detection (`TERM` *and* `COLORTERM`, via `Console.color_system`, same
  instrument as `--version`) and `theme.color_system` can force any tier; `TERM=xterm` now ships
  ANSI-named themes and the pty run proves no `38;2` truecolour sequence ever appears in its output.
* **The registry grew by exactly two lines (§3's rule, still true).** `editor` and `settings` are
  ordinary apps: specs in their own packages, palette entries, `ctrl+l`/`ctrl+g` (classic control bytes — the pty run rejected `ctrl+comma`, which only exists over the kitty keyboard protocol, and `ctrl+b`, which is tmux's prefix; §0 P6 addendum), the editor's priority-reclaimed `ctrl+w` (focused, that chord belongs to the `TextArea` — cut-word-left — and classic `alt+letter` proved equally unavailable on the wire; §0 P6 addendum), singleton
  windows. `DesktopContext` grew `config_service` and `theme` — §3's list of what an app may reach,
  not a new pattern; `NhsdApp` is still 149 lines and `main()` still owns `--config` (the running
  desktop saves through the service that loaded it).
* **Two 8.2.8 API facts landed in §0's addendum the hard way:** bindings are collected from the
  *class* `__dict__` — an instance-assigned `self.BINDINGS` is invisible and a dialog built that way
  answers nothing (caught in tests, not in the field), and `Widget._name` is an internal attribute
  whose shadow silently explodes in `compose()`. Also recorded: `IsolatedAsyncioTestCase` starts its
  loop with asyncio debug mode, which inflates every measured latency ~8× on the hot document paths —
  the timing gate runs the loop the way production does.
* **Deliberate limits (all of them §0's measurements, none of them accidents):** pathologically long
  single lines (>1 MB/line) stay slow *to edit* — 8.2.8's cursor math is O(line) and that is the
  framework's floor, so the advice is `Terminal`→vim; undo granularity is the `TextArea`'s own batching
  (its 2 s / 100-character / edit-kind checkpoints from `textual.document._history`); `Ctrl-Z`/job-control inside editor windows is
  P5's known sharp edge unchanged; the desktop's `q` does not run the per-window close guard (P7
  session-save is the phase that owns "what survives quitting", §11). Suite: **649 → 730 tests**
  (editor 35, settings-app 16, themes 29, an architecture shadow-guard, and the phase-marker subtitle pin),
  real-pty checks **45 → 58** —
  both required `TERM`s included, terminal restored at every boundary, no fd/thread/zombie growth.
  **No new dependencies**: `textual==8.2.8`, `rich==15.0.0` are still the whole list, themes are
  stdlib `json`, and the no-`yaml`/no-`platformdirs` guard tests pass untouched.

## P5 — Terminal / external programs (2026-10-05)

* **The phase's decision point resolved to 5a, and only 5a shipped.** `App.suspend()` hands the *real*
  terminal to one interactive program at a time; the desktop freezes for the duration and resumes when
  the program exits. No pty emulator, no VT100 parser, no tmux pane scraping was written — §11 keeps 5b
  (the `Terminal` widget) after P6 as its own multi-session project, and this phase did not pretend
  otherwise. §0's P5 addendum records every measured fact behind the choice.
* **`LauncherService.run_interactive` is now the only synchronous `subprocess.run` in the codebase**,
  and argv still executes nowhere else (§5, still enforced by `test_architecture.py`). The blocking call
  is the design: the event loop is *not running* while the child owns the tty, and there is no other
  honest way to give a TUI the terminal it talks to directly. The child inherits stdio (no pipes, no
  pump, nothing to cap), shares the desktop's process group (it must read *our* tty), and is reaped by
  `run` itself — a zombie cannot be represented in the result.
* **Everything inside the suspend window becomes an `InteractiveRun` result — nothing may raise out of
  it.** Measured: textual 8.2.8's `App.suspend` has no `finally` around its `yield`, so one escaping
  `KeyboardInterrupt` — which is what ^C *is* there, because the restored termios puts `ISIG` back on
  and the foreground group contains nhsd — would strand the desktop mid-suspend with no way back.
  Ctrl-C maps to `STOPPED`, exec failures to `FAILED`, and a `which` pre-check refuses missing programs
  *before* the desktop blinks out.
* **The capability check lives in the shell, the service stays UI-free.** `WorkspaceScreen` injects
  `_terminal_handoff` as an opaque callable: it checks `Driver.can_suspend` (False for the headless/web
  drivers, so the refusal is deterministic under `run_test`) *before* entering `App.suspend`, because
  the no-driver case no-ops silently and would otherwise run the child over an owned terminal. The
  refusal crosses the service boundary as the service's own `HandoffUnavailable` — `services/` still
  imports no `textual.app` (§2's test still passes, unchanged).
* **`apps/terminal` is a picker, not an emulator**: shell (`$SHELL`), htop, vim — three rows, missing
  programs `disabled` so the cursor cannot land on them (8.2.8 `ListView`/`ListItem`, verified), one
  note line that says plainly what will happen, and a status row for the outcome. Registered via the
  registry (`ctrl+t`), singleton like every other window. The first pty run caught the P4 trap
  repeated: a wrapped `height: auto` note silently clipped the third program row at the default
  48×12 — every widget in the view is now `height: 1` or `1fr`, which also fits the 32×8 minimum.
  And the shell check learned that Debian's `/etc/bash.bashrc` rewrites `PS1` even under a throwaway
  `$HOME`: what proves a shell runs on a pty is the line discipline's echo and the child pid in the
  process table, not prompt text. `NotifyService` and the system/files services were not needed by
  the gate and are unchanged; `session`/`theme` stay reserved.
* **Resize mid-run resumes coherently by construction**: the SIGWINCH handler is default while suspended
  (the *child* gets it and repaints), and `start_application_mode` posts a `Resize` from the real
  `shutil.get_terminal_size()` on resume — so §4's clamping runs against the size the user dragged to.
  SIGHUP during a run is deferred (the frozen loop cannot fire `add_signal_handler` callbacks) and exits
  cleanly the moment the child ends — asserted on a real pty. §11's "session file valid" gate item is
  N/A until P7: there is no session file yet, and the harness says so rather than testing nothing.
* **No new dependencies** (`textual==8.2.8`, `rich==15.0.0` — `pty`/`termios`/`fcntl` stayed in the
  harness, not in the app). Tests: 629 → **649** (`tests/test_terminal.py`, 20 — suspend/resume
  window bookkeeping, exit codes, not-found-before-handoff, busy guard, ^C/OSError/
  exception-inside-window all resume, a handoff whose `__enter__`/`__exit__` fails is still a result,
  gate refusals as data, reaping/no-zombie via `/proc`, batch-path isolation on signal and table,
  headless refusal through the real wiring, picker UI with disabled-skip and `$SHELL` handling).
  Real-pty checks: 34 → **45** (shell runs as a child pid with the pty's own echo, `exit` returns a
  repainted key-taking desktop, htop takes the tty with canonical mode off measured on the slave,
  `TIOCSWINSZ` mid-run resumes at the new size with the palette working, two cycles with no
  fd/thread growth, SIGHUP mid-run deferred-then-clean-exit-0, terminal restored, no zombies at any
  boundary).

## P4 — File manager (2026-10-05)

* **`services/files.py` grew into the phase's real service.** `DirectoryScan` is a resumable, bounded walk
  (`next_batch(n)` holds one open `os.scandir`; entries past `files.max_entries` are *counted*, not stat-ed,
  so the total stays truthful while memory and rows stay bounded — measured on a real 100,000-entry
  directory: 0.11 s for the whole pass, 2.9 s to create it, 0.57 s for the `rmtree` the trash avoids).
  `list_directory` is now the same code path with `count_rest=False`, so the one-pass and batched forms can
  no longer disagree about the cap.
* **§9 confinement as pure functions** in `util/paths.py`: `absolute`, `resolve`, `shorten`, `within`, and
  `confine(target, root, protected=…)` returning a `Confine` verdict with a *reason*
  (`outside` / `symlink` / `unresolvable` / `root` / `home` / `system`). Two comparisons, not one: the
  written path against the written boundary (refuses `..` traversal) and the resolved path against the
  resolved boundary (refuses a symlink that leaves) — comparing only the resolved pair would make every
  entry of a symlinked `$HOME` look like an escape. `FileService.guard()` is applied to every mutation
  (trash, rename, new folder, restore destination) and to no read: browsing is not confined, changing is.
* **The trash, not `rmtree`.** `move_to_trash` is `os.rename` into `~/.local/share/nhsd/trash/<stamp>-N/`
  with an `info.json` manifest (name, original path, kind, time), so a directory moves as one link update
  and its subtree is never walked. Cross-filesystem (`EXDEV`) is a refusal, not a copy — `shutil.move`'s
  fallback is exactly the recursive delete §11 forbids, and it is now banned by name in
  `tests/test_architecture.py::DeletionSafetyTest`, which parses every module in `nhsd/` and has its own
  probe test. `restore_from_trash`, `purge_trash_entry` (file → `os.unlink`, *empty* directory →
  `os.rmdir`, non-empty directory → **refused**) and `empty_trash` complete it. `create_directory` and
  `rename_entry` validate names (`.`/`..`/`/`/NUL/control chars/300 chars are refused) and never overwrite.
* **`DirectoryWatch`** — Textual's `FileMonitor` on **exactly one** directory: `set_path` replaces the
  monitor rather than calling `add_paths` (which only ever adds, and would quietly become a tree poll),
  `poll()` is drivable by a test, `rebase()` accepts the mtime step our own rename caused so it is not
  reported back as a third-party edit, and `stop()` runs on unmount. One `os.stat` per tick, asserted.
* **`apps/files/` is now the file manager** and still exactly three files (§2's cap). `view.py`: a
  `DataTable` that is bounded *and* paged (`files.page_rows` rows materialised, `,`/`.` between pages),
  sorting and filtering done in memory over what the worker already returned (2,000 entries sort in 1 ms),
  a scan advanced in `files.scan_batch` chunks with an `asyncio.to_thread` hop between each so the loop
  paints and takes keys throughout, and fifteen key bindings. `tree.py`: the navigation tree Textual does
  not give us — plain `Tree`, children added by hand on expand, one bounded scan per expansion,
  generation-stamped so a load that lands after navigation cannot write to the DOM, and labels built as
  `Text` because 8.2.8's `Tree.process_label` would render a file named `[b]bold` as `bold`.
* **`widgets/dialog.py` gained `ConfirmScreen`**, which §2 had reserved for this phase: a delete asks, and
  the question names the full path and the trash it is going to. A refusal happens *before* the dialog:
  asking permission for an action that will be refused trains the user to press `y`.
* **New settings**: `files.root` (the mutation boundary — absolute or ignored with a warning, the §6 rule,
  and the window opens inside it), `files.trash_dir`, `files.page_rows`, `files.scan_batch`,
  `files.watch_seconds`.
* **One P1 integration change, deliberately small.** `Window.focus_content()` gives the keyboard to a
  window's content (its `initial_focus()` widget, else its first focusable descendant, else the frame as
  before). Bindings resolve *upward* from the focused widget, so while the WM focused the frame every
  app-declared key sat below the focus and was unreachable; no earlier app read a key from inside its
  window, which is why four phases of tests could not have caught it. `AppSpec` geometry, the registry,
  stacking, clamping and the taskbar are unchanged, and `files` keeps `default_size = None`.
* **Measured corrections, all in §0's P4 addendum**: `is_mounted` is not a teardown guard (children go
  before the parent is told → `NoMatches` out of a worker); `Path.is_dir()`/`exists()` re-raise `EACCES`
  on 3.13; `resolve(strict=False)` neither raises *nor* resolves on an unsearchable component or a symlink
  loop, so §9 gates the operation rather than trusting the guard there; `Pilot` has no `type()`;
  `DirectoryTree` stats every entry on the event loop; the 100k walk was slow because of *our* repaints,
  not `scandir`; and a one-row `Static` silently clipped the sort and page markers at the default 48×12
  window, which is why the status line now picks its segments by measured width and drops whole ones.
* Tests: 487 → **629**, of which the P4 cases are `tests/test_files.py` (118 — scans, boundary, trash,
  watch, mutations), `tests/test_filemanager.py` (69, new — table bounds, keyboard, tree, watcher, trash
  through the UI, worker discipline, registry integration, and `LargeDirectoryGateTest` over 100,000 real
  files), `tests/test_architecture.py`'s new `DeletionSafetyTest` (30 in that module) and
  `tests/test_paths.py` (17). Real-pty checks: 21 → **34** (`ctrl+f` opens, the 100k walk is incremental
  and bounded, sort/page/filter/refresh/trash/restore/refusals all exercised on a real tty, no fd or
  thread growth over six refreshes, terminal restored, `q` exits 0). Three consecutive full-suite runs
  green; one test that typed into a prompt before Textual's deferred focus had landed was found flaking
  under full-suite load and now waits for the focus instead.

## P3 — Launcher, registry, app lifecycle (2026-10-05)

* **`apps/registry.py`** — `APPS` (a tuple of `AppSpec`) plus `spec(id)`, and one
  `textual.command.Provider` that turns every entry into a palette command. The list *is* the plugin
  system (§3): no discovery, no entry points, no second search UI.
* **`AppSpec`** (`nhsd/apps/__init__.py`) — frozen declaration: id, title, category, `(collapsed,
  expanded)` glyphs, factory, `default_size`/`min_size` (both `None` = the §14-confirmed `wm/geometry.py`
  numbers), `singleton`, `workspace` (P7 reads it). It cannot live in `registry.py` without a circular
  import, and `tests/test_architecture.py` now pins that: registry names apps, nothing outside `apps/`
  may (`test_only_the_registry_names_an_app`, with a probe for the relative-import spelling).
* **`shell/context.py::DesktopContext`** — the single object an app receives (§3): `app`, `config`,
  `launcher`, `system`, `files`, `notify`, `wm`, plus `open_app(id)` and `post_exit(message, …)`.
  Built on `WorkspaceScreen.on_mount` because both the services and the window manager need a mounted
  screen; `DesktopContext.for_app(app)` is how the palette finds it, since `ctrl+p` is a priority binding
  that also fires above a modal.
* **Command palette enabled** — `ENABLE_COMMAND_PALETTE = True`, `COMMANDS = {AppCommandProvider}`, so
  `ctrl+p` is the launcher: fuzzy matching over the registry, `enter` opens the app, `esc` does nothing.
  The palette is switched off below the 80×24 floor (§4: nothing there can own a window), so the key is
  honestly dead rather than offering apps that cannot open.
* **Singleton semantics moved into the WM** — `WindowManager.open_spec(spec, context)` +
  `record_for_app(spec.id)` + `WindowRecord.app_id`. The shell's `_app_records` map and `_build_app`
  if-chain are deleted; closing a window forgets the app with the record, so reuse cannot go stale.
* `workspace.py` no longer imports an application; the three app keys (`ctrl+a/s/f`) are now three
  strings that name registry ids, and each `apps/<name>/__init__.py` exports `SPEC` + `create(desktop)`.
* Taskbar hint names `ctrl+p` (`ctrl+a/s/f` remain bound and remain documented in `?`); `?` gained the
  palette key, and `tests/test_wm.py` reads the app's *instance* bindings because textual adds `ctrl+p`
  there, not to `App.BINDINGS`.
* **No new dependencies.** `textual==8.2.8` + `rich==15.0.0`, unchanged (§10).
* Tests: 453 → **487** (`tests/test_registry.py` 29, five new registry rules in `test_architecture.py`).
  Real-pty validation re-run end to end: all 21 checks pass, including palette-from-real-bytes,
  close-and-reopen, and a `TIOCSWINSZ` shrink/grow through the floor — the harness had to stop exporting
  `LINES`/`COLUMNS` for that check to mean anything (§0 P3 addendum: Textual reads them before the device).

## P2 — Services, first apps, real processes (2026-10-04)

* **Launcher** (`nhsd/services/launcher.py`) — the only place argv is executed. `asyncio.create_subprocess_exec`
  with the typed line split by `shlex` (never `shell=True`), stdin `/dev/null`, both pipes captured into bounded
  ring buffers, each child in its own session so stop/kill reaches the whole process group, SIGTERM escalating
  to SIGKILL, and one reaping task per child. `tests/test_workspace.py::RunCommandTest` and the real-pty pass
  both confirm a child cannot outlive the desktop.
* **System service** (`nhsd/services/system.py`) — `/proc/stat`, `/proc/meminfo`, `/proc/uptime`,
  `/proc/net/dev`, `os.getloadavg()`, `shutil.disk_usage()`, `/etc/os-release`. Parsers are pure and take text,
  so a truncated or nonsense `/proc` file is a unit test rather than a monkeypatch. Snapshot publishes only when
  a *displayed* value moved (§8 diff-before-signal); disk usage runs in a thread with a timeout on its own
  slower cadence.
* **Files service** (`nhsd/services/files.py`) — bounded `os.scandir` enumeration with kind classification
  (dir/file/link/other, broken links marked), `~`/relative path expansion via the §6 resolver, and a byte-budgeted
  read that cannot be tricked by a pseudo-file claiming size 0. Missing, unreadable, deleted-mid-scan and
  non-UTF-8 names come back as data, never as exceptions. `scan()` is the off-loop form the UI must call.
* **Notify service** (`nhsd/services/notify.py`) — bounded history and a `Signal`; the shell bridges it to
  `App.notify`. No DBus, no `notify-send` (§5).
* **Apps** — `apps/about` (incl. the §9 "what nhsd can touch" panel), `apps/system` (metrics + CPU sparkline),
  `apps/files` (read-only `DataTable` listing, scanned in a worker). Keys `ctrl+a` / `ctrl+s` / `ctrl+f`;
  re-opening an app focuses its window.
* **Run a command** — `ctrl+r` → `PromptScreen` → a `ProcessOutput` window (`widgets/process.py`) with stdout,
  `[err]`-labelled stderr, exit status, and a "n more lines not shown" counter.
* **Panel** now shows load, free memory and CPU, pushed from the service; it writes only when the line changed.
* `ctrl+o` and the P1 demo window removed; `PlaceholderBody` moved to `tests/helpers.py` (§14 amendment).
* **§9 sanitising** — control characters stripped at the source for anything that reaches the screen or the log
  (`Launch.command`, `Launch.error`, service hostname), and the in-app log ring now redacts secret-shaped
  arguments like the file sink does. The argv that is *executed* is never rewritten.
* **`docs/psutil-memo.md`** — the measured dependency verdict. **No new dependencies**: psutil is not added
  (it is not faster at per-process tables either, because it reads the same `/proc` files).
* Tests: 223 → **453**, including the §8 p95 reaction-time gate (`ResponsivenessTest`, with a control test that
  blocks the loop on purpose to prove the measurement can fail). Fixed two latent test bugs found while wiring
  P2: the app-crossing detector read the wrong AST index and missed three import spellings, and one P1 test
  asserted on a clock-written counter without parking the clock.

## P1 — Window manager (2026-10-03)

Free-floating windows on one screen: `wm/geometry.py` (pure rules), `wm/record.py` (model),
`wm/window.py` (`WindowLayer`/`TitleBar`/`Window` + messages), `wm/manager.py`; focus broker on
`WorkspaceScreen`, taskbar buttons, title-bar drag, corner resize, minimise, z-order by DOM order,
`?` help overlay, Resize clamping, 223 tests, real-pty drag/resize verified.

## P0 — Skeleton and terminal honesty (2026-10-02)

Project `.venv`, `python -m nhsd` with the four reserved flags, layered JSON config over a stdlib XDG
resolver, rotating + ring logging with redaction, the 80×24 minimum-size gate (`TooSmallScreen`,
threshold-crossing only), desktop shell with panel and taskbar, `SIGHUP`/`SIGTERM` routed through
`App.exit()` so the tty always comes back, and `tests/test_architecture.py` guarding the dependency and
layering decisions.
