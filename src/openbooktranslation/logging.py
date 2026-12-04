"""Logging setup: stderr plus a rotating log file in the data directory.

Modules log through ``logging.getLogger(__name__)``. Only the CLI (and later the server)
calls :func:`configure_logging`. Never log whole-chapter prompts at INFO, and never log
anything that looks like a credential.
"""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

LOG_FILENAME = "obt.log"
LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
MAX_LOG_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 3

# Marker attribute set on the handlers we install, so reconfiguring replaces only ours.
_OWNED = "_obt_handler"


def log_file_path(data_dir: Path) -> Path:
    return data_dir / "logs" / LOG_FILENAME


def configure_logging(level: str | int, data_dir: Path) -> Path:
    """Send logs to stderr and to ``<data_dir>/logs/obt.log`` (rotating).

    Calling it again replaces the handlers installed by a previous call.
    Returns the log file path.
    """
    numeric_level = _to_level(level)
    log_file = log_file_path(data_dir)
    log_file.parent.mkdir(parents=True, exist_ok=True)

    shutdown_logging()
    formatter = logging.Formatter(LOG_FORMAT)

    stderr_handler = logging.StreamHandler()
    file_handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=MAX_LOG_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
    )
    root = logging.getLogger()
    for handler in (stderr_handler, file_handler):
        handler.setFormatter(formatter)
        setattr(handler, _OWNED, True)
        root.addHandler(handler)
    root.setLevel(numeric_level)
    return log_file


def shutdown_logging() -> None:
    """Remove and close the handlers installed by :func:`configure_logging`."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _OWNED, False):
            root.removeHandler(handler)
            handler.close()


def _to_level(level: str | int) -> int:
    if isinstance(level, int):
        return level
    resolved = logging.getLevelNamesMapping().get(level.upper())
    if resolved is None:
        raise ValueError(f"Unknown log level: {level!r}")
    return resolved
