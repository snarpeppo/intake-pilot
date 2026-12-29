import { reasonLabel } from "@/lib/fields";
import type { ValidationIssue } from "@/lib/types";

export interface ReasonListProps {
  reasons: string[];
  issues?: ValidationIssue[];
  passedText?: string;
}

/**
 * Sorted, de-duplicated reason codes with human-readable labels and the
 * specific issue messages that produced each code.
 */
export function ReasonList({
  reasons,
  issues = [],
  passedText = "All deterministic checks passed.",
}: ReasonListProps) {
  if (reasons.length === 0) {
    return (
      <p className="flex items-start gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-900">
        <span aria-hidden="true" className="font-bold">
          ✓
        </span>
        <span>{passedText}</span>
      </p>
    );
  }

  return (
    <ul aria-label="Review reasons" className="space-y-2">
      {reasons.map((code) => {
        const details = issues.filter((issue) => issue.code === code);
        return (
          <li
            key={code}
            data-reason={code}
            className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-amber-950"
          >
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <code className="rounded bg-amber-200/70 px-1.5 py-0.5 font-mono text-xs font-semibold text-amber-950">
                {code}
              </code>
              <span className="text-sm font-medium">{reasonLabel(code)}</span>
            </div>
            {details.length > 0 && (
              <ul className="mt-1.5 space-y-1 border-l-2 border-amber-300 pl-2.5 text-xs text-amber-900">
                {details.map((issue, index) => (
                  <li key={`${issue.field}-${index}`} className="break-words">
                    {issue.field && (
                      <code className="mr-1 font-mono font-semibold">{issue.field}</code>
                    )}
                    {issue.message}
                  </li>
                ))}
              </ul>
            )}
          </li>
        );
      })}
    </ul>
  );
}
