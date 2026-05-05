"""Unit tests for agent.runtime.supervisor.decide().

Pure routing logic -- no LLM calls. Each test passes an injected
`classifier` callable so the clinical-concept branch is deterministic.

Coverage targets the 4 routing rules in priority order:
  1. hop_count >= MAX -> answerer (graceful degradation)
  2. unprocessed attachment -> intake_extractor
  3. clinical question + no evidence -> evidence_retriever
  4. otherwise -> answerer
"""

from __future__ import annotations

import pytest

from agent.runtime import supervisor as supervisor_mod
from agent.runtime.supervisor import (
    MAX_HOPS_PER_TURN,
    _has_extraction_for,
    _question_references_clinical_concept,
    decide,
)
from agent.runtime.turn_state import AttachmentDescriptor, initial_state


@pytest.fixture(autouse=True)
def _clear_classifier_cache():
    supervisor_mod._CLASSIFIER_CACHE.clear()
    yield
    supervisor_mod._CLASSIFIER_CACHE.clear()


def _state_with(**overrides):
    base = initial_state(
        turn_id="t-test",
        patient_id="Patient/abc",
        user_role="PHYSICIAN",
        user_message="hi",
        attachments=[],
    )
    base.update(overrides)
    return base


# ─── Rule 1: hop cap ─────────────────────────────────────────────────────


def test_hop_cap_routes_to_answerer():
    s = _state_with(
        hop_count=MAX_HOPS_PER_TURN,
        attachments=[AttachmentDescriptor(doc_type="lab_pdf", file_ref="/tmp/a.pdf")],
    )
    assert decide(s) == "answerer"


def test_hop_cap_off_by_one():
    s = _state_with(
        hop_count=MAX_HOPS_PER_TURN - 1,
        attachments=[AttachmentDescriptor(doc_type="lab_pdf", file_ref="/tmp/a.pdf")],
    )
    assert decide(s) == "intake_extractor"


# ─── Rule 2: unprocessed attachment ──────────────────────────────────────


def test_unprocessed_attachment_routes_to_intake_extractor():
    s = _state_with(attachments=[
        AttachmentDescriptor(doc_type="lab_pdf", file_ref="/tmp/a.pdf",
                             document_reference_id="DocumentReference/abc"),
    ])
    assert decide(s) == "intake_extractor"


def test_already_processed_attachment_skipped():
    s = _state_with(
        attachments=[AttachmentDescriptor(
            doc_type="lab_pdf", file_ref="/tmp/a.pdf",
            document_reference_id="DocumentReference/abc",
        )],
        processed_attachment_ids=["DocumentReference/abc"],
        user_message="hello",
    )
    assert decide(s) == "answerer"


def test_processed_lookup_falls_back_to_file_ref():
    s = _state_with(
        attachments=[AttachmentDescriptor(doc_type="lab_pdf", file_ref="/tmp/a.pdf")],
        processed_attachment_ids=["/tmp/a.pdf"],
        user_message="hello",
    )
    assert decide(s) == "answerer"


def test_partial_processed_routes_to_extractor_for_remainder():
    s = _state_with(
        attachments=[
            AttachmentDescriptor(doc_type="lab_pdf", file_ref="/tmp/a.pdf",
                                 document_reference_id="DocumentReference/a"),
            AttachmentDescriptor(doc_type="intake_form", file_ref="/tmp/b.pdf",
                                 document_reference_id="DocumentReference/b"),
        ],
        processed_attachment_ids=["DocumentReference/a"],
    )
    assert decide(s) == "intake_extractor"


# ─── Rule 3: clinical question + no evidence ─────────────────────────────


def test_clinical_keyword_short_circuits_to_evidence_retriever():
    s = _state_with(user_message="What does USPSTF recommend for colonoscopy at 50?")
    assert decide(s) == "evidence_retriever"


