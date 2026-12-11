#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Director de cobertura: variedad de escalas y alternativas de plano revisables.

Analiza la cobertura ya seleccionada y puntúa alternativas semánticas únicamente
cuando pueden medirse con el mismo tracking local. Nunca sustituye planos.
"""
from __future__ import annotations

import math
import statistics
from pathlib import Path
from typing import Any, Mapping, Sequence


SHOT_SCALES = ("wide", "medium", "close", "detail")
MINIMUM_TRACK_CONFIDENCE = 0.42
MINIMUM_APPEARANCE_SIMILARITY = 0.62
MAX_ALTERNATIVES_PER_SCENE = 2
MAX_ALTERNATIVES_PER_MONTAGE = 6

_PREFERRED_SCALES_BY_ROLE = {
    "hook": {"medium", "close", "detail"},
    "context": {"wide", "medium"},
    "development": {"medium", "close"},
    "payoff": {"close", "detail"},
    "closing": {"wide", "medium"},
    "call_to_action": {"medium", "close"},
}
_SCALE_ORDER = {scale: index for index, scale in enumerate(SHOT_SCALES)}
_APPEARANCE_CHANNELS = (range(0, 8), range(8, 12), range(12, 16))


def _finite(value: Any, fallback: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return number if math.isfinite(number) else fallback


def _valid_track(track: Any) -> bool:
    if not isinstance(track, Mapping):
        return False
    composition = track.get("composition")
    if not isinstance(composition, Mapping):
        return False
    confidence = _finite(track.get("confidence"))
    composition_confidence = _finite(composition.get("confidence"))
    return (
        confidence >= MINIMUM_TRACK_CONFIDENCE
        and composition_confidence >= 0.35
        and str(composition.get("shot_scale", "")) in SHOT_SCALES
    )


def _shot_scale(track: Any) -> str:
    if not _valid_track(track):
        return "unknown"
    return str(track["composition"]["shot_scale"])


def _appearance_signature(track: Mapping[str, Any]) -> list[float]:
    value = track.get("appearance_signature")
    if not isinstance(value, (list, tuple)) or len(value) != 16:
        return []
    try:
        values = [float(item) for item in value]
    except (TypeError, ValueError, OverflowError):
        return []
    if not all(math.isfinite(item) and item >= 0.0 for item in values):
        return []
    for channel in _APPEARANCE_CHANNELS:
        total = sum(values[index] for index in channel)
        if total <= 1e-9:
            return []
        for index in channel:
            values[index] /= total
    return values


def _appearance_similarity(left: Mapping[str, Any], right: Mapping[str, Any]) -> float | None:
    first = _appearance_signature(left)
    second = _appearance_signature(right)
    if not first or not second:
        return None
    intersections = [
        sum(min(first[index], second[index]) for index in channel)
        for channel in _APPEARANCE_CHANNELS
    ]
    return max(0.0, min(1.0, statistics.fmean(intersections)))


def _annotation_at(action_sequence: Mapping[str, Any], index: int) -> Mapping[str, Any]:
    annotations = action_sequence.get("scene_annotations")
    if not isinstance(annotations, list) or index >= len(annotations):
        return {}
    value = annotations[index]
    return value if isinstance(value, Mapping) else {}


def _scene_needs_alternative(
    index: int,
    montage_plan: Sequence[Mapping[str, Any]],
    subject_tracks: Sequence[Mapping[str, Any] | None],
    action_sequence: Mapping[str, Any],
) -> bool:
    if index >= len(subject_tracks) or not _valid_track(subject_tracks[index]):
        return False
    current_scale = _shot_scale(subject_tracks[index])
    scene = montage_plan[index]
    role = str(scene.get("story_role", "unknown"))
    preferred = _PREFERRED_SCALES_BY_ROLE.get(role)
    if preferred and current_scale not in preferred:
        return True

    annotation = _annotation_at(action_sequence, index)
    subject_id = annotation.get("sequence_subject_id")
    if not subject_id:
        return False
    previous_run = 0
    for previous_index in range(index - 1, -1, -1):
        previous = _annotation_at(action_sequence, previous_index)
        previous_track = subject_tracks[previous_index] if previous_index < len(subject_tracks) else None
        if previous.get("sequence_subject_id") != subject_id:
            break
        if _shot_scale(previous_track) != current_scale:
            break
        previous_run += 1
    return previous_run >= 2


def select_coverage_candidate_scenes(
    montage_plan: Sequence[Mapping[str, Any]] | None,
    subject_tracks: Sequence[Mapping[str, Any] | None] | None,
    action_sequence: Mapping[str, Any] | None,
) -> list[int]:
    """Selecciona escenas con una oportunidad medible de cobertura alternativa."""
    scenes = list(montage_plan or [])
    tracks = list(subject_tracks or [])
    sequence = action_sequence if isinstance(action_sequence, Mapping) else {}
    return [
        index for index, scene in enumerate(scenes)
        if isinstance(scene, Mapping)
        and isinstance(scene.get("_repair_alternatives"), list)
        and scene["_repair_alternatives"]
        and _scene_needs_alternative(index, scenes, tracks, sequence)
    ]


def build_coverage_candidate_plan(
    montage_plan: Sequence[Mapping[str, Any]],
    scene_indices: Sequence[int],
) -> list[dict[str, Any]]:
    """Extrae candidatos semánticos sin alterar los segmentos seleccionados."""
    candidates: list[dict[str, Any]] = []
    for scene_index in scene_indices:
        if scene_index >= len(montage_plan) or len(candidates) >= MAX_ALTERNATIVES_PER_MONTAGE:
            continue
        scene = montage_plan[scene_index]
        alternatives = scene.get("_repair_alternatives", [])
        if not isinstance(alternatives, list):
            continue
        for rank, option in enumerate(alternatives[:MAX_ALTERNATIVES_PER_SCENE], start=1):
            if not isinstance(option, Mapping):
                continue
            candidate = dict(option)
            candidate["_coverage_scene_index"] = scene_index
            candidate["_coverage_candidate_rank"] = rank
            candidate["semantic_text"] = str(scene.get("semantic_text", "") or "")
            candidate["story_role"] = str(scene.get("story_role", "unknown"))
            candidate["semantic_assigned_segment"] = scene.get("semantic_assigned_segment")
            candidates.append(candidate)
            if len(candidates) >= MAX_ALTERNATIVES_PER_MONTAGE:
                break
    return candidates


def _preferred_scale(role: str, candidate_scale: str) -> bool:
    preferred = _PREFERRED_SCALES_BY_ROLE.get(role)
    return bool(preferred and candidate_scale in preferred)


def _candidate_proposal(
    scene_index: int,
    selected_entry: Mapping[str, Any],
    selected_track: Mapping[str, Any],
    candidate_entry: Mapping[str, Any],
    candidate_track: Mapping[str, Any],
) -> dict[str, Any] | None:
    if not _valid_track(candidate_track):
        return None
    selected_category = str(selected_track.get("label", "")).casefold()
    candidate_category = str(candidate_track.get("label", "")).casefold()
    if not selected_category or selected_category != candidate_category:
        return None
    appearance_confidence = min(
        _finite(selected_track.get("appearance_confidence")),
        _finite(candidate_track.get("appearance_confidence")),
    )
    if appearance_confidence < 0.48:
        return None
    appearance_similarity = _appearance_similarity(selected_track, candidate_track)
    if appearance_similarity is None or appearance_similarity < MINIMUM_APPEARANCE_SIMILARITY:
        return None

    current_scale = _shot_scale(selected_track)
    candidate_scale = _shot_scale(candidate_track)
    if current_scale == candidate_scale:
        return None
    semantic_score = _finite(candidate_entry.get("semantic_match_score"))
    threshold = _finite(selected_entry.get("semantic_match_threshold"), 0.25)
    if semantic_score < threshold:
        return None
    visual_quality = max(0.0, min(1.0, _finite(candidate_entry.get("semantic_visual_quality"), 0.5)))
    role = str(selected_entry.get("story_role", "unknown"))
    role_bonus = 1.0 if _preferred_scale(role, candidate_scale) else 0.0
    rank_score = (
        0.50 * semantic_score
        + 0.25 * appearance_similarity
        + 0.15 * visual_quality
        + 0.10 * role_bonus
    )
    source_path = candidate_entry.get("path")
    if source_path is None:
        return None
    candidate_track_payload = {
        "label": candidate_track.get("label", selected_category),
        "confidence": _finite(candidate_track.get("confidence")),
        "track_id": str(candidate_track.get("track_id", "")),
        "start": list(candidate_track.get("start", (0.5, 0.5))),
        "end": list(candidate_track.get("end", (0.5, 0.5))),
        "keyframes": [
            dict(point) for point in candidate_track.get("keyframes", [])
            if isinstance(point, Mapping)
        ],
        "composition": dict(candidate_track.get("composition", {}))
        if isinstance(candidate_track.get("composition"), Mapping) else {},
        "action_story": dict(candidate_track.get("action_story", {}))
        if isinstance(candidate_track.get("action_story"), Mapping) else {},
    }
    candidate_start = round(_finite(candidate_entry.get("start")), 4)
    candidate_take = round(max(0.0, _finite(candidate_entry.get("take"))), 4)
    proposal_rank = int(candidate_entry.get("_coverage_candidate_rank", 1) or 1)
    return {
        "proposal_id": f"coverage-{scene_index}-{proposal_rank}",
        "scene_index": scene_index,
        "story_role": role,
        "subject_category": selected_category,
        "current_scale": current_scale,
        "proposed_scale": candidate_scale,
        "selected_path": str(Path(str(selected_entry.get("path", ""))).expanduser()),
        "selected_start": round(_finite(selected_entry.get("start")), 4),
        "selected_take": round(max(0.0, _finite(selected_entry.get("take"))), 4),
        "candidate_path": str(Path(str(source_path)).expanduser()),
        "candidate_start": candidate_start,
        "candidate_take": candidate_take,
        "semantic_match_score": round(semantic_score, 4),
        "visual_quality": round(visual_quality, 4),
        "appearance_similarity": round(appearance_similarity, 4),
        "rank_score": round(rank_score, 4),
        "review_required": True,
        "automatic_replacement": False,
        "explanation": (
            f"La alternativa aporta {candidate_scale} frente al plano {current_scale}; "
            f"coincide semánticamente con la escena y conserva una similitud visual "
            f"de {appearance_similarity:.2f} para la categoría {selected_category}."
        ),
        "_application": {
            "path": str(Path(str(source_path)).expanduser()),
            "start": candidate_start,
            "take": candidate_take,
            "source_duration": _finite(candidate_entry.get("source_duration")),
            "trim_start": _finite(candidate_entry.get("trim_start")),
            "trim_end": _finite(candidate_entry.get("trim_end")),
            "score": _finite(candidate_entry.get("score"), 0.5),
            "profile": dict(candidate_entry.get("profile", {}))
            if isinstance(candidate_entry.get("profile"), Mapping) else {},
            "semantic_start_offset": _finite(candidate_entry.get("semantic_start_offset")),
            "semantic_match_score": semantic_score,
            "semantic_visual_quality": visual_quality,
            "semantic_focus": dict(candidate_entry.get("semantic_focus", {}))
            if isinstance(candidate_entry.get("semantic_focus"), Mapping) else {},
            "subject_track": candidate_track_payload,
        },
    }


def _scale_transition(left: str, right: str) -> str:
    if left == "unknown" or right == "unknown":
        return "not_measurable"
    if left == right:
        return "same_scale"
    return "tighter" if _SCALE_ORDER[right] > _SCALE_ORDER[left] else "wider"


def analyze_cinematic_coverage(
    montage_plan: Sequence[Mapping[str, Any]] | None,
    subject_tracks: Sequence[Mapping[str, Any] | None] | None,
    action_sequence: Mapping[str, Any] | None,
    alternative_records: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resume variedad de cobertura y propone alternativas sin modificar el montaje."""
    scenes = list(montage_plan or [])
    tracks = list(subject_tracks or [])
    sequence = action_sequence if isinstance(action_sequence, Mapping) else {}
    scales = [_shot_scale(tracks[index]) if index < len(tracks) else "unknown"
              for index in range(len(scenes))]
    scale_distribution = {
        scale: scales.count(scale) for scale in SHOT_SCALES if scale in scales
    }
    measured_count = len([scale for scale in scales if scale != "unknown"])
    transitions: dict[str, int] = {}
    for left, right in zip(scales, scales[1:]):
        status = _scale_transition(left, right)
        transitions[status] = transitions.get(status, 0) + 1

    proposals: list[dict[str, Any]] = []
    for record in alternative_records or []:
        if not isinstance(record, Mapping):
            continue
        scene_index = int(record.get("scene_index", -1))
        if not 0 <= scene_index < len(scenes) or scene_index >= len(tracks):
            continue
        proposal = _candidate_proposal(
            scene_index, scenes[scene_index], tracks[scene_index],
            record.get("entry", {}), record.get("track", {}),
        )
        if proposal is not None:
            proposals.append(proposal)
    proposals.sort(
        key=lambda item: (item["rank_score"], item["semantic_match_score"]),
        reverse=True,
    )

    scene_gaps = []
    for index, scale in enumerate(scales):
        if scale == "unknown":
            continue
        role = str(scenes[index].get("story_role", "unknown"))
        preferred = _PREFERRED_SCALES_BY_ROLE.get(role)
        if preferred and scale not in preferred:
            scene_gaps.append({
                "scene_index": index,
                "story_role": role,
                "current_scale": scale,
                "preferred_scales": sorted(preferred),
                "alternative_available": any(item["scene_index"] == index for item in proposals),
            })

    distinct_scale_count = len(scale_distribution)
    return {
        "status": "measured" if measured_count else "not_available",
        "scene_count": len(scenes),
        "measured_scene_count": measured_count,
        "unmeasured_scene_count": max(0, len(scenes) - measured_count),
        "shot_scale_distribution": scale_distribution,
        "distinct_scale_count": distinct_scale_count,
        "scale_diversity_ratio": round(distinct_scale_count / len(SHOT_SCALES), 3),
        "scale_transition_counts": transitions,
        "narrative_coverage_gap_count": len(scene_gaps),
        "coverage_proposal_count": len(proposals),
        "coverage_candidate_count": len(alternative_records or []),
        "proposals": proposals,
        "scene_gaps": scene_gaps,
        "interpretation": (
            "La cobertura se mide con escalas observadas por tracking local. "
            "Las alternativas solo se proponen cuando conservan categoría, "
            "similitud visual y coincidencia semántica suficientes."
            if measured_count else
            "No hay escalas de plano con confianza suficiente; se conserva el montaje actual."
        ),
    }


