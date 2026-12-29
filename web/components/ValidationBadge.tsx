import type { Verdict } from "@/lib/types";

export interface ValidationBadgeProps {
  verdict: Verdict;
  reasons?: string[];
  /** Compact variant for the queue (hides the raw code). */
  compact?: boolean;
  className?: string;
}

/**
 * Machine verdict pill: `auto_approved` (all deterministic checks passed) or
 * `needs_review` (one or more reason codes). The verdict comes from validators.
 */
export function ValidationBadge({
  verdict,
  reasons = [],
  compact = false,
  className = "",
}: ValidationBadgeProps) {
  const auto = verdict === "auto_approved";
  const title = auto
    ? "Auto-approved: all deterministic checks passed"
    : reasons.length > 0
      ? `Needs review: ${reasons.join(", ")}`
      : "Needs review: one or more deterministic checks failed";
  const palette = auto
    ? "border-emerald-300 bg-emerald-50 text-emerald-900"
    : "border-amber-400 bg-amber-50 text-amber-900";

  return (
    <span
      data-verdict={verdict}
      title={title}
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-semibold ${palette} ${className}`}
    >
      <span aria-hidden="true">{auto ? "✓" : "!"}</span>
      <span>{auto ? "Auto-approved" : "Needs review"}</span>
      {!compact && (
        <code className="font-mono text-[10px] font-medium opacity-75">{verdict}</code>
      )}
    </span>
  );
}
