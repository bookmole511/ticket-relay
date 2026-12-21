"""Ticket parsing and forwarding logic."""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

import requests
from requests import Session

from api_health_checker import ApiHealthChecker
from ticket_type import TicketTypeError, normalize_ticket_type

LOGGER = logging.getLogger(__name__)


class TicketParseError(ValueError):
    """Raised when a ticket file cannot be parsed."""


@dataclass(frozen=True)
class TicketForwardResult:
    """Detailed result for one ticket forwarding attempt."""

    filename: str
    start_time: datetime
    end_time: datetime
    success: bool
    should_retry: bool
    ticket_id: Optional[str] = None
    api_status_code: Optional[int] = None
    api_message: Optional[str] = None
    error_message: Optional[str] = None
    ticket_content: Optional[dict[str, Any]] = None
    request_id: Optional[str] = None
    retry_count: int = 0


class TicketForwarder:
    """Parse ticket files and forward them to a healthy API endpoint."""

    def __init__(
        self,
        target_url: str,
        timeout: float,
        max_retries: int,
        health_checker: ApiHealthChecker,
        session: Optional[Session] = None,
        api_key: str = "",
        shutdown_event: Optional[threading.Event] = None,
        log_response_body: bool = False,
    ) -> None:
        """Create a forwarder with retry behavior and health checking."""

        self.target_url = target_url
        self.timeout = timeout
        self.max_retries = max_retries
        self.health_checker = health_checker
        self.session = session or requests.Session()
        self.api_key = api_key
        self.shutdown_event = shutdown_event or threading.Event()
        self.log_response_body = log_response_body

    def forward_file(self, path: Path) -> TicketForwardResult:
        """Parse a ticket file and forward it if the target API is healthy."""

        start_time = datetime.now(timezone.utc)
        request_id = str(uuid4())

        try:
            payload = self._parse_with_reread(path)
        except TicketParseError as exc:
            LOGGER.error(
                "Unable to parse ticket file %s request_id=%s: %s",
                path,
                request_id,
                exc,
            )
            return self._build_result(
                path=path,
                start_time=start_time,
                success=False,
                should_retry=False,
                error_message=str(exc),
                request_id=request_id,
            )

        payload = self.ensure_ticket_id(path, payload)

        if self.shutdown_event.is_set():
            return self._build_result(
                path=path,
                start_time=start_time,
                success=False,
                should_retry=True,
                payload=payload,
                error_message="Shutdown requested before forwarding",
                request_id=request_id,
            )

        if not self.health_checker.is_healthy():
            LOGGER.warning(
                "API is unhealthy; ticket will be retried later: %s request_id=%s",
                path,
                request_id,
            )
            return self._build_result(
                path=path,
                start_time=start_time,
                success=False,
                should_retry=True,
                payload=payload,
                error_message="API health check failed",
                request_id=request_id,
            )

        return self._post_with_retries(payload, path, start_time, request_id)

    def parse_ticket(self, path: Path) -> dict[str, Any]:
        """Parse and validate a JSON ticket file for TicketReceiverAPI."""

        try:
            with path.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except OSError as exc:
            raise TicketParseError(f"could not read file: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise TicketParseError(f"invalid JSON: {exc}") from exc

        if not isinstance(data, dict):
            raise TicketParseError("ticket JSON must be an object")
        try:
            data["type"] = normalize_ticket_type(data.get("type"))
        except TicketTypeError as exc:
            raise TicketParseError(str(exc)) from exc

        return data

    def ensure_ticket_id(self, path: Path, payload: dict[str, Any]) -> dict[str, Any]:
        """Guarantee a stable ticket_id and write it back to the file when needed."""

        ticket_id = payload.get("ticket_id")
        if ticket_id is None or str(ticket_id).strip() == "":
            payload["ticket_id"] = str(uuid4())
            self._write_payload(path, payload)
            LOGGER.info("Assigned ticket_id=%s to %s", payload["ticket_id"], path)
        else:
            payload["ticket_id"] = str(ticket_id).strip()
        return payload

    def _parse_with_reread(self, path: Path) -> dict[str, Any]:
        """Parse a ticket, rereading once when the first attempt fails."""

        try:
            return self.parse_ticket(path)
        except TicketParseError as first_error:
            LOGGER.warning("First parse failed for %s: %s; rereading", path, first_error)
            return self.parse_ticket(path)

    def _write_payload(self, path: Path, payload: dict[str, Any]) -> None:
        """Atomically replace a ticket file with the updated payload."""

        temp_path = path.with_suffix(path.suffix + ".tmp")
        with temp_path.open("w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
            file.write("\n")
        temp_path.replace(path)

    def _post_with_retries(
        self,
        payload: dict[str, Any],
        source_path: Path,
        start_time: datetime,
        request_id: str,
    ) -> TicketForwardResult:
        """POST a parsed ticket payload with exponential backoff retries."""

        attempts = self.max_retries + 1
        last_status_code: Optional[int] = None
        last_api_message: Optional[str] = None
        last_error_message: Optional[str] = None
        retry_count = 0
        headers = {
            "X-API-Key": self.api_key,
            "X-Request-ID": request_id,
        }

        for attempt in range(1, attempts + 1):
            if self.shutdown_event.is_set():
                LOGGER.info(
                    "Shutdown requested; stopping retries for %s request_id=%s",
                    source_path,
                    request_id,
                )
                return self._build_result(
                    path=source_path,
                    start_time=start_time,
                    success=False,
                    should_retry=True,
                    payload=payload,
                    api_status_code=last_status_code,
                    api_message=last_api_message,
                    error_message="Shutdown requested during retries",
                    request_id=request_id,
                    retry_count=retry_count,
                )

            try:
                response = self.session.post(
                    self.target_url,
                    json=payload,
                    timeout=self.timeout,
                    headers=headers,
                )
                last_status_code = response.status_code
                last_api_message = self._history_message(response)
                if 200 <= response.status_code < 300:
                    LOGGER.info(
                        "Forwarded ticket %s from %s request_id=%s",
                        payload.get("ticket_id"),
                        source_path,
                        request_id,
                    )
                    return self._build_result(
                        path=source_path,
                        start_time=start_time,
                        success=True,
                        should_retry=False,
                        payload=payload,
                        api_status_code=response.status_code,
                        api_message=last_api_message,
                        request_id=request_id,
                        retry_count=retry_count,
                    )

                if 400 <= response.status_code < 500:
                    LOGGER.error(
                        "Permanent client error for %s status=%s request_id=%s",
                        source_path,
                        response.status_code,
                        request_id,
                    )
                    return self._build_result(
                        path=source_path,
                        start_time=start_time,
                        success=False,
                        should_retry=False,
                        payload=payload,
                        api_status_code=response.status_code,
                        api_message=last_api_message,
                        error_message=f"Target API returned status {response.status_code}",
                        request_id=request_id,
                        retry_count=retry_count,
                    )

                LOGGER.warning(
                    "Forward attempt %s/%s failed for %s with status %s request_id=%s",
                    attempt,
                    attempts,
                    source_path,
                    response.status_code,
                    request_id,
                )
                last_error_message = f"Target API returned status {response.status_code}"
            except requests.RequestException as exc:
                last_error_message = str(exc)
                LOGGER.warning(
                    "Forward attempt %s/%s failed for %s request_id=%s: %s",
                    attempt,
                    attempts,
                    source_path,
                    request_id,
                    exc,
                )

            if attempt < attempts:
                retry_count += 1
                delay = min(2 ** (attempt - 1), 30)
                if self.shutdown_event.wait(delay):
                    LOGGER.info(
                        "Shutdown requested during backoff for %s request_id=%s",
                        source_path,
                        request_id,
                    )
                    return self._build_result(
                        path=source_path,
                        start_time=start_time,
                        success=False,
                        should_retry=True,
                        payload=payload,
                        api_status_code=last_status_code,
                        api_message=last_api_message,
                        error_message="Shutdown requested during retries",
                        request_id=request_id,
                        retry_count=retry_count,
                    )

        LOGGER.error("Exhausted retries for ticket file: %s request_id=%s", source_path, request_id)
        return self._build_result(
            path=source_path,
            start_time=start_time,
            success=False,
            should_retry=True,
            payload=payload,
            api_status_code=last_status_code,
            api_message=last_api_message,
            error_message=last_error_message or "Exhausted retries",
            request_id=request_id,
            retry_count=retry_count,
        )

    def _history_message(self, response: requests.Response) -> str:
        """Return a short status message, optionally including a body preview."""

        reason = response.reason or ""
        summary = f"{response.status_code} {reason}".strip()
        if self.log_response_body:
            preview = (response.text or "")[:500]
            if preview:
                return f"{summary}: {preview}"
        return summary

    def _build_result(
        self,
        *,
        path: Path,
        start_time: datetime,
        success: bool,
        should_retry: bool,
        payload: Optional[dict[str, Any]] = None,
        api_status_code: Optional[int] = None,
        api_message: Optional[str] = None,
        error_message: Optional[str] = None,
        request_id: Optional[str] = None,
        retry_count: int = 0,
    ) -> TicketForwardResult:
        """Create a structured forwarding result with completion timing."""

        ticket_id = payload.get("ticket_id") if payload else None
        return TicketForwardResult(
            filename=str(path),
            start_time=start_time,
            end_time=datetime.now(timezone.utc),
            success=success,
            should_retry=should_retry,
            ticket_id=str(ticket_id) if ticket_id is not None else None,
            api_status_code=api_status_code,
            api_message=api_message,
            error_message=error_message,
            ticket_content=payload,
            request_id=request_id,
            retry_count=retry_count,
        )
