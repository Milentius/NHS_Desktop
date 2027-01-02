# nhsd

A terminal-native desktop environment for a small ARM SBC, driven over SSH. **Delivered through Phase 23 (P23)** — the reorganised P8+ roadmap is complete, and post-P23 enhancements have since shipped: the categorised **start menu** (`◆ start` at the taskbar's bottom-left) and the clock at the strip's **bottom-right**, the **two-strip layout refactor** (the hint line moved to the top bar's right section, notifications joined the clock below), the **NHS IDE** window, the editor's **word wrap** (`f2`), its **AI side region** (inline `f5` / chat `f9`, right-docked, its multi-line composers sent on `ctrl+g`), and its **menu bar** (`f12` — File/Edit/View/AI, every item an existing action) — see the *post-P23* sections; the phase history:
the P1 window manager, the P2 services/apps and the P3 launcher (an app registry behind Textual's command
palette on `ctrl+p`, `DesktopContext` as the one object applications receive, singleton window reuse
handled by the window manager), the P4 file manager — bounded, paged, keyboard-driven, confined to
`files.root`, and deleting into a trash rather than recursively — the P5 interactive machinery (a batch
path that never touches the tty, and the `run_interactive` service whose suspend path P7 kept as tested
machinery while removing it from the desktop's doors),
P6: the text editor opens — first as `ctrl+l`, a rail C2 R1 (2026-12-08) freed, so the palette is
its door now (a real `TextArea`: open, edit, atomic save, an unsaved-changes
decision when closing a dirty buffer, and a 5 MB file that loads while the UI keeps painting),
and the Control Panel joined (its `ctrl+g` rail freed the same ruling's way — the schema's fields grouped into categories — General,
Appearance, Desktop, Files, Search, Editor, IDE, System, and a reserved AI section — validated and
saved through the config service, live where a live consumer exists, honest about the rest), and
themes are files:
`nhsd/themes/*.json` plus `~/.config/nhsd/themes/*.json`, with an explicit ANSI map so an 8-colour
`TERM=xterm` session gets a correct 8-colour desktop instead of an RGB approximation — and P7:
the desktop survives your workflow. `ctrl+t` is a real shell *in a window* now, not a suspend the
desktop disappears into; workspaces switch on
`ctrl+pageup`/`ctrl+pagedown` (the classic wire; the kitty-protocol-only `alt+1..9` family was
retired by C2 R2, 2026-12-08); and `~/.local/state/nhsd/session.json` rebuilds
the windows, geometry, workspaces and dirty-editor buffers a quit left behind — see
`architecture.md` §11. And P8: the desktop survives your *connection* too — `nhsd-tmux` wraps the
session so a dropped SSH link resumes instead of killing the desktop, `ctrl+delete` opens a session
menu that can restart the desktop without touching the SSH session, and shutdown/reboot/suspend
ask the machine by name and print the command for you if polkit says no (§7, §9). And P9: text reaches the user's terminal clipboard over OSC 52 — `c`/`C` in Files, `ctrl+c` on any selection — capped, data-not-markup, with paste arriving as ordinary terminal input; no X11, no daemon, no new dependency. And P10: the real terminal's core now exists as a pure library — `nhsd/term/` is a documented VT100/xterm-subset **screen model + byte-stream parser** (cells, attrs, cursor, scroll region, wrapping, tabs, alternate screen, SGR incl. 256-colour and truecolour as data, bounded everything), chunk-invariance-tested and benchmark-gated, with zero Textual and zero pty contact; and P11 mounts that model in the Terminal window: `ctrl+t` now parses and paints the pty stream (full-screen programs as window content), with the P7 line face kept as `terminal.mode = "line"`. And **P12 hardens it into something trustworthy**: a recorded **xterm-ops conformance subset** (byte streams → asserted model state, every case chunk- and byte-split-invariant) proved the parser against real-program edge cases and fixed two defects in `nhsd/term/`; **24-bit colour is verified passthrough at the truecolour tier** and correctly degraded to nearest-256 / nearest-16 at the lower tiers on a real PTY, with the standing `TERM=xterm` no-raw-RGB assertion holding at the floor *and* claimed-256; a **child program's OSC 52 now reaches the same bounded clipboard seam** (validated as untrusted input first, oversized refused — never flooded); and a sustained-traffic + escape-flood **soak on the real wire** keeps fds/threads bounded with zero zombies. The terminal project (P10+P11+P12) is complete, **except sixel/kitty-image output and *full* xterm compliance, both still deliberately parked** (§10 refuses pillow; the documented subset is the contract). And **P13 closes the observability gaps**: the taskbar carries a notification tray (`▲ n`, the unread count, updated by the one existing signal and no new timer), the `▲ n` chip opens the bounded history as a `ModalScreen` (the `ctrl+b` chord P13 shipped with was freed by C2 R3; C3 R6 kept it keyboard-reachable as a palette row) — severity as a word, ●/○ unread markers, `enter`/`a`/`c` for read / all-read / clear with unit-tested semantics (clearing cannot swallow the next push; eviction evicts unread state), and P7's boot-restored notifications ride the same list; the About panel now states the *actual* watched directories and a live capabilities readout (colour tier, `kmous` mouse capability, DEC 2026 synchronized output, `TERM`/`COLORTERM`, per-window child `TERM` claims) whose tier is the same `detect_capability` call `--version` prints — still exactly four CLI flags, still two dependencies, and DBus/daemon/toasts/tray-icon protocols stay **parked**. And **P14 finishes the file manager**: `y` copies — a file or a whole tree, byte-exact, through a bounded resumable worker — into a prompted directory, `Y` duplicates in place under a free `(copy)` name, `v` moves (one `os.rename`, and **cross-device is refused** by recorded policy with the source provably untouched), `m` onto an existing name asks once through the `ConfirmScreen` family and replaces only after the *identity* it showed is confirmed at the rename instant, `enter` on a file opens it in the editor, and `O` lists the registry's path-opening apps — launched by id, never by command string. P4's deferred mutation surface is complete; the trash is still the only deletion this codebase performs. And **P15 answers "where is that file?" without a terminal-and-`find`**: Search opens as its own window (it shipped on the `ctrl+backslash` rail, freed by C2 R1 — the palette, the menu and a tile are its doors now) — a bounded background index of file and directory *names and paths* under configured roots, in a disposable stdlib-`sqlite3` cache (`~/.cache/nhsd/search/index.sqlite3`; delete it and the next open rebuilds), walked in resumable P4-shaped hops that never freeze the loop (measured: 100,000 paths cold-indexed in 7–15 s across runs with the UI under Textual's own responsiveness boundary — p95 overshoot 11–33 ms against its 500 ms — and a paired control proving that assertion can fail). Queries run one bounded `LIKE` pre-filter into `textual.fuzzy`'s own engine (the ranking is Textual's; no second search engine was built), and `enter` on a result opens it through **P14's proven path** — registry id, `open_app(id, path=…)`, dirty-guard intact. Watched roots update incrementally from events, everything else refreshes on demand, and nothing re-walks the tree periodically (§8). `/` is never a root; the trash and nhsd's own cache are never walked; symlinks are found, not followed; content search/FTS and `locate`-style system indexing stay recorded non-goals. And **P16 lets the desktop see the machine**: `services/applications.py` discovers the system's `.desktop` entries (stdlib parsing — `XDG_DATA_DIRS` plus `~/.local/share/applications`, spec precedence so a user entry shadows the system one) and lists them under a **new, visibly separate "Applications" palette provider** marked `system app · <id>` — the P3 registry stays the sole source of first-party apps and `NhsdApp.COMMANDS` still holds exactly one provider. A `.desktop` `Exec` is *parsed, never evaluated*: an argument vector built with spec quoting/field-code rules (`%f %u %F %U %i %c %k` resolve at launch against context NHSD actually has — no context means the placeholder is removed, never invented; `$()`, backticks, `;` and `|` stay literal bytes), which reaches `LauncherService` as argv through the same no-shell door as `ctrl+r`. `TryExec` is honoured by resolution and never executed; `Hidden`/`NoDisplay` skip; icons map to a single text glyph (no image decoding); a malformed file degrades to a bounded warning and can never hide a valid app or block boot; a launched window is `app_id = None` run data (§3); and a **`Terminal=true` entry opens NHSD's own terminal window** with the entry's argv on the established pty. One background scan at mount — no keystroke reads the filesystem, no periodic rewalk, no new dependency, no new settings key, no plugin system. And **P17 reads the machine's own package system**: `packages` in the palette shows what is installed (paged **by name range, fetched at the source**), what a **simulation** says is upgradable, what the available lists call a name, and one package's control-record details — every answer arriving as documented `dpkg-query`/`apt-cache`/`apt-get` argv through P2's capture path, parsed by format and by **exit code** (never by a translated sentence), bounded (`4 000` records, `160` characters per field, `12` painted rows against a 30 038-name answer), and escaped as untrusted text all the way to the screen. Install/upgrade/remove **compose** an argv, are confirmed by a dialog that names the verb and the package, are attempted only at this desktop's own privilege (no `sudo`, no shell, no `--assume-yes`, no password), and — because Debian's `apt` refuses an unprivileged transaction on the dpkg lock in ~90 ms — arrive as the exact `sudo apt install curl` **text** in a notification, copyable through P9's clipboard seam; a root desktop is refused the attempt outright. No `python-apt`, no apt daemon, no periodic refresh, no privileged transaction driven by nhsd, and no repository/pinning/dependency-graph surface: those stay §17's recorded non-goals. And **P18 makes the editor usable on a file bigger than one screen**: `ctrl+home` go-to-line/column, `ctrl+/` find (with `ctrl+^` / `ctrl+]` stepping next/previous, wrapping at both document edges and reporting "not found" honestly), and `ctrl+end` replace — one occurrence or all of them, the count surfacing through the one notification channel. Search is **literal** (no regex: a user pattern is unbounded backtracking no worker can time-box — a recorded decision), and query/replacement are data end to end, never markup or an expression. Find and go-to never dirty; a real replacement dirties exactly like typing (a no-op does not). Under the P6 hot-path law the scan reads the cached line store (never a whole-document join) and replace-all runs in bounded hops, keeping the 5 MB file responsive — measured against Textual's own slow boundary with a paired control and a regression guard that fails if the search bypasses the adapter. The five chords are classic control bytes nothing else binds, each proven on the real pty at `TERM=xterm` and `xterm-256color`. Editor tabs/split views stay parked. And **P19 earns `widgets/metric.py` at last**: the sparkline presentation extracted from the System app becomes a shared widget *two real applications* use — `apps/system` keeps rendering the identical lines through it (P2's tests pass unmodified) — and a new **Dashboard** window composes six tiles (cpu, load, memory, disk, uptime, network) from **only** `SystemService`'s existing cached snapshot and signal: no new interval, poll loop, subprocess or service (their absence is guarded statically *and* behaviourally, P13 style), an unchanged sample repaints nothing, one changed metric repaints exactly one tile, and a 150-cycle soak proves the ring buffer, the widget counts, the subscriptions and even the fd/thread counts stay fixed while the window is open. §2's "a second consumer decides if this file exists" is now an enforced test, not a comment; the notification-count tile stays P13's recorded later addition, and plugins, third-party widgets and compositor cosmetics stay parked. And **P20 adds a second layout mode per workspace**: `ctrl+shift+home` tiles the desktop's *visible* windows into a uniform grid — every cell in bounds, no overlaps, the layer covered exactly, and no cell below §14's 32×8 minimum, all four guaranteed by a pure integer function in `wm/geometry.py` and table-tested without a terminal — while `ctrl+shift+pageup`/`pagedown` walk its column count, `ctrl+shift+up`/`down` swap a window with its neighbour and `ctrl+shift+end` cycles them all; every chord is a classic `Ctrl+Shift`+navigation byte proven on a real pty, and every one is `priority`, so a tiled desktop is driven whatever has focus. Floating is untouched: the same `WindowRecord` geometry, the same cascade, the same §4 maximise, and switching back replays each window's saved rectangle *exactly* (the tiler's own `floating_geometry` cache, built on maximise's pattern), never a re-cascade. Minimised and off-workspace windows stay hidden by §7's `display:none` and are skipped, not unmounted; a maximised window keeps filling the layer and the grid arranges the rest under it; `tab` still cycles focus without ever reshuffling the arrangement (tile order is its own list, and new windows join its end). When the layer cannot hold the set at the floor the toggle is *refused* with both numbers named, never drawn illegally; a drag under tiling stays provisional. `shell.layout` picks what workspaces boot in, and session `version` 2 records the mode and shape per workspace — written only where it deviates, so a floating desktop still writes exactly P7's file and a pre-P20 file boots warning-free as floating. Resizing re-tiles on §7's existing threshold-gated path and costs 0.1 ms/event measured against the 0.7 ms clamp it replaces. All 73 pre-existing window-manager tests pass unmodified; no gaps, borders, animations, autotiling rules, per-app pinning, cross-workspace groups or mouse-tiling gestures were added, and `WindowRecord` was not restructured. And **P21 laid the i18n plumbing, not the twelve languages**: `util/i18n.py` binds the `nhsd` gettext domain to §6's XDG locale roots with `NullTranslations` as the default — an English user notices nothing, every marked string is byte-identical to its pre-P21 text, and the marked set (bindings, key-help, panel/taskbar, settings tags, dialogs, notification titles, About/Dashboard, and the P13–P20 surfaces) is guarded by an AST test that refuses dynamic lookup keys; catalogues resolve user-first-then-system, the C/POSIX fast path never touches the filesystem, and the translator recipe lives in the README with no build system and no shipped `.po`/`.mo`. And **P22 makes nhsd a Debian citizen**: `dpkg-buildpackage -us -uc -b` on the SBC produces `nhsd_0.0.0_all.deb`, which installs the desktop as a self-contained interpreter prefix under `/opt/nhsd` carrying the §14 pins *as they were verified* — trixie's `python3-textual` is 2.1.2 and the desktop crash-boots against it (measured), so the two declared dependencies stay declared, the seven transitive wheels of their own closure travel as bytes, and the system Python is never trusted or touched; `/etc/xdg/nhsd/config.json` ships as a root-owned conffile (the site layer §6 always described — §14's open `/etc` question, recorded closed to the XDG path), each user's `~/.config/nhsd/config.json` wins per key, `--config PATH` still replaces everything, and the installed package's boots are proven on a real pty: site defaults applied to a fresh user, user override winning, `--config` skipping the layers, admin conffile edits landing live, and `dpkg -r`/`-P` never going near a user file. And **P23 swept the finished desktop**: one scripted whole-desktop scenario on the real pty at both required `TERM`s — boot, workspace switch, byte-verified copy/move, open-with, search-and-open, replace-all, a vim session resized mid-run (80×24 through a large size and back), apt refresh, dashboard repaint, tray read/clear, the OSC 52 clipboard, the tiled switch, session save, `kill -9`, restore, quit 0 — a bounded 30-minute soak inside the §8/§12 budgets with every ring proven bounded, the §8 interval table re-measured against the shipped defaults, a planted-violation probe proving each architecture guard still bites, and the closure (or honest record) of every integration finding carried from P8–P22 — no new feature, no loosened gate. The final numbers, with their qualifications preserved in `architecture/23-integration-hardening-sweep.md`: the full suite on the delivered tree is green (**1652 tests, `OK`, zero failures**), the scenario passed at both required `TERM`s (one process each), the bounded soak is **SOAK PASS** within the recorded budgets, every guard-probe caught its planted violation, and the packaging integrity checks (`dpkg -V nhsd` silent, pins in both runtimes, MANIFEST/pin guards, the installed boot gate re-passed 9/9) passed on the untouched installed package. The roadmap closing delivers the *plan* only: what P23 deferred and what §13 parked are **not** implemented by it (see *Known limits*).

Architecture is the source of truth. This file is the developer note.

## Environment

Project-local virtualenv at `.venv`, Python 3.13+. Nothing is ever installed into the system Python —
Debian 13 marks it externally-managed (PEP 668), and `--break-system-packages` is not used here.

```
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install textual rich
```

Runtime dependencies are exactly `textual` and `rich`, pinned in `pyproject.toml` to the versions
`architecture.md` §0 was verified against. `.venv/` is gitignored; never commit it. One **optional**
extra exists — `make venv-ide` (`pip install 'textual[syntax]'`) adds the tree-sitter wheels the
NHS IDE highlights with; the desktop runs and the IDE opens plain text without it, and it is not a
declared runtime dependency (§10).

The P22 `.deb` runs the desktop on the **same pinned pair**, but from its own prefix under
`/opt/nhsd` rather than from this venv — never from Debian's system `python3-textual` (2.1.2 in
trixie; the desktop crash-boots against it, measured). See "Debian package & site defaults (P22)"
below for what each route uses.

## Run and test

Commands work with or without activating the venv:

```
make run             # .venv/bin/python -m nhsd
make run-tmux        # the same desktop under the P8 tmux survival wrapper
make test            # .venv/bin/python -m unittest discover -s tests -t .
.venv/bin/python -m unittest          # same suite, bare
```

## CLI

Four flags, no subcommands:

```
nhsd                 # start the desktop
nhsd --help
nhsd --version       # versions + detected colour tier (same source as the About panel); never starts the UI
nhsd --debug         # verbose logging to the cache log file, debug marker in the shell
nhsd --config PATH   # use PATH instead of ~/.config/nhsd/config.json
```

`q` and `ctrl+q` quit. `ctrl+c` is the desktop's **copy** chord (P9): 8.2.8 routes it to the
focused text widget's selection, and with nothing selected Textual answers with a hint rather
than quitting. A second command joins the first in P8:

```
nhsd-tmux            # start the desktop under the tmux survival wrapper (§7, P8)
```

It takes the same flags, and — when tmux is absent or `TMUX` already points at a session — it is
exactly `nhsd`. See "Surviving a dropped session (P8)" below.

## Windows (P1)

Windows live in the desktop area between the panel and the taskbar, and are managed by
`nhsd/wm/manager.py`. Model (`wm/record.py`), view (`wm/window.py`) and rules (`wm/geometry.py`) are
separate; the workspace screen is the broker between them.

| Action | Mouse | Keyboard |
|---|---|---|
| Open any registered app — or any desktop door | — | `ctrl+p`, type a name or an action, `enter` (`esc` cancels) — since C3 R1 the palette answers **apps and actions** (the panel hint says the same) |
| Browse the apps by category | click `◆ start` in the taskbar, then `↑↓`/`enter`/`esc` in the menu | — (post-P23: the menu is the mouse door onto the same registry) |
| Open the Terminal | — | `ctrl+t` — one of the **two** chords a spec still carries after the C2 rulings (2026-12-08) and C4's rail (the other is `?`, for Help); About, System, Files, Editor, Control Panel, Search, Calculator, IDE, Packages and Task Manager open through `ctrl+p`, `◆ start`, or the desktop tiles |
| Calculator: the keys, and its history | click any cell of the 4×5 grid (hover raises it) | digits and `. + - * /` type, `enter` equals, `c`/`esc` clear, `backspace` deletes the entry · `h` toggles the last-ten strip — in memory only, never written (post-release, 2026-12-03) |
| Open NHS IDE (tree + tabs) | `◆ start` → *NHS IDE* | `ctrl+p`, type `NHS IDE` (no chord of its own — post-P23) |
| IDE: new / open / save / save as | click the toolbar chips | `ctrl+s` / `ctrl+j` while the IDE text is focused (`Open` focuses the tree; `enter` opens) |
| IDE: buffers in tabs | click a tab | `ctrl+w` closes the **window** (C3 R4 moved it from buffer-close; `close_buffer` keeps its chip and gained a palette row) · `f4` cycles buffers |
| IDE: run / check / hide output | toolbar chips `Run` / `Check`, dock `x close` | `f8` run · `f9` check (python/bash) · `f10` hide the output dock (stops a live child) |
| IDE: the key list | click `Shortcuts` in the window's bottom row (again, or anywhere outside the panel, closes it) | — (the panel's entries run the same actions as their chords) |
| IDE: find · replace · goto · wrap | — | `ctrl+f` find (or `ctrl+/` — C2 R5 reclaimed the conventional Find key) · `f3` or `ctrl+]` next · `ctrl+^` previous · `ctrl+end` replace · `ctrl+home` goto · `f2` wrap (literal, case-sensitive, no regex — same as the editor) |
| IDE: tree width | — | `[` narrower · `]` wider (±2 cells, clamped 18–64, saved as `ide.tree_width`; the bindings bubble when focus is outside the text area — the editor keeps brackets as text) |
| IDE: AI panel (plan / build) | click the panel header's split button right half (`[~]` / `[+]`) to flip modes | `f5` opens/closes the dock; `ctrl+b` flips **plan** ↔ **build**; the palette has `NHS IDE ▸ AI panel` / `▸ AI mode` rows. **Plan** mode chats about the current file as READ-ONLY context and cannot edit the buffer; **build** mode takes an instruction, shows the model's proposed code in a diff review, and lands it on an explicit `Accept` (or `a`) as ONE `ctrl+z`-reversible insert at the cursor — a document change or a buffer switch since the proposal refuses the apply. The composer sends on `ctrl+g` (`enter` is a newline; a tall paste is named, never cut); `ctrl+l` moves the keyboard to scroll the answer/diff; `esc` closes. Off until Control Panel ▸ AI enables it; the per-mode prompts are `ai.ide_plan_instruction` / `ai.ide_build_instruction`. `f9` is still IDE Check |
| Editor: open / save / save as | — | `ctrl+o` / `ctrl+s` / `ctrl+j` (all while the editor is focused; since C2 R1 `ctrl+s` is the editor's alone — the System rail is gone, so nothing outside the window answers it) |
| Editor: word wrap on/off | — | `f2` while the editor is focused (post-P23; the status line carries the `· wrap` marker) |
| Editor: go to line · find · find next/prev · replace | — | `ctrl+home` · `ctrl+f` or `ctrl+/` (C2 R5: Find reclaimed) · `ctrl+]` next · `ctrl+^` prev · `ctrl+end` (classic control bytes; literal search, no regex) |
| Editor: spellcheck | — | live underlines when system hunspell is installed (Control Panel → Editor; dictionaries from the machine); `f8` on an underlined word asks suggestions |
| Editor: AI region | — | `f9` toggles the chat mode of the **right-docked** region (the multi-line composer sends on `ctrl+g` — `enter` inserts a newline; `ctrl+l` moves the keyboard to the answer so the arrows and page keys scroll it; `Insert` places the answer at the cursor — one undo; `Clear` empties it; the door names itself `AI CHAT` on its frame); one endpoint, either dialect (Ollama or OpenAI-compatible, Control Panel → AI → `protocol`), off until Control Panel → AI enables it; windows below the dock floor decline with a note and the layout never moves; every close lands the keyboard back on the text — no click needed to type |
| Editor: AI inline edit | select text (or park the cursor), press `f5` | the same right-docked region switches to **inline** mode: the multi-line instruction composer sends on `ctrl+g` (`enter` inserts a newline, a pasted multiline ask keeps every line, `esc` closes; typing while it thinks asks nothing); the answer returns in-region as a unified diff — real `Apply`/`Reject` buttons (Apply wears the same primary variant as chat's `Insert`) plus `a`/`r` keys — while the editor keeps every row. One `ctrl+z` reverses an apply; a document change since sending refuses the apply outright; markdown fences are stripped from small-model answers; after `Apply` the caret sits at the END of the applied edit with the keyboard in the text, and `Reject`/a plain close return it exactly where the send captured it. Both keys are editor-local: the editor's `f5`/`f9` reach the editor's region only, and the IDE's `f5` opens a different surface (its own AI panel) while the IDE's `f9` is Check, not this chat shape — see the IDE AI panel row above |
| Editor: menu bar | click `File` / `Edit` / `View` / `AI` in the strip below the title (outside the open sheet, or the open title again, closes it) | `f12` opens/closes — `↑`/`↓` walk entries, `←`/`→` walk menus, `enter` runs, `esc` closes (post-release, 2026-12-06; every entry runs the same action its listed chord runs — the sheet's chords are read from the app's own binding tables, never retyped; narrow windows collapse the strip to a single `Menu` chip, never a cut label; after any close the keyboard is back in the text, no click needed) |
| Switch workspace | click a `[n]` chip in the taskbar's bottom-right cluster | `ctrl+pageup` / `ctrl+pagedown` (the classic-wire pair; C2 R2 retired the kitty-only `alt+1..9` family — the chips are the jump door now) |
| Quit the desktop | — | `q` wherever the keyboard is the desktop's; in a terminal/editor/prompt it is a letter being typed |
| Terminal: run a line (line face) | — | type, `enter`; `ctrl+d`/`exit` ends the shell and the window |
| Terminal: keys to the child (screen face) | — | everything the wire can carry — `tab` completes, arrows obey the child's DECCKM mode |
| Terminal: scroll the held history | — | `shift+pageup` / `shift+pagedown`; `shift+home`/`shift+end` jump, any key returns |
| Run a command in a window | — | `ctrl+r`, type, `enter` (`esc` cancels) |
| Session menu: restart desktop / suspend / reboot / power off | click `⏻ session` in the top panel's right corner (moved there from the taskbar on 2026-12-03) | `ctrl+delete` |
| Focus / raise | click anywhere in the window | `tab` / `shift+tab` |
| Move | drag the title bar | — |
| Resize | drag the bottom-right corner (2-cell zone) | — |
| Close | click `x` in the title bar | `ctrl+w` (C2 R4: also reclaimed *inside* the Files, Search, Packages, Settings, Editor, IDE and Terminal windows, so it closes from a focused text field too) |
| Minimise | click the taskbar button to restore | `ctrl+n` |
| Tile or float this workspace | — | `ctrl+shift+home` (P20; the arrangement is per workspace) |
| Tiling shape: one more / fewer columns | — | `ctrl+shift+pageup` / `ctrl+shift+pagedown` |
| Tiling: swap this window back / forward one cell | — | `ctrl+shift+up` / `ctrl+shift+down` |
| Tiling: cycle every window's cell | — | `ctrl+shift+end` |
| Notification tray: read the history | click `▲ n` in the taskbar | the chip is the shipped door (C2 R3 freed `ctrl+b`; C3 R6 landed the palette row — the `⌗ Notification history` shell entry), `esc` to close |
| Tray: mark row read / all read / clear | `enter` on the row | `enter` row · `a` all · `c` clear |
| Help | `◆ start` → *Help* · palette `? Help` row | `?` opens the Help **app** window — same key, new destination: C4 R1 (2026-12-09) retired the old `?` overlay. Six derived tabs; `1`–`6` pick them inside the window, `esc` parks the keyboard on the tab rail, `ctrl+w` closes |

Notes:

- Minimising sets `display: none`; the window and its state stay mounted (§4).
- Z-order is DOM child order — raising uses `move_child(window, after=...)` (§4: keyword-only).
- Windows are clamped inside the desktop area on drag, resize and terminal resize, so a title bar can
  never be dragged out of reach.
- **Chrome is not content**: dragging a title bar or the corner moves the window and never drags a text
  selection along with it (the title and the `x` declare `ALLOW_SELECT = False`). A drag whose release
  never arrived — a dialog that took the pointer, a dropped byte on the SSH line, a window closed or
  minimised mid-drag — ends at the next press instead of following the mouse for the rest of the
  session, and a window that goes away takes its selection with it (see the 2026-11-23 CHANGELOG line).
- The taskbar lists windows in the order they were opened, not by z-order: click targets must not
  move. `tab` / `shift+tab` walk that same stable order in both directions (§11 P23 — the walk is
  deliberately not the raising z-order, or the backwards leg would ping-pong).
- Active/inactive is shown by border colour, border weight and a `●`/`○`/`-` marker, so it still reads on
  an 8-colour terminal.
- Opening an app that is already open **focuses** its window instead of stacking a second copy (`AppSpec.
  singleton`, answered by `WindowRecord.app_id` in the window manager); closing it lets the next palette
  open build a fresh one (C2 R1 freed the `ctrl+a` rail this sentence once named).
- Taskbar clicks **focus** a window (restoring it if minimised). Clicking the already-active entry does
  nothing — deliberately *not* a minimise toggle; minimise is `ctrl+n`.
- `maximise` is implemented in the model and manager but is **deliberately unbound**: no key or mouse gesture
  is defined for it and none should be invented.
- Window geometry defaults are 48×12 with a 32×8 minimum (`nhsd/wm/geometry.py`) — accepted P1 values,
  recorded with the other confirmed decisions in `architecture.md` §14.


## Data and processes (P2)

Everything that touches the machine outside Python lives in `nhsd/services/`, and apps never read files
or spawn processes themselves (§1). The top panel gains load, free memory and CPU from a `/proc` sample
taken every 2 s (config `system.sample_seconds`; the default moved 3→2 s with the 2026-12-04 System
monitor — one swept clock drives the panel, the System app and the Task Manager's stats strip alike); disk usage is on its
own slower 30 s cadence, off the event loop with a timeout, because a dead NFS mount must not freeze a
desktop.

**Running a command** (`ctrl+r`) is capture-only, and deliberately *not* a shell:

- the typed line becomes an argv list via `shlex`; `shell=True` is never used anywhere in this codebase
  (a test enforces it), so `|`, `>`, `;` and `*` arrive as literal arguments — `htop | less` starts
  `htop` with two arguments;
- `stdin` is `/dev/null` and both pipes are captured, because a child attached to the tty could read the
  user's keystrokes or draw over the desktop. Interactive programs (`vim`, `htop`, a shell) take the
  real terminal instead — the `ctrl+t` path below;
- output is a bounded ring buffer (`launcher.output_lines`, `launcher.output_line_bytes`), control
  characters are stripped before display, and stderr lines are prefixed `[err]`;
- a child runs in its own session, so stopping it signals the whole process group; `SIGTERM` first,
  `SIGKILL` after `launcher.terminate_grace_seconds`;
- a failed launch is visible (notification plus a window saying why), and quitting the desktop kills
  every remaining child — nothing outlives the terminal it was started in.

Notifications (`notify.history_limit`, default 100) are in-app only: no DBus, no `notify-send`, because
over SSH there is no display server to notify (§5). P13 built the other half of that sentence: see
**Notification tray & audit (P13)** below.

**The Terminal window (`ctrl+t`, P7) is a real shell inside NHSD.** It is the desktop's answer to
"open a terminal": an ordinary window — title bar, taskbar button, `ctrl+w`, WM geometry — running
`$SHELL` on a real pty (`pty.openpty()` + `loop.add_reader`), which the shell talks to through
`LauncherService.launch_pty` (argv still executes in exactly one place). Since P11 the window has
two faces, chosen by `terminal.mode`: the **screen model** (default) hands the reader's bytes
verbatim to `nhsd.term.Parser` and paints the model row-for-row through one bounded widget —
full-screen programs like `vim` and `htop` work *as window content*, keys leave as the classic
bytes the child's modes ask for (DECCKM arrows and all), the child is told `xterm-256color` (or
`xterm` on an 8-colour host) and its colours are downgraded to what this terminal can actually
show — truecolour passes through only on a truecolour host, nearest-256 on a 256 host, nearest-16
at the floor, and no raw-RGB escape ever reaches a terminal that cannot show it (P12 verified this
on the real wire at both required `TERM`s), `shift+PageUp` pages a fixed 2000-row scrollback, and a
resize drives `TIOCSWINSZ` and the model's own resize in one step. A program's **OSC 52** (a `vim`
yank, a `printf`) is decoded, validated as untrusted input, and copied onto the user's clipboard
through the *same* bounded seam P9 built (§9: size-capped, never flooded). The P7 **line face** stays
shipped as the config path — output
scrubbed of escape sequences into a bounded log, one line per Enter, `TERM=dumb` for the child —
so cooperative dumb-terminal programs keep exactly the session they had. Both faces share the
lifecycle: when the shell exits the window closes, and closing the window ends the whole process
group — no orphans, no zombies, and every failure (no pty, no program) is a status line plus a
notification, never a lost screen. What P5's 5a suspend path
remains is the service (`run_interactive`, still tested); no desktop UI routes to it, because P7's
terminal must never hand the user's terminal over and hope the program gives it back. The batch path,
its line limits, group-kill discipline and reaping are unchanged.

**Interactive programs (P5's service, P7's door).** The rules above are what make the Terminal
window possible: batch children never touch the tty, so the pty a terminal needs can live inside a
window without the desktop ever going away. The paragraph in this section's P7 half (above) is the
current behaviour; P5's `run_interactive`/`App.suspend` path remains as tested service machinery —
§0's P5 addendum records the measurements behind it — but since P7 no desktop UI routes to it,
because "Selecting Terminal hands the terminal back to the system" is exactly what P7 was told to
end. The batch path, its line limits, group-kill discipline and reaping are unchanged.

**Dependencies did not change in P2.** The measured reason is `docs/psutil-memo.md`: every metric costs
well under a millisecond to read from `/proc`, psutil is not faster even at the per-process tables it
would have been bought for, and the declared set stays `textual` + `rich`.

## Apps and the launcher (P3)

One list decides what the desktop can open: `nhsd/apps/registry.py::APPS`, a tuple of frozen
`AppSpec` records (`id`, `title`, `category`, `glyphs`, `factory`, optional `default_size`/`min_size`,
`singleton`, `workspace`, and — since C1 — `key`, the app's half of its chord). The command palette,
the app-open rails and `DesktopContext.open_app` all read it. After the C2/C4 rulings exactly **two**
specs carry a chord — `terminal` (`ctrl+t`) and `help` (`?`, C4 R1 re-pointing the retired overlay's
key at the app window) — and `tests/test_registry.py`'s both-directions pin keeps the generated rails
and this list in agreement (§3's two places). Adding an application still touches exactly two places —
its own subpackage, which declares its `SPEC`, and one line in that list (`architecture.md` §3). `tests/test_architecture.py`
enforces both halves: the registry and the directories on disk must agree, and nothing outside `apps/`
may name an application at all.

`ctrl+p` opens Textual's palette. Its app commands come from the registry as the **only app-level**
provider (`NhsdApp.COMMANDS`), so what you can type is exactly what is installed; fuzzy matching is
Textual's own (`textual.fuzzy`), not a second search UI. P16 added one *screen-level* provider
("Applications") for discovered `.desktop` entries, and C3 R1 (2026-12-08) amended §14's
"palette = app launcher only": `WorkspaceScreen.COMMANDS` now also carries `ShellActionProvider`
(every desktop-wide door, derived from the `shell/actions.py` registry) and `ContextActionProvider`
(the focused window's own rows) — all screen-level, so the app-level set stays exactly the registry's.
Every row is a door, never an act: `ctrl+r` appears as a palette door to the **existing** run prompt —
the §9 separation stands, because choosing the row opens the same visibly separate prompt the key opens.

Every application receives one object, `nhsd/shell/context.py::DesktopContext` — `app`, `config`,
`launcher`, `system`, `files`, `notify`, `wm` (and P16's `applications`), plus `open_app(id)`,
`launch_application(entry)` and `post_exit(message, …)` for acting on the desktop without importing
the shell. Nothing else is reachable from inside an app window.

Re-use and geometry live in the window manager now: `WindowManager.open_spec(spec, context)` builds the
widget through `spec.factory(context)`, wraps it, positions it with the spec's sizes (clamped into the
desktop as always), and focuses the existing window when the app is a `singleton`. `WindowRecord.app_id`
is what makes that lookup work, and it disappears with the record — so there is no app→window map left to
go stale.

Below the 80×24 floor the palette is switched off (`App.use_command_palette`): `TooSmallScreen` promises
only `q` and `ctrl+q` (P9's key audit fixed the screen's stale `ctrl+c` claim — on 8.2.8 that chord
copies), and a launcher that lists apps it cannot open would be a lie over SSH.

## File manager (P4)

`files` in the palette (or `◆ start`, or its desktop tile) opens the first substantial app: a paged
directory table beside a folders-only tree, on the keyboard (C2 R1 freed the `ctrl+f` rail this
section once named — `ctrl+f` is the Editor/IDE window's own Find since C2 R5).

| Key | What it does |
|---|---|
| `enter` | open — a directory enters it, a file is previewed (bounded read), a link follows its target |
| `backspace` | up one directory |
| `s` | cycle the sort: name ↑ ↓, size ↓ ↑, modified ↓ ↑, type ↑ |
| `r` | refresh the directory and the tree nodes already open |
| `f` / `esc` | filter box (matches the listing already in memory) / clear it |
| `t` | show or hide dot-files |
| `,` `.` | previous / next page |
| `d` | move the selection to the trash — after a confirmation that names the path |
| `n` / `m` | new folder / rename |
| `p` | peek at the selected file's contents (bounded, never an unbounded `open().read()`) |
| `h` | hide or show the navigation tree |
| `[` / `]` | make the sidebar tree narrower / wider by 2 cells — clamped 14–64, saved as `files.tree_width` through the config service |
| `c` / `C` | copy the cursor row's **path** / **name** to the terminal clipboard (P9) |
| `y` | **Copy** the row's file or tree into a prompted directory (bounded resumable worker; P14) |
| `Y` | **Duplicate in place** — same directory, free `(copy)` name; the one mutation that can never collide, so it never asks (P14) |
| `v` | **Move** the row into a prompted directory — one `os.rename`; cross-device is refused (P14) |
| `enter` on a file | **Open in the editor** (P14; links follow their target, directories enter) |
| `O` | **Open with…** — pick a registered app that accepts paths; `enter` is the default app (P14) |
| `?` | this list, inside the window |

Nothing needs the mouse; clicking is a convenience.

Two rules shape it. **A directory listing is data, not widgets**: the scan is bounded by `files.max_entries`
and the table only ever materialises `files.page_rows` of them, and the walk advances in `files.scan_batch`
chunks with a thread hop between each, so a 100,000-entry directory paints progress and keeps answering
keys instead of freezing (`architecture.md` §8, §11 P4). **Changes are confined, reads are not**: browsing
goes anywhere the user can read, but `d`, `n`, `m`, `y`, `v` and `Y` are only permitted at or below `files.root` (default
`$HOME`, and the window starts there). The check compares the written path against the written boundary —
which is what refuses `..` — and the resolved path against the resolved boundary — which is what refuses a
symlink that leaves. `/`, `$HOME` and the boundary itself are never targets. A delete is `os.rename` into
`~/.local/share/nhsd/trash` with a manifest of where it came from; nothing in `nhsd/` deletes recursively,
and `tests/test_architecture.py` parses the package to keep that true.

```
{
  "files": {
    "_boundary_note": "what the file manager may change; reads are never confined",
    "root": "/home/milentius/projects",
    "page_rows": 50,
    "scan_batch": 1000,
    "watch_seconds": 2.0
  }
}
```

`root` must be absolute — a relative value is invalid and is ignored with a warning, exactly like the XDG
variables (§6), because a boundary measured against whatever cwd the desktop happened to start in is not a
boundary. `max_entries` bounds what is *kept* as data; `page_rows` bounds what is *drawn*; a scan that hits
`max_entries` says "2,000/100,000 capped" rather than pretending the directory is small.

## Editor, settings and themes (P6)

**The editor** (`editor` in the palette — C2 R1 freed its `ctrl+l` rail) is textual's `TextArea` — deliberately not a
re-implementation, and deliberately no tree-sitter/LSP/highlighting machinery (§10's trigger is not
pulled). `ctrl+o` opens a path (`~` and relatives expand; a name that does not exist yet opens an empty
buffer and creates on save), `ctrl+s` saves, `ctrl+j` saves as (`ctrl+shift+s` on kitty-protocol terminals too). Saving is **atomic**: the bytes go
to a `.nhsd-save-*` temp file in the destination directory, are fsynced, take the original's
permissions, and `os.replace` over it — a write that fails mid-way costs the temp file, never the user's
original (and a refused §9 boundary check means nothing was even opened for writing). Writes are
confined to `files.root` like every other change; reads are not confined. UTF-8 is strict — files that
are not valid UTF-8 are refused, not opened mangled — and CRLF files keep their endings (normalised in
the buffer, restored on save). A dirty buffer shows `● modified` on its status line, and closing one (`ctrl+w` or the title-bar `x` —
the view reclaims `ctrl+w` from the text widget's cut-word binding with a *priority* binding, the
only way the WM's key can win there; §0 P6 addendum) raises Save / Don't Save / Cancel — Cancel leaves everything
exactly as it was, and so does a failed Save. Big files: a 5 MB / 314k-line file reads on a worker thread and feeds the
document 128 KB at a time with loop yields between, so keys, painting and timers keep running (§8's
discipline, measured against Textual's own 500 ms slow boundary in `tests/test_editor.py`).
P9 gave it the clipboard: `ctrl+c` copies the exact selection — newlines, whitespace, Unicode —
through the bounded OSC 52 seam, and the `ctrl+x` cut asks the size question *before* deleting
(the framework cuts first; a refused over-cap cut would have eaten the text, so the view reclaims
the chord with a priority guard, the same P6 mechanism as `ctrl+w`).
P18 made it usable on a file bigger than one screen: **go to line/column** (`ctrl+home`), **find** and
**find next/previous** (`ctrl+/`, then `ctrl+^` / `ctrl+]`, wrapping at both document edges with an
honest "not found"), and **replace** — one occurrence or all of them (`ctrl+end`, then the existing
prompt/choice dialogs; the replace-all count is reported through the one notification channel). Search
is **literal** (no regex — a user pattern is unbounded backtracking a worker cannot time-box, so it
stays a recorded future step); the query and replacement are treated as data end to end, never markup
or an expression. Find and go-to only move the cursor/selection, so they never dirty; a replacement
that changes the buffer dirties exactly like typing (and one that changes nothing does not dirty).
Under the P6 hot-path rule, search reads the cached line store (never a whole-document join) and
replace-all runs in bounded hops so a 5 MB file stays responsive (measured against Textual's own
`SLOW_THRESHOLD` in `tests/test_editor.py`, with a paired control proving the gate bites and a
regression guard that fails if the search bypasses the adapter).

Post-P23 added **word wrap**: `f2` (a key bound at neither layer — the text widget owns f5/f6/f7 but
not f2, so it bubbles from the focused `TextArea` to the view) flips Textual's own `soft_wrap`
reactive — no second wrapping engine, and the adapter's height cache invalidates with the wrap. The
status line carries a `· wrap` marker while it is on, and a flip is not an edit: it never dirties the
buffer (§6).

Post-P23 also added **live spellcheck** (Phase A of the AI integration, designed in
`docs/ai-integration.md`): with the system `hunspell` installed (a debian `Recommends`, like tmux —
the desktop runs fine without it), every settled pause in the editor runs one bounded one-shot
`hunspell -l` against a tmpfs snapshot of the **current buffer** — unsaved edits included — through
`LauncherService`, and misspellings come back as straight red underlines painted at
`TextArea.get_line`, Textual's documented styling seam. Nothing waits on the check: it is debounced,
exclusive (one in flight per buffer), size-capped, timeout-killed, and every failure mode — missing
binary, missing dictionary, no tmpfs, stalled child, oversized file — degrades to no squiggles plus
one status line. `f8` on an underlined word asks hunspell for suggestions (proper-noun and
multi-word artefacts filtered) and replaces through the same edit door as typing, so it dirties and
undoes normally. The controls live in the Control Panel's **Editor** category (the spelling pair is
part of the editor's own defaults — dictionary checks are not AI), read live: enable/disable (the
toggle removes squiggles from open windows without a restart) and the dictionary, cycled over
`auto` plus the dictionaries actually installed on the box, discovered the same way theme files
are (§6). No LLM, no network, no new dependency in the
Python sense — hunspell is the machine's own.

And §11 Phase B1 added the **local AI chat panel**: `f9` toggles a shared panel region inside the
editor window (`widgets/ai_chat.py` — one widget, outside both app packages by design, so the
later IDE pane re-uses it): one multi-line prompt composer (since 2026-12-19 it sends on
`ctrl+g` — `enter` is a newline, and a paste keeps every line instead of being cut at the first
one), one SCROLLABLE answer area (`ctrl+l` moves the keyboard there; arrows and page keys do the
rest), and exactly `Insert` and `Clear`.
The transport is `services/ai.py` — stdlib `urllib.request` to **one** endpoint, one POST, one
complete answer (no streaming yet), run on a worker thread so the desktop never waits on a socket;
since chunk AI-1 that endpoint can be asked in either of two dialects — `ollama` (the default:
`/api/tags`, `/api/chat`) or `openai` (`/v1/models`, `/v1/chat/completions`) — chosen by
Control Panel → AI → `protocol`, with one transport and one model behind both;
every failure is a one-line note in the panel — assistant off, endpoint unreachable, model
missing, request timed out — never a traceback, never a dialog. `Insert` places the answer at the
cursor through the same edit door typing uses (it dirties and **undoes as one step**, and offsets
hold in multibyte text). Below the panel's own size floor `f9` declines with one notification
naming the fix instead of overlaying anything; a shrinking window closes the panel, never the
text. Nothing the feature carries — prompt, answer, URL — is ever written to disk or logged,
credentials never travel in the URL (the validator refuses that shape), and the `api_key` bearer
token is sent on the `openai` dialect only and never logged, and the assistant ships
**off**: Control Panel → AI turns it on, and clicking the model row opens a **picker** over the
names the endpoint itself reports — verbatim from `/api/tags`, or `/v1/models` on the OpenAI
dialect (a bounded wait line shows while
it probes; an offline or empty endpoint falls back to free text with the reason on one line),
§6's discovery rule, third application. Spellcheck's default also flipped **off** in
this change, so a first-time clone opens without red underlines.

And §11 Phase B2 opened the **inline edit** door and Phase E gave it its right home: `f5`
docks one AI region to the RIGHT of the text (`widgets/ai_region.py`, a column whose FLOOR is
`REGION_MIN_COLS` = 40 and whose width is 35 % of the window above it — chunk AI-4, 2026-12-30:
the bigger the window, the bigger the dock, and the text area beside it still grows too; outside
the app package like the chat panel, and the IDE ships its own copy rather than importing it —
owner ruling IDE-AI-1) with two modes — `f5` inline, `f9` chat, same key closes, `esc` closes. The
instruction composer sends on `ctrl+g` (chunk AI-2, 2026-12-19: `enter` inserts a newline and a
pasted multiline instruction keeps every line — the old single-line field cut it at the first
one, silently); the request runs on its own worker through the unchanged
`services/ai.py` door (system instruction + the range framed as data, 60 s bound) while the
editor keeps working; the answer is never inserted automatically — it lands as an in-region
unified diff (`difflib`) with whole-labelled `Apply`/`Reject` buttons plus `a`/`r` keys while
the region holds the keyboard. Apply re-checks the revision pin against the live document and
refuses on any drift, naming the re-invoke; unchanged, it is one `TextArea.replace` — one
undo, dirty like a keystroke. The dock takes COLUMNS and never rows: the editor keeps its
exact height, below the floors opening refuses with one notification and nothing moves, and
no control can ever paint unlabeled — the button row reserves the full three-row Button box,
the defect that closed B1's panel band and motivated this chunk (§0g's investigation record;
`tests/test_ai_region.py` sweeps every supported width). Chunk F closed the dock's focus story:
both close paths run ONE shared hand-back (`EditorView._hand_back_keyboard`) BEFORE the dock is
hidden — pre-fix a chat close could drop Textual's focus entirely and the window answered no key
at all, while an inline close parked it on the hidden diff scroll — and every decision carries an
explicit caret rule: Apply lands the keyboard in the text with the caret at the end of the applied
edit (continuous flow), Reject and a plain close restore it exactly to the send-time capture
point. Apply is a `primary` button like `Insert` (owner: one variant per decision class), and
`tests/test_ai_region.py::RegionKeyboardSurvivalTest` pins that after EVERY open/close/switch
path — headless and over a real pty — the next f5/f9 still reaches the editor and printables
still land in the buffer. AI-2 re-earned those pins through the new composer (f5/f9/f12/escape
bubble from a focused `TextArea`, the raw send byte 0x07 fires the door on the wire, a terminal
child still receives it) and added the answer-area tour: `ctrl+l` into the scroll pane, `q`
there cannot quit the desktop, and the doors still close from inside it.

Post-release (2026-12-06) the editor also grew a **menu bar**: one row under the title with
`File` `Edit` `View` `AI`, clickable by mouse and opened by `f12` (arrows walk, enter runs,
`esc` closes, the same key or an outside click puts it away). It is a second door to exactly
the actions the chords already run — Save is `ctrl+s` is the `File ▸ Save` entry, all of them
the same methods — and the chords printed on the sheets are read back from the app's own
binding tables, never retyped, so the menu cannot advertise a key the editor does not answer.
The menus are overlay sheets (the IDE's Shortcuts-panel dismissal pattern, adapted into the
shared `widgets/menubar.py`): the strip itself stays live under them, a click outside lands
on the dismissal sheet and touches nothing beneath it, and every close hands the keyboard back
to the text exactly as the AI region's do. The strip collapses to a single `Menu` chip on
narrow windows — whole labels or none, never a cut word — and costs the window one row: the
dock's floor moved 72×14 → 72×15 and the default 76×18 → 76×19 so the text keeps its thirteen
rows (`tests/test_menubar.py`, incl. the raw-`ESC[24~` pty leg; record in
`architecture/development-notes.md`).

**Settings — the Control Panel** (registry id `settings`; C2 R1 freed its `ctrl+g` rail, the palette and
start menu are its doors) is the config schema wearing a
UI (§6: "the settings app is the primary editor"). Post-P23 it is a panel, not a list: a category
rail on the left — **General**, **Appearance**, **Desktop**, **Files**, **Search**, **Editor**,
**IDE**, **System**, and an **AI** section (the local provider rows since §11 Phase B1 — spelling
lives in the **Editor** category) — and one category's slice of the schema on the
right, arrows browsing categories with the pane following, digits 1–9 jumping, `f6` moving the
keyboard between rail and rows, `tab` deliberately left to the window manager's cycle. The panel
opens on General; leaving a category mid-list and returning restores the cursor. `categories.py`
maps `section.key` → category, and a test pins the partition: every schema field appears in exactly
one category (mirrored `launcher.terminal_mode` included), so nothing was lost to the redesign and
nothing shows twice — a future application adds one config section and one category line. Each
category's pane is an aligned **table** — `Setting │ Value │ Applies │ State` — where every column
is cell arithmetic: names, values and the narrow right-aligned State area sit at fixed positions,
values truncate to their cells, and a pane too narrow for the tag column drops it and goes
glyph-free before anything wraps (the grid separator is one module constant, so the future
borderless style — separators the colour of the background — moves no column by a cell). Each
group heads itself with a subtle `dim` rule spanning the table and its underlined name directly
below — heading chrome, not grid chrome: hide the grid and the rules stay. The
State marker reads a value's *origin*: empty for the schema default, `*` when the current value
*is* one of the setting's included alternatives (a flipped boolean, an enum word like `tiled` or
`line`, a theme whose file ships in `nhsd/themes/`), and `-` when it is user-authored — a typed
number, path, colour, or a theme answered by a file in `~/.config/nhsd/themes/`; a user file
shadowing even the default name reads `-`, because origin outranks comparison. The markers are
derived from the live config against the defaults (the same diff `ConfigService.save()` writes),
so no second store exists and the indicators survive closing the panel, restarting the desktop,
and hand-edits of the file. The panel itself carries no legend for these symbols — the Help app (C4)
documents keys, not the panel's origin markers, so this paragraph is their only
documentation. `enter` (or a left-click) edits: booleans flip, enumerations
cycle, integers/floats/paths/colours get the existing prompt dialog, theme lines select. A
**right-click** on a `*` or `-` row opens the house `ConfirmScreen` naming the key, the current
value and the default it would restore: `y`/`enter` resets through the one apply path (the marker
clears and the key leaves the config file), `n`/`esc` changes nothing, and right-clicking a
default row, a header, or an unselected theme line does nothing at all. A value
is validated by the same `settings.validate()` that guards boot, so a refused edit changes nothing and
the config file can never hold what the loader would reject; writes go only through
`ConfigService.save()` — overrides only, atomic, `0600`. Each row is tagged with when its change
takes effect: **live** (clock/sweep intervals re-arm and the theme repaints on `config.changed`; the
files/launcher/system cadences and the size floor are re-read per use; the editor's **spelling**
pair applies to open windows the same way), **new window** / **new
launch** (an existing object holds its old value — Files page size, per-launch output caps, and the
editor/IDE faces, which those windows read when they build), or **restart** (panel show-* toggles
are composed once; the notification history is a fixed-length deque). The status line names the
detected terminal capability and the config path. The `editor` and `ide` sections are the panel's
own application defaults — the text area's wrap, line numbers and ink/ground, the editor's
spellcheck pair, the IDE's tree, wrap,
line numbers and highlighting — read by their windows (the spelling settings live, via
`config.changed`; the face settings at construction) and *never* by the desktop:
green-on-black in the editor is not a theme change, and no editor colour can repaint a panel (§4 of
the redesign). The **AI** category carries real settings since §11 Phase B1: **enable** (off by default — with it
off, nothing in the desktop touches the network, and the panel proves that with a transport that
fails the test if called), the **endpoint URL** (`http(s)://host[:port]`; the validator refuses
credentials outright, so they can never reach a log line or an error string), the **dialect**
(`protocol`: cycles `ollama` → `openai`, chunk AI-1 — which path, which body shape and whether a
bearer token is sent at all; the default is Ollama and a third word is refused at validation),
and the **model** —
cycled over the names discovered from the endpoint itself when it answers: `/api/tags` on the
Ollama dialect, `/v1/models` on the OpenAI one, the same picker either way (probed off
the loop when the panel opens), free text when it does not; never a hardcoded list (§6, third
application). `api_key` is a row since AI-1 — it earned one the day `services/ai.py` began sending
it, as `Authorization: Bearer …` on the `openai` dialect only, and never on `ollama`. The panel has
no masked-entry control, so the token is an ordinary string row; nothing writes it for you, the
presets export/import doors still refuse it in and out (§9), and it never reaches a log line. What
the pane's info lines still
defer: streaming, conversation history, and the IDE panel.

**Themes are files.** The service (`services/theme.py`) discovers `nhsd/themes/*.json` (built-ins) and
`~/.config/nhsd/themes/*.json` (yours; same name wins), each a flat JSON map of semantic colour names —
Textual's own roles (`primary`, `surface`, `panel`, `foreground`, …), the same names the desktop's CSS
already reads through `$variables` — with a second `ansi` map for the downgrade. Five built-ins ship:
the house pair (`nhsd-night`, `nhsd-day`) plus `monokai`, `solarized-dark` and `solarized-light`, each
written with the same ANSI-map discipline so an 8-colour session keeps the terminal's own palette.
Capability comes from
Rich's detection (`TERM` *and* `COLORTERM`, never `TERM`'s name alone): at 256 colours or truecolour the
`colors` map is used; below that the theme is rebuilt `ansi=True` from the ANSI table — so a plain
`TERM=xterm` session gets the terminal's own eight colours by name, and no raw RGB escape sequence ever
reaches it (the pty harness asserts exactly that, at both required `TERM`s). `theme.name` switches live
(no restart, no polling); `theme.color_system` forces a tier when a terminal lies. A malformed theme
file is skipped with a notification, and an unknown configured name falls back to `nhsd-night` — a bad
file never bricks the only UI (§6). The Control Panel's Appearance category is the door to all of this:
it lists every discovered file with a swatch built from the theme's *own* `theme_for(capability)` answer
(so what the picker shows is what the desktop paints — hex at full colour, ANSI names at 8-colour, plain
text where colour cannot be promised), rescans the directories when the panel opens — so a custom theme
is one JSON file in `~/.config/nhsd/themes/` deep, visible the moment the panel reopens — and names that
directory at the bottom of the pane.

## Workspaces, sessions and the terminal (P7)

**Workspaces** are §4's model, and the window manager owns them: `shell.workspaces` (default 2,
configurable 1–4, live), every `WindowRecord` carries its workspace, `WindowManager.switch_workspace`
swaps which set is *visible*, and focus is remembered per workspace. A window on another workspace
keeps its geometry, its app state and its child processes, because hiding is `display: none` (the
same mechanism as minimise), not an unmount — measured on 8.2.8: `remove()` is terminal and a
re-mount cannot restore a window's composed children, so unmount-on-switch would destroy exactly
what switching promises to keep (§0 P7 addendum). The taskbar shows the active workspace's windows
plus a `ws 1/2` marker; the classic-wire pair — `ctrl+pageup` / `ctrl+pagedown` — works over plain
xterm (§0 P6's key lesson
again; C2 R2 retired the kitty-protocol-only `alt+1..9` jumps and the taskbar `[n]` chips took the
door). `AppSpec.workspace` pins an app to a workspace. Since the 2026-12-01 enhancement the strip
also carries the **workspace switcher** at the bottom-right: one entry per workspace showing its
number, the current one bracketed so the state reads without colour, every entry holding the same
three cells (padded number on the others, fixed 2026-12-04) so a switch moves the marker but never
a chip — the row does not re-layout on switching — and a click runs exactly the keyboard action
(`[1]  2 ` in the default two-workspace
desktop; `workspace.*` settings, live). The
`?` opens the Help **app** window (C4 R1: the overlay's chord, re-pointed at a registered app), and
its key table is *derived* through `shell/actions.py:table()` — the derivation the retired overlay
owned, moved onto the spine. The hand-typed list is how a working feature once advertised `alt+2` to
terminals that cannot send that chord.

**The session file** answers "what survives quitting": `~/.local/state/nhsd/session.json` — the
*state* root, never the config one, and deleting it is the documented recovery (§6). The shell
writes it when a quit is decided (`q`, `ctrl+q`, SIGHUP/SIGTERM, the veto's "yes") and on every
change through a 2-second debounce, atomically (§6: temp + `os.replace`, mode 0600). It records
the open workspace, each registered window's app id, workspace, geometry, minimise/maximised state
and focus, plus (P20, `version` 2) a `layouts` entry for any workspace whose arrangement or grid
shape differs from `shell.layout` — and on a tiled workspace the geometry it records is the
*floating* rectangle each window returns to, because the grid itself is recomputed from whatever
terminal it boots into. Nothing deviating, nothing written: a floating desktop still produces
exactly P7's three keys, and a pre-P20 file still loads with no warning. Plus whatever an
application's own `save_state()` hands back: the editor's path, cursor
and — when a dirty buffer fits the size cap — its text; a clean buffer stores only its path; a
launched command's window stores nothing, because a launch is run data, not an installed
application (§3); a terminal comes back as a fresh shell, never a resurrected process. Restore
opens every window through the registry door, clamps saved geometry into the live terminal, skips
stale app ids and unsaveable dirty buffers *with* a notification each, and never bricks the
desktop: a malformed session file means an empty session plus warnings, exactly like a malformed
config (§6). Quitting with unsavable dirty changes stops and names them first — one shutdown path,
one veto, and signals skip it (§7: a dropped link has nobody to answer).

**Lifecycle hooks** stay the minimal duck-typed set §3 sketches: `close_requested()` (P6) guards a
window's close, `on_app_close()` fires only on that one close path (a workspace hide is not a
close), and `save_state()`/`load_state(dict)` carry the serializable slice. An app that implements
none of them is still restored as a plain window. The shell asks these questions of any body and
never names an application to do it.

## Surviving a dropped session (P8)

`architecture.md` §7 treats the terminal as an unreliable network device, and P8 ships its two
survival halves plus the power verbs §7's "graceful session end" asks for.

**Run it under `nhsd-tmux`.** The second declared command is §7 mitigation 1 as written —
`exec tmux new-session -A -s nhsd -- nhsd` — run *only when tmux exists and we are not already
inside tmux*; every other case simply starts nhsd (no tmux, or a re-run inside the session, must
never nest or fail). `nhsd-tmux`, `make run-tmux`, or
`.venv/bin/python -m nhsd.tmux_wrapper` all start the desktop inside the tmux session named
`nhsd`; the wrapper passes your flags through, and the desktop command it hands tmux is *this
interpreter* (`sys.executable -m nhsd`), because §14's consequence 9 outranks a PATH lookup
inside a tmux server you do not own.

```
nhsd-tmux                     # or: make run-tmux
```

A dropped SSH link now costs you the *client*, not the desktop: the tmux server keeps nhsd
running, and `nhsd-tmux` again (or `tmux attach -t nhsd`) re-joins the live desktop — windows,
workspaces, running children, all of it, with no session file involved. The manual command
`tmux new-session -A -s nhsd -- nhsd` still does exactly the same thing, and client-side
`ServerAliveInterval 30` / `ServerAliveCountMax 3` in `~/.ssh/config` stops NAT from dropping
an idle link in the first place. On the wire: `Ctrl-b d` detaches (client exits 0, desktop
untouched); re-running the wrapper attaches again. Nothing in nhsd automates reconnect — §7
decides the client owns the link.

**Restart desktop** (`architecture.md` §11 P8): `ctrl+delete` — or the top panel's `⏻ session`
door (the button moved up from the taskbar on 2026-12-03, owner decision recorded in
`architecture/development-notes.md`: a machine-power door does not belong one stray click from
the window buttons) — opens a session menu whose first option is *Restart the desktop*. The
mechanism is the existing single shutdown path with one remembered answer: the session save runs
on the decision
(the P7 veto still asks first if a dirty buffer cannot ride the file; saying "no" cancels the
restart too), `nhsd` exits cleanly with the terminal restored, and the launch path then re-execs
itself — fresh interpreter, same tty, windows restored from the session file. It kills nothing:
not your shell, not the SSH session, and under the wrapper not even the tmux session. It is
deliberately *not* a palette entry — the palette lists apps (§14 P3) and a restart is not one.

**Power actions** — Suspend (`loginctl suspend`), Reboot (`systemctl reboot`), Power off
(`systemctl poweroff`) — are built as argv lists in `services/launcher.py` and executed by the
launcher like any other child, exactly §9's rules: never `shell=True`, never elevated, never a
password prompt. The confirmation dialog *names the machine* (§7) — "Reboot sbc-four? this SSH
session and every window on it end with it…" — and when polkit refuses, the notification prints
the exact command for you to run yourself. No retry loop, no crash, desktop stays up and keeps
taking keys. (P9 shipped the clipboard seam the command was promised to; copying a printed
command out of a toast needed the notification history to grow an action — P13 shipped that history and its `▲ n` tray; wiring a copy-from-history gesture is a later phase's, not here.)

## Orphan containment (post-P23, 2026-11-28/29)

§7's rule — the terminal dies, the desktop exits with its last state saved — is now enforced at
every layer it failed in the field. **In-process:** `nhsd/driver.py` corrects two Textual 8.2.8
behaviours: stdin EOF ends the driver's input loop (a destroyed terminal used to burn one core
per input thread forever), and an unbalanced `SIGCONT` — any second start, even one that
followed no stop — can no longer leak a duplicate writer+input thread pair. A terminal that
dies without delivering SIGHUP now routes nhsd through its own single shutdown path: session
saved, terminal restored, exit 0. **At the kernel:** every child the launcher spawns carries
`PR_SET_PDEATHSIG`, so even a desktop killed outright (SIGKILL, OOM) leaves no `sleep`, no
shell, no `htop` behind. **At startup:** a previous instance whose identity nhsd can *prove*
from its own private record — and whose pts is verifiably destroyed — is sent one SIGTERM as
part of the next boot's housekeeping; a second desktop on a live terminal is never touched, and
nothing is ever matched by name. This is hygiene, not survival: **over SSH the answer stays
`nhsd-tmux`** — under the wrapper a dropped link costs the client, and none of the above has to
fire. (The driver seam retires when upstream Textual ships both fixes — §14's exact pin makes
that visible at the upgrade, not after it; the lifecycle tests stay either way: they pin nhsd's
contract, not 8.2.8's.)

## Notification tray & audit (P13)

§5's history finally has the shell half: a **taskbar tray chip** and a
**history modal**, plus the two audit gaps §9 and §7 left open.

- **The chip** (`▲ n`, second in the taskbar — the post-P23 `◆ start` chip now leads the row,
  and the 2026-10-18 layout refactor moved the tray itself to the row's *right* end, beside the
  clock; it is still a text chip, never an icon):
  `n` is the unread count from `NotifyService` —
  filled marker when something waits, hollow (`△ 0`) when the history is read or empty; the
  affordance never moves. It repaints through the existing `notifications_changed` signal and
  writes nothing when the count did not change (§8 diff-before-update); there is **no new
  timer** — the clock and the system sweep remain the only intervals, asserted by
  `tests/test_architecture.py` and a tick-counting regression in `tests/test_tray.py`.
- **Entry points**: the `▲ n` chip opens the history (`NotificationHistoryScreen`, a `ModalScreen` —
  §4's true-overlay rule, focus returns where it was on close); the `⌗ Notification history` palette
  row (C3 R6) is the keyboard door since C2 R3 freed the `ctrl+b` chord P13 shipped with. The palette
  no longer lists only the registry's apps — C3 R1 amended §14's launcher-only reading (the rulings
  table records it) — but every row stays a door, never an act.
- **History semantics** — tested where the state lives (`services/notify.py`): the view lists
  the bounded history newest-first with severity as a word (`error`/`warning`/`info`) and
  ●/○ unread markers; `enter` marks the highlighted row read, `a` marks every *held* row read
  (history kept — "read" is not "cleared"), `c` clears the history and its unread flags
  together. Clearing can never swallow a later notification: ids climb past a clear and the
  next push arrives flagged unread like any other. Eviction evicts unread state with the entry,
  so the count never advertises what the bounded deque dropped.
- **Boot notifications ride the same tray**: P7's restore warnings (torn session file, skipped
  stale windows) are ordinary pushes, so they appear in the history and in the chip's count —
  no parallel channel, no boot-specific UI.
- **About panel — audit closeout (§9)**: the *actual* `DirectoryWatch` state — each open Files
  window's watched path, read from `FileMonitor`'s own set through a generic per-window hook —
  is listed under "Watched directories", alongside the existing config/state/cache/data paths
  and running children. The panel labels itself for what it is: the desktop's own read-out of
  what it touches, **not** an OS security boundary.
- **About panel — live capabilities (§7, in-app and no new CLI flag)**: the detected colour
  tier (the same `detect_capability` call `--version` prints — one source of truth; `--version`
  now names that tier directly), mouse capability from the terminal's own terminfo (`kmous` via
  stdlib `curses`, `SGR`/legacy/none/unknown as measured), synchronized output (DEC 2026:
  answered / not negotiated headless / not confirmed on the wire), and `TERM`/`COLORTERM` as
  the desktop's environment actually carries them (control-stripped for display). Open Terminal
  windows add their *child's* claim — `TERM=<tier>` for the screen face, `TERM=dumb` for the
  line face — labelled as the configured child environment, never conflated with the host's.

DBus / notification-daemon integration, toasts or animations, and any tray-icon protocol stay
**parked** (§5's reasoning stands: over SSH there is no display server to notify; the in-app
path is now the complete one).

## Clipboard (P9)

Text leaves the desktop for the user's terminal clipboard over **OSC 52** — one escape sequence per
copy, written through Textual's own output channel (`App._driver.write`, the same seam 8.2.8's
built-in clipboard writer uses), never `print`/`sys.stdout` (Textual owns the terminal, §0). The
encoder lives in `nhsd/util/osc52.py`: pure stdlib base64, UTF-8 with `surrogateescape` so an
undecodable filename byte in is that byte out, and framing `ESC ] 52 ; c ; <base64> ST`. One seam
guards every emitter — an architecture test greps the package to prove no second one exists.

- **Copy sources, in order of what 8.2.8's real selection APIs back** (the full investigation is
  recorded in `architecture/09-clipboard.md`): Files `c`/`C` copy the cursor row's path/name (the
  table is *not* text-selectable in 8.2.8 — `ALLOW_SELECT = False` — so this uses the row cursor,
  not an invented drag layer); the editor copies `TextArea.selected_text` — exact bytes, newlines
  and Unicode intact, empty selection copies nothing; any focused `Input` (prompts, filters)
  copies its selection; mouse-drag selection over ordinary text (`Static` content) copies through
  the screen's own `ctrl+c` — all of it the same capped sequence.
- **`ctrl+c` is copy now, and it is honest about it.** The driver clears `ISIG`, so the classic
  wire's 0x03 byte reaches the focused widget as a keystroke (pty-proven, like every chord here);
  with nothing selected Textual's system binding answers with a quit *hint*. `q`/`ctrl+q` quit.
- **The payload is bounded: 64 KiB of UTF-8** (`MAX_CLIPBOARD_BYTES`), the same cap class as P7's
  session text. Over it: **refused whole** — never truncated, because half a selection appearing
  in the clipboard is the surprise §11 forbids. The refusal is notified by *size* ("Selection is
  65,553 bytes; the clipboard carries at most 65,536"), never by content, and the editor's guarded
  cut refuses *before* the buffer changes.
- **Paste is not a mechanism here** (§11's own rule): the driver enables bracketed paste, the
  terminal sends `\x1b[200~…\x1b[201~`, and the text lands in whatever widget has focus, as typed
  input. Nothing polls, nothing queries the clipboard back, no daemon, no X11/Wayland — and no
  third dependency. Clipboard contents flow to the wire and nowhere else: not the session file,
  not logs, not notification bodies.

## Global file search (P15)

`search` in the palette (or `◆ start` — C2 R1 freed the `ctrl+backslash` rail this window shipped
with) opens the search window: a query box over a
background index of file and directory **names and paths** — not contents — under configured
roots. This is the "where is that file?" answer for an SSH session: no `find`, no second
terminal, no new dependency (`sqlite3` is stdlib, taken because §10's "only if history/search
demands an index" condition is now met).

| Key | What it does |
|---|---|
| *(type)* | the query — fuzzy subsequence over names first, paths as the discounted fallback |
| `enter` (in the box) / `down` / `up` | cross into the results table |
| `enter` (on a row) | open a file through P14's registry door; **list** a directory inside this window (the query resets; `backspace` returns) |
| `O` | **Open with…** — the same registry path-opener list Files shows (P14) |
| `r` | re-plan: re-queue interrupted roots, refresh ready ones by bounded delta — never an unconditional full rewalk |
| `,` `.` | previous / next page (`search.page_rows` rows drawn at a time) |
| `f` / `esc` | focus the query box / clear query, then walk focus box → results → box |
| `c` | copy the selected row's path to the terminal clipboard (P9) |
| `?` | the key list, inside the window |

Two rules shape it. **The index is cache** (§6): `~/.cache/nhsd/search/index.sqlite3`, a
0700 directory, disposable by definition — deleting it recovers to a clean slate; a corrupt
file or a schema this build does not understand is deleted-and-rebuilt by the service itself,
with one notification saying so and no crash. Nothing user-visible lives there, so nothing
user-visible is ever lost with it. **The walk is P4's discipline across directories** (§8):
one open `scandir` per worker hop, rows written to SQLite inside the hop that enumerated them
and then dropped, breadth-first and name-sorted, capped by `search.max_entries` — a capped
walk reports `truncated`, never a fake "ready". `tests/test_searchperf.py` enforces the
100,000-path cold gate on this box (measured across runs: 7–15 s wall against a 30 s budget,
p95 loop overshoot 11–33 ms against Textual's own 500 ms boundary, peak-RSS growth ~7.6 MiB,
cache file 59.5 MB) with its paired blocking-loop control, and the warm-query battery its own
400 ms p95 (median ~60 ms) plus a 120 ms per-rank-chunk budget.

Refresh is **event-driven where possible, on-demand elsewhere, never periodic** (§8's
"listing: on demand + on notification" rule): each configured root, and the directory being
browsed, holds one §11 P4 `DirectoryWatch` while the window is open; a notification refreshes
that one directory level against the index (a removed directory takes its whole subtree with
it through the indexed `parent` chain), and events during running work coalesce into one pass
at its end. What the mtime watcher cannot see — changes deeper than one level under a root
not being browsed — lands on `r`, on opening the window, or on the next browse; no timer ever
re-walks a tree.

```
{
  "search": {
    "_roots_note": "colon-separated absolute dirs, like $PATH; empty = $HOME. `/` is never accepted.",
    "roots": "/home/milentius/projects:/home/milentius/Documents",
    "max_entries": 100000,
    "candidates": 2000,
    "page_rows": 25,
    "max_depth": 24
  }
}
```

`roots` items are validated before anything walks them: relative items, `/`, symlink-loop or
missing roots, plain files, and anything inside nhsd's cache or the trash are refused with a
warning (the refusal words reach the notification history), nested roots collapse
outer-wins, and at most eight are accepted — each watched root costs one `os.stat` per
watcher tick and that budget is the phase's, not unbounded. `max_entries` caps stored paths;
`candidates` caps what the `LIKE` subsequence pre-filter may hand to `textual.fuzzy` for one
query (ranking cost is linear in it — which is why it is a setting); `page_rows` bounds the
drawn table (§8: hits are data, never one widget each); `max_depth` bounds recursion below
each root. Symlinks are indexed as entries and never descended — the one rule that makes
traversal loops unrepresentable and §9's boundary impossible to leak through. Names that are
not valid UTF-8 are skipped and counted; the file manager still browses them.

**Deliberately excluded, recorded not dropped:** file-*content* search and SQLite FTS (the
§13 option splits into its own phase if a real need appears), `locate`/`plocate`/`updatedb`
subprocess dependencies, indexing anything outside the configured roots, multi-user
indexing, periodic full rewalks, and any second search UI — the palette stays the app
launcher, this stays the file finder, and both read the one registry (§3).

## Desktop application discovery (P16)

The palette grows a **second, separate provider — "Applications"** — listing the machine's own
`.desktop` entries as launchable items, read with a stdlib parser (no freedesktop library, §10).
This is "let the desktop see the machine" without turning it into a plugin system: first-party
apps stay the P3 registry's alone, discovered programs are *runtime data*, and `NhsdApp.COMMANDS`
is still exactly `{AppCommandProvider}` — the new provider is registered on the workspace screen,
so no first-party behaviour or test changes.

| What | Rule |
|---|---|
| **Where** | `~/.local/share/applications` (from `$XDG_DATA_HOME`) first, then `$XDG_DATA_DIRS` (default `/usr/local/share:/usr/share`) + `applications`. Missing/unreadable roots are skipped, not errors. One directory level — no menu-subtree walk. |
| **Precedence** | the desktop id (filename minus `.desktop`) is claimed by the highest-precedence root: a user entry shadows the system one, the first data dir wins over later ones, and each id appears exactly once. |
| **Keys** | a documented subset — `Name`, `Exec`, `TryExec`, `Icon`, `Categories`, `Terminal`, `NoDisplay`, `Hidden` — read from the `[Desktop Entry]` group only (a `[Desktop Action]` second `Exec` never overwrites the real one). Unknown keys are harmless. |
| **Skip** | `Hidden=true`/`NoDisplay=true`; a missing/empty `Name` or `Exec`; and a `TryExec` that is not a runnable program (resolved by `PATH`/path semantics — and **never executed**, which a probe test proves by a marker file that never appears). |
| **Icons** | the `Icon` name and categories map to **one text glyph** (`▸_`, `✎`, `◍`, `⚙`, …, default `◇`); no image is opened or decoded (§10 refuses pillow). |

**`Exec` is parsed, never evaluated — the safety boundary.** A `.desktop` `Exec` is *not* a shell
command, so it is turned into an argument vector by a dedicated desktop-entry grammar (spec
quoting, the eight documented backslash escapes, `%%`, and field codes recognised even inside
quotes as whole arguments), not by `shlex`/a shell. Field codes expand **at launch time**:
`%f %F %u %U` take real file/URL context — and a palette launch supplies none, so the spec's rule
is removal (NHSD never invents a target path or reinterprets a URL as a command); `%i` is the
documented `--icon <name>` pair (a path icon expands to nothing); `%c`/`%k` stay whole single
arguments; the deprecated `%d %D %n %N %v %m` expand to nothing. `$HOME`, `$(id)`, backticks, `;`,
`|`, `*` are literal argument bytes. Unknown codes, broken quoting, an interpolated program name,
and over-long vectors are refused predictably. The resulting `argv` list reaches `LauncherService`
unchanged — the same no-`shell=True`, no-`-c` door `ctrl+r` uses, and the standing
`test_architecture` exec-safety test covers this module too.

**Launching is the existing architecture, not a second mechanism.** Selection only launches on an
explicit act and opens through `WindowManager.open` with `app_id = None` (§3: a launched command is
run data, not a registered app). A batch/non-terminal entry runs through `LauncherService.launch`
into the same `ProcessOutput` capture window `ctrl+r` builds; a **`Terminal=true` entry runs in
NHSD's own terminal window** (`create_with_argv` hands the entry's argv to the unchanged
`launch_pty` PTY lifecycle) rather than an unrelated emulator or a silent no-terminal launch. One
real-world mis-declaration rides that same door since §11 P23: an entry whose `Exec` *is* Debian's
terminal-wrapper idiom (`x-terminal-emulator -e <program>`, the shape this box's `rsetup.desktop`
carries without `Terminal=true`) launches the **wrapped program** in NHSD's own terminal — an
interactive command gets the intended terminal instead of an absent emulator; every other entry's
path is the P16 contract, byte for byte. A missing
executable or a stale entry that vanished since the scan settles as a `FAILED` launch with the
launcher's ordinary notification — never a crash, never an orphan.

Discovery is **one bounded background scan at mount** — no periodic rewalk, no filesystem read on
a palette keystroke (the provider reads the service's cache), and an empty/unscanned result is a
normal state. A malformed entry degrades to a bounded, deduplicated warning (≤3 + a summary) in
the notification history; a garbage file never hides a valid app or blocks boot. The service is
injected at the launch path only (as `session_service` is), so the headless suite never reads the
machine's real `/usr/share/applications`. **Out of scope by design:** MIME/file associations,
`.desktop` writing/installing, menu hierarchies, icon image rendering, an entry-point plugin
system, and an app store — all recorded non-goals.

## Package information (P17)

`packages` in the palette opens a read-mostly view of this machine's Debian package system: the
installed list, what a *simulation* says is upgradable, a name search over the available lists, and a
package's details. Everything arrives as **argv through `LauncherService`'s existing capture path**
— `dpkg-query --no-pager --show --showformat=…`, `apt-get --no-color --quiet --quiet --simulate
upgrade`, `apt-cache search --names-only`, `apt-cache show` — parsed by documented formats and
documented **exit codes** (`dpkg-query(1)` 0/1/2, `apt-get(8)` 0/100), never by a translated
sentence. No `python-apt`, no new dependency, no apt daemon, no periodic refresh.

| Key | What it does |
|---|---|
| `1` / `2` / `3` | installed list · upgradable list · search available names (`3` also hands the keyboard to the filter box) |
| `f` / `enter` | to the filter box · in the box: ask (one subprocess per submit); on a row: details; on details: back to the rows |
| `,` / `.` | previous / next page — an installed page is a **name range fetched at the source** |
| `i` / `u` / `x` | **compose** install / upgrade / remove for the selected package, confirmed by name |
| `c` | copy the composed command to the terminal clipboard (P9's bounded OSC 52 seam) |
| `r` | ask apt again — the only refresh this app has; nothing runs on a timer |
| `esc` | close details · clear the filter · hand the keyboard to the rows (the window keeps its keys in every state) |
| `?` | this list, inside the window |

**It shows information and composes commands; it does not perform transactions.** The three action
keys build an argv from a constant verb plus a name that has passed Debian policy's package-name
grammar (so `-y`, `curl=8.0`, `curl; rm -rf /` and markup-shaped junk are refused before a dialog
exists), and ask a `ConfirmScreen` that **names the verb and the package** — P8's rule for power
actions, reused. Yes runs that argv at the privilege this desktop already has: never `sudo`, never a
shell, never `-c`, no `--assume-yes`, stdin closed, no password prompt. On Debian an unprivileged
`apt` cannot take the dpkg frontend lock, so it refuses in ~90 ms having downloaded and changed
nothing — and the refusal *is* the product: the notification and the window's own command line carry
the exact `sudo apt install curl` text, which `c` copies. That elevated text is **display text only**;
no code path hands it to a launcher, a subprocess or a shell, and cancelling attempts nothing. If the
desktop itself runs as **root**, the app refuses to attempt at all (§9: no package operation as root)
and prints the same command.

Two more rules shape it. **Bounds the host cannot blow**: one query parses at most 4 000 records, a
field at most 160 characters, a description body at most 40 lines / 4 KiB, at most 4 version records
per package, and the table paints 12 rows whatever the machine holds — `apt-cache search` really
answers 30 038 names for `lib` here, so the status line says "window holds 500 of 30,038 lines"
rather than pretending. Installed pages come from **name ranges asked at the source**, because the
capture path keeps the *tail* of what a command prints. **apt's text is untrusted data**: control
characters and invalid UTF-8 are repaired twice, and every field is escaped on the way to Rich by a
total escape (a real Debian summary reads `DHCP server [meta]`, and `rich.markup.escape()` would
have left `[1]`/`[<x>` to the markup parser). Empty, capped, refused, timed-out and unavailable
answers are five different states with five different sentences: a box with no `apt` is a window
that keeps taking keys, not a crash. **Out of scope by design:** repository and pinning management,
dependency graphs, an app store, upgrade automation, `purge`/`autoremove`, and any privileged
transaction driving — all recorded non-goals.
## Editor search & go-to-line (P18)

The editor is usable on a file bigger than one screen, single-buffer only (tabs/split views stay a
parked decision):

| Key | What it does |
|---|---|
| `ctrl+home` | Go to line / column (`42` or `42:7`); out-of-range clamps to the last line / line end, empty/malformed reports and does not move |
| `ctrl+/` | Find — prompts for a literal string, jumps to the next occurrence (wraps at the document edges), "not found" is reported honestly |
| `ctrl+^` / `ctrl+]` | Find next / find previous (repeat the current query, wrapping both ways) |
| `ctrl+end` | Replace — prompt find, prompt replacement, then a choice: replace the next one, or replace all (the count is reported through the notification channel) |

Search is **literal and case-sensitive — no regex**: a user-supplied pattern is unbounded
backtracking on one core that no worker can time-box (§8/§9), so regex is a recorded future step, not
a silent one. The query and replacement are **data end to end** — matched with `str.find`/`str.replace`
and echoed only through escaped, `markup=False` surfaces, so a `[red]` or `$(…)` can never colour the
desktop or be evaluated. Find and go-to only move the cursor/selection, so they never dirty; a
replacement that changes the buffer dirties **exactly like a keystroke** (and one that changes nothing
— an absent query, or a replacement equal to it — does not). The chords were the classic control bytes
nothing else bound when P18 shipped (the measurement was against the desktop table of the day:
`ctrl+f`/`ctrl+g` were then app-open rails and `ctrl+a`/`ctrl+e`/… are the `TextArea`'s; C2 R1 freed
the first two and C2 R5 re-homed `ctrl+f` inside this window as its Find, while `ctrl+r` stays the
desktop's run door). So each bubbles to the editor without priority and printables keep typing; all five
are proven on the real pty at `TERM=xterm` **and** `TERM=xterm-256color`. The P6 hot-path law holds:
the scan reads the cached line store (never a whole-document join) and replace-all runs in bounded
`batch()`-coalesced hops, so a 5 MB file stays responsive (measured against Textual's own
`SLOW_THRESHOLD` in `tests/test_editor.py`, with a paired control proving the gate bites and a
regression guard that fails if the scan bypasses the adapter). No tabs, no splits, no multi-buffer, no LSP/tree-sitter, no file
explorer, and no change to the session dirty-cap — those stay out of scope.

## Widgets and the dashboard (P19)

§2 said `widgets/metric.py` would exist only when a *second* consumer earned it. P19 shipped
both consumers: the sparkline presentation extracted from the System app (`MetricSparkline`,
with P2's `summary_function=max` and the `format_load`/`format_rate`/`format_uptime` wordings
moved verbatim) and a one-line `MetricTile`, used by `apps/system` and `apps/dashboard` — and
`tests/test_architecture.py` now enforces that rule (both consumers required; the old P2-era
"not built" expectation superseded by its own condition, the history preserved in
`architecture/02`). The System app's P2 tests pass **unmodified** through the extraction:
same ids, same strings, same `paints` semantics, one widget file shared.

**Dashboard** — open it from `ctrl+p` ("Dashboard"; no new chord is invented, the `packages`
precedent) — re-renders what the desktop already samples. *(Superseded for this app's content by
owner ruling TASKMAN-1, 2027-01-01: the window is now the **Task Manager** and keeps three of these
six tiles as its top strip. The table below stands as what P19 delivered; see "Task Manager
(post-release, 2027-01-01)" for what the window shows today.)*

| Tile | Field it reads | Notes |
|---|---|---|
| `cpu` | `cpu_percent` | `?` until the service has a previous sample — §5's semantics shown, not hidden |
| `load` | `load[0]` | the 1-minute value: the triple needs ~20 columns, the cell ~15 at the 32-col minimum window; full triple stays in the System app |
| `mem` | `memory_available` / `memory_total` | human-bytes wording shared with the System app |
| `disk` | first mount of `disks` | the service's mount list is `/` by default; an unreadable mount shows the kernel error, escaped and `[yellow]` |
| `up` | `uptime_seconds` | the shared `format_uptime` — `1d 1h 1m` |
| `net` | `net_rx_rate` / `net_tx_rate` | `↓…↑…` rates; `?` until a second sample makes a delta computable |

Everything is fed **only** by `SystemService`'s cached snapshot and its `system_changed`
signal — the same subscribe-on-mount / unsubscribe-on-unmount lifecycle the System app uses.
The dashboard opens no second poll loop: the guards that prove it are P13's pair — a static
AST scan (zero `set_interval`/`set_timer`/worker/subprocess calls in the dashboard files and
the widget, with a probe that proves the scan fires) and a behavioural pin (timer set never
grows, `samples`/`ticks` never move while tiles update, the view owns zero timers). Tiles
diff before writing: unchanged deliveries cost nothing, one changed metric repaints exactly one
tile, and a 150-cycle soak with a signal firing every tick keeps the ring at the
`system.history_samples` bound with fixed widget counts, subscriptions, callbacks, threads and fds.
Geometry is the ordinary desktop contract: renders at 80×24 and 100×30, clamps to the 32×8 window
minimum (values clip rather than reflow at the floor — never a layout error), and below the floor
`TooSmallScreen` still owns the screen. No scripting surface, no widget plugins or entry points, no
new metric, no new dependency, no panel-resident widgets — §1's rejections and §13's parked list,
unchanged. The notification-count tile stays the *later* addition P13 recorded.

## Tiling (P20)

Each workspace now has a second arrangement beside P1's free-floating one. `ctrl+shift+home` flips
the workspace on screen; nothing else about a window changes — same `WindowRecord`, same §4 maximise,
same taskbar, same session machinery, and the window manager remains the only thing that places
windows.

| Key | What it does |
|---|---|
| `ctrl+shift+home` | Tile the visible windows of this workspace / float them back, restoring each saved rectangle exactly |
| `ctrl+shift+pageup` · `ctrl+shift+pagedown` | One more column · one fewer (the grid's single size axis: cells get narrower and taller, or wider and shorter) |
| `ctrl+shift+up` · `ctrl+shift+down` | Swap this window with the previous · next cell (clamped at the edge of the set, never wrapped) |
| `ctrl+shift+end` | Cycle every window's cell by one, focus staying where it is |

**The arrangement is a uniform grid**, filled row-major, and its cells come from
`wm/geometry.tile_grid` — pure integers in, rectangles out, table-tested at eleven layer sizes from
80×22 to 200×58 with no terminal in the loop. What it guarantees, and only returns an answer that
satisfies it: in bounds, no two cells sharing a square, the union **exactly** the layer (a short last
row is stretched across the width rather than leaving a dead strip), and every cell at least the
floor — `tile_floor()` takes the *largest* `min_size` in the placed set, so an `AppSpec` override on
one app cannot be undercut by the tiling of the others. `grid_capacity()` is the boundary:
`⌊cols/32⌋ × ⌊rows/8⌋`, which is 4 windows at the 80×24 floor, 9 at 100×30, 42 at 200×60. Beyond it
there is no legal grid, and the phase's rule is that this is **said**: `set_layout` refuses the
toggle whole (no mode change, no geometry touched, both numbers in a notification), and a window
opened past capacity mid-session simply leaves the previous cells where they are until a close or a
bigger terminal makes the arithmetic work.

**Which window goes where is its own order.** New windows join the *end* of the tile order, so opening
one never moves the ones already placed; swap and cycle permute that list; and **focus is not in it**
— §4's raise-on-focus stays in `_stack`, because a grid has nothing to raise over anything, and
`tab` moving a window's cell would make cycling the desktop look like rearranging it. A window that
moves workspace takes its floating rectangle with it; a *maximised* window is skipped by the grid
(its §4 geometry is the whole layer, which it keeps filling through resizes) while the rest arrange
underneath it; minimised and off-workspace windows keep §7's `display:none` mechanism and are skipped,
never unmounted, never re-ordered in the DOM.

**Going back is exact, not approximate.** The first time the tiler moves a window it stores what it
moved in `WindowRecord.floating_geometry` — §4's maximise cache pattern, one field, one owner — and
leaving tiling replays those rectangles and clears them. A window maximised *while* tiled is the one
case where the two caches meet: its rectangle is handed to `restore_geometry` rather than painted over
the maximised state, so un-maximising afterwards lands on the floating slot. Across a restart the file
keeps the same truth: it records the floating rectangle and the mode, so a tiled session comes back
tiled *and* still has its original rectangles to float back into. A mouse drag under tiling is
provisional by design — the next reflow re-absorbs it, the cached rectangle survives — because
per-window sizing would need a different geometry model, which is this phase's own non-goal.

**Keys, cost, and settings.** All six chords are the classic `CSI 1;6<final>` / `CSI 5;6~` /
`CSI 6;6~` encoding of Ctrl+Shift with a navigation key — the family the workspace pair already ships
on — each verified as raw bytes on a real pty at both required `TERM`s, and each `priority`, which is
what the §0 P6/P7 rule demands of a key the desktop promises whatever has focus. The cost is named:
while nhsd runs, a terminal *child* does not receive those six (P7 took the same trade for
`ctrl+pageup`). `shell.layout` (`floating` by default) is the mode a workspace boots in; changing it
live follows only the workspaces nobody toggled. `tests/test_tiling.py` is 66 tests: the pure algebra,
the transitions, the keys, the resize storm, and the file's round trip and garbage handling. What
P20 does **not** do: gaps, borders, animations, compositor effects, autotiling rules, per-app layout
pinning beyond `AppSpec.workspace`, cross-workspace groups, per-monitor areas, mouse tiling gestures,
or any restructuring of `WindowRecord` — and the taskbar marker it first built was taken out again for
a measured reason (`architecture/20` records it).

## Translating the interface (P21)

P21 laid the *mechanism* — marked strings, the `nhsd` gettext domain, a documented lookup path —
and ships **no translations**: an English user notices nothing at all (§13). The whole surface is
identity by default: with no catalogue installed every marked string renders exactly as it did before
the phase, and `make test` proves that on every run. There is deliberately no language picker and no
config key; the documented interface is the environment, via Python's own `gettext` rule — the first
set of `LANGUAGE` (a colon-separated priority list), then `LC_ALL`, then `LC_MESSAGES`, then `LANG`
decides; `C`/POSIX always means English.

Catalogues live where §6's XDG rules say, in the layout gettext expects — **user first, then the
system dirs in order**:

| Searched | Path |
|---|---|
| user | `$XDG_DATA_HOME` (else `~/.local/share`) + `/locale/<language>/LC_MESSAGES/nhsd.mo` |
| system | each absolute `$XDG_DATA_DIRS` entry (unset ⇒ `/usr/local/share` then `/usr/share`) + `/locale/<language>/LC_MESSAGES/nhsd.mo` |

So a package (§11 P22) installs `/usr/share/locale/fr/LC_MESSAGES/nhsd.mo` with no code change,
and a local experiment needs no root: `~/.local/share/locale/fr/LC_MESSAGES/nhsd.mo`.

**Extract.** The markers are plain `_()` calls and `ngettext(msgid, plural, n)` calls with literal
keys (an architecture test enforces the literal-only rule). Python's own extraction tool — stdlib
`pygettext`, shipped by Debian at `/usr/bin/pygettext3.13` (`python -m pygettext` is not a thing
inside the venv; it is a script, not a package) — reads the `_()` set:

```sh
find nhsd -name '*.py' -print0 |
  xargs -0 /usr/bin/pygettext3.13 -d nhsd --no-location -o nhsd.pot
```

(Verified: that run yields one `msgid` per marked singular string and no warnings; `--no-location`
is optional — drop it to keep `#:` source comments. pygettext has no `-R`; it takes files. Its
keyword scanner understands single-string calls only, so the **`ngettext` plural pairs are not
extracted** — append them to the `.pot` as `msgid`/`msgid_plural` blocks by hand; there are few,
and the architecture guard keeps the grammar that literal-only, so the set does not grow
silently. Currently: `"{count} file"`/`"{count} files"`, `"{count} match"`/`"{count} matches"`,
`"{count} package"`/`"{count} packages"`, and `Replaced {count} occurrence of “{query}”`/
`Replaced {count} occurrences of “{query}”`. A build machine with the GNU tools installed may
instead run
`xgettext -L python --keyword=_ --keyword=ngettext:1,2 -o nhsd.pot $(find nhsd -name '*.py')`,
which captures both; that is the *same documented recipe*, just with the plural-aware scanner.
Either way, extraction stays a recipe — no Makefile contract, per P21.)

**Translate.** Copy the `.pot` to `<lang>.po` and fill the `msgstr`s. Rules that keep the UI
working: keep every `{placeholder}` (the data arrives after translation — paths, names, counts
and commands must never be translated themselves); keep Rich markup tags (`[b]`, `[dim]`, `[/]`)
as-is wherever they appear inside a msgid; leave `nhsd`, key names (`ctrl+p`, `ctrl+t`) and command
words verbatim; for a `msgid_plural` entry provide `msgstr[0]`/`msgstr[1]` per its
`Plural-Forms`.

**Compile and try.** With GNU gettext installed on a build machine (`apt install gettext` — a
dev-side tool, never an nhsd dependency): `msgfmt fr.po -o …/nhsd.mo`. Pure stdlib otherwise —
this `po2mo.py` handles the simple `.po` subset these files produce (msgid/msgid_plural/msgstr[k],
continuation lines, the four escapes, the header entry; `msgctxt` is unused by nhsd). It is the
same `.mo` writer the test fixtures use (`tests/test_i18n.py::mo_bytes`), so the end-to-end path
is exercised by `make test`:

```python
"""po2mo.py — .po -> .mo with stdlib only.  usage: python po2mo.py <in.po> <out.mo>"""
import struct, sys

def unquote(text):                       # a quoted literal -> its value
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c == '"':
            i += 1; continue
        if c == "\\":
            i += 1
            out.append({"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}.get(text[i], text[i]))
        else:
            out.append(c)
        i += 1
    return "".join(out)

def quoted(line):                        # first literal on a keyword line
    q = line.find('"')
    return unquote(line[q:]) if q >= 0 else ""

def parse_po(path):                      # -> [(msgid, msgid_plural|None, [msgstr...])]
    entries, ids, strs, target = [], [None, None], [], None
    def end():
        if ids[0] is not None:
            entries.append((ids[0], ids[1], list(strs) or [""]))
    for raw in open(path, encoding="utf-8"):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("msgctxt"):   # unused by nhsd; drop the entry it opens
            end(); ids, strs, target = [None, None], [], None; continue
        if line.startswith("msgid_plural"):
            ids[1], target = quoted(line), "p"; continue
        if line.startswith("msgid"):
            end(); ids, strs, target = [quoted(line), None], [], "m"; continue
        if line.startswith("msgstr["):   # single-digit slots: enough for two-form plurals
            slot = int(line[7]); strs += [""] * (slot + 1 - len(strs))
            strs[slot], target = quoted(line), slot; continue
        if line.startswith("msgstr"):
            strs, target = [quoted(line)], 0; continue
        if line.startswith('"'):         # continuation of the current keyword line
            piece = unquote(line)
            if target == "m":   ids[0] += piece
            elif target == "p": ids[1] = (ids[1] or "") + piece
            elif isinstance(target, int): strs[target] += piece
    end()
    return entries

def build_mo(entries):                   # the GNU .mo layout gettext.GNUTranslations parses
    pairs = []
    for msgid, plural, translations in entries:
        key = f"{msgid}\x00{plural}" if plural else msgid
        pairs.append((key.encode(), "\x00".join(translations).encode()))
    pairs.sort()
    size = 28 + 16 * len(pairs)          # 7-word header + two (len, off) tables
    keys, vals, blob, off = [], [], b"", size
    for k, v in pairs:                   # NUL-terminate: GNU lengths exclude the terminator
        keys.append(struct.pack("<II", len(k), off)); blob += k + b"\x00"; off += len(k) + 1
    for k, v in pairs:
        vals.append(struct.pack("<II", len(v), off)); blob += v + b"\x00"; off += len(v) + 1
    head = struct.pack("<7I", 0x950412DE, 0, len(pairs), 28, 28 + 8 * len(pairs), 0, size)
    return head + b"".join(keys) + b"".join(vals) + blob

if __name__ == "__main__":
    with open(sys.argv[2], "wb") as out:
        out.write(build_mo(parse_po(sys.argv[1])))
```

Then try it against a real run — no root, no reinstall:

```sh
mkdir -p ~/.local/share/locale/fr/LC_MESSAGES
python po2mo.py fr.po ~/.local/share/locale/fr/LC_MESSAGES/nhsd.mo   # or msgfmt -o
LANGUAGE=fr make run
```

The suite's own end-to-end proof (a fresh interpreter, a temp catalogue, the real **Help app**
window rendered — C4's retarget: the proof runs the full registry→WM→widget path) is
`tests/test_i18n.py`; `architecture/21-i18n-plumbing.md` records which
surfaces are marked and what deliberately is not.

## Debian package & site defaults (P22)

nhsd builds into an ordinary `.deb` on the SBC itself. The full decision record — the measured
version drift, the route comparison, the lintian triage — is `architecture/22-debian-packaging-system-config.md`;
this is the operational note.

**Build** (prerequisites: `apt install debhelper python3-venv`; the exact wheel closure is a
*pinned build prerequisite*, re-fetched, never committed — `debian/vendor/` is gitignored):

```
.venv/bin/python -m pip download -r debian/vendor-requirements.txt -d debian/vendor
dpkg-buildpackage -us -uc -b          # -> ../nhsd_0.1.0_all.deb
```

**Install & run** (`apt` resolves the local file's deps; only `python3 (>=3.13, <3.14)` is needed
at runtime, plus `tmux` as a Recommends):

```
sudo apt install ./nhsd_0.1.0_all.deb
nhsd                                  # the same desktop, launched from /usr/bin
nhsd-tmux                             # the P8 survival wrapper on the packaged interpreter
```

**What actually runs** is the pinned closure the package carries, *not* Debian's system Python
packages — trixie's `python3-textual` is 2.1.2 and the desktop crashes at boot against it
(`WorkspaceScreen.query_one_optional` does not exist there; measured 2026-10-13, recorded in
`architecture/22`). The prefix decides this by construction: `/opt/nhsd` is a venv-layout tree
(no pip, no network at runtime) holding `nhsd` plus `textual==8.2.8`, `rich==15.0.0` and the
seven pure-Python wheels they resolve to; `bin/python3` symlinks `/usr/bin/python3`, and the
venv semantics exclude both Debian's `dist-packages` and the user's `~/.local`. `nhsd --version`
on an installed box prints the vendored `8.2.8`/`15.0.0` — the same versions `make test` verifies
in the dev `.venv`. §10's two *declared* dependencies and §14's pins are unchanged; the package
carries their closure instead of pretending apt ships it.

**System defaults** ship at `/etc/xdg/nhsd/config.json` — a root-owned dpkg conffile, read by the
XDG-config spec path §6's resolver already implements (`$XDG_CONFIG_DIRS` default `/etc/xdg`,
plus `/nhsd/config.json`; this closes architecture §14's long-open `/etc/xdg/nhsd` vs `/etc/nhsd`
question at the XDG path). Layering, highest wins: built-in defaults → site drop-in → the user's
`~/.config/nhsd/config.json` → `--config PATH`, which *replaces* both layers and skips the drop-in
entirely (§14 confirmed, unchanged).

The shipped file is honest about being an admin's starting point: panel toggles, `workspaces: 2`
and `theme: "nhsd-night"` state the built-in defaults, while `show_terminal_info: false` is one
deliberate site deviation (the terminal-ID readout is a diagnostic; the leaner strip matters over
slow links) — and it is the one users can *see*, proving the layer applies.

**Administrator workflow:**

1. Deploy: install the `.deb`; every user without an override now boots with the site values.
2. Customise the site: `sudoedit /etc/xdg/nhsd/config.json`. Keys are §6's schema
   (`nhsd/settings.py` is the truth); a bad key warns and drops, a bad file degrades to defaults
   with a log warning naming the path — the desktop boots either way. Unknown *values* are clamped
   too (e.g. `workspaces` outside 1–4 resets to the built-in default with a warning).
3. Upgrade: `apt install ./nhsd_0.1.0_all.deb` preserves the admin's edited conffile; dpkg
   asks on conflict (same-version reinstalls keep the edit silently — proven on this box).
4. Remove: `dpkg -r nhsd` deletes `/opt/nhsd` and the launchers, keeps a *modified* site file
   (and any user file — the package never reads or writes `~`), `dpkg -P nhsd` drops the conffile.

Per-user configuration needs no coordination: XDG roots are already independent (each user's
`~/.config/nhsd`, `~/.local/state/nhsd` at 0700/0600, cache, trash), and `nhsd --config PATH`
is the escape hatch for rescue or per-session experiments. "Multi-user/role config" is this
layering and nothing more — no RBAC, no shared sessions, no new permission framework (P22's
own non-goal).

**Development vs installed package:**

| | dev (`.venv`) | installed (`nhsd` command) |
|---|---|---|
| interpreter | `.venv/bin/python` | `/opt/nhsd/bin/python3` → `/usr/bin/python3` |
| textual / rich | 8.2.8 / 15.0.0 from PyPI | 8.2.8 / 15.0.0 vendored in the package |
| system `python3-textual` | invisible (venv) | invisible (venv semantics) |
| `~/.local` site-packages | invisible (venv) | invisible (venv semantics) |
| run/test | `make run` / `make test` | `nhsd`, `nhsd-tmux` |
| pyproject/Makefile | the workflow, untouched | not used at build time for tests |

The `.pot` is **not** shipped inside the package: P21 kept extraction a documented recipe (no
build step, pygettext blind to `ngettext` pairs), and a build-generated `.pot` would ship an
artifact that is quietly incomplete — translators work from the source tree recipe instead.
Recorded with rationale in `architecture/22`.

**The built artifact on the box predates P23.** The installed `nhsd` 0.0.0 `.deb` was built in
the P22 phase; P23 verified its integrity — conffile `dpkg -V`-clean, pins intact in both
runtimes, the install/boot gate re-passed unchanged (9/9) — but deliberately did **not** rebuild
or re-release it: P23's fixes ride the source tree only. A rebuild with the final source, a
version policy, and CI are release decisions explicitly deferred (see *Known limits* and
`architecture/23`'s Dispositions).

## Start menu & taskbar clock (post-P23)

The roadmap closed with P23; this is the first enhancement after the close, recorded in
`architecture/development-notes.md` as the documented decision §11 P23 item C asked for ("a
Start-style button requires a documented decision, never drift"). Two things shipped, in the
established shapes:

- **`◆ start`, bottom-left.** The taskbar's first chip opens a categorised **application menu** —
  a `ModalScreen` over the desktop, exactly the tray/dialog family, anchored at the
  corner the button sits in (measured: the box opens directly above the taskbar row, flush left).
  It is the *mouse door onto the same registry the palette serves*: `widgets/startmenu.py` groups
  `AppSpec` rows by the `category` metadata P3's registry already carries (`tools` → Utilities,
  `system` → System — display names over existing data, **not** a second application inventory),
  keeps registry order inside a bucket, folds anything blank/unknown/future into **Other** so no
  registered app is ever undiscoverable, and shows one row per app id with the palette's own
  glyph+title label. Discovered P16 `.desktop` applications are deliberately **not** in this
  menu: the Start menu launches registered NHSD apps, never arbitrary system executables.
- **Keys inside, keys owned nowhere new.** `↑`/`↓`/`home`/`end`/page keys walk the selectable rows
  (category headers are visible but skipped and never selectable), `enter` or a row click answers
  a registry **id** — launched by the workspace through `DesktopContext.open_app`, the one
  registry door `ctrl+p` and session restore already use, so singleton
  refocus and every app's availability rules are the existing behaviour, not a copy. `esc` or a
  click outside the box dismisses; an app launch dismisses first. **No new global chord** —
  §14's confirmed decisions own the keyboard and `ctrl+p` stays the keyboard's launcher. A
  screen pushed above the menu (the palette, the too-small floor) keeps it waiting underneath —
  the `NotificationHistoryScreen` convention, and 8.2.8's measured rule that `Screen.dismiss`
  pops the *top* screen, so a modal cannot safely answer its own `ScreenSuspend`. A refused
  launch is a notification, never a crash: an unknown id says "not installed" (`open_app`'s own
  warning), a view that fails to build says so with the error named, and the desktop carries on.
  **The row-click door was itself a bug, found and fixed 2026-10-18**: the outside-box guard
  tested the bubbled `Click`'s `x/y` — which arrive relative to the `OptionList` after
  `Screen._forward_event` offsets them (`Message._bubble_to` never re-offsets) — against the
  screen-space box region, so a row click read as a background click, dismissed with `None`, and
  the menu's one-shot answer swallowed the selection that followed: menu closed, nothing
  launched, no error. The guard now tests absolute coordinates (`screen_x/screen_y`), pinned by
  `tests/test_startmenu.py::test_a_row_click_launches_the_same_as_enter` (the pilot forwards its
  synthetic mouse events through the live `Screen._forward_event` path, style-meta included —
  the earlier claim that it could not was wrong, and is what left the door unpinned).
- **The clock moved to the bottom-right — a chip, not a new clock.** `shell.show_clock` kept its
  meaning (same key, same restart-only tag) and now gates a taskbar chip that reuses the panel's
  whole discipline: `time.strftime` behind `build_text`, diff-before-write, an `updates` counter,
  and **the one existing `nhsd-clock` interval pushing it** — `taskbar.py` still contains no
  timer (`test_tray.py`'s AST guard and the two-interval pin are untouched and green), and the
  panel above stopped painting a time rather than duplicating one.
- **The row, measured at the floor.** `[ ◆ start · ▲ n · window buttons ⋯ · ⏻ session · hints ·
  clock ]` as first shipped — one normal-flow row, no dock (§4). The hint line became the strip's
  second `1fr` child so its long config-path tail yielded *inside its own box* instead of running
  the clock off the screen edge; the two-button floor P23 pinned holds with the new chips present.
  **Superseded 2026-10-18 by the strip-layout refactor below** — the hint line now lives in the
  top bar and the row is `[ ◆ start · window buttons ⋯ · ⏻ session · ▲ n · clock ]`. The taskbar's
  whole prior job is unchanged — window buttons, the tray count, the session chip, the workspace
  indicator in the hint text.
- **Costs and limits.** One new module, no new dependency, no new settings key, no new interval,
  no session-file change, no new keyboard binding, no privilege surface. Desktop tiles, the
  run-style command dialog and everything else §13 parks remain **unimplemented** — this phase
  launches registered apps from a categorised menu and nothing more.

## Strip layout (post-P23, 2026-10-18)

The two bars each took one job off the other, so each reads as one thing:

- **Top bar** — system identity **left**, session keys and the session door **right**:
  `[ nhsd <version> · hostname · terminal · load · mem · cpu ]` … `[ ws n/m · q quit · ? help ·
  ctrl+p apps+actions · ctrl+r run ]⏻ session`. `DesktopPanel` is a `Horizontal` whose children — as
  amended 2026-12-03 — are `#panel-info` (auto), `PanelHints` (`1fr`, `overflow-x: hidden`) and
  `SessionButton` (auto, flush right). The original refactor shape was `#panel-info`, a `1fr`
  `#panel-gap`, `PanelHints` (auto): when the ` cfg <path>` text gave up its position to the
  session door, the gap retired with it, because with a machine-power door at the row's end it
  is the *hint line* that must yield — its tail now clips inside its own box (the old in-strip
  mechanism, one storey up), and the door is reachable at every width (measured 2026-12-03:
  flush inside the right padding at 80/100/140/200; the config-source fact moved to About and
  the Control Panel status line).
- **Bottom bar** — `[ ◆ start · window buttons ⋯ · ▲ n · [ws] · clock ]` (2026-12-03: `⏻ session`
  left the row for the top panel, and the 2026-12-01 `[ws]` switcher sits between tray and clock;
  the post-refactor row was `[ ◆ start · window buttons ⋯ · ⏻ session · ▲ n · clock ]`). Start stays
  bottom-left, the clock stays the flush-right anchor, and the notification tray moved from the
  row's head to **beside the clock**. `#window-buttons` is the row's only `1fr` child again.
- **Measured at the floor** (five windows, 80 columns; re-measured 2026-12-04 with the
  constant-width switcher chips): the buttons area
  keeps 44 cells against its 28-cell two-button floor (it was 35 with the session chip in the
  row, 43 before the switcher, 46 before the constant-width chip), every chip sits inside the
  strip, the clock is flush with the
  right-hand padding, the session door is flush at the top bar's right edge, and the hints yield
  their tail inside their own box (the config path yielded first until the 2026-12-03 relocation
  removed it from the line). At 100, 140 and 200 columns the same holds with more slack.
- **What moved with the hint line**: the `ws n/m` marker — and until 2026-12-03 the config-source
  text — are `PanelHints` on the panel, written by the same two workspace calls (`set_context` at
  start-up, `set_workspace` on every window sync) — no new signal, no new interval. The P0 surface
  (`set_context` / `set_workspace` / `build_text` / `refresh_text`) moved with the widget, so the
  tests that read those facts simply query `DesktopPanel` / `PanelHints` instead of `Taskbar`.
  `set_context` still accepts the source (signature unchanged); since 2026-12-03 it stores rather
  than paints it, and the path reads on About's report and the Control Panel status line.
- **Guards rewritten, not weakened.** `tests/test_architecture.py` now pins *both* affordance
  sets — the taskbar's `[StartButton, WindowButtons, SessionButton, TrayButton, ClockChip]` and
  the panel's `[info, gap, hints]` — so the next thing that wants a bar still arrives through a
  record rather than drift.

## NHS IDE (post-P23, 2026-10-19; IDE pass 2026-11-24)

`apps/ide/` registers `ide` — **"NHS IDE"**, `category="tools"`, so it appears in the palette, in
the Start menu's **Utilities** bucket and in `DesktopContext.open_app`, all of which read the one
registry list; the two-places rule holds (the app's own `SPEC` plus one line in `APPS`). It is
the lightweight shape on purpose: **no LSP, no integrated terminal, no project model, no
refactoring.** What the 2026-11-24 pass added is the rest of what the name promises: buffers in
tabs, real tree-sitter highlighting, find/replace/goto, auto-indent, and **Run/Check for Python
and Bash** — the two languages this window is built around.

The window is a `Vertical`: an **empty separation row**, the **toolbar** (`#ide-bar`: the six
chips `New · Open · Save · Run · Check · Close`, wrapping onto further rows when the
window is dragged narrow), a `Horizontal` body — a native `DirectoryTree` proportional to the
window (35 %, capped by `ide.tree_width`, default 36) on the left,
a `TabbedContent` on the right (one pane per open file, each a full `TextArea` with line numbers,
its own undo history, wrap state and language), the status line under it, an output dock (hidden
until first run) and the `Shortcuts` strip. Every control is a `BarChip`: one row of clickable text
in the taskbar's own shape — a subtle ground, brighter under the pointer, the NHS accent when it
carries a state — not a framed desktop button, and every one of them runs the same `action_*`
method its keyboard chord runs; the window's own title bar is the WM's, so the header no longer
repeats it. The tree is rooted at the `FileService`
boundary, so what it can name is exactly what the service can write; no content reaches disk or
screen except through `read_document` / `save_document` — bounded, strict-UTF-8, atomic and
§9-confined, the Editor's doors unchanged.

Behaviour, stated as the rules it honours:

- **Buffers, not a buffer.** Selecting a file in the tree opens a tab: an already-open file
  *activates* (a clean tab re-reads from disk — the file is the truth; a dirty tab keeps its
  bytes and says so), an untouched starter buffer is *filled* rather than stacked behind, and
  past `MAX_BUFFERS = 10` the window refuses with words, not a silent drop (§6). `f4` cycles
  buffers; a tab label carries the same `● modified` marker the status line uses.
- **Open is the tree** (no dialog, no path typing), and **`ctrl+w` closes the window** —
  C3 R4 (2026-12-08) moved it to the priority window-close every window answers, and *buffer*-close
  kept doors without a chord: the shortcut popup's `Close buffer` chip and the palette's
  `NHS IDE ▸ Close buffer` row, with the last tab closing still being the window closing.
  A dirty buffer cannot be closed quietly: its tab asks (Save first / Discard / Cancel), and the
  *window* close door (`#ide-close`, the title-bar `x`, the taskbar) asks once about **every**
  dirty buffer; "Save first" runs the saves in sequence through the atomic service call, and a
  failed save leaves the window standing (§11 P14's rule).
- **Save** writes through the service; an unnamed buffer asks for the name (§7 floor's Save-as
  prompt), `ctrl+j` asks even for a named one.
- **Highlighting is Textual's own door.** `TextArea` colours via **tree-sitter** (not Rich/
  Pygments): Textual 8.2.8's optional `textual[syntax]` extra ships the grammar wheels — python
  and bash among the fifteen — and its bundled `.scm` highlight queries. The project declares it
  as an *optional extra* (`make venv-ide`; §10's two runtime dependencies stand, and the Debian
  package installs only the two). The suffix table names only languages that set can actually
  paint — `.py`/`.pyi` python, `.sh`/`.bash` bash, `.json`, `.yaml/.yml`, `.toml`, `.md`,
  `.html`, `.css`, `.js`, `.go`, `.java`, `.rs`, `.sql`, `.xml` — and without the wheels every
  file opens honestly plain, never a crash (§6). `c`/`cpp`/`lua` are no longer declared: Textual
  ships no query for them, so the honest answer is plain text.
- **Run and Check ride the one execution door.** `f8`/`f9` (or the chips) build a **fixed argv**
  — `python3 file`, `python3 -m py_compile file`, `bash file`, `bash -n file` — and hand it to
  the desktop's `LauncherService` (§5: no second spawn seam, no shell, §9: nothing typed).
  Output streams live into the window's own dock — the shared `ProcessOutput` widget, bounded,
  signal-fed, exit line included — and the dock's bar carries the verdict: **Running…** while the
  child lives, then **Passed**, **Failed**, **Error** (a program that never started) or **Stopped**.
  Those words come from the launcher's own reaping task, not from a timer, and from a generation
  token, so a check that finishes after a newer one started — or after the panel was hidden —
  paints nothing. Running over a dirty buffer asks first, and "Run the disk copy" means exactly
  that: the buffer keeps its unsaved bytes. `f10` (or the dock's `x close` chip, which is on
  screen and clickable — it used to be laid out past the window's edge) hides the dock **and
  stops a still-running child** — the dock is the ownership window, so no unwatched process
  outlives it, and no verdict is left reading `Running…`.
- **Editing face.** `IdeTextArea` is Textual's `TextArea` plus the Editor's two measured
  document caches (§11 P6's O(document) paths, copied here per §2) plus auto-indent: Enter keeps
  the line's indent and, after a `:`-terminated header (`def f():`, a `case` arm), opens one
  further level — one undoable edit that dirties like a keystroke. Find/replace/go-to/wrap are
  §11 P18's literal machinery on the same wire-verified chords and the **same directions as the
  editor's own bindings** (`ctrl+/` find, `f3`/`ctrl+]` next, `ctrl+^` previous, `ctrl+end`
  replace, `ctrl+home` goto, `f2` wrap); search is literal
  and case-sensitive, no regex (§9). Tab indents, Escape moves focus, and the status line names
  the path, dirty state, language, line count and cursor position.
- **The keys are a popup, not a strip of text.** The hint line outgrew any terminal, so the row it
  occupied now holds one framed button, `Shortcuts`. It raises a bottom-anchored sheet — real
  buttons, the action over its chord, in the framework's own auto-column grid — five columns and
  three rows at the default window, seven and two when it is wide, two columns and a scroll at 44,
  re-flowed on every layout pass rather than by a count computed here) — and pressing the button
  again, or clicking anywhere the sheet is not, puts it away. The sheet is an `overlay: screen`
  child of the pane container: it costs the editor no rows, opening and closing changes no layout,
  and the click that dismisses it is taken by the backdrop, so it cannot type into, scroll or
  press anything underneath. The toggle's own look (`variant` + an `on` class) is painted from the
  same single piece of state as the sheet, so the button can never disagree with what is shown.
- **The IDE opens files handed from outside.** `accepts_path=True` puts it on the §11 P14
  opener list: Files' and Search's **O → NHS IDE** land the file in a tab via `request_path`
  (the Editor remains the *default* opener by registration order).
- **No new anything.** No settings key, interval, signal, session-file field or privilege
  surface; no global chord — every key is window-local, free at both layers, and a plain
  function key or a classic control byte both terminals actually send. The launcher's monopoly
  on subprocesses and the two declared runtime dependencies are untouched. I/O runs on workers
  and the document hand-over is chunked at the Editor's measured 128 KB per buffer, with the
  feed counting its own `Changed` messages, so loads never read as user edits (§11 P6).

`tests/test_ide.py` (38 tests) covers all of it: the language table (plus the pin that every
name it declares has a bundled query), `exec_argv` pure, `apply_language` guard pure and
simulated through the real widget, auto-indent on the real widget, tabs (open / activate /
fill / reload / cap / rollback), per-buffer dirty honesty incl. tab labels, `ctrl+w` tab-vs-
window, the save-all close with bytes on disk, live run/check through the real launcher (a
script's stdout, a syntax error's exit code), the dirty-run dialog, dock release, find/goto,
registration + Utilities + opener order, and the bar/pane/button regions at the 80×24 floor.

## Calculator (post-release, 2026-12-03)

The first application added after the 0.1.0 release, and the first exercised purely through
the app contract: it touches exactly the two places §3 names — its own subpackage
(`nhsd/apps/calculator/`, two of the allowed three files: the `SPEC` here and the view in
`view.py`) and one line in `apps/registry.py::APPS` — and it appears in the palette, the
start menu and the desktop tiles with no other change, because all three read that list
(its `category="tools"` is the key the menu already labels *Utilities*). Its shipping rail `ctrl+@` was
freed by C2 R1 (2026-12-08), so the palette opens it;
like every app key it is a registry id, so re-opening focuses the existing window (§3).

The owner spec is deliberately boring: four functions (`+ - * /`), equals, clear and the
decimal point — no memory, no scientific mode, no percent, no ±. Keys first: digits and
operators type directly, `enter` equals, `c`/`esc` clear, `backspace` deletes the last entry.
The pad is the same state machine under the mouse, and since 2026-12-03 it is what a
calculator looks like rather than a text list: **a grid of four columns and five rows of
bordered keys** (`C ⌫ ÷` over `7 8 9 ×` over `4 5 6 −` over `1 2 3 +` over `0 . =`, with `C`
and `0` doubling their cells, and the operators down the right column in Windows Calculator's
order). A short window folds it back to the old one-row-per-key list, and the WM's 32×8
minimum folds the pad away entirely so the keyboard alone still computes. The grid's room is
declared rather than seized: the app's `SPEC` line carries an audited `default_size` of 48×24 (§14's
mechanism, the one `ide`/`settings`/`terminal`/`editor` already use) and the window manager clamps it
like every other geometry request, so a terminal with the room opens 48×24 while the 80×24 floor opens
48×21 — and a tiled workspace keeps its cell. `h` toggles a
three-line strip of the **last ten calculations, newest first, in memory only**: nothing is
written, nothing is restored, and closing the window forgets them. The display carries the
current entry, the pending expression and the answer; a zero divide shows the words
(`Error` / `Cannot divide by zero`) as a state the `c` key leaves — never a crash, never
`Infinity`. Arithmetic runs on `decimal.Decimal` built from the digit characters, at 16
significant digits, so `0.1+0.2` answers `0.3` — the artifact a float calculator shows is
the defect the spec names.

The hard rule is §9's: **the calculator evaluates arithmetic, not Python**. There is no
`eval`, `exec`, `compile` or `ast` in the package and there never may be — the design makes
evaluation *impossible*, not filtered: every keystroke goes through one classification table
whose whole codomain is six state-machine methods, so a payload shaped like source
(`__import__('os')`, `1+1; print(2)`) cannot arrive as anything but individual rejected
characters, and §8's no-blocking rule holds by construction (one Decimal operation per
key, no timer, no worker, no import of anything that could reach the loop's way). Both
halves are pinned by `tests/test_calculator.py` (50 tests: the arithmetic incl. the
`0.1+0.2` case, chained ops, clear, backspace, decimals, divide-by-zero; the security scan
and the payloads through the live choke; the layout cases added with the grid
(button-per-button key equivalence, the ten-line history and its `h` toggle, the folds, and the
geometry the WM is allowed to refuse), and the harness test that launches through the
registry, types `2+2=` and reads `4` off the display). The existing registry and architecture
guards (`test_registry.py`, `test_architecture.py`, `test_settings_app.py`) pass unchanged
over the new rows, and the app lands in the Help window's derived **Apps** tab with no hand-edit —
the 2026-12-01 derivation (one source per key claim) now reads `registry.APPS`, and C4 moved that
derivation onto the spine.

## System monitor (post-release, 2026-12-04)

`system` in the palette opens it (C2 R1 later freed the `ctrl+s` rail this sentence named at its
2026-12-04 delivery); what opens is now a **boxed monitor** — two passes on the same day,
both riding the one sampled sweep. Pass 1 turned the number readout into threshold bars (aggregate
CPU, one labelled bar per logical core in the kernel's own order, RAM with a used / cache / free
breakdown, swap, load, uptime, a thermal line); pass 2 (the owner's sketch) arranges it as **four
bordered sections whose borders and titles are Textual's own** — `border: round` and
`border_title`, the window-chrome mechanism the IDE's shortcut sheet already uses, so no
hand-drawn box character ever enters a content string. The boxes: **System** (hostname, OS, CPU
model name, IP address, temperature, uptime), **CPU & RAM** (the bars: aggregate, per-core, RAM,
swap, with load and core count on rows of their own), **Disk** (per-mount bar with total / used /
free), and **Network** (down/up rates with since-boot totals). The sketch titled the bars box
"RAM" while listing CPU rows inside it; the title says *CPU & RAM*, because a frame that
mislabels its own contents is the one thing a monitor may not be.

**One gutter per section is the alignment rule.** Every label in a box pads to one fixed column,
every bar in a box takes the same cell count, every value right-aligns into one slot — so the
aggregate CPU bar starts at exactly the column `cpu0` starts at. The reported pass-1 defect this
retires: load and core count shared the aggregate row's line, pushing its bar onto a second line
at a different column. Colour stays a pure function of value, never of the clock: under 60 %
green, 60–85 % yellow, above 85 % red (temperatures at 70 °C / 85 °C), bare ANSI-16 names the
8-colour floor already carries, every bar beside its number — state is never colour-only, and
gaps print `n/a` / `none` / `?`, padded into the same columns, never a zero-width or zero-filled
bar. Disk read/write rates are *declined*: the service samples usage at its own 30 s cadence and
this chunk's service budget was two fields, not an I/O counter reader.

**Two columns at full size; one column before any row is lost.** At 54+ content columns the boxes
sit 2×2 (System | Disk over CPU & RAM | Network, the sketch's pairing); narrower and the same
widgets stack into one column — a single CSS class flips the container's layout, nothing is
re-parented, and no row has been dropped at that point. Height then removes rows in the published
ladder (`bars.FOLD_HIDDEN_FIRST`): the history sparkline first, then per-core rows one at a time
(newest cores go first, in kernel order), IP, model, temp, host and OS, the network rows, the
disk detail then bars, swap, the RAM breakdown, load, core count. The WM's 32×8 floor is exactly
the bars box with **CPU, RAM and uptime** — uptime relocates into it when its System box folds,
so the last standing row is a number. The window declares an audited 64×26 default (§14's
override route, clamped by the WM like every geometry request); an 80×24 desktop clamps and the
same ladder folds a few cores — as designed, as tested.

Nothing new samples: `SystemService`'s one cached snapshot, the one `nhsd-system` sweep (2 s,
config `system.sample_seconds` — the top panel follows because it *is* the same clock). Pass 2
extended that same sweep with exactly two fields: the CPU model name (one cached `/proc/cpuinfo`
read — `model name`, else `Hardware`, else `Model`; absent prints `n/a`) and the machine's IP
address (a UDP `connect()` to a *literal* address is a kernel route-table lookup: no packet
leaves, no name resolves, nothing can block — measured 0.03–0.12 ms on the box; a machine with
no route says `n/a`). The app still owns no timer and reads no filesystem of its own — the no-
timer guard passes over the boxed view statically and live, and the pinned interval set
(`nhsd-clock`, `nhsd-system`) is untouched.


## Task Manager (post-release, 2027-01-01)

`dashboard` in the palette and the Start menu opens it — same id, same `▦` glyph, same System bucket,
new title. Owner ruling 2027-01-01 repurposed the P19 widget dashboard into the desktop's **task
manager**, and the rename was ruled cosmetic on purpose: the package directory, the registry id
`"dashboard"` (which the session file and `window.sizes` both key on), the two glyphs, the `system`
category and the test file's name all stayed, and the one field that moved is `AppSpec.title` →
**Task Manager**. The palette row and the Start-menu row follow that single field, which is pinned
rather than trusted.

**One row per open app window.** The window manager is the only data source: `WindowManager.records`
across all workspaces, in opening order (raising a window never reshuffles the list), joined through
`WindowRecord.app_id` to the registry for identity. A row prints identity and state and nothing else —

```
>▦ Task Manager  normal  ws1 ●
 ▤ Files        minimised  ws1 ○
 ▣ About nhsd   maximised  ws2 ○
```

the selection marker (`>`), the app's expanded glyph, the window's own title, the state **word**, the
workspace number (1-based, the taskbar switcher's numbering) and the focused marker (`●`/`○`). No
colour carries any of it: a monochrome terminal reads the same line. A window whose `app_id` is `None`
is run data — a launched command or a discovered `.desktop` program, §3 — so it gets no row, and a
title that arrives from a child program through OSC is control-stripped and markup-escaped before it is
printed (§9).

**A detail frame is user-initiated, never automatic.** Clicking a row, or **enter** on the selected
row, toggles an inline `Section` under it showing geometry, state, workspace, running-since and the
app's category — read at that moment. Nothing in this window changes what the user is looking at on its
own: no timer, no polling, and `windows_changed` refreshing an open detail is allowed but not relied
on, because a drag publishes nothing (`apply_desired` — §7's repaint-storm reasoning, left exactly as it
is). The cost is stated rather than hidden: a detail opened before a drag can show the pre-drag
rectangle until the next focus, close, open or title event. Folding it and opening it again re-reads the
record.

**Three doors, and the mouse never steals one.** A plain click toggles the detail; **ctrl**+click
focuses that window; and the keyboard reaches all of it — **up**/**down** move the selection, **enter**
toggles, **f** focuses the selected row's window (`f` is app-local: enumerated against
`shell/actions.py`'s `GLOBAL` chords and `app.py`'s before it was chosen, and pinned absent from both).
A window parked on another workspace is focused through the desktop's existing open/re-focus door — the
§3 singleton path the palette uses — so the workspace switch and the activation are one deliberate act,
and `WindowManager.focus()` still refuses a cross-workspace record exactly as §4 decided. Rows consume
their own mouse presses, so a click inside the task manager never raises the task manager's own window;
the frame's resize corner is the one press handed back to the window manager, and both facts are pinned.
Exit and Kill buttons are **not** in this version (owner: deferred).

**The strip that stayed.** Ruling 1 keeps a compact machine-stats strip — `up`, `load`, `mem` as
`MetricTile`s — reading the desktop's existing `SystemService` snapshot through the existing
`system_changed` signal, so `widgets/metric.py` keeps two *real* consumers and its architecture guard
passes on merit with zero guard edits. `nhsd.services.system` remains the only service this app imports.
Per-app CPU, RAM and process counts are absent because the desktop does not sample them (see *Known
limits*); `?` still stands for anything it does not have.

**Size: inherited, and audited.** No `default_size` and no `min_size` override — §14's confirmed 48×12 /
32×8 still governs, and the layout fits inside it. Measured: content 46×9 gives a 1-row strip over an
8-row list, six windows whole with no scrollbar; the 32×8 floor gives content 30×5, a 26-column row
budget after the reserved scrollbar gutter, every row exactly one row tall (the line is sized to the
box, so nothing reflows), four windows whole, and a fifth row or an open detail scrolling to reach —
never a silent clip. Record: `architecture/development-notes.md` 2027-01-01; tests:
`tests/test_dashboard.py` (87), `tests/test_wm.py` (the `opened_at` legs).


## Configuration

JSON, via the standard library only. Layers, highest wins: `--config PATH` (replaces the user
file *and* skips system drop-ins) > user file > system drop-in > dataclass defaults
(`nhsd/settings.py`). The system drop-in is `$XDG_CONFIG_DIRS`/nhsd/config.json — default
`/etc/xdg/nhsd/config.json`, which the P22 package now ships as a root-owned conffile
(see "Debian package & site defaults (P22)" above; §14's open `/etc` decision closed there). Where
`$XDG_CONFIG_DIRS` lists several directories, every readable one is merged in the P0 order —
*later* entries win inside the system layer, and the user layer beats them all (`tests/test_packaging.py`
pins it; §11 P23 verified implementation, docs and tests agree).

| Purpose | Path | Contents |
|---|---|---|
| Config (user) | `~/.config/nhsd/config.json` | preferences; only overrides are written |
| Config (site) | `/etc/xdg/nhsd/config.json` | admin layer, shipped by the package; root:root 0644, merged below the user file |
| State | `~/.local/state/nhsd/session.json` | the desktop's transient state (P7): open windows, geometry, workspace, per-app state — plus (P20) the per-workspace arrangement, where it differs from `shell.layout`; 0600, atomic, delete to recover |
| Cache | `~/.cache/nhsd/logs/nhsd.log` | disposable; rotating, 3 × 512 KiB |
| Cache (index) | `~/.cache/nhsd/search/index.sqlite3` | the P15 path index — disposable cache, delete it and the next open rebuilds from scratch |
| Data | `~/.local/share/nhsd/` | persistent app data (trash, later) |

A malformed, oversized, unreadable, or non-UTF-8 config file **never stops the app**: it falls back to
defaults and shows a warning naming the file and the line/column. JSON has no comments, so any key
starting with `_` is a legal note slot and is ignored by validation.

```
{
  "_note": "wider terminal over the office link",
  "terminal": { "min_cols": 100 },
  "shell": { "clock_seconds": 2.0, "layout": "tiled" }
}
```

## Minimum terminal size

80×24 is the supported floor and is enforced in exactly one place (`NhsdApp._evaluate_size`). Below it the
desktop is replaced by a "Terminal too small" screen; growing back restores it. Push/pop happens only on
threshold crossings, so dragging a terminal edge does not thrash repaints.

## Known limits

- **Notifications stay in-app: DBus/notification-daemon, toasts/animations and tray-icon
  protocols remain parked** (P13 kept §5's decision intact: over SSH there is no display server
  to notify, and the in-app tray is now the complete path). The tray chip is the taskbar's
  `▲ n`, not a system-tray icon — there is no icon protocol to speak.
- **The About panel is an audit read-out, not a security boundary.** It lists what the *running
  desktop* holds — config paths, each open Files window's `DirectoryWatch`, its own children,
  and its own capability detections — and says so on-screen. Everything it describes runs with
  the user's full rights (§9); confinement is `paths.confine` on mutations, not this list. The
  watched-directory row repaints on signals that already fire (window open/close, the existing
  child/system signals): a Files *navigation* without a window event is reflected at the next
  repaint, not mid-second, and no watcher or poller exists just to draw the row.
- **The capabilities readout reports what is knowable, and names its unknowns.** The colour tier
  is Rich's detection (the same call `--version` prints — one source, override-aware); the mouse
  answer comes from the terminal's own terminfo (`kmous` via stdlib `curses`), read once per
  process because ncurses state cannot be re-queried honestly; a broken or absent terminfo says
  `unknown`, never a guess. Synchronized output is Textual's DEC 2026 negotiation state —
  "not negotiated (headless)" and "not confirmed (no answer yet)" are different words on
  purpose. `TERM`/`COLORTERM` are shown as this environment carries them (control-stripped),
  labelled *desktop environment*, and per-`ctrl+t`-window child `TERM` claims are listed
  separately — the host's detection and the child's configured claim never blur into one row.
- **`c` clears the notification history without a confirm — deliberately.** The thing it
  discards is the desktop's own log, not the user's files; a confirmation for that would train
  the reflex §9 warns about. Clearing drops history and unread state together, cannot swallow a
  later push (ids climb past a clear), and leaves future notifications arriving unread and
  counted as usual.
- **The terminal's screen face inherits the pty child's limits, not the line face's.** A pty child
  has no controlling terminal, so job-control signals are not line-discipline-generated (closing
  the window ends the group; `close_pty` is the `kill -9` of this design, called exactly once,
  from the one close path). `ctrl+w` is the WM's close chord and reaches the child only as
  another key — the desktop's global promises (§11 P11's rule) stay kept, and the phase records
  every key it does not forward. P12 hardened the integration and closed it as a *project*: a
  recorded xterm-ops conformance subset (byte streams → model state, adversarial chunking) plus a
  real-PTY colour/OSC-52/soak sweep — the terminal project is delivered, **except** sixel/kitty
  image output and *full* xterm compliance, both deliberately parked (§10 refuses pillow; the
  documented subset is the contract, not a completeness claim).
- **The terminal has no image protocol and no child mouse-reporting.** Sixel/ReGIS/kitty-image
  bytes are consumed to their terminator and discarded (P10/P12 subset table); a program's mouse
  mode (`?1000/1002/1003/1005/1006`) is inert — the window manager owns the pointer, and dragging
  inside a terminal selects *rendered* screen text through Textual's own copy path (P12 fixed a
  crash here where the surface had shadowed the framework's `scroll_offset` contract). This is the
  documented behaviour, not a silent gap.
- **Child OSC 52 is copy-out only.** A program can put text on the user's clipboard (validated and
  size-capped through P9's single bounded seam); it cannot read it back — there is no OSC 52
  query round trip (§11 P9's non-goal, unchanged by P12), and a child's `?` query is refused, not
  answered.
- **Quitting a dirty editor is decided twice, and deliberately so.** The window close path asks Save /
  Don't Save / Cancel per buffer (P6); desktop quit asks once about what the session *cannot* bring
  back (an oversized dirty buffer) before anything is torn down (P7). A small dirty buffer is never
  asked about: it rides in the session file and comes back dirty.
- **`session.json` restores registered apps only.** A launched command's window is run data, not an
  application (§3), so it is not persisted; a restored terminal opens a fresh shell, never a
  resurrected process; an oversize dirty buffer is skipped with a notification, not half-restored.
  The file may contain unsaved editor text — that is why it lives in the private state dir at mode
  0600 (§9), and deleting it is the documented recovery (§6).
- **Very long single lines are slow to *edit*** (a 5 MB minified file costs ~0.5–0.7 s per keystroke):
  textual 8.2.8's cursor/wrap math is O(line length) inside `TextArea`, and fixing that means
  reimplementing the document model — which the phase forbids. The embedded terminal will not run vim
  full-screen to escape that; ordinary multi-megabyte text files edit responsively (measured).
- **The editor is a `TextArea`, so undo granularity is Textual's own** — its checkpoint batching
  (timer, size, edit-kind rules from `textual.document._history`), not a per-token ledger of ours.
- **Workspaces are per-desktop, not per-window-named**: no names, wallpapers or animations (§4), and
  the count change from the Settings app re-homes windows down rather than closing them.
- **`kill -9` (or a hard crash) leaves the terminal in raw mode.** No in-process code can run on
  `SIGKILL`; recover with `reset` or `stty sane`. `SIGHUP`, `SIGTERM` and `SIGINT` all exit cleanly
  with the terminal restored *and the session file valid* (P7: the save happens on the decision, and
  write-on-change has kept the file current since the last settled change). The durable fix for the
  `kill -9` case is the tmux wrapper §7 asked for, delivered in P8 as `nhsd-tmux` — run that (or
  manually `tmux new-session -A -s nhsd -- nhsd`) and a dropped SSH session, even a killed desktop,
  becomes a re-attach instead of a funeral; client-side `ServerAliveInterval 30` /
  `ServerAliveCountMax 3` stops NAT from dropping an idle session in the first place.
- **Clipboard copy is best-effort at the client.** A terminal that ignores OSC 52 — or a tmux with
  `set-clipboard off` — keeps its old clipboard; NHSD's contract is that the exact bytes left
  through the app's channel, and the clipboard policy after that is the client's (§7's way with
  every capability). There is no *read-back*: OSC 52 queries stay unbuilt because nothing here
  could prove the round trip (the phase's own rule), and clipboard history remains §13's deferred
  decision. The prompt `Input`'s framework cut still deletes-then-copies without the editor's size
  guard — single-line widgets, recorded rather than silently altered.
- Textual devtools are not attached by `--debug`: `textual-dev` is not a declared dependency and this
  Textual version exposes no devtools API on `App`. `--debug` means verbose file logging plus a shell
  marker.
- **The Start menu is a launcher, not a runner.** The post-P23 `◆ start` chip opens a categorised
  menu over the *registered* apps only — discovered `.desktop` entries and `ctrl+r`'s typed-command
  door stay in the palette/launcher where P16/P2 put them, and the menu carries no arbitrary
  executables. The run-style command dialog and desktop tiles discussed as future directions are
  **not implemented** (recorded in `architecture/development-notes.md`). The mouse door has no
  dedicated chord by decision: `ctrl+p` remains the keyboard's launcher and §14's confirmed
  decisions own the keyboard. Palette contents are the registry plus the desktop's own doors —
  P16's discovered *Applications* and, since C3 R1, the `⌗` shell rows and `<Window> ▸ action`
  context rows, all at screen level (`WorkspaceScreen.COMMANDS`; the app-level set stays exactly
  the registry's) — while Textual's own
  `SystemCommandsProvider` (Theme/Quit/Keys) remains deliberately not installed.
- **The file manager changes files only inside `files.root`** (default `$HOME`): renames, new folders
  and trash moves are refused outside it, a symlink that escapes the boundary is refused as the link
  it is, and deletion is always a move into `~/.local/share/nhsd/trash` — never a recursive delete,
  not even for the trash itself (a trashed directory that still has contents cannot be purged).
  Reads are not confined; only changes are (§9).
- **P14's copies and moves keep that line**: a copy never overwrites (a taken name becomes
  `x (copy).txt`; a cancelled copy rolls *its own* partial output back through the trash),
  a move is one `os.rename` and **cross-device moves are refused** — the copy-then-trash
  fallback would be a large destructive act hiding behind a rename, so the refusal says so
  and the source stays (`architecture/14` records the decision). Renaming or moving *onto*
  an existing name confirms first, and the confirmation's destination identity is re-checked
  at execution: a substituted path is refused, never destroyed. A *cancelled* external open
  of a dirty editor abandons the open with a report — it never re-asks.
- **P15 indexes paths, not contents — and the watchers see one directory level.** The search
  index stores names and paths only: file *content* search and SQLite FTS are a recorded split
  (§13's option stays open as its own future phase, `architecture/15`), as are `locate`-class
  external indexers and any system-wide walk — the configured roots are the whole universe the
  index knows. A `FileMonitor` notification reports "this directory's mtime moved" and nothing
  more (§0 P4), so a delta refreshes that one level; contents of a brand-new subdirectory land
  when its level is next refreshed (browse, `r`, or a rebuild — never a timer), and a result
  whose path has since disappeared answers "Gone" and is forgotten rather than opened. Deleted
  or renamed roots are detected at plan time (one `stat` each), not polled mid-second.
- **The task manager shows what the desktop already knows — and nothing more.** Its stats strip keeps
  three of `SystemService`'s cached fields (`up`/`load`/`mem`), with P19's limits unchanged: the load
  tile carries the 1-minute value (the triple is the System app's), and a value longer than its cell
  *clips* inside the height-1 line rather than reflowing. Its rows come from the window manager, and
  three things the desktop does not have are therefore **absent, not zero**: per-app CPU, per-app RAM
  and a child-process count — NHSD samples none of them (a registered app is an in-process widget, not
  a process), and the machinery to produce them would be a per-PID poller, which §8, §11 P19's gate and
  the owner's apps-only ruling all refuse. Two more honest limits belong to the rows: a window's
  geometry is shown only in its detail, and `apply_desired` (a drag, a resize) publishes nothing, so a
  detail opened before a drag can show the pre-drag rectangle until the next focus, close, open or title
  event — folding it and opening it again re-reads the record. `architecture/development-notes.md`
  2027-01-01 records the measurement. The notification count is a possible later tile (P13's record),
  not a missing one today, and widget plugins, scripting and panel-resident widgets stay exactly where
  §1/§13 parked them.
- **P20 tiles what fits and says so when it does not.** The grid's cells must each be at least the
  §14 32×8 minimum, so a workspace's tiled capacity is `⌊cols/32⌋ × ⌊rows/8⌋` — four windows at the
  80×24 floor, nine at 100×30. Asking for more is *refused* rather than drawn badly (nothing moves,
  both numbers are named in a notification), which is a hard arithmetic of the confirmed floor, not a
  P20 preference: no arrangement of five 32×8 windows fits an 80×22 layer. Per-window shrinking
  would need a non-uniform arrangement, which is §20's own "no redesign of the geometry system"
  non-goal, so the size axis is the grid's column count and the keys are one operation bound twice.
  A drag under tiling is provisional (the next reflow re-absorbs it, the cached floating rectangle
  survives), a hidden workspace is arranged when it is shown rather than on every event, and the
  six chords are `priority` — so while nhsd runs, a terminal *child* does not receive them, the same
  trade §11 P7 accepted for the workspace pair.
- **The taskbar's window-button row keeps a two-button floor (P20 measured the squeeze;
  P23 fixed it; the post-P23 clock/start row was measured against it).** `#window-buttons` and
  the hint line are the strip's two `1fr` children — the fixed chips (`◆ start`, `▲ n`, `⏻ session`,
  the clock — `⏻ session` left the row for the top panel on 2026-12-03, which only frees 11 cells
  for this region; the switcher joined the cluster the day before) are `width: auto` — so at 100 columns with five windows the
  row once showed one truncated button (measured: 1 cell at 80 columns) — which is also why a
  `· tiled` marker P20 first built there was removed. The sweep gave the button region a
  `min-width` of two full buttons: restore-by-click is reachable, extra windows clip inside
  the region in opening order, the hint line yields its tail (at the 80×24 floor its
  config-path tail was already the part the screen edge clipped — since the enhancement it
  clips inside its own box so the clock keeps the right edge), and the keyboard cycle —
  now walking the same stable opening order in both directions (P23 also fixed the backwards
  `shift+tab` ping-pong `architecture/20` recorded) — reaches every window either way.
- **P21 marks the interface; it does not internationalise the *numbers*.** Translation resolves
  once per process from the environment at startup (`LANGUAGE`/`LC_ALL`/`LC_MESSAGES`/`LANG` —
  Python's own chain), so changing the language means restarting nhsd, and the import-time marks
  (`Binding` descriptions, the key-help table, class-level strings) belong to the launched
  process like everything else. Thousands separators (`1,234`), timestamps, byte/rate/uptime
  units and `strftime` formats stay as the code composes them — locale-formatted *numbers* are a
  later decision with real §8 cost, not plumbing. §11 P23 closed the word-order limits P21
  recorded: the Copy/Move job sentences, the settings applies tag and the tiling notice are
  whole msgids per case (English renders byte-identical; an AST guard refuses the
  fragment-in-slot shapes again). The plurals that genuinely count (`N matches`, `N packages`,
  `Replaced N occurrences`) are `ngettext`, whose rules a catalogue's header supplies. The full
  list of what is deliberately *not* marked (CLI output, service diagnostics that echo machine
  values, settings keys, DataTable column keys, apt/dpkg vocabulary, glyphs) is stated in
  `architecture/21` — and P22's `.deb` deliberately ships **no** `.pot` (recorded decision:
  extraction stays the README's documented recipe, not a build step; a build-generated `.pot`
  would quietly omit the `ngettext` pairs P21 left manual).
- **Two runtimes, one pinned stack: the `.venv` and the `/opt/nhsd` package prefix are
  separate by design.** The dev loop (`make run`/`make test`) uses `.venv`'s PyPI installs;
  the `nhsd` command uses the wheels *the package carried*, resolved identically — neither
  route ever sees Debian's `python3-textual` (2.1.2 in trixie crash-boots this desktop,
  measured) nor each other's copies. Consequences: upgrading the packaged deps means bumping
  `pyproject.toml`'s pins **and** re-running the vendor download + `debian/rules` MANIFEST in
  the same §14 decision (the build fails loudly if they drift); a Debian python minor
  transition (3.13→3.14) forces a package rebuild, because the prefix carries 3.13 bytecode
  and `debian/control` pins `python3 (<< 3.14~)`; and vendored wheels get security fixes via
  rebuild, not `apt-upgrade` — the trade §10's documentary discipline chose over shipping a
  desktop that crashes on apt's version. `Architecture: all` is honest because every bundled
  wheel is pure Python (`py3-none-any`, checked at build).
- **Latency knobs are environment, not config yet.** `architecture.md` §7's slow-SSH recipe is
  Textual's own surface: run with `TEXTUAL_FPS=15 TEXTUAL_ANIMATIONS=none` (and the §11 P7
  "measure with script/pv before adding in-app knobs" rule still applies — the desktop itself is
  already conservative: one interval per strip, diff-before-signal everywhere, capped everywhere).
- **Roadmap completion does not implement the deferrals.** P23 closed the planned phases
  (P0–P23); the work explicitly deferred at, or before, that close stays deferred, by name:
  the **copy-from-history gesture** in the notification tray (P9/P13's recorded "later phase" —
  nothing owns it); the **visual-bell flash** (P11's polish note; P12 chose the subset contract);
  the **cosmetic wordings P21 flagged** — `SUB_TITLE = "P8 desktop"` and the lower-cased
  `label.lower()` power-window titles (user-visible identity strings are product decisions, not
  sweep fixes, so they were kept); **rebuilding/releasing the Debian package with the final P23
  source** (P23's fixes ride the source tree; re-cutting the `.deb` is a release decision P23's
  own non-goals excluded — see "Debian package & site defaults (P22)" above); **package
  versioning/release policy and CI/autopkgtest** (P22's "a build recipe … is enough" stands);
  and every §13 parked item, unchanged. `architecture/23-integration-hardening-sweep.md`'s
  Dispositions carries each deferral with its reason, and `future-expansion.md` remains the
  authoritative parked list; none of it becomes real because the roadmap is finished.

## Layout

`nhsd/app.py` (shell lifecycle, palette) · `nhsd/__main__.py` + `nhsd/tmux_wrapper.py` (the two
launch doors: CLI + restart re-exec, and the P8 tmux survival wrapper) ·
`nhsd/shell/` (screens, strips, `context.py` = `DesktopContext`, `actions.py` = the desktop's action
registry and help-table derivation (C1, C4), `palette.py` = the C3 shell/context command providers,
`keymap.py` = the `keys.map` override validator (C2)) ·
`nhsd/wm/` (window model, view, manager, geometry rules) · `nhsd/services/` (config, logging,
launcher, system, files, search, notify, session, theme, apt (Debian package queries through the
launcher, P17 — the only module besides `launcher.py` that speaks `apt`'s argv) ·
`nhsd/apps/` (`registry.py` + about, system, files,
search, terminal, editor, ide, settings, packages, dashboard, calculator, help, each declaring its
`SPEC` — the list is `registry.APPS`, the one place §3's contract reads) ·
`nhsd/themes/` (built-in theme JSON files; user themes live in `~/.config/nhsd/themes/`) ·
`nhsd/widgets/` (`dialog.py`'s prompt/confirm/choice dialogs,
the notification history modal, the start menu, desktop tiles, the shared menu bar, the AI
chat/region panels, process output, and `metric.py` — the shared `MetricSparkline`/`MetricTile` presentation
earned in P19, used by both `apps/system` and `apps/dashboard`; `keyhelp.py` is gone — C4 retired the
overlay and moved its derivation onto `shell/actions.py`) ·
`nhsd/settings.py` (defaults) · `nhsd/util/` (pure helpers) · `debian/` (P22: the packaging
recipe — `rules` stages the `/opt/nhsd` prefix from `vendor/*.whl` pinned by
`vendor-requirements.txt`, `config/site-defaults.json` ships as the `/etc/xdg/nhsd` conffile,
launchers in `bin/`; nothing else of the repo enters the binary package). Services never import
widgets and only `services/launcher.py` may execute argv — with one P8-documented boundary:
`nhsd/__main__.py` and `nhsd/tmux_wrapper.py` may `os.exec*`, which *replaces* the running
process (the restart re-exec, the tmux wrap) and creates no child to track or reap; the launcher
remains the only process parent and `tests/test_architecture.py` pins the exemption per name;
`settings.py` and `util/` import neither Textual nor Rich; no app imports another app; nothing
outside `apps/registry.py` names an application. `tests/test_architecture.py` enforces all of it.

Licensed under the GNU General Public License version 3 only (GPL-3.0-only).
