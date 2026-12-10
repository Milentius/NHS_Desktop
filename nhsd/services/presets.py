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
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from nhsd.settings import LEGACY_AI_SPELLCHECK_KEYS, Config, is_note_key, validate_pair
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
        "and a file nobody typed a secret into must not arm it — the field stays reserved and "
        "unread until its provider-auth phase"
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
    applied, refused, pair_notes = _apply_pairs(document, service.config)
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
    """
    try:
        size = pending.stat().st_size
    except OSError as error:
        return None, f"presets: {pending}: cannot read ({error.strerror}) — nothing applied", []
    if size > MAX_PRESETS_BYTES:
        return None, (
            f"presets: {pending}: {size} bytes exceeds the {MAX_PRESETS_BYTES} byte limit — "
            "kept as presets.corrupt.json, nothing applied"
        ), []
    try:
        raw = pending.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None, (
            f"presets: {pending}: not valid UTF-8 — kept as presets.corrupt.json, nothing applied"
        ), []
    except OSError as error:
        return None, f"presets: {pending}: cannot read ({error.strerror}) — nothing applied", []
    try:
        parsed = json.loads(raw, parse_constant=_reject_constant)
    except json.JSONDecodeError as error:
        return None, (
            f"presets: {pending}: invalid JSON at line {error.lineno} column {error.colno} "
            f"({error.msg}) — kept as presets.corrupt.json, nothing applied"
        ), []
    except ValueError as error:  # raised by _reject_constant: NaN/Infinity are not settings
        return None, f"presets: {pending}: {error} — kept as presets.corrupt.json, nothing applied", []
    if not isinstance(parsed, dict):
        return None, (
            f"presets: {pending}: expected a JSON object, got {type(parsed).__name__} — "
            "kept as presets.corrupt.json, nothing applied"
        ), []
    version = parsed.get("version")
    if isinstance(version, bool) or version != PRESETS_VERSION:
        return None, (
            f"presets: {pending}: version {version!r} is not understood (this nhsd reads "
            f"version {PRESETS_VERSION} only) — kept as presets.corrupt.json, nothing applied"
        ), []
    entries = parsed.get("presets")
    if not isinstance(entries, list):
        return None, (
            f"presets: {pending}: 'presets' must be a list of "
            f'{{"key", "value"}} objects, got {type(entries).__name__} — '
            "kept as presets.corrupt.json, nothing applied"
        ), []
    notes = []
    for name in parsed:
        # R8: unknown top-level keys warn-and-ignore (forward-compat for the export a later
        # chunk may write); `_`-prefixed keys are §6's legal comment slots and say nothing.
        if name in ("version", "presets") or is_note_key(name):
            continue
        notes.append(f"presets: unknown top-level key {name!r} (ignored)")
    return entries, None, notes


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


def _apply_pairs(entries: list, config: Config) -> tuple[list, list, list]:
    """Validate every pair through the shared door and apply the accepted ones in memory.

    Returns `(applied, refused, notes)` as report-ready records. A refused pair skips alone —
    one bad value never costs the rest of the batch (the same element-wise rule the session
    loader learned in §0 P7) — and the defaults stand for everything refused (R2). The door
    is asked ONCE per batch for the theme membership list (T1) and every `validate_pair` call
    carries it — one validator, same answer for panel and presets (R1/T-R3).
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
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory,
            prefix=".presets-report-", suffix=".json", delete=False,
        )
        try:
            with handle:
                handle.write(text + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(handle.name, 0o600)
            os.replace(handle.name, report)
        except BaseException:
            # Never leave a half-written temp file behind for the next boot to wonder about.
            try:
                os.unlink(handle.name)
            except OSError:
                pass
            raise
    except (OSError, TypeError, ValueError) as error:
        return f"presets: {report}: cannot write the report ({error})"
    return None
