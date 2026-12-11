from __future__ import annotations

from pathlib import Path

import pytest

import montage_planner as planner


def test_normalize_trim_range_accepts_mapping_and_clamps_to_source() -> None:
    assert planner._normalize_trim_range({"start": 2, "end": 12}, 10) == (2.0, 10.0)


def test_normalize_trim_range_falls_back_when_interval_is_too_short() -> None:
    assert planner._normalize_trim_range((3, 3.1), 10) == (0.0, 10.0)


def test_normalize_trim_range_falls_back_on_invalid_numbers() -> None:
    assert planner._normalize_trim_range({"start": "bad", "end": 5}, 10) == (0.0, 10.0)


def test_select_sources_for_duration_keeps_transition_when_footage_covers_target() -> None:
    logs: list[str] = []
    ranked = [{"duration": 3.0}, {"duration": 3.0}, {"duration": 8.0}]

    chosen, transition, raw_target = planner._select_sources_for_duration(
        ranked, target_duration=5.0, requested_transition=True,
        shot_duration=4.0, log=logs.append,
    )

    assert chosen == ranked[:2]
    assert transition == 0.25
    assert raw_target == 5.25
    assert not logs


def test_select_sources_for_duration_drops_transitions_before_reusing_sources() -> None:
    logs: list[str] = []
    ranked = [{"duration": 2.0}, {"duration": 2.0}]

    chosen, transition, raw_target = planner._select_sources_for_duration(
        ranked, target_duration=5.0, requested_transition=True,
        shot_duration=4.0, log=logs.append,
    )

    assert chosen == ranked
    assert transition == 0.0
    assert raw_target == 4.0
    assert any("cortes limpios" in message for message in logs)
    assert any("No se repetirá ningún video" in message for message in logs)


def test_select_sources_for_duration_uses_only_needed_sources() -> None:
    ranked = [{"duration": 5.0}, {"duration": 7.0}]
    chosen, transition, raw_target = planner._select_sources_for_duration(
        ranked, target_duration=4.0, requested_transition=False,
        shot_duration=4.0, log=lambda _message: None,
    )
    assert chosen == ranked[:1]
    assert transition == 0.0
    assert raw_target == 4.0


def test_plan_unique_montage_preserves_manual_order_and_never_repeats_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = tmp_path / "first.mp4"
    second = tmp_path / "second.mp4"
    first.touch()
    second.touch()
    logs: list[str] = []

    monkeypatch.setattr(planner, "probe_video_profile", lambda _path: {
        "width": 1080, "height": 1920, "fps": 30.0, "bit_rate": 1_000_000,
    })
    monkeypatch.setattr(planner, "_clip_quality_score", lambda *_args, **_kwargs: 1.0)
    monkeypatch.setattr(planner, "_choose_segment_start", lambda _path, _duration, _take, _log, source_offset=0.0: source_offset)

    plan, transition, raw_total, shortfall = planner.plan_unique_montage(
        [(first, 3.0), (second, 3.0), (first, 3.0)],
        target_duration=5.0,
        requested_transition=True,
        framing="Rellenar y recortar",
        log=logs.append,
        manual_order=True,
    )

    assert [item["path"] for item in plan] == [first.resolve(), second.resolve()]
    assert len({item["path"] for item in plan}) == len(plan)
    assert transition == 0.25
    assert raw_total >= 5.0
    assert shortfall == pytest.approx(0.0)
    assert any("fuente duplicada descartada" in message for message in logs)


def test_plan_unique_montage_rejects_non_positive_duration() -> None:
    with pytest.raises(ValueError, match="mayor que cero"):
        planner.plan_unique_montage(
            [], 0, False, "Rellenar y recortar", lambda _message: None,
        )


