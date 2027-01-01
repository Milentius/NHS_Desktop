# Future improvements — the post-release successor to the postponed list

> **New 2026-12-03; not a split of the original document** (same standing as `versioning.md`:
> new content, indexed in `README.md`, numbered records `00`–`23` untouched). The original
> §13 "deliberately postponed" list stays verbatim and untouched in `future-expansion.md` —
> the mirror rule applies there; **this file references it and never edits it**. This file is
> its *post-release* successor: the owner-discussed items of 2026-12-03, captured while they
> were still in the conversation, following the dated-record convention of
> `development-notes.md` (new content dated, marked, appended below existing material).

> **Status rule: every item here is PROPOSED.** Nothing in this file is approved work. No item
> has a phase number, a gate, or a commitment — the roadmap closed at P23 and post-release work
> arrives only as dated owner direction (the `development-notes.md` pattern). An item leaves
> PROPOSED status only by an owner decision recorded with a date; a superseded entry stays
> readable with its date, never silently deleted. Items flagged **NEEDS-OWNER-INPUT** are
> placeholders for details that were named but not captured on 2026-12-03 — they must be filled
> in by the owner before they can be sized or scheduled.

## 1. Apps and features — PROPOSED

### 1.1 System monitor (evolve the existing `system` app) — PROPOSED
**What.** Grow the System app (rename candidate: **"System Monitor"**) from number readouts to
bars and graphs; add a **thermal/temperature readout**.
**Why it matters for an SBC desktop.** Headless boxes over SSH have no dashboard until this
desktop is one; heat is the dominant failure mode of an SBC stuck in a closed case, and nobody
sees a throttling event unless the desktop shows it. Bars/graphs read at a glance on a terminal
wire where raw numbers do not. Thermal belongs in *this* app, not a widget of its own.
**Size.** Medium (bars/graphs on already-sampled data is the cheap half; a temperature source is
new data — sysfs readings need no dependency, but §8's interval/poll argument must be made once).
**Dependencies.** The System app and `widgets/metric.py` (P19's shared widget, already earned by
two consumers); `SystemService`'s cached snapshot and single signal. A new data source must not
add a second interval or a poll loop without §8 justification.
**Constraint — the Dashboard relationship.** *(Amended 2027-01-01 by owner ruling TASKMAN-1 — the
complaint below is RESOLVED, and resolved differently than written; the resolution paragraph is
after the 2026-12-04 status. Kept as the reading it was, per this file's own rule that a superseded
entry stays readable with its date.)* The Dashboard app currently shows nothing worth
keeping open (the shipped empty state is literally `no sample taken yet` —
`nhsd/apps/system/view.py:42`, and the "no sample yet" snapshot path in
`nhsd/apps/dashboard/view.py:147`); it rotted precisely because it has no content the owner
wants. Its eventual content is the System Monitor's surface plus **AI stats and historical
usage by day/week/month** — which depends on the AI integration maturing (as of 2026-12-03
`services/ai.py` has chat/models/status and *no* usage accumulator). This item therefore feeds
two: monitor first, dashboard content second.

**Status (2026-12-04): the monitor half is DELIVERED** — the System app now draws threshold-
coloured block bars (aggregate CPU, per-core CPU, RAM with used/cache/free detail, swap) and a
thermal line, all from the one `SystemService` sweep, which grew per-core/swap/thermal into the
same sample; the dashboard-content half (AI stats, daily/weekly usage) stays PROPOSED on the
recorded AI dependency. Record: `development-notes.md` 2026-12-04; shipped text: README
"System monitor (post-release, 2026-12-04)".

**Status (2027-01-01): the "nothing worth keeping open" complaint is RESOLVED — by repurposing the
window, not by filling it.** Owner ruling TASKMAN-1: `apps/dashboard` is now the **Task Manager** —
one row per open app window (identity, state word, workspace, focused marker) over a compact
uptime/load/memory stats strip, with an inline detail frame per row. The window is worth keeping
open because it answers the question an SBC desktop actually asks ("what is open, where, and since
when"), not because more readouts were added to it. Consequences for this item, stated exactly:

* **The dashboard-content half is no longer this item's to feed.** The reading above — "monitor
  first, dashboard content second" — is retired: the System Monitor surface stays in `apps/system`
  (where the 2026-12-04 delivery put it) and `apps/dashboard` is not its second copy.
* **The AI-stats / historical-usage idea stays PARKED, unchanged in status.** It was gated on
  `services/ai.py` having no usage accumulator; that is still true (IDE-AI-1 shipped plan/build
  edits, not a usage counter), so the item remains PROPOSED on the same recorded dependency. What
  changed is only *where* it would live: not in the task manager.
* **Per-app CPU / RAM / child-process counts remain out.** They are not sampled anywhere in NHSD,
  and showing them would need a per-PID poller — §8's event-driven rule, §11 P19's no-new-source
  gate and the owner's own apps-only ruling all say no (measured in `~/team/reports/TASKMAN-1-RECON.md`
  section E). The task manager therefore shows no such number, and `tests/test_dashboard.py` pins
  that the package never names one.

Record: `development-notes.md` 2027-01-01 TASKMAN-1; `CHANGELOG.md` TASKMAN-1; shipped text: README
"Task Manager (was: the Dashboard)".

### 1.2 Service manager — a `systemctl` TUI — PROPOSED, high value
**What.** List units, **start / stop / restart / logs**.
**Why it matters for an SBC desktop.** HIGH value — the owner runs **Gitea, cloudflared,
OpenCode and Docker** on these boxes; service control *is* the daily SBC admin task, and today
it means leaving the desktop for the CLI.
**Size.** Medium.
**Dependencies.** `LauncherService`'s capture path (the desktop's one subprocess door, §5/§9);
the P17 package app's parse-by-format-and-**exit-code** pattern; the `ConfirmScreen` family
(P8's power actions, P17's package confirmations).
**Constraints.** DANGEROUS actions require confirm dialogs (§9) — and one of them is special:
**stopping `cloudflared` kills the tunnel this desktop is being used through**; the confirm
copy must say so in plain words. The never-elevate rule stands (P8/P17 shape): user-scope units
act at the desktop's own privilege, system-scope refusals fall back to printing the exact
`sudo systemctl …` command, copyable through P9's clipboard seam.

