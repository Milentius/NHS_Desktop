"""Modal dialogs (§2: widgets/dialog.py — confirm / text-input ModalScreens).

P2 needed exactly one: the text input that turns a typed line into a launch request. P4 added the other
one, because the file manager now has a destructive operation to confirm — and §9 requires that dialog
to *name the path* it is about to touch. P6 added `ChoiceScreen`: the editor's unsaved-changes decision
has three answers, and the answer set is data, not a new framework.

`ModalScreen` is the right container (§4): it sits above the whole desktop, including every window, and
its result comes back through the `dismiss` value rather than a second event system.

One textual 8.2.8 detail makes this safe to use next to the desktop's own `q`: a focused `Input`
*consumes* printable keys, and `Screen._binding_chain` removes consumed keys from every node's binding
map — including the app's priority bindings. So typing `q` here writes a letter, not a quit.
"""

from __future__ import annotations

from typing import Optional, Sequence

from rich.markup import escape
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Static

from nhsd.util.i18n import _
from nhsd.util.text import fit


class PromptScreen(ModalScreen[str]):
    """Ask for one line of text; dismiss with the string, or `""` when cancelled.

    The text is returned raw on purpose: parsing into argv belongs to the launcher (§9: one place
    executes argv), and the caller decides what a bad line means.
    """

    DEFAULT_CSS = """
    PromptScreen {
        align: center middle;
    }
    PromptScreen > #prompt-box {
        width: 70%;
        min-width: 46;
        max-width: 100%;
        height: auto;
        padding: 1 2;
        border: round $primary;
        background: $surface;
    }
    PromptScreen > #prompt-box > Static {
        width: 1fr;
        height: auto;
    }
    PromptScreen > #prompt-box > Input {
        width: 1fr;
        margin-top: 1;
    }
    """

    # `priority` beats the Input's own escape binding, so esc always means "cancel" here.
    BINDINGS = [
        Binding("escape", "cancel_prompt", _("Cancel"), priority=True),
    ]

    def __init__(
        self,
        title: str,
        question: str = "",
        *,
        placeholder: str = "",
        hint: str = _("enter to run · esc to cancel"),
    ) -> None:
        super().__init__()
        self._title = title
        self._question = question
        self._placeholder = placeholder
        self._hint = hint

    def compose(self):
        # Children are handed to the container's constructor so the CSS selectors above (`#prompt-box >
        # Static`) actually match; yielding them as siblings would lay them out across the whole screen.
        yield Vertical(
            Static(f"[b]{escape(self._title)}[/b]"),
            *( (Static(escape(self._question)),) if self._question else () ),
            Input(placeholder=escape(fit(self._placeholder, 40)), id="prompt-input"),
            Static(f"[dim]{escape(self._hint)}[/dim]"),
            id="prompt-box",
        )

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def action_cancel_prompt(self) -> None:
        self.dismiss("")


class ConfirmScreen(ModalScreen[bool]):
    """Yes/no over one destructive choice, with the full path spelled out (§9).

    "Refuse `/` and `$HOME` deletion outright without a distinct confirmation that names the path" is
    why this dialog exists and why the question is a required argument: a confirm that says "delete?"
    teaches the user nothing about what they are about to lose, and a desktop whose confirm dialogs can
    be answered without reading them is a desktop where one stray `y` costs a directory tree.
    """

    DEFAULT_CSS = """
    ConfirmScreen {
        align: center middle;
    }
    ConfirmScreen > #confirm-box {
        width: 70%;
        min-width: 46;
        max-width: 100%;
        height: auto;
        padding: 0 1;
        border: round $error;
        background: $surface;
    }
    ConfirmScreen > #confirm-box > Static {
        width: 1fr;
        margin-top: 1;
    }
    ConfirmScreen > #confirm-box > Static:first-of-type {
        margin-top: 0;
    }
    """

    BINDINGS = [
        # `priority` so the keys answer the dialog rather than reach whatever window is behind it.
        Binding("y", "confirm_yes", _("Yes"), priority=True),
        Binding("n", "confirm_no", _("No"), priority=True),
        Binding("enter", "confirm_yes", _("Yes"), priority=True),
        Binding("escape", "confirm_no", _("No"), priority=True),
    ]

    def __init__(self, title: str, question: str, *, hint: str = _("y/enter yes · n/esc no")) -> None:
        super().__init__()
        self._title = title
        self._question = question
        self._hint = hint

    def compose(self):
        # Constructor children, so `#confirm-box > Static` matches (§2 dialog note from P2).
        yield Vertical(
            Static(f"[b]{escape(self._title)}[/b]"),
            Static(escape(self._question)),
            Static(f"[dim]{escape(self._hint)}[/dim]"),
            id="confirm-box",
        )

    def action_confirm_yes(self) -> None:
        self.dismiss(True)

    def action_confirm_no(self) -> None:
        self.dismiss(False)


