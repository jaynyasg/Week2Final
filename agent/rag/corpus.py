"""Corpus loader + BM25 sparse index.

Corpus chunks live in `eval/corpus/*.json`, one chunk per file. Each chunk
is small (1-3 sentences) and carries full source metadata for citations.
Loader returns `CorpusChunk` Pydantic models; downstream retrieval can
consume them directly or re-shape into `EvidenceChunk` (see runtime/turn_state).

Embeddings are cached at `eval/corpus/.embeddings.json` keyed by chunk_id +
content hash; missing or stale entries get computed lazily by `embed_corpus()`.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from pydantic import BaseModel, Field

_LOG = logging.getLogger(__name__)


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CORPUS_DIR = REPO_ROOT / "eval" / "corpus"
DEFAULT_EMBEDDINGS_FILE = DEFAULT_CORPUS_DIR / ".embeddings.json"


class CorpusChunk(BaseModel):
    """One chunk of a clinical guideline. Schema mirrors `EvidenceChunk` so
    citation metadata flows through retrieval unchanged."""

    chunk_id: str = Field(..., min_length=1)
    guideline_id: str = Field(..., min_length=1)
    version: str
    section: str
    url: str
    license_note: str
    text: str = Field(..., min_length=10)

    @property
    def content_hash(self) -> str:
        """SHA-256 prefix of `text`; used as embedding-cache key."""
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()[:12]


def load_corpus(corpus_dir: Path | None = None) -> list[CorpusChunk]:
    """Load all *.json chunks (skip dotfiles) from the corpus directory."""
    corpus_dir = Path(corpus_dir) if corpus_dir else DEFAULT_CORPUS_DIR
    if not corpus_dir.is_dir():
        _LOG.warning("corpus_dir does not exist: %s", corpus_dir)
        return []

    chunks: list[CorpusChunk] = []
    for path in sorted(corpus_dir.glob("*.json")):
        if path.name.startswith("."):
            continue
        try:
            chunks.append(CorpusChunk.model_validate_json(path.read_text("utf-8")))
        except Exception as exc:
            _LOG.error("Failed to load corpus chunk %s: %s", path, exc)
            raise
    _LOG.info("Loaded %d corpus chunks from %s", len(chunks), corpus_dir)
    return chunks


# ---------------------------------------------------------------------------
# BM25
# ---------------------------------------------------------------------------


def _tokenize(text: str) -> list[str]:
    """Cheap word tokenizer for BM25 — lowercase, alphanumeric only.

    BM25 doesn't care about morphology; for clinical text this gives recall
    on numerics ("a1c", "ldl-c") and acronyms. If recall ever fails on
    medical-specific terms we'd swap in scispaCy or similar.
    """
    return [t for t in (
        "".join(c if c.isalnum() else " " for c in text.lower()).split()
    ) if t]


def build_bm25(chunks: list[CorpusChunk]):
    """Build a BM25Okapi index over chunk texts. Returns (index, tokenized).

    Lazy import: `rank_bm25` is in requirements but only imported here so
    the rest of the rag module can import without it (e.g., for unit tests).
    """
    from rank_bm25 import BM25Okapi  # noqa: I001 — lazy

    tokenized = [_tokenize(c.text) for c in chunks]
    return BM25Okapi(tokenized), tokenized
