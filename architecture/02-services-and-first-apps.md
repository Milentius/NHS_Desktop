# Desktop services and first apps (Phase P2)

> Verbatim split of `../architecture.md` — the original document, preserved unchanged and
> authoritative. This file copies: §5 "Desktop services", the §11 "P2" roadmap entry, and
> the §0 "P2 implementation addendum". Launching rules that later phases amended stay in §5
> here; see also `05-terminal-external-programs.md`.
> "§n" references point to numbered sections of the original; see `README.md` for the map.

## 5. Desktop services

One class per service, instantiated once when the desktop screen mounts (`WorkspaceScreen.__init__`, held
by it since P2 — a `Signal` needs a mounted DOMNode owner, §0 P1 addendum) and referenced from then on
through `DesktopContext` (§3). Each
declares whether it is safe to call from the UI thread.

| Service | Owns | Blocking policy | Notes |
|---|---|---|---|
| `config` | load/merge/save, change Signal | sync, tiny files | never in a worker |
| `logging` | rotating file sink, in-app ring buffer | sync write is fine; keep buffer capped | see §9 |
| `launcher` | spawn, track, signal, reap external processes | **async** subprocess only — *amended in P5:* the 5a interactive path is a synchronous `subprocess.run` inside an `App.suspend()` window, where the event loop is deliberately frozen (see §0 P5 addendum) | the only place argv is executed; batch captures, interactive hands over the real tty |
| `system` | cpu/mem/disk/uptime/hostname/os-release | **async worker**, cached snapshot — *amended in P2:* `/proc` reads measured at ≤0.15 ms each, so they run inline on the tick; only `shutil.disk_usage` (which can block on a dead mount) goes to a thread, with a timeout, on its own cadence. See §0 P2 addendum and `docs/psutil-memo.md` | `/proc/stat`, `/proc/meminfo`, `os.getloadavg()`, `shutil.disk_usage()` — all cheap enough for 2–3 s cadence without psutil |
| `files` | `scandir` (one-pass and resumable batched), stat, streaming read, the §9 boundary, the trash, and a `FileMonitor` on **one** directory | thread worker for scans; mutations are one syscall each and go through `asyncio.to_thread` anyway | bounds mandatory. *P4:* `DirectoryScan` is the resumable form (batched `next_batch`, capped keeps, count-only past the cap); `guard()`/`paths.confine` decide every change before it happens; `move_to_trash` is `os.rename` into `~/.local/share/nhsd/trash` and there is **no recursive delete anywhere** (§0 P4 addendum) |
| `notify` | queue, history, `App.notify` bridge, persistence of unread | sync, in-memory | see below |
| `session` | save/restore window set + app state | sync on exit **and on change (debounced)**, sync read + async restore on load | JSON in the state dir, `~/.local/state/nhsd` (§6). *P7:* atomic write via temp + `os.replace`, mode 0600, read-size cap, malformed ⇒ empty-session + warnings; a newer `version` is read best-effort with a warning — old nhsd must not brick a desktop the user already set up (§6's never-fail rule). No app-state object is ever validated by this service: `app_state` is an opaque dict its producer's `load_state` re-checks. |
| `theme` | build `Theme`s, apply, degrade by capability | sync | §6 |

**Notifications.** `notify.push(title, body, severity, source)` → `App.notify()` (Textual has a built-in
notifier and `Tooltip`/`HelpPanel`), plus an append to a bounded history the shell can show in a tray panel.
Severity maps to `App.notify`'s existing types. No DBus, no `notify-send` in v1 — over SSH there is no
display server to notify, and `notify-send` would silently fail. If real desktop notification delivery ever
matters, that is the trigger for a `dbus` dependency (§10).

**Process/application launching — the important part.** Two classes of external program, and conflating them
is where this architecture usually dies:

1. **Batch / capture** (`df -h`, `git status`, a build): run with `asyncio.create_subprocess_exec`, stream
   stdout/stderr into a `RichLog` with a line cap. Trivial, safe, ship this first.
2. **Interactive TUI** (`htop`, `vim`, `alsamixer`): needs a pty and an ANSI parser. Do not fake this early.
   Phase 5 has an explicit fork in the road:
   - *Cheap path:* `App.suspend()` → run the program on the real terminal → resume. Costs us: the desktop
     disappears for the duration, one program at a time. Verified `App.suspend`/`action_suspend_process`
     exist, and `Driver.can_suspend` tells us whether it is available. **Shipped in P5 (5a, 2026-10-05):**
     `apps/terminal` picks the program, `LauncherService.run_interactive` executes it inside the shell's
     `App.suspend()` window, refusals are results and never exceptions (§0 P5 addendum).
   - *Real path:* a `Terminal` widget: `pty.openpty()` + `loop.add_reader` on the master fd, a
     minimal VT100/xterm screen-model parser (rows, attrs, cursor, scroll region), `termios` raw mode,
     `TIOCSWINSZ` on resize. This is a multi-week sub-project; scope it as its own phase, not a detail.
   - tmux is installed and is worth naming precisely: it does **not** solve embedding. Its useful roles are
     (a) session survival across SSH disconnects (§7) and (b) a crude read-only pane view via polling
     `tmux capture-pane -p` for a "peek at a background session" feature. Do not plan the terminal app around
     tmux pane scraping; it is a detour that still requires an ANSI renderer.

**No service may construct a widget.** UI-observing-services subscribe to service Signals.

*Roadmap entry — original §11:*

**P2 — Services + first apps**
Objective: real data in windows, without ever blocking; and a *measured* psutil verdict.
Components: `services/system.py` (stdlib/`/proc` only), `launcher.py`, `notify.py`; `apps/about`,
`apps/system` (metrics + Sparkline); worker discipline; diff-before-signal.
Deps: none new. **psutil is deliberately not added here** (§10): implement the panel metrics from
`/proc/stat`, `/proc/meminfo`, `os.getloadavg()`, `shutil.disk_usage()`, `/proc/net/dev` first.
Gate: panel updates at configured cadence; a 10-second `sleep`-style subprocess in a window does not stall
the UI (assert by driving a timer concurrently in a test); no zombies after children exit (`waitpid` reaping
verified); notifications appear and are bounded in history; `p95` reaction-time check stays under
`SLOW_THRESHOLD` during a background scan; **plus a written `docs/psutil-memo.md`** listing each metric,
where it came from, its measured cost per read, and the verdict on whether psutil is warranted — no
dependency is added later on the strength of a guess, and the memo is the evidence the verdict was made.

> **P2 delivered 2026-10-04.** Every gate item above has a test; the memo exists and its verdict is
> *no psutil* (measured: the whole snapshot costs 501 µs median at a 3 s cadence, and psutil is not
> faster even at the per-process tables it was bought for — see `docs/psutil-memo.md` §2).
> Two scope corrections came out of building it, both deliberate:
> (a) `ctrl+o` and the P1 demo window are **gone**, replaced by the app keys `ctrl+a`/`ctrl+s`/`ctrl+f`
> and the run prompt `ctrl+r` (§14 amendment below);
> (b) `apps/files` and `services/files.py` arrived a phase early, because "real data in a window, without
> ever blocking" needs a directory to read, and the read-only listing is the smallest thing that proves the
> worker discipline §8 demands. P4 still owns navigation, actions, watching and trash. *(It shipped them
> all on 2026-10-05 — see the P4 note below and §0's P4 addendum. The read-only listing is still what is
> there, and `FilesView`'s API is a subset of what P4 built on.)*
> The command palette stays disabled: it is P3's registry surface, and P2's four app commands do not need it.

### P2 implementation addendum (verified in `.venv`, 2026-10-04)

The `docs/psutil-memo.md` verdict is §14 decision 6 closed: **psutil is not a dependency**, on measured
costs, not on preference. Facts this phase added:

- **`App.query_one()` searches the *base* screen, not the pushed modal.** `app.query_one(Input)` returns
  `NoMatches` while a `PromptScreen` is on top and the input exists; query `app.screen` (or the screen
  object you pushed). Three tests were wrong before any product code was.
- **A focused `Input` does absorb printables ahead of the app's priority `q`.** `widgets/dialog.py`
  asserted this from reading `_binding_chain`; it is now a regression test
  (`test_typing_q_in_the_prompt_writes_a_letter_and_does_not_quit`) — typing `quit` into the run prompt
  writes four letters and the desktop stays up.
- **`Rich.markup.escape()` escapes `[` only** (`[b]` → `\[b]`, the `]` is left alone), and
  `strip_control()` removes the `ESC` **byte**, leaving `[0m` behind as inert text. Assertions about
  sanitisation have to state that shape rather than assuming symmetric escaping.
- **§9 sanitisation is enforced at the source, not per view.** `Launch.command` and `Launch.error` strip
  control characters (argv *as executed* is never rewritten — `Launch.argv` stays verbatim), because
  that text reaches both the screen and the log file. `SystemService`'s hostname is stripped on
  construction for the same reason the panel strips its own.
- **A child SIGKILLed from `on_unmount` is reaped a moment later by asyncio's per-child watcher
  thread**, after the app's loop has already closed. A "no zombies" test that samples immediately reads
  a transient `Z` and fails; poll for the reap (bounded) instead. `pid_alive()` reports a zombie as
  dead, so the two checks are not redundant — both are needed.
- `textual.constants.SLOW_THRESHOLD` (**500 ms**) is used as the §8 p95 reaction-time gate so the
  assertion is made against the framework's own definition of a stalled UI. The measurement is paired
  with a control test that blocks the loop deliberately — a gate that cannot fail is not a gate.
- **`Pilot.press()` needs Textual's key names for punctuation.** Use `textual.keys._character_to_key`
  (`/` → `slash`, `.` → `full_stop`, ` ` → `space`); guessing them produces silent no-input tests.
- §2's tree listed `widgets/metric.py` and `widgets/process.py` differently than they turned out: the
  sparkline is a plain `Sparkline` inside `apps/system/view.py` (no reusable metric widget earned its
  keep yet, so `metric.py` was **not** created), and `widgets/process.py` holds the capture-path view.
- `services/files.py` shipped enumeration, stat classification and bounded streaming read only.
  **`FileMonitor` watching was still P4's** — it had no consumer until the file manager could act on a
  change, and §2 forbids a file a phase does not need. (Delivered in P4 as `DirectoryWatch`; §0 P4
  addendum records what measuring it turned up.)
- **Real-pty gate, re-run in P2** (the §7 "does the terminal still come back?" question, because P2 is
  the first phase that forks children): over a `pty.openpty()` session at 100×30 with `TERM=xterm`, the
  desktop painted, `ctrl+a` opened a window, `ctrl+r` + a typed argv ran a real `echo` whose stdout
  appeared in the window with `exit 0`, the desktop survived it and kept taking keys, a `sleep 120`
  child was gone after `q` (checked by pid recorded *before* exit — after the parent dies its children
  reparent to init, so "no children of that pid" would pass on an orphan), exit code 0, no zombies, and
  the slave termios returned to its pre-session baseline. Mid-session raw mode was confirmed first, so
  the restore assertion is not vacuous. SIGHUP took the same path, and a real SGR mouse drag left the
  terminal clean.

