"""On-disk chat-response cache (gitignored under ``evals/results/cache/``).

The key is the sha256 of the canonical request (model, messages, max_tokens,
temperature), which covers prompt sha, OCR text sha, model and params.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from intake.llm.client import ChatResult


def request_key(
    *,
    model: str,
    messages: Sequence[Mapping[str, Any]],
    max_tokens: int,
    temperature: float,
) -> str:
    payload = json.dumps(
        {
            "model": model,
            "messages": [dict(message) for message in messages],
            "max_tokens": int(max_tokens),
            "temperature": temperature,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ChatCache:
    """One JSON file per cached ChatResult."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def path(self, key: str) -> Path:
        return self.directory / f"{key}.json"

    def get(self, key: str) -> ChatResult | None:
        path = self.path(key)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        try:
            allowance = data.get("allowance")
            return ChatResult(
                content=str(data["content"]),
                model=str(data["model"]),
                prompt_tokens=int(data["prompt_tokens"]),
                completion_tokens=int(data["completion_tokens"]),
                total_tokens=int(data["total_tokens"]),
                allowance=float(allowance) if allowance is not None else None,
                latency_ms=int(data.get("latency_ms", 0)),
                attempts=int(data.get("attempts", 1)),
                finish_reason=data.get("finish_reason"),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def put(self, key: str, result: ChatResult) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = {
            "content": result.content,
            "model": result.model,
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
            "total_tokens": result.total_tokens,
            "allowance": result.allowance,
            "latency_ms": result.latency_ms,
            "attempts": result.attempts,
            "finish_reason": result.finish_reason,
        }
        self.path(key).write_text(
            json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
