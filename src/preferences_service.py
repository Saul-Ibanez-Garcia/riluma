#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lectura y normalización de preferencias de procesamiento."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True)
class RestoredPreferences:
    options: dict[str, Any]


class PreferencesService:
    """Convierte valores persistidos en opciones de aplicación válidas."""

    @staticmethod
    def as_bool(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes", "on")

    @classmethod
    def restore(
        cls,
        store: Any,
        app_directory: str | Path,
        detect_clip_model: Callable[[Path], str],
    ) -> RestoredPreferences:
        model_path = cls._restore_model_path(store, app_directory, detect_clip_model)
        montage_order = store.value(
            "options/montage_order", "AutoDirector (edición inteligente)", str
        )
        if montage_order == "Automático (calidad y variedad)":
            # Migra la opción automática anterior al director inteligente,
            # conservando las selecciones manuales explícitas.
            montage_order = "AutoDirector (edición inteligente)"
        options = {
            "subtitles": cls.as_bool(store.value("options/subtitles", True)),
            "subtitle_mode": store.value("options/subtitle_mode", "Automáticos (Whisper)", str),
            "whisper_model": store.value("options/whisper_model", "medium", str),
            "whisper_language": store.value("options/whisper_language", "es", str),
            "whisper_accuracy": store.value("options/whisper_accuracy", "balanced", str),
            "whisper_prompt": str(store.value("options/whisper_prompt", "", str) or "")[:650],
            "manual_subtitle_text": store.value("options/manual_subtitle_text", "", str),
            "subtitle_font_scale": float(store.value("options/subtitle_font_scale", 1.0)),
            "subtitle_position": store.value("options/subtitle_position", "Abajo", str),
            "subtitle_style": store.value("options/subtitle_style", "Karaoke", str),
            "use_music": cls.as_bool(store.value("options/use_music", False)),
            "music_ducking": cls.as_bool(store.value("options/music_ducking", True)),
            "music_volume": float(store.value("options/music_volume", 0.12)),
            "transitions": cls.as_bool(store.value("options/transitions", True)),
            "shot_duration": max(2.0, min(8.0, float(store.value("options/shot_duration", 4.0)))),
            "montage_order": montage_order,
            "semantic_prompt": store.value("options/semantic_prompt", "", str),
            "semantic_model_path": model_path,
            "framing": store.value("options/framing", "Rellenar y recortar", str),
            "watermark_enabled": cls.as_bool(store.value("options/watermark_enabled", False)),
            "watermark_mode": store.value("options/watermark_mode", "Texto", str),
            "watermark_text": store.value("options/watermark_text", "@TuPagina", str),
            "watermark_position": store.value("options/watermark_position", "Abajo derecha", str),
            "watermark_opacity": float(store.value("options/watermark_opacity", 0.85)),
            "watermark_size": float(store.value("options/watermark_size", 25.0)),
            "export_profile": store.value("options/export_profile", "Video vertical 9:16 · 1080 × 1920 · 30 FPS", str),
            "encoding_quality": store.value("options/encoding_quality", "Equilibrada", str),
        }
        return RestoredPreferences(options=options)

    @staticmethod
    def _restore_model_path(
        store: Any,
        app_directory: str | Path,
        detect_clip_model: Callable[[Path], str],
    ) -> str:
        stored = str(store.value("options/semantic_model_path", "", str) or "").strip()
        model = Path(stored).expanduser() if stored else None
        valid = bool(
            model and (model / "config.json").is_file()
            and any((model / name).is_file() for name in ("model.safetensors", "pytorch_model.bin"))
        )
        return stored if valid else detect_clip_model(Path(app_directory))


__all__ = ["PreferencesService", "RestoredPreferences"]
