"""Render no destructivo de documentos de línea de tiempo mediante FFmpeg."""
from __future__ import annotations

import math
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from media_runtime import GenerationCancelled, find_ffmpeg, probe_media, run
from riluma_backend.domain.timeline_models import (
    TimelineAsset,
    TimelineClip,
    TimelineDocument,
    TimelineTrack,
)


class TimelineRenderError(RuntimeError):
    """La composición no puede renderizarse con las capacidades actuales."""


@dataclass(frozen=True, slots=True)
class _ClipInput:
    clip: TimelineClip
    track: TimelineTrack
    asset: TimelineAsset
    input_index: int


def _number(value: float) -> str:
    return f"{float(value):.9f}".rstrip("0").rstrip(".") or "0"


def _atempo_filters(playback_rate: float) -> list[str]:
    """Divide velocidades fuera del rango individual admitido por atempo."""
    remaining = float(playback_rate)
    filters: list[str] = []
    while remaining > 2.0:
        filters.append("atempo=2")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    if not math.isclose(remaining, 1.0, rel_tol=1e-9, abs_tol=1e-9):
        filters.append(f"atempo={_number(remaining)}")
    return filters


def _asset_index(document: TimelineDocument) -> dict[str, TimelineAsset]:
    return {asset.asset_id: asset for asset in document.assets}


def _active_clips(
    document: TimelineDocument,
) -> tuple[list[tuple[TimelineTrack, TimelineClip, TimelineAsset]], list[tuple[TimelineTrack, TimelineClip, TimelineAsset]]]:
    assets = _asset_index(document)
    visual: list[tuple[TimelineTrack, TimelineClip, TimelineAsset]] = []
    audio: list[tuple[TimelineTrack, TimelineClip, TimelineAsset]] = []

    for track in sorted(document.tracks, key=lambda item: (item.order, item.track_id)):
        if track.hidden:
            continue
        if track.kind == "subtitle":
            if any(clip.enabled for clip in track.clips):
                raise TimelineRenderError(
                    "Las pistas de subtítulos todavía no se renderizan desde el editor."
                )
            continue
        if track.kind == "audio" and track.muted:
            continue
        for clip in sorted(track.clips, key=lambda item: (item.timeline_start, item.clip_id)):
            if not clip.enabled:
                continue
            asset = assets.get(clip.asset_id)
            if asset is None:
                raise TimelineRenderError(f"El clip '{clip.clip_id}' no tiene un medio asociado.")
            if not Path(asset.path).expanduser().is_file():
                raise TimelineRenderError(
                    f"No se encuentra el medio de '{clip.label or Path(asset.path).name}': {asset.path}"
                )
            if track.kind in ("video", "overlay"):
                if asset.media_type not in ("video", "image"):
                    raise TimelineRenderError(
                        f"El medio '{Path(asset.path).name}' no se puede mostrar en la pista '{track.name}'."
                    )
                visual.append((track, clip, asset))
            elif track.kind == "audio":
                if asset.media_type not in ("audio", "video"):
                    raise TimelineRenderError(
                        f"El medio '{Path(asset.path).name}' no contiene audio utilizable."
                    )
                audio.append((track, clip, asset))
    if not visual:
        raise TimelineRenderError("Añade al menos un clip de vídeo o imagen a una pista visible.")
    return visual, audio


def _input_arguments(
    clip: TimelineClip,
    asset: TimelineAsset,
    frame_rate: float,
) -> list[str]:
    source_duration = clip.source_end - clip.source_start
    if asset.media_type == "image":
        return [
            "-loop", "1",
            "-framerate", _number(frame_rate),
            "-t", _number(source_duration),
            "-i", asset.path,
        ]
    return [
        "-ss", _number(clip.source_start),
        "-t", _number(source_duration),
        "-i", asset.path,
    ]


def _validate_output(
    document: TimelineDocument,
    output_path: Path,
    visual_clips: Iterable[tuple[TimelineTrack, TimelineClip, TimelineAsset]],
    audio_clips: Iterable[tuple[TimelineTrack, TimelineClip, TimelineAsset]],
) -> None:
    if output_path.suffix.lower() != ".mp4":
        raise TimelineRenderError("La primera versión del exportador genera archivos MP4.")
    if document.width % 2 or document.height % 2:
        raise TimelineRenderError("La resolución debe tener ancho y alto pares para exportar H.264.")
    target = output_path.resolve(strict=False)
    for _track, _clip, asset in (*tuple(visual_clips), *tuple(audio_clips)):
        if target == Path(asset.path).expanduser().resolve(strict=False):
            raise TimelineRenderError("El archivo de exportación no puede sobrescribir un medio fuente.")


