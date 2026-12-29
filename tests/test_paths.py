from __future__ import annotations

from intake import paths


def test_repo_root_is_resolved_from_package_location() -> None:
    assert (paths.REPO_ROOT / "pyproject.toml").is_file()
    assert (paths.REPO_ROOT / "docs" / "SPEC.md").is_file()
    assert paths.DATA_DIR == paths.REPO_ROOT / "data"
    assert paths.CACHE_DIR == paths.REPO_ROOT / "evals" / "results" / "cache"
    assert paths.GOLDEN_DEV_PATH.name == "golden.dev.jsonl"
    assert paths.TUNE_DEV_PATH.name == "tune.dev.jsonl"
    assert paths.VALIDATION_VECTORS_PATH.name == "validation_vectors.json"


def test_dev_paths_languages() -> None:
    de = paths.dev_paths("de")
    en = paths.dev_paths("en")
    assert de["manifest"] == paths.DATA_DIR / "manifest.json"
    assert de["golden"] == paths.GOLDEN_DEV_PATH
    assert en["manifest"] == paths.DATA_DIR / "manifest.en.json"
    assert en["golden"] == paths.EVALS_DIR / "golden.en.dev.jsonl"
    assert en["tune"] == paths.EVALS_DIR / "tune.en.dev.jsonl"
    assert en["docs_dir"] == paths.DATA_DIR / "docs" / "en"
    assert en["ocr_dir"] == paths.DATA_DIR / "ocr" / "en"
    assert en["latest"] == paths.RESULTS_DIR / "latest.en.json"
    assert en["spike"].name == "ocr-baseline.en.md"
