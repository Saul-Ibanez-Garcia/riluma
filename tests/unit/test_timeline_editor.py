from __future__ import annotations

from dataclasses import replace
import math

import pytest

from riluma_backend.application.timeline_editor import TimelineEditError, TimelineEditor
from riluma_backend.domain.timeline_models import (
    AudioKeyframe, EffectKeyframe, SpeedKeyframe, TimelineAsset, TimelineClip,
    TimelineDocument, TimelineEffect, TimelineMarker, TimelineTrack, TransformKeyframe,
)


def make_editor(*, locked: bool = False) -> TimelineEditor:
    asset = TimelineAsset(
        asset_id="asset-1", path="/media/clip.mp4", media_type="video",
        duration_seconds=20.0, width=1920, height=1080, frame_rate=30.0,
    )
    video = TimelineTrack("video-1", "Vídeo 1", "video", 0, locked=locked)
    audio = TimelineTrack("audio-1", "Audio 1", "audio", 1)
    document = TimelineDocument(
        name="Proyecto de prueba", assets=(asset,), tracks=(video, audio),
    )
    return TimelineEditor(document)


def add_clip(editor: TimelineEditor, *, speed: float = 1.0) -> TimelineClip:
    return editor.insert_clip(
        "video-1", "asset-1", 5.0, 2.0, 10.0,
        playback_rate=speed, clip_id="clip-1",
    )


def test_insert_split_preserves_source_and_timeline_continuity():
    editor = make_editor()
    original = add_clip(editor, speed=2.0)

    right = editor.split_clip("clip-1", 7.0, right_clip_id="clip-2")

    clips = editor.document.tracks[0].clips
    left = clips[0]
    assert original.duration == 4.0
    assert left.source_start == 2.0
    assert left.source_end == 6.0
    assert left.timeline_start == 5.0
    assert right.source_start == 6.0
    assert right.source_end == 10.0
    assert right.timeline_start == 7.0
    assert left.timeline_end == right.timeline_start
    assert editor.document.duration == 9.0


def test_split_rejects_boundaries_and_duplicate_ids():
    editor = make_editor()
    add_clip(editor)

    with pytest.raises(TimelineEditError, match="dentro del clip"):
        editor.split_clip("clip-1", 5.0)
    with pytest.raises(TimelineEditError, match="dentro del clip"):
        editor.split_clip("clip-1", 13.0)
    with pytest.raises(TimelineEditError, match="Ya existe"):
        editor.split_clip("clip-1", 7.0, right_clip_id="clip-1")


def test_trim_updates_timeline_position_and_keeps_playback_rate():
    editor = make_editor()
    add_clip(editor, speed=2.0)

    trimmed = editor.trim_clip("clip-1", 4.0, 8.0)

    assert trimmed.source_start == 4.0
    assert trimmed.source_end == 8.0
    assert trimmed.timeline_start == 6.0
    assert trimmed.duration == 2.0
    assert trimmed.playback_rate == 2.0


def test_trim_rejects_ranges_beyond_source_duration():
    editor = make_editor()
    add_clip(editor)

    with pytest.raises(TimelineEditError, match="supera la duración"):
        editor.trim_clip("clip-1", 2.0, 22.0)


def test_move_clip_can_retarget_track_without_changing_source_range():
    editor = make_editor()
    original = add_clip(editor)
    target = editor.add_track("Vídeo superior", "video", track_id="video-2")

    moved = editor.move_clip("clip-1", 12.0, target_track_id=target.track_id)

    assert editor.document.tracks[0].clips == ()
    assert editor.document.tracks[2].clips == (moved,)
    assert moved.timeline_start == 12.0
    assert moved.source_start == original.source_start
    assert moved.source_end == original.source_end
    assert moved.track_id == "video-2"


def test_speed_change_and_remove_are_reversible():
    editor = make_editor()
    add_clip(editor)

    changed = editor.set_clip_speed("clip-1", 2.0)
    assert changed.duration == 4.0
    assert editor.remove_clip("clip-1") is None
    assert editor.document.duration == 0.0
    assert editor.can_undo

    assert editor.undo()
    assert editor.document.duration == 9.0
    assert editor.document.tracks[0].clips[0].playback_rate == 2.0
    assert editor.undo()
    assert editor.document.duration == 13.0
    assert editor.document.tracks[0].clips[0].playback_rate == 1.0
    assert editor.redo()
    assert editor.document.duration == 9.0
    assert editor.document.tracks[0].clips[0].playback_rate == 2.0


def test_locked_track_rejects_changes():
    editor = make_editor(locked=True)
    with pytest.raises(TimelineEditError, match="bloqueada"):
        editor.insert_clip("video-1", "asset-1", 0.0, 0.0, 2.0)


def test_history_discards_redo_branch_after_new_edit():
    editor = make_editor()
    add_clip(editor)
    editor.move_clip("clip-1", 8.0)
    assert editor.undo()
    assert editor.document.tracks[0].clips[0].timeline_start == 5.0

    editor.move_clip("clip-1", 11.0)

    assert editor.can_redo is False
    assert editor.document.tracks[0].clips[0].timeline_start == 11.0


def test_missing_asset_and_track_are_rejected():
    editor = make_editor()
    with pytest.raises(TimelineEditError, match="No existe el medio"):
        editor.insert_clip("video-1", "missing", 0.0, 0.0, 2.0)
    with pytest.raises(TimelineEditError, match="No existe la pista"):
        editor.insert_clip("missing", "asset-1", 0.0, 0.0, 2.0)


def test_clip_transform_is_reversible_and_rejects_locked_tracks():
    editor = make_editor()
    add_clip(editor)

    transformed = editor.set_clip_transform(
        "clip-1",
        position_x=120,
        position_y=-45,
        scale_x=1.5,
        scale_y=0.75,
        rotation_degrees=23,
        opacity=0.6,
    )
    assert (
        transformed.position_x,
        transformed.position_y,
        transformed.scale_x,
        transformed.scale_y,
        transformed.rotation_degrees,
        transformed.opacity,
    ) == (120.0, -45.0, 1.5, 0.75, 23.0, 0.6)

    assert editor.undo()
    original = editor.document.tracks[0].clips[0]
    assert (
        original.position_x, original.position_y,
        original.scale_x, original.scale_y,
        original.rotation_degrees, original.opacity,
    ) == (0.0, 0.0, 1.0, 1.0, 0.0, 1.0)
    assert editor.redo()
    assert editor.document.tracks[0].clips[0] == transformed

    locked_editor = make_editor()
    add_clip(locked_editor)
    locked_track = replace(locked_editor.document.tracks[0], locked=True)
    locked_document = replace(
        locked_editor.document,
        tracks=(locked_track, *locked_editor.document.tracks[1:]),
    )
    locked_editor = TimelineEditor(locked_document)
    with pytest.raises(TimelineEditError, match="bloqueada"):
        locked_editor.set_clip_transform("clip-1", opacity=0.5)


def test_clip_transform_rejects_invalid_values_without_changing_history():
    editor = make_editor()
    add_clip(editor)
    document_before = editor.document
    can_undo_before = editor.can_undo

    with pytest.raises(TimelineEditError, match="opacidad"):
        editor.set_clip_transform("clip-1", opacity=1.5)

    assert editor.document == document_before
    assert editor.can_undo == can_undo_before

def test_keyframe_insert_update_remove_and_history():
    from riluma_backend.domain.timeline_models import TransformKeyframe

    editor = make_editor()
    add_clip(editor)
    first = editor.set_clip_keyframe("clip-1", 0.0, position_x=0.0)
    second = editor.set_clip_keyframe(
        "clip-1", 4.0, position_x=200.0, opacity=0.5,
    )

    assert len(second.keyframes) == 2
    assert second.transform_at(2.0).position_x == 100.0

    updated = editor.set_clip_keyframe("clip-1", 4.0, position_x=300.0)
    assert len(updated.keyframes) == 2
    assert updated.keyframes[-1].position_x == 300.0
    assert updated.keyframes[-1].opacity == 0.5

    removed = editor.remove_clip_keyframe("clip-1", 4.0, tolerance_seconds=0.01)
    assert len(removed.keyframes) == 1
    assert removed.keyframes[0].time_seconds == 0.0

    assert editor.undo()
    assert len(editor.document.tracks[0].clips[0].keyframes) == 2
    assert editor.redo()
    assert len(editor.document.tracks[0].clips[0].keyframes) == 1


