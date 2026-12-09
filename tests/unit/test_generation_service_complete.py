from __future__ import annotations

import logging
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import generation_service as generation


@pytest.fixture
def valid_paths(tmp_path: Path):
    audio = tmp_path / "voice.wav"
    clip = tmp_path / "clip.mp4"
    audio.write_bytes(b"audio")
    clip.write_bytes(b"video")
    return audio, clip, tmp_path / "render.mp4"


def test_media_validation_rejects_missing_audio(tmp_path: Path) -> None:
    with pytest.raises(generation.GenerationValidationError, match="narración"):
        generation._validate_media_sources(None, [], None, None, tmp_path / "out.mp4", {})


def test_media_validation_rejects_empty_clips(valid_paths) -> None:
    audio, _, output = valid_paths
    with pytest.raises(generation.GenerationValidationError, match="clip"):
        generation._validate_media_sources(audio, [], None, None, output, {})


def test_media_validation_rejects_missing_clip(valid_paths, tmp_path: Path) -> None:
    audio, _, output = valid_paths
    with pytest.raises(generation.GenerationValidationError, match="ya no existen"):
        generation._validate_media_sources(audio, [tmp_path / "absent.mp4"], None, None, output, {})


def test_media_validation_requires_music_when_enabled(valid_paths) -> None:
    audio, clip, output = valid_paths
    with pytest.raises(generation.GenerationValidationError, match="música válida"):
        generation._validate_media_sources(audio, [clip], None, None, output, {"use_music": True})


@pytest.mark.parametrize("suffix", [".txt", ".wav"])
def test_media_validation_rejects_invalid_closing_video(valid_paths, tmp_path: Path, suffix: str) -> None:
    audio, clip, output = valid_paths
    closing = tmp_path / f"closing{suffix}"
    closing.write_text("x")
    with pytest.raises(generation.GenerationValidationError, match="video de cierre"):
        generation._validate_media_sources(audio, [clip], None, closing, output, {})


def test_media_validation_requires_mp4_output(valid_paths, tmp_path: Path) -> None:
    audio, clip, _ = valid_paths
    with pytest.raises(generation.GenerationValidationError, match="extensión .mp4"):
        generation._validate_media_sources(audio, [clip], None, None, tmp_path / "out.mov", {})


def test_output_directory_rejects_file_as_parent(tmp_path: Path) -> None:
    parent_file = tmp_path / "not-a-directory"
    parent_file.write_text("x")
    with pytest.raises(generation.GenerationValidationError, match="no es un directorio"):
        generation._validate_output_directory(parent_file / "out.mp4")


