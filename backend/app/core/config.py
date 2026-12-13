"""Application settings loaded from environment variables and an optional .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py lives at <project>/backend/app/core/config.py, so parents[3] is <project>.
PROJECT_ROOT = Path(__file__).resolve().parents[3]

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    """All runtime configuration for LogLens.

    Every field can be overridden with an environment variable named
    LOGLENS_<FIELD_NAME>, e.g. LOGLENS_MAX_UPLOAD_SIZE_MB=250.
    """

    model_config = SettingsConfigDict(
        env_prefix="LOGLENS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "LogLens API"
    environment: Literal["development", "test", "production"] = "development"
    log_level: LogLevel = "INFO"
    data_dir: Path = PROJECT_ROOT / "data"
    max_upload_size_mb: int = Field(default=100, gt=0, le=2048)

    # Start the background worker together with the server.
    # Set LOGLENS_RUN_WORKER=false to turn it off.
    run_worker: bool = True

    # Leave this empty to use a SQLite file inside data_dir (see sqlalchemy_url below).
    database_url: str | None = None

    # The local LLM (Ollama). It is used only when an explanation is requested with the LLM on.
    # The model name is a setting because the model can be swapped later (check its license).
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:3b"
    ollama_timeout_seconds: float = Field(default=120.0, gt=0, le=1800)

    # Visitor sessions: how long the browser keeps the session cookie, and whether the cookie
    # is marked "Secure" (only sent over HTTPS). Turn cookie_secure on when LogLens is served
    # over HTTPS: LOGLENS_COOKIE_SECURE=true
    session_days: int = Field(default=30, ge=1, le=365)
    cookie_secure: bool = False

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> object:
        """Allow 'debug' and 'DEBUG' alike."""
        return value.upper() if isinstance(value, str) else value

    @property
    def max_upload_size_bytes(self) -> int:
        """Upload limit in bytes, derived from max_upload_size_mb."""
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def sqlalchemy_url(self) -> str:
        """The database address: the configured URL, or a SQLite file in the data folder."""
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_dir / 'loglens.db').as_posix()}"


@lru_cache
def get_settings() -> Settings:
    """Return the shared Settings instance (created once, then cached)."""
    return Settings()
