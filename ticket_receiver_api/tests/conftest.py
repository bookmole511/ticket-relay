"""Pytest fixtures for TicketReceiverAPI."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

SERVICE_DIR = Path(__file__).resolve().parents[1]
if str(SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICE_DIR))

os.environ.setdefault("TICKET_RECEIVER_API_KEY", "test-key")
os.environ.setdefault("TICKET_RECEIVER_AUTH_DISABLED", "false")
os.environ.setdefault("TICKET_RECEIVER_HOST", "127.0.0.1")

from config import Settings, get_settings  # noqa: E402
from idempotency import IdempotencyStore  # noqa: E402
from main import create_app  # noqa: E402
from metrics import TicketMetrics  # noqa: E402


@pytest.fixture
def api_key() -> str:
    """Return the API key used by authenticated test requests."""

    return "test-key"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Return isolated receiver settings for one test."""

    get_settings.cache_clear()
    return Settings(
        host="127.0.0.1",
        api_key="test-key",
        auth_disabled=False,
        cors_origins="",
        idempotency_db=tmp_path / "idempotency.sqlite",
        log_file=tmp_path / "receiver.log",
    )


@pytest.fixture
def client(settings: Settings) -> TestClient:
    """Return a TestClient bound to an isolated application."""

    store = IdempotencyStore(settings.resolve_path(settings.idempotency_db))
    app = create_app(settings=settings, store=store, metrics=TicketMetrics())
    with TestClient(app) as test_client:
        yield test_client
