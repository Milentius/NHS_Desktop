# `docs/img/` — desktop screenshots, as SVG

These are the NHS Desktop's visual identity in a form a program can read. Each file is a real
`NhsdApp` boot captured by Textual's own `save_screenshot` at **120×36**, so the pixels, the colours
and the text are the desktop's, not a mock-up.

**Why SVG.** SVG is text: the screen arrives as `<text>` runs inside a `<g>`, so anyone — including a
model with no vision — can read what a frame shows without opening it. They also scale for the website
without a second asset. There are no PNGs here on purpose; if the site ever needs them, generate them
from these files rather than re-running the app.

## Committed frames (10)

| File | What it shows | Note |
|---|---|---|
| `desktop.svg` | The shell at work: Editor active (`┏`) and Terminal inactive (`╭╮`) cascading over the desktop tiles, with the top panel and the taskbar (start, window buttons, `⏻ session`, tray, workspace switcher, clock) | Tile labels behind the windows are occluded by them — normal for a live desktop, not a rendering fault |
| `editor.svg` | A real buffer (`~/demo.md`), the `○ saved · 5 lines` status and the per-view key hint line | Content is `tools/demo/notes.md`, committed alongside |
| `terminal.svg` | The terminal surface with a staged stream: prompt, colour output, a progress bar, and the `15×70 · xterm-256color→256` info line | **No child process exists**: bytes are replayed through `launch_pty`'s `on_bytes` door |
| `files.svg` | `~/projects` listed — `0 dir, 9 file`, sizes, the `n↑1/1` sort/page line, the sidebar tree | Sandbox fixture contents only |
| `search.svg` | A completed index search: `12 matches · 11ms`, name/type/path columns | Timings are from the sandbox tree, not a real home directory |
| `settings-desktop.svg` | The Control Panel: numbered category rail, the Desktop pane's `Setting │ Value │ State` table, the `f6 panels` hint | |
| `settings-appearance.svg` | The theme list with the installed marker (`●` on `nhsd-night`) and the `terminal: 256-colour` tier line | Good reference for §6's theme roles |
| `about.svg` | Version, interpreter, the two declared dependencies, "This machine", and what nhsd reads and writes (§9) | Shows `no sample taken yet` — the unsampled metrics state, see below |
| `help.svg` | The Help **app** window — `?`'s destination since C4 R1 retired the overlay — with the derived tab rail and the Desktop tab's key table | Captured 2026-12-09: the sheet is `shell/actions.py:table()`, rendered — the authoritative key list, as shown |
| `tiling.svg` | §20 tiling: Editor / Files / About side by side in a three-cell grid, plus the **old Dashboard window** | Best single frame for the layout; the Dashboard cell and About's metrics show the unsampled state. **Stale since 2027-01-01:** the `dashboard` window in it is the pre-TASKMAN-1 tile dashboard, and the shipped SVGs are frozen — the frame needs a retake, not a caption change |

## Excluded frames (2) — pending retake, deliberately not committed

`architecture/future-improvements.md` §2.4 names the known frame problems. Two frames fail them and
are **not** part of this directory; they exist only in the off-`/tmp` backup until they are retaken:

* **`dashboard.svg` — excluded, and now doubly so.** The widget surface renders its empty-sample state:
  the readouts come out as `cpu ? disk ? / load ? up ? / mem ? net ?` over a largely blank window. That
  is the live product behaviour at capture time, not a broken screenshot, and §2.4's item 1.1 was its
  real fix. A README frame must not present an unpopulated dashboard as the dashboard. **Since
  2027-01-01 the window it would have shown no longer exists**: `apps/dashboard` is the Task Manager
  (owner ruling TASKMAN-1), so a retake is a *new* frame of a different app, and the old capture stays
  out.
* **`startmenu.svg` — excluded.** §2.4's "start-menu void". The category list itself renders, but the
  frame is a small box on an otherwise empty screen and loses the shell context (no panel or taskbar
  line in it at all), so it reads as a void rather than as the start menu in use.

**Borderline, included on purpose** — say the word and they come out or get retaken:

