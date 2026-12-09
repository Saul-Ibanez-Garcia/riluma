#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Activación segura del modo AutoDirector con modelos CLIP locales.

AutoDirector no descarga modelos durante la generación ni necesita servicios
remotos. Busca un modelo CLIP ya instalado, activa el planificador semántico y
permite volver al montaje técnico si el modelo o sus dependencias no están
listos. La interfaz principal no necesita exponer estos detalles.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import Any, Callable, Mapping

AUTO_DIRECTOR_MODE = "AutoDirector (edición inteligente)"
LEGACY_AUTO_MODE = "Automático (calidad y variedad)"
SEMANTIC_MODE = "Semántico (CLIP local)"
MODEL_DIRECTORY_NAME = "clip-vit-base-patch32"
MODEL_WEIGHTS = ("model.safetensors", "pytorch_model.bin", "model.bin")


def is_clip_model_directory(path: str | Path | None) -> bool:
    """Comprueba que la carpeta tenga configuración y pesos locales de CLIP."""
    if not path:
        return False
    directory = Path(path).expanduser()
    if not directory.is_dir() or not (directory / "config.json").is_file():
        return False
    return any((directory / filename).is_file() for filename in MODEL_WEIGHTS)


def _candidate_model_directories(configured_path: str | Path | None = None) -> list[Path]:
    candidates: list[Path] = []
    raw_values = [os.environ.get("RILUMA_CLIP_MODEL", ""), str(configured_path or "")]
    for value in raw_values:
        if str(value).strip():
            candidates.append(Path(value).expanduser())

    home = Path.home()
    candidates.extend([
        home / ".cache" / "riluma" / "models" / MODEL_DIRECTORY_NAME,
        home / ".local" / "share" / "Riluma" / "models" / MODEL_DIRECTORY_NAME,
    ])
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Riluma" / "models" / MODEL_DIRECTORY_NAME)
    app_data = os.environ.get("APPDATA")
    if app_data:
        candidates.append(Path(app_data) / "Riluma" / "models" / MODEL_DIRECTORY_NAME)

    # Permite distribuir el modelo junto al programa, sin obligar a hacerlo.
    source_root = Path(__file__).resolve().parent.parent
    candidates.extend([
        source_root / "models" / MODEL_DIRECTORY_NAME,
        Path(__file__).resolve().parent / "models" / MODEL_DIRECTORY_NAME,
    ])

    # Detecta instalaciones hechas previamente en la caché estándar de Hugging Face.
    hf_home = Path(os.environ.get("HF_HOME", home / ".cache" / "huggingface"))
    snapshot_root = hf_home / "hub" / "models--openai--clip-vit-base-patch32" / "snapshots"
    if snapshot_root.is_dir():
        try:
            snapshots = sorted(
                (item for item in snapshot_root.iterdir() if item.is_dir()),
                key=lambda item: item.stat().st_mtime,
                reverse=True,
            )
            candidates.extend(snapshots)
        except OSError:
            pass
    return candidates


def find_local_clip_model(configured_path: str | Path | None = None) -> Path | None:
    """Devuelve la primera instalación local completa de CLIP que encuentra."""
    seen: set[str] = set()
    for candidate in _candidate_model_directories(configured_path):
        try:
            resolved = candidate.resolve(strict=False)
            key = os.path.normcase(str(resolved))
            if key in seen:
                continue
            seen.add(key)
            if is_clip_model_directory(resolved):
                return resolved
        except OSError:
            continue
    return None


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, ModuleNotFoundError):
        return False


def clip_runtime_available() -> bool:
    """Comprueba las dependencias opcionales sin importarlas ni cargar la GPU."""
    return _module_available("torch") and _module_available("transformers")


def configure_auto_director(
    settings: dict[str, Any],
    log: Callable[[str], None] | None = None,
    *,
    model_finder: Callable[[str | Path | None], Path | None] = find_local_clip_model,
    runtime_check: Callable[[], bool] = clip_runtime_available,
) -> bool:
    """Resuelve AutoDirector a CLIP local o al modo automático compatible.

    Devuelve True cuando se activó la coincidencia semántica. Si el usuario
    eligió el modo semántico manualmente, no modifica ni degrada esa elección.
    """
    if str(settings.get("montage_order", "")) != AUTO_DIRECTOR_MODE:
        return str(settings.get("montage_order", "")) == SEMANTIC_MODE

    settings["_autodirector_requested"] = True
    configured = str(settings.get("semantic_model_path", "") or "").strip()
    model_path = model_finder(configured)
    if model_path is None:
        settings["montage_order"] = LEGACY_AUTO_MODE
        settings["_autodirector_active"] = False
        settings["_autodirector_fallback"] = True
        if log:
            log(
                "AutoDirector: no se encontró un modelo CLIP local. Se usará el montaje "
                "automático con análisis de calidad, variedad visual y sincronización "
                "de narración/música. Para activar la selección visual semántica, instala "
                "CLIP con: python tools/install_clip_model.py"
            )
        return False

    if not runtime_check():
        settings["montage_order"] = LEGACY_AUTO_MODE
        settings["_autodirector_active"] = False
        settings["_autodirector_fallback"] = True
        if log:
            log(
                "AutoDirector: se encontró el modelo CLIP, pero faltan Torch o Transformers. "
                "Se continuará con el montaje automático convencional. Instala el extra [ai] "
                "para habilitar la selección semántica local."
            )
        return False

    settings["semantic_model_path"] = str(model_path)
    settings["montage_order"] = SEMANTIC_MODE
    settings["manual_order"] = False
    settings["_autodirector_active"] = True
    settings["_autodirector_fallback"] = True
    if log:
        log(
            f"AutoDirector activado: CLIP local encontrado en {model_path}. "
            "Se combinarán coincidencia con la narración, calidad técnica y ritmo musical."
        )
    return True


__all__ = [
    "AUTO_DIRECTOR_MODE", "LEGACY_AUTO_MODE", "SEMANTIC_MODE",
    "is_clip_model_directory", "find_local_clip_model", "clip_runtime_available",
    "configure_auto_director",
]
