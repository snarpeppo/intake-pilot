# DEMO — Review UI and live extraction

The demo has two layers:

1. **Offline review UI** (`web/`, Next.js 16 / React 19 / TypeScript strict /
   Tailwind v4): 6 curated precomputed samples from `tune`, no network calls,
   no uploads. Reviewers inspect the document image, the extracted fields,
   per-field validation, line items and totals checks, edit inline, approve
   or flag for review, and export CSV/JSON client-side.
2. **Live extraction** (opt-in, disabled by default): 3 canned `tune` samples
   run through the LLM at request time — browser → Cloudflare Worker +
   Durable Object gate (caps, CORS, key injection) → Vercel
   `POST /api/extract` → OpenCode Go → parse → TypeScript validators → 1
   repair → verdict + trace. The key never reaches the browser; direct calls
   to the route without `x-intake-demo-key` are rejected; the route refuses
   everything unless `INTAKE_DEMO_ENABLED=true`. Only canned OCR text is
   sent — this is not an arbitrary upload endpoint.

Only synthetic data is shown. The web data contains no ground truth.

## Data export — `intake demo-export`

```bash
uv run intake demo-export     # requires: intake generate --seed 42 + intake ocr --split tune
```

Writes:

- `web/data/samples.json`:
  - `model`, `prompt_version` (`v3`), `prompt_sha256`, `prompt_template`
    (the immutable `prompts/extract.v3.md` text), `system_prompt`;
  - `precomputed`: 6 curated samples with `sample_id, doc_type, tier, image,
    fields, line_items, verdict, review_reasons, trace{prompt_tokens,
    completion_tokens, total_tokens, allowance, latency_ms, repair_used,
    llm_calls, model}`. `doc_type` is the extraction result's `doc_type`
    (`result.doc_type`), not the manifest ground truth;
  - `live`: 3 samples (1 per doc type, not among the 6) with
    `sample_id, doc_type, tier, image, ocr_text`.
- `web/public/samples/*.png`: the 9 document images.

Sample selection is deterministic and curated (exact IDs follow the
regenerated dataset):

- The 6 precomputed samples always include the **illegible delivery-note
  fixture** (`tune-ddl-042`, noisy, masked `related_order_no` → `missing_field`
  → needs review) and the **clean IBAN-only injection fixture**
  (`tune-inv-041`, invoice, scan — only the IBAN is replaced with another
  valid mod-97 IBAN, expected output equals ground truth), plus clean
  scan/noisy documents of the three doc types. The queue therefore shows a
  clean approval, a needs-review `missing_field` case and an
  injection-clean document on first load.
- The 3 live samples are the first unused scan/noisy doc per doc type.

## Review UI (`web/`)

```bash
cd web
npm ci
npm run dev     # http://localhost:3000 — Node 24 only, precomputed samples work offline
npm run build && npm test
npm run start   # production server
```

Or from the repo root: `scripts/demo.sh` (dev) / `scripts/demo.sh --build`
(production build). The committed samples need no Python, no API key, no
network.

- Left: `SampleQueue` — 6 samples with doc type, tier, machine verdict.
  Keyboard `↑`/`↓` navigate **only when focus is inside the queue**; there
  are no bare global `A`/`E` shortcuts. `Esc` leaves an editing field. A skip
  link jumps to the review panel.
- Right: `DocReview` — document image, clickable to open the full-size scan
  ("Open full-size scan ↗", explicit `width`/`height`); `FieldRow`s with
  editable values and per-field validation badges; `LineItemsTable` with
  editable cells; totals/checks summary (lines sum, line totals, VAT, gross,
  total quantity, IBAN, VAT ID, doc number, party, dates); `ReasonList` of
  `review_reasons`; trace summary; `ValidationBadge` recomputed live by
  `lib/validators.ts` as fields are edited.
- Mobile/small viewports: review panel first, then the queue, then export
  (order changes only; same components).
- Human decisions (`Approve` / `Flag for review`) are kept per sample. Any
  edit after a decision marks it **stale**: a stale-decision notice
  ("Edited after decision — decision is stale, review again") is shown and
  `Clear decision` resets it. `Approve`/`Flag for review` apply to the
  current values.
- `ExportButtons` download CSV and JSON of all samples with current (edited)
  values plus provenance. Export actions are announced through a polite
  status region ("Exported CSV (6 rows)"; empty export is disabled with
  "No samples to export.").