* `terminal.svg` (§2.4 flags a *too-small terminal* frame). This capture reads full-width and its
  staged output is legible, so it was kept; it is the one frame where §2.4's named problem is closest.
* `desktop.svg`, `about.svg`, `search.svg`, `files.svg`, `editor.svg`, `settings-*.svg` — the desktop
  tile row sits partly under the cascading windows, so a few tile labels are cut at the window edge.
  That is window occlusion, not the tile clipping of §2.4, but a retake with fewer windows would show
  the tiles whole.
* `settings-desktop.svg` was not in the original keep-list; it renders clean, so it is in.
* `about.svg` and the `tiling.svg` Dashboard cell both show `no sample taken yet`. Kept because the
  windows' own subjects (the About report, the tiled grid) are intact — they retire with §2.4 item 1.1.
  The `tiling.svg` cell carries a second staleness since 2027-01-01: it shows the tile dashboard, and
  the app that occupies that id now is the Task Manager.

**Retake order, when the owner's hand-verify comes back:** `dashboard` — now a **new** frame of the
Task Manager, since 2027-01-01 the window that id opens is no longer the one the exclusion note
described — then `tiling` (its fourth cell names a window that has changed), then `startmenu`, then any
frame the owner marks. One drift the rethink (C0–C4) did introduce: `desktop.svg`, `tiling.svg` and `about.svg`
still carry the pre-C4 panel hint (`ctrl+p apps`) their 2026-12-03 capture ran under — the shipped hint
is `ctrl+p apps+actions` now, as `help.svg` shows. Retaking those three is the owner's call, same rule
as always; nothing else needs regenerating.

## Regenerating

```sh
.venv/bin/python tools/make_screenshots.py              # every frame, to /tmp/nhsd-screenshots
.venv/bin/python tools/make_screenshots.py --app editor,files
.venv/bin/python tools/make_screenshots.py --list
.venv/bin/python tools/make_screenshots.py --cols 100 --rows 30   # default is 120x36
```

Then promote the frames you want to keep:

```sh
cp /tmp/nhsd-screenshots/<name>.svg docs/img/<name>.svg
```

Output goes to a **scratch dir by design** (`/tmp/nhsd-screenshots`); the pipeline never stages,
commits or pushes anything. It rebuilds its sandbox from scratch each run, boots a fresh app per
frame so no state leaks between them, and reports per-frame timings plus child-pid diffs as evidence
that it spawned nothing.

## Privacy: scrubbed by construction, not cleaned up afterwards

* `HOME` and every `XDG_*` variable point into the sandbox, so every path that can reach the screen —
  the `cfg:` line, the Files listing, the tiles' `~` shortcuts, the trash, the search index, the log —
  is a `/tmp/nhsd-screenshots/...` path.
* `socket.gethostname()` is patched **before the app is built**, so the panel identity line and
  `SystemService` render `demo-host`; nothing reads the machine's real name.
* The user is `demo@demo-host`, from `tools/demo/terminal-demo.txt`.
* The terminal is a canned byte stream replayed through `launch_pty`'s own `on_bytes` door. No pty, no
  shell, no child process — and the repo's real `tests/fixtures/term/htop.raw` is deliberately **not**
  used here, because it contains a real username.
* Verified on these files: zero occurrences of the machine's hostname, of the real username, or of a
  private address. Re-run that check after any regeneration:

```sh
grep -c 'solaris\|milentius\|10\.0\.0' docs/img/*.svg   # must be zero for every file
```

*(Substitute whatever identity patterns apply to the machine taking them — the point is that the check
is run on the committed files, not assumed from the pipeline's intent.)*

## Two quirks of the format, so nobody is surprised

* Textual's export pulls the FiraCode webfont from a public CDN and links textualize.io. That affects
  **rendering only**: the screen content is embedded as real `<text>`, so reading a frame never needs
  the network or a font.
* Each frame carries the wall clock from its capture run (visible in the taskbar). Every frame here is
  from the **2026-12-03** run except `help.svg`, retaken **2026-12-09** with the Help app (C5); 2026-12-03
  is still the date to re-check against if the shell's strips or the theme have since moved (see the
  hint-line drift named under the retake order).
