#!/usr/bin/env python3
"""Vision spike (M2, 2 h timebox): 5 scan/noisy eval docs as images on OpenCode Go.

Compares a single-call (+1 repair) image-input extraction with the OCR text
pipeline on the same 5 documents. Results are printed as JSON and written to
data/spike_vision_results.json (gitignored); the summary lives in
docs/spikes/vision.md.

Usage:
    OPENCODE_API_KEY=... uv run python scripts/spike_vision.py [--model MODEL] [--docs 5]
"""

from __future__ import annotations

import argparse
import base64
import json
import statistics
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from intake import paths
from intake.config import Settings
from intake.extract.extractor import (
    LLMRunner,
    SpendGuard,
    build_repair_prompt,
    extract_document,
    load_prompt,
    parse_llm_json,
    render_prompt,
)
from intake.extract.validators import ValidationOutcome, validate_extraction
from intake.llm.cache import ChatCache
from intake.llm.client import LLMError, OpenCodeGoClient
from intake.ocr.engine import ocr_cached

OUT_PATH = paths.DATA_DIR / "spike_vision_results.json"


def _select_docs(n_docs: int) -> list[dict[str, Any]]:
    manifest = json.loads(paths.MANIFEST_PATH.read_text(encoding="utf-8"))
    eval_docs = [
        doc
        for doc in manifest["docs"]
        if doc["split"] == "eval"
        and doc["tier"] in ("scan", "noisy")
        and not doc["flags"]["injection"]
        and not doc["flags"]["expect_review"]
    ]
    scan = [doc for doc in eval_docs if doc["tier"] == "scan"][: max(1, n_docs // 2)]
    noisy = [doc for doc in eval_docs if doc["tier"] == "noisy"]
    selected = scan + noisy
    return selected[:n_docs]


def _field_compare(expected: dict[str, Any], fields: dict[str, Any], items: list[dict]) -> dict[str, Any]:
    scalar_keys = [key for key in expected if key != "line_items"]
    scalar_ok = sum(1 for key in scalar_keys if fields.get(key) == expected[key])
    items_ok = items == expected["line_items"]
    critical = expected.get("_critical", [])
    critical_ok = all(fields.get(key) == expected[key] for key in critical)
    return {
        "scalar_correct": scalar_ok,
        "scalar_total": len(scalar_keys),
        "line_items_exact": items_ok,
        "critical_ok": critical_ok,
    }


def _vision_extract(
    client: OpenCodeGoClient,
    settings: Settings,
    *,
    prompt_template: str,
    image_bytes: bytes,
    model: str,
    max_tokens: int,
    session_id: str,
) -> dict[str, Any]:
    prompt_text = prompt_template.replace(
        "{{document_text}}",
        "[The document page is attached as an image. Read it and extract the JSON.]",
    )
    image_b64 = base64.b64encode(image_bytes).decode("ascii")
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": "You are a precise data-extraction engine. Output only one JSON object and no other text.",
        },
        {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt_text},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
            ],
        },
    ]
    started = time.perf_counter()
    tokens = 0
    allowance_parts: list[float] = []
    calls = 0
    try:
        first = client.chat(messages, model=model, max_tokens=max_tokens, temperature=0.0, session_id=session_id)
        calls += 1
        tokens += first.total_tokens
        if first.allowance is not None:
            allowance_parts.append(first.allowance)
        raw, err = parse_llm_json(first.content)
        outcome: ValidationOutcome = validate_extraction(raw, parse_error=err)
        initial = outcome.reasons
        final = outcome
        repair_used = False
        if not outcome.ok:
            repair_used = True
            repair_messages = [
                *messages,
                {"role": "assistant", "content": first.content},
                {"role": "user", "content": build_repair_prompt(outcome)},
            ]
            second = client.chat(
                repair_messages, model=model, max_tokens=max_tokens, temperature=0.0, session_id=session_id
            )
            calls += 1
            tokens += second.total_tokens
            if second.allowance is not None:
                allowance_parts.append(second.allowance)
            raw2, err2 = parse_llm_json(second.content)
            final = validate_extraction(raw2, parse_error=err2)
    except LLMError as exc:
        return {"error": str(exc), "calls": calls, "tokens": tokens}
    latency_ms = int(round((time.perf_counter() - started) * 1000))
    fields, items = {}, []
    if final.model is not None:
        data = final.model.model_dump(mode="json")
        items = data.pop("line_items", [])
        fields = data
    return {
        "doc_type": final.doc_type,
        "fields": fields,
        "line_items": items,
        "verdict": "auto_approved" if final.ok else "needs_review",
        "review_reasons": final.reasons,
        "initial_reasons": initial,
        "repair_used": repair_used,
        "calls": calls,
        "tokens": tokens,
        "allowance": round(sum(allowance_parts), 10) if allowance_parts else None,
        "latency_ms": latency_ms,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="deepseek-v4.1-flash")
    parser.add_argument("--docs", type=int, default=5)
    args = parser.parse_args()

    settings = Settings()
    if not settings.api_key:
        print("OPENCODE_API_KEY is not set", file=sys.stderr)
        return 1
    docs = _select_docs(args.docs)
    prompt = load_prompt()
    rows = {
        row["id"]: row
        for line in paths.GOLDEN_DEV_PATH.read_text(encoding="utf-8").splitlines()
        for row in [json.loads(line)]
    }

    client = OpenCodeGoClient(
        api_key=settings.api_key,
        chat_url=settings.intake_chat_url,
        usage_url=settings.intake_usage_url,
        timeout_s=settings.intake_request_timeout_s,
    )
    guard = SpendGuard(max_calls=settings.intake_max_calls_per_run, max_allowance=settings.intake_max_allowance_per_run)
    runner = LLMRunner(client, guard, ChatCache(paths.CACHE_DIR), use_cache=True)
    results = []
    with client:
        for doc in docs:
            row = rows[doc["id"]]
            doc_path = paths.DATA_DIR / doc["file"]
            expected = dict(row["expected"])
            expected["_critical"] = row["critical_fields"]
            ocr = ocr_cached(doc["id"], doc_path, doc["tier"], doc["sha256"], paths.DATA_DIR / "ocr" / "eval")
            ocr_result = extract_document(
                runner,
                doc_id=doc["id"],
                ocr_text=ocr.text,
                ocr_engine=ocr.engine,
                ocr_conf=ocr.mean_conf,
                model=settings.intake_model,
                max_tokens=settings.intake_max_output_tokens,
            )
            vision = _vision_extract(
                client,
                settings,
                prompt_template=prompt.template,
                image_bytes=doc_path.read_bytes(),
                model=args.model,
                max_tokens=settings.intake_max_output_tokens,
                session_id=str(uuid.uuid4()),
            )
            entry: dict[str, Any] = {
                "id": doc["id"],
                "tier": doc["tier"],
                "doc_type": doc["doc_type"],
                "ocr_pipeline": {
                    "verdict": ocr_result.verdict,
                    "review_reasons": ocr_result.review_reasons,
                    "tokens": ocr_result.trace["total_tokens"],
                    "allowance": ocr_result.trace["allowance"],
                    "latency_ms": ocr_result.trace["latency_ms"],
                    "repair_used": ocr_result.trace["repair_used"],
                    **_field_compare(expected, ocr_result.fields, ocr_result.line_items),
                },
                "vision": {
                    "verdict": vision.get("verdict"),
                    "review_reasons": vision.get("review_reasons", []),
                    "initial_reasons": vision.get("initial_reasons", []),
                    "tokens": vision.get("tokens"),
                    "allowance": vision.get("allowance"),
                    "latency_ms": vision.get("latency_ms"),
                    "repair_used": vision.get("repair_used"),
                    "error": vision.get("error"),
                    **_field_compare(expected, vision.get("fields", {}), vision.get("line_items", [])),
                },
            }
            results.append(entry)
            print(
                f"{doc['id']} ({doc['tier']}) ocr={entry['ocr_pipeline']['verdict']} "
                f"vision={entry['vision']['verdict']} vision_err={entry['vision']['error']}",
                file=sys.stderr,
            )

    def _summary(key: str) -> dict[str, Any]:
        entries = [entry[key] for entry in results]
        return {
            "auto_approved": sum(1 for e in entries if e.get("verdict") == "auto_approved"),
            "critical_ok": sum(1 for e in entries if e.get("critical_ok")),
            "scalar_correct": sum(e.get("scalar_correct", 0) for e in entries),
            "scalar_total": sum(e.get("scalar_total", 0) for e in entries),
            "line_items_exact": sum(1 for e in entries if e.get("line_items_exact")),
            "errors": sum(1 for e in entries if e.get("error")),
            "tokens": sum(e.get("tokens") or 0 for e in entries),
            "allowance": round(sum(e.get("allowance") or 0 for e in entries), 8),
            "latency_ms_median": statistics.median([e["latency_ms"] for e in entries if e.get("latency_ms")]),
        }

    payload = {
        "model": args.model,
        "prompt_version": prompt.version,
        "docs": len(results),
        "vision_model_inputs": "image/png (base64 data URL)",
        "summary": {"ocr_pipeline": _summary("ocr_pipeline"), "vision": _summary("vision")},
        "results": results,
    }
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
