from __future__ import annotations

from editorial_quality_engine import build_editorial_quality_score


def _editorial_report() -> dict:
    return {
        "visual_interest": {"heuristic_score_0_100": 82.0, "sample_count": 120},
        "opening_hook": {"heuristic_score_0_100": 78.0},
        "pacing": {"fast_shot_ratio": 0.10, "long_shot_ratio": 0.10},
        "narrative": {
            "scene_count": 8,
            "semantic_scene_count": 8,
            "low_confidence_scene_count": 1,
        },
        "subtitles": {"status": "pass", "speech_coverage_ratio": 0.98, "warnings": []},
        "repetition_candidates": [],
    }


def test_editorial_score_combines_only_measured_dimensions() -> None:
    report = build_editorial_quality_score(
        _editorial_report(),
        [
            {"name": "output_tracks", "status": "pass"},
            {"name": "decode_integrity", "status": "pass"},
            {"name": "audio_loudness", "status": "pass"},
            {"name": "audio_peak", "status": "pass"},
        ],
        {"integrated_lufs": -16.0, "true_peak_dbfs": -1.5},
    )

    assert report["status"] == "measured"
    assert report["overall_score_0_100"] is not None
    assert 0 <= report["overall_score_0_100"] <= 100
    assert report["measurement_coverage_percent"] == 100.0
    assert report["confidence"] == "high"
    assert "visual_quality" in report["components"]
    assert report["recommendations"] == []


def test_unavailable_dimensions_are_not_given_invented_scores() -> None:
    report = build_editorial_quality_score({}, [], {})

    assert report["status"] == "not_available"
    assert report["overall_score_0_100"] is None
    assert report["measurement_coverage_percent"] == 0.0
    assert report["components"] == {}
    assert report["confidence"] == "low"


def test_editorial_quality_score_penalizes_insufficient_semantic_matches() -> None:
    report = _editorial_report()
    report["narrative"]["insufficient_semantic_match_count"] = 5
    score = build_editorial_quality_score(report)

    assert score["components"]["narrative_confidence"]["score"] < 75.0
    assert any("baja confianza" in item for item in score["recommendations"])


def test_editorial_narrative_score_accounts_for_possible_role_order_warnings() -> None:
    report = _editorial_report()
    report["narrative"]["narrative_ordering_warning_count"] = 2
    score_with_warnings = build_editorial_quality_score(report)

    report["narrative"]["narrative_ordering_warning_count"] = 0
    score_without_warnings = build_editorial_quality_score(report)

    assert (
        score_with_warnings["components"]["narrative_confidence"]["score"]
        < score_without_warnings["components"]["narrative_confidence"]["score"]
    )


def test_subtitle_score_uses_warnings_and_skips_manual_unmeasured_subtitles() -> None:
    editorial = _editorial_report()
    editorial["subtitles"] = {
        "status": "warning", "speech_coverage_ratio": 0.90,
        "warnings": ["timing", "overlap"],
    }
    report = build_editorial_quality_score(editorial)
    subtitle = report["components"]["subtitle_quality"]
    assert subtitle["score"] == 74.0

    editorial["subtitles"] = {"status": "not_checked", "warnings": []}
    report = build_editorial_quality_score(editorial)
    assert "subtitle_quality" not in report["components"]


def test_audio_score_penalizes_excessive_loudness_and_true_peak() -> None:
    report = build_editorial_quality_score(
        {}, [], {"integrated_lufs": -10.0, "true_peak_dbfs": -0.1},
    )

    assert report["components"]["audio_quality"]["score"] < 70.0
    assert report["measurement_coverage_percent"] == 15.0


def test_montage_summary_exposes_adaptive_selection_without_source_paths() -> None:
    from render_pipeline_montage import _summarize_editorial_plan
    from reel_evaluator import _narrative_assessment

    summary = _summarize_editorial_plan([
        {
            "path": "/private/source-a.mp4", "take": 2.0,
            "semantic_match_score": 0.23, "semantic_match_margin": 0.01,
            "semantic_selection_score": 0.82,
            "semantic_selection_mode": "opening_visual_hook_tiebreak",
        },
        {
            "path": "/private/source-b.mp4", "take": 3.0,
            "semantic_match_score": 0.27, "semantic_match_margin": 0.04,
            "semantic_selection_score": 0.91,
            "semantic_selection_mode": "semantic_priority",
        },
    ])
    narrative = _narrative_assessment({"_riluma_editorial_plan": summary})

    assert summary["visual_tiebreak_scene_count"] == 0
    assert summary["opening_hook_tiebreak_scene_count"] == 1
    assert summary["mean_selection_score"] == 0.865
    assert narrative["visual_tiebreak_scene_count"] == 0
    assert narrative["opening_hook_tiebreak_scene_count"] == 1
    assert "/private/" not in str(narrative)
