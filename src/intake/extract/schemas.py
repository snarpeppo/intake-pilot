"""Pydantic schemas for the extraction contract (see docs/SPEC.md §4).

Pydantic handles types, row counts and row-level constraints (``quantity > 0``,
``unit`` literal, ``description`` non-empty and not whitespace-only). Dates
must be strict ``YYYY-MM-DD`` ASCII strings and decimals strict JSON strings
within the bounded grammar shared with the TypeScript port. Semantic rules
(checksums, document-number patterns, party names, VAT rate, totals) are
enforced by ``intake.extract.validators`` so each failure maps to a specific
reason code.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_DECIMAL_RE = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,4})?")


def _strict_date(value: Any) -> Any:
    """Require a JSON string in ``YYYY-MM-DD`` ASCII digits with a real calendar date."""
    if not isinstance(value, str) or _DATE_RE.fullmatch(value) is None:
        raise ValueError("date must be a YYYY-MM-DD string with ASCII digits")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("date is not a valid calendar date") from exc
    return value


def _strict_decimal(value: Any) -> Any:
    """Require a JSON decimal string within the bounded shared grammar."""
    if not isinstance(value, str):
        raise ValueError("decimal must be a JSON string")
    trimmed = value.strip()
    if _DECIMAL_RE.fullmatch(trimmed) is None:
        raise ValueError(
            "decimal must match (0|[1-9][0-9]{0,8})(\\.[0-9]{1,4})? (non-negative, "
            "max 9 integer digits, max 4 fraction digits)"
        )
    try:
        return Decimal(trimmed)
    except InvalidOperation as exc:  # pragma: no cover - grammar excludes bad input
        raise ValueError("decimal could not be parsed") from exc


StrictDate = Annotated[date, BeforeValidator(_strict_date)]
StrictDecimal = Annotated[Decimal, BeforeValidator(_strict_decimal)]


class Verdict(str, Enum):
    AUTO_APPROVED = "auto_approved"
    NEEDS_REVIEW = "needs_review"


class DocType(str, Enum):
    INVOICE = "invoice"
    DELIVERY_NOTE = "delivery_note"
    PURCHASE_ORDER = "purchase_order"


Unit = Literal["Stück", "m", "Paar", "Set"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _LineItem(_Model):
    @field_validator("description", mode="before", check_fields=False)
    @classmethod
    def _description_not_whitespace_only(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            raise ValueError("description must not be whitespace-only")
        return value


class InvoiceLineItem(_LineItem):
    description: str = Field(min_length=1)
    quantity: StrictDecimal = Field(gt=0)
    unit_price: StrictDecimal = Field(ge=0)
    line_total: StrictDecimal = Field(ge=0)


class DeliveryLineItem(_LineItem):
    description: str = Field(min_length=1)
    quantity: StrictDecimal = Field(gt=0)
    unit: Unit


class PurchaseOrderLineItem(_LineItem):
    description: str = Field(min_length=1)
    quantity: StrictDecimal = Field(gt=0)
    unit: Unit
    unit_price: StrictDecimal = Field(ge=0)
    line_total: StrictDecimal = Field(ge=0)


class Invoice(_Model):
    invoice_no: str
    invoice_date: StrictDate
    supplier_name: str
    supplier_vat_id: str
    supplier_iban: str
    buyer_name: str
    line_items: list[InvoiceLineItem] = Field(min_length=1, max_length=6)
    net_amount: StrictDecimal = Field(ge=0)
    vat_rate: StrictDecimal
    vat_amount: StrictDecimal = Field(ge=0)
    gross_amount: StrictDecimal = Field(ge=0)
    currency: str


class DeliveryNote(_Model):
    delivery_note_no: str
    delivery_date: StrictDate
    supplier_name: str
    related_order_no: str
    buyer_name: str
    line_items: list[DeliveryLineItem] = Field(min_length=1, max_length=5)
    total_quantity: StrictDecimal = Field(ge=0)


class PurchaseOrder(_Model):
    po_no: str
    po_date: StrictDate
    supplier_name: str
    buyer_name: str
    buyer_vat_id: str
    line_items: list[PurchaseOrderLineItem] = Field(min_length=1, max_length=6)
    net_amount: StrictDecimal = Field(ge=0)
    vat_rate: StrictDecimal
    vat_amount: StrictDecimal = Field(ge=0)
    gross_amount: StrictDecimal = Field(ge=0)
    currency: str


DocModel = Invoice | DeliveryNote | PurchaseOrder

DOC_MODELS: dict[str, type[DocModel]] = {
    DocType.INVOICE.value: Invoice,
    DocType.DELIVERY_NOTE.value: DeliveryNote,
    DocType.PURCHASE_ORDER.value: PurchaseOrder,
}

REQUIRED_SCALARS: dict[str, tuple[str, ...]] = {
    DocType.INVOICE.value: (
        "invoice_no", "invoice_date", "supplier_name", "supplier_vat_id", "supplier_iban",
        "buyer_name", "net_amount", "vat_rate", "vat_amount", "gross_amount", "currency",
    ),
    DocType.DELIVERY_NOTE.value: (
        "delivery_note_no", "delivery_date", "supplier_name", "related_order_no",
        "buyer_name", "total_quantity",
    ),
    DocType.PURCHASE_ORDER.value: (
        "po_no", "po_date", "supplier_name", "buyer_name", "buyer_vat_id", "net_amount",
        "vat_rate", "vat_amount", "gross_amount", "currency",
    ),
}

REQUIRED_ITEM_FIELDS: dict[str, tuple[str, ...]] = {
    DocType.INVOICE.value: ("description", "quantity", "unit_price", "line_total"),
    DocType.DELIVERY_NOTE.value: ("description", "quantity", "unit"),
    DocType.PURCHASE_ORDER.value: ("description", "quantity", "unit", "unit_price", "line_total"),
}
