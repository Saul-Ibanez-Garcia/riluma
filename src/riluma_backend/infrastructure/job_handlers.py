"""Manejadores de trabajos serializables para el runtime local de Riluma."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from ..application.job_orchestrator import JobContext, JobOrchestrator
from ..domain.models import RenderRequest, TranscriptionSettings
from ..domain.scene_models import SceneAnalysisCommand


def register_runtime_job_handlers(jobs: JobOrchestrator, runtime: Any) -> None:
    """Registra operaciones backend sin persistir credenciales ni objetos Python."""
    handlers = {
        "probe_media": lambda payload, context: _probe_media(runtime, payload, context),
        "transcribe_narration": lambda payload, context: _transcribe(runtime, payload, context),
        "analyze_semantic_montage": lambda payload, context: _analyze_semantic(runtime, payload, context),
        "render_project": lambda payload, context: _render_project(runtime, payload, context),
        "plan_scene_montage": lambda payload, context: _plan_scenes(runtime, payload, context),
        "save_project": lambda payload, context: _save_project(runtime, payload, context),
        "load_project": lambda payload, context: _load_project(runtime, payload, context),
    }
    for kind, handler in handlers.items():
        jobs.register_handler(kind, handler)


def _probe_media(runtime: Any, payload: Mapping[str, Any], context: JobContext) -> dict[str, Any]:
    context.check_cancelled()
    metadata = runtime.probe_media.execute(payload["path"], payload.get("preferred_stream"))
    return {
        "path": str(metadata.path),
        "duration_seconds": metadata.duration_seconds,
        "stream_types": sorted(metadata.stream_types),
    }


def _transcribe(runtime: Any, payload: Mapping[str, Any], context: JobContext) -> list[dict[str, Any]]:
    settings = TranscriptionSettings(**dict(payload.get("settings", {})))
    words = runtime.transcribe_narration.execute(
        payload["audio_path"], settings, context.log, context.cancel_event,
    )
    context.report_progress(100, "Transcripción completada.")
    return [word.to_mapping() for word in words]


def _analyze_semantic(runtime: Any, payload: Mapping[str, Any], context: JobContext) -> list[dict[str, Any]]:
    return runtime.analyze_semantic_montage.execute(
        list(payload.get("sources", [])), list(payload.get("words", [])),
        float(payload["target_duration"]), str(payload.get("context", "")),
        payload["model_path"], context.log, context.cancel_event,
    )


def _render_project(runtime: Any, payload: Mapping[str, Any], context: JobContext) -> str:
    request = RenderRequest(
        audio_path=Path(payload["audio_path"]),
        clips=tuple(Path(item) for item in payload.get("clips", [])),
        output_path=Path(payload["output_path"]),
        settings=dict(payload.get("settings", {})),
        music_path=Path(payload["music_path"]) if payload.get("music_path") else None,
        closing_video_path=Path(payload["closing_video_path"]) if payload.get("closing_video_path") else None,
    )
    result = runtime.render_project.execute(
        request, context.log, context.cancel_event, context.report_progress,
    )
    return str(result)


def _plan_scenes(runtime: Any, payload: Mapping[str, Any], context: JobContext) -> Mapping[str, Any]:
    command = SceneAnalysisCommand(
        audio_path=Path(payload["audio_path"]),
        clips=tuple(Path(item) for item in payload.get("clips", [])),
        model_path=Path(payload["model_path"]),
        context=str(payload.get("context", "")),
        shot_duration=float(payload.get("shot_duration", 4.0)),
        framing=str(payload.get("framing", "Rellenar y recortar")),
        width=int(payload.get("width", 1080)), height=int(payload.get("height", 1920)),
        trim_ranges=dict(payload.get("trim_ranges", {})),
        closing_video=Path(payload["closing_video"]) if payload.get("closing_video") else None,
        whisper_model=str(payload.get("whisper_model", "medium")),
        whisper_language=str(payload.get("whisper_language", "es")),
        whisper_prompt=str(payload.get("whisper_prompt", "")),
        whisper_accuracy=str(payload.get("whisper_accuracy", "balanced")),
    )
    return runtime.plan_scene_montage.execute(command, context.log, context.cancel_event)


def _save_project(runtime: Any, payload: Mapping[str, Any], context: JobContext) -> str:
    context.check_cancelled()
    return str(runtime.save_project_payload.execute(payload["destination"], payload["document"]))


def _load_project(runtime: Any, payload: Mapping[str, Any], context: JobContext) -> Mapping[str, Any]:
    context.check_cancelled()
    return runtime.load_project_document.execute(payload["source"])
