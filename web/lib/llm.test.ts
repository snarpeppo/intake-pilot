// @vitest-environment node
import { describe, expect, it, vi } from "vitest";
import {
  extractWithRepair,
  LlmError,
  REQUEST_TIMEOUT_MS,
  TOTAL_BUDGET_MS,
} from "./llm";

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

/** Semantic failure outside the authoritative totals (doc_no) → repairable cleanly. */
function invalidDocNoPayload(): typeof validInvoicePayload {
  const payload = structuredClone(validInvoicePayload);
  payload.fields.invoice_no = "LS-2026-3830";
  return payload;
}

/** Authoritative gross total is wrong (also triggers repair). */
function invalidGrossPayload(): typeof validInvoicePayload {
  const payload = structuredClone(validInvoicePayload);
  payload.fields.gross_amount = "0.01";
  return payload;
}

/** Invoice whose printed totals are a self-consistent 33.00 / 6.27 / 39.27 set. */
function totals33InvoicePayload(): typeof validInvoicePayload {
  const payload = structuredClone(validInvoicePayload);
  payload.fields.net_amount = "33.00";
  payload.fields.vat_rate = "0.19";
  payload.fields.vat_amount = "6.27";
  payload.fields.gross_amount = "39.27";
  payload.fields.currency = "EUR";
  payload.line_items = [
    { description: "Testartikel", quantity: "3", unit_price: "11.00", line_total: "33.00" },
  ];
  return payload;
}

function deliveryNotePayload(): {
  doc_type: string;
  fields: Record<string, string>;
  line_items: Array<Record<string, string>>;
} {
  return {
    doc_type: "delivery_note",
    fields: {
      delivery_note_no: "LS-2026-4987",
      delivery_date: "2026-03-05",
      supplier_name: "Gamma Werkzeuge GmbH",
      related_order_no: "PO-2026-2753",
      buyer_name: "Muster Sanitärtechnik GmbH",
      total_quantity: "33",
    },
    line_items: [{ description: 'Siphon 1 1/4" grau', quantity: "33", unit: "Paar" }],
  };
}

function providerResponse(content: string): Response {
  return new Response(
    JSON.stringify({
      id: "chatcmpl-test",
      model: "deepseek-v4.1-flash",
      choices: [{ index: 0, message: { role: "assistant", content }, finish_reason: "stop" }],
      usage: {
        prompt_tokens: 500,
        completion_tokens: 50,
        total_tokens: 550,
        cost: 0,
        opencode: { allowance: 0.00002 },
      },
    }),
    { status: 200, headers: { "Content-Type": "application/json" } },
  );
}

const baseOptions = {
  apiKey: "sk-test-secret-key",
  ocrText: "Rechnung RE-2026-3830 … Bruttobetrag 4072,69",
  systemPrompt: "You are a precise data-extraction engine.",
  promptTemplate: "Document:\n<document>\n{{document_text}}\n</document>",
};

