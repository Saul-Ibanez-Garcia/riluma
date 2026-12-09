#!/usr/bin/env python3
"""Diagnóstico inicial de las herramientas y modelos de procesamiento de Riluma."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def collect_environment_diagnostics(
    ffmpeg_path: str | None,
    ffprobe_path: str | None,
    *,
    faster_whisper_available: bool,
    av_available: bool,
    subtitles_enabled: bool = True,
    subtitle_mode: str = "Automáticos (Whisper)",
    semantic_montage: bool = False,
    clip_available: bool = False,
    local_clip_model_available: bool = False,
    local_whisper_model_available: bool = False,
) -> dict[str, Any]:
    """Resume los componentes necesarios sin descargar modelos ni bloquear el proceso.

    FFmpeg/FFprobe siempre son obligatorios para exportar. Whisper solo es
    obligatorio si están activados los subtítulos automáticos o el montaje CLIP,
    que también usa la transcripción para alinear escenas con la narración.
    CLIP en sí permanece como una función opcional.
    """
    ffmpeg_ok = bool(ffmpeg_path)
    ffprobe_ok = bool(ffprobe_path)
    whisper_ok = bool(faster_whisper_available and av_available)
    automatic_subtitles = subtitles_enabled and subtitle_mode == "Automáticos (Whisper)"
    need_whisper = automatic_subtitles or semantic_montage

    lines = [
        ("✓" if ffmpeg_ok else "⚠") + " FFmpeg: disponible" if ffmpeg_ok else "⚠ FFmpeg: no encontrado; no se puede exportar.",
        ("✓" if ffprobe_ok else "⚠") + " FFprobe: disponible" if ffprobe_ok else "⚠ FFprobe: no encontrado; no se pueden validar los medios.",
    ]

    if whisper_ok:
        lines.append("✓ Subtítulos automáticos: dependencias instaladas.")
        if local_whisper_model_available:
            lines.append("✓ Modelo Whisper local detectado.")
        else:
            lines.append("ⓘ Modelo Whisper: si no está en caché, se descargará al primer uso y necesitará internet.")
    elif need_whisper:
        lines.append("⚠ Whisper/PyAV no está disponible en esta instalación. Reinstala Riluma o cambia a subtítulos manuales/SRT.")
    else:
        lines.append("ⓘ Whisper/PyAV no disponibles; puedes continuar con subtítulos manuales o SRT.")

    if clip_available and local_clip_model_available:
        lines.append("✓ Montaje semántico CLIP: dependencias y modelo local detectados; listo para usar sin descargas adicionales.")
    elif clip_available:
        lines.append("✓ Dependencias CLIP disponibles; falta seleccionar o descargar una carpeta de modelo CLIP local.")
    elif local_clip_model_available:
        lines.append("⚠ Se encontró el modelo CLIP local, pero las dependencias Torch/Transformers no se pueden importar en este paquete. Usa una edición AI compatible o reinstala las dependencias en el mismo entorno de Riluma.")
    else:
        lines.append("ⓘ CLIP no está disponible en este entorno. El montaje semántico requiere las dependencias Torch/Transformers y un modelo CLIP local configurado.")

    ready = ffmpeg_ok and ffprobe_ok and (whisper_ok or not need_whisper)
    return {
        "ready": ready,
        "summary": "Entorno listo para continuar." if ready else "Hay componentes pendientes; revisa el diagnóstico antes de exportar.",
        "details": "\n".join(lines),
        "ffmpeg_available": ffmpeg_ok,
        "ffprobe_available": ffprobe_ok,
        "whisper_available": whisper_ok,
        "whisper_required": need_whisper,
        "clip_available": bool(clip_available),
        "local_clip_model_available": bool(local_clip_model_available),
    }



def detect_local_clip_model(app_dir: str | Path) -> str:
    """Detecta el modelo CLIP local integrado por el paquete Flatpak o configurado por el usuario."""
    import os
    import sys
    candidates: list[Path] = []
    configured = os.environ.get("RILUMA_CLIP_MODEL", "").strip()
    if configured:
        candidates.append(Path(configured).expanduser())

    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        candidates.append(Path(bundle_root) / "models" / "clip-vit-base-patch32")
    base = Path(app_dir).expanduser()
    candidates.append(base / "models" / "clip-vit-base-patch32")


    seen: set[str] = set()
    for model_dir in candidates:
        key = str(model_dir.resolve(strict=False))
        if key in seen:
            continue
        seen.add(key)
        if (model_dir / "config.json").is_file() and any(
            (model_dir / name).is_file() for name in ("model.safetensors", "pytorch_model.bin")
        ):
            return key
    return ""

def whisper_model_is_available() -> bool:
    """Detecta modelos configurados o el Whisper Medium incluido, sin búsquedas de red."""
    import os
    from transcription import find_bundled_whisper_model

    configured = os.environ.get("RILUMA_WHISPER_MODEL", "").strip()
    if configured and (Path(configured).expanduser() / "model.bin").is_file():
        return True
    return find_bundled_whisper_model() is not None
