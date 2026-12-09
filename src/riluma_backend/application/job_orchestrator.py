"""Orquestación concurrente y recuperable de trabajos backend."""
from __future__ import annotations

import json
import math
import queue
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

from ..domain.job_models import JobRecord, JobStatus


class JobStorePort(Protocol):
    def save(self, record: JobRecord) -> None: ...
    def load_all(self) -> tuple[JobRecord, ...]: ...


class JobCancelled(RuntimeError):
    """Señala que el trabajo recibió una solicitud de cancelación."""


class JobHandlerNotRegistered(LookupError):
    """No hay un manejador registrado para el tipo de trabajo solicitado."""


@dataclass(frozen=True, slots=True)
class JobEvent:
    record: JobRecord
    event: str
    detail: str = ""


class JobContext:
    def __init__(
        self,
        cancel_event: threading.Event,
        report: Callable[[int, str], None],
        log: Callable[[str], None],
    ) -> None:
        self._cancel_event = cancel_event
        self._report = report
        self._log = log

    @property
    def cancel_event(self) -> threading.Event:
        return self._cancel_event

    def check_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise JobCancelled("Trabajo cancelado.")

    def report_progress(self, value: int, message: str = "") -> None:
        self.check_cancelled()
        self._report(max(0, min(100, int(value))), str(message or ""))

    def log(self, message: str) -> None:
        self.check_cancelled()
        self._log(str(message or ""))


JobHandler = Callable[[Mapping[str, Any], JobContext], Any]
JobListener = Callable[[JobEvent], None]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _contains_sensitive_key(value: Any) -> bool:
    sensitive = {"api_key", "apikey", "access_token", "refresh_token", "password", "secret", "authorization"}
    if isinstance(value, Mapping):
        for key, item in value.items():
            normalized = str(key).strip().lower().replace("-", "_")
            if normalized in sensitive or _contains_sensitive_key(item):
                return True
    elif isinstance(value, (list, tuple)):
        return any(_contains_sensitive_key(item) for item in value)
    return False


