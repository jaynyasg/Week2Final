"""HTTP request/response models.

Backwards-compat note (Option B, 2026-05-05): adds optional ``attachments`` to
``ChatRequest`` and three optional output fields to ``ChatResponse``
(``extraction_summaries``, ``evidence_citations``, ``extraction_cost_usd``).
A request without ``attachments`` is byte-identical on the wire to before, and
existing response consumers see new fields with empty/zero defaults.
"""

from __future__ import annotations

import base64
import binascii
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

_MAX_HISTORY_MESSAGES = 500
_MAX_ATTACHMENTS_PER_TURN = 4
# 10 MB ceiling on the base64 string itself (~7.5 MB of raw bytes), aligned
# with the AGENT_MAX_BODY_BYTES we set on the agent service env. Pydantic's
# ``max_length`` on a string field counts characters; a base64 string is ASCII
# so 1 char == 1 byte for our purposes.
_MAX_CONTENT_BASE64_LEN = 10 * 1024 * 1024


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


class AttachmentBlob(BaseModel):
    """Inline-base64 attachment delivered with a chat turn.

    Why inline (not a separate /upload endpoint): keeps the demo / chat-ui flow
    a single round-trip, and the supervisor graph already knows how to fan out
    over multiple attachments. The bridge function in ``chat_turn.py``
    materializes each blob to a tempfile and builds an ``AttachmentDescriptor``
    pointing at that path before invoking the graph.
    """

    doc_type: Literal["lab_pdf", "intake_form"] = Field(
        ..., description="Which extractor pipeline runs over this attachment."
    )
    filename: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Original filename for logs/UX only; never trusted as path.",
    )
    content_base64: str = Field(
        ...,
        min_length=1,
        max_length=_MAX_CONTENT_BASE64_LEN,
        description=(
            "Base64-encoded file bytes (no data: URL prefix). "
            "Max ~10 MB chars (~7.5 MB raw)."
        ),
    )

    @field_validator("content_base64")
    @classmethod
    def _is_valid_base64(cls, v: str) -> str:
        # Reject leading data: prefix proactively -- clients should strip it.
        stripped = v.strip()
        if stripped.startswith("data:"):
            raise ValueError(
                "content_base64 must not include a data: URL prefix; "
                "send the bare base64 payload only."
            )
        try:
            base64.b64decode(stripped, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"content_base64 is not valid base64: {exc}") from exc
        return stripped


class ChatRequest(BaseModel):
    patient_id: str = Field(
        ..., min_length=1, description="Scoped patient for this turn"
    )
    user_message: str = Field(..., min_length=1, description="Latest clinician message")
    messages: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Prior OpenAI-style messages for multi-turn continuity",
    )
    attachments: list[AttachmentBlob] = Field(
        default_factory=list,
        max_length=_MAX_ATTACHMENTS_PER_TURN,
        description=(
            "Optional inline-base64 attachments (lab PDFs / intake forms). "
            "At most 4 per turn. When non-empty, the request is dispatched to "
            "the LangGraph supervisor pipeline instead of the Week-1 RGV scaffold."
        ),
    )

    @field_validator("messages")
    @classmethod
    def cap_message_history(cls, v: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if len(v) > _MAX_HISTORY_MESSAGES:
            raise ValueError(
                f"messages may contain at most {_MAX_HISTORY_MESSAGES} items"
            )
        return v


# ---------------------------------------------------------------------------
# Outputs (new structured-extraction fields are additive + default-empty)
# ---------------------------------------------------------------------------


class EvidenceCitation(BaseModel):
    """One guideline chunk surfaced in this turn's answer.

    Mirrors the citation-bearing subset of ``EvidenceChunk`` so the chat-ui can
    render link-out cards without seeing the full chunk text or rerank score.
    """

    chunk_id: str = Field(..., min_length=1)
    section: str = Field(..., description="Section header within the guideline.")
    url: str = Field(..., description="Public link to the guideline source.")


class ExtractionSummary(BaseModel):
    """Per-attachment digest the answerer leaned on.

    Numeric counts only -- the full ``ExtractionEnvelope`` stays in the CAS so
    we don't blow up the HTTP payload with structured lab/intake data on every
    turn. The chat-ui uses this digest to render "I extracted N labs (M
    abnormal) from your PDF" without needing the underlying values.
    """

    doc_type: Literal["lab_pdf", "intake_form"]
    document_reference_id: str = Field(..., min_length=1)
    n_results: int = Field(default=0, ge=0, description="Lab rows extracted (0 for intake forms).")
    n_abnormal: int = Field(default=0, ge=0, description="Lab rows flagged abnormal/critical.")
    n_medications: int = Field(default=0, ge=0)
    n_allergies: int = Field(default=0, ge=0)
    n_family_history: int = Field(default=0, ge=0)
    cost_usd: str = Field(
        default="0",
        description="Decimal-as-string per envelope.cost convention, JSON-safe.",
    )
    latency_ms: int = Field(default=0, ge=0)


class ChatResponse(BaseModel):
    assistant_message: str = Field(..., description="Model reply for this turn")
    verified: bool = Field(
        ..., description="Whether verify() accepted the generated text"
    )
    verification_notes: list[str] = Field(
        default_factory=list,
        description="Human-readable verify notes (may include retry reasons)",
    )
    verify_retry_count: int = Field(
        ..., description="Number of verify failures before success or give-up"
    )
    tool_result_keys: list[str] = Field(
        default_factory=list,
        description="Sorted keys from the retrieve step tool bundle",
    )
    tool_execution_summary: list[dict[str, Any]] | None = Field(
        default=None,
        description=(
            "When AGENT_LLM_CSV_TOOLS is on, a compact per-function trace "
            "(status, counts, demographics headline) -- not full FHIR rows."
        ),
    )
    messages: list[dict[str, Any]] = Field(
        ...,
        description="Full transcript including the new user + assistant turns",
    )
    extraction_summaries: list[ExtractionSummary] = Field(
        default_factory=list,
        description=(
            "One entry per attachment processed by the supervisor graph. "
            "Empty list when the request had no attachments (Week-1 RGV path)."
        ),
    )
    evidence_citations: list[EvidenceCitation] = Field(
        default_factory=list,
        description=(
            "Guideline chunks the answerer cited. Empty when retrieval did "
            "not run or surfaced no relevant evidence."
        ),
    )
    retrieval_trace: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Per-stage hybrid-retrieval trace; None on Week-1 RGV path. "
            "Surfaces BM25 + dense + RRF + rerank counts, model, and scores."
        ),
    )
    extraction_cost_usd: str = Field(
        default="0",
        description=(
            "Sum of per-attachment VLM extraction cost (Decimal-as-string). "
            "Does not include the answerer's LLM cost -- that is reported via "
            "structured logs / the HandoffLog trace."
        ),
    )
