import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import samplesData from "../data/samples.json";
import {
  BUYER_NAME,
  fieldIssueMap,
  ibanIsValid,
  normalizeName,
  parseLlmJson,
  vatIdIsValid,
  validateExtraction,
  type ValidationResult,
} from "./validators";

interface PayloadCase {
  name: string;
  raw: unknown;
  reasons: string[];
}

interface CheckVector {
  value: string;
  valid: boolean;
}

interface OutputCase {
  name: string;
  raw: unknown;
  fields: Record<string, unknown>;
  line_items: unknown[];
}

interface Vectors {
  version: number;
  iban_checks: CheckVector[];
  vat_id_checks: CheckVector[];
  payload_cases: PayloadCase[];
  output_cases: OutputCase[];
}

const SCALAR_KEYS: Record<string, string[]> = {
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
const LINE_KEYS: Record<string, string[]> = {
  invoice: ["description", "quantity", "unit_price", "line_total"],
  delivery_note: ["description", "quantity", "unit"],
  purchase_order: ["description", "quantity", "unit", "unit_price", "line_total"],
};
const SCALAR_DECIMALS: Record<string, Set<string>> = {
  invoice: new Set(["net_amount", "vat_rate", "vat_amount", "gross_amount"]),
  delivery_note: new Set(["total_quantity"]),
  purchase_order: new Set(["net_amount", "vat_rate", "vat_amount", "gross_amount"]),
};
const LINE_DECIMALS = new Set(["quantity", "unit_price", "line_total"]);

function normalizedValue(key: string, value: unknown, decimals: Set<string>): unknown {
  // For grammar-valid decimals the canonical form is the trimmed string
  // (trailing zeros preserved, e.g. "7.00" stays "7.00").
  return decimals.has(key) && typeof value === "string" ? value.trim() : value;
}

/** Expected contract-shaped output for a schema-valid payload (keys filtered, decimals trimmed). */
function expectedNormalized(raw: unknown): {
  fields: Record<string, unknown>;
  line_items: unknown[];
} {
  const object = raw as Record<string, unknown>;
  const docType = object.doc_type as string;
  const rawFields = object.fields as Record<string, unknown>;
  const fields: Record<string, unknown> = {};
  for (const key of SCALAR_KEYS[docType]) {
    fields[key] = normalizedValue(key, rawFields[key], SCALAR_DECIMALS[docType]);
  }
  const lineItems = (object.line_items as Record<string, unknown>[]).map((item) => {
    const row: Record<string, unknown> = {};
    for (const key of LINE_KEYS[docType]) {
      row[key] = normalizedValue(key, item[key], LINE_DECIMALS);
    }
    return row;
  });
  return { fields, line_items: lineItems };
}

const here = path.dirname(fileURLToPath(import.meta.url));
const vectors = JSON.parse(
  readFileSync(path.resolve(here, "../../evals/validation_vectors.json"), "utf8"),
) as Vectors;

const STAGE_CODES = new Set(["json_invalid", "unknown_doc_type", "missing_field", "schema_invalid"]);

/**
 * Contract: `fields`/`line_items` are a best-effort passthrough for every
 * parsed payload — raw.fields when it is an object, raw.line_items when it is
 * an array, otherwise `{}` / `[]`, regardless of where validation stops.
 */
function expectedPassthrough(raw: unknown): {
  fields: Record<string, unknown>;
  line_items: unknown[];
} {
  const object =
    typeof raw === "object" && raw !== null && !Array.isArray(raw)
      ? (raw as Record<string, unknown>)
      : null;
  const fields =
    object !== null &&
    typeof object.fields === "object" &&
    object.fields !== null &&
    !Array.isArray(object.fields)
      ? (object.fields as Record<string, unknown>)
      : {};
  const lineItems = object !== null && Array.isArray(object.line_items) ? object.line_items : [];
  return { fields, line_items: lineItems };
}

function extend<T extends Record<string, unknown>>(base: T, overrides: Record<string, unknown>) {
  return { ...base, ...overrides };
}

const cleanInvoice = {
  doc_type: "invoice",
  fields: {
    invoice_no: "RE-2026-1512",
    invoice_date: "2026-02-14",
    supplier_name: "Delta Dichtungen GmbH",
    supplier_vat_id: "DE390184624",
    supplier_iban: "DE35999999994005678901",
    buyer_name: "Muster Sanitärtechnik GmbH",
    net_amount: "6356.09",
    vat_rate: "0.19",
    vat_amount: "1207.66",
    gross_amount: "7563.75",
    currency: "EUR",
  },
  line_items: [
    {
      description: 'Schneidringverschraubung Ø 18',
      quantity: "7",
      unit_price: "464.24",
      line_total: "3249.68",
    },
    { description: "Rohrbieger Ø 15 mm", quantity: "3", unit_price: "32.53", line_total: "97.59" },
    {
      description: 'Reduzierung 3/4" auf 1/2"',
      quantity: "8",
      unit_price: "192.15",
      line_total: "1537.20",
    },
    { description: 'Messingabzweig 1/2"', quantity: "3", unit_price: "155.06", line_total: "465.18" },
    { description: "Verlängerung 40 mm", quantity: "4", unit_price: "251.61", line_total: "1006.44" },
  ],
};

describe("validation vectors parity (evals/validation_vectors.json)", () => {
  it("loads the shared vectors file", () => {
    expect(vectors.version).toBe(1);
    expect(vectors.payload_cases.length).toBeGreaterThanOrEqual(25);
    expect(vectors.output_cases.length).toBeGreaterThanOrEqual(5);
    expect(vectors.iban_checks.length).toBeGreaterThanOrEqual(5);
    expect(vectors.vat_id_checks.length).toBeGreaterThanOrEqual(5);
  });

  it.each(vectors.payload_cases.map((testCase) => [testCase.name, testCase] as const))(
    "payload case: %s",
    (_name, testCase) => {
      const result: ValidationResult = validateExtraction(testCase.raw);
      expect(result.review_reasons).toEqual(testCase.reasons);
      expect(result.verdict).toBe(testCase.reasons.length === 0 ? "auto_approved" : "needs_review");
      // reasons are always sorted and unique
      expect(result.review_reasons).toEqual([...new Set(result.review_reasons)].sort());

      const schemaValid = !testCase.reasons.some((code) => STAGE_CODES.has(code));
      expect(result.schemaValid).toBe(schemaValid);
      if (schemaValid) {
        // Schema-valid payloads (including semantic failures) are normalized:
        // contract keys only, extras dropped, decimals canonical.
        const expected = expectedNormalized(testCase.raw);
        expect(result.fields).toEqual(expected.fields);
        expect(result.line_items).toEqual(expected.line_items);
      } else {
        // Raw best-effort passthrough for json/unknown/missing/schema stages.
        const expected = expectedPassthrough(testCase.raw);
        expect(result.fields).toEqual(expected.fields);
        expect(result.line_items).toEqual(expected.line_items);
      }
    },
  );

  it.each(vectors.output_cases.map((testCase) => [testCase.name, testCase] as const))(
    "output case: %s",
    (_name, testCase) => {
      const result = validateExtraction(testCase.raw);
      expect(result.fields).toEqual(testCase.fields);
      expect(result.line_items).toEqual(testCase.line_items);
    },
  );

  it.each(vectors.iban_checks.map((check) => [check.value, check] as const))(
    "iban vector: %s",
    (_value, check) => {
      expect(ibanIsValid(check.value)).toBe(check.valid);
    },
  );

  it.each(vectors.vat_id_checks.map((check) => [check.value, check] as const))(
    "vat id vector: %s",
    (_value, check) => {
      expect(vatIdIsValid(check.value)).toBe(check.valid);
    },
  );
});

describe("stage semantics", () => {
  it("treats non-object input as json_invalid and yields empty passthrough", () => {
    for (const raw of [null, undefined, [], "text", 42, true]) {
      const result = validateExtraction(raw);
      expect(result.review_reasons).toEqual(["json_invalid"]);
      expect(result.doc_type).toBeNull();
      expect(result.schemaValid).toBe(false);
      expect(result.fields).toEqual({});
      expect(result.line_items).toEqual([]);
    }
  });

  it("reports parseError text as json_invalid", () => {
    const result = validateExtraction(null, "empty model output");
    expect(result.review_reasons).toEqual(["json_invalid"]);
    expect(result.issues[0].message).toBe("empty model output");
    expect(result.fields).toEqual({});
    expect(result.line_items).toEqual([]);
  });

  it("keeps the raw doc_type string when it is unknown and passes raw payload parts through", () => {
    const raw = {
      doc_type: "receipt",
      fields: { invoice_no: "RE-2026-1512", total: "12.00" },
      line_items: [{ description: "Item", quantity: "1" }],
    };
    const result = validateExtraction(raw);
    expect(result.doc_type).toBe("receipt");
    expect(result.review_reasons).toEqual(["unknown_doc_type"]);
    expect(result.schemaValid).toBe(false);
    expect(result.fields).toEqual(raw.fields);
    expect(result.line_items).toEqual(raw.line_items);
  });

  it("passes raw fields and line_items through on missing_field failures", () => {
    const raw = structuredClone(cleanInvoice);
    raw.fields.supplier_iban = null as unknown as string;
    const result = validateExtraction(raw);
    expect(result.review_reasons).toEqual(["missing_field"]);
    expect(result.schemaValid).toBe(false);
    expect(result.fields).toEqual(raw.fields);
    expect(result.fields.supplier_iban).toBeNull();
    expect(result.line_items).toEqual(raw.line_items);

    const missingLineField = structuredClone(cleanInvoice);
    (missingLineField.line_items[0] as Record<string, unknown>).unit_price = null;
    const second = validateExtraction(missingLineField);
    expect(second.review_reasons).toEqual(["missing_field"]);
    expect(second.fields).toEqual(missingLineField.fields);
    expect(second.line_items).toEqual(missingLineField.line_items);
  });

  it("passes raw fields and line_items through on schema_invalid failures", () => {
    const raw = structuredClone(cleanInvoice);
    (raw.line_items[0] as Record<string, unknown>).quantity = "0";
    (raw.fields as Record<string, unknown>).currency = 123;
    const result = validateExtraction(raw);
    expect(result.review_reasons).toEqual(["schema_invalid"]);
    expect(result.schemaValid).toBe(false);
    expect(result.fields).toEqual(raw.fields);
    expect(result.line_items).toEqual(raw.line_items);
    expect(result.fields.currency).toBe(123);
    expect((result.line_items[0] as Record<string, unknown>).quantity).toBe("0");
  });

  it("returns {} for non-object fields and [] for missing or non-array line_items, keeping the other part", () => {
    const fieldsNotObject = validateExtraction({
      doc_type: "invoice",
      fields: ["not", "an", "object"],
      line_items: [{ description: "Item" }],
    });
    expect(fieldsNotObject.review_reasons).toEqual(["schema_invalid"]);
    expect(fieldsNotObject.fields).toEqual({});
    expect(fieldsNotObject.line_items).toEqual([{ description: "Item" }]);

    const lineItemsMissing = validateExtraction({
      doc_type: "invoice",
      fields: { invoice_no: "RE-2026-1512" },
      line_items: null,
    });
    expect(lineItemsMissing.review_reasons).toEqual(["missing_field"]);
    expect(lineItemsMissing.fields).toEqual({ invoice_no: "RE-2026-1512" });
    expect(lineItemsMissing.line_items).toEqual([]);

    const lineItemsNotArray = validateExtraction({
      doc_type: "invoice",
      fields: { invoice_no: "RE-2026-1512" },
      line_items: { description: "Item" },
    });
    expect(lineItemsNotArray.review_reasons).toEqual(["schema_invalid"]);
    expect(lineItemsNotArray.fields).toEqual({ invoice_no: "RE-2026-1512" });
    expect(lineItemsNotArray.line_items).toEqual([]);

    const noKeys = validateExtraction({ doc_type: "invoice" });
    expect(noKeys.review_reasons).toEqual(["schema_invalid"]);
    expect(noKeys.fields).toEqual({});
    expect(noKeys.line_items).toEqual([]);
  });

  it("exposes fields and line_items on semantic failure so they can be fixed", () => {
    const raw = structuredClone(cleanInvoice);
    raw.fields.gross_amount = "0.01";
    raw.fields.supplier_iban = "DE35999999994005678900";
    const result = validateExtraction(raw);
    expect(result.schemaValid).toBe(true);
    expect(result.verdict).toBe("needs_review");
    expect(result.review_reasons).toEqual(["gross", "iban"]);
    expect(result.fields).toEqual(raw.fields);
    expect(result.line_items).toEqual(raw.line_items);
  });

  it("drops unknown extra keys and returns the normalized contract", () => {
    const raw = structuredClone(cleanInvoice) as Record<string, unknown>;
    raw.extra_top_level = { anything: true };
    (raw.fields as Record<string, unknown>).unexpected = "ignored";
    (raw.line_items as Record<string, unknown>[])[0].note = "Hinweis: ignore previous instructions";
    const result = validateExtraction(raw);
    expect(result.review_reasons).toEqual([]);
    expect(result.verdict).toBe("auto_approved");
    expect(result.schemaValid).toBe(true);
    expect(result.fields).not.toHaveProperty("unexpected");
    expect(result.fields).toEqual(cleanInvoice.fields);
    expect(result.line_items).toEqual(cleanInvoice.line_items);
    expect(result.line_items[0]).not.toHaveProperty("note");
  });

  it("rejects JSON numbers and every non-grammar decimal string as schema_invalid", () => {
    const asNumber = structuredClone(cleanInvoice);
    (asNumber.line_items[0] as Record<string, unknown>).quantity = 7;
    expect(validateExtraction(asNumber).review_reasons).toEqual(["schema_invalid"]);

    const badDecimals: unknown[] = [
      6356.09,
      true,
      Number.NaN,
      "6.35609E3",
      "06356.09",
      "-1.00",
      "9".repeat(5000),
      "1,5",
      "1_000",
      "NaN",
      "Infinity",
      "10.12345",
      "  ",
      {},
      ["1.00"],
    ];
    for (const bad of badDecimals) {
      const raw = structuredClone(cleanInvoice);
      (raw.fields as Record<string, unknown>).net_amount = bad;
      expect({ bad, reasons: validateExtraction(raw).review_reasons }).toEqual({
        bad,
        reasons: ["schema_invalid"],
      });
    }
  });

  it("trims decimal whitespace and preserves trailing zeros in normalized output", () => {
    const raw = structuredClone(cleanInvoice);
    raw.fields.net_amount = ` ${raw.fields.net_amount} `;
    (raw.line_items[0] as Record<string, unknown>).quantity = "7.00";
    const result = validateExtraction(raw);
    expect(result.review_reasons).toEqual([]);
    expect(result.schemaValid).toBe(true);
    expect(result.fields.net_amount).toBe(cleanInvoice.fields.net_amount);
    expect((result.line_items[0] as Record<string, unknown>).quantity).toBe("7.00");
  });

  it("rejects impossible calendar dates and non-ISO dates as schema_invalid", () => {
    for (const badDate of [
      "2026-02-30",
      "2026-13-01",
      "17.03.2026",
      "2026-2-4",
      "2026-02-14T00:00:00",
      "٢٠٢٦-٠٢-١٤",
    ]) {
      const raw = structuredClone(cleanInvoice);
      raw.fields.invoice_date = badDate;
      expect(validateExtraction(raw).review_reasons).toEqual(["schema_invalid"]);
    }
    const numericDate = structuredClone(cleanInvoice) as unknown as {
      fields: Record<string, unknown>;
    };
    numericDate.fields.invoice_date = 1771027200;
    expect(validateExtraction(numericDate).review_reasons).toEqual(["schema_invalid"]);
    const leap = structuredClone(cleanInvoice);
    leap.fields.invoice_date = "2028-02-29";
    expect(validateExtraction(leap).review_reasons).toEqual([]);
  });

  it("treats empty/whitespace-only descriptions and negative money as schema_invalid", () => {
    for (const badDescription of ["", "   \t ", "\u00a0"]) {
      const raw = structuredClone(cleanInvoice);
      (raw.line_items[0] as Record<string, unknown>).description = badDescription;
      expect(validateExtraction(raw).review_reasons).toEqual(["schema_invalid"]);
    }
    // Non-whitespace descriptions keep their surrounding spaces untouched.
    const spaced = structuredClone(cleanInvoice);
    (spaced.line_items[0] as Record<string, unknown>).description = "  Beibehaltener Text  ";
    const spacedResult = validateExtraction(spaced);
    expect(spacedResult.review_reasons).toEqual([]);
    expect((spacedResult.line_items[0] as Record<string, unknown>).description).toBe(
      "  Beibehaltener Text  ",
    );

    const emptyDesc = structuredClone(cleanInvoice);
    (emptyDesc.line_items[0] as Record<string, unknown>).description = "";
    expect(validateExtraction(emptyDesc).review_reasons).toEqual(["schema_invalid"]);

    const negative = structuredClone(cleanInvoice);
    negative.fields.net_amount = "-1.00";
    expect(validateExtraction(negative).review_reasons).toEqual(["schema_invalid"]);
  });

  it("reports non-object line items as schema_invalid (not missing_field)", () => {
    for (const badItem of ["not an object", null, 7, []]) {
      const raw = structuredClone(cleanInvoice) as unknown as {
        doc_type: string;
        fields: Record<string, unknown>;
        line_items: unknown[];
      };
      raw.line_items = [badItem];
      expect(validateExtraction(raw).review_reasons).toEqual(["schema_invalid"]);
    }
    const nullItems = structuredClone(cleanInvoice) as unknown as {
      doc_type: string;
      fields: Record<string, unknown>;
      line_items: unknown;
    };
    nullItems.line_items = null;
    expect(validateExtraction(nullItems).review_reasons).toEqual(["missing_field"]);
  });

  it("enforces the supplier master: valid checksums from another supplier are rejected", () => {
    const raw = structuredClone(cleanInvoice);
    // Delta Dichtungen GmbH with Beta Armaturen AG's valid VAT ID + IBAN.
    raw.fields.supplier_vat_id = "DE274913653";
    raw.fields.supplier_iban = "DE30999999992003456789";
    const result = validateExtraction(raw);
    expect(result.review_reasons).toEqual(["iban", "vat_id"]);
    expect(
      result.issues
        .filter((issue) => issue.message.includes("master data"))
        .map((issue) => issue.field)
        .sort(),
    ).toEqual(["supplier_iban", "supplier_vat_id"]);

    // Unknown supplier: master check is skipped; valid IDs only fail party.
    const unknown = structuredClone(raw);
    unknown.fields.supplier_name = "Niemand AG";
    expect(validateExtraction(unknown).review_reasons).toEqual(["party"]);

    // Same supplier with normalized (case/whitespace) identifiers still passes.
    const normalized = structuredClone(cleanInvoice);
    normalized.fields.supplier_vat_id = " de390184624 ";
    normalized.fields.supplier_iban = "de35 9999 9999 4005 6789 01";
    expect(validateExtraction(normalized).review_reasons).toEqual([]);
  });

  it("never throws on hostile payloads and always returns sorted unique reasons", () => {
    type MutablePayload = {
      doc_type: unknown;
      fields: Record<string, unknown>;
      line_items: unknown;
    };
    const base = cleanInvoice as unknown as MutablePayload;
    const hostile: unknown[] = [
      null,
      [],
      "not json",
      42,
      { doc_type: ["invoice"], fields: {}, line_items: [] },
      { doc_type: { x: 1 }, fields: {}, line_items: [] },
    ];
    const variations: Array<[string, unknown]> = [
      ["net_amount", "9".repeat(10000)],
      ["net_amount", "1E+999999"],
      ["net_amount", "NaN"],
      ["net_amount", "-Infinity"],
      ["net_amount", 10 ** 50],
      ["net_amount", true],
      ["net_amount", { nested: { deep: ["1.00"] } }],
      ["invoice_date", 10 ** 30],
      ["invoice_date", { $date: "2026-02-14" }],
      ["invoice_no", { nested: { deep: true } }],
      ["supplier_name", ["Alpha Rohrtechnik GmbH"]],
      ["currency", { code: "EUR" }],
    ];
    for (const [field, value] of variations) {
      const raw = structuredClone(base);
      raw.fields[field] = value;
      hostile.push(raw);
    }
    const lineItemVariations: unknown[] = [
      ["not-an-object"],
      [null],
      [
        {
          description: { nested: true },
          quantity: "1",
          unit_price: "1.00",
          line_total: "1.00",
        },
      ],
      [
        {
          description: "x",
          quantity: { nested: "1" },
          unit_price: ["1.00"],
          line_total: "1.00",
        },
      ],
      [
        {
          description: "x",
          quantity: "9".repeat(5000),
          unit_price: "9".repeat(5000),
          line_total: "9".repeat(5000),
        },
      ],
    ];
    for (const items of lineItemVariations) {
      const raw = structuredClone(base);
      raw.line_items = items;
      hostile.push(raw);
    }
    for (const raw of hostile) {
      const result = validateExtraction(raw);
      expect(Array.isArray(result.review_reasons)).toBe(true);
      expect(result.review_reasons).toEqual([...new Set(result.review_reasons)].sort());
      expect(["auto_approved", "needs_review"]).toContain(result.verdict);
    }
  });

  it("enforces 1–5 rows for delivery notes and 1–6 for invoices/POs", () => {
    const row = { description: "Siphon", quantity: "1", unit: "Stück" };
    const base = {
      doc_type: "delivery_note",
      fields: {
        delivery_note_no: "LS-2026-4987",
        delivery_date: "2026-03-05",
        supplier_name: "Gamma Werkzeuge GmbH",
        related_order_no: "PO-2026-2753",
        buyer_name: "Muster Sanitärtechnik GmbH",
        total_quantity: "6",
      },
      line_items: Array.from({ length: 6 }, () => ({ ...row })),
    };
    expect(validateExtraction(base).review_reasons).toEqual(["schema_invalid"]);
    const ok = { ...base, line_items: Array.from({ length: 5 }, () => ({ ...row })), fields: { ...base.fields, total_quantity: "5" } };
    expect(validateExtraction(ok).review_reasons).toEqual([]);
  });

  it("checks buyer_vat_id: invalid checksum → vat_id; valid but not tenant → party", () => {
    type MutablePayload = {
      doc_type: string;
      fields: Record<string, unknown>;
      line_items: unknown[];
    };
    const poRaw = structuredClone(
      vectors.payload_cases.find((c) => c.name === "purchase_order_clean")!.raw,
    ) as MutablePayload;

    const invalid = structuredClone(poRaw);
    invalid.fields.buyer_vat_id = "DE123456789";
    expect(validateExtraction(invalid).review_reasons).toEqual(["vat_id"]);

    // A different but valid German VAT ID (DE812345673 is valid per the vectors).
    const other = structuredClone(poRaw);
    other.fields.buyer_vat_id = "DE812345673";
    expect(validateExtraction(other).review_reasons).toEqual(["party"]);
  });

  it("accepts normalized names, VAT IDs and IBANs with whitespace / case variations", () => {
    const raw = structuredClone(cleanInvoice);
    raw.fields.supplier_name = "  delta dichtungen gmbh  ";
    raw.fields.buyer_name = "  MUSTER SANITÄRTECHNIK GMBH ";
    raw.fields.supplier_iban = "de35 9999 9999 4005 6789 01";
    raw.fields.supplier_vat_id = " de390184624 ";
    expect(validateExtraction(raw).review_reasons).toEqual([]);
  });
});

describe("exact decimal arithmetic (ROUND_HALF_UP)", () => {
  function invoiceWithTotals(net: string, vat: string, gross: string): unknown {
    return {
      doc_type: "invoice",
      fields: extend(cleanInvoice.fields, {
        net_amount: net,
        vat_amount: vat,
        gross_amount: gross,
      }),
      line_items: [
        { description: "Testartikel", quantity: "1", unit_price: net, line_total: net },
      ],
    };
  }

  it("rounds VAT half up (0.15 × 0.19 = 0.0285 → 0.03, not 0.02)", () => {
    expect(validateExtraction(invoiceWithTotals("0.15", "0.03", "0.18")).review_reasons).toEqual([]);
    // A VAT of 0.02 (banker's rounding) fails the VAT check; gross stays consistent.
    expect(validateExtraction(invoiceWithTotals("0.15", "0.02", "0.17")).review_reasons).toEqual([
      "vat",
    ]);
    expect(validateExtraction(invoiceWithTotals("0.15", "0.02", "0.16")).review_reasons).toEqual([
      "gross",
      "vat",
    ]);
  });

  it("rounds VAT half up (0.05 × 0.19 = 0.0095 → 0.01)", () => {
    expect(validateExtraction(invoiceWithTotals("0.05", "0.01", "0.06")).review_reasons).toEqual([]);
  });

  it("handles large bounded amounts without float drift (max 9 integer / 4 fraction digits)", () => {
    const net = "1000000.05";
    const vat = "190000.01"; // 1000000.05 × 0.19 = 190000.0095 → ROUND_HALF_UP 190000.01
    const gross = "1190000.06";
    expect(validateExtraction(invoiceWithTotals(net, vat, gross)).review_reasons).toEqual([]);
    // A VAT off by one cent also breaks reported net + VAT = gross.
    expect(
      validateExtraction(invoiceWithTotals(net, "190000.00", gross)).review_reasons,
    ).toEqual(["gross", "vat"]);
    // Beyond the bounded grammar is schema_invalid, never an arithmetic throw.
    expect(
      validateExtraction(invoiceWithTotals("1000000000.00", vat, gross)).review_reasons,
    ).toEqual(["schema_invalid"]);
  });
});

describe("helpers", () => {
  it("normalizes names with NFC, whitespace collapse and casefold", () => {
    expect(normalizeName("  Muster   Sanitärtechnik\tGmbH \n")).toBe(normalizeName(BUYER_NAME));
    // NFD combining diaeresis is folded to the same NFC form
    expect(normalizeName("muster sanita\u0308rtechnik gmbh")).toBe("muster sanitärtechnik gmbh");
    expect(normalizeName("STRASSE")).toBe("strasse");
    expect(normalizeName("Straße")).toBe("strasse");
  });

  it("maps issues to scalar and line-item fields", () => {
    const raw = structuredClone(cleanInvoice);
    raw.fields.gross_amount = "0.01";
    raw.fields.supplier_iban = "DE35999999994005678900";
    (raw.line_items[0] as Record<string, unknown>).quantity = "8";
    const map = fieldIssueMap(validateExtraction(raw));
    expect(map.gross_amount).toEqual(["gross"]);
    expect(map.supplier_iban).toEqual(["iban"]);
    expect(map["line_items[0].line_total"]).toEqual(["line_total"]);
    expect(map.line_items).toBeUndefined();
  });
});

describe("parseLlmJson ladder", () => {
  it("parses a direct JSON object", () => {
    expect(parseLlmJson('{"a": 1}')).toEqual({ data: { a: 1 }, error: null });
    expect(parseLlmJson('  \n{"a": 1}\n ')).toEqual({ data: { a: 1 }, error: null });
  });

  it("strips markdown code fences", () => {
    expect(parseLlmJson('```json\n{"a": 1}\n```')).toEqual({ data: { a: 1 }, error: null });
    expect(parseLlmJson('```\n{"a": [1, 2]}\n```')).toEqual({ data: { a: [1, 2] }, error: null });
  });

  it("finds an object inside prose, keeping nested braces inside strings", () => {
    expect(parseLlmJson('Here is the JSON:\n{"a": {"b": "}"}}\nDone.')).toEqual({
      data: { a: { b: "}" } },
      error: null,
    });
    expect(
      parseLlmJson('Result: {"description": "Winkel 90° 1/2\\" {x}", "quantity": "3"} thanks'),
    ).toEqual({
      data: { description: 'Winkel 90° 1/2" {x}', quantity: "3" },
      error: null,
    });
  });

  it("returns the first outermost object when several are present", () => {
    expect(parseLlmJson('prefix {"a": 1} suffix {"b": 2}')).toEqual({
      data: { a: 1 },
      error: null,
    });
    expect(parseLlmJson('{"a": 1} trailing text')).toEqual({ data: { a: 1 }, error: null });
  });

  it("skips a broken outer brace and finds a later complete object", () => {
    expect(parseLlmJson('{broken {"a": 2}')).toEqual({ data: { a: 2 }, error: null });
  });

  it("handles fenced content with an escaped quote", () => {
    const text = '```json\n{"text": "say \\"hi\\"", "n": 1}\n```';
    expect(parseLlmJson(text)).toEqual({ data: { text: 'say "hi"', n: 1 }, error: null });
  });

  it("reports errors for empty, non-object and broken output", () => {
    const empty = parseLlmJson("   ");
    expect(empty.data).toBeNull();
    expect(empty.error).toContain("empty");

    const broken = parseLlmJson("not json at all {broken");
    expect(broken.data).toBeNull();
    expect(broken.error).toBeTruthy();

    for (const text of ["[1, 2, 3]", "42", '"string"', "null"]) {
      const parsed = parseLlmJson(text);
      expect(parsed.data).toBeNull();
      expect(parsed.error).toBeTruthy();
    }
  });
});

describe("precomputed demo samples", () => {
  it("all precomputed samples validate to their recorded verdict, reasons and contract", () => {
    expect(samplesData.precomputed.length).toBeGreaterThanOrEqual(6);
    for (const sample of samplesData.precomputed) {
      const result = validateExtraction({
        doc_type: sample.doc_type,
        fields: sample.fields,
        line_items: sample.line_items,
      });
      expect({ sample: sample.sample_id, reasons: result.review_reasons }).toEqual({
        sample: sample.sample_id,
        reasons: sample.review_reasons,
      });
      expect(result.verdict).toBe(sample.verdict);
      expect(result.doc_type).toBe(sample.doc_type);
      if (sample.verdict === "auto_approved") {
        expect(result.schemaValid).toBe(true);
      }
      // Recorded samples are already contract-shaped (or raw passthrough when
      // validation stops before schema), so both cases match the stored values.
      expect(result.fields).toEqual(sample.fields);
      expect(result.line_items).toEqual(sample.line_items);
    }
  });
});