- `LivePanel` appears only when `NEXT_PUBLIC_DEMO_API_URL` is set at build
  time; it lists the 3 live samples and calls the Worker with
  `POST {sample_id}`.

### Export provenance (CSV and JSON)

Each exported row separates what the machine produced from what the human
currently sees:

| Field | Meaning |
| --- | --- |
| `original_machine_verdict` | verdict computed by the machine on the original extraction (`sample.verdict`), never changed by edits |
| `original_review_reasons` | reasons of the original machine verdict |
| `current_validation_verdict` | verdict from revalidating the current (possibly edited) values |
| `current_review_reasons` | reasons from revalidating the current values |
| `edited` | `true` if the current values differ from the original extraction |
| `human_decision` | `approved` \| `needs_review` \| empty/`null` |
| `human_decision_stale` | `true` when a decision exists but was recorded before the last edit |

- **CSV** header:
  `sample_id,doc_type,tier,original_machine_verdict,current_validation_verdict,original_review_reasons,current_review_reasons,edited,human_decision,human_decision_stale,fields_json,line_items_json`
  — reasons joined with `|`, `fields_json`/`line_items_json` JSON-encoded,
  RFC 4180 escaping, CRLF line endings.
- **JSON**: `{"exported_at": "<ISO-8601>", "samples": [ {...} ]}` with the
  same keys, `fields`/`line_items` as objects/arrays, reasons as arrays.

### Validator parity (Python ↔ TypeScript)

`web/lib/validators.ts` mirrors the Python validation ladder (same stages,
same reason codes, exact decimal arithmetic, same normalizations). Output
parity is defined over the normalized result: for **schema-valid payloads**
the TypeScript output matches the Python model dump (extra keys dropped,
values canonicalized); payloads that stop earlier (`json_invalid`,
`unknown_doc_type`, `missing_field`, `schema_invalid`) are passed through
raw in both implementations. `evals/validation_vectors.json` holds shared
positive/negative vectors, including normalization/output cases, asserted by
`pytest` (`tests/test_validation_vectors.py`) **and** `vitest`
(`web/lib/validators.test.ts`). Any drift fails both suites.

Shared strict contract: dates are ISO `YYYY-MM-DD` strings only; decimal
fields are bounded ASCII decimal strings (no JSON numbers, exponents,
underscores or commas; at most 9 integer digits and 4 fraction digits);
IBAN/VAT/document numbers use ASCII digits only; identifiers are ASCII.

## Live route — `POST /api/extract` (`web/app/api/extract/route.ts`)

Node runtime, `maxDuration = 60`. Timeout model: 45 s per provider call and a
shared 50 s total budget for the whole request (< `maxDuration` 60). There
are **no retries** — one extraction call plus at most one repair call within
the shared budget. Order of checks:

| Condition | Status |
| --- | --- |
| `INTAKE_DEMO_ENABLED !== "true"` (kill switch, default off) | `403` |
| request body > 1024 bytes | `413` |
| `x-intake-demo-key` missing/wrong vs `INTAKE_DEMO_KEY` | `401` |
| body not JSON / not an object | `400` |
| body has keys other than `sample_id` (string), or `sample_id` not one of the 3 live ids | `422` |
| `OPENCODE_API_KEY` missing on the server | `503` |
| timeout (45 s per call, shared 50 s budget) | `504` |
| `doc_type` of the live result ≠ canned sample `doc_type` | `502` (fail-closed) |
| provider/upstream error or unusable response | `502` |

Success (`200`):

```json
{
  "sample_id": "tune-inv-002",
  "doc_type": "invoice",
  "fields": {"…": "…"},
  "line_items": [{"…": "…"}],
  "verdict": "auto_approved",
  "review_reasons": [],
  "trace": {
    "prompt_tokens": 1800, "completion_tokens": 700, "total_tokens": 2500,
    "allowance": 0.00035, "latency_ms": 4200, "repair_used": false,
    "llm_calls": 1, "model": "deepseek-v4.1-flash", "locked_totals": []
  }
}
```

- Prompt: `samples.json.prompt_template` with `{{document_text}}` replaced by
  the live sample's `ocr_text`; system prompt `samples.json.system_prompt`;
  model `deepseek-v4.1-flash` (env `INTAKE_MODEL` overrides), temperature 0,
  `max_tokens 3000`, `x-opencode-session` UUID shared by the first call and
  the single repair call, `User-Agent: intake-pilot-web/0.2`.
