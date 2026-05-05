"""
OpenEMR FHIR R4 **write-side** client for the agent tool layer.

This module is separate from ``agent/tools/openemr_fhir.py`` (read side) on
purpose: write tokens carry ``system/*.write`` scopes that we don't want
leaking into the read path's module-global token cache.

Implements the ``FhirClientProtocol`` defined in
``agent/tools/attach_and_extract.py``:

  - ``upload_document_reference`` -> POST ``DocumentReference`` with inline
    base64 attachment data; returns the new resource id.
  - ``create_observation`` -> POST ``Observation``. Uses ``If-None-Exist``
    keyed on ``(subject, code:text, date)`` so re-runs on the same lab PDF
    don't create duplicate rows; OpenEMR returns the pre-existing id when
    the search hits.
  - ``create_questionnaire_response`` -> POST ``QuestionnaireResponse``.

OpenEMR enforces the SMART on FHIR Backend Services profile for
``system/*`` scopes — i.e. the token request must use **JWT client
assertion** (RFC 7523), not ``client_secret``. The writer supports both:

  * Preferred (and required for ``system/*``): provide an RSA private
    key via ``private_key_path`` or ``private_key_pem``. The client
    signs an RS384 JWT per request and posts
    ``client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer``
    + ``client_assertion=<jwt>`` to the token endpoint.
  * Fallback for legacy ``patient/*`` clients or unit tests: pass a
    ``client_secret`` and the writer posts the standard
    ``grant_type=client_credentials&client_id=..&client_secret=..`` form.

If you registered a SMART-Backend-Services-style client in OpenEMR's
"Register New App" form (the one with the JSON Web Key Set field), you
need the JWT path — there is no client_secret for that flow.

Configuration (env vars read by ``from_env()``):

  OPENEMR_BASE_URL              required, e.g. https://clinical-copilot-4kwb.onrender.com
  OPENEMR_FHIR_CLIENT_ID        required, OAuth2 client_id registered in OpenEMR
  OPENEMR_FHIR_PRIVATE_KEY_PATH path to PKCS8 PEM private key (preferred)
  OPENEMR_FHIR_CLIENT_SECRET    fallback when no private key is set

Optional:

  OPENEMR_SITE_ID                 OpenEMR site id (default: ``default``)
  OPENEMR_FHIR_TIMEOUT_SECONDS    httpx timeout per request (default: 30)
  OPENEMR_FHIR_MAX_RETRIES        retry count on 429/5xx (default: 3)
  OPENEMR_FHIR_KEY_ID             explicit ``kid`` for the JWT header.
                                  When unset, JWT is unsigned-by-kid; some
                                  OpenEMR builds require it to match the
                                  registered JWKS kid.

Scopes requested: see ``_DEFAULT_SCOPES``. Includes ``system/Observation.read``
in addition to the writes ADR-006 calls for so OpenEMR's server-side
``If-None-Exist`` lookup doesn't trip on insufficient_scope.

If any required env var is missing, ``OpenEmrFhirWriter.from_env()`` raises
``OpenEMRNotConfigured`` (re-exported from the read-side module so callers
can ``except`` the same type for read and write paths).

Retry policy: exponential backoff on 429 / 5xx, ``OPENEMR_FHIR_MAX_RETRIES``
attempts (default 3). httpx itself has no retry primitive so we do it here.
"""

from __future__ import annotations

import base64
import logging
import os
import random
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx

from agent.tools.openemr_fhir import OpenEMRNotConfigured

__all__ = ["OpenEmrFhirWriter", "OpenEMRNotConfigured"]

_LOG = logging.getLogger(__name__)


# Scopes: writes per ADR-006 plus Observation.read so OpenEMR can perform the
# server-side lookup that ``If-None-Exist`` triggers without rejecting on
# insufficient_scope. See ADR-006 "Deviations".
_DEFAULT_SCOPES = " ".join((
    "system/DocumentReference.write",
    "system/Observation.read",
    "system/Observation.write",
    "system/QuestionnaireResponse.write",
))

_DEFAULT_TIMEOUT_SECONDS = 30.0
_DEFAULT_MAX_RETRIES = 3
_TOKEN_REFRESH_FRACTION = 0.8  # refresh once 80% of TTL has elapsed
_RETRY_STATUS_CODES = {429, 500, 502, 503, 504}

