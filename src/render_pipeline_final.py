#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Codificación de la composición final y normalización del video de cierre."""
from __future__ import annotations

from pathlib import Path
import re
import subprocess
from typing import Any, Callable

from media_runtime import run
from render_helpers import _video_segment_filter
from render_pipeline_models import ExportProfile, JoinResult, RenderAssets, SourceAnalysis
from render_pipeline_filters import build_audio_filter_parts, build_video_filter_parts

def _normalize_closing_video(tmpdir: Path, ffmpeg: str, source: SourceAnalysis,
                             settings: dict[str, Any], profile: ExportProfile,
                             progress: Callable[[int, str], None], log, cancel_event=None
                             ) -> Path:
    if source.closing_video is None:
        raise ValueError("No hay video de cierre que normalizar.")
    normalized = tmpdir / "closing_normalized.mp4"
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
        "-i", str(source.closing_video), "-an",
    ]
    framing = settings.get("framing", "Rellenar y recortar")
    close_filter = _video_segment_filter(
        framing, width=profile.width, height=profile.height, fps=profile.fps
    )
    if framing == "Fondo desenfocado":
        command += [
            "-filter_complex_threads", str(profile.effective_encoder_threads),
            "-filter_complex", close_filter, "-map", "[vout]",
        ]
    else:
        command += [
            "-filter_threads", str(profile.effective_encoder_threads), "-vf", close_filter,
        ]
    command += [
        "-t", f"{source.closing_duration:.3f}", "-c:v", "libx264",
        "-threads:v", str(profile.effective_encoder_threads), "-preset", "veryfast",
        "-crf", str(profile.intermediate_crf), "-pix_fmt", "yuv420p", "-r", str(profile.fps),
        "-movflags", "+faststart", str(normalized),
    ]
    run(
        command, log, cancel_event, progress_callback=progress,
        progress_duration=source.closing_duration, progress_start=65, progress_end=70,
    )
    log(f"Video de cierre normalizado a {profile.width} × {profile.height}.")
    return normalized




def _audio_filter_compatibility_settings(ffmpeg: str, settings: dict[str, Any], log) -> dict[str, Any]:
    """Desactiva solo los filtros vocales opcionales si el FFmpeg del sistema no los trae."""
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-filters"], capture_output=True,
            text=True, timeout=8.0, check=False,
        )
        if result.returncode != 0:
            return settings
        available = set()
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2 and re.fullmatch(r"[T.][S.][C.]", parts[0]):
                available.add(parts[1])
        missing = {"afftdn", "deesser"} - available
        if missing:
            adjusted = dict(settings)
            adjusted["_audio_compatibility"] = True
            log(
                "Compatibilidad de audio: esta compilación de FFmpeg no incluye "
                f"{', '.join(sorted(missing))}; se usará una cadena vocal segura sin esos filtros."
            )
            return adjusted
    except (OSError, subprocess.TimeoutExpired):
        # No bloquea la exportación si no se puede consultar la lista de filtros.
        return settings
    return settings


def render_final_composition(tmpdir: Path, ffmpeg: str, joined: Path,
                             source: SourceAnalysis, settings: dict[str, Any],
                             profile: ExportProfile, assets: RenderAssets,
                             join_result: JoinResult, output: Path,
                             progress: Callable[[int, str], None], log, cancel_event=None) -> None:
    progress(65, "Preparando el cierre y la composición final…")
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
        "-filter_complex_threads", str(profile.effective_encoder_threads),
        "-i", str(joined), "-i", str(source.audio),
    ]
    next_input = 2
    music_index = None
    if source.music:
        music_index = next_input
        command += ["-stream_loop", "-1", "-i", str(source.music)]
        next_input += 1

    closing_video_index = None
    closing_audio_index = None
    if source.closing_video:
        normalized = _normalize_closing_video(
            tmpdir, ffmpeg, source, settings, profile, progress, log, cancel_event
        )
        closing_video_index = next_input
        command += ["-i", str(normalized)]
        next_input += 1
        if source.closing_has_audio:
            closing_audio_index = next_input
            command += ["-i", str(source.closing_video)]
            next_input += 1

    watermark_index = None
    if assets.watermark_path:
        watermark_index = next_input
        command += [
            "-loop", "1", "-framerate", str(profile.fps), "-t",
            f"{source.duration:.3f}", "-i", str(assets.watermark_path),
        ]

    video_filters, has_video_filter = build_video_filter_parts(
        settings, profile, assets.subtitle_path, assets.watermark_path,
        watermark_index, closing_video_index, join_result.main_padding, source.duration,
    )
    audio_settings = _audio_filter_compatibility_settings(ffmpeg, settings, log)
    audio_filters = build_audio_filter_parts(audio_settings, source, music_index, closing_audio_index)
    filter_parts = video_filters + audio_filters
    if has_video_filter:
        maps = ["-map", "[vout]", "-map", "[aout]"]
    else:
        maps = ["-map", "0:v:0", "-map", "[aout]"]

    command += ["-filter_complex", ";".join(filter_parts)] + maps
    command += [
        "-t", f"{source.total_duration:.3f}", "-c:v", "libx264",
        "-threads:v", str(profile.effective_encoder_threads), "-preset", "veryfast",
        "-crf", str(profile.crf), "-pix_fmt", "yuv420p", "-r", str(profile.fps),
        "-c:a", "aac", "-b:a", "192k", "-max_muxing_queue_size", "1024",
        "-movflags", "+faststart", str(output),
    ]
    progress(71, "Codificando el Reel final con audio y gráficos…")
    run(
        command, log, cancel_event, progress_callback=progress,
        progress_duration=source.total_duration, progress_start=72, progress_end=95,
    )
