#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validación y ejecución en segundo plano del renderizado de Riluma."""
from __future__ import annotations

import importlib.util
import logging
import os
import shutil
import threading
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

try:
    from . import delivery_pack
    from .media_runtime import GenerationCancelled, find_ffmpeg, find_ffprobe, probe_media
    from .reel_constants import VIDEO_EXTS
    from .subtitle_sidecar import detach_matching_srt_sidecar
except ImportError:
    import delivery_pack
    from media_runtime import GenerationCancelled, find_ffmpeg, find_ffprobe, probe_media
    from reel_constants import VIDEO_EXTS
    from subtitle_sidecar import detach_matching_srt_sidecar


class GenerationValidationError(ValueError):
    """Entrada que impide iniciar un trabajo de renderizado."""

    def __init__(self, message: str, code: str = "invalid") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class GenerationJob:
    audio: Path
    clips: tuple[Path, ...]
    music: Path | None
    output: Path
    settings: dict[str, Any]
    closing_video: Path | None = None
    watermark_image: Path | None = None
    preview: bool = False


def _validate_media_sources(
    audio: Path | None,
    clips: list[Path],
    music: Path | None,
    closing: Path | None,
    output: Path | None,
    options: Mapping[str, Any],
) -> None:
    if not audio or not audio.is_file():
        raise GenerationValidationError("Selecciona un archivo de narración válido.")
    if not clips:
        raise GenerationValidationError("Añade al menos un clip de video.")
    missing = [str(path) for path in clips if not path.is_file()]
    if missing:
        raise GenerationValidationError(
            "Algunos videos ya no existen o no se pueden leer:\n\n" + "\n".join(missing[:5])
        )
    if options.get("use_music") and (not music or not music.is_file()):
        raise GenerationValidationError("Selecciona una pista de música válida o desactiva la música de fondo.")
    if closing and (not closing.is_file() or closing.suffix.lower() not in VIDEO_EXTS):
        raise GenerationValidationError("Selecciona un video de cierre válido o quítalo.")
    if not output:
        raise GenerationValidationError("Selecciona dónde guardar el Reel.")
    if output.suffix.lower() != ".mp4":
        raise GenerationValidationError("El archivo de salida debe tener la extensión .mp4.")


def _validate_output_directory(output: Path) -> Path:
    output_parent = output.expanduser().parent
    if output_parent.exists() and not output_parent.is_dir():
        raise GenerationValidationError("La carpeta de salida seleccionada no es un directorio válido.")
    if output_parent.exists() and not os.access(output_parent, os.W_OK):
        raise GenerationValidationError(
            "No tienes permiso de escritura en la carpeta de salida. Elige otra ubicación."
        )
    return output_parent


def _nearest_existing_directory(path: Path) -> Path:
    """Resuelve una ruta de almacenamiento hasta un directorio existente."""
    candidate = Path(path).expanduser()
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    if candidate.is_file():
        candidate = candidate.parent
    return candidate


def _check_storage_capacity(label: str, path: Path, required_bytes: int) -> None:
    """Comprueba espacio y permisos del volumen que realmente recibirá los temporales."""
    probe = _nearest_existing_directory(path)
    if not probe.is_dir():
        raise GenerationValidationError(
            f"No se puede utilizar el almacenamiento {label}: {probe} no es un directorio."
        )
    if not os.access(probe, os.W_OK):
        raise GenerationValidationError(
            f"No hay permiso de escritura en el almacenamiento {label}: {probe}."
        )
    free_bytes = shutil.disk_usage(probe).free
    if free_bytes < required_bytes:
        raise GenerationValidationError(
            f"Espacio libre insuficiente en el almacenamiento {label} ({probe}).\n"
            f"Disponible: {free_bytes / 1024**2:.0f} MiB; recomendado para este trabajo: "
            f"{required_bytes / 1024**2:.0f} MiB. Libera espacio o elige otra carpeta."
        )


def _validate_narration_and_disk_space(audio: Path, output_parent: Path) -> None:
    try:
        narration_duration, narration_types = probe_media(audio, "audio")
        if "audio" not in narration_types:
            raise GenerationValidationError(
                "El archivo de narración no contiene una pista de audio utilizable."
            )

        # El render conserva segmentos, vídeo unido y exportación final. Es
        # necesario comprobar tanto el volumen de destino como el temporal:
        # tempfile.TemporaryDirectory usa TMPDIR/TEMP, que puede ser otro disco.
        estimated_required = int(384 * 1024**2 + max(0.0, narration_duration) * 0.6 * 1024**2)
        temporary_parent = Path(tempfile.gettempdir())
        _check_storage_capacity("de destino", output_parent, estimated_required)
        if _nearest_existing_directory(temporary_parent) != _nearest_existing_directory(output_parent):
            _check_storage_capacity("temporal de renderizado", temporary_parent, estimated_required)
    except GenerationValidationError:
        raise
    except Exception as exc:
        raise GenerationValidationError(
            f"No se pudo comprobar la narración o el espacio libre: {exc}"
        ) from exc


