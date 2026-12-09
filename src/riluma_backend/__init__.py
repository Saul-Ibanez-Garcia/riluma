"""Arquitectura desacoplada del backend de Riluma.

Los módulos planos históricos siguen disponibles como fachada de compatibilidad.
La raíz exporta el constructor de runtime de forma diferida para que importar
modelos de dominio no cargue adaptadores de infraestructura.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .infrastructure.composition import BackendRuntime


def build_backend_runtime(job_store_path=None, *, max_job_workers: int = 2) -> "BackendRuntime":
    """Construye casos de uso, adaptadores y orquestación persistente de trabajos."""
    from .infrastructure.composition import build_backend_runtime as build_runtime

    return build_runtime(job_store_path, max_job_workers=max_job_workers)


__all__ = ["build_backend_runtime"]
