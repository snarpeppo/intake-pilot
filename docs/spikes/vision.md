# Vision spike — document images on OpenCode Go (M2, timebox 2 h)

**Question.** Can the model read the document image directly (no OCR), and is
a vision arm worth it for v0.1 compared with the OCR-text pipeline?

**Setup (2026-12-29).**

- Model: `deepseek-v4.1-flash` (the same model as the pipeline; OpenCode Go
  `/v1/models` lists `image/png` as a supported input modality, so no separate
  vision alias is needed today).
- Documents: 5 plain `eval` docs, 2 `scan` + 3 `noisy` (no injection, no
  illegible fixture): `eval-inv-005`, `eval-inv-006`, `eval-inv-004`,
  `eval-inv-007`, `eval-inv-010`.
- Vision arm: `prompts/extract.v1.md` unchanged, `<document>` replaced by
  "the page is attached as an image"; the PNG is sent as an `image_url`
  data URL (`data:image/png;base64,…`); `temperature=0`, `max_tokens=1200`,
  same deterministic validators, at most 1 repair call, same session header.
- OCR arm: the normal pipeline (`data/ocr` text + extract.v1, 1 repair max)
  on the same 5 docs; extraction results and token costs come from the M2
  run (the spike hit the response cache, so the OCR-arm latency column shows
  the original live traces).
- Script: `scripts/spike_vision.py` (raw results in
  `data/spike_vision_results.json`, gitignored).
- Field comparison in this spike is **strict string equality** on the
  canonical contract values (no eval normalization), so the absolute counts
  are not the eval numbers.

**Results.**

| Doc | Tier | OCR verdict | Vision verdict | Critical ok (OCR / vision) | Scalar fields (strict, OCR / vision) | Line items exact (OCR / vision) | Tokens (OCR / vision) | Allowance (OCR / vision) | Live latency ms (OCR / vision) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| eval-inv-005 | scan | auto_approved | auto_approved | 5/5 · 5/5 | 11/12 · 11/12 | no · yes | 1972 / 2957 | 0.00033354 / 0.00038992 | 2880 / 4629 |
| eval-inv-006 | scan | auto_approved | auto_approved | 5/5 · 5/5 | 11/12 · 11/12 | no · yes | 2287 / 2897 | 0.00033880 / 0.00036832 | 10025 / 8497 |
| eval-inv-004 | noisy | auto_approved | auto_approved | 5/5 · 5/5 | 11/12 · 11/12 | no · yes | 2203 / 3194 | 0.00030289 / 0.00047524 | 9668 / 17187 |
| eval-inv-007 | noisy | auto_approved | auto_approved | 5/5 · 5/5 | 11/12 · 11/12 | no · no | 2254 / 6753 | 0.00032179 / 0.00089491 | 4052 / 13798 |
| eval-inv-010 | noisy | auto_approved | auto_approved | 5/5 · 5/5 | 11/12 · 11/12 | yes · yes | 1654 / 2748 | 0.00022932 / 0.00040500 | 2122 / 4720 |
| **Total / median** | | **5/5** | **5/5** | **25/25 · 25/25** | **55/60 · 55/60** | **1/5 · 4/5** | **10,370 / 18,549** | **0.00152634 / 0.00253339** | **4052 / 8497** (median) |

The single mismatching scalar per doc is identical in both arms (a strict
string-format difference, not a wrong value). Vision needed one repair in
`eval-inv-007`; OCR needed none on these 5.

**Observations.**

- Image input works out of the box with `deepseek-v4.1-flash`; no error and
  no fallback model needed.
- Accuracy on critical and scalar fields is identical on this small sample.
  Vision was better on exact line items (4/5 vs 1/5): on rotated `noisy`
  pages Tesseract's reading order can swap labels/values and misread symbols
  (`Ø` → `@`), while the image preserves layout.
- Vision costs ~1.8× the tokens and ~1.66× the allowance (the PNG itself is
  billed as input), with roughly 2× the median latency (8.5 s vs 4.1 s live).

**Decision (M2): closed — OCR-only for v0.1, no vision arm.**

- The pipeline contract, trace and eval harness stay single-path (OCR text
  → LLM → validators → review); the validator verdict is the differentiator,
  not the input modality.
- On 5 documents vision shows no gain on critical or scalar fields and costs
  ~1.8× tokens / ~2× latency. The line-item gap is real but small-sample;
  proving it on all 40 eval docs (including noisy reading-order failures) is
  a candidate for a post-v0.1 spike, not v0.1 scope.
- Revisit after v0.1: if noisy-tier line-item recall dominates the error
  budget in the M3 eval, rerun this spike on the full eval split.

**Reproduce.**

```bash
OPENCODE_API_KEY=… uv run python scripts/spike_vision.py
```
