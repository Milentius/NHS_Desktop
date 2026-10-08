"""Logging setup (§9): rotating file sink plus a bounded in-app ring buffer.

Nothing is ever written to stdout — Textual owns it.
"""

from __future__ import annotations

import logging
import logging.handlers
import re
from collections import deque
from pathlib import Path

from nhsd.util import paths

MAX_BYTES = 512 * 1024
BACKUP_COUNT = 2  # 3 files at 512 KiB is the hard budget named in §9
RING_SIZE = 500
LINE_LIMIT = 500  # cap stored line length: a pasted blob must not live in memory

_SECRET = re.compile(r"(?i)\b(password|passwd|token|secret|api[_-]?key)\b(\s*[=:]\s*)\S+")
LOGGER_NAME = "nhsd"


def redact(message: str) -> str:
    return _SECRET.sub(lambda match: f"{match.group(1)}{match.group(2)}***", message)


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(str(record.getMessage()))
            record.args = ()
        except Exception:  # pragma: no cover - a log line must never break logging
            pass
        return True


class RingHandler(logging.Handler):
    """Bounded recent-log buffer, so a later in-app log view needs no file re-read."""

    def __init__(self, capacity: int = RING_SIZE) -> None:
        super().__init__()
        self.buffer: deque[str] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.buffer.append(self.format(record)[:LINE_LIMIT])
        except Exception:  # pragma: no cover
            self.handleError(record)

    def lines(self) -> list[str]:
        return list(self.buffer)


def setup_logging(debug: bool = False, log_directory: Path | None = None) -> logging.Logger:
    """Configure the ``nhsd`` logger. Idempotent, and safe when the cache dir is unwritable."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    logger.propagate = False

    existing = {type(handler) for handler in logger.handlers}
    if RingHandler not in existing:
        ring = RingHandler()
        ring.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        # Redacted here too: the ring is what an in-app log view reads, and argv can carry a secret
        # the file sink would never print (§9).
        ring.addFilter(RedactFilter())
        logger.addHandler(ring)

    if logging.handlers.RotatingFileHandler in existing:
        return logger

    directory = log_directory if log_directory is not None else paths.log_dir()
    if not paths.ensure_dir(directory, paths.MODE_PRIVATE_DIR):
        # Losing the file sink is acceptable; losing the app is not (§6 resilience rule).
        logger.warning("logging: cannot create %s — file logging disabled", directory)
        return logger

    try:
        file_handler = logging.handlers.RotatingFileHandler(
            directory / paths.LOG_FILE_NAME, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
        )
    except OSError as error:
        logger.warning("logging: file sink unavailable (%s) — ring buffer only", error.strerror)
        return logger

    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    file_handler.addFilter(RedactFilter())
    file_handler.setLevel(logging.DEBUG if debug else logging.INFO)
    harden_log_file(directory / paths.LOG_FILE_NAME)
    logger.addHandler(file_handler)
    return logger


def harden_log_file(path: Path) -> None:
    """Log files hold command history and argv, so keep them owner-only (§9). Best effort."""
    try:
        path.chmod(0o600)
    except OSError:
        pass
