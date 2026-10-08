"""Configuration loading and saving (§6).

A malformed config file must never stop the desktop: on a headless SBC this UI is often the only way
in, so parse errors degrade to defaults with a visible warning naming the file and the location.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from textual.signal import Signal

from nhsd.settings import Config, default_config, overrides_of, validate
from nhsd.util import paths

if TYPE_CHECKING:  # pragma: no cover - typing only: services stay UI-free at runtime (§2)
    from textual.dom import DOMNode

# A config file is a handful of scalars. Anything larger is not a config file, and reading it
# unbounded is the OOM failure mode in §9.
MAX_CONFIG_BYTES = 256 * 1024

LOG = logging.getLogger("nhsd.config")


@dataclass
class LoadedConfig:
    """Result of a load: never raises, always usable."""

    config: Config = field(default_factory=default_config)
    warnings: list[str] = field(default_factory=list)
    source: Path | None = None

    @property
    def had_warnings(self) -> bool:
        return bool(self.warnings)


def _read_json_object(path: Path, warnings: list[str]) -> dict | None:
    """Read one JSON object, collecting problems into ``warnings`` instead of raising."""
    try:
        size = path.stat().st_size
    except OSError as error:
        warnings.append(f"{path}: cannot read ({error.strerror}) — using defaults")
        return None
    if size > MAX_CONFIG_BYTES:
        warnings.append(f"{path}: {size} bytes exceeds the {MAX_CONFIG_BYTES} byte limit — ignored")
        return None
    try:
        raw = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        warnings.append(f"{path}: not valid UTF-8 — ignored")
        return None
    except OSError as error:
        warnings.append(f"{path}: cannot read ({error.strerror}) — using defaults")
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as error:
        warnings.append(
            f"{path}: invalid JSON at line {error.lineno} column {error.colno} "
            f"({error.msg}) — using defaults"
        )
        return None
    if not isinstance(parsed, dict):
        warnings.append(f"{path}: expected a JSON object, got {type(parsed).__name__} — ignored")
        return None
    return parsed


class ConfigService:
    """Owns the config file: layered load, validate, atomic save.

    ``config_path`` is the ``--config`` override and replaces the user layer; when it is given the
    system drop-ins are skipped as well, so the file is the whole config and behaves predictably in
    a rescue or a test.
    """

    def __init__(self, config_path: Path | None = None, *, include_system: bool | None = None):
        self._explicit = config_path is not None
        self._path = Path(config_path) if config_path else paths.config_file()
        self._include_system = (not self._explicit) if include_system is None else include_system
        self.loaded = LoadedConfig()
        # §5/§6: the change Signal this service owns. textual 8.2.8 requires a DOMNode *owner*
        # (§0 P1 addendum), and the service is constructed before the desktop exists — so the shell
        # that mounts hands itself in with `attach_owner`, exactly once. Until then `changed` is
        # None and a save simply does not fan out; the file is still written.
        self.changed: Optional[Signal[Config]] = None

    def attach_owner(self, owner: "DOMNode") -> None:
        """Give the change Signal its mounted owner. Idempotent like the rest of the mount path."""
        if self.changed is None:
            self.changed = Signal(owner, "config-changed")

    @property
    def path(self) -> Path:
        return self._path

    @property
    def config(self) -> Config:
        return self.loaded.config

    @property
    def warnings(self) -> list[str]:
        return self.loaded.warnings

    def load(self) -> Config:
        warnings: list[str] = []
        layers: list[dict] = []
        source: Path | None = None

        if self._include_system:
            for drop_in in paths.system_config_files():
                if drop_in.is_file():
                    document = _read_json_object(drop_in, warnings)
                    if document is not None:
                        layers.append(document)

        if self._path.is_file():
            # A symlink out of the config dir is warned about, not refused: the user may have a
            # deliberate reason, and silently ignoring their file would be worse (§9).
            self._warn_if_symlinked(self._path, warnings)
            document = _read_json_object(self._path, warnings)
            if document is not None:
                layers.append(document)
                source = self._path

        merged: dict = {}
        for layer in layers:
            for key, value in layer.items():
                if isinstance(value, dict) and isinstance(merged.get(key), dict):
                    merged[key] = {**merged[key], **value}
                else:
                    merged[key] = value

        config, validation_warnings = validate(merged)
        warnings.extend(validation_warnings)
        self.loaded = LoadedConfig(config=config, warnings=warnings, source=source)
        for warning in warnings:
            LOG.warning(warning)
        return config

    def _warn_if_symlinked(self, path: Path, warnings: list[str]) -> bool:
        """§9: never silently follow a config symlink out of the config directory."""
        if not path.is_symlink():
            return False
        try:
            target = path.resolve()
        except OSError:
            warnings.append(f"{path}: unreadable symlink target — using defaults")
            return True
        expected = paths.user_config_dir().resolve()
        if target.parent != expected and not target.is_relative_to(expected):
            warnings.append(f"{path} is a symlink to {target}, outside {expected}")
            return True
        return False

    def save(self, config: Config | None = None) -> bool:
        """Write only the overrides, atomically (§6)."""
        config = config if config is not None else self.config
        payload = overrides_of(config)
        directory = self._path.parent
        if not paths.ensure_dir(directory, paths.MODE_CONFIG_DIR):
            message = f"{directory}: cannot create config directory — settings not saved"
            self.loaded.warnings.append(message)
            LOG.warning(message)
            return False
        try:
            text = json.dumps(
                payload, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
            )
            handle = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=directory, prefix=".config-", suffix=".json", delete=False
            )
            try:
                with handle:
                    handle.write(text + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(handle.name, 0o600)
                os.replace(handle.name, self._path)
            except BaseException:
                # Never leave a half-written temp file behind for the next boot to wonder about.
                try:
                    os.unlink(handle.name)
                except OSError:
                    pass
                raise
        except OSError as error:
            message = f"{self._path}: cannot save config ({error.strerror})"
            self.loaded.warnings.append(message)
            LOG.warning(message)
            return False
        self.loaded.source = self._path
        if self.changed is not None:
            # §6: "every consumer subscribes to config.changed". Delivery is a loop turn later
            # (Signal fan-out goes through `call_next`, §0 P1 addendum) — consumers re-read
            # `service.config`, so a publish-after-replace is exactly the live value they must see.
            self.changed.publish(self.config)
        return True