def _validate_subtitle_settings(options: Mapping[str, Any], subtitle_srt_path: str) -> None:
    if options.get("subtitles") and options.get("subtitle_mode") == "Texto manual":
        if not str(options.get("manual_subtitle_text", "")).strip():
            raise GenerationValidationError(
                "El editor de subtítulos está en modo manual, pero el texto está vacío."
            )
    if options.get("subtitles") and options.get("subtitle_mode") == "Archivo SRT":
        subtitle_path = Path(subtitle_srt_path).expanduser() if subtitle_srt_path else None
        if not subtitle_path or not subtitle_path.is_file() or subtitle_path.suffix.lower() != ".srt":
            raise GenerationValidationError("Selecciona un archivo de subtítulos SRT válido.")


def _validate_watermark_settings(
    options: Mapping[str, Any], watermark_image: Path | None
) -> None:
    if not options.get("watermark_enabled"):
        return
    if options.get("watermark_mode") == "Texto" and not str(options.get("watermark_text", "")).strip():
        raise GenerationValidationError("Escribe el texto para la marca de agua.")
    if options.get("watermark_mode") == "Imagen" and (not watermark_image or not watermark_image.is_file()):
        raise GenerationValidationError("Selecciona una imagen válida para la marca de agua.")


def _validate_semantic_dependencies(
    montage_order: str, semantic_model_path: str
) -> None:
    if montage_order != "Semántico (CLIP local)":
        return
    model_dir = Path(semantic_model_path).expanduser() if semantic_model_path else None
    if not model_dir or not model_dir.is_dir() or not (model_dir / "config.json").is_file():
        raise GenerationValidationError(
            "El modo semántico necesita una carpeta local de modelo CLIP válida. "
            "Elige la carpeta del modelo o cambia el orden de montaje."
        )
    if not importlib.util.find_spec("transformers") or not importlib.util.find_spec("torch"):
        raise GenerationValidationError(
            "El modo semántico necesita Torch y Transformers. Consulta requirements-ai.txt "
            "y LEEME.md para instalar las dependencias opcionales."
        )


def _validate_output_is_not_a_source(
    audio: Path,
    clips: list[Path],
    music: Path | None,
    closing: Path | None,
    watermark_image: Path | None,
    output: Path,
) -> None:
    sources = [audio, *clips]
    sources.extend(path for path in (music, closing, watermark_image) if path)
    try:
        output_key = os.path.normcase(str(output.resolve(strict=False)))
        for source in sources:
            if output_key == os.path.normcase(str(source.resolve(strict=False))):
                raise GenerationValidationError(
                    f"El archivo de salida no puede coincidir con un archivo de entrada:\n{source}"
                )
    except OSError as exc:
        raise GenerationValidationError(f"No se pudieron verificar las rutas de archivo: {exc}") from exc


def validate_generation_inputs(
    audio: Path | None,
    clips: list[Path],
    music: Path | None,
    closing: Path | None,
    output: Path | None,
    watermark_image: Path | None,
    options: Mapping[str, Any],
    subtitle_srt_path: str,
    montage_order: str,
    semantic_model_path: str,
    overwrite_confirmed: bool,
) -> None:
    """Valida fuentes, destino, espacio, opciones y dependencias antes de renderizar."""
    _validate_media_sources(audio, clips, music, closing, output, options)
    output_parent = _validate_output_directory(output)
    if not find_ffmpeg() or not find_ffprobe():
        raise GenerationValidationError(
            "No se encontraron FFmpeg y FFprobe. Comprueba que estén instalados y disponibles en PATH."
        )
    _validate_narration_and_disk_space(audio, output_parent)
    _validate_subtitle_settings(options, subtitle_srt_path)
    _validate_watermark_settings(options, watermark_image)
    _validate_semantic_dependencies(montage_order, semantic_model_path)
    _validate_output_is_not_a_source(audio, clips, music, closing, watermark_image, output)
    if output.exists() and not overwrite_confirmed:
        raise GenerationValidationError("Confirma que deseas reemplazar el archivo de destino.", code="overwrite")

