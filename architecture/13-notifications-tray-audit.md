# P13 — Notification tray & capabilities/audit closeout *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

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
