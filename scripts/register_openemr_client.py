"""Register an OpenEMR OAuth2 client via SMART Dynamic Client Registration.

Uses POST /oauth2/{site}/registration directly (RFC 7591 / SMART on FHIR
Dynamic Client Registration). This bypasses OpenEMR's "Register New App"
admin UI form, which can fail with "Failed to fetch" on flaky connections
or expired session tokens.

Reads the JWKS from a file (default: secrets/jwks.json — produced by
``scripts/generate_openemr_jwks.py --jwks-out``).

Usage:
    # 1. Generate keypair AND save the JWKS to disk
    python scripts/generate_openemr_jwks.py \
        --jwks-out secrets/jwks.json --kid 2026-05-05

    # 2. Register the client (no auth required for this endpoint)
    OPENEMR_BASE_URL=https://clinical-copilot-4kwb.onrender.com \
    python scripts/register_openemr_client.py

    # 3. Copy the printed client_id into your env
    export OPENEMR_FHIR_CLIENT_ID=<client_id>
    export OPENEMR_FHIR_PRIVATE_KEY_PATH=secrets/openemr_fhir_writer.pem
    export OPENEMR_FHIR_KEY_ID=2026-05-05

    # 4. Run the smoke
    PYTHONPATH=. python scripts/smoke_openemr_fhir_writer.py

Optional flags:
    --jwks    path to the JWKS JSON (default: secrets/jwks.json)
    --site    OpenEMR site id (default: default)
    --name    client name shown in OpenEMR's API Clients list
    --scopes  override the scope string (default: full read+write set)

Note: OpenEMR registers the client as **Disabled** by default. After
seeing the client_id printed, go to Administration -> System -> API
Clients and toggle "Enabled = Yes" — until then, token requests will
fail with invalid_client.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import httpx


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_JWKS = REPO_ROOT / "secrets" / "jwks.json"
DEFAULT_SCOPES = " ".join((
    "openid",
    "offline_access",
    "system/Patient.read",
    "system/MedicationRequest.read",
    "system/AllergyIntolerance.read",
    "system/Observation.read",
    "system/Observation.write",
    "system/DocumentReference.read",
    "system/DocumentReference.write",
    "system/QuestionnaireResponse.read",
    "system/QuestionnaireResponse.write",
))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--jwks", type=Path, default=DEFAULT_JWKS,
                        help=f"JWKS JSON file (default: {DEFAULT_JWKS}).")
    parser.add_argument("--site", default="default",
                        help="OpenEMR site id (default: default).")
    parser.add_argument("--name", default="AI Copilot Writer",
                        help="Client display name.")
    parser.add_argument("--scopes", default=DEFAULT_SCOPES,
                        help="Space-separated scope string.")
    parser.add_argument("--application-uri",
                        default="https://clinical-agent-sl9y.onrender.com",
                        help="Application URI shown in OpenEMR's UI.")
    parser.add_argument("--redirect-uri",
                        default="https://clinical-agent-sl9y.onrender.com/oauth/callback",
                        help="Redirect URI (required by spec even for client_credentials).")
    args = parser.parse_args(argv)

    base = (os.environ.get("OPENEMR_BASE_URL") or "").rstrip("/")
    if not base:
        sys.stderr.write("OPENEMR_BASE_URL is not set in env; refusing to register.\n")
        return 1
    if not args.jwks.is_file():
        sys.stderr.write(
            f"JWKS file not found at {args.jwks}\n"
            f"Run: python scripts/generate_openemr_jwks.py "
            f"--jwks-out {args.jwks}\n"
        )
        return 1

    try:
        jwks = json.loads(args.jwks.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"JWKS at {args.jwks} is not valid JSON: {exc}\n")
        return 1

    # SMART on FHIR Backend Services + RFC 7591 dynamic registration.
    payload = {
        "application_type": "private",
        "client_name": args.name,
        "redirect_uris": [args.redirect_uri],
        "post_logout_redirect_uris": [args.redirect_uri],
        "initiate_login_uri": args.redirect_uri,
        "client_uri": args.application_uri,
        "grant_types": ["client_credentials"],
        "response_types": [],
        "token_endpoint_auth_method": "private_key_jwt",
        "scope": args.scopes,
        "jwks": jwks,
    }

    url = f"{base}/oauth2/{args.site}/registration"
    print(f"POST {url}")
    print(f"  client_name      = {args.name}")
    print(f"  scope            = {args.scopes}")
    print(f"  jwks.keys[0].kid = {jwks['keys'][0].get('kid', '<none>')}")
    print()

    try:
        resp = httpx.post(url, json=payload, timeout=60.0)
    except httpx.RequestError as exc:
        sys.stderr.write(f"Network error: {exc}\n")
        return 2

    if resp.status_code not in (200, 201):
        sys.stderr.write(
            f"Registration failed: HTTP {resp.status_code}\n"
            f"  body: {resp.text[:1000]}\n"
        )
        return 2

    try:
        data = resp.json()
    except ValueError:
        sys.stderr.write(
            f"Registration succeeded HTTP {resp.status_code} but body was "
            f"not JSON:\n  {resp.text[:500]}\n"
        )
        return 2

    client_id = data.get("client_id") or data.get("id") or "<missing>"
    print(f"  HTTP {resp.status_code}\n")
    print(f"  client_id = {client_id}")
    if "client_secret" in data:
        # System clients shouldn't have a client_secret; if OpenEMR returns
        # one, surface it but flag it.
        print(f"  client_secret = {data['client_secret']}  (unexpected for JWT clients)")
    print()
    print("Next:")
    print(f"  export OPENEMR_FHIR_CLIENT_ID='{client_id}'")
    print( "  export OPENEMR_FHIR_PRIVATE_KEY_PATH='secrets/openemr_fhir_writer.pem'")
    print(f"  export OPENEMR_FHIR_KEY_ID='{jwks['keys'][0].get('kid', '')}'")
    print()
    print("IMPORTANT: enable the client in OpenEMR's UI before the smoke will work:")
    print(f"  {base}/  ->  Administration -> System -> API Clients ->")
    print( "  edit your new client -> set Enabled = Yes -> Save.")
    print()
    print("Then:")
    print( "  PYTHONPATH=. python scripts/smoke_openemr_fhir_writer.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
