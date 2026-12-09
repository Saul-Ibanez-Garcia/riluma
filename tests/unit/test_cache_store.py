from __future__ import annotations

import json
from pathlib import Path

from riluma_backend.infrastructure.cache_store import (
    JsonCacheStore, frame_quality_cache_store, semantic_cache_store, technical_cache_store,
)


def test_json_cache_store_round_trips_atomically(tmp_path: Path) -> None:
    target = tmp_path / "cache.json"
    store = JsonCacheStore(target, max_bytes=1024)

    assert store.save({"items": [1, 2, 3]})
    assert store.load() == {"items": [1, 2, 3]}
    assert not list(tmp_path.glob("*.tmp"))
    assert not list(tmp_path.glob(".*.tmp"))


def test_json_cache_store_rejects_payload_larger_than_limit(tmp_path: Path) -> None:
    target = tmp_path / "bounded.json"
    store = JsonCacheStore(target, max_bytes=32)

    assert not store.save({"large": "x" * 100})
    assert not target.exists()


def test_json_cache_store_ignores_corrupt_or_oversized_files(tmp_path: Path) -> None:
    target = tmp_path / "broken.json"
    target.write_text("{not-json", encoding="utf-8")
    assert JsonCacheStore(target, max_bytes=100).load() is None
    target.write_text(json.dumps({"value": "x" * 100}), encoding="utf-8")
    assert JsonCacheStore(target, max_bytes=8).load() is None


def test_semantic_and_technical_caches_use_different_namespaces(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("RILUMA_CACHE_DIR", str(tmp_path))

    technical = technical_cache_store()
    semantic = semantic_cache_store()

    assert technical.path.parent == semantic.path.parent == tmp_path
    assert technical.path != semantic.path
    assert technical.path.name == "video_profiles_v1.json"
    assert semantic.path.name == "semantic-cache-v1.json"


def test_frame_quality_cache_has_its_own_bounded_namespace(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("RILUMA_CACHE_DIR", str(tmp_path))
    frame_quality = frame_quality_cache_store()
    technical = technical_cache_store()
    semantic = semantic_cache_store()

    assert frame_quality.path == tmp_path / "frame-quality-v1.json"
    assert frame_quality.max_bytes == 1024 * 1024
    assert frame_quality.path not in {technical.path, semantic.path}