class ChoiceScreen(ModalScreen[Optional[str]]):
    """One question, several named answers - the same dialog machinery `ConfirmScreen` uses (§: no
    second dialog framework).

    P6 needed exactly one thing `ConfirmScreen` cannot say: closing a dirty editor is a *three*-way
    decision (Save / Don't Save / Cancel), and a yes/no dialog would either lose changes or deny the
    user the way back. So the framework grew a third shape rather than the editor inventing its own:
    `ModalScreen`, a `Vertical` box in the same visual language, and bindings declared where
    `ConfirmScreen`'s live - on the class. (Measured on 8.2.8: bindings are collected by walking the
    class ``__dict__``, so an instance-assigned ``self.BINDINGS`` is invisible and the dialog answers
    nothing. That is the mistake this note exists to prevent.)

    Answer keys: **digits** pick an option by position, `enter` picks the first (the affirmative),
    each option's own letter works too (`s`/`d`/`c` for the editor), and `escape` cancels. The
    dismiss value is the chosen option's `value`, or `None` on cancel.
    """

    DEFAULT_CSS = """
    ChoiceScreen {
        align: center middle;
    }
    ChoiceScreen > #choice-box {
        width: 70%;
        min-width: 46;
        max-width: 100%;
        height: auto;
        padding: 0 1;
        border: round $warning;
        background: $surface;
    }
    ChoiceScreen > #choice-box > Static {
        width: 1fr;
        margin-top: 1;
    }
    ChoiceScreen > #choice-box > Static:first-of-type {
        margin-top: 0;
    }
    """

    # The static part of the answer set: digits by position, enter = the affirmative first option,
    # escape = cancel. Option letters vary per dialog, so they are answered in `on_key` below.
    # `priority` so the keys answer the dialog rather than reach whatever window sits behind it.
    BINDINGS = [
        *(Binding(str(number), f"choose({number - 1})", _("Pick"), priority=True) for number in range(1, 10)),
        Binding("enter", "choose(0)", _("OK"), priority=True),
        Binding("escape", "cancel_choice", _("Cancel"), priority=True),
    ]

    def __init__(
        self,
        title: str,
        question: str,
        options: Sequence[tuple[str, str, str]],
        *,
        hint: str = "",
    ) -> None:
        """(value, key, label) triples, affirmative first."""
        super().__init__()
        self._title = title
        self._question = question
        self._options = tuple(options)
        self._letters = {key: value for value, key, _label in self._options}
        self._hint = hint or " · ".join(
            [f"{key} {label.lower()}" for _value, key, label in self._options] + [_("esc cancel")]
        )

    @property
    def options(self) -> tuple[tuple[str, str, str], ...]:
        return self._options

    def compose(self):
        # Constructor children, so `#choice-box > Static` matches (§2 dialog note from P2).
        rows = "  ".join(f"[b]{escape(key)}[/b] {escape(label)}" for _value, key, label in self._options)
        yield Vertical(
            Static(f"[b]{escape(self._title)}[/b]"),
            Static(escape(self._question)),
            Static(rows),
            Static(f"[dim]{escape(self._hint)}[/dim]"),
            id="choice-box",
        )

    def on_key(self, event) -> None:
        """The per-option letters have no class binding (they vary per dialog), so they are answered
        here. A modal owns its screen: unconsumed keys stop at it rather than leaking to whatever
        window waits behind (§1)."""
        value = self._letters.get(event.key)
        if value is not None:
            event.stop()
            event.prevent_default()
            self.dismiss(value)

    def action_choose(self, index: int) -> None:
        if 0 <= index < len(self._options):
            self.dismiss(self._options[index][0])

    def action_cancel_choice(self) -> None:
        self.dismiss(None)
