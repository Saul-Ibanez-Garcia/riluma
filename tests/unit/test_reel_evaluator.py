from __future__ import annotations

import json
from pathlib import Path

import pytest

import reel_evaluator


def _metrics(stamp: float, brightness: float, contrast: float, detail: float, hash_value: int) -> dict:
    return {
        "time": stamp,
        "brightness": brightness,
        "contrast": contrast,
        "detail": detail,
        "dark_ratio": 0.0,
        "hash": hash_value,
    }


def test_frame_metrics_detects_black_and_contrast() -> None:
    black = bytes([0]) * reel_evaluator.FRAME_BYTES
    white = bytes([255]) * reel_evaluator.FRAME_BYTES
    black_metrics = reel_evaluator._frame_metrics(black)
    white_metrics = reel_evaluator._frame_metrics(white)
    assert black_metrics["brightness"] == 0
    assert black_metrics["dark_ratio"] == 1
    assert white_metrics["brightness"] == 255
    assert white_metrics["contrast"] == 0



def test_frame_metrics_distinguishes_sharp_detail_from_blurred_detail() -> None:
    from PIL import Image, ImageFilter

    sharp = Image.new("L", (reel_evaluator.FRAME_WIDTH, reel_evaluator.FRAME_HEIGHT))
    pixels = sharp.load()
    for y in range(sharp.height):
        for x in range(sharp.width):
            pixels[x, y] = 255 if (x // 3 + y // 3) % 2 else 0
    blurred = sharp.filter(ImageFilter.GaussianBlur(radius=2.0))

    sharp_metrics = reel_evaluator._frame_metrics(sharp.tobytes())
    blurred_metrics = reel_evaluator._frame_metrics(blurred.tobytes())

    assert sharp_metrics["laplacian_variance"] > blurred_metrics["laplacian_variance"]
    assert blurred_metrics["laplacian_variance"] >= 0


def test_visual_window_exposes_sharpness_when_measurements_are_available() -> None:
    frames = [
        {**_metrics(0.0, 110, 50, 25, 0), "laplacian_variance": 1600.0},
        {**_metrics(0.5, 118, 55, 28, (1 << 63) - 1), "laplacian_variance": 900.0},
        {**_metrics(1.0, 125, 51, 30, (1 << 64) - 1), "laplacian_variance": 25.0},
    ]

    score = reel_evaluator._score_visual_window(frames)

    assert score["sharpness_score"] is not None
    assert 0 <= score["sharpness_score"] <= 100
    assert score["mean_laplacian_variance"] == pytest.approx(841.67, abs=0.01)
    assert score["low_sharpness_ratio"] == pytest.approx(1 / 3, abs=0.001)


def test_shot_boundaries_only_report_large_visual_changes() -> None:
    frames = [
        _metrics(0.0, 90, 30, 10, 0),
        _metrics(0.5, 91, 31, 10, 0),
        _metrics(1.0, 180, 55, 25, (1 << 64) - 1),
        _metrics(1.5, 181, 55, 25, (1 << 64) - 1),
    ]
    assert reel_evaluator._shot_boundaries(frames, 2.0) == [0.0, 1.0, 2.0]


def test_visual_window_score_is_bounded_and_explained() -> None:
    frames = [
        _metrics(0.0, 110, 50, 25, 0),
        _metrics(0.5, 118, 55, 28, (1 << 63) - 1),
        _metrics(1.0, 125, 51, 30, (1 << 64) - 1),
    ]
    score = reel_evaluator._score_visual_window(frames)
    assert 0 <= score["score"] <= 100
    assert score["detail"] == 27.7
    assert 0 <= score["activity"] <= 1


def test_subtitle_evaluation_checks_whisper_word_coverage() -> None:
    settings = {
        "_riluma_subtitle_profile": {
            "enabled": True,
            "mode": "Automáticos (Whisper)",
            "position": "Abajo",
            "style": "Karaoke",
            "font_scale": 1.0,
        },
        "_riluma_narration_timing": [
            {"start": 0.10, "end": 0.35, "word": "Hola"},
            {"start": 0.38, "end": 0.80, "word": "mundo."},
            {"start": 1.00, "end": 1.30, "word": "Esto"},
            {"start": 1.32, "end": 1.70, "word": "funciona."},
        ],
    }
    result = reel_evaluator._evaluate_subtitles(settings, 3.0)
    assert result["status"] == "pass"
    assert result["cue_count"] >= 1
    assert result["speech_coverage_ratio"] == 1.0
    assert "position_note" in result


def test_manual_subtitles_are_not_claimed_to_be_word_synchronized() -> None:
    result = reel_evaluator._evaluate_subtitles({
        "_riluma_subtitle_profile": {
            "enabled": True, "mode": "Texto manual", "position": "Centro",
            "style": "Clásico", "font_scale": 1.0,
        },
    }, 12.0)
    assert result["status"] == "not_checked"
    assert "no tienen marcas temporales" in result["warnings"][0]


def test_srt_subtitle_evaluation_reports_timing_warnings(tmp_path: Path) -> None:
    srt = tmp_path / "captions.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:00,250\nEste subtítulo es demasiado largo para leerlo\n\n"
        "2\n00:00:00,200 --> 00:00:00,800\nSiguiente frase\n",
        encoding="utf-8",
    )
    result = reel_evaluator._evaluate_subtitles({
        "subtitle_srt_path": str(srt),
        "_riluma_subtitle_profile": {
            "enabled": True, "mode": "Archivo SRT", "position": "Abajo",
            "style": "Karaoke", "font_scale": 1.0,
        },
    }, 3.0)
    assert result["status"] == "warning"
    assert result["cue_count"] == 2
    assert any("solapan" in warning for warning in result["warnings"])


