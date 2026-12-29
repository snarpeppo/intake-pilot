"""Per-document trace helpers (docs/SPEC.md §5.4)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

TRACE_FIELDS: tuple[str, ...] = (
    "trace_id",
    "doc_id",
    "prompt_version",
    "prompt_sha256",
    "model",
    "ocr_engine",
    "ocr_conf",
    "repair_used",
    "llm_calls",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "allowance",
    "latency_ms",
    "validation_errors_initial",
    "validation_errors_final",
    "verdict",
    "locked_totals",
)

# Printable field order for contract outputs.
CONTRACT_FIELDS: tuple[str, ...] = ("doc_type", "fields", "line_items", "verdict", "review_reasons")


def ordered_trace(trace: dict[str, Any]) -> dict[str, Any]:
    return {key: trace.get(key) for key in TRACE_FIELDS}


def append_trace(path: Path, trace: dict[str, Any]) -> None:
    """Append one trace JSON line (data/traces.jsonl, gitignored)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(ordered_trace(trace), ensure_ascii=False) + "\n")
