"""Tests for claim, archive, and delivery-cycle limits."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

from config import ApiConfig, Config, LoggingConfig, WatchConfig
from processor import TicketRelayProcessor
from ticket_forwarder import TicketForwardResult
from datetime import datetime, timezone


def _config(tmp_path: Path, max_delivery_cycles: int = 2) -> Config:
    config = Config.__new__(Config)
    config.path = tmp_path / "config.ini"
    config.watch = WatchConfig(
        directory=tmp_path / "tickets",
        poll_interval=1,
        file_pattern="*.json",
        min_stable_seconds=0,
    )
    config.api = ApiConfig(
        target_url="http://example.test/tickets",
        health_check_url="http://example.test/health",
        timeout=1,
        max_retries=0,
        max_delivery_cycles=max_delivery_cycles,
        api_key="test-key",
    )
    config.logging = LoggingConfig(
        log_dir=tmp_path / "logs",
        log_level="INFO",
        log_response_body=False,
        log_max_bytes=1024,
        log_backup_count=1,
    )
    return config


def _result(**overrides: object) -> TicketForwardResult:
    now = datetime.now(timezone.utc)
    values = {
        "filename": "ticket.json",
        "start_time": now,
        "end_time": now,
        "success": True,
        "should_retry": False,
        "ticket_id": "T1",
        "api_status_code": 200,
        "api_message": "200 OK",
        "error_message": None,
        "ticket_content": {"type": 1, "ticket_id": "T1"},
        "request_id": "req",
        "retry_count": 0,
    }
    values.update(overrides)
    return TicketForwardResult(**values)  # type: ignore[arg-type]


def test_success_moves_file_to_processed(tmp_path: Path) -> None:
    """Successful delivery archives the ticket under processed/."""

    processor = TicketRelayProcessor(_config(tmp_path))
    tickets = processor.config.watch.directory
    tickets.mkdir(parents=True, exist_ok=True)
    path = tickets / "ticket.json"
    path.write_text(json.dumps({"type": 1, "ticket_id": "T1"}), encoding="utf-8")
    processor.forwarder.forward_file = Mock(return_value=_result())  # type: ignore[method-assign]
    processor._process_ticket(path)
    assert not path.exists()
    assert (tickets / "processed" / "ticket.json").exists()


def test_permanent_failure_moves_file_to_failed(tmp_path: Path) -> None:
    """Permanent failures archive the ticket under failed/."""

    processor = TicketRelayProcessor(_config(tmp_path))
    tickets = processor.config.watch.directory
    tickets.mkdir(parents=True, exist_ok=True)
    path = tickets / "ticket.json"
    path.write_text("{", encoding="utf-8")
    processor.forwarder.forward_file = Mock(  # type: ignore[method-assign]
        return_value=_result(success=False, should_retry=False, error_message="invalid JSON")
    )
    processor._process_ticket(path)
    assert (tickets / "failed" / "ticket.json").exists()


def test_retry_limit_moves_file_to_failed(tmp_path: Path) -> None:
    """Exceeding max_delivery_cycles isolates the ticket."""

    processor = TicketRelayProcessor(_config(tmp_path, max_delivery_cycles=2))
    tickets = processor.config.watch.directory
    tickets.mkdir(parents=True, exist_ok=True)
    path = tickets / "ticket.json"
    path.write_text(json.dumps({"type": 1, "ticket_id": "T1"}), encoding="utf-8")
    processor.forwarder.forward_file = Mock(  # type: ignore[method-assign]
        return_value=_result(success=False, should_retry=True, error_message="timeout")
    )
    processor._process_ticket(path)
    returned = tickets / "ticket.json"
    assert returned.exists()
    processor._process_ticket(returned)
    assert (tickets / "failed" / "ticket.json").exists()
