import type { Trace } from "@/lib/types";

/** Allowance is a provider usage number, never dollars: show plain decimals. */
export function formatAllowance(value: number | null): string {
  if (value === null) return "n/a";
  const fixed = value.toFixed(8).replace(/0+$/, "").replace(/\.$/, "");
  return fixed.length === 0 ? "0" : fixed;
}

/** Read-only trace chips: tokens, allowance, latency, repair, model. */
export function TraceSummary({
  trace,
  title = "Extraction trace",
}: {
  trace: Trace;
  title?: string;
}) {
  const items: Array<{ label: string; value: string }> = [
    { label: "Prompt tokens", value: trace.prompt_tokens.toLocaleString("en-US") },
    { label: "Completion tokens", value: trace.completion_tokens.toLocaleString("en-US") },
    { label: "Total tokens", value: trace.total_tokens.toLocaleString("en-US") },
    { label: "Allowance", value: formatAllowance(trace.allowance) },
    { label: "Latency", value: `${trace.latency_ms.toLocaleString("en-US")} ms` },
    { label: "LLM calls", value: String(trace.llm_calls) },
    { label: "Repair used", value: trace.repair_used ? "Yes" : "No" },
    { label: "Model", value: trace.model },
  ];

  return (
    <section aria-label={title}>
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600">{title}</h3>
      <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 sm:grid-cols-4">
        {items.map((item) => (
          <div key={item.label} className="min-w-0">
            <dt className="text-[11px] text-slate-600">{item.label}</dt>
            <dd className="truncate font-mono text-xs font-semibold text-slate-900" title={item.value}>
              {item.value}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
