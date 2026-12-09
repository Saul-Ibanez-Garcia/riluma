"""Modelos de dominio puros usados por los casos de uso del backend."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class MediaMetadata:
    path: Path
    duration_seconds: float
    stream_types: frozenset[str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "path", Path(self.path).expanduser())
        duration = float(self.duration_seconds)
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("La duración del medio debe ser un número positivo y finito.")
        normalized = frozenset(str(item).strip().lower() for item in self.stream_types if str(item).strip())
        if not normalized or not normalized.issubset({"audio", "video", "subtitle", "data", "attachment"}):
            raise ValueError("El medio debe declarar al menos un tipo de pista reconocido.")
        object.__setattr__(self, "duration_seconds", duration)
        object.__setattr__(self, "stream_types", normalized)

    @property
    def has_audio(self) -> bool:
        return "audio" in self.stream_types

    @property
    def has_video(self) -> bool:
        return "video" in self.stream_types


@dataclass(frozen=True, slots=True)
class TranscriptWord:
    start_seconds: float
    end_seconds: float
    text: str

    def __post_init__(self) -> None:
        start = float(self.start_seconds)
        end = float(self.end_seconds)
        text = str(self.text or "").strip()
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end < start:
            raise ValueError("Las marcas temporales de la palabra no son válidas.")
        if not text:
            raise ValueError("La palabra transcrita no puede estar vacía.")
        object.__setattr__(self, "start_seconds", start)
        object.__setattr__(self, "end_seconds", end)
        object.__setattr__(self, "text", text)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "TranscriptWord":
        return cls(
            start_seconds=value.get("start", value.get("start_seconds", 0.0)),
            end_seconds=value.get("end", value.get("end_seconds", 0.0)),
            text=str(value.get("word", value.get("text", ""))),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {"start": self.start_seconds, "end": self.end_seconds, "word": self.text}


@dataclass(frozen=True, slots=True)
class TranscriptionSettings:
    model_size: str = "medium"
    language: str = "es"
    prompt: str = ""
    accuracy: str = "balanced"

    def __post_init__(self) -> None:
        allowed_models = {"small", "medium", "large-v3-turbo", "large-v3"}
        if self.model_size not in allowed_models:
            raise ValueError(f"Modelo Whisper no admitido: {self.model_size}")
        if self.accuracy not in {"balanced", "high"}:
            raise ValueError("El perfil de precisión debe ser 'balanced' o 'high'.")
        if self.language not in {"auto", "es", "en", "pt", "ru", "fr", "de", "zh", "ja", "it"}:
            raise ValueError(f"Idioma Whisper no admitido: {self.language}")
        object.__setattr__(self, "prompt", str(self.prompt or "")[:650])


@dataclass(frozen=True, slots=True)
class RenderRequest:
    audio_path: Path
    clips: tuple[Path, ...]
    output_path: Path
    settings: Mapping[str, Any] = field(default_factory=dict)
    music_path: Path | None = None
    closing_video_path: Path | None = None

    def __post_init__(self) -> None:
        audio = Path(self.audio_path).expanduser()
        clips = tuple(Path(item).expanduser() for item in self.clips)
        output = Path(self.output_path).expanduser()
        if not clips:
            raise ValueError("El render requiere al menos un clip de video.")
        if not str(audio):
            raise ValueError("La ruta de narración es obligatoria.")
        if not str(output):
            raise ValueError("La ruta de salida es obligatoria.")
        object.__setattr__(self, "audio_path", audio)
        object.__setattr__(self, "clips", clips)
        object.__setattr__(self, "output_path", output)
        object.__setattr__(self, "settings", dict(self.settings))
        if self.music_path is not None:
            object.__setattr__(self, "music_path", Path(self.music_path).expanduser())
        if self.closing_video_path is not None:
            object.__setattr__(self, "closing_video_path", Path(self.closing_video_path).expanduser())


@dataclass(frozen=True, slots=True)
class ProjectSnapshot:
    project_name: str
    paths: Mapping[str, Any]
    options: Mapping[str, Any]
    generation: Mapping[str, Any] = field(default_factory=dict)
    clip_trims: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        name = str(self.project_name or "").strip()
        if not name:
            raise ValueError("El proyecto debe tener un nombre.")
        if not isinstance(self.paths, Mapping) or not isinstance(self.options, Mapping):
            raise ValueError("Las rutas y opciones del proyecto deben ser mapas.")
        if not isinstance(self.generation, Mapping) or not isinstance(self.clip_trims, Mapping):
            raise ValueError("Los datos de generación y recortes deben ser mapas.")
        object.__setattr__(self, "project_name", name)
        object.__setattr__(self, "paths", dict(self.paths))
        object.__setattr__(self, "options", dict(self.options))
        object.__setattr__(self, "generation", dict(self.generation))
        object.__setattr__(self, "clip_trims", dict(self.clip_trims))

    def to_payload(self) -> dict[str, Any]:
        return {
            "format": "riluma-project",
            "schema_version": 1,
            "project_name": self.project_name,
            "paths": dict(self.paths),
            "options": dict(self.options),
            "generation": dict(self.generation),
            "clip_trims": dict(self.clip_trims),
        }
