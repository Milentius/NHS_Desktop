# Foundation — environment baseline, venv, first milestone (Phase P0)

> Verbatim split of `../architecture.md` — the original document, preserved unchanged and
> authoritative. This file copies: the original document header, §0 "Verified environment
> baseline" (including the Python-environment rules and the design-consequence note), the
> §11 "P0" roadmap entry, the §0 "P0 implementation addendum", and §12 "First milestone".
> "§n" references point to numbered sections of the original; see `README.md` for the map.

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

**Design consequence:** Textual gives us ~70% of what a "desktop" needs. The only genuinely novel piece is
the window manager (free-floating, multiple simultaneous windows on one screen). Everything else is assembly.

*Roadmap entry — original §11:*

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

