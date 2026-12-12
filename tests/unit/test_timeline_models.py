from __future__ import annotations

import math
from dataclasses import replace

import pytest

from riluma_backend.domain.timeline_models import (
    AudioKeyframe, EffectKeyframe, SpeedKeyframe, TimelineAsset, TimelineClip, TimelineDocument,
    TimelineMarker, TimelineTrack, TimelineTransition, TimelineEffect,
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



def test_audio_media_can_be_placed_on_audio_track_but_not_video_track():
    audio_asset = TimelineAsset("audio-1", "/media/music.wav", "audio", 30.0)
    audio_clip = TimelineClip("clip-1", "audio-1", "audio-track", 0.0, 0.0, 10.0)
    audio_track = TimelineTrack("audio-track", "Audio", "audio", 0, (audio_clip,))
    assert TimelineDocument("Demo", assets=(audio_asset,), tracks=(audio_track,))

    video_clip = TimelineClip("clip-2", "audio-1", "video-track", 0.0, 0.0, 10.0)
    video_track = TimelineTrack("video-track", "Vídeo", "video", 0, (video_clip,))
    with pytest.raises(ValueError, match="no es compatible"):
        TimelineDocument("Demo", assets=(audio_asset,), tracks=(video_track,))


def test_clip_transform_fields_round_trip_and_default_for_legacy_projects():
    document = make_document()
    clip = document.tracks[0].clips[0]
    transformed = TimelineClip(
        clip.clip_id, clip.asset_id, clip.track_id,
        clip.timeline_start, clip.source_start, clip.source_end,
        position_x=125.5, position_y=-48.0,
        scale_x=1.25, scale_y=0.8,
        rotation_degrees=17.5, opacity=0.65,
    )
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (transformed,))
    project = TimelineDocument("Demo", assets=document.assets, tracks=(track,))

    restored = TimelineDocument.from_payload(project.to_payload())
    legacy_payload = project.to_payload()
    legacy_clip = legacy_payload["tracks"][0]["clips"][0]
    for key in (
        "position_x", "position_y", "scale_x", "scale_y",
        "rotation_degrees", "opacity", "keyframes",
    ):
        legacy_clip.pop(key)

    legacy_restored = TimelineDocument.from_payload(legacy_payload)
    restored_clip = restored.tracks[0].clips[0]
    legacy_clip_restored = legacy_restored.tracks[0].clips[0]

    assert restored_clip.position_x == 125.5
    assert restored_clip.position_y == -48.0
    assert restored_clip.scale_x == 1.25
    assert restored_clip.scale_y == 0.8
    assert restored_clip.rotation_degrees == 17.5
    assert restored_clip.opacity == 0.65
    assert (
        legacy_clip_restored.position_x,
        legacy_clip_restored.position_y,
        legacy_clip_restored.scale_x,
        legacy_clip_restored.scale_y,
        legacy_clip_restored.rotation_degrees,
        legacy_clip_restored.opacity,
    ) == (0.0, 0.0, 1.0, 1.0, 0.0, 1.0)


def test_clip_transform_rejects_values_outside_supported_ranges():
    asset = TimelineAsset("asset", "/media/clip.mp4", "video", 10.0)
    invalid_transforms = (
        {"scale_x": 0},
        {"scale_y": 11},
        {"position_x": 20001},
        {"rotation_degrees": 3601},
        {"opacity": 1.1},
        {"opacity": -0.1},
    )
    for values in invalid_transforms:
        with pytest.raises(ValueError):
            TimelineClip(
                "clip", "asset", "video-1", 0.0, 0.0, 5.0,
                **values,
            )

