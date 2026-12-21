"""Tests for parsing, retry classification, and shutdown-aware backoff."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from api_health_checker import ApiHealthChecker
from ticket_forwarder import TicketForwarder, TicketParseError


class DummyResponse:
    """Minimal stand-in for requests.Response."""

    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.reason = "OK" if status_code < 400 else "Error"

    def json(self) -> dict:
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def _write_ticket(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _forwarder(
    session: Mock,
    health: Mock | None = None,
    shutdown_event: threading.Event | None = None,
    max_retries: int = 2,
) -> TicketForwarder:
    checker = health or Mock(spec=ApiHealthChecker)
    if health is None:
        checker.is_healthy.return_value = True
    return TicketForwarder(
        target_url="http://example.test/tickets",
        timeout=1,
        max_retries=max_retries,
        health_checker=checker,
        session=session,
        api_key="test-key",
        shutdown_event=shutdown_event or threading.Event(),
    )


def test_parse_rejects_invalid_type(tmp_path: Path) -> None:
    """Out-of-range ticket types fail parsing."""

    path = _write_ticket(tmp_path / "bad.json", {"type": 99})
    forwarder = _forwarder(Mock())
    with pytest.raises(TicketParseError):
        forwarder.parse_ticket(path)


def test_invalid_json_is_permanent_even_when_unhealthy(tmp_path: Path) -> None:
    """Parse errors are recorded before the health check."""

    path = tmp_path / "broken.json"
    path.write_text("{", encoding="utf-8")
    health = Mock(spec=ApiHealthChecker)
    health.is_healthy.return_value = False
    result = _forwarder(Mock(), health=health).forward_file(path)
    assert result.success is False
    assert result.should_retry is False
    health.is_healthy.assert_not_called()


def test_missing_ticket_id_is_written_back(tmp_path: Path) -> None:
    """Files without ticket_id receive a stable identifier."""

    path = _write_ticket(tmp_path / "ticket.json", {"type": 1})
    session = Mock()
    session.post.return_value = DummyResponse(200, text="ok")
    result = _forwarder(session).forward_file(path)
    assert result.success is True
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["ticket_id"]
    assert stored["ticket_id"] != "None"
    posted = session.post.call_args.kwargs["json"]
    assert posted["ticket_id"] == stored["ticket_id"]
    assert session.post.call_args.kwargs["headers"]["X-API-Key"] == "test-key"


def test_null_ticket_id_is_replaced(tmp_path: Path) -> None:
    """JSON null ticket_id is replaced rather than becoming the string None."""

    path = _write_ticket(tmp_path / "ticket.json", {"type": 1, "ticket_id": None})
    session = Mock()
    session.post.return_value = DummyResponse(200)
    result = _forwarder(session).forward_file(path)
    assert result.ticket_id != "None"
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["ticket_id"] == result.ticket_id


def test_http_400_is_not_retried(tmp_path: Path) -> None:
    """Client errors are permanent failures."""

    path = _write_ticket(tmp_path / "ticket.json", {"type": 1, "ticket_id": "T1"})
    session = Mock()
    session.post.return_value = DummyResponse(400, text="bad request")
    result = _forwarder(session, max_retries=3).forward_file(path)
    assert result.success is False
    assert result.should_retry is False
    assert session.post.call_count == 1
    assert result.api_message == "400 Error"


def test_http_500_is_retried(tmp_path: Path) -> None:
    """Server errors are retried until attempts are exhausted."""

    path = _write_ticket(tmp_path / "ticket.json", {"type": 1, "ticket_id": "T1"})
    session = Mock()
    session.post.return_value = DummyResponse(500, text="boom")
    shutdown = threading.Event()
    forwarder = _forwarder(session, shutdown_event=shutdown, max_retries=2)
    forwarder.shutdown_event.wait = Mock(return_value=False)  # type: ignore[method-assign]
    result = forwarder.forward_file(path)
    assert result.success is False
    assert result.should_retry is True
    assert session.post.call_count == 3
    assert result.retry_count == 2


def test_shutdown_stops_backoff(tmp_path: Path) -> None:
    """A shutdown request interrupts retry waits and leaves the ticket retryable."""

    path = _write_ticket(tmp_path / "ticket.json", {"type": 1, "ticket_id": "T1"})
    session = Mock()
    session.post.side_effect = requests.Timeout("timed out")
    shutdown = threading.Event()
    forwarder = _forwarder(session, shutdown_event=shutdown, max_retries=3)

    def wait_and_stop(delay: float) -> bool:
        shutdown.set()
        return True

    forwarder.shutdown_event.wait = wait_and_stop  # type: ignore[method-assign]
    result = forwarder.forward_file(path)
    assert result.should_retry is True
    assert result.success is False
    assert session.post.call_count == 1
