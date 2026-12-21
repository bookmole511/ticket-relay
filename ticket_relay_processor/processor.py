"""Main orchestration for TicketRelayProcessor."""

from __future__ import annotations

import logging
import signal
import threading
from pathlib import Path

import requests

from api_health_checker import ApiHealthChecker
from config import Config
from ticket_files import TicketFileStore
from ticket_forwarder import TicketForwarder
from ticket_logger import TicketLogger
from ticket_watcher import TicketWatcher

LOGGER = logging.getLogger(__name__)


class TicketRelayProcessor:
    """Continuously watch for ticket files and relay them to an API."""

    def __init__(self, config: Config) -> None:
        """Create the processor and its collaborator classes."""

        self.config = config
        self.shutdown_event = threading.Event()
        self.session = requests.Session()
        self.watcher = TicketWatcher(
            config.watch.directory,
            file_pattern=config.watch.file_pattern,
            min_stable_seconds=config.watch.min_stable_seconds,
        )
        self.file_store = TicketFileStore(config.watch.directory)
        self.file_store.ensure_directories()
        self.health_checker = ApiHealthChecker(
            health_check_url=config.api.health_check_url,
            timeout=config.api.timeout,
            session=self.session,
        )
        self.ticket_logger = TicketLogger(
            log_dir=config.logging.log_dir,
            log_level=config.logging.log_level,
        )
        self.forwarder = TicketForwarder(
            target_url=config.api.target_url,
            timeout=config.api.timeout,
            max_retries=config.api.max_retries,
            health_checker=self.health_checker,
            session=self.session,
            api_key=config.api.api_key,
            shutdown_event=self.shutdown_event,
            log_response_body=config.logging.log_response_body,
        )
        self.success_count = 0
        self.failure_count = 0
        self.retry_count = 0

    def install_signal_handlers(self) -> None:
        """Register SIGINT and SIGTERM handlers for graceful shutdown."""

        signal.signal(signal.SIGINT, self._handle_shutdown_signal)
        signal.signal(signal.SIGTERM, self._handle_shutdown_signal)

    def run(self) -> None:
        """Run the processing loop until shutdown is requested."""

        self.watcher.ensure_directory()
        self.file_store.ensure_directories()
        self.file_store.recover_processing()
        LOGGER.info("Watching for tickets in %s", self.config.watch.directory)
        LOGGER.info("Forwarding healthy traffic to %s", self.config.api.target_url)

        while not self.shutdown_event.is_set():
            try:
                self.process_once()
            except Exception:
                LOGGER.exception("Unexpected error in processing loop")

            self.shutdown_event.wait(self.config.watch.poll_interval)

        LOGGER.info(
            "TicketRelayProcessor stopped success=%s failure=%s retry=%s",
            self.success_count,
            self.failure_count,
            self.retry_count,
        )

    def process_once(self) -> None:
        """Perform a single polling and forwarding cycle."""

        ticket_files = self.watcher.poll()
        for ticket_file in ticket_files:
            if self.shutdown_event.is_set():
                break
            self._process_ticket(ticket_file)
        LOGGER.info(
            "Cycle complete success=%s failure=%s retry=%s",
            self.success_count,
            self.failure_count,
            self.retry_count,
        )

    def stop(self) -> None:
        """Request processor shutdown."""

        self.shutdown_event.set()

    def _process_ticket(self, ticket_file: Path) -> None:
        """Claim, forward, and archive a single ticket file."""

        LOGGER.info("Discovered ticket file: %s", ticket_file)
        self.file_store.ensure_directories()
        claimed = self.file_store.claim(ticket_file)
        if claimed is None:
            return
        self.watcher.forget(ticket_file)

        result = self.forwarder.forward_file(claimed)
        self.retry_count += result.retry_count
        self.ticket_logger.log_processing_result(
            ticket_id=result.ticket_id,
            filename=result.filename,
            start_time=result.start_time,
            end_time=result.end_time,
            success=result.success,
            api_status_code=result.api_status_code,
            api_message=result.api_message,
            error_message=result.error_message,
            ticket_content=result.ticket_content,
            request_id=result.request_id,
            retry_count=result.retry_count,
        )

        if result.success:
            self.file_store.move_processed(claimed)
            self.success_count += 1
            return

        if not result.should_retry:
            self.file_store.move_failed(claimed)
            self.failure_count += 1
            return

        cycles = self.file_store.increment_cycle(claimed.name, result.error_message)
        if cycles >= self.config.api.max_delivery_cycles:
            LOGGER.error(
                "Delivery cycle limit reached for %s after %s cycles",
                claimed.name,
                cycles,
            )
            self.file_store.move_failed(claimed)
            self.failure_count += 1
            return

        self.file_store.return_to_watch(claimed)
        self.failure_count += 1

    def _handle_shutdown_signal(self, signum: int, _frame: object) -> None:
        """Handle process signals by requesting a graceful shutdown."""

        LOGGER.info("Received signal %s; shutting down", signum)
        self.stop()


def run_forever(config: Config) -> None:
    """Create and run a TicketRelayProcessor."""

    processor = TicketRelayProcessor(config)
    processor.install_signal_handlers()
    processor.run()
