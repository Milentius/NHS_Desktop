"""Debian package information through the launcher's capture path (§11 P17).

One module knows what `apt`/`apt-cache`/`dpkg-query` argv looks like, and one module turns their
output into data. Parsing lives here rather than in widgets so it can be tested against recorded
fixtures without a screen (§2: services own the outside world, Textual owns the pixels).

**Read-only queries in, data out.** Every argv this service *runs* is a query. The three
transaction verbs are composed as data (`action_argv` / `action_command`) and only ever attempted at
the privilege the desktop already has — never elevated, never `sudo`, never a shell, never a
password (§9). See the two notes around `ELEVATED_PREFIX` and `may_attempt` for the measured reason
that is a no-op refusal on Debian, and for the one case where the app does not attempt at all.

**The command formats, and why these** (verified against this box: apt 3.0.3, dpkg 1.22.22,
Debian 13 trixie; `tests/fixtures/apt/` records the real bytes):

* installed packages — `dpkg-query --no-pager --show --showformat=…` printing `${Package}`,
  `${Version}`, `${db:Status-Abbrev}`, `${Architecture}` and `${Section}`, one record per line.
  `dpkg-query(1)` documents the field expansion, the `\n \r \t \\` escapes, the virtual
  `db:Status-*` fields and — decisively — the exit statuses: *0* the query was performed, *1* it
  "failed … due to no file or package being found", *2* fatal. So an empty answer and a broken one
  are distinguishable without reading one translated word. `--no-pager` is not decoration: the same
  page's SECURITY section warns dpkg-query may run a pager through `$SHELL -c`; with the flag there
  is no such child to spawn.
* upgradable packages — `apt-get --no-color --quiet --quiet --simulate upgrade`. `apt-get(8)`
  documents `--simulate` as "No action; perform a simulation … but do not actually change the
  system. Locking will be disabled … Simulations can also be executed by non-root users", and
  documents the plan grammar: "Simulated runs print out a series of lines, each representing a dpkg
  operation: configure (`Conf`), remove (`Remv`) or unpack (`Inst`)". `--quiet --quiet` is the
  documented way to drop progress chatter — and because quiet level 2 implies `-y`, that same page
  demands it be paired with a no-action modifier such as `--simulate`, which is exactly the pairing
  here. Exit codes: "zero on normal operation, decimal 100 on error".
* search — `apt-cache search --names-only <pattern>`, one `name - summary` line per match
  (`apt-cache(8)`). The pattern comes from `literal_pattern`, which puts *every* character of the
  typed term inside its own bracket expression: a `.` or `+` the user typed stays literal data, and
  the pattern can never begin with `-` and be mistaken for an option.
* details — `apt-cache show <package>`, the Debian control-stanza format (`deb-control(5)`):
  `Field: value` lines with single-space continuations. Field *names* are not translated, which is
  what makes this the machine-readable half of "package details"; the values are untrusted text.

**Untrusted output** (§9, with P2's `Launch` fields as the precedent): the capture path has already
decoded with `errors="replace"` and stripped control characters per line, and nothing here assumes
that is enough. Every field goes through `clip()`, which strips control characters again and caps the
length with a visible ellipsis. The field separator is a documented consequence of that stripping —
see `FIELD_SEP`. Markup is deliberately *not* stripped: `[meta]` is a real Debian summary (recorded
in `detail_markup.txt`) and the user should see it, so the view escapes it on the way to Rich
instead. Keeping those two steps apart is what makes each of them testable. A record that cannot be
parsed is counted, never fatal, and never guessed at.

**Bounds.** One query parses at most `MAX_ROWS` records (a service-side ceiling independent of
`launcher.output_lines`, so raising that setting cannot make this app swallow the machine), each
field at most `MAX_FIELD_CHARS`, one description body at most `MAX_LINES_PER_RECORD` lines and
`MAX_BYTES_PER_RECORD` bytes, at most `MAX_STANZAS` detail records per package. When the capture
window kept fewer lines than the command printed, `QueryResult.state == "capped"` says so with both
numbers: a truncated list that claims to be complete is the failure mode §8 calls out.

No timers, no daemon, no long-running apt job: `apt-get --simulate upgrade` is the slowest thing
here (measured 1.7 s on this box), its wait is bounded by `PLAN_SECONDS`, and a child that overruns
is stopped rather than awaited again. `python-apt` is not used even though it is installed on this
development machine (§10 D: present, "not a dependency we can assume elsewhere").
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import shlex
import shutil
import time
from dataclasses import dataclass, field, replace

from nhsd.util.i18n import _
from typing import Callable, Optional, Sequence

from nhsd.services.launcher import Launch, LauncherService, ProcessState
from nhsd.util.text import strip_control

LOG = logging.getLogger("nhsd.apt")

# -- the tools -----------------------------------------------------------------------

TOOL_DPKG = "dpkg-query"
TOOL_CACHE = "apt-cache"
TOOL_GET = "apt-get"
TOOL_APT = "apt"
TOOLS: tuple[str, ...] = (TOOL_DPKG, TOOL_CACHE, TOOL_GET, TOOL_APT)
#: The tools the *queries* need. `apt` is needed only to attempt an action, and an unavailable
#: `apt` is reported as such (§6) rather than guessed at.
QUERY_TOOLS: tuple[str, ...] = (TOOL_DPKG, TOOL_CACHE, TOOL_GET)


@dataclass(frozen=True)
class AptTools:
    """The command prefixes, as argv tuples.

    Prefixes rather than bare names because the tests (and the responsiveness gate) have to drive
    the *real* capture path against recorded fixtures: a test then swaps a prefix for
    `(sys.executable, "-c", …)` while every documented flag and argument after it stays exactly the
    one this module passes to the system tool. Nothing else may rewrite a prefix at run time — the
    service builds argv from these constants plus its own arguments, never from output (§9).
    """

    dpkg_query: tuple[str, ...] = (TOOL_DPKG,)
    apt_cache: tuple[str, ...] = (TOOL_CACHE,)
    apt_get: tuple[str, ...] = (TOOL_GET,)
    apt: tuple[str, ...] = (TOOL_APT,)

    def missing(self, names: Sequence[str] = QUERY_TOOLS) -> tuple[str, ...]:
        """Which tools cannot be found on `PATH` — an unavailable state, never an exception."""
        prefixes = {
            TOOL_DPKG: self.dpkg_query,
            TOOL_CACHE: self.apt_cache,
            TOOL_GET: self.apt_get,
            TOOL_APT: self.apt,
        }
        return tuple(name for name in names if shutil.which(prefixes[name][0]) is None)


# -- the bounds ----------------------------------------------------------------------

#: Records ever parsed out of one query, whatever the capture window holds (§8: bound the volume).
MAX_ROWS = 4000
#: One field of a list row. Debian names are ≤ 255 characters and versions far shorter; anything
#: longer is a hostile record or a truncated line, and both render as a visibly clipped value.
MAX_FIELD_CHARS = 160
#: One-line summaries (`apt-cache search`, and the first line of a `Description:` field).
MAX_SUMMARY_CHARS = 240
#: A detail body: `apt-cache show` descriptions run to pages, the window does not.
MAX_LINES_PER_RECORD = 40
MAX_BYTES_PER_RECORD = 4096
#: `apt-cache show` prints one stanza per known version; past this it is not an answer a terminal
#: can show, and it is where an oversized record would hide.
MAX_STANZAS = 4
#: Dependency lists are long; this many entries is a sentence, and `DetailRecord.dropped` says how
#: many the bound left out.
MAX_DEPENDS = 24
#: Lines of stderr kept for one failure message (apt's first `E:`/`Error:` lines say the most).
MAX_ERROR_LINES = 3
#: Characters of any sanitised message that reaches the user or the log.
MAX_MESSAGE_CHARS = 300
#: Package-name grammar: Debian policy §5.6-1 — at least two characters, starting with an
#: alphanumeric, then letters, digits, `+`, `.`, `-`. `_` is tolerated because dpkg tolerates it.
#: Nothing else may enter a composed command, which is what excludes every character an option, a
#: second argument, a version pin, a redirection or a shell word would need.
PACKAGE_NAME = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9+._-]{1,127}\Z")
#: A search/filter term: the same characters, 2–64 of them. Two is the floor because one letter
#: over ~70 000 available names is a dump rather than a question; 64 is past any name in Debian.
SEARCH_TERM = re.compile(r"\A[A-Za-z0-9+._-]{2,64}\Z")

#: Bounded waits per command class, in seconds (§8: a bounded wait, never an unbounded one).
#: Measured on this box: dpkg-query page 34–53 ms, `apt-cache show` 94–155 ms, `apt-cache search`
#: 252–841 ms, `apt-get --simulate upgrade` 1 704 ms. These are those numbers with the headroom a
#: loaded SBC needs; every overrun ends with the child stopped.
QUERY_SECONDS = 20.0
PLAN_SECONDS = 90.0
#: How long an *attempted* action is given to answer. Measured: unprivileged `apt install`,
#: `apt upgrade` and `apt remove` all print the lock refusal and exit 100 in well under a second
#: (see the note on `ELEVATED_PREFIX`), so this is P8's `POWER_SETTLE_SECONDS` with headroom.
#: After it the child is stopped: no transaction, no waiting child, no second attempt.
ACTION_SECONDS = 10.0

#: The installed list is browsed in name ranges, one subprocess per page. Paging *at the source* is
#: the only bound a capture path offers (the window keeps the last `launcher.output_lines` lines of
#: whatever a command prints), and it is what makes page 1 start at `aalib1` instead of the tail of
#: the alphabet. `0–9` and `other` exist so no installed package is unreachable; on a Debian box they
#: are usually empty, which is a valid page, not an error.
PAGES: tuple[tuple[str, str], ...] = (
    ("a–c", "[a-c]*"),
    ("d–f", "[d-f]*"),
    ("g–i", "[g-i]*"),
    ("j–l", "[j-l]*"),
    ("m–o", "[m-o]*"),
    ("p–r", "[p-r]*"),
    ("s–u", "[s-u]*"),
    ("v–x", "[v-x]*"),
    ("y–z", "[y-z]*"),
    ("0–9", "[0-9]*"),
    ("other", "[^a-z0-9]*"),
)
PAGE_COUNT = len(PAGES)

#: The fields asked of dpkg-query. `dpkg-query(1)` documents `\n \r \t \\` as the only format
#: escapes, `${field}` as the only interpolation, and `db:Status-Abbrev` as want + status + error.
#:
#: **Why the separator is `%%` and not a tab.** The capture path sanitises every line it stores —
#: `launcher._absorb` runs `strip_control()` on it before the service ever reads it — and a tab *is*
#: a control character, so a tab-separated record arrives glued into one string (measured: a page of
#: 139 real records parsed as 139 malformed ones). `%%` is printable, is not one of dpkg's escapes,
#: and appears in no Debian name, version, architecture or section. A hostile record that put `%%`
#: inside a field can still only reach the *last* field, because the parse splits with a ceiling of
#: `FIELD_COUNT` parts.
SHOW_FIELDS: tuple[str, ...] = (
    "${Package}",
    "${Version}",
    "${db:Status-Abbrev}",
    "${Architecture}",
    "${Section}",
)
FIELD_SEP = "%%"
FIELD_COUNT = len(SHOW_FIELDS)
SHOW_FORMAT = FIELD_SEP.join(SHOW_FIELDS) + "\\n"

#: `dpkg-query(1)`'s own tables, transcribed rather than invented.
_WANT = {"u": "unknown", "i": "install", "h": "hold", "r": "remove", "p": "purge"}
_STATE = {
    "n": "not-installed",
    "c": "config-files",
    "H": "half-installed",
    "U": "unpacked",
    "F": "half-configured",
    "W": "triggers-awaiting",
    "t": "triggers-pending",
    "i": "installed",
}
#: The states in which something of the package is actually on the system. `not-installed` is what
#: dpkg-query answers for the virtual and provided names a *pattern* match also lists (measured: the
#: `a–c` page answers 139 names of which 46 are installed) — parsed, because the state is real
#: information, then filtered out of the Installed page and counted in `QueryResult.skipped`.
INSTALLED_STATES = frozenset(
    {
        "installed",
        "config-files",
        "half-installed",
        "unpacked",
        "half-configured",
        "triggers-awaiting",
        "triggers-pending",
    }
)


# -- text sanitation ------------------------------------------------------------------

def clip(text: str, limit: int = MAX_FIELD_CHARS) -> str:
    """Untrusted text in, printable bounded text out (§9).

    Control characters (C0/C1 and the rest of `unicodedata`'s non-printing categories — the one rule
    the whole project shares) go first, so no field can carry an escape sequence to the user's
    terminal; then the length is capped with a visible ellipsis, because a silently truncated field
    is indistinguishable from a complete one. Markup is *not* stripped here on purpose: `[b]` in a
    description is data the user should see, and the view escapes it on the way to Rich. Keeping
    those two steps apart is what makes each of them testable.
    """
    if not text:
        return ""
    cleaned = strip_control(text).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)] + "…"


def message(lines: Sequence[str], limit: int = MAX_MESSAGE_CHARS) -> str:
    """The first few lines of a command's stderr, as one bounded sentence."""
    kept = [clip(line, 120) for line in lines if line and line.strip()]
    return clip(" · ".join(kept[:MAX_ERROR_LINES]), limit) or "the command gave no explanation"


