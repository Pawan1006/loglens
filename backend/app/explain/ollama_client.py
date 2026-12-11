"""A small client for a local Ollama server.

It uses only the standard library (urllib), so LogLens needs no new package for it.
"""

import json
import urllib.error
import urllib.request
from typing import Any

DEFAULT_URL = "http://localhost:11434"
DEFAULT_MODEL = "llama3.2:3b"
# CPU only: a short explanation took tens of seconds in our measurement, so wait generously.
DEFAULT_TIMEOUT_SECONDS = 120.0
CONTEXT_TOKENS = 4096  # the window we measured; the prompt is capped to fit it


class LlmError(Exception):
    """The LLM could not be used: not reachable, too slow, or an unusable reply."""


def build_request(model: str, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
    """The body of the request. 'format' makes Ollama follow the JSON schema."""
    return {
        "model": model,
        "stream": False,
        "format": schema,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "options": {"temperature": 0, "num_ctx": CONTEXT_TOKENS},
    }


def parse_response(body: bytes) -> str:
    """The text of the model's answer, taken from Ollama's reply."""
    try:
        content = json.loads(body)["message"]["content"]
    except (ValueError, KeyError, TypeError) as error:
        raise LlmError("Ollama sent a reply in an unexpected format.") from error
    if not isinstance(content, str) or not content.strip():
        raise LlmError("Ollama sent an empty answer.")
    return content


class OllamaClient:
    def __init__(
        self,
        base_url: str = DEFAULT_URL,
        model: str = DEFAULT_MODEL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        # Only web addresses: urllib would also open file: and other schemes.
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("The Ollama address must start with http:// or https://.")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> str:
        payload = json.dumps(build_request(self.model, system, user, schema)).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read()
        except urllib.error.HTTPError as error:  # must come before URLError (its parent)
            raise LlmError(f"Ollama answered with HTTP {error.code}.") from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise LlmError("Ollama could not be reached, or took too long.") from error
        return parse_response(body)
