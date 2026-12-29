# DEMO — Review UI and live extraction

The demo has two layers:

1. **Offline review UI** (`web/`, Next.js 16 / React 19 / TypeScript strict /
   Tailwind v4): 6 precomputed samples from `tune`, no network calls, no
   uploads. Reviewers inspect the document image, the extracted fields,
   per-field validation, line items and totals checks, edit inline, approve
   or flag for review, and export CSV/JSON client-side.
2. **Live extraction** (opt-in, disabled by default): 3 canned `tune` samples
   run through the LLM at request time — browser → Cloudflare Worker +
   Durable Object gate (caps, CORS, key injection) → Vercel
   `POST /api/extract` → OpenCode Go → parse → TypeScript validators → 1
   repair → verdict + trace. The key never reaches the browser; direct calls
   to the route without `x-intake-demo-key` are rejected; the route refuses
   everything unless `INTAKE_DEMO_ENABLED=true`.

Only synthetic data is shown. The web data contains no ground truth.

## Data export — `intake demo-export`

```bash
uv run intake demo-export     # requires: intake generate --seed 42 + ocr/tune cache
```

Writes:

- `web/data/samples.json`:
  - `model`, `prompt_version` (`v2`), `prompt_sha256`, `prompt_template`
    (the immutable `prompts/extract.v2.md` text), `system_prompt`;
  - `precomputed`: 6 samples (2 per doc type: one `scan`, one `noisy`) with
    `sample_id, doc_type, tier, image, fields, line_items, verdict,
    review_reasons, trace{prompt_tokens, completion_tokens, total_tokens,
    allowance, latency_ms, repair_used, llm_calls, model}`;
  - `live`: 3 samples (1 per doc type, not among the 6) with
    `sample_id, doc_type, tier, image, ocr_text`.
- `web/public/samples/*.png`: the 9 document images.

Sample selection is deterministic (first scan + first noisy per doc type from
`tune`, then the first unused scan/noisy doc per type for live).

## Review UI (`web/`)

```bash
cd web
npm ci
npm run build && npm test
npm run start   # http://localhost:3000 (precomputed samples work offline)
```

- Left: `SampleQueue` — 6 samples with doc type, tier, machine verdict.
  `↑`/`↓` navigate, `A` approve, `E` edit (shortcuts are ignored while typing).
- Right: `DocReview` — document image; `FieldRow`s with editable values and
  per-field validation badges; `LineItemsTable` with editable cells;
  totals/checks summary (lines sum, line totals, VAT, gross, total quantity,
  IBAN, VAT ID, doc number, party, dates); `ReasonList` of `review_reasons`;
  trace summary; `ValidationBadge` recomputed live by `lib/validators.ts` as
  fields are edited.
- Human decisions (`Approva` / `Segna revisione`) are kept per sample;
  `ExportButtons` download CSV and JSON of all samples with the current
  (edited) values, machine verdict, human decision and reasons.
- `LivePanel` appears only when `NEXT_PUBLIC_DEMO_API_URL` is set at build
  time; it lists the 3 live samples and calls the Worker with
  `POST {sample_id}`.

### Validator parity (Python ↔ TypeScript)

`web/lib/validators.ts` is an exact port of the Python validation ladder
(same stages, same reason codes, exact decimal arithmetic, same
normalizations). `evals/validation_vectors.json` holds 32 payload cases,
6 IBAN vectors and 6 VAT-ID vectors; it is asserted by `pytest`
(`tests/test_validation_vectors.py`) **and** `vitest`
(`web/lib/validators.test.ts`). Any drift fails both suites.

## Live route — `POST /api/extract` (`web/app/api/extract/route.ts`)

Node runtime, `maxDuration = 60`. Order of checks:

