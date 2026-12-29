"""Generate the review UI data: ``web/data/samples.json`` + sample images.

- 6 precomputed samples from ``tune`` (scan/noisy only, 2 per doc type) with
  the full extraction result and trace summary; the pipeline runs here (LLM
  cache enabled, so re-runs are free after the first time).
- 3 live samples from ``tune`` (1 per doc type, not among the 6) with OCR
  text and the prompt template, consumed by ``app/api/extract/route.ts``.

No ground truth (`expected`) is written to the web data.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from intake import paths
from intake.config import Settings
from intake.extract.extractor import SYSTEM_PROMPT, extract_document, load_prompt
from intake.extract.run_cli import _build_runner
from intake.ocr.engine import ocr_cached

DOC_TYPES = ("invoice", "delivery_note", "purchase_order")
PRECOMPUTED_PER_TYPE = 2
LIVE_PER_TYPE = 1


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def select_samples(
    manifest_docs: list[dict[str, Any]], tune_rows: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministic selection of 6 precomputed + 3 live tune samples (PNG only)."""
    tune_ids = {row["id"] for row in tune_rows}
    tune_docs = [
        doc for doc in manifest_docs if doc["split"] == "tune" and doc["id"] in tune_ids
    ]
    precomputed: list[dict[str, Any]] = []
    for doc_type in DOC_TYPES:
        candidates = [
            doc
            for doc in tune_docs
            if doc["doc_type"] == doc_type and doc["tier"] in ("scan", "noisy")
        ]
        for tier in ("scan", "noisy"):
            match = next((doc for doc in candidates if doc["tier"] == tier), None)
            if match is not None:
                precomputed.append(match)
        if sum(1 for doc in precomputed if doc["doc_type"] == doc_type) < PRECOMPUTED_PER_TYPE:
            raise RuntimeError(f"not enough scan/noisy tune docs for {doc_type}")
    used = {doc["id"] for doc in precomputed}
    live: list[dict[str, Any]] = []
    for doc_type in DOC_TYPES:
        candidates = [
            doc
            for doc in tune_docs
            if doc["doc_type"] == doc_type
            and doc["tier"] in ("scan", "noisy")
            and doc["id"] not in used
        ]
        if not candidates:
            raise RuntimeError(f"no live candidate left for {doc_type}")
        live.append(candidates[0])
        used.add(candidates[0]["id"])
    return precomputed, live


def _trace_summary(trace: dict[str, Any]) -> dict[str, Any]:
    return {
        "prompt_tokens": trace["prompt_tokens"],
        "completion_tokens": trace["completion_tokens"],
        "total_tokens": trace["total_tokens"],
        "allowance": trace["allowance"],
        "latency_ms": trace["latency_ms"],
        "repair_used": trace["repair_used"],
        "llm_calls": trace["llm_calls"],
        "model": trace["model"],
    }


def cmd_demo_export(*, no_cache: bool = False) -> int:
    if not paths.MANIFEST_PATH.is_file():
        raise FileNotFoundError(
            "data/manifest.json not found; run `intake generate --seed 42` first"
        )
    if not paths.TUNE_DEV_PATH.is_file():
        raise FileNotFoundError("evals/tune.dev.jsonl not found; run `intake generate --seed 42` first")
    manifest = json.loads(paths.MANIFEST_PATH.read_text(encoding="utf-8"))
    tune_rows = _load_jsonl(paths.TUNE_DEV_PATH)
    precomputed_docs, live_docs = select_samples(manifest.get("docs", []), tune_rows)

    settings = Settings()
    prompt = load_prompt()
    public_samples = paths.WEB_DIR / "public" / "samples"
    out_data = paths.WEB_DIR / "data"
    public_samples.mkdir(parents=True, exist_ok=True)
    out_data.mkdir(parents=True, exist_ok=True)

    client, runner = _build_runner(settings, use_cache=not no_cache)
    precomputed_entries: list[dict[str, Any]] = []
    live_entries: list[dict[str, Any]] = []
    with client:
        for doc in precomputed_docs:
            doc_path = paths.DATA_DIR / doc["file"]
            if not doc_path.is_file():
                raise FileNotFoundError(f"document {doc['id']} not found at {doc_path}")
            ocr = ocr_cached(
                doc["id"], doc_path, doc["tier"], doc["sha256"], paths.DATA_DIR / "ocr" / "tune"
            )
            result = extract_document(
                runner,
                doc_id=doc["id"],
                ocr_text=ocr.text,
                ocr_engine=ocr.engine,
                ocr_conf=ocr.mean_conf,
                model=settings.intake_model,
                max_tokens=settings.intake_max_output_tokens,
            )
            image_name = f"{doc['id']}.png"
            shutil.copyfile(doc_path, public_samples / image_name)
            precomputed_entries.append(
                {
                    "sample_id": doc["id"],
                    "doc_type": doc["doc_type"],
                    "tier": doc["tier"],
                    "image": f"/samples/{image_name}",
                    "fields": result.fields,
                    "line_items": result.line_items,
                    "verdict": result.verdict,
                    "review_reasons": result.review_reasons,
                    "trace": _trace_summary(result.trace),
                }
            )
        for doc in live_docs:
            doc_path = paths.DATA_DIR / doc["file"]
            if not doc_path.is_file():
                raise FileNotFoundError(f"document {doc['id']} not found at {doc_path}")
            ocr = ocr_cached(
                doc["id"], doc_path, doc["tier"], doc["sha256"], paths.DATA_DIR / "ocr" / "tune"
            )
            image_name = f"{doc['id']}.png"
            shutil.copyfile(doc_path, public_samples / image_name)
            live_entries.append(
                {
                    "sample_id": doc["id"],
                    "doc_type": doc["doc_type"],
                    "tier": doc["tier"],
                    "image": f"/samples/{image_name}",
                    "ocr_text": ocr.text,
                }
            )

    payload: dict[str, Any] = {
        "generated_from": "tune",
        "model": settings.intake_model,
        "prompt_version": prompt.version,
        "prompt_sha256": prompt.sha256,
        "prompt_template": prompt.template,
        "system_prompt": SYSTEM_PROMPT,
        "precomputed": precomputed_entries,
        "live": live_entries,
    }
    samples_path = out_data / "samples.json"
    samples_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "precomputed": [entry["sample_id"] for entry in precomputed_entries],
                "live": [entry["sample_id"] for entry in live_entries],
                "samples_json": str(samples_path),
                "images_dir": str(public_samples),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0