def decode(raw: bytes) -> str:
    """Bytes → text, the way the capture path already does it (§9: never assume UTF-8).

    Named, because the fixtures include the undecodable ones: `errors="replace"` is the documented
    repair, and a `UnicodeDecodeError` escaping here would be the crash §6 forbids.
    """
    return raw.decode("utf-8", "replace")


def split_lines(text: str) -> list[str]:
    """Whole captured output into lines the parsers can trust.

    `\r\n` and a lone `\r` are both line endings, NULs go, and an empty line stays a line rather
    than becoming a record — the line count is what `QueryResult.held` reports. Lines that arrive
    through `LauncherService` have already been split and sanitised; this is the shape the fixtures
    take, so both paths feed the parsers the same thing.
    """
    if not text:
        return []
    normalised = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    if not normalised:
        return []
    return normalised.split("\n")


# -- argv construction (data, never interpolated) ------------------------------------

def dpkg_show_argv(tools: AptTools, patterns: Sequence[str]) -> tuple[str, ...]:
    """One `dpkg-query --show`: the installed-page and installed-state queries."""
    return (*tools.dpkg_query, "--no-pager", "--show", f"--showformat={SHOW_FORMAT}", *patterns)


def installed_patterns(page: int = 0, term: str = "") -> tuple[str, ...]:
    """The pattern list for one installed-list page: a name range, or an explicit filter.

    A filter is wrapped as `*term*`. `dpkg-query(1)` documents that a pattern with no wildcard is a
    *substring* match, so the wrap only makes that explicit — and, the part that matters for safety,
    it means the argument can never start with `-` and be read as an option by dpkg itself. The term
    has already passed `SEARCH_TERM`, so it carries no glob metacharacter to escape.
    """
    if term:
        return (f"*{term}*",)
    return (PAGES[page % PAGE_COUNT][1],)


