"""Theme service (§5: services/theme.py — build `Theme`s, apply, degrade by capability).

Three jobs, none of them UI (§2: services construct no widgets):

* **themes as files** (§6): one flat JSON map of semantic colour names per theme. Built-ins ship in
  ``nhsd/themes/``; user themes come from ``~/.config/nhsd/themes/*.json`` (the XDG config dir — a
  user theme in the *project tree* would be §2's forbidden local config copy). A user file wins over
  a built-in of the same name, which is what "ship user themes as files" has to mean to be useful.
* **capability detection** (§7: never trust `$TERM` alone): the tier comes from Rich's own
  ``Console.color_system`` — the same detection `--version` prints — and ``theme.color_system``
  forces it for terminals that lie.
* **the 8-colour downgrade** (§6): every theme carries a full-colour map *and* an ANSI map. On a
  standard/8-colour terminal the service builds the ANSI variant (`Theme(ansi=True)`, values like
  ``ansi_blue``), so the downgrade is an explicit table in the theme file, not Rich guessing the
  nearest hue per cell. This preserves the project's existing 8-colour-safe presentation rather
  than replacing it. Since AI-4 the same split exists for **variables**: a file's `variables` are
  the full-colour tier's CSS variables and its `ansi_variables` are the 8-colour tier's, merged
  over `ANSI_VARIABLES_DARK`/`_LIGHT` on the ansi branch only — because a hex handed to an
  8-colour terminal is a tier lie, and the built-in themes' `border-blurred` is exactly the
  variable that showed what that costs (docs/ai-integration.md §0n).

The semantic role names are deliberately Textual's own field names (`primary`, `surface`, `panel`,
`foreground`, …): the repo's CSS already references them through `$variables` (§6: "UI code
references semantic names through CSS variables, never raw hex"), so a second vocabulary here would
be a second system. Anything Textual has no field for goes through ``variables``.

Malformed files never raise: a bad theme is skipped with a warning, and a requested-but-missing
theme resolves to the default with one (§6: a headless SBC must not be bricked by a stray comma).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

from rich.console import Console

from nhsd.settings import ThemeSettings, is_note_key
from nhsd.util import paths

# `textual.color` and `textual.theme` are imported *inside* the two functions that build theme
# objects (§11 P13): the capability half of this module — `Capability`, `detect_capability`,
# `ThemeService.capability` — is pure data plus Rich, and `python -m nhsd --version` must answer
# the colour-tier question from this one source without importing the framework (the CLI gate
# `test_cli.test_version_does_not_import_textual`, and §14 decision 1's four flags as-is).

#: The theme that must exist for the desktop to paint at all (§6: fallback, never a crash).
DEFAULT_THEME_NAME = "nhsd-night"

#: Subdirectory of the XDG config dir where user themes live (§6 "themes/ discovered by the service").
USER_THEME_DIR_NAME = "themes"

#: Roles accepted in the `colors` and `ansi` maps. `dark`, `variables` and `ansi_variables`
#: are separate fields (AI-4 added the last; see `ThemeDefinition`).
COLOR_ROLES: tuple[str, ...] = (
    "primary",
    "secondary",
    "accent",
    "success",
    "warning",
    "error",
    "foreground",
    "background",
    "surface",
    "panel",
    "boost",
)

#: Bare ANSI names a theme file may write instead of Textual's ``ansi_*`` spellings (§6 downgrade).
ANSI_ALIASES: frozenset[str] = frozenset(
    {"default", "black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"}
    | {f"bright_{name}" for name in ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")}
)

#: Values an `ansi_variables` entry may legally hold that are NOT colours: Textual reads some
#: variables as a style (`input-cursor-text-style`), and the floor tables above already ship
#: `none` and `reverse`. Anything outside this set and `ANSI_ALIASES` is ignored with a warning.
ANSI_STYLE_KEYWORDS: frozenset[str] = frozenset(
    {"none", "reverse", "bold", "dim", "italic", "underline", "strike", "blink"}
)

#: The downgrade table itself: what each role becomes when the theme file says nothing (`ansi_default`
#: hands the cell back to the terminal's own colours, which is the honest 8-colour answer).
ANSI_FALLBACK: dict[str, str] = {
    "primary": "blue",
    "secondary": "cyan",
    "accent": "green",
    "success": "green",
    "warning": "yellow",
    "error": "red",
    "foreground": "default",
    "background": "default",
    "surface": "default",
    "panel": "default",
    "boost": "default",
}

#: ANSI themes must also answer the variables Textual's own stylesheets reference in ansi mode —
#: the same set `BUILTIN_THEMES["ansi-dark"]`/`["ansi-light"]` carry (measured: a `Theme(ansi=True)`
#: without them fails CSS resolution). A theme file's own `variables` override these, and its own
#: `ansi_variables` override those (AI-4 — see `theme_for`).
#:
#: AI-4 (2026-12-30): `border-blurred` is **`ansi_bright_black`** (colour 8) in both tables, not
#: the invisible end of the palette it was. It used to be `ansi_black` on the dark ground and
#: `ansi_white` on the light one — measured on the live dock, that is what made every unfocused
#: `TextArea`/scroll frame ("the text and borders turn black", the owner's words) go to colour 0
#: on a `#1e1e1e` surface. Colour 8 is the one ANSI slot that reads as grey on BOTH grounds and
#: stays distinct from the focused frame (`$border` is `ansi_magenta`/`ansi_blue`, `$primary` is
#: `ansi_blue`), which is what §14's "colour is never the only cue" needs the focus change to be:
#: legible, and never the only signal (the frame, its `border_title` words and the `:focus` rule
#: all still carry the state). These tables stay the FLOOR for themes that say nothing, so a
#: third-party theme cannot resurrect the black frame by silence.
ANSI_VARIABLES_DARK: dict[str, str] = {
    "ansi-background": "ansi_black",
    "ansi-foreground": "ansi_white",
    "border-blurred": "ansi_bright_black",
    "block-cursor-foreground": "ansi_black",
    "block-cursor-background": "ansi_white",
    "input-cursor-background": "ansi_black",
    "input-cursor-foreground": "ansi_bright_white",
    "input-cursor-text-style": "none",
    "input-selection-background": "ansi_bright_blue",
    "input-selection-foreground": "ansi_black",
    "screen-selection-background": "ansi_bright_blue",
    "screen-selection-foreground": "ansi_black",
}
ANSI_VARIABLES_LIGHT: dict[str, str] = {
    "ansi-background": "ansi_white",
    "ansi-foreground": "ansi_black",
    "border": "ansi_blue",
    "border-blurred": "ansi_bright_black",
    "block-cursor-foreground": "ansi_bright_white",
    "block-cursor-background": "ansi_blue",
    "input-cursor-background": "ansi_bright_white",
    "input-cursor-foreground": "ansi_black",
    "input-cursor-text-style": "reverse",
    "input-selection-background": "ansi_cyan",
    "input-selection-foreground": "ansi_white",
    "scrollbar": "ansi_bright_blue",
    "scrollbar-hover": "ansi_blue",
    "scrollbar-active": "ansi_blue",
    "scrollbar-background": "ansi_white",
    "scrollbar-corner-color": "ansi_default",
    "scrollbar-background-hover": "ansi_white",
    "scrollbar-background-active": "ansi_white",
    "block-hover-background": "ansi_white",
    "screen-selection-background": "ansi_cyan",
    "screen-selection-foreground": "ansi_bright_white",
}


class Capability(str, Enum):
    """What the terminal can actually be shown, from coarsest to richest."""

    NONE = "none"
    STANDARD = "standard"
    EIGHT_BIT = "eight_bit"
    TRUECOLOR = "truecolor"

    def __lt__(self, other: "Capability") -> bool:  # type: ignore[override]
        order = [Capability.NONE, Capability.STANDARD, Capability.EIGHT_BIT, Capability.TRUECOLOR]
        return order.index(self) < order.index(other)

    @property
    def wants_ansi(self) -> bool:
        """True below 256 colours: the RGB map is a lie there, the ANSI map is not (§6)."""
        return self is Capability.NONE or self is Capability.STANDARD


def _capability_from_rich(name: Optional[str]) -> Capability:
    return {
        "truecolor": Capability.TRUECOLOR,
        "256": Capability.EIGHT_BIT,
        "standard": Capability.STANDARD,
        "windows": Capability.STANDARD,
    }.get(str(name), Capability.STANDARD)  # unknown and None both degrade to the safe floor


def detect_capability(env: Optional[dict[str, str]] = None) -> Capability:
    """Ask Rich (§7: read TERM *and* COLORTERM, and the detection they imply, never TERM's name).

    `env` is a parameter rather than a monkeypatch because the answer must be testable for every
    terminal without anyone editing their own process environment.
    """
    environ = env if env is not None else os.environ
    try:
        system = Console(force_terminal=True, _environ=dict(environ)).color_system
    except Exception:  # pragma: no cover - detection itself must never take down the desktop
        return Capability.STANDARD
    return _capability_from_rich(system)


def normalise_ansi(value: str) -> Optional[str]:
    """``blue`` / ``bright_cyan`` / ``ansi_blue`` all mean the same colour; return the ANSI name.

    None when the string is not an ANSI colour at all — a caller turns that into a warning, not an
    exception (§9: file contents are untrusted input).
    """
    text = value.strip().lower()
    if text.startswith("ansi_"):
        return text if text[len("ansi_") :] in ANSI_ALIASES else None
    return f"ansi_{text}" if text in ANSI_ALIASES else None


@dataclass(frozen=True)
class ThemeDefinition:
    """One parsed theme file. Pure data: the `Theme` it becomes depends on the terminal (§6)."""

    name: str
    path: Optional[Path] = None
    dark: bool = True
    colors: dict[str, str] = field(default_factory=dict)
    ansi_map: dict[str, str] = field(default_factory=dict)
    variables: dict[str, str] = field(default_factory=dict)
    #: AI-4: the ANSI-tier half of `variables` — CSS variables a theme wants BELOW 256 colours,
    #: written in ANSI names. Merged over `ANSI_VARIABLES_DARK`/`_LIGHT` on the ansi branch only,
    #: AFTER `variables`, so a full-colour hex can never be handed to an 8-colour terminal.
    ansi_variables: dict[str, str] = field(default_factory=dict)

    def missing_primary(self) -> bool:
        return "primary" not in self.colors and "primary" not in self.ansi_map

    def theme_for(self, capability: Capability) -> "Theme":
        """Build the Textual theme for one capability tier — the downgrade happens here, once."""
        from textual.theme import Theme  # §11 P13: lazy, so `--version` can import this module

        if capability.wants_ansi:
            colors = dict(ANSI_FALLBACK)
            colors.update(self.ansi_map)
            kwargs = {role: normalise_ansi(colors[role]) for role in COLOR_ROLES if role in colors}
            variables = dict(ANSI_VARIABLES_LIGHT if not self.dark else ANSI_VARIABLES_DARK)
            # The file's own `variables` win: the table here is the floor, not a straitjacket.
            variables.update(self.variables)
            # AI-4: `ansi_variables` is the same promise for the tier below 256 colours, and it
            # wins last — a file's `variables` may hold a truecolour hex that would be a tier lie
            # here (§6: "a truecolour-only palette will look broken"). Values are normalised to
            # Textual's `ansi_*` spelling; a non-colour style keyword (`none`, `reverse`) passes
            # through as written.
            for key, value in self.ansi_variables.items():
                variables[key] = normalise_ansi(value) or value.strip().lower()
            return Theme(
                name=self.name,
                dark=self.dark,
                ansi=True,
                variables=variables,
                **{role: value for role, value in kwargs.items() if value is not None},
            )
        return Theme(
            name=self.name,
            dark=self.dark,
            ansi=False,
            variables=dict(self.variables),
            **{role: self.colors[role] for role in COLOR_ROLES if role in self.colors},
        )


class ThemeService:
    """Discovers theme files, answers capability questions, and builds `textual.theme.Theme`s.

    The service never touches `App`: registration and `app.theme = name` stay with the shell (§1).
    """

    def __init__(
        self,
        settings: Optional[ThemeSettings] = None,
        *,
        env: Optional[dict[str, str]] = None,
        theme_dirs: Optional[list[Path]] = None,
    ) -> None:
        self._settings = settings or ThemeSettings()
        self._env = env
        self._theme_dirs = (
            list(theme_dirs) if theme_dirs is not None else [builtin_themes_dir(), user_themes_dir()]
        )
        self._definitions: Optional[dict[str, ThemeDefinition]] = None
        self._warnings: list[str] = []

    # -- capability ------------------------------------------------------------------

    @property
    def capability(self) -> Capability:
        """The configured override if one is valid, else the detection (§7: never trust TERM)."""
        forced = self._settings.color_system
        if forced and forced != "auto":
            try:
                return Capability(forced)
            except ValueError:  # pragma: no cover - the validator resets this first
                self._warnings.append(f"theme.color_system {forced!r} is not a tier; using auto")
        return detect_capability(self._env)

    @property
    def color_system_override(self) -> str:
        """The configured tier forcing, or `""` when the detection answers (§11 P13: the about
        panel names which of the two is the source of the displayed tier — read-only presentation
        of a field that already decides `capability`, no new state)."""
        forced = self._settings.color_system
        return "" if not forced or forced == "auto" else forced

    @property
    def warnings(self) -> list[str]:
        """Problems found in theme files, newest last. The shell reports them; nothing raises (§6)."""
        self.discover()
        return list(self._warnings)

    def drain_warnings(self) -> list[str]:
        """Take the accumulated warnings out of the service — report once, not on every repaint."""
        drained = list(self._warnings)
        self._warnings = []
        return drained

    # -- discovery -------------------------------------------------------------------

    def discover(self, *, refresh: bool = False) -> dict[str, ThemeDefinition]:
        """Read every theme file once. Later directories win, so user themes override built-ins.

        A file that is unparseable, not an object, missing a name or carrying an unparseable colour
        is *skipped with a warning* (§6: "never fail on a bad file" applies to themes too).
        """
        if self._definitions is not None and not refresh:
            return dict(self._definitions)
        found: dict[str, ThemeDefinition] = {}
        self._warnings = []
        for directory in self._theme_dirs:
            try:
                candidates = sorted(directory.glob("*.json"))
            except OSError:  # pragma: no cover - an unreadable config dir is merely empty
                candidates = []
            for file_path in candidates:
                definition = self._read_theme_file(file_path)
                if definition is None:
                    continue
                found[definition.name] = definition  # last writer wins: user over builtin
        self._definitions = found
        return dict(found)

    def _read_theme_file(self, path: Path) -> Optional[ThemeDefinition]:
        try:
            raw = path.read_bytes()
        except OSError as error:
            self._warnings.append(f"{path}: cannot read ({error.strerror})")
            return None
        if len(raw) > 64 * 1024:
            self._warnings.append(f"{path}: too large for a theme file — ignored")
            return None
        try:
            document = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            self._warnings.append(f"{path}: invalid theme file ({getattr(error, 'msg', error)}) — ignored")
            return None
        if not isinstance(document, dict):
            self._warnings.append(f"{path}: expected a JSON object — ignored")
            return None
        return self._from_document(path, document)

    def _from_document(self, path: Path, document: dict) -> Optional[ThemeDefinition]:
        name = document.get("name")
        if not isinstance(name, str) or not name.strip():
            self._warnings.append(f"{path}: theme file has no usable name — ignored")
            return None
        name = name.strip()
        colors = _role_map(document.get("colors"), "colors", path, self._warnings)
        ansi_map = _role_map(document.get("ansi"), "ansi", path, self._warnings)
        variables = document.get("variables")
        variables = variables if isinstance(variables, dict) else {}
        ansi_variables = _ansi_variable_map(
            document.get("ansi_variables"), path, self._warnings
        )
        definition = ThemeDefinition(
            name=name,
            path=path,
            dark=bool(document.get("dark", True)),
            colors=colors,
            ansi_map=ansi_map,
            variables={key: str(value) for key, value in variables.items()},
            ansi_variables=ansi_variables,
        )
        problems = validate_definition(definition)
        if problems:
            for problem in problems:
                self._warnings.append(f"{path}: {problem} — ignored")
            return None
        return definition

    # -- the shell's questions ---------------------------------------------------------

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self.discover()))

    def get(self, name: str) -> Optional[ThemeDefinition]:
        return self.discover().get(name)

    def resolve(self, name: str) -> tuple[Optional[ThemeDefinition], list[str]]:
        """The definition for a requested theme, or the default with a warning. Never raises (§6)."""
        warnings: list[str] = []
        definitions = self.discover()
        definition = definitions.get(name)
        if definition is not None:
            return definition, warnings
        warnings.append(f"theme {name!r} was not found — using {DEFAULT_THEME_NAME}")
        definition = definitions.get(DEFAULT_THEME_NAME)
        if definition is not None:
            return definition, warnings
        warnings.append("the default theme is missing too — keeping the current theme")
        return None, warnings

    def build_all(self) -> dict[str, Theme]:
        """Every discovered theme as a `textual.theme.Theme` for the current capability (§6).

        A definition that still fails to build (a colour Textual cannot parse) is dropped with a
        warning — one bad file must never take down the desktop.
        """
        capability = self.capability
        built: dict[str, Theme] = {}
        for name, definition in self.discover().items():
            try:
                built[name] = definition.theme_for(capability)
            except Exception as error:  # noqa: BLE001 - a theme build is data, not a crash
                self._warnings.append(f"{definition.path or name}: cannot build ({error}) — skipped")
        return built


def validate_definition(definition: ThemeDefinition) -> list[str]:
    """Everything a theme file must not be wrong about (§9: untrusted input checked once)."""
    from textual.color import Color  # §11 P13: lazy — see the import note at the top of the file

    problems: list[str] = []
    if definition.missing_primary():
        problems.append("no primary colour")
    for role, value in definition.colors.items():
        try:
            Color.parse(value)
        except Exception:
            problems.append(f"colours.{role} {value!r} is not a colour")
    for role, value in definition.ansi_map.items():
        if normalise_ansi(value) is None:
            problems.append(f"ansi.{role} {value!r} is not an ANSI colour name")
    return problems


def _role_map(raw: object, field_name: str, path: Path, warnings: list[str]) -> dict[str, str]:
    """The `colors`/`ansi` block as {role: string}, with unknown roles ignored (§6 shallow files)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        warnings.append(f"{path}: {field_name} must be an object — ignored")
        return {}
    values: dict[str, str] = {}
    for role, value in raw.items():
        if is_note_key(str(role)):
            continue
        if role not in COLOR_ROLES:
            warnings.append(f"{path}: {field_name}.{role} is not a known role — ignored")
            continue
        if not isinstance(value, str):
            warnings.append(f"{path}: {field_name}.{role} must be a string — ignored")
            continue
        values[role] = value
    return values


def _ansi_variable_map(raw: object, path: Path, warnings: list[str]) -> dict[str, str]:
    """The `ansi_variables` block (AI-4) as {variable: value}, one bad entry at a time.

    The same posture as `_role_map` and the rest of this module's file reading: untrusted input
    is checked once, a problem costs a warning and that ONE entry, never the theme and never the
    desktop (§6's never-brick-the-only-UI rule). Variable NAMES are open-ended — Textual's own
    stylesheet references more than colours — so only the VALUES are judged: an ANSI colour name
    (bare or `ansi_`-prefixed) or a style keyword from `ANSI_STYLE_KEYWORDS`. A hex is refused
    here on purpose: it is a tier lie below 256 colours, and the file has `variables` for that.
    """
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        warnings.append(f"{path}: ansi_variables must be an object — ignored")
        return {}
    values: dict[str, str] = {}
    for key, value in raw.items():
        if is_note_key(str(key)):
            continue
        if not isinstance(value, str):
            warnings.append(f"{path}: ansi_variables.{key} must be a string — ignored")
            continue
        if normalise_ansi(value) is not None or value.strip().lower() in ANSI_STYLE_KEYWORDS:
            values[str(key)] = value
        else:
            warnings.append(
                f"{path}: ansi_variables.{key} {value!r} is not an ANSI colour name — ignored"
            )
    return values


def builtin_themes_dir() -> Path:
    """The packaged theme files (§6). A real directory of JSON, not Python objects."""
    return Path(__file__).resolve().parent.parent / "themes"


def user_themes_dir() -> Path:
    """Where users drop their own themes (§6: inside the config dir, which is *theirs*)."""
    return paths.user_config_dir() / USER_THEME_DIR_NAME


__all__ = [
    "ANSI_ALIASES",
    "ANSI_FALLBACK",
    "ANSI_STYLE_KEYWORDS",
    "ANSI_VARIABLES_DARK",
    "ANSI_VARIABLES_LIGHT",
    "COLOR_ROLES",
    "Capability",
    "DEFAULT_THEME_NAME",
    "ThemeDefinition",
    "ThemeService",
    "builtin_themes_dir",
    "detect_capability",
    "normalise_ansi",
    "user_themes_dir",
    "validate_definition",
]
