#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Inspección, normalización y validación de fuentes del render."""
from __future__ import annotations

import os
import math
from pathlib import Path
from typing import Any

from audio_visual_analysis import deduplicate_identical_files, deduplicate_visually_similar_files
from auto_director import configure_auto_director
from media_runtime import _check_cancel, probe_media
from render_pipeline_models import SourceAnalysis
from transcription import _words_to_plain_text, transcribe_words
from transition_engine import analyze_music_beats


def _resolve_source_paths(audio: str | Path, music: str | Path | None,
                          clips: list[str | Path], output: str | Path,
                          settings: dict[str, Any], closing_video: str | Path | None
                          ) -> tuple[Path, Path | None, list[Path], Path | None]:
    resolved_audio = Path(audio).resolve()
    resolved_music = Path(music).resolve() if music else None
    resolved_clips = [Path(item).resolve() for item in clips]
    resolved_closing = Path(closing_video).resolve() if closing_video else None
    source_paths = [resolved_audio, *resolved_clips]
    if resolved_music:
        source_paths.append(resolved_music)
    if resolved_closing:
        source_paths.append(resolved_closing)

    if settings.get("watermark_enabled", False) and settings.get("watermark_mode", "Texto") == "Imagen":
        image_source = str(settings.get("watermark_image", "") or "").strip()
        if image_source:
            source_paths.append(Path(image_source).resolve())

    output_key = os.path.normcase(str(Path(output).resolve()))
    for source in source_paths:
        if output_key == os.path.normcase(str(source)):
            raise RuntimeError(f"El archivo de salida no puede coincidir con un archivo de entrada: {source}")
    return resolved_audio, resolved_music, resolved_clips, resolved_closing


def _analyze_narration(audio: Path, duration: float, settings: dict[str, Any],
                       log, cancel_event, semantic_mode: bool
                       ) -> list[dict[str, Any]] | None:
    narration_words = None
    transcription_attempted = False
    if semantic_mode:
        if not settings.get("semantic_model_path"):
            raise RuntimeError("El montaje semántico requiere seleccionar una carpeta local de modelo CLIP.")
        log("Transcribiendo la narración para alinear visualmente las escenas con cada tramo del discurso…")
        transcription_attempted = True
        try:
            narration_words = transcribe_words(
                audio, log, cancel_event,
                model_size=settings.get("whisper_model", "medium"),
                language=settings.get("whisper_language", "es"),
                prompt=settings.get("whisper_prompt", ""),
                accuracy=settings.get("whisper_accuracy", "balanced"),
            )
            settings["_delivery_transcript_text"] = _words_to_plain_text(narration_words)
            _record_narration_timing(narration_words, duration, settings)
        except Exception as exc:
            if not settings.get("_autodirector_requested") or (cancel_event is not None and cancel_event.is_set()):
                raise
            settings["montage_order"] = "Automático (calidad y variedad)"
            settings["_autodirector_active"] = False
            log(
                "AutoDirector: no se pudo transcribir la narración para el análisis semántico. "
                "Se continuará con el montaje automático y la mezcla disponible. "
                f"Detalle: {exc}"
            )

    if narration_words is None and bool(settings.get("auto_transitions", True)) and not transcription_attempted:
        try:
            narration_words = transcribe_words(
                audio, log, cancel_event,
                model_size=settings.get("whisper_model", "medium"),
                language=settings.get("whisper_language", "es"),
                prompt=settings.get("whisper_prompt", ""),
                accuracy=settings.get("whisper_accuracy", "balanced"),
            )
        except Exception as exc:
            _check_cancel(cancel_event)
            log("Aviso: no se pudo analizar el ritmo de la narración; se usará el análisis visual y musical. "
                f"Detalle: {exc}")

    if narration_words and not settings.get("_delivery_transcript_text"):
        settings["_delivery_transcript_text"] = _words_to_plain_text(narration_words)
    if narration_words and not settings.get("_riluma_narration_timing"):
        _record_narration_timing(narration_words, duration, settings)
    return narration_words




def _record_narration_timing(words, duration: float, settings: dict[str, Any]) -> None:
    """Conserva solo marcas temporales locales para revisar sincronía y cierre.

    El texto se mantiene dentro del trabajo en memoria para agrupar cues, pero el
    informe final solo publica conteos y métricas, nunca las palabras reconocidas.
    """
    import re
    timing = []
    for item in words or []:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start", 0.0))
            end = float(item.get("end", 0.0))
        except (TypeError, ValueError, OverflowError):
            continue
        token = str(item.get("word", "") or "").strip()
        if not token or not (math.isfinite(start) and math.isfinite(end)) or start < 0 or end <= start:
            continue
        timing.append({
            "start": start, "end": end, "word": token,
            "terminal": bool(re.search(r"[.!?…][\"'”’）)\]]*$", token)),
        })
    timing.sort(key=lambda value: (value["start"], value["end"]))
    if timing:
        settings["_riluma_narration_timing"] = timing
        settings["_riluma_narration_duration"] = max(0.0, float(duration))


