from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from cinematic_director import (
    build_color_grade_filter,
    build_color_match_grades,
    summarize_color_matching,
)


def _descriptor(brightness: float, contrast: float, saturation: float) -> dict:
    return {
        "brightness": brightness,
        "contrast": contrast,
        "saturation": saturation,
        "sample_count": 3,
    }


def test_color_matching_brings_outlier_toward_median_without_uniform_look() -> None:
    descriptors = [
        _descriptor(0.48, 0.22, 0.34),
        _descriptor(0.46, 0.21, 0.32),
        _descriptor(0.24, 0.09, 0.12),
        _descriptor(0.50, 0.24, 0.36),
    ]
    grades = build_color_match_grades(descriptors)

    assert len(grades) == 4
    assert grades[2]["matched"] is True
    assert grades[2]["brightness"] > 0
    assert grades[2]["contrast"] > 1
    assert grades[2]["saturation"] > 1
    assert all(-0.045 <= grade["brightness"] <= 0.045 for grade in grades)
    assert all(0.94 <= grade["contrast"] <= 1.06 for grade in grades)
    assert all(0.92 <= grade["saturation"] <= 1.08 for grade in grades)


def test_color_matching_leaves_already_balanced_scenes_neutral() -> None:
    grades = build_color_match_grades([
        _descriptor(0.48, 0.22, 0.33),
        _descriptor(0.481, 0.221, 0.331),
        _descriptor(0.479, 0.219, 0.329),
    ])
    assert all(not grade["matched"] for grade in grades)
    assert all(build_color_grade_filter(grade) == "null" for grade in grades)


def test_color_matching_needs_two_measured_scenes() -> None:
    one = build_color_match_grades([_descriptor(0.25, 0.08, 0.1)])
    invalid = build_color_match_grades([
        {"brightness": 0.2, "contrast": 0.1, "saturation": 0.1},
        _descriptor(0.5, 0.2, 0.3),
    ])
    assert one == [{
        "brightness": 0.0, "contrast": 1.0, "saturation": 1.0,
        "confidence": 0.0, "matched": False,
    }]
    assert all(not item["matched"] for item in invalid)


def test_color_matching_ignores_nan_and_clamps_strength() -> None:
    grades = build_color_match_grades([
        _descriptor(0.1, 0.05, 0.02),
        _descriptor(0.9, 0.95, 0.98),
        {"brightness": float("nan"), "contrast": 0.2, "saturation": 0.2, "sample_count": 2},
    ], strength=9.0)
    assert len(grades) == 3
    assert grades[2]["matched"] is False
    assert grades[0]["brightness"] >= 0
    assert grades[1]["brightness"] <= 0


def test_color_grade_filter_sanitizes_untrusted_values() -> None:
    assert build_color_grade_filter(None) == "null"
    assert build_color_grade_filter({"matched": False}) == "null"
    assert build_color_grade_filter({
        "matched": True, "brightness": 10, "contrast": 0, "saturation": 10,
    }) == "eq=brightness=0.04500:contrast=0.94000:saturation=1.08000:eval=frame"
    assert build_color_grade_filter({
        "matched": True, "brightness": float("nan"), "contrast": 1.0, "saturation": 1.0,
    }) == "null"


def test_color_matching_summary_counts_applied_and_unchanged() -> None:
    grades = build_color_match_grades([
        _descriptor(0.49, 0.22, 0.32),
        _descriptor(0.20, 0.10, 0.10),
        _descriptor(0.50, 0.23, 0.33),
    ])
    summary = summarize_color_matching(grades)
    assert summary["clips"] == 3
    assert summary["matched"] == 1
    assert summary["unchanged"] == 2


def test_cinematic_color_grade_filter_renders_with_ffmpeg(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg no está instalado en este entorno.")
    grade = build_color_grade_filter({
        "matched": True, "brightness": 0.025, "contrast": 1.04, "saturation": 1.05,
    })
    output = tmp_path / "cinematic-grade.mp4"
    result = subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=0.7",
        "-vf", f"scale=360:640:force_original_aspect_ratio=increase,crop=360:640,{grade}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(output),
    ], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert output.is_file() and output.stat().st_size > 0
