from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from riluma_backend.application import timeline_preview
from riluma_backend.application.timeline_preview import (
    build_preview_document,
    build_ungraded_document,
    render_timeline_preview,
)
from riluma_backend.domain.timeline_models import (
    AudioKeyframe,
    SpeedKeyframe,
    TimelineAsset,
    TimelineClip,
    TimelineDocument,
    TimelineTrack,
    TimelineTransition,
)


def make_document(
    *,
    width: int = 1920,
    height: int = 1080,
    frame_rate: float = 30.0,
) -> TimelineDocument:
    asset = TimelineAsset(
        "asset-1", "/tmp/preview-source.mp4", "video", 12.0,
    )
    track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0,
        clips=(TimelineClip("clip-1", "asset-1", "video-1", 3.0, 1.0, 11.0),),
    )
    return TimelineDocument(
        "Preview",
        width=width,
        height=height,
        frame_rate=frame_rate,
        assets=(asset,),
        tracks=(track,),
    )


def test_ungraded_document_removes_color_adjustments_without_mutating_project():
    original = make_document()
    graded_clip = replace(
        original.tracks[0].clips[0],
        exposure_ev=1.5,
        contrast=1.25,
        saturation=1.4,
        temperature=35.0,
        tint=-20.0,
        highlights=30.0,
        shadows=-25.0,
    )
    project = replace(
        original,
        tracks=(replace(original.tracks[0], clips=(graded_clip,)),),
    )

    comparison = build_ungraded_document(project)
    comparison_clip = comparison.tracks[0].clips[0]

    assert not comparison_clip.has_color_grading
    assert (
        comparison_clip.exposure_ev,
        comparison_clip.contrast,
        comparison_clip.saturation,
        comparison_clip.temperature,
        comparison_clip.tint,
        comparison_clip.highlights,
        comparison_clip.shadows,
    ) == (0.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0)
    assert project.tracks[0].clips[0] == graded_clip
    assert project.tracks[0].clips[0].has_color_grading
    assert comparison.assets == project.assets
    assert comparison.duration == project.duration
    assert comparison.tracks[0].clips[0].timeline_start == graded_clip.timeline_start


def test_ungraded_document_returns_original_when_no_clip_has_color_grading():
    document = make_document()
    assert build_ungraded_document(document) is document


def test_preview_document_limits_resolution_and_frame_rate_without_changing_edit():
    original = make_document()

    preview = build_preview_document(original)

    assert (preview.width, preview.height) == (640, 360)
    assert preview.frame_rate == 15.0
    assert preview.duration == original.duration
    assert preview.assets == original.assets
    assert preview.tracks == original.tracks
    assert original.width == 1920
    assert original.frame_rate == 30.0


def test_preview_document_keeps_portrait_aspect_ratio_and_never_upscales():
    portrait = make_document(width=1080, height=1920, frame_rate=12.0)
    small = make_document(width=320, height=180, frame_rate=24.0)

    portrait_preview = build_preview_document(portrait)
    small_preview = build_preview_document(small)

    assert (portrait_preview.width, portrait_preview.height) == (360, 640)
    assert portrait_preview.frame_rate == 12.0
    assert (small_preview.width, small_preview.height) == (320, 180)
    assert small_preview.frame_rate == 15.0


@pytest.mark.parametrize(
    ("width", "height", "fps"),
    [(0, 360, 15), (640, 0, 15), (640, 360, 0), (640, 360, float("inf"))],
)
def test_preview_document_rejects_invalid_limits(width, height, fps):
    with pytest.raises(ValueError, match="perfil"):
        build_preview_document(make_document(), max_width=width, max_height=height, max_frame_rate=fps)


def test_preview_renderer_uses_fast_local_monitor_profile(tmp_path: Path, monkeypatch):
    document = make_document()
    output = tmp_path / "monitor.mp4"
    calls = []

    def fake_render(preview_document, destination, **kwargs):
        calls.append((preview_document, Path(destination), kwargs))
        return Path(destination)

    monkeypatch.setattr(timeline_preview, "render_timeline_document", fake_render)
    runtime = object()

    result = render_timeline_preview(document, output, runtime=runtime)

    preview_document, destination, options = calls[0]
    assert result == output
    assert destination == output
    assert preview_document.width == 640
    assert preview_document.height == 360
    assert preview_document.frame_rate == 15.0
    assert preview_document.duration == document.duration
    assert preview_document.tracks == document.tracks
    assert options["runtime"] is runtime
    assert options["video_preset"] == "ultrafast"
    assert options["video_crf"] == 30
    assert options["audio_bitrate_kbps"] == 96


