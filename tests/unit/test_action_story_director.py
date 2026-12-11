from __future__ import annotations

from action_story_director import build_action_story_profile, compare_action_continuity


def _keyframes(xs, *, label_area=0.10, ys=None, confidences=None):
    ys = ys or [0.5] * len(xs)
    confidences = confidences or [0.9] * len(xs)
    return [
        {
            "time": float(index), "x": 0.5, "y": 0.5,
            "subject_center": [x, ys[index]],
            "subject_box": [x - 0.1, ys[index] - 0.2, x + 0.1, ys[index] + 0.2],
            "area": label_area, "confidence": confidences[index],
        }
        for index, x in enumerate(xs)
    ]


def test_action_profile_detects_rightward_motion_and_matches_narration():
    result = build_action_story_profile(
        _keyframes([0.2, 0.35, 0.52, 0.7]), label="person",
        narration_text="La persona camina hacia la derecha",
    )
    assert result["action"] == "moving_horizontally"
    assert result["direction"] == "right"
    assert result["narration_intent"] == "move"
    assert result["alignment"] == "supported"
    assert result["confidence"] > 0.5


def test_action_profile_detects_approach_from_bbox_growth():
    frames = _keyframes([0.48, 0.49, 0.50, 0.51], label_area=0.08)
    for index, frame in enumerate(frames):
        frame["area"] = [0.08, 0.09, 0.12, 0.15][index]
    result = build_action_story_profile(frames, label="person", narration_text="Se acerca a la cámara")
    assert result["action"] == "approaching"
    assert result["alignment"] == "supported"


def test_action_profile_does_not_claim_unmeasurable_hand_action():
    result = build_action_story_profile(
        _keyframes([0.5, 0.5, 0.5]), label="person", narration_text="La persona abre la puerta",
    )
    assert result["narration_intent"] == "manipulate"
    assert result["alignment"] == "not_measurable"
    assert result["evidence"] == "tracked_bbox_trajectory"


def test_action_continuity_compares_direction_and_subject_category():
    left = {"direction": "right", "confidence": 0.9, "subject_category": "person"}
    right = {"direction": "right", "confidence": 0.8, "subject_category": "person"}
    assert compare_action_continuity(left, right)["status"] == "matching_direction"
    reverse = {"direction": "left", "confidence": 0.8, "subject_category": "person"}
    assert compare_action_continuity(left, reverse)["status"] == "direction_change"


def test_action_continuity_declines_low_confidence_evidence():
    left = {"direction": "right", "confidence": 0.1, "subject_category": "person"}
    right = {"direction": "right", "confidence": 0.9, "subject_category": "person"}
    assert compare_action_continuity(left, right)["status"] == "not_measurable"


def test_action_continuity_summary_reports_measured_coverage_without_false_penalty():
    from action_story_director import summarize_action_continuity

    summary = summarize_action_continuity([
        {"action_continuity": "matching_direction", "action_continuity_score": 0.82},
        {"action_continuity": "direction_change", "action_continuity_score": 0.22},
        {"action_continuity": "not_measurable", "action_continuity_score": None},
    ])
    assert summary["status"] == "measured"
    assert summary["transition_count"] == 3
    assert summary["measured_boundary_count"] == 2
    assert summary["matching_direction_count"] == 1
    assert summary["direction_change_count"] == 1
    assert summary["not_measurable_count"] == 1
    assert summary["measurement_coverage_ratio"] == 0.667
    assert summary["matching_direction_ratio"] == 0.5
    assert summary["mean_continuity_score"] == 0.52


def test_action_continuity_summary_does_not_invent_measurements():
    from action_story_director import summarize_action_continuity

    summary = summarize_action_continuity([
        {"action_continuity": "not_measurable", "action_continuity_score": None},
    ])
    assert summary["status"] == "not_available"
    assert summary["measured_boundary_count"] == 0
    assert summary["matching_direction_ratio"] is None
    assert summary["mean_continuity_score"] is None


def _action_profile(action: str, direction: str, *, confidence: float = 0.9,
                    alignment: str = "supported", category: str = "person") -> dict:
    return {
        "action": action,
        "direction": direction,
        "confidence": confidence,
        "alignment": alignment,
        "subject_category": category,
    }


def test_action_story_progression_recognizes_continuous_movement() -> None:
    from action_story_director import compare_action_story_progression

    result = compare_action_story_progression(
        _action_profile("moving_horizontally", "right"),
        _action_profile("moving_horizontally", "right"),
    )

    assert result["status"] == "action_continues"
    assert result["visual_continuation"] == "carry_motion_direction"
    assert result["score"] == 0.86
    assert result["review_recommended"] is False