def test_keyframes_are_adjusted_when_clip_is_split_trimmed_and_retimed():
    from riluma_backend.domain.timeline_models import TransformKeyframe

    editor = make_editor()
    add_clip(editor)
    editor.set_clip_keyframe("clip-1", 0.0, position_x=0)
    editor.set_clip_keyframe("clip-1", 4.0, position_x=200)
    editor.set_clip_keyframe("clip-1", 8.0, position_x=400)

    right = editor.split_clip("clip-1", 9.0, right_clip_id="clip-right")
    left = editor.document.tracks[0].clips[0]
    assert left.keyframes[-1].time_seconds == pytest.approx(4.0)
    assert left.transform_at(left.duration).position_x == pytest.approx(200)
    assert right.keyframes[0].time_seconds == 0.0
    assert right.transform_at(0.0).position_x == pytest.approx(200)
    assert right.transform_at(right.duration).position_x == pytest.approx(400)

    trimmed = editor.trim_clip("clip-right", 7.0, 10.0)
    assert trimmed.keyframes[0].time_seconds == 0.0
    assert trimmed.transform_at(0.0).position_x == pytest.approx(250)
    assert trimmed.keyframes[-1].time_seconds == pytest.approx(3.0)

    retimed = editor.set_clip_speed("clip-right", 2.0)
    assert retimed.duration == pytest.approx(1.5)
    assert retimed.keyframes[-1].time_seconds == pytest.approx(1.5)


def test_keyframe_interpolation_is_editable_and_reversible():
    editor = make_editor()
    add_clip(editor)
    editor.set_clip_keyframe("clip-1", 0.0, position_x=0.0)
    editor.set_clip_keyframe("clip-1", 4.0, position_x=100.0)

    updated = editor.set_clip_keyframe_interpolation(
        "clip-1", 0.0, "ease_out",
    )

    assert updated.keyframes[0].interpolation == "ease_out"
    assert updated.transform_at(1.0).position_x == pytest.approx(43.75)
    assert editor.undo()
    assert editor.document.tracks[0].clips[0].keyframes[0].interpolation == "linear"

    with pytest.raises(TimelineEditError, match="curva"):
        editor.set_clip_keyframe_interpolation("clip-1", 0.0, "bounce")


def test_inserting_keyframe_inside_eased_segment_keeps_its_curve():
    editor = make_editor()
    add_clip(editor)
    editor.set_clip_keyframe("clip-1", 0.0, position_x=0.0)
    editor.set_clip_keyframe("clip-1", 4.0, position_x=100.0)
    editor.set_clip_keyframe_interpolation("clip-1", 0.0, "ease_out")

    inserted = editor.set_clip_keyframe(
        "clip-1", 2.0, position_x=75.0,
    )

    assert inserted.keyframes[1].interpolation == "ease_out"


def test_reset_transform_clears_clip_keyframes():
    editor = make_editor()
    add_clip(editor)
    editor.set_clip_keyframe("clip-1", 0.0, position_x=100)

    reset = editor.reset_clip_transform("clip-1")

    assert reset.keyframes == ()
    assert (
        reset.position_x, reset.position_y, reset.scale_x, reset.scale_y,
        reset.rotation_degrees, reset.opacity,
    ) == (0.0, 0.0, 1.0, 1.0, 0.0, 1.0)


def test_trimming_to_an_earlier_source_frame_preserves_keyframe_motion():
    editor = make_editor()
    add_clip(editor)
    editor.set_clip_keyframe("clip-1", 0.0, position_x=10.0)
    editor.set_clip_keyframe("clip-1", 4.0, position_x=110.0)

    extended = editor.trim_clip("clip-1", 1.0, 10.0)

    assert extended.timeline_start == pytest.approx(4.0)
    assert extended.keyframes[0].time_seconds == 0.0
    assert extended.keyframes[0].position_x == pytest.approx(10.0)
    assert extended.keyframes[1].time_seconds == pytest.approx(1.0)
    assert extended.transform_at(3.0).position_x == pytest.approx(60.0)


def test_markers_can_be_added_renamed_moved_removed_and_undone():
    editor = make_editor()
    add_clip(editor)

    marker = editor.add_marker(6.25, "Corte principal", marker_id="cut")
    assert marker == TimelineMarker("cut", 6.25, "Corte principal")
    assert editor.document.markers == (marker,)

    renamed = editor.update_marker("cut", label="Cambio de escena")
    assert renamed.label == "Cambio de escena"
    moved = editor.update_marker("cut", time_seconds=7.5)
    assert moved.time_seconds == pytest.approx(7.5)

    editor.remove_marker("cut")
    assert editor.document.markers == ()
    assert editor.undo()
    assert editor.document.markers == (moved,)
    assert editor.redo()
    assert editor.document.markers == ()


def test_marker_edits_reject_times_after_the_timeline_and_unknown_ids():
    editor = make_editor()
    add_clip(editor)

    with pytest.raises(TimelineEditError, match="superar la duración"):
        editor.add_marker(30.0, "Fuera")

    with pytest.raises(TimelineEditError, match="No existe el marcador"):
        editor.update_marker("missing", label="No existe")

    with pytest.raises(TimelineEditError, match="No existe el marcador"):
        editor.remove_marker("missing")


def test_marker_addition_is_included_in_undo_redo_history():
    editor = make_editor()
    add_clip(editor)

    editor.add_marker(6.0, "Capítulo")
    assert editor.undo()
    assert editor.document.markers == ()
    assert editor.redo()
    assert editor.document.markers[0].label == "Capítulo"



def test_text_asset_content_and_style_updates_are_undoable():
    from riluma_backend.domain.timeline_models import TimelineAsset

    document = TimelineDocument.empty("Text")
    asset = TimelineAsset(
        "title-asset", "", "text", 4.0,
        text_content="Antes", font_size=64,
    )
    editor = TimelineEditor(document)
    editor.add_asset(asset)
    editor.add_track("Títulos", "overlay", track_id="overlay-1")
    clip = editor.insert_clip(
        "overlay-1", "title-asset", 1.0, 0.0, 4.0,
        label="Título", position_y=-120.0,
    )

    updated = editor.update_text_asset(
        "title-asset", text_content="Después", font_size=72,
        font_color="#FFCC00",
    )

    assert updated.text_content == "Después"
    assert updated.font_size == 72
    assert editor.document.tracks[0].clips[0] == clip
    assert editor.document.tracks[0].clips[0].position_y == -120.0
    assert editor.undo()
    assert editor._asset("title-asset").text_content == "Antes"
    assert editor.redo()
    assert editor._asset("title-asset").font_color == "#FFCC00"


def test_text_update_rejects_non_text_asset():
    editor = make_editor()
    with pytest.raises(TimelineEditError, match="no es un clip de texto"):
        editor.update_text_asset("asset-1", text_content="No")



def test_add_track_accepts_an_explicit_composition_order():
    editor = make_editor()

    overlay = editor.add_track("Títulos", "overlay", order=-1)

    assert overlay.order == -1
    assert editor.document.tracks[0].track_id == "video-1"
    assert next(track for track in editor.document.tracks if track.track_id == overlay.track_id).order < 0



def test_crossfade_creation_duration_edit_removal_and_history_shift_following_clips():
    editor = make_editor()
    outgoing = add_clip(editor)
    incoming = editor.insert_clip(
        "video-1", "asset-1", outgoing.timeline_end, 10.0, 15.0,
        clip_id="clip-2",
    )
    following = editor.insert_clip(
        "video-1", "asset-1", incoming.timeline_end, 15.0, 19.0,
        clip_id="clip-3",
    )

    transition = editor.add_transition("clip-1", "clip-2", 1.25)

    clips = {clip.clip_id: clip for clip in editor.document.tracks[0].clips}
    assert transition.kind == "crossfade"
    assert clips["clip-2"].timeline_start == pytest.approx(outgoing.timeline_end - 1.25)
    assert clips["clip-3"].timeline_start == pytest.approx(following.timeline_start - 1.25)
    assert editor.document.transitions == (transition,)
    assert editor.undo()
    assert editor.document.transitions == ()
    assert next(c for c in editor.document.tracks[0].clips if c.clip_id == "clip-2").timeline_start == pytest.approx(13.0)
    assert editor.redo()

    updated = editor.update_transition(transition.transition_id, 2.0)
    clips = {clip.clip_id: clip for clip in editor.document.tracks[0].clips}
    assert updated.duration_seconds == pytest.approx(2.0)
    assert clips["clip-2"].timeline_start == pytest.approx(11.0)
    assert clips["clip-3"].timeline_start == pytest.approx(16.0)

    editor.remove_transition(transition.transition_id)
    clips = {clip.clip_id: clip for clip in editor.document.tracks[0].clips}
    assert editor.document.transitions == ()
    assert clips["clip-2"].timeline_start == pytest.approx(13.0)
    assert clips["clip-3"].timeline_start == pytest.approx(18.0)


def test_clips_in_a_transition_cannot_be_moved_or_trimmed_until_transition_is_removed():
    editor = make_editor()
    outgoing = add_clip(editor)
    editor.insert_clip(
        "video-1", "asset-1", outgoing.timeline_end, 10.0, 15.0,
        clip_id="clip-2",
    )
    editor.add_transition("clip-1", "clip-2", 0.5)

    with pytest.raises(TimelineEditError, match="Quita primero la transición"):
        editor.move_clip("clip-1", 1.0)

    with pytest.raises(TimelineEditError, match="Quita primero la transición"):
        editor.trim_clip("clip-2", 10.5, 15.0)


