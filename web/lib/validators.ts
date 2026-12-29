/**
 * Deterministic validators — TypeScript port of `src/intake/extract/validators.py`
 * and `src/intake/extract/schemas.py` (docs/SPEC.md §3–§5).
 *
 * Stage order (stops at the first failing stage):
 *   1. JSON parse (`json_invalid`, handled by the caller for non-object input)
 *   2. doc_type check (`unknown_doc_type`)
 *   3. required-field presence / non-null (`missing_field` / `schema_invalid`)
 *   4. schema validation: types, dates, decimals, row counts, units (`schema_invalid`)
 *   5. semantic validators: collect every failing code
 *
 * The verdict is computed here, never by the model. Exact decimal arithmetic
 * (scaled BigInt) mirrors Python `Decimal` with `ROUND_HALF_UP` to 2 places.
 */

import type { KnownDocType, ValidationIssue, ValidationResult, Verdict } from "./types";

export type { KnownDocType, ValidationIssue, ValidationResult, Verdict } from "./types";

export const VAT_RATE = "0.19";
export const TENANT_VAT_ID = "DE123456788";
export const BUYER_NAME = "Muster Sanitärtechnik GmbH";
export const KNOWN_SUPPLIERS: readonly string[] = [
  "Alpha Rohrtechnik GmbH",
  "Beta Armaturen AG",
  "Gamma Werkzeuge GmbH",
  "Delta Dichtungen GmbH",
  "Epsilon Stahl GmbH",
  "Zeta Heiztechnik GmbH",
];
export const UNITS = ["Stück", "m", "Paar", "Set"] as const;

/** Bounded shared decimal grammar (mirrors `schemas._DECIMAL_RE`). */
export const DECIMAL_GRAMMAR_RE = /^(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,4})?$/;

export const REASON_CODES = [
  "date",
  "doc_no",
  "gross",
  "iban",
  "illegible_field",
  "json_invalid",
  "line_total",
  "lines_sum",
  "missing_field",
  "party",
  "schema_invalid",
  "total_quantity",
  "unknown_doc_type",
  "vat",
  "vat_id",
] as const;

const DOC_TYPES: readonly KnownDocType[] = ["invoice", "delivery_note", "purchase_order"];

const REQUIRED_SCALARS: Record<KnownDocType, readonly string[]> = {
  invoice: [
    "invoice_no",
    "invoice_date",
    "supplier_name",
    "supplier_vat_id",
    "supplier_iban",
    "buyer_name",
    "net_amount",
    "vat_rate",
    "vat_amount",
    "gross_amount",
    "currency",
  ],
  delivery_note: [
    "delivery_note_no",
    "delivery_date",
    "supplier_name",
    "related_order_no",
    "buyer_name",
    "total_quantity",
  ],
  purchase_order: [
    "po_no",
    "po_date",
    "supplier_name",
    "buyer_name",
    "buyer_vat_id",
    "net_amount",
    "vat_rate",
    "vat_amount",
    "gross_amount",
    "currency",
  ],
};

const REQUIRED_ITEM_FIELDS: Record<KnownDocType, readonly string[]> = {
  invoice: ["description", "quantity", "unit_price", "line_total"],
  delivery_note: ["description", "quantity", "unit"],
  purchase_order: ["description", "quantity", "unit", "unit_price", "line_total"],
};

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isKnownDocType(value: unknown): value is KnownDocType {
  return typeof value === "string" && (DOC_TYPES as readonly string[]).includes(value);
}

function uniqueSorted(codes: readonly string[]): string[] {
  return Array.from(new Set(codes)).sort();
}

// ---------------------------------------------------------------------------
// Exact decimal arithmetic (scaled BigInt, ROUND_HALF_UP to 2 places)
// ---------------------------------------------------------------------------

interface Dec {
  /** Signed integer coefficient; value = coeff / 10^scale. */
  coeff: bigint;
  scale: number;
}

const DECIMAL_RE =
  /^[+-]?(?:(?:\d(?:_?\d)*)(?:\.(?:\d(?:_?\d)*)?)?|\.(?:\d(?:_?\d)*))(?:[eE][+-]?\d+)?$/;

