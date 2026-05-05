"""LangGraph worker node implementations.

Three workers:
  - intake_extractor: wraps attach_and_extract for the next unprocessed attachment
  - evidence_retriever: wraps agent.rag.retrieve over the corpus
  - answerer: composes the final response from extractions + evidence

Each worker is a function (state, cas) -> state-delta. The supervisor wires
them via the LangGraph builder in agent/runtime/graph.py. Workers never
mutate state directly -- they return a partial dict that LangGraph merges
via the reducer annotations on TurnState fields.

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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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
    """Process the next unprocessed attachment.

    Picks the first attachment whose document_reference_id (or file_ref) is
    NOT in state["processed_attachment_ids"], runs attach_and_extract on it,
    stores the resulting envelope in the CAS, and returns a state delta with:
      - extraction_digests: [<new digest>]
      - processed_attachment_ids: [<the doc id we just processed>]
      - handoff_digests: [<HandoffLog digest>]
      - hop_count: incremented
    """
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
        # Should not happen if supervisor.decide() is correct, but be defensive.
        completed_at = datetime.now(timezone.utc)
        log = _new_handoff(
            turn_id=state["turn_id"],
            step_id=len(state.get("handoff_digests", [])) + 1,
            from_node="intake_extractor",
            to_node="supervisor",
            decision_reason="no_unprocessed_attachment",
            inputs_digest=None,
            outputs_digest=None,
            started_at=started_at,
            completed_at=completed_at,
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
        cas=cas,  # share the same CAS for traceability
    )
    completed_at = datetime.now(timezone.utc)

    cost = envelope.cost.total_cost_usd
    log = _new_handoff(
        turn_id=state["turn_id"],
        step_id=len(state.get("handoff_digests", [])) + 1,
        from_node="intake_extractor",
        to_node="supervisor",
        decision_reason=f"extracted_{next_attachment.doc_type}",
        inputs_digest=inputs_digest,
        outputs_digest=env_digest,
        started_at=started_at,
        completed_at=completed_at,
        tokens_in=envelope.cost.vlm_input_tokens,
        tokens_out=envelope.cost.vlm_output_tokens,
        cost_usd=cost,
    )
    return {
        "extraction_digests": [env_digest],
        "processed_attachment_ids": [
            envelope.document_reference_id  # canonical id post-upload
        ],
        "handoff_digests": [cas.put(log)],
        "hop_count": state.get("hop_count", 0) + 1,
    }


# ---------------------------------------------------------------------------
# evidence_retriever
# ---------------------------------------------------------------------------


def evidence_retriever(state: TurnState, cas: ContentAddressedStore) -> dict[str, Any]:
    """Run hybrid RAG retrieval over the guideline corpus.

    Each EvidenceChunk gets its own CAS digest. The HandoffLog points at
    the input query digest and the *list* of evidence digests (joined as
    a single content-addressed manifest blob).
    """
    from agent.rag.retrieve import retrieve

    started_at = datetime.now(timezone.utc)
    query = state.get("user_message", "")
    inputs_digest = cas.put({"query": query})

    chunks = retrieve(query)  # uses default corpus + Cohere/no-rerank fallback
    completed_at = datetime.now(timezone.utc)

    new_digests: list[str] = []
    for c in chunks:
        new_digests.append(cas.put(c))

    # Manifest of this hop's outputs
    outputs_digest = cas.put({"evidence_digests": new_digests})

    log = _new_handoff(
        turn_id=state["turn_id"],
        step_id=len(state.get("handoff_digests", [])) + 1,
        from_node="evidence_retriever",
        to_node="supervisor",
        decision_reason=f"retrieved_{len(new_digests)}_chunks",
        inputs_digest=inputs_digest,
        outputs_digest=outputs_digest,
        started_at=started_at,
        completed_at=completed_at,
    )
    return {
        "evidence_digests": new_digests,
        "handoff_digests": [cas.put(log)],
        "hop_count": state.get("hop_count", 0) + 1,
    }


# ---------------------------------------------------------------------------
# answerer
# ---------------------------------------------------------------------------


_ANSWERER_SYSTEM_PROMPT = """\
You are Clinical Co-Pilot, a concise primary-care assistant. You are
NOT a licensed clinician; you do not diagnose or prescribe.

Hard rules:
  1. Every clinical claim you make must be supported by either an
     extracted lab/intake fact (cited as [LAB ...] or [INTAKE ...]) or a
     guideline chunk (cited as [GUIDELINE ...]). Do not state clinical
     facts you cannot cite.
  2. If the evidence + extractions are insufficient to answer, say so
     directly. Do not invent values. Suggest what the user could look up
     or which test they could order.
  3. Keep responses short. Bullets only when the user asked a multi-part
     question.

Format your final answer as plain text. Cite inline like:
  "Glucose was 112 mg/dL [LAB:1] which is above the 70-99 reference
   range [LAB:1]. The 2018 AHA/ACC guideline recommends LDL <100 for
   primary prevention [GUIDELINE:1]."

The numbered references will be auto-resolved from the digests in state.
"""


def _format_extractions_for_prompt(envelopes: list[ExtractionEnvelope]) -> str:
    """Compact representation of all extracted facts for the answerer."""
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
        else:  # intake_form
            ext = env.extraction
            d = ext.demographics
            parts.append(f"[INTAKE:{i}] {d.first_name or ''} {d.last_name or ''}".strip())
            if ext.chief_concern:
                parts.append(f"  - Chief concern: {ext.chief_concern.text}")
            if ext.medications:
                meds = "; ".join(
                    f"{m.name} {m.dose or ''}".strip() for m in ext.medications
                )
                parts.append(f"  - Medications: {meds}")
            if ext.allergies:
                allergies = "; ".join(a.substance for a in ext.allergies)
                parts.append(f"  - Allergies: {allergies}")
            if ext.family_history:
                fh = "; ".join(f"{f.relation.value}/{f.condition}" for f in ext.family_history)
                parts.append(f"  - Family hx: {fh}")
    return "\n".join(parts) if parts else "(no extractions on this turn)"


def _format_evidence_for_prompt(chunks: list[EvidenceChunk]) -> str:
    parts: list[str] = []
    for i, c in enumerate(chunks, start=1):
        parts.append(f"[GUIDELINE:{i}] {c.guideline_id} ({c.section})")
        parts.append(f"  {c.text}")
    return "\n".join(parts) if parts else "(no guideline evidence retrieved)"


def answerer(state: TurnState, cas: ContentAddressedStore) -> dict[str, Any]:
    """Compose the final response from collected extractions and evidence."""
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
        f"Extracted facts:\n{_format_extractions_for_prompt(extractions)}\n\n"
        f"Guideline evidence:\n{_format_evidence_for_prompt(evidence)}\n"
    )
    inputs_digest = cas.put({"user_block_len": len(user_block),
                             "n_extractions": len(extractions),
                             "n_evidence": len(evidence)})

    if not api_key:
        # Graceful degradation: no LLM, return a structured stub answer.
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
        tokens_in=tokens_in, tokens_out=tokens_out, cost_usd=cost,
    )
    _LOG.info(
        "answerer turn_id=%s tokens=%d/%d cost_usd=%s",
        state["turn_id"], tokens_in, tokens_out, cost,
    )
    return {
        "answer": answer,
        "handoff_digests": [cas.put(log)],
        "hop_count": state.get("hop_count", 0) + 1,
    }


__all__ = ["intake_extractor", "evidence_retriever", "answerer"]
