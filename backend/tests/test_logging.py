"""Tests for logging setup."""

import logging
from collections.abc import Iterator

import pytest

from app.core.logging import setup_logging


@pytest.fixture
def restore_root_logger() -> Iterator[None]:
    """Put the root logger back as it was after the test."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


def test_setup_logging_sets_root_level(restore_root_logger: None) -> None:
    setup_logging("WARNING")

    assert logging.getLogger().level == logging.WARNING