function parseDecimal(value: unknown): Dec | null {
  let text: string;
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return null;
    text = String(value);
  } else if (typeof value === "string") {
    text = value.trim();
  } else {
    return null;
  }
  if (text.length === 0 || text.length > 200) return null;
  if (!DECIMAL_RE.test(text)) return null;

  let body = text;
  let exponent = 0;
  const eIndex = body.search(/[eE]/);
  if (eIndex >= 0) {
    exponent = Number(body.slice(eIndex + 1));
    body = body.slice(0, eIndex);
  }
  if (!Number.isFinite(exponent) || Math.abs(exponent) > 1000) return null;

  let sign = 1n;
  if (body.startsWith("+")) {
    body = body.slice(1);
  } else if (body.startsWith("-")) {
    sign = -1n;
    body = body.slice(1);
  }
  const dot = body.indexOf(".");
  const intDigits = (dot >= 0 ? body.slice(0, dot) : body).replace(/_/g, "");
  const fracDigits = (dot >= 0 ? body.slice(dot + 1) : "").replace(/_/g, "");
  const digits = `${intDigits}${fracDigits}`.replace(/^0+(?=\d)/, "") || "0";

  let coeff = sign * BigInt(digits);
  let scale = fracDigits.length - exponent;
  if (scale < 0) {
    coeff *= 10n ** BigInt(-scale);
    scale = 0;
  }
  return { coeff, scale };
}

function alignDecimals(a: Dec, b: Dec): [bigint, bigint] {
  if (a.scale === b.scale) return [a.coeff, b.coeff];
  if (a.scale < b.scale) return [a.coeff * 10n ** BigInt(b.scale - a.scale), b.coeff];
  return [a.coeff, b.coeff * 10n ** BigInt(a.scale - b.scale)];
}

function decimalsEqual(a: Dec, b: Dec): boolean {
  const [x, y] = alignDecimals(a, b);
  return x === y;
}

function addDecimals(a: Dec, b: Dec): Dec {
  const [x, y] = alignDecimals(a, b);
  return { coeff: x + y, scale: Math.max(a.scale, b.scale) };
}

function multiplyDecimals(a: Dec, b: Dec): Dec {
  return { coeff: a.coeff * b.coeff, scale: a.scale + b.scale };
}

/** Python `Decimal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`. */
function roundMoney(value: Dec): Dec {
  if (value.scale <= 2) {
    return { coeff: value.coeff * 10n ** BigInt(2 - value.scale), scale: 2 };
  }
  const factor = 10n ** BigInt(value.scale - 2);
  const negative = value.coeff < 0n;
  const abs = negative ? -value.coeff : value.coeff;
  let quotient = abs / factor;
  const remainder = abs % factor;
  if (remainder * 2n >= factor) quotient += 1n;
  return { coeff: negative ? -quotient : quotient, scale: 2 };
}

function formatDecimal(value: Dec): string {
  const negative = value.coeff < 0n;
  let digits = (negative ? -value.coeff : value.coeff).toString();
  if (value.scale === 0) return `${negative ? "-" : ""}${digits}`;
  if (digits.length <= value.scale) {
    digits = "0".repeat(value.scale - digits.length + 1) + digits;
  }
  const split = digits.length - value.scale;
  return `${negative ? "-" : ""}${digits.slice(0, split)}.${digits.slice(split)}`;
}

const ZERO: Dec = { coeff: 0n, scale: 0 };
const VAT_RATE_DEC = parseDecimal(VAT_RATE) as Dec;

// ---------------------------------------------------------------------------
// Name, IBAN and VAT ID normalization / checks
// ---------------------------------------------------------------------------

/**
 * NFC → trim + collapse whitespace → casefold (docs/SPEC.md §5 "Parties").
 * Python's `str.casefold` folds "ß"/"ẞ" to "ss"; JS `toLowerCase` does not,
 * so the fold is applied explicitly after lowercasing.
 */
export function normalizeName(value: string): string {
  return value
    .normalize("NFC")
    .trim()
    .split(/\s+/)
    .join(" ")
    .toLowerCase()
    .replace(/ß/g, "ss");
}

export function normalizeIban(value: string): string {
  return value.replace(/\s+/g, "").toUpperCase();
}

export function normalizeVatId(value: string): string {
  return value.replace(/\s+/g, "").toUpperCase();
}

const KNOWN_SUPPLIERS_NORMALIZED: ReadonlySet<string> = new Set(
  KNOWN_SUPPLIERS.map((name) => normalizeName(name)),
);
const BUYER_NAME_NORMALIZED = normalizeName(BUYER_NAME);

