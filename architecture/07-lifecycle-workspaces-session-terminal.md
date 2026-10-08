# Desktop lifecycle, workspaces, session persistence, terminal (Phase P7)

> Verbatim split of `../architecture.md` — the original document, preserved unchanged and
> authoritative. This file copies: §7 "SSH considerations", the §11 "P7" roadmap entry, and
> the §0 "P7 implementation addendum". The §4 workspace/mechanism text this phase amended
> lives in `01-window-manager.md`.
> "§n" references point to numbered sections of the original; see `README.md` for the map.

## 7. SSH considerations

The most under-designed part of terminal desktops. Treat the terminal as an unreliable, capability-unknown,
high-latency network device.

**Scope, decided:** `nhsd` does **not** own authentication or login. It is launched inside an already
authenticated SSH session and P1 starts directly on the desktop — no login screen, no lock screen, no session
broker, no credential handling anywhere in the shell. "Logout" in this document always means *exit `nhsd` and
hand the terminal back to the user's shell*, never tear down the SSH session. Power actions that need
privilege degrade to printing the command (post-P7, §13), because owning them would smuggle an
authentication problem back in.

**Terminal size changes.** `Resize` is normal, not exceptional: window resizes, font-size changes, mobile
clients, `tmux` pane changes. Requirements: the **80×24 floor is enforced in one place** (`WorkspaceScreen`'s
resize handler, deciding whether to push/pop `TooSmallScreen`), never inside widgets; while the desktop is
shown, every window clamps into new bounds (§4); never assume a size (bound-check against `self.size` at use
time). Two implementation traps: (a) resizing a terminal window by dragging fires `Resize` many times per
second — debounce or gate only on *threshold crossing*, otherwise the push/pop of `TooSmallScreen` becomes a
repaint storm on exactly the links that are already slow; (b) `tmux` panes can hand us a size the client
supports but the pane does not, so re-read the real terminal size rather than trusting the last event. Also
support `TEXTUAL_DRIVER=linux_inline_driver` later as an "embedded in my shell" mode.

**Terminal capabilities.** Never trust `TERM`. At startup: read `TERM`, `COLORTERM`, check the detected colour
system, and probe for mouse and synchronized-output (Textual already queries DEC 2026 and fires
`TerminalSupportsSynchronizedOutput`). Surface the result in a `capabilities` debug command so that "the UI
looks wrong over ssh" is answerable from inside the app instead of by guessing. If 8-colour, apply the §6
downgrade.

**Mouse.** SGR mouse is available (`kmous=\E[<`), and Textual delivers `MouseDown/Move/Up/Scroll*`/
`MouseCapture`. Mouse must stay **optional**: window dragging and resize handles are conveniences with keyboard
equivalents (§4 bindings). Some clients (and `ssh -t` through odd ttys) report mouse incorrectly or eat
clicks into selection. Provide a `mouse_enabled` config knob that calls `capture_mouse`/disable, so a user can
restore native terminal text selection — this is the single most common SSH-TUI complaint.

**Keyboard input.** `App.ENABLE_COMMAND_PALETTE` + bindings cover discovery. Expect: no numpad parity across
terminals, some keys arrive as escape sequences after `ESCAPE_DELAY=0.1` (so never design a modal that depends
on bare `Esc` timing), kitty keyboard protocol may or may not be negotiated (there is a
`DISABLE_KITTY_KEY` escape hatch), and function keys are commonly swallowed by the client (F1/F11 fullscreen
in browsers, F12 devtools). Rule: **every function binding needs a `ctrl`/`alt`/`meta`-key or palette
alternative**, and default bindings should avoid bare function keys.

**Disconnect / reconnect.** Textual restores the terminal on clean exit, but a dropped TCP connection does not
run our `finally` blocks reliably. Mitigations, in order of value:
1. Wrap execution in **tmux session survival** (tmux is installed here; GNU `screen` is not): the launch
   script should `exec tmux new-session -A -s nhsd -- nhsd` when tmux exists and we are not already inside
   tmux. This makes a dropped SSH session resumable instead of fatal, and it is 2 lines.
2. Client side: recommend `ServerAliveInterval 30` / `ServerAliveCountMax 3` in the README, so idle sessions
   are not killed by NAT.
