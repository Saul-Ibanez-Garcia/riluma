from __future__ import annotations

import pytest

from semantic_confidence import (
    DEFAULT_MINIMUM_CLIP_SIMILARITY,
    MINIMUM_CLIP_SIMILARITY_ENV,
    classify_semantic_match,
    minimum_clip_similarity,
)


def test_default_threshold_is_documented_heuristic() -> None:
    assert DEFAULT_MINIMUM_CLIP_SIMILARITY == pytest.approx(0.25)
    assert minimum_clip_similarity() == pytest.approx(0.25)


@pytest.mark.parametrize("value", ["0.35", "-0.1", "1", "-1"])
def test_configured_threshold_accepts_finite_cosine_values(monkeypatch, value: str) -> None:
    monkeypatch.setenv(MINIMUM_CLIP_SIMILARITY_ENV, value)
    assert minimum_clip_similarity() == pytest.approx(float(value))


@pytest.mark.parametrize("value", ["bad", "nan", "inf", "-inf", "1.1", "-1.1"])
def test_configured_threshold_rejects_invalid_values(monkeypatch, value: str) -> None:
    monkeypatch.setenv(MINIMUM_CLIP_SIMILARITY_ENV, value)
    with pytest.raises(ValueError, match="entre -1 y 1"):
        minimum_clip_similarity()


def test_classify_semantic_match_accepts_score_at_threshold() -> None:
    result = classify_semantic_match(0.25, 0.31, threshold=0.25)
    assert result["status"] == "matched"
    assert result["review_recommended"] is False


def test_classify_semantic_match_rejects_the_best_of_weak_candidates() -> None:
    result = classify_semantic_match(0.18, 0.18, threshold=0.25)
    assert result["status"] == "no_sufficient_candidate"
    assert result["best_available_score"] == pytest.approx(0.18)
    assert result["review_recommended"] is True


def test_classify_semantic_match_marks_global_assignment_below_available_candidate() -> None:
    result = classify_semantic_match(0.19, 0.43, threshold=0.25)
    assert result["status"] == "assigned_below_threshold"
    assert result["review_recommended"] is True


@pytest.mark.parametrize("score", [None, "invalid", float("nan"), float("inf")])
def test_classify_semantic_match_reports_unavailable_scores(score) -> None:
    result = classify_semantic_match(score, score, threshold=0.25)
    assert result["status"] == "not_available"
    assert result["best_available_score"] is None
    assert result["review_recommended"] is True
