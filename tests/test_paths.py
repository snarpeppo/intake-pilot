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
