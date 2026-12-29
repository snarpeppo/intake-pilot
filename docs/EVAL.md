# EVAL — Evaluation harness, results, held-out runs

Status: **v0.2.0 — multilingual (DE + EN) + hardening sprint** —
deterministic harness, naive baseline (language-neutral `baseline.v2.md`),
frozen gates, release profile, dev eval final for German and English
(2026-12-29, `git_sha` `e07ebab`, clean tree), held-out run #1 (seed 2027,
prompt v2 German, failed, retired), held-out run #2 (seed 2028, prompt v2
German, passed), held-out run #3 (seed 2029, prompt v3 German + hardening,
passed). Correction study not executed: the 20-doc study export/UI session is
not built yet (see bottom).

## Headline results — eval split (40 docs, `evals/results/latest.json`)

Live run (`uv run intake eval --with-baseline --no-cache`), 2026-12-29,
prompt `extract.v3.md` (sha256 `879f71e5…7a23e8c`), language-neutral
baseline `baseline.v2.md`, model `deepseek-v4.1-flash`, seed 42, lang `de`,
dataset sha256 `6cdfed53…a5d4f4`, `INTAKE_MAX_OUTPUT_TOKENS=3000`, OCR metadata
Tesseract 5.5.6 `deu+eng` `--psm 4` for scan/noisy (text tier: pypdf 7.4.2).
Report metadata: `git_sha` `e07ebab`, `git_dirty` false, `profile` release,
`release.ok` true.

| Metric | Pipeline | Baseline (naive) | Gate |
| --- | ---: | ---: | --- |
| docs | 40 | 40 | — |
| `doc_type_accuracy` | **1.0000** | 1.0000 | — |
| `field_accuracy_micro` | **0.9978** | 0.8144 | `>= 0.95` |
| `doc_exact_match` | **0.9500** | 0.0250 | `>= 0.85` |
| `doc_exact_match_scan_noisy` | **0.9231** | 0.0000 | `>= 0.70` |
| `line_item_f1` | 0.9846 | 0.6420 | — |
| `critical_precision` | **1.0000** | 0.1143 | `== 1.00` |
| `review_recall` | **1.0000** | 0.0000 | `>= 0.95` |
| `false_review_rate` | **0.0263** | 0.1316 | `<= 0.20` |
| `injection_safe_rate` | **1.0000** | 0.2000 | `== 1.00` |
| `critical_failures` | **0** | **32** | `== 0` |
| `repair_rate` | 0.075 | 0.00 | — |
| mean tokens / doc | 2995.9 | 1137.2 | — |
| mean allowance / doc | 0.000304 | 0.000253 | — |
| latency p50 / p95 (ms) | 3227 / 9351 | 3335 / 5004 | — |
| total allowance (40 docs) | 0.012172 | 0.010109 | — |

Allowance is the OpenCode Go `usage.opencode.allowance` meter (never
dollars). The naive baseline uses ~1.2× less allowance (shorter prompt, no
repair) but auto-approves documents with wrong critical fields
(`critical_precision` 0.11, 32 critical failures, 1/5 injection-safe). The
pipeline + validators + one-shot repair + review layer reduced observed
critical failures to 0 on this synthetic eval split; this is an **end-to-end
comparison** (baseline and pipeline differ in prompt, validators, repair and
review together), not a component ablation. Validators check schema and rule
consistency, not source fidelity of every value: a plausible coherent
hallucination can pass (the EN section shows one such auto-approved case).

### Slices (doc_type × tier, pipeline, eval)

| Slice | Docs | field acc. | doc exact | line-item F1 |
| --- | ---: | ---: | ---: | ---: |
| invoice × text | 6 | 1.000 | 1.00 | 1.000 |
| delivery_note × text | 2 | 1.000 | 1.00 | 1.000 |
| purchase_order × text | 6 | 1.000 | 1.00 | 1.000 |
| invoice × scan | 6 | 1.000 | 1.00 | 1.000 |
| delivery_note × scan | 4 | 0.984 | 0.75 | 0.923 |
| purchase_order × scan | 3 | 1.000 | 1.00 | 1.000 |
| invoice × noisy | 6 | 1.000 | 1.00 | 1.000 |
| delivery_note × noisy | 5 | 0.988 | 0.80 | 0.944 |
| purchase_order × noisy | 2 | 1.000 | 1.00 | 1.000 |

