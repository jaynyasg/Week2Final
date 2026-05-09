"""Dynamic-register the patient-dashboard confidential OAuth client.

Bypasses the OpenEMR admin form (which had mixed-content issues per
ADR-006 2026-05-06 amendment). Posts the SMART Dynamic Client
Registration payload directly to /oauth2/{site}/registration with
confidential-client metadata that this build is known to accept.

After success, prints export commands for the captured client_id and
client_secret. Set them as `sync: false` env vars on the clinical-agent
Render service AND in your local .env for dev.

Usage (Windows PowerShell):

  $env:OPENEMR_BASE_URL = "https://clinical-copilot-4kwb.onrender.com"
  $env:PYTHONPATH = "."
  py -3 scripts\register_dashboard_oauth_client.py

Optional env:
  OPENEMR_DASHBOARD_REDIRECT_URIS  comma-separated list (default: prod + localhost)
  OPENEMR_DASHBOARD_CLIENT_NAME    label shown in OpenEMR admin (default: patient-dashboard)
"""
from __future__ import annotations

import json
import os
import sys

import httpx

_SITE = "default"
_DEFAULT_REDIRECTS = [
    "https://clinical-agent-vsn0.onrender.com/dashboard/auth/callback",
    "http://localhost:8000/dashboard/auth/callback",
]
_DASHBOARD_SCOPES = (
    "openid offline_access fhirUser launch "
    "user/Patient.read user/Appointment.read user/Condition.read "
    "user/AllergyIntolerance.read user/MedicationRequest.read "
    "user/CareTeam.read user/Practitioner.read user/Observation.read "
    "user/DocumentReference.read user/Encounter.read"
)


def main() -> int:
    base = (os.environ.get("OPENEMR_BASE_URL") or "").rstrip("/")
    if not base:
        sys.stderr.write("OPENEMR_BASE_URL is not set.\n")
        return 1

    redirects_env = os.environ.get("OPENEMR_DASHBOARD_REDIRECT_URIS")
    redirects = (
        [u.strip() for u in redirects_env.split(",") if u.strip()]
        if redirects_env
        else list(_DEFAULT_REDIRECTS)
    )
    name = os.environ.get("OPENEMR_DASHBOARD_CLIENT_NAME", "patient-dashboard")

    payload = {
        "application_type": "web",
        "client_type": "confidential",
        "redirect_uris": redirects,
        "post_logout_redirect_uris": redirects,
        "client_name": name,
        "token_endpoint_auth_method": "client_secret_post",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "scope": _DASHBOARD_SCOPES,
    }

    url = f"{base}/oauth2/{_SITE}/registration"
    print(f"POST {url}")
    print(f"  redirect_uris  = {redirects}")
    print(f"  scopes         = {_DASHBOARD_SCOPES}")
    print(f"  auth_method    = client_secret_post")
    print()

    try:
        with httpx.Client(timeout=20.0) as client:
            r = client.post(
                url, json=payload, headers={"Content-Type": "application/json"}
            )
    except httpx.RequestError as exc:
        sys.stderr.write(f"Network error: {exc!r}\n")
        return 2

    print(f"HTTP {r.status_code}")
    body = r.text
    try:
        doc = r.json()
        print(json.dumps(doc, indent=2))
    except json.JSONDecodeError:
        print(body)
        doc = None

    if r.status_code not in (200, 201) or not doc:
        sys.stderr.write(
            "\nRegistration did not return success. Inspect the body above and "
            "fall back to the OpenEMR admin form (Administration -> Config -> "
            "API Clients) using the same payload fields.\n"
        )
        return 3

    client_id = doc.get("client_id")
    client_secret = doc.get("client_secret")
    if not client_id or not client_secret:
        sys.stderr.write(
            "\nResponse missing client_id or client_secret; cannot proceed.\n"
        )
        return 4

    # Note any returned auth method or grant types so we know the server
    # didn't silently downgrade the registration.
    print()
    print("=" * 64)
    print("Registration succeeded. Capture these values securely:")
    print("=" * 64)
    print()
    print("# PowerShell (current shell only):")
    print(f'$env:OPENEMR_DASHBOARD_OIDC_CLIENT_ID = "{client_id}"')
    print(f'$env:OPENEMR_DASHBOARD_OIDC_CLIENT_SECRET = "{client_secret}"')
    print()
    print("# bash (.env style):")
    print(f"OPENEMR_DASHBOARD_OIDC_CLIENT_ID={client_id}")
    print(f"OPENEMR_DASHBOARD_OIDC_CLIENT_SECRET={client_secret}")
    print()
    print(
        "Next: set both as `sync: false` env vars on the clinical-agent "
        "Render service so the deployed BFF can use them; and add to your "
        "local .env for dev."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
