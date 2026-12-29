"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import samplesJson from "@/data/samples.json";
import { DocReview } from "@/components/DocReview";
import { ExportButtons } from "@/components/ExportButtons";
import { LivePanel } from "@/components/LivePanel";
import { SampleQueue, type QueueItem } from "@/components/SampleQueue";
import { getDemoApiUrl } from "@/lib/env";
import type { ExportRow } from "@/lib/export";
import type {
  HumanDecision,
  PrecomputedSample,
  SamplesData,
  ValidationResult,
} from "@/lib/types";
import { validateExtraction } from "@/lib/validators";

const data = samplesJson as unknown as SamplesData;
const SAMPLES: PrecomputedSample[] = data.precomputed;
const LIVE_SAMPLES = data.live;

const REPO_URL = "https://github.com/snarpeppo/intake-pilot";
const QUEUE_NAV_SELECTOR = 'nav[aria-label="Sample queue"]';

interface SampleData {
  fields: Record<string, unknown>;
  line_items: unknown[];
}

function originalData(sample: PrecomputedSample): SampleData {
  return { fields: sample.fields, line_items: sample.line_items };
}

function sameData(a: SampleData, b: SampleData): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

function validateSample(sample: PrecomputedSample, sampleData: SampleData): ValidationResult {
  // `doc_type` may be null (unparseable/unknown extraction); validateExtraction
  // treats that as an ordinary unknown_doc_type needs_review outcome.
  return validateExtraction({
    doc_type: sample.doc_type,
    fields: sampleData.fields,
    line_items: sampleData.line_items,
  });
}

