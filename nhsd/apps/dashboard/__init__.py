"""Task manager app — `apps/dashboard`, repurposed by owner ruling 2027-01-01 (chunk TASKMAN-1).

The identity is deliberately unchanged where the plumbing lives, because the owner ruled the rename
**cosmetic**: the package directory, `id="dashboard"` (the session file and the `window.sizes` map both
key on it — `services/session.py` writes `WindowRecord.app_id`, `wm/manager.py::_size_from_config`
reads the id), the two glyphs, `category="system"` (the Start menu's System bucket) and
`tests/test_dashboard.py`'s filename all stay exactly as P19 shipped them. What changed is the window's
own title: `Dashboard` → **Task Manager**, which is the only one of §3's two places that carries a
display name, so the palette row and the Start-menu row follow it automatically (both derive their
label from `AppSpec.title` — `registry.palette_label`, `widgets/startmenu.py::group_apps` — verified,
not assumed, in `tests/test_dashboard.py`).

What the window is now: one row per open app window, joined through `WindowRecord.app_id` to the
registry for identity, over the machine-stats strip P19 built. §11 P19's decision that this is a
*standalone app* rather than a mode of `apps/system` still holds for the same three reasons it was
made (the session file persists windows by app id, the gate pinned the System app's tests unmodified,
and composition is the point); only the content changed.

Data policy, both halves event-driven and neither polled:

* the strip reads the desktop's *existing* `SystemService` snapshot through the existing
  `system_changed` signal — `nhsd.services.system` is still the ONLY service this package imports, and
  `tests/test_architecture.py::test_dashboard_is_a_bounded_app_that_uses_the_existing_service_only`
  keeps that true;
* the rows read the window manager through its existing `windows_changed` broadcast (§4's one signal).

No new interval, timer, worker, thread, subprocess or service arrives with this repurpose, and the
window list adds no second source of truth: the manager's records are the authority and this view only
renders them. No key chord is invented for the app itself (§14: the palette is its door); the keys
inside the window are app-local and documented in `view.py`.
"""

from nhsd.apps import AppSpec
from nhsd.apps.dashboard.view import STRIP, DashboardView

TITLE = DashboardView.window_title


def create(desktop) -> DashboardView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    The view gets the desktop's *own* `SystemService` — the identical hand the System app receives, one
    service, one snapshot, one signal, two consumers — and the context itself, because the window list
    reads `context.wm` and a cross-workspace focus goes back out through `context.open_app`, the same
    §3 singleton door the palette uses. Nothing here reaches for the shell any other way.
    """
    return DashboardView(desktop.system, desktop=desktop)


SPEC = AppSpec(
    id="dashboard",
    title=TITLE,
    category="system",
    glyphs=("d", "▦"),
    factory=create,
    key="",  # C1: no chord — §11 P19 deliberately added none; the palette and Start menu are its doors
)

__all__ = ["SPEC", "STRIP", "TITLE", "DashboardView", "create"]
