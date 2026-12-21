"""Command-line entry point for TicketRelayProcessor."""

from __future__ import annotations

from config import get_config
from processor import run_forever
from utils import setup_logging


def main() -> None:
    """Start the TicketRelayProcessor application."""

    config = get_config()
    setup_logging(
        log_level=config.logging.log_level,
        log_max_bytes=config.logging.log_max_bytes,
        log_backup_count=config.logging.log_backup_count,
    )
    run_forever(config)


if __name__ == "__main__":
    main()
