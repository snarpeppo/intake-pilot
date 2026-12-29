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
    original_machine_verdict: "auto_approved",
    current_validation_verdict: "needs_review",
    original_review_reasons: [],
    current_review_reasons: ["gross", "iban"],
    edited: true,
    human_decision: "needs_review",
    human_decision_stale: true,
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
  it("starts with the provenance header and uses CRLF line endings", () => {
    const csv = buildCsv([]);
    expect(csv).toBe(`${CSV_HEADER.join(",")}\r\n`);
    expect(csv).toBe(
      "sample_id,doc_type,tier,original_machine_verdict,current_validation_verdict," +
        "original_review_reasons,current_review_reasons,edited,human_decision," +
        "human_decision_stale,fields_json,line_items_json\r\n",
    );
  });

  it("escapes quotes, commas and newlines and round-trips JSON columns", () => {
    const row = sampleRow();
    const csv = buildCsv([row]);
    const parsed = parseCsv(csv);
    expect(parsed).toHaveLength(2);
    expect(parsed[0]).toEqual([...CSV_HEADER]);
    const cells = parsed[1];
    expect(cells).toHaveLength(12);
    expect(cells[0]).toBe("tune-inv-001");
    expect(cells[1]).toBe("invoice");
    expect(cells[2]).toBe("noisy");
    expect(cells[3]).toBe("auto_approved"); // original machine verdict
    expect(cells[4]).toBe("needs_review"); // current validation verdict
    expect(cells[5]).toBe(""); // original review reasons
    expect(cells[6]).toBe("gross|iban"); // current review reasons
    expect(cells[7]).toBe("true"); // edited
    expect(cells[8]).toBe("needs_review"); // human decision
    expect(cells[9]).toBe("true"); // human decision stale
    expect(JSON.parse(cells[10])).toEqual(row.fields);
    expect(JSON.parse(cells[11])).toEqual(row.line_items);

    // The raw CSV doubles quotes inside quoted cells; the JSON survives verbatim.
    expect(csv).toContain('""supplier_name"":""Alpha \\""Rohr\\"", GmbH""');
    expect(csv).toContain('""description"":""Entlüftungsschlüssel 1/4\\"", Ø 22 mm""');
  });

  it("writes empty cells for a null human decision and a null doc_type", () => {
    const row = sampleRow({
      doc_type: null,
      human_decision: null,
      human_decision_stale: false,
      current_review_reasons: [],
    });
    const csv = buildCsv([row]);
    const cells = parseCsv(csv)[1];
    expect(cells[1]).toBe("");
    expect(cells[4]).toBe("needs_review");
    expect(cells[6]).toBe("");
    expect(cells[8]).toBe("");
    expect(cells[9]).toBe("false");
  });

  it("keeps original provenance separate from edited values", () => {
    const row = sampleRow();
    expect(row.original_machine_verdict).toBe("auto_approved");
    expect(row.current_validation_verdict).toBe("needs_review");
    expect(row.original_review_reasons).toEqual([]);
    expect(row.current_review_reasons).toEqual(["gross", "iban"]);
    const csv = buildCsv([row]);
    const cells = parseCsv(csv)[1];
    expect(cells[3]).not.toBe(cells[4]);
    expect(cells[5]).not.toBe(cells[6]);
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
    expect(parsed.samples[0].original_machine_verdict).toBe("auto_approved");
    expect(parsed.samples[0].current_validation_verdict).toBe("needs_review");
    expect(parsed.samples[0].edited).toBe(true);
    expect(parsed.samples[0].human_decision_stale).toBe(true);
    expect(parsed.samples[0]).not.toHaveProperty("machine_verdict");
    expect(parsed.samples[0]).not.toHaveProperty("review_reasons");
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
