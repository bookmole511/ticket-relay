"""Polling ticket watcher for discovering new ticket files."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, Optional

from utils import FileSnapshot, is_file_stable, read_file_snapshot

LOGGER = logging.getLogger(__name__)
RESERVED_DIRECTORIES = frozenset({"processing", "processed", "failed"})


@dataclass
class _ObservedFile:
    """Snapshot state for a candidate ticket file."""

    snapshot: FileSnapshot
    first_seen_at: float


class TicketWatcher:
    """Monitor a directory and return newly discovered stable ticket files."""

    def __init__(
        self,
        directory: Path,
        file_pattern: str = "*.json",
        min_stable_seconds: float = 0.5,
    ) -> None:
        """Create a watcher for a directory and optional glob pattern."""

        self.directory = directory
        self.file_pattern = file_pattern
        self.min_stable_seconds = min_stable_seconds
        self._observed: Dict[Path, _ObservedFile] = {}

    def ensure_directory(self) -> None:
        """Create the watch directory and processing archives when missing."""

        self.directory.mkdir(parents=True, exist_ok=True)
        for name in RESERVED_DIRECTORIES:
            (self.directory / name).mkdir(parents=True, exist_ok=True)

    def poll(self, now: Optional[float] = None) -> list[Path]:
        """Return stable files that have not been claimed yet."""

        self.ensure_directory()
        current_time = time.monotonic() if now is None else now
        new_files: list[Path] = []
        seen_now: set[Path] = set()

        for path in self._iter_candidate_files():
            resolved = path.resolve()
            seen_now.add(resolved)
            snapshot = read_file_snapshot(resolved)
            if snapshot is None:
                continue

            observed = self._observed.get(resolved)
            previous = observed.snapshot if observed else None
            first_seen_at = observed.first_seen_at if observed else None
            if snapshot[0] <= 0 or previous != snapshot:
                self._observed[resolved] = _ObservedFile(snapshot, current_time)
                LOGGER.debug("Recording unstable or empty file: %s", resolved)
                continue

            if not is_file_stable(
                resolved,
                previous,
                first_seen_at,
                current_time,
                self.min_stable_seconds,
            ):
                LOGGER.debug("Skipping unstable file: %s", resolved)
                continue

            new_files.append(resolved)

        stale = [path for path in self._observed if path not in seen_now]
        for path in stale:
            self._observed.pop(path, None)

        return sorted(new_files)

    def forget(self, path: Path) -> None:
        """Drop observation state after a file is claimed or moved."""

        self._observed.pop(path.resolve(), None)

    def _iter_candidate_files(self) -> Iterable[Path]:
        """Yield regular files from the watched directory."""

        try:
            yield from (
                path
                for path in self.directory.glob(self.file_pattern)
                if path.is_file()
                and not path.name.startswith(".")
                and path.parent.resolve() == self.directory.resolve()
            )
        except OSError as exc:
            LOGGER.error("Unable to scan ticket directory %s: %s", self.directory, exc)
