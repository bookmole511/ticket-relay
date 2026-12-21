"""Shared ticket type normalization rules for TicketRelayProcessor."""

from __future__ import annotations

from typing import Union

SUPPORTED_TICKET_TYPES = frozenset(range(1, 13))
TicketType = Union[int, str]


class TicketTypeError(ValueError):
    """Raised when a ticket type is outside the supported 1-12 range."""


def normalize_ticket_type(ticket_type: object) -> int:
    """Return an integer ticket type in the inclusive range 1-12.

    Accepts integers and integer-like strings. Boolean values are rejected
    because ``bool`` is a subclass of ``int``.
    """

    if ticket_type is None:
        raise TicketTypeError("type is required")
    if isinstance(ticket_type, bool):
        raise TicketTypeError("type must be an integer from 1 to 12")

    normalized: int | None = None
    if isinstance(ticket_type, int):
        normalized = ticket_type
    elif isinstance(ticket_type, str):
        stripped = ticket_type.strip()
        if not stripped:
            raise TicketTypeError("type cannot be empty")
        if stripped.isdigit():
            normalized = int(stripped)

    if normalized not in SUPPORTED_TICKET_TYPES:
        raise TicketTypeError(
            "type must be an integer or integer-like string from 1 to 12"
        )
    return normalized