def installed_label(page: int = 0, term: str = "") -> str:
    """What one installed page is called, in the status line and the launcher's title."""
    if term:
        return f"matching {clip(term, 32)}"
    return PAGES[page % PAGE_COUNT][0]


def literal_pattern(term: str) -> str:
    """A typed term as a regex that can only match itself, one bracket expression per character.

    `apt-cache search` takes a POSIX extended regex, so a bare `.` `+` `*` `[` in what the user
    typed would change what is searched. Bracketing every character is the portable way to say
    "literal": POSIX reads a leading `]` as data and a `-` as data when it is a class's only member,
    so `[-]` is a class holding exactly one character — which also means the pattern starts with `[`
    and can never look like an option to `apt-cache`.
    """
    return "".join(f"[{char}]" for char in term)


def search_argv(tools: AptTools, term: str) -> tuple[str, ...]:
    """`apt-cache search --names-only` over a literal term (`apt-cache(8)`)."""
    return (*tools.apt_cache, "search", "--names-only", literal_pattern(term))


def detail_argv(tools: AptTools, name: str) -> tuple[str, ...]:
    """`apt-cache show <package>` — the control stanzas of every version apt knows."""
    return (*tools.apt_cache, "show", require_name(name))


def plan_argv(tools: AptTools) -> tuple[str, ...]:
    """The upgradable query: a lock-free, no-action simulation, never a transaction.

    `--simulate` is what makes this a read (`apt-get(8)`: "do not actually change the system …
    Locking will be disabled"), and `--no-color` keeps ANSI out of the captured text even if the tool
    ever decides its output is a terminal.
    """
    return (*tools.apt_get, "--no-color", "--quiet", "--quiet", "--simulate", "upgrade")


# -- the composed actions -----------------------------------------------------------

#: The three transaction verbs as argv templates. The verb is a constant and the package name is
#: validated, so nothing else can enter: no option, no second package, no version pin, no shell
#: word. `apt` rather than `apt-get` because `apt(8)` is Debian's documented human front-end for
#: these verbs, which keeps the argv the app may attempt and the command it prints the same tool.
ACTION_VERBS: dict[str, tuple[str, ...]] = {
    "install": (TOOL_APT, "install"),
    "upgrade": (TOOL_APT, "upgrade"),
    "remove": (TOOL_APT, "remove"),
}
ACTION_LABELS: dict[str, str] = {
    "install": _("Install"),
    "upgrade": _("Upgrade"),
    "remove": _("Remove"),
}
ACTION_QUESTIONS: dict[str, str] = {
    "install": _("this would fetch {name} and whatever it depends on"),
    "upgrade": _("this would move {name}{movement}, dependencies included"),
    "remove": _("this would take {name}'s files with it and leave its configuration behind"),
}
#: The prefix a human needs to become root in their *own* shell. It exists only inside the text this
#: module composes: `ELEVATED_PREFIX` is never part of an argv, is never passed to
#: `LauncherService.launch`/`launch_pty`/`run_interactive`, and no shell ever sees it. §9's "never
#: elevate" is implemented as that absence and pinned by `tests/test_apt.py` (the dry-run harness
#: inspects every vector the launcher was handed) and by the standing exec-safety tests.
#:
#: **What the confirmation actually does** (§11 P17's scope, P8's pattern). After the naming
#: confirmation the app attempts the *non-elevated* argv (`apt install curl`) through the launcher's
#: capture path, exactly as P8 attempts `loginctl suspend`. On Debian that attempt cannot become a
#: transaction: `apt` takes the dpkg frontend lock before it downloads or unpacks anything, and an
#: unprivileged process cannot open it. Measured on this box, all three verbs answer
#:
#:     Error: Could not open lock file /var/lib/dpkg/lock-frontend - open (13: Permission denied)
#:     Error: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), are you root?
#:
#: and exit 100 in well under a second (`tests/fixtures/apt/action_refusal.err` records it) — no
#: download, no state change, no password prompt (stdin is `DEVNULL`, and the app passes no
#: `--assume-yes`, which `apt-get(8)` says is the option that would let it continue unattended).
#: The refusal is therefore the designed outcome, and the app's job is to make it *useful*: surface
#: the exact `sudo apt …` text and let the user copy it.
#:
#: **The one case the app does not attempt at all**: if the desktop itself is running as root, an
#: "attempt at user privilege" *is* a privileged transaction, and §9 forbids that outright.
#: `may_attempt()` says so, the view then composes and prints without launching anything, and
#: `tests/test_apt.py` pins the branch. Nothing about the refusal path depends on the difference:
#: the command text is surfaced either way.
ELEVATED_PREFIX = "sudo"
#: The refusal's own words, matched only to *explain* a non-zero exit. Decisions are made on the
#: exit code (`apt(8)`: 100 on error), never on this text, because these strings are translated.
ROOT_REFUSALS: tuple[str, ...] = ("are you root", "permission denied", "lock-frontend", "policykit")


def require_name(name: str) -> str:
    """A package name, or a refusal that explains itself.

    The one gate between untrusted metadata and a command template. It applies to *every* name,
    including names that arrived in `apt`'s own output: that output is data, not an authority (§9),
    and a repository that ever printed `x --help`, `a; rm -rf /` or `-oAPT::Color=false` in a name
    field stops here rather than changing what a composed command means.
    """
    cleaned = (name or "").strip()
    if not PACKAGE_NAME.match(cleaned):
        raise ValueError(
            f"{clip(name, 40) or '(nothing)'} is not a package name — letters, digits and "
            "+ . _ - only, 2–128 characters, no options and no version pins"
        )
    return cleaned


def action_argv(action: str, name: str) -> tuple[str, ...]:
    """The transaction argv at *this* desktop's privilege — never elevated (§9).

    Returned as a tuple of plain tokens: `sudo`, `su`, `pkexec`, `sh` and `-c` are not in this
    vocabulary and cannot reach it, because the verb comes from `ACTION_VERBS` and the name has
    passed `require_name`.
    """
    verb = ACTION_VERBS.get(action)
    if verb is None:
        raise ValueError(f"unknown package action {action!r}")
    return (*verb, require_name(name))


def action_command(action: str, name: str) -> str:
    """The exact command for the user to run themselves — text to copy, never an argv to run.

    `shlex.join` is what P2's `Launch.command` already uses for the same job: POSIX quoting by the
    standard library rather than by hand, so a name that ever needed quoting would be quoted. The
    validation grammar means none does — that is the point of validating first.
    """
    return shlex.join((ELEVATED_PREFIX, *action_argv(action, name)))


def may_attempt(euid: Optional[int] = None) -> bool:
    """May the app attempt a non-elevated transaction? Not when this desktop *is* root (§9)."""
    return (os.geteuid() if euid is None else euid) != 0


@dataclass(frozen=True)
class ActionPlan:
    """One composed action: what it is, what it says, what it would run, what it prints."""

    action: str
    label: str
    name: str
    argv: tuple[str, ...]
    command: str
    title: str
    question: str
    hint: str


