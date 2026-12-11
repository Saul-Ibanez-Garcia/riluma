"""Adaptador FFmpeg/FFprobe para el puerto de renderizado de línea de tiempo."""
from __future__ import annotations

from pathlib import Path
from threading import Event
from typing import Callable, Sequence

from media_runtime import find_ffmpeg, probe_media, run

from ..application.ports import TimelineRenderRuntimePort


class FfmpegTimelineRenderRuntime(TimelineRenderRuntimePort):
    """Conecta el caso de uso de render con el runtime multimedia heredado."""

    def find_ffmpeg(self) -> str | None:
        return find_ffmpeg()

    def probe_media(
        self, path: str | Path, preferred_stream: str | None = None,
    ) -> tuple[float, set[str]]:
        return probe_media(path, preferred_stream)

    def run(
        self,
        command: Sequence[str],
        on_log: Callable[[str], None],
        cancel_event: Event | None = None,
        progress_callback: Callable[[int, str], None] | None = None,
        progress_duration: float | None = None,
        progress_start: float = 0.0,
        progress_end: float = 100.0,
    ) -> str:
        return run(
            command,
            on_log,
            cancel_event=cancel_event,
            progress_callback=progress_callback,
            progress_duration=progress_duration,
            progress_start=progress_start,
            progress_end=progress_end,
        )


__all__ = ["FfmpegTimelineRenderRuntime"]
