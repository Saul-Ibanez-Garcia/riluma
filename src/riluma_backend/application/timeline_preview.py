"""Previsualización ligera e incremental de la línea de tiempo.

El proxy final se concatena desde fragmentos independientes. Cada fragmento se
identifica por el contenido de la porción del montaje que cubre y por el estado
de sus medios fuente; una edición solo obliga a reconstruir los fragmentos
afectados.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import replace
from pathlib import Path
import shutil
import sys
import tempfile
import uuid
import wave
from typing import Callable

from .ports import TimelineRenderRuntimePort
from .timeline_renderer import TimelineRenderError, render_timeline_document
from riluma_backend.domain.timeline_models import (
    AudioKeyframe,
    SpeedKeyframe,
    TimelineAsset,
    TimelineClip,
    TimelineDocument,
    TimelineTrack,
)


class TimelinePreviewCancelled(RuntimeError):
    """La generación incremental de la previsualización fue cancelada."""


def build_ungraded_document(document: TimelineDocument) -> TimelineDocument:
    """Devuelve una vista del proyecto sin corrección de color, sin mutar el original."""
    if not isinstance(document, TimelineDocument):
        raise TypeError("Se esperaba un documento de línea de tiempo válido.")
    tracks = tuple(
        replace(
            track,
            clips=tuple(
                replace(
                    clip,
                    exposure_ev=0.0,
                    contrast=1.0,
                    saturation=1.0,
                    temperature=0.0,
                    tint=0.0,
                    highlights=0.0,
                    shadows=0.0,
                ) if clip.has_color_grading else clip
                for clip in track.clips
            ),
        )
        for track in document.tracks
    )
    if tracks == document.tracks:
        return document
    return replace(document, tracks=tracks)


def build_preview_document(
    document: TimelineDocument,
    *,
    max_width: int = 640,
    max_height: int = 640,
    max_frame_rate: float = 15.0,
) -> TimelineDocument:
    """Reduce resolución/FPS y adapta desplazamientos al espacio del proxy."""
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
    scaled_tracks = tuple(
        replace(
            track,
            clips=tuple(
                replace(
                    clip,
                    position_x=clip.position_x * scale,
                    position_y=clip.position_y * scale,
                    keyframes=tuple(
                        replace(
                            frame,
                            position_x=frame.position_x * scale,
                            position_y=frame.position_y * scale,
                        )
                        for frame in clip.keyframes
                    ),
                )
                for clip in track.clips
            ),
        )
        for track in document.tracks
    )
    return replace(
        document,
        width=width,
        height=height,
        frame_rate=frame_rate,
        tracks=scaled_tracks,
    )


def default_preview_cache_directory() -> Path:
    """Devuelve una caché persistente respetando las rutas habituales del SO."""
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Caches"
    else:
        root = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return root / "Riluma" / "timeline-preview"


def render_timeline_preview(
    document: TimelineDocument,
    output_path: str | Path,
    *,
    runtime: TimelineRenderRuntimePort,
    progress_callback: Callable[[int, str], None] | None = None,
    cancel_event=None,
    log: Callable[[str], None] | None = None,
) -> Path:
    """Genera una composición ligera completa, con vídeo y audio sincronizados."""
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


def build_preview_segment_document(
    document: TimelineDocument,
    start_seconds: float,
    end_seconds: float,
    *,
    cache_directory: str | Path,
) -> TimelineDocument:
    """Extrae una ventana temporal y añade fondo/silencio para fijar su duración."""
    if not isinstance(document, TimelineDocument):
        raise TypeError("Se esperaba un documento de línea de tiempo válido.")
    start = float(start_seconds)
    end = float(end_seconds)
    if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
        raise ValueError("El intervalo del fragmento no es válido.")

    cache_root = Path(cache_directory).expanduser()
    assets_by_id = {asset.asset_id: asset for asset in document.assets}
    used_asset_ids: set[str] = set()
    sliced_tracks: list[TimelineTrack] = []

    for track in sorted(document.tracks, key=lambda item: (item.order, item.track_id)):
        if track.hidden:
            continue
        sliced_clips: list[TimelineClip] = []
        for clip in track.clips:
            if not clip.enabled:
                continue
            overlap_start = max(start, clip.timeline_start)
            overlap_end = min(end, clip.timeline_end)
            if overlap_end - overlap_start <= 1e-9:
                continue

            clip_offset_start = overlap_start - clip.timeline_start
            clip_offset_end = overlap_end - clip.timeline_start
            source_offset_start = clip.source_offset_at_timeline_time(clip_offset_start)
            source_offset_end = clip.source_offset_at_timeline_time(clip_offset_end)
            source_start = clip.source_start + source_offset_start
            source_end = clip.source_start + source_offset_end
            segment_speed_rate = clip.playback_rate_at_source_offset(source_offset_start)
            speed_interpolation = next(
                (
                    frame.interpolation for frame in reversed(clip.speed_keyframes)
                    if frame.time_seconds <= source_offset_start + 1e-6
                ),
                "linear",
            )
            end_speed_interpolation = next(
                (
                    frame.interpolation for frame in reversed(clip.speed_keyframes)
                    if frame.time_seconds <= source_offset_end + 1e-6
                ),
                "linear",
            )
            segment_speed_keyframes = (
                SpeedKeyframe(0.0, segment_speed_rate, speed_interpolation),
                *(
                    replace(
                        frame,
                        time_seconds=frame.time_seconds - source_offset_start,
                    )
                    for frame in clip.speed_keyframes
                    if source_offset_start + 1e-6 < frame.time_seconds
                    < source_offset_end - 1e-6
                ),
                SpeedKeyframe(
                    source_offset_end - source_offset_start,
                    clip.playback_rate_at_source_offset(source_offset_end),
                    end_speed_interpolation,
                ),
            ) if clip.speed_keyframes else ()
            segment_keyframes = clip.keyframes
            if clip.keyframes:
                start_transform = replace(
                    clip.transform_at(clip_offset_start),
                    time_seconds=0.0,
                )
                segment_keyframes = (
                    start_transform,
                    *(
                        replace(
                            frame,
                            time_seconds=frame.time_seconds - clip_offset_start,
                        )
                        for frame in clip.keyframes
                        if clip_offset_start + 1e-6 < frame.time_seconds
                        <= clip_offset_end + 1e-6
                    ),
                )
            audio_keyframes = clip.audio_keyframes
            audio_volume = clip.volume
            if audio_keyframes:
                audio_volume = clip.audio_volume_at(clip_offset_start)
                audio_keyframes = (
                    AudioKeyframe(0.0, audio_volume),
                    *(
                        replace(
                            frame,
                            time_seconds=frame.time_seconds - clip_offset_start,
                        )
                        for frame in clip.audio_keyframes
                        if clip_offset_start + 1e-6 < frame.time_seconds
                        <= clip_offset_end + 1e-6
                    ),
                )
            segment_duration = overlap_end - overlap_start
            removed_tail = max(0.0, clip.duration - clip_offset_end)
            fade_in = max(
                0.0,
                min(
                    segment_duration,
                    clip.fade_in_seconds - max(0.0, clip_offset_start),
                ),
            )
            fade_out = max(
                0.0,
                min(segment_duration, clip.fade_out_seconds - removed_tail),
            )
            if fade_in + fade_out > segment_duration:
                fade_out = max(0.0, segment_duration - fade_in)
            sliced_clips.append(replace(
                clip,
                timeline_start=overlap_start - start,
                source_start=source_start,
                source_end=source_end,
                playback_rate=segment_speed_rate,
                speed_keyframes=segment_speed_keyframes,
                keyframes=segment_keyframes,
                volume=audio_volume,
                audio_keyframes=audio_keyframes,
                fade_in_seconds=fade_in,
                fade_out_seconds=fade_out,
            ))
            used_asset_ids.add(clip.asset_id)

        if sliced_clips:
            sliced_tracks.append(replace(track, clips=tuple(sliced_clips)))

    sliced_assets = [
        asset for asset in document.assets if asset.asset_id in used_asset_ids
    ]
    segment_duration = end - start
    asset_ids = {asset.asset_id for asset in sliced_assets}
    track_ids = {track.track_id for track in sliced_tracks}
    clip_ids = {
        clip.clip_id for track in sliced_tracks for clip in track.clips
    }

    def unique_id(base: str, existing: set[str]) -> str:
        candidate = base
        suffix = 1
        while candidate in existing:
            candidate = f"{base}_{suffix}"
            suffix += 1
        existing.add(candidate)
        return candidate

    assets_directory = cache_root / "synthetic"
    assets_directory.mkdir(parents=True, exist_ok=True)
    black_path = assets_directory / "preview-background.ppm"
    if not black_path.exists():
        black_path.write_bytes(b"P6\n2 2\n255\n" + bytes(12))

    silence_path = assets_directory / f"silence-{segment_duration:.9f}.wav"
    if not silence_path.exists():
        sample_rate = 48000
        sample_count = max(1, round(segment_duration * sample_rate))
        with wave.open(str(silence_path), "wb") as silence_file:
            silence_file.setnchannels(2)
            silence_file.setsampwidth(2)
            silence_file.setframerate(sample_rate)
            silence_file.writeframes(bytes(sample_count * 4))

    background_asset_id = unique_id("__riluma_preview_background_asset__", asset_ids)
    silence_asset_id = unique_id("__riluma_preview_silence_asset__", asset_ids)
    background_track_id = unique_id("__riluma_preview_background_track__", track_ids)
    silence_track_id = unique_id("__riluma_preview_silence_track__", track_ids)
    background_clip_id = unique_id("__riluma_preview_background_clip__", clip_ids)
    silence_clip_id = unique_id("__riluma_preview_silence_clip__", clip_ids)

    sliced_assets.extend((
        TimelineAsset(
            background_asset_id, str(black_path), "image", segment_duration,
            width=2, height=2, frame_rate=document.frame_rate,
        ),
        TimelineAsset(
            silence_asset_id, str(silence_path), "audio", segment_duration,
        ),
    ))

    next_order = max((track.order for track in sliced_tracks), default=-1) + 1
    background_clip = TimelineClip(
        background_clip_id, background_asset_id, background_track_id,
        0.0, 0.0, segment_duration,
    )
    silence_clip = TimelineClip(
        silence_clip_id, silence_asset_id, silence_track_id,
        0.0, 0.0, segment_duration,
    )
    sliced_tracks.extend((
        TimelineTrack(
            background_track_id, "Fondo de previsualización", "video",
            next_order, clips=(background_clip,),
        ),
        TimelineTrack(
            silence_track_id, "Silencio de previsualización", "audio",
            next_order + 1, clips=(silence_clip,),
        ),
    ))

    return TimelineDocument(
        name="Previsualización incremental",
        width=document.width,
        height=document.height,
        frame_rate=document.frame_rate,
        assets=tuple(sliced_assets),
        tracks=tuple(sliced_tracks),
    )


def _segment_cache_key(document: TimelineDocument) -> str:
    source_state = []
    for asset in sorted(document.assets, key=lambda item: item.asset_id):
        path = Path(asset.path).expanduser().resolve(strict=False)
        try:
            stat = path.stat()
            fingerprint = {
                "path": str(path),
                "size": stat.st_size,
                "mtime_ns": stat.st_mtime_ns,
            }
        except OSError:
            fingerprint = {"path": str(path), "missing": True}
        source_state.append(fingerprint)

    payload = {
        "renderer": "riluma-preview-segment-v1",
        "document": document.to_payload(),
        "sources": source_state,
        "video": {"preset": "ultrafast", "crf": 30},
        "audio": {"codec": "aac", "bitrate_kbps": 96},
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _cache_entry_is_valid(
    path: Path,
    expected_duration: float,
    *,
    runtime: TimelineRenderRuntimePort,
    frame_rate: float,
) -> bool:
    try:
        if not path.is_file() or path.stat().st_size <= 0:
            return False
        duration, streams = runtime.probe_media(path, "video")
    except (OSError, RuntimeError, ValueError):
        return False
    tolerance = max(0.15, 2.0 / frame_rate)
    return (
        {"video", "audio"} <= set(streams)
        and duration >= expected_duration - tolerance
        and duration <= expected_duration + tolerance
    )


def _concat_file_entry(path: Path) -> str:
    value = str(path.resolve()).replace("\\", "\\\\").replace("'", "'\\''")
    return f"file '{value}'"


def _check_cancelled(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise TimelinePreviewCancelled("La previsualización fue cancelada.")


def render_timeline_preview_incremental(
    document: TimelineDocument,
    output_path: str | Path,
    *,
    runtime: TimelineRenderRuntimePort,
    cache_directory: str | Path | None = None,
    segment_seconds: float = 2.0,
    progress_callback: Callable[[int, str], None] | None = None,
    cancel_event=None,
    log: Callable[[str], None] | None = None,
) -> Path:
    """Reconstruye solo los fragmentos modificados y concatena el monitor."""
    if not isinstance(document, TimelineDocument):
        raise TypeError("Se esperaba un documento de línea de tiempo válido.")
    if document.duration <= 0:
        raise TimelineRenderError("La línea de tiempo está vacía.")
    try:
        segment_seconds = float(segment_seconds)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("La duración del fragmento debe ser numérica.") from exc
    if not math.isfinite(segment_seconds) or segment_seconds <= 0:
        raise ValueError("La duración del fragmento debe ser mayor que cero.")

    has_timed_audio_effects = any(
        clip.fade_in_seconds > 0.0
        or clip.fade_out_seconds > 0.0
        or bool(clip.audio_keyframes)
        for track in document.tracks
        for clip in track.clips
        if clip.enabled and not track.hidden
    )
    has_clip_audio_processing = any(
        clip.audio_normalize
        or clip.audio_noise_reduction > 0.0
        or bool(clip.voice_denoise_model_path)
        for track in document.tracks
        for clip in track.clips
        if clip.enabled and not track.hidden
    )
    has_ducking_mix = (
        any(track.audio_role == "voice" and not track.muted and not track.hidden
            for track in document.tracks)
        and any(
            track.audio_role == "music" and track.ducking_enabled
            and not track.muted and not track.hidden
            for track in document.tracks
        )
    )
    if (
        document.transitions
        or has_timed_audio_effects
        or has_clip_audio_processing
        or has_ducking_mix
    ):
        report = log or (lambda _message: None)
        reasons = []
        if document.transitions:
            reasons.append("transiciones")
        if has_timed_audio_effects:
            reasons.append("automatización/fundidos de audio")
        if has_clip_audio_processing:
            reasons.append("procesamiento de audio")
        if has_ducking_mix:
            reasons.append("ducking entre voz y música")
        report(
            f"El proyecto contiene {', '.join(reasons)}; se generará una previsualización completa "
            "para conservar exactamente los efectos entre bloques."
        )
        return render_timeline_preview(
            document,
            output_path,
            runtime=runtime,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
            log=report,
        )

    preview = build_preview_document(document)
    cache_root = Path(cache_directory or default_preview_cache_directory()).expanduser()
    cache_root.mkdir(parents=True, exist_ok=True)
    destination = Path(output_path).expanduser().resolve(strict=False)
    if destination.suffix.lower() != ".mp4":
        raise TimelineRenderError("La previsualización incremental genera MP4.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    for asset in document.assets:
        if destination == Path(asset.path).expanduser().resolve(strict=False):
            raise TimelineRenderError("La previsualización no puede sobrescribir un medio fuente.")

    report = log or (lambda _message: None)
    frame_count = max(1, math.ceil(document.duration * preview.frame_rate - 1e-9))
    total_duration = frame_count / preview.frame_rate
    frames_per_segment = max(1, round(segment_seconds * preview.frame_rate))
    segment_duration = frames_per_segment / preview.frame_rate
    segment_count = math.ceil(total_duration / segment_duration)
    ffmpeg_path = runtime.find_ffmpeg()
    if not ffmpeg_path:
        raise TimelineRenderError("No encuentro FFmpeg. Comprueba que esté instalado y en el PATH.")

    report(
        f"Previsualización incremental: {segment_count} bloques de unos "
        f"{segment_duration:.2f} s a {preview.width}×{preview.height}."
    )

    temporary_output = destination.with_name(
        f".{destination.stem}.{uuid.uuid4().hex}.tmp{destination.suffix}"
    )
    try:
        with tempfile.TemporaryDirectory(
            prefix="riluma-preview-build-", dir=destination.parent,
        ) as temporary_directory:
            temporary_root = Path(temporary_directory)
            segment_paths: list[Path] = []

            for index in range(segment_count):
                _check_cancelled(cancel_event)
                start = index * segment_duration
                end = min(total_duration, start + segment_duration)
                current_duration = end - start
                segment_document = build_preview_segment_document(
                    preview, start, end, cache_directory=cache_root,
                )
                cache_key = _segment_cache_key(segment_document)
                cache_path = cache_root / cache_key[:2] / f"{cache_key}.mp4"
                cache_path.parent.mkdir(parents=True, exist_ok=True)

                if _cache_entry_is_valid(
                    cache_path, current_duration, runtime=runtime,
                    frame_rate=preview.frame_rate,
                ):
                    os.utime(cache_path, None)
                    segment_paths.append(cache_path)
                    report(f"Bloque {index + 1}/{segment_count}: reutilizado desde caché.")
                    if progress_callback is not None:
                        progress_callback(
                            round((index + 1) / segment_count * 80),
                            f"Bloque {index + 1}/{segment_count}: sin cambios.",
                        )
                    continue

                cache_path.unlink(missing_ok=True)
                rendered_path = temporary_root / f"segment-{index:05d}.mp4"

                def update_segment_progress(value: int, message: str) -> None:
                    if progress_callback is None:
                        return
                    if value < 0:
                        progress_callback(-1, f"Bloque {index + 1}/{segment_count}: {message}")
                        return
                    overall = ((index + max(0, min(100, value)) / 100) / segment_count) * 80
                    progress_callback(
                        round(overall),
                        f"Renderizando bloque {index + 1}/{segment_count}: {message}",
                    )

                report(f"Bloque {index + 1}/{segment_count}: renderizando.")
                render_timeline_document(
                    segment_document,
                    rendered_path,
                    runtime=runtime,
                    progress_callback=update_segment_progress,
                    cancel_event=cancel_event,
                    log=report,
                    video_preset="ultrafast",
                    video_crf=30,
                    audio_bitrate_kbps=96,
                )
                _check_cancelled(cancel_event)
                cache_temporary = cache_path.with_name(
                    f".{cache_path.stem}.{uuid.uuid4().hex}.tmp.mp4"
                )
                shutil.copy2(rendered_path, cache_temporary)
                os.replace(cache_temporary, cache_path)
                segment_paths.append(cache_path)

            _check_cancelled(cancel_event)
            manifest_path = temporary_root / "segments.txt"
            manifest_path.write_text(
                "\n".join(_concat_file_entry(path) for path in segment_paths) + "\n",
                encoding="utf-8",
            )
            command = (
                str(ffmpeg_path),
                "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
                "-f", "concat", "-safe", "0", "-i", str(manifest_path),
                "-c", "copy", "-movflags", "+faststart",
                str(temporary_output),
            )
            report("Uniendo los bloques de previsualización sin volver a codificarlos.")
            if progress_callback is not None:
                progress_callback(82, "Uniendo los bloques en el monitor…")
            runtime.run(
                command,
                report,
                cancel_event=cancel_event,
                progress_callback=progress_callback,
                progress_duration=total_duration,
                progress_start=82,
                progress_end=98,
            )
            _check_cancelled(cancel_event)
            if not temporary_output.is_file() or temporary_output.stat().st_size <= 0:
                raise TimelineRenderError("FFmpeg no generó el monitor compuesto.")
            rendered_duration, rendered_streams = runtime.probe_media(
                temporary_output, "video",
            )
            if not {"video", "audio"} <= set(rendered_streams):
                raise TimelineRenderError(
                    "El monitor concatenado debe conservar vídeo y audio sincronizado."
                )
            tolerance = max(0.15, 2.0 / preview.frame_rate)
            if rendered_duration < document.duration - tolerance:
                raise TimelineRenderError(
                    "La previsualización terminó antes de la duración del montaje."
                )
            os.replace(temporary_output, destination)
            if progress_callback is not None:
                progress_callback(100, "Previsualización incremental terminada.")
            report(f"Monitor compuesto listo: {destination}")
            return destination
    except Exception:
        temporary_output.unlink(missing_ok=True)
        raise


__all__ = [
    "TimelinePreviewCancelled",
    "build_preview_document",
    "build_preview_segment_document",
    "default_preview_cache_directory",
    "render_timeline_preview",
    "render_timeline_preview_incremental",
]
