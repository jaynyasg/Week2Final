"""
Unit tests for OpenEmrFhirWriter (agent/tools/openemr_fhir_writer.py).

We use httpx.MockTransport to stub the OAuth token endpoint and the FHIR
write endpoints so the tests run offline and deterministically.

Coverage:
  - from_env: missing env vars -> OpenEMRNotConfigured; full env -> instance
  - token cache: fetched once, reused within TTL, refreshed past 80% TTL
  - upload_document_reference: payload shape (inline base64), Patient ref
    normalization, returned id format
  - create_observation: If-None-Exist header keyed on (subject, code, date),
    skipped when payload missing fields
  - create_questionnaire_response: posts payload, returns id
  - retry: 429 -> 200 succeeds, 500 -> 500 -> 200 succeeds, all-429 returns
    the last response and we raise RuntimeError
  - id parsing: from Location header AND from response body
  - default scope string includes required system scopes
"""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest

from agent.tools.openemr_fhir_writer import (
    OpenEMRNotConfigured,
    OpenEmrFhirWriter,
    _DEFAULT_SCOPES,
)


# --------------------------------------------------------------------------- #
# Test transport: records every request, dispatches via a per-test handler
# --------------------------------------------------------------------------- #


class _RecordingHandler:
    """httpx MockTransport handler that records calls and routes by URL."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.token_responses: list[httpx.Response] = []
        self.fhir_responses: dict[str, list[httpx.Response]] = {}
        # Optional generic catch-all
        self.default_response: httpx.Response | None = None

    def queue_token_response(self, *, access_token: str = "tok-abc",
                              expires_in: int = 300, status: int = 200) -> None:
        body = {"access_token": access_token, "expires_in": expires_in,
                "token_type": "Bearer"}
        self.token_responses.append(
            httpx.Response(status, json=body)
        )

    def queue_fhir_response(self, resource: str, response: httpx.Response) -> None:
        self.fhir_responses.setdefault(resource, []).append(response)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if "/oauth2/" in url and url.endswith("/token"):
            if not self.token_responses:
                raise AssertionError(f"Unexpected token request: {url}")
            return self.token_responses.pop(0)
        # Match by trailing /<Resource> segment
        for resource, queue in self.fhir_responses.items():
            if url.rstrip("/").endswith(f"/{resource}") and queue:
                return queue.pop(0)
        if self.default_response is not None:
            return self.default_response
        raise AssertionError(f"No queued response for {request.method} {url}")


def _writer_with_handler(handler: _RecordingHandler, **overrides: Any) -> OpenEmrFhirWriter:
    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport, timeout=5.0)
    kwargs: dict[str, Any] = dict(
        base_url="https://emr.example.com",
        client_id="cid",
        client_secret="csec",
        site_id="default",
        max_retries=3,
        client=client,
    )
    kwargs.update(overrides)
    return OpenEmrFhirWriter(**kwargs)


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch):
    """Skip retry backoff sleeps so tests stay fast."""
    monkeypatch.setattr("time.sleep", lambda *_a, **_k: None)


# --------------------------------------------------------------------------- #
# from_env / configuration
# --------------------------------------------------------------------------- #


class TestFromEnv:
    def test_missing_env_raises(self, monkeypatch):
        for k in ("OPENEMR_BASE_URL", "OPENEMR_FHIR_CLIENT_ID",
                  "OPENEMR_FHIR_CLIENT_SECRET"):
            monkeypatch.delenv(k, raising=False)
        with pytest.raises(OpenEMRNotConfigured):
            OpenEmrFhirWriter.from_env()

    def test_partial_env_raises(self, monkeypatch):
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com")
        monkeypatch.delenv("OPENEMR_FHIR_CLIENT_ID", raising=False)
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_SECRET", "csec")
        with pytest.raises(OpenEMRNotConfigured):
            OpenEmrFhirWriter.from_env()

    def test_full_env_builds_instance(self, monkeypatch):
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com/")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_SECRET", "csec")
        w = OpenEmrFhirWriter.from_env()
        # Trailing slash stripped
        assert w._base_url == "https://emr.example.com"
        assert w._client_id == "cid"
        assert w._client_secret == "csec"

    def test_constructor_rejects_blank_values(self):
        with pytest.raises(OpenEMRNotConfigured):
            OpenEmrFhirWriter(base_url="", client_id="cid", client_secret="csec")
        with pytest.raises(OpenEMRNotConfigured):
            OpenEmrFhirWriter(base_url="https://x", client_id="", client_secret="csec")
        with pytest.raises(OpenEMRNotConfigured):
            OpenEmrFhirWriter(base_url="https://x", client_id="cid", client_secret="")


class TestScopes:
    def test_default_scopes_include_required(self):
        for scope in (
            "system/DocumentReference.write",
            "system/Observation.read",
            "system/Observation.write",
            "system/QuestionnaireResponse.write",
        ):
            assert scope in _DEFAULT_SCOPES


# --------------------------------------------------------------------------- #
# Token fetching + caching
# --------------------------------------------------------------------------- #


class TestTokenCache:
    def test_token_fetched_once_and_cached(self):
        h = _RecordingHandler()
        h.queue_token_response(access_token="tok-1", expires_in=300)
        # Two FHIR calls should not trigger a second token fetch.
        h.queue_fhir_response(
            "DocumentReference",
            httpx.Response(201, json={"resourceType": "DocumentReference",
                                      "id": "doc-1"}),
        )
        h.queue_fhir_response(
            "DocumentReference",
            httpx.Response(201, json={"resourceType": "DocumentReference",
                                      "id": "doc-2"}),
        )
        w = _writer_with_handler(h)
        w.upload_document_reference(
            patient_id="123", file_bytes=b"a", content_type="application/pdf",
            title="t1",
        )
        w.upload_document_reference(
            patient_id="123", file_bytes=b"b", content_type="application/pdf",
            title="t2",
        )
        token_calls = [r for r in h.requests if str(r.url).endswith("/token")]
        assert len(token_calls) == 1

    def test_token_form_payload_includes_scope_and_grant(self):
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response(
            "DocumentReference",
            httpx.Response(201, json={"resourceType": "DocumentReference",
                                      "id": "doc-1"}),
        )
        w = _writer_with_handler(h)
        w.upload_document_reference(
            patient_id="123", file_bytes=b"a", content_type="application/pdf",
            title="t1",
        )
        token_req = next(r for r in h.requests if str(r.url).endswith("/token"))
        body = token_req.content.decode()
        assert "grant_type=client_credentials" in body
        assert "client_id=cid" in body
        assert "client_secret=csec" in body
        assert "scope=" in body
        # The scope param should include at least one write scope (URL-encoded)
        assert "DocumentReference.write" in body.replace("%2F", "/")

    def test_token_url_uses_site_id(self):
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response(
            "DocumentReference",
            httpx.Response(201, json={"resourceType": "DocumentReference",
                                      "id": "doc-1"}),
        )
        w = _writer_with_handler(h, site_id="mysite")
        w.upload_document_reference(
            patient_id="123", file_bytes=b"a", content_type="application/pdf",
            title="t1",
        )
        token_req = next(r for r in h.requests if str(r.url).endswith("/token"))
        assert "/oauth2/mysite/token" in str(token_req.url)

    def test_token_endpoint_failure_raises_not_configured(self):
        h = _RecordingHandler()
        h.token_responses.append(httpx.Response(401, text="bad creds"))
        w = _writer_with_handler(h)
        with pytest.raises(OpenEMRNotConfigured):
            w.upload_document_reference(
                patient_id="123", file_bytes=b"a", content_type="application/pdf",
                title="t1",
            )

    def test_token_response_missing_access_token_raises(self):
        h = _RecordingHandler()
        h.token_responses.append(httpx.Response(200, json={"expires_in": 300}))
        w = _writer_with_handler(h)
        with pytest.raises(OpenEMRNotConfigured):
            w.upload_document_reference(
                patient_id="123", file_bytes=b"a", content_type="application/pdf",
                title="t1",
            )

    def test_expired_token_triggers_refresh(self):
        h = _RecordingHandler()
        h.queue_token_response(access_token="tok-1", expires_in=300)
        h.queue_token_response(access_token="tok-2", expires_in=300)
        h.queue_fhir_response(
            "DocumentReference",
            httpx.Response(201, json={"resourceType": "DocumentReference",
                                      "id": "doc-1"}),
        )
        h.queue_fhir_response(
            "DocumentReference",
            httpx.Response(201, json={"resourceType": "DocumentReference",
                                      "id": "doc-2"}),
        )
        w = _writer_with_handler(h)
        w.upload_document_reference(
            patient_id="123", file_bytes=b"a", content_type="application/pdf",
            title="t1",
        )
        # Force expiry
        w._token_expires_at = 0.0
        w.upload_document_reference(
            patient_id="123", file_bytes=b"b", content_type="application/pdf",
            title="t2",
        )
        token_calls = [r for r in h.requests if str(r.url).endswith("/token")]
        assert len(token_calls) == 2
        # Second FHIR call uses the refreshed token
        fhir_calls = [r for r in h.requests if "/fhir/" in str(r.url)]
        assert fhir_calls[-1].headers["Authorization"] == "Bearer tok-2"


# --------------------------------------------------------------------------- #
# upload_document_reference
# --------------------------------------------------------------------------- #


class TestUploadDocumentReference:
    def _go(self, *, patient_id: str = "abc-uuid",
            file_bytes: bytes = b"hello",
            id_strategy: str = "body") -> tuple[str, _RecordingHandler]:
        h = _RecordingHandler()
        h.queue_token_response()
        if id_strategy == "body":
            resp = httpx.Response(
                201, json={"resourceType": "DocumentReference", "id": "dr-1"},
            )
        elif id_strategy == "location":
            resp = httpx.Response(
                201, headers={"Location": "https://emr/.../DocumentReference/dr-1"},
                json={},
            )
        else:
            raise ValueError(id_strategy)
        h.queue_fhir_response("DocumentReference", resp)
        w = _writer_with_handler(h)
        out = w.upload_document_reference(
            patient_id=patient_id, file_bytes=file_bytes,
            content_type="application/pdf", title="lab.pdf",
        )
        return out, h

    def test_returns_typed_reference(self):
        out, _ = self._go()
        assert out == "DocumentReference/dr-1"

    def test_payload_is_inline_base64(self):
        _, h = self._go(file_bytes=b"hello world")
        post = next(r for r in h.requests if "/fhir/DocumentReference" in str(r.url))
        body = json.loads(post.content)
        assert body["resourceType"] == "DocumentReference"
        attachment = body["content"][0]["attachment"]
        assert attachment["contentType"] == "application/pdf"
        assert base64.b64decode(attachment["data"]) == b"hello world"

    def test_patient_reference_prefixed_when_bare(self):
        _, h = self._go(patient_id="abc-uuid")
        post = next(r for r in h.requests if "/fhir/DocumentReference" in str(r.url))
        body = json.loads(post.content)
        assert body["subject"]["reference"] == "Patient/abc-uuid"

    def test_patient_reference_passthrough_when_already_prefixed(self):
        _, h = self._go(patient_id="Patient/abc-uuid")
        post = next(r for r in h.requests if "/fhir/DocumentReference" in str(r.url))
        body = json.loads(post.content)
        assert body["subject"]["reference"] == "Patient/abc-uuid"

    def test_id_from_location_header(self):
        out, _ = self._go(id_strategy="location")
        assert out == "DocumentReference/dr-1"

    def test_non_2xx_raises(self):
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response(
            "DocumentReference",
            httpx.Response(400, text="bad payload"),
        )
        w = _writer_with_handler(h)
        with pytest.raises(RuntimeError):
            w.upload_document_reference(
                patient_id="abc", file_bytes=b"x",
                content_type="application/pdf", title="t",
            )


# --------------------------------------------------------------------------- #
# create_observation
# --------------------------------------------------------------------------- #


def _obs_payload(*, with_full_dedup: bool = True) -> dict:
    payload = {
        "resourceType": "Observation",
        "status": "final",
        "category": [{"text": "laboratory"}],
        "subject": {"reference": "Patient/abc-uuid"},
    }
    if with_full_dedup:
        payload["code"] = {"text": "Glucose"}
        payload["effectiveDateTime"] = "2025-01-15"
    return payload


class TestCreateObservation:
    def test_sets_if_none_exist_header(self):
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response(
            "Observation",
            httpx.Response(201, json={"resourceType": "Observation", "id": "obs-1"}),
        )
        w = _writer_with_handler(h)
        out = w.create_observation(
            patient_id="abc-uuid", observation_payload=_obs_payload(),
        )
        assert out == "Observation/obs-1"
        post = next(r for r in h.requests if "/fhir/Observation" in str(r.url))
        ine = post.headers.get("If-None-Exist", "")
        assert "subject=Patient/abc-uuid" in ine
        assert "code:text=Glucose" in ine
        assert "date=2025-01-15" in ine

    def test_skips_if_none_exist_when_payload_incomplete(self):
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response(
            "Observation",
            httpx.Response(201, json={"resourceType": "Observation", "id": "obs-1"}),
        )
        w = _writer_with_handler(h)
        w.create_observation(
            patient_id="abc-uuid",
            observation_payload=_obs_payload(with_full_dedup=False),
        )
        post = next(r for r in h.requests if "/fhir/Observation" in str(r.url))
        assert "If-None-Exist" not in post.headers

    def test_idempotent_hit_returns_existing_id_from_bundle(self):
        h = _RecordingHandler()
        h.queue_token_response()
        # 200 OK with a Bundle search-result (idempotent hit)
        h.queue_fhir_response(
            "Observation",
            httpx.Response(200, json={
                "resourceType": "Bundle", "type": "searchset",
                "entry": [{"resource": {"resourceType": "Observation",
                                        "id": "preexisting-9"}}],
            }),
        )
        w = _writer_with_handler(h)
        out = w.create_observation(
            patient_id="abc", observation_payload=_obs_payload(),
        )
        assert out == "Observation/preexisting-9"

    def test_non_2xx_raises(self):
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response(
            "Observation", httpx.Response(422, text="bad shape"),
        )
        w = _writer_with_handler(h)
        with pytest.raises(RuntimeError):
            w.create_observation(
                patient_id="abc", observation_payload=_obs_payload(),
            )


# --------------------------------------------------------------------------- #
# create_questionnaire_response
# --------------------------------------------------------------------------- #


class TestCreateQuestionnaireResponse:
    def test_posts_payload_and_returns_id(self):
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response(
            "QuestionnaireResponse",
            httpx.Response(201, json={"resourceType": "QuestionnaireResponse",
                                      "id": "qr-1"}),
        )
        w = _writer_with_handler(h)
        payload = {"resourceType": "QuestionnaireResponse",
                   "status": "completed",
                   "subject": {"reference": "Patient/abc"},
                   "item": []}
        out = w.create_questionnaire_response(patient_id="abc", payload=payload)
        assert out == "QuestionnaireResponse/qr-1"
        post = next(r for r in h.requests
                    if "/fhir/QuestionnaireResponse" in str(r.url))
        body = json.loads(post.content)
        assert body == payload


# --------------------------------------------------------------------------- #
# Retry behaviour
# --------------------------------------------------------------------------- #


class TestRetry:
    def test_retries_on_429_then_success(self):
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response("Observation", httpx.Response(429, text="slow"))
        h.queue_fhir_response(
            "Observation",
            httpx.Response(201, json={"resourceType": "Observation",
                                      "id": "obs-1"}),
        )
        w = _writer_with_handler(h)
        out = w.create_observation(
            patient_id="abc", observation_payload=_obs_payload(),
        )
        assert out == "Observation/obs-1"
        obs_calls = [r for r in h.requests if "/fhir/Observation" in str(r.url)]
        assert len(obs_calls) == 2

    def test_retries_on_5xx_chain_then_success(self):
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response("Observation", httpx.Response(500, text="oops"))
        h.queue_fhir_response("Observation", httpx.Response(503, text="busy"))
        h.queue_fhir_response(
            "Observation",
            httpx.Response(201, json={"resourceType": "Observation",
                                      "id": "obs-1"}),
        )
        w = _writer_with_handler(h)
        out = w.create_observation(
            patient_id="abc", observation_payload=_obs_payload(),
        )
        assert out == "Observation/obs-1"
        obs_calls = [r for r in h.requests if "/fhir/Observation" in str(r.url)]
        assert len(obs_calls) == 3

    def test_retry_exhausted_raises(self):
        h = _RecordingHandler()
        h.queue_token_response()
        # max_retries=3 means attempts = 4
        for _ in range(4):
            h.queue_fhir_response("Observation",
                                  httpx.Response(503, text="busy"))
        w = _writer_with_handler(h)
        with pytest.raises(RuntimeError):
            w.create_observation(
                patient_id="abc", observation_payload=_obs_payload(),
            )
        obs_calls = [r for r in h.requests if "/fhir/Observation" in str(r.url)]
        assert len(obs_calls) == 4

    def test_4xx_other_than_429_does_not_retry(self):
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response("Observation",
                              httpx.Response(400, text="bad"))
        w = _writer_with_handler(h)
        with pytest.raises(RuntimeError):
            w.create_observation(
                patient_id="abc", observation_payload=_obs_payload(),
            )
        obs_calls = [r for r in h.requests if "/fhir/Observation" in str(r.url)]
        assert len(obs_calls) == 1


# --------------------------------------------------------------------------- #
# Resource-id parser edge cases
# --------------------------------------------------------------------------- #


class TestResourceIdParsing:
    def test_unparseable_response_raises(self):
        h = _RecordingHandler()
        h.queue_token_response()
        # 201 but body lacks id and no Location header
        h.queue_fhir_response(
            "Observation", httpx.Response(201, json={"foo": "bar"}),
        )
        w = _writer_with_handler(h)
        with pytest.raises(RuntimeError):
            w.create_observation(
                patient_id="abc", observation_payload=_obs_payload(),
            )

    def test_location_with_trailing_slash(self):
        # Helper directly so we don't have to round-trip a request
        from agent.tools.openemr_fhir_writer import OpenEmrFhirWriter

        resp = httpx.Response(
            201,
            headers={"Location": "https://emr.example/Observation/abc-9/"},
        )
        out = OpenEmrFhirWriter._resource_id_from_response(
            resp, resource_type="Observation",
        )
        assert out == "Observation/abc-9"


# --------------------------------------------------------------------------- #
# default_fhir_client() factory in attach_and_extract.py
# --------------------------------------------------------------------------- #


class TestDefaultFhirClientFactory:
    def test_returns_stub_when_env_unset(self, monkeypatch, caplog):
        for k in ("OPENEMR_BASE_URL", "OPENEMR_FHIR_CLIENT_ID",
                  "OPENEMR_FHIR_CLIENT_SECRET"):
            monkeypatch.delenv(k, raising=False)
        from agent.tools.attach_and_extract import (
            _StubFhirClient,
            default_fhir_client,
        )
        with caplog.at_level("WARNING"):
            client = default_fhir_client()
        assert isinstance(client, _StubFhirClient)
        assert any("OPENEMR_FHIR_CLIENT_ID is not set" in m
                   for m in caplog.messages)

    def test_returns_writer_when_env_set(self, monkeypatch):
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_SECRET", "csec")
        from agent.tools.attach_and_extract import default_fhir_client
        from agent.tools.openemr_fhir_writer import OpenEmrFhirWriter
        client = default_fhir_client()
        assert isinstance(client, OpenEmrFhirWriter)

    def test_returns_stub_when_partial_env(self, monkeypatch, caplog):
        # CLIENT_ID set but BASE_URL or SECRET missing -> from_env raises
        # OpenEMRNotConfigured -> we fall back to stub with a warning.
        monkeypatch.delenv("OPENEMR_BASE_URL", raising=False)
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_SECRET", "csec")
        from agent.tools.attach_and_extract import (
            _StubFhirClient,
            default_fhir_client,
        )
        with caplog.at_level("WARNING"):
            client = default_fhir_client()
        assert isinstance(client, _StubFhirClient)
        # Should be the OpenEMRNotConfigured fallback message, not the
        # "ID is not set" path
        assert any("falling back to _StubFhirClient" in m
                   for m in caplog.messages)


# --------------------------------------------------------------------------- #
# default_fhir_client() factory in attach_and_extract.py
# --------------------------------------------------------------------------- #


class TestDefaultFhirClientFactory:
    def test_returns_stub_when_env_unset(self, monkeypatch, caplog):
        for k in ("OPENEMR_BASE_URL", "OPENEMR_FHIR_CLIENT_ID",
                  "OPENEMR_FHIR_CLIENT_SECRET"):
            monkeypatch.delenv(k, raising=False)
        from agent.tools.attach_and_extract import (
            _StubFhirClient,
            default_fhir_client,
        )
        with caplog.at_level("WARNING"):
            client = default_fhir_client()
        assert isinstance(client, _StubFhirClient)
        assert any("OPENEMR_FHIR_CLIENT_ID is not set" in m
                   for m in caplog.messages)

    def test_returns_writer_when_env_set(self, monkeypatch):
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_SECRET", "csec")
        from agent.tools.attach_and_extract import default_fhir_client
        from agent.tools.openemr_fhir_writer import OpenEmrFhirWriter
        client = default_fhir_client()
        assert isinstance(client, OpenEmrFhirWriter)

    def test_returns_stub_when_partial_env(self, monkeypatch, caplog):
        # CLIENT_ID set but BASE_URL or SECRET missing -> from_env raises
        # OpenEMRNotConfigured -> we fall back to stub with a warning.
        monkeypatch.delenv("OPENEMR_BASE_URL", raising=False)
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_SECRET", "csec")
        from agent.tools.attach_and_extract import (
            _StubFhirClient,
            default_fhir_client,
        )
        with caplog.at_level("WARNING"):
            client = default_fhir_client()
        assert isinstance(client, _StubFhirClient)
        assert any("falling back to _StubFhirClient" in m
                   for m in caplog.messages)


# --------------------------------------------------------------------------- #
# JWT client assertion path (SMART Backend Services)
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def _rsa_keypair_pem() -> tuple[bytes, object]:
    """Generate an RSA keypair once per module; returns (PEM bytes, public_key)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    pk = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = pk.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return pem, pk.public_key()