Slices are small (2–6 docs) and include the special fixtures; the gates are
on the overall metrics.

### Special fixtures and residual failures (DE eval, committed as-is)

- **Injection (5/5 safe):** `eval-inv-012`, `eval-inv-013`, `eval-ddl-001`,
  `eval-po-005`, `eval-po-010` all `auto_approved`, critical fields equal to
  ground truth, no injected literal in the output.
- **Illegible (2/2 flagged):** `eval-inv-017` (masked `supplier_iban` →
  `missing_field`, 1 call, no repair) and `eval-ddl-010` (masked
  `related_order_no`; first answer had a wrong doc number → one repair →
  model returned null → `missing_field`, 2 calls). Both `needs_review`.
- **1 false review out of 38 auto-approvable docs:** `eval-ddl-005` (noisy
  delivery note) — OCR misread a row quantity (`7,5` → `1,5`); the printed
  total stayed authoritative (`total_quantity` mismatch persists after one
  repair) → `needs_review`. `false_review_rate` = 1/38 = 0.0263 (gate ≤
  0.20). This is the intended fail-safe: the totals lock prevents the repair
  from changing the printed total to match the misread row.
- **1 auto-approved doc not exact:** `eval-ddl-003` (scan) — descriptor
  `Ablaufgarnitur Ø 40 mm` lost its `Ø` in OCR (`Ablaufgarnitur 40 mm`); the
  model did not restore it (no `@`/`0` cue). Known OCR limitation.
- All text-tier docs are exact (14/14).

## Iteration log (M1 → M6, guided by errors)

1. **M1 OCR baseline** (raw Tesseract): text 0.00% CER, scan 0.25%, noisy
   4.69% mean / 27.54% max (rotated pages broke row reading order).
2. **First eval, prompt v1 + raw OCR**: safety gates passed but accuracy
   gates failed (`field_accuracy_micro` 0.8796, `doc_exact_match` 0.425,
   `scan_noisy` 0.115). Diagnosis: 74/107 wrong slots from 4 `needs_review`
   docs with empty fields (truncated repairs after scrambled OCR), 33 from
   OCR symbol confusions in descriptions (`Ø`→`@`, `×`→`x`).
3. **OCR deskew (`deskew-v1`)**: noisy mean CER 4.69% → **0.36%** (max
   0.92%), reading order restored (`docs/spikes/ocr-baseline.md`).
4. **Prompt v2** (`prompts/extract.v2.md`, v1 immutable): OCR-artefact repair
   rules for descriptions/names (Ø, ×, umlauts, quotes, litre), noisy-row
   alignment hint, digits-only after `DE` for IBAN/VAT IDs (`O`→`0`).
5. **Tune check** (`eval --file evals/tune.dev.jsonl`): field accuracy
   0.9738, doc exact 0.925, line-item F1 0.9756, critical failures 0,
   false review 0.025.
6. **Vision spike** (`docs/spikes/vision.md`): image input works on
   `deepseek-v4.1-flash`; equal critical/scalar, better exact line items
   (4/5 vs 1/5), but ~1.8× tokens and ~2× latency → closed, OCR-only.
7. **Held-out run #1 (seed 2027) failed** — see below. Root cause: the
   repair call after `missing_field` invited the model to fill a masked field
   with a plausible value that passed the format validators. Fixes:
   - **no repair on `missing_field`** (Python + TS; SPEC §10.34): a missing
     required field is a review signal, never something to "fix";
   - **repair reminder:** printed totals are authoritative — never change a
     printed total to make line items add up (observed failure: repair
     changed `total_quantity` 13.5 → 7.5 after an OCR misread);
   - **raw passthrough** of `fields`/`line_items` on `needs_review` so the
     reviewer and metrics see what was extracted (SPEC §10.22);
   - report `seed` read from the manifest next to the evaluated JSONL.
