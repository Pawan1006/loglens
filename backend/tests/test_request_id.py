"""Tests for request IDs."""

from fastapi.testclient import TestClient


def test_response_has_request_id(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    # uuid4().hex is always 32 characters long
    assert len(response.headers["X-Request-ID"]) == 32


def test_each_request_gets_a_different_id(client: TestClient) -> None:
    first = client.get("/api/v1/health")
    second = client.get("/api/v1/health")

    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]
