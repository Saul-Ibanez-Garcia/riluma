#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Puntuación editorial agregada basada únicamente en señales disponibles.

El resultado es un indicador técnico/editorial explicable, no una predicción
de viralidad ni un sustituto de la revisión humana. Las dimensiones ausentes
se excluyen y reducen la cobertura del informe, nunca reciben una nota inventada.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

COMPONENT_WEIGHTS = {
    "visual_quality": 0.18,
    "opening_visual_indicator": 0.12,
    "pacing_balance": 0.12,
    "narrative_confidence": 0.18,
    "subtitle_quality": 0.12,
    "audio_quality": 0.15,
    "render_integrity": 0.10,
    "visual_repetition": 0.03,
}


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _clamp_score(value: float) -> float:
    return max(0.0, min(100.0, value))


def _component(score: float | None, detail: str) -> dict[str, Any] | None:
    if score is None or not math.isfinite(score):
        return None
    return {"score": round(_clamp_score(score), 1), "detail": detail}


def _narrative_score(narrative: Mapping[str, Any]) -> dict[str, Any] | None:
    scene_count = _finite(narrative.get("scene_count"))
    semantic_count = _finite(narrative.get("semantic_scene_count"))
    low_confidence = _finite(narrative.get("low_confidence_scene_count"))
    if not scene_count or not semantic_count or low_confidence is None:
        return None
    coverage = min(1.0, semantic_count / scene_count)
    insufficient = _finite(narrative.get("insufficient_semantic_match_count"))
    if insufficient is None:
        insufficient = 0.0
    ordering_warnings = _finite(narrative.get("narrative_ordering_warning_count"))
    if ordering_warnings is None:
        ordering_warnings = 0.0
    confidence = 1.0 - min(1.0, max(0.0, low_confidence) / semantic_count)
    sufficiency = 1.0 - min(1.0, max(0.0, insufficient) / semantic_count)
    structure_penalty = min(18.0, max(0.0, ordering_warnings) * 6.0)
    score = 100.0 * (
        0.25 * coverage + 0.35 * confidence + 0.40 * sufficiency
    ) - structure_penalty
    detail = (
        "Cobertura semántica, margen relativo, coincidencias que superan el mínimo CLIP "
        "y una penalización prudente por posibles anomalías de orden retórico. "
        "La estructura se basa en señales lingüísticas heurísticas y no presupone "
        "que todos los relatos deban ser lineales."
    )
    return _component(score, detail)


def _pacing_score(pacing: Mapping[str, Any]) -> dict[str, Any] | None:
    fast_ratio = _finite(pacing.get("fast_shot_ratio"))
    long_ratio = _finite(pacing.get("long_shot_ratio"))
    if fast_ratio is None or long_ratio is None:
        return None
    score = 100.0 - 50.0 * max(0.0, min(1.0, fast_ratio))
    score -= 35.0 * max(0.0, min(1.0, long_ratio))
    return _component(score, "Penaliza proporciones elevadas de planos menores de 0,75 s o mayores de 6 s; es una aproximación, no un ritmo universal ideal.")


def _subtitle_score(subtitles: Mapping[str, Any]) -> dict[str, Any] | None:
    status = str(subtitles.get("status", "not_checked"))
    if status in {"not_applicable", "not_checked", "not_available", "not_checked_manual"}:
        return None
    coverage = _finite(subtitles.get("speech_coverage_ratio"))
    warnings = subtitles.get("warnings", [])
    warning_count = len(warnings) if isinstance(warnings, list) else 0
    base = 100.0 * max(0.0, min(1.0, coverage)) if coverage is not None else 100.0
    score = base - min(40.0, warning_count * 8.0)
    detail = "Cobertura de voz y advertencias de sincronización/legibilidad disponibles."
    return _component(score, detail)


def _audio_score(metrics: Mapping[str, Any]) -> dict[str, Any] | None:
    loudness = _finite(metrics.get("integrated_lufs"))
    peak = _finite(metrics.get("true_peak_dbfs"))
    values = []
    if loudness is not None:
        if -20.0 <= loudness <= -12.0:
            values.append(100.0)
        elif loudness < -20.0:
            values.append(100.0 - (-20.0 - loudness) * 8.0)
        else:
            values.append(100.0 - (loudness + 12.0) * 12.0)
    if peak is not None:
        values.append(100.0 - max(0.0, peak + 1.5) * 40.0)
    if not values:
        return None
    return _component(sum(values) / len(values), "Sonoridad integrada orientativa (-20 a -12 LUFS) y margen de pico verdadero; no evalúa mezcla artística ni inteligibilidad de voz.")


