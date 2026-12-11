"""Evaluación explícita de la suficiencia de coincidencias semánticas CLIP."""
from __future__ import annotations

import math
import os
from typing import Any

DEFAULT_MINIMUM_CLIP_SIMILARITY = 0.25
MINIMUM_CLIP_SIMILARITY_ENV = "RILUMA_CLIP_MIN_SIMILARITY"


def minimum_clip_similarity() -> float:
    """Devuelve el umbral coseno configurable para aceptar una coincidencia CLIP.

    El valor predeterminado es un punto de partida heurístico, no una
    probabilidad calibrada. Debe ajustarse con ejemplos etiquetados del modelo
    y del material audiovisual de destino.
    """
    raw_value = os.environ.get(MINIMUM_CLIP_SIMILARITY_ENV, "").strip()
    if not raw_value:
        return DEFAULT_MINIMUM_CLIP_SIMILARITY
    try:
        threshold = float(raw_value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(
            f"{MINIMUM_CLIP_SIMILARITY_ENV} debe ser un número entre -1 y 1."
        ) from exc
    if not math.isfinite(threshold) or not -1.0 <= threshold <= 1.0:
        raise ValueError(
            f"{MINIMUM_CLIP_SIMILARITY_ENV} debe ser un número finito entre -1 y 1."
        )
    return threshold


def classify_semantic_match(
    assigned_score: Any,
    best_available_score: Any,
    threshold: float | None = None,
) -> dict[str, Any]:
    """Distingue una coincidencia real de la mejor opción que solo está disponible."""
    minimum = minimum_clip_similarity() if threshold is None else float(threshold)
    if not math.isfinite(minimum) or not -1.0 <= minimum <= 1.0:
        raise ValueError("El umbral de similitud CLIP debe estar entre -1 y 1.")

    try:
        best_score = float(best_available_score)
    except (TypeError, ValueError, OverflowError):
        best_score = None
    if best_score is not None and not math.isfinite(best_score):
        best_score = None

    try:
        selected_score = float(assigned_score)
    except (TypeError, ValueError, OverflowError):
        selected_score = None
    if selected_score is not None and not math.isfinite(selected_score):
        selected_score = None

    if best_score is None:
        status = "not_available"
    elif best_score < minimum:
        status = "no_sufficient_candidate"
    elif selected_score is None or selected_score < minimum:
        status = "assigned_below_threshold"
    else:
        status = "matched"

    return {
        "status": status,
        "threshold": round(minimum, 5),
        "best_available_score": round(best_score, 5) if best_score is not None else None,
        "review_recommended": status != "matched",
    }


__all__ = [
    "DEFAULT_MINIMUM_CLIP_SIMILARITY",
    "MINIMUM_CLIP_SIMILARITY_ENV",
    "minimum_clip_similarity",
    "classify_semantic_match",
]