def test_semantic_scene_plan_can_reuse_distinct_moments_from_one_long_source(tmp_path: Path) -> None:
    source = tmp_path / "long_source.mp4"
    candidates = [{
        "path": source,
        "duration": 12.0,
        "source_duration": 12.0,
        "source_offset": 0.0,
        "trim_end": 12.0,
        "score": 0.9,
        "profile": {"width": 1080, "height": 1920, "fps": 30.0, "bit_rate": 2_000_000},
        "scene_candidates": [
            {"offset": 1.9, "scores": [0.95, 0.10, 0.10]},
            {"offset": 5.92, "scores": [0.10, 0.95, 0.10]},
            {"offset": 10.0, "scores": [0.10, 0.10, 0.95]},
        ],
    }]
    segments = [
        {"start": 0.0, "end": 4.0, "text": "inicio"},
        {"start": 4.0, "end": 8.0, "text": "desarrollo"},
        {"start": 8.0, "end": 12.0, "text": "final"},
    ]
    logs: list[str] = []

    result = planner._semantic_scene_plan(
        candidates, segments, target_duration=12.0, requested_transition=True,
        fps=30, log=logs.append,
    )

    assert result is not None
    plan, transition_reserve, raw_total, shortfall = result
    assert len(plan) == 3
    assert {item["path"] for item in plan} == {source}
    assert transition_reserve == pytest.approx(0.25)
    assert raw_total >= 12.0
    assert shortfall <= 0.08
    intervals = [(item["start"], item["start"] + item["take"]) for item in plan]
    assert intervals[0][0] < intervals[1][0] < intervals[2][0]
    assert all(
        intervals[index][1] - intervals[index + 1][0] <= 0.30
        for index in range(2)
    )
    assert plan[0]["semantic_assigned_segment"] == 0
    assert plan[1]["semantic_assigned_segment"] == 1
    assert plan[2]["semantic_assigned_segment"] == 2
    assert any("varios fragmentos" in message for message in logs)



def test_semantic_scene_plan_propagates_clip_selected_vertical_focus(tmp_path: Path) -> None:
    source = tmp_path / "portrait_focus.mp4"
    candidates = [{
        "path": source,
        "duration": 6.0,
        "source_duration": 6.0,
        "source_offset": 0.0,
        "trim_end": 6.0,
        "score": 0.9,
        "profile": {"width": 1920, "height": 1080, "fps": 30.0, "bit_rate": 2_000_000},
        "scene_candidates": [{
            "offset": 2.0, "scores": [0.95], "visual_quality": 0.9,
            "focuses": [[1.0, 0.5]],
        }],
    }]
    result = planner._semantic_scene_plan(
        candidates, [{"start": 0.0, "end": 4.0, "text": "detalle del producto"}],
        target_duration=4.0, requested_transition=False, fps=30,
        log=lambda _message: None,
    )

    assert result is not None
    plan = result[0]
    assert plan[0]["semantic_focus"] == {"x": 1.0, "y": 0.5, "source": "clip_region"}