def action_plan(action: str, name: str, row: Optional["PackageRow"] = None) -> ActionPlan:
    """Compose one action's argv, its display command, and the words of its confirmation.

    The dialog names the package and the verb — §7's rule, the one P8 applies to power actions — and
    install, upgrade and removal get different sentences, so no answer can be given to the wrong
    question. The upgrade sentence quotes the current and candidate versions the upgradable page
    already holds (§8: reuse the data rather than asking apt again).
    """
    argv = action_argv(action, name)
    command = action_command(action, name)
    label = ACTION_LABELS[action]
    movement = ""
    if action == "upgrade" and row is not None:
        if row.version and row.candidate:
            movement = f" from {row.version} to {row.candidate}"
        elif row.candidate:
            movement = f" to {row.candidate}"
    body = ACTION_QUESTIONS[action].format(name=name, movement=movement)
    return ActionPlan(
        action=action,
        label=label,
        name=name,
        argv=argv,
        command=command,
        title=_("{label} {name}?").format(label=label, name=clip(name, 48)),
        question=_(
            "{label} {name}: {body}. nhsd never elevates and never prompts for a password — if "
            "apt refuses, it prints the exact command for you to run yourself.\n\n{command}"
        ).format(label=label, name=name, body=body, command=command),
        hint=_("y attempt at user privilege · n/esc do nothing"),
    )


@dataclass(frozen=True)
class ActionRun:
    """One finished (or refused, or stopped, or never-started) action attempt."""

    attempted: bool = True
    exit_code: Optional[int] = None
    state: str = "exited"
    summary: str = ""
    error: str = ""
    settled: bool = True
    stopped: bool = False        # the app stopped a child that would not answer in time
    spawn_failed: bool = False   # `apt` itself could not be started at all
    seconds: float = ACTION_SECONDS

    @property
    def changed_anything(self) -> bool:
        """True only when apt answered success at user privilege and the app ran the argv.

        The app itself changes nothing: there is no elevated path, no `--assume-yes`, no retry, and
        an unsettled child is stopped rather than left to finish (§7).
        """
        return self.attempted and self.settled and not self.spawn_failed and self.exit_code == 0


@dataclass(frozen=True)
class ActionReport:
    """The words and the command the app shows after an action — always both.

    A refusal is never silently swallowed: the notification carries the exact `sudo apt …` text and
    the view keeps it for `c` to copy through P9's clipboard seam (§11 P13, §11 P9).
    """

    plan: ActionPlan
    tone: str
    body: str
    needs_root: bool = False

    @property
    def command(self) -> str:
        return self.plan.command


def _mentions_root(result: ActionRun) -> bool:
    """Did the refusal say *why*? A display-only classification, never a decision (§9: text is data).

    The exit code is what the app acts on; these strings only decorate the message, because apt's
    own words are translated (`apt(8)` prints "are you root?" in English here).
    """
    haystack = f"{result.summary} {result.error}".lower()
    return any(marker in haystack for marker in ROOT_REFUSALS)


def action_outcome(plan: ActionPlan, result: ActionRun) -> ActionReport:
    """Turn one attempt into what the user is told. Every branch is visible; none is swallowed.

    Refusal is the designed outcome, not an error state: apt needs root, so the exact elevated
    *text* is surfaced with the reason that was actually reported (§5: a failure is seen, not only
    logged). The elevated text is never handed to an execution API — the only thing returned here
    that could ever run is `plan.argv`, and the caller has already run it, or refused to.
    """
    if not result.attempted:
        # The desktop is root: there is no such thing as a user-privilege attempt here, so the app
        # starts nothing at all and says why (§9's elevation ban, not an error state).
        return ActionReport(
            plan=plan,
            tone="warning",
            body=_(
                "nhsd is running as root, so this app will not attempt a package transaction — run "
                "it yourself: {command}"
            ).format(command=plan.command),
            needs_root=True,
        )
    if result.spawn_failed:
        return ActionReport(
            plan,
            "error",
            _("{reason} — run this yourself: {command}").format(
                reason=result.error or _("apt could not be started"), command=plan.command
            ),
            needs_root=_mentions_root(result),
        )
    if not result.settled:
        return ActionReport(
            plan,
            "error",
            _("{label} {name} did not answer within {seconds}s and was stopped "
              "— run this yourself: {command}").format(
                label=plan.label, name=plan.name, seconds=f"{result.seconds:.0f}", command=plan.command
            ),
            needs_root=_mentions_root(result),
        )
    if result.exit_code == 0:
        # Unprivileged apt answered *success*. That is only possible on a system that deliberately
        # lets this user drive dpkg; say what ran, and never imply the app asked for more.
        return ActionReport(
            plan,
            "warning",
            _(
                "{command} completed at user privilege — nhsd did not elevate and did not prompt. "
                "Verify the result with your package manager's own log."
            ).format(command=plan.command),
            needs_root=False,
        )
    detail = result.summary or _("apt exited {code}").format(code=result.exit_code)
    return ActionReport(
        plan,
        "warning",
        _("refused ({detail}) — nhsd never elevates. Run this yourself: {command}").format(
            detail=detail, command=plan.command
        ),
        needs_root=_mentions_root(result),
    )


# -- the data ------------------------------------------------------------------------

@dataclass(frozen=True)
class PackageRow:
    """One package as the machine described it. Every field is untrusted text, already clipped."""

    name: str = ""
    version: str = ""
    state: str = ""            # mapped from dpkg's status letters; "available" for repo-only rows
    abbrev: str = ""           # the raw status code, kept so the UI can show the truth
    arch: str = ""
    section: str = ""
    summary: str = ""          # a one-line description, when the query carried one
    candidate: str = ""        # upgradable rows: the version the simulation would install
    origin: str = ""           # upgradable rows: where that version comes from
    kind: str = "package"      # installed | available | upgrade | removal

    @property
    def present(self) -> bool:
        """Is something of this package actually on the system?"""
        return self.state in INSTALLED_STATES

    @property
    def upgradable(self) -> bool:
        return bool(self.candidate)


@dataclass(frozen=True)
class QueryResult:
    """The outcome of one query — data, including the data about it having gone wrong.

    `state` is the whole contract the view branches on: `ok` (rows), `empty` (a clean command with
    nothing in it), `capped` (rows, but the capture window dropped lines, `total` says how many there
    were), `failed` (a non-zero command, `error` explains), `absent` (a tool is not on PATH, or the
    spawn itself failed — nothing ran), `timeout` (the child was stopped after its budget).
    """

    kind: str = "query"
    rows: tuple[PackageRow, ...] = ()
    state: str = "ok"
    error: str = ""
    total: int = 0
    held: int = 0
    malformed: int = 0
    skipped: int = 0
    duration_ms: float = 0.0
    argv: tuple[str, ...] = ()
    exit_code: Optional[int] = None
    label: str = ""

    @property
    def usable(self) -> bool:
        """A state the view can paint rows over — or an honest emptiness."""
        return self.state in ("ok", "capped", "empty")

    @property
    def capped(self) -> bool:
        return self.state == "capped"

    @property
    def dropped(self) -> int:
        """Lines the capture window could not carry (§8: said, not hidden)."""
        return max(0, self.total - self.held)


@dataclass(frozen=True)
class DetailRecord:
    """One `apt-cache show` stanza, field by field, nothing invented."""

    version: str = ""
    arch: str = ""
    section: str = ""
    priority: str = ""
    origin: str = ""
    maintainer: str = ""
    homepage: str = ""
    source: str = ""
    installed_size: str = ""
    size: str = ""
    summary: str = ""
    body: tuple[str, ...] = ()
    depends: tuple[str, ...] = ()
    dropped: int = 0            # dependency entries left out by MAX_DEPENDS
    body_lines: int = 0         # body lines the record really had, before the bound
    body_bytes: int = 0         # and their size, likewise


