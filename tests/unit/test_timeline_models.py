from __future__ import annotations

import pytest

from riluma_backend.domain.timeline_models import (
    TimelineAsset, TimelineClip, TimelineDocument, TimelineTrack,
)


def make_document() -> TimelineDocument:
    asset = TimelineAsset("asset-1", "/media/clip.mp4", "video", 12.0, 1920, 1080, 30.0)
    clip = TimelineClip("clip-1", "asset-1", "video-1", 3.0, 1.0, 6.0)
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,))
    return TimelineDocument("Demo", assets=(asset,), tracks=(track,))


def test_timeline_payload_round_trip_preserves_media_and_clip_timing():
    document = make_document()

    restored = TimelineDocument.from_payload(document.to_payload())

    assert restored == document
    assert restored.duration == 8.0
    assert restored.tracks[0].clips[0].source_start == 1.0


def test_empty_timeline_starts_with_video_and_audio_tracks():
    document = TimelineDocument.empty("Nuevo proyecto", width=1080, height=1920)

    assert document.duration == 0.0
    assert [(track.kind, track.order) for track in document.tracks] == [
        ("video", 0), ("audio", 1),
    ]


def test_document_rejects_unknown_media_reference():
    clip = TimelineClip("clip-1", "missing", "video-1", 0.0, 0.0, 2.0)
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,))

    with pytest.raises(ValueError, match="medio inexistente"):
        TimelineDocument("Demo", tracks=(track,))


def test_document_rejects_clip_outside_source_duration():
    asset = TimelineAsset("asset-1", "/media/clip.mp4", "video", 4.0)
    clip = TimelineClip("clip-1", "asset-1", "video-1", 0.0, 0.0, 5.0)
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,))

    with pytest.raises(ValueError, match="excede la duración"):
        TimelineDocument("Demo", assets=(asset,), tracks=(track,))


def test_track_rejects_clip_with_different_track_reference():
    clip = TimelineClip("clip-1", "asset-1", "other-track", 0.0, 0.0, 2.0)

    with pytest.raises(ValueError, match="pista que lo contiene"):
        TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,))


def test_document_rejects_duplicate_clip_ids_across_tracks():
    asset = TimelineAsset("asset-1", "/media/clip.mp4", "video", 10.0)
    first = TimelineClip("duplicate", "asset-1", "video-1", 0.0, 0.0, 2.0)
    second = TimelineClip("duplicate", "asset-1", "video-2", 3.0, 2.0, 4.0)
    tracks = (
        TimelineTrack("video-1", "Vídeo 1", "video", 0, (first,)),
        TimelineTrack("video-2", "Vídeo 2", "video", 1, (second,)),
    )

    with pytest.raises(ValueError, match="identificadores de clip duplicados"):
        TimelineDocument("Demo", assets=(asset,), tracks=tracks)
