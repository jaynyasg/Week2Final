"""Unit tests for LocalFactsStore (agent/tools/local_facts_store.py).

Covers the FhirClientProtocol surface, JSONL persistence shape, turn
isolation, thread-safety, and read-side helpers. All tests use ``tmp_path``
so nothing touches the project's ``data/facts/`` directory.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from agent.tools.local_facts_store import LocalFactsStore


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _store(tmp_path: Path, *, turn_id: str = "turn-test") -> LocalFactsStore:
    return LocalFactsStore(root_dir=tmp_path, turn_id=turn_id)


def _read_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


# --------------------------------------------------------------------------- #
# Protocol surface
# --------------------------------------------------------------------------- #


class TestFhirClientProtocolSurface:
    def test_upload_document_reference_returns_typed_id(self, tmp_path):
        s = _store(tmp_path)
        new_id = s.upload_document_reference(
            patient_id="abc", file_bytes=b"hello",
            content_type="application/pdf", title="lab.pdf",
        )
        assert new_id.startswith("LocalDocumentReference/")
        # 8 hex chars after the slash
        assert len(new_id.split("/")[-1]) == 8

    def test_create_observation_returns_typed_id(self, tmp_path):
        s = _store(tmp_path)
        new_id = s.create_observation(
            patient_id="abc",
            observation_payload={"resourceType": "Observation",
                                 "code": {"text": "Glucose"}},
        )
        assert new_id.startswith("LocalObservation/")

    def test_create_questionnaire_response_returns_typed_id(self, tmp_path):
        s = _store(tmp_path)
        new_id = s.create_questionnaire_response(
            patient_id="abc",
            payload={"resourceType": "QuestionnaireResponse", "item": []},
        )
        assert new_id.startswith("LocalQuestionnaireResponse/")

    def test_ids_are_unique_within_turn(self, tmp_path):
        s = _store(tmp_path)
        ids = {
            s.upload_document_reference(
                patient_id="abc", file_bytes=b"x" * i,
                content_type="application/pdf", title=f"t-{i}",
            )
            for i in range(5)
        }
        assert len(ids) == 5


# --------------------------------------------------------------------------- #
# JSONL persistence shape
# --------------------------------------------------------------------------- #


class TestJsonlPersistence:
    def test_each_call_appends_one_row(self, tmp_path):
        s = _store(tmp_path, turn_id="turn-a")
        s.upload_document_reference(
            patient_id="pat-1", file_bytes=b"x",
            content_type="application/pdf", title="t",
        )
        s.create_observation(
            patient_id="pat-1",
            observation_payload={"code": {"text": "Glucose"}},
        )
        s.create_questionnaire_response(
            patient_id="pat-1", payload={"resourceType": "QR"},
        )
        rows = s.read_turn(patient_id="pat-1")
        assert len(rows) == 3
        kinds = [r["kind"] for r in rows]
        assert kinds == ["DocumentReference", "Observation",
                         "QuestionnaireResponse"]

    def test_row_contains_required_metadata(self, tmp_path):
        s = _store(tmp_path, turn_id="turn-meta")
        s.create_observation(
            patient_id="pat-meta",
            observation_payload={"code": {"text": "HbA1c"}},
        )
        rows = s.read_turn(patient_id="pat-meta")
        assert len(rows) == 1
        row = rows[0]
        # Required keys
        for key in ("kind", "patient_id", "turn_id", "ts", "id"):
            assert key in row, f"missing {key} in {row}"
        assert row["kind"] == "Observation"
        assert row["patient_id"] == "pat-meta"
        assert row["turn_id"] == "turn-meta"
        # Timestamp parses as ISO
        from datetime import datetime
        datetime.fromisoformat(row["ts"])

    def test_payload_round_trips_through_jsonl(self, tmp_path):
        s = _store(tmp_path)
        payload = {
            "resourceType": "Observation",
            "code": {"text": "Glucose"},
            "valueQuantity": {"value": 112, "unit": "mg/dL"},
            "subject": {"reference": "Patient/abc"},
        }
        s.create_observation(patient_id="abc", observation_payload=payload)
        rows = s.read_turn(patient_id="abc")
        assert rows[0]["payload"] == payload

    def test_document_row_records_size_not_bytes(self, tmp_path):
        """File bytes are not stored in JSONL — only metadata + size."""
        s = _store(tmp_path)
        s.upload_document_reference(
            patient_id="abc", file_bytes=b"X" * 4096,
            content_type="application/pdf", title="big.pdf",
        )
        rows = s.read_turn(patient_id="abc")
        row = rows[0]
        assert row["size_bytes"] == 4096
        assert row["title"] == "big.pdf"
        assert row["content_type"] == "application/pdf"
        # Don't bake PDF bytes into JSONL — too noisy and PHI-risky.
        assert "file_bytes" not in row
        assert "data" not in row

    def test_appends_dont_overwrite(self, tmp_path):
        """Multiple calls within a turn append to the same file."""
        s = _store(tmp_path, turn_id="turn-append")
        for i in range(3):
            s.create_observation(
                patient_id="abc",
                observation_payload={"code": {"text": f"obs-{i}"}},
            )
        rows = s.read_turn(patient_id="abc")
        assert len(rows) == 3
        # touched_paths records the single file we wrote to
        assert len(s.touched_paths) == 1
        # All rows in that file
        on_disk = _read_jsonl(s.touched_paths[0])
        assert len(on_disk) == 3


# --------------------------------------------------------------------------- #
# Turn isolation
# --------------------------------------------------------------------------- #


class TestTurnIsolation:
    def test_different_turns_write_to_different_files(self, tmp_path):
        s = _store(tmp_path, turn_id="turn-1")
        s.create_observation(patient_id="abc",
                             observation_payload={"code": {"text": "g1"}})
        s.set_turn_id("turn-2")
        s.create_observation(patient_id="abc",
                             observation_payload={"code": {"text": "g2"}})
        # Two distinct files
        assert len(s.touched_paths) == 2
        assert s.touched_paths[0] != s.touched_paths[1]
        # Each file has exactly one row
        assert len(_read_jsonl(s.touched_paths[0])) == 1
        assert len(_read_jsonl(s.touched_paths[1])) == 1

    def test_set_turn_id_rejects_empty(self, tmp_path):
        s = _store(tmp_path)
        with pytest.raises(ValueError):
            s.set_turn_id("")

    def test_list_turns_returns_known_turns(self, tmp_path):
        s = _store(tmp_path, turn_id="t-a")
        s.create_observation(patient_id="abc",
                             observation_payload={"code": {"text": "x"}})
        s.set_turn_id("t-b")
        s.create_observation(patient_id="abc",
                             observation_payload={"code": {"text": "y"}})
        turns = s.list_turns(patient_id="abc")
        assert set(turns) == {"t-a", "t-b"}

    def test_list_turns_empty_for_unknown_patient(self, tmp_path):
        s = _store(tmp_path)
        assert s.list_turns(patient_id="never-touched") == []


# --------------------------------------------------------------------------- #
# Patient id sanitization
# --------------------------------------------------------------------------- #


class TestPathSafety:
    def test_patient_id_with_slash_is_safe(self, tmp_path):
        s = _store(tmp_path, turn_id="turn-x")
        s.create_observation(
            patient_id="Patient/abc-123",
            observation_payload={"code": {"text": "x"}},
        )
        # No path traversal — file stays under tmp_path
        assert s.touched_paths[0].is_relative_to(tmp_path)
        # Slash collapsed to __
        assert "Patient__abc-123" in str(s.touched_paths[0])

    def test_path_traversal_is_neutralized(self, tmp_path):
        """A patient id with .. doesn't escape root_dir."""
        s = _store(tmp_path, turn_id="turn-x")
        s.create_observation(
            patient_id="../../etc/passwd",
            observation_payload={"code": {"text": "x"}},
        )
        # Wherever it landed, it MUST be under tmp_path
        assert s.touched_paths[0].is_relative_to(tmp_path)


