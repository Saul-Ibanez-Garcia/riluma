#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Planificación pura del ciclo iterativo de mejora editorial.

No renderiza ni modifica medios. Resume la calidad técnica del montaje y
selecciona, de forma determinista, la siguiente escena débil que tenga
alternativas semánticas pendientes.
"""
from __future__ import annotations

import math
import statistics
from typing import Any, Mapping, Sequence

DEFAULT_MAX_ITERATIONS = 6
MAX_ITERATIONS_LIMIT = 8
DEFAULT_WEAK_SCENE_THRESHOLD = 49.0


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def resolve_max_iterations(value: Any, scene_count: int) -> int:
    """Limita iteraciones para impedir ciclos costosos o no acotados."""
    try:
        requested = int(value)
    except (TypeError, ValueError, OverflowError):
        requested = DEFAULT_MAX_ITERATIONS
    return max(0, min(MAX_ITERATIONS_LIMIT, max(0, int(scene_count)), requested))


def summarize_montage_quality(metrics_by_index: Mapping[int, Mapping[str, Any]]) -> dict[str, Any]:
    """Calcula un índice técnico global con métricas de todos los segmentos.

    El índice es la media aritmética de la puntuación visual técnica por toma;
    no pretende medir emoción, originalidad o potencial de viralidad.
    """
    scores: list[float] = []
    for metrics in metrics_by_index.values():
        score = _finite(metrics.get("score")) if isinstance(metrics, Mapping) else None
        if score is not None:
            scores.append(max(0.0, min(100.0, score)))
    if not scores:
        return {
            "measured_scene_count": 0,
            "mean_score": None,
            "minimum_score": None,
            "weak_scene_count": 0,
            "score_spread": None,
        }
    return {
        "measured_scene_count": len(scores),
        "mean_score": round(statistics.fmean(scores), 2),
        "minimum_score": round(min(scores), 2),
        "weak_scene_count": sum(score < DEFAULT_WEAK_SCENE_THRESHOLD for score in scores),
        "score_spread": round(max(scores) - min(scores), 2),
    }


def rank_weak_scenes(
    montage_plan: Sequence[Mapping[str, Any]],
    metrics_by_index: Mapping[int, Mapping[str, Any]],
    attempted_indices: set[int] | frozenset[int],
    *,
    threshold: float = DEFAULT_WEAK_SCENE_THRESHOLD,
) -> list[dict[str, Any]]:
    """Ordena escenas reparables de peor a mejor para revisar primero la más débil."""
    candidates: list[dict[str, Any]] = []
    for index, item in enumerate(montage_plan):
        if index in attempted_indices or not isinstance(item, Mapping):
            continue
        alternatives = item.get("_repair_alternatives", [])
        metrics = metrics_by_index.get(index)
        if not isinstance(alternatives, list) or not alternatives or not isinstance(metrics, Mapping):
            continue
        score = _finite(metrics.get("score"))
        if score is None or score >= threshold:
            continue
        semantic = _finite(item.get("semantic_match_score"))
        candidates.append({
            "scene_index": index,
            "score": score,
            "semantic_match_score": semantic if semantic is not None else -1.0,
            "alternative_count": len(alternatives),
        })
    candidates.sort(key=lambda item: (item["score"], -item["semantic_match_score"], item["scene_index"]))
    return candidates


__all__ = [
    "DEFAULT_MAX_ITERATIONS", "MAX_ITERATIONS_LIMIT", "DEFAULT_WEAK_SCENE_THRESHOLD",
    "resolve_max_iterations", "summarize_montage_quality", "rank_weak_scenes",
]
