from __future__ import annotations

from pathlib import Path

import pytest

import reel_core
from media_runtime import GenerationCancelled


def test_build_reel_commits_staging_and_writes_quality_report(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "render.mp4"
    logs = []

    def render(_audio, _clips, _music, staging, _settings, log, **_kwargs):
        staging.write_bytes(b"new-video")
        log(f"¡Listo! Video guardado en: {staging}")
        log("render complete")

    monkeypatch.setattr(reel_core, "_build_reel_impl", render)
    report = {"status": "pass", "warning_count": 0, "checks": []}
    monkeypatch.setattr(reel_core, "write_export_quality_report", lambda *_args: (Path("quality.json"), report))
    reel_core.build_reel(
        tmp_path / "voice.wav", [tmp_path / "clip.mp4"], None, output, {}, logs.append,
    )
    assert output.read_bytes() == b"new-video"
    assert any("render complete" in line for line in logs)
    assert any("guardado en" in line and str(output) in line for line in logs)
    assert not any(".render-" in line and "¡Listo!" in line for line in logs)
    assert not list(tmp_path.glob("*.render-*.mp4"))


def test_build_reel_preserves_previous_output_if_render_fails(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "render.mp4"
    output.write_bytes(b"previous")

    def fail(_audio, _clips, _music, staging, *_args, **_kwargs):
        staging.write_bytes(b"partial")
        raise RuntimeError("encoder error")

    monkeypatch.setattr(reel_core, "_build_reel_impl", fail)
    with pytest.raises(RuntimeError, match="encoder error"):
        reel_core.build_reel(tmp_path / "voice.wav", [], None, output, {}, lambda _msg: None)
    assert output.read_bytes() == b"previous"
    assert not list(tmp_path.glob("*.render-*.mp4"))


def test_build_reel_preserves_previous_output_when_cancelled_before_commit(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "render.mp4"
    output.write_bytes(b"previous")
    cancel = __import__("threading").Event()

    def render(_audio, _clips, _music, staging, *_args, **_kwargs):
        staging.write_bytes(b"new")
        cancel.set()

    monkeypatch.setattr(reel_core, "_build_reel_impl", render)
    with pytest.raises(GenerationCancelled):
        reel_core.build_reel(tmp_path / "voice.wav", [], None, output, {}, lambda _msg: None, cancel_event=cancel)
    assert output.read_bytes() == b"previous"
    assert not list(tmp_path.glob("*.render-*.mp4"))


def test_build_reel_rejects_output_directory_and_source_collision(tmp_path: Path) -> None:
    output_dir = tmp_path / "folder"
    output_dir.mkdir()
    with pytest.raises(RuntimeError, match="directorio"):
        reel_core.build_reel(tmp_path / "voice.wav", [], None, output_dir, {}, lambda _msg: None)
    source = tmp_path / "voice.wav"
    source.write_bytes(b"audio")
    with pytest.raises(RuntimeError, match="no puede coincidir"):
        reel_core.build_reel(source, [], None, source, {}, lambda _msg: None)


def test_build_reel_quality_report_failure_does_not_invalidate_video(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "render.mp4"
    monkeypatch.setattr(
        reel_core, "_build_reel_impl",
        lambda _audio, _clips, _music, staging, *_args, **_kwargs: staging.write_bytes(b"valid-video"),
    )
    monkeypatch.setattr(reel_core, "write_export_quality_report", lambda *_args: (_ for _ in ()).throw(OSError("disk full")))
    logs = []
    reel_core.build_reel(tmp_path / "voice.wav", [], None, output, {}, logs.append)
    assert output.read_bytes() == b"valid-video"
    assert any("no se pudo crear el informe" in item for item in logs)


def test_build_reel_runs_quality_director_and_uses_repaired_audio_metrics(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "render.mp4"
    monkeypatch.setattr(
        reel_core, "_build_reel_impl",
        lambda _audio, _clips, _music, staging, *_args, **_kwargs: staging.write_bytes(b"valid-video"),
    )
    director = {
        "status": "pass",
        "checks": [{"name": "decode_integrity", "status": "pass", "detail": "OK"}],
        "repairs": [{"name": "audio_peak_limiter", "status": "applied", "detail": "-0.2 a -1.1 dBFS"}],
        "audio_metrics": {"integrated_lufs": -15.8, "true_peak_dbfs": -1.1},
    }
    monkeypatch.setattr(reel_core, "run_quality_director", lambda *_args: director)
    observed = {}

    def capture_report(_path, settings):
        observed.update(settings)
        return Path("quality.json"), {"status": "pass", "warning_count": 0, "checks": []}

    monkeypatch.setattr(reel_core, "write_export_quality_report", capture_report)
    reel_core.build_reel(tmp_path / "voice.wav", [], None, output, {}, lambda _message: None)
    assert observed["_riluma_quality_director"] is director
    assert observed["_riluma_audio_metrics"]["true_peak_dbfs"] == -1.1
    assert output.read_bytes() == b"valid-video"
