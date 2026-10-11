# P13 — Notification tray & capabilities/audit closeout *(delivered)*

> **Status: delivered (2026-10-10).** Was "proposed (2026-10-08)" — the phase plan below is kept
> as written (§11/§0 discipline), with the delivered note and the implementation addendum
> appended. Verification (2026-10-10): the headless suite is green at **1081 tests**
> (working-tree baseline at phase start: 1032); each acceptance item has named tests (`tests/test_notify.py` unread/clear
> semantics, `tests/test_tray.py` tray/modal/signal-route/floors/timer guard, `tests/test_apps.py`
> the audit + capability rows, `tests/test_ssh_caps.py`/`tests/test_cli.py` the one-source colour
> tier); the real-PTY spot-run drove `ctrl+r` → `false` on a live terminal and watched the taskbar
> chip go `△ 0` → `▲ 1`, then `ctrl+b`/`a`/`esc`/`q` — 12/12 checks, clean exit, termios restored.
> Dependencies unchanged (`textual==8.2.8`, `rich==15.0.0`); the CLI remains exactly four flags.
> DBus/notification-daemon integration, toasts/animations and any tray-icon protocol **stay
> parked** — this phase completed the *in-app* path, which is exactly what §5 said would make the
> daemon trigger unlikely to fire.

**Provenance:** §11 P8 item "`notify` history tray"; §5 "an append to a bounded history **the
shell can show in a tray panel**" (the queue/history shipped in P2; the tray UI is the unbuilt
half); §9 "Auditability: an `about → capabilities & security` panel listing **what the desktop can
touch** (config paths, watched dirs, running children)" — `apps/about` ships config paths and
children today, **watched dirs** are not listed; §7 "surface the result in a `capabilities`
debug command so that 'the UI looks wrong over ssh' is answerable from inside the app".

## Objective

Close the observability gaps the finished desktop still has: the user can see notifications
without re-reading logs, and can answer "what is this thing touching / what does it think my
terminal can do" from inside the UI.

## Scope

- **Tray**: panel/taskbar affordance showing unread count; a keyboard-openable history view
  (list of bounded `NotifyService` history, severity visible, clear/mark-read). Mouse path
  optional per §7's "mouse stays optional" rule — every tray function has a key/palette route.