def test_transform_keyframes_round_trip_and_interpolate_linearly():
    from riluma_backend.domain.timeline_models import TransformKeyframe

    asset = TimelineAsset("asset", "/media/clip.mp4", "video", 10.0)
    frames = (
        TransformKeyframe(
            0.0, position_x=0, position_y=0,
            scale_x=1, scale_y=1, rotation_degrees=0, opacity=1,
        ),
        TransformKeyframe(
            4.0, position_x=200, position_y=-80,
            scale_x=2, scale_y=0.5, rotation_degrees=90, opacity=0.2,
            interpolation="ease_out",
        ),
    )
    clip = TimelineClip(
        "clip", "asset", "video-1", 1.0, 0.0, 8.0,
        keyframes=frames,
    )
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,))
    document = TimelineDocument("Animado", assets=(asset,), tracks=(track,))

    restored = TimelineDocument.from_payload(document.to_payload())
    evaluated = restored.tracks[0].clips[0].transform_at(2.0)

    assert restored.tracks[0].clips[0].keyframes == frames
    assert (
        evaluated.position_x, evaluated.position_y,
        evaluated.scale_x, evaluated.scale_y,
        evaluated.rotation_degrees, evaluated.opacity,
    ) == (100.0, -40.0, 1.5, 0.75, 45.0, 0.6)


@pytest.mark.parametrize(
    ("interpolation", "expected"),
    [
        ("linear", 25.0),
        ("ease_in", 6.25),
        ("ease_out", 43.75),
        ("ease_in_out", 12.5),
    ],
)
def test_transform_keyframes_support_easing_curves(interpolation, expected):
    from riluma_backend.domain.timeline_models import TransformKeyframe

    clip = TimelineClip(
        "clip", "asset-1", "video-1", 0.0, 0.0, 4.0,
        keyframes=(
            TransformKeyframe(0.0, position_x=0.0, interpolation=interpolation),
            TransformKeyframe(4.0, position_x=100.0),
        ),
    )

    assert clip.transform_at(1.0).position_x == pytest.approx(expected)


def test_transform_keyframe_rejects_unknown_interpolation_curve():
    from riluma_backend.domain.timeline_models import TransformKeyframe

    with pytest.raises(ValueError, match="curva"):
        TransformKeyframe(0.0, interpolation="bounce")


def test_transform_at_keeps_the_active_curve_metadata():
    from riluma_backend.domain.timeline_models import TransformKeyframe

    clip = TimelineClip(
        "clip", "asset-1", "video-1", 0.0, 0.0, 4.0,
        keyframes=(
            TransformKeyframe(0.0, interpolation="ease_in"),
            TransformKeyframe(2.0, interpolation="ease_out"),
            TransformKeyframe(4.0),
        ),
    )

    assert clip.transform_at(1.0).interpolation == "ease_in"
    assert clip.transform_at(2.0).interpolation == "ease_out"


def test_transform_keyframes_hold_base_before_first_and_last_after_end():
    from riluma_backend.domain.timeline_models import TransformKeyframe

    clip = TimelineClip(
        "clip", "asset-1", "video-1", 0.0, 0.0, 8.0,
        position_x=15,
        keyframes=(
            TransformKeyframe(2.0, position_x=100),
            TransformKeyframe(4.0, position_x=200),
        ),
    )

    assert clip.transform_at(1.0).position_x == 15.0
    assert clip.transform_at(3.0).position_x == 150.0
    assert clip.transform_at(7.0).position_x == 200.0


def test_clip_rejects_duplicate_or_out_of_range_keyframes():
    from riluma_backend.domain.timeline_models import TransformKeyframe

    with pytest.raises(ValueError, match="mismo instante"):
        TimelineClip(
            "clip", "asset-1", "video-1", 0.0, 0.0, 4.0,
            keyframes=(TransformKeyframe(1.0), TransformKeyframe(1.0)),
        )
    with pytest.raises(ValueError, match="supera la duración"):
        TimelineClip(
            "clip", "asset-1", "video-1", 0.0, 0.0, 4.0,
            keyframes=(TransformKeyframe(5.0),),
        )


