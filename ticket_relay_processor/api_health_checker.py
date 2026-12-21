"""API health checking for TicketRelayProcessor."""

from __future__ import annotations

import logging
from typing import Optional
from uuid import uuid4

import requests
from requests import Session

LOGGER = logging.getLogger(__name__)


class ApiHealthChecker:
    """Perform health checks against the configured API endpoint."""

    def __init__(
        self,
        health_check_url: str,
        timeout: float,
        session: Optional[Session] = None,
    ) -> None:
        """Create a health checker for a URL."""

        self.health_check_url = health_check_url
        self.timeout = timeout
        self.session = session or requests.Session()

    def is_healthy(self) -> bool:
        """Return True when the health endpoint is ready to accept tickets."""

        request_id = str(uuid4())
        try:
            response = self.session.get(
                self.health_check_url,
                timeout=self.timeout,
                headers={"X-Request-ID": request_id},
            )
            if not (200 <= response.status_code < 300):
                LOGGER.warning(
                    "Health check failed for %s with status %s request_id=%s",
                    self.health_check_url,
                    response.status_code,
                    request_id,
                )
                return False

            try:
                payload = response.json()
            except ValueError:
                LOGGER.warning(
                    "Health check returned non-JSON body request_id=%s",
                    request_id,
                )
                return False

            status = payload.get("status") if isinstance(payload, dict) else None
            ready = payload.get("ready") if isinstance(payload, dict) else None
            if status == "healthy" and ready is True:
                LOGGER.debug(
                    "Health check succeeded request_id=%s status=%s",
                    request_id,
                    response.status_code,
                )
                return True

            LOGGER.warning(
                "Health check body was not ready request_id=%s status=%s ready=%s",
                request_id,
                status,
                ready,
            )
            return False
        except requests.RequestException as exc:
            LOGGER.warning(
                "Health check request failed for %s request_id=%s: %s",
                self.health_check_url,
                request_id,
                exc,
            )
            return False
