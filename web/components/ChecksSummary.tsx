import { CHECK_INFO, getDocTypeSpec } from "@/lib/fields";
import type { ValidationResult } from "@/lib/types";

function text(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "—";
}

/** Context line shown for a passing check (current value or formula). */
function checkDetail(code: string, validation: ValidationResult): string | null {
  const fields = validation.fields;
  const docType = validation.doc_type;
  const spec = getDocTypeSpec(docType);
  switch (code) {
    case "doc_no":
      if (docType === "delivery_note") {
        return `${text(fields.delivery_note_no)} → ${text(fields.related_order_no)}`;
      }
      return text(fields[spec?.docNoField ?? "doc_no"]);
    case "date":
      return text(fields[spec?.dateField ?? "date"]);
    case "iban":
      return text(fields.supplier_iban);
    case "vat_id":
      return text(docType === "purchase_order" ? fields.buyer_vat_id : fields.supplier_vat_id);
    case "lines_sum":
      return `Σ line_total → net_amount ${text(fields.net_amount)}`;
    case "vat":
      return `19 % of ${text(fields.net_amount)} → vat_amount ${text(fields.vat_amount)}`;
    case "gross":
      return `net + VAT → gross_amount ${text(fields.gross_amount)}`;
    case "total_quantity":
      return `Σ quantity → total_quantity ${text(fields.total_quantity)}`;
    case "line_total":
      return `${Array.isArray(validation.line_items) ? validation.line_items.length : 0} row(s): quantity × unit_price → line_total`;
    case "party":
      if (docType === "delivery_note") {
        return `${text(fields.buyer_name)} · ${text(fields.supplier_name)}`;
      }
      return `${text(fields.currency)} · vat_rate ${text(fields.vat_rate)}`;
    default:
      return null;
  }
}

/**
 * Pass/fail summary of the semantic validators for the current payload.
 * When the payload stopped earlier (json / doc_type / missing / schema), the
 * semantic checks did not run and are reported as such instead of red.
 */
export function ChecksSummary({ validation }: { validation: ValidationResult }) {
  if (!validation.schemaValid) {
    return (
      <div className="rounded-md border border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-700">
        <p className="font-semibold text-slate-800">Semantic checks did not run</p>
        <p className="mt-0.5">
          Fix the structural issues first
          {validation.review_reasons.length > 0
            ? ` (${validation.review_reasons.join(", ")})`
            : ""}
          . Totals, checksums and parties are only evaluated on schema-valid payloads.
        </p>
      </div>
    );
  }

  const spec = getDocTypeSpec(validation.doc_type);
  const checks = spec?.semanticChecks ?? ["doc_no", "date", "party"];

  return (
    <ul aria-label="Deterministic checks" className="grid gap-2 sm:grid-cols-2">
      {checks.map((code) => {
        const info = CHECK_INFO[code] ?? { label: code, description: "" };
        const related = validation.issues.filter((issue) => issue.code === code);
        const passed = related.length === 0;
        const detail = checkDetail(code, validation);
        return (
          <li
            key={code}
            data-check={code}
            data-status={passed ? "pass" : "fail"}
            className={`flex items-start gap-2 rounded-md border px-2.5 py-2 ${
              passed ? "border-emerald-200 bg-emerald-50" : "border-red-300 bg-red-50"
            }`}
          >
            <span
              aria-hidden="true"
              className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${
                passed ? "bg-emerald-700 text-white" : "bg-red-700 text-white"
              }`}
            >
              {passed ? "✓" : "✗"}
            </span>
            <div className="min-w-0">
              <p className="text-xs font-semibold text-slate-900">
                {info.label}
                <span className="sr-only">{passed ? " — passed" : " — failed"}</span>
              </p>
              {passed && detail && (
                <p
                  className="mt-0.5 truncate font-mono text-[11px] text-slate-700"
                  title={`${info.description}: ${detail}`}
                >
                  {detail}
                </p>
              )}
              {!passed && (
                <ul className="mt-1 space-y-0.5 text-[11px] text-red-900">
                  {related.map((issue, index) => (
                    <li key={index} className="break-words">
                      {issue.field && <code className="mr-1 font-mono font-semibold">{issue.field}</code>}
                      {issue.message}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
