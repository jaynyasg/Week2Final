"""HTTP /agent/chat dispatch into the W2 LangGraph supervisor (Option B).

These tests cover:

  * Dispatcher logic: requests with ``attachments`` are routed to the graph
    runner; requests without attachments still use the Week-1 RGV scaffold.
  * Request validation: invalid base64, ``data:`` URL prefix, and too-many
    attachments produce 422 at the FastAPI/Pydantic layer.
  * Response mapping: ``GraphTurnResult`` fields surface as the new
    ``extraction_summaries`` / ``evidence_citations`` / ``extraction_cost_usd``
    fields on ``ChatResponse``; all original ``ChatResponse`` keys remain
    populated (with neutral defaults for the verify/tool_results axis).
  * Backward compat: requests without ``attachments`` get default-empty values
    for the three new fields.

The graph runner is stubbed via FastAPI's ``dependency_overrides`` -- this
exercises every byte of the dispatcher and response mapping without needing
``langgraph``, an OpenAI key, or live VLM extraction. A separate live
end-to-end test (under ``test_graph_live.py``) covers the real pipeline.
"""

from __future__ import annotations

import base64
from typing import Annotated, Any

import pytest
from fastapi import Header, Request
from fastapi.testclient import TestClient

from agent.http.deps import (
    get_chat_turn_runner,
    get_graph_chat_turn_runner,
    resolve_agent_role,
)
from agent.http.schemas import ChatResponse
from agent.services.chat_turn import (
    GraphTurnResult,
    run_scaffold_chat_turn,
)
from agent.http.schemas import EvidenceCitation, ExtractionSummary


def _fake_physician(
    _request: Request,
    _authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    _cookie: Annotated[str | None, Header(alias="Cookie")] = None,
) -> str:
    return "PHYSICIAN"


# ---------------------------------------------------------------------------
# Stub graph runner
# ---------------------------------------------------------------------------


def _make_stub_graph_runner(
    *,
    extraction_summaries: list[ExtractionSummary] | None = None,
    citations: list[EvidenceCitation] | None = None,
    extraction_cost_usd: str = "0.012",
    assistant_message: str = "Glucose is elevated [LAB:1] vs guideline [GUIDELINE:1].",
):
    """Produce a stub callable that mirrors run_graph_chat_turn's shape.

    The stub records the kwargs it was called with on its ``calls`` attribute
    so tests can assert dispatcher pass-through behavior.
    """

    def _runner(**kwargs: Any) -> GraphTurnResult:
        _runner.calls.append(kwargs)
        return GraphTurnResult(
            assistant_message=assistant_message,
            messages=[
                *kwargs.get("messages", []),
                {"role": "user", "content": kwargs.get("user_message", "")},
                {"role": "assistant", "content": assistant_message},
            ],
            extraction_summaries=extraction_summaries or [
                ExtractionSummary(
                    doc_type="lab_pdf",
                    document_reference_id="DocRef/stub-1",
                    n_results=4,
                    n_abnormal=2,
                    cost_usd="0.012",
                    latency_ms=350,
                )
            ],
            evidence_citations=citations or [
                EvidenceCitation(
                    chunk_id="chunk-aha-ldl",
                    section="Lipid management",
                    url="https://example.org/aha-2018-ldl",
                ),
            ],
            extraction_cost_usd=extraction_cost_usd,
        )

    _runner.calls = []
    return _runner


# Tiny valid PDF-ish base64 -- the Pydantic validator requires decodable
# base64 only; we never actually parse this since the graph runner is stubbed.
_DUMMY_B64 = base64.b64encode(b"%PDF-1.4 stub bytes for dispatcher test").decode()


# ---------------------------------------------------------------------------
# Dispatcher behavior
# ---------------------------------------------------------------------------