- **Audit closeout**: about-panel gains the watched-directory readout (from `DirectoryWatch`
  state, §9's missing row).
- **Capabilities readout**: live detected colour tier, mouse capability, synchronized-output
  support, `TERM`/`COLORTERM` as seen — the §7 debug answer, delivered as an about-panel section
  (the CLI stays exactly four flags, §14 decision 1: this is *in-app*, not a new flag).
- Boot/restore notifications (P7's saved unread surfacing) integrate into the tray, not beside it.

## Components / files likely involved

`shell/panel.py` or `shell/taskbar.py` (affordance), a ModalScreen or screen in `shell/` /
`widgets/` (history view — reuse the `widgets/dialog.py` family), `apps/about/view.py` (audit +
capabilities rows), `services/notify.py` (read/unread state only if needed; no new framework),
`tests/`.

## Prerequisites

P2 (`02-services-and-first-apps.md`: notify history), P4 (watched dir exists), P6 (capability
detection in `services/theme.py`), P7 (boot notifications). All shipped.

## Explicit non-goals

- No DBus / notification-daemon integration — §5 says it plainly: over SSH there is no display
  server to notify; §13/§10 keep `dbus-next` as a trigger, not a default. This phase makes the
  *in-app* path good enough that the trigger may never fire. Stays parked, explicitly.
- No notification *persistence* redesign (P7's session handling stands). No toasts/animations
  (post-stability cosmetic, §13). No tray icon protocol.

## Acceptance gate

1. Headless: unread count tracks `NotifyService.push`/history bounds; a pushed notification with
  history closed repaints the tray through the existing signal route (diff-before-signal: no
  second poll loop); clear/read semantics are unit-tested.
2. Keyboard-opened history shows bounded entries, severities, and the P7 boot-restored ones; the
  view is a `ModalScreen` per §4 ("true overlays"), so window focus rules still apply.
3. About panel lists the watched dir while Files is open, and the capabilities section reports
  the same colour tier `--version` prints (one source of truth).
4. pty spot-run: a launched command failure → tray count grows; terminal-clean regressions green;
  dependencies unchanged.

## Testing / validation expectations

Standard `run_test` floor pairs (80×24 / 79×23) plus one pty check block; no timing gates needed
beyond "no new interval" (assert the tray adds no `set_interval` beyond existing panel tick —
§8's batch rule).

## Read before implementing

`02-services-and-first-apps.md` (§5 notify + P2 addendum), `07-lifecycle-workspaces-session-terminal.md`
(§7 capabilities, P7 boot notifications), `01-window-manager.md` (§4 modal rules), `security.md`
(§9 auditability row), `performance.md` (§8: one tick drives the panel).

## Relationship to other phases

Independent; the natural *first* cheap win alongside P8. Later phases (P15 search, P17 apt app)
reuse the tray for their failure surfacing rather than inventing channels.

## P13 implementation addendum (verified in `.venv` against real input, 2026-10-10)

Facts P13 measured — headless against textual 8.2.8, against a real pty, and against the real
terminal's terminfo. Each changed how a part of the phase was built.

- **Read state belongs to the service, and it is ids-in-a-set, not flags-on-records.** The tray
  chip and the history modal count the same notifications; a second tally in either view goes
  stale the moment the other acts, so `NotifyService` owns `_unread: set[int]` alongside the
  bounded deque. The frozen `Notification` record did not grow a `read` field — the id is stable
  and the set is the state. Eviction and the set are joined at the hip: the ring's overflow
  branch discards the evicted id, so `unread_count` can never advertise an entry the history no
  longer holds (measured with limit 5, eight pushes). `clear()` keeps its pre-P13 promise (drop
  what is held) and additionally drops the flags; `_next_id` never rewinds, so the push *after*
  a clear is a fresh entry with a fresh flag — clearing cannot swallow the future.
- **One signal, two payload shapes, no second route.** `notifications_changed` now publishes
  `Notification | None`: a push carries the note (toast + tray + any open view), a state-only
  change (mark-read, clear) carries `None` — the shell bridge syncs the tray and toasts nothing,
  because "three notifications became read" is not a notification. Diff-before-signal extended
  to the new verbs: marking when nothing is unread, or clearing an empty history, publishes
  nothing at all (pinned by tests that watch the delivery list, not the counters).
- **The tray repaints through the subscription the shell already had — the tick never explains
  it.** `WorkspaceScreen._bridge_notification` (P2's §5 bridge, mounted in `on_mount`) is the
  tray's *only* update input; it now calls `_sync_tray()` on every delivery. The regression test
  pins `workspace.ticks` unchanged across a push, so a future "fix" that moved the tray onto the
  clock tick would fail rather than work by accident. `test_architecture` adds the static half:
  `TrayButton`, `NotificationHistoryScreen` and `NotifyService` contain zero `set_interval`
  calls, and `workspace.py` still holds exactly the two shipped intervals (`nhsd-clock`,
  `nhsd-system`). The taskbar chip itself diffs before it writes — the same §8 byte discipline
  the panel uses.
- **`ModalScreen` family conventions, re-confirmed on 8.2.8.** The history view follows
  `KeyHelpScreen`: `esc` closes, the app's priority `q` still quits over the top of it, and a
  second `ctrl+b` is guarded rather than stacked (the screen-count assertion in the test proves
  one modal, not two). `ctrl+b` is collision-free — measured against the binding tables of
  `Input`, `TextArea`, `ListView` and the base `Screen` (none takes it), the same ask-what-does-
  the-child-bind discipline §0 P6/P7 established. Inside the modal `ListView` owns up/down/enter;
  `a`/`c` belong to the screen and reach it because nothing between the focus and the screen
  binds letters.
- **`ListView` highlights nothing until a cursor action lands — the modal sets `index` itself.**
  8.2.8 seeds `initial_index` only in `_on_mount`, and the rows are extended *after* that; an
  opened tray with `index is None` turned every `enter` into a no-op. `_rebuild` now lands the
  cursor (kept across live pushes, otherwise on the newest row) through the public reactive,
  which `validate_index` clamps. `extend`/`clear` attach children synchronously, so the
  assignment is meaningful in the same turn.
- **Rich 15's `escape()` has a hole the audit rows fell into: `[<`.** The tag regex only escapes
  `[` followed by `[a-z#/@]`, but Textual's markup parser *opens* tags more greedily — the
  `kmous` value `\E[<` printed raw into the about panel and raised
  `MarkupError: closing tag '[/dim]' does not match any open tag` on the first real desktop
  render (a headless-only `build_report` string test could not have caught it; the mounted
  desktop test did). The view now renders untrusted audit fields through `safe_markup`:
  `strip_control` first (§9), then escape **every** `[`. §9's "sanitise at the source" rule still
  holds for text sources that strip (the launcher); a filename has no such source — `DirectoryWatch`
  reports raw paths — so the audit row is where its turn comes.
- **One colour-tier source of truth finally exists, and the CLI gate stayed intact.**
  `__main__.detected_colour_system()` now returns `detect_capability().value` from
  `services/theme.py` — the same call the theme downgrade and the About panel use. To keep
  `--version` free of Textual (`test_cli.test_version_does_not_import_textual`, the P0 gate),
  `services/theme.py` moved its two `textual.color`/`textual.theme` imports *inside* the two
  functions that build `Theme`s; the capability half of the module is stdlib + Rich only
  (re-asserted: a fresh interpreter prints zero `textual.*` modules after `main(['--version'])`).
  The CLI's printed value changes in one respect, deliberately: where it used to print Rich's
  raw name (`256`) or `none` on a pipe, it prints the tier (`eight_bit`, `standard`,
  `truecolor`, `none`) — the same word the About panel and the theme downgrade use, on the same
  environment, always. The flags themselves are unchanged (§14 decision 1).
- **The mouse answer is terminfo, not vibes — and ncurses state is a trap.** stdlib `curses`
  answers §7's `kmous` question without spawning `infocmp` (argv executes nowhere outside the
  launcher, §5). Measured: `setupterm(term, fd)` honours the explicit `term` **only until the
  first successful init** — later calls with unknown names silently retain the previous state,
  which is how a per-render probe could *lie*. The read therefore happens once per process,
  memoised on the `TERM` value the environment carries (the environment of a running desktop
  never changes; tests patch `TERM` before the first read or assert the deterministic paths:
  unset → `none (TERM=unset)`, `dumb` → `none (TERM=dumb)`).
- **Synchronized output is reported in three honest states.** Textual keeps the DEC 2026 answer
  in `App._sync_available` (private, no public accessor in 8.2.8 — read with the same `getattr`
  discipline §0 P5/P7 used for `_driver`): `supported (DEC 2026 answered)`, `not negotiated
  (headless driver)` — the driver *class name* is the detection — and `not confirmed (no DEC
  2026 answer yet)` on a live driver whose query has not been answered. There is no fourth
  state, and none is guessed.
- **The watched-dir row rides two generic duck hooks, the §3 protocol family's third members.**
  `watched_directories()` (Files, answered from `DirectoryWatch.watched`, which is itself
  `FileMonitor._paths` — the set handed to the thing that stats) and `child_environment()`
  (Terminal, computed from the view's own mode + tier, and it says `TERM=dumb` for the line face
  because that is what the spawn actually hands the child — `child_terminal` is a screen-mode
  answer only; the first draft got this wrong and the named test pins the fix). About walks
  `WindowManager.records` and asks every body, exactly like `save_state`/`close_requested`; the
  shell and the about app still name no application (the layering guard passes unchanged). The
  row repaints on signals that already fire (`windows_changed`, plus the child/system signals
  About already subscribed to) — no new watcher, timer or copy; the recorded limit is that a
  Files *navigation* without a window event lands on the next repaint, not the instant.
- **P7 boot notifications needed zero integration work — and that is the finding.** The session
  restore warnings were already pushes into the one service; the tray simply counts them, and
  the modal lists them (`invalid JSON …` in history, `▲ n` on the chip, proven against a torn
  session file). No parallel history, no boot-specific UI; §5's single channel is why closing
  this gap cost nothing here.
- **The about audit says what it is *not*.** A footer line states the list is the desktop's own
  read-out, not an OS security boundary — the panel shows what `nhsd` can touch while running,
  which is a narrower claim than §9's trust model, and the difference is spelled out on screen
  rather than left to the reader.
- **Real-PTY spot run (12 checks, `ctrl+b` era):** `nhsd` over `pty.openpty()` at 100×30 with
  `TERM=xterm` and a throwaway `$HOME`; `ctrl+r` + typed `false` + enter ran the launcher's real
  argv path, the child exited 1, and the taskbar chip went `△ 0` → `▲ 1` on the painted screen
  *without the modal being opened* — the §5 bridge and the signal route over a real wire.
  `ctrl+b` opened the modal showing the failure with `warning` as a word; `a` returned the chip
  to `△ 0` while the history row stayed (read ≠ cleared); `esc` then `q` ended the desktop with
  rc 0, ISIG restored on the pair, and no surviving process group. Two harness facts: reading
  the *master* fd for assertions is mandatory (the app's differential repaint makes the byte
  stream meaningless — the check drives the output through `nhsd.term`'s own model to read the
  grid), and a **non-throwaway `$HOME` broke the first run**: the real user session restored a
  real Terminal window that legitimately owned the keystrokes. The desktop behaving correctly
  was the test's bug — recorded so the next wire check isolates `$HOME` from the start.
- **Suite floor pairs:** the tray modal opens, lists and closes at exactly 80×24 (box lays out,
  `esc` returns the screen), and below the floor (79×23) `ctrl+b` is a dead key the way every
  other desktop chord is — `TooSmallScreen` stays up and no modal is pushed (§4: nothing that
  owns a surface mounts there). `test_architecture`'s documented-keys guard picks up `ctrl+b`
  with no edit: `widgets/keyhelp.py` names it, the binding exists, both now fail together if
  either drifts.
- **Deliberate omissions, as shipped:** the palette still lists the registry's apps and nothing
  else (`test_the_registry_is_the_only_provider` and the option-count tests pass unchanged) —
  §14 P3's boundary beat the convenience, and the tray's keyboard door plus the taskbar click
  cover the "and/or"; there is no unread badge on the panel (the chip is in the taskbar, where
  clickable affordances live); `c` clears without a confirm because the thing it discards is
  the desktop's own log, not the user's files, and a confirm for that would train the reflex
  §9 warns about; and there is no per-app filter, grouping or archive — the history is bounded
  and small on purpose (§5), and inventing navigation for ≤100 rows is the second framework §13
  refuses.
