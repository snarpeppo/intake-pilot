"use client";

import { useState } from "react";
import { docTypeDetail } from "@/lib/fields";
import type {
  LiveExtractionResult,
  LiveSample,
  Trace,
  ValidationResult,
  Verdict,
} from "@/lib/types";
import { validateExtraction } from "@/lib/validators";
import { TierBadge } from "./Badges";
import { DocReview } from "./DocReview";

type LiveState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "success"; result: LiveExtractionResult };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asTrace(value: unknown): Trace | null {
  if (!isRecord(value)) return null;
  const {
    prompt_tokens,
    completion_tokens,
    total_tokens,
    allowance,
    latency_ms,
    repair_used,
    llm_calls,
    model,
  } = value;
  if (
    typeof prompt_tokens !== "number" ||
    typeof completion_tokens !== "number" ||
    typeof total_tokens !== "number" ||
    !(typeof allowance === "number" || allowance === null) ||
    typeof latency_ms !== "number" ||
    typeof repair_used !== "boolean" ||
    typeof llm_calls !== "number" ||
    typeof model !== "string"
  ) {
    return null;
  }
  return {
    prompt_tokens,
    completion_tokens,
    total_tokens,
    allowance,
    latency_ms,
    repair_used,
    llm_calls,
    model,
  };
}

function parseLiveResult(payload: unknown, expectedSampleId: string): LiveExtractionResult | null {
  if (!isRecord(payload)) return null;
  const { sample_id, doc_type, fields, line_items, verdict, review_reasons, trace } = payload;
  if (typeof sample_id !== "string" || sample_id !== expectedSampleId) return null;
  if (!(typeof doc_type === "string" || doc_type === null)) return null;
  if (!isRecord(fields) || !Array.isArray(line_items)) return null;
  if (verdict !== "auto_approved" && verdict !== "needs_review") return null;
  if (!Array.isArray(review_reasons) || !review_reasons.every((item) => typeof item === "string")) {
    return null;
  }
  const parsedTrace = asTrace(trace);
  if (!parsedTrace) return null;
  return {
    sample_id,
    doc_type,
    fields,
    line_items,
    verdict: verdict as Verdict,
    review_reasons,
    trace: parsedTrace,
  };
}

/** Map an HTTP error response to a friendly message (JSON `{error}` when present). */
async function describeHttpError(response: Response): Promise<string> {
  let detail = "";
  try {
    const data: unknown = await response.json();
    if (isRecord(data) && typeof data.error === "string") {
      detail = data.error;
    }
  } catch {
    // not JSON: fall back to the status code
  }

  const status = response.status;
  let base: string;
  if (status === 429) {
    base = "Daily demo cap reached (HTTP 429). Try again after midnight UTC.";
  } else if (status === 401 || status === 403) {
    base = `Live demo is disabled or the request was rejected (HTTP ${status}).`;
  } else if (status === 422) {
    base = "The live endpoint did not accept this sample request (HTTP 422).";
  } else if (status === 504) {
    base = "Live extraction timed out (HTTP 504). Please try again.";
  } else if (status >= 500) {
    base = `Live extraction failed on the server (HTTP ${status}).`;
  } else {
    base = `Live extraction failed (HTTP ${status}).`;
  }
  return detail ? `${base} Server said: ${detail}` : base;
}

function validationForResult(result: LiveExtractionResult): ValidationResult {
  const computed = validateExtraction({
    doc_type: result.doc_type,
    fields: result.fields,
    line_items: result.line_items,
  });
  return {
    ...computed,
    doc_type: result.doc_type,
    verdict: result.verdict,
    review_reasons: [...result.review_reasons].sort(),
  };
}

export interface LivePanelProps {
  samples: LiveSample[];
  apiUrl: string;
}

/**
 * Live extraction panel (rendered only when NEXT_PUBLIC_DEMO_API_URL is set).
 * POSTs `{sample_id}` to the gate Worker URL and renders the response in a
 * read-only review card with loading and error states.
 */