def test_chat_with_attachments_dispatches_to_graph_runner(app) -> None:
    """One attachment in the request -> graph runner is called, scaffold is not."""
    app.dependency_overrides[resolve_agent_role] = _fake_physician
    stub_graph = _make_stub_graph_runner()
    app.dependency_overrides[get_graph_chat_turn_runner] = lambda: stub_graph

    def _scaffold_must_not_run(**_kw):  # pragma: no cover - asserted not-called
        raise AssertionError(
            "Scaffold runner must NOT be invoked when attachments are present"
        )

    app.dependency_overrides[get_chat_turn_runner] = lambda: _scaffold_must_not_run

    with TestClient(app) as client:
        r = client.post(
            "/agent/chat",
            json={
                "patient_id": "pat-graph-1",
                "user_message": "Anything notable in this lab?",
                "messages": [],
                "attachments": [
                    {
                        "doc_type": "lab_pdf",
                        "filename": "labs.pdf",
                        "content_base64": _DUMMY_B64,
                    }
                ],
            },
            headers={"Authorization": "Bearer test"},
        )
    assert r.status_code == 200, r.text
    data = r.json()
    # Graph runner was invoked exactly once with the patient_id we sent.
    assert len(stub_graph.calls) == 1
    call = stub_graph.calls[0]
    assert call["patient_id"] == "pat-graph-1"
    assert call["user_role"] == "PHYSICIAN"
    assert len(call["attachments"]) == 1
    # Response carries the stub's structured-extraction signal.
    assert data["assistant_message"].startswith("Glucose is elevated")
    assert data["extraction_summaries"][0]["doc_type"] == "lab_pdf"
    assert data["extraction_summaries"][0]["n_results"] == 4
    assert data["extraction_summaries"][0]["n_abnormal"] == 2
    assert data["evidence_citations"][0]["chunk_id"] == "chunk-aha-ldl"
    assert data["extraction_cost_usd"] == "0.012"
    # Verify/retry axis stays at neutral defaults for the graph path.
    assert data["verified"] is True
    assert data["verify_retry_count"] == 0
    assert data["verification_notes"] == []
    assert data["tool_result_keys"] == []
    assert data["tool_execution_summary"] is None


def test_chat_without_attachments_uses_scaffold_runner(app) -> None:
    """Empty ``attachments`` -> scaffold runner runs, graph runner is not invoked.

    Also asserts the new structured-extraction fields are present with neutral
    defaults so existing clients don't break and new clients can read them
    unconditionally.
    """
    app.dependency_overrides[resolve_agent_role] = _fake_physician

    def _graph_must_not_run(**_kw):  # pragma: no cover - asserted not-called
        raise AssertionError(
            "Graph runner must NOT be invoked when attachments are absent"
        )

    app.dependency_overrides[get_graph_chat_turn_runner] = lambda: _graph_must_not_run

    with TestClient(app) as client:
        r = client.post(
            "/agent/chat",
            json={
                "patient_id": "pat-scaffold-1",
                "user_message": "no attachments here",
                "messages": [],
            },
            headers={"Authorization": "Bearer test"},
        )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["extraction_summaries"] == []
    assert data["evidence_citations"] == []
    assert data["extraction_cost_usd"] == "0"
    # And the scaffold path still produced a response.
    assert data["assistant_message"]
    assert data["messages"][-1]["role"] == "assistant"


# ---------------------------------------------------------------------------
# Request validation (Pydantic-layer; route never reached)
# ---------------------------------------------------------------------------


def test_chat_with_attachments_rejects_invalid_base64(app) -> None:
    app.dependency_overrides[resolve_agent_role] = _fake_physician
    with TestClient(app) as client:
        r = client.post(
            "/agent/chat",
            json={
                "patient_id": "p",
                "user_message": "hi",
                "attachments": [
                    {
                        "doc_type": "lab_pdf",
                        "filename": "a.pdf",
                        "content_base64": "not!!valid!!base64",
                    }
                ],
            },
            headers={"Authorization": "Bearer test"},
        )
    assert r.status_code == 422, r.text


def test_chat_with_attachments_rejects_data_url_prefix(app) -> None:
    """Clients must strip the ``data:application/pdf;base64,`` prefix themselves."""
    app.dependency_overrides[resolve_agent_role] = _fake_physician
    payload = "data:application/pdf;base64," + _DUMMY_B64
    with TestClient(app) as client:
        r = client.post(
            "/agent/chat",
            json={
                "patient_id": "p",
                "user_message": "hi",
                "attachments": [
                    {
                        "doc_type": "lab_pdf",
                        "filename": "a.pdf",
                        "content_base64": payload,
                    }
                ],
            },
            headers={"Authorization": "Bearer test"},
        )
    assert r.status_code == 422, r.text
    body = r.text.lower()
    assert "data:" in body or "base64" in body  # error message names the issue


