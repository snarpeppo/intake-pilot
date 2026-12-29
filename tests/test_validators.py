from __future__ import annotations

import copy
import unicodedata

import pytest

from intake.extract import validators as V
from intake.extract.schemas import DOC_MODELS
from intake.extract.validators import (
    REASON_CODES,
    ValidationOutcome,
    contract_parts,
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


def test_all_ground_truth_rows_validate_clean(dev_dataset: dict) -> None:
    rows = dev_dataset["eval"] + dev_dataset["tune"]
    assert len(rows) == 82
    for row in rows:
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


@pytest.mark.parametrize(
    "bad_date",
    [
        "2026-02-14T00:00:00",
        1771027200,
        "2026-2-14",
        "2026-02-30",
        "٢٠٢٦-٠٢-١٤",
        "2026-02-14 ",
    ],
)
def test_schema_invalid_date_strict_string(dev_dataset: dict, bad_date) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["invoice_date"] = bad_date
    assert codes(raw) == ["schema_invalid"]


@pytest.mark.parametrize(
    "bad_decimal",
    [
        6356.09,
        6356,
        True,
        "1e2",
        "1E+999999",
        "9" * 30,
        "-1.00",
        "06356.09",
        "6356.09000",
        "6356,09",
        "1_000",
        "+1",
        "NaN",
        "Infinity",
        "  ",
        {"value": "1.00"},
        ["1.00"],
    ],
)
def test_schema_invalid_decimal_strict_string_grammar(dev_dataset: dict, bad_decimal) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["net_amount"] = bad_decimal
    assert codes(raw) == ["schema_invalid"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"][0]["quantity"] = bad_decimal
    assert codes(raw) == ["schema_invalid"]


def test_decimal_trims_whitespace_and_preserves_trailing_zeros(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["net_amount"] = " " + raw["fields"]["net_amount"] + " "
    assert codes(raw) == []
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"][0]["quantity"] = "7.00"
    outcome = validate_extraction(raw)
    assert outcome.ok
    fields, line_items = contract_parts(outcome, raw)
    assert line_items[0]["quantity"] == "7.00"
    assert fields["net_amount"] == raw_from_row(row_for(dev_dataset, "invoice"))["fields"]["net_amount"]


def test_line_item_not_object_is_schema_invalid(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"][0] = "not an object"
    assert codes(raw) == ["schema_invalid"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"][0] = None
    assert codes(raw) == ["schema_invalid"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"] = None
    assert codes(raw) == ["missing_field"]


def test_description_whitespace_only_is_schema_invalid(dev_dataset: dict) -> None:
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"][0]["description"] = "   \t  "
    assert codes(raw) == ["schema_invalid"]

    raw = raw_from_row(row_for(dev_dataset, "delivery_note"))
    raw["line_items"][0]["description"] = "\u00a0"
    assert codes(raw) == ["schema_invalid"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["line_items"][0]["description"] = "  Beibehaltener Text  "
    outcome = validate_extraction(raw)
    assert outcome.ok
    fields, line_items = contract_parts(outcome, raw)
    assert line_items[0]["description"] == "  Beibehaltener Text  "


def test_unicode_digits_fail_cleanly(dev_dataset: dict) -> None:
    arabic = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
    fullwidth = str.maketrans("0123456789", "０１２３４５６７８９")

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["invoice_no"] = "RE-2026-1512".translate(fullwidth)
    assert codes(raw) == ["doc_no"]

    delivery = raw_from_row(row_for(dev_dataset, "delivery_note"))
    delivery["fields"]["delivery_note_no"] = delivery["fields"]["delivery_note_no"].translate(arabic)
    assert codes(delivery) == ["doc_no"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["supplier_iban"] = raw["fields"]["supplier_iban"].translate(arabic)
    assert codes(raw) == ["iban"]

    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["supplier_vat_id"] = raw["fields"]["supplier_vat_id"].translate(arabic)
    assert codes(raw) == ["vat_id"]


def test_supplier_master_matches_generated_content() -> None:
    expected = {normalize_name(s.name): (s.vat_id, s.iban) for s in C.SUPPLIERS}
    assert V.SUPPLIER_MASTER == expected
    assert len(expected) == 6
    assert set(V.SUPPLIER_MASTER) == {normalize_name(name) for name in V.KNOWN_SUPPLIERS}


def test_supplier_ids_must_match_master(dev_dataset: dict) -> None:
    alpha, beta = C.SUPPLIERS[0], C.SUPPLIERS[1]
    raw = raw_from_row(row_for(dev_dataset, "invoice"))
    raw["fields"]["supplier_name"] = alpha.name
    raw["fields"]["supplier_vat_id"] = alpha.vat_id
    raw["fields"]["supplier_iban"] = alpha.iban
    assert codes(raw) == []

    # Valid checksums from another known supplier are rejected.
    raw["fields"]["supplier_vat_id"] = beta.vat_id
    raw["fields"]["supplier_iban"] = beta.iban
    outcome = validate_extraction(raw)
    assert outcome.reasons == ["iban", "vat_id"]
    assert outcome.ok is False
    mismatch_fields = {issue.field for issue in outcome.issues if "master data" in issue.message}
    assert mismatch_fields == {"supplier_iban", "supplier_vat_id"}

    # Normalization still matches the master data.
    raw["fields"]["supplier_vat_id"] = " " + alpha.vat_id.lower() + " "
    raw["fields"]["supplier_iban"] = " ".join(
        alpha.iban[i : i + 4] for i in range(0, len(alpha.iban), 4)
    ).lower()
    assert codes(raw) == []


def test_validate_extraction_never_raises_on_hostile_payloads(dev_dataset: dict) -> None:
    base = raw_from_row(row_for(dev_dataset, "invoice"))
    hostile: list[object] = [
        None,
        [],
        "not json",
        42,
        {"doc_type": ["invoice"], "fields": {}, "line_items": []},
        {"doc_type": {"x": 1}, "fields": {}, "line_items": []},
    ]
    variations: list[tuple[str, object]] = [
        ("net_amount", "9" * 10000),
        ("net_amount", "1E+999999"),
        ("net_amount", "NaN"),
        ("net_amount", "-Infinity"),
        ("net_amount", 10**50),
        ("net_amount", True),
        ("net_amount", {"nested": {"deep": ["1.00"]}}),
        ("invoice_date", 10**30),
        ("invoice_date", {"$date": "2026-02-14"}),
        ("invoice_no", {"nested": {"deep": True}}),
        ("supplier_name", ["Alpha Rohrtechnik GmbH"]),
        ("currency", {"code": "EUR"}),
    ]
    for field, value in variations:
        raw = copy.deepcopy(base)
        raw["fields"][field] = value
        hostile.append(raw)
    line_item_variations: list[object] = [
        ["not-an-object"],
        [None],
        [{"description": {"nested": True}, "quantity": "1", "unit_price": "1.00", "line_total": "1.00"}],
        [
            {
                "description": "x",
                "quantity": {"nested": "1"},
                "unit_price": ["1.00"],
                "line_total": "1.00",
            }
        ],
        [
            {
                "description": "x",
                "quantity": "9" * 5000,
                "unit_price": "9" * 5000,
                "line_total": "9" * 5000,
            }
        ],
    ]
    for items in line_item_variations:
        raw = copy.deepcopy(base)
        raw["line_items"] = items
        hostile.append(raw)
    for raw in hostile:
        outcome = validate_extraction(raw)
        assert isinstance(outcome, ValidationOutcome)
        assert isinstance(outcome.reasons, list)
        assert outcome.reasons == sorted(set(outcome.reasons))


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
    master_vat, _ = V.SUPPLIER_MASTER[normalize_name(raw["fields"]["supplier_name"])]
    raw["fields"]["supplier_vat_id"] = " " + master_vat.lower() + " "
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
