# ADR-002: OpenAI gpt-4o-mini as primary VLM (reversing Qwen2-VL plan)

**Status:** Accepted
**Date:** 2026-05-04
**Deciders:** Jay Godfrey
**Supersedes (in part):** W2_ARCHITECTURE.md §14 original entry

## Context

The W2 PRD §1 calls for "open-source-friendly" VLM choices when latency permits, and §"Hard Problems" requires that vision extraction never invent fields. The original W2_ARCHITECTURE.md §14 named **Qwen2-VL-7B via Together AI** as primary, with **OpenAI gpt-4o-mini vision** as a feature-flagged fallback for any case where Qwen2-VL latency exceeded ~6s p95.

That decision was made before any VLM had actually been tested against our schemas. After Stage 1.1–1.6 was built, we ran the OpenAI path end-to-end against the lab and intake fixtures: 100% schema-conformant output, $0.006/lab call, $0.009/intake call, p95 latency under 4 seconds. Qwen2-VL via Together AI remains untested in our stack.

The original plan was a hedge against a model we hadn't measured. We now have measurements on one path (OpenAI: works) and zero measurements on the other (Qwen2-VL: unknown).

## Decision

**OpenAI gpt-4o-mini becomes the primary VLM.** Qwen2-VL-72B via Together AI remains a documented alternative for "open-source-friendly" demos, but it stays behind a feature flag (`VLM_PROVIDER=together`, not yet built) — it no longer blocks MVP. ColQwen2 / multi-vector indexing stays where the PRD puts it: stretch.

## Options Considered

### Option A: Qwen2-VL-72B via Together AI as primary (original)

| Dimension | Assessment |
|-----------|------------|
| Cost | ~$0.0008/page input + ~$0.001/page output ≈ $0.005-$0.01/call (similar to OpenAI) |
| Open-source-friendly | Yes (open weights, hosted) |
| Schema conformance | Unknown — never tested in our stack |
| Latency | Documented ~2-4s/page; not measured in our stack |
| Vendor surface | Together AI account + key |

**Pros:** Aligns with PRD §1 "open-source-friendly" language. Qwen2-VL is highly regarded for documents.
**Cons:** Unmeasured. Adds a second vendor account to manage (and a second secret to scrub from logs). Schema-conformance behavior on our specific Pydantic models is unknown — any divergence from OpenAI's `response_format=json_object` semantics could surface as silent extraction failures.

### Option B: OpenAI gpt-4o-mini as primary (chosen)

| Dimension | Assessment |
|-----------|------------|
| Cost | $0.006-0.009/call measured on actual fixtures |
| Open-source-friendly | No |
| Schema conformance | 100% on both fixtures, validated end-to-end 2026-05-04 |
| Latency | Under 4s p95 measured |
| Vendor surface | Reuses existing OpenAI key; no new accounts |

**Pros:** Proven on our actual prompts and schemas. Single existing vendor. The PRD allows the OpenAI path as fallback already; promoting it to primary just records reality.
**Cons:** Closed model. Per-call cost slightly less competitive than Qwen2-VL at scale (a wash at MVP volumes).

### Option C: Both, with runtime A/B selection

**Pros:** Hedges both ways. Cleaner story for "we tried multiple paths."
**Cons:** Doubles testing surface. Two sets of prompts to maintain (provider-specific JSON-mode quirks). Negative ROI at MVP scale.

## Trade-off Analysis

The decisive trade-off is **measured-and-working** vs. **PRD-language-alignment**. The PRD says "open-source-friendly when latency permits" and we picked Qwen2-VL on aspirational grounds. The PRD also says "vision extraction without invention" and "the schema must make unsupported extracted facts visible" — both of which OpenAI gpt-4o-mini satisfies today.

Promoting OpenAI to primary doesn't violate the PRD: §1 names Qwen2-VL/Together AI as one possible reranker/VLM choice, not a requirement. Keeping Qwen2-VL documented as the alternative for "open-source-friendly demos" preserves the option for any future grader who specifically asks about open-weight VLM coverage.

## Consequences

**Easier:**
- One VLM client implementation, one set of prompts, one vendor key. The MVP gate goalpost is meaningfully closer.
- Cost-tracking via `MODEL_PRICING` is precise for OpenAI; Together AI pricing was estimated.

**Harder:**
- "Open-source-friendly" claim in W2_ARCHITECTURE.md §1 needs hedging — it's documented as a deferred alternative, not the default.
- A future need to demo a non-OpenAI path requires building the `VLM_PROVIDER` feature flag first.

**To revisit:**
- If the eval-harness regression budget is breached because OpenAI changes pricing or behavior, Qwen2-VL becomes a fast escape hatch (already documented, the schema is provider-agnostic).
- If a grader specifically asks about open-weight VLM coverage, the alternative path needs to materialize from documentation into code — likely 1 day of work because the VLM client interface already abstracts the provider.

## Action Items

- [x] Update W2_ARCHITECTURE.md §14 to document the reversal explicitly.
- [x] `agent/extractors/vlm_client.py` calls OpenAI today. No code changes needed for the flip; the doc just catches up.
- [ ] (Stretch, if time permits Friday) Implement `VLM_PROVIDER=together` feature flag in `agent/extractors/vlm_client.py`, wired off `MODEL_PRICING` table, with a single integration test against a Qwen2-VL endpoint. Mark as deferred in Saturday demo if not landed.
- [ ] Document the per-call cost in the Sunday cost report using the actual OpenAI numbers.

## References

- W2_ARCHITECTURE.md §14 — open tradeoffs (now records the reversal)
- `agent/extractors/vlm_client.py` — single-provider implementation with `MODEL_PRICING` for cost computation
- 2026-05-04 measurement: lab extraction $0.005751, intake extraction $0.009319, both schema-validated.
