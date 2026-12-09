from __future__ import annotations

import logging
import threading
from pathlib import Path

import pytest

from generation_service import GenerationJob, ReelGenerationService
from transcription_service import TranscriptionService
from riluma_backend.domain.models import TranscriptWord


class FakeRenderer:
    def __init__(self) -> None:
        self.requests = []

    def render(self, request, on_log, cancel_event=None, progress=None):
        self.requests.append(request)
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        request.output_path.write_bytes(b"rendered-video")
        if progress:
            progress(100, "done")
        return request.output_path


def test_transcription_service_accepts_injected_application_port() -> None:
    class FakeTranscriber:
        def transcribe(self, audio_path, settings, on_log, cancel_event=None):
            assert settings.model_size == "large-v3-turbo"
            return (TranscriptWord(0.0, 0.5, "Hola"), TranscriptWord(0.5, 0.9, "mundo"))

    result = TranscriptionService.transcribe_to_srt(
        "voice.wav", lambda _message: None,
        {"whisper_model": "large-v3-turbo"}, transcription_port=FakeTranscriber(),
    )
    assert "Hola" in result and "mundo" in result
    assert "00:00:00,000" in result


def test_generation_service_uses_injected_rendering_port(tmp_path: Path) -> None:
    renderer = FakeRenderer()
    service = ReelGenerationService(renderer=renderer)
    job = GenerationJob(
        audio=tmp_path / "voice.wav",
        clips=(tmp_path / "clip.mp4",),
        music=None,
        output=tmp_path / "render.mp4",
        settings={"subtitles": False},
        preview=True,
    )
    completed = []
    service._run(
        job, threading.Event(), lambda _message: None, lambda *_args: None,
        lambda status, message: completed.append((status, message)),
        lambda *_args: None, logging.getLogger("riluma-test"), renderer,
    )
    assert completed[0][0] == "success"
    assert renderer.requests[0].audio_path == job.audio
    assert job.output.is_file()


def test_batch_generation_service_delegates_render_to_application_use_case(tmp_path: Path, monkeypatch) -> None:
    from batch_generation_service import BatchGenerationService

    class RecordingRenderUseCase:
        def __init__(self):
            self.calls = []

        def execute(self, request, on_log, cancel_event=None, progress=None):
            self.calls.append(request)
            request.output_path.parent.mkdir(parents=True, exist_ok=True)
            request.output_path.write_bytes(b"video")
            if progress:
                progress(100, "done")
            return request.output_path

    renderer = RecordingRenderUseCase()
    service = BatchGenerationService(renderer=renderer)
    monkeypatch.setattr(BatchGenerationService, "_create_delivery_package", staticmethod(lambda *_args: None))
    output = tmp_path / "render.mp4"
    service._render_task(
        tmp_path / "voice.wav", output, [tmp_path / "clip.mp4"], None, None,
        {"subtitles": False}, threading.Event(), lambda *_args: None,
        lambda _message: None, logging.getLogger("test"),
    )
    assert output.read_bytes() == b"video"
    assert renderer.calls[0].clips == (tmp_path / "clip.mp4",)
