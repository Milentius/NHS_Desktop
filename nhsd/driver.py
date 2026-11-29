"""The desktop's driver seam: two lifecycle corrections to Textual 8.2.8's `LinuxDriver` (§7/§8).

Why this file exists — measured 2026-11-28 (the orphaned-process investigation):

* **EOF busy loop.** 8.2.8's `run_input_thread` reads through a selector; when stdin reaches
  EOF the inner `if not unicode_data: break` leaves only the *for* over selector events, and the
  outer `while not exit_event` re-selects on the permanently-readable fd. A terminal that dies
  without the process receiving SIGHUP (closed background job, `&`/`nohup`, a session stopped
  with Ctrl+Z) leaves an input thread burning a full core indefinitely. Upstream: Textualize/
  textual issue #6737, PR #6690 — both open at 8.2.8, and 8.2.8 is the newest release.
* **Unguarded application-mode re-entry.** `start_application_mode` creates a writer+input
  thread pair and overwrites both references with no "already running" check, so any second
  call — the reachable one is `Driver.resume_application_mode()` from the raw SIGCONT handler,
  which fires even for a SIGCONT that never corresponded to a stop — leaks the previous pair.
  Leaked input threads are *non-daemon* (the writer is daemon), so beyond the duplicated CPU
  burn they can also hold interpreter shutdown open on a gone terminal (`threading._shutdown`),
  the shape `architecture/08` measured and left as P23's open audit question.

The corrections, both inside this subclass and nowhere else:

1. EOF sets a flag that ends the **outer** loop; the thread exits. When the lost input was an
   interactive terminal (`sys.__stdin__.isatty()` at driver construction), the driver then sends
   `messages.ExitApp()` — the same message `App.exit()` posts — so nhsd's one shutdown path runs:
   session save, child reaping, terminal restore, exit code 0. For **non-interactive stdin**
   (piped or `/dev/null`) the intended EOF behaviour is deliberately narrower: the input thread
   ends (no spin) and the app keeps running until its normal lifecycle ends it — matching the
   direction of upstream PR #6690, and tested in `tests/test_driver_lifecycle.py`.
2. `start_application_mode` is idempotent while application mode is live, and a start is also
   refused once `App._exit` is set (which 8.2.8's own `run_async` already honours at app.py:3488).
   Legitimate suspend/resume is *not* affected: every designed path into `resume_application_mode`
   is preceded by `stop_application_mode` (Ctrl+Z: `_sigtstp_application` → `suspend_application_mode`;
   `App.suspend()`: `suspend_application_mode` … `resume_application_mode`), and the flag clears there.

**Removal condition.** When a Textual release merges #6690 (or otherwise ends the EOF spin) and
guards driver re-entry: delete this module and the `driver_class` wiring in `nhsd/app.py`, and
keep `tests/test_driver_lifecycle.py` — the behaviours are nhsd's contract with its users,
regardless of which layer implements them.

Scope guard: this is not a place for desktop policy. Everything a *frame* means to nhsd lives on
the app and its widgets; this file only owns the input loop and the start/stop bookkeeping of
the terminal driver itself. It is Linux-targeted by the same right as `services/system.py`
(§1: this is a Linux SBC desktop); 8.2.8's `LinuxDriver` is what the app already ran.
"""

from __future__ import annotations

import os
import selectors
from codecs import getincrementaldecoder

from textual import messages
from textual._loop import loop_last
from textual._parser import ParseError
from textual._xterm_parser import XTermParser
from textual.drivers.linux_driver import LinuxDriver