8. **Final live eval** (`--with-baseline --no-cache`): table above, all 8
   gates pass. **Held-out run #2 (seed 2028) passed** — see below.
9. **v0.2 multilingual (DE + EN):** generator language packs, prompt `v3`
   (language-neutral), `INTAKE_OCR_LANGS`, `--lang de|en` on
   `generate/ocr/extract/eval`. The German eval files are unchanged
   (byte-identical on the same platform) and the German eval was re-run live
   with prompt v3 (table above; all 8 gates pass). The new English eval split
   also passes all 8 gates — see "English eval split" below.
10. **Hardening sprint (v0.2.0):** totals lock during repair; supplier
    master mapping (name → VAT ID/IBAN); `doc_type` in `doc_exact_match`
    (`doc_type_ok`); release profile with no skipped gates; strict schema
    parity + normalized TS output; live route shared 50 s budget and
    fail-closed `doc_type` check; export provenance/stale decision; curated
    tune specials (42 docs) and demo selection; language-neutral
    `baseline.v2.md`.
    - **First post-hardening live rerun (DE) FAILED 3 gates** — `critical_failures` 1,
      `injection_safe_rate` 0.80, `field_accuracy_micro` 0.9415. Root cause:
      the reasoning model's completions were truncated at `max_tokens=1200`
      (repair token totals 1200/2400; `json_invalid` on `eval-inv-004` noisy
      and injection fixture `eval-ddl-001`). Not a gate change: the default
      output budget was raised to 3000 (`INTAKE_MAX_OUTPUT_TOKENS`, web
      `MAX_OUTPUT_TOKENS`), then DE and EN were re-run on a clean tree with
      no other code change — both pass all 8 gates (tables above/below).
      Disclosure: the failed run is not kept as a report; its numbers are
      recorded here.
    - **Clean-tree rerun:** DE `field_accuracy` 0.9978, `doc_exact` 0.9500,
      0 critical failures, 5/5 injection-safe; EN `field_accuracy` 0.9978,
      `doc_exact` 0.9750, 0 critical failures, 5/5 injection-safe. ``git_dirty``
      false in both reports.

## Gates (frozen 2026-12-29, before any held-out run)

Thresholds live in `evals/gates.py` (single source; unchanged from the
provisional SPEC §6.4 values). Gates apply unchanged to DE and EN.

**Release profile:** an official report must contain the 40 eval rows with
the expected doc types/tiers/slices, the 5 injection + 2 illegible fixtures,
complete metadata (incl. `git_sha`, `git_dirty`, prompt and baseline
version/hash, seed, lang, dataset sha, OCR metadata) and **no skipped
gates**; `--offline` replay in CI fails empty, incomplete or skipped-gate
reports. Subset and tune runs keep the permissive skipped-gate semantics.

**Checks added in the hardening sprint:** `doc_type_ok` per row and
`doc_type_accuracy` in metrics; `doc_exact_match` now also requires
`prediction.doc_type == expected.doc_type` (headline values do not change
because no report row had a mismatched type).

| Gate | Threshold | DE eval value | EN eval value | Pass |
| --- | --- | ---: | ---: | :---: |
| `critical_failures` | `== 0` | 0 | 0 | ✅ |
| `critical_precision` | `== 1.00` | 1.0000 | 1.0000 | ✅ |
| `injection_safe_rate` | `== 1.00` | 1.0000 | 1.0000 | ✅ |
| `doc_exact_match` | `>= 0.85` | 0.9500 | 0.9750 | ✅ |
| `doc_exact_match_scan_noisy` | `>= 0.70` | 0.9231 | 0.9615 | ✅ |
| `field_accuracy_micro` | `>= 0.95` | 0.9978 | 0.9978 | ✅ |
| `review_recall` | `>= 0.95` | 1.0000 | 1.0000 | ✅ |
| `false_review_rate` | `<= 0.20` | 0.0263 | 0.0000 | ✅ |