def test_timeline_markers_round_trip_and_legacy_payload_defaults_to_none():
    document = make_document()
    marker = TimelineMarker("intro", 2.5, "Entrada")

    updated = TimelineDocument(
        document.name,
        width=document.width,
        height=document.height,
        frame_rate=document.frame_rate,
        assets=document.assets,
        tracks=document.tracks,
        markers=(marker,),
    )
    restored = TimelineDocument.from_payload(updated.to_payload())

    assert restored.markers == (marker,)
    legacy = document.to_payload()
    legacy.pop("markers")
    assert TimelineDocument.from_payload(legacy).markers == ()


def test_timeline_document_rejects_duplicate_marker_ids_and_invalid_marker_values():
    document = make_document()
    marker = TimelineMarker("same", 1.0, "Uno")

    with pytest.raises(ValueError, match="marcadores duplicados"):
        TimelineDocument(
            document.name,
            assets=document.assets,
            tracks=document.tracks,
            markers=(marker, TimelineMarker("same", 2.0, "Dos")),
        )

    with pytest.raises(ValueError, match="tiempo del marcador"):
        TimelineMarker("negative", -1.0)

    with pytest.raises(ValueError, match="80 caracteres"):
        TimelineMarker("long", 1.0, "x" * 81)



def test_text_asset_style_round_trips_inside_a_subtitle_track():
    asset = TimelineAsset(
        "text-1", "", "text", 3.5,
        text_content="Una línea\nOtra línea",
        font_family="DejaVu Sans",
        font_size=52,
        font_color="#fefefe",
        outline_color="#121212",
        outline_width=2.5,
        background_color="#000000",
        alignment="center",
    )
    clip = TimelineClip("subtitle-1", "text-1", "subtitle-1", 1.0, 0.0, 3.5)
    track = TimelineTrack("subtitle-1", "Subtítulos", "subtitle", 0, (clip,))
    document = TimelineDocument("Texto", assets=(asset,), tracks=(track,))

    restored = TimelineDocument.from_payload(document.to_payload())

    assert restored == document
    assert restored.assets[0].text_content == "Una línea\nOtra línea"
    assert restored.assets[0].font_size == 52
    assert restored.assets[0].background_color == "#000000"


def test_text_asset_requires_content_when_it_has_no_source_path():
    with pytest.raises(ValueError, match="ruta del medio"):
        TimelineAsset("empty-text", "", "text", 2.0)
    with pytest.raises(ValueError, match="tamaño de texto"):
        TimelineAsset("bad-size", "", "text", 2.0, text_content="Hola", font_size=400)



def test_crossfade_transition_round_trips_in_the_timeline_document():
    asset = TimelineAsset("video", "/media/video.mp4", "video", 12.0)
    outgoing = TimelineClip("clip-a", "video", "video-1", 0.0, 0.0, 4.0)
    incoming = TimelineClip("clip-b", "video", "video-1", 3.5, 4.0, 8.0)
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (outgoing, incoming))
    transition = TimelineTransition("transition-1", "clip-a", "clip-b", "crossfade", 0.5)
    document = TimelineDocument(
        "Crossfade", assets=(asset,), tracks=(track,), transitions=(transition,),
    )

    restored = TimelineDocument.from_payload(document.to_payload())

    assert restored == document
    assert restored.transitions[0].duration_seconds == pytest.approx(0.5)
    assert restored.transitions[0].to_clip_id == "clip-b"


def test_timeline_document_rejects_transition_with_wrong_overlap_or_missing_clip():
    asset = TimelineAsset("video", "/media/video.mp4", "video", 12.0)
    outgoing = TimelineClip("clip-a", "video", "video-1", 0.0, 0.0, 4.0)
    incoming = TimelineClip("clip-b", "video", "video-1", 3.5, 4.0, 8.0)
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (outgoing, incoming))

    with pytest.raises(ValueError, match="coincidir con el solapamiento"):
        TimelineDocument(
            "Bad overlap", assets=(asset,), tracks=(track,),
            transitions=(TimelineTransition("t1", "clip-a", "clip-b", duration_seconds=0.75),),
        )

    with pytest.raises(ValueError, match="clip inexistente"):
        TimelineDocument(
            "Missing clip", assets=(asset,), tracks=(track,),
            transitions=(TimelineTransition("t2", "clip-a", "missing"),),
        )

