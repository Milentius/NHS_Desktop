# nhsd

A terminal-native desktop environment for a small ARM SBC, driven over SSH. Currently **Phase 9 (P9)**:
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
ask the machine by name and print the command for you if polkit says no (§7, §9). And P9: text reaches the user's terminal clipboard over OSC 52 — `c`/`C` in Files, `ctrl+c` on any selection — capped, data-not-markup, with paste arriving as ordinary terminal input; no X11, no daemon, no new dependency.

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
nhsd --version       # versions + detected colour system; never starts the UI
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
| Terminal: run a line | — | type, `enter`; `ctrl+d`/`exit` ends the shell and the window |
| Run a command in a window | — | `ctrl+r`, type, `enter` (`esc` cancels) |
| Session menu: restart desktop / suspend / reboot / power off | click `⏻ session` in the taskbar | `ctrl+delete` |
| Focus / raise | click anywhere in the window | `tab` / `shift+tab` |
| Move | drag the title bar | — |
| Resize | drag the bottom-right corner (2-cell zone) | — |
| Close | click `x` in the title bar | `ctrl+w` |
| Minimise | click the taskbar button to restore | `ctrl+n` |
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
over SSH there is no display server to notify (§5).

**The Terminal window (`ctrl+t`, P7) is a real shell inside NHSD.** It is the desktop's answer to
"open a terminal": an ordinary window — title bar, taskbar button, `ctrl+w`, WM geometry — running
`$SHELL` on a real pty (`pty.openpty()` + `loop.add_reader`), which the shell talks to through
`LauncherService.launch_pty` (argv still executes in exactly one place). Output is scrubbed of
escape sequences and rendered as bounded lines; the command line sends one line per Enter; a window
resize re-issues `TIOCSWINSZ`, so `stty size` follows the drag. When the shell exits the window
closes, and closing the window ends the whole process group — no orphans, no zombies, and every
failure (no pty, no program) is a status line plus a notification, never a lost screen. It is
deliberately a **line** terminal, not an xterm emulator: full-screen programs (htop, vim's UI)
refuse or print honest nonsense *inside the window* instead of taking the desktop away — the VT
screen model remains `architecture.md` §11's separate 5b project. What P5's 5a suspend path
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

`ctrl+p` opens Textual's palette with the registry as its **only** provider, so what you can type is
exactly what is installed; fuzzy matching is Textual's own (`textual.fuzzy`), not a second search UI.
`ctrl+r` (run a command) is deliberately *not* in that list — §9 requires a typed command to be visibly
separate from app entries, and a key that opens its own prompt is the separation.

Every application receives one object, `nhsd/shell/context.py::DesktopContext` — `app`, `config`,
`launcher`, `system`, `files`, `notify`, `wm`, plus `open_app(id)` and `post_exit(message, …)` for
notifying the user without importing the shell. Nothing else is reachable from inside an app window.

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
| `?` | this list, inside the window |

Nothing needs the mouse; clicking is a convenience.

Two rules shape it. **A directory listing is data, not widgets**: the scan is bounded by `files.max_entries`
and the table only ever materialises `files.page_rows` of them, and the walk advances in `files.scan_batch`
chunks with a thread hop between each, so a 100,000-entry directory paints progress and keeps answering
keys instead of freezing (`architecture.md` §8, §11 P4). **Changes are confined, reads are not**: browsing
goes anywhere the user can read, but `d`, `n` and `m` are only permitted at or below `files.root` (default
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
command out of a toast needs the notification history to grow an action — that is P13's, not here.)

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

## Configuration

JSON, via the standard library only. Layers: dataclass defaults (`nhsd/settings.py`) ← system drop-in
(`$XDG_CONFIG_DIRS`/nhsd, default `/etc/xdg/nhsd`) ← user file.

| Purpose | Path | Contents |
|---|---|---|
| Config | `~/.config/nhsd/config.json` | preferences; only overrides are written |
| State | `~/.local/state/nhsd/session.json` | the desktop's transient state (P7): open windows, geometry, workspace, per-app state; 0600, atomic, delete to recover |
| Cache | `~/.cache/nhsd/logs/nhsd.log` | disposable; rotating, 3 × 512 KiB |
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

- **The terminal is a line terminal, with line-terminal costs.** No VT screen model: full-screen
  programs (htop, vim's UI) refuse or emit nonsense *as text inside the window* — `TERM=dumb` makes
  the refusal honest — and a pty child has no controlling terminal, so job-control signals are not
  line-discipline-generated (closing the window ends the group; `close_pty` is the `kill -9` of this
  design, and it is called exactly once, from the one close path). The full embedded terminal — a
  documented VT subset, a real screen model — remains `architecture.md` §11's 5b project, with the
  §11 P5 note's warning that it is its own multi-session piece of work, not a P7 leftover.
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
- **Latency knobs are environment, not config yet.** `architecture.md` §7's slow-SSH recipe is
  Textual's own surface: run with `TEXTUAL_FPS=15 TEXTUAL_ANIMATIONS=none` (and the §11 P7
  "measure with script/pv before adding in-app knobs" rule still applies — the desktop itself is
  already conservative: one interval per strip, diff-before-signal everywhere, capped everywhere).

## Layout

`nhsd/app.py` (shell lifecycle, palette) · `nhsd/__main__.py` + `nhsd/tmux_wrapper.py` (the two
launch doors: CLI + restart re-exec, and the P8 tmux survival wrapper) ·
`nhsd/shell/` (screens, strips, `context.py` = `DesktopContext`) ·
`nhsd/wm/` (window model, view, manager, geometry rules) · `nhsd/services/` (config, logging, launcher,
system, files, notify, session, theme) · `nhsd/apps/` (`registry.py` + about, system, files, terminal,
editor, settings, each declaring its `SPEC`) ·
`nhsd/themes/` (built-in theme JSON files; user themes live in `~/.config/nhsd/themes/`) ·
`nhsd/widgets/` (key help, prompt/confirm/choice dialogs, process output) ·
`nhsd/settings.py` (defaults) · `nhsd/util/` (pure helpers). Services never import widgets and only
`services/launcher.py` may execute argv — with one P8-documented boundary: `nhsd/__main__.py` and
`nhsd/tmux_wrapper.py` may `os.exec*`, which *replaces* the running process (the restart re-exec,
the tmux wrap) and creates no child to track or reap; the launcher remains the only process parent
and `tests/test_architecture.py` pins the exemption per name; `settings.py` and `util/` import neither Textual nor Rich;
no app imports another app; nothing outside `apps/registry.py` names an application.
`tests/test_architecture.py` enforces all of it.
