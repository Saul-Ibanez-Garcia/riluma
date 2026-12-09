#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Preparación y validación de colas de producción, sin dependencias Qt."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import uuid
from typing import Any, Callable, Mapping

try:
    from . import production_queue
    from .media_runtime import find_ffmpeg, find_ffprobe
    from .reel_constants import AUDIO_EXTS
except ImportError:
    import production_queue
    from media_runtime import find_ffmpeg, find_ffprobe
    from reel_constants import AUDIO_EXTS


@dataclass(frozen=True)
class BatchQueueRequest:
    audio_paths: tuple[str, ...]
    clip_paths: tuple[str, ...]
    music_path: str
    closing_path: str
    watermark_path: str
    options: Mapping[str, Any]
    output_path: str
    profile_dimensions: tuple[int, int, int]
    encoding_quality: str
    clip_trim_ranges: Mapping[str, Any]
    subtitle_srt_path: str
    montage_order: str
    semantic_model_path: str


@dataclass(frozen=True)
class BatchQueueResult:
    state: dict[str, Any] | None = None
    error_title: str = ""
    error_message: str = ""

    @property
    def ok(self) -> bool:
        return self.state is not None and not self.error_title


@dataclass(frozen=True)
class BatchQueueExecution:
    state: dict[str, Any]
    indices: list[int]
    clips: list[Path]
    music: Path | None
    closing_video: Path | None
    settings: dict[str, Any]
    total: int
    initially_succeeded: int


