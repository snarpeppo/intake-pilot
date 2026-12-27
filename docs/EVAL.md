# EVAL — Evaluation harness

> **Status: skeleton (M0).** Completed in M3 (with results) and M6 (held-out,
> correction study). The binding contract is in [`SPEC.md`](SPEC.md) §6.

## Planned content

- **M1:** OCR baseline table (`docs/spikes/ocr-baseline.md`): CER per tier for
  `text`, `scan`, `noisy`; chosen preprocessing and Tesseract parameters.
- **M3:**
  - Eval harness (`evals/checks.py`, `baseline.py`, `gates.py`, `run.py`):
    metrics, slices `doc_type × tier`, gates, offline replay.
  - `uv run intake eval --with-baseline` → `evals/results/latest.json`
    (committed, with metadata).
  - `uv run intake eval --offline` replays checks/metrics/gates from the
    saved report with zero network and exits 0/1.
  - Gate thresholds frozen before the held-out run.
  - Held-out set generated with seed 2027 into `../intake-pilot-heldout/`
    (outside the repo); its sha256 recorded below and never opened until M6.
- **M6:**
  - Held-out run: **one-shot, run once on YYYY-MM-DD** → result summary
    (`evals/results/heldout.summary.json`).
  - Correction study on 20 `tune` scan/noisy documents (n=20, 1 reviewer,
    self-reported): edited fields / total fields, documents with edits, time
    per document.
  - Final numbers in the README must equal the committed reports.

## Held-out seal

- Generation seed: `2027`
- Location: `../intake-pilot-heldout/golden.heldout.jsonl`
- sha256: _(to be filled in M3)_
- Opened: _(not yet; M6)_
