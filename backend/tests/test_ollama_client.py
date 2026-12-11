"""Tests for the Ollama client. A small local server stands in for Ollama."""

import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.explain.ollama_client import LlmError, OllamaClient, build_request, parse_response

SCHEMA = {"type": "object"}


@contextmanager
def run_server(
    status: int = 200, body: bytes = b"", delay: float = 0.0
) -> Iterator[tuple[str, list]]:
    """A local server that answers every POST in the same way. Yields its URL and what it saw."""
    seen: list = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            seen.append((self.path, json.loads(self.rfile.read(length))))
            time.sleep(delay)
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass  # the client gave up waiting (the slow-server test)

        def log_message(self, *args: object) -> None:
            pass  # keep the test output quiet

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", seen
    finally:
        server.shutdown()
        server.server_close()


def ollama_reply(content: str) -> bytes:
    return json.dumps({"message": {"role": "assistant", "content": content}}).encode()


def test_the_request_asks_for_a_schema_and_no_streaming() -> None:
    request = build_request("llama3.2:3b", "be brief", "facts here", SCHEMA)

    assert request["model"] == "llama3.2:3b"
    assert request["stream"] is False
    assert request["format"] == SCHEMA
    assert [message["role"] for message in request["messages"]] == ["system", "user"]
    assert request["options"]["temperature"] == 0
    assert request["options"]["num_ctx"] == 4096


def test_the_answer_text_is_taken_from_the_message() -> None:
    assert parse_response(ollama_reply('{"a": 1}')) == '{"a": 1}'


def test_an_unexpected_reply_format_is_an_error() -> None:
    with pytest.raises(LlmError, match="unexpected format"):
        parse_response(b'{"unexpected": 1}')
    with pytest.raises(LlmError, match="unexpected format"):
        parse_response(b"this is not json")


def test_an_empty_answer_is_an_error() -> None:
    with pytest.raises(LlmError, match="empty"):
        parse_response(ollama_reply("   "))


def test_an_address_with_another_scheme_is_refused() -> None:
    with pytest.raises(ValueError, match="http"):
        OllamaClient(base_url="file:///etc/passwd")


def test_the_client_talks_to_a_server() -> None:
    with run_server(body=ollama_reply('{"ok": true}')) as (url, seen):
        client = OllamaClient(base_url=url, model="test-model", timeout=5)

        answer = client.complete("system text", "user text", SCHEMA)

    assert answer == '{"ok": true}'
    path, body = seen[0]
    assert path == "/api/chat"
    assert body["model"] == "test-model"
    assert body["format"] == SCHEMA
    assert body["stream"] is False


def test_a_server_error_becomes_an_llm_error() -> None:
    with run_server(status=500, body=b"{}") as (url, _seen):
        client = OllamaClient(base_url=url, timeout=5)

        with pytest.raises(LlmError, match="HTTP 500"):
            client.complete("s", "u", SCHEMA)


def test_a_closed_port_becomes_an_llm_error() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]  # a free port that nothing listens on after this closes
    client = OllamaClient(base_url=f"http://127.0.0.1:{port}", timeout=5)

    with pytest.raises(LlmError, match="could not be reached"):
        client.complete("s", "u", SCHEMA)


def test_a_slow_server_becomes_an_llm_error() -> None:
    with run_server(body=ollama_reply("{}"), delay=1.0) as (url, _seen):
        client = OllamaClient(base_url=url, timeout=0.3)

        with pytest.raises(LlmError, match="too long"):
            client.complete("s", "u", SCHEMA)
