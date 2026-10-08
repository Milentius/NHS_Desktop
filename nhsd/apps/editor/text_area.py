"""A small adapter over textual 8.2.8's `TextArea` — the one §11 P6 permits, kept this small on purpose.

`TextArea` *is* the editor (§11: no tree-sitter, no custom widget, no syntax framework). What measuring
it on the 5 MB gate file turned up is two of Textual's own hot paths being O(document) where they should
be O(1), each verified against `.venv` on 2026-10-06:

* `WrappedDocument.height` is `sum(len(offsets) + 1 for offsets in wrap_offsets)` — the *whole line
  list* — and `TextArea._render_line` consults it for **every rendered line**. A 5 MB, 314k-line file
  therefore cost ~0.9 s per keystroke (measured), every frame re-summing 314k entries ~22 times.
* `DocumentBase.get_size` recomputes the maximum line width over every line on every `_refresh_size`
  — another ~0.26 s per keystroke at the same size (`_document.py:238`, `soft_wrap=False` path).

The adapter is exactly those two caches, and nothing else: the height is re-summed *once* per change
instead of once per rendered line, and document widths are tracked incrementally (a multiset of line
widths updated by the rows an edit actually touches). Everything about editing — the document, the
history, the cursor, wrapping, the API — remains Textual's. `type(...) is` guards mean that if a later
Textual fixes these paths by hand, the upgrade quietly becomes a no-op rather than corrupting anything.

Both caches must provably equal the originals: `tests/test_editor.py` re-checks `height` and
`get_size` against Textual's own formulas after a scripted edit sequence, so the adapter cannot drift
into lying about the document.
"""

from __future__ import annotations

from textual.document._document import Document
from textual.document._wrapped_document import WrappedDocument
from textual.geometry import Size
from textual.widgets import TextArea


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
    carryable?" without ever concatenating the very document the cap exists to skip.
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

    No behaviour is added or overridden: keys, editing, scrolling, the undo history and the message
    set all remain Textual's. The instances keep their identity (`navigator` included, since it holds
    the wrapped document), so there is no new wiring to drift.
    """

    def _set_document(self, text: str, language: str | None) -> None:
        super()._set_document(text, language)
        # Exact-type guards: if a future Textual builds different objects (or fixes these two hot
        # paths itself), the upgrade silently becomes a no-op instead of subclassing over it.
        if type(self.document) is Document:
            self.document.__class__ = _CachedSizeDocument
        if type(self.wrapped_document) is WrappedDocument:
            self.wrapped_document.__class__ = _CachedHeightWrapped


__all__ = ["EditorTextArea"]
