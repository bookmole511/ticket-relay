"""Unit tests for ticket type and ticket_id normalization."""

from __future__ import annotations

import pytest

from models import TicketRequest
from ticket_type import TicketTypeError, normalize_ticket_type


@pytest.mark.parametrize("value", [1, 12, "3", "12"])
def test_normalize_accepts_supported_types(value: object) -> None:
    """Supported integers and numeric strings normalize to int."""

    assert normalize_ticket_type(value) in range(1, 13)


@pytest.mark.parametrize("value", [0, 13, 99, "abc", "", True, False, None, 3.5])
def test_normalize_rejects_unsupported_types(value: object) -> None:
    """Unsupported values raise TicketTypeError."""

    with pytest.raises(TicketTypeError):
        normalize_ticket_type(value)


def test_to_payload_replaces_blank_ticket_id() -> None:
    """Blank ticket ids are replaced with a generated identifier."""

    payload = TicketRequest(type="4", ticket_id="  ").to_payload()
    assert payload["type"] == 4
    assert payload["ticket_id"]
    assert payload["ticket_id"] != "None"
