"""Repository paths resolved from this file, independent of the working directory."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

PROMPTS_DIR = REPO_ROOT / "prompts"
EVALS_DIR = REPO_ROOT / "evals"
DATA_DIR = REPO_ROOT / "data"
DOCS_DIR = DATA_DIR / "docs"
MANIFEST_PATH = DATA_DIR / "manifest.json"

RESULTS_DIR = EVALS_DIR / "results"
CACHE_DIR = RESULTS_DIR / "cache"
LATEST_RESULT_PATH = RESULTS_DIR / "latest.json"

GOLDEN_DEV_PATH = EVALS_DIR / "golden.dev.jsonl"
TUNE_DEV_PATH = EVALS_DIR / "tune.dev.jsonl"
VALIDATION_VECTORS_PATH = EVALS_DIR / "validation_vectors.json"

WEB_DIR = REPO_ROOT / "web"

SUPPORTED_LANGS: tuple[str, ...] = ("de", "en")


def dev_paths(lang: str = "de") -> dict[str, Path]:
    """Dev-dataset paths for a document language (``de`` keeps the v0.1 layout)."""
    if lang == "de":
        return {
            "manifest": MANIFEST_PATH,
            "golden": GOLDEN_DEV_PATH,
            "tune": TUNE_DEV_PATH,
            "docs_dir": DATA_DIR / "docs",
            "ocr_dir": DATA_DIR / "ocr",
            "ocr_metrics": DATA_DIR / "ocr_metrics.json",
            "latest": LATEST_RESULT_PATH,
            "spike": REPO_ROOT / "docs" / "spikes" / "ocr-baseline.md",
        }
    if lang == "en":
        return {
            "manifest": DATA_DIR / "manifest.en.json",
            "golden": EVALS_DIR / "golden.en.dev.jsonl",
            "tune": EVALS_DIR / "tune.en.dev.jsonl",
            "docs_dir": DATA_DIR / "docs" / "en",
            "ocr_dir": DATA_DIR / "ocr" / "en",
            "ocr_metrics": DATA_DIR / "ocr_metrics.en.json",
            "latest": RESULTS_DIR / "latest.en.json",
            "spike": REPO_ROOT / "docs" / "spikes" / "ocr-baseline.en.md",
        }
    raise ValueError(f"unsupported lang: {lang!r}")
