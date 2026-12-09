from pathlib import Path
import threading

import waveform_service
from waveform_service import WaveformService


def test_waveform_rejects_invalid_kind_and_missing_media(tmp_path: Path):
    service = WaveformService()
    callback = lambda *_args: None
    assert service.start("video", "x.wav", tmp_path, 1, callback, lambda _m: None).state == "invalid"
    assert service.start("music", str(tmp_path / "missing.wav"), tmp_path, 1, callback, lambda _m: None).state == "missing"


def test_waveform_returns_cached_file(tmp_path: Path):
    media = tmp_path / "audio.wav"
    media.write_bytes(b"audio")
    cache_dir = tmp_path / "cache" / "waveforms"
    cache_dir.mkdir(parents=True)
    import hashlib
    stat = media.stat()
    digest = hashlib.sha256(f"narration|{media.resolve(strict=False)}|{stat.st_size}|{stat.st_mtime_ns}".encode()).hexdigest()[:24]
    cached = cache_dir / f"narration-{digest}.png"
    cached.write_bytes(b"x" * 200)
    result = WaveformService().start("narration", str(media), tmp_path / "cache", 2, lambda *_a: None, lambda _m: None)
    assert result.state == "cached"
    assert result.path == str(cached)


def test_waveform_worker_publishes_atomically_and_calls_callback(monkeypatch, tmp_path: Path):
    media = tmp_path / "audio.wav"
    media.write_bytes(b"audio")
    ready = threading.Event()
    received = []

    def render(_source, destination):
        Path(destination).write_bytes(b"png" * 100)

    monkeypatch.setattr(waveform_service, "render_audio_waveform", render)
    result = WaveformService().start(
        "music", str(media), tmp_path / "cache", 17,
        lambda *args: (received.append(args), ready.set()), lambda _message: None,
    )
    assert result.state == "started"
    assert ready.wait(3)
    result.thread.join(timeout=3)
    assert received[0][0:3] == ("music", 17, str(media))
    assert Path(received[0][3]).is_file()
    assert Path(received[0][3]).stat().st_size > 100
    assert not list((tmp_path / "cache" / "waveforms").glob("*.tmp.png"))


def test_waveform_worker_reports_failure_and_still_signals_ready(monkeypatch, tmp_path: Path):
    media = tmp_path / "audio.wav"
    media.write_bytes(b"audio")
    ready = threading.Event()
    logs = []
    received = []
    def fail(*_args):
        raise RuntimeError("decoder failed")
    monkeypatch.setattr(waveform_service, "render_audio_waveform", fail)
    result = WaveformService().start("narration", str(media), tmp_path / "cache", 3,
        lambda *args: (received.append(args), ready.set()), logs.append)
    assert ready.wait(3)
    result.thread.join(timeout=3)
    assert received[0][3] == ""
    assert "decoder failed" in logs[0]
