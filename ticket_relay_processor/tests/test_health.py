"""Tests for the processor health-check contract."""

from __future__ import annotations

from unittest.mock import Mock

from api_health_checker import ApiHealthChecker


class DummyResponse:
    """Minimal stand-in for requests.Response."""

    def __init__(self, status_code: int, payload: dict | None) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def test_health_requires_ready_body() -> None:
    """A 2xx response is healthy only when status is healthy and ready is true."""

    session = Mock()
    checker = ApiHealthChecker("http://example.test/health", timeout=1, session=session)

    session.get.return_value = DummyResponse(200, {"status": "healthy"})
    assert checker.is_healthy() is False

    session.get.return_value = DummyResponse(
        200, {"status": "healthy", "ready": True}
    )
    assert checker.is_healthy() is True

    session.get.return_value = DummyResponse(
        503, {"status": "unhealthy", "ready": False}
    )
    assert checker.is_healthy() is False
