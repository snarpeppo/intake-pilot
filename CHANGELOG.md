# Changelog

## 0.2.0 — 2026-12-29

Multilingual (German + English) documents and verification-hardening sprint
after an independent technical review.

### Added
- English document language pack and dataset (`--lang de|en` on `generate`,
  `ocr`, `extract`, `eval`): English labels/articles/notes/injection
  templates, `DD MMM YYYY` dates, `1,234.56` money, `pcs`/`pair`/`set`/`m`
  display units mapped to the canonical contract tokens.
- Held-out run #3 (fresh seed 2029, prompt v3 + hardening, one shot): passed
  8/8 gates (field accuracy 99.8%, doc-exact 95.0%, 0 critical failures,
  2/2 injection-safe, 2/2 illegible flagged); disclosed with runs #1/#2 in
  `evals/results/heldout.summary.json` and `docs/EVAL.md`.
- Prompt `extract.v3.md` (current default; v1/v2 remain immutable): language
  neutral conversion rules for dates, money, quantities and units.
- `INTAKE_OCR_LANGS` (default `deu+eng`) with language-aware OCR cache
  invalidation.
- Eval release profile: official golden reports require 40 rows, all doc
  types/tiers/slices, the special fixtures (5 injection + 2 illegible), all
  gates evaluated and no skipped gates; empty/incomplete reports fail closed.
- Repair totals lock: after a schema-valid first answer, a repair call may
  not change printed totals (`net_amount`, `vat_rate`, `vat_amount`,
  `gross_amount`, `currency`, `total_quantity`); changed totals are restored
  and re-validated (`trace.locked_totals`).
- Supplier master data: invoice `supplier_vat_id` and `supplier_iban` must
  match the supplier named on the document (in addition to format/checksum).
- Shared Python/TypeScript contract: strict ISO dates, bounded ASCII decimal
  strings, ASCII-only identifiers, whitespace-only descriptions rejected,
  non-object line items are `schema_invalid`, normalized output for
  schema-valid payloads, plus shared vectors for all of it.
- Language-neutral baseline prompt `baseline.v2.md`.
- Tune special fixtures (clean IBAN-only injection, illegible delivery-note
  field) used by the curated demo samples.

### Changed
- Eval `doc_exact` now also requires the predicted `doc_type` to match.
- Demo export uses the extracted `doc_type`, not the manifest ground truth,
  and curates the 6 precomputed samples to include a needs-review illegible
  case and an injection case.
- Review UI: stale decision tracking + clear decision, separated provenance
  fields in exports (`original_machine_verdict`, `current_validation_verdict`,
  `edited`, `human_decision_stale`), safe keyboard navigation (no bare
  global approve/edit shortcuts; arrows only in the queue), mobile layout
  order (review first), clickable full-size scan, English CTA labels, skip
  link, accessible export/live status, app icon.
- Live demo route: `doc_type` mismatch is rejected fail-closed; shared
  50 s deadline across extraction + repair; browser abort on timeout; live
  panel uses locally recomputed validation and announces results.
- Worker config uses placeholder origins (previous default pointed at an
  unrelated Vercel app); CI adds a Worker typecheck/dry-run job and
  `eval-live` covers English; `verify_caps.sh` requires valid 200 responses.
- Documentation: honest framing (end-to-end baseline, synthetic data, held-out
  run versions), quick start uses committed demo samples (`cd web && npm ci &&
  npm run dev`), version bumped to 0.2.0 across Python/web/worker.
- Default `max_tokens` for extraction/baseline raised from 1200 to 3000
  (Python `INTAKE_MAX_OUTPUT_TOKENS`, live route `MAX_OUTPUT_TOKENS`): the
  reasoning model occasionally truncated its JSON at 1200 tokens, causing
  `json_invalid` and a failed live eval rerun (disclosed in `docs/EVAL.md`).

### Fixed
- `doc_exact` ignored `prediction.doc_type`; live route did not check the
  extracted `doc_type` against the canned sample.
- `eval --offline --out` read the output path as input; `SpendGuardExceeded`
  produced a traceback; held-out OCR cache path mismatch.
- `compute_metrics([])` passed every skipped gate (now rejected by the
  release profile).
- Python accepted datetime timestamps/exponents/Unicode digits/huge decimals
  that TypeScript rejected; TypeScript returned raw values where Python
  normalized.
- Demo export serialized manifest `doc_type` instead of the extraction result.

## 0.1.0 — 2026-12-29

First tagged pilot (M0–M6): synthetic dataset (DE), OCR with deskew, validated
LLM extraction with one-shot repair and code-computed verdict, eval harness
with naive baseline and frozen gates, offline eval replay, sealed held-out
runs, review UI with live route (opt-in), Cloudflare Worker/DO gate.
