from __future__ import annotations

import json
import shutil
import subprocess
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

import subject_tracking
from render_helpers import _video_segment_filter


def _run(command: list[str], *, timeout: int = 45) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=False, timeout=timeout, check=False)


def _make_crossing_subject_video(ffmpeg: str, destination: Path) -> None:
    """Crea un clip de prueba con dos sujetos proxy que cruzan trayectorias."""
    frames_dir = destination.parent / "synthetic_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    frame_count = 96
    for index in range(frame_count):
        progress = index / max(1, frame_count - 1)
        red_x = round(30 + 535 * progress)
        blue_x = round(530 - 470 * progress)
        frame = Image.new("RGB", (640, 360), (128, 128, 128))
        draw = ImageDraw.Draw(frame)
        draw.rectangle((red_x, 105, min(639, red_x + 54), 214), fill=(255, 0, 0))
        draw.rectangle((blue_x, 225, min(639, blue_x + 54), 314), fill=(0, 0, 255))
        frame.save(frames_dir / f"frame-{index:04d}.png", optimize=True)
    result = _run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-framerate", "24", "-start_number", "0",
        "-i", str(frames_dir / "frame-%04d.png"),
        "-an", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        str(destination),
    ])
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")


def _color_detections(images, _model_dir, _cancel_event):
    """Detector de prueba por color: reemplaza YOLOS, no forma parte del producto."""
    results = []
    for image in images:
        rgb = image.convert("RGB")
        pixels = rgb.load()
        width, height = rgb.size
        bounds = {
            "red": [width, height, -1, -1],
            "blue": [width, height, -1, -1],
        }
        for y in range(height):
            for x in range(width):
                red, green, blue = pixels[x, y]
                if red > 150 and red > green * 1.45 and red > blue * 1.45:
                    box = bounds["red"]
                elif blue > 135 and blue > red * 1.35 and blue > green * 1.15:
                    box = bounds["blue"]
                else:
                    continue
                box[0] = min(box[0], x)
                box[1] = min(box[1], y)
                box[2] = max(box[2], x)
                box[3] = max(box[3], y)
        detections = []
        for color_name in ("red", "blue"):
            x0, y0, x1, y1 = bounds[color_name]
            if x1 < x0 or y1 < y0:
                continue
            normalized = [x0 / width, y0 / height, (x1 + 1) / width, (y1 + 1) / height]
            area = (normalized[2] - normalized[0]) * (normalized[3] - normalized[1])
            detections.append({
                "label": "person",  # misma clase: la firma cromática distingue identidades de prueba
                "score": 0.98,
                "box": normalized,
                "center": [(normalized[0] + normalized[2]) / 2, (normalized[1] + normalized[3]) / 2],
                "area": area,
                "appearance": subject_tracking._appearance_signature(rgb, normalized),
                "test_subject": color_name,
            })
        results.append(detections)
    return results


def _red_center_x(image: Image.Image) -> float | None:
    rgb = image.convert("RGB")
    pixels = rgb.load()
    xs: list[int] = []
    width, height = rgb.size
    for y in range(height):
        for x in range(width):
            red, green, blue = pixels[x, y]
            if red > 150 and red > green * 1.45 and red > blue * 1.45:
                xs.append(x)
    if not xs:
        return None
    return (min(xs) + max(xs) + 1) / 2 / width


def _extract_rendered_frame(ffmpeg: str, video: Path, timestamp: float) -> Image.Image:
    result = _run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{timestamp:.3f}",
        "-i", str(video), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1",
    ])
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert result.stdout
    return Image.open(BytesIO(result.stdout)).convert("RGB")


@pytest.mark.integration
def test_motion_tracking_on_generated_video_and_vertical_render(tmp_path: Path, monkeypatch) -> None:
    """Prueba decodificación FFmpeg, asociación, composición y render final real.

    El video y el detector son sintéticos y reproducibles. Esta prueba valida la
    geometría/continuidad del motor, no sustituye una evaluación de YOLOS sobre
    grabaciones reales de cámara.
    """
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg y FFprobe son necesarios para la prueba audiovisual.")

    source = tmp_path / "crossing-subjects.mp4"
    rendered = tmp_path / "vertical-tracked.mp4"
    _make_crossing_subject_video(ffmpeg, source)

    fake_model = tmp_path / "fake-yolos-model"
    fake_model.mkdir()
    monkeypatch.setattr(subject_tracking, "find_local_subject_model", lambda _path=None: fake_model)
    monkeypatch.setattr(subject_tracking, "_module_available", lambda _name: True)
    subject_tracking._FRAME_CACHE.clear()

    plan = [{
        "path": source,
        "start": 0.0,
        "take": 4.0,
        "semantic_focus": {"x": 0.0, "y": 0.42, "source": "test_focus"},
        "semantic_text": "La persona camina hacia la derecha",
        "motion_strength": 0.86,
    }]
    logs: list[str] = []
    tracks = subject_tracking.track_montage_subjects(
        plan, logs.append, model_dir=fake_model, ffmpeg=ffmpeg, detector_fn=_color_detections,
    )
    track = tracks[0]
    assert track is not None, logs
    assert track["sample_count"] >= 10  # movimiento alto => muestreo denso
    assert track["identity_persistence"] >= 0.90
    assert track["track_quality"] >= 0.65
    assert track["action_story"]["direction"] == "right"
    assert track["start"][0] < track["end"][0]
    assert track["composition"]["lead_room"] == "right"
    assert len(track["keyframes"]) == track["sample_count"]

    video_filter = _video_segment_filter(
        "Rellenar y recortar", width=360, height=640, fps=24, duration=4.0,
        focus_keyframes=track["keyframes"],
    )
    rendered_result = _run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
        "-vf", video_filter, "-an", "-c:v", "libx264", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p", str(rendered),
    ], timeout=60)
    assert rendered_result.returncode == 0, rendered_result.stderr.decode("utf-8", "replace")
    assert rendered.is_file() and rendered.stat().st_size > 0

    probe = _run([
        ffprobe, "-v", "error", "-show_entries", "format=duration:stream=width,height,avg_frame_rate",
        "-of", "json", str(rendered),
    ])
    assert probe.returncode == 0, probe.stderr.decode("utf-8", "replace")
    metadata = json.loads(probe.stdout.decode("utf-8"))
    stream = next(item for item in metadata["streams"] if item.get("codec_type", "video") == "video")
    assert (stream["width"], stream["height"]) == (360, 640)
    assert float(metadata["format"]["duration"]) == pytest.approx(4.0, abs=0.12)

    centers = []
    for timestamp in (0.45, 1.25, 2.10, 2.95, 3.55):
        center = _red_center_x(_extract_rendered_frame(ffmpeg, rendered, timestamp))
        assert center is not None, f"El sujeto principal desapareció del recorte en t={timestamp}"
        centers.append(center)
    # El seguimiento debe mantener el sujeto proxy dentro del encuadre y
    # reducir su deriva visual, incluso cuando cruza horizontalmente el plano.
    assert min(centers) >= 0.18
    assert max(centers) <= 0.72
    assert max(centers) - min(centers) <= 0.26
    assert any("muestreo" in line.casefold() or "seguimiento temporal" in line.casefold() for line in logs)
    subject_tracking._FRAME_CACHE.clear()
