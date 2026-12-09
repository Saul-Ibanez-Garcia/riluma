#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dirección cinematográfica ligera: igualación cromática conservadora.

El análisis reutiliza los descriptores de fotogramas ya calculados por el
Director de continuidad. No añade una segunda decodificación ni cambia el
material para conseguir un look uniforme: solo corrige diferencias moderadas
de exposición, contraste y saturación entre tomas del mismo montaje.
"""
from __future__ import annotations

import math
import statistics
from typing import Any, Iterable


_NEUTRAL_GRADE = {
    "brightness": 0.0,
    "contrast": 1.0,
    "saturation": 1.0,
    "confidence": 0.0,
    "matched": False,
}


def _finite_metric(item: dict[str, Any], key: str) -> float | None:
    try:
        value = float(item.get(key))
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value):
        return None
    return max(0.0, min(1.0, value))


def _valid_color_descriptor(item: Any) -> dict[str, float] | None:
    if not isinstance(item, dict):
        return None
    brightness = _finite_metric(item, "brightness")
    contrast = _finite_metric(item, "contrast")
    saturation = _finite_metric(item, "saturation")
    # Descriptores por defecto no llevan sample_count; no deben fingir que
    # contienen una medición real cuando FFmpeg no pudo analizar el archivo.
    try:
        sample_count = int(item.get("sample_count", 0))
    except (TypeError, ValueError, OverflowError):
        sample_count = 0
    if sample_count <= 0 or None in (brightness, contrast, saturation):
        return None
    return {
        "brightness": brightness,
        "contrast": contrast,
        "saturation": saturation,
        "confidence": min(1.0, 0.48 + 0.18 * sample_count),
    }


def build_color_match_grades(
    descriptors: Iterable[dict[str, Any]], *, strength: float = 0.62,
) -> list[dict[str, Any]]:
    """Calcula ajustes suaves hacia la mediana visual del montaje.

    Se requiere al menos dos tomas válidas para igualación entre escenas. Los
    límites evitan borrar deliberadamente una escena oscura, desaturada o de
    alto contraste. No realiza balance de blancos automático porque el color
    medio de la imagen puede representar el contenido (piel, producto, cielo)
    y no una dominante incorrecta.
    """
    items = list(descriptors)
    valid = [_valid_color_descriptor(item) for item in items]
    valid_values = [item for item in valid if item is not None]
    if len(valid_values) < 2:
        return [dict(_NEUTRAL_GRADE) for _ in items]

    amount = max(0.0, min(1.0, float(strength)))
    if amount <= 0.0:
        return [dict(_NEUTRAL_GRADE) for _ in items]

    targets = {
        key: statistics.median(item[key] for item in valid_values)
        for key in ("brightness", "contrast", "saturation")
    }
    grades: list[dict[str, Any]] = []
    for metric in valid:
        if metric is None:
            grades.append(dict(_NEUTRAL_GRADE))
            continue
        confidence = metric["confidence"]
        effective = amount * confidence
        brightness_delta = (targets["brightness"] - metric["brightness"]) * 0.48 * effective
        contrast_factor = 1.0 + (targets["contrast"] - metric["contrast"]) * 0.42 * effective
        saturation_factor = 1.0 + (targets["saturation"] - metric["saturation"]) * 0.38 * effective

        # Correcciones deliberadamente limitadas: igualación, no estilización.
        brightness_delta = max(-0.045, min(0.045, brightness_delta))
        contrast_factor = max(0.94, min(1.06, contrast_factor))
        saturation_factor = max(0.92, min(1.08, saturation_factor))
        changed = (
            abs(brightness_delta) >= 0.004
            or abs(contrast_factor - 1.0) >= 0.008
            or abs(saturation_factor - 1.0) >= 0.010
        )
        grades.append({
            "brightness": round(brightness_delta, 5),
            "contrast": round(contrast_factor, 5),
            "saturation": round(saturation_factor, 5),
            "confidence": round(confidence, 3),
            "matched": bool(changed),
            "reference": {key: round(value, 4) for key, value in targets.items()},
        })
    return grades


def build_color_grade_filter(grade: Any) -> str:
    """Devuelve el filtro FFmpeg para un grade validado o ``null`` si es neutro."""
    if not isinstance(grade, dict) or not grade.get("matched"):
        return "null"
    try:
        raw_values = (
            float(grade.get("brightness", 0.0)),
            float(grade.get("contrast", 1.0)),
            float(grade.get("saturation", 1.0)),
        )
    except (TypeError, ValueError, OverflowError):
        return "null"
    if not all(math.isfinite(value) for value in raw_values):
        return "null"
    brightness = max(-0.045, min(0.045, raw_values[0]))
    contrast = max(0.94, min(1.06, raw_values[1]))
    saturation = max(0.92, min(1.08, raw_values[2]))
    return (
        f"eq=brightness={brightness:.5f}:contrast={contrast:.5f}:"
        f"saturation={saturation:.5f}:eval=frame"
    )


def summarize_color_matching(grades: Iterable[dict[str, Any]]) -> dict[str, int]:
    values = list(grades)
    matched = sum(1 for grade in values if isinstance(grade, dict) and grade.get("matched"))
    return {"clips": len(values), "matched": matched, "unchanged": max(0, len(values) - matched)}


__all__ = ["build_color_match_grades", "build_color_grade_filter", "summarize_color_matching"]