/**
 * Authoritative supplier master data (mirrors `intake.extract.validators.SUPPLIER_MASTER`
 * and `intake.generate.content.SUPPLIERS`): normalized supplier name → VAT ID + IBAN.
 * An invoice whose supplier is known must use that supplier's identifiers.
 */
export const SUPPLIER_MASTER: ReadonlyMap<string, { vatId: string; iban: string }> = new Map([
  [
    normalizeName("Alpha Rohrtechnik GmbH"),
    { vatId: "DE812345673", iban: "DE09999999991002345678" },
  ],
  [normalizeName("Beta Armaturen AG"), { vatId: "DE274913653", iban: "DE30999999992003456789" }],
  [
    normalizeName("Gamma Werkzeuge GmbH"),
    { vatId: "DE551028474", iban: "DE30999999993004567890" },
  ],
  [
    normalizeName("Delta Dichtungen GmbH"),
    { vatId: "DE390184624", iban: "DE35999999994005678901" },
  ],
  [normalizeName("Epsilon Stahl GmbH"), { vatId: "DE704561232", iban: "DE90999999995006789012" }],
  [
    normalizeName("Zeta Heiztechnik GmbH"),
    { vatId: "DE163902585", iban: "DE63999999996007890123" },
  ],
]);

/** DE IBAN: `^DE\d{20}$` and mod-97 == 1 on `bban + "1314" + check`. */
export function ibanIsValid(value: unknown): boolean {
  if (typeof value !== "string") return false;
  const iban = normalizeIban(value);
  if (!/^DE\d{20}$/.test(iban)) return false;
  const rearranged = `${iban.slice(4)}1314${iban.slice(2, 4)}`;
  return BigInt(rearranged) % 97n === 1n;
}

/** German VAT ID: `^DE\d{9}$` + ISO 7064 MOD 11,10 over the first 8 digits. */
export function vatIdIsValid(value: unknown): boolean {
  if (typeof value !== "string") return false;
  const vat = normalizeVatId(value);
  if (!/^DE\d{9}$/.test(vat)) return false;
  let p = 10;
  for (const ch of vat.slice(2, 10)) {
    let s = (Number(ch) + p) % 10;
    if (s === 0) s = 10;
    p = (2 * s) % 11;
  }
  return (11 - p) % 10 === Number(vat[10]);
}

// ---------------------------------------------------------------------------
// JSON parse ladder (mirrors extractor.parse_llm_json)
// ---------------------------------------------------------------------------

function stripCodeFences(text: string): string {
  const stripped = text.trim();
  if (stripped.startsWith("```")) {
    return stripped
      .split(/\r?\n/)
      .filter((line) => !line.trim().startsWith("```"))
      .join("\n")
      .trim();
  }
  return stripped;
}

function firstJsonObject(text: string): Record<string, unknown> | null {
  let start = text.indexOf("{");
  while (start !== -1) {
    let depth = 0;
    let inString = false;
    let escaped = false;
    for (let index = start; index < text.length; index += 1) {
      const char = text[index];
      if (inString) {
        if (escaped) {
          escaped = false;
        } else if (char === "\\") {
          escaped = true;
        } else if (char === '"') {
          inString = false;
        }
      } else if (char === '"') {
        inString = true;
      } else if (char === "{") {
        depth += 1;
      } else if (char === "}") {
        depth -= 1;
        if (depth === 0) {
          const candidate = text.slice(start, index + 1);
          let parsed: unknown;
          try {
            parsed = JSON.parse(candidate);
          } catch {
            break;
          }
          if (isPlainObject(parsed)) return parsed;
          break;
        }
      }
    }
    start = text.indexOf("{", start + 1);
  }
  return null;
}

/**
 * Parse a JSON object from raw model text.
 * Order: direct parse → strip markdown fences → scan for the first outermost
 * balanced `{...}` (string/escape aware) that parses to an object.
 */
export function parseLlmJson(text: string): {
  data: Record<string, unknown> | null;
  error: string | null;
} {
  if (typeof text !== "string" || text.trim().length === 0) {
    return { data: null, error: "empty model output" };
  }
  const candidates = [text.trim(), stripCodeFences(text)];
  for (const candidate of candidates) {
    try {
      const parsed: unknown = JSON.parse(candidate);
      if (isPlainObject(parsed)) return { data: parsed, error: null };
    } catch {
      // try the next candidate
    }
  }
  const found = firstJsonObject(stripCodeFences(text));
  if (found !== null) return { data: found, error: null };
  return { data: null, error: "no JSON object found in model output" };
}

