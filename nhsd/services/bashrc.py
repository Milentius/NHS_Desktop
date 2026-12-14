"""BashRC Manager support: marker grammar, block parser, plan/preview, backups, atomic write.

BM1 chunk. The `spellcheck.py` precedent governs this module and it holds it exactly: **this
module never spawns a process and imports no widget** (§2's service rule, pinned by
`tests/test_architecture.py`). The one external command this feature needs — `bash -n` on a
candidate file — is answered here only as an argv *list* (`syntax_argv`) plus the temp-file
lifecycle the view hands to `LauncherService`, the desktop's one process parent (§5, §9); the
view drives it the way the Editor drives spellcheck. The reason NHSD touches `~/.bashrc` at
all is that it is the one file a wrong byte in can cost the user their login over SSH, so
every rule below exists to fail *safe*:

* **We touch only what we created**, inside a pair of markers (§9's boundary spirit, aimed at
  the home directory):

      # BEGIN NHSD MANAGED (nhsd:bashrc:<block-id>; managed-by=nhsd; sha256=<hex>)
      ...lines we own...
      # END NHSD MANAGED (nhsd:bashrc:<block-id>)

  The MANAGED header carries a `managed-by` tag and a content hash — sha256 over the body
  lines joined with newlines — so a block copied or edited by hand is *detectable*, and
  re-applying the same preset is a byte-identical no-op (idempotence is proven by the hash,
  not by re-parsing prose).
* **A second, user-authored kind** is recognised read-only — the takeover block:

      # BEGIN NHSD TAKEOVER (<block-id>)   /   # END NHSD TAKEOVER (<block-id>)

  v1 lists these (a `takeover` finding) and never writes, edits, or "adopts" one: adoption is
  explicitly out of scope. A user who wrapped their own lines in MANAGED markers — or a block
  whose header names a foreign `managed-by` agent — gets a `hand-authored` warning, not an
  undo.
* **The parser only reports.** Malformed, nested, unclosed, mismatched or duplicated markers
  become named findings; nothing is auto-fixed and nothing is deleted. Inside an *open*
  region, marker-shaped lines other than a BEGIN (which is a named nesting finding) are
  content of that region and ride its hash — the parser refuses to guess which marker a
  confused file "meant". A MANAGED block whose hash does not match its body is
  `edited-by-user`: the planner REFUSES to overwrite it and says why — the user's lines are
  theirs.
* **The file is never executed** anywhere, not even for a preview: `preview_segments`
  substitutes the static prompt escapes (`\\u \\h \\w \\$ \\n \\e[..m` — and only those we
  generate) against caller-supplied sample values in pure Python. Generated content contains
  no command substitution, no backticks, nothing bash could run.
* **The write pipeline is backup-then-verify-then-swap**: a timestamped copy goes into
  ``<state>/bashrc-backups/`` (0700 dir, 0600 files, newest 10 kept — §9's cap on anything
  that could later read like credentials), the candidate is written `temp + fsync +
  os.replace` in the file's own directory preserving its original permission bits, and the
  file is re-read immediately before that swap: any change since the plan ("changed on disk")
  aborts with the file untouched. A non-UTF-8 or oversized file is refused by name — never
  lossy-decoded and rewritten, because a replacement character is a lost line.

Backups are files *we* wrote, so pruning unlinks only names matching our own pattern (§9's
no-recursive-delete rule). Everything here is stdlib — `hashlib`, `re`, `difflib`, `tempfile`,
`os`, `pathlib` — §10 A lists each by name; no new dependency, no shell, no `subprocess`.
"""

from __future__ import annotations

import difflib
import hashlib
import logging
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

from nhsd.util.paths import home_dir, user_state_dir

LOG = logging.getLogger("nhsd.bashrc")

#: The program name as argv data — never a shell string (§9). Tests replace this constant to
#: exercise the missing-binary path, exactly like `spellcheck.HUNSPELL`.
BASH = "bash"

#: The `managed-by` tag every block header we write carries. A header naming another agent is
#: a block we may NOT overwrite: its hash may match its own body and still prove nothing about
#: nhsd's authorship, so `authored` requires this exact tag.
AGENT = "nhsd"

#: The namespace of every block id this feature writes. The grammar is generic over
#: `<block-id>` (a later chunk could manage `nhsd:bashrc:aliases` in the same file); BM1
#: ships exactly one block.
BLOCK_NAMESPACE = "nhsd:bashrc:"
PROMPT_BLOCK = "prompt"

#: Directory (under the nhsd state root, §6) holding timestamped copies, newest kept.
BACKUP_DIR_NAME = "bashrc-backups"
BACKUP_PREFIX = "bashrc-"
BACKUP_SUFFIX = ".bak"
BACKUP_KEEP = 10

#: §9's size bound on any file we open: a 256 KiB `~/.bashrc` is already a broken promise to
#: bash, so refuse to plan on it rather than hold the loop with a huge read.
MAX_FILE_BYTES = 256 * 1024

#: The mode applied when *creating* a missing `~/.bashrc` (§9: 0600 for anything we write that
#: could later hold credentials). An existing file's own mode bits are preserved verbatim.
CREATE_MODE = 0o600

#: Sentinel snapshot for "the file did not exist when the plan was made".
MISSING_SNAPSHOT = "missing"

