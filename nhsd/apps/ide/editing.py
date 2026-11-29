"""The IDE's own editing toolkit — languages, the text-area face, and the search helpers.

Post-P23 enhancement (the "make it an IDE" pass): everything this window needs that is not
layout or decision-making lives here, so `view.py` stays the story of buffers, and the file
count stays at the §2 three. The pieces:

* **The language door.** Textual's `TextArea` highlights through *tree-sitter*, not through
  Rich/Pygments: the `language` reactive hands a name to Textual's own loader, which looks for
  a `tree_sitter_<name>` wheel in the environment and paints with a bundled `.scm` highlight
  query. Textual 8.2.8 ships the `syntax` extra — `textual[syntax]`, declared as this
  project's optional `syntax` extra, never a runtime dependency (§10: the two-package stack
  stands) — and its bundled queries cover exactly these fifteen languages: bash, css, go,
  html, java, javascript, json, markdown, python, regex, rust, sql, toml, xml, yaml. **Python
  and Bash — the two this IDE is built around — are both first-class there.** The old
  `c`/`cpp`/`lua` declarations are dropped from the table: Textual ships no query for them,
  so they coloured nothing even with wheels, and an honest *plain text* says the same thing
  the raise-and-reset was doing behind the scenes.
* **The text-area face.** `IdeTextArea` is Textual's `TextArea` plus two measured things:
  the Editor's two document caches (§11 P6's O(document) hot paths, copied here under §2's
  no-crossing rule rather than imported across apps) and **auto-indent on Enter** — the
  notepad-to-IDE tell: a newline at the end of an indented line keeps the indent, and a line
  whose text before the cursor ends in `:` (a Python `def`/`if`/`for`/`while`, a Bash
  `case` arm) opens one further level. The edit runs through `_replace_via_keyboard`, so it
  is a single undoable edit that dirties exactly like a keystroke (§11 P6's honesty).
* **The search helpers.** `find_forward`, `find_backward`, `plan_replacements`, and
  `parse_position` are §11 P18's pure functions, copied (not imported — §2) from
  `apps/editor/text_area.py` with the same contract: literal, case-sensitive, over the
  document's line store, never a regex (§9: a user pattern is unbounded backtracking),
  never the whole-document join, never the disk.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from textual.document._document import Document
from textual.document._wrapped_document import WrappedDocument
from textual.geometry import Size
from textual.widgets import TextArea

#: How many buffers one IDE window holds at once. Tabs are what made it an IDE; an unbounded
#: stack of them is the unbounded growth §8 forbids, and a number past a handful is a file
#: manager, not a working set. Over the cap, opening a new file refuses with a named count.
MAX_BUFFERS = 10

#: The languages this IDE names, keyed by lower-cased suffix — exactly the names Textual 8.2.8
#: bundles tree-sitter highlight queries for (see the module docstring; the grammar wheels come
#: from the optional `textual[syntax]` extra). Python and Bash, the two languages this window
#: exists to serve, lead the table; the rest are the config and script files a desktop
#: developer actually opens (`json`, `yaml`, `toml`, `markdown`, …). A suffix not in this table
#: is plain text — honestly declared, not silently mis-highlighted.
LANGUAGE_BY_SUFFIX = {
    ".py": "python",
    ".pyi": "python",
    ".sh": "bash",
    ".bash": "bash",
    ".bashrc": "bash",
    ".profile": "bash",
    ".css": "css",
    ".go": "go",
    ".html": "html",
    ".htm": "html",
    ".java": "java",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".json": "json",
    ".md": "markdown",
    ".markdown": "markdown",
    ".rs": "rust",
    ".sql": "sql",
    ".toml": "toml",
    ".xml": "xml",
    ".yaml": "yaml",
    ".yml": "yaml",
}


def language_for(path: Path) -> Optional[str]:
    """The declared language of one file name, or `None` for plain text. Pure, no I/O."""
    return LANGUAGE_BY_SUFFIX.get(path.suffix.lower())


def apply_language(area: TextArea, name: Optional[str]) -> Optional[str]:
    """Declare a language on the widget, and return the language it *actually took*.

    `TextArea.language` is Textual's own door to syntax highlighting: with a matching
    tree-sitter grammar installed (`pip install 'textual[syntax]'`, or the project's optional
    `syntax` extra) the widget tokenizes and paints real colours; without one it warns and
    stays plain text — the declaration costs nothing and enables everything the environment
    can do (§10's two runtime dependencies are untouched either way: Textual imports the
    grammar, never this app). The try/except is the §6 half of the story, measured on 8.2.8:
    the language watcher runs *synchronously inside the assignment*, and a grammar-absent
    environment raises `LanguageDoesNotExist` out of that assignment, leaving the reactive
    already holding the bad name. A view must not die over a colour decision: the guard
    resets to `None` (plain), and `None` answers.
    """
    try:
        area.language = name
    except Exception:  # noqa: BLE001 - Textual's own language machinery, not ours to name
        area.language = None  # the watcher re-runs on the reset and rebuilds the plain document
        return None
    return area.language


# -- the text-area face --------------------------------------------------------------------
#
# The two document caches below are §11 P6's measurements restated in this package (copied, not
# imported across apps, §2): Textual 8.2.8 re-sums the whole wrap-height list per rendered line
# and re-scans every line width per `_refresh_size`, both O(document) where they should be O(1).
# `tests/test_ide.py` re-checks the cached answers equal Textual's own formulas, exactly as
# `tests/test_editor.py` pins the Editor's copies — duplicated code with its own proof, which is
# what the no-crossing rule buys.

class _CachedHeightWrapped(WrappedDocument):
    """`WrappedDocument` whose `height` is recomputed once per change, not once per rendered line."""

    def wrap(self, width: int, tab_width: int | None = None) -> None:
        super().wrap(width, tab_width)
        self._nhsd_height = None

    def wrap_range(self, start, old_end, new_end) -> None:
        super().wrap_range(start, old_end, new_end)
        self._nhsd_height = None

    @property
    def height(self) -> int:
        cached = getattr(self, "_nhsd_height", None)
        if cached is None:
            # The same formula textual 8.2.8 uses, pinned by a test — not a reinterpretation of it.
            cached = self._nhsd_height = sum(map(len, self._wrap_offsets)) + len(self._wrap_offsets)
        return cached


class _CachedSizeDocument(Document):
    """`Document` whose `get_size` caches the max line width instead of scanning every line."""

    def nhsd_total_length(self) -> int | None:
        """Exact `sum(len(line))`, O(1) while the width cache is warm, `None` when cold."""
        counts = getattr(self, "_nhsd_counts", None)
        if counts is None:
            return None
        return sum(width * n for width, n in counts.items())

    def get_size(self, indent_width: int) -> Size:
        if getattr(self, "_nhsd_size", None) is not None and getattr(self, "_nhsd_indent", None) == indent_width:
            return self._nhsd_size
        widths = [len(line.expandtabs(indent_width)) for line in self.lines]
        counts: dict[int, int] = {}
        for width in widths:
            counts[width] = counts.get(width, 0) + 1
        self._nhsd_counts = counts
        self._nhsd_indent = indent_width
        self._nhsd_size = Size(max(widths) if widths else 0, len(self.lines))
        self._nhsd_total = sum(w * n for w, n in counts.items())
        return self._nhsd_size

    def replace_range(self, start, end, text):  # signature: Location, Location, str
        counts: dict[int, int] | None = getattr(self, "_nhsd_counts", None)
        indent = getattr(self, "_nhsd_indent", 4)
        if counts is not None:
            last_line = self.line_count - 1
            for row in range(start[0], min(end[0], last_line) + 1):
                width = len(self.get_line(row).expandtabs(indent))
                remaining = counts.get(width, 0) - 1
                if remaining > 0:
                    counts[width] = remaining
                else:
                    counts.pop(width, None)
        result = super().replace_range(start, end, text)
        if counts is not None:
            for row in range(start[0], result.end_location[0] + 1):
                width = len(self.get_line(row).expandtabs(indent))
                counts[width] = counts.get(width, 0) + 1
            self._nhsd_size = Size(max(counts) if counts else 0, self.line_count)
            self._nhsd_total = sum(w * n for w, n in counts.items())
        else:
            self._nhsd_size = None
            self._nhsd_total = None
        return result


#: Characters that open a new indented block in the two languages this IDE is built for: a
#: Python compound statement (`def f():`, `if x:`, `while:` …) or a Bash `case` arm. Both
#: languages indent under a colon-led header; nothing else in the bundled-query set is promised
#: this treatment, and a wrong guess only inserts whitespace the user backspaces — never breaks
#: a byte of the file.
BLOCK_OPENERS = (":",)


class IdeTextArea(TextArea):
    """`TextArea` + the two caches above + auto-indent on Enter — the IDE's code face.

    Nothing else about editing changes: keys, history, selection, scrolling and the message
    set remain Textual's (and the caches install with exact-type guards, so a future Textual
    that fixes these paths itself turns the upgrade into a silent no-op rather than a lie).
    """

    def _set_document(self, text: str, language: str | None) -> None:
        super()._set_document(text, language)
        # Exact-type guards: if a future Textual builds different objects (or fixes these two hot
        # paths itself), the upgrade silently becomes a no-op instead of subclassing over it.
        if type(self.document) is Document:
            self.document.__class__ = _CachedSizeDocument
        if type(self.wrapped_document) is WrappedDocument:
            self.wrapped_document.__class__ = _CachedHeightWrapped

    async def _on_key(self, event) -> None:
        """Enter keeps the line's indent, and opens one more level under a `:` block header."""
        if (
            event.key == "enter"
            and not self.read_only
            and self.selection.start == self.selection.end  # collapsed cursor: no selection to replace
        ):
            # `event.stop()`/`prevent_default()` mirror exactly what Textual's own printable-key
            # branch does for enter (measured on 8.2.8, `_text_area.py::_on_key`), then the edit
            # goes through `_replace_via_keyboard` — the same door a keystroke uses, so undo
            # records one edit and the `Changed` message marks the buffer dirty like any typing.
            row, column = self.cursor_location
            line = self.document.get_line(row)
            prefix = line[:column]
            indent = prefix[: len(prefix) - len(prefix.lstrip(" \t"))]
            if prefix.rstrip().endswith(BLOCK_OPENERS) and prefix.strip():
                indent += "\t" if self.indent_type == "tabs" else " " * self.indent_width
            event.stop()
            event.prevent_default()
            self._replace_via_keyboard("\n" + indent, *self.selection)
            return
        await super()._on_key(event)


