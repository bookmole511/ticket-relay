"""Shared utilities for TicketRelayProcessor."""

from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional, Tuple, Union

FileSnapshot = Tuple[int, float]


class IsoUtcFormatter(logging.Formatter):
    """Format log timestamps as UTC ISO 8601."""

    def formatTime(self, record: logging.LogRecord, datefmt: Optional[str] = None) -> str:
        """Return a timezone-aware UTC timestamp."""

        return datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()


def setup_logging(
    log_level: str = "INFO",
    log_file: Union[Path, str] = "ticket_relay_processor.log",
    log_max_bytes: int = 1_048_576,
    log_backup_count: int = 5,
) -> None:
    """Configure console and size-rotated file logging."""

    log_path = Path(log_file)
    if not log_path.is_absolute():
        log_path = Path(__file__).resolve().parent / log_path

    log_path.parent.mkdir(parents=True, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    root_logger.handlers.clear()

    formatter = IsoUtcFormatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )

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


def read_file_snapshot(path: Path) -> Optional[FileSnapshot]:
    """Return (size, mtime) for a path, or None when it cannot be stated."""

    try:
        stat_result = path.stat()
    except OSError:
        return None
    return stat_result.st_size, stat_result.st_mtime


def is_file_stable(
    path: Path,
    previous: Optional[FileSnapshot],
    first_seen_at: Optional[float],
    now: float,
    min_stable_seconds: float,
) -> bool:
    """Return True when a non-empty file has been unchanged long enough.

    Size 0 is never treated as stable. Callers must supply a previous snapshot
    from an earlier poll; the first observation is not considered stable.
    """

    current = read_file_snapshot(path)
    if current is None:
        return False
    size, _mtime = current
    if size <= 0:
        return False
    if previous is None or first_seen_at is None:
        return False
    if current != previous:
        return False
    return (now - first_seen_at) >= min_stable_seconds
