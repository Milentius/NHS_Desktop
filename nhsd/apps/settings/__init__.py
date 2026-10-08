"""Settings app (§11 P6): the primary editor for `config.json` (§6's decision made real).

The window is built from the config schema itself — `settings.Config`'s dataclasses are the row
list, `settings.validate()` is the validator, and `ConfigService.save()` is the only writer — so
this app exposes the settings that exist rather than inventing a second system next to the one §6
defines. The apply-later honesty (live / new window / new launch / restart, with reasons) is
documented in `view.py`.

`theme.name` rows are special-cased into a cycle over the *discovered* theme files, because the
theme list is the one set of values that is data on disk, not a constant in the schema (§6).
"""

from nhsd.apps import AppSpec
from nhsd.apps.settings.view import SettingsView

TITLE = SettingsView.window_title


def create(desktop) -> SettingsView:
    """Build the view from the desktop context (§3: the only thing an app receives)."""
    return SettingsView(desktop)


SPEC = AppSpec(
    id="settings",
    title=TITLE,
    category="system",
    glyphs=("w", "⚙"),
    factory=create,
)

__all__ = ["SPEC", "TITLE", "SettingsView", "create"]
