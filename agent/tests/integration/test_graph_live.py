"""End-to-end LangGraph smoke tests.

Live tests — gated on OPENAI_API_KEY. Cost: ~$0.03 per full turn (one
extraction + one retrieve + one answerer, plus the supervisor's tiny
classifier call).

What we verify:
  - The graph compiles
  - A clinical-question + lab-pdf turn routes through:
      supervisor -> intake_extractor -> supervisor -> evidence_retriever
      -> supervisor -> answerer -> END
  - All HandoffLog rows resolve in the CAS
  - hop_count is bounded
  - Final answer is a non-empty string
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from agent.runtime.cas import ContentAddressedStore
from agent.runtime.graph import build_graph
from agent.runtime.turn_state import (
    AttachmentDescriptor,
    EvidenceChunk,
    HandoffLog,
    initial_state,
)
from agent.schemas import ExtractionEnvelope


pytestmark = pytest.mark.skipif(
    not os.environ.get("OPENAI_API_KEY"),
    reason="Live graph tests require OPENAI_API_KEY",
)


REPO_ROOT = Path(__file__).resolve().parents[2]
LAB_PDF = REPO_ROOT / "agent" / "tests" / "fixtures" / "sample_lab_basic_metabolic.pdf"


def test_full_pipeline_lab_pdf_plus_clinical_question():
    """A clinical question with a lab attachment should hit BOTH workers
    before the answerer composes the final reply."""
    cas = ContentAddressedStore()
    graph = build_graph(cas)

    state = initial_state(
        turn_id="t-graph-001",
        patient_id="Patient/test-graph-001",
        user_role="PHYSICIAN",
        user_message="Is this glucose result concerning?",
        attachments=[AttachmentDescriptor(
            doc_type="lab_pdf",
            file_ref=str(LAB_PDF),
        )],
    )

    final = graph.invoke(state)

    # ── final state shape ────────────────────────────────────────────────
    assert final["answer"] is not None and len(final["answer"]) > 10
    assert final["hop_count"] >= 4, f"Expected >=4 hops, got {final['hop_count']}"
    assert final["hop_count"] <= 10, "Hop cap should keep us under 10"

    # ── extractions landed ──────────────────────────────────────────────
    assert len(final["extraction_digests"]) == 1
    env = cas.get_as(final["extraction_digests"][0], ExtractionEnvelope)
    assert env.doc_type == "lab_pdf"
    assert len(env.extraction.results) >= 8  # CMP fixture has 10

    # ── evidence retrieved ──────────────────────────────────────────────
    assert len(final["evidence_digests"]) >= 1
    chunks = [cas.get_as(d, EvidenceChunk) for d in final["evidence_digests"]]
    assert all(c.text for c in chunks)

    # ── all handoffs replayable ─────────────────────────────────────────
    handoffs = [cas.get_as(d, HandoffLog) for d in final["handoff_digests"]]
    assert len(handoffs) >= 4, "Expected at least 4 handoffs"
    # Every step_id is unique and in order
    step_ids = [h.step_id for h in handoffs]
    assert step_ids == sorted(step_ids)

    # ── attachment marked processed ─────────────────────────────────────
    # The orchestrator returns the FHIR-stub-minted DocumentReference id; we
    # don't know it ahead of time, but it must be in processed_attachment_ids.
    assert len(final["processed_attachment_ids"]) == 1


def test_off_topic_no_attachment_routes_straight_to_answerer():
    """A trivial greeting with no attachment should reach the answerer in
    one supervisor -> answerer hop."""
    cas = ContentAddressedStore()
    graph = build_graph(cas)
    state = initial_state(
        turn_id="t-graph-002",
        patient_id="Patient/test-graph-002",
        user_role="PHYSICIAN",
        user_message="hello",
        attachments=[],
    )
    final = graph.invoke(state)
    assert final["answer"]
    assert final["hop_count"] == 2  # supervisor + answerer
    assert len(final["extraction_digests"]) == 0
    assert len(final["evidence_digests"]) == 0
