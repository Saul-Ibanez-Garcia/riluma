#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Modelos internos y estado tipado del pipeline de renderizado."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any, Callable

from reel_constants import FPS, HEIGHT, WIDTH


DEFAULT_MAX_VIDEO_ENCODER_THREADS = 8
MAX_CONFIGURED_VIDEO_ENCODER_THREADS = 32


def resolve_video_encoder_threads(cpu_count: int | None = None, configured_value: str | int | None = None) -> int:
    """Calcula un presupuesto conservador de CPU para codificadores FFmpeg.

    Respeta RILUMA_FFMPEG_THREADS cuando el usuario lo configura. En caso
    contrario usa aproximadamente la mitad de los procesadores disponibles,
    con un máximo de ocho hilos para dejar recursos al sistema y a otros
    componentes locales de Riluma.
    """
    if configured_value is None:
        configured_value = os.environ.get("RILUMA_FFMPEG_THREADS")
    if configured_value not in (None, ""):
        try:
            configured = int(configured_value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise RuntimeError(
                "RILUMA_FFMPEG_THREADS debe ser un entero entre 1 y "
                f"{MAX_CONFIGURED_VIDEO_ENCODER_THREADS}."
            ) from exc
        if not 1 <= configured <= MAX_CONFIGURED_VIDEO_ENCODER_THREADS:
            raise RuntimeError(
                "RILUMA_FFMPEG_THREADS debe estar entre 1 y "
                f"{MAX_CONFIGURED_VIDEO_ENCODER_THREADS}."
            )
        return configured

    if cpu_count is None:
        try:
            cpu_count = len(os.sched_getaffinity(0))
        except (AttributeError, NotImplementedError, OSError):
            cpu_count = os.cpu_count()
    try:
        available = int(cpu_count or 2)
    except (TypeError, ValueError, OverflowError):
        available = 2
    available = max(1, available)
    return max(1, min(DEFAULT_MAX_VIDEO_ENCODER_THREADS, (available + 1) // 2))


@dataclass(frozen=True)
class ExportProfile:
    width: int
    height: int
    fps: int
    crf: int
    intermediate_crf: int
    encoder_threads: int = 0

    @property
    def effective_encoder_threads(self) -> int:
        return self.encoder_threads or resolve_video_encoder_threads()

    @classmethod
    def from_settings(cls, settings: dict[str, Any]) -> "ExportProfile":
        width = int(settings.get("width", WIDTH))
        height = int(settings.get("height", HEIGHT))
        fps = int(settings.get("fps", FPS))
        crf = int(settings.get("crf", 19))

        if not 16 <= crf <= 28:
            raise RuntimeError("La calidad de codificación CRF debe estar entre 16 y 28.")
        if width < 320 or height < 320 or width % 2 or height % 2:
            raise RuntimeError("La resolución de salida debe tener dimensiones pares de al menos 320 píxeles.")
        if fps not in (24, 25, 30, 50, 60):
            raise RuntimeError("FPS no admitido. Selecciona 24, 25, 30, 50 o 60 FPS.")

        return cls(width, height, fps, crf, max(15, crf - 1), resolve_video_encoder_threads())


class ProgressReporter:
    """Notifica progreso monótono sin dejar que falle el observador externo."""

    def __init__(self, callback: Callable[[int, str], Any] | None) -> None:
        self._callback = callback
        self._last_value = -1

    def __call__(self, value: int, label: str) -> None:
        if self._callback is None:
            return
        try:
            safe_value = max(0, min(99, int(value)))
            safe_value = max(self._last_value, safe_value)
            self._last_value = safe_value
            self._callback(safe_value, str(label))
        except Exception:
            # Un observador de progreso no debe cancelar una exportación válida.
            return


@dataclass
class SourceAnalysis:
    audio: Path
    music: Path | None
    closing_video: Path | None
    duration: float
    closing_duration: float
    closing_has_audio: bool
    total_duration: float
    narration_words: list[dict[str, Any]] | None
    music_beats: list[float]
    valid_clips: list[tuple[Path, float]]


@dataclass
class MontagePreparation:
    montage_plan: list[dict[str, Any]]
    transition_plan: list[dict[str, Any]]
    clip_effects: list[dict[str, Any]]


@dataclass
class RenderedSegments:
    pieces: list[Path]
    durations: list[float]
    raw_total: float


@dataclass
class JoinResult:
    joined_path: Path
    xfade_succeeded: bool
    joined_duration: float
    main_padding: float


@dataclass
class RenderAssets:
    subtitle_path: Path | None
    watermark_path: Path | None
