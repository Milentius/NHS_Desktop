# Terminal / external programs (Phase P5)

> Verbatim split of `../architecture.md` — the original document, preserved unchanged and
> authoritative. This file copies: the §11 "P5" roadmap entry and the §0 "P5 implementation
> addendum". The service-side launching architecture is §5 of
> `02-services-and-first-apps.md`; the 5b-lite outcome is recorded in
> `07-lifecycle-workspaces-session-terminal.md`.
> "§n" references point to numbered sections of the original; see `README.md` for the map.

*Roadmap entry — original §11:*

**P5 — Terminal / external programs**
Objective: run `htop`/`vim`/a shell without losing the desktop.
Components: `apps/terminal`. **Decision point inside the phase:** 5a = `App.suspend()`-based launch
(one-at-a-time, honest, ships in a day); 5b = pty + ANSI screen model widget. Ship 5a first; do 5b only
after P6, and as its own multi-session project with a documented VT100 subset.
Deps: none new (`pty`, `termios`, `fcntl`, `struct`).
Gate: 5a: program runs, desktop restores terminal state cleanly on resume, resize during run doesn't
corrupt on return, SIGHUP during run leaves the session file valid. 5b later: xterm-ops test suite subset
passes; `vim` usable; `TIOCSWINSZ` on Resize.

> **P5 delivered 2026-10-05 — 5a only, exactly as the decision point prescribed.** Shipped: `apps/terminal`
> (a picker window — shell / htop / vim, missing programs disabled — whose note line states plainly that
> the desktop pauses and the program takes the real tty), `LauncherService.run_interactive` (the only
> synchronous `subprocess.run` in the codebase, executed inside the shell's `_terminal_handoff` gate —
> argv still executes nowhere else), and `InteractiveRun` results: every outcome, including refusals,
> is data. The service owns state and the guard; the view owns widgets; nothing in `services/` imports
> the UI. `Driver.can_suspend` is checked before `App.suspend()` is entered — headless/web drivers are
> refused honestly, which also makes the refusal deterministic under `run_test`.
> Gate evidence (real pty, checks 35–44 of the harness): the shell really runs (a bash child of the
> desktop pid is in the process table and the pty echoes input), `exit` returns a repainted, key-taking desktop; htop takes the tty (canonical mode off
> while it runs is measured on the slave, not assumed); a real `TIOCSWINSZ` mid-run resumes coherently at
> the new size; two cycles leak no fds or threads; SIGHUP during a run is deferred while the child owns
> the terminal and then exits code 0 with the terminal restored; no zombies at any boundary. The gate's
> "session file valid" clause is **N/A until P7** — session persistence does not exist yet, so there is
> no file to leave invalid; the deferral behaviour that replaces it is what was asserted. Suite: **629 →
> 649 tests** (`tests/test_terminal.py`, 20: suspend/resume window bookkeeping, exit codes, not-found
> refused before hand-off, busy guard, Ctrl-C/OSError/exception-inside-window all resume, gate refusals as
> results, reaping and no-zombie, batch-path isolation, headless `can_suspend` refusal through the real
> wiring, the picker UI incl. disabled-skip, and a handoff whose `__enter__`/`__exit__` fails).
> Dependencies unchanged: `textual==8.2.8`, `rich==15.0.0`.
> **Deliberately not shipped, still §11's words:** 5b — pty, VT100/xterm screen model, `TIOCSWINSZ` on a
> `Terminal` widget — remains after P6 as its own multi-session project; no emulator, no parser, no tmux
> pane scraping was written. Known limits of 5a: one program at a time, the desktop disappears for the
> duration, Ctrl-C can reach both child and desktop (interrupted-and-resumed is the tested outcome), and
> Ctrl-Z inside a program can stop the desktop too — `fg` brings it back; both are properties of the
> cheap path, not regressions.

### P5 implementation addendum (verified in `.venv` against real input, 2026-10-05)

Facts P5 (5a) measured against textual 8.2.8 in the project `.venv`, or on a real pty. The phase's
central object is `App.suspend()`; several of its properties were assumed in §5 and are now settled.

- **`App.suspend()` is a synchronous context manager, and its resume path has no `finally`.** Measured
  in `app.py` 8.2.8: `stop_application_mode()` runs, the child body runs inside `yield`, and
  `resume_application_mode()` + `refresh(layout=True)` execute *only if the body exits without an
  exception*. An escaping `KeyboardInterrupt` — which is exactly what ^C becomes in the suspend window
  (next bullet) — would leave the desktop suspended with no way back. `LauncherService.run_interactive`
  therefore catches `KeyboardInterrupt`, `OSError`, and any other escape *inside* the `with` and turns
  every outcome into an `InteractiveRun` result; a test
  (`test_internal_failure_never_escapes_the_suspend_window`) pins the rule.
