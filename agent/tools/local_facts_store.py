"""Agent-local persistence for derived facts.

Implements the same write surface as ``FhirClientProtocol`` (the protocol
defined in ``attach_and_extract.py``), but instead of round-tripping into
OpenEMR, every call appends one JSONL row to disk under
``data/facts/{patient_id}/{turn_id}.jsonl``.

Why this exists:

  ADR-006 originally targeted OpenEMR FHIR writes for the §5 "persist
  derived facts" requirement. During systematic probing of the deployed
  OpenEMR (2026-05-05/06) we found:

    - OpenEMR's FHIR API on this build is read-only. POST to FHIR
      resource endpoints returns 404 (route doesn't exist).
    - All ``system/*.write`` and ``user/*.write`` scopes are rejected
      by the token endpoint (invalid_scope).
    - The Standard API ``/apis/{site}/api/...`` endpoints require
      user-context tokens (password grant); password grant is disabled
      at the OAuth-server level on this build (unsupported_grant_type
      regardless of which client is registered).

  Rather than spend further project time on OpenEMR-side configuration,
  we keep derived facts in the agent's own data layer. The CAS digest
  (already returned by ``attach_and_extract``) is the audit trail; the
  JSONL file is the durable store the demo can replay from.

  See the 2026-05-06 amendment in ADR-006 for the full discovery log
  and trade-off analysis.

Thread safety: writes are guarded by an instance ``threading.Lock`` so
multiple worker threads can write to the same turn file safely.

Privacy: rows include extraction payloads (which are PHI in production).
For the deployed demo, ``data/facts/`` is local-disk only and is on
``.gitignore``. A production deployment would encrypt at rest and add
TTL eviction.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_LOG = logging.getLogger(__name__)

_DEFAULT_ROOT = Path("data") / "facts"


def _safe_segment(segment: str) -> str:
    """Return a filesystem-safe single path segment.

    Patient ids may contain ``/`` (e.g. ``Patient/abc-123``); we keep the
    facts file name compact by collapsing ``/`` to ``__`` and stripping
    anything else that's path-unsafe.
    """
    cleaned = segment.replace("/", "__").strip()
    if not cleaned or cleaned in {".", ".."}:
        return f"unknown-{uuid.uuid4().hex[:8]}"
    # Allow only word chars, hyphens, dots, underscores. Anything else -> "_".
    return "".join(ch if ch.isalnum() or ch in "-._" else "_" for ch in cleaned)


@dataclass(frozen=True)
class _ResolvedTurn:
    patient_id: str
    turn_id: str
    path: Path


class LocalFactsStore:
    """Implements ``FhirClientProtocol`` by persisting facts as JSONL.

    Each ``upload_document_reference``, ``create_observation`` and
    ``create_questionnaire_response`` call writes one row to
    ``{root}/{patient_id}/{turn_id}.jsonl`` and returns a synthetic id
    of the form ``Local{ResourceType}/{uuid8}`` so the orchestrator can
    use it as a ``derivedFrom`` reference exactly like a real FHIR id.

    The ``current_turn_id()`` method exposes the active turn so the
    supervisor can flip turns between user messages and not have facts
    bleed across turns.
    """

    _RESOURCE_PREFIX = "Local"

    def __init__(
        self,
        *,
        root_dir: str | os.PathLike[str] | None = None,
        turn_id: str | None = None,
    ) -> None:
        if root_dir is None:
            env_root = (os.environ.get("AGENT_FACTS_DIR") or "").strip()
            self._root = Path(env_root) if env_root else _DEFAULT_ROOT
        else:
            self._root = Path(root_dir)
        self._lock = threading.Lock()
        # Per-instance counters for stable, monotonically-increasing test ids
        # (used only as a tie-breaker; primary id is uuid8 hex).
        self._counter = 0
        # Optional injected turn id; otherwise default to a fresh one. The
        # orchestrator can rebind this via ``set_turn_id`` between user turns.
        self._current_turn_id: str = turn_id or self._fresh_turn_id()
        # Records of files we've touched in this process. Useful for tests
        # that want to inspect what was written without scanning the dir.
        self.touched_paths: list[Path] = []

    # ------------------------------------------------------------------ #
    # Turn lifecycle (orchestrator uses these between supervisor turns)
    # ------------------------------------------------------------------ #

    @staticmethod
    def _fresh_turn_id() -> str:
        return f"turn-{uuid.uuid4().hex[:12]}"

    def current_turn_id(self) -> str:
        return self._current_turn_id

    def set_turn_id(self, turn_id: str) -> None:
        """Rebind the active turn. Future writes go to the new file.

        The orchestrator calls this once at the start of each user turn so
        facts derived in turn N don't co-mingle with turn N+1 in the same
        JSONL file.
        """
        if not turn_id:
            raise ValueError("turn_id must be non-empty")
        self._current_turn_id = turn_id

    # ------------------------------------------------------------------ #
    # FhirClientProtocol surface
    # ------------------------------------------------------------------ #

    def upload_document_reference(
        self,
        *,
        patient_id: str,
        file_bytes: bytes,
        content_type: str,
        title: str,
    ) -> str:
        new_id = self._next_id("DocumentReference")
        self._append_row(patient_id=patient_id, kind="DocumentReference", row={
            "id": new_id,
            "size_bytes": len(file_bytes),
            "content_type": content_type,
            "title": title,
        })
        return new_id

    def create_observation(
        self,
        *,
        patient_id: str,
        observation_payload: dict,
    ) -> str:
        new_id = self._next_id("Observation")
        self._append_row(patient_id=patient_id, kind="Observation", row={
            "id": new_id,
            "payload": observation_payload,
        })
        return new_id

    def create_questionnaire_response(
        self,
        *,
        patient_id: str,
        payload: dict,
    ) -> str:
        new_id = self._next_id("QuestionnaireResponse")
        self._append_row(patient_id=patient_id,
                         kind="QuestionnaireResponse", row={
            "id": new_id,
            "payload": payload,
        })
        return new_id

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #

    def _next_id(self, resource_type: str) -> str:
        with self._lock:
            self._counter += 1
            slug = uuid.uuid4().hex[:8]
        return f"{self._RESOURCE_PREFIX}{resource_type}/{slug}"

    def _resolve(self, patient_id: str) -> _ResolvedTurn:
        patient_segment = _safe_segment(patient_id)
        turn_segment = _safe_segment(self._current_turn_id)
        path = self._root / patient_segment / f"{turn_segment}.jsonl"
        return _ResolvedTurn(
            patient_id=patient_id,
            turn_id=self._current_turn_id,
            path=path,
        )

    def _append_row(
        self, *, patient_id: str, kind: str, row: dict[str, Any],
    ) -> None:
        resolved = self._resolve(patient_id)
        record = {
            "kind": kind,
            "patient_id": patient_id,
            "turn_id": resolved.turn_id,
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            **row,
        }
        line = json.dumps(record, default=str) + "\n"
        with self._lock:
            resolved.path.parent.mkdir(parents=True, exist_ok=True)
            with resolved.path.open("a", encoding="utf-8") as fh:
                fh.write(line)
            if resolved.path not in self.touched_paths:
                self.touched_paths.append(resolved.path)
        _LOG.info(
            "local_facts_store_wrote kind=%s patient=%s turn=%s id=%s "
            "path=%s",
            kind, patient_id, resolved.turn_id, row.get("id"),
            resolved.path,
        )

    # ------------------------------------------------------------------ #
    # Read-side (used by tests + future demo replay)
    # ------------------------------------------------------------------ #

    def read_turn(self, *, patient_id: str, turn_id: str | None = None,
                   ) -> list[dict[str, Any]]:
        """Return all rows recorded for ``(patient_id, turn_id)``.

        ``turn_id=None`` reads the currently-active turn. Returns ``[]`` if
        the file doesn't exist (no facts recorded yet).
        """
        prior_turn = self._current_turn_id
        if turn_id is not None:
            self._current_turn_id = turn_id
        try:
            resolved = self._resolve(patient_id)
        finally:
            self._current_turn_id = prior_turn
        if not resolved.path.is_file():
            return []
        with resolved.path.open("r", encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def list_turns(self, *, patient_id: str) -> list[str]:
        """List all turn ids recorded under this patient. Sorted by mtime."""
        patient_dir = self._root / _safe_segment(patient_id)
        if not patient_dir.is_dir():
            return []
        files = [p for p in patient_dir.glob("*.jsonl")]
        files.sort(key=lambda p: p.stat().st_mtime)
        return [p.stem for p in files]
