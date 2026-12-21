"""Pydantic models for TicketReceiverAPI."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ticket_type import TicketType, TicketTypeError, normalize_ticket_type


class TicketRequest(BaseModel):
    """Incoming ticket payload that requires a type field in the range 1-12."""

    type: TicketType = Field(
        ...,
        description="Ticket type used by the dispatcher. Integer or integer-like string from 1 to 12.",
        json_schema_extra={"examples": [1, "12"]},
    )
    ticket_id: Optional[str] = Field(
        default=None,
        description="Stable ticket identifier. Generated when missing or null.",
    )

    model_config = ConfigDict(extra="allow")

    @field_validator("type", mode="before")
    @classmethod
    def validate_type(cls, value: object) -> object:
        """Reject ticket types outside the supported range before coercion."""

        try:
            normalize_ticket_type(value)
        except TicketTypeError as exc:
            raise ValueError(str(exc)) from exc
        return value

    @model_validator(mode="after")
    def normalize_ticket_id(self) -> "TicketRequest":
        """Treat blank ticket ids as missing."""

        if self.ticket_id is not None:
            stripped = str(self.ticket_id).strip()
            self.ticket_id = stripped or None
        return self

    def to_payload(self) -> dict[str, Any]:
        """Return the complete ticket payload, including extra fields."""

        payload = self.model_dump()
        ticket_id = payload.get("ticket_id")
        if ticket_id is None or str(ticket_id).strip() == "":
            payload["ticket_id"] = str(uuid4())
        else:
            payload["ticket_id"] = str(ticket_id).strip()
        payload["type"] = normalize_ticket_type(payload.get("type"))
        return payload


class TicketResult(BaseModel):
    """Handler acknowledgement returned with a processed ticket."""

    ticket_id: str
    handler: str
    accepted: bool


class TicketResponse(BaseModel):
    """Response returned after successful ticket processing."""

    status: str
    message: str
    type: TicketType
    ticket_id: str
    result: TicketResult


class HealthChecks(BaseModel):
    """Readiness checks included in the health response."""

    idempotency_store: str
    dispatcher: str


class HealthResponse(BaseModel):
    """Health check response."""

    status: str
    ready: bool
    timestamp: datetime
    checks: HealthChecks


class MetricsResponse(BaseModel):
    """In-process ticket counters."""

    tickets_received: int
    tickets_replayed: int
    tickets_rejected: int
    tickets_failed: int