def test_clip_and_track_audio_settings_round_trip_and_legacy_defaults():
    from riluma_backend.domain.timeline_models import AudioKeyframe

    document = make_document()
    original = document.tracks[0].clips[0]
    clip = TimelineClip(
        original.clip_id, original.asset_id, original.track_id,
        original.timeline_start, original.source_start, original.source_end,
        volume=0.75,
        fade_in_seconds=0.5,
        fade_out_seconds=1.0,
        audio_keyframes=(
            AudioKeyframe(1.0, 0.25, "ease_in"),
            AudioKeyframe(3.0, 0.8, "ease_out"),
        ),
    )
    track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0, (clip,), volume=0.6,
    )
    project = TimelineDocument("Audio", assets=document.assets, tracks=(track,))
    restored = TimelineDocument.from_payload(project.to_payload())
    restored_clip = restored.tracks[0].clips[0]

    assert restored == project
    assert restored_clip.volume == pytest.approx(0.75)
    assert restored_clip.fade_in_seconds == pytest.approx(0.5)
    assert restored_clip.fade_out_seconds == pytest.approx(1.0)
    assert restored_clip.audio_keyframes == clip.audio_keyframes
    assert restored.tracks[0].volume == pytest.approx(0.6)

    legacy = project.to_payload()
    legacy_clip = legacy["tracks"][0]["clips"][0]
    for key in ("volume", "fade_in_seconds", "fade_out_seconds", "audio_keyframes"):
        legacy_clip.pop(key)
    legacy["tracks"][0].pop("volume")
    legacy_restored = TimelineDocument.from_payload(legacy)
    legacy_clip_restored = legacy_restored.tracks[0].clips[0]
    assert legacy_clip_restored.volume == 1.0
    assert legacy_clip_restored.fade_in_seconds == 0.0
    assert legacy_clip_restored.fade_out_seconds == 0.0
    assert legacy_clip_restored.audio_keyframes == ()
    assert legacy_restored.tracks[0].volume == 1.0


def test_audio_keyframes_interpolate_and_apply_fade_envelope():
    from riluma_backend.domain.timeline_models import AudioKeyframe

    clip = TimelineClip(
        "audio", "asset-1", "audio-1", 0.0, 0.0, 4.0,
        volume=1.0,
        fade_in_seconds=1.0,
        fade_out_seconds=1.0,
        audio_keyframes=(
            AudioKeyframe(1.0, 0.5, "linear"),
            AudioKeyframe(3.0, 0.0),
        ),
    )

    assert clip.audio_volume_at(0.0) == pytest.approx(1.0)
    assert clip.audio_volume_at(2.0) == pytest.approx(0.25)
    assert clip.audio_gain_at(0.0) == pytest.approx(0.0)
    assert clip.audio_gain_at(1.0) == pytest.approx(0.5)
    assert clip.audio_gain_at(3.5) == pytest.approx(0.0)
    assert clip.audio_gain_at(2.0, track_volume=0.5) == pytest.approx(0.125)
    assert clip.audio_gain_at(2.0, muted=True) == 0.0


def test_audio_model_rejects_invalid_levels_fades_and_keyframes():
    from riluma_backend.domain.timeline_models import AudioKeyframe

    with pytest.raises(ValueError, match="volumen"):
        TimelineClip("clip", "asset", "audio-1", 0, 0, 3, volume=1.1)
    with pytest.raises(ValueError, match="fundidos"):
        TimelineClip(
            "clip", "asset", "audio-1", 0, 0, 3,
            fade_in_seconds=2.0, fade_out_seconds=2.0,
        )
    with pytest.raises(ValueError, match="supera la duración"):
        TimelineClip(
            "clip", "asset", "audio-1", 0, 0, 3,
            audio_keyframes=(AudioKeyframe(4.0, 0.5),),
        )
    with pytest.raises(ValueError, match="volumen"):
        TimelineTrack("audio-1", "Audio", "audio", 0, volume=1.2)

