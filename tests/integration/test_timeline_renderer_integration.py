from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from media_runtime import find_ffmpeg, probe_media
from riluma_backend.application.timeline_renderer import render_timeline_document
from riluma_backend.application.timeline_preview import (
    render_timeline_preview,
    render_timeline_preview_incremental,
)
from riluma_backend.infrastructure.ffmpeg_timeline_runtime import FfmpegTimelineRenderRuntime
from riluma_backend.domain.timeline_models import (
    TimelineAsset,
    TimelineClip,
    TimelineDocument,
    TimelineTrack,
    TimelineEffect,
    TransformKeyframe,
)


@pytest.mark.integration
def test_ffmpeg_renders_a_real_multipista_project_with_audio_and_alpha_overlay(tmp_path: Path):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("FFmpeg no está instalado en este entorno de prueba.")

    video_source = tmp_path / "source.mp4"
    audio_source = tmp_path / "music.wav"
    overlay_source = tmp_path / "overlay.png"
    output = tmp_path / "export.mp4"
    preview_output = tmp_path / "monitor-preview.mp4"

    subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=128x72:r=12:d=1",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(video_source),
        ],
        check=True, capture_output=True, text=True,
    )
    subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
            "-c:a", "pcm_s16le", str(audio_source),
        ],
        check=True, capture_output=True, text=True,
    )

    overlay = Image.new("RGBA", (64, 36), (0, 0, 0, 0))
    ImageDraw.Draw(overlay).rectangle((0, 0, 63, 35), fill=(255, 0, 0, 150))
    overlay.save(overlay_source)

    video_asset = TimelineAsset("video", str(video_source), "video", 1.0)
    image_asset = TimelineAsset("overlay", str(overlay_source), "image", 1.0)
    audio_asset = TimelineAsset("audio", str(audio_source), "audio", 1.0)

    video_track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 1,
        clips=(TimelineClip("video-clip", "video", "video-1", 0.0, 0.0, 1.0),),
    )
    overlay_track = TimelineTrack(
        "overlay-1", "Superposición 1", "overlay", 0,
        clips=(TimelineClip("overlay-clip", "overlay", "overlay-1", 0.25, 0.0, 0.5),),
    )
    audio_track = TimelineTrack(
        "audio-1", "Audio 1", "audio", 2,
        clips=(TimelineClip("audio-clip", "audio", "audio-1", 0.0, 0.0, 1.0),),
    )
    document = TimelineDocument(
        "Proyecto real", width=128, height=72, frame_rate=12.0,
        assets=(video_asset, image_asset, audio_asset),
        tracks=(video_track, overlay_track, audio_track),
    )

    progress: list[tuple[int, str]] = []
    rendered = render_timeline_document(
        document,
        output,
        runtime=FfmpegTimelineRenderRuntime(),
        progress_callback=lambda value, message: progress.append((value, message)),
    )

    duration, streams = probe_media(rendered)
    assert rendered == output.resolve()
    assert rendered.is_file() and rendered.stat().st_size > 0
    assert {"video", "audio"} <= streams
    assert 0.8 <= duration <= 1.3
    assert progress and progress[-1][0] == 100


    preview_progress: list[tuple[int, str]] = []
    preview = render_timeline_preview(
        document,
        preview_output,
        runtime=FfmpegTimelineRenderRuntime(),
        progress_callback=lambda value, message: preview_progress.append((value, message)),
    )
    preview_duration, preview_streams = probe_media(preview)
    assert preview == preview_output.resolve()
    assert preview.is_file() and preview.stat().st_size > 0
    assert {"video", "audio"} <= preview_streams
    assert 0.8 <= preview_duration <= 1.3
    assert preview_progress and preview_progress[-1][0] == 100

    incremental_output = tmp_path / "monitor-incremental.mp4"
    incremental_progress: list[tuple[int, str]] = []
    incremental_preview = render_timeline_preview_incremental(
        document,
        incremental_output,
        runtime=FfmpegTimelineRenderRuntime(),
        cache_directory=tmp_path / "preview-cache",
        segment_seconds=0.5,
        progress_callback=lambda value, message: incremental_progress.append((value, message)),
    )
    incremental_duration, incremental_streams = probe_media(incremental_preview)
    assert incremental_preview == incremental_output.resolve()
    assert incremental_preview.is_file() and incremental_preview.stat().st_size > 0
    assert {"video", "audio"} <= incremental_streams
    assert 0.8 <= incremental_duration <= 1.3
    assert incremental_progress and incremental_progress[-1][0] == 100


