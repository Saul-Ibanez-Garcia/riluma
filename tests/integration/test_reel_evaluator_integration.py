from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from reel_evaluator import evaluate_editorial_quality


pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg"), reason="La prueba necesita FFmpeg."
)


def test_editorial_evaluator_samples_real_video_and_returns_bounded_indicators(tmp_path: Path) -> None:
    output = tmp_path / "sample.mp4"
    command = [
        shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=320x480:rate=24:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p", "-c:a", "aac", str(output),
    ]
    subprocess.run(command, check=True, capture_output=True, text=True)

    result = evaluate_editorial_quality(output, {
        "_riluma_editorial_plan": {
            "scene_count": 2,
            "semantic_scene_count": 2,
            "mean_semantic_match": 0.24,
            "low_confidence_scene_count": 0,
            "reused_source_count": 0,
            "mean_shot_seconds": 1.5,
        },
        "_riluma_subtitle_profile": {"enabled": False},
    }, 3.0, shutil.which("ffmpeg"))

    assert result["visual_interest"]["status"] == "info"
    assert 0 <= result["visual_interest"]["heuristic_score_0_100"] <= 100
    assert result["visual_interest"]["sharpness_indicator_0_100"] is not None
    assert 0 <= result["visual_interest"]["sharpness_indicator_0_100"] <= 100
    assert 0.0 <= result["visual_interest"]["low_sharpness_frame_ratio"] <= 1.0
    assert result["opening_hook"]["sample_count"] >= 1
    assert result["narrative"]["semantic_scene_count"] == 2
    assert result["subtitles"]["status"] == "not_applicable"
    assert "path" not in str(result).lower()
