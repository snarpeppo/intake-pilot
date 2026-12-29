from __future__ import annotations

import json

import pytest

from intake.extract.validators import (
    contract_parts,
    iban_is_valid,
    vat_id_is_valid,
    validate_extraction,
)
from intake import paths

VECTORS = json.loads(paths.VALIDATION_VECTORS_PATH.read_text(encoding="utf-8"))


def test_validation_vectors_file_shape() -> None:
    assert VECTORS["version"] == 1
    assert len(VECTORS["payload_cases"]) >= 25
    assert len(VECTORS["iban_checks"]) >= 5
    assert len(VECTORS["vat_id_checks"]) >= 5
    names = [case["name"] for case in VECTORS["payload_cases"]]
    assert len(names) == len(set(names))
    # every reason code in the contract vocabulary appears at least once
    emitted = {code for case in VECTORS["payload_cases"] for code in case["reasons"]}
    assert {
        "unknown_doc_type", "missing_field", "schema_invalid", "line_total", "lines_sum",
        "vat", "gross", "iban", "vat_id", "date", "doc_no", "total_quantity", "party",
    } <= emitted
    assert len(VECTORS["output_cases"]) >= 5
    output_names = [case["name"] for case in VECTORS["output_cases"]]
    assert len(output_names) == len(set(output_names))


@pytest.mark.parametrize("case", VECTORS["payload_cases"], ids=lambda c: c["name"])
def test_payload_cases_match_python_validators(case: dict) -> None:
    outcome = validate_extraction(case["raw"])
    assert outcome.reasons == case["reasons"], [issue.format() for issue in outcome.issues]
    assert outcome.ok == (case["reasons"] == [])


@pytest.mark.parametrize("case", VECTORS["output_cases"], ids=lambda c: c["name"])
def test_output_cases_match_contract_parts(case: dict) -> None:
    outcome = validate_extraction(case["raw"])
    fields, line_items = contract_parts(outcome, case["raw"])
    assert fields == case["fields"], case["name"]
    assert line_items == case["line_items"], case["name"]


@pytest.mark.parametrize("check", VECTORS["iban_checks"], ids=lambda c: c["value"])
def test_iban_vectors(check: dict) -> None:
    assert iban_is_valid(check["value"]) is check["valid"]


@pytest.mark.parametrize("check", VECTORS["vat_id_checks"], ids=lambda c: c["value"])
def test_vat_id_vectors(check: dict) -> None:
    assert vat_id_is_valid(check["value"]) is check["valid"]
