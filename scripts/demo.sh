#!/usr/bin/env bash
# Build the review UI locally from a clean checkout (precomputed samples only,
# no network at runtime). Requires uv + Node 24 and, on the first run, an
# OPENCODE_API_KEY (demo-export extracts the 6 tune samples; later runs reuse
# the LLM response cache).
set -euo pipefail
cd "$(dirname "$0")/.."

uv sync
if [ ! -f data/manifest.json ] || [ ! -f evals/golden.dev.jsonl ]; then
  uv run intake generate --seed 42
fi
if [ ! -f data/ocr/tune/tune-ddl-002.json ]; then
  uv run intake ocr --split tune
fi
if [ ! -f web/data/samples.json ]; then
  uv run intake demo-export
fi

cd web
npm ci
npm run build
echo
echo "Built. Start with: cd web && npm run start   (http://localhost:3000)"
