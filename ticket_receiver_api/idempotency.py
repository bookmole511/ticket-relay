"""SQLite-backed idempotency store for processed tickets."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional


class IdempotencyStore:
    """Persist processed ticket responses keyed by ticket_id."""

    def __init__(self, db_path: Path) -> None:
        """Open or create the SQLite database."""

        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        """Return a SQLite connection with row access by name."""

        connection = sqlite3.connect(self.db_path, timeout=30, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        """Create the processed ticket table when it does not exist."""

        with self._lock:
            with self._connect() as connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS processed_tickets (
                        ticket_id TEXT PRIMARY KEY,
                        response_json TEXT NOT NULL,
                        type TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                connection.commit()

    def ping(self) -> None:
        """Raise when the store cannot be queried."""

        with self._lock:
            with self._connect() as connection:
                connection.execute("SELECT 1 FROM processed_tickets LIMIT 1")

    def get(self, ticket_id: str) -> Optional[dict[str, Any]]:
        """Return a stored response for ticket_id, if present."""

        with self._lock:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT response_json FROM processed_tickets WHERE ticket_id = ?",
                    (ticket_id,),
                ).fetchone()
        if row is None:
            return None
        return json.loads(row["response_json"])

    def get_or_create(
        self,
        ticket_id: str,
        ticket_type: str,
        producer: Callable[[], dict[str, Any]],
    ) -> tuple[dict[str, Any], bool]:
        """Return a stored response or create one while holding the store lock.

        The boolean is True when an earlier response was replayed.
        """

        with self._lock:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT response_json FROM processed_tickets WHERE ticket_id = ?",
                    (ticket_id,),
                ).fetchone()
                if row is not None:
                    return json.loads(row["response_json"]), True

            response = producer()
            payload = json.dumps(response, ensure_ascii=False)
            created_at = datetime.now(timezone.utc).isoformat()
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO processed_tickets (ticket_id, response_json, type, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (ticket_id, payload, ticket_type, created_at),
                )
                connection.commit()
            return response, False