@pytest.mark.parametrize("n", [5, 6, 10])
def test_chat_rejects_more_than_four_attachments(app, n: int) -> None:
    app.dependency_overrides[resolve_agent_role] = _fake_physician
    attachments = [
        {
            "doc_type": "lab_pdf",
            "filename": f"a{i}.pdf",
            "content_base64": _DUMMY_B64,
        }
        for i in range(n)
    ]
    with TestClient(app) as client:
        r = client.post(
            "/agent/chat",
            json={
                "patient_id": "p",
                "user_message": "hi",
                "attachments": attachments,
            },
            headers={"Authorization": "Bearer test"},
        )
    assert r.status_code == 422, r.text


# ---------------------------------------------------------------------------
# Response shape
# ---------------------------------------------------------------------------


def test_chat_with_attachments_response_keys_match_chat_response_model(app) -> None:
    """Adding ``extraction_summaries`` / ``evidence_citations`` /
    ``extraction_cost_usd`` keeps response keys exactly aligned with
    ``ChatResponse.model_fields`` (no drift, no surprise nulls)."""
    app.dependency_overrides[resolve_agent_role] = _fake_physician
    app.dependency_overrides[get_graph_chat_turn_runner] = lambda: _make_stub_graph_runner()

    expected = set(ChatResponse.model_fields.keys())
    with TestClient(app) as client:
        r = client.post(
            "/agent/chat",
            json={
                "patient_id": "p",
                "user_message": "Check labs",
                "attachments": [
                    {
                        "doc_type": "lab_pdf",
                        "filename": "labs.pdf",
                        "content_base64": _DUMMY_B64,
                    }
                ],
            },
            headers={"Authorization": "Bearer test"},
        )
    assert r.status_code == 200, r.text
    assert set(r.json().keys()) == expected


def test_chat_with_intake_attachment_summary_uses_intake_axis(app) -> None:
    """An intake_form ExtractionSummary populates medications/allergies/family_history,
    not n_results."""
    app.dependency_overrides[resolve_agent_role] = _fake_physician
    intake_summary = ExtractionSummary(
        doc_type="intake_form",
        document_reference_id="DocRef/intake-1",
        n_results=0,
        n_abnormal=0,
        n_medications=3,
        n_allergies=1,
        n_family_history=2,
        cost_usd="0.009",
        latency_ms=420,
    )
    app.dependency_overrides[get_graph_chat_turn_runner] = lambda: _make_stub_graph_runner(
        extraction_summaries=[intake_summary],
    )
    with TestClient(app) as client:
        r = client.post(
            "/agent/chat",
            json={
                "patient_id": "p",
                "user_message": "Summarize intake",
                "attachments": [
                    {
                        "doc_type": "intake_form",
                        "filename": "intake.pdf",
                        "content_base64": _DUMMY_B64,
                    }
                ],
            },
            headers={"Authorization": "Bearer test"},
        )
    assert r.status_code == 200, r.text
    data = r.json()
    summary = data["extraction_summaries"][0]
    assert summary["doc_type"] == "intake_form"
    assert summary["n_medications"] == 3
    assert summary["n_allergies"] == 1
    assert summary["n_family_history"] == 2
    assert summary["n_results"] == 0


# ---------------------------------------------------------------------------
# Backward-compat smoke: scaffold default-shape unchanged
# ---------------------------------------------------------------------------


def test_chat_scaffold_default_response_has_new_fields_with_defaults(app) -> None:
    """A request with no attachments returns the historical scaffold response
    plus the three new optional fields at neutral defaults. This locks in the
    contract for clients that still send the Week-1 payload shape."""
    app.dependency_overrides[resolve_agent_role] = _fake_physician
    # Force the scaffold path and ensure even with the default scaffold
    # behavior we get the new fields populated as defaults.
    app.dependency_overrides[get_chat_turn_runner] = lambda: run_scaffold_chat_turn
    with TestClient(app) as client:
        r = client.post(
            "/agent/chat",
            json={
                "patient_id": "p",
                "user_message": "Plain Week-1 request shape",
                "messages": [],
            },
            headers={"Authorization": "Bearer test"},
        )
    assert r.status_code == 200, r.text
    data = r.json()
    # Original axis still carries verify=True / retry=0 from scaffold success.
    assert data["verified"] is True
    assert data["verify_retry_count"] == 0
    # New axis carries default-empty values.
    assert data["extraction_summaries"] == []
    assert data["evidence_citations"] == []
    assert data["extraction_cost_usd"] == "0"
