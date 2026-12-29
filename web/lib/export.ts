/**
 * Client-side export helpers for the review queue (CSV + JSON).
 * No network, no dependencies; deterministic output for tests.
 *
 * Provenance is explicit: the verdict/reasons produced by the machine pipeline
 * when the sample was committed (`original_*`) are kept separate from the live
 * deterministic validation of the values being exported (`current_*`). Editing
 * values never rewrites what the machine originally produced.
 */

import type { HumanDecision, Verdict } from "./types";

export interface ExportRow {
  sample_id: string;
  doc_type: string | null;
  tier?: string;
  image?: string;
  /** Verdict produced by the machine pipeline when the sample was committed. */
  original_machine_verdict: Verdict;
  /** Verdict from live validation of the fields/line_items exported now. */
  current_validation_verdict: Verdict;
  /** Review reasons recorded with the committed machine verdict. */
  original_review_reasons: string[];
  /** Review reasons from live validation of the values exported now. */
  current_review_reasons: string[];
  /** True when the exported values differ from the committed sample. */
  edited: boolean;
  human_decision: HumanDecision;
  /** True when a human decision exists but the values changed after it was recorded. */
  human_decision_stale: boolean;
  fields: Record<string, unknown>;
  line_items: unknown[];
}

export const CSV_HEADER = [
  "sample_id",
  "doc_type",
  "tier",
  "original_machine_verdict",
  "current_validation_verdict",
  "original_review_reasons",
  "current_review_reasons",
  "edited",
  "human_decision",
  "human_decision_stale",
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
      row.doc_type ?? "",
      row.tier ?? "",
      row.original_machine_verdict,
      row.current_validation_verdict,
      row.original_review_reasons.join("|"),
      row.current_review_reasons.join("|"),
      String(row.edited),
      row.human_decision ?? "",
      String(row.human_decision_stale),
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
