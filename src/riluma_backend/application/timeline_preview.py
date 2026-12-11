"""Previsualización local de baja resolución para el monitor de montaje."""
from __future__ import annotations

from dataclasses import replace
import math
from pathlib import Path
from typing import Callable

from .ports import TimelineRenderRuntimePort
from .timeline_renderer import render_timeline_document
from riluma_backend.domain.timeline_models import TimelineDocument


def build_preview_document(
    document: TimelineDocument,
    *,
    max_width: int = 640,
    max_height: int = 640,
    max_frame_rate: float = 15.0,
) -> TimelineDocument:
    """Reduce resolución y FPS sin alterar tiempos, pistas ni referencias."""
    if not isinstance(document, TimelineDocument):
        raise TypeError("Se esperaba un documento de línea de tiempo válido.")
    if (
        type(max_width) is not int
        or type(max_height) is not int
        or max_width < 2
        or max_height < 2
        or not math.isfinite(float(max_frame_rate))
        or max_frame_rate <= 0
    ):
        raise ValueError("El perfil de previsualización no es válido.")

    scale = min(
        1.0,
        float(max_width) / document.width,
        float(max_height) / document.height,
    )
    width = max(2, int(document.width * scale) // 2 * 2)
    height = max(2, int(document.height * scale) // 2 * 2)
    frame_rate = min(document.frame_rate, float(max_frame_rate))
    return replace(
        document,
        width=width,
        height=height,
        frame_rate=frame_rate,
    )


def render_timeline_preview(
    document: TimelineDocument,
    output_path: str | Path,
    *,
    runtime: TimelineRenderRuntimePort,
    progress_callback: Callable[[int, str], None] | None = None,
    cancel_event=None,
    log: Callable[[str], None] | None = None,
) -> Path:
    """Genera una composición ligera, con vídeo y audio sincronizados."""
    preview = build_preview_document(document)
    report = log or (lambda _message: None)
    report(
        f"Preparando monitor compuesto a {preview.width}×{preview.height} "
        f"y {preview.frame_rate:g} FPS."
    )
    return render_timeline_document(
        preview,
        output_path,
        runtime=runtime,
        progress_callback=progress_callback,
        cancel_event=cancel_event,
        log=report,
        video_preset="ultrafast",
        video_crf=30,
        audio_bitrate_kbps=96,
    )


__all__ = ["build_preview_document", "render_timeline_preview"]
