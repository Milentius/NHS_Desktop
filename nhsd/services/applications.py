"""Discovered `.desktop` applications (§11 P16: services/applications.py).

The desktop reads the machine: the system's desktop-entry files become *runtime data* the
Applications palette provider can offer — never registry entries (§3 keeps the P3 registry the
sole source for first-party apps), never plugins (§13's entry-point item stays parked), and never
executed by the act of looking at them. **Discovery, parsing and indexing run no program of any
kind**; the `Exec` field is parsed into a token template here and becomes an argv only at launch
time, in the caller's hands (§9: argv lists, no shell, no interpolation).

The documented supported subset (§11 P16):

* **Keys read** — `Name`, `Exec`, `TryExec`, `Icon`, `Categories`, `Terminal`, `NoDisplay`,
  `Hidden`, inside the `[Desktop Entry]` group only. Every other key and every other group
  (`[Desktop Action …]`, translations, hints) is harmless and ignored. The parser is tolerant
  and `.desktop`-aware, not INI-strict: comments, stray section headers, whitespace, duplicate
  keys (last occurrence *within the group* wins) and malformed lines degrade to counted
  warnings, never exceptions. UTF-8 is required (§9: invalid bytes are an encoding fact, not a
  crash). Files are size-capped reads — §9's "every `open()` is bounded" rule.
* **Skip rules** — `Hidden=true` / `NoDisplay=true` never surface; missing or empty `Name`/`Exec`
  never surface; a `TryExec` that is not a runnable program skips the entry (silently — a
  *reference* that the binary is absent is an ordinary desktop fact, not a malformed file), and
  the `TryExec` value is itself never executed. A relative path containing a slash (undefined
  per spec) is treated as not runnable.
* **Duplicates** — the desktop id is the filename minus `.desktop`. Precedence follows the
  desktop-file convention: the user directory (`$XDG_DATA_HOME/applications`, default
  `~/.local/share/applications`) first, then `$XDG_DATA_DIRS` in listed order (default
  `/usr/local/share:/usr/share`); the first root that holds an id wins, so a user override
  shadows the system entry and the palette never shows the same id twice. Results are sorted
  by (casefolded name, id) — a stable, host-order-independent listing.
* **`Exec` field codes** — see `parse_exec`/`expand_exec`: the spec's quoting/escape subset, the
  supported codes, and the removal of the deprecated ones. Field-code expansion happens at
  launch time with the values NHSD actually has; file/URL placeholders with no launch context
  are **removed from argv** (the spec's own rule) — NHSD never invents a target path and never
  reinterprets a URL as anything but a data argument.

Everything below treats the file's contents as untrusted input (§9): names are control-stripped
for display, argument vectors are built as data lists, and no parsed text is ever evaluated,
interpolated into a command string, or handed to a shell. Warnings about malformed entries are
deduplicated per (path, reason) and capped so a broken file on a repeatedly-rescanned directory
cannot flood either the log or the notification history; a single broken entry never costs the
desktop a valid application, and never aborts a scan.
"""

from __future__ import annotations

import logging
import os
import shutil
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional, Sequence, Union

from nhsd.util import paths
from nhsd.util.text import fit, strip_control

LOG = logging.getLogger("nhsd.applications")

#: The XDG data directories used when `$XDG_DATA_DIRS` is unset, empty or wholly invalid
#: (the desktop-entry spec's own default; §11 P16's "standard default when unset or empty").
DEFAULT_DATA_DIRS: tuple[str, ...] = ("/usr/local/share", "/usr/share")

#: Where desktop entry files live inside each data directory.
APPLICATIONS_SUBDIR = "applications"

#: §9: every `open()` on a path the filesystem handed us is bounded. Desktop files are small;
#: one over this cap is ignored with a warning rather than parsed off a cliff.
MAX_FILE_BYTES = 128 * 1024

#: Display bounds (§8: bounded everything). Names reach the palette; icons reach `%i`.
MAX_NAME_CHARS = 120
MAX_ICON_CHARS = 256

#: Discovery bounds: one directory level per root, a hard entry ceiling, and a hard argv
#: ceiling — a field-code storm fails the *entry*, never the desktop.
MAX_ARGS = 128
MAX_APPS = 4096
MAX_MALFORMED_LINES_NOTED = 3

