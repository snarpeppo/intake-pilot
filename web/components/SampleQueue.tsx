"use client";

import { docTypeLabel } from "@/lib/fields";
import type { HumanDecision, PrecomputedSample, ValidationResult } from "@/lib/types";
import { HumanDecisionBadge, TierBadge } from "./Badges";
import { ValidationBadge } from "./ValidationBadge";

export interface QueueItem {
  sample: PrecomputedSample;
  validation: ValidationResult;
  humanDecision: HumanDecision;
  edited: boolean;
}

export interface SampleQueueProps {
  items: QueueItem[];
  selectedId: string;
  onSelect: (sampleId: string) => void;
}

/**
 * Review queue: 6 precomputed samples with doc type, tier, live machine verdict
 * and human decision. Selection is exposed via `aria-current` and visual state.
 */
export function SampleQueue({ items, selectedId, onSelect }: SampleQueueProps) {
  return (
    <nav aria-label="Sample queue">
      <ul className="grid grid-cols-2 gap-2 lg:grid-cols-1">
        {items.map(({ sample, validation, humanDecision, edited }) => {
          const selected = sample.sample_id === selectedId;
          return (
            <li key={sample.sample_id} className="min-w-0">
              <button
                type="button"
                data-sample-id={sample.sample_id}
                aria-current={selected ? "true" : undefined}
                onClick={() => onSelect(sample.sample_id)}
                className={`queue-item w-full rounded-lg border px-2.5 py-2 text-left transition-colors lg:px-3 lg:py-2.5 ${
                  selected
                    ? "border-blue-700 bg-blue-50 ring-1 ring-blue-700"
                    : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"
                }`}
              >
                <span className="flex items-center justify-between gap-1.5">
                  <span className="min-w-0 truncate font-mono text-xs font-bold text-slate-900">
                    {sample.sample_id}
                  </span>
                  <span className="shrink-0">
                    <TierBadge tier={sample.tier} />
                  </span>
                </span>
                <span className="mt-1.5 flex flex-wrap items-center justify-between gap-1.5">
                  <span className="min-w-0 truncate text-xs font-medium text-slate-700">
                    {docTypeLabel(sample.doc_type)}
                  </span>
                  <ValidationBadge verdict={validation.verdict} compact />
                </span>
                {(humanDecision !== null || edited) && (
                  <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
                    {humanDecision !== null && <HumanDecisionBadge decision={humanDecision} />}
                    {edited && (
                      <span className="inline-flex items-center rounded-full border border-blue-300 bg-blue-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-blue-800">
                        edited
                      </span>
                    )}
                  </span>
                )}
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