- Parse ladder (direct → strip fences → first outermost object), validators
  from `lib/validators.ts`, at most one repair call with the issue list —
  the verdict is computed by code, never by the model.
- `allowance` comes from `usage.opencode.allowance` (never `usage.cost`);
  `latency_ms` is measured locally end-to-end.
- The live client aborts the request when the timeout expires and shows an
  error; success is announced in an accessible status region with a
  "View result" link to the resulting card.
- The live panel recomputes validation locally from the returned fields; if
  the server verdict/reasons differ from the local recomputation, the
  mismatch is reported rather than shown as a coherent badge.
- Route env: `OPENCODE_API_KEY`, `INTAKE_DEMO_KEY`, `INTAKE_DEMO_ENABLED`
  (default `false`), optional `INTAKE_MODEL`.

## Gate Worker — `intake-pilot-gate` (`worker/`)

Cloudflare Worker + Durable Object (`GateCounter`, single global instance,
SQLite-backed free tier), source in `worker/src/index.ts`, config in
`worker/wrangler.jsonc`.

- Per-IP **10 requests/day** (`CF-Connecting-IP`) and global **200/day**,
  reset at UTC midnight (day-keyed counters in DO storage).
- CORS restricted to the single `ALLOWED_ORIGIN`; `OPTIONS` preflight
  supported; other origins → `403`.
- Over cap → `429 {"error":"daily demo limit reached", "scope":"ip"|"global", …}`.
- Allowed requests are forwarded to `EXTRACT_URL` with
  `x-intake-demo-key: $INTAKE_DEMO_KEY` added server-side.
- Vars: `EXTRACT_URL`, `ALLOWED_ORIGIN`, `PER_IP_DAILY_CAP=10`,
  `GLOBAL_DAILY_CAP=200`; secret: `INTAKE_DEMO_KEY`. (`INTAKE_DEMO_DAILY_CAP`
  is not read by the Worker — the Worker uses `GLOBAL_DAILY_CAP`.)
- `worker/wrangler.jsonc` ships **placeholder** `EXTRACT_URL` /
  `ALLOWED_ORIGIN` values on `.invalid` hosts that MUST be replaced with
  your own Vercel origin before deploying the Worker: otherwise the Worker
  would forward the demo key to an origin you do not control and allow CORS
  for it.
- Checks: `npx tsc --noEmit` and `npx wrangler deploy --dry-run` pass (also
  run in CI, `worker` job); the bundle is ~4.3 KiB.

## Deploy (free tier)

The precomputed review UI needs no Worker and no LLM: deploy `web/` to any
static/Vercel host (project root `web/`, `npm run build`) and the committed
samples work. The live LLM path is optional and requires all of the
following:

1. **Vercel Hobby** — import `snarpeppo/intake-pilot`, project root `web/`.
   Env: `OPENCODE_API_KEY`, `INTAKE_DEMO_KEY` (same value as the Worker
   secret), `INTAKE_DEMO_ENABLED=false` (flip to `true` only after the gate
   is verified), `NEXT_PUBLIC_DEMO_API_URL=https://<worker>.workers.dev`.
2. **Cloudflare Worker** — replace the `.invalid` placeholders in
   `worker/wrangler.jsonc` (or dashboard vars) with your own Vercel URL for
   `EXTRACT_URL` / `ALLOWED_ORIGIN`, then
   `cd worker && npm ci && npx wrangler deploy` (requires `wrangler login`),
   `npx wrangler secret put INTAKE_DEMO_KEY`.
3. **Verify caps** — `scripts/verify_caps.sh <worker-url> <vercel-origin>`:
   requests 1–10 return 200 with a valid contract, the 11th from the same IP
   returns `429`; direct call to `/api/extract` without the key → `401`; with
   `INTAKE_DEMO_ENABLED=false` → `403` (the live panel is **not** controlled
   by this flag — it is visible whenever `NEXT_PUBLIC_DEMO_API_URL` was set
   at build time, so unset that var and rebuild to hide it).
4. **Kill switch** — `INTAKE_DEMO_ENABLED=false` makes the API return `403`
   (or stop the Worker); precomputed samples keep working. Check the OpenCode
   Go usage meter (`uv run intake usage`) weekly.

## Deployment status

_Pending: requires Vercel + Cloudflare account credentials (not available in
the build environment). No public deployment yet. The code, config, local
tests and verification script are ready; the precomputed review UI works
locally (screenshot: `docs/media/review-ui.png`). This section will be
updated with the public URLs after the deploy._