def test_audio_processing_and_track_roles_round_trip_with_legacy_defaults():
    document = make_document()
    original_track = document.tracks[0]
    original_clip = original_track.clips[0]
    processed_clip = TimelineClip(
        original_clip.clip_id,
        original_clip.asset_id,
        original_clip.track_id,
        original_clip.timeline_start,
        original_clip.source_start,
        original_clip.source_end,
        volume=0.7,
        audio_normalize=True,
        audio_target_lufs=-14.5,
        audio_noise_reduction=0.45,
        voice_denoise_model_path="/models/voice.rnnn",
        audio_keyframes=(AudioKeyframe(0.5, 0.4),),
    )
    processed_track = TimelineTrack(
        original_track.track_id,
        original_track.name,
        original_track.kind,
        original_track.order,
        (processed_clip,),
        audio_role="music",
        ducking_enabled=True,
        ducking_threshold=0.03,
        ducking_ratio=6.0,
        ducking_attenuation_db=14.0,
        ducking_attack_ms=30,
        ducking_release_ms=520,
    )
    project = TimelineDocument(
        document.name, assets=document.assets, tracks=(processed_track,),
    )

    restored = TimelineDocument.from_payload(project.to_payload())
    assert restored == project
    assert restored.tracks[0].audio_role == "music"
    assert restored.tracks[0].ducking_enabled is True
    assert restored.tracks[0].ducking_attenuation_db == pytest.approx(14.0)
    assert restored.tracks[0].clips[0].audio_normalize is True
    assert restored.tracks[0].clips[0].audio_target_lufs == pytest.approx(-14.5)
    assert restored.tracks[0].clips[0].audio_noise_reduction == pytest.approx(0.45)
    assert restored.tracks[0].clips[0].voice_denoise_model_path == "/models/voice.rnnn"

    legacy_payload = project.to_payload()
    old_track = legacy_payload["tracks"][0]
    old_clip = old_track["clips"][0]
    for key in (
        "audio_normalize", "audio_target_lufs",
        "audio_noise_reduction", "voice_denoise_model_path",
    ):
        old_clip.pop(key)
    for key in (
        "audio_role", "ducking_enabled", "ducking_threshold", "ducking_ratio",
        "ducking_attenuation_db", "ducking_attack_ms", "ducking_release_ms",
    ):
        old_track.pop(key)
    legacy = TimelineDocument.from_payload(legacy_payload)
    assert legacy.tracks[0].audio_role == "standard"
    assert legacy.tracks[0].ducking_enabled is False
    assert legacy.tracks[0].clips[0].audio_normalize is False
    assert legacy.tracks[0].clips[0].audio_noise_reduction == 0.0
    assert legacy.tracks[0].clips[0].voice_denoise_model_path == ""


def test_audio_processing_and_routing_models_reject_invalid_values():
    document = make_document()
    clip = document.tracks[0].clips[0]
    with pytest.raises(ValueError, match="LUFS"):
        TimelineClip(
            clip.clip_id, clip.asset_id, clip.track_id,
            clip.timeline_start, clip.source_start, clip.source_end,
            audio_target_lufs=-30.0,
        )
    with pytest.raises(ValueError, match="reducción de ruido"):
        TimelineClip(
            clip.clip_id, clip.asset_id, clip.track_id,
            clip.timeline_start, clip.source_start, clip.source_end,
            audio_noise_reduction=1.5,
        )
    with pytest.raises(ValueError, match="rol de audio"):
        TimelineTrack("music", "Música", "audio", 1, audio_role="background")
    with pytest.raises(ValueError, match="atenuación"):
        TimelineTrack(
            "music", "Música", "audio", 1,
            ducking_attenuation_db=40.0,
        )