- **Termios inside the suspend window is the *user's* cooked mode, and the child shares our process
  group.** App mode clears `ECHO|ICANON|IEXTEN|ISIG` (`LinuxDriver._patch_lflag`); `stop_application_mode`
  restores the saved attrs, so `ISIG` is live again while the program runs — Ctrl-C sends SIGINT to the
  foreground process group, which **contains nhsd itself**, because 5a deliberately runs the child as our
  direct inherited-stdio child (no `setpgroup`, no new session: the program must own *our* tty). The
  interrupted-with-state result and the clean resume are the correct, tested behaviour for that; a
  program that puts the tty in raw mode takes ^C for itself instead, which is equally honest. Ctrl-Z is
  the known sharp edge (§11 P5 known limits).
- **`Driver.can_suspend` is per-driver, and the check must precede `suspend()`.** `BaseDriver` answers
  False (so `HeadlessDriver`, i.e. every `run_test`, and the web driver cannot suspend), `LinuxDriver`
  True. `App.suspend` *raises* `SuspendNotSupported` when the driver cannot suspend, and — measured —
  silently no-ops when `_driver is None`: a plain `with app.suspend():` would then run the child **on
  top of an application-mode terminal**, which is exactly the corruption §5's launcher exists to prevent.
  The shell's gate `_terminal_handoff` therefore checks `driver is None or not driver.can_suspend` and
  raises the service's own `HandoffUnavailable` — the service imports no `textual.app` (§2), so the
  refusal crosses that boundary as an exception *type owned by the service*. 8.2.8 exposes no public
  accessor for the driver; `_driver` is the only way, and it is read at exactly one place.
- **Resize during a run is coherent by construction, not by luck.** The SIGWINCH handler is reset to
  `SIG_DFL` in `disable_input`, so while the child runs the kernel signals *it*, and the child's own
  `TIOCGWINSZ` reads the live size (htop repaints). `start_application_mode` on resume posts a `Resize`
  from `shutil.get_terminal_size()` *before* repainting — so the desktop adopts the size the user
  resized to, and §4's clamping runs. Verified on the pty: resize mid-run, resume at the new size with
  the window intact and the palette opening, grow back, quit 0.
- **The frozen loop defers our own signal handlers.** SIGHUP/SIGTERM are attached via
  `loop.add_signal_handler`, which needs the loop — and the loop is stopped for the duration. Measured:
  SIGHUP while htop runs leaves the desktop alive (nothing can run), and the exit path fires the moment
  the child ends — clean exit, terminal restored. This is also why no child can be "stopped from the
  UI" mid-run: the UI is not running. One program at a time is not only a policy; during the window it
  is a physical property of 5a.
- **Reaping is structural on this path.** `subprocess.run` `wait`s before returning, so the
  `InteractiveRun` object only exists once the child is gone: a zombie cannot be represented. No pipes
  are opened, so there is nothing to pump, cap, or leak — the program's screen *is* the terminal
  (§5's capture-path line rules stay batch-only). The pty run confirmed the cycle's cleanliness across
  two full suspend cycles (no fd or thread growth).
- **`shutil.which` refuses directories** — 3.13's `_access_check` tests `not os.path.isdir` — so "run a
  directory" is a *command-not-found* refusal before the terminal is handed over. The `which` pre-check
  exists precisely for that: `subprocess.run` would fail too, but only after the desktop had blinked
  out, which looks like a crash.
- **Textual widget trivia for the picker UI:** 8.2.8's `ListView` takes `*ListItem` children (not
  `Option`s — those exist only for the palette's private `OptionList`); `ListItem(disabled=True)` is
  skipped by the cursor, verified; `Widget.focus()` is sync, not awaitable; and `Pilot` has
  `wait_for_animation` but no `wait_for_exiting`.
- **The P4 clipping lesson fired again, and PS1 is box-owned.** The first pty run of the picker drew
  only two of its three program rows: the explanatory note was a wrapped `height: auto` Static, which
  pushed the list and status off the 48×12 default frame — every widget in `TerminalView` is now
  `height: 1` or `1fr`, so note(1)+rows(3)+status(1) also fit the 32×8 minimum. And the run's shell
  check asserted the default `bash-5` prompt: Debian's `/etc/bash.bashrc` rewrites `PS1` even under a
  throwaway `$HOME`, so what is *universal* about a shell on a pty is the line discipline's echo and
  the child pid in the process table, not prompt text — the harness asserts those instead.
- **The decision itself, recorded as §11 asked:** 5a ships, 5b does not. No pty emulator, no VT100
  parser, no tmux-pane scraping was written, and none is pretended at: the terminal app is a picker
  whose window says so in its own note line. §11's "real path" stays scheduled after P6 as its own
  multi-session project; §13's "do not plan the terminal app around tmux" stands.

