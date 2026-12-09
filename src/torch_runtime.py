#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Presupuesto conservador de CPU para inferencia local con PyTorch."""
from __future__ import annotations

import os
import threading

_TORCH_RUNTIME_LOCK = threading.Lock()
_CONFIGURED_TORCH_MODULES: set[int] = set()


def resolve_torch_cpu_threads() -> int:
    """Resuelve un límite reproducible de hilos para inferencia en CPU."""
    configured = os.environ.get("RILUMA_TORCH_THREADS", "").strip()
    if configured:
        try:
            threads = int(configured)
        except (TypeError, ValueError, OverflowError) as exc:
            raise RuntimeError("RILUMA_TORCH_THREADS debe ser un entero entre 1 y 32.") from exc
        if not 1 <= threads <= 32:
            raise RuntimeError("RILUMA_TORCH_THREADS debe estar entre 1 y 32.")
        return threads

    try:
        available_cpus = len(os.sched_getaffinity(0))
    except (AttributeError, NotImplementedError, OSError):
        available_cpus = os.cpu_count() or 1
    return max(1, min(4, max(1, available_cpus) // 2 or 1))


def configure_torch_cpu_runtime(torch_module) -> int:
    """Limita los pools de PyTorch una sola vez y devuelve el presupuesto aplicado."""
    if not hasattr(torch_module, "set_num_threads"):
        return 1
    module_key = id(torch_module)
    with _TORCH_RUNTIME_LOCK:
        if module_key in _CONFIGURED_TORCH_MODULES:
            return int(torch_module.get_num_threads())
        threads = resolve_torch_cpu_threads()
        torch_module.set_num_threads(threads)
        set_interop_threads = getattr(torch_module, "set_num_interop_threads", None)
        if callable(set_interop_threads):
            try:
                set_interop_threads(1)
            except RuntimeError:
                # PyTorch no permite cambiar inter-op después de iniciar trabajo paralelo.
                # El límite intra-op sigue siendo válido y se aplica antes de inferir.
                pass
        _CONFIGURED_TORCH_MODULES.add(module_key)
        return threads
