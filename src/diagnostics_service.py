#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Diagnóstico del entorno y generación de informes sin dependencias de Qt."""
from __future__ import annotations

import importlib
import importlib.util
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping

try:
    from .environment_check import (
        collect_environment_diagnostics,
        detect_local_clip_model,
        whisper_model_is_available,
    )
    from .media_runtime import find_ffmpeg, find_ffprobe
except ImportError:
    from environment_check import (
        collect_environment_diagnostics,
        detect_local_clip_model,
        whisper_model_is_available,
    )
    from media_runtime import find_ffmpeg, find_ffprobe


class DiagnosticsService:
    """Reúne capacidades instaladas y guarda informes reproducibles."""

    @staticmethod
    def module_available(module_name: str) -> bool:
        try:
            spec = importlib.util.find_spec(module_name)
            if spec is not None and not getattr(sys, "frozen", False):
                return True
            if getattr(sys, "frozen", False):
                importlib.import_module(module_name)
                return True
            return spec is not None
        except Exception:
            return False

    def collect(self, options: Mapping[str, Any], app_directory: str | Path) -> dict[str, Any]:
        faster_whisper_available = self.module_available("faster_whisper")
        av_available = self.module_available("av")
        clip_available = all(
            self.module_available(name) for name in ("torch", "transformers", "safetensors")
        )
        configured_model = Path(str(options.get("semantic_model_path", "") or "")).expanduser()
        local_clip_model_available = bool(
            configured_model
            and (configured_model / "config.json").is_file()
            and any(
                (configured_model / name).is_file()
                for name in ("model.safetensors", "pytorch_model.bin")
            )
        ) or bool(detect_local_clip_model(Path(app_directory).resolve()))
        return collect_environment_diagnostics(
            find_ffmpeg(),
            find_ffprobe(),
            faster_whisper_available=faster_whisper_available,
            av_available=av_available,
            subtitles_enabled=bool(options.get("subtitles", True)),
            subtitle_mode=str(options.get("subtitle_mode", "Automáticos (Whisper)")),
            semantic_montage=str(options.get("montage_order", "")) == "Semántico (CLIP local)",
            clip_available=clip_available,
            local_clip_model_available=local_clip_model_available,
            local_whisper_model_available=whisper_model_is_available(),
        )

    @staticmethod
    def _binary_version(label: str, binary: str | None) -> str:
        if not binary:
            return f"{label}: no encontrado"
        try:
            result = subprocess.run(
                [binary, "-version"],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=5,
                check=False,
            )
            return (result.stdout or result.stderr or f"{label}: sin información").splitlines()[0]
        except (OSError, subprocess.SubprocessError) as exc:
            return f"{label}: error consultando versión: {exc}"

    def save_report(self, destination: str | Path, context: Mapping[str, Any]) -> Path:
        """Escribe un informe de diagnóstico que no contiene medios del usuario."""
        target = Path(destination).expanduser()
        if target.suffix.lower() != ".txt":
            target = target.with_suffix(".txt")

        ffmpeg = find_ffmpeg()
        ffprobe = find_ffprobe()
        app_data_dir = Path(str(context.get("app_data_dir", "")))
        lines = [
            "Diagnóstico del motor Riluma",
            "=" * 42,
            f"Versión: {context.get('app_version') or 'desconocida'}",
            f"Python: {sys.version.replace(os.linesep, ' ')}",
            f"Sistema: {platform.platform()}",
            f"Arquitectura: {platform.machine()}",
            f"CPU lógicas: {os.cpu_count() or 'desconocido'}",
            f"Transformers: {'instalado' if self.module_available('transformers') else 'no instalado'}",
            f"Torch: {'instalado' if self.module_available('torch') else 'no instalado'}",
            f"FFmpeg: {ffmpeg or 'no encontrado'}",
            f"FFprobe: {ffprobe or 'no encontrado'}",
            f"Modelo CLIP configurado: {context.get('semantic_model_path') or 'no configurado'}",
            f"Carpeta de datos: {app_data_dir}",
            f"Carpeta de datos escribible: {app_data_dir.exists() and os.access(app_data_dir, os.W_OK)}",
            f"Clips seleccionados: {context.get('clip_count', 0)}",
            f"Medios faltantes: {context.get('missing_count', 0)}",
            f"Perfil de exportación: {context.get('export_profile', '')}",
            "",
            "Versiones de FFmpeg/FFprobe:",
            self._binary_version("ffmpeg", ffmpeg),
            self._binary_version("ffprobe", ffprobe),
            "",
            "Nota: este informe no incluye el contenido de tus videos ni tus audios.",
        ]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return target


__all__ = ["DiagnosticsService"]
