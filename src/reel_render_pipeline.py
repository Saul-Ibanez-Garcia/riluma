#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Orquestador del pipeline de renderizado backend."""
from __future__ import annotations

from pathlib import Path
import tempfile

from media_runtime import _check_cancel, find_ffmpeg
from render_pipeline_assets import prepare_render_assets
from render_pipeline_final import render_final_composition
from render_pipeline_join import join_rendered_segments
from render_pipeline_models import ExportProfile, ProgressReporter
from render_pipeline_montage import prepare_montage
from render_pipeline_segments import render_clip_segments
from render_pipeline_sources import analyze_render_sources
from render_pipeline_verification import verify_rendered_output


def _build_reel_impl(audio, clips, music, output, settings, log, cancel_event=None,
                     closing_video=None, progress_callback=None):
    """Ejecuta el render por etapas; la fachada pública conserva su contrato histórico."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("No encuentro FFmpeg. Instálalo y asegúrate de que ffmpeg esté en el PATH.")
    if not clips:
        raise RuntimeError("Añade al menos un clip de video.")

    progress = ProgressReporter(progress_callback)
    progress(3, "Analizando narración y videos…")
    profile = ExportProfile.from_settings(settings)
    log(f"Perfil de exportación: {profile.width} × {profile.height} · {profile.fps} FPS.")
    log(
        f"Presupuesto de codificación H.264: {profile.effective_encoder_threads} hilos "
        "para codificador y filtros de vídeo."
    )
    _check_cancel(cancel_event)
    output_path = Path(output).resolve()

    source = analyze_render_sources(
        audio, clips, music, output_path, settings, log,
        cancel_event=cancel_event, closing_video=closing_video, ffmpeg=ffmpeg,
    )
    montage = prepare_montage(source, settings, profile, log, cancel_event)
    progress(10, "Montaje y transiciones automáticas planificados; preparando clips…")

    with tempfile.TemporaryDirectory(prefix="riluma_") as temporary_directory:
        tmpdir = Path(temporary_directory)
        assets = prepare_render_assets(tmpdir, source, settings, profile, log, cancel_event)
        segments = render_clip_segments(
            tmpdir, ffmpeg, source, montage, settings, profile, progress, log, cancel_event
        )
        join_result = join_rendered_segments(
            tmpdir, ffmpeg, segments, montage, source.duration,
            profile, progress, log, cancel_event,
        )
        render_final_composition(
            tmpdir, ffmpeg, join_result.joined_path, source, settings,
            profile, assets, join_result, output_path, progress, log, cancel_event,
        )

    verify_rendered_output(output_path, source, profile, settings, progress, log)
