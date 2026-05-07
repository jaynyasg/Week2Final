"""Probe OpenEMR build for hybrid-dashboard readiness (U1, 2026-05-06).

Companion to ``scripts/probe_openemr_rest.py``. That script (and the
ADR-006 2026-05-06 amendment) established that writes are blocked on
this build — FHIR POST 404, Standard API 401 with client_credentials,
``password`` grant disabled at the server. So F1 (Ambitious calendar
create) is constrained to guided-handoff to legacy OpenEMR.

This probe answers what the *browser-side* SPA needs to know:

  1. OIDC discovery doc (.well-known/openid-configuration) shape and which
     endpoints are advertised.
  2. Whether the build supports user-delegated OAuth — Authorization Code
     + PKCE for a public client (the only flow R5 can use from a browser).
  3. CORS preflight from a localhost SPA origin against FHIR + OAuth.
  4. FHIR read shapes for the dashboard cards (R6, R7, R8): Patient,
     Appointment, CareTeam, Condition, MedicationRequest, AllergyIntolerance.
  5. MRN identifier system from Patient.identifier[].

Output is markdown to stdout; redirect into
``.planning/eval-artifacts/2026-05-06-dashboard-readiness-probe.md``.

Usage (Windows PowerShell):

  $env:OPENEMR_BASE_URL = "https://clinical-copilot-4kwb.onrender.com"
  $env:OPENEMR_FHIR_CLIENT_ID = "..."
  $env:OPENEMR_FHIR_PRIVATE_KEY_PATH = "secrets/openemr_fhir_writer.pem"
  $env:OPENEMR_FHIR_KEY_ID = "2026-05-05"
  $env:PYTHONPATH = "."
  py -3 scripts/probe_openemr_dashboard_readiness.py `
    > .planning/eval-artifacts/2026-05-06-dashboard-readiness-probe.md
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

import httpx

_DEFAULT_PATIENT = "f1aa52b9-aded-3188-9386-012244805ebf"
_SPA_ORIGIN = "http://localhost:5173"
_SITE = "default"


def _h2(title: str) -> None:
    print(f"\n## {title}\n")


def _block(label: str, body: str) -> None:
    print(f"**{label}**\n\n```\n{body.strip()}\n```\n")


def _short(text: str, n: int = 400) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[:n] + "..."


def _probe_oidc_discovery(client: httpx.Client, base: str) -> dict[str, Any] | None:
    _h2("1. OIDC discovery")
    candidates = [
        f"/oauth2/{_SITE}/.well-known/openid-configuration",
        f"/oauth2/{_SITE}/.well-known/smart-configuration",
        "/.well-known/openid-configuration",
    ]
    found: dict[str, Any] | None = None
    for path in candidates:
        url = base + path
        try:
            r = client.get(url, timeout=15.0)
            print(f"- `GET {path}` -> **{r.status_code}**")
            if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
                doc = r.json()
                if found is None:
                    found = doc
                # Print full doc so scopes_supported is not truncated.
                _block(path, json.dumps(doc, indent=2))
        except httpx.RequestError as exc:
            print(f"- `GET {path}` -> network error: {exc!r}")
    if found is not None:
        scopes = found.get("scopes_supported") or []
        print(f"\n**scopes_supported ({len(scopes)} entries):**\n")
        for s in scopes:
            print(f"  - `{s}`")
        print()
    return found


def _probe_oauth_endpoints(client: httpx.Client, base: str, oidc: dict[str, Any] | None) -> None:
    _h2("2. OAuth endpoint reachability + PKCE registration")
    endpoints = {}
    if oidc:
        for key in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
            if oidc.get(key):
                endpoints[key] = oidc[key]
    # Fall back to default OpenEMR layout if discovery didn't fire.
    endpoints.setdefault("authorization_endpoint", f"{base}/oauth2/{_SITE}/authorize")
    endpoints.setdefault("token_endpoint", f"{base}/oauth2/{_SITE}/token")
    endpoints.setdefault("registration_endpoint", f"{base}/oauth2/{_SITE}/registration")

    for label, url in endpoints.items():
        try:
            r = client.get(url, timeout=15.0)
            print(f"- `GET {label}` ({url}) -> **{r.status_code}**: {_short(r.text, 120)}")
        except httpx.RequestError as exc:
            print(f"- `GET {label}` ({url}) -> network error: {exc!r}")

    # Public-client (PKCE) dynamic registration probe — try three scope variants
    # to find which spelling this build accepts. user/* and system/* are reserved
    # for confidential clients (verified 2026-05-06 morning).
    print("\n**Public-client (PKCE) dynamic registration probe — scope variants**\n")
    base_payload = {
        "application_type": "web",
        "redirect_uris": [f"{_SPA_ORIGIN}/oauth/callback"],
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    }
    variants: list[tuple[str, str]] = [
        (
            "V1 api:fhir aggregate",
            "openid offline_access fhirUser launch/patient api:fhir",
        ),
        (
            "V2 enumerated patient/<Resource>.read",
            "openid offline_access fhirUser launch/patient "
            "patient/Patient.read patient/Appointment.read patient/Condition.read "
            "patient/AllergyIntolerance.read patient/MedicationRequest.read "
            "patient/CareTeam.read",
        ),
        (
            "V3 minimal (no resource scopes)",
            "openid offline_access fhirUser launch/patient",
        ),
    ]
    for label, scope in variants:
        payload = {
            **base_payload,
            "client_name": f"dashboard-probe-{label.split()[0].lower()}",
            "scope": scope,
        }
        try:
            r = client.post(
                endpoints["registration_endpoint"],
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=20.0,
            )
            _block(
                f"{label} -> POST registration ({r.status_code})",
                f"scope_requested = {scope}\n\n{r.text}",
            )
        except httpx.RequestError as exc:
            print(f"{label} -> network error on registration POST: {exc!r}")


def _probe_cors(client: httpx.Client, base: str, pid: str) -> None:
    _h2("3. CORS preflight from SPA origin")
    targets = [
        ("OPTIONS", f"/apis/{_SITE}/fhir/Patient/{pid}", "GET"),
        ("OPTIONS", f"/apis/{_SITE}/fhir/Appointment?patient={pid}", "GET"),
        ("OPTIONS", f"/oauth2/{_SITE}/token", "POST"),
    ]
    for method, path, want in targets:
        url = base + path
        headers = {
            "Origin": _SPA_ORIGIN,
            "Access-Control-Request-Method": want,
            "Access-Control-Request-Headers": "authorization,content-type",
        }
        try:
            r = client.request(method, url, headers=headers, timeout=15.0)
            allow_origin = r.headers.get("access-control-allow-origin", "<none>")
            allow_methods = r.headers.get("access-control-allow-methods", "<none>")
            print(
                f"- `{method} {path}` (Origin={_SPA_ORIGIN}) -> **{r.status_code}** "
                f"ACAO={allow_origin} ACAM={allow_methods}"
            )
        except httpx.RequestError as exc:
            print(f"- `{method} {path}` -> network error: {exc!r}")


def _probe_fhir_reads(client: httpx.Client, base: str, token: str, pid: str) -> None:
    _h2("4. FHIR read shapes for dashboard cards")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    queries = [
        ("Patient header", f"/apis/{_SITE}/fhir/Patient/{pid}"),
        ("Appointment (R8)", f"/apis/{_SITE}/fhir/Appointment?patient={pid}"),
        ("AllergyIntolerance (R7)", f"/apis/{_SITE}/fhir/AllergyIntolerance?patient={pid}"),
        ("Condition / Problem List (R7)", f"/apis/{_SITE}/fhir/Condition?patient={pid}"),
        ("MedicationRequest (R7)", f"/apis/{_SITE}/fhir/MedicationRequest?patient={pid}"),
        ("MedicationStatement (R7 alt)", f"/apis/{_SITE}/fhir/MedicationStatement?patient={pid}"),
        ("CareTeam (R7)", f"/apis/{_SITE}/fhir/CareTeam?patient={pid}"),
    ]
    for label, path in queries:
        url = base + path
        try:
            r = client.get(url, headers=headers, timeout=20.0)
            status = r.status_code
            shape = ""
            if status == 200 and "json" in r.headers.get("content-type", ""):
                doc = r.json()
                if doc.get("resourceType") == "Bundle":
                    entries = doc.get("entry") or []
                    first = entries[0]["resource"] if entries else {}
                    keys = sorted(first.keys()) if first else []
                    shape = f"Bundle, total={doc.get('total')}, entries={len(entries)}, first_keys={keys}"
                else:
                    shape = f"resource={doc.get('resourceType')}, keys={sorted(doc.keys())}"
            print(f"- **{label}** `{path}` -> **{status}** {shape}")
            if status == 200 and label == "Patient header":
                idents = (r.json().get("identifier") or [])
                _block(
                    "Patient.identifier[] (MRN candidates)",
                    json.dumps(idents, indent=2)[:600],
                )
        except httpx.RequestError as exc:
            print(f"- **{label}** `{path}` -> network error: {exc!r}")


def _get_token() -> str | None:
    try:
        from agent.tools.openemr_fhir_writer import OpenEmrFhirWriter
    except Exception as exc:
        print(f"<!-- could not import writer: {exc!r} -->")
        return None
    if not os.environ.get("OPENEMR_FHIR_SCOPES"):
        os.environ["OPENEMR_FHIR_SCOPES"] = "openid offline_access api:oemr api:fhir"
    try:
        return OpenEmrFhirWriter.from_env()._get_access_token()
    except Exception as exc:
        print(f"<!-- token fetch failed: {exc!r} -->")
        return None


def main() -> int:
    base = (os.environ.get("OPENEMR_BASE_URL") or "").rstrip("/")
    if not base:
        sys.stderr.write("OPENEMR_BASE_URL is not set.\n")
        return 1
    pid = (os.environ.get("OPENEMR_TEST_PATIENT_ID") or _DEFAULT_PATIENT).strip()

    print("# OpenEMR dashboard-readiness probe — 2026-05-06")
    print(f"\n- base: `{base}`")
    print(f"- test patient: `{pid}`")
    print(f"- SPA origin assumed: `{_SPA_ORIGIN}`")

    with httpx.Client(timeout=15.0) as client:
        oidc = _probe_oidc_discovery(client, base)
        _probe_oauth_endpoints(client, base, oidc)
        _probe_cors(client, base, pid)
        token = _get_token()
        if token:
            _probe_fhir_reads(client, base, token, pid)
        else:
            _h2("4. FHIR read shapes for dashboard cards")
            print("_skipped — no client_credentials token available_")

    _h2("Verdict checklist")
    print(
        "- [ ] OIDC discovery doc returned 200 with `authorization_endpoint`, "
        "`token_endpoint`, `registration_endpoint`."
    )
    print(
        "- [ ] Public-client PKCE registration accepted "
        "(`token_endpoint_auth_method: none`)."
    )
    print(
        "- [ ] CORS preflight returns ACAO matching SPA origin (or `*`) on "
        "FHIR + token endpoints."
    )
    print("- [ ] FHIR reads return Bundles for Appointment, CareTeam, Condition, "
          "MedicationRequest, AllergyIntolerance with non-empty `entry[]` "
          "for Maurice/Synthea seed.")
    print(
        "\nIf any of the first three boxes is unchecked, the SPA needs a thin "
        "BFF (FastAPI) that signs requests with the existing client_credentials "
        "writer credentials. Document that pivot in `migration.md`."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
