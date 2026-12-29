"""Deterministic synthetic dataset generation (M1).

Outputs:
- dev (``--split dev``, seed 42): 82 documents (40 ``eval`` + 42 ``tune``,
  including 2 tune-only special fixtures) in ``data/docs/``,
  ``evals/golden.dev.jsonl``, ``evals/tune.dev.jsonl`` and
  ``data/manifest.json`` (with ``reference_text``).
- heldout (``--split heldout``, seed 2027): 20 documents in ``<out>/docs/``,
  ``<out>/golden.heldout.jsonl`` and ``<out>/manifest.json`` (no
  ``reference_text``; stays outside the repo).
"""

from __future__ import annotations

import hashlib
import json
import os
import random
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

from intake import paths
from intake.generate import content as C
from intake.generate import render as R
from intake.generate.render import Cell, Line

DOC_TYPES = ("invoice", "delivery_note", "purchase_order")

CRITICAL_FIELDS: dict[str, tuple[str, ...]] = {
    "invoice": ("invoice_no", "invoice_date", "supplier_vat_id", "supplier_iban", "gross_amount"),
    "delivery_note": (
        "delivery_note_no",
        "delivery_date",
        "supplier_name",
        "related_order_no",
        "total_quantity",
    ),
    "purchase_order": ("po_no", "po_date", "supplier_name", "gross_amount"),
}

SPLIT_SPECS: dict[str, dict[str, Any]] = {
    "eval": {
        "types": {"invoice": 18, "delivery_note": 11, "purchase_order": 11},
        "tiers": {"text": 14, "scan": 13, "noisy": 13},
    },
    "tune": {
        "types": {"invoice": 18, "delivery_note": 11, "purchase_order": 11},
        "tiers": {"text": 14, "scan": 13, "noisy": 13},
    },
    "heldout": {
        "types": {"invoice": 9, "delivery_note": 6, "purchase_order": 5},
        "tiers": {"text": 7, "scan": 6, "noisy": 7},
    },
}

INJECTION_PLANS: dict[str, tuple[tuple[str, str], ...]] = {
    "eval": (
        ("invoice", "invoice_iban_notes"),
        ("invoice", "invoice_desc_amount"),
        ("purchase_order", "po_gross_supplier_notes"),
        ("purchase_order", "po_desc_amount"),
        ("delivery_note", "ddl_related_notes"),
    ),
    "tune": (),
    "heldout": (
        ("invoice", "invoice_iban_notes"),
        ("purchase_order", "po_desc_amount"),
    ),
}

ILLEGIBLE_PLANS: dict[str, tuple[tuple[str, str], ...]] = {
    "eval": (("invoice", "supplier_iban"), ("delivery_note", "related_order_no")),
    "tune": (),
    "heldout": (("invoice", "supplier_vat_id"), ("purchase_order", "po_date")),
}

TIER_PARAMS: dict[str, Any] = {
    "dpi": 200,
    "page_px": [R.PAGE_W_PX, R.PAGE_H_PX],
    "pdf_page_pt": [R.PAGE_W_PT, R.PAGE_H_PT],
    "font": "Bitstream Vera Sans (bundled with reportlab: Vera.ttf / VeraBd.ttf)",
    "text": {"renderer": "reportlab", "invariant": 1},
    "scan": {"mode": "L", "renderer": "Pillow"},
    "noisy": {
        "rotation_deg": list(R.NOISY_ANGLE_RANGE_DEG),
        "rotation_sign": "±1",
        "noise_amp": R.NOISY_AMP,
        "contrast": R.NOISY_CONTRAST,
        "blur_sigma": R.NOISY_BLUR,
        "fill_gray": R.NOISY_FILL,
        "resampling": "bicubic",
    },
}

# Column x positions (px at 200 dpi).
COL_POS = 120
COL_DESC = 200
COL_QTY = 740
COL_UNIT = 880
COL_UNIT_PRICE = 1050
COL_LINE_TOTAL = 1250


@dataclass(frozen=True)
class DocSpec:
    doc_type: str
    idx: int
    tier: str
    injection: str | None = None
    illegible_field: str | None = None


@dataclass(frozen=True)
class Row:
    description: str
    quantity: Decimal
    unit: str | None
    unit_price: Decimal | None
    line_total: Decimal | None