def build_timeline_render_command(
    document: TimelineDocument,
    output_path: str | Path,
    *,
    ffmpeg_path: str | None = None,
    temporary_output: str | Path | None = None,
    audio_probe: Callable[[str], tuple[float, set[str]]] | None = None,
) -> tuple[str, ...]:
    """Construye un comando reproducible que compone las pistas del proyecto."""
    if not isinstance(document, TimelineDocument):
        raise TypeError("Se esperaba un documento de línea de tiempo válido.")
    if document.duration <= 0:
        raise TimelineRenderError("La línea de tiempo está vacía.")
    executable = ffmpeg_path or find_ffmpeg()
    if not executable:
        raise TimelineRenderError("No encuentro FFmpeg. Instálalo y comprueba que esté en el PATH.")

    visual_clips, audio_clips = _active_clips(document)
    destination = Path(output_path).expanduser().resolve(strict=False)
    command_output = Path(temporary_output).expanduser().resolve(strict=False) if temporary_output else destination
    _validate_output(document, destination, visual_clips, audio_clips)

    probe = audio_probe or probe_media
    probed_audio: list[tuple[TimelineTrack, TimelineClip, TimelineAsset]] = []
    stream_cache: dict[str, set[str]] = {}
    for entry in audio_clips:
        _track, _clip, asset = entry
        if asset.media_type == "audio":
            probed_audio.append(entry)
            continue
        if asset.path not in stream_cache:
            _duration, stream_types = probe(asset.path)
            stream_cache[asset.path] = set(stream_types)
        if "audio" in stream_cache[asset.path]:
            probed_audio.append(entry)

    inputs = [*visual_clips, *probed_audio]
    input_arguments: list[str] = []
    indexed_inputs: list[_ClipInput] = []
    for index, (track, clip, asset) in enumerate(inputs):
        input_arguments.extend(_input_arguments(clip, asset, document.frame_rate))
        indexed_inputs.append(_ClipInput(clip, track, asset, index))

    duration = _number(document.duration)
    width, height = document.width, document.height
    frame_rate = _number(document.frame_rate)
    graph: list[str] = [
        f"color=c=black:s={width}x{height}:r={frame_rate}:d={duration},format=yuv420p[vbase0]"
    ]
    visual_count = len(visual_clips)
    current_base = "vbase0"

    for layer_index, item in enumerate(indexed_inputs[:visual_count], start=1):
        clip, asset = item.clip, item.asset
        source_rate = _number(clip.playback_rate)
        timeline_start = _number(clip.timeline_start)
        layer_label = f"vlayer{layer_index}"
        next_base = f"vbase{layer_index}"
        graph.append(
            f"[{item.input_index}:v:0]"
            f"setpts=(PTS-STARTPTS)/{source_rate}+{timeline_start}/TB,"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1,fps={frame_rate},format=yuv420p[{layer_label}]"
        )
        graph.append(
            f"[{current_base}][{layer_label}]"
            f"overlay=x=0:y=0:eof_action=pass:shortest=0:repeatlast=0:format=auto"
            f"[{next_base}]"
        )
        current_base = next_base

    graph.append(f"[{current_base}]trim=duration={duration},setpts=PTS-STARTPTS[vout]")

    audio_labels: list[str] = []
    for audio_index, item in enumerate(indexed_inputs[visual_count:], start=1):
        clip = item.clip
        source_duration = _number(clip.source_end - clip.source_start)
        delay_ms = max(0, round(clip.timeline_start * 1000))
        filters = [
            f"atrim=duration={source_duration}",
            "asetpts=PTS-STARTPTS",
            *_atempo_filters(clip.playback_rate),
            f"adelay=delays={delay_ms}:all=1",
            "apad",
            f"atrim=duration={duration}",
            "asetpts=PTS-STARTPTS",
        ]
        label = f"aclip{audio_index}"
        graph.append(f"[{item.input_index}:a:0]{','.join(filters)}[{label}]")
        audio_labels.append(f"[{label}]")

    command = [
        str(executable),
        "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
        *input_arguments,
        "-filter_complex", ";".join(graph),
        "-map", "[vout]",
    ]
    if audio_labels:
        graph[-1] = graph[-1]  # Keep the filter graph assembled before mapping audio.
        command[command.index("-map"):command.index("-map") + 1] = ["-filter_complex", ";".join(graph)]
        command.extend([
            "-map", f"{''.join(audio_labels)}amix=inputs={len(audio_labels)}:duration=longest:normalize=0,"
                   f"alimiter=limit=0.95,atrim=duration={duration}[aout]",
        ])
    else:
        command.append("-an")

    command.extend([
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-r", frame_rate,
        "-t", duration,
    ])
    if audio_labels:
        command.extend(["-c:a", "aac", "-b:a", "192k"])
    command.extend(["-movflags", "+faststart", str(command_output)])
    return tuple(command)


def render_timeline_document(
    document: TimelineDocument,
    output_path: str | Path,
    *,
    progress_callback: Callable[[int, str], None] | None = None,
    cancel_event=None,
    log: Callable[[str], None] | None = None,
    ffmpeg_path: str | None = None,
) -> Path:
    """Renderiza a un temporal y publica el MP4 solo cuando FFmpeg termina bien."""
    destination = Path(output_path).expanduser().resolve(strict=False)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(
        f".{destination.stem}.{uuid.uuid4().hex}.tmp{destination.suffix}"
    )
    command = build_timeline_render_command(
        document, destination, ffmpeg_path=ffmpeg_path, temporary_output=temporary,
    )
    report = log or (lambda _message: None)
    try:
        report(f"Exportando composición multipista: {document.duration:.2f} s.")
        run(
            command,
            report,
            cancel_event=cancel_event,
            progress_callback=progress_callback,
            progress_duration=document.duration,
            progress_start=3,
            progress_end=96,
        )
        if not temporary.is_file() or temporary.stat().st_size <= 0:
            raise TimelineRenderError("FFmpeg terminó sin generar un archivo MP4 válido.")
        os.replace(temporary, destination)
        if progress_callback is not None:
            progress_callback(100, "Exportación terminada.")
        report(f"Vídeo exportado: {destination}")
        return destination
    except (GenerationCancelled, Exception):
        temporary.unlink(missing_ok=True)
        raise


__all__ = [
    "TimelineRenderError",
    "build_timeline_render_command",
    "render_timeline_document",
]