#: Refusal / reason tokens. The view turns each into exactly one `_()` sentence; the service
#: itself carries no user-facing strings (§2: it is logic, not UI).
REASON_UNKNOWN_PRESET = "unknown-preset"
REASON_BLOCKED_FILE = "blocked-file"
REASON_EDITED = "edited-by-user"
REASON_HAND_AUTHORED = "hand-authored"
REASON_ABSENT = "block-absent"
REASON_NOTHING = "nothing-to-change"
REASON_NOT_UTF8 = "not-utf8"
REASON_BINARY = "binary-bytes"
REASON_TOO_LARGE = "too-large"
REASON_UNREADABLE = "unreadable"
REASON_CHANGED = "changed-on-disk"
REASON_WRITE_FAILED = "write-failed"
REASON_BACKUP_FAILED = "backup-failed"


# -- marker grammar -----------------------------------------------------------------------------

# One regex per marker line, anchored to the WHOLE line and strict about the grammar: anything
# shaped nearly-right ("# begin nhsd managed", trailing prose) is user text, not a marker, and
# stays untouched. The managed header's "; managed-by=...; sha256=..." pair is optional in the
# PATTERN (a bare header is the hand-authored shape the parser must still see) but is always
# written by `block_lines` — the two shapes separate a block nhsd owns from a block a user
# copied in, which is exactly the "detectable, never corrected" rule.
_BLOCK_ID = r"([a-z][a-z0-9._-]{0,31})"
_MANAGED_HEAD = re.compile(
    "^# BEGIN NHSD MANAGED \\(" + re.escape(BLOCK_NAMESPACE) + _BLOCK_ID
    + r"(?:; managed-by=([A-Za-z0-9._-]{1,32}); sha256=([0-9a-f]{64}))?\)$"
)
_MANAGED_TAIL = re.compile("^# END NHSD MANAGED \\(" + re.escape(BLOCK_NAMESPACE) + _BLOCK_ID + r"\)$")
_TAKEOVER_ID = r"([A-Za-z0-9._-]{1,64})"
_TAKEOVER_HEAD = re.compile("^# BEGIN NHSD TAKEOVER \\(" + _TAKEOVER_ID + r"\)$")
_TAKEOVER_TAIL = re.compile("^# END NHSD TAKEOVER \\(" + _TAKEOVER_ID + r"\)$")

MANAGED = "managed"
TAKEOVER = "takeover"

#: Finding kinds. Each names itself in the UI; every one of them is report-only (§9: an anomaly
#: is a reason to refuse, never a licence to "fix" what is actually the user's own file).
UNCLOSED_BEGIN = "unclosed-begin"
ORPHAN_END = "orphan-end"
MISMATCHED_END = "mismatched-end"
NESTED_BEGIN = "nested-begin"
DUPLICATE_ID = "duplicate-id"
EDITED_BY_USER = "edited-by-user"
HAND_AUTHORED = "hand-authored"
TAKEOVER_FOUND = "takeover"

#: The structural kinds that make *any* marker in the file untrustworthy enough to block an
#: append: the pairing cannot be proven. Block-local kinds (edited/hand-authored) refuse only
#: operations that name their block; a takeover never blocks, because we never touch it.
BLOCKING_KINDS = frozenset({UNCLOSED_BEGIN, ORPHAN_END, MISMATCHED_END, NESTED_BEGIN, DUPLICATE_ID})


@dataclass(frozen=True)
class Finding:
    """One named anomaly: its kind, the block id it names (may be empty), 1-based line, detail."""

    kind: str
    block_id: str
    line: int
    detail: str = ""


@dataclass(frozen=True)
class ManagedBlock:
    """A MANAGED block the parser closed successfully. `intact` is the ONLY state nhsd writes into."""

    block_id: str
    start: int             # 0-based line index of the BEGIN marker
    end: int               # 0-based line index of the END marker
    body: tuple[str, ...]  # lines strictly between the markers, verbatim
    authored: bool         # header carried OUR agent + a sha256 (the shape nhsd writes)
    hash_ok: bool          # recomputed body hash equals the header hash
    ambiguous: bool        # a duplicated id: this block cannot be singled out safely

    @property
    def intact(self) -> bool:
        """Ours, hash-matching, and unambiguous — the precondition for replace and remove."""
        return self.authored and self.hash_ok and not self.ambiguous


@dataclass(frozen=True)
class TakeoverBlock:
    """A closed NHSD TAKEOVER block. Read-only forever in v1: listed, never written or removed."""

    block_id: str
    start: int
    end: int
    body: tuple[str, ...]


@dataclass(frozen=True)
class Parse:
    """Everything the parser knows about one file's text. The planner consumes this, never re-reads."""

    managed: tuple[ManagedBlock, ...] = ()
    takeover: tuple[TakeoverBlock, ...] = ()
    findings: tuple[Finding, ...] = ()

    @property
    def blocked(self) -> bool:
        """True when a structural anomaly means appending could land in an ambiguous file."""
        return any(f.kind in BLOCKING_KINDS for f in self.findings)

    def block(self, block_id: str) -> Optional[ManagedBlock]:
        for candidate in self.managed:
            if candidate.block_id == block_id:
                return candidate
        return None


