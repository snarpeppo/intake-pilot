#!/usr/bin/env bash
# Run the committed review UI locally from a clean checkout.
#
# The 6 precomputed samples (web/data/samples.json) and their document images
# (web/public/samples/) are committed, so this needs only Node 24 + npm — no
# Python, no OCR, no API key, no network at runtime.
#
# To regenerate the samples from the synthetic dataset instead, see README
# "Regenerate demo samples" (needs uv, Tesseract and OPENCODE_API_KEY).
set -euo pipefail
cd "$(dirname "$0")/../web"

npm ci
if [ "${1:-}" = "--build" ]; then
  npm run build
  echo "Built. Start with: cd web && npm run start   (http://localhost:3000)"
else
  echo "Starting dev server on http://localhost:3000 (precomputed samples, offline)"
  exec npm run dev
fi
