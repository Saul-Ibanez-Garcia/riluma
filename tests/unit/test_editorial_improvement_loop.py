from __future__ import annotations

from editorial_improvement_loop import (
    rank_weak_scenes, resolve_max_iterations, summarize_montage_quality,
)


def test_iteration_count_is_bounded_by_scene_count_and_global_limit() -> None:
    assert resolve_max_iterations(None, 10) == 6
    assert resolve_max_iterations(99, 20) == 8
    assert resolve_max_iterations(5, 2) == 2
    assert resolve_max_iterations(-3, 4) == 0
    assert resolve_max_iterations("invalid", 3) == 3


def test_montage_summary_ignores_non_finite_and_missing_scores() -> None:
    summary = summarize_montage_quality({
        0: {"score": 20}, 1: {"score": 60}, 2: {"score": float("nan")},
        3: {"score": None}, 4: {"score": 1000},
    })
    assert summary["measured_scene_count"] == 3
    assert summary["mean_score"] == 60.0
    assert summary["minimum_score"] == 20.0
    assert summary["weak_scene_count"] == 1
    assert summary["score_spread"] == 80.0


def test_weak_scenes_are_ranked_from_worst_to_best_and_attempted_are_skipped() -> None:
    plan = [
        {"_repair_alternatives": [{"path": "a"}], "semantic_match_score": 0.8},
        {"_repair_alternatives": [{"path": "b"}], "semantic_match_score": 0.7},
        {"_repair_alternatives": [], "semantic_match_score": 0.9},
        {"semantic_match_score": 0.9},
    ]
    metrics = {
        0: {"score": 30}, 1: {"score": 18}, 2: {"score": 10}, 3: {"score": 5},
    }
    ranked = rank_weak_scenes(plan, metrics, {1})
    assert [item["scene_index"] for item in ranked] == [0]
    assert ranked[0]["score"] == 30


def test_weak_scene_ties_prefer_stronger_semantic_match_then_plan_order() -> None:
    plan = [
        {"_repair_alternatives": [{}], "semantic_match_score": 0.4},
        {"_repair_alternatives": [{}], "semantic_match_score": 0.6},
        {"_repair_alternatives": [{}], "semantic_match_score": 0.6},
    ]
    metrics = {0: {"score": 20}, 1: {"score": 20}, 2: {"score": 20}}
    assert [item["scene_index"] for item in rank_weak_scenes(plan, metrics, set())] == [1, 2, 0]
