"""LangGraph state graph factory for the supervisor + 3 workers.

Topology (per W2_ARCHITECTURE §8 + ADR-007):

       ┌───────────────────────────────┐
   ───>│         supervisor            │──┐
       │ (deterministic decide()       │  │ conditional edge
       │  routes by state)             │  │ keyed on next_action
       └────┬─────────┬─────────┬─────┘  │
            │         │         │        │
            ▼         ▼         ▼        ▼
   intake_extractor evidence  answerer  END
            │         │         │
            └─────────┴─────────┘
                  │
                  └──> back to supervisor (workers loop until END)

Workers always go BACK to supervisor; supervisor has the only conditional
edge that can reach END (via the answerer node).
"""

from __future__ import annotations

from typing import Literal

from langgraph.graph import END, StateGraph

from agent.runtime.cas import ContentAddressedStore
from agent.runtime.supervisor import decide
from agent.runtime.turn_state import TurnState
from agent.runtime.workers import answerer, evidence_retriever, intake_extractor


SUPERVISOR = "supervisor"
INTAKE_EXTRACTOR = "intake_extractor"
EVIDENCE_RETRIEVER = "evidence_retriever"
ANSWERER = "answerer"


def _supervisor_node(state: TurnState) -> dict:
    """Supervisor itself just records the routing decision and increments
    hop_count. The conditional edge below reads next_action to dispatch."""
    next_action = decide(state)
    return {
        "next_action": next_action,
        "hop_count": state.get("hop_count", 0) + 1,
    }


def _route_from_supervisor(state: TurnState) -> Literal[
    "intake_extractor", "evidence_retriever", "answerer",
]:
    """Conditional edge function: read state['next_action'] (set by the
    supervisor node) and return the matching node key."""
    n = state.get("next_action") or "answerer"
    if n in {INTAKE_EXTRACTOR, EVIDENCE_RETRIEVER, ANSWERER}:
        return n
    return ANSWERER  # safety default — never get stuck


def build_graph(cas: ContentAddressedStore):
    """Construct and compile the LangGraph for one chat turn.

    The cas is bound into each worker via closure so they all share state.
    """

    def _intake(state):
        return intake_extractor(state, cas)

    def _evidence(state):
        return evidence_retriever(state, cas)

    def _answer(state):
        return answerer(state, cas)

    builder = StateGraph(TurnState)
    builder.add_node(SUPERVISOR, _supervisor_node)
    builder.add_node(INTAKE_EXTRACTOR, _intake)
    builder.add_node(EVIDENCE_RETRIEVER, _evidence)
    builder.add_node(ANSWERER, _answer)

    builder.set_entry_point(SUPERVISOR)

    # Supervisor -> conditional dispatch
    builder.add_conditional_edges(
        SUPERVISOR,
        _route_from_supervisor,
        {
            INTAKE_EXTRACTOR: INTAKE_EXTRACTOR,
            EVIDENCE_RETRIEVER: EVIDENCE_RETRIEVER,
            ANSWERER: ANSWERER,
        },
    )

    # Workers -> back to supervisor (so supervisor decides next, including
    # whether to terminate via answerer).
    builder.add_edge(INTAKE_EXTRACTOR, SUPERVISOR)
    builder.add_edge(EVIDENCE_RETRIEVER, SUPERVISOR)

    # Answerer -> END (terminal node)
    builder.add_edge(ANSWERER, END)

    return builder.compile()


__all__ = ["build_graph"]
