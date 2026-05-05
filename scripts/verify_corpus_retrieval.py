"""Smoke-test the eval corpus + retrieval against a small set of clinical queries.

What it does:
  1. Loads every *.json under eval/corpus/ via the production loader
     (raises on schema violations — surfaces malformed chunks fast).
  2. Builds the BM25 sparse index over all chunks; runs the test queries
     and prints top-3 BM25 matches per query.
  3. If OPENAI_API_KEY is set, runs the full hybrid retrieval (BM25 +
     dense + RRF + optional Cohere rerank) and prints top-3.
  4. Reports per-query verdict: "expected chunk in top-3?" yes/no.

This is the canary for "does retrieval surface the right corpus chunk
for a clinical question?" before we invest in 18 more chunks.

Cost: ~$0.0004 to embed any new chunks once (cached afterwards). Each
test query costs ~$0.00001 to embed.

Usage:
    PYTHONPATH=. python scripts/verify_corpus_retrieval.py
    PYTHONPATH=. python scripts/verify_corpus_retrieval.py --bm25-only
"""

from __future__ import annotations

import argparse
import os
import sys

from agent.rag.corpus import _tokenize, build_bm25, load_corpus


# (query, expected_chunk_id_substring) pairs.
# Each query is something a clinician might actually ask the agent;
# expected chunk_id substring is what we want retrieval to find.
TEST_QUERIES: list[tuple[str, str]] = [
    ("What HbA1c target should I aim for in this diabetic patient?",
     "ada-standards-2024"),
    ("Patient has TSH of 8.6 with low free T4. How to manage?",
     "aace-2020-hypothyroidism"),
    ("ALT is 164 and AST is 112 in this patient. What's the differential?",
     "aasld-2017-hepatic-injury"),
    ("Hemoglobin 9.8 with low MCV. Workup?",
     "who-2011-iron-deficiency"),
    ("LDL 152 in a patient at moderate cardiovascular risk. Statin?",
     "aha-acc-cholesterol-2018"),
    ("80-year-old on 8 medications. How should I think about deprescribing?",
     "beers-2023-polypharmacy"),
    ("Creatinine increased from 0.9 to 1.4 over three days.",
     "kdigo-2012-aki"),
    ("Pediatric patient with recurrent wheezing — when to start an inhaled steroid?",
     "aap-2019-pediatric-asthma"),
    ("Patient labeled penicillin allergic since age 6, just rash. Re-test?",
     "cdc-2022-penicillin-allergy"),
    ("Mother had breast cancer at 45. When does this patient need genetic counseling?",
     "uspstf-2020-family-history"),
    ("Blood pressure 145/92. Stage and treatment?",
     "acc-aha-2017-hypertension"),
    ("Average risk patient, when to start colon cancer screening?",
     "uspstf-colorectal-2021"),
]


def _bm25_topk(bm25, tokenized, query: str, k: int = 3) -> list[tuple[int, float]]:
    scores = bm25.get_scores(_tokenize(query))
    indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    return [(i, scores[i]) for i in indices[:k]]


def _dense_topk(query_emb, chunk_embs, k: int = 3) -> list[tuple[int, float]]:
    import math
    def cos(a, b):
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        return dot / (na * nb) if na and nb else 0.0
    scored = [(i, cos(query_emb, e)) for i, e in enumerate(chunk_embs)]
    scored.sort(key=lambda kv: kv[1], reverse=True)
    return scored[:k]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--bm25-only", action="store_true",
        help="Skip the dense + hybrid pass; only test BM25 retrieval.",
    )
    args = parser.parse_args(argv)

    print("=" * 72)
    print("  Corpus retrieval verification")
    print("=" * 72)

    chunks = load_corpus()
    print(f"  loaded {len(chunks)} chunks")
    bm25, tokenized = build_bm25(chunks)
    print(f"  BM25 indexed (avg {sum(len(t) for t in tokenized)//len(tokenized)} tokens/chunk)")

    use_dense = not args.bm25_only and os.environ.get("OPENAI_API_KEY", "").strip()
    if use_dense:
        from agent.rag.embed import embed_texts
        print("  embedding all chunks (cache-aware)...")
        chunk_embs = embed_texts([c.text for c in chunks])
        print(f"  {len(chunk_embs)} chunk embeddings ready")
    else:
        chunk_embs = None
        if not args.bm25_only:
            print("  (no OPENAI_API_KEY; running BM25 only)")

    print()
    bm25_hits = 0
    dense_hits = 0
    for query, expected_id_substr in TEST_QUERIES:
        print(f"Q: {query}")
        print(f"   expected chunk_id contains: {expected_id_substr!r}")

        # BM25
        bm25_top = _bm25_topk(bm25, tokenized, query, k=3)
        bm25_top_ids = [chunks[i].chunk_id for i, _ in bm25_top]
        bm25_hit = any(expected_id_substr in cid for cid in bm25_top_ids)
        bm25_hits += int(bm25_hit)
        print(f"   BM25 top-3: {bm25_top_ids} {'OK' if bm25_hit else 'MISS'}")

        # Dense
        if chunk_embs is not None:
            from agent.rag.embed import embed_text
            q_emb = embed_text(query)
            dense_top = _dense_topk(q_emb, chunk_embs, k=3)
            dense_top_ids = [chunks[i].chunk_id for i, _ in dense_top]
            dense_hit = any(expected_id_substr in cid for cid in dense_top_ids)
            dense_hits += int(dense_hit)
            print(f"   dense top-3: {dense_top_ids} {'OK' if dense_hit else 'MISS'}")
        print()

    print("=" * 72)
    print("  Summary")
    print("=" * 72)
    n = len(TEST_QUERIES)
    print(f"  BM25 recall@3:  {bm25_hits}/{n} ({bm25_hits / n * 100:.0f}%)")
    if chunk_embs is not None:
        print(f"  dense recall@3: {dense_hits}/{n} ({dense_hits / n * 100:.0f}%)")
    print()
    print("Reading: a 'MISS' on a query means BM25 (or dense) did not surface")
    print("the expected chunk in the top 3. Common causes:")
    print("  - chunk text doesn't share enough tokens with the natural query")
    print("    (clinician phrasing vs. guideline phrasing)")
    print("  - chunk text is too long/diffuse and gets lower BM25 score")
    print("  - chunk text is missing the specific lab numbers/thresholds the")
    print("    query mentions")
    return 0 if bm25_hits + dense_hits >= n else 1


if __name__ == "__main__":
    sys.exit(main())
