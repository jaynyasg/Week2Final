"""attach_and_extract — the W2 PRD §5 ingestion tool.

Public:
    attach_and_extract(patient_id, file_path, doc_type, *, fhir_client=None,
                       cas=None) -> ExtractionEnvelope

Wraps the doc-type-specific extractor + OpenEMR FHIR writes. Returns a
fully-populated ExtractionEnvelope (with cost from the VlmCallStats) and
also stashes the envelope in the CAS so the supervisor can carry just the
digest in TurnState.

FHIR client is dependency-injected for testability:
  - In tests: pass a ``_StubFhirClient`` that just records calls
  - In production: ``OpenEmrFhirWriter`` (agent/tools/openemr_fhir_writer.py)
    is built by ``default_fhir_client()`` when OPENEMR_FHIR_CLIENT_ID is set
    in the environment; missing env vars fall back to the stub with a
    warning log.
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Protocol

from agent.extractors.intake_form import extract_intake_form
from agent.extractors.lab_pdf import extract_lab_pdf
from agent.extractors.vlm_client import VlmCallStats
from agent.runtime.cas import ContentAddressedStore, default_store
from agent.schemas import (
    CostBreakdown,
    ExtractionEnvelope,
    IntakeFormExtraction,
    LabPdfExtraction,
)

_LOG = logging.getLogger(__name__)

DocType = Literal["lab_pdf", "intake_form"]


# ---------------------------------------------------------------------------
# FHIR client Protocol (real impl lands tomorrow at agent/tools/openemr_fhir.py)
# ---------------------------------------------------------------------------


class FhirClientProtocol(Protocol):
    """Minimal write surface the orchestrator depends on.

    Real implementation will hit OpenEMR's FHIR REST endpoints with a
    client_credentials OAuth token. Tonight we accept any object matching
    this shape so tests can pass a stub.
    """

    def upload_document_reference(
        self,
        *,
        patient_id: str,
        file_bytes: bytes,
        content_type: str,
        title: str,
    ) -> str:
        """Upload a binary document, return the OpenEMR DocumentReference id."""
        ...

    def create_observation(
        self,
        *,
        patient_id: str,
        observation_payload: dict,
    ) -> str:
        """Create one FHIR Observation, return its id."""
        ...

    def create_questionnaire_response(
        self,
        *,
        patient_id: str,
        payload: dict,
    ) -> str:
        """Create a FHIR QuestionnaireResponse for intake-form data."""
        ...


class _StubFhirClient:
    """Test-only FHIR client that records calls. Used until tomorrow's real one."""

    def __init__(self) -> None:
        self.uploaded_documents: list[dict] = []
        self.created_observations: list[dict] = []
        self.created_questionnaire_responses: list[dict] = []
        self._counter = 0

    def _next_id(self, kind: str) -> str:
        self._counter += 1
        return f"{kind}/stub-{self._counter:04d}"

    def upload_document_reference(
        self, *, patient_id: str, file_bytes: bytes, content_type: str, title: str,
    ) -> str:
        doc_ref_id = self._next_id("DocumentReference")
        self.uploaded_documents.append({
            "id": doc_ref_id,
            "patient_id": patient_id,
            "size_bytes": len(file_bytes),
            "content_type": content_type,
            "title": title,
        })
        return doc_ref_id

    def create_observation(self, *, patient_id: str, observation_payload: dict) -> str:
        obs_id = self._next_id("Observation")
        self.created_observations.append({"id": obs_id, "patient_id": patient_id,
                                          "payload": observation_payload})
        return obs_id

    def create_questionnaire_response(
        self, *, patient_id: str, payload: dict,
    ) -> str:
        qr_id = self._next_id("QuestionnaireResponse")
        self.created_questionnaire_responses.append(
            {"id": qr_id, "patient_id": patient_id, "payload": payload}
        )
        return qr_id


