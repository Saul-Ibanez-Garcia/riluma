#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Informe técnico posterior a la exportación de un Reel."""
from __future__ import annotations

import datetime
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any, Callable

from reel_constants import APP_NAME
from media_runtime import measure_audio_loudness, probe_media, probe_stream_durations
from clip_analysis import probe_video_profile


def _append_check(
    checks: list[dict[str, str]],
    name: str,
    passed: bool | None,
    detail: str,
) -> None:
    """Normaliza el resultado de un control técnico."""
    status = "pass" if passed is True else "warning" if passed is False else "not_checked"
    checks.append({"name": name, "status": status, "detail": str(detail)})


def _normalize_measurement(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _measure_audio_metrics(output_path: Path, settings: dict[str, Any]) -> dict[str, float | None]:
    metrics = settings.get("_riluma_audio_metrics")
    if not isinstance(metrics, dict):
        try:
            metrics = measure_audio_loudness(output_path, timeout=45)
        except Exception:
            metrics = {}
    return {
        "integrated_lufs": _normalize_measurement(metrics.get("integrated_lufs")),
        "true_peak_dbfs": _normalize_measurement(metrics.get("true_peak_dbfs")),
    }


def _check_audio_quality(
    checks: list[dict[str, str]],
    tracks: set[str],
    metrics: dict[str, float | None],
) -> None:
    if "audio" not in tracks:
        _append_check(checks, "audio_loudness", False, "No hay pista de audio para medir sonoridad.")
        _append_check(checks, "true_peak", False, "No hay pista de audio para medir el pico.")
        return

    integrated = metrics["integrated_lufs"]
    peak = metrics["true_peak_dbfs"]
    _append_check(
        checks,
        "audio_loudness",
        None if integrated is None else abs(integrated + 16.0) <= 4.0,
        "No se pudo medir LUFS integrados." if integrated is None
        else f"{integrated:.1f} LUFS; objetivo orientativo -16 LUFS ±4 LU.",
    )
    _append_check(
        checks,
        "true_peak",
        None if peak is None else peak <= -0.5,
        "No se pudo medir el true peak." if peak is None
        else f"{peak:.1f} dBFS; se recomienda mantenerlo por debajo de -0.5 dBFS.",
    )


def _check_stream_alignment(
    output_path: Path,
    expected_fps: float,
    checks: list[dict[str, str]],
) -> dict[str, float | None]:
    stream_durations: dict[str, float | None] = {"audio": None, "video": None}
    try:
        measured = probe_stream_durations(output_path)
        stream_durations = {
            "audio": _normalize_measurement(measured.get("audio")),
            "video": _normalize_measurement(measured.get("video")),
        }
        audio_duration = stream_durations["audio"]
        video_duration = stream_durations["video"]
        if audio_duration is None or video_duration is None:
            _append_check(
                checks,
                "audio_video_duration_alignment",
                None,
                "No se pudo medir la duración de ambas pistas por separado.",
            )
        else:
            delta = abs(audio_duration - video_duration)
            tolerance = max(0.25, (1.0 / expected_fps) if expected_fps > 0 else 0.0)
            _append_check(
                checks,
                "audio_video_duration_alignment",
                delta <= tolerance,
                f"Audio: {audio_duration:.3f} s; video: {video_duration:.3f} s; "
                f"diferencia: {delta:.3f} s (tolerancia {tolerance:.3f} s)",
            )
    except Exception as exc:
        _append_check(
            checks,
            "audio_video_duration_alignment",
            None,
            f"No comprobado: {type(exc).__name__}: {exc}",
        )
    return stream_durations


def _build_quality_report(
    output_path: Path,
    duration: float,
    tracks: set[str],
    profile: dict[str, Any],
    settings: dict[str, Any],
) -> dict[str, Any]:
    """Construye todos los controles y el documento de informe."""
    size_bytes = output_path.stat().st_size
    expected_width = int(settings.get("width", profile.get("width") or 0))
    expected_height = int(settings.get("height", profile.get("height") or 0))
    expected_fps = float(settings.get("fps", profile.get("fps") or 0))
    actual_fps = float(profile.get("fps") or 0)
    tracks_label = ", ".join(sorted(tracks)) or "none"
    checks: list[dict[str, str]] = []

    _append_check(checks, "file_exists", size_bytes > 0, f"{size_bytes} bytes")
    _append_check(checks, "video_track", "video" in tracks, f"Tracks: {tracks_label}")
    _append_check(checks, "audio_track", "audio" in tracks, f"Tracks: {tracks_label}")
    resolution_ok = profile.get("width") == expected_width and profile.get("height") == expected_height
    _append_check(
        checks,
        "resolution",
        resolution_ok,
        f"Actual: {profile.get('width')}x{profile.get('height')}; "
        f"expected: {expected_width}x{expected_height}",
    )
    fps_ok = expected_fps <= 0 or (
        actual_fps > 0 and abs(actual_fps - expected_fps) <= max(0.5, expected_fps * 0.02)
    )
    _append_check(checks, "frame_rate", fps_ok, f"Actual: {actual_fps:g} fps; expected: {expected_fps:g} fps")
    _append_check(checks, "duration", duration > 0, f"{duration:.3f} seconds")
    _append_check(checks, "file_size", size_bytes > 0, f"{size_bytes} bytes")

    stream_durations = _check_stream_alignment(output_path, expected_fps, checks)
    audio_metrics = _measure_audio_metrics(output_path, settings)
    _check_audio_quality(checks, tracks, audio_metrics)
    quality_director = settings.get("_riluma_quality_director")
    if isinstance(quality_director, dict):
        director_checks = quality_director.get("checks", [])
        if isinstance(director_checks, list):
            for item in director_checks:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name", "quality_director"))[:80]
                status = str(item.get("status", "not_checked"))
                if status not in {"pass", "warning", "not_checked", "info"}:
                    status = "not_checked"
                detail = str(item.get("detail", ""))[:1200]
                checks.append({"name": f"director_{name}", "status": status, "detail": detail})
    editorial = quality_director.get("editorial_evaluation") if isinstance(quality_director, dict) else None
    if isinstance(editorial, dict):
        subtitle_result = editorial.get("subtitles")
        if isinstance(subtitle_result, dict):
            subtitle_status = str(subtitle_result.get("status", "not_checked"))
            if subtitle_status not in {"pass", "warning", "not_checked", "not_applicable"}:
                subtitle_status = "not_checked"
            if subtitle_status != "not_applicable":
                # La imposibilidad de verificar subtítulos manuales palabra a palabra
                # es una limitación conocida, no un fallo de exportación.
                if subtitle_status == "not_checked":
                    subtitle_status = "info"
                subtitle_warnings = subtitle_result.get("warnings", [])
                detail = "; ".join(str(value) for value in subtitle_warnings[:4])
                if not detail:
                    detail = str(subtitle_result.get("position_note", "Temporización de subtítulos evaluada."))
                checks.append({"name": "editorial_subtitle_timing", "status": subtitle_status, "detail": detail[:1200]})
    warnings = [item for item in checks if item["status"] == "warning"]
    not_checked = [item for item in checks if item["status"] == "not_checked"]
    return {
        "schema_version": 6,
        "application": APP_NAME,
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "video_file": output_path.name,
        # No se guarda la ruta absoluta para no divulgar carpetas privadas.
        "file_size_bytes": size_bytes,
        "duration_seconds": round(float(duration), 3),
        "tracks": sorted(tracks),
        "stream_durations_seconds": {
            key: round(value, 3) if value is not None else None
            for key, value in stream_durations.items()
        },
        "audio_quality": {
            "integrated_lufs": round(audio_metrics["integrated_lufs"], 2)
            if audio_metrics["integrated_lufs"] is not None else None,
            "true_peak_dbfs": round(audio_metrics["true_peak_dbfs"], 2)
            if audio_metrics["true_peak_dbfs"] is not None else None,
        },
        "quality_director": quality_director if isinstance(quality_director, dict) else None,
        "editorial_evaluation": (quality_director.get("editorial_evaluation")
                                 if isinstance(quality_director, dict) else None),
        "editorial_auto_repair": (quality_director.get("editorial_auto_repair")
                                  if isinstance(quality_director, dict) else None),
        "scene_auto_repair": (quality_director.get("scene_auto_repair")
                               if isinstance(quality_director, dict) else None),
        "video": {
            "width": profile.get("width"),
            "height": profile.get("height"),
            "fps": actual_fps,
            "bitrate": profile.get("bit_rate"),
        },
        "checks": checks,
        "status": "warning" if warnings else ("incomplete" if not_checked else "pass"),
        "warning_count": len(warnings),
        "not_checked_count": len(not_checked),
    }


def _write_report_atomically(report_path: Path, report: dict[str, Any]) -> None:
    """Publica el JSON sin dejar un informe parcial si falla la escritura."""
    report_path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{report_path.name}.", suffix=".tmp", dir=str(report_path.parent)
    )
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, report_path)
    finally:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        except OSError:
            pass


def write_export_quality_report(output, settings=None):
    """Escribe un informe de metadatos, pistas, sincronía y calidad de audio."""
    output_path = Path(output).expanduser().resolve()
    if not output_path.is_file() or output_path.stat().st_size <= 0:
        raise RuntimeError("No se puede generar el informe: el video no existe o está vacío.")
    duration, tracks = probe_media(output_path)
    profile = probe_video_profile(output_path)
    report = _build_quality_report(output_path, duration, tracks, profile, dict(settings or {}))
    report_path = output_path.with_suffix(".quality.json")
    _write_report_atomically(report_path, report)
    return report_path, report


__all__ = ["write_export_quality_report"]
