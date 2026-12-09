from __future__ import annotations

from pathlib import Path

import pytest

from riluma_backend.domain.models import (
    MediaMetadata, ProjectSnapshot, RenderRequest,
    TranscriptWord, TranscriptionSettings,
)


def test_media_metadata_normalizes_and_exposes_stream_capabilities() -> None:
    metadata = MediaMetadata(Path("media.mp4"), 2.5, frozenset({"audio", "video"}))
    assert metadata.path == Path("media.mp4")
    assert metadata.has_audio and metadata.has_video


@pytest.mark.parametrize("duration", [0, -1, float("inf"), float("nan")])
def test_media_metadata_rejects_invalid_duration(duration: float) -> None:
    with pytest.raises(ValueError):
        MediaMetadata(Path("bad.mp4"), duration, frozenset({"video"}))


def test_transcript_word_round_trips_legacy_mapping() -> None:
    word = TranscriptWord.from_mapping({"start": 0.1, "end": 0.4, "word": "Hola"})
    assert word.to_mapping() == {"start": 0.1, "end": 0.4, "word": "Hola"}


def test_transcript_word_rejects_empty_text_and_reversed_timestamps() -> None:
    with pytest.raises(ValueError):
        TranscriptWord(1.0, 0.5, "hola")
    with pytest.raises(ValueError):
        TranscriptWord(0.0, 0.1, " ")


def test_transcription_settings_constrain_model_and_prompt() -> None:
    settings = TranscriptionSettings(prompt="x" * 800)
    assert len(settings.prompt) == 650
    with pytest.raises(ValueError):
        TranscriptionSettings(model_size="unknown")


def test_render_request_requires_at_least_one_clip(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="al menos un clip"):
        RenderRequest(tmp_path / "voice.wav", (), tmp_path / "render.mp4")


def test_project_snapshot_produces_versioned_payload() -> None:
    snapshot = ProjectSnapshot(
        "Proyecto", {"clips": ["a.mp4"]}, {"subtitles": True},
    )
    payload = snapshot.to_payload()
    assert payload["format"] == "riluma-project"
    assert payload["schema_version"] == 1
    assert payload["project_name"] == "Proyecto"
