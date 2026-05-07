"""LangGraph worker node implementations.

Three workers:
  - intake_extractor: wraps attach_and_extract for the next unprocessed attachment
  - evidence_retriever: wraps agent.rag.retrieve over the corpus
  - answerer: composes the final response from extractions + evidence

Each worker is a function (state, cas) -> state-delta. The supervisor wires
them via the LangGraph builder in agent/runtime/graph.py.

Every worker appends a HandoffLog row (with inputs_digest, outputs_digest,
latency, tokens, cost) so traces are fully replayable from the CAS.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from agent.extractors.vlm_client import _compute_cost_usd
from agent.runtime.cas import ContentAddressedStore
from agent.runtime.turn_state import (
    EvidenceChunk,
    HandoffLog,
    TurnState,
)
from agent.schemas import ExtractionEnvelope

_LOG = logging.getLogger(__name__)


def _new_handoff(
    *,
    turn_id: str,
    step_id: int,
    from_node: str,
    to_node: str,
    decision_reason: str,
    inputs_digest: str | None,
    outputs_digest: str | None,
    started_at: datetime,
    completed_at: datetime,
    tokens_in: int = 0,
    tokens_out: int = 0,
    cost_usd: Decimal = Decimal("0"),
) -> HandoffLog:
    return HandoffLog(
        turn_id=turn_id,
        step_id=step_id,
        from_node=from_node,
        to_node=to_node,
        decision_reason=decision_reason,
        inputs_digest=inputs_digest,
        outputs_digest=outputs_digest,
        started_at=started_at,
        completed_at=completed_at,
        latency_ms=int((completed_at - started_at).total_seconds() * 1000),
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=str(cost_usd),
    )


# ---------------------------------------------------------------------------
# intake_extractor
# ---------------------------------------------------------------------------


def intake_extractor(state: TurnState, cas: ContentAddressedStore) -> dict[str, Any]:
    """Process the next unprocessed attachment."""
    from agent.tools.attach_and_extract import attach_and_extract

    started_at = datetime.now(timezone.utc)
    processed = state.get("processed_attachment_ids", []) or []
    next_attachment = None
    for a in state.get("attachments", []) or []:
        key = a.document_reference_id or a.file_ref
        if key not in processed:
            next_attachment = a
            break

    if next_attachment is None:
        completed_at = datetime.now(timezone.utc)
        log = _new_handoff(
            turn_id=state["turn_id"],
            step_id=len(state.get("handoff_digests", [])) + 1,
            from_node="intake_extractor", to_node="supervisor",
            decision_reason="no_unprocessed_attachment",
            inputs_digest=None, outputs_digest=None,
            started_at=started_at, completed_at=completed_at,
        )
        return {
            "handoff_digests": [cas.put(log)],
            "hop_count": state.get("hop_count", 0) + 1,
        }

    inputs_digest = cas.put({"doc_type": next_attachment.doc_type,
                             "file_ref": next_attachment.file_ref})

    envelope, env_digest = attach_and_extract(
        patient_id=state["patient_id"],
        file_path=next_attachment.file_ref,
        doc_type=next_attachment.doc_type,
        cas=cas,
    )
    completed_at = datetime.now(timezone.utc)

    cost = envelope.cost.total_cost_usd
    log = _new_handoff(
        turn_id=state["turn_id"],
        step_id=len(state.get("handoff_digests", [])) + 1,
        from_node="intake_extractor", to_node="supervisor",
        decision_reason=f"extracted_{next_attachment.doc_type}",
        inputs_digest=inputs_digest, outputs_digest=env_digest,
        started_at=started_at, completed_at=completed_at,
        tokens_in=envelope.cost.vlm_input_tokens,
        tokens_out=envelope.cost.vlm_output_tokens,
        cost_usd=cost,
    )

    # Mark the attachment as processed using its ORIGINAL key (whatever the
    # supervisor's _has_extraction_for() will look up next hop). Also record
    # the newly-minted document_reference_id from the FHIR upload so
    # bookkeeping carries both -- defensive against supervisor + worker
    # disagreeing on which identifier matters.
    original_key = next_attachment.document_reference_id or next_attachment.file_ref
    new_key = envelope.document_reference_id
    processed_ids = [original_key]
    if new_key and new_key != original_key:
        processed_ids.append(new_key)

    return {
        "extraction_digests": [env_digest],
        "processed_attachment_ids": processed_ids,
        "handoff_digests": [cas.put(log)],
        "hop_count": state.get("hop_count", 0) + 1,
    }


# ---------------------------------------------------------------------------
# evidence_retriever
# ---------------------------------------------------------------------------


def evidence_retriever(state: TurnState, cas: ContentAddressedStore) -> dict[str, Any]:
    """Run hybrid RAG retrieval over the guideline corpus.

    Captures the per-stage trace (BM25/dense/RRF/rerank counts + scores) and
    persists it to CAS so the HTTP layer can surface stage-level visibility
    in ChatResponse. See agent.rag.retrieve.retrieve_with_trace.
    """
    from agent.rag.retrieve import retrieve_with_trace

    started_at = datetime.now(timezone.utc)
    query = state.get("user_message", "")
    inputs_digest = cas.put({"query": query})

    chunks, trace = retrieve_with_trace(query)
    completed_at = datetime.now(timezone.utc)

    new_digests: list[str] = [cas.put(c) for c in chunks]
    trace_digest: str = cas.put(trace)
    outputs_digest = cas.put(
        {"evidence_digests": new_digests, "retrieval_trace_digest": trace_digest},
    )

    log = _new_handoff(
        turn_id=state["turn_id"],
        step_id=len(state.get("handoff_digests", [])) + 1,
        from_node="evidence_retriever", to_node="supervisor",
        decision_reason=f"retrieved_{len(new_digests)}_chunks",
        inputs_digest=inputs_digest, outputs_digest=outputs_digest,
        started_at=started_at, completed_at=completed_at,
    )
    return {
        "evidence_digests": new_digests,
        "retrieval_trace_digests": [trace_digest],
        "handoff_digests": [cas.put(log)],
        "hop_count": state.get("hop_count", 0) + 1,
    }


# ---------------------------------------------------------------------------
# answerer
# ---------------------------------------------------------------------------


_ANSWERER_SYSTEM_PROMPT = """\
You are Clinical Co-Pilot, a concise primary-care assistant. You are NOT a
licensed clinician; you do not diagnose or prescribe.

