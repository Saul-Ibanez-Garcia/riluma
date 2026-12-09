from __future__ import annotations

import io
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import clip_analysis as analysis
from riluma_backend.infrastructure.cache_store import JsonCacheStore

_ORIGINAL_LOAD_PROFILE_CACHE = analysis._load_video_profile_cache


@pytest.fixture(autouse=True)
def reset_analysis_caches(monkeypatch):
    with analysis._SCENE_BOUNDARY_CACHE_LOCK:
        analysis._SCENE_BOUNDARY_CACHE.clear()
    with analysis._VIDEO_PROFILE_CACHE_LOCK:
        analysis._VIDEO_PROFILE_CACHE.clear()
        analysis._VIDEO_PROFILE_CACHE_LOADED = True
        analysis._VIDEO_PROFILE_CACHE_SAVE_COUNTER = 0
    with analysis._FRAME_QUALITY_CACHE_LOCK:
        analysis._FRAME_QUALITY_CACHE.clear()
        analysis._FRAME_QUALITY_CACHE_LOADED = True
        analysis._FRAME_QUALITY_CACHE_SAVE_COUNTER = 0
    monkeypatch.setattr(analysis, "_load_video_profile_cache", lambda: None)


def test_parse_frame_rate_supports_fraction_decimal_and_invalid_values() -> None:
    assert analysis._parse_frame_rate("30000/1001") == pytest.approx(29.97003, rel=1e-5)
    assert analysis._parse_frame_rate("25") == 25.0
    assert analysis._parse_frame_rate("0/0") == 0.0
    assert analysis._parse_frame_rate("25/0") == 0.0
    assert analysis._parse_frame_rate("bad") == 0.0
    assert analysis._parse_frame_rate(None) == 0.0


def test_detect_scene_boundaries_skips_missing_tool_and_short_clip(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: None)
    assert analysis._detect_scene_boundaries(tmp_path / "clip.mp4", 10) == []
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    assert analysis._detect_scene_boundaries(tmp_path / "clip.mp4", 2.0) == []
    assert analysis._detect_scene_boundaries(tmp_path / "clip.mp4", 46.0) == []


def test_detect_scene_boundaries_parses_filters_deduplicates_and_caches(monkeypatch, tmp_path: Path) -> None:
    calls = []
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stderr="pts_time:0.5 pts_time:1.5 pts_time:1.5 pts_time:9.9", stdout="")

    monkeypatch.setattr(analysis.subprocess, "run", run)
    path = tmp_path / "clip.mp4"
    result = analysis._detect_scene_boundaries(path, 10.0)
    assert result == [0.5, 1.5]
    assert analysis._detect_scene_boundaries(path, 10.0) == result
    assert len(calls) == 1
    assert calls[0][0][calls[0][0].index("-vf") + 1] == "select='gt(scene,0.32)',showinfo"


def test_detect_scene_boundaries_limits_number_of_points(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "/ffmpeg")
    values = " ".join(f"pts_time:{index + 0.5}" for index in range(16))
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stderr=values, stdout=""))
    result = analysis._detect_scene_boundaries(tmp_path / "clip.mp4", 20, max_points=4)
    assert len(result) == 4
    assert result == sorted(result)


def test_detect_scene_boundaries_caches_failure_as_empty(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "/ffmpeg")
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired("ffmpeg", 2)))
    path = tmp_path / "clip.mp4"
    assert analysis._detect_scene_boundaries(path, 12) == []
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("Debe utilizar caché"))
    assert analysis._detect_scene_boundaries(path, 12) == []


def test_video_profile_cache_path_and_cache_persistence(monkeypatch) -> None:
    class Store:
        path = Path("/cache/profiles.json")
        def __init__(self):
            self.saved = None
        def load(self):
            return {"/video|100|200": {"width": 1280, "height": 720, "fps": 30, "bit_rate": 1000}, "bad": [1]}
        def save(self, payload):
            self.saved = payload

    store = Store()
    monkeypatch.setattr(analysis, "_VIDEO_PROFILE_STORE", store)
    monkeypatch.setattr(analysis, "_VIDEO_PROFILE_CACHE_LOADED", False)
    _ORIGINAL_LOAD_PROFILE_CACHE()
    assert analysis._video_profile_cache_path() == store.path
    assert ("/video", "100", "200") in analysis._VIDEO_PROFILE_CACHE
    analysis._save_video_profile_cache()
    assert "/video|100|200" in store.saved


