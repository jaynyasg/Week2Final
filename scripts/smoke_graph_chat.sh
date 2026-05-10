#!/usr/bin/env bash
# Smoke-test the /agent/chat endpoint with an attachment (Option B path).
#
# Usage:
#   bash scripts/smoke_graph_chat.sh                  # default: attach lab PDF
#   bash scripts/smoke_graph_chat.sh --no-attach      # baseline (Week-1 RGV)
#   AGENT_BASE_URL=https://... bash scripts/smoke_graph_chat.sh
#
# Defaults:
#   AGENT_BASE_URL=https://clinical-agent-sl9y.onrender.com
#   FIXTURE=agent/tests/fixtures/sample_lab_basic_metabolic.pdf
#   QUESTION="Are any of these results abnormal?"
#   PATIENT=demo-patient
#   DOC_TYPE=lab_pdf
#   ROLE=PHYSICIAN
#
# Exit codes:
#   0   HTTP 200 + valid JSON with assistant_message
#   2   missing prerequisites (curl, working Python, fixture)
#   3   HTTP non-200
#   4   response not JSON or missing assistant_message

set -uo pipefail

AGENT_BASE_URL="${AGENT_BASE_URL:-https://clinical-agent-sl9y.onrender.com}"
FIXTURE="${FIXTURE:-agent/tests/fixtures/sample_lab_basic_metabolic.pdf}"
QUESTION="${QUESTION:-Are any of these results abnormal?}"
PATIENT="${PATIENT:-demo-patient}"
DOC_TYPE="${DOC_TYPE:-lab_pdf}"
ROLE="${ROLE:-PHYSICIAN}"

ATTACH=1
[[ "${1:-}" == "--no-attach" ]] && ATTACH=0

# ── Probe a candidate to confirm it's a real Python (not the MS-Store stub).
# The stub prints "Python was not found..." on stderr and exits non-zero AND
# does not emit "Python X.Y" on stdout. Real Python emits "Python X.Y.Z" to
# stdout for --version on Python 3.4+.
probe_python() {
    local cmd="$1"
    shift
    local out
    out=$("$cmd" "$@" --version 2>/dev/null) || return 1
    [[ "$out" =~ ^Python\ [0-9] ]]
}

PY=""
PY_ARGS=()

if command -v py >/dev/null 2>&1 && probe_python py -3; then
    PY="py"
    PY_ARGS=("-3")
fi
if [[ -z "$PY" ]] && command -v python3 >/dev/null 2>&1 && probe_python python3; then
    PY="python3"
fi
if [[ -z "$PY" ]] && command -v python >/dev/null 2>&1 && probe_python python; then
    PY="python"
fi
if [[ -z "$PY" ]]; then
    for candidate in \
        "/c/Python314/python.exe" \
        "/c/Python313/python.exe" \
        "/c/Python312/python.exe" \
        "/c/Python311/python.exe" \
        "/c/Python310/python.exe" \
        "${LOCALAPPDATA:-}/Programs/Python/Python314/python.exe" \
        "${LOCALAPPDATA:-}/Programs/Python/Python313/python.exe" \
        "${LOCALAPPDATA:-}/Programs/Python/Python312/python.exe"
    do
        [[ -z "$candidate" ]] && continue
        if [[ -x "$candidate" ]] && probe_python "$candidate"; then
            PY="$candidate"
            break
        fi
    done
fi

if [[ -z "$PY" ]]; then
    echo "smoke: ERROR -- no working Python interpreter found." >&2
    echo "       Tried: py -3, python3, python, C:\\Python3xx\\python.exe." >&2
    echo "       The Microsoft Store python stub doesn't count -- install real" >&2
    echo "       Python or disable the Store alias under Settings -> Apps ->" >&2
    echo "       App execution aliases." >&2
    exit 2
fi

if ! command -v curl >/dev/null 2>&1; then
    echo "smoke: ERROR -- 'curl' is required and not on PATH." >&2
    exit 2
fi

if [[ "$ATTACH" == "1" ]] && [[ ! -f "$FIXTURE" ]]; then
    echo "smoke: ERROR -- fixture not found: $FIXTURE" >&2
    echo "       run from the repo root, or set FIXTURE=<path>" >&2
    exit 2
fi

ENDPOINT="${AGENT_BASE_URL%/}/agent/chat"
echo "smoke: POST $ENDPOINT  (attach=$ATTACH, doc_type=$DOC_TYPE)"
echo "smoke: question: $QUESTION"
echo "smoke: python: $PY ${PY_ARGS[*]}"
echo

