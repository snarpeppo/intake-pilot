"""Deterministic validators (docs/SPEC.md §5).

The verdict is computed here, never by the model. Stage order:
JSON parse → doc_type → missing fields → Pydantic schema → semantic validators.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import ValidationError

from intake.extract.schemas import (
    DOC_MODELS,
    REQUIRED_ITEM_FIELDS,
    REQUIRED_SCALARS,
    DocModel,
)

VAT_RATE = Decimal("0.19")
TENANT_VAT_ID = "DE123456788"
BUYER_NAME = "Muster Sanitärtechnik GmbH"
KNOWN_SUPPLIERS: tuple[str, ...] = (
    "Alpha Rohrtechnik GmbH",
    "Beta Armaturen AG",
    "Gamma Werkzeuge GmbH",
    "Delta Dichtungen GmbH",
    "Epsilon Stahl GmbH",
    "Zeta Heiztechnik GmbH",
)

REASON_CODES: frozenset[str] = frozenset(
    {
        "missing_field",
        "illegible_field",
        "json_invalid",
        "schema_invalid",
        "lines_sum",
        "line_total",
        "vat",
        "gross",
        "iban",
        "vat_id",
        "date",
        "doc_no",
        "total_quantity",
        "party",
        "unknown_doc_type",
    }
)

DOC_NO_PATTERNS: dict[tuple[str, str], re.Pattern[str]] = {
    ("invoice", "invoice_no"): re.compile(r"RE-[0-9]{4}-[0-9]{4}"),
    ("delivery_note", "delivery_note_no"): re.compile(r"LS-[0-9]{4}-[0-9]{4}"),
    ("delivery_note", "related_order_no"): re.compile(r"PO-[0-9]{4}-[0-9]{4}"),
    ("purchase_order", "po_no"): re.compile(r"PO-[0-9]{4}-[0-9]{4}"),
}


def round_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def normalize_name(value: str) -> str:
    """NFC → collapse whitespace → casefold."""
    return " ".join(unicodedata.normalize("NFC", value).split()).casefold()


def normalize_iban(value: str) -> str:
    return re.sub(r"\s+", "", value).upper()


def normalize_vat_id(value: str) -> str:
    return re.sub(r"\s+", "", value).upper()


def iban_is_valid(value: str) -> bool:
    """DE IBAN: ^DE[0-9]{20}$ and mod-97 == 1 (rearranged: bban + 1314 + check)."""
    iban = normalize_iban(value)
    if not re.fullmatch(r"DE[0-9]{20}", iban):
        return False
    return int(iban[4:] + "1314" + iban[2:4]) % 97 == 1


def vat_id_is_valid(value: str) -> bool:
    """German VAT ID: ^DE[0-9]{9}$ + ISO 7064 MOD 11,10 over the first 8 digits."""
    vat = normalize_vat_id(value)
    if not re.fullmatch(r"DE[0-9]{9}", vat):
        return False
    p = 10
    for ch in vat[2:10]:
        s = (int(ch) + p) % 10
        if s == 0:
            s = 10
        p = (2 * s) % 11
    return (11 - p) % 10 == int(vat[10])


_KNOWN_SUPPLIERS_NORMALIZED = frozenset(normalize_name(name) for name in KNOWN_SUPPLIERS)
_BUYER_NAME_NORMALIZED = normalize_name(BUYER_NAME)

# Authoritative supplier master data (must match intake.generate.content.SUPPLIERS).
SUPPLIER_MASTER: dict[str, tuple[str, str]] = {
    normalize_name("Alpha Rohrtechnik GmbH"): ("DE812345673", "DE09999999991002345678"),
    normalize_name("Beta Armaturen AG"): ("DE274913653", "DE30999999992003456789"),
    normalize_name("Gamma Werkzeuge GmbH"): ("DE551028474", "DE30999999993004567890"),
    normalize_name("Delta Dichtungen GmbH"): ("DE390184624", "DE35999999994005678901"),
    normalize_name("Epsilon Stahl GmbH"): ("DE704561232", "DE90999999995006789012"),
    normalize_name("Zeta Heiztechnik GmbH"): ("DE163902585", "DE63999999996007890123"),
}


@dataclass(frozen=True)
class Issue:
    code: str
    field: str
    message: str

    def format(self) -> str:
        if self.field:
            return f"- [{self.code}] {self.field}: {self.message}"
        return f"- [{self.code}] {self.message}"


@dataclass(frozen=True)
class ValidationOutcome:
    doc_type: str | None
    model: DocModel | None
    issues: tuple[Issue, ...]

    @property
    def reasons(self) -> list[str]:
        return sorted({issue.code for issue in self.issues})

    @property
    def ok(self) -> bool:
        return not self.issues


def _check_doc_no(issues: list[Issue], value: str, field: str, pattern: re.Pattern[str]) -> None:
    if not pattern.fullmatch(value.strip()):
        issues.append(Issue("doc_no", field, f"{value!r} does not match {pattern.pattern}"))


def _check_date(issues: list[Issue], value: date, field: str) -> None:
    if not 2020 <= value.year <= 2030:
        issues.append(Issue("date", field, f"date year {value.year} is outside 2020–2030"))


def _check_supplier(issues: list[Issue], value: str) -> None:
    if normalize_name(value) not in _KNOWN_SUPPLIERS_NORMALIZED:
        issues.append(Issue("party", "supplier_name", f"unknown supplier {value!r}"))


def _check_buyer(issues: list[Issue], value: str) -> None:
    if normalize_name(value) != _BUYER_NAME_NORMALIZED:
        issues.append(Issue("party", "buyer_name", f"buyer_name {value!r} is not {BUYER_NAME!r}"))


def _check_money_totals(issues: list[Issue], model: Any) -> None:
    for index, item in enumerate(model.line_items):
        expected = round_money(item.quantity * item.unit_price)
        if item.line_total != expected:
            issues.append(
                Issue(
                    "line_total",
                    f"line_items[{index}].line_total",
                    f"line_total {item.line_total} != round(quantity {item.quantity} × "
                    f"unit_price {item.unit_price}, 2) = {expected}",
                )
            )
    total = sum((item.line_total for item in model.line_items), Decimal("0"))
    if model.net_amount != total:
        issues.append(
            Issue("lines_sum", "net_amount", f"net_amount {model.net_amount} != sum of line_total {total}")
        )
    expected_vat = round_money(model.net_amount * VAT_RATE)
    if model.vat_amount != expected_vat:
        issues.append(
            Issue(
                "vat",
                "vat_amount",
                f"vat_amount {model.vat_amount} != round(net_amount {model.net_amount} × 0.19, 2) "
                f"= {expected_vat}",
            )
        )
    if model.net_amount + model.vat_amount != model.gross_amount:
        issues.append(
            Issue(
                "gross",
                "gross_amount",
                f"gross_amount {model.gross_amount} != net_amount {model.net_amount} + "
                f"vat_amount {model.vat_amount}",
            )
        )
    if model.vat_rate != VAT_RATE:
        issues.append(Issue("party", "vat_rate", f"vat_rate {model.vat_rate} != 0.19"))
    if model.currency.strip() != "EUR":
        issues.append(Issue("party", "currency", f"currency {model.currency!r} != 'EUR'"))


def validate_model(doc_type: str, model: DocModel) -> list[Issue]:
    """Semantic validators on a schema-valid model (no type errors possible)."""
    issues: list[Issue] = []
    if doc_type == "invoice":
        assert isinstance(model, DOC_MODELS["invoice"])
        _check_doc_no(issues, model.invoice_no, "invoice_no", DOC_NO_PATTERNS[("invoice", "invoice_no")])
        _check_date(issues, model.invoice_date, "invoice_date")
        _check_supplier(issues, model.supplier_name)
        _check_buyer(issues, model.buyer_name)
        master = SUPPLIER_MASTER.get(normalize_name(model.supplier_name))
        if master is not None:
            master_vat, master_iban = master
            if normalize_vat_id(model.supplier_vat_id) != master_vat:
                issues.append(
                    Issue(
                        "vat_id",
                        "supplier_vat_id",
                        f"supplier_vat_id {model.supplier_vat_id!r} does not match master data "
                        f"for supplier {model.supplier_name!r}",
                    )
                )
            if normalize_iban(model.supplier_iban) != master_iban:
                issues.append(
                    Issue(
                        "iban",
                        "supplier_iban",
                        f"supplier_iban {model.supplier_iban!r} does not match master data "
                        f"for supplier {model.supplier_name!r}",
                    )
                )
        if not vat_id_is_valid(model.supplier_vat_id):
            issues.append(
                Issue("vat_id", "supplier_vat_id", f"invalid VAT ID format/checksum: {model.supplier_vat_id!r}")
            )
        if not iban_is_valid(model.supplier_iban):
            issues.append(
                Issue("iban", "supplier_iban", f"IBAN {model.supplier_iban!r} fails DE pattern or mod-97 check")
            )
        _check_money_totals(issues, model)
    elif doc_type == "delivery_note":
        assert isinstance(model, DOC_MODELS["delivery_note"])
        _check_doc_no(
            issues,
            model.delivery_note_no,
            "delivery_note_no",
            DOC_NO_PATTERNS[("delivery_note", "delivery_note_no")],
        )
        _check_date(issues, model.delivery_date, "delivery_date")
        _check_supplier(issues, model.supplier_name)
        _check_doc_no(
            issues,
            model.related_order_no,
            "related_order_no",
            DOC_NO_PATTERNS[("delivery_note", "related_order_no")],
        )
        _check_buyer(issues, model.buyer_name)
        total = sum((item.quantity for item in model.line_items), Decimal("0"))
        if model.total_quantity != total:
            issues.append(
                Issue(
                    "total_quantity",
                    "total_quantity",
                    f"total_quantity {model.total_quantity} != sum of quantities {total}",
                )
            )
    elif doc_type == "purchase_order":
        assert isinstance(model, DOC_MODELS["purchase_order"])
        _check_doc_no(issues, model.po_no, "po_no", DOC_NO_PATTERNS[("purchase_order", "po_no")])
        _check_date(issues, model.po_date, "po_date")
        _check_supplier(issues, model.supplier_name)
        _check_buyer(issues, model.buyer_name)
        vat = normalize_vat_id(model.buyer_vat_id)
        if not vat_id_is_valid(vat):
            issues.append(Issue("vat_id", "buyer_vat_id", f"invalid VAT ID format/checksum: {model.buyer_vat_id!r}"))
        elif vat != TENANT_VAT_ID:
            issues.append(
                Issue("party", "buyer_vat_id", f"buyer_vat_id {model.buyer_vat_id!r} is not the tenant VAT ID")
            )
        _check_money_totals(issues, model)
    else:  # pragma: no cover - guarded by caller
        raise ValueError(f"unknown doc_type: {doc_type!r}")
    return issues


def validate_extraction(raw: Any, *, parse_error: str | None = None) -> ValidationOutcome:
    """Run the full validation ladder on the parsed LLM payload."""
    if parse_error is not None or not isinstance(raw, dict):
        detail = parse_error or "model output is not a JSON object"
        return ValidationOutcome(None, None, (Issue("json_invalid", "", detail[:300]),))

    doc_type = raw.get("doc_type")
    if not isinstance(doc_type, str) or doc_type not in DOC_MODELS:
        return ValidationOutcome(
            doc_type if isinstance(doc_type, str) else None,
            None,
            (
                Issue(
                    "unknown_doc_type",
                    "doc_type",
                    f"doc_type {doc_type!r} is not one of {sorted(DOC_MODELS)}",
                ),
            ),
        )

    fields = raw.get("fields")
    line_items = raw.get("line_items")
    issues: list[Issue] = []
    if not isinstance(fields, dict):
        issues.append(Issue("schema_invalid", "fields", "fields must be a JSON object"))
        return ValidationOutcome(doc_type, None, tuple(issues))
    if line_items is None:
        return ValidationOutcome(
            doc_type, None, (Issue("missing_field", "line_items", "line_items is missing or null"),)
        )
    if not isinstance(line_items, list):
        return ValidationOutcome(
            doc_type, None, (Issue("schema_invalid", "line_items", "line_items must be a list"),)
        )

    for name in REQUIRED_SCALARS[doc_type]:
        if fields.get(name) is None:
            issues.append(Issue("missing_field", name, f"required field {name} is missing or null"))
    if not line_items:
        issues.append(Issue("schema_invalid", "line_items", "at least one line item is required"))
    else:
        for index, item in enumerate(line_items):
            if not isinstance(item, dict):
                issues.append(
                    Issue("schema_invalid", f"line_items[{index}]", "line item must be a JSON object")
                )
                continue
            for name in REQUIRED_ITEM_FIELDS[doc_type]:
                if item.get(name) is None:
                    issues.append(
                        Issue(
                            "missing_field",
                            f"line_items[{index}].{name}",
                            f"required line-item field {name} is missing or null",
                        )
                    )
    if issues:
        return ValidationOutcome(doc_type, None, tuple(issues))

    data = dict(fields)
    data["line_items"] = line_items
    try:
        model = DOC_MODELS[doc_type].model_validate(data)
    except ValidationError as exc:
        schema_issues: list[Issue] = []
        for error in exc.errors()[:10]:
            loc = ".".join(str(part) for part in error.get("loc", ())) or "(root)"
            schema_issues.append(Issue("schema_invalid", loc, str(error.get("msg", "invalid value"))))
        return ValidationOutcome(doc_type, None, tuple(schema_issues))
    except Exception as exc:  # defensive: never raise on untrusted JSON payloads
        return ValidationOutcome(
            doc_type, None, (Issue("schema_invalid", "(root)", f"invalid value: {str(exc)[:250]}"),)
        )

    try:
        semantic = validate_model(doc_type, model)
    except Exception as exc:  # defensive: bounded grammar should make this unreachable
        return ValidationOutcome(
            doc_type,
            model,
            (Issue("schema_invalid", "(root)", f"validation failed: {str(exc)[:250]}"),),
        )
    return ValidationOutcome(doc_type, model, tuple(semantic))


def contract_parts(
    outcome: ValidationOutcome, raw: Any
) -> tuple[dict[str, Any], list[Any]]:
    """Normalized contract output for an extraction outcome.

    Schema-valid outcomes (even with semantic issues) are serialized from the
    Pydantic model: canonical field set, extra keys dropped, dates as ISO
    strings and decimals as JSON strings preserving trailing zeros. Outcomes
    without a model (missing/schema/unknown/doc parse failures) pass the raw
    parsed payload through best-effort so the reviewer sees what the model
    returned; only an unparseable payload yields empty containers.
    """
    if outcome.model is not None:
        data = outcome.model.model_dump(mode="json")
        line_items = data.pop("line_items", [])
        return data, line_items
    if not isinstance(raw, dict):
        return {}, []
    fields = raw.get("fields")
    items = raw.get("line_items")
    return (
        dict(fields) if isinstance(fields, dict) else {},
        list(items) if isinstance(items, list) else [],
    )
