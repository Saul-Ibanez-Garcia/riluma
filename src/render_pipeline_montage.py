#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Planificación de montaje y transiciones para la exportación."""
from __future__ import annotations

from typing import Any

from montage_planner import plan_unique_montage
from narrative_structure import summarize_narrative_assignments
from render_pipeline_models import ExportProfile, MontagePreparation, SourceAnalysis
from transition_engine import (
    align_montage_cuts_to_audio, analyze_narration, plan_automatic_transitions, recommend_shot_duration,
)


def _summarize_editorial_plan(montage_plan: list[dict[str, Any]]) -> dict[str, Any]:
    """Retiene métricas de montaje sin rutas ni contenido de narración."""
    import math
    import statistics

    items = [item for item in montage_plan if isinstance(item, dict)]
    semantic = []
    margins = []
    selection_scores = []
    best_available_scores = []
    insufficient_match_count = 0
    semantic_thresholds = []
    visual_tiebreak_count = 0
    opening_hook_tiebreak_count = 0
    narrative_role_tiebreak_count = 0
    takes = []
    source_counts: dict[str, int] = {}
    for item in items:
        try:
            take = float(item.get("take", 0.0))
            if math.isfinite(take) and take > 0:
                takes.append(take)
        except (TypeError, ValueError, OverflowError):
            pass
        path = item.get("path")
        if path is not None:
            key = str(path).casefold()
            source_counts[key] = source_counts.get(key, 0) + 1
        score = item.get("semantic_match_score")
        if score is not None:
            try:
                value = float(score)
                if math.isfinite(value):
                    semantic.append(value)
            except (TypeError, ValueError, OverflowError):
                pass
        margin = item.get("semantic_match_margin")
        if margin is not None:
            try:
                value = float(margin)
                if math.isfinite(value):
                    margins.append(value)
            except (TypeError, ValueError, OverflowError):
                pass
        selection_score = item.get("semantic_selection_score")
        if selection_score is not None:
            try:
                value = float(selection_score)
                if math.isfinite(value):
                    selection_scores.append(value)
            except (TypeError, ValueError, OverflowError):
                pass
        best_available = item.get("semantic_best_available_score")
        if best_available is not None:
            try:
                value = float(best_available)
                if math.isfinite(value):
                    best_available_scores.append(value)
            except (TypeError, ValueError, OverflowError):
                pass
        threshold = item.get("semantic_match_threshold")
        if threshold is not None:
            try:
                value = float(threshold)
                if math.isfinite(value) and -1.0 <= value <= 1.0:
                    semantic_thresholds.append(value)
            except (TypeError, ValueError, OverflowError):
                pass
        if item.get("semantic_match_sufficient") is False:
            insufficient_match_count += 1
        selection_mode = item.get("semantic_selection_mode")
        if selection_mode == "visual_quality_tiebreak":
            visual_tiebreak_count += 1
        elif selection_mode == "opening_visual_hook_tiebreak":
            opening_hook_tiebreak_count += 1
        elif str(selection_mode).endswith("_role_tiebreak"):
            narrative_role_tiebreak_count += 1
    return {
        "scene_count": len(items),
        "semantic_scene_count": len(semantic),
        "mean_semantic_match": round(statistics.fmean(semantic), 5) if semantic else None,
        "low_confidence_scene_count": sum(1 for value in margins if value < 0.015),
        "insufficient_semantic_match_count": insufficient_match_count,
        "semantic_match_threshold": round(statistics.fmean(semantic_thresholds), 5) if semantic_thresholds else None,
        "mean_best_available_semantic_match": round(statistics.fmean(best_available_scores), 5) if best_available_scores else None,
        "mean_selection_score": round(statistics.fmean(selection_scores), 5) if selection_scores else None,
        "visual_tiebreak_scene_count": visual_tiebreak_count,
        "opening_hook_tiebreak_scene_count": opening_hook_tiebreak_count,
        "narrative_role_tiebreak_scene_count": narrative_role_tiebreak_count,
        "reused_source_count": sum(1 for count in source_counts.values() if count > 1),
        "mean_shot_seconds": round(statistics.fmean(takes), 3) if takes else None,
        "narrative_arc": summarize_narrative_assignments(items),
    }