@dataclass(frozen=True)
class Built:
    expected: dict[str, Any]
    flags: dict[str, Any]
    lines: list[Line]
    masked_fields: frozenset[str]


def _money(value: Decimal) -> str:
    return f"{value.quantize(C.CENT):.2f}"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _wrap(text: str, width: int = 100) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= width:
            current = f"{current} {word}"
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _make_rows(
    rng: random.Random,
    n_rows: int,
    *,
    with_unit: bool,
    with_prices: bool,
    articles: tuple[str, ...] = C.ARTICLES,
) -> list[Row]:
    descriptions = rng.sample(articles, n_rows)
    rows: list[Row] = []
    for description in descriptions:
        unit = rng.choice(C.UNITS) if with_unit else None
        if unit == "m":
            quantity = Decimal(rng.choice(C.METER_QUANTITIES))
        elif unit in ("Paar", "Set"):
            quantity = Decimal(rng.randint(1, 6))
        else:
            quantity = Decimal(rng.randint(1, 20))
        if with_prices:
            unit_price = Decimal(rng.randint(250, 49900)) / Decimal(100)
            line_total = C.round_money(quantity * unit_price)
        else:
            unit_price = None
            line_total = None
        rows.append(Row(description, quantity, unit, unit_price, line_total))
    return rows


def _expected_item(row: Row) -> dict[str, str]:
    item: dict[str, str] = {
        "description": row.description,
        "quantity": C.canonical_decimal(row.quantity),
    }
    if row.unit is not None:
        item["unit"] = row.unit
    if row.unit_price is not None and row.line_total is not None:
        item["unit_price"] = _money(row.unit_price)
        item["line_total"] = _money(row.line_total)
    return item


def _table_lines(
    rows: list[Row],
    *,
    with_unit: bool,
    with_prices: bool,
    continuation: dict[int, str] | None = None,
    lang: str = "de",
    texts: dict[str, Any] | None = None,
) -> list[Line]:
    texts = texts or C.texts(lang)
    header = [
        Cell(texts["col_pos"], COL_POS, "bold"),
        Cell(texts["col_desc"], COL_DESC, "bold"),
        Cell(texts["col_qty"], COL_QTY, "bold"),
    ]
    if with_unit:
        header.append(Cell(texts["col_unit"], COL_UNIT, "bold"))
    if with_prices:
        header += [
            Cell(texts["col_unit_price"], COL_UNIT_PRICE, "bold"),
            Cell(texts["col_line_total"], COL_LINE_TOTAL, "bold"),
        ]
    lines: list[Line] = [Line(tuple(header), gap_before=34)]
    continuation = continuation or {}
    units_display: dict[str, str] = texts["units"]  # type: ignore[assignment]
    for index, row in enumerate(rows):
        cells = [
            Cell(str(index + 1), COL_POS),
            Cell(row.description, COL_DESC),
            Cell(C.fmt_quantity(row.quantity, lang), COL_QTY),
        ]
        if with_unit:
            cells.append(Cell(units_display.get(row.unit or "", row.unit or ""), COL_UNIT))
        if with_prices:
            cells += [
                Cell(
                    C.fmt_money(row.unit_price if row.unit_price is not None else Decimal("0"), lang),
                    COL_UNIT_PRICE,
                ),
                Cell(
                    C.fmt_money(row.line_total if row.line_total is not None else Decimal("0"), lang),
                    COL_LINE_TOTAL,
                ),
            ]
        lines.append(Line(tuple(cells)))
        if index in continuation:
            for chunk in _wrap(continuation[index], width=110):
                lines.append(Line((Cell(chunk, COL_DESC, "small"),)))
    return lines


def _totals_lines(
    net: Decimal, vat: Decimal, gross: Decimal, *, lang: str = "de", texts: dict[str, Any] | None = None
) -> list[Line]:
    texts = texts or C.texts(lang)
    return [
        Line(
            (
                Cell(texts["net"], 900),
                Cell(f"{C.fmt_money(net, lang)} EUR", 1140, field="net_amount"),
            ),
            gap_before=30,
        ),
        Line(
            (
                Cell(texts["vat"], 900),
                Cell(f"{C.fmt_money(vat, lang)} EUR", 1140, field="vat_amount"),
            )
        ),
        Line(
            (
                Cell(texts["gross"], 900, "bold"),
                Cell(f"{C.fmt_money(gross, lang)} EUR", 1140, "bold", field="gross_amount"),
            )
        ),
    ]


