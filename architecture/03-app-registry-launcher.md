# Application architecture, registry, launcher (Phase P3)

> Verbatim split of `../architecture.md` — the original document, preserved unchanged and
> authoritative. This file copies: §3 "Application architecture", the §11 "P3" roadmap
> entry, and the §0 "P3 implementation addendum".
> "§n" references point to numbered sections of the original; see `README.md` for the map.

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

*Roadmap entry — original §11:*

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