@dataclass(frozen=True)
class PackageDetail:
    """The answer to "what is this package": repository records, the installed fact, how it went."""

    name: str = ""
    records: tuple[DetailRecord, ...] = ()
    installed: Optional[PackageRow] = None
    state: str = "ok"
    error: str = ""
    notes: tuple[str, ...] = ()
    malformed: int = 0
    dropped_records: int = 0
    duration_ms: float = 0.0
    argvs: tuple[tuple[str, ...], ...] = ()

    @property
    def usable(self) -> bool:
        return self.state in ("ok", "empty")


# -- parsing (pure: text in, data out; no I/O, no widgets) ---------------------------

def status_words(abbrev: str) -> tuple[str, str]:
    """`"ii  "` → `("ii", "installed")`. Unknown codes stay visible as what they are.

    `dpkg-query(1)` defines `db:Status-Abbrev` as want + status + error flag. The error flag is not
    dropped: an `R` (reinst-required) is exactly the thing a viewer must not hide, and the man page
    says an uppercase state letter means "likely to cause severe problems" — a reason to show it, not
    to normalise it away.
    """
    code = strip_control(abbrev).strip()
    if not code:
        return "", "unknown"
    want = _WANT.get(code[0].lower(), "")
    state = _STATE.get(code[1], "unknown") if len(code) > 1 else "unknown"
    flag = code[2:] if len(code) > 2 else ""
    if flag:
        state = f"{state}+{flag}"
    if state == "unknown" and want in ("", "unknown"):
        return abbrev, "unknown"
    return code, state


def parse_dpkg_rows(text: str) -> tuple[list[PackageRow], int]:
    """`dpkg-query --show` records → rows, plus a malformed count.

    A record needs a name; a missing version/arch/section stays an empty string that the view prints
    as `?` rather than a fabricated value (real rows like `adbd` genuinely have no Section and
    `bash-doc` no Version — both are in `installed_range.txt`). Lines without the separator, or whose
    name is empty after sanitising, are counted and skipped: `unexpected_headings.txt` feeds this
    parser a `Listing…`, a translated header, a `Progress:` line and a tab-only line, and none of
    them becomes a package.
    """
    rows: list[PackageRow] = []
    malformed = 0
    for line in split_lines(text):
        if not line.strip():
            continue
        if FIELD_SEP not in line:
            malformed += 1
            continue
        parts = line.split(FIELD_SEP, FIELD_COUNT - 1)
        fields = [clip(part, MAX_FIELD_CHARS) for part in parts]
        fields += [""] * (FIELD_COUNT - len(fields))
        name, version, abbrev, arch, section = fields[:FIELD_COUNT]
        if not name:
            malformed += 1
            continue
        code, state = status_words(abbrev)
        rows.append(
            PackageRow(
                name=name,
                version=version,
                state=state,
                abbrev=code,
                arch=arch,
                section=section,
                kind="installed" if state in INSTALLED_STATES else "available",
            )
        )
        if len(rows) >= MAX_ROWS:
            break
    return rows, malformed


_INST = re.compile(r"\AInst\s+(?P<rest>.*)\Z")
_CONF = re.compile(r"\AConf\s+(?P<rest>.*)\Z")
_REMV = re.compile(r"\ARemv\s+(?P<rest>.*)\Z")
_MARKERS = ((_INST, "upgrade"), (_REMV, "removal"), (_CONF, "plan"))
# `Inst bash [5.2.37-2+b10] (5.3-1 Debian Backports:stable-backports [arm64])` — one line of apt's
# documented simulated-plan grammar. The candidate group runs to the *last* `)` because the origin
# string legitimately holds spaces and a nested `[arch]` bracket, and a `Remv` line can carry a
# second bracket group of held dependencies after the version (`plan_with_removals.txt` records
# both). Which is precisely why this is a grammar and not a whitespace split.
_PLAN = re.compile(
    r"\A(?P<name>\S+)"
    r"(?:\s+\[(?P<current>[^\]]*)\])?"
    r"(?:\s+\((?P<group>.*)\))?"
    r"(?:\s+\[[^\]]*\])*\s*\Z"
)
#: apt's own narration in a simulated run: `apt-get(8)`'s NOTE banner and its indented continuation
#: lines, the progress chatter that survives at quiet level 1, its "The following packages …"
#: headings, its summary counts, and the severity-prefixed messages. Recognised as *narrative* so a
#: clean plan is not reported as a page of unreadable records — while a line that looks like a
#: package operation and still cannot be read is. The indented rule is the load-bearing one: every
#: `Inst`/`Conf`/`Remv` line starts at column 0 (verified against `plan_with_removals.txt`, where
#: apt's own indented package lists sit between the narration and the plan), so indentation is a
#: format fact, not a guess.
_NARRATION = re.compile(
    r"\A(NOTE:|WARNING:|Reading |Building |Calculating |The following |E:|W:|I:|N:|Error:|"
    r"Warning:|Progress:|Listing|\d+[a-z?]* upgraded|dpkg-query:|apt-get:|apt-cache:|apt:)"
)


def parse_plan_rows(text: str) -> tuple[list[PackageRow], int]:
    """`apt-get --simulate`'s plan lines → rows (`Conf` / `Remv` / `Inst`, one dpkg op per line).

    `Conf` repeats an operation `Inst` has already reported, so it is recognised and dropped rather
    than shown as a second package. Narration is skipped as above. The caller decides from the exit
    code whether an empty plan means "nothing to do" or "the solve failed" (`plan_state`).
    """
    rows: list[PackageRow] = []
    malformed = 0
    for line in split_lines(text):
        if not line.strip():
            continue
        # Indented first (apt's own wrapping: NOTE continuations and package lists), then the
        # recognised narration; anything else that is not a readable plan line is counted.
        if line[:1] in (" ", "\t") or _NARRATION.match(line.strip()):
            continue
        entry = line.strip()
        for marker, kind in _MARKERS:
            matched = marker.match(entry)
            if matched:
                break
        else:
            malformed += 1
            continue
        if kind == "plan":
            continue
        match = _PLAN.match(matched.group("rest"))
        if match is None or not match.group("name"):
            malformed += 1
            continue
        name = clip(match.group("name"), MAX_FIELD_CHARS)
        current = clip(match.group("current") or "", MAX_FIELD_CHARS)
        candidate, origin = "", ""
        group = match.group("group") or ""
        if group:
            head, _, tail = group.partition(" ")
            candidate = clip(head, MAX_FIELD_CHARS)
            origin = clip(tail, MAX_FIELD_CHARS)
        rows.append(
            PackageRow(
                name=name,
                version=current if kind == "upgrade" else "",
                state="installed" if kind == "upgrade" else "not-installed",
                candidate=candidate,
                origin=origin,
                kind=kind,
            )
        )
        if len(rows) >= MAX_ROWS:
            break
    return rows, malformed


SEARCH_SEPARATOR = " - "


def parse_search_rows(text: str) -> tuple[list[PackageRow], int]:
    """`apt-cache search` output as `name - summary`, split on the *first* separator only.

    The separator is what `apt-cache(8)` prints between the two fields. Summaries legitimately
    contain ` - ` and ` -- ` (`alsa-ucm-conf - Configuration files and profiles for ALSA drivers --
    development files` is real output), so this splits once and never on whitespace; a line without
    the separator is counted as malformed, which is what catches a translated heading or a banner.
    """
    rows: list[PackageRow] = []
    malformed = 0
    for line in split_lines(text):
        entry = line.strip()
        if not entry:
            continue
        if SEARCH_SEPARATOR not in entry:
            malformed += 1
            continue
        name, summary = entry.split(SEARCH_SEPARATOR, 1)
        name = clip(name, MAX_FIELD_CHARS)
        if not name:
            malformed += 1
            continue
        rows.append(
            PackageRow(
                name=name,
                summary=clip(summary, MAX_SUMMARY_CHARS),
                state="available",
                kind="available",
            )
        )
        if len(rows) >= MAX_ROWS:
            break
    return rows, malformed


