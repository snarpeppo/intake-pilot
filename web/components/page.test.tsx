// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Page from "@/app/page";
import { LIVE_FETCH_TIMEOUT_MS } from "@/components/LivePanel";
import samplesData from "@/data/samples.json";
import { CSV_HEADER, downloadFile } from "@/lib/export";
import { fieldLabel, getDocTypeSpec } from "@/lib/fields";

vi.mock("@/lib/export", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/export")>();
  return { ...actual, downloadFile: vi.fn() };
});

const downloadMock = vi.mocked(downloadFile);

const PRECOMPUTED = samplesData.precomputed;
const TOTAL = PRECOMPUTED.length;
const QUEUE_ORDER = PRECOMPUTED.map((sample) => sample.sample_id);
const FIRST_SAMPLE = PRECOMPUTED[0];
const FIRST_ID = FIRST_SAMPLE.sample_id;
const FIRST_FIELDS = FIRST_SAMPLE.fields as unknown as Record<string, string>;
const INITIAL_AUTO = PRECOMPUTED.filter((sample) => sample.verdict === "auto_approved").length;
const INITIAL_NEEDS = TOTAL - INITIAL_AUTO;

// First auto-approved invoice in the curated queue (tune-inv-041): used for
// approve/edit/line-item flows because it exposes the editable gross amount.
const INVOICE_SAMPLE =
  PRECOMPUTED.find(
    (sample) => sample.doc_type === "invoice" && sample.verdict === "auto_approved",
  ) ?? PRECOMPUTED[0];
const INVOICE_ID = INVOICE_SAMPLE.sample_id;
const INVOICE_FIELDS = INVOICE_SAMPLE.fields as unknown as Record<string, string>;
const INVOICE_LINES = INVOICE_SAMPLE.line_items as unknown as Array<Record<string, unknown>>;
const INVOICE_IS_INITIALLY_AUTO = INVOICE_SAMPLE.verdict === "auto_approved";

// Live samples (order in samples.json is not assumed): invoice / delivery / PO.
const LIVE_SAMPLES = samplesData.live;
const LIVE_INVOICE = LIVE_SAMPLES.find((sample) => sample.doc_type === "invoice") ?? LIVE_SAMPLES[0];
const LIVE_DELIVERY =
  LIVE_SAMPLES.find((sample) => sample.doc_type === "delivery_note") ??
  LIVE_SAMPLES.find((sample) => sample.sample_id !== LIVE_INVOICE.sample_id) ??
  LIVE_SAMPLES[1];
const LIVE_PO =
  LIVE_SAMPLES.find((sample) => sample.doc_type === "purchase_order") ??
  LIVE_SAMPLES.find(
    (sample) => sample.sample_id !== LIVE_INVOICE.sample_id && sample.sample_id !== LIVE_DELIVERY.sample_id,
  ) ??
  LIVE_SAMPLES[2];

const LIVE_INVOICE_RESULT = {
  sample_id: LIVE_INVOICE.sample_id,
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
    { description: "Montageset Bad", quantity: "4", unit_price: "489.35", line_total: "1957.40" },
  ],
  verdict: "auto_approved",
  review_reasons: [] as string[],
  trace: {
    prompt_tokens: 900,
    completion_tokens: 120,
    total_tokens: 1020,
    allowance: 0.00004,
    latency_ms: 1234,
    repair_used: false,
    llm_calls: 1,
    model: "deepseek-v4.1-flash",
  },
};

interface ExportedSample {
  sample_id: string;
  doc_type: string | null;
  tier?: string;
  image?: string;
  original_machine_verdict: string;
  current_validation_verdict: string;
  original_review_reasons: string[];
  current_review_reasons: string[];
  edited: boolean;
  human_decision: string | null;
  human_decision_stale: boolean;
  fields: Record<string, unknown>;
  line_items: Array<Record<string, unknown>>;
  [key: string]: unknown;
}

function renderPage() {
  const user = userEvent.setup();
  render(<Page />);
  return { user };
}

function queueRegion(): HTMLElement {
  return screen.getByRole("region", { name: /queue overview/i });
}

function queueNav(): HTMLElement {
  return screen.getByRole("navigation", { name: /sample queue/i });
}

function queueButtons(): HTMLElement[] {
  return within(queueNav()).getAllByRole("button");
}

function queueButton(sampleId: string): HTMLElement {
  const button = queueButtons().find(
    (candidate) => candidate.getAttribute("data-sample-id") === sampleId,
  );
  if (!button) throw new Error(`queue button not found for ${sampleId}`);
  return button;
}

function queueStatus(): HTMLElement {
  return within(queueRegion()).getByRole("status");
}

function selectedId(): string | null {
  const selected = queueButtons().find(
    (button) => button.getAttribute("aria-current") === "true",
  );
  return selected?.getAttribute("data-sample-id") ?? null;
}

function reviewRegion(): HTMLElement {
  return screen.getByRole("region", { name: /document review/i });
}

