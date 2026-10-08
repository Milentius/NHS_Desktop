# Window / panel architecture — window manager (Phase P1)

> Verbatim split of `../architecture.md` — the original document, preserved unchanged and
> authoritative. This file copies: §4 "Window / panel architecture", the §11 "P1" roadmap
> entry, and the §0 "P1 implementation addendum". The §11 "P7" entry and the §0 "P7
> implementation addendum" (see `07-lifecycle-workspaces-session-terminal.md`) delivered
> the workspaces and focus amendments recorded inside §4.
> "§n" references point to numbered sections of the original; see `README.md` for the map.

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

*Roadmap entry — original §11:*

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

