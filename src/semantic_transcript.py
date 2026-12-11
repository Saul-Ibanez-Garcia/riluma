#!/usr/bin/env python3
"""Segmentación de transcripciones temporizadas para análisis semántico."""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from typing import Any

DEFAULT_SEGMENT_SECONDS = 4.0
_SEGMENT_SECONDS = DEFAULT_SEGMENT_SECONDS


def _finite_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _normalize_transcript_words(words):
    valid = []
    for item in words or []:
        if not isinstance(item, Mapping):
            continue
        text = str(item.get("word", "")).strip()
        raw_start = _finite_number(item.get("start", 0.0))
        raw_end = _finite_number(item.get("end", raw_start))
        if (
            not text or raw_start is None or raw_end is None
            or raw_end < raw_start or raw_end < 0.0
        ):
            continue
        start = max(0.0, raw_start)
        valid.append({"start": start, "end": raw_end, "word": text})
    valid.sort(key=lambda item: item["start"])
    if not valid:
        raise RuntimeError("No hay transcripción temporizada para el montaje semántico.")
    return valid


def _build_transcript_chunks(duration, step):
    chunks = []
    cursor = 0.0
    while cursor < duration:
        finish = min(duration, cursor + step)
        chunks.append({"start": cursor, "end": finish, "text": ""})
        cursor = finish
    return chunks


def _clip_transcript_words(valid_words, duration):
    """Descarta palabras externas y recorta intervalos que cruzan el clip."""
    clipped = []
    for item in valid_words:
        start = max(0.0, float(item["start"]))
        end = min(float(duration), float(item["end"]))
        if end < start or start >= duration:
            continue
        clipped.append({"start": start, "end": end, "word": item["word"]})
    if not clipped:
        raise RuntimeError(
            "La transcripción no contiene palabras dentro de la duración del montaje."
        )
    return clipped


def _transcript_boundary_events(valid_words, duration):
    """Propone cortes naturales en cierres de frase y pausas de la voz."""
    events = []
    for index, item in enumerate(valid_words):
        end = min(float(duration), max(0.0, float(item["end"])))
        token = str(item.get("word", "")).rstrip()
        if token.endswith((".", "!", "?", "…")):
            events.append((end, 0.28, "sentence"))
        elif token.endswith((":", ";", ",")):
            events.append((end, 0.12, "phrase"))

        if index + 1 < len(valid_words):
            next_start = max(0.0, float(valid_words[index + 1]["start"]))
            gap = next_start - end
            if gap >= 0.22:
                midpoint = end + gap / 2.0
                priority = min(0.22, 0.10 + (gap - 0.22) * 0.10)
                events.append((midpoint, priority, "pause"))
    return [event for event in events if 0.0 < event[0] < float(duration)]


def _align_chunk_boundaries(chunks, valid_words, duration, step):
    """Mueve los límites ideales a un cierre o una pausa cercana sin crear microescenas."""
    if len(chunks) <= 1:
        return chunks
    events = _transcript_boundary_events(valid_words, duration)
    selected_boundaries = []
    previous = 0.0
    minimum_scene = min(1.5, max(0.5, float(step) * 0.45))
    for boundary_index in range(1, len(chunks)):
        ideal = min(float(duration), float(step) * boundary_index)
        remaining_scenes = len(chunks) - boundary_index
        lower = previous + minimum_scene
        upper = float(duration) - minimum_scene * remaining_scenes
        ideal = max(lower, min(upper, ideal))
        nearby = [
            event for event in events
            if lower <= event[0] <= upper and abs(event[0] - ideal) <= 0.9
        ]
        if nearby:
            selected = min(
                nearby,
                key=lambda event: (
                    abs(event[0] - ideal) - event[1],
                    abs(event[0] - ideal),
                    event[0],
                ),
            )[0]
        else:
            selected = ideal
        selected = max(lower, min(upper, selected))
        selected_boundaries.append(selected)
        previous = selected

    aligned = []
    start = 0.0
    for boundary in selected_boundaries:
        aligned.append({"start": start, "end": boundary, "text": ""})
        start = boundary
    aligned.append({"start": start, "end": float(duration), "text": ""})
    return aligned


def _index_words_by_chunk(valid_words, chunks, duration):
    boundaries = [chunk["end"] for chunk in chunks[:-1]]
    selected_words = [[] for _chunk in chunks]
    midpoint_index = []
    for original_index, item in enumerate(valid_words):
        clipped_start = max(0.0, float(item["start"]))
        clipped_end = min(float(duration), float(item["end"]))
        if clipped_end < clipped_start:
            continue
        midpoint = (clipped_start + clipped_end) / 2.0
        if not 0.0 <= midpoint < duration:
            continue
        midpoint_index.append((midpoint, original_index))
        selected_words[bisect_right(boundaries, midpoint)].append(item["word"])
    return selected_words, sorted(midpoint_index)


def _build_nearest_word_index(midpoint_index):
    unique_midpoints = []
    first_indices = []
    for midpoint, original_index in midpoint_index:
        if not unique_midpoints or midpoint != unique_midpoints[-1]:
            unique_midpoints.append(midpoint)
            first_indices.append(original_index)
    return unique_midpoints, first_indices


def _nearest_word(valid_words, nearest_index, target_midpoint):
    unique_midpoints, first_indices = nearest_index
    position = bisect_left(unique_midpoints, target_midpoint)
    candidates = []
    if position > 0:
        candidates.append(position - 1)
    if position < len(unique_midpoints):
        candidates.append(position)
    nearest = min(
        candidates,
        key=lambda candidate: (
            abs(unique_midpoints[candidate] - target_midpoint),
            first_indices[candidate],
        ),
    )
    return valid_words[first_indices[nearest]]["word"]


def _format_transcript_chunk(chunk, selected_words, valid_words, nearest_index, context):
    if not selected_words:
        midpoint = (chunk["start"] + chunk["end"]) / 2.0
        selected_words = [_nearest_word(valid_words, nearest_index, midpoint)]
    phrase = " ".join(selected_words).strip()
    query = f"Narración del video: {phrase}."
    if context:
        query = f"Contexto e intención visual: {context}. {query}"
    chunk["text"] = query


def transcript_segments(
    words: list[dict[str, Any]],
    target_duration: float,
    context: str = "",
    segment_seconds: float = _SEGMENT_SECONDS,
) -> list[dict[str, Any]]:
    """Agrupa palabras temporizadas en fragmentos alineados con la duración real."""
    duration_value = _finite_number(target_duration)
    if duration_value is None or duration_value <= 0.0:
        raise ValueError("La duración del montaje debe ser un número finito y positivo.")
    step_value = _finite_number(segment_seconds)
    if step_value is None or step_value <= 0.0:
        raise ValueError("La duración de los segmentos debe ser un número finito y positivo.")

    duration = max(0.1, duration_value)
    step = max(1.5, min(8.0, step_value))
    valid_words = _clip_transcript_words(_normalize_transcript_words(words), duration)
    chunks = _build_transcript_chunks(duration, step)
    chunks = _align_chunk_boundaries(chunks, valid_words, duration, step)
    selected_words, midpoint_index = _index_words_by_chunk(valid_words, chunks, duration)
    nearest_index = _build_nearest_word_index(midpoint_index)
    context_text = str(context or "").strip()
    for chunk, words_in_chunk in zip(chunks, selected_words):
        _format_transcript_chunk(
            chunk, words_in_chunk, valid_words, nearest_index, context_text,
        )
    return chunks


__all__ = ["transcript_segments"]