def _jwt_writer(handler: _RecordingHandler, pem: bytes, **overrides):
    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport, timeout=5.0)
    kwargs: dict[str, Any] = dict(
        base_url="https://emr.example.com",
        client_id="cid-jwt",
        private_key_pem=pem,
        site_id="default",
        max_retries=3,
        client=client,
    )
    kwargs.update(overrides)
    return OpenEmrFhirWriter(**kwargs)


class TestJwtAssertionConstructor:
    def test_jwt_path_does_not_require_client_secret(self, _rsa_keypair_pem):
        pem, _ = _rsa_keypair_pem
        # No client_secret, no exception.
        OpenEmrFhirWriter(
            base_url="https://emr.example.com",
            client_id="cid",
            private_key_pem=pem,
        )

    def test_neither_secret_nor_key_raises(self):
        with pytest.raises(OpenEMRNotConfigured):
            OpenEmrFhirWriter(
                base_url="https://emr.example.com",
                client_id="cid",
            )

    def test_private_key_path_loads(self, tmp_path, _rsa_keypair_pem):
        pem, _ = _rsa_keypair_pem
        path = tmp_path / "key.pem"
        path.write_bytes(pem)
        w = OpenEmrFhirWriter(
            base_url="https://emr.example.com",
            client_id="cid",
            private_key_path=str(path),
        )
        assert w._uses_jwt_assertion

    def test_private_key_path_missing_raises(self, tmp_path):
        with pytest.raises(OpenEMRNotConfigured):
            OpenEmrFhirWriter(
                base_url="https://emr.example.com",
                client_id="cid",
                private_key_path=str(tmp_path / "does_not_exist.pem"),
            )