def build_generation_settings(
    options: Mapping[str, Any],
    profile_dimensions: tuple[int, int, int],
    encoding_quality: str,
    preview: bool,
    subtitle_srt_path: str,
    clip_trims: Mapping[str, Mapping[str, Any]],
    watermark_image: Path | None,
) -> dict[str, Any]:
    """Crea una copia estable de los ajustes para el hilo de renderizado."""
    settings = dict(options)
    settings.setdefault("montage_order", "AutoDirector (edición inteligente)")
    width, height, fps = profile_dimensions
    if preview:
        scale = min(1.0, 960.0 / max(width, height))
        width = max(2, int(round(width * scale / 2.0)) * 2)
        height = max(2, int(round(height * scale / 2.0)) * 2)
        fps = min(fps, 30)
    settings.update({
        "width": width,
        "height": height,
        "fps": fps,
        "crf": 27 if preview else {"Alta": 17, "Equilibrada": 19, "Ligera": 23}.get(encoding_quality, 19),
        "manual_order": options.get("montage_order") == "Orden de la lista",
        "subtitles": bool(options.get("subtitles", True)),
        "subtitle_mode": str(options.get("subtitle_mode", "Automáticos (Whisper)")),
        "manual_subtitle_text": str(options.get("manual_subtitle_text", "")),
        "subtitle_srt_path": subtitle_srt_path,
        "subtitle_font_scale": float(options.get("subtitle_font_scale", 1.0)),
        "subtitle_position": str(options.get("subtitle_position", "Abajo")),
        "subtitle_style": str(options.get("subtitle_style", "Karaoke")),
        "clip_trim_ranges": {key: dict(value) for key, value in clip_trims.items()},
        "music_volume": float(options.get("music_volume", 0.12)),
        "transitions": True,
        "auto_transitions": True,
        "framing": str(options.get("framing", "Rellenar y recortar")),
        "watermark_enabled": bool(options.get("watermark_enabled", False)),
        "watermark_mode": str(options.get("watermark_mode", "Texto")),
        "watermark_text": str(options.get("watermark_text", "")),
        "watermark_image": str(watermark_image) if watermark_image else "",
        "watermark_position": str(options.get("watermark_position", "Abajo derecha")),
        "watermark_opacity": float(options.get("watermark_opacity", 0.85)),
        "watermark_size": float(options.get("watermark_size", 25.0)),
    })
    return settings


