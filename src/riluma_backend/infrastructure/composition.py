"""Raíz de composición: conecta casos de uso, adaptadores y trabajos persistentes."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ..application.use_cases import (
    AnalyzeSemanticMontage, LoadProject,
    LoadProjectDocument, PlanSceneMontage, ProbeMedia, RenderProject, SaveProject,
    SaveProjectPayload, TranscribeNarration,
)
from ..application.job_orchestrator import JobOrchestrator
from .adapters import (
    FasterWhisperAdapter, FfmpegMediaProbeAdapter,
    LegacyRenderAdapter, LegacyScenePlanningAdapter, LocalClipSemanticAdapter,
)
from .json_job_repository import JsonJobRepository
from .json_project_repository import JsonProjectRepository
from .job_handlers import register_runtime_job_handlers
from .resource_gate import ResourceGate


@dataclass(frozen=True, slots=True)
class BackendRuntime:
    probe_media: ProbeMedia
    transcribe_narration: TranscribeNarration
    analyze_semantic_montage: AnalyzeSemanticMontage
    render_project: RenderProject
    save_project: SaveProject
    load_project: LoadProject
    save_project_payload: SaveProjectPayload
    load_project_document: LoadProjectDocument
    plan_scene_montage: PlanSceneMontage
    resource_gate: ResourceGate
    jobs: JobOrchestrator

    def shutdown(self, *, wait: bool = True, cancel_pending: bool = False) -> None:
        self.jobs.shutdown(wait=wait, cancel_pending=cancel_pending)


def default_job_store_path() -> Path:
    state_root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    return state_root / "riluma" / "backend_jobs.json"


def build_backend_runtime(
    job_store_path: str | Path | None = None,
    *,
    max_job_workers: int = 2,
) -> BackendRuntime:
    """Construye servicios desacoplados y registra trabajos locales recuperables."""
    gate = ResourceGate({"whisper": 1, "clip": 1, "render": 2, "probe": 4})
    repository = JsonProjectRepository()
    jobs_repository = JsonJobRepository(job_store_path or default_job_store_path())
    jobs = JobOrchestrator(jobs_repository, max_workers=max_job_workers)
    runtime = BackendRuntime(
        probe_media=ProbeMedia(FfmpegMediaProbeAdapter(gate)),
        transcribe_narration=TranscribeNarration(FasterWhisperAdapter(gate)),
        analyze_semantic_montage=AnalyzeSemanticMontage(LocalClipSemanticAdapter(gate)),
        render_project=RenderProject(LegacyRenderAdapter(gate)),
        save_project=SaveProject(repository),
        load_project=LoadProject(repository),
        save_project_payload=SaveProjectPayload(repository),
        load_project_document=LoadProjectDocument(repository),
        plan_scene_montage=PlanSceneMontage(LegacyScenePlanningAdapter()),
        resource_gate=gate,
        jobs=jobs,
    )
    register_runtime_job_handlers(jobs, runtime)
    return runtime
