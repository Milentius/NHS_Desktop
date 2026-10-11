# nhsd

A terminal-native desktop environment for a small ARM SBC, driven over SSH. Currently **Phase 16 (P16)**:
the P1 window manager, the P2 services/apps and the P3 launcher (an app registry behind Textual's command
palette on `ctrl+p`, `DesktopContext` as the one object applications receive, singleton window reuse
handled by the window manager), the P4 file manager — bounded, paged, keyboard-driven, confined to
`files.root`, and deleting into a trash rather than recursively — the P5 interactive machinery (a batch
path that never touches the tty, and the `run_interactive` service whose suspend path P7 kept as tested
machinery while removing it from the desktop's doors),
P6: `ctrl+l` opens the text editor (a real `TextArea`: open, edit, atomic save, an unsaved-changes
decision when closing a dirty buffer, and a 5 MB file that loads while the UI keeps painting),
`ctrl+g` opens Settings (every schema field in one grouped screen, validated and saved through the
config service, live where a live consumer exists, honest about the rest), and themes are files:
`nhsd/themes/*.json` plus `~/.config/nhsd/themes/*.json`, with an explicit ANSI map so an 8-colour
`TERM=xterm` session gets a correct 8-colour desktop instead of an RGB approximation — and P7:
the desktop survives your workflow. `ctrl+t` is a real shell *in a window* now, not a suspend the
desktop disappears into; workspaces switch on `alt+1..9` (kitty-protocol clients) or
`ctrl+pageup`/`ctrl+pagedown` (the classic wire); and `~/.local/state/nhsd/session.json` rebuilds
the windows, geometry, workspaces and dirty-editor buffers a quit left behind — see
`architecture.md` §11. And P8: the desktop survives your *connection* too — `nhsd-tmux` wraps the
session so a dropped SSH link resumes instead of killing the desktop, `ctrl+delete` opens a session
menu that can restart the desktop without touching the SSH session, and shutdown/reboot/suspend
ask the machine by name and print the command for you if polkit says no (§7, §9). And P9: text reaches the user's terminal clipboard over OSC 52 — `c`/`C` in Files, `ctrl+c` on any selection — capped, data-not-markup, with paste arriving as ordinary terminal input; no X11, no daemon, no new dependency. And P10: the real terminal's core now exists as a pure library — `nhsd/term/` is a documented VT100/xterm-subset **screen model + byte-stream parser** (cells, attrs, cursor, scroll region, wrapping, tabs, alternate screen, SGR incl. 256-colour and truecolour as data, bounded everything), chunk-invariance-tested and benchmark-gated, with zero Textual and zero pty contact; and P11 mounts that model in the Terminal window: `ctrl+t` now parses and paints the pty stream (full-screen programs as window content), with the P7 line face kept as `terminal.mode = "line"`. And **P12 hardens it into something trustworthy**: a recorded **xterm-ops conformance subset** (byte streams → asserted model state, every case chunk- and byte-split-invariant) proved the parser against real-program edge cases and fixed two defects in `nhsd/term/`; **24-bit colour is verified passthrough at the truecolour tier** and correctly degraded to nearest-256 / nearest-16 at the lower tiers on a real PTY, with the standing `TERM=xterm` no-raw-RGB assertion holding at the floor *and* claimed-256; a **child program's OSC 52 now reaches the same bounded clipboard seam** (validated as untrusted input first, oversized refused — never flooded); and a sustained-traffic + escape-flood **soak on the real wire** keeps fds/threads bounded with zero zombies. The terminal project (P10+P11+P12) is complete, **except sixel/kitty-image output and *full* xterm compliance, both still deliberately parked** (§10 refuses pillow; the documented subset is the contract). And **P13 closes the observability gaps**: the taskbar carries a notification tray (`▲ n`, the unread count, updated by the one existing signal and no new timer), `ctrl+b` opens the bounded history as a `ModalScreen` — severity as a word, ●/○ unread markers, `enter`/`a`/`c` for read / all-read / clear with unit-tested semantics (clearing cannot swallow the next push; eviction evicts unread state), and P7's boot-restored notifications ride the same list; the About panel now states the *actual* watched directories and a live capabilities readout (colour tier, `kmous` mouse capability, DEC 2026 synchronized output, `TERM`/`COLORTERM`, per-window child `TERM` claims) whose tier is the same `detect_capability` call `--version` prints — still exactly four CLI flags, still two dependencies, and DBus/daemon/toasts/tray-icon protocols stay **parked**. And **P14 finishes the file manager**: `y` copies — a file or a whole tree, byte-exact, through a bounded resumable worker — into a prompted directory, `Y` duplicates in place under a free `(copy)` name, `v` moves (one `os.rename`, and **cross-device is refused** by recorded policy with the source provably untouched), `m` onto an existing name asks once through the `ConfirmScreen` family and replaces only after the *identity* it showed is confirmed at the rename instant, `enter` on a file opens it in the editor, and `O` lists the registry's path-opening apps — launched by id, never by command string. P4's deferred mutation surface is complete; the trash is still the only deletion this codebase performs. And **P15 answers "where is that file?" without a terminal-and-`find`**: `ctrl+backslash` opens Search — a bounded background index of file and directory *names and paths* under configured roots, in a disposable stdlib-`sqlite3` cache (`~/.cache/nhsd/search/index.sqlite3`; delete it and the next open rebuilds), walked in resumable P4-shaped hops that never freeze the loop (measured: 100,000 paths cold-indexed in 7–15 s across runs with the UI under Textual's own responsiveness boundary — p95 overshoot 11–33 ms against its 500 ms — and a paired control proving that assertion can fail). Queries run one bounded `LIKE` pre-filter into `textual.fuzzy`'s own engine (the ranking is Textual's; no second search engine was built), and `enter` on a result opens it through **P14's proven path** — registry id, `open_app(id, path=…)`, dirty-guard intact. Watched roots update incrementally from events, everything else refreshes on demand, and nothing re-walks the tree periodically (§8). `/` is never a root; the trash and nhsd's own cache are never walked; symlinks are found, not followed; content search/FTS and `locate`-style system indexing stay recorded non-goals. And **P16 lets the desktop see the machine**: `services/applications.py` discovers the system's `.desktop` entries (stdlib parsing — `XDG_DATA_DIRS` plus `~/.local/share/applications`, spec precedence so a user entry shadows the system one) and lists them under a **new, visibly separate "Applications" palette provider** marked `system app · <id>` — the P3 registry stays the sole source of first-party apps and `NhsdApp.COMMANDS` still holds exactly one provider. A `.desktop` `Exec` is *parsed, never evaluated*: an argument vector built with spec quoting/field-code rules (`%f %u %F %U %i %c %k` resolve at launch against context NHSD actually has — no context means the placeholder is removed, never invented; `$()`, backticks, `;` and `|` stay literal bytes), which reaches `LauncherService` as argv through the same no-shell door as `ctrl+r`. `TryExec` is honoured by resolution and never executed; `Hidden`/`NoDisplay` skip; icons map to a single text glyph (no image decoding); a malformed file degrades to a bounded warning and can never hide a valid app or block boot; a launched window is `app_id = None` run data (§3); and a **`Terminal=true` entry opens NHSD's own terminal window** with the entry's argv on the established pty. One background scan at mount — no keystroke reads the filesystem, no periodic rewalk, no new dependency, no new settings key, no plugin system.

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
`architecture.md` §0 was verified against. `.venv/` is gitignored; never commit it.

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
| Open any registered app | — | `ctrl+p`, type a name, `enter` (`esc` cancels) |
| Open About / System / Files / Terminal | — | `ctrl+a` / `ctrl+s` / `ctrl+f` / `ctrl+t` |
| Open Editor / Settings | — | `ctrl+l` / `ctrl+g` |
| Switch workspace | — | `ctrl+pageup` / `ctrl+pagedown`; `alt+1..9` on kitty-protocol clients |
| Quit the desktop | — | `q` wherever the keyboard is the desktop's; in a terminal/editor/prompt it is a letter being typed |
| Terminal: run a line (line face) | — | type, `enter`; `ctrl+d`/`exit` ends the shell and the window |
| Terminal: keys to the child (screen face) | — | everything the wire can carry — `tab` completes, arrows obey the child's DECCKM mode |
| Terminal: scroll the held history | — | `shift+pageup` / `shift+pagedown`; `shift+home`/`shift+end` jump, any key returns |
| Run a command in a window | — | `ctrl+r`, type, `enter` (`esc` cancels) |
| Session menu: restart desktop / suspend / reboot / power off | click `⏻ session` in the taskbar | `ctrl+delete` |
| Focus / raise | click anywhere in the window | `tab` / `shift+tab` |
| Move | drag the title bar | — |
| Resize | drag the bottom-right corner (2-cell zone) | — |
| Close | click `x` in the title bar | `ctrl+w` |
| Minimise | click the taskbar button to restore | `ctrl+n` |
| Notification tray: read the history | click `▲ n` in the taskbar | `ctrl+b` to open, `esc` to close |
| Tray: mark row read / all read / clear | `enter` on the row | `enter` row · `a` all · `c` clear |
| Help overlay | — | `?` to open, `esc` to close |

Notes:

- Minimising sets `display: none`; the window and its state stay mounted (§4).
- Z-order is DOM child order — raising uses `move_child(window, after=...)` (§4: keyword-only).
- Windows are clamped inside the desktop area on drag, resize and terminal resize, so a title bar can
  never be dragged out of reach.
- The taskbar lists windows in the order they were opened, not by z-order: click targets must not move.
- Active/inactive is shown by border colour, border weight and a `●`/`○`/`-` marker, so it still reads on
  an 8-colour terminal.
- Opening an app that is already open **focuses** its window instead of stacking a second copy (`AppSpec.
  singleton`, answered by `WindowRecord.app_id` in the window manager); closing it lets the next `ctrl+a`
  build a fresh one.
- Taskbar clicks **focus** a window (restoring it if minimised). Clicking the already-active entry does
  nothing — deliberately *not* a minimise toggle; minimise is `ctrl+n`.
- `maximise` is implemented in the model and manager but is **deliberately unbound**: no key or mouse gesture
  is defined for it and none should be invented.
- Window geometry defaults are 48×12 with a 32×8 minimum (`nhsd/wm/geometry.py`) — accepted P1 values,
  recorded with the other confirmed decisions in `architecture.md` §14.


## Data and processes (P2)

Everything that touches the machine outside Python lives in `nhsd/services/`, and apps never read files
or spawn processes themselves (§1). The top panel gains load, free memory and CPU from a `/proc` sample
taken every 3 s (config `system.sample_seconds`); disk usage is on its own slower 30 s cadence, off the
event loop with a timeout, because a dead NFS mount must not freeze a desktop.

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
terminal must never hand the user's terminal over and hope the program gives it back.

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
`singleton`, `workspace`). The command palette, the `ctrl+a/s/f` keys and `DesktopContext.open_app` all
read it (as of P7 also `ctrl+t/l/g`), which is why adding an application touches exactly two places —
its own subpackage, which declares its `SPEC`, and one line in that list (`architecture.md` §3). `tests/test_architecture.py`
enforces both halves: the registry and the directories on disk must agree, and nothing outside `apps/`
may name an application at all.

`ctrl+p` opens Textual's palette. Its app commands come from the registry as the **only app-level**
provider (`NhsdApp.COMMANDS`), so what you can type is exactly what is installed; fuzzy matching is
Textual's own (`textual.fuzzy`), not a second search UI. P16 adds one *screen-level* provider
("Applications") for discovered `.desktop` entries, registered on `WorkspaceScreen.COMMANDS` so the
app-level set stays exactly the registry's (see the P16 section). `ctrl+r` (run a command) is
deliberately *not* in either list — §9 requires a typed command to be visibly separate from app
entries, and a key that opens its own prompt is the separation.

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

`ctrl+f` (or `files` in the palette) opens the first substantial app: a paged directory table beside a
folders-only tree, on the keyboard.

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

**The editor** (`ctrl+l`, or `editor` in the palette) is textual's `TextArea` — deliberately not a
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

**Settings** (`ctrl+g`) is the config schema wearing a UI (§6: "the settings app is the primary
editor"). One row per field, grouped by section, `*` marking each value that differs from its default.
Integers/floats/paths get the existing prompt dialog; booleans and enumerated rows (the theme name, the
colour-system override) act directly. A value is validated by the same `settings.validate()` that guards
boot, so a refused edit changes nothing and the config file can never hold what the loader would reject;
writes go only through `ConfigService.save()` — overrides only, atomic, `0600`. Each row is tagged with
when its change takes effect: **live** (clock/sweep intervals re-arm and the theme repaints on
`config.changed`; the files/launcher/system cadences and the size floor are re-read per use),
**new window** / **new launch** (an existing object holds its old value — Files page size, per-launch
output caps), or **restart** (panel show-* toggles are composed once; the notification history is a
fixed-length deque). The status line names the detected terminal capability and the config path.

**Themes are files.** The service (`services/theme.py`) discovers `nhsd/themes/*.json` (built-ins) and
`~/.config/nhsd/themes/*.json` (yours; same name wins), each a flat JSON map of semantic colour names —
Textual's own roles (`primary`, `surface`, `panel`, `foreground`, …), the same names the desktop's CSS
already reads through `$variables` — with a second `ansi` map for the downgrade. Capability comes from
Rich's detection (`TERM` *and* `COLORTERM`, never `TERM`'s name alone): at 256 colours or truecolour the
`colors` map is used; below that the theme is rebuilt `ansi=True` from the ANSI table — so a plain
`TERM=xterm` session gets the terminal's own eight colours by name, and no raw RGB escape sequence ever
reaches it (the pty harness asserts exactly that, at both required `TERM`s). `theme.name` switches live
(no restart, no polling); `theme.color_system` forces a tier when a terminal lies. A malformed theme
file is skipped with a notification, and an unknown configured name falls back to `nhsd-night` — a bad
file never bricks the only UI (§6).

## Workspaces, sessions and the terminal (P7)

**Workspaces** are §4's model, and the window manager owns them: `shell.workspaces` (default 2,
configurable 1–4, live), every `WindowRecord` carries its workspace, `WindowManager.switch_workspace`
swaps which set is *visible*, and focus is remembered per workspace. A window on another workspace
keeps its geometry, its app state and its child processes, because hiding is `display: none` (the
same mechanism as minimise), not an unmount — measured on 8.2.8: `remove()` is terminal and a
re-mount cannot restore a window's composed children, so unmount-on-switch would destroy exactly
what switching promises to keep (§0 P7 addendum). The taskbar shows the active workspace's windows
plus a `ws 1/2` marker; `alt+1..9` jumps where the terminal protocol supports it, and the
classic-wire pair — `ctrl+pageup` / `ctrl+pagedown` — works over plain xterm (§0 P6's key lesson
again). `AppSpec.workspace` pins an app to a workspace.

**The session file** answers "what survives quitting": `~/.local/state/nhsd/session.json` — the
*state* root, never the config one, and deleting it is the documented recovery (§6). The shell
writes it when a quit is decided (`q`, `ctrl+q`, SIGHUP/SIGTERM, the veto's "yes") and on every
change through a 2-second debounce, atomically (§6: temp + `os.replace`, mode 0600). It records
the open workspace, each registered window's app id, workspace, geometry, minimise/maximised state
and focus, plus whatever an application's own `save_state()` hands back: the editor's path, cursor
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

**Restart desktop** (`architecture.md` §11 P8): `ctrl+delete` — or the taskbar's `⏻ session`
button — opens a session menu whose first option is *Restart the desktop*. The mechanism is the
existing single shutdown path with one remembered answer: the session save runs on the decision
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

## Notification tray & audit (P13)

§5's history finally has the shell half: a **taskbar tray chip** and a keyboard-openable
**history modal**, plus the two audit gaps §9 and §7 left open.

- **The chip** (`▲ n`, first in the taskbar): `n` is the unread count from `NotifyService` —
  filled marker when something waits, hollow (`△ 0`) when the history is read or empty; the
  affordance never moves. It repaints through the existing `notifications_changed` signal and
  writes nothing when the count did not change (§8 diff-before-update); there is **no new
  timer** — the clock and the system sweep remain the only intervals, asserted by
  `tests/test_architecture.py` and a tick-counting regression in `tests/test_tray.py`.
- **Entry points**: `ctrl+b` opens the history (`NotificationHistoryScreen`, a `ModalScreen` —
  §4's true-overlay rule, focus returns where it was on close); clicking the chip is the
  optional mouse door to the same action. The palette deliberately still lists only the
  registry's apps (§14 P3): the tray is a shell surface, not an application.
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

`ctrl+backslash` (or `search` in the palette) opens the search window: a query box over a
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
NHSD's own terminal window** (`create_with_argv` hands the entry's argv to the unchanged `launch_pty`
PTY lifecycle) rather than an unrelated emulator or a silent no-terminal launch. A missing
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

## Configuration

JSON, via the standard library only. Layers: dataclass defaults (`nhsd/settings.py`) ← system drop-in
(`$XDG_CONFIG_DIRS`/nhsd, default `/etc/xdg/nhsd`) ← user file.

| Purpose | Path | Contents |
|---|---|---|
| Config | `~/.config/nhsd/config.json` | preferences; only overrides are written |
| State | `~/.local/state/nhsd/session.json` | the desktop's transient state (P7): open windows, geometry, workspace, per-app state; 0600, atomic, delete to recover |
| Cache | `~/.cache/nhsd/logs/nhsd.log` | disposable; rotating, 3 × 512 KiB |
| Cache (index) | `~/.cache/nhsd/search/index.sqlite3` | the P15 path index — disposable cache, delete it and the next Search open rebuilds from scratch |
| Data | `~/.local/share/nhsd/` | persistent app data (trash, later) |

A malformed, oversized, unreadable, or non-UTF-8 config file **never stops the app**: it falls back to
defaults and shows a warning naming the file and the line/column. JSON has no comments, so any key
starting with `_` is a legal note slot and is ignored by validation.

```
{
  "_note": "wider terminal over the office link",
  "terminal": { "min_cols": 100 },
  "shell": { "clock_seconds": 2.0 }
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
- No Start menu or taskbar launcher button: `ctrl+p` is the launcher, and a mouse-only second way to reach
  the same list is not in any phase of `architecture.md` §11. Palette contents are the registry only —
  Textual's own `SystemCommandsProvider` (Theme/Quit/Keys) is deliberately not installed.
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
- **Latency knobs are environment, not config yet.** `architecture.md` §7's slow-SSH recipe is
  Textual's own surface: run with `TEXTUAL_FPS=15 TEXTUAL_ANIMATIONS=none` (and the §11 P7
  "measure with script/pv before adding in-app knobs" rule still applies — the desktop itself is
  already conservative: one interval per strip, diff-before-signal everywhere, capped everywhere).

## Layout

`nhsd/app.py` (shell lifecycle, palette) · `nhsd/__main__.py` + `nhsd/tmux_wrapper.py` (the two
launch doors: CLI + restart re-exec, and the P8 tmux survival wrapper) ·
`nhsd/shell/` (screens, strips, `context.py` = `DesktopContext`) ·
`nhsd/wm/` (window model, view, manager, geometry rules) · `nhsd/services/` (config, logging, launcher,
system, files, search, notify, session, theme) · `nhsd/apps/` (`registry.py` + about, system, files,
search, terminal, editor, settings, each declaring its `SPEC`) ·
`nhsd/themes/` (built-in theme JSON files; user themes live in `~/.config/nhsd/themes/`) ·
`nhsd/widgets/` (key help, prompt/confirm/choice dialogs, the notification history modal,
process output) ·
`nhsd/settings.py` (defaults) · `nhsd/util/` (pure helpers). Services never import widgets and only
`services/launcher.py` may execute argv — with one P8-documented boundary: `nhsd/__main__.py` and
`nhsd/tmux_wrapper.py` may `os.exec*`, which *replaces* the running process (the restart re-exec,
the tmux wrap) and creates no child to track or reap; the launcher remains the only process parent
and `tests/test_architecture.py` pins the exemption per name; `settings.py` and `util/` import neither Textual nor Rich;
no app imports another app; nothing outside `apps/registry.py` names an application.
`tests/test_architecture.py` enforces all of it.
