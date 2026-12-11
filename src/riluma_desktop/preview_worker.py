"""Trabajador Qt para actualizar el monitor reutilizando bloques sin cambios."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from media_runtime import GenerationCancelled
from riluma_backend.application.timeline_preview import (
    TimelinePreviewCancelled,
    render_timeline_preview_incremental as render_timeline_preview,
  )
from riluma_backend.domain.timeline_models import TimelineDocument
from riluma_backend.infrastructure.ffmpeg_timeline_runtime import FfmpegTimelineRenderRuntime


class TimelinePreviewWorker(QThread):
    """Compone y concatena los bloques necesarios fuera del hilo de interfaz."""

    progress = Signal(int, str)
    completed = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        document: TimelineDocument,
        output_path: str | Path,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.document = document
        self.output_path = Path(output_path)
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            result = render_timeline_preview(
                self.document,
                self.output_path,
                runtime=FfmpegTimelineRenderRuntime(),
                progress_callback=lambda value, message: self.progress.emit(value, message),
                cancel_event=self._cancel_event,
                log=lambda message: self.progress.emit(-1, message),
            )
        except (GenerationCancelled, TimelinePreviewCancelled):
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.completed.emit(str(result))


__all__ = ["TimelinePreviewWorker"]
