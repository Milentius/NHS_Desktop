"""Dashboard app — the composed metric tiles (§11 P19).

The decision §11 P19 left to this phase — standalone app versus a mode of
`apps/system` — lands on **standalone**, for three architecture-named reasons:

* §2 counts files per app package and §3 makes the `AppSpec` the whole contract
  with the desktop; a "mode" would live *inside* the System app's view and make
  one window hold two UIs, while the registry, the taskbar and session restore
  (P7) all address windows by app id — a mode has no id to persist.
* The acceptance gate pins `apps/system`'s P2 tests as the refactor guard:
  they must pass **unmodified**. A System-app mode edits the very view those
  tests pin; the extraction into `widgets/metric.py` keeps them honest instead.
* The phase exists to prove the widget idea by *composition*: a second
  application that builds its whole UI from the shared widgets is the proof.
  A mode inside the first consumer would not have composed anything.

One app = one subpackage (§2): the identity here, the window in `view.py` —
two of the allowed three files. No key chord is invented for it (§14: the
palette is the door, the `packages` precedent); it opens from `ctrl+p` as
"Dashboard" and re-opening focuses the existing window (singleton, §3).

Data policy (§11 P19): every tile reads `SystemService`'s cached snapshot, and
the only update input is the service's existing `system_changed` signal — no
new polling, no new subprocess, no new service, no new interval. The desktop's
sampling cadence does not change because this window is open.
"""

from nhsd.apps import AppSpec
from nhsd.apps.dashboard.view import TILES, DashboardView

TITLE = DashboardView.window_title


def create(desktop) -> DashboardView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    The view gets the desktop's *own* `SystemService`, the identical hand the
    System app receives — one service, one snapshot, one signal, two consumers.
    """
    return DashboardView(desktop.system)


SPEC = AppSpec(
    id="dashboard",
    title=TITLE,
    category="system",
    glyphs=("d", "▦"),
    factory=create,
    key="",  # C1: no chord — §11 P19 deliberately added none; the palette and Start menu are its doors
)

__all__ = ["SPEC", "TILES", "TITLE", "DashboardView", "create"]