def test_action_story_progression_recognizes_action_resolution_and_beginning() -> None:
    from action_story_director import compare_action_story_progression

    resolved = compare_action_story_progression(
        _action_profile("approaching", "toward_camera"),
        _action_profile("stationary", "center"),
    )
    begun = compare_action_story_progression(
        _action_profile("stationary", "center"),
        _action_profile("moving_horizontally", "right"),
    )

    assert resolved["status"] == "action_resolves"
    assert resolved["visual_continuation"] == "hold_on_action_resolution"
    assert begun["status"] == "action_begins"
    assert begun["visual_continuation"] == "lead_into_action"


def test_action_story_progression_marks_direction_reversal_for_review() -> None:
    from action_story_director import compare_action_story_progression

    result = compare_action_story_progression(
        _action_profile("moving_horizontally", "right"),
        _action_profile("moving_horizontally", "left"),
    )

    assert result["status"] == "direction_reversal"
    assert result["visual_continuation"] == "clean_cut_for_direction_change"
    assert result["review_recommended"] is True


def test_action_story_progression_flags_conflict_between_tracking_and_narration() -> None:
    from action_story_director import compare_action_story_progression

    result = compare_action_story_progression(
        _action_profile("stationary", "center", alignment="not_supported"),
        _action_profile("stationary", "center"),
    )

    assert result["status"] == "narration_conflict"
    assert result["visual_continuation"] == "review_narration_action_alignment"
    assert result["review_recommended"] is True


def test_action_story_progression_does_not_confuse_subject_change_with_bad_continuity() -> None:
    from action_story_director import compare_action_story_progression

    result = compare_action_story_progression(
        _action_profile("moving_horizontally", "right", category="person"),
        _action_profile("moving_horizontally", "right", category="car"),
    )

    assert result["status"] == "subject_change"
    assert result["visual_continuation"] == "establish_new_subject"
    assert result["review_recommended"] is False


def test_action_story_progression_refuses_low_confidence_tracks() -> None:
    from action_story_director import compare_action_story_progression

    result = compare_action_story_progression(
        _action_profile("moving_horizontally", "right", confidence=0.4),
        _action_profile("moving_horizontally", "right", confidence=0.9),
    )

    assert result["status"] == "not_measurable"
    assert result["score"] is None
    assert result["visual_continuation"] == "neutral_transition"



def test_action_summary_counts_subject_changes_without_inventing_a_continuity_score() -> None:
    from action_story_director import summarize_action_continuity

    summary = summarize_action_continuity([{
        "action_continuity": "not_measurable",
        "action_continuity_score": None,
        "action_progression": "subject_change",
        "action_progression_score": None,
        "visual_continuation": "establish_new_subject",
    }])

    assert summary["status"] == "measured"
    assert summary["measured_boundary_count"] == 1
    assert summary["action_progression_count"] == 1
    assert summary["mean_action_progression_score"] is None
    assert summary["action_progression_counts"]["subject_change"] == 1
    assert summary["mean_continuity_score"] is None


def test_action_story_progression_does_not_infer_missing_action_labels() -> None:
    from action_story_director import compare_action_story_progression

    result = compare_action_story_progression(
        {"direction": "right", "confidence": 0.9, "subject_category": "person"},
        {"direction": "right", "confidence": 0.9, "subject_category": "person"},
    )

    assert result["status"] == "not_measurable"
    assert result["score"] is None


def _sequence_signature(weights: tuple[float, float] = (1.0, 0.0)) -> list[float]:
    values = [0.0] * 16
    for offset in (0, 8, 12):
        values[offset] = weights[0]
        values[offset + 1] = weights[1]
    return values


def _sequence_track(
    signature: list[float] | None,
    *,
    label: str = "person",
    action: str = "moving_horizontally",
    direction: str = "right",
    shot_scale: str = "medium",
    lead_room: str = "right",
) -> dict:
    return {
        "label": label,
        "confidence": 0.9,
        "appearance_signature": signature or [],
        "appearance_confidence": 0.9 if signature else 0.0,
        "action_story": {
            "action": action,
            "direction": direction,
            "confidence": 0.9,
            "alignment": "supported",
            "subject_category": label,
        },
        "composition": {
            "shot_scale": shot_scale,
            "lead_room": lead_room,
        },
    }


