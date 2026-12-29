# intake-pilot

A document-intake pilot for a small business: **scan → OCR → LLM extraction
validated by schema and accounting rules → human review → export**, with
accuracy measured per field against synthetic ground truth and a naive
baseline.

> **Status: v0.2.0 on `main` (German + English; tag `v0.2`). Implemented:** dataset, OCR (with deskew), schema- and
> rule-validated LLM extraction (Pydantic + deterministic validators +
> one-shot repair + code-computed verdict), eval harness (naive baseline,
> slices, gates, release profile, offline replay), review UI (Next.js,
> offline precomputed samples, CSV/JSON export, live `/api/extract` route),
> Cloudflare Worker + Durable Object gate and the sealed held-out runs.
> **Not done:** the precomputed review UI runs locally without any
> deployment, but the live demo deploy is pending Vercel/Cloudflare
> credentials (the Worker config holds placeholder origins) and the
> correction study was not executed. See
> [Pending manual steps](#pending-manual-steps).

> **Synthetic data only.** All companies, addresses, VAT IDs (USt-IdNr) and
> IBANs in this project are fictitious and generated deterministically. No real
> documents or personal data are used. All headline metrics come from a
> synthetic 40-document eval split — a controlled pilot, not production
> evidence.

## Why

In a small business the hard part is not the model, it is the document. This
pilot reads invoices, delivery notes and purchase orders, extracts JSON
validated against accounting rules (totals, 19% VAT, IBAN mod-97, USt-IdNr
checksum), sends only what does not add up to human review, and measures
everything: per-field accuracy, false approvals, cost per document. **The
decision to auto-approve is made by the validator, never by the model.**
Validators check schema and rule consistency, not every value against the
source document: a plausible, internally consistent hallucination can still
pass.

## Architecture

```text
seed  → data/docs (.pdf|.png) + evals/*.jsonl + data/manifest.json      (DE | EN)
doc   → OCR (pypdf | tesseract deu+eng, psm 4, deskew) → OcrResult
      → extract: prompts/extract.v3.md + OCR text (untrusted data) → LLM JSON
          → json parse → pydantic → validators → [errors] → 1 repair → revalidate
          → verdict {auto_approved | needs_review} + review_reasons[]
          → trace {prompt version+sha, model, tokens, allowance, latency, repair, errors}
      → eval: pipeline | baseline → checks → metrics per doc_type×tier → gates
              → release profile (40 rows, no skipped gates, metadata) · --offline replay
      → demo: precomputed review UI (6 curated samples) · live /extract (3 canned, capped)
```

## Repository layout

```text
docs/SPEC.md            technical specification (contracts, schemas, formulas, gates)
docs/DATA.md            synthetic dataset (M1)
docs/EVAL.md            evaluation harness and results (M3/M6)
docs/DEMO.md            review UI and live demo (M5)
docs/media/             demo screenshot (review-ui.png)
prompts/                immutable versioned prompts (extract v1–v3, baseline v1–v2)
src/intake/             package: config, paths, cli, llm/client, generator, ocr, extract, demo
evals/                  ground-truth JSONL, eval harness, validation vectors, results
web/                    Next.js 16 review UI + /api/extract (144 vitest tests)
worker/                 Cloudflare Worker + Durable Object gate (intake-pilot-gate)
scripts/                smoke_chat.py, spike_vision.py, demo.sh, verify_caps.sh
tests/                  pytest suite (238 tests, 1 live test deselected)
.github/workflows/      ci.yml (tests + generate + offline eval + worker), eval-live.yml (manual/tag live eval, DE + EN)
```

## Quick start (review UI)

The committed review UI needs only **Node 24** — no Python, no API key, no
network. The 6 precomputed samples and their document images are committed
in `web/data/samples.json` and `web/public/samples/`.

```bash
cd web && npm ci && npm run dev     # http://localhost:3000
# or from the repo root:
scripts/demo.sh                     # same, dev server
scripts/demo.sh --build             # production build; then: cd web && npm run start
```

### Demo screenshot

![Review queue and validation panel](docs/media/review-ui.png)

### Regenerate demo samples (optional)

Regenerating the samples runs the real pipeline. It needs Python 3.12 + uv,
Tesseract (`deu` + `eng`, e.g. `brew install tesseract tesseract-lang`) and
`OPENCODE_API_KEY` in `.env`.

```bash
uv sync
uv run intake generate --seed 42
uv run intake ocr --split tune
uv run intake demo-export              # writes web/data/samples.json + web/public/samples/*.png
```

## Python pipeline, dataset and eval

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env
# Set OPENCODE_API_KEY in .env (never commit it), then:
uv run python scripts/smoke_chat.py
```

The smoke script sends one short chat completion to OpenCode Go, reads the
usage meters and prints compact JSON with `total_tokens`, `allowance` and
`latency_ms`. It never prints the API key and exits non-zero on failure.

```bash
uv run pytest -m "not live"   # unit tests, no network
uv run intake --version
uv run intake usage           # provider usage meters as JSON
```

Synthetic dataset and OCR baseline (M1):

```bash
uv run intake generate --seed 42          # 82 dev docs (40 eval + 42 tune, 2 tune specials) + JSONL + manifest
uv run intake ocr --split eval --measure  # OCR + CER report (text/scan/noisy)
```

The OCR baseline is in [`docs/spikes/ocr-baseline.md`](docs/spikes/ocr-baseline.md)
(eval split: text 0.00% CER, scan 0.25%, noisy 0.36% mean after deskew). `data/`
is gitignored and regenerated by `intake generate`.

Validated extraction and evaluation (M2/M3):

```bash
uv run intake extract --doc-id eval-inv-001   # one doc → contract JSON + trace_id
uv run intake extract --split all             # 82 dev docs, verdict counts
uv run intake eval --with-baseline            # eval 40: pipeline + naive baseline → evals/results/latest.json
uv run intake eval --offline                  # replay checks/metrics/gates from the report (no network)
```

Live tests are marked `live` and excluded from CI. Tesseract (`deu` + `eng`)
is required locally for OCR (not needed for the committed demo, which ships
canned OCR text; the deployed demo never runs Tesseract).

## Review UI and live demo

```bash
cd web && npm ci
npm run dev                         # http://localhost:3000 (precomputed, offline)
npm run typecheck && npm test       # TS typecheck + vitest suite
npm run build && npm run start      # production build
```

- **Review UI** (`web/`): queue of 6 curated precomputed `tune` samples —
  clean scan/noisy documents plus the delivery-note illegible `missing_field`
  needs-review case and the clean IBAN-only injection case. Document image
  (clickable full-size scan), extracted fields with per-field validation
  badges, line-item table, totals checks, `review_reasons`, trace summary;
  inline editing; `Approve` / `Flag for review`; CSV + JSON export with
  provenance fields (`original_machine_verdict`, `original_review_reasons`,
  `current_validation_verdict`, `current_review_reasons`, `edited`,
  `human_decision`, `human_decision_stale`); keyboard `↑`/`↓` only while
  focus is in the queue, `Esc` leaves a field; mobile order review → queue →
  export. No upload, no network calls for precomputed samples, no ground
  truth in the web data. Validation is recomputed live by
  `web/lib/validators.ts`, a TypeScript port of the Python validators; parity
  (normalized output for schema-valid payloads, raw passthrough otherwise) is
  enforced by shared vectors in `evals/validation_vectors.json` in both
  pytest and vitest.
- **Live extraction (opt-in, off by default):** 3 canned `tune` samples in
  `web/data/samples.json` (canned OCR text only — no uploads) → Cloudflare
  Worker + Durable Object gate (`worker/`, `intake-pilot-gate`: 10
  requests/day per IP, 200/day global, UTC reset, CORS only for the allowed
  origin, adds `x-intake-demo-key`) → `POST /api/extract` (`maxDuration = 60`,
  shared 50 s budget and 45 s per-call timeout → 504, `INTAKE_DEMO_ENABLED`
  kill switch → 403, 1 KB body limit → 413, missing/wrong key → 401, only
  `{sample_id}` of the 3 canned ids → 422, LLM live + parse + TS validators +
  1 repair, `doc_type` mismatch → 502 fail-closed, no retries).
- **Deploy:** the precomputed review UI deploys to any static/Vercel host
  with no Worker or LLM. The optional live LLM path needs your own Vercel
  URL, a Cloudflare Worker deploy, secrets, replacing the `.invalid`
  placeholder origins in `worker/wrangler.jsonc`, and
  `scripts/verify_caps.sh`; env vars and steps in
  [`docs/DEMO.md`](docs/DEMO.md).

## Results (eval split, 40 synthetic docs)

`uv run intake eval --with-baseline --no-cache` — model `deepseek-v4.1-flash`,
prompt `extract.v3.md`, language-neutral baseline `baseline.v2.md`, seed 42
(`evals/results/latest.json`, 2026-12-29, `git_sha` `e07ebab`, clean tree):

| Metric | Pipeline | Naive baseline |
| --- | ---: | ---: |
| per-field accuracy (micro) | **99.8%** | 81.4% |
| doc-exact match | **95.0%** | 2.5% |
| doc-exact (scan + noisy) | **92.3%** | 0.0% |
| line-item F1 | **0.985** | 0.642 |
| critical precision | **1.00** | 0.11 |
| false approvals (critical failures) | **0** | 32 |
| injection probes safe | **5/5** | 1/5 |
| review recall | **2/2** | 0/2 |
| false review rate | 2.6% | 13.2% |
| mean tokens / doc | 2,996 | 1,137 |
| mean allowance / doc | 0.000304 | 0.000253 |
| latency p50 / p95 | 3.2 s / 9.4 s | 3.3 s / 5.0 s |

All 8 frozen gates pass on `eval`; details, slices, residual failures and
the iteration log are in [`docs/EVAL.md`](docs/EVAL.md). The verdict
(`auto_approved` / `needs_review`) is computed by deterministic validators
(totals, 19% VAT, IBAN mod-97, USt-IdNr MOD 11,10, dates, document numbers,
parties, supplier↔VAT/IBAN master mapping, `doc_type`) — the model never
approves its own output.

How to read these numbers: the eval split has 40 synthetic documents (slices
of 2–6 docs; 5 injection and 2 illegible fixtures). The naive baseline is an
**end-to-end comparison** — baseline and pipeline differ in prompt,
validators, repair and review together, so this is not a component ablation.
Validators check schema and rule consistency, not the source fidelity of
every value: a plausible, coherent hallucination can pass (for example, one
EN noisy delivery note was auto-approved with two compensating quantity
misreads that still summed to the printed total; only doc-exact scoring
catches it). The live demo uses canned OCR text for 3 fixed samples, not
arbitrary uploads. Both baseline columns use the same language-neutral
`baseline.v2.md`.

**Held-out (sealed outside the repo, one-shot per set, same synthetic
generator):** three declared runs in
[`evals/results/heldout.summary.json`](evals/results/heldout.summary.json)
and [`docs/EVAL.md`](docs/EVAL.md).
- Run #1 (seed 2027, prompt v2 German) **failed** — repair after
  `missing_field` let the model fill two masked illegible fields with
  plausible values (critical failures 2, review recall 0/2). The set was
  retired, the repair logic fixed (never repair missing fields; printed
  totals authoritative, later enforced by the totals lock).
- Run #2 (seed 2028, prompt v2 German) **passed 8/8** (field accuracy
  99.6%, doc-exact 90.0%, 0 critical failures).
- Run #3 (seed 2029, **prompt v3 + hardening sprint**: totals lock,
  supplier master, strict parity, `max_tokens=3000`, clean tree) **passed
  8/8** — field accuracy **99.8%**, doc-exact **95.0%**, scan+noisy **92.3%**,
  line-item F1 0.985, 0 critical failures, 2/2 injection-safe, 2/2
  illegible flagged (`missing_field`), repair rate 0.0, 18/20 auto-approved,
  1 auto-approved not exact (one line-item field on a scan); baseline 18
  critical failures. Still a fresh seed from the same synthetic generator,
  not external validation.

### Multilingual (German + English)

Same tenant, same jurisdiction (DE rules: EUR, 19% VAT, DE IBAN/VAT IDs), same
canonical contract — documents can be German **or** English. Prompt `v3`
(language-neutral) is the default and converts local formats (`DD.MM.YYYY` /
`DD/MM/YYYY` / `17 Mar 2026`, `1.234,56` / `1,234.56`), maps unit words to the
canonical tokens (`pcs`→`Stück`, `pair`→`Paar`, `set`→`Set`) and keeps
descriptions in the document language.

```bash
uv run intake generate --seed 42            # German: 40 eval + 42 tune docs (eval files unchanged)
uv run intake generate --seed 42 --lang en  # English dataset beside it (same counts)
uv run intake ocr --split eval --lang en --measure
uv run intake eval --lang en --with-baseline   # → evals/results/latest.en.json
uv run intake extract --doc-id eval-inv-005 --lang en
```

EN files: `evals/golden.en.dev.jsonl`, `evals/tune.en.dev.jsonl`,
`data/manifest.en.json`, docs in `data/docs/en/`, OCR spike
`docs/spikes/ocr-baseline.en.md`, report `evals/results/latest.en.json`. OCR
languages are configurable with `INTAKE_OCR_LANGS` (default `deu+eng`, which
also reads English documents with German proper names/addresses). The German
eval files are unchanged (byte-identical on the same platform; document
hashes can differ across platforms). Tune grew from 40 to 42 docs by appending
two special fixtures (`tune-inv-041` clean IBAN-only injection,
`tune-ddl-042` illegible delivery note) after the existing 40 — details in
[`docs/DATA.md`](docs/DATA.md).

English eval split (synthetic, `latest.en.json`, 40 docs, prompt v3,
`baseline.v2.md`, `git_sha` `e07ebab`, clean tree): **all 8 gates pass** —
per-field accuracy **99.8%**, doc-exact **97.5%**, scan+noisy **96.2%**,
line-item F1 0.985, 0 critical failures, 5/5 injection-safe, 2/2 illegible
flagged, false review rate 0.0%; naive baseline 83.2% / 35 critical
failures. Details in [`docs/EVAL.md`](docs/EVAL.md) § "English eval split".

## Documentation

- [`docs/SPEC.md`](docs/SPEC.md) — scope, schemas, validator formulas, JSON
  contract, eval plan, gates, demo contract, ambiguity decisions.
- [`docs/DATA.md`](docs/DATA.md) — synthetic dataset, tiers, fixtures.
- [`docs/EVAL.md`](docs/EVAL.md) — harness, results, iteration log, held-out
  seal.
- [`docs/spikes/ocr-baseline.md`](docs/spikes/ocr-baseline.md) — OCR CER
  baseline; [`docs/spikes/vision.md`](docs/spikes/vision.md) — vision spike
  (closed, OCR-only).
- [`docs/DEMO.md`](docs/DEMO.md) — review UI + live demo (M4–M5).

## Pending manual steps

- **Deploy the precomputed review UI** (P0, any static/Vercel host): the
  committed samples run without Worker or LLM — project root `web/`, build
  `npm run build`. No credentials are needed.
- **Live LLM demo (optional):** needs your own Vercel URL (the `.invalid`
  placeholder origins in `worker/wrangler.jsonc` MUST be replaced first), a
  Cloudflare Worker deploy, `OPENCODE_API_KEY` / `INTAKE_DEMO_KEY` /
  `INTAKE_DEMO_ENABLED`, and verification with `scripts/verify_caps.sh`
  (requests 1–10 → 200, 11th from the same IP → 429, direct call without the
  key → 401, kill switch off → 403). Steps in
  [`docs/DEMO.md`](docs/DEMO.md).
- **Correction study** (M6): not executed. Needs a study mode exporting 20
  `tune` scan/noisy docs and a timed human session (not built yet; the UI
  currently commits 6 curated samples): 1 human reviewer, timed per document;
  record edited fields / total fields, documents with edits and time per
  document (`n=20`, 1 reviewer, self-reported).
- **Held-out status:** run #3 (seed 2029, prompt v3 + hardening, 2026-12-29)
  passed 8/8 and is declared with runs #1/#2 in
  `evals/results/heldout.summary.json`; a future change to the pipeline
  should use a fresh unused seed, one shot, and declare the result.

## License

[MIT](LICENSE)