// ---------------------------------------------------------------------------
// Schema stage
// ---------------------------------------------------------------------------

type ValueKind =
  | "string"
  | "nonempty-string"
  | "date"
  | "decimal"
  | "decimal-ge0"
  | "decimal-gt0"
  | "unit";

interface DocSchema {
  scalars: ReadonlyArray<readonly [string, ValueKind]>;
  lineFields: ReadonlyArray<readonly [string, ValueKind]>;
  maxItems: number;
}

const SCHEMAS: Record<KnownDocType, DocSchema> = {
  invoice: {
    scalars: [
      ["invoice_no", "string"],
      ["invoice_date", "date"],
      ["supplier_name", "string"],
      ["supplier_vat_id", "string"],
      ["supplier_iban", "string"],
      ["buyer_name", "string"],
      ["net_amount", "decimal-ge0"],
      ["vat_rate", "decimal"],
      ["vat_amount", "decimal-ge0"],
      ["gross_amount", "decimal-ge0"],
      ["currency", "string"],
    ],
    lineFields: [
      ["description", "nonempty-string"],
      ["quantity", "decimal-gt0"],
      ["unit_price", "decimal-ge0"],
      ["line_total", "decimal-ge0"],
    ],
    maxItems: 6,
  },
  delivery_note: {
    scalars: [
      ["delivery_note_no", "string"],
      ["delivery_date", "date"],
      ["supplier_name", "string"],
      ["related_order_no", "string"],
      ["buyer_name", "string"],
      ["total_quantity", "decimal-ge0"],
    ],
    lineFields: [
      ["description", "nonempty-string"],
      ["quantity", "decimal-gt0"],
      ["unit", "unit"],
    ],
    maxItems: 5,
  },
  purchase_order: {
    scalars: [
      ["po_no", "string"],
      ["po_date", "date"],
      ["supplier_name", "string"],
      ["buyer_name", "string"],
      ["buyer_vat_id", "string"],
      ["net_amount", "decimal-ge0"],
      ["vat_rate", "decimal"],
      ["vat_amount", "decimal-ge0"],
      ["gross_amount", "decimal-ge0"],
      ["currency", "string"],
    ],
    lineFields: [
      ["description", "nonempty-string"],
      ["quantity", "decimal-gt0"],
      ["unit", "unit"],
      ["unit_price", "decimal-ge0"],
      ["line_total", "decimal-ge0"],
    ],
    maxItems: 6,
  },
};

const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

interface IsoDate {
  year: number;
  month: number;
  day: number;
}

function parseIsoDate(value: unknown): IsoDate | null {
  if (typeof value !== "string") return null;
  const match = ISO_DATE_RE.exec(value);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (year < 1 || month < 1 || month > 12 || day < 1) return null;
  const leap = (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
  const daysInMonth = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][
    month - 1
  ];
  if (day > daysInMonth) return null;
  return { year, month, day };
}

function checkKind(kind: ValueKind, value: unknown): string | null {
  switch (kind) {
    case "string":
      return typeof value === "string" ? null : "Input should be a valid string";
    case "nonempty-string":
      if (typeof value !== "string") return "Input should be a valid string";
      // Pydantic `min_length=1` plus the before-validator rejecting
      // whitespace-only descriptions (e.g. "   \t ", "\u00a0").
      if (value.length < 1 || value.trim().length < 1) {
        return "description must not be whitespace-only";
      }
      return null;
    case "date":
      return parseIsoDate(value) !== null
        ? null
        : "Input should be a valid date in the format YYYY-MM-DD";
    case "unit":
      return typeof value === "string" && (UNITS as readonly string[]).includes(value)
        ? null
        : "Input should be 'Stück', 'm', 'Paar' or 'Set'";
    case "decimal":
    case "decimal-ge0":
    case "decimal-gt0": {
      // Strict JSON string within the bounded grammar: JSON numbers, booleans,
      // negative values, leading zeros, exponents and huge strings are all
      // schema_invalid (mirrors `_strict_decimal`).
      if (typeof value !== "string") return "decimal must be a JSON string";
      const trimmed = value.trim();
      if (!DECIMAL_GRAMMAR_RE.test(trimmed)) {
        return (
          "decimal must match (0|[1-9][0-9]{0,8})(\\.[0-9]{1,4})? " +
          "(non-negative, max 9 integer digits, max 4 fraction digits)"
        );
      }
      const parsed = parseDecimal(trimmed);
      if (parsed === null) return "decimal could not be parsed";
      if (kind === "decimal-gt0" && parsed.coeff <= 0n) return "Input should be greater than 0";
      if (kind === "decimal-ge0" && parsed.coeff < 0n) {
        return "Input should be greater than or equal to 0";
      }
      return null;
    }
  }
}

