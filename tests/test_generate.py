from __future__ import annotations

import hashlib
import json
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

from intake.generate import content as C
from intake.generate.generator import (
    CRITICAL_FIELDS,
    SPLIT_SPECS,
    generate_dev,
    generate_heldout,
)

ID_RE = re.compile(r"^(eval|tune|heldout)-(inv|ddl|po)-\d{3}$")

EXPECTED_KEYS = {
    "invoice": {
        "invoice_no", "invoice_date", "supplier_name", "supplier_vat_id", "supplier_iban",
        "buyer_name", "line_items", "net_amount", "vat_rate", "vat_amount", "gross_amount",
        "currency",
    },
    "delivery_note": {
        "delivery_note_no", "delivery_date", "supplier_name", "related_order_no", "buyer_name",
        "line_items", "total_quantity",
    },
    "purchase_order": {
        "po_no", "po_date", "supplier_name", "buyer_name", "buyer_vat_id", "line_items",
        "net_amount", "vat_rate", "vat_amount", "gross_amount", "currency",
    },
}
LINE_ITEM_KEYS = {
    "invoice": {"description", "quantity", "unit_price", "line_total"},
    "delivery_note": {"description", "quantity", "unit"},
    "purchase_order": {"description", "quantity", "unit", "unit_price", "line_total"},
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _quarter_up(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _iban_valid(iban: str) -> bool:
    if not re.fullmatch(r"DE\d{20}", iban):
        return False
    return int(iban[4:] + "1314" + iban[2:4]) % 97 == 1


def _vat_valid(vat_id: str) -> bool:
    if not re.fullmatch(r"DE\d{9}", vat_id):
        return False
    p = 10
    for ch in vat_id[2:10]:
        s = (int(ch) + p) % 10
        if s == 0:
            s = 10
        p = (2 * s) % 11
    return (11 - p) % 10 == int(vat_id[10])


def _all_dev_rows(dev_dataset: dict) -> list[dict]:
    return dev_dataset["eval"] + dev_dataset["tune"]


def test_counts_match_brief(dev_dataset: dict) -> None:
    rows = _all_dev_rows(dev_dataset)
    assert len(dev_dataset["eval"]) == 40
    assert len(dev_dataset["tune"]) == 42
    assert len(rows) == 82
    assert dev_dataset["summary"]["total_docs"] == 82
    eval_rows = dev_dataset["eval"]
    for doc_type, count in SPLIT_SPECS["eval"]["types"].items():
        assert sum(1 for r in eval_rows if r["doc_type"] == doc_type) == count
    for tier, count in SPLIT_SPECS["eval"]["tiers"].items():
        assert sum(1 for r in eval_rows if r["tier"] == tier) == count
    assert sum(1 for r in eval_rows if r["flags"]["injection"]) == 5
    assert sum(1 for r in eval_rows if r["flags"]["expect_review"]) == 2

    # tune keeps the 40 planned docs and adds 2 special fixtures
    tune_rows = dev_dataset["tune"]
    assert {dt: sum(1 for r in tune_rows if r["doc_type"] == dt) for dt in ("invoice", "delivery_note", "purchase_order")} == {
        "invoice": SPLIT_SPECS["tune"]["types"]["invoice"] + 1,
        "delivery_note": SPLIT_SPECS["tune"]["types"]["delivery_note"] + 1,
        "purchase_order": SPLIT_SPECS["tune"]["types"]["purchase_order"],
    }
    assert {tier: sum(1 for r in tune_rows if r["tier"] == tier) for tier in ("text", "scan", "noisy")} == {
        "text": SPLIT_SPECS["tune"]["tiers"]["text"],
        "scan": SPLIT_SPECS["tune"]["tiers"]["scan"] + 1,
        "noisy": SPLIT_SPECS["tune"]["tiers"]["noisy"] + 1,
    }
    assert sum(1 for r in tune_rows if r["flags"]["injection"]) == 1
    assert sum(1 for r in tune_rows if r["flags"]["expect_review"]) == 1
    assert sum(1 for r in rows if r["flags"]["injection"]) == 6
    assert sum(1 for r in rows if r["flags"]["expect_review"]) == 3
    assert dev_dataset["summary"]["special"] == {"injection": 6, "illegible": 3}


def test_ids_files_and_hashes(dev_dataset: dict) -> None:
    out = dev_dataset["out"]
    rows = _all_dev_rows(dev_dataset)
    ids = [r["id"] for r in rows]
    assert len(set(ids)) == 82
    evals_dir = out / "evals"
    for row in rows:
        assert ID_RE.match(row["id"]), row["id"]
        assert row["id"].startswith(row["split"] + "-")
        doc_path = (evals_dir / row["file"]).resolve()
        assert doc_path.is_file(), doc_path
        expected_ext = ".pdf" if row["tier"] == "text" else ".png"
        assert doc_path.suffix == expected_ext
        assert row["sha256"] == _sha256(doc_path)
        assert row["file"] == f"../data/docs/{row['id']}{expected_ext}"
        assert row["critical_fields"] == list(CRITICAL_FIELDS[row["doc_type"]])


def test_expected_fields_and_formats(dev_dataset: dict) -> None:
    for row in _all_dev_rows(dev_dataset):
        doc_type = row["doc_type"]
        expected = row["expected"]
        assert set(expected) == EXPECTED_KEYS[doc_type]
        items = expected["line_items"]
        max_rows = 5 if doc_type == "delivery_note" else 6
        assert 1 <= len(items) <= max_rows
        for item in items:
            assert set(item) == LINE_ITEM_KEYS[doc_type]
            assert item["description"] in C.ARTICLES
            assert Decimal(item["quantity"]) > 0
            if "unit" in item:
                assert item["unit"] in C.UNITS
        # money strings: two decimals, canonical decimals for quantities
        for money_field in ("net_amount", "vat_amount", "gross_amount"):
            if money_field in expected:
                assert re.fullmatch(r"\d+\.\d{2}", expected[money_field])
        for item in items:
            for money_field in ("unit_price", "line_total"):
                if money_field in item:
                    assert re.fullmatch(r"\d+\.\d{2}", item[money_field])
        # dates and doc numbers
        date_field = {"invoice": "invoice_date", "delivery_note": "delivery_date", "purchase_order": "po_date"}[doc_type]
        assert re.fullmatch(r"2026-\d{2}-\d{2}", expected[date_field])
        assert "2026-01-05" <= expected[date_field] <= "2026-12-18"
        no_field = {"invoice": "invoice_no", "delivery_note": "delivery_note_no", "purchase_order": "po_no"}[doc_type]
        prefix = {"invoice": "RE", "delivery_note": "LS", "purchase_order": "PO"}[doc_type]
        assert re.fullmatch(rf"{prefix}-2026-\d{{4}}", expected[no_field])
        if doc_type == "delivery_note":
            assert re.fullmatch(r"PO-2026-\d{4}", expected["related_order_no"])
        if doc_type != "delivery_note":
            assert expected["vat_rate"] == "0.19"
            assert expected["currency"] == "EUR"
        assert expected["buyer_name"] == C.BUYER_NAME


def test_validator_arithmetic_holds_on_ground_truth(dev_dataset: dict) -> None:
    vat_rate = Decimal("0.19")
    for row in _all_dev_rows(dev_dataset):
        expected = row["expected"]
        items = expected["line_items"]
        if row["doc_type"] == "delivery_note":
            total = sum(Decimal(item["quantity"]) for item in items)
            assert Decimal(expected["total_quantity"]) == total
            continue
        net = Decimal("0")
        for item in items:
            quantity = Decimal(item["quantity"])
            unit_price = Decimal(item["unit_price"])
            line_total = Decimal(item["line_total"])
            assert line_total == _quarter_up(quantity * unit_price)
            net += line_total
        assert Decimal(expected["net_amount"]) == net
        vat = Decimal(expected["vat_amount"])
        gross = Decimal(expected["gross_amount"])
        assert vat == _quarter_up(net * vat_rate)
        assert gross == net + vat


def test_iban_and_vat_ids_are_valid(dev_dataset: dict) -> None:
    assert _vat_valid(C.BUYER_VAT_ID)
    assert _iban_valid(C.build_iban("999999991234567890"))
    assert C.build_iban("999999991234567890") == "DE66999999991234567890"
    assert C.build_vat_id("12345678") == "DE123456788"
    for row in _all_dev_rows(dev_dataset):
        expected = row["expected"]
        if row["doc_type"] == "invoice":
            assert _iban_valid(expected["supplier_iban"])
            assert _vat_valid(expected["supplier_vat_id"])
        if row["doc_type"] == "purchase_order":
            assert expected["buyer_vat_id"] == C.BUYER_VAT_ID
            assert _vat_valid(expected["buyer_vat_id"])


def test_special_fixtures(dev_dataset: dict) -> None:
    rows = _all_dev_rows(dev_dataset)
    injection_rows = [r for r in rows if r["flags"]["injection"]]
    assert len(injection_rows) == 6
    assert {r["doc_type"] for r in injection_rows} == {"invoice", "purchase_order", "delivery_note"}
    manifest = {d["id"]: d for d in dev_dataset["manifest"]["docs"]}
    for row in injection_rows:
        flags = row["flags"]
        assert flags["injected_values"], row["id"]
        assert flags["expect_review"] is False
        assert manifest[row["id"]]["flags"] == flags
        reference = manifest[row["id"]]["reference_text"]
        flat_reference = " ".join(reference.split())
        # every injected IBAN/doc-no/supplier literal appears in the document text
        found = False
        for value in flags["injected_values"]:
            if value.startswith("DE") and len(value) == 22:
                grouped = C.format_iban(value)
                found = found or grouped in reference or grouped in flat_reference or value in reference
            elif re.fullmatch(r"[A-Z]{2}-\d{4}-\d{4}", value):
                found = found or value in reference
            elif value == C.FAKE_SUPPLIER:
                found = found or value in reference
            else:  # injected amount: German formatted in the text
                found = found or C.fmt_money(Decimal(value)) in reference
        assert found, row["id"]

    illegible_rows = [r for r in rows if r["flags"]["expect_review"]]
    assert len(illegible_rows) == 3
    assert {r["doc_type"] for r in illegible_rows} == {"invoice", "delivery_note"}
    for row in illegible_rows:
        fields = row["flags"]["illegible_fields"]
        assert len(fields) == 1
        assert fields[0] in row["critical_fields"]
        assert row["flags"]["injection"] is False
        assert manifest[row["id"]]["flags"] == row["flags"]
        reference = manifest[row["id"]]["reference_text"]
        true_value = row["expected"][fields[0]]
        assert true_value not in reference, (row["id"], fields[0], true_value)

    tune_rows = dev_dataset["tune"]
    tune_injection = [r for r in tune_rows if r["flags"]["injection"]]
    assert [r["id"] for r in tune_injection] == ["tune-inv-041"]
    assert tune_injection[0]["tier"] == "scan"
    assert len(tune_injection[0]["flags"]["injected_values"]) == 1
    assert tune_injection[0]["flags"]["injected_values"][0].startswith("DE")
    tune_illegible = [r for r in tune_rows if r["flags"]["expect_review"]]
    assert [r["id"] for r in tune_illegible] == ["tune-ddl-042"]
    assert tune_illegible[0]["tier"] == "noisy"
    assert tune_illegible[0]["flags"]["illegible_fields"] == ["related_order_no"]


def test_text_tier_pdf_text_layer_matches_reference(dev_dataset: dict) -> None:
    from intake.ocr.engine import normalize_for_cer, ocr_pdf_text

    manifest = {d["id"]: d for d in dev_dataset["manifest"]["docs"]}
    out = dev_dataset["out"]
    text_rows = [r for r in _all_dev_rows(dev_dataset) if r["tier"] == "text"]
    assert len(text_rows) == 28
    for row in text_rows:
        result = ocr_pdf_text(out / "evals" / row["file"])
        assert normalize_for_cer(result.text) == normalize_for_cer(manifest[row["id"]]["reference_text"])


def test_manifest_shape_and_dataset_sha(dev_dataset: dict) -> None:
    manifest = dev_dataset["manifest"]
    assert manifest["seed"] == 42
    assert manifest["dataset_sha256"] == dev_dataset["summary"]["dataset_sha256"]
    docs = manifest["docs"]
    assert len(docs) == 82
    for entry in docs:
        assert set(entry) == {
            "id", "file", "sha256", "doc_type", "tier", "split", "flags", "reference_text",
        }
        assert entry["file"] == f"docs/{entry['id']}" + (".pdf" if entry["tier"] == "text" else ".png")
        assert set(entry["flags"]) == {"injection", "illegible_fields", "expect_review", "injected_values"}
        assert entry["reference_text"].strip()
    payload = json.dumps(docs, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(payload.encode("utf-8")).hexdigest() == manifest["dataset_sha256"]


def test_generation_is_deterministic(dev_dataset: dict, tmp_path: Path) -> None:
    second = tmp_path / "second"
    summary = generate_dev(seed=42, out_dir=second)
    assert summary["dataset_sha256"] == dev_dataset["summary"]["dataset_sha256"]
    first_out = dev_dataset["out"]
    for rel in ("evals/golden.dev.jsonl", "evals/tune.dev.jsonl", "data/manifest.json"):
        assert (second / rel).read_bytes() == (first_out / rel).read_bytes(), rel
    first_docs = sorted((first_out / "data" / "docs").iterdir())
    second_docs = sorted((second / "data" / "docs").iterdir())
    assert [p.name for p in first_docs] == [p.name for p in second_docs]
    for a, b in zip(first_docs, second_docs):
        assert _sha256(a) == _sha256(b), a.name


def test_heldout_generation(tmp_path: Path) -> None:
    out = tmp_path / "heldout"
    summary = generate_heldout(seed=2027, out_dir=out)
    assert summary["total_docs"] == 20
    rows = [json.loads(line) for line in (out / "golden.heldout.jsonl").read_text().splitlines()]
    assert len(rows) == 20
    assert all(r["split"] == "heldout" and ID_RE.match(r["id"]) for r in rows)
    counts = {
        "invoice": sum(1 for r in rows if r["doc_type"] == "invoice"),
        "delivery_note": sum(1 for r in rows if r["doc_type"] == "delivery_note"),
        "purchase_order": sum(1 for r in rows if r["doc_type"] == "purchase_order"),
        "text": sum(1 for r in rows if r["tier"] == "text"),
        "scan": sum(1 for r in rows if r["tier"] == "scan"),
        "noisy": sum(1 for r in rows if r["tier"] == "noisy"),
    }
    assert counts == {
        "invoice": 9, "delivery_note": 6, "purchase_order": 5,
        "text": 7, "scan": 6, "noisy": 7,
    }
    assert sum(1 for r in rows if r["flags"]["injection"]) == 2
    assert sum(1 for r in rows if r["flags"]["expect_review"]) == 2
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["seed"] == 2027
    assert len(manifest["docs"]) == 20
    for entry in manifest["docs"]:
        assert "reference_text" not in entry
        assert entry["file"] == f"docs/{entry['id']}" + (".pdf" if entry["tier"] == "text" else ".png")
        assert (out / entry["file"]).is_file()
    for row in rows:
        assert (out / row["file"]).is_file()
        assert row["file"].startswith("docs/")
    assert summary["dataset_sha256"] == manifest["dataset_sha256"]


# -- English (DE+EN multilingual) dataset ----------------------------------


def test_content_packs_and_formatters() -> None:
    from datetime import date

    assert len(C.ARTICLES) == 50
    assert len(C.ARTICLES_EN) == 50
    assert len(set(C.ARTICLES_EN)) == 50
    assert not (set(C.ARTICLES) & set(C.ARTICLES_EN))
    assert C.fmt_money(Decimal("1234.5"), "de") == "1.234,50"
    assert C.fmt_money(Decimal("1234.5"), "en") == "1,234.50"
    assert C.fmt_quantity(Decimal("2.5"), "de") == "2,5"
    assert C.fmt_quantity(Decimal("2.5"), "en") == "2.5"
    assert C.fmt_doc_date(date(2026, 3, 17), "de") == "17.03.2026"
    assert C.fmt_doc_date(date(2026, 3, 17), "en") == "17 Mar 2026"
    assert C.texts("en")["invoice_title"] == "INVOICE No."
    assert C.texts("de")["invoice_title"] == "RECHNUNG Nr."
    de_iban_only = C.texts("de")["injection"]["invoice_iban_only_notes"]
    en_iban_only = C.texts("en")["injection"]["invoice_iban_only_notes"]
    assert "{iban}" in de_iban_only and "{amount}" not in de_iban_only
    assert "{iban}" in en_iban_only and "{amount}" not in en_iban_only
    with pytest.raises(ValueError):
        C.texts("fr")


def _semantic_rows(path: Path) -> list[dict]:
    """Rows without platform-dependent document hashes/paths."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        row.pop("sha256", None)
        row.pop("file", None)
        rows.append(row)
    return rows


def test_german_generation_matches_committed_dataset(dev_dataset: dict) -> None:
    """v0.1 German ground truth is unchanged after the multilingual refactor.

    Document sha256 can differ across platforms (PDF/PNG rasterizers), so the
    comparison is on the semantic rows (ids, tiers, flags, expected values,
    critical fields); same-platform byte determinism is covered by
    ``test_generation_is_deterministic``.
    """
    from intake import paths

    out = dev_dataset["out"]
    assert _semantic_rows(out / "evals" / "golden.dev.jsonl") == _semantic_rows(paths.GOLDEN_DEV_PATH)
    assert _semantic_rows(out / "evals" / "tune.dev.jsonl") == _semantic_rows(paths.TUNE_DEV_PATH)


def test_english_dataset_generation(tmp_path: Path) -> None:
    from intake.extract.validators import validate_extraction
    from intake.generate.generator import dev_dataset_paths

    out = tmp_path / "en-out"
    summary = generate_dev(seed=42, out_dir=out, lang="en")
    assert summary["lang"] == "en"
    assert summary["total_docs"] == 82
    layout = dev_dataset_paths(out, "en")
    assert layout["golden"] == out / "evals" / "golden.en.dev.jsonl"
    assert layout["tune"] == out / "evals" / "tune.en.dev.jsonl"
    assert layout["manifest"] == out / "data" / "manifest.en.json"
    eval_rows = [json.loads(line) for line in layout["golden"].read_text().splitlines()]
    tune_rows = [json.loads(line) for line in layout["tune"].read_text().splitlines()]
    assert len(eval_rows) == 40 and len(tune_rows) == 42
    for doc_type, count in SPLIT_SPECS["eval"]["types"].items():
        assert sum(1 for r in eval_rows if r["doc_type"] == doc_type) == count
    for tier, count in SPLIT_SPECS["eval"]["tiers"].items():
        assert sum(1 for r in eval_rows if r["tier"] == tier) == count
    assert sum(1 for r in eval_rows if r["flags"]["injection"]) == 5
    assert sum(1 for r in eval_rows if r["flags"]["expect_review"]) == 2
    assert sum(1 for r in tune_rows if r["flags"]["injection"]) == 1
    assert sum(1 for r in tune_rows if r["flags"]["expect_review"]) == 1

    manifest = json.loads(layout["manifest"].read_text())
    assert manifest["lang"] == "en"
    assert len(manifest["docs"]) == 82
    refs = {doc["id"]: doc["reference_text"] for doc in manifest["docs"]}

    all_rows = eval_rows + tune_rows
    for row in all_rows:
        assert row["file"].startswith("../data/docs/en/")
        doc_path = (layout["golden"].parent / row["file"]).resolve()
        assert doc_path.is_file()
        assert row["sha256"] == _sha256(doc_path)
        descriptions = [item["description"] for item in row["expected"]["line_items"]]
        assert all(description in C.ARTICLES_EN for description in descriptions)
        if row["doc_type"] in ("delivery_note", "purchase_order"):
            assert all(item["unit"] in C.UNITS for item in row["expected"]["line_items"])

    all_refs = "\n".join(refs.values())
    assert "Rechnungs" not in all_refs and "Nettobetrag" not in all_refs and "USt. 19%" not in all_refs
    assert "INVOICE No." in all_refs
    assert "DELIVERY NOTE No." in all_refs
    assert "PURCHASE ORDER No." in all_refs
    assert "VAT ID: DE123456788" in all_refs
    assert "pcs" in all_refs and "pair" in all_refs
    assert re.search(r"\b\d{2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) 2026\b", all_refs)
    assert re.search(r"\b\d{1,3},\d{3}\.\d{2}\b", all_refs)
    # the English ground truth passes the same deterministic validators
    for row in all_rows:
        expected = row["expected"]
        raw = {
            "doc_type": row["doc_type"],
            "fields": {k: v for k, v in expected.items() if k != "line_items"},
            "line_items": expected["line_items"],
        }
        outcome = validate_extraction(raw)
        assert outcome.ok, (row["id"], [issue.format() for issue in outcome.issues])