class NhsdLinuxDriver(LinuxDriver):
    """`LinuxDriver` with the two corrections described in the module docstring."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        # True only while *this* driver holds application mode: set when a start actually
        # created its thread pair, cleared by every stop. Never written from another thread.
        self._nhsd_app_mode = False

    # -- correction 2: idempotent application-mode start ---------------------------------

    def start_application_mode(self) -> None:
        # A stray/duplicate SIGCONT lands here while application mode is live; 8.2.8 would
        # spin up a second writer+input pair and orphan the first (`_key_thread`/
        # `_writer_thread` are overwritten, and `disable_input` only ever joins the newest).
        # Once `App._exit` is set, resuming application mode is pointless too — and starting
        # it between the shutdown's `stop_application_mode` and interpreter exit would leak
        # a non-daemon input thread into `threading._shutdown`.
        if self._nhsd_app_mode or self._app._exit:
            return
        writer_before = self._writer_thread
        super().start_application_mode()
        # The parent can bail out before creating any thread (its SIGTTIN/SIGTTOU termios
        # probe returns early for a background job). Track what actually happened so a later
        # *legitimate* resume still can start: only a fresh writer reference means a live pair.
        self._nhsd_app_mode = self._writer_thread is not writer_before

    def stop_application_mode(self) -> None:
        self._nhsd_app_mode = False
        super().stop_application_mode()

    # -- correction 1: EOF ends the input thread ------------------------------------------

    def run_input_thread(self) -> None:
        """8.2.8's `run_input_thread` with exactly one semantic change: EOF ends the OUTER loop.

        The structure, names and ordering mirror `linux_driver.py:418–468` so the diff against
        upstream reads as one flag: `if not unicode_data` means the fd is drained forever, not
        "nothing this time" — `break` upstream only left the inner `for`, so the `while` below
        re-armed `select` on a permanently readable fd. Everything else (incremental UTF-8
        decode, `loop_last` final-flush discipline, the final drain, the `feed("")` teardown)
        is upstream's.

        After the loop: an EOF that ended this thread *unbidden* (shutdown sets
        `exit_event`, which this checks too) on an interactive terminal means the user's
        terminal is gone. The app cannot be seen or steered any more, §7's rule is
        exit-with-last-state-saved, so the driver posts `ExitApp` — the very message
        `App.exit()` posts — and nhsd's single shutdown path runs on the loop thread.
        Non-interactive stdin (piped, `/dev/null`): the thread simply ends; the app is left
        to its own lifecycle (documented in the module docstring, asserted by the tests).
        """
        selector = selectors.SelectSelector()
        selector.register(self.fileno, selectors.EVENT_READ)

        fileno = self.fileno
        EVENT_READ = selectors.EVENT_READ

        parser = XTermParser(self._debug)
        feed = parser.feed
        tick = parser.tick

        utf8_decoder = getincrementaldecoder("utf-8")().decode
        decode = utf8_decoder
        read = os.read

        eof = False

        def process_selector_events(
            selector_events: list[tuple[selectors.SelectorKey, int]],
            final: bool = False,
        ) -> None:
            nonlocal eof
            for last, (_selector_key, mask) in loop_last(selector_events):
                if mask & EVENT_READ:
                    unicode_data = decode(read(fileno, 1024 * 4), final=final and last)
                    if not unicode_data:
                        # EOF — upstream's comment "This can occur if stdin is piped" was the
                        # hint; the bug was treating it as a per-iteration skip.
                        eof = True
                        return
                    for event in feed(unicode_data):
                        self.process_message(event)
            for event in tick():
                self.process_message(event)

        try:
            while not self.exit_event.is_set() and not eof:
                process_selector_events(selector.select(0.1))
            if not eof:
                # Deliberate shutdown (exit_event): upstream's final drain runs with the
                # decoder's `final=True`. At EOF there is nothing left to drain, and the fd
                # would answer the select instantly with the same empty read.
                selector.unregister(self.fileno)
                process_selector_events(selector.select(0.1), final=True)

        finally:
            selector.close()
            try:
                for event in feed(""):
                    pass
            except (EOFError, ParseError):
                pass

        if eof and not self.exit_event.is_set() and self.input_tty:
            try:
                # send_message is the documented thread-safe channel (driver.py:67).
                self.send_message(messages.ExitApp())
            except (OSError, RuntimeError):  # pragma: no cover - loop already torn down
                pass