| Condition | Status |
| --- | --- |
| `INTAKE_DEMO_ENABLED !== "true"` (kill switch, default off) | `403` |
| request body > 1024 bytes | `413` |
| `x-intake-demo-key` missing/wrong vs `INTAKE_DEMO_KEY` | `401` |
| body not JSON / not an object | `400` |
| body has keys other than `sample_id` (string), or `sample_id` not one of the 3 live ids | `422` |
| `OPENCODE_API_KEY` missing on the server | `503` |
| provider timeout (45 s per call) | `504` |
| provider error after retries | `502` |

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
    "llm_calls": 1, "model": "deepseek-v4.1-flash"
  }
}
```

- Prompt: `samples.json.prompt_template` with `{{document_text}}` replaced by
  the live sample's `ocr_text`; system prompt `samples.json.system_prompt`;
  model `deepseek-v4.1-flash` (env `INTAKE_MODEL` overrides), temperature 0,
  `max_tokens 1200`, `x-opencode-session` UUID shared by the first call and
  the single repair call, `User-Agent: gb-intake-pilot/0.1`.
- Parse ladder (direct → strip fences → first outermost object), validators
  from `lib/validators.ts`, at most one repair call with the issue list —
  the verdict is computed by code, never by the model.
- `allowance` comes from `usage.opencode.allowance` (never `usage.cost`);
  `latency_ms` is measured locally end-to-end.
- Route env: `OPENCODE_API_KEY`, `INTAKE_DEMO_KEY`, `INTAKE_DEMO_ENABLED`
  (default `false`), optional `INTAKE_MODEL`.

## Gate Worker — `intake-pilot-gate` (`worker/`)

Cloudflare Worker + Durable Object (`GateCounter`, single global instance,
SQLite-backed free tier), source in `worker/src/index.ts`, config in
`worker/wrangler.jsonc`.

- Per-IP **10 requests/day** (`CF-Connecting-IP`) and global **200/day**,
  reset at UTC midnight (day-keyed counters in DO storage).
- CORS restricted to the single `ALLOWED_ORIGIN` (Vercel production origin);
  `OPTIONS` preflight supported; other origins → `403`.
- Over cap → `429 {"error":"daily demo limit reached", "scope":"ip"|"global", …}`.
- Allowed requests are forwarded to `EXTRACT_URL` with
  `x-intake-demo-key: $INTAKE_DEMO_KEY` added server-side.
- Vars: `EXTRACT_URL`, `ALLOWED_ORIGIN`, `PER_IP_DAILY_CAP=10`,
  `GLOBAL_DAILY_CAP=200`; secret: `INTAKE_DEMO_KEY`.
- Checks: `npx tsc --noEmit` and `npx wrangler deploy --dry-run` pass; the
  bundle is ~4.3 KiB.

## Deploy (free tier)

1. **Vercel Hobby** — import `snarpeppo/intake-pilot`, project root `web/`.
   Env: `OPENCODE_API_KEY`, `INTAKE_DEMO_KEY` (same value as the Worker
   secret), `INTAKE_DEMO_ENABLED=false` (flip to `true` only after the gate
   is verified), `NEXT_PUBLIC_DEMO_API_URL=https://<worker>.workers.dev`.
2. **Cloudflare Worker** — `cd worker && npm ci && npx wrangler deploy`
   (requires `wrangler login`), set `EXTRACT_URL` / `ALLOWED_ORIGIN` to the
   Vercel URL, `npx wrangler secret put INTAKE_DEMO_KEY`.
3. **Verify caps** — `scripts/verify_caps.sh <worker-url> <vercel-origin>`:
   requests 1–10 pass, the 11th from the same IP returns `429`; direct call
   to `/api/extract` without the key → `401`; with `INTAKE_DEMO_ENABLED=false`
   → `403` and the live panel is hidden.
4. **Kill switch** — flip `INTAKE_DEMO_ENABLED=false` (or stop the Worker);
   precomputed samples keep working. Check the OpenCode Go usage meter
   (`uv run intake usage`) weekly.

## Deployment status

_Pending: requires Vercel + Cloudflare account credentials (not available in
the build environment). The code, config, local tests and verification
script are ready; this section will be updated with the public URLs after
the deploy._
