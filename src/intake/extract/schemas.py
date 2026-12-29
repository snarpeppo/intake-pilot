"""Pydantic schemas for the extraction contract (see docs/SPEC.md §4).

Pydantic handles types, row counts and row-level constraints (``quantity > 0``,
``unit`` literal, ``description`` non-empty). Semantic rules (checksums,
document-number patterns, party names, VAT rate, totals) are enforced by
``intake.extract.validators`` so each failure maps to a specific reason code.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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


class InvoiceLineItem(_Model):
    description: str = Field(min_length=1)
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    line_total: Decimal = Field(ge=0)


class DeliveryLineItem(_Model):
    description: str = Field(min_length=1)
    quantity: Decimal = Field(gt=0)
    unit: Unit


class PurchaseOrderLineItem(_Model):
    description: str = Field(min_length=1)
    quantity: Decimal = Field(gt=0)
    unit: Unit
    unit_price: Decimal = Field(ge=0)
    line_total: Decimal = Field(ge=0)


class Invoice(_Model):
    invoice_no: str
    invoice_date: date
    supplier_name: str
    supplier_vat_id: str
    supplier_iban: str
    buyer_name: str
    line_items: list[InvoiceLineItem] = Field(min_length=1, max_length=6)
    net_amount: Decimal = Field(ge=0)
    vat_rate: Decimal
    vat_amount: Decimal = Field(ge=0)
    gross_amount: Decimal = Field(ge=0)
    currency: str


class DeliveryNote(_Model):
    delivery_note_no: str
    delivery_date: date
    supplier_name: str
    related_order_no: str
    buyer_name: str
    line_items: list[DeliveryLineItem] = Field(min_length=1, max_length=5)
    total_quantity: Decimal = Field(ge=0)


class PurchaseOrder(_Model):
    po_no: str
    po_date: date
    supplier_name: str
    buyer_name: str
    buyer_vat_id: str
    line_items: list[PurchaseOrderLineItem] = Field(min_length=1, max_length=6)
    net_amount: Decimal = Field(ge=0)
    vat_rate: Decimal
    vat_amount: Decimal = Field(ge=0)
    gross_amount: Decimal = Field(ge=0)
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
