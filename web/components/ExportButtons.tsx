"use client";

import { useState } from "react";
import {
  buildCsv,
  buildJson,
  downloadFile,
  CSV_MIME,
  JSON_MIME,
  type ExportRow,
} from "@/lib/export";

export interface ExportButtonsProps {
  rows: ExportRow[];
  disabled?: boolean;
}

export const CSV_FILENAME = "intake-pilot-review.csv";
export const JSON_FILENAME = "intake-pilot-review.json";

/**
 * Client-side export of all samples with current edits, machine verdicts and
 * human decisions. Uses an in-memory Blob download; no network involved.
 * Export status is announced through a polite live region.
 */
export function ExportButtons({ rows, disabled = false }: ExportButtonsProps) {
  const [status, setStatus] = useState<string | null>(null);
  const isEmpty = rows.length === 0;
  const buttonsDisabled = disabled || isEmpty;
  const rowCount = `${rows.length} ${rows.length === 1 ? "row" : "rows"}`;

  const exportCsv = () => {
    downloadFile(CSV_FILENAME, CSV_MIME, buildCsv(rows));
    setStatus(`Exported CSV (${rowCount})`);
  };
  const exportJson = () => {
    downloadFile(JSON_FILENAME, JSON_MIME, buildJson(rows, new Date().toISOString()));
    setStatus(`Exported JSON (${rowCount})`);
  };

  return (
    <section aria-label="Export review">
      <h2 className="text-sm font-semibold text-slate-900">Export</h2>
      <p className="mt-1 text-xs text-slate-600">
        All {rows.length} samples with current edits, machine verdicts and human decisions. CSV and
        JSON are generated in your browser.
      </p>
      <div className="mt-2.5 flex flex-wrap gap-2">
        <button
          type="button"
          className="btn btn-secondary"
          onClick={exportCsv}
          disabled={buttonsDisabled}
        >
          Export CSV
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={exportJson}
          disabled={buttonsDisabled}
        >
          Export JSON
        </button>
      </div>
      <p
        aria-live="polite"
        aria-atomic="true"
        data-export-status="true"
        className={`mt-2 min-h-4 text-xs ${
          isEmpty ? "text-slate-600" : status ? "font-medium text-emerald-800" : "text-slate-600"
        }`}
      >
        {isEmpty ? "No samples to export." : (status ?? "")}
      </p>
    </section>
  );
}
