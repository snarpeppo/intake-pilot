"use client";

import { useId } from "react";

export interface FieldRowProps {
  name: string;
  label: string;
  value: unknown;
  /** Reason codes failing on this field (from `fieldIssueMap`). */
  issues?: string[];
  issueMessages?: string[];
  readOnly?: boolean;
  onChange?: (value: string) => void;
}

/** Text inputs keep values as strings (dates and decimals are strings too). */
export function displayValue(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

export function FieldRow({
  name,
  label,
  value,
  issues = [],
  issueMessages = [],
  readOnly = false,
  onChange,
}: FieldRowProps) {
  const inputId = useId();
  const statusId = `${inputId}-status`;
  const errorId = `${inputId}-error`;
  const hasIssues = issues.length > 0;
  const missing = value === null || value === undefined;
  const issueText = issueMessages.filter((message) => message.length > 0).join("; ");
  // Reason codes stay visible in the badge; the full messages live in an
  // sr-only node so assistive tech gets them via aria-describedby (not only title).
  const describedBy = hasIssues
    ? issueText
      ? `${statusId} ${errorId}`
      : statusId
    : undefined;

  return (
    <div className="min-w-0">
      <div className="mb-1 flex items-center justify-between gap-2">
        <label
          htmlFor={inputId}
          className="truncate text-xs font-semibold text-slate-700"
          title={`${label} (${name})`}
        >
          {label}
        </label>
        <span className="flex shrink-0 items-center gap-1.5">
          <span className="font-mono text-[10px] text-slate-500" aria-hidden="true">
            {name}
          </span>
          {hasIssues ? (
            <>
              <span
                id={statusId}
                title={issueMessages.join(" · ") || undefined}
                className="rounded border border-red-300 bg-red-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold leading-none text-red-800"
              >
                {issues.join(", ")}
              </span>
              {issueText && (
                <span id={errorId} className="sr-only">
                  {issueText}
                </span>
              )}
            </>
          ) : (
            <span
              id={statusId}
              className="rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold leading-none text-emerald-800"
            >
              OK
            </span>
          )}
        </span>
      </div>
      <input
        id={inputId}
        type="text"
        className="field-input"
        value={displayValue(value)}
        readOnly={readOnly}
        spellCheck={false}
        autoComplete="off"
        placeholder={missing ? "null — missing" : undefined}
        aria-invalid={hasIssues || undefined}
        aria-describedby={describedBy}
        onChange={(event) => onChange?.(event.target.value)}
      />
    </div>
  );
}
