from __future__ import annotations

from cinematic_coverage_director import (
    analyze_cinematic_coverage,
    attach_coverage_proposals,
    build_coverage_candidate_plan,
    select_coverage_candidate_scenes,
)


def _signature(weights=(1.0, 0.0)):
    values = [0.0] * 16
    for offset in (0, 8, 12):
        values[offset] = weights[0]
        values[offset + 1] = weights[1]
    return values


def _track(scale, *, label="person", weights=(1.0, 0.0), confidence=0.9):
    return {
        "label": label,
        "confidence": confidence,
        "appearance_signature": _signature(weights),
        "appearance_confidence": 0.9,
        "composition": {
            "shot_scale": scale,
            "confidence": 0.9,
            "lead_room": "right",
        },
    }


def _scene(role="development", scale="medium", alternatives=None):
    return {
        "story_role": role,
        "semantic_match_threshold": 0.25,
        "semantic_text": "una persona caminando",
        "_repair_alternatives": list(alternatives or []),
    }


def _alternative(scale="close", *, score=0.45, weights=(0.92, 0.08)):
    return {
        "path": "/private/alternative-shot.mp4",
        "start": 3.25,
        "take": 2.0,
        "semantic_match_score": score,
        "semantic_visual_quality": 0.88,
    }


def test_coverage_scene_selector_finds_narrative_scale_gap():
    plan = [_scene("payoff", alternatives=[_alternative()])]
    tracks = [_track("wide")]
    sequence = {"scene_annotations": [{"sequence_subject_id": "sequence-subject-1"}]}

    assert select_coverage_candidate_scenes(plan, tracks, sequence) == [0]


def test_coverage_scene_selector_finds_repeated_scale_for_same_subject():
    plan = [
        _scene("development", alternatives=[_alternative()]),
        _scene("development", alternatives=[_alternative()]),
        _scene("development", alternatives=[_alternative()]),
    ]
    tracks = [_track("medium"), _track("medium"), _track("medium")]
    sequence = {
        "scene_annotations": [
            {"sequence_subject_id": "sequence-subject-1"},
            {"sequence_subject_id": "sequence-subject-1"},
            {"sequence_subject_id": "sequence-subject-1"},
        ],
    }

    assert select_coverage_candidate_scenes(plan, tracks, sequence) == [2]


def test_coverage_candidate_plan_preserves_selected_scene_and_inherits_role():
    alternative = _alternative()
    plan = [_scene("payoff", alternatives=[alternative])]

    candidates = build_coverage_candidate_plan(plan, [0])

    assert len(candidates) == 1
    assert candidates[0]["_coverage_scene_index"] == 0
    assert candidates[0]["story_role"] == "payoff"
    assert candidates[0]["semantic_text"] == "una persona caminando"
    assert plan[0]["_repair_alternatives"] == [alternative]


def test_coverage_analysis_proposes_semantically_and_visually_compatible_scale():
    plan = [_scene("payoff")]
    selected = [_track("medium")]
    candidate = _track("close", weights=(0.92, 0.08))
    alternative = _alternative()
    report = analyze_cinematic_coverage(
        plan, selected, {},
        [{
            "scene_index": 0,
            "entry": alternative,
            "track": candidate,
        }],
    )

    assert report["status"] == "measured"
    assert report["shot_scale_distribution"] == {"medium": 1}
    assert report["narrative_coverage_gap_count"] == 1
    assert report["coverage_proposal_count"] == 1
    proposal = report["proposals"][0]
    assert proposal["current_scale"] == "medium"
    assert proposal["proposed_scale"] == "close"
    assert proposal["review_required"] is True
    assert proposal["automatic_replacement"] is False
    assert proposal["candidate_path"] == "/private/alternative-shot.mp4"
    assert "aporta close" in proposal["explanation"]


def test_coverage_analysis_rejects_unrelated_or_unmeasurable_alternatives():
    plan = [_scene("payoff")]
    selected = [_track("medium")]
    unrelated = _track("close", label="car")
    weak_appearance = _track("close", weights=(0.0, 1.0))
    no_scale = {"label": "person", "confidence": 0.9, "composition": {}}
    records = [
        {"scene_index": 0, "entry": _alternative(), "track": unrelated},
        {"scene_index": 0, "entry": _alternative(), "track": weak_appearance},
        {"scene_index": 0, "entry": _alternative(), "track": no_scale},
    ]

    report = analyze_cinematic_coverage(plan, selected, {}, records)

    assert report["coverage_proposal_count"] == 0
    assert report["narrative_coverage_gap_count"] == 1


def test_coverage_analysis_requires_semantic_threshold_and_scale_change():
    plan = [_scene("payoff")]
    selected = [_track("medium")]
    candidate = _track("close", weights=(0.92, 0.08))

    weak_match = analyze_cinematic_coverage(
        plan, selected, {},
        [{"scene_index": 0, "entry": _alternative(score=0.2), "track": candidate}],
    )
    same_scale = analyze_cinematic_coverage(
        plan, selected, {},
        [{"scene_index": 0, "entry": _alternative(), "track": _track("medium")}],
    )

    assert weak_match["coverage_proposal_count"] == 0
    assert same_scale["coverage_proposal_count"] == 0


def test_coverage_proposals_attach_to_clips_without_modifying_them():
    clips = [{"composition": {"shot_scale": "medium"}}, {"composition": {}}]
    report = {
        "proposals": [{
            "scene_index": 0,
            "proposed_scale": "close",
            "review_required": True,
            "automatic_replacement": False,
        }],
    }

    attach_coverage_proposals(clips, report)

    assert len(clips[0]["coverage_suggestions"]) == 1
    assert clips[0]["composition"]["shot_scale"] == "medium"
    assert clips[1]["coverage_suggestions"] == []


def test_coverage_analysis_reports_scale_transition_diversity_without_tracks():
    plan = [_scene(), _scene(), _scene(), _scene()]
    tracks = [_track("wide"), _track("medium"), _track("close"), _track("detail")]

    report = analyze_cinematic_coverage(plan, tracks, {})

    assert report["status"] == "measured"
    assert report["distinct_scale_count"] == 4
    assert report["scale_diversity_ratio"] == 1.0
    assert report["scale_transition_counts"] == {"tighter": 3}
    assert report["coverage_proposal_count"] == 0


def test_coverage_report_declares_unavailable_when_scales_are_not_measured():
    report = analyze_cinematic_coverage([_scene()], [None], {})

    assert report["status"] == "not_available"
    assert report["measured_scene_count"] == 0
    assert report["shot_scale_distribution"] == {}
