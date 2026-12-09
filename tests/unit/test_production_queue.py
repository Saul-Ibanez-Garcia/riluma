from __future__ import annotations

import json
from pathlib import Path

import pytest

import production_queue as queue


def sample_items():
    return [
        {"id": "job-1", "audio": "/media/a.wav", "output": "/out/a.mp4"},
        {"id": "job-2", "audio": "/media/b.wav", "output": "/out/b.mp4"},
    ]


def test_create_queue_normalizes_initial_items():
    state = queue.create_queue(sample_items(), {"preset": "vertical"})
    assert state["schema_version"] == queue.QUEUE_SCHEMA_VERSION
    assert state["status"] == "queued"
    assert [item["status"] for item in state["items"]] == ["pending", "pending"]
    assert state["shared"] == {"preset": "vertical"}


def test_load_queue_recovers_interrupted_running_items(tmp_path: Path):
    state = queue.create_queue(sample_items(), {})
    state["items"][0]["status"] = "running"
    state["items"][1]["status"] = "succeeded"
    source = tmp_path / "queue.json"
    source.write_text(json.dumps(state), encoding="utf-8")
    loaded = queue.load_queue(source)
    assert loaded["status"] == "interrupted"
    assert loaded["items"][0]["status"] == "pending"
    assert "terminó durante este trabajo" in loaded["items"][0]["error"]
    assert loaded["items"][1]["status"] == "succeeded"


def test_load_queue_discards_invalid_items_and_normalizes_attempts(tmp_path: Path):
    state = queue.create_queue(sample_items(), {})
    state["items"] = [
        {"audio": "", "output": "x"},
        {"audio": "a", "output": "b", "status": "unknown", "attempts": "bad"},
    ]
    source = tmp_path / "queue.json"
    source.write_text(json.dumps(state), encoding="utf-8")
    loaded = queue.load_queue(source)
    assert len(loaded["items"]) == 1
    assert loaded["items"][0]["status"] == "pending"
    assert loaded["items"][0]["attempts"] == 0


@pytest.mark.parametrize("payload", [[], {"schema_version": 999}, {"schema_version": 1, "shared": [], "items": []}])
def test_invalid_queue_payload_returns_none(tmp_path: Path, payload):
    source = tmp_path / "queue.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    assert queue.load_queue(source) is None


def test_corrupt_or_missing_queue_returns_none(tmp_path: Path):
    source = tmp_path / "broken.json"
    source.write_text("{broken", encoding="utf-8")
    assert queue.load_queue(source) is None
    assert queue.load_queue(tmp_path / "missing.json") is None


def test_save_queue_is_atomic_and_round_trips(tmp_path: Path):
    source = tmp_path / "nested" / "queue.json"
    state = queue.create_queue(sample_items(), {"language": "es"})
    queue.save_queue_atomic(source, state)
    assert queue.load_queue(source)["shared"] == {"language": "es"}
    assert not list(source.parent.glob("*.tmp"))


def test_resumable_indices_skip_succeeded_and_running():
    state = {"items": [
        {"status": "pending"}, {"status": "running"}, {"status": "succeeded"},
        {"status": "failed"}, {"status": "cancelled"},
    ]}
    assert queue.resumable_indices(state) == [0, 3, 4]
    assert queue.resumable_indices(None) == []


def test_queue_summary_describes_counts_and_interruption():
    state = queue.create_queue(sample_items(), {})
    state["status"] = "interrupted"
    state["items"][0]["status"] = "failed"
    assert "2 narración(es)" in queue.queue_summary(state)
    assert "1 fallida(s)" in queue.queue_summary(state)
    assert "sesión anterior interrumpida" in queue.queue_summary(state)
    assert queue.queue_summary(None) == "No hay ningún lote guardado."
