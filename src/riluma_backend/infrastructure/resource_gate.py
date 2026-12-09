"""Límites explícitos de concurrencia para recursos de alto coste."""
from __future__ import annotations

from contextlib import contextmanager
from threading import Event, Lock, Semaphore
from typing import Iterator, Mapping


class OperationCancelled(RuntimeError):
    """Operación cancelada mientras esperaba un recurso compartido."""


class ResourceGate:
    """Limita trabajos costosos y permite cancelar mientras esperan un cupo."""

    def __init__(self, limits: Mapping[str, int] | None = None, poll_seconds: float = 0.1) -> None:
        configured = dict({
            "whisper": 1, "clip": 1, "render": 2, "probe": 4,
        } if limits is None else limits)
        if not configured or any(int(value) < 1 for value in configured.values()):
            raise ValueError("Cada límite de concurrencia debe ser al menos uno.")
        self._semaphores = {name: Semaphore(int(value)) for name, value in configured.items()}
        self._limits = {name: int(value) for name, value in configured.items()}
        self._active = {name: 0 for name in configured}
        self._max_observed = {name: 0 for name in configured}
        self._lock = Lock()
        self._poll_seconds = max(0.01, float(poll_seconds))

    @contextmanager
    def slot(self, resource: str, cancel_event: Event | None = None) -> Iterator[None]:
        semaphore = self._semaphores.get(resource)
        if semaphore is None:
            raise KeyError(f"No existe un límite de concurrencia para el recurso: {resource}")
        while not semaphore.acquire(timeout=self._poll_seconds):
            if cancel_event is not None and cancel_event.is_set():
                raise OperationCancelled(f"Operación cancelada mientras esperaba el recurso '{resource}'.")
        if cancel_event is not None and cancel_event.is_set():
            semaphore.release()
            raise OperationCancelled(f"Operación cancelada antes de usar el recurso '{resource}'.")
        with self._lock:
            self._active[resource] += 1
            self._max_observed[resource] = max(self._max_observed[resource], self._active[resource])
        try:
            yield
        finally:
            with self._lock:
                self._active[resource] -= 1
            semaphore.release()

    def snapshot(self) -> dict[str, dict[str, int]]:
        with self._lock:
            return {
                name: {
                    "limit": self._limits[name],
                    "active": self._active[name],
                    "max_observed": self._max_observed[name],
                }
                for name in self._limits
            }