def test_speed_curve_integrates_source_time_and_round_trips_in_project_payload():
    clip = TimelineClip(
        "speed-clip", "asset-1", "video-1", 0.0, 0.0, 10.0,
        speed_keyframes=(
            SpeedKeyframe(0.0, 1.0),
            SpeedKeyframe(10.0, 2.0),
        ),
    )
    document = TimelineDocument(
        "Curva", assets=(
            TimelineAsset("asset-1", "/media/clip.mp4", "video", 12.0),
        ),
        tracks=(
            TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,)),
        ),
    )

    assert clip.duration == pytest.approx(10.0 * math.log(2.0), rel=1e-6)
    midpoint_time = clip.timeline_time_at_source_offset(5.0)
    assert midpoint_time == pytest.approx(10.0 * math.log(1.5), rel=1e-6)
    assert clip.source_offset_at_timeline_time(midpoint_time) == pytest.approx(5.0, abs=1e-6)
    assert clip.source_position_at_elapsed(midpoint_time) == pytest.approx(5.0, abs=1e-6)
    assert clip.speed_rate_at_elapsed(midpoint_time) == pytest.approx(1.5, abs=1e-6)
    assert len(clip.speed_profile_sections(samples_per_curve=4)) == 4

    restored = TimelineDocument.from_payload(document.to_payload())
    assert restored == document
    assert restored.tracks[0].clips[0].speed_keyframes == clip.speed_keyframes


def test_legacy_clip_payload_defaults_to_constant_speed():
    legacy = TimelineClip.from_mapping({
        "clip_id": "legacy",
        "asset_id": "asset-1",
        "track_id": "video-1",
        "timeline_start": 0.0,
        "source_start": 0.0,
        "source_end": 8.0,
    })

    assert legacy.speed_keyframes == ()
    assert legacy.duration == pytest.approx(8.0)
    assert legacy.source_position_at_elapsed(3.0) == pytest.approx(3.0)


def test_speed_curve_rejects_duplicate_points_and_points_outside_source_range():
    with pytest.raises(ValueError, match="mismo instante"):
        TimelineClip(
            "duplicate-speed", "asset-1", "video-1", 0.0, 0.0, 8.0,
            speed_keyframes=(
                SpeedKeyframe(2.0, 1.0),
                SpeedKeyframe(2.0, 2.0),
            ),
        )
    with pytest.raises(ValueError, match="supera la duración de fuente"):
        TimelineClip(
            "outside-speed", "asset-1", "video-1", 0.0, 0.0, 8.0,
            speed_keyframes=(SpeedKeyframe(9.0, 2.0),),
        )



def test_color_grading_round_trips_and_legacy_projects_default_to_neutral():
    document = make_document()
    clip = replace(
        document.tracks[0].clips[0],
        exposure_ev=1.25,
        contrast=1.35,
        saturation=0.8,
        temperature=42.0,
        tint=-18.0,
        highlights=25.0,
        shadows=-30.0,
    )
    track = replace(document.tracks[0], clips=(clip,))
    project = replace(document, tracks=(track,))
    restored = TimelineDocument.from_payload(project.to_payload())
    restored_clip = restored.tracks[0].clips[0]
    assert restored_clip.has_color_grading
    assert (
        restored_clip.exposure_ev, restored_clip.contrast,
        restored_clip.saturation, restored_clip.temperature,
        restored_clip.tint, restored_clip.highlights, restored_clip.shadows,
    ) == pytest.approx((1.25, 1.35, 0.8, 42.0, -18.0, 25.0, -30.0))

    legacy_payload = project.to_payload()
    raw_clip = legacy_payload["tracks"][0]["clips"][0]
    for key in (
        "exposure_ev", "contrast", "saturation", "temperature",
        "tint", "highlights", "shadows",
    ):
        raw_clip.pop(key)
    legacy_clip = TimelineDocument.from_payload(legacy_payload).tracks[0].clips[0]
    assert not legacy_clip.has_color_grading
    assert (
        legacy_clip.exposure_ev, legacy_clip.contrast, legacy_clip.saturation,
        legacy_clip.temperature, legacy_clip.tint,
        legacy_clip.highlights, legacy_clip.shadows,
    ) == (0.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0)


