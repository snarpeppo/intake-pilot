import { describe, expect, it } from "vitest";
import {
  buildCsv,
  buildJson,
  csvEscape,
  CSV_HEADER,
  downloadFile,
  type ExportRow,
} from "./export";

function sampleRow(overrides: Partial<ExportRow> = {}): ExportRow {
  return {
    sample_id: "tune-inv-001",
    doc_type: "invoice",
    tier: "noisy",
    image: "/samples/tune-inv-001.png",
    machine_verdict: "needs_review",
    human_decision: "needs_review",
    review_reasons: ["gross", "iban"],
    fields: {
      invoice_no: "RE-2026-3829",
      supplier_name: 'Alpha "Rohr", GmbH',
      invoice_date: "2026-09-13",
      note: "line1\nline2",
      net_amount: "18037.52",
      gross_amount: "21464.65",
    },
    line_items: [
      {
        description: 'Entlüftungsschlüssel 1/4", Ø 22 mm',
        quantity: "16",
        unit_price: "365.22",
        line_total: "5843.52",
      },
      { description: "T-Stück Ø 28 mm", quantity: "8", unit_price: "203.17", line_total: "1625.36" },
    ],
    ...overrides,
  };
}

/** Minimal RFC 4180 parser for assertions (handles quotes, commas, CRLF, embedded newlines). */
function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let inQuotes = false;
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (inQuotes) {
      if (char === '"' && text[index + 1] === '"') {
        cell += '"';
        index += 1;
      } else if (char === '"') {
        inQuotes = false;
      } else {
        cell += char;
      }
    } else if (char === '"') {
      inQuotes = true;
    } else if (char === ",") {
      row.push(cell);
      cell = "";
    } else if (char === "\r" && text[index + 1] === "\n") {
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
      index += 1;
    } else {
      cell += char;
    }
  }
  if (cell.length > 0 || row.length > 0) {
    row.push(cell);
    rows.push(row);
  }
  return rows;
}

describe("csvEscape", () => {
  it("leaves plain values untouched", () => {
    expect(csvEscape("plain")).toBe("plain");
    expect(csvEscape("123.45")).toBe("123.45");
    expect(csvEscape("")).toBe("");
  });

  it("wraps commas, quotes and newlines and doubles quotes", () => {
    expect(csvEscape("a,b")).toBe('"a,b"');
    expect(csvEscape('say "hi"')).toBe('"say ""hi"""');
    expect(csvEscape("line1\nline2")).toBe('"line1\nline2"');
    expect(csvEscape("a\r\nb")).toBe('"a\r\nb"');
  });
});

describe("buildCsv", () => {
  it("starts with the required header and uses CRLF line endings", () => {
    const csv = buildCsv([]);
    expect(csv).toBe(`${CSV_HEADER.join(",")}\r\n`);
    expect(csv).toBe(
      "sample_id,doc_type,tier,machine_verdict,human_decision,review_reasons,fields_json,line_items_json\r\n",
    );
  });

  it("escapes quotes, commas and newlines and round-trips JSON columns", () => {
    const row = sampleRow();
    const csv = buildCsv([row]);
    const parsed = parseCsv(csv);
    expect(parsed).toHaveLength(2);
    expect(parsed[0]).toEqual([...CSV_HEADER]);
    const cells = parsed[1];
    expect(cells).toHaveLength(8);
    expect(cells[0]).toBe("tune-inv-001");
    expect(cells[1]).toBe("invoice");
    expect(cells[2]).toBe("noisy");
    expect(cells[3]).toBe("needs_review");
    expect(cells[4]).toBe("needs_review");
    expect(cells[5]).toBe("gross|iban");
    expect(JSON.parse(cells[6])).toEqual(row.fields);
    expect(JSON.parse(cells[7])).toEqual(row.line_items);

    // The raw CSV doubles quotes inside quoted cells; the JSON survives verbatim.
    expect(csv).toContain('""supplier_name"":""Alpha \\""Rohr\\"", GmbH""');
    expect(csv).toContain('""description"":""Entlüftungsschlüssel 1/4\\"", Ø 22 mm""');
  });

  it("writes empty cells for a null human decision", () => {
    const csv = buildCsv([sampleRow({ human_decision: null, review_reasons: [] })]);
    const cells = parseCsv(csv)[1];
    expect(cells[4]).toBe("");
    expect(cells[5]).toBe("");
  });

  it("is deterministic across calls", () => {
    const rows = [sampleRow(), sampleRow({ sample_id: "tune-ddl-002", doc_type: "delivery_note" })];
    expect(buildCsv(rows)).toBe(buildCsv(rows));
  });

  it("produces one line per sample when cells contain no raw newlines", () => {
    const rows = [
      sampleRow(),
      sampleRow({ sample_id: "tune-po-001", doc_type: "purchase_order", human_decision: null }),
    ];
    const csv = buildCsv(rows);
    const lines = csv.split("\r\n");
    expect(lines).toHaveLength(4); // header + 2 rows + trailing empty
    expect(lines[3]).toBe("");
    for (const line of lines.slice(1, 3)) {
      expect(line.startsWith("tune-")).toBe(true);
    }
  });
});

describe("buildJson", () => {
  it("wraps samples with an injectable exported_at timestamp", () => {
    const rows = [sampleRow(), sampleRow({ sample_id: "tune-ddl-002", doc_type: "delivery_note" })];
    const exportedAt = "2026-12-29T12:00:00.000Z";
    const json = buildJson(rows, exportedAt);
    const parsed = JSON.parse(json);
    expect(Object.keys(parsed)).toEqual(["exported_at", "samples"]);
    expect(parsed.exported_at).toBe(exportedAt);
    expect(parsed.samples).toEqual(rows);
    expect(parsed.samples[0].line_items).toEqual(rows[0].line_items);
    expect(buildJson(rows, exportedAt)).toBe(json);
  });

  it("defaults exported_at to a valid ISO timestamp", () => {
    const parsed = JSON.parse(buildJson([sampleRow()]));
    expect(typeof parsed.exported_at).toBe("string");
    expect(new Date(parsed.exported_at).toISOString()).toBe(parsed.exported_at);
  });
});

describe("downloadFile", () => {
  it("is a safe no-op without DOM APIs (node environment)", () => {
    expect(typeof document).toBe("undefined");
    expect(() => downloadFile("x.csv", "text/csv", "a,b")).not.toThrow();
  });
});
