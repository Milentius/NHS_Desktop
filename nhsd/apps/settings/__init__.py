"""The Control Panel (§11 P6's Settings app, redesigned): one authoritative settings surface.

The registry id stays `settings` — the `ctrl+g` key, session files, the palette and the Start
menu all name that id, and §6 forbids a second settings system alongside the one the schema
defines. What changed is the screen: a category rail (General, Appearance, Desktop, Files,
Search, Editor, IDE, System, AI) instead of one continuous list, driven by the same machinery —
`settings.Config`'s dataclasses are still the row list (sliced per `categories.py`),
`settings.validate()` is still the validator, and `ConfigService.save()` is still the only
writer. Every field the old list showed is still shown, reachable, validated and persisted.

The window declares its own geometry the way the IDE's does: a rail plus grouped panes cannot
be read inside the WM's 48×12 default, so the parts name `(64, 18)` with a `(40, 12)` floor,
and the WM's clamp keeps both honest on smaller terminals (`tests/test_registry.py`'s geometry
audit; §7's "no hard-coded terminal size" — nothing here measures the screen).

`theme.name` is special-cased into a *picker* over the discovered theme files — built-ins plus
`~/.config/nhsd/themes`, rescanned when the panel opens — because the theme list is data on
disk, not a constant in the schema (§6), and the capability override is a desktop-tier question;
editor and IDE colours are separate sections that only their own windows ever read.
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
    default_size=(64, 18),  # rail (17) + pane, with room for a heading, the group headers and
    min_size=(40, 12),      # the longest rows together — the WM clamps both on a smaller box
    key="",  # C2 ruling R1: `ctrl+g` freed — the panel is its own app; the palette (C3) is the door
)

__all__ = ["SPEC", "TITLE", "SettingsView", "create"]
