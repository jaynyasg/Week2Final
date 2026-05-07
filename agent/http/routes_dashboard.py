"""Patient-dashboard BFF routes (Surprise + Ambitious challenge tracks).

This module is a thin OAuth proxy ("backend-for-frontend") that lets the
patient-dashboard SPA at ``patient-dashboard/`` consume OpenEMR's FHIR
read API without ever holding an access token in the browser. Per
ADR-006 2026-05-06 amendment + 2026-05-06 dashboard-readiness probe, the
deployed OpenEMR build does NOT support public PKCE clients
(``token_endpoint_auth_methods_supported = [client_secret_post]``), so a
direct-SPA flow is impossible; the BFF holds the client secret and the
SPA only sees an httpOnly session cookie.

R5 / R10 / R12 / R14 compliance:
- R5: OAuth2 / OIDC against the deployment trust boundary (OpenEMR).
- R10: No OpenEMR PHP changes; consumes existing FHIR REST surfaces;
  plan §Key Technical Decisions explicitly allows "thin OAuth proxy
  with no appointment shadow store" — that's exactly this module.
- R12: User logs in via OpenEMR's own /oauth2/default/authorize page,
  so legacy PHP session is established alongside the SPA session →
  hybrid nav links to legacy OpenEMR work without a second login.
- R14: user/* scopes give clinician multi-patient context.

Routes:
    GET  /dashboard/auth/login        -> 302 to OpenEMR authorize
    GET  /dashboard/auth/callback     -> exchange code, set session, 302 to SPA
    GET  /dashboard/api/me            -> {sub, name, fhirUser, scope}
    GET  /dashboard/api/fhir/{path}   -> proxy GET to FHIR with bearer
    POST /dashboard/auth/logout       -> clear session
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.parse
from typing import Any

import httpx
from fastapi import APIRouter, Cookie, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

# ---------------------------------------------------------------------------
# Config (env-driven; resolved per-request to allow late-binding in tests).
# ---------------------------------------------------------------------------

_SITE = "default"
_LOGIN_COOKIE = "dashboard_login_state"
_SESSION_COOKIE = "dashboard_session"
_LOGIN_COOKIE_TTL = 600  # 10 min for the login flow
_DEFAULT_SESSION_TTL = 3600  # 1h, refreshed via OAuth refresh_token
_DEFAULT_SPA_RETURN = "/dashboard/"


def _cfg() -> dict[str, str]:
    base = (os.environ.get("OPENEMR_BASE_URL") or "").rstrip("/")
    return {
        "openemr_base": base,
        "authorize": f"{base}/oauth2/{_SITE}/authorize",
        "token": f"{base}/oauth2/{_SITE}/token",
        "logout": f"{base}/oauth2/{_SITE}/logout",
        "fhir_base": f"{base}/apis/{_SITE}/fhir",
        "client_id": (os.environ.get("OPENEMR_DASHBOARD_OIDC_CLIENT_ID") or "").strip(),
        "client_secret": (
            os.environ.get("OPENEMR_DASHBOARD_OIDC_CLIENT_SECRET") or ""
        ).strip(),
        "callback": (
            os.environ.get("OPENEMR_DASHBOARD_REDIRECT_URI")
            or "http://localhost:8000/dashboard/auth/callback"
        ).strip(),
        "spa_return": (
            os.environ.get("OPENEMR_DASHBOARD_SPA_RETURN") or _DEFAULT_SPA_RETURN
        ).strip(),
        "scope": (
            os.environ.get("OPENEMR_DASHBOARD_OIDC_SCOPE")
            or "openid offline_access fhirUser launch "
            "user/Patient.read user/Appointment.read user/Condition.read "
            "user/AllergyIntolerance.read user/MedicationRequest.read "
            "user/CareTeam.read user/Practitioner.read user/Observation.read "
            "user/DocumentReference.read user/Encounter.read"
        ).strip(),
        "cookie_secret": (
            os.environ.get("OPENEMR_DASHBOARD_COOKIE_SECRET")
            or "dev-only-replace-me"
        ).strip(),
        "secure_cookie": (os.environ.get("OPENEMR_DASHBOARD_SECURE_COOKIES") or "")
        .strip()
        .lower()
        in {"1", "true", "yes"},
    }


# ---------------------------------------------------------------------------
# Signed-cookie helpers (HMAC-SHA256). In-memory session keyed by cookie sid.
# Single-process only; documented upgrade path: move to Redis for multi-instance.
# ---------------------------------------------------------------------------

_SESSIONS: dict[str, dict[str, Any]] = {}


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _b64u_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _sign(value: str, secret: str) -> str:
    mac = hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256)
    return f"{value}.{_b64u(mac.digest())}"


def _verify_signed(token: str, secret: str) -> str | None:
    try:
        value, sig = token.rsplit(".", 1)
    except ValueError:
        return None
    mac = hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256)
    if not hmac.compare_digest(_b64u(mac.digest()), sig):
        return None
    return value


def _set_signed_cookie(
    resp: Response, name: str, value: str, *, ttl: int, secret: str, secure: bool
) -> None:
    resp.set_cookie(
        key=name,
        value=_sign(value, secret),
        max_age=ttl,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/dashboard",
    )


def _clear_cookie(resp: Response, name: str, secure: bool) -> None:
    resp.delete_cookie(key=name, path="/dashboard", samesite="lax", secure=secure)


def _read_signed_cookie(raw: str | None, secret: str) -> str | None:
    if not raw:
        return None
    return _verify_signed(raw, secret)


def _pkce_pair() -> tuple[str, str]:
    verifier = _b64u(secrets.token_bytes(32))
    challenge = _b64u(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def _decode_jwt_payload(jwt: str) -> dict[str, Any]:
    """Decode the payload of a JWT without verifying signature.

    Signature verification is a TODO (use the OpenEMR jwks_uri); for the
    demo we trust the token came over TLS from OpenEMR's /token endpoint.
    """
    try:
        _, payload, _ = jwt.split(".", 2)
    except ValueError:
        return {}
    try:
        return json.loads(_b64u_decode(payload).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/auth/login")
async def auth_login(request: Request, return_to: str | None = None) -> Response:
    cfg = _cfg()
    if not cfg["client_id"]:
        raise HTTPException(500, "OPENEMR_DASHBOARD_OIDC_CLIENT_ID is not configured")
    state = _b64u(secrets.token_bytes(16))
    nonce = _b64u(secrets.token_bytes(16))
    verifier, challenge = _pkce_pair()
    login_blob = json.dumps(
        {
            "state": state,
            "nonce": nonce,
            "verifier": verifier,
            "return_to": return_to or cfg["spa_return"],
            "ts": int(time.time()),
        }
    )
    params = {
        "response_type": "code",
        "client_id": cfg["client_id"],
        "redirect_uri": cfg["callback"],
        "scope": cfg["scope"],
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    url = f"{cfg['authorize']}?{urllib.parse.urlencode(params)}"
    resp = RedirectResponse(url=url, status_code=302)
    _set_signed_cookie(
        resp,
        _LOGIN_COOKIE,
        login_blob,
        ttl=_LOGIN_COOKIE_TTL,
        secret=cfg["cookie_secret"],
        secure=cfg["secure_cookie"],
    )
    return resp


@router.get("/auth/callback")
async def auth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> Response:
    cfg = _cfg()
    if error:
        raise HTTPException(
            400, f"OAuth error from OpenEMR: {error} {error_description or ''}".strip()
        )
    if not code or not state:
        raise HTTPException(400, "Missing code/state in callback")
    raw_login = request.cookies.get(_LOGIN_COOKIE)
    blob = _read_signed_cookie(raw_login, cfg["cookie_secret"])
    if not blob:
        raise HTTPException(400, "Login state cookie missing or invalid")
    try:
        login_state = json.loads(blob)
    except json.JSONDecodeError as exc:
        raise HTTPException(400, f"Login state cookie unparseable: {exc!r}") from exc
    if not hmac.compare_digest(login_state.get("state", ""), state):
        raise HTTPException(400, "OAuth state mismatch")

    token_payload = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": cfg["callback"],
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
        "code_verifier": login_state["verifier"],
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            cfg["token"],
            data=token_payload,
            headers={"Accept": "application/json"},
        )
    if r.status_code != 200:
        raise HTTPException(502, f"Token exchange failed: {r.status_code} {r.text[:400]}")
    tokens = r.json()
    access = tokens.get("access_token")
    refresh = tokens.get("refresh_token")
    id_token = tokens.get("id_token")
    expires_in = int(tokens.get("expires_in") or _DEFAULT_SESSION_TTL)
    if not access:
        raise HTTPException(502, "Token response missing access_token")

    claims = _decode_jwt_payload(id_token or "")
    sid = _b64u(secrets.token_bytes(24))
    _SESSIONS[sid] = {
        "access_token": access,
        "refresh_token": refresh,
        "expires_at": int(time.time()) + expires_in,
        "claims": claims,
        "scope": tokens.get("scope") or cfg["scope"],
    }

    return_to = login_state.get("return_to") or cfg["spa_return"]
    resp = RedirectResponse(url=return_to, status_code=302)
    _set_signed_cookie(
        resp,
        _SESSION_COOKIE,
        sid,
        ttl=expires_in,
        secret=cfg["cookie_secret"],
        secure=cfg["secure_cookie"],
    )
    _clear_cookie(resp, _LOGIN_COOKIE, secure=cfg["secure_cookie"])
    return resp


def _load_session(
    raw_cookie: str | None, cookie_secret: str
) -> tuple[str, dict[str, Any]] | None:
    sid = _read_signed_cookie(raw_cookie, cookie_secret)
    if not sid:
        return None
    sess = _SESSIONS.get(sid)
    if not sess:
        return None
    return sid, sess


@router.get("/api/me")
async def api_me(
    dashboard_session: str | None = Cookie(default=None, alias=_SESSION_COOKIE),
) -> JSONResponse:
    cfg = _cfg()
    found = _load_session(dashboard_session, cfg["cookie_secret"])
    if not found:
        raise HTTPException(401, "Not authenticated")
    _, sess = found
    claims = sess.get("claims") or {}
    return JSONResponse(
        {
            "sub": claims.get("sub"),
            "fhirUser": claims.get("fhirUser"),
            "name": claims.get("name") or claims.get("given_name"),
            "email": claims.get("email"),
            "scope": sess.get("scope"),
            "expires_at": sess.get("expires_at"),
        }
    )


async def _refresh_if_needed(sid: str, sess: dict[str, Any]) -> dict[str, Any]:
    cfg = _cfg()
    if int(time.time()) < sess.get("expires_at", 0) - 30:
        return sess
    refresh = sess.get("refresh_token")
    if not refresh:
        return sess
    payload = {
        "grant_type": "refresh_token",
        "refresh_token": refresh,
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(cfg["token"], data=payload)
    if r.status_code == 200:
        tokens = r.json()
        sess["access_token"] = tokens.get("access_token") or sess["access_token"]
        sess["refresh_token"] = tokens.get("refresh_token") or sess.get("refresh_token")
        sess["expires_at"] = int(time.time()) + int(
            tokens.get("expires_in") or _DEFAULT_SESSION_TTL
        )
        _SESSIONS[sid] = sess
    return sess


@router.get("/api/fhir/{path:path}")
async def api_fhir_proxy(
    path: str,
    request: Request,
    dashboard_session: str | None = Cookie(default=None, alias=_SESSION_COOKIE),
) -> Response:
    cfg = _cfg()
    found = _load_session(dashboard_session, cfg["cookie_secret"])
    if not found:
        raise HTTPException(401, "Not authenticated")
    sid, sess = found
    sess = await _refresh_if_needed(sid, sess)
    qs = urllib.parse.urlencode(list(request.query_params.multi_items()))
    upstream = f"{cfg['fhir_base']}/{path}"
    if qs:
        upstream = f"{upstream}?{qs}"
    headers = {
        "Authorization": f"Bearer {sess['access_token']}",
        "Accept": "application/fhir+json, application/json",
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(upstream, headers=headers)
    return Response(
        content=r.content,
        status_code=r.status_code,
        media_type=r.headers.get("content-type", "application/json"),
    )


@router.post("/auth/logout")
async def auth_logout(
    dashboard_session: str | None = Cookie(default=None, alias=_SESSION_COOKIE),
) -> Response:
    cfg = _cfg()
    found = _load_session(dashboard_session, cfg["cookie_secret"])
    if found:
        sid, _ = found
        _SESSIONS.pop(sid, None)
    resp = JSONResponse({"status": "ok"})
    _clear_cookie(resp, _SESSION_COOKIE, secure=cfg["secure_cookie"])
    return resp