def prepare_montage(source: SourceAnalysis, settings: dict[str, Any],
                    profile: ExportProfile, log, cancel_event=None) -> MontagePreparation:
    framing = settings.get("framing", "Rellenar y recortar")
    automatic_transitions = bool(settings.get("auto_transitions", True)) and source.duration > 0.6
    narration_profile = analyze_narration(source.narration_words, source.duration)
    shot_duration = recommend_shot_duration(
        narration_profile, float(settings.get("shot_duration", 4.0)), source.music_beats
    )
    log(f"Ritmo visual automático: duración media objetivo de {shot_duration:.2f} s por plano, adaptada a la narración.")

    montage_plan, _transition_duration, _raw_total, _shortfall = plan_unique_montage(
        source.valid_clips,
        source.duration,
        automatic_transitions,
        framing,
        log,
        width=profile.width,
        height=profile.height,
        fps=profile.fps,
        manual_order=bool(settings.get("manual_order", False)),
        trim_ranges=settings.get("clip_trim_ranges", {}),
        semantic_words=source.narration_words
        if str(settings.get("montage_order", "")) == "Semántico (CLIP local)" else None,
        semantic_prompt=str(settings.get("semantic_prompt", "")),
        semantic_model_path=str(settings.get("semantic_model_path", "")),
        cancel_event=cancel_event,
        shot_duration=shot_duration,
        semantic_fallback=bool(settings.get("_autodirector_requested", False)),
    )
    settings["_riluma_editorial_plan"] = _summarize_editorial_plan(montage_plan)

    if automatic_transitions and len(montage_plan) > 1:
        alignment = align_montage_cuts_to_audio(
            montage_plan, source.narration_words, source.music_beats, profile.fps, log,
        )
        rhythm = alignment.get("rhythm", {}) if isinstance(alignment, dict) else {}
        if isinstance(rhythm, dict):
            settings["_riluma_music_rhythm"] = {
                "status": str(rhythm.get("status", "insufficient_data")),
                "estimated_bpm": rhythm.get("estimated_bpm"),
                "confidence": float(rhythm.get("confidence", 0.0) or 0.0),
                "beat_count": int(rhythm.get("beat_count", 0) or 0),
            }
        music_sync = alignment.get("music_sync", {}) if isinstance(alignment, dict) else {}
        if isinstance(music_sync, dict):
            settings["_riluma_music_sync"] = {
                "status": str(music_sync.get("status", "not_available")),
                "measured_cut_count": int(music_sync.get("measured_cut_count", 0) or 0),
                "mean_error_before_seconds": music_sync.get("mean_error_before_seconds"),
                "mean_error_after_seconds": music_sync.get("mean_error_after_seconds"),
                "aligned_cut_count": int(music_sync.get("aligned_cut_count", 0) or 0),
            }

    automatic_plan = plan_automatic_transitions(
        montage_plan,
        source.narration_words,
        source.music,
        source.duration,
        profile.fps,
        log,
        cancel_event=cancel_event,
        music_beats=source.music_beats,
        subject_tracking=bool(settings.get("_autodirector_requested") or settings.get("_autodirector_active")),
        subject_model_path=settings.get("subject_model_path"),
    ) if automatic_transitions else {"transitions": [], "clips": []}

    settings["_automatic_transition_summary"] = dict(automatic_plan.get("counts", {}))
    from action_story_director import summarize_action_continuity
    settings["_riluma_action_continuity"] = summarize_action_continuity(
        automatic_plan.get("transitions", [])
    )
    sequence_summary = automatic_plan.get("action_sequence")
    settings["_riluma_action_sequence"] = (
        dict(sequence_summary) if isinstance(sequence_summary, dict) else {
            "status": "not_available", "scene_count": len(montage_plan),
        }
    )
    coverage_summary = automatic_plan.get("cinematic_coverage")
    coverage_summary = (
        dict(coverage_summary) if isinstance(coverage_summary, dict) else {
            "status": "not_available", "scene_count": len(montage_plan),
            "proposals": [], "scene_gaps": [],
        }
    )
    review_callback = settings.pop("_riluma_coverage_review_callback", None)
    review_status = "not_required"
    if callable(review_callback) and coverage_summary.get("proposals"):
        from cinematic_coverage_director import apply_cinematic_coverage_decisions
        log("Cinematic Coverage Director: esperando la revisión de alternativas antes del render…")
        try:
            selected_ids = review_callback({
                "proposals": coverage_summary.get("proposals", []),
                "scene_count": len(montage_plan),
            })
        except Exception as exc:
            selected_ids = []
            log(f"Cinematic Coverage Director: la revisión no se completó; se conservará el montaje original ({type(exc).__name__}).")
        decisions = apply_cinematic_coverage_decisions(
            montage_plan,
            automatic_plan.get("clips", []),
            coverage_summary,
            selected_ids,
            fps=profile.fps,
        )
        montage_plan = decisions["montage_plan"]
        automatic_plan["clips"] = decisions["clip_effects"]
        if decisions["accepted_count"]:
            settings["_riluma_editorial_plan"] = _summarize_editorial_plan(montage_plan)
        accepted_ids = set(decisions["accepted_proposal_ids"])
        rejected_ids = set(decisions["rejected_proposal_ids"])
        for proposal in coverage_summary.get("proposals", []):
            proposal_id = str(proposal.get("proposal_id", ""))
            proposal["decision"] = (
                "accepted" if proposal_id in accepted_ids
                else "rejected" if proposal_id in rejected_ids
                else "dismissed"
            )
        coverage_summary["review_status"] = decisions["decision_status"]
        coverage_summary["accepted_proposal_count"] = decisions["accepted_count"]
        coverage_summary["accepted_scene_count"] = len(set(decisions["accepted_scene_indices"]))
        coverage_summary["rejected_proposal_count"] = len(decisions["rejected_proposal_ids"])
        review_status = decisions["decision_status"]
        if decisions["accepted_count"]:
            log(
                f"Cinematic Coverage Director: {decisions['accepted_count']} alternativa(s) "
                "aprobadas; se conservaron las duraciones y posiciones de los cortes."
            )
        else:
            log("Cinematic Coverage Director: no se aplicaron alternativas; se conserva el montaje original.")
    coverage_summary["review_status"] = review_status
    safe_proposal_fields = {
        "scene_index", "story_role", "current_scale", "proposed_scale",
        "rank_score", "review_required", "automatic_replacement", "explanation", "decision",
    }
    coverage_summary["proposals"] = [
        {
            key: value for key, value in proposal.items()
            if key in safe_proposal_fields
        }
        for proposal in coverage_summary.get("proposals", [])
        if isinstance(proposal, dict)
    ]
    settings["_riluma_cinematic_coverage"] = coverage_summary
    if isinstance(automatic_plan.get("music_rhythm"), dict):
        rhythm = automatic_plan["music_rhythm"]
        settings["_riluma_music_rhythm"] = {
            "status": str(rhythm.get("status", "insufficient_data")),
            "estimated_bpm": rhythm.get("estimated_bpm"),
            "confidence": float(rhythm.get("confidence", 0.0) or 0.0),
            "beat_count": int(rhythm.get("beat_count", 0) or 0),
        }
    return MontagePreparation(
        montage_plan=montage_plan,
        transition_plan=automatic_plan.get("transitions", []),
        clip_effects=automatic_plan.get("clips", []),
    )