# ── build request body via Python (handles base64 + JSON cleanly) ────────
if [[ "$ATTACH" == "1" ]]; then
    BODY=$("$PY" "${PY_ARGS[@]}" - "$FIXTURE" "$PATIENT" "$QUESTION" "$DOC_TYPE" <<'PY'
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
    BODY=$("$PY" "${PY_ARGS[@]}" - "$PATIENT" "$QUESTION" <<'PY'
import json, sys
patient, question = sys.argv[1:3]
print(json.dumps({
    "patient_id": patient,
    "user_message": question,
    "messages": [],
}))
PY
)
fi

# Sanity check: if Python silently produced an empty BODY despite our probe,
# bail before hitting the network with `{}`.
if [[ -z "$BODY" ]]; then
    echo "smoke: ERROR -- empty request body (Python heredoc emitted nothing)." >&2
    echo "       This usually means the Python interpreter at '$PY' is a stub" >&2
    echo "       that the probe didn't catch. Try: $PY --version" >&2
    exit 2
fi

# ── POST + capture status code and body separately ───────────────────────
RESP_FILE=$(mktemp -t smoke-graph-XXXXXX.json)
trap 'rm -f "$RESP_FILE"' EXIT

HTTP_CODE=$(
    printf '%s' "$BODY" | curl -sS -X POST "$ENDPOINT" \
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
    echo "smoke: FAIL — non-200 status." >&2
    echo "  404 + 'x-render-routing: no-server' -> Render service has no live revision." >&2
    echo "          Open Render dashboard → clinical-agent → Events / Manual Deploy." >&2
    echo "          The hostname suffix changes if the service is recreated; verify" >&2
    echo "          AGENT_BASE_URL matches the dashboard URL (currently sl9y)." >&2
    echo "  413  -> AGENT_MAX_BODY_BYTES needs to be 10485760 on the agent env" >&2
    echo "  401  -> AGENT_DEMO_BYPASS=1 not set, or X-Agent-Demo-Role not honored" >&2
    echo "  422  -> body validation failed; inspect the JSON 'detail' above" >&2
    echo "  500  -> Render logs; usually missing W2 deps (langgraph / pypdfium2 /" >&2
    echo "          rank-bm25 / cohere) -- check the build log on the deploy" >&2
    exit 3
fi

# ── pretty-print the salient fields ──────────────────────────────────────
"$PY" "${PY_ARGS[@]}" - "$RESP_FILE" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    data = json.load(f)
required = {"assistant_message", "messages", "extraction_summaries",
            "evidence_citations", "extraction_cost_usd"}
missing = required - set(data)
if missing:
    print(f"smoke: FAIL -- response missing fields: {sorted(missing)}", file=sys.stderr)
    sys.exit(4)

print("=" * 60)
print("ASSISTANT MESSAGE")
print("=" * 60)
print(data["assistant_message"])
print()
print("=" * 60)
print(f"EXTRACTION SUMMARIES ({len(data['extraction_summaries'])})  -- cost ${data['extraction_cost_usd']}")
print("=" * 60)
for s in data["extraction_summaries"]:
    if s["doc_type"] == "lab_pdf":
        head = f"{s['n_results']} results ({s['n_abnormal']} abnormal)"
    else:
        head = (f"{s['n_medications']} meds, "
                f"{s['n_allergies']} allergies, "
                f"{s['n_family_history']} family-hx")
    print(f"  - {s['doc_type']}  {s['document_reference_id']}  -- {head}  -- "
          f"${s['cost_usd']}, {s['latency_ms']} ms")
if not data["extraction_summaries"]:
    print("  (none -- Week-1 RGV path)")
print()
print("=" * 60)
print(f"EVIDENCE CITATIONS ({len(data['evidence_citations'])})")
print("=" * 60)
for c in data["evidence_citations"]:
    print(f"  - [{c['chunk_id']}]  {c['section']}  -- {c['url']}")
if not data["evidence_citations"]:
    print("  (none)")
print()

print("=" * 60)
print("RETRIEVAL TRACE  (sparse + dense + RRF + rerank)")
print("=" * 60)
trace = data.get("retrieval_trace")
if not trace:
    print("  (no retrieval ran this turn -- Week-1 RGV path or extraction-only)")
else:
    print(f"  corpus_size       : {trace.get('corpus_size')}")
    bm = trace.get('bm25', {}) or {}
    de = trace.get('dense', {}) or {}
    fu = trace.get('fused', {}) or {}
    rr = trace.get('rerank', {}) or {}
    fi = trace.get('final', {}) or {}
    print(f"  bm25 (sparse)     : k={bm.get('k')}, n={bm.get('n_returned')}, top={bm.get('top_chunks', [])[:3]}")
    print(f"  dense             : k={de.get('k')}, n={de.get('n_returned')}, top={de.get('top_chunks', [])[:3]}")
    print(f"  fused (RRF k={fu.get('k')}) : n={fu.get('n_returned')}, top={fu.get('top_chunks', [])[:3]}")
    if rr.get('applied'):
        print(f"  rerank            : APPLIED model={rr.get('model')} candidates={rr.get('candidates_in')} kept={rr.get('kept')} scores={rr.get('scores', [])}")
    else:
        print(f"  rerank            : SKIPPED reason={rr.get('reason')} (graceful no-rerank fallback)")
    print(f"  final top-{fi.get('n')} chunks : {fi.get('chunk_ids', [])}")
print()
print("smoke: OK")
PY
exit $?