def _render_score(checks: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    values = []
    status_scores = {"pass": 100.0, "info": 90.0, "warning": 60.0}
    for check in checks:
        if not isinstance(check, Mapping):
            continue
        name = str(check.get("name", ""))
        if name not in {"output_tracks", "decode_integrity", "black_segments", "audio_loudness", "audio_peak"}:
            continue
        score = status_scores.get(str(check.get("status", "")))
        if score is not None:
            values.append(score)
    if not values:
        return None
    return _component(sum(values) / len(values), "Estado de pistas, decodificación, tramos negros y mediciones básicas de audio.")


def _repetition_score(editorial: Mapping[str, Any]) -> dict[str, Any] | None:
    matches = editorial.get("repetition_candidates")
    visual = editorial.get("visual_interest")
    if not isinstance(matches, list) or not isinstance(visual, Mapping):
        return None
    sample_count = _finite(visual.get("sample_count"))
    if sample_count is None or sample_count <= 0:
        return None
    score = 100.0 - min(40.0, len(matches) * 8.0)
    return _component(score, "Indicador de fotogramas similares separados en el tiempo; puede señalar repeticiones intencionales y requiere revisión.")


def _collect_components(
    editorial: Mapping[str, Any], checks: Sequence[Mapping[str, Any]], audio_metrics: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    visual = editorial.get("visual_interest", {})
    opening = editorial.get("opening_hook", {})
    narrative = editorial.get("narrative", {})
    pacing = editorial.get("pacing", {})
    subtitles = editorial.get("subtitles", {})
    visual = visual if isinstance(visual, Mapping) else {}
    opening = opening if isinstance(opening, Mapping) else {}
    narrative = narrative if isinstance(narrative, Mapping) else {}
    pacing = pacing if isinstance(pacing, Mapping) else {}
    subtitles = subtitles if isinstance(subtitles, Mapping) else {}
    candidates = {
        "visual_quality": _component(_finite(visual.get("heuristic_score_0_100")), "Exposición, contraste, detalle y actividad visual medidos en muestras reducidas."),
        "opening_visual_indicator": _component(_finite(opening.get("heuristic_score_0_100")), "Indicador visual de los primeros tres segundos; no mide retención ni atractivo de audiencia."),
        "pacing_balance": _pacing_score(pacing),
        "narrative_confidence": _narrative_score(narrative),
        "subtitle_quality": _subtitle_score(subtitles),
        "audio_quality": _audio_score(audio_metrics),
        "render_integrity": _render_score(checks),
        "visual_repetition": _repetition_score(editorial),
    }
    return {name: value for name, value in candidates.items() if value is not None}


def _recommendations(components: Mapping[str, Mapping[str, Any]]) -> list[str]:
    guidance = {
        "visual_quality": (70.0, "Revisar exposición, contraste y nitidez de los fragmentos débiles."),
        "opening_visual_indicator": (65.0, "Revisar visualmente los primeros tres segundos del Reel."),
        "pacing_balance": (65.0, "Revisar la combinación de planos demasiado cortos y demasiado largos."),
        "narrative_confidence": (75.0, "Revisar las escenas con baja confianza de coincidencia entre narración e imagen."),
        "subtitle_quality": (80.0, "Revisar cobertura, sincronización y advertencias de subtítulos."),
        "audio_quality": (85.0, "Revisar sonoridad y picos de la mezcla final."),
        "render_integrity": (90.0, "Revisar las advertencias de pistas, decodificación o tramos negros."),
        "visual_repetition": (85.0, "Revisar los momentos visualmente repetidos; no eliminarlos sin confirmar su intención."),
    }
    return [message for name, (threshold, message) in guidance.items()
            if name in components and float(components[name]["score"]) < threshold]


def build_editorial_quality_score(
    editorial_evaluation: Mapping[str, Any] | None,
    quality_checks: Sequence[Mapping[str, Any]] = (),
    audio_metrics: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Agrega señales existentes con pesos renormalizados y cobertura explícita."""
    editorial = editorial_evaluation if isinstance(editorial_evaluation, Mapping) else {}
    checks = quality_checks if isinstance(quality_checks, Sequence) else ()
    audio = audio_metrics if isinstance(audio_metrics, Mapping) else {}
    components = _collect_components(editorial, checks, audio)
    measured_weight = sum(COMPONENT_WEIGHTS[name] for name in components)
    weighted_sum = sum(COMPONENT_WEIGHTS[name] * item["score"] for name, item in components.items())
    overall = weighted_sum / measured_weight if measured_weight > 0 else None
    coverage = 100.0 * measured_weight
    confidence = "high" if coverage >= 75.0 else "medium" if coverage >= 45.0 else "low"
    return {
        "schema_version": 1,
        "status": "measured" if overall is not None else "not_available",
        "overall_score_0_100": round(overall, 1) if overall is not None else None,
        "measurement_coverage_percent": round(coverage, 1),
        "confidence": confidence,
        "components": {
            name: {**item, "weight": COMPONENT_WEIGHTS[name]}
            for name, item in components.items()
        },
        "recommendations": _recommendations(components),
        "limitations": [
            "El resultado es un indicador heurístico basado en señales medibles; no predice viralidad ni sustituye la revisión humana.",
            "Las dimensiones no disponibles se excluyen del cálculo y reducen la cobertura de medición.",
            "La confianza narrativa refleja cobertura y margen de asignación semántica, no comprensión perfecta del significado.",
        ],
    }


__all__ = ["COMPONENT_WEIGHTS", "build_editorial_quality_score"]
