# NHS Desktop — Architecture and Implementation Roadmap

Planning document for a terminal-native desktop environment built on Python + Textual, running on an ARM
SBC and used over SSH. This is a plan, not an implementation.

Package and CLI name: **`nhsd`** (decided, §14). It is the primary executable and the name used for all
config/state/cache directories.

Decisions recorded and revised 2026-10-02 in §14 (name/CLI flags, **project-local `.venv`**, 80×24 minimum, no
login ownership, JSON persistence, psutil deferred pending measurement) supersede any earlier proposal in this
document; the **"Confirmed 2026-10-03"** list in §14 closes the items P0/P1 left open (demo-window key,
window geometry defaults, taskbar click semantics, unbound maximise, `--config` behaviour, exact pins,
`--debug` scope, `platformdirs` exclusion). The venv decision replaces an earlier "system Python + user-local,
no venv" plan; any remaining trace of that older plan is a bug to report, not an alternative to support.

---

## 0. Verified environment baseline

Everything below was measured on the target machine, not assumed. Re-verify before relying on it.

| Fact | Value | Consequence |
|---|---|---|
| Target hardware | aarch64, kernel `6.6.98-5-aw2511`, 8 CPUs, 7.7 GiB RAM, 3.9 GiB swap | This dev box **is** the SBC. No cross-compiling; measure performance in place. |
| OS | Debian 13 (trixie) | Debian packaging conventions apply later. |
| Python | 3.13.5 at `/usr/bin/python3` (system). Project requires **Python 3.13+**. | `tomllib` is stdlib (read-only TOML). 3.13 syntax is safe. |
| Environment | **Project-local `.venv` at `~/projects/nhs_desktop/.venv`** (decided, §14). Not created yet. | Every run/test/install command goes through the venv. The system interpreter's packages are irrelevant to the project. See "Python environment" below. |
| venv prerequisites | `python3-venv` + `python3.13-venv` installed; `venv`/`ensurepip` import; `python3-pip-whl` present | `python3 -m venv .venv` works here with **no `apt` step**. Verified read-only; not executed. |
| System pip status | `/usr/lib/python3.13/EXTERNALLY-MANAGED` exists, no pip config override → user/global pip refused | This is *why* the venv exists. **Do not solve it with `--break-system-packages` or a `pip.conf` override.** |
| Packages in `~/.local` (outside the venv, invisible to it) | textual 8.2.8, rich 15.0.0, platformdirs 4.12.2, PyYAML 6.0.2 (apt, in `/usr/lib/python3/dist-packages`), Pygments 2.21.0, markdown-it-py, linkify-it-py, python-apt | **Declared deps are two: textual, rich** (§10). The §0 API claims were measured against this `~/.local` install and must be re-verified in the venv. |
| **NOT installed** | psutil, pillow, watchdog, tomli-w, httpx, orjson | The "available dependencies" list in the original brief was wrong. Do not write code against them. |
| `TERM` | `xterm`, and `xterm` terminfo is `colors#8, pairs#64` | 8-colour is the guaranteed floor. Truecolour is *not* advertised (`COLORTERM` unset). |
| Mouse | `xterm` terminfo has `kmous=\E[<` | SGR mouse reporting available. |
| Locale | `C.utf8`, `en_AU.utf8` | Unicode box drawing safe; keep `C.utf8` fallback. |
| stdlib `pty`/`termios`/`fcntl` | importable | A real terminal widget is feasible without extra deps. |
| External tools | git, tmux, bash, htop, vim, nano, less, jq, systemctl, loginctl, df, du present; **no rg, fd, fzf** | File manager must use `os.scandir`, not ripgrep. tmux is available (see §7). |
| Framebuffer | no `/dev/fb*` visible to this session | "Multiple screens" means **workspaces**, not physical monitors. |
| systemd user session | `XDG_RUNTIME_DIR=/run/user/1000` | `systemctl --user` / loginctl reachable for power actions. |

Textual 8.2.8 specifics that change the design (each verified against the installed package):

- `from textual import App` **fails**. `textual.__all__ == ['__version__','log','on','work']`. Use
  `from textual.app import App`, `from textual.widget import Widget`, `from textual.screen import Screen, ModalScreen`.
- Ships a **command palette** (`textual.command.CommandPalette`, `Provider`, `SimpleProvider`,
  `SystemCommandsProvider`) and `App.ENABLE_COMMAND_PALETTE` / `App.COMMANDS`. → the app launcher is
  mostly free; do not build one.
- Ships **`textual.file_monitor.FileMonitor`** (polling). → `watchdog` is not needed.
- Ships **`textual.fuzzy`** (`FuzzySearch`, `Matcher`). → no `rapidfuzz`.
- Ships `TextArea`, `Tree`, `DataTable`, `DirectoryTree`, `Sparkline`, `Digits`, `ProgressBar`,
  `TabbedContent`, `OptionList`, `ListView`, `RichLog`, `Tooltip`, `Header`, `Footer`, `HelpPanel`
  (42 widgets in `textual.widgets.__all__`). → text editor and file manager have their heavy parts done.
- Theming: `textual.theme.Theme`, `BUILTIN_THEMES`, `App.register_theme`, `App.available_themes`,
  `App.theme`, `App.get_css_variables()`. There is **no `ThemeManager`** in this version.
- Layouts available in `textual.layouts`: `factory`, `grid`, `horizontal`, `stream`, `vertical`.
  **There is no dock layout** — panel docking must be done with CSS regions/nesting, not `DockLayout`.
- `from textual import work` accepts `thread=True`, `exclusive=True`, `exit_on_error`, `group`, `name`.
  `App.run_worker`, `App.run_async`, `App.set_interval`, `App.set_timer` exist.
- `App` has `suspend()`, `capture_mouse()`, `action_suspend_process()`; drivers include
  `linux_driver`, `linux_inline_driver`, `headless_driver`. `Driver` exposes
  `start/stop/resume/suspend_application_mode`, `can_suspend`, `is_headless`.
- Textual probes DEC **synchronized output** (`\x1b[?2026$p`, `SYNC_START/SYNC_END`) and uses it when the
  terminal replies. Flicker control over slow links is largely handled *if the terminal supports it*.
- `textual.constants`: `COLOR_SYSTEM='auto'`, `MAX_FPS=60`, `SMOOTH_SCROLL=True`,
  `TEXTUAL_ANIMATIONS` accepts `'none'|'basic'|'full'` (verified via `AnimationLevel`),
  `DISABLE_KITTY_KEY`, `ESCAPE_DELAY=0.1`, `SLOW_THRESHOLD=500`, `LOG_FILE` (`TEXTUAL_LOG`),
  `DRIVER` (`TEXTUAL_DRIVER`), devtools on `127.0.0.1:8081`.
- `App` class vars that exist: `CSS`, `CSS_PATH`, `BINDINGS`, `SCREENS`, `MODES`, `COMMANDS`,
  `ENABLE_COMMAND_PALETTE`, `TITLE`, `SUB_TITLE`, `TOOLTIP_DELAY`. Do **not** use
  `CSS_STYLES`, `BINDING_GROUPS`, `NOTIFICATIONS`, `install_css()` — absent in 8.2.8.

### Python environment: project-local `.venv` (decided — supersedes the earlier system-Python plan)

The environment is **`~/projects/nhs_desktop/.venv`**, used for both development and runtime.

> Rationale: Debian's externally-managed Python environment makes global/user pip installation inappropriate
> for a project with PyPI dependencies. A project-local venv provides isolation, reproducibility, and clean
> dependency management without modifying the OS Python environment.

Rules, all binding:

- Create with `python3 -m venv .venv`; activate with `source .venv/bin/activate`.
- **All** project dependencies install into `.venv`. Never globally, never into `/usr`, never into `~/.local`.
- **No `--break-system-packages`. No `~/.config/pip/pip.conf` override.** The project stays compatible with
  Debian's externally-managed system Python — the venv is what makes it compatible, not a workaround.
- `.venv/` is excluded from version control; committing a virtualenv is never an option (§2).
- Dependency declarations live in `pyproject.toml` once implementation begins (§10). No `requirements.txt`
  unless a reproducibility need appears later.
- Dev/test commands either assume an activated venv or use `.venv/bin/python` explicitly; the `Makefile` uses
  the explicit form so it behaves identically whether or not the developer remembered to activate.
- `python -m nhsd` is the canonical invocation. `[project.scripts] nhsd = "nhsd.__main__:main"` is declared so
  a bare `nhsd` also works once the project is installed *into the venv* — `pip install -e .` inside `.venv` is
  fine, because it touches the venv and not the OS.

**Bootstrap** — intended developer setup (documented, deliberately **not** executed as part of planning):

```
cd ~/projects/nhs_desktop
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install textual rich
```

Verified prerequisites on this machine: `python3-venv` (3.13.5-1) and `python3.13-venv` (3.13.5-2+deb13u5) are
both installed, `venv` and `ensurepip` both import, and `python3-pip-whl` is present — Debian ships no wheels
under `ensurepip/_bundled`, so that package is what seeds pip inside the new venv. **The bootstrap needs no
`apt install` step.** No venv has been created here yet, so everything the bootstrap *produces* counts as
unverified until the checklist below is run.

**Run this checklist immediately after bootstrap, before writing any code.** The marker file
`/usr/lib/python3.13/EXTERNALLY-MANAGED` exists and no pip config overrides it — the fact that motivated this
decision — and it also means the packages already in `~/.local` (textual 8.2.8, rich 15.0.0, platformdirs
4.12.2) are **not** what the venv will use, because a venv excludes both system and user site-packages by
default:

1. `python -c "import site; print(site.ENABLE_USER_SITE)"` → expect `False`, confirming `~/.local` is invisible.
2. `python -c "import textual, rich; print(textual.__version__, rich.__version__)"` → record the real versions.
3. **Re-run every check behind "Textual 8.2.8 specifics that change the design" above, against the venv's
   version.** Those import paths and absences (`from textual import App` failing, no `ThemeManager`, no dock
   layout, `run_test`'s default size) were verified against the `~/.local` install, not this venv.
4. Pin what you verified: declare `textual`/`rich` in `pyproject.toml` with the versions §0 was validated
   against, so a later model cannot silently drift onto an unverified API surface.

The day-to-day loop once `.venv` exists:

```
make run    # .venv/bin/python -m nhsd
make test   # .venv/bin/python -m unittest discover -s tests -q
```

**Test runner: stdlib `unittest`.** `unittest.IsolatedAsyncioTestCase` is available in 3.13 and covers
everything this project needs, because Textual's test harness is
`async with app.run_test(...) as pilot` — an async context manager, not pytest fixtures.
The venv makes `pip install pytest` trivial, so staying on `unittest` is now a **deliberate choice rather than
a constraint**: do it unless a concrete architectural reason for pytest appears, and record that reason when it
does. Handily, `run_test`'s signature is `(headless=True, size=(80, 24), tooltips=False, notifications=False,
message_hook=None)`, so **its default size is exactly our minimum supported terminal**: every test exercises
the floor unless it opts out, and the too-small state is tested by passing `size=(79, 23)`.

*Non-standard fallback (not the project architecture):* if a venv cannot be created on some machine — no
`python3-venv`, no network, a rescue over SSH — `PYTHONPATH=$PWD python3 -m nhsd` runs the source directly,
provided the two PyPI deps are importable by some other means. Keep it in the README as an emergency note only:
nothing in the design depends on it, and it must not be mistaken for the supported workflow.

### P0 implementation addendum (verified in `.venv`, 2026-10-02)

Everything in the list above held against the venv's textual 8.2.8 / rich 15.0.0. These are the additional
API realities that changed how P0 was built — P1 will hit them too:

- **`App.switch_screen()` is unsafe before the screen stack settles**: it raises
  ``IndexError: pop from empty list`` in ``_pop_result_callback``, including when switching away from the
  screen returned by ``get_default_screen()``. The too-small state is therefore **``get_default_screen()``
  + ``push_screen()`` / ``pop_screen()`**, not a MODES switch — this is what §4 meant by "pushed".
- `App` has **no `mode` property** and no `color_system`/`enable_devtools` in this version. `MODES` exists
  as an empty class var but is not a usable switch here. Colour detection for `--version` comes from
  `rich.console.Console().color_system`.
- **`BINDINGS` tuples are 2–3 strings only.** Options such as `priority` require
  `Binding(key, action, description, priority=True)` objects.
- `App.set_interval()` returns a **`Timer`** (with `pause`/`resume`/`stop`), not a `TimerId`; pausing it on
  `ScreenSuspend` is how the clock stops behind the too-small screen.
- `Resize.from_dimensions(cells, pixels)` needs both arguments, and `post_message()` returns a bool (so
  tests deliver resizes without awaiting).
- **Signals matter for terminal hygiene**: with no handlers installed, `SIGHUP`/`SIGTERM` left the pty in
  raw mode with echo off (`SIGINT` was already fine because Textual handles it). Routing `SIGHUP`/`SIGTERM`
  through `App.exit()` via `loop.add_signal_handler` restored clean exits and untouched termios. `SIGKILL`
  still leaves raw mode — no in-process code runs, which is the case for the §7 tmux wrapper.
- `platformdirs` is physically installed in `.venv` (unused, unimported); isolation is proven by `yaml` and
  `apt` being absent instead. **Corrected in P1: it is there because Textual itself requires
  `platformdirs (>=3.6.0,<5)`** — it can never be absent from the venv, so it was doubly wrong as an
  isolation probe.

### P1 implementation addendum (verified in `.venv` against real input, 2026-10-03)

- **`textual.signal.Signal` requires a DOMNode *owner*, not merely a DOMNode subscriber**: `publish()`
  reads `owner.is_attached` and `owner._pruning`. §1's "Signal on the service object" therefore cannot
  hold a plain service instance — `WindowManager` creates its signal with the window **layer** as owner.
  Callbacks are posted via `node.call_next`, so delivery lands a message-loop turn later (tests and P2
  services must not expect synchronous fan-out).
- **`MouseDown` arrives with `event.widget is None` on a real terminal**, while `Pilot.mouse_down` always
  fills it in. Any hit-testing written against `event.widget` passes the suite and silently does nothing
  for the user — exactly what happened to window dragging in P1. Hit-test with `Region.contains_point`
  on `event.screen_x/screen_y` instead, and keep the regression test that posts a `widget=None` event.
- Negative CSS `offset: -1 -1` does not anchor a child to a container's bottom-right in this version; it
  resolves to the top-left. The resize grip is therefore a coordinate zone (last 2 cells of each axis),
  not a positioned widget.
- A helper named `_render` on any `Widget` subclass silently overrides Textual's internal rendering hook
  and breaks the compositor for the whole screen; `tests/test_architecture.py` now bans shadowing a set of
  internal names.

### P2 implementation addendum (verified in `.venv`, 2026-10-04)

The `docs/psutil-memo.md` verdict is §14 decision 6 closed: **psutil is not a dependency**, on measured
costs, not on preference. Facts this phase added:

- **`App.query_one()` searches the *base* screen, not the pushed modal.** `app.query_one(Input)` returns
  `NoMatches` while a `PromptScreen` is on top and the input exists; query `app.screen` (or the screen
  object you pushed). Three tests were wrong before any product code was.
- **A focused `Input` does absorb printables ahead of the app's priority `q`.** `widgets/dialog.py`
  asserted this from reading `_binding_chain`; it is now a regression test
  (`test_typing_q_in_the_prompt_writes_a_letter_and_does_not_quit`) — typing `quit` into the run prompt
  writes four letters and the desktop stays up.
- **`Rich.markup.escape()` escapes `[` only** (`[b]` → `\[b]`, the `]` is left alone), and
  `strip_control()` removes the `ESC` **byte**, leaving `[0m` behind as inert text. Assertions about
  sanitisation have to state that shape rather than assuming symmetric escaping.
- **§9 sanitisation is enforced at the source, not per view.** `Launch.command` and `Launch.error` strip
  control characters (argv *as executed* is never rewritten — `Launch.argv` stays verbatim), because
  that text reaches both the screen and the log file. `SystemService`'s hostname is stripped on
  construction for the same reason the panel strips its own.
- **A child SIGKILLed from `on_unmount` is reaped a moment later by asyncio's per-child watcher
  thread**, after the app's loop has already closed. A "no zombies" test that samples immediately reads
  a transient `Z` and fails; poll for the reap (bounded) instead. `pid_alive()` reports a zombie as
  dead, so the two checks are not redundant — both are needed.
- `textual.constants.SLOW_THRESHOLD` (**500 ms**) is used as the §8 p95 reaction-time gate so the
  assertion is made against the framework's own definition of a stalled UI. The measurement is paired
  with a control test that blocks the loop deliberately — a gate that cannot fail is not a gate.
- **`Pilot.press()` needs Textual's key names for punctuation.** Use `textual.keys._character_to_key`
  (`/` → `slash`, `.` → `full_stop`, ` ` → `space`); guessing them produces silent no-input tests.