def test_lab_question_routes_to_evidence():
    s = _state_with(user_message="Is this lab abnormal?")
    assert decide(s) == "evidence_retriever"


def test_evidence_already_present_skips_retrieval():
    s = _state_with(user_message="Is this LDL concerning?", evidence_digests=["abc123"])
    assert decide(s) == "answerer"


def test_ambiguous_message_uses_classifier_yes():
    s = _state_with(user_message="The report is unusual today.")
    assert decide(s, classifier=lambda _: True) == "evidence_retriever"


def test_ambiguous_message_uses_classifier_no():
    s = _state_with(user_message="Send me the previous summary.")
    assert decide(s, classifier=lambda _: False) == "answerer"


# ─── Rule 4: trivial / off-topic ─────────────────────────────────────────


def test_greeting_routes_to_answerer():
    s = _state_with(user_message="hello")
    assert decide(s) == "answerer"


def test_appointment_question_routes_to_answerer():
    s = _state_with(user_message="What time is my appointment?")
    assert decide(s) == "answerer"


# ─── Composite ───────────────────────────────────────────────────────────


def test_attachment_and_clinical_question_extracts_first():
    s = _state_with(
        attachments=[AttachmentDescriptor(
            doc_type="lab_pdf", file_ref="/tmp/a.pdf",
            document_reference_id="DocumentReference/abc",
        )],
        user_message="Is this LDL concerning?",
    )
    assert decide(s) == "intake_extractor"


def test_post_extraction_clinical_question_goes_to_evidence():
    s = _state_with(
        attachments=[AttachmentDescriptor(
            doc_type="lab_pdf", file_ref="/tmp/a.pdf",
            document_reference_id="DocumentReference/abc",
        )],
        processed_attachment_ids=["DocumentReference/abc"],
        user_message="Is this LDL concerning?",
    )
    assert decide(s) == "evidence_retriever"


def test_full_pipeline_terminates_at_answerer():
    s = _state_with(
        attachments=[AttachmentDescriptor(
            doc_type="lab_pdf", file_ref="/tmp/a.pdf",
            document_reference_id="DocumentReference/abc",
        )],
        processed_attachment_ids=["DocumentReference/abc"],
        user_message="Is this LDL concerning?",
        evidence_digests=["chunk-digest-1"],
    )
    assert decide(s) == "answerer"


# ─── Classifier helper ───────────────────────────────────────────────────


def test_classifier_short_circuit_clinical_keywords():
    sentinel = {"called": False}

    def classifier(_msg):
        sentinel["called"] = True
        return False

    assert _question_references_clinical_concept(
        "What about her A1C?", classifier=classifier,
    )
    assert not sentinel["called"]


def test_classifier_short_circuit_greetings():
    sentinel = {"called": False}

    def classifier(_msg):
        sentinel["called"] = True
        return True

    assert not _question_references_clinical_concept(
        "hello there", classifier=classifier,
    )
    assert not sentinel["called"]


def test_classifier_falls_through_for_ambiguous():
    seen = []

    def classifier(msg):
        seen.append(msg)
        return True

    msg = "Tell me more."
    assert _question_references_clinical_concept(msg, classifier=classifier)
    assert seen == [msg]


def test_has_extraction_for_doc_id_and_file_ref():
    a_with_id = AttachmentDescriptor(
        doc_type="lab_pdf", file_ref="/tmp/a.pdf",
        document_reference_id="DocumentReference/x",
    )
    a_no_id = AttachmentDescriptor(doc_type="intake_form", file_ref="/tmp/b.pdf")
    s = _state_with(processed_attachment_ids=["DocumentReference/x", "/tmp/b.pdf"])
    assert _has_extraction_for(a_with_id, s)
    assert _has_extraction_for(a_no_id, s)
    s_empty = _state_with()
    assert not _has_extraction_for(a_with_id, s_empty)
    assert not _has_extraction_for(a_no_id, s_empty)
