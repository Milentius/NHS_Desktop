# File manager (Phase P4)

> Verbatim split of `../architecture.md` — the original document, preserved unchanged and
> authoritative. This file copies: the §11 "P4" roadmap entry and the §0 "P4 implementation
> addendum". Cross-phase rules P4 builds on live in `performance.md` (§8) and
> `security.md` (§9).
> "§n" references point to numbered sections of the original; see `README.md` for the map.

*Roadmap entry — original §11:*

**P4 — File manager**
Objective: first substantial app; proves the worker + fs discipline.
Components: `services/files.py` (bounded `scandir` in thread worker, `FileMonitor` on current dir only),
`apps/files` (DataTable listing + Tree navigation, contextual actions, trash not `rmtree`,
`is_relative_to` confinement), path display utilities. Because `Tree` has no lazy-node API in 8.2.8 (§8), the
tree must populate each node's children on expand by hand and the directory table must be bounded/paged —
`os.scandir` results are not a widget list.
Deps: none new.
Gate: opening a 100k-entry directory keeps the UI responsive and shows progress; deleting protects the
root; symlink escape attempts are refused with a test; watching does not poll the whole tree; sorting/
refresh/filters work by keyboard.

> **P4 delivered 2026-10-05.** Every gate item has a test *and* was re-run over a real tty against a real
> 100,000-entry directory (§0 P4 addendum). Suite: **487 → 629 tests**, dependencies unchanged. The P4
> cases live in `tests/test_files.py` (118: scans, boundary, trash, watch, mutations),
> `tests/test_filemanager.py` (69, new: table bounds, keyboard, tree, watcher, trash through the UI,
> worker discipline, registry integration, and `LargeDirectoryGateTest` over 100k real files),
> `tests/test_architecture.py` (30, including the new `DeletionSafetyTest`) and `tests/test_paths.py` (17).
> Real-pty checks: 21 → 34.
> What shipped: `DirectoryScan` (resumable bounded enumeration) and `DirectoryWatch` (one `FileMonitor`,
> one path) in `services/files.py`; the §9 boundary as pure functions in `util/paths.py` (`absolute`,
> `resolve`, `shorten`, `within`, `confine` → `Confine`); the trash (`move_to_trash` / `list_trash` /
> `restore_from_trash` / `purge_trash_entry` / `empty_trash`, `os.rename` only, a `info.json` manifest per
> item under `~/.local/share/nhsd/trash`); `create_directory` / `rename_entry` / `guard`; `ConfirmScreen`
> in `widgets/dialog.py`; `apps/files/tree.py` (hand-populated `Tree`, directories only, one read per
> expansion, generation-stamped so a stale load cannot write to the DOM); `apps/files/view.py` (paged
> bounded table, keyboard sort/filter/refresh/hidden/paging/peek/trash/mkdir/rename, indeterminate
> `ProgressBar` plus live counts, width-adaptive status line).
> Measured corrections to the phase's own plan, all in §0's P4 addendum: the tree must be built on plain
> `Tree` because `DirectoryTree` stats every entry on the event loop; `Tree` labels go through
> `Text.from_markup` unless overridden; `is_mounted` is not a teardown guard; `Path.is_dir()`/`exists()`
> re-raise `EACCES` on 3.13; `Pilot` has no `type()`; the walk was slow because of *our* repaints, not
> `scandir`; and a one-row `Static` silently clipped the sort/page markers at the default window size.
> One small P1 integration change was required (§0 P4 addendum): `Window.focus_content()` gives the
> keyboard to the window's content. Focusing the frame made every app-level binding below it unreachable;
> no earlier app read a key from inside its own window, so the WM had never needed it. `AppSpec` geometry,
> the registry, the WM's stacking/clamping rules and the taskbar are otherwise untouched — in particular
> `files` keeps `default_size=None`, because §14 confirmed there is to be no per-app geometry.
> Deliberate non-scope for P4, all of it belonging to a later phase: no recursive delete of any kind
> (purging a trashed directory that still has contents is **refused** — see "Known limits"); no rename of a
> file onto an existing name; no copy/move actions (only trash and rename); no clipboard integration (§14's
> deferred decision); no system-wide indexer (`locate -d` is P8's trigger, and nothing here walks a tree);
> no inotify/watchdog (§10 — the watcher is one `os.stat` per tick on the directory in view); no tree
> virtualisation beyond the cap the service already enforces; and the file manager does not own the window
> title, so the Files window keeps saying "Files" while the status line carries the path.

### P4 implementation addendum (verified in `.venv` against real input, 2026-10-05)

Facts this phase added, each measured against textual 8.2.8 / rich 15.0.0 in the project `.venv`, or on a
real filesystem / real tty. Several of them invalidated the design I first wrote, so they are recorded in
full rather as "do not assume this API exists".

- **`Tree` in 8.2.8 has no lazy-node API and no public child-adder.** There is no `add_children()` on
  `Tree`, no `Node.lazy`, and `Tree.set_loading()` is only a spinner. The public surface is
  `TreeNode.add(label, data=…, allow_expand=…)`, `add_leaf()`, `remove_children()`, `reset()`,
  `get_node_by_id()`, `move_cursor()`, `select_node()`, plus the `NodeExpanded` / `NodeSelected` messages.
  The hand-populated tree §8 required is therefore: `NodeExpanded` → one bounded `list_directory` in a
  worker thread → `node.add(...)` for the children. `DirectoryTree` does the same thing internally
  (`_add_to_load_queue` on expand, `_loader` in a worker), but it calls `self._safe_is_dir(path)` for
  **every child inside `_populate_node`, which runs on the event loop** — one `stat` per entry on the
  loop, and `path.expanduser().resolve()` per node. That is a fine default for a source editor's sidebar
  and not acceptable for a 100k directory on this box, so `apps/files/tree.py` builds on plain `Tree`.
- **`Tree.process_label` runs a `str` label through `Text.from_markup`.** A directory literally named
  `[b]bold` is then *displayed* as `bold` — the name on screen is not the name on disk, which §9 forbids.
  Passing `rich.text.Text` objects (or overriding `process_label`, as `PathTree` does) keeps it literal.
  Base `Tree.process_label` also does `text.split()[0]`, which splits on **newlines**, not spaces — so
  names with spaces survive once control characters have been stripped by `safe_name` (verified).
- **`Widget.is_mounted` is not a teardown guard.** Measured: `on_unmount` fires while `is_mounted` still
  returns `True` for the same widget, and Textual removes a container's **children before the container
  is told**. A scan finishing in that window calls `query_one("#files-status")` and raises `NoMatches`,
  which escapes as a `WorkerFailed` → crash screen. Every paint path in `apps/files/view.py` and `tree.py`
  therefore checks a view-owned `_torn_down` flag set in `on_unmount`, and uses `query_one_optional`.
  Cancelling workers in `on_unmount` is also explicit, not left to the framework.
- **Focusing a widget you just made visible does not take effect in the same handler.** `Widget.focus()`
  routes through `app.call_later(set_focus)` → `Screen.set_focus(widget)`, which silently ignores a widget
  that is not `focusable` yet. The filter box is `display: none` until the `filtering` class is set, so
  `set_class(...)` + `focus()` in one action only works because the layout lands before the next key
  arrives — a pty test that types in the same breath as the `f` press loses characters. The harness pumps
  between them; the product is not relied on for it.
- **`Window.focus()` does not reach the window's content, and bindings resolve upward.** 8.2.8's
  `Widget.focus()` focuses exactly that widget (`Screen.set_focus(self)`; it does **not** descend to a
  focusable child), and binding resolution walks from the *focused* widget toward the root. So while the
  WM focused the `Window` frame, every binding declared **below** it — the whole file manager keyboard —
  was unreachable. This was invisible until P4 because no earlier app read a key from inside its window.
  `Window.focus_content()` now hands the keyboard to the content's `initial_focus()` widget (or its first
  focusable descendant), falling back to `window.focus()` when there is none, which is why the P1/P2/P3
  window tests still pass unchanged.
