from __future__ import annotations

import logging
import threading
from pathlib import Path

import batch_generation_service as batch_module
from batch_generation_service import BatchGenerationService


def _state(root: Path, statuses: tuple[str, ...] = ("pending", "pending")) -> dict:
    return {
        "items": [
            {"audio": str(root / f"voice-{index}.wav"), "output": str(root / f"reel-{index}.mp4"), "status": status}
            for index, status in enumerate(statuses)
        ],
        "status": "queued",
    }


def _callbacks():
    states, logs, progress, finished = [], [], [], []
    return states, logs, progress, finished, states.append, logs.append, lambda *args: progress.append(args), lambda *args: finished.append(args)


def test_finalize_state_classifies_completed_partial_queued_and_cancelled() -> None:
    state = {"items": [{"status": "succeeded"}, {"status": "failed"}, {"status": "pending"}]}
    result = BatchGenerationService._finalize_state(state, False)
    assert result[0] == "partial"
    assert result[1] == [1, 2]
    assert result[2:] == (1, 1)

    state = {"items": [{"status": "succeeded"}]}
    assert BatchGenerationService._finalize_state(state, False)[0] == "completed"
    state = {"items": [{"status": "pending"}]}
    assert BatchGenerationService._finalize_state(state, False)[0] == "queued"
    assert BatchGenerationService._finalize_state(state, True)[0] == "cancelled"


def test_result_message_summarizes_success_partial_failure_and_cancellation() -> None:
    assert BatchGenerationService._result_message({}, "completed", [], 2, 0, ["a.mp4", "b.mp4"])[0] == "batch_success"
    status, message = BatchGenerationService._result_message(
        {"items": [{"audio": "voice.wav", "error": "encoder failed", "status": "failed"}]},
        "partial", [0], 0, 1, [],
    )
    assert status == "partial"
    assert "voice.wav" in message and "encoder failed" in message
    status, message = BatchGenerationService._result_message({}, "cancelled", [0], 1, 0, [])
    assert status == "cancelled"
    assert "pendientes para reanudar" in message


def test_run_processes_jobs_and_reports_progress(tmp_path: Path, monkeypatch) -> None:
    service = BatchGenerationService(renderer=object())
    def render(self, audio, output, *_args):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"video")
        _args[-3](100, f"rendered {audio.name}")
    monkeypatch.setattr(BatchGenerationService, "_render_task", render)
    callbacks = _callbacks()
    states, logs, progress, finished, on_state, on_log, on_progress, on_finished = callbacks
    service._run(
        _state(tmp_path), [0, 1], [], None, None, {}, threading.Event(),
        on_state, on_log, on_progress, on_finished, logging.getLogger("batch-test"),
    )
    assert finished[0][0] == "batch_success"
    assert all(item["status"] == "succeeded" for item in states[-1]["items"])
    assert (tmp_path / "reel-0.mp4").is_file()
    assert progress[-1][0] == 100


def test_run_keeps_failed_jobs_resumable_and_continues_other_jobs(tmp_path: Path, monkeypatch) -> None:
    service = BatchGenerationService(renderer=object())
    def render(self, audio, output, *_args):
        if audio.name == "voice-0.wav":
            raise RuntimeError("render failure")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"video")
    monkeypatch.setattr(BatchGenerationService, "_render_task", render)
    callbacks = _callbacks()
    states, logs, progress, finished, on_state, on_log, on_progress, on_finished = callbacks
    service._run(
        _state(tmp_path), [0, 1], [], None, None, {}, threading.Event(),
        on_state, on_log, on_progress, on_finished, logging.getLogger("batch-test"),
    )
    assert finished[0][0] == "partial"
    assert states[-1]["items"][0]["status"] == "failed"
    assert states[-1]["items"][1]["status"] == "succeeded"
    assert "render failure" in states[-1]["items"][0]["error"]


def test_run_stops_before_processing_when_cancelled(tmp_path: Path) -> None:
    service = BatchGenerationService(renderer=object())
    event = threading.Event()
    event.set()
    callbacks = _callbacks()
    states, logs, progress, finished, on_state, on_log, on_progress, on_finished = callbacks
    service._run(
        _state(tmp_path), [0, 1], [], None, None, {}, event,
        on_state, on_log, on_progress, on_finished, logging.getLogger("batch-test"),
    )
    assert finished[0][0] == "cancelled"
    assert all(item["status"] == "pending" for item in states[-1]["items"])
