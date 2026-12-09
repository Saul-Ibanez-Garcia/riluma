#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Composición vertical consciente del sujeto, movimiento y espacio visual.

Trabaja con cajas de detección locales. No reconoce identidades personales ni
infiere atributos: adapta el recorte a la categoría genérica del objeto, su
posición y la dirección observada de movimiento.
"""
from __future__ import annotations

import math
import statistics
from typing import Any, Sequence

TARGET_ASPECT = 9.0 / 16.0


def _finite(value: Any, fallback: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return number if math.isfinite(number) else fallback


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def _crop_fraction(image_size: Sequence[int], target_aspect: float) -> tuple[float, float]:
    width = max(1, int(image_size[0]))
    height = max(1, int(image_size[1]))
    source_aspect = width / height
    aspect = max(0.1, min(4.0, _finite(target_aspect, TARGET_ASPECT)))
    if source_aspect >= aspect:
        return min(1.0, aspect / source_aspect), 1.0
    return 1.0, min(1.0, source_aspect / aspect)


def _safe_crop_origin(
    desired: float, box_start: float, box_end: float, crop_span: float,
) -> tuple[float, bool, float]:
    """Limita el origen para mantener la caja completa dentro del recorte.

    Cuando el sujeto cabe en el área visible, se conserva el lead room deseado
    siempre que sea compatible con sus márgenes. Si es más grande que el crop,
    centra lo mejor posible y declara que no puede garantizarse el encuadre.
    """
    span = _clamp(crop_span)
    start = _clamp(box_start)
    end = _clamp(box_end)
    if span >= 0.999999:
        margin = min(start, 1.0 - end)
        return 0.0, bool(margin >= -1e-6), margin
    max_origin = 1.0 - span
    origin = _clamp(desired, 0.0, max_origin)
    if end - start <= span + 1e-7:
        lower = max(0.0, end - span)
        upper = min(start, max_origin)
        if lower <= upper + 1e-7:
            origin = max(lower, min(upper, origin))
            margin = min(start - origin, origin + span - end)
            return origin, True, margin
    margin = min(start - origin, origin + span - end)
    return origin, False, margin


def _direction(centers: Sequence[Sequence[float]]) -> tuple[str, float, float, float]:
    if len(centers) < 2:
        return "stationary", 0.0, 0.0, 0.0
    dx = _finite(centers[-1][0]) - _finite(centers[0][0])
    dy = _finite(centers[-1][1]) - _finite(centers[0][1])
    path = sum(
        math.hypot(_finite(right[0]) - _finite(left[0]), _finite(right[1]) - _finite(left[1]))
        for left, right in zip(centers, centers[1:])
    )
    displacement = math.hypot(dx, dy)
    straightness = _clamp(displacement / max(path, 1e-6))
    if abs(dx) >= 0.045 and abs(dx) >= abs(dy) * 0.82:
        direction = "right" if dx > 0 else "left"
    elif abs(dy) >= 0.045:
        direction = "down" if dy > 0 else "up"
    elif path >= 0.045:
        direction = "complex"
    else:
        direction = "stationary"
    return direction, dx, dy, straightness


def compose_subject_keyframes(
    samples: Sequence[dict[str, Any]], *, label: str = "object",
    target_aspect: float = TARGET_ASPECT,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Genera puntos de recorte con lead room, headroom y márgenes de seguridad."""
    cleaned = []
    for item in samples:
        if not isinstance(item, dict):
            continue
        center = item.get("center", (0.5, 0.5))
        box = item.get("box", (0.0, 0.0, 1.0, 1.0))
        size = item.get("image_size", (640, 360))
        if not isinstance(center, (list, tuple)) or len(center) != 2:
            continue
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            cx, cy = _clamp(_finite(center[0], 0.5)), _clamp(_finite(center[1], 0.5))
            x0, y0, x1, y1 = [_clamp(_finite(value)) for value in box]
            width, height = max(1, int(size[0])), max(1, int(size[1]))
            if x1 <= x0 or y1 <= y0:
                continue
            cleaned.append({
                "time": max(0.0, _finite(item.get("time"))),
                "center": (cx, cy), "box": (x0, y0, x1, y1),
                "area": _clamp(_finite(item.get("area", (x1 - x0) * (y1 - y0)))),
                "confidence": _clamp(_finite(item.get("confidence"))),
                "image_size": (width, height),
            })
        except (TypeError, ValueError, OverflowError):
            continue
    if not cleaned:
        return [], {"shot_scale": "unknown", "lead_room": "center", "headroom": "unknown", "confidence": 0.0}

    centers = [item["center"] for item in cleaned]
    direction, dx, dy, straightness = _direction(centers)
    if direction == "stationary":
        # Elimina microvibraciones de caja cuando el sujeto no realiza un
        # desplazamiento perceptible; evita que el recorte respire innecesariamente.
        stable_x = statistics.median(point[0] for point in centers)
        stable_y = statistics.median(point[1] for point in centers)
        cleaned = [dict(item, center=(stable_x, stable_y)) for item in cleaned]
        centers = [item["center"] for item in cleaned]
    first_size = cleaned[0]["image_size"]
    crop_w, crop_h = _crop_fraction(first_size, target_aspect)
    label_name = str(label or "object").casefold()
    is_person = label_name == "person"
    target_x = 0.42 if direction == "right" else 0.58 if direction == "left" else 0.50

    keyframes: list[dict[str, Any]] = []
    headroom_values = []
    for item in cleaned:
        x0, y0, x1, y1 = item["box"]
        cx, cy = item["center"]
        box_w = max(0.001, x1 - x0)
        box_h = max(0.001, y1 - y0)
        # Mantiene el sujeto dentro del crop, incluso con lead room.
        half_x = min(0.46, box_w / max(1e-6, 2.0 * crop_w) + 0.055 / max(1e-6, crop_w))
        safe_target_x = max(half_x, min(1.0 - half_x, target_x))
        if is_person:
            # Sitúa la cabeza con espacio superior sin cortar el cuerpo innecesariamente.
            target_y = max(0.34, min(0.48, 0.085 + (box_h / max(1e-6, crop_h)) * 0.5))
        else:
            target_y = 0.50
        half_y = min(0.46, box_h / max(1e-6, 2.0 * crop_h) + 0.045 / max(1e-6, crop_h))
        target_y = max(half_y, min(1.0 - half_y, target_y))

        desired_origin_x = cx - safe_target_x * crop_w
        desired_origin_y = cy - target_y * crop_h
        origin_x, fits_x, margin_x = _safe_crop_origin(desired_origin_x, x0, x1, crop_w)
        origin_y, fits_y, margin_y = _safe_crop_origin(desired_origin_y, y0, y1, crop_h)
        anchor_x = _clamp(origin_x / max(1e-6, 1.0 - crop_w)) if crop_w < 0.9999 else 0.5
        anchor_y = _clamp(origin_y / max(1e-6, 1.0 - crop_h)) if crop_h < 0.9999 else 0.5
        measured_headroom = (y0 - origin_y) / max(1e-6, crop_h)
        crop_margin = min(margin_x, margin_y)
        headroom_values.append(measured_headroom)
        keyframes.append({
            "time": round(item["time"], 4),
            "x": round(anchor_x, 5), "y": round(anchor_y, 5),
            "confidence": round(item["confidence"], 3),
            "subject_center": [round(cx, 5), round(cy, 5)],
            "subject_box": [round(value, 5) for value in item["box"]],
            "area": round(item["area"], 5),
            "subject_fully_in_crop": bool(fits_x and fits_y),
            "crop_margin": round(crop_margin, 5),
        })

    median_height = statistics.median(
        (item["box"][3] - item["box"][1]) / max(1e-6, _crop_fraction(item["image_size"], target_aspect)[1])
        for item in cleaned
    )
    if median_height < 0.34:
        shot_scale = "wide"
    elif median_height < 0.68:
        shot_scale = "medium"
    elif median_height < 0.88:
        shot_scale = "close"
    else:
        shot_scale = "detail"
    headroom = statistics.median(headroom_values) if headroom_values else 0.0
    composition = {
        "shot_scale": shot_scale,
        "lead_room": direction if direction in {"left", "right"} else "center",
        "headroom": round(headroom, 3),
        "movement_direction": direction,
        "movement_straightness": round(straightness, 3),
        "subject_height_in_crop": round(median_height, 3),
        "confidence": round(statistics.fmean(item["confidence"] for item in cleaned), 3),
        "subject_fully_in_crop": all(item["subject_fully_in_crop"] for item in keyframes),
        "minimum_crop_margin": round(min(item["crop_margin"] for item in keyframes), 5),
    }
    return keyframes, composition


__all__ = ["compose_subject_keyframes", "_safe_crop_origin"]