def test_crossfade_rejects_a_gap_between_clips_and_a_locked_track():
    editor = make_editor()
    outgoing = add_clip(editor)
    editor.insert_clip(
        "video-1", "asset-1", 15.0, 10.0, 15.0, clip_id="clip-2",
    )
    with pytest.raises(TimelineEditError, match="contiguos"):
        editor.add_transition("clip-1", "clip-2", 0.5)

    locked = make_editor(locked=True)
    left = add_clip(locked)
    locked.insert_clip(
        "video-1", "asset-1", left.timeline_end, 10.0, 15.0, clip_id="clip-2",
    )
    with pytest.raises(TimelineEditError, match="bloqueada"):
        locked.add_transition("clip-1", "clip-2", 0.5)



def test_crossfade_duration_must_be_at_least_one_frame():
    editor = make_editor()
    outgoing = add_clip(editor)
    editor.insert_clip(
        "video-1", "asset-1", outgoing.timeline_end, 10.0, 15.0,
        clip_id="clip-2",
    )

    with pytest.raises(TimelineEditError, match="al menos un fotograma"):
        editor.add_transition("clip-1", "clip-2", 0.001)

def test_audio_volume_fades_track_gain_and_keyframes_are_reversible():
    editor = make_editor()
    clip = add_clip(editor)

    updated = editor.set_clip_audio_properties(
        clip.clip_id, volume=0.7, fade_in_seconds=0.5, fade_out_seconds=1.0,
    )
    assert updated.volume == pytest.approx(0.7)
    assert updated.fade_in_seconds == pytest.approx(0.5)
    assert updated.fade_out_seconds == pytest.approx(1.0)

    track = editor.set_track_audio_volume("video-1", 0.4)
    assert track.volume == pytest.approx(0.4)

    keyed = editor.set_clip_audio_keyframe("clip-1", 1.0, volume=0.2)
    keyed = editor.set_clip_audio_keyframe("clip-1", 3.0, volume=0.8)
    assert keyed.audio_volume_at(2.0) == pytest.approx(0.5)
    keyed = editor.set_clip_audio_keyframe_interpolation(
        "clip-1", 1.0, "ease_in", tolerance_seconds=0.01,
    )
    assert keyed.audio_keyframes[0].interpolation == "ease_in"
    keyed = editor.remove_clip_audio_keyframe(
        "clip-1", 3.0, tolerance_seconds=0.01,
    )
    assert len(keyed.audio_keyframes) == 1

    assert editor.undo()
    assert len(editor.document.tracks[0].clips[0].audio_keyframes) == 2
    assert editor.undo()
    assert editor.undo()
    assert len(editor.document.tracks[0].clips[0].audio_keyframes) == 1
    assert editor.undo()
    assert editor.document.tracks[0].clips[0].audio_keyframes == ()
    assert editor.undo()
    assert editor.document.tracks[0].volume == pytest.approx(1.0)
    assert editor.redo()
    assert editor.document.tracks[0].volume == pytest.approx(0.4)


def test_audio_automation_survives_split_trim_and_speed_changes():
    editor = make_editor()
    clip = add_clip(speed=1.0)
    audio_frames = (
        AudioKeyframe(0.0, 1.0),
        AudioKeyframe(2.0, 0.25, "ease_in"),
        AudioKeyframe(6.0, 0.75),
    )
    editor._replace_clip(
        editor._track("video-1"),
        replace(clip, audio_keyframes=audio_frames),
    )

    right = editor.split_clip("clip-1", 9.0, right_clip_id="clip-right")
    left = next(
        item for item in editor.document.tracks[0].clips
        if item.clip_id == "clip-1"
    )
    assert left.audio_keyframes[-1].time_seconds == pytest.approx(4.0)
    assert right.volume == pytest.approx(0.375)
    assert right.audio_keyframes[0].time_seconds == 0.0
    assert right.audio_keyframes[-1].time_seconds == pytest.approx(2.0)

    trimmed = editor.trim_clip(
        "clip-right", right.source_start + 1.0, right.source_end,
    )
    assert trimmed.audio_keyframes[0].time_seconds == 0.0
    assert all(frame.time_seconds <= trimmed.duration for frame in trimmed.audio_keyframes)

    sped = editor.set_clip_speed("clip-right", 2.0)
    assert all(frame.time_seconds <= sped.duration for frame in sped.audio_keyframes)

def test_audio_processing_and_track_routing_are_reversible():
    editor = make_editor()
    clip = add_clip(editor)

    processed = editor.set_clip_audio_processing(
        clip.clip_id,
        normalize=True,
        target_lufs=-15.0,
        noise_reduction=0.4,
        voice_denoise_model_path="/models/voice.rnnn",
    )
    assert processed.audio_normalize is True
    assert processed.audio_target_lufs == pytest.approx(-15.0)
    assert processed.audio_noise_reduction == pytest.approx(0.4)
    assert processed.voice_denoise_model_path == "/models/voice.rnnn"

    music_track = editor.set_track_audio_routing(
        "audio-1",
        role="music",
        ducking_enabled=True,
        ducking_ratio=6.0,
        ducking_attenuation_db=14.0,
        ducking_attack_ms=32,
        ducking_release_ms=520,
    )
    assert music_track.audio_role == "music"
    assert music_track.ducking_enabled is True
    assert music_track.ducking_ratio == pytest.approx(6.0)
    assert music_track.ducking_attenuation_db == pytest.approx(14.0)

    assert editor.undo()
    assert editor.document.tracks[1].audio_role == "standard"
    assert editor.undo()
    restored = editor.document.tracks[0].clips[0]
    assert restored.audio_normalize is False
    assert restored.audio_noise_reduction == 0.0
    assert restored.voice_denoise_model_path == ""
    assert editor.redo()
    assert editor.document.tracks[0].clips[0].audio_normalize is True

def test_clip_group_metadata_is_backward_compatible_and_serializable():
    legacy = TimelineClip.from_mapping({
        "clip_id": "legacy",
        "asset_id": "asset-1",
        "track_id": "video-1",
        "timeline_start": 0.0,
        "source_start": 0.0,
        "source_end": 2.0,
    })
    assert legacy.group_id == ""

    grouped = replace(legacy, group_id="group-123")
    assert grouped.to_mapping()["group_id"] == "group-123"
    assert TimelineClip.from_mapping(grouped.to_mapping()) == grouped


def test_grouping_expands_selection_and_undoes_as_one_operation():
    editor = make_editor()
    add_clip(editor)
    second = editor.insert_clip(
        "video-1", "asset-1", 16.0, 10.0, 15.0, clip_id="clip-2",
    )

    grouped = editor.group_clips(["clip-1", "clip-2"])
    assert len(grouped) == 2
    assert grouped[0].group_id
    assert grouped[0].group_id == grouped[1].group_id

    moved = editor.move_clips(["clip-1"], 3.0)
    assert {clip.clip_id for clip in moved} == {"clip-1", "clip-2"}
    assert editor._find_clip("clip-1")[1].timeline_start == pytest.approx(8.0)
    assert editor._find_clip("clip-2")[1].timeline_start == pytest.approx(19.0)

    assert editor.undo()
    assert editor._find_clip("clip-1")[1].timeline_start == pytest.approx(5.0)
    assert editor._find_clip("clip-2")[1].timeline_start == pytest.approx(16.0)
    assert editor.undo()
    assert all(not clip.group_id for track in editor.document.tracks for clip in track.clips)


def test_ungrouping_a_member_clears_the_entire_group():
    editor = make_editor()
    add_clip(editor)
    editor.insert_clip("video-1", "asset-1", 16.0, 10.0, 15.0, clip_id="clip-2")
    editor.group_clips(["clip-1", "clip-2"])

    ungrouped = editor.ungroup_clips(["clip-2"])

    assert {clip.clip_id for clip in ungrouped} == {"clip-1", "clip-2"}
    assert all(not clip.group_id for clip in ungrouped)
    assert editor.undo()
    assert editor._find_clip("clip-1")[1].group_id == editor._find_clip("clip-2")[1].group_id


def test_copy_and_paste_preserve_relative_positions_and_duplicate_group():
    editor = make_editor()
    add_clip(editor)
    editor.insert_clip("video-1", "asset-1", 18.0, 10.0, 15.0, clip_id="clip-2")
    editor.group_clips(["clip-1", "clip-2"])

    copied = editor.copy_clips(["clip-1"])
    assert {clip.clip_id for clip in copied} == {"clip-1", "clip-2"}
    pasted = editor.paste_clips(copied, 30.0)

    assert len(pasted) == 2
    assert pasted[0].timeline_start == pytest.approx(30.0)
    assert pasted[1].timeline_start == pytest.approx(43.0)
    assert len({clip.clip_id for clip in pasted}) == 2
    assert len({clip.group_id for clip in pasted}) == 1
    assert pasted[0].group_id
    assert pasted[0].group_id != copied[0].group_id
    assert editor.undo()
    assert len(editor.document.tracks[0].clips) == 2
    assert editor.redo()
    assert len(editor.document.tracks[0].clips) == 4


