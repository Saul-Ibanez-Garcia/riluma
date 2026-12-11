#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cues temporales de acción y continuidad narrativa a partir del tracking.

Este módulo no es un clasificador neuronal de acciones. Resume evidencia
geométrica de las trayectorias YOLOS y la contrasta de forma prudente con verbos
presentes en la narración para orientar montaje y continuidad.
"""
from __future__ import annotations

import math
import re
import statistics
import unicodedata
from typing import Any, Mapping, Sequence


def _finite(value: Any, fallback: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return number if math.isfinite(number) else fallback


def _normalized(text: Any) -> str:
    value = unicodedata.normalize("NFKD", str(text or "").casefold())
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9 ]+", " ", value)


_ACTION_HINTS = {
    "approach": ("acerca", "aproxima", "viene hacia", "se aproxima"),
    "recede": ("aleja", "retira", "se marcha", "se aleja"),
    "move": ("camina", "corre", "avanza", "mueve", "desplaza", "conduce", "circula"),
    "enter": ("entra", "ingresa", "accede"),
    "exit": ("sale", "abandona", "se retira"),
    "reveal": ("muestra", "presenta", "revela", "descubre"),
    "manipulate": ("abre", "cierra", "levanta", "coloca", "sostiene", "sirve", "prepara"),
}


def _narration_intent(text: str) -> str:
    normalized = _normalized(text)
    for intent, phrases in _ACTION_HINTS.items():
        if any(re.search(rf"\b{re.escape(_normalized(phrase))}\b", normalized) for phrase in phrases):
            return intent
    return "unspecified"


def build_action_story_profile(
    keyframes: Sequence[dict[str, Any]], *, label: str = "object", narration_text: str = "",
) -> dict[str, Any]:
    """Resume desplazamiento, aproximación y correspondencia verbal prudente."""
    points = []
    areas = []
    confidences = []
    for item in keyframes or []:
        if not isinstance(item, dict):
            continue
        center = item.get("subject_center")
        if not isinstance(center, (list, tuple)) or len(center) != 2:
            continue
        time = max(0.0, _finite(item.get("time")))
        x, y = _finite(center[0], 0.5), _finite(center[1], 0.5)
        points.append((time, x, y))
        area = _finite(item.get("area"), -1.0)
        if area >= 0:
            areas.append(area)
        confidences.append(max(0.0, min(1.0, _finite(item.get("confidence")))))
    if len(points) < 2:
        return {
            "action": "unclassified", "direction": "unknown", "speed": 0.0,
            "area_change": 0.0, "narration_intent": _narration_intent(narration_text),
            "alignment": "not_measurable", "confidence": 0.0,
            "evidence": "insufficient_tracking_samples",
        }

    points.sort(key=lambda item: item[0])
    duration = max(0.05, points[-1][0] - points[0][0])
    dx = points[-1][1] - points[0][1]
    dy = points[-1][2] - points[0][2]
    path_length = sum(math.hypot(b[1] - a[1], b[2] - a[2]) for a, b in zip(points, points[1:]))
    speed = path_length / duration
    displacement = math.hypot(dx, dy)
    straightness = max(0.0, min(1.0, displacement / max(path_length, 1e-6)))
    area_change = 0.0
    if len(areas) >= 2 and areas[0] > 1e-5:
        area_change = (areas[-1] - areas[0]) / areas[0]

    if area_change >= 0.32 and abs(dx) < 0.12 and abs(dy) < 0.12:
        action, direction = "approaching", "toward_camera"
    elif area_change <= -0.32 and abs(dx) < 0.12 and abs(dy) < 0.12:
        action, direction = "receding", "away_from_camera"
    elif speed < 0.018 or path_length < 0.045:
        action, direction = "stationary", "center"
    elif abs(dx) >= abs(dy) * 0.82 and abs(dx) >= 0.045:
        direction = "right" if dx > 0 else "left"
        action = "moving_horizontally"
    elif abs(dy) >= 0.045:
        direction = "down" if dy > 0 else "up"
        action = "moving_vertically"
    else:
        action, direction = "moving", "complex"

    intent = _narration_intent(narration_text)
    if intent == "approach":
        alignment = "supported" if action == "approaching" else "not_supported" if action in {"stationary", "receding"} else "uncertain"
    elif intent == "recede":
        alignment = "supported" if action == "receding" else "not_supported" if action in {"stationary", "approaching"} else "uncertain"
    elif intent in {"move", "enter", "exit"}:
        alignment = "supported" if action in {"moving_horizontally", "moving_vertically", "moving", "approaching", "receding"} else "not_supported" if action == "stationary" else "uncertain"
    elif intent in {"reveal", "manipulate"}:
        alignment = "not_measurable"
    else:
        alignment = "not_specified"

    persistence = min(1.0, len(points) / max(2, len(keyframes or [])))
    confidence = statistics.fmean(confidences) if confidences else 0.0
    confidence *= 0.55 + 0.25 * persistence + 0.20 * straightness
    return {
        "action": action,
        "direction": direction,
        "speed": round(speed, 4),
        "displacement": round(displacement, 4),
        "straightness": round(straightness, 3),
        "area_change": round(max(-1.0, min(3.0, area_change)), 3),
        "narration_intent": intent,
        "alignment": alignment,
        "confidence": round(max(0.0, min(1.0, confidence)), 3),
        "evidence": "tracked_bbox_trajectory",
        "subject_category": str(label or "object")[:48],
    }


def compare_action_continuity(left: dict[str, Any] | None, right: dict[str, Any] | None) -> dict[str, Any]:
    """Compara dirección/acción entre dos planos sin forzar continuidad falsa."""
    if not isinstance(left, dict) or not isinstance(right, dict):
        return {"status": "not_measurable", "score": None}
    directions = {"left", "right", "up", "down", "toward_camera", "away_from_camera"}
    left_direction, right_direction = left.get("direction"), right.get("direction")
    confidence = min(_finite(left.get("confidence")), _finite(right.get("confidence")))
    if confidence < 0.28 or left_direction not in directions or right_direction not in directions:
        return {"status": "not_measurable", "score": None}
    same_category = left.get("subject_category") == right.get("subject_category")
    same_direction = left_direction == right_direction
    if same_direction:
        score = 0.82 if same_category else 0.68
        status = "matching_direction" if same_category else "direction_continues"
    else:
        score = 0.22 if same_category else 0.34
        status = "direction_change"
    return {"status": status, "score": round(score, 3), "same_category": bool(same_category)}


_MOVING_ACTIONS = {
    "approaching", "receding", "moving_horizontally", "moving_vertically", "moving",
}
_VALID_DIRECTIONS = {
    "left", "right", "up", "down", "toward_camera", "away_from_camera",
}


def _is_measurable_action(profile: Mapping[str, Any] | None) -> bool:
    if not isinstance(profile, Mapping):
        return False
    if str(profile.get("action") or "").strip() in {"", "unclassified"}:
        return False
    return _finite(profile.get("confidence")) >= 0.42


def _progression_result(
    status: str, score: float | None, guidance: str, review: bool = False,
) -> dict[str, Any]:
    return {
        "status": status,
        "score": round(score, 3) if score is not None else None,
        "visual_continuation": guidance,
        "review_recommended": review,
    }


def compare_action_story_progression(
    previous: Mapping[str, Any] | None,
    following: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Compara el desarrollo de una acción entre dos planos con tracking fiable."""
    if not _is_measurable_action(previous) or not _is_measurable_action(following):
        return _progression_result("not_measurable", None, "neutral_transition")
    confidence = min(_finite(previous.get("confidence")), _finite(following.get("confidence")))
    previous_category = str(previous.get("subject_category") or "").casefold()
    following_category = str(following.get("subject_category") or "").casefold()
    if not previous_category or previous_category != following_category:
        return _progression_result("subject_change", None, "establish_new_subject")

    alignments = (previous.get("alignment"), following.get("alignment"))
    if "not_supported" in alignments and confidence >= 0.55:
        return _progression_result(
            "narration_conflict", 0.25, "review_narration_action_alignment", True,
        )

    previous_action = str(previous.get("action", "unclassified"))
    following_action = str(following.get("action", "unclassified"))
    if previous_action in _MOVING_ACTIONS and following_action == "stationary":
        return _progression_result("action_resolves", 0.78, "hold_on_action_resolution")
    if previous_action == "stationary" and following_action in _MOVING_ACTIONS:
        return _progression_result("action_begins", 0.76, "lead_into_action")

    previous_direction = previous.get("direction")
    following_direction = following.get("direction")
    both_moving = previous_action in _MOVING_ACTIONS and following_action in _MOVING_ACTIONS
    if both_moving and previous_direction in _VALID_DIRECTIONS and following_direction in _VALID_DIRECTIONS:
        if previous_direction == following_direction:
            return _progression_result("action_continues", 0.86, "carry_motion_direction")
        return _progression_result("direction_reversal", 0.28, "clean_cut_for_direction_change", True)
    if previous_action == following_action == "stationary":
        return _progression_result("action_holds", 0.72, "hold_on_subject")
    return _progression_result("action_changes", 0.58, "neutral_action_change")


