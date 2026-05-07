"""LangGraph TurnState — pointer-based, monotonically-appended.

Per W2_ARCHITECTURE.md §8: state carries CAS pointers (SHA-256 hash strings),
not full payloads. Workers PUT their outputs (ExtractionEnvelope,
EvidenceChunk lists, HandoffLog rows) into the CAS and return the digests;
the supervisor reasons over digests + small primitive fields.

Why pointers vs full envelopes:
  - State stays small even on a 6-hop turn with multi-page extractions
  - Serialization (for HandoffLog inputs_hash/outputs_hash) is the digest
    itself -- no separate hashing step
  - Multi-instance state stores later (Render Postgres) only need to store
    hash + blob, not nested JSON

LangGraph reducers: `Annotated[list[str], operator.add]` handles concurrent
worker appends without races (LangGraph applies the reducer when nodes
return state updates).
"""

from __future__ import annotations

import operator
from datetime import datetime
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Smaller payload models that get stored in the CAS and pointed-at from state
# ---------------------------------------------------------------------------


class AttachmentDescriptor(BaseModel):
    """Client-supplied attachment metadata at turn start.

    The actual file bytes live wherever the client uploaded them (OpenEMR
    DocumentReference, local path during dev, S3 in prod). The `file_ref`
    is whatever the worker needs to fetch the bytes -- format negotiable.
    """

    doc_type: Literal["lab_pdf", "intake_form"]
    file_ref: str
    document_reference_id: str | None = Field(
        default=None,
        description="OpenEMR DocumentReference id; assigned at upload time. "
                    "May be None when attach_and_extract is responsible for "
                    "uploading and minting a new id.",
    )


class HandoffLog(BaseModel):
    """One supervisor -> worker (or worker -> supervisor) transition record.

    Per W2_ARCHITECTURE.md §10: every transition logs this row. Aggregated
    into the per-encounter trace at end-of-turn.
    """

    turn_id: str
    step_id: int
    from_node: str
    to_node: str
    decision_reason: str
    inputs_digest: str | None = None   # CAS digest of the worker input
    outputs_digest: str | None = None  # CAS digest of the worker output
    started_at: datetime
    completed_at: datetime
    latency_ms: int = Field(..., ge=0)
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cost_usd: str = "0"  # Decimal as string for JSON-friendliness


class EvidenceChunk(BaseModel):
    """One retrieved guideline chunk with full source metadata.

    Lives in the CAS; state carries digests. Kept Pydantic-shaped so
    downstream consumers (the answerer, eval harness) can validate.
    """

    chunk_id: str
    guideline_id: str
    version: str
    section: str
    url: str
    license_note: str
    text: str
    score: float = Field(..., description="Reranker score; higher = more relevant")


# ---------------------------------------------------------------------------
# The TurnState itself
# ---------------------------------------------------------------------------


NodeName = Literal[
    "supervisor",
    "intake_extractor",
    "evidence_retriever",
    "answerer",
    "END",
]


class TurnState(TypedDict, total=False):
    """The graph state, carried between nodes. Field semantics:

    Identity / inputs (set once, never mutated):
        turn_id, patient_id, user_role, user_message, attachments

    Worker outputs (CAS digests; workers APPEND, never remove):
        extraction_digests   -- one per processed attachment
        evidence_digests     -- one per retrieved + reranked chunk
        handoff_digests      -- one per supervisor transition

    Routing (mutated by supervisor each hop):
        next_action          -- which worker runs next, or END
        hop_count            -- bounded at 6 per W2_ARCHITECTURE.md §8

    Terminal:
        answer               -- final answerer output; None until done
    """

    # Identity (immutable after turn start)
    turn_id: str
    patient_id: str
    user_role: Literal["PHYSICIAN", "NURSE", "ADMIN"]
    user_message: str
    attachments: list[AttachmentDescriptor]

    # Worker output pointers (LangGraph-reducer-aware lists)
    extraction_digests: Annotated[list[str], operator.add]
    evidence_digests: Annotated[list[str], operator.add]
    handoff_digests: Annotated[list[str], operator.add]
    # Per-call retrieval trace (BM25/dense/RRF/rerank counts + scores) so the
    # HTTP layer can surface "hybrid retrieval ran, here's the proof" without
    # parsing logs. One digest per evidence_retriever invocation.
    retrieval_trace_digests: Annotated[list[str], operator.add]

    # Supervisor bookkeeping — intake_extractor appends the
    # document_reference_id (or file_ref) of each attachment it has finished
    # processing. Avoids a per-hop CAS walk just to answer "is this
    # attachment done?". See agent/runtime/supervisor.py::_has_extraction_for.
    processed_attachment_ids: Annotated[list[str], operator.add]

    # Routing
    next_action: NodeName
    hop_count: int

    # Terminal
    answer: str | None


def initial_state(
    *,
    turn_id: str,
    patient_id: str,
    user_role: Literal["PHYSICIAN", "NURSE", "ADMIN"],
    user_message: str,
    attachments: list[AttachmentDescriptor] | None = None,
) -> TurnState:
    """Produce a fresh TurnState at turn start. Workers append from here."""
    return TurnState(
        turn_id=turn_id,
        patient_id=patient_id,
        user_role=user_role,
        user_message=user_message,
        attachments=list(attachments or []),
        extraction_digests=[],
        evidence_digests=[],
        handoff_digests=[],
        retrieval_trace_digests=[],
        processed_attachment_ids=[],
        next_action="supervisor",
        hop_count=0,
        answer=None,
    )