def test_semantic_scene_plan_marks_best_weak_match_as_reviewable_draft(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "weak_match.mp4"
    candidates = [{
        "path": source, "duration": 6.0, "source_duration": 6.0,
        "source_offset": 0.0, "trim_end": 6.0, "score": 1.0, "profile": {},
        "scene_candidates": [{
            "offset": 2.0, "scores": [0.18], "visual_quality": 1.0,
        }],
    }]
    logs: list[str] = []

    result = planner._semantic_scene_plan(
        candidates, [{"start": 0.0, "end": 4.0, "text": "un tema distinto"}],
        target_duration=4.0, requested_transition=False, fps=30, log=logs.append,
    )

    assert result is not None
    plan = result[0]
    assert len(plan) == 1
    assert plan[0]["semantic_match_score"] == pytest.approx(0.18)
    assert plan[0]["semantic_match_status"] == "no_sufficient_candidate"
    assert plan[0]["semantic_match_sufficient"] is False
    assert plan[0]["semantic_review_recommended"] is True
    assert plan[0]["semantic_best_available_score"] == pytest.approx(0.18)
    assert "_repair_alternatives" not in plan[0]
    assert any("ninguna toma supera el umbral" in message for message in logs)


def test_semantic_scene_plan_prefers_sufficient_match_over_visually_better_weak_match(tmp_path: Path) -> None:
    weak = tmp_path / "weak_visual_but_weak_match.mp4"
    sufficient = tmp_path / "sufficient_match.mp4"
    common = {
        "duration": 6.0, "source_duration": 6.0, "source_offset": 0.0,
        "trim_end": 6.0, "score": 0.9, "profile": {},
    }
    candidates = [
        {**common, "path": weak, "scene_candidates": [{
            "offset": 2.0, "scores": [0.21], "visual_quality": 1.0,
        }]},
        {**common, "path": sufficient, "scene_candidates": [{
            "offset": 2.0, "scores": [0.32], "visual_quality": 0.10,
        }]},
    ]

    result = planner._semantic_scene_plan(
        candidates, [{"start": 0.0, "end": 4.0, "text": "producto en uso"}],
        target_duration=4.0, requested_transition=False, fps=30,
        log=lambda _message: None,
    )

    assert result is not None
    selected = result[0][0]
    assert selected["path"] == sufficient
    assert selected["semantic_match_sufficient"] is True
    assert selected["semantic_match_status"] == "matched"
    assert selected["semantic_match_score"] >= 0.25


def test_semantic_scene_plan_uses_configured_similarity_threshold(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RILUMA_CLIP_MIN_SIMILARITY", "0.40")
    source = tmp_path / "borderline_match.mp4"
    candidates = [{
        "path": source, "duration": 6.0, "source_duration": 6.0,
        "source_offset": 0.0, "trim_end": 6.0, "score": 0.9, "profile": {},
        "scene_candidates": [{
            "offset": 2.0, "scores": [0.35], "visual_quality": 0.9,
        }],
    }]
    result = planner._semantic_scene_plan(
        candidates, [{"start": 0.0, "end": 4.0, "text": "narración"}],
        target_duration=4.0, requested_transition=False, fps=30,
        log=lambda _message: None,
    )

    assert result is not None
    assert result[0][0]["semantic_match_sufficient"] is False
    assert result[0][0]["semantic_match_threshold"] == pytest.approx(0.40)


def test_semantic_scene_plan_falls_back_when_only_repeated_same_moment_is_available(tmp_path: Path) -> None:
    source = tmp_path / "short_source.mp4"
    candidates = [{
        "path": source,
        "duration": 3.0,
        "source_duration": 3.0,
        "source_offset": 0.0,
        "trim_end": 3.0,
        "score": 0.8,
        "profile": {},
        "scene_candidates": [{"offset": 1.5, "scores": [0.9, 0.9]}],
    }]
    segments = [
        {"start": 0.0, "end": 2.0, "text": "uno"},
        {"start": 2.0, "end": 4.0, "text": "dos"},
    ]
    logs: list[str] = []

    result = planner._semantic_scene_plan(
        candidates, segments, target_duration=4.0, requested_transition=False,
        fps=30, log=logs.append,
    )

    assert result is None
    assert any("plan de respaldo" in message for message in logs)


def test_plan_unique_montage_uses_semantic_scene_plan_for_repeated_source_takes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "long_source.mp4"
    source.touch()
    logs: list[str] = []
    monkeypatch.setattr(planner, "probe_video_profile", lambda _path: {
        "width": 1080, "height": 1920, "fps": 30.0, "bit_rate": 2_000_000,
    })
    monkeypatch.setattr(planner, "_clip_quality_score", lambda *_args, **_kwargs: 0.9)

    def ranked(candidates, *_args, **_kwargs):
        candidates[0]["scene_candidates"] = [
            {"offset": 1.9, "scores": [0.95, 0.10, 0.10]},
            {"offset": 5.92, "scores": [0.10, 0.95, 0.10]},
            {"offset": 10.0, "scores": [0.10, 0.10, 0.95]},
        ]
        return candidates, [
            {"start": 0.0, "end": 4.0, "text": "inicio"},
            {"start": 4.0, "end": 8.0, "text": "desarrollo"},
            {"start": 8.0, "end": 12.0, "text": "final"},
        ], True

    monkeypatch.setattr(planner, "_rank_source_candidates", ranked)

    plan, _transition, _raw_total, shortfall = planner.plan_unique_montage(
        [(source, 12.0)], target_duration=12.0, requested_transition=True,
        framing="Rellenar y recortar", log=logs.append, manual_order=False,
    )

    assert len(plan) == 3
    assert len({item["path"] for item in plan}) == 1
    assert shortfall <= 0.08
    assert any("reutilizaciones" in message for message in logs)


def test_semantic_scene_plan_prefers_visual_variety_when_matches_are_close(tmp_path: Path) -> None:
    first_path = tmp_path / "first.mp4"
    second_path = tmp_path / "second.mp4"
    common = {
        "duration": 12.0, "source_duration": 12.0, "source_offset": 0.0,
        "trim_end": 12.0, "score": 0.9, "profile": {},
    }
    candidates = [
        {
            **common, "path": first_path,
            "scene_candidates": [
                {"offset": 1.9, "scores": [0.92, 0.92]},
                {"offset": 5.92, "scores": [0.50, 0.92]},
            ],
        },
        {
            **common, "path": second_path,
            "scene_candidates": [
                {"offset": 1.9, "scores": [0.91, 0.50]},
                {"offset": 5.92, "scores": [0.50, 0.91]},
            ],
        },
    ]
    segments = [
        {"start": 0.0, "end": 4.0, "text": "uno"},
        {"start": 4.0, "end": 8.0, "text": "dos"},
    ]

    result = planner._semantic_scene_plan(
        candidates, segments, target_duration=8.0, requested_transition=True,
        fps=30, log=lambda _message: None,
    )

    assert result is not None
    plan = result[0]
    assert plan[0]["path"] == first_path
    assert plan[1]["path"] == second_path


def test_semantic_scene_plan_allows_reuse_when_match_is_materially_better(tmp_path: Path) -> None:
    first_path = tmp_path / "strong.mp4"
    second_path = tmp_path / "weaker.mp4"
    common = {
        "duration": 12.0, "source_duration": 12.0, "source_offset": 0.0,
        "trim_end": 12.0, "score": 0.9, "profile": {},
    }
    candidates = [
        {
            **common, "path": first_path,
            "scene_candidates": [
                {"offset": 1.9, "scores": [0.95, 0.95]},
                {"offset": 5.92, "scores": [0.50, 0.95]},
            ],
        },
        {
            **common, "path": second_path,
            "scene_candidates": [
                {"offset": 1.9, "scores": [0.50, 0.50]},
                {"offset": 5.92, "scores": [0.50, 0.50]},
            ],
        },
    ]
    segments = [
        {"start": 0.0, "end": 4.0, "text": "uno"},
        {"start": 4.0, "end": 8.0, "text": "dos"},
    ]

    result = planner._semantic_scene_plan(
        candidates, segments, target_duration=8.0, requested_transition=True,
        fps=30, log=lambda _message: None,
    )

    assert result is not None
    plan = result[0]
    assert plan[0]["path"] == first_path
    assert plan[1]["path"] == first_path
    assert plan[1]["semantic_source_reuse_count"] == 1


def test_semantic_scene_plan_does_not_repeat_nearly_identical_frames(tmp_path: Path) -> None:
    source = tmp_path / "static-or-duplicate-scene.mp4"
    candidates = [{
        "path": source,
        "duration": 12.0,
        "source_duration": 12.0,
        "source_offset": 0.0,
        "trim_end": 12.0,
        "score": 0.9,
        "profile": {},
        "scene_candidates": [
            {"offset": 1.9, "scores": [0.90, 0.91, 0.92]},
            {"offset": 5.92, "scores": [0.9008, 0.9107, 0.9195]},
            {"offset": 10.0, "scores": [0.8995, 0.9102, 0.9204]},
        ],
    }]
    segments = [
        {"start": 0.0, "end": 4.0, "text": "uno"},
        {"start": 4.0, "end": 8.0, "text": "dos"},
        {"start": 8.0, "end": 12.0, "text": "tres"},
    ]
    logs: list[str] = []

    result = planner._semantic_scene_plan(
        candidates, segments, target_duration=12.0, requested_transition=True,
        fps=30, log=logs.append,
    )

    assert result is None
    assert any("toma distinta" in message for message in logs)


def test_semantic_scene_plan_uses_frame_quality_when_semantic_matches_are_equal(tmp_path: Path) -> None:
    blurry = tmp_path / "blurry.mp4"
    clear = tmp_path / "clear.mp4"
    common = {
        "duration": 8.0, "source_duration": 8.0, "source_offset": 0.0,
        "trim_end": 8.0, "score": 0.9, "profile": {},
    }
    candidates = [
        {**common, "path": blurry, "scene_candidates": [
            {"offset": 2.0, "scores": [0.90], "visual_quality": 0.12},
        ]},
        {**common, "path": clear, "scene_candidates": [
            {"offset": 2.0, "scores": [0.90], "visual_quality": 0.94},
        ]},
    ]
    segments = [{"start": 0.0, "end": 4.0, "text": "detalle del producto"}]

    result = planner._semantic_scene_plan(
        candidates, segments, target_duration=4.0, requested_transition=False,
        fps=30, log=lambda _message: None,
    )

    assert result is not None
    plan = result[0]
    assert len(plan) == 1
    assert plan[0]["path"] == clear
    assert plan[0]["semantic_visual_quality"] == pytest.approx(0.94)


def test_semantic_scene_plan_keeps_safe_alternatives_for_editorial_autorepair(tmp_path: Path) -> None:
    first = tmp_path / "weak_visual.mp4"
    second = tmp_path / "better_visual.mp4"
    candidates = [
        {
            "path": first, "duration": 6.0, "source_duration": 6.0,
            "source_offset": 0.0, "trim_end": 6.0, "score": 0.9, "profile": {},
            "scene_candidates": [{"offset": 2.0, "scores": [0.96], "visual_quality": 0.45}],
        },
        {
            "path": second, "duration": 6.0, "source_duration": 6.0,
            "source_offset": 0.0, "trim_end": 6.0, "score": 0.9, "profile": {},
            "scene_candidates": [{"offset": 2.0, "scores": [0.95], "visual_quality": 0.90}],
        },
    ]

    result = planner._semantic_scene_plan(
        candidates, [{"start": 4.0, "end": 8.0, "text": "presentación del producto"}],
        target_duration=4.0, requested_transition=False, fps=30,
        log=lambda _message: None,
    )

    assert result is not None
    plan = result[0]
    assert plan[0]["path"] == second
    assert plan[0]["semantic_selection_mode"] == "visual_quality_tiebreak"
    alternatives = plan[0]["_repair_alternatives"]
    assert alternatives
    assert alternatives[0]["path"] == first
    assert alternatives[0]["take"] == plan[0]["take"]
    assert alternatives[0]["semantic_match_score"] >= plan[0]["semantic_match_score"] - 0.055


def test_semantic_scene_plan_excludes_alternatives_that_overlap_another_selected_scene(tmp_path: Path) -> None:
    source_a = tmp_path / "source_a.mp4"
    source_b = tmp_path / "source_b.mp4"
    candidates = [
        {
            "path": source_a, "duration": 10.0, "source_duration": 10.0,
            "source_offset": 0.0, "trim_end": 10.0, "score": 0.9, "profile": {},
            "scene_candidates": [
                {"offset": 1.8, "scores": [0.96, 0.10], "visual_quality": 0.5},
                {"offset": 5.8, "scores": [0.10, 0.96], "visual_quality": 0.5},
            ],
        },
        {
            "path": source_b, "duration": 10.0, "source_duration": 10.0,
            "source_offset": 0.0, "trim_end": 10.0, "score": 0.9, "profile": {},
            "scene_candidates": [
                {"offset": 1.8, "scores": [0.95, 0.10], "visual_quality": 0.6},
                {"offset": 5.8, "scores": [0.10, 0.95], "visual_quality": 0.6},
            ],
        },
    ]
    segments = [
        {"start": 0.0, "end": 4.0, "text": "primera escena"},
        {"start": 4.0, "end": 8.0, "text": "segunda escena"},
    ]

    result = planner._semantic_scene_plan(
        candidates, segments, target_duration=8.0, requested_transition=False,
        fps=30, log=lambda _message: None,
    )

    assert result is not None
    plan = result[0]
    for index, item in enumerate(plan):
        for alternative in item.get("_repair_alternatives", []):
            assert alternative["path"] != plan[1 - index]["path"] or (
                alternative["start"] + alternative["take"] <= plan[1 - index]["start"]
                or alternative["start"] >= plan[1 - index]["start"] + plan[1 - index]["take"]
            )


def test_semantic_scene_plan_prioritizes_a_stronger_visual_hook_when_opening_matches_are_close(tmp_path: Path) -> None:
    visually_weak = tmp_path / "weak_opening.mp4"
    visually_strong = tmp_path / "strong_opening.mp4"
    common = {
        "duration": 8.0, "source_duration": 8.0, "source_offset": 0.0,
        "trim_end": 8.0, "score": 0.9, "profile": {},
    }
    candidates = [
        {**common, "path": visually_weak, "scene_candidates": [
            {"offset": 2.0, "scores": [0.90], "visual_quality": 0.20},
        ]},
        {**common, "path": visually_strong, "scene_candidates": [
            {"offset": 2.0, "scores": [0.899], "visual_quality": 0.96},
        ]},
    ]

    result = planner._semantic_scene_plan(
        candidates, [{"start": 0.0, "end": 2.5, "text": "inicio del reel"}],
        target_duration=2.5, requested_transition=False, fps=30,
        log=lambda _message: None,
    )

    assert result is not None
    assert result[0][0]["path"] == visually_strong
    assert result[0][0]["semantic_selection_mode"] == "opening_visual_hook_tiebreak"


def test_semantic_scene_plan_keeps_semantic_priority_for_clear_opening_match(tmp_path: Path) -> None:
    semantically_strong = tmp_path / "strong_match.mp4"
    visually_strong = tmp_path / "strong_visual.mp4"
    common = {
        "duration": 8.0, "source_duration": 8.0, "source_offset": 0.0,
        "trim_end": 8.0, "score": 0.9, "profile": {},
    }
    candidates = [
        {**common, "path": semantically_strong, "scene_candidates": [
            {"offset": 2.0, "scores": [0.96], "visual_quality": 0.15},
        ]},
        {**common, "path": visually_strong, "scene_candidates": [
            {"offset": 2.0, "scores": [0.88], "visual_quality": 0.99},
        ]},
    ]

    result = planner._semantic_scene_plan(
        candidates, [{"start": 0.0, "end": 2.5, "text": "inicio del reel"}],
        target_duration=2.5, requested_transition=False, fps=30,
        log=lambda _message: None,
    )

    assert result is not None
    assert result[0][0]["path"] == semantically_strong
    assert result[0][0]["semantic_selection_mode"] == "semantic_priority"