def test_evaluation_without_ffmpeg_is_non_destructive_and_private(tmp_path: Path) -> None:
    output = tmp_path / "private-name.mp4"
    output.write_bytes(b"not a real video")
    result = reel_evaluator.evaluate_editorial_quality(output, {
        "_riluma_editorial_plan": {
            "scene_count": 3,
            "semantic_scene_count": 3,
            "mean_semantic_match": 0.234,
            "low_confidence_scene_count": 1,
            "insufficient_semantic_match_count": 1,
            "semantic_match_threshold": 0.25,
            "mean_best_available_semantic_match": 0.234,
            "reused_source_count": 1,
            "mean_shot_seconds": 2.7,
        },
        "_riluma_narration_timing": [
            {"start": 1.0, "end": 1.3, "word": "secreto", "terminal": True},
        ],
        "_riluma_action_continuity": {
            "status": "measured", "transition_count": 3,
            "measured_boundary_count": 2, "matching_direction_count": 1,
            "direction_change_count": 1, "not_measurable_count": 1,
            "measurement_coverage_ratio": 2 / 3,
            "matching_direction_ratio": 0.5, "mean_continuity_score": 0.52,
            "action_progression_count": 2,
            "action_progression_coverage_ratio": 2 / 3,
            "action_progression_counts": {"action_continues": 1, "direction_reversal": 1},
            "mean_action_progression_score": 0.57,
            "visual_continuation_guidance_counts": {"carry_motion_direction": 1, "clean_cut_for_direction_change": 1},
            "review_recommended_count": 1,
            "interpretation": "Direcciones y progresión medidas con tracking.",
            "private_path": str(tmp_path / "private-source.mp4"),
        },
    }, 8.0, None)
    assert result["status"] == "incomplete"
    assert result["narrative"]["semantic_scene_count"] == 3
    assert result["narrative"]["status"] == "warning"
    assert result["narrative"]["insufficient_semantic_match_count"] == 1
    assert result["narrative"]["semantic_match_threshold"] == pytest.approx(0.25)
    assert result["action_continuity"]["status"] == "measured"
    assert result["action_continuity"]["direction_change_count"] == 1
    assert result["action_continuity"]["action_progression_count"] == 2
    assert result["action_continuity"]["action_progression_coverage_ratio"] == pytest.approx(2 / 3)
    assert result["action_continuity"]["action_progression_counts"]["action_continues"] == 1
    assert result["action_continuity"]["review_recommended_count"] == 1
    serialized = json.dumps(result, ensure_ascii=False)
    assert str(tmp_path) not in serialized
    assert "secreto" not in serialized
    assert any("FFmpeg" in item for item in result["limitations"])


def test_narrative_assessment_warns_about_possible_role_ordering_issues() -> None:
    result = reel_evaluator._narrative_assessment({
        "_riluma_editorial_plan": {
            "scene_count": 4,
            "semantic_scene_count": 4,
            "narrative_arc": {
                "status": "measured",
                "role_counts": {"payoff": 1, "context": 1, "development": 1, "closing": 1},
                "ordering_warning_count": 1,
                "ordering_warnings": [{
                    "code": "narrative_role_order",
                    "scene": 2,
                    "previous_scene": 1,
                    "detail": "context aparece después de payoff.",
                }],
                "interpretation": "Perfil retórico heurístico.",
            },
        },
    })

    assert result["status"] == "warning"
    assert result["narrative_ordering_warning_count"] == 1
    assert result["narrative_role_counts"]["payoff"] == 1


def test_similar_moments_are_reported_without_removal() -> None:
    frames = [
        _metrics(0.0, 120, 40, 20, 1234),
        _metrics(1.0, 80, 25, 10, 5678),
        _metrics(4.0, 121, 40, 20, 1234),
    ]
    matches = reel_evaluator._similar_moments(frames)
    assert matches == [{"first_seconds": 0.0, "second_seconds": 4.0}]