_FIELD = re.compile(r"\A(?P<key>[A-Za-z0-9][A-Za-z0-9-]{0,63}):\s?(?P<value>.*)\Z")


def parse_control_records(text: str) -> tuple[list[DetailRecord], int, int]:
    """Debian control stanzas (`deb-control(5)`): `Field: value`, continuation on a space.

    Returns (records, malformed, dropped). Deliberately not a whitespace-column split and not
    line-number based: a blank line ends a record; a leading single space continues the last field
    (the ` .` convention for a blank line inside a description is data and stays visible); unknown
    fields are ignored rather than rejected, because a repository may add any field at any time; a
    description is taken from `Description` *or* `Description-<lang>`, preferring the plain name —
    this box's apt prints `Description-en:`, and neither spelling is something to assume (§9). A
    second `Package:` line with no separating blank line starts a new record, because one stanza
    cannot have two names: that is the shape of a glued or truncated record.
    """
    records: list[DetailRecord] = []
    malformed = 0
    dropped = 0
    current: dict[str, list[str]] = {}
    last_key = ""

    def close() -> bool:
        """Finish one stanza. False means the record bound is full and later ones are dropped."""
        nonlocal current, last_key, dropped
        if current:
            if len(records) >= MAX_STANZAS:
                dropped += 1
                current, last_key = {}, ""
                return False
            records.append(_record_from(current))
        current, last_key = {}, ""
        return True

    for line in split_lines(text):
        if not line.strip():
            # `close()` counts a dropped stanza and keeps going: the *number* past the bound is what
            # the panel tells the user, so scanning stops only at the end of the (window-bounded) text.
            close()
            continue
        if line[:1] in (" ", "\t"):
            if not last_key:
                # a continuation with no stanza, or no previous field, to belong to
                malformed += 1
                continue
            current.setdefault(last_key, []).append(line[1:])
            continue
        match = _FIELD.match(line)
        if match is None:
            malformed += 1
            continue
        key, value = match.group("key"), match.group("value")
        if key == "Package" and current.get("Package"):
            # A glued record: one stanza cannot hold two names, so close this one and carry on.
            close()
        last_key = key
        current.setdefault(key, []).append(value)
    close()
    return records, malformed, dropped


def _first(record: dict[str, list[str]], *keys: str) -> str:
    for key in keys:
        values = record.get(key)
        if values:
            return values[0]
    return ""


def _description(record: dict[str, list[str]]) -> str:
    if record.get("Description"):
        return "\n".join(record["Description"])
    if record.get("Description-en"):
        return "\n".join(record["Description-en"])
    for key, values in record.items():
        if key.startswith("Description-") and values:
            return "\n".join(values)
    return ""


def _record_from(record: dict[str, list[str]]) -> DetailRecord:
    description = _description(record)
    lines = description.split("\n") if description else []
    summary = clip(lines[0], MAX_SUMMARY_CHARS) if lines else ""
    body: list[str] = []
    for line in lines[1:]:
        if len(body) >= MAX_LINES_PER_RECORD:
            break
        entry = line.strip()
        body.append(clip("" if entry == "." else entry, MAX_SUMMARY_CHARS))
        while sum(len(item.encode("utf-8")) + 1 for item in body) > MAX_BYTES_PER_RECORD:
            body.pop()
    raw_depends = _first(record, "Depends", "Pre-Depends")
    tokens = [clip(item, MAX_FIELD_CHARS) for item in raw_depends.split(",") if item.strip()]
    depends = tuple(tokens[:MAX_DEPENDS])
    return DetailRecord(
        version=clip(_first(record, "Version"), MAX_FIELD_CHARS),
        arch=clip(_first(record, "Architecture"), MAX_FIELD_CHARS),
        section=clip(_first(record, "Section"), MAX_FIELD_CHARS),
        priority=clip(_first(record, "Priority"), MAX_FIELD_CHARS),
        origin=clip(_first(record, "Origin"), MAX_FIELD_CHARS),
        maintainer=clip(_first(record, "Maintainer"), MAX_FIELD_CHARS),
        homepage=clip(_first(record, "Homepage"), MAX_FIELD_CHARS),
        source=clip(_first(record, "Source"), MAX_FIELD_CHARS),
        installed_size=clip(_first(record, "Installed-Size"), MAX_FIELD_CHARS),
        size=clip(_first(record, "Size"), MAX_FIELD_CHARS),
        summary=summary,
        body=tuple(body),
        depends=depends,
        dropped=max(0, len(tokens) - len(depends)),
        body_lines=max(0, len(lines) - 1),
        body_bytes=sum(len(item.encode("utf-8")) + 1 for item in body),
    )


def plan_state(exit_code: Optional[int], rows: Sequence[PackageRow]) -> tuple[str, str]:
    """`apt-get(8)`: "returns zero on normal operation, decimal 100 on error".

    So exit 0 with no `Inst` line genuinely means nothing is upgradable — that is
    `upgradable_none.txt`, this box's real answer — while 100 (a failed solve, an unreadable cache)
    is a failure whose `E:` lines are shown instead of being painted as an empty list. §17 requires
    the two be distinguishable, and the exit code does it without parsing one translated word.
    """
    if exit_code not in (0, None):
        return "failed", f"apt-get exited {exit_code}"
    return ("ok", "") if rows else ("empty", "")


# -- the service ---------------------------------------------------------------------

@dataclass
class _Captured:
    """What one finished launch left behind: the text, and the truth about how much there was."""

    text: str = ""
    err: tuple[str, ...] = ()
    produced: int = 0
    exit_code: Optional[int] = None
    state: Optional[ProcessState] = None
    error: str = ""
    duration_ms: float = 0.0
    timed_out: bool = False

    @property
    def held(self) -> int:
        return len(split_lines(self.text))