def test_preview_document_scales_clip_offsets_to_the_proxy_dimensions():
    original = make_document()
    original_clip = original.tracks[0].clips[0]
    transformed_clip = TimelineClip(
        original_clip.clip_id,
        original_clip.asset_id,
        original_clip.track_id,
        original_clip.timeline_start,
        original_clip.source_start,
        original_clip.source_end,
        position_x=300,
        position_y=-150,
        scale_x=1.5,
        scale_y=0.75,
    )
    transformed_track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0, (transformed_clip,),
    )
    transformed = TimelineDocument(
        "Preview",
        width=original.width,
        height=original.height,
        frame_rate=original.frame_rate,
        assets=original.assets,
        tracks=(transformed_track,),
    )

    preview = build_preview_document(transformed)
    preview_clip = preview.tracks[0].clips[0]

    assert preview.width == 640
    assert preview_clip.position_x == pytest.approx(100.0)
    assert preview_clip.position_y == pytest.approx(-50.0)
    assert preview_clip.scale_x == 1.5
    assert preview_clip.scale_y == 0.75
    assert preview_clip.timeline_start == transformed_clip.timeline_start
    assert preview_clip.source_start == transformed_clip.source_start


def test_preview_segment_preserves_interpolated_keyframes_in_local_time(tmp_path: Path):
    from riluma_backend.domain.timeline_models import TransformKeyframe

    asset = TimelineAsset("asset", "/tmp/animated.mp4", "video", 10.0)
    clip = TimelineClip(
        "animated", "asset", "video-1", 0.0, 0.0, 8.0,
        keyframes=(
            TransformKeyframe(0.0, position_x=0.0),
            TransformKeyframe(4.0, position_x=200.0),
            TransformKeyframe(8.0, position_x=400.0),
        ),
    )
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,))
    document = TimelineDocument(
        "Animado", width=1920, height=1080,
        assets=(asset,), tracks=(track,),
    )

    preview = build_preview_document(document)
    segment = timeline_preview.build_preview_segment_document(
        preview, 2.0, 6.0, cache_directory=tmp_path / "cache",
    )
    segment_clip = next(
        item for track in segment.tracks for item in track.clips
        if item.clip_id == "animated"
    )

    assert segment_clip.timeline_start == 0.0
    assert segment_clip.keyframes[0].time_seconds == 0.0
    assert segment_clip.keyframes[0].position_x == pytest.approx(33.3333333)
    assert segment_clip.keyframes[1].time_seconds == pytest.approx(2.0)
    assert segment_clip.keyframes[1].position_x == pytest.approx(66.6666667)



def test_incremental_preview_falls_back_to_complete_render_when_transitions_exist(
    tmp_path: Path, monkeypatch,
):
    asset = TimelineAsset("video", "/tmp/transition-preview.mp4", "video", 12.0)
    outgoing = TimelineClip("clip-a", "video", "video-1", 0.0, 0.0, 4.0)
    incoming = TimelineClip("clip-b", "video", "video-1", 3.5, 4.0, 8.0)
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (outgoing, incoming))
    transition = TimelineTransition(
        "transition-1", "clip-a", "clip-b", duration_seconds=0.5,
    )
    document = TimelineDocument(
        "Transition preview",
        assets=(asset,),
        tracks=(track,),
        transitions=(transition,),
    )
    calls = []

    def fake_full_render(selected_document, destination, **kwargs):
        calls.append((selected_document, Path(destination), kwargs))
        return Path(destination)

    monkeypatch.setattr(timeline_preview, "render_timeline_preview", fake_full_render)
    runtime = object()
    output = tmp_path / "monitor.mp4"

    result = timeline_preview.render_timeline_preview_incremental(
        document, output, runtime=runtime,
    )

    assert result == output
    assert len(calls) == 1
    assert calls[0][0].transitions == (transition,)
    assert calls[0][1] == output
    assert calls[0][2]["runtime"] is runtime

def test_preview_segment_rebases_audio_keyframes_and_fades(tmp_path: Path):
    asset = TimelineAsset("asset", "/tmp/audio-preview.mp4", "video", 10.0)
    clip = TimelineClip(
        "audio-video", "asset", "video-1", 0.0, 0.0, 8.0,
        volume=0.9,
        fade_in_seconds=1.0,
        fade_out_seconds=2.0,
        audio_keyframes=(
            AudioKeyframe(0.0, 0.9),
            AudioKeyframe(2.0, 0.6, "ease_in"),
            AudioKeyframe(4.0, 0.2),
            AudioKeyframe(6.0, 0.8),
        ),
    )
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,))
    document = TimelineDocument("Audio preview", assets=(asset,), tracks=(track,))

    segment = timeline_preview.build_preview_segment_document(
        document, 2.0, 7.0, cache_directory=tmp_path / "cache",
    )
    segment_clip = segment.tracks[0].clips[0]

    assert segment_clip.timeline_start == 0.0
    assert segment_clip.duration == pytest.approx(5.0)
    assert segment_clip.volume == pytest.approx(0.6)
    assert [frame.time_seconds for frame in segment_clip.audio_keyframes] == [0.0, 2.0, 4.0]
    assert [frame.volume for frame in segment_clip.audio_keyframes] == pytest.approx([0.6, 0.2, 0.8])
    assert segment_clip.fade_in_seconds == 0.0
    assert segment_clip.fade_out_seconds == 1.0


