"""A small adapter over textual 8.2.8's `TextArea` — the one §11 P6 permits, kept this small on purpose.

`TextArea` *is* the editor (§11: no tree-sitter, no custom widget, no syntax framework). What measuring
it on the 5 MB gate file turned up is two of Textual's own hot paths being O(document) where they should
be O(1), each verified against `.venv` on 2026-10-06:

* `WrappedDocument.height` is `sum(len(offsets) + 1 for offsets in wrap_offsets)` — the *whole line
  list* — and `TextArea._render_line` consults it for **every rendered line**. A 5 MB, 314k-line file
  therefore cost ~0.9 s per keystroke (measured), every frame re-summing 314k entries ~22 times.
* `DocumentBase.get_size` recomputes the maximum line width over every line on every `_refresh_size`
  — another ~0.26 s per keystroke at the same size (`_document.py:238`, `soft_wrap=False` path).

The adapter is exactly those two caches — plus §11 Phase A's spellcheck seam on `EditorTextArea`
(`get_line` stylizing, below) — and nothing else: the height is re-summed *once* per change
instead of once per rendered line, and document widths are tracked incrementally (a multiset of line
widths updated by the rows an edit actually touches). Everything about editing — the document, the
history, the cursor, wrapping, the API — remains Textual's. `type(...) is` guards mean that if a later
Textual fixes these paths by hand, the upgrade quietly becomes a no-op rather than corrupting anything.

Both caches must provably equal the originals: `tests/test_editor.py` re-checks `height` and
`get_size` against Textual's own formulas after a scripted edit sequence, so the adapter cannot drift
into lying about the document.

§11 P18 adds the *search* layer on top of the same store, and it is deliberately a set of pure
functions over a list of lines rather than methods: they read the document's line list (the storage
the caches above are built from) through `Document.lines`/`get_line`, never through the whole-document
`text` join (the O(document) rescan §0 P6's hot-path lesson forbids on the loop), and they never
touch the disk. `EditorView` drives them — a `find` in a worker over a snapshot, a `replace-all` in
bounded `replace_range` hops — so the two caches stay exactly consistent while searching and replacing.
"""

from __future__ import annotations

from rich.style import Style
from rich.text import Text
from textual.document._document import Document
from textual.document._wrapped_document import WrappedDocument
from textual.geometry import Size
from textual.widgets import TextArea


#: §11 Phase A: the one colour the spellcheck seam paints. A straight underline (Rich 8.2.8 has no
#: curly) in a colour that survives both the dark and light faces; the *underline* is the cue a
#: monochrome terminal still sees (§14: colour is never the only signal — the shape carries it, and
#: `EditorView`'s status line names the count in words).
SPELL_STYLE = Style(underline=True, color="red")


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
    """`Document` whose `get_size` caches the max line width instead of scanning every line.

    Widths live in a small `dict` multiset; `replace_range` decrements the rows the edit removes and
    increments the rows it produces — the same ranges `DocumentBase.replace_range` itself splices —
    so a keystroke costs O(rows touched), not O(document). `get_size` is only what `_refresh_size`
    asks for the horizontal extent, and the answers stay equal to Textual's own by test.

    The same maintenance gives `nhsd_total_length()` for free (the multiset's width×count sum): an
    O(1) exact character count, which §11 P7's session-save cap needs to ask "is this buffer
    carryable?" without ever concatenating the whole document the cap exists to skip.
    """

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


