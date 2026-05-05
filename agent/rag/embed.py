"""OpenAI text-embedding-3-small wrapper with on-disk caching.

Cache: `eval/corpus/.embeddings.json` keyed by sha256-prefix of text. The
loader checks the cache before hitting the API; misses get computed and
written back. Idempotent.

Production note: the cache file is currently a single JSON dict. At ~1000
chunks this is fine. Past that, switch to SQLite or a vector DB; the
public API (`embed_text`, `embed_texts`) wouldn't change.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path

from agent.rag.corpus import DEFAULT_EMBEDDINGS_FILE

_LOG = logging.getLogger(__name__)

EMBED_MODEL = "text-embedding-3-small"
EMBED_DIM = 1536  # text-embedding-3-small native dim


def _hash_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _load_cache(path: Path) -> dict[str, list[float]]:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text("utf-8"))
    except Exception as exc:
        _LOG.warning("Embedding cache unreadable, starting fresh: %s", exc)
        return {}


def _save_cache(path: Path, cache: dict[str, list[float]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache), encoding="utf-8")


def embed_texts(
    texts: list[str],
    *,
    cache_file: Path | None = None,
    model: str = EMBED_MODEL,
) -> list[list[float]]:
    """Return embeddings for a list of texts; uses + updates the cache."""
    cache_path = Path(cache_file) if cache_file else DEFAULT_EMBEDDINGS_FILE
    cache = _load_cache(cache_path)

    keys = [_hash_key(t) for t in texts]
    missing_indices = [i for i, k in enumerate(keys) if k not in cache]

    if missing_indices:
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError(
                f"OPENAI_API_KEY not set; need to embed {len(missing_indices)} "
                f"new texts. Pre-populate the embedding cache or set the key."
            )
        from openai import OpenAI  # noqa: I001 lazy
        client = OpenAI(api_key=api_key, max_retries=3)

        missing_texts = [texts[i] for i in missing_indices]
        _LOG.info(
            "embed_texts cache_hit=%d cache_miss=%d model=%s",
            len(texts) - len(missing_indices), len(missing_indices), model,
        )
        # Batch in groups of 100 to stay under request size limits
        for offset in range(0, len(missing_texts), 100):
            batch = missing_texts[offset:offset + 100]
            resp = client.embeddings.create(model=model, input=batch)
            for j, emb in enumerate(resp.data):
                cache[keys[missing_indices[offset + j]]] = list(emb.embedding)
        _save_cache(cache_path, cache)

    return [cache[k] for k in keys]


def embed_text(text: str, *, cache_file: Path | None = None) -> list[float]:
    """Single-text convenience wrapper."""
    return embed_texts([text], cache_file=cache_file)[0]
