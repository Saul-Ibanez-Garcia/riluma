#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Preparación de recursos gráficos temporales para el render."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from render_pipeline_models import ExportProfile, RenderAssets, SourceAnalysis
from subtitle_rendering import create_ass, create_ass_from_manual_lines, create_ass_from_srt
from transcription import _words_to_plain_text, transcribe_words
from watermark_assets import create_watermark_asset
from editorial_autorepair import repair_srt_file


def prepare_render_assets(tmpdir: Path, source: SourceAnalysis, settings: dict[str, Any],
                          profile: ExportProfile, log, cancel_event=None) -> RenderAssets:
    watermark_path = None
    if settings.get("watermark_enabled", False):
        watermark_path = tmpdir / "watermark.png"
        create_watermark_asset(
            settings.get("watermark_mode", "Texto"),
            settings.get("watermark_text", ""),
            settings.get("watermark_image", ""),
            float(settings.get("watermark_opacity", 0.85)),
            float(settings.get("watermark_size", 25.0)),
            watermark_path,
            video_width=profile.width,
            video_height=profile.height,
        )
        log(
            f"Marca de agua preparada: tamaño {float(settings.get('watermark_size', 25.0)):.0f} % "
            f"del ancho del video, opacidad {float(settings.get('watermark_opacity', 0.85))*100:.0f} %."
        )

    settings["_riluma_subtitle_profile"] = {
        "enabled": bool(settings.get("subtitles", True)),
        "mode": str(settings.get("subtitle_mode", "Automáticos (Whisper)")),
        "position": str(settings.get("subtitle_position", "Abajo")),
        "style": str(settings.get("subtitle_style", "Karaoke")),
        "font_scale": max(0.55, min(1.5, float(settings.get("subtitle_font_scale", 1.0)))),
    }
    subtitle_path = None
    if settings.get("subtitles", True):
        subtitle_path = _prepare_subtitles(tmpdir, source, settings, profile, log, cancel_event)
    return RenderAssets(subtitle_path=subtitle_path, watermark_path=watermark_path)


def _prepare_subtitles(tmpdir: Path, source: SourceAnalysis, settings: dict[str, Any],
                       profile: ExportProfile, log, cancel_event=None) -> Path:
    subtitle_path = tmpdir / "subtitles.ass"
    font_scale = max(0.55, min(1.5, float(settings.get("subtitle_font_scale", 1.0))))
    position = str(settings.get("subtitle_position", "Abajo"))
    style = str(settings.get("subtitle_style", "Karaoke"))
    mode = str(settings.get("subtitle_mode", "Automáticos (Whisper)"))

    if mode == "Texto manual":
        create_ass_from_manual_lines(
            settings.get("manual_subtitle_text", ""), source.duration, subtitle_path,
            width=profile.width, height=profile.height, font_scale=font_scale,
            position=position, style=style,
        )
        log("Subtítulos manuales cargados; el tiempo de cada frase se distribuye según la longitud del texto.")
        return subtitle_path

    if mode == "Archivo SRT":
        srt_source = Path(str(settings.get("subtitle_srt_path", "") or "")).expanduser()
        srt_for_render = srt_source
        if bool(settings.get("auto_repair_editorial", True)) and srt_source.is_file():
            repaired_srt = tmpdir / "subtitles_editorial_repaired.srt"
            try:
                repair_report = repair_srt_file(srt_source, repaired_srt, source.duration)
                settings["_riluma_subtitle_repair_report"] = repair_report
                # Se conserva solo dentro del trabajo en memoria para que el
                # informe posterior evalúe exactamente el archivo renderizado.
                settings["_riluma_effective_subtitle_text"] = repaired_srt.read_text(encoding="utf-8-sig")
                if repair_report.get("repair_count", 0) > 0:
                    srt_for_render = repaired_srt
                    log(
                        "Auto-revisión editorial: se corrigieron "
                        f"{repair_report['repair_count']} detalle(s) de subtítulos; "
                        "el SRT original permanece intacto y los segmentos de video se reutilizan."
                    )
                    for repair in repair_report.get("repairs", []):
                        log(f"Auto-reparación — {repair['name']} en cue {repair['cue']}: {repair['detail']}")
                elif repair_report.get("manual_review"):
                    log(
                        "Auto-revisión editorial: hay solapamientos de subtítulos que podrían ser intencionales; "
                        "se conservan para revisión y no se modifican."
                    )
            except Exception as repair_exc:
                settings["_riluma_subtitle_repair_report"] = {
                    "schema_version": 1,
                    "status": "not_applied",
                    "repair_count": 0,
                    "repairs": [],
                    "manual_review": [],
                    "warnings_after": [],
                    "remaining_warning_count": None,
                    "source_preserved": True,
                    "scope": "subtitle_overlay_only",
                    "failure_type": type(repair_exc).__name__,
                }
                log(
                    "Aviso: no se pudo aplicar la auto-revisión de subtítulos; "
                    f"se utilizará el SRT original ({type(repair_exc).__name__})."
                )
        create_ass_from_srt(
            srt_for_render, source.duration, subtitle_path,
            width=profile.width, height=profile.height, font_scale=font_scale,
            position=position, style=style,
        )
        log("Subtítulos SRT cargados respetando los tiempos de cada frase.")
        return subtitle_path

    words = source.narration_words
    if words is None:
        words = transcribe_words(
            source.audio, log, cancel_event,
            model_size=settings.get("whisper_model", "medium"),
            language=settings.get("whisper_language", "es"),
            prompt=settings.get("whisper_prompt", ""),
            accuracy=settings.get("whisper_accuracy", "balanced"),
        )
    settings["_delivery_transcript_text"] = _words_to_plain_text(words)
    create_ass(
        words, subtitle_path, width=profile.width, height=profile.height,
        font_scale=font_scale, position=position, style=style,
    )
    return subtitle_path