- §2's tree listed `widgets/metric.py` and `widgets/process.py` differently than they turned out: the
  sparkline is a plain `Sparkline` inside `apps/system/view.py` (no reusable metric widget earned its
  keep yet, so `metric.py` was **not** created), and `widgets/process.py` holds the capture-path view.
- `services/files.py` shipped enumeration, stat classification and bounded streaming read only.
  **`FileMonitor` watching was still P4's** — it had no consumer until the file manager could act on a
  change, and §2 forbids a file a phase does not need. (Delivered in P4 as `DirectoryWatch`; §0 P4
  addendum records what measuring it turned up.)
- **Real-pty gate, re-run in P2** (the §7 "does the terminal still come back?" question, because P2 is
  the first phase that forks children): over a `pty.openpty()` session at 100×30 with `TERM=xterm`, the
  desktop painted, `ctrl+a` opened a window, `ctrl+r` + a typed argv ran a real `echo` whose stdout
  appeared in the window with `exit 0`, the desktop survived it and kept taking keys, a `sleep 120`
  child was gone after `q` (checked by pid recorded *before* exit — after the parent dies its children
  reparent to init, so "no children of that pid" would pass on an orphan), exit code 0, no zombies, and
  the slave termios returned to its pre-session baseline. Mid-session raw mode was confirmed first, so
  the restore assertion is not vacuous. SIGHUP took the same path, and a real SGR mouse drag left the
  terminal clean.

### P3 implementation addendum (verified in `.venv`, 2026-10-05)

Facts this phase added, each measured against textual 8.2.8 / rich 15.0.0 in the project `.venv`:

- **`AppSpec` cannot live in `apps/registry.py`.** The registry imports every app package to build its
  list, and every app package needs the dataclass to declare itself — either direction is a circular
  import. It lives in `nhsd/apps/__init__.py` (already in the §2 tree, still ≤3 files per app).
  §2's tree comment "registry.py # AppSpec list -> palette Provider" reads exactly as intended: the
  *list* and the *provider* are in registry.py; the *type* is in the package root.
- **The command palette key is not a class binding.** With `ENABLE_COMMAND_PALETTE = True`, `App.__init__`
  appends `Binding("ctrl+p", "command_palette", …, priority=True, show=False)` to the **instance**
  `_bindings`. A test that reads `App.BINDINGS` reports the documented key as unbound — the key-help
  guard now reads `NhsdApp()._bindings` as well.
- **`Provider` instances are built per palette opening**, as `provider_class(calling_screen, match_style)`
  where `calling_screen = screen_stack[-2]`. Because the palette binding is *priority*, it also fires
  above a modal screen — so the provider's own `screen` may be `KeyHelpScreen`, not the desktop.
  `DesktopContext.for_app(app)` walks `app.screen_stack` for this reason; nothing in P3 looks at
  `Provider.screen`.
- **Palette callbacks run after the palette screen is popped**, through `App.call_later` →
  `textual._callback.invoke`, which awaits coroutine callbacks. So a command may `push_screen` and may
  `await wm.open(...)`; it must not assume the palette is still on the stack.
- **`rich.text.Text.assemble()` does not accept a `Text` part** (15.0.0): a `Text` is iterable, so the
  part is expanded into characters and `Text.append()` raises
  `TypeError: Text.append() takes from 2 to 3 positional arguments but 7 were given`. Fuzzy hits are
  therefore produced by matching and highlighting **one** string (the palette label), the way Textual's
  own `SimpleProvider` does.
- **`DiscoveryHit.text` defaults to the display string** (`__post_init__`), and selecting a hit writes
  `str(hit.text)` into the palette input. If the display carries an icon, pass `text=` explicitly or the
  icon ends up in the input box.
- **`shutil.get_terminal_size()` — which Textual's `LinuxDriver` uses for `Resize` — prefers `$COLUMNS`
  and `$LINES` over the device.** A pty harness that exports them cannot test the §7 resize path at
  all: the real `TIOCSWINSZ` becomes invisible and the 80×24 gate never trips. Unset in the child env;
  then shrink-to-79×23 → `TooSmallScreen`, grow-back → desktop, both over a real tty (verified).
- **`App.use_command_palette` is a runtime instance flag**, so the §4 floor can turn the palette off
  while `TooSmallScreen` is up: `ctrl+p` is a dead key there rather than a launcher that cannot launch.
- **Two §3 literals were wrong and §14 overrode them** (see §14 "Confirmed 2026-10-05"): `AppSpec.min_size`
  `(20, 6)` and `AppSpec.workspace: str`. Both fields are now `Optional`, the first defaulting to the
  confirmed `wm/geometry.py` minimum rather than restating a smaller one, the second an `int` matching
  §4's `WindowRecord.workspace`.
- **§2's "app.py ~150 lines" cap still holds** with the palette wired in: enabling it cost three lines
  (one import, `ENABLE_COMMAND_PALETTE`/`COMMANDS`, and one line in the size gate).
- **Real-pty gate, re-run in P3**: everything P2 checked still passes (paint, `ctrl+r` launch, child
  killed on `q`, SIGHUP, SGR drag, terminal restored, no zombies), plus `ctrl+p` really opens the
  palette and lists the registered apps, an app closed with `ctrl+w` comes back from the palette, `ctrl+f`
  still works through the registry, `ctrl+p` offers nothing below the floor, and `q` exits 0 with the
  termios baseline untouched.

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

### P5 implementation addendum (verified in `.venv` against real input, 2026-10-05)

Facts P5 (5a) measured against textual 8.2.8 in the project `.venv`, or on a real pty. The phase's
central object is `App.suspend()`; several of its properties were assumed in §5 and are now settled.

- **`App.suspend()` is a synchronous context manager, and its resume path has no `finally`.** Measured
  in `app.py` 8.2.8: `stop_application_mode()` runs, the child body runs inside `yield`, and
  `resume_application_mode()` + `refresh(layout=True)` execute *only if the body exits without an
  exception*. An escaping `KeyboardInterrupt` — which is exactly what ^C becomes in the suspend window
  (next bullet) — would leave the desktop suspended with no way back. `LauncherService.run_interactive`
  therefore catches `KeyboardInterrupt`, `OSError`, and any other escape *inside* the `with` and turns
  every outcome into an `InteractiveRun` result; a test
  (`test_internal_failure_never_escapes_the_suspend_window`) pins the rule.
- **Termios inside the suspend window is the *user's* cooked mode, and the child shares our process
  group.** App mode clears `ECHO|ICANON|IEXTEN|ISIG` (`LinuxDriver._patch_lflag`); `stop_application_mode`
  restores the saved attrs, so `ISIG` is live again while the program runs — Ctrl-C sends SIGINT to the
  foreground process group, which **contains nhsd itself**, because 5a deliberately runs the child as our
  direct inherited-stdio child (no `setpgroup`, no new session: the program must own *our* tty). The
  interrupted-with-state result and the clean resume are the correct, tested behaviour for that; a
  program that puts the tty in raw mode takes ^C for itself instead, which is equally honest. Ctrl-Z is
  the known sharp edge (§11 P5 known limits).
- **`Driver.can_suspend` is per-driver, and the check must precede `suspend()`.** `BaseDriver` answers
  False (so `HeadlessDriver`, i.e. every `run_test`, and the web driver cannot suspend), `LinuxDriver`
  True. `App.suspend` *raises* `SuspendNotSupported` when the driver cannot suspend, and — measured —
  silently no-ops when `_driver is None`: a plain `with app.suspend():` would then run the child **on
  top of an application-mode terminal**, which is exactly the corruption §5's launcher exists to prevent.
  The shell's gate `_terminal_handoff` therefore checks `driver is None or not driver.can_suspend` and
  raises the service's own `HandoffUnavailable` — the service imports no `textual.app` (§2), so the
  refusal crosses that boundary as an exception *type owned by the service*. 8.2.8 exposes no public
  accessor for the driver; `_driver` is the only way, and it is read at exactly one place.
- **Resize during a run is coherent by construction, not by luck.** The SIGWINCH handler is reset to
  `SIG_DFL` in `disable_input`, so while the child runs the kernel signals *it*, and the child's own
  `TIOCGWINSZ` reads the live size (htop repaints). `start_application_mode` on resume posts a `Resize`
  from `shutil.get_terminal_size()` *before* repainting — so the desktop adopts the size the user
  resized to, and §4's clamping runs. Verified on the pty: resize mid-run, resume at the new size with
  the window intact and the palette opening, grow back, quit 0.
- **The frozen loop defers our own signal handlers.** SIGHUP/SIGTERM are attached via
  `loop.add_signal_handler`, which needs the loop — and the loop is stopped for the duration. Measured:
  SIGHUP while htop runs leaves the desktop alive (nothing can run), and the exit path fires the moment
  the child ends — clean exit, terminal restored. This is also why no child can be "stopped from the
  UI" mid-run: the UI is not running. One program at a time is not only a policy; during the window it
  is a physical property of 5a.
- **Reaping is structural on this path.** `subprocess.run` `wait`s before returning, so the
  `InteractiveRun` object only exists once the child is gone: a zombie cannot be represented. No pipes
  are opened, so there is nothing to pump, cap, or leak — the program's screen *is* the terminal
  (§5's capture-path line rules stay batch-only). The pty run confirmed the cycle's cleanliness across
  two full suspend cycles (no fd or thread growth).
- **`shutil.which` refuses directories** — 3.13's `_access_check` tests `not os.path.isdir` — so "run a
  directory" is a *command-not-found* refusal before the terminal is handed over. The `which` pre-check
  exists precisely for that: `subprocess.run` would fail too, but only after the desktop had blinked
  out, which looks like a crash.
- **Textual widget trivia for the picker UI:** 8.2.8's `ListView` takes `*ListItem` children (not
  `Option`s — those exist only for the palette's private `OptionList`); `ListItem(disabled=True)` is
  skipped by the cursor, verified; `Widget.focus()` is sync, not awaitable; and `Pilot` has
  `wait_for_animation` but no `wait_for_exiting`.
- **The P4 clipping lesson fired again, and PS1 is box-owned.** The first pty run of the picker drew
  only two of its three program rows: the explanatory note was a wrapped `height: auto` Static, which
  pushed the list and status off the 48×12 default frame — every widget in `TerminalView` is now
  `height: 1` or `1fr`, so note(1)+rows(3)+status(1) also fit the 32×8 minimum. And the run's shell
  check asserted the default `bash-5` prompt: Debian's `/etc/bash.bashrc` rewrites `PS1` even under a
  throwaway `$HOME`, so what is *universal* about a shell on a pty is the line discipline's echo and
  the child pid in the process table, not prompt text — the harness asserts those instead.
- **The decision itself, recorded as §11 asked:** 5a ships, 5b does not. No pty emulator, no VT100
  parser, no tmux-pane scraping was written, and none is pretended at: the terminal app is a picker
  whose window says so in its own note line. §11's "real path" stays scheduled after P6 as its own
  multi-session project; §13's "do not plan the terminal app around tmux" stands.

### P6 implementation addendum (verified in `.venv` against real input, 2026-10-07)

Facts P6 measured against textual 8.2.8 / rich 15.0.0 in the project `.venv`, on the §11 P6 gate file
(5 MB of 16-byte lines — 314,573 lines, the shape that punishes per-line recomputation hardest), or on a
real pty at both required `TERM`s. They changed how the phase was built, so they are recorded in full.

- **`TextArea.load_text` on the gate file costs 3.14 s on the event loop with `soft_wrap=False` (8.07 s
  with wrapping on)** — one O(document) build call. The editor therefore never loads a real file through
  it: the read runs in `asyncio.to_thread` (`FileService.read_document`), and the buffer is *fed* in
  128 KB `insert` hops with `await asyncio.sleep(0)` between them, so the loop paints, takes keys and
  runs timers the whole way. Measured: open ends in ~2.4 s with p95 loop reaction a few ms and no single
  hop over Textual's own 500 ms `SLOW_THRESHOLD`; at 256 KB hops the periodic spikes reached ~490 ms,
  which is why the hop is smaller. `load_text("")` is still used — to clear an empty or stale buffer,
  which is where it is cheap.
- **Two of 8.2.8's hot paths are O(document) per keystroke** (each measured): `WrappedDocument.height`
  is a full re-sum of per-line wrap offsets and `TextArea._render_line` consults it *for every rendered
  line* (≈22× per frame — ~0.9 s/key on the gate file), and `DocumentBase.get_size` re-scans the widest
  line through every `expandtabs` on each `_refresh_size` (~0.26 s/key). The phase's permitted "very
  small adapter" caches exactly those two (height recomputed once per change; widths in an incremental
  multiset updated by the rows an edit actually touches), installed by `__class__` upgrade after
  `_set_document` with exact-type guards so a future Textual that fixes the paths makes the adapter a
  silent no-op. With the adapter: 0.13–0.26 s per key on the gate file, and the caches are pinned equal
  to Textual's own formulas after a scripted edit sequence (type/newline/multi-line/delete/undo).
- **A pathologically long single line is the framework's floor, not ours.** A 5 MB *one-line* file costs
  8.4 s to feed and ~0.5–0.7 s per keystroke even with both caches: 8.2.8's `location_to_offset`/
  `wrap_range` do O(line-length) cursor and tab-width math per change on a huge line, and no caching at
  our layer fixes that without reimplementing the document model — the "custom text editor widget" the
  phase forbids. Recorded as a known limit; `Terminal`→vim is the honest answer for minified blobs.
- **`Trailing newline` and CRLF survived a round trip through the feed.** `Document` text always ends
  without a phantom newline split, and `load_text("a\nb\n")` round-trips exactly; the chunked feed
  preserves the trailing newline too (the empty final line survives `insert`). CRLF is the feed's one
  text rewrite: `Document` only adopts `\r\n` as its *newline* when constructed with the whole text, so
  the view normalises `\r\n`→`\n` on load, remembers the file was CRLF, and restores it on save —
  round-trip asserted byte-exact.
- **`TextArea` consumes printables and *does not* bind `ctrl+end`.** Editor chords must be ctrl/alt
  combos (an `s`/`o` binding would never fire — the text area eats the letter), and the tests pressed
  `ctrl+end` until the real binding table (`end`, `ctrl+e`) said otherwise (§0 P2's key-name lesson
  again). `ctrl+s`/`ctrl+o`/`ctrl+shift+s` are unbound by the TextArea and bubble from the focused
  text area up to the view's bindings — verified against the running app, not assumed from the docs.
- **Bindings are collected from the *class* `__dict__`.** `ChoiceScreen` first set `self.BINDINGS` per
  instance (dynamic keys per option): Textual never saw them, and the dialog answered nothing — tests
  "passed" around the dead dialog for a while. The fix is ConfirmScreen's pattern: a static class
  binding set (digits/enter/escape) plus an `on_key` for per-option letters. `test_architecture.py` now
  also forbids shadowing `Widget._name`, which bit the same way (`EditorView._name()` → compose-time
  `NoneType is not callable`, because `Widget._name` is an internal attribute, not a method slot).
- **Signal-ordering races are real on the load path.** `load_text`/`insert` post `Changed` messages like
  user edits do; flipping a "loading" flag in a `finally` let a queued `Changed` re-mark a freshly
  opened file dirty (and the inverse lost real edits). The settle runs through `area.call_later`, which
  lands in the *text area's own queue* — behind every `Changed` already posted — and only then clears
  the flag and the history. Opening is asserted idempotent-clean by the tests that found this.
- **`IsolatedAsyncioTestCase` runs its loop with asyncio *debug mode* on** (3.13; measured: the same
  keystroke flows cost ~8× more with the task tracing active — 1.5–2.1 s vs 0.15–0.2 s). The timing
  gate therefore calls `loop.set_debug(False)` for its measured phases: the assertion is about the
  product's loop, and production never runs traced. Slow-callback logging keeps `SLOW_THRESHOLD` as its
  threshold so a genuine stall would still print.
