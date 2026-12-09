#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validación final del archivo exportado y medición de audio."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from clip_analysis import probe_video_profile
from media_runtime import measure_audio_loudness, probe_media
from render_pipeline_models import ExportProfile, SourceAnalysis


def verify_rendered_output(output: Path, source: SourceAnalysis,
                           profile: ExportProfile, settings: dict[str, Any],
                           progress: Callable[[int, str], None], log) -> None:
    progress(96, "Validando resolución, duración y pistas…")
    final_duration, final_types = probe_media(output)
    if "video" not in final_types or "audio" not in final_types:
        raise RuntimeError(
            "La verificación final detectó que el MP4 no contiene las pistas de video y audio esperadas."
        )
    if abs(final_duration - source.total_duration) > max(0.20, 2.0 / profile.fps):
        raise RuntimeError(
            f"La duración final ({final_duration:.2f} s) no coincide con la prevista "
            f"({source.total_duration:.2f} s). El archivo se guardó en {output}."
        )

    final_profile = probe_video_profile(output)
    if final_profile.get("width") != profile.width or final_profile.get("height") != profile.height:
        raise RuntimeError(
            f"La resolución final ({final_profile.get('width')}×{final_profile.get('height')}) "
            f"no coincide con el perfil {profile.width}×{profile.height}."
        )

    final_fps = float(final_profile.get("fps", 0.0) or 0.0)
    if final_fps > 0.0:
        fps_tolerance = max(0.15, float(profile.fps) * 0.01)
        if abs(final_fps - profile.fps) > fps_tolerance:
            raise RuntimeError(
                f"La frecuencia final ({final_fps:.3f} FPS) no coincide con el perfil "
                f"{profile.fps} FPS (tolerancia {fps_tolerance:.3f})."
            )

    output_size = output.stat().st_size
    if output_size <= 0:
        raise RuntimeError("La exportación final está vacía.")
    audio_metrics = _measure_exported_audio(output, progress, log)
    settings["_riluma_audio_metrics"] = {
        "integrated_lufs": audio_metrics.get("integrated_lufs"),
        "true_peak_dbfs": audio_metrics.get("true_peak_dbfs"),
    }
    log(
        f"Informe de exportación verificado: {final_duration:.2f} s · "
        f"{final_profile.get('width')}×{final_profile.get('height')} · "
        f"{output_size / (1024 * 1024):.1f} MiB · pista(s): {', '.join(sorted(final_types))}."
    )
    log(f"¡Listo! Video guardado en: {output}")


def _measure_exported_audio(output: Path, progress: Callable[[int, str], None], log) -> dict[str, Any]:
    progress(98, "Midiendo la calidad del audio…")
    metrics: dict[str, Any] = {"integrated_lufs": None, "true_peak_dbfs": None}
    try:
        metrics = measure_audio_loudness(output)
        integrated = metrics.get("integrated_lufs")
        peak = metrics.get("true_peak_dbfs")
        if integrated is not None:
            log(f"Medición de sonoridad EBU R128: {integrated:.1f} LUFS integrados (objetivo aproximado -16 LUFS).")
            if abs(integrated - (-16.0)) > 3.5:
                log("Aviso: la sonoridad medida se aleja del objetivo; escucha el resultado y ajusta niveles si hace falta.")
        else:
            log("Aviso: EBU R128 no pudo calcular LUFS integrados (posible audio demasiado corto o casi silencioso).")
        if peak is not None:
            log(f"Pico medido EBU R128: {peak:.1f} dBFS.")
            if peak > -0.5:
                log("Aviso: el pico de audio está cerca de 0 dBFS; conviene revisar posibles recortes o distorsión.")
    except Exception as audio_exc:
        log(f"Aviso: no se pudo medir la sonoridad final, aunque las pistas y el video son válidos: {audio_exc}")
    return metrics
