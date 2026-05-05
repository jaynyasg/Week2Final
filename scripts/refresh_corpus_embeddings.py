"""Pre-warm the corpus embedding cache.

Reads every chunk under eval/corpus/, embeds the texts via the existing
agent.rag.embed module (which uses the same on-disk cache the production
retriever reads from), and writes the cache back.

Idempotent: chunks already cached by their sha256 prefix don't get re-embedded,
so this is safe to run after every corpus edit.

Cost: ~$0.0001 per chunk on misses; full 30-chunk corpus refresh is well
under $0.01. Cached hits are free.

Usage:
    OPENAI_API_KEY=... PYTHONPATH=. python scripts/refresh_corpus_embeddings.py
"""

from __future__ import annotations

import os
import sys

from agent.rag.corpus import load_corpus
from agent.rag.embed import embed_texts


def main() -> int:
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        sys.stderr.write("OPENAI_API_KEY is not set; cannot embed missing chunks.\n")
        return 1

    chunks = load_corpus()
    if not chunks:
        sys.stderr.write("No corpus chunks found; nothing to do.\n")
        return 1

    print(f"loaded {len(chunks)} chunks")
    print(f"embedding (cache-aware, only misses hit the API)...")
    embeddings = embed_texts([c.text for c in chunks])
    print(f"  {len(embeddings)} chunk embeddings ready, dim={len(embeddings[0])}")
    print()
    print("Cache file: eval/corpus/.embeddings.json")
    print(f"All {len(chunks)} chunks now indexed and ready for retrieval.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