def compute_hash(lines: Sequence[str]) -> str:
    """The content hash written into a MANAGED header: sha256 over the body lines joined by \\n.

    Deterministic and re-computable from the file text alone (§9's data-not-trust rule): the
    hash covers what is *between* the markers, never the markers themselves.
    """
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def block_lines(block_id: str, body: Sequence[str]) -> list[str]:
    """The full MANAGED block for a body: header (agent + fresh hash), body, footer."""
    header = (
        f"# BEGIN NHSD MANAGED ({BLOCK_NAMESPACE}{block_id};"
        f" managed-by={AGENT}; sha256={compute_hash(body)})"
    )
    footer = f"# END NHSD MANAGED ({BLOCK_NAMESPACE}{block_id})"
    return [header, *body, footer]


def _split_lines(text: str) -> list[str]:
    lines = text.split("\n")
    if lines and lines[-1] == "":
        return lines[:-1]
    return lines


def _rejoin(lines: Sequence[str], had_trailing_newline: bool) -> str:
    return "\n".join(lines) + ("\n" if had_trailing_newline else "")


def parse_file(text: str) -> Parse:
    """Find and classify every marker pair in the file text. Reports only — fixes nothing.

    Line-oriented and verbatim: this never strips, normalises, or re-wraps a single line,
    because the *same* list of strings is what the planner splices and what the diff shows.
    A BEGIN inside an already-open region is content *and* a `nested-begin` finding; an END
    with no open region is `orphan-end`; disagreeing ids on a pair is `mismatched-end` (the
    region is abandoned — no block is produced for it, because which line closes it is a fact
    we can no longer state). Two blocks with one id mark BOTH `ambiguous` plus one
    `duplicate-id` finding: nhsd cannot prove which one it owns, so it owns neither until a
    human says otherwise.
    """
    lines = _split_lines(text)
    managed: list[ManagedBlock] = []
    takeover: list[TakeoverBlock] = []
    findings: list[Finding] = []
    open_kind: Optional[str] = None
    open_id = ""
    open_index = 0
    open_agent: Optional[str] = None
    open_hash: Optional[str] = None

    for index, line in enumerate(lines):
        head = _MANAGED_HEAD.match(line)
        if open_kind is None:
            tail = _MANAGED_TAIL.match(line) if not head else None
            take = None if (head or tail) else _TAKEOVER_HEAD.match(line)
            take_tail = None if (head or tail or take) else _TAKEOVER_TAIL.match(line)
            if head:
                open_kind, open_id, open_index = MANAGED, head.group(1), index
                open_agent, open_hash = head.group(2), head.group(3)
            elif take:
                open_kind, open_id, open_index = TAKEOVER, take.group(1), index
                open_agent = open_hash = None
            elif tail:
                findings.append(Finding(ORPHAN_END, tail.group(1), index + 1, "END without a BEGIN"))
            elif take_tail:
                findings.append(
                    Finding(ORPHAN_END, take_tail.group(1), index + 1, "TAKEOVER END without a BEGIN")
                )
            continue

        # A region is open: only its own well-formed END closes it. Everything else —
        # including another BEGIN, which becomes a named nesting finding — is its content.
        if open_kind == MANAGED:
            if (tail := _MANAGED_TAIL.match(line)):
                if tail.group(1) != open_id:
                    findings.append(
                        Finding(MISMATCHED_END, open_id, index + 1,
                                f"BEGIN names {open_id}, END names {tail.group(1)}")
                    )
                else:
                    body = tuple(lines[open_index + 1 : index])
                    authored = open_agent == AGENT and open_hash is not None
                    hash_ok = bool(open_hash is not None and compute_hash(body) == open_hash)
                    managed.append(
                        ManagedBlock(block_id=open_id, start=open_index, end=index, body=body,
                                     authored=authored, hash_ok=hash_ok, ambiguous=False)
                    )
                    if not authored:
                        findings.append(
                            Finding(HAND_AUTHORED, open_id, open_index + 1,
                                    "MANAGED markers nhsd did not author (bare or foreign-agent header)")
                        )
                    elif not hash_ok:
                        findings.append(
                            Finding(EDITED_BY_USER, open_id, open_index + 1,
                                    "body no longer matches the header hash")
                        )
                open_kind = None
                continue
            inner = _MANAGED_HEAD.match(line) or _TAKEOVER_HEAD.match(line)
            if inner:
                findings.append(
                    Finding(NESTED_BEGIN, inner.group(1), index + 1, "a BEGIN marker inside an open block")
                )
            continue

        if (tail := _TAKEOVER_TAIL.match(line)):
            if tail.group(1) != open_id:
                findings.append(
                    Finding(MISMATCHED_END, open_id, index + 1,
                            f"TAKEOVER BEGIN names {open_id}, END names {tail.group(1)}")
                )
            else:
                body = tuple(lines[open_index + 1 : index])
                takeover.append(
                    TakeoverBlock(block_id=open_id, start=open_index, end=index, body=body)
                )
                findings.append(
                    Finding(TAKEOVER_FOUND, open_id, open_index + 1,
                            "listed read-only; nhsd never edits a TAKEOVER block")
                )
            open_kind = None
            continue
        inner = _MANAGED_HEAD.match(line) or _TAKEOVER_HEAD.match(line)
        if inner:
            findings.append(
                Finding(NESTED_BEGIN, inner.group(1), index + 1,
                        "a BEGIN marker inside an open TAKEOVER block")
            )

    if open_kind is not None:
        findings.append(
            Finding(UNCLOSED_BEGIN, open_id, open_index + 1,
                    f"an open {open_kind.upper()} region runs to end of file")
        )

    seen: dict[str, int] = {}
    for block in managed:
        seen[block.block_id] = seen.get(block.block_id, 0) + 1
    duplicated = {block_id for block_id, count in seen.items() if count > 1}
    for block_id in sorted(duplicated):
        findings.append(Finding(DUPLICATE_ID, block_id, 0, "two blocks share one id — nhsd owns neither"))
    managed = [
        ManagedBlock(block_id=b.block_id, start=b.start, end=b.end, body=b.body,
                     authored=b.authored, hash_ok=b.hash_ok, ambiguous=b.block_id in duplicated)
        for b in managed
    ]
    order = {kind: rank for rank, kind in enumerate(
        (MISMATCHED_END, ORPHAN_END, NESTED_BEGIN, UNCLOSED_BEGIN, DUPLICATE_ID,
         EDITED_BY_USER, HAND_AUTHORED, TAKEOVER_FOUND))}
    findings.sort(key=lambda f: (order[f.kind], f.line))
    return Parse(managed=tuple(managed), takeover=tuple(takeover), findings=tuple(findings))