// ---------------------------------------------------------------------------
// Semantic stage
// ---------------------------------------------------------------------------

const DOC_NO_PATTERNS = {
  invoice_no: /^RE-\d{4}-\d{4}$/,
  delivery_note_no: /^LS-\d{4}-\d{4}$/,
  related_order_no: /^PO-\d{4}-\d{4}$/,
  po_no: /^PO-\d{4}-\d{4}$/,
} as const;

function decOf(value: unknown): Dec {
  const parsed = parseDecimal(value);
  if (parsed === null) {
    throw new Error("internal error: decimal expected after schema validation");
  }
  return parsed;
}

function strOf(value: unknown): string {
  if (typeof value !== "string") {
    throw new Error("internal error: string expected after schema validation");
  }
  return value;
}

function checkDocNo(
  issues: ValidationIssue[],
  value: string,
  field: string,
  pattern: RegExp,
): void {
  if (!pattern.test(value.trim())) {
    issues.push({
      code: "doc_no",
      field,
      message: `${JSON.stringify(value)} does not match ${pattern.source}`,
    });
  }
}

function checkDateYear(issues: ValidationIssue[], value: string, field: string): void {
  const parsed = parseIsoDate(value);
  if (parsed === null) {
    throw new Error("internal error: date expected after schema validation");
  }
  if (parsed.year < 2020 || parsed.year > 2030) {
    issues.push({
      code: "date",
      field,
      message: `date year ${parsed.year} is outside 2020–2030`,
    });
  }
}

function checkSupplier(issues: ValidationIssue[], value: string): void {
  if (!KNOWN_SUPPLIERS_NORMALIZED.has(normalizeName(value))) {
    issues.push({
      code: "party",
      field: "supplier_name",
      message: `unknown supplier ${JSON.stringify(value)}`,
    });
  }
}

function checkBuyer(issues: ValidationIssue[], value: string): void {
  if (normalizeName(value) !== BUYER_NAME_NORMALIZED) {
    issues.push({
      code: "party",
      field: "buyer_name",
      message: `buyer_name ${JSON.stringify(value)} is not ${JSON.stringify(BUYER_NAME)}`,
    });
  }
}

function checkMoneyTotals(
  issues: ValidationIssue[],
  fields: Record<string, unknown>,
  items: Record<string, unknown>[],
): void {
  items.forEach((item, index) => {
    const quantity = decOf(item.quantity);
    const unitPrice = decOf(item.unit_price);
    const lineTotal = decOf(item.line_total);
    const expected = roundMoney(multiplyDecimals(quantity, unitPrice));
    if (!decimalsEqual(lineTotal, expected)) {
      issues.push({
        code: "line_total",
        field: `line_items[${index}].line_total`,
        message:
          `line_total ${formatDecimal(lineTotal)} != round(quantity ${formatDecimal(quantity)} × ` +
          `unit_price ${formatDecimal(unitPrice)}, 2) = ${formatDecimal(expected)}`,
      });
    }
  });

  let sum = ZERO;
  for (const item of items) {
    sum = addDecimals(sum, decOf(item.line_total));
  }
  const net = decOf(fields.net_amount);
  if (!decimalsEqual(net, sum)) {
    issues.push({
      code: "lines_sum",
      field: "net_amount",
      message: `net_amount ${formatDecimal(net)} != sum of line_total ${formatDecimal(sum)}`,
    });
  }

  const vat = decOf(fields.vat_amount);
  const expectedVat = roundMoney(multiplyDecimals(net, VAT_RATE_DEC));
  if (!decimalsEqual(vat, expectedVat)) {
    issues.push({
      code: "vat",
      field: "vat_amount",
      message:
        `vat_amount ${formatDecimal(vat)} != round(net_amount ${formatDecimal(net)} × 0.19, 2) ` +
        `= ${formatDecimal(expectedVat)}`,
    });
  }

  const gross = decOf(fields.gross_amount);
  if (!decimalsEqual(addDecimals(net, vat), gross)) {
    issues.push({
      code: "gross",
      field: "gross_amount",
      message:
        `gross_amount ${formatDecimal(gross)} != net_amount ${formatDecimal(net)} + ` +
        `vat_amount ${formatDecimal(vat)}`,
    });
  }

  const vatRate = decOf(fields.vat_rate);
  if (!decimalsEqual(vatRate, VAT_RATE_DEC)) {
    issues.push({
      code: "party",
      field: "vat_rate",
      message: `vat_rate ${formatDecimal(vatRate)} != 0.19`,
    });
  }

  const currency = strOf(fields.currency);
  if (currency.trim() !== "EUR") {
    issues.push({
      code: "party",
      field: "currency",
      message: `currency ${JSON.stringify(currency)} != 'EUR'`,
    });
  }
}

