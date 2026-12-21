"""Claim, archive, and retry-state helpers for ticket files."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

LOGGER = logging.getLogger(__name__)
RETRY_STATE_NAME = ".retry-state.json"


class TicketFileStore:
    """Move ticket files between watch, processing, processed, and failed."""

    def __init__(self, directory: Path) -> None:
        """Bind the store to a watch directory."""

        self.directory = directory.resolve()
        self.processing_dir = self.directory / "processing"
        self.processed_dir = self.directory / "processed"
        self.failed_dir = self.directory / "failed"
        self.retry_state_path = self.directory / RETRY_STATE_NAME

    def ensure_directories(self) -> None:
        """Create archive directories when they do not exist."""

        self.directory.mkdir(parents=True, exist_ok=True)
        self.processing_dir.mkdir(parents=True, exist_ok=True)
        self.processed_dir.mkdir(parents=True, exist_ok=True)
        self.failed_dir.mkdir(parents=True, exist_ok=True)

    def recover_processing(self) -> list[Path]:
        """Return leftover processing files to the watch directory."""

        self.ensure_directories()
        recovered: list[Path] = []
        for path in sorted(self.processing_dir.glob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            destination = self._unique_destination(self.directory / path.name)
            path.replace(destination)
            recovered.append(destination)
            LOGGER.warning("Recovered in-flight ticket file: %s", destination)
        return recovered

    def claim(self, path: Path) -> Optional[Path]:
        """Atomically move a watch-directory file into processing/."""

        source = path.resolve()
        if source.parent != self.directory:
            return None
        destination = self.processing_dir / source.name
        try:
            source.replace(destination)
        except FileNotFoundError:
            LOGGER.info("Ticket file already claimed: %s", source)
            return None
        except OSError as exc:
            LOGGER.warning("Unable to claim ticket file %s: %s", source, exc)
            return None
        return destination

    def return_to_watch(self, path: Path) -> Path:
        """Move a processing file back to the watch directory for retry."""

        destination = self._unique_destination(self.directory / path.name)
        path.replace(destination)
        return destination

    def move_processed(self, path: Path) -> Path:
        """Archive a successfully forwarded ticket."""

        destination = self._unique_destination(self.processed_dir / path.name)
        path.replace(destination)
        self.clear_retry_state(path.name)
        return destination

    def move_failed(self, path: Path) -> Path:
        """Archive a permanently failed ticket."""

        destination = self._unique_destination(self.failed_dir / path.name)
        path.replace(destination)
        self.clear_retry_state(path.name)
        return destination

    def load_retry_state(self) -> dict[str, Any]:
        """Load per-file delivery cycle counters."""

        if not self.retry_state_path.exists():
            return {}
        try:
            with self.retry_state_path.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, json.JSONDecodeError) as exc:
            LOGGER.warning("Unable to read retry state: %s", exc)
            return {}
        return data if isinstance(data, dict) else {}

    def save_retry_state(self, state: dict[str, Any]) -> None:
        """Persist per-file delivery cycle counters."""

        temp_path = self.retry_state_path.with_suffix(".tmp")
        with temp_path.open("w", encoding="utf-8") as file:
            json.dump(state, file, ensure_ascii=False, indent=2, sort_keys=True)
        temp_path.replace(self.retry_state_path)

    def increment_cycle(self, filename: str, error_message: Optional[str]) -> int:
        """Increase the delivery cycle count for a file and return the new value."""

        state = self.load_retry_state()
        entry = state.get(filename, {"cycles": 0, "last_error": None})
        cycles = int(entry.get("cycles", 0)) + 1
        state[filename] = {"cycles": cycles, "last_error": error_message}
        self.save_retry_state(state)
        return cycles

    def clear_retry_state(self, filename: str) -> None:
        """Remove retry counters for a completed file."""

        state = self.load_retry_state()
        if filename not in state:
            return
        state.pop(filename, None)
        self.save_retry_state(state)

    def _unique_destination(self, destination: Path) -> Path:
        """Avoid overwriting an existing archive file with the same name."""

        if not destination.exists():
            return destination
        stem = destination.stem
        suffix = destination.suffix
        index = 1
        while True:
            candidate = destination.with_name(f"{stem}.{index}{suffix}")
            if not candidate.exists():
                return candidate
            index += 1