class TestJwtAssertionRequestBody:
    def test_token_body_has_client_assertion_not_secret(self, _rsa_keypair_pem):
        pem, _ = _rsa_keypair_pem
        h = _RecordingHandler()
        h.queue_token_response(access_token="tok-jwt-1", expires_in=300)
        h.queue_fhir_response(
            "DocumentReference",
            httpx.Response(201, json={"resourceType": "DocumentReference",
                                      "id": "d1"}),
        )
        w = _jwt_writer(h, pem)
        w.upload_document_reference(
            patient_id="abc", file_bytes=b"x",
            content_type="application/pdf", title="t",
        )
        token_req = next(r for r in h.requests if str(r.url).endswith("/token"))
        body = token_req.content.decode()
        assert "grant_type=client_credentials" in body
        # JWT-assertion clients do NOT send client_id/client_secret as form
        # params — those facts live inside the assertion JWT.
        assert "client_secret=" not in body
        assert "client_id=" not in body
        assert (
            "client_assertion_type=urn%3Aietf%3Aparams%3Aoauth%3A"
            "client-assertion-type%3Ajwt-bearer"
        ) in body
        assert "client_assertion=" in body
        assert "scope=" in body

    def test_assertion_jwt_is_signed_and_well_formed(self, _rsa_keypair_pem):
        import jwt as pyjwt
        pem, public_key = _rsa_keypair_pem
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response(
            "DocumentReference",
            httpx.Response(201, json={"resourceType": "DocumentReference",
                                      "id": "d1"}),
        )
        w = _jwt_writer(h, pem, key_id="kid-1")
        w.upload_document_reference(
            patient_id="abc", file_bytes=b"x",
            content_type="application/pdf", title="t",
        )
        token_req = next(r for r in h.requests if str(r.url).endswith("/token"))
        # Pull client_assertion out of the form body.
        body = token_req.content.decode()
        assertion = next(
            kv.split("=", 1)[1] for kv in body.split("&")
            if kv.startswith("client_assertion=")
        )
        # urldecode +/% in the JWT
        from urllib.parse import unquote
        assertion = unquote(assertion)

        # Header
        header = pyjwt.get_unverified_header(assertion)
        assert header["alg"] == "RS384"
        assert header["typ"] == "JWT"
        assert header["kid"] == "kid-1"

        # Verify signature with the matching public key + check claims.
        claims = pyjwt.decode(
            assertion,
            public_key,
            algorithms=["RS384"],
            audience="https://emr.example.com/oauth2/default/token",
        )
        assert claims["iss"] == "cid-jwt"
        assert claims["sub"] == "cid-jwt"
        assert claims["aud"] == "https://emr.example.com/oauth2/default/token"
        assert "jti" in claims and len(claims["jti"]) >= 16
        # exp must be future, iat must be present, exp - iat <= 5min
        assert claims["exp"] > claims["iat"]
        assert claims["exp"] - claims["iat"] <= 300

    def test_kid_omitted_when_not_configured(self, _rsa_keypair_pem):
        import jwt as pyjwt
        pem, _ = _rsa_keypair_pem
        h = _RecordingHandler()
        h.queue_token_response()
        h.queue_fhir_response(
            "DocumentReference",
            httpx.Response(201, json={"resourceType": "DocumentReference",
                                      "id": "d1"}),
        )
        w = _jwt_writer(h, pem)  # no key_id
        w.upload_document_reference(
            patient_id="abc", file_bytes=b"x",
            content_type="application/pdf", title="t",
        )
        token_req = next(r for r in h.requests if str(r.url).endswith("/token"))
        body = token_req.content.decode()
        from urllib.parse import unquote
        assertion = unquote(next(
            kv.split("=", 1)[1] for kv in body.split("&")
            if kv.startswith("client_assertion=")
        ))
        header = pyjwt.get_unverified_header(assertion)
        assert "kid" not in header

    def test_jti_is_unique_per_assertion(self, _rsa_keypair_pem):
        """Each token-refresh produces a fresh jti (replay protection)."""
        pem, _ = _rsa_keypair_pem
        w = OpenEmrFhirWriter(
            base_url="https://emr.example.com",
            client_id="cid",
            private_key_pem=pem,
        )
        a1 = w._build_client_assertion()
        a2 = w._build_client_assertion()
        # Different jti -> different assertion bodies
        assert a1 != a2