def test_paste_rejects_locked_destination_tracks_without_changing_history():
    editor = make_editor()
    add_clip(editor)
    copied = editor.copy_clips(["clip-1"])
    locked = replace(editor.document.tracks[0], locked=True)
    editor = TimelineEditor(replace(
        editor.document,
        tracks=(locked, editor.document.tracks[1]),
    ))
    before = editor.document

    with pytest.raises(TimelineEditError, match="bloqueada"):
        editor.paste_clips(copied, 20.0)

    assert editor.document == before
    assert not editor.can_undo


def test_remove_multiple_clips_is_one_reversible_operation_and_expands_groups():
    editor = make_editor()
    add_clip(editor)
    editor.insert_clip("video-1", "asset-1", 16.0, 10.0, 15.0, clip_id="clip-2")
    editor.group_clips(["clip-1", "clip-2"])

    removed = editor.remove_clips(["clip-1"])

    assert {clip.clip_id for clip in removed} == {"clip-1", "clip-2"}
    assert editor.document.tracks[0].clips == ()
    assert editor.undo()
    assert len(editor.document.tracks[0].clips) == 2
    assert editor.document.tracks[0].clips[0].group_id


def test_ripple_delete_closes_multiple_gaps_on_one_track():
    editor = make_editor()
    add_clip(editor)  # 5..13
    editor.insert_clip("video-1", "asset-1", 18.0, 10.0, 15.0, clip_id="clip-2")  # 18..23
    editor.insert_clip("video-1", "asset-1", 26.0, 0.0, 5.0, clip_id="clip-3")  # 26..31
    editor.insert_clip("audio-1", "asset-1", 0.0, 0.0, 4.0, clip_id="audio-1")

    removed = editor.ripple_delete_clips(["clip-1", "clip-2"])

    assert {clip.clip_id for clip in removed} == {"clip-1", "clip-2"}
    assert editor._find_clip("clip-3")[1].timeline_start == pytest.approx(13.0)
    assert editor._find_clip("audio-1")[1].timeline_start == pytest.approx(0.0)
    assert editor.undo()
    assert editor._find_clip("clip-3")[1].timeline_start == pytest.approx(26.0)


def test_ripple_delete_rejects_overlaps_and_cross_track_selections():
    editor = make_editor()
    add_clip(editor)
    editor.insert_clip("video-1", "asset-1", 10.0, 10.0, 12.0, clip_id="overlap")
    editor.insert_clip("audio-1", "asset-1", 20.0, 0.0, 2.0, clip_id="audio-clip")

    before = editor.document
    with pytest.raises(TimelineEditError, match="se solapa"):
        editor.ripple_delete_clips(["clip-1"])
    assert editor.document == before

    with pytest.raises(TimelineEditError, match="misma pista"):
        editor.ripple_delete_clips(["clip-1", "audio-clip"])
    assert editor.document == before


def test_clip_grouping_and_bulk_move_respect_locked_tracks():
    editor = make_editor()
    add_clip(editor)
    editor.insert_clip("video-1", "asset-1", 16.0, 10.0, 15.0, clip_id="clip-2")
    locked = replace(editor.document.tracks[0], locked=True)
    editor = TimelineEditor(replace(
        editor.document,
        tracks=(locked, editor.document.tracks[1]),
    ))

    with pytest.raises(TimelineEditError, match="bloqueada"):
        editor.group_clips(["clip-1", "clip-2"])
    with pytest.raises(TimelineEditError, match="bloqueada"):
        editor.move_clips(["clip-1"], 1.0)
    with pytest.raises(TimelineEditError, match="bloqueada"):
        editor.ripple_delete_clips(["clip-1"])

def test_transition_clips_cannot_be_grouped_or_copied():
    editor = make_editor()
    add_clip(editor)
    editor.insert_clip(
        "video-1", "asset-1", 13.0, 10.0, 18.0, clip_id="clip-2",
    )
    editor.add_transition("clip-1", "clip-2", 1.0)

    before = editor.document
    history_index = editor._history_index
    with pytest.raises(TimelineEditError, match="transiciones asociadas"):
        editor.group_clips(["clip-1", "clip-2"])
    with pytest.raises(TimelineEditError, match="transiciones asociadas"):
        editor.copy_clips(["clip-1"])

    assert editor.document == before
    assert editor._history_index == history_index



def test_insert_clips_ripple_splits_existing_clips_and_moves_all_tracks_and_markers():
    editor = make_editor()
    add_clip(editor)
    editor.insert_clip("audio-1", "asset-1", 4.0, 0.0, 8.0, clip_id="audio-under")
    editor.add_marker(8.0, "corte")
    incoming = TimelineClip(
        "incoming", "asset-1", "video-1", 0.0, 0.0, 3.0,
    )

    inserted = editor.insert_clips_ripple((incoming,), 7.0)

    assert len(inserted) == 1
    video = sorted(editor._track("video-1").clips, key=lambda item: item.timeline_start)
    assert [clip.timeline_start for clip in video] == pytest.approx([5.0, 7.0, 10.0])
    assert [clip.timeline_end for clip in video] == pytest.approx([7.0, 10.0, 16.0])
    audio = sorted(editor._track("audio-1").clips, key=lambda item: item.timeline_start)
    assert [clip.timeline_start for clip in audio] == pytest.approx([4.0, 10.0])
    assert [clip.timeline_end for clip in audio] == pytest.approx([7.0, 15.0])
    assert editor.document.markers[0].time_seconds == pytest.approx(11.0)
    assert editor.undo()
    assert editor._find_clip("clip-1")[1].duration == pytest.approx(8.0)
    assert editor._find_clip("audio-under")[1].duration == pytest.approx(8.0)


def test_insert_ripple_rejects_locked_affected_tracks_and_transition_cuts():
    editor = make_editor()
    add_clip(editor)
    editor.insert_clip("audio-1", "asset-1", 12.0, 0.0, 2.0, clip_id="audio-later")
    locked_audio = replace(editor._track("audio-1"), locked=True)
    editor = TimelineEditor(replace(
        editor.document,
        tracks=(editor._track("video-1"), locked_audio),
    ))
    incoming = TimelineClip("incoming", "asset-1", "video-1", 0.0, 0.0, 2.0)
    before = editor.document
    with pytest.raises(TimelineEditError, match="bloqueada"):
        editor.insert_clips_ripple((incoming,), 10.0)
    assert editor.document == before
    assert not editor.can_undo

    transition_editor = make_editor()
    transition_editor.insert_clip("video-1", "asset-1", 5.0, 0.0, 8.0, clip_id="out")
    transition_editor.insert_clip("video-1", "asset-1", 13.0, 8.0, 16.0, clip_id="in")
    transition_editor.add_transition("out", "in", 1.0)
    with pytest.raises(TimelineEditError, match="transición"):
        transition_editor.insert_clips_ripple(
            (TimelineClip("other", "asset-1", "audio-1", 0.0, 0.0, 2.0),),
            14.0,
        )


def test_overwrite_clips_preserves_uncovered_fragments_without_shifting_later_tracks():
    editor = make_editor()
    add_clip(editor)
    editor.insert_clip("video-1", "asset-1", 20.0, 0.0, 4.0, clip_id="later")
    editor.insert_clip("audio-1", "asset-1", 0.0, 0.0, 20.0, clip_id="audio-long")
    incoming = TimelineClip("incoming", "asset-1", "video-1", 0.0, 0.0, 3.0)

    inserted = editor.overwrite_clips((incoming,), 7.0)

    assert len(inserted) == 1
    video = sorted(editor._track("video-1").clips, key=lambda item: item.timeline_start)
    assert [clip.timeline_start for clip in video] == pytest.approx([5.0, 7.0, 20.0])
    assert [clip.timeline_end for clip in video] == pytest.approx([7.0, 10.0, 24.0])
    audio = editor._find_clip("audio-long")[1]
    assert (audio.timeline_start, audio.timeline_end) == pytest.approx((0.0, 20.0))
    assert editor.undo()
    assert editor._find_clip("clip-1")[1].duration == pytest.approx(8.0)