@pytest.mark.integration
def test_ffmpeg_renders_animated_transform_keyframes(tmp_path: Path):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("FFmpeg no está instalado en este entorno de prueba.")

    source = tmp_path / "animated-source.mp4"
    output = tmp_path / "animated-output.mp4"
    subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=128x72:r=12:d=1",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(source),
        ],
        check=True, capture_output=True, text=True,
    )

    asset = TimelineAsset("video", str(source), "video", 1.0)
    clip = TimelineClip(
        "animated-clip", "video", "video-1", 0.0, 0.0, 1.0,
        keyframes=(
            TransformKeyframe(
                0.0, position_x=0.0, position_y=0.0,
                scale_x=1.0, scale_y=1.0,
                rotation_degrees=0.0, opacity=1.0,
                interpolation="ease_in_out",
            ),
            TransformKeyframe(
                0.95, position_x=18.0, position_y=-8.0,
                scale_x=1.2, scale_y=0.85,
                rotation_degrees=18.0, opacity=0.4,
            ),
        ),
    )
    track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0, clips=(clip,),
    )
    document = TimelineDocument(
        "Animación", width=128, height=72, frame_rate=12.0,
        assets=(asset,), tracks=(track,),
    )

    rendered = render_timeline_document(
        document, output, runtime=FfmpegTimelineRenderRuntime(),
    )
    duration, streams = probe_media(rendered)

    assert rendered == output.resolve()
    assert rendered.is_file() and rendered.stat().st_size > 0
    assert "video" in streams
    assert 0.8 <= duration <= 1.2



@pytest.mark.integration
def test_ffmpeg_renders_real_glow_and_soft_masks_in_export_and_preview(tmp_path: Path):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("FFmpeg no está instalado en este entorno de prueba.")
    source = tmp_path / "glow-source.mp4"
    output = tmp_path / "glow-export.mp4"
    preview_output = tmp_path / "glow-preview.mp4"
    subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=128x72:rate=12:duration=1",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ],
        check=True, capture_output=True, text=True,
    )
    asset = TimelineAsset("glow-source", str(source), "video", 1.0)
    clip = TimelineClip(
        "glow-clip", "glow-source", "video-1", 0.0, 0.0, 1.0,
        effects=(
            TimelineEffect("glow", "glow", {"amount": 0.7, "radius": 12.0, "threshold": 0.55}),
            TimelineEffect("ellipse", "ellipse_mask", {
                "center_x": 0.5, "center_y": 0.5, "width": 0.9, "height": 0.9,
                "feather": 0.08, "invert": 0.0,
            }),
            TimelineEffect("rect", "rectangle_mask", {
                "center_x": 0.5, "center_y": 0.5, "width": 0.94, "height": 0.94,
                "feather": 0.06, "invert": 0.0,
            }),
        ),
    )
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,))
    document = TimelineDocument(
        "Glow y máscaras", width=128, height=72, frame_rate=12.0,
        assets=(asset,), tracks=(track,),
    )
    rendered = render_timeline_document(document, output, runtime=FfmpegTimelineRenderRuntime())
    preview = render_timeline_preview(document, preview_output, runtime=FfmpegTimelineRenderRuntime())
    duration, streams = probe_media(rendered)
    preview_duration, preview_streams = probe_media(preview)
    assert rendered.is_file() and rendered.stat().st_size > 0
    assert preview.is_file() and preview.stat().st_size > 0
    assert "video" in streams and "video" in preview_streams
    assert 0.8 <= duration <= 1.2
    assert 0.8 <= preview_duration <= 1.2