def attach_coverage_proposals(
    clip_effects: list[dict[str, Any]],
    coverage_report: Mapping[str, Any],
) -> None:
    """Añade propuestas revisables a los clips sin modificar sus efectos."""
    grouped: dict[int, list[dict[str, Any]]] = {}
    for proposal in coverage_report.get("proposals", []):
        if not isinstance(proposal, Mapping):
            continue
        scene_index = int(proposal.get("scene_index", -1))
        grouped.setdefault(scene_index, []).append(dict(proposal))
    for index, clip in enumerate(clip_effects):
        if isinstance(clip, dict):
            clip["coverage_suggestions"] = grouped.get(index, [])


def _candidate_overlaps_plan(
    scene_index: int,
    candidate_path: str,
    candidate_start: float,
    candidate_take: float,
    montage_plan: Sequence[Mapping[str, Any]],
    margin: float = 0.10,
) -> bool:
    candidate_key = str(Path(candidate_path).expanduser().resolve(strict=False))
    candidate_end = candidate_start + candidate_take
    for index, scene in enumerate(montage_plan):
        if index == scene_index or not isinstance(scene, Mapping):
            continue
        try:
            other_path = str(Path(str(scene.get("path", ""))).expanduser().resolve(strict=False))
            other_start = float(scene.get("start", 0.0))
            other_end = other_start + float(scene.get("take", 0.0))
        except (TypeError, ValueError, OSError, OverflowError):
            continue
        if other_path != candidate_key:
            continue
        if candidate_start < other_end + margin and candidate_end > other_start - margin:
            return True
    return False