# -- §11 P18's search helpers, copied to this app (§2: no app imports another) ---------------


def find_forward(lines, query: str, row: int, column: int) -> "Optional[tuple[int, int]]":
    """The next literal occurrence of `query` at or after `(row, column)`, wrapping to the top.

    Returns the `(row, column)` where the match starts, or `None` when the document holds no
    occurrence at all. Scanning is per-line (`str.find`), so a match never spans a line
    boundary. The two passes are complementary: the first runs from the cursor to the end of
    the document, the second (the wrap) runs from the top up to but *excluding* the cursor
    row, so a match can never be found twice.
    """
    if not query:
        return None
    length = len(lines)
    for index in range(row, length):  # from the cursor to the end …
        line = lines[index]
        found = line.find(query, column if index == row else 0)
        if found != -1:
            return (index, found)
    for index in range(0, row):       # … then wrapped: whole rows above the cursor …
        found = lines[index].find(query)
        if found != -1:
            return (index, found)
    # … and the cursor's own row up to (not including) the cursor, so a match ending before the
    # cursor is still found on wrap while one starting at/after it is left to the first pass.
    found = lines[row].find(query, 0, column)
    return (row, found) if found != -1 else None


def find_backward(lines, query: str, row: int, column: int) -> "Optional[tuple[int, int]]":
    """The previous literal occurrence of `query` starting before `(row, column)`, wrapping.

    `column` is the *left edge* of the current cursor/selection, so a match counts only when it
    *starts* before that edge — stepping back never re-lands on the match already selected.
    """
    if not query:
        return None
    length = len(lines)
    for index in range(row, -1, -1):  # from the cursor up to the top …
        line = lines[index]
        found = line.rfind(query)
        while found != -1 and (index == row and found >= column):
            found = line.rfind(query, 0, found)  # skip matches at/after the left edge
        if found != -1:
            return (index, found)
    for index in range(length - 1, row, -1):  # … then wrapped, below the cursor (last match) …
        found = lines[index].rfind(query)
        if found != -1:
            return (index, found)
    found = lines[row].rfind(query, column)   # … and the cursor row at/after the edge wraps in
    return (row, found) if found != -1 else None


