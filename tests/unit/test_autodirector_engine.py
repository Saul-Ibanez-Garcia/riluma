from __future__ import annotations

from autodirector_engine import score_scene_candidate


def test_semantic_priority_is_used_when_clip_separates_candidates_clearly() -> None:
    result = score_scene_candidate(
        semantic_score=0.24,
        semantic_center=0.20,
        semantic_spread=0.08,
        visual_quality=0.2,
        technical_quality=0.8,
    )

    assert result["mode"] == "semantic_priority"
    assert result["weights"] == {"semantic": 0.74, "visual": 0.16, "technical": 0.10}
    assert result["components"]["semantic"] == 0.9


def test_visual_quality_breaks_ties_when_semantic_candidates_are_close() -> None:
    lower_visual = score_scene_candidate(
        semantic_score=0.205,
        semantic_center=0.20,
        semantic_spread=0.01,
        visual_quality=0.2,
        technical_quality=0.8,
    )
    stronger_visual = score_scene_candidate(
        semantic_score=0.20,
        semantic_center=0.20,
        semantic_spread=0.01,
        visual_quality=0.9,
        technical_quality=0.8,
    )

    assert lower_visual["mode"] == "visual_quality_tiebreak"
    assert stronger_visual["score"] > lower_visual["score"]


def test_reuse_and_adjacent_source_penalties_are_bounded_and_explained() -> None:
    result = score_scene_candidate(
        semantic_score=0.22,
        semantic_center=0.20,
        semantic_spread=0.05,
        visual_quality=0.8,
        technical_quality=0.9,
        reuse_count=10,
        adjacent_source=True,
    )

    assert result["penalties"]["source_reuse"] == 0.16
    assert result["penalties"]["adjacent_source"] == 0.11
    assert 0.0 <= result["score"] <= 1.0


def test_invalid_optional_signals_use_neutral_values() -> None:
    result = score_scene_candidate(
        semantic_score=float("nan"),
        semantic_center=0.2,
        semantic_spread=0.1,
        visual_quality=None,
        technical_quality="invalid",
    )

    assert result["components"] == {
        "semantic": 0.0,
        "visual": 0.5,
        "technical": 0.5,
    }


def test_opening_hook_uses_visual_quality_only_when_semantic_candidates_are_close() -> None:
    opening = score_scene_candidate(
        semantic_score=0.205,
        semantic_center=0.20,
        semantic_spread=0.01,
        visual_quality=0.95,
        technical_quality=0.80,
        opening_hook=True,
    )
    regular = score_scene_candidate(
        semantic_score=0.205,
        semantic_center=0.20,
        semantic_spread=0.01,
        visual_quality=0.95,
        technical_quality=0.80,
        opening_hook=False,
    )

    assert opening["mode"] == "opening_visual_hook_tiebreak"
    assert opening["weights"] == {"semantic": 0.60, "visual": 0.30, "technical": 0.10}
    assert opening["score"] > regular["score"]


def test_opening_hook_does_not_override_a_clear_semantic_match() -> None:
    result = score_scene_candidate(
        semantic_score=0.30,
        semantic_center=0.20,
        semantic_spread=0.08,
        visual_quality=0.10,
        technical_quality=0.50,
        opening_hook=True,
    )

    assert result["mode"] == "semantic_priority"
    assert result["weights"] == {"semantic": 0.74, "visual": 0.16, "technical": 0.10}



def test_story_role_only_guides_ambiguous_semantic_tie_breaks() -> None:
    payoff = score_scene_candidate(
        semantic_score=0.205,
        semantic_center=0.20,
        semantic_spread=0.01,
        visual_quality=0.9,
        technical_quality=0.8,
        story_role="payoff",
    )
    context = score_scene_candidate(
        semantic_score=0.205,
        semantic_center=0.20,
        semantic_spread=0.01,
        visual_quality=0.9,
        technical_quality=0.8,
        story_role="context",
    )

    assert payoff["mode"] == "payoff_role_tiebreak"
    assert payoff["weights"] == {"semantic": 0.68, "visual": 0.20, "technical": 0.12}
    assert context["mode"] == "context_role_tiebreak"
    assert context["weights"] == {"semantic": 0.70, "visual": 0.18, "technical": 0.12}


def test_narrative_role_does_not_override_clear_clip_match() -> None:
    result = score_scene_candidate(
        semantic_score=0.30,
        semantic_center=0.20,
        semantic_spread=0.08,
        visual_quality=0.1,
        technical_quality=0.2,
        story_role="hook",
    )

    assert result["mode"] == "semantic_priority"
    assert result["weights"] == {"semantic": 0.74, "visual": 0.16, "technical": 0.10}