#: The warning ledger is deduplicated per (path, reason) and bounded: past this many distinct
#: keys the memory is released and keys may warn once again. The bound is the point — a
#: rescanned directory must not accumulate warnings without end (§8).
MAX_WARNED_KEYS = 512

#: The desktop-entry spec's only recognised backslash escapes.
_ESCAPE_CHARS = frozenset(" \t\n\r\\'\"~")

#: Word separators for the exec grammar (ASCII whitespace, as the spec defines it).
_WHITESPACE = " \t\n\r"


class FieldCode(Enum):
    """The `Exec` field codes, as token templates store them (§11 P16's documented subset).

    A plain `Enum`, deliberately **not** a `str`-mixin: a member that *is* a string would pass
    every `isinstance(piece, str)` literal check in the expander below and silently join its
    letter into an argument (measured, during this phase, before the tests existed — exactly
    the class of defect the "field code must never leak as data" rule exists to catch).

    `%f`/`%F` (file / file list), `%u`/`%U` (URL / URL list), `%i` (the `--icon <name>` pair,
    only when `Icon` is a bare icon name), `%c` (the entry's name), `%k` (the desktop file
    path), and the deprecated `%d %D %n %N %v %m`, which expand to nothing per spec.
    """

    FILE = "f"
    FILES = "F"
    URL = "u"
    URLS = "U"
    ICON = "i"
    NAME = "c"
    ENTRY = "k"
    # Deprecated (spec: "should be removed from the Exec field"); kept as recognised codes so
    # they drop cleanly instead of rejecting an otherwise-launchable legacy entry.
    DIR = "d"
    DIRS = "D"
    SHORT_NAME = "n"
    SHORT_NAMES = "N"
    VERSION = "v"
    OLD_VARS = "m"


#: Single-value codes are the only ones allowed to sit *inside* a larger quoted token —
#: they expand to at most one argument and cannot split or multiply it.
_JOINABLE_CODES = frozenset(
    {FieldCode.FILE, FieldCode.URL, FieldCode.NAME, FieldCode.ENTRY}
)
_CODE_LETTERS = {letter: code for letter, code in ((f.value, f) for f in FieldCode)}

Piece = Union[str, FieldCode]
Token = tuple[Piece, ...]


class ExecError(ValueError):
    """The `Exec` value is not a launchable argv template (§9: reject, never interpret)."""