def apply_cinematic_coverage_decisions(
    montage_plan: Sequence[Mapping[str, Any]],
    clip_effects: Sequence[Mapping[str, Any]],
    coverage_report: Mapping[str, Any],
    selected_proposal_ids: Sequence[str] | None,
    *,
    fps: int = 30,
) -> dict[str, Any]:
    """Aplica únicamente alternativas aprobadas, preservando duración y tiempos de corte."""
    from copy import deepcopy

    updated_plan = [deepcopy(dict(item)) for item in montage_plan]
    updated_effects = [deepcopy(dict(item)) for item in clip_effects]
    selected_ids = {str(value) for value in (selected_proposal_ids or []) if str(value)}
    raw_proposals = coverage_report.get("proposals", [])
    proposals = [
        item for item in raw_proposals
        if isinstance(item, Mapping) and str(item.get("proposal_id", "")) in selected_ids
    ] if isinstance(raw_proposals, list) else []
    proposals.sort(
        key=lambda item: (_finite(item.get("rank_score")), _finite(item.get("semantic_match_score"))),
        reverse=True,
    )
    accepted_ids: list[str] = []
    accepted_scenes: list[int] = []
    rejected_ids: list[str] = []
    accepted_scene_set: set[int] = set()
    frame_tolerance = 1.0 / max(1, int(fps)) + 1e-6

    for proposal in proposals:
        proposal_id = str(proposal.get("proposal_id", ""))
        scene_index = int(proposal.get("scene_index", -1))
        application = proposal.get("_application")
        if not isinstance(application, Mapping) or not 0 <= scene_index < len(updated_plan):
            rejected_ids.append(proposal_id)
            continue
        current_entry = updated_plan[scene_index]
        current_effect = updated_effects[scene_index] if scene_index < len(updated_effects) else {}
        try:
            candidate_path = Path(str(application.get("path", ""))).expanduser().resolve(strict=False)
            candidate_start = max(0.0, float(application.get("start")))
            candidate_take = float(application.get("take"))
            current_take = float(current_entry.get("take", 0.0))
            trim_start = max(0.0, float(application.get("trim_start", current_entry.get("trim_start", 0.0))))
            raw_trim_end = application.get("trim_end", current_entry.get("trim_end"))
            raw_source_duration = application.get("source_duration", current_entry.get("source_duration"))
            source_limit = float(raw_source_duration) if raw_source_duration is not None else float("inf")
            trim_end = min(float(raw_trim_end), source_limit) if raw_trim_end is not None else source_limit
        except (TypeError, ValueError, OSError, OverflowError):
            rejected_ids.append(proposal_id)
            continue
        if (
            scene_index in accepted_scene_set
            or not candidate_path.is_file()
            or candidate_take <= 0.0
            or current_take <= 0.0
            or abs(candidate_take - current_take) > frame_tolerance
            or candidate_start < trim_start - 1e-6
            or candidate_start + current_take > trim_end + 1e-6
            or _candidate_overlaps_plan(
                scene_index, str(candidate_path), candidate_start, current_take, updated_plan,
            )
        ):
            rejected_ids.append(proposal_id)
            continue

        current_entry["path"] = candidate_path
        current_entry["start"] = candidate_start
        current_entry["take"] = current_take
        current_entry["source_duration"] = source_limit if math.isfinite(source_limit) else current_entry.get("source_duration")
        current_entry["trim_start"] = trim_start
        current_entry["trim_end"] = trim_end if math.isfinite(trim_end) else current_entry.get("trim_end")
        current_entry["score"] = _finite(application.get("score"), _finite(current_entry.get("score")))
        current_entry["profile"] = dict(application.get("profile", current_entry.get("profile", {})))
        current_entry["semantic_start_offset"] = _finite(application.get("semantic_start_offset"))
        current_entry["semantic_match_score"] = _finite(application.get("semantic_match_score"))
        current_entry["semantic_visual_quality"] = _finite(application.get("semantic_visual_quality"))
        current_entry.pop("_repair_alternatives", None)
        current_entry.pop("_repair_ranked_options", None)
        focus = application.get("semantic_focus")
        if isinstance(focus, Mapping) and focus:
            current_entry["semantic_focus"] = dict(focus)
        else:
            current_entry.pop("semantic_focus", None)
        current_entry["coverage_decision"] = "accepted"
        subject_track = application.get("subject_track")
        if isinstance(current_effect, dict) and isinstance(subject_track, Mapping):
            start = subject_track.get("start", (0.5, 0.5))
            end = subject_track.get("end", start)
            try:
                start_x, start_y = float(start[0]), float(start[1])
                end_x, end_y = float(end[0]), float(end[1])
            except (TypeError, ValueError, IndexError, OverflowError):
                start_x = start_y = end_x = end_y = 0.5
            current_effect.update({
                "camera_motion": "static",
                "focus_x": max(0.0, min(1.0, start_x)),
                "focus_y": max(0.0, min(1.0, start_y)),
                "focus_x_end": max(0.0, min(1.0, end_x)),
                "focus_y_end": max(0.0, min(1.0, end_y)),
                "focus_source": f"yolos:{subject_track.get('label', 'object')}",
                "tracked_subject": str(subject_track.get("label", "")),
                "subject_confidence": round(_finite(subject_track.get("confidence")), 3),
                "subject_track_id": str(subject_track.get("track_id", "")),
                "composition": dict(subject_track.get("composition", {}))
                if isinstance(subject_track.get("composition"), Mapping) else {},
                "action_story": dict(subject_track.get("action_story", {}))
                if isinstance(subject_track.get("action_story"), Mapping) else {},
                "focus_keyframes": [
                    dict(point) for point in subject_track.get("keyframes", [])
                    if isinstance(point, Mapping) and {"time", "x", "y"}.issubset(point)
                ],
                "motion_strength": 0.0,
                "motion_energy": 0.0,
                "speed_ramp": False,
            })
            current_effect.pop("color_grade", None)

        if isinstance(current_effect, dict):
            for suggestion in current_effect.get("coverage_suggestions", []):
                if isinstance(suggestion, dict) and suggestion.get("proposal_id") == proposal_id:
                    suggestion["decision"] = "accepted"
            current_effect["coverage_decision"] = "accepted"
            current_effect["coverage_selected_proposal_id"] = proposal_id
        accepted_ids.append(proposal_id)
        accepted_scenes.append(scene_index)
        accepted_scene_set.add(scene_index)

    for effect in updated_effects:
        for suggestion in effect.get("coverage_suggestions", []):
            if isinstance(suggestion, dict) and not suggestion.get("decision"):
                suggestion["decision"] = (
                    "rejected" if str(suggestion.get("proposal_id", "")) in selected_ids
                    else "dismissed"
                )

    return {
        "montage_plan": updated_plan,
        "clip_effects": updated_effects,
        "accepted_proposal_ids": accepted_ids,
        "rejected_proposal_ids": rejected_ids,
        "accepted_scene_indices": accepted_scenes,
        "accepted_count": len(accepted_ids),
        "decision_status": "applied" if accepted_ids else "dismissed",
    }
