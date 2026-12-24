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
* **The AI-panel composer and its pure diff renderer** (IDE-AI-1, docs/ai-integration.md §0m).
  `IdeAiComposer` is the shared `widgets/ai_composer.py` `AiComposer` **copied into this app and
  adapted**, not imported — the owner ruled copy-don't-import for the IDE's AI widgets, exactly as
  the search helpers were copied rather than crossed (§2). It keeps the ruled send chord
  (`ctrl+g`) and the paste-honesty rule, and — critically — the AI-3 fix: `_on_paste` posts
  `Pasted` and NOTHING else, never calling `super()._on_paste` (the MRO double-insert that
  doubled every block). `ide_diff_text` is the review surface's `difflib` renderer, copied from
  `ai_region.py`'s `_diff_body`/`_safe_line` with the same rules (tabs survive — a code diff whose
  indent silently vanishes describes bytes the apply will not write; controls drop; the tail past
  `DIFF_VIEW_ROWS` is counted and named, never dropped). The panel widget itself lives in
  `view.py` because it composes this window's `BarChip`s; the composer and the pure text helpers
  live here, beside the other text-area faces.
"""

from __future__ import annotations

import difflib
from pathlib import Path
from typing import Optional
from unicodedata import category

from rich.text import Text
from textual import events
from textual.binding import Binding
from textual.document._document import Document
from textual.document._wrapped_document import WrappedDocument
from textual.geometry import Size
from textual.message import Message
from textual.widgets import TextArea

from nhsd.util.i18n import _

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


# -- IDE-AI-1: the copied AI-panel composer + pure diff renderer (docs/ai-integration.md §0m) --
#
# Owner ruling: the IDE gets its OWN COPIES of the AI widgets, adapted, not imports (§2's
# copy-don't-import, the same route the search helpers took). `widgets/ai_composer.py` is the
# shared f5/f9 composer; `IdeAiComposer` is its IDE-local copy with the AI-3 paste fix carried
# whole, and `ide_diff_text` is `ai_region.py`'s `_diff_body`/`_safe_line` copied here. The panel
# widget that composes them lives in `view.py` (it needs this window's `BarChip`).

#: The ruled send chord and the answer/scroll focus door — the SAME classic control bytes the
#: editor doors carry (`widgets/ai_composer.py` SEND_KEY/SCROLL_KEY). Copied as literals here (the
#: owner ruled copy-don't-import), and pinned equal to the shared widget's constants by
#: `tests/test_ide_ai.py` so the two doors cannot drift apart on a later edit.
SEND_KEY = "ctrl+g"
SCROLL_KEY = "ctrl+l"

#: Content rows the composer shows (the editor ruled 2; copied). With `TextArea`'s default
#: `border: tall` the box is 4 rows TOTAL — Textual is border-box, the border rows live INSIDE the
#: declared height (docs/ai-integration.md §0k). The panel floor counts this box.
COMPOSER_ROWS = 2
COMPOSER_BOX_ROWS = COMPOSER_ROWS + 2

#: Diff rows ever painted in the review surface; beyond it the tail is counted and named, never
#: silently dropped (chunk B2's rule, copied — the honest `truncated=True` pattern).
DIFF_VIEW_ROWS = 200

#: The two panel modes. Words are the current-state signal (a non-colour cue, §14); the split
#: button shows the mode in letters, and the glyph half is the only clickable part.
MODE_PLAN = "plan"
MODE_BUILD = "build"

#: The split button's two halves, spelled per mode. The label half is words (never a button); the
#: glyph half is the toggle. `'[ Plan Mode ][~]'` / `'[ Build Mode ][+]'` — the owner's shape.
MODE_LABELS = {MODE_PLAN: _("Plan Mode"), MODE_BUILD: _("Build Mode")}
MODE_GLYPHS = {MODE_PLAN: "~", MODE_BUILD: "+"}


class IdeAiComposer(TextArea):
    """The IDE panel's 2-row multi-line composer — `AiComposer` copied and adapted (§0m).

    Same contract as the shared widget: sends on the ruled `ctrl+g` (non-priority, composer-only),
    `enter` inserts a newline (TextArea's own behaviour, nothing overridden), and a paste taller
    than the box is NAMED, never hidden. The AI-3 fix is carried whole: `_on_paste` posts `Pasted`
    and NOTHING else — it does not call `super()._on_paste`, because 8.2.8's
    `MessagePump._get_dispatch_methods` already dispatches the inherited `TextArea._on_paste` (the
    insert) as its own MRO handler, so an explicit `super()` call would insert the block twice. The
    line count normalises `\\r\\n`/`\\r` before counting (PuTTY sends LF, Windows Terminal sends CR).
    """

    class SendRequested(Message):
        """The send chord while this composer holds the keyboard. Carries the composer (8.2.8
        messages expose no public sender), not a payload: the panel reads the whole buffer verbatim
        and applies its own gates, so the non-blank rule and the one-in-flight latch keep one home."""

        def __init__(self, composer: "IdeAiComposer") -> None:
            super().__init__()
            self.composer = composer

    class Pasted(Message):
        """A paste taller than the box can show — the honesty note, never a silent cut."""

        def __init__(self, composer: "IdeAiComposer", lines: int, chars: int) -> None:
            super().__init__()
            self.composer = composer
            self.lines = lines
            self.chars = chars

    DEFAULT_CSS = """
    IdeAiComposer {
        height: 4;  /* COMPOSER_BOX_ROWS: border-box — border: tall rows INSIDE, 2 content rows */
        width: 1fr;
    }
    """

    # Non-priority, on the composer: it answers ONLY while the composer holds the keyboard.
    # `TextArea` binds no `ctrl+g`, so nothing above steals it from the buffer and nothing here
    # steals a printable from it.
    BINDINGS = [
        Binding(SEND_KEY, "ai_composer_send", _("Send"), show=False, priority=False),
    ]

    def __init__(self, *, label: str = "", key_hint: str = "", **kwargs) -> None:
        kwargs.setdefault("soft_wrap", True)  # display only: the buffer stays verbatim
        super().__init__(**kwargs)
        # The label rides the FRAME, not a placeholder (TextArea has none) — the same
        # "paints on existing rules, never as a text row" pattern the shared composer uses.
        self.border_title = label
        self.border_subtitle = key_hint

    def clear_text(self) -> None:
        """Empty the buffer (the door's post-send rule decides who calls it)."""
        self.load_text("")

    def action_ai_composer_send(self) -> None:
        self.post_message(self.SendRequested(self))

    async def _on_paste(self, event: events.Paste) -> None:
        # AI-3's fix, carried into this copy: the INSERT is not this method's job. The framework
        # dispatches the inherited `TextArea._on_paste` (which inserts the whole text, newlines
        # included) as its own MRO handler right after this one; calling `super()._on_paste` here
        # would run it a SECOND time — one `events.Paste`, the block twice (the AI-3 defect). What
        # is left here is the honesty note, and nothing else. The count is newline-style agnostic
        # because the wire is: PuTTY delivers LF, Windows Terminal bare CR, and the document
        # normalises either into its own newline, so `count("\n") + 1` alone read a CR paste as one
        # line and the note never fired. Normalising first reproduces `document.line_count` for all
        # three shapes; `len(splitlines())` would under-read a trailing newline by one.
        text = event.text.replace("\r\n", "\n").replace("\r", "\n")
        lines = text.count("\n") + 1
        if lines > COMPOSER_ROWS:
            self.post_message(self.Pasted(self, lines=lines, chars=len(event.text)))


def _safe_line(text: str) -> str:
    """One display-safe diff line: C0/C1 controls dropped, TAB kept, nothing else rewritten.

    `strip_control` drops tab (it is Cc) — right for prose, wrong for a code diff where the
    indentation on screen must match the indentation that will be applied (chunk B2's divergence,
    carried into this copy).
    """
    return "".join(
        char if (category(char)[0] != "C" or char == "\t") else "" for char in text
    )


def ide_diff_text(old_text: str, new_text: str) -> Text:
    """`difflib.unified_diff` styled by line shape — `ai_region.py`'s renderer, copied (§0m).

    No markup strings near model output: the answer enters as `Text`. Beyond `DIFF_VIEW_ROWS` the
    tail is counted and named, never dropped; an all-identical proposal says so. The build door's
    default target is INSERT AT CURSOR, so `old_text` is the empty range at the cursor and the
    diff reads as pure additions — honest, because that is exactly what the apply will write.
    """
    body = Text()
    diff = difflib.unified_diff(
        old_text.split("\n"), new_text.split("\n"),
        fromfile=_("current"), tofile=_("proposed"), lineterm="", n=2,
    )
    painted = 0
    dropped = 0
    for line in diff:
        if painted >= DIFF_VIEW_ROWS:
            dropped += 1
            continue
        painted += 1
        plain = _safe_line(line)
        if plain.startswith("+") and not plain.startswith("+++"):
            body.append(plain + "\n", style="green")
        elif plain.startswith("-") and not plain.startswith("---"):
            body.append(plain + "\n", style="red")
        elif plain.startswith("@@"):
            body.append(plain + "\n", style="cyan bold")
        elif plain.startswith(("+++", "---")):
            body.append(plain + "\n", style="bold")
        else:
            body.append(plain + "\n")
    if dropped:
        body.append(_("… {count} more diff lines not shown").format(count=dropped) + "\n",
                    style="dim italic")
    if painted == 0:
        body.append(_("the proposal is identical to the text on screen"), style="dim italic")
    return body


def edit_end_location(start: tuple[int, int], replacement: str) -> tuple[int, int]:
    """The coordinate just AFTER an applied edit: the end of `replacement`'s last line.

    The IDE copy of the editor's `_edit_end_location` (Phase F's caret rule): one line → same row,
    `start` column + length; many → `start` row + newline count, column = the last line's length.
    Character coordinates, multibyte-safe the same way the insert seam is. After a build apply the
    caret lands here (the end of what was applied), not where it started.
    """
    lines = replacement.split("\n")
    if len(lines) == 1:
        return (start[0], start[1] + len(lines[0]))
    return (start[0] + len(lines) - 1, len(lines[-1]))


__all__ = [
    "BLOCK_OPENERS",
    "COMPOSER_BOX_ROWS",
    "COMPOSER_ROWS",
    "DIFF_VIEW_ROWS",
    "FIND_WINDOW_LINES",
    "IdeAiComposer",
    "IdeTextArea",
    "LANGUAGE_BY_SUFFIX",
    "MAX_BUFFERS",
    "MODE_BUILD",
    "MODE_GLYPHS",
    "MODE_LABELS",
    "MODE_PLAN",
    "SCROLL_KEY",
    "SEND_KEY",
    "apply_language",
    "edit_end_location",
    "find_backward",
    "find_forward",
    "ide_diff_text",
    "language_for",
    "parse_position",
    "plan_replacements",
]