export function LivePanel({ samples, apiUrl }: LivePanelProps) {
  const [states, setStates] = useState<Record<string, LiveState>>({});
  const stateFor = (sampleId: string): LiveState => states[sampleId] ?? { status: "idle" };

  async function runLive(sample: LiveSample): Promise<void> {
    const sampleId = sample.sample_id;
    setStates((previous) => ({ ...previous, [sampleId]: { status: "loading" } }));
    try {
      const response = await fetch(apiUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sample_id: sampleId }),
      });
      if (!response.ok) {
        const message = await describeHttpError(response);
        setStates((previous) => ({ ...previous, [sampleId]: { status: "error", message } }));
        return;
      }
      let payload: unknown;
      try {
        payload = await response.json();
      } catch {
        setStates((previous) => ({
          ...previous,
          [sampleId]: {
            status: "error",
            message: "The live endpoint returned a response that was not JSON.",
          },
        }));
        return;
      }
      const result = parseLiveResult(payload, sampleId);
      if (!result) {
        setStates((previous) => ({
          ...previous,
          [sampleId]: {
            status: "error",
            message: "The live endpoint returned an unexpected response shape.",
          },
        }));
        return;
      }
      setStates((previous) => ({ ...previous, [sampleId]: { status: "success", result } }));
    } catch {
      setStates((previous) => ({
        ...previous,
        [sampleId]: {
          status: "error",
          message: "Network error — could not reach the live endpoint. Check your connection and try again.",
        },
      }));
    }
  }

  return (
    <section aria-labelledby="live-heading" className="card p-4 sm:p-5">
      <h2 id="live-heading" className="text-lg font-bold text-slate-900">
        Live extraction
      </h2>
      <p className="mt-1 max-w-3xl text-sm text-slate-600">
        Runs the 3 canned OCR samples through{" "}
        <code className="font-mono text-xs">POST /api/extract</code> via the gate Worker: one
        provider call plus at most one repair, re-validated by the same deterministic checks. The
        endpoint is feature-flagged and rate-limited.
      </p>

      <ul className="mt-4 grid gap-3 lg:grid-cols-3">
        {samples.map((sample) => {
          const state = stateFor(sample.sample_id);
          const loading = state.status === "loading";
          return (
            <li
              key={sample.sample_id}
              data-live-sample={sample.sample_id}
              className="flex gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3"
            >
              <img
                src={sample.image}
                alt={`Preview of live sample ${sample.sample_id}`}
                loading="lazy"
                className="h-28 w-20 shrink-0 rounded border border-slate-200 bg-white object-cover object-top"
              />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-xs font-bold text-slate-900">
                    {sample.sample_id}
                  </span>
                  <TierBadge tier={sample.tier} />
                </div>
                <p className="mt-1 text-xs text-slate-600">{docTypeDetail(sample.doc_type)}</p>
                <button
                  type="button"
                  className="btn btn-secondary mt-2.5 w-full px-2"
                  onClick={() => void runLive(sample)}
                  disabled={loading}
                  aria-label={`Run live extraction for ${sample.sample_id}`}
                >
                  {loading ? "Running…" : "Run live"}
                </button>
                {loading && (
                  <p role="status" className="mt-2 text-xs text-slate-600">
                    Calling the live endpoint…
                  </p>
                )}
                {state.status === "error" && (
                  <p
                    role="alert"
                    className="mt-2 rounded border border-red-300 bg-red-50 px-2 py-1.5 text-xs text-red-900"
                  >
                    {state.message}
                  </p>
                )}
              </div>
            </li>
          );
        })}
      </ul>

      {samples.map((sample) => {
        const state = stateFor(sample.sample_id);
        if (state.status !== "success") return null;
        const { result } = state;
        return (
          <div
            key={`live-result-${sample.sample_id}`}
            data-live-result={result.sample_id}
            className="mt-6 border-t border-slate-200 pt-5"
          >
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <h3 className="text-base font-bold text-slate-900">
                Live result · <span className="font-mono">{result.sample_id}</span>
              </h3>
              <span className="rounded-full border border-blue-300 bg-blue-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-blue-800">
                live
              </span>
            </div>
            <DocReview
              readOnly
              headingLevel="h4"
              sampleId={result.sample_id}
              docType={result.doc_type}
              tier={sample.tier}
              image={sample.image}
              fields={result.fields}
              lineItems={result.line_items}
              validation={validationForResult(result)}
              trace={result.trace}
              traceTitle="Live extraction trace"
            />
          </div>
        );
      })}
    </section>
  );
}
