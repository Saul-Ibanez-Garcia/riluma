from __future__ import annotations

from pathlib import Path

import render_pipeline_montage
from render_pipeline_models import ExportProfile, SourceAnalysis
from render_pipeline_montage import _summarize_editorial_plan


def test_prepare_montage_persists_sanitized_action_continuity_summary(monkeypatch) -> None:
    source = SourceAnalysis(
        audio=Path("voice.wav"), music=None, closing_video=None,
        duration=5.0, closing_duration=0.0, closing_has_audio=False,
        total_duration=5.0, narration_words=None, music_beats=[], valid_clips=[],
    )
    plan = [{"path": Path("clip.mp4"), "take": 5.0, "score": 0.8}]
    transitions = [
        {
            "action_continuity": "matching_direction", "action_continuity_score": 0.82,
            "action_progression": "action_continues", "action_progression_score": 0.86,
            "visual_continuation": "carry_motion_direction",
        },
        {
            "action_continuity": "direction_change", "action_continuity_score": 0.22,
            "action_progression": "direction_reversal", "action_progression_score": 0.28,
            "visual_continuation": "clean_cut_for_direction_change",
            "action_review_recommended": True,
            "private_path": "/private/source.mp4",
        },
        {"action_continuity": "not_measurable", "action_continuity_score": None},
    ]
    monkeypatch.setattr(render_pipeline_montage, "plan_unique_montage", lambda *_a, **_k: (plan, 0.0, 5.0, 0.0))
    monkeypatch.setattr(render_pipeline_montage, "align_montage_cuts_to_audio", lambda *_a, **_k: {})
    monkeypatch.setattr(render_pipeline_montage, "plan_automatic_transitions", lambda *_a, **_k: {
        "transitions": transitions, "clips": [], "counts": {"fade": 2},
        "action_sequence": {
            "status": "measured", "scene_count": 1,
            "sequence_subject_count": 1, "recurring_subject_count": 0,
            "shot_scale_distribution": {"medium": 1},
            "scene_annotations": [{"sequence_subject_id": "sequence-subject-1"}],
        },
        "cinematic_coverage": {
            "status": "measured", "scene_count": 1,
            "coverage_proposal_count": 1,
            "shot_scale_distribution": {"close": 1},
            "proposals": [{"scene_index": 0, "proposed_scale": "close"}],
            "scene_gaps": [],
        },
    })
    settings = {"auto_transitions": True}
    result = render_pipeline_montage.prepare_montage(
        source, settings, ExportProfile(720, 1280, 30, 19, 18), lambda _message: None,
    )
    summary = settings["_riluma_action_continuity"]
    assert len(result.transition_plan) == 3
    assert summary["status"] == "measured"
    assert summary["measured_boundary_count"] == 2
    assert summary["direction_change_count"] == 1
    assert settings["_riluma_action_sequence"]["status"] == "measured"
    assert settings["_riluma_action_sequence"]["sequence_subject_count"] == 1
    assert settings["_riluma_cinematic_coverage"]["status"] == "measured"
    assert settings["_riluma_cinematic_coverage"]["coverage_proposal_count"] == 1
    assert summary["action_progression_count"] == 2
    assert summary["action_progression_counts"]["action_continues"] == 1
    assert summary["visual_continuation_guidance_counts"]["carry_motion_direction"] == 1
    assert summary["review_recommended_count"] == 1
    assert "/private/source.mp4" not in str(summary)



def test_editorial_plan_summary_counts_semantic_matches_below_threshold() -> None:
    summary = _summarize_editorial_plan([
        {
            "path": Path("weak.mp4"), "take": 2.0,
            "semantic_match_score": 0.18, "semantic_match_margin": 0.0,
            "semantic_match_sufficient": False,
            "semantic_match_threshold": 0.25,
            "semantic_best_available_score": 0.18,
        },
        {
            "path": Path("strong.mp4"), "take": 2.0,
            "semantic_match_score": 0.42, "semantic_match_margin": 0.2,
            "semantic_match_sufficient": True,
            "semantic_match_threshold": 0.25,
            "semantic_best_available_score": 0.42,
        },
    ])

    assert summary["insufficient_semantic_match_count"] == 1
    assert summary["semantic_match_threshold"] == 0.25
    assert summary["mean_best_available_semantic_match"] == 0.30



def test_editorial_summary_counts_narrative_role_tie_breaks() -> None:
    summary = _summarize_editorial_plan([
        {
            "path": Path("opening.mp4"), "take": 2.0,
            "semantic_match_score": 0.40, "semantic_match_margin": 0.004,
            "semantic_match_sufficient": True,
            "semantic_selection_mode": "hook_role_tiebreak",
            "story_role": "hook",
            "story_role_confidence": 0.8,
            "story_role_evidence": "linguistic_cue",
        },
        {
            "path": Path("development.mp4"), "take": 2.0,
            "semantic_match_score": 0.52, "semantic_match_margin": 0.12,
            "semantic_match_sufficient": True,
            "semantic_selection_mode": "semantic_priority",
            "story_role": "development",
            "story_role_confidence": 0.7,
            "story_role_evidence": "linguistic_cue",
        },
    ])

    assert summary["narrative_role_tiebreak_scene_count"] == 1
    assert summary["narrative_arc"]["role_counts"]["hook"] == 1
    assert summary["narrative_arc"]["linguistic_cue_scene_count"] == 2