def parse_exec(value: str) -> tuple[Token, ...]:
    """Turn an `Exec` field into a token template — **data, never a command string** (§9).

    Grammar (desktop-entry spec, implemented here): tokens separated by ASCII whitespace;
    single and double quotes group a token, and the spec's eight backslash escapes work inside
    and outside them; field codes are recognised *inside quotes too* and expand as whole
    arguments (the quotes around a code are removed, its value is never re-tokenised, and a
    multi-argument or list code inside a larger token is a malformed construct we reject rather
    than guess about). `%%` is a literal percent. Backslash before anything outside the escape
    set, an unterminated quote, a trailing bare `%`, an unknown field code, a program token
    that is not one bare literal, or more than `MAX_ARGS` tokens all raise `ExecError` — the
    documented, predictable refusal of every unsupported construct.

    No environment expansion, no tilde expansion, no command substitution happens here, ever:
    `$HOME`, `$(id)`, backticks, `;`, `|`, `*` and friends are literal characters of arguments.
    """
    text = value.strip()
    if not text:
        raise ExecError("Exec is empty")
    tokens: list[Token] = []
    parts: list[Piece] = []
    buf: list[str] = []

    def flush_literal() -> None:
        if buf:
            parts.append("".join(buf))
            buf.clear()

    def flush_token() -> None:
        flush_literal()
        if parts:
            tokens.append(tuple(parts))
            parts.clear()

    def read_escape(raw: str, index: int) -> int:
        """Consume `\\x` at `raw[index]`; return the new index. Raises outside the escape set."""
        if index + 1 >= len(raw):
            raise ExecError("Exec ends with a trailing backslash")
        nxt = raw[index + 1]
        if nxt not in _ESCAPE_CHARS:
            raise ExecError(f"invalid escape \\{nxt}")
        buf.append(nxt)
        return index + 2

    def read_code(raw: str, index: int) -> int:
        """Consume a `%` sequence at `index`; return the new index."""
        if index + 1 >= len(raw):
            raise ExecError("Exec ends with a bare %")
        nxt = raw[index + 1]
        if nxt == "%":
            buf.append("%")
            return index + 2
        code = _CODE_LETTERS.get(nxt)
        if code is None:
            raise ExecError(f"unknown field code %{nxt}")
        flush_literal()
        parts.append(code)
        return index + 2

    i, n = 0, len(text)
    while i < n:
        char = text[i]
        if char in _WHITESPACE:
            flush_token()
            i += 1
        elif char == "%":
            i = read_code(text, i)
        elif char == "\\":
            i = read_escape(text, i)
        elif char == '"':
            i += 1
            while True:
                if i >= n:
                    raise ExecError("unterminated double quote")
                inner = text[i]
                if inner == '"':
                    i += 1
                    break
                if inner == "\\":
                    i = read_escape(text, i)
                elif inner == "%":
                    i = read_code(text, i)
                else:
                    buf.append(inner)
                    i += 1
        elif char == "'":
            i += 1
            while True:
                if i >= n:
                    raise ExecError("unterminated single quote")
                inner = text[i]
                if inner == "'":
                    i += 1
                    break
                # §11 P16: field codes are codes even inside quotes (spec: they must be
                # "considered field codes and not quotes"); every other byte is literal —
                # backslash included, as the shell's single quotes mean it.
                if inner == "%":
                    i = read_code(text, i)
                else:
                    buf.append(inner)
                    i += 1
        else:
            buf.append(char)
            i += 1
    flush_token()
    if not tokens:
        raise ExecError("Exec names no program")
    first = tokens[0]
    if len(first) != 1 or not isinstance(first[0], str):
        # The program word must be one bare literal: an interpolated or code-led argv[0] is a
        # construct we will not execute ("never turn one argument into multiple").
        raise ExecError("the program name must be a bare literal")
    if len(tokens) > MAX_ARGS:
        raise ExecError(f"more than {MAX_ARGS} arguments")
    for token in tokens:
        if len(token) > 1:
            for piece in token:
                if isinstance(piece, FieldCode) and piece not in _JOINABLE_CODES:
                    raise ExecError(f"%{piece.value} must be a whole argument")
    return tuple(tokens)


def expand_exec(
    tokens: Sequence[Token],
    *,
    name: str,
    desktop_file: Path,
    icon: str,
    files: Sequence[str] = (),
    urls: Sequence[str] = (),
) -> Optional[tuple[str, ...]]:
    """Instantiate a token template into the argv a launcher may exec (§11 P16's launch step).

    The launch context is what NHSD actually has: a palette launch supplies **no** files and
    no URLs, and the spec's rule then is removal — `%f`/`%F`/`%u`/`%U` leave the argv instead
    of conjuring a target, and an entry whose expansion leaves no program is refused as
    `None`, never launched wrongly. `%c` and `%k` each stay one whole argument whatever they
    contain; `%i` expands to the two-argument `--icon <name>` pair only when `Icon` is a bare
    themed name (a path icon expands to nothing, per spec); the deprecated codes expand to
    nothing. The result is capped at `MAX_ARGS` arguments — a template that could produce an
    unbounded vector yields `None` instead of one.
    """
    args: list[str] = []
    for token in tokens:
        if len(token) == 1 and isinstance(token[0], FieldCode):
            code = token[0]
            if code is FieldCode.FILE:
                if files:
                    args.append(str(files[0]))
            elif code is FieldCode.FILES:
                args.extend(str(item) for item in files)
            elif code is FieldCode.URL:
                if urls:
                    args.append(str(urls[0]))
            elif code is FieldCode.URLS:
                args.extend(str(item) for item in urls)
            elif code is FieldCode.ICON:
                if icon and "/" not in icon:
                    args.append("--icon")
                    args.append(icon)
            elif code is FieldCode.NAME:
                args.append(name)
            elif code is FieldCode.ENTRY:
                args.append(str(desktop_file))
            # else: a deprecated code — expands to nothing (spec).
        else:
            joined = "".join(
                _inline_value(piece, name=name, desktop_file=desktop_file, files=files, urls=urls)
                for piece in token
            )
            if joined:
                args.append(joined)
        # The bound holds for *every* token shape — including a `%F`/`%U` given a long list:
        # a huge context must refuse (None), never launch an unbounded vector (§11 P16).
        if len(args) > MAX_ARGS:
            return None
    if not args:
        return None
    return tuple(args)


