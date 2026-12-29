"""Naive baseline: one prompt, permissive parse, no validators, no repair.

"Accepted" (``auto_approved``) iff the JSON parsed and every required field
for the detected type is non-null; otherwise ``needs_review`` (SPEC §6.6).
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from pathlib import Path
from typing import Any

from intake import paths
from intake.extract.extractor import LLMRunner, parse_llm_json
from intake.extract.schemas import DOC_MODELS, REQUIRED_ITEM_FIELDS, REQUIRED_SCALARS

BASELINE_PROMPT_PATH = paths.PROMPTS_DIR / "baseline.v2.md"


def load_baseline_prompt(path: Path | None = None) -> tuple[str, str, str]:
    """Return ``(version, sha256, template)``."""
    prompt_path = path or BASELINE_PROMPT_PATH
    raw = prompt_path.read_bytes()
    match = re.search(r"\.v(\d+)\.md$", prompt_path.name)
    version = f"v{match.group(1)}" if match else prompt_path.stem
    return version, hashlib.sha256(raw).hexdigest(), raw.decode("utf-8")


def _basic_assess(raw: dict[str, Any] | None, parse_error: str | None) -> tuple[str, list[str]]:
    """Baseline verdict from parse completeness only (no semantic validators)."""
    if parse_error is not None or not isinstance(raw, dict):
        return "needs_review", ["json_invalid"]
    doc_type = raw.get("doc_type")
    if not isinstance(doc_type, str) or doc_type not in DOC_MODELS:
        return "needs_review", ["unknown_doc_type"]
    fields = raw.get("fields")
    line_items = raw.get("line_items")
    reasons: list[str] = []
    if not isinstance(fields, dict):
        reasons.append("schema_invalid")
        fields = {}
    if line_items is None or not isinstance(line_items, list):
        reasons.append("schema_invalid")
        line_items = []
    for name in REQUIRED_SCALARS[doc_type]:
        if fields.get(name) is None:
            reasons.append("missing_field")
            break
    if not line_items:
        reasons.append("schema_invalid")
    else:
        for item in line_items:
            if not isinstance(item, dict) or any(
                item.get(name) is None for name in REQUIRED_ITEM_FIELDS[doc_type]
            ):
                reasons.append("missing_field")
                break
    if reasons:
        return "needs_review", sorted(set(reasons))
    return "auto_approved", []


def baseline_extract(
    runner: LLMRunner,
    *,
    doc_id: str,
    ocr_text: str,
    model: str,
    max_tokens: int,
    temperature: float = 0.0,
    prompt_path: Path | None = None,
) -> dict[str, Any]:
    """One naive call; returns a row-shaped dict (prediction + trace)."""
    version, sha, template = load_baseline_prompt(prompt_path)
    started = time.perf_counter()
    messages = [
        {"role": "system", "content": "You are a helpful assistant. Return JSON only."},
        {"role": "user", "content": template.replace("{{document_text}}", ocr_text.strip())},
    ]
    session = str(uuid.uuid4())
    result = runner.chat(
        messages,
        model=model,
        max_tokens=max_tokens,
        temperature=temperature,
        session_id=session,
    )
    latency_ms = int(round((time.perf_counter() - started) * 1000))
    raw, parse_error = parse_llm_json(result.content)
    verdict, reasons = _basic_assess(raw, parse_error)

    doc_type: Any = None
    fields: dict[str, Any] = {}
    line_items: list[Any] = []
    if isinstance(raw, dict):
        doc_type = raw.get("doc_type")
        if isinstance(raw.get("fields"), dict):
            fields = raw["fields"]
        if isinstance(raw.get("line_items"), list):
            line_items = raw["line_items"]
    trace = {
        "trace_id": uuid.uuid4().hex,
        "doc_id": doc_id,
        "prompt_version": version,
        "prompt_sha256": sha,
        "model": model,
        "repair_used": False,
        "llm_calls": 1,
        "prompt_tokens": result.prompt_tokens,
        "completion_tokens": result.completion_tokens,
        "total_tokens": result.total_tokens,
        "allowance": result.allowance,
        "latency_ms": latency_ms,
        "validation_errors_initial": reasons,
        "validation_errors_final": reasons,
        "verdict": verdict,
    }
    return {
        "prediction": {
            "doc_type": doc_type,
            "fields": fields,
            "line_items": line_items,
            "verdict": verdict,
            "review_reasons": reasons,
        },
        "trace": trace,
    }
