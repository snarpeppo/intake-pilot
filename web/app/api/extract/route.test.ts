// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import samplesData from "@/data/samples.json";
import { POST } from "./route";

const API_KEY = "sk-test-secret-key-never-leak";
const DEMO_KEY = "demo-shared-secret";
const CHAT_URL = "https://opencode.ai/zen/go/v1/chat/completions";
// Derive live ids from samples.json so they always match the configured live set.
const SAMPLE_ID =
  samplesData.live.find((sample) => sample.doc_type === "invoice")?.sample_id ?? "tune-inv-002";
const DELIVERY_SAMPLE_ID =
  samplesData.live.find((sample) => sample.doc_type === "delivery_note")?.sample_id ??
  "tune-ddl-003";
const PRECOMPUTED_SAMPLE_ID = samplesData.precomputed[0]?.sample_id ?? "tune-inv-041";

const validInvoicePayload = {
  doc_type: "invoice",
  fields: {
    invoice_no: "RE-2026-3830",
    invoice_date: "2026-05-13",
    supplier_name: "Gamma Werkzeuge GmbH",
    supplier_vat_id: "DE551028474",
    supplier_iban: "DE30999999993004567890",
    buyer_name: "Muster Sanitärtechnik GmbH",
    net_amount: "3422.43",
    vat_rate: "0.19",
    vat_amount: "650.26",
    gross_amount: "4072.69",
    currency: "EUR",
  },
  line_items: [
    {
      description: 'Überwurfmutter 1/2"',
      quantity: "7",
      unit_price: "209.29",
      line_total: "1465.03",
    },
    {
      description: "Montageset Bad",
      quantity: "4",
      unit_price: "489.35",
      line_total: "1957.40",
    },
  ],
};

interface UsageOverrides {
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
  allowance?: number | null;
}