def _inline_value(
    piece: Piece,
    *,
    name: str,
    desktop_file: Path,
    files: Sequence[str],
    urls: Sequence[str],
) -> str:
    """The one-argument value of a *joinable* piece inside a larger token (never a second arg).

    `parse_exec` guarantees only the single-value codes (`%f %u %c %k`) reach a mixed token, and
    each stands for exactly one value here; with no launch context `%f`/`%u` contribute nothing,
    so `"file=%f"` without a file becomes the literal `"file="` rather than fabricating a path.
    """
    if isinstance(piece, str):
        return piece
    if piece is FieldCode.FILE:
        return str(files[0]) if files else ""
    if piece is FieldCode.URL:
        return str(urls[0]) if urls else ""
    if piece is FieldCode.NAME:
        return name
    if piece is FieldCode.ENTRY:
        return str(desktop_file)
    return ""  # unreachable for parsed templates (deprecated/`%i`/`%F`/`%U` must be whole args)


#: Glyph mapping for the `Icon` field (§11 P16: "a glyph only — no image decoding"). Substring
#: rules over the icon name first, then the categories; first match wins, so the specific
#: families are listed before the generic ones. The values are ordinary printable characters
#: the palette already renders; nothing here opens a file or guesses a theme lookup.
_GLYPH_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("terminal", "console", "shell"), "▸_"),
    (("text-editor", "wordprocessor", "editor", "code", "ide", "write", "gedit", "vim"), "✎"),
    (("file", "archiv", "package"), "▤"),
    (("browser", "web", "internet", "mail", "email", "news"), "◍"),
    (("setting", "config", "preference", "system"), "⚙"),
    (("media", "player", "audio", "video", "music", "photo", "image", "gimp"), "♫"),
    (("game",), "♠"),
    (("help",), "?"),
    (("calculator",), "="),
)
DEFAULT_GLYPH = "◇"


def icon_glyph(icon: str, categories: Sequence[str], terminal: bool) -> str:
    """Map an `Icon` name and the entry's categories onto one text glyph (§10: no pillow)."""
    haystack = " ".join((icon.casefold(), " ".join(categories).casefold()))
    for needles, glyph in _GLYPH_RULES:
        if any(needle in haystack for needle in needles):
            return glyph
    if terminal:
        return "▸_"
    return DEFAULT_GLYPH


@dataclass(frozen=True)
class DesktopApp:
    """One discovered application — the well-defined representation the UI is handed.

    `tokens` is the parsed `Exec` *template*; the argv is produced per launch by `argv()`
    (never cached: expansion is launch-context data, §11 P16). Frozen because a palette hit
    and a launch must describe the same entry, and runtime discovery data is still data.
    """

    desktop_id: str
    path: Path
    name: str
    icon: str
    glyph: str
    categories: tuple[str, ...]
    terminal: bool
    tokens: tuple[Token, ...]

    def argv(
        self, *, files: Sequence[str] = (), urls: Sequence[str] = ()
    ) -> Optional[tuple[str, ...]]:
        """The launch vector with this context, or `None` when none exists safely (§9)."""
        return expand_exec(
            self.tokens,
            name=self.name,
            desktop_file=self.path,
            icon=self.icon,
            files=files,
            urls=urls,
        )

    @property
    def palette_label(self) -> str:
        """Display text for the palette: the glyph, then the (bounded, sanitised) name."""
        return f"{self.glyph} {self.name}"

    @property
    def help_text(self) -> str:
        """What says "external/system application" in the palette (§11 P16's gate)."""
        return f"system app · {self.desktop_id}"


# -- parsing one desktop file --------------------------------------------------------


def _is_runnable_program(value: str) -> bool:
    """Can `TryExec` name a runnable program *without* executing anything (§11 P16)?

    A slash means a path: absolute paths are checked for being a runnable file, and a relative
    path — undefined territory per spec — is not. No slash means a NAME: resolve it through
    `PATH` semantics (`shutil.which`, the same resolver the launcher's pre-flight uses).
    """
    if not value:
        return False
    if "/" in value:
        candidate = Path(value)
        if not candidate.is_absolute():
            return False
    else:
        found = shutil.which(value)
        if found is None:
            return False
        candidate = Path(found)
    try:
        return candidate.is_file() and os.access(candidate, os.X_OK)
    except OSError:  # pragma: no cover - a filesystem that will not answer about a path
        return False


