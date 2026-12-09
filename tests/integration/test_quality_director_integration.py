from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from quality_director import run_quality_director


pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="La prueba necesita FFmpeg y FFprobe.",
)


def _make_video_with_internal_black(path: Path) -> None:
    command = [
        shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=320x480:rate=24:duration=1.5",
        "-f", "lavfi", "-i", "color=c=black:size=320x480:rate=24:duration=1",
        "-f", "lavfi", "-i", "testsrc2=size=320x480:rate=24:duration=1.5",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4",
        "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
        "-map", "[v]", "-map", "3:a", "-t", "4", "-c:v", "libx264",
        "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
    ]
    subprocess.run(command, check=True, capture_output=True, text=True)


def test_quality_director_detects_interior_black_interval(tmp_path: Path) -> None:
    output = tmp_path / "with-black.mp4"
    _make_video_with_internal_black(output)
    report = run_quality_director(output, {
        "_riluma_audio_metrics": {"integrated_lufs": -16.0, "true_peak_dbfs": -1.0},
    })
    assert report["status"] == "warning"
    black_check = next(item for item in report["checks"] if item["name"] == "black_segments")
    assert black_check["status"] == "warning"
    assert report["detected_intervals"]["black"]


def test_quality_director_normalizes_overloud_audio_without_reencoding_video(tmp_path: Path) -> None:
    output = tmp_path / "overloud.mp4"
    command = [
        shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "color=c=blue:size=320x480:rate=24:duration=5",
        "-f", "lavfi", "-i", "aevalsrc=1.35*sin(2*PI*997*t):s=48000:d=5",
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(output),
    ]
    subprocess.run(command, check=True, capture_output=True, text=True)
    report = run_quality_director(output, {})
    repair = next(item for item in report["repairs"] if item["name"] == "audio_loudness_normalization")
    assert repair["status"] == "applied"
    assert -20.0 <= report["audio_metrics"]["integrated_lufs"] <= -12.0
    assert report["audio_metrics"]["true_peak_dbfs"] <= -0.5
    assert next(item for item in report["checks"] if item["name"] == "audio_loudness")["status"] == "pass"
    assert next(item for item in report["checks"] if item["name"] == "audio_peak")["status"] == "pass"
    assert report["status"] == "pass"
