# P17 — Package-management app *(delivered)*

> **Status: delivered 2026-10-12.** Was "proposed (2026-10-08)" — the phase plan below is kept as
> written (§0-checklist discipline), with the delivered note and the implementation addendum
> appended. The `§n` references in the plan point to the original document, kept outside the repo at
> `~/projects/architecture.md`; see `README.md`.

**Provenance:** §11 P8 item "package-manager app (note `python-apt` is already installed on this
box)"; §10 D on `python-apt`: "Interesting for a future package-manager app (P8), **not a
dependency we can assume elsewhere**." §13 "package management" (postponed list).

## Objective

A read-mostly view of what's installed/upgradable on this Debian box and a safe way to act on
it — using the **apt CLI through the launcher**, not `python-apt`, keeping the two-package stack
intact and the app portable.

## Scope

- `apps/packages` (≤3 files): installed list, upgradable list, and package search/detail, fed by
  `apt`/`apt-cache`/`dpkg-query` invocations through `LauncherService`'s **batch/capture path**
  (P2's machinery), parsed as **untrusted output** (§9: strip control chars, render escaped).
- Operations are the same honest class as P8's power actions: install/upgrade/remove compose an
  argv, require the naming confirmation dialog, and **only ever run at user privilege** — on
  refusal (`apt` needs root) the app prints the exact `sudo apt …` command (and copies it via
  P9's clipboard if wired). The app never elevates, never prompts for a password (§9).
- `apt`'s JSON-ish/plain output formats pinned to what this Debian (trixie) `apt` emits, with
  parsing kept in the service layer so it's testable without widgets.
- Optional "peek": a long-running `apt` job (none in this app's scope — it *prints* the command
  instead) stays out so the one-program-at-a-time discipline is never bent (§7).

## Components / files likely involved

`apps/packages/__init__.py` + `view.py` (+ one max), `services/` extension or a small
`services/apt.py` (decided in-phase; §2's rules), `apps/registry.py` line, `tests/`.

## Prerequisites

P2 (§5 launcher/capture path), P3 (registry), P8 (`08-session-survival-and-power.md`'s
naming-confirmation + print-the-command pattern), P9 (`09-clipboard.md`) for the copy nicety.

## Explicit non-goals

- **No `python-apt` import** — §10: present on the box but *not declared, not assumed*. The CLI
  boundary also keeps the two-package rule and the §9 argv discipline provable by the same tests.
- No repository/pinning management UI, no upgrade-automation/daemon, no actual privileged
  transaction driving (that stays "run this yourself"), no dependency-graph visualization.
- No new dependency. If the phase ever finds it *needs* `python-apt`, that is §10's documentary
  trigger to decide, not an accident.

## Acceptance gate

1. Headless: parsed outputs of recorded `apt list` / `apt-cache show` fixtures (including control
   characters, non-UTF-8, and a huge package count) produce bounded, escaped views — no markup
   injection, no crash on garbage (§9 sanitisation at the source, like P2's Launch fields).
2. A search over the fixture package set is bounded/paged and does **not** block the loop
   (subprocess runs off-loop; p95 control test as in P2).
3. Install/upgrade/remove paths prove: argv only, naming confirmation required, privilege failure
   → exact command surfaced as a notification (never a silent swallow); a dry-run harness verifies
   the argv.
4. The app installs via the P3 registry (two-place rule holds); dependencies unchanged;
   cross-phase question (terminal comes back clean) re-verified in a pty spot run.

## Testing / validation expectations

Recorded fixture outputs from real `apt` on this box; a test that an empty/absent `apt` degrades
honestly; escaped-render assertions mirroring P2's hostname/prompt tests.

## Read before implementing

`02-services-and-first-apps.md` (§5 + P2 addendum: capture path, untrusted text handling),
`08-session-survival-and-power.md` (confirmation + print-command pattern), `security.md` (§9),
`dependencies.md` (§10 D/E).

## Relationship to other phases

Follows P8/P9 patterns rather than inventing new ones; independent of the terminal project and of
P14/P15. A natural late addition; no later phase depends on it.

---

## Delivered note — what shipped (2026-10-12)

Everything in Scope, in the shape the plan asked for; the non-goals stayed non-goals. Three files
of product code and one service: `services/apt.py` (argv, parsers, bounds, composition),
`apps/packages/__init__.py` + `view.py` (the window), one line in `apps/registry.py::APPS` — §3's
two-place rule held exactly, and §10's two dependencies, §11's four CLI flags and P16's
provider/palette separation are unchanged.

* **Four read-only surfaces, one door.** `dpkg-query --no-pager --show` answers an installed page,
  `apt-get --no-color --quiet --quiet --simulate upgrade` answers "what is upgradable",
  `apt-cache search --names-only` answers a name search, and `apt-cache show` + one
  `dpkg-query --show` answer details. Every one of them is a **query**: this app has no code path
  that installs, upgrades or removes anything on your behalf, and no timer, no refresh interval, no
  daemon, no long-running apt job (§7's discipline stays un-bent — the slowest thing here is a
  bounded `--simulate`).
* **Machine-readable formats, chosen from the man pages and pinned by captured fixtures**
  (`tests/fixtures/apt/`, whose README records the exact argv and exit code of every real capture):
  dpkg's documented `--showformat` field expansion (`${Package}`, `${Version}`,
  `${db:Status-Abbrev}`, `${Architecture}`, `${Section}`), apt's documented simulated-plan grammar
  (`Inst`/`Conf`/`Remv`, "Square brackets indicate broken packages"), `apt-cache search`'s
  `name - summary` lines, and the `deb-control(5)` stanza format for details. No human table,
  no translated heading, and no column width is parsed anywhere: the decisions that *look* like
  parsing are made on documented **exit codes** — `dpkg-query(1)`: 0 performed / 1 "no file or
  package being found" / 2 fatal; `apt-get(8)`: 0 normal / 100 error — which is how "empty" and
  "broken" stay distinguishable on a box whose messages are in French.
* **`python-apt` is not imported anywhere** (§10), even though it is installed here; the venv still
  holds exactly `textual` + `rich`, and the §9 exec-safety tests (`test_only_the_launcher_spawns_processes`,
  `test_no_shell_execution_anywhere`) run unchanged and green, because the only new execution path
  is argv handed to the existing `LauncherService`.
* **The actions are P8's shape, and one rule stricter.** A key (`i`/`u`/`x`) composes the argv from
  a constant verb plus a name that has passed Debian policy's package-name grammar
  (`[A-Za-z0-9][A-Za-z0-9+._-]{1,127}`), then a `ConfirmScreen` **names the verb and the package**
  (and, for upgrade, the current → candidate versions it already holds) before anything happens.
  Yes runs `("apt", "install", "curl")` through the batch path — no `sudo`, no `sh`, no `-c`, no
  `--assume-yes`, no password prompt, stdin `DEVNULL`. On Debian that attempt cannot become a
  transaction: `apt` takes the dpkg frontend lock first and an unprivileged process cannot open it,
  so it answers `Error: … are you root?` and exits 100 in ~0.1 s having downloaded and changed
  nothing (recorded in `tests/fixtures/apt/action_refusal.err`). That refusal is the designed
  outcome, and the notification that carries it is the product: the exact
  **`sudo apt install curl`** text, held on the window's own command line and copyable with `c`
  through P9's bounded OSC 52 seam. **The stricter rule:** if the *desktop itself* runs as root, an
  "attempt at user privilege" *would* be a privileged transaction — so `may_attempt()` answers no,
  nothing is launched at all, and the same command text is printed. Cancelled dialogs attempt
  nothing; every branch of an attempt produces a visible report. Nothing is ever retried, elevated,
  or swallowed (§5, §9).
* **Untrusted output, sanitised at the source.** Control characters and C1 are gone twice (the
  capture path strips them per line, `clip()` strips them per field); undecodable bytes arrive as
  U+FFFD rather than an exception; every field is length-bounded (`MAX_FIELD_CHARS` 160,
  summaries 240, a description body at most 40 lines / 4 KiB, 24 dependency entries, at most
  `MAX_STANZAS` 4 version records, at most `MAX_ROWS` 4 000 rows per query). Markup is **not**
  stripped — `DHCP server [meta]` is what Debian really says about `kea`, and the user should see
  it — so the *view* escapes: `plain()` strips controls and escapes **every** `[`, because
  `rich.markup.escape()` leaves `[1]` and `[<x>` to Textual's parser (measured; it is the same
  lesson the About panel records for `kmous`). No apt text reaches Rich unescaped, and the
  composed command reaches `App.notify` with `markup=False`.
* **Bounds the host cannot blow.** `apt-cache search --names-only '[l][i][b]'` really answers
  30 038 lines on this box; the capture window holds `launcher.output_lines` (default 500), the
  parse stops at `MAX_ROWS`, the table paints `page_rows` = 12, and the status line says
  "window holds 500 of 30,038 lines" instead of pretending the list is complete. The installed
  list is paged **at the source** by name range (`[a-c]*`, `[d-f]*`, … `[0-9]*`, `[^a-z0-9]*`), one
  subprocess per page, because the capture path keeps the *last* lines a command prints and a naive
  "list everything" query would open on the tail of the alphabet. A page the service already
  answered is repainted from that answer, so `.` then `,` costs no second subprocess; `r` is the
  only key that asks again, and it is a keystroke, not a timer (§8).
* **Honest states, no crash paths.** `ok` / `empty` / `capped` / `failed` / `timeout` / `absent` is
  the service's whole result contract, and each has words on screen: "nothing is upgradable" is
  shown as the *clean* answer the exit code said it was; a `dpkg-query` exit 1 with nothing parsed
  is an empty page, not an alarm; a box with no `dpkg-query`/`apt-cache` is a sentence
  ("package tooling is not available") and a window that keeps taking keys — asserted headless, and
  the app never reaches a spawn for a tool that is not on `PATH`. A query that overruns its budget
  has its child **stopped** (`QUERY_SECONDS` 20 s, `PLAN_SECONDS` 90 s, `ACTION_SECONDS` 10 s), and
  every finished capture is forgotten from the launcher's table, so nothing accumulates.
* **Registry integration, deliberately minimal.** `packages` in `APPS`, `AppSpec(id="packages",
  category="system", glyphs=("p","▦"))`, palette-opened. **No new global chord**: §14's confirmed
  decisions own the keyboard and inventing one for a viewer is not this phase's to make — the
  palette lists it like every other app, and the window's own `?` line documents its keys
  (`1`/`2`/`3` surfaces, `f` filter, `enter` details, `,`/`.` pages, `i`/`u`/`x` actions,
  `c` copy, `r` refresh, `esc` back, `?` keys). `test_the_registry_and_the_app_packages_agree_in_both_directions`
  and `test_each_app_package_declares_its_own_spec` pass untouched; `test_registry.py`'s
  keys-name-only-registered-apps rule is satisfied because no key was added.

### Measurements (this box: Debian 13 trixie aarch64, apt 3.0.3, dpkg 1.22.22, Python 3.13.5, Textual 8.2.8)

| What | Measured (median of 3, raw tool) | Budget in code |
|---|---|---|
| `dpkg-query` installed page, `a–c` (139 records) | 31 ms | `QUERY_SECONDS` 20 s |
| `dpkg-query` installed page, `j–l` (935 records → capped) | 42 ms | `QUERY_SECONDS` 20 s |
| `apt-cache search --names-only` a normal term (22 matches) | 293 ms | `QUERY_SECONDS` 20 s |
| `apt-cache search --names-only '[l][i][b]'` (30 038 lines) | 456 ms (841 ms through the service, window at 500) | same |
| `apt-cache show` (one package) | 113 ms; a detail = 142–176 ms with its status query | `QUERY_SECONDS` 20 s |
| `apt-get --simulate upgrade` (70 601 candidates) | 1 697 ms | `PLAN_SECONDS` 90 s |
| unprivileged `apt install` / `apt remove` refusal | 85–100 ms, exit 100, stdout empty | `ACTION_SECONDS` 10 s |
| big-query responsiveness (10 000 streamed rows through the real capture path, worker + thread-parsed) | **p95 loop overshoot 14–23 ms** | `SLOW_THRESHOLD` 500 ms |
| paired control — the same recorded child awaited *synchronously on the loop* | **872–881 ms overshoot** (must, and does, blow that boundary) | same boundary |
| parse of 10 000 recorded search lines | 65–78 ms, stops at `MAX_ROWS` | off the loop |

The gate is `tests/test_packagesperf.py`: the real `LauncherService` spawns a `python -c` replay of
a recorded capture, the mounted `PackagesView` answers keys while it streams, and the paired control
proves the sampler notices a blocked loop — so the p95 assertion can fail, which is what makes it a
gate (§0's "a guard that cannot fail is not a guard").

### Suite and validation

`tests/test_apt.py` 78 tests (parsing of every recorded shape; the empty/missing-field/
translated-heading/invalid-UTF-8/control-character/markup/long-field/huge-set cases; the exit-code
contract; the bounds; argv pinning; paging; missing executables; timeouts; cancellation; the action
argv and every refusal branch; "no sudo, no shell, no `-y`, anywhere"),
`tests/test_packages.py` 37 (states and their words, keyboard and focus through every state, paging,
cache reuse, escaping, the confirmation gate, cancel-attempts-nothing, notification and clipboard,
registry open/close on a live desktop), `tests/test_packagesperf.py` 5 (the p95 gate, its paired
control, bounded paging, and one real-host read-only pass asserting `/var/lib/dpkg/status`
byte-identical afterwards) — **120 new tests; suite 1294 → 1414**, with every existing architecture,
security, launcher, terminal and clipboard test running unchanged.

The real-PTY harness (`.qwen/tmp/pty_p17.py`, 14 checks, all passing) drives a live desktop against
this machine's own apt, reading the desktop's *log* as well as its wire (Textual repaints changed
cells, so a line that has been on screen since the last `clear()` is not re-sent — measured, and the
harness resizes to force a full redraw when it needs the live picture). What it proved, with the
numbers the app itself logged (one run; the spread across runs is in the table above):

```
apt query Packages a–c:         139/139 lines, exit 0,   71 ms   window opens on a real range
apt query Show adbd:             37/37 lines, exit 0,   112 ms   } the drag that grew the window
apt query Status adbd:            1/1 lines,   exit 0,    34 ms   } clicked a row: details opened
apt query Packages d–f:          131/131 lines, exit 0,   40 ms   '.' fetched the next range
apt query Upgradable packages:     4/4 lines,  exit 0, 1714 ms   a real --simulate; its empty
                                                                  answer reads as an answer
apt query Search kea:             15/15 lines, exit 0,   288 ms   rows, and the literal "[meta]"
apt query Show kea-admin:         41/41 lines, exit 0,   109 ms   } two queries for one selection,
apt query Status kea-admin:         0/0 lines, exit 1,    40 ms   } never one per row
action attempt apt install kea-admin: exit 100, 0.1s              apt's own refusal, user privilege
```

…plus: the confirmation dialog carried `Install kea-admin?` and the `sudo apt install kea-admin`
text; the refusal put that same command on the window's line and into the notification history under
source `packages`; `x` then `n` produced no argv, no child and no log line; a key pressed while the
1.7 s plan was in flight was delivered; `ctrl+q` exited 0 with the tty restored, no survivors and no
zombies; and `/var/lib/dpkg/status` came back byte-identical (sha `0c222380…` before and after) —
nothing was installed, upgraded or removed by anything in this phase's run. Dragging the window
larger along the way also happened to click a row, and opened that package's details: the mouse path
works too, unforced.

### Where the record differs from the plan

* **The separator is printable, not a tab.** The capture path strips control characters from every
  line it stores, so a tab-separated record arrives glued into one string — measured: a page of 139
  real records parsed as 139 malformed ones. `%%` is printable, is not one of dpkg's format
  escapes, and appears in no Debian name, version, architecture or section; the parse splits with a
  ceiling of five fields so a hostile `%%` inside a field can only reach the last one.
* **`apt list` is not the query.** The plan named "recorded `apt list` … fixtures"; `apt` itself
  prints `WARNING: apt does not have a stable CLI interface. Use with caution in scripts.` and its
  `list` headings are translatable, so the delivered commands are the documented-stable tools
  (`dpkg-query --show`, `apt-get --simulate`, `apt-cache search/show`) — which is what the plan's own
  "not human-oriented output" rule asks for.
* **Paging happens at the source.** The plan's "bounded/paged" is delivered as name-range pages for
  the installed list (one subprocess per page) plus row pages inside whatever the capture window
  held, because a capture path keeps the *tail* of a command's output and there is no
  skip/limit flag in dpkg or apt-cache to imitate one.
* **The upgradable answer is a simulation, and that is the only honest read of "list upgradable
  packages"** through apt's CLI: `--simulate` is documented as "do not actually change the system"
  with locking disabled, and its plan lines are documented. It is not a transaction, and the
  argv builder pins the pairing `apt-get(8)` demands (`--quiet --quiet` implies `-y`, so
  `--simulate` must accompany it).
* **Root desktops are refused the attempt outright**, which the plan did not consider: §9's
  "never execute package operations as root" outranks §17's "only ever run at user privilege", so
  `may_attempt()` returns no and the app composes and prints instead of launching.

### Deliberate limits, and what stays parked

No repository or pinning editor, no dependency graph, no app store, no upgrade automation, no
apt daemon, no download-only or changelog view, no `purge`/`autoremove` action (only the three the
plan names), no multi-package selection and no version-pinned command composition (a pin would put
`=`-syntax into a "package name" the grammar exists to refuse), no apt configuration of the locale
(the batch path takes no environment — decisions are exit-code-based instead), no history of past
compositions beyond the current one, and no key binding. Content search (`apt-cache search` without
`--names-only`) is out: descriptions are the largest untrusted text in the system and a name search
is the question this window answers. All of it stays recorded here rather than silently dropped.

## Implementation addendum — the shape, concretely (verified on this box, 2026-10-12)

Facts this phase measured, each of which changed how the phase was built.

* **A tab cannot separate fields in captured output.** `launcher._absorb` runs `strip_control()` on
  every line, and `\t` is a control character: the tab-separated format string this phase started
  with produced 139 "malformed" rows from 139 real records. Every record shape here is printable.
* **dpkg-query's pattern mode is not the installed set.** `dpkg-query -W` with no pattern lists
  `/var/lib/dpkg/status`; *with* a pattern it also answers the virtual and provided names, so the
  `a–c` page returns 139 records of which **46** are installed. The parser keeps the state
  (`db:Status-Abbrev` → `dpkg-query(1)`'s want/status/error letters, the `R` error flag shown
  rather than hidden) and the page filters to "something is on the system", counting the rest as
  `skipped` so the status line can say "93 not installed" instead of looking short.
* **apt prints its plan unindented and its prose indented.** `Inst`/`Conf`/`Remv` start at column 0;
  the NOTE banner's continuations and the "The following packages…" lists do not. That format fact is
  what lets a clean plan report zero malformed records while an unreadable line still counts as one.
  The origin inside the parentheses holds spaces *and* a nested `[arch]` bracket
  (`(2.62.0-2~bpo13+1 Debian Backports:stable-backports [all])`), so the candidate group runs to the
  last `)` — a whitespace split loses it, which is exactly what "avoid fragile splitting" meant.
* **`apt` and `apt-get` phrase their errors differently** (`Error:` vs `E:`), and both are
  translatable. Nothing in this phase decides anything from message text: `_NARRATION` only keeps
  prose out of the malformed count, and `ROOT_REFUSALS` only decorates the notification.
* **The refusal is fast and total.** Measured at ~90–100 ms: unprivileged `apt install`,
  `apt upgrade` and `apt remove` all die on `/var/lib/dpkg/lock-frontend` before resolving,
  downloading or unpacking anything, and the real-PTY run re-proves it by digesting
  `/var/lib/dpkg/status` before and after the whole session.
* **Textual's own surfaces bite once each, measurably.** `DataTable(cursor_type="row")` swallows
  `enter` (there is no cell cursor to select), so `packages` keeps the default cell cursor like
  Files and Search; a hidden subtree cannot hold focus, which is why the container is `can_focus`
  and re-arms the keyboard after every paint (`_keep_focus`) — without it, an empty page or an open
  detail panel left the window answering nothing but `esc`; and `rich.markup.escape()` is *not* a
  total escape (`[1]`, `[<x>` pass through to the parser), which the About panel had already learned
  the hard way and `plain()` now applies here.
* **`--no-pager` is a security flag, not a nicety.** `dpkg-query(1)`'s SECURITY section says the
  tool may invoke a pager, and a pager runs through `$SHELL -c`. The capture path gives it a pipe
  (not a tty), but the flag forecloses the whole class rather than relying on the environment — and
  `test_the_installed_query_vector_is_exact` pins its presence in the argv.
