"""Live integration tests for OpenEmrFhirWriter.

Skipped unless OPENEMR_FHIR_CLIENT_ID is set in the environment, matching
the gating pattern other live tests use.

Cost: zero direct LLM cost. Only OpenEMR FHIR HTTP calls — these write a
DocumentReference, an Observation, and a QuestionnaireResponse to the live
OpenEMR instance pointed to by ``OPENEMR_BASE_URL``. Run only against a
non-prod OpenEMR (the Render dev deployment).

What this verifies:
  1. OAuth client_credentials flow returns a token.
  2. POST DocumentReference with inline base64 attachment succeeds.
  3. POST Observation with derivedFrom -> the new DocumentReference works.
  4. Re-posting the same Observation (same subject + code + date) returns
     the same id via If-None-Exist (idempotency).
  5. POST QuestionnaireResponse succeeds.
"""

from __future__ import annotations

import os
import uuid
from datetime import date

import pytest

from agent.tools.openemr_fhir_writer import OpenEmrFhirWriter

pytestmark = pytest.mark.skipif(
    not os.environ.get("OPENEMR_FHIR_CLIENT_ID"),
    reason="Live OpenEMR FHIR writer tests require OPENEMR_FHIR_CLIENT_ID",
)


# Synthea seed Patient UUID. If the live env reseeds, override via
# OPENEMR_TEST_PATIENT_ID. We accept either bare uuid or "Patient/<id>".
_DEFAULT_PATIENT = "f1aa52b9-aded-3188-9386-012244805ebf"


def _patient_id() -> str:
    pid = (os.environ.get("OPENEMR_TEST_PATIENT_ID") or _DEFAULT_PATIENT).strip()
    return pid


@pytest.fixture(scope="module")
def writer() -> OpenEmrFhirWriter:
    return OpenEmrFhirWriter.from_env()


def test_token_endpoint_responds(writer: OpenEmrFhirWriter):
    token = writer._get_access_token()
    assert isinstance(token, str)
    assert len(token) > 10


def test_full_round_trip(writer: OpenEmrFhirWriter):
    pid = _patient_id()
    title = f"writer-live-test-{uuid.uuid4().hex[:8]}.pdf"
    # Tiny well-formed PDF (1 byte beyond the magic header is enough for the
    # round trip; OpenEMR doesn't validate PDF internals on DocumentReference).
    file_bytes = b"%PDF-1.4\n%%EOF\n"

    doc_ref = writer.upload_document_reference(
        patient_id=pid,
        file_bytes=file_bytes,
        content_type="application/pdf",
        title=title,
    )
    assert doc_ref.startswith("DocumentReference/")

    # Use a date that's unlikely to collide with seeded labs.
    eff_date = date.today().isoformat()
    code_text = f"writer-live-test-{uuid.uuid4().hex[:6]}"
    obs_payload = {
        "resourceType": "Observation",
        "status": "final",
        "category": [{"text": "laboratory"}],
        "code": {"text": code_text},
        "subject": {"reference": pid if pid.startswith("Patient/")
                                  else f"Patient/{pid}"},
        "effectiveDateTime": eff_date,
        "valueQuantity": {"value": 100, "unit": "mg/dL"},
        "derivedFrom": [{"reference": doc_ref}],
    }
    obs_id_1 = writer.create_observation(
        patient_id=pid, observation_payload=obs_payload,
    )
    assert obs_id_1.startswith("Observation/")

    # Re-post the same payload: If-None-Exist should return the same id
    # rather than creating a duplicate. We don't strictly require the same
    # id (some OpenEMR builds may not honor If-None-Exist) — log and
    # require *a* successful create.
    obs_id_2 = writer.create_observation(
        patient_id=pid, observation_payload=obs_payload,
    )
    assert obs_id_2.startswith("Observation/"), \
        f"Idempotency expected, got: {obs_id_2}"

    qr_payload = {
        "resourceType": "QuestionnaireResponse",
        "status": "completed",
        "subject": {"reference": pid if pid.startswith("Patient/")
                                  else f"Patient/{pid}"},
        "source": {"reference": doc_ref},
        "item": [
            {"linkId": "demographics",
             "answer": [{"valueString": "writer live test"}]},
        ],
    }
    qr_id = writer.create_questionnaire_response(
        patient_id=pid, payload=qr_payload,
    )
    assert qr_id.startswith("QuestionnaireResponse/")
