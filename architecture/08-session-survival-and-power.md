# P8 — Session survival & power *(delivered 2026-10-08)*
> **Status: delivered (2026-10-08).** The plan below is unchanged; per its own header note the
> delivered-note and the implementation addendum are appended at the foot of this file, which now
> reads as a record like `00`–`07`. It was originally one of the smaller phases the roadmap P8+
> reorganisation split out of the old §11 "P8 — Post-core" bullet (mapping in
> `development-notes.md`); `§n` references point to the original document, kept outside the repo at
> `~/projects/architecture.md`; see `README.md`.

**Provenance:** original §7 disconnect/reconnect mitigations 1–2 (tmux launch wrapper, `ServerAliveInterval`
client guidance), §7 "power actions that need privilege degrade to printing the command (post-P7, §13)",
§11 P8-era items and §13 "power management".

## Objective

Make the desktop safe to live with as the thing you run when you SSH in: a dropped link resumes
instead of killing the session, and the user can stop/restart the machine from the UI without
`nhsd` ever owning authentication or elevation.

## Scope

- A launch wrapper (e.g. `nhsd-tmux`) implementing §7 mitigation 1 exactly as written:
  `exec tmux new-session -A -s nhsd -- nhsd` *when tmux exists and we are not already inside tmux*.
  The README already documents the manual command (verify, don't rewrite); the wrapper delivers it.
- **"Restart desktop"** — §7 asks for it explicitly and it is confirmed unshipped (verified in the
  2026-10-08 reorganisation: the settings app only *tags* restart-required keys; no restart action
  exists): "separate 'restart desktop' so a user can recover a wedged UI without killing the SSH
  session". Mechanism decided in-phase — the honest candidates are the tmux respawn path this
  phase introduces, or exit + `nhsd` re-exec after the standard P7 save. One session save, the
  existing single quit path, a boot back into the restored desktop.
- In-desktop power actions: **shutdown / reboot / suspend** via `loginctl` / `systemctl` built as
  **argv lists** through `LauncherService` (§9: never `shell=True`, never string-interpolated).
- The confirmation dialog **names the machine** (§7's explicit requirement) before anything is sent.
- polkit denial path: print the exact command for the user to run themselves (§9 "permission denied,
  run this yourself"), notification + optional copy via the P9 clipboard seam when it exists — never
  a crash, never a retry loop, never elevation.

## Components / files likely involved

`bin/` or a `[project.scripts]`-adjacent launch wrapper (location decided during the phase; §2's
rule "files created when a phase needs them"), `services/launcher.py` (argv building only),
`widgets/dialog.py` (reuse `ConfirmScreen`), `shell/` surface for the action (palette-free: an
`about`-panel row or taskbar affordance — smallest thing that is discoverable), `tests/`.

## Prerequisites

P0–P7 complete (`07-lifecycle-workspaces-session-terminal.md`, `02-services-and-first-apps.md`).

## Explicit non-goals

- No login/auth/lock-screen work (§14 decision 4 — "Logout" keeps meaning *exit `nhsd`*).
- No systemd unit installation, no cron, no modifying the user's tmux config.
- No `sudo`, no password prompts (§9). No auto-reconnect logic in `nhsd` itself.

## Acceptance gate

1. Headless: argv construction tests for each action (exact `loginctl`/`systemctl` lists); the
   confirmation text contains the hostname; denied/failed execution surfaces the printed command
   as a notification and the desktop stays up and key-taking.
2. Real pty: under the wrapper, `tmux detach` → re-attach restores the running desktop; starting
   the wrapper *inside* tmux does not nest sessions; `ServerAlive` advice verified present in README.
   The restart action saves the session, comes back into the restored desktop, and (under tmux)
   never kills the surrounding shell/SSH session — §7's stated purpose, tested.
3. Cross-phase question: terminal restored clean at every boundary; no new dependencies; all
   `run_test` floor cases (`(80, 24)` / `(79, 23)`) still pass.

## Testing / validation expectations

unittest via the existing pty harness (`tests/helpers.py`); power actions tested against faked
`loginctl` (scripted PATH) *and* once for real against `systemctl --status`-style read-only probes
where reversible. A refusal path that cannot fail is not a gate — force the refusal in tests.

## Read before implementing

`07-lifecycle-workspaces-session-terminal.md` (§7 + P7), `02-services-and-first-apps.md` (§5),
`security.md` (§9), `development-notes.md`, `decisions.md` (login scope).

## Relationship to other phases

Standalone; first because it is small, user-facing, and unblocks daily-driver use. P9 (clipboard)
gives the "print the command" path a copy affordance later; nothing blocks on that.

> **P8 delivered 2026-10-08.** The acceptance gate ran in all three parts, and the phase's own
> question — "does the terminal still come back clean?" — was asked at every new boundary. What
> shipped: `nhsd/tmux_wrapper.py` behind a second declared script entry (`nhsd-tmux`; the
> architecture test now pins the two-door set) — §7 mitigation 1 verbatim as argv, wrapping only
> when tmux exists and `TMUX` is unset, the pane command being `sys.executable -m nhsd` because
> §14's consequence 9 outranks PATH inside a tmux server, every failure mode degrading to a plain
> nhsd run rather than an error (§6); "restart desktop" as exactly one new mechanism —
> `NhsdApp.restart_requested` — on top of the existing single quit path (veto included, and a
> "stay" answer *unarms* the restart), `__main__` re-execing `python -m nhsd` with the original
> argv after the clean exit: fresh interpreter, same tty, session file as the handoff, the
> surrounding shell/SSH/tmux session untouched; `loginctl suspend` / `systemctl reboot` /
> `systemctl poweroff` as argv data in `launcher.POWER_ACTIONS`, executed only by the launcher,
> confirmed by a dialog naming the machine, refusals printed as the exact command in a
> notification with the desktop staying up and taking keys — never a retry, elevation or
> password (§9), the copy affordance left as P9's named seam; and one surface for all of it:
> `ctrl+delete` (measured: `\x1b[3;5~`, bound by nothing in 8.2.8, delivered by the classic wire
> and by headless `pilot.press`) plus the taskbar's `⏻ session` button — palette-free as the
> scope required, documented in `?` and the README, which gained the "Surviving a dropped
> session" section §0's P7 addendum had been pointing at. Deliberate limits, §0's measurements
> behind each: the wrapper does not create, configure or touch tmux beyond `-A -s nhsd` (a
> re-attach ignores newly typed flags because the running desktop owns them — tmux's honest
> semantic); restart assumes `-m nhsd` stays importable from the launch environment (both
> documented doors satisfy that); a killed *client* under tmux is the one §7 case with no
> in-process answer, and it is the wrapper that answers it, not nhsd code. Suite: **779 → 816
> tests**; real-pty harness: **82 → 92 whole-run checks** (P8 section, numbered 77–84, at the
> `TERM=xterm` floor; the P7 sections re-ran green at both required `TERM`s) —
> detach/reattach found the same pane pid painting, the restart inside a
> live session wrote a second debug boot marker into the cache log and the tmux session
> survived it, a SIGKILLed client left the desktop waiting for the next attach, no nesting
> appeared inside a pane, every boundary restored the terminal and no zombies remained.

### P8 implementation addendum (verified in `.venv` against real input, 2026-10-08)

Facts this phase measured — headless against textual 8.2.8, against real child processes, and
against a real tmux server in an isolated socket directory. Each changed how the phase was built.

* **Detach is not death; `execv` is not a new process.** A detached tmux client exits 0 and
  restores the tty it was handed, while the pane process goes on running — and the next `-A`
  re-attach paints the *same pid* with the live desktop, no session file involved. That same
  continuity is what `os.execv` keeps: the restart replaces the image but not the process, so
  "same pane pid" cannot prove a reboot happened. The proof the harness uses instead is the
  debug boot marker in the cache log — `main()` ran exactly twice. Assertions about restart
  had to be designed around identity the way *this* mechanism defines it.
* **glibc keeps searching PATH past a file it cannot execute.** Measured: a chmod-644
  `loginctl` first on PATH did *not* shadow the real `/usr/bin/loginctl` — exec skipped the
  unexecutable candidate and ran the system one. Forced-refusal tests therefore use a scripted
  binary that exists and *exits 1* (the polkit-shaped answer), and the command-not-found branch
  uses a PATH where nothing is findable at all. "A refusal path that cannot fail is not a gate"
  turned out to bind the fixture's shape, not just the assertion.
* **The tmux server owns the pane's environment, so the wrapper must not delegate discovery.**
  The pane runs whatever the *server* inherited when it was created; a `tmux ... -- nhsd`
  relies on a PATH the wrapper does not control. The delivered shape passes
  `sys.executable -m nhsd` after `--` — §14's consequence 9 ("the two doors must not disagree
  about which interpreter runs") in its logical place. tmux inside a pane needs no special
  casing beyond the `TMUX` check: it is set for every pane child, so nesting is declined
  before `which` is ever asked.
* **`ctrl+delete` is free at both layers.** 8.2.8's `_ansi_sequences.py` maps `\x1b[3;5~` to
  `Keys.ControlDelete` (the xterm/gnome encoding, the same classic-wire family as P7's
  workspace pair — verified through the harness and headless), and no focusable widget in
  Textual or nhsd binds it: TextArea has `delete,ctrl+d`, Input has neither, and the DataTable
  that ate the workspace chords (§0 P7) is not interested in this one. The chord therefore
  lives as a plain screen binding — no `priority` needed, and none invented — and the §0 P6/P7
  "works whatever is focused" rule is tested against all three focus sinks.
* **Chained dialogs are the 8.2.8 behaviour the menu leans on.** A dismiss callback runs
  *inside* `Screen.dismiss` before the pop completes — a `push_screen` from that callback
  therefore could have popped the wrong screen — but measured on a throwaway app (and already
  load-bearing since P6's Save-As-from-the-choice-dialog path), the stack settles with the new
  modal active and its own callback intact. Choice → Confirm chains on that measurement, and
  the restart's "stay" unarm rides the same dismiss-callback shape as `_quit_now` does (§0 P7:
  callbacks are called, never awaited).
* **The palette is provider-fed; screen bindings never leak into it.** Measured by opening it
  with every binding in place: 8.2.8 lists exactly the registry's entries. "Palette-free"
  therefore describes the affordance *choice* (the menu is key + taskbar, per this file's
  scope), not a suppression mechanism the phase had to build.
* **A tmux pane is not a controlling-terminal story either way.** The desktop painted and took
  keys inside a pane whatever `default-terminal` the user's tmux announces — the 8-colour floor
  path (§6 downgrade) is a *theme* question and already held at `TERM=xterm`; the wrapper
  deliberately sets no tmux options (§ scope: never modify the user's tmux config), so pane
  colour is the user's server's answer, surfaced by the panel's terminal-identity field (§7).
* **A desktop torn at the wrong moment can orphan into a signal-ignoring spin — measured, and
  the harness race that manufactures it is now closed.** Killing a tmux session while its pane's
  app is still mid-exit (the screen had already returned to the prompt, the process had not yet
  finished) left orphans on a destroyed pts in hot `R` state, ignoring `SIGTERM`, collectable only
  by `SIGKILL`. The user-facing flows do not reach that window — `q` ends the app before the pane
  closes, and a dropped link keeps the server's master alive — but the harness *can* manufacture
  it, so b7 now polls the app's pid to actual disappearance before `kill-session`, and the final
  sweep waits on `/proc` entries (`alive()` reads a zombie as dead; the reap-lag is not a leak).
  Whether a mid-shutdown orphan deserves a belt-and-braces fix inside nhsd is P23's audit question;
  P8 records the measurement rather than papering over it.
* **The restart save is the same write, not a new one.** `q`, the veto's "yes", signals, the
  debounced autosave and now the restart decision all reach the identical atomic writer; the
  real run read the resulting `session.json` back out of a throwaway state root and found the
  windows it had just been shown. One shutdown path, one file discipline (§5, §6), unchanged
  by this phase — which is what makes the P7 note above still authoritative rather than
  historical.
