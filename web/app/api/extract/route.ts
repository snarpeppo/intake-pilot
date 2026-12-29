/**
 * POST /api/extract — live demo extraction for the 3 canned samples
 * (docs/SPEC.md §7.2).
 *
 * Order of checks:
 *   1. INTAKE_DEMO_ENABLED === "true"              → else 403
 *   2. body ≤ 1024 bytes                           → else 413
 *   3. x-intake-demo-key === non-empty INTAKE_DEMO_KEY → else 401
 *   4. valid JSON object with ONLY sample_id (known live id) → else 400/422
 *   5. OPENCODE_API_KEY present                    → else 503
 *   6. provider call(s): 1 extraction + at most 1 repair within the shared
 *      time budget (TOTAL_BUDGET_MS < maxDuration); timeout → 504,
 *      provider failure → 502 (never leaks the API key)
 *   7. extracted doc_type must be null or match the requested live sample
 *      → else 502 (never return a mismatched payload)
 */

import samplesData from "@/data/samples.json";
import {
  DEFAULT_CHAT_URL,
  DEFAULT_MODEL,
  LlmError,
  extractWithRepair,
} from "@/lib/llm";
import type { SamplesData } from "@/lib/types";

export const runtime = "nodejs";
export const maxDuration = 60;

const MAX_BODY_BYTES = 1024;
const encoder = new TextEncoder();

function jsonResponse(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export async function POST(request: Request): Promise<Response> {
  // 1. Feature flag (kill switch is off by default).
  if (process.env.INTAKE_DEMO_ENABLED !== "true") {
    return jsonResponse({ error: "Live demo is disabled." }, 403);
  }

  // 2. Body size limit (bytes, not characters).
  let bodyText: string;
  try {
    bodyText = await request.text();
  } catch {
    return jsonResponse({ error: "Could not read request body." }, 400);
  }
  if (encoder.encode(bodyText).length > MAX_BODY_BYTES) {
    return jsonResponse({ error: "Request body is too large (limit 1 KB)." }, 413);
  }

  // 3. Shared secret added by the gate Worker.
  const expectedKey = process.env.INTAKE_DEMO_KEY ?? "";
  const providedKey = request.headers.get("x-intake-demo-key") ?? "";
  if (expectedKey.length === 0 || providedKey.length === 0 || providedKey !== expectedKey) {
    return jsonResponse({ error: "Missing or invalid demo key." }, 401);
  }

  // 4. Body shape: exactly {"sample_id": "<one of the live ids>"}.
  let parsedBody: unknown;
  try {
    parsedBody = JSON.parse(bodyText);
  } catch {
    return jsonResponse({ error: "Request body must be valid JSON." }, 400);
  }
  if (!isPlainObject(parsedBody)) {
    return jsonResponse({ error: "Request body must be a JSON object with only sample_id." }, 422);
  }
  const keys = Object.keys(parsedBody);
  if (keys.length !== 1 || keys[0] !== "sample_id" || typeof parsedBody.sample_id !== "string") {
    return jsonResponse({ error: "Request body must contain only sample_id (string)." }, 422);
  }
  const samples = samplesData as unknown as SamplesData;
  const live = samples.live.find((sample) => sample.sample_id === parsedBody.sample_id);
  if (!live) {
    return jsonResponse({ error: "Unknown sample_id." }, 422);
  }

  // 5. Server-side provider key.
  const apiKey = (process.env.OPENCODE_API_KEY ?? "").trim();
  if (apiKey.length === 0) {
    return jsonResponse({ error: "Live extraction is not configured." }, 503);
  }

  const model = (process.env.INTAKE_MODEL ?? "").trim() || samples.model || DEFAULT_MODEL;
  const chatUrl = (process.env.INTAKE_CHAT_URL ?? "").trim() || DEFAULT_CHAT_URL;

  try {
    const result = await extractWithRepair({
      apiKey,
      ocrText: live.ocr_text,
      systemPrompt: samples.system_prompt,
      promptTemplate: samples.prompt_template,
      model,
      chatUrl,
    });
    // Fail closed: a delivery-note request must never return an invoice payload
    // next to the delivery-note scan. `null` (unparseable/unknown type) is a
    // legitimate needs_review outcome and passes through.
    if (result.doc_type !== null && result.doc_type !== live.doc_type) {
      return jsonResponse({ error: "Extraction type does not match the requested sample." }, 502);
    }
    return jsonResponse(
      {
        sample_id: live.sample_id,
        doc_type: result.doc_type,
        fields: result.fields,
        line_items: result.line_items,
        verdict: result.verdict,
        review_reasons: result.review_reasons,
        trace: result.trace,
      },
      200,
    );
  } catch (error) {
    if (error instanceof LlmError) {
      if (error.kind === "timeout") {
        return jsonResponse({ error: "Live extraction timed out. Please try again." }, 504);
      }
      if (error.kind === "provider") {
        const message =
          error.status !== null
            ? `Upstream provider returned HTTP ${error.status}.`
            : "Upstream provider request failed.";
        return jsonResponse({ error: message }, 502);
      }
      return jsonResponse({ error: "Upstream provider returned an invalid response." }, 502);
    }
    return jsonResponse({ error: "Live extraction failed." }, 500);
  }
}
