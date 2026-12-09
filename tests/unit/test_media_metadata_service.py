from __future__ import annotations

import threading
from pathlib import Path

import media_metadata_service as metadata_module
from media_metadata_service import MediaMetadataService


def test_duration_probes_once_then_uses_signature_cache(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video-data")
    calls = []
    monkeypatch.setattr(metadata_module, "probe_media", lambda path, kind: (calls.append((path, kind)) or (12.5, {"video"})))
    service = MediaMetadataService(max_workers=1)
    ready = threading.Event()
    results = []
    callback = lambda *args: (results.append(args), ready.set())
    try:
        assert service.duration(str(video), callback) == 0.0
        assert ready.wait(timeout=2)
        path, size, mtime_ns, duration, error = results[0]
        assert service.accept_result(path, size, mtime_ns, duration, error, callback) == (True, False)
        assert service.duration(str(video), callback) == 12.5
        assert len(calls) == 1
        assert service.status(str(video), callback) == "12.5 s"
    finally:
        service.shutdown()


def test_request_deduplicates_pending_probe_and_reports_invalid_video(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "audio-only.mp4"
    video.write_bytes(b"media")
    entered = threading.Event()
    release = threading.Event()
    def probe(_path, _kind):
        entered.set()
        release.wait(timeout=2)
        return 5.0, {"audio"}
    monkeypatch.setattr(metadata_module, "probe_media", probe)
    service = MediaMetadataService(max_workers=1)
    ready = threading.Event()
    callbacks = []
    callback = lambda *args: (callbacks.append(args), ready.set())
    try:
        service.request(video, callback)
        assert entered.wait(timeout=2)
        service.request(video, callback)
        assert len(service._pending) == 1
        release.set()
        assert ready.wait(timeout=2)
        path, size, mtime_ns, duration, error = callbacks[0]
        assert duration == 0.0
        assert "pista de video" in error
        assert service.accept_result(path, size, mtime_ns, duration, error, callback) == (True, False)
        assert "Duración no disponible" in service.status(str(video), callback)
    finally:
        release.set()
        service.shutdown()


def test_duration_handles_missing_paths_and_trim_range_clamps_values(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(metadata_module, "probe_media", lambda *_args: (10.0, {"video"}))
    service = MediaMetadataService(max_workers=1)
    ready = threading.Event()
    events = []
    callback = lambda *args: (events.append(args), ready.set())
    try:
        assert service.duration("", callback) == 0.0
        assert service.duration(str(tmp_path / "missing.mp4"), callback) == 0.0
        assert service.trim_range(str(video), {}, callback) == (0.0, 0.0)
        assert ready.wait(timeout=2)
        path, size, mtime_ns, duration, error = events[0]
        service.accept_result(path, size, mtime_ns, duration, error, callback)
        trims = {str(video.resolve()): {"start": -5, "end": 20}}
        assert service.trim_range(str(video), trims, callback) == (0.0, 10.0)
        narrow = {str(video.resolve()): {"start": 4.0, "end": 4.1}}
        assert service.trim_range(str(video), narrow, callback) == (0.0, 10.0)
    finally:
        service.shutdown()


def test_accept_result_discards_stale_file_signature_and_requeues(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"v1")
    monkeypatch.setattr(metadata_module, "probe_media", lambda *_args: (8.0, {"video"}))
    service = MediaMetadataService(max_workers=1)
    completed = threading.Event()
    callbacks = []
    callback = lambda *args: (callbacks.append(args), completed.set())
    try:
        key = service._key(video)
        old_signature = service._signature(video)
        service._pending[key] = old_signature
        video.write_bytes(b"video-v2-is-longer")
        accepted, changed = service.accept_result(key, *old_signature, 5.0, "", callback)
        assert accepted is False and changed is True
        assert completed.wait(timeout=2)
        result = callbacks[0]
        assert result[1:3] == service._signature(video)
    finally:
        service.shutdown()


def test_invalidate_and_clear_remove_cached_and_pending_metadata(tmp_path: Path) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    service = MediaMetadataService(max_workers=1)
    try:
        key = service._key(video)
        signature = service._signature(video)
        service._cache[key] = 5.0
        service._signatures[key] = signature
        service._pending[key] = signature
        service._errors[key] = "bad file"
        service.invalidate(str(video))
        assert key not in service._cache | service._signatures | service._pending | service._errors
        service._cache[key] = 5.0
        service.clear()
        assert not service._cache and not service._pending and not service._errors
    finally:
        service.shutdown()


def test_request_handles_missing_stat_and_closed_executor(tmp_path: Path) -> None:
    missing = tmp_path / "missing.mp4"
    service = MediaMetadataService(max_workers=1)
    callback = lambda *_args: None
    try:
        service.request(missing, callback)
        assert "Archivo no encontrado" in service.status(str(missing), callback)
    finally:
        service.shutdown()
    existing = tmp_path / "existing.mp4"
    existing.write_bytes(b"video")
    service.request(existing, callback)
    assert str(existing.resolve()) in service._errors
    assert "shutdown" in service._errors[str(existing.resolve())].lower()