- **Colour capability detection and the ANSI floor.** `Console(force_terminal=True, _environ=env)`
  answers `standard` for `TERM=xterm`, `256` for `xterm-256color`, `truecolor` only with
  `COLORTERM=truecolor`, and `None` (→ `standard`) for anything unknown — the same instrument `--version`
  prints. `Theme(ansi=True)` requires the *variables* Textual's own stylesheets reference in ansi mode
  (`ansi-background`, `ansi-foreground`, cursor/selection names — the set `BUILTIN_THEMES["ansi-dark"]`
  carries); a theme that ships `ansi=True` without them dies at CSS resolution with
  `UnresolvedVariableError` (measured). The theme service merges those defaults into every downgraded
  build, and the pty run asserts no `38;2;`/`48;2;` sequence ever appears at `TERM=xterm` *or* at
  `TERM=xterm-256color` (claimed-256 terminals get cube-safe colours, not raw RGB — §6's warning).
- **The config service must own the *live* Config object.** The first live-theme test wrote `{}`:
  `ConfigService.save()` diffs `self.loaded.config`, so a screen-constructed fallback service saving its
  own untouched default while the desktop ran a different `Config` persisted nothing. The fallback now
  adopts the screen's config (`LoadedConfig(config=...)`) — one source of truth (§6), and the launch
  path already shared `main()`'s loaded object.
- **8.2.8 ListView trivia (the P5 list keeps growing):** there is no `move_cursor` (the `index`
  *reactive* is the cursor), no `get_child_at` on any container (index `list(children)`), and the
  cursor lands on the first *enabled* row at mount — disabled group headers are skipped, which the
  settings list leans on for its §6 section grouping.
- **Key names that `Pilot.press` blesses and a real terminal never sends.** `ctrl+comma` is only a
  *kitty-keyboard-protocol* name — plain xterm encodes Ctrl+comma as byte 0x1C, which textual calls
  `ctrl+backslash` — and Ctrl+Shift+<letter> has no classic byte at all (it arrives as the bare
  Ctrl+letter). `pilot.press("ctrl+comma")` passes every headless test while the binding is dead on
  hardware, and `ctrl+b` is tmux's prefix (§7: the launch script wraps nhsd in tmux). Both app keys
  moved to classic, round-trip-verified control bytes: `ctrl+l` editor, `ctrl+g` settings, `ctrl+j`
  save-as (with `ctrl+shift+s` kept alongside for kitty clients). The pty harness is what caught this
  — the headless suite had blessed all three keys. Recorded per §7's "check the key table rather
  than assume muscle memory": when adding a binding, ask what byte the terminal actually sends.
- **`ctrl+w` is the `TextArea`'s cut-word-left chord, so the WM's close key died inside the editor**
  — on a real pty. Headless tests had missed it for the same reason they miss every nearest-wins
  subtlety: they call `close_window`/`close_active` directly. The first fix tried an `alt+w`
  alternative — which the pty *also* rejected: classic `ESC`+letter arrives as the plain letter on
  this stack (verified with a key-name probe), so §7's "alternative binding" needs to be a binding
  the wire can actually express. What works is a **priority** binding on `EditorView` itself: 8.2.8
  resolves priority bindings ahead of the focused child's normal ones (the same mechanism
  `PromptScreen`'s esc-cancel depends on), so `ctrl+w` closes, printables still type, and the close
  runs the one path (§1). Pinned by `test_ctrl_w_closes_the_editor_not_cuts_a_word` and by pty
  check 49. The general rule for later phases: *a binding claimed by a focused child is only
  reclaimed with priority*, and *test keys over a pty, because `pilot.press` speaks to the resolver,
  not to the wire*.
- **Real-pty gate, re-run in P6**: 45 → 58 checks across three fresh desktops. At `TERM=xterm`: the
  editor really opens a file typed through `PromptScreen` into the window, the dirty marker paints,
  `ctrl+s` lands bytes on disk, `ctrl+w` raises Save/Don't Save/Cancel (the priority reclaim in action), Cancel keeps the window alive
  and the desktop taking keys, Don't Save writes nothing, the 5 MB file loads (waited on its
  five-digit line count — the bare word "lines" matches the *pre-load* status, a false pass this
  harness caught in its own checks) and the *clean* buffer closes with no dialog, and no truecolour
  escape appears anywhere in the session's output. Settings navigation seeks rows by the labels on
  screen rather than computed indexes (the index arithmetic toggled the row *below* the target once,
  off by one, and the screen does not lie). At
  `TERM=xterm-256color`: the settings list reports `256`, toggling `shell.show_clock` writes only the
  override through the service, the theme row cycles live, and — the gate's restart clause, run as an
  actual restart — the third boot comes up with no clock drawn and quits 0. Terminal restored at every
  boundary, no fd/thread growth, no zombies.
