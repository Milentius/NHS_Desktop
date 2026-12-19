"""Apply a pending installer-wizard preset batch, once, at boot (P1 groundwork, 2026-12-09).

The wizard (a later chunk) is a *dumb collector*: it drops one file into nhsd's own state root
and the desktop applies the values through its **existing** settings validation — one validator,
never two (ruling R1: both this module and the Control Panel call `settings.validate_pair`).
Everything §6's layering says about the state root applies here: the batch is transient
(`installer-plan.md` D7 keeps the *installer* out of `~/.local/state/nhsd`; the desktop reading
its own state root is normal), and a crash must never brick the boot or double-apply a batch.

The consume-once discipline is **by file existence** (ruling R7), never a first-run predicate:

```
presets.json ──read+parse──▶ os.replace ──▶ presets.applied.json   (BEFORE any apply)
     │ (bad: corrupt/oversize/bad-UTF-8/bad envelope)
     └────────────────────▶ presets.corrupt.json                   (bytes KEPT, zero writes)
then: validate every pair in memory ─▶ ONE ConfigService.save() ─▶ presets-report.json
```

Crash before the rename → the batch is still pending next boot. Crash after it → the batch can
never be applied twice; an applied file with no report is a *named* notification once, never a
re-apply (the report file is the handled-marker the note itself writes). One `os.replace` is why
the config file is never half-preset: no config write has happened until the batch is consumed.

Per-pair rules, exactly as the owner ruled:

* **R2** reject-on-warning, panel-identical: a validator warning naming the pair's prefix
  REFUSES it (default stays), verbatim in the report. No clamp-and-accept.
* **R3** `ai.api_key` is refused **by rule**, before validation: §9's keyring trigger must
  never arm silently via a file nobody typed a secret into.
* **R4** `launcher.terminal_mode` is refused and named (it is a mirror `_sanitise` rewrites
  from `terminal.mode` at every load — an accepted value would silently vanish); the legacy
  `ai.spellcheck_*` names are refused with the new `editor.spellcheck*` spelling named.
* **R5** `ai.enabled: true` is APPLIED, with a named report line stating the network door is
  armed (the effective `base_url` shown).
* **R6** `keys.map` may ride as a structured dict: shape is validated here (the schema's
  `dict[str,str]` branch); semantics stay at MOUNT (`shell/keymap.load_keymap`), so a
  wire-unsafe entry survives apply and is refused there with the existing notification.
* **T1** `theme.name` carries a MEMBERSHIP refusal on top of its shape (theme-membership chunk,
  2026-12-09): the batch discovers the installed theme files ONCE (`_theme_names()` — the theme
  service's own door, the same source the panel dropdown reads) and passes the list to every
  `validate_pair` call, so a typo like `nhs-night` is refused and named instead of applying a
  phantom name. An empty discovery — a missing or broken theme directory, or a raising one —
  SKIPS the check (owner ruling T-R2, degrade-never-brick: the loader's fallback stays the
  safety net) and is never fatal.
* **R8** envelope `{"version": 1, "presets": [{"key": "section.key", "value": ...}]}`;
  version 1 only (marker-refusal, the `services/session.py` precedent read strict); unknown
  top-level keys warn-and-ignore (forward-compat for a later export); `_`-prefixed keys are
  the §6 comment slots; pair names are strictly `section.key` — split on the FIRST dot, both
  parts non-empty, section a `Config` field — which is what makes C1's string-section
  `_coerce` hole unreachable through this door (the hole itself is owned by another chunk).

Services stay UI-free (§2): stdlib + `nhsd.settings` + `nhsd.util` at import time, and the
*passed* ConfigService; the one sibling service this module calls — theme discovery for the
T1 membership list — is imported *inside* that function, the in-function import the codebase
already uses for anything a caller may never need (`__main__.py:93-95`'s boot seam, the theme
service's own framework imports at `theme.py:201,389`). The app seam lives in `__main__.py`,
which folds the returned lines into the existing `config_warnings` tuple (§6: one notification
channel, no second framework).

P3 (presets export/import doors, 2026-12-11) made the batch engine PUBLIC and gave the Control
Panel's two doors their file discipline here (E-R1/E-R4/E-R5): `apply_pairs` is the ONE engine
both the boot path and the live import door call (boot's `apply_pending` keeps its consume-once
rename/report wrapper around it — that wrapper, not the engine, is what makes a boot batch
one-shot); `read_batch` is the door-side reader of the SAME envelope rules the boot path
applies (version 1 only, warn-and-ignore, `_`-slots, size cap — E-R5), with the door's own
suffix because a door never renames the user's file; `export_envelope`/`write_export` flatten
`overrides_of` into the P1 envelope, `ai.api_key` stripped by rule (E-R4's defence in depth
behind R3's import refusal), written atomically at 0600. The FORMAT is untouched: a file this
module exports must remain droppable at the boot path and consumed by the unchanged reader
(E-R7) — pinned by a round-trip test, not by a claim.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from nhsd.settings import (
    LEGACY_AI_SPELLCHECK_KEYS,
    Config,
    is_note_key,
    overrides_of,
    validate_pair,
)
from nhsd.util import paths
from nhsd.util.i18n import _

if TYPE_CHECKING:  # pragma: no cover - typing only: the service is passed in (§2)
    from nhsd.services.config import ConfigService

LOG = logging.getLogger("nhsd.presets")

#: The one envelope version this reader understands. Refuse-marker, not merge: any other value
#: (missing, newer, `true`, `"1"`) retires the file whole to `presets.corrupt.json` — a later
#: wizard's bytes must never be reinterpreted by an older desktop guessing at them.
PRESETS_VERSION = 1

#: A preset batch is a handful of pairs; the cap is §9's unbounded-read rule with the exact
#: number the config reader uses (`services/config.py::MAX_CONFIG_BYTES`), same-shape file.
MAX_PRESETS_BYTES = 256 * 1024

#: `Config`'s own field names — the sections a pair may address. Derived from the schema so a
#: section added by a later phase joins automatically and nothing here hand-copies the list.
CONFIG_SECTIONS = frozenset(f.name for f in dataclasses.fields(Config))

#: Pairs no preset may carry, refused BY RULE before the validator is even asked (R3/R4). The
#: reason strings land verbatim in the report — the report is the one place a refusal is named.
RULE_REFUSALS: dict[str, str] = {
    "ai.api_key": (
        "secrets never travel through a presets file: §9 makes an api_key the keyring trigger, "
        "and a file nobody typed a secret into must not arm it — since AI-1 the field is sent as "
        "a bearer token on the openai dialect, which is exactly why a dropped batch must not be "
        "the thing that writes one"
    ),
    "launcher.terminal_mode": (
        "launcher.terminal_mode is a mirror of terminal.mode rewritten by the schema at every "
        "load — accepting it here would let the value silently vanish; carry the pair under "
        "the name terminal.mode instead"
    ),
}

#: R4's legacy names: refused, and the report names where each setting lives now. Following the
#: `_migrate_legacy_spellcheck` path silently would apply bytes under a name the schema no
#: longer owns — the migration is for a user's own hand-written file, not for a batch.
LEGACY_REFUSALS: dict[str, str] = {
    f"ai.{old}": (
        f"legacy name refused: spellcheck settings live at editor.{new} now — put the pair "
        f"under the name editor.{new} to carry the value"
    )
    for old, new in LEGACY_AI_SPELLCHECK_KEYS.items()
}

#: Sentinel for "this pair object has no `value` member at all" — distinct from a JSON null.
_MISSING = object()


def apply_pending(service: "ConfigService") -> list[str]:
    """Consume a pending presets batch, if one exists; return lines for `config_warnings`.

    The boot seam calls this once, after `service.load()` and before the app is built
    (`__main__.py`), so RESTART-tagged knobs are honoured from boot and the changed-signal is
    still None (pre-mount) exactly as `ConfigService.save()` was designed for. Every failure
    mode is a named line, never an exception: the desktop boots (§6 degrade-never-brick — the
    corrupt file cannot gate the only UI on a headless box).
    """
    try:
        lines = _apply_pending(service)
    except Exception as error:  # deliberately broad: nothing in here may abort a boot (§6)
        LOG.warning("presets: unexpected failure (%s) — booting without presets", error)
        return [f"presets: unexpected failure ({error}); the desktop is starting on its own config"]
    for line in lines:
        LOG.warning("%s", line)
    return lines


def _apply_pending(service: "ConfigService") -> list[str]:
    pending = paths.presets_file()
    if pending.is_file():
        return _consume(service, pending)
    return _interrupted_note()


def _interrupted_note() -> list[str]:
    """R7: an applied batch with no report = a run interrupted after the rename.

    Name it once, never re-apply: the in-memory copy died with the old process, and the
    batch is consumed by definition. Writing the note as a fresh report is what makes the
    notification one-shot — the condition is gone from the next boot on.
    """
    applied = paths.presets_applied_file()
    report = paths.presets_report_file()
    if not applied.is_file() or report.is_file():
        return []
    note = _(
        "presets: {applied} is left over from an interrupted apply — settings were NOT "
        "re-applied; delete the file (it is safe) or set the values in the Control Panel"
    ).format(applied=applied)
    lines = [note]
    failure = _write_report(
        {"version": PRESETS_VERSION, "interrupted": True, "applied": [], "refused": [], "notes": [note]}
    )
    if failure:
        lines.append(failure)
    return lines


def _consume(service: "ConfigService", pending: Path) -> list[str]:
    """The whole R7 order for one batch: read → retire → apply → one save → report."""
    document, fatal, notes = _read(pending)
    if document is None:
        # Corrupt / oversize / bad UTF-8 / bad envelope: keep the bytes (rename, never delete),
        # name the problem, and write NOTHING else — no config save, no report, no apply.
        moved = _retire(pending, paths.presets_corrupt_file())
        lines = [fatal] if moved is None else [fatal, moved]
        return lines
    moved = _retire(pending, paths.presets_applied_file())
    if moved is not None:
        # The rename failed, so the batch is NOT consumed: nothing was validated, nothing was
        # written. It stays pending and the next boot retries (§6: report, don't crash).
        return [moved + " — nothing applied; the batch stays pending for the next boot"]
    applied, refused, pair_notes = apply_pairs(document, service.config)
    notes = notes + pair_notes
    if applied and not service.save():
        # `save()` already appended its own named warning to `service.warnings` (visible via
        # the same config_warnings channel); the live in-memory values still apply this boot.
        notes.append(
            "presets: the config file was NOT saved — the applied values stay live only until "
            "this boot ends (see the config warning named alongside this report)"
        )
    summary = _(
        "Presets: {applied} applied, {refused} refused — report: {report}"
    ).format(applied=len(applied), refused=len(refused), report=paths.presets_report_file())
    for note in notes:
        LOG.warning("%s", note)
    lines = [summary]
    failure = _write_report(
        {
            "version": PRESETS_VERSION,
            "applied": applied,
            "refused": refused,
            "notes": notes,
        }
    )
    if failure:
        lines.append(failure)
    return lines


def _read(pending: Path) -> tuple[Optional[list], Optional[str], list[str]]:
    """Read and envelope-parse the batch (R8). Returns (entries, fatal-reason, notes).

    `entries` is None together with a fatal reason for anything the consume-once discipline
    retires to `presets.corrupt.json`; a note is a warn-and-ignore, never a refusal of the file.
    The envelope core comes from the ONE shared parser (`_read_batch`, P3 E-R1); only the
    boot-specific tail clause is composed here — a file that WAS readable but broken gets kept
    as `presets.corrupt.json`, one that could not be read at all cannot be renamed. The
    resulting lines are byte-identical to P1's.
    """
    entries, core, retirable, notes = _read_batch(pending)
    fatal = None
    if core is not None:
        fatal = core + (
            " — kept as presets.corrupt.json, nothing applied" if retirable else " — nothing applied"
        )
    return entries, fatal, notes


def read_batch(path: Path) -> tuple[Optional[list], Optional[str], list[str]]:
    """Read and envelope-parse an ARBITRARY presets file for the live import door (E-R5).

    The same rules as boot — version 1 only, unknown top-level keys warn-and-ignore,
    `_`-slots silent, size cap, NaN/Infinity refused — because there is ONE envelope parser
    (E-R1). What differs is only the retirement discipline: a door file belongs to the user,
    lives wherever the user pointed the door, and NOTHING here renames, deletes or rewrites
    it (decline changes nothing — E-R3 — and a corrupt file stays exactly as found, named).
    A fatal reason is terminal for the attempt: no pairs, no apply, never an exception.
    """
    entries, core, _retirable, notes = _read_batch(path)
    fatal = f"{core} — nothing applied; the file stays as it is" if core is not None else None
    return entries, fatal, notes


def _read_batch(path: Path) -> tuple[Optional[list], Optional[str], bool, list[str]]:
    """The one envelope reader (E-R1): returns (entries, fatal core, file-retirable, notes).

    `fatal core` is the named reason WITHOUT its tail clause; each caller composes its own
    ending because boot retires bytes to `presets.corrupt.json` while the door leaves the
    user's file where it is. `file-retirable` is True exactly when the bytes were readable
    (stat+read succeeded) so a rename could have happened; a file that never opened is a
    plain named refusal. P1's ordering and every boot-facing string are unchanged.
    """
    try:
        size = path.stat().st_size
    except OSError as error:
        return None, f"presets: {path}: cannot read ({error.strerror})", False, []
    if size > MAX_PRESETS_BYTES:
        return None, (
            f"presets: {path}: {size} bytes exceeds the {MAX_PRESETS_BYTES} byte limit"
        ), True, []
    try:
        raw = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None, f"presets: {path}: not valid UTF-8", True, []
    except OSError as error:
        return None, f"presets: {path}: cannot read ({error.strerror})", False, []
    try:
        parsed = json.loads(raw, parse_constant=_reject_constant)
    except json.JSONDecodeError as error:
        return None, (
            f"presets: {path}: invalid JSON at line {error.lineno} column {error.colno} "
            f"({error.msg})"
        ), True, []
    except ValueError as error:  # raised by _reject_constant: NaN/Infinity are not settings
        return None, f"presets: {path}: {error}", True, []
    if not isinstance(parsed, dict):
        return None, (
            f"presets: {path}: expected a JSON object, got {type(parsed).__name__}"
        ), True, []
    version = parsed.get("version")
    if isinstance(version, bool) or version != PRESETS_VERSION:
        return None, (
            f"presets: {path}: version {version!r} is not understood (this nhsd reads "
            f"version {PRESETS_VERSION} only)"
        ), True, []
    entries = parsed.get("presets")
    if not isinstance(entries, list):
        return None, (
            f"presets: {path}: 'presets' must be a list of "
            f'{{"key", "value"}} objects, got {type(entries).__name__}'
        ), True, []
    notes = []
    for name in parsed:
        # R8: unknown top-level keys warn-and-ignore (forward-compat for the export a later
        # chunk may write); `_`-prefixed keys are §6's legal comment slots and say nothing.
        if name in ("version", "presets") or is_note_key(name):
            continue
        notes.append(f"presets: unknown top-level key {name!r} (ignored)")
    return entries, None, False, notes


def _reject_constant(name: str) -> Any:
    """`json.loads(parse_constant=...)` door: NaN/Infinity never reach a Config field."""
    raise ValueError(f"{name} is not a value nhsd settings can hold")


def _retire(source: Path, target: Path) -> Optional[str]:
    """One atomic `os.replace` to the file's after-state name; a failure line or None.

    Same-name directory, so the rename is atomic on every filesystem nhsd runs on (§6's atomic
    rule, applied to consumption rather than to writing): the batch is either pending or it is
    not, and a crash between the two states is exactly what R7's ordering makes harmless. The
    after-state file is mode 0600 like every other state file (R11) whatever mode the writer
    left on it — best-effort: a failed chmod must not gate the consume-once contract.
    """
    try:
        os.replace(source, target)
    except OSError as error:
        return f"presets: {source}: could not rename to {target.name} ({error.strerror})"
    try:
        os.chmod(target, 0o600)
    except OSError:  # pragma: no cover - filesystem without chmod
        pass
    return None


def _theme_names() -> list[str]:
    """The installed theme names, discovered ONCE per batch (T1, owner ruling T-R3).

    This is the theme service's own discovery door — `ThemeService.names()`, the same source
    the Control Panel dropdown reads (`apps/settings/view.py::_theme_names`) — so the batch is
    validated against what the desktop can actually paint. A fresh service is cheap: one
    `*.json` glob per theme directory plus a few small-file reads, strictly less work than one
    panel repaint already does. The import stays inside the function (§2 keeps this module's
    import-time set at stdlib + schema + util), and ANY failure degrades to the empty list —
    which `validate_pair` reads as "skip the membership check" (T-R2, degrade-never-brick: a
    broken or missing theme directory must not refuse every `theme.name` pair; the loader's
    fallback in `services/theme.py` stays the safety net, and P1's never-fatal contract holds).
    """
    try:
        from nhsd.services.theme import ThemeService  # sibling service, in-function (§2's pattern)

        return list(ThemeService().names())
    except Exception:  # noqa: BLE001 - discovery is data, never a crash (§6)
        return []


def apply_pairs(entries: list, config: Config) -> tuple[list, list, list]:
    """Validate every pair through the shared door and apply the accepted ones in memory.

    THE one batch engine (P3 E-R1): it takes in-memory pairs and a loaded Config, and is
    called by BOTH the boot path (`_consume`, inside its consume-once rename/report wrapper)
    and the Control Panel's live import door. A second envelope parser or a second validator
    anywhere = failure of this chunk's purpose — `tests/test_presets.py` pins the shared-ness
    (identical accepted/refused sets, one call from boot). Boot's behaviour is byte-identical
    to P1: this function's body is `_apply_pairs` renamed, unchanged.

    Returns `(applied, refused, notes)` as report-ready records. A refused pair skips alone —
    one bad value never costs the rest of the batch (the same element-wise rule the session
    loader learned in §0 P7) — and the defaults stand for everything refused (R2). The door
    is asked ONCE per batch for the theme membership list (T1) and every `validate_pair` call
    carries it — one validator, same answer for panel and presets (R1/T-R3). The caller owns
    the persistence: apply happens in memory HERE, the single `ConfigService.save()` (or its
    refusal, when nothing applied) belongs to the boot wrapper and the panel's `_persist`
    respectively (§6: one save path).
    """
    applied: list[dict] = []
    refused: list[dict] = []
    notes: list[str] = []
    theme_names = _theme_names()  # once per batch (T1), never fatal (T-R2)
    for entry in entries:
        if not isinstance(entry, dict):
            refused.append(
                {
                    "key": repr(entry)[:120],
                    "value": entry,
                    "reason": 'a preset pair is an object with "key" and "value"; ignored',
                }
            )
            continue
        for member in entry:
            if member not in ("key", "value") and not is_note_key(member):
                notes.append(
                    f"presets: unknown pair field {member!r} in {entry.get('key')!r} (ignored)"
                )
        name = entry.get("key")
        raw = entry.get("value", _MISSING)
        if not isinstance(name, str) or not name:
            refused.append(
                {
                    "key": repr(name)[:120],
                    "value": entry.get("value"),
                    "reason": 'a preset pair needs a non-empty string "key"',
                }
            )
            continue
        if is_note_key(name):
            continue  # §6's comment slot, legal and silent at this level too
        section, dot, key = name.partition(".")
        if not dot or not section or not key or "." in key:
            refused.append(
                {
                    "key": name,
                    "value": None if raw is _MISSING else raw,
                    "reason": "pair names are exactly section.key — one dot, both parts non-empty",
                }
            )
            continue
        if section not in CONFIG_SECTIONS:
            refused.append(
                {
                    "key": name,
                    "value": None if raw is _MISSING else raw,
                    "reason": (
                        f"{section} is not a config section; the sections are: "
                        f"{', '.join(sorted(CONFIG_SECTIONS))}"
                    ),
                }
            )
            continue
        if raw is _MISSING:
            refused.append(
                {"key": name, "value": None, "reason": 'the pair has no "value" member; ignored'}
            )
            continue
        if name in RULE_REFUSALS:
            refused.append({"key": name, "value": raw, "reason": RULE_REFUSALS[name]})
            continue
        if name in LEGACY_REFUSALS:
            refused.append({"key": name, "value": raw, "reason": LEGACY_REFUSALS[name]})
            continue
        accepted, coerced, warning = validate_pair(
            section, key, raw, theme_names=theme_names
        )
        if not accepted:
            refused.append({"key": name, "value": raw, "reason": warning})
            continue
        setattr(getattr(config, section), key, coerced)
        applied.append({"key": name, "value": coerced})
    if any(pair["key"] == "ai.enabled" and pair["value"] is True for pair in applied):
        # R5: naming the *effective* base_url is the honest line — after the whole batch has
        # landed, a preset that also carried ai.base_url shows its own answer here.
        notes.append(
            "presets: ai.enabled=true — the network door is armed "
            f"(base_url: {config.ai.base_url})"
        )
    return applied, refused, notes


def _write_report(document: dict) -> Optional[str]:
    """The report file: atomic, 0600, §6's writer flags — a failure line or None (§9).

    Written last and *after* the save so its presence marks a batch whose outcome is complete;
    `_interrupted_note` relies on exactly that when a run died between the rename and here.
    """
    report = paths.presets_report_file()
    directory = report.parent
    if not paths.ensure_dir(directory, paths.MODE_PRIVATE_DIR):
        return f"presets: {directory}: cannot create the state directory — the report was not written"
    try:
        text = json.dumps(
            document, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
        )
        _write_json_atomic(report, text, prefix=".presets-report-")
    except (OSError, TypeError, ValueError) as error:
        return f"presets: {report}: cannot write the report ({error})"
    return None


def _write_json_atomic(target: Path, text: str, *, prefix: str) -> None:
    """One §6 private-JSON write discipline: temp + fsync + chmod 0600 + `os.replace`.

    Factored out of P1's `_write_report` for the P3 export door so the export cannot drift
    from the discipline the report already proved (same shape as `ConfigService.save`'s): the
    temp file lives in the TARGET's directory (same filesystem ⇒ atomic replace), lands 0600
    whatever the caller's umask, and is unlinked on any failure — never a half-written file
    left behind for the next reader to wonder about. Raises; the caller names the failure.
    """
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=target.parent,
        prefix=prefix, suffix=".json", delete=False,
    )
    try:
        with handle:
            handle.write(text + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(handle.name, 0o600)
        os.replace(handle.name, target)
    except BaseException:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise


# -- P3: the doors' service surface (E-R4/E-R5) ---------------------------------------------

#: The default file both doors pre-fill (E-R5): the home root, plain and findable — this is
#: the file a user carries to another machine. The boot path's pending batch lives in the
#: state root; that is the wizard's business, not this door's.
PRESETS_EXPORT_NAME = "nhsd-presets.json"

#: The ONE field an export never carries (E-R4), even when a hand-edited config made it an
#: override. Defence in depth behind P1 R3's import-side refusal: §9's rule is that secrets
#: never travel through a presets file, and an export that silently became the carrier for a
#: key someone hand-typed would arm the very door R3 exists to keep shut.
EXPORT_STRIPPED = "ai.api_key"


def default_export_path() -> Path:
    """The path the doors suggest: ``~/nhsd-presets.json`` (E-R5)."""
    return paths.home_dir() / PRESETS_EXPORT_NAME


def door_path(text: str) -> Path:
    """Resolve the door's own path input (E-R5): blank → default; expands ``~`` and ``~user``.

    This is DOOR UX, not config validation: config-value path fields keep their strict schema
    rules (`_path_setting` refuses relative roots at boot, and every preset pair goes through
    it). A typed door path goes where the user typed it — absolute, or relative to the
    desktop's cwd like every other in-app file name the desktop has ever opened.
    """
    raw = (text or "").strip()
    if not raw:
        return default_export_path()
    return Path(os.path.expanduser(raw))


def export_envelope(config: Config) -> dict:
    """The current desktop, honestly (E-R4): overrides → the P1 envelope, deterministic.

    The envelope FORMAT is untouched (E-R7) — `{"version": 1, "presets": [{key, value}]}`,
    exactly what the boot reader consumes — values native JSON (ints, floats, bools, strings,
    and the one structured `keys.map` dict), pairs sorted section-then-key so two exports of
    one config are byte-identical. `ai.api_key` is stripped by rule; everything else the user
    changed is carried — the import review screen is the human check, not an invented
    machine-local field policy (E-R4's word, one named exception only).
    """
    overrides = overrides_of(config)
    pairs: list[dict] = []
    for section in sorted(overrides):
        for key in sorted(overrides[section]):
            if f"{section}.{key}" == EXPORT_STRIPPED:
                continue  # E-R4's one exception, and the only one
            pairs.append({"key": f"{section}.{key}", "value": overrides[section][key]})
    return {"version": PRESETS_VERSION, "presets": pairs}


def write_export(config: Config, target: Path) -> tuple[int, Optional[str]]:
    """Write the export atomically at 0600 (E-R5); returns (pair count, failure line or None).

    No clobber check lives here — the DOOR asks first (decline is the default, mirroring P2
    W-R5); by the time this runs the answer is yes. The parent directory is created 0700 when
    missing, the wizard's `write_batch` discipline verbatim — E-R7's fresh machine has no
    state root yet, and a home-root export needs no creation anyway. Any remaining OSError
    (a vanished directory, a read-only mount, a name that is not a directory) is a NAMED
    failure line, never a raise: report, don't crash (§6).
    """
    document = export_envelope(config)
    try:
        text = json.dumps(
            document, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
        )
    except (TypeError, ValueError) as error:  # pragma: no cover - overrides are JSON-native
        return 0, f"presets: {target}: cannot build the export ({error})"
    if not paths.ensure_dir(target.parent, paths.MODE_PRIVATE_DIR):
        return 0, f"presets: {target.parent}: cannot create the directory — nothing was exported"
    try:
        _write_json_atomic(target, text, prefix=".nhsd-presets-")
    except OSError as error:
        return 0, f"presets: {target}: cannot write the export ({error.strerror})"
    return len(document["presets"]), None