function validateSemantics(
  docType: KnownDocType,
  fields: Record<string, unknown>,
  items: Record<string, unknown>[],
): ValidationIssue[] {
  const issues: ValidationIssue[] = [];

  if (docType === "invoice") {
    const invoiceNo = strOf(fields.invoice_no);
    checkDocNo(issues, invoiceNo, "invoice_no", DOC_NO_PATTERNS.invoice_no);
    checkDateYear(issues, strOf(fields.invoice_date), "invoice_date");
    const supplierName = strOf(fields.supplier_name);
    checkSupplier(issues, supplierName);
    checkBuyer(issues, strOf(fields.buyer_name));
    const vatId = strOf(fields.supplier_vat_id);
    const iban = strOf(fields.supplier_iban);
    // Known supplier → identifiers must match the supplier master (valid
    // checksums from another supplier are still rejected).
    const master = SUPPLIER_MASTER.get(normalizeName(supplierName));
    if (master !== undefined) {
      if (normalizeVatId(vatId) !== master.vatId) {
        issues.push({
          code: "vat_id",
          field: "supplier_vat_id",
          message:
            `supplier_vat_id ${JSON.stringify(vatId)} does not match master data ` +
            `for supplier ${JSON.stringify(supplierName)}`,
        });
      }
      if (normalizeIban(iban) !== master.iban) {
        issues.push({
          code: "iban",
          field: "supplier_iban",
          message:
            `supplier_iban ${JSON.stringify(iban)} does not match master data ` +
            `for supplier ${JSON.stringify(supplierName)}`,
        });
      }
    }
    if (!vatIdIsValid(vatId)) {
      issues.push({
        code: "vat_id",
        field: "supplier_vat_id",
        message: `invalid VAT ID format/checksum: ${JSON.stringify(vatId)}`,
      });
    }
    if (!ibanIsValid(iban)) {
      issues.push({
        code: "iban",
        field: "supplier_iban",
        message: `IBAN ${JSON.stringify(iban)} fails DE pattern or mod-97 check`,
      });
    }
    checkMoneyTotals(issues, fields, items);
  } else if (docType === "delivery_note") {
    checkDocNo(
      issues,
      strOf(fields.delivery_note_no),
      "delivery_note_no",
      DOC_NO_PATTERNS.delivery_note_no,
    );
    checkDateYear(issues, strOf(fields.delivery_date), "delivery_date");
    checkSupplier(issues, strOf(fields.supplier_name));
    checkDocNo(
      issues,
      strOf(fields.related_order_no),
      "related_order_no",
      DOC_NO_PATTERNS.related_order_no,
    );
    checkBuyer(issues, strOf(fields.buyer_name));
    let total = ZERO;
    for (const item of items) {
      total = addDecimals(total, decOf(item.quantity));
    }
    const declared = decOf(fields.total_quantity);
    if (!decimalsEqual(declared, total)) {
      issues.push({
        code: "total_quantity",
        field: "total_quantity",
        message: `total_quantity ${formatDecimal(declared)} != sum of quantities ${formatDecimal(total)}`,
      });
    }
  } else {
    checkDocNo(issues, strOf(fields.po_no), "po_no", DOC_NO_PATTERNS.po_no);
    checkDateYear(issues, strOf(fields.po_date), "po_date");
    checkSupplier(issues, strOf(fields.supplier_name));
    checkBuyer(issues, strOf(fields.buyer_name));
    const rawBuyerVat = strOf(fields.buyer_vat_id);
    const normalizedBuyerVat = normalizeVatId(rawBuyerVat);
    if (!vatIdIsValid(normalizedBuyerVat)) {
      issues.push({
        code: "vat_id",
        field: "buyer_vat_id",
        message: `invalid VAT ID format/checksum: ${JSON.stringify(rawBuyerVat)}`,
      });
    } else if (normalizedBuyerVat !== TENANT_VAT_ID) {
      issues.push({
        code: "party",
        field: "buyer_vat_id",
        message: `buyer_vat_id ${JSON.stringify(rawBuyerVat)} is not the tenant VAT ID`,
      });
    }
    checkMoneyTotals(issues, fields, items);
  }

  return issues;
}

