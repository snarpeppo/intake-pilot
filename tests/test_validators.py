from __future__ import annotations

import copy
import unicodedata

import pytest

from intake.extract import validators as V
from intake.extract.schemas import DOC_MODELS
from intake.extract.validators import (
    REASON_CODES,
    normalize_name,
    validate_extraction,
    validate_model,
)
from intake.generate import content as C


def raw_from_row(row: dict) -> dict:
    expected = row["expected"]
    fields = {key: value for key, value in expected.items() if key != "line_items"}
    return {"doc_type": row["doc_type"], "fields": fields, "line_items": copy.deepcopy(expected["line_items"])}


def row_for(dev_dataset: dict, doc_type: str, split: str = "eval") -> dict:
    rows = dev_dataset[split]
    normal = [
        r
        for r in rows
        if r["doc_type"] == doc_type and not r["flags"]["injection"] and not r["flags"]["expect_review"]
    ]
    return normal[0]


def codes(raw: dict | None, *, parse_error: str | None = None) -> list[str]:
    return validate_extraction(raw, parse_error=parse_error).reasons


def test_all_emitted_codes_are_in_vocabulary() -> None:
    assert V.REASON_CODES == REASON_CODES
    assert "illegible_field" in REASON_CODES
    assert len(REASON_CODES) == 15


def test_all_80_ground_truth_rows_validate_clean(dev_dataset: dict) -> None:
    for row in dev_dataset["eval"] + dev_dataset["tune"]:
        outcome = validate_extraction(raw_from_row(row))
        assert outcome.ok, (row["id"], [i.format() for i in outcome.issues])
        assert outcome.reasons == []
        assert outcome.model is not None


def test_json_invalid() -> None:
    assert codes(None, parse_error="no JSON object found") == ["json_invalid"]
    assert codes(["not", "a", "dict"]) == ["json_invalid"]