Hard rules:
  1. Every clinical claim must be supported by either an extracted lab/intake
     fact (cited [LAB ...] or [INTAKE ...]) or a guideline chunk (cited
     [GUIDELINE ...]). Do not state clinical facts you cannot cite.
  2. If evidence + extractions are insufficient, say so. Do not invent values.
  3. Keep responses short. Bullets only when the user asked a multi-part
     question.

Cite inline like:
  "Glucose was 112 mg/dL [LAB:1] which is above the 70-99 reference range
   [LAB:1]. The 2018 AHA/ACC guideline recommends LDL <100 [GUIDELINE:1]."
"""


def _format_extractions(envelopes: list[ExtractionEnvelope]) -> str:
    parts: list[str] = []
    for i, env in enumerate(envelopes, start=1):
        if env.doc_type == "lab_pdf":
            ext = env.extraction
            facility = getattr(ext, "lab_facility", None) or "(unknown facility)"
            collection = getattr(ext, "collection_date", None) or ""
            parts.append(f"[LAB:{i}] {facility} {collection}".strip())
            for r in ext.results:
                val = r.value_numeric if r.value_numeric is not None else r.value_text
                parts.append(
                    f"  - {r.test_name}: {val} {r.unit or ''} "
                    f"[{r.abnormal_flag.value}] ref {r.reference_range or '-'}"
                )
        else:
            ext = env.extraction
            d = ext.demographics
            parts.append(f"[INTAKE:{i}] {d.first_name or ''} {d.last_name or ''}".strip())
            if ext.chief_concern:
                parts.append(f"  - Chief concern: {ext.chief_concern.text}")
            if ext.medications:
                meds = "; ".join(f"{m.name} {m.dose or ''}".strip() for m in ext.medications)
                parts.append(f"  - Medications: {meds}")
            if ext.allergies:
                parts.append(f"  - Allergies: {'; '.join(a.substance for a in ext.allergies)}")
            if ext.family_history:
                fh = "; ".join(f"{f.relation.value}/{f.condition}" for f in ext.family_history)
                parts.append(f"  - Family hx: {fh}")
    return "\n".join(parts) if parts else "(no extractions on this turn)"


def _format_evidence(chunks: list[EvidenceChunk]) -> str:
    parts: list[str] = []
    for i, c in enumerate(chunks, start=1):
        parts.append(f"[GUIDELINE:{i}] {c.guideline_id} ({c.section})")
        parts.append(f"  {c.text}")
    return "\n".join(parts) if parts else "(no guideline evidence retrieved)"


def answerer(state: TurnState, cas: ContentAddressedStore) -> dict[str, Any]:
    """Compose the final response from collected extractions + evidence."""
    started_at = datetime.now(timezone.utc)
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()

    extractions: list[ExtractionEnvelope] = [
        cas.get_as(d, ExtractionEnvelope)
        for d in state.get("extraction_digests", []) or []
    ]
    evidence: list[EvidenceChunk] = [
        cas.get_as(d, EvidenceChunk)
        for d in state.get("evidence_digests", []) or []
    ]

    user_block = (
        f"User message:\n{state.get('user_message', '')}\n\n"
        f"Extracted facts:\n{_format_extractions(extractions)}\n\n"
        f"Guideline evidence:\n{_format_evidence(evidence)}\n"
    )
    inputs_digest = cas.put({"user_block_len": len(user_block),
                             "n_extractions": len(extractions),
                             "n_evidence": len(evidence)})

    if not api_key:
        answer = (
            "I couldn't reach the language model to compose a response, but I have "
            f"{len(extractions)} extraction(s) and {len(evidence)} guideline "
            "snippet(s) available. Please retry."
        )
        completed_at = datetime.now(timezone.utc)
        outputs_digest = cas.put({"answer": answer, "degraded": True})
        log = _new_handoff(
            turn_id=state["turn_id"],
            step_id=len(state.get("handoff_digests", [])) + 1,
            from_node="answerer", to_node="END",
            decision_reason="no_openai_key_degraded",
            inputs_digest=inputs_digest, outputs_digest=outputs_digest,
            started_at=started_at, completed_at=completed_at,
        )
        return {
            "answer": answer,
            "handoff_digests": [cas.put(log)],
            "hop_count": state.get("hop_count", 0) + 1,
        }

    from openai import OpenAI
    client = OpenAI(api_key=api_key, max_retries=3)
    model = os.environ.get("VLM_MODEL", "gpt-4o-mini")
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": _ANSWERER_SYSTEM_PROMPT},
            {"role": "user", "content": user_block},
        ],
        max_tokens=512,
        temperature=0.2,
    )
    answer = (resp.choices[0].message.content or "").strip()
    usage = resp.usage
    tokens_in = int(getattr(usage, "prompt_tokens", 0) or 0)
    tokens_out = int(getattr(usage, "completion_tokens", 0) or 0)
    cost = _compute_cost_usd(model, tokens_in, tokens_out)

    completed_at = datetime.now(timezone.utc)
    outputs_digest = cas.put({"answer": answer, "model": model})
    log = _new_handoff(
        turn_id=state["turn_id"],
        step_id=len(state.get("handoff_digests", [])) + 1,
        from_node="answerer", to_node="END",
        decision_reason="composed_final_answer",
        inputs_digest=inputs_digest, outputs_digest=outputs_digest,
        started_at=started_at, completed_at=completed_at,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost,
    )
    return {
        "answer": answer,
        "handoff_digests": [cas.put(log)],
        "hop_count": state.get("hop_count", 0) + 1,
        "next_action": "END",
    }


__all__ = ["intake_extractor", "evidence_retriever", "answerer"]
