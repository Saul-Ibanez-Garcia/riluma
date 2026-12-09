from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from render_pipeline_models import ExportProfile, MontagePreparation, SourceAnalysis
from render_pipeline_segments import render_clip_segments


pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="La reparación de escenas requiere FFmpeg y FFprobe.",
)


def _ffmpeg(*arguments: str) -> None:
    subprocess.run(
        [shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", *arguments],
        check=True, capture_output=True, text=True,
    )


def test_editorial_autorepair_replaces_only_a_weak_segment_with_verified_alternative(tmp_path: Path) -> None:
    original = tmp_path / "black.mp4"
    alternative = tmp_path / "detailed.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "color=c=black:s=640x360:r=24:d=1.4",
        "-an", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(original),
    )
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=1.4",
        "-an", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(alternative),
    )

    source = SourceAnalysis(
        audio=tmp_path / "narration.wav", music=None, closing_video=None,
        duration=1.2, closing_duration=0.0, closing_has_audio=False,
        total_duration=1.2, narration_words=None, music_beats=[],
        valid_clips=[(original, 1.4), (alternative, 1.4)],
    )
    plan_item = {
        "path": original, "source_duration": 1.4, "start": 0.0, "take": 1.2,
        "score": 0.5, "profile": {}, "trim_start": 0.0, "trim_end": 1.4,
        "semantic_match_score": 0.36, "semantic_visual_quality": 0.20,
        "_repair_alternatives": [{
            "path": alternative, "source_duration": 1.4, "start": 0.0, "take": 1.2,
            "score": 0.9, "profile": {}, "trim_start": 0.0, "trim_end": 1.4,
            "semantic_match_score": 0.34, "semantic_visual_quality": 0.90,
            "semantic_focus": {"x": 0.5, "y": 0.5, "source": "clip_region_repair"},
        }],
    }
    montage = MontagePreparation(
        montage_plan=[plan_item], transition_plan=[],
        clip_effects=[{
            "camera_motion": "pan", "focus_x": 0.2, "focus_y": 0.5,
            "focus_x_end": 0.8, "focus_y_end": 0.5,
            "focus_keyframes": [{"time": 0.0, "x": 0.2, "y": 0.5}],
            "speed_ramp": True, "glitch_entry": True, "intensity": 0.8,
        }],
    )
    settings = {"framing": "Rellenar y recortar"}
    logs: list[str] = []
    tmpdir = tmp_path / "rendered"
    tmpdir.mkdir()

    result = render_clip_segments(
        tmpdir, shutil.which("ffmpeg"), source, montage, settings,
        ExportProfile(360, 640, 24, 24, 23), lambda *_args: None, logs.append,
    )

    assert result.pieces[0].is_file()
    assert montage.montage_plan[0]["path"] == alternative
    report = settings["_riluma_scene_repair_report"]
    assert report["status"] == "applied"
    assert report["replacement_count"] == 1
    assert report["iteration_count"] == 1
    assert report["stop_reason"] == "all_candidates_reviewed"
    assert report["pending_weak_scenes"] == []
    assert report["initial_montage_score"] is not None
    assert report["final_montage_score"] > report["initial_montage_score"]
    assert report["replacements"][0]["after_score"] >= report["replacements"][0]["before_score"] + 8
    assert report["source_preserved"] is True
    assert result.durations == [pytest.approx(1.2)]
    assert any("reemplazó la toma original" in message for message in logs)


def test_iterative_loop_repairs_weakest_scene_first_and_stops_at_configured_limit(
    tmp_path: Path, monkeypatch,
) -> None:
    import render_pipeline_segments as segments

    clips: list[Path] = []
    for name, source in (("black_a", "color=c=black"), ("black_b", "color=c=black"),
                         ("alternative_a", "testsrc2=size=640x360"), ("alternative_b", "testsrc2=size=640x360")):
        path = tmp_path / f"{name}.mp4"
        input_source = f"{source}:s=640x360:r=24:d=1.4" if source.startswith("color") else f"{source}:rate=24:duration=1.4"
        _ffmpeg("-f", "lavfi", "-i", input_source, "-an", "-c:v", "libx264",
                "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path))
        clips.append(path)
    black_a, black_b, alternative_a, alternative_b = clips

    def item(original: Path, alternative: Path, semantic: float) -> dict:
        return {
            "path": original, "source_duration": 1.4, "start": 0.0, "take": 1.2,
            "score": 0.5, "profile": {}, "trim_start": 0.0, "trim_end": 1.4,
            "semantic_match_score": semantic, "semantic_visual_quality": 0.2,
            "_repair_alternatives": [{
                "path": alternative, "source_duration": 1.4, "start": 0.0, "take": 1.2,
                "score": 0.9, "profile": {}, "trim_start": 0.0, "trim_end": 1.4,
                "semantic_match_score": semantic - 0.01, "semantic_visual_quality": 0.9,
                "semantic_focus": {"x": 0.5, "y": 0.5},
            }],
        }

    montage = MontagePreparation(
        montage_plan=[item(black_a, alternative_a, 0.35), item(black_b, alternative_b, 0.36)],
        transition_plan=[{}],
        clip_effects=[{}, {}],
    )
    # Deterministic scores make this a test of loop priority/termination while FFmpeg
    # still performs all real renders of original and candidate segments.
    def fake_score(path: Path, _duration: float, _ffmpeg: str):
        name = Path(path).name
        if "clip_0000_alternative" in name:
            score = 78.0
        elif "clip_0001_alternative" in name:
            score = 76.0
        elif name == "clip_0000.mp4":
            score = 12.0
        else:
            score = 25.0
        return {"score": score, "brightness": 0.5, "contrast": 0.4, "detail": 0.5}

    monkeypatch.setattr(segments, "score_rendered_segment", fake_score)
    source = SourceAnalysis(
        audio=tmp_path / "narration.wav", music=None, closing_video=None,
        duration=2.4, closing_duration=0.0, closing_has_audio=False,
        total_duration=2.4, narration_words=None, music_beats=[],
        valid_clips=[(black_a, 1.4), (black_b, 1.4), (alternative_a, 1.4), (alternative_b, 1.4)],
    )
    settings = {"framing": "Rellenar y recortar", "auto_repair_max_iterations": 1}
    tmpdir = tmp_path / "iterative_render"
    tmpdir.mkdir()
    result = render_clip_segments(
        tmpdir, shutil.which("ffmpeg"), source, montage, settings,
        ExportProfile(360, 640, 24, 24, 23), lambda *_args: None, lambda _message: None,
    )

    report = settings["_riluma_scene_repair_report"]
    assert result.pieces[0].is_file() and result.pieces[1].is_file()
    assert montage.montage_plan[0]["path"] == alternative_a
    assert montage.montage_plan[1]["path"] == black_b
    assert report["iteration_count"] == 1
    assert report["max_iterations"] == 1
    assert report["replacements"][0]["scene_index"] == 1
    assert report["stop_reason"] == "iteration_limit_reached"
    assert report["pending_weak_scenes"] == [{"scene_index": 2, "score": 25.0, "alternative_count": 1}]
    assert report["replacement_count"] == 1

