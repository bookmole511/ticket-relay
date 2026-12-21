"""In-process ticket counters for TicketReceiverAPI."""

from __future__ import annotations

import threading
from typing import Dict


class TicketMetrics:
    """Track ticket receive, replay, reject, and failure counts."""

    def __init__(self) -> None:
        """Create zeroed counters."""

        self._lock = threading.Lock()
        self._counts: Dict[str, int] = {
            "tickets_received": 0,
            "tickets_replayed": 0,
            "tickets_rejected": 0,
            "tickets_failed": 0,
        }

    def increment(self, name: str) -> None:
        """Increase one named counter by one."""

        with self._lock:
            self._counts[name] = self._counts.get(name, 0) + 1

    def snapshot(self) -> Dict[str, int]:
        """Return a copy of the current counters."""

        with self._lock:
            return dict(self._counts)
