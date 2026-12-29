"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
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
  const [editSignal, setEditSignal] = useState(0);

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
        return {
          sample_id: sample.sample_id,
          doc_type: sample.doc_type,
          tier: sample.tier,
          image: sample.image,
          machine_verdict: validation.verdict,
          human_decision: decisions[sample.sample_id] ?? null,
          review_reasons: validation.review_reasons,
          fields: sampleData.fields,
          line_items: sampleData.line_items,
        };
      }),
    [edits, validations, decisions],
  );

  const autoCount = SAMPLES.filter(
    (sample) => validations[sample.sample_id]?.verdict === "auto_approved",
  ).length;
  const needsCount = SAMPLES.length - autoCount;
  const humanDecided = SAMPLES.filter((sample) => (decisions[sample.sample_id] ?? null) !== null).length;

  const selectSample = useCallback((sampleId: string) => {
    setSelectedId(sampleId);
  }, []);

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
    },
    [currentId],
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
    },
    [currentId],
  );

  const setDecision = useCallback(
    (decision: Exclude<HumanDecision, null>) => {
      if (!currentId) return;
      setDecisions((previous) => ({ ...previous, [currentId]: decision }));
    },
    [currentId],
  );

  // Keyboard shortcuts: ↑/↓ navigate, A approve, E edit, Escape leaves a field.
  // Ignored while focus is in an input/textarea/select (except Escape).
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

      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        if (SAMPLES.length === 0) return;
        event.preventDefault();
        const delta = event.key === "ArrowDown" ? 1 : -1;
        setSelectedId((previousId) => {
          const index = SAMPLES.findIndex((sample) => sample.sample_id === previousId);
          const nextIndex =
            index === -1 ? 0 : (index + delta + SAMPLES.length) % SAMPLES.length;
          return SAMPLES[nextIndex].sample_id;
        });
      } else if (event.key === "a" || event.key === "A") {
        if (!currentId) return;
        event.preventDefault();
        setDecisions((previous) => ({ ...previous, [currentId]: "approved" }));
      } else if (event.key === "e" || event.key === "E") {
        event.preventDefault();
        setEditSignal((value) => value + 1);
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [currentId]);

  const demoApiUrl = getDemoApiUrl();
  const currentData = current ? (edits[current.sample_id] ?? originalData(current)) : null;
  const currentValidation = current ? validations[current.sample_id] : null;

  return (
    <div className="min-h-screen">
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
          <aside className="min-w-0 space-y-5">
            <section aria-label="Queue overview" className="card p-3.5">
              <div className="mb-1.5 flex items-baseline justify-between gap-2">
                <h2 className="text-sm font-semibold text-slate-900">Review queue</h2>
                <span className="text-xs text-slate-600">{SAMPLES.length} samples</span>
              </div>
              <p role="status" aria-live="polite" className="mb-2.5 text-xs text-slate-600">
                {autoCount} auto-approved · {needsCount} need review · {humanDecided} of{" "}
                {SAMPLES.length} reviewed by a human
              </p>
              <SampleQueue items={queueItems} selectedId={currentId} onSelect={selectSample} />
              <p className="mt-3 border-t border-slate-200 pt-2.5 text-[11px] leading-5 text-slate-600">
                Shortcuts: <kbd className="rounded border border-slate-300 bg-slate-50 px-1 font-mono">↑</kbd>{" "}
                <kbd className="rounded border border-slate-300 bg-slate-50 px-1 font-mono">↓</kbd>{" "}
                navigate · <kbd className="rounded border border-slate-300 bg-slate-50 px-1 font-mono">A</kbd>{" "}
                approve · <kbd className="rounded border border-slate-300 bg-slate-50 px-1 font-mono">E</kbd>{" "}
                edit · <kbd className="rounded border border-slate-300 bg-slate-50 px-1 font-mono">Esc</kbd>{" "}
                leave field
              </p>
            </section>
            <section className="card p-3.5">
              <ExportButtons rows={exportRows} />
            </section>
          </aside>

          <section aria-label="Document review" className="card min-w-0 p-4 sm:p-5">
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
                humanDecision={decisions[current.sample_id] ?? null}
                edited={!sameData(currentData, originalData(current))}
                editSignal={editSignal}
                onFieldChange={handleFieldChange}
                onLineItemChange={handleLineItemChange}
                onApprove={() => setDecision("approved")}
                onNeedsReview={() => setDecision("needs_review")}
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