class BatchQueueService:
    """Construye nuevas colas y valida los recursos necesarios para reanudarlas."""

    @staticmethod
    def _normalized_audio_paths(values: tuple[str, ...]) -> list[str]:
        result: list[str] = []
        for value in values:
            path = Path(str(value)).expanduser()
            if not path.is_file() or path.suffix.lower() not in AUDIO_EXTS:
                continue
            normalized = str(path.resolve(strict=False))
            if normalized not in result:
                result.append(normalized)
        return result

    @staticmethod
    def _semantic_model_ready(path_value: str, module_available: Callable[[str], bool]) -> bool:
        model = Path(str(path_value or "")).expanduser() if path_value else None
        return bool(
            model and model.is_dir() and (model / "config.json").is_file()
            and module_available("transformers") and module_available("torch")
        )

    @classmethod
    def create(
        cls,
        request: BatchQueueRequest,
        module_available: Callable[[str], bool],
    ) -> BatchQueueResult:
        audios = cls._normalized_audio_paths(request.audio_paths)
        if not audios:
            return BatchQueueResult(error_title="Lote vacío", error_message="Selecciona uno o varios archivos de narración válidos.")

        clips = [Path(item).expanduser().resolve(strict=False) for item in request.clip_paths]
        if not clips or any(not item.is_file() for item in clips):
            return BatchQueueResult(error_title="Videos no disponibles", error_message="Añade videos fuente válidos y relocaliza cualquier medio faltante antes de generar el lote.")

        options = dict(request.options)
        music = Path(request.music_path).expanduser().resolve(strict=False) if options.get("use_music") and request.music_path else None
        if options.get("use_music") and (not music or not music.is_file()):
            return BatchQueueResult(error_title="Música no disponible", error_message="Selecciona una pista de música válida o desactiva la música de fondo.")

        closing = Path(request.closing_path).expanduser().resolve(strict=False) if request.closing_path else None
        if closing and not closing.is_file():
            return BatchQueueResult(error_title="Video de cierre no disponible", error_message="Relocaliza o quita el video de cierre antes de crear el lote.")

        if not find_ffmpeg() or not find_ffprobe():
            return BatchQueueResult(error_title="FFmpeg no disponible", error_message="No se encontraron FFmpeg y FFprobe.")

        if options.get("subtitles") and options.get("subtitle_mode") == "Texto manual" and not str(options.get("manual_subtitle_text", "")).strip():
            return BatchQueueResult(error_title="Subtítulos vacíos", error_message="Rellena el editor de subtítulos manuales o vuelve al modo Whisper.")
        if options.get("subtitles") and options.get("subtitle_mode") == "Archivo SRT":
            srt = Path(request.subtitle_srt_path).expanduser() if request.subtitle_srt_path else None
            if not srt or not srt.is_file() or srt.suffix.lower() != ".srt":
                return BatchQueueResult(error_title="SRT no disponible", error_message="Selecciona un archivo SRT válido antes de crear el lote.")

        watermark = None
        if options.get("watermark_enabled"):
            if options.get("watermark_mode") == "Texto" and not str(options.get("watermark_text", "")).strip():
                return BatchQueueResult(error_title="Marca de agua vacía", error_message="Escribe el texto de la marca de agua.")
            if options.get("watermark_mode") == "Imagen":
                watermark = Path(request.watermark_path).expanduser().resolve(strict=False) if request.watermark_path else None
                if not watermark or not watermark.is_file():
                    return BatchQueueResult(error_title="Logo no disponible", error_message="Selecciona una imagen válida para la marca de agua.")

        if request.montage_order == "Semántico (CLIP local)" and not cls._semantic_model_ready(request.semantic_model_path, module_available):
            model = Path(request.semantic_model_path).expanduser() if request.semantic_model_path else None
            if not model or not model.is_dir() or not (model / "config.json").is_file():
                return BatchQueueResult(error_title="Modelo CLIP no disponible", error_message="El modo semántico necesita una carpeta local de modelo CLIP válida.")
            return BatchQueueResult(error_title="Dependencias semánticas ausentes", error_message="Este lote necesita PyTorch y Transformers para utilizar CLIP.")

        settings = options
        width, height, fps = request.profile_dimensions
        settings.update({
            "width": width,
            "height": height,
            "fps": fps,
            "crf": {"Alta": 17, "Equilibrada": 19, "Ligera": 23}.get(request.encoding_quality, 19),
            "manual_order": options.get("montage_order") == "Orden de la lista",
            "clip_trim_ranges": dict(request.clip_trim_ranges),
            "subtitle_srt_path": request.subtitle_srt_path,
            "watermark_image": str(watermark) if watermark else "",
        })

        output_base = Path(request.output_path).expanduser().resolve(strict=False) if request.output_path else Path.home() / "reel_final.mp4"
        output_dir = output_base.parent
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
            if not os.access(output_dir, os.W_OK):
                return BatchQueueResult(error_title="Destino no disponible", error_message="No hay permiso de escritura en la carpeta de salida.")
        except OSError as exc:
            return BatchQueueResult(error_title="Destino no disponible", error_message=str(exc))

        input_keys = {os.path.normcase(str(path.resolve(strict=False))) for path in clips}
        for source in (closing, music, watermark):
            if source:
                input_keys.add(os.path.normcase(str(source.resolve(strict=False))))
        queue_items = cls._build_items(audios, output_dir, input_keys)
        shared = {
            "clips": [str(path) for path in clips],
            "music": str(music) if music else "",
            "closing_video": str(closing) if closing else "",
            "settings": settings,
            "output_dir": str(output_dir.resolve(strict=False)),
            "montage_order": request.montage_order,
        }
        try:
            return BatchQueueResult(state=production_queue.create_queue(queue_items, shared))
        except (OSError, TypeError, ValueError) as exc:
            return BatchQueueResult(error_title="No se pudo guardar el lote", error_message=f"No se pudo guardar la cola de producción de forma segura: {exc}")

    @staticmethod
    def _build_items(audios: list[str], output_dir: Path, input_keys: set[str]) -> list[dict[str, str]]:
        reserved: set[str] = set()
        items = []
        for audio in audios:
            candidate = output_dir / f"{Path(audio).stem}_reel.mp4"
            counter = 2
            while (
                candidate.exists()
                or os.path.normcase(str(candidate.resolve(strict=False))) in reserved
                or os.path.normcase(str(candidate.resolve(strict=False))) in input_keys
            ):
                candidate = output_dir / f"{Path(audio).stem}_reel_{counter}.mp4"
                counter += 1
            output = str(candidate.resolve(strict=False))
            reserved.add(os.path.normcase(output))
            items.append({"id": uuid.uuid4().hex, "audio": audio, "output": output})
        return items

    @classmethod
    def prepare_resume(
        cls,
        raw_state: Mapping[str, Any] | None,
        module_available: Callable[[str], bool],
    ) -> tuple[BatchQueueExecution | None, tuple[str, str] | None]:
        state = dict(raw_state or {})
        indices = production_queue.resumable_indices(state)
        if not state or not indices:
            return None, None

        shared = state.get("shared", {})
        clips = [Path(item).expanduser().resolve(strict=False) for item in shared.get("clips", [])]
        music_raw = str(shared.get("music", "") or "")
        closing_raw = str(shared.get("closing_video", "") or "")
        settings = dict(shared.get("settings", {}))
        music = Path(music_raw).expanduser().resolve(strict=False) if music_raw else None
        closing = Path(closing_raw).expanduser().resolve(strict=False) if closing_raw else None

        if not clips or any(not path.is_file() for path in clips):
            return None, ("Videos no disponibles", "La cola guardada contiene videos ausentes. Relocaliza los videos y crea una nueva tanda.")
        for index in indices:
            task = state["items"][index]
            audio = Path(task["audio"]).expanduser().resolve(strict=False)
            if not audio.is_file():
                return None, ("Narración no disponible", f"No se encuentra la narración: {audio.name}")
            output_parent = Path(task["output"]).expanduser().resolve(strict=False).parent
            try:
                output_parent.mkdir(parents=True, exist_ok=True)
                if not os.access(output_parent, os.W_OK):
                    raise OSError("La carpeta no permite escritura.")
            except OSError as exc:
                return None, ("Destino no disponible", f"{output_parent}: {exc}")

        if settings.get("use_music") and (not music or not music.is_file()):
            return None, ("Música no disponible", "No se encuentra la pista musical guardada en la cola.")
        if settings.get("subtitles") and settings.get("subtitle_mode") == "Archivo SRT":
            srt = Path(str(settings.get("subtitle_srt_path", "") or "")).expanduser()
            if not srt.is_file() or srt.suffix.lower() != ".srt":
                return None, ("SRT no disponible", "La cola guardada necesita el archivo SRT original. Restáuralo en su ruta o crea una nueva tanda.")
        if closing and not closing.is_file():
            return None, ("Cierre no disponible", "No se encuentra el video de cierre guardado en la cola.")
        if settings.get("watermark_enabled") and settings.get("watermark_mode") == "Imagen":
            watermark = Path(str(settings.get("watermark_image", "") or "")).expanduser()
            if not watermark.is_file():
                return None, ("Marca de agua no disponible", "No se encuentra la imagen de marca de agua guardada en la cola.")
        if not find_ffmpeg() or not find_ffprobe():
            return None, ("FFmpeg no disponible", "No se encontraron FFmpeg y FFprobe para continuar la cola.")
        if settings.get("montage_order") == "Semántico (CLIP local)" and not cls._semantic_model_ready(
            str(settings.get("semantic_model_path", "") or ""), module_available
        ):
            model_path = Path(str(settings.get("semantic_model_path", "") or "")).expanduser()
            if not model_path.is_dir() or not (model_path / "config.json").is_file():
                return None, ("Modelo CLIP no disponible", "La cola necesita la carpeta del modelo CLIP que se configuró al crearla.")
            return None, ("Dependencias CLIP no disponibles", "Esta cola necesita PyTorch y Transformers.")

        total = len(state.get("items", []))
        initially_succeeded = sum(item.get("status") == "succeeded" for item in state.get("items", []))
        return BatchQueueExecution(state, indices, clips, music, closing, settings, total, initially_succeeded), None


__all__ = ["BatchQueueRequest", "BatchQueueResult", "BatchQueueExecution", "BatchQueueService"]