def test_global_ripple_delete_cuts_all_tracks_moves_markers_and_is_reversible():
    editor = make_editor()
    add_clip(editor)
    editor.insert_clip("audio-1", "asset-1", 3.0, 0.0, 10.0, clip_id="audio-long")
    editor.insert_clip("video-1", "asset-1", 20.0, 0.0, 4.0, clip_id="later")
    editor.add_marker(24.0, "final")

    removed = editor.ripple_delete_all_tracks(["clip-1"])

    assert any(clip.clip_id == "clip-1" for clip in removed)
    audio = sorted(editor._track("audio-1").clips, key=lambda item: item.timeline_start)
    assert [clip.timeline_start for clip in audio] == pytest.approx([3.0])
    assert [clip.timeline_end for clip in audio] == pytest.approx([5.0])
    assert editor._find_clip("later")[1].timeline_start == pytest.approx(12.0)
    assert editor.document.markers[0].time_seconds == pytest.approx(16.0)
    assert editor.undo()
    assert editor._find_clip("audio-long")[1].duration == pytest.approx(10.0)
    assert editor._find_clip("later")[1].timeline_start == pytest.approx(20.0)
    assert editor.document.markers[0].time_seconds == pytest.approx(24.0)


def test_global_ripple_delete_rejects_locked_tracks_and_transition_overlap_atomically():
    editor = make_editor()
    add_clip(editor)
    editor.insert_clip("audio-1", "asset-1", 20.0, 0.0, 3.0, clip_id="later-audio")
    locked_audio = replace(editor._track("audio-1"), locked=True)
    editor = TimelineEditor(replace(
        editor.document,
        tracks=(editor._track("video-1"), locked_audio),
    ))
    before = editor.document
    with pytest.raises(TimelineEditError, match="bloqueada"):
        editor.ripple_delete_all_tracks(["clip-1"])
    assert editor.document == before
    assert not editor.can_undo

    transition_editor = make_editor()
    transition_editor.insert_clip("video-1", "asset-1", 5.0, 0.0, 8.0, clip_id="out")
    transition_editor.insert_clip("video-1", "asset-1", 13.0, 8.0, 16.0, clip_id="in")
    transition_editor.add_transition("out", "in", 1.0)
    with pytest.raises(TimelineEditError, match="transiciones"):
        transition_editor.ripple_delete_all_tracks(["out"])




def test_move_group_between_compatible_tracks_preserves_relative_rows_and_undoes():
    video_asset = TimelineAsset(
        "video", "/media/video.mp4", "video", duration_seconds=20.0,
    )
    audio_asset = TimelineAsset(
        "audio", "/media/audio.wav", "audio", duration_seconds=20.0,
    )
    video_1 = TimelineTrack("video-1", "Vídeo 1", "video", 0)
    audio_1 = TimelineTrack("audio-1", "Audio 1", "audio", 1)
    video_2 = TimelineTrack("video-2", "Vídeo 2", "video", 2)
    audio_2 = TimelineTrack("audio-2", "Audio 2", "audio", 3)
    video_clip = TimelineClip(
        "video-clip", "video", "video-1", 4.0, 0.0, 5.0,
        group_id="paired-group",
    )
    audio_clip = TimelineClip(
        "audio-clip", "audio", "audio-1", 6.0, 0.0, 5.0,
        group_id="paired-group",
    )
    editor = TimelineEditor(TimelineDocument(
        name="Movimiento vertical",
        assets=(video_asset, audio_asset),
        tracks=(
            replace(video_1, clips=(video_clip,)),
            replace(audio_1, clips=(audio_clip,)),
            video_2,
            audio_2,
        ),
    ))

    moved = editor.move_clips_between_tracks(
        ["video-clip"],
        2.0,
        anchor_clip_id="video-clip",
        target_track_id="video-2",
    )

    assert {clip.clip_id for clip in moved} == {"video-clip", "audio-clip"}
    assert editor._find_clip("video-clip")[0].track_id == "video-2"
    assert editor._find_clip("audio-clip")[0].track_id == "audio-2"
    assert editor._find_clip("video-clip")[1].timeline_start == pytest.approx(6.0)
    assert editor._find_clip("audio-clip")[1].timeline_start == pytest.approx(8.0)
    assert editor._find_clip("video-clip")[1].group_id == "paired-group"

    assert editor.undo()
    assert editor._find_clip("video-clip")[0].track_id == "video-1"
    assert editor._find_clip("audio-clip")[0].track_id == "audio-1"
    assert editor._find_clip("video-clip")[1].timeline_start == pytest.approx(4.0)


def test_move_group_between_tracks_rejects_incompatible_or_locked_destinations_atomically():
    video_asset = TimelineAsset(
        "video", "/media/video.mp4", "video", duration_seconds=20.0,
    )
    audio_asset = TimelineAsset(
        "audio", "/media/audio.wav", "audio", duration_seconds=20.0,
    )
    video_1 = TimelineTrack("video-1", "Vídeo 1", "video", 0)
    audio_1 = TimelineTrack("audio-1", "Audio 1", "audio", 1)
    video_2 = TimelineTrack("video-2", "Vídeo 2", "video", 2)
    audio_2 = TimelineTrack("audio-2", "Audio 2", "audio", 3)
    video_clip = TimelineClip(
        "video-clip", "video", "video-1", 4.0, 0.0, 5.0,
        group_id="paired-group",
    )
    audio_clip = TimelineClip(
        "audio-clip", "audio", "audio-1", 6.0, 0.0, 5.0,
        group_id="paired-group",
    )
    base = TimelineDocument(
        name="Validación de movimiento",
        assets=(video_asset, audio_asset),
        tracks=(
            replace(video_1, clips=(video_clip,)),
            replace(audio_1, clips=(audio_clip,)),
            video_2,
            audio_2,
        ),
    )
    editor = TimelineEditor(base)
    with pytest.raises(TimelineEditError, match="no es compatible"):
        editor.move_clips_between_tracks(
            ["video-clip", "audio-clip"],
            1.0,
            anchor_clip_id="video-clip",
            target_track_id="audio-1",
        )
    assert editor.document == base
    assert not editor.can_undo

    locked_audio_2 = replace(audio_2, locked=True)
    locked_document = replace(
        base,
        tracks=(base.tracks[0], base.tracks[1], base.tracks[2], locked_audio_2),
    )
    locked_editor = TimelineEditor(locked_document)
    with pytest.raises(TimelineEditError, match="bloqueada"):
        locked_editor.move_clips_between_tracks(
            ["video-clip"],
            1.0,
            anchor_clip_id="video-clip",
            target_track_id="video-2",
        )
    assert locked_editor.document == locked_document
    assert not locked_editor.can_undo



def test_speed_curve_points_retime_clip_and_support_update_remove_and_undo():
    editor = make_editor()
    clip = add_clip(editor)
    editor.set_clip_keyframe(
        clip.clip_id, 2.0, position_x=20.0,
    )
    editor.set_clip_audio_keyframe(clip.clip_id, 3.0, volume=0.5)

    editor.set_clip_speed_keyframe(clip.clip_id, 0.0, 1.0)
    before_ramp = editor._find_clip(clip.clip_id)[1]
    transform_source_offset = before_ramp.source_offset_at_timeline_time(
        before_ramp.keyframes[0].time_seconds,
    )
    audio_source_offset = before_ramp.source_offset_at_timeline_time(
        before_ramp.audio_keyframes[0].time_seconds,
    )
    updated = editor.set_clip_speed_keyframe(
        clip.clip_id, 8.0, 2.0, "ease_in_out",
    )

    assert updated.duration == pytest.approx(8.0 * math.log(2.0), rel=1e-6)
    assert len(updated.speed_keyframes) == 2
    assert updated.keyframes[0].time_seconds == pytest.approx(
        updated.timeline_time_at_source_offset(transform_source_offset),
    )
    assert updated.audio_keyframes[0].time_seconds == pytest.approx(
        updated.timeline_time_at_source_offset(audio_source_offset),
    )
    assert updated.speed_rate_at_elapsed(updated.duration / 2.0) == pytest.approx(
        math.sqrt(2.0), abs=0.05,
    )

    moved = editor.move_clip_speed_keyframe(
        clip.clip_id, 8.0, 7.0, 2.0,
        tolerance_seconds=0.01,
    )
    assert moved.speed_keyframes[-1].time_seconds == pytest.approx(7.0)
    interpolated = editor.set_clip_speed_keyframe_interpolation(
        clip.clip_id, 0.0, "ease_out", tolerance_seconds=0.01,
    )
    assert interpolated.speed_keyframes[0].interpolation == "ease_out"

    removed = editor.remove_clip_speed_keyframe(
        clip.clip_id, 7.0, tolerance_seconds=0.01,
    )
    assert len(removed.speed_keyframes) == 1
    assert editor.undo()
    assert len(editor._find_clip(clip.clip_id)[1].speed_keyframes) == 2


def test_global_speed_removes_curve_and_preserves_keyframe_timing_scale():
    editor = make_editor()
    clip = add_clip(editor)
    editor.set_clip_speed_keyframe(clip.clip_id, 0.0, 1.0)
    editor.set_clip_speed_keyframe(clip.clip_id, 8.0, 2.0)
    editor.set_clip_keyframe(clip.clip_id, 1.0, position_x=10.0)
    before_constant = editor._find_clip(clip.clip_id)[1]
    keyframe_source_offset = before_constant.source_offset_at_timeline_time(
        before_constant.keyframes[0].time_seconds,
    )

    updated = editor.set_clip_speed(clip.clip_id, 2.0)

    assert updated.speed_keyframes == ()
    assert updated.duration == pytest.approx(4.0)
    assert updated.keyframes[0].time_seconds == pytest.approx(
        keyframe_source_offset / 2.0,
    )
    assert editor.undo()
    assert len(editor._find_clip(clip.clip_id)[1].speed_keyframes) == 2