export default function Page() {
  const [selectedId, setSelectedId] = useState<string>(SAMPLES[0]?.sample_id ?? "");
  const [edits, setEdits] = useState<Record<string, SampleData>>({});
  const [decisions, setDecisions] = useState<Record<string, HumanDecision>>({});
  // Samples whose human decision was recorded before a later edit to the values.
  const [decisionStale, setDecisionStale] = useState<Record<string, boolean>>({});
  // Set by queue keyboard navigation so focus follows the newly selected button.
  const pendingQueueFocusRef = useRef(false);

  const current = useMemo(
    () => SAMPLES.find((sample) => sample.sample_id === selectedId) ?? SAMPLES[0] ?? null,
    [selectedId],
  );
  const currentId = current?.sample_id ?? "";

  // Live validation of every sample (initial data or edited data) via the TS
  // validator port. Editing a field can flip the machine verdict.
  const validations = useMemo(() => {
    const map: Record<string, ValidationResult> = {};
    for (const sample of SAMPLES) {
      const sampleData = edits[sample.sample_id] ?? originalData(sample);
      map[sample.sample_id] = validateSample(sample, sampleData);
    }
    return map;
  }, [edits]);

  const queueItems: QueueItem[] = useMemo(
    () =>
      SAMPLES.map((sample) => {
        const sampleData = edits[sample.sample_id] ?? originalData(sample);
        return {
          sample,
          validation: validations[sample.sample_id],
          humanDecision: decisions[sample.sample_id] ?? null,
          edited: !sameData(sampleData, originalData(sample)),
        };
      }),
    [edits, validations, decisions],
  );

  const exportRows: ExportRow[] = useMemo(
    () =>
      SAMPLES.map((sample) => {
        const sampleData = edits[sample.sample_id] ?? originalData(sample);
        const validation = validations[sample.sample_id];
        const humanDecision = decisions[sample.sample_id] ?? null;
        return {
          sample_id: sample.sample_id,
          doc_type: sample.doc_type,
          tier: sample.tier,
          image: sample.image,
          // Provenance: what the machine produced stays separate from what live
          // validation says about the (possibly human-edited) exported values.
          original_machine_verdict: sample.verdict,
          current_validation_verdict: validation.verdict,
          original_review_reasons: sample.review_reasons,
          current_review_reasons: validation.review_reasons,
          edited: !sameData(sampleData, originalData(sample)),
          human_decision: humanDecision,
          human_decision_stale:
            humanDecision !== null && (decisionStale[sample.sample_id] ?? false),
          fields: sampleData.fields,
          line_items: sampleData.line_items,
        };
      }),
    [edits, validations, decisions, decisionStale],
  );

  const autoCount = SAMPLES.filter(
    (sample) => validations[sample.sample_id]?.verdict === "auto_approved",
  ).length;
  const needsCount = SAMPLES.length - autoCount;
  const humanDecided = SAMPLES.filter(
    (sample) => (decisions[sample.sample_id] ?? null) !== null,
  ).length;
  const staleCount = SAMPLES.filter(
    (sample) =>
      (decisions[sample.sample_id] ?? null) !== null &&
      (decisionStale[sample.sample_id] ?? false),
  ).length;

  const selectSample = useCallback((sampleId: string) => {
    setSelectedId(sampleId);
  }, []);

  const markDecisionStale = useCallback(
    (sampleId: string) => {
      // Only an existing decision can become stale; edits before any decision
      // leave nothing to invalidate.
      if ((decisions[sampleId] ?? null) === null) return;
      setDecisionStale((previous) =>
        previous[sampleId] ? previous : { ...previous, [sampleId]: true },
      );
    },
    [decisions],
  );

  const handleFieldChange = useCallback(
    (name: string, value: string) => {
      const sample = SAMPLES.find((candidate) => candidate.sample_id === currentId);
      if (!sample) return;
      setEdits((previous) => {
        const base = previous[sample.sample_id] ?? originalData(sample);
        return {
          ...previous,
          [sample.sample_id]: { ...base, fields: { ...base.fields, [name]: value } },
        };
      });
      markDecisionStale(sample.sample_id);
    },
    [currentId, markDecisionStale],
  );

  const handleLineItemChange = useCallback(
    (index: number, field: string, value: string) => {
      const sample = SAMPLES.find((candidate) => candidate.sample_id === currentId);
      if (!sample) return;
      setEdits((previous) => {
        const base = previous[sample.sample_id] ?? originalData(sample);
        const items = Array.isArray(base.line_items) ? [...base.line_items] : [];
        const existing = items[index];
        const row: Record<string, unknown> =
          typeof existing === "object" && existing !== null && !Array.isArray(existing)
            ? { ...(existing as Record<string, unknown>) }
            : {};
        row[field] = value;
        items[index] = row;
        return { ...previous, [sample.sample_id]: { ...base, line_items: items } };
      });
      markDecisionStale(sample.sample_id);
    },
    [currentId, markDecisionStale],
  );

  const setDecision = useCallback(
    (decision: Exclude<HumanDecision, null>) => {
      if (!currentId) return;
      setDecisions((previous) => ({ ...previous, [currentId]: decision }));
      // Recording a decision always covers the currently visible values.
      setDecisionStale((previous) => ({ ...previous, [currentId]: false }));
    },
    [currentId],
  );

  const clearDecision = useCallback(() => {
    if (!currentId) return;
    setDecisions((previous) => ({ ...previous, [currentId]: null }));
    setDecisionStale((previous) => ({ ...previous, [currentId]: false }));
  }, [currentId]);

  // Keyboard behaviour:
  //  - Escape blurs the focused editable field (only acts on editable targets).
  //  - ↑/↓ change the selected sample ONLY while focus is inside the sample
  //    queue navigation; elsewhere arrows keep their native scroll behaviour.
  //  - No bare letter shortcuts (A/E removed): decisions require explicit buttons.
  useEffect(() => {
    function isEditableTarget(target: EventTarget | null): target is HTMLElement {
      if (!(target instanceof HTMLElement)) return false;
      const tag = target.tagName;
      return (
        tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable
      );
    }

    function onKeyDown(event: KeyboardEvent) {
      const target = event.target;
      if (isEditableTarget(target)) {
        if (event.key === "Escape") target.blur();
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
      if (SAMPLES.length === 0) return;
      if (!(target instanceof Element)) return;
      if (!target.closest(QUEUE_NAV_SELECTOR)) return;

      event.preventDefault();
      const delta = event.key === "ArrowDown" ? 1 : -1;
      const index = SAMPLES.findIndex((sample) => sample.sample_id === selectedId);
      const nextIndex = index === -1 ? 0 : (index + delta + SAMPLES.length) % SAMPLES.length;
      const nextId = SAMPLES[nextIndex]?.sample_id;
      if (!nextId || nextId === selectedId) return;
      pendingQueueFocusRef.current = true;
      setSelectedId(nextId);
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selectedId]);

  // Move focus to the newly selected queue button after keyboard navigation.
  useEffect(() => {
    if (!pendingQueueFocusRef.current) return;
    pendingQueueFocusRef.current = false;
    const buttons = document.querySelectorAll<HTMLElement>(
      `${QUEUE_NAV_SELECTOR} [data-sample-id]`,
    );
    for (const button of Array.from(buttons)) {
      if (button.dataset.sampleId === selectedId) {
        button.focus();
        return;
      }
    }
  }, [selectedId]);

  const demoApiUrl = getDemoApiUrl();
  const currentData = current ? (edits[current.sample_id] ?? originalData(current)) : null;
  const currentValidation = current ? validations[current.sample_id] : null;
  const currentEdited =
    current && currentData ? !sameData(currentData, originalData(current)) : false;
  const currentHumanDecision = current ? (decisions[current.sample_id] ?? null) : null;
  const currentDecisionStale =
    currentHumanDecision !== null && current ? (decisionStale[current.sample_id] ?? false) : false;
  // The "Try it" edit targets the gross amount, which only invoice/PO samples have.
  const showTryIt =
    current?.doc_type === "invoice" || current?.doc_type === "purchase_order";

  return (
    <div className="min-h-screen">
      <a className="skip-link" href="#document-review">
        Skip to document review
      </a>
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-start justify-between gap-4 px-4 py-4 sm:px-6">
          <div className="min-w-0">
            <h1 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
              intake-pilot — review queue
            </h1>
            <p className="mt-1 max-w-3xl text-sm text-slate-600">
              OCR → validated LLM extraction → human review. All documents are synthetic and
              fictitious. The machine verdict is computed by deterministic validators, never by the
              model.
            </p>
          </div>
          <a
            href={REPO_URL}
            target="_blank"
            rel="noreferrer"
            className="btn btn-secondary shrink-0"
          >
            GitHub ↗
          </a>
        </div>
      </header>

      <main className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6">
        <div className="grid gap-6 lg:grid-cols-[19.5rem_minmax(0,1fr)]">
          <section
            aria-label="Queue overview"
            className="card order-2 min-w-0 p-3.5 lg:order-none lg:col-start-1 lg:row-start-1"
          >
            <div className="mb-1.5 flex items-baseline justify-between gap-2">
              <h2 className="text-sm font-semibold text-slate-900">Review queue</h2>
              <span className="text-xs text-slate-600">{SAMPLES.length} samples</span>
            </div>
            <p role="status" aria-live="polite" className="mb-2.5 text-xs text-slate-600">
              {autoCount} auto-approved · {needsCount} need review · {humanDecided} of{" "}
              {SAMPLES.length} reviewed by a human
              {staleCount > 0 ? ` (${staleCount} stale after edit)` : ""}
            </p>
            <SampleQueue items={queueItems} selectedId={currentId} onSelect={selectSample} />
            <p className="mt-3 border-t border-slate-200 pt-2.5 text-[11px] leading-5 text-slate-600">
              Keyboard: Tab to the queue,{" "}
              <kbd className="rounded border border-slate-300 bg-slate-50 px-1 font-mono">↑</kbd>{" "}
              <kbd className="rounded border border-slate-300 bg-slate-50 px-1 font-mono">↓</kbd>{" "}
              to change sample ·{" "}
              <kbd className="rounded border border-slate-300 bg-slate-50 px-1 font-mono">Esc</kbd>{" "}
              leaves a field.
            </p>
          </section>

          <section
            aria-label="Export"
            className="card order-3 min-w-0 p-3.5 lg:order-none lg:col-start-1 lg:row-start-2"
          >
            <ExportButtons rows={exportRows} />
          </section>

          <section
            id="document-review"
            aria-label="Document review"
            tabIndex={-1}
            className="card order-1 min-w-0 p-4 sm:p-5 lg:order-none lg:col-start-2 lg:row-start-1 lg:row-span-2"
          >
            {showTryIt && (
              <p className="mb-4 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-slate-700">
                <span className="font-semibold text-slate-900">Try it:</span> change the gross
                amount (<span lang="de">Bruttobetrag</span>) to{" "}
                <span className="font-mono">999.00</span> and watch the verdict flip to{" "}
                <span className="font-semibold">Needs review</span>.
              </p>
            )}
            {current && currentData && currentValidation ? (
              <DocReview
                sampleId={current.sample_id}
                docType={current.doc_type}
                tier={current.tier}
                image={current.image}
                fields={currentData.fields}
                lineItems={currentData.line_items}
                validation={currentValidation}
                trace={current.trace}
                humanDecision={currentHumanDecision}
                decisionStale={currentDecisionStale}
                edited={currentEdited}
                onFieldChange={handleFieldChange}
                onLineItemChange={handleLineItemChange}
                onApprove={() => setDecision("approved")}
                onNeedsReview={() => setDecision("needs_review")}
                onClearDecision={clearDecision}
              />
            ) : (
              <p className="text-sm text-slate-600">No samples available.</p>
            )}
          </section>
        </div>

        {demoApiUrl && (
          <div className="mt-6">
            <LivePanel samples={LIVE_SAMPLES} apiUrl={demoApiUrl} />
          </div>
        )}
      </main>

      <footer className="mx-auto max-w-[1440px] px-4 pb-8 text-xs text-slate-600 sm:px-6">
        Synthetic data only. Precomputed samples never touch the network. The TypeScript
        validators in <code className="font-mono">web/lib/validators.ts</code> are a parity port of
        the Python reference implementation.
      </footer>
    </div>
  );
}