/** Machine verdict pill inside the review panel (the "Try it" hint also contains "Needs review"). */
function reviewVerdictBadge(review: HTMLElement): HTMLElement {
  const badge = review.querySelector<HTMLElement>("[data-verdict]");
  if (!badge) throw new Error("verdict badge not found");
  return badge;
}

function approveButton(review: HTMLElement = reviewRegion()): HTMLElement {
  return within(review).getByRole("button", { name: "Approve" });
}

function flagButton(review: HTMLElement = reviewRegion()): HTMLElement {
  return within(review).getByRole("button", { name: "Flag for review" });
}

function clearButton(review: HTMLElement = reviewRegion()): HTMLElement {
  return within(review).getByRole("button", { name: /clear decision/i });
}

/** Line-item column label from the doc-type spec (e.g. quantity → "Menge"). */
function lineFieldLabel(docType: string | null, name: string): string {
  const spec = getDocTypeSpec(docType);
  const hit = spec?.lineFields.find((field) => field.name === name);
  return hit ? hit.label : name;
}

function csvRowFor(csv: string, sampleId: string): string {
  const rowLine = csv.split("\r\n").find((line) => line.startsWith(`${sampleId},`));
  if (!rowLine) throw new Error(`CSV row not found for ${sampleId}`);
  return rowLine;
}

function csvPrefix(overrides: {
  sampleId: string;
  originalVerdict: string;
  currentVerdict: string;
  originalReasons: string;
  currentReasons: string;
  edited: boolean;
  humanDecision: string;
  humanDecisionStale: boolean;
}): string {
  return [
    overrides.sampleId,
    String(INVOICE_SAMPLE.doc_type),
    INVOICE_SAMPLE.tier,
    overrides.originalVerdict,
    overrides.currentVerdict,
    overrides.originalReasons,
    overrides.currentReasons,
    String(overrides.edited),
    overrides.humanDecision,
    String(overrides.humanDecisionStale),
    "",
  ].join(",");
}

function exportCsv(): string {
  downloadMock.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "Export CSV" }));
  expect(downloadMock).toHaveBeenCalledTimes(1);
  const [name, mime, content] = downloadMock.mock.calls[0];
  expect(name).toBe("intake-pilot-review.csv");
  expect(mime).toBe("text/csv;charset=utf-8");
  expect(document.querySelector("[data-export-status]")).toHaveTextContent(
    `Exported CSV (${TOTAL} rows)`,
  );
  return String(content);
}

function exportJson(): { exported_at: string; samples: ExportedSample[] } {
  downloadMock.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "Export JSON" }));
  expect(downloadMock).toHaveBeenCalledTimes(1);
  const [name, mime, content] = downloadMock.mock.calls[0];
  expect(name).toBe("intake-pilot-review.json");
  expect(mime).toBe("application/json");
  expect(document.querySelector("[data-export-status]")).toHaveTextContent(
    `Exported JSON (${TOTAL} rows)`,
  );
  return JSON.parse(String(content)) as { exported_at: string; samples: ExportedSample[] };
}

function exportedById(exported: { samples: ExportedSample[] }, sampleId: string): ExportedSample {
  const sample = exported.samples.find((candidate) => candidate.sample_id === sampleId);
  if (!sample) throw new Error(`exported sample not found for ${sampleId}`);
  return sample;
}

