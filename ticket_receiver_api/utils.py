"""Utility functions for TicketReceiverAPI."""

from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path


class IsoUtcFormatter(logging.Formatter):
    """Format log timestamps as UTC ISO 8601."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        """Return a timezone-aware UTC timestamp."""

        return datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()


def setup_logging(
    log_level: str,
    log_file: Path,
    log_max_bytes: int = 1_048_576,
    log_backup_count: int = 5,
) -> None:
    """Configure console and size-rotated file logging."""

    log_path = log_file
    if not log_path.is_absolute():
        log_path = Path(__file__).resolve().parent / log_path

    log_path.parent.mkdir(parents=True, exist_ok=True)

    formatter = IsoUtcFormatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    root_logger.handlers.clear()

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=log_max_bytes,
        backupCount=log_backup_count,
        encoding="utf-8",
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)
