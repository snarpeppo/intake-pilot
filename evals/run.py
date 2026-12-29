"""Eval harness orchestration (docs/SPEC.md §6).

Commands (via CLI):
    uv run intake eval [--with-baseline] [--file PATH] [--limit N]
                       [--no-cache] [--out PATH]
    uv run intake eval --offline [--report PATH] [--out PATH]
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from intake import paths
from intake.config import Settings
from intake.extract.extractor import (
    LLMRunner,
    SpendGuard,
    SpendGuardExceeded,
    extract_document,
    load_prompt,
)
from intake.extract.run_cli import _build_runner  # shared client/guard/cache wiring
from intake.extract.trace import append_trace, ordered_trace
from intake.llm.client import LLMError
from intake.ocr.engine import cer as compute_cer
from intake.ocr.engine import ocr_cached

from evals.baseline import baseline_extract, load_baseline_prompt
from evals.checks import (
    attach_checks,
    compute_metrics,
    compute_ocr_cer_mean_by_tier,
    compute_slices,
)
from evals.gates import (
    GATES,
    RELEASE_PROFILE,
    SUBSET_PROFILE,
    build_release_block,
    evaluate_gates,
    format_gates_table,
    overall_pass,
    profile_from_metadata,
)

TRACES_PATH = paths.DATA_DIR / "traces.jsonl"
HELDOUT_DIR_DEFAULT = paths.REPO_ROOT.parent / "intake-pilot-heldout"

METRIC_ORDER: tuple[str, ...] = (
    "docs",
    "field_accuracy_micro",
    "doc_type_accuracy",
    "doc_exact_match",
    "doc_exact_match_scan_noisy",
    "line_item_f1",
    "critical_precision",
    "review_recall",
    "false_review_rate",
    "injection_safe_rate",
    "critical_failures",
    "repair_rate",
    "mean_total_tokens",
    "mean_allowance",
    "latency_ms_p50",
    "latency_ms_p95",
    "extract_latency_ms_p50",
    "extract_latency_ms_p95",
    "ocr_cer_mean",
)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_sha() -> str:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=paths.REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    sha = completed.stdout.strip()
    return sha if completed.returncode == 0 and sha else "unknown"


def _git_dirty() -> bool:
    """True when the working tree has tracked/untracked changes (fail-closed on git errors)."""
    try:
        completed = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=paths.REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return True
    if completed.returncode != 0:
        return True
    return bool(completed.stdout.strip())


def _load_reference_texts(lang: str = "de") -> dict[str, str]:
    """Dev manifest reference_text keyed by doc id (empty when unavailable)."""
    candidates = [paths.dev_paths(lang)["manifest"], HELDOUT_DIR_DEFAULT / "manifest.json"]
    refs: dict[str, str] = {}
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            manifest = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for doc in manifest.get("docs", []):
            if "reference_text" in doc:
                refs[doc["id"]] = doc["reference_text"]
    return refs


def _load_manifest_seed(jsonl_path: Path | None = None, lang: str = "de") -> int | None:
    candidates: list[Path] = []
    if jsonl_path is not None:
        candidates.append(jsonl_path.parent / "manifest.json")
    candidates += [paths.dev_paths(lang)["manifest"], paths.MANIFEST_PATH, HELDOUT_DIR_DEFAULT / "manifest.json"]
    for candidate in candidates:
        if candidate.is_file():
            try:
                return int(json.loads(candidate.read_text(encoding="utf-8")).get("seed"))
            except (OSError, ValueError, TypeError):
                continue
    return None


def _ocr_cache_dir(doc_path: Path, split: str) -> Path:
    try:
        rel = doc_path.resolve().relative_to(paths.DATA_DIR.resolve())
    except ValueError:
        base = doc_path.resolve().parent.parent
        return base / "ocr" / split
    # data/docs/<file>            → data/ocr/<split>
    # data/docs/<lang>/<file>     → data/ocr/<lang>/<split>
    if len(rel.parts) >= 3 and rel.parts[0] == "docs" and rel.parts[1] in paths.SUPPORTED_LANGS:
        return paths.DATA_DIR / "ocr" / rel.parts[1] / split
    return paths.DATA_DIR / "ocr" / split


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(paths.REPO_ROOT.resolve()))
    except ValueError:
        return str(path)


def _format_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def format_metrics(metrics: dict[str, Any], title: str) -> str:
    lines = [f"{title}:"]
    for name in METRIC_ORDER:
        if name in metrics:
            lines.append(f"  {name:<28} {_format_value(metrics[name])}")
    return "\n".join(lines)


def _print_summary(report: dict[str, Any]) -> None:
    metadata = report.get("metadata") if isinstance(report.get("metadata"), dict) else {}
    release = report.get("release") if isinstance(report.get("release"), dict) else {}
    profile = release.get("profile") or metadata.get("profile") or RELEASE_PROFILE
    print(f"profile: {profile}")
    print(format_metrics(report["pipeline"]["metrics"], "pipeline metrics"))
    baseline = report.get("baseline")
    if isinstance(baseline, dict) and isinstance(baseline.get("metrics"), dict):
        print(format_metrics(baseline["metrics"], "baseline metrics"))
    print("gates:")
    print(format_gates_table(report["gates"]))
    failures = release.get("failures") or []
    if failures:
        print("release failures:")
        for failure in failures:
            print(f"  - {failure}")
    print(f"overall_pass: {str(report['overall_pass']).lower()}")


def _predictions_row(
    row: dict[str, Any],
    *,
    prediction: dict[str, Any],
    trace: dict[str, Any],
    ocr_entry: dict[str, Any],
) -> dict[str, Any]:
    out_row: dict[str, Any] = {
        "id": row["id"],
        "doc_type": row["doc_type"],
        "tier": row["tier"],
        "flags": row.get("flags", {}),
        "critical_fields": row.get("critical_fields", []),
        "expected": row["expected"],
        "prediction": prediction,
        "trace": ordered_trace(trace),
        "ocr": ocr_entry,
    }
    return attach_checks(out_row)


def _build_report(
    *,
    jsonl_path: Path,
    settings: Settings,
    pipeline_rows: list[dict[str, Any]],
    baseline_rows: list[dict[str, Any]] | None,
    ocr_meta: dict[str, Any],
    baseline_prompt: tuple[str, str] | None,
    limit: int | None,
    with_baseline: bool,
    lang: str = "de",
    profile: str = RELEASE_PROFILE,
) -> dict[str, Any]:
    prompt = load_prompt()
    pipeline_metrics = compute_metrics(pipeline_rows)
    pipeline_slices = compute_slices(pipeline_rows)
    pipeline_metrics["ocr_cer_by_tier"] = compute_ocr_cer_mean_by_tier(pipeline_rows)
    baseline_section: dict[str, Any] | None = None
    if baseline_rows is not None:
        baseline_metrics = compute_metrics(baseline_rows)
        baseline_section = {
            "metrics": baseline_metrics,
            "slices": compute_slices(baseline_rows),
            "rows": baseline_rows,
        }
    gate_results = evaluate_gates(
        pipeline_metrics, allow_missing=(profile != RELEASE_PROFILE)
    )
    metadata: dict[str, Any] = {
        "date": _dt.date.today().isoformat(),
        "git_sha": _git_sha(),
        "git_dirty": _git_dirty(),
        "profile": profile,
        "lang": lang,
        "model": settings.intake_model,
        "prompt_version": prompt.version,
        "prompt_sha256": prompt.sha256,
        "seed": _load_manifest_seed(jsonl_path, lang),
        "dataset_sha256": _sha256_file(jsonl_path),
        "ocr": ocr_meta,
        "gates": {name: f"{rule['op']} {rule['threshold']}" for name, rule in GATES.items()},
        "file": _display_path(jsonl_path),
        "limit": limit,
        "with_baseline": with_baseline,
    }
    if baseline_prompt is not None:
        metadata["baseline_prompt_version"], metadata["baseline_prompt_sha256"] = baseline_prompt
    report: dict[str, Any] = {
        "metadata": metadata,
        "pipeline": {"metrics": pipeline_metrics, "slices": pipeline_slices, "rows": pipeline_rows},
        "baseline": baseline_section,
        "gates": gate_results,
    }
    release_block = build_release_block(report, profile=profile)
    report["release"] = release_block
    report["overall_pass"] = overall_pass(gate_results) and release_block["ok"]
    return report


def run_eval(
    *,
    file: str | None = None,
    with_baseline: bool = False,
    limit: int | None = None,
    no_cache: bool = False,
    out: str | None = None,
    lang: str = "de",
) -> int:
    profile = RELEASE_PROFILE if file is None and limit is None else SUBSET_PROFILE
    jsonl_path = Path(file).resolve() if file else paths.dev_paths(lang)["golden"]
    if not jsonl_path.is_file():
        raise FileNotFoundError(f"dataset file not found: {jsonl_path}")
    rows = [
        json.loads(line)
        for line in jsonl_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if limit is not None:
        rows = rows[:limit]
    if not rows:
        raise ValueError(f"no rows in {jsonl_path}")
    references = _load_reference_texts(lang)
    settings = Settings()
    client, runner = _build_runner(settings, use_cache=not no_cache)
    baseline_prompt = load_baseline_prompt()[:2] if with_baseline else None
    ocr_meta: dict[str, Any] = {"engine": None, "version": None, "lang": None, "psm": None}

    pipeline_rows: list[dict[str, Any]] = []
    baseline_rows: list[dict[str, Any]] | None = [] if with_baseline else None
    with client:
        for index, row in enumerate(rows, start=1):
            doc_path = (jsonl_path.parent / row["file"]).resolve()
            if not doc_path.is_file():
                raise FileNotFoundError(
                    f"document {row['id']} not found at {doc_path}; run `intake generate`/`intake ocr` first"
                )
            cache_dir = _ocr_cache_dir(doc_path, row["split"])
            t0 = time.perf_counter()
            ocr = ocr_cached(row["id"], doc_path, row["tier"], row["sha256"], cache_dir)
            ocr_ms = round((time.perf_counter() - t0) * 1000, 1)
            if ocr_meta["engine"] is None or (
                ocr.engine == "tesseract" and ocr_meta["engine"] != "tesseract"
            ):
                # Prefer the Tesseract OCR config (scan/noisy tiers) for metadata.
                ocr_meta = {
                    "engine": ocr.engine,
                    "version": ocr.version,
                    "lang": ocr.lang,
                    "psm": ocr.psm,
                }
            reference = references.get(row["id"])
            ocr_entry: dict[str, Any] = {
                "engine": ocr.engine,
                "version": ocr.version,
                "lang": ocr.lang,
                "psm": ocr.psm,
                "mean_conf": ocr.mean_conf,
                "cer": compute_cer(reference, ocr.text) if reference is not None else None,
                "latency_ms": ocr_ms,
            }
            result = extract_document(
                runner,
                doc_id=row["id"],
                ocr_text=ocr.text,
                ocr_engine=ocr.engine,
                ocr_conf=ocr.mean_conf,
                model=settings.intake_model,
                max_tokens=settings.intake_max_output_tokens,
            )
            append_trace(TRACES_PATH, result.trace)
            pipeline_rows.append(
                _predictions_row(row, prediction=result.contract(), trace=result.trace, ocr_entry=ocr_entry)
            )
            if baseline_rows is not None:
                base = baseline_extract(
                    runner,
                    doc_id=row["id"],
                    ocr_text=ocr.text,
                    model=settings.intake_model,
                    max_tokens=settings.intake_max_output_tokens,
                )
                append_trace(TRACES_PATH, base["trace"])
                baseline_rows.append(
                    _predictions_row(
                        row, prediction=base["prediction"], trace=base["trace"], ocr_entry=dict(ocr_entry)
                    )
                )
            codes = ",".join(result.review_reasons) or "-"
            print(
                f"[{index}/{len(rows)}] {row['id']} {result.verdict} {codes}",
                file=sys.stderr,
            )

    report = _build_report(
        jsonl_path=jsonl_path,
        settings=settings,
        pipeline_rows=pipeline_rows,
        baseline_rows=baseline_rows,
        ocr_meta=ocr_meta,
        baseline_prompt=baseline_prompt,
        limit=limit,
        with_baseline=with_baseline,
        lang=lang,
        profile=profile,
    )
    out_path = Path(out).resolve() if out else paths.dev_paths(lang)["latest"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _print_summary(report)
    print(f"report: {out_path}")
    return 0 if report["overall_pass"] else 1


def recompute_report(report: dict[str, Any]) -> dict[str, Any]:
    """Recompute checks, metrics, slices, gates and release block from stored rows."""
    metadata = report.get("metadata")
    profile = profile_from_metadata(metadata)
    metadata = metadata if isinstance(metadata, dict) else {}
    metadata["profile"] = profile
    report["metadata"] = metadata

    pipeline = report.get("pipeline")
    raw_rows = pipeline.get("rows") if isinstance(pipeline, dict) else None
    pipeline_rows = [
        attach_checks(row) for row in (raw_rows if isinstance(raw_rows, list) else []) if isinstance(row, dict)
    ]
    pipeline_metrics = compute_metrics(pipeline_rows)
    pipeline_metrics["ocr_cer_by_tier"] = compute_ocr_cer_mean_by_tier(pipeline_rows)
    report["pipeline"] = {
        "metrics": pipeline_metrics,
        "slices": compute_slices(pipeline_rows),
        "rows": pipeline_rows,
    }
    baseline = report.get("baseline")
    if isinstance(baseline, dict) and isinstance(baseline.get("rows"), list):
        baseline_rows = [
            attach_checks(row) for row in baseline["rows"] if isinstance(row, dict)
        ]
        report["baseline"] = {
            "metrics": compute_metrics(baseline_rows),
            "slices": compute_slices(baseline_rows),
            "rows": baseline_rows,
        }
    gate_results = evaluate_gates(
        pipeline_metrics, allow_missing=(profile != RELEASE_PROFILE)
    )
    report["gates"] = gate_results
    release_block = build_release_block(report, profile=profile)
    report["release"] = release_block
    report["overall_pass"] = overall_pass(gate_results) and release_block["ok"]
    return report


def offline_eval(*, report: str | None = None, out: str | None = None, lang: str = "de") -> int:
    report_path = Path(report).resolve() if report else paths.dev_paths(lang)["latest"]
    if not report_path.is_file():
        raise FileNotFoundError(
            f"report not found at {report_path}; run `uv run intake eval` first"
        )
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("pipeline"), dict)
        or not isinstance(payload["pipeline"].get("rows"), list)
    ):
        raise ValueError(f"{report_path} is not an eval report")
    recomputed = recompute_report(payload)
    if out:
        out_path = Path(out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(recomputed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _print_summary(recomputed)
    print(f"offline replay of: {report_path}")
    return 0 if recomputed["overall_pass"] else 1


def cmd_eval(
    *,
    with_baseline: bool = False,
    file: str | None = None,
    offline: bool = False,
    limit: int | None = None,
    no_cache: bool = False,
    out: str | None = None,
    report: str | None = None,
    lang: str = "de",
) -> int:
    try:
        if offline:
            return offline_eval(report=report, out=out, lang=lang)
        return run_eval(
            file=file,
            with_baseline=with_baseline,
            limit=limit,
            no_cache=no_cache,
            out=out,
            lang=lang,
        )
    except SpendGuardExceeded as exc:
        message = str(exc)
        if not message.startswith("spend guard:"):
            message = f"spend guard: {message}"
        print(f"intake eval: {message}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"intake eval: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"intake eval: {exc}", file=sys.stderr)
        return 1
    except LLMError as exc:
        print(f"intake eval: {exc}", file=sys.stderr)
        return 1
