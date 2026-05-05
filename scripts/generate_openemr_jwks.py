"""Generate an RSA keypair + JWKS document for the OpenEMR FHIR writer.

Produces:
  1. A PEM-encoded RSA private key, written to ``--out`` (default
     ``secrets/openemr_fhir_writer.pem``). This is the secret you sign
     JWT client assertions with — guard it like any private key.
  2. A JWKS JSON document printed to stdout. This is what you paste
     into OpenEMR's "Register New App" form under
     ``JSON Web Key Set``. (OpenEMR also accepts a hosted JWKS URI;
     the inline JWKS path is faster to set up.)

The keypair is RSA-2048 with RS384 algorithm — the SMART on FHIR
Backend Services profile recommends RS384 (or ES384) for system-level
client_credentials grants.

Usage:
    python scripts/generate_openemr_jwks.py
    python scripts/generate_openemr_jwks.py --out secrets/my_writer.pem
    python scripts/generate_openemr_jwks.py --kid 2026-05-05

Run from repo root. Idempotent on the JWKS (same key -> same JWKS); not
idempotent on the private key — running again overwrites unless --out
points elsewhere or --force is omitted.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from datetime import date
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = REPO_ROOT / "secrets" / "openemr_fhir_writer.pem"


def _b64url_uint(value: int) -> str:
    """Encode an unsigned int as base64url (no padding) per RFC 7518."""
    byte_length = (value.bit_length() + 7) // 8
    raw = value.to_bytes(byte_length, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def build_jwks(public_key, kid: str) -> dict:
    """Return a JWKS dict with one RSA RS384-signing JWK."""
    numbers = public_key.public_numbers()
    jwk = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS384",
        "kid": kid,
        "n": _b64url_uint(numbers.n),
        "e": _b64url_uint(numbers.e),
    }
    return {"keys": [jwk]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate RSA keypair + JWKS for the OpenEMR FHIR writer.",
    )
    parser.add_argument(
        "--out", type=Path, default=DEFAULT_OUT,
        help=f"Path for the private-key PEM (default: {DEFAULT_OUT}).",
    )
    parser.add_argument(
        "--kid", default=date.today().isoformat(),
        help="Key id for the JWK (default: today's date YYYY-MM-DD).",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Overwrite an existing private-key PEM at --out.",
    )
    parser.add_argument(
        "--jwks-out", type=Path, default=None,
        help="Optional path to also write the JWKS JSON (in addition to "
             "stdout). Useful if you want to host it.",
    )
    args = parser.parse_args(argv)

    out_path: Path = args.out
    if out_path.exists() and not args.force:
        sys.stderr.write(
            f"refusing to overwrite existing private key at {out_path}\n"
            f"  (use --force to overwrite, or --out to choose a new path)\n"
        )
        return 1

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    out_path.write_bytes(pem)
    try:
        os.chmod(out_path, 0o600)
    except OSError:
        # Windows etc. — best effort.
        pass

    jwks = build_jwks(private_key.public_key(), kid=args.kid)
    jwks_text = json.dumps(jwks, indent=2)

    if args.jwks_out is not None:
        args.jwks_out.parent.mkdir(parents=True, exist_ok=True)
        args.jwks_out.write_text(jwks_text + "\n", encoding="utf-8")

    rel_out = out_path.relative_to(REPO_ROOT) if str(out_path).startswith(
        str(REPO_ROOT)) else out_path
    sys.stderr.write(
        "\n".join([
            "Wrote:",
            f"  private key (PEM, PKCS8): {rel_out}",
            "",
            "Next:",
            "  1. Paste the JWKS below into OpenEMR's Register New App form,",
            "     'JSON Web Key Set' field.",
            "  2. Save the form. Copy the resulting client_id; there is no",
            "     client_secret for JWT-assertion clients.",
            f"  3. Set env vars on whatever machine runs the writer:",
            f"       OPENEMR_FHIR_CLIENT_ID=<the client_id>",
            f"       OPENEMR_FHIR_PRIVATE_KEY_PATH={rel_out}",
            "  4. Re-run scripts/smoke_openemr_fhir_writer.py.",
            "",
            "JWKS (paste this into OpenEMR):",
            "",
        ])
    )
    print(jwks_text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
