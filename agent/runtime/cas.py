"""Content-addressed blob store for inter-node state in the LangGraph supervisor.

Per W2_ARCHITECTURE.md §8 (state pointer pattern): the supervisor +  workers
pass small TurnState dicts that carry SHA-256 *pointers* (hash strings) into
this store, not the full ExtractionEnvelope / EvidenceChunk payloads. Keeps
state compact, makes serialization trivial, and decouples worker memory
lifetime from supervisor decision lifetime.

Backend: in-memory dict for MVP. Trivially swappable to:
  - SQLite (persistence across runs)
  - Render Postgres (multi-instance later)
  - S3 (production scale)
without touching call sites — the public surface is just `put(blob)` and
`get(hash)`.

PHI: this store IS a PHI surface (extracted lab values, intake demographics).
For the demo deployment that's fine; production would want encryption-at-rest
and TTL-based eviction. Both deferred behind feature flags.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, TypeVar

from pydantic import BaseModel

_LOG = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class ContentAddressedStore:
    """Tiny SHA-256-keyed blob store. Singleton-friendly via `default_store()`."""

    def __init__(self) -> None:
        self._blobs: dict[str, str] = {}

    def put(self, payload: BaseModel | dict | str) -> str:
        """Persist `payload` and return its SHA-256 prefix (16 chars).

        Pydantic models are serialized via model_dump_json (deterministic).
        Dicts via json.dumps(sort_keys=True) (deterministic). Strings as-is.

        The 16-char prefix is enough for collision-free use at MVP scale
        (50 cases x ~20 blobs each = 1000 blobs; birthday collision at ~1B).
        """
        if isinstance(payload, BaseModel):
            blob = payload.model_dump_json()
        elif isinstance(payload, dict):
            blob = json.dumps(payload, sort_keys=True, default=str)
        elif isinstance(payload, str):
            blob = payload
        else:
            raise TypeError(
                f"ContentAddressedStore.put requires BaseModel/dict/str, "
                f"got {type(payload).__name__}"
            )
        digest = hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
        self._blobs[digest] = blob
        _LOG.debug("cas_put digest=%s len=%d", digest, len(blob))
        return digest

    def get(self, digest: str) -> str:
        """Retrieve the blob for a digest. Raises KeyError if missing."""
        if digest not in self._blobs:
            raise KeyError(f"CAS digest not found: {digest}")
        return self._blobs[digest]

    def get_as(self, digest: str, schema: type[T]) -> T:
        """Convenience: retrieve and parse into a Pydantic schema."""
        return schema.model_validate_json(self.get(digest))

    def __contains__(self, digest: str) -> bool:
        return digest in self._blobs

    def __len__(self) -> int:
        return len(self._blobs)


# Module-level default store for simple wiring. Tests can pass their own
# ContentAddressedStore instance to anything that takes a `store=` kwarg.
_DEFAULT: ContentAddressedStore | None = None


def default_store() -> ContentAddressedStore:
    """Lazily create a process-global CAS for code that doesn't inject one."""
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = ContentAddressedStore()
    return _DEFAULT


def reset_default_store() -> None:
    """Test helper — drop the module-level store between tests."""
    global _DEFAULT
    _DEFAULT = None
