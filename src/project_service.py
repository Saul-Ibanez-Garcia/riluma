#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Servicios de aplicación para documentos y espacios de trabajo de Riluma."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from riluma_backend.domain.timeline_models import TimelineDocument

PROJECT_FILE_NAME = "Proyecto.riluma.json"

@dataclass(frozen=True)
class LegacySessionWorkspace:
    project_dir: Path
    project_name: str
    media_paths: dict[str, str]
    clips: list[str]
    clip_trims: dict[str, dict[str, Any]]
    output_path: Path
    copied_assets: tuple[tuple[str, str], ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class LoadedProject:
    """Documento validado y normalizado antes de modificar el estado del proyecto."""

    path: Path
    data: dict[str, Any]
    base_dir: Path
    paths: dict[str, str]
    clips: list[str]
    options: dict[str, Any]
    generation: dict[str, Any]
    clip_trims: dict[str, dict[str, float]]
    is_autosave: bool
    incoming_project_dir: str
    project_name: str
    name_from_file: str
    project_id: str = ""
    document_revision: int = 1
    timeline: dict[str, Any] = field(default_factory=dict)

    def resolve_path(self, value: Any) -> str:
        if not isinstance(value, str) or not value:
            return ""
        return _resolve_stored_path(
            value, self.base_dir, bool(self.data.get("paths_relative_to_project_when_possible", False))
        )


def _validate_project_sections(
    data: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], list[str], dict[str, Any]]:
    paths = data.get("paths", {})
    options = data.get("options", {})
    if not isinstance(paths, dict) or not isinstance(options, dict):
        raise ValueError("La estructura de rutas o ajustes del proyecto no es válida.")
    for field in ("audio", "closing", "music", "watermark", "subtitle_srt", "output"):
        if field in paths and not isinstance(paths[field], str):
            raise ValueError(f"La ruta '{field}' del proyecto no es válida.")
    clips = paths.get("clips", [])
    if not isinstance(clips, list) or any(not isinstance(item, str) for item in clips):
        raise ValueError("La lista de videos del proyecto no es válida.")
    raw_trims = data.get("clip_trims", {})
    if not isinstance(raw_trims, dict):
        raise ValueError("Los recortes de la línea de tiempo no son válidos.")
    return paths, options, clips, raw_trims


def _resolve_stored_path(value: Any, base_dir: Path, relative_paths: bool) -> str:
    if not isinstance(value, str) or not value:
        return ""
    candidate = Path(value).expanduser()
    if not candidate.is_absolute() and relative_paths:
        candidate = base_dir / candidate
    return str(candidate.resolve(strict=False))


def _normalize_clip_paths(
    clips: list[str], base_dir: Path, relative_paths: bool
) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for value in clips:
        if not value:
            continue
        resolved = _resolve_stored_path(value, base_dir, relative_paths)
        key = os.path.normcase(resolved)
        if key not in seen:
            normalized.append(resolved)
            seen.add(key)
    return normalized


def _normalize_clip_trims(
    raw_trims: Mapping[str, Any], base_dir: Path, relative_paths: bool
) -> dict[str, dict[str, float]]:
    normalized: dict[str, dict[str, float]] = {}
    for stored_path, trim_value in raw_trims.items():
        resolved = _resolve_stored_path(stored_path, base_dir, relative_paths)
        if not isinstance(trim_value, dict):
            continue
        try:
            start = max(0.0, float(trim_value.get("start", 0.0)))
            end = max(start + 0.15, float(trim_value.get("end", start + 0.15)))
        except (TypeError, ValueError, OverflowError):
            continue
        normalized[resolved] = {"start": start, "end": end}
    return normalized


