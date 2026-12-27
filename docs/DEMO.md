# DEMO — Review UI and live extraction

> **Status: skeleton (M0).** Completed in M5. The binding contract is in
> [`SPEC.md`](SPEC.md) §7.

## Planned content

- **Review UI (`web/`, Next.js 16, React 19, TypeScript strict, Tailwind v4):**
  - Queue of 6 precomputed samples from `tune`.
  - Document image on the left; fields, per-field validation state, line-item
    table, totals checks and `review_reasons` on the right.
  - Inline edit, `Approva` / `Segna revisione`, client-side CSV + JSON export.
  - Keyboard shortcuts: `↑`/`↓` navigate, `A` approve, `E` edit.
  - Works fully offline for precomputed samples: no upload, no network calls.
- **Demo export:** `uv run intake demo-export` generates `web/data/samples.json`
  (6 precomputed samples + 3 live samples with OCR text) and copies the
  document images to `web/public/samples/`.
- **Live route (`POST /api/extract`):** accepts only `{"sample_id": ...}` for 3
  canned samples, requires `x-intake-demo-key`, feature-flagged by
  `INTAKE_DEMO_ENABLED` (default off), 1 KB body limit, re-validates with the
  TypeScript validator port, at most one repair, returns verdict + trace.
- **Gate Worker `intake-pilot-gate` (Cloudflare Worker + Durable Object):**
  per-IP 10/day, global 200/day (UTC reset), CORS limited to the Vercel origin,
  forwards with `x-intake-demo-key`; 429 JSON when capped.
- **Deploy (free tier):** Vercel Hobby (`web/` root, Node route,
  `maxDuration = 60`), Cloudflare Workers Free, GitHub Actions public.
- **Verification:** build + UI tests green; cap check script; direct call
  without key → 401; flag off → live button hidden and route 403; weekly check
  of the OpenCode Go usage meter.
- **Validator parity:** `evals/validation_vectors.json` tested in pytest and
  vitest.

Demo URL and screenshots/GIF are added here in M5.