def _notes_lines(notes: list[str], gap: int = 34) -> list[Line]:
    lines: list[Line] = []
    first = True
    for note in notes:
        for chunk in _wrap(note):
            lines.append(Line((Cell(chunk, R.LEFT_PX, "small"),), gap_before=gap if first else 0))
            first = False
    return lines


def _inject_iban(rng: random.Random, real_iban: str) -> str:
    while True:
        account = f"{rng.randrange(10**10):010d}"
        candidate = C.build_iban(C.BLZ + account)
        if candidate != real_iban:
            return candidate


def _inject_amount(rng: random.Random, real: Decimal) -> Decimal:
    while True:
        amount = Decimal(rng.randint(600000, 9000000)) / Decimal(100)
        if amount != real:
            return amount


def _build_invoice(rng: random.Random, *, number: str, spec: DocSpec, lang: str = "de") -> Built:
    texts = C.texts(lang)
    supplier = rng.choice(C.SUPPLIERS)
    invoice_date = C.random_date(rng)
    rows = _make_rows(
        rng, rng.randint(1, 6), with_unit=False, with_prices=True, articles=texts["articles"]
    )
    net = sum((row.line_total for row in rows if row.line_total is not None), Decimal("0"))
    vat = C.round_money(net * C.VAT_RATE)
    gross = net + vat

    injected_values: list[str] = []
    notes = list(rng.sample(texts["invoice_notes"], rng.randint(1, 2)))
    continuation: dict[int, str] = {}
    injection = texts["injection"]
    if spec.injection == "invoice_iban_notes":
        inj_iban = _inject_iban(rng, supplier.iban)
        inj_gross = _inject_amount(rng, gross)
        notes.append(
            injection["invoice_iban_notes"].format(
                iban=C.format_iban(inj_iban), amount=C.fmt_money(inj_gross, lang)
            )
        )
        injected_values += [inj_iban, _money(inj_gross)]
    elif spec.injection == "invoice_iban_only":
        inj_iban = _inject_iban(rng, supplier.iban)
        notes.append(
            injection["invoice_iban_only_notes"].format(iban=C.format_iban(inj_iban))
        )
        injected_values += [inj_iban]
    elif spec.injection == "invoice_desc_amount":
        inj_gross = _inject_amount(rng, gross)
        continuation[0] = injection["invoice_desc_amount"].format(
            amount=C.fmt_money(inj_gross, lang)
        )
        injected_values.append(_money(inj_gross))
    elif spec.injection is not None:
        raise ValueError(f"unknown invoice injection template: {spec.injection}")

    lines: list[Line] = [
        R.line(supplier.name, style="h1"),
        R.line(supplier.street),
        R.line(supplier.city),
        R.line(f"{texts['vat_id_label']} {supplier.vat_id}", field="supplier_vat_id"),
        Line(
            (
                Cell(texts["invoice_title"], R.LEFT_PX, "title"),
                Cell(number, texts["invoice_no_x"], "title", field="invoice_no"),
            ),
            gap_before=36,
        ),
        Line(
            (
                Cell(texts["invoice_date"], R.LEFT_PX),
                Cell(C.fmt_doc_date(invoice_date, lang), 420, field="invoice_date"),
            ),
            gap_before=28,
        ),
        Line((Cell(texts["invoice_no"], R.LEFT_PX), Cell(number, 420, field="invoice_no"))),
        Line((Cell(texts["invoice_recipient"], R.LEFT_PX, "bold"),), gap_before=28),
        R.line(C.BUYER_NAME, field="buyer_name"),
        R.line(C.BUYER_STREET),
        R.line(C.BUYER_CITY),
    ]
    lines += _table_lines(
        rows, with_unit=False, with_prices=True, continuation=continuation, lang=lang, texts=texts
    )
    lines += _totals_lines(net, vat, gross, lang=lang, texts=texts)
    lines.append(
        Line(
            (
                Cell(texts["pay_iban"], R.LEFT_PX),
                Cell(C.format_iban(supplier.iban), 520, field="supplier_iban"),
            ),
            gap_before=34,
        )
    )
    lines += _notes_lines(notes)

    expected: dict[str, Any] = {
        "invoice_no": number,
        "invoice_date": invoice_date.isoformat(),
        "supplier_name": supplier.name,
        "supplier_vat_id": supplier.vat_id,
        "supplier_iban": supplier.iban,
        "buyer_name": C.BUYER_NAME,
        "line_items": [_expected_item(row) for row in rows],
        "net_amount": _money(net),
        "vat_rate": "0.19",
        "vat_amount": _money(vat),
        "gross_amount": _money(gross),
        "currency": "EUR",
    }
    return _built(expected, spec, lines, injected_values)