def _serializable_result(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else repr(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _serializable_result(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serializable_result(item) for item in value]
    return repr(value)[:2000]


class JobOrchestrator:
    """Cola priorizada con persistencia, cancelación, progreso y recuperación.

    Los payloads persistidos deben contener únicamente datos serializables y no
    secretos. Las credenciales deben resolverse dentro del manejador mediante
    el almacén seguro de credenciales del entorno.
    """

    def __init__(
        self,
        repository: JobStorePort,
        *,
        max_workers: int = 2,
        auto_start: bool = True,
        listener: JobListener | None = None,
    ) -> None:
        if max_workers < 1:
            raise ValueError("Se requiere al menos un trabajador.")
        self._repository = repository
        self._max_workers = int(max_workers)
        self._auto_start = bool(auto_start)
        self._lock = threading.RLock()
        self._handlers: dict[str, JobHandler] = {}
        self._records = {record.job_id: record for record in repository.load_all()}
        self._queue: queue.PriorityQueue[tuple[int, int, str | None]] = queue.PriorityQueue()
        self._queued: set[str] = set()
        self._sequence = 0
        self._workers: list[threading.Thread] = []
        self._active_cancel: dict[str, threading.Event] = {}
        self._done: dict[str, threading.Event] = {}
        self._listeners: list[JobListener] = [listener] if listener else []
        self._started = False
        self._stopping = False
        self._recover_interrupted()

    def register_handler(self, kind: str, handler: JobHandler) -> None:
        normalized = str(kind or "").strip()
        if not normalized or not callable(handler):
            raise ValueError("El manejador necesita un tipo y una función válida.")
        with self._lock:
            if self._stopping:
                raise RuntimeError("El orquestador está cerrándose.")
            self._handlers[normalized] = handler
            if self._started:
                self._enqueue_matching_pending(normalized)

    def subscribe(self, listener: JobListener) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(listener)
        def unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)
        return unsubscribe

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._stopping = False
            self._started = True
            for index in range(self._max_workers):
                worker = threading.Thread(
                    target=self._worker_loop, name=f"RilumaJobWorker-{index + 1}", daemon=True,
                )
                self._workers.append(worker)
                worker.start()
            self._enqueue_registered_pending()

    def submit(self, kind: str, payload: Mapping[str, Any], *, priority: int = 0) -> JobRecord:
        normalized_kind = str(kind or "").strip()
        if not normalized_kind:
            raise ValueError("El tipo de trabajo no puede estar vacío.")
        if not isinstance(payload, Mapping):
            raise ValueError("El payload debe ser un mapa.")
        if type(priority) is not int:
            raise ValueError("La prioridad debe ser un entero.")
        with self._lock:
            if self._stopping:
                raise RuntimeError("El orquestador está cerrándose.")
            if normalized_kind not in self._handlers:
                raise JobHandlerNotRegistered(normalized_kind)
            if _contains_sensitive_key(payload):
                raise ValueError("No guardes secretos, claves, contraseñas o tokens dentro del payload persistente.")
            json.dumps(dict(payload), ensure_ascii=False, allow_nan=False)
            now = _utc_now()
            record = JobRecord(
                job_id=uuid.uuid4().hex, kind=normalized_kind, payload=dict(payload),
                priority=int(priority), created_at=now, updated_at=now,
            )
            self._persist(record, "submitted")
            self._done[record.job_id] = threading.Event()
            self._enqueue(record)
            should_start = self._auto_start and not self._started
        if should_start:
            self.start()
        return record

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            return self._records.get(str(job_id))

    def list_jobs(self, *, statuses: set[JobStatus] | None = None) -> tuple[JobRecord, ...]:
        with self._lock:
            records = tuple(self._records.values())
        if statuses is not None:
            records = tuple(item for item in records if item.status in statuses)
        return tuple(sorted(records, key=lambda item: (item.created_at, item.job_id)))

    def cancel(self, job_id: str) -> bool:
        key = str(job_id)
        with self._lock:
            record = self._records.get(key)
            if record is None or record.status.terminal:
                return False
            if record.status == JobStatus.PENDING:
                updated = self._replace(
                    record, status=JobStatus.CANCELLED, cancel_requested=True,
                    finished_at=_utc_now(), message="Cancelado antes de comenzar.",
                )
                self._persist(updated, "cancelled")
                self._signal_done(key)
                return True
            event = self._active_cancel.get(key)
            if event is None:
                return False
            event.set()
            updated = self._replace(record, cancel_requested=True, message="Cancelación solicitada.")
            self._persist(updated, "cancel_requested")
            return True

    def wait(self, job_id: str, timeout: float | None = None) -> JobRecord | None:
        key = str(job_id)
        with self._lock:
            record = self._records.get(key)
            if record is None:
                return None
            if record.status.terminal:
                return record
            event = self._done.setdefault(key, threading.Event())
        if event.wait(timeout):
            return self.get(key)
        return self.get(key)

    def retry(self, job_id: str, *, priority: int | None = None) -> JobRecord:
        record = self.get(job_id)
        if record is None:
            raise KeyError(job_id)
        if record.status not in {JobStatus.FAILED, JobStatus.CANCELLED}:
            raise ValueError("Solo se pueden reintentar trabajos fallidos o cancelados.")
        return self.submit(record.kind, record.payload, priority=record.priority if priority is None else priority)

    def shutdown(self, *, wait: bool = True, cancel_pending: bool = False) -> None:
        with self._lock:
            if cancel_pending:
                for record in tuple(self._records.values()):
                    if record.status == JobStatus.PENDING:
                        self.cancel(record.job_id)
                for event in self._active_cancel.values():
                    event.set()
            if self._started and not self._stopping:
                self._stopping = True
                for _ in self._workers:
                    self._queue.put((10**9, self._next_sequence(), None))
            workers = tuple(self._workers)
        if wait:
            for worker in workers:
                worker.join()
            with self._lock:
                self._workers = []
                self._started = False

    def _recover_interrupted(self) -> None:
        for record in tuple(self._records.values()):
            self._done[record.job_id] = threading.Event() if record.status.terminal else threading.Event()
            if record.status == JobStatus.RUNNING:
                recovered = self._replace(
                    record, status=JobStatus.PENDING, cancel_requested=False,
                    message="La ejecución anterior se interrumpió; pendiente de reintento.",
                    error="", started_at="", finished_at="",
                )
                self._persist(recovered, "recovered")
            elif record.status.terminal:
                self._done[record.job_id].set()

    def _enqueue_registered_pending(self) -> None:
        for record in self._records.values():
            if record.status == JobStatus.PENDING and record.kind in self._handlers:
                self._enqueue(record)

    def _enqueue_matching_pending(self, kind: str) -> None:
        for record in self._records.values():
            if record.kind == kind and record.status == JobStatus.PENDING:
                self._enqueue(record)

    def _enqueue(self, record: JobRecord) -> None:
        if record.job_id in self._queued:
            return
        self._queued.add(record.job_id)
        self._queue.put((-record.priority, self._next_sequence(), record.job_id))

    def _next_sequence(self) -> int:
        self._sequence += 1
        return self._sequence

    def _worker_loop(self) -> None:
        while True:
            try:
                _, _, job_id = self._queue.get(timeout=0.2)
            except queue.Empty:
                with self._lock:
                    if self._stopping:
                        return
                continue
            try:
                if job_id is None:
                    return
                self._execute_job(job_id)
            finally:
                self._queue.task_done()

    def _execute_job(self, job_id: str) -> None:
        with self._lock:
            self._queued.discard(job_id)
            record = self._records.get(job_id)
            if record is None or record.status != JobStatus.PENDING:
                return
            handler = self._handlers.get(record.kind)
            if handler is None:
                return
            cancel_event = threading.Event()
            self._active_cancel[job_id] = cancel_event
            running = self._replace(
                record, status=JobStatus.RUNNING, attempts=record.attempts + 1,
                started_at=_utc_now(), finished_at="", cancel_requested=False,
                progress=0, error="", message="En ejecución.",
            )
            self._persist(running, "started")
        context = JobContext(
            cancel_event,
            lambda value, message: self._report(job_id, value, message),
            lambda message: self._report_message(job_id, message),
        )
        try:
            result = handler(running.payload, context)
            context.check_cancelled()
            self._finish(job_id, JobStatus.SUCCEEDED, result=_serializable_result(result), message="Completado.")
        except JobCancelled as exc:
            self._finish(job_id, JobStatus.CANCELLED, error=str(exc), message="Cancelado.")
        except Exception as exc:
            self._finish(job_id, JobStatus.FAILED, error=str(exc), message="Falló el trabajo.")
        finally:
            with self._lock:
                self._active_cancel.pop(job_id, None)

    def _report(self, job_id: str, progress: int, message: str) -> None:
        with self._lock:
            record = self._records.get(job_id)
            if record is None or record.status != JobStatus.RUNNING:
                return
            updated = self._replace(record, progress=progress, message=message)
            self._persist(updated, "progress")

    def _report_message(self, job_id: str, message: str) -> None:
        with self._lock:
            record = self._records.get(job_id)
            if record is None or record.status != JobStatus.RUNNING:
                return
            self._notify(JobEvent(record, "log", str(message or "")[:2000]))

    def _finish(
        self, job_id: str, status: JobStatus, *, result: Any = None,
        error: str = "", message: str,
    ) -> None:
        with self._lock:
            record = self._records[job_id]
            if record.cancel_requested and status == JobStatus.SUCCEEDED:
                status, message = JobStatus.CANCELLED, "Cancelado después de completar la operación."
            updated = self._replace(
                record, status=status, result=result, error=error,
                message=message, progress=100 if status == JobStatus.SUCCEEDED else record.progress,
                finished_at=_utc_now(),
            )
            self._persist(updated, status.value)
            self._signal_done(job_id)

    def _persist(self, record: JobRecord, event: str) -> None:
        self._repository.save(record)
        self._records[record.job_id] = record
        self._notify(JobEvent(record, event))

    def _notify(self, event: JobEvent) -> None:
        listeners = tuple(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                continue

    def _signal_done(self, job_id: str) -> None:
        self._done.setdefault(job_id, threading.Event()).set()

    @staticmethod
    def _replace(record: JobRecord, **changes: Any) -> JobRecord:
        from dataclasses import replace
        changes.setdefault("updated_at", _utc_now())
        return replace(record, **changes)

    def __enter__(self) -> "JobOrchestrator":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.shutdown(wait=True, cancel_pending=exc is not None)
