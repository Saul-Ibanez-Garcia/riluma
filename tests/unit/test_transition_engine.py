from __future__ import annotations

import pytest

import transition_engine as transitions


def _descriptor(focus_x: float, motion_x: float = 0.0) -> dict:
    frame = {
        "red": 0.4, "green": 0.5, "blue": 0.6,
        "brightness": 0.5, "edge_density": 0.2,
        "focus_x": focus_x, "focus_y": 0.5,
    }
    return {
        **frame,
        "start": dict(frame),
        "end": dict(frame),
        "motion_x": motion_x,
        "motion_y": 0.0,
        "motion_strength": abs(motion_x),
        "scene_cut_count": 0,
    }


def test_transition_direction_uses_motion_when_focus_shift_is_negligible() -> None:
    direction, filter_name = transitions._transition_direction_and_filter(
        "whip_pan",
        {"motion_x": 0.12},
        {"motion_x": 0.08},
        {"focus_x": 0.5},
        {"focus_x": 0.51},
        transitions._TRANSITIONS["whip_pan"],
    )
    assert direction == "left"
    assert filter_name == "smoothleft"


def test_automatic_transition_plan_creates_one_transition_per_boundary(monkeypatch) -> None:
    monkeypatch.setattr(transitions, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    descriptors = [_descriptor(0.25), _descriptor(0.7, -0.15), _descriptor(0.4, 0.1)]
    plan = [
        {"path": f"clip-{index}.mp4", "take": 4.0}
        for index in range(3)
    ]
    logs: list[str] = []

    result = transitions.plan_automatic_transitions(
        plan,
        narration_words=[],
        music_path=None,
        duration=10.0,
        fps=30,
        log=logs.append,
        music_beats=[],
        descriptor_fn=lambda item, *_args: descriptors[int(item["path"].split("-")[1].split(".")[0])],
    )

    assert len(result["transitions"]) == 2
    assert len(result["clips"]) == 3
    assert sum(result["counts"].values()) == 2
    assert result["music_beats"] == []
    assert all(item["duration"] > 0 for item in result["transitions"])
    assert result["transitions"][0]["type"] != result["transitions"][1]["type"]
    assert any("transiciones seleccionadas" in item for item in logs)


def test_automatic_transition_plan_handles_empty_montage() -> None:
    result = transitions.plan_automatic_transitions(
        [], [], None, 5.0, 30, lambda _message: None, music_beats=[],
    )
    assert result["transitions"] == []
    assert result["clips"] == []
    assert result["music_beats"] == []
    assert result["narration"]["events"] == []


def test_subject_tracker_receives_motion_profile_for_adaptive_sampling(monkeypatch) -> None:
    monkeypatch.setattr(transitions, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    captured = {}
    plan = [{"path": "fast.mp4", "take": 4.0}]

    def tracker(tracking_plan, _log, _cancel, **_kwargs):
        captured["plan"] = tracking_plan
        return [None] * len(tracking_plan)

    result = transitions.plan_automatic_transitions(
        plan,
        narration_words=[],
        music_path=None,
        duration=4.0,
        fps=30,
        log=lambda _message: None,
        music_beats=[],
        descriptor_fn=lambda _item, *_args: {
            **_descriptor(0.5, 0.72),
            "motion_strength": 0.72,
            "motion_energy": 0.51,
            "start_motion_strength": 0.22,
            "end_motion_strength": 0.83,
        },
        subject_tracking=True,
        subject_tracker_fn=tracker,
    )
    assert captured["plan"][0]["motion_strength"] == pytest.approx(0.72)
    assert captured["plan"][0]["motion_energy"] == pytest.approx(0.51)
    assert captured["plan"][0]["end_motion_strength"] == pytest.approx(0.83)
    assert result["subject_tracks"] == [None]


def test_narration_analysis_extracts_revelations_phrases_pauses_and_emphasis() -> None:
    result = transitions.analyze_narration([
        {"start": 0.0, "end": 0.2, "word": "¡ATENCIÓN!"},
        {"start": 0.8, "end": 1.0, "word": "descubre"},
        {"start": 1.1, "end": 1.4, "word": "el secreto."},
        None,
        {"start": "bad", "end": 4, "word": "omitida"},
    ], 5.0)
    kinds = {item["kind"] for item in result["events"]}
    assert {"spoken_emphasis", "revelation", "sentence_end", "pause"} <= kinds
    assert result["word_count"] == 3
    assert result["duration"] == 5.0
    assert result["revelations"] == [0.8]


def test_shot_duration_is_bounded_and_responds_to_narration_and_beats() -> None:
    assert 2.0 <= transitions.recommend_shot_duration({"word_count": 0}) <= 6.2
    fast_narration = {
        "word_count": 80, "words_per_second": 4.0,
        "phrase_ends": [1, 2, 3, 4], "active_span": 20,
    }
    result = transitions.recommend_shot_duration(fast_narration, 20, [index * 0.5 for index in range(12)])
    assert 2.0 <= result <= 6.2


def test_frame_descriptor_rejects_invalid_input_and_describes_uniform_frame() -> None:
    import pytest

    with pytest.raises(ValueError, match="Fotograma incompleto"):
        transitions._describe_frame(b"short")
    frame = bytes((120, 120, 120)) * (transitions._FRAME_WIDTH * transitions._FRAME_HEIGHT)
    descriptor = transitions._describe_frame(frame)
    assert descriptor["brightness"] == pytest.approx(120 / 255, abs=0.01)
    assert descriptor["contrast"] == pytest.approx(0.0, abs=0.001)
    assert descriptor["focus_x"] == pytest.approx(0.5, abs=0.01)
    assert descriptor["focus_y"] == pytest.approx(0.5, abs=0.01)


def test_video_segment_uses_cache_and_falls_back_on_decode_failure(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace
    import transition_engine as engine

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    frame = bytes((30, 90, 180)) * (engine._FRAME_WIDTH * engine._FRAME_HEIGHT)
    payload = frame * 3
    calls = []

    def run(*args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout=payload, stderr=b"")

    monkeypatch.setattr(engine.subprocess, "run", run)
    monkeypatch.setattr(engine, "_detect_scene_boundaries", lambda *_args, **_kwargs: [0.5, 1.0])
    engine._DESCRIPTOR_CACHE.clear()
    item = {"path": str(video), "start": 0.0, "take": 3.0, "source_duration": 5.0}
    first = engine._analyze_video_segment(item, "/usr/bin/ffmpeg", lambda _message: None)
    second = engine._analyze_video_segment(item, "/usr/bin/ffmpeg", lambda _message: None)
    assert first["sample_count"] == 3
    assert first["scene_cut_count"] == 2
    assert second == first
    assert len(calls) == 1

    engine._DESCRIPTOR_CACHE.clear()
    logs = []
    monkeypatch.setattr(engine.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stdout=b"", stderr=b"decoder error"))
    fallback = engine._analyze_video_segment(item, "/usr/bin/ffmpeg", logs.append)
    assert fallback["sample_count"] == 1
    assert any("análisis visual simplificado" in message for message in logs)



def test_frame_motion_energy_distinguishes_static_and_changed_frames() -> None:
    static = bytes((80, 100, 120)) * (transitions._FRAME_WIDTH * transitions._FRAME_HEIGHT)
    changed = bytes((230, 30, 10)) * (transitions._FRAME_WIDTH * transitions._FRAME_HEIGHT)

    assert transitions._frame_motion_energy(static, static) == 0.0
    assert transitions._frame_motion_energy(static, changed) > 0.3


def test_boundary_motion_reduces_flash_glitch_and_whip_effects() -> None:
    scores = {
        "jump_cut": 0.2, "zoom_punch": 0.3, "whip_pan": 0.9,
        "flash_cut": 0.8, "match_cut": 0.2, "object_wipe": 0.4,
        "glitch": 0.7, "speed_ramp": 0.8,
    }

    calm = transitions._adjust_transition_scores_for_boundary_motion(scores, 0.0, 0.0)
    active = transitions._adjust_transition_scores_for_boundary_motion(scores, 0.9, 0.0)

    assert calm == scores
    assert active["flash_cut"] < scores["flash_cut"]
    assert active["glitch"] < scores["glitch"]
    assert active["whip_pan"] < scores["whip_pan"]
    assert active["jump_cut"] > scores["jump_cut"]


def test_clip_effects_track_saliency_around_semantic_focus() -> None:
    plan = [{"semantic_focus": {"x": 0.5, "y": 0.5, "source": "clip_region"}}]
    descriptor = {
        "focus_x": 0.5, "focus_y": 0.5, "motion_strength": 0.1, "motion_energy": 0.05,
        "start": {"focus_x": 0.2, "focus_y": 0.4},
        "end": {"focus_x": 0.8, "focus_y": 0.6},
    }
    result = transitions._build_clip_effects(plan, [descriptor], [])[0]

    assert result["focus_x"] < 0.5 < result["focus_x_end"]
    assert result["focus_y"] < result["focus_y_end"]
    assert result["focus_source"] == "clip_region"

def test_music_beat_analysis_handles_missing_tools_errors_and_pulses(tmp_path, monkeypatch) -> None:
    from array import array
    from types import SimpleNamespace
    import transition_engine as engine
    import pytest

    assert engine.analyze_music_beats(None, 10, lambda _message: None) == []
    assert engine.analyze_music_beats(tmp_path / "missing.wav", 10, lambda _message: None, ffmpeg="ffmpeg") == []
    music = tmp_path / "music.wav"
    music.write_bytes(b"audio")
    assert engine.analyze_music_beats(music, 0.2, lambda _message: None, ffmpeg="ffmpeg") == []
    monkeypatch.setattr(engine, "_check_cancel", lambda _event: None)
    monkeypatch.setattr(engine.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stdout=b"", stderr=b""))
    assert engine.analyze_music_beats(music, 4.0, lambda _message: None, ffmpeg="ffmpeg") == []

    sample_rate = 4000
    window = int(sample_rate * 0.09)
    samples = array("h", [0] * (window * 45))
    for index in range(3, len(samples) // window, 5):
        start = index * window
        for position in range(start, min(len(samples), start + window)):
            samples[position] = 20000
    monkeypatch.setattr(engine.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=samples.tobytes(), stderr=b""))
    logs = []
    beats = engine.analyze_music_beats(music, 4.0, logs.append, ffmpeg="ffmpeg")
    assert beats
    assert all(right - left >= 0.24 for left, right in zip(beats, beats[1:]))
    assert "ataques rítmicos" in logs[-1]

    monkeypatch.setattr(engine.subprocess, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(engine.subprocess.TimeoutExpired("ffmpeg", 10)))
    assert engine.analyze_music_beats(music, 4.0, logs.append, ffmpeg="ffmpeg") == []
    assert any("no se pudo analizar el ritmo" in message for message in logs)


def test_transition_graph_and_clip_filters_cover_single_and_multiple_segments() -> None:
    import pytest

    graph, duration = transitions.build_transition_graph([2.0], [])
    assert graph == "[0:v]format=yuv420p[vout]"
    assert duration == 2.0
    with pytest.raises(ValueError, match="exactamente una transición"):
        transitions.build_transition_graph([2.0, 2.0], [])
    graph, duration = transitions.build_transition_graph(
        [3.0, 4.0], [{"duration": 0.5, "ffmpeg_transition": "fade"}],
    )
    assert "xfade=transition=fade" in graph
    assert duration == 6.5

    assert transitions.build_clip_effect_filter({}, 2.0, 360, 640, 30) == "trim=duration=2.0000,setpts=PTS-STARTPTS"
    speed_glitch = transitions.build_clip_effect_filter(
        {"speed_ramp": True, "camera_motion": "pan_left", "glitch_entry": True, "intensity": 0.7},
        3.0, 360, 640, 30,
    )
    assert "setpts=" in speed_glitch and "zoompan" in speed_glitch and "noise=" in speed_glitch
    assert "trim=duration=3.0000" in speed_glitch


def test_transition_selection_and_reasoning_avoid_repetition() -> None:
    scores = {key: 1.0 for key in transitions._TRANSITIONS}
    selected = transitions._select_effect(scores, [("glitch", 1.0)], 2.0)
    assert selected != "glitch"
    reason = transitions._transition_reason(
        "match_cut", {"kind": "revelation"}, {"strength": 0.7}, 0.9, 0.1,
    )
    assert "revelación" in reason
    assert "ataque musical" in reason
    assert "continuidad" in reason


def test_transition_plan_uses_fallback_descriptors_without_ffmpeg(monkeypatch) -> None:
    monkeypatch.setattr(transitions, "find_ffmpeg", lambda: None)
    log_messages = []
    result = transitions.plan_automatic_transitions(
        [{"path": "one.mp4", "take": 4.0}, {"path": "two.mp4", "take": 5.0}],
        [{"start": 1.0, "end": 1.2, "word": "descubre"}], None, 9.0, 30,
        log_messages.append, music_beats=[2.0],
    )
    assert len(result["transitions"]) == 1
    assert len(result["clips"]) == 2
    assert result["music_beats"] == [2.0]
    assert any("transiciones seleccionadas" in message for message in log_messages)


def test_reused_source_segments_get_a_short_continuity_cut(tmp_path) -> None:
    source = tmp_path / "same-source.mp4"
    plan = [
        {"path": source, "start": 0.0, "take": 4.25},
        {"path": source, "start": 4.0, "take": 4.0},
    ]
    descriptors = [_descriptor(0.5), _descriptor(0.52)]

    transition, _center = transitions._build_transition_record(
        0, plan, descriptors,
        transitions.analyze_narration([], 8.0), [], [], 4.0, 30,
    )

    assert transition["type"] == "jump_cut"
    assert transition["same_source"] is True
    assert transition["duration"] <= 0.05
    assert "misma fuente" in transition["reason"]


def test_automatic_plan_integrates_subject_tracker_when_enabled(monkeypatch) -> None:
    monkeypatch.setattr(transitions, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    descriptor = _descriptor(0.5)
    calls = []

    def tracker(plan, log, cancel_event, *, model_dir, ffmpeg):
        calls.append((len(plan), model_dir, ffmpeg))
        return [{"start": (0.2, 0.5), "middle": (0.5, 0.5), "end": (0.8, 0.5),
                 "label": "person", "confidence": 0.9} for _ in plan]

    result = transitions.plan_automatic_transitions(
        [{"path": "clip.mp4", "take": 3.0}], [], None, 3.0, 30,
        lambda _message: None, music_beats=[], descriptor_fn=lambda *_args: descriptor,
        subject_tracking=True, subject_model_path="/models/yolos", subject_tracker_fn=tracker,
    )

    assert calls == [(1, "/models/yolos", "/usr/bin/ffmpeg")]
    assert result["clips"][0]["tracked_subject"] == "person"
    assert result["clips"][0]["focus_source"] == "yolos:person"


def test_directional_continuity_distinguishes_aligned_and_opposed_motion() -> None:
    aligned = transitions._directional_continuity(
        {"motion_x": 0.2, "motion_y": 0.1},
        {"motion_x": 0.3, "motion_y": 0.15},
    )
    opposed = transitions._directional_continuity(
        {"motion_x": 0.2, "motion_y": 0.0},
        {"motion_x": -0.2, "motion_y": 0.0},
    )
    unknown = transitions._directional_continuity(
        {"motion_x": 0.0, "motion_y": 0.0},
        {"motion_x": 0.3, "motion_y": 0.0},
    )
    assert aligned == pytest.approx(1.0)
    assert opposed == pytest.approx(0.0)
    assert unknown == pytest.approx(0.5)


def test_directional_continuity_biases_toward_clean_match_cuts() -> None:
    scores = {
        "jump_cut": 0.2, "zoom_punch": 0.3, "whip_pan": 0.8,
        "flash_cut": 0.6, "match_cut": 0.2, "object_wipe": 0.4,
        "glitch": 0.7, "speed_ramp": 0.5,
    }
    aligned = transitions._adjust_scores_for_directional_continuity(scores, 1.0)
    opposed = transitions._adjust_scores_for_directional_continuity(scores, 0.0)
    assert aligned["match_cut"] > scores["match_cut"]
    assert aligned["glitch"] < scores["glitch"]
    assert opposed["jump_cut"] > scores["jump_cut"]
    assert opposed["whip_pan"] < scores["whip_pan"]


def test_montage_cut_alignment_moves_boundary_to_sentence_end_and_preserves_total() -> None:
    plan = [
        {"path": "/media/first.mp4", "start": 0.0, "take": 2.0, "source_duration": 4.0, "trim_end": 4.0},
        {"path": "/media/second.mp4", "start": 0.0, "take": 3.0, "source_duration": 5.0, "trim_end": 5.0},
    ]
    original_total = sum(item["take"] for item in plan)
    result = transitions.align_montage_cuts_to_audio(
        plan,
        [{"start": 1.75, "end": 2.0, "word": "termina."}],
        [], 30, lambda _message: None,
    )
    assert result["adjusted"] == 1
    assert plan[0]["take"] > 2.0
    assert plan[1]["take"] < 3.0
    assert sum(item["take"] for item in plan) == pytest.approx(original_total)


def test_montage_cut_alignment_uses_music_beat_when_no_speech_event_is_near() -> None:
    plan = [
        {"path": "/media/first.mp4", "start": 0.0, "take": 2.0, "source_duration": 4.0, "trim_end": 4.0},
        {"path": "/media/second.mp4", "start": 0.0, "take": 3.0, "source_duration": 5.0, "trim_end": 5.0},
    ]
    result = transitions.align_montage_cuts_to_audio(
        plan, [], [2.0], 30, lambda _message: None,
    )
    assert result["adjusted"] == 1
    assert plan[0]["take"] > 2.0
    assert plan[1]["take"] < 3.0


def test_montage_cut_alignment_skips_same_source_and_unsafe_extensions() -> None:
    same_source = [
        {"path": "/media/same.mp4", "start": 0.0, "take": 2.0, "source_duration": 5.0, "trim_end": 5.0},
        {"path": "/media/same.mp4", "start": 2.0, "take": 2.0, "source_duration": 5.0, "trim_end": 5.0},
    ]
    result = transitions.align_montage_cuts_to_audio(
        same_source, [{"start": 1.75, "end": 2.0, "word": "termina."}], [], 30,
        lambda _message: None,
    )
    assert result["adjusted"] == 0
    assert same_source[0]["take"] == 2.0
    assert same_source[1]["take"] == 2.0

    no_room = [
        {"path": "/media/first.mp4", "start": 0.0, "take": 2.0, "source_duration": 2.0, "trim_end": 2.0},
        {"path": "/media/second.mp4", "start": 0.0, "take": 3.0, "source_duration": 3.0, "trim_end": 3.0},
    ]
    result = transitions.align_montage_cuts_to_audio(
        no_room, [{"start": 1.75, "end": 2.0, "word": "termina."}], [], 30,
        lambda _message: None,
    )
    assert result["adjusted"] == 0


def test_clip_effects_include_conservative_cinematic_color_matching() -> None:
    plan = [{"path": "dark.mp4"}, {"path": "normal.mp4"}, {"path": "normal2.mp4"}]
    descriptors = [
        {"brightness": 0.22, "contrast": 0.10, "saturation": 0.12, "sample_count": 3,
         "focus_x": 0.5, "focus_y": 0.5},
        {"brightness": 0.49, "contrast": 0.22, "saturation": 0.34, "sample_count": 3,
         "focus_x": 0.5, "focus_y": 0.5},
        {"brightness": 0.50, "contrast": 0.23, "saturation": 0.35, "sample_count": 3,
         "focus_x": 0.5, "focus_y": 0.5},
    ]
    effects = transitions._build_clip_effects(plan, descriptors, [{"type": "jump_cut", "intensity": 0.2}, {"type": "jump_cut", "intensity": 0.2}])
    assert len(effects) == 3
    assert effects[0]["color_grade"]["matched"] is True
    assert effects[0]["color_grade"]["brightness"] > 0
    assert effects[1]["color_grade"]["matched"] is False


def test_action_continuity_annotation_softens_flashy_transition_on_direction_change():
    from transition_engine import _annotate_action_continuity

    transitions = [{
        "type": "flash_cut", "intensity": 0.9,
        "reason": "transición por cambio visual",
    }]
    tracks = [
        {"action_story": {"direction": "right", "confidence": 0.9, "subject_category": "person"}},
        {"action_story": {"direction": "left", "confidence": 0.9, "subject_category": "person"}},
    ]
    result = _annotate_action_continuity(transitions, tracks)
    assert result[0]["action_continuity"] == "direction_change"
    assert result[0]["intensity"] == 0.56
    assert "cambio de dirección" in result[0]["reason"]


def test_action_continuity_preserves_transition_on_matching_motion():
    from transition_engine import _annotate_action_continuity

    transitions = [{"type": "whip_pan", "intensity": 0.8, "reason": "movimiento"}]
    tracks = [
        {"action_story": {"direction": "right", "confidence": 0.9, "subject_category": "car"}},
        {"action_story": {"direction": "right", "confidence": 0.8, "subject_category": "car"}},
    ]
    result = _annotate_action_continuity(transitions, tracks)
    assert result[0]["action_continuity"] == "matching_direction"
    assert result[0]["intensity"] == 0.8
    assert "movimiento compatible" in result[0]["reason"]


def test_music_rhythm_summary_estimates_stable_tempo_and_rejects_bad_values() -> None:
    profile = transitions.summarize_music_rhythm(
        [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, float('nan'), 'bad'], duration=3.0,
    )
    assert profile['status'] == 'estimated'
    assert profile['estimated_bpm'] == pytest.approx(120.0)
    assert profile['confidence'] == pytest.approx(1.0)
    assert len(profile['grid']) == 7
    assert profile['downbeats'][0] == 0.0


def test_music_rhythm_summary_does_not_invent_tempo_from_sparse_beats() -> None:
    profile = transitions.summarize_music_rhythm([0.1, 0.8, 2.4])
    assert profile['status'] == 'insufficient_data'
    assert profile['estimated_bpm'] is None
    assert profile['grid'] == []


def test_cut_alignment_ignores_malformed_music_timestamps() -> None:
    plan = [
        {'path': 'first.mp4', 'take': 3.0, 'start': 0.0, 'source_duration': 5.0, 'trim_end': 5.0},
        {'path': 'second.mp4', 'take': 3.0, 'start': 0.0, 'source_duration': 5.0, 'trim_end': 5.0},
    ]
    result = transitions.align_montage_cuts_to_audio(
        plan, [], [0.0, 0.5, 1.0, 1.5, 2.0, 'bad', None, float('nan')], 30,
        lambda _message: None,
    )
    assert result['rhythm']['status'] == 'estimated'
    assert result['music_sync']['status'] == 'measured'
    assert result['music_sync']['measured_cut_count'] == 1
    assert result['music_sync']['mean_error_after_seconds'] <= result['music_sync']['mean_error_before_seconds']


def test_action_progression_replaces_flashy_effect_when_same_action_continues() -> None:
    transitions_plan = [{
        "type": "glitch", "ffmpeg_transition": "pixelize",
        "duration": 0.14, "intensity": 0.9, "reason": "golpe musical",
    }]
    tracks = [
        {"action_story": {
            "action": "moving_horizontally", "direction": "right",
            "confidence": 0.9, "subject_category": "person",
            "alignment": "supported",
        }},
        {"action_story": {
            "action": "moving_horizontally", "direction": "right",
            "confidence": 0.85, "subject_category": "person",
            "alignment": "supported",
        }},
    ]
    story_plan = [
        {"story_role": "development"},
        {"story_role": "development"},
    ]

    result = transitions._annotate_action_continuity(
        transitions_plan, tracks, montage_plan=story_plan,
    )

    assert result[0]["action_progression"] == "action_continues"
    assert result[0]["action_continuity"] == "matching_direction"
    assert result[0]["visual_continuation"] == "carry_motion_direction"
    assert result[0]["type"] == "jump_cut"
    assert result[0]["ffmpeg_transition"] == "fade"
    assert result[0]["duration"] == pytest.approx(0.14)
    assert result[0]["intensity"] <= 0.62
    assert result[0]["story_role_transition"] == "development_to_development"


def test_action_continuation_preserves_directional_whip_pan() -> None:
    transitions_plan = [{
        "type": "whip_pan", "ffmpeg_transition": "smoothleft",
        "duration": 0.23, "intensity": 0.8, "reason": "movimiento",
    }]
    tracks = [
        {"action_story": {
            "action": "moving_horizontally", "direction": "right",
            "confidence": 0.9, "subject_category": "car",
            "alignment": "supported",
        }},
        {"action_story": {
            "action": "moving_horizontally", "direction": "right",
            "confidence": 0.9, "subject_category": "car",
            "alignment": "supported",
        }},
    ]

    result = transitions._annotate_action_continuity(transitions_plan, tracks)

    assert result[0]["action_progression"] == "action_continues"
    assert result[0]["type"] == "whip_pan"
    assert result[0]["intensity"] == 0.8


def test_action_resolution_uses_a_short_clean_cut_and_hold_guidance() -> None:
    transitions_plan = [{
        "type": "flash_cut", "ffmpeg_transition": "fadewhite",
        "duration": 0.12, "intensity": 0.95, "reason": "revelación",
    }]
    tracks = [
        {"action_story": {
            "action": "approaching", "direction": "toward_camera",
            "confidence": 0.9, "subject_category": "person",
            "alignment": "supported",
        }},
        {"action_story": {
            "action": "stationary", "direction": "center",
            "confidence": 0.9, "subject_category": "person",
            "alignment": "not_specified",
        }},
    ]

    result = transitions._annotate_action_continuity(transitions_plan, tracks)

    assert result[0]["action_progression"] == "action_resolves"
    assert result[0]["visual_continuation"] == "hold_on_action_resolution"
    assert result[0]["type"] == "jump_cut"
    assert result[0]["intensity"] <= 0.44


def test_narration_action_conflict_recommends_review_without_rewriting_transition() -> None:
    transitions_plan = [{
        "type": "flash_cut", "ffmpeg_transition": "fadewhite",
        "duration": 0.12, "intensity": 0.9, "reason": "impacto musical",
    }]
    tracks = [
        {"action_story": {
            "action": "stationary", "direction": "center",
            "confidence": 0.9, "subject_category": "person",
            "alignment": "not_supported",
        }},
        {"action_story": {
            "action": "stationary", "direction": "center",
            "confidence": 0.9, "subject_category": "person",
            "alignment": "supported",
        }},
    ]

    result = transitions._annotate_action_continuity(transitions_plan, tracks)

    assert result[0]["action_progression"] == "narration_conflict"
    assert result[0]["action_review_recommended"] is True
    assert result[0]["type"] == "flash_cut"
    assert "revisar correspondencia" in result[0]["reason"]


def test_clip_effects_expose_story_role_and_visual_continuation_guidance() -> None:
    plan = [
        {"path": "one.mp4", "story_role": "hook"},
        {"path": "two.mp4", "story_role": "development"},
    ]
    descriptors = [_descriptor(0.5), _descriptor(0.5)]
    transitions_plan = [{
        "type": "jump_cut", "intensity": 0.4,
        "action_progression": "action_continues",
        "visual_continuation": "carry_motion_direction",
        "action_review_recommended": False,
    }]
    tracks = [
        {"action_story": {"action": "moving_horizontally", "direction": "right"}},
        {"action_story": {"action": "moving_horizontally", "direction": "right"}},
    ]

    clips = transitions._build_clip_effects(plan, descriptors, transitions_plan, tracks)

    assert clips[0]["story_role"] == "hook"
    assert clips[1]["story_role"] == "development"
    assert clips[1]["action_progression"] == "action_continues"
    assert clips[1]["visual_continuation"] == "carry_motion_direction"
    assert clips[1]["action_review_recommended"] is False


def test_action_progression_summary_counts_guidance_and_review_flags() -> None:
    from action_story_director import summarize_action_continuity

    summary = summarize_action_continuity([
        {
            "action_continuity": "matching_direction",
            "action_continuity_score": 0.82,
            "action_progression": "action_continues",
            "action_progression_score": 0.86,
            "visual_continuation": "carry_motion_direction",
        },
        {
            "action_continuity": "direction_change",
            "action_continuity_score": 0.22,
            "action_progression": "direction_reversal",
            "action_progression_score": 0.28,
            "visual_continuation": "clean_cut_for_direction_change",
            "action_review_recommended": True,
        },
        {
            "action_continuity": "not_measurable",
            "action_continuity_score": None,
            "action_progression": "not_measurable",
            "action_progression_score": None,
        },
    ])

    assert summary["measured_boundary_count"] == 2
    assert summary["action_progression_count"] == 2
    assert summary["action_progression_coverage_ratio"] == pytest.approx(0.667)
    assert summary["action_progression_counts"]["action_continues"] == 1
    assert summary["action_progression_counts"]["direction_reversal"] == 1
    assert summary["visual_continuation_guidance_counts"]["carry_motion_direction"] == 1
    assert summary["review_recommended_count"] == 1


def test_action_continuity_settles_visual_effect_for_payoff_scene() -> None:
    transitions_plan = [{
        "type": "glitch", "ffmpeg_transition": "pixelize",
        "duration": 0.14, "intensity": 0.9, "reason": "ataque musical",
    }]
    tracks = [
        {"action_story": {
            "action": "moving_horizontally", "direction": "right",
            "confidence": 0.9, "subject_category": "person",
            "alignment": "supported",
        }},
        {"action_story": {
            "action": "moving_horizontally", "direction": "right",
            "confidence": 0.9, "subject_category": "person",
            "alignment": "supported",
        }},
    ]

    result = transitions._annotate_action_continuity(
        transitions_plan,
        tracks,
        montage_plan=[
            {"story_role": "development"},
            {"story_role": "payoff"},
        ],
    )

    assert result[0]["action_progression"] == "action_continues"
    assert result[0]["visual_continuation"] == "settle_for_story_payoff"
    assert result[0]["story_role_transition"] == "development_to_payoff"
    assert result[0]["type"] == "jump_cut"
    assert result[0]["intensity"] <= 0.48


def test_sequence_subject_relation_overrides_same_category_false_continuity() -> None:
    transitions_plan = [{
        "type": "flash_cut", "ffmpeg_transition": "fadewhite",
        "duration": 0.12, "intensity": 0.9, "reason": "golpe musical",
    }]
    same_category_tracks = [
        {"action_story": {
            "action": "moving_horizontally", "direction": "right",
            "confidence": 0.9, "subject_category": "person",
            "alignment": "supported",
        }},
        {"action_story": {
            "action": "moving_horizontally", "direction": "right",
            "confidence": 0.9, "subject_category": "person",
            "alignment": "supported",
        }},
    ]
    sequence = {
        "boundaries": [{
            "subject_relation": "different_appearance_candidate",
            "perspective_transition": "new_subject",
            "perspective_guidance": "establish_new_subject",
            "sequence_action_progression": "not_measurable",
            "review_recommended": False,
        }],
    }

    result = transitions._annotate_action_continuity(
        transitions_plan, same_category_tracks, action_sequence=sequence,
    )

    assert result[0]["action_continuity"] == "matching_direction"
    assert result[0]["action_progression"] == "subject_change"
    assert result[0]["sequence_appearance_relation"] == "different_appearance_candidate"
    assert result[0]["sequence_perspective_transition"] == "new_subject"


def test_sequence_perspective_guidance_reaches_clip_effects() -> None:
    plan = [
        {"path": "first.mp4", "story_role": "development"},
        {"path": "second.mp4", "story_role": "payoff"},
    ]
    descriptors = [_descriptor(0.5), _descriptor(0.5)]
    tracks = [
        {"action_story": {"action": "moving_horizontally", "direction": "right"}},
        {"action_story": {"action": "moving_horizontally", "direction": "right"}},
    ]
    transitions_plan = [{
        "type": "jump_cut", "intensity": 0.3,
        "action_progression": "action_continues",
        "visual_continuation": "settle_for_story_payoff",
        "action_review_recommended": False,
    }]
    sequence = {
        "scene_annotations": [
            {
                "sequence_subject_id": "sequence-subject-1",
                "subject_match_status": "new_subject",
                "subject_appearance_index": 1,
                "perspective_transition": "not_measurable",
                "perspective_guidance": "establish_subject_perspective",
                "sequence_action_progression": "not_measurable",
            },
            {
                "sequence_subject_id": "sequence-subject-1",
                "subject_match_status": "matched",
                "subject_appearance_index": 2,
                "perspective_transition": "progressive_tightening",
                "perspective_guidance": "vary_subject_scale_if_coverage_allows",
                "sequence_action_progression": "action_continues",
                "sequence_visual_guidance": "carry_motion_direction",
                "review_recommended": True,
            },
        ],
    }

    clips = transitions._build_clip_effects(
        plan, descriptors, transitions_plan, tracks, sequence,
    )

    assert clips[0]["sequence_subject_id"] == "sequence-subject-1"
    assert clips[1]["subject_match_status"] == "matched"
    assert clips[1]["perspective_transition"] == "progressive_tightening"
    assert clips[1]["perspective_guidance"] == "vary_subject_scale_if_coverage_allows"
    assert clips[1]["sequence_review_recommended"] is True


def test_automatic_transition_plan_returns_sequence_wide_analysis(monkeypatch) -> None:
    monkeypatch.setattr(transitions, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    signature = [1.0] + [0.0] * 7 + [0.0, 1.0, 0.0, 0.0] + [0.0, 0.0, 1.0, 0.0]
    plan = [
        {"path": "first.mp4", "take": 2.0, "story_role": "development"},
        {"path": "second.mp4", "take": 2.0, "story_role": "payoff"},
    ]

    def tracker(items, *_args, **_kwargs):
        return [
            {
                "label": "person", "confidence": 0.9,
                "appearance_signature": signature,
                "appearance_confidence": 0.9,
                "action_story": {
                    "action": "moving_horizontally", "direction": "right",
                    "confidence": 0.9, "subject_category": "person",
                    "alignment": "supported",
                },
                "composition": {"shot_scale": "medium", "lead_room": "right"},
            }
            for _item in items
        ]

    result = transitions.plan_automatic_transitions(
        plan, [], None, 4.0, 30, lambda _message: None, music_beats=[],
        descriptor_fn=lambda *_args: _descriptor(0.5),
        subject_tracking=True, subject_tracker_fn=tracker,
    )

    assert result["action_sequence"]["scene_count"] == 2
    assert result["action_sequence"]["same_appearance_candidate_boundary_count"] == 1
    assert result["transitions"][0]["sequence_appearance_relation"] == "same_appearance_candidate"
    assert result["clips"][1]["subject_match_status"] == "matched"





def test_action_progression_stays_unmeasurable_without_visual_subject_link() -> None:
    transitions_plan = [{
        "type": "jump_cut", "ffmpeg_transition": "fade",
        "duration": 0.045, "intensity": 0.4, "reason": "corte visual",
    }]
    tracks = [
        {"action_story": {
            "action": "moving_horizontally", "direction": "right",
            "confidence": 0.9, "subject_category": "person",
        }},
        {"action_story": {
            "action": "moving_horizontally", "direction": "right",
            "confidence": 0.9, "subject_category": "person",
        }},
    ]

    result = transitions._annotate_action_continuity(
        transitions_plan,
        tracks,
        action_sequence={"boundaries": [{"subject_relation": "not_measurable"}]},
    )

    assert result[0]["action_continuity"] == "matching_direction"
    assert result[0]["action_progression"] == "not_measurable"
    assert result[0]["sequence_appearance_relation"] == "not_measurable"
    assert result[0]["visual_continuation"] == "neutral_transition"


def test_automatic_plan_builds_non_destructive_cinematic_coverage_proposal(monkeypatch) -> None:
    monkeypatch.setattr(transitions, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
    signature = [1.0] + [0.0] * 7 + [0.0, 1.0, 0.0, 0.0] + [0.0, 0.0, 1.0, 0.0]
    alternative_signature = [0.92, 0.08] + [0.0] * 6 + [0.0, 1.0, 0.0, 0.0] + [0.0, 0.0, 1.0, 0.0]
    alternative = {
        "path": "alternative-close-up.mp4",
        "start": 1.0,
        "take": 2.0,
        "semantic_match_score": 0.46,
        "semantic_visual_quality": 0.9,
    }
    plan = [{
        "path": "selected-wide.mp4",
        "take": 2.0,
        "story_role": "payoff",
        "semantic_match_threshold": 0.25,
        "semantic_text": "detalle de la acción",
        "_repair_alternatives": [alternative],
    }]
    tracking_calls = []

    def tracker(items, *_args, **_kwargs):
        entries = list(items)
        tracking_calls.append(entries)
        candidate_mode = bool(entries and "_coverage_scene_index" in entries[0])
        return [
            {
                "label": "person",
                "confidence": 0.9,
                "appearance_signature": alternative_signature if candidate_mode else signature,
                "appearance_confidence": 0.9,
                "action_story": {
                    "action": "moving_horizontally",
                    "direction": "right",
                    "confidence": 0.9,
                    "subject_category": "person",
                    "alignment": "supported",
                },
                "composition": {
                    "shot_scale": "close" if candidate_mode else "wide",
                    "lead_room": "right",
                    "confidence": 0.9,
                },
            }
            for _entry in entries
        ]

    result = transitions.plan_automatic_transitions(
        plan, [], None, 2.0, 30, lambda _message: None,
        music_beats=[],
        descriptor_fn=lambda *_args: _descriptor(0.5),
        subject_tracking=True,
        subject_tracker_fn=tracker,
    )

    coverage = result["cinematic_coverage"]
    assert len(tracking_calls) == 2
    assert coverage["coverage_proposal_count"] == 1
    assert coverage["proposals"][0]["proposed_scale"] == "close"
    assert result["clips"][0]["coverage_suggestions"][0]["automatic_replacement"] is False
    assert result["clips"][0]["composition"]["shot_scale"] == "wide"
    assert plan[0]["path"] == "selected-wide.mp4"
