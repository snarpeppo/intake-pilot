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
