"""Desktop applications (§1 layer 2, §3).

Each app is one subpackage of at most three files: `__init__.py` (its identity, as an `AppSpec`) and
`view.py` (the widget that fills a window). No app imports another app (§2 rule, enforced by
`tests/test_architecture.py`); the registry is the one module allowed to know them all.

`AppSpec` lives here rather than in `apps/registry.py` because the registry imports every app package to
build its list, and every app package needs the dataclass to declare itself — putting the type on either
side of that arrow is a circular import. It is pure declarative data, so the package root is the only
place it can sit without a cycle.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Optional

if TYPE_CHECKING:  # pragma: no cover - typing only, keeps the app layer import-light
    from textual.widget import Widget

    from nhsd.shell.context import DesktopContext


@dataclass(frozen=True)
class AppSpec:
    """An application's whole contract with the desktop (§3).

    Frozen because it is *declaration*, not state: one instance is shared by the palette, the keyboard
    bindings and `DesktopContext.open_app`, and none of them may edit it.

    The two geometry fields are ``None`` for "the window manager decides", which keeps the sizes §14
    confirmed in P1 (48x12 / 32x8) in one place (`wm/geometry.py`) instead of restating them per app.
    """

    id: str  # stable, used in session files (§3)
    title: str
    category: str  # "system", "tools", ...
    glyphs: tuple[str, str]  # (collapsed, expanded) palette icon
    factory: Callable[["DesktopContext"], "Widget"]
    default_size: Optional[tuple[int, int]] = None  # cols, rows; None = WM decides
    min_size: Optional[tuple[int, int]] = None  # None = wm.geometry.MINIMUM_SIZE
    singleton: bool = True  # re-opening focuses the existing window instead of stacking a second
    workspace: Optional[int] = None  # pin to a workspace; consumed by P7 (§4 models workspaces as ints)
    # §11 P14: can this app's window take a *file path* ("Open with…", **enter** on a file)?
    # Declared by the app's own SPEC line — the list of openers is registry data, §3's single
    # source, so the Files app never names an application and P16 can extend the same list
    # with discovered entries. Delivery rides `DesktopContext.open_app(id, path=…)`: the
    # window's body is asked to answer a generic `request_path()`, the same duck-hook family
    # as `save_state`/`close_requested` (§3) — an app that declares itself an opener but
    # answers no such hook gets a visible notification, never a silent drop (§6).
    accepts_path: bool = False
    # C1 (keybind rethink, 2026-12-08): the app's global open chord, the app's half of §3's
    # two places for keys and the palette. `""` means no chord — the palette (and the Start
    # menu) is the door. C2 ruling R1 made this the normal state: every spec is empty except
    # `terminal`'s `ctrl+t`, and the desktop's launch path is the palette (expanded in C3).
    # The desktop's own half is the matching `open_app('<id>')` rail in `shell/actions.py`;
    # `tests/test_registry.py` pins that the two places say the same id at the same key, and
    # `shell/workspace.py` generates the visible bindings from this field. Defaulted empty so
    # a spec carries a chord only when it declares one deliberately.
    key: str = ""
