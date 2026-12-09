"""Modelos de dominio para planificación narrativa de escenas."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class SceneAnalysisCommand:
    audio_path: Path
    clips: tuple[Path, ...]
    model_path: Path
    context: str = ""
    shot_duration: float = 4.0
    framing: str = "Rellenar y recortar"
    width: int = 1080
    height: int = 1920
    trim_ranges: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    closing_video: Path | None = None
    whisper_model: str = "medium"
    whisper_language: str = "es"
    whisper_prompt: str = ""
    whisper_accuracy: str = "balanced"

    def __post_init__(self) -> None:
        audio = Path(self.audio_path).expanduser()
        clips = tuple(Path(item).expanduser() for item in self.clips)
        model = Path(self.model_path).expanduser()
        duration = float(self.shot_duration)
        width, height = int(self.width), int(self.height)
        if not clips:
            raise ValueError("La planificación de escenas requiere al menos un video.")
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("La duración de plano debe ser positiva y finita.")
        if width <= 0 or height <= 0:
            raise ValueError("Las dimensiones de salida deben ser positivas.")
        object.__setattr__(self, "audio_path", audio)
        object.__setattr__(self, "clips", clips)
        object.__setattr__(self, "model_path", model)
        object.__setattr__(self, "shot_duration", duration)
        object.__setattr__(self, "width", width)
        object.__setattr__(self, "height", height)
        object.__setattr__(self, "context", str(self.context or ""))
        object.__setattr__(self, "framing", str(self.framing or ""))
        object.__setattr__(self, "trim_ranges", {
            str(key): dict(value) for key, value in self.trim_ranges.items()
            if isinstance(value, Mapping)
        })
        if self.closing_video is not None:
            object.__setattr__(self, "closing_video", Path(self.closing_video).expanduser())
        object.__setattr__(self, "whisper_model", str(self.whisper_model or "medium"))
        object.__setattr__(self, "whisper_language", str(self.whisper_language or "es"))
        object.__setattr__(self, "whisper_prompt", str(self.whisper_prompt or "")[:650])
        object.__setattr__(self, "whisper_accuracy", str(self.whisper_accuracy or "balanced"))