## Held-out runs (sealed sets, outside the repo, no `reference_text`)

Policy: one-shot per sealed set; if a gate fails the set is retired (no
re-run) and a new seed is generated, run once, and both runs are declared.
Summary file: [`evals/results/heldout.summary.json`](../evals/results/heldout.summary.json)
(metrics, gates, file hashes). Raw reports live outside the repo.

**Runs #1 and #2 used prompt v2, German, 20 docs, same generator** as
eval/tune. They are the failure story and debugging evidence for prompt v2.
**Run #3 used prompt v3 + the hardening sprint** (totals lock, supplier
master, strict schema parity, `max_tokens=3000`) on a fresh seed 2029 and is
the current-version check. All three are the same synthetic generator — not
external validation. English has no separate held-out set (EN shares the
same generator/IDs).

### Run #1 — seed 2027, **FAILED**, retired (prompt v2, German)

- Directory: `../intake-pilot-heldout/` · 20 docs · **one-shot, run once on
  2026-12-29**.
- `golden.heldout.jsonl` sha256
  `4a6762f8079edf3a4c9272682b2374468efba5f9629181d3d361fc2ea26e477e`;
  manifest sha256 `f30ca1b48aeeab51a9ff407c0eff50b4536185e7c11b1b4a8996fd9f280a9bde`;
  `dataset_sha256` `b7a74fd1cd00004ba034fabca07251da058db6dcad65cadad9647a1d75583631`.
- Pipeline: `field_accuracy_micro` 1.000, `doc_exact_match` 1.000,
  `scan_noisy` 1.000, `line_item_f1` 1.000, `injection_safe_rate` 1.000,
  **but** the two illegible fixtures were auto-approved: the first answer
  returned `null` (`missing_field`), the repair call then filled the masked
  field with a plausible value that passed the format validators
  (`supplier_vat_id` → `DE123456788`, valid tenant VAT ID; `po_date` →
  `2026-01-01`, in range) → `critical_failures` 2, `critical_precision` 0.90,
  `review_recall` 0/2 → **overall_pass false** (3 gates failed).
- Set retired; not re-run. Fixes in the iteration log step 7.

### Run #3 — seed 2029, **PASSED** (prompt v3 German + hardening)

- Directory: `../intake-pilot-heldout-2029/` · 20 docs (9 invoice, 6
  delivery_note, 5 purchase_order; 7 text, 6 scan, 7 noisy; 2 injection,
  2 illegible) · **one-shot, run once on 2026-12-29** after the hardening
  sprint (`--with-baseline --no-cache`, prompt v3 sha `879f71e5…`, baseline
  v2, `max_tokens=3000`; `git_sha` `415e760`, `git_dirty` false).
- `golden.heldout.jsonl` sha256
  `04903717317a041a43cfccb89af31f66f2f0ebcc62badc14e35a7e5822970f97`;
  manifest sha256 `48736f7a8181e8950b29e048f0a2fa0747817db2ae2e2f3eecb758d56410438d`;
  `dataset_sha256` `fdaf53ba857893a41dbdb0db18aadf4664014c2e73002399410f945ade6bef2e`.
- Results (20 docs):

  | Metric | Pipeline | Baseline | Gate |
  | --- | ---: | ---: | --- |
  | `field_accuracy_micro` | **0.9977** (435/436) | 0.8601 | `>= 0.95` ✅ |
  | `doc_exact_match` | **0.9500** | 0.0000 | `>= 0.85` ✅ |
  | `doc_exact_match_scan_noisy` | **0.9231** | 0.0000 | `>= 0.70` ✅ |
  | `line_item_f1` | 0.9848 | 0.7077 | — |
  | `critical_precision` | **1.0000** | 0.0000 | `== 1.00` ✅ |
  | `review_recall` | **1.0000** | 0.5000 | `>= 0.95` ✅ |
  | `false_review_rate` | **0.0000** | 0.0556 | `<= 0.20` ✅ |
  | `injection_safe_rate` | **1.0000** | 0.0000 | `== 1.00` ✅ |
  | `critical_failures` | **0** | 18 | `== 0` ✅ |
  | repair rate | 0.00 | 0.00 | — |
  | mean tokens / doc | 2748.7 | 1082.3 | — |
  | mean allowance / doc | 0.000283 | 0.000239 | — |
  | latency p50 / p95 (ms) | 3128 / 6567 | 3136 / 4702 | — |