def test_speed_curve_is_preserved_when_splitting_and_trimming_clip():
    editor = make_editor()
    clip = add_clip(editor)
    editor.set_clip_speed_keyframe(clip.clip_id, 0.0, 1.0)
    editor.set_clip_speed_keyframe(clip.clip_id, 8.0, 2.0)
    original = editor._find_clip(clip.clip_id)[1]
    split_time = original.timeline_time_at_source_offset(4.0) + original.timeline_start

    right = editor.split_clip(clip.clip_id, split_time, right_clip_id="speed-right")
    left = editor._find_clip(clip.clip_id)[1]
    assert left.source_end == pytest.approx(6.0)
    assert right.source_start == pytest.approx(6.0)
    assert left.timeline_end == pytest.approx(right.timeline_start)
    assert left.duration + right.duration == pytest.approx(original.duration, abs=1e-5)
    assert left.speed_keyframes
    assert right.speed_keyframes[0].time_seconds == pytest.approx(0.0)

    trimmed = editor.trim_clip(
        right.clip_id,
        right.source_start + 1.0,
        right.source_end,
    )
    assert trimmed.speed_keyframes[0].time_seconds == pytest.approx(0.0)
    assert trimmed.source_start == pytest.approx(7.0)
    assert all(
        point.time_seconds <= trimmed.source_end - trimmed.source_start + 1e-6
        for point in trimmed.speed_keyframes
    )


def test_move_transform_keyframe_is_reversible_and_rejects_collisions():
    editor = make_editor()
    clip = add_clip(editor)
    editor.set_clip_keyframe(clip.clip_id, 1.0, position_x=10.0)
    editor.set_clip_keyframe(clip.clip_id, 3.0, position_x=30.0)

    moved = editor.move_clip_keyframe(
        clip.clip_id, 1.0, 2.0, tolerance_seconds=0.01,
    )
    assert [frame.time_seconds for frame in moved.keyframes] == [2.0, 3.0]
    assert moved.keyframes[0].position_x == pytest.approx(10.0)
    with pytest.raises(TimelineEditError, match="Ya existe"):
        editor.move_clip_keyframe(
            clip.clip_id, 2.0, 3.0, tolerance_seconds=0.01,
        )
    assert editor.undo()
    assert [frame.time_seconds for frame in editor._find_clip(clip.clip_id)[1].keyframes] == [1.0, 3.0]


def test_slip_preserves_timeline_duration_and_roll_moves_contiguous_cut():
    editor = make_editor()
    first = editor.insert_clip(
        "video-1", "asset-1", 5.0, 0.0, 4.0, clip_id="left",
    )
    second = editor.insert_clip(
        "video-1", "asset-1", 9.0, 4.0, 8.0, clip_id="right",
    )
    slipped = editor.slip_clip(first.clip_id, 1.0)
    assert slipped.timeline_start == pytest.approx(5.0)
    assert slipped.duration == pytest.approx(first.duration)
    assert slipped.source_start == pytest.approx(1.0)
    assert slipped.source_end == pytest.approx(5.0)

    # Rebuild a contiguous pair with source headroom for both sides.
    editor = make_editor()
    editor.insert_clip(
        "video-1", "asset-1", 5.0, 2.0, 6.0, clip_id="roll-left",
    )
    editor.insert_clip(
        "video-1", "asset-1", 9.0, 6.0, 10.0, clip_id="roll-right",
    )
    left_before = editor._find_clip("roll-left")[1]
    right_before = editor._find_clip("roll-right")[1]
    left_after, right_after = editor.roll_edit("roll-left", "roll-right", 1.0)

    assert left_after.timeline_start == pytest.approx(left_before.timeline_start)
    assert left_after.timeline_end == pytest.approx(right_after.timeline_start)
    assert right_after.timeline_end == pytest.approx(right_before.timeline_end)
    assert left_after.source_end == pytest.approx(7.0)
    assert right_after.source_start == pytest.approx(7.0)
    assert editor.undo()
    assert editor._find_clip("roll-left")[1] == left_before
    assert editor._find_clip("roll-right")[1] == right_before


def test_slip_and_roll_respect_source_limits_and_transitions_atomically():
    editor = make_editor()
    add_clip(editor)
    before = editor.document
    with pytest.raises(TimelineEditError, match="antes del inicio"):
        editor.slip_clip("clip-1", -3.0)
    assert editor.document == before

    editor.insert_clip("video-1", "asset-1", 13.0, 10.0, 15.0, clip_id="next")
    editor.add_transition("clip-1", "next", 1.0)
    before = editor.document
    with pytest.raises(TimelineEditError, match="transiciones asociadas"):
        editor.slip_clip("clip-1", 0.5)
    with pytest.raises(TimelineEditError, match="transiciones asociadas"):
        editor.roll_edit("clip-1", "next", 0.25)
    assert editor.document == before



def test_roll_uses_integrated_speed_curves_to_preserve_the_shared_edit_duration():
    editor = make_editor()
    left = TimelineClip(
        "variable-left", "asset-1", "video-1", 5.0, 0.0, 4.0,
        speed_keyframes=(
            SpeedKeyframe(0.0, 1.0),
            SpeedKeyframe(4.0, 2.0),
        ),
    )
    right_start = left.timeline_end
    right = TimelineClip(
        "variable-right", "asset-1", "video-1", right_start, 4.0, 8.0,
        speed_keyframes=(
            SpeedKeyframe(0.0, 1.5),
            SpeedKeyframe(4.0, 1.0),
        ),
    )
    editor._replace_track(replace(
        editor._track("video-1"),
        clips=(left, right),
    ))

    source_delta = right.source_offset_at_timeline_time(0.5)
    left_after, right_after = editor.roll_edit(
        left.clip_id, right.clip_id, 0.5,
    )

    assert left_after.timeline_end == pytest.approx(right_after.timeline_start)
    assert left_after.duration == pytest.approx(left.duration + 0.5, abs=1e-5)
    assert right_after.duration == pytest.approx(right.duration - 0.5, abs=1e-5)
    assert right_after.source_start == pytest.approx(
        right.source_start + source_delta, abs=1e-6,
    )
    assert right_after.timeline_end == pytest.approx(right.timeline_end, abs=1e-5)
    assert right_after.speed_rate_at_elapsed(0.0) == pytest.approx(
        right.playback_rate_at_source_offset(source_delta), abs=1e-5,
    )



def test_roll_clamps_incoming_audio_fades_to_the_shortened_clip():
    editor = make_editor()
    left = editor.insert_clip(
        "video-1", "asset-1", 5.0, 2.0, 6.0, clip_id="fade-left",
    )
    right = editor.insert_clip(
        "video-1", "asset-1", 9.0, 6.0, 10.0, clip_id="fade-right",
    )
    right_track = editor._track("video-1")
    right = replace(right, fade_in_seconds=0.5, fade_out_seconds=3.5)
    editor._replace_track(replace(
        right_track,
        clips=tuple(right if clip.clip_id == right.clip_id else clip for clip in right_track.clips),
    ))

    _left_after, right_after = editor.roll_edit(
        left.clip_id, right.clip_id, 0.75,
    )

    assert right_after.duration == pytest.approx(3.25)
    assert right_after.fade_in_seconds == pytest.approx(0.0)
    assert right_after.fade_out_seconds == pytest.approx(3.25)
    assert right_after.fade_in_seconds + right_after.fade_out_seconds <= right_after.duration + 1e-6



def test_clip_color_grading_is_non_destructive_and_reversible():
    editor = make_editor()
    clip = add_clip(editor)

    updated = editor.set_clip_color_grading(
        clip.clip_id,
        exposure_ev=1.0,
        contrast=1.2,
        saturation=1.15,
        temperature=25.0,
        tint=-10.0,
        highlights=18.0,
        shadows=-22.0,
    )

    assert updated.has_color_grading
    assert updated.exposure_ev == pytest.approx(1.0)
    assert editor.can_undo
    assert editor.undo()
    restored = editor.document.tracks[0].clips[0]
    assert not restored.has_color_grading
    assert editor.redo()
    assert editor.document.tracks[0].clips[0] == updated


