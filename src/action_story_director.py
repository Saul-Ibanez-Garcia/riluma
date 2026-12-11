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


_APPEARANCE_CHANNELS = (range(0, 8), range(8, 12), range(12, 16))
_SHOT_SCALE_ORDER = {"wide": 0, "medium": 1, "close": 2, "detail": 3}


def _normalize_appearance_signature(value: Any) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 16:
        return []
    try:
        values = [float(item) for item in value]
    except (TypeError, ValueError, OverflowError):
        return []
    if not all(math.isfinite(item) and item >= 0.0 for item in values):
        return []
    for indices in _APPEARANCE_CHANNELS:
        total = sum(values[index] for index in indices)
        if total <= 1e-9:
            return []
        for index in indices:
            values[index] /= total
    return values


def _appearance_signature_similarity(left: Sequence[float], right: Sequence[float]) -> float | None:
    if len(left) != 16 or len(right) != 16:
        return None
    intersections = [
        sum(min(left[index], right[index]) for index in indices)
        for indices in _APPEARANCE_CHANNELS
    ]
    return max(0.0, min(1.0, statistics.fmean(intersections)))


def _sequence_progression(previous: Mapping[str, Any] | None,
                          current: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(previous, Mapping) or not isinstance(current, Mapping):
        return _progression_result("not_measurable", None, "neutral_transition")
    return compare_action_story_progression(previous, current)


def analyze_action_story_sequence(
    subject_tracks: Sequence[Mapping[str, Any] | None] | None,
    montage_plan: Sequence[Mapping[str, Any]] | None,
    *,
    maximum_subject_gap: int = 8,
    appearance_threshold: float = 0.84,
    ambiguity_margin: float = 0.07,
) -> dict[str, Any]:
    """Construye un mapa de sujetos, acciones y escalas para todo el montaje.

    La asociación entre planos usa solo una firma HSV de baja resolución,
    categoría genérica y confianza. No usa rostros, embeddings biométricos ni
    intenta identificar personas fuera de esta secuencia.
    """
    tracks = list(subject_tracks or [])
    scenes = list(montage_plan or [])
    scene_count = max(len(tracks), len(scenes))
    entities: list[dict[str, Any]] = []
    annotations: list[dict[str, Any]] = []
    shot_scale_counts: dict[str, int] = {}
    action_progression_counts: dict[str, int] = {}
    relation_counts: dict[str, int] = {}
    reappearance_count = 0
    perspective_change_count = 0
    repeated_scale_warning_count = 0
    lead_room_conflict_count = 0
    sequence_review_count = 0
    signature_scene_count = 0
    tracked_scene_count = 0

    for scene_index in range(scene_count):
        track = tracks[scene_index] if scene_index < len(tracks) else None
        scene = scenes[scene_index] if scene_index < len(scenes) else {}
        track = track if isinstance(track, Mapping) else {}
        scene = scene if isinstance(scene, Mapping) else {}
        action = track.get("action_story")
        action = dict(action) if isinstance(action, Mapping) else {}
        composition = track.get("composition")
        composition = dict(composition) if isinstance(composition, Mapping) else {}
        category = str(track.get("label") or action.get("subject_category") or "").strip().casefold()
        track_confidence = max(0.0, min(1.0, _finite(track.get("confidence"))))
        appearance_confidence = max(
            0.0, min(1.0, _finite(track.get("appearance_confidence")))
        )
        signature = _normalize_appearance_signature(track.get("appearance_signature"))
        eligible = bool(category and signature and track_confidence >= 0.42 and appearance_confidence >= 0.48)
        if eligible:
            signature_scene_count += 1
        if category and track_confidence >= 0.42:
            tracked_scene_count += 1

        shot_scale = str(composition.get("shot_scale", "unknown")).casefold()
        if shot_scale in _SHOT_SCALE_ORDER:
            shot_scale_counts[shot_scale] = shot_scale_counts.get(shot_scale, 0) + 1
        movement_direction = str(action.get("direction", "unknown")).casefold()
        lead_room = str(composition.get("lead_room", "unknown")).casefold()
        lead_room_status = "not_measurable"
        if movement_direction in {"left", "right"} and lead_room in {"left", "right"}:
            lead_room_status = "aligned" if movement_direction == lead_room else "opposed"
            if lead_room_status == "opposed":
                lead_room_conflict_count += 1

        matched_entity = None
        match_status = "not_measurable" if not eligible else "new_subject"
        candidates: list[tuple[float, dict[str, Any]]] = []
        if eligible:
            for entity in entities:
                gap = scene_index - int(entity["last_scene_index"])
                if gap < 1 or gap > max(1, int(maximum_subject_gap)):
                    continue
                if entity["category"] != category:
                    continue
                similarity = _appearance_signature_similarity(signature, entity["signature"])
                if similarity is not None:
                    candidates.append((similarity, entity))
            candidates.sort(key=lambda item: (item[0], item[1]["sequence_subject_id"]), reverse=True)
            if candidates:
                best_similarity, best_entity = candidates[0]
                second_similarity = candidates[1][0] if len(candidates) > 1 else 0.0
                margin = best_similarity - second_similarity
                if best_similarity >= appearance_threshold and (
                    len(candidates) == 1 or margin >= ambiguity_margin
                ):
                    matched_entity = best_entity
                    match_status = "matched"
                elif best_similarity >= appearance_threshold and margin < ambiguity_margin:
                    match_status = "ambiguous"
                elif best_similarity < 0.58:
                    match_status = "new_subject"
                else:
                    match_status = "ambiguous"

        if eligible and matched_entity is None and match_status == "new_subject":
            matched_entity = {
                "sequence_subject_id": f"sequence-subject-{len(entities) + 1}",
                "category": category,
                "signature": list(signature),
                "last_scene_index": scene_index,
                "scene_count": 0,
                "reappearance_count": 0,
                "last_action": None,
                "last_scale": "unknown",
                "same_scale_run": 0,
            }
            entities.append(matched_entity)

        perspective_transition = "not_measurable"
        perspective_guidance = "neutral_perspective"
        subject_id = None
        subject_appearance_index = 0
        sequence_action = _progression_result("not_measurable", None, "neutral_transition")
        if matched_entity is not None:
            subject_id = matched_entity["sequence_subject_id"]
            previous_scene_index = int(matched_entity["last_scene_index"])
            gap = scene_index - previous_scene_index
            subject_appearance_index = int(matched_entity["scene_count"]) + 1
            if matched_entity["scene_count"] == 0:
                perspective_guidance = "establish_subject_perspective"
            elif gap > 1:
                matched_entity["reappearance_count"] += 1
                reappearance_count += 1
                perspective_guidance = "reestablish_returning_subject"
            else:
                perspective_guidance = "continue_subject_coverage"
            previous_scale = str(matched_entity.get("last_scale", "unknown"))
            if shot_scale in _SHOT_SCALE_ORDER and previous_scale in _SHOT_SCALE_ORDER:
                if shot_scale == previous_scale:
                    perspective_transition = "same_scale"
                elif _SHOT_SCALE_ORDER[shot_scale] > _SHOT_SCALE_ORDER[previous_scale]:
                    perspective_transition = "progressive_tightening"
                    perspective_change_count += 1
                else:
                    perspective_transition = "reestablishing_wide"
                    perspective_change_count += 1
            if gap == 1 and shot_scale in _SHOT_SCALE_ORDER and shot_scale == previous_scale:
                matched_entity["same_scale_run"] += 1
            else:
                matched_entity["same_scale_run"] = 1 if shot_scale in _SHOT_SCALE_ORDER else 0
            if matched_entity["same_scale_run"] >= 3:
                perspective_guidance = "vary_subject_scale_if_coverage_allows"
                repeated_scale_warning_count += 1
                sequence_review_count += 1
            sequence_action = _sequence_progression(matched_entity.get("last_action"), action)
            progression_status = str(sequence_action.get("status", "not_measurable"))
            if progression_status != "not_measurable":
                action_progression_counts[progression_status] = (
                    action_progression_counts.get(progression_status, 0) + 1
                )
                sequence_review_count += int(bool(sequence_action.get("review_recommended")))
            matched_entity["signature"] = [
                round(previous * 0.78 + current * 0.22, 6)
                for previous, current in zip(matched_entity["signature"], signature)
            ]
            matched_entity["last_scene_index"] = scene_index
            matched_entity["scene_count"] += 1
            matched_entity["last_action"] = action or None
            if shot_scale in _SHOT_SCALE_ORDER:
                matched_entity["last_scale"] = shot_scale
        elif eligible and match_status == "ambiguous":
            perspective_guidance = "avoid_unverified_subject_link"

        if lead_room_status == "opposed":
            perspective_guidance = "review_lead_room_alignment"
            sequence_review_count += 1

        annotations.append({
            "scene_index": scene_index,
            "sequence_subject_id": subject_id,
            "subject_match_status": match_status,
            "subject_appearance_index": subject_appearance_index,
            "perspective_transition": perspective_transition,
            "perspective_guidance": perspective_guidance,
            "shot_scale": shot_scale if shot_scale in _SHOT_SCALE_ORDER else "unknown",
            "lead_room_status": lead_room_status,
            "sequence_action_progression": sequence_action["status"],
            "sequence_action_score": sequence_action["score"],
            "sequence_visual_guidance": sequence_action["visual_continuation"],
            "review_recommended": bool(sequence_action["review_recommended"])
            or perspective_guidance in {
                "vary_subject_scale_if_coverage_allows", "review_lead_room_alignment",
            },
        })

    boundaries: list[dict[str, Any]] = []
    for index in range(max(0, scene_count - 1)):
        left = annotations[index]
        right = annotations[index + 1]
        left_id = left.get("sequence_subject_id")
        right_id = right.get("sequence_subject_id")
        if left_id and right_id:
            relation = "same_appearance_candidate" if left_id == right_id else "different_appearance_candidate"
        else:
            relation = "not_measurable"
        relation_counts[relation] = relation_counts.get(relation, 0) + 1
        boundaries.append({
            "left_scene_index": index,
            "right_scene_index": index + 1,
            "subject_relation": relation,
            "perspective_transition": right.get("perspective_transition", "not_measurable"),
            "perspective_guidance": right.get("perspective_guidance", "neutral_perspective"),
            "sequence_action_progression": right.get("sequence_action_progression", "not_measurable"),
            "review_recommended": bool(right.get("review_recommended", False)),
        })

    recurring_subject_count = sum(1 for entity in entities if entity["scene_count"] >= 2)
    perspective_measured_count = sum(
        1 for annotation in annotations if annotation["shot_scale"] != "unknown"
    )
    return {
        "status": "measured" if signature_scene_count >= 2 or perspective_change_count else "not_available",
        "scene_count": scene_count,
        "tracked_scene_count": tracked_scene_count,
        "appearance_signature_scene_count": signature_scene_count,
        "sequence_subject_candidate_count": len(entities),
        "recurring_subject_candidate_count": recurring_subject_count,
        "subject_reappearance_count": reappearance_count,
        "same_appearance_candidate_boundary_count": relation_counts.get("same_appearance_candidate", 0),
        "different_appearance_candidate_boundary_count": relation_counts.get("different_appearance_candidate", 0),
        "unmeasurable_subject_boundary_count": relation_counts.get("not_measurable", 0),
        "subject_match_coverage_ratio": round(
            (relation_counts.get("same_appearance_candidate", 0) + relation_counts.get("different_appearance_candidate", 0))
            / max(1, len(boundaries)), 3,
        ) if boundaries else 0.0,
        "perspective_measured_scene_count": perspective_measured_count,
        "perspective_coverage_ratio": round(
            perspective_measured_count / max(1, scene_count), 3,
        ) if scene_count else 0.0,
        "perspective_change_count": perspective_change_count,
        "repeated_scale_warning_count": repeated_scale_warning_count,
        "lead_room_conflict_count": lead_room_conflict_count,
        "shot_scale_distribution": shot_scale_counts,
        "sequence_action_progression_counts": action_progression_counts,
        "sequence_review_recommended_count": sequence_review_count,
        "interpretation": (
            "La secuencia enlaza sujetos por categoría y firma cromática HSV de baja resolución; "
            "la perspectiva se estima por escala de plano, sin inferir ángulos de cámara."
            if signature_scene_count >= 2 or perspective_measured_count else
            "No hay suficientes trayectorias o escalas de plano para medir relaciones a lo largo de la secuencia."
        ),
        "scene_annotations": annotations,
        "boundaries": boundaries,
    }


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
    "compare_action_story_progression", "analyze_action_story_sequence",
    "summarize_action_continuity",
]
