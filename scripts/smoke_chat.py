#!/usr/bin/env python3
"""One real OpenCode Go smoke request: chat completion + usage meters.

Prints one compact JSON object to stdout and exits non-zero on failure.
The API key is read from OPENCODE_API_KEY (environment or .env) and is never
printed: client errors are key-redacted.
"""

from __future__ import annotations

import json
import sys
import uuid
from typing import Any

from intake.config import Settings
from intake.llm.client import LLMError, OpenCodeGoClient


def main() -> int:
    settings = Settings()
    client = OpenCodeGoClient(
        api_key=settings.api_key,
        chat_url=settings.intake_chat_url,
        usage_url=settings.intake_usage_url,
        timeout_s=settings.intake_request_timeout_s,
    )
    try:
        with client:
            result = client.chat(
                [
                    {"role": "system", "content": "You are a terse assistant."},
                    {"role": "user", "content": "Reply with the single word: ok"},
                ],
                model=settings.intake_model,
                max_tokens=16,
                temperature=0.0,
                session_id=str(uuid.uuid4()),
            )
            usage_meters: Any = None
            usage_error: str | None = None
            try:
                usage_meters = client.usage()
            except LLMError as exc:
                usage_error = str(exc)
    except LLMError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1

    out: dict[str, Any] = {
        "ok": True,
        "model": settings.intake_model,
        "reply": result.content.strip(),
        "prompt_tokens": result.prompt_tokens,
        "completion_tokens": result.completion_tokens,
        "total_tokens": result.total_tokens,
        "allowance": result.allowance,
        "latency_ms": result.latency_ms,
        "attempts": result.attempts,
        "usage_meters": usage_meters,
    }
    if usage_error is not None:
        out["usage_error"] = usage_error
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
