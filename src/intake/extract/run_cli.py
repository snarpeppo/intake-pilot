"""CLI support for ``intake extract`` (single document or whole split)."""

from __future__ import annotations

import json
import sys
from typing import Any

from intake import paths
from intake.config import Settings
from intake.extract.extractor import (
    ExtractionResult,
    LLMRunner,
    SpendGuard,
    SpendGuardExceeded,
    extract_document,
)
from intake.extract.trace import append_trace
from intake.llm.cache import ChatCache
from intake.llm.client import LLMError, OpenCodeGoClient
from intake.ocr.engine import ocr_cached

TRACES_PATH = paths.DATA_DIR / "traces.jsonl"


def _load_manifest(lang: str = "de") -> dict[str, Any]:
    manifest_path = paths.dev_paths(lang)["manifest"]
    try:
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        suffix = "" if lang == "de" else f" --lang {lang}"
        raise FileNotFoundError(
            f"{manifest_path} not found; run `intake generate --seed 42{suffix}` first"
        ) from exc


def _build_runner(settings: Settings, *, use_cache: bool) -> tuple[OpenCodeGoClient, LLMRunner]:
    client = OpenCodeGoClient(
        api_key=settings.api_key,
        chat_url=settings.intake_chat_url,
        usage_url=settings.intake_usage_url,
        timeout_s=settings.intake_request_timeout_s,
    )
    guard = SpendGuard(
        max_calls=settings.intake_max_calls_per_run,
        max_allowance=settings.intake_max_allowance_per_run,
    )
    runner = LLMRunner(client, guard, ChatCache(paths.CACHE_DIR), use_cache=use_cache)
    return client, runner


def _extract_one(
    doc: dict[str, Any], runner: LLMRunner, settings: Settings, lang: str = "de"
) -> ExtractionResult:
    doc_path = paths.DATA_DIR / doc["file"]
    if not doc_path.is_file():
        raise FileNotFoundError(
            f"document {doc['id']} not found at {doc_path}; run `intake generate` first"
        )
    ocr = ocr_cached(
        doc["id"], doc_path, doc["tier"], doc["sha256"], paths.dev_paths(lang)["ocr_dir"] / doc["split"]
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
    append_trace(TRACES_PATH, result.trace)
    return result


def cmd_extract(
    doc_id: str | None, split: str | None, *, no_cache: bool = False, lang: str = "de"
) -> int:
    if not doc_id and not split:
        print("intake extract: specify --doc-id <id> or --split eval|tune|all", file=sys.stderr)
        return 2
    manifest = _load_manifest(lang)
    docs: list[dict[str, Any]] = manifest.get("docs", [])
    settings = Settings()
    client, runner = _build_runner(settings, use_cache=not no_cache)
    try:
        with client:
            if doc_id:
                matches = [doc for doc in docs if doc["id"] == doc_id]
                if not matches:
                    print(f"intake extract: unknown doc id {doc_id!r}", file=sys.stderr)
                    return 2
                result = _extract_one(matches[0], runner, settings, lang)
                payload = {**result.contract(), "trace_id": result.trace_id}
                print(json.dumps(payload, ensure_ascii=False, indent=2))
                return 0

            selected = docs if split == "all" else [doc for doc in docs if doc["split"] == split]
            if not selected:
                print(f"intake extract: no docs for split {split!r}", file=sys.stderr)
                return 2
            verdicts = {"auto_approved": 0, "needs_review": 0}
            reason_counts: dict[str, int] = {}
            repairs = 0
            total_tokens = 0
            allowance_sum = 0.0
            allowance_any = False
            for index, doc in enumerate(selected, start=1):
                result = _extract_one(doc, runner, settings, lang)
                verdicts[result.verdict] = verdicts.get(result.verdict, 0) + 1
                for code in result.review_reasons:
                    reason_counts[code] = reason_counts.get(code, 0) + 1
                if result.trace["repair_used"]:
                    repairs += 1
                total_tokens += int(result.trace["total_tokens"] or 0)
                if result.trace["allowance"] is not None:
                    allowance_any = True
                    allowance_sum += float(result.trace["allowance"])
                codes = ",".join(result.review_reasons) or "-"
                print(
                    f"[{index}/{len(selected)}] {doc['id']} {result.verdict} {codes}",
                    file=sys.stderr,
                )
            summary = {
                "split": split,
                "docs": len(selected),
                "verdicts": verdicts,
                "auto_approved_rate": round(verdicts["auto_approved"] / len(selected), 4),
                "reasons": dict(sorted(reason_counts.items())),
                "repair_rate": round(repairs / len(selected), 4),
                "llm_calls_live": runner.live_calls,
                "cache_hits": runner.cache_hits,
                "total_tokens": total_tokens,
                "total_allowance": round(allowance_sum, 8) if allowance_any else None,
                "traces_path": str(TRACES_PATH),
            }
            print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
    except SpendGuardExceeded as exc:
        print(f"intake extract: {exc}", file=sys.stderr)
        return 1
    except LLMError as exc:
        print(f"intake extract: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"intake extract: {exc}", file=sys.stderr)
        return 1
