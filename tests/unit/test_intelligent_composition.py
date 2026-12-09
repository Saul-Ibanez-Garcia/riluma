from __future__ import annotations

from intelligent_composition import compose_subject_keyframes


def _samples(xs, *, label="person", ys=None, box_h=0.6):
    ys = ys or [0.5] * len(xs)
    rows = []
    for index, (x, y) in enumerate(zip(xs, ys)):
        rows.append({
            "time": index * 0.8,
            "center": (x, y),
            "box": (x - 0.12, y - box_h / 2, x + 0.12, y + box_h / 2),
            "area": 0.24 * box_h,
            "confidence": 0.9,
            "image_size": (1920, 1080),
        })
    return rows


def test_composition_reserves_lead_room_in_direction_of_motion():
    keyframes, profile = compose_subject_keyframes(_samples([0.2, 0.4, 0.65]))
    assert profile["lead_room"] == "right"
    assert keyframes[0]["x"] < keyframes[-1]["x"]
    assert all(0.0 <= frame["x"] <= 1.0 for frame in keyframes)
    # The tracked subject is deliberately placed left of center to leave space ahead.
    first = keyframes[0]
    crop_width = (1080 * 9 / 16) / 1920
    crop_left = first["x"] * (1 - crop_width)
    subject_in_crop = (first["subject_center"][0] - crop_left) / crop_width
    assert subject_in_crop < 0.5


def test_composition_adds_headroom_for_person_and_classifies_shot_scale():
    keyframes, profile = compose_subject_keyframes(_samples([0.45, 0.46, 0.47], box_h=0.60))
    assert profile["headroom"] >= 0.07
    assert profile["shot_scale"] in {"medium", "close"}
    assert all("subject_box" in point and "subject_center" in point for point in keyframes)
    assert profile["subject_fully_in_crop"] is True
    assert all(point["subject_fully_in_crop"] for point in keyframes)


def test_composition_clamps_crop_to_keep_subject_inside_near_frame_edges():
    samples = _samples([0.92, 0.96, 0.98], ys=[0.18, 0.20, 0.22], box_h=0.26)
    keyframes, profile = compose_subject_keyframes(samples, label="person")
    assert profile["subject_fully_in_crop"] is True
    assert all(point["crop_margin"] >= -1e-6 for point in keyframes)
    assert all(0.0 <= point["x"] <= 1.0 and 0.0 <= point["y"] <= 1.0 for point in keyframes)


def test_composition_keeps_stationary_subject_centered_without_lead_room():
    keyframes, profile = compose_subject_keyframes(_samples([0.5, 0.502, 0.501]))
    assert profile["lead_room"] == "center"
    assert keyframes[0]["x"] == keyframes[-1]["x"]


def test_composition_handles_empty_and_malformed_samples():
    empty, profile = compose_subject_keyframes([])
    assert empty == []
    assert profile["shot_scale"] == "unknown"
    invalid, invalid_profile = compose_subject_keyframes([{"center": [0.5], "box": [0, 0, 1, 1]}])
    assert invalid == []
    assert invalid_profile["confidence"] == 0.0


def test_composed_keyframes_render_in_ffmpeg_when_available(tmp_path):
    import shutil
    import subprocess
    import pytest
    from render_helpers import _video_segment_filter

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg no está instalado en este entorno.")
    keyframes, _profile = compose_subject_keyframes(_samples([0.18, 0.31, 0.49, 0.66, 0.79]))
    vf = _video_segment_filter(
        "Rellenar y recortar", width=360, height=640, fps=24,
        duration=1.0, focus_keyframes=keyframes,
    )
    output = tmp_path / "intelligent-composition.mp4"
    result = subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=1",
        "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(output),
    ], capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stderr
    assert output.is_file() and output.stat().st_size > 0