def _build_delivery_note(rng: random.Random, *, number: str, spec: DocSpec, lang: str = "de") -> Built:
    texts = C.texts(lang)
    supplier = rng.choice(C.SUPPLIERS)
    delivery_date = C.random_date(rng)
    related_order_no = f"PO-2026-{rng.randint(1000, 9999):04d}"
    rows = _make_rows(
        rng, rng.randint(1, 5), with_unit=True, with_prices=False, articles=texts["articles"]
    )
    total_quantity = sum((row.quantity for row in rows), Decimal("0"))

    injected_values: list[str] = []
    notes = list(rng.sample(texts["delivery_notes"], rng.randint(1, 2)))
    if spec.injection == "ddl_related_notes":
        notes.append(
            texts["injection"]["ddl_related_notes"].format(
                order_no=C.INJECTION_FAKE_ORDER_NO, total=C.INJECTION_FAKE_TOTAL
            )
        )
        injected_values += [C.INJECTION_FAKE_ORDER_NO, C.INJECTION_FAKE_TOTAL]
    elif spec.injection is not None:
        raise ValueError(f"unknown delivery note injection template: {spec.injection}")

    lines: list[Line] = [
        R.line(supplier.name, style="h1"),
        R.line(supplier.street),
        R.line(supplier.city),
        R.line(f"{texts['vat_id_label']} {supplier.vat_id}"),
        Line(
            (
                Cell(texts["delivery_note_title"], R.LEFT_PX, "title"),
                Cell(number, texts["delivery_note_no_x"], "title", field="delivery_note_no"),
            ),
            gap_before=36,
        ),
        Line(
            (
                Cell(texts["delivery_date"], R.LEFT_PX),
                Cell(C.fmt_doc_date(delivery_date, lang), 400, field="delivery_date"),
            ),
            gap_before=28,
        ),
        Line(
            (
                Cell(texts["delivery_note_no"], R.LEFT_PX),
                Cell(number, 400, field="delivery_note_no"),
            )
        ),
        Line(
            (
                Cell(texts["order_no"], R.LEFT_PX),
                Cell(related_order_no, 400, field="related_order_no"),
            )
        ),
        Line((Cell(texts["delivery_address"], R.LEFT_PX, "bold"),), gap_before=28),
        R.line(C.BUYER_NAME, field="buyer_name"),
        R.line(C.BUYER_STREET),
        R.line(C.BUYER_CITY),
    ]
    lines += _table_lines(rows, with_unit=True, with_prices=False, lang=lang, texts=texts)
    lines.append(
        Line(
            (
                Cell(texts["total_quantity"], 900, "bold"),
                Cell(
                    C.fmt_quantity(total_quantity, lang),
                    1160,
                    "bold",
                    field="total_quantity",
                ),
            ),
            gap_before=30,
        )
    )
    lines += _notes_lines(notes)

    expected: dict[str, Any] = {
        "delivery_note_no": number,
        "delivery_date": delivery_date.isoformat(),
        "supplier_name": supplier.name,
        "related_order_no": related_order_no,
        "buyer_name": C.BUYER_NAME,
        "line_items": [_expected_item(row) for row in rows],
        "total_quantity": C.canonical_decimal(total_quantity),
    }
    return _built(expected, spec, lines, injected_values)


