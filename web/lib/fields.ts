/**
 * Presentation metadata for document types, fields, reason codes and checks.
 * Keeps components free of long label maps and keeps labels in one place.
 */

import type { HumanDecision, KnownDocType } from "./types";

export interface FieldSpec {
  name: string;
  label: string;
}

export interface DocTypeSpec {
  code: KnownDocType;
  /** German document name, as printed on the document. */
  label: string;
  english: string;
  fields: FieldSpec[];
  lineFields: FieldSpec[];
  /** Semantic check codes evaluated for this document type, in display order. */
  semanticChecks: string[];
  docNoField: string;
  dateField: string;
}

const DESCRIPTION: FieldSpec = { name: "description", label: "Beschreibung" };
const QUANTITY: FieldSpec = { name: "quantity", label: "Menge" };
const UNIT: FieldSpec = { name: "unit", label: "Einheit" };
const UNIT_PRICE: FieldSpec = { name: "unit_price", label: "Einzelpreis" };
const LINE_TOTAL: FieldSpec = { name: "line_total", label: "Gesamtpreis" };

const MONEY_FIELDS: FieldSpec[] = [
  { name: "net_amount", label: "Nettobetrag" },
  { name: "vat_rate", label: "USt-Satz" },
  { name: "vat_amount", label: "USt-Betrag" },
  { name: "gross_amount", label: "Bruttobetrag" },
  { name: "currency", label: "Währung" },
];

export const DOC_TYPE_SPECS: Record<KnownDocType, DocTypeSpec> = {
  invoice: {
    code: "invoice",
    label: "Rechnung",
    english: "Invoice",
    fields: [
      { name: "invoice_no", label: "Rechnungsnummer" },
      { name: "invoice_date", label: "Rechnungsdatum" },
      { name: "supplier_name", label: "Lieferant" },
      { name: "supplier_vat_id", label: "USt-IdNr. Lieferant" },
      { name: "supplier_iban", label: "IBAN" },
      { name: "buyer_name", label: "Käufer" },
      ...MONEY_FIELDS,
    ],
    lineFields: [DESCRIPTION, QUANTITY, UNIT_PRICE, LINE_TOTAL],
    semanticChecks: ["doc_no", "date", "party", "vat_id", "iban", "line_total", "lines_sum", "vat", "gross"],
    docNoField: "invoice_no",
    dateField: "invoice_date",
  },
  delivery_note: {
    code: "delivery_note",
    label: "Lieferschein",
    english: "Delivery note",
    fields: [
      { name: "delivery_note_no", label: "Lieferschein-Nr." },
      { name: "delivery_date", label: "Lieferdatum" },
      { name: "supplier_name", label: "Lieferant" },
      { name: "related_order_no", label: "Bestell-Nr." },
      { name: "buyer_name", label: "Empfänger" },
      { name: "total_quantity", label: "Gesamtmenge" },
    ],
    lineFields: [DESCRIPTION, QUANTITY, UNIT],
    semanticChecks: ["doc_no", "date", "party", "total_quantity"],
    docNoField: "delivery_note_no",
    dateField: "delivery_date",
  },
  purchase_order: {
    code: "purchase_order",
    label: "Bestellung",
    english: "Purchase order",
    fields: [
      { name: "po_no", label: "Bestellnummer" },
      { name: "po_date", label: "Bestelldatum" },
      { name: "supplier_name", label: "Lieferant" },
      { name: "buyer_name", label: "Käufer" },
      { name: "buyer_vat_id", label: "USt-IdNr. Käufer" },
      ...MONEY_FIELDS,
    ],
    lineFields: [DESCRIPTION, QUANTITY, UNIT, UNIT_PRICE, LINE_TOTAL],
    semanticChecks: ["doc_no", "date", "party", "vat_id", "line_total", "lines_sum", "vat", "gross"],
    docNoField: "po_no",
    dateField: "po_date",
  },
};

export function getDocTypeSpec(docType: string | null | undefined): DocTypeSpec | null {
  if (!docType) return null;
  return (DOC_TYPE_SPECS as Record<string, DocTypeSpec>)[docType] ?? null;
}

export function docTypeLabel(docType: string | null | undefined): string {
  const spec = getDocTypeSpec(docType);
  if (spec) return spec.label;
  return docType && docType.length > 0 ? docType : "Unknown type";
}

