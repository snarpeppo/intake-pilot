"use client";

import { Fragment } from "react";
import type { FieldSpec } from "@/lib/fields";
import type { ValidationIssue } from "@/lib/types";
import { UNITS } from "@/lib/validators";
import { displayValue } from "./FieldRow";

export interface LineItemsTableProps {
  docType: string | null;
  lineItems: unknown[];
  columns: FieldSpec[];
  issues: ValidationIssue[];
  readOnly?: boolean;
  onCellChange?: (index: number, field: string, value: string) => void;
}

function asRow(item: unknown): Record<string, unknown> {
  return typeof item === "object" && item !== null && !Array.isArray(item)
    ? (item as Record<string, unknown>)
    : {};
}

function uniqueCodes(issues: ValidationIssue[]): string[] {
  return Array.from(new Set(issues.map((issue) => issue.code)));
}

/**
 * Editable line-item table. Cells stay text inputs (dates/decimals are strings);
 * `unit` is a select over the four allowed literals. Failing rows get an inline
 * issue list directly below the row, and failing cells are marked aria-invalid.
 */
export function LineItemsTable({
  docType,
  lineItems,
  columns,
  issues,
  readOnly = false,
  onCellChange,
}: LineItemsTableProps) {
  const rows = Array.isArray(lineItems) ? lineItems : [];
  const tableIssues = issues.filter((issue) => issue.field === "line_items");
  const columnCount = columns.length + 1;

  return (
    <div>
      {tableIssues.length > 0 && (
        <ul className="mb-2 space-y-1 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
          {tableIssues.map((issue, index) => (
            <li key={index}>
              <code className="mr-1 font-mono font-semibold">{issue.code}</code>
              {issue.message}
            </li>
          ))}
        </ul>
      )}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[31rem] border-collapse text-left text-sm">
          <caption className="sr-only">
            Line items{docType ? ` for ${docType}` : ""}
          </caption>
          <thead>
            <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-600">
              <th scope="col" className="w-8 px-1 py-2 text-right font-semibold">
                #
              </th>
              {columns.map((column) => (
                <th
                  key={column.name}
                  scope="col"
                  className={`px-1.5 py-2 font-semibold ${
                    column.name === "description" ? "min-w-[10rem]" : "min-w-[5.25rem]"
                  }`}
                >
                  {column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={columnCount} className="px-2 py-3 text-sm text-slate-600">
                  No line items in this payload.
                </td>
              </tr>
            ) : (
              rows.map((item, index) => {
                const row = asRow(item);
                const rowPrefix = `line_items[${index}]`;
                const rowIssues = issues.filter(
                  (issue) =>
                    issue.field === rowPrefix || issue.field.startsWith(`${rowPrefix}.`),
                );
                return (
                  <Fragment key={index}>
                    <tr className="border-b border-slate-100 align-top">
                      <td className="px-1 py-2 text-right font-mono text-xs text-slate-600">
                        <span>{index + 1}</span>
                        {rowIssues.length > 0 && (
                          <span
                            className="ml-1 font-sans font-bold text-amber-700"
                            title={`${rowIssues.length} issue(s) in this row`}
                            aria-label={`Row ${index + 1} has issues`}
                          >
                            !
                          </span>
                        )}
                      </td>
                      {columns.map((column) => {
                        const cellValue = row[column.name];
                        const cellIssues = issues.filter(
                          (issue) => issue.field === `${rowPrefix}.${column.name}`,
                        );
                        const codes = uniqueCodes(cellIssues);
                        const invalid = codes.length > 0;
                        const ariaLabel = `Row ${index + 1} ${column.label}`;

                        if (readOnly) {
                          return (
                            <td key={column.name} className="px-1.5 py-2 align-top">
                              <span
                                className={`font-mono text-[13px] break-words ${
                                  invalid ? "font-semibold text-red-700" : "text-slate-800"
                                }`}
                                title={cellIssues.map((issue) => issue.message).join(" · ")}
                              >
                                {displayValue(cellValue) || "—"}
                              </span>
                            </td>
                          );
                        }

                        if (column.name === "unit") {
                          const current = displayValue(cellValue);
                          const options = (UNITS as readonly string[]).includes(current)
                            ? [...UNITS]
                            : current
                              ? [...UNITS, current]
                              : [...UNITS];
                          return (
                            <td key={column.name} className="min-w-[5.25rem] px-1.5 py-2">
                              <select
                                aria-label={ariaLabel}
                                aria-invalid={invalid || undefined}
                                className="field-input"
                                value={current}
                                onChange={(event) =>
                                  onCellChange?.(index, column.name, event.target.value)
                                }
                              >
                                {current === "" && <option value="">—</option>}
                                {options.map((unit) => (
                                  <option key={unit} value={unit}>
                                    {unit}
                                  </option>
                                ))}
                              </select>
                            </td>
                          );
                        }

                        return (
                          <td
                            key={column.name}
                            className={
                              column.name === "description"
                                ? "min-w-[10rem] px-1.5 py-2"
                                : "min-w-[5.25rem] px-1.5 py-2"
                            }
                          >
                            <input
                              type="text"
                              className="field-input"
                              aria-label={ariaLabel}
                              aria-invalid={invalid || undefined}
                              title={cellIssues.map((issue) => issue.message).join(" · ")}
                              value={displayValue(cellValue)}
                              placeholder={cellValue === null || cellValue === undefined ? "null" : undefined}
                              spellCheck={false}
                              autoComplete="off"
                              onChange={(event) =>
                                onCellChange?.(index, column.name, event.target.value)
                              }
                            />
                          </td>
                        );
                      })}
                    </tr>
                    {rowIssues.length > 0 && (
                      <tr className="border-b border-slate-100 bg-amber-50">
                        <td colSpan={columnCount} className="px-2 py-1.5">
                          <ul className="space-y-0.5 text-xs text-amber-950">
                            {rowIssues.map((issue, issueIndex) => (
                              <li key={issueIndex} className="break-words">
                                <span className="font-semibold">Row {index + 1}:</span>{" "}
                                <code className="font-mono font-semibold">{issue.code}</code>{" "}
                                {issue.message}
                              </li>
                            ))}
                          </ul>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
