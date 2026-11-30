"""Word-level spellcheck support: dictionary discovery, snapshot files, hunspell argv and output parsing.

§11 Phase A (docs/ai-integration.md). The brief's split holds: **this module never spawns a
process**. `services/launcher.py` is the desktop's only process parent (§5, pinned by AST), so
spellcheck asks the launcher for exactly two one-shot runs — `flag_argv` (which words are wrong)
and `suggest_argv` (what a wrong word could be) — and this module answers what to run, where the
snapshot lives, and how to read the answer back.

Three facts this module encodes, each measured against the real hunspell 1.7.2 on this box
(2026-11-29) rather than assumed:

* **`-a`'s per-word protocol is unusable through the launcher's batch path.** That path captures
  stdout into `deque(maxlen=output_lines)` (default 500 lines), and `hunspell -a` prints one line
  *per word* — the first lines of any real document would silently vanish. `-l` prints only the
  misspelled words, so the ring holds roughly whole results for real prose, and `Launch.dropped`
  makes truncation honest rather than silent.
* **`-a`/`-l` offsets are byte offsets under a C locale and character offsets under a UTF-8
  locale** — and nhsd runs over SSH from hosts with unset or `C` locales, so neither may be
  trusted. The fix is not to re-map offsets but to not need them: `-l` returns the words, and
  positions come from this module's own token scan (`flag_spans`), exact-text membership only.
  A tokeniser disagreement then fails *safe* — a missed underline, never a wrong one.
* **`-i utf8` makes hunspell locale-independent**: it tokenises UTF-8 (so `café` is one word, not
  `caf` + junk) regardless of the child's `LANG`/`LC_ALL`. It is spelled lower-case because the
  installed encoding table resolves `utf8`; `UTF-8` errors ("Can't open UTF-8."). The caller must
  pass `LANG`-free determinism into the child's environment — nhsd inherits the desktop's, whatever
  it is; the flag, not the locale, is what this relies on.

Dictionaries are data on disk (`/usr/share/hunspell` and friends), so the language list is
*discovered*, never hardcoded — the same rule §6 draws for theme files. Snapshots go to tmpfs
(decision of the Phase A brief: no SD-card wear for throwaway bytes): `/tmp` when it is tmpfs,
otherwise `/dev/shm`, decided from `/proc/mounts` — a plain file read, stdlib-only, the same door
`services/instance.py` already uses.

On non-Linux (no `/proc/mounts`) `temp_dir()` falls back to `/dev/shm` then `None`, and a `None`
answer means the consumer must degrade to "no squiggles" rather than write to an unknown medium.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Iterable, Optional, Sequence

LOG = logging.getLogger("nhsd.spellcheck")

#: The program name as argv data — never a shell string (§9). Tests replace this constant to
#: exercise the missing-binary and stalled-child paths with real processes.
HUNSPELL = "hunspell"

#: Where distros install hunspell dictionaries (Debian's layout plus the myspell compatibility
#: dirs). Read-only enumeration; the system directories are not configuration (§6: the config
#: names *which* dictionary, the filesystem says which *exist*).
DICTIONARY_DIRS: tuple[str, ...] = (
    "/usr/share/hunspell",
    "/usr/share/myspell",
    "/usr/share/myspell/dicts",
)

#: The setting value meaning "pick the best dictionary this box actually has".
AUTO_LANGUAGE = "auto"

#: `auto` preference order (the same shipped locales this project supports elsewhere, §0's
#: locale row, AU first). A preference list is policy; the value ever handed to `-d` is still
#: always a dictionary discovered on this machine, never a name assumed to exist.
AUTO_PREFERENCE: tuple[str, ...] = ("en_AU", "en_GB", "en_US")

#: Suggestions with a space are ispell artefacts ("jump d", "t eh"): hunspell composes them from
#: dictionary morphemes and they are never what the user meant to type.
SUGGESTION_MAX = 8


def is_language_token(text: str) -> bool:
    """Shape check for a dictionary name, framework- and I/O-free (the schema's job, §6).

    `en_AU`, `en-GB-oxendict`, `de` — ASCII letters/digits with single separators, starting with
    a letter, ≤ 32 characters. Whether such a name *resolves* is `languages()`'s and hunspell's
    question, the same split §6 draws for theme names.
    """
    if not text or len(text) > 32 or not text.isascii():
        return False
    if not text[0].isalpha():
        return False
    previous_sep = False
    for char in text:
        if char in "_-":
            if previous_sep:
                return False
            previous_sep = True
        elif not char.isalnum():
            return False
        else:
            previous_sep = False
    return not previous_sep


def languages(dictionary_dirs: Optional[Iterable[str]] = None) -> tuple[str, ...]:
    """Dictionary base names present on this box, sorted — the option list for the setting.

    A dictionary exists when its `.dic` is readable; the `.aff` partner is hunspell's problem at
    run time (a `.dic` without `.aff` fails there as an honest exit-1 and the consumer degrades).
    Missing or unreadable directories answer "nothing", never an exception (§6: degrade).
    """
    found: set[str] = set()
    for directory in dictionary_dirs if dictionary_dirs is not None else DICTIONARY_DIRS:
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if entry.name.endswith(".dic"):
                        base = entry.name[: -len(".dic")]
                        if is_language_token(base):
                            found.add(base)
        except OSError:
            continue
    return tuple(sorted(found))


def resolve_language(setting: str, available: Sequence[str]) -> Optional[str]:
    """The concrete `-d` value for one check: never a name that was not discovered.

    `auto` takes the first preference present, else the first available dictionary. An explicitly
    configured dictionary is honoured only while its files exist; a configured dictionary that has
    since been uninstalled falls back to `auto`'s choice (the consumer notes it — a missing
    dictionary is "no squiggles", never an error dialog, §6).
    """
    if not available:
        return None
    if setting and setting != AUTO_LANGUAGE and setting in available:
        return setting
    for preferred in AUTO_PREFERENCE:
        if preferred in available:
            return preferred
    return available[0]


def temp_dir() -> Optional[str]:
    """A tmpfs directory for snapshots, or None when the box offers none (§6: degrade).

    `/tmp` when `findmnt`-equivalent data says it is tmpfs — read from `/proc/mounts`, the
    longest-prefix mount match, no subprocess (AST guard, §5). Otherwise `/dev/shm` explicitly,
    which the Linux API filesystem standard makes tmpfs. Directories that do not exist or refuse
    a write answer None; the caller then skips the check with a note rather than touching the SD
    card (Phase A decision 5).
    """
    for candidate in ("/tmp", "/dev/shm"):
        if _is_tmpfs(candidate) and _writable(candidate):
            return candidate
    return None


def _is_tmpfs(path: str) -> bool:
    try:
        with open("/proc/mounts", "r", encoding="utf-8") as handle:
            mounts = handle.read()
    except OSError:
        # No mount table (non-Linux, or a stripped /proc): trust /dev/shm only — it is tmpfs by
        # definition where it exists at all; /tmp may be the SD card, which the rule exists to avoid.
        return path == "/dev/shm"
    best_type = ""
    best_len = -1
    for line in mounts.splitlines():
        parts = line.split(" ")
        if len(parts) < 3:
            continue
        mount_point, fstype = parts[1], parts[2]
        if (path == mount_point or path.startswith(mount_point.rstrip("/") + "/")) and len(
            mount_point
        ) > best_len:
            best_type, best_len = fstype, len(mount_point)
    return best_type == "tmpfs"


def _writable(path: str) -> bool:
    try:
        return os.access(path, os.W_OK) and os.path.isdir(path)
    except OSError:  # pragma: no cover - defensive around exotic filesystems
        return False


def flag_argv(snapshot_path: str, language: str) -> list[str]:
    """argv for the live check: only the misspelled words, one per line (`-l`).

    `-i utf8` pins input tokenisation to UTF-8 whatever locale the child inherited (the C-locale
    mis-split of `café` is measured above); the file argument needs no stdin (§5's batch path is
    stdin=DEVNULL by design). `-d` is always explicit: NHSD runs over SSH from hosts with unset or
    C locales, so the child's language defaults are not a thing this feature may depend on
    (Phase A decision 1).
    """
    return [HUNSPELL, "-l", "-i", "utf8", "-d", language, snapshot_path]


def suggest_argv(word_path: str, language: str) -> list[str]:
    """argv for one word's suggestions: the ispell-filter `-a` protocol, four output lines at most.

    A single word fits the filter's whole protocol in the batch path's ring with room to spare,
    and `-a`'s `& word … : s1, s2` line carries the suggestion list `-l` never prints.
    """
    return [HUNSPELL, "-a", "-i", "utf8", "-d", language, word_path]


def write_snapshot(text: str, directory: str) -> Optional[str]:
    """The buffer's current bytes to a private tmpfs file; its path, or None on any failure.

    The *editor buffer*, not the file on disk (Phase A decision 2): unsaved edits must be checked.
    `mkstemp` keeps it 0600 in a directory we chose; the caller removes the path in all directions,
    including cancellation (§8: a check that died leaves no litter).
    """
    try:
        handle, path = tempfile.mkstemp(prefix="nhsd-spell-", suffix=".txt", dir=directory)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(text)
        except BaseException:
            os.unlink(path)
            raise
        return path
    except OSError as error:
        LOG.debug("spellcheck snapshot failed: %s", error)
        return None


def write_word(word: str, directory: str) -> Optional[str]:
    """One word as a one-line file for `suggest_argv`; same ownership as `write_snapshot`."""
    return write_snapshot(word + "\n", directory)


def remove_snapshot(path: str) -> None:
    """Delete a snapshot; absence is already the wanted end state, so errors are silence (§6)."""
    try:
        os.remove(path)
    except OSError:
        pass


def parse_flag_words(lines: Iterable[str]) -> frozenset[str]:
    """`-l` output (an iterable of lines) back to the flagged words, exact text and case.

    Every non-empty line is one occurrence of a misspelled word; dedup is the set. Blank noise is
    skipped, so a truncated ring still yields correctly-flagged words (`Launch.dropped` is the
    consumer's honesty channel for the words that never arrived).
    """
    return frozenset(line.strip() for line in lines if line.strip())


# Hunspell's word notion, approximated on the Python side: runs of word characters with embedded
# apostrophes ("don't", "l'emploi"). Exact-text membership makes disagreement safe in both
# directions (see the module docstring): hunspell tokenises *finer* → my token never matches a
# flagged line; *coarser* → the flagged pieces are not in my token set. Both miss, never mislead.
_TOKEN = re.compile(r"\w+(?:['’]\w+)*")


def flag_spans(
    lines: Sequence[str], flagged: Iterable[str]
) -> dict[int, tuple[tuple[int, int], ...]]:
    """Row → character spans to underline, from this module's own token scan of the snapshot lines.

    Coordinates are Textual's: 0-based rows, character offsets inside the line (never bytes —
    Python indexes `str` by character, which is exactly what `TextArea.get_line` stylizes). A word
    is underlined at every exact-text occurrence, which is correct: hunspell's dictionary verdict
    is per token text, and it printed every occurrence it found.
    """
    wanted = frozenset(flagged)
    if not wanted:
        return {}
    spans: dict[int, tuple[tuple[int, int], ...]] = {}
    for row, line in enumerate(lines):
        hits = tuple(
            (match.start(), match.end()) for match in _TOKEN.finditer(line) if match.group() in wanted
        )
        if hits:
            spans[row] = hits
    return spans


#: `& word rank offset: a, b, c` — the ispell filter's "misspelled, here are candidates" line.
_SUGGEST_LINE = re.compile(r"^&\s+(?P<word>.+?)\s+\d+\s+\d+:\s?(?P<suggestions>.*)$")


def parse_suggestions(lines: Iterable[str], word: str) -> tuple[str, ...]:
    """The suggestion list for `word` from a one-word `-a` run, filtered for display.

    Malformed multi-word artefacts (`jump d`, `t eh`) and the word itself never reach the user
    (Phase A edge case 2); when the misspelling is all-lower, capitalised entries (`Luik`, `Neh`)
    drop as well — they are proper nouns from the dictionary's place-name lists, and a lowercase
    keyboard slip never meant one of them. A word that starts with a capital keeps capitalised
    suggestions (`Quik` → `Quick` stays offered). Order is hunspell's quality ranking, capped at
    `SUGGESTION_MAX`.
    """
    for line in lines:
        match = _SUGGEST_LINE.match(line.strip())
        if match is None or match.group("word") != word:
            continue
        seen: set[str] = set()
        result: list[str] = []
        fold = word.casefold()
        lower_only = word.islower()
        for piece in match.group("suggestions").split(","):
            suggestion = piece.strip()
            if not suggestion or any(ch.isspace() for ch in suggestion):
                continue  # multi-word artefacts are composition noise, not fixes
            if suggestion.casefold() == fold or suggestion in seen:
                continue
            if lower_only and suggestion[:1].isupper():
                continue  # proper-noun candidate for a plain lowercase slip
            seen.add(suggestion)
            result.append(suggestion)
            if len(result) >= SUGGESTION_MAX:
                break
        return tuple(result)
    return ()  # `*`/`#`/nothing: no displayable suggestions


__all__ = [
    "AUTO_LANGUAGE",
    "DICTIONARY_DIRS",
    "HUNSPELL",
    "SUGGESTION_MAX",
    "flag_argv",
    "flag_spans",
    "is_language_token",
    "languages",
    "parse_flag_words",
    "parse_suggestions",
    "remove_snapshot",
    "resolve_language",
    "suggest_argv",
    "temp_dir",
    "write_snapshot",
    "write_word",
]