def plan_replacements(lines, query: str, repl: str, window: int) -> "list[tuple[int, int, str, int]]":
    """Group the literal occurrences into bounded window rewrites for a replace-all.

    Returns `(first_row, last_row, new_text, occurrences)` for each *window* of `window` lines
    that holds at least one occurrence; windows are whole and non-overlapping, so a single
    `Document.replace_range` per window is exact. Empty `query`, or `repl == query`, yields no
    windows: a replacement that changes nothing must not touch the buffer.
    """
    if not query or repl == query:
        return []
    length = len(lines)
    plan: list[tuple[int, int, str, int]] = []
    for start in range(0, length, window):
        stop = min(start + window, length)
        block = lines[start:stop]
        joined = "\n".join(block)
        hits = joined.count(query)
        if hits:
            plan.append((start, stop - 1, joined.replace(query, repl), hits))
    return plan


def parse_position(text: str) -> "Optional[tuple[int, Optional[int]]]":
    """Parse a user-typed `line` or `line:col` into 1-based (line, column|None), else None.

    The one place the goto input is interpreted; accepts nothing that is not digits with one
    separator (`:` or `,`). Empty, whitespace-only, `0`, a negative, a non-digit, or a second
    separator all return None, so no malformed input can move the cursor or spin a loop.
    """
    raw = text.strip()
    if not raw:
        return None
    line_part, sep, col_part = raw.partition(":")
    if not sep:
        line_part, sep, col_part = raw.partition(",")
    line_part = line_part.strip()
    if not line_part.isdigit() or not line_part.isascii():
        return None
    line = int(line_part)
    if line < 1:
        return None
    if not sep:
        return (line, None)
    col_part = col_part.strip()
    if not col_part.isdigit() or not col_part.isascii():
        return None
    column = int(col_part)
    return (line, column if column >= 1 else None)


#: How many document lines a replace-all hop rewrites at once — the Editor's measured §11 P18
#: figure (p95 loop overshoot ~26 ms on the 5 MB gate file), copied as a constant, not imported.
FIND_WINDOW_LINES = 2048


__all__ = [
    "BLOCK_OPENERS",
    "FIND_WINDOW_LINES",
    "LANGUAGE_BY_SUFFIX",
    "MAX_BUFFERS",
    "IdeTextArea",
    "apply_language",
    "find_backward",
    "find_forward",
    "language_for",
    "parse_position",
    "plan_replacements",
]
