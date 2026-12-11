"""Tests for the Ollama settings."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

OLLAMA_VARIABLES = [
    "LOGLENS_OLLAMA_URL",
    "LOGLENS_OLLAMA_MODEL",
    "LOGLENS_OLLAMA_TIMEOUT_SECONDS",
]


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test without Ollama variables, so a real environment cannot change results."""
    for name in OLLAMA_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def test_the_defaults_point_at_local_ollama_and_the_measured_model() -> None:
    settings = Settings(_env_file=None)

    assert settings.ollama_url == "http://localhost:11434"
    assert settings.ollama_model == "llama3.2:3b"
    assert settings.ollama_timeout_seconds == 120.0


def test_the_settings_can_be_overridden_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOGLENS_OLLAMA_MODEL", "another-model:1b")
    monkeypatch.setenv("LOGLENS_OLLAMA_TIMEOUT_SECONDS", "30")

    settings = Settings(_env_file=None)

    assert settings.ollama_model == "another-model:1b"
    assert settings.ollama_timeout_seconds == 30.0


def test_a_zero_timeout_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOGLENS_OLLAMA_TIMEOUT_SECONDS", "0")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)
