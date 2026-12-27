"""HTTP client for OpenCode Go chat completions (new code for intake-pilot).

Design notes:
- ``POST /chat/completions`` with bearer auth and a caller-supplied
  ``x-opencode-session`` header (stable across the first call and the repair
  call for one document).
- Retries 429, 5xx and timeouts: 3 attempts total, exponential backoff + jitter.
- Reports ``usage.opencode.allowance`` (never dollars); ``None`` when absent.
- The API key never appears in error messages; response snippets are redacted.
- No automatic model fallback: a failing model raises a clear error.
"""

from __future__ import annotations

import random
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from intake.config import DEFAULT_CHAT_URL, DEFAULT_USAGE_URL

USER_AGENT = "gb-intake-pilot/0.1"
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BACKOFF_BASE_S = 0.5
BACKOFF_CAP_S = 8.0
SNIPPET_CHARS = 300

_BEARER_RE = re.compile(r"(?i)bearer\s+\S+")


class LLMError(RuntimeError):
    """Base class for OpenCode Go client errors (messages are key-redacted)."""


class MissingApiKeyError(LLMError):
    """Raised when a network call is attempted without ``OPENCODE_API_KEY``."""


class LLMRequestError(LLMError):
    """A chat or usage request failed (after retries where applicable)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        attempts: int = 1,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.attempts = attempts


@dataclass(frozen=True)
class ChatResult:
    """Parsed chat completion plus locally measured usage and latency."""

    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    allowance: float | None
    latency_ms: int
    attempts: int
    finish_reason: str | None = None
    session_id: str = ""


def _as_int(value: Any) -> int:
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    try:
        return int(str(value))
    except ValueError:
        return 0


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def extract_allowance(usage: Mapping[str, Any] | None) -> float | None:
    """Return ``usage.opencode.allowance`` when present, else ``None``.

    ``usage.cost`` is deliberately ignored: OpenCode Go reports ``cost`` as 0
    and exposes subscription consumption through ``opencode.allowance``.
    """
    if not isinstance(usage, Mapping):
        return None
    opencode = usage.get("opencode")
    if isinstance(opencode, Mapping):
        return _as_float(opencode.get("allowance"))
    return None


class OpenCodeGoClient:
    """Small OpenCode Go client: chat completions and usage meters."""

    def __init__(
        self,
        *,
        api_key: str | None,
        chat_url: str = DEFAULT_CHAT_URL,
        usage_url: str = DEFAULT_USAGE_URL,
        timeout_s: float = 60.0,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        backoff_base_s: float = DEFAULT_BACKOFF_BASE_S,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self._api_key = (api_key or "").strip()
        self._chat_url = chat_url
        self._usage_url = usage_url
        self._timeout_s = timeout_s
        self._max_attempts = max(1, max_attempts)
        self._backoff_base_s = backoff_base_s
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._http = httpx.Client(timeout=httpx.Timeout(timeout_s), transport=transport)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> OpenCodeGoClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -- internals ---------------------------------------------------------
    def _require_key(self) -> None:
        if not self._api_key:
            raise MissingApiKeyError(
                "OPENCODE_API_KEY is not set; set it in the environment or .env"
            )

    def _redact(self, text: str) -> str:
        if self._api_key:
            text = text.replace(self._api_key, "[redacted]")
        return _BEARER_RE.sub("Bearer [redacted]", text)

    def _headers(self, *, session_id: str | None = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        }
        if session_id is not None:
            headers["x-opencode-session"] = session_id
        return headers

    def _backoff_s(self, attempt: int) -> float:
        base = min(BACKOFF_CAP_S, self._backoff_base_s * (2 ** (attempt - 1)))
        jitter = self._rng.uniform(0.0, self._backoff_base_s / 2)
        return base + jitter

    def _request_with_retry(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        json_body: dict[str, Any] | None = None,
    ) -> tuple[httpx.Response, int]:
        last_error: LLMRequestError | None = None
        for attempt in range(1, self._max_attempts + 1):
            try:
                response = self._http.request(method, url, headers=dict(headers), json=json_body)
            except httpx.TimeoutException:
                last_error = LLMRequestError(
                    f"request to {url} timed out after {self._timeout_s:g}s "
                    f"(attempt {attempt}/{self._max_attempts})",
                    attempts=attempt,
                )
            except httpx.HTTPError as exc:
                raise LLMRequestError(
                    f"transport error calling {url}: {type(exc).__name__}: "
                    f"{self._redact(str(exc))}",
                    attempts=attempt,
                ) from None
            else:
                status = response.status_code
                snippet = self._redact(response.text[:SNIPPET_CHARS])
                if status == 429 or 500 <= status < 600:
                    last_error = LLMRequestError(
                        f"HTTP {status} from {url} (attempt {attempt}/{self._max_attempts}): "
                        f"{snippet}",
                        status_code=status,
                        attempts=attempt,
                    )
                elif status >= 400:
                    raise LLMRequestError(
                        f"HTTP {status} from {url}: {snippet}",
                        status_code=status,
                        attempts=attempt,
                    )
                else:
                    return response, attempt
            if attempt < self._max_attempts:
                self._sleep(self._backoff_s(attempt))
        assert last_error is not None
        raise last_error

    # -- public API --------------------------------------------------------
    def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        model: str,
        max_tokens: int,
        temperature: float = 0.0,
        session_id: str,
    ) -> ChatResult:
        """Send one chat completion (with retries) and return parsed usage."""
        self._require_key()
        sid = (session_id or "").strip()
        if not sid:
            raise ValueError("session_id is required (sent as x-opencode-session)")
        payload: dict[str, Any] = {
            "model": model,
            "messages": [dict(message) for message in messages],
            "max_tokens": int(max_tokens),
            "temperature": temperature,
        }
        started = time.perf_counter()
        response, attempts = self._request_with_retry(
            "POST",
            self._chat_url,
            headers=self._headers(session_id=sid),
            json_body=payload,
        )
        latency_ms = int(round((time.perf_counter() - started) * 1000))
        try:
            data = response.json()
        except ValueError:
            raise LLMRequestError(
                f"chat response from {self._chat_url} is not JSON: "
                f"{self._redact(response.text[:SNIPPET_CHARS])}",
                status_code=response.status_code,
                attempts=attempts,
            ) from None
        return self._parse_chat(
            data,
            model=model,
            session_id=sid,
            latency_ms=latency_ms,
            attempts=attempts,
        )

    def usage(self) -> dict[str, Any]:
        """GET the provider usage meters (same auth and retry policy as chat)."""
        self._require_key()
        response, attempts = self._request_with_retry(
            "GET", self._usage_url, headers=self._headers()
        )
        try:
            data = response.json()
        except ValueError:
            raise LLMRequestError(
                f"usage response from {self._usage_url} is not JSON: "
                f"{self._redact(response.text[:SNIPPET_CHARS])}",
                status_code=response.status_code,
                attempts=attempts,
            ) from None
        if not isinstance(data, dict):
            raise LLMRequestError(
                "unexpected usage response shape (expected a JSON object)",
                status_code=response.status_code,
                attempts=attempts,
            )
        return data

    @staticmethod
    def _parse_chat(
        data: Any,
        *,
        model: str,
        session_id: str,
        latency_ms: int,
        attempts: int,
    ) -> ChatResult:
        choices = data.get("choices") if isinstance(data, Mapping) else None
        first = choices[0] if isinstance(choices, list) and choices else None
        message = first.get("message") if isinstance(first, Mapping) else None
        content = message.get("content") if isinstance(message, Mapping) else None
        if not isinstance(content, str):
            raise LLMRequestError(
                "unexpected chat response shape: missing choices[0].message.content",
                attempts=attempts,
            )
        usage = data.get("usage")
        usage_map: Mapping[str, Any] = usage if isinstance(usage, Mapping) else {}
        prompt_tokens = _as_int(usage_map.get("prompt_tokens"))
        completion_tokens = _as_int(usage_map.get("completion_tokens"))
        total_raw = usage_map.get("total_tokens")
        total_tokens = (
            _as_int(total_raw) if total_raw is not None else prompt_tokens + completion_tokens
        )
        finish_reason = first.get("finish_reason") if isinstance(first, Mapping) else None
        return ChatResult(
            content=content,
            model=str(data.get("model") or model),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            allowance=extract_allowance(usage_map),
            latency_ms=latency_ms,
            attempts=attempts,
            finish_reason=str(finish_reason) if finish_reason is not None else None,
            session_id=session_id,
        )
