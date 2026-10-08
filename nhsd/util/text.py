"""Text fitting for fixed-width terminal surfaces.

Over SSH the panel must never wrap: a wrapped status line shifts every window below it (§8).
"""

from __future__ import annotations

# Control characters are stripped before display (§9: a filename or pasted blob must not emit
# terminal escapes into the user's session).
from unicodedata import category


def strip_control(text: str) -> str:
    """Drop C0/C1 controls and other non-printing characters."""
    return "".join(char for char in text if category(char)[0] != "C")


def fit(text: str, width: int) -> str:
    """Truncate to ``width`` characters, marking the cut.

    Counting characters rather than display cells is adequate for the P0 status line; East Asian
    width handling belongs with the window manager's geometry work (P1).
    """
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    return text[: max(0, width - 1)] + "…"


def human_bytes(count: float | None) -> str:
    """Short fixed-width size, for the panel and file listings (§2: human bytes).

    Binary units, because this machine reports memory and disk in them, and one decimal above a
    kilobyte keeps the column narrow enough to fit an 80-cell panel line without wrapping.
    """
    if count is None or count < 0:
        return "?"
    value = float(count)
    for unit in ("B", "K", "M", "G", "T", "P"):
        if value < 1024 or unit == "P":
            return f"{int(value)}B" if unit == "B" else f"{value:.1f}{unit}"
        value /= 1024
    return "?"  # pragma: no cover - the loop always returns


def safe_name(name: str) -> str:
    """Make a filesystem name safe to render in a terminal (§9: filenames are untrusted input).

    ``os.scandir`` decodes bytes with surrogateescape, so a name that is not valid UTF-8 arrives with
    lone surrogates that would explode on write or on Rich markup. Those become ``?``; control
    characters and the C1 range are dropped so no filename can emit an escape sequence into the
    user's own terminal.
    """
    repaired = name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    return strip_control(repaired)
