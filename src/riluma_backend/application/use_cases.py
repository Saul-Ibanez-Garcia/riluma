"""Orquestación de negocio independiente de librerías y procesos externos."""
from __future__ import annotations

from pathlib import Path
from threading import Event
from typing import Any, Callable, Mapping

from ..domain.models import (
    MediaMetadata, ProjectSnapshot, RenderRequest,
    TranscriptWord, TranscriptionSettings,
)
from ..domain.scene_models import SceneAnalysisCommand
from .ports import (
    MediaProbePort, ProjectRepositoryPort, RenderingPort, ScenePlanningPort,
    SemanticAnalysisPort, TranscriptionPort,
)


class ProbeMedia:
    def __init__(self, media_probe: MediaProbePort) -> None:
        self._media_probe = media_probe

    def execute(self, path: str | Path, preferred_stream: str | None = None) -> MediaMetadata:
        return self._media_probe.probe(Path(path).expanduser(), preferred_stream)


class TranscribeNarration:
    def __init__(self, transcription: TranscriptionPort) -> None:
        self._transcription = transcription

    def execute(
        self, audio_path: str | Path, settings: TranscriptionSettings,
        on_log: Callable[[str], None], cancel_event: Event | None = None,
    ) -> tuple[TranscriptWord, ...]:
        words = self._transcription.transcribe(
            Path(audio_path).expanduser(), settings, on_log, cancel_event,
        )
        result = tuple(words)
        if not result:
            raise RuntimeError("La transcripción no produjo palabras temporizadas.")
        return result


class AnalyzeSemanticMontage:
    def __init__(self, semantic_analysis: SemanticAnalysisPort) -> None:
        self._semantic_analysis = semantic_analysis

    def execute(
        self, sources: list[dict[str, Any]], words: list[dict[str, Any]],
        target_duration: float, context: str, model_path: str | Path,
        on_log: Callable[[str], None], cancel_event: Event | None = None,
    ) -> list[dict[str, Any]]:
        if not sources:
            raise ValueError("No hay fuentes para analizar.")
        return self._semantic_analysis.score_sources(
            sources, words, target_duration, context, Path(model_path).expanduser(),
            on_log, cancel_event,
        )


class RenderProject:
    def __init__(self, renderer: RenderingPort) -> None:
        self._renderer = renderer

    def execute(
        self, request: RenderRequest, on_log: Callable[[str], None],
        cancel_event: Event | None = None,
        progress: Callable[[int, str], None] | None = None,
    ) -> Path:
        return self._renderer.render(request, on_log, cancel_event, progress)


class SaveProject:
    def __init__(self, repository: ProjectRepositoryPort) -> None:
        self._repository = repository

    def execute(self, destination: str | Path, snapshot: ProjectSnapshot) -> Path:
        return self._repository.save(Path(destination).expanduser(), snapshot.to_payload())


class LoadProject:
    def __init__(self, repository: ProjectRepositoryPort) -> None:
        self._repository = repository

    def execute(self, source: str | Path) -> Mapping[str, Any]:
        return self._repository.load(Path(source).expanduser())


class PlanSceneMontage:
    """Ejecuta el análisis narrativo sin acoplar el caso de uso a CLIP/Whisper."""

    def __init__(self, planner: ScenePlanningPort) -> None:
        self._planner = planner

    def execute(
        self, request: SceneAnalysisCommand, on_log: Callable[[str], None],
        cancel_event: Event | None = None,
    ) -> Mapping[str, Any]:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("La planificación de escenas fue cancelada.")
        report = self._planner.analyze(request, on_log, cancel_event)
        if not isinstance(report, Mapping):
            raise RuntimeError("El director de escenas devolvió un informe inválido.")
        scenes = report.get("scenes", [])
        if not isinstance(scenes, list):
            raise RuntimeError("El director de escenas no devolvió una lista de escenas.")
        return dict(report)


class SaveProjectPayload:
    """Persiste payloads normalizados sin obligar a reconstruir una fachada legacy."""

    def __init__(self, repository: ProjectRepositoryPort) -> None:
        self._repository = repository

    def execute(self, destination: str | Path, payload: Mapping[str, Any]) -> Path:
        return self._repository.save(Path(destination).expanduser(), payload)


class LoadProjectDocument:
    """Carga un documento desde el puerto de repositorio."""

    def __init__(self, repository: ProjectRepositoryPort) -> None:
        self._repository = repository

    def execute(self, source: str | Path) -> Mapping[str, Any]:
        return self._repository.load(Path(source).expanduser())


