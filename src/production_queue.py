#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Persistencia segura de la cola de producción de Riluma.

El archivo contiene rutas y opciones de generación, nunca el contenido multimedia.
Los estados "running" se recuperan como "pending" cuando la aplicación vuelve a
abrirse, permitiendo reanudar una tanda interrumpida sin repetir los trabajos que
ya quedaron completados.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

QUEUE_SCHEMA_VERSION = 1
TASK_STATES = {"pending", "running", "succeeded", "failed", "cancelled"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_queue(items: list[dict[str, Any]], shared: dict[str, Any]) -> dict[str, Any]:
    """Crea un estado de cola normalizado, preparado para persistencia."""
    normalized_items = []
    for item in items:
        normalized_items.append({
            "id": str(item.get("id", "")),
            "audio": str(item.get("audio", "")),
            "output": str(item.get("output", "")),
            "status": "pending",
            "error": "",
            "attempts": 0,
            "started_at": "",
            "finished_at": "",
        })
    now = utc_now()
    return {
        "schema_version": QUEUE_SCHEMA_VERSION,
        "created_at": now,
        "updated_at": now,
        "status": "queued",
        "last_message": "",
        "shared": dict(shared),
        "items": normalized_items,
    }


def _normalize_loaded_queue(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict) or payload.get("schema_version") != QUEUE_SCHEMA_VERSION:
        return None
    shared = payload.get("shared")
    items = payload.get("items")
    if not isinstance(shared, dict) or not isinstance(items, list):
        return None
    normalized = []
    interrupted = False
    for position, raw in enumerate(items):
        if not isinstance(raw, dict):
            continue
        audio = str(raw.get("audio", "")).strip()
        output = str(raw.get("output", "")).strip()
        if not audio or not output:
            continue
        status = str(raw.get("status", "pending"))
        if status not in TASK_STATES:
            status = "pending"
        error = str(raw.get("error", ""))
        if status == "running":
            status = "pending"
            error = "La sesión terminó durante este trabajo; quedó pendiente para reintentar."
            interrupted = True
        try:
            attempts = max(0, int(raw.get("attempts", 0) or 0))
        except (TypeError, ValueError, OverflowError):
            attempts = 0
        normalized.append({
            "id": str(raw.get("id", f"restored-{position + 1}")),
            "audio": audio,
            "output": output,
            "status": status,
            "error": error,
            "attempts": attempts,
            "started_at": str(raw.get("started_at", "")),
            "finished_at": str(raw.get("finished_at", "")),
        })
    if not normalized:
        return None
    state = {
        "schema_version": QUEUE_SCHEMA_VERSION,
        "created_at": str(payload.get("created_at", utc_now())),
        "updated_at": utc_now() if interrupted else str(payload.get("updated_at", utc_now())),
        "status": "interrupted" if interrupted else str(payload.get("status", "queued")),
        "last_message": str(payload.get("last_message", "")),
        "shared": shared,
        "items": normalized,
    }
    return state


def load_queue(path: str | os.PathLike[str]) -> dict[str, Any] | None:
    """Carga una cola si es válida; un JSON corrupto no detiene el arranque."""
    target = Path(path)
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return _normalize_loaded_queue(payload)


def save_queue_atomic(path: str | os.PathLike[str], state: dict[str, Any]) -> None:
    """Guarda la cola con escritura temporal, fsync y reemplazo atómico."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="\n", dir=str(target.parent),
            prefix=f".{target.name}.", suffix=".tmp", delete=False,
        ) as stream:
            temp_name = stream.name
            json.dump(state, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, target)
        temp_name = None
        # Persistir también el cambio de directorio cuando el filesystem lo permite.
        try:
            directory_fd = os.open(str(target.parent), os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
    finally:
        if temp_name:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def resumable_indices(state: dict[str, Any] | None) -> list[int]:
    """Índices que pueden ejecutarse otra vez sin repetir los ya completados."""
    if not isinstance(state, dict):
        return []
    return [index for index, item in enumerate(state.get("items", []))
            if isinstance(item, dict) and item.get("status") in {"pending", "failed", "cancelled"}]


def queue_summary(state: dict[str, Any] | None) -> str:
    if not isinstance(state, dict) or not isinstance(state.get("items"), list) or not state["items"]:
        return "No hay ningún lote guardado."
    items = state["items"]
    counts = {status: sum(item.get("status") == status for item in items) for status in TASK_STATES}
    parts = [f"{len(items)} narración(es)", f"{counts['succeeded']} terminada(s)"]
    pending = counts["pending"] + counts["cancelled"]
    if pending:
        parts.append(f"{pending} pendiente(s)")
    if counts["running"]:
        parts.append(f"{counts['running']} en curso")
    if counts["failed"]:
        parts.append(f"{counts['failed']} fallida(s)")
    status = str(state.get("status", "queued"))
    if status == "interrupted":
        parts.append("sesión anterior interrumpida")
    elif status == "completed":
        parts.append("lote completado")
    elif status == "cancelled":
        parts.append("lote cancelado")
    return " · ".join(parts)



__all__ = [
    "QUEUE_SCHEMA_VERSION", "TASK_STATES", "create_queue", "load_queue",
    "save_queue_atomic", "resumable_indices", "queue_summary",
]