#: The one external-terminal wrapper whose entries this desktop must get right (§11 P23, item E):
#: Debian's alternatives name. Distro entries that want a terminal for a console program are
#: supposed to say `Terminal=true` (P16 routes those to NHSD's own terminal); a real-world
#: subset — the RadxaOS `rsetup.desktop` on this box being the named case — instead bake the
#: wrapper into `Exec` as `x-terminal-emulator -e <program> …`. On a headless SSH host the
#: wrapper is absent or X-bound: the entry then either opens an unrelated terminal or dies
#: with an opaque spawn failure, while the program itself is an ordinary interactive command.
TERMINAL_WRAPPERS: frozenset[str] = frozenset({"x-terminal-emulator"})


def terminal_wrapper_payload(argv: Sequence[str]) -> Optional[tuple[str, ...]]:
    """§11 P23: read a terminal-wrapper `Exec` as the terminal request it *is*.

    Returns the wrapped program's argv when `argv` names a known external-terminal wrapper
    invoked with its exec-the-rest argument (`x-terminal-emulator -e rsetup`, the documented
    Debian idiom), else `None` — ordinary GUI entries are untouched. Pure argv shaping:
    nothing is resolved through `PATH`, checked, or executed here; the caller hands the
    returned list to the desktop's *existing* `Terminal=true` door
    (`apps/registry.launch_application` → `terminal.create_with_argv` → `launch_pty`), so an
    interactive command runs in NHSD's own terminal instead of an unrelated emulator or an
    opaque failure. The wrapper's own option arguments before `-e` are dropped with it —
    they configured an emulator that never runs; everything after `-e` is the program and
    its arguments, taken as data (no shell, no `-e`-less guessing, §9).
    """
    if not argv:
        return None
    program = argv[0].rsplit("/", 1)[-1]
    if program not in TERMINAL_WRAPPERS:
        return None
    for index in range(1, len(argv)):
        if argv[index] == "-e":
            payload = tuple(argv[index + 1:])
            return payload or None  # `-e` with nothing after it asks for nothing: leave it
    return None