def summarize_action_continuity(transitions: Sequence[dict[str, Any]] | None) -> dict[str, Any]:
    """Resume la continuidad direccional medida sin penalizar datos ausentes."""
    items = [item for item in (transitions or []) if isinstance(item, dict)]
    matching_statuses = {"matching_direction", "direction_continues"}
    measured_scores: list[float] = []
    progression_scores: list[float] = []
    measured_boundaries: set[int] = set()
    progression_observed_count = 0
    progression_counts: dict[str, int] = {}
    guidance_counts: dict[str, int] = {}
    matching_count = 0
    direction_change_count = 0
    review_count = 0
    for index, item in enumerate(items):
        status = str(item.get("action_continuity", "not_measurable"))
        score = _finite(item.get("action_continuity_score"), float("nan"))
        if status in matching_statuses:
            matching_count += 1
        elif status == "direction_change":
            direction_change_count += 1
        if math.isfinite(score):
            measured_scores.append(max(0.0, min(1.0, score)))
            measured_boundaries.add(index)
        progression = str(item.get("action_progression", "not_measurable"))
        guidance = str(item.get("visual_continuation", "neutral_transition"))
        progression_counts[progression] = progression_counts.get(progression, 0) + 1
        progression_score = _finite(item.get("action_progression_score"), float("nan"))
        if progression != "not_measurable":
            progression_observed_count += 1
            measured_boundaries.add(index)
            if math.isfinite(progression_score):
                progression_scores.append(max(0.0, min(1.0, progression_score)))
        guidance_counts[guidance] = guidance_counts.get(guidance, 0) + 1
        review_count += int(bool(item.get("action_review_recommended", False)))

    direction_count = len(measured_scores)
    measured_count = len(measured_boundaries)
    progression_count = progression_observed_count
    total_count = len(items)
    not_measurable_count = max(0, total_count - measured_count)
    return {
        "status": "measured" if measured_count else "not_available",
        "transition_count": total_count,
        "measured_boundary_count": measured_count,
        "matching_direction_count": matching_count,
        "direction_change_count": direction_change_count,
        "not_measurable_count": not_measurable_count,
        "measurement_coverage_ratio": round(measured_count / total_count, 3) if total_count else 0.0,
        "matching_direction_ratio": round(matching_count / direction_count, 3) if direction_count else None,
        "mean_continuity_score": round(statistics.fmean(measured_scores), 3) if measured_scores else None,
        "action_progression_count": progression_count,
        "action_progression_coverage_ratio": round(progression_count / total_count, 3) if total_count else 0.0,
        "action_progression_counts": progression_counts,
        "mean_action_progression_score": (
            round(statistics.fmean(progression_scores), 3) if progression_scores else None
        ),
        "visual_continuation_guidance_counts": guidance_counts,
        "review_recommended_count": review_count,
        "interpretation": (
            "La continuidad y progresión se estiman con trayectorias YOLOS por plano; "
            "las inversiones pueden ser intencionales y los conflictos de narración requieren revisión."
            if measured_count or progression_count else
            "No hubo trayectorias suficientes para orientar la progresión de acción entre planos."
        ),
    }


__all__ = [
    "build_action_story_profile", "compare_action_continuity",
    "compare_action_story_progression", "summarize_action_continuity",
]
