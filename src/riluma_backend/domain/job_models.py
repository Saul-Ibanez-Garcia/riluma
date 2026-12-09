"""Modelos puros para el ciclo de vida de trabajos backend."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Mapping


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def terminal(self) -> bool:
        return self in {self.SUCCEEDED, self.FAILED, self.CANCELLED}


@dataclass(frozen=True, slots=True)
class JobRecord:
    job_id: str
    kind: str
    payload: Mapping[str, Any]
    status: JobStatus = JobStatus.PENDING
    priority: int = 0
    created_at: str = ""
    updated_at: str = ""
    started_at: str = ""
    finished_at: str = ""
    attempts: int = 0
    progress: int = 0
    message: str = "En cola."
    error: str = ""
    result: Any = None
    cancel_requested: bool = False

    def __post_init__(self) -> None:
        if not str(self.job_id).strip():
            raise ValueError("El trabajo requiere un identificador.")
        if not str(self.kind).strip():
            raise ValueError("El trabajo requiere un tipo.")
        if not isinstance(self.payload, Mapping):
            raise ValueError("El payload del trabajo debe ser un mapa.")
        if type(self.priority) is not int:
            raise ValueError("La prioridad del trabajo debe ser un entero.")
        if self.attempts < 0:
            raise ValueError("Los intentos no pueden ser negativos.")
        if not 0 <= self.progress <= 100:
            raise ValueError("El progreso debe estar entre 0 y 100.")
        object.__setattr__(self, "job_id", str(self.job_id).strip())
        object.__setattr__(self, "kind", str(self.kind).strip())
        object.__setattr__(self, "payload", dict(self.payload))
        object.__setattr__(self, "status", JobStatus(self.status))
        object.__setattr__(self, "message", str(self.message or "")[:1000])
        object.__setattr__(self, "error", str(self.error or "")[:4000])

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["status"] = self.status.value
        return value

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "JobRecord":
        return cls(
            job_id=str(value["job_id"]),
            kind=str(value["kind"]),
            payload=value.get("payload", {}),
            status=JobStatus(value.get("status", JobStatus.PENDING.value)),
            priority=int(value.get("priority", 0)),
            created_at=str(value.get("created_at", "")),
            updated_at=str(value.get("updated_at", "")),
            started_at=str(value.get("started_at", "")),
            finished_at=str(value.get("finished_at", "")),
            attempts=int(value.get("attempts", 0)),
            progress=int(value.get("progress", 0)),
            message=str(value.get("message", "")),
            error=str(value.get("error", "")),
            result=value.get("result"),
            cancel_requested=bool(value.get("cancel_requested", False)),
        )
