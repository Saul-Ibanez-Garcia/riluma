from __future__ import annotations

from pathlib import Path

import render_pipeline_montage
from render_pipeline_models import ExportProfile, SourceAnalysis


def test_prepare_montage_persists_sanitized_action_continuity_summary(monkeypatch) -> None:
    source = SourceAnalysis(
        audio=Path("voice.wav"), music=None, closing_video=None,
        duration=5.0, closing_duration=0.0, closing_has_audio=False,
        total_duration=5.0, narration_words=None, music_beats=[], valid_clips=[],
    )
    plan = [{"path": Path("clip.mp4"), "take": 5.0, "score": 0.8}]
    transitions = [
        {"action_continuity": "matching_direction", "action_continuity_score": 0.82},
        {"action_continuity": "direction_change", "action_continuity_score": 0.22,
         "private_path": "/private/source.mp4"},
        {"action_continuity": "not_measurable", "action_continuity_score": None},
    ]
    monkeypatch.setattr(render_pipeline_montage, "plan_unique_montage", lambda *_a, **_k: (plan, 0.0, 5.0, 0.0))
    monkeypatch.setattr(render_pipeline_montage, "align_montage_cuts_to_audio", lambda *_a, **_k: {})
    monkeypatch.setattr(render_pipeline_montage, "plan_automatic_transitions", lambda *_a, **_k: {
        "transitions": transitions, "clips": [], "counts": {"fade": 2},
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
    assert "/private/source.mp4" not in str(summary)
