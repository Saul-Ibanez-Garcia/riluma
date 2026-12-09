#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Quality Director: revisión posterior del Reel y reparaciones conservadoras.

El módulo trabaja sobre el archivo ya renderizado. Detecta tramos negros,
posibles congelamientos, silencios largos y errores de decodificación. Solo
modifica automáticamente el audio cuando una medición EBU R128 confirma un
pico verdadero excesivo; la reparación se prepara en un temporal y reemplaza
el original únicamente después de validar duración, pistas y mejora de pico.
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any, Callable

from media_runtime import find_ffmpeg, measure_audio_loudness, probe_media

_NUMBER = r"(-?(?:\d+(?:\.\d*)?|\.\d+))"
_BLACK_RE = re.compile(
    rf"black_start:\s*{_NUMBER}\s+black_end:\s*{_NUMBER}\s+black_duration:\s*{_NUMBER}",
    re.IGNORECASE,
)
_FREEZE_START_RE = re.compile(rf"freeze_start:\s*{_NUMBER}", re.IGNORECASE)
_FREEZE_DURATION_RE = re.compile(rf"freeze_duration:\s*{_NUMBER}", re.IGNORECASE)
_FREEZE_END_RE = re.compile(rf"freeze_end:\s*{_NUMBER}", re.IGNORECASE)
_SILENCE_START_RE = re.compile(rf"silence_start:\s*{_NUMBER}", re.IGNORECASE)
_SILENCE_END_RE = re.compile(
    rf"silence_end:\s*{_NUMBER}.*?silence_duration:\s*{_NUMBER}", re.IGNORECASE,
)
_DECODE_ERROR_RE = re.compile(
    r"error while decoding|corrupt decoded frame|invalid data found when processing input|decode_slice_header error",
    re.IGNORECASE,
)


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _parse_intervals(output: str) -> dict[str, list[dict[str, float]]]:
    """Extrae intervalos de los mensajes de blackdetect/freezedetect/silencedetect."""
    black = [
        {"start": float(match.group(1)), "end": float(match.group(2)), "duration": float(match.group(3))}
        for match in _BLACK_RE.finditer(output)
    ]

    freeze_starts = [float(match.group(1)) for match in _FREEZE_START_RE.finditer(output)]
    freeze_durations = [float(match.group(1)) for match in _FREEZE_DURATION_RE.finditer(output)]
    freeze_ends = [float(match.group(1)) for match in _FREEZE_END_RE.finditer(output)]
    freezes: list[dict[str, float]] = []
    for index, start in enumerate(freeze_starts):
        duration = freeze_durations[index] if index < len(freeze_durations) else None
        if duration is not None:
            end = start + duration
        elif index < len(freeze_ends):
            end = freeze_ends[index]
            duration = max(0.0, end - start)
        else:
            continue
        if math.isfinite(start) and math.isfinite(end) and duration > 0:
            freezes.append({"start": start, "end": end, "duration": duration})

    silence_starts = [float(match.group(1)) for match in _SILENCE_START_RE.finditer(output)]
    silences: list[dict[str, float]] = []
    for match in _SILENCE_END_RE.finditer(output):
        end, duration = float(match.group(1)), float(match.group(2))
        if not silence_starts:
            continue
        start = silence_starts.pop(0)
        if math.isfinite(start) and math.isfinite(end) and duration > 0:
            silences.append({"start": start, "end": end, "duration": duration})

    return {"black": black, "freeze": freezes, "silence": silences}


def _is_interior(interval: dict[str, float], duration: float) -> bool:
    """Ignora deliberadamente negro/silencio/congelamiento en los bordes del Reel."""
    margin = min(1.0, max(0.45, duration * 0.025))
    return interval["start"] >= margin and interval["end"] <= max(margin, duration - margin)


def _check(name: str, status: str, detail: str) -> dict[str, str]:
    return {"name": name, "status": status, "detail": str(detail)}


