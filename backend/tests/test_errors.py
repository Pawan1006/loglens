"""Tests for the uniform error format."""

import pytest
from fastapi.testclient import TestClient

from app.core.errors import NotFoundError
from app.main import create_app


@pytest.fixture
def error_client() -> TestClient:
    """A client for a fresh app that has a few extra routes made just for these tests."""
    application = create_app()

    @application.get("/_test/not-found")
    def not_found() -> None:
        # An error we raise on purpose
        raise NotFoundError("Upload 42 was not found.", details={"upload_id": 42})

    @application.get("/_test/crash")
    def crash() -> None:
        # A bug: an error nobody planned for
        raise RuntimeError("secret internal detail")

    @application.get("/_test/items/{item_id}")
    def get_item(item_id: int) -> dict[str, int]:
        # item_id must be a number, so "abc" will fail validation
        return {"item_id": item_id}

    # raise_server_exceptions=False lets us see the 500 response
    # instead of the test crashing with the exception.
    return TestClient(application, raise_server_exceptions=False)


def test_our_own_error_uses_uniform_format(error_client: TestClient) -> None:
    response = error_client.get("/_test/not-found")

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert error["message"] == "Upload 42 was not found."
    assert error["details"] == {"upload_id": 42}
    assert error["request_id"] == response.headers["X-Request-ID"]


def test_unknown_url_uses_uniform_format(error_client: TestClient) -> None:
    response = error_client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_wrong_method_uses_uniform_format(error_client: TestClient) -> None:
    response = error_client.post("/api/v1/health")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_invalid_input_lists_the_problems(error_client: TestClient) -> None:
    response = error_client.get("/_test/items/abc")

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "item_id" in error["details"]["problems"][0]["location"]


def test_unexpected_error_hides_internal_details(error_client: TestClient) -> None:
    response = error_client.get("/_test/crash")

    assert response.status_code == 500
    assert "secret internal detail" not in response.text
    error = response.json()["error"]
    assert error["code"] == "INTERNAL_ERROR"
    assert error["request_id"] == response.headers["X-Request-ID"]