class TestFromEnvJwtPath:
    def test_env_with_private_key_path_uses_jwt(
        self, monkeypatch, tmp_path, _rsa_keypair_pem,
    ):
        pem, _ = _rsa_keypair_pem
        path = tmp_path / "key.pem"
        path.write_bytes(pem)
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.setenv("OPENEMR_FHIR_PRIVATE_KEY_PATH", str(path))
        monkeypatch.delenv("OPENEMR_FHIR_CLIENT_SECRET", raising=False)
        w = OpenEmrFhirWriter.from_env()
        assert w._uses_jwt_assertion

    def test_env_with_only_secret_uses_secret_path(self, monkeypatch):
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_SECRET", "csec")
        monkeypatch.delenv("OPENEMR_FHIR_PRIVATE_KEY_PATH", raising=False)
        w = OpenEmrFhirWriter.from_env()
        assert not w._uses_jwt_assertion

    def test_env_without_either_raises(self, monkeypatch):
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.delenv("OPENEMR_FHIR_CLIENT_SECRET", raising=False)
        monkeypatch.delenv("OPENEMR_FHIR_PRIVATE_KEY_PATH", raising=False)
        with pytest.raises(OpenEMRNotConfigured):
            OpenEmrFhirWriter.from_env()

    def test_env_with_key_id_passes_through(
        self, monkeypatch, tmp_path, _rsa_keypair_pem,
    ):
        pem, _ = _rsa_keypair_pem
        path = tmp_path / "key.pem"
        path.write_bytes(pem)
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.setenv("OPENEMR_FHIR_PRIVATE_KEY_PATH", str(path))
        monkeypatch.setenv("OPENEMR_FHIR_KEY_ID", "2026-05-05")
        w = OpenEmrFhirWriter.from_env()
        assert w._key_id == "2026-05-05"
            private_key_pem=pem,
        )
        a1 = w._build_client_assertion()
        a2 = w._build_client_assertion()
        # Different jti -> different assertion bodies
        assert a1 != a2


