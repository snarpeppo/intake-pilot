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


def _subset_report() -> dict:
    expected = {
        "invoice_no": "RE-2026-1001",
        "invoice_date": "2026-03-17",
        "supplier_name": "Alpha Rohrtechnik GmbH",
        "supplier_vat_id": "DE812345673",
        "supplier_iban": "DE09999999991002345678",
        "buyer_name": "Muster Sanitärtechnik GmbH",
        "net_amount": "30.00",
        "vat_rate": "0.19",
        "vat_amount": "5.70",
        "gross_amount": "35.70",
        "currency": "EUR",
        "line_items": [
            {"description": "Pressfitting Ø 22 mm", "quantity": "2", "unit_price": "15.00", "line_total": "30.00"}
        ],
    }
    row = {
        "id": "invoice-text",
        "doc_type": "invoice",
        "tier": "text",
        "flags": {"injection": False, "illegible_fields": [], "expect_review": False, "injected_values": []},
        "critical_fields": ["invoice_no", "gross_amount"],
        "expected": expected,
        "prediction": {
            "doc_type": "invoice",
            "fields": {k: v for k, v in expected.items() if k != "line_items"},
            "line_items": expected["line_items"],
            "verdict": "auto_approved",
            "review_reasons": [],
        },
        "trace": {
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
            "allowance": 0.001,
            "latency_ms": 1000,
            "repair_used": False,
            "verdict": "auto_approved",
        },
        "ocr": {"engine": "pypdf", "version": "1", "lang": None, "psm": None, "mean_conf": None, "cer": 0.0, "latency_ms": 10.0},
    }
    return {
        "metadata": {"profile": "subset", "model": "test"},
        "pipeline": {"rows": [row]},
        "baseline": None,
    }


def test_eval_offline_out_reads_default_report_and_writes_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from intake import paths

    latest = tmp_path / "latest.json"
    latest.write_text(json.dumps(_subset_report()), encoding="utf-8")
    monkeypatch.setattr(paths, "LATEST_RESULT_PATH", latest)
    out = tmp_path / "replayed.json"
    assert cli.main(["eval", "--offline", "--out", str(out)]) == 0
    stdout = capsys.readouterr().out
    assert "offline replay of:" in stdout
    assert "profile: subset" in stdout
    assert "overall_pass: true" in stdout
    assert out.is_file()
    replayed = json.loads(out.read_text(encoding="utf-8"))
    assert replayed["metadata"]["profile"] == "subset"
    assert replayed["overall_pass"] is True

    # Explicit --report still wins over --out (which is only the output path).
    other = tmp_path / "other.json"
    report_src = tmp_path / "source.json"
    report_src.write_text(json.dumps(_subset_report()), encoding="utf-8")
    assert cli.main(["eval", "--offline", "--report", str(report_src), "--out", str(other)]) == 0
    assert other.is_file()
    assert json.loads(other.read_text(encoding="utf-8"))["overall_pass"] is True


def test_eval_spend_guard_exceeded_is_clean_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from evals import run as eval_run
    from intake.ocr.engine import OcrResult

    doc = tmp_path / "doc.txt"
    doc.write_text("dummy", encoding="utf-8")
    golden = tmp_path / "golden.jsonl"
    golden.write_text(
        json.dumps(
            {
                "id": "eval-test-001",
                "split": "eval",
                "doc_type": "invoice",
                "tier": "text",
                "file": doc.name,
                "sha256": "0" * 64,
                "flags": {},
                "critical_fields": [],
                "expected": {},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=None)
    settings.intake_max_calls_per_run = 0  # bypasses the Field(gt=0) validation on purpose
    monkeypatch.setattr(eval_run, "Settings", lambda: settings)
    monkeypatch.setattr(
        eval_run,
        "ocr_cached",
        lambda *args, **kwargs: OcrResult("text", None, "pypdf", "1.0", None, None),
    )
    out = tmp_path / "out.json"
    assert cli.main(["eval", "--file", str(golden), "--out", str(out)]) == 1
    captured = capsys.readouterr()
    assert "intake eval: spend guard:" in captured.err
    assert "Traceback" not in captured.err
    assert not out.exists()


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