def _resolve_project_identity(
    data: Mapping[str, Any],
    source: Path,
    base_dir: Path,
    current_project_dir: str | Path | None,
    current_project_name: str,
) -> tuple[bool, str, str, str]:
    is_autosave = bool(data.get("autosave", False))
    incoming_dir = (
        str(data.get("project_dir", "") or current_project_dir or "").strip()
        if is_autosave else str(base_dir)
    )
    name_from_file = base_dir.name if source.name == PROJECT_FILE_NAME else source.stem
    fallback_name = (
        current_project_name if is_autosave and current_project_name
        else ("Proyecto recuperado" if is_autosave else name_from_file)
    )
    project_name = str(data.get("project_name", "") or "").strip() or fallback_name
    return is_autosave, incoming_dir, project_name, name_from_file


class ProjectService:
    """Orquesta el almacenamiento y la importación de recursos de un proyecto."""

    def __init__(self, root_dir: str | Path, repository: Any | None = None, workspace: Any | None = None) -> None:
        self.root_dir = Path(root_dir).expanduser().resolve(strict=False)
        try:
            from .riluma_backend.application.use_cases import SaveProjectPayload, LoadProjectDocument
            from .riluma_backend.infrastructure.adapters import LocalProjectWorkspaceAdapter
            from .riluma_backend.infrastructure.json_project_repository import JsonProjectRepository
        except ImportError:
            from riluma_backend.application.use_cases import SaveProjectPayload, LoadProjectDocument
            from riluma_backend.infrastructure.adapters import LocalProjectWorkspaceAdapter
            from riluma_backend.infrastructure.json_project_repository import JsonProjectRepository
        self.repository = repository if repository is not None else JsonProjectRepository()
        self._workspace = workspace if workspace is not None else LocalProjectWorkspaceAdapter()
        self._save_document = SaveProjectPayload(self.repository)
        self._load_document = LoadProjectDocument(self.repository)

    def ensure_structure(self, project_dir: str | Path) -> Path:
        return self._workspace.ensure_structure(Path(project_dir).expanduser())

    def create(self, name: str) -> tuple[Path, str, Path]:
        return self._workspace.create(self.root_dir, name)

    def create_unique(self, name: str) -> tuple[Path, str]:
        return self._workspace.create_unique(self.root_dir, name)

    def output_path(self, project_dir: str | Path, name: str) -> Path:
        return self._workspace.output_path(Path(project_dir).expanduser(), name)

    def import_asset(self, project_dir: str | Path, source: str | Path, category: str) -> Path:
        return self._workspace.import_asset(
            Path(project_dir).expanduser(), Path(source).expanduser(), category,
        )

    def migrate_legacy_session(
        self,
        media_paths: Mapping[str, str],
        clips: list[str],
        clip_trims: Mapping[str, Mapping[str, Any]],
    ) -> LegacySessionWorkspace | None:
        """Copia una sesión anterior a un workspace y remapea sus referencias."""
        categories = {
            "audio": "narration",
            "closing": "closing",
            "music": "music",
            "watermark": "watermark",
            "subtitle_srt": "subtitles",
        }
        has_media = any(
            value and self._workspace.is_file(value)
            for value in media_paths.values()
        ) or any(self._workspace.is_file(item) for item in clips)
        if not has_media:
            return None

        project_dir, project_name = self.create_unique("Proyecto recuperado")
        updated_paths = dict(media_paths)
        copied_assets: list[tuple[str, str]] = []
        warnings: list[str] = []
        for key, category in categories.items():
            current = str(media_paths.get(key, "") or "")
            if not current or not self._workspace.is_file(current):
                continue
            try:
                copied = self.import_asset(project_dir, current, category)
            except (OSError, ValueError) as exc:
                warnings.append(f"No se pudo copiar {Path(current).name}: {exc}")
                continue
            updated_paths[key] = str(copied)
            copied_assets.append((category, str(copied)))

        updated_clips: list[str] = []
        updated_trims: dict[str, dict[str, Any]] = {}
        for clip in clips:
            selected = clip
            if self._workspace.is_file(clip):
                try:
                    copied = self.import_asset(project_dir, clip, "clips")
                except (OSError, ValueError) as exc:
                    warnings.append(f"No se pudo copiar {Path(clip).name}: {exc}")
                else:
                    selected = str(copied)
                    copied_assets.append(("clips", selected))
            updated_clips.append(selected)
            trim = clip_trims.get(str(Path(clip).resolve(strict=False)))
            if trim:
                updated_trims[str(Path(selected).resolve(strict=False))] = dict(trim)

        return LegacySessionWorkspace(
            project_dir=project_dir,
            project_name=project_name,
            media_paths=updated_paths,
            clips=updated_clips,
            clip_trims=updated_trims,
            output_path=self.output_path(project_dir, project_name),
            copied_assets=tuple(copied_assets),
            warnings=tuple(warnings),
        )

    def save_document(
        self,
        path: str | Path,
        state: Mapping[str, Any],
        base_dir: str | Path | None = None,
        relative_paths: bool = True,
        autosave: bool = False,
    ) -> Path:
        """Persiste un estado de proyecto a través del caso de uso y su repositorio."""
        payload = self.build_payload(state, base_dir, relative_paths, autosave)
        return self._save_document.execute(path, payload)

    @staticmethod
    def build_payload(
        state: Mapping[str, Any],
        base_dir: str | Path | None = None,
        relative_paths: bool = True,
        autosave: bool = False,
    ) -> dict[str, Any]:
        base = Path(base_dir).expanduser().resolve(strict=False) if base_dir is not None else None

        def serialize_path(value: Any) -> str:
            if not value:
                return ""
            candidate = Path(str(value)).expanduser().resolve(strict=False)
            if relative_paths and base is not None:
                try:
                    return candidate.relative_to(base).as_posix()
                except ValueError:
                    pass
            return str(candidate)

        raw_paths = dict(state.get("paths", {}))
        paths = {
            "audio": serialize_path(raw_paths.get("audio", "")),
            "clips": [serialize_path(item) for item in raw_paths.get("clips", [])],
            "closing": serialize_path(raw_paths.get("closing", "")),
            "music": serialize_path(raw_paths.get("music", "")),
            "watermark": serialize_path(raw_paths.get("watermark", "")),
            "subtitle_srt": serialize_path(raw_paths.get("subtitle_srt", "")),
            "output": serialize_path(raw_paths.get("output", "")),
        }
        trims = {
            serialize_path(key): dict(value)
            for key, value in dict(state.get("clip_trims", {})).items()
        }
        payload = {
            "format": "riluma-project",
            "schema_version": 1,
            "paths_relative_to_project_when_possible": bool(relative_paths),
            "project_name": str(state.get("project_name", "")),
            "generation": dict(state.get("generation", {})),
            "paths": paths,
            "clip_trims": trims,
            "options": dict(state.get("options", {})),
        }
        raw_timeline = state.get("timeline")
        if raw_timeline is not None:
            timeline_payload = (
                raw_timeline.to_payload()
                if callable(getattr(raw_timeline, "to_payload", None))
                else dict(raw_timeline) if isinstance(raw_timeline, Mapping) else None
            )
            if timeline_payload is None:
                raise ValueError("El documento de línea de tiempo no es válido.")
            timeline_payload = TimelineDocument.from_payload(timeline_payload).to_payload()
            timeline_assets = timeline_payload.get("assets", [])
            if not isinstance(timeline_assets, list):
                raise ValueError("La biblioteca de medios de la línea de tiempo no es válida.")
            serialized_assets = []
            for item in timeline_assets:
                if not isinstance(item, Mapping):
                    raise ValueError("La biblioteca contiene un medio no válido.")
                asset = dict(item)
                asset_path_value = str(asset.get("path", "") or "").strip()
                if asset_path_value:
                    asset_path = Path(asset_path_value).expanduser()
                    if not asset_path.is_absolute() and base is not None:
                        asset_path = base / asset_path
                    asset["path"] = serialize_path(asset_path)
                else:
                    asset["path"] = ""
                serialized_assets.append(asset)
            timeline_payload["assets"] = serialized_assets
            payload["timeline"] = timeline_payload
        editor_state = state.get("editor_state")
        if isinstance(editor_state, Mapping):
            payload["editor_state"] = dict(editor_state)
        for metadata_key in ("project_id", "document_revision", "created_at", "updated_at"):
            if metadata_key in state:
                payload[metadata_key] = state[metadata_key]
        if autosave:
            payload.update({
                "autosave": True,
                "project_dir": str(state.get("project_dir", "") or ""),
            })
        return payload

    @staticmethod
    def write_json_atomic(path: str | Path, payload: Mapping[str, Any]) -> Path:
        """Fachada compatible para informes y documentos JSON auxiliares."""
        try:
            from .riluma_backend.infrastructure.json_project_repository import atomic_write_json
        except ImportError:
            from riluma_backend.infrastructure.json_project_repository import atomic_write_json
        return atomic_write_json(path, payload)

    def load_document(
        self,
        path: str | Path,
        valid_option_keys: set[str],
        current_project_dir: str | Path | None = None,
        current_project_name: str = "",
    ) -> LoadedProject:
        """Lee un proyecto, valida su estructura y normaliza sus rutas."""
        source = Path(path).expanduser()
        data = dict(self._load_document.execute(source))

        paths, options, clips, raw_trims = _validate_project_sections(data)
        base_dir = source.parent.resolve(strict=False)
        relative_paths = bool(data.get("paths_relative_to_project_when_possible", False))
        normalized_clips = _normalize_clip_paths(clips, base_dir, relative_paths)
        normalized_trims = _normalize_clip_trims(raw_trims, base_dir, relative_paths)
        generation = data.get("generation", {})
        if not isinstance(generation, dict):
            generation = {}
        is_autosave, incoming_dir, project_name, name_from_file = _resolve_project_identity(
            data, source, base_dir, current_project_dir, current_project_name
        )
        raw_timeline = data.get("timeline")
        timeline = (
            TimelineDocument.empty(project_name).to_payload()
            if raw_timeline is None
            else TimelineDocument.from_payload(raw_timeline).to_payload()
        )
        for asset in timeline["assets"]:
            asset["path"] = _resolve_stored_path(asset["path"], base_dir, relative_paths)
        return LoadedProject(
            path=source,
            data=data,
            base_dir=base_dir,
            paths=paths,
            clips=normalized_clips,
            options={key: value for key, value in options.items() if key in valid_option_keys},
            generation=generation,
            clip_trims=normalized_trims,
            is_autosave=is_autosave,
            incoming_project_dir=incoming_dir,
            project_name=project_name,
            name_from_file=name_from_file,
            project_id=str(data.get("project_id", "")),
            document_revision=max(1, int(data.get("document_revision", 1) or 1)),
            timeline=timeline,
        )

    @staticmethod
    def normalize_options(
        incoming: Mapping[str, Any],
        subtitle_modes: tuple[str, ...],
        subtitle_positions: tuple[str, ...],
        subtitle_styles: tuple[str, ...],
        export_profiles: tuple[str, ...],
        encoding_qualities: tuple[str, ...],
        montage_orders: tuple[str, ...],
        as_bool: Callable[[Any], bool],
    ) -> dict[str, Any]:
        """Valida y acota los ajustes persistidos antes de aplicarlos a la sesión."""
        normalized: dict[str, Any] = {}
        for key, value in incoming.items():
            try:
                if key == "music_volume":
                    value = max(0.02, min(0.35, float(value)))
                elif key == "watermark_opacity":
                    value = max(0.15, min(1.0, float(value)))
                elif key == "watermark_size":
                    value = max(5.0, min(40.0, float(value)))
                elif key == "subtitle_font_scale":
                    value = max(0.55, min(1.5, float(value)))
                elif key in ("subtitles", "use_music", "music_ducking", "transitions", "watermark_enabled"):
                    value = as_bool(value)
                elif key in ("watermark_text", "watermark_mode", "watermark_position", "framing"):
                    if not isinstance(value, str):
                        raise ValueError(f"El ajuste '{key}' debe ser texto.")
                if key == "subtitle_mode" and value not in subtitle_modes:
                    value = subtitle_modes[0]
                if key == "subtitle_position" and value not in subtitle_positions:
                    value = "Abajo"
                if key == "subtitle_style" and value not in subtitle_styles:
                    value = "Karaoke"
                if key == "manual_subtitle_text" and not isinstance(value, str):
                    value = ""
                if key == "whisper_model" and value not in ("small", "medium", "large-v3-turbo", "large-v3"):
                    value = "medium"
                if key == "whisper_language" and value not in ("auto", "es", "en", "pt", "ru", "fr", "de", "zh", "ja", "it"):
                    value = "es"
                if key == "whisper_accuracy" and value not in ("balanced", "high"):
                    value = "balanced"
                if key == "whisper_prompt":
                    value = str(value or "")[:650]
                if key == "export_profile" and value not in export_profiles:
                    value = export_profiles[0]
                if key == "encoding_quality" and value not in encoding_qualities:
                    value = "Equilibrada"
                if key == "shot_duration":
                    try:
                        value = max(2.0, min(8.0, round(float(value) * 2.0) / 2.0))
                    except (TypeError, ValueError):
                        value = 4.0
                if key == "montage_order" and value not in montage_orders:
                    value = montage_orders[0]
                if key == "watermark_mode" and value not in ("Texto", "Imagen"):
                    value = "Texto"
                if key == "watermark_position" and value not in (
                    "Arriba izquierda", "Arriba derecha", "Abajo izquierda", "Abajo derecha", "Centro"
                ):
                    value = "Abajo derecha"
                if key == "framing" and value not in ("Rellenar y recortar", "Fondo desenfocado"):
                    value = "Rellenar y recortar"
                normalized[key] = value
            except (TypeError, ValueError):
                continue
        return normalized

    def resolve_workspace(self, document: LoadedProject, current_project_name: str = "") -> tuple[Path, str]:
        projects_root = self.root_dir.resolve(strict=False)
        workspace: Path | None = None
        if document.incoming_project_dir:
            candidate = Path(document.incoming_project_dir).expanduser().resolve(strict=False)
            if self._workspace.is_managed_workspace(candidate, projects_root):
                workspace = candidate
        if workspace is None and not document.is_autosave and self._workspace.is_managed_workspace(document.base_dir, projects_root):
            workspace = document.base_dir
        if workspace is None:
            requested = document.project_name or (
                current_project_name if document.is_autosave else document.name_from_file
            )
            if not requested or requested in ("session_autosave", "Proyecto recuperado"):
                requested = "Proyecto recuperado"
            return self.create_unique(requested)
        name = self._workspace.sanitize_name(str(document.data.get("project_name", "") or workspace.name))
        return workspace, name

    @staticmethod
    def adopt_assets(
        paths: Mapping[str, str],
        clips: list[str],
        trims: Mapping[str, Mapping[str, Any]],
        copy_asset: Callable[[str, str], str],
        asset_exists: Callable[[str], bool] | None = None,
    ) -> tuple[dict[str, str], list[str], dict[str, dict[str, Any]]]:
        """Copia medios externos al proyecto y remapea recortes a las copias."""
        categories = {
            "audio": "narration",
            "closing": "closing",
            "music": "music",
            "watermark": "watermark",
            "subtitle_srt": "subtitles",
        }
        imported_paths = dict(paths)
        path_map: dict[str, str] = {}
        exists = asset_exists or (lambda value: Path(value).is_file())

        def adopt(value: str, category: str) -> str:
            if not value or not exists(value):
                return value
            key = os.path.normcase(str(Path(value).resolve(strict=False)))
            copied = copy_asset(value, category)
            selected = copied or value
            path_map[key] = selected
            return selected

        for key, category in categories.items():
            imported_paths[key] = adopt(imported_paths.get(key, ""), category)
        imported_clips = [adopt(item, "clips") for item in clips]
        remapped_trims = dict(trims)
        if path_map:
            remapped_trims = {}
            for trim_key, trim_value in trims.items():
                canonical = os.path.normcase(str(Path(trim_key).resolve(strict=False)))
                remapped_trims[path_map.get(canonical, trim_key)] = dict(trim_value)
        return imported_paths, imported_clips, remapped_trims