def test_probe_video_profile_reads_and_caches_ffprobe_result(monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"video")
    monkeypatch.setattr(analysis, "find_ffprobe", lambda: "/usr/bin/ffprobe")
    calls = []
    payload = {"streams": [{"width": "1920", "height": "1080", "avg_frame_rate": "30000/1001", "r_frame_rate": "30/1", "bit_rate": "5000000"}]}
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: calls.append(True) or SimpleNamespace(returncode=0, stdout=__import__("json").dumps(payload), stderr=""))
    first = analysis.probe_video_profile(path)
    second = analysis.probe_video_profile(path)
    assert first == second
    assert first["width"] == 1920
    assert first["fps"] == pytest.approx(29.97003, rel=1e-5)
    assert len(calls) == 1


def test_probe_video_profile_requires_ffprobe(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(analysis, "find_ffprobe", lambda: None)
    with pytest.raises(RuntimeError, match="FFprobe"):
        analysis.probe_video_profile(tmp_path / "clip.mp4")


def test_probe_video_profile_reports_timeout(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(analysis, "find_ffprobe", lambda: "/ffprobe")
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired("ffprobe", 30)))
    with pytest.raises(RuntimeError, match="demasiado"):
        analysis.probe_video_profile(tmp_path / "clip.mp4")


def test_probe_video_profile_reports_nonzero_return_code(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(analysis, "find_ffprobe", lambda: "/ffprobe")
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stderr="invalid media", stdout=""))
    with pytest.raises(RuntimeError, match="invalid media"):
        analysis.probe_video_profile(tmp_path / "clip.mp4")


@pytest.mark.parametrize("stdout", ["not json", "{}", '{"streams":[{"width":"invalid"}]}'])
def test_probe_video_profile_returns_zero_profile_for_malformed_metadata(monkeypatch, tmp_path: Path, stdout: str) -> None:
    monkeypatch.setattr(analysis, "find_ffprobe", lambda: "/ffprobe")
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=stdout, stderr=""))
    result = analysis.probe_video_profile(tmp_path / "clip.mp4")
    assert result == {"width": 0, "height": 0, "fps": 0.0, "bit_rate": 0}


def test_clip_quality_score_rewards_resolution_fps_and_aspect() -> None:
    low = analysis._clip_quality_score({"width": 320, "height": 240, "fps": 10}, 1, "Rellenar y recortar")
    high = analysis._clip_quality_score({"width": 1080, "height": 1920, "fps": 60}, 8, "Rellenar y recortar")
    blurred = analysis._clip_quality_score({"width": 1920, "height": 1080, "fps": 30}, 8, "Fondo desenfocado")
    assert 0 <= low < high <= 1
    assert 0 <= blurred <= 1


def test_order_for_visual_variety_handles_empty_and_orders_all_items() -> None:
    assert analysis._order_for_visual_variety([]) == []
    items = [
        {"path": Path("a.mp4"), "profile": {"width": 1080, "height": 1920}, "score": 0.8, "duration": 4},
        {"path": Path("b.mp4"), "profile": {"width": 1920, "height": 1080}, "score": 0.8, "duration": 4},
        {"path": Path("c.mp4"), "profile": {"width": 800, "height": 800}, "score": 0.4, "duration": 2},
    ]
    ordered = analysis._order_for_visual_variety(items)
    assert len(ordered) == 3
    assert {item["path"] for item in ordered} == {item["path"] for item in items}
    assert ordered[0]["score"] == 0.8


def test_duration_prefix_sums_and_unique_takes_respect_total() -> None:
    items = [{"duration": 2.0}, {"duration": 5.0}, {"duration": 4.0}]
    assert analysis._duration_prefix_sums(items) == [0.0, 2.0, 7.0, 11.0]
    takes = analysis._allocate_unique_takes(items, 6.0)
    assert sum(takes) == pytest.approx(6.0)
    assert all(0 <= take <= item["duration"] for take, item in zip(takes, items))
    assert analysis._allocate_unique_takes([], 4) == []
    assert analysis._allocate_unique_takes(items, 20) == [2, 5, 4]
    assert analysis._allocate_unique_takes(items, 0) == [0, 0, 0]


def test_sample_frame_quality_handles_missing_ffmpeg_and_invalid_frame(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: None)
    assert analysis._sample_frame_quality(tmp_path / "clip.mp4", 1.0) is None
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "/ffmpeg")
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stdout=b""))
    assert analysis._sample_frame_quality(tmp_path / "clip.mp4", 1.0) is None


