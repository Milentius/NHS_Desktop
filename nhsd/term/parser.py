"""The P10 byte-stream parser: arbitrary chunking in, model instructions out.

This is the "pending-bytes state machine" of §11-P10's scope: `feed(bytes)` can be called with
any split of any stream — one byte at a time, mid-sequence, mid-UTF-8 — and the model ends in
exactly the state the whole stream means. Chunk-invariance is the property; the states below are
the machinery, a compact take on the Williams/pexpect-style VT parser with the subset of §11-P10:

    GROUND ──ESC──▶ ESCAPE ──[──▶ CSI_ENTRY ─params─▶ CSI_PARAM ─final─▶ dispatch → GROUND
              │                  └──]──▶ OSC_STRING ─BEL | ESC \\─▶ handle_osc → GROUND
              ├─( ) # ?─▶ ESC_INTERMEDIATE          └─P / _ / ^─▶ DCS_PASS (discarded to ST)

Control characters in the escape states are *executed*, not swallowed (CR mid-CSI still returns),
per the classic receiver tables; CAN/SUB cancel the pending sequence; ESC always starts fresh —
a sequence that never terminates is not allowed to corrupt what follows it.

All buffers are bounded (§8, and the architecture's "parser limits" clause): CSI parameter bytes
cap at `MAX_CSI_BYTES`/`MAX_CSI_GROUPS`/`MAX_PARAM_VALUE`, an OSC payload at `MAX_OSC_BYTES` —
over it the sequence is *consumed to its terminator but refused whole* (`truncated=True` on the
event, title untouched), never kept in a half state, and the *entire model* is bounded by the
screen's dimensions (see `nhsd.term.screen`).

The TERM story: this model claims `xterm-256color` (constant `TERM` below) — the deliberate
"reuse xterm claims" option §11-P10 names, with the reasoning recorded in the phase's
delivered-note.
"""

from __future__ import annotations

import codecs
import re
from enum import IntEnum

from .attrs import (
    BOLD,
    DEFAULT,
    DIM,
    BLINK,
    INVISIBLE,
    ITALIC,
    RESET,
    REVERSE,
    RGB_TAG,
    STRIKE,
    UNDERLINE,
    rgb,
)
from .screen import DEC_SPECIAL_GRAPHICS, Screen

#: The `TERM` value the model claims to child processes (set by P11's pty environment, recorded
#: here because *this* is the thing that defines it). §11-P10 offered two honest names: a
#: bespoke `nhsd-vt` terminfo story, or deliberately reusing xterm's claims. We reuse
#: `xterm-256color`: a bespoke name needs terminfo installed wherever children run — a
#: distribution/packaging concern no phase of this project owns (§13 keeps "good Debian
#: citizen" at P22) — while the sequences below *are* the xterm-family subset, so a program
#: told `xterm-256color` mostly meets what it expects; the deviations are the subset table's
#: "deliberately ignored" rows, not surprises. Colour depth is the *renderer's* claim: P11 sets
#: `COLORTERM` per the §6 tier, because this model stores truecolour as data regardless.
TERM = "xterm-256color"

# -- parser limits (the documented "bounds" of the subset table) -------------------------

#: Maximum CSI parameter raw bytes collected. Past it the sequence moves to the ignore state
#: and is discarded at its next final byte. 128 covers every sequence real programs emit
#: (the longest in the recorded vim/htop fixtures is a handful of SGR colours) by an order
#: of magnitude, while bounding one buffer.
MAX_CSI_BYTES = 128

#: Maximum number of ';'-separated CSI parameter groups. 32 is another order of magnitude
#: over real use; over-limit sequences are ignored whole, xterm-style.
MAX_CSI_GROUPS = 32

#: A numeric parameter larger than this invalidates its sequence (ignored, not clamped — a
#: clamped `CSI 999999999;1H` would *move the cursor* on input that means nothing).
MAX_PARAM_VALUE = 65535

#: Maximum digits in one numeric parameter before the value check is even reached — bounds
#: the int() cost of a digit flood.
MAX_PARAM_DIGITS = 8

#: Maximum OSC payload bytes collected. 128 KiB is not arbitrary: §11-P9's clipboard cap
#: produces an OSC 52 sequence of about 88 KiB after base64, so P12 can wire child OSC 52
#: through this parser without inventing a new number. Past it: refuse the whole sequence,
#: record the truncation, keep scanning for the terminator.
MAX_OSC_BYTES = 128 * 1024

