"""Repositorio JSON atómico para trabajos y recuperación tras reinicios."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from ..application.job_orchestrator import JobStorePort
from ..domain.job_models import JobRecord
from .json_project_repository import atomic_write_json


class JobRepositoryError(ValueError):
    """El almacén de trabajos no se puede leer o validar."""


class JsonJobRepository(JobStorePort):
    SCHEMA_VERSION = 1

    def __init__(self, path: str | Path, *, max_records: int = 2000) -> None:
        self.path = Path(path).expanduser()
        if max_records < 1:
            raise ValueError("max_records debe ser al menos 1.")
        self.max_records = int(max_records)
        self._lock = threading.RLock()

    def save(self, record: JobRecord) -> None:
        with self._lock:
            records = {item.job_id: item for item in self._read_all()}
            records[record.job_id] = record
            ordered = sorted(records.values(), key=lambda item: (item.created_at, item.job_id))
            while len(ordered) > self.max_records:
                removable = next((item for item in ordered if item.status.terminal), None)
                if removable is None:
                    break
                ordered.remove(removable)
            payload = {
                "schema_version": self.SCHEMA_VERSION,
                "jobs": [item.to_dict() for item in ordered],
            }
            try:
                atomic_write_json(self.path, payload)
            except Exception as exc:
                raise JobRepositoryError(f"No se pudo persistir el trabajo {record.job_id}: {exc}") from exc

    def load_all(self) -> tuple[JobRecord, ...]:
        with self._lock:
            return tuple(self._read_all())

    def _read_all(self) -> list[JobRecord]:
        if not self.path.is_file():
            return []
        try:
            payload: Any = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise JobRepositoryError(f"No se pudo leer el almacén de trabajos {self.path}: {exc}") from exc
        if not isinstance(payload, dict) or payload.get("schema_version") != self.SCHEMA_VERSION:
            raise JobRepositoryError("La versión del almacén de trabajos no es compatible.")
        jobs = payload.get("jobs")
        if not isinstance(jobs, list):
            raise JobRepositoryError("El almacén de trabajos debe contener una lista.")
        try:
            return [JobRecord.from_dict(item) for item in jobs if isinstance(item, dict)]
        except (KeyError, TypeError, ValueError) as exc:
            raise JobRepositoryError(f"El almacén contiene un trabajo inválido: {exc}") from exc