# -- prompt presets -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Preset:
    """One shipped prompt style. `template` is a *data* PS1 value: static escapes only.

    What we may generate, §-pin by §-pin: only the prompt escapes bash expands itself —
    `\\u \\h \\w \\n \\$` and `\\[ \\]` around `\\e[...m` colour codes (the non-printing marks
    are mandatory: a colour sequence outside them makes Readline miscount the cursor column)
    — never a command substitution, never a backtick, never `$(...)`. Colours stay inside
    the classic 16 ANSI codes so the *preview* is honest on every SBC tier (`theme.py`'s
    downgrade belongs to nhsd's own UI; a generated PS1 must degrade on its own, and `\\e`
    on a monochrome terminal is simply invisible, which is the correct degradation).
    """

    id: str
    label: str
    template: str


#: The whole v1 style set — five, fixed, compiled in (a preset is a reviewable decision, not
#: configuration; §13 owns any future "custom prompt" feature).
PRESETS: tuple[Preset, ...] = (
    Preset("plain", "Plain path", r"\w \$ "),
    Preset("userhost", "user@host and path", r"\u@\h:\w \$ "),
    Preset("twoline", "Two lines", r"\u@\h:\w\n\$ "),
    Preset("color", "Colour: green user, blue path",
           r"\[\e[0;32m\]\u@\h\[\e[0m\]:\[\e[1;34m\]\w\[\e[0m\] \$ "),
    Preset("slim", "Slim colour path", r"\[\e[36m\]\w\[\e[0m\] \$ "),
)


def preset_by_id(preset_id: str) -> Optional[Preset]:
    for preset in PRESETS:
        if preset.id == preset_id:
            return preset
    return None


def block_body(preset: Preset) -> list[str]:
    """The lines we own inside the markers, for one preset. No apostrophe, no backtick, no `$(`.

    The `preset:` line is what a human grepping their file reads first; the two safety lines
    state the contract *in the file*, where the user is when it matters. Nothing here is
    executed by parsing — bash reads only the PS1 assignment.
    """
    return [
        f"# NHS Desktop BashRC Manager - prompt preset: {preset.id} ({preset.label})",
        "# These lines are managed by nhsd: editing them makes nhsd report this block as",
        "# edited and refuse to overwrite it. nhsd never deletes or rewrites lines it did not write.",
        f"PS1={_quote(preset.template)}",
    ]


def _quote(template: str) -> str:
    """Single-quote the template for bash. The templates never contain an apostrophe.

    Single quotes are load-bearing here, not style: inside them bash stores the backslash
    sequences *literally* for prompt expansion, while double quotes would try to expand
    `$`-content at assignment time — one more reason generated templates stay apostrophe-free.
    """
    if "'" in template:
        raise ValueError("generated PS1 templates must not contain an apostrophe")
    return f"'{template}'"


def render_block(block_id: str, preset: Preset) -> list[str]:
    """The complete MANAGED block for one preset (markers included). The single writer of blocks."""
    return block_lines(block_id, block_body(preset))


# -- preview (pure, never evaluated) ---------------------------------------------------------------

#: SGR parameters we may generate, mapped to renderable style words. Unknown codes drop the
#: colour (never the text): a preview that cannot style a code still shows the prompt.
_SGR_COLORS = {
    "30": "grey", "31": "red", "32": "green", "33": "yellow",
    "34": "blue", "35": "magenta", "36": "cyan", "37": "white",
}

_SGR = re.compile(r"\\e\[([0-9;]*)m")


def _style_for(params: str) -> str:
    """SGR parameter list → Rich/Textual style words, for the PREVIEW only.

    `0` resets (that is what `\\e[0m` means), `1` adds bold, `30..37` pick a colour and drop
    any colour already set (bash applies the last one, not both). Anything unknown is
    ignored — the preview never invents styling, and never invents text.
    """
    words: list[str] = []
    for code in params.split(";"):
        if code in ("", "0"):
            words = []
        elif code == "1":
            if "bold" not in words:
                words.append("bold")
        elif code in _SGR_COLORS:
            words = ["bold" if w == "bold" else w for w in words if w not in _SGR_COLORS.values()]
            words.append(_SGR_COLORS[code])
    return " ".join(words)