3. In-app: on `SessionEnd`/`SIGPIPE`/write failure, exit non-zero and *last state saved*; keep the session
   file cheap and always-valid (write on change, not only on exit) so a reconnect restores the same windows.
   **Delivered in P7 exactly as written:** `session.json` is rewritten 2 s after the last change that marks it
   dirty (one-shot timers fed by the WM's `windows_changed` signal — not a poll loop) and once more on every
   exit route — `q`, `ctrl+q`, SIGHUP and SIGTERM all end at the one `WorkspaceScreen.on_unmount`, where the
   save runs *before* the launcher's kill list, so the file records windows and never the aftermath. SIGHUP
   additionally skips the P7 dirty-changes veto: a dropped link has nobody left to answer a dialog (§7's own
   "exit-with-last-state-saved" is the answer). The tmux wrapper in (1) and the client config in (2) remain
   launch-script / README concerns — see README "Surviving a dropped session" — not nhsd code, per §13.
4. Never leave the terminal in raw mode, mouse-reporting on, or alt-screen active after an abnormal exit —
   verify by `kill -HUP`/`kill -9` and then checking that the shell still behaves (this is a real test, §11 P1).
   `Driver.no_automatic_restart` matters for how the app reacts to the tty dying; check it rather than assume.

**Latency and slow connections.** The renderer, not Python, is the bottleneck: bytes/sec on the wire.
- Set `TEXTUAL_ANIMATIONS=none` (valid values `none|basic|full`, verified) and `TEXTUAL_SMOOTH_SCROLL=0`
  (the env var backing `constants.SMOOTH_SCROLL`), and consider `TEXTUAL_FPS=15` (backing `MAX_FPS`, default
  60) when `latency > ~80 ms` or when the user says "laggy" — measured, not guessed; expose all three as
  config keys that the launch wrapper translates into env before `app.run()`.
- Never repaint on a data tick that produced no change: services must diff-before-signal (`cpu 12.3% → 12.3%`
  emits nothing).
- Batch: one `set_interval` driving the panel, not one per metric widget.
- Cap output volume everywhere (log tails, `RichLog` max lines, directory rows) — a `du -sh /` that dumps
  200k lines over a 3G link will wedge the session.
- `MAX_FPS=60` is wasted over SSH; the effective ceiling is the link. Do not add a paint-rate limiter of our
  own before measuring — Textual already coalesces.

**Graceful session end.** Handle `SIGHUP`/`SIGTERM` → save session → `App.exit()` → restore terminal. Provide
explicit `q`/`ctrl-q` "logout" and separate "restart desktop" so a user can recover a wedged UI without
killing the SSH session (which would leave the terminal in an unknown state). Do not offer host
shutdown/restart from the UI without an explicit confirmation dialog naming the machine (§9).

*Roadmap entry — original §11:*

**P7 — Desktop lifecycle, workspaces, session persistence + terminal**
Objective: it survives your workflow, and "Terminal" never takes the desktop away.
Components: `services/session.py` (write-on-change, restore at start), workspaces (show the current subset,
`alt-1..4` on capable clients + `ctrl+pageup`/`ctrl+pagedown` on the classic wire, pinning), the embedded
line-mode terminal (5b-lite: real pty, no VT parser — §0's P7 addendum owns the why), the one shutdown path
with its dirty-changes veto, and the README's disconnect-survival docs (tmux + `ServerAliveInterval`, §7).
Deps: none new.
Gate: kill the process uncleanly, relaunch, same windows/state; workspace switch with 10 windows across
2 workspaces keeps windows, geometry and z-order; the terminal opens, computes, closes — all inside NHSD.

> **P7 delivered 2026-10-07.** The three acceptance lines — the terminal never abandons the desktop, windows
> survive switching, state survives quitting — are met, and each was measured before being believed (§0's P7
> addendum carries every fact; the CHANGELOG entry carries the narrative). What shipped:
> `LauncherService.launch_pty`/`write_pty`/`resize_pty`/`close_pty` (argv still executes nowhere else; a pty
> launch is a `Launch`, so tracking, group-kill and reaping are the same machinery — `shutdown_now` takes the
> master fds too); `apps/terminal` rewritten as a normal window with a real shell on it (`TERM=dumb`, escape
> filter, capped `RichLog`, line-at-a-time input, self-close on `exit`, `on_app_close` kills the group,
> failures land as notification + status and the window stays); `WindowRecord.workspace` +
> `WindowManager.switch_workspace`/`move_to_workspace`/`set_workspace_count`/`remember_active` with the
> visibility mechanism §4's minimise already blesses (8.2.8's `remove()` is terminal — measured, §0); the
> shell wiring (`alt+1..4` + the classic pair, the taskbar's workspace filter + `ws n/N` hint, `shell.workspaces`
> live through `_on_config_changed`); `services/session.py` + `shell/workspace.py` restore/save (write-on-change
> 2 s debounce, atomic, 0600, schema-checked element-by-element, bootable from garbage); the `save_state`/
> `load_state`/`on_app_close` hooks (editor, files; §3's protocol, duck-typed like `close_requested`);
> `NhsdApp.action_quit_desktop` as the single shutdown path with the screen's dirty-changes veto (signals
> skip it, `ctrl+q` joins it). Deliberate limits, §0's measurements behind each: the terminal is a
> **line** terminal (full-screen programs refuse or print nonsense *as content* — the 5b VT parser stays its
> own multi-session project), a pty child has no controlling terminal (job-control signals aren't
> line-discipline-generated — `close_pty` kills the group; ^Z-style tricks are out), dirty buffers larger
> than 64 KiB cannot ride in the session file (they stop a quit and name themselves first; nothing is
> ever silently cleaned), a launched command's window is not restorable state (a launch is run data, §3),
> and the session file is opt-out only by deleting it — `~/.local/state/nhsd` is the documented recovery
> (§6). Real-pty validation: 58 → 82 checks at both required `TERM`s, terminal restored at every boundary,
> no fd/thread growth, no zombies, and §11's kill -9 gate run verbatim. Suite: **730 → 779 tests.**

### P7 implementation addendum (verified in `.venv` against real input, 2026-10-07)

Facts P7 measured — against textual 8.2.8 in headless tests, against real ptys at both required `TERM`s,
and against real child processes on Linux. Each changed how the phase was built, and §4/§5/§7/§11's P7
notes all point back here.

- **`remove()` is terminal in 8.2.8, and `is_mounted` lies afterwards.** An unmounted `Window` cannot be
  mounted again: `Widget.remove()` runs the full prune — child message pumps stop, `_nodes` empties — so
  a composed body (editor text area, files tree, terminal log) is *destroyed*, not parked. Worse, the
  removed widget's `is_mounted` stays `True` (the flag is set on mount and prune does not clear it), so a
  re-mount guarded by `if not widget.is_mounted:` silently skips and the window is gone. Measured with a
  mount → remove → remount probe before any workspace code shipped. The mechanism §4's minimise already
  used — stay mounted, `display: none` — became the workspace mechanism; §4's note owns the consequences.
- **A pty child does not acquire a controlling terminal, so the master closing is *not* the death notice.**
  `asyncio.create_subprocess_exec(..., start_new_session=True)` with the slave fd as stdio gives the child
  its own process group but no ctty (setsid detaches one; the stdio fd is never claimed). Consequences
  measured in the launcher: closing the master leaves a `sleep` child running, `^Z`-style job-control
  signals are not line-discipline-generated against our reader, and SIGWINCH *is* delivered on resize
  (the pty size is the pair's, not the ctty's). So `close_pty` does the reliable thing — kill the *group*
  (SIGTERM, grace, SIGKILL, the batch path's own escalation) — and the master teardown is about fds, not
  about death. `TERM=dumb` follows from the same absence: with no screen model we must not hand the child
  an environment that tells it a screen exists; cooperative shells print prompts, full-screen programs
  print *nonsense* — measured: htop on this box paints blank cell-diffs and vim its tilde screen, both
  as ordinary lines — and either outcome is *content* inside the window, never a screen lost.
- **The suspend door (P5's 5a) measured bad and stayed shut.** `App.suspend()` hands the user's terminal
  to a foreign program and returns afterwards — the 8.2.8 path works but the desktop is *gone* while the
  child runs, and every §11-P7 acceptance line ("selecting Terminal never abandons the desktop") fails
  by construction while it is open. `LauncherService.run_interactive` and the handoff gate remain as
  tested service machinery (P5's addendum keeps its facts) — nothing in the desktop wires to them. The
  terminal that shipped is 5b-lite: real pty, real winsize, real reaping; line rendering, escape filter,
  whole-line input. No VT parser was written, which is what §5 always said the full path costs.
- **`Widget._closed` is framework property, not a slot — and shadowing it wedges the teardown handshake.**
  The terminal view's "my window is going away" flag started life as `self._closed`; with it set, the
  widget's message pump refused to finish its prune handshake and close hung. Same family as `_name`
  (P6) and `_render`: any `_`-single underscore attribute on a `Widget` subclass must be checked against
  MessagePump/Widget internals first. The flag is `_window_closed` now, and `test_architecture` has the
  growing banned-attribute list.
- **Screen result callbacks are *called*, not awaited.** `Screen.dismiss(result)` invokes the pushed
  callback and drops the return value; an `async def` callback therefore never runs (the coroutine is
  created and abandoned). The quit dialog's "yes" is `_quit_now`, synchronous: the session save is
  synchronous file I/O on the exit path (µs for a ≤256 KiB JSON — §5's own policy line) and `App.exit()`
  follows it in the same breath.
- **`alt+digit` does not exist on the classic wire, and neither did the taskbar's start-up sync.** Two
  separate measurements, same lesson as P6's key table. Kitty-protocol terminals deliver `alt+1..9` and
  headless `pilot.press("alt+1")` agrees; a plain xterm sends `ESC` `'1'`, which arrives here as the bare
  digit (the P6 ESC+letter probe generalised). The workspace chord therefore ships twice: `alt+1..9` for
  capable clients and `ctrl+pageup`/`ctrl+pagedown` (`\x1b[5;5~`/`\x1b[6;5~` — classic bytes that
  *survive* the encoding, verified through the harness) for everyone else. Those two chords are
  **priority** screen bindings, because 8.2.8's `ScrollableContainer` — which `DataTable` is — binds
  `ctrl+pageup`/`ctrl+pagedown` as page-left/right, and a focused Files table silently ate the
  workspace key (measured on the real wire; every headless switch had been calling the action, never
  the key). Same lesson as §0 P6's `ctrl+w`: a key the desktop promises *whatever is focused* cannot
  live below a child's binding. And `Taskbar.sync_windows`
  fired during `DesktopWorkspace.on_mount`, before the taskbar's own compose had mounted
  `#window-buttons` — a `MountError` traceback printed on every boot with ≥1 window while the strip
  *looked* right (the next sync fixed it). The guard is `is_attached`, not `is_mounted`: `mount()`
  raises exactly on the former, and the latter is no help — it stays stale-True after a prune (§4's
  measurement). Start-up syncs now buffer into one pending state that
  `Taskbar.on_mount` flushes; §8's "one sync per model change" is what makes last-write-wins correct.
- **Focus before mount is focus twice, and the second one wins wrong.** `Window.focus_content()` reaching
  for the body's input during the window's own mount gets overridden by the screen's post-attach
  `screen.focus()` — the window opens with focus on nothing. `_keyboard_focus` defers through
  `call_later`, which lands after the attach sequence settles; the tests press a key afterwards rather
  than trusting `focused` mid-mount.
- **A height-1 `Input` inside a `tall`-bordered box paints nothing.** 8.2.8's `Input` is a height-3
  widget whose two-row `tall` border *includes* the content row: `TerminalView > Input { height: 1 }`
  left content height 0 — the placeholder (the window's only hint line) never painted on a real
  terminal, while every headless test passed because key events route through *focus*, not layout.
  Measured further: `Input(classes=...)` is silently dropped by 8.2.8's constructor, so the borderless
  `-textual-compact` variant — the honest height-1 shape — has to arrive via `add_class`. And the
  wire's own lesson for the harness: writing `CSI ? 1000 h`-style mode enablings into the app's
  *input* channel is not a terminal mode switch, it is keystrokes, and they land in the focused
  widget as typed text (`^[?1000h…` painted across the status line, measured) — raw SGR *event*
  bytes are all a drag needs.
- **Session files are untrusted input the moment they are on disk.** Every element of a loaded session is
  re-validated (`_window_entry`: app id known, workspace in range, ints are ints), an oversize file
  (256 KiB) is ignored whole, a file whose `version` is newer is read best-effort with a warning, and a
  per-window `load_state` that raises skips *that window* and keeps the rest — the boot tests feed
  garbage (wrong types, unknown apps, half an entry list, 1 MB of JSON) and assert the desktop comes up.
  The write side is atomic temp+`os.replace` at 0600 under a 0700 directory, §6's rules, because §7's
  "never lose the user's session" cuts both ways: a torn file is the same failure as none.
- **A dirty buffer either rides the session or stops the quit — it is never silently cleaned.** The editor
  serialises its body when it is ≤64 KiB (`SESSION_TEXT_CAP`), restored dirty with cursor and file
  identity; beyond that the session records "dirty, unnamed body", the *quit* veto names the window and
  offers quit-any-way, and a restore that finds the oversize entry opens a clean window plus a
  notification — the user decides, both times, and neither path writes anything nobody was asked for.
  Launched-command windows (`app_id=None`) are run output, not state: they never enter the file at all.
- **Real-pty gate, re-run in P7:** 58 → 82 checks across the full sweep — the terminal window opens
  inside the desktop and really runs shell commands through the pty (`echo $((40+2))` answers 42 on
  screen), `ctrl+w` closes it and the child is gone (verified via `/proc`: no survivors, no zombies,
  harness fd counts flat 4→4 across both required `TERM`s); a full-screen client is bounded nonsense
  *as window content* — measured honestly: on this box htop paints cell diffs and vim its tilde
  screen rather than politely refusing, and in both cases the window chrome kept painting, the
  child died with `ctrl+w`, and the palette took keys again — a corner grip drag really changes the
  size the child sees (`stty size`: 6 46 → 12 54); workspace switching keeps a hidden session alive,
  a focused table no longer eats the chords, `q` saves, and the §11 kill -9 gate ran verbatim with a
  twist the wire itself dictated: the restored desktop reopens **on the workspace the kill happened
  on**, windows one pageup away. The wire run also caught three product bugs the headless suite
  structurally could not see (the invisible `Input`, the border-click focus drop, the cascade
  counter) — each is fixed and pinned by a named test. Terminal restored at every boundary, no
  truecolour escapes at the `TERM=xterm` floor, and nothing in this paragraph is believed that the
  harness does not show.

