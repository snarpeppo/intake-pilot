# intake-pilot

A document-intake pilot for a small business: **scan → OCR → LLM extraction
validated by schema and accounting rules → human review → export**, with
accuracy measured per field against synthetic ground truth and a naive
baseline.

> **Status: M0 — scaffold.** The specification is in place, the LLM client and
> smoke test are working, and the CI runs unit tests. Dataset generation, OCR,
> extraction pipeline, eval harness, review UI and live demo follow in
> M1–M6.

> **Synthetic data only.** All companies, addresses, VAT IDs (USt-IdNr) and
> IBANs in this project are fictitious and generated deterministically. No real
> documents or personal data are used.

## Why

In a small business the hard part is not the model, it is the document. This
pilot reads invoices, delivery notes and purchase orders, extracts JSON
validated against accounting rules (totals, 19% VAT, IBAN mod-97, USt-IdNr
checksum), sends only what does not add up to human review, and measures
everything: per-field accuracy, false approvals, cost per document. **The
decision to auto-approve is made by the validator, never by the model.**

## Architecture (target)

```text
seed → data/docs (.pdf|.png) + evals/*.jsonl + data/manifest.json
doc  → OCR (pypdf | tesseract deu+eng, psm 4) → OcrResult
     → extract: prompts/extract.vN.md + OCR text (untrusted data) → LLM JSON
         → json parse → pydantic → validators → [errors] → 1 repair → revalidate
         → verdict {auto_approved | needs_review} + review_reasons[]
         → trace {prompt version+sha, model, tokens, allowance, latency, repair, errors}
     → eval: pipeline | baseline → checks → metrics per doc_type×tier → gates
     → demo: precomputed review UI (6 samples) · live /extract (3 samples, capped)
```

## Repository layout (target)

```text
docs/SPEC.md            technical specification (contracts, schemas, formulas, gates)
docs/DATA.md            synthetic dataset (M1)
docs/EVAL.md            evaluation harness and results (M3/M6)
docs/DEMO.md            review UI and live demo (M5)
prompts/                immutable versioned prompts
src/intake/             package: config, paths, cli, llm/client, generator, ocr, extract, demo
evals/                  ground-truth JSONL, eval harness, results
web/                    Next.js review UI + /api/extract (M4)
scripts/                smoke_chat.py, demo.sh
tests/                  pytest suite
.github/workflows/      ci.yml (tests), eval-live.yml (manual live eval, M3)
```

## Getting started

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

Live tests are marked `live` and excluded from CI. Tesseract (`deu` + `eng`)
is required locally from M1 (`brew install tesseract tesseract-lang`); it is
installed in CI and never used in production.

## Documentation

- [`docs/SPEC.md`](docs/SPEC.md) — scope, schemas, validator formulas, JSON
  contract, eval plan, provisional gates, demo contract, ambiguity decisions.
- [`docs/DATA.md`](docs/DATA.md), [`docs/EVAL.md`](docs/EVAL.md),
  [`docs/DEMO.md`](docs/DEMO.md) — skeletons completed in later milestones.

## License

[MIT](LICENSE)