class EditorTextArea(TextArea):
    """`TextArea` + the two caches above, installed by upgrading the instances `_set_document` makes.

    Nothing about *editing* is added or overridden: keys, editing, scrolling, the undo history and
    the message set all remain Textual's. The instances keep their identity (`navigator` included,
    since it holds the wrapped document), so there is no new wiring to drift.

    §11 Phase A adds exactly one render seam on top: the spellcheck spans. `get_line` is Textual's
    *documented* stylizing door (8.2.8's own docstring: "You can stylize the Text object returned
    here to apply additional styling to TextArea content"), and `_render_line` layers its cursor,
    selection and bracket styles over whatever it returns — so an underline span composed here can
    neither fight nor replace the widget's styling, it joins it. `render_line` memoises strips in
    `_line_cache` under keys that (measured, 8.2.8) do not include external style state, so every
    span change clears that cache; `refresh_lines` alone would serve stale strips back.
    """

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        # row -> character spans (start, end) to underline; empty dict = no squiggles. Owned by
        # `EditorView`'s worker (the same revision gate as the search snapshot), never by disk state.
        self._nhsd_spell_spans: dict[int, tuple[tuple[int, int], ...]] = {}

    def nhsd_set_spell_spans(self, spans: dict[int, tuple[tuple[int, int], ...]]) -> None:
        """Replace all underlined spans at once and repaint — the whole spellcheck render surface."""
        self._nhsd_spell_spans = spans
        self._line_cache.clear()
        self.refresh()

    def nhsd_spell_span_at(self, row: int, column: int) -> "tuple[int, int] | None":
        """The underlined span containing, or ending immediately at, `(row, column)`."""
        for start, end in self._nhsd_spell_spans.get(row, ()):
            if start <= column <= end:
                return (start, end)
        return None

    def get_line(self, line_index: int) -> Text:
        line = super().get_line(line_index)
        # getattr: `TextArea.__init__` itself must never reach this method before the instance
        # attribute exists (the §0 P1 lesson about init/compose order in this widget family).
        spans = getattr(self, "_nhsd_spell_spans", {}).get(line_index)
        if spans:
            length = len(line.plain)
            for start, end in spans:
                if start < length:  # stale spans clamped, never index-shifted: a missed
                    line.stylize(SPELL_STYLE, start, min(end, length))  # underline beats a wrong one
        return line

    def _set_document(self, text: str, language: str | None) -> None:
        super()._set_document(text, language)
        # Exact-type guards: if a future Textual builds different objects (or fixes these two hot
        # paths itself), the upgrade silently becomes a no-op instead of subclassing over it.
        if type(self.document) is Document:
            self.document.__class__ = _CachedSizeDocument
        if type(self.wrapped_document) is WrappedDocument:
            self.wrapped_document.__class__ = _CachedHeightWrapped


# -- §11 P18: literal search, as pure functions over the line store -----------------------
#
# These take a *sequence of lines* — `EditorView` passes the adapter's `document.lines`, or a frozen
# copy of it for the worker — so the search layer has exactly one source of truth with the caches
# above. They never concatenate the document (no `text`/`get_text` join) and never read the disk; a
# search that did either would fail `test_search_and_replace_use_the_adapter_never_the_whole_document_join`.
#
# Matching is *literal* and *case-sensitive*: §11 P18 ships no regex (see the delivered note — a
# user-supplied pattern is unbounded backtracking on one core, which no worker hop can time-box),
# and the query/replacement are treated as data end to end (§9), never as markup or an expression.
# Coordinates are Textual's own: `Location` is a 0-based `(row, column)`; the *user* sees 1-based
# line/column and `EditorView` converts at its edge, so nothing below has to remember which is which.


def find_forward(lines, query: str, row: int, column: int) -> "tuple[int, int] | None":
    """The next literal occurrence of `query` at or after `(row, column)`, wrapping to the top.

    Returns the `(row, column)` where the match starts, or `None` when the document holds no
    occurrence at all. Scanning is per-line (`str.find`), so a match never spans a line boundary —
    which is right for a single-line query, and the reason no offset arithmetic is needed. The two
    passes are complementary: the first runs from the cursor to the end of the document, the second
    (the wrap) runs from the top up to but *excluding* the cursor row, so a match can never be found
    twice and the scan is O(document) worst case, O(distance-to-next) typically.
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


def find_backward(lines, query: str, row: int, column: int) -> "tuple[int, int] | None":
    """The previous literal occurrence of `query` starting before `(row, column)`, wrapping.

    `column` is the *left edge* of the current cursor/selection, so a match counts only when it
    *starts* before that edge — stepping back never re-lands on the match already selected. The
    first pass runs up from the cursor to the top; the wrap then takes the last occurrence in the
    rows below the cursor, and finally the cursor row's own matches at or after the edge, so the
    two passes together cover every position exactly once and never return the current match.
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

    Returns `(first_row, last_row, new_text, occurrences)` for each *window* of `window` lines that
    holds at least one occurrence; windows are whole and non-overlapping, so a single
    `Document.replace_range` per window is exact and `str.replace`'s left-to-right non-overlapping
    rule handles adjacent and same-line repeats without a second pass. Lines never split or merge
    (the query cannot contain a newline), so row numbering is stable and no earlier window shifts
    a later one — the sequence is resumable if the caller stops between windows. Empty `query`, or
    `repl == query`, yields no windows: a replacement that changes nothing must not touch the
    buffer. Off the caller's thread, so the loop is free while this runs.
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


__all__ = [
    "EditorTextArea",
    "SPELL_STYLE",
    "find_backward",
    "find_forward",
    "plan_replacements",
]
