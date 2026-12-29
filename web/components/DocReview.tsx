"use client";

import { useEffect, useRef } from "react";
import {
  docTypeDetail,
  fieldLabel,
  fieldSpecsFor,
  lineFieldSpecsFor,
  tierLabel,
} from "@/lib/fields";
import type { HumanDecision, Trace, ValidationIssue, ValidationResult } from "@/lib/types";
import { fieldIssueMap } from "@/lib/validators";
import { HumanDecisionBadge, TierBadge } from "./Badges";
import { ChecksSummary } from "./ChecksSummary";
import { FieldRow } from "./FieldRow";
import { LineItemsTable } from "./LineItemsTable";
import { ReasonList } from "./ReasonList";
import { TraceSummary } from "./TraceSummary";
import { ValidationBadge } from "./ValidationBadge";

const EDITABLE_SELECTOR =
  'input:not([readonly]):not([disabled]), select:not([readonly]):not([disabled]), textarea:not([readonly]):not([disabled])';

export interface DocReviewProps {
  sampleId: string;
  docType: string | null;
  tier: string;
  image: string;
  fields: Record<string, unknown>;
  lineItems: unknown[];
  validation: ValidationResult;
  trace: Trace;
  humanDecision?: HumanDecision;
  edited?: boolean;
  /** The document was edited after the human decision was recorded. */
  decisionStale?: boolean;
  readOnly?: boolean;
  /** Increment to focus the first editable field (keyboard shortcut `E`). */
  editSignal?: number;
  onFieldChange?: (name: string, value: string) => void;
  onLineItemChange?: (index: number, field: string, value: string) => void;
  onApprove?: () => void;
  onNeedsReview?: () => void;
  onClearDecision?: () => void;
  headingLevel?: "h2" | "h3" | "h4";
  traceTitle?: string;
}

function issuesOnField(issues: ValidationIssue[], field: string): ValidationIssue[] {
  return issues.filter((issue) => issue.field === field);
}

/**
 * Review panel for one document: scan on the left; header, validation summary,
 * editable fields, line-item table, deterministic checks and trace on the right.
 * Editing calls back into page state; the parent re-validates with the TS port.
 */
export function DocReview({
  sampleId,
  docType,
  tier,
  image,
  fields,
  lineItems,
  validation,
  trace,
  humanDecision = null,
  edited = false,
  decisionStale = false,
  readOnly = false,
  editSignal = 0,
  onFieldChange,
  onLineItemChange,
  onApprove,
  onNeedsReview,
  onClearDecision,
  headingLevel = "h2",
  traceTitle,
}: DocReviewProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const Heading = headingLevel;

  useEffect(() => {
    if (readOnly || editSignal <= 0) return;
    const root = containerRef.current;
    if (!root) return;
    const first = root.querySelector<HTMLElement>(EDITABLE_SELECTOR);
    if (first) {
      first.focus();
      if (first instanceof HTMLInputElement) first.select();
    }
  }, [editSignal, readOnly]);

  const issueMap = fieldIssueMap(validation);
  const fieldSpecs = fieldSpecsFor(docType, fields);
  const lineFieldSpecs = lineFieldSpecsFor(docType, lineItems);
  const rowCount = Array.isArray(lineItems) ? lineItems.length : 0;

  return (
    <div
      ref={containerRef}
      className="grid gap-6 xl:grid-cols-[minmax(0,0.72fr)_minmax(0,1.28fr)]"
    >
      <figure className="min-w-0">
        <div className="card overflow-hidden bg-slate-100">
          <a
            href={image}
            target="_blank"
            rel="noreferrer"
            aria-label={`Open full-size scan for ${sampleId} ↗`}
            className="block cursor-zoom-in focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-blue-700"
          >
            <img
              src={image}
              alt={`Document scan ${sampleId} — ${docTypeDetail(docType)}, ${tierLabel(tier)} tier`}
              width={1654}
              height={2339}
              decoding="async"
              className="mx-auto block h-auto max-h-[78vh] w-auto max-w-full"
            />
          </a>
        </div>
        <figcaption className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
          <span>
            Synthetic document · {tierLabel(tier)} tier
          </span>
          <a
            href={image}
            target="_blank"
            rel="noreferrer"
            className="font-medium text-blue-700 underline underline-offset-2 hover:text-blue-900"
          >
            Open full-size scan ↗
          </a>
        </figcaption>
      </figure>

      <div className="min-w-0 space-y-6">
        <header className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <Heading className="font-mono text-lg font-bold tracking-tight text-slate-900">
                {sampleId}
              </Heading>
              <TierBadge tier={tier} />
              {edited && (
                <span className="rounded-full border border-blue-300 bg-blue-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-blue-800">
                  edited
                </span>
              )}
            </div>
            <p className="mt-1 text-sm text-slate-600">{docTypeDetail(docType)}</p>
          </div>
          <ValidationBadge verdict={validation.verdict} reasons={validation.review_reasons} />
        </header>

        {!readOnly && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                className="btn btn-approve"
                aria-pressed={humanDecision === "approved"}
                onClick={onApprove}
              >
                Approve
              </button>
              <button
                type="button"
                className="btn btn-review"
                aria-pressed={humanDecision === "needs_review"}
                onClick={onNeedsReview}
              >
                Flag for review
              </button>
              <HumanDecisionBadge
                decision={humanDecision}
                className={`sm:ml-2 ${decisionStale && humanDecision !== null ? "opacity-70" : ""}`}
              />
              {humanDecision !== null && onClearDecision && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={onClearDecision}
                >
                  Clear decision
                </button>
              )}
            </div>
          </div>
        )}

        {decisionStale && (
          <p
            role="alert"
            data-decision-stale="true"
            className="flex items-start gap-2 rounded-md border border-amber-400 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-950"
          >
            <span aria-hidden="true" className="font-bold">
              !
            </span>
            <span>
              Edited after decision — decision is stale, review again. Approve or flag the current
              values, or clear the decision.
            </span>
          </p>
        )}

        <section aria-label="Validation summary">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-600">
            Validation result
          </h3>
          <ReasonList reasons={validation.review_reasons} issues={validation.issues} />
        </section>

        <section aria-label="Extracted fields">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-600">
            Fields
          </h3>
          <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
            {fieldSpecs.map((spec) => {
              const fieldIssues = issuesOnField(validation.issues, spec.name);
              return (
                <FieldRow
                  key={spec.name}
                  name={spec.name}
                  label={fieldLabel(docType, spec.name)}
                  value={fields[spec.name]}
                  issues={issueMap[spec.name] ?? []}
                  issueMessages={fieldIssues.map((issue) => issue.message)}
                  readOnly={readOnly}
                  onChange={
                    readOnly ? undefined : (value) => onFieldChange?.(spec.name, value)
                  }
                />
              );
            })}
          </div>
        </section>

        <section aria-label="Line items">
          <div className="mb-2 flex items-baseline justify-between gap-2">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
              Line items
            </h3>
            <span className="text-xs text-slate-600">
              {rowCount} {rowCount === 1 ? "row" : "rows"}
            </span>
          </div>
          <LineItemsTable
            docType={docType}
            lineItems={lineItems}
            columns={lineFieldSpecs}
            issues={validation.issues}
            readOnly={readOnly}
            onCellChange={readOnly ? undefined : onLineItemChange}
          />
        </section>

        <section aria-label="Checks">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-600">
            Totals &amp; checks
          </h3>
          <ChecksSummary validation={validation} />
        </section>

        <TraceSummary trace={trace} title={traceTitle ?? "Extraction trace"} />
      </div>
    </div>
  );
}