def test_clip_color_grading_rejects_audio_assets_and_locked_tracks():
    editor = make_editor()
    clip = add_clip(editor)
    locked_editor = make_editor(locked=True)
    locked_clip = TimelineClip(
        "locked-clip", "asset-1", "video-1", 5.0, 2.0, 10.0,
    )
    locked_track = locked_editor.document.tracks[0]
    locked_editor._commit(replace(
        locked_editor.document,
        tracks=(
            replace(locked_track, clips=(locked_clip,)),
            locked_editor.document.tracks[1],
        ),
    ))
    with pytest.raises(TimelineEditError, match="bloqueada"):
        locked_editor.set_clip_color_grading(
            "locked-clip", exposure_ev=1.0,
        )

    audio_asset = TimelineAsset("audio", "/media/sound.wav", "audio", 12.0)
    audio_track = TimelineTrack("audio-track", "Audio", "audio", 2)
    document = editor.document
    editor._commit(replace(
        document,
        assets=(*document.assets, audio_asset),
        tracks=(*document.tracks, replace(
            audio_track,
            clips=(TimelineClip("audio-clip", "audio", "audio-track", 0.0, 0.0, 5.0),),
        )),
    ))
    with pytest.raises(TimelineEditError, match="vídeo e imágenes"):
        editor.set_clip_color_grading("audio-clip", exposure_ev=1.0)


def test_clip_effects_add_update_reorder_remove_and_undo_redo():
    editor = make_editor()
    clip = add_clip(editor)
    blur = editor.add_clip_effect(clip.clip_id, "gaussian_blur", {"sigma": 2.5}, effect_id="blur")
    mono = editor.add_clip_effect(clip.clip_id, "grayscale", {"amount": 0.8}, effect_id="mono")
    assert [item.effect_id for item in editor.document.tracks[0].clips[0].effects] == ["blur", "mono"]

    editor.move_clip_effect(clip.clip_id, "mono", 0)
    assert [item.effect_id for item in editor.document.tracks[0].clips[0].effects] == ["mono", "blur"]
    updated = editor.update_clip_effect(
        clip.clip_id, "blur", parameters={"sigma": 4.0}, enabled=False,
    )
    assert updated.parameter_values == {"sigma": 4.0}
    assert updated.enabled is False

    removed = editor.remove_clip_effect(clip.clip_id, "mono")
    assert removed == mono
    assert [item.effect_id for item in editor.document.tracks[0].clips[0].effects] == ["blur"]
    assert editor.undo()
    assert [item.effect_id for item in editor.document.tracks[0].clips[0].effects] == ["mono", "blur"]
    assert editor.undo()
    assert editor.document.tracks[0].clips[0].effects[1].enabled is True
    assert editor.redo()
    assert editor.document.tracks[0].clips[0].effects[1].enabled is False


def test_clip_effect_operations_reject_audio_clips_and_locked_tracks():
    editor = make_editor()
    add_clip(editor)
    audio_asset = TimelineAsset("audio-effect", "/media/sound.wav", "audio", 12.0)
    audio_track = TimelineTrack("audio-2", "Audio", "audio", 2)
    document = editor.document
    editor._commit(replace(
        document,
        assets=(*document.assets, audio_asset),
        tracks=(*document.tracks, replace(
            audio_track,
            clips=(TimelineClip("audio-clip", "audio-effect", "audio-2", 0.0, 0.0, 5.0),),
        )),
    ))
    with pytest.raises(TimelineEditError, match="vídeo e imágenes"):
        editor.add_clip_effect("audio-clip", "invert")

    locked_editor = make_editor(locked=True)
    locked_clip = TimelineClip("locked-effect", "asset-1", "video-1", 0.0, 0.0, 5.0)
    locked_editor._commit(replace(
        locked_editor.document,
        tracks=(replace(locked_editor.document.tracks[0], clips=(locked_clip,)),
                locked_editor.document.tracks[1]),
    ))
    with pytest.raises(TimelineEditError, match="bloqueada"):
        locked_editor.add_clip_effect("locked-effect", "invert")


def test_clip_effect_edits_reject_unknown_ids_and_invalid_parameters():
    editor = make_editor()
    clip = add_clip(editor)
    with pytest.raises(TimelineEditError, match="No existe el efecto"):
        editor.update_clip_effect(clip.clip_id, "missing", enabled=False)
    with pytest.raises(TimelineEditError, match="No existe el efecto"):
        editor.remove_clip_effect(clip.clip_id, "missing")
    with pytest.raises(TimelineEditError, match="posición del efecto"):
        editor.move_clip_effect(clip.clip_id, "missing", 0)

    effect = editor.add_clip_effect(clip.clip_id, "grayscale", effect_id="gray")
    before = editor.document
    with pytest.raises(TimelineEditError, match="Parámetro no admitido"):
        editor.update_clip_effect(clip.clip_id, effect.effect_id, parameters={"sigma": 2.0})
    assert editor.document == before



def test_adding_a_clip_effect_can_preserve_disabled_state():
    editor = make_editor()
    clip = add_clip(editor)
    effect = editor.add_clip_effect(
        clip.clip_id, "gaussian_blur", {"sigma": 2.0}, enabled=False,
    )
    assert effect.enabled is False
    assert editor.document.tracks[0].clips[0].effects[0].enabled is False
    assert editor.undo()
    assert editor.document.tracks[0].clips[0].effects == ()



def test_clip_visual_preset_replaces_color_and_effect_stack_as_one_undoable_edit():
    editor = make_editor()
    clip = add_clip(editor)
    editor.set_clip_color_grading(
        clip.clip_id, exposure_ev=0.8, contrast=1.4, temperature=-12.0,
    )
    old_effect = editor.add_clip_effect(
        clip.clip_id, "invert", effect_id="custom-invert",
    )
    before_preset = editor.document

    updated = editor.apply_clip_visual_preset(clip.clip_id, "warm_cinematic")

    assert updated.exposure_ev == pytest.approx(0.05)
    assert updated.contrast == pytest.approx(1.12)
    assert updated.saturation == pytest.approx(1.08)
    assert updated.temperature == pytest.approx(18.0)
    assert updated.tint == pytest.approx(4.0)
    assert updated.effects
    assert [effect.kind for effect in updated.effects] == ["vignette", "sharpen"]
    assert all(effect.enabled for effect in updated.effects)
    assert all(effect.effect_id != old_effect.effect_id for effect in updated.effects)

    # Aplicar el preset es un único commit: un solo undo restaura color y pila.
    assert editor.undo()
    assert editor.document == before_preset
    assert editor.redo()
    assert editor.document.tracks[0].clips[0] == updated


def test_clip_visual_preset_rejects_unknown_ids_audio_and_locked_tracks():
    editor = make_editor()
    clip = add_clip(editor)
    before = editor.document
    with pytest.raises(TimelineEditError, match="No existe el preset"):
        editor.apply_clip_visual_preset(clip.clip_id, "not-a-preset")
    assert editor.document == before

    audio_asset = TimelineAsset("preset-audio", "/media/audio.wav", "audio", 12.0)
    audio_track = TimelineTrack(
        "audio-2", "Audio 2", "audio", 2,
        clips=(TimelineClip("audio-clip", "preset-audio", "audio-2", 0.0, 0.0, 5.0),),
    )
    editor._commit(replace(
        editor.document,
        assets=(*editor.document.assets, audio_asset),
        tracks=(*editor.document.tracks, audio_track),
    ))
    with pytest.raises(TimelineEditError, match="vídeo e imágenes"):
        editor.apply_clip_visual_preset("audio-clip", "natural_detail")

    locked = make_editor()
    locked_clip = add_clip(locked)
    locked._commit(replace(
        locked.document,
        tracks=(
            replace(locked.document.tracks[0], locked=True),
            locked.document.tracks[1],
        ),
    ))
    before_locked = locked.document
    with pytest.raises(TimelineEditError, match="bloqueada"):
        locked.apply_clip_visual_preset(locked_clip.clip_id, "natural_detail")
    assert locked.document == before_locked


def test_mask_effect_keyframes_and_glow_blend_mode_are_reversible():
    editor = make_editor()
    clip = add_clip(editor)
    mask = editor.add_clip_effect(
        clip.clip_id,
        "ellipse_mask",
        {"center_x": 0.5, "center_y": 0.5, "width": 0.8, "height": 0.8, "feather": 0.08, "invert": 0.0},
        effect_id="animated-mask",
    )
    editor.set_clip_effect_keyframe(
        clip.clip_id,
        mask.effect_id,
        1.0,
        {"center_x": 0.2, "width": 0.4},
        "ease_in",
    )
    editor.set_clip_effect_keyframe(
        clip.clip_id,
        mask.effect_id,
        3.0,
        {"center_x": 0.8, "width": 1.0},
        "linear",
    )
    updated_mask = editor._find_clip(clip.clip_id)[1].effects[0]
    assert updated_mask.parameter_at("center_x", 2.0) == pytest.approx(0.35)
    assert len(updated_mask.keyframes) == 2

    editor.update_clip_effect(clip.clip_id, mask.effect_id, blend_mode="screen")
    with pytest.raises(TimelineEditError, match="solo se aplican"):
        editor.update_clip_effect(clip.clip_id, mask.effect_id, blend_mode="multiply")

    glow = editor.add_clip_effect(clip.clip_id, "glow", blend_mode="softlight")
    assert glow.blend_mode == "softlight"
    editor.update_clip_effect(clip.clip_id, glow.effect_id, blend_mode="overlay")
    assert editor._find_clip(clip.clip_id)[1].effects[-1].blend_mode == "overlay"

    editor.remove_clip_effect_keyframe(
        clip.clip_id, mask.effect_id, 1.0, tolerance_seconds=0.01,
    )
    assert len(editor._find_clip(clip.clip_id)[1].effects[0].keyframes) == 1
    assert editor.undo()
    assert len(editor._find_clip(clip.clip_id)[1].effects[0].keyframes) == 2
    assert editor.redo()
    assert len(editor._find_clip(clip.clip_id)[1].effects[0].keyframes) == 1


