#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Constructores puros de grafos de filtros de audio y video."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from audio_direction import recommend_music_ducking
from media_runtime import escape_filter_path
from render_helpers import _overlay_coordinates
from render_pipeline_models import ExportProfile, SourceAnalysis

def build_video_filter_parts(settings: dict[str, Any], profile: ExportProfile,
                             subtitle_path: Path | None, watermark_path: Path | None,
                             watermark_index: int | None, closing_video_index: int | None,
                             main_padding: float, duration: float
                             ) -> tuple[list[str], bool]:
    """Construye los filtros visuales preservando el cierre fuera de los gráficos del reel."""
    filter_parts: list[str] = []
    has_video_filter = bool(subtitle_path or watermark_path or closing_video_index is not None or main_padding > 0.0)
    video_label = "0:v"

    if closing_video_index is not None or main_padding > 0.0:
        main_filter = f"[0:v]fps={profile.fps},format=yuv420p,setsar=1"
        if main_padding > 0.0:
            main_filter += (
                f",tpad=stop_mode=clone:stop_duration={main_padding:.3f},"
                f"setpts=PTS-STARTPTS,trim=duration={duration:.3f}"
            )
        else:
            main_filter += ",setpts=PTS-STARTPTS"
        filter_parts.append(main_filter + "[mainbase]")
        video_label = "mainbase"

    if subtitle_path:
        escaped = escape_filter_path(subtitle_path)
        filter_parts.append(f"[{video_label}]subtitles=filename='{escaped}'[mainsub]")
        video_label = "mainsub"

    if watermark_path:
        x, y = _overlay_coordinates(settings.get("watermark_position", "Abajo derecha"))
        filter_parts.append(
            f"[{video_label}][{watermark_index}:v]overlay=x={x}:y={y}:eof_action=repeat:format=auto[mainwm]"
        )
        video_label = "mainwm"

    if closing_video_index is not None:
        filter_parts.append(
            f"[{closing_video_index}:v]fps={profile.fps},format=yuv420p,setsar=1,setpts=PTS-STARTPTS[closingv]"
        )
        filter_parts.append(f"[{video_label}][closingv]concat=n=2:v=1:a=0[vout]")
    elif has_video_filter:
        filter_parts.append(f"[{video_label}]null[vout]")
    return filter_parts, has_video_filter


def build_audio_filter_parts(settings: dict[str, Any], source: SourceAnalysis,
                             music_index: int | None, closing_audio_index: int | None
                             ) -> list[str]:
    """Construye una mezcla con voz inteligible, ducking gradual y margen de pico.

    Los ajustes avanzados son deliberadamente conservadores: se aplican en el
    motor y no añaden controles a la interfaz principal. ``_audio_compatibility``
    permite construir un grafo básico en entornos con una compilación reducida
    de FFmpeg que no incluya de-esser o denoiser.
    """
    filters: list[str] = []
    compatibility = bool(settings.get("_audio_compatibility", False))

    voice_chain = [
        "aresample=48000",
        "highpass=f=72",
        "lowpass=f=16500",
    ]
    if not compatibility:
        # Reducción de ruido ligera para no comerse consonantes ni respiraciones.
        voice_chain.extend([
            "afftdn=nr=4:nf=-34:tn=1:gs=4",
            "equalizer=f=180:t=q:w=1:g=-1.0",
            "equalizer=f=2850:t=q:w=1:g=1.15",
            "deesser=i=0.16:m=0.35:f=0.54",
        ])
    voice_chain.extend([
        "acompressor=threshold=0.18:ratio=2.2:attack=12:release=190:makeup=1.08:knee=2.5",
        "loudnorm=I=-16:TP=-2:LRA=9",
    ])
    narr_filter = "[1:a]" + ",".join(voice_chain)
    if source.closing_duration > 0:
        narr_filter += (
            f",apad=pad_dur={source.closing_duration:.3f},"
            f"atrim=duration={source.total_duration:.3f}"
        )
    duck_music = bool(settings.get("music_ducking", True)) and music_index is not None
    filters.append(narr_filter + ("[narrsrc]" if duck_music else "[narr]"))
    if duck_music:
        filters.append("[narrsrc]asplit=2[narr][voicekey]")

    audio_labels = ["narr"]
    if music_index is not None:
        volume = max(0.0, min(1.0, float(settings.get("music_volume", 0.12))))
        fade_in = min(0.90, max(0.18, source.total_duration * 0.06))
        fade_out = min(2.2, max(0.30, source.total_duration * 0.16))
        fade_out_start = max(0.0, source.total_duration - fade_out)
        music_label = "bgraw" if duck_music else "bg"
        filters.append(
            f"[{music_index}:a]aresample=48000,volume={volume:.4f},"
            f"afade=t=in:st=0:d={fade_in:.3f},afade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f},"
            f"atrim=duration={source.total_duration:.3f}[{music_label}]"
        )
        if duck_music:
            # Whisper permite adaptar la liberación a la cadencia real de la voz.
            # Sin marcas fiables se conserva el perfil histórico de forma exacta.
            ducking = recommend_music_ducking(source.narration_words)
            filters.append(
                "[bgraw][voicekey]sidechaincompress="
                f"threshold={ducking.threshold:.4f}:ratio={ducking.ratio:.2f}:"
                f"attack={ducking.attack_ms}:release={ducking.release_ms}:"
                "knee=4.5:link=average:makeup=1[bg]"
            )
        audio_labels.append("bg")

    if closing_audio_index is not None:
        delay_ms = max(0, int(round(source.duration * 1000)))
        filters.append(
            f"[{closing_audio_index}:a:0]aresample=48000,volume=0.72,adelay={delay_ms}:all=1,"
            f"apad=pad_dur={source.duration:.3f},atrim=duration={source.total_duration:.3f}[outro]"
        )
        audio_labels.append("outro")

    final_limiter = "alimiter=limit=0.94:attack=5:release=90:level=false:latency=true"
    final_loudness = "loudnorm=I=-14.5:TP=-1.5:LRA=9"
    if len(audio_labels) == 1:
        filters.append(f"[narr]{final_limiter},{final_loudness}[aout]")
    else:
        mix_inputs = "".join(f"[{label}]" for label in audio_labels)
        filters.append(
            f"{mix_inputs}amix=inputs={len(audio_labels)}:duration=first:"
            f"dropout_transition=0.8:normalize=0,{final_limiter},{final_loudness}[aout]"
        )
    return filters
