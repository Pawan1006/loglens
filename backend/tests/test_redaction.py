"""Tests for removing secrets and personal data."""

from datetime import UTC, datetime
from typing import Any

import pytest

from app.parsing.normalize import MAX_MESSAGE_CHARS, make_context, normalize_record
from app.parsing.records import NormalizedEntry, ParseProblem, RawRecord, make_problem
from app.parsing.redaction import is_secret_key, redact_text

CONTEXT = make_context("UTC", datetime(2026, 6, 15, tzinfo=UTC))

PRIVATE_KEY = (
    "-----BEGIN RSA PRIVATE KEY-----\n"
    "MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu\n"
    "-----END RSA PRIVATE KEY-----"
)


def entry_from(fields: dict[str, Any]) -> NormalizedEntry:
    """Normalize one record and check that it worked."""
    result = normalize_record(RawRecord(1, fields), CONTEXT)
    assert isinstance(result, NormalizedEntry), result
    return result


# --- Text that must be changed ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("contact alice@example.com now", "contact [EMAIL] now"),
        ("mail bob.smith+test@mail.example.co.uk failed", "mail [EMAIL] failed"),
        ("client 192.168.1.20 connected", "client [IP] connected"),
        ("to 10.0.0.5:8080 refused", "to [IP]:8080 refused"),
        ("from fe80::1 failed", "from [IP] failed"),
        ("peer 2001:db8::ff00:42:8329 reset", "peer [IP] reset"),
        ("login password=hunter2 ok", "login password=[SECRET] ok"),
        (
            'config {"db_password": "s3cret value"}',
            'config {"db_password": [SECRET]}',
        ),
        ("Authorization: Bearer abc123def456", "Authorization: [SECRET]"),
        ("header was Bearer abcdef123456 here", "header was Bearer [TOKEN] here"),
        (
            "token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abc_DEF-123 end",
            "token [TOKEN] end",
        ),
        ("key AKIAIOSFODNN7EXAMPLE used", "key [TOKEN] used"),
        ("push ghp_" + "a" * 36 + " failed", "push [TOKEN] failed"),
        (
            "connect postgres://admin:s3cret@db.internal:5432/app",
            "connect postgres://[CREDENTIALS]@db.internal:5432/app",
        ),
        ("paid with 4111 1111 1111 1111 today", "paid with [CARD] today"),
        (f"key dump {PRIVATE_KEY} end", "key dump [PRIVATE_KEY] end"),
        (
            "log: -----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEF",
            "log: [PRIVATE_KEY]",
        ),
        (
            "user bob@x.org from 10.1.2.3 token=abc",
            "user [EMAIL] from [IP] token=[SECRET]",
        ),
        ("GET /x?token=abc&page=2", "GET /x?token=[SECRET]&page=2"),
        ("PASSWORD: Winter2026!", "PASSWORD: [SECRET]"),
    ],
)
def test_sensitive_values_are_replaced(text: str, expected: str) -> None:
    assert redact_text(text) == expected


# --- Text that must NOT be changed ---


@pytest.mark.parametrize(
    "text",
    [
        "Request completed in 120ms",
        "connected at 12:00:00 to shard 3",  # a time is not an IPv6 address
        "epoch 1767268800000 received",  # starts with 1, so it is not a card
        "version 1.2.3 released",  # three parts are not an IPv4 address
        "token_count=5 limit=10",  # the name does not END with a secret word
        "order 4111 1111 1111 1112 declined",  # fails the Luhn checksum
        "ratio 999.300.1.1 invalid",  # octets above 255
        "the secret ingredient is basil",  # no colon or equals sign
        "Class::method failed",
        "mac aa:bb:cc:dd:ee:ff seen",  # six groups: not an IPv6 address
        "",
    ],
)
def test_harmless_text_is_untouched(text: str) -> None:
    assert redact_text(text) == text


def test_redacting_twice_gives_the_same_result() -> None:
    once = redact_text("user bob@x.org from 10.1.2.3 password=abc")

    assert redact_text(once) == once


@pytest.mark.parametrize(
    "key",
    ["password", "db_password", "x_api_key", "auth_token", "authorization", "client_secret"],
)
def test_secret_looking_field_names(key: str) -> None:
    assert is_secret_key(key)


@pytest.mark.parametrize("key", ["token_count", "status", "user_id", "tags"])
def test_normal_field_names(key: str) -> None:
    assert not is_secret_key(key)


# --- Redaction inside normalization ---


def test_message_is_redacted_when_normalized() -> None:
    entry = entry_from(
        {"timestamp": "2026-01-01T12:00:00Z", "message": "login failed for bob@x.org from 10.1.2.3"}
    )

    assert entry.message == "login failed for [EMAIL] from [IP]"


def test_extra_values_are_redacted() -> None:
    entry = entry_from(
        {
            "timestamp": "2026-01-01T12:00:00Z",
            "message": "m",
            "contact": "bob@x.org",
            "password": "hunter2",
            "attempts": 3,
            "auth": {"token": "abc"},
        }
    )

    assert entry.extra == {
        "contact": "[EMAIL]",
        "password": "[SECRET]",
        "attempts": 3,
        "auth_token": "[SECRET]",
    }


def test_a_secret_is_removed_before_the_message_is_cut() -> None:
    # Without redaction the secret would run past the 20,000 character limit and be cut in half.
    message = "x " * 9_990 + "password=hunter2secret"

    entry = entry_from({"timestamp": "2026-01-01T12:00:00Z", "message": message})

    assert "hunter" not in entry.message
    assert entry.message.endswith("password=[SECRET]")
    assert len(entry.message) < MAX_MESSAGE_CHARS
    assert entry.extra is None


def test_a_secret_is_removed_before_a_problem_sample_is_cut() -> None:
    # The secret starts at character 493, so cutting first would leave "hunter2" visible.
    text = "a " * 242 + "password=hunter2secret"

    problem = make_problem(1, "bad line", text)

    assert "hunter" not in problem.raw_sample
    assert len(problem.raw_sample) <= 500


def test_a_problem_sample_hides_secrets() -> None:
    record = RawRecord(2, {"timestamp": "oops", "password": "hunter2"})

    result = normalize_record(record, CONTEXT)

    assert isinstance(result, ParseProblem)
    assert "hunter2" not in result.raw_sample
    assert "[SECRET]" in result.raw_sample


def test_service_and_trace_id_are_deliberately_kept() -> None:
    # Hosts and request ids are needed to correlate events, so they are not redacted.
    entry = entry_from(
        {
            "timestamp": "2026-01-01T12:00:00Z",
            "service": "10.0.0.5",
            "trace_id": "4111111111111111",
            "message": "m",
        }
    )

    assert entry.service == "10.0.0.5"
    assert entry.trace_id == "4111111111111111"