# RFC 7523 client-assertion type for the OAuth2 token endpoint.
_JWT_ASSERTION_TYPE = (
    "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
)
# Per SMART on FHIR Backend Services, RS384 (or ES384) is recommended.
_JWT_ALGORITHM = "RS384"
# Lifetime of the client_assertion JWT itself; OpenEMR requires <= 5 min.
_JWT_ASSERTION_TTL_SECONDS = 240


def _site_id() -> str:
    return (os.environ.get("OPENEMR_SITE_ID") or "default").strip() or "default"


def _timeout_seconds() -> float:
    raw = (os.environ.get("OPENEMR_FHIR_TIMEOUT_SECONDS") or "").strip()
    if not raw:
        return _DEFAULT_TIMEOUT_SECONDS
    try:
        return max(1.0, float(raw))
    except ValueError:
        return _DEFAULT_TIMEOUT_SECONDS


def _max_retries() -> int:
    raw = (os.environ.get("OPENEMR_FHIR_MAX_RETRIES") or "").strip()
    if not raw:
        return _DEFAULT_MAX_RETRIES
    try:
        return max(0, int(raw))
    except ValueError:
        return _DEFAULT_MAX_RETRIES


def _backoff_delay(attempt: int) -> float:
    """Exponential backoff with jitter: 2**attempt seconds +/- 25%.

    ``attempt`` is 0-indexed: 0 -> ~1s, 1 -> ~2s, 2 -> ~4s.
    """
    base = float(2 ** attempt)
    jitter = base * 0.25 * (random.random() * 2 - 1)
    return max(0.0, base + jitter)


