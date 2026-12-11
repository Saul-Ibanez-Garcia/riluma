from __future__ import annotations

from pathlib import Path

from cinematic_coverage_director import apply_cinematic_coverage_decisions


def _proposal(scene_index: int, path: Path, start: float, *, rank: float = 0.8):
    return {
        "proposal_id": f"coverage-{scene_index}-1",
        "scene_index": scene_index,
        "rank_score": rank,
        "_application": {
            "path": str(path),
            "start": start,
            "take": 2.0,
            "semantic_focus": {"x": 0.42, "y": 0.5, "source": "clip_region"},
            "subject_track": {
                "label": "person",
                "confidence": 0.95,
                "track_id": "candidate-track",
                "start": (0.3, 0.5),
                "end": (0.65, 0.5),
                "keyframes": [
                    {"time": 0.0, "x": 0.2, "y": 0.5},
                    {"time": 2.0, "x": 0.6, "y": 0.5},
                ],
                "composition": {"shot_scale": "close", "lead_room": "right"},
                "action_story": {"action": "moving_horizontally", "direction": "right"},
            },
        },
    }


def test_approval_replaces_only_selected_clip_and_preserves_timing(tmp_path: Path):
    selected = tmp_path / "selected.mp4"
    following = tmp_path / "following.mp4"
    alternative = tmp_path / "alternative.mp4"
    for path in (selected, following, alternative):
        path.touch()
    plan = [
        {"path": selected, "start": 0.5, "take": 2.0, "semantic_text": "remate"},
        {"path": following, "start": 0.0, "take": 3.0},
    ]
    effects = [
        {
            "composition": {"shot_scale": "wide"},
            "focus_keyframes": [{"time": 0.0, "x": 0.5, "y": 0.5}],
            "coverage_suggestions": [{"proposal_id": "coverage-0-1"}],
            "color_grade": {"brightness": 0.1},
        },
        {"composition": {"shot_scale": "medium"}},
    ]

    result = apply_cinematic_coverage_decisions(
        plan, effects, {"proposals": [_proposal(0, alternative, 3.25)]},
        ["coverage-0-1"], fps=30,
    )

    assert result["accepted_count"] == 1
    assert result["accepted_scene_indices"] == [0]
    assert result["montage_plan"][0]["path"] == alternative.resolve()
    assert result["montage_plan"][0]["start"] == 3.25
    assert result["montage_plan"][0]["take"] == 2.0
    assert result["montage_plan"][0]["coverage_decision"] == "accepted"
    assert result["clip_effects"][0]["composition"]["shot_scale"] == "close"
    assert result["clip_effects"][0]["focus_x"] == 0.3
    assert result["clip_effects"][0]["focus_x_end"] == 0.65
    assert result["clip_effects"][0]["focus_keyframes"][1]["x"] == 0.6
    assert "color_grade" not in result["clip_effects"][0]
    assert result["clip_effects"][1] == effects[1]
    assert plan[0]["path"] == selected
    assert effects[0]["composition"]["shot_scale"] == "wide"


def test_dismissing_review_keeps_every_selected_source_and_effect(tmp_path: Path):
    selected = tmp_path / "selected.mp4"
    alternative = tmp_path / "alternative.mp4"
    selected.touch()
    alternative.touch()
    plan = [{"path": selected, "start": 0.5, "take": 2.0}]
    effects = [{"composition": {"shot_scale": "wide"}}]

    result = apply_cinematic_coverage_decisions(
        plan, effects, {"proposals": [_proposal(0, alternative, 3.25)]}, [],
    )

    assert result["decision_status"] == "dismissed"
    assert result["accepted_count"] == 0
    assert result["montage_plan"][0]["path"] == selected
    assert result["clip_effects"] == effects


def test_approval_rejects_missing_sources_and_duration_changes(tmp_path: Path):
    selected = tmp_path / "selected.mp4"
    selected.touch()
    missing = tmp_path / "missing.mp4"
    other = tmp_path / "other.mp4"
    other.touch()
    duration_change = _proposal(0, selected, 3.25)
    duration_change["_application"]["take"] = 2.5
    missing_proposal = _proposal(1, missing, 4.0)
    plan = [
        {"path": selected, "start": 0.0, "take": 2.0},
        {"path": other, "start": 0.0, "take": 2.0},
    ]
    effects = [{}, {}]

    result = apply_cinematic_coverage_decisions(
        plan, effects,
        {"proposals": [duration_change, missing_proposal]},
        ["coverage-0-1", "coverage-1-1"],
    )

    assert result["accepted_count"] == 0
    assert set(result["rejected_proposal_ids"]) == {"coverage-0-1", "coverage-1-1"}
    assert result["montage_plan"] == plan


def test_multiple_approved_alternatives_cannot_overlap_same_source(tmp_path: Path):
    first = tmp_path / "first.mp4"
    second = tmp_path / "second.mp4"
    shared = tmp_path / "shared-alternative.mp4"
    for path in (first, second, shared):
        path.touch()
    plan = [
        {"path": first, "start": 0.0, "take": 2.0},
        {"path": second, "start": 0.0, "take": 2.0},
    ]
    effects = [{}, {}]
    proposals = [
        _proposal(0, shared, 3.0, rank=0.9),
        _proposal(1, shared, 3.1, rank=0.8),
    ]

    result = apply_cinematic_coverage_decisions(
        plan, effects, {"proposals": proposals},
        ["coverage-0-1", "coverage-1-1"],
    )

    assert result["accepted_proposal_ids"] == ["coverage-0-1"]
    assert result["rejected_proposal_ids"] == ["coverage-1-1"]
    assert result["montage_plan"][0]["path"] == shared.resolve()
    assert result["montage_plan"][1]["path"] == second


def test_review_helper_rejects_unknown_proposal_ids(tmp_path: Path):
    source = tmp_path / "selected.mp4"
    source.touch()
    plan = [{"path": source, "start": 0.0, "take": 2.0}]
    result = apply_cinematic_coverage_decisions(
        plan, [{}], {"proposals": []}, ["unknown-id"],
    )

    assert result["accepted_count"] == 0
    assert result["montage_plan"] == plan
