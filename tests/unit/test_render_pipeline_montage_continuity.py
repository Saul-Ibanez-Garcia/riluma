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


def test_prepare_montage_requests_review_and_keeps_original_when_user_dismisses(monkeypatch) -> None:
    source = SourceAnalysis(
        audio=Path("voice.wav"), music=None, closing_video=None,
        duration=5.0, closing_duration=0.0, closing_has_audio=False,
        total_duration=5.0, narration_words=None, music_beats=[], valid_clips=[],
    )
    selected_path = Path("selected.mp4")
    plan = [{"path": selected_path, "start": 0.0, "take": 5.0, "score": 0.8}]
    proposal = {
        "proposal_id": "coverage-0-1",
        "scene_index": 0,
        "candidate_path": "/private/candidate.mp4",
        "review_required": True,
        "_application": {"path": "/private/candidate.mp4"},
    }
    monkeypatch.setattr(
        render_pipeline_montage, "plan_unique_montage",
        lambda *_a, **_k: (plan, 0.0, 5.0, 0.0),
    )
    monkeypatch.setattr(render_pipeline_montage, "align_montage_cuts_to_audio", lambda *_a, **_k: {})
    monkeypatch.setattr(render_pipeline_montage, "plan_automatic_transitions", lambda *_a, **_k: {
        "transitions": [], "clips": [{"composition": {"shot_scale": "wide"}}],
        "counts": {},
        "action_sequence": {"status": "not_available", "scene_count": 1},
        "cinematic_coverage": {
            "status": "measured", "scene_count": 1,
            "coverage_proposal_count": 1, "proposals": [proposal],
            "scene_gaps": [],
        },
    })
    review_calls = []

    def dismiss_review(payload):
        review_calls.append(payload)
        return []

    settings = {
        "auto_transitions": True,
        "_riluma_coverage_review_callback": dismiss_review,
    }
    result = render_pipeline_montage.prepare_montage(
        source, settings, ExportProfile(720, 1280, 30, 19, 18), lambda _message: None,
    )

    assert len(review_calls) == 1
    assert review_calls[0]["proposals"][0]["proposal_id"] == "coverage-0-1"
    assert result.montage_plan[0]["path"] == selected_path
    assert settings["_riluma_cinematic_coverage"]["review_status"] == "dismissed"
    assert settings["_riluma_cinematic_coverage"]["accepted_proposal_count"] == 0
    assert "_riluma_coverage_review_callback" not in settings
    assert "candidate_path" not in settings["_riluma_cinematic_coverage"]["proposals"][0]
    assert "_application" not in settings["_riluma_cinematic_coverage"]["proposals"][0]


def test_prepare_montage_applies_approved_coverage_before_render(monkeypatch, tmp_path: Path) -> None:
    source = SourceAnalysis(
        audio=Path("voice.wav"), music=None, closing_video=None,
        duration=2.0, closing_duration=0.0, closing_has_audio=False,
        total_duration=2.0, narration_words=None, music_beats=[], valid_clips=[],
    )
    selected_path = tmp_path / "selected.mp4"
    alternative_path = tmp_path / "alternative.mp4"
    selected_path.touch()
    alternative_path.touch()
    plan = [{
        "path": selected_path, "start": 0.0, "take": 2.0, "score": 0.8,
        "story_role": "payoff",
    }]
    proposal = {
        "proposal_id": "coverage-0-1",
        "scene_index": 0,
        "story_role": "payoff",
        "current_scale": "wide",
        "proposed_scale": "close",
        "candidate_path": str(alternative_path),
        "candidate_start": 4.0,
        "candidate_take": 2.0,
        "rank_score": 0.9,
        "review_required": True,
        "automatic_replacement": False,
        "_application": {
            "path": str(alternative_path),
            "start": 4.0,
            "take": 2.0,
            "semantic_focus": {"x": 0.4, "y": 0.5},
            "subject_track": {
                "label": "person", "confidence": 0.9, "track_id": "candidate-track",
                "start": (0.3, 0.5), "end": (0.6, 0.5),
                "keyframes": [{"time": 0.0, "x": 0.3, "y": 0.5}],
                "composition": {"shot_scale": "close"},
                "action_story": {"action": "moving_horizontally"},
            },
        },
    }
    clips = [{
        "composition": {"shot_scale": "wide"},
        "coverage_suggestions": [dict(proposal)],
        "focus_keyframes": [],
    }]
    monkeypatch.setattr(
        render_pipeline_montage, "plan_unique_montage",
        lambda *_a, **_k: (plan, 0.0, 2.0, 0.0),
    )
    monkeypatch.setattr(render_pipeline_montage, "align_montage_cuts_to_audio", lambda *_a, **_k: {})
    monkeypatch.setattr(render_pipeline_montage, "plan_automatic_transitions", lambda *_a, **_k: {
        "transitions": [], "clips": clips, "counts": {},
        "action_sequence": {"status": "measured", "scene_count": 1},
        "cinematic_coverage": {
            "status": "measured", "scene_count": 1,
            "coverage_proposal_count": 1, "proposals": [proposal],
            "scene_gaps": [],
        },
    })
    settings = {
        "auto_transitions": True,
        "_riluma_coverage_review_callback": lambda payload: ["coverage-0-1"],
    }

    result = render_pipeline_montage.prepare_montage(
        source, settings, ExportProfile(720, 1280, 30, 19, 18), lambda _message: None,
    )

    assert result.montage_plan[0]["path"] == alternative_path.resolve()
    assert result.montage_plan[0]["start"] == 4.0
    assert result.montage_plan[0]["take"] == 2.0
    assert result.clip_effects[0]["composition"]["shot_scale"] == "close"
    assert result.clip_effects[0]["coverage_decision"] == "accepted"
    assert settings["_riluma_cinematic_coverage"]["accepted_proposal_count"] == 1
    assert "candidate_path" not in settings["_riluma_cinematic_coverage"]["proposals"][0]
