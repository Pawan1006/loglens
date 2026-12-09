"""Tests for application settings."""

import os

import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove any LOGLENS_* variables so tests do not depend on your machine."""
    for key in list(os.environ):
        if key.startswith("LOGLENS_"):
            monkeypatch.delenv(key)


def test_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.environment == "development"
    assert settings.log_level == "INFO"
    assert settings.max_upload_size_mb == 100
    assert settings.max_upload_size_bytes == 100 * 1024 * 1024


def test_upload_limit_can_be_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOGLENS_MAX_UPLOAD_SIZE_MB", "5")

    settings = Settings(_env_file=None)

    assert settings.max_upload_size_mb == 5
    assert settings.max_upload_size_bytes == 5 * 1024 * 1024


def test_upload_limit_must_be_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOGLENS_MAX_UPLOAD_SIZE_MB", "0")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_log_level_is_case_insensitive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOGLENS_LOG_LEVEL", "debug")

    assert Settings(_env_file=None).log_level == "DEBUG"


def test_invalid_log_level_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOGLENS_LOG_LEVEL", "LOUD")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_database_url_defaults_to_a_file_in_the_data_folder() -> None:
    settings = Settings(_env_file=None)

    assert settings.sqlalchemy_url.startswith("sqlite:///")
    assert settings.sqlalchemy_url.endswith("/data/loglens.db")


def test_database_url_can_be_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOGLENS_DATABASE_URL", "sqlite:///other.db")

    assert Settings(_env_file=None).sqlalchemy_url == "sqlite:///other.db"
