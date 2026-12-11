"""Tests for turning log messages into templates."""

import pytest

from app.logtemplates.extract import extract_template, template_hash


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "Connection timeout after 5000 ms (table=orders)",
            "Connection timeout after <NUM> ms (table=<VAL>)",
        ),
        (
            "Creating order 123456 for customer 4821",
            "Creating order <NUM> for customer <NUM>",
        ),
        (
            "Reserved 2 x SKU-1234 for order 654321",
            "Reserved <NUM> x SKU-<NUM> for order <NUM>",
        ),
        ("Deployment of version 2.4.1 started", "Deployment of version <NUM> started"),
        (
            "GET /api/products?category=shoes received",
            "GET /api/products?category=<VAL> received",
        ),
        ("Connected to 10.0.0.12 port 5432", "Connected to <IP> port <NUM>"),
        (
            "Request 123e4567-e89b-12d3-a456-426614174000 failed",
            "Request <UUID> failed",
        ),
        ("Segfault at 0x7ffd1234abcd", "Segfault at <HEX>"),
        ("Object deadbeefcafebabe created", "Object <HEX> created"),
        ("Session a1b2c3d4e5 expired", "Session <ID> expired"),
        ("Slow query took 850ms", "Slow query took <NUM>ms"),
        ("Using sha256 and utf8", "Using sha256 and utf8"),
        ("Heap usage is 85%", "Heap usage is <NUM>%"),
        ("  Service   started  ", "Service started"),
    ],
)
def test_variable_parts_are_masked(message: str, expected: str) -> None:
    assert extract_template(message) == expected


def test_messages_that_differ_only_in_variable_parts_share_a_template() -> None:
    first = extract_template("Connection timeout after 5000 ms (table=orders)")
    second = extract_template("Connection timeout after 5001 ms (table=products)")

    assert first == second


def test_messages_with_different_wording_get_different_templates() -> None:
    first = extract_template("Connection timeout after 5000 ms")
    second = extract_template("Connection refused after 5000 ms")

    assert first != second


@pytest.mark.parametrize(
    "message",
    [
        "Connection timeout after 5000 ms (table=orders)",
        "Connected to 10.0.0.12 port 5432",
        "Request 123e4567-e89b-12d3-a456-426614174000 failed",
        "Heap usage is 85%",
    ],
)
def test_extracting_twice_changes_nothing(message: str) -> None:
    once = extract_template(message)

    assert extract_template(once) == once


def test_an_empty_message_gives_an_empty_template() -> None:
    assert extract_template("") == ""


def test_the_hash_is_stable_and_has_64_characters() -> None:
    first = template_hash("Timeout after <NUM> ms")
    second = template_hash("Timeout after <NUM> ms")

    assert first == second
    assert len(first) == 64


def test_different_templates_have_different_hashes() -> None:
    assert template_hash("Timeout after <NUM> ms") != template_hash("Refused after <NUM> ms")


def test_very_long_messages_are_handled() -> None:
    """Shapes that can make a badly written pattern very slow. This only has to finish."""
    assert isinstance(extract_template("a.b" * 30000), str)
    assert isinstance(extract_template("x=" + "y" * 100000), str)
    assert isinstance(extract_template("a" * 100000), str)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Login failed, password=[SECRET]", "Login failed, password=[SECRET]"),
        ("Connection from [IP] port 22", "Connection from [IP] port <NUM>"),
        (
            "Mail sent to [EMAIL] with token=[TOKEN]",
            "Mail sent to [EMAIL] with token=[TOKEN]",
        ),
    ],
)
def test_redaction_placeholders_survive(message: str, expected: str) -> None:
    assert extract_template(message) == expected
