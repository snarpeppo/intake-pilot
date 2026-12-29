import { tierLabel } from "@/lib/fields";
import type { HumanDecision } from "@/lib/types";

/** Scan-tier pill (text / scan / noisy). Kept neutral so verdict colors stand out. */
export function TierBadge({ tier }: { tier: string }) {
  const noisy = tier === "noisy";
  return (
    <span
      data-tier={tier}
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
        noisy
          ? "border-slate-700 bg-slate-800 text-white"
          : "border-slate-300 bg-slate-100 text-slate-700"
      }`}
    >
      {tierLabel(tier)}
    </span>
  );
}

/** Human review decision pill. */
export function HumanDecisionBadge({
  decision,
  className = "",
}: {
  decision: HumanDecision;
  className?: string;
}) {
  if (decision === "approved") {
    return (
      <span
        data-human-decision="approved"
        className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full border border-emerald-700 bg-emerald-700 px-2.5 py-0.5 text-xs font-semibold text-white ${className}`}
      >
        <span aria-hidden="true">✓</span>
        Human: approved
      </span>
    );
  }
  if (decision === "needs_review") {
    return (
      <span
        data-human-decision="needs_review"
        className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full border border-amber-500 bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-950 ${className}`}
      >
        <span aria-hidden="true">!</span>
        Human: needs review
      </span>
    );
  }
  return (
    <span
      data-human-decision="none"
      className={`inline-flex items-center whitespace-nowrap rounded-full border border-slate-300 bg-white px-2.5 py-0.5 text-xs font-medium text-slate-600 ${className}`}
    >
      No human decision yet
    </span>
  );
}