def _inspect_render(path: Path, ffmpeg: str, duration: float) -> tuple[list[dict[str, str]], dict[str, Any]]:
    timeout = max(45, min(360, int(duration * 3.0 + 30)))
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-loglevel", "info",
        "-i", str(path), "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", "blackdetect=d=0.35:pix_th=0.10:pic_th=0.98,freezedetect=n=-50dB:d=3.0",
        "-af", "silencedetect=noise=-48dB:d=2.5", "-f", "null", "-",
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [
            _check("decode_integrity", "not_checked", f"No se completó el análisis del video: {type(exc).__name__}."),
            _check("visual_anomalies", "not_checked", "No se pudieron analizar los fotogramas."),
            _check("audio_silence", "not_checked", "No se pudo analizar el audio."),
        ], {"black": [], "freeze": [], "silence": []}

    combined = (result.stderr or "") + "\n" + (result.stdout or "")
    intervals = _parse_intervals(combined)
    decode_error = result.returncode != 0 or bool(_DECODE_ERROR_RE.search(combined))
    checks = [
        _check(
            "decode_integrity", "warning" if decode_error else "pass",
            "FFmpeg encontró errores durante la decodificación; revisa los segmentos afectados."
            if decode_error else "El archivo se decodificó completo sin errores reportados.",
        )
    ]

    interior_black = [
        item for item in intervals["black"]
        if item["duration"] >= 0.40 and _is_interior(item, duration)
    ]
    if interior_black:
        summary = ", ".join(
            f"{item['start']:.2f}–{item['end']:.2f} s ({item['duration']:.2f} s)"
            for item in interior_black[:5]
        )
        checks.append(_check(
            "black_segments", "warning",
            f"Se detectaron tramos negros dentro del Reel: {summary}. No se recortan automáticamente porque podrían ser transiciones intencionales.",
        ))
    else:
        checks.append(_check("black_segments", "pass", "No se detectaron tramos negros interiores prolongados."))

    interior_freezes = [
        item for item in intervals["freeze"]
        if item["duration"] >= 3.0 and _is_interior(item, duration)
    ]
    if interior_freezes:
        summary = ", ".join(
            f"{item['start']:.2f}–{item['end']:.2f} s ({item['duration']:.2f} s)"
            for item in interior_freezes[:5]
        )
        checks.append(_check(
            "possible_freezes", "info",
            f"Posibles planos estáticos prolongados: {summary}. Pueden ser imágenes o pausas narrativas intencionales; requieren revisión visual.",
        ))
    else:
        checks.append(_check("possible_freezes", "pass", "No se detectaron congelamientos prolongados interiores."))

    interior_silence = [
        item for item in intervals["silence"]
        if item["duration"] >= 2.5 and _is_interior(item, duration)
    ]
    severe_silence = [item for item in interior_silence if item["duration"] >= 6.0]
    if severe_silence:
        summary = ", ".join(
            f"{item['start']:.2f}–{item['end']:.2f} s ({item['duration']:.2f} s)"
            for item in severe_silence[:5]
        )
        status = "warning"
        detail = f"Se detectaron silencios interiores largos: {summary}. Comprueba si son intencionales."
    elif interior_silence:
        summary = ", ".join(
            f"{item['start']:.2f}–{item['end']:.2f} s"
            for item in interior_silence[:5]
        )
        status = "info"
        detail = f"Hay pausas de audio: {summary}. Pueden ser deliberadas."
    else:
        status = "pass"
        detail = "No se detectaron silencios interiores prolongados."
    checks.append(_check("audio_silence", status, detail))
    return checks, intervals