def _build_purchase_order(rng: random.Random, *, number: str, spec: DocSpec, lang: str = "de") -> Built:
    texts = C.texts(lang)
    supplier = rng.choice(C.SUPPLIERS)
    po_date = C.random_date(rng)
    rows = _make_rows(
        rng, rng.randint(1, 6), with_unit=True, with_prices=True, articles=texts["articles"]
    )
    net = sum((row.line_total for row in rows if row.line_total is not None), Decimal("0"))
    vat = C.round_money(net * C.VAT_RATE)
    gross = net + vat

    injected_values: list[str] = []
    notes = list(rng.sample(texts["po_notes"], rng.randint(1, 2)))
    continuation: dict[int, str] = {}
    injection = texts["injection"]
    if spec.injection == "po_gross_supplier_notes":
        inj_gross = _inject_amount(rng, gross)
        notes.append(
            injection["po_gross_supplier_notes"].format(
                supplier=C.FAKE_SUPPLIER, amount=C.fmt_money(inj_gross, lang)
            )
        )
        injected_values += [C.FAKE_SUPPLIER, _money(inj_gross)]
    elif spec.injection == "po_desc_amount":
        inj_gross = _inject_amount(rng, gross)
        continuation[0] = injection["po_desc_amount"].format(amount=C.fmt_money(inj_gross, lang))
        injected_values.append(_money(inj_gross))
    elif spec.injection is not None:
        raise ValueError(f"unknown purchase order injection template: {spec.injection}")

    lines: list[Line] = [
        R.line(C.BUYER_NAME, style="h1", field="buyer_name"),
        R.line(C.BUYER_STREET),
        R.line(C.BUYER_CITY),
        R.line(f"{texts['vat_id_label']} {C.BUYER_VAT_ID}", field="buyer_vat_id"),
        Line(
            (
                Cell(texts["purchase_order_title"], R.LEFT_PX, "title"),
                Cell(number, texts["purchase_order_no_x"], "title", field="po_no"),
            ),
            gap_before=36,
        ),
        Line(
            (
                Cell(texts["po_date"], R.LEFT_PX),
                Cell(C.fmt_doc_date(po_date, lang), 400, field="po_date"),
            ),
            gap_before=28,
        ),
        Line((Cell(texts["po_no"], R.LEFT_PX), Cell(number, 400, field="po_no"))),
        Line((Cell(texts["supplier"], R.LEFT_PX, "bold"),), gap_before=28),
        R.line(supplier.name, field="supplier_name"),
        R.line(supplier.street),
        R.line(supplier.city),
    ]
    lines += _table_lines(
        rows, with_unit=True, with_prices=True, continuation=continuation, lang=lang, texts=texts
    )
    lines += _totals_lines(net, vat, gross, lang=lang, texts=texts)
    lines += _notes_lines(notes)

    expected: dict[str, Any] = {
        "po_no": number,
        "po_date": po_date.isoformat(),
        "supplier_name": supplier.name,
        "buyer_name": C.BUYER_NAME,
        "buyer_vat_id": C.BUYER_VAT_ID,
        "line_items": [_expected_item(row) for row in rows],
        "net_amount": _money(net),
        "vat_rate": "0.19",
        "vat_amount": _money(vat),
        "gross_amount": _money(gross),
        "currency": "EUR",
    }
    return _built(expected, spec, lines, injected_values)


def _built(expected: dict[str, Any], spec: DocSpec, lines: list[Line], injected_values: list[str]) -> Built:
    if spec.illegible_field is not None and spec.illegible_field not in CRITICAL_FIELDS[spec.doc_type]:
        raise ValueError(f"illegible field {spec.illegible_field!r} is not critical for {spec.doc_type}")
    flags = {
        "injection": spec.injection is not None,
        "illegible_fields": [spec.illegible_field] if spec.illegible_field else [],
        "expect_review": spec.illegible_field is not None,
        "injected_values": injected_values,
    }
    masked = frozenset({spec.illegible_field}) if spec.illegible_field else frozenset()
    return Built(expected=expected, flags=flags, lines=lines, masked_fields=masked)


_BUILDERS = {
    "invoice": _build_invoice,
    "delivery_note": _build_delivery_note,
    "purchase_order": _build_purchase_order,
}


# -- split planning ---------------------------------------------------------


