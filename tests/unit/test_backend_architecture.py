from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from riluma_backend import build_backend_runtime
from riluma_backend.application.use_cases import (
    ProbeMedia, RenderProject, TranscribeNarration,
)
from riluma_backend.domain.models import MediaMetadata, RenderRequest, TranscriptWord, TranscriptionSettings
from riluma_backend.infrastructure.resource_gate import OperationCancelled, ResourceGate


class FakeProbe:
    def probe(self, path: Path, preferred_stream=None):
        return MediaMetadata(path, 4.0, frozenset({"audio", "video"}))


class FakeTranscriber:
    def transcribe(self, audio_path, settings, on_log, cancel_event=None):
        return (TranscriptWord(0.0, 0.4, "hola"),)


class FakeRenderer:
    def render(self, request, on_log, cancel_event=None, progress=None):
        return request.output_path


def test_probe_media_use_case_delegates_to_port(tmp_path: Path) -> None:
    result = ProbeMedia(FakeProbe()).execute(tmp_path / "clip.mp4")
    assert result.duration_seconds == 4.0
    assert result.has_video


def test_transcription_use_case_returns_domain_words() -> None:
    result = TranscribeNarration(FakeTranscriber()).execute(
        "voice.wav", TranscriptionSettings(), lambda _message: None,
    )
    assert result == (TranscriptWord(0.0, 0.4, "hola"),)


def test_transcription_use_case_rejects_empty_result() -> None:
    class Empty:
        def transcribe(self, *_args, **_kwargs):
            return ()

    with pytest.raises(RuntimeError, match="no produjo palabras"):
        TranscribeNarration(Empty()).execute("voice.wav", TranscriptionSettings(), lambda _message: None)


def test_render_use_case_delegates_without_knowing_ffmpeg() -> None:
    request = RenderRequest(Path("voice.wav"), (Path("clip.mp4"),), Path("result.mp4"))
    assert RenderProject(FakeRenderer()).execute(request, lambda _message: None) == Path("result.mp4")


def test_resource_gate_never_exceeds_configured_concurrency() -> None:
    gate = ResourceGate({"whisper": 1}, poll_seconds=0.005)
    started = threading.Barrier(6)

    def work():
        started.wait(timeout=2)
        with gate.slot("whisper"):
            time.sleep(0.025)

    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = [executor.submit(work) for _ in range(6)]
        for future in futures:
            future.result(timeout=3)

    snapshot = gate.snapshot()["whisper"]
    assert snapshot["max_observed"] == 1
    assert snapshot["active"] == 0


def test_resource_gate_cancels_while_waiting_for_slot() -> None:
    gate = ResourceGate({"clip": 1}, poll_seconds=0.01)
    cancel = threading.Event()
    entered = threading.Event()

    def waiting_worker():
        with gate.slot("clip"):
            entered.set()
            time.sleep(0.2)

    worker = threading.Thread(target=waiting_worker)
    worker.start()
    assert entered.wait(timeout=1)
    cancel.set()
    with pytest.raises(OperationCancelled):
        with gate.slot("clip", cancel):
            pass
    worker.join(timeout=1)
    assert not worker.is_alive()


def test_default_runtime_uses_shared_gate_and_wires_all_use_cases() -> None:
    runtime = build_backend_runtime()
    assert runtime.probe_media is not None
    assert runtime.transcribe_narration is not None
    assert runtime.analyze_semantic_montage is not None
    assert runtime.render_project is not None
    assert runtime.save_project is not None
    assert runtime.load_project is not None
    assert runtime.resource_gate.snapshot()["whisper"]["limit"] == 1


def test_runtime_exposes_scene_planning_use_case() -> None:
    from riluma_backend import build_backend_runtime

    runtime = build_backend_runtime()

    assert callable(runtime.plan_scene_montage.execute)


