#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fachada de compatibilidad para el motor de Riluma.

La implementación vive en módulos por dominio. Este archivo expone una fachada
de compatibilidad que pueden consumir servicios y herramientas externas.
"""
from pathlib import Path
import os

from reel_constants import APP_NAME, APP_VERSION, VIDEO_EXTS, AUDIO_EXTS, IMAGE_EXTS, WIDTH, HEIGHT, FPS
from media_runtime import (
    GenerationCancelled, _check_cancel, find_ffmpeg, find_ffprobe,
    run, probe_media, measure_audio_loudness, probe_stream_durations, escape_filter_path,
)
from subtitle_rendering import (
    _ass_escape, _is_attention_word, _format_subtitle_word, _format_subtitle_caption,
    _subtitle_header, SUBTITLE_STYLE_PRESETS, create_ass, create_ass_from_srt,
    create_ass_from_manual_lines,
)
from transcription import transcribe_words, _words_to_plain_text
from watermark_assets import _font_candidates, create_watermark_asset
from clip_analysis import (
    _detect_scene_boundaries, _video_profile_cache_path, _load_video_profile_cache,
    _parse_frame_rate, _save_video_profile_cache, probe_video_profile, _clip_quality_score,
    _order_for_visual_variety, _duration_prefix_sums, _allocate_unique_takes,
    _sample_frame_quality, _choose_segment_start,
)
from audio_visual_analysis import (
    deduplicate_identical_files, _waveform_sample_rate, _waveform_envelope,
    render_audio_waveform, _fingerprint_hamming, _perceptual_fingerprint,
    _fingerprints_look_same, deduplicate_visually_similar_files,
)
from subtitle_timing import (
    _format_srt_timestamp, _parse_srt_timestamp, analyze_srt_timing,
    format_ass_timestamp, validate_srt_text, word_timestamps_to_srt,
)
from render_helpers import _video_segment_filter, _ffconcat_escape, _overlay_coordinates
from montage_planner import plan_unique_montage
from subtitle_preview import render_subtitle_preview
from quality_report import write_export_quality_report
from quality_director import run_quality_director

# Exporta explícitamente los símbolos históricos de la fachada; no son imports muertos.
__all__ = [
    "APP_NAME", "APP_VERSION", "VIDEO_EXTS", "AUDIO_EXTS", "IMAGE_EXTS", "WIDTH", "HEIGHT", "FPS",
    "GenerationCancelled", "_check_cancel", "find_ffmpeg", "find_ffprobe",
    "run", "probe_media", "measure_audio_loudness", "probe_stream_durations", "escape_filter_path",
    "_ass_escape", "_is_attention_word", "_format_subtitle_word", "_format_subtitle_caption",
    "_subtitle_header", "SUBTITLE_STYLE_PRESETS", "create_ass", "create_ass_from_srt",
    "create_ass_from_manual_lines",
    "transcribe_words", "_words_to_plain_text", "_font_candidates", "create_watermark_asset",
    "_detect_scene_boundaries", "_video_profile_cache_path", "_load_video_profile_cache",
    "_parse_frame_rate", "_save_video_profile_cache", "probe_video_profile", "_clip_quality_score",
    "_order_for_visual_variety", "_duration_prefix_sums", "_allocate_unique_takes", "_sample_frame_quality",
    "_choose_segment_start", "deduplicate_identical_files", "_waveform_sample_rate", "_waveform_envelope",
    "render_audio_waveform", "_fingerprint_hamming", "_perceptual_fingerprint", "_fingerprints_look_same",
    "deduplicate_visually_similar_files", "_format_srt_timestamp", "_parse_srt_timestamp",
    "analyze_srt_timing", "format_ass_timestamp", "validate_srt_text", "word_timestamps_to_srt",
    "_video_segment_filter", "_ffconcat_escape", "_overlay_coordinates", "plan_unique_montage",
    "render_subtitle_preview", "write_export_quality_report", "run_quality_director", "_build_reel_impl", "build_reel",
]


def _build_reel_impl(audio, clips, music, output, settings, log, cancel_event=None, closing_video=None,
                     progress_callback=None):
    """Compatibilidad pública: delega el renderizado en el módulo especializado."""
    from reel_render_pipeline import _build_reel_impl as render_impl
    return render_impl(audio, clips, music, output, settings, log, cancel_event=cancel_event,
                       closing_video=closing_video, progress_callback=progress_callback)



def build_reel(audio, clips, music, output, settings, log, cancel_event=None, closing_video=None,
               progress_callback=None):
    """Genera a un archivo temporal y solo reemplaza el destino tras validar el MP4.

    Esto conserva cualquier archivo de salida previo si FFmpeg falla, se cancela
    el trabajo o la validación del archivo resultante no pasa.
    """
    import uuid

    target = Path(output).expanduser().absolute()
    if not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.is_dir():
        raise RuntimeError(f"El destino seleccionado es un directorio, no un archivo: {target}")

    clip_list = list(clips or [])
    sources = [audio, *clip_list]
    if music:
        sources.append(music)
    if closing_video:
        sources.append(closing_video)
    if settings.get("watermark_enabled", False) and settings.get("watermark_mode", "Texto") == "Imagen":
        watermark_image = str(settings.get("watermark_image", "") or "").strip()
        if watermark_image:
            sources.append(watermark_image)
    target_key = os.path.normcase(str(target.resolve(strict=False)))
    for source in sources:
        if not source:
            continue
        source_path = Path(source).expanduser()
        if target_key == os.path.normcase(str(source_path.resolve(strict=False))):
            raise RuntimeError(f"El archivo de salida no puede coincidir con un archivo de entrada: {source_path}")

    # El temporal está en la misma carpeta para que os.replace sea atómico en el mismo volumen.
    staging = target.with_name(f".{target.stem}.render-{uuid.uuid4().hex}.mp4")

    def forwarded_log(message):
        text = str(message).replace(str(staging), str(target))
        # La confirmación de éxito solo se muestra después de hacer el commit atómico.
        if text.startswith("¡Listo! Video guardado en:"):
            return
        log(text)

    try:
        impl_kwargs = {"cancel_event": cancel_event, "closing_video": closing_video}
        if progress_callback is not None:
            impl_kwargs["progress_callback"] = progress_callback
        _build_reel_impl(audio, clip_list, music, staging, settings, forwarded_log, **impl_kwargs)
        if not staging.is_file() or staging.stat().st_size <= 0:
            raise RuntimeError("El renderizador terminó sin producir un MP4 válido en el archivo temporal.")
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled("Generación cancelada antes de confirmar el archivo final.")
        os.replace(staging, target)
        report_settings = dict(settings or {})
        if progress_callback is not None:
            try:
                progress_callback(97, "Revisando la calidad final del Reel…")
            except Exception:
                pass
        try:
            director_report = run_quality_director(target, report_settings, log)
            report_settings["_riluma_quality_director"] = director_report
            director_metrics = director_report.get("audio_metrics")
            if isinstance(director_metrics, dict):
                report_settings["_riluma_audio_metrics"] = director_metrics
        except Exception as director_exc:
            # El Quality Director es auxiliar: una revisión fallida nunca invalida
            # un MP4 que ya fue exportado y confirmado de forma atómica.
            log(f"Aviso: Quality Director no pudo completar la revisión: {director_exc}")
        try:
            report_path, report = write_export_quality_report(target, report_settings)
            log(f"Informe de calidad guardado: {report_path.name} · estado: {report['status']} · advertencias: {report['warning_count']}.")
            for item in report["checks"]:
                if item["status"] == "warning":
                    log(f"Control de calidad — aviso ({item['name']}): {item['detail']}")
                elif item["status"] == "not_checked":
                    log(f"Control de calidad — no comprobado ({item['name']}): {item['detail']}")
        except Exception as report_exc:
            # El video ya fue validado y confirmado atómicamente; un informe auxiliar
            # fallido no debe convertir una exportación válida en un falso error.
            log(f"Aviso: el video se guardó, pero no se pudo crear el informe de calidad: {report_exc}")
        if progress_callback is not None:
            try:
                progress_callback(99, "Archivo verificado y guardado…")
            except Exception:
                pass
        log(f"¡Listo! Video guardado en: {target}")
    except BaseException:
        try:
            staging.unlink(missing_ok=True)
        except OSError:
            pass
        raise
