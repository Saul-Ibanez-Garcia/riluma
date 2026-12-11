"""Contratos que definen las dependencias externas de los casos de uso."""
from __future__ import annotations

from pathlib import Path
from threading import Event
from typing import Any, Callable, Mapping, Protocol, Sequence

from ..domain.models import (
    MediaMetadata,
    RenderRequest,
    TranscriptWord,
    TranscriptionSettings,
)
from ..domain.scene_models import SceneAnalysisCommand

LogCallback = Callable[[str], None]
ProgressCallback = Callable[[int, str], None]


class MediaProbePort(Protocol):
    def probe(self, path: Path, preferred_stream: str | None = None) -> MediaMetadata: ...


class TranscriptionPort(Protocol):
    def transcribe(
        self, audio_path: Path, settings: TranscriptionSettings, on_log: LogCallback,
        cancel_event: Event | None = None,
    ) -> Sequence[TranscriptWord]: ...


class SemanticAnalysisPort(Protocol):
    def score_sources(
        self, sources: list[dict[str, Any]], words: list[dict[str, Any]],
        target_duration: float, context: str, model_path: Path, on_log: LogCallback,
        cancel_event: Event | None = None,
    ) -> list[dict[str, Any]]: ...


class RenderingPort(Protocol):
    def render(
        self, request: RenderRequest, on_log: LogCallback,
        cancel_event: Event | None = None, progress: ProgressCallback | None = None,
    ) -> Path: ...


class ScenePlanningPort(Protocol):
    def analyze(
        self, request: SceneAnalysisCommand, on_log: LogCallback,
        cancel_event: Event | None = None,
    ) -> Mapping[str, Any]: ...


class ProjectWorkspacePort(Protocol):
    def ensure_structure(self, project_dir: Path) -> Path: ...
    def create(self, root_dir: Path, name: str) -> tuple[Path, str, Path]: ...
    def create_unique(self, root_dir: Path, name: str) -> tuple[Path, str]: ...
    def output_path(self, project_dir: Path, name: str) -> Path: ...
    def import_asset(self, project_dir: Path, source: Path, category: str) -> Path: ...
    def sanitize_name(self, name: str) -> str: ...
    def is_file(self, path: str | Path) -> bool: ...
    def is_managed_workspace(self, candidate: Path, projects_root: Path) -> bool: ...


class ProjectRepositoryPort(Protocol):
    def save(self, destination: Path, payload: Mapping[str, Any]) -> Path: ...
    def load(self, source: Path) -> Mapping[str, Any]: ...

class TimelineRenderRuntimePort(Protocol):
    """Puerto para ejecución multimedia, análisis de fuentes y verificación de salida."""

    def find_ffmpeg(self) -> str | None: ...
    def probe_media(
        self, path: str | Path, preferred_stream: str | None = None,
    ) -> tuple[float, set[str]]: ...
    def run(
        self, command: Sequence[str], on_log: LogCallback,
        cancel_event: Event | None = None,
        progress_callback: ProgressCallback | None = None,
        progress_duration: float | None = None,
        progress_start: float = 0.0,
        progress_end: float = 100.0,
    ) -> str: ...