class TestFromEnvJwtPath:
    def test_env_with_private_key_path_uses_jwt(
        self, monkeypatch, tmp_path, _rsa_keypair_pem,
    ):
        pem, _ = _rsa_keypair_pem
        path = tmp_path / "key.pem"
        path.write_bytes(pem)
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.setenv("OPENEMR_FHIR_PRIVATE_KEY_PATH", str(path))
        monkeypatch.delenv("OPENEMR_FHIR_CLIENT_SECRET", raising=False)
        w = OpenEmrFhirWriter.from_env()
        assert w._uses_jwt_assertion

    def test_env_with_only_secret_uses_secret_path(self, monkeypatch):
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_SECRET", "csec")
        monkeypatch.delenv("OPENEMR_FHIR_PRIVATE_KEY_PATH", raising=False)
        w = OpenEmrFhirWriter.from_env()
        assert not w._uses_jwt_assertion

    def test_env_without_either_raises(self, monkeypatch):
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.delenv("OPENEMR_FHIR_CLIENT_SECRET", raising=False)
        monkeypatch.delenv("OPENEMR_FHIR_PRIVATE_KEY_PATH", raising=False)
        with pytest.raises(OpenEMRNotConfigured):
            OpenEmrFhirWriter.from_env()

    def test_env_with_key_id_passes_through(
        self, monkeypatch, tmp_path, _rsa_keypair_pem,
    ):
        pem, _ = _rsa_keypair_pem
        path = tmp_path / "key.pem"
        path.write_bytes(pem)
        monkeypatch.setenv("OPENEMR_BASE_URL", "https://emr.example.com")
        monkeypatch.setenv("OPENEMR_FHIR_CLIENT_ID", "cid")
        monkeypatch.setenv("OPENEMR_FHIR_PRIVATE_KEY_PATH", str(path))
        monkeypatch.setenv("OPENEMR_FHIR_KEY_ID", "2026-05-05")
        w = OpenEmrFhirWriter.from_env()
        assert w._key_id == "2026-05-05"