beforeEach(() => {
  // Live panel must be hidden in tests unless a test opts in.
  vi.stubEnv("NEXT_PUBLIC_DEMO_API_URL", "");
  downloadMock.mockClear();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("review queue page", () => {
  it("renders the curated queue, opens on the needs_review sample, and hides the live panel when the URL is unset", async () => {
    const { user } = renderPage();

    expect(
      screen.getByRole("heading", { level: 1, name: "intake-pilot — review queue" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/all documents are synthetic and fictitious/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /github/i })).toHaveAttribute(
      "href",
      "https://github.com/snarpeppo/intake-pilot",
    );

    // Skip link targets the review section.
    const skipLink = screen.getByRole("link", { name: "Skip to document review" });
    expect(skipLink).toHaveAttribute("href", "#document-review");
    expect(skipLink).toHaveClass("skip-link");

    const review = reviewRegion();
    expect(review).toHaveAttribute("id", "document-review");
    expect(review).toHaveAttribute("tabindex", "-1");

    // Queue order and first-contact state derive from samples.json (curated set
    // opens on a needs_review sample with a missing field).
    const buttons = queueButtons();
    expect(buttons).toHaveLength(TOTAL);
    expect(buttons.map((button) => button.getAttribute("data-sample-id"))).toEqual(QUEUE_ORDER);
    expect(selectedId()).toBe(FIRST_ID);
    expect(queueStatus()).toHaveTextContent(
      `${INITIAL_AUTO} auto-approved · ${INITIAL_NEEDS} need review · 0 of ${TOTAL} reviewed by a human`,
    );
    expect(queueStatus()).not.toHaveTextContent(/stale after edit/);

    // Shortcut hint: queue-scoped arrows and Esc only; no bare approve/edit letters.
    const hint = within(queueRegion()).getByText(/Tab to the queue/);
    expect(hint).toHaveTextContent(
      "Keyboard: Tab to the queue, ↑ ↓ to change sample · Esc leaves a field.",
    );

    // First screen: the curated needs_review sample.
    expect(within(review).getByRole("heading", { level: 2, name: FIRST_ID })).toBeInTheDocument();
    expect(reviewVerdictBadge(review)).toHaveTextContent("Needs review");
    expect(reviewVerdictBadge(review)).toHaveAttribute("data-verdict", FIRST_SAMPLE.verdict);
    expect(within(review).getByRole("img", { name: new RegExp(FIRST_ID) })).toHaveAttribute(
      "src",
      FIRST_SAMPLE.image,
    );

    // Full-size scan link (image wrapper + figcaption link).
    const fullSizeLink = within(review).getByRole("link", {
      name: new RegExp(`Open full-size scan for ${FIRST_ID}`, "i"),
    });
    expect(fullSizeLink).toHaveAttribute("href", FIRST_SAMPLE.image);
    expect(fullSizeLink).toHaveAttribute("target", "_blank");
    expect(within(review).getByRole("link", { name: /Open full-size scan ↗/ })).toHaveAttribute(
      "href",
      FIRST_SAMPLE.image,
    );

    // Reasons and structural stop are visible for the opening sample.
    for (const reason of FIRST_SAMPLE.review_reasons) {
      expect(review.querySelector(`[data-reason="${reason}"]`)).not.toBeNull();
    }
    if ((FIRST_SAMPLE.review_reasons as string[]).includes("missing_field")) {
      expect(within(review).getByText(/Semantic checks did not run/i)).toBeInTheDocument();
    } else if (FIRST_SAMPLE.verdict === "auto_approved") {
      expect(within(review).getByText("All deterministic checks passed.")).toBeInTheDocument();
    }
    // Missing values render as empty inputs, not the string "null".
    const firstRawFields = FIRST_SAMPLE.fields as unknown as Record<string, unknown>;
    if (firstRawFields.related_order_no === null) {
      expect(
        within(review).getByLabelText(fieldLabel(FIRST_SAMPLE.doc_type, "related_order_no")),
      ).toHaveValue("");
    }

    // Delivery notes have no gross amount: the "Try it" hint is hidden…
    expect(within(review).queryByText(/Try it:/)).toBeNull();

    // …and appears on an invoice sample, with the gross amount read from data.
    await user.click(queueButton(INVOICE_ID));
    const invoiceReview = reviewRegion();
    const tryIt = within(invoiceReview).getByText(/Try it:/).closest("p");
    expect(tryIt).toHaveTextContent(
      "Try it: change the gross amount (Bruttobetrag) to 999.00 and watch the verdict flip to Needs review.",
    );
    expect(
      within(invoiceReview).getByLabelText(fieldLabel(INVOICE_SAMPLE.doc_type, "gross_amount")),
    ).toHaveValue(INVOICE_FIELDS.gross_amount);
    expect(reviewVerdictBadge(invoiceReview)).toHaveTextContent("Auto-approved");

    expect(screen.queryByRole("heading", { name: /live extraction/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /run live/i })).not.toBeInTheDocument();
  });

  it("scopes arrow-key queue navigation to the queue and ignores bare letter shortcuts", () => {
    renderPage();

    // Arrows on window/body do nothing and are not preventDefault'ed (no scroll hijack).
    const windowArrow = new KeyboardEvent("keydown", {
      key: "ArrowDown",
      bubbles: true,
      cancelable: true,
    });
    act(() => {
      window.dispatchEvent(windowArrow);
    });
    expect(windowArrow.defaultPrevented).toBe(false);
    expect(selectedId()).toBe(FIRST_ID);

    const bodyArrow = new KeyboardEvent("keydown", {
      key: "ArrowDown",
      bubbles: true,
      cancelable: true,
    });
    act(() => {
      document.body.dispatchEvent(bodyArrow);
    });
    expect(bodyArrow.defaultPrevented).toBe(false);
    expect(selectedId()).toBe(FIRST_ID);

    // Bare A/E are inert everywhere: no approve, no focus jump.
    const docNoField = within(reviewRegion()).getByLabelText(
      fieldLabel(FIRST_SAMPLE.doc_type, "delivery_note_no"),
    );
    fireEvent.keyDown(window, { key: "a" });
    fireEvent.keyDown(window, { key: "A" });
    fireEvent.keyDown(window, { key: "e" });
    fireEvent.keyDown(queueButtons()[0], { key: "a" });
    fireEvent.keyDown(queueButtons()[0], { key: "e" });
    expect(within(reviewRegion()).getByText("No human decision yet")).toBeInTheDocument();
    expect(docNoField).not.toHaveFocus();
    expect(selectedId()).toBe(FIRST_ID);

    // Inside the queue: ArrowDown selects the next sample, prevents default,
    // and moves focus to the newly selected queue button.
    queueButton(FIRST_ID).focus();
    expect(queueButton(FIRST_ID)).toHaveFocus();
    const firstQueueArrow = new KeyboardEvent("keydown", {
      key: "ArrowDown",
      bubbles: true,
      cancelable: true,
    });
    act(() => {
      queueButton(FIRST_ID).dispatchEvent(firstQueueArrow);
    });
    expect(firstQueueArrow.defaultPrevented).toBe(true);
    expect(selectedId()).toBe(QUEUE_ORDER[1]);
    expect(queueButton(QUEUE_ORDER[1])).toHaveFocus();
    expect(
      within(reviewRegion()).getByRole("heading", { level: 2, name: QUEUE_ORDER[1] }),
    ).toBeInTheDocument();

    // ArrowUp moves back and keeps focus in sync.
    fireEvent.keyDown(queueButton(QUEUE_ORDER[1]), { key: "ArrowUp" });
    expect(selectedId()).toBe(QUEUE_ORDER[0]);
    expect(queueButton(QUEUE_ORDER[0])).toHaveFocus();

    // Wraps around at both ends.
    const lastId = QUEUE_ORDER[TOTAL - 1];
    const secondLastId = QUEUE_ORDER[TOTAL - 2];
    fireEvent.keyDown(queueButton(FIRST_ID), { key: "ArrowUp" });
    expect(selectedId()).toBe(lastId);
    expect(queueButton(lastId)).toHaveFocus();
    fireEvent.keyDown(queueButton(lastId), { key: "ArrowUp" });
    expect(selectedId()).toBe(secondLastId);
    fireEvent.keyDown(queueButton(secondLastId), { key: "ArrowDown" });
    expect(selectedId()).toBe(lastId);
    fireEvent.keyDown(queueButton(lastId), { key: "ArrowDown" });
    expect(selectedId()).toBe(FIRST_ID);
    expect(queueButton(FIRST_ID)).toHaveFocus();

    // Editing focus: arrows inside an input never change the sample (no scroll/selection hijack).
    const docNoInput = within(reviewRegion()).getByLabelText(
      fieldLabel(FIRST_SAMPLE.doc_type, "delivery_note_no"),
    );
    docNoInput.focus();
    fireEvent.keyDown(docNoInput, { key: "ArrowDown" });
    fireEvent.keyDown(docNoInput, { key: "ArrowUp" });
    expect(selectedId()).toBe(FIRST_ID);
    expect(docNoInput).toHaveFocus();

    // Escape leaves the field and does not trigger queue navigation.
    fireEvent.keyDown(docNoInput, { key: "Escape" });
    expect(docNoInput).not.toHaveFocus();
    expect(selectedId()).toBe(FIRST_ID);
  });

  it("keeps original machine provenance, marks a decision stale after edit, and clears it", async () => {
    const { user } = renderPage();
    await user.click(queueButton(INVOICE_ID));
    const review = reviewRegion();
    const autoWithoutEdit = INITIAL_AUTO - (INVOICE_IS_INITIALLY_AUTO ? 1 : 0);

    // Approve the untouched sample.
    await user.click(approveButton(review));
    expect(within(review).getByText(/Human: approved/)).toBeInTheDocument();
    expect(approveButton(review)).toHaveAttribute("aria-pressed", "true");
    expect(flagButton(review)).toHaveAttribute("aria-pressed", "false");
    expect(review.querySelector('[data-decision-stale="true"]')).toBeNull();
    expect(queueStatus()).toHaveTextContent(
      `${INITIAL_AUTO} auto-approved · ${INITIAL_NEEDS} need review · 1 of ${TOTAL} reviewed by a human`,
    );
    expect(queueStatus()).not.toHaveTextContent(/stale after edit/);
    expect(within(queueButton(INVOICE_ID)).getByText(/Human: approved/)).toBeInTheDocument();

    // CSV before any edit: original and current verdict/reasons agree, not stale.
    const csvBefore = exportCsv();
    const linesBefore = csvBefore.trimEnd().split("\r\n");
    expect(linesBefore).toHaveLength(TOTAL + 1);
    expect(linesBefore[0]).toBe(CSV_HEADER.join(","));
    const beforePrefix = csvPrefix({
      sampleId: INVOICE_ID,
      originalVerdict: INVOICE_SAMPLE.verdict,
      currentVerdict: INVOICE_SAMPLE.verdict,
      originalReasons: INVOICE_SAMPLE.review_reasons.join("|"),
      currentReasons: INVOICE_SAMPLE.review_reasons.join("|"),
      edited: false,
      humanDecision: "approved",
      humanDecisionStale: false,
    });
    expect(csvRowFor(csvBefore, INVOICE_ID).startsWith(beforePrefix)).toBe(true);

    // Edit the gross amount: live validation flips, approval stays but is stale.
    const gross = within(review).getByLabelText(
      fieldLabel(INVOICE_SAMPLE.doc_type, "gross_amount"),
    ) as HTMLInputElement;
    expect(gross.value).toBe(INVOICE_FIELDS.gross_amount);
    await user.clear(gross);
    await user.type(gross, "999.00");
    expect(reviewVerdictBadge(review)).toHaveTextContent("Needs review");
    expect(reviewVerdictBadge(review)).toHaveAttribute("data-verdict", "needs_review");
    expect(within(review).getByText(/Human: approved/)).toBeInTheDocument();
    expect(review.querySelector('[data-decision-stale="true"]')).not.toBeNull();
    expect(within(review).getByRole("alert")).toHaveTextContent(/stale/i);
    expect(queueStatus()).toHaveTextContent(
      `${autoWithoutEdit} auto-approved · ${TOTAL - autoWithoutEdit} need review · 1 of ${TOTAL} reviewed by a human (1 stale after edit)`,
    );

    // JSON export: original machine verdict stays as recorded, current validation
    // becomes needs_review, edit and stale decision are explicit.
    const exported = exportJson();
    expect(Object.keys(exported)).toEqual(["exported_at", "samples"]);
    expect(new Date(exported.exported_at).toISOString()).toBe(exported.exported_at);
    expect(exported.samples).toHaveLength(TOTAL);
    const first = exportedById(exported, INVOICE_ID);
    expect(INVOICE_SAMPLE.verdict).toBe("auto_approved");
    expect(first.original_machine_verdict).toBe("auto_approved");
    expect(first.current_validation_verdict).toBe("needs_review");
    expect(first.original_review_reasons).toEqual(INVOICE_SAMPLE.review_reasons);
    expect(first.current_review_reasons).toEqual(["gross"]);
    expect(first.edited).toBe(true);
    expect(first.human_decision).toBe("approved");
    expect(first.human_decision_stale).toBe(true);
    expect(first).not.toHaveProperty("machine_verdict");
    expect(first).not.toHaveProperty("review_reasons");
    expect(first.tier).toBe(INVOICE_SAMPLE.tier);
    expect(first.image).toBe(INVOICE_SAMPLE.image);
    expect(first.fields).toEqual({ ...INVOICE_SAMPLE.fields, gross_amount: "999.00" });
    expect(first.line_items).toEqual(INVOICE_SAMPLE.line_items);

    // CSV after the edit carries the same provenance columns.
    const csvAfter = exportCsv();
    const afterPrefix = csvPrefix({
      sampleId: INVOICE_ID,
      originalVerdict: INVOICE_SAMPLE.verdict,
      currentVerdict: "needs_review",
      originalReasons: INVOICE_SAMPLE.review_reasons.join("|"),
      currentReasons: "gross",
      edited: true,
      humanDecision: "approved",
      humanDecisionStale: true,
    });
    expect(csvRowFor(csvAfter, INVOICE_ID).startsWith(afterPrefix)).toBe(true);
    expect(csvRowFor(csvAfter, INVOICE_ID)).toContain('""gross_amount"":""999.00""');

    // Clear decision: removes the decision and the stale flag, keeps the edit.
    await user.click(clearButton(review));
    expect(within(review).getByText("No human decision yet")).toBeInTheDocument();
    expect(within(review).queryByRole("button", { name: /clear decision/i })).toBeNull();
    expect(review.querySelector('[data-decision-stale="true"]')).toBeNull();
    expect(queueStatus()).toHaveTextContent(
      `${autoWithoutEdit} auto-approved · ${TOTAL - autoWithoutEdit} need review · 0 of ${TOTAL} reviewed by a human`,
    );
    expect(queueStatus()).not.toHaveTextContent(/stale after edit/);

    const cleared = exportJson();
    const clearedFirst = exportedById(cleared, INVOICE_ID);
    expect(clearedFirst.human_decision).toBeNull();
    expect(clearedFirst.human_decision_stale).toBe(false);
    expect(clearedFirst.edited).toBe(true);
    expect(clearedFirst.original_machine_verdict).toBe(INVOICE_SAMPLE.verdict);
    expect(clearedFirst.current_validation_verdict).toBe("needs_review");

    // Recording a new decision covers the current (edited) values: fresh again.
    await user.click(flagButton(review));
    expect(within(review).getByText(/Human: needs review/)).toBeInTheDocument();
    expect(review.querySelector('[data-decision-stale="true"]')).toBeNull();
    expect(queueStatus()).toHaveTextContent(
      `${autoWithoutEdit} auto-approved · ${TOTAL - autoWithoutEdit} need review · 1 of ${TOTAL} reviewed by a human`,
    );
    expect(queueStatus()).not.toHaveTextContent(/stale after edit/);
  });

  it("editing a scalar field re-validates live and exports original vs current verdicts", async () => {
    const { user } = renderPage();
    await user.click(queueButton(INVOICE_ID));
    const review = reviewRegion();
    const grossLabel = fieldLabel(INVOICE_SAMPLE.doc_type, "gross_amount");
    const gross = within(review).getByLabelText(grossLabel) as HTMLInputElement;
    expect(gross.value).toBe(INVOICE_FIELDS.gross_amount);
    expect(reviewVerdictBadge(review)).toHaveTextContent("Auto-approved");
    expect(reviewVerdictBadge(review)).toHaveAttribute("data-verdict", "auto_approved");

    await user.clear(gross);
    await user.type(gross, "999.00");
    expect(gross).toHaveValue("999.00");
    expect(gross).toHaveAttribute("aria-invalid", "true");

    expect(reviewVerdictBadge(review)).toHaveTextContent("Needs review");
    expect(reviewVerdictBadge(review)).toHaveAttribute("data-verdict", "needs_review");
    expect(review.querySelector('[data-reason="gross"]')).not.toBeNull();
    expect(within(review).getAllByText("gross").length).toBeGreaterThanOrEqual(2);
    expect(review.querySelector('[data-check="gross"]')).toHaveAttribute("data-status", "fail");
    expect(review.querySelector('[data-check="lines_sum"]')).toHaveAttribute("data-status", "pass");
    expect(review.querySelector('[data-check="vat"]')).toHaveAttribute("data-status", "pass");

    const autoAfter = INITIAL_AUTO - (INVOICE_IS_INITIALLY_AUTO ? 1 : 0);
    expect(queueStatus()).toHaveTextContent(
      `${autoAfter} auto-approved · ${TOTAL - autoAfter} need review · 0 of ${TOTAL} reviewed by a human`,
    );
    expect(within(queueButton(INVOICE_ID)).getByText("Needs review")).toBeInTheDocument();
    expect(within(queueButton(INVOICE_ID)).getByText("edited")).toBeInTheDocument();

    const csv = exportCsv();
    const prefix = csvPrefix({
      sampleId: INVOICE_ID,
      originalVerdict: INVOICE_SAMPLE.verdict,
      currentVerdict: "needs_review",
      originalReasons: INVOICE_SAMPLE.review_reasons.join("|"),
      currentReasons: "gross",
      edited: true,
      humanDecision: "",
      humanDecisionStale: false,
    });
    const rowLine = csvRowFor(csv, INVOICE_ID);
    expect(rowLine.startsWith(prefix)).toBe(true);
    expect(rowLine).toContain('""gross_amount"":""999.00""');

    // Editing without a decision never fabricates a stale human decision.
    const first = exportedById(exportJson(), INVOICE_ID);
    expect(first.human_decision).toBeNull();
    expect(first.human_decision_stale).toBe(false);
    expect(first.original_machine_verdict).toBe(INVOICE_SAMPLE.verdict);
    expect(first.current_validation_verdict).toBe("needs_review");
    expect(first.current_review_reasons).toEqual(["gross"]);

    // Fixing the value restores auto_approved and clears the field badge.
    await user.clear(gross);
    await user.type(gross, INVOICE_FIELDS.gross_amount);
    expect(reviewVerdictBadge(review)).toHaveTextContent("Auto-approved");
    expect(reviewVerdictBadge(review)).toHaveAttribute("data-verdict", "auto_approved");
    expect(review.querySelector('[data-reason="gross"]')).toBeNull();
    expect(review.querySelector('[data-check="gross"]')).toHaveAttribute("data-status", "pass");
    expect(gross).not.toHaveAttribute("aria-invalid");
    expect(queueStatus()).toHaveTextContent(
      `${INITIAL_AUTO} auto-approved · ${INITIAL_NEEDS} need review · 0 of ${TOTAL} reviewed by a human`,
    );
  });

  it("editing a line-item cell reports row issues and updates the export payload", async () => {
    const { user } = renderPage();
    await user.click(queueButton(INVOICE_ID));
    const review = reviewRegion();
    const firstLine = INVOICE_LINES[0];
    const originalQuantity = String(firstLine.quantity);
    const editedQuantity = String(Number(originalQuantity) + 1);
    const quantityLabel = `Row 1 ${lineFieldLabel(INVOICE_SAMPLE.doc_type, "quantity")}`;
    const lineTotalLabel = `Row 1 ${lineFieldLabel(INVOICE_SAMPLE.doc_type, "line_total")}`;
    const quantity = within(review).getByLabelText(quantityLabel) as HTMLInputElement;
    expect(quantity.value).toBe(originalQuantity);

    await user.clear(quantity);
    await user.type(quantity, editedQuantity);
    expect(quantity).toHaveValue(editedQuantity);
    // The failing cell is line_total (quantity × unit_price no longer matches),
    // while the edited quantity input itself is schema-valid.
    expect(quantity).not.toHaveAttribute("aria-invalid");
    expect(within(review).getByLabelText(lineTotalLabel)).toHaveAttribute("aria-invalid", "true");

    expect(within(review).getByText(/Row 1:/)).toBeInTheDocument();
    expect(review.querySelector('[data-reason="line_total"]')).not.toBeNull();
    expect(review.querySelector('[data-check="line_total"]')).toHaveAttribute("data-status", "fail");
    expect(review.querySelector('[data-check="lines_sum"]')).toHaveAttribute("data-status", "pass");
    expect(reviewVerdictBadge(review)).toHaveTextContent("Needs review");

    const csv = exportCsv();
    const prefix = csvPrefix({
      sampleId: INVOICE_ID,
      originalVerdict: INVOICE_SAMPLE.verdict,
      currentVerdict: "needs_review",
      originalReasons: INVOICE_SAMPLE.review_reasons.join("|"),
      currentReasons: "line_total",
      edited: true,
      humanDecision: "",
      humanDecisionStale: false,
    });
    const rowLine = csvRowFor(csv, INVOICE_ID);
    expect(rowLine.startsWith(prefix)).toBe(true);
    expect(rowLine).toContain(`""quantity"":""${editedQuantity}""`);

    const exported = exportJson();
    const first = exportedById(exported, INVOICE_ID);
    expect(first.original_machine_verdict).toBe(INVOICE_SAMPLE.verdict);
    expect(first.original_review_reasons).toEqual(INVOICE_SAMPLE.review_reasons);
    expect(first.current_validation_verdict).toBe("needs_review");
    expect(first.current_review_reasons).toEqual(["line_total"]);
    expect(first.edited).toBe(true);
    expect(first.human_decision).toBeNull();
    expect(first.human_decision_stale).toBe(false);
    expect(first.fields).toEqual(INVOICE_SAMPLE.fields);
    expect(first.line_items[0].quantity).toBe(editedQuantity);
    expect(first.line_items[0].line_total).toBe(firstLine.line_total);
  });

  it("marks an existing decision stale when a line-item cell is edited", async () => {
    const { user } = renderPage();
    await user.click(queueButton(INVOICE_ID));
    const review = reviewRegion();
    await user.click(approveButton(review));
    expect(review.querySelector('[data-decision-stale="true"]')).toBeNull();

    const firstLine = INVOICE_LINES[0];
    const quantityLabel = `Row 1 ${lineFieldLabel(INVOICE_SAMPLE.doc_type, "quantity")}`;
    const quantity = within(review).getByLabelText(quantityLabel) as HTMLInputElement;
    await user.clear(quantity);
    await user.type(quantity, String(Number(String(firstLine.quantity)) + 1));
    expect(review.querySelector('[data-decision-stale="true"]')).not.toBeNull();
    expect(queueStatus()).toHaveTextContent("1 stale after edit");

    const first = exportedById(exportJson(), INVOICE_ID);
    expect(first.human_decision).toBe("approved");
    expect(first.human_decision_stale).toBe(true);
    expect(first.current_validation_verdict).toBe("needs_review");
    expect(first.original_machine_verdict).toBe(INVOICE_SAMPLE.verdict);
  });
});

describe("live panel", () => {
  it("renders only when NEXT_PUBLIC_DEMO_API_URL is set and handles loading, success and errors", async () => {
    vi.stubEnv("NEXT_PUBLIC_DEMO_API_URL", "https://gate.intake-pilot.example/extract");
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
    const { user } = renderPage();

    expect(screen.getByRole("heading", { name: "Live extraction" })).toBeInTheDocument();
    const liveRegion = screen.getByRole("region", { name: "Live extraction" });
    const runButtons = within(liveRegion).getAllByRole("button", {
      name: /run live extraction/i,
    });
    expect(runButtons).toHaveLength(LIVE_SAMPLES.length);
    expect(within(liveRegion).getAllByRole("img")).toHaveLength(LIVE_SAMPLES.length);
    for (const sample of LIVE_SAMPLES) {
      expect(within(liveRegion).getByText(new RegExp(sample.sample_id))).toBeInTheDocument();
    }

    // 1) Success: pending fetch shows a loading state, then a read-only result card.
    let resolveFirst!: (response: Response) => void;
    fetchMock.mockReturnValueOnce(
      new Promise<Response>((resolve) => {
        resolveFirst = resolve;
      }),
    );
    const invoiceRunButton = within(liveRegion).getByRole("button", {
      name: `Run live extraction for ${LIVE_INVOICE.sample_id}`,
    });
    await user.click(invoiceRunButton);
    expect(within(liveRegion).getByText(/Calling the live endpoint/i)).toBeInTheDocument();
    expect(invoiceRunButton).toBeDisabled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("https://gate.intake-pilot.example/extract");
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).get("content-type")).toBe("application/json");
    expect(init?.signal).toBeInstanceOf(AbortSignal);
    expect(JSON.parse(String(init?.body))).toEqual({ sample_id: LIVE_INVOICE.sample_id });

    await act(async () => {
      resolveFirst(
        new Response(JSON.stringify(LIVE_INVOICE_RESULT), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });

    expect(
      await within(liveRegion).findByRole("heading", {
        name: new RegExp(`live result · ${LIVE_INVOICE.sample_id}`, "i"),
      }),
    ).toBeInTheDocument();

    // Accessible completion announcement linking to the result container.
    const announcement = within(liveRegion).getByRole("status");
    expect(announcement).toHaveTextContent("Extraction complete — View result");
    const viewLink = within(announcement).getByRole("link", { name: "View result" });
    expect(viewLink).toHaveAttribute("href", `#live-result-${LIVE_INVOICE.sample_id}`);

    const card = liveRegion.querySelector(
      `[data-live-result="${LIVE_INVOICE.sample_id}"]`,
    ) as HTMLElement;
    expect(card).not.toBeNull();
    expect(card).toHaveAttribute("id", `live-result-${LIVE_INVOICE.sample_id}`);
    expect(within(card).getByText("Auto-approved")).toBeInTheDocument();
    expect(within(card).getByLabelText("Bruttobetrag")).toHaveValue("4072.69");
    expect(within(card).getByLabelText("Bruttobetrag")).toHaveAttribute("readonly");
    expect(within(card).getByText("Live extraction trace")).toBeInTheDocument();
    expect(within(card).getByText("1,234 ms")).toBeInTheDocument();
    expect(
      within(card).queryByRole("button", { name: /approve|flag for review/i }),
    ).not.toBeInTheDocument();
    // The fixture is locally valid, so server and local validation agree.
    expect(within(liveRegion).queryByRole("alert")).toBeNull();

    // 2) Error: 429 with a JSON {error} body.
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ error: "daily cap reached" }), {
        status: 429,
        headers: { "Content-Type": "application/json" },
      }),
    );
    await user.click(
      within(liveRegion).getByRole("button", {
        name: `Run live extraction for ${LIVE_DELIVERY.sample_id}`,
      }),
    );
    const alert429 = await within(liveRegion).findByRole("alert");
    expect(alert429).toHaveTextContent(/Daily demo cap reached \(HTTP 429\)/);
    expect(alert429).toHaveTextContent(/daily cap reached/);

    // 3) Error: 403 with a non-JSON body.
    fetchMock.mockResolvedValueOnce(new Response("forbidden", { status: 403 }));
    await user.click(
      within(liveRegion).getByRole("button", {
        name: `Run live extraction for ${LIVE_PO.sample_id}`,
      }),
    );
    await waitFor(() => expect(within(liveRegion).getAllByRole("alert")).toHaveLength(2));
    expect(
      within(liveRegion).getByText(/Live demo is disabled or the request was rejected \(HTTP 403\)/),
    ).toBeInTheDocument();
  });

  it("shows an alert and uses local validation when the server verdict disagrees", async () => {
    vi.stubEnv("NEXT_PUBLIC_DEMO_API_URL", "https://gate.intake-pilot.example/extract");
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
    const { user } = renderPage();

    const liveRegion = screen.getByRole("region", { name: "Live extraction" });
    const tampered = JSON.parse(JSON.stringify(LIVE_INVOICE_RESULT));
    // Server claims auto_approved even though the payload fails the gross check.
    tampered.fields.gross_amount = "0.01";
    tampered.verdict = "auto_approved";
    tampered.review_reasons = [];
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify(tampered), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await user.click(
      within(liveRegion).getByRole("button", {
        name: `Run live extraction for ${LIVE_INVOICE.sample_id}`,
      }),
    );

    await waitFor(() => {
      expect(
        liveRegion.querySelector(`[data-live-result="${LIVE_INVOICE.sample_id}"]`),
      ).not.toBeNull();
    });
    const card = liveRegion.querySelector(
      `[data-live-result="${LIVE_INVOICE.sample_id}"]`,
    ) as HTMLElement;
    const alert = within(card).getByRole("alert");
    expect(alert).toHaveTextContent(
      "Server verdict disagreed with local validation; showing local validation.",
    );
    expect(within(card).getByText("Needs review")).toBeInTheDocument();
    expect(within(card).queryByText("Auto-approved")).toBeNull();
    expect(within(card).getByLabelText("Bruttobetrag")).toHaveValue("0.01");
    expect(card.querySelector('[data-reason="gross"]')).not.toBeNull();
  });

  it("aborts a stalled live request after the client timeout with a friendly message", async () => {
    vi.useFakeTimers();
    vi.stubEnv("NEXT_PUBLIC_DEMO_API_URL", "https://gate.intake-pilot.example/extract");
    const fetchMock = vi.fn<typeof fetch>();
    fetchMock.mockImplementationOnce((_input, init) => {
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("The operation was aborted.", "AbortError"));
        });
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<Page />);

    const liveRegion = screen.getByRole("region", { name: "Live extraction" });
    const runButton = within(liveRegion).getByRole("button", {
      name: `Run live extraction for ${LIVE_INVOICE.sample_id}`,
    });
    fireEvent.click(runButton);
    expect(within(liveRegion).getByText(/Calling the live endpoint/i)).toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_FETCH_TIMEOUT_MS);
    });

    const alert = within(liveRegion).getByRole("alert");
    expect(alert).toHaveTextContent(/Live extraction timed out/i);
    expect(alert).not.toHaveTextContent(/Network error/i);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(runButton).not.toBeDisabled();
  });
});
