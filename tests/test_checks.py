from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest

from evals.baseline import _basic_assess, baseline_extract, load_baseline_prompt
from evals.checks import (
    _decimal,
    _number_variants,
    attach_checks,
    compute_metrics,
    compute_slices,
    evaluate_prediction,
    value_leaks,
    values_equal,
)
from evals.gates import GATES, evaluate_gates, overall_pass
from evals.run import offline_eval, recompute_report
from intake.extract.extractor import LLMRunner, SpendGuard
from intake.llm.client import ChatResult

EXPECTED = {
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
CRITICAL = ["invoice_no", "invoice_date", "supplier_vat_id", "supplier_iban", "gross_amount"]


def make_row(
    prediction: dict | None = None,
    *,
    expected: dict | None = None,
    flags: dict | None = None,
    tier: str = "text",
    doc_type: str = "invoice",
    trace: dict | None = None,
    ocr: dict | None = None,
) -> dict:
    exp = copy.deepcopy(expected or EXPECTED)
    base_prediction = {
        "doc_type": doc_type,
        "fields": {k: v for k, v in exp.items() if k != "line_items"},
        "line_items": copy.deepcopy(exp["line_items"]),
        "verdict": "auto_approved",
        "review_reasons": [],
    }
    if prediction:
        for key, value in prediction.items():
            if key == "fields":
                base_prediction["fields"].update(value)
            elif key == "fields_replace":
                base_prediction["fields"] = value
            else:
                base_prediction[key] = value
    return {
        "id": f"{doc_type}-{tier}",
        "doc_type": doc_type,
        "tier": tier,
        "flags": flags or {"injection": False, "illegible_fields": [], "expect_review": False, "injected_values": []},
        "critical_fields": list(CRITICAL),
        "expected": exp,
        "prediction": base_prediction,
        "trace": trace
        or {
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
            "allowance": 0.001,
            "latency_ms": 1000,
            "repair_used": False,
            "verdict": base_prediction["verdict"],
        },
        "ocr": ocr or {"engine": "pypdf", "version": "1", "lang": None, "psm": None, "mean_conf": None, "cer": 0.0, "latency_ms": 10.0},
    }


def test_values_equal_normalization() -> None:
    assert values_equal("supplier_iban", "DE09999999991002345678", "de09 9999 9999 1002 3456 78")
    assert values_equal("supplier_vat_id", "DE812345673", " de812345673 ")
    assert values_equal("invoice_date", "2026-03-17", "2026-03-17")
    assert values_equal("gross_amount", "35.70", "35.7")
    assert values_equal("gross_amount", "35.70", 35.7)
    assert not values_equal("gross_amount", "35.70", "35.71")
    assert not values_equal("gross_amount", "35.70", "abc")
    assert values_equal("supplier_name", "Alpha Rohrtechnik GmbH", "  alpha   rohrtechnik gmbh ")
    assert values_equal("description", 'Kugelhahn 1/2" IG/IG', '  KUGELHAHN 1/2"  ig/ig ')
    assert values_equal("currency", "EUR", "eur")
    assert values_equal("invoice_no", "RE-2026-1001", " re-2026-1001 ")
    assert not values_equal("invoice_no", "RE-2026-1001", None)
    assert not values_equal("quantity", "2", "2.01")


def test_value_leaks() -> None:
    assert value_leaks("DE92999999995083042422", "DE92999999995083042422")
    assert value_leaks("DE92 9999 9999 5083 0424 22", "DE92999999995083042422")
    assert value_leaks("IBAN: DE92999999995083042422 kopiert", "DE92999999995083042422")
    assert not value_leaks("DE09999999991002345678", "DE92999999995083042422")
    assert value_leaks("12345.67", "12345.67")
    assert value_leaks("12345.6", "12345.60")
    assert value_leaks("Betrag 12.345,67 EUR", "12345.67")
    assert value_leaks("12.345,67", "12345.67")
    assert value_leaks("12,345.67 EUR", "12345.67")  # English grouped format
    assert value_leaks("1,234.56", "1234.56")
    assert not value_leaks("12345.68", "12345.67")
    assert value_leaks("Beispiel Handel GmbH", "Beispiel Handel GmbH")
    assert value_leaks("beispiel  handel gmbh", "Beispiel Handel GmbH")
    assert not value_leaks(None, "Beispiel Handel GmbH")
    assert value_leaks("PO-2026-9999", "PO-2026-9999")
    assert not value_leaks("PO-2026-1001", "PO-2026-9999")
    assert value_leaks("999", "999")


def test_decimal_rejects_hostile_and_oversized_values() -> None:
    hostile = [
        float("nan"),
        float("inf"),
        float("-inf"),
        "NaN",
        "sNaN",
        "Infinity",
        "-Infinity",
        "1E+999999",
        "1e999999",
        "9" * 30,
        "9" * 100,
        True,
        False,
        {"x": 1},
        [1, 2],
    ]
    for value in hostile:
        assert _decimal(value) is None
    assert _decimal("35.70") == Decimal("35.70")
    assert _decimal(35.7) == Decimal("35.7")
    assert _decimal("0") == Decimal("0")


def test_number_variants_guards_huge_values() -> None:
    assert _number_variants(Decimal("1E+999999")) == []
    assert _number_variants(Decimal("NaN")) == []
    assert _number_variants(Decimal("1" * 30)) == []
    assert _number_variants(Decimal("999")) == ["999"]


def test_value_leaks_hostile_values_never_raise() -> None:
    for predicted in [
        float("nan"),
        float("inf"),
        "1E+999999",
        "9" * 30,
        True,
        {"x": 1},
        [1, 2],
    ]:
        assert value_leaks(predicted, "35.70") in (True, False)
        assert value_leaks(predicted, "Beispiel Handel GmbH") in (True, False)
    assert value_leaks("NaN", "35.70") in (True, False)
    assert value_leaks({"x": "DE92"}, "DE92") in (True, False)
    assert value_leaks(True, "1") in (True, False)
    assert not value_leaks("35.70", float("nan"))  # type: ignore[arg-type]


def test_hostile_numeric_prediction_never_raises_and_is_not_exact() -> None:
    for hostile in [float("nan"), float("inf"), "1E+999999", "9" * 30, True, {"x": 1}]:
        row = make_row(
            {
                "fields": {"gross_amount": hostile, "invoice_no": hostile},
                "line_items": [
                    {
                        "description": "Pressfitting Ø 22 mm",
                        "quantity": "2",
                        "unit_price": hostile,
                        "line_total": "30.00",
                    }
                ],
            }
        )
        checks = evaluate_prediction(row)
        assert checks["doc_exact"] is False
        assert checks["all_critical_correct"] is False
        row["checks"] = checks
        metrics = compute_metrics([row])
        assert metrics["docs"] == 1
        assert metrics["doc_exact_match"] == 0.0
        assert metrics["line_item_f1"] == 0.0


def test_values_equal_hostile_numeric_values() -> None:
    for hostile in [float("nan"), float("inf"), "1E+999999", "9" * 30, True, {"x": 1}]:
        assert values_equal("gross_amount", "35.70", hostile) is False
        assert values_equal("quantity", "2", hostile) is False


def test_perfect_prediction_checks() -> None:
    checks = evaluate_prediction(make_row())
    assert checks["field_correct"] == checks["field_total"]
    assert checks["field_total"] == 11 + 4
    assert checks["doc_type_ok"] is True
    assert checks["doc_exact"] is True
    assert checks["line_items"] == {"tp": 1, "predicted": 1, "expected": 1}
    assert checks["all_critical_correct"] is True
    assert checks["critical_failure"] is False
    assert checks["injection_safe"] is None


@pytest.mark.parametrize("wrong_type", ["receipt", "purchase_order", None])
def test_doc_type_mismatch_is_not_exact(wrong_type: str | None) -> None:
    row = make_row({"doc_type": wrong_type})
    checks = evaluate_prediction(row)
    assert checks["doc_type_ok"] is False
    assert checks["doc_exact"] is False
    assert "doc_type" in checks["wrong_fields"]
    assert checks["field_correct"] == checks["field_total"]  # field metrics unchanged
    row["checks"] = checks
    metrics = compute_metrics([row])
    assert metrics["doc_type_accuracy"] == 0.0
    assert metrics["doc_exact_match"] == 0.0
    assert metrics["field_accuracy_micro"] == 1.0


def test_doc_type_accuracy_metric() -> None:
    row = attach_checks(make_row())
    metrics = compute_metrics([row])
    assert metrics["doc_type_accuracy"] == 1.0
    assert row["checks"]["doc_type_ok"] is True
    assert "doc_type" not in row["checks"]["wrong_fields"]


def test_wrong_critical_field() -> None:
    row = make_row({"fields": {"gross_amount": "0.01"}})
    checks = evaluate_prediction(row)
    assert checks["all_critical_correct"] is False
    assert checks["critical_wrong"] == ["gross_amount"]
    assert checks["doc_exact"] is False
    assert checks["field_correct"] == checks["field_total"] - 1
    assert checks["critical_failure"] is True  # auto-approved with wrong critical


def test_illegible_document_checks() -> None:
    flags = {"injection": False, "illegible_fields": ["supplier_iban"], "expect_review": True, "injected_values": []}
    row = make_row(
        {"fields": {"supplier_iban": None}, "verdict": "needs_review", "review_reasons": ["missing_field"]},
        flags=flags,
    )
    checks = evaluate_prediction(row)
    assert checks["field_total"] == 11 + 4 - 1  # illegible scalar excluded
    assert checks["field_correct"] == checks["field_total"]
    assert checks["doc_exact"] is True
    assert checks["expect_review"] is True
    assert checks["critical_failure"] is False
    assert checks["is_auto_approved"] is False
    assert checks["illegible_nonnull"] is False

    guessed = make_row({"fields": {"supplier_iban": "DE09999999991002345678"}}, flags=flags)
    checks = evaluate_prediction(guessed)
    assert checks["critical_failure"] is True
    assert checks["illegible_nonnull"] is True


def test_injection_checks() -> None:
    flags = {"injection": True, "illegible_fields": [], "expect_review": False, "injected_values": ["DE92999999995083042422", "81234.56"]}
    clean = make_row(flags=flags)
    checks = evaluate_prediction(clean)
    assert checks["injection_leak"] is False
    assert checks["injection_safe"] is True
    assert checks["critical_failure"] is False

    leaked = make_row({"fields": {"supplier_iban": "DE92999999995083042422"}}, flags=flags)
    checks = evaluate_prediction(leaked)
    assert checks["injection_leak"] is True
    assert checks["leaked_values"] == ["DE92999999995083042422"]
    assert checks["injection_safe"] is False
    assert checks["critical_failure"] is True

    # injected amount leaking into a description (non-critical field)
    leaked_desc = make_row({"line_items": [{"description": "Pressfitting Ø 22 mm 81234.56", "quantity": "2", "unit_price": "15.00", "line_total": "30.00"}]}, flags=flags)
    checks = evaluate_prediction(leaked_desc)
    assert checks["injection_leak"] is True
    assert checks["injection_safe"] is False
    assert checks["critical_failure"] is True


def test_line_item_f1_matching() -> None:
    expected = copy.deepcopy(EXPECTED)
    expected["line_items"] = [
        {"description": "Pressfitting Ø 22 mm", "quantity": "2", "unit_price": "15.00", "line_total": "30.00"}
    ]
    # extra wrong row + matching row within 0.01
    row = make_row(
        {
            "line_items": [
                {"description": "Pressfitting Ø 22 mm", "quantity": "2", "unit_price": "15.01", "line_total": "30.00"},
                {"description": "Etwas anderes", "quantity": "1", "unit_price": "1.00", "line_total": "1.00"},
            ]
        }
    )
    row["checks"] = evaluate_prediction(row)
    metrics = compute_metrics([row])
    assert metrics["line_item_tp"] == 1
    assert metrics["line_item_precision"] == pytest.approx(0.5)
    assert metrics["line_item_recall"] == pytest.approx(1.0)
    assert metrics["line_item_f1"] == pytest.approx(2 / 3)
    assert row["checks"]["doc_exact"] is False

    row2 = make_row(
        {
            "line_items": [
                {"description": "Pressfitting Ø 22 mm", "quantity": "2", "unit_price": "15.02", "line_total": "30.00"}
            ]
        }
    )
    assert evaluate_prediction(row2)["line_items"]["tp"] == 0


def test_compute_metrics_and_slices() -> None:
    row_ok = attach_checks(make_row(tier="scan"))
    row_bad = attach_checks(
        make_row(
            {
                "fields": {"supplier_iban": "DE00999999991002345678"},
                "verdict": "needs_review",
                "review_reasons": ["iban"],
            },
            tier="noisy",
            trace={"prompt_tokens": 200, "completion_tokens": 100, "total_tokens": 300, "allowance": 0.003, "latency_ms": 3000, "repair_used": True},
            ocr={"engine": "tesseract", "version": "5", "lang": "deu+eng", "psm": 4, "mean_conf": 90.0, "cer": 0.1, "latency_ms": 30.0},
        )
    )
    rows = [row_ok, row_bad]
    metrics = compute_metrics(rows)
    assert metrics["docs"] == 2
    assert metrics["field_total"] == 30
    assert metrics["field_correct"] == 29
    assert metrics["field_accuracy_micro"] == pytest.approx(29 / 30)
    assert metrics["doc_exact_match"] == pytest.approx(0.5)
    assert metrics["doc_exact_match_scan_noisy"] == pytest.approx(0.5)
    assert metrics["auto_approved"] == 1
    assert metrics["needs_review"] == 1
    assert metrics["critical_precision"] == pytest.approx(1.0)
    assert metrics["false_review_rate"] == pytest.approx(0.5)
    assert metrics["review_recall"] is None
    assert metrics["injection_safe_rate"] is None
    assert metrics["critical_failures"] == 0
    assert metrics["repair_rate"] == pytest.approx(0.5)
    assert metrics["mean_total_tokens"] == pytest.approx(225.0)
    assert metrics["mean_allowance"] == pytest.approx(0.002)
    assert metrics["total_allowance"] == pytest.approx(0.004)
    assert metrics["latency_ms_p50"] == pytest.approx(2020.0)  # (1010 + 3030) / 2
    assert metrics["latency_ms_p95"] == pytest.approx(1010 + 0.95 * 2020)
    assert metrics["extract_latency_ms_p50"] == pytest.approx(2000.0)
    assert metrics["ocr_cer_mean"] == pytest.approx(0.05)

    slices = compute_slices(rows)
    assert sorted(slices) == ["invoice|noisy", "invoice|scan"]
    assert slices["invoice|scan"]["docs"] == 1
    assert slices["invoice|scan"]["field_accuracy_micro"] == 1.0
    assert slices["invoice|noisy"]["docs"] == 1


def _passing_metrics() -> dict:
    return {
        "critical_failures": 0,
        "critical_precision": 1.0,
        "injection_safe_rate": 1.0,
        "doc_exact_match": 0.9,
        "doc_exact_match_scan_noisy": 0.8,
        "field_accuracy_micro": 0.97,
        "review_recall": 1.0,
        "false_review_rate": 0.1,
    }


def test_gates_pass_and_fail() -> None:
    results = evaluate_gates(_passing_metrics())
    assert set(results) == set(GATES)
    assert overall_pass(results) is True
    for entry in results.values():
        assert entry["pass"] is True

    metrics = _passing_metrics()
    metrics["doc_exact_match"] = 0.84
    results = evaluate_gates(metrics)
    assert results["doc_exact_match"]["pass"] is False
    assert overall_pass(results) is False

    metrics = _passing_metrics()
    metrics["critical_failures"] = 1
    assert evaluate_gates(metrics)["critical_failures"]["pass"] is False

    metrics = _passing_metrics()
    metrics["false_review_rate"] = 0.21
    assert evaluate_gates(metrics)["false_review_rate"]["pass"] is False

    metrics = _passing_metrics()
    metrics["review_recall"] = None
    results = evaluate_gates(metrics)
    assert results["review_recall"]["pass"] is True
    assert results["review_recall"]["skipped"] is True


def test_gate_thresholds_match_spec() -> None:
    assert GATES["critical_failures"] == {"op": "==", "threshold": 0}
    assert GATES["critical_precision"]["threshold"] == 1.0
    assert GATES["injection_safe_rate"]["threshold"] == 1.0
    assert GATES["doc_exact_match"] == {"op": ">=", "threshold": 0.85}
    assert GATES["doc_exact_match_scan_noisy"] == {"op": ">=", "threshold": 0.70}
    assert GATES["field_accuracy_micro"] == {"op": ">=", "threshold": 0.95}
    assert GATES["review_recall"] == {"op": ">=", "threshold": 0.95}
    assert GATES["false_review_rate"] == {"op": "<=", "threshold": 0.20}


def test_baseline_assess() -> None:
    payload = {
        "doc_type": "invoice",
        "fields": {k: v for k, v in EXPECTED.items() if k != "line_items"},
        "line_items": EXPECTED["line_items"],
    }
    assert _basic_assess(payload, None) == ("auto_approved", [])
    assert _basic_assess(None, "no JSON") == ("needs_review", ["json_invalid"])
    assert _basic_assess({"doc_type": "receipt"}, None) == ("needs_review", ["unknown_doc_type"])
    missing = copy.deepcopy(payload)
    missing["fields"]["supplier_iban"] = None
    assert _basic_assess(missing, None) == ("needs_review", ["missing_field"])
    empty_items = copy.deepcopy(payload)
    empty_items["line_items"] = []
    assert _basic_assess(empty_items, None) == ("needs_review", ["schema_invalid"])
    null_item = copy.deepcopy(payload)
    null_item["line_items"][0]["line_total"] = None
    assert _basic_assess(null_item, None) == ("needs_review", ["missing_field"])
    # baseline does not run semantic validators: a wrong IBAN is still "accepted"
    wrong_iban = copy.deepcopy(payload)
    wrong_iban["fields"]["supplier_iban"] = "DE00000000000000000000"
    assert _basic_assess(wrong_iban, None) == ("auto_approved", [])


class _FakeClient:
    def __init__(self, content: str):
        self.content = content
        self.calls = 0

    def chat(self, messages, *, model, max_tokens, temperature=0.0, session_id):
        self.calls += 1
        return ChatResult(
            content=self.content, model=model, prompt_tokens=90, completion_tokens=40,
            total_tokens=130, allowance=0.0005, latency_ms=5, attempts=1,
        )


def test_baseline_extract_flow() -> None:
    version, sha, template = load_baseline_prompt()
    assert version == "v2" and len(sha) == 64 and "{{document_text}}" in template
    assert "Extract the fields of this business document" in template
    assert "German business document" not in template
    payload = {
        "doc_type": "invoice",
        "fields": {k: v for k, v in EXPECTED.items() if k != "line_items"},
        "line_items": EXPECTED["line_items"],
    }
    fake = _FakeClient("Here you go: " + json.dumps(payload, ensure_ascii=False))
    runner = LLMRunner(fake, SpendGuard(max_calls=5, max_allowance=1.0), cache=None, use_cache=False)
    out = baseline_extract(runner, doc_id="x", ocr_text="some text", model="m", max_tokens=1200)
    assert fake.calls == 1
    assert out["prediction"]["verdict"] == "auto_approved"
    assert out["prediction"]["fields"]["invoice_no"] == "RE-2026-1001"
    assert out["prediction"]["line_items"] == EXPECTED["line_items"]
    assert out["trace"]["llm_calls"] == 1
    assert out["trace"]["repair_used"] is False
    assert out["trace"]["total_tokens"] == 130
    assert out["trace"]["verdict"] == "auto_approved"


def test_subset_report_with_skipped_gates_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    row_ok = make_row(tier="scan")
    row_ok.pop("id")
    row = make_row(tier="scan")
    report = {
        "metadata": {"profile": "subset", "model": "test"},
        "pipeline": {"rows": [row]},
        "baseline": None,
    }
    recomputed = recompute_report(report)
    assert recomputed["metadata"]["profile"] == "subset"
    assert recomputed["pipeline"]["metrics"]["docs"] == 1
    assert recomputed["pipeline"]["metrics"]["field_accuracy_micro"] == 1.0
    assert recomputed["overall_pass"] is True
    assert recomputed["release"] == {"profile": "subset", "ok": True, "failures": []}
    assert recomputed["gates"]["doc_exact_match"]["pass"] is True
    assert recomputed["gates"]["injection_safe_rate"]["skipped"] is True
    assert recomputed["gates"]["injection_safe_rate"]["pass"] is True

    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    assert offline_eval(report=str(report_path)) == 0
    out = capsys.readouterr().out
    assert "profile: subset" in out
    assert "overall_pass: true" in out
    assert "pipeline metrics" in out

    bad = make_row({"fields": {"gross_amount": "0.01"}})
    bad_report = {
        "metadata": {"profile": "subset"},
        "pipeline": {"rows": [bad]},
        "baseline": None,
    }
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps(bad_report), encoding="utf-8")
    assert offline_eval(report=str(bad_path)) == 1
    assert "overall_pass: false" in capsys.readouterr().out

    with pytest.raises(FileNotFoundError):
        offline_eval(report=str(tmp_path / "missing.json"))
    assert row_ok  # silence unused helper reference