- **`Pilot` has no `type()` in 8.2.8** — only `press`, `click`, `mouse_down/up`, `hover`, `pause`,
  `resize_terminal`. "Type into the filter box" is `await pilot.press(*"small")`, and a test that assumed
  `type()` fails with `AttributeError`, not with a useful signal.
- **Textual's `FileMonitor` is a poller with an add-only path list.** `FileMonitor(paths, callback)`
  stores `self._paths = set(paths)`, `check()` does one `os.stat` per path and compares the **maximum
  mtime**, and `add_paths()` only ever *adds*. Re-pointing a watcher at a new directory therefore has to
  construct a new monitor, not call `add_paths` — otherwise navigating ten directories leaves it polling
  ten, which is §8's "watched dirs only" violated one stat at a time. It is also mtime-only: a file's
  *contents* changing does not fire it, and on tmpfs a directory mtime is coarse enough that two changes
  inside the same tick read as one — tests drive it with `os.utime` + `poll()`, never by creating a file
  and hoping.
- **`ProgressBar(total=None)` is a real indeterminate bar** in 8.2.8 (`_progress`/`percentage` special-case
  `None`). The scan cannot know a directory's size before reading it, so the bar shows work in progress and
  the *numbers* carry the quantity — a percentage for an unknown total would be invented.
