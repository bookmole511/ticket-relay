"""Configuration loading and safe updates for TicketRelayProcessor."""

from __future__ import annotations

import configparser
import logging
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

LOGGER = logging.getLogger(__name__)


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "config.ini"
_CONFIG_LOCK = threading.RLock()
_ACTIVE_CONFIG: Optional["Config"] = None


@dataclass(frozen=True)
class WatchConfig:
    """Settings for the ticket directory watcher."""

    directory: Path
    poll_interval: float
    file_pattern: str
    min_stable_seconds: float


@dataclass(frozen=True)
class ApiConfig:
    """Settings for API health checks and ticket forwarding."""

    target_url: str
    health_check_url: str
    timeout: float
    max_retries: int
    max_delivery_cycles: int
    api_key: str


@dataclass(frozen=True)
class LoggingConfig:
    """Settings for application and ticket processing history logs."""

    log_dir: Path
    log_level: str
    log_response_body: bool
    log_max_bytes: int
    log_backup_count: int


class Config:
    """Load and expose application configuration from an INI file."""

    REQUIRED_KEYS = {
        "watch": ("directory", "poll_interval"),
        "api": ("target_url", "health_check_url", "timeout", "max_retries", "api_key"),
    }
    OPTIONAL_KEYS = {
        "watch": ("file_pattern", "min_stable_seconds"),
        "api": ("max_delivery_cycles",),
        "logging": (
            "log_dir",
            "log_level",
            "log_response_body",
            "log_max_bytes",
            "log_backup_count",
        ),
    }

    def __init__(self, path: Union[Path, str] = DEFAULT_CONFIG_PATH) -> None:
        """Create a Config instance bound to an INI file path."""

        self.path = Path(path).resolve()
        self.parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
        self.watch: WatchConfig
        self.api: ApiConfig
        self.logging: LoggingConfig
        self.reload()

    def reload(self) -> None:
        """Reload configuration from disk and validate required values."""

        with _CONFIG_LOCK:
            if not self.path.exists():
                raise FileNotFoundError(f"Configuration file not found: {self.path}")

            parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
            read_files = parser.read(self.path)
            if not read_files:
                raise RuntimeError(f"Unable to read configuration file: {self.path}")

            self._validate(parser)
            self.parser = parser
            self.watch = WatchConfig(
                directory=self._resolve_directory(parser.get("watch", "directory")),
                poll_interval=parser.getfloat("watch", "poll_interval"),
                file_pattern=parser.get("watch", "file_pattern", fallback="*.json").strip()
                or "*.json",
                min_stable_seconds=parser.getfloat(
                    "watch", "min_stable_seconds", fallback=0.5
                ),
            )
            self.api = ApiConfig(
                target_url=parser.get("api", "target_url").strip(),
                health_check_url=parser.get("api", "health_check_url").strip(),
                timeout=parser.getfloat("api", "timeout"),
                max_retries=parser.getint("api", "max_retries"),
                max_delivery_cycles=parser.getint(
                    "api", "max_delivery_cycles", fallback=20
                ),
                api_key=parser.get("api", "api_key").strip(),
            )
            log_dir = "./logs"
            log_level = "INFO"
            log_response_body = False
            log_max_bytes = 1_048_576
            log_backup_count = 5
            if parser.has_section("logging"):
                log_dir = parser.get("logging", "log_dir", fallback=log_dir)
                log_level = parser.get("logging", "log_level", fallback=log_level)
                log_response_body = parser.getboolean(
                    "logging", "log_response_body", fallback=False
                )
                log_max_bytes = parser.getint(
                    "logging", "log_max_bytes", fallback=log_max_bytes
                )
                log_backup_count = parser.getint(
                    "logging", "log_backup_count", fallback=log_backup_count
                )
            self.logging = LoggingConfig(
                log_dir=self._resolve_directory(log_dir),
                log_level=log_level.strip(),
                log_response_body=log_response_body,
                log_max_bytes=log_max_bytes,
                log_backup_count=log_backup_count,
            )
            self._validate_values()
            LOGGER.debug("Configuration loaded from %s", self.path)

    def _resolve_directory(self, configured_path: str) -> Path:
        """Resolve watch directory relative to the config file location."""

        path = Path(configured_path.strip()).expanduser()
        if not path.is_absolute():
            path = self.path.parent / path
        return path.resolve()

    def _validate(self, parser: configparser.ConfigParser) -> None:
        """Validate that the INI file contains all required sections and keys."""

        for section, keys in self.REQUIRED_KEYS.items():
            if not parser.has_section(section):
                raise ValueError(f"Missing required config section: [{section}]")
            for key in keys:
                if not parser.has_option(section, key):
                    raise ValueError(f"Missing required config key: [{section}] {key}")

    def _validate_values(self) -> None:
        """Validate parsed configuration values."""

        if self.watch.poll_interval <= 0:
            raise ValueError("[watch] poll_interval must be greater than zero")
        if self.watch.min_stable_seconds < 0:
            raise ValueError("[watch] min_stable_seconds must be zero or greater")
        if not self.watch.file_pattern:
            raise ValueError("[watch] file_pattern cannot be empty")
        if self.api.timeout <= 0:
            raise ValueError("[api] timeout must be greater than zero")
        if self.api.max_retries < 0:
            raise ValueError("[api] max_retries must be zero or greater")
        if self.api.max_delivery_cycles < 1:
            raise ValueError("[api] max_delivery_cycles must be at least 1")
        if not self.api.target_url:
            raise ValueError("[api] target_url cannot be empty")
        if not self.api.health_check_url:
            raise ValueError("[api] health_check_url cannot be empty")
        if not self.api.api_key:
            raise ValueError("[api] api_key cannot be empty")
        if not self.logging.log_level:
            raise ValueError("[logging] log_level cannot be empty")
        if self.logging.log_max_bytes < 1:
            raise ValueError("[logging] log_max_bytes must be greater than zero")
        if self.logging.log_backup_count < 0:
            raise ValueError("[logging] log_backup_count must be zero or greater")


def get_config(path: Union[Path, str] = DEFAULT_CONFIG_PATH) -> Config:
    """Return the active configuration, creating or reloading it when needed."""

    global _ACTIVE_CONFIG
    requested_path = Path(path).resolve()
    with _CONFIG_LOCK:
        if _ACTIVE_CONFIG is None or _ACTIVE_CONFIG.path != requested_path:
            _ACTIVE_CONFIG = Config(requested_path)
        return _ACTIVE_CONFIG


def set_config(section: str, key: str, value: str) -> Config:
    """Safely update config.ini and reload the active configuration.

    The update is written to a temporary file and atomically replaced to avoid
    leaving a partially written configuration behind if the process is stopped.

    A running TicketRelayProcessor copies collaborator settings at startup.
    Restart the processor after changing config.ini or calling this helper.
    """

    global _ACTIVE_CONFIG
    with _CONFIG_LOCK:
        config = get_config()
        parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
        parser.read(config.path)

        allowed_keys = (
            Config.REQUIRED_KEYS.get(section, ())
            + Config.OPTIONAL_KEYS.get(section, ())
        )
        if key not in allowed_keys:
            raise ValueError(f"Unknown config key: [{section}] {key}")
        if not parser.has_section(section):
            parser.add_section(section)

        parser.set(section, key, value)

        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=config.path.parent,
            delete=False,
        ) as temp_file:
            parser.write(temp_file)
            temp_path = Path(temp_file.name)

        temp_path.replace(config.path)
        config.reload()
        _ACTIVE_CONFIG = config
        LOGGER.info("Updated configuration value [%s] %s", section, key)
        return config