def _inspect_closing_video(closing_video: Path | None, log) -> tuple[float, bool]:
    if closing_video is None:
        return 0.0, False
    if not closing_video.is_file():
        raise RuntimeError(f"El video de cierre no existe o no se puede leer: {closing_video}")
    duration, stream_types = probe_media(closing_video, "video")
    if "video" not in stream_types or duration <= 0.1:
        raise RuntimeError("El video de cierre no contiene una pista de video válida o es demasiado corto.")
    has_audio = "audio" in stream_types
    log(f"Video de cierre: {closing_video.name} · {duration:.2f} segundos.")
    if has_audio:
        log("El audio original del video de cierre se conservará y se mezclará al final.")
    return duration, has_audio


def _inspect_music(music: Path | None, duration: float, log, cancel_event,
                   ffmpeg: str) -> list[float]:
    if music is None:
        return []
    _music_duration, stream_types = probe_media(music, "audio")
    if "audio" not in stream_types:
        raise RuntimeError("El archivo de música no contiene una pista de audio.")
    return analyze_music_beats(music, duration, log, cancel_event, ffmpeg=ffmpeg)


def _collect_unique_clips(clips: list[Path], closing_video: Path | None,
                          log, cancel_event) -> list[tuple[Path, float]]:
    valid_clips: list[tuple[Path, float]] = []
    seen_clip_paths: set[str] = set()
    closing_key = os.path.normcase(str(closing_video.resolve())) if closing_video else None

    for clip in clips:
        _check_cancel(cancel_event)
        clip_key = os.path.normcase(str(clip))
        if clip_key == closing_key:
            log(f"El video {clip.name} se reservará para el cierre y no se usará también en el montaje principal.")
            continue
        if clip_key in seen_clip_paths:
            log(f"Aviso: se descarta una selección duplicada de {clip.name}.")
            continue
        seen_clip_paths.add(clip_key)
        if not clip.is_file():
            log(f"Aviso: se omite un clip que ya no existe: {clip}")
            continue
        try:
            clip_duration, stream_types = probe_media(clip, "video")
            if "video" not in stream_types or clip_duration <= 0.5:
                log(f"Aviso: se omite {clip.name}; no contiene video utilizable o dura menos de 0.5 s.")
                continue
            valid_clips.append((clip, clip_duration))
        except Exception as exc:
            log(f"Aviso: se omite {clip.name}: {exc}")

    if not valid_clips:
        raise RuntimeError(
            "Ningún clip fuente único contiene video utilizable. Añade clips distintos; "
            "el video de cierre no puede reutilizarse también en el montaje principal."
        )

    reserved_paths = [closing_video] if closing_video else []
    valid_clips = deduplicate_identical_files(valid_clips, log, reserved_paths=reserved_paths)
    valid_clips = deduplicate_visually_similar_files(
        valid_clips, log, reserved_paths=reserved_paths, cancel_event=cancel_event
    )
    if not valid_clips:
        if closing_video:
            raise RuntimeError(
                "Todos los videos principales eran duplicados del cierre o copias exactas entre sí. "
                "Añade fuentes diferentes para respetar la regla de no repetir videos."
            )
        raise RuntimeError("Los videos seleccionados eran duplicados binarios; añade fuentes diferentes.")
    return valid_clips


def analyze_render_sources(audio, clips, music, output, settings, log,
                           cancel_event=None, closing_video=None, ffmpeg: str | None = None
                           ) -> SourceAnalysis:
    """Analiza todos los medios y devuelve fuentes listas para planificar el montaje."""
    resolved_audio, resolved_music, resolved_clips, resolved_closing = _resolve_source_paths(
        audio, music, list(clips or []), output, settings, closing_video
    )
    duration, audio_types = probe_media(resolved_audio, "audio")
    if "audio" not in audio_types:
        raise RuntimeError("El archivo seleccionado como narración no contiene una pista de audio.")
    log(f"Duración de narración: {duration:.2f} segundos.")

    configure_auto_director(settings, log)
    semantic_mode = str(settings.get("montage_order", "")) == "Semántico (CLIP local)"
    narration_words = _analyze_narration(
        resolved_audio, duration, settings, log, cancel_event, semantic_mode
    )
    closing_duration, closing_has_audio = _inspect_closing_video(resolved_closing, log)
    total_duration = duration + closing_duration
    if resolved_closing:
        log(f"Duración final prevista: {total_duration:.2f} segundos.")

    music_beats = _inspect_music(resolved_music, duration, log, cancel_event, ffmpeg or "ffmpeg")
    valid_clips = _collect_unique_clips(resolved_clips, resolved_closing, log, cancel_event)
    return SourceAnalysis(
        audio=resolved_audio,
        music=resolved_music,
        closing_video=resolved_closing,
        duration=duration,
        closing_duration=closing_duration,
        closing_has_audio=closing_has_audio,
        total_duration=total_duration,
        narration_words=narration_words,
        music_beats=music_beats,
        valid_clips=valid_clips,
    )
