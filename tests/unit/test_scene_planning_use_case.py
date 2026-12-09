from __future__ import annotations

from pathlib import Path
from threading import Event

import pytest

from riluma_backend.application.use_cases import PlanSceneMontage
from riluma_backend.domain.scene_models import SceneAnalysisCommand


class FakeScenePlanner:
    def __init__(self, report=None):
        self.report = report or {"scenes": [{"source": "clip.mp4"}]}
        self.calls = []

    def analyze(self, request, on_log, cancel_event=None):
        self.calls.append((request, cancel_event))
        on_log("analysis started")
        return self.report


def make_request() -> SceneAnalysisCommand:
    return SceneAnalysisCommand(
        audio_path=Path("narration.wav"), clips=(Path("clip.mp4"),),
        model_path=Path("clip-model"), shot_duration=4.0, width=1080, height=1920,
    )


def test_plan_scene_montage_delegates_to_port_and_returns_report() -> None:
    planner = FakeScenePlanner()
    messages = []

    report = PlanSceneMontage(planner).execute(make_request(), messages.append)

    assert report["scenes"][0]["source"] == "clip.mp4"
    assert messages == ["analysis started"]
    assert planner.calls[0][0].audio_path == Path("narration.wav")


def test_plan_scene_montage_observes_pre_cancelled_operation() -> None:
    planner = FakeScenePlanner()
    cancellation = Event()
    cancellation.set()

    with pytest.raises(RuntimeError, match="cancelada"):
        PlanSceneMontage(planner).execute(make_request(), lambda _message: None, cancellation)
    assert planner.calls == []


def test_plan_scene_montage_rejects_invalid_report() -> None:
    planner = FakeScenePlanner({"scenes": "invalid"})

    with pytest.raises(RuntimeError, match="lista de escenas"):
        PlanSceneMontage(planner).execute(make_request(), lambda _message: None)


def test_scene_command_rejects_non_finite_shot_duration() -> None:
    with pytest.raises(ValueError, match="positiva y finita"):
        SceneAnalysisCommand(
            audio_path=Path("audio.wav"), clips=(Path("clip.mp4"),),
            model_path=Path("model"), shot_duration=float("nan"),
        )
