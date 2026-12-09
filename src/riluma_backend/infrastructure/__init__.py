"""Adaptadores concretos para bibliotecas, procesos, cachés y archivos."""
from .adapters import (
    FasterWhisperAdapter,
    FfmpegMediaProbeAdapter,
    LegacyRenderAdapter,
    LegacyScenePlanningAdapter,
    LocalClipSemanticAdapter,
    LocalProjectWorkspaceAdapter,
)
from .cache_store import JsonCacheStore, semantic_cache_store, technical_cache_store
from .json_project_repository import JsonProjectRepository, ProjectMigrationResult
from .json_job_repository import JobRepositoryError, JsonJobRepository
from .project_migrations import CURRENT_SCHEMA_VERSION, migrate_project_payload
from .resource_gate import OperationCancelled, ResourceGate

__all__ = [
    "FasterWhisperAdapter",
    "FfmpegMediaProbeAdapter",
    "JsonCacheStore",
    "JsonProjectRepository",
    "JsonJobRepository",
    "JobRepositoryError",
    "ProjectMigrationResult",
    "CURRENT_SCHEMA_VERSION",
    "migrate_project_payload",
    "LegacyRenderAdapter",
    "LegacyScenePlanningAdapter",
    "LocalClipSemanticAdapter",
    "LocalProjectWorkspaceAdapter",
    "OperationCancelled",
    "ResourceGate",
    "semantic_cache_store",
    "technical_cache_store",
]
