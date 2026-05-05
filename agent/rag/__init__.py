"""Hybrid retrieval-augmented generation (RAG) over the clinical guideline corpus.

Public:
    load_corpus()         -> list[CorpusChunk]
    retrieve(query, ...)  -> list[EvidenceChunk]
    embed_text(text)      -> list[float]   # OpenAI text-embedding-3-small

See W2_ARCHITECTURE.md §3 + §7 for the corpus + retrieval design.
"""

from agent.rag.corpus import CorpusChunk, load_corpus
from agent.rag.embed import embed_text, embed_texts
from agent.rag.retrieve import retrieve

__all__ = ["CorpusChunk", "load_corpus", "embed_text", "embed_texts", "retrieve"]