function providerResponse(content: string, usage: UsageOverrides = {}, status = 200): Response {
  return new Response(
    JSON.stringify({
      id: "chatcmpl-test",
      model: "deepseek-v4.1-flash",
      choices: [{ index: 0, message: { role: "assistant", content }, finish_reason: "stop" }],
      usage: {
        prompt_tokens: usage.prompt_tokens ?? 900,
        completion_tokens: usage.completion_tokens ?? 120,
        total_tokens: usage.total_tokens ?? 1020,
        cost: 0,
        opencode: { allowance: usage.allowance === undefined ? 0.00004 : usage.allowance },
      },
    }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

interface RequestOptions {
  key?: string | null;
}

function makeRequest(body: unknown, options: RequestOptions = {}): Request {
  const headers = new Headers({ "Content-Type": "application/json" });
  const key = options.key === undefined ? DEMO_KEY : options.key;
  if (key !== null) headers.set("x-intake-demo-key", key);
  return new Request("http://localhost/api/extract", {
    method: "POST",
    headers,
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

function liveOcrText(sampleId: string): string {
  const live = samplesData.live.find((sample) => sample.sample_id === sampleId);
  if (!live) throw new Error(`missing live sample ${sampleId}`);
  return live.ocr_text;
}

function stubFetch() {
  const fetchMock = vi.fn<typeof fetch>();
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function headerOf(init: RequestInit | undefined, name: string): string | null {
  return new Headers(init?.headers).get(name);
}

beforeEach(() => {
  vi.stubEnv("INTAKE_DEMO_ENABLED", "true");
  vi.stubEnv("INTAKE_DEMO_KEY", DEMO_KEY);
  vi.stubEnv("OPENCODE_API_KEY", API_KEY);
  // Keep defaults deterministic regardless of the shell environment.
  vi.stubEnv("INTAKE_MODEL", "");
  vi.stubEnv("INTAKE_CHAT_URL", "");
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("POST /api/extract — gates and request validation", () => {
  it("returns 403 when the feature flag is off (false or unset)", async () => {
    const fetchMock = stubFetch();
    vi.stubEnv("INTAKE_DEMO_ENABLED", "false");
    let res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(403);
    expect((await res.json()).error).toEqual(expect.any(String));

    vi.stubEnv("INTAKE_DEMO_ENABLED", undefined);
    res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 401 for a missing, wrong or empty demo key", async () => {
    const fetchMock = stubFetch();
    const missing = await POST(makeRequest({ sample_id: SAMPLE_ID }, { key: null }));
    expect(missing.status).toBe(401);

    const wrong = await POST(makeRequest({ sample_id: SAMPLE_ID }, { key: "not-the-key" }));
    expect(wrong.status).toBe(401);

    vi.stubEnv("INTAKE_DEMO_KEY", "");
    const emptyServerKey = await POST(makeRequest({ sample_id: SAMPLE_ID }, { key: "" }));
    expect(emptyServerKey.status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 413 for bodies over 1 KB, counting UTF-8 bytes, before the key check", async () => {
    const fetchMock = stubFetch();
    const padded = JSON.stringify({ sample_id: SAMPLE_ID, pad: "x".repeat(1500) });
    expect(padded.length).toBeGreaterThan(1024);
    const tooBig = await POST(makeRequest(padded, { key: null }));
    expect(tooBig.status).toBe(413);

    // 520 × "ä" is 1040 bytes but only 520 characters.
    const multibyte = `{"sample_id":"${"ä".repeat(520)}"}`;
    expect(multibyte.length).toBeLessThan(1024);
    expect(new TextEncoder().encode(multibyte).length).toBeGreaterThan(1024);
    const multibyteRes = await POST(makeRequest(multibyte));
    expect(multibyteRes.status).toBe(413);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 400 for invalid JSON", async () => {
    const fetchMock = stubFetch();
    const res = await POST(makeRequest("{not valid json"));
    expect(res.status).toBe(400);
    expect((await res.json()).error).toEqual(expect.any(String));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 422 for an unknown sample_id, wrong shape or extra keys", async () => {
    const fetchMock = stubFetch();
    const cases: unknown[] = [
      { sample_id: "does-not-exist" },
      { sample_id: PRECOMPUTED_SAMPLE_ID }, // precomputed, not one of the 3 live ids
      { sample_id: SAMPLE_ID, extra: true },
      { sample_id: 42 },
      { sample_id: SAMPLE_ID, note: "ignored?" },
      {},
      [],
      '"tune-inv-002"', // valid JSON, but not an object
      null,
    ];
    for (const body of cases) {
      const res = await POST(makeRequest(body));
      expect({ body, status: res.status }).toEqual({ body, status: 422 });
      expect((await res.json()).error).toEqual(expect.any(String));
    }
    const extraKey = await POST(makeRequest({ sample_id: SAMPLE_ID, extra: true }));
    expect(extraKey.status).toBe(422);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 503 when OPENCODE_API_KEY is not configured", async () => {
    const fetchMock = stubFetch();
    vi.stubEnv("OPENCODE_API_KEY", "   ");
    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(503);
    const text = await res.text();
    expect(JSON.parse(text).error).toEqual(expect.any(String));
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("POST /api/extract — happy path", () => {
  it("calls the provider once and returns the validated contract with trace", async () => {
    const fetchMock = stubFetch();
    fetchMock.mockResolvedValueOnce(providerResponse(JSON.stringify(validInvoicePayload)));

    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toContain("application/json");

    const body = await res.json();
    expect(body).toEqual({
      sample_id: SAMPLE_ID,
      doc_type: "invoice",
      fields: validInvoicePayload.fields,
      line_items: validInvoicePayload.line_items,
      verdict: "auto_approved",
      review_reasons: [],
      trace: {
        prompt_tokens: 900,
        completion_tokens: 120,
        total_tokens: 1020,
        allowance: 0.00004,
        latency_ms: expect.any(Number),
        repair_used: false,
        llm_calls: 1,
        model: "deepseek-v4.1-flash",
        locked_totals: [],
      },
    });
    expect(body.trace.latency_ms).toBeGreaterThanOrEqual(0);
    expect(Number.isInteger(body.trace.latency_ms)).toBe(true);
    // usage.cost is ignored (it was 0 in the provider response)
    expect(body.trace.allowance).toBe(0.00004);
    expect(JSON.stringify(body)).not.toContain("cost");

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(CHAT_URL);
    expect(init?.method).toBe("POST");
    expect(init?.signal).toBeInstanceOf(AbortSignal);
    expect(headerOf(init, "authorization")).toBe(`Bearer ${API_KEY}`);
    expect(headerOf(init, "x-opencode-session")).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i,
    );
    expect(headerOf(init, "user-agent")).toBe("intake-pilot-web/0.2");
    expect(headerOf(init, "content-type")).toBe("application/json");

    const requestBody = JSON.parse(String(init?.body));
    expect(requestBody.model).toBe("deepseek-v4.1-flash");
    expect(requestBody.max_tokens).toBe(1200);
    expect(requestBody.temperature).toBe(0);
    expect(Object.keys(requestBody).sort()).toEqual(
      ["max_tokens", "messages", "model", "temperature"].sort(),
    );
    expect(requestBody.messages).toHaveLength(2);
    expect(requestBody.messages[0]).toEqual({
      role: "system",
      content: samplesData.system_prompt,
    });
    expect(requestBody.messages[1].role).toBe("user");
    const ocr = liveOcrText(SAMPLE_ID).trim();
    expect(requestBody.messages[1].content).toBe(
      samplesData.prompt_template.replace("{{document_text}}", ocr),
    );
    expect(requestBody.messages[1].content).toContain(ocr);
    expect(requestBody.messages[1].content).not.toContain("{{document_text}}");
  });

  it("honours INTAKE_MODEL and INTAKE_CHAT_URL overrides", async () => {
    const fetchMock = stubFetch();
    vi.stubEnv("INTAKE_MODEL", "custom-model-v9");
    vi.stubEnv("INTAKE_CHAT_URL", "https://provider.example.test/v1/chat");
    fetchMock.mockResolvedValueOnce(providerResponse(JSON.stringify(validInvoicePayload)));

    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.trace.model).toBe("custom-model-v9");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("https://provider.example.test/v1/chat");
    expect(JSON.parse(String(init?.body)).model).toBe("custom-model-v9");
  });

  it("reports allowance as null when the provider omits usage.opencode.allowance", async () => {
    const fetchMock = stubFetch();
    const payload = JSON.parse(JSON.stringify(validInvoicePayload));
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          choices: [{ message: { role: "assistant", content: JSON.stringify(payload) } }],
          usage: { prompt_tokens: 10, completion_tokens: 5, total_tokens: 15, cost: 0.99 },
        }),
        { status: 200 },
      ),
    );
    // The invoice payload matches the requested invoice live sample; the
    // allowance/cost handling is the point of this test.
    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.trace.allowance).toBeNull();
    expect(body.trace.total_tokens).toBe(15);
  });
});

describe("POST /api/extract — doc_type must match the requested live sample", () => {
  it("fails closed with 502 when a delivery-note request returns an invoice payload", async () => {
    const fetchMock = stubFetch();
    fetchMock.mockResolvedValueOnce(providerResponse(JSON.stringify(validInvoicePayload)));

    const res = await POST(makeRequest({ sample_id: DELIVERY_SAMPLE_ID }));
    expect(res.status).toBe(502);
    expect(res.headers.get("content-type")).toContain("application/json");

    const text = await res.text();
    const body = JSON.parse(text);
    expect(body).toEqual({ error: "Extraction type does not match the requested sample." });
    // The mismatched payload must never be returned.
    expect(body).not.toHaveProperty("fields");
    expect(body).not.toHaveProperty("line_items");
    expect(body).not.toHaveProperty("verdict");
    expect(body).not.toHaveProperty("trace");
    expect(text).not.toContain("RE-2026-3830");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("also rejects a mismatched non-null doc_type when repair was used", async () => {
    const fetchMock = stubFetch();
    const badGross = structuredClone(validInvoicePayload);
    badGross.fields.gross_amount = "0.01";
    fetchMock
      .mockResolvedValueOnce(providerResponse(JSON.stringify(badGross)))
      .mockResolvedValueOnce(providerResponse(JSON.stringify(validInvoicePayload)));

    const res = await POST(makeRequest({ sample_id: DELIVERY_SAMPLE_ID }));
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({
      error: "Extraction type does not match the requested sample.",
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("lets a null doc_type (unparseable extraction) through as needs_review", async () => {
    const fetchMock = stubFetch();
    fetchMock
      .mockResolvedValueOnce(providerResponse("not json at all"))
      .mockResolvedValueOnce(providerResponse("still not json"));

    const res = await POST(makeRequest({ sample_id: DELIVERY_SAMPLE_ID }));
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.doc_type).toBeNull();
    expect(body.verdict).toBe("needs_review");
    expect(body.review_reasons).toEqual(["json_invalid"]);
    expect(body.trace.repair_used).toBe(true);
    expect(body.trace.llm_calls).toBe(2);
    expect(body.trace.locked_totals).toEqual([]);
  });
});

describe("POST /api/extract — repair and errors", () => {
  it("makes exactly one repair call with the same session and sums usage", async () => {
    const fetchMock = stubFetch();
    fetchMock
      .mockResolvedValueOnce(
        providerResponse("Sure! Here is the result: not actually JSON", {
          prompt_tokens: 500,
          completion_tokens: 10,
          total_tokens: 510,
          allowance: 0.00002,
        }),
      )
      .mockResolvedValueOnce(
        providerResponse(JSON.stringify(validInvoicePayload), {
          prompt_tokens: 900,
          completion_tokens: 120,
          total_tokens: 1020,
          allowance: 0.00004,
        }),
      );

    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.verdict).toBe("auto_approved");
    expect(body.review_reasons).toEqual([]);
    expect(body.fields).toEqual(validInvoicePayload.fields);
    expect(body.trace.repair_used).toBe(true);
    expect(body.trace.llm_calls).toBe(2);
    expect(body.trace.prompt_tokens).toBe(1400);
    expect(body.trace.completion_tokens).toBe(130);
    expect(body.trace.total_tokens).toBe(1530);
    expect(body.trace.allowance).toBeCloseTo(0.00006, 12);

    expect(fetchMock).toHaveBeenCalledTimes(2);
    const [firstUrl, firstInit] = fetchMock.mock.calls[0];
    const [secondUrl, secondInit] = fetchMock.mock.calls[1];
    expect(firstUrl).toBe(CHAT_URL);
    expect(secondUrl).toBe(CHAT_URL);
    const firstSession = headerOf(firstInit, "x-opencode-session");
    const secondSession = headerOf(secondInit, "x-opencode-session");
    expect(firstSession).toBeTruthy();
    expect(secondSession).toBe(firstSession);

    const firstBody = JSON.parse(String(firstInit?.body));
    const secondBody = JSON.parse(String(secondInit?.body));
    expect(secondBody.model).toBe(firstBody.model);
    expect(secondBody.max_tokens).toBe(1200);
    expect(secondBody.temperature).toBe(0);
    expect(secondBody.messages).toHaveLength(4);
    expect(secondBody.messages.map((m: { role: string }) => m.role)).toEqual([
      "system",
      "user",
      "assistant",
      "user",
    ]);
    expect(secondBody.messages[0]).toEqual(firstBody.messages[0]);
    expect(secondBody.messages[1]).toEqual(firstBody.messages[1]);
    expect(secondBody.messages[2].content).toBe(
      "Sure! Here is the result: not actually JSON",
    );
    const repairPrompt: string = secondBody.messages[3].content;
    expect(repairPrompt).toContain("- [json_invalid]");
    expect(repairPrompt).toContain("untrusted data");
    expect(repairPrompt).toContain("YYYY-MM-DD");
    expect(repairPrompt).toContain("return the complete corrected JSON object only");
  });

  it("repairs a semantic failure and keeps the validator verdict", async () => {
    const fetchMock = stubFetch();
    const badDocNo = structuredClone(validInvoicePayload);
    badDocNo.fields.invoice_no = "LS-2026-3830";
    fetchMock
      .mockResolvedValueOnce(providerResponse(JSON.stringify(badDocNo)))
      .mockResolvedValueOnce(providerResponse(JSON.stringify(validInvoicePayload)));

    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.verdict).toBe("auto_approved");
    expect(body.trace.repair_used).toBe(true);
    expect(body.trace.llm_calls).toBe(2);
    expect(body.trace.locked_totals).toEqual([]);

    const secondBody = JSON.parse(String(fetchMock.mock.calls[1][1]?.body));
    const repairPrompt: string = secondBody.messages[3].content;
    expect(repairPrompt).toContain("- [doc_no] invoice_no:");
    expect(secondBody.messages[2].content).toBe(JSON.stringify(badDocNo));
  });

  it("locks printed totals a repair tries to change and returns needs_review", async () => {
    const fetchMock = stubFetch();
    const badDocNo = structuredClone(validInvoicePayload);
    badDocNo.fields.invoice_no = "LS-2026-3830";
    // Valid 33.00 / 6.27 / 39.27 totals, one line item that matches them.
    badDocNo.fields.net_amount = "33.00";
    badDocNo.fields.vat_amount = "6.27";
    badDocNo.fields.gross_amount = "39.27";
    badDocNo.line_items = [
      { description: "Testartikel", quantity: "3", unit_price: "11.00", line_total: "33.00" },
    ];
    const repaired = structuredClone(badDocNo);
    repaired.fields.invoice_no = validInvoicePayload.fields.invoice_no;
    repaired.fields.net_amount = "33.99";
    repaired.fields.vat_amount = "6.46";
    repaired.fields.gross_amount = "40.45";
    repaired.line_items = [
      { description: "Testartikel", quantity: "3", unit_price: "11.33", line_total: "33.99" },
    ];
    fetchMock
      .mockResolvedValueOnce(providerResponse(JSON.stringify(badDocNo)))
      .mockResolvedValueOnce(providerResponse(JSON.stringify(repaired)));

    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.verdict).toBe("needs_review");
    expect(body.review_reasons).toEqual(["lines_sum"]);
    expect(body.trace.locked_totals).toEqual(["net_amount", "vat_amount", "gross_amount"]);
    expect(body.fields.net_amount).toBe("33.00");
    expect(body.fields.vat_amount).toBe("6.27");
    expect(body.fields.gross_amount).toBe("39.27");
    expect(body.line_items[0].line_total).toBe("33.99");
  });

  it("returns the validator verdict after repair when the second answer is still wrong", async () => {
    const fetchMock = stubFetch();
    const badGross = structuredClone(validInvoicePayload);
    badGross.fields.gross_amount = "0.01";
    fetchMock
      .mockResolvedValueOnce(providerResponse(JSON.stringify(badGross)))
      .mockResolvedValueOnce(providerResponse(JSON.stringify(badGross)));

    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.verdict).toBe("needs_review");
    expect(body.review_reasons).toEqual(["gross"]);
    expect(body.trace.repair_used).toBe(true);
    expect(body.trace.llm_calls).toBe(2);
    expect(body.trace.locked_totals).toEqual([]);
    expect(fetchMock).toHaveBeenCalledTimes(2); // never a second repair
  });

  it("exposes the final raw fields and line_items when the repaired answer still fails schema", async () => {
    const fetchMock = stubFetch();
    const firstSchemaInvalid = structuredClone(validInvoicePayload);
    firstSchemaInvalid.line_items[0].quantity = "0";
    firstSchemaInvalid.line_items[0].description = "First answer";
    const finalSchemaInvalid = structuredClone(validInvoicePayload);
    finalSchemaInvalid.line_items[0].quantity = "0";
    finalSchemaInvalid.line_items[0].description = "Final answer";
    finalSchemaInvalid.fields.invoice_no = "RE-2026-3831";

    fetchMock
      .mockResolvedValueOnce(providerResponse(JSON.stringify(firstSchemaInvalid)))
      .mockResolvedValueOnce(providerResponse(JSON.stringify(finalSchemaInvalid)));

    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.verdict).toBe("needs_review");
    expect(body.review_reasons).toEqual(["schema_invalid"]);
    // Best-effort passthrough: raw fields/line_items of the FINAL payload.
    expect(body.fields).toEqual(finalSchemaInvalid.fields);
    expect(body.line_items).toEqual(finalSchemaInvalid.line_items);
    expect(body.line_items[0].description).toBe("Final answer");
    expect(body.line_items[0].quantity).toBe("0");
    expect(body.trace.repair_used).toBe(true);
    expect(body.trace.llm_calls).toBe(2);

    const secondBody = JSON.parse(String(fetchMock.mock.calls[1][1]?.body));
    const repairPrompt: string = secondBody.messages[3].content;
    expect(repairPrompt).toContain("- [schema_invalid] line_items[0].quantity:");
    expect(secondBody.messages[2].content).toBe(JSON.stringify(firstSchemaInvalid));
  });

  it("maps provider 500 to 502 without leaking the API key", async () => {
    const fetchMock = stubFetch();
    fetchMock.mockResolvedValueOnce(
      new Response(`upstream exploded: Authorization Bearer ${API_KEY}`, { status: 500 }),
    );
    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(502);
    const text = await res.text();
    expect(text).not.toContain(API_KEY);
    expect(text).not.toContain("Bearer");
    const parsed = JSON.parse(text);
    expect(parsed.error).toContain("500");
  });

  it("maps a malformed provider response to 502", async () => {
    const fetchMock = stubFetch();
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ choices: [] }), { status: 200 }),
    );
    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(502);
    const text = await res.text();
    expect(JSON.parse(text).error).toEqual(expect.any(String));
    expect(text).not.toContain(API_KEY);
  });

  it("maps a timeout/abort to 504", async () => {
    const fetchMock = stubFetch();
    fetchMock.mockRejectedValueOnce(
      new DOMException("The operation was aborted due to timeout", "TimeoutError"),
    );
    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(504);
    const text = await res.text();
    expect(JSON.parse(text).error).toMatch(/timed out/i);
    expect(text).not.toContain(API_KEY);
  });
});

describe("POST /api/extract — missing fields never trigger a repair", () => {
  it("returns needs_review immediately (1 call) and passes raw fields through", async () => {
    const fetchMock = stubFetch();
    const payload = JSON.parse(JSON.stringify(validInvoicePayload));
    payload.fields.supplier_iban = null;
    fetchMock.mockResolvedValueOnce(providerResponse(JSON.stringify(payload)));

    const res = await POST(makeRequest({ sample_id: SAMPLE_ID }));
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.verdict).toBe("needs_review");
    expect(body.review_reasons).toEqual(["missing_field"]);
    expect(body.fields.supplier_iban).toBeNull();
    expect(body.fields.invoice_no).toBe("RE-2026-3830");
    expect(body.line_items).toEqual(validInvoicePayload.line_items);
    expect(body.trace.repair_used).toBe(false);
    expect(body.trace.llm_calls).toBe(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