def test_editorial_pacing_report_includes_measured_music_rhythm_and_sync(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "reel.mp4"
    output.write_bytes(b"video")
    frames = [
        _metrics(0.0, 110, 42, 20, 0),
        _metrics(0.5, 120, 45, 22, 1),
        _metrics(1.0, 130, 48, 24, 3),
        _metrics(1.5, 125, 46, 23, 7),
        _metrics(2.0, 118, 44, 21, 15),
    ]
    monkeypatch.setattr(reel_evaluator, "_extract_frame_samples", lambda *_args: (frames, 2.0))
    report = reel_evaluator.evaluate_editorial_quality(output, {
        "_riluma_music_rhythm": {
            "status": "estimated", "estimated_bpm": 120.0,
            "confidence": 0.94, "beat_count": 12,
        },
        "_riluma_music_sync": {
            "status": "measured", "measured_cut_count": 4,
            "mean_error_before_seconds": 0.18,
            "mean_error_after_seconds": 0.07,
            "aligned_cut_count": 3,
        },
    }, 2.0, "ffmpeg")

    assert report["pacing"]["music_rhythm"]["estimated_bpm"] == 120.0
    assert report["pacing"]["music_sync"]["measured_cut_count"] == 4
    assert report["pacing"]["music_sync"]["mean_error_after_seconds"] == 0.07


def test_action_continuity_assessment_sanitizes_malformed_counts() -> None:
    result = reel_evaluator._action_continuity_assessment({
        "_riluma_action_continuity": {
            "status": "measured",
            "transition_count": "not-a-number",
            "measured_boundary_count": float("inf"),
            "matching_direction_count": -3,
            "direction_change_count": "2.9",
            "not_measurable_count": 10**30,
            "measurement_coverage_ratio": float("nan"),
        },
    })
    assert result["status"] == "measured"
    assert result["transition_count"] == 0
    assert result["measured_boundary_count"] == 0
    assert result["matching_direction_count"] == 0
    assert result["direction_change_count"] == 2
    assert result["not_measurable_count"] == 1_000_000
    assert result["measurement_coverage_ratio"] == 0.0


def test_action_sequence_report_keeps_only_aggregate_subject_and_perspective_metrics() -> None:
    report = reel_evaluator._action_sequence_assessment({
        "_riluma_action_sequence": {
            "status": "measured",
            "scene_count": 8,
            "tracked_scene_count": 7,
            "appearance_signature_scene_count": 6,
            "sequence_subject_candidate_count": 3,
            "recurring_subject_candidate_count": 2,
            "subject_reappearance_count": 3,
            "same_appearance_candidate_boundary_count": 4,
            "different_appearance_candidate_boundary_count": 2,
            "unmeasurable_subject_boundary_count": 1,
            "subject_match_coverage_ratio": 6 / 7,
            "perspective_measured_scene_count": 7,
            "perspective_coverage_ratio": 7 / 8,
            "perspective_change_count": 3,
            "repeated_scale_warning_count": 1,
            "lead_room_conflict_count": 1,
            "sequence_review_recommended_count": 2,
            "shot_scale_distribution": {"wide": 2, "medium": 3, "close": 2},
            "sequence_action_progression_counts": {"action_continues": 2},
            "interpretation": "Métricas agregadas.",
            "scene_annotations": [{"sequence_subject_id": "private-sequence-id"}],
            "boundaries": [{"private_path": "/private/source.mp4"}],
            "private_path": "/private/source.mp4",
            "appearance_signature": [0.1] * 16,
            "narration": "private narration",
        },
    })

    assert report["status"] == "measured"
    assert report["recurring_subject_candidate_count"] == 2
    assert report["perspective_change_count"] == 3
    assert report["shot_scale_distribution"]["medium"] == 3
    assert report["recommendations"]
    serialized = json.dumps(report, ensure_ascii=False)
    assert "/private" not in serialized
    assert "private-sequence-id" not in serialized
    assert "private narration" not in serialized
    assert "appearance_signature" not in report




def test_cinematic_coverage_report_excludes_candidate_paths_and_keeps_review_metrics() -> None:
    report = reel_evaluator._cinematic_coverage_assessment({
        "_riluma_cinematic_coverage": {
            "status": "measured",
            "scene_count": 5,
            "measured_scene_count": 5,
            "unmeasured_scene_count": 0,
            "distinct_scale_count": 3,
            "scale_diversity_ratio": 0.75,
            "shot_scale_distribution": {"wide": 1, "medium": 2, "close": 2},
            "scale_transition_counts": {"same_scale": 1, "tighter": 2, "wider": 1},
            "narrative_coverage_gap_count": 1,
            "coverage_candidate_count": 2,
            "coverage_proposal_count": 1,
            "proposals": [{
                "scene_index": 3,
                "story_role": "payoff",
                "current_scale": "medium",
                "proposed_scale": "close",
                "rank_score": 0.82,
                "review_required": True,
                "automatic_replacement": False,
                "explanation": "La alternativa aporta close frente al plano medium.",
                "candidate_path": "/private/source/alternate.mp4",
                "candidate_start": 2.4,
            }],
            "scene_gaps": [{
                "scene_index": 3,
                "private_path": "/private/source/selected.mp4",
            }],
            "private_path": "/private/source/selected.mp4",
        },
    })

    assert report["status"] == "measured"
    assert report["scale_diversity_ratio"] == pytest.approx(0.75)
    assert report["coverage_proposal_count"] == 1
    assert report["reviewable_proposals"][0]["proposed_scale"] == "close"
    assert report["reviewable_proposals"][0]["automatic_replacement"] is False
    serialized = json.dumps(report, ensure_ascii=False)
    assert "/private" not in serialized
    assert "candidate_path" not in serialized
