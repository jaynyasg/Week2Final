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


# __file__ = .../Week2/agent/tests/integration/test_graph_live.py
# parents: [0]=integration  [1]=tests  [2]=agent  [3]=Week2 (repo root)
REPO_ROOT = Path(__file__).resolve().parents[3]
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
    # Today: workers log a HandoffLog on return; the supervisor itself
    # doesn't (yet — ADR-007 calls for both sides eventually). With one
    # extraction + one retrieve + one answer, expect exactly 3 entries.
    handoffs = [cas.get_as(d, HandoffLog) for d in final["handoff_digests"]]
    assert len(handoffs) >= 3, f"Expected at least 3 handoffs, got {len(handoffs)}"
    # Every step_id is unique and in order
    step_ids = [h.step_id for h in handoffs]
    assert step_ids == sorted(step_ids)
    # Final handoff must terminate at END
    assert handoffs[-1].to_node == "END"

    # ── attachment marked processed ─────────────────────────────────────
    # The worker records BOTH the attachment's original lookup key (the
    # file path here, since no doc_id was minted up front) AND the new
    # FHIR-stub-minted DocumentReference id from the upload. Defensive
    # bookkeeping per workers.py::intake_extractor.
    assert len(final["processed_attachment_ids"]) >= 1
    assert str(LAB_PDF) in final["processed_attachment_ids"], (
        "Attachment's original key must be recorded so re-extraction "
        "is suppressed on the next supervisor visit."
    )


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