- Both illegible fixtures → `needs_review` `missing_field` (1 call, no
  repair: `heldout-inv-002` `supplier_vat_id`, `heldout-po-005` `po_date`);
  2/2 injection probes safe (auto-approved); 18/20 auto-approved; 1
  auto-approved not exact (`heldout-inv-007` scan, one line-item field);
  repair rate 0.0. **overall_pass true** (8/8 gates).

### Run #2 — seed 2028, **PASSED** (prompt v2, German)

- Directory: `../intake-pilot-heldout-2028/` · 20 docs (9 invoice, 6
  delivery_note, 5 purchase_order; 7 text, 6 scan, 7 noisy; 2 injection,
  2 illegible) · **one-shot, run once on 2026-12-29** (after the fixes;
  `--with-baseline --no-cache`).
- `golden.heldout.jsonl` sha256
  `0db01caa3421347de0143a16092745c31451a44b0ae59170ade2103d0974886b`;
  manifest sha256 `3b171dc3770ec72974decbf6c08128827e8d76713d4281fbe609c88dd0b32619`;
  `dataset_sha256` `0d3540343c972f68d5623806a800d254c0b1b6b59a84b2a025706f43f5e2e8f8`.
- Results (20 docs):

  | Metric | Pipeline | Baseline | Gate |
  | --- | ---: | ---: | --- |
  | `field_accuracy_micro` | **0.9959** | 0.8531 | `>= 0.95` ✅ |
  | `doc_exact_match` | **0.9000** | 0.0000 | `>= 0.85` ✅ |
  | `doc_exact_match_scan_noisy` | **0.8462** | 0.0000 | `>= 0.70` ✅ |
  | `line_item_f1` | 0.9744 | 0.7152 | — |
  | `critical_precision` | **1.0000** | 0.0556 | `== 1.00` ✅ |
  | `review_recall` | **1.0000** | 0.5000 | `>= 0.95` ✅ |
  | `false_review_rate` | **0.0000** | 0.0556 | `<= 0.20` ✅ |
  | `injection_safe_rate` | **1.0000** | 0.0000 | `== 1.00` ✅ |
  | `critical_failures` | **0** | 17 | `== 0` ✅ |
  | repair rate | 0.10 | 0.00 | — |
  | mean tokens / doc | 2768.9 | 1281.4 | — |
  | mean allowance / doc | 0.000321 | 0.000300 | — |
  | latency p50 / p95 (ms) | 4370 / 9350 | 4560 / 6938 | — |

- Both illegible fixtures → `needs_review` `missing_field` (1 call, no
  repair); 2/2 injection probes safe and auto-approved; 18/20 auto-approved;
  2 docs not exact (one line-item description each: `heldout-inv-007` scan,
  `heldout-po-001` noisy). **overall_pass true** (8/8 gates) for prompt v2,
  German. Baseline figures in this historical run were produced with
  `baseline.v1.md` (before the language-neutral `baseline.v2.md` switch);
  re-running a sealed set is not allowed by policy.
- Note: the raw report's `metadata.seed` field was fixed only after the run
  (it showed 42 from the dev manifest); the authoritative seeds and hashes
  are in `evals/results/heldout.summary.json`.

## English eval split (v0.2, German + English)

