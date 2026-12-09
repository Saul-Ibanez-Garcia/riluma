from __future__ import annotations

import sys
import types
from pathlib import Path

from riluma_backend.domain.models import (
    RenderRequest, TranscriptWord, TranscriptionSettings,
)
from riluma_backend.infrastructure.adapters import (
    FasterWhisperAdapter, FfmpegMediaProbeAdapter,
    LegacyRenderAdapter, LocalClipSemanticAdapter,
)
from riluma_backend.infrastructure.resource_gate import ResourceGate


def install_fake_module(monkeypatch, name: str, **attributes):
    module = types.ModuleType(name)
    for key, value in attributes.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, name, module)
    return module


def test_ffmpeg_adapter_maps_probe_result_to_domain_metadata(monkeypatch, tmp_path: Path) -> None:
    called = []

    def probe_media(path, preferred_stream=None):
        called.append((path, preferred_stream))
        return 2.75, {"audio", "video"}

    install_fake_module(monkeypatch, "media_runtime", probe_media=probe_media)
    result = FfmpegMediaProbeAdapter(ResourceGate({"probe": 1})).probe(tmp_path / "clip.mp4", "video")
    assert result.duration_seconds == 2.75
    assert result.has_audio and result.has_video
    assert called == [(tmp_path / "clip.mp4", "video")]


def test_whisper_adapter_converts_legacy_word_mappings(monkeypatch, tmp_path: Path) -> None:
    received = {}

    def transcribe_words(path, log, cancel_event=None, **kwargs):
        received.update(path=path, kwargs=kwargs)
        return [{"start": 0.2, "end": 0.6, "word": "Riluma"}]

    install_fake_module(monkeypatch, "transcription", transcribe_words=transcribe_words)
    result = FasterWhisperAdapter(ResourceGate({"whisper": 1})).transcribe(
        tmp_path / "voice.wav", TranscriptionSettings(model_size="large-v3-turbo"),
        lambda _message: None,
    )
    assert result == (TranscriptWord(0.2, 0.6, "Riluma"),)
    assert received["kwargs"]["model_size"] == "large-v3-turbo"


def test_clip_adapter_preserves_segments_return_and_source_mutation(monkeypatch, tmp_path: Path) -> None:
    calls = []
    segment_result = [{"text": "prueba"}]

    def score_sources(sources, words, target, context, model, log, cancel):
        calls.append((target, context, Path(model)))
        sources[0]["selection_score"] = 0.9
        return segment_result

    install_fake_module(monkeypatch, "semantic_montage", score_sources=score_sources)
    sources = [{"path": tmp_path / "clip.mp4"}]
    result = LocalClipSemanticAdapter(ResourceGate({"clip": 1})).score_sources(
        sources, [], 3.0, "contexto", tmp_path / "clip-model", lambda _message: None,
    )
    assert result is segment_result
    assert sources[0]["selection_score"] == 0.9
    assert calls == [(3.0, "contexto", tmp_path / "clip-model")]


def test_render_adapter_translates_request_to_legacy_facade(monkeypatch, tmp_path: Path) -> None:
    calls = []

    def build_reel(*args, **kwargs):
        calls.append((args, kwargs))

    install_fake_module(monkeypatch, "reel_core", build_reel=build_reel)
    request = RenderRequest(
        tmp_path / "voice.wav", (tmp_path / "clip.mp4",), tmp_path / "render.mp4",
        settings={"width": 720},
    )
    result = LegacyRenderAdapter(ResourceGate({"render": 1})).render(request, lambda _message: None)
    assert result == request.output_path
    assert calls[0][0][0] == str(tmp_path / "voice.wav")
    assert calls[0][0][1] == [str(tmp_path / "clip.mp4")]
    assert calls[0][0][4] == {"width": 720}
