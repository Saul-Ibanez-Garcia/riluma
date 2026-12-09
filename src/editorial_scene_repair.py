#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Sustitución conservadora de tomas débiles antes de unir el montaje.

Solo considera alternativas semánticas preparadas por AutoDirector. Cada
alternativa se renderiza como segmento independiente, se mide con FFmpeg y
solo sustituye a la toma original cuando la mejora visual es clara y la
coincidencia narrativa se mantiene dentro de un margen pequeño.
"""
from __future__ import annotations

import math
import statistics
from pathlib import Path
from typing import Any, Mapping, Sequence

from reel_evaluator import _extract_frame_samples

MIN_ORIGINAL_SCORE_TO_REPAIR = 49.0
MIN_REPLACEMENT_SCORE = 44.0
MIN_ABSOLUTE_GAIN = 8.0
MAX_SEMANTIC_DROP = 0.055
MAX_VISUAL_METADATA_DROP = 0.06
MAX_REPLACEMENT_ATTEMPTS = 3


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, float(value)))


def score_rendered_segment(path: str | Path, duration: float, ffmpeg: str) -> dict[str, float | int] | None:
    """Calcula una puntuación visual técnica que no penaliza tomas estáticas.

    Se centra en exposición, contraste, detalle y proporción de sombras
    recortadas. La actividad de movimiento se conserva como dato, pero no
    decide por sí sola si una toma de producto o una fotografía es débil.
    """
    segment_path = Path(path).expanduser()
    try:
        frames, sample_fps = _extract_frame_samples(segment_path, ffmpeg, float(duration))
    except (OSError, RuntimeError, ValueError, TimeoutError):
        return None
    if not frames:
        return None

    brightness = statistics.fmean(float(frame.get("brightness", 0.0)) for frame in frames)
    contrast = statistics.fmean(float(frame.get("contrast", 0.0)) for frame in frames)
    detail = statistics.fmean(float(frame.get("detail", 0.0)) for frame in frames)
    dark_ratio = statistics.fmean(float(frame.get("dark_ratio", 1.0)) for frame in frames)
    motion_deltas = []
    for previous, current in zip(frames, frames[1:]):
        try:
            motion_deltas.append((int(previous.get("hash", 0)) ^ int(current.get("hash", 0))).bit_count() / 64.0)
        except (TypeError, ValueError, OverflowError):
            continue
    activity = statistics.fmean(motion_deltas) if motion_deltas else 0.0

    exposure_score = 1.0 - min(1.0, abs(brightness - 118.0) / 145.0)
    contrast_score = _clamp(contrast / 62.0)
    detail_score = _clamp(detail / 34.0)
    technical_score = 100.0 * (
        0.42 * exposure_score + 0.29 * contrast_score + 0.29 * detail_score
    ) * (1.0 - 0.50 * _clamp(dark_ratio))

    return {
        "score": round(_clamp(technical_score, 0.0, 100.0), 2),
        "brightness": round(brightness, 2),
        "contrast": round(contrast, 2),
        "detail": round(detail, 2),
        "dark_ratio": round(_clamp(dark_ratio), 4),
        "activity": round(max(0.0, activity), 4),
        "sample_count": len(frames),
        "sample_fps": round(float(sample_fps), 3),
    }


def eligible_repair_alternatives(
    current: Mapping[str, Any],
    alternatives: Sequence[Mapping[str, Any]],
    *,
    expected_take: float,
    fps: int = 30,
    max_attempts: int = MAX_REPLACEMENT_ATTEMPTS,
) -> list[dict[str, Any]]:
    """Valida las alternativas y exige duración/coincidencia comparables."""
    current_path = str(current.get("path", ""))
    current_start = _finite(current.get("start")) or 0.0
    current_semantic = _finite(current.get("semantic_match_score"))
    current_visual = _finite(current.get("semantic_visual_quality"))
    expected = _finite(expected_take)
    if expected is None or expected <= 0:
        return []

    cleaned: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for raw in alternatives:
        if not isinstance(raw, Mapping):
            continue
        candidate = dict(raw)
        path = Path(str(candidate.get("path", ""))).expanduser()
        if not path.is_file():
            continue
        start = _finite(candidate.get("start"))
        take = _finite(candidate.get("take"))
        semantic = _finite(candidate.get("semantic_match_score"))
        visual = _finite(candidate.get("semantic_visual_quality"))
        if start is None or start < 0 or take is None or take <= 0:
            continue
        # Tolera como máximo medio fotograma de cuantización según el perfil de exportación.
        frame_rate = max(1, int(fps))
        if abs(take - expected) > 0.51 / frame_rate:
            continue
        if current_path and str(path) == current_path and abs(start - current_start) < 0.20:
            continue
        if current_semantic is not None and semantic is not None:
            if semantic < current_semantic - MAX_SEMANTIC_DROP:
                continue
        if current_visual is not None and visual is not None:
            if visual < current_visual - MAX_VISUAL_METADATA_DROP:
                continue
        key = (str(path.resolve(strict=False)), int(round(start * 1000)))
        if key in seen:
            continue
        seen.add(key)
        candidate["path"] = path
        candidate["start"] = start
        candidate["take"] = expected
        cleaned.append(candidate)

    cleaned.sort(
        key=lambda item: (
            _finite(item.get("semantic_visual_quality")) or 0.0,
            _finite(item.get("semantic_match_score")) or -1.0,
            _finite(item.get("repair_rank_score")) or 0.0,
        ),
        reverse=True,
    )
    return cleaned[:max(0, min(int(max_attempts), 6))]


def replacement_is_better(
    original_metrics: Mapping[str, Any],
    candidate_metrics: Mapping[str, Any],
    original: Mapping[str, Any],
    candidate: Mapping[str, Any],
) -> tuple[bool, str]:
    """Aplica umbrales conservadores a la mejora observada tras renderizar."""
    before = _finite(original_metrics.get("score"))
    after = _finite(candidate_metrics.get("score"))
    if before is None or after is None:
        return False, "No fue posible medir ambas versiones con suficiente información."
    if before >= MIN_ORIGINAL_SCORE_TO_REPAIR:
        return False, "La toma original no presenta debilidad técnica suficiente para sustituirla."
    if after < MIN_REPLACEMENT_SCORE:
        return False, "La alternativa tampoco alcanza una calidad visual mínima."
    gain = after - before
    if gain < MIN_ABSOLUTE_GAIN:
        return False, f"La mejora visual de {gain:.1f} puntos no supera el umbral de seguridad."

    original_semantic = _finite(original.get("semantic_match_score"))
    candidate_semantic = _finite(candidate.get("semantic_match_score"))
    if original_semantic is not None and candidate_semantic is not None:
        if candidate_semantic < original_semantic - MAX_SEMANTIC_DROP:
            return False, "La alternativa pierde demasiada coincidencia con la narración."

    return True, f"Mejora visual confirmada de {gain:.1f} puntos con coincidencia narrativa conservada."


__all__ = [
    "MIN_ORIGINAL_SCORE_TO_REPAIR", "MIN_REPLACEMENT_SCORE", "MIN_ABSOLUTE_GAIN",
    "MAX_SEMANTIC_DROP", "MAX_VISUAL_METADATA_DROP", "MAX_REPLACEMENT_ATTEMPTS",
    "score_rendered_segment", "eligible_repair_alternatives", "replacement_is_better",
]