def test_incremental_preview_falls_back_to_full_render_for_audio_envelopes(
    tmp_path: Path, monkeypatch,
):
    original = make_document()
    source_clip = original.tracks[0].clips[0]
    audio_clip = replace(
        source_clip,
        fade_in_seconds=0.5,
        fade_out_seconds=0.5,
        audio_keyframes=(
            AudioKeyframe(0.0, 1.0),
            AudioKeyframe(4.0, 0.25, "ease_in"),
        ),
    )
    document = replace(
        original,
        tracks=(replace(original.tracks[0], clips=(audio_clip,)),),
    )
    calls = []

    def fake_full_render(selected_document, destination, **kwargs):
        calls.append((selected_document, Path(destination), kwargs))
        return Path(destination)

    monkeypatch.setattr(timeline_preview, "render_timeline_preview", fake_full_render)
    output = tmp_path / "audio-monitor.mp4"
    runtime = object()

    result = timeline_preview.render_timeline_preview_incremental(
        document, output, runtime=runtime,
    )

    assert result == output
    assert len(calls) == 1
    assert calls[0][0] == document
    assert calls[0][1] == output
    assert calls[0][2]["runtime"] is runtime

def test_incremental_preview_falls_back_for_audio_processing(
    tmp_path: Path, monkeypatch,
):
    document = make_document()
    video_track = document.tracks[0]
    clip = replace(
        video_track.clips[0],
        audio_normalize=True,
        audio_noise_reduction=0.4,
    )
    processed_track = replace(video_track, clips=(clip,))
    document = replace(
        document,
        tracks=(processed_track, *document.tracks[1:]),
    )
    calls = []
    messages = []

    def fake_full_render(selected_document, destination, **kwargs):
        calls.append((selected_document, Path(destination), kwargs))
        return Path(destination)

    monkeypatch.setattr(timeline_preview, "render_timeline_preview", fake_full_render)
    output = tmp_path / "processed-preview.mp4"
    result = timeline_preview.render_timeline_preview_incremental(
        document,
        output,
        runtime=object(),
        log=messages.append,
    )

    assert result == output
    assert len(calls) == 1
    assert calls[0][0] == document
    assert "procesamiento de audio" in messages[0]


def test_incremental_preview_falls_back_for_music_ducking(
    tmp_path: Path, monkeypatch,
):
    document = make_document()
    audio_track = document.tracks[2]
    music, narration = audio_track.clips
    music_track = replace(
        audio_track,
        track_id="music-track",
        name="Música",
        order=2,
        clips=(replace(music, track_id="music-track"),),
        audio_role="music",
        ducking_enabled=True,
    )
    voice_track = replace(
        audio_track,
        track_id="voice-track",
        name="Narración",
        order=3,
        clips=(replace(narration, track_id="voice-track"),),
        audio_role="voice",
    )
    document = replace(
        document,
        tracks=(*document.tracks[:2], music_track, voice_track),
    )
    calls = []

    def fake_full_render(selected_document, destination, **kwargs):
        calls.append((selected_document, Path(destination), kwargs))
        return Path(destination)

    monkeypatch.setattr(timeline_preview, "render_timeline_preview", fake_full_render)
    output = tmp_path / "ducking-preview.mp4"
    result = timeline_preview.render_timeline_preview_incremental(
        document, output, runtime=object(),
    )

    assert result == output
    assert len(calls) == 1
    assert calls[0][0] == document



def test_preview_segment_preserves_speed_curve_boundaries(tmp_path: Path):
    asset = TimelineAsset("speed-asset", "/tmp/speed-preview.mp4", "video", 12.0)
    clip = TimelineClip(
        "speed-clip", "speed-asset", "video-1", 3.0, 1.0, 11.0,
        speed_keyframes=(
            SpeedKeyframe(0.0, 1.0),
            SpeedKeyframe(4.0, 2.0),
            SpeedKeyframe(8.0, 1.5),
            SpeedKeyframe(10.0, 1.5),
        ),
    )
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,))
    document = TimelineDocument("Speed preview", assets=(asset,), tracks=(track,))
    preview_start = clip.timeline_start + clip.timeline_time_at_source_offset(2.0)
    preview_end = clip.timeline_start + clip.timeline_time_at_source_offset(8.0)

    segment = timeline_preview.build_preview_segment_document(
        document, preview_start, preview_end,
        cache_directory=tmp_path / "speed-cache",
    )
    segment_clip = segment.tracks[0].clips[0]

    assert segment_clip.timeline_start == pytest.approx(0.0)
    assert segment_clip.source_start == pytest.approx(3.0)
    assert segment_clip.source_end == pytest.approx(9.0)
    assert [frame.time_seconds for frame in segment_clip.speed_keyframes] == pytest.approx([
        0.0, 2.0, 6.0,
    ])
    assert [frame.playback_rate for frame in segment_clip.speed_keyframes] == pytest.approx([
        1.5, 2.0, 1.5,
    ])
    assert segment_clip.duration == pytest.approx(preview_end - preview_start, abs=1e-5)