# --------------------------------------------------------------------------- #
# Thread safety
# --------------------------------------------------------------------------- #


class TestThreadSafety:
    def test_concurrent_writes_all_land(self, tmp_path):
        s = _store(tmp_path, turn_id="turn-concurrent")
        n_threads = 8
        n_per_thread = 5
        errors: list[Exception] = []

        def worker(idx: int) -> None:
            try:
                for j in range(n_per_thread):
                    s.create_observation(
                        patient_id="abc",
                        observation_payload={"code": {"text": f"t{idx}-{j}"}},
                    )
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,))
                   for i in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert errors == []
        rows = s.read_turn(patient_id="abc")
        assert len(rows) == n_threads * n_per_thread
        # All rows are valid JSON dicts (no torn writes)
        for row in rows:
            assert isinstance(row, dict)
            assert row["kind"] == "Observation"


# --------------------------------------------------------------------------- #
# Configuration via env var
# --------------------------------------------------------------------------- #


class TestEnvVarRoot:
    def test_agent_facts_dir_env_picks_root(self, tmp_path, monkeypatch):
        monkeypatch.setenv("AGENT_FACTS_DIR", str(tmp_path / "from_env"))
        s = LocalFactsStore()  # no explicit root_dir
        s.create_observation(
            patient_id="abc",
            observation_payload={"code": {"text": "x"}},
        )
        assert s.touched_paths[0].is_relative_to(tmp_path / "from_env")
