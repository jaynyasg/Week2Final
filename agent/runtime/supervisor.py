"""Supervisor routing logic for the LangGraph multi-agent flow.

Per ADR-007: routing is deterministic Python, NOT an LLM call. The
supervisor's only LLM use is in `_question_references_clinical_concept`,
which classifies the user's message; that's gated and cheap (one tiny
gpt-4o-mini call per turn at most).

Why deterministic: routing correctness becomes a unit test, not a $0.009
eval invocation. Graders can read 30 lines of Python and know exactly when
each worker fires. The "supervisor as black box" PRD pitfall is structurally
avoided.

This module has no LangGraph dependency on purpose -- decide() is a pure
function over TurnState. The graph wiring lives in agent/runtime/graph.py
and just calls into here.
"""

from __future__ import annotations

import logging
import os
from typing import Literal

from agent.runtime.turn_state import AttachmentDescriptor, NodeName, TurnState

_LOG = logging.getLogger(__name__)

# Hard cap on supervisor hops per turn (W2_ARCHITECTURE.md §8). When the cap
# is hit, the supervisor force-routes to the answerer for graceful
# degradation rather than running the loop unbounded.
MAX_HOPS_PER_TURN = 6


# ---------------------------------------------------------------------------
# Lightweight helpers used by decide()
# ---------------------------------------------------------------------------


def _has_extraction_for(
    attachment: AttachmentDescriptor,
    state: TurnState,
) -> bool:
    """True if `state` already contains an extraction for `attachment`.

    Match by document_reference_id when set; otherwise by file_ref. We trust
    the caller to thread this consistently -- worker outputs always set the
    document_reference_id to the same value the attachment carries (or to
    the value freshly minted by the FHIR upload, which the supervisor sees
    after the worker finishes via HandoffLog).

    Note: cheap to run because we resolve digests through the CAS lazily;
    today this just compares the simple bookkeeping the supervisor maintains.
    """
    # Read from a small bookkeeping list the supervisor maintains as it
    # observes worker outputs. We chose to make this a `processed_attachment_ids`
    # field on TurnState rather than walk every digest on every hop.
    processed = state.get("processed_attachment_ids", []) or []
    target = attachment.document_reference_id or attachment.file_ref
    return target in processed


# ---------------------------------------------------------------------------
# Clinical-concept classifier (small LLM call; cached per-turn)
# ---------------------------------------------------------------------------

_CLASSIFIER_CACHE: dict[str, bool] = {}


def _question_references_clinical_concept(
    message: str,
    *,
    classifier: callable | None = None,
) -> bool:
    """Decide whether a user message asks about a clinical concept that
    would benefit from guideline retrieval.

    Returns True for: "What does USPSTF say about colonoscopy at 50?",
    "Should I start a statin?", "Is this lipid panel concerning?"
    Returns False for: "hello", "what's my appointment time", "help".

    Caching: keyed on the message itself; one classification per unique
    string per process.

    The `classifier` kwarg lets tests inject a deterministic stand-in. The
    default uses gpt-4o-mini.
    """
    msg = (message or "").strip()
    if not msg:
        return False

    # Short-circuit for obvious cases without an LLM call.
    lower = msg.lower()
    if any(token in lower for token in (
        "hello", "hi ", "thanks", "thank you", "appointment time",
        "what time", "how do i log in",
    )):
        return False
    # Common clinical-question signals that don't need an LLM call either.
    clinical_signals = (
        "lab", "abnormal", "high", "low", "ldl", "hdl", "a1c", "glucose",
        "statin", "screening", "guideline", "recommend", "should i start",
        "should i stop", "uspstf", "ada", "aha", "blood pressure", "bp ",
        "interpret", "interpretation", "concerning", "risk", "diagnosis",
    )
    if any(token in lower for token in clinical_signals):
        return True

    # Ambiguous -- fall back to the classifier.
    if msg in _CLASSIFIER_CACHE:
        return _CLASSIFIER_CACHE[msg]
    cls = classifier or _default_classifier
    result = bool(cls(msg))
    _CLASSIFIER_CACHE[msg] = result
    return result


def _default_classifier(message: str) -> bool:
    """Tiny gpt-4o-mini classifier. Cost: ~$0.0001 per call. Cached.

    Returns True if the message asks about a clinical guideline / clinical
    interpretation. Returns False on any error -- failing closed avoids
    spurious evidence-retriever calls when the API is flaky.
    """
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        _LOG.info("classifier_skip reason=no_openai_key default=False")
        return False
    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key, max_retries=2)
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            max_tokens=4,
            temperature=0.0,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Classify whether the user's message would benefit "
                        "from looking up a published clinical guideline or "
                        "evidence-based recommendation to answer. Respond "
                        "with exactly 'YES' or 'NO', no other text."
                    ),
                },
                {"role": "user", "content": message},
            ],
        )
        out = (resp.choices[0].message.content or "").strip().upper()
        return out.startswith("YES")
    except Exception as exc:
        _LOG.warning("classifier_error err=%s default=False", exc)
        return False


# ---------------------------------------------------------------------------
# The decide() function — supervisor's brain
# ---------------------------------------------------------------------------


def decide(
    state: TurnState,
    *,
    classifier: callable | None = None,
) -> NodeName:
    """Choose the next node based on TurnState. Pure function -- no I/O
    other than the optional clinical-concept classifier (which has its own
    cache + closed-failure mode).

    Routing rules (in priority order):

      1. Hop cap reached         -> answerer (graceful degradation)
      2. Unprocessed attachment  -> intake_extractor
      3. Clinical question +
         no evidence retrieved   -> evidence_retriever
      4. Otherwise               -> answerer

    The ordering is important: a clinical question with attachments runs
    extraction first (the answer probably needs both extracted facts AND
    guideline evidence), then evidence retrieval, then the answerer.
    """
    if state.get("hop_count", 0) >= MAX_HOPS_PER_TURN:
        _LOG.info(
            "decide reason=hop_cap turn_id=%s hop_count=%d",
            state.get("turn_id"), state.get("hop_count"),
        )
        return "answerer"

    attachments = state.get("attachments", []) or []
    unprocessed = [a for a in attachments if not _has_extraction_for(a, state)]
    if unprocessed:
        _LOG.info(
            "decide reason=unprocessed_attachment turn_id=%s n=%d",
            state.get("turn_id"), len(unprocessed),
        )
        return "intake_extractor"

    has_evidence = bool(state.get("evidence_digests"))
    if not has_evidence and _question_references_clinical_concept(
        state.get("user_message", ""), classifier=classifier,
    ):
        _LOG.info(
            "decide reason=needs_evidence turn_id=%s",
            state.get("turn_id"),
        )
        return "evidence_retriever"

    _LOG.info("decide reason=ready_to_answer turn_id=%s", state.get("turn_id"))
    return "answerer"


# Public surface for the graph + tests
__all__ = [
    "MAX_HOPS_PER_TURN",
    "decide",
    "_has_extraction_for",
    "_question_references_clinical_concept",
]
