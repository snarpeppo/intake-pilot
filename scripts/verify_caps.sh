#!/usr/bin/env bash
# Verify the live-demo caps against a deployed Worker (docs/DEMO.md).
#
# Usage: scripts/verify_caps.sh <worker-url> <allowed-origin> [sample_id]
# Example:
#   scripts/verify_caps.sh \
#     https://intake-pilot-gate.example.workers.dev \
#     https://intake-pilot.vercel.app \
#     tune-inv-002
#
# Sends 11 requests from the same IP with the allowed Origin: requests 1..10
# must not be 429 (they consume the per-IP daily quota), request 11 must be
# 429. Run once per day/IP.
set -euo pipefail

URL="${1:?usage: verify_caps.sh <worker-url> <allowed-origin> [sample_id]}"
ORIGIN="${2:?usage: verify_caps.sh <worker-url> <allowed-origin> [sample_id]}"
SAMPLE="${3:-tune-inv-002}"
TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT

status=0
for i in $(seq 1 11); do
  code=$(curl -sS -o "$TMPDIR/body_$i.json" -w '%{http_code}' -X POST "$URL" \
    -H "Origin: $ORIGIN" -H 'content-type: application/json' \
    --data "{\"sample_id\":\"$SAMPLE\"}")
  echo "request $i -> HTTP $code"
  if [ "$i" -lt 11 ] && [ "$code" = "429" ]; then
    echo "unexpected 429 before request 11 (is the daily quota already consumed?)"
    status=1
    break
  fi
  if [ "$i" -eq 11 ]; then
    if [ "$code" != "429" ]; then
      echo "FAIL: request 11 was expected to be 429 (cap not enforced?)"
      status=1
    else
      cat "$TMPDIR/body_11.json"
      echo
      echo "OK: 11th request from the same IP was capped with 429"
    fi
  fi
done
exit "$status"
