from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from scene_planning_service import ScenePlanRequest, ScenePlanningService


class FakePlanUseCase:
    def __init__(self):
        self.received = None

    def execute(self, request, on_log, cancel_event=None):
        self.received = request
        on_log("plan requested")
        return {"scenes": [{"source": "clip.mp4"}], "review_recommended_count": 1}


def test_scene_planning_service_uses_application_case_and_saves_report(tmp_path: Path) -> None:
    planner = FakePlanUseCase()
    service = ScenePlanningService(planner=planner)
    request = ScenePlanRequest(
        audio_path=str(tmp_path / "voice.wav"), clips=(str(tmp_path / "clip.mp4"),),
        model_path=str(tmp_path / "model"), context="context", shot_duration=4.0,
        framing="Rellenar y recortar", width=1080, height=1920, trim_ranges={},
        closing_video="", report_directory=tmp_path / "reports",
    )
    finished = []
    logs = []

    service._run(request, threading.Event(), logs.append, lambda payload, error: finished.append((payload, error)), logging.getLogger("test"))

    assert planner.received.audio_path == Path(request.audio_path)
    assert logs == ["plan requested"]
    payload, error = finished[0]
    assert error == ""
    report = json.loads(payload)
    assert report["scenes"][0]["source"] == "clip.mp4"
    assert Path(report["report_path"]).is_file()


def test_parse_report_validates_json_shape_and_review_count() -> None:
    import pytest
    result = ScenePlanningService.parse_report(json.dumps({
        "scenes": [{"source": "one.mp4"}, "skip"], "review_recommended_count": "1",
        "report_path": "/tmp/plan.json",
    }))
    assert len(result.items) == 1
    assert "1 para revisión" in result.summary
    assert "plan.json" in result.summary
    for payload in ("{broken", "[]", '{"scenes": "bad"}', '{"scenes": [], "review_recommended_count": "bad"}'):
        with pytest.raises(ValueError):
            ScenePlanningService.parse_report(payload)


def test_prepare_request_validates_media_model_and_dependencies(tmp_path: Path) -> None:
    import pytest
    from scene_planning_service import ScenePlanValidationError
    audio = tmp_path / "voice.wav"
    clip = tmp_path / "clip.mp4"
    model = tmp_path / "model"
    audio.touch()
    clip.touch()
    model.mkdir()
    (model / "config.json").write_text("{}", encoding="utf-8")
    args = (audio, [clip], model, "context", 4.0, "Rellenar", 720, 1280, {}, "", tmp_path / "reports")
    request = ScenePlanningService.prepare_request(*args, module_available=lambda _name: True)
    assert request.audio_path == str(audio.resolve())
    assert request.clips == (str(clip.resolve()),)
    assert request.width == 720
    with pytest.raises(ScenePlanValidationError, match="narración"):
        ScenePlanningService.prepare_request(tmp_path / "missing.wav", [clip], model, "", 4, "", 720, 1280, {}, "", tmp_path, lambda _name: True)
    with pytest.raises(ScenePlanValidationError, match="videos"):
        ScenePlanningService.prepare_request(audio, [], model, "", 4, "", 720, 1280, {}, "", tmp_path, lambda _name: True)
    with pytest.raises(ScenePlanValidationError, match="CLIP"):
        ScenePlanningService.prepare_request(audio, [clip], tmp_path / "missing-model", "", 4, "", 720, 1280, {}, "", tmp_path, lambda _name: True)
    with pytest.raises(ScenePlanValidationError, match="PyTorch"):
        ScenePlanningService.prepare_request(*args, module_available=lambda name: name != "torch")


def test_scene_planning_run_reports_planner_failure(tmp_path: Path) -> None:
    import logging
    import threading
    class FailedPlanner:
        def execute(self, *_args):
            raise RuntimeError("CLIP failed")
    service = ScenePlanningService(planner=FailedPlanner())
    request = ScenePlanRequest(
        audio_path=str(tmp_path / "voice.wav"), clips=("clip.mp4",), model_path="model", context="",
        shot_duration=4, framing="Rellenar", width=1080, height=1920, trim_ranges={},
        closing_video="", report_directory=tmp_path / "reports",
    )
    finished = []
    service._run(request, threading.Event(), lambda _m: None,
                 lambda payload, error: finished.append((payload, error)), logging.getLogger("scene-failure"))
    assert finished == [("", "CLIP failed")]
