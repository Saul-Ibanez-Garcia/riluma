#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gestión segura de carpetas y recursos para proyectos de Riluma."""
from __future__ import annotations

import os
import re
import shutil
import unicodedata
import uuid
from pathlib import Path

PROJECT_FOLDER_NAME = "Riluma"
PROJECT_FILE_NAME = "Proyecto.riluma.json"
RESOURCE_FOLDERS = {
    "narration": "Narracion",
    "clips": "Videos",
    "closing": "VideoCierre",
    "music": "Musica",
    "watermark": "MarcaDeAgua",
    "subtitles": "Subtitulos",
    "plans": "Planes",
    "other": "Otros",
}
PROJECT_SUBFOLDERS = (
    "Recursos/Narracion",
    "Recursos/Videos",
    "Recursos/VideoCierre",
    "Recursos/Musica",
    "Recursos/MarcaDeAgua",
    "Recursos/Subtitulos",
    "Recursos/Planes",
    "Recursos/Otros",
    "Exportaciones",
)


class ProjectWorkspaceError(ValueError):
    """Error validado al crear o gestionar un espacio de trabajo."""


def sanitize_project_name(value: str) -> str:
    """Normaliza un nombre de proyecto sin perder caracteres Unicode/acentos."""
    raw = unicodedata.normalize("NFC", str(value or ""))
    raw = "".join(" " if ord(ch) < 32 or ord(ch) == 127 else ch for ch in raw)
    raw = re.sub(r'[<>:"/\\|?*]+', "-", raw)
    raw = re.sub(r"\s+", " ", raw).strip(" .\t\n\r")
    raw = raw[:90].rstrip(" .")
    if not raw or raw in {".", ".."} or not any(ch.isalnum() for ch in raw):
        raise ProjectWorkspaceError("Escribe un nombre de proyecto válido.")
    if raw.casefold() in {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}:
        raw = f"Proyecto-{raw}"
    return raw


def projects_root(home: str | Path | None = None) -> Path:
    """Devuelve la raíz estable de proyectos: ~/Riluma."""
    base = Path(home).expanduser() if home is not None else Path.home()
    return base / PROJECT_FOLDER_NAME


def create_project_workspace(root: str | Path, name: str) -> Path:
    """Crea un proyecto nuevo y su estructura; nunca pisa una carpeta existente."""
    root_path = Path(root).expanduser().resolve(strict=False)
    project_name = sanitize_project_name(name)
    root_path.mkdir(parents=True, exist_ok=True)
    # Evita colisiones invisibles al mover proyectos entre Linux y Windows.
    collision = next((item for item in root_path.iterdir()
                      if item.is_dir() and item.name.casefold() == project_name.casefold()), None)
    if collision is not None:
        raise FileExistsError(f"Ya existe un proyecto con ese nombre: {collision}")
    project_dir = root_path / project_name
    project_dir.mkdir(parents=False, exist_ok=False)
    try:
        ensure_project_structure(project_dir)
    except Exception:
        shutil.rmtree(project_dir, ignore_errors=True)
        raise
    return project_dir


def create_unique_project_workspace(root: str | Path, name: str, max_attempts: int = 1000) -> tuple[Path, str]:
    """Crea un proyecto con nombre libre; útil para importar sesiones antiguas."""
    base_name = sanitize_project_name(name)
    for index in range(1, max(1, int(max_attempts)) + 1):
        candidate_name = base_name if index == 1 else f"{base_name} (importado {index})"
        try:
            return create_project_workspace(root, candidate_name), candidate_name
        except FileExistsError:
            continue
    raise ProjectWorkspaceError("No se pudo encontrar un nombre libre para el proyecto.")


def ensure_project_structure(project_dir: str | Path) -> Path:
    """Asegura las carpetas base sin borrar ningún archivo existente."""
    directory = Path(project_dir).expanduser().resolve(strict=False)
    directory.mkdir(parents=True, exist_ok=True)
    for relative in PROJECT_SUBFOLDERS:
        (directory / relative).mkdir(parents=True, exist_ok=True)
    return directory


def _is_inside(path: Path, directory: Path) -> bool:
    try:
        path.relative_to(directory)
        return True
    except ValueError:
        return False


def _same_copied_file(source: Path, destination: Path) -> bool:
    try:
        if source.samefile(destination):
            return True
    except OSError:
        pass
    try:
        src_stat = source.stat()
        dst_stat = destination.stat()
        # copy2 conserva tamaño y fecha de modificación, lo que permite deduplicar
        # sin leer nuevamente archivos de video que pueden ocupar varios GB.
        return src_stat.st_size == dst_stat.st_size and src_stat.st_mtime_ns == dst_stat.st_mtime_ns
    except OSError:
        return False


def copy_project_asset(project_dir: str | Path, source_path: str | Path, category: str) -> Path:
    """Copia un recurso al proyecto y devuelve su ruta local dentro del proyecto.

    No mueve ni modifica el original. Las copias se escriben temporalmente y se
    renombran de forma atómica para evitar dejar recursos a medio copiar.
    """
    if category not in RESOURCE_FOLDERS:
        raise ProjectWorkspaceError(f"Categoría de recurso desconocida: {category}")
    source = Path(source_path).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"No se encuentra el recurso: {source}")
    source = source.resolve(strict=True)
    root = ensure_project_structure(project_dir)
    try:
        if _is_inside(source, root.resolve(strict=False)):
            return source
    except OSError:
        pass

    destination_dir = root / "Recursos" / RESOURCE_FOLDERS[category]
    destination_dir.mkdir(parents=True, exist_ok=True)
    candidate = destination_dir / source.name
    if candidate.exists() and _same_copied_file(source, candidate):
        return candidate.resolve(strict=False)

    index = 2
    while candidate.exists():
        candidate = destination_dir / f"{source.stem} ({index}){source.suffix}"
        if candidate.exists() and _same_copied_file(source, candidate):
            return candidate.resolve(strict=False)
        index += 1

    temporary = destination_dir / f".{candidate.name}.{uuid.uuid4().hex}.tmp"
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, candidate)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return candidate.resolve(strict=False)


def project_output_path(project_dir: str | Path, project_name: str) -> Path:
    """Ruta determinista del Reel final, siempre nombrado como el proyecto."""
    safe_name = sanitize_project_name(project_name)
    directory = ensure_project_structure(project_dir)
    return directory / "Exportaciones" / f"{safe_name}.mp4"


def next_available_asset_path(directory: str | Path, filename: str) -> Path:
    """Devuelve un nombre libre en una carpeta de recursos sin sobrescribir tomas.

    La carpeta se crea si aún no existe. Si el nombre está ocupado,
    devuelve el siguiente nombre disponible sin sobrescribir el recurso.
    """
    target_dir = Path(directory).expanduser().resolve(strict=False)
    name = Path(str(filename or "")).name.strip()
    if not name or name in {".", ".."}:
        raise ProjectWorkspaceError("El nombre del recurso no es válido.")
    target_dir.mkdir(parents=True, exist_ok=True)
    requested = target_dir / name
    if not requested.exists() and not requested.is_symlink():
        return requested

    stem, suffix = requested.stem, requested.suffix
    index = 2
    while True:
        candidate = target_dir / f"{stem} ({index}){suffix}"
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
        index += 1
