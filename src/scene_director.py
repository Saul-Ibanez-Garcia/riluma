#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Planificador de escenas para revisar coincidencias narración ↔ video con CLIP.

La vista previa de escenas reutiliza el transcriptor y el modelo CLIP local de
Riluma. Devuelve un guion gráfico editable/revisable en JSON; el montaje final
sigue pasando por el planificador validado de reel_core.py.
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from semantic_confidence import classify_semantic_match, minimum_clip_similarity
from narrative_structure import summarize_narrative_assignments


def _check_cancel(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Preparación del plan de escenas cancelada.")


def _segment_spoken_text(segment: dict[str, Any]) -> str:
    value = str(segment.get("text", ""))
    if "Narración del video:" in value:
        value = value.split("Narración del video:", 1)[1]
    return value.strip().rstrip(".").strip()


def _candidate_score(candidate: dict[str, Any], segment_index: int) -> float | None:
    scores = candidate.get("scores") or []
    if segment_index >= len(scores):
        return None
    try:
        score = float(scores[segment_index])
    except (TypeError, ValueError, OverflowError):
        return None
    return score if math.isfinite(score) else None


def _source_score(item: dict[str, Any], segment_index: int, dummy_weight: float) -> float:
    candidate_scores = [
        score for candidate in (item.get("scene_candidates") or [])
        if (score := _candidate_score(candidate, segment_index)) is not None
    ]
    if candidate_scores:
        return max(candidate_scores)
    semantic_scores = item.get("semantic_scores") or []
    if segment_index < len(semantic_scores):
        try:
            score = float(semantic_scores[segment_index])
            if math.isfinite(score):
                return score
        except (TypeError, ValueError, OverflowError):
            pass
    return dummy_weight


def _build_score_grid(segments, items, dummy_weight):
    return [
        [_source_score(item, segment_index, dummy_weight) for item in items]
        for segment_index, _segment in enumerate(segments)
    ]


def _rank_segment_sources(score_grid, segment_index):
    return sorted(
        ((score_grid[segment_index][source_index], source_index)
         for source_index in range(len(score_grid[segment_index]))),
        key=lambda entry: entry[0], reverse=True,
    )


def _best_candidate_offset(item, segment_index):
    best_candidate = None
    for candidate in item.get("scene_candidates") or []:
        score = _candidate_score(candidate, segment_index)
        if score is not None and (best_candidate is None or score > best_candidate[0]):
            best_candidate = (score, candidate)
    if best_candidate is None:
        return 0.0
    try:
        return max(0.0, float(best_candidate[1].get("offset", 0.0)))
    except (TypeError, ValueError):
        return 0.0


def _segment_bounds(segment):
    try:
        start = max(0.0, float(segment.get("start", 0.0)))
        return start, max(start, float(segment.get("end", start)))
    except (TypeError, ValueError):
        return 0.0, 0.0


def _scene_alternatives(items, ranked_sources, selected_index, maximum_alternatives):
    alternatives = []
    for score, source_index in ranked_sources:
        if source_index == selected_index:
            continue
        alternatives.append({
            "clip_name": Path(str(items[source_index]["path"])).name,
            "score": round(float(score), 5),
        })
        if len(alternatives) >= max(0, int(maximum_alternatives)):
            break
    return alternatives


def _build_scene_entry(segment_index, source_index, segments, items, score_grid,
                       ranked_sources, maximum_alternatives):
    item = items[source_index]
    segment = segments[segment_index]
    assigned_score = score_grid[segment_index][source_index]
    second_score = ranked_sources[1][0] if len(ranked_sources) > 1 else None
    margin = assigned_score - second_score if second_score is not None else 1.0
    best_available_score = ranked_sources[0][0] if ranked_sources else None
    match = classify_semantic_match(assigned_score, best_available_score)
    review_recommended = bool(match["review_recommended"] or margin < 0.015)
    source_offset = max(0.0, float(item.get("source_offset", 0.0)))
    start, end = _segment_bounds(segment)
    path = Path(str(item["path"]))
    return {
        "scene": segment_index + 1,
        "start": round(start, 3),
        "end": round(end, 3),
        "narration": _segment_spoken_text(segment),
        "clip_name": path.name,
        "clip_path": str(path.resolve(strict=False)),
        "clip_offset": round(source_offset + _best_candidate_offset(item, segment_index), 3),
        "match_score": round(float(assigned_score), 5),
        "match_margin": round(float(margin), 5),
        "match_status": match["status"],
        "match_threshold": match["threshold"],
        "best_available_score": match["best_available_score"],
        "match_sufficient": match["status"] == "matched",
        "review_recommended": review_recommended,
        "story_role": str(segment.get("story_role", "unknown")),
        "story_role_confidence": float(segment.get("story_role_confidence", 0.0)),
        "story_role_evidence": str(segment.get("story_role_evidence", "insufficient_evidence")),
        "story_position_hint": str(segment.get("story_position_hint", "unknown")),
        "alternatives": _scene_alternatives(items, ranked_sources, source_index, maximum_alternatives),
    }


def assign_scene_plan(segments: list[dict[str, Any]], items: list[dict[str, Any]],
                      maximum_alternatives: int = 3) -> list[dict[str, Any]]:
    """Asigna fuentes únicas a los tramos mediante matching global de pesos."""
    if not segments or not items:
        return []
    try:
        from .semantic_montage import _maximum_weight_assignment
    except ImportError:
        from semantic_montage import _maximum_weight_assignment

    segment_count, source_count = len(segments), len(items)
    size = max(segment_count, source_count)
    dummy_weight = -2.0
    score_grid = _build_score_grid(segments, items, dummy_weight)
    weights = [
        [
            score_grid[row_index][column_index]
            if row_index < segment_count and column_index < source_count else dummy_weight
            for column_index in range(size)
        ]
        for row_index in range(size)
    ]
    assignment = _maximum_weight_assignment(weights)
    plan = []
    for segment_index, source_index in enumerate(assignment[:segment_count]):
        if source_index >= source_count:
            continue
        ranked_sources = _rank_segment_sources(score_grid, segment_index)
        plan.append(_build_scene_entry(
            segment_index, source_index, segments, items, score_grid,
            ranked_sources, maximum_alternatives,
        ))
    plan.sort(key=lambda row: (row["start"], row["scene"]))
    return plan

def _validate_analysis_inputs(core, audio_path, clip_paths, model_path):
    audio = Path(audio_path).expanduser().resolve(strict=False)
    model_dir = Path(model_path).expanduser().resolve(strict=False)
    if not audio.is_file():
        raise RuntimeError("Selecciona una narración de audio existente.")
    if not model_dir.is_dir() or not (model_dir / "config.json").is_file():
        raise RuntimeError("No se encontró una carpeta válida del modelo CLIP local.")
    if not clip_paths:
        raise RuntimeError("Añade videos fuente antes de preparar el plan de escenas.")
    if not core.find_ffmpeg() or not core.find_ffprobe():
        raise RuntimeError("Se necesitan FFmpeg y FFprobe para analizar la narración y los videos.")
    return audio, model_dir


def _transcribe_audio(core, audio, log, cancel_event, whisper_model,
                      whisper_language, whisper_prompt, whisper_accuracy):
    _check_cancel(cancel_event)
    duration, audio_types = core.probe_media(audio, "audio")
    if "audio" not in audio_types:
        raise RuntimeError("El archivo seleccionado no contiene audio utilizable.")
    log("Director de escenas: transcribiendo la narración con marcas de tiempo…")
    words = core.transcribe_words(
        audio, log, cancel_event,
        model_size=whisper_model,
        language=whisper_language,
        prompt=whisper_prompt,
        accuracy=whisper_accuracy,
    )
    return duration, words


def _collect_valid_clips(core, clip_paths, closing_video, log, cancel_event):
    valid_clips = []
    seen = set()
    reserved = [closing_video] if closing_video and Path(closing_video).is_file() else []
    for raw_path in clip_paths:
        _check_cancel(cancel_event)
        path = Path(raw_path).expanduser().resolve(strict=False)
        key = os.path.normcase(str(path))
        if key in seen:
            continue
        seen.add(key)
        if not path.is_file():
            log(f"Director de escenas: se omite un archivo ausente: {path.name}")
            continue
        try:
            duration, streams = core.probe_media(path, "video")
            if "video" not in streams or duration <= 0.5:
                log(f"Director de escenas: se omite {path.name}; no tiene video utilizable.")
                continue
            valid_clips.append((path, duration))
        except Exception as exc:
            log(f"Director de escenas: no se pudo analizar {path.name}: {exc}")

    valid_clips = core.deduplicate_identical_files(valid_clips, log, reserved_paths=reserved)
    valid_clips = core.deduplicate_visually_similar_files(
        valid_clips, log, reserved_paths=reserved, cancel_event=cancel_event,
    )
    if not valid_clips:
        raise RuntimeError("No hay videos fuente únicos y utilizables para el plan de escenas.")
    return valid_clips


def _resolve_trim_range(path, full_duration, trim_ranges):
    canonical = str(Path(path).resolve(strict=False))
    trim = trim_ranges.get(canonical, trim_ranges.get(str(path), {})) if isinstance(trim_ranges, dict) else {}
    try:
        if isinstance(trim, (list, tuple)) and len(trim) >= 2:
            trim_start, trim_end = float(trim[0]), float(trim[1])
        elif isinstance(trim, dict):
            trim_start = float(trim.get("start", 0.0))
            trim_end = float(trim.get("end", full_duration))
        else:
            trim_start, trim_end = 0.0, float(full_duration)
    except (TypeError, ValueError):
        trim_start, trim_end = 0.0, float(full_duration)

    trim_start = max(0.0, min(float(full_duration), trim_start))
    trim_end = max(0.0, min(float(full_duration), trim_end))
    if trim_end - trim_start < 0.15:
        return 0.0, float(full_duration)
    return trim_start, trim_end


def _prepare_scene_items(core, valid_clips, trim_ranges, framing, width, height, cancel_event):
    items = []
    for path, full_duration in valid_clips:
        _check_cancel(cancel_event)
        trim_start, trim_end = _resolve_trim_range(path, full_duration, trim_ranges)
        effective_duration = max(0.0, trim_end - trim_start)
        profile = core.probe_video_profile(path)
        score = core._clip_quality_score(profile, effective_duration, framing, width=width, height=height)
        items.append({
            "path": Path(path), "duration": effective_duration,
            "source_duration": float(full_duration), "source_offset": trim_start,
            "trim_end": trim_end, "profile": profile, "score": float(score),
        })
    return items


def _build_scene_result(audio, model_dir, duration, context, words, items, segments, plan):
    review_count = sum(bool(row["review_recommended"]) for row in plan)
    insufficient_count = sum(not bool(row.get("match_sufficient", False)) for row in plan)
    return {
        "schema_version": 2,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "audio_path": str(audio),
        "audio_name": audio.name,
        "audio_duration": round(float(duration), 3),
        "model": "openai/clip-vit-base-patch32",
        "model_path": str(model_dir),
        "context": str(context or ""),
        "source_count": len(items),
        "transcript_word_count": len(words),
        "segment_count": len(segments),
        "assigned_scene_count": len(plan),
        "review_recommended_count": review_count,
        "insufficient_match_count": insufficient_count,
        "semantic_match_threshold": minimum_clip_similarity(),
        "semantic_threshold_note": (
            "Umbral coseno CLIP heurístico y configurable; no es una probabilidad calibrada. "
            "Las escenas sin coincidencia suficiente se conservan como borradores revisables."
        ),
        "narrative_arc": summarize_narrative_assignments(plan),
        "rule": "Cada video fuente se recomienda como máximo una vez; las coincidencias son sugerencias para revisión y las débiles quedan marcadas como borrador.",
        "scenes": plan,
    }


def analyze_scene_plan(core, audio_path: str, clip_paths: list[str], model_path: str,
                       context: str, shot_duration: float, framing: str,
                       width: int, height: int, trim_ranges: dict[str, Any],
                       log, cancel_event=None, closing_video: str = "",
                       whisper_model: str = "medium", whisper_language: str = "es",
                       whisper_prompt: str = "", whisper_accuracy: str = "balanced") -> dict[str, Any]:
    """Orquesta validación, transcripción, preparación de fuentes y matching CLIP."""
    audio, model_dir = _validate_analysis_inputs(core, audio_path, clip_paths, model_path)
    duration, words = _transcribe_audio(
        core, audio, log, cancel_event, whisper_model,
        whisper_language, whisper_prompt, whisper_accuracy,
    )
    valid_clips = _collect_valid_clips(core, clip_paths, closing_video, log, cancel_event)
    items = _prepare_scene_items(
        core, valid_clips, trim_ranges, framing, width, height, cancel_event,
    )
    try:
        from .semantic_montage import score_sources
    except ImportError:
        from semantic_montage import score_sources
    segments = score_sources(
        items, words, duration, str(context or ""), str(model_dir), log,
        cancel_event=cancel_event, segment_seconds=shot_duration,
    )
    plan = assign_scene_plan(segments, items)
    if not plan:
        raise RuntimeError("CLIP no pudo producir asignaciones de escenas para esta narración.")
    return _build_scene_result(audio, model_dir, duration, context, words, items, segments, plan)


__all__ = ["assign_scene_plan", "analyze_scene_plan"]