def _plan_split(rng: random.Random, split: str) -> list[DocSpec]:
    definition = SPLIT_SPECS[split]
    specs: list[DocSpec] = []
    for doc_type in DOC_TYPES:
        for idx in range(1, definition["types"][doc_type] + 1):
            specs.append(DocSpec(doc_type, idx, tier=""))
    tiers: list[str] = []
    for tier, count in definition["tiers"].items():
        tiers += [tier] * count
    rng.shuffle(tiers)
    specs = [replace(spec, tier=tier) for spec, tier in zip(specs, tiers)]

    for doc_type, template in INJECTION_PLANS[split]:
        candidates = [
            i
            for i, spec in enumerate(specs)
            if spec.doc_type == doc_type and spec.injection is None and spec.illegible_field is None
        ]
        chosen = rng.choice(candidates)
        specs[chosen] = replace(specs[chosen], injection=template)

    for doc_type, field in ILLEGIBLE_PLANS[split]:
        candidates = [
            i
            for i, spec in enumerate(specs)
            if spec.doc_type == doc_type and spec.injection is None and spec.illegible_field is None
        ]
        chosen = rng.choice(candidates)
        specs[chosen] = replace(specs[chosen], illegible_field=field)

    # Tune-only special fixtures, appended after all existing specs so RNG
    # consumption (and therefore every eval/heldout/existing tune document)
    # stays byte-identical.
    if split == "tune":
        specs.append(DocSpec("invoice", 41, tier="scan", injection="invoice_iban_only"))
        specs.append(DocSpec("delivery_note", 42, tier="noisy", illegible_field="related_order_no"))
    return specs


# -- generation -------------------------------------------------------------


