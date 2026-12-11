from __future__ import annotations

from narrative_structure import (
    analyze_narrative_arc,
    classify_narrative_segment,
    summarize_narrative_assignments,
)


def test_classifier_identifies_hook_context_payoff_and_call_to_action() -> None:
    assert classify_narrative_segment("¿Sabías que el cerebro hace esto?", 0, 4)["role"] == "hook"
    assert classify_narrative_segment("Para entenderlo, primero hay que mirar el contexto.", 1, 4)["role"] == "context"
    assert classify_narrative_segment("Por eso la respuesta cambia todo.", 2, 4)["role"] == "payoff"
    assert classify_narrative_segment("¡Suscríbete y comparte este video!", 3, 4)["role"] == "call_to_action"


def test_call_to_action_is_not_misclassified_as_hook_due_to_exclamation() -> None:
    result = classify_narrative_segment("¡Comenta y comparte!", 0, 1)
    assert result["role"] == "call_to_action"
    assert result["role_evidence"] == "linguistic_cue"


def test_arc_analysis_annotates_segments_and_warns_about_out_of_order_roles() -> None:
    segments = [
        {"text": "Narración del video: Por eso tenemos la respuesta."},
        {"text": "Narración del video: Para entenderlo, mira el contexto."},
        {"text": "Narración del video: Después veremos otro ejemplo."},
        {"text": "Narración del video: En resumen, recuerda esta idea."},
    ]

    report = analyze_narrative_arc(segments)

    assert report["status"] == "measured"
    assert report["linguistic_cue_scene_count"] == 4
    assert report["ordering_warning_count"] >= 1
    assert segments[0]["story_role"] == "payoff"
    assert segments[1]["story_role"] == "context"
    assert report["ordering_warnings"][0]["code"] == "narrative_role_order"


def test_arc_analysis_does_not_claim_deep_understanding_without_linguistic_cues() -> None:
    segments = [{"text": "Paisaje y luz."}, {"text": "Una persona cruza la calle."}]
    report = analyze_narrative_arc(segments)

    assert report["status"] == "position_only"
    assert report["linguistic_cue_scene_count"] == 0
    assert report["interpretation"].startswith("Perfil retórico heurístico")


def test_plan_summary_does_not_claim_roles_for_non_semantic_montages() -> None:
    summary = summarize_narrative_assignments([
        {"path": "/private/one.mp4", "take": 2.0},
        {"path": "/private/two.mp4", "take": 2.0},
    ])

    assert summary["status"] == "not_available"
    assert summary["scene_count"] == 0
    assert summary["role_counts"] == {}


def test_plan_summary_reports_roles_without_paths_or_narration() -> None:
    scenes = [
        {
            "path": "/private/user/video.mp4",
            "semantic_text": "transcript not for report",
            "story_role": "hook",
            "story_role_confidence": 0.8,
            "story_role_evidence": "linguistic_cue",
        },
        {
            "path": "/private/user/other.mp4",
            "semantic_text": "another transcript",
            "story_role": "context",
            "story_role_confidence": 0.7,
            "story_role_evidence": "linguistic_cue",
        },
        {
            "story_role": "development",
            "story_role_confidence": 0.2,
            "story_role_evidence": "position_only",
        },
    ]

    summary = summarize_narrative_assignments(scenes)

    assert summary["status"] == "measured"
    assert summary["linguistic_cue_scene_count"] == 2
    assert summary["role_counts"]["hook"] == 1
    assert "/private" not in str(summary)
    assert "transcript" not in str(summary)