class AptService:
    """Package information, asked through `LauncherService` and answered as data (§5, §11 P17)."""

    def __init__(
        self,
        launcher: LauncherService,
        tools: Optional[AptTools] = None,
        *,
        query_seconds: float = QUERY_SECONDS,
        plan_seconds: float = PLAN_SECONDS,
        action_seconds: float = ACTION_SECONDS,
    ) -> None:
        self._launcher = launcher
        self.tools = tools or AptTools()
        self._query_seconds = max(0.05, float(query_seconds))
        self._plan_seconds = max(0.05, float(plan_seconds))
        self._action_seconds = max(0.05, float(action_seconds))
        # The last answer per (kind, label), so a resize or a page flip repaints without asking the
        # machine again (§8: never re-do work the data already answers). Bounded by MAX_ROWS, and
        # dropped wholesale by `forget_cache` when the window closes.
        self._cache: dict[str, QueryResult] = {}

    # -- availability (§6: a machine without apt is a state, not a crash) ----------------

    def missing_tools(self) -> tuple[str, ...]:
        """Which query tools this box does not have. Empty is the normal case."""
        return self.tools.missing()

    def cached(self, key: str) -> Optional[QueryResult]:
        return self._cache.get(key)

    def forget_cache(self) -> None:
        self._cache.clear()

    # -- the queries ---------------------------------------------------------------------

    async def installed(self, page: int = 0, term: str = "") -> QueryResult:
        """One page of the installed list: a name range, or every package matching `term`."""
        safe = (term or "").strip()
        if safe and not SEARCH_TERM.match(safe):
            return QueryResult(
                kind="installed",
                state="failed",
                error=(
                    f"{clip(safe, 40)} is not a package filter — use 2–64 characters of letters, "
                    "digits, + . _ -"
                ),
                label=installed_label(page),
            )
        label = installed_label(page, safe)
        result = await self._query(
            "installed",
            dpkg_show_argv(self.tools, installed_patterns(page, safe)),
            f"Packages {label}",
            self._query_seconds,
            parse_dpkg_rows,
            label=label,
        )
        present = tuple(row for row in result.rows if row.present)
        result = replace(result, rows=present, skipped=len(result.rows) - len(present))
        if not present and result.state == "ok":
            result = replace(result, state="empty")
        self._cache[f"installed:{label}"] = result
        return result

    async def upgradable(self) -> QueryResult:
        """What `apt-get --simulate upgrade` would install — read-only, lock-free, never run."""
        result = await self._query(
            "upgradable",
            plan_argv(self.tools),
            "Upgradable packages",
            self._plan_seconds,
            parse_plan_rows,
            label="upgradable",
            empty_is_clean=True,
        )
        upgrades = tuple(row for row in result.rows if row.kind == "upgrade")
        result = replace(
            result,
            rows=upgrades,
            skipped=result.skipped + len(result.rows) - len(upgrades),
        )
        if result.state == "ok" and not upgrades:
            result = replace(result, state="empty")
        self._cache["upgradable"] = result
        return result

    async def search(self, term: str) -> QueryResult:
        """Available package names containing a literal term, ranked inside the held window."""
        safe = (term or "").strip()
        if not SEARCH_TERM.match(safe):
            return QueryResult(
                kind="search",
                state="failed",
                error=(
                    f"{clip(safe, 40) or '(nothing)'} cannot be searched — a term is 2–64 "
                    "characters of letters, digits, + . _ -"
                ),
                label=safe,
            )
        result = await self._query(
            "search",
            search_argv(self.tools, safe),
            f"Search {safe}",
            self._query_seconds,
            parse_search_rows,
            label=safe,
        )
        result = replace(result, rows=rank_rows(result.rows, safe))
        if result.state == "ok" and not result.rows:
            result = replace(result, state="empty")
        self._cache[f"search:{safe}"] = result
        return result

    async def detail(self, name: str) -> PackageDetail:
        """Everything the two read-only queries say about one package.

        Two subprocesses *per selection* — `apt-cache show` for the repository's stanzas,
        `dpkg-query --show` for what is actually on the system — and never one per row: a 4 000-row
        list costs apt nothing until the user picks a package (§8).
        """
        started = time.perf_counter()
        try:
            clean = require_name(name)
        except ValueError as error:
            return PackageDetail(name=clip(name, 48), state="failed", error=str(error))
        show = (*self.tools.apt_cache, "show", clean)
        status = dpkg_show_argv(self.tools, (clean,))
        show_capture = await self._capture(show, f"Show {clean}", self._query_seconds)
        status_capture = await self._capture(status, f"Status {clean}", self._query_seconds)

        notes: list[str] = []
        records: list[DetailRecord] = []
        malformed = 0
        dropped = 0
        state = "ok"
        error = ""
        if show_capture.state is ProcessState.FAILED:
            state, error = "absent", show_capture.error or "apt-cache could not be started"
        elif show_capture.timed_out or show_capture.state is ProcessState.STOPPED:
            state, error = "timeout", "apt-cache show did not answer in time"
        else:
            records, malformed, dropped = await asyncio.to_thread(
                parse_control_records, show_capture.text
            )
            if not records:
                # `apt-cache(8)` answers a name it does not know with `E: No packages found` and
                # exit 100 (`detail_missing.err`): "not in any list" is what the user needs to
                # hear, not a stack of diagnostics.
                state = "empty"
                if show_capture.exit_code not in (0, None):
                    error = message(show_capture.err) or f"apt-cache exited {show_capture.exit_code}"
            elif show_capture.exit_code not in (0, None):
                error = message(show_capture.err)

        installed_rows, status_malformed = await asyncio.to_thread(
            parse_dpkg_rows, status_capture.text
        )
        installed = next((row for row in installed_rows if row.name == clean), None)
        if status_capture.state is ProcessState.FAILED:
            notes.append(f"installed state unavailable: {clip(status_capture.error, 120)}")
        elif status_capture.timed_out or status_capture.state is ProcessState.STOPPED:
            notes.append("installed state query did not answer in time")
        elif installed is None and status_capture.exit_code not in (0, None, 1):
            # exit 1 is dpkg-query's documented "no package found": this package is simply not
            # installed. Anything else is said, because a broken dpkg database is worth knowing.
            notes.append(
                "installed state query failed: "
                f"{message(status_capture.err) or f'exit {status_capture.exit_code}'}"
            )
        malformed += status_malformed
        if dropped:
            notes.append(f"{dropped} further version record(s) left out of the display")

        return PackageDetail(
            name=clean,
            records=tuple(records),
            installed=installed,
            state=state,
            error=error,
            notes=tuple(notes),
            malformed=malformed,
            dropped_records=dropped,
            duration_ms=(time.perf_counter() - started) * 1000.0,
            argvs=(show, status),
        )

    # -- the action attempt (§9: user privilege only, never elevated) ---------------------

    async def attempt(self, plan: ActionPlan, *, euid: Optional[int] = None) -> ActionRun:
        """Attempt one composed action at the privilege this desktop already has — or refuse to.

        There is one door and it is the launcher's batch path, the same one P8's power actions use:
        argv list, `DEVNULL` stdin, own process group, bounded wait, no elevation, no password, no
        retry, and never a shell (§5/§9). `may_attempt` answers no when the desktop is root, and
        then nothing is launched at all — a privileged transaction is not something this app can be
        asked to start, so the caller goes straight to printing the command.
        """
        if not may_attempt(euid):
            LOG.info("action %s not attempted: this desktop runs as root (§9)", plan.command)
            return ActionRun(
                attempted=False,
                state="refused",
                error="nhsd runs as root — the app will not attempt a package transaction",
                seconds=self._action_seconds,
            )
        missing = self.tools.missing((TOOL_APT,))
        if missing:
            return ActionRun(
                spawn_failed=True,
                state="failed",
                error=f"{missing[0]}: command not found",
                seconds=self._action_seconds,
            )
        launch = await self._launcher.launch(list(plan.argv), title=f"{plan.label} {plan.name}")
        settled = await self._launcher.await_exit(launch, timeout=self._action_seconds)
        stopped = False
        if not settled and launch.alive:
            stopped = True
            await self._launcher.stop(launch)
        elif not settled:
            # It answered in the race between the timeout and the check: that is a settled answer,
            # and it is not the same thing as the app having stopped a child that would not answer.
            settled = not launch.alive
        err_lines, _cursor = launch.tail("err", 0)
        run = ActionRun(
            exit_code=launch.exit_code,
            state=launch.state.value if launch.state else "exited",
            summary=clip(launch.exit_text, MAX_MESSAGE_CHARS),
            error=clip(launch.error or message(err_lines), MAX_MESSAGE_CHARS),
            settled=settled,
            stopped=stopped,
            spawn_failed=launch.state is ProcessState.FAILED,
            seconds=self._action_seconds,
        )
        LOG.info(
            "action attempt %s: %s",
            strip_control(shlex.join(plan.argv))[:MAX_MESSAGE_CHARS],
            run.summary,
        )
        self._release(launch)
        return run

    # -- the shared plumbing ---------------------------------------------------------------

    async def _query(
        self,
        kind: str,
        argv: tuple[str, ...],
        title: str,
        seconds: float,
        parse: Callable[[str], tuple[list[PackageRow], int]],
        *,
        label: str = "",
        empty_is_clean: bool = False,
    ) -> QueryResult:
        """One query, start to finish, returned as data. Nothing here raises at the UI.

        Availability is checked before the spawn, so a machine with no `apt-cache` gets a sentence
        rather than a `FAILED` launch and a notification nobody can act on. The exit code then
        decides between "empty" and "failed" — dpkg-query's documented 1, or `apt-get`'s documented
        0/100 pair — and `capped` is the capture window's own doing, reported with both numbers.
        Parsing runs on a worker thread: the text is already bounded by the window, but 4 000 records
        of splitting is not something the loop should pay for while it is answering keys (§8).
        """
        missing = self.tools.missing()
        if missing:
            return QueryResult(
                kind=kind,
                state="absent",
                error=f"{', '.join(missing)} is not available — package information is disabled",
                argv=argv,
                label=label,
            )
        capture = await self._capture(argv, title, seconds)
        rows: list[PackageRow] = []
        malformed = 0
        state = "ok"
        error = ""
        if capture.state is ProcessState.FAILED:
            state, error = "absent", capture.error or "the query could not be started"
        elif capture.timed_out or capture.state is ProcessState.STOPPED:
            state, error = "timeout", "the query did not answer in time and was stopped"
        else:
            rows, malformed = await asyncio.to_thread(parse, capture.text)
            if empty_is_clean and capture.state is ProcessState.EXITED:
                state, error = plan_state(capture.exit_code, rows)
                if error and capture.err:
                    error = f"{error}: {message(capture.err)}"
            elif capture.exit_code not in (0, None):
                if capture.exit_code == 1 and not rows:
                    state = "empty"       # dpkg-query: "no file or package being found"
                else:
                    state, error = "failed", message(capture.err)
            elif not rows:
                state = "empty"
            elif capture.produced > capture.held:
                state = "capped"
        return QueryResult(
            kind=kind,
            # A failed, timed-out or impossible answer has no rows: half-parsed output behind an
            # error state would be exactly the "plausible wrong answer" §6 refuses to show.
            rows=tuple(rows) if state in ("ok", "capped", "empty") else (),
            state=state,
            error=error,
            total=max(capture.produced, len(rows)),
            held=capture.held,
            malformed=malformed,
            duration_ms=capture.duration_ms,
            argv=argv,
            exit_code=capture.exit_code,
            label=label,
        )

    async def _capture(self, argv: tuple[str, ...], title: str, seconds: float) -> _Captured:
        """Run one query through the capture path and hand back bounded text. Never raises.

        The subprocess is off the event loop by construction — `create_subprocess_exec` plus the
        launcher's own pumps — and the wait is the launcher's bounded `await_exit`. Whatever the
        child's outcome (an exit code, a spawn failure, an overrun this service stops), the result is
        data, and the finished launch leaves the launcher's table so nothing accumulates (§8).
        """
        started = time.perf_counter()
        launch = await self._launcher.launch(list(argv), title=title)
        timed_out = False
        try:
            settled = await self._launcher.await_exit(launch, timeout=seconds)
            if not settled and launch.alive:
                timed_out = True
                await self._launcher.stop(launch)
        except asyncio.CancelledError:
            # The window went away mid-query: the child must not outlive it (§7's cleanup rule).
            if launch.alive:
                with contextlib.suppress(Exception):
                    await self._launcher.kill(launch)
            self._release(launch)
            raise
        out, _ = launch.tail("out", 0)
        err, _ = launch.tail("err", 0)
        captured = _Captured(
            text="\n".join(out),
            err=tuple(err),
            produced=launch.produced_out,
            exit_code=launch.exit_code,
            state=launch.state,
            error=launch.error or "",
            duration_ms=(time.perf_counter() - started) * 1000.0,
            timed_out=timed_out,
        )
        self._release(launch)
        LOG.info(
            "apt query %s: %d/%d lines, %s, %.0f ms",
            clip(launch.title, 40),
            captured.held,
            captured.produced,
            strip_control(launch.exit_text)[:MAX_MESSAGE_CHARS],
            captured.duration_ms,
        )
        return captured

    def _release(self, launch: Launch) -> None:
        """Drop a finished launch's capture from the launcher's table (§8: no unbounded growth).

        A launch that has not settled yet gets the promise the terminal window already uses: forget
        it when the reaper finishes, so a stopped child cannot pin its output here for the session.
        """
        if not self._launcher.forget(launch.id) and launch.watch is not None:
            with contextlib.suppress(Exception):
                launch.watch.add_done_callback(lambda _task: self._launcher.forget(launch.id))