def test_output_directory_rejects_unwritable_parent(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(generation.os, "access", lambda *_args: False)
    with pytest.raises(generation.GenerationValidationError, match="permiso de escritura"):
        generation._validate_output_directory(tmp_path / "out.mp4")


def test_narration_validation_rejects_missing_audio_stream(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(generation, "probe_media", lambda *_args: (5.0, {"video"}))
    with pytest.raises(generation.GenerationValidationError, match="no contiene una pista"):
        generation._validate_narration_and_disk_space(tmp_path / "voice.wav", tmp_path)


def test_narration_validation_rejects_low_disk_space(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(generation, "probe_media", lambda *_args: (30.0, {"audio"}))
    monkeypatch.setattr(generation.shutil, "disk_usage", lambda _path: SimpleNamespace(free=1))
    with pytest.raises(generation.GenerationValidationError, match="insuficiente"):
        generation._validate_narration_and_disk_space(tmp_path / "voice.wav", tmp_path)


def test_narration_validation_wraps_probe_error(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(generation, "probe_media", lambda *_args: (_ for _ in ()).throw(RuntimeError("probe failed")))
    with pytest.raises(generation.GenerationValidationError, match="probe failed"):
        generation._validate_narration_and_disk_space(tmp_path / "voice.wav", tmp_path)


def test_manual_subtitles_require_nonempty_text() -> None:
    with pytest.raises(generation.GenerationValidationError, match="texto está vacío"):
        generation._validate_subtitle_settings(
            {"subtitles": True, "subtitle_mode": "Texto manual", "manual_subtitle_text": "  "}, ""
        )


def test_srt_subtitles_require_existing_srt(tmp_path: Path) -> None:
    with pytest.raises(generation.GenerationValidationError, match="SRT válido"):
        generation._validate_subtitle_settings(
            {"subtitles": True, "subtitle_mode": "Archivo SRT"}, str(tmp_path / "missing.srt")
        )


def test_watermark_validation_accepts_disabled() -> None:
    generation._validate_watermark_settings({"watermark_enabled": False}, None)


def test_text_watermark_requires_text() -> None:
    with pytest.raises(generation.GenerationValidationError, match="texto para la marca"):
        generation._validate_watermark_settings(
            {"watermark_enabled": True, "watermark_mode": "Texto", "watermark_text": " "}, None
        )


def test_image_watermark_requires_existing_image(tmp_path: Path) -> None:
    with pytest.raises(generation.GenerationValidationError, match="imagen válida"):
        generation._validate_watermark_settings(
            {"watermark_enabled": True, "watermark_mode": "Imagen"}, tmp_path / "missing.png"
        )


def test_semantic_validation_skips_dependencies_for_other_modes() -> None:
    generation._validate_semantic_dependencies("Automático", "")


def test_semantic_validation_requires_model_config(tmp_path: Path) -> None:
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    with pytest.raises(generation.GenerationValidationError, match="carpeta local de modelo CLIP válida"):
        generation._validate_semantic_dependencies("Semántico (CLIP local)", str(model_dir))


def test_output_path_must_not_match_any_source(valid_paths) -> None:
    audio, clip, _output = valid_paths
    with pytest.raises(generation.GenerationValidationError, match="no puede coincidir"):
        generation._validate_output_is_not_a_source(audio, [clip], None, None, None, audio)


def test_validation_rejects_existing_output_without_confirmation(valid_paths, monkeypatch) -> None:
    audio, clip, output = valid_paths
    output.write_bytes(b"old")
    monkeypatch.setattr(generation, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(generation, "find_ffprobe", lambda: "/usr/bin/ffprobe")
    monkeypatch.setattr(generation, "probe_media", lambda *_args: (1.0, {"audio"}))
    monkeypatch.setattr(generation.shutil, "disk_usage", lambda _path: SimpleNamespace(free=10**12))
    with pytest.raises(generation.GenerationValidationError) as caught:
        generation.validate_generation_inputs(
            audio, [clip], None, None, output, None, {}, "", "Automático", "", False
        )
    assert caught.value.code == "overwrite"


def test_build_generation_settings_copies_nested_trims_and_scales_preview(tmp_path: Path) -> None:
    trims = {"clip.mp4": {"start": 1.0, "end": 4.0}}
    settings = generation.build_generation_settings(
        {"montage_order": "Orden de la lista", "music_volume": 0.2},
        (1920, 1080, 60), "Alta", True, "captions.srt", trims, tmp_path / "logo.png",
    )
    trims["clip.mp4"]["start"] = 99.0
    assert (settings["width"], settings["height"], settings["fps"]) == (960, 540, 30)
    assert settings["crf"] == 27
    assert settings["manual_order"] is True
    assert settings["clip_trim_ranges"]["clip.mp4"]["start"] == 1.0
    assert settings["watermark_image"].endswith("logo.png")


def test_build_generation_settings_uses_quality_for_full_render() -> None:
    settings = generation.build_generation_settings({}, (1080, 1920, 30), "Alta", False, "", {}, None)
    assert settings["crf"] == 17
    assert settings["montage_order"] == "AutoDirector (edición inteligente)"
    assert (settings["width"], settings["height"], settings["fps"]) == (1080, 1920, 30)


def test_prepare_job_returns_resolved_snapshot(valid_paths, monkeypatch) -> None:
    audio, clip, output = valid_paths
    monkeypatch.setattr(generation, "validate_generation_inputs", lambda **_kwargs: None)
    job = generation.ReelGenerationService.prepare_job(
        audio, [clip], None, None, output, None, {}, (1080, 1920, 30), "Equilibrada",
        True, "", {}, "Automático", "", False,
    )
    assert job.audio == audio.resolve()
    assert job.output == output.resolve()
    assert job.preview is True


def test_run_legacy_path_and_package_creation(tmp_path: Path, monkeypatch) -> None:
    audio, clip, output = tmp_path / "voice.wav", tmp_path / "clip.mp4", tmp_path / "out.mp4"
    job = generation.GenerationJob(audio, (clip,), None, output, {"subtitles": False}, preview=False)
    render_calls = []
    import reel_core
    monkeypatch.setattr(reel_core, "build_reel", lambda *args, **kwargs: render_calls.append((args, kwargs)))
    package_calls = []
    monkeypatch.setattr(generation.ReelGenerationService, "_create_delivery_package", staticmethod(
        lambda *_args: package_calls.append(True) or "\npackage"
    ))
    finished = []
    generation.ReelGenerationService._run(
        job, threading.Event(), lambda _msg: None, lambda *_args: None,
        lambda *args: finished.append(args), lambda *_args: None,
        logging.getLogger("generation-test"), renderer=None,
    )
    assert render_calls and package_calls == [True]
    assert finished[0][0] == "success"
    assert "package" in finished[0][1]
    assert output.parent.is_dir()


def test_run_preview_skips_delivery_package(tmp_path: Path, monkeypatch) -> None:
    class Renderer:
        def render(self, request, on_log, cancel_event=None, progress=None):
            request.output_path.write_bytes(b"video")
            return request.output_path

    job = generation.GenerationJob(
        tmp_path / "voice.wav", (tmp_path / "clip.mp4",), None, tmp_path / "out.mp4",
        {"subtitles": False}, preview=True,
    )
    monkeypatch.setattr(generation.ReelGenerationService, "_create_delivery_package", staticmethod(
        lambda *_args: pytest.fail("No debe empaquetar previews")
    ))
    finished = []
    generation.ReelGenerationService._run(
        job, threading.Event(), lambda _msg: None, lambda *_args: None,
        lambda *args: finished.append(args), lambda *_args: None,
        logging.getLogger("generation-test"), renderer=Renderer(),
    )
    assert finished[0][0] == "success"


def test_run_reports_cancellation(tmp_path: Path) -> None:
    class Renderer:
        def render(self, *_args, **_kwargs):
            raise generation.GenerationCancelled()

    job = generation.GenerationJob(tmp_path / "voice.wav", (tmp_path / "clip.mp4",), None, tmp_path / "out.mp4", {})
    finished = []
    generation.ReelGenerationService._run(
        job, threading.Event(), lambda _msg: None, lambda *_args: None,
        lambda *args: finished.append(args), lambda *_args: None,
        logging.getLogger("generation-test"), renderer=Renderer(),
    )
    assert finished[0][0] == "cancelled"


def test_run_reports_renderer_error(tmp_path: Path) -> None:
    class Renderer:
        def render(self, *_args, **_kwargs):
            raise RuntimeError("renderer failure")

    job = generation.GenerationJob(tmp_path / "voice.wav", (tmp_path / "clip.mp4",), None, tmp_path / "out.mp4", {})
    finished, logs = [], []
    generation.ReelGenerationService._run(
        job, threading.Event(), logs.append, lambda *_args: None,
        lambda *args: finished.append(args), lambda *_args: None,
        logging.getLogger("generation-test"), renderer=Renderer(),
    )
    assert finished[0] == ("error", "renderer failure")
    assert logs == ["ERROR: renderer failure"]


def test_detach_matching_sidecar_not_found(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(generation, "detach_matching_srt_sidecar", lambda *_args, **_kwargs: None)
    job = generation.GenerationJob(tmp_path / "a.wav", (), None, tmp_path / "out.mp4", {})
    assert generation.ReelGenerationService._detach_matching_sidecar(job, lambda _msg: None, lambda *_args: None) == ""


def test_detach_matching_sidecar_updates_selected_subtitle(tmp_path: Path, monkeypatch) -> None:
    old_srt = tmp_path / "out.srt"
    new_srt = tmp_path / "out.external.srt"
    monkeypatch.setattr(generation, "detach_matching_srt_sidecar", lambda *_args, **_kwargs: (str(old_srt), str(new_srt)))
    job = generation.GenerationJob(tmp_path / "a.wav", (), None, tmp_path / "out.mp4", {"subtitle_srt_path": str(old_srt)})
    renamed = []
    notice = generation.ReelGenerationService._detach_matching_sidecar(job, lambda _msg: None, lambda *args: renamed.append(args))
    assert job.settings["subtitle_srt_path"] == str(new_srt)
    assert renamed == [(str(old_srt), str(new_srt))]
    assert "Se conservó el SRT" in notice


def test_detach_matching_sidecar_handles_oserror(tmp_path: Path, monkeypatch) -> None:
    def fail(*_args, **_kwargs):
        raise OSError("permission denied")
    monkeypatch.setattr(generation, "detach_matching_srt_sidecar", fail)
    job = generation.GenerationJob(tmp_path / "a.wav", (), None, tmp_path / "out.mp4", {})
    logs = []
    notice = generation.ReelGenerationService._detach_matching_sidecar(job, logs.append, lambda *_args: None)
    assert "AVISO" in notice and "permission denied" in notice
    assert logs


def test_create_delivery_package_reports_warnings_and_errors(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(generation, "find_ffmpeg", lambda: "/ffmpeg")
    monkeypatch.setattr(generation, "find_ffprobe", lambda: "/ffprobe")
    monkeypatch.setattr(generation.delivery_pack, "create_delivery_bundle", lambda **_kwargs: {
        "directory": str(tmp_path / "deliver"), "quality_status": "review",
        "warnings": ["warning"], "errors": ["problem"],
    })
    job = generation.GenerationJob(tmp_path / "a.wav", (), None, tmp_path / "out.mp4", {})
    logs = []
    notice = generation.ReelGenerationService._create_delivery_package(job, logs.append, logging.getLogger("test"))
    assert "deliver" in notice
    assert any("REVISAR" in message for message in logs)
    assert any("ERROR CONTROL" in message for message in logs)


def test_create_delivery_package_failure_is_nonfatal(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(generation.delivery_pack, "create_delivery_bundle", lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("bundle failed")))
    job = generation.GenerationJob(tmp_path / "a.wav", (), None, tmp_path / "out.mp4", {})
    logs = []
    notice = generation.ReelGenerationService._create_delivery_package(job, logs.append, logging.getLogger("test"))
    assert notice == ""
    assert any("no se creó el paquete" in message for message in logs)


def test_narration_validation_checks_temporary_render_volume_separately(tmp_path: Path, monkeypatch) -> None:
    audio = tmp_path / "voice.wav"
    audio.write_bytes(b"audio")
    output_parent = tmp_path / "output"
    output_parent.mkdir()
    temporary_parent = tmp_path / "system-temp"
    temporary_parent.mkdir()

    monkeypatch.setattr(generation, "probe_media", lambda *_args: (30.0, {"audio"}))
    monkeypatch.setattr(generation.tempfile, "gettempdir", lambda: str(temporary_parent))

    def disk_usage(path):
        selected = Path(path).resolve()
        free = 2 * 1024**3 if selected == output_parent.resolve() else 1
        return SimpleNamespace(free=free)

    monkeypatch.setattr(generation.shutil, "disk_usage", disk_usage)

    with pytest.raises(generation.GenerationValidationError, match="temporal de renderizado"):
        generation._validate_narration_and_disk_space(audio, output_parent)


def test_narration_validation_accepts_distinct_storage_volumes_with_enough_space(
    tmp_path: Path, monkeypatch,
) -> None:
    audio = tmp_path / "voice.wav"
    audio.write_bytes(b"audio")
    output_parent = tmp_path / "output"
    output_parent.mkdir()
    temporary_parent = tmp_path / "system-temp"
    temporary_parent.mkdir()

    monkeypatch.setattr(generation, "probe_media", lambda *_args: (30.0, {"audio"}))
    monkeypatch.setattr(generation.tempfile, "gettempdir", lambda: str(temporary_parent))
    monkeypatch.setattr(
        generation.shutil, "disk_usage",
        lambda _path: SimpleNamespace(free=2 * 1024**3),
    )

    generation._validate_narration_and_disk_space(audio, output_parent)