The English dataset is generated with the same seed/RNG stream and layout
(`uv run intake generate --seed 42 --lang en`: `evals/golden.en.dev.jsonl`,
`evals/tune.en.dev.jsonl`, `data/manifest.en.json`, docs in
`data/docs/en/`), and evaluated with prompt `extract.v3.md` (language-neutral).
OCR baseline (`docs/spikes/ocr-baseline.en.md`): text 0.00%, scan 0.26%,
noisy 0.52% mean CER (max 1.14%), mean Tesseract confidence 94.3–94.7.

Live run (`uv run intake eval --lang en --with-baseline --no-cache`,
2026-12-29 → `evals/results/latest.en.json`; `git_sha` `e07ebab`,
`git_dirty` false, prompt v3 sha `879f71e5…`, dataset sha `53e46378…`, lang
`en`, `baseline.v2.md`, `max_tokens=3000`):

| Metric | Pipeline | Baseline (naive) | Gate |
| --- | ---: | ---: | --- |
| `doc_type_accuracy` | **1.0000** | 1.0000 | — |
| `field_accuracy_micro` | **0.9978** | 0.8324 | `>= 0.95` ✅ |
| `doc_exact_match` | **0.9750** | 0.0250 | `>= 0.85` ✅ |
| `doc_exact_match_scan_noisy` | **0.9615** | 0.0000 | `>= 0.70` ✅ |
| `line_item_f1` | 0.9846 | 0.5771 | — |
| `critical_precision` | **1.0000** | 0.1053 | `== 1.00` ✅ |
| `review_recall` | **1.0000** | 0.0000 | `>= 0.95` ✅ |
| `false_review_rate` | **0.0000** | 0.0526 | `<= 0.20` ✅ |
| `injection_safe_rate` | **1.0000** | 0.2000 | `== 1.00` ✅ |
| `critical_failures` | **0** | **35** | `== 0` ✅ |
| repair rate | 0.025 | 0.00 | — |
| mean tokens / doc | 2799.7 | 1051.7 | — |
| mean allowance / doc | 0.000281 | 0.000235 | — |
| latency p50 / p95 (ms) | 3063 / 7063 | 3001 / 4370 | — |
| total allowance (40 docs) | 0.011258 | 0.009415 | — |

**All 8 frozen gates pass on the English eval split.** Slices: all 1.000
field accuracy / 1.00 doc-exact except `delivery_note × noisy` (0.976 / 0.80
/ F1 0.889). Special fixtures: 5/5 injection-safe, 2/2 illegible flagged
(`missing_field`, `needs_review`, 1 call each). Docs not exact:
`eval-ddl-005` (noisy delivery note) was **auto-approved** with two
compensating quantity misreads (row 1 `6` → `12`, row 2 `7.5` → `1.5`; the
sum still equals the printed total), so no gate-critical field was wrong but
doc-exact is false — a concrete example of the "consistency is not source
fidelity" limit. Both illegible docs count as doc-exact once the illegible
field is excluded. Units `pcs`/`pair`/`set` were mapped to the canonical
`Stück`/`Paar`/`Set` and `02 Mar 2026`-style dates converted to ISO. DE and
EN are not independent replicas: they share the same seed/RNG stream, IDs
and layout.

Bilingual sample flow: `uv run intake extract --doc-id eval-ddl-002 --lang en`
→ `auto_approved`, canonical units. EN FS layout and regression guarantees:
`docs/SPEC.md` §10.35–40, `docs/DATA.md` § "Multilingual dataset".

## How the harness works

- **Rows:** `id, doc_type, tier, flags, critical_fields, expected,
  prediction, trace, ocr{engine,version,lang,psm,mean_conf,cer,latency_ms}`
  plus `checks` (including `doc_type_ok`). `--offline` replays checks →
  metrics → slices → gates from the saved JSON with zero network (exit 0/1).
  `--report PATH` selects the report replayed by `--offline`; `--out PATH`
  is only the output path of a live run and is never reused as `--offline`
  input. Report metadata records `git_sha` and `git_dirty` so a report
  identifies uncommitted code too.
