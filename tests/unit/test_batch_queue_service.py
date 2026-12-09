from __future__ import annotations

from pathlib import Path

import pytest

import batch_queue_service as batch_module
from batch_queue_service import BatchQueueRequest, BatchQueueService


def _request(root: Path, **overrides) -> BatchQueueRequest:
    audio = root / "voice.wav"
    clip = root / "clip.mp4"
    audio.write_bytes(b"audio")
    clip.write_bytes(b"video")
    values = {
        "audio_paths": (str(audio), str(audio), str(root / "ignored.txt")),
        "clip_paths": (str(clip),),
        "music_path": "",
        "closing_path": "",
        "watermark_path": "",
        "options": {"subtitles": False},
        "output_path": str(root / "output" / "final.mp4"),
        "profile_dimensions": (1080, 1920, 30),
        "encoding_quality": "Equilibrada",
        "clip_trim_ranges": {},
        "subtitle_srt_path": "",
        "montage_order": "Orden de la lista",
        "semantic_model_path": "",
    }
    values.update(overrides)
    return BatchQueueRequest(**values)


def _available(_name: str) -> bool:
    return True


def test_create_queue_normalizes_inputs_settings_and_output_collisions(tmp_path: Path, monkeypatch) -> None:
    request = _request(tmp_path)
    clip = Path(request.clip_paths[0])
    # The first output candidate must not overwrite an input source.
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / "voice_reel.mp4").write_bytes(b"existing")
    captured = {}
    monkeypatch.setattr(batch_module, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(batch_module, "find_ffprobe", lambda: "/usr/bin/ffprobe")
    monkeypatch.setattr(batch_module.production_queue, "create_queue", lambda items, shared: captured.update(items=items, shared=shared) or {"items": items, "shared": shared})
    result = BatchQueueService.create(request, _available)
    assert result.ok is True
    assert len(captured["items"]) == 1
    assert Path(captured["items"][0]["output"]).name == "voice_reel_2.mp4"
    assert captured["shared"]["clips"] == [str(clip.resolve())]
    assert captured["shared"]["settings"]["crf"] == 19
    assert captured["shared"]["settings"]["width"] == 1080


@pytest.mark.parametrize(("overrides", "title"), [
    ({"audio_paths": ()}, "Lote vacío"),
    ({"clip_paths": ()}, "Videos no disponibles"),
    ({"music_path": "/missing/music.wav", "options": {"subtitles": False, "use_music": True}}, "Música no disponible"),
    ({"closing_path": "/missing/closing.mp4"}, "Video de cierre no disponible"),
])
def test_create_queue_rejects_missing_primary_media(tmp_path: Path, monkeypatch, overrides, title: str) -> None:
    monkeypatch.setattr(batch_module, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(batch_module, "find_ffprobe", lambda: "/usr/bin/ffprobe")
    result = BatchQueueService.create(_request(tmp_path, **overrides), _available)
    assert result.ok is False
    assert result.error_title == title


def test_create_queue_validates_tools_subtitles_watermarks_and_semantic_models(tmp_path: Path, monkeypatch) -> None:
    request = _request(tmp_path)
    monkeypatch.setattr(batch_module, "find_ffmpeg", lambda: None)
    monkeypatch.setattr(batch_module, "find_ffprobe", lambda: "/usr/bin/ffprobe")
    assert BatchQueueService.create(request, _available).error_title == "FFmpeg no disponible"
    monkeypatch.setattr(batch_module, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(batch_module, "find_ffprobe", lambda: "/usr/bin/ffprobe")

    result = BatchQueueService.create(_request(tmp_path, options={"subtitles": True, "subtitle_mode": "Texto manual", "manual_subtitle_text": " "}), _available)
    assert result.error_title == "Subtítulos vacíos"
    result = BatchQueueService.create(_request(tmp_path, options={"subtitles": True, "subtitle_mode": "Archivo SRT"}), _available)
    assert result.error_title == "SRT no disponible"
    result = BatchQueueService.create(_request(tmp_path, options={"subtitles": False, "watermark_enabled": True, "watermark_mode": "Texto", "watermark_text": " "}), _available)
    assert result.error_title == "Marca de agua vacía"
    result = BatchQueueService.create(_request(tmp_path, options={"subtitles": False, "watermark_enabled": True, "watermark_mode": "Imagen"}), _available)
    assert result.error_title == "Logo no disponible"
    result = BatchQueueService.create(_request(tmp_path, montage_order="Semántico (CLIP local)", semantic_model_path=""), _available)
    assert result.error_title == "Modelo CLIP no disponible"

    model = tmp_path / "model"
    model.mkdir()
    (model / "config.json").write_text("{}", encoding="utf-8")
    result = BatchQueueService.create(_request(tmp_path, montage_order="Semántico (CLIP local)", semantic_model_path=str(model)), lambda name: name == "torch")
    assert result.error_title == "Dependencias semánticas ausentes"


def test_create_queue_handles_output_directory_failure_and_queue_persistence_error(tmp_path: Path, monkeypatch) -> None:
    request = _request(tmp_path, output_path=str(tmp_path / "out" / "final.mp4"))
    monkeypatch.setattr(batch_module, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(batch_module, "find_ffprobe", lambda: "ffprobe")
    monkeypatch.setattr(batch_module.os, "access", lambda *_args: False)
    result = BatchQueueService.create(request, _available)
    assert result.error_title == "Destino no disponible"
    monkeypatch.setattr(batch_module.os, "access", lambda *_args: True)
    monkeypatch.setattr(batch_module.production_queue, "create_queue", lambda *_args: (_ for _ in ()).throw(OSError("disk full")))
    result = BatchQueueService.create(request, _available)
    assert result.error_title == "No se pudo guardar el lote"
    assert "disk full" in result.error_message


def test_prepare_resume_validates_and_returns_execution_snapshot(tmp_path: Path, monkeypatch) -> None:
    request = _request(tmp_path)
    audio = Path(request.audio_paths[0])
    clip = Path(request.clip_paths[0])
    output = tmp_path / "output" / "reel.mp4"
    state = {
        "items": [{"audio": str(audio), "output": str(output), "status": "pending"}],
        "shared": {"clips": [str(clip)], "settings": {"subtitles": False}, "montage_order": "Manual"},
    }
    monkeypatch.setattr(batch_module, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(batch_module, "find_ffprobe", lambda: "ffprobe")
    execution, error = BatchQueueService.prepare_resume(state, _available)
    assert error is None
    assert execution is not None
    assert execution.indices == [0]
    assert execution.clips == [clip.resolve()]
    assert execution.total == 1
    assert output.parent.is_dir()


def test_prepare_resume_reports_missing_assets_and_tools(tmp_path: Path, monkeypatch) -> None:
    request = _request(tmp_path)
    audio = Path(request.audio_paths[0])
    clip = Path(request.clip_paths[0])
    base = {
        "items": [{"audio": str(audio), "output": str(tmp_path / "out" / "reel.mp4"), "status": "pending"}],
        "shared": {"clips": [str(clip)], "settings": {"subtitles": False}},
    }
    assert BatchQueueService.prepare_resume(None, _available) == (None, None)
    no_clips = {**base, "shared": {"clips": [], "settings": {}}}
    assert BatchQueueService.prepare_resume(no_clips, _available)[1][0] == "Videos no disponibles"
    no_audio = {**base, "items": [{**base["items"][0], "audio": str(tmp_path / "no.wav")}]} 
    assert BatchQueueService.prepare_resume(no_audio, _available)[1][0] == "Narración no disponible"
    monkeypatch.setattr(batch_module, "find_ffmpeg", lambda: None)
    monkeypatch.setattr(batch_module, "find_ffprobe", lambda: "ffprobe")
    assert BatchQueueService.prepare_resume(base, _available)[1][0] == "FFmpeg no disponible"


def test_prepare_resume_checks_music_srt_closing_and_watermark(tmp_path: Path, monkeypatch) -> None:
    request = _request(tmp_path)
    audio, clip = map(Path, (request.audio_paths[0], request.clip_paths[0]))
    common_item = {"audio": str(audio), "output": str(tmp_path / "out" / "reel.mp4"), "status": "pending"}
    monkeypatch.setattr(batch_module, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(batch_module, "find_ffprobe", lambda: "ffprobe")
    def state(settings, **shared):
        return {"items": [common_item], "shared": {"clips": [str(clip)], "settings": settings, **shared}}
    assert BatchQueueService.prepare_resume(state({"use_music": True}), _available)[1][0] == "Música no disponible"
    assert BatchQueueService.prepare_resume(state({"subtitles": True, "subtitle_mode": "Archivo SRT"}), _available)[1][0] == "SRT no disponible"
    assert BatchQueueService.prepare_resume(state({"subtitles": False}, closing_video="/missing/end.mp4"), _available)[1][0] == "Cierre no disponible"
    assert BatchQueueService.prepare_resume(state({"subtitles": False, "watermark_enabled": True, "watermark_mode": "Imagen"}), _available)[1][0] == "Marca de agua no disponible"


def test_prepare_resume_checks_semantic_model_and_dependencies(tmp_path: Path, monkeypatch) -> None:
    request = _request(tmp_path)
    audio, clip = map(Path, (request.audio_paths[0], request.clip_paths[0]))
    state = {"items": [{"audio": str(audio), "output": str(tmp_path / "out.mp4"), "status": "pending"}],
             "shared": {"clips": [str(clip)], "settings": {"montage_order": "Semántico (CLIP local)", "semantic_model_path": ""}}}
    monkeypatch.setattr(batch_module, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(batch_module, "find_ffprobe", lambda: "ffprobe")
    assert BatchQueueService.prepare_resume(state, _available)[1][0] == "Modelo CLIP no disponible"
    model = tmp_path / "model"
    model.mkdir()
    (model / "config.json").write_text("{}", encoding="utf-8")
    state["shared"]["settings"]["semantic_model_path"] = str(model)
    assert BatchQueueService.prepare_resume(state, lambda name: name == "torch")[1][0] == "Dependencias CLIP no disponibles"