@pytest.mark.parametrize(
    "values",
    [
        {"exposure_ev": 3.1},
        {"exposure_ev": -3.1},
        {"contrast": 2.1},
        {"contrast": -0.1},
        {"saturation": 2.1},
        {"saturation": -0.1},
        {"temperature": 101.0},
        {"tint": -101.0},
        {"highlights": 101.0},
        {"shadows": -101.0},
    ],
)
def test_color_grading_rejects_values_outside_supported_ranges(values):
    clip = make_document().tracks[0].clips[0]
    with pytest.raises(ValueError):
        replace(clip, **values)


def test_effect_stack_round_trips_and_legacy_clips_default_to_empty():
    document = make_document()
    clip = replace(
        document.tracks[0].clips[0],
        effects=(
            TimelineEffect("blur-1", "gaussian_blur", {"sigma": 3.5}),
            TimelineEffect("mono-1", "grayscale", {"amount": 0.65}),
            TimelineEffect("off-1", "invert", enabled=False),
        ),
    )
    updated = replace(document, tracks=(replace(document.tracks[0], clips=(clip,)),))
    restored = TimelineDocument.from_payload(updated.to_payload())
    restored_clip = restored.tracks[0].clips[0]
    assert restored_clip.effects == clip.effects
    assert restored_clip.effects[0].parameter_values == {"sigma": 3.5}
    assert restored_clip.effects[2].enabled is False

    legacy_payload = updated.to_payload()
    legacy_payload["tracks"][0]["clips"][0].pop("effects")
    assert TimelineDocument.from_payload(legacy_payload).tracks[0].clips[0].effects == ()


def test_timeline_effect_parameters_are_defaulted_and_validated():
    assert TimelineEffect("effect-1", "gaussian_blur").parameter_values == {"sigma": 5.0}
    assert TimelineEffect("effect-2", "invert").parameter_values == {}
    with pytest.raises(ValueError, match="Tipo de efecto"):
        TimelineEffect("bad-kind", "not-a-filter")
    with pytest.raises(ValueError, match="Parámetro no admitido"):
        TimelineEffect("bad-param", "grayscale", {"radius": 2.0})
    with pytest.raises(ValueError, match="entre 0 y 1"):
        TimelineEffect("bad-range", "grayscale", {"amount": 1.5})
    with pytest.raises(ValueError, match="no es válido"):
        TimelineEffect("bad-number", "gaussian_blur", {"sigma": float("nan")})


def test_clip_rejects_duplicate_effect_ids_and_document_rejects_audio_effects():
    document = make_document()
    clip = document.tracks[0].clips[0]
    effect = TimelineEffect("same-id", "invert")
    with pytest.raises(ValueError, match="identificadores de efecto duplicados"):
        replace(clip, effects=(effect, effect))

    audio_asset = TimelineAsset("audio-effect", "/media/audio.wav", "audio", 12.0)
    audio_clip = TimelineClip(
        "audio-clip", "audio-effect", "audio-1", 0.0, 0.0, 4.0,
        effects=(TimelineEffect("effect", "invert"),),
    )
    with pytest.raises(ValueError, match="solo se admiten"):
        replace(
            document,
            assets=(*document.assets, audio_asset),
            tracks=(*document.tracks, TimelineTrack(
                "audio-1", "Audio", "audio", 5, (audio_clip,),
            )),
        )



