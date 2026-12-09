#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unión de segmentos y aplicación de transiciones."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from media_runtime import _check_cancel, run
from render_helpers import _ffconcat_escape
from render_pipeline_models import ExportProfile, JoinResult, MontagePreparation, RenderedSegments
from transition_engine import build_transition_graph

def should_use_xfade(durations: list[float], transitions: list[dict[str, Any]]) -> bool:
    """Comprueba que cada transición cabe en los dos segmentos adyacentes."""
    if len(durations) <= 1 or len(transitions) != len(durations) - 1:
        return False
    for index, transition in enumerate(transitions):
        transition_duration = float(transition.get("duration", 0.0))
        if durations[index] <= transition_duration + 0.02:
            return False
        if durations[index + 1] <= transition_duration + 0.02:
            return False
    return True


def calculate_join_timing(raw_total: float, transition_total: float,
                           duration: float, fps: int, xfade_succeeded: bool
                           ) -> tuple[float, float]:
    joined_duration = max(0.0, raw_total - transition_total) if xfade_succeeded else min(duration, raw_total)
    main_padding = max(0.0, duration - joined_duration)
    if main_padding <= 0.5 / fps:
        main_padding = 0.0
    return joined_duration, main_padding


def join_rendered_segments(tmpdir: Path, ffmpeg: str, segments: RenderedSegments,
                           montage: MontagePreparation, duration: float, profile: ExportProfile,
                           progress: Callable[[int, str], None], log, cancel_event=None
                           ) -> JoinResult:
    _check_cancel(cancel_event)
    progress(51, "Uniendo clips y aplicando transiciones…")
    joined = tmpdir / "joined.mp4"
    transition_total = sum(float(item.get("duration", 0.0)) for item in montage.transition_plan)
    xfade_succeeded = False

    if should_use_xfade(segments.durations, montage.transition_plan):
        graph, _expected_duration = build_transition_graph(segments.durations, montage.transition_plan)
        effects_summary = ", ".join(item["type"].replace("_", " ") for item in montage.transition_plan)
        log(f"Aplicando secuencia automática de {len(montage.transition_plan)} transiciones: {effects_summary}.")
        command = [
            ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
            "-filter_complex_threads", str(profile.effective_encoder_threads),
        ]
        for piece in segments.pieces:
            command += ["-i", str(piece)]
        command += [
            "-filter_complex", graph, "-map", "[vout]", "-an", "-t", f"{duration:.3f}",
            "-c:v", "libx264", "-threads:v", str(profile.effective_encoder_threads),
            "-preset", "veryfast", "-crf", str(profile.intermediate_crf),
            "-pix_fmt", "yuv420p", "-r", str(profile.fps), "-movflags", "+faststart", str(joined),
        ]
        try:
            run(
                command, log, cancel_event, progress_callback=progress,
                progress_duration=duration, progress_start=52, progress_end=64,
            )
            xfade_succeeded = True
        except RuntimeError as exc:
            _check_cancel(cancel_event)
            log("Aviso: FFmpeg no pudo aplicar el grafo de transiciones; se usarán cortes limpios. "
                f"Detalle: {str(exc)[-700:]}")

    if not xfade_succeeded:
        _concatenate_with_clean_cuts(tmpdir, ffmpeg, joined, segments, duration, progress, log, cancel_event)

    joined_duration, main_padding = calculate_join_timing(
        segments.raw_total, transition_total, duration, profile.fps, xfade_succeeded
    )
    if main_padding > 0.0:
        log(f"El metraje único queda {main_padding:.2f} s corto; se mantendrá el último fotograma sin repetir videos.")
    return JoinResult(joined, xfade_succeeded, joined_duration, main_padding)


def _concatenate_with_clean_cuts(tmpdir: Path, ffmpeg: str, joined: Path,
                                 segments: RenderedSegments, duration: float,
                                 progress: Callable[[int, str], None], log, cancel_event=None) -> None:
    if len(segments.pieces) > 1:
        log("Compatibilidad de render: se concatenarán los clips con cortes limpios; se conservarán los movimientos de cámara.")
    concat_list = tmpdir / "concat.txt"
    concat_list.write_text(
        "".join(f"file '{_ffconcat_escape(piece)}'\n" for piece in segments.pieces),
        encoding="utf-8",
    )
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "concat",
        "-safe", "0", "-i", str(concat_list), "-t", f"{duration:.3f}", "-an", "-c", "copy", str(joined),
    ]
    run(
        command, log, cancel_event, progress_callback=progress,
        progress_duration=duration, progress_start=55, progress_end=64,
    )


