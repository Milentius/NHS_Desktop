"""Cell attributes for the P10 VT screen model — colour and style as *data*, never rendering.

The architecture's subset table (§11 P10: "SGR (incl. 256-colour and truecolour attrs as data,
not rendering)") draws the line this module honours: an `Attrs` value records what the program
*asked for* — a palette index, an exact RGB triple, a style flag — and nothing here converts a
colour into a name, an approximation, or a byte of output. Rendering, downgrades to the §6
capability tiers, and repaint decisions are P11's; the tier maths even *needs* the raw values this
stores, because "downgrade truecolour to the 8-colour floor" is unsolvable once the model has
already approximated.

Colour is one tagged int per channel (small, hashable, frozen-dataclass friendly):

* ``DEFAULT`` (``-1``) — the terminal's default foreground/background, unset by SGR 39/49/reset;
* ``0..255`` — the xterm 256-colour palette *index*, stored as the number the program sent;
* ``RGB_TAG | 0xRRGGBB`` — a truecolour value (SGR 38;2;r;g;b), the three components re-derivable
  with `rgb_parts`.

The tag puts RGB above bit 24, so the two families cannot collide with each other or with palette
indices, and the whole value stays a single int — the cheapest comparable, storable form the model
has. `palette_rgb` exists so P11/P12 can resolve an index to components without a second table
living in the widget: it is the xterm 256 mapping as *pure data* (generated, not pasted), not a
renderer.

Style bits are one int with the §10 two-dependency stack nowhere in sight: pure stdlib, frozen
`dataclass`, module-level bit constants.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The "terminal default" colour: SGR 39/49 and full reset return a channel to this.
DEFAULT = -1

#: Tag for a truecolour value: colours >= RGB_TAG encode ``0xRRGGBB`` in the low 24 bits.
RGB_TAG = 1 << 24

# Style bit flags (SGR codes that toggle them are in `nhsd.term.parser`'s table).
BOLD = 1 << 0     # SGR 1 / off 21,22 (21 is read as bold-off, xterm's legacy, see subset table)
DIM = 1 << 1      # SGR 2 / off 22
ITALIC = 1 << 2   # SGR 3 / off 23
UNDERLINE = 1 << 3  # SGR 4 / off 24 (21 double-underline is *not* claimed)
BLINK = 1 << 4    # SGR 5 and 6, merged (off 25) — the model stores data, no animation
REVERSE = 1 << 5  # SGR 7 / off 27
INVISIBLE = 1 << 6  # SGR 8 / off 28
STRIKE = 1 << 7   # SGR 9 / off 29

#: Every style bit the model knows, so callers can mask instead of listing.
ALL_STYLES = BOLD | DIM | ITALIC | UNDERLINE | BLINK | REVERSE | INVISIBLE | STRIKE


def rgb(red: int, green: int, blue: int) -> int:
    """Tag a truecolour triple (each 0..255) as a model colour value."""
    return RGB_TAG | (red & 0xFF) << 16 | (green & 0xFF) << 8 | (blue & 0xFF)


def is_rgb(color: int) -> bool:
    return color >= RGB_TAG


def is_palette(color: int) -> bool:
    return 0 <= color <= 255


def rgb_parts(color: int) -> tuple[int, int, int]:
    """The (r, g, b) components of a tagged truecolour value."""
    value = color & 0xFFFFFF
    return (value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF


@dataclass(frozen=True, slots=True)
class Attrs:
    """One cell's rendition: two tagged colours and the style bitfield. Frozen and slotted —
    cells are stored in the screen's fixed grid, so attribute values must be safe to share and
    cheap to compare."""

    fg: int = DEFAULT
    bg: int = DEFAULT
    styles: int = 0

    def with_fg(self, color: int) -> "Attrs":
        return Attrs(color, self.bg, self.styles)

    def with_bg(self, color: int) -> "Attrs":
        return Attrs(self.fg, color, self.styles)

    def with_style(self, flag: int, on: bool) -> "Attrs":
        """Set (`on=True`) or clear one style bit; identical values return `self`, so an
        unchanged pen costs no allocation."""
        styles = (self.styles | flag) if on else (self.styles & ~flag)
        if styles == self.styles:
            return self
        return Attrs(self.fg, self.bg, styles)

    @property
    def bold(self) -> bool:
        return bool(self.styles & BOLD)

    @property
    def reverse(self) -> bool:
        return bool(self.styles & REVERSE)

    @property
    def plain(self) -> bool:
        """The default rendition — what a blank cell without background-colour-erase looks like."""
        return self.fg == DEFAULT and self.bg == DEFAULT and self.styles == 0


RESET = Attrs()  # the canonical default-rendition value, shared by every blank cell

#: What erase/insert operations fill with (background-colour erase, "BCE"): the *pen's*
#: background survives into blanks, the rest of its rendition does not — xterm's behaviour,
#: recorded as the subset table's line.
def blank_attrs(pen: Attrs) -> Attrs:
    """The attributes of a cell produced by erase/insert while the pen looks like `pen`."""
    if pen.bg == DEFAULT:
        return RESET
    return Attrs(DEFAULT, pen.bg, 0)


# -- the xterm 256-colour palette, generated as data (never pasted) --------------------

_BASE16 = (
    0x000000, 0x800000, 0x008000, 0x808000, 0x000080, 0x800080, 0x008080, 0xC0C0C0,
    0x808080, 0xFF0000, 0x00FF00, 0xFFFF00, 0x0000FF, 0xFF00FF, 0x00FFFF, 0xFFFFFF,
)
_CUBE_STEPS = (0, 95, 135, 175, 215, 255)


def palette_rgb(index: int) -> int:
    """The 0xRRGGBB components of a palette *index* under the standard xterm 256 mapping.

    Pure conversion data: the model stores indices untouched; P11's renderer calls this (or a
    theme's own table) when it needs components. Indices 0..15 are the ANSI system colours,
    16..231 the 6x6x6 cube, 232..255 the greyscale ramp.
    """
    if not 0 <= index <= 255:
        raise ValueError(f"palette index out of range: {index}")
    if index < 16:
        return _BASE16[index]
    if index < 232:
        index -= 16
        red, rest = divmod(index, 36)
        green, blue = divmod(rest, 6)
        return _CUBE_STEPS[red] << 16 | _CUBE_STEPS[green] << 8 | _CUBE_STEPS[blue]
    grey = 8 + (index - 232) * 10
    return grey << 16 | grey << 8 | grey


__all__ = [
    "ALL_STYLES",
    "BLINK",
    "BOLD",
    "DEFAULT",
    "DIM",
    "INVISIBLE",
    "ITALIC",
    "REVERSE",
    "RESET",
    "RGB_TAG",
    "STRIKE",
    "UNDERLINE",
    "Attrs",
    "blank_attrs",
    "is_palette",
    "is_rgb",
    "palette_rgb",
    "rgb",
    "rgb_parts",
]