def test_sample_frame_quality_caches_by_source_signature_and_invalidates_on_change(monkeypatch, tmp_path: Path) -> None:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (120, 80), (110, 130, 150)).save(buffer, format="PNG")
    image_bytes = buffer.getvalue()
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source-v1")
    calls = []
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "/ffmpeg")

    def extract(*_args, **_kwargs):
        calls.append(True)
        return SimpleNamespace(returncode=0, stdout=image_bytes)

    monkeypatch.setattr(analysis.subprocess, "run", extract)
    first = analysis._sample_frame_quality(source, 1.2344)
    second = analysis._sample_frame_quality(source, 1.2344)
    assert first == pytest.approx(second)
    assert len(calls) == 1

    previous_stat = source.stat()
    source.write_bytes(b"source-v2")
    source_stat = source.stat()
    import os
    os.utime(source, ns=(source_stat.st_atime_ns, previous_stat.st_mtime_ns + 2_000_000))
    third = analysis._sample_frame_quality(source, 1.2344)
    assert third == pytest.approx(first)
    assert len(calls) == 2


def test_sample_frame_quality_persists_cache_between_sessions(monkeypatch, tmp_path: Path) -> None:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (120, 80), (80, 100, 120)).save(buffer, format="PNG")
    source = tmp_path / "source.mp4"
    source.write_bytes(b"persistent-source")
    store = JsonCacheStore(tmp_path / "frame-cache.json", max_bytes=1024 * 1024)
    monkeypatch.setattr(analysis, "_FRAME_QUALITY_CACHE_STORE", store)
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "/ffmpeg")
    calls = []

    def extract(*_args, **_kwargs):
        calls.append(True)
        return SimpleNamespace(returncode=0, stdout=buffer.getvalue())

    monkeypatch.setattr(analysis.subprocess, "run", extract)
    score = analysis._sample_frame_quality(source, 0.75)
    analysis._save_frame_quality_cache()

    with analysis._FRAME_QUALITY_CACHE_LOCK:
        analysis._FRAME_QUALITY_CACHE.clear()
        analysis._FRAME_QUALITY_CACHE_LOADED = False
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("FFmpeg no debe ejecutarse")))
    assert analysis._sample_frame_quality(source, 0.75) == pytest.approx(score)
    assert len(calls) == 1


def test_sample_frame_quality_does_not_cache_failed_extraction(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    calls = []
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "/ffmpeg")

    def failed_extract(*_args, **_kwargs):
        calls.append(True)
        return SimpleNamespace(returncode=1, stdout=b"")

    monkeypatch.setattr(analysis.subprocess, "run", failed_extract)
    assert analysis._sample_frame_quality(source, 1.0) is None
    assert analysis._sample_frame_quality(source, 1.0) is None
    assert len(calls) == 2


def test_sample_frame_quality_scores_valid_image(monkeypatch, tmp_path: Path) -> None:
    from PIL import Image
    buffer = io.BytesIO()
    image = Image.new("RGB", (120, 80))
    pixels = image.load()
    for x in range(image.width):
        for y in range(image.height):
            pixels[x, y] = (x * 2 % 255, y * 3 % 255, (x + y) % 255)
    image.save(buffer, format="PNG")
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "/ffmpeg")
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=buffer.getvalue()))
    score = analysis._sample_frame_quality(tmp_path / "clip.mp4", 1.0)
    assert score is not None and 0 <= score <= 1


def test_choose_segment_start_uses_deterministic_midpoint_for_non_file(tmp_path: Path) -> None:
    logs: list[str] = []
    path = tmp_path / "missing.mp4"
    first = analysis._choose_segment_start(path, 10, 4, logs.append)
    second = analysis._choose_segment_start(path, 10, 4, lambda _message: None)
    assert first == pytest.approx(3.0)
    assert second == first
    assert any("punto medio determinista" in message for message in logs)


def test_choose_segment_start_selects_best_visual_candidate(monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"video")
    monkeypatch.setattr(analysis, "_detect_scene_boundaries", lambda *_args: [2.0, 4.0])
    monkeypatch.setattr(analysis, "_sample_frame_quality", lambda _path, timestamp: timestamp / 10.0)
    logs = []
    result = analysis._choose_segment_start(path, 10, 4, logs.append)
    assert result == pytest.approx(6.0)
    assert "puntuación" in logs[0]


def test_choose_segment_start_uses_deterministic_midpoint_without_frame_scores(monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"video")
    monkeypatch.setattr(analysis, "_detect_scene_boundaries", lambda *_args: [])
    monkeypatch.setattr(analysis, "_sample_frame_quality", lambda *_args: None)
    logs: list[str] = []
    first = analysis._choose_segment_start(path, 10, 4, logs.append, source_offset=2.0)
    second = analysis._choose_segment_start(path, 10, 4, lambda _message: None, source_offset=2.0)
    assert first == pytest.approx(5.0)
    assert second == first
    assert any("punto medio determinista" in message for message in logs)