#: UTF-8 an incomplete sequence may keep between feeds: 3 bytes of a split character is the
#: codec's own bound, and it is stated here because `pending_bytes` must be honest.
_MAX_UTF8_PENDING = 3


class _State(IntEnum):
    GROUND = 0
    ESCAPE = 1
    ESCAPE_INTERMEDIATE = 2
    CSI_ENTRY = 3
    CSI_PARAM = 4
    CSI_INTERMEDIATE = 5
    CSI_IGNORE = 6
    OSC_STRING = 7
    OSC_ESC = 8
    DCS_PASS = 9
    DCS_ESC = 10


#: Bytes treated as "execute even inside a CSI" — the classic receiver's control action rule.
#: ESC/CAN/SUB are handled as transitions, never executed from this set.
_GROUND_CONTROLS = (0x18, 0x1A)  # CAN, SUB

#: Graphic runs of the ground state — printable 7-bit (minus DEL) and any 8-bit byte, the
#: latter always handed to the UTF-8 decoder. A compiled scan finds the next control/ESC at C
#: speed instead of comparing per byte in Python (§8's bottleneck #1 is exactly this loop).
_GRAPHIC_RUN = re.compile(rb"[ -~\x80-\xff]*")


class Parser:
    """Feed bytes; the model updates. One parser per screen; not thread-safe by design —
    §1 says one event loop owns all of this.

    The screen is exposed (`parser.screen`) because every test asserts *model state*, not
    pixels: the §11-P10 gate is "golden byte-stream → asserted model state".
    """

    def __init__(self, screen: Screen) -> None:
        self.screen = screen
        self._state: _State = _State.GROUND
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._params = bytearray()          # raw digit/';'/':' bytes of the current CSI
        self._intermediates = bytearray()   # CSI private marker or intermediate bytes
        self._esc_intermediate: int | None = None  # the single ESC intermediate, e.g. b'('
        self._osc = bytearray()
        self._osc_oversize = False
        self._invalid = False               # this sequence will be ignored at dispatch

    # -- public surface ---------------------------------------------------------------------

    def feed(self, data: bytes) -> None:
        """Consume one arbitrary chunk. Same stream in any chunking lands on the same model —
        that is the phase's core property, not an aspiration."""
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("feed takes bytes, not str — the parser is a byte-stream machine")
        data = bytes(data)
        state = self._state
        index = 0
        length = len(data)
        screen = self.screen
        while index < length:
            byte = data[index]
            if state == _State.GROUND:
                # Fast path: a compiled scan takes the run of graphic bytes (everything that
                # is not a C0 control, DEL or ESC) in one step. Pending wrap is NOT excluded
                # here — `Screen.put_text` consumes it at the right character whatever the
                # chunk boundary, which is exactly what chunk-invariance needs.
                end = _GRAPHIC_RUN.match(data, index).end()
                if end > index:
                    self._put_bytes(data[index:end])
                    index = end
                    continue
                if byte == 0x1B:
                    state = _State.ESCAPE
                else:
                    # A C0 control (or DEL): executed — the flow/unused ones are documented
                    # no-ops inside `_execute_control`.
                    self._execute_control(byte, screen)
                index += 1
                continue
            # -- the non-ground states: one byte at a time --------------------------------
            if state == _State.ESCAPE:
                state = self._on_escape(byte)
                index += 1
                continue
            if state == _State.ESCAPE_INTERMEDIATE:
                state = self._on_escape_intermediate(byte)
                index += 1
                continue
            if state in (_State.CSI_ENTRY, _State.CSI_PARAM, _State.CSI_INTERMEDIATE):
                state = self._on_csi(byte, state)
                index += 1
                continue
            if state == _State.CSI_IGNORE:
                if 0x40 <= byte <= 0x7E:
                    state = _State.GROUND
                elif byte == 0x1B:
                    state = _State.ESCAPE
                index += 1
                continue
            if state == _State.OSC_STRING:
                state = self._on_osc(byte)
                index += 1
                continue
            if state == _State.OSC_ESC:
                state = self._on_string_escape(byte, had_payload=True)
                index += 1
                continue
            if state == _State.DCS_PASS:
                if byte == 0x1B:
                    state = _State.DCS_ESC
                index += 1
                continue
            # _State.DCS_ESC
            state = self._on_string_escape(byte, had_payload=False)
            index += 1
        self._state = state

    def reset(self) -> None:
        """Drop any partial sequence (chunk EOF on a dying child, P11's "lone ESC" timeout).
        Screen state is untouched — this clears only transport."""
        self._state = _State.GROUND
        self._params.clear()
        self._intermediates.clear()
        self._esc_intermediate = None
        self._osc.clear()
        self._osc_oversize = False
        self._invalid = False
        self._decoder.reset()

    @property
    def pending_bytes(self) -> int:
        """The maximum bytes this parser can hold between feeds: the partial OSC payload, the
        partial CSI buffer, and the ≤3 bytes a split UTF-8 character can legitimately keep in
        the codec. Tests bound it; P11 may watch it. In GROUND with nothing partial it is just
        the decoder allowance — "waiting for a terminator" is always a number, never a guess."""
        return len(self._params) + len(self._intermediates) + len(self._osc) + _MAX_UTF8_PENDING

    @property
    def state_name(self) -> str:
        """The state-machine label, for debug surfaces (`capabilities`-style diagnostics)."""
        return self._state.name

    # -- byte-level handlers --------------------------------------------------------------------

    def _execute_control(self, byte: int, screen: Screen) -> None:
        """The eight C0 controls the subset acts on. NUL..SI/DEL and the rest: documented no-ops
        (flow control bytes are the tty's, BEL counts as data, and the unused C0s are ignored)."""
        if byte in (0x0A, 0x0B, 0x0C):  # LF, VT, FF all mean "line feed" on a DEC
            screen.line_feed()
        elif byte == 0x0D:  # CR
            screen.carriage_return()
        elif byte == 0x08:  # BS
            screen.backspace()
        elif byte == 0x09:  # HT
            screen.tab_forward()
        elif byte == 0x07:  # BEL
            screen.bell()
        elif byte == 0x0E:  # SO: invoke G1 into GL
            screen.gl_is_g1 = True
        elif byte == 0x0F:  # SI: invoke G0
            screen.gl_is_g1 = False
        # else: 0x00 NUL, 0x01-0x06, 0x10-0x17, 0x19-0x1F, 0x7F DEL — no screen effect.

    def _put_bytes(self, run: bytes) -> None:
        """Graphic bytes of the ground run: DEC special graphics if the active charset is the
        Special set, otherwise straight through the incremental UTF-8 decoder."""
        screen = self.screen
        special = screen.g1_special if screen.gl_is_g1 else screen.g0_special
        if not special:
            text = self._decoder.decode(run)
            if text:
                screen.put_text(text)
            return
        chars: list[str] = []
        high = bytearray()
        for byte in run:
            if byte < 0x80:
                if high:
                    chars.append(self._decoder.decode(bytes(high)))
                    high.clear()
                chars.append(DEC_SPECIAL_GRAPHICS.get(byte) or chr(byte))
            else:
                high.append(byte)
        if high:
            chars.append(self._decoder.decode(bytes(high)))
        text = "".join(chars)
        if text:
            screen.put_text(text)

    def _on_escape(self, byte: int) -> _State:
        """The ESC dispatch: Fe/Fs finals, sequence leads, and the two-byte charset designators."""
        if byte == 0x5B:  # [
            self._params.clear()
            self._intermediates.clear()
            self._invalid = False
            return _State.CSI_ENTRY
        if byte == 0x5D:  # ]
            self._osc.clear()
            self._osc_oversize = False
            return _State.OSC_STRING
        if byte in (0x50, 0x5F, 0x5E):  # P (DCS), _ (APC), ^ (PM): consume to ST
            return _State.DCS_PASS
        if byte in (0x28, 0x29, 0x23, 0x3F):  # ( ) # ?
            self._esc_intermediate = byte
            return _State.ESCAPE_INTERMEDIATE
        if byte == 0x1B:  # a bare ESC restarts the sequence — earlier junk discarded
            return _State.ESCAPE
        if 0x18 <= byte <= 0x1F:  # CAN/SUB cancel; other C0 in ESC: ignored
            return _State.GROUND
        if 0x30 <= byte <= 0x4F or 0x51 <= byte <= 0x7E:  # final bytes for single-char escapes
            self._dispatch_esc(byte)
        return _State.GROUND

    def _dispatch_esc(self, byte: int) -> None:
        screen = self.screen
        if byte == 0x37:  # 7  DECSC
            screen.save_cursor()
        elif byte == 0x38:  # 8  DECRC
            screen.restore_cursor()
        elif byte == 0x44:  # D  IND
            screen.line_feed()
        elif byte == 0x45:  # E  NEL
            screen.next_line()
        elif byte == 0x4D:  # M  RI
            screen.reverse_index()
        elif byte == 0x48:  # H  HTS — set a tab stop at the cursor
            screen.set_tab_stop()
        elif byte == 0x63:  # c  RIS
            screen.reset()
        elif byte in (0x4E, 0x4F):  # N SS2 / O SS3
            pass  # Single-shift to G2/G3, which the subset never designates: they stay ASCII,
            # so the following byte prints as itself — exactly what dropping the lead does.
            # (On the output side these leads only ever precede key codes; documented, ignored.)
        # else: ignored (the subset table names every ESC final we honour).

    def _on_escape_intermediate(self, byte: int) -> _State:
        """The second half of `ESC ( C` / `ESC ) C` / `ESC # P` / `ESC ? F`."""
        lead = self._esc_intermediate
        if 0x20 <= byte <= 0x2F and lead not in (0x3F,):
            # A second intermediate where DEC allows only one; a second final-looking byte for
            # `ESC ?` (VT52) lands here too — everything beyond is out of subset, ignore.
            return _State.ESCAPE_INTERMEDIATE
        if 0x30 <= byte <= 0x7E:
            if lead == 0x28:  # G0 designation
                self.screen.g0_special = byte == 0x30  # '0' special; 'B' and all others ASCII
            elif lead == 0x29:  # G1 designation
                self.screen.g1_special = byte == 0x30
            elif lead == 0x23 and byte == 0x38:  # ESC # 8 — DECALN
                self.screen.align_screen()
            # ESC ? F/G (VT52 alt keypad): no effect in this subset.
        if byte == 0x1B:
            return _State.ESCAPE
        if 0x18 <= byte <= 0x1F:
            return _State.GROUND
        self._esc_intermediate = None
        return _State.GROUND

    def _on_csi(self, byte: int, state: _State) -> _State:
        """Accumulate CSI parameter/intermediate bytes; dispatch at the final 0x40..0x7E."""
        if state is _State.CSI_ENTRY:
            if 0x3C <= byte <= 0x3F:  # < = > ? private markers
                self._intermediates.append(byte)
                return _State.CSI_PARAM
            if 0x20 <= byte <= 0x2F:  # intermediates (SP ! " # $ % & ' ( ) * + , - . /)
                self._intermediates.append(byte)
                if len(self._intermediates) > MAX_CSI_BYTES:
                    self._intermediates.clear()
                    return _State.CSI_IGNORE
                return _State.CSI_INTERMEDIATE
            if 0x30 <= byte <= 0x39 or byte in (0x3B, 0x3A):  # digits, ';' and ':' params
                self._params.append(byte)
                return _State.CSI_PARAM
            if 0x40 <= byte <= 0x7E:
                self._dispatch_csi(byte)
                return _State.GROUND
            if byte == 0x1B:
                return _State.ESCAPE
            if byte in _GROUND_CONTROLS:
                return _State.GROUND
            if byte < 0x20 or byte == 0x7F:
                self._execute_control(byte, self.screen)  # execute, stay in CSI
                return state
            # 0x80 and above: invalid inside a CSI. The sequence is abandoned (this byte and
            # the partial parameters are dropped); the byte itself is consumed, not printed —
            # a stream that puts raw UTF-8 where a parameter belongs is a corrupt sequence,
            # and half-printing its tail would be a second guess at what was meant.
            return _State.GROUND
        if state is _State.CSI_PARAM:
            if 0x30 <= byte <= 0x39 or byte in (0x3B, 0x3A):
                self._params.append(byte)
                if len(self._params) > MAX_CSI_BYTES:
                    self._params.clear()
                    return _State.CSI_IGNORE
                return state
            if 0x20 <= byte <= 0x2F:
                self._intermediates.append(byte)
                if len(self._intermediates) > MAX_CSI_BYTES:
                    self._intermediates.clear()
                    return _State.CSI_IGNORE
                return _State.CSI_INTERMEDIATE
            if 0x40 <= byte <= 0x7E:
                self._dispatch_csi(byte)
                return _State.GROUND
            if 0x3C <= byte <= 0x3F:  # a private marker mid-params: out of grammar
                self._invalid = True
                return state
            if byte == 0x1B:
                return _State.ESCAPE
            if byte in _GROUND_CONTROLS:
                return _State.GROUND
            if byte < 0x20 or byte == 0x7F:
                self._execute_control(byte, self.screen)
                return state
            return _State.GROUND
        # _State.CSI_INTERMEDIATE: intermediate bytes (SP, !, ", $ …) between params and the
        # final byte are legitimate (`CSI Ps SP q`, `CSI ! p`); numeric params arriving *after*
        # one violate the grammar and invalidate the sequence, xterm-style.
        if 0x20 <= byte <= 0x2F:
            self._intermediates.append(byte)
            if len(self._intermediates) > MAX_CSI_BYTES:
                self._intermediates.clear()
                return _State.CSI_IGNORE
            return state
        if 0x30 <= byte <= 0x39 or byte in (0x3A, 0x3B):
            self._invalid = True
            return state
        if 0x40 <= byte <= 0x7E:
            if not self._invalid:
                self._dispatch_csi(byte)
            return _State.GROUND
        if byte == 0x1B:
            return _State.ESCAPE
        if byte in _GROUND_CONTROLS:
            return _State.GROUND
        if byte < 0x20 or byte == 0x7F:
            self._execute_control(byte, self.screen)
            return state
        return _State.GROUND

    def _on_osc(self, byte: int) -> _State:
        if byte == 0x07:  # BEL terminates (the xterm-legacy form)
            self._dispatch_osc()
            return _State.GROUND
        if byte == 0x1B:  # ESC: could be the ST of `ESC \`
            return _State.OSC_ESC
        if not self._osc_oversize:
            self._osc.append(byte)
            if len(self._osc) > MAX_OSC_BYTES:
                # Past the documented bound: keep scanning for the terminator (framing stays
                # honest) but the sequence is now refused whole. The first 16 bytes stay held
                # so the event can still name its code — refusing the payload is not the same
                # as forgetting what was sent.
                self._osc_oversize = True
                del self._osc[16:]
        return _State.OSC_STRING

    def _on_string_escape(self, byte: int, had_payload: bool) -> _State:
        """ESC seen inside OSC/DCS: `\\` ends the sequence; a new `P`/`_`/`^`/`]`/`[` starts its
        own, discarding the old content; anything else is an ESC final with the string dropped."""
        if byte == 0x5C:  # backslash — the real ST
            if had_payload:
                self._dispatch_osc()
            return _State.GROUND
        if byte == 0x5B:  # [
            self._params.clear()
            self._intermediates.clear()
            self._invalid = False
            return _State.CSI_ENTRY
        if byte == 0x5D:  # ]
            self._osc.clear()
            self._osc_oversize = False
            return _State.OSC_STRING
        if byte in (0x50, 0x5F, 0x5E):  # P _ ^
            return _State.DCS_PASS
        if byte == 0x1B:
            return _State.ESCAPE
        # Any other byte: the string is abandoned and this byte is dispatched as the ESC's
        # own final (classic-receiver rule) — `ESC ] 0 ; x ESC 7` still means DECSC.
        return self._on_escape(byte)

    # -- CSI parameter parsing and dispatch ----------------------------------------------------------

    def _parse_params(self) -> list[list[int]] | None:
        """Split the raw parameter bytes into ';'-groups of ':'-segments. Returns `None` —
        "ignore this sequence" — on any documented limit violation (too many groups, a digit
        flood, or an over-large value)."""
        raw = bytes(self._params)
        groups: list[list[int]] = []
        if raw:
            for chunk in raw.split(b";"):
                segments: list[int] = []
                for part in chunk.split(b":"):
                    if part:
                        if len(part) > MAX_PARAM_DIGITS or not part.isdigit():
                            self._invalid = True
                            return None
                        value = int(part)
                        if value > MAX_PARAM_VALUE:
                            self._invalid = True
                            return None
                        segments.append(value)
                    else:
                        segments.append(-1)  # an empty segment: the group takes its default
                groups.append(segments)
            if len(groups) > MAX_CSI_GROUPS:
                return None
        return groups

    def _first(self, groups: list[list[int]], index: int, default: int) -> int:
        """First value of group `index`; empty/absent groups take `default`; sub-parameter
        groups (`:`) use their head for these simple ops."""
        if index >= len(groups):
            return default
        segment = groups[index]
        value = segment[0] if segment else -1
        return default if value < 0 else value

    def _dispatch_csi(self, final: int) -> None:
        groups = self._parse_params()
        invalid = self._invalid or groups is None
        # The CSI private-parameter bytes 0x3C..0x3F (`<` `=` `>` `?`) lead whole sequence
        # families. `?` is the DEC family (modes and `?6n`); the other three are the
        # xterm/DECALTACT keyboard-encoding family — `CSI > 4;2m` (modifyOtherKeys),
        # `CSI > c` (DA2), `CSI < ...M` (SGR mouse): recognised, deliberately unanswered and
        # inert. Never let one dispatch as a plain final — `CSI < 0;1;1M` must not execute DL.
        marker = bytes(b for b in self._intermediates if 0x3C <= b <= 0x3F)
        extra = bytes(b for b in self._intermediates if b < 0x30)
        self._params.clear()
        self._intermediates.clear()
        if invalid or groups is None:
            return  # over-limit or grammar-violating: ignored whole, per the documented bounds
        if 0x3F in marker:
            self._dispatch_csi_private(final, groups, extra)
            return
        if marker:
            return  # `>`/`<`/`=` family: inert, with the reasons in the subset table
        screen = self.screen
        count = self._first(groups, 0, 1)
        if final == 0x41:  # A CUU
            screen.move_cursor(-count, 0)
        elif final == 0x42:  # B CUD
            screen.move_cursor(count, 0)
        elif final == 0x43:  # C CUF
            screen.move_cursor(0, count)
        elif final == 0x44:  # D CUB
            screen.move_cursor(0, -count)
        elif final == 0x45:  # E CNL
            screen.cursor_next_line(count)
        elif final == 0x46:  # F CPL
            screen.cursor_preceding_line(count)
        elif final == 0x47:  # G HPA
            screen.set_cursor_col(self._first(groups, 0, 1) - 1)
        elif final == 0x48 or final == 0x66:  # H/f CUP / HPB
            screen.set_cursor(
                screen.resolve_origin_row(self._first(groups, 0, 1) - 1),
                self._first(groups, 1, 1) - 1,
            )
        elif final == 0x64:  # d VPA
            screen.set_cursor_row(self._first(groups, 0, 1) - 1)
        elif final == 0x53:  # S SU
            screen.scroll_up(count)
        elif final == 0x54:  # T SD
            screen.scroll_down(count)
        elif final == 0x4C:  # L IL
            screen.insert_lines(count)
        elif final == 0x4D:  # M DL
            screen.delete_lines(count)
        elif final == 0x40:  # @ ICH
            screen.insert_chars(count)
        elif final == 0x50:  # P DCH
            screen.delete_chars(count)
        elif final == 0x58:  # X ECH
            screen.erase_chars(count)
        elif final == 0x4A:  # J ED
            screen.erase_display(self._first(groups, 0, 0))
        elif final == 0x4B:  # K EL
            screen.erase_line(self._first(groups, 0, 0))
        elif final == 0x6D:  # m SGR
            self._sgr(groups)
        elif final == 0x72:  # r DECSTBM (inclusive, 1-based; empty = full screen)
            if len(groups) == 0:
                screen.set_scroll_region(0, screen.rows - 1)
            else:
                top = self._first(groups, 0, 1) - 1
                bottom = self._first(groups, 1, screen.rows) - 1
                screen.set_scroll_region(top, bottom)
        elif final == 0x67:  # g TBC
            mode = self._first(groups, 0, 0)
            if mode == 1:
                screen.set_tab_stop()
            elif mode == 2:
                screen.clear_tab_at_cursor()
            else:  # 0 and 3 both clear everything, per xterm's published TBT
                screen.clear_tab_stops()
        elif final == 0x68 or final == 0x6C:  # h/l ANSI modes
            on = final == 0x68
            for group in groups:
                value = group[0] if group else -1
                if value >= 0:
                    # Sub-parameters on a mode byte (colon form) are not in the subset: the
                    # head value decides, the tail is dropped — xterm agrees for these modes.
                    screen.set_ansi_mode(value, on)
        elif final == 0x73:  # s SCOSC (DECSLRM is out of subset — xterm vt52 reading)
            screen.save_cursor()
        elif final == 0x75:  # u SCORC
            screen.restore_cursor()
        elif final == 0x5A:  # Z CBT
            screen.tab_back()
        elif final == 0x6E and not extra:  # n DSR
            report = self._first(groups, 0, 0)
            if report == 5:
                screen.queue_response(b"\x1b[0n")
            elif report == 6:
                screen.queue_response(
                    b"\x1b[%d;%dR" % (screen.cursor_row + 1, screen.cursor_col + 1)
                )
        elif final == 0x63:  # c DA1 — recognised, deliberately unanswered (subset table)
            pass
        elif final == 0x70 and extra == b"!":  # DECSTR soft reset
            screen.soft_reset()
        # everything else: unknown CSI final, ignored — the subset table lists each one.

    def _dispatch_csi_private(self, final: int, groups: list[list[int]], extra: bytes) -> None:
        """`CSI ? ...` — DEC private modes plus the handful of private queries the subset
        recognises. Modes outside `TRACKED_DEC_MODES` fall through `set_mode` into no-op."""
        screen = self.screen
        if final == 0x68 or final == 0x6C:  # h / l
            on = final == 0x68
            for group in groups:
                value = group[0] if group else -1
                if value >= 0:
                    screen.set_mode(value, on)
        elif final == 0x6E and not extra:  # CSI ? 6 n: CPR with region-relative answer
            report = self._first(groups, 0, 0)
            if report == 6:
                row = screen.cursor_row
                if screen.origin_mode:
                    row -= screen.scroll_top
                screen.queue_response(b"\x1b[?%d;%dR" % (row + 1, screen.cursor_col + 1))
        # `CSI ? c`, `CSI ? Ps s/u`, DECSCUSR (`CSI Ps SP q`) and friends: recognised, ignored,
        # documented as unanswered in the subset table.

    # -- SGR ------------------------------------------------------------------------------------------

    def _sgr(self, groups: list[list[int]]) -> None:
        """The rendition writer. Codes beyond the subset (53 overline, the 10-19/20/50 fonts)
        are ignored code-by-code, xterm-style; an extended-colour parameter that violates its own
        grammar drops the *rest of the sequence* (what came before it stands — the model must never
        half-apply a colour). `58`/`68` (underline foreground/background colour) are NOT in the
        code-by-code group: they share `38`/`48`'s argument grammar (P12), consuming `;5;n`/`;2;r;g;b`
        and applying nothing the cell model stores — see the branch below."""
        if not groups:
            groups = [[0]]  # bare `CSI m` is SGR 0: full reset, ECMA-48 and xterm alike
        pen = self.screen.pen
        index = 0
        while index < len(groups):
            group = groups[index]
            code = self._first(groups, index, 0)
            index += 1
            if len(group) > 1:
                # Colon form: `38:5:n`, `48:2:r:g:b`, `4:3`... consume the group whole.
                result = self._sgr_colon(pen, group)
                if result is None:
                    break
                pen = result
                continue
            if code == 0:
                pen = RESET
            elif code == 1:
                pen = pen.with_style(BOLD, True)
            elif code == 2:
                pen = pen.with_style(DIM, True)
            elif code == 3:
                pen = pen.with_style(ITALIC, True)
            elif code == 4:
                pen = pen.with_style(UNDERLINE, True)
            elif code in (5, 6):
                pen = pen.with_style(BLINK, True)
            elif code == 7:
                pen = pen.with_style(REVERSE, True)
            elif code == 8:
                pen = pen.with_style(INVISIBLE, True)
            elif code == 9:
                pen = pen.with_style(STRIKE, True)
            elif code == 21:  # ECMA-48 double-underline; xterm legacy reads it as bold-off
                pen = pen.with_style(BOLD, False)
            elif code == 22:
                pen = pen.with_style(BOLD | DIM, False)
            elif code == 23:
                pen = pen.with_style(ITALIC, False)
            elif code == 24:
                pen = pen.with_style(UNDERLINE, False)
            elif code == 25:
                pen = pen.with_style(BLINK, False)
            elif code == 27:
                pen = pen.with_style(REVERSE, False)
            elif code == 28:
                pen = pen.with_style(INVISIBLE, False)
            elif code == 29:
                pen = pen.with_style(STRIKE, False)
            elif 30 <= code <= 37:
                pen = pen.with_fg(code - 30)
            elif code == 38:
                pen, stop = self._sgr_extended(pen, groups, index, foreground=True)
                if stop is None:
                    break
                index = stop
            elif code == 39:
                pen = pen.with_fg(DEFAULT)
            elif 40 <= code <= 47:
                pen = pen.with_bg(code - 40)
            elif code == 48:
                pen, stop = self._sgr_extended(pen, groups, index, foreground=False)
                if stop is None:
                    break
                index = stop
            elif code == 49:
                pen = pen.with_bg(DEFAULT)
            elif code in (58, 68):
                # Underline foreground (58) / background (68) colour — the extended-colour family
                # §11-P10 records as "skipped, following codes still apply". xterm's rule is the
                # argument grammar, not the effect: `58`/`68` *consume* their `;5;n` / `;2;r;g;b`
                # arguments and apply nothing the cell model can store. Consuming them is the whole
                # point — `38`/`48` already do — because a program that asks for an underline colour
                # (Neovim's `guisp`, kitty undercurl) sends `CSI 58 ; 5 ; n ; … m`, and dropping the
                # lead without the tail mis-reads `n` as SGR blink/italic/dim on *every following
                # cell*: the exact corruption class the recorded htop stream caught for `> 4 ; 2 m`.
                # The colon form (`58:5:n`) already routes through `_sgr_colon` and returns the pen
                # unchanged; this closes its semicolon sibling. Malformed args drop the rest of the
                # sequence, identical to `38`/`48` — one grammar, one refusal rule.
                _, stop = self._sgr_extended(pen, groups, index, foreground=False, discard=True)
                if stop is None:
                    break
                index = stop
            elif 90 <= code <= 97:
                pen = pen.with_fg(code - 90 + 8)
            elif 100 <= code <= 107:
                pen = pen.with_bg(code - 100 + 8)
            # else: unknown code — ignored.
        self.screen.pen = pen

    def _sgr_extended(self, pen, groups, index, *, foreground: bool, discard: bool = False):
        """`38;5;n` / `48;2;r;g;b` (semicolon form): consume following groups as arguments.

        `discard=True` runs the *same* consume-and-validate walk but returns the pen unchanged —
        the underline-colour family (`58`/`68`), which has no cell-model slot to write into. The
        grammar and the malformed-args-drop-the-rest rule are shared on purpose: one argument
        shape, one refusal behaviour, seen from the apply and the ignore side."""
        kind = self._first(groups, index, -1) if index < len(groups) else -1
        if kind is None or kind < 0:
            return pen, None
        if kind == 5:
            value = self._first(groups, index + 1, -1)
            if value < 0 or value > 255:
                return pen, None
            if discard:
                return pen, index + 2
            new = pen.with_fg(value) if foreground else pen.with_bg(value)
            return new, index + 2
        if kind == 2:
            parts = []
            for offset in (1, 2, 3):
                value = self._first(groups, index + offset, -1)
                if value < 0 or value > 255:
                    return pen, None
                parts.append(value)
            if discard:
                return pen, index + 4
            colour = rgb(parts[0], parts[1], parts[2])
            new = pen.with_fg(colour) if foreground else pen.with_bg(colour)
            return new, index + 4
        return pen, None

    def _sgr_colon(self, pen, group):
        """The colon-subparameter form: only the colour families are claimed; `4:3` (curly)
        and friends are ignored whole-group, exactly as they were sent to an xterm that has
        `directColor` off for that mode."""
        code = group[0]
        if code in (38, 48) and len(group) >= 3 and group[1] == 5:
            value = group[2]
            if 0 <= value <= 255:
                return pen.with_fg(value) if code == 38 else pen.with_bg(value)
            return None
        if code in (38, 48) and len(group) >= 5 and group[1] == 2:
            r, g, b = group[2], group[3], group[4]
            if all(0 <= part <= 255 for part in (r, g, b)):
                colour = RGB_TAG | (r << 16) | (g << 8) | b
                return pen.with_fg(colour) if code == 38 else pen.with_bg(colour)
            return None
        return pen  # ignored, but does not abort the sequence

    # -- OSC dispatch -------------------------------------------------------------------------

    def _dispatch_osc(self) -> None:
        raw = bytes(self._osc)
        self._osc.clear()
        screen = self.screen
        if self._osc_oversize:
            self._osc_oversize = False
            code = _osc_code(raw)
            screen.handle_osc_oversize(code)
            return
        text = raw.decode("utf-8", "replace")
        code, payload = _osc_split(text)
        screen.handle_osc(code, payload)


def _osc_code(raw: bytes) -> int | None:
    """The leading decimal code of an OSC payload, from the raw bytes (oversize path)."""
    digits = bytearray()
    for byte in raw:
        if 0x30 <= byte <= 0x39:
            digits.append(byte)
        else:
            break
    if not digits:
        return None
    value = int(digits)
    return value if value <= MAX_PARAM_VALUE else None


def _osc_split(text: str) -> tuple[int | None, str]:
    """Split `Ps ; Pt`: the code is the digits before the first ';' (xterm's rule). A payload
    with no ';' — or a non-numeric head — has no code: the whole string is the data."""
    semicolon = text.find(";")
    if semicolon < 0:
        return None, text
    head = text[:semicolon]
    if head.isdigit():
        return int(head), text[semicolon + 1 :]
    return None, text


__all__ = [
    "MAX_CSI_BYTES",
    "MAX_CSI_GROUPS",
    "MAX_OSC_BYTES",
    "MAX_PARAM_DIGITS",
    "MAX_PARAM_VALUE",
    "Parser",
    "TERM",
]