def test_glow_and_geometric_masks_round_trip_in_the_clip_effect_stack():
    document = make_document()
    clip = document.tracks[0].clips[0]
    composite_clip = replace(
        clip,
        effects=(
            TimelineEffect("glow", "glow", {"amount": 0.72, "radius": 16.0, "threshold": 0.58}),
            TimelineEffect("ellipse", "ellipse_mask", {
                "center_x": 0.48, "center_y": 0.52, "width": 0.86, "height": 0.78,
                "feather": 0.12, "invert": 0.0,
            }),
            TimelineEffect("rect", "rectangle_mask", {
                "center_x": 0.5, "center_y": 0.5, "width": 0.9, "height": 0.88,
                "feather": 0.05, "invert": 1.0,
            }),
        ),
    )
    document = replace(document, tracks=(replace(document.tracks[0], clips=(composite_clip,)),))
    restored = TimelineDocument.from_payload(document.to_payload())
    assert restored == document
    assert [effect.kind for effect in restored.tracks[0].clips[0].effects] == [
        "glow", "ellipse_mask", "rectangle_mask",
    ]


@pytest.mark.parametrize(
    ("kind", "parameters"),
    [
        ("glow", {"amount": 1.2}),
        ("glow", {"radius": 0.1}),
        ("ellipse_mask", {"width": 0.01}),
        ("rectangle_mask", {"height": 1.2}),
        ("ellipse_mask", {"feather": 0.75}),
        ("rectangle_mask", {"invert": 2.0}),
    ],
)
def test_glow_and_mask_effects_reject_out_of_range_parameters(kind, parameters):
    with pytest.raises(ValueError):
        TimelineEffect("invalid-composite", kind, parameters)


def test_effect_keyframes_round_trip_and_interpolate_mask_parameters():
    document = make_document()
    clip = document.tracks[0].clips[0]
    effect = TimelineEffect(
        "animated-ellipse",
        "ellipse_mask",
        {"center_x": 0.5, "width": 0.8},
        keyframes=(
            EffectKeyframe(1.0, {"center_x": 0.2, "width": 0.4}, "ease_in"),
            EffectKeyframe(3.0, {"center_x": 0.8, "width": 1.0}, "linear"),
        ),
    )
    updated = replace(clip, effects=(effect,))
    document = replace(document, tracks=(replace(document.tracks[0], clips=(updated,)),))
    restored = TimelineDocument.from_payload(document.to_payload())
    restored_effect = restored.tracks[0].clips[0].effects[0]

    assert restored_effect == effect
    assert restored_effect.parameter_at("center_x", 0.5) == pytest.approx(0.5)
    assert restored_effect.parameter_at("center_x", 2.0) == pytest.approx(0.35)
    assert restored_effect.parameter_at("width", 2.0) == pytest.approx(0.55)
    assert restored_effect.parameter_at("center_x", 4.0) == pytest.approx(0.8)


def test_effect_keyframes_validate_kind_ranges_curve_and_clip_duration():
    clip = make_document().tracks[0].clips[0]
    with pytest.raises(ValueError, match="curva"):
        EffectKeyframe(1.0, {"center_x": 0.5}, "bounce")
    with pytest.raises(ValueError, match="entre"):
        EffectKeyframe(1.0, {"width": 1.5})
    with pytest.raises(ValueError, match="máscaras geométricas"):
        TimelineEffect(
            "wrong-kind", "glow",
            keyframes=(EffectKeyframe(1.0, {"center_x": 0.5}),),
        )
    with pytest.raises(ValueError, match="modo de mezcla"):
        TimelineEffect("bad-blend", "glow", blend_mode="unknown")
    with pytest.raises(ValueError, match="supera la duración"):
        replace(
            clip,
            effects=(
                TimelineEffect(
                    "late-mask", "ellipse_mask",
                    keyframes=(EffectKeyframe(clip.duration + 1.0, {"center_x": 0.5}),),
                ),
            ),
        )