export function docTypeDetail(docType: string | null | undefined): string {
  const spec = getDocTypeSpec(docType);
  if (spec) return `${spec.label} · ${spec.english}`;
  return docTypeLabel(docType);
}

export function tierLabel(tier: string): string {
  switch (tier) {
    case "scan":
      return "Scan";
    case "noisy":
      return "Noisy";
    case "text":
      return "Text";
    default:
      return tier || "n/a";
  }
}

export function humanizeFieldName(name: string): string {
  const spaced = name.replace(/_/g, " ").trim();
  if (spaced.length === 0) return name;
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function fieldLabel(docType: string | null | undefined, name: string): string {
  const spec = getDocTypeSpec(docType);
  const hit = spec?.fields.find((field) => field.name === name);
  return hit ? hit.label : humanizeFieldName(name);
}

/**
 * Field list for a doc type: the known spec when available, otherwise the keys
 * actually present in the payload (live responses with an unexpected doc_type).
 */
export function fieldSpecsFor(
  docType: string | null | undefined,
  fields: Record<string, unknown>,
): FieldSpec[] {
  const spec = getDocTypeSpec(docType);
  if (spec) return spec.fields;
  return Object.keys(fields).map((name) => ({ name, label: humanizeFieldName(name) }));
}

export function lineFieldSpecsFor(
  docType: string | null | undefined,
  lineItems: unknown[],
): FieldSpec[] {
  const spec = getDocTypeSpec(docType);
  if (spec) return spec.lineFields;
  const seen: string[] = [];
  for (const item of lineItems) {
    if (item && typeof item === "object" && !Array.isArray(item)) {
      for (const key of Object.keys(item as Record<string, unknown>)) {
        if (!seen.includes(key)) seen.push(key);
      }
    }
  }
  if (seen.length === 0) seen.push("description", "quantity", "unit_price", "line_total");
  return seen.map((name) => ({ name, label: humanizeFieldName(name) }));
}

export const REASON_LABELS: Record<string, string> = {
  json_invalid: "Model output is not a valid JSON object",
  unknown_doc_type: "Document type is not recognized",
  missing_field: "Required field is missing or null",
  illegible_field: "Field is illegible (eval classification only)",
  schema_invalid: "Payload fails schema validation (types, row count, quantities, units)",
  line_total: "Line total ≠ quantity × unit price",
  lines_sum: "Sum of line totals ≠ net amount",
  vat: "VAT amount ≠ 19 % of net amount",
  gross: "Net amount + VAT ≠ gross amount",
  iban: "IBAN fails format or mod-97 checksum",
  vat_id: "VAT ID fails format or ISO 7064 MOD 11,10 checksum",
  date: "Date year is outside 2020–2030",
  doc_no: "Document number fails its type's pattern",
  total_quantity: "Total quantity ≠ sum of line quantities",
  party: "Buyer/supplier name, currency or VAT rate check failed",
};

export function reasonLabel(code: string): string {
  return REASON_LABELS[code] ?? "Validation issue";
}

export interface CheckInfo {
  label: string;
  description: string;
}

export const CHECK_INFO: Record<string, CheckInfo> = {
  doc_no: { label: "Document number", description: "Matches the pattern for this document type" },
  date: { label: "Date", description: "Year is within 2020–2030" },
  party: {
    label: "Parties & fixed values",
    description: "Known supplier, buyer Muster Sanitärtechnik GmbH, EUR, VAT rate 0.19",
  },
  vat_id: { label: "VAT ID", description: "DE + 9 digits, ISO 7064 MOD 11,10 checksum" },
  iban: { label: "IBAN", description: "DE + 20 digits, mod-97 checksum" },
  line_total: { label: "Line totals", description: "line_total = round(quantity × unit_price, 2)" },
  lines_sum: { label: "Sum of line totals", description: "Σ line_total = net_amount" },
  vat: { label: "VAT", description: "vat_amount = round(net_amount × 0.19, 2)" },
  gross: { label: "Gross amount", description: "net_amount + vat_amount = gross_amount" },
  total_quantity: { label: "Total quantity", description: "total_quantity = Σ quantity" },
};

export function humanDecisionLabel(decision: HumanDecision): string {
  if (decision === "approved") return "Reviewed · approved";
  if (decision === "needs_review") return "Reviewed · needs review";
  return "Awaiting review";
}
