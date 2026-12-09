from __future__ import annotations

from pathlib import Path

import pytest

import generation_service as generation


@pytest.fixture
def available_media_tools(monkeypatch):
    monkeypatch.setattr(generation, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(generation, "find_ffprobe", lambda: "/usr/bin/ffprobe")
    monkeypatch.setattr(generation, "probe_media", lambda _path, _stream=None: (10.0, {"audio"}))


def test_generation_validation_accepts_valid_minimal_job(
    tmp_path: Path, available_media_tools,
) -> None:
    narration = tmp_path / "narration.wav"
    clip = tmp_path / "clip.mp4"
    narration.write_bytes(b"audio")
    clip.write_bytes(b"video")

    generation.validate_generation_inputs(
        audio=narration,
        clips=[clip],
        music=None,
        closing=None,
        output=tmp_path / "render.mp4",
        watermark_image=None,
        options={},
        subtitle_srt_path="",
        montage_order="Automático",
        semantic_model_path="",
        overwrite_confirmed=False,
    )


def test_generation_validation_rejects_overwriting_an_input(
    tmp_path: Path, available_media_tools,
) -> None:
    narration = tmp_path / "narration.mp4"
    clip = tmp_path / "clip.mp4"
    narration.write_bytes(b"audio")
    clip.write_bytes(b"video")

    with pytest.raises(generation.GenerationValidationError, match="no puede coincidir"):
        generation.validate_generation_inputs(
            audio=narration,
            clips=[clip],
            music=None,
            closing=None,
            output=narration,
            watermark_image=None,
            options={},
            subtitle_srt_path="",
            montage_order="Automático",
            semantic_model_path="",
            overwrite_confirmed=True,
        )


def test_generation_validation_requires_ffmpeg_and_ffprobe(
    tmp_path: Path, monkeypatch,
) -> None:
    narration = tmp_path / "narration.wav"
    clip = tmp_path / "clip.mp4"
    narration.write_bytes(b"audio")
    clip.write_bytes(b"video")
    monkeypatch.setattr(generation, "find_ffmpeg", lambda: None)
    monkeypatch.setattr(generation, "find_ffprobe", lambda: None)

    with pytest.raises(generation.GenerationValidationError, match="FFmpeg y FFprobe"):
        generation.validate_generation_inputs(
            audio=narration,
            clips=[clip],
            music=None,
            closing=None,
            output=tmp_path / "render.mp4",
            watermark_image=None,
            options={},
            subtitle_srt_path="",
            montage_order="Automático",
            semantic_model_path="",
            overwrite_confirmed=False,
        )