class OpenEmrFhirWriter:
    """Sync OpenEMR FHIR R4 write client. See module docstring."""

    def __init__(
        self,
        *,
        base_url: str,
        client_id: str,
        client_secret: str | None = None,
        private_key_pem: bytes | None = None,
        private_key_path: str | os.PathLike[str] | None = None,
        key_id: str | None = None,
        site_id: str | None = None,
        scopes: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        if not (base_url and client_id):
            raise OpenEMRNotConfigured(
                "OpenEmrFhirWriter requires base_url and client_id"
            )

        # Resolve private-key bytes if supplied (path takes priority over inline
        # bytes only in the sense that path expands, but they are mutually
        # exclusive in normal usage).
        pem: bytes | None = private_key_pem
        if pem is None and private_key_path:
            try:
                with open(private_key_path, "rb") as fh:
                    pem = fh.read()
            except OSError as exc:
                raise OpenEMRNotConfigured(
                    f"Could not read private key at {private_key_path}: {exc}"
                ) from exc

        if pem is None and not client_secret:
            raise OpenEMRNotConfigured(
                "OpenEmrFhirWriter needs either a private key (for SMART "
                "Backend Services / system scopes) or a client_secret "
                "(for legacy patient-scope clients)."
            )

        self._base_url = base_url.rstrip("/")
        self._client_id = client_id
        self._client_secret = client_secret
        self._private_key_pem = pem
        self._key_id = key_id
        self._site_id = (site_id or _site_id()).strip() or "default"
        self._scopes = (scopes or _DEFAULT_SCOPES).strip() or _DEFAULT_SCOPES
        self._timeout = timeout_seconds if timeout_seconds is not None else _timeout_seconds()
        self._max_retries = max_retries if max_retries is not None else _max_retries()
        # Inject a client for tests (e.g. via httpx.MockTransport). When None,
        # we lazily create one per call to keep the surface simple.
        self._client = client
        # Per-instance token cache. Module-global would be unsafe given the
        # read-side module already owns one with different scopes.
        self._token_lock = threading.Lock()
        self._token: str | None = None
        self._token_expires_at: float = 0.0  # time.monotonic() seconds

    # -- factory ----------------------------------------------------------

    @classmethod
    def from_env(cls) -> "OpenEmrFhirWriter":
        """Build from environment, raising ``OpenEMRNotConfigured`` if missing.

        Resolution order:
          1. base_url + client_id are required.
          2. If OPENEMR_FHIR_PRIVATE_KEY_PATH is set, load the PEM and use
             JWT client assertion. (Required for system/* scopes.)
          3. Else if OPENEMR_FHIR_CLIENT_SECRET is set, use the legacy
             form-encoded client_secret flow.
          4. Else raise OpenEMRNotConfigured.
        """
        base = (os.environ.get("OPENEMR_BASE_URL") or "").rstrip("/")
        cid = (os.environ.get("OPENEMR_FHIR_CLIENT_ID") or "").strip()
        if not (base and cid):
            raise OpenEMRNotConfigured(
                "Set OPENEMR_BASE_URL and OPENEMR_FHIR_CLIENT_ID to enable "
                "OpenEMR FHIR writes."
            )
        key_path = (
            os.environ.get("OPENEMR_FHIR_PRIVATE_KEY_PATH") or ""
        ).strip()
        secret = (os.environ.get("OPENEMR_FHIR_CLIENT_SECRET") or "").strip()
        if not key_path and not secret:
            raise OpenEMRNotConfigured(
                "Set OPENEMR_FHIR_PRIVATE_KEY_PATH (preferred — required for "
                "system/* scopes) or OPENEMR_FHIR_CLIENT_SECRET (fallback for "
                "patient/* scope clients)."
            )
        kid = (os.environ.get("OPENEMR_FHIR_KEY_ID") or "").strip() or None
        scopes_override = (
            os.environ.get("OPENEMR_FHIR_SCOPES") or ""
        ).strip() or None
        return cls(
            base_url=base,
            client_id=cid,
            client_secret=secret or None,
            private_key_path=key_path or None,
            key_id=kid,
            scopes=scopes_override,
        )

    # -- internals --------------------------------------------------------

    def _http(self) -> httpx.Client:
        """Return the injected client or a fresh one with our timeout."""
        if self._client is not None:
            return self._client
        return httpx.Client(timeout=self._timeout)

    def _token_url(self) -> str:
        return f"{self._base_url}/oauth2/{self._site_id}/token"

    def _fhir_url(self, path: str) -> str:
        return f"{self._base_url}/apis/{self._site_id}/fhir/{path.lstrip('/')}"

    @property
    def _uses_jwt_assertion(self) -> bool:
        return self._private_key_pem is not None

    def _build_client_assertion(self, *, now: int | None = None) -> str:
        """Build and sign a SMART Backend Services client_assertion JWT.

        Claims per RFC 7523 + SMART on FHIR:
          iss = sub = client_id
          aud = token endpoint URL
          jti = unique uuid (mitigates replay)
          iat = now
          exp = now + _JWT_ASSERTION_TTL_SECONDS

        Algorithm: RS384. Header includes ``kid`` if configured; many
        OpenEMR builds require kid to match the JWKS we registered.
        """
        if self._private_key_pem is None:
            raise RuntimeError("JWT assertion requested without a private key")
        # Local import so the module loads without PyJWT/cryptography for the
        # client_secret-only path.
        import jwt  # type: ignore[import-untyped]

        if now is None:
            now = int(datetime.now(timezone.utc).timestamp())
        claims = {
            "iss": self._client_id,
            "sub": self._client_id,
            "aud": self._token_url(),
            "jti": uuid.uuid4().hex,
            "iat": now,
            "exp": now + _JWT_ASSERTION_TTL_SECONDS,
        }
        headers: dict[str, Any] = {"alg": _JWT_ALGORITHM, "typ": "JWT"}
        if self._key_id:
            headers["kid"] = self._key_id
        return jwt.encode(
            claims, self._private_key_pem, algorithm=_JWT_ALGORITHM,
            headers=headers,
        )

    def _token_request_body(self) -> dict[str, str]:
        """Form body for the OAuth2 token request.

        - With a private key: ``grant_type`` + ``client_assertion_type`` +
          ``client_assertion`` + ``scope``. ``client_id`` is **not** sent
          here per SMART Backend Services (it's inside the assertion).
        - Without: legacy ``client_id`` + ``client_secret`` + ``scope``.
        """
        if self._uses_jwt_assertion:
            return {
                "grant_type": "client_credentials",
                "client_assertion_type": _JWT_ASSERTION_TYPE,
                "client_assertion": self._build_client_assertion(),
                "scope": self._scopes,
            }
        assert self._client_secret is not None  # checked in __init__
        return {
            "grant_type": "client_credentials",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "scope": self._scopes,
        }

    def _get_access_token(self) -> str:
        """Return a cached or freshly-fetched OAuth2 access token.

        Refresh proactively at 80% of advertised TTL (ADR-006).
        """
        with self._token_lock:
            now = time.monotonic()
            if self._token and now < self._token_expires_at:
                return self._token

            client = self._http()
            should_close = self._client is None
            try:
                resp = client.post(
                    self._token_url(),
                    data=self._token_request_body(),
                    timeout=self._timeout,
                )
            finally:
                if should_close:
                    client.close()

            if resp.status_code != 200:
                raise OpenEMRNotConfigured(
                    f"OAuth token endpoint returned {resp.status_code}: "
                    f"{resp.text[:300]!r}"
                )
            data = resp.json()
            access_token = data.get("access_token")
            expires_in = int(data.get("expires_in", 300) or 300)
            if not access_token:
                raise OpenEMRNotConfigured(
                    "OAuth token endpoint response missing access_token"
                )
            self._token = str(access_token)
            self._token_expires_at = now + expires_in * _TOKEN_REFRESH_FRACTION
            _LOG.info(
                "openemr_fhir_writer_token_refreshed auth=%s expires_in=%d "
                "refresh_at=+%.0fs",
                "jwt" if self._uses_jwt_assertion else "secret",
                expires_in, expires_in * _TOKEN_REFRESH_FRACTION,
            )
            return self._token

    def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: Any = None,
    ) -> httpx.Response:
        """Authenticated FHIR request with retry on 429/5xx.

        Returns the final ``httpx.Response``. Caller decides what to do with
        non-2xx (e.g. ``If-None-Exist`` returns 200 on hit, 201 on create).
        """
        token = self._get_access_token()
        merged_headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/fhir+json",
        }
        if headers:
            merged_headers.update(headers)
        if json_body is not None:
            merged_headers.setdefault("Content-Type", "application/fhir+json")

        last_response: httpx.Response | None = None
        attempts = self._max_retries + 1
        for attempt in range(attempts):
            client = self._http()
            should_close = self._client is None
            try:
                resp = client.request(
                    method,
                    url,
                    headers=merged_headers,
                    json=json_body,
                    timeout=self._timeout,
                )
            finally:
                if should_close:
                    client.close()
            last_response = resp
            if resp.status_code not in _RETRY_STATUS_CODES:
                return resp
            if attempt == attempts - 1:
                # Out of retries; return the last response so the caller can
                # raise with the right context.
                return resp
            delay = _backoff_delay(attempt)
            _LOG.warning(
                "openemr_fhir_writer_retry method=%s url=%s status=%d attempt=%d/%d sleep=%.2fs",
                method, url, resp.status_code, attempt + 1, attempts, delay,
            )
            time.sleep(delay)
        # Unreachable, but keeps mypy happy.
        assert last_response is not None
        return last_response

    @staticmethod
    def _resource_id_from_response(
        resp: httpx.Response, *, resource_type: str,
    ) -> str:
        """Parse the new resource id from a FHIR POST response.

        OpenEMR returns the canonical id either in the ``Location`` header
        or in the response body's ``id`` field. We accept either, with
        ``If-None-Exist`` behaviour:

        - 201 Created -> Location: <base>/<Resource>/<id>
        - 200 OK with body -> existing resource (idempotent hit) -> body.id
        - 200 OK on a Bundle search -> body.entry[0].resource.id

        Returns the bare id (e.g. ``"abc123"``), prefixed by resource type
        (e.g. ``"Observation/abc123"``) so callers can use it as a FHIR
        reference directly.
        """
        location = resp.headers.get("Location") or resp.headers.get("location")
        if location:
            # Location may be absolute or relative. Take the last two segments
            # and trust the resource type; bail to body parsing if format is odd.
            parts = location.rstrip("/").split("/")
            if len(parts) >= 2 and parts[-2] == resource_type:
                return f"{resource_type}/{parts[-1]}"

        try:
            body = resp.json()
        except ValueError:
            body = {}

        if isinstance(body, dict):
            if body.get("resourceType") == resource_type and body.get("id"):
                return f"{resource_type}/{body['id']}"
            # Bundle response (idempotent hit on search)
            if body.get("resourceType") == "Bundle":
                entries = body.get("entry") or []
                if entries:
                    res = (entries[0] or {}).get("resource") or {}
                    if res.get("id"):
                        return f"{resource_type}/{res['id']}"

        raise RuntimeError(
            f"Could not extract {resource_type} id from response "
            f"(status={resp.status_code}, location={location!r})"
        )

    # -- public API (FhirClientProtocol) ----------------------------------

    def upload_document_reference(
        self,
        *,
        patient_id: str,
        file_bytes: bytes,
        content_type: str,
        title: str,
    ) -> str:
        """POST ``DocumentReference`` with inline base64 attachment.

        Patient reference is ``patient_id`` as-is if already prefixed with
        ``Patient/``, else prefixed.
        """
        subject_ref = patient_id if patient_id.startswith("Patient/") \
            else f"Patient/{patient_id}"
        payload = {
            "resourceType": "DocumentReference",
            "status": "current",
            "type": {"text": title},
            "subject": {"reference": subject_ref},
            "content": [{
                "attachment": {
                    "contentType": content_type,
                    "title": title,
                    "data": base64.b64encode(file_bytes).decode("ascii"),
                },
            }],
        }
        resp = self._request(
            "POST",
            self._fhir_url("DocumentReference"),
            json_body=payload,
        )
        if resp.status_code not in (200, 201):
            raise RuntimeError(
                f"DocumentReference create failed: {resp.status_code} "
                f"{resp.text[:200]!r}"
            )
        return self._resource_id_from_response(resp, resource_type="DocumentReference")

    def create_observation(
        self,
        *,
        patient_id: str,
        observation_payload: dict,
    ) -> str:
        """POST one ``Observation``. Idempotent on (subject, code, date)."""
        if_none_exist = self._observation_if_none_exist(observation_payload, patient_id)
        headers = {"If-None-Exist": if_none_exist} if if_none_exist else {}
        resp = self._request(
            "POST",
            self._fhir_url("Observation"),
            headers=headers,
            json_body=observation_payload,
        )
        if resp.status_code not in (200, 201):
            raise RuntimeError(
                f"Observation create failed: {resp.status_code} "
                f"{resp.text[:200]!r}"
            )
        return self._resource_id_from_response(resp, resource_type="Observation")

    def create_questionnaire_response(
        self,
        *,
        patient_id: str,
        payload: dict,
    ) -> str:
        """POST one ``QuestionnaireResponse``."""
        resp = self._request(
            "POST",
            self._fhir_url("QuestionnaireResponse"),
            json_body=payload,
        )
        if resp.status_code not in (200, 201):
            raise RuntimeError(
                f"QuestionnaireResponse create failed: {resp.status_code} "
                f"{resp.text[:200]!r}"
            )
        return self._resource_id_from_response(
            resp, resource_type="QuestionnaireResponse",
        )

    # -- helpers ----------------------------------------------------------

    @staticmethod
    def _observation_if_none_exist(
        payload: dict, patient_id: str,
    ) -> str | None:
        """Build the ``If-None-Exist`` query string for an Observation POST.

        Uses ``subject``, ``code:text``, and ``date`` fields from the payload
        (not the bare ``patient_id`` arg) so the format matches whatever the
        orchestrator wrote into the resource. Returns ``None`` if the payload
        lacks the keys we need to dedup on.
        """
        subject = (payload.get("subject") or {}).get("reference")
        if not subject:
            subject = patient_id if patient_id.startswith("Patient/") \
                else f"Patient/{patient_id}"
        code_text = (payload.get("code") or {}).get("text")
        effective = payload.get("effectiveDateTime")
        if not (subject and code_text and effective):
            return None
        # FHIR search uses URL-encoded values, but OpenEMR's If-None-Exist
        # parser is permissive enough to accept the raw string for our
        # short, ASCII test names. If we ever store unicode we'd urlencode.
        return (
            f"subject={subject}"
            f"&code:text={code_text}"
            f"&date={effective}"
        )
