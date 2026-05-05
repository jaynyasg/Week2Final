"""Live smoke test for OpenEmrFhirWriter against a real OpenEMR.

Why a separate script (vs. the gated pytest test in
``agent/tests/integration/test_openemr_fhir_writer_live.py``):

  - Gives a step-by-step trace with timings per call so you can tell
    whether a slow round-trip is OAuth, DocumentReference upload, or
    Observation POST.
  - Keeps the pytest gate clean (the live test stays binary pass/fail);
    this script is for one-shot operator confidence checks during
    deploy or after rotating credentials.

Usage:
    OPENEMR_BASE_URL=https://clinical-copilot-4kwb.onrender.com \
    OPENEMR_FHIR_CLIENT_ID=... \
    OPENEMR_FHIR_CLIENT_SECRET=... \
    python scripts/smoke_openemr_fhir_writer.py

Optional:
    OPENEMR_TEST_PATIENT_ID  override the Synthea seed patient UUID.
    OPENEMR_SITE_ID          OpenEMR site id (default: ``default``).

Exit codes:
    0  every step succeeded.
    1  configuration missing.
    2  any FHIR step failed (the failure step is printed in the trace).
"""

from __future__ import annotations

import os
import sys
import time
import uuid
from datetime import date

from agent.tools.openemr_fhir_writer import (
    OpenEMRNotConfigured,
    OpenEmrFhirWriter,
)


_DEFAULT_PATIENT = "f1aa52b9-aded-3188-9386-012244805ebf"


def _heading(label: str) -> None:
    bar = "=" * 70
    print(f"\n{bar}\n  {label}\n{bar}")


def _step(label: str) -> None:
    print(f"\n[step] {label}")


def _ok(detail: str = "") -> None:
    print(f"  ok {('-> ' + detail) if detail else ''}")


def _fail(reason: str) -> int:
    print(f"  FAIL: {reason}")
    return 2


def _timed(label: str, fn):
    t0 = time.monotonic()
    try:
        out = fn()
    except Exception as exc:
        dt = (time.monotonic() - t0) * 1000
        print(f"  {label} raised after {dt:.0f}ms: {exc!r}")
        raise
    dt = (time.monotonic() - t0) * 1000
    print(f"  {label} -> {dt:.0f}ms")
    return out


def main() -> int:
    _heading("OpenEMR FHIR writer smoke test")
    base = os.environ.get("OPENEMR_BASE_URL", "")
    cid = os.environ.get("OPENEMR_FHIR_CLIENT_ID", "")
    sec = os.environ.get("OPENEMR_FHIR_CLIENT_SECRET", "")
    print(f"  base_url       = {base or '<unset>'}")
    print(f"  client_id      = {('***' + cid[-4:]) if cid else '<unset>'}")
    print(f"  client_secret  = {'***set***' if sec else '<unset>'}")

    if not (base and cid and sec):
        print(
            "\n  Missing required env vars. Set OPENEMR_BASE_URL, "
            "OPENEMR_FHIR_CLIENT_ID, OPENEMR_FHIR_CLIENT_SECRET."
        )
        return 1

    try:
        writer = OpenEmrFhirWriter.from_env()
    except OpenEMRNotConfigured as exc:
        print(f"\n  Config error: {exc}")
        return 1

    pid = (os.environ.get("OPENEMR_TEST_PATIENT_ID") or _DEFAULT_PATIENT).strip()
    print(f"  test_patient   = {pid}")

    # ----- step 1: token -----
    _step("OAuth client_credentials -> access token")
    try:
        token = _timed("get_access_token", writer._get_access_token)
        if not isinstance(token, str) or len(token) < 10:
            return _fail("token shape unexpected (too short)")
        _ok(f"token len={len(token)} prefix={token[:6]!r}")
    except Exception as exc:
        return _fail(f"token fetch raised: {exc!r}")

    # ----- step 2: DocumentReference -----
    _step("POST DocumentReference (tiny dummy PDF)")
    title = f"smoke-{uuid.uuid4().hex[:8]}.pdf"
    file_bytes = b"%PDF-1.4\n%%EOF\n"
    try:
        doc_ref = _timed(
            "upload_document_reference",
            lambda: writer.upload_document_reference(
                patient_id=pid, file_bytes=file_bytes,
                content_type="application/pdf", title=title,
            ),
        )
        _ok(f"doc_ref={doc_ref}")
    except Exception as exc:
        return _fail(f"document upload raised: {exc!r}")
    if not doc_ref.startswith("DocumentReference/"):
        return _fail(f"unexpected doc_ref format: {doc_ref}")

    # ----- step 3: Observation create -----
    eff_date = date.today().isoformat()
    code_text = f"smoke-test-{uuid.uuid4().hex[:6]}"
    obs_payload = {
        "resourceType": "Observation",
        "status": "final",
        "category": [{"text": "laboratory"}],
        "code": {"text": code_text},
        "subject": {
            "reference": pid if pid.startswith("Patient/") else f"Patient/{pid}",
        },
        "effectiveDateTime": eff_date,
        "valueQuantity": {"value": 100, "unit": "mg/dL"},
        "derivedFrom": [{"reference": doc_ref}],
    }
    _step("POST Observation (1st write)")
    try:
        obs_id_1 = _timed(
            "create_observation",
            lambda: writer.create_observation(
                patient_id=pid, observation_payload=obs_payload,
            ),
        )
        _ok(f"obs_id={obs_id_1}")
    except Exception as exc:
        return _fail(f"observation create raised: {exc!r}")

    # ----- step 4: Observation idempotent re-post -----
    _step("POST Observation (2nd write — expect If-None-Exist hit)")
    try:
        obs_id_2 = _timed(
            "create_observation_repost",
            lambda: writer.create_observation(
                patient_id=pid, observation_payload=obs_payload,
            ),
        )
        if obs_id_2 == obs_id_1:
            _ok(f"idempotent: same id returned ({obs_id_2})")
        else:
            print(
                "  warn: re-post returned a DIFFERENT id "
                f"({obs_id_1} vs {obs_id_2}); If-None-Exist not honored "
                "by this OpenEMR build. Not a hard failure, but worth a note."
            )
    except Exception as exc:
        return _fail(f"observation re-post raised: {exc!r}")

    # ----- step 5: QuestionnaireResponse -----
    _step("POST QuestionnaireResponse")
    qr_payload = {
        "resourceType": "QuestionnaireResponse",
        "status": "completed",
        "subject": {
            "reference": pid if pid.startswith("Patient/") else f"Patient/{pid}",
        },
        "source": {"reference": doc_ref},
        "item": [
            {"linkId": "demographics",
             "answer": [{"valueString": "smoke test"}]},
        ],
    }
    try:
        qr_id = _timed(
            "create_questionnaire_response",
            lambda: writer.create_questionnaire_response(
                patient_id=pid, payload=qr_payload,
            ),
        )
        _ok(f"qr_id={qr_id}")
    except Exception as exc:
        return _fail(f"QuestionnaireResponse create raised: {exc!r}")

    _heading("All steps OK")
    print(
        "  Cleanup: the writes above remain in OpenEMR. They are tagged with\n"
        f"  code text {code_text!r} and title {title!r} so they are easy to\n"
        "  identify and delete from the OpenEMR admin UI if desired."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
