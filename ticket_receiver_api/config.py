"""Application configuration for TicketReceiverAPI."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven application settings."""

    host: str = Field(default="127.0.0.1", description="Server bind host.")
    port: int = Field(default=8000, ge=1, le=65535, description="Server bind port.")
    api_key: str = Field(default="", description="Shared secret for POST /tickets.")
    auth_disabled: bool = Field(
        default=False,
        description="Disable API key checks for local development only.",
    )
    log_level: str = Field(default="INFO", description="Python logging level.")
    log_file: Path = Field(
        default=Path("ticket_receiver_api.log"),
        description="Log file path.",
    )
    log_max_bytes: int = Field(default=1_048_576, ge=1, description="Log rotation size.")
    log_backup_count: int = Field(default=5, ge=0, description="Rotated log files to keep.")
    cors_origins: str = Field(
        default="",
        description="Comma-separated allowed CORS origins. Empty means no browser origins.",
    )
    idempotency_db: Path = Field(
        default=Path("./data/ticket_idempotency.sqlite"),
        description="SQLite path for processed ticket ids.",
    )
    reload: bool = Field(default=False, description="Enable Uvicorn reload for local development.")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="TICKET_RECEIVER_",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        """Normalize and validate the configured log level."""

        normalized = value.upper()
        allowed = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"}
        if normalized not in allowed:
            raise ValueError(f"log_level must be one of: {', '.join(sorted(allowed))}")
        return normalized

    @model_validator(mode="after")
    def validate_auth(self) -> "Settings":
        """Require an API key unless authentication is explicitly disabled."""

        if not self.auth_disabled and not self.api_key.strip():
            raise ValueError(
                "TICKET_RECEIVER_API_KEY is required unless TICKET_RECEIVER_AUTH_DISABLED=true"
            )
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        """Return configured CORS origins as a list."""

        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def cors_allow_credentials(self) -> bool:
        """Return whether credentialed CORS requests are safe for the origin policy."""

        return bool(self.cors_origin_list) and "*" not in self.cors_origin_list

    def resolve_path(self, path: Path) -> Path:
        """Resolve a configured path relative to the receiver service directory."""

        if path.is_absolute():
            return path
        return (Path(__file__).resolve().parent / path).resolve()


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""

    return Settings()