### 1.3 Docker manager — PROPOSED
**What.** Container list, **up / down / logs**, and a **compose-file view**.
**Why it matters for an SBC desktop.** The motivating story is real: the Gitea deploy where
`docker compose up` ran from the **wrong directory** and nothing started. A compose-file view
plus per-service status is exactly what makes that failure visible in seconds instead of
reboots-and-archaeology.
**Size.** Medium.
**Dependencies.** The `docker` CLI already exists on the machines (no new dependency, §10);
capture path again; P17's parse-and-exit-code pattern; item 1.2's confirm family for
down/restart actions.
**Constraints.** Fixed argv, never a shell (§9); the docker group membership decides what the
desktop's own privilege can actually do — refusals print the command (P17 precedent), no
elevation is invented.

### 1.4 bashrc editor — **DELIVERED 2026-12-31 by BM4** (captured 2026-12-03)
**What.** An editor route to the shell config: open `~/.bashrc` (and family), plus an
**"open my shell config"** shortcut (palette line and/or Start-menu row).
**Why it matters for an SBC desktop.** Owner explicitly enthusiastic — in his words, *"the kind
of thing that makes it easier to just do things"*: tiny ceiling, high frequency, and shell
config is edited on these boxes constantly.
**Size.** Small — this is existing machinery (editor app + registry, §3's two places) pointed
at one known file.
**Dependencies.** `apps/editor`, the registry, `DesktopContext.open_app(id, path=…)`
(P14's open-with door).
**Constraints.** Design question to settle when scheduled, not now: a dotfile at `$HOME` root
against the file-boundary/save rules (§9 confinement — `save_document` is atomic and confined).

**2026-12-31 — delivered by BM4, and the settled answer to the open question is recorded here.**
The door ships **inside the BashRC Manager window**, not as a Start-menu row: `Edit ▸ Open in
Editor`, its button twin `Editor`, and the same row in the desktop palette (C3's context hook).
It is Files' chain verbatim — `DesktopContext.open_path_targets()` → the registry's first
`accepts_path` entry → `open_with(app_id, path)` on a worker (`apps/bashrc/view.py`,
`action_open_in_editor`) — so **no app names another app** (§2): today the registry answers
`editor`, and a future re-ordering changes the target without touching this code. The path is
`bashrc.default_file()`, which the window already holds. The owner ruled the door
**keyless** — BM4 deleted three chords (`ctrl+g`, `ctrl+f`, `ctrl+o`) with the user-line doors
ruling Q1 retired, and said *"this is what the open in editor is for"*, so the door inherits
those jobs rather than a key.

**The §9 confinement question, decided: the boundary is NOT widened.** `~/.bashrc` sits inside
the desktop's write boundary while `files.root` is unset or `$HOME` (the shipped default), so the
Editor can open *and* save it. A user who points `files.root` elsewhere gets the asymmetric
truth: reads are not confined (§9 confines *changes*), so the file **opens**, and the Editor's own
`save_document` then **refuses** it. BM4 does not special-case a dotfile, does not add a
bashrc-shaped hole in `paths.confine`, and does not pretend the door is a save door: the window
states the consequence as its own named warning at the moment the door is used (`_boundary_warning`,
measured through `FileService.guard` — one boundary implementation, never a second copy). The
record is `architecture/development-notes.md` 2026-12-31 BM4; the dirty-buffer half of the
hand-off stays the Editor's own door (its "Unsaved changes" `ChoiceScreen`), which the BashRC
window neither duplicates nor predicts. Item retired per §4's marking convention; the entry above
stays as the proposal it was.

### 1.4b BashRC user-defined managed sections and aliases — **PROPOSED, BM5 pending** (owner ruling Q3, 2026-12-30)
**What.** Let the user name a managed section (`aliases`, `profile-extra`) and have nhsd write a
second hash-tracked MANAGED block for it — the aliases case the service grammar has advertised
since BM1 (`nhsd/services/bashrc.py`'s `BLOCK_NAMESPACE` note: *"a later chunk could manage
`nhsd:bashrc:aliases` in the same file"*).
**Why it matters.** The owner's stated direction: the app's point is managed sections applied
safely, and `~/.bash_aliases`-style content is the obvious second family. BM4 redesigned the
window (file pane → pending-changes pane, the Editor door) and explicitly deferred this.
**Size.** Medium, and **not** a UI chunk. The owner ruled it out of BM4 because it needs a
**writer-contract change** — what "managed" means when the body is not a prompt:
- `render_block` is the single writer and always calls `block_body(preset)`, whose only content
  line is `PS1='<template>'` under a header that literally says `prompt preset:`; there is no
  renderer that emits a non-`PS1=` line and no body parameter anywhere.
- `template_is_safe` refuses the apostrophe `alias name='command'` requires, and the double-quoted
  spelling passes the gate but still lands as a `PS1=` assignment — so alias quoting needs a
  decided story, not a workaround.
- `bashrc.overrides` is `dict[str, str]` keyed by the **five shipped preset ids** with a seven-pair
  value grammar; it cannot carry a section name, a block id or a row list, and both consumers
  refuse foreign keys by name (`settings._bashrc_overrides`, `BashrcView._load_saved_overrides`).
  A new field moves `test_settings_app.py`'s equality pin and the wizard schema mirror.
- Presentation assumes one block: the status line, `STATUS_LABELS`, `_active_preset_index` and the
  refusal suffix all read `PROMPT_BLOCK`. BM4 left the section LIST as a tuple
  (`view.MANAGED_SECTIONS`) so BM5 adds a row instead of rewriting the pane.
**Already true, so BM5 does not need to ask.** The marker grammar is generic (a character class,
not a whitelist), two distinct ids coexist and each acts alone, and — since BM4's one free fix —
`block_lines` **refuses an id the parser cannot read**, naming it, before any write. That door
was the precondition for letting a user type a name; it is closed and pinned
(`tests/test_bashrc.py::BlockIdValidationTest`).
**Constraints.** No reorder control and no ordering promise (owner ruling Q2, 2026-12-30: there is
no ordering concept in the file or the parser — placement is line-anchored, and two adjacent
blocks refuse every anchor). Sections keep a stable presentation order. No drag gestures (owner
ruling, BM4 and BM5 alike). **NEEDS-OWNER-INPUT**: the section-body vocabulary (which generated
lines nhsd may write), the quoting story for alias values, and the config schema for sections.

### 1.5 Package manager: make it *do* things — PROPOSED
**What.** P17 exists and is read-mostly; the gap is action: **`update`/`upgrade` with streamed
output**, **held packages** shown (and the mark/unmark path), **autoremove** (simulate-first).
**Why it matters for an SBC desktop.** apt is the single most common real task on these boxes,
and the P17 record itself measured that an unprivileged transaction dies on the dpkg lock in
~90 ms — so today the app explains apt, it does not run apt.
**Size.** Medium.
**Dependencies.** `services/apt.py` (exists), the confirm family, the terminal/process dock
widget (`widgets/process.py`, IDE-pass) for streamed output.
**Constraints.** Streamed apt output must stay inside §8's bounded-read rules (chunked worker,
never a blocked loop); the never-elevate rule decides which actions *execute* vs print the
command — the P17 shape is the policy, and this item widens the composed action set, not the
privilege surface.

### 1.6 Calculator polish — PROPOSED (work in progress as of 2026-12-03)
**What.** A **grid layout** and a **10-entry in-memory history** are IN PROGRESS *today*
(separate concurrent work stream — recorded here as context, not as new proposal);
**compact mode** is a deliberate *future fold*, not throwaway code — the app is designed so a
one-row display + history surface can replace the current two-line head without deleting the
pad logic.
**Why it matters for an SBC desktop.** The calculator is the first post-release app through the
full §3 contract (CHANGELOG 2026-12-03); it is the desktop's demo that adding an app costs two
places — its polish keeps that story true.
**Size.** Small.
**Dependencies.** The app's own subpackage only (§2's file cap).
**Constraints.** History is **in-memory** — no persistence, no session-file field; compact mode
must still fit the WM's 32×8 window floor.

### 1.7 AI agent mode in the IDE — PROPOSED, design required before any code
**What.** The IDE gains an agent mode — the stated product goal is the *"AI-generated desktop
with an AI IDE that can run itself"*. Heavier AI integration is the owner's stated next
interest after the current polish pass; `docs/ai-integration.md` is the working document for
the integration (this record neither edits nor contradicts it).
**Why it matters for an SBC desktop.** It is the arc's destination: the machine administers
itself through the same desktop the human uses.
**Size.** **Large.** This file explicitly refuses to size a design: **needs design before
code.**
**Dependencies.** `services/ai.py` (chat/models/status exist), the IDE's run/check verdict
pass and process dock (2026-11-24/26), `widgets/ai_chat.py` (2026-11-30), the launcher's one
spawn seam.
**Constraints.** Agent *actions* are dangerous actions — §9's confirm-dialog class applies per
destructive step, no blanket authorization; no second execution door; §10's two-package policy
holds (local Ollama HTTP is in, any new client library must earn its place); never-elevate
applies to the agent exactly as to the user.

### 1.8 File browser fine-tuning — PROPOSED, **NEEDS-OWNER-INPUT**
**What.** The owner reports specific annoyances in the Files app in daily use; **the specifics
were not captured on 2026-12-03.**
**Why it matters.** Files is one of the most-used apps on the boxes; small frictions compound.
**Size / dependencies.** Cannot be sized honestly until the list exists.
**Action required.** Owner records the concrete complaints (dated append below this entry);
then each splits into its own PROPOSED item. Until then nothing is scheduled — this entry
exists so the *fact* of the annoyances survives the conversation.

### 1.9 Workspace switcher visual polish — **DELIVERED 2026-12-04** (diagnosis captured 2026-12-03, fix HELD until then)
**What.** The switcher's `[1] 2` rendering mispositions: the bracketed current-workspace label
**renders as `1 [`** — the entry reads shifted, not as `[1]`. The captured diagnosis (owner,
2026-12-03): the bracket pair makes the current workspace's label **two characters wider** than
its plain siblings (`[1]` vs `2`), and that shift is **not compensated in the width
arithmetic** — the cluster budgets the chip row for single-digit entries (`min-width: 0`,
`width: auto` labels, the ~23–29-cell right-cluster claim in `shell/taskbar.py`'s own
measurement note), so the extra two cells land inside the rendered label instead of being
carried by the layout. The fix belongs to the switcher's width math, not the bracket rule.
**Why it matters.** It is the desktop's always-visible identity strip; a mis-rendered marker is
seen every second.
**Size.** Small (width arithmetic on `WorkspaceSwitcher.sync` / its CSS), pending confirmation
when scheduled.
**Status.** **KNOWN and HELD** — deliberately *not* fixed by the 2026-12-03 session-door
relocation task, which changed only which chips sit in the row; recorded here so the held
state is on file.
**Constraint.** Whatever the fix, the 2026-12-01 recorded rule stands: **the current-workspace
state reads with zero colour** (the bracket is the marker; no colour-only substitute — §6/§14).
**2026-12-04 — delivered.** The fix landed as recorded in `development-notes.md`: every chip now
holds the bracket's width (current `[N]`, the others `N` padded a space each side), so the width
arithmetic carries the marker and no switch moves a chip; the bracket rule is untouched, honoured
by `test_workspace.WorkspaceSwitcherTest.test_switching_workspaces_moves_no_chip`. The right
cluster claim above is superseded by measurement: 25–35 cells now (10 at two workspaces, 20 at
four). Item retired per §4's marking convention; the entry stays as the diagnosis record.

### 1.10 Network config viewer — read-only first — PROPOSED
**What.** Show the machine's network state (addresses, routes, interfaces, what is listening).
**Read-only is the policy, not a shortcut:** writing network config over the SSH session it
would break is how you lock yourself out of a headless SBC.
**Why it matters for an SBC desktop.** Every one of these boxes is reachable only over the
network it is being configured from.
**Size.** Small–medium for the read-only viewer.
**Dependencies.** `ip`/`ss` output through the capture path, parsed by format and exit code
(P17's method); no new dependency.
**Forward door (recorded, not proposed).** The same surface is where a **GPIO/hardware view**
would live — the *Frankenfort* door into NHSD (see §3 below): the stack runs web > app >
hardware, and the hardware arriving is a UV LED strip, preamp boards, relay/MOS switches, with
fuses pending. Any hardware *actuation* is a new privilege surface and needs its own §9 design
record long before code; the viewer itself stays read-only.

### 1.11 The installer — a standalone install/uninstall front-end for the packaged desktop — PROPOSED (captured 2026-12-03, design before code)
**What.** A standalone program that installs the nhsd `.deb`, lets the user pre-choose options
*before* the install runs, shows the commands and their output as they execute, reports exactly
what was **installed vs already present**, and can uninstall cleanly afterwards. It is explicitly
**not part of nhsd**: Textual is what it *installs* — a Textual installer would be the
chicken-and-egg of "run the desktop to set up the desktop" — and it is not a registry app either
(§3's registry lists desktop applications; an installer runs before there is a desktop).
**Why it matters for an SBC desktop.** These boxes arrive bare and are configured over SSH by a
human who should not have to remember the P22 build recipe (`pip download` closure,
`dpkg-buildpackage`, the install gate in `architecture/22-debian-packaging-system-config.md`).
An install front-end turns "deploy a new SBC" into one command with visible, reviewable steps —
and an uninstall that leaves nothing behind is what makes trying the desktop cheap.
**UI recommendation (owner-discussed, unapproved).** A **bash script + `whiptail`** when it is
present (the raspi-config/rsetup idiom these boxes already carry), degrading to plain
`read`/`printf` prompts when `whiptail` is absent. Zero hard dependencies. Explicitly *not*
Textual, *not* a compiled TUI, and *not* Python `curses` as the first choice: the installer's
whole stack must be present on a box that has had nothing installed on it yet — detect the
nice UI, fall back to the guaranteed one.
**Foundation — the owner's choice, Option B.** Install **the `.deb` we built**, not a
source-build script: no parallel copy of the packaging logic to rot, and uninstall is exactly
`apt remove nhsd` — dpkg-backed, conffile discipline included, provably reversible (P22's
`-r`/`-P` record). The `.deb` recipe and its vendored nine-wheel closure
(textual + rich + the seven pure-Python wheels they resolve to) are the *product*; the
front-end is thin once dpkg does the lifting. **Therefore the hard dependency: debt 2.3 — the
0.1.0 `.deb` must actually exist first.**
**The dependency ledger — the key design decision (owner's instinct, corrected).** Do **not**
hand-roll a 0/1 "was it there / did we add it" file: it goes stale the moment anyone else
touches apt, and `command -h`-style probes are not presence probes. The shape instead:
- **Required deps** (textual/rich and the vendored wheel closure) are declared in
  `debian/control` and owned **entirely by dpkg/apt** — no custom tracking exists for them,
  because the package manager's own database already is the ledger.
- **Optional conveniences** (tmux, hunspell, future tools): probe presence with **`command -v`**
  before offering them, and record what the installer itself added by reading **apt's own
  transaction log** (`/var/log/apt/history.log`, `apt-mark showmanual`/`showauto`) — not a
  custom snapshot. On uninstall, **offer, never auto-remove**: remove only the tools this
  installer added, leave anything pre-existing, and ask §9-style per action.
- **The "what happened" report** parses the **apt/dpkg transaction output** it ran past the
  user anyway (`"The following NEW packages will be installed"`, `"… already the newest
  version"`) — accurate, current, and nothing to keep in sync.
**Pre-install options (owner-discussed).** **Theme dark/light** — pre-seed `config.json` before
first launch through the real existing key (`theme.name`, `nhsd-night`/`nhsd-day`, verified in
`nhsd/settings.py:236`); and install scope **user vs system at most**. **No custom install
path** is offered: the `.deb` fixes `/opt/nhsd`, and arbitrary paths recreate the `sys.path[0]`
shadowing bug recorded as debt 2.1. A **launcher shortcut is offered; sourcing anything into
`.bashrc` is not** — fragile, and the bashrc friction is the thing item 1.4 exists to make
easier, not something the installer should hand-edit on a stranger's box.
**Size.** Medium — the front-end is thin; the `.deb` prerequisite is the hard part (see 2.3).
**Dependencies.** Debt **2.3** (a built 0.1.0 `.deb`) is the blocker; then P22's documented
install/boot gate as the installer's own success check.
**Constraints.** §9's never-elevate rule holds *of the installer itself too*: it runs apt/dpkg
at the user's privilege through the normal `sudo` prompt **the user invokes** — no invented
elevation, no cached credentials, no unattended `--assume-yes` past what each confirm names.
Uninstall removes only what dpkg recorded, plus the *offered* installer-added tools. The
installer is a **separate artifact** (its own file, its own repo concern if it grows) — never an
nhsd app, never in the registry, never shipped inside the `.deb` whose install it drives. And,
like item 1.7, this is a **design-before-code** entry: the owner-discussed shape above is the
capture; no part of it is approved work.

## 2. Known bugs and debt — PROPOSED fixes, verified against the tree 2026-12-03

### 2.1 `/usr/bin/nhsd` run from inside the repo silently runs the repo tree — PROPOSED
**The bug.** `python -m nhsd` puts the invoking cwd first on `sys.path`, and
`/usr/bin/nhsd` is `exec /opt/nhsd/bin/python3 -m nhsd "$@"` — so launched from the repo root,
the *installed* launcher imports the repo's `nhsd/` instead of `/opt/nhsd`'s.
**Evidence (measured on this box 2026-12-03).** Same binary, two cwds: from
`/home/milentius/projects/nhs_desktop` it prints `nhsd 0.1.0` and `/opt/nhsd/bin/python3 -c
"import nhsd"` resolves to `/home/milentius/projects/nhs_desktop/nhsd/__init__.py`; from
`/tmp` the same binary prints `nhsd 0.0.0`. The installed 0.0.0 tree is genuinely behind the
repo: it **lacks** `nhsd/driver.py`, `nhsd/apps/ide/`, `nhsd/widgets/tiles.py`,
`nhsd/widgets/ai_chat/`, `nhsd/services/instance.py`; its `shell/taskbar.py` contains
WorkspaceSwitcher 0 times; its `nhsd/themes/` ships 2 theme JSONs where the repo carries 5
(monokai, solarized-dark, solarized-light absent). So "it works from the repo" proves nothing
about the installed package — and an admin can fix nothing in `/opt/nhsd` while the repo
shadows it silently.
**Proposed fix (unapproved).** Neutralise the shadowing at the launcher (e.g. `-I`/`-P` or a
`PYTHONSAFEPATH`-style guard on the packaged door only — to be decided); *or* document the
precedence loudly. Either way a guard belongs next to `test_packaging.py`'s checks.

### 2.2 `start_nhsd.sh --testing` forwards a flag the CLI rejects — PROPOSED
**The bug.** The script accepts `--testing`, exports `NHSD_TESTING=1`, then ends with
`exec "$PYTHON" -m nhsd "$@"` — which forwards `--testing` itself to a CLI that accepts exactly
`--version`, `--debug`, `--config PATH` (plus `-h`). The desktop exits 2. And nothing reads the
env var: `grep NHSD_TESTING` over the tree returns **exactly one hit — the export itself**
(`start_nhsd.sh:53`), zero readers in `nhsd/`.
**Evidence (measured 2026-12-03).** `.venv/bin/python -m nhsd --testing` → exit **2**,
`nhsd: error: unrecognized arguments: --testing`. First recorded as
*"Fact recorded, not fixed (by instruction)"* in the 2026-12-02 release record
(`development-notes.md`); this entry promotes it to tracked debt.
**Proposed fix (unapproved; one of two directions).** Either strip launcher-only flags before
the `exec` (and give `NHSD_TESTING` an actual consumer or delete the export), or add a real
`--testing` to the CLI with defined behaviour. Deciding *what testing mode means* is an owner
call; the current state — a flag that cannot boot and an env var nobody reads — is the bug.

### 2.3 No 0.1.0 `.deb` exists; the README deb lines are instructions for a future build — PROPOSED
**The debt.** The release happened (tag `v0.1.0`, at `d25086f`, on both branches) but was never
packaged: `dpkg -l nhsd` answers `ii nhsd 0.0.0`, and the only artifact on this box is
`/home/milentius/projects/nhsd_0.0.0_all.deb`. The README's build/install lines already say
`nhsd_0.1.0_all.deb` — correct as *instructions*, wrong as *state*; the README's own
"built artifact on the box predates P23" section records the provenance honestly, and P23's
Dispositions already carried "rebuild/releasing the `.deb`" forward. This entry keeps it in the
one place a reader of *future work* will look.
**Proposed action (unapproved).** Build from the tagged source with the documented recipe and
re-run the install/boot gate P22 established (site defaults, conffile `dpkg -V`, pins in the
packaged runtime) before pointing any real box at it.
**Cross-reference (2026-12-03).** This build is the hard prerequisite of the installer item
above (§1.11, Option B): no installer front-end can exist before this debt closes.

### 2.4 Screenshot pipeline (`tools/`) uncommitted; frames need retakes — PROPOSED, owner review pending
**The debt.** The README-screenshot pipeline lives in `tools/` and is **untracked** —
deliberately left so by the day's tree rule (this record does not stage or touch it, and neither
does any other 2026-12-03 work stream). Its output is by design a scratch dir:
*"Output goes to a scratch dir (`/tmp/nhsd-screenshots` by default) for owner review; nothing
here commits anything"* (`tools/make_screenshots.py` docstring). Frames exist from a measured
run of 2026-12-03 (`/tmp/nhsd-screenshots/`: 13 SVGs incl. `dashboard.svg`, `tiling.svg`,
`terminal.svg`, `startmenu.svg`).
**Retakes pending owner review** (named 2026-12-03, to be re-verified against the frames): the
**dashboard empty-sample** (the `no sample taken yet` state — item 1.1 is its real fix),
**clipped tiles**, a **too-small terminal** frame, and a **start-menu void**.
**Proposed actions (both unapproved).** (1) Owner reviews the frames; failing ones retaken
after the named UI states are fixed or better staged. (2) A separate call on whether `tools/`
is committed at all — it is currently documentation-adjacent tooling that writes nothing outside
its sandbox.

### 2.5 Intermittent timing-flake class under concurrent load — documented, NOT fixed — PROPOSED discipline
**The debt.** Wall-clock gates of the §11-P6 shape — p95 of loop reaction against
`SLOW_THRESHOLD` **500 ms** (`tests/test_editor.py:561-562` and the replace-all class at
`tests/test_editor.py:1210-1255`; the 5 MB replay's p95 in `tests/test_term_replay.py:1-12`) —
flake when the box carries *other* work, and have done so repeatedly, each time passing in
isolation:
- editor timing test "flaked twice under concurrent suite load … a second agent session was
  verifying at the same time; it passes in isolation" (CHANGELOG, P13 record);
- a real-process pty gate flaked as *"two overlapping suite executions"* ran (CHANGELOG, P20
  record; passed 41/41 on a quiet dedicated re-run);
- `test_term_replay.TerminalReplayP95Test` failed in the 0.1.0 release-suite run and
  re-measured alone at **5 MB in 8.6 s, p95 22 ms** — with the recorded remaining gate
  *"Re-measure once more on an idle box before the tag is cut"* (`development-notes.md`,
  2026-12-02);
- the 2026-11-27 environment caveat: two budget gates trading failures while the box carried an
  unrelated 38-hour desktop at ~147 % CPU; both pass standalone.
Today's instance of the same class (editor **enter-key ~500 ms** under the concurrent 2026-12-03
work) is reported by the owner with the same shape.
**Status.** *Documented, not fixed* — and no code fix is proposed here: the gates' paired
controls prove the measurements can fail, so bending a threshold would weaken a gate that
works. The proposed *standing discipline* (owner-directed as of 2026-12-03): **timing
measurement runs are solo** — one suite, no concurrent agent, on a quiet box — and any
wall-clock failure outside that condition is recorded as this class, not chased as a regression.

## 3. Cross-project context — recorded, NOT NHSD work

The 2026-12-03 conversation placed NHSD inside a larger structure. Recorded so the *boundary*
survives the conversation: none of this schedules work in this repo.

- **The website platform** (not the NHSD repo): `nhsd.nullhumanservices.com` runs **Grav on
  vega**, with a **small platform service beside it**; the **entity schema is the shared
  contract** between them. The NHSD desktop app is conceived as a **second viewport** onto the
  same entities, and **Grav MCP** gives AI-written content a route with **bounded blast
  radius**. The desktop arc finishes **first** — the platform is context, not a dependency of
  anything in §1.
- **Frankenfort** (the hardware project) is the **third layer, later**: web → app → hardware.
  Its only recorded touchpoint into NHSD is item 1.10's future GPIO/hardware-view door (and the
  incoming hardware named there). No NHSD item blocks on it, and no hardware work belongs to
  NHSD until its own §9 design record exists.

## 4. How this file is maintained

- **Append, dated.** New owner-discussed proposals land as dated entries in the section they
  belong to; a decided item gets its decision appended *with its date* and, when it ships, the
  delivered record goes where the house convention says it goes (`development-notes.md` for
  enhancement passes) — the item here is then marked **delivered/superseded by reference**,
  never deleted.
- **The §13 mirror stays clean.** Anything already parked or anti-goaled in
  `future-expansion.md` stays stated there; this file adds only what post-release life produced,
  and §13's anti-goals ("one process, one user, one terminal, two dependencies, one `.venv`")
  bind every item above — the AI agent mode, the hardware door and the network viewer each
  carry that limit as their hardest constraint, not their footnote.
- **Nothing numbered moves.** `00`–`23` remain frozen records; no phase number is invented for
  anything in this file (the post-P23 convention: enhancements are dated records, not phases).
