from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import diagnostics_service
from diagnostics_service import DiagnosticsService
from environment_check import (
    collect_environment_diagnostics,
    detect_local_clip_model,
    whisper_model_is_available,
)


def test_environment_diagnostics_identifies_required_and_optional_capabilities() -> None:
    ready = collect_environment_diagnostics(
        "/usr/bin/ffmpeg", "/usr/bin/ffprobe",
        faster_whisper_available=True, av_available=True,
        subtitles_enabled=False, semantic_montage=False,
        clip_available=True, local_clip_model_available=True,
        local_whisper_model_available=True,
    )
    assert ready["ready"] is True
    assert ready["whisper_required"] is False
    assert ready["clip_available"] is True
    assert "modelo local detectados" in ready["details"]

    not_ready = collect_environment_diagnostics(
        None, None, faster_whisper_available=False, av_available=False,
        subtitles_enabled=True, semantic_montage=True,
        clip_available=False, local_clip_model_available=True,
    )
    assert not_ready["ready"] is False
    assert not_ready["whisper_required"] is True
    assert "FFmpeg: no encontrado" in not_ready["details"]
    assert "modelo CLIP local" in not_ready["details"]


def test_environment_model_detection_respects_configured_paths(tmp_path: Path, monkeypatch) -> None:
    clip_dir = tmp_path / "clip"
    clip_dir.mkdir()
    (clip_dir / "config.json").write_text("{}", encoding="utf-8")
    (clip_dir / "model.safetensors").write_bytes(b"model")
    whisper_dir = tmp_path / "whisper"
    whisper_dir.mkdir()
    (whisper_dir / "model.bin").write_bytes(b"model")
    monkeypatch.setenv("RILUMA_CLIP_MODEL", str(clip_dir))
    monkeypatch.setenv("RILUMA_WHISPER_MODEL", str(whisper_dir))
    assert detect_local_clip_model(tmp_path / "app") == str(clip_dir.resolve())
    assert whisper_model_is_available() is True


def test_diagnostics_collect_uses_available_modules_and_configured_model(tmp_path: Path, monkeypatch) -> None:
    clip_dir = tmp_path / "model"
    clip_dir.mkdir()
    (clip_dir / "config.json").write_text("{}", encoding="utf-8")
    (clip_dir / "pytorch_model.bin").write_bytes(b"model")
    service = DiagnosticsService()
    monkeypatch.setattr(service, "module_available", lambda name: name in {"faster_whisper", "av", "torch", "transformers", "safetensors"})
    monkeypatch.setattr(diagnostics_service, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(diagnostics_service, "find_ffprobe", lambda: "/usr/bin/ffprobe")
    monkeypatch.setattr(diagnostics_service, "whisper_model_is_available", lambda: True)
    result = service.collect({"semantic_model_path": str(clip_dir), "subtitles": False}, tmp_path)
    assert result["ready"] is True
    assert result["clip_available"] is True
    assert result["local_clip_model_available"] is True


def test_diagnostics_module_available_handles_missing_and_broken_modules(monkeypatch) -> None:
    monkeypatch.setattr(diagnostics_service.importlib.util, "find_spec", lambda _name: None)
    assert DiagnosticsService.module_available("missing_optional_dependency") is False

    def raise_error(_name):
        raise ImportError("broken module")

    monkeypatch.setattr(diagnostics_service.importlib.util, "find_spec", raise_error)
    assert DiagnosticsService.module_available("broken_optional_dependency") is False


def test_binary_version_reports_missing_and_subprocess_failures(monkeypatch) -> None:
    assert DiagnosticsService._binary_version("ffmpeg", None) == "ffmpeg: no encontrado"
    monkeypatch.setattr(
        diagnostics_service.subprocess, "run",
        lambda *_args, **_kwargs: SimpleNamespace(stdout="ffmpeg version 7\nmore", stderr="", returncode=0),
    )
    assert DiagnosticsService._binary_version("ffmpeg", "/usr/bin/ffmpeg") == "ffmpeg version 7"
    monkeypatch.setattr(
        diagnostics_service.subprocess, "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired("ffmpeg", 5)),
    )
    assert "error consultando versión" in DiagnosticsService._binary_version("ffmpeg", "/usr/bin/ffmpeg")


def test_diagnostics_report_is_written_without_media_content(tmp_path: Path, monkeypatch) -> None:
    app_data = tmp_path / "state"
    app_data.mkdir()
    service = DiagnosticsService()
    monkeypatch.setattr(service, "module_available", lambda _name: False)
    monkeypatch.setattr(diagnostics_service, "find_ffmpeg", lambda: None)
    monkeypatch.setattr(diagnostics_service, "find_ffprobe", lambda: None)
    target = service.save_report(tmp_path / "nested" / "diagnostics", {
        "app_version": "3.2.67", "app_data_dir": str(app_data),
        "clip_count": 3, "missing_count": 1, "export_profile": "Vertical 1080p",
    })
    assert target.name == "diagnostics.txt"
    contents = target.read_text(encoding="utf-8")
    assert "Versión: 3.2.67" in contents
    assert "Clips seleccionados: 3" in contents
    assert "no incluye el contenido" in contents


def test_clip_model_detection_checks_pyinstaller_internal_directory(monkeypatch, tmp_path: Path):
    bundle_root = tmp_path / "_internal"
    clip_dir = bundle_root / "models" / "clip-vit-base-patch32"
    clip_dir.mkdir(parents=True)
    (clip_dir / "config.json").write_text("{}", encoding="utf-8")
    (clip_dir / "model.safetensors").write_bytes(b"model")
    monkeypatch.delenv("RILUMA_CLIP_MODEL", raising=False)
    monkeypatch.setattr("sys._MEIPASS", str(bundle_root), raising=False)

    assert detect_local_clip_model(tmp_path / "application") == str(clip_dir.resolve())