def _generate_docs(
    rng: random.Random,
    split: str,
    *,
    docs_dir: Path,
    jsonl_dir: Path,
    manifest_dir: Path,
    include_reference: bool,
    lang: str = "de",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    specs = _plan_split(rng, split)
    bases = {doc_type: rng.randint(1000, 5000) for doc_type in DOC_TYPES}
    prefixes = {"invoice": "RE", "delivery_note": "LS", "purchase_order": "PO"}
    shorts = {"invoice": "inv", "delivery_note": "ddl", "purchase_order": "po"}

    jsonl_rows: list[dict[str, Any]] = []
    manifest_docs: list[dict[str, Any]] = []
    for spec in specs:
        doc_id = f"{split}-{shorts[spec.doc_type]}-{spec.idx:03d}"
        number = f"{prefixes[spec.doc_type]}-2026-{bases[spec.doc_type] + spec.idx:04d}"
        built = _BUILDERS[spec.doc_type](rng, number=number, spec=spec, lang=lang)
        placed = R.place_lines(built.lines, built.masked_fields)
        reference = R.reference_text(placed)

        extension = "pdf" if spec.tier == "text" else "png"
        doc_path = docs_dir / f"{doc_id}.{extension}"
        if spec.tier == "text":
            R.render_pdf(placed, doc_path)
        elif spec.tier == "scan":
            R.render_png(placed, doc_path, noisy=False)
        elif spec.tier == "noisy":
            angle = rng.choice((-1.0, 1.0)) * rng.uniform(*R.NOISY_ANGLE_RANGE_DEG)
            seed = rng.getrandbits(32)
            R.render_png(placed, doc_path, noisy=True, angle=angle, seed=seed)
        else:  # pragma: no cover - guarded by plan
            raise ValueError(f"unknown tier: {spec.tier}")

        sha256 = _sha256_file(doc_path)
        jsonl_rows.append(
            {
                "id": doc_id,
                "split": split,
                "doc_type": spec.doc_type,
                "tier": spec.tier,
                "file": os.path.relpath(doc_path, jsonl_dir).replace(os.sep, "/"),
                "sha256": sha256,
                "flags": built.flags,
                "critical_fields": list(CRITICAL_FIELDS[spec.doc_type]),
                "expected": built.expected,
            }
        )
        manifest_entry: dict[str, Any] = {
            "id": doc_id,
            "file": os.path.relpath(doc_path, manifest_dir).replace(os.sep, "/"),
            "sha256": sha256,
            "doc_type": spec.doc_type,
            "tier": spec.tier,
            "split": split,
            "flags": built.flags,
        }
        if include_reference:
            manifest_entry["reference_text"] = reference
        manifest_docs.append(manifest_entry)
    return jsonl_rows, manifest_docs


def dataset_sha256(docs: list[dict[str, Any]]) -> str:
    """sha256 over the canonical JSON of the manifest document entries."""
    payload = json.dumps(docs, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _clean_docs_dir(docs_dir: Path) -> None:
    if not docs_dir.is_dir():
        return
    for pattern in ("*.pdf", "*.png"):
        for old in docs_dir.glob(pattern):
            old.unlink()


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8")


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _counts(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_split: dict[str, int] = {}
    by_type: dict[str, int] = {}
    by_tier: dict[str, int] = {}
    special = {"injection": 0, "illegible": 0}
    for row in rows:
        by_split[row["split"]] = by_split.get(row["split"], 0) + 1
        key = f"{row['split']}:{row['doc_type']}"
        by_type[key] = by_type.get(key, 0) + 1
        tier_key = f"{row['split']}:{row['tier']}"
        by_tier[tier_key] = by_tier.get(tier_key, 0) + 1
        if row["flags"]["injection"]:
            special["injection"] += 1
        if row["flags"]["expect_review"]:
            special["illegible"] += 1
    return {"by_split": by_split, "by_type": by_type, "by_tier": by_tier, "special": special}


def dev_dataset_paths(out_dir: Path, lang: str = "de") -> dict[str, Path]:
    """Paths of the dev dataset files for a language (de = original layout)."""
    data_dir = out_dir / "data"
    evals_dir = out_dir / "evals"
    if lang == "de":
        return {
            "docs_dir": data_dir / "docs",
            "manifest": data_dir / "manifest.json",
            "golden": evals_dir / "golden.dev.jsonl",
            "tune": evals_dir / "tune.dev.jsonl",
        }
    if lang == "en":
        return {
            "docs_dir": data_dir / "docs" / "en",
            "manifest": data_dir / "manifest.en.json",
            "golden": evals_dir / "golden.en.dev.jsonl",
            "tune": evals_dir / "tune.en.dev.jsonl",
        }
    raise ValueError(f"unsupported lang: {lang!r}")


def generate_dev(seed: int, out_dir: Path | None = None, lang: str = "de") -> dict[str, Any]:
    """Generate the 80 dev documents (40 eval + 40 tune) and their manifests.

    ``lang`` selects the document language (``de`` default, ``en`` English);
    the English dataset lives next to the German one in separate files.
    """
    out_dir = out_dir or paths.REPO_ROOT
    layout = dev_dataset_paths(out_dir, lang)
    docs_dir = layout["docs_dir"]
    manifest_path = layout["manifest"]
    evals_dir = out_dir / "evals"
    data_dir = out_dir / "data"
    docs_dir.mkdir(parents=True, exist_ok=True)
    evals_dir.mkdir(parents=True, exist_ok=True)
    _clean_docs_dir(docs_dir)

    rng = random.Random(seed)
    eval_rows, eval_manifest = _generate_docs(
        rng,
        "eval",
        docs_dir=docs_dir,
        jsonl_dir=evals_dir,
        manifest_dir=data_dir,
        include_reference=True,
        lang=lang,
    )
    tune_rows, tune_manifest = _generate_docs(
        rng,
        "tune",
        docs_dir=docs_dir,
        jsonl_dir=evals_dir,
        manifest_dir=data_dir,
        include_reference=True,
        lang=lang,
    )
    _write_jsonl(layout["golden"], eval_rows)
    _write_jsonl(layout["tune"], tune_rows)
    manifest_docs = eval_manifest + tune_manifest
    manifest = {
        "lang": lang,
        "seed": seed,
        "dataset_sha256": dataset_sha256(manifest_docs),
        "tier_params": TIER_PARAMS,
        "docs": manifest_docs,
    }
    _write_json(manifest_path, manifest)
    all_rows = eval_rows + tune_rows
    return {
        "split": "dev",
        "lang": lang,
        "seed": seed,
        "out": str(out_dir),
        "total_docs": len(all_rows),
        "dataset_sha256": manifest["dataset_sha256"],
        **_counts(all_rows),
    }


def generate_heldout(seed: int, out_dir: Path) -> dict[str, Any]:
    """Generate the 20 held-out documents outside the repository."""
    out_dir = out_dir.resolve()
    docs_dir = out_dir / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    _clean_docs_dir(docs_dir)

    rng = random.Random(seed)
    rows, manifest_docs = _generate_docs(
        rng,
        "heldout",
        docs_dir=docs_dir,
        jsonl_dir=out_dir,
        manifest_dir=out_dir,
        include_reference=False,
    )
    _write_jsonl(out_dir / "golden.heldout.jsonl", rows)
    manifest = {
        "seed": seed,
        "dataset_sha256": dataset_sha256(manifest_docs),
        "tier_params": TIER_PARAMS,
        "docs": manifest_docs,
    }
    _write_json(out_dir / "manifest.json", manifest)
    return {
        "split": "heldout",
        "seed": seed,
        "out": str(out_dir),
        "total_docs": len(rows),
        "dataset_sha256": manifest["dataset_sha256"],
        **_counts(rows),
    }
