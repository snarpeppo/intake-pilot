# DATA — Synthetic dataset

> **Status: skeleton (M0).** Completed in M1 when the generator and OCR
> baseline are in place. The binding contract is in [`SPEC.md`](SPEC.md) §2.

All documents, companies, people, addresses, VAT IDs and IBANs are synthetic
and generated deterministically. Nothing here corresponds to a real business
or bank account. No real documents are used in v0.1.

## Planned content (M1)

- Actors: `Muster Sanitärtechnik GmbH`, the 6 suppliers, synthetic BLZ
  `99999999`, ~50 article descriptions.
- 3 document types (`invoice`, `delivery_note`, `purchase_order`) × 3 tiers
  (`text`, `scan`, `noisy`); one A4 page per document.
- Splits: `eval` 40 (seed 42), `tune` 40 (seed 42), `heldout` 20 (seed 2027,
  outside the repo).
- Generator: `uv run intake generate --seed 42` → `data/docs/`,
  `data/manifest.json`, `evals/golden.dev.jsonl`, `evals/tune.dev.jsonl`.
- Reproducibility: double run produces identical sha256 for every file
  (or the documented decoded-content fallback).
- `data/` is gitignored and regenerated; the ground-truth JSONL files are
  committed.
- Tier parameters for `noisy` (rotation angle range, noise, contrast),
  frozen after the M1 OCR measurement.
- Special fixtures: injection (5 eval, 2 held-out), illegible (2 eval,
  2 held-out).
