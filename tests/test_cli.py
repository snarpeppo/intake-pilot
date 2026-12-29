from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import intake.cli as cli
from intake import __version__
from intake.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--version"])
    assert excinfo.value.code == 0
    assert f"intake {__version__}" in capsys.readouterr().out


def test_no_command_prints_help_and_returns_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([]) == 2
    out = capsys.readouterr().out
    assert "usage:" in out
    for command in ("generate", "ocr", "extract", "eval", "demo-export", "usage"):
        assert command in out


def test_demo_export_without_dataset_fails_cleanly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from intake import paths

    monkeypatch.setattr(paths, "MANIFEST_PATH", tmp_path / "data" / "manifest.json")
    assert cli.main(["demo-export"]) == 1
    assert "run `intake generate" in capsys.readouterr().err


def test_eval_offline_without_report_fails_cleanly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from intake import paths

    monkeypatch.setattr(paths, "LATEST_RESULT_PATH", tmp_path / "latest.json")
    assert cli.main(["eval", "--offline"]) == 1
    assert "report not found" in capsys.readouterr().err


def test_extract_requires_doc_id_or_split(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["extract"]) == 2
    assert "--doc-id" in capsys.readouterr().err


def test_generate_heldout_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "heldout"
    assert cli.main(["generate", "--seed", "2027", "--split", "heldout", "--out", str(out)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["split"] == "heldout"
    assert summary["total_docs"] == 20
    assert (out / "golden.heldout.jsonl").is_file()
    assert (out / "manifest.json").is_file()
    assert len(list((out / "docs").iterdir())) == 20


def test_ocr_without_dataset_fails_cleanly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from intake import paths

    missing_manifest = tmp_path / "data" / "manifest.json"
    monkeypatch.setattr(paths, "MANIFEST_PATH", missing_manifest)
    assert cli.main(["ocr", "--split", "eval"]) == 1
    assert "run `intake generate" in capsys.readouterr().err


def test_usage_without_key_fails_cleanly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setattr(cli, "Settings", lambda: Settings(_env_file=None))
    assert cli.main(["usage"]) == 1
    captured = capsys.readouterr()
    assert "OPENCODE_API_KEY is not set" in captured.err
    assert captured.out == ""


def test_smoke_script_fails_cleanly_without_key(tmp_path: Path) -> None:
    script = REPO_ROOT / "scripts" / "smoke_chat.py"
    env = {k: v for k, v in os.environ.items() if k != "OPENCODE_API_KEY"}
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 1
    payload = json.loads(proc.stdout)
    assert payload["ok"] is False
    assert "OPENCODE_API_KEY is not set" in payload["error"]
