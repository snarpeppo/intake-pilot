from __future__ import annotations

import json
from pathlib import Path

import pytest

from intake.generate.generator import generate_dev


@pytest.fixture(scope="session")
def dev_dataset(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Generate the 80-doc dev dataset once per test session in a temp dir."""
    out = tmp_path_factory.mktemp("intake-dev")
    summary = generate_dev(seed=42, out_dir=out)
    eval_rows = [
        json.loads(line)
        for line in (out / "evals" / "golden.dev.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    tune_rows = [
        json.loads(line)
        for line in (out / "evals" / "tune.dev.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    manifest = json.loads((out / "data" / "manifest.json").read_text(encoding="utf-8"))
    return {
        "out": out,
        "summary": summary,
        "eval": eval_rows,
        "tune": tune_rows,
        "manifest": manifest,
    }
