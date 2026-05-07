"""
Conversational turn orchestration.

Two flows live here:

1. ``run_scaffold_chat_turn`` -- the Week-1 retrieve-generate-verify scaffold,
   used when no attachments are present on the turn. Backward-compatible.

2. ``run_graph_chat_turn`` -- the W2 LangGraph supervisor pipeline, used when
   the request carries one or more attachments (lab PDFs, intake forms).
   Decodes inline-base64 blobs to tempfiles, runs ``build_graph(cas).invoke``,
   and maps CAS-backed worker outputs into the HTTP response shape.

The HTTP route (``agent/http/routes_chat.py``) dispatches to one or the other
based on ``body.attachments`` being empty.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import pathlib
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, cast

if TYPE_CHECKING:
    # Imported under TYPE_CHECKING to break the agent.http <-> agent.services
    # circular import while still letting ruff/mypy see the names used in
    # type annotations below. Runtime imports happen inside functions.
    from agent.http.schemas import (
        AttachmentBlob,
        EvidenceCitation,
        ExtractionSummary,
    )

from agent.access.rbac import canonical_agent_role
# NOTE: ``agent.http.schemas`` is intentionally NOT imported at module top.
# Doing so triggers ``agent/http/__init__.py`` -> app.py -> deps.py, and deps.py
# imports ``run_graph_chat_turn`` back from this module -- before this module
# has finished defining it. The result is a partially-initialized ImportError
# any time this module is imported BEFORE ``agent.http.app``. Both call sites
# below import the schema names lazily, which is enough to break the cycle.
from agent.observability.events import log_agent_event
from agent.observability.metrics_counters import inc_category_boundary, inc_chat_turn
from agent.observability.taxonomy import CATEGORY_BOUNDARY_REVIEW, CHAT_TURN_COMPLETE
from agent.runtime.cas import ContentAddressedStore
from agent.runtime.rgv_pipeline import (
    ClinicalTurnState,
    VerifyFn,
    run_retrieve_generate_verify,
)
from agent.runtime.turn_state import (
    AttachmentDescriptor,
    EvidenceChunk,
    initial_state,
)
from agent.schemas import ExtractionEnvelope
from agent.schemas.lab_pdf import AbnormalFlag

_LOG = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Week-1 RGV scaffold path (unchanged)
# ---------------------------------------------------------------------------


def _llm_csv_tools_enabled() -> bool:
    v = (os.environ.get("AGENT_LLM_CSV_TOOLS") or "").strip().lower()
    return v in {"1", "true", "yes"}


def scaffold_retrieve(state: ClinicalTurnState) -> dict[str, object]:
    """Placeholder tool aggregation (no live FHIR in this repo)."""
    if _llm_csv_tools_enabled():
        # Model-driven tools populate ``state.tool_results`` inside the generate step.
        return {
            "patient_id": state.patient_id,
            "user_role": state.user_role,
            "message_count": len(state.messages),
            "retrieve_mode": "llm_csv_tools",
        }
    out: dict[str, object] = {
        "patient_id": state.patient_id,
        "user_role": state.user_role,
        "message_count": len(state.messages),
    }
    # Synthetic dual-category context for observability tests (labs vs vitals boundary flag).
    last_user = ""
    for m in reversed(state.messages):
        if m.get("role") == "user":
            last_user = str(m.get("content", ""))
            break
    if "dual_category_demo" in last_user:
        out["labs_context"] = "synthetic"
        out["vitals_context"] = "synthetic"
    return out


def _scaffold_generate_echo(state: ClinicalTurnState) -> str:
    """Offline / CI placeholder when ``OPENAI_API_KEY`` is unset."""
    last_user = ""
    for m in reversed(state.messages):
        if m.get("role") == "user":
            last_user = str(m.get("content", ""))
            break
    ctx = state.tool_results.get("patient_id", "?")
    return f"(scaffold) Context for patient {ctx}: {last_user}"


def scaffold_generate(state: ClinicalTurnState) -> str:
    """
    LLM-backed reply when ``OPENAI_API_KEY`` is set (e.g. Fly secret); otherwise echo scaffold.

    When ``AGENT_LLM_CSV_TOOLS=1`` and ``OPENAI_API_KEY`` are set, uses **model-chosen**
    function calls against the CSV cohort (see ``agent.services.openai_tool_loop``).

    On transient model errors, returns a short parenthetical so the HTTP layer can still 200;
    operators should watch logs for stack traces.
    """
    if os.environ.get("OPENAI_API_KEY", "").strip():
        try:
            if _llm_csv_tools_enabled():
                from agent.services.openai_tool_loop import complete_chat_openai_with_csv_tools

                return complete_chat_openai_with_csv_tools(state)
            from agent.services.openai_generate import complete_chat_openai

            return complete_chat_openai(state)
        except Exception:
            _LOG.exception("openai_generate_failed")
            return "(LLM unavailable; check logs and OPENAI_API_KEY / model access.)"
    return _scaffold_generate_echo(state)


def scaffold_verify(state: ClinicalTurnState, text: str) -> tuple[bool, str]:
    """
    Placeholder verification: pass when tool bundle present.

    Use ``[[VERIFY_FAIL]]`` in the user message to exercise the bounded retry path:
    first verify pass fails; after pipeline increment, second pass succeeds.
    """
    last_user = ""
    for m in reversed(state.messages):
        if m.get("role") == "user":
            last_user = str(m.get("content", ""))
            break
    if "[[VERIFY_FAIL]]" in last_user:
        if state.verify_retry_count >= 1:
            return True, "recovered after bounded retry"
        return False, "simulated verify failure (first pass)"
    if not state.tool_results:
        return False, "missing tool results"
    return True, "scaffold verify ok"


def run_scaffold_chat_turn(
    *,
    patient_id: str,
    user_role: str,
    session_id: str,
    messages: list[dict[str, object]],
    user_message: str,
    verify: VerifyFn | None = None,
) -> tuple[ClinicalTurnState, str]:
    state = ClinicalTurnState(
        patient_id=patient_id,
        user_role=user_role,
        session_id=session_id,
        messages=list(messages),
    )
    state.messages.append({"role": "user", "content": user_message})
    st, assistant = run_retrieve_generate_verify(
        state,
        retrieve=scaffold_retrieve,
        generate=scaffold_generate,
        verify=verify or scaffold_verify,
    )
    st.messages.append({"role": "assistant", "content": assistant})
    if st.tool_results.get("labs_context") and st.tool_results.get("vitals_context"):
        log_agent_event(
            _LOG,
            CATEGORY_BOUNDARY_REVIEW,
            what="labs_and_vitals_context_same_turn",
            why="synthetic_scaffold_signal",
            duration_ms=st.rgv_duration_ms,
            fallback="human_review_recommended",
            cost_envelope="unknown",
        )
        inc_category_boundary()
    log_agent_event(
        _LOG,
        CHAT_TURN_COMPLETE,
        verified=st.verified,
        verify_retry_count=st.verify_retry_count,
        patient_id=st.patient_id,
        session_id=st.session_id,
        rgv_duration_ms=st.rgv_duration_ms,
        fallback="none" if st.verified else "unverified_response",
        cost_envelope="unknown",
    )
    inc_chat_turn()
    return st, assistant


def new_session_id() -> str:
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# W2 LangGraph supervisor path (Option B bridge)
# ---------------------------------------------------------------------------


_ABNORMAL_FLAGS: frozenset[AbnormalFlag] = frozenset({
    AbnormalFlag.LOW,
    AbnormalFlag.HIGH,
    AbnormalFlag.CRITICAL_LOW,
    AbnormalFlag.CRITICAL_HIGH,
    AbnormalFlag.ABNORMAL,
})


@dataclass
class GraphTurnResult:
    """Bridge-shaped result the route handler maps onto ``ChatResponse``.

    Keeps the supervisor's vocabulary (extractions, evidence) separate from
    the Week-1 RGV state's vocabulary (verified/verify_retry/tool_results) so
    we are not pretending the two pipelines have a 1:1 field mapping.
    """

    assistant_message: str
    messages: list[dict[str, Any]]
    extraction_summaries: list[ExtractionSummary] = field(default_factory=list)
    evidence_citations: list[EvidenceCitation] = field(default_factory=list)
    extraction_cost_usd: str = "0"
    # Per-stage hybrid-retrieval trace from agent.rag.retrieve.retrieve_with_trace.
    # None when no retrieval ran this turn (Week-1 RGV path or attachments-only).
    retrieval_trace: dict[str, Any] | None = None


def _envelope_to_summary(env: ExtractionEnvelope) -> ExtractionSummary:
    """Project an ExtractionEnvelope into the HTTP-shaped ExtractionSummary.

    Lab fields are populated for lab_pdf envelopes; intake fields for
    intake_form envelopes. The other axis stays at 0 so the chat-ui can
    render a single template regardless of doc_type.
    """
    # Lazy import: see module-level comment about the circular-import break.
    from agent.http.schemas import ExtractionSummary

    if env.doc_type == "lab_pdf":
        results = env.extraction.results  # type: ignore[union-attr]
        n_abnormal = sum(1 for r in results if r.abnormal_flag in _ABNORMAL_FLAGS)
        return ExtractionSummary(
            doc_type="lab_pdf",
            document_reference_id=env.document_reference_id,
            n_results=len(results),
            n_abnormal=n_abnormal,
            n_medications=0,
            n_allergies=0,
            n_family_history=0,
            cost_usd=str(env.cost.total_cost_usd),
            latency_ms=env.latency_ms,
        )
    # intake_form
    ext = env.extraction  # type: ignore[union-attr]
    return ExtractionSummary(
        doc_type="intake_form",
        document_reference_id=env.document_reference_id,
        n_results=0,
        n_abnormal=0,
        n_medications=len(ext.medications),
        n_allergies=len(ext.allergies),
        n_family_history=len(ext.family_history),
        cost_usd=str(env.cost.total_cost_usd),
        latency_ms=env.latency_ms,
    )


def _materialize_attachments(
    attachments: list[AttachmentBlob],
    tmp_dir: pathlib.Path,
) -> list[AttachmentDescriptor]:
    """Decode each base64 blob to a unique tempfile under ``tmp_dir``.

    Filenames inside ``tmp_dir`` are positional (``attachment_0.pdf`` etc.) --
    we never trust ``blob.filename`` as a path component. The original
    filename is preserved only on the inbound model for telemetry.
    """
    descriptors: list[AttachmentDescriptor] = []
    for i, blob in enumerate(attachments):
        raw = base64.b64decode(blob.content_base64, validate=True)
        out_path = tmp_dir / f"attachment_{i}.pdf"
        out_path.write_bytes(raw)
        descriptors.append(
            AttachmentDescriptor(
                doc_type=blob.doc_type,
                file_ref=str(out_path),
                document_reference_id=None,  # facts writer mints one at upload
            )
        )
    return descriptors


def _normalize_role_for_state(user_role: str) -> Literal["PHYSICIAN", "NURSE", "ADMIN"]:
    """Coerce the route-resolved role into the TurnState Literal type.

    ``deps.resolve_agent_role`` already canonicalizes via
    ``canonical_agent_role`` (CLINICIAN -> NURSE), but we re-run it defensively
    in case a future caller skips the dependency. Unknowns fall back to NURSE
    (least privilege between the two clinical roles) rather than raising --
    raising here would translate every odd role to a 500.
    """
    role = canonical_agent_role(user_role)
    if role in {"PHYSICIAN", "NURSE", "ADMIN"}:
        return cast(Literal["PHYSICIAN", "NURSE", "ADMIN"], role)
    _LOG.warning("graph_chat_turn_unknown_role role=%s coerced=NURSE", user_role)
    return "NURSE"


def run_graph_chat_turn(
    *,
    patient_id: str,
    user_role: str,
    session_id: str,  # noqa: ARG001 - unused today; kept for API parity + future telemetry
    messages: list[dict[str, Any]],
    user_message: str,
    attachments: list[AttachmentBlob],
    cas: ContentAddressedStore | None = None,
) -> GraphTurnResult:
    """Execute one chat turn through the W2 LangGraph supervisor.

    Tempfile materialization is per-turn and gets cleaned up before return.
    The CAS is also per-turn by default (fresh in-memory store) so worker
    outputs from one turn do not leak across requests; tests can inject one.
    """
    # Lazy-import to keep the module loadable in environments where
    # ``langgraph`` isn't installed (e.g. Week-1 deploy image until Step 8
    # adds W2 runtime deps to ``deploy/requirements-agent.txt``). The Week-1
    # RGV path keeps working in that case; only attachment-bearing requests
    # surface the ImportError, and only at request time.
    from agent.runtime.graph import build_graph
    # Also lazy: see module-level comment about breaking the agent.http
    # <-> agent.services.chat_turn circular import.
    from agent.http.schemas import EvidenceCitation

    tmp_dir = pathlib.Path(tempfile.mkdtemp(prefix="agent_attach_"))
    try:
        descriptors = _materialize_attachments(attachments, tmp_dir)

        turn_id = f"turn_{uuid.uuid4().hex[:12]}"
        role = _normalize_role_for_state(user_role)
        state = initial_state(
            turn_id=turn_id,
            patient_id=patient_id,
            user_role=role,
            user_message=user_message,
            attachments=descriptors,
        )

        store = cas if cas is not None else ContentAddressedStore()
        graph = build_graph(store)
        final = graph.invoke(state)

        # Materialize extraction summaries from CAS pointers
        extraction_summaries: list[ExtractionSummary] = []
        total_cost = Decimal("0")
        for digest in final.get("extraction_digests", []) or []:
            envelope = store.get_as(digest, ExtractionEnvelope)
            extraction_summaries.append(_envelope_to_summary(envelope))
            total_cost += envelope.cost.total_cost_usd

        # Materialize evidence citations, dedup by chunk_id (rerank can repeat)
        seen_chunks: set[str] = set()
        citations: list[EvidenceCitation] = []
        for digest in final.get("evidence_digests", []) or []:
            chunk = store.get_as(digest, EvidenceChunk)
            if chunk.chunk_id in seen_chunks:
                continue
            seen_chunks.add(chunk.chunk_id)
            citations.append(
                EvidenceCitation(
                    chunk_id=chunk.chunk_id,
                    section=chunk.section,
                    url=chunk.url,
                )
            )

        # Materialize the hybrid-retrieval trace (last invocation wins; if
        # multi-hop retrieval ran, take the most recent stage-summary).
        retrieval_trace: dict[str, Any] | None = None
        for digest in final.get("retrieval_trace_digests", []) or []:
            try:
                retrieval_trace = json.loads(store.get(digest))
            except (KeyError, json.JSONDecodeError):
                continue

        assistant_message = final.get("answer") or ""
        out_messages = list(messages) + [
            {"role": "user", "content": user_message},
            {"role": "assistant", "content": assistant_message},
        ]

        log_agent_event(
            _LOG,
            CHAT_TURN_COMPLETE,
            verified=True,
            verify_retry_count=0,
            patient_id=patient_id,
            session_id=session_id,
            n_attachments=len(attachments),
            n_extractions=len(extraction_summaries),
            n_citations=len(citations),
            extraction_cost_usd=str(total_cost),
            fallback="none",
            cost_envelope="known",
        )
        inc_chat_turn()

        return GraphTurnResult(
            assistant_message=assistant_message,
            messages=out_messages,
            extraction_summaries=extraction_summaries,
            evidence_citations=citations,
            extraction_cost_usd=str(total_cost),
            retrieval_trace=retrieval_trace,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
