# ADR-004: Cohere Rerank v3 as primary reranker, no-rerank fallback

**Status:** Accepted
**Date:** 2026-05-04
**Deciders:** Jay Godfrey

## Context

W2 PRD §3 calls for hybrid retrieval over a small clinical-guideline corpus,
with reranking. The PRD specifically names "Cohere Rerank or an equivalent
reranker" as the example. Our retrieval pipeline (per W2_ARCHITECTURE.md §7)
is BM25 top-20 + dense top-20 → reciprocal-rank fusion → rerank top-5 → top-3
to the answerer. The question: which reranker?

The corpus at MVP is ~30 chunks (3 sources × 10 each); even at full Week 2
scope it's bounded at maybe ~100 chunks. Reranker recall@3 is the metric
that matters — at this corpus size, we want a reranker that's accurate, not
one that's tuned for high-throughput.

## Decision

**Cohere Rerank v3** as primary, **no-rerank fallback** when `COHERE_API_KEY`
is not set (graceful degradation to the BM25+dense fused order).
**BGE local cross-encoder** stays documented as a future option for when we
want fully self-hosted operation, but it's not built today.

## Options Considered

### Option A: Cohere Rerank v3 (chosen primary)

| Dimension | Assessment |
|-----------|------------|
| Quality | High; current SOTA for production RAG |
| Cost | $1 per 1k reranks; free tier 1k/month |
| Latency | ~60ms p50 |
| Setup | One env var (`COHERE_API_KEY`) |
| Vendor surface | New account, new key |

**Pros:** PRD-named (matches "or equivalent" language directly). Free tier covers all of dev plus a chunk of CI. Excellent for clinical text.
**Cons:** Closed model. Adds a vendor account.

### Option B: BGE local cross-encoder (`BAAI/bge-reranker-v2-m3`)

| Dimension | Assessment |
|-----------|------------|
| Quality | Comparable to Cohere on standard benchmarks |
| Cost | Free (compute only) |
| Latency | ~200ms p50 on CPU; sub-50ms on GPU |
| Setup | Adds PyTorch + ~600MB model to the agent image |
| Vendor surface | None |

**Pros:** Zero vendor lock-in. Works fully offline.
**Cons:** Adds PyTorch and a 600MB model to the agent Docker image. Doubles the agent's memory floor. CPU latency on Render's smaller plans would be marginal.

### Option C: Voyage AI Rerank

| Dimension | Assessment |
|-----------|------------|
| Quality | Newer, comparable benchmarks |
| Cost | Pay-as-you-go, smaller free tier than Cohere |
| Latency | Comparable to Cohere |
| Vendor surface | New account |

**Pros:** Quality is fine.
**Cons:** Newer than Cohere; slightly less battle-tested. PRD doesn't name it (cosmetic but real for the Architecture Defense).

### Option D: No rerank at all (BM25 + dense fusion only)

| Dimension | Assessment |
|-----------|------------|
| Quality | Acceptable on small corpora |
| Cost | $0 |
| Latency | Zero added |
| Setup | None |

**Pros:** Simplest possible stack.
**Cons:** Recall@3 noticeably worse than reranked at the boundary of the top-5 fused candidates. Would likely cause `factually_consistent` rubric misses on retrieval test cases.

## Trade-off Analysis

The decisive trade-off is **quality vs. operational simplicity** at MVP scale.

Option A (Cohere) gives us best quality with one vendor key on a free tier
that covers the entire eval budget. Option B (BGE) gives us zero vendor
lock-in but doubles the agent image size and risks CPU-latency cliffs on
Render's smaller plans. The vendor-lock-in concern matters less when the
fallback (Option D, no-rerank) is already wired and degrades gracefully.

The graceful-degradation guarantee is what makes this a one-way decision:
if Cohere becomes unavailable or the free tier runs out, the system
degrades to fused BM25+dense automatically. This is meaningfully better
than choosing BGE upfront and paying the image-size cost permanently.

## Consequences

**Easier:**
- One vendor, one key. The free tier lasts indefinitely at our usage.
- Dev / CI without `COHERE_API_KEY` still works — degraded but functional.
- The agent's Docker image stays small (no PyTorch).

**Harder:**
- A Render dashboard step to add the Cohere key as a `sync: false` env var.
- The fallback path (no-rerank) needs its own eval baseline — `factually_consistent` regression-budget thresholds may differ between "with rerank" and "without rerank" regimes.

**To revisit:**
- If we ever need fully offline / air-gapped operation, BGE becomes worth the image-size cost. The retrieval pipeline already abstracts the rerank step (`_cohere_rerank` returns a list of `(index, score)` tuples), so swapping the implementation is one function.
- If Cohere v3 is superseded by v4 with breaking API changes, the abstraction protects us.

## Action Items

- [x] `agent/rag/retrieve.py::_cohere_rerank` implements primary path.
- [x] No-rerank fallback when `COHERE_API_KEY` unset — logs `rerank=skip reason=cohere_api_key_unset`.
- [x] `cohere>=5.0.0` in `requirements.txt`.
- [ ] Add `COHERE_API_KEY` as a `sync: false` env var on the agent service in render.yaml. Set the value in Render dashboard.
- [ ] Add a small unit test that asserts `retrieve()` returns sensible top-3 ordering on the seed corpus, using the no-rerank path so it runs without keys in CI.
- [ ] (Optional, Friday/Saturday) Document a BGE swap path in W2_ARCHITECTURE.md §14 if a grader specifically asks about offline operation.

## References

- `agent/rag/retrieve.py` — pipeline (BM25 → dense → RRF → rerank)
- W2 PRD §3 — corpus & retrieval requirements
- W2_ARCHITECTURE.md §7 — retrieval pipeline diagram and parameters
