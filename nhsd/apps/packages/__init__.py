"""Packages app — the Debian package viewer (§11 P17).

One app = one subpackage (§2): the identity here, the window in `view.py` — two of the allowed three
files, because every command, every parse and every bound lives in `services/apt.py`, where the
architecture test says it belongs and where the fixtures can be read without a screen.

The safety model is the app's whole shape, and it says so on screen: package information is
*displayed*, and install/upgrade/remove are *composed* — argv built by the service, confirmed by a
dialog that names the package and the verb (P8's rule for power actions), attempted at the privilege
this desktop already has and never beyond it. On Debian an unprivileged `apt` cannot take the dpkg
lock, so the attempt answers a refusal and the app prints the exact `sudo apt …` command for the user
to run themselves (§9: nhsd never elevates, never prompts for a password, never runs a shell).

Nothing here is a package-management daemon, an upgrade scheduler or an app store: those are §17's
recorded non-goals, and §7's one-program-at-a-time discipline stays un-bent because there is no
long-running apt job to bend it.
"""

from nhsd.apps import AppSpec
from nhsd.apps.packages.view import PackagesView, build_service

TITLE = PackagesView.window_title


def create(desktop) -> PackagesView:
    """Build the view from the desktop context (§3: the only thing an app receives).

    The service is handed the desktop's *own* `LauncherService`: there is no second subprocess door
    in this application, and `tests/test_architecture.py` keeps `launcher.py` the only place argv
    becomes a child.
    """
    return PackagesView(build_service(desktop), desktop=desktop)


SPEC = AppSpec(
    id="packages",
    title=TITLE,
    category="system",
    glyphs=("p", "▦"),
    factory=create,
    key="",  # C1: no chord — the palette is its door (§3's two places; P17's read-mostly view)
)

__all__ = ["SPEC", "TITLE", "PackagesView", "build_service", "create"]