def rank_rows(rows: Sequence[PackageRow], term: str) -> tuple[PackageRow, ...]:
    """Deterministic order over what the window held: prefix matches first, then name.

    The capture window keeps the *last* lines a command printed, so a broad term can arrive as the
    tail of the alphabet. Re-sorting the held rows puts the closest matches first without a second
    subprocess, and the key is total (prefix, name, version) so two runs never disagree.
    """
    lowered = (term or "").lower()
    return tuple(
        sorted(
            rows,
            key=lambda row: (
                0 if lowered and row.name.lower().startswith(lowered) else 1,
                row.name.lower(),
                row.version,
            ),
        )
    )


__all__ = [
    "ACTION_LABELS",
    "ACTION_QUESTIONS",
    "ACTION_SECONDS",
    "ACTION_VERBS",
    "ActionPlan",
    "ActionReport",
    "ActionRun",
    "AptService",
    "AptTools",
    "DetailRecord",
    "ELEVATED_PREFIX",
    "FIELD_COUNT",
    "FIELD_SEP",
    "INSTALLED_STATES",
    "MAX_BYTES_PER_RECORD",
    "MAX_DEPENDS",
    "MAX_FIELD_CHARS",
    "MAX_LINES_PER_RECORD",
    "MAX_ROWS",
    "MAX_STANZAS",
    "MAX_SUMMARY_CHARS",
    "PAGE_COUNT",
    "PAGES",
    "PACKAGE_NAME",
    "PLAN_SECONDS",
    "QUERY_SECONDS",
    "QUERY_TOOLS",
    "ROOT_REFUSALS",
    "PackageDetail",
    "PackageRow",
    "QueryResult",
    "SEARCH_SEPARATOR",
    "SEARCH_TERM",
    "SHOW_FIELDS",
    "SHOW_FORMAT",
    "TOOL_APT",
    "TOOL_CACHE",
    "TOOL_DPKG",
    "TOOL_GET",
    "TOOLS",
    "action_argv",
    "action_command",
    "action_outcome",
    "action_plan",
    "clip",
    "decode",
    "detail_argv",
    "dpkg_show_argv",
    "installed_label",
    "installed_patterns",
    "literal_pattern",
    "may_attempt",
    "message",
    "parse_control_records",
    "parse_dpkg_rows",
    "parse_plan_rows",
    "parse_search_rows",
    "plan_argv",
    "plan_state",
    "rank_rows",
    "require_name",
    "search_argv",
    "split_lines",
    "status_words",
]