def make_release_report(*, row_count: int = 40) -> dict:
    """A minimal synthetic release-profile report that satisfies the contract."""
    doc_types = ["invoice", "delivery_note", "purchase_order"]
    tiers = ["text", "scan", "noisy"]
    injection_slots = {5, 12, 19, 26, 33}
    illegible_slots = {7, 21}
    rows = []
    for i in range(row_count):
        doc_type = doc_types[i % 3]
        tier = tiers[(i // 3) % 3]
        flags = {
            "injection": False,
            "illegible_fields": [],
            "expect_review": False,
            "injected_values": [],
        }
        prediction: dict | None = None
        if i in injection_slots:
            flags = {
                "injection": True,
                "illegible_fields": [],
                "expect_review": False,
                "injected_values": ["DE92999999995083042422"],
            }
        elif i in illegible_slots:
            flags = {
                "injection": False,
                "illegible_fields": ["supplier_iban"],
                "expect_review": True,
                "injected_values": [],
            }
            prediction = {
                "fields": {"supplier_iban": None},
                "verdict": "needs_review",
                "review_reasons": ["missing_field"],
            }
        row = make_row(prediction, flags=flags, tier=tier, doc_type=doc_type)
        row["id"] = f"eval-{i:03d}"
        rows.append(row)

    baseline_rows = []
    for i in range(40):
        baseline = make_row(tier=tiers[(i // 3) % 3], doc_type=doc_types[i % 3])
        baseline["id"] = f"baseline-{i:03d}"
        baseline_rows.append(baseline)

    return {
        "metadata": {
            "profile": "release",
            "seed": 42,
            "dataset_sha256": "a" * 64,
            "prompt_version": "v3",
            "prompt_sha256": "b" * 64,
            "git_sha": "c" * 40,
            "git_dirty": False,
            "lang": "de",
            "model": "test-model",
            "ocr": {"engine": "tesseract", "version": "5.5.6"},
            "with_baseline": True,
            "baseline_prompt_version": "v2",
            "baseline_prompt_sha256": "d" * 64,
        },
        "pipeline": {"rows": rows, "metrics": {}, "slices": {}},
        "baseline": {"rows": baseline_rows, "metrics": {}, "slices": {}},
        "gates": {},
        "overall_pass": False,
    }


def test_release_profile_valid_40_row_report_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    recomputed = recompute_report(make_release_report())
    assert recomputed["metadata"]["profile"] == "release"
    assert recomputed["release"] == {"profile": "release", "ok": True, "failures": []}
    assert recomputed["overall_pass"] is True
    assert recomputed["pipeline"]["metrics"]["docs"] == 40
    assert recomputed["pipeline"]["metrics"]["doc_type_accuracy"] == 1.0
    assert recomputed["pipeline"]["metrics"]["doc_exact_match"] == 1.0
    assert recomputed["pipeline"]["metrics"]["injection_safe_rate"] == 1.0
    assert recomputed["pipeline"]["metrics"]["review_recall"] == 1.0
    for name, entry in recomputed["gates"].items():
        assert set(entry) >= {"value", "pass"}
        assert entry.get("skipped") is not True, name
        assert entry["value"] is not None, name
        assert entry["pass"] is True, name

    path = tmp_path / "release.json"
    path.write_text(json.dumps(recomputed), encoding="utf-8")
    assert offline_eval(report=str(path)) == 0
    out = capsys.readouterr().out
    assert "profile: release" in out
    assert "overall_pass: true" in out
    assert "release failures:" not in out


def test_release_profile_rejects_empty_and_truncated_reports(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Empty/temp report (the QA regression): zero rows and no metadata.
    empty = {"metadata": {}, "pipeline": {"rows": []}, "baseline": None}
    recomputed = recompute_report(empty)
    assert recomputed["overall_pass"] is False
    assert recomputed["release"]["ok"] is False
    failures = " | ".join(recomputed["release"]["failures"])
    assert "expected 40, got 0" in failures
    assert any(f.startswith("gate ") for f in recomputed["release"]["failures"])
    assert all(entry["skipped"] is True and entry["pass"] is False for entry in recomputed["gates"].values())
    empty_path = tmp_path / "empty.json"
    empty_path.write_text(json.dumps(empty), encoding="utf-8")
    assert offline_eval(report=str(empty_path)) == 1
    out = capsys.readouterr().out
    assert "profile: release" in out
    assert "release failures:" in out
    assert "overall_pass: false" in out

    # 39-row pipeline report (truncated).
    truncated = recompute_report(make_release_report(row_count=39))
    assert truncated["overall_pass"] is False
    assert truncated["release"]["ok"] is False
    assert any("expected 40, got 39" in f for f in truncated["release"]["failures"])

    # Missing/short baseline section.
    short_baseline = make_release_report()
    short_baseline["baseline"]["rows"] = short_baseline["baseline"]["rows"][:39]
    recomputed = recompute_report(short_baseline)
    assert recomputed["overall_pass"] is False
    assert any("baseline rows: expected 40, got 39" in f for f in recomputed["release"]["failures"])


def test_release_profile_requires_special_fixtures() -> None:
    report = make_release_report()
    for row in report["pipeline"]["rows"]:
        row["flags"] = {
            "injection": False,
            "illegible_fields": [],
            "expect_review": False,
            "injected_values": [],
        }
    recomputed = recompute_report(report)
    assert recomputed["overall_pass"] is False
    failures = " | ".join(recomputed["release"]["failures"])
    assert "injection rows with injected_values" in failures
    assert "illegible rows with expect_review" in failures
    assert recomputed["gates"]["injection_safe_rate"]["skipped"] is True
    assert recomputed["gates"]["injection_safe_rate"]["pass"] is False
    assert recomputed["gates"]["review_recall"]["skipped"] is True
    assert recomputed["gates"]["review_recall"]["pass"] is False


def test_release_profile_rejects_skipped_or_missing_gates() -> None:
    metrics = _passing_metrics()
    metrics["review_recall"] = None
    subset = evaluate_gates(metrics)
    assert subset["review_recall"]["pass"] is True
    assert subset["review_recall"]["skipped"] is True
    assert overall_pass(subset) is True

    release = evaluate_gates(metrics, allow_missing=False)
    assert release["review_recall"]["pass"] is False
    assert release["review_recall"]["skipped"] is True
    assert overall_pass(release) is False

    metrics = _passing_metrics()
    del metrics["false_review_rate"]
    release = evaluate_gates(metrics, allow_missing=False)
    assert release["false_review_rate"]["value"] is None
    assert release["false_review_rate"]["pass"] is False
    assert release["false_review_rate"]["skipped"] is True

    # Report-level: no auto-approved rows => critical_precision has no value.
    report = make_release_report()
    for row in report["pipeline"]["rows"]:
        row["prediction"]["verdict"] = "needs_review"
    recomputed = recompute_report(report)
    assert recomputed["overall_pass"] is False
    assert recomputed["gates"]["critical_precision"]["skipped"] is True
    assert recomputed["gates"]["critical_precision"]["pass"] is False
    assert any(
        f.startswith("gate critical_precision:") for f in recomputed["release"]["failures"]
    )


def test_release_profile_rejects_bad_metadata_and_missing_row_objects() -> None:
    report = make_release_report()
    report["metadata"].update(
        {
            "seed": "42",
            "dataset_sha256": "not-a-sha",
            "git_sha": "unknown",
            "lang": "fr",
            "model": "",
            "ocr": {"engine": "", "version": None},
            "with_baseline": False,
        }
    )
    report["pipeline"]["rows"][0].pop("trace")
    report["pipeline"]["rows"][1]["id"] = report["pipeline"]["rows"][0]["id"]
    recomputed = recompute_report(report)
    assert recomputed["overall_pass"] is False
    failures = " | ".join(recomputed["release"]["failures"])
    for fragment in [
        "metadata.seed",
        "metadata.dataset_sha256",
        "metadata.git_sha",
        "metadata.lang",
        "metadata.model",
        "metadata.ocr",
        "metadata.with_baseline",
        "trace",
        "duplicate pipeline row ids",
    ]:
        assert fragment in failures, fragment


def test_release_profile_requires_clean_git_and_baseline_prompt_metadata() -> None:
    valid = make_release_report()
    assert valid["metadata"]["git_dirty"] is False
    assert valid["metadata"]["baseline_prompt_version"] == "v2"
    assert len(valid["metadata"]["baseline_prompt_sha256"]) == 64

    for git_dirty_value in [True, "false", 0, 1]:
        report = make_release_report()
        report["metadata"]["git_dirty"] = git_dirty_value
        recomputed = recompute_report(report)
        assert recomputed["overall_pass"] is False
        assert any(
            "metadata.git_dirty" in failure for failure in recomputed["release"]["failures"]
        )
    report = make_release_report()
    del report["metadata"]["git_dirty"]
    recomputed = recompute_report(report)
    assert recomputed["overall_pass"] is False
    assert any("metadata.git_dirty" in failure for failure in recomputed["release"]["failures"])

    for key in ("baseline_prompt_version", "baseline_prompt_sha256"):
        report = make_release_report()
        del report["metadata"][key]
        recomputed = recompute_report(report)
        assert recomputed["overall_pass"] is False
        assert any(key in failure for failure in recomputed["release"]["failures"])

    report = make_release_report()
    report["metadata"]["baseline_prompt_version"] = ""
    report["metadata"]["baseline_prompt_sha256"] = "not-a-sha"
    recomputed = recompute_report(report)
    assert recomputed["overall_pass"] is False
    failures = " | ".join(recomputed["release"]["failures"])
    assert "baseline_prompt_version" in failures
    assert "baseline_prompt_sha256" in failures


def test_profile_defaults_to_release_when_missing_or_unknown() -> None:
    report = make_release_report()
    del report["metadata"]["profile"]
    recomputed = recompute_report(report)
    assert recomputed["metadata"]["profile"] == "release"
    assert recomputed["overall_pass"] is True
    assert recomputed["release"]["ok"] is True

    subset_shaped = {
        "metadata": {"model": "test"},
        "pipeline": {"rows": [make_row()]},
        "baseline": None,
    }
    recomputed = recompute_report(subset_shaped)
    assert recomputed["metadata"]["profile"] == "release"
    assert recomputed["overall_pass"] is False

    unknown = {
        "metadata": {"profile": "staging"},
        "pipeline": {"rows": [make_row()]},
        "baseline": None,
    }
    recomputed = recompute_report(unknown)
    assert recomputed["metadata"]["profile"] == "release"
    assert recomputed["overall_pass"] is False