def _repair_excessive_peak(
    path: Path,
    ffmpeg: str,
    duration: float,
    before_metrics: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Corrige niveles excesivos transaccionalmente; nunca altera el original si falla."""
    before_peak = _finite(before_metrics.get("true_peak_dbfs"))
    before_loudness = _finite(before_metrics.get("integrated_lufs"))
    loudness_too_high = before_loudness is not None and before_loudness > -12.0
    peak_too_high = before_peak is not None and before_peak > -0.5
    if not loudness_too_high and not peak_too_high:
        return {"name": "audio_level_repair", "status": "not_needed", "detail": "La sonoridad y el pico están dentro del margen seguro."}, None

    # Si la mezcla está muy alta, EBU R128 reduce el nivel general y controla
    # picos en una misma pasada. Para picos aislados se usa un limitador suave.
    repair_name = "audio_loudness_normalization" if loudness_too_high else "audio_peak_limiter"
    audio_filter = (
        "loudnorm=I=-16:TP=-1.5:LRA=9"
        if loudness_too_high
        else "alimiter=limit=0.84:attack=5:release=90:level=false:latency=true"
    )
    temporary = path.with_name(f".{path.stem}.quality-fix-{uuid.uuid4().hex}.mp4")
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
        "-i", str(path), "-map", "0:v:0", "-map", "0:a:0", "-map_metadata", "0",
        "-c:v", "copy", "-af", audio_filter,
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(temporary),
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace",
            timeout=max(45, min(240, int(duration * 2.0 + 30))), check=False,
        )
        if result.returncode != 0 or not temporary.is_file() or temporary.stat().st_size <= 0:
            detail = (result.stderr or "FFmpeg no generó el archivo corregido.").replace(str(path), path.name).strip()[-500:]
            return {"name": repair_name, "status": "not_applied", "detail": detail}, None

        repaired_duration, repaired_tracks = probe_media(temporary)
        if not {"video", "audio"}.issubset(repaired_tracks):
            return {"name": repair_name, "status": "not_applied", "detail": "La copia corregida no conserva las pistas esperadas."}, None
        if abs(float(repaired_duration) - duration) > 0.25:
            return {"name": repair_name, "status": "not_applied", "detail": "La copia corregida cambió la duración más de 250 ms."}, None

        after_metrics = measure_audio_loudness(temporary, timeout=90)
        after_peak = _finite(after_metrics.get("true_peak_dbfs"))
        after_loudness = _finite(after_metrics.get("integrated_lufs"))
        peak_ok = after_peak is not None and after_peak <= -0.5
        if loudness_too_high:
            loudness_ok = after_loudness is not None and -20.0 <= after_loudness <= -12.0
            improved = loudness_ok and peak_ok
        else:
            improved = (
                peak_ok and before_peak is not None
                and after_peak < before_peak - 0.1
            )
        if not improved:
            return {
                "name": repair_name, "status": "not_applied",
                "detail": "La corrección no alcanzó los márgenes de sonoridad y pico; se conservó el archivo original.",
            }, None

        os.replace(temporary, path)
        if loudness_too_high:
            detail = (
                f"Sonoridad normalizada de {before_loudness:.2f} a {after_loudness:.2f} LUFS "
                f"y pico a {after_peak:.2f} dBFS; video conservado sin recodificar."
            )
        else:
            detail = f"Pico verdadero corregido de {before_peak:.2f} a {after_peak:.2f} dBFS; video conservado sin recodificar."
        return {"name": repair_name, "status": "applied", "detail": detail}, after_metrics
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
        return {
            "name": "audio_level_repair", "status": "not_applied",
            "detail": f"No se pudo corregir el nivel; se conservó el archivo original ({type(exc).__name__}).",
        }, None
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def run_quality_director(
    output: str | Path,
    settings: dict[str, Any] | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Revisa el archivo exportado y aplica únicamente reparaciones de audio verificadas.

    El resultado no contiene rutas absolutas ni datos personales. Los hallazgos
    visuales ambiguos se documentan, pero no se modifican automáticamente.
    """
    emit = log or (lambda _message: None)
    path = Path(output).expanduser().resolve()
    checks: list[dict[str, str]] = []
    repairs: list[dict[str, str]] = []
    result: dict[str, Any] = {
        "schema_version": 3,
        "status": "incomplete",
        "checks": checks,
        "repairs": repairs,
        "audio_metrics": {"integrated_lufs": None, "true_peak_dbfs": None},
        "duration_seconds": None,
        "editorial_evaluation": None,
        "editorial_score": None,
        "editorial_auto_repair": None,
        "scene_auto_repair": None,
    }
    try:
        if not path.is_file() or path.stat().st_size <= 0:
            checks.append(_check("output_exists", "warning", "No existe un archivo de salida válido para revisar."))
            result["status"] = "warning"
            return result
        duration_raw, tracks = probe_media(path)
        duration = _finite(duration_raw) or 0.0
        result["duration_seconds"] = round(duration, 3) if duration > 0 else None
        checks.append(_check(
            "output_tracks", "pass" if {"video", "audio"}.issubset(tracks) else "warning",
            "El archivo contiene video y audio." if {"video", "audio"}.issubset(tracks)
            else f"Pistas detectadas: {', '.join(sorted(tracks)) or 'ninguna'}.",
        ))

        ffmpeg = find_ffmpeg()
        if not ffmpeg or duration <= 0:
            checks.append(_check("decode_integrity", "not_checked", "No se dispone de FFmpeg o la duración no es válida."))
            checks.append(_check("black_segments", "not_checked", "No se pudo analizar el video."))
            checks.append(_check("possible_freezes", "not_checked", "No se pudo analizar el video."))
            checks.append(_check("audio_silence", "not_checked", "No se pudo analizar el audio."))
        else:
            scan_checks, intervals = _inspect_render(path, ffmpeg, duration)
            checks.extend(scan_checks)
            result["detected_intervals"] = {
                key: [
                    {name: round(value, 3) for name, value in interval.items()}
                    for interval in value_list[:20]
                ]
                for key, value_list in intervals.items()
            }

        supplied_metrics = (settings or {}).get("_riluma_audio_metrics")
        if not isinstance(supplied_metrics, dict):
            try:
                supplied_metrics = measure_audio_loudness(path, timeout=90)
            except Exception:
                supplied_metrics = {}
        metrics = {
            "integrated_lufs": _finite(supplied_metrics.get("integrated_lufs")),
            "true_peak_dbfs": _finite(supplied_metrics.get("true_peak_dbfs")),
        }
        result["audio_metrics"] = metrics
        peak = metrics["true_peak_dbfs"]
        integrated = metrics["integrated_lufs"]
        loudness_too_high = integrated is not None and integrated > -12.0
        peak_too_high = peak is not None and peak > -0.5
        if "audio" not in tracks:
            checks.append(_check("audio_loudness", "warning", "No existe una pista de audio que pueda evaluarse."))
            checks.append(_check("audio_peak", "warning", "No existe una pista de audio que pueda evaluarse."))
            repairs.append({"name": "audio_level_repair", "status": "not_attempted", "detail": "No hay pista de audio."})
        else:
            if integrated is None:
                checks.append(_check("audio_loudness", "not_checked", "No se pudo medir la sonoridad integrada."))
            elif loudness_too_high or integrated < -20.0:
                checks.append(_check(
                    "audio_loudness", "warning",
                    f"Sonoridad: {integrated:.2f} LUFS; se recomienda un rango orientativo de -20 a -12 LUFS.",
                ))
            else:
                checks.append(_check("audio_loudness", "pass", f"Sonoridad: {integrated:.2f} LUFS."))

            if peak is None:
                checks.append(_check("audio_peak", "not_checked", "No se pudo medir el pico verdadero."))
            elif peak_too_high:
                checks.append(_check("audio_peak", "warning", f"Pico verdadero: {peak:.2f} dBFS; supera el margen de -0.5 dBFS."))
            else:
                checks.append(_check("audio_peak", "pass", f"Pico verdadero: {peak:.2f} dBFS."))

            if (loudness_too_high or peak_too_high) and ffmpeg:
                repair, repaired_metrics = _repair_excessive_peak(path, ffmpeg, duration, metrics)
                repairs.append(repair)
                if repaired_metrics is not None:
                    metrics = {
                        "integrated_lufs": _finite(repaired_metrics.get("integrated_lufs")),
                        "true_peak_dbfs": _finite(repaired_metrics.get("true_peak_dbfs")),
                    }
                    result["audio_metrics"] = metrics
                    repaired_integrated = metrics["integrated_lufs"]
                    repaired_peak = metrics["true_peak_dbfs"]
                    checks[:] = [item for item in checks if item["name"] not in {"audio_loudness", "audio_peak"}]
                    checks.append(_check("audio_loudness", "pass", f"Sonoridad corregida: {repaired_integrated:.2f} LUFS."))
                    checks.append(_check("audio_peak", "pass", f"Pico corregido: {repaired_peak:.2f} dBFS."))
                elif repair["status"] == "not_applied":
                    checks.append(_check("audio_level_repair", "warning", repair["detail"]))
            elif not loudness_too_high and not peak_too_high:
                repairs.append({"name": "audio_level_repair", "status": "not_needed", "detail": "Los niveles de audio están dentro del margen definido."})
            elif loudness_too_high and peak is None:
                repairs.append({"name": "audio_level_repair", "status": "not_attempted", "detail": "Falta una medición fiable del pico y la sonoridad."})

        scene_repair = (settings or {}).get("_riluma_scene_repair_report") if isinstance(settings, dict) else None
        if isinstance(scene_repair, dict):
            safe_scene_repair = {
                "status": str(scene_repair.get("status", "not_available")),
                "attempted_scene_count": max(0, int(scene_repair.get("attempted_scene_count", 0) or 0)),
                "replacement_count": max(0, int(scene_repair.get("replacement_count", 0) or 0)),
                "iteration_count": max(0, int(scene_repair.get("iteration_count", 0) or 0)),
                "max_iterations": max(0, int(scene_repair.get("max_iterations", 0) or 0)),
                "initial_montage_score": _finite(scene_repair.get("initial_montage_score")),
                "final_montage_score": _finite(scene_repair.get("final_montage_score")),
                "score_improvement": _finite(scene_repair.get("score_improvement")),
                "initial_weak_scene_count": max(0, int(scene_repair.get("initial_weak_scene_count", 0) or 0)),
                "final_weak_scene_count": max(0, int(scene_repair.get("final_weak_scene_count", 0) or 0)),
                "measured_scene_count": max(0, int(scene_repair.get("measured_scene_count", 0) or 0)),
                "stop_reason": str(scene_repair.get("stop_reason", "not_reported"))[:80],
                "iteration_history": [
                    {
                        "iteration": max(0, int(item.get("iteration", 0) or 0)),
                        "scene_index": max(1, int(item.get("scene_index", 1) or 1)),
                        "action": str(item.get("action", "not_checked"))[:40],
                        "scene_score_before": _finite(item.get("scene_score_before")),
                        "scene_score_after": _finite(item.get("scene_score_after")),
                        "montage_score_before": _finite(item.get("montage_score_before")),
                        "montage_score_after": _finite(item.get("montage_score_after")),
                        "reason": str(item.get("reason", ""))[:300],
                    }
                    for item in scene_repair.get("iteration_history", [])[:8]
                    if isinstance(item, dict)
                ],
                "pending_weak_scenes": [
                    {
                        "scene_index": max(1, int(item.get("scene_index", 1) or 1)),
                        "score": _finite(item.get("score")),
                        "alternative_count": max(0, int(item.get("alternative_count", 0) or 0)),
                    }
                    for item in scene_repair.get("pending_weak_scenes", [])[:20]
                    if isinstance(item, dict)
                ],
                "replacements": [
                    {
                        "scene_index": max(1, int(item.get("scene_index", 1) or 1)),
                        "status": str(item.get("status", "replaced")),
                        "before_score": _finite(item.get("before_score")),
                        "after_score": _finite(item.get("after_score")),
                        "improvement": _finite(item.get("improvement")),
                        "semantic_before": _finite(item.get("semantic_before")),
                        "semantic_after": _finite(item.get("semantic_after")),
                        "reason": str(item.get("reason", ""))[:400],
                    }
                    for item in scene_repair.get("replacements", [])[:20]
                    if isinstance(item, dict)
                ],
                "kept_original": [
                    {
                        "scene_index": max(1, int(item.get("scene_index", 1) or 1)),
                        "status": str(item.get("status", "kept_original")),
                        "reason": str(item.get("reason", ""))[:400],
                    }
                    for item in scene_repair.get("kept_original", [])[:20]
                    if isinstance(item, dict)
                ],
                "source_preserved": bool(scene_repair.get("source_preserved", True)),
                "scope": str(scene_repair.get("scope", "iterative_individual_segments_before_join")),
                "re_evaluated": bool(scene_repair.get("re_evaluated", False)),
                "details": str(scene_repair.get("details", ""))[:1000],
            }
            result["scene_auto_repair"] = safe_scene_repair
            if safe_scene_repair["replacement_count"]:
                emit(
                    f"Editorial AutoRepair: {safe_scene_repair['replacement_count']} toma(s) "
                    "sustituida(s) tras comparar alternativas y volver a medirlas."
                )

        try:
            from reel_evaluator import evaluate_editorial_quality
            from editorial_quality_engine import build_editorial_quality_score
            editorial = evaluate_editorial_quality(path, dict(settings or {}), duration, ffmpeg)
            result["editorial_evaluation"] = editorial
            editorial_score = build_editorial_quality_score(
                editorial, result["checks"], result["audio_metrics"],
            )
            result["editorial_score"] = editorial_score
            score_value = editorial_score.get("overall_score_0_100")
            if score_value is not None:
                emit(
                    f"Editorial Quality Engine: {score_value:.1f}/100 "
                    f"· cobertura {editorial_score['measurement_coverage_percent']:.0f}% "
                    f"· confianza {editorial_score['confidence']}."
                )
            repair_summary = settings.get("_riluma_subtitle_repair_report") if isinstance(settings, dict) else None
            if isinstance(repair_summary, dict):
                safe_summary = {
                    "status": str(repair_summary.get("status", "not_available")),
                    "repair_count": int(repair_summary.get("repair_count", 0) or 0),
                    "repairs": list(repair_summary.get("repairs", []))[:20],
                    "manual_review": list(repair_summary.get("manual_review", []))[:20],
                    "remaining_warning_count": repair_summary.get("remaining_warning_count"),
                    "source_preserved": bool(repair_summary.get("source_preserved", True)),
                    "scope": str(repair_summary.get("scope", "subtitle_overlay_only")),
                }
                result["editorial_auto_repair"] = safe_summary
                for repair_item in safe_summary["repairs"]:
                    repairs.append({
                        "name": str(repair_item.get("name", "subtitle_repair")),
                        "status": str(repair_item.get("status", "applied")),
                        "detail": str(repair_item.get("detail", "")),
                    })
                if safe_summary["repair_count"]:
                    emit(
                        f"Editorial AutoRepair: {safe_summary['repair_count']} corrección(es) "
                        "aplicadas al overlay de subtítulos; los segmentos fuente no se re-renderizaron."
                    )
            emit(
                "Editorial Director terminado: "
                f"visual={editorial.get('visual_interest', {}).get('heuristic_score_0_100', 'n/d')} / 100; "
                f"apertura={editorial.get('opening_hook', {}).get('heuristic_score_0_100', 'n/d')} / 100."
            )
            for warning in editorial.get("subtitles", {}).get("warnings", []):
                emit(f"Editorial Director — subtítulos: {warning}")
        except Exception as editorial_exc:
            result["editorial_evaluation"] = {
                "schema_version": 2, "status": "incomplete",
                "limitations": [f"La evaluación editorial no se completó ({type(editorial_exc).__name__})."],
            }
            emit(f"Aviso: Editorial Director no pudo completar la evaluación: {type(editorial_exc).__name__}.")

        warnings = [item for item in checks if item["status"] == "warning"]
        incomplete = [item for item in checks if item["status"] == "not_checked"]
        result["status"] = "warning" if warnings else ("incomplete" if incomplete else "pass")
        for item in repairs:
            emit(f"Quality Director — {item['name']}: {item['status']} · {item['detail']}")
        for item in checks:
            if item["status"] == "warning":
                emit(f"Quality Director — aviso ({item['name']}): {item['detail']}")
            elif item["status"] == "info":
                emit(f"Quality Director — observación ({item['name']}): {item['detail']}")
        emit(f"Quality Director terminado: {result['status']} · {len(warnings)} advertencia(s).")
        return result
    except Exception as exc:
        checks.append(_check(
            "quality_director", "not_checked",
            f"No se pudo completar la revisión ({type(exc).__name__}); el Reel original se conserva.",
        ))
        result["status"] = "incomplete"
        emit(f"Aviso: Quality Director no pudo completar la revisión: {type(exc).__name__}: {exc}")
        return result


__all__ = ["run_quality_director"]