class ReelGenerationService:
    """Prepara y ejecuta exportaciones usando un puerto de render inyectable."""

    def __init__(self, renderer=None) -> None:
        if renderer is None:
            from riluma_backend.infrastructure.adapters import LegacyRenderAdapter
            renderer = LegacyRenderAdapter()
        self._renderer = renderer

    @staticmethod
    def prepare_job(
        audio: str | Path | None,
        clips: tuple[str | Path, ...] | list[str | Path],
        music: str | Path | None,
        closing_video: str | Path | None,
        output: str | Path | None,
        watermark_image: str | Path | None,
        options: Mapping[str, Any],
        profile_dimensions: tuple[int, int, int],
        encoding_quality: str,
        preview: bool,
        subtitle_srt_path: str,
        clip_trims: Mapping[str, Mapping[str, Any]],
        montage_order: str,
        semantic_model_path: str,
        overwrite_confirmed: bool,
    ) -> GenerationJob:
        """Valida entradas y construye una instantánea inmutable para el trabajador."""
        audio_path = Path(audio).expanduser() if audio else None
        clip_paths = [Path(item).expanduser() for item in clips]
        music_path = Path(music).expanduser() if music else None
        closing_path = Path(closing_video).expanduser() if closing_video else None
        output_path = Path(output).expanduser() if output else None
        watermark_path = Path(watermark_image).expanduser() if watermark_image else None
        stable_options = dict(options)

        validate_generation_inputs(
            audio=audio_path,
            clips=clip_paths,
            music=music_path,
            closing=closing_path,
            output=output_path,
            watermark_image=watermark_path,
            options=stable_options,
            subtitle_srt_path=subtitle_srt_path,
            montage_order=montage_order,
            semantic_model_path=semantic_model_path,
            overwrite_confirmed=overwrite_confirmed,
        )
        if audio_path is None or output_path is None:
            raise GenerationValidationError("Selecciona una narración y un destino de salida válidos.")

        settings = build_generation_settings(
            options=stable_options,
            profile_dimensions=profile_dimensions,
            encoding_quality=encoding_quality,
            preview=preview,
            subtitle_srt_path=subtitle_srt_path,
            clip_trims=clip_trims,
            watermark_image=watermark_path,
        )
        return GenerationJob(
            audio=audio_path.resolve(strict=False),
            clips=tuple(path.resolve(strict=False) for path in clip_paths),
            music=music_path.resolve(strict=False) if music_path else None,
            output=output_path.resolve(strict=False),
            settings=settings,
            closing_video=closing_path.resolve(strict=False) if closing_path else None,
            watermark_image=watermark_path.resolve(strict=False) if watermark_path else None,
            preview=bool(preview),
        )

    def start(
        self,
        job: GenerationJob,
        cancel_event: threading.Event,
        on_log: Callable[[str], None],
        on_progress: Callable[[int, str], None],
        on_finished: Callable[[str, str], None],
        on_subtitle_renamed: Callable[[str, str], None],
        logger: logging.Logger,
    ) -> threading.Thread:
        worker = threading.Thread(
            target=self._run,
            args=(job, cancel_event, on_log, on_progress, on_finished, on_subtitle_renamed, logger, self._renderer),
            name="RilumaWorker",
            daemon=True,
        )
        worker.start()
        return worker

    @staticmethod
    def _run(
        job: GenerationJob,
        cancel_event: threading.Event,
        on_log: Callable[[str], None],
        on_progress: Callable[[int, str], None],
        on_finished: Callable[[str, str], None],
        on_subtitle_renamed: Callable[[str, str], None],
        logger: logging.Logger,
        renderer=None,
    ) -> None:
        package_notice = ""
        try:
            job.output.parent.mkdir(parents=True, exist_ok=True)
            if renderer is None:
                # Compatibilidad para llamadas directas al método _run en instalaciones antiguas.
                try:
                    from .reel_core import build_reel
                except ImportError:
                    from reel_core import build_reel
                build_reel(
                    job.audio, list(job.clips), job.music, job.output, job.settings, on_log, cancel_event,
                    closing_video=job.closing_video, progress_callback=on_progress,
                )
            else:
                from riluma_backend.domain.models import RenderRequest
                from riluma_backend.application.use_cases import RenderProject

                request = RenderRequest(
                    audio_path=job.audio,
                    clips=job.clips,
                    music_path=job.music,
                    output_path=job.output,
                    settings=job.settings,
                    closing_video_path=job.closing_video,
                )
                RenderProject(renderer).execute(request, on_log, cancel_event, on_progress)
            if job.settings.get("subtitles", True):
                package_notice += ReelGenerationService._detach_matching_sidecar(
                    job, on_log, on_subtitle_renamed
                )
            if not job.preview:
                package_notice += ReelGenerationService._create_delivery_package(job, on_log, logger)
            on_finished("success", f"El Reel se creó correctamente:\n{job.output}{package_notice}")
        except GenerationCancelled:
            on_finished("cancelled", "Generación cancelada de forma segura.")
        except Exception as exc:
            logger.exception("Falló la generación del Reel")
            on_log("ERROR: " + str(exc))
            on_finished("error", str(exc))

    @staticmethod
    def _detach_matching_sidecar(
        job: GenerationJob,
        on_log: Callable[[str], None],
        on_subtitle_renamed: Callable[[str, str], None],
    ) -> str:
        try:
            result = detach_matching_srt_sidecar(job.output, subtitles_enabled=True)
            if not result:
                return ""
            old_srt, new_srt = result
            selected_srt = str(job.settings.get("subtitle_srt_path", "") or "")
            selected_key = os.path.normcase(str(Path(selected_srt).expanduser().resolve(strict=False))) if selected_srt else ""
            old_key = os.path.normcase(str(Path(old_srt).resolve(strict=False)))
            if selected_key == old_key:
                job.settings["subtitle_srt_path"] = new_srt
                on_subtitle_renamed(old_srt, new_srt)
            note = (
                f"Se conservó el SRT auxiliar como {Path(new_srt).name} para evitar que los reproductores "
                "lo carguen encima de los subtítulos incrustados. El contenido no se perdió."
            )
            on_log("AVISO: " + note.replace("\n", " "))
            return "\n" + note
        except OSError as exc:
            note = (
                f"No se pudo renombrar el SRT auxiliar {job.output.with_suffix('.srt').name}: {exc}. "
                "Si aparecen subtítulos duplicados al reproducir, cambia el nombre del SRT externo "
                "o desactívalo en el reproductor."
            )
            on_log("AVISO: " + note)
            return "\nAVISO: " + note

    @staticmethod
    def _create_delivery_package(
        job: GenerationJob,
        on_log: Callable[[str], None],
        logger: logging.Logger,
    ) -> str:
        try:
            package = delivery_pack.create_delivery_bundle(
                output_path=job.output,
                narration_path=job.audio,
                settings=job.settings,
                video_sources=list(job.clips),
                music_path=job.music,
                closing_video=job.closing_video,
                watermark_path=job.watermark_image,
                ffmpeg_path=find_ffmpeg(),
                ffprobe_path=find_ffprobe(),
            )
            notice = f"\nPaquete de publicación: {package['directory']}\nControl técnico: {package['quality_status']}"
            on_log(f"Paquete de publicación: {package['directory']}")
            on_log(f"Control técnico: {package['quality_status']}")
            for warning in package.get("warnings", []):
                on_log("REVISAR: " + str(warning))
            for error in package.get("errors", []):
                on_log("ERROR CONTROL TÉCNICO: " + str(error))
            return notice
        except Exception as exc:
            logger.exception("No se pudo crear el paquete de publicación")
            on_log(f"AVISO: el Reel se exportó, pero no se creó el paquete de publicación: {exc}")
            return ""
