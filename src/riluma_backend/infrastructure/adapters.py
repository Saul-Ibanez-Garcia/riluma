"""Adaptadores que conectan los contratos con los motores existentes de Riluma."""
from __future__ import annotations

from pathlib import Path
from threading import Event
from typing import Any, Callable

from ..application.ports import (
    MediaProbePort, RenderingPort, ProjectWorkspacePort, ScenePlanningPort,
    SemanticAnalysisPort, TranscriptionPort,
)
from ..domain.scene_models import SceneAnalysisCommand
from ..domain.models import (
    MediaMetadata, RenderRequest, TranscriptWord,
    TranscriptionSettings,
)
from .resource_gate import ResourceGate


class FfmpegMediaProbeAdapter(MediaProbePort):
    def __init__(self, resource_gate: ResourceGate | None = None) -> None:
        self._gate = resource_gate or ResourceGate()

    def probe(self, path: Path, preferred_stream: str | None = None) -> MediaMetadata:
        from media_runtime import probe_media

        with self._gate.slot("probe"):
            duration, stream_types = probe_media(path, preferred_stream)
        return MediaMetadata(Path(path), duration, frozenset(stream_types))


class FasterWhisperAdapter(TranscriptionPort):
    def __init__(self, resource_gate: ResourceGate | None = None) -> None:
        self._gate = resource_gate or ResourceGate()

    def transcribe(
        self, audio_path: Path, settings: TranscriptionSettings, on_log: Callable[[str], None],
        cancel_event: Event | None = None,
    ) -> tuple[TranscriptWord, ...]:
        from transcription import transcribe_words

        with self._gate.slot("whisper", cancel_event):
            raw_words = transcribe_words(
                audio_path, on_log, cancel_event,
                model_size=settings.model_size, language=settings.language,
                prompt=settings.prompt, accuracy=settings.accuracy,
            )
        return tuple(TranscriptWord.from_mapping(item) for item in raw_words)


class LocalClipSemanticAdapter(SemanticAnalysisPort):
    def __init__(self, resource_gate: ResourceGate | None = None) -> None:
        self._gate = resource_gate or ResourceGate()

    def score_sources(
        self, sources: list[dict[str, Any]], words: list[dict[str, Any]],
        target_duration: float, context: str, model_path: Path,
        on_log: Callable[[str], None], cancel_event: Event | None = None,
    ) -> list[dict[str, Any]]:
        from semantic_montage import score_sources

        with self._gate.slot("clip", cancel_event):
            # score_sources() actualiza las fuentes por mutación y devuelve segmentos.
            return score_sources(
                sources, words, target_duration, context, str(model_path), on_log,
                cancel_event,
            )


class LegacyRenderAdapter(RenderingPort):
    def __init__(self, resource_gate: ResourceGate | None = None) -> None:
        self._gate = resource_gate or ResourceGate()

    def render(
        self, request: RenderRequest, on_log: Callable[[str], None],
        cancel_event: Event | None = None,
        progress: Callable[[int, str], None] | None = None,
    ) -> Path:
        from reel_core import build_reel

        with self._gate.slot("render", cancel_event):
            build_reel(
                str(request.audio_path), [str(item) for item in request.clips],
                str(request.music_path) if request.music_path else "",
                str(request.output_path), dict(request.settings), on_log, cancel_event,
                closing_video=str(request.closing_video_path) if request.closing_video_path else None,
                progress_callback=progress,
            )
        return request.output_path


class LegacyScenePlanningAdapter(ScenePlanningPort):
    """Puente temporal hacia el director legacy sin filtrar esa dependencia al caso de uso."""

    def analyze(
        self, request: SceneAnalysisCommand, on_log: Callable[[str], None],
        cancel_event: Event | None = None,
    ) -> dict[str, Any]:
        from scene_director import analyze_scene_plan
        import reel_core

        return analyze_scene_plan(
            reel_core, str(request.audio_path), [str(item) for item in request.clips],
            str(request.model_path), request.context, request.shot_duration,
            request.framing, request.width, request.height,
            {key: dict(value) for key, value in request.trim_ranges.items()},
            on_log, cancel_event,
            closing_video=str(request.closing_video) if request.closing_video else "",
            whisper_model=request.whisper_model,
            whisper_language=request.whisper_language,
            whisper_prompt=request.whisper_prompt,
            whisper_accuracy=request.whisper_accuracy,
        )


class LocalProjectWorkspaceAdapter(ProjectWorkspacePort):
    """Adaptador de sistema de archivos para estructura, recursos y carpetas."""

    def ensure_structure(self, project_dir: Path) -> Path:
        module = self._resolve_functions()
        return module["ensure_project_structure"](project_dir)

    def create(self, root_dir: Path, name: str) -> tuple[Path, str, Path]:
        module = self._resolve_functions()
        safe_name = module["sanitize_project_name"](name)
        directory = module["create_project_workspace"](root_dir, safe_name)
        return directory, safe_name, module["project_output_path"](directory, safe_name)

    def create_unique(self, root_dir: Path, name: str) -> tuple[Path, str]:
        module = self._resolve_functions()
        return module["create_unique_project_workspace"](root_dir, name)

    def output_path(self, project_dir: Path, name: str) -> Path:
        return self._resolve_functions()["project_output_path"](project_dir, name)

    def import_asset(self, project_dir: Path, source: Path, category: str) -> Path:
        return self._resolve_functions()["copy_project_asset"](project_dir, source, category)

    def sanitize_name(self, name: str) -> str:
        return self._resolve_functions()["sanitize_project_name"](name)

    @staticmethod
    def is_file(path: str | Path) -> bool:
        return Path(path).expanduser().is_file()

    @staticmethod
    def is_managed_workspace(candidate: Path, projects_root: Path) -> bool:
        return candidate.is_dir() and candidate.parent == projects_root

    @staticmethod
    def _resolve_functions() -> dict[str, Any]:
        try:
            import project_workspace as module
        except ImportError:
            from ... import project_workspace as module
        return {
            "copy_project_asset": module.copy_project_asset,
            "create_project_workspace": module.create_project_workspace,
            "create_unique_project_workspace": module.create_unique_project_workspace,
            "ensure_project_structure": module.ensure_project_structure,
            "project_output_path": module.project_output_path,
            "sanitize_project_name": module.sanitize_project_name,
        }


