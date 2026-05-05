# Architecture Decision Records — AgentForge Clinical Co-Pilot Week 2

This directory captures the major architectural decisions made during
Week 2 of the AgentForge Clinical Co-Pilot project. Each ADR follows the
canonical template (Context → Decision → Options Considered → Trade-off
Analysis → Consequences → Action Items) and references the W2 PRD,
W2_ARCHITECTURE.md, and concrete code locations where applicable.

## Index

| # | Title | Status | Driver |
|---|-------|--------|--------|
| [001](ADR-001-render-migration.md) | Migrate Clinical Co-Pilot stack from Fly.io to Render | Accepted (executed) | Mid-week-2 platform pivot, fresh re-seed strategy |
| [002](ADR-002-vlm-openai-primary.md) | OpenAI gpt-4o-mini as primary VLM | Accepted | Reversal of original Qwen2-VL plan based on measured behavior |
| [003](ADR-003-state-cas-pointer.md) | TurnState carries content-addressed pointers, not full payloads | Accepted | LangGraph state shape for compactness + free handoff hashing |
| [004](ADR-004-cohere-reranker.md) | Cohere Rerank v3 primary, no-rerank fallback | Accepted | RAG pipeline reranker choice |
| [005](ADR-005-eval-rubric-and-budget.md) | Boolean rubrics + 5pp regression budget for the eval gate | Accepted | The PRD-mandated hard gate |
| [006](ADR-006-fhir-write-path.md) | OpenEMR FHIR write path for derived facts | Proposed | Wednesday MVP work |
| [007](ADR-007-langgraph-supervisor-design.md) | LangGraph supervisor + 2 workers design | Proposed | Thursday Early Submission gate |

## Reading order

For a new reader (or a grader at the Architecture Defense), the recommended order is:

1. **ADR-001** — sets the deployment context.
2. **ADR-003** — establishes the state pattern that subsequent ADRs reference.
3. **ADR-002** — VLM provider, what `attach_and_extract` actually calls.
4. **ADR-004** — RAG reranker, what the evidence_retriever uses.
5. **ADR-005** — how quality is proven; the actual hard gate.
6. **ADR-006** — how derived facts round-trip back into OpenEMR (Wed work).
7. **ADR-007** — how the supervisor wires everything together (Thu work).

## Cross-references

ADRs that reference each other:

- ADR-002 cites ADR-005 (eval gate is what would surface a VLM regression).
- ADR-003 is referenced by ADR-007 (supervisor reads pointer state).
- ADR-005 is referenced by ADR-006, ADR-007 (round-trip and graph eval cases).
- ADR-006 cites ADR-002 (retry pattern reused).

## Status conventions

- **Accepted** — decision made, code reflects it.
- **Accepted (executed)** — decision made AND deployed/landed.
- **Proposed** — decision made, code not yet written.
- **Superseded by [N]** — replaced by a later ADR; old text preserved for context.

## Where to find related material

- **W2_ARCHITECTURE.md** — the in-tree architecture overview; ADRs are the long form for individual decisions.
- **`deploy/docs/render-migration.md`** — operational runbook for ADR-001.
- **`deploy/docs/deployment.md`** — deployment ADR with both Fly (legacy) and Render (current) sections.
- **W2 PRD** — `Week 2 - AgentForge Clinical Co-Pilot.pdf`; the requirement source for all of these.
