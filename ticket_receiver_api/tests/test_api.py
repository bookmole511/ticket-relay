"""API tests for health, authentication, validation, and idempotency."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_reports_ready_contract(client: TestClient) -> None:
    """Health returns status, readiness, timestamp, and checks."""

    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "healthy"
    assert payload["ready"] is True
    assert "timestamp" in payload
    assert payload["checks"]["idempotency_store"] == "ok"
    assert payload["checks"]["dispatcher"] == "ok"
    assert response.headers.get("X-Request-ID")


def test_tickets_require_api_key(client: TestClient) -> None:
    """POST /tickets rejects missing and incorrect API keys."""

    missing = client.post("/tickets", json={"type": 1})
    assert missing.status_code == 401

    wrong = client.post("/tickets", json={"type": 1}, headers={"X-API-Key": "wrong"})
    assert wrong.status_code == 401


def test_valid_ticket_returns_handler_result(client: TestClient, api_key: str) -> None:
    """A valid ticket is acknowledged and includes the handler result."""

    response = client.post(
        "/tickets",
        json={"type": "3", "ticket_id": "TCK-1001", "subject": "Login issue"},
        headers={"X-API-Key": api_key, "X-Request-ID": "req-1"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "success"
    assert payload["ticket_id"] == "TCK-1001"
    assert payload["type"] == 3
    assert payload["result"]["handler"] == "handle_type_3"
    assert payload["result"]["accepted"] is True
    assert response.headers.get("X-Request-ID") == "req-1"


def test_invalid_types_are_rejected(client: TestClient, api_key: str) -> None:
    """Out-of-range, non-numeric, boolean, and empty types fail model validation."""

    headers = {"X-API-Key": api_key}
    for ticket_type in (99, "abc", True, "", "13"):
        response = client.post("/tickets", json={"type": ticket_type}, headers=headers)
        assert response.status_code == 422, ticket_type


def test_null_ticket_id_is_replaced(client: TestClient, api_key: str) -> None:
    """A JSON null ticket_id becomes a generated UUID rather than the string None."""

    response = client.post(
        "/tickets",
        json={"type": 1, "ticket_id": None},
        headers={"X-API-Key": api_key},
    )
    assert response.status_code == 200
    ticket_id = response.json()["ticket_id"]
    assert ticket_id
    assert ticket_id != "None"


def test_duplicate_ticket_id_is_replayed(client: TestClient, api_key: str) -> None:
    """A second POST with the same ticket_id returns the stored result."""

    headers = {"X-API-Key": api_key}
    first = client.post(
        "/tickets",
        json={"type": 2, "ticket_id": "TCK-DUP"},
        headers=headers,
    )
    second = client.post(
        "/tickets",
        json={"type": 2, "ticket_id": "TCK-DUP"},
        headers=headers,
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()

    metrics = client.get("/metrics", headers=headers)
    assert metrics.status_code == 200
    payload = metrics.json()
    assert payload["tickets_received"] == 1
    assert payload["tickets_replayed"] == 1


def test_metrics_require_api_key(client: TestClient) -> None:
    """GET /metrics uses the same API key as ticket submission."""

    response = client.get("/metrics")
    assert response.status_code == 401
