/**
 * Client-side export helpers for the review queue (CSV + JSON).
 * No network, no dependencies; deterministic output for tests.
 */

import type { HumanDecision } from "./types";

export interface ExportRow {
  sample_id: string;
  doc_type: string;
  tier?: string;
  image?: string;
  machine_verdict: string;
  human_decision: HumanDecision;
  review_reasons: string[];
  fields: Record<string, unknown>;
  line_items: unknown[];
}

export const CSV_HEADER = [
  "sample_id",
  "doc_type",
  "tier",
  "machine_verdict",
  "human_decision",
  "review_reasons",
  "fields_json",
  "line_items_json",
] as const;

export const CSV_MIME = "text/csv;charset=utf-8";
export const JSON_MIME = "application/json";

/** RFC 4180 field escaping: double quotes, wrap fields with `,` `"` CR/LF. */
export function csvEscape(value: string): string {
  if (/[",\r\n]/.test(value)) {
    return `"${value.replace(/"/g, '""')}"`;
  }
  return value;
}

/** Build an RFC 4180 CSV (CRLF line endings, trailing CRLF). */
export function buildCsv(rows: ExportRow[]): string {
  const lines: string[] = [CSV_HEADER.join(",")];
  for (const row of rows) {
    const cells = [
      row.sample_id,
      row.doc_type,
      row.tier ?? "",
      row.machine_verdict,
      row.human_decision ?? "",
      row.review_reasons.join("|"),
      JSON.stringify(row.fields),
      JSON.stringify(row.line_items),
    ];
    lines.push(cells.map((cell) => csvEscape(String(cell))).join(","));
  }
  return `${lines.join("\r\n")}\r\n`;
}

/** Build the JSON export payload. `exportedAt` is injectable for tests. */
export function buildJson(rows: ExportRow[], exportedAt: string = new Date().toISOString()): string {
  return `${JSON.stringify({ exported_at: exportedAt, samples: rows }, null, 2)}\n`;
}

/**
 * Trigger a browser download via a Blob + temporary anchor. No-op-safe when
 * DOM/URL APIs are unavailable (SSR, non-browser tests).
 */
export function downloadFile(filename: string, mime: string, content: string): void {
  if (
    typeof document === "undefined" ||
    typeof URL === "undefined" ||
    typeof URL.createObjectURL !== "function"
  ) {
    return;
  }
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  if (typeof URL.revokeObjectURL === "function") {
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
}
