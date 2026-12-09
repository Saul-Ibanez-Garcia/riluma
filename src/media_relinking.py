#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validación y remapeo de archivos multimedia relocalizados."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Any

try:
    from .reel_constants import AUDIO_EXTS, IMAGE_EXTS, VIDEO_EXTS
    from .project_service import ProjectService
except ImportError:
    from reel_constants import AUDIO_EXTS, IMAGE_EXTS, VIDEO_EXTS
    from project_service import ProjectService


class MediaRelinkError(ValueError):
    def __init__(self, title: str, message: str) -> None:
        super().__init__(message)
        self.title = title


@dataclass(frozen=True)
class MediaRelinkResult:
    paths: dict[str, str]
    clips: list[str]
    clip_trims: dict[str, dict[str, Any]]
    preview_path: str
    preview_relinked: bool
    old_key: str
    new_path: str
    replaced: bool
    copied_assets: tuple[tuple[str, str], ...]


class MediaRelinkingService:
    """Reemplaza referencias a medios ausentes y conserva la estructura del proyecto."""

    _CATEGORIES = {
        "audio": "narration",
        "closing": "closing",
        "music": "music",
        "watermark": "watermark",
        "subtitle_srt": "subtitles",
    }

    def __init__(self, projects: ProjectService) -> None:
        self._projects = projects

    @staticmethod
    def _path_key(value: str | Path) -> str:
        return str(Path(value).expanduser().resolve(strict=False))

    @staticmethod
    def _validate_replacement(old_path: Path, new_path: Path) -> None:
        if not new_path.is_file():
            raise MediaRelinkError("Archivo no válido", "Selecciona un archivo existente para relocalizar el medio.")
        extension = old_path.suffix.lower()
        replacement = new_path.suffix.lower()
        if extension in VIDEO_EXTS and replacement not in VIDEO_EXTS:
            raise MediaRelinkError("Formato incorrecto", "El archivo de reemplazo debe ser un video compatible.")
        if extension in AUDIO_EXTS and replacement not in AUDIO_EXTS:
            raise MediaRelinkError("Formato incorrecto", "El archivo de reemplazo debe ser audio compatible.")
        if extension in IMAGE_EXTS and replacement not in IMAGE_EXTS:
            raise MediaRelinkError("Formato incorrecto", "El archivo de reemplazo debe ser una imagen compatible.")
        if extension == ".srt" and replacement != ".srt":
            raise MediaRelinkError("Formato incorrecto", "El archivo de reemplazo debe ser un subtítulo .srt.")

    def relink(
        self,
        old_value: str,
        new_value: str,
        project_dir: str | Path | None,
        media_paths: Mapping[str, str],
        clips: list[str],
        clip_trims: Mapping[str, Mapping[str, Any]],
        preview_path: str,
    ) -> MediaRelinkResult:
        if not old_value or not new_value:
            raise MediaRelinkError("Archivo no válido", "Selecciona un archivo existente para relocalizar el medio.")
        old_path = Path(old_value).expanduser()
        new_path = Path(new_value).expanduser().resolve(strict=False)
        self._validate_replacement(old_path, new_path)
        old_key = self._path_key(old_path)
        new_text = str(new_path)

        updated_paths = dict(media_paths)
        categories = [
            category for key, category in self._CATEGORIES.items()
            if media_paths.get(key) and self._path_key(media_paths[key]) == old_key
        ]
        has_clip = any(self._path_key(item) == old_key for item in clips)
        if has_clip:
            categories.append("clips")

        copied_assets: list[tuple[str, str]] = []
        if project_dir and categories:
            try:
                for category in dict.fromkeys(categories):
                    copied = self._projects.import_asset(project_dir, new_path, category)
                    copied_assets.append((category, str(copied)))
            except (OSError, ValueError) as exc:
                raise MediaRelinkError(
                    "No se pudo incorporar el recurso al proyecto",
                    "Riluma no pudo copiar el archivo a la carpeta del proyecto. El archivo original permanece intacto.\n\n"
                    + str(exc),
                ) from exc
            if copied_assets:
                new_text = copied_assets[0][1]

        replaced = False
        for key in self._CATEGORIES:
            if updated_paths.get(key) and self._path_key(updated_paths[key]) == old_key:
                updated_paths[key] = new_text
                replaced = True

        updated_clips = [new_text if self._path_key(item) == old_key else item for item in clips]
        replaced = replaced or has_clip
        updated_trims = {key: dict(value) for key, value in clip_trims.items()}
        old_trim = updated_trims.pop(old_key, None)
        if old_trim:
            updated_trims[self._path_key(new_text)] = old_trim

        preview_relinked = bool(preview_path and self._path_key(preview_path) == old_key)
        updated_preview = new_text if preview_relinked else preview_path

        return MediaRelinkResult(
            paths=updated_paths,
            clips=updated_clips,
            clip_trims=updated_trims,
            preview_path=updated_preview,
            preview_relinked=preview_relinked,
            old_key=old_key,
            new_path=new_text,
            replaced=replaced,
            copied_assets=tuple(copied_assets),
        )


__all__ = ["MediaRelinkError", "MediaRelinkResult", "MediaRelinkingService"]