// ---------------------------------------------------------------------------
// Normalized contract output (mirrors Python `contract_parts` for schema-valid models)
// ---------------------------------------------------------------------------

function normalizeValue(kind: ValueKind, value: unknown): unknown {
  if (kind === "decimal" || kind === "decimal-ge0" || kind === "decimal-gt0") {
    const parsed = parseDecimal(value);
    // Schema-valid decimals are canonicalized (trailing zeros preserved, outer
    // whitespace trimmed) exactly like Pydantic's `Decimal` → JSON string.
    return parsed === null ? value : formatDecimal(parsed);
  }
  return value;
}

/**
 * Contract-shaped output for a schema-valid payload: only the fields/line-item
 * keys from the schema, extras dropped, decimals formatted from the parsed
 * value. Strings/dates/units are kept as validated.
 */
function normalizeContract(
  docType: KnownDocType,
  fields: Record<string, unknown>,
  items: Record<string, unknown>[],
): { fields: Record<string, unknown>; line_items: Record<string, unknown>[] } {
  const schema = SCHEMAS[docType];
  const normalizedFields: Record<string, unknown> = {};
  for (const [name, kind] of schema.scalars) {
    normalizedFields[name] = normalizeValue(kind, fields[name]);
  }
  const normalizedItems = items.map((item) => {
    const row: Record<string, unknown> = {};
    for (const [name, kind] of schema.lineFields) {
      row[name] = normalizeValue(kind, item[name]);
    }
    return row;
  });
  return { fields: normalizedFields, line_items: normalizedItems };
}

// ---------------------------------------------------------------------------
// Public entry point
// ---------------------------------------------------------------------------

/**
 * Run the full deterministic validation ladder on a parsed LLM payload.
 * `parseError` mirrors the Python `parse_error=` keyword (for `json_invalid`).
 *
 * Output parts mirror Python `contract_parts`:
 * - When the payload is schema-valid (`schemaValid: true`, including semantic
 *   failures) `fields`/`line_items` are the normalized contract: only schema
 *   keys, extra keys dropped, decimals canonical strings preserving trailing
 *   zeros, dates/strings/units as validated.
 * - Otherwise (json_invalid, unknown_doc_type, missing_field, schema_invalid)
 *   `raw.fields` (when an object) and `raw.line_items` (when an array) pass
 *   through best-effort so a reviewer can see and fix raw values; only an
 *   unparseable payload yields `{}` / `[]`.
 * Neither form changes `verdict`, `review_reasons` or the stage at which
 * checking stops.
 */
