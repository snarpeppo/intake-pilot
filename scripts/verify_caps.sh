#!/usr/bin/env bash
# Verify the live-demo caps against a deployed Worker (docs/DEMO.md).
#
# Usage: scripts/verify_caps.sh <worker-url> <allowed-origin> [sample_id]
# Example:
#   scripts/verify_caps.sh \
#     https://intake-pilot-gate.example.workers.dev \
#     https://intake-pilot-demo.example \
#     tune-inv-002
#
# Sends 11 requests from the same IP with the allowed Origin:
#   - requests 1..10 must return HTTP 200 AND a JSON body matching the success
#     contract (object with sample_id == <sample_id>, fields object, line_items
#     array, verdict in auto_approved|needs_review, review_reasons array,
#     trace object);
#   - request 11 must be 429.
#
# NOTE: this consumes the per-IP (and global) daily quota. Each request is
# consumed as soon as it reaches the Worker, even if its body later fails the
# contract check. Run once per day/IP.
set -euo pipefail

URL="${1:?usage: verify_caps.sh <worker-url> <allowed-origin> [sample_id]}"
ORIGIN="${2:?usage: verify_caps.sh <worker-url> <allowed-origin> [sample_id]}"
SAMPLE="${3:-tune-inv-002}"
TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT

validate_body() {
  local body_file="$1" sample="$2"
  python3 - "$body_file" "$sample" <<'PY'
import json
import sys

path, sample = sys.argv[1], sys.argv[2]
try:
    with open(path, encoding="utf-8") as handle:
        body = json.load(handle)
except Exception as exc:  # noqa: BLE001 - report any parse/read error
    print(f"invalid JSON body: {exc}")
    raise SystemExit(1)

if not isinstance(body, dict):
    print("body is not a JSON object")
    raise SystemExit(1)

problems: list[str] = []
if body.get("sample_id") != sample:
    problems.append(f"sample_id={body.get('sample_id')!r} != {sample!r}")
if not isinstance(body.get("fields"), dict):
    problems.append(f"fields must be an object, got {type(body.get('fields')).__name__}")
if not isinstance(body.get("line_items"), list):
    problems.append(f"line_items must be an array, got {type(body.get('line_items')).__name__}")
verdict = body.get("verdict")
if verdict not in ("auto_approved", "needs_review"):
    problems.append(f"verdict={verdict!r} not in auto_approved|needs_review")
if "doc_type" not in body:
    problems.append("doc_type is missing")
else:
    doc_type = body.get("doc_type")
    if doc_type is None:
        if verdict != "needs_review":
            problems.append(
                f"doc_type=null is only allowed when verdict is needs_review (verdict={verdict!r})"
            )
    elif not isinstance(doc_type, str) or not doc_type.strip():
        problems.append(f"doc_type must be a non-empty string or null, got {doc_type!r}")
if not isinstance(body.get("review_reasons"), list):
    problems.append(
        f"review_reasons must be an array, got {type(body.get('review_reasons')).__name__}"
    )
if not isinstance(body.get("trace"), dict):
    problems.append(f"trace must be an object, got {type(body.get('trace')).__name__}")

if problems:
    print("; ".join(problems))
    raise SystemExit(1)
PY
}

status=0
for i in $(seq 1 11); do
  body="$TMPDIR/body_$i.json"
  if ! code=$(curl -sS -o "$body" -w '%{http_code}' -X POST "$URL" \
    -H "Origin: $ORIGIN" -H 'content-type: application/json' \
    --data "{\"sample_id\":\"$SAMPLE\"}"); then
    echo "FAIL: request $i failed at the HTTP transport level"
    status=1
    break
  fi
  echo "request $i -> HTTP $code"
  if [ "$i" -lt 11 ]; then
    if [ "$code" != "200" ]; then
      echo "FAIL: request $i expected HTTP 200, got $code"
      echo "body: $(head -c 300 "$body" 2>/dev/null || true)"
      status=1
      break
    fi
    if ! detail=$(validate_body "$body" "$SAMPLE"); then
      echo "FAIL: request $i returned HTTP 200 but body violates the success contract: $detail"
      status=1
      break
    fi
    continue
  fi
  if [ "$code" != "429" ]; then
    echo "FAIL: request 11 was expected to be 429 (cap not enforced?)"
    status=1
  else
    cat "$body"
    echo
    echo "OK: requests 1..10 returned HTTP 200 with a valid body; request 11 was capped with 429"
  fi
done
exit "$status"
