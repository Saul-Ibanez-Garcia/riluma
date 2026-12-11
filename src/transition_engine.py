#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Planificador automático de transiciones, ritmo narrativo y movimiento visual.

Analiza palabras con marcas de tiempo, picos de música y descriptores visuales
ligeros. No requiere modelos adicionales ni parámetros manuales adicionales.
"""
from __future__ import annotations

from array import array
import math
import os
import re
import statistics
import subprocess
import sys
import threading
import unicodedata
from pathlib import Path
from typing import Any

from media_runtime import _check_cancel, find_ffmpeg
from clip_analysis import _detect_scene_boundaries
from cinematic_director import build_color_match_grades, summarize_color_matching

_FRAME_WIDTH = 48
_FRAME_HEIGHT = 84
_FRAME_BYTES = _FRAME_WIDTH * _FRAME_HEIGHT * 3
_DESCRIPTOR_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
_DESCRIPTOR_CACHE_LOCK = threading.Lock()
_MAX_DESCRIPTOR_CACHE = 384

# Solo se usan transiciones incluidas en FFmpeg. Así, la edición conserva una
# ruta de compatibilidad y no depende de plugins de terceros.
_TRANSITIONS = {
    "jump_cut": {"filter": "fade", "base": 0.045, "minimum": 0.034, "maximum": 0.055},
    "zoom_punch": {"filter": "fade", "base": 0.17, "minimum": 0.12, "maximum": 0.22},
    "whip_pan": {"filter": "smoothleft", "base": 0.23, "minimum": 0.16, "maximum": 0.29},
    "flash_cut": {"filter": "fadewhite", "base": 0.105, "minimum": 0.075, "maximum": 0.15},
    "match_cut": {"filter": "fade", "base": 0.048, "minimum": 0.034, "maximum": 0.06},
    "object_wipe": {"filter": "wipeleft", "base": 0.22, "minimum": 0.15, "maximum": 0.28},
    "glitch": {"filter": "pixelize", "base": 0.13, "minimum": 0.09, "maximum": 0.18},
    "speed_ramp": {"filter": "smoothleft", "base": 0.16, "minimum": 0.11, "maximum": 0.22},
}

_REVEAL_WORDS = {
    "descubre", "descubrio", "descubrieron", "revela", "revelo", "secreto",
    "misterio", "increible", "sorprendente", "inesperado", "nunca", "jamas",
    "finalmente", "resulta", "atencion", "imagina", "escalofriante", "peligroso",
    "verdad", "realidad", "pero", "sin embargo", "por fin", "de pronto",
}


def _normalized_word(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9¿¡]+", "", text)


def analyze_narration(words: list[dict[str, Any]] | None, duration: float) -> dict[str, Any]:
    """Resume pausas, cierres de frase y palabras de revelación de Whisper."""
    clean_words = []
    for item in words or []:
        if not isinstance(item, dict):
            continue
        try:
            start = max(0.0, float(item.get("start", 0.0)))
            end = max(start, float(item.get("end", start)))
        except (TypeError, ValueError):
            continue
        token = str(item.get("word", "") or "").strip()
        if token:
            clean_words.append({"start": start, "end": end, "word": token})
    clean_words.sort(key=lambda item: (item["start"], item["end"]))
    events: list[dict[str, Any]] = []
    reveal_times: list[float] = []
    phrase_times: list[float] = []
    pause_times: list[float] = []

    for index, item in enumerate(clean_words):
        token = item["word"]
        normalized = _normalized_word(token)
        punctuation = token.rstrip().endswith((".", "!", "?", "…", ":", ";"))
        strong_end = token.rstrip().endswith((".", "!", "?", "…"))
        upper_emphasis = len(token) > 2 and token.isupper() and any(char.isalpha() for char in token)
        is_reveal = normalized in _REVEAL_WORDS
        if is_reveal:
            reveal_times.append(item["start"])
            events.append({"time": item["start"], "strength": 1.0, "kind": "revelation"})
        if punctuation:
            phrase_times.append(item["end"])
            events.append({
                "time": item["end"],
                "strength": 0.9 if strong_end else 0.58,
                "kind": "sentence_end" if strong_end else "phrase_end",
            })
        if upper_emphasis:
            events.append({"time": item["start"], "strength": 0.78, "kind": "spoken_emphasis"})
        if index + 1 < len(clean_words):
            gap = clean_words[index + 1]["start"] - item["end"]
            if gap >= 0.28:
                midpoint = item["end"] + gap / 2.0
                strength = min(0.92, 0.42 + max(0.0, gap - 0.25) * 0.65)
                pause_times.append(midpoint)
                events.append({"time": midpoint, "strength": strength, "kind": "pause"})

    active_span = 0.0
    words_per_second = 0.0
    if clean_words:
        active_span = max(0.5, clean_words[-1]["end"] - clean_words[0]["start"])
        words_per_second = len(clean_words) / active_span
    return {
        "events": sorted(events, key=lambda item: item["time"]),
        "revelations": reveal_times,
        "phrase_ends": phrase_times,
        "pauses": pause_times,
        "word_count": len(clean_words),
        "words_per_second": words_per_second,
        "active_span": active_span,
        "duration": max(0.0, float(duration)),
    }


def recommend_shot_duration(
    narration: dict[str, Any], base_duration: float = 4.0,
    music_beats: list[float] | None = None,
) -> float:
    """Adapta la duración media de toma sin pedir ajustes de transiciones."""
    try:
        base = max(2.0, min(8.0, float(base_duration)))
    except (TypeError, ValueError):
        base = 4.0
    wps = max(0.0, float(narration.get("words_per_second", 0.0) or 0.0))
    if not narration.get("word_count"):
        adaptive = 3.8
    else:
        adaptive = 4.55 - max(-0.8, min(2.3, (wps - 1.55) * 0.72))
        phrase_density = len(narration.get("phrase_ends", [])) / max(1.0, float(narration.get("active_span", 1.0)))
        adaptive -= min(0.65, phrase_density * 0.30)
        adaptive = max(2.1, min(5.8, adaptive))
    # Los presets existentes solo sesgan el ritmo general; no seleccionan ni
    # desactivan efectos y nunca fijan la duración de cada transición.
    target = (0.42 * base) + (0.58 * adaptive)
    beats = sorted(float(value) for value in (music_beats or []) if float(value) >= 0.0)
    if len(beats) >= 5:
        intervals = [right - left for left, right in zip(beats, beats[1:]) if 0.25 <= right - left <= 1.2]
        if intervals:
            beat_interval = statistics.median(intervals)
            candidates = [beat_interval * count for count in (4, 6, 8, 10)]
            musically_aligned = min(candidates, key=lambda value: abs(value - target))
            if abs(musically_aligned - target) <= 0.7:
                target = 0.72 * target + 0.28 * musically_aligned
    return round(max(2.0, min(6.2, target)), 2)


def _normalize_music_beats(music_beats: list[float] | None) -> list[float]:
    """Normaliza ataques musicales, descartando valores no finitos o inválidos."""
    normalized = set()
    for value in music_beats or []:
        try:
            timestamp = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(timestamp) and timestamp >= 0.0:
            normalized.add(round(timestamp, 4))
    return sorted(normalized)


def summarize_music_rhythm(music_beats: list[float] | None, duration: float | None = None) -> dict[str, Any]:
    """Estima pulso y estabilidad a partir de ataques ya detectados.

    La estimación es deliberadamente conservadora: no inventa BPM cuando hay
    pocos ataques o una cadencia irregular, y no sustituye el audio original.
    """
    beats = _normalize_music_beats(music_beats)
    valid_intervals = [
        right - left for left, right in zip(beats, beats[1:])
        if 0.25 <= right - left <= 1.20
    ]
    if len(valid_intervals) < 4:
        return {
            "status": "insufficient_data", "estimated_bpm": None,
            "beat_interval_seconds": None, "confidence": 0.0,
            "beat_count": len(beats), "grid": [], "downbeats": [],
        }

    interval = statistics.median(valid_intervals)
    deviations = [abs(value - interval) for value in valid_intervals]
    relative_deviation = statistics.median(deviations) / max(interval, 1e-6)
    confidence = max(0.0, min(1.0, 1.0 - relative_deviation * 2.8))
    bpm = 60.0 / interval
    # Ataques detectados a doble subdivisión suelen producir BPM > 180.
    # En ese caso se informa del pulso musical más plausible sin modificar
    # los timestamps originales que consume el planificador.
    if bpm > 180.0:
        interval *= 2.0
        bpm = 60.0 / interval
    elif bpm < 70.0:
        interval /= 2.0
        bpm = 60.0 / interval
        confidence *= 0.72

    phase = beats[0]
    grid: list[float] = []
    downbeats: list[float] = []
    try:
        end = max(phase, float(duration)) if duration is not None else beats[-1]
    except (TypeError, ValueError, OverflowError):
        end = beats[-1]
    if confidence >= 0.55 and math.isfinite(end):
        step = max(0.25, min(1.2, interval))
        count = min(5000, max(0, int(math.floor((end - phase) / step)) + 1))
        grid = [round(phase + index * step, 4) for index in range(count)]
        downbeats = [timestamp for index, timestamp in enumerate(grid) if index % 4 == 0]

    return {
        "status": "estimated" if confidence >= 0.55 else "low_confidence",
        "estimated_bpm": round(bpm, 1) if confidence >= 0.45 else None,
        "beat_interval_seconds": round(interval, 4),
        "confidence": round(confidence, 3),
        "beat_count": len(beats),
        "grid": grid,
        "downbeats": downbeats,
    }


def analyze_music_beats(
    music_path: str | Path | None, duration: float, log,
    cancel_event=None, ffmpeg: str | None = None,
) -> list[float]:
    """Detecta ataques rítmicos con energía RMS en ventanas de 90 ms."""
    if not music_path:
        return []
    path = Path(music_path)
    if not path.is_file():
        return []
    ffmpeg = ffmpeg or find_ffmpeg()
    if not ffmpeg:
        return []
    sample_rate = 4000
    analysis_duration = max(0.0, min(float(duration), 600.0))
    if analysis_duration < 0.5:
        return []
    _check_cancel(cancel_event)
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(path),
        "-t", f"{analysis_duration:.3f}", "-vn", "-ac", "1", "-ar", str(sample_rate),
        "-f", "s16le", "pipe:1",
    ]
    try:
        process = subprocess.run(command, capture_output=True, timeout=max(8.0, min(45.0, analysis_duration * 0.16 + 8.0)))
        if process.returncode != 0 or len(process.stdout) < sample_rate:
            return []
        samples = array("h")
        samples.frombytes(process.stdout[:len(process.stdout) - (len(process.stdout) % samples.itemsize)])
        if sys.byteorder != "little":
            samples.byteswap()
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"Aviso: no se pudo analizar el ritmo de la música; las transiciones se sincronizarán con la narración. Detalle: {exc}")
        return []

    window_size = int(sample_rate * 0.09)
    energies = []
    for offset in range(0, len(samples), window_size):
        _check_cancel(cancel_event)
        chunk = samples[offset:offset + window_size]
        if not chunk:
            continue
        rms = math.sqrt(sum(int(value) * int(value) for value in chunk) / len(chunk)) / 32768.0
        energies.append(rms)
    if len(energies) < 5:
        return []
    median_energy = statistics.median(energies)
    positive_flux = [
        max(0.0, current - previous)
        for previous, current in zip(energies, energies[1:])
    ]
    median_flux = statistics.median(positive_flux) if positive_flux else 0.0
    peaks: list[float] = []
    minimum_separation = 0.24
    for index in range(2, len(energies) - 1):
        previous = statistics.mean(energies[max(0, index - 5):index])
        current = energies[index]
        following = energies[index + 1]
        flux = max(0.0, current - energies[index - 1])
        # Umbral local sensible a la dinámica de cada pista: evita depender
        # exclusivamente del volumen medio y da prioridad a transitorios reales.
        flux_threshold = max(0.0015, median_flux * 1.18, median_energy * 0.025)
        energy_threshold = max(0.006, median_energy * 1.08, previous * 1.22)
        if current >= energy_threshold and current >= following and flux >= flux_threshold:
            timestamp = index * 0.09
            if not peaks or timestamp - peaks[-1] >= minimum_separation:
                peaks.append(timestamp)
    rhythm = summarize_music_rhythm(peaks, analysis_duration)
    bpm_note = f" · pulso estimado {rhythm['estimated_bpm']:.1f} BPM" if rhythm.get("estimated_bpm") else ""
    log(f"Análisis musical: {len(peaks)} ataques rítmicos detectados{bpm_note} para sincronizar el montaje.")
    return peaks


def _describe_frame(frame: bytes) -> dict[str, float]:
    if len(frame) != _FRAME_BYTES:
        raise ValueError("Fotograma incompleto para análisis visual.")
    lumas: list[float] = []
    saturations: list[float] = []
    rgb_totals = [0.0, 0.0, 0.0]
    for offset in range(0, len(frame), 3):
        red, green, blue = frame[offset], frame[offset + 1], frame[offset + 2]
        rgb_totals[0] += red
        rgb_totals[1] += green
        rgb_totals[2] += blue
        lumas.append(0.2126 * red + 0.7152 * green + 0.0722 * blue)
        saturations.append((max(red, green, blue) - min(red, green, blue)) / 255.0)
    count = len(lumas)
    mean_luma = sum(lumas) / count
    variance = sum((value - mean_luma) ** 2 for value in lumas) / count
    edge_total = 0.0
    edge_count = 0
    weighted_x = 0.0
    weighted_y = 0.0
    saliency_total = 0.0
    for y in range(_FRAME_HEIGHT):
        row = y * _FRAME_WIDTH
        for x in range(_FRAME_WIDTH):
            index = row + x
            local_edge = 0.0
            if x + 1 < _FRAME_WIDTH:
                local_edge += abs(lumas[index] - lumas[index + 1])
                edge_count += 1
            if y + 1 < _FRAME_HEIGHT:
                local_edge += abs(lumas[index] - lumas[index + _FRAME_WIDTH])
                edge_count += 1
            edge_total += local_edge
            weight = abs(lumas[index] - mean_luma) * 0.55 + saturations[index] * 42.0 + local_edge * 0.34
            saliency_total += weight
            weighted_x += (x / max(1, _FRAME_WIDTH - 1)) * weight
            weighted_y += (y / max(1, _FRAME_HEIGHT - 1)) * weight
    if saliency_total <= 1e-9:
        center_x = center_y = 0.5
    else:
        center_x = weighted_x / saliency_total
        center_y = weighted_y / saliency_total
    return {
        "red": rgb_totals[0] / count / 255.0,
        "green": rgb_totals[1] / count / 255.0,
        "blue": rgb_totals[2] / count / 255.0,
        "brightness": mean_luma / 255.0,
        "contrast": math.sqrt(variance) / 255.0,
        "saturation": sum(saturations) / count,
        "edge_density": (edge_total / max(1, edge_count)) / 255.0,
        "focus_x": center_x,
        "focus_y": center_y,
    }


def _frame_motion_energy(first: bytes, second: bytes) -> float:
    """Estima movimiento entre dos fotogramas reducidos usando diferencia RGB."""
    if len(first) != _FRAME_BYTES or len(second) != _FRAME_BYTES:
        return 0.0
    difference = 0
    for offset in range(0, _FRAME_BYTES, 3):
        first_luma = 0.2126 * first[offset] + 0.7152 * first[offset + 1] + 0.0722 * first[offset + 2]
        second_luma = 0.2126 * second[offset] + 0.7152 * second[offset + 1] + 0.0722 * second[offset + 2]
        difference += abs(first_luma - second_luma)
    mean_difference = difference / (_FRAME_WIDTH * _FRAME_HEIGHT * 255.0)
    # Escala orientativa: 0 representa una toma casi estática; valores cercanos
    # a 1 indican un cambio visual fuerte entre muestras consecutivas.
    return max(0.0, min(1.0, mean_difference * 3.4))


def _analyze_video_segment(item: dict[str, Any], ffmpeg: str, log, cancel_event=None) -> dict[str, Any]:
    """Extrae tres miniaturas por clip y resume color, detalle, centro y movimiento."""
    path = Path(item["path"]).resolve(strict=False)
    start = max(0.0, float(item.get("start", 0.0)))
    take = max(0.1, float(item.get("take", 0.1)))
    try:
        stat = path.stat()
        cache_key = (str(path), stat.st_size, stat.st_mtime_ns, round(start, 3), round(take, 3))
    except OSError:
        cache_key = None
    if cache_key is not None:
        with _DESCRIPTOR_CACHE_LOCK:
            cached = _DESCRIPTOR_CACHE.get(cache_key)
        if cached is not None:
            return dict(cached)
    _check_cancel(cancel_event)
    rate = max(0.25, 3.0 / take)
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{start:.3f}",
        "-i", str(path), "-t", f"{take:.3f}", "-an", "-vf",
        f"fps={rate:.8f},scale={_FRAME_WIDTH}:{_FRAME_HEIGHT}:flags=area,format=rgb24",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    scene_cut_count = 0
    try:
        process = subprocess.run(command, capture_output=True, timeout=10.0)
        if process.returncode != 0 or len(process.stdout) < _FRAME_BYTES:
            raise RuntimeError((process.stderr or b"No se pudieron decodificar fotogramas.").decode("utf-8", "replace")[-400:])
        available = min(3, len(process.stdout) // _FRAME_BYTES)
        frames = [process.stdout[index * _FRAME_BYTES:(index + 1) * _FRAME_BYTES] for index in range(available)]
        descriptors = [_describe_frame(frame) for frame in frames]
        frame_motion = [
            _frame_motion_energy(left, right)
            for left, right in zip(frames, frames[1:])
        ]
        source_duration = float(item.get("source_duration", take))
        if 2.0 < source_duration <= 45.0:
            scene_points = _detect_scene_boundaries(path, source_duration, max_points=18)
            scene_cut_count = sum(1 for point in scene_points if start + 0.12 < point < start + take - 0.12)
    except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
        log(f"Aviso: análisis visual simplificado para {path.name}: {exc}")
        descriptors = [{"brightness": 0.5, "contrast": 0.2, "saturation": 0.2, "edge_density": 0.2,
                        "focus_x": 0.5, "focus_y": 0.5, "red": 0.5, "green": 0.5, "blue": 0.5}]
        frame_motion = []

    first = descriptors[0]
    last = descriptors[-1]
    center_motion = min(1.0, math.hypot(last["focus_x"] - first["focus_x"], last["focus_y"] - first["focus_y"]) * 2.6)
    mean_motion = statistics.mean(frame_motion) if frame_motion else 0.0
    aggregate = {
        key: statistics.mean(frame[key] for frame in descriptors)
        for key in ("brightness", "contrast", "saturation", "edge_density", "red", "green", "blue")
    }
    aggregate.update({
        "start": first,
        "end": last,
        "focus_x": statistics.mean(frame["focus_x"] for frame in descriptors),
        "focus_y": statistics.mean(frame["focus_y"] for frame in descriptors),
        "motion_x": last["focus_x"] - first["focus_x"],
        "motion_y": last["focus_y"] - first["focus_y"],
        "motion_strength": max(center_motion, mean_motion),
        "motion_energy": mean_motion,
        "start_motion_strength": frame_motion[0] if frame_motion else 0.0,
        "end_motion_strength": frame_motion[-1] if frame_motion else 0.0,
        "scene_cut_count": scene_cut_count,
        "sample_count": len(descriptors),
    })
    if cache_key is not None:
        with _DESCRIPTOR_CACHE_LOCK:
            _DESCRIPTOR_CACHE[cache_key] = dict(aggregate)
            if len(_DESCRIPTOR_CACHE) > _MAX_DESCRIPTOR_CACHE:
                for stale_key in list(_DESCRIPTOR_CACHE)[:max(32, _MAX_DESCRIPTOR_CACHE // 4)]:
                    _DESCRIPTOR_CACHE.pop(stale_key, None)
    return aggregate


def _visual_similarity(first: dict[str, Any], second: dict[str, Any]) -> float:
    left = first.get("end", first)
    right = second.get("start", second)
    color_delta = sum(abs(float(left.get(key, 0.5)) - float(right.get(key, 0.5))) for key in ("red", "green", "blue")) / 3.0
    brightness_delta = abs(float(left.get("brightness", 0.5)) - float(right.get("brightness", 0.5)))
    edge_delta = abs(float(left.get("edge_density", 0.2)) - float(right.get("edge_density", 0.2)))
    center_delta = math.hypot(
        float(left.get("focus_x", 0.5)) - float(right.get("focus_x", 0.5)),
        float(left.get("focus_y", 0.5)) - float(right.get("focus_y", 0.5)),
    ) / math.sqrt(2.0)
    distance = 0.36 * color_delta + 0.20 * brightness_delta + 0.18 * edge_delta + 0.26 * center_delta
    return max(0.0, min(1.0, 1.0 - distance))


def _nearest_event(events: list[dict[str, Any]], timestamp: float, window: float = 0.55) -> dict[str, Any]:
    best = {"strength": 0.0, "kind": "none", "time": timestamp, "distance": window}
    for event in events:
        distance = abs(float(event["time"]) - timestamp)
        if distance > window:
            continue
        score = float(event["strength"]) * (1.0 - distance / window)
        if score > best["strength"]:
            best = {**event, "strength": score, "distance": distance}
    return best


def _nearest_beat(beats: list[float], timestamp: float, window: float = 0.30) -> dict[str, float]:
    if not beats:
        return {"strength": 0.0, "time": timestamp, "distance": window}
    nearest = min(beats, key=lambda value: abs(value - timestamp))
    distance = abs(nearest - timestamp)
    if distance > window:
        return {"strength": 0.0, "time": nearest, "distance": distance}
    return {"strength": max(0.0, 1.0 - distance / window), "time": nearest, "distance": distance}


def _effect_scoreboard(
    visual_similarity: float, visual_change: float, motion: float,
    focus_shift: float, speech: dict[str, Any], beat: dict[str, Any],
) -> dict[str, float]:
    speech_strength = float(speech.get("strength", 0.0))
    speech_kind = str(speech.get("kind", "none"))
    beat_strength = float(beat.get("strength", 0.0))
    reveal = speech_strength if speech_kind == "revelation" else 0.0
    phrase_break = speech_strength if speech_kind in ("sentence_end", "phrase_end", "pause") else 0.0
    return {
        "jump_cut": 0.22 + phrase_break * 0.48 + max(0.0, 0.38 - motion) * 0.18,
        "zoom_punch": 0.12 + reveal * 0.62 + beat_strength * 0.20,
        "whip_pan": 0.08 + motion * 0.45 + beat_strength * 0.28,
        "flash_cut": 0.02 + reveal * 0.48 + visual_change * 0.28 + beat_strength * 0.18,
        "match_cut": 0.04 + visual_similarity * 0.72 + max(0.0, 0.22 - motion) * 0.12,
        "object_wipe": 0.05 + focus_shift * 0.62 + motion * 0.16,
        "glitch": 0.01 + reveal * 0.40 + beat_strength * 0.34 + visual_change * 0.12,
        "speed_ramp": 0.06 + beat_strength * 0.48 + speech_strength * 0.22 + motion * 0.12,
    }


def _adjust_transition_scores_for_boundary_motion(
    scores: dict[str, float], boundary_motion: float, beat_strength: float = 0.0,
) -> dict[str, float]:
    """Reduce effects that can exaggerate a cut made during fast/unsteady motion."""
    adjusted = dict(scores)
    motion = max(0.0, min(1.0, float(boundary_motion)))
    if motion < 0.28:
        return adjusted
    pressure = max(0.0, min(1.0, (motion - 0.28) / 0.52))
    beat = max(0.0, min(1.0, float(beat_strength)))
    adjusted["flash_cut"] *= 1.0 - 0.72 * pressure
    adjusted["glitch"] *= 1.0 - 0.82 * pressure
    adjusted["whip_pan"] *= 1.0 - 0.48 * pressure
    adjusted["object_wipe"] *= 1.0 - 0.30 * pressure
    # Un speed-ramp solo se conserva cuando el golpe musical es claro.
    adjusted["speed_ramp"] *= 1.0 - 0.52 * pressure * (1.0 - beat * 0.65)
    adjusted["jump_cut"] += 0.16 * pressure
    adjusted["match_cut"] += 0.07 * pressure
    return adjusted


def _select_effect(
    scores: dict[str, float], recent: list[tuple[str, float]], timestamp: float,
) -> str:
    adjusted = dict(scores)
    recent_types = [kind for kind, _time in recent[-2:]]
    if recent_types and recent_types[-1] in adjusted:
        # Nunca repite dos transiciones consecutivas, aunque coincidan muchos eventos.
        adjusted[recent_types[-1]] = -1.0
    for kind in recent_types[:-1]:
        if kind in adjusted:
            adjusted[kind] *= 0.16
    for kind, last_time in recent:
        separation = timestamp - last_time
        if kind in ("flash_cut", "glitch") and separation < 8.0:
            adjusted[kind] *= 0.05
        elif kind == "whip_pan" and separation < 2.6:
            adjusted[kind] *= 0.18
        elif kind == "zoom_punch" and separation < 1.7:
            adjusted[kind] *= 0.20
    # Alterna estilos cercanos para no repetir el mismo recurso por inercia.
    preferred = max(adjusted, key=adjusted.get)
    if not math.isfinite(adjusted[preferred]):
        return "jump_cut"
    return preferred


def _camera_motion_for_clip(
    index: int, descriptor: dict[str, Any], incoming: dict[str, Any] | None,
) -> str:
    motion = float(descriptor.get("motion_strength", 0.0))
    if motion >= 0.22 or int(descriptor.get("scene_cut_count", 0)) >= 2:
        return "static"
    incoming_type = str((incoming or {}).get("type", ""))
    direction = str((incoming or {}).get("direction", "left"))
    if incoming_type == "zoom_punch":
        return "punch_in"
    if incoming_type == "whip_pan":
        return "pan_left" if direction == "left" else "pan_right"
    if incoming_type == "object_wipe":
        return "pan_left" if direction == "left" else "pan_right"
    focus_x = float(descriptor.get("focus_x", 0.5))
    if focus_x > 0.63:
        return "pan_left"
    if focus_x < 0.37:
        return "pan_right"
    return ("push_in", "pull_out", "pan_left", "push_in", "pan_right")[index % 5]


_DEFAULT_VIDEO_DESCRIPTOR = {
    "brightness": 0.5,
    "contrast": 0.2,
    "saturation": 0.2,
    "edge_density": 0.2,
    "focus_x": 0.5,
    "focus_y": 0.5,
    "motion_x": 0.0,
    "motion_y": 0.0,
    "motion_strength": 0.0,
    "motion_energy": 0.0,
    "start_motion_strength": 0.0,
    "end_motion_strength": 0.0,
    "start": {"red": 0.5, "green": 0.5, "blue": 0.5, "brightness": 0.5,
              "edge_density": 0.2, "focus_x": 0.5, "focus_y": 0.5},
    "end": {"red": 0.5, "green": 0.5, "blue": 0.5, "brightness": 0.5,
            "edge_density": 0.2, "focus_x": 0.5, "focus_y": 0.5},
}


def align_montage_cuts_to_audio(
    montage_plan: list[dict[str, Any]],
    narration_words: list[dict[str, Any]] | None,
    music_beats: list[float] | None,
    fps: int,
    log,
    *,
    max_shift: float = 0.22,
    min_take: float = 1.35,
) -> dict[str, Any]:
    """Ajusta límites de toma a pausas/frases o pulsos cercanos sin variar el total.

    El desplazamiento se reparte entre los dos clips adyacentes: al alargar uno,
    se acorta el siguiente por la misma cantidad. Solo se aplica cuando hay margen
    real en las fuentes y nunca se altera el orden manual de los clips.
    """
    if len(montage_plan) < 2:
        return {"adjusted": 0, "total_shift": 0.0}
    safe_fps = max(1, int(fps))
    shift_limit = max(0.0, min(0.35, float(max_shift)))
    minimum_take = max(0.8, float(min_take))
    if shift_limit < 1.0 / safe_fps:
        return {"adjusted": 0, "total_shift": 0.0}

    narration = analyze_narration(narration_words, sum(float(item.get("take", 0.0)) for item in montage_plan))
    speech_events = []
    for event in narration.get("events", []):
        kind = str(event.get("kind", ""))
        if kind not in ("sentence_end", "phrase_end", "pause"):
            continue
        priority = {"sentence_end": 1.0, "pause": 0.88, "phrase_end": 0.72}[kind]
        try:
            when = float(event.get("time", 0.0))
            strength = max(0.0, min(1.0, float(event.get("strength", 0.0))))
        except (TypeError, ValueError):
            continue
        if math.isfinite(when) and math.isfinite(strength):
            speech_events.append((when, strength * priority, kind))

    beats = _normalize_music_beats(music_beats)
    rhythm = summarize_music_rhythm(beats, sum(float(item.get("take", 0.0)) for item in montage_plan))
    rhythm_grid = rhythm.get("grid", []) if rhythm.get("confidence", 0.0) >= 0.72 else []
    if not speech_events and not beats and not rhythm_grid:
        return {"adjusted": 0, "total_shift": 0.0, "rhythm": rhythm}

    adjusted = 0
    total_shift = 0.0
    music_reference = rhythm_grid or beats
    music_errors_before: list[float] = []
    music_errors_after: list[float] = []
    # Aproximación coherente con el centro de transición utilizado por el
    # Transition Director (xfade corto, centrado cerca del final de la toma).
    estimated_overlap = 0.10
    for index in range(len(montage_plan) - 1):
        current = montage_plan[index]
        following = montage_plan[index + 1]
        cumulative_raw = sum(float(item.get("take", 0.0)) for item in montage_plan[:index + 1])
        current_take = float(current.get("take", 0.0))
        following_take = float(following.get("take", 0.0))
        if current_take <= 0.0 or following_take <= 0.0:
            continue

        center = cumulative_raw - index * estimated_overlap - 0.09
        nearest_music_before = min((abs(beat - center) for beat in music_reference), default=None)
        actual_shift = 0.0
        candidates: list[tuple[float, float, str, float]] = []
        speech_window = max(0.08, shift_limit + 0.04)
        for when, weighted_strength, kind in speech_events:
            distance = abs(when - center)
            if distance <= speech_window:
                score = weighted_strength * (1.0 - distance / speech_window)
                candidates.append((score, when, kind, distance))
        beat_window = max(0.08, shift_limit + 0.04)
        for beat in beats:
            distance = abs(beat - center)
            if distance <= beat_window:
                score = 0.78 * (1.0 - distance / beat_window)
                candidates.append((score, beat, "music_beat", distance))
        for grid_index, beat in enumerate(rhythm_grid):
            distance = abs(beat - center)
            if distance <= beat_window:
                is_downbeat = grid_index % 4 == 0
                base_score = 0.68 if is_downbeat else 0.58
                score = (base_score + 0.18 * float(rhythm["confidence"])) * (1.0 - distance / beat_window)
                candidates.append((score, beat, "music_downbeat" if is_downbeat else "music_grid", distance))

        if candidates:
            score, target, kind, distance = max(
                candidates, key=lambda item: (item[0], -item[3], item[2] != "music_beat")
            )
            delta = round((target - center) * safe_fps) / safe_fps
        else:
            score, target, kind, delta = 0.0, center, "none", 0.0

        if score >= 0.30 and abs(delta) >= 1.0 / safe_fps:
            delta = max(-shift_limit, min(shift_limit, delta))
            same_source = False
            try:
                same_source = os.path.normcase(str(Path(current["path"]).resolve(strict=False))) == os.path.normcase(
                    str(Path(following["path"]).resolve(strict=False))
                )
            except (KeyError, TypeError, OSError):
                pass

            current_start = max(0.0, float(current.get("start", 0.0)))
            next_start = max(0.0, float(following.get("start", 0.0)))
            current_end_limit = min(
                float(current.get("trim_end", current.get("source_duration", current_start + current_take))),
                float(current.get("source_duration", current.get("trim_end", current_start + current_take))),
            )
            next_end_limit = min(
                float(following.get("trim_end", following.get("source_duration", next_start + following_take))),
                float(following.get("source_duration", following.get("trim_end", next_start + following_take))),
            )
            current_room = max(0.0, current_end_limit - (current_start + current_take))
            next_room = max(0.0, next_end_limit - (next_start + following_take))
            if not same_source:
                if delta > 0.0:
                    allowed = min(delta, current_room, following_take - minimum_take)
                else:
                    allowed = -min(abs(delta), current_take - minimum_take, next_room)
                allowed = math.floor(max(0.0, allowed) * safe_fps + 1e-7) / safe_fps
                if allowed >= 1.0 / safe_fps:
                    current["take"] = round(current_take + (allowed if delta > 0 else -allowed), 6)
                    following["take"] = round(following_take - (allowed if delta > 0 else -allowed), 6)
                    actual_shift = allowed if delta > 0 else -allowed
                    adjusted += 1
                    total_shift += abs(actual_shift)
                    log(
                        f"Sincronización de corte {index + 1}: desplazamiento de {actual_shift:+.3f} s "
                        f"hacia {'un pulso musical' if kind in ('music_beat', 'music_grid', 'music_downbeat') else 'una pausa/cierre de frase'} "
                        f"(confianza {score:.2f}); duración total preservada."
                    )
        if nearest_music_before is not None:
            nearest_music_after = min(
                abs(beat - (center + actual_shift)) for beat in music_reference
            )
            music_errors_before.append(nearest_music_before)
            music_errors_after.append(nearest_music_after)

    music_sync = {
        "status": "measured" if music_errors_after else "not_available",
        "measured_cut_count": len(music_errors_after),
        "mean_error_before_seconds": round(statistics.fmean(music_errors_before), 4) if music_errors_before else None,
        "mean_error_after_seconds": round(statistics.fmean(music_errors_after), 4) if music_errors_after else None,
        "aligned_cut_count": sum(error <= 0.12 for error in music_errors_after),
    }
    if adjusted:
        log(
            f"Audio Director: {adjusted} corte(s) alineado(s) con la narración o la música; "
            f"desplazamiento acumulado de límites {total_shift:.2f} s sin cambiar la duración total."
        )
    else:
        log("Audio Director: los cortes ya estaban cerca de puntos naturales o no había margen seguro para ajustarlos.")
    return {
        "adjusted": adjusted, "total_shift": round(total_shift, 4),
        "rhythm": rhythm, "music_sync": music_sync,
    }


def _collect_video_descriptors(montage_plan, ffmpeg, descriptor_fn, cancel_event, log):
    descriptors = []
    analyze = descriptor_fn or _analyze_video_segment
    for item in montage_plan:
        _check_cancel(cancel_event)
        descriptor = (
            analyze(item, ffmpeg, log, cancel_event)
            if ffmpeg else {
                **_DEFAULT_VIDEO_DESCRIPTOR,
                "start": dict(_DEFAULT_VIDEO_DESCRIPTOR["start"]),
                "end": dict(_DEFAULT_VIDEO_DESCRIPTOR["end"]),
            }
        )
        descriptors.append(descriptor)
    return descriptors


def _analyze_transition_boundary(current, following):
    visual_similarity = _visual_similarity(current, following)
    visual_change = 1.0 - visual_similarity
    motion = max(
        float(current.get("motion_strength", 0.0)),
        float(following.get("motion_strength", 0.0)),
    )
    current_end = current.get("end", current)
    next_start = following.get("start", following)
    focus_shift = math.hypot(
        float(next_start.get("focus_x", 0.5)) - float(current_end.get("focus_x", 0.5)),
        float(next_start.get("focus_y", 0.5)) - float(current_end.get("focus_y", 0.5)),
    ) / math.sqrt(2.0)
    boundary_motion = max(
        float(current.get("end_motion_strength", 0.0)),
        float(following.get("start_motion_strength", 0.0)),
    )
    return visual_similarity, visual_change, motion, focus_shift, current_end, next_start, boundary_motion


def _directional_continuity(current: dict[str, Any], following: dict[str, Any]) -> float:
    """Compatibilidad de dirección de movimiento entre el final y el inicio de dos planos.

    1.0 significa movimiento alineado, 0.0 movimiento opuesto y 0.5 ausencia
    de evidencia suficiente. Se usa como una señal débil, no como una regla dura.
    """
    left = (float(current.get("motion_x", 0.0)), float(current.get("motion_y", 0.0)))
    right = (float(following.get("motion_x", 0.0)), float(following.get("motion_y", 0.0)))
    left_mag = math.hypot(*left)
    right_mag = math.hypot(*right)
    if left_mag < 0.025 or right_mag < 0.025:
        return 0.5
    cosine = (left[0] * right[0] + left[1] * right[1]) / (left_mag * right_mag)
    return max(0.0, min(1.0, (cosine + 1.0) / 2.0))


def _adjust_scores_for_directional_continuity(scores: dict[str, float], continuity: float) -> dict[str, float]:
    """Favorece cortes discretos cuando los planos comparten dirección de movimiento."""
    value = max(0.0, min(1.0, float(continuity)))
    adjusted = dict(scores)
    aligned = max(0.0, (value - 0.58) / 0.42)
    opposed = max(0.0, (0.42 - value) / 0.42)
    adjusted["match_cut"] += 0.17 * aligned
    adjusted["jump_cut"] += 0.09 * aligned
    adjusted["glitch"] *= 1.0 - 0.18 * aligned
    adjusted["flash_cut"] *= 1.0 - 0.12 * aligned
    # Un movimiento claramente opuesto suele agradecer un corte limpio antes
    # que una transición que finja continuidad física.
    adjusted["jump_cut"] += 0.08 * opposed
    adjusted["whip_pan"] *= 1.0 - 0.16 * opposed
    return adjusted

def _transition_intensity_and_duration(
    spec, current, following, speech_event, beat_event,
    visual_change, motion, fps,
):
    scene_activity = min(
        1.0,
        (int(current.get("scene_cut_count", 0)) + int(following.get("scene_cut_count", 0))) / 3.0,
    )
    intensity = max(0.18, min(
        1.0,
        0.24 + float(speech_event["strength"]) * 0.34
        + float(beat_event["strength"]) * 0.22
        + visual_change * 0.20 + motion * 0.10 - scene_activity * 0.14,
    ))
    base_duration = float(spec["base"]) * (0.78 + intensity * 0.42)
    duration = max(float(spec["minimum"]), min(float(spec["maximum"]), base_duration))
    frame_floor = 1.0 / max(1, int(fps))
    duration = max(frame_floor, duration)
    adjacent_limit = min(float(current["take"]), float(following["take"])) * 0.32
    return intensity, min(duration, max(frame_floor, adjacent_limit))


def _transition_direction_and_filter(effect_type, current, following, current_end, next_start, spec):
    delta_x = float(next_start.get("focus_x", 0.5)) - float(current_end.get("focus_x", 0.5))
    if abs(delta_x) < 0.035:
        delta_x = float(current.get("motion_x", 0.0)) + float(following.get("motion_x", 0.0))
    direction = "left" if delta_x >= 0 else "right"
    filter_name = str(spec["filter"])
    if effect_type in ("whip_pan", "speed_ramp"):
        filter_name = "smoothleft" if direction == "left" else "smoothright"
    elif effect_type == "object_wipe":
        filter_name = "wipeleft" if direction == "left" else "wiperight"
    return direction, filter_name


def _build_transition_record(
    index, montage_plan, descriptors, narration, beats, recent, scene_end, fps,
):
    current = descriptors[index]
    following = descriptors[index + 1]
    visual_similarity, visual_change, motion, focus_shift, current_end, next_start, boundary_motion = (
        _analyze_transition_boundary(current, following)
    )
    estimated_center = max(0.0, scene_end - 0.10)
    speech_event = _nearest_event(narration["events"], estimated_center)
    beat_event = _nearest_beat(beats, estimated_center)
    scores = _effect_scoreboard(
        visual_similarity, visual_change, motion, focus_shift, speech_event, beat_event
    )
    scores = _adjust_transition_scores_for_boundary_motion(
        scores, boundary_motion, float(beat_event.get("strength", 0.0)),
    )
    continuity = _directional_continuity(current, following)
    scores = _adjust_scores_for_directional_continuity(scores, continuity)
    effect_type = _select_effect(scores, recent, estimated_center)
    spec = _TRANSITIONS[effect_type]
    intensity, transition_duration = _transition_intensity_and_duration(
        spec, montage_plan[index], montage_plan[index + 1],
        speech_event, beat_event, visual_change, motion, fps,
    )
    same_source = False
    try:
        current_path = Path(str(montage_plan[index]["path"])).resolve(strict=False)
        following_path = Path(str(montage_plan[index + 1]["path"])).resolve(strict=False)
        same_source = os.path.normcase(str(current_path)) == os.path.normcase(str(following_path))
    except (KeyError, TypeError, OSError):
        same_source = False

    if same_source:
        # Entre dos tramos distintos del mismo archivo, un corte breve resulta
        # más natural que una transición llamativa que parezca ocultar un salto.
        effect_type = "jump_cut"
        spec = _TRANSITIONS[effect_type]
        frame_floor = 1.0 / max(1, int(fps))
        transition_duration = max(frame_floor, min(0.05, float(spec["maximum"])))
        intensity = 0.22
        direction = "left"
        filter_name = str(spec["filter"])
        reason = "corte breve para conservar continuidad entre fragmentos de la misma fuente"
    else:
        direction, filter_name = _transition_direction_and_filter(
            effect_type, current, following, current_end, next_start, spec
        )
        reason = _transition_reason(effect_type, speech_event, beat_event, visual_similarity, motion)
        if continuity >= 0.76:
            reason += "; dirección de movimiento compatible entre planos"
            transition_duration *= 0.88
            intensity *= 0.90
        elif continuity <= 0.24:
            reason += "; corte limpio para separar movimientos opuestos"
        if boundary_motion >= 0.42:
            reason += "; efecto suavizado por movimiento intenso en el punto de corte"

    transition_center = max(0.0, scene_end - transition_duration / 2.0)
    transition = {
        "type": effect_type,
        "ffmpeg_transition": filter_name,
        "duration": round(transition_duration, 4),
        "intensity": round(intensity, 3),
        "direction": direction,
        "boundary": round(transition_center, 3),
        "speech_event": speech_event.get("kind", "none"),
        "speech_strength": round(float(speech_event.get("strength", 0.0)), 3),
        "beat_strength": round(float(beat_event.get("strength", 0.0)), 3),
        "visual_similarity": round(visual_similarity, 3),
        "boundary_motion": round(boundary_motion, 3),
        "cut_stability": round(1.0 - boundary_motion, 3),
        "directional_continuity": round(continuity, 3),
        "same_source": same_source,
        "reason": reason,
    }
    return transition, transition_center


def _build_clip_effects(montage_plan, descriptors, transitions, subject_tracks=None, action_sequence=None):
    clips = []
    subject_tracks = list(subject_tracks or [])
    sequence_scenes = (
        list(action_sequence.get("scene_annotations", []))
        if isinstance(action_sequence, dict) else []
    )
    color_grades = build_color_match_grades(descriptors)
    for index, (item, descriptor) in enumerate(zip(montage_plan, descriptors)):
        incoming = transitions[index - 1] if index > 0 else None
        outgoing = transitions[index] if index < len(transitions) else None
        start = descriptor.get("start", descriptor)
        end = descriptor.get("end", descriptor)
        mean_x = float(descriptor.get("focus_x", 0.5))
        mean_y = float(descriptor.get("focus_y", 0.5))
        semantic_focus = item.get("semantic_focus") if isinstance(item, dict) else None
        if isinstance(semantic_focus, dict):
            try:
                base_x = max(0.0, min(1.0, float(semantic_focus.get("x", mean_x))))
                base_y = max(0.0, min(1.0, float(semantic_focus.get("y", mean_y))))
                # CLIP elige la región que explica la narración; el seguimiento
                # de saliencia desplaza suavemente el recorte mientras el sujeto
                # se mueve dentro del mismo plano.
                start_x = base_x + max(-0.22, min(0.22, (float(start.get("focus_x", mean_x)) - mean_x) * 0.45))
                end_x = base_x + max(-0.22, min(0.22, (float(end.get("focus_x", mean_x)) - mean_x) * 0.45))
                start_y = base_y + max(-0.22, min(0.22, (float(start.get("focus_y", mean_y)) - mean_y) * 0.45))
                end_y = base_y + max(-0.22, min(0.22, (float(end.get("focus_y", mean_y)) - mean_y) * 0.45))
                focus_source = str(semantic_focus.get("source", "clip_region"))
            except (TypeError, ValueError, OverflowError):
                start_x, end_x = float(start.get("focus_x", mean_x)), float(end.get("focus_x", mean_x))
                start_y, end_y = float(start.get("focus_y", mean_y)), float(end.get("focus_y", mean_y))
                focus_source = "visual_saliency"
        else:
            start_x = float(start.get("focus_x", mean_x))
            end_x = float(end.get("focus_x", mean_x))
            start_y = float(start.get("focus_y", mean_y))
            end_y = float(end.get("focus_y", mean_y))
            focus_source = "visual_saliency"
        subject_track = subject_tracks[index] if index < len(subject_tracks) else None
        sequence_scene = sequence_scenes[index] if index < len(sequence_scenes) else {}
        sequence_scene = sequence_scene if isinstance(sequence_scene, dict) else {}
        story_role = str(item.get("story_role", "unknown")) if isinstance(item, dict) else "unknown"
        action_boundary = incoming if isinstance(incoming, dict) else outgoing
        action_story = (
            dict(subject_track.get("action_story", {}))
            if isinstance(subject_track, dict) and isinstance(subject_track.get("action_story"), dict)
            else {}
        )
        action_story["story_role"] = story_role
        if isinstance(subject_track, dict):
            try:
                track_start = subject_track.get("start", (start_x, start_y))
                track_end = subject_track.get("end", track_start)
                confidence = max(0.0, min(1.0, float(subject_track.get("confidence", 0.0))))
                if confidence >= 0.28 and len(track_start) == 2 and len(track_end) == 2:
                    start_x, start_y = float(track_start[0]), float(track_start[1])
                    end_x, end_y = float(track_end[0]), float(track_end[1])
                    focus_source = f"yolos:{str(subject_track.get('label', 'object'))}"
            except (TypeError, ValueError, IndexError, OverflowError):
                pass
        start_x, end_x = (max(0.0, min(1.0, value)) for value in (start_x, end_x))
        start_y, end_y = (max(0.0, min(1.0, value)) for value in (start_y, end_y))
        clips.append({
            "camera_motion": _camera_motion_for_clip(index, descriptor, incoming),
            "focus_x": round(start_x, 4),
            "focus_y": round(start_y, 4),
            "focus_x_end": round(end_x, 4),
            "focus_y_end": round(end_y, 4),
            "focus_source": focus_source,
            "tracked_subject": subject_track.get("label") if isinstance(subject_track, dict) and focus_source.startswith("yolos:") else None,
            "subject_confidence": round(float(subject_track.get("confidence", 0.0)), 3) if isinstance(subject_track, dict) else 0.0,
            "subject_track_id": str(subject_track.get("track_id", "")) if isinstance(subject_track, dict) else "",
            "composition": dict(subject_track.get("composition", {})) if isinstance(subject_track, dict) and isinstance(subject_track.get("composition"), dict) else {},
            "action_story": action_story,
            "story_role": story_role,
            "action_progression": str(action_boundary.get("action_progression", "not_measurable")) if action_boundary else "not_measurable",
            "visual_continuation": str(action_boundary.get("visual_continuation", "neutral_transition")) if action_boundary else "neutral_transition",
            "action_review_recommended": bool(action_boundary.get("action_review_recommended", False)) if action_boundary else False,
            "sequence_subject_id": sequence_scene.get("sequence_subject_id"),
            "subject_match_status": str(sequence_scene.get("subject_match_status", "not_measurable")),
            "subject_appearance_index": int(sequence_scene.get("subject_appearance_index", 0) or 0),
            "perspective_transition": str(sequence_scene.get("perspective_transition", "not_measurable")),
            "perspective_guidance": str(sequence_scene.get("perspective_guidance", "neutral_perspective")),
            "sequence_action_progression": str(sequence_scene.get("sequence_action_progression", "not_measurable")),
            "sequence_visual_guidance": str(sequence_scene.get("sequence_visual_guidance", "neutral_transition")),
            "sequence_review_recommended": bool(sequence_scene.get("review_recommended", False)),
            "focus_keyframes": (
                [dict(point) for point in subject_track.get("keyframes", [])
                 if isinstance(point, dict) and "time" in point and "x" in point and "y" in point]
                if isinstance(subject_track, dict) and focus_source.startswith("yolos:") else []
            ),
            "speed_ramp": bool(outgoing and outgoing["type"] == "speed_ramp"),
            "glitch_entry": bool(incoming and incoming["type"] == "glitch"),
            "intensity": float(incoming["intensity"] if incoming else (outgoing["intensity"] if outgoing else 0.3)),
            "motion_strength": round(float(descriptor.get("motion_strength", 0.0)), 3),
            "motion_energy": round(float(descriptor.get("motion_energy", 0.0)), 3),
            "color_grade": color_grades[index] if index < len(color_grades) else {},
        })
    return clips


def _log_transition_summary(transitions, log):
    counts: dict[str, int] = {}
    for index, transition in enumerate(transitions, start=1):
        effect_type = transition["type"]
        counts[effect_type] = counts.get(effect_type, 0) + 1
        log(
            f"Transición automática {index}/{len(transitions)}: "
            f"{effect_type.replace('_', ' ')} · intensidad {transition['intensity']:.2f} · "
            f"{transition['reason']}."
        )
    if transitions:
        summary = ", ".join(
            f"{name.replace('_', ' ')}: {count}" for name, count in sorted(counts.items())
        )
        log(f"Director visual: {len(transitions)} transiciones seleccionadas automáticamente ({summary}).")
    else:
        log("Director visual: solo hay un plano; se aplicará movimiento de cámara sutil cuando el contenido lo permita.")
    log("Encuadre automático: CLIP busca la región relacionada con la narración y el centro visual sigue su desplazamiento entre muestras.")
    log("Cortes inteligentes: se reduce la intensidad de efectos cuando el límite de una toma coincide con movimiento brusco.")
    return counts


def _apply_visual_continuation_guidance(transition, progression, following_role="unknown"):
    """Adapta efectos llamativos a la continuidad de acción medida."""
    status = str(progression.get("status", "not_measurable"))
    disruptive_effects = {
        "action_continues": {"flash_cut", "glitch"},
        "action_resolves": {"flash_cut", "glitch", "speed_ramp", "whip_pan"},
        "action_begins": {"flash_cut", "glitch"},
    }
    effect_type = str(transition.get("type", ""))
    intensity_limits = {
        "action_continues": 0.62,
        "action_resolves": 0.44,
        "action_begins": 0.58,
    }
    limit = intensity_limits.get(status)
    payoff_roles = {"payoff", "closing", "call_to_action"}
    settling_for_payoff = status == "action_continues" and following_role in payoff_roles
    if settling_for_payoff:
        limit = min(limit or 1.0, 0.48)
        progression["visual_continuation"] = "settle_for_story_payoff"
    if limit is not None and effect_type in disruptive_effects.get(status, set()):
        spec = _TRANSITIONS["jump_cut"]
        transition["type"] = "jump_cut"
        transition["ffmpeg_transition"] = spec["filter"]
        transition["intensity"] = min(float(transition.get("intensity", limit)), limit)
        # Conserva el solapamiento reservado por el planificador para no alterar
        # la duración final ni desplazar el punto de corte ya calculado.
        transition["reason"] = str(transition.get("reason", "")) + (
            "; corte limpio para preservar la progresión de acción"
        )
    elif settling_for_payoff and effect_type in {"whip_pan", "speed_ramp"}:
        transition["intensity"] = min(float(transition.get("intensity", 0.48)), 0.48)
        transition["reason"] = str(transition.get("reason", "")) + (
            "; movimiento asentado para el remate narrativo"
        )
    elif status == "direction_reversal" and effect_type in {"flash_cut", "glitch", "speed_ramp", "whip_pan"}:
        transition["intensity"] = min(float(transition.get("intensity", 0.56)), 0.56)
        transition["reason"] = str(transition.get("reason", "")) + (
            "; cambio direccional conservado con efecto contenido"
        )
    transition["visual_continuation"] = str(
        progression.get("visual_continuation", "neutral_transition")
    )


def _annotate_action_continuity(
    transitions, subject_tracks, log=None, montage_plan=None, action_sequence=None,
):
    """Combina comparación entre planos con relaciones observadas en toda la secuencia."""
    try:
        from action_story_director import (
            compare_action_continuity,
            compare_action_story_progression,
            _progression_result,
        )
    except ImportError:
        return transitions
    montage_plan = list(montage_plan or [])
    sequence_boundaries = (
        list(action_sequence.get("boundaries", []))
        if isinstance(action_sequence, dict) else []
    )
    for index, transition in enumerate(transitions):
        left = subject_tracks[index] if index < len(subject_tracks) else None
        right = subject_tracks[index + 1] if index + 1 < len(subject_tracks) else None
        left_action = left.get("action_story") if isinstance(left, dict) else None
        right_action = right.get("action_story") if isinstance(right, dict) else None
        left_role = str(montage_plan[index].get("story_role", "unknown")) if index < len(montage_plan) else "unknown"
        right_role = str(montage_plan[index + 1].get("story_role", "unknown")) if index + 1 < len(montage_plan) else "unknown"
        if isinstance(left_action, dict):
            left_action = {**left_action, "story_role": left_role}
        if isinstance(right_action, dict):
            right_action = {**right_action, "story_role": right_role}

        sequence_boundary = (
            sequence_boundaries[index]
            if index < len(sequence_boundaries) and isinstance(sequence_boundaries[index], dict)
            else {}
        )
        subject_relation = str(sequence_boundary.get("subject_relation", "not_measurable"))
        continuity = compare_action_continuity(left_action, right_action)
        if subject_relation == "different_appearance_candidate":
            progression = _progression_result(
                "subject_change", None, "establish_new_subject",
            )
        elif subject_relation == "same_appearance_candidate" or action_sequence is None:
            progression = compare_action_story_progression(left_action, right_action)
        else:
            progression = _progression_result(
                "not_measurable", None, "neutral_transition",
            )

        transition["action_continuity"] = continuity.get("status", "not_measurable")
        transition["action_continuity_score"] = continuity.get("score")
        transition["action_progression"] = progression["status"]
        transition["action_progression_score"] = progression["score"]
        transition["visual_continuation"] = progression["visual_continuation"]
        transition["action_review_recommended"] = progression["review_recommended"]
        transition["story_role_transition"] = f"{left_role}_to_{right_role}"
        transition["sequence_appearance_relation"] = subject_relation
        transition["sequence_perspective_transition"] = str(
            sequence_boundary.get("perspective_transition", "not_measurable")
        )
        transition["sequence_perspective_guidance"] = str(
            sequence_boundary.get("perspective_guidance", "neutral_perspective")
        )
        transition["sequence_action_progression"] = str(
            sequence_boundary.get("sequence_action_progression", "not_measurable")
        )
        transition["sequence_review_recommended"] = bool(
            sequence_boundary.get("review_recommended", False)
        )

        if continuity.get("status") == "matching_direction":
            transition["reason"] = str(transition.get("reason", "")) + "; movimiento compatible entre tomas"
        elif continuity.get("status") == "direction_change":
            if transition.get("type") in {"glitch", "flash_cut", "whip_pan", "speed_ramp"}:
                transition["intensity"] = min(0.56, float(transition.get("intensity", 0.56)))
            transition["reason"] = str(transition.get("reason", "")) + "; efecto contenido por cambio de dirección"

        _apply_visual_continuation_guidance(transition, progression, right_role)
        if progression["review_recommended"]:
            review_reason = (
                "; revisar correspondencia entre acción y narración"
                if progression["status"] == "narration_conflict"
                else "; revisar el cambio de dirección antes de aprobar la secuencia"
                if progression["status"] == "direction_reversal"
                else "; revisar progresión de acción"
            )
            transition["reason"] = str(transition.get("reason", "")) + review_reason
        if transition["sequence_review_recommended"]:
            transition["reason"] = str(transition.get("reason", "")) + "; revisar continuidad de perspectiva"
        if log and (
            progression["status"] != "not_measurable" or subject_relation != "not_measurable"
        ):
            log(
                f"Action & Story Director: corte {index + 1}, "
                f"{progression['status']} · sujeto {subject_relation} · "
                f"perspectiva {transition['sequence_perspective_transition']}."
            )
    return transitions


def plan_automatic_transitions(
    montage_plan: list[dict[str, Any]], narration_words: list[dict[str, Any]] | None,
    music_path: str | Path | None, duration: float, fps: int, log,
    cancel_event=None, music_beats: list[float] | None = None,
    descriptor_fn=None, subject_tracking: bool = False,
    subject_model_path: str | Path | None = None, subject_tracker_fn=None,
) -> dict[str, Any]:
    """Crea un plan distinto para cada corte y movimientos de cámara por clip."""
    narration = analyze_narration(narration_words, duration)
    if not montage_plan:
        return {
            "transitions": [], "clips": [], "narration": narration, "music_beats": [],
            "music_rhythm": summarize_music_rhythm([]),
            "action_sequence": {"status": "not_available", "scene_count": 0},
        }

    ffmpeg = find_ffmpeg()
    beats = list(music_beats) if music_beats is not None else analyze_music_beats(
        music_path, duration, log, cancel_event, ffmpeg=ffmpeg
    )
    descriptors = _collect_video_descriptors(montage_plan, ffmpeg, descriptor_fn, cancel_event, log)
    transitions = []
    recent: list[tuple[str, float]] = []
    cumulative_raw = float(montage_plan[0].get("take", 0.0))
    cumulative_overlap = 0.0
    for index in range(len(montage_plan) - 1):
        _check_cancel(cancel_event)
        scene_end = max(0.0, cumulative_raw - cumulative_overlap)
        transition, transition_center = _build_transition_record(
            index, montage_plan, descriptors, narration, beats, recent, scene_end, fps
        )
        transitions.append(transition)
        recent.append((transition["type"], transition_center))
        recent = [(kind, moment) for kind, moment in recent if transition_center - moment <= 12.0]
        cumulative_overlap += float(transition["duration"])
        cumulative_raw += float(montage_plan[index + 1]["take"])

    subject_tracks = [None] * len(montage_plan)
    track_montage_subjects = subject_tracker_fn
    if subject_tracking:
        if track_montage_subjects is None:
            try:
                from subject_tracking import track_montage_subjects
            except ImportError:
                track_montage_subjects = None
        if track_montage_subjects is not None:
            tracking_plan = []
            for item, descriptor in zip(montage_plan, descriptors):
                enriched = dict(item)
                for key in ("motion_strength", "motion_energy", "start_motion_strength", "end_motion_strength"):
                    try:
                        enriched[key] = max(
                            0.0, min(1.0, float(descriptor.get(key, item.get(key, 0.0))))
                        )
                    except (TypeError, ValueError, OverflowError):
                        enriched[key] = 0.0
                tracking_plan.append(enriched)
            subject_tracks = track_montage_subjects(
                tracking_plan, log, cancel_event, model_dir=subject_model_path, ffmpeg=ffmpeg,
            )
    from action_story_director import analyze_action_story_sequence
    action_sequence = analyze_action_story_sequence(subject_tracks, montage_plan)
    from cinematic_coverage_director import (
        analyze_cinematic_coverage,
        attach_coverage_proposals,
        build_coverage_candidate_plan,
        select_coverage_candidate_scenes,
    )
    coverage_scene_indices = select_coverage_candidate_scenes(
        montage_plan, subject_tracks, action_sequence,
    )
    coverage_candidates = build_coverage_candidate_plan(
        montage_plan, coverage_scene_indices,
    )
    alternative_records = []
    if coverage_candidates and track_montage_subjects is not None:
        alternative_tracks = track_montage_subjects(
            coverage_candidates, log, cancel_event,
            model_dir=subject_model_path, ffmpeg=ffmpeg,
        )
        for candidate_entry, candidate_track in zip(coverage_candidates, alternative_tracks):
            alternative_records.append({
                "scene_index": int(candidate_entry["_coverage_scene_index"]),
                "entry": candidate_entry,
                "track": candidate_track,
            })
    cinematic_coverage = analyze_cinematic_coverage(
        montage_plan, subject_tracks, action_sequence, alternative_records,
    )
    _annotate_action_continuity(
        transitions, subject_tracks, log, montage_plan, action_sequence,
    )
    clips = _build_clip_effects(
        montage_plan, descriptors, transitions, subject_tracks, action_sequence,
    )
    attach_coverage_proposals(clips, cinematic_coverage)
    if cinematic_coverage["coverage_proposal_count"]:
        log(
            f"Cinematic Coverage Director: {cinematic_coverage['coverage_proposal_count']} "
            "alternativa(s) de cobertura preparadas para revisión; no se sustituyeron planos."
        )
    elif cinematic_coverage["narrative_coverage_gap_count"]:
        log(
            f"Cinematic Coverage Director: {cinematic_coverage['narrative_coverage_gap_count']} "
            "oportunidad(es) de cobertura detectadas; no hay una alternativa medida y fiable."
        )
    counts = _log_transition_summary(transitions, log)
    composed = sum(1 for clip in clips if clip.get("composition", {}).get("shot_scale"))
    action_measured = sum(1 for clip in clips if clip.get("action_story", {}).get("action") not in (None, "unclassified"))
    if composed:
        log(f"Intelligent Composition: encuadre adaptado en {composed}/{len(clips)} tomas con sujeto detectado.")
    if action_measured:
        log(f"Action & Story Director: señales temporales de movimiento en {action_measured}/{len(clips)} tomas.")
    color_summary = summarize_color_matching(item.get("color_grade", {}) for item in clips)
    if color_summary["matched"]:
        log(
            f"Cinematic Director: igualación cromática suave aplicada a "
            f"{color_summary['matched']} de {color_summary['clips']} tomas "
            "(exposición, contraste y saturación; sin imponer un filtro uniforme)."
        )
    else:
        log("Cinematic Director: las tomas ya están equilibradas o no hay muestras fiables; se conserva el color original.")
    return {
        "transitions": transitions,
        "clips": clips,
        "narration": narration,
        "music_beats": beats,
        "music_rhythm": summarize_music_rhythm(beats, duration),
        "counts": counts,
        "subject_tracks": subject_tracks,
        "action_sequence": action_sequence,
        "cinematic_coverage": cinematic_coverage,
    }

def _transition_reason(effect_type: str, speech: dict[str, Any], beat: dict[str, Any], similarity: float, motion: float) -> str:
    parts = []
    if speech.get("kind") == "revelation":
        parts.append("palabra clave de revelación")
    elif speech.get("kind") in ("sentence_end", "phrase_end", "pause"):
        parts.append("pausa o cierre de frase")
    if float(beat.get("strength", 0.0)) >= 0.35:
        parts.append("ataque musical cercano")
    if effect_type == "match_cut" or similarity >= 0.78:
        parts.append("continuidad de composición")
    elif motion >= 0.16:
        parts.append("movimiento visual detectado")
    if not parts:
        parts.append("variación de ritmo y encuadre")
    return ", ".join(parts)


def build_transition_graph(
    piece_durations: list[float], transitions: list[dict[str, Any]],
) -> tuple[str, float]:
    """Construye el grafo xfade y devuelve también su duración exacta."""
    if not piece_durations:
        return "", 0.0
    if len(piece_durations) == 1:
        return "[0:v]format=yuv420p[vout]", float(piece_durations[0])
    if len(transitions) != len(piece_durations) - 1:
        raise ValueError("Debe existir exactamente una transición por cada unión de clips.")
    graph = [f"[{index}:v]settb=AVTB,format=yuv420p[v{index}]" for index in range(len(piece_durations))]
    previous = "v0"
    raw_elapsed = float(piece_durations[0])
    overlap_elapsed = 0.0
    for index, transition in enumerate(transitions):
        duration = max(0.001, float(transition["duration"]))
        offset = max(0.0, raw_elapsed - overlap_elapsed - duration)
        next_label = f"x{index + 1}"
        filter_name = str(transition["ffmpeg_transition"])
        graph.append(
            f"[{previous}][v{index + 1}]xfade=transition={filter_name}:"
            f"duration={duration:.4f}:offset={offset:.6f}[{next_label}]"
        )
        previous = next_label
        raw_elapsed += float(piece_durations[index + 1])
        overlap_elapsed += duration
    graph.append(f"[{previous}]format=yuv420p[vout]")
    return ";".join(graph), max(0.0, raw_elapsed - overlap_elapsed)


def build_clip_effect_filter(
    effect: dict[str, Any], take: float, width: int, height: int, fps: int,
) -> str:
    """Genera filtros de movimiento sutil, speed-ramp y glitch para un clip."""
    filters: list[str] = []
    take = max(0.1, float(take))
    fps = max(1, int(fps))
    frames = max(1, int(round(take * fps)))
    if effect.get("speed_ramp"):
        ramp_window = min(0.34, take * 0.14)
        ramp_start = max(0.05, take - ramp_window)
        speed = 1.34
        compression = 1.0 - (1.0 / speed)
        pad = ramp_window * compression + 0.025
        filters.append(
            "setpts='if(gte(T,{start:.6f}),PTS-(T-{start:.6f})*{compression:.6f}/TB,PTS)'".format(
                start=ramp_start, compression=compression,
            )
        )
        filters.append(f"tpad=stop_mode=clone:stop_duration={pad:.4f}")
        filters.append(f"trim=duration={take:.4f}")

    camera = str(effect.get("camera_motion", "static"))
    if camera != "static":
        progress = f"min(on/{frames:.1f},1)"
        if camera == "punch_in":
            zoom = f"1+0.105*min(on/{max(1.0, frames * 0.18):.1f},1)"
            x = "(iw-iw/zoom)/2"
            y = "(ih-ih/zoom)/2"
        elif camera == "push_in":
            zoom = f"1+0.055*{progress}"
            x = "(iw-iw/zoom)/2"
            y = "(ih-ih/zoom)/2"
        elif camera == "pull_out":
            zoom = f"1.055-0.055*{progress}"
            x = "(iw-iw/zoom)/2"
            y = "(ih-ih/zoom)/2"
        elif camera == "pan_left":
            zoom = "1.045"
            x = f"(iw-iw/zoom)*{progress}"
            y = "(ih-ih/zoom)/2"
        elif camera == "pan_right":
            zoom = "1.045"
            x = f"(iw-iw/zoom)*(1-{progress})"
            y = "(ih-ih/zoom)/2"
        else:
            zoom = "1.0"
            x = "(iw-iw/zoom)/2"
            y = "(ih-ih/zoom)/2"
        filters.append(
            f"zoompan=z='{zoom}':x='{x}':y='{y}':d=1:s={int(width)}x{int(height)}:fps={fps}"
        )
    if effect.get("glitch_entry"):
        intensity = max(0.2, min(1.0, float(effect.get("intensity", 0.4))))
        noise_amount = int(round(8 + intensity * 10))
        filters.append(f"eq=contrast=1.12:saturation=1.25:enable='between(t,0,0.11)'")
        filters.append(f"noise=alls={noise_amount}:allf=t+u:enable='between(t,0,0.11)'")
    filters.append(f"trim=duration={take:.4f}")
    filters.append("setpts=PTS-STARTPTS")
    return ",".join(filters) if filters else "null"


__all__ = [
    "analyze_narration", "analyze_music_beats", "summarize_music_rhythm", "recommend_shot_duration",
    "align_montage_cuts_to_audio",
    "plan_automatic_transitions", "build_transition_graph", "build_clip_effect_filter",
    "_annotate_action_continuity",
]
