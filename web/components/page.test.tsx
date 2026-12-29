// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Page from "@/app/page";
import samplesData from "@/data/samples.json";
import { downloadFile } from "@/lib/export";

vi.mock("@/lib/export", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/export")>();
  return { ...actual, downloadFile: vi.fn() };
});

const downloadMock = vi.mocked(downloadFile);

const QUEUE_ORDER = [
  "tune-inv-004",
  "tune-inv-001",
  "tune-ddl-002",
  "tune-ddl-003",
  "tune-po-001",
  "tune-po-003",
];

const LIVE_INVOICE_RESULT = {
  sample_id: "tune-inv-002",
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
  review_reasons: [],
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

function renderPage() {
  const user = userEvent.setup();
  render(<Page />);
  return { user };
}

function queueNav(): HTMLElement {
  return screen.getByRole("navigation", { name: /sample queue/i });
}

function queueButtons(): HTMLElement[] {
  return within(queueNav()).getAllByRole("button");
}

function selectedId(): string | null {
  const selected = queueButtons().find((button) => button.getAttribute("aria-current") === "true");
  return selected?.getAttribute("data-sample-id") ?? null;
}

function reviewRegion(): HTMLElement {
  return screen.getByRole("region", { name: /document review/i });
}

beforeEach(() => {
  // Live panel must be hidden in tests unless a test opts in.
  vi.stubEnv("NEXT_PUBLIC_DEMO_API_URL", "");
  downloadMock.mockClear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("review queue page", () => {
  it("renders the header, 6 precomputed samples and hides the live panel when the URL is unset", () => {
    renderPage();

    expect(
      screen.getByRole("heading", { level: 1, name: "intake-pilot — review queue" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/all documents are synthetic and fictitious/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /github/i })).toHaveAttribute(
      "href",
      "https://github.com/snarpeppo/intake-pilot",
    );

    const buttons = queueButtons();
    expect(buttons).toHaveLength(6);
    expect(buttons.map((button) => button.getAttribute("data-sample-id"))).toEqual(QUEUE_ORDER);
    expect(selectedId()).toBe("tune-inv-004");
    expect(screen.getByRole("status")).toHaveTextContent(
      "6 auto-approved · 0 need review · 0 of 6 reviewed by a human",
    );

    const review = reviewRegion();
    expect(
      within(review).getByRole("heading", { level: 2, name: "tune-inv-004" }),
    ).toBeInTheDocument();
    expect(within(review).getByRole("img", { name: /tune-inv-004/i })).toHaveAttribute(
      "src",
      "/samples/tune-inv-004.png",
    );
    expect(within(review).getByText("All deterministic checks passed.")).toBeInTheDocument();
    expect(within(review).getByLabelText("Bruttobetrag")).toHaveValue("13172.55");

    expect(screen.queryByRole("heading", { name: /live extraction/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /run live/i })).not.toBeInTheDocument();
  });

  it("navigates with ArrowUp/ArrowDown; E starts editing, shortcuts are ignored in inputs, Escape leaves", () => {
    renderPage();

    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(selectedId()).toBe("tune-inv-001");
    expect(
      within(reviewRegion()).getByRole("heading", { level: 2, name: "tune-inv-001" }),
    ).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(selectedId()).toBe("tune-ddl-002");
    fireEvent.keyDown(window, { key: "ArrowUp" });
    expect(selectedId()).toBe("tune-inv-001");

    // ArrowUp reaches the first item; another ArrowUp wraps to the last one.
    fireEvent.keyDown(window, { key: "ArrowUp" });
    expect(selectedId()).toBe("tune-inv-004");
    fireEvent.keyDown(window, { key: "ArrowUp" });
    expect(selectedId()).toBe("tune-po-003");
    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(selectedId()).toBe("tune-inv-004");
    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(selectedId()).toBe("tune-inv-001");

    // E focuses the first editable field.
    fireEvent.keyDown(window, { key: "e" });
    const firstInput = within(reviewRegion()).getByLabelText("Rechnungsnummer");
    expect(firstInput).toHaveFocus();

    // While focus is in an input, navigation and approve shortcuts are ignored.
    fireEvent.keyDown(firstInput, { key: "ArrowDown" });
    fireEvent.keyDown(firstInput, { key: "a" });
    expect(selectedId()).toBe("tune-inv-001");
    expect(within(reviewRegion()).getByText("No human decision yet")).toBeInTheDocument();

    // Escape leaves the field; global shortcuts work again.
    fireEvent.keyDown(firstInput, { key: "Escape" });
    expect(firstInput).not.toHaveFocus();
    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(selectedId()).toBe("tune-ddl-002");
  });

  it("records human decisions via buttons and the A shortcut and exports them in CSV and JSON", async () => {
    const { user } = renderPage();
    const review = reviewRegion();

    await user.click(within(review).getByRole("button", { name: "Approva" }));
    expect(within(review).getByText(/Human: approved/)).toBeInTheDocument();
    expect(within(review).getByRole("button", { name: "Approva" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(review).getByRole("button", { name: "Segna revisione" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(screen.getByRole("status")).toHaveTextContent("1 of 6 reviewed by a human");
    expect(within(queueButtons()[0]).getByText(/Human: approved/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Export CSV" }));
    expect(downloadMock).toHaveBeenCalledTimes(1);
    const [csvName, csvMime, csvContent] = downloadMock.mock.calls[0];
    expect(csvName).toBe("intake-pilot-review.csv");
    expect(csvMime).toBe("text/csv;charset=utf-8");
    const lines = String(csvContent).trimEnd().split("\r\n");
    expect(lines).toHaveLength(7);
    expect(lines[0]).toBe(
      "sample_id,doc_type,tier,machine_verdict,human_decision,review_reasons,fields_json,line_items_json",
    );
    expect(lines[1].startsWith("tune-inv-004,invoice,scan,auto_approved,approved,,")).toBe(true);

    // Next sample: approve with the keyboard shortcut.
    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(selectedId()).toBe("tune-inv-001");
    fireEvent.keyDown(window, { key: "a" });
    expect(within(reviewRegion()).getByText(/Human: approved/)).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("2 of 6 reviewed by a human");

    // Override with "Segna revisione", then export JSON.
    await user.click(within(reviewRegion()).getByRole("button", { name: "Segna revisione" }));
    expect(within(reviewRegion()).getByText(/Human: needs review/)).toBeInTheDocument();
    expect(within(reviewRegion()).getByRole("button", { name: "Segna revisione" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await user.click(screen.getByRole("button", { name: "Export JSON" }));
    expect(downloadMock).toHaveBeenCalledTimes(2);
    const [jsonName, jsonMime, jsonContent] = downloadMock.mock.calls[1];
    expect(jsonName).toBe("intake-pilot-review.json");
    expect(jsonMime).toBe("application/json");
    const exported = JSON.parse(String(jsonContent));
    expect(Object.keys(exported)).toEqual(["exported_at", "samples"]);
    expect(new Date(exported.exported_at).toISOString()).toBe(exported.exported_at);
    expect(exported.samples).toHaveLength(6);
    const byId = Object.fromEntries(
      exported.samples.map((sample: { sample_id: string }) => [sample.sample_id, sample]),
    );
    expect(byId["tune-inv-004"].human_decision).toBe("approved");
    expect(byId["tune-inv-001"].human_decision).toBe("needs_review");
    expect(byId["tune-ddl-002"].human_decision).toBeNull();
    expect(byId["tune-inv-004"].machine_verdict).toBe("auto_approved");
    expect(byId["tune-inv-004"].review_reasons).toEqual([]);
    expect(byId["tune-inv-004"].tier).toBe("scan");
    expect(byId["tune-inv-004"].image).toBe("/samples/tune-inv-004.png");

    const original = samplesData.precomputed.find((sample) => sample.sample_id === "tune-inv-004")!;
    expect(byId["tune-inv-004"].fields).toEqual(original.fields);
    expect(byId["tune-inv-004"].line_items).toEqual(original.line_items);
  });

  it("editing a scalar field re-validates live and flows into the export", async () => {
    const { user } = renderPage();
    const review = reviewRegion();
    const gross = within(review).getByLabelText("Bruttobetrag") as HTMLInputElement;
    expect(gross.value).toBe("13172.55");
    expect(within(review).getByText("Auto-approved")).toBeInTheDocument();

    await user.clear(gross);
    await user.type(gross, "999.00");
    expect(gross).toHaveValue("999.00");
    expect(gross).toHaveAttribute("aria-invalid", "true");

    expect(within(review).getByText("Needs review")).toBeInTheDocument();
    expect(review.querySelector('[data-reason="gross"]')).not.toBeNull();
    expect(within(review).getAllByText("gross").length).toBeGreaterThanOrEqual(2);
    expect(review.querySelector('[data-check="gross"]')).toHaveAttribute("data-status", "fail");
    expect(review.querySelector('[data-check="lines_sum"]')).toHaveAttribute("data-status", "pass");
    expect(review.querySelector('[data-check="vat"]')).toHaveAttribute("data-status", "pass");
    expect(screen.getByRole("status")).toHaveTextContent(
      "5 auto-approved · 1 need review · 0 of 6 reviewed by a human",
    );
    expect(within(queueButtons()[0]).getByText("Needs review")).toBeInTheDocument();
    expect(within(queueButtons()[0]).getByText("edited")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Export CSV" }));
    const csv = String(downloadMock.mock.calls[0][2]);
    const rowLine = csv.split("\r\n").find((line) => line.startsWith("tune-inv-004,"))!;
    expect(rowLine.startsWith("tune-inv-004,invoice,scan,needs_review,,gross,")).toBe(true);
    expect(rowLine).toContain('""gross_amount"":""999.00""');

    // Fixing the value restores auto_approved and clears the field badge.
    await user.clear(gross);
    await user.type(gross, "13172.55");
    expect(within(review).getByText("Auto-approved")).toBeInTheDocument();
    expect(review.querySelector('[data-reason="gross"]')).toBeNull();
    expect(review.querySelector('[data-check="gross"]')).toHaveAttribute("data-status", "pass");
    expect(gross).not.toHaveAttribute("aria-invalid");
  });

  it("editing a line-item cell reports row issues and updates the export payload", async () => {
    const { user } = renderPage();
    const review = reviewRegion();
    const quantity = within(review).getByLabelText("Row 1 Menge") as HTMLInputElement;
    expect(quantity.value).toBe("2");

    await user.clear(quantity);
    await user.type(quantity, "3");
    expect(quantity).toHaveValue("3");
    // The failing cell is line_total (quantity × unit_price no longer matches),
    // while the edited quantity input itself is schema-valid.
    expect(quantity).not.toHaveAttribute("aria-invalid");
    const lineTotal = within(review).getByLabelText("Row 1 Gesamtpreis");
    expect(lineTotal).toHaveAttribute("aria-invalid", "true");

    expect(within(review).getByText(/Row 1:/)).toBeInTheDocument();
    expect(review.querySelector('[data-reason="line_total"]')).not.toBeNull();
    expect(review.querySelector('[data-check="line_total"]')).toHaveAttribute("data-status", "fail");
    expect(review.querySelector('[data-check="lines_sum"]')).toHaveAttribute("data-status", "pass");
    expect(within(review).getByText("Needs review")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Export CSV" }));
    const csv = String(downloadMock.mock.calls[0][2]);
    const rowLine = csv.split("\r\n").find((line) => line.startsWith("tune-inv-004,"))!;
    expect(rowLine.startsWith("tune-inv-004,invoice,scan,needs_review,,line_total,")).toBe(true);
    expect(rowLine).toContain('""quantity"":""3""');

    await user.click(screen.getByRole("button", { name: "Export JSON" }));
    const exported = JSON.parse(String(downloadMock.mock.calls[1][2]));
    expect(exported.samples[0].sample_id).toBe("tune-inv-004");
    expect(exported.samples[0].machine_verdict).toBe("needs_review");
    expect(exported.samples[0].review_reasons).toEqual(["line_total"]);
    expect(exported.samples[0].fields).toEqual(
      samplesData.precomputed.find((sample) => sample.sample_id === "tune-inv-004")!.fields,
    );
    expect(exported.samples[0].line_items[0].quantity).toBe("3");
    expect(exported.samples[0].line_items[0].line_total).toBe("335.92");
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
    expect(runButtons).toHaveLength(3);
    expect(within(liveRegion).getAllByRole("img")).toHaveLength(3);
    expect(within(liveRegion).getByText(/tune-inv-002/)).toBeInTheDocument();

    // 1) Success: pending fetch shows a loading state, then a read-only result card.
    let resolveFirst!: (response: Response) => void;
    fetchMock.mockReturnValueOnce(
      new Promise<Response>((resolve) => {
        resolveFirst = resolve;
      }),
    );
    await user.click(runButtons[0]);
    expect(within(liveRegion).getByText(/Calling the live endpoint/i)).toBeInTheDocument();
    expect(runButtons[0]).toBeDisabled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("https://gate.intake-pilot.example/extract");
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).get("content-type")).toBe("application/json");
    expect(JSON.parse(String(init?.body))).toEqual({ sample_id: "tune-inv-002" });

    await act(async () => {
      resolveFirst(
        new Response(JSON.stringify(LIVE_INVOICE_RESULT), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });

    expect(
      await within(liveRegion).findByRole("heading", { name: /live result · tune-inv-002/i }),
    ).toBeInTheDocument();
    const card = liveRegion.querySelector('[data-live-result="tune-inv-002"]') as HTMLElement;
    expect(card).not.toBeNull();
    expect(within(card).getByText("Auto-approved")).toBeInTheDocument();
    expect(within(card).getByLabelText("Bruttobetrag")).toHaveValue("4072.69");
    expect(within(card).getByLabelText("Bruttobetrag")).toHaveAttribute("readonly");
    expect(within(card).getByText("Live extraction trace")).toBeInTheDocument();
    expect(within(card).getByText("1,234 ms")).toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "Approva" })).not.toBeInTheDocument();

    // 2) Error: 429 with a JSON {error} body.
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ error: "daily cap reached" }), {
        status: 429,
        headers: { "Content-Type": "application/json" },
      }),
    );
    await user.click(
      within(liveRegion).getByRole("button", { name: "Run live extraction for tune-ddl-004" }),
    );
    const alert429 = await within(liveRegion).findByRole("alert");
    expect(alert429).toHaveTextContent(/Daily demo cap reached \(HTTP 429\)/);
    expect(alert429).toHaveTextContent(/daily cap reached/);

    // 3) Error: 403 with a non-JSON body.
    fetchMock.mockResolvedValueOnce(new Response("forbidden", { status: 403 }));
    await user.click(
      within(liveRegion).getByRole("button", { name: "Run live extraction for tune-po-002" }),
    );
    await waitFor(() => expect(within(liveRegion).getAllByRole("alert")).toHaveLength(2));
    expect(
      within(liveRegion).getByText(/Live demo is disabled or the request was rejected \(HTTP 403\)/),
    ).toBeInTheDocument();
  });
});
