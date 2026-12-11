from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from riluma_backend.application.use_cases import RenderProject
from riluma_backend.domain.models import RenderRequest
from riluma_backend.infrastructure.adapters import LegacyRenderAdapter


def _supports_subtitles_filter() -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    filter_output = result.stdout + result.stderr
    return result.returncode == 0 and any(
        " subtitles " in f" {line} " for line in filter_output.splitlines()
    )


pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg")
    or not shutil.which("ffprobe")
    or not _supports_subtitles_filter(),
    reason="La integración de subtítulos requiere FFmpeg, FFprobe y el filtro subtitles (libass).",
)


def _run_ffmpeg(*arguments: str) -> None:
    subprocess.run(
        [shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", *arguments],
        check=True,
        capture_output=True,
        text=True,
    )


def test_full_pipeline_renders_subtitles_watermark_music_and_outro(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    outro = tmp_path / "outro.mp4"
    narration = tmp_path / "narration.wav"
    music = tmp_path / "music.wav"
    output = tmp_path / "render.mp4"

    _run_ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=320x480:rate=24", "-t", "2.5",
        "-an", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(clip),
    )
    _run_ffmpeg(
        "-f", "lavfi", "-i", "color=c=green:size=320x480:rate=24",
        "-f", "lavfi", "-i", "sine=frequency=260:sample_rate=48000:duration=1",
        "-t", "1", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", str(outro),
    )
    _run_ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
        "-c:a", "pcm_s16le", str(narration),
    )
    _run_ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=110:sample_rate=48000:duration=1",
        "-c:a", "pcm_s16le", str(music),
    )

    settings = {
        "width": 360,
        "height": 640,
        "fps": 24,
        "crf": 24,
        "subtitles": True,
        "subtitle_mode": "Texto manual",
        "manual_subtitle_text": "Prueba de subtítulos manuales",
        "auto_transitions": False,
        "watermark_enabled": True,
        "watermark_mode": "Texto",
        "watermark_text": "RILUMA",
        "watermark_opacity": 0.7,
        "watermark_size": 12,
        "watermark_position": "Abajo derecha",
        "music_ducking": True,
        "music_volume": 0.08,
        "framing": "Rellenar y recortar",
        "shot_duration": 1.0,
        "manual_order": False,
        "clip_trim_ranges": {},
    }
    logs: list[str] = []

    request = RenderRequest(
        audio_path=narration,
        clips=(clip,),
        music_path=music,
        output_path=output,
        settings=settings,
        closing_video_path=outro,
    )
    RenderProject(LegacyRenderAdapter()).execute(request, logs.append)

    assert output.is_file() and output.stat().st_size > 0
    report = json.loads(output.with_suffix(".quality.json").read_text(encoding="utf-8"))
    assert report["status"] == "pass"
    assert any("Video de cierre normalizado" in message for message in logs)
    assert any("Informe de exportación verificado" in message for message in logs)


def test_full_pipeline_auto_repairs_srt_overlay_without_modifying_source(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    narration = tmp_path / "narration.wav"
    captions = tmp_path / "captions.srt"
    output = tmp_path / "render-srt-autorepair.mp4"

    _run_ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=320x480:rate=24", "-t", "2.5",
        "-an", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(clip),
    )
    _run_ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2.2",
        "-c:a", "pcm_s16le", str(narration),
    )
    original_srt = (
        "1\n00:00:00,000 --> 00:00:01,300\n"
        "Esta es una frase de subtítulos demasiado larga para mostrarse de forma legible en un teléfono\n\n"
        "2\n00:00:01,200 --> 00:00:02,100\n"
        "La segunda frase termina aquí.\n"
    )
    captions.write_text(original_srt, encoding="utf-8")

    settings = {
        "width": 360,
        "height": 640,
        "fps": 24,
        "crf": 24,
        "subtitles": True,
        "subtitle_mode": "Archivo SRT",
        "subtitle_srt_path": str(captions),
        "subtitle_position": "Abajo",
        "subtitle_style": "Clásico",
        "subtitle_font_scale": 1.0,
        "auto_transitions": False,
        "watermark_enabled": False,
        "framing": "Rellenar y recortar",
        "shot_duration": 1.0,
        "manual_order": False,
        "clip_trim_ranges": {},
    }
    logs: list[str] = []
    request = RenderRequest(
        audio_path=narration,
        clips=(clip,),
        music_path=None,
        output_path=output,
        settings=settings,
        closing_video_path=None,
    )
    RenderProject(LegacyRenderAdapter()).execute(request, logs.append)

    assert output.is_file() and output.stat().st_size > 0
    assert captions.read_text(encoding="utf-8") == original_srt
    report = json.loads(output.with_suffix(".quality.json").read_text(encoding="utf-8"))
    auto_repair = report["editorial_auto_repair"]
    assert auto_repair["status"] == "applied_with_warnings"
    assert auto_repair["repair_count"] >= 2
    assert auto_repair["source_preserved"] is True
    assert auto_repair["scope"] == "subtitle_overlay_only"
    assert any(
        item["name"] == "subtitle_line_wrapping" and item["status"] == "applied"
        for item in report["quality_director"]["repairs"]
    )
    assert any(
        "caracteres por segundo" in warning
        for warning in report["editorial_evaluation"]["subtitles"]["warnings"]
    )
    assert any("segmentos de video se reutilizan" in message for message in logs)
