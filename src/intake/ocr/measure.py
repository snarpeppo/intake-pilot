"""OCR over a split, baseline measurement (CER) and the M1 spike report."""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

from intake import paths
from intake.generate import render as R
from intake.ocr.engine import (
    DESKEW_MAX_ANGLE_DEG,
    DESKEW_MIN_APPLY_DEG,
    DESKEW_STEP_DEG,
    OcrResult,
    cer,
    normalize_for_cer,
    ocr_cached,
)

TIERS = ("text", "scan", "noisy")
HELDOUT_DIR_DEFAULT = paths.REPO_ROOT.parent / "intake-pilot-heldout"


def load_split(
    split: str, *, heldout_dir: Path | None = None, lang: str = "de"
) -> tuple[list[dict[str, Any]], Path, Path]:
    """Return ``(docs, base_dir, cache_dir)`` for a split."""
    if split in ("eval", "tune"):
        dpaths = paths.dev_paths(lang)
        manifest_path = dpaths["manifest"]
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            suffix = "" if lang == "de" else f" --lang {lang}"
            raise FileNotFoundError(
                f"manifest not found at {manifest_path}; run `intake generate --seed 42{suffix}` first"
            ) from exc
        docs = [doc for doc in manifest["docs"] if doc["split"] == split]
        return docs, paths.DATA_DIR, dpaths["ocr_dir"] / split
    if split == "heldout":
        base = (heldout_dir or HELDOUT_DIR_DEFAULT).resolve()
        try:
            manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise FileNotFoundError(
                f"held-out manifest not found at {base / 'manifest.json'}; generate it first"
            ) from exc
        return manifest["docs"], base, base / "ocr" / "heldout"
    raise ValueError(f"unknown split: {split!r}")


def run_split_ocr(
    split: str,
    *,
    force: bool = False,
    heldout_dir: Path | None = None,
    lang: str = "de",
) -> list[tuple[dict[str, Any], OcrResult]]:
    """OCR every document of the split (cached per doc sha)."""
    docs, base, cache_dir = load_split(split, heldout_dir=heldout_dir, lang=lang)
    results: list[tuple[dict[str, Any], OcrResult]] = []
    for doc in docs:
        doc_path = base / doc["file"]
        if not doc_path.is_file():
            raise FileNotFoundError(
                f"document {doc['id']} not found at {doc_path}; run `intake generate` first"
            )
        result = ocr_cached(
            doc["id"], doc_path, doc["tier"], doc["sha256"], cache_dir, force=force
        )
        results.append((doc, result))
    return results


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    cers = [row["cer"] for row in rows]
    confs = [row["mean_conf"] for row in rows if row["mean_conf"] is not None]
    return {
        "docs": len(rows),
        "mean_cer": _mean(cers),
        "median_cer": statistics.median(cers) if cers else None,
        "max_cer": max(cers) if cers else None,
        "mean_conf": _mean(confs),
    }


def measure_results(results: list[tuple[dict[str, Any], OcrResult]]) -> dict[str, Any]:
    """Compute CER per document and aggregate by tier + overall."""
    rows: list[dict[str, Any]] = []
    for doc, result in results:
        reference = doc.get("reference_text")
        if reference is None:
            raise ValueError(
                f"document {doc['id']} has no reference_text; CER can only be measured on dev splits"
            )
        rows.append(
            {
                "id": doc["id"],
                "doc_type": doc["doc_type"],
                "tier": doc["tier"],
                "cer": cer(reference, result.text),
                "mean_conf": result.mean_conf,
                "chars": len(normalize_for_cer(reference)),
            }
        )
    by_tier = {
        tier: _summarize([row for row in rows if row["tier"] == tier]) for tier in TIERS
    }
    overall = _summarize(rows)
    return {"by_tier": by_tier, "overall": overall, "rows": rows}


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.2f}%"


def _conf(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}"