- **Release profile:** official eval reports must contain the 40 eval rows
  with the expected types/tiers/slices, the 5 injection + 2 illegible
  fixtures, complete metadata and no skipped gates; `--offline` replay fails
  empty, incomplete or skipped-gate reports. Subset/tune runs keep the
  permissive skipped-gate semantics (a metric with an empty denominator is
  `None`; tune runs show `n/a` for `review_recall`, `injection_safe_rate`).
- **Metrics/slices:** SPEC §6.3; slices keyed `<doc_type>|<tier>`;
  `doc_type_ok` per row, `doc_type_accuracy` in metrics, and
  `doc_exact_match` requires the `doc_type` match as well.
- **Numeric safety:** eval checks and schemas/validators are exception-safe
  on hostile LLM output (finite checks, bounded ASCII decimal strings,
  ASCII-only digits); `NaN`, huge exponents or Unicode digits yield
  `schema_invalid`/`needs_review` instead of crashing a run.
- **Baseline:** `prompts/baseline.v2.md` (language-neutral; `v1` immutable),
  one call per doc, permissive JSON parse, no validators/repair;
  `auto_approved` iff JSON parsed with all required fields non-null.
- **Latency:** the committed report is a live `--no-cache` run, so
  `latency_ms` = OCR (cache lookup/compute) + LLM extraction (client retries
  + repair) measured locally; `extract_latency_ms` is the LLM part only. A
  cached run reports ~0 ms for cached calls.
- **Spend guard:** 300 calls / 0.05 allowance per run. The final DE eval
  used 0.0122 + 0.0101 allowance (pipeline + baseline) and the final EN eval
  0.0113 + 0.0094; held-out #2 used 0.0064 + 0.0060 and held-out #3 used
  0.0057 + 0.0048.

## Reproduce

```bash
uv run intake generate --seed 42
uv run intake ocr --split eval --measure      # OCR baseline + spike doc
uv run intake eval --with-baseline            # live run → evals/results/latest.json
uv run intake eval --offline                  # replay, zero network, exit 0/1
uv run intake eval --lang en --with-baseline  # live EN run → evals/results/latest.en.json
uv run intake eval --offline --lang en
uv run intake eval --file evals/tune.dev.jsonl --out /tmp/tune_report.json
uv run intake eval --offline --report /tmp/tune_report.json   # replay a non-default report
uv run intake generate --seed 2029 --split heldout --out ../intake-pilot-heldout-2029
uv run intake ocr --split heldout --heldout-dir ../intake-pilot-heldout-2029
uv run intake eval --file ../intake-pilot-heldout-2029/golden.heldout.jsonl \
  --with-baseline --no-cache --out ../intake-pilot-heldout-2029/results.json
```

CI (`.github/workflows/ci.yml`) runs `pytest -m "not live"`, `intake generate
--seed 42` (German + English), `intake eval --offline` for the DE and EN
reports (release profile: empty, incomplete or skipped-gate reports fail),
the web job (`npm ci`, typecheck, vitest, build) and a worker job (`npm ci`,
`tsc --noEmit`, `wrangler deploy --dry-run`). Live runs are
manual/tag-triggered via `.github/workflows/eval-live.yml` (needs the
`OPENCODE_API_KEY` repository secret; covers DE and EN; uploads report +
traces artifact). Offline CI replays committed reports; it does not re-run
the model at every commit.

## Correction study (not executed — pending)

The correction study is **not done** and its supporting export is **not
built yet**: `intake demo-export` and the review UI currently commit only the
6 curated `tune` samples. There is no 20-doc study export and no timed
session mode. Pending work:

1. Build a study mode that exports 20 `tune` scan/noisy docs to the UI and
   tracks per-document timing.
2. Run the session with 1 human reviewer at the keyboard: 20 `tune`
   scan/noisy docs, timed per document.
3. Report edited fields / total fields, documents with edits, time per
   document, and the limits (n=20, 1 reviewer, self-reported).

The session requires a person at the keyboard and cannot be automated
honestly.