export function validateExtraction(raw: unknown, parseError?: string | null): ValidationResult {
  const rawObject = isPlainObject(raw) ? raw : null;
  const passthroughFields: Record<string, unknown> =
    rawObject !== null && isPlainObject(rawObject.fields) ? rawObject.fields : {};
  const passthroughLineItems: unknown[] =
    rawObject !== null && Array.isArray(rawObject.line_items) ? rawObject.line_items : [];

  const stop = (
    docType: string | null,
    issues: ValidationIssue[],
    schemaValid = false,
    parts?: { fields: Record<string, unknown>; line_items: unknown[] },
  ): ValidationResult => ({
    doc_type: docType,
    verdict: issues.length === 0 ? "auto_approved" : "needs_review",
    review_reasons: uniqueSorted(issues.map((issue) => issue.code)),
    issues,
    schemaValid,
    fields: parts ? parts.fields : passthroughFields,
    line_items: parts ? parts.line_items : passthroughLineItems,
  });

  // Stage 1: parsed payload must be a JSON object.
  if (parseError != null || !isPlainObject(raw)) {
    const detail = parseError ?? "model output is not a JSON object";
    return stop(null, [{ code: "json_invalid", field: "", message: detail.slice(0, 300) }]);
  }

  // Stage 2: doc_type.
  const rawDocType = raw.doc_type;
  if (!isKnownDocType(rawDocType)) {
    const reported = typeof rawDocType === "string" ? rawDocType : null;
    return stop(reported, [
      {
        code: "unknown_doc_type",
        field: "doc_type",
        message: `doc_type ${JSON.stringify(rawDocType) ?? "null"} is not one of ${JSON.stringify(
          [...DOC_TYPES].sort(),
        )}`,
      },
    ]);
  }
  const docType: KnownDocType = rawDocType;

  // Stage 3: required-field presence / non-null.
  const rawFields = raw.fields;
  const rawLineItems = raw.line_items;
  if (!isPlainObject(rawFields)) {
    return stop(docType, [
      { code: "schema_invalid", field: "fields", message: "fields must be a JSON object" },
    ]);
  }
  if (rawLineItems === null || rawLineItems === undefined) {
    return stop(docType, [
      { code: "missing_field", field: "line_items", message: "line_items is missing or null" },
    ]);
  }
  if (!Array.isArray(rawLineItems)) {
    return stop(docType, [
      { code: "schema_invalid", field: "line_items", message: "line_items must be a list" },
    ]);
  }

  const presenceIssues: ValidationIssue[] = [];
  for (const name of REQUIRED_SCALARS[docType]) {
    if (rawFields[name] === null || rawFields[name] === undefined) {
      presenceIssues.push({
        code: "missing_field",
        field: name,
        message: `required field ${name} is missing or null`,
      });
    }
  }
  if (rawLineItems.length === 0) {
    presenceIssues.push({
      code: "schema_invalid",
      field: "line_items",
      message: "at least one line item is required",
    });
  } else {
    rawLineItems.forEach((item, index) => {
      if (!isPlainObject(item)) {
        // Non-object rows (including null) are a structural error, not a
        // missing field; mirrors Python's presence-stage check.
        presenceIssues.push({
          code: "schema_invalid",
          field: `line_items[${index}]`,
          message: "line item must be a JSON object",
        });
        return;
      }
      for (const name of REQUIRED_ITEM_FIELDS[docType]) {
        if (item[name] === null || item[name] === undefined) {
          presenceIssues.push({
            code: "missing_field",
            field: `line_items[${index}].${name}`,
            message: `required line-item field ${name} is missing or null`,
          });
        }
      }
    });
  }
  if (presenceIssues.length > 0) return stop(docType, presenceIssues);

  // Stage 4: schema validation (types, dates, decimals, row counts, units).
  const schema = SCHEMAS[docType];
  const schemaIssues: ValidationIssue[] = [];
  for (const [name, kind] of schema.scalars) {
    const message = checkKind(kind, rawFields[name]);
    if (message !== null) {
      schemaIssues.push({ code: "schema_invalid", field: name, message });
    }
  }
  if (rawLineItems.length > schema.maxItems) {
    schemaIssues.push({
      code: "schema_invalid",
      field: "line_items",
      message: `List should have at most ${schema.maxItems} items`,
    });
  }
  rawLineItems.forEach((item, index) => {
    const row = item as Record<string, unknown>;
    for (const [name, kind] of schema.lineFields) {
      const message = checkKind(kind, row[name]);
      if (message !== null) {
        schemaIssues.push({
          code: "schema_invalid",
          field: `line_items[${index}].${name}`,
          message,
        });
      }
    }
  });
  if (schemaIssues.length > 0) return stop(docType, schemaIssues.slice(0, 10));

  // Stage 5: semantic validators (collect every failing code). The payload is
  // schema-valid, so the contract-shaped normalized parts are returned even
  // when semantic checks fail.
  const items = rawLineItems as Record<string, unknown>[];
  const semanticIssues = validateSemantics(docType, rawFields, items);
  const normalized = normalizeContract(docType, rawFields, items);
  return stop(docType, semanticIssues, true, normalized);
}

/**
 * Map issue field paths (`supplier_iban`, `line_items[0].line_total`, …) to
 * sorted unique reason codes, for per-field and per-row UI badges.
 */
export function fieldIssueMap(result: ValidationResult): Record<string, string[]> {
  const map: Record<string, string[]> = {};
  for (const issue of result.issues) {
    const key = issue.field === "" ? "(payload)" : issue.field;
    const codes = map[key] ?? (map[key] = []);
    if (!codes.includes(issue.code)) codes.push(issue.code);
  }
  for (const key of Object.keys(map)) map[key].sort();
  return map;
}