def test_mask_effect_keyframe_rejects_locked_tracks_and_invalid_times():
    editor = make_editor()
    clip = add_clip(editor)
    mask = editor.add_clip_effect(clip.clip_id, "ellipse_mask")
    with pytest.raises(TimelineEditError, match="duración"):
        editor.set_clip_effect_keyframe(
            clip.clip_id, mask.effect_id, clip.duration + 1.0, {"center_x": 0.25},
        )
    editor._replace_track(replace(editor._track("video-1"), locked=True))
    with pytest.raises(TimelineEditError, match="bloqueada"):
        editor.set_clip_effect_keyframe(
            clip.clip_id, mask.effect_id, 1.0, {"center_x": 0.25},
        )


def _animated_mask_effect(effect_id: str = "mask") -> TimelineEffect:
    return TimelineEffect(
        effect_id,
        "ellipse_mask",
        {
            "center_x": 0.5, "center_y": 0.5, "width": 0.8,
            "height": 0.8, "feather": 0.08, "invert": 0.0,
        },
        keyframes=(
            EffectKeyframe(1.0, {"center_x": 0.2, "width": 0.4}, "ease_in"),
            EffectKeyframe(3.0, {"center_x": 0.6, "width": 0.8}, "ease_out"),
            EffectKeyframe(5.0, {"center_x": 0.9, "width": 1.0}),
            EffectKeyframe(7.0, {"center_x": 0.7, "width": 0.6}),
        ),
    )


def test_split_clip_splits_mask_effect_keyframes_and_preserves_boundary_values():
    editor = make_editor()
    clip = add_clip(editor)
    original_effect = _animated_mask_effect()
    # Install the animation as a single document edit so the split starts with a valid clip.
    editor._replace_clip(
        editor._track("video-1"),
        replace(editor._find_clip(clip.clip_id)[1], effects=(original_effect,)),
    )
    right = editor.split_clip(clip.clip_id, 8.0, right_clip_id="clip-right")
    left = editor._find_clip(clip.clip_id)[1]
    left_effect = left.effects[0]
    right_effect = right.effects[0]

    assert max(frame.time_seconds for frame in left_effect.keyframes) <= left.duration + 1e-6
    assert max(frame.time_seconds for frame in right_effect.keyframes) <= right.duration + 1e-6
    assert left_effect.parameter_at("center_x", left.duration) == pytest.approx(
        original_effect.parameter_at(3.0),
    )
    assert right_effect.parameter_at("center_x", 0.0) == pytest.approx(
        original_effect.parameter_at(3.0),
    )
    assert right_effect.parameter_at("center_x", 1.0) == pytest.approx(
        original_effect.parameter_at(4.0),
    )


def test_trim_clip_shifts_mask_keyframes_and_keeps_trim_start_snapshot():
    editor = make_editor()
    clip = add_clip(editor)
    original_effect = _animated_mask_effect()
    editor._replace_clip(
        editor._track("video-1"),
        replace(clip, effects=(original_effect,)),
    )

    trimmed = editor.trim_clip(clip.clip_id, 4.0, 8.0)
    effect = trimmed.effects[0]

    assert trimmed.duration == pytest.approx(4.0)
    assert effect.keyframes[0].time_seconds == pytest.approx(0.0)
    assert effect.parameter_at("center_x", 0.0) == pytest.approx(
        original_effect.parameter_at(2.0),
    )
    assert effect.parameter_at("center_x", 1.0) == pytest.approx(
        original_effect.parameter_at(3.0),
    )
    assert max(frame.time_seconds for frame in effect.keyframes) <= trimmed.duration + 1e-6


def test_speed_retime_remaps_mask_effect_keyframes_to_new_clip_time():
    editor = make_editor()
    clip = add_clip(editor)
    effect = _animated_mask_effect()
    editor._replace_clip(
        editor._track("video-1"),
        replace(clip, effects=(effect,)),
    )

    changed = editor.set_clip_speed(clip.clip_id, 2.0)
    remapped = changed.effects[0]

    assert changed.duration == pytest.approx(4.0)
    assert [frame.time_seconds for frame in remapped.keyframes] == pytest.approx(
        [0.5, 1.5, 2.5, 3.5],
    )
    assert remapped.parameter_at("center_x", 1.5) == pytest.approx(
        effect.parameter_at(3.0),
    )


@pytest.mark.parametrize("delta", [1.0, -1.0])
def test_roll_edit_keeps_mask_effect_keyframes_inside_both_clips(delta):
    editor = make_editor()
    left = add_clip(editor)
    right = editor.insert_clip(
        "video-1", "asset-1", 13.0, 10.0, 18.0, clip_id="clip-right",
    )
    left_effect = _animated_mask_effect("left-mask")
    right_effect = _animated_mask_effect("right-mask")
    editor._replace_clip(
        editor._track("video-1"),
        replace(left, effects=(left_effect,)),
    )
    editor._replace_clip(
        editor._track("video-1"),
        replace(right, effects=(right_effect,)),
    )

    updated_left, updated_right = editor.roll_edit(
        left.clip_id, right.clip_id, delta,
    )

    for updated in (updated_left, updated_right):
        effect = updated.effects[0]
        assert max(frame.time_seconds for frame in effect.keyframes) <= updated.duration + 1e-6
    if delta > 0:
        assert updated_right.effects[0].parameter_at("center_x", 0.0) == pytest.approx(
            right_effect.parameter_at(1.0),
        )
    else:
        assert [frame.time_seconds for frame in updated_right.effects[0].keyframes] == pytest.approx(
            [2.0, 4.0, 6.0, 8.0],
        )


def test_slip_clip_keeps_mask_keyframes_in_local_timeline_time():
    editor = make_editor()
    clip = add_clip(editor)
    effect = _animated_mask_effect()
    editor._replace_clip(
        editor._track("video-1"),
        replace(clip, effects=(effect,)),
    )

    slipped = editor.slip_clip(clip.clip_id, 1.0)

    assert slipped.source_start == pytest.approx(3.0)
    assert slipped.source_end == pytest.approx(11.0)
    assert slipped.effects[0].keyframes == effect.keyframes
    assert slipped.effects[0].parameter_at("center_x", 2.0) == pytest.approx(
        effect.parameter_at("center_x", 2.0),
    )


def test_split_and_trim_keep_future_only_mask_parameters_constant_until_first_keyframe():
    params = {
        "center_x": 0.5, "center_y": 0.5, "width": 0.8,
        "height": 0.8, "feather": 0.08, "invert": 0.0,
    }
    effect = TimelineEffect(
        "future-only-mask",
        "ellipse_mask",
        params,
        keyframes=(EffectKeyframe(5.0, {"center_x": 0.9}),),
    )

    split_editor = make_editor()
    split_clip = add_clip(split_editor)
    split_editor._replace_clip(
        split_editor._track("video-1"),
        replace(split_clip, effects=(effect,)),
    )
    right = split_editor.split_clip(split_clip.clip_id, 8.0, right_clip_id="split-right")
    left_effect = split_editor._find_clip(split_clip.clip_id)[1].effects[0]
    right_effect = right.effects[0]

    assert left_effect.keyframes == ()
    assert [frame.time_seconds for frame in right_effect.keyframes] == pytest.approx([2.0])
    assert right_effect.parameter_at("center_x", 1.0) == pytest.approx(0.5)
    assert right_effect.parameter_at("center_x", 2.0) == pytest.approx(0.9)

    trim_editor = make_editor()
    trim_clip = add_clip(trim_editor)
    trim_editor._replace_clip(
        trim_editor._track("video-1"),
        replace(trim_clip, effects=(effect,)),
    )
    trimmed = trim_editor.trim_clip(trim_clip.clip_id, 4.0, 8.0)
    trimmed_effect = trimmed.effects[0]

    assert [frame.time_seconds for frame in trimmed_effect.keyframes] == pytest.approx([3.0])
    assert trimmed_effect.parameter_at("center_x", 1.0) == pytest.approx(0.5)
    assert trimmed_effect.parameter_at("center_x", 3.0) == pytest.approx(0.9)
