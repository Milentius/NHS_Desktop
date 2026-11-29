"""The desktop's selection latch (§4: wm/select.py).

Pure state hygiene for one Textual fact: **a drag-select is opened by a `MouseDown` and only ever
closed by a `MouseUp` on the same screen**. Textual 8.2.8 keeps the drag in two places on the
`Screen` — `selections`, the public highlight map, and `_select_state`, the in-flight drag behind
it — and prunes neither when the widgets they point at are removed, nor when the release arrives
on a different screen. Every way the desktop breaks that assumption was measured on 8.2.8:

* a window closed while it held selected text leaves a highlight map whose keys are detached
  widgets. `Widget.text_selection` is `self.screen.selections.get(self)`, and on a detached widget
  that read raises `NoScreen: node has no screen` (measured on 8.2.8, headless, in exactly this
  shape) — `text_selection` is read by Textual's own render path (`visual.get_strips`), so the
  desktop was one repaint of a stale highlight away from an unhandled exception;
* a release swallowed by a screen pushed over the desktop (the palette, the Start menu, a
  notification modal) leaves the desktop's own drag latched, so every later mouse move re-selects
  whatever the pointer sweeps (measured: the highlight map grew and shrank with the pointer long
  after the button was up);
* a release that never arrives at all — a dropped byte on the SSH line P8 wraps — leaves the same
  latch, and a window's geometry drag still holding the mouse; with that capture held by a widget
  that has since been removed, `Screen._forward_event` fails its `find_widget` and drops every
  later mouse event, which is how "the mouse stopped working entirely" happens.

Two helpers, and both speak to Textual through its public doors (`Screen.selections`,
`Screen.clear_selection`, `App.capture_mouse`). The window view and the desktop screen are the two
consumers — which is why this is a file and not a second copy of the same lines.
"""

from __future__ import annotations

from textual.dom import NoScreen


def release_dead_capture(app) -> bool:
    """Hand the mouse back when whatever captured it has stopped existing.

    `Window` releases the mouse at the end of its own drag, including when it is unmounted — but
    the invariant belongs to the desktop, not to the widget that happens to hold the capture: with
    `App.mouse_captured` pointing at a detached widget, `Screen._forward_event` fails its
    `find_widget`, answers `set_focus(None)` and **drops every later mouse event**, so the mouse is
    dead for the rest of the session. The hook here catches what a widget cannot: a removal that
    never reached an `on_unmount` at all. Returns True when the capture was cleared.
    """
    captured = app.mouse_captured
    if captured is None or captured.is_attached:
        return False
    app.capture_mouse(None)
    return True


def drop_vanished_selection(screen, *, include_in_flight: bool = False) -> bool:
    """End a drag-select that has nothing left to select, and say whether anything was dropped.

    Two shapes are dropped, and they are asked about separately because they mean different things:

    * **vanished targets** — any key of `screen.selections` that is no longer attached. Such an
      entry is never anything but damage: the widget is gone and reading the highlight back raises
      `NoScreen`. This half is unconditional, because a stale highlight is a bug on its own.
    * **the latch** — `include_in_flight` is the caller saying *this* drag can no longer be
      finished (the button was released on another screen; a chrome grab took the pointer instead).
      While a drag is genuinely in flight it **is** the user's selection, so it is dropped on that
      explicit instruction only, and the finished highlight map is left alone.

    `Screen.clear_selection()` is the public door for both: it empties `selections` and drops
    `_select_state`, whose watcher lowers the in-flight latch with it. Nothing here assigns a
    Textual internal; the only private read is the latch, because 8.2.8 has no public way to ask
    whether a drag is running. `AttributeError` is the tripwire if that ever changes: the desktop
    degrades to the unconditional half rather than crashing on an attribute name.
    """
    try:
        vanished = any(not widget.is_attached for widget in screen.selections)
    except (NoScreen, AttributeError):
        return False  # no screen, or no `selections` to speak of: there is nothing to clean
    in_flight = False
    if include_in_flight and not vanished:
        try:
            in_flight = bool(screen._selecting)
        except AttributeError:
            return False  # §0's rule: a framework name that moved is noticed, not worked around
    if not (vanished or in_flight):
        return False
    screen.clear_selection()
    return True