def default_fhir_client() -> FhirClientProtocol:
    """Return the production facts-persistence backend.

    Resolution order (configurable via ``AGENT_FACTS_BACKEND``):

      1. ``AGENT_FACTS_BACKEND=fhir`` AND OPENEMR_FHIR_CLIENT_ID is set
         -> ``OpenEmrFhirWriter.from_env()``. Round-trips into OpenEMR's
         FHIR write endpoints. Currently inactive on the deployed
         OpenEMR (see ADR-006 amendment) but kept available for the day
         FHIR writes are unblocked.
      2. ``AGENT_FACTS_BACKEND=stub`` -> ``_StubFhirClient``, in-memory
         only. Useful for unit tests that don't want to touch disk.
      3. Default (``AGENT_FACTS_BACKEND`` unset or ``=local``) ->
         ``LocalFactsStore``. Persists each call as one JSONL row under
         ``data/facts/{patient_id}/{turn_id}.jsonl``. Per ADR-006
         amendment, this is the production path: the deployed OpenEMR
         doesn't accept FHIR writes (POST returns 404; ``system/*.write``
         scopes rejected) and its Standard API requires user-context
         tokens via password grant which is disabled at the OAuth-server
         level on this build.
    """
    backend = (os.environ.get("AGENT_FACTS_BACKEND") or "").strip().lower()

    if backend == "stub":
        _LOG.info("default_fhir_client backend=stub (explicit)")
        return _StubFhirClient()

    if backend == "fhir":
        if not (os.environ.get("OPENEMR_FHIR_CLIENT_ID") or "").strip():
            _LOG.warning(
                "AGENT_FACTS_BACKEND=fhir but OPENEMR_FHIR_CLIENT_ID is not "
                "set; falling back to LocalFactsStore"
            )
        else:
            from agent.tools.openemr_fhir_writer import (
                OpenEMRNotConfigured,
                OpenEmrFhirWriter,
            )
            try:
                _LOG.info("default_fhir_client backend=fhir")
                return OpenEmrFhirWriter.from_env()
            except OpenEMRNotConfigured as exc:
                _LOG.warning(
                    "AGENT_FACTS_BACKEND=fhir but writer init failed (%s); "
                    "falling back to LocalFactsStore", exc,
                )

    # Default: LocalFactsStore. Lazy import keeps module import cheap.
    from agent.tools.local_facts_store import LocalFactsStore
    _LOG.info("default_fhir_client backend=local (LocalFactsStore)")
    return LocalFactsStore()


# ---------------------------------------------------------------------------
# FHIR write helpers (lab Observations + intake QuestionnaireResponse)
# ---------------------------------------------------------------------------


def _lab_result_to_observation(
    *, patient_id: str, document_reference_id: str, result,
) -> dict:
    """Translate one LabResult to a minimal FHIR Observation payload.

    Skipped: full LOINC code mapping (we copy the lab's own code field if
    present), units coding, reference-range coding. Tomorrow's real FHIR
    client will fill these in properly.
    """
    value: dict
    if result.value_numeric is not None:
        value = {"valueQuantity": {
            "value": float(result.value_numeric),
            "unit": result.unit or "",
        }}
    else:
        value = {"valueString": result.value_text or ""}

    interpretation = []
    if result.abnormal_flag.value not in {"normal", "unknown"}:
        interpretation = [{"text": result.abnormal_flag.value}]

    return {
        "resourceType": "Observation",
        "status": "final",
        "category": [{"text": "laboratory"}],
        "code": {"text": result.test_name},
        "subject": {"reference": patient_id},
        "effectiveDateTime": result.collection_date.isoformat(),
        "interpretation": interpretation,
        "derivedFrom": [{"reference": document_reference_id}],
        **value,
    }


