/**
 * Shared types for the intake-pilot review UI and the live extraction route.
 * Mirrors the contract in docs/SPEC.md §3 and §7.2.
 */

export type Verdict = "auto_approved" | "needs_review";
export type HumanDecision = "approved" | "needs_review" | null;
export type KnownDocType = "invoice" | "delivery_note" | "purchase_order";

export interface Trace {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  allowance: number | null;
  latency_ms: number;
  repair_used: boolean;
  llm_calls: number;
  model: string;
  /** Live responses only: authoritative totals restored after a repair attempt. */
  locked_totals?: string[];
}

export interface PrecomputedSample {
  sample_id: string;
  /** Extracted document type; `null` when the extraction was unparseable or unknown. */
  doc_type: string | null;
  tier: string;
  image: string;
  fields: Record<string, unknown>;
  line_items: unknown[];
  verdict: Verdict;
  review_reasons: string[];
  trace: Trace;
}

export interface LiveSample {
  sample_id: string;
  doc_type: string;
  tier: string;
  image: string;
  ocr_text: string;
}

export interface SamplesData {
  generated_from: string;
  model: string;
  prompt_version: string;
  prompt_sha256: string;
  prompt_template: string;
  system_prompt: string;
  precomputed: PrecomputedSample[];
  live: LiveSample[];
}

/** `POST /api/extract` success payload (docs/SPEC.md §7.2). */
export interface LiveExtractionResult {
  sample_id: string;
  doc_type: string | null;
  fields: Record<string, unknown>;
  line_items: unknown[];
  verdict: Verdict;
  review_reasons: string[];
  trace: Trace;
}

export interface ValidationIssue {
  code: string;
  field: string;
  message: string;
}

export interface ValidationResult {
  doc_type: string | null;
  verdict: Verdict;
  review_reasons: string[];
  issues: ValidationIssue[];
  schemaValid: boolean;
  fields: Record<string, unknown>;
  line_items: unknown[];
}
