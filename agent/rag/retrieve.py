"""Hybrid retrieval: BM25 + dense + reciprocal-rank fusion + Cohere rerank.

Per W2_ARCHITECTURE.md §7:
  1. BM25 sparse top-20
  2. Dense (OpenAI text-embedding-3-small) top-20
  3. Reciprocal-rank fusion -> top-20 unified
  4. Cohere Rerank v3 -> top-5 (or no-rerank fallback if COHERE_API_KEY unset)
  5. Slice top-3 for the answerer

Reranker fallback: if `COHERE_API_KEY` is not set, we skip rerank and use
the fused order. This degrades gracefully so dev / CI doesn't require
Cohere setup, but production demos should set the key.
"""

from __future__ import annotations

import logging
import math
import os

from agent.rag.corpus import CorpusChunk, build_bm25, load_corpus, _tokenize
from agent.rag.embed import embed_text, embed_texts
from agent.runtime.turn_state import EvidenceChunk

_LOG = logging.getLogger(__name__)


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _reciprocal_rank_fusion(
    bm25_ranked: list[int],
    dense_ranked: list[int],
    *,
    k: int = 60,
) -> list[tuple[int, float]]:
    """RRF score = sum over rankers of 1 / (k + rank_i).

    `k=60` is the canonical Cormack et al. value; not particularly tuned.
    Returns list of (chunk_index, rrf_score) sorted descending.
    """
    scores: dict[int, float] = {}
    for rank, idx in enumerate(bm25_ranked):
        scores[idx] = scores.get(idx, 0.0) + 1.0 / (k + rank)
    for rank, idx in enumerate(dense_ranked):
        scores[idx] = scores.get(idx, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)


def _cohere_rerank(
    query: str, candidates: list[CorpusChunk], top_n: int,
) -> list[tuple[int, float]]:
    """Cohere Rerank v3. Returns (candidate_index, relevance_score) descending.

    Returns the fused order unchanged (with score=0.0) if COHERE_API_KEY is
    unset — graceful degradation per W2_ARCHITECTURE.md §7.
    """
    api_key = os.environ.get("COHERE_API_KEY", "").strip()
    if not api_key:
        _LOG.info("rerank=skip reason=cohere_api_key_unset")
        return [(i, 0.0) for i in range(min(top_n, len(candidates)))]

    try:
        import cohere  # noqa: I001 lazy
    except ImportError:
        _LOG.warning("cohere SDK not installed; skipping rerank")
        return [(i, 0.0) for i in range(min(top_n, len(candidates)))]

    client = cohere.ClientV2(api_key=api_key)
    resp = client.rerank(
        model="rerank-english-v3.0",
        query=query,
        documents=[c.text for c in candidates],
        top_n=min(top_n, len(candidates)),
    )
    return [(r.index, r.relevance_score) for r in resp.results]


def retrieve(
    query: str,
    *,
    chunks: list[CorpusChunk] | None = None,
    bm25_top_k: int = 20,
    dense_top_k: int = 20,
    rerank_top_n: int = 5,
    final_top_n: int = 3,
) -> list[EvidenceChunk]:
    """End-to-end hybrid retrieval. Returns top-N EvidenceChunk for the answerer.

    Args:
        query: the user's clinical question.
        chunks: pre-loaded corpus; if None, calls `load_corpus()`.
        bm25_top_k / dense_top_k: per-stage candidate pool sizes.
        rerank_top_n: candidates passed to the reranker.
        final_top_n: chunks returned to the answerer (W2_ARCHITECTURE.md §7
            says top-3).

    Output: list[EvidenceChunk] in descending relevance.
    """
    chunks = chunks if chunks is not None else load_corpus()
    if not chunks:
        _LOG.warning("retrieve called with empty corpus")
        return []

    # ── 1. BM25 sparse ──
    bm25, _tokenized = build_bm25(chunks)
    bm25_scores = bm25.get_scores(_tokenize(query))
    bm25_ranked = sorted(
        range(len(chunks)), key=lambda i: bm25_scores[i], reverse=True,
    )[:bm25_top_k]

    # ── 2. Dense ──
    query_vec = embed_text(query)
    chunk_vecs = embed_texts([c.text for c in chunks])
    dense_scores = [_cosine_similarity(query_vec, v) for v in chunk_vecs]
    dense_ranked = sorted(
        range(len(chunks)), key=lambda i: dense_scores[i], reverse=True,
    )[:dense_top_k]

    # ── 3. Fuse ──
    fused = _reciprocal_rank_fusion(bm25_ranked, dense_ranked)
    fused_top_n = [chunks[i] for i, _s in fused[:rerank_top_n]]

    # ── 4. Rerank ──
    rerank_results = _cohere_rerank(query, fused_top_n, top_n=final_top_n)

    # ── 5. Build EvidenceChunks ──
    out: list[EvidenceChunk] = []
    for cand_idx, score in rerank_results:
        c = fused_top_n[cand_idx]
        out.append(EvidenceChunk(
            chunk_id=c.chunk_id,
            guideline_id=c.guideline_id,
            version=c.version,
            section=c.section,
            url=c.url,
            license_note=c.license_note,
            text=c.text,
            score=float(score),
        ))
    _LOG.info(
        "retrieve query=%r corpus=%d -> bm25=%d dense=%d fused=%d rerank=%d -> top%d",
        query[:50], len(chunks), len(bm25_ranked), len(dense_ranked),
        len(fused), len(rerank_results), len(out),
    )
    return out