def test_sequence_analysis_links_returning_subject_across_intercut_scenes() -> None:
    from action_story_director import analyze_action_story_sequence

    actor_first = _sequence_track(_sequence_signature((1.0, 0.0)), shot_scale="wide")
    cutaway = _sequence_track(
        _sequence_signature((0.0, 1.0)), label="car",
        action="stationary", direction="center", shot_scale="detail",
    )
    actor_return = _sequence_track(
        _sequence_signature((0.92, 0.08)), shot_scale="medium",
    )
    actor_close = _sequence_track(
        _sequence_signature((0.90, 0.10)), shot_scale="close",
    )
    actor_final = _sequence_track(
        _sequence_signature((0.91, 0.09)), shot_scale="close",
    )
    actor_last = _sequence_track(
        _sequence_signature((0.89, 0.11)), shot_scale="close",
    )

    result = analyze_action_story_sequence(
        [actor_first, cutaway, actor_return, actor_close, actor_final, actor_last],
        [{"story_role": "development"}] * 6,
    )
    annotations = result["scene_annotations"]

    assert result["status"] == "measured"
    assert annotations[0]["sequence_subject_id"] == annotations[2]["sequence_subject_id"]
    assert annotations[2]["subject_match_status"] == "matched"
    assert annotations[2]["perspective_transition"] == "progressive_tightening"
    assert annotations[2]["sequence_action_progression"] == "action_continues"
    assert annotations[5]["perspective_guidance"] == "vary_subject_scale_if_coverage_allows"
    assert result["recurring_subject_candidate_count"] == 1
    assert result["subject_reappearance_count"] == 1
    assert result["same_appearance_candidate_boundary_count"] == 3
    assert result["different_appearance_candidate_boundary_count"] == 2
    assert result["perspective_change_count"] == 2
    assert result["repeated_scale_warning_count"] == 1
    assert result["sequence_action_progression_counts"]["action_continues"] >= 1


def test_sequence_analysis_does_not_force_ambiguous_appearance_matches() -> None:
    from action_story_director import analyze_action_story_sequence

    first = _sequence_track(_sequence_signature((0.95, 0.05)))
    second = _sequence_track(_sequence_signature((0.80, 0.20)))
    ambiguous = _sequence_track(_sequence_signature((0.875, 0.125)))

    result = analyze_action_story_sequence(
        [first, second, ambiguous],
        [{}, {}, {}],
        appearance_threshold=0.90,
        ambiguity_margin=0.20,
    )

    assert result["scene_annotations"][2]["subject_match_status"] == "ambiguous"
    assert result["scene_annotations"][2]["sequence_subject_id"] is None
    assert result["different_appearance_candidate_boundary_count"] == 1
    assert result["unmeasurable_subject_boundary_count"] == 1


def test_sequence_analysis_requires_visual_signature_before_linking_subjects() -> None:
    from action_story_director import analyze_action_story_sequence

    result = analyze_action_story_sequence(
        [
            _sequence_track(None),
            _sequence_track(None),
        ],
        [{}, {}],
    )

    assert result["status"] == "not_available"
    assert result["sequence_subject_candidate_count"] == 0
    assert result["same_appearance_candidate_boundary_count"] == 0
    assert result["unmeasurable_subject_boundary_count"] == 1


def test_sequence_analysis_reports_lead_room_conflicts_without_reordering() -> None:
    from action_story_director import analyze_action_story_sequence

    result = analyze_action_story_sequence(
        [
            _sequence_track(_sequence_signature(), lead_room="left"),
            _sequence_track(_sequence_signature((0.93, 0.07)), lead_room="left"),
        ],
        [{}, {}],
    )

    assert result["lead_room_conflict_count"] == 2
    assert result["scene_annotations"][0]["perspective_guidance"] == "review_lead_room_alignment"
    assert result["scene_annotations"][0]["review_recommended"] is True
    assert result["scene_annotations"][1]["review_recommended"] is True
    assert result["sequence_review_recommended_count"] >= 1


def test_sequence_summary_does_not_expose_signatures_paths_or_narration() -> None:
    from action_story_director import analyze_action_story_sequence

    result = analyze_action_story_sequence(
        [
            _sequence_track(_sequence_signature()),
            _sequence_track(_sequence_signature((0.92, 0.08))),
        ],
        [
            {"path": "/private/source-one.mp4", "semantic_text": "private narration"},
            {"path": "/private/source-two.mp4", "semantic_text": "private narration"},
        ],
    )

    serialized = str({
        key: value for key, value in result.items()
        if key not in {"scene_annotations", "boundaries"}
    })
    assert "/private" not in serialized
    assert "private narration" not in serialized
    assert "appearance_signature" not in result
    assert all("appearance_signature" not in item for item in result["scene_annotations"])


def test_sequence_analysis_keeps_medium_similarity_as_unmeasurable() -> None:
    from action_story_director import analyze_action_story_sequence

    result = analyze_action_story_sequence(
        [
            _sequence_track(_sequence_signature((1.0, 0.0))),
            _sequence_track(_sequence_signature((0.7, 0.3))),
        ],
        [{}, {}],
    )

    assert result["scene_annotations"][1]["subject_match_status"] == "ambiguous"
    assert result["scene_annotations"][1]["sequence_subject_id"] is None
    assert result["same_appearance_candidate_boundary_count"] == 0
    assert result["different_appearance_candidate_boundary_count"] == 0
    assert result["unmeasurable_subject_boundary_count"] == 1