- **Python 3.13 `Path.is_dir()` / `is_file()` / `exists()` re-raise `PermissionError`.** They only swallow
  the "does not exist" family (`ENOENT`/`ENOTDIR`/`ELOOP`…), not `EACCES` — measured directly. Every one of
  them in a mutation path is therefore wrapped (`is_directory`/`is_file`/`exists` in
  `services/files.py`); without this, trashing a file inside a `chmod 000` directory raised out of the
  service and into a worker.
- **`Path.resolve(strict=False)` neither raises nor fully resolves in two cases that matter to §9**: a
  component it may not search (`EACCES`) and a symlink loop (`ELOOP`) both return the *written* path. So
  "cannot resolve" is not a reliable signal to gate a permission on — the guard permits, and the kernel
  refuses at the operation (`os.rename` → `EACCES`), which is reported. A symlink loop is safe for the
  same reason `os.rename` is: renaming a symlink moves the **link**, never its target.
- **Real-filesystem costs** (aarch64 SBC, tmpfs, 100,000 entries, the actual `os.scandir` path):
  create 100k files 2.9 s; full `readdir` iteration by name **0.11 s**; `is_dir(follow_symlinks=False)`
  over all 100k 0.09 s (the d_type from readdir, no extra syscall — which is why classification does not
  `stat`); `stat(follow_symlinks=False)` over all 100k 0.43 s; hybrid batched scan keeping 2,000 and
  counting the rest **0.11 s**; sorting 2,000 entries 1 ms; one filter pass over 2,000 entries 0.15 ms.
  A `rmtree` of that directory costs 0.57 s, which is the work the trash rename avoids entirely.
- **The walk's cost was in the UI, not the filesystem.** With `scan_batch=25`, a 100k directory took
  **minutes**: every fifth hop rebuilt the table (`DataTable.clear()` + rows + cursor + a full compositor
  diff). Measured with `scan_batch=200` and the paint policy now in `_load` — first hop paints the table,
  later hops update the status line at most every 100 ms, the final hop paints the table once — the walk
  runs in seconds and the pty stays responsive throughout (p95 reaction under Textual's own 500 ms
  "slow" boundary, asserted in `LargeDirectoryGateTest` against a real 100k directory).
- **A one-line `Static` clips at the widget's right edge, and what it loses is the tail.** At the 48×12
  default window the verbose status line ("path, counts, showing X of Y (capped), sort field, page")
  pushed the **sort and page markers off-screen**, i.e. the two facts that tell a keyboard user what their
  last keypress did. `_status_text` now chooses by measured width: the long form above 62 columns,
  `compact_status` below, which composes path → counts (or the filter's "N of M match") →
  `n↑1/100` and **drops whole segments by priority** (`fit_segments`) instead of letting the renderer
  truncate. `on_resize` recomputes it, because the first paint happens before the widget has a width.
- **`shutil.rmtree` is not in this codebase, and `tests/test_architecture.py` now proves it by parsing
  every file in `nhsd/`** (`DeletionSafetyTest`, with a detector probe test that fails if the AST walk
  stops seeing `shutil.rmtree(...)` / `rmtree(...)` / `shutil.move(...)` / `os.removedirs(...)`).
  `shutil.move` is on the banned list because its cross-device fallback is copy + recursive delete;
  `move_to_trash` uses `os.rename` alone and reports `EXDEV` as a refusal.
- **§11 P4's "path display utilities" and §2's `util/paths.py` comment** ("expanduser, confine-to-root,
  relative display") are now literally true: `absolute`, `resolve`, `shorten`, `within` and `confine`
  live there as pure stdlib functions returning a verdict (`Confine`, with `requested`/`resolved`/`reason`),
  and `services/files.py` applies them. Keeping the policy in `util/paths.py` is what lets §9's rules be
  unit-tested without a service, a widget or a filesystem.
- **§2's "one app = three files" held**: `apps/files/` is `__init__.py` (spec + start path), `view.py`
  (the window) and `tree.py` (the hand-populated navigation tree). Everything that touches the disk or
  decides whether a change is allowed is in `services/files.py`, where the architecture test says it
  belongs.
- **PTY harness: asserting on an accumulating byte stream is asserting on every frame since the last
  `clear()`.** Textual repaints by diff, so a row that did *not* change is never re-transmitted: after
  `clear()`ing **after** a keystroke, a check for the filtered row finds nothing, and the failure looks
  like a broken filter. The P4 checks clear **before** the action they are testing, and assert on facts
  that must be re-written (a changed status segment, a newly painted dialog). `expect`/`refuse` also
  cannot see a *removal* in a diff stream, which is why the filter assertion is "the counts changed to
  1 of 2 match" rather than "beta.txt is gone".