def _intake_to_questionnaire_response(
    *, patient_id: str, document_reference_id: str, extraction: IntakeFormExtraction,
) -> dict:
    """Translate an IntakeFormExtraction into a FHIR QuestionnaireResponse.

    Minimal shape — items per top-level field. Real implementation will
    use a proper Questionnaire definition + LinkIds.
    """
    items: list[dict] = []
    d = extraction.demographics
    items.append({"linkId": "demographics", "answer": [
        {"valueString": f"{d.first_name or ''} {d.last_name or ''}".strip()},
    ]})
    if extraction.chief_concern:
        items.append({"linkId": "chief_concern",
                      "answer": [{"valueString": extraction.chief_concern.text}]})
    for m in extraction.medications:
        items.append({"linkId": "medication",
                      "answer": [{"valueString": f"{m.name} {m.dose or ''}"}]})
    for a in extraction.allergies:
        items.append({"linkId": "allergy",
                      "answer": [{"valueString": a.substance}]})
    for f in extraction.family_history:
        items.append({"linkId": "family_history",
                      "answer": [{"valueString": f"{f.relation.value}: {f.condition}"}]})

    return {
        "resourceType": "QuestionnaireResponse",
        "status": "completed",
        "subject": {"reference": patient_id},
        "source": {"reference": document_reference_id},
        "item": items,
    }


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def attach_and_extract(
    *,
    patient_id: str,
    file_path: str | Path,
    doc_type: DocType,
    fhir_client: FhirClientProtocol | None = None,
    cas: ContentAddressedStore | None = None,
) -> tuple[ExtractionEnvelope, str]:
    """Run the full ingestion pipeline for one document.

    Returns (envelope, cas_digest). The envelope is also stored in the CAS
    under cas_digest so the supervisor can carry just the digest.

    Pipeline:
      1. Read file bytes from disk.
      2. Upload to OpenEMR DocumentReference -> document_reference_id.
      3. Run the doc-type-specific extractor (VLM call + schema validation).
      4. Persist derived facts:
         - lab_pdf -> one FHIR Observation per LabResult
         - intake_form -> one FHIR QuestionnaireResponse with all fields
      5. Build ExtractionEnvelope with cost data from VlmCallStats.
      6. Store in CAS, return (envelope, digest).

    The fhir_client is dependency-injected. If None, ``default_fhir_client()``
    chooses between the real ``OpenEmrFhirWriter`` (when env vars are set)
    and ``_StubFhirClient`` (with a warning log). Tests should pass an
    explicit client to avoid env coupling.
    """
    file_path = Path(file_path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Document not found: {file_path}")

    fhir_client = fhir_client or default_fhir_client()
    cas = cas or default_store()

    file_bytes = file_path.read_bytes()
    started_at = datetime.now(timezone.utc)

    # 1. Upload source PDF as DocumentReference
    document_reference_id = fhir_client.upload_document_reference(
        patient_id=patient_id,
        file_bytes=file_bytes,
        content_type="application/pdf",
        title=file_path.name,
    )
    _LOG.info(
        "attach_and_extract uploaded patient=%s doc_type=%s doc_ref=%s size=%d",
        patient_id, doc_type, document_reference_id, len(file_bytes),
    )

    # 2. Run the extractor
    extraction: LabPdfExtraction | IntakeFormExtraction
    stats: VlmCallStats
    if doc_type == "lab_pdf":
        extraction, stats, _pages = extract_lab_pdf(
            file_bytes,
            document_reference_id=document_reference_id,
        )
        # 3a. Persist each lab result as an Observation
        for r in extraction.results:
            fhir_client.create_observation(
                patient_id=patient_id,
                observation_payload=_lab_result_to_observation(
                    patient_id=patient_id,
                    document_reference_id=document_reference_id,
                    result=r,
                ),
            )
    else:  # intake_form
        extraction, stats, _pages = extract_intake_form(
            file_bytes,
            document_reference_id=document_reference_id,
        )
        # 3b. Persist intake as one QuestionnaireResponse
        fhir_client.create_questionnaire_response(
            patient_id=patient_id,
            payload=_intake_to_questionnaire_response(
                patient_id=patient_id,
                document_reference_id=document_reference_id,
                extraction=extraction,
            ),
        )

    completed_at = datetime.now(timezone.utc)
    latency_ms = int((completed_at - started_at).total_seconds() * 1000)

    # 4. Build envelope
    envelope = ExtractionEnvelope(
        doc_type=doc_type,
        document_reference_id=document_reference_id,
        patient_id=patient_id,
        extraction=extraction,
        warnings=list(extraction.warnings),
        started_at=started_at,
        completed_at=completed_at,
        latency_ms=latency_ms,
        cost=CostBreakdown(
            vlm_input_tokens=stats.input_tokens,
            vlm_output_tokens=stats.output_tokens,
            vlm_cost_usd=stats.cost_usd,
            total_cost_usd=stats.cost_usd,
        ),
    )

    # 5. CAS-store the envelope so supervisor can carry just the digest
    digest = cas.put(envelope)
    _LOG.info(
        "attach_and_extract envelope_digest=%s latency_ms=%d cost=%s",
        digest, latency_ms, stats.cost_usd,
    )
    return envelope, digest


def turn_id() -> str:
    """Convenience for callers that want a fresh turn id."""
    return f"turn-{uuid.uuid4().hex[:12]}"