def _read_limited(path: Path) -> Optional[bytes]:
    """Read at most `MAX_FILE_BYTES` (§9's size cap); `None` when the file cannot be read."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        return None
    if len(data) > MAX_FILE_BYTES:
        return None
    return data


def parse_desktop_file(path: Path) -> tuple[Optional[DesktopApp], list[str]]:
    """Parse one `.desktop` file into a `DesktopApp`, or explain why it is not one.

    Never raises for a bad file — that is §6/§9's degrade rule: the result is `(None, reasons)`
    and valid entries in the same directory are completely unaffected. The parse is tolerant by
    design: line-based, comments skipped, section headers tracked (only `[Desktop Entry]` keys
    count; keys before any header are taken as Desktop Entry, which keeps header-less files
    readable), a line without `=` is counted and ignored, and a repeated key inside the group
    resolves last-wins (an `Exec` in a *different* group — the usual desktop-action shape — is
    a different group and never overwrites the main one).
    """
    reasons: list[str] = []
    shown = strip_control(paths.shorten(path))
    data = _read_limited(path)
    if data is None:
        if path.is_file():
            return None, [f"{shown}: too large or unreadable — ignored"]
        return None, [f"{shown}: cannot be read — ignored"]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, [f"{shown}: not valid UTF-8 — ignored"]

    values: dict[str, str] = {}
    group: Optional[str] = None  # None: not seen a header yet (tolerated as Desktop Entry)
    malformed = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("["):
            end = stripped.find("]")
            group = stripped[1:end] if end > 0 else None
            continue
        if group not in (None, "Desktop Entry"):
            continue  # another group's key: harmless, and *not* our subset
        key, sep, raw_value = stripped.partition("=")
        if not sep:
            malformed += 1
            continue
        key = key.strip()
        if not key:
            malformed += 1
            continue
        values[key] = raw_value.strip()  # last occurrence within the group wins (documented)
    if malformed:
        reasons.append(
            f"{shown}: {min(malformed, MAX_MALFORMED_LINES_NOTED)}"
            f"{'+' if malformed > MAX_MALFORMED_LINES_NOTED else ''} malformed line(s) ignored"
        )

    if _bool_value(values.get("Hidden")) or _bool_value(values.get("NoDisplay")):
        return None, reasons  # a deliberate skip, not a warning-worthy failure
    name = strip_control(values.get("Name", "")).strip()
    if not name:
        reasons.append(f"{shown}: no Name — ignored")
        return None, reasons
    exec_value = values.get("Exec", "").strip()
    if not exec_value:
        reasons.append(f"{shown}: no Exec — ignored")
        return None, reasons
    try:
        tokens = parse_exec(exec_value)
    except ExecError as error:
        reasons.append(f"{shown}: Exec rejected ({strip_control(str(error))})")
        return None, reasons
    try_exec = values.get("TryExec", "").strip()
    if try_exec and not _is_runnable_program(try_exec):
        # The referenced binary is simply not installed: §11 P16 says skip, silently.
        LOG.debug("desktop entry %s: TryExec %r is not runnable — skipped", path, try_exec)
        return None, reasons
    icon = strip_control(values.get("Icon", ""))[:MAX_ICON_CHARS].strip()
    categories = tuple(
        part.strip() for part in values.get("Categories", "").split(";") if part.strip()
    )
    terminal = _bool_value(values.get("Terminal"))
    return (
        DesktopApp(
            desktop_id=path.name[: -len(".desktop")] if path.name.endswith(".desktop") else path.name,
            path=path,
            name=fit(name, MAX_NAME_CHARS),
            icon=icon,
            glyph=icon_glyph(icon, categories, terminal),
            categories=categories,
            terminal=terminal,
            tokens=tokens,
        ),
        reasons,
    )


def _bool_value(raw: Optional[str]) -> bool:
    """The desktop entry's boolean spelling (`true`/`false`, case-insensitive); other is false."""
    return (raw or "").strip().lower() == "true"


# -- discovery -----------------------------------------------------------------------


def user_applications_dir() -> Path:
    """`$XDG_DATA_HOME/applications`, default `~/.local/share/applications` (§11 P16)."""
    raw = os.environ.get("XDG_DATA_HOME", "")
    base = Path(raw) if raw and os.path.isabs(raw) else paths.home_dir() / ".local" / "share"
    return base / APPLICATIONS_SUBDIR


def data_applications_dirs(data_dirs: Optional[Sequence[str]] = None) -> list[Path]:
    """The system roots: each entry of `$XDG_DATA_DIRS` plus `applications`.

    Non-absolute parts are dropped (§6's rule for every XDG variable), and an unset, empty or
    wholly-invalid value falls back to `DEFAULT_DATA_DIRS`. `data_dirs` overrides the variable
    for callers and tests that want an explicit list.
    """
    if data_dirs is None:
        parts = [
            part
            for part in os.environ.get("XDG_DATA_DIRS", "").split(":")
            if part and os.path.isabs(part)
        ]
    else:
        parts = [part for part in data_dirs if part and os.path.isabs(part)]
    return [Path(part) / APPLICATIONS_SUBDIR for part in (parts or list(DEFAULT_DATA_DIRS))]


def application_roots(data_dirs: Optional[Sequence[str]] = None) -> tuple[Path, ...]:
    """The search roots, highest precedence first: user directory, then each data directory.

    Deduplicated on the written absolute path, order preserved — the same directory spelled
    twice cannot shadow itself.
    """
    candidates = [user_applications_dir(), *data_applications_dirs(data_dirs)]
    seen: set[str] = set()
    roots: list[Path] = []
    for root in candidates:
        key = str(paths.absolute(root))
        if key in seen:
            continue
        seen.add(key)
        roots.append(root)
    return tuple(roots)


@dataclass(frozen=True)
class Discovery:
    """One completed scan: the launchable entries, the warnings, and the roots that held them."""

    apps: tuple[DesktopApp, ...]
    warnings: tuple[str, ...]
    roots: tuple[Path, ...]
    files_read: int = 0