describe("extractWithRepair — shared deadline", () => {
  it("keeps the total budget below the route maxDuration", () => {
    expect(TOTAL_BUDGET_MS).toBe(50_000);
    expect(TOTAL_BUDGET_MS).toBeLessThan(60_000);
    expect(REQUEST_TIMEOUT_MS).toBe(45_000);
  });

  it("still runs the normal two-call repair flow inside the budget", async () => {
    let clock = 10_000;
    const now = () => clock;
    let calls = 0;
    const fetchImpl = vi.fn<typeof fetch>(async () => {
      calls += 1;
      clock += 1_500;
      return providerResponse(
        JSON.stringify(calls === 1 ? invalidDocNoPayload() : validInvoicePayload),
      );
    });

    const result = await extractWithRepair({ ...baseOptions, now, fetchImpl });

    expect(result.doc_type).toBe("invoice");
    expect(result.verdict).toBe("auto_approved");
    expect(result.review_reasons).toEqual([]);
    expect(result.fields).toEqual(validInvoicePayload.fields);
    expect(result.trace.repair_used).toBe(true);
    expect(result.trace.llm_calls).toBe(2);
    expect(result.trace.total_tokens).toBe(1100);
    expect(result.trace.allowance).toBeCloseTo(0.00004, 12);
    expect(result.trace.latency_ms).toBe(3_000);
    expect(result.trace.locked_totals).toEqual([]);

    expect(fetchImpl).toHaveBeenCalledTimes(2);
    const secondInit = fetchImpl.mock.calls[1][1];
    expect(secondInit?.signal).toBeInstanceOf(AbortSignal);
    const secondBody = JSON.parse(String(secondInit?.body));
    expect(secondBody.messages).toHaveLength(4);
    expect(secondBody.messages[3].content).toContain("[doc_no]");
  });

  it("skips the repair call when the first call spent the whole budget", async () => {
    let clock = 1_000;
    const now = () => clock;
    const fetchImpl = vi.fn<typeof fetch>(async () => {
      // The first provider call is slow enough to exhaust the shared budget.
      clock += TOTAL_BUDGET_MS + 1;
      return providerResponse(JSON.stringify(invalidGrossPayload()));
    });

    let caught: unknown;
    try {
      await extractWithRepair({
        ...baseOptions,
        now,
        fetchImpl,
        totalBudgetMs: TOTAL_BUDGET_MS,
      });
    } catch (error) {
      caught = error;
    }

    expect(caught).toBeInstanceOf(LlmError);
    expect((caught as LlmError).kind).toBe("timeout");
    expect((caught as LlmError).message).toBe("Extraction exceeded the total time budget");
    // The repair would have been needed and possible, but the deadline forbids it.
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("never calls the provider when the budget is exhausted before the first call", async () => {
    let reads = 0;
    // started = 0, deadline = 50_000; the next clock read is already past it.
    const now = () => {
      reads += 1;
      return reads === 1 ? 0 : TOTAL_BUDGET_MS + 1;
    };
    const fetchImpl = vi.fn<typeof fetch>();

    await expect(
      extractWithRepair({ ...baseOptions, now, fetchImpl }),
    ).rejects.toMatchObject({
      name: "LlmError",
      kind: "timeout",
      message: "Extraction exceeded the total time budget",
    });
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("caps each provider call timeout by the remaining shared budget", async () => {
    let clock = 0;
    const now = () => clock;
    const timeoutSpy = vi.spyOn(AbortSignal, "timeout");
    let calls = 0;
    const fetchImpl = vi.fn<typeof fetch>(async () => {
      calls += 1;
      clock += calls === 1 ? 30_000 : 1_000;
      return providerResponse(
        JSON.stringify(calls === 1 ? invalidDocNoPayload() : validInvoicePayload),
      );
    });

    const result = await extractWithRepair({
      ...baseOptions,
      now,
      fetchImpl,
      totalBudgetMs: 50_000,
      timeoutMs: 45_000,
    });

    expect(result.verdict).toBe("auto_approved");
    expect(result.trace.llm_calls).toBe(2);
    expect(result.trace.latency_ms).toBe(31_000);
    // First call: full configured timeout (45 s < 50 s remaining).
    // Repair call: only 20 s of the 50 s budget remain after the first call.
    expect(timeoutSpy.mock.calls.map(([ms]) => ms)).toEqual([45_000, 20_000]);
    timeoutSpy.mockRestore();
  });
});

describe("extractWithRepair — repair cannot rewrite printed totals", () => {
  it("locks invoice totals changed by the repair and lands in needs_review", async () => {
    const initial = totals33InvoicePayload();
    initial.fields.invoice_no = "LS-2026-3830"; // doc_no error triggers repair
    const repaired = totals33InvoicePayload();
    repaired.fields.net_amount = "33.99";
    repaired.fields.vat_amount = "6.46";
    repaired.fields.gross_amount = "40.45";
    repaired.line_items = [
      { description: "Testartikel", quantity: "3", unit_price: "11.33", line_total: "33.99" },
    ];

    const fetchImpl = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(providerResponse(JSON.stringify(initial)))
      .mockResolvedValueOnce(providerResponse(JSON.stringify(repaired)));

    const result = await extractWithRepair({ ...baseOptions, fetchImpl });

    // The repair's totals are discarded; line items now disagree with net_amount.
    expect(result.verdict).toBe("needs_review");
    expect(result.review_reasons).toEqual(["lines_sum"]);
    expect(result.trace.repair_used).toBe(true);
    expect(result.trace.llm_calls).toBe(2);
    expect(result.trace.locked_totals).toEqual(["net_amount", "vat_amount", "gross_amount"]);
    expect(result.fields.invoice_no).toBe(validInvoicePayload.fields.invoice_no);
    expect(result.fields.net_amount).toBe("33.00");
    expect(result.fields.vat_amount).toBe("6.27");
    expect(result.fields.gross_amount).toBe("39.27");
    expect(result.line_items[0]).toMatchObject({ unit_price: "11.33", line_total: "33.99" });
  });

  it("locks delivery-note total_quantity changed by the repair", async () => {
    const initial = deliveryNotePayload();
    initial.fields.related_order_no = "RE-2026-1001"; // doc_no error triggers repair
    const repaired = deliveryNotePayload();
    repaired.line_items = [{ description: 'Siphon 1 1/4" grau', quantity: "34", unit: "Paar" }];
    repaired.fields.total_quantity = "34";

    const fetchImpl = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(providerResponse(JSON.stringify(initial)))
      .mockResolvedValueOnce(providerResponse(JSON.stringify(repaired)));

    const result = await extractWithRepair({ ...baseOptions, fetchImpl });

    expect(result.verdict).toBe("needs_review");
    expect(result.review_reasons).toEqual(["total_quantity"]);
    expect(result.trace.locked_totals).toEqual(["total_quantity"]);
    expect(result.fields.total_quantity).toBe("33");
    expect(result.line_items[0]).toMatchObject({ quantity: "34" });
  });

  it("allows a repair that fixes line items while keeping the printed totals", async () => {
    const initial = totals33InvoicePayload();
    initial.line_items = [
      { description: "Testartikel", quantity: "3", unit_price: "11.00", line_total: "34.00" },
    ];
    const repaired = totals33InvoicePayload(); // line_total 33.00, totals unchanged

    const fetchImpl = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(providerResponse(JSON.stringify(initial)))
      .mockResolvedValueOnce(providerResponse(JSON.stringify(repaired)));

    const result = await extractWithRepair({ ...baseOptions, fetchImpl });

    expect(result.verdict).toBe("auto_approved");
    expect(result.review_reasons).toEqual([]);
    expect(result.trace.repair_used).toBe(true);
    expect(result.trace.locked_totals).toEqual([]);
    expect(result.fields.net_amount).toBe("33.00");
    expect(result.fields.gross_amount).toBe("39.27");
    expect(result.line_items[0]).toMatchObject({ quantity: "3", line_total: "33.00" });
  });

  it("does not lock when the first answer was not schema-valid", async () => {
    const initial = deliveryNotePayload();
    initial.line_items = [{ description: 'Siphon 1 1/4" grau', quantity: "0", unit: "Paar" }];
    const repaired = deliveryNotePayload();
    repaired.fields.total_quantity = "34";
    repaired.line_items = [{ description: 'Siphon 1 1/4" grau', quantity: "34", unit: "Paar" }];

    const fetchImpl = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(providerResponse(JSON.stringify(initial)))
      .mockResolvedValueOnce(providerResponse(JSON.stringify(repaired)));

    const result = await extractWithRepair({ ...baseOptions, fetchImpl });

    expect(result.verdict).toBe("auto_approved");
    expect(result.trace.repair_used).toBe(true);
    expect(result.trace.locked_totals).toEqual([]);
    expect(result.fields.total_quantity).toBe("34");
  });
});
