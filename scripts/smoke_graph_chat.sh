#!/usr/bin/env bash
# Smoke-test the /agent/chat endpoint with an attachment (Option B path).
#
# Usage:
#   bash scripts/smoke_graph_chat.sh                  # uses defaults
#   bash scripts/smoke_graph_chat.sh --no-attach      # baseline (Week-1 RGV path)
#   AGENT_BASE_URL=https://... bash scripts/smoke_graph_chat.sh
#
# Defaults:
#   AGENT_BASE_URL=https://clinical-agent-vsn0.onrender.com
#   FIXTURE=agent/tests/fixtures/sample_lab_basic_metabolic.pdf
#   QUESTION="Are any of these results abnormal?"
#   PATIENT=demo-patient
#   DOC_TYPE=lab_pdf
#
# Exit codes:
#   0   HTTP 200 and response body is JSON with assistant_message
#   2   missing prerequisites (curl, python, fixture)
#   3   HTTP non-2xx
#   4   response not JSON or missing assistant_message
#
# Honest framing for the demo: this hits the *deployed* agent's HTTP
# endpoint -- nothing runs locally except the curl. If the deployed
# build is missing langgraph or AGENT_MAX_BODY_BYTES isn't bumped to
# 10 MB on Render, this script is the canary that surfaces it.

set -uo pipefail

AGENT_BASE_URL="${AGENT_BASE_URL:-https://clinical-agent-vsn0.onrender.com}"
FIXTURE="${FIXTURE:-agent/tests/fixtures/sample_lab_basic_metabolic.pdf}"
QUESTION="${QUESTION:-Are any of these results abnormal?}"
PATIENT="${PATIENT:-demo-patient}"
DOC_TYPE="${DOC_TYPE:-lab_pdf}"
ROLE="${ROLE:-PHYSICIAN}"

ATTACH=1
if [[ "${1:-}" == "--no-attach" ]]; then
    ATTACH=0
fi

# ── prereq checks ────────────────────────────────────────────────────────
for bin in curl python3; do
    if ! command -v "$bin" >/dev/null 2>&1; then
        # python3 may be 'python' on Windows -- try fallback
        if [[ "$bin" == "python3" ]] && command -v python >/dev/null 2>&1; then
            continue
        fi
        echo "smoke: missing required binary: $bin" >&2
        exit 2
    fi
done

PY=$(command -v python3 || command -v python)

if [[ "$ATTACH" == "1" ]] && [[ ! -f "$FIXTURE" ]]; then
    echo "smoke: fixture not found: $FIXTURE" >&2
    echo "       run from the repo root, or set FIXTURE=<path>" >&2
    exit 2
fi

ENDPOINT="${AGENT_BASE_URL%/}/agent/chat"
echo "smoke: POST $ENDPOINT  (attach=$ATTACH, doc_type=$DOC_TYPE)"
echo "smoke: question: $QUESTION"
echo

# ── build request body ───────────────────────────────────────────────────
if [[ "$ATTACH" == "1" ]]; then
    # Use Python to base64-encode the PDF and emit a clean JSON payload.
    BODY=$("$PY" - "$FIXTURE" "$PATIENT" "$QUESTION" "$DOC_TYPE" <<'PY'
import base64, json, os, sys
fixture, patient, question, doc_type = sys.argv[1:5]
with open(fixture, "rb") as f:
    payload = base64.b64encode(f.read()).decode("ascii")
print(json.dumps({
    "patient_id": patient,
    "user_message": question,
    "messages": [],
    "attachments": [{
        "doc_type": doc_type,
        "filename": os.path.basename(fixture),
        "content_base64": payload,
    }],
}))
PY
)
else
    BODY=$("$PY" -c "
import json, sys
print(json.dumps({
    'patient_id': '$PATIENT',
    'user_message': '$QUESTION',
    'messages': [],
}))
")
fi

# ── post + capture both status code and body ─────────────────────────────
RESP_FILE=$(mktemp -t smoke-graph-XXXXXX.json)
trap 'rm -f "$RESP_FILE"' EXIT

# -w prints the status code on its own line after the body. -o writes
# body to RESP_FILE so we don't blow up the terminal with a 200KB blob.
HTTP_CODE=$(
    echo "$BODY" | curl -sS -X POST "$ENDPOINT" \
        -H "Content-Type: application/json" \
        -H "X-Agent-Demo-Role: $ROLE" \
        -H "X-Clinical-Session-Id: smoke-$(date +%s)" \
        --data-binary @- \
        -o "$RESP_FILE" \
        -w "%{http_code}"
)

echo "smoke: HTTP $HTTP_CODE"
echo

if [[ "$HTTP_CODE" != "200" ]]; then
    echo "--- response body (truncated to 800 chars) ---" >&2
    head -c 800 "$RESP_FILE" >&2
    echo >&2
    echo "smoke: FAIL — non-200 status. If 413, AGENT_MAX_BODY_BYTES needs to be" >&2
    echo "       bumped to 10485760 on the agent service env. If 401, the agent" >&2
    echo "       lacks AGENT_DEMO_BYPASS=1 (or you're not sending X-Agent-Demo-Role)." >&2
    echo "       If 500, check Render logs — likely missing W2 deps in the image" >&2
    echo "       (langgraph / pypdfium2 / cohere / rank-bm25)." >&2
    exit 3
fi

# ── pretty-print the salient fields ──────────────────────────────────────
"$PY" - <<PY
import json, sys
with open("$RESP_FILE") as f:
    data = json.load(f)
required = {"assistant_message", "messages", "extraction_summaries", "evidence_citations", "extraction_cost_usd"}
missing = required - set(data)
if missing:
    print(f"smoke: FAIL — response missing fields: {sorted(missing)}", file=sys.stderr)
    sys.exit(4)

print("=" * 60)
print("ASSISTANT MESSAGE")
print("=" * 60)
print(data["assistant_message"])
print()
print("=" * 60)
print(f"EXTRACTION SUMMARIES  ({len(data['extraction_summaries'])})  —  cost \${data['extraction_cost_usd']}")
print("=" * 60)
for s in data["extraction_summaries"]:
    if s["doc_type"] == "lab_pdf":
        head = f"{s['n_results']} results ({s['n_abnormal']} abnormal)"
    else:
        head = f"{s['n_medications']} meds, {s['n_allergies']} allergies, {s['n_family_history']} family-hx"
    print(f"  - {s['doc_type']}  {s['document_reference_id']}  —  {head}  —  \${s['cost_usd']}, {s['latency_ms']} ms")
if not data["extraction_summaries"]:
    print("  (none — Week-1 RGV path)")
print()
print("=" * 60)
print(f"EVIDENCE CITATIONS  ({len(data['evidence_citations'])})")
print("=" * 60)
for c in data["evidence_citations"]:
    print(f"  - [{c['chunk_id']}]  {c['section']}  —  {c['url']}")
if not data["evidence_citations"]:
    print("  (none)")
print()
print("smoke: OK")
PY
exit $?