def preview_segments(
    template: str, *, user: str, host: str, cwd: str, root: bool = False
) -> tuple[tuple[str, str], ...]:
    """Render one PS1 template against SAMPLE values, in pure Python — never bash (§9: no eval).

    Returns `(style, text)` segments; style words are Rich/Textual (`"bold green"` etc.),
    empty for default. Substituted tokens: `\\u` user, `\\h` host, `\\w` cwd, `\\$` the
    dollar/hash pair, `\\n` a line break, `\\t` a literal tab, `\\\\` a backslash; `\\e[SGRm`
    sets the style scope, and `\\[ \\]` — bash's *non-printing* marks, which bound cursor
    width, not colour — contribute nothing visible and change no style. Any other backslash
    sequence is shown *as written*: an unknown escape is a fact about the template, never
    something to run. This function only reads the string; it cannot execute it, which is the
    whole point of doing previewing here instead of in a shell.
    """
    segments: list[tuple[str, str]] = []
    style = ""

    def emit(text: str) -> None:
        if text:
            segments.append((style, text))

    tokens = {"u": user, "h": host, "w": cwd, "n": "\n", "t": "\t",
              "$": ("#" if root else "$"), "\\": "\\"}
    i = 0
    n = len(template)
    while i < n:
        char = template[i]
        if char != "\\" or i + 1 >= n:
            emit(char)
            i += 1
            continue
        nxt = template[i + 1]
        if nxt == "e" and i + 2 < n and template[i + 2] == "[":
            match = _SGR.match(template, i)
            if match is not None:
                style = _style_for(match.group(1))
                i = match.end()
                continue
        if nxt in "[]":
            i += 2  # non-printing mark: zero width, zero effect on the preview
            continue
        if nxt in tokens:
            emit(tokens[nxt])
            i += 2
            continue
        emit(template[i : i + 2])  # unknown escape (a lone `\\e`, `\\x`, trailing `\\`): verbatim
        i += 2
    return tuple(segments)


def preview_text(template: str, *, user: str, host: str, cwd: str, root: bool = False) -> str:
    """The visible preview as one plain string (styles dropped) — for labels, tests, 1-bit boxes."""
    return "".join(text for _style, text in preview_segments(
        template, user=user, host=host, cwd=cwd, root=root))


