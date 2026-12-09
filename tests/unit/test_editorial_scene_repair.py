from __future__ import annotations

from pathlib import Path

from editorial_scene_repair import (
    eligible_repair_alternatives,
    replacement_is_better,
    score_rendered_segment,
)


def test_eligible_alternatives_require_existing_file_same_duration_and_semantic_fit(tmp_path: Path) -> None:
    current_path = tmp_path / "current.mp4"
    candidate_path = tmp_path / "candidate.mp4"
    weak_semantic_path = tmp_path / "weak-semantic.mp4"
    for path in (current_path, candidate_path, weak_semantic_path):
        path.write_bytes(b"video")

    current = {
        "path": current_path, "start": 1.0, "take": 2.0,
        "semantic_match_score": 0.36, "semantic_visual_quality": 0.30,
    }
    alternatives = [
        {
            "path": candidate_path, "start": 2.0, "take": 2.0,
            "semantic_match_score": 0.34, "semantic_visual_quality": 0.85,
        },
        {
            "path": weak_semantic_path, "start": 2.0, "take": 2.0,
            "semantic_match_score": 0.20, "semantic_visual_quality": 0.95,
        },
        {
            "path": candidate_path, "start": 2.0, "take": 1.7,
            "semantic_match_score": 0.35, "semantic_visual_quality": 0.90,
        },
    ]

    result = eligible_repair_alternatives(current, alternatives, expected_take=2.0)

    assert len(result) == 1
    assert result[0]["path"] == candidate_path
    assert result[0]["take"] == 2.0


def test_replacement_requires_a_material_visual_gain_and_keeps_semantic_match() -> None:
    original = {"semantic_match_score": 0.36, "semantic_visual_quality": 0.30}
    candidate = {"semantic_match_score": 0.34, "semantic_visual_quality": 0.90}

    accepted, reason = replacement_is_better(
        {"score": 22.0}, {"score": 61.0}, original, candidate,
    )

    assert accepted is True
    assert "Mejora visual confirmada" in reason


def test_replacement_rejects_semantically_weak_alternative() -> None:
    original = {"semantic_match_score": 0.36, "semantic_visual_quality": 0.30}
    candidate = {"semantic_match_score": 0.20, "semantic_visual_quality": 0.99}

    accepted, reason = replacement_is_better(
        {"score": 20.0}, {"score": 70.0}, original, candidate,
    )

    assert accepted is False
    assert "coincidencia" in reason


def test_replacement_does_not_touch_a_segment_that_already_passes() -> None:
    accepted, reason = replacement_is_better(
        {"score": 72.0}, {"score": 84.0},
        {"semantic_match_score": 0.4}, {"semantic_match_score": 0.39},
    )
    assert accepted is False
    assert "no presenta debilidad" in reason


def test_score_rendered_segment_measures_real_video_with_ffmpeg(tmp_path: Path) -> None:
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        import pytest
        pytest.skip("FFmpeg no está instalado.")
    clip = tmp_path / "sample.mp4"
    subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
         "-i", "testsrc2=size=320x480:rate=24:duration=1.2", "-an", "-c:v", "libx264",
         "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(clip)],
        check=True, capture_output=True, text=True,
    )

    result = score_rendered_segment(clip, 1.2, ffmpeg)

    assert result is not None
    assert 0 <= result["score"] <= 100
    assert result["sample_count"] > 0
    assert "dark_ratio" in result


def test_alternative_duration_tolerance_tracks_export_fps(tmp_path: Path) -> None:
    candidate_path = tmp_path / "candidate.mp4"
    candidate_path.write_bytes(b"video")
    current = {"path": "original.mp4", "start": 0.0, "take": 2.0}
    candidate = {
        "path": candidate_path, "start": 1.0, "take": 2.02,
        "semantic_match_score": 0.4, "semantic_visual_quality": 0.8,
    }

    accepted_at_24_fps = eligible_repair_alternatives(
        current, [candidate], expected_take=2.0, fps=24,
    )
    rejected_at_60_fps = eligible_repair_alternatives(
        current, [candidate], expected_take=2.0, fps=60,
    )

    assert len(accepted_at_24_fps) == 1
    assert rejected_at_60_fps == []


def test_replacement_candidate_cannot_overlap_another_selected_scene() -> None:
    from render_pipeline_segments import _candidate_overlaps_current_plan

    candidate = {"path": "/media/b-roll.mp4", "start": 4.0, "take": 2.0}
    montage_plan = [
        {"path": "/media/original.mp4", "start": 0.0, "take": 2.0},
        {"path": "/media/b-roll.mp4", "start": 5.5, "take": 1.0},
    ]
    assert _candidate_overlaps_current_plan(0, candidate, montage_plan) is True
    montage_plan[1]["start"] = 8.0
    assert _candidate_overlaps_current_plan(0, candidate, montage_plan) is False