def test_unknown_doc_type(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["doc_type"] = "receipt"
    assert codes(raw) == ["unknown_doc_type"]
    raw["doc_type"] = None
    assert codes(raw) == ["unknown_doc_type"]


def test_missing_field_scalar_and_line_item(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["supplier_iban"] = None
    assert codes(raw) == ["missing_field"]
    del raw["fields"]["supplier_iban"]
    assert codes(raw) == ["missing_field"]

    raw = raw_from_row(row_for(dev_dataset, "purchase_order"))
    raw["line_items"][0]["unit"] = None
    assert codes(raw) == ["missing_field"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"] = None
    assert codes(raw) == ["missing_field"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"][0]["quantity"] = None
    assert codes(raw) == ["missing_field"]


def test_missing_field_stops_semantic_checks(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["supplier_iban"] = None
    raw["fields"]["gross_amount"] = "999999.99"
    assert codes(raw) == ["missing_field"]


@pytest.mark.parametrize("bad_quantity", [0, -3, "abc"])
def test_schema_invalid_quantity(dev_dataset: dict, bad_quantity) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"][0]["quantity"] = bad_quantity
    assert codes(raw) == ["schema_invalid"]


def test_schema_invalid_unit_rows_and_description(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "purchase_order"))
    raw["line_items"][0]["unit"] = "kg"
    assert codes(raw) == ["schema_invalid"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"] = [copy.deepcopy(raw["line_items"][0]) for _ in range(7)]
    assert codes(raw) == ["schema_invalid"]

    raw = raw_from_row(row_for(dev_dataset, "delivery_note"))
    raw["line_items"] = []
    assert codes(raw) == ["schema_invalid"]

    raw = raw_from_row(row_for(dev_dataset, "delivery_note"))
    raw["line_items"] = [copy.deepcopy(raw["line_items"][0]) for _ in range(6)]
    assert codes(raw) == ["schema_invalid"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"][0]["description"] = ""
    assert codes(raw) == ["schema_invalid"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["invoice_date"] = "17.03.2026"
    assert codes(raw) == ["schema_invalid"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"] = []
    assert codes(raw) == ["schema_invalid"]


def test_lines_sum(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["net_amount"] = "0.01"
    assert codes(raw) == ["gross", "lines_sum", "vat"]


def test_line_total(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "purchase_order"))
    raw["line_items"][0]["line_total"] = "999999.99"
    found = codes(raw)
    assert "line_total" in found
    assert "lines_sum" in found


def test_vat_and_gross(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["vat_amount"] = "0.01"
    assert codes(raw) == ["gross", "vat"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["gross_amount"] = "0.01"
    assert codes(raw) == ["gross"]


def test_vat_rate_maps_to_party(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["vat_rate"] = "0.07"
    assert codes(raw) == ["party"]
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["currency"] = "USD"
    assert codes(raw) == ["party"]


def test_iban_rules(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    iban = raw["fields"]["supplier_iban"]
    raw["fields"]["supplier_iban"] = iban[:-1] + ("0" if iban[-1] != "0" else "1")
    assert codes(raw) == ["iban"]
    raw["fields"]["supplier_iban"] = "DE123"
    assert codes(raw) == ["iban"]
    # spaces and lowercase are tolerated
    grouped = " ".join(iban[i : i + 4] for i in range(0, len(iban), 4)).lower()
    raw["fields"]["supplier_iban"] = grouped
    assert codes(raw) == []


def test_vat_id_rules(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["supplier_vat_id"] = "DE123456789"
    assert codes(raw) == ["vat_id"]
    raw["fields"]["supplier_vat_id"] = "DE12345678"
    assert codes(raw) == ["vat_id"]
    raw["fields"]["supplier_vat_id"] = " " + V.TENANT_VAT_ID.lower() + " "
    assert codes(raw) == []

    po_raw = raw_from_row(row_for(dev_dataset, "purchase_order"))
    po_raw["fields"]["buyer_vat_id"] = "DE123456789"
    assert codes(po_raw) == ["vat_id"]
    other = C.build_vat_id("87654321")
    assert other != V.TENANT_VAT_ID
    po_raw["fields"]["buyer_vat_id"] = other
    assert codes(po_raw) == ["party"]


def test_date_year_range(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["invoice_date"] = "2031-01-05"
    assert codes(raw) == ["date"]
    raw["fields"]["invoice_date"] = "2019-12-31"
    assert codes(raw) == ["date"]
    raw["fields"]["invoice_date"] = "2020-01-01"
    assert codes(raw) == []


def test_doc_no_rules(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["invoice_no"] = "LS-2026-1001"
    assert codes(raw) == ["doc_no"]

    ddl = raw_from_row(row_for(dev_dataset, "delivery_note"))
    ddl["fields"]["related_order_no"] = "RE-2026-1001"
    assert codes(ddl) == ["doc_no"]

    po = raw_from_row(row_for(dev_dataset, "purchase_order"))
    po["fields"]["po_no"] = "PO-26-1001"
    assert codes(po) == ["doc_no"]


def test_total_quantity(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "delivery_note"))
    raw["fields"]["total_quantity"] = "999"
    assert codes(raw) == ["total_quantity"]


def test_party_rules_and_normalization(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["supplier_name"] = "Unbekannte Firma GmbH"
    assert codes(raw) == ["party"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["buyer_name"] = "Andere GmbH"
    assert codes(raw) == ["party"]

    # normalization: casefold, whitespace collapse, Unicode NFC
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    original_buyer = raw["fields"]["buyer_name"]
    nfd_buyer = unicodedata.normalize("NFD", original_buyer)
    assert nfd_buyer != original_buyer
    raw["fields"]["buyer_name"] = "  " + nfd_buyer.lower().replace(" ", "   ") + " "
    assert codes(raw) == []

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["supplier_name"] = "  " + raw["fields"]["supplier_name"].lower() + " "
    assert codes(raw) == []
    assert normalize_name("  Muster   Sanitärtechnik\tGmbH ") == "muster sanitärtechnik gmbh"


def test_multiple_semantic_errors_are_all_collected(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["supplier_iban"] = "DE0012345678901234567890"
    raw["fields"]["gross_amount"] = "0.01"
    raw["fields"]["supplier_name"] = "Niemand AG"
    assert codes(raw) == ["gross", "iban", "party"]


def test_iban_and_vat_roundtrip_helpers() -> None:
    for account in ("0000000001", "1234567890", "9999999999"):
        iban = C.build_iban(C.BLZ + account)
        assert V.iban_is_valid(iban)
        assert V.iban_is_valid(" ".join(iban[i : i + 4] for i in range(0, 22, 4)).lower())
        corrupted = iban[:13] + ("0" if iban[13] != "0" else "1") + iban[14:]
        assert not V.iban_is_valid(corrupted)
    for first8 in ("12345678", "87654321", "00000000", "99999999"):
        vat = C.build_vat_id(first8)
        assert V.vat_id_is_valid(vat)
        corrupted = vat[:-1] + str((int(vat[-1]) + 1) % 10)
        assert not V.vat_id_is_valid(corrupted)
    assert not V.iban_is_valid("AT611904300234573201")
    assert not V.vat_id_is_valid("DE12345678")
    assert not V.vat_id_is_valid("ATU12345678")


def test_generator_and_validator_domain_constants_agree() -> None:
    assert tuple(s.name for s in C.SUPPLIERS) == V.KNOWN_SUPPLIERS
    assert C.BUYER_NAME == V.BUYER_NAME
    assert C.BUYER_VAT_ID == V.TENANT_VAT_ID
    assert set(DOC_MODELS) == {"invoice", "delivery_note", "purchase_order"}


def test_validate_model_directly(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "delivery_note")
    raw = raw_from_row(row)
    outcome = validate_extraction(raw)
    model = outcome.model
    assert model is not None
    assert validate_model("delivery_note", model) == []
