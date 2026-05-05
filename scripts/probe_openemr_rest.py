"""Probe OpenEMR's non-FHIR REST API to discover available write endpoints.

We learned last night that OpenEMR's FHIR API on this build is read-only.
This probe uses the working JWT-assertion auth (same as the writer's smoke)
to GET-test each candidate REST endpoint and report what's reachable.

We don't actually write anything. For each candidate URL we:
  - GET it (most OpenEMR REST endpoints accept GET as "list" so this proves
    the route exists and the scope is sufficient)
  - Print HTTP status + a short body snippet
  - For 401 responses, surface any scope hint OpenEMR returns

Usage:
    OPENEMR_BASE_URL='https://clinical-copilot-4kwb.onrender.com' \
    OPENEMR_FHIR_CLIENT_ID='...' \
    OPENEMR_FHIR_PRIVATE_KEY_PATH='secrets/openemr_fhir_writer.pem' \
    OPENEMR_FHIR_KEY_ID='2026-05-05' \
    PYTHONPATH=. python scripts/probe_openemr_rest.py

Optional overrides:
    OPENEMR_TEST_PATIENT_ID  override Synthea seed pid
    OPENEMR_FHIR_SCOPES      override scope string requested
                             (default: api:oemr api:fhir openid)
"""

from __future__ import annotations

import json
import os
import sys

import httpx

from agent.tools.openemr_fhir_writer import OpenEmrFhirWriter


_DEFAULT_PATIENT = "f1aa52b9-aded-3188-9386-012244805ebf"


# The candidates we want to know about. Each tuple is (label, method, path).
# The path uses ``{pid}`` for the test patient id substitution. Method "GET"
# is read-only and never mutates anything.
CANDIDATES: list[tuple[str, str, str]] = [
    # API surface itself (does the REST API answer at all?)
    ("api_version",            "GET",  "/apis/default/api/version"),
    ("api_swagger_index",      "GET",  "/swagger/"),
    ("api_swagger_default",    "GET",  "/apis/default/api/swagger.json"),

    # Core patient operations that we'd write to
    ("list_patient",           "GET",  "/apis/default/api/patient/{pid}"),
    ("list_documents",         "GET",  "/apis/default/api/patient/{pid}/document"),
    ("list_encounters",        "GET",  "/apis/default/api/patient/{pid}/encounter"),
    ("list_medications",       "GET",  "/apis/default/api/patient/{pid}/medication"),
    ("list_allergies",         "GET",  "/apis/default/api/patient/{pid}/allergy"),
    ("list_problems",          "GET",  "/apis/default/api/patient/{pid}/medical_problem"),
    ("list_observations",      "GET",  "/apis/default/api/patient/{pid}/observation"),
    ("list_lab_orders",        "GET",  "/apis/default/api/patient/{pid}/lab_order"),
    ("list_procedure_orders",  "GET",  "/apis/default/api/patient/{pid}/procedure_order"),
    # Encounter sub-resources
    ("list_vitals_root",       "GET",  "/apis/default/api/patient/{pid}/vital"),

    # Portal / version sanity
    ("api_facility",           "GET",  "/apis/default/api/facility"),
    ("api_user",               "GET",  "/apis/default/api/user"),
]


def _fmt_body(text: str, max_len: int = 200) -> str:
    text = text.strip().replace("\n", " ")
    if len(text) <= max_len:
        return text
    return text[:max_len] + "..."


def main() -> int:
    base = (os.environ.get("OPENEMR_BASE_URL") or "").rstrip("/")
    if not base:
        sys.stderr.write("OPENEMR_BASE_URL is not set.\n")
        return 1
    pid = (os.environ.get("OPENEMR_TEST_PATIENT_ID") or _DEFAULT_PATIENT).strip()

    # Default scope set: include both api:oemr (Standard API) and api:fhir
    # (we know that one works) plus openid + offline so the token request
    # doesn't drop us at the gate. User can override via OPENEMR_FHIR_SCOPES.
    if not os.environ.get("OPENEMR_FHIR_SCOPES"):
        os.environ["OPENEMR_FHIR_SCOPES"] = "openid offline_access api:oemr api:fhir"

    print("=" * 70)
    print("  OpenEMR REST API endpoint probe")
    print("=" * 70)
    print(f"  base_url       = {base}")
    print(f"  test_patient   = {pid}")
    print(f"  scopes asked   = {os.environ['OPENEMR_FHIR_SCOPES']}")

    try:
        writer = OpenEmrFhirWriter.from_env()
    except Exception as exc:
        sys.stderr.write(f"Could not build writer (config error): {exc}\n")
        return 1

    try:
        token = writer._get_access_token()
    except Exception as exc:
        sys.stderr.write(f"\nToken fetch failed: {exc}\n")
        sys.stderr.write(
            "If this is invalid_scope, narrow OPENEMR_FHIR_SCOPES to just "
            "what works (e.g. 'openid offline_access' or 'api:fhir') and "
            "rerun the probe.\n"
        )
        return 2

    print(f"  token len      = {len(token)} (auth OK)\n")

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    summary: list[tuple[str, int, str]] = []
    with httpx.Client(timeout=15.0) as client:
        for label, method, path in CANDIDATES:
            url = base + path.format(pid=pid)
            try:
                resp = client.request(method, url, headers=headers)
                status = resp.status_code
                body = _fmt_body(resp.text)
            except httpx.RequestError as exc:
                status = -1
                body = f"network error: {exc!r}"
            print(f"  [{status:>4}] {method:4s} {path}")
            if status in (200, 401, 403):
                # Print body for status codes we want to inspect.
                print(f"           {body}")
            summary.append((label, status, body))
            print()

    print("=" * 70)
    print("  Summary")
    print("=" * 70)
    by_status: dict[int, list[str]] = {}
    for label, status, _body in summary:
        by_status.setdefault(status, []).append(label)
    for status in sorted(by_status):
        labels = ", ".join(by_status[status])
        print(f"  HTTP {status}: {labels}")
    print()
    print("Reading the result:")
    print("  200  - endpoint exists, scope sufficient for read; safe to POST to.")
    print("  401  - endpoint exists, auth/scope insufficient. Body usually")
    print("         names the scope you need. Add it via OPENEMR_FHIR_SCOPES.")
    print("  403  - auth ok, no permission. Possibly a forbidden patient id.")
    print("  404  - route doesn't exist on this build. Don't bother POSTing.")
    print("  -1   - network error. Render asleep? Retry.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
