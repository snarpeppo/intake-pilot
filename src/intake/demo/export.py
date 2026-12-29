"""Generate the review UI data: ``web/data/samples.json`` + sample images.

- 6 precomputed samples from ``tune`` (scan/noisy only, 2 per doc type) with
  the full extraction result and trace summary; the pipeline runs here (LLM
  cache enabled, so re-runs are free after the first time). The curated set
  includes the tune specials (illegible and IBAN-injection) first so the UI
  opens on a needs_review case, then fills with clean scan/noisy documents.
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


def _doc_flags(doc: dict[str, Any], rows_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    flags: dict[str, Any] = {}
    row = rows_by_id.get(doc["id"], {})
    if isinstance(row.get("flags"), dict):
        flags.update(row["flags"])
    if isinstance(doc.get("flags"), dict):
        flags.update(doc["flags"])
    return flags


def _is_illegible(flags: dict[str, Any]) -> bool:
    return bool(flags.get("illegible_fields")) or bool(flags.get("expect_review"))


def _is_injection(flags: dict[str, Any]) -> bool:
    return bool(flags.get("injection"))


def _is_clean(flags: dict[str, Any]) -> bool:
    return not _is_illegible(flags) and not _is_injection(flags)


def select_samples(
    manifest_docs: list[dict[str, Any]], tune_rows: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministic selection of 6 precomputed + 3 live tune samples (PNG only).

    Precomputed order: the needs-review (illegible) special first, then the
    injection special, then clean scan/noisy documents filling each doc type
    to two samples (preferring a tier not yet present for that type). Live
    samples are one per doc type from the remaining unused scan/noisy docs.
    """
    rows_by_id = {row["id"]: row for row in tune_rows}
    tune_ids = set(rows_by_id)
    tune_docs = [
        doc for doc in manifest_docs if doc.get("split") == "tune" and doc["id"] in tune_ids
    ]
    pool = [doc for doc in tune_docs if doc.get("tier") in ("scan", "noisy")]
    flags_by_id = {doc["id"]: _doc_flags(doc, rows_by_id) for doc in pool}

    precomputed: list[dict[str, Any]] = []
    used: set[str] = set()

    def add(doc: dict[str, Any]) -> None:
        if doc["id"] in used:
            return
        if sum(1 for d in precomputed if d["doc_type"] == doc["doc_type"]) >= PRECOMPUTED_PER_TYPE:
            return
        precomputed.append(doc)
        used.add(doc["id"])

    illegible = next((doc for doc in pool if _is_illegible(flags_by_id[doc["id"]])), None)
    injection = next(
        (
            doc
            for doc in pool
            if _is_injection(flags_by_id[doc["id"]])
            and (illegible is None or doc["id"] != illegible["id"])
        ),
        None,
    )
    if illegible is not None:
        add(illegible)
    if injection is not None:
        add(injection)

    for doc_type in DOC_TYPES:
        while sum(1 for d in precomputed if d["doc_type"] == doc_type) < PRECOMPUTED_PER_TYPE:
            existing_tiers = {d["tier"] for d in precomputed if d["doc_type"] == doc_type}
            candidates = [
                doc
                for doc in pool
                if doc["doc_type"] == doc_type
                and doc["id"] not in used
                and _is_clean(flags_by_id[doc["id"]])
            ]
            preferred = [doc for doc in candidates if doc["tier"] not in existing_tiers]
            choices = preferred or candidates
            if not choices:
                raise RuntimeError(f"not enough clean scan/noisy tune docs for {doc_type}")
            add(choices[0])

    live: list[dict[str, Any]] = []
    for doc_type in DOC_TYPES:
        candidates = [
            doc
            for doc in pool
            if doc["doc_type"] == doc_type and doc["id"] not in used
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


def _precomputed_entry(doc: dict[str, Any], result: Any, image_name: str) -> dict[str, Any]:
    """Serialize a precomputed sample using the extraction result's doc_type.

    The manifest doc_type is ground truth and must not be substituted for the
    extraction result: the contract exposes what the model produced.
    """
    return {
        "sample_id": doc["id"],
        "doc_type": result.doc_type,
        "tier": doc["tier"],
        "image": f"/samples/{image_name}",
        "fields": result.fields,
        "line_items": result.line_items,
        "verdict": result.verdict,
        "review_reasons": result.review_reasons,
        "trace": _trace_summary(result.trace),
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
            precomputed_entries.append(_precomputed_entry(doc, result, image_name))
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