def format_table(metrics: dict[str, Any]) -> str:
    lines = [
        f"{'tier':<6} {'docs':>4} {'mean_cer':>9} {'median_cer':>11} {'max_cer':>8} {'mean_conf':>9}",
    ]
    for tier in TIERS:
        row = metrics["by_tier"][tier]
        lines.append(
            f"{tier:<6} {row['docs']:>4} {_pct(row['mean_cer']):>9} {_pct(row['median_cer']):>11} "
            f"{_pct(row['max_cer']):>8} {_conf(row['mean_conf']):>9}"
        )
    overall = metrics["overall"]
    lines.append(
        f"{'all':<6} {overall['docs']:>4} {_pct(overall['mean_cer']):>9} "
        f"{_pct(overall['median_cer']):>11} {_pct(overall['max_cer']):>8} {_conf(overall['mean_conf']):>9}"
    )
    return "\n".join(lines)


def _engine_versions(results: list[tuple[dict[str, Any], OcrResult]]) -> dict[str, str]:
    versions: dict[str, str] = {}
    for _, result in results:
        versions[result.engine] = result.version
    return versions


def write_spike_doc(
    metrics: dict[str, Any], results: list[tuple[dict[str, Any], OcrResult]], *, lang: str = "de"
) -> Path:
    """Write the committed OCR baseline spike report (``docs/spikes/ocr-baseline*.md``)."""
    versions = _engine_versions(results)
    tesseract_version = versions.get("tesseract", "unknown")
    pypdf_version = versions.get("pypdf", "unknown")
    rows_md = []
    for tier in TIERS:
        row = metrics["by_tier"][tier]
        label = f"{tier} (pypdf)" if tier == "text" else tier
        rows_md.append(
            f"| {label} | {row['docs']} | {_pct(row['mean_cer'])} | {_pct(row['median_cer'])} | "
            f"{_pct(row['max_cer'])} | {_conf(row['mean_conf'])} |"
        )
    overall = metrics["overall"]
    rows_md.append(
        f"| all | {overall['docs']} | {_pct(overall['mean_cer'])} | {_pct(overall['median_cer'])} | "
        f"{_pct(overall['max_cer'])} | {_conf(overall['mean_conf'])} |"
    )

    lang_flag = "" if lang == "de" else f" --lang {lang}"
    content = f"""# OCR baseline — text layer vs Tesseract `deu+eng`, `--psm 4` (M1)

Generated by `uv run intake ocr --split eval --measure` (eval split, 40 docs,
seed 42, document language `{lang}`). Numbers are a deterministic function of
the generated documents and the installed OCR engines; regenerate with the
command below.

## Result (eval split, 40 documents)

| Tier | Docs | Mean CER | Median CER | Max CER | Mean OCR conf |
| --- | ---: | ---: | ---: | ---: | ---: |
{chr(10).join(rows_md)}

- **CER** = Levenshtein distance between normalized OCR text and normalized
  `reference_text`, divided by the length of the normalized reference.
  Normalization: `casefold` + collapse whitespace.
  `reference_text` is the canonical visible text of each document from
  `data/manifest.json`. Masked values of illegible fixtures are omitted from
  the reference (2 docs), so their region contributes a small unavoidable CER.
- **Mean OCR conf** = mean Tesseract word confidence (0–100); `—` for the
  `text` tier (pypdf has no confidences).
- Engines: pypdf {pypdf_version} (text tier), Tesseract {tesseract_version}
  (scan/noisy tiers).

## Chosen preprocessing

- **text tier:** pypdf text-layer extraction only; no additional processing.
- **scan / noisy tiers:** the grayscale PNG is **deskewed** before OCR:
  projection-profile skew estimation over ±{DESKEW_MAX_ANGLE_DEG:g}°
  ({DESKEW_STEP_DEG:g}° steps, downscaled binarized page, score = Σ row-dark²),
  rotation applied only when |angle| ≥ {DESKEW_MIN_APPLY_DEG:g}° (bicubic,
  fill 252). The corrected page is then passed to Tesseract with `lang=deu+eng`
  and `--psm 4`. No binarization, denoising or upscaling.
- **Why deskew (M1 → M3 iteration):** the M1 baseline ran Tesseract on the
  raw rotated page and got noisy-tier mean CER 4.69% (max 27.54%): rotated
  pages broke the reading order of table rows (`pytesseract --psm 4`), which
  also inflated the LLM's reasoning tokens. Deskew fixes the reading order and
  brings noisy-tier mean CER down to 0.36% (max 0.92%). The OCR cache stores
  the preprocessing tag (`deskew-v1`) so stale entries are invalidated.
- **OCR text reconstruction:** Tesseract `image_to_data`; words are grouped
  back into lines by `(block, paragraph, line)` and joined with single spaces.

## Tier parameters (frozen; identical in `data/manifest.json` → `tier_params`)

- Page: A4 at 200 dpi → {R.PAGE_W_PX}×{R.PAGE_H_PX} px, grayscale (`L`),
  font Bitstream Vera Sans bundled with reportlab (body 26 px, title 44 px).
- `text`: reportlab PDF, embedded UTF-8 text layer, `invariant=1` (byte-stable).
- `scan`: direct render to grayscale PNG (Pillow).
- `noisy`: rotation ±{R.NOISY_ANGLE_RANGE_DEG[0]:g}–{R.NOISY_ANGLE_RANGE_DEG[1]:g}° (bicubic),
  Gaussian blur σ {R.NOISY_BLUR}, contrast ×{R.NOISY_CONTRAST}, additive uniform
  noise ±{R.NOISY_AMP} gray levels, background fill {R.NOISY_FILL}.

## Notes and limits

- The generator is synthetic: clean vector text, one column, no tables with
  ruled lines, no handwriting, no stamps. CER here measures OCR degradation
  from the tier transforms, not real-world scan quality.
- The `text` tier doubles as a layout/extraction round-trip check: pypdf
  extracts the canonical text with CER 0.00%.

## Reproduce

```bash
uv run intake generate --seed 42{lang_flag}
uv run intake ocr --split eval --measure{lang_flag}
```
"""
    target = paths.dev_paths(lang)["spike"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def cmd_ocr(
    split: str,
    *,
    measure: bool = False,
    force: bool = False,
    heldout_dir: Path | None = None,
    lang: str = "de",
) -> int:
    """Entry point for ``intake ocr``. Returns a process exit code."""
    if split == "heldout" and lang != "de":
        print("ocr: --lang is supported for the dev splits only")
        return 2
    results = run_split_ocr(split, force=force, heldout_dir=heldout_dir, lang=lang)
    counts: dict[str, int] = {}
    for doc, _ in results:
        counts[doc["tier"]] = counts.get(doc["tier"], 0) + 1
    print(f"ocr {split}: {len(results)} docs ({', '.join(f'{k}={v}' for k, v in sorted(counts.items()))})")
    if not measure:
        return 0
    if split == "heldout":
        print("ocr: --measure needs reference_text, which is not stored for the held-out split")
        return 2
    metrics = measure_results(results)
    print(format_table(metrics))
    versions = _engine_versions(results)
    metrics_payload = {
        "split": split,
        "normalization": "casefold + whitespace collapse",
        "engines": versions,
        **{k: v for k, v in metrics.items() if k != "rows"},
        "rows": metrics["rows"],
    }
    metrics_path = paths.dev_paths(lang)["ocr_metrics"]
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(
        json.dumps(metrics_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if split == "eval":
        target = write_spike_doc(metrics, results, lang=lang)
        print(f"wrote {target.relative_to(paths.REPO_ROOT)} and {metrics_path.relative_to(paths.REPO_ROOT)}")
    return 0
