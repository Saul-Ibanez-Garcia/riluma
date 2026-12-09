#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reglas deterministas para adaptar la mezcla musical al ritmo de la voz."""
from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class MusicDuckingProfile:
    """Parámetros acotados para el compresor sidechain de la música."""

    threshold: float = 0.022
    ratio: float = 5.0
    attack_ms: int = 24
    release_ms: int = 440
    median_pause_ms: int | None = None
    words_per_second: float | None = None
    words_analyzed: int = 0
    basis: str = "fallback"

    def to_mapping(self) -> dict[str, Any]:
        return asdict(self)


def _valid_word_times(words: Iterable[dict[str, Any]] | None) -> list[tuple[float, float]]:
    valid: list[tuple[float, float]] = []
    for item in list(words or [])[:50_000]:
        if not isinstance(item, dict) or not str(item.get("word", "") or "").strip():
            continue
        try:
            start = float(item.get("start"))
            end = float(item.get("end"))
        except (TypeError, ValueError, OverflowError):
            continue
        if not (math.isfinite(start) and math.isfinite(end)):
            continue
        if start < 0.0 or end <= start:
            continue
        valid.append((start, end))
    valid.sort(key=lambda interval: (interval[0], interval[1]))
    return valid


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def recommend_music_ducking(
    narration_words: Iterable[dict[str, Any]] | None,
) -> MusicDuckingProfile:
    """Sugiere sidechain según la cadencia medida de Whisper.

    Sin suficientes marcas temporales, conserva exactamente el perfil histórico.
    Las pausas largas permiten que la música recupere antes; el habla densa
    mantiene la reducción durante más tiempo. No modifica el audio por sí sola.
    """
    intervals = _valid_word_times(narration_words)
    if len(intervals) < 4:
        return MusicDuckingProfile()

    active_span = intervals[-1][1] - intervals[0][0]
    if not math.isfinite(active_span) or active_span < 0.8:
        return MusicDuckingProfile()

    gaps = [
        max(0.0, next_start - current_end)
        for (_start, current_end), (next_start, _end) in zip(intervals, intervals[1:])
        if -0.08 <= next_start - current_end <= 1.2
    ]
    if len(gaps) < 3:
        return MusicDuckingProfile()

    median_gap = statistics.median(gaps)
    words_per_second = len(intervals) / active_span

    # Durante una locución densa se evita que la música reaparezca entre sílabas.
    # Cuando hay pausas expresivas, la liberación es más rápida para recuperar ambiente.
    release_ms = int(round(_clamp(440.0 - (median_gap * 650.0), 260.0, 520.0)))
    attack_ms = 16 if words_per_second >= 2.4 else 26
    ratio = round(_clamp(4.4 + (words_per_second - 1.4) * 0.62, 4.2, 5.8), 2)
    threshold = round(_clamp(0.024 - (words_per_second - 1.4) * 0.0022, 0.018, 0.026), 4)

    return MusicDuckingProfile(
        threshold=threshold,
        ratio=ratio,
        attack_ms=attack_ms,
        release_ms=release_ms,
        median_pause_ms=int(round(median_gap * 1000.0)),
        words_per_second=round(words_per_second, 3),
        words_analyzed=len(intervals),
        basis="whisper_timestamps",
    )