# -- planner --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    """A candidate whole-file text plus everything the write path must re-check.

    `snapshot` is the sha256 of the CURRENT file text (`MISSING_SNAPSHOT` when there was no
    file): `write_file` compares it against the live bytes before swapping, so a plan made
    against stale content can never overwrite fresh content ("changed on disk — reload").
    `action` ∈ create | append | replace | noop | remove; a refusal carries `ok=False`, a
    `reason` token, and the `findings` that caused it (empty when the reason is not a finding).
    """

    ok: bool
    action: str
    candidate: Optional[str]
    reason: str = ""
    findings: tuple[Finding, ...] = ()
    snapshot: str = MISSING_SNAPSHOT
    block_id: str = ""


def plan_apply(
    text: Optional[str], preset_id: str, block_id: str = PROMPT_BLOCK
) -> Plan:
    """Plan the candidate file for one preset. Our block is APPENDED AT END of file.

    Why end-of-file: bash takes the LAST PS1 assignment, so our line wins over the Debian
    default `~/.bashrc` sets earlier — without touching, moving, or re-quoting a single line
    of it. Replace-in-place happens for exactly one shape: an existing intact, hash-matching
    MANAGED block of the same id (a preset change), which keeps the user's other content
    where it is. `text=None` means "no ~/.bashrc at all": the plan then creates one holding
    ONLY our block — nhsd never invents the rest of a user's login file. A trailing-newline
    absence in the original is preserved (we add exactly the separator newline the append
    needs, never a re-write of someone's last line).
    """
    preset = preset_by_id(preset_id)
    if preset is None:
        return Plan(False, "none", None, REASON_UNKNOWN_PRESET, block_id=block_id)
    if text is None:
        return Plan(
            True, "create", "\n".join(render_block(block_id, preset)) + "\n",
            snapshot=MISSING_SNAPSHOT, block_id=block_id,
        )
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        return Plan(False, "none", None, REASON_TOO_LARGE, (), _snapshot(text), block_id)
    parsed = parse_file(text)
    snapshot = _snapshot(text)
    block = parsed.block(block_id)
    if block is not None:
        if block.ambiguous:
            return Plan(False, "none", None, REASON_BLOCKED_FILE,
                        _findings_for(parsed, block_id), snapshot, block_id)
        if not block.intact:
            reason = REASON_EDITED if block.authored else REASON_HAND_AUTHORED
            return Plan(False, "none", None, reason, _findings_for(parsed, block_id),
                        snapshot, block_id)
        replacement = render_block(block_id, preset)
        if list(block.body) == block_body(preset):
            return Plan(True, "noop", text, REASON_NOTHING, (), snapshot, block_id)
        lines = _split_lines(text)
        new_lines = lines[: block.start] + replacement + lines[block.end + 1 :]
        candidate = _rejoin(new_lines, text.endswith("\n") or not text)
        return Plan(True, "replace", candidate, (), (), snapshot, block_id)
    if parsed.blocked:
        # Our block is absent, but the file's marker graph is broken: appending into it could
        # land our lines inside someone's unclosed region and make the next parse worse.
        return Plan(False, "none", None, REASON_BLOCKED_FILE, parsed.findings, snapshot, block_id)
    candidate = _join(text, render_block(block_id, preset))
    return Plan(True, "append", candidate, (), parsed.findings, snapshot, block_id)


def _join(text: str, appended: Sequence[str]) -> str:
    """Append block lines at END of file, separated honestly from whatever the file ended with."""
    block = "\n".join(appended) + "\n"
    if not text:
        return block
    if not text.endswith("\n"):
        text += "\n"
    if not text.endswith("\n\n"):
        text += "\n"
    return text + block


def _findings_for(parsed: Parse, block_id: str) -> tuple[Finding, ...]:
    return tuple(f for f in parsed.findings if f.block_id in ("", block_id))


def plan_remove(text: Optional[str], block_id: str = PROMPT_BLOCK) -> Plan:
    """Plan removal of ONLY our intact block. An edited or hand-authored block refuses (§9).

    The refusal is the feature: a block whose content no longer matches the header may carry
    bytes the user chose, and deleting it would be the destructive surprise this whole design
    forbids. The view tells them to resolve it by hand; nothing here ever "helps". Removal
    cuts exactly the marker-to-marker region we own and tidies nothing else — the separator
    blank line an append once added may survive as a blank line, which is honest residue
    rather than a second guess about the user's file.
    """
    if text is None:
        return Plan(False, "none", None, REASON_ABSENT, block_id=block_id)
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        return Plan(False, "none", None, REASON_TOO_LARGE, (), _snapshot(text), block_id)
    parsed = parse_file(text)
    snapshot = _snapshot(text)
    block = parsed.block(block_id)
    if block is None:
        return Plan(False, "none", None, REASON_ABSENT, parsed.findings, snapshot, block_id)
    if block.ambiguous:
        return Plan(False, "none", None, REASON_BLOCKED_FILE, _findings_for(parsed, block_id),
                    snapshot, block_id)
    if not block.intact:
        reason = REASON_EDITED if block.authored else REASON_HAND_AUTHORED
        return Plan(False, "none", None, reason, _findings_for(parsed, block_id), snapshot, block_id)
    lines = _split_lines(text)
    candidate = _rejoin(lines[: block.start] + lines[block.end + 1 :], text.endswith("\n") or not text)
    return Plan(True, "remove", candidate, (), (), snapshot, block_id)


def plan_status(text: Optional[str], block_id: str = PROMPT_BLOCK) -> str:
    """One token for the UI status line: absent | intact | edited | hand-authored | ambiguous.

    (Structural breakage beyond this block is still visible through `parse_file().blocked`;
    this answers the narrower question the Apply button needs: what is OUR block doing here.)
    """
    if text is None:
        return "absent"
    block = parse_file(text).block(block_id)
    if block is None:
        return "absent"
    if block.ambiguous:
        return "ambiguous"
    if not block.authored:
        return "hand-authored"
    return "intact" if block.hash_ok else "edited"


def diff_lines(current: Optional[str], candidate: str) -> list[str]:
    """A unified diff (no timestamps, verbatim context) — what the confirm screen shows."""
    before = _split_lines(current) if current else []
    after = _split_lines(candidate)
    return list(difflib.unified_diff(before, after, fromfile="current", tofile="proposed",
                                     lineterm="", n=2))


# -- process argv (data only; LauncherService executes) ------------------------------------------


def syntax_argv(path: str) -> list[str]:
    """argv for the syntax check: `bash -n <file>`. Parses only — bash executes NOTHING here.

    Built the §9 way (argv list, program name first, no shell). The view hands this to
    `LauncherService.launch`; a missing bash arrives back as a FAILED launch with its own
    error text, which the view turns into a refusal — degrade, never brick (§6).
    """
    return [BASH, "-n", path]


def write_check_file(text: str, directory: str) -> Optional[str]:
    """The candidate to a private temp file for `bash -n`; its path, or None on any failure.

    Same discipline as `spellcheck.write_snapshot`: `mkstemp` gives 0600 in a directory the
    caller chose (XDG state or tmp — OUTSIDE the repo, §2's version-control rule), and the
    caller removes the path in *every* direction, including cancellation (§8: a check that
    died leaves no litter).
    """
    try:
        handle, path = tempfile.mkstemp(prefix="nhsd-bashrc-", suffix=".sh", dir=directory)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(text)
        except BaseException:
            os.unlink(path)
            raise
        return path
    except OSError as error:
        LOG.debug("bashrc candidate write failed: %s", error)
        return None


def check_dir() -> Optional[str]:
    """Where to put the throwaway candidate: the nhsd state dir, or None when unusable (§6)."""
    try:
        directory = user_state_dir()
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        return str(directory)
    except OSError as error:
        LOG.debug("bashrc check dir unusable: %s", error)
        return None


def remove_check_file(path: str) -> None:
    """Delete a candidate file; absence is the wanted end state, so errors are silence (§6)."""
    try:
        os.remove(path)
    except OSError:
        pass


# -- file paths, loading, backups, writing ---------------------------------------------------------


def default_file() -> Path:
    """The user's own `~/.bashrc`. Resolved live, so a test HOME is honoured (§0's env rules)."""
    return home_dir() / ".bashrc"


def backups_dir() -> Path:
    """`<nhsd state dir>/bashrc-backups` — transient by design, and §14 keeps the state root."""
    return user_state_dir() / BACKUP_DIR_NAME


@dataclass(frozen=True)
class Loaded:
    """What reading `~/.bashrc` answered. `exists=False, reason=""` is normal absence; a
    refusal keeps `exists=True` (the file IS there) and names its reason."""

    text: Optional[str] = None
    exists: bool = False
    mode: Optional[int] = None
    snapshot: str = MISSING_SNAPSHOT
    reason: str = ""       # "" when ok; else one of the REASON_* tokens
    size: int = 0

    @property
    def ok(self) -> bool:
        return not self.reason


def _snapshot(text: Optional[str]) -> str:
    if text is None:
        return MISSING_SNAPSHOT
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_file(path: Optional[Path] = None) -> Loaded:
    """Read the file *as bytes*, then decode strictly. Refusals are named, never lossy.

    Non-UTF-8 content is the honest stop case: re-encoding it would silently rewrite the
    user's login with replacement characters, which is the exact "destructive surprise" this
    feature must never produce. A NUL byte is the same class of trouble (bash truncates the
    line at it, and our line-oriented grammar cannot see through it).
    """
    target = default_file() if path is None else Path(path)
    try:
        raw = target.read_bytes()
    except FileNotFoundError:
        return Loaded()
    except OSError as error:
        LOG.debug("bashrc load failed: %s", error)
        return Loaded(reason=REASON_UNREADABLE)
    if len(raw) > MAX_FILE_BYTES:
        return Loaded(reason=REASON_TOO_LARGE, exists=True, mode=_mode(target), size=len(raw))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return Loaded(reason=REASON_NOT_UTF8, exists=True, mode=_mode(target), size=len(raw))
    if "\x00" in text:
        return Loaded(reason=REASON_BINARY, exists=True, mode=_mode(target), size=len(raw))
    return Loaded(text=text, exists=True, mode=_mode(target), snapshot=_snapshot(text),
                  size=len(raw))


def _mode(path: Path) -> Optional[int]:
    try:
        return path.stat().st_mode & 0o777
    except OSError:
        return None


@dataclass(frozen=True)
class Backup:
    """One timestamped copy. `name` sorts chronologically by construction (ISO basic UTC)."""

    name: str
    path: Path
    mtime: float
    size: int


def _is_backup_name(name: str) -> bool:
    """Our OWN naming pattern: `bashrc-<UTC basic timestamp>Z-<seq>.bak`. Nothing else in the
    directory — a file the user dropped there — is ever listed, restored, or pruned."""
    return bool(re.fullmatch(
        re.escape(BACKUP_PREFIX) + r"\d{8}T\d{6}Z-\d{5}" + re.escape(BACKUP_SUFFIX), name
    ))


def _backup_name(now: Optional[datetime] = None, seq: int = 0) -> str:
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%S")
    return f"{BACKUP_PREFIX}{stamp}Z-{seq:05d}{BACKUP_SUFFIX}"


def list_backups(directory: Optional[Path] = None) -> tuple[Backup, ...]:
    """Our backups only (see `_is_backup_name`), newest first."""
    root = backups_dir() if directory is None else Path(directory)
    entries: list[Backup] = []
    try:
        with os.scandir(root) as scan:
            for item in scan:
                if not _is_backup_name(item.name):
                    continue
                try:
                    info = item.stat()
                except OSError:
                    continue
                entries.append(Backup(item.name, Path(item.path), info.st_mtime, info.st_size))
    except OSError:
        return ()
    return tuple(sorted(entries, key=lambda b: b.name, reverse=True))


def create_backup(text: str, directory: Optional[Path] = None,
                  now: Optional[datetime] = None) -> Optional[Path]:
    """Copy the current content into the backup directory BEFORE any write.

    Returns the backup path, or None when no copy could be made — the caller MUST treat None
    as "do not write" (§9: an unbacked write to the login file is the accident this feature
    exists to prevent). Files 0600, directory 0700 (§9's credential-shaped-data rule), then
    prune to the newest `BACKUP_KEEP` of OUR names (`os.unlink` only; §9 forbids recursing).
    """
    root = backups_dir() if directory is None else Path(directory)
    try:
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        seq = 0
        while True:
            path = root / _backup_name(now, seq)
            try:
                handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                seq += 1
                if seq > 99999:  # pragma: no cover - pathological clock; refuse, never loop
                    return None
                continue
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            prune_backups(root)
            return path
    except OSError as error:
        LOG.debug("bashrc backup failed: %s", error)
        return None


def prune_backups(directory: Optional[Path] = None, keep: int = BACKUP_KEEP) -> int:
    """Delete the oldest backups beyond `keep`; returns how many were removed.

    Only names matching `_is_backup_name` are candidates — a foreign file in the directory is
    none of our business (§9: never delete what we did not create).
    """
    root = backups_dir() if directory is None else Path(directory)
    victims = list_backups(root)[max(0, keep):]
    removed = 0
    for backup in victims:
        try:
            os.unlink(backup.path)
            removed += 1
        except OSError:  # vanished mid-sweep is already pruned, not a failure to report
            continue
    return removed


@dataclass(frozen=True)
class WriteResult:
    """Outcome of one write attempt: ok, named refusal reason, and the backup that was made."""

    ok: bool
    reason: str = ""
    backup: Optional[Path] = None


def write_file(
    candidate: str,
    expected_snapshot: str,
    path: Optional[Path] = None,
    *,
    backup_dir: Optional[Path] = None,
    make_backup: bool = True,
    preserve_mode: Optional[int] = None,
) -> WriteResult:
    """The whole safety pipeline for landing one candidate: re-check, backup, atomic swap.

    Order is the contract (§9 + the module docstring):
      1. re-read the live file; ANY refusal (unreadable, non-UTF-8, oversized) or any
         difference against the plan's snapshot — including a file appearing where the plan
         saw none — aborts by name with the current file untouched;
      2. back up the current content FIRST (`create_backup`, newest-10 pruning inside);
      3. `mkstemp` in the TARGET DIRECTORY (same filesystem, so `os.replace` is atomic),
         write, flush, `fsync`, `chmod` to the original mode (the caller passes the one read
         at plan time; a file we CREATE takes `CREATE_MODE` 0600), `os.replace`, then fsync
         the directory so the swap itself survives a power cut on an SBC;
      4. any error before the replace leaves the original untouched and the temp removed.
    """
    target = default_file() if path is None else Path(path)
    live = load_file(target)
    if not live.ok:
        return WriteResult(False, live.reason)
    if live.exists and live.snapshot != expected_snapshot:
        return WriteResult(False, REASON_CHANGED)
    if not live.exists and expected_snapshot != MISSING_SNAPSHOT:
        # The plan saw a file; the disk does not. Content changed on disk — reload.
        return WriteResult(False, REASON_CHANGED)
    backup: Optional[Path] = None
    if make_backup and live.exists:
        backup = create_backup(live.text or "", backup_dir)
        if backup is None:
            return WriteResult(False, REASON_BACKUP_FAILED)
    final_mode = (live.mode if live.mode is not None else CREATE_MODE) if live.exists else CREATE_MODE
    if preserve_mode is not None and live.exists:
        final_mode = preserve_mode
    temp_path: Optional[str] = None
    try:
        handle, temp_path = tempfile.mkstemp(
            dir=str(target.parent), prefix=".nhsd-bashrc-", suffix=".tmp"
        )
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(candidate)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp_path, final_mode)
        os.replace(temp_path, target)
        temp_path = None
    except OSError as error:
        LOG.debug("bashrc write failed: %s", error)
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        return WriteResult(False, REASON_WRITE_FAILED)
    try:  # best effort: make the swap itself durable; the content is already on disk
        dir_fd = os.open(str(target.parent), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:  # pragma: no cover - exotic filesystems; the file is in place regardless
        pass
    return WriteResult(True, "", backup)


def restore_backup(
    backup_path: Path,
    expected_snapshot: str,
    path: Optional[Path] = None,
    *,
    backup_dir: Optional[Path] = None,
) -> WriteResult:
    """Restore one backup through the SAME pipeline: re-check, back up current, atomic swap.

    A hand-placed file in the backup directory that is not valid UTF-8 (or oversized, or
    NUL-laced) is refused by name and never written onward — the backup dir is data, and
    §9's untrusted-input rule reads it exactly that way.
    """
    try:
        raw = Path(backup_path).read_bytes()
    except OSError:
        return WriteResult(False, REASON_UNREADABLE)
    if len(raw) > MAX_FILE_BYTES:
        return WriteResult(False, REASON_TOO_LARGE)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return WriteResult(False, REASON_NOT_UTF8)
    if "\x00" in text:
        return WriteResult(False, REASON_BINARY)
    return write_file(text, expected_snapshot, path, backup_dir=backup_dir)


__all__ = [
    "AGENT",
    "BACKUP_DIR_NAME",
    "BACKUP_KEEP",
    "BACKUP_PREFIX",
    "BACKUP_SUFFIX",
    "BLOCK_NAMESPACE",
    "BLOCKING_KINDS",
    "BASH",
    "CREATE_MODE",
    "DUPLICATE_ID",
    "EDITED_BY_USER",
    "MAX_FILE_BYTES",
    "MISMATCHED_END",
    "MISSING_SNAPSHOT",
    "NESTED_BEGIN",
    "ORPHAN_END",
    "PROMPT_BLOCK",
    "PRESETS",
    "REASON_ABSENT",
    "REASON_BACKUP_FAILED",
    "REASON_BINARY",
    "REASON_BLOCKED_FILE",
    "REASON_CHANGED",
    "REASON_EDITED",
    "REASON_HAND_AUTHORED",
    "REASON_NOTHING",
    "REASON_NOT_UTF8",
    "REASON_TOO_LARGE",
    "REASON_UNKNOWN_PRESET",
    "REASON_UNREADABLE",
    "REASON_WRITE_FAILED",
    "TAKEOVER",
    "TAKEOVER_FOUND",
    "UNCLOSED_BEGIN",
    "Backup",
    "Finding",
    "Loaded",
    "ManagedBlock",
    "Parse",
    "Plan",
    "Preset",
    "TakeoverBlock",
    "WriteResult",
    "backups_dir",
    "block_body",
    "block_lines",
    "check_dir",
    "compute_hash",
    "create_backup",
    "default_file",
    "diff_lines",
    "list_backups",
    "load_file",
    "parse_file",
    "plan_apply",
    "plan_remove",
    "plan_status",
    "preset_by_id",
    "preview_segments",
    "preview_text",
    "prune_backups",
    "remove_check_file",
    "render_block",
    "restore_backup",
    "syntax_argv",
    "write_check_file",
    "write_file",
]