def discover(data_dirs: Optional[Sequence[str]] = None) -> Discovery:
    """Scan the desktop-entry roots for launchable applications. Never raises (§6's degrade).

    Bounded by construction: exactly one directory level per root (menu subtrees are P16's
    documented non-goal), the names sorted for determinism, the first root holding an id wins
    (a user override shadows a system entry, and no desktop id appears twice), at most
    `MAX_APPS` entries, and every per-file failure collected into a warning while the good
    files keep coming. Nothing here executes anything.
    """
    roots = application_roots(data_dirs)
    apps: dict[str, DesktopApp] = {}
    warnings: list[str] = []
    files_read = 0
    capped = False
    for root in roots:
        try:
            names = sorted(
                entry.name
                for entry in os.scandir(root)
                if entry.name.endswith(".desktop") and entry.is_file()
            )
        except OSError:
            continue  # a missing or unreadable root is an ordinary desktop fact (§11 P16)
        for name in names:
            desktop_id = name[: -len(".desktop")]
            if desktop_id in apps:
                continue  # a higher-precedence root already claimed this id: not even parsed
            path = root / name
            files_read += 1
            app, reasons = parse_desktop_file(path)
            warnings.extend(reasons)
            if app is None:
                continue
            if len(apps) >= MAX_APPS:
                capped = True
                break
            apps[desktop_id] = app
        if capped:
            break
    if capped:
        warnings.append(f"more than {MAX_APPS} desktop entries — the rest were not indexed")
    ordered = tuple(
        sorted(apps.values(), key=lambda app: (app.name.casefold(), app.desktop_id))
    )
    return Discovery(apps=ordered, warnings=tuple(warnings), roots=roots, files_read=files_read)


# -- the service ----------------------------------------------------------------------


class ApplicationService:
    """The desktop's cache of discovered applications (§11 P16).

    Pure data and a synchronous scan: the *caller* decides where the work runs (the shell
    refreshes it on a thread at mount, §8), and the palette provider only ever reads the cache
    — no keystroke rescans the filesystem. Absent from a test desktop unless one is handed in
    (the P7 `session_service` convention), which is what keeps the suite off the host's real
    `/usr/share/applications`.
    """

    def __init__(self, *, data_dirs: Optional[Sequence[str]] = None) -> None:
        self._data_dirs = data_dirs
        self._apps: tuple[DesktopApp, ...] = ()
        self._pending: list[str] = []
        self._warned: set[str] = set()
        self.scanned = False
        self.last_files_read = 0
        self.last_seconds = 0.0

    @property
    def apps(self) -> tuple[DesktopApp, ...]:
        """The current cache — empty until the first refresh, which is a *normal* state."""
        return self._apps

    def refresh(self) -> tuple[DesktopApp, ...]:
        """Rescan the roots, swap the cache atomically, and ledger the warnings (§8, §6).

        Warnings deduplicate per (path, reason) across refreshes — a still-broken file on the
        second scan says nothing new — and the ledger itself is bounded at `MAX_WARNED_KEYS`.
        """
        started = time.monotonic()
        result = discover(self._data_dirs)
        self._apps = result.apps
        self.scanned = True
        self.last_files_read = result.files_read
        self.last_seconds = time.monotonic() - started
        LOG.info(
            "applications: scanned %d file(s) from %d root(s), %d launchable in %.1f ms",
            result.files_read, len(result.roots), len(result.apps), self.last_seconds * 1000,
        )
        for warning in result.warnings:
            if warning in self._warned:
                continue
            if len(self._warned) >= MAX_WARNED_KEYS:
                LOG.debug("desktop entries: warning ledger reset at %d keys", MAX_WARNED_KEYS)
                self._warned.clear()
            self._warned.add(warning)
            self._pending.append(warning)
            LOG.warning("desktop entry: %s", warning)
        return self._apps

    def drain_warnings(self) -> list[str]:
        """The warnings not yet reported (the theme service's pattern, §11 P6)."""
        drained = list(self._pending)
        self._pending.clear()
        return drained


__all__ = [
    "ApplicationService",
    "DEFAULT_DATA_DIRS",
    "DesktopApp",
    "Discovery",
    "TERMINAL_WRAPPERS",
    "ExecError",
    "FieldCode",
    "application_roots",
    "data_applications_dirs",
    "discover",
    "expand_exec",
    "icon_glyph",
    "parse_desktop_file",
    "parse_exec",
    "terminal_wrapper_payload",
    "user_applications_dir",
]
