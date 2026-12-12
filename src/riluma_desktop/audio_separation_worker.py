"""Tarea Qt de separación de voces fuera del hilo de interfaz."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal, Slot



class AudioSeparationSignals(QObject):
    completed = Signal(str, str)
    failed = Signal(str, str)


class AudioSeparationWorker(QRunnable):
    """Ejecuta Demucs localmente y notifica el clip y el archivo de voz creado."""

    def __init__(
        self,
        clip_id: str,
        source_path: str | Path,
        output_directory: str | Path,
    ) -> None:
        super().__init__()
        self.clip_id = str(clip_id)
        self.source_path = Path(source_path)
        self.output_directory = Path(output_directory)
        self.signals = AudioSeparationSignals()
        self.setAutoDelete(False)

    @Slot()
    def run(self) -> None:
        # El adaptador y sus dependencias se cargan solo cuando el usuario
        # inicia una separación, no durante el arranque normal del editor.
        from riluma_backend.infrastructure.audio_stem_separation import separate_vocals

        try:
            vocals_path = separate_vocals(
                self.source_path,
                self.output_directory,
            )
        except Exception as exc:
            self.signals.failed.emit(self.clip_id, str(exc))
            return
        self.signals.completed.emit(self.clip_id, str(vocals_path))


__all__ = ["AudioSeparationSignals", "AudioSeparationWorker"]
