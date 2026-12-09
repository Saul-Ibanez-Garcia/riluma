from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from riluma_backend.application.job_orchestrator import JobOrchestrator
from riluma_backend.domain.models import MediaMetadata, TranscriptWord
from riluma_backend.infrastructure import job_handlers


class Context:
    def __init__(self):
        self.logs = []
        self.progress = []
        self.cancel_event = object()
        self.checked = 0
    def check_cancelled(self):
        self.checked += 1
    def log(self, message):
        self.logs.append(message)
    def report_progress(self, value, message):
        self.progress.append((value, message))


class Executable:
    def __init__(self, result=None):
        self.result = result
        self.calls = []
    def execute(self, *args):
        self.calls.append(args)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_probe_and_transcribe_handlers_map_domain_results():
    context = Context()
    probe = Executable(MediaMetadata(Path("a.mp4"), 2.5, frozenset({"video", "audio"})))
    transcription = Executable([TranscriptWord(0.0, 0.4, "hola")])
    runtime = SimpleNamespace(probe_media=probe, transcribe_narration=transcription)
    assert job_handlers._probe_media(runtime, {"path": "a.mp4", "preferred_stream": "video"}, context) == {
        "path": "a.mp4", "duration_seconds": 2.5, "stream_types": ["audio", "video"],
    }
    result = job_handlers._transcribe(runtime, {"audio_path": "voice.wav", "settings": {"language": "es"}}, context)
    assert result == [{"start": 0.0, "end": 0.4, "word": "hola"}]
    assert context.progress[-1] == (100, "Transcripción completada.")


def test_semantic_handler_normalizes_optional_payload_fields():
    context = Context()
    adapter = Executable([{"clip": "a.mp4", "score": 0.9}])
    runtime = SimpleNamespace(analyze_semantic_montage=adapter)
    result = job_handlers._analyze_semantic(runtime, {
        "sources": [{"path": "a"}], "words": [{"word": "hola"}],
        "target_duration": "10", "model_path": "/models/clip",
    }, context)
    assert result == [{"clip": "a.mp4", "score": 0.9}]
    assert adapter.calls[0][2] == 10.0
    assert adapter.calls[0][3] == ""


def test_render_handler_converts_paths_and_optional_assets():
    context = Context()
    adapter = Executable(Path("/tmp/out.mp4"))
    runtime = SimpleNamespace(render_project=adapter)
    result = job_handlers._render_project(runtime, {
        "audio_path": "/tmp/audio.wav", "clips": ["a.mp4", "b.mp4"],
        "output_path": "/tmp/out.mp4", "settings": {}, "music_path": "music.wav",
    }, context)
    request = adapter.calls[0][0]
    assert request.audio_path == Path("/tmp/audio.wav")
    assert request.clips == (Path("a.mp4"), Path("b.mp4"))
    assert request.closing_video_path is None
    assert result == "/tmp/out.mp4"


def test_scene_plan_handler_builds_domain_command():
    context = Context()
    adapter = Executable({"scenes": []})
    runtime = SimpleNamespace(plan_scene_montage=adapter)
    result = job_handlers._plan_scenes(runtime, {
        "audio_path": "audio.wav", "clips": ["one.mp4"], "model_path": "clip-model",
        "shot_duration": 5.5, "width": 720, "height": 1280,
    }, context)
    request = adapter.calls[0][0]
    assert request.audio_path == Path("audio.wav")
    assert request.shot_duration == 5.5
    assert request.width == 720
    assert request.whisper_model == "medium"
    assert result == {"scenes": []}


def test_project_handlers_call_runtime_save_and_load_ports():
    context = Context()
    save = Executable(Path("project.riluma.json"))
    load = Executable({"project_name": "Demo"})
    runtime = SimpleNamespace(save_project_payload=save, load_project_document=load)
    assert job_handlers._save_project(runtime, {"destination": "project.riluma.json", "document": {}}, context).endswith("project.riluma.json")
    assert job_handlers._load_project(runtime, {"source": "project.riluma.json"}, context) == {"project_name": "Demo"}
    assert context.checked == 2


def test_handler_registration_registers_all_supported_jobs(tmp_path: Path):
    from riluma_backend.infrastructure.composition import build_backend_runtime
    runtime = build_backend_runtime(tmp_path / "jobs.json")
    try:
        assert {
            "probe_media", "transcribe_narration", "analyze_semantic_montage",
            "render_project", "plan_scene_montage", "save_project", "load_project",
        }.issubset(runtime.jobs._handlers)
    finally:
        runtime.shutdown()
