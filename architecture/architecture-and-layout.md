# Overall architecture and directory layout

> Verbatim split of `../architecture.md` — the original document, preserved unchanged AS OF THE
> 2026-10-07 ORIGINAL and authoritative for intent; later rulings and current-state corrections
> live in the map table in `architecture/README.md`. This file copies: §1 "Overall architecture"
> and §2 "Directory structure"
> (including the CLI surface and version-control rules). Cross-phase authoritative rules —
> do not move or summarize them.
> "§n" references point to numbered sections of the original; see `README.md` for the map.
> Single recorded amendments: 2026-12-02 (b5781d6) — the §2 `taskbar.py` tree comment updated to the shipped affordance list; 2026-12-06 — the §2 `widgets/` block gains `menubar.py`, the editor menu bar's shared widget (the `ai_region.py` seat; the future IDE port re-uses the same class). The original wording stands in `../architecture.md` §2.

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
      panel.py              # top status strip: identity, hint line, session door (2026-12-03)
      taskbar.py            # bottom strip: start, window list, tray, workspace switcher, clock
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
      menubar.py            # 2026-12-06: the editor menu bar — one-row File/Edit/View/AI strip,
                            #   overlay dismissal sheets, `f12` door; every entry routes to the host
                            #   view's existing `action_*` (it owns no action, service, or timer).
                            #   Shared (`apps/editor` stays at 3 files); the future IDE port re-uses
                            #   the same class, exactly as `ai_region.py` does (both absent from the
                            #   original §2 tree — files arrive when a phase needs them, §2's rule).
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

