"""FastAPI application entry point for TicketReceiverAPI."""

from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Optional
from uuid import uuid4

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from config import Settings, get_settings
from dispatcher import TicketDispatcher, UnknownTicketTypeError
from idempotency import IdempotencyStore
from metrics import TicketMetrics
from models import (
    HealthChecks,
    HealthResponse,
    MetricsResponse,
    TicketRequest,
    TicketResponse,
    TicketResult,
)
from utils import setup_logging

LOGGER = logging.getLogger(__name__)


def create_app(
    settings: Optional[Settings] = None,
    store: Optional[IdempotencyStore] = None,
    metrics: Optional[TicketMetrics] = None,
    dispatcher: Optional[TicketDispatcher] = None,
) -> FastAPI:
    """Build the FastAPI application and its collaborators."""

    resolved_settings = settings or get_settings()
    setup_logging(
        resolved_settings.log_level,
        resolved_settings.resolve_path(resolved_settings.log_file),
        resolved_settings.log_max_bytes,
        resolved_settings.log_backup_count,
    )
    ticket_dispatcher = dispatcher or TicketDispatcher()
    ticket_metrics = metrics or TicketMetrics()
    idempotency_store = store or IdempotencyStore(
        resolved_settings.resolve_path(resolved_settings.idempotency_db)
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        """Manage application startup and graceful shutdown events."""

        LOGGER.info("TicketReceiverAPI starting")
        LOGGER.info("Registered ticket handlers: %s", sorted(ticket_dispatcher.registered_types()))
        yield
        LOGGER.info("TicketReceiverAPI shutting down")

    app = FastAPI(
        title="TicketReceiverAPI",
        description="Receives ticket JSON payloads and dispatches them by type.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.dispatcher = ticket_dispatcher
    app.state.metrics = ticket_metrics
    app.state.store = idempotency_store

    if resolved_settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.cors_origin_list,
            allow_credentials=resolved_settings.cors_allow_credentials,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    def require_api_key(
        x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    ) -> None:
        """Reject ticket and metrics calls that lack a matching API key."""

        if resolved_settings.auth_disabled:
            return
        expected = resolved_settings.api_key
        provided = x_api_key or ""
        if not provided or not secrets.compare_digest(provided, expected):
            ticket_metrics.increment("tickets_rejected")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing API key",
            )

    @app.middleware("http")
    async def attach_request_id(request: Request, call_next):
        """Ensure every request has an X-Request-ID for log correlation."""

        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        """Convert unexpected exceptions into a safe JSON response."""

        request_id = getattr(request.state, "request_id", "-")
        LOGGER.exception("Unhandled application error request_id=%s: %s", request_id, exc)
        ticket_metrics.increment("tickets_failed")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error"},
        )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    async def health() -> HealthResponse | JSONResponse:
        """Return API health, readiness, and current UTC timestamp."""

        store_status = "ok"
        ready = True
        try:
            idempotency_store.ping()
        except Exception:
            LOGGER.exception("Idempotency store is unavailable")
            store_status = "error"
            ready = False

        payload = HealthResponse(
            status="healthy" if ready else "unhealthy",
            ready=ready,
            timestamp=datetime.now(timezone.utc),
            checks=HealthChecks(
                idempotency_store=store_status,
                dispatcher="ok" if ticket_dispatcher.registered_types() else "error",
            ),
        )
        if not ready or payload.checks.dispatcher != "ok":
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content=payload.model_dump(mode="json"),
            )
        return payload

    @app.get(
        "/metrics",
        response_model=MetricsResponse,
        tags=["system"],
        dependencies=[Depends(require_api_key)],
    )
    async def metrics_endpoint() -> MetricsResponse:
        """Return in-process ticket counters."""

        return MetricsResponse(**ticket_metrics.snapshot())

    @app.post(
        "/tickets",
        response_model=TicketResponse,
        tags=["tickets"],
        dependencies=[Depends(require_api_key)],
    )
    async def receive_ticket(ticket: TicketRequest, request: Request) -> TicketResponse:
        """Receive a ticket payload, dispatch it by type, and return the result."""

        request_id = getattr(request.state, "request_id", "-")
        ticket_payload = ticket.to_payload()
        ticket_id = str(ticket_payload["ticket_id"])
        LOGGER.info(
            "Received ticket request_id=%s ticket_id=%s type=%s",
            request_id,
            ticket_id,
            ticket_payload.get("type"),
        )

        def produce_response() -> dict[str, Any]:
            try:
                handler_result = ticket_dispatcher.dispatch(ticket_payload)
            except UnknownTicketTypeError as exc:
                ticket_metrics.increment("tickets_rejected")
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc
            except Exception:
                ticket_metrics.increment("tickets_failed")
                raise

            return TicketResponse(
                status="success",
                message="Ticket processed successfully",
                type=ticket_payload["type"],
                ticket_id=ticket_id,
                result=TicketResult.model_validate(handler_result),
            ).model_dump()

        stored, replayed = idempotency_store.get_or_create(
            ticket_id,
            str(ticket_payload["type"]),
            produce_response,
        )
        if replayed:
            ticket_metrics.increment("tickets_replayed")
            LOGGER.info(
                "Replayed ticket request_id=%s ticket_id=%s",
                request_id,
                ticket_id,
            )
        else:
            ticket_metrics.increment("tickets_received")
        return TicketResponse.model_validate(stored)

    return app


app = create_app()


def main() -> None:
    """Run the API server with Uvicorn."""

    settings = get_settings()
    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        reload=settings.reload,
    )


if __name__ == "__main__":
    main()
