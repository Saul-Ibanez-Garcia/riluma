from __future__ import annotations

from array import array
from pathlib import Path
from types import SimpleNamespace
import threading

import pytest

import audio_visual_analysis as analysis


def make_media(path: Path, content: bytes = b"media") -> Path:
    path.write_bytes(content)
    return path


def test_binary_deduplication_keeps_first_copy_and_reserved_content(tmp_path: Path):
    first = make_media(tmp_path / "first.mp4", b"same-bytes")
    duplicate = make_media(tmp_path / "renamed.mp4", b"same-bytes")
    unique = make_media(tmp_path / "unique.mp4", b"different")
    reserved = make_media(tmp_path / "closing.mp4", b"reserved")
    logs = []
    result = analysis.deduplicate_identical_files(
        [(first, 2.0), (duplicate, 2.0), (unique, 2.0), (reserved, 2.0)],
        logs.append, reserved_paths=[reserved],
    )
    assert result == [(first, 2.0), (unique, 2.0)]
    assert any("contenido idéntico" in message for message in logs)
    assert any("video de cierre" in message for message in logs)


def test_binary_deduplication_keeps_unreadable_paths(monkeypatch, tmp_path: Path):
    existing = make_media(tmp_path / "existing.mp4")
    missing = tmp_path / "missing.mp4"
    result = analysis.deduplicate_identical_files([(existing, 1), (missing, 2)], lambda _m: None)
    assert (existing, 1) in result
    assert (missing, 2) in result


def test_waveform_sampling_is_bounded_and_handles_bad_inputs():
    assert analysis._waveform_sample_rate(10, 1000) == 6000
    rate = analysis._waveform_sample_rate(500, 4096, 100)
    assert 1 <= rate <= 6000
    assert analysis._waveform_sample_rate("bad", 1200) == 6000


def test_waveform_envelope_handles_empty_short_and_nonfinite_samples():
    peak, lows, highs = analysis._waveform_envelope([], 3)
    assert peak == 0.0 and len(lows) == len(highs) == 3
    peak, lows, highs = analysis._waveform_envelope([0.2, -0.4, float("nan")], 5)
    assert peak == pytest.approx(0.4)
    assert min(lows) == pytest.approx(-0.4)
    assert max(highs) == pytest.approx(0.2)


def test_render_waveform_uses_probe_and_emits_png(monkeypatch, tmp_path: Path):
    pytest.importorskip("PIL")
    source = make_media(tmp_path / "audio.wav")
    pcm = array("f", [0.0, 0.2, -0.4, 0.7, -0.1] * 400).tobytes()
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(analysis, "probe_media", lambda *_args: (2.0, {"audio"}))
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=pcm, stderr=b""))
    output = tmp_path / "cache" / "wave.png"
    assert analysis.render_audio_waveform(source, output, width=320, height=48) == str(output)
    assert output.read_bytes().startswith(b"\x89PNG")


def test_render_waveform_reports_missing_ffmpeg_source_stream_and_decode(monkeypatch, tmp_path: Path):
    source = make_media(tmp_path / "audio.wav")
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: None)
    with pytest.raises(RuntimeError, match="FFmpeg"):
        analysis.render_audio_waveform(source, tmp_path / "out.png")
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "ffmpeg")
    with pytest.raises(RuntimeError, match="No se encuentra el audio"):
        analysis.render_audio_waveform(tmp_path / "missing.wav", tmp_path / "out.png")
    with pytest.raises(ValueError, match="Dimensiones"):
        analysis.render_audio_waveform(source, tmp_path / "out.png", width=100, height=20)
    monkeypatch.setattr(analysis, "probe_media", lambda *_args: (1.0, {"video"}))
    with pytest.raises(RuntimeError, match="no contiene una pista"):
        analysis.render_audio_waveform(source, tmp_path / "out.png")
    monkeypatch.setattr(analysis, "probe_media", lambda *_args: (1.0, {"audio"}))
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stdout=b"", stderr=b"decode error"))
    with pytest.raises(RuntimeError, match="decode error"):
        analysis.render_audio_waveform(source, tmp_path / "out.png")


def test_perceptual_fingerprint_is_cached_and_requires_complete_frames(monkeypatch, tmp_path: Path):
    source = make_media(tmp_path / "clip.mp4")
    analysis._PERCEPTUAL_FINGERPRINT_CACHE.clear()
    calls = []
    frame = bytes([128, 64, 32] * (9 * 8))
    output = frame * 4
    monkeypatch.setattr(analysis, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_a, **_k: (calls.append(1) or SimpleNamespace(returncode=0, stdout=output)))
    first = analysis._perceptual_fingerprint(source, duration=2.0)
    second = analysis._perceptual_fingerprint(source, duration=2.0)
    assert first == second
    assert len(calls) == 1
    assert len(first) == 3
    monkeypatch.setattr(analysis.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=0, stdout=b"short"))
    other = make_media(tmp_path / "other.mp4")
    assert analysis._perceptual_fingerprint(other, duration=2.0) is None


def test_perceptual_comparison_supports_hashes_and_shape_color_descriptors():
    assert analysis._fingerprint_hamming(0b1010, 0b1001) == 2
    assert analysis._fingerprints_look_same((10, 11), (10, 11)) is True
    baseline = ((10, 100, 110, 120, 110, 8), (11, 100, 110, 120, 110, 8))
    assert analysis._fingerprints_look_same(baseline, baseline) is True
    distant = ((0xFFFFFFFF, 180, 180, 180, 180, 80),) * 2
    assert analysis._fingerprints_look_same(baseline, distant) is False
    assert analysis._fingerprints_look_same((), ()) is False


def test_visual_deduplication_is_deterministic_and_honors_limit_and_cancel(tmp_path: Path):
    one = make_media(tmp_path / "one.mp4")
    two = make_media(tmp_path / "two.mp4", b"second")
    fingerprints = {str(one): (1, 2), str(two): (1, 2)}
    logs = []
    result = analysis.deduplicate_visually_similar_files(
        [(one, 1.0), (two, 1.0)], logs.append,
        fingerprint_fn=lambda path, _duration: fingerprints[str(path)],
    )
    assert result == [(one, 1.0)]
    assert any("duplicado visual" in message for message in logs)
    assert len(analysis.deduplicate_visually_similar_files([(one, 1), (two, 2)], logs.append, max_candidates=1)) == 2
    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(Exception):
        analysis.deduplicate_visually_similar_files([(one, 1)], logs.append, cancel_event=cancelled)