- **§2's `themes/` line lands inside the package.** Built-in themes are `nhsd/themes/*.json` (a package
  directory so `include = ["nhsd*"]` + `package-data` carry them), and *user* themes are
  `~/.config/nhsd/themes/*.json` — the repo tree stays free of user data (§2's version-control rule), so
  the sketch's top-level `themes/` would have been exactly the local config copy §2 forbids.

### P7 implementation addendum (verified in `.venv` against real input, 2026-10-07)

Facts P7 measured — against textual 8.2.8 in headless tests, against real ptys at both required `TERM`s,
and against real child processes on Linux. Each changed how the phase was built, and §4/§5/§7/§11's P7
notes all point back here.

- **`remove()` is terminal in 8.2.8, and `is_mounted` lies afterwards.** An unmounted `Window` cannot be
  mounted again: `Widget.remove()` runs the full prune — child message pumps stop, `_nodes` empties — so
  a composed body (editor text area, files tree, terminal log) is *destroyed*, not parked. Worse, the
  removed widget's `is_mounted` stays `True` (the flag is set on mount and prune does not clear it), so a
  re-mount guarded by `if not widget.is_mounted:` silently skips and the window is gone. Measured with a
  mount → remove → remount probe before any workspace code shipped. The mechanism §4's minimise already
  used — stay mounted, `display: none` — became the workspace mechanism; §4's note owns the consequences.
- **A pty child does not acquire a controlling terminal, so the master closing is *not* the death notice.**
  `asyncio.create_subprocess_exec(..., start_new_session=True)` with the slave fd as stdio gives the child
  its own process group but no ctty (setsid detaches one; the stdio fd is never claimed). Consequences
  measured in the launcher: closing the master leaves a `sleep` child running, `^Z`-style job-control
  signals are not line-discipline-generated against our reader, and SIGWINCH *is* delivered on resize
  (the pty size is the pair's, not the ctty's). So `close_pty` does the reliable thing — kill the *group*
  (SIGTERM, grace, SIGKILL, the batch path's own escalation) — and the master teardown is about fds, not
  about death. `TERM=dumb` follows from the same absence: with no screen model we must not hand the child
  an environment that tells it a screen exists; cooperative shells print prompts, full-screen programs
  print *nonsense* — measured: htop on this box paints blank cell-diffs and vim its tilde screen, both
  as ordinary lines — and either outcome is *content* inside the window, never a screen lost.
- **The suspend door (P5's 5a) measured bad and stayed shut.** `App.suspend()` hands the user's terminal
  to a foreign program and returns afterwards — the 8.2.8 path works but the desktop is *gone* while the
  child runs, and every §11-P7 acceptance line ("selecting Terminal never abandons the desktop") fails
  by construction while it is open. `LauncherService.run_interactive` and the handoff gate remain as
  tested service machinery (P5's addendum keeps its facts) — nothing in the desktop wires to them. The
  terminal that shipped is 5b-lite: real pty, real winsize, real reaping; line rendering, escape filter,
  whole-line input. No VT parser was written, which is what §5 always said the full path costs.
- **`Widget._closed` is framework property, not a slot — and shadowing it wedges the teardown handshake.**
  The terminal view's "my window is going away" flag started life as `self._closed`; with it set, the
  widget's message pump refused to finish its prune handshake and close hung. Same family as `_name`
  (P6) and `_render`: any `_`-single underscore attribute on a `Widget` subclass must be checked against
  MessagePump/Widget internals first. The flag is `_window_closed` now, and `test_architecture` has the
  growing banned-attribute list.
- **Screen result callbacks are *called*, not awaited.** `Screen.dismiss(result)` invokes the pushed
  callback and drops the return value; an `async def` callback therefore never runs (the coroutine is
  created and abandoned). The quit dialog's "yes" is `_quit_now`, synchronous: the session save is
  synchronous file I/O on the exit path (µs for a ≤256 KiB JSON — §5's own policy line) and `App.exit()`
  follows it in the same breath.
- **`alt+digit` does not exist on the classic wire, and neither did the taskbar's start-up sync.** Two
  separate measurements, same lesson as P6's key table. Kitty-protocol terminals deliver `alt+1..9` and
  headless `pilot.press("alt+1")` agrees; a plain xterm sends `ESC` `'1'`, which arrives here as the bare
  digit (the P6 ESC+letter probe generalised). The workspace chord therefore ships twice: `alt+1..9` for
  capable clients and `ctrl+pageup`/`ctrl+pagedown` (`\x1b[5;5~`/`\x1b[6;5~` — classic bytes that
  *survive* the encoding, verified through the harness) for everyone else. Those two chords are
  **priority** screen bindings, because 8.2.8's `ScrollableContainer` — which `DataTable` is — binds
  `ctrl+pageup`/`ctrl+pagedown` as page-left/right, and a focused Files table silently ate the
  workspace key (measured on the real wire; every headless switch had been calling the action, never
  the key). Same lesson as §0 P6's `ctrl+w`: a key the desktop promises *whatever is focused* cannot
  live below a child's binding. And `Taskbar.sync_windows`
  fired during `DesktopWorkspace.on_mount`, before the taskbar's own compose had mounted
  `#window-buttons` — a `MountError` traceback printed on every boot with ≥1 window while the strip
  *looked* right (the next sync fixed it). The guard is `is_attached`, not `is_mounted`: `mount()`
  raises exactly on the former, and the latter is no help — it stays stale-True after a prune (§4's
  measurement). Start-up syncs now buffer into one pending state that
  `Taskbar.on_mount` flushes; §8's "one sync per model change" is what makes last-write-wins correct.
- **Focus before mount is focus twice, and the second one wins wrong.** `Window.focus_content()` reaching
  for the body's input during the window's own mount gets overridden by the screen's post-attach
  `screen.focus()` — the window opens with focus on nothing. `_keyboard_focus` defers through
  `call_later`, which lands after the attach sequence settles; the tests press a key afterwards rather
  than trusting `focused` mid-mount.
- **A height-1 `Input` inside a `tall`-bordered box paints nothing.** 8.2.8's `Input` is a height-3
  widget whose two-row `tall` border *includes* the content row: `TerminalView > Input { height: 1 }`
  left content height 0 — the placeholder (the window's only hint line) never painted on a real
  terminal, while every headless test passed because key events route through *focus*, not layout.
  Measured further: `Input(classes=...)` is silently dropped by 8.2.8's constructor, so the borderless
  `-textual-compact` variant — the honest height-1 shape — has to arrive via `add_class`. And the
  wire's own lesson for the harness: writing `CSI ? 1000 h`-style mode enablings into the app's
  *input* channel is not a terminal mode switch, it is keystrokes, and they land in the focused
  widget as typed text (`^[?1000h…` painted across the status line, measured) — raw SGR *event*
  bytes are all a drag needs.
- **Session files are untrusted input the moment they are on disk.** Every element of a loaded session is
  re-validated (`_window_entry`: app id known, workspace in range, ints are ints), an oversize file
  (256 KiB) is ignored whole, a file whose `version` is newer is read best-effort with a warning, and a
  per-window `load_state` that raises skips *that window* and keeps the rest — the boot tests feed
  garbage (wrong types, unknown apps, half an entry list, 1 MB of JSON) and assert the desktop comes up.
  The write side is atomic temp+`os.replace` at 0600 under a 0700 directory, §6's rules, because §7's
  "never lose the user's session" cuts both ways: a torn file is the same failure as none.
- **A dirty buffer either rides the session or stops the quit — it is never silently cleaned.** The editor
  serialises its body when it is ≤64 KiB (`SESSION_TEXT_CAP`), restored dirty with cursor and file
  identity; beyond that the session records "dirty, unnamed body", the *quit* veto names the window and
  offers quit-any-way, and a restore that finds the oversize entry opens a clean window plus a
  notification — the user decides, both times, and neither path writes anything nobody was asked for.
  Launched-command windows (`app_id=None`) are run output, not state: they never enter the file at all.
- **Real-pty gate, re-run in P7:** 58 → 82 checks across the full sweep — the terminal window opens
  inside the desktop and really runs shell commands through the pty (`echo $((40+2))` answers 42 on
  screen), `ctrl+w` closes it and the child is gone (verified via `/proc`: no survivors, no zombies,
  harness fd counts flat 4→4 across both required `TERM`s); a full-screen client is bounded nonsense
  *as window content* — measured honestly: on this box htop paints cell diffs and vim its tilde
  screen rather than politely refusing, and in both cases the window chrome kept painting, the
  child died with `ctrl+w`, and the palette took keys again — a corner grip drag really changes the
  size the child sees (`stty size`: 6 46 → 12 54); workspace switching keeps a hidden session alive,
  a focused table no longer eats the chords, `q` saves, and the §11 kill -9 gate ran verbatim with a
  twist the wire itself dictated: the restored desktop reopens **on the workspace the kill happened
  on**, windows one pageup away. The wire run also caught three product bugs the headless suite
  structurally could not see (the invisible `Input`, the border-click focus drop, the cascade
  counter) — each is fixed and pinned by a named test. Terminal restored at every boundary, no
  truecolour escapes at the `TERM=xterm` floor, and nothing in this paragraph is believed that the
  harness does not show.

**Design consequence:** Textual gives us ~70% of what a "desktop" needs. The only genuinely novel piece is
the window manager (free-floating, multiple simultaneous windows on one screen). Everything else is assembly.

---

## 1. Overall architecture

Four layers, one OS process. Dependencies point downward only.

```
Shell layer      NhsdApp(App) + WorkspaceScreen + WM + panel/taskbar + bindings
    |
Applications     one subpackage per app; depends on shell context + services only
    |
Services         config, logging, launch, system, fs, notify, session, theme
    |
Platform         Textual / Rich, Python stdlib, /proc, subprocess
```

### Subsystems

| Subsystem | Responsibility | Must not |
|---|---|---|
| **Shell** (`NhsdApp`) | Own the Textual app lifecycle, screen stack, global key bindings, theme, palette, clean exit. | Know what any individual app does. |
| **WM** (`wm/`) | Create/move/resize/focus/close/minimise/maximise window widgets; z-order; taskbar sync; per-workspace sets. | Do app logic; touch `/proc`; block. |
| **Services** (`services/`) | All interaction with the outside world: files, processes, system stats, config, notifications, session state. | Import widgets or know about the UI. |
| **Apps** (`apps/`) | Feature UIs that live inside a `Window`. | Reach into another app, or call `subprocess`/`open()` directly — go through a service. |
| **Widgets** (`widgets/`) | Reusable presentation pieces: `Window`, `TitleBar`, `Panel`, `StatusDot`, `MetricSparkline`. | Contain business rules. |
| **Registry** (`apps/registry.py`) | Declarative list of apps + their palette entries + default geometry. | Instantiate apps eagerly. |

### Communication rules (deliberately minimal)

1. **UI → service:** direct method call. `await self.desktop.system.cpu_percent()`. No proxy layer, no bus.
2. **Service → UI fan-out:** `textual.signal.Signal` on the service object. UI subscribes on mount,
   unsubscribes on unmount. This is the only sanctioned broadcast mechanism.
3. **Widget → widget / widget → shell:** Textual `Message` subclasses posted up the DOM, handled by
   `on_<MessageName>` on `WorkspaceScreen`. Standard Textual idiom; do not invent a second event system.
4. **App → app:** none. If two apps need to talk, that is a symptom they should share a service, or the
   sender should post a *notification* rather than call the other app.

**Explicitly rejected in v1** (these are the "AI soup" failure modes): an event bus / message broker, a
DI container, a plugin discovery system, an async RPC layer between components, a separate daemon process,
generic `Entity`/`Component` base classes. Each costs indirection and buys nothing at this size. Revisit only
against a stated requirement in §13.

**Process model:** one process, one asyncio loop, Textual owns stdin/stdout. Blocking work goes to threads or
subprocesses, never to the loop. No multiprocessing in v1 — the cost (pickling UI state, terminal ownership
contention) is fatal to a TUI.

---

## 2. Directory structure

Start with this and no more. Files are created when a phase needs them, not before.

```
nhs_desktop/
  .venv/                    # the environment (§0) — gitignored, never committed, never edited by hand
  .gitignore                # must contain .venv/ and __pycache__/ (§2 version control)
  pyproject.toml            # metadata, 2 runtime deps (§10), [project.scripts] nhsd = "nhsd.__main__:main"
  README.md
  CHANGELOG.md              # §11 cross-phase rule: every phase after P1 leaves a line here
  architecture.md
  Makefile                  # run/test via .venv/bin/python — no activate required (§0)
  docs/
    psutil-memo.md          # P2 gate deliverable: the measured dependency verdict (§10 D, §14 #6)
  nhsd/
    __init__.py
    __main__.py             # main(): argparse with ONLY --help/--version/--debug/--config, build App, app.run()
    app.py                  # NhsdApp(App): bindings, themes, palette, lifecycle hooks. ~150 lines max.
    settings.py             # dataclass defaults + schema for config (§6); the single source of default truth
    shell/
      workspace.py          # WorkspaceScreen: window layer, panel, taskbar, focus owner, bindings
      panel.py              # top status strip (clock, load, hostname)
      taskbar.py            # bottom strip (window list, launcher button)
      toosmall.py           # TooSmallScreen: the only permitted UI below 80x24 (§4/§7)
      context.py            # DesktopContext: the single object handed to every app
    wm/
      window.py             # Window widget: titlebar, border, body slot, focus/active styling
      manager.py            # WindowManager: create/close/min/max/focus/z/workspaces/cascade
      geometry.py           # placement rules, cascade offsets, clamp-to-bounds, resize constraints
    services/
      config.py             # load/merge/save/atomic-write, XDG paths
      logging.py            # file sink + ring buffer viewable in-app
      launcher.py           # spawn/reap subprocesses, process groups
      system.py             # cpu, mem, disk, uptime, hostname, os-release
      files.py              # bounded + resumable directory scans, metadata, streaming read, §9 boundary, trash, directory watch
      notify.py             # notification queue -> App.notify + history
      session.py            # persist/restore open windows and window state
      theme.py              # Theme construction from palette, capability-aware colour downgrade
    apps/
      __init__.py           # AppSpec (the frozen dataclass) — here, not in registry.py: §0 P3 addendum
      registry.py           # AppSpec list -> palette Provider
      about/                # first trivial app; reference implementation
        __init__.py         # SPEC (one AppSpec) + create(context)
        view.py
      system/
        __init__.py
        view.py
      files/                # the P4 file manager — exactly three files, §2's cap, proven not to need a fourth
        __init__.py         # SPEC + create(context) + start_path (opens inside the §9 boundary)
        view.py             # bounded/paged DataTable, keyboard actions, trash, filter, status line
        tree.py             # hand-populated navigation Tree: children read on expand, one bounded scan each
      terminal/             # phase 5
      editor/               # phase 6
      settings/             # phase 6
    widgets/
      metric.py             # Sparkline/Digits helpers — NOT BUILT in P2: the only sparkline so far is
                            # `apps/system/view.py`'s own `Sparkline`, and a second consumer decides if
                            # this file exists (§2: no file before its phase)
      dialog.py             # confirm/text-input ModalScreens (`PromptScreen` since P2, `ConfirmScreen` since P4)
      process.py            # P2 capture-path view: stdout/stderr of a launched program in a window
      keyhelp.py            # overlay listing bindings
    util/
      text.py               # width/truncation, human bytes, shell-safe display
      paths.py              # expanduser, confine-to-root, relative display
  tests/
    test_settings.py  test_wm.py  test_services.py  test_workspace.py  test_ssh_caps.py
    test_paths.py     test_files.py   test_filemanager.py   test_architecture.py   …
    helpers.py        # IsolatedAsyncioTestCase base + app factory (§0: unittest, not pytest)
                      # one module per phase's subject; the list is by subject, not exhaustive
  (themes live in `nhsd/themes/*.json` — the built-ins, shipped with the package — and user themes in
  `~/.config/nhsd/themes/*.json`, JSON maps of semantic colour names (§6) — not .css, not YAML, and not a
  top-level repo dir: §2's version-control rule keeps user data out of the project tree)
```

Rules that keep this from rotting:

- **No app package imports another app package.** Enforce with a test that greps for it.
- **`services/` contains zero Textual widget imports.** It may import `textual.signal`, `textual.timer`
  and `textual.file_monitor` (P4's `DirectoryWatch` wraps the last; the layering test allows exactly those,
  and the ban list it enforces is `textual.widgets`/`textual.screen`/`textual.app`).
- **`app.py` stays small.** If it grows, the excess belongs in `shell/` or a service, not in the App class.
- **One app = one subpackage, ≤3 files.** If an app needs more, it is two apps or it owns a service.
- `util/` is for genuinely shared pure functions. A function used by exactly one module lives in that module.
- No `core/`, `common/`, `base/`, `abstract/`, `helpers/` dumping grounds.

### CLI surface (decided, deliberately tiny)

`nhsd` accepts **exactly four flags**. Anything else is a feature request, not an argparse line.

| Flag | Meaning | Notes |
|---|---|---|
| `--help` | usage | argparse default |
| `--version` | `nhsd x.y.z`, textual/rich versions, detected colour system | cheap and the first thing to ask when "it looks wrong over ssh" |
| `--debug` | diagnostics: verbose logging to the cache dir's `logs/` (§6) plus a shell marker. Textual devtools are **not** available — `textual-dev` is not a dependency and this version exposes no `App.enable_devtools` (see §0 addendum) | **gated**: devtools (`127.0.0.1:8081`) must never start without it (§9) |
| `--config PATH` | use an alternate config file instead of `~/.config/nhsd/config.json` | the only runtime override layer in §6; also what tests use to point at a fixture |

No subcommands in v1. `--config` implies the file is the whole config, not merged with the default one — keep
the override semantics simple and predictable, because a headless SBC gives no chance to recover from a
surprising merge.

### Version control

There is no git repo in this directory yet (verified). When one is created, `.gitignore` is the first file, and
it must contain at minimum:

```
.venv/
__pycache__/
*.py[cod]
.pytest_cache/
*.egg-info/
build/
dist/
```

- **Never commit `.venv/`**, and never document committing it. A virtualenv is machine-specific, unportable
  between Python patch releases, and a re-download of `textual`/`rich` from a 40 MB commit is not history worth
  keeping. Reproducibility comes from `pyproject.toml` plus the pinned versions recorded in §0, not from a
  checked-in environment.
- User data never enters the repo either: `~/.config/nhsd`, `~/.local/state/nhsd`, `~/.cache/nhsd` live outside
  the project tree by design (§6), so there is nothing to accidentally add. Don't create local config copies
  inside the project dir.
- No committed lockfile in v1 (§0: dependency declarations live in `pyproject.toml`). Revisit only if the
  project ever needs byte-for-byte CI reproducibility.

---

## 3. Application architecture

An "application" is a `Widget` subclass designed to be the body of a `Window`, plus a declarative spec.
No inheritance ceremony beyond one small base class.

```python
@dataclass(frozen=True)
class AppSpec:
    id: str                 # "files", stable, used in session files; equals the subpackage name
    title: str
    category: str           # "system", "tools", ...
    glyphs: tuple[str, str] # (collapsed, expanded) taskbar/palette icon
    factory: Callable[[DesktopContext], Widget]
    default_size: tuple[int, int] | None   # cols, rows; None = WM decides (geometry.DEFAULT_SIZE)
    min_size: tuple[int, int] | None = None  # None = geometry.MINIMUM_SIZE (§14, 2026-10-05 #2)
    singleton: bool = True  # re-open focuses existing window
    workspace: int | None = None           # pin to a workspace; honoured in P7 (§4's int model)
```

`DesktopContext` (`shell/context.py`) is the *only* thing an app receives. Small, explicit, no magic:

```python
class DesktopContext:
    app: "NhsdApp"
    config: Config
    launcher: LauncherService
    system: SystemService
    files: FileService
    notify: NotifyService
    wm: WindowManager
    @classmethod
    def for_app(cls, app) -> "DesktopContext | None": ...   # the palette's route to the desktop
    async def open_app(self, spec_id: str, **kwargs) -> Window | None: ...
    def post_exit(self, message, **params) -> None: ...
```

`post_exit` is a **notification** route (confirmed 2026-10-05, resolving the one-word ambiguity in this
sketch): it mirrors `NotifyService.push`/`App.notify` (`message`, `title=`, `severity=`, `source=`) and
exits nothing. The name stays as §3 wrote it so a later reader does not "fix" it into an exit call. An
app that must not import the shell still has one way to tell the user something (§1 rule 4).

Registration and launching:

- `apps/registry.py` holds the `AppSpec` list; the `AppSpec` type itself lives in `nhsd/apps/__init__.py`,
  because a registry-hosted type and app packages that import it form a cycle (§0 P3 addendum). This is
  the whole plugin system in v1: a Python list.
- The registry exposes one `textual.command.Provider`, so every app is instantly a palette entry — the
  launcher, the taskbar, and the keyboard all read the same source of truth. No custom fuzzy search UI.
- `WindowManager.open_spec(spec, context)` calls `spec.factory(context)`, wraps the widget in a `Window`,
  mounts it in the layer, assigns geometry and focus. `context` is an argument rather than a manager
  field so the WM holds no reference to the shell and its tests stay terminal-free (§11 P1).
- `singleton` reuse is answered from `WindowRecord.app_id` (set by `open_spec`), not from a map the shell
  has to keep in sync with closed windows — P2's `_app_records` dict and `_build_app` if-chain are gone,
  and `tests/test_architecture.py` keeps them gone.
- Optional lifecycle hooks — all with default no-op implementations on a thin `DesktopApp` protocol:
  `on_app_open()`, `on_app_close()`, `on_app_focus()`, `on_app_blur()`, `save_state() -> dict`,
  `load_state(dict)`. Only `save_state`/`load_state` matter for session restore; add the others when needed.

P7 wired the lifecycle hooks §3 promised, and pruned the ones nothing needs. Four generic body
questions now run through the shell, all duck-typed exactly as `close_requested()` and `initial_focus()`
are — the shell asks any body, never names an app: `save_state() -> dict` and `load_state(dict)` carry a
window's serializable slice through the session file (Editor: path, cursor, and unsaved text while it
fits a size cap; Files: the directory on screen; everything else: nothing, and that is the correct answer
for it); `on_app_close()` fires on the one close path — and *only* there, so an app's child process ends
with its window and not with its visibility; and quit itself is one action with one veto (`q`/`ctrl+q` →
`NhsdApp.action_quit_desktop` → the screen's `quit_veto` → `App.exit`), never a second mechanism.
`on_app_open`/`on_app_focus`/`on_app_blur` deliberately remain unshipped: §3's "add the others when
needed" still says no app on the desktop needs them, and speculative hooks are the framework creep §13
warns about.

P6 exercised both extension points §3 left open, in place: `DesktopContext` grew `config_service` and
`theme` (the settings app must reach the service that saves, and theme names are discovered at run time —
§6), and `WorkspaceScreen.close_window` consults one generic body hook, `close_requested() -> bool` —
True means "the dialog owns this decision; I will re-run the same single close path when the user answers".
Same shape as `initial_focus()`'s hook on the content: the shell asks any body a question, never names an
app. Clean windows and every pre-P6 app take the untouched path.

**Adding an app must touch exactly two places:** its own subpackage, and one line in the registry list.
Anything more is an architecture bug. This is the extensibility requirement, satisfied without a plugin API.

External programs (§5 launcher) are apps of a different kind — see §4/§5: they are represented by a
`ProcessWindow` that hosts either output capture or the terminal view. P3's reading of "the same registry
rules" (§14, 2026-10-05): they are managed as **windows** — taskbar entry, title, focus, z-order, close —
identically to registered apps, because that is the sentence's point; they are *not* `AppSpec` entries,
because a launched command is per-run data, not an installed application, and §9 requires it stay visibly
separate from the app list. `WindowRecord.app_id` is therefore `None` for them.

---

## 4. Window / panel architecture

### The core decision

Textual `Screen` objects are full-terminal and stack mutually exclusively — they are *not* windows. Therefore:

- **One `WorkspaceScreen` holds all windows.** Windows are ordinary `Widget`s inside a
  `WindowLayer` container positioned with CSS `position: absolute` + `offset` and explicit `width`/`height`.
- **`ModalScreen` is for true overlays only**: confirmations, launcher extras, error dialogs, key-help.
  These correctly sit above the entire desktop, including all windows.
- **`SCREENS`/`MODES`** on the App stay reserved for whole-desktop modes if ever needed (e.g. a fullscreen
  single-app "kiosk" mode, a lock screen). Not in v1.
- Panel/taskbar live on `WorkspaceScreen` as normal-flow widgets with the layer between them
  (`Vertical: panel / WindowLayer / taskbar`). Do **not** overlay the panel — absolute positioning plus
  recomputing every window's height on panel change is avoidable complexity.

### Geometry and resize

- On `Resize` (and on workspace switch), `WindowManager` clamps every window into bounds: keep titlebar
  visible, shrink rather than orphan. Store geometry as `(x, y, cols, rows)` in the window's `WindowRecord`,
  not derived from CSS at read time.
- Resize handle: bottom-right border region; `MouseDown` on it captures mouse (`App.capture_mouse`), then
  `MouseMove` deltas set width/height, floored at `min_size`. Release ends capture.
- Drag: `MouseDown` on titlebar → same capture pattern → `offset` update. Use `offset` (not re-mounting, not
  CSS mutation through a stylesheet) so Textual's compositor handles it.
- **Delivered in P7; two amendments.** The grip drag works on the real wire (measured: `stty size` in the
  terminal's own shell goes `6 46 → 12 54` through one corner drag), but only with raw SGR event bytes —
  the harness's earlier habit of writing `CSI ? 1000 h`-style mode-enabling sequences into the app's *input*
  is not a mode switch, it is keystrokes, and 8.2.8 feeds them to the focused widget (§0 P7 addendum).
  And the cascade counter restarts when the desktop empties: stagger exists to keep *successive* windows
  apart; after the last close there is nothing to stagger with, and the measured pre-fix behaviour (every
  window after the first round landing further down-right) contradicted the documented default slot.
  Pinned by `test_cascade_restarts_when_the_desktop_empties`.
- **Hard minimum terminal size: 80×24 (decided).** Below it, do not try to degrade the desktop — replace it.
  `shell/toosmall.py` defines a `TooSmallScreen` (a plain `Screen`, pushed via `App.SCREENS`/`MODES` — the
  first and only legitimate use of those class vars in v1) showing the required size, the actual size, and the
  keys that still work (`q` to quit, `ctrl-c`). Window drawing, WM geometry, and app widgets are simply not
  mounted while it is active, so no window code has to reason about degenerate sizes. Crossing back to ≥80×24
  pops the screen and restores the workspace exactly as it was.

### Focus management

- `WindowManager.active: WindowRecord | None`, a reactive. Exactly one window is active per workspace.
- `WorkspaceScreen` is the focus *broker*: a click anywhere in a `Window` calls `wm.focus(record)`; a
  `Window` whose `active` is False renders a dim border and its inner widgets keep normal focus visuals.
- Keyboard: `tab`/`shift-tab` cycle windows (never let raw `tab` reach an app's internal navigation before
  the window-level cycle is exhausted — bind on the layer), `ctrl-w` close, `ctrl-n` minimise,
  `alt-1..9` jump workspace, `f2` rename. Document each binding in `widgets/keyhelp.py` so the UI is
  self-describing over SSH where nobody remembers keys.
- **Delivered in P7, with two §7-mandated amendments:** `alt+1..4` is bound as `f2`-less §4 says (kitty-protocol
  clients deliver it), but a classic xterm encodes Alt+digit as ESC-then-digit — two keys, and §0's P6 addendum
  already proved the same for letters — so the classic-wire pair is `ctrl+pageup`/`ctrl+pagedown`
  (`\x1b[5;5~`/`\x1b[6;5~`, verified against 8.2.8's ANSI table and on the real pty). `f2` rename does not
  ship: §4 also says v1 has no per-workspace *names*, and a rename key for an unnamed thing is a lie.
- **Delivered in P7, amended twice by real-pty measurement.** (1) The workspace chords are *priority* screen
  bindings: 8.2.8's `ScrollableContainer` — which `DataTable` is — binds `ctrl+pageup`/`ctrl+pagedown` as
  page-left/right, so a focused Files table silently ate them (the pty run caught it; the headless suite
  could not, because every headless switch called the action). Pinned by `test_workspace_chords_survive_a_focused_table`.
  (2) "A click anywhere in a Window calls `wm.focus(record)`" now means what it says for the *already-active*
  window too: pressing its border made Textual drop focus (a frame is not focusable) while the WM's active-window
  early-return skipped re-asserting it, and the keyboard went nowhere until the next activation — the same
  branch now calls `_keyboard_focus`. Pinned by `test_clicking_the_border_of_the_active_window_keeps_the_keyboard`.
- Focus must survive: minimise/restore, workspace switch, modal pop (Textual restores prior focus on
  `pop_screen` — verify rather than assume).

### Z-order

Use **DOM child order** as the z stack: `WindowLayer` raises the focused window's widget to the end of the
child list. In textual 8.2.8 `Widget.move_child` is keyword-only for positioning —
`layer.move_child(window, after=layer.children[-1])` — there is no `move_child(child, True)` form. No custom
z-index bookkeeping. Raise-on-click and raise-on-focus are the same operation. Stale-window stacking after
close is then impossible by construction.

### Minimise / restore / maximise

- **Minimise = `display: none`, never unmount.** Unmounting destroys app state (scroll position, editor
  buffer, subprocess). `WindowRecord.state ∈ {normal, minimized, maximized}`.
- Maximise = cache `normal` geometry, set layer bounds. Restore = reapply.
- Taskbar shows every non-minimised window plus minimised ones in a distinct style. Clicking an entry
  **focuses** that window, restoring it if it was minimised; clicking the already-active entry does nothing
  (decided 2026-10-03 — deliberately *not* a minimise toggle, so click targets never change behaviour
  depending on which window is already on top). Minimise is `ctrl+n`.

### Workspaces

Physical multi-monitor is off the table (§0). Model: N workspaces (default 2, configurable 1–4), each a set
of windows. Implement as a `workspace: int` field on `WindowRecord` and **mount only the current
workspace's windows** into the layer — mounting the visible subset keeps the DOM and the compositor cheap and
makes "switch workspace" a single batch mount/unmount. State is preserved because `WindowRecord` (and its
app widget reference) outlives mounting. Pinning (`AppSpec.workspace`) covers the "always keep the terminal on
workspace 2" case. Do not add per-workspace names, wallpaper, or animation in v1.
- **Delivered in P7, mechanism amended by measurement:** the mount-set is *visibility*, not mounting. On
  textual 8.2.8 an unmounted window cannot be remounted — `remove()` runs the full prune (children closed,
  `_nodes` cleared, and the `is_mounted` flag stays stale-True, which is worse than an honest False because
  a re-mount decision reads it and skips the work). So a mount/unmount switch would destroy exactly the
  state this section promises to preserve. Windows therefore stay mounted and off-workspace ones carry
  `display: none` via a `Window.offscreen` class — §4's own minimise mechanism, and the same one with the
  same costs (no layout, no paint, DOM membership only). "Single batch" survives as one visibility pass;
  the WM's `_stack` (not the DOM) keeps z-order defined for hidden windows, and `move_child` keeps it
  identical to the DOM for visible ones. Every other sentence above holds as written: `WindowRecord.workspace`
  is the assignment, `WindowManager` the owner, `AppSpec.workspace` the pin, focus remembered per workspace.

---

## 5. Desktop services

One class per service, instantiated once when the desktop screen mounts (`WorkspaceScreen.__init__`, held
by it since P2 — a `Signal` needs a mounted DOMNode owner, §0 P1 addendum) and referenced from then on
through `DesktopContext` (§3). Each
declares whether it is safe to call from the UI thread.

| Service | Owns | Blocking policy | Notes |
|---|---|---|---|
| `config` | load/merge/save, change Signal | sync, tiny files | never in a worker |
| `logging` | rotating file sink, in-app ring buffer | sync write is fine; keep buffer capped | see §9 |
| `launcher` | spawn, track, signal, reap external processes | **async** subprocess only — *amended in P5:* the 5a interactive path is a synchronous `subprocess.run` inside an `App.suspend()` window, where the event loop is deliberately frozen (see §0 P5 addendum) | the only place argv is executed; batch captures, interactive hands over the real tty |
| `system` | cpu/mem/disk/uptime/hostname/os-release | **async worker**, cached snapshot — *amended in P2:* `/proc` reads measured at ≤0.15 ms each, so they run inline on the tick; only `shutil.disk_usage` (which can block on a dead mount) goes to a thread, with a timeout, on its own cadence. See §0 P2 addendum and `docs/psutil-memo.md` | `/proc/stat`, `/proc/meminfo`, `os.getloadavg()`, `shutil.disk_usage()` — all cheap enough for 2–3 s cadence without psutil |
| `files` | `scandir` (one-pass and resumable batched), stat, streaming read, the §9 boundary, the trash, and a `FileMonitor` on **one** directory | thread worker for scans; mutations are one syscall each and go through `asyncio.to_thread` anyway | bounds mandatory. *P4:* `DirectoryScan` is the resumable form (batched `next_batch`, capped keeps, count-only past the cap); `guard()`/`paths.confine` decide every change before it happens; `move_to_trash` is `os.rename` into `~/.local/share/nhsd/trash` and there is **no recursive delete anywhere** (§0 P4 addendum) |
| `notify` | queue, history, `App.notify` bridge, persistence of unread | sync, in-memory | see below |
| `session` | save/restore window set + app state | sync on exit **and on change (debounced)**, sync read + async restore on load | JSON in the state dir, `~/.local/state/nhsd` (§6). *P7:* atomic write via temp + `os.replace`, mode 0600, read-size cap, malformed ⇒ empty-session + warnings; a newer `version` is read best-effort with a warning — old nhsd must not brick a desktop the user already set up (§6's never-fail rule). No app-state object is ever validated by this service: `app_state` is an opaque dict its producer's `load_state` re-checks. |
| `theme` | build `Theme`s, apply, degrade by capability | sync | §6 |

**Notifications.** `notify.push(title, body, severity, source)` → `App.notify()` (Textual has a built-in
notifier and `Tooltip`/`HelpPanel`), plus an append to a bounded history the shell can show in a tray panel.
Severity maps to `App.notify`'s existing types. No DBus, no `notify-send` in v1 — over SSH there is no
display server to notify, and `notify-send` would silently fail. If real desktop notification delivery ever
matters, that is the trigger for a `dbus` dependency (§10).

**Process/application launching — the important part.** Two classes of external program, and conflating them
is where this architecture usually dies:

1. **Batch / capture** (`df -h`, `git status`, a build): run with `asyncio.create_subprocess_exec`, stream
   stdout/stderr into a `RichLog` with a line cap. Trivial, safe, ship this first.
2. **Interactive TUI** (`htop`, `vim`, `alsamixer`): needs a pty and an ANSI parser. Do not fake this early.
   Phase 5 has an explicit fork in the road:
   - *Cheap path:* `App.suspend()` → run the program on the real terminal → resume. Costs us: the desktop
     disappears for the duration, one program at a time. Verified `App.suspend`/`action_suspend_process`
     exist, and `Driver.can_suspend` tells us whether it is available. **Shipped in P5 (5a, 2026-10-05):**
     `apps/terminal` picks the program, `LauncherService.run_interactive` executes it inside the shell's
     `App.suspend()` window, refusals are results and never exceptions (§0 P5 addendum).
   - *Real path:* a `Terminal` widget: `pty.openpty()` + `loop.add_reader` on the master fd, a
     minimal VT100/xterm screen-model parser (rows, attrs, cursor, scroll region), `termios` raw mode,
     `TIOCSWINSZ` on resize. This is a multi-week sub-project; scope it as its own phase, not a detail.
   - tmux is installed and is worth naming precisely: it does **not** solve embedding. Its useful roles are
     (a) session survival across SSH disconnects (§7) and (b) a crude read-only pane view via polling
     `tmux capture-pane -p` for a "peek at a background session" feature. Do not plan the terminal app around
     tmux pane scraping; it is a detour that still requires an ANSI renderer.

**No service may construct a widget.** UI-observing-services subscribe to service Signals.

---

## 6. Configuration

### Locations (stdlib XDG resolver in `util/paths.py`)

Declared dependencies are `textual` + `rich` only (§10), so XDG paths come from `os.environ` + `pathlib`
rather than `platformdirs`. That is the whole resolver, per the desktop-entry spec — about 20 lines, and worth
owning given persistence is already stdlib `json`:

| Purpose | Rule | Resolves to here |
|---|---|---|
| User config | `$XDG_CONFIG_HOME` else `~/.config`, + `/nhsd` | `~/.config/nhsd/config.json` |
| System drop-in | `$XDG_CONFIG_DIRS` split on `:`, else `/etc/xdg`, + `/nhsd` each | `/etc/xdg/nhsd` (**not** `/etc/nhsd`) |
| App state / session | `$XDG_STATE_HOME` else `~/.local/state`, + `/nhsd` | `~/.local/state/nhsd/session.json` |
| Cache (indexes, logs) | `$XDG_CACHE_HOME` else `~/.cache`, + `/nhsd` | `~/.cache/nhsd/logs/nhsd.log` |
| Trash / persistent data | `$XDG_DATA_HOME` else `~/.local/share`, + `/nhsd` | `~/.local/share/nhsd` |

Resolver rules that are the actual footgun, and what its tests must cover: a value that is set but **relative**
(or empty) is invalid per spec — ignore it and fall back to the default rather than producing a path relative to
cwd; an unset `$HOME` needs a defined answer (fall back to `pwd.getpwuid(os.getuid()).pw_dir`) because cron and
some SSH-exec paths run without it; create dirs with `mode=0o700` for state and `0o755` for config, and never
follow a symlinked root without a warning (§9).

`platformdirs` is deliberately **not** a dependency here (it was, before the two-package stack was fixed in
§10/§14). If the resolver above starts needing more special cases than it saves, re-adding it is a legitimate
one-line decision — recorded in §10 E as a justified addition, not something to slip in.

Three roots, three meanings (decided; do not collapse them):

- `~/.config/nhsd` — user **preferences**. Worth keeping, small and predictable, editable in a pinch.
- `~/.local/state/nhsd` — transient **desktop state** (open windows, geometry, per-app state). Safe to delete
  to recover from a broken session; this is exactly why it must not live in the config dir.
- `~/.cache/nhsd` — **disposable**. Wiping it must never lose user data. Logs live here. `~/.local/share/nhsd`
  is separate again because it holds the trash, which is not disposable.

### Format: JSON for both config and session (decided)

`config.json` and `session.json` are both JSON, using stdlib `json`. Consequences worth naming:

- **Zero dependencies for persistence.** Read *and* write come from stdlib `json`, which is what lets the
  declared runtime set stay at **two packages: `textual`, `rich`** (§10). `PyYAML` may exist on the host but
  **no module may import it** — it is not installed in the venv, and a grep-based test should enforce that
  nothing imports `yaml`, so this choice is not silently reversed by a later model.
- **The cost is no comments.** JSON tolerates neither `#` nor trailing commas, so a hand-edited config cannot
  carry notes. Three mitigations, all cheap:
  1. **The settings app (P6) is the primary editor** — hand editing is a fallback for a rescue over SSH, not
     the design driver. Because defaults are invisible in a comment-free file, the effective configuration must
     be discoverable *in-app* (settings app shows default vs override per key).
  2. **Keys beginning with `_` are ignored by the validator**, giving users a legal place to write notes
     (`"_note": "battery saver off, see issue #3"`). Document this one line in the README; do not build a
     comment mechanism beyond it.
  3. Write with `indent=2`, `sort_keys=True`, `ensure_ascii=False`, `allow_nan=False`, and a trailing newline,
     so the file is diffable, stable across saves, and never emits the `NaN`/`Infinity` that Python's writer
     allows but JSON forbids.
- **Keep the shape shallow** (≤2 nesting levels, no arrays of objects in config) for the same reason one avoids
  deep YAML: a file edited under pressure over a flaky link must stay legible. Arrays only for enumerations of
  scalars (watched paths, disabled apps).
- **Never fail on a bad config file.** `config.py` reads with a size cap, catches `json.JSONDecodeError`,
  reports the path plus `e.lineno`/`e.colno` through a notification and the log, then **starts with defaults**.
  On a headless SBC the desktop is often the only UI, and bricking it on a stray comma is unrecoverable.

### Layering and round-trip rules

```
dataclass defaults (in code, settings.py)
   <- site_config_path drop-in (e.g. /etc/xdg/nhsd/config.json)   (system admin, optional)
      <- ~/.config/nhsd/config.json                                (user)
         <- --config PATH                                          (replaces the user layer, not merged)
```

- `Config` is a tree of dataclasses with typed defaults; `settings.py` is the single source of default truth.
- Merge = recursive dict merge on `asdict(defaults)`, user wins. Then validate into dataclasses and **reject
  unknown keys with a warning, not a crash** (forward compatibility matters when the SBC is headless and a bad
  config locks you out of the only UI).
- **Save only explicit overrides.** Write back only keys whose value differs from the default, so the user's
  file stays readable and upgrades do not accumulate stale settings.
- **Atomic write**: `tempfile.NamedTemporaryFile(dir=<same dir>)` + flush + `os.replace`. Never truncate in
  place — a power cut on an SBC mid-write is a realistic failure mode.
- Settings app edits live values and calls `config.save()`; every consumer subscribes to `config.changed`.
- `theme`, `workspaces`, `refresh` intervals, `animations` level, `mouse_enabled`, `terminal.*` are the
  config surface that actually matters; resist adding knobs without a consumer.

### Theming

- Represent themes as `textual.theme.Theme` objects built from a colour set; register via
  `App.register_theme`; ship user themes as files under `themes/` discovered by the theme service. Theme files
  are **JSON too** (same persistence decision, one parser, no second format in the codebase); a theme file is
  just a flat map of the semantic colour names below.
- **Capability-aware colour.** With `TERM=xterm` at 8 colours and `COLORTERM` unset, a truecolour-only palette
  will look broken. `theme.py` must read the detected colour system (Textual's `COLOR_SYSTEM='auto'`,
  `Theme.to_color_system()`) and provide a downgrade path: define every theme as (a) a set of semantic names
  — `bg`, `panel`, `accent`, `muted`, `danger` — and (b) per-capability values. UI code references semantic
  names through CSS variables (`App.get_css_variables()`), never raw hex. That single rule makes 8-colour,
  256-colour and truecolour look correct from one codebase.

- **Delivered 2026-10-07 (P6), concretely.** A theme file is flat JSON: `name`, `dark`, a `colors` map and an
  `ansi` map over Textual's own role names (`primary, secondary, accent, success, warning, error, foreground,
  background, surface, panel, boost`) plus an optional `variables` passthrough — the repo's CSS already reads
  those through `$variables`, so the role vocabulary is §6's rule with *zero* invented names, and semantic
  roles like "muted"/"selection" are served through `variables` (`foreground-muted`,
  `input-selection-background`) rather than a second table. Built-ins are `nhsd/themes/*.json`; user themes
  are `~/.config/nhsd/themes/*.json` and win by name. `theme.py` answers capability from Rich's detection
  (`TERM` + `COLORTERM`, never `TERM` alone; `theme.color_system` can force any tier) and builds the ANSI
  `Theme(ansi=True)` variant below 256 colours from the file's own `ansi` map — the downgrade is an explicit
  table per theme, not Rich's nearest-hue guess, and it also guarantees no raw RGB escapes reach a terminal
  that only claims 256. A malformed theme file is skipped with a warning; an unknown configured name falls
  back to `nhsd-night` with one (§6's never-brick-the-only-UI rule, applied to themes). Live switching is
  `config.changed` → shell re-registers and `app.theme = name` — widgets poll nothing and services build no
  widgets; §0's P6 addendum records the ansi-theme variable requirement (missing them dies at CSS parse).

---

## 7. SSH considerations

The most under-designed part of terminal desktops. Treat the terminal as an unreliable, capability-unknown,
high-latency network device.

**Scope, decided:** `nhsd` does **not** own authentication or login. It is launched inside an already
authenticated SSH session and P1 starts directly on the desktop — no login screen, no lock screen, no session
broker, no credential handling anywhere in the shell. "Logout" in this document always means *exit `nhsd` and
hand the terminal back to the user's shell*, never tear down the SSH session. Power actions that need
privilege degrade to printing the command (post-P7, §13), because owning them would smuggle an
authentication problem back in.

**Terminal size changes.** `Resize` is normal, not exceptional: window resizes, font-size changes, mobile
clients, `tmux` pane changes. Requirements: the **80×24 floor is enforced in one place** (`WorkspaceScreen`'s
resize handler, deciding whether to push/pop `TooSmallScreen`), never inside widgets; while the desktop is
shown, every window clamps into new bounds (§4); never assume a size (bound-check against `self.size` at use
time). Two implementation traps: (a) resizing a terminal window by dragging fires `Resize` many times per
second — debounce or gate only on *threshold crossing*, otherwise the push/pop of `TooSmallScreen` becomes a
repaint storm on exactly the links that are already slow; (b) `tmux` panes can hand us a size the client
supports but the pane does not, so re-read the real terminal size rather than trusting the last event. Also
support `TEXTUAL_DRIVER=linux_inline_driver` later as an "embedded in my shell" mode.

**Terminal capabilities.** Never trust `TERM`. At startup: read `TERM`, `COLORTERM`, check the detected colour
system, and probe for mouse and synchronized-output (Textual already queries DEC 2026 and fires
`TerminalSupportsSynchronizedOutput`). Surface the result in a `capabilities` debug command so that "the UI
looks wrong over ssh" is answerable from inside the app instead of by guessing. If 8-colour, apply the §6
downgrade.

**Mouse.** SGR mouse is available (`kmous=\E[<`), and Textual delivers `MouseDown/Move/Up/Scroll*`/
`MouseCapture`. Mouse must stay **optional**: window dragging and resize handles are conveniences with keyboard
equivalents (§4 bindings). Some clients (and `ssh -t` through odd ttys) report mouse incorrectly or eat
clicks into selection. Provide a `mouse_enabled` config knob that calls `capture_mouse`/disable, so a user can
restore native terminal text selection — this is the single most common SSH-TUI complaint.

**Keyboard input.** `App.ENABLE_COMMAND_PALETTE` + bindings cover discovery. Expect: no numpad parity across
terminals, some keys arrive as escape sequences after `ESCAPE_DELAY=0.1` (so never design a modal that depends
on bare `Esc` timing), kitty keyboard protocol may or may not be negotiated (there is a
`DISABLE_KITTY_KEY` escape hatch), and function keys are commonly swallowed by the client (F1/F11 fullscreen
in browsers, F12 devtools). Rule: **every function binding needs a `ctrl`/`alt`/`meta`-key or palette
alternative**, and default bindings should avoid bare function keys.

**Disconnect / reconnect.** Textual restores the terminal on clean exit, but a dropped TCP connection does not
run our `finally` blocks reliably. Mitigations, in order of value:
1. Wrap execution in **tmux session survival** (tmux is installed here; GNU `screen` is not): the launch
   script should `exec tmux new-session -A -s nhsd -- nhsd` when tmux exists and we are not already inside
   tmux. This makes a dropped SSH session resumable instead of fatal, and it is 2 lines.
2. Client side: recommend `ServerAliveInterval 30` / `ServerAliveCountMax 3` in the README, so idle sessions
   are not killed by NAT.
3. In-app: on `SessionEnd`/`SIGPIPE`/write failure, exit non-zero and *last state saved*; keep the session
   file cheap and always-valid (write on change, not only on exit) so a reconnect restores the same windows.
   **Delivered in P7 exactly as written:** `session.json` is rewritten 2 s after the last change that marks it
   dirty (one-shot timers fed by the WM's `windows_changed` signal — not a poll loop) and once more on every
   exit route — `q`, `ctrl+q`, SIGHUP and SIGTERM all end at the one `WorkspaceScreen.on_unmount`, where the
   save runs *before* the launcher's kill list, so the file records windows and never the aftermath. SIGHUP
   additionally skips the P7 dirty-changes veto: a dropped link has nobody left to answer a dialog (§7's own
   "exit-with-last-state-saved" is the answer). The tmux wrapper in (1) and the client config in (2) remain
   launch-script / README concerns — see README "Surviving a dropped session" — not nhsd code, per §13.
4. Never leave the terminal in raw mode, mouse-reporting on, or alt-screen active after an abnormal exit —
   verify by `kill -HUP`/`kill -9` and then checking that the shell still behaves (this is a real test, §11 P1).
   `Driver.no_automatic_restart` matters for how the app reacts to the tty dying; check it rather than assume.

**Latency and slow connections.** The renderer, not Python, is the bottleneck: bytes/sec on the wire.
- Set `TEXTUAL_ANIMATIONS=none` (valid values `none|basic|full`, verified) and `TEXTUAL_SMOOTH_SCROLL=0`
  (the env var backing `constants.SMOOTH_SCROLL`), and consider `TEXTUAL_FPS=15` (backing `MAX_FPS`, default
  60) when `latency > ~80 ms` or when the user says "laggy" — measured, not guessed; expose all three as
  config keys that the launch wrapper translates into env before `app.run()`.
- Never repaint on a data tick that produced no change: services must diff-before-signal (`cpu 12.3% → 12.3%`
  emits nothing).
- Batch: one `set_interval` driving the panel, not one per metric widget.
- Cap output volume everywhere (log tails, `RichLog` max lines, directory rows) — a `du -sh /` that dumps
  200k lines over a 3G link will wedge the session.
- `MAX_FPS=60` is wasted over SSH; the effective ceiling is the link. Do not add a paint-rate limiter of our
  own before measuring — Textual already coalesces.

**Graceful session end.** Handle `SIGHUP`/`SIGTERM` → save session → `App.exit()` → restore terminal. Provide
explicit `q`/`ctrl-q` "logout" and separate "restart desktop" so a user can recover a wedged UI without
killing the SSH session (which would leave the terminal in an unknown state). Do not offer host
shutdown/restart from the UI without an explicit confirmation dialog naming the machine (§9).

---

## 8. Performance

8 GB RAM is not the constraint; single-core CPU, the event loop, and the wire are.

**Likely bottlenecks, ranked:** (1) terminal byte throughput on repaint storms; (2) synchronous
`os.scandir`/`stat` on large or network-mounted trees blocking the loop; (3) window relayout on every reactive
write; (4) unbounded widget/DOM growth (one widget per file row); (5) subprocess churn from tight polling;
(6) Python import cost at startup — keep the import graph shallow because Textual itself is not small.

**Must stay event-driven (never polled):** process exit/streams (asyncio subprocess), file changes
(`FileMonitor`), user input, config changes, notification arrival, window geometry.

**Must run in a worker:** any filesystem walk (`@work(thread=True)`), `subprocess.run`-style capture,
`/proc` reads done in bulk, session/JSON I/O over 1 ms, anything doing hashing or diffing. Async workers for
subprocess/`aio`-friendly work; thread workers for genuinely blocking stdlib calls. Use
`exclusive=True` for the periodic system sweep so a slow tick cannot stack up, and `group=` to name the set of
repeating jobs so one instance runs.

**Must never block the UI thread:** `time.sleep`, sync `open().read()` of unbounded files, `subprocess.run`,
`os.walk`, `psutil`-style iteration over all processes, `requests`, DNS resolution, any C call without a
timeout. Every external call gets a timeout. Enforce with a test that runs the desktop headless under
`PYTHONHASHSEED`-independent conditions and asserts p95 reaction time (see §11 P2 gate).

**Update intervals (defaults, all config-overridable):**

| Item | Interval | Note |
|---|---|---|
| Clock | 1 s | recompute label only when the displayed string changes |
| CPU / load | 2–3 s | `os.getloadavg()` is one syscall; sample `/proc/stat` deltas only |
| Memory | 3–5 s | `/proc/meminfo` is ~1 ms |
| Disk usage | 30 s | `shutil.disk_usage` per mount; mounts are a short cached list |
| Network | 5–10 s | read `/proc/net/dev` deltas; skip entirely if absent |
| Sparkline history | same as source | fixed ring buffer, e.g. 60 samples — never grow unbounded |
| `FileMonitor` | 1–2 s poll, watched dirs only | it is polling; do not watch `/` or `$HOME` root |
| Directory listing | on demand + on notification | never periodic — *P4:* the notification is `DirectoryWatch`, one `FileMonitor` on the directory in view, polled at `files.watch_seconds`; a change coalesces into one refresh if a scan is already running |
| Taskbar/window list | on event only | 0 ms polling |

**Structural rules:** mount only current-workspace windows (§4); prefer `DataTable`/`ListView` for directory
content because they render only visible rows — and note that **`Tree` has no lazy-node API in 8.2.8**
(`set_loading`/`loading` is a spinner, not deferred population), so a big tree must populate each node's
children on expand by hand rather than assuming the widget streams them; never build 50k `Static` rows; reuse
window widgets instead of recreating on focus; cache rendered `Text`/`Content` for the panel; keep `sys.path`
imports lazy for apps not yet opened (Textual's `lazy` module exists — check its API before adopting); profile
with `python -X importtime` for startup and Textual's devtools (`TEXTUAL_DEBUG`, `127.0.0.1:8081`) for frame
time — note devtools needs an SSH port-forward, document it rather than assuming it just works.

---

## 9. Security

Runs as the user on a real Linux box with the user's full privileges. Nothing here is exotic; all of it is
where TUIs actually go wrong.

- **Subprocess execution:** `asyncio.create_subprocess_exec(*argv)` — never `shell=True`, never
  `os.system`, never string-concatenated commands. Manifest entries store `argv` lists. The one place a shell
  is legitimately required is the terminal app running the user's own `$SHELL`, and even then: build argv, do
  not interpolate user text into a `-c` string.
- **User-typed launch commands** (palette "run command…" — P3 delivers this as `ctrl+r` + `PromptScreen`
  rather than a palette entry, §3/§11): treat as the user executing their own commands —
  it is a feature, not an injection vuln, *provided* (a) it never runs as another user, (b) it is not reachable
  from untrusted data, and (c) the UI states plainly that it runs a shell. Separate it from app entries in the
  palette so nobody accidentally executes a string they thought was an app name.
- **Never elevate.** No `setuid`, no `sudo` in manifests, no password prompts. Host power actions
  (`systemctl poweroff`) go through systemd/loginctl and degrade to "permission denied, run this yourself"
  when polkit refuses — do not work around it.
- **Untrusted input paths:** filenames from disk, `os-release` text, process names, git output, pasted text
  (via terminal paste over SSH = arbitrary attacker-controlled string). Rules: no `eval`, no `exec`, and no
  object-constructing deserialiser anywhere — `json.loads` is the only structured reader and it cannot execute.
  Strip/escape control characters before display (a terminal-rendered ANSI sequence coming from a filename is a
  real attack on the *viewer's* terminal — sanitize with stdlib `unicodedata`/explicit filter and render via
  Rich markup-escaped strings, never raw markup), and never auto-execute anything that arrived as data.
- **Filesystem access:** the file manager runs with the user's rights and should *confine* destructive ops.
  Use `Path.resolve()` then `is_relative_to(root)` before delete/move/write; refuse symlinks that escape the
  root; refuse `/` and `$HOME` deletion outright without a distinct confirmation that names the path.
  Deletions go to a trash directory in the data dir (`~/.local/share/nhsd/trash`, §6) where practical rather
  than `rmtree`.
  - *Implemented in P4 as:* `util/paths.confine(target, root, protected=…)` → a `Confine` verdict
    (`requested`, `resolved`, `reason`), applied by `FileService.guard()` to **every** mutation — trash,
    rename, new folder, and the restore destination — and never to reads (browsing is not confined; §9
    confines *changes*). Two comparisons, not one: the written form against the written boundary (that is
    what refuses `..` traversal) and the resolved form against the resolved boundary (that is what refuses
    a link that leaves). Comparing only the resolved pair would make every entry of a symlinked `$HOME`
    look like an escape; comparing only the written pair would let a link out.
  - `files.root` is the boundary (default `$HOME`, must be absolute or it is ignored and warned about, the
    same §6 rule as the XDG variables) and the file manager *starts inside it*, so the path on screen is
    always a path the user may change. `files.trash_dir` overrides where the trash lives.
  - Deletion is `os.rename` into `trash/<timestamp-N>/` holding the item plus an `info.json` manifest
    (original path, name, kind, time). A directory is therefore moved as one link update and its subtree is
    never walked. Cross-filesystem (`EXDEV`) is a **refusal**, not a copy: the copy-then-delete fallback is
    the recursive delete this phase forbids. Purging removes files with `os.unlink` and *empty* directories
    with `os.rmdir`, and refuses a non-empty directory instead of recursing (§11 P4: "a directory deletion
    must not accidentally become an unrestricted recursive delete"). `tests/test_architecture.py` parses
    every module in `nhsd/` to prove no `shutil.rmtree`/`shutil.move`/`os.removedirs` exists.
  - Refusals are reported in the notification history through `DesktopContext.post_exit` (§5), before any
    confirm dialog opens — a confirm for an action that will be refused teaches the user to press `y`.
- **Configuration files:** `os.chmod(0o600)` on anything we write that could later contain credentials;
  `0o700` on the state dir. Config must never store secrets; if a feature wants a token, that is the trigger
  for `keyring` (§10), not a `config.json` key. Load-time: ignore/flag unknown keys (and `_`-prefixed note keys
  are skipped, not rejected), cap file size, and never follow
  a symlinked config file outside the config dir without a warning.
- **Path handling in services:** every `open()` on a user-supplied path is bounded by a size limit or
  streamed in chunks; reading `/proc/kcore`-like pseudo-files unbounded is an instant OOM. Set explicit
  caps in `files.py`.
- **Privileges and scope:** single-user, no daemon, no listening sockets. Devtools binds `127.0.0.1:8081`
  and is **dev-only** — ensure it is never started in the shipped path. Log file must be in the user's own
  cache dir with permissions that stop other users reading command history.
- **Logging hygiene:** log argv *as given*, never interpolated commands; redact obvious secret shapes
  (`--password`, `TOKEN=`); cap line length; rotate with a hard total byte budget (`logging.handlers.RotatingFileHandler`,
  e.g. 3 × 512 KiB) — log growth on a small SBC rootfs is a real operational failure. Never log to stdout:
  Textual owns it.
- **Auditability:** an `about → capabilities & security` panel listing what the desktop can touch (config
  paths, watched dirs, running children) is cheap and makes the trust model legible.

---

## 10. Dependency strategy

Target: **two declared runtime dependencies** — `textual`, `rich`, on **Python 3.13+**, installed only into
`.venv` (§0). The count fell from four as the plan sharpened: JSON removed `tomli-w`-class writers, Textual's
own `FileMonitor` removed `watchdog`, and a ~20-line stdlib XDG resolver removed `platformdirs`. Everything
else is refused until a named feature needs it — and "might be useful later" is not a named feature.

### A. Stdlib — use aggressively (no cost, no churn)
`asyncio`, `subprocess`, `pathlib`, `os`, `shutil`, `stat`, `glob`, `tempfile`, `dataclasses`, `enum`,
`typing`, `abc`, `functools`, `itertools`, `collections` (deque ring buffers), `time`, `zoneinfo`, `datetime`,
`locale`, `gettext`, `json` (**config + session + theme files — the whole persistence layer**), `tomllib`
(read-only, if ever needed), `configparser` (no — JSON chosen), `hashlib`, `difflib` (file diff later),
`textwrap`, `unicodedata` (sanitize), `logging`, `signal`, `fcntl`, `termios`, `pty` (terminal app), `struct`,
`resource`, `platform`, `shlex`, `argparse`, `contextlib`, `copy`, `math`, `random` (window cascade jitter),
`pwd` (the `$HOME`-unset fallback in the XDG resolver, §6), `sqlite3` (only if history/search demands an
index), `unittest` (**the test runner** — `TestCase` + `IsolatedAsyncioTestCase`; `pytest` installs trivially
into the venv now, so staying on `unittest` is a choice, not a workaround — see §0).

### B. Textual / Rich — consume before adding anything
Already provides: command palette + providers + fuzzy search, `FileMonitor`, `TextArea`/`document`, `Tree`,
`DataTable`, `DirectoryTree`, `Sparkline`, `Digits`, `ProgressBar`, `TabbedContent`, `OptionList`, `ListView`,
`RichLog`, `Tooltip`, `HelpPanel`, `KeyPanel`, `Header`/`Footer`, themes + `register_theme`, `notify`,
`work`/workers, `Signal`, `reactive`/`var`, timers (`set_interval`), `run_test` for tests, synchronized-output
detection, headless driver. If a proposed feature needs a library, the first question is: *does Textual have
it?* — in this version the answer is often yes.

### C. Declared runtime dependencies — exactly two
| Dep | Why | Keep? |
|---|---|---|
| `textual` | framework | yes |
| `rich` | rendering. Pulled in by textual anyway, but declared explicitly because we import it directly — an undeclared import is a dependency that nothing protects. | yes |

Both install into `.venv` only (§0), and `pyproject.toml` pins them to the versions §0's API checks were
validated against.

Transitive and free (do not declare them; do not import them directly unless needed): `Pygments` (arrives with
Rich, so editor syntax highlighting works today), `markdown-it-py` / `linkify-it-py` / `mdit-py-plugins`
(Textual deps; `MarkdownViewer` available), `typing_extensions`.

| Present on this host but **not in `.venv` and not used** | Reason |
|---|---|
| `pyyaml` (apt-installed in `/usr/lib/python3/dist-packages`) | Persistence is JSON, so there is nothing left for it to do. Not in `pyproject`; importing it fails the dependency test. |
| `platformdirs` (currently in `~/.local`, invisible to the venv) | Replaced by the stdlib XDG resolver in §6. If that resolver grows past ~40 lines, re-adding it is a legitimate, documented decision (§10 E). |
| `python-apt` | Debian system package. Interesting for a future package-manager app (P8), not a dependency we can assume elsewhere. |

### D. Drop from the plan unless a phase demands it
| Dep | Verdict |
|---|---|
| `psutil` | **Not added — measured 2026-10-04 in `docs/psutil-memo.md`.** Original instruction: **Not an architectural dependency (decided).** Measure in P2 what `/proc` + stdlib actually give us: `os.getloadavg()`, `/proc/stat` deltas, `/proc/meminfo`, `shutil.disk_usage()`, `/proc/net/dev`, `os.listdir("/proc")` for pids. Keep it only if it provides something **materially** useful and hard to obtain correctly by hand — realistically that means per-process ownership/trees/uids and network connection tables. The decision is recorded in P2's gate as a written measurement, not a vibe. Note that `.venv` makes installing it trivial (§0), so the only barrier is the justification — the ease of `pip install` is precisely why the memo matters. The measurement found psutil **not faster** at the per-process tables it would have been bought for (5.8 ms vs 5.2 ms for 40 pids — it reads the same files), and slower for uptime and disk; the whole P2 snapshot costs 501 µs at a 3 s cadence. §10's two-package stack holds. |
| `watchdog` | **No.** `textual.file_monitor.FileMonitor` exists and is polling, which is exactly what we want over slow/network FS. Cost of `watchdog`: a C extension + inotify limits + a second mental model. |
| `pillow` | **No.** There is no image display target; there is no framebuffer, and truecolour image rendering in a terminal is a different project. If previews ever matter, use `terminfo`-gated sixel/kitty-protocol probes and defer the dependency. |
| `httpx` | **No.** Nothing in v1 makes network requests. If a weather/net-status widget appears, that is when it is proposed. |
| `orjson` | **No.** Config and session files are tiny; stdlib `json` is not a bottleneck. |
| `tomli-w` | **No.** Persistence is JSON, which needs no writer dependency at all. |
| `pyyaml` | **No** (was "yes" before the JSON decision). Present on the box via apt, but not declared and not imported. |

### E. Future trigger list (each is a decision, not a default)
`tree-sitter` + grammars → editor needs real incremental parsing beyond `TextArea`'s existing highlight.
`keyring` → any feature storing credentials. `dbus-next` → real desktop-notification delivery to a GUI session.
`textual-dev` → **dev only**, never a runtime dep. `aiofiles` → only if streaming reads show up in profiles.
`setproctitle` → nicer `ps` output for the launched desktop; cosmetic.
`platformdirs` → if the §6 XDG resolver accumulates special cases; it is a fair trade, just not one to make by
default. `pytest` → if async test fixtures genuinely reduce duplication; `unittest` is the default (§0).

Rule to enforce in review: a new dependency needs (1) the phase it serves, (2) the stdlib/Textual alternative
considered and why it lost, (3) its transitive footprint on an SBC, and (4) the line in `pyproject.toml` it
justifies. Because `.venv` removes all mechanical friction (§0), the discipline is entirely documentary — that
is what keeps a two-package stack from quietly becoming a twelve-package stack. A test asserts that nothing
imports `yaml` or `platformdirs` and that `pyproject` declares only the two runtime deps.

---

## 11. Development roadmap

Each phase ends with something runnable over SSH and a green test gate. Do not start a phase whose gate is
unmet.

**P0 — Skeleton, terminal honesty, minimum size (small)**
Objective: launch, render, quit, and always restore the terminal — from a reproducible `.venv`.
Components: `.venv` created and the §0 bootstrap checklist run (§0 — this is literally step one, before any
code), `.gitignore` (contains `.venv/`, §2), `pyproject.toml` (2 deps) + `[project.scripts]`, `__main__.py`
with argparse exposing **only** `--help/--version/--debug/--config`, `app.py` with a placeholder
`WorkspaceScreen` (panel + taskbar as plain statics), `settings.py` defaults, `util/paths.py` (the stdlib XDG
resolver, §6 — needed before `config.py` can find anything), `services/config.py` (JSON: load/merge/save,
atomic write, unknown-key and parse-error tolerance) + `logging.py`, `shell/toosmall.py` (the 80×24 gate —
belongs here, before any window code exists, so the WM never has to handle degenerate sizes), `Makefile`
(`run`/`test` via `.venv/bin/python`, so they work with or without activation).
Deps: textual, rich — installed **into `.venv` only** (§0). If the bootstrap's version check contradicts §0,
update §0 before writing code against it.
Starts directly into the desktop — no login, no auth, no lock screen (§7 scope decision).
Gate: `make run` starts on the SBC; `q` exits 0; after `kill -HUP`/`kill -9` the shell is still usable
(no stuck raw mode, no leftover mouse reporting, no alt-screen); `config.json` round-trips to
`~/.config/nhsd` and only overrides are written; **feeding it truncated/invalid JSON yields defaults + a
visible warning, not a crash**; shrinking the terminal to 79×23 or 80×23 shows `TooSmallScreen` and growing
back restores the desktop; `--version` prints versions + detected colour system; `--config` against a fixture
file is honoured; `--debug` is the only path that opens devtools; `python -c "import nhsd.app"` is clean;
headless `App.run_test()` smoke test exists; **`.venv` isolation is proven** (`site.ENABLE_USER_SITE` is
`False`, `sys.prefix` is the venv, and packages that exist only outside it — `yaml`, `apt` — are
unimportable there); `util/paths.py` has unit tests for the relative-value, empty-value and unset-`$HOME`
cases (§6).

> Corrected during P0: this gate first claimed "platformdirs is unimportable inside the venv". Wrong —
> platformdirs 4.12.2 had been installed *into* `.venv`, so importing it proves nothing. Isolation is
> demonstrated by `yaml`/`apt` being absent instead (both verified). It stays unused by nhsd either way.

**P1 — Window manager (the hard, novel part)**
Objective: free-floating, focusable, draggable, resizable, minimisable windows on one screen.
Components: `wm/window.py`, `wm/manager.py`, `wm/geometry.py`, `WindowLayer`, z-order by DOM order
(`move_child(child, after=...)` — keyword-only, §4), focus broker, keyboard bindings, `widgets/keyhelp.py`,
taskbar wired to window records, Resize clamping.
Deps: none new.
Geometry consequence of the 80×24 decision: **default and minimum window sizes must be expressed relative to
80×24**, not to a big dev terminal. Three windows at their defaults, plus panel + taskbar, must fit and stay
usable at exactly 80×24 — otherwise the only supported floor is unusable and cascade placement looks broken
precisely where SSH clients (phones, small splits) land.
Gate: 3 windows coexist at 80×24; drag/resize work with mouse *and* keyboard; z-order correct after rapid
click/close/focus sequences; window survives minimise/restore with state intact; dragging the terminal through
80×24 repeatedly does **not** thrash push/pop (threshold-crossing gating/debounce verified, assert mount
counts not just pixels); unit tests for `geometry` (clamp/cascade) and `manager` (state transitions) run
without a terminal.

**P2 — Services + first apps**
Objective: real data in windows, without ever blocking; and a *measured* psutil verdict.
Components: `services/system.py` (stdlib/`/proc` only), `launcher.py`, `notify.py`; `apps/about`,
`apps/system` (metrics + Sparkline); worker discipline; diff-before-signal.
Deps: none new. **psutil is deliberately not added here** (§10): implement the panel metrics from
`/proc/stat`, `/proc/meminfo`, `os.getloadavg()`, `shutil.disk_usage()`, `/proc/net/dev` first.
Gate: panel updates at configured cadence; a 10-second `sleep`-style subprocess in a window does not stall
the UI (assert by driving a timer concurrently in a test); no zombies after children exit (`waitpid` reaping
verified); notifications appear and are bounded in history; `p95` reaction-time check stays under
`SLOW_THRESHOLD` during a background scan; **plus a written `docs/psutil-memo.md`** listing each metric,
where it came from, its measured cost per read, and the verdict on whether psutil is warranted — no
dependency is added later on the strength of a guess, and the memo is the evidence the verdict was made.

> **P2 delivered 2026-10-04.** Every gate item above has a test; the memo exists and its verdict is
> *no psutil* (measured: the whole snapshot costs 501 µs median at a 3 s cadence, and psutil is not
> faster even at the per-process tables it was bought for — see `docs/psutil-memo.md` §2).
> Two scope corrections came out of building it, both deliberate:
> (a) `ctrl+o` and the P1 demo window are **gone**, replaced by the app keys `ctrl+a`/`ctrl+s`/`ctrl+f`
> and the run prompt `ctrl+r` (§14 amendment below);
> (b) `apps/files` and `services/files.py` arrived a phase early, because "real data in a window, without
> ever blocking" needs a directory to read, and the read-only listing is the smallest thing that proves the
> worker discipline §8 demands. P4 still owns navigation, actions, watching and trash. *(It shipped them
> all on 2026-10-05 — see the P4 note below and §0's P4 addendum. The read-only listing is still what is
> there, and `FilesView`'s API is a subset of what P4 built on.)*
> The command palette stays disabled: it is P3's registry surface, and P2's four app commands do not need it.

**P3 — Launcher, registry, app lifecycle**
Objective: discover and open everything from one place; cheap app addition.
Components: `apps/registry.py` + one `textual.command.Provider` exposing all app commands, palette enabled,
singleton/focus-existing semantics, `AppSpec` geometry, `DesktopContext`, the "add an app = 2 files" rule.
Deps: none new.
Gate: `ctrl-p` finds apps by fuzzy name; opening the same app twice focuses it; a new app added by
registry line only shows up everywhere with no other change; the import test forbidding
app→app imports passes.

> **P3 delivered 2026-10-05.** Every gate item has a test (`tests/test_registry.py`, 29 cases, plus 5
> registry rules in `tests/test_architecture.py`), and all of them were re-run over a real pty
> (§0 P3 addendum). Suite: **453 → 487 tests**, dependencies unchanged.
> What shipped: `apps/__init__.py::AppSpec`, `apps/registry.py` (`APPS`, `spec()`, `AppCommandProvider`),
> `shell/context.py::DesktopContext`, `WindowManager.open_spec` + `record_for_app`, `WindowRecord.app_id`,
> `AppSpec` geometry (default/min per app, still clamped by §4), and the palette switched on at `ctrl+p`
> with the registry as its **only** provider.
> What P2 scaffolding this removed: the shell's `_app_records` map and `_build_app` if-chain —
> `shell/workspace.py` no longer names a single application, which
> `tests/test_architecture.py::test_only_the_registry_names_an_app` now enforces for every module outside
> `apps/` (relative imports included, and the resolver has its own probe test).
> Deliberate non-scope, all of it belonging to a later phase: Textual's own
> `SystemCommandsProvider` is *not* in `App.COMMANDS` (its "Theme"/"Keys" entries would advertise P6
> theming and a help panel we do not use); `AppSpec.workspace` is declaration only — workspaces and
> pinning are P7; "run a command" stays on `ctrl+r` and is not a palette entry (§11 P3's component list
> says the provider exposes *app* commands; §9's requirement that a typed command be visibly separate
> from app entries is satisfied by it not being in the palette at all); launched-command windows keep
> `app_id = None`, because they are not registered apps; and the taskbar still shows window state rather
> than app glyphs, which is §14's confirmed P1 decision — the `glyphs` pair is consumed by the palette.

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

**P5 — Terminal / external programs**
Objective: run `htop`/`vim`/a shell without losing the desktop.
Components: `apps/terminal`. **Decision point inside the phase:** 5a = `App.suspend()`-based launch
(one-at-a-time, honest, ships in a day); 5b = pty + ANSI screen model widget. Ship 5a first; do 5b only
after P6, and as its own multi-session project with a documented VT100 subset.
Deps: none new (`pty`, `termios`, `fcntl`, `struct`).
Gate: 5a: program runs, desktop restores terminal state cleanly on resume, resize during run doesn't
corrupt on return, SIGHUP during run leaves the session file valid. 5b later: xterm-ops test suite subset
passes; `vim` usable; `TIOCSWINSZ` on Resize.

> **P5 delivered 2026-10-05 — 5a only, exactly as the decision point prescribed.** Shipped: `apps/terminal`
> (a picker window — shell / htop / vim, missing programs disabled — whose note line states plainly that
> the desktop pauses and the program takes the real tty), `LauncherService.run_interactive` (the only
> synchronous `subprocess.run` in the codebase, executed inside the shell's `_terminal_handoff` gate —
> argv still executes nowhere else), and `InteractiveRun` results: every outcome, including refusals,
> is data. The service owns state and the guard; the view owns widgets; nothing in `services/` imports
> the UI. `Driver.can_suspend` is checked before `App.suspend()` is entered — headless/web drivers are
> refused honestly, which also makes the refusal deterministic under `run_test`.
> Gate evidence (real pty, checks 35–44 of the harness): the shell really runs (a bash child of the
> desktop pid is in the process table and the pty echoes input), `exit` returns a repainted, key-taking desktop; htop takes the tty (canonical mode off
> while it runs is measured on the slave, not assumed); a real `TIOCSWINSZ` mid-run resumes coherently at
> the new size; two cycles leak no fds or threads; SIGHUP during a run is deferred while the child owns
> the terminal and then exits code 0 with the terminal restored; no zombies at any boundary. The gate's
> "session file valid" clause is **N/A until P7** — session persistence does not exist yet, so there is
> no file to leave invalid; the deferral behaviour that replaces it is what was asserted. Suite: **629 →
> 649 tests** (`tests/test_terminal.py`, 20: suspend/resume window bookkeeping, exit codes, not-found
> refused before hand-off, busy guard, Ctrl-C/OSError/exception-inside-window all resume, gate refusals as
> results, reaping and no-zombie, batch-path isolation, headless `can_suspend` refusal through the real
> wiring, the picker UI incl. disabled-skip, and a handoff whose `__enter__`/`__exit__` fails).
> Dependencies unchanged: `textual==8.2.8`, `rich==15.0.0`.
> **Deliberately not shipped, still §11's words:** 5b — pty, VT100/xterm screen model, `TIOCSWINSZ` on a
> `Terminal` widget — remains after P6 as its own multi-session project; no emulator, no parser, no tmux
> pane scraping was written. Known limits of 5a: one program at a time, the desktop disappears for the
> duration, Ctrl-C can reach both child and desktop (interrupted-and-resumed is the tested outcome), and
> Ctrl-Z inside a program can stop the desktop too — `fg` brings it back; both are properties of the
> cheap path, not regressions.

**P6 — Editor + settings + theming**
Objective: text editing and user-visible configuration.
Components: `apps/editor` over `TextArea` (open/save, dirty flag, atomic save, no tree-sitter), `apps/settings`
driven by the config schema with live apply, `services/theme.py` with the 8-colour downgrade and semantic
colour names, themes-as-files discovery.
Deps: none new. (Only add `tree-sitter` if highlighting provably fails.)
Gate: editing a 5 MB file does not block the loop; unsaved-changes prompt on close; a theme looks correct at
`TERM=xterm` **and** `xterm-256color` (test both by driving `TERM` in the harness); settings changes persist
across restart and hot-apply without restart.

> **P6 delivered 2026-10-07.** Every gate item has a test *and* was re-run over a real pty at both required
> `TERM`s (§0's P6 addendum records the measurements; the CHANGELOG entry carries the phase narrative).
> Suite: **649 → 730 tests**, dependencies unchanged (`textual==8.2.8`, `rich==15.0.0` — themes are stdlib
> `json`, and `tree-sitter` was not needed: everything the gate asks lives in `TextArea`).
> What shipped: `apps/editor` (`TextArea` + the two-cache 8.2.8 adapter; chunked 5 MB-safe feed; atomic
> `save_document`; the `close_requested()` hook on the shell's single close path; a `ChoiceScreen` grown
> from the existing dialog family — Save / Don't Save / Cancel); `apps/settings` (rows generated from the
> `Config` dataclasses, validated by `settings.validate()`, persisted only through `ConfigService.save()`;
> a live/new-window/restart tag per row naming its consumer); `services/theme.py` (themes as flat JSON
> files of semantic colour names — Textual's own role vocabulary — with an explicit per-theme ANSI map as
> the 8-colour downgrade, Rich-based capability detection behind `theme.color_system` overrides, user-dir
> precedence, and skip-with-warning for anything malformed); `nhsd/themes/*.json` built-ins; a `theme`
> section in the schema; `ConfigService.changed` (the §5/§6 Signal) with the shell re-arming clock,
> sweep and theme on it; `DesktopContext` grew `config_service` and `theme` (§3's fields, not a new
> pattern); registry lines for `editor`/`settings` with `ctrl+l`/`ctrl+g` (and the editor's `ctrl+w` priority reclaim of the WM close key — §0 addendum).
> Deliberate non-scope, all of it belonging to later phases or to §13: no tree-sitter/LSP/highlighting
> beyond what `TextArea` gives plain documents; no editor tabs, split views, search/replace or go-to-line
> (the §13 "editor ambitions" list survives); no second dialog/notify/config framework anywhere; no
> session save on quit behind a dirty editor (P7 owns "what survives quitting" and took the hand-off
> in §11 P7: the veto + the session file; the per-window guard remains the P6 contract); no clipboard;
> no file-manager→editor "open with" wiring (out of P6's three areas);
> and 5b-lite (the embedded line-mode terminal) was pulled forward into P7 by §11's "no obvious way
> back" problem — the full 5b VT screen model still waits, exactly as §11 always said it would. Known limits worth the
> read: pathologically long single lines stay slow to edit (8.2.8 cursor math is O(line) — `Terminal`→vim
> is the answer), undo granularity is the `TextArea`'s own, and the panel's show-* toggles plus the
> history bound are restart settings — the settings app says so per row.

**P7 — Desktop lifecycle, workspaces, session persistence + terminal**
Objective: it survives your workflow, and "Terminal" never takes the desktop away.
Components: `services/session.py` (write-on-change, restore at start), workspaces (show the current subset,
`alt-1..4` on capable clients + `ctrl+pageup`/`ctrl+pagedown` on the classic wire, pinning), the embedded
line-mode terminal (5b-lite: real pty, no VT parser — §0's P7 addendum owns the why), the one shutdown path
with its dirty-changes veto, and the README's disconnect-survival docs (tmux + `ServerAliveInterval`, §7).
Deps: none new.
Gate: kill the process uncleanly, relaunch, same windows/state; workspace switch with 10 windows across
2 workspaces keeps windows, geometry and z-order; the terminal opens, computes, closes — all inside NHSD.

> **P7 delivered 2026-10-07.** The three acceptance lines — the terminal never abandons the desktop, windows
> survive switching, state survives quitting — are met, and each was measured before being believed (§0's P7
> addendum carries every fact; the CHANGELOG entry carries the narrative). What shipped:
> `LauncherService.launch_pty`/`write_pty`/`resize_pty`/`close_pty` (argv still executes nowhere else; a pty
> launch is a `Launch`, so tracking, group-kill and reaping are the same machinery — `shutdown_now` takes the
> master fds too); `apps/terminal` rewritten as a normal window with a real shell on it (`TERM=dumb`, escape
> filter, capped `RichLog`, line-at-a-time input, self-close on `exit`, `on_app_close` kills the group,
> failures land as notification + status and the window stays); `WindowRecord.workspace` +
> `WindowManager.switch_workspace`/`move_to_workspace`/`set_workspace_count`/`remember_active` with the
> visibility mechanism §4's minimise already blesses (8.2.8's `remove()` is terminal — measured, §0); the
> shell wiring (`alt+1..4` + the classic pair, the taskbar's workspace filter + `ws n/N` hint, `shell.workspaces`
> live through `_on_config_changed`); `services/session.py` + `shell/workspace.py` restore/save (write-on-change
> 2 s debounce, atomic, 0600, schema-checked element-by-element, bootable from garbage); the `save_state`/
> `load_state`/`on_app_close` hooks (editor, files; §3's protocol, duck-typed like `close_requested`);
> `NhsdApp.action_quit_desktop` as the single shutdown path with the screen's dirty-changes veto (signals
> skip it, `ctrl+q` joins it). Deliberate limits, §0's measurements behind each: the terminal is a
> **line** terminal (full-screen programs refuse or print nonsense *as content* — the 5b VT parser stays its
> own multi-session project), a pty child has no controlling terminal (job-control signals aren't
> line-discipline-generated — `close_pty` kills the group; ^Z-style tricks are out), dirty buffers larger
> than 64 KiB cannot ride in the session file (they stop a quit and name themselves first; nothing is
> ever silently cleaned), a launched command's window is not restorable state (a launch is run data, §3),
> and the session file is opt-out only by deleting it — `~/.local/state/nhsd` is the documented recovery
> (§6). Real-pty validation: 58 → 82 checks at both required `TERM`s, terminal restored at every boundary,
> no fd/thread growth, no zombies, and §11's kill -9 gate run verbatim. Suite: **730 → 779 tests.**

**P8 — Post-core (opportunistic, only when core is stable)**
Clipboard/selection integration, `notify` history tray, widget/dashboard framework, plugins-with-entry-points,
multi-user/role config, packaging (`deb`), package-manager app (note `python-apt` is already installed on
this box), app-manifest discovery from `.desktop` files (a *real* compatibility win on Linux — parse them
with stdlib rather than adding a dep).

**Cross-phase:** after P1, every phase adds tests and a `CHANGELOG` line; the review question at each gate is
"does the terminal still come back clean?" — that is the feature most likely to be broken by any new
subsystem.

---

## 12. First milestone

Smallest thing that is recognisably a desktop. Scope it to P0 + P1 + a stub app and nothing else.

**Deliver:** from an activated `.venv` (§0), `make run` launches `nhsd` over SSH — straight into the desktop, no
login step — into a screen with:
1. a top panel showing hostname, current time (1 s tick), load average, and free memory;
2. a bottom taskbar showing the open-window list and a launcher key hint;
3. at least two independently openable windows that are draggable, resizable, focusable, minimisable,
   closable, with correct z-order — one can be the trivial "about" app, the other a static file listing of `$HOME`
   via a worker (proves the WM *and* the service boundary);
4. `ctrl-p` opens the palette and can open/close those apps;
5. the 80×24 minimum-size state working in both directions (§4/§7);
6. `q` (with a confirm if windows are open) exits 0, restores the terminal, and the shell is immediately usable.

**Explicitly out of the first milestone:** workspaces, file manager beyond a listing, terminal app, editor,
settings app, user themes, session restore, notifications, external-program strategy. Each has a phase; none
belongs here.

**Milestone acceptance test (run it, don't eyeball it):** scripted `App.run_test()` sequence — mount, open
2 windows, move one, resize one, minimise one, focus the other, close, exit — asserting (a) exactly one active
window at each step, (b) DOM order equals expected z-order, (c) window sizes and positions are valid at the
default test size `(80, 24)` — which is our minimum supported terminal, so the floor is exercised by every
test for free — and that no geometry falls outside bounds after growing to `(100, 30)` and back, (d) at
`size=(79, 23)` only the too-small state exists and `q` still quits cleanly from it, (e) exit code 0 and
terminal state restored, (f) total RSS < ~120 MB after 10 window open/close cycles (catches widget leaks
early, when they're cheap to fix). All six are stdlib `unittest` async cases (§0).

---

## 13. Future expansion — deliberately postponed

Hold these until the architecture is stable (post-P7) and each is justified by a stated need:

- **Real terminal emulator** (full xterm compliance, 24-bit colour passthrough, sixel, OSC 52 clipboard) —
  a project in itself, not a feature. Only the 5a suspend path before then.
- **Tiling layout mode** (auto-arrange windows, splits, ratio adjust) — natural next step *after* free
  floating works, and only then, because tiling changes the geometry model everywhere.
- **Multiple physical monitors** — there is no framebuffer here; would require leaving the terminal model,
  i.e. becoming a different application. Do not design for it.
- **Compositor-like effects** (transparency, blur, drop shadows, animations) — expensive over SSH, invisible
  on many terminals.
- **Plugin system with entry points / third-party apps / app store** — the registry list is the plugin
  system until a real third party exists.
- **Server/client split, multi-session, web front-end** (a `web_driver` exists in Textual — resist; that is a
  remote-access product decision, not an architecture improvement).
- **Notification daemon / DBus integration**, **clipboard manager**, **global search index** (`sqlite3` FTS),
  **package management**, **power management**. **Lock screen is out of scope by decision, not by deferral**:
  `nhsd` does not own authentication (§7), and an in-TUI lock screen would either be theatre (the terminal is
  already readable by anyone with the tty) or drag credential handling into the shell. If it is ever wanted, it
  reopens decision #4 first.
- **Accessibility framework beyond Textual's own**, **i18n of the whole UI** (`gettext` structure can be
  laid down cheaply early, translations later — do the extraction plumbing, not the 12 languages).
- **Theming marketplace, per-app CSS, wallpaper/ASCII-art background** — cosmetic, post-stability.
- **Async I/O library, image library, HTTP client** — see §10: none earned their place yet.

### Anti-goals (never)
Not an X11/Wayland replacement; not a kernel/init/shell/SSH replacement; not a browser-based remote desktop;
not a general-purpose TUI framework or widget library; not a microservice suite. One process, one user,
one terminal, two dependencies, one `.venv`.

---

## 14. Decisions (resolved 2026-10-02)

The six questions from the previous revision are settled. This table is the authority; where a section above
still disagrees with it, the section is the bug.

| # | Question | Decision | Where it lands in this doc |
|---|---|---|---|
| 1 | Name / CLI | **`nhsd`**, primary executable and entry point. Reserve exactly `--help`, `--version`, `--debug`, `--config`. | §2 CLI surface, §11 P0 |
| 1b | Login in P1? | **No.** | §7 scope, §11 P0 |
| 2 | Python environment | **Project-local `.venv`** at `~/projects/nhs_desktop/.venv`, for development *and* runtime. **Supersedes the earlier "System Python + user-local, no venv" decision — that alternative is not retained.** Rationale: *Debian's externally-managed Python environment makes global/user pip installation inappropriate for a project with PyPI dependencies. A project-local venv provides isolation, reproducibility, and clean dependency management without modifying the OS Python environment.* No `--break-system-packages`, no `pip.conf` override, `.venv/` never committed. | §0 Python environment + bootstrap, §2 version control, §10, §11 P0 |
| 3 | Minimum terminal size | **80×24.** Below it, show a dedicated "terminal too small" state rather than letting the UI break. | §4, §7, §11 P0/P1, §12 |
| 4 | Authentication | **`nhsd` does not own it.** Assume an already-authenticated SSH session; P1 starts directly on the desktop. | §7, §13 (lock screen descoped) |
| 5 | Persistence | **JSON for both config and session state.** Config (`~/.config/nhsd`) = preferences; state (`~/.local/state/nhsd`) = transient desktop state; cache (`~/.cache/nhsd`) = disposable. The three stay separate. | §6, §9, §10, §11 P0 |
| 6 | psutil | **Not a mandatory architectural dependency (decided).** During P2, measure what `/proc` + stdlib reliably provide; retain psutil only if it is materially useful enough to justify it. **RESOLVED 2026-10-04: not added** — measured in `docs/psutil-memo.md`; deps stay `textual` + `rich`. | §10 D, §11 P2 gate |

### Consequences derived from these decisions (recorded above — flag any you disagree with)

Carried over from the previous revision, still true:

1. **JSON has no comments.** Mitigated by: the settings app being the primary editor, `_`-prefixed keys being
   ignored by the validator (a legal place for notes), a shallow `indent=2` shape, and a bad file degrading to
   defaults instead of exiting (§6, §11 P0 gate). If comments matter more than the dependency saving, YAML is
   the one reversal worth reopening — it costs a package, not an architecture.
2. **The 80×24 floor and Textual's test default coincide**: `App.run_test(size=(80, 24))`, so every test
   exercises the minimum supported terminal for free, and `size=(79, 23)` covers the too-small path. Keep as a
   permanent regression pair.
3. **Window default/minimum sizes must be defined relative to 80×24**, not a large dev terminal, or the one
   supported floor becomes unusable. Added to §11 P1.

New, from the `.venv` decision:

4. **Declared runtime dependencies go from three to two: `textual`, `rich`.** `platformdirs` was the third, and
   it was only ever a convenience wrapper over `os.environ` + `pathlib`, so §6 now specifies a ~20-line stdlib
   XDG resolver (with the three env-var edge cases its tests must cover). **This is the one consequence you did
   not state, and it is reversible in one line** — if you would rather keep `platformdirs`, say so and §6/§10
   revert; nothing else in the design depends on it. The instruction "keep the stack to Python 3.13+, Textual,
   Rich" plus a bootstrap that installs exactly those two is what pushed me to drop it.
5. **§0's Textual API claims are now unverified for the environment that matters.** They were measured against
   `~/.local`'s textual 8.2.8, and a fresh venv excludes both system and user site-packages — so pip may resolve
   a different version with a different surface. §0 therefore ends with a four-step post-bootstrap checklist,
   and P0's first component is "run it". Do not let a later model treat §0 as gospel before checking it.
6. **`unittest` is now a choice, not a workaround.** The venv makes `pip install pytest` trivial, so §0 says the
   quiet way to lose the stdlib runner is convenience: stay on `unittest` until a concrete architectural reason
   exists, then record that reason.
7. **Adding a dependency lost all mechanical friction, so the discipline becomes documentary.** §10's review rule
   swapped "how would this even install here?" for "which line of `pyproject.toml` does this justify?", and the
   `docs/psutil-memo.md` artifact in P2's gate is what makes a measured verdict real rather than decorative.
   `psutil` remains deferred (§14 #6) — deferral is now about need, not installability.
8. **Version control has rules**, because `.venv` is the first thing a new contributor creates: `.gitignore` is
   P0's first file and must list `.venv/`; committing an environment is never the answer (§2).
9. **`pip install -e .` is acceptable again** — inside the venv. That reintroduces a bare `nhsd` command in dev,
   which is why the Makefile still calls `.venv/bin/python -m nhsd` explicitly: the two must not disagree about
   which interpreter runs.
10. **The zero-install `PYTHONPATH` loop survives only as a clearly-labelled emergency note** (§0), not as a
    supported workflow.

### Confirmed 2026-10-03 (closing the P0/P1 open items)

The user resolved these; they are now authoritative and **not** to be re-litigated by a later phase:

1. **`ctrl+o` stays** as intentional P1 scaffolding for exercising the window manager by hand until the P3
   launcher exists. It must be described as temporary wherever it is documented, and P3 removes it.
   **Superseded in P2 (2026-10-04):** the real apps arrived, so the scaffolding went with them —
   `ctrl+o` is unbound, `PlaceholderBody` lives in `tests/helpers.py` only, and the window manager is now
   exercised through `ctrl+a`/`ctrl+s`/`ctrl+f`/`ctrl+r`. `tests/test_architecture.py`
   (`test_p1_demo_scaffolding_is_gone`) keeps it from creeping back. The rest of P3 (registry, palette,
   `AppSpec`) still stands.
2. **Window geometry defaults accepted**: default 48×12, minimum 32×8 (`wm/geometry.py`
   `DEFAULT_SIZE`/`MINIMUM_SIZE`). Current P1 defaults, not immutable forever; the geometry *system* is not
   to be redesigned around them.
3. **Taskbar click semantics as implemented** — clicking a button focuses the window, restoring it if it was
   minimised; **clicking the already-active window does nothing**. This is *not* a minimise toggle, which
   supersedes the earlier wording in §4.
4. **Maximise stays unbound.** The state machine exists in the model and manager; no key or mouse gesture is
   to be invented for it. §11's "must ensure default/minimum windows work at 80×24" gate is met.
5. **`--config PATH` replaces the user configuration layer and skips system drop-ins** (no merge) — as
   implemented and documented in the README.
6. **Exact pins confirmed**: `textual==8.2.8`, `rich==15.0.0`.
7. **`--debug` means verbose file logging plus the shell debug marker.** No Textual devtools: `textual-dev`
   is not a dependency and 8.2.8 exposes no devtools API on `App`.
8. **`platformdirs` stays out** as a direct dependency (it is present only because Textual requires it
   transitively), so §14 consequence #4 is confirmed rather than reversed.

### Confirmed 2026-10-05 (closing P3's open items)

Answered while building P3; authoritative for P4+ and not to be re-litigated by a later phase:

1. **`DesktopContext.post_exit(message, **params)` is a notification route, not an exit.** The user
   picked that reading on 2026-10-05 when asked, because §3 defines it nowhere else and its shape mirrors
   `App.notify(message, title=…, severity=…)`. The odd name is kept deliberately (renaming it would make
   the §3 sketch and the code disagree). It hands the message to `NotifyService`, which bounds it and
   stores it in history, and lets the shell bridge it to `App.notify` (§5) — it never calls `App.exit`.
2. **`AppSpec` ships no per-app geometry.** §3's `min_size: (20, 6)` literal contradicts §14's confirmed
   32×8 minimum; §14 wins, so the fields are `Optional` and mean "the WM decides" when `None`. No P3 app
   needs a floor below 32×8, so none restates one — `tests/test_registry.py` asserts that, and
   `SpecGeometryTest` proves the override mechanism works for whichever phase does need it.
3. **`AppSpec.workspace` is an `int`** (matching §4's workspace model, not §3's `str`), and is declaration
   only in P3: workspaces and pinning are P7's.
4. **The palette has exactly one provider: `AppCommandProvider`.** Recorded as a P3 consequence rather
   than a user decision, and reversible in one line. Textual's `SystemCommandsProvider` is dropped by
   overriding `App.COMMANDS`, because its entries advertise things P3 does not have: `Theme` (P6 theming)
   and `Keys` (Textual's `HelpPanel`, which this desktop replaced with `widgets/keyhelp.py` in P1). A
   launcher that lists a half-working theme switcher is worse than one that lists the apps. If P6 wants
   its palette entry back it can add the provider there — it will then bring `Quit`, which must be
   reconciled with §7's "logout means exit nhsd" path rather than bypassing it.

---

### Still open

- **`/etc/xdg/nhsd` vs `/etc/nhsd` for the system drop-in.** The spec (and the §6 resolver) gives
  `/etc/xdg/nhsd`. If a Debian package would prefer `/etc/nhsd`, that is a packaging decision needing an
  explicit `XDG_CONFIG_DIRS` — decide in P8, not now.

---

*Document status: the living design document. §11 records what each delivered phase actually built —
P0 (2026-10-02), P1 (2026-10-03), P2 (2026-10-04), P3 (2026-10-05), P4/P5 (2026-10-05) and P6
(2026-10-07) are implemented and gated, so the
"planning only" trailer that used to sit here is no longer true; the phase notes and the §0 addenda are.
The environment facts in §0 were verified read-only on this machine and re-checked inside the project
`.venv` as each phase began: the `EXTERNALLY-MANAGED` marker, `python3-venv`/`python3.13-venv`/
`python3-pip-whl` being installed, `venv`+`ensurepip` importing, the absence of pytest/psutil/watchdog/
pillow/httpx/orjson/tomli-w, `App.run_test`'s default size, the terminfo colour floor, and every Textual
API name cited. Textual claims must still be re-checked against the venv before code depends on them
(§0 checklist), because a version drift is the one way this document silently becomes wrong.*