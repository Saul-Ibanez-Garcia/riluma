#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Planificación de montaje a partir de calidad, duración y coincidencia semántica."""
from __future__ import annotations

import math
import os
import statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from reel_constants import WIDTH, HEIGHT, FPS
from clip_analysis import (
    probe_video_profile,
    _clip_quality_score,
    _order_for_visual_variety,
    _duration_prefix_sums,
    _allocate_unique_takes,
    _sample_frame_quality,
    _choose_segment_start,
)
from autodirector_engine import score_scene_candidate
from semantic_confidence import minimum_clip_similarity

_PROFILE_FALLBACK = {"width": 0, "height": 0, "fps": 0.0, "bit_rate": 0}
_MIN_TRIM_DURATION = 0.15
_DURATION_EPSILON = 1e-6


def _path_key(path: str | Path) -> str:
    return os.path.normcase(str(Path(path).resolve(strict=False)))


def _deduplicate_sources(
    valid_clips: Iterable[tuple[str | Path, float]],
    log: Callable[[str], None],
) -> list[tuple[Path, float]]:
    """Normaliza rutas y descarta fuentes duplicadas conservando el orden inicial."""
    unique_sources: list[tuple[Path, float]] = []
    seen: set[str] = set()
    for raw_path, raw_duration in valid_clips:
        path = Path(raw_path).expanduser().resolve(strict=False)
        key = _path_key(path)
        if key in seen:
            log(f"Aviso: fuente duplicada descartada: {path.name}")
            continue
        seen.add(key)
        unique_sources.append((path, raw_duration))
    return unique_sources


def _probe_one_source(source: tuple[Path, float]) -> tuple[Path, dict[str, Any], Exception | None]:
    path, _duration = source
    try:
        return path, probe_video_profile(path), None
    except Exception as exc:  # Una métrica auxiliar no invalida un video ya aceptado.
        return path, dict(_PROFILE_FALLBACK), exc


def _probe_source_profiles(
    sources: Sequence[tuple[Path, float]],
    log: Callable[[str], None],
) -> dict[str, dict[str, Any]]:
    """Consulta FFprobe con concurrencia acotada y conserva el orden de entrada."""
    if len(sources) > 1:
        with ThreadPoolExecutor(
            max_workers=min(3, len(sources)),
            thread_name_prefix="RilumaVideoProbe",
        ) as executor:
            results = list(executor.map(_probe_one_source, sources))
    else:
        results = [_probe_one_source(source) for source in sources]

    profiles: dict[str, dict[str, Any]] = {}
    for path, profile, error in results:
        profiles[_path_key(path)] = profile
        if error is not None:
            log(
                f"Aviso: no se pudieron medir resolución/FPS de {path.name}; "
                f"se incluirá con prioridad neutra. Detalle: {error}"
            )
    return profiles


def _normalize_trim_range(
    trim: Any,
    source_duration: float,
) -> tuple[float, float]:
    """Devuelve un intervalo de recorte válido o el rango completo de la fuente."""
    if isinstance(trim, (list, tuple)) and len(trim) >= 2:
        raw_start, raw_end = trim[0], trim[1]
    elif isinstance(trim, Mapping):
        raw_start = trim.get("start", 0.0)
        raw_end = trim.get("end", source_duration)
    else:
        raw_start, raw_end = 0.0, source_duration

    try:
        start = max(0.0, min(source_duration, float(raw_start)))
        end = max(0.0, min(source_duration, float(raw_end)))
    except (TypeError, ValueError, OverflowError):
        return 0.0, source_duration

    if end - start < _MIN_TRIM_DURATION:
        return 0.0, source_duration
    return start, end


def _build_source_candidates(
    sources: Sequence[tuple[Path, float]],
    profiles: Mapping[str, Mapping[str, Any]],
    framing: str,
    width: int,
    height: int,
    trim_ranges: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """Combina metadatos, recortes y puntuación técnica de cada fuente."""
    candidates: list[dict[str, Any]] = []
    trims = trim_ranges or {}
    for path, raw_duration in sources:
        source_duration = max(0.0, float(raw_duration))
        trim = trims.get(str(path), trims.get(str(Path(path)), {}))
        trim_start, trim_end = _normalize_trim_range(trim, source_duration)
        effective_duration = max(0.0, trim_end - trim_start)
        profile = dict(profiles.get(_path_key(path), _PROFILE_FALLBACK))
        candidates.append({
            "path": path,
            "duration": effective_duration,
            "source_duration": source_duration,
            "source_offset": trim_start,
            "trim_end": trim_end,
            "profile": profile,
            "score": _clip_quality_score(
                profile, effective_duration, framing, width=width, height=height
            ),
        })
    return candidates


def _rank_source_candidates(
    candidates: list[dict[str, Any]],
    target_duration: float,
    shot_duration: float,
    semantic_words: Sequence[Mapping[str, Any]] | None,
    semantic_prompt: str,
    semantic_model_path: str,
    log: Callable[[str], None],
    cancel_event: Any,
    semantic_fallback: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Aplica ranking técnico o ranking semántico CLIP."""
    semantic_mode = bool(semantic_words)
    semantic_segments: list[dict[str, Any]] = []
    if semantic_mode:
        from semantic_montage import score_sources

        try:
            semantic_segments = score_sources(
                candidates,
                semantic_words,
                target_duration,
                str(semantic_prompt or ""),
                str(semantic_model_path or ""),
                log,
                cancel_event,
                segment_seconds=shot_duration,
            )
        except Exception as exc:
            if (not semantic_fallback) or (cancel_event is not None and cancel_event.is_set()):
                raise
            log(
                "AutoDirector: falló el análisis CLIP; se usará la selección automática "
                f"por calidad y variedad. Detalle: {type(exc).__name__}: {exc}"
            )
            ranked = sorted(candidates, key=lambda item: (
                item["score"], item["duration"], item["path"].name.casefold()
            ), reverse=True)
            return ranked, [], False
        ranked = sorted(candidates, key=lambda item: (
            item.get("selection_score", item["score"]),
            item["score"],
            item["duration"],
            item["path"].name.casefold(),
        ), reverse=True)
        log("Selección de fuentes: coincidencia CLIP con la narración + calidad técnica.")
        return ranked, semantic_segments, True

    ranked = sorted(candidates, key=lambda item: (
        item["score"], item["duration"], item["path"].name.casefold()
    ), reverse=True)
    return ranked, semantic_segments, False


def _select_sources_for_duration(
    ranked: Sequence[dict[str, Any]],
    target_duration: float,
    requested_transition: bool,
    shot_duration: float,
    log: Callable[[str], None],
) -> tuple[list[dict[str, Any]], float, float]:
    """Selecciona el mínimo número de fuentes únicas que cubre la narración."""
    transition = 0.25 if requested_transition and target_duration > 0.6 else 0.0
    try:
        desired_shot = max(2.0, min(8.0, float(shot_duration)))
    except (TypeError, ValueError, OverflowError):
        desired_shot = 4.0

    if not ranked:
        return [], 0.0, 0.0

    initial_count = min(
        len(ranked),
        max(1, int(math.ceil(target_duration / max(0.75, desired_shot - transition)))),
    )
    duration_prefix = _duration_prefix_sums(ranked)
    for count in range(initial_count, len(ranked) + 1):
        required = target_duration + transition * max(0, count - 1)
        if duration_prefix[count] >= required - _DURATION_EPSILON:
            return list(ranked[:count]), transition, required

    if transition > 0.0:
        log(
            "Material insuficiente para mantener todos los fundidos sin repetir fuentes; "
            "se priorizará cubrir la narración con cortes limpios."
        )
        transition = 0.0
        for count in range(initial_count, len(ranked) + 1):
            if duration_prefix[count] >= target_duration - _DURATION_EPSILON:
                return list(ranked[:count]), transition, target_duration

    # No se repiten fuentes: si el material es corto se conserva el último fotograma.
    log(
        "AVISO: la duración total de los videos únicos no alcanza la narración. "
        "No se repetirá ningún video; el último fotograma se mantendrá durante "
        "el tiempo faltante."
    )
    return list(ranked), 0.0, duration_prefix[-1]


def _log_omitted_sources(
    ranked: Sequence[dict[str, Any]],
    chosen: Sequence[dict[str, Any]],
    log: Callable[[str], None],
) -> None:
    selected_keys = {_path_key(item["path"]) for item in chosen}
    omitted = [item["path"].name for item in ranked if _path_key(item["path"]) not in selected_keys]
    if not omitted:
        return
    visible = ", ".join(omitted[:8])
    if len(omitted) > 8:
        visible += f" y {len(omitted) - 8} más"
    log(f"Se omiten {len(omitted)} fuente(s) porque la duración objetivo no necesita más videos: {visible}.")


def _order_selected_sources(
    original: Sequence[dict[str, Any]],
    chosen: Sequence[dict[str, Any]],
    semantic_segments: Sequence[dict[str, Any]],
    semantic_mode: bool,
    manual_order: bool,
    width: int,
    height: int,
    log: Callable[[str], None],
) -> list[dict[str, Any]]:
    """Aplica el orden manual, narrativo o de variedad visual."""
    if manual_order:
        chosen_keys = {_path_key(item["path"]) for item in chosen}
        ordered = [item for item in original if _path_key(item["path"]) in chosen_keys]
        log("Orden de montaje: se respeta el orden manual de la lista.")
        return ordered
    if semantic_mode:
        from semantic_montage import order_sources_for_story

        return order_sources_for_story(list(chosen), list(semantic_segments), log)
    log("Orden de montaje: selección automática por calidad técnica y variedad de encuadres.")
    return _order_for_visual_variety(list(chosen), target_aspect=int(width) / int(height))


def _semantic_segment_start(
    item: Mapping[str, Any],
    take: float,
    source_duration: float,
    log: Callable[[str], None],
) -> float:
    """Elige un inicio próximo al ancla semántica y favorece el fotograma más limpio."""
    anchor = max(0.0, min(source_duration, float(item["semantic_start_offset"])))
    max_start = max(0.0, source_duration - take)
    target_start = max(0.0, min(max_start, anchor - take * 0.45))
    candidate_starts = [target_start]
    for delta in (-0.35, 0.35, -0.70, 0.70):
        candidate = max(0.0, min(max_start, target_start + delta))
        overlaps_anchor = candidate <= anchor + _DURATION_EPSILON and candidate + take >= anchor - _DURATION_EPSILON
        is_new_candidate = all(abs(candidate - previous) > 0.05 for previous in candidate_starts)
        if overlaps_anchor and is_new_candidate:
            candidate_starts.append(candidate)

    sample_offset = min(max(0.05, take * 0.45), max(0.05, take - 0.05))
    scored_starts = [
        (
            float(_sample_frame_quality(
                item["path"],
                float(item.get("source_offset", 0.0)) + candidate + sample_offset,
            ) or 0.0),
            candidate,
        )
        for candidate in candidate_starts
    ]
    best_quality, best_start = max(
        scored_starts,
        key=lambda pair: (pair[0], -abs(pair[1] - target_start)),
    )
    log(
        f"Escena semántica seleccionada para {item['path'].name}: "
        f"tramo {int(item.get('semantic_assigned_segment', 0)) + 1}, "
        f"similitud {float(item.get('semantic_match_score', 0.0)):.3f}, "
        f"margen {float(item.get('semantic_match_margin', 0.0)):.3f}; "
        f"calidad visual auxiliar {best_quality:.2f}."
    )
    return float(item.get("source_offset", 0.0)) + best_start


def _build_plan_entry(
    item: Mapping[str, Any],
    requested_take: float,
    fps: int,
    semantic_mode: bool,
    log: Callable[[str], None],
) -> dict[str, Any]:
    """Convierte una fuente seleccionada en un tramo alineado a fotogramas."""
    source_duration = float(item["duration"])
    available_frames = max(1, int(math.floor(source_duration * fps + _DURATION_EPSILON)))
    requested_frames = max(1, int(math.ceil(requested_take * fps - _DURATION_EPSILON)))
    take = min(requested_frames, available_frames) / fps
    semantic_anchor = item.get("semantic_start_offset") if semantic_mode else None
    if semantic_anchor is not None:
        start = _semantic_segment_start(item, take, source_duration, log)
    else:
        start = _choose_segment_start(
            item["path"], source_duration, take, log,
            source_offset=float(item.get("source_offset", 0.0)),
        )
    return {
        "path": item["path"],
        "source_duration": float(item.get("source_duration", source_duration)),
        "start": start,
        "take": take,
        "score": item["score"],
        "profile": item["profile"],
        "trim_start": float(item.get("source_offset", 0.0)),
        "trim_end": float(item.get("trim_end", item.get("source_duration", source_duration))),
    }


def _build_plan_entries(
    ordered: Sequence[dict[str, Any]],
    raw_target: float,
    fps: int,
    semantic_mode: bool,
    log: Callable[[str], None],
) -> list[dict[str, Any]]:
    available = sum(float(item["duration"]) for item in ordered)
    takes = (
        _allocate_unique_takes(ordered, raw_target)
        if available >= raw_target - _DURATION_EPSILON
        else [float(item["duration"]) for item in ordered]
    )
    return [
        _build_plan_entry(item, requested_take, fps, semantic_mode, log)
        for item, requested_take in zip(ordered, takes)
    ]


def _log_plan_summary(
    plan: Sequence[Mapping[str, Any]],
    transition: float,
    actual_raw_total: float,
    semantic_mode: bool,
    log: Callable[[str], None],
) -> float:
    unique_sources = len({_path_key(item["path"]) for item in plan})
    repeated_takes = len(plan) - unique_sources
    if semantic_mode and repeated_takes > 0:
        log(
            f"Algoritmo de montaje: {len(plan)} tomas de {unique_sources} fuente(s); "
            f"{repeated_takes} fragmento(s) adicional(es) proceden de videos ya utilizados."
        )
    else:
        log(f"Algoritmo de montaje: {len(plan)} toma(s) de {unique_sources} fuente(s) distintas.")
    mode = "Orden semántico terminado" if semantic_mode else "Orden elegido por calidad técnica y variedad de encuadres"
    average_take = actual_raw_total / max(1, len(plan))
    log(f"{mode}; toma media: {average_take:.2f} s.")
    if transition > 0.0 and len(plan) > 1:
        log(f"Transiciones activas: fundido de {transition:.2f} s; el metraje se ajustó para cubrir la narración.")
        return transition
    log("Transiciones: no aplican a un solo fragmento o se usarán cortes directos para respetar el metraje único.")
    return 0.0



def _semantic_signatures_are_redundant(left: Sequence[float], right: Sequence[float]) -> bool:
    """Detecta candidatos casi idénticos usando su patrón CLIP en toda la narración."""
    if len(left) < 2 or len(left) != len(right):
        return False
    differences = [abs(float(a) - float(b)) for a, b in zip(left, right)]
    return max(differences, default=1.0) <= 0.006 and sum(differences) / len(differences) <= 0.0025


def _repair_entry_from_option(option: Mapping[str, Any], take: float, fps: int,
                              segment_index: int, rank_score: float) -> dict[str, Any] | None:
    """Serializa una alternativa semántica sin cambiar la duración de la toma."""
    source = option.get("source")
    if not isinstance(source, Mapping):
        return None
    try:
        source_offset = max(0.0, float(option.get("source_offset", 0.0)))
        relative_start = max(0.0, float(option.get("relative_start", 0.0)))
        source_duration = float(source.get("source_duration", source.get("duration", 0.0)))
        trim_end = min(
            source_duration,
            float(source.get("trim_end", source_duration)),
        )
        absolute_start = round((source_offset + relative_start) * fps) / fps
        frames = max(1, int(math.floor(float(take) * fps + _DURATION_EPSILON)))
        fixed_take = frames / fps
        semantic_score = float(option.get("semantic_score"))
        visual_quality = float(option.get("visual_quality", 0.5))
        rank = float(rank_score)
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(value) for value in (
        source_offset, relative_start, source_duration, trim_end, absolute_start,
        fixed_take, semantic_score, visual_quality, rank,
    )):
        return None
    if fixed_take < _MIN_TRIM_DURATION or absolute_start < source_offset - _DURATION_EPSILON:
        return None
    if absolute_start + fixed_take > trim_end + _DURATION_EPSILON:
        return None
    result = {
        "path": source["path"],
        "source_duration": source_duration,
        "start": absolute_start,
        "take": fixed_take,
        "score": float(source.get("score", 0.5)),
        "profile": source.get("profile", dict(_PROFILE_FALLBACK)),
        "trim_start": source_offset,
        "trim_end": trim_end,
        "semantic_assigned_segment": int(segment_index),
        "semantic_start_offset": float(option.get("anchor", absolute_start)),
        "semantic_match_score": semantic_score,
        "semantic_visual_quality": max(0.0, min(1.0, visual_quality)),
        "repair_rank_score": rank,
    }
    focus = option.get("semantic_focus")
    if isinstance(focus, (tuple, list)) and len(focus) == 2:
        try:
            x, y = float(focus[0]), float(focus[1])
            if math.isfinite(x) and math.isfinite(y) and 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0:
                result["semantic_focus"] = {"x": x, "y": y, "source": "clip_region_repair"}
        except (TypeError, ValueError, OverflowError):
            pass
    return result


def _attach_non_overlapping_repair_alternatives(plan: list[dict[str, Any]], fps: int) -> None:
    """Conserva hasta cuatro alternativas que no invadan tomas ya asignadas."""
    selected_intervals: list[tuple[int, str, float, float]] = []
    for index, item in enumerate(plan):
        try:
            path_key = _path_key(item["path"])
            start = float(item["start"])
            end = start + float(item["take"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        selected_intervals.append((index, path_key, start, end))

    for index, item in enumerate(plan):
        raw_options = item.pop("_repair_ranked_options", [])
        if not isinstance(raw_options, list) or not raw_options:
            continue
        alternatives: list[dict[str, Any]] = []
        seen: set[tuple[str, int]] = set()
        for record in raw_options:
            if not isinstance(record, tuple) or len(record) != 2:
                continue
            rank_score, option = record
            if not isinstance(option, Mapping):
                continue
            candidate = _repair_entry_from_option(
                option, float(item.get("take", 0.0)), fps,
                int(item.get("semantic_assigned_segment", index)), float(rank_score),
            )
            if candidate is None:
                continue
            try:
                candidate_key = _path_key(candidate["path"])
                start = float(candidate["start"])
                end = start + float(candidate["take"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            identity = (candidate_key, int(round(start * 1000)))
            if identity in seen:
                continue
            seen.add(identity)
            if candidate_key == _path_key(item["path"]) and abs(start - float(item["start"])) < 0.20:
                continue
            collision = False
            for other_index, other_key, other_start, other_end in selected_intervals:
                if other_index == index or other_key != candidate_key:
                    continue
                if start < other_end + 0.10 and end > other_start - 0.10:
                    collision = True
                    break
            if collision:
                continue
            alternatives.append(candidate)
            if len(alternatives) >= 4:
                break
        if alternatives:
            item["_repair_alternatives"] = alternatives


def _semantic_scene_plan(
    candidates: Sequence[dict[str, Any]],
    semantic_segments: Sequence[Mapping[str, Any]],
    target_duration: float,
    requested_transition: bool,
    fps: int,
    log: Callable[[str], None],
) -> tuple[list[dict[str, Any]], float, float, float] | None:
    """Elige tomas semánticas individuales; una fuente puede aportar varios tramos.

    Cada toma debe cubrir una ventana temporal distinta de su archivo de origen.
    Así se aprovechan videos largos sin volver a mostrar el mismo fragmento.
    Si no hay suficientes ventanas para cubrir la narración, devuelve None y el
    planificador clásico conserva el comportamiento seguro anterior.
    """
    if not candidates or not semantic_segments:
        return None

    minimum_similarity = minimum_clip_similarity()
    transition_reserve = (
        0.25 if requested_transition and target_duration > 0.6 and len(semantic_segments) > 1
        else 0.0
    )
    used_intervals: dict[str, list[tuple[float, float]]] = {}
    usage_counts: dict[str, int] = {}
    used_visual_signatures: dict[str, list[tuple[float, ...]]] = {}
    previous_source_key: str | None = None
    plan: list[dict[str, Any]] = []
    gap_seconds = 0.18

    for segment_index, segment in enumerate(semantic_segments):
        try:
            segment_start = max(0.0, float(segment.get("start", 0.0)))
            segment_end = max(segment_start, float(segment.get("end", segment_start)))
        except (TypeError, ValueError, OverflowError):
            return None
        base_take = max(_MIN_TRIM_DURATION, segment_end - segment_start)
        desired_take = base_take + (transition_reserve if segment_index < len(semantic_segments) - 1 else 0.0)

        options: list[dict[str, Any]] = []
        raw_semantic_scores: list[float] = []
        for source in candidates:
            source_length = max(0.0, float(source.get("duration", 0.0)))
            take = min(desired_take, source_length)
            if take < _MIN_TRIM_DURATION:
                continue
            source_key = _path_key(source["path"])
            source_offset = max(0.0, float(source.get("source_offset", 0.0)))
            for candidate in source.get("scene_candidates") or []:
                scores = candidate.get("scores") or []
                if segment_index >= len(scores):
                    continue
                try:
                    signature = tuple(float(value) for value in scores)
                except (TypeError, ValueError, OverflowError):
                    continue
                if any(not math.isfinite(value) for value in signature):
                    continue
                if any(
                    _semantic_signatures_are_redundant(signature, previous_signature)
                    for previous_signature in used_visual_signatures.get(source_key, [])
                ):
                    continue
                try:
                    semantic_score = float(scores[segment_index])
                    anchor = max(0.0, min(source_length, float(candidate.get("offset", 0.0))))
                    visual_quality = float(candidate.get("visual_quality", 0.5))
                    semantic_focus = None
                    candidate_focuses = candidate.get("focuses")
                    if isinstance(candidate_focuses, (list, tuple)) and segment_index < len(candidate_focuses):
                        raw_focus = candidate_focuses[segment_index]
                        if isinstance(raw_focus, (list, tuple)) and len(raw_focus) == 2:
                            focus_x, focus_y = float(raw_focus[0]), float(raw_focus[1])
                            if (math.isfinite(focus_x) and math.isfinite(focus_y)
                                    and 0.0 <= focus_x <= 1.0 and 0.0 <= focus_y <= 1.0):
                                semantic_focus = (focus_x, focus_y)
                except (TypeError, ValueError, OverflowError):
                    continue
                if (
                    not math.isfinite(semantic_score)
                    or not math.isfinite(anchor)
                    or not math.isfinite(visual_quality)
                ):
                    continue
                visual_quality = max(0.0, min(1.0, visual_quality))

                max_start = max(0.0, source_length - take)
                relative_start = max(0.0, min(max_start, anchor - take * 0.45))
                # Alinea el inicio a fotogramas para evitar offsets subframe.
                relative_start = math.floor(relative_start * fps + _DURATION_EPSILON) / fps
                relative_start = max(0.0, min(max_start, relative_start))
                relative_end = min(source_length, relative_start + take)

                existing = used_intervals.get(source_key, [])
                overlaps = bool(existing and relative_start < existing[-1][0] - _DURATION_EPSILON)
                for old_index, (old_start, old_end) in enumerate(existing):
                    if overlaps:
                        break
                    if source_key == previous_source_key and old_index == len(existing) - 1:
                        # Una unión inmediata del mismo video puede compartir hasta
                        # la duración reservada del fundido, pero nunca una escena entera.
                        allowed_overlap = transition_reserve
                        actual_overlap = max(0.0, old_end - relative_start)
                        if relative_start < old_start - _DURATION_EPSILON:
                            overlaps = True
                            break
                        if actual_overlap > allowed_overlap + 0.04:
                            overlaps = True
                            break
                    elif (
                        relative_start < old_end + gap_seconds
                        and relative_end > old_start - gap_seconds
                    ):
                        overlaps = True
                        break
                if overlaps:
                    continue
                options.append({
                    "source": source,
                    "source_key": source_key,
                    "source_offset": source_offset,
                    "anchor": anchor,
                    "relative_start": relative_start,
                    "relative_end": relative_end,
                    "take": min(take, relative_end - relative_start),
                    "semantic_score": semantic_score,
                    "visual_quality": visual_quality,
                    "semantic_focus": semantic_focus,
                    "semantic_text": str(segment.get("text", "") or ""),
                    "visual_signature": signature,
                })
                raw_semantic_scores.append(semantic_score)

        if not options:
            log(
                f"AutoDirector: no hay otra toma distinta y suficientemente larga "
                f"para la escena {segment_index + 1}; se usará el plan de respaldo."
            )
            return None

        best_available_similarity = max(raw_semantic_scores)
        sufficient_options = [
            option for option in options
            if option["semantic_score"] >= minimum_similarity
        ]
        match_sufficient = bool(sufficient_options)
        ranking_options = sufficient_options if match_sufficient else options

        score_center = statistics.median(
            option["semantic_score"] for option in ranking_options
        )
        semantic_spread = (
            max(option["semantic_score"] for option in ranking_options)
            - min(option["semantic_score"] for option in ranking_options)
        )
        ranked_options: list[tuple[float, dict[str, Any]]] = []
        for option in ranking_options:
            reuse_count = usage_counts.get(option["source_key"], 0)
            selection = score_scene_candidate(
                semantic_score=option["semantic_score"],
                semantic_center=score_center,
                semantic_spread=semantic_spread,
                visual_quality=option["visual_quality"],
                technical_quality=option["source"].get("score", 0.5),
                reuse_count=reuse_count,
                adjacent_source=option["source_key"] == previous_source_key,
                opening_hook=float(segment.get("start", 0.0)) < 3.0,
                story_role=str(segment.get("story_role", "unknown")),
            )
            option["selection_breakdown"] = selection
            ranked_options.append((float(selection["score"]), option))

        if match_sufficient:
            ranked_options.sort(
                key=lambda entry: (entry[0], entry[1]["semantic_score"]),
                reverse=True,
            )
        else:
            # Una coincidencia inexistente no debe maquillarse con calidad técnica:
            # el mejor candidato se conserva como borrador, no como match válido.
            ranked_options.sort(
                key=lambda entry: (
                    entry[1]["semantic_score"],
                    entry[0],
                    entry[1]["visual_quality"],
                ),
                reverse=True,
            )
        best_score, selected = ranked_options[0]
        second_score = ranked_options[1][0] if len(ranked_options) > 1 else None
        if not match_sufficient:
            log(
                f"AutoDirector: ninguna toma supera el umbral semántico "
                f"{minimum_similarity:.3f} para la escena {segment_index + 1}; "
                f"se conserva la mejor opción ({best_available_similarity:.3f}) "
                "como borrador y se requiere revisión."
            )
        source = selected["source"]
        take_frames = max(1, int(math.floor(selected["take"] * fps + _DURATION_EPSILON)))
        take = take_frames / fps
        relative_start = max(0.0, selected["relative_start"])
        absolute_start = selected["source_offset"] + relative_start
        # La toma queda dentro de los límites del recorte definido por el usuario.
        absolute_start = max(
            selected["source_offset"], round(absolute_start * fps) / fps,
        )
        trim_end = min(
            float(source.get("source_duration", source["duration"])),
            float(source.get("trim_end", source.get("source_duration", source["duration"]))),
        )
        available_end = max(absolute_start, trim_end)
        take_frames = max(0, int(math.floor(
            min(take, available_end - absolute_start) * fps + _DURATION_EPSILON
        )))
        take = take_frames / fps
        if take < _MIN_TRIM_DURATION:
            return None

        entry = {
            "path": source["path"],
            "source_duration": float(source.get("source_duration", source["duration"])),
            "start": round(absolute_start * fps) / fps,
            "take": take,
            "score": float(source.get("score", 0.5)),
            "profile": source.get("profile", dict(_PROFILE_FALLBACK)),
            "trim_start": selected["source_offset"],
            "trim_end": trim_end,
            "semantic_assigned_segment": segment_index,
            "semantic_start_offset": selected["anchor"],
            "semantic_match_score": selected["semantic_score"],
            "semantic_visual_quality": selected["visual_quality"],
            "semantic_match_margin": best_score - second_score if second_score is not None else 1.0,
            "semantic_match_status": "matched" if match_sufficient else "no_sufficient_candidate",
            "semantic_match_threshold": minimum_similarity,
            "semantic_best_available_score": best_available_similarity,
            "semantic_match_sufficient": match_sufficient,
            "semantic_review_recommended": not match_sufficient,
            "semantic_selection_score": best_score,
            "semantic_selection_mode": selected.get("selection_breakdown", {}).get("mode", "semantic_priority"),
            "semantic_selection_components": dict(selected.get("selection_breakdown", {}).get("components", {})),
            "semantic_source_reuse_count": usage_counts.get(selected["source_key"], 0),
            "semantic_text": str(selected.get("semantic_text", "") or ""),
            "story_role": str(segment.get("story_role", "unknown")),
            "story_role_confidence": float(segment.get("story_role_confidence", 0.0)),
            "story_role_evidence": str(segment.get("story_role_evidence", "insufficient_evidence")),
            "story_position_hint": str(segment.get("story_position_hint", "unknown")),
            # Las alternativas permanecen solo en memoria; nunca se escriben
            # rutas absolutas en el informe de calidad.
            "_repair_ranked_options": ranked_options[1:13] if match_sufficient else [],
        }
        if selected.get("semantic_focus") is not None:
            entry["semantic_focus"] = {
                "x": selected["semantic_focus"][0],
                "y": selected["semantic_focus"][1],
                "source": "clip_region",
            }
        plan.append(entry)
        used_intervals.setdefault(selected["source_key"], []).append((
            selected["relative_start"], selected["relative_start"] + take,
        ))
        used_visual_signatures.setdefault(selected["source_key"], []).append(
            selected["visual_signature"]
        )
        usage_counts[selected["source_key"]] = usage_counts.get(selected["source_key"], 0) + 1
        previous_source_key = selected["source_key"]

        reused_count = int(entry["semantic_source_reuse_count"])
        reused = f" · fragmento {reused_count + 1} de esta fuente" if reused_count else ""
        log(
            f"AutoDirector escena {segment_index + 1}/{len(semantic_segments)}: "
            f"{Path(str(source['path'])).name} · {absolute_start:.2f}–{absolute_start + take:.2f} s "
            f"· coincidencia {selected['semantic_score']:.3f} · calidad visual "
            f"{selected['visual_quality']:.2f} · criterio "
            f"{selected.get('selection_breakdown', {}).get('mode', 'semantic_priority')}{reused}."
        )

    _attach_non_overlapping_repair_alternatives(plan, fps)
    repair_candidate_count = sum(len(item.get("_repair_alternatives", [])) for item in plan)
    if repair_candidate_count:
        log(
            f"AutoRepair Director: {repair_candidate_count} alternativa(s) semántica(s) "
            "quedaron preparadas para sustituir tomas débiles si la revisión las confirma."
        )

    raw_total = sum(float(item["take"]) for item in plan)
    projected = raw_total - transition_reserve * max(0, len(plan) - 1)
    shortfall = max(0.0, target_duration - projected)
    if shortfall > 0.08:
        log(
            f"AutoDirector: las tomas semánticas cubrirían {projected:.2f} de "
            f"{target_duration:.2f} s; se usará el plan de respaldo para evitar un final incompleto."
        )
        return None

    reused_sources = sum(1 for count in usage_counts.values() if count > 1)
    reused_takes = sum(max(0, count - 1) for count in usage_counts.values())
    log(
        f"AutoDirector: secuencia narrativa de {len(plan)} tomas; "
        f"{reused_sources} fuente(s) aportan varios fragmentos ({reused_takes} reutilizaciones), "
        "evitando repetir el mismo momento (solo se admite el solapamiento mínimo de transición)."
    )
    return plan, transition_reserve, raw_total, shortfall

def plan_unique_montage(
    valid_clips,
    target_duration,
    requested_transition,
    framing,
    log,
    width=WIDTH,
    height=HEIGHT,
    fps=FPS,
    manual_order=False,
    trim_ranges=None,
    semantic_words=None,
    semantic_prompt="",
    semantic_model_path="",
    cancel_event=None,
    shot_duration=4.0,
    semantic_fallback=False,
):
    """Crea un plan de montaje; AutoDirector puede elegir varias tomas no repetidas por fuente."""
    target_duration = float(target_duration)
    fps = int(fps)
    if target_duration <= 0.0:
        raise ValueError("La duración objetivo del montaje debe ser mayor que cero.")
    if fps <= 0 or int(width) <= 0 or int(height) <= 0:
        raise ValueError("La resolución y los FPS del montaje deben ser valores positivos.")

    unique_sources = _deduplicate_sources(valid_clips, log)
    if not unique_sources:
        raise RuntimeError("No quedan videos únicos y utilizables para el montaje.")

    profiles = _probe_source_profiles(unique_sources, log)
    candidates = _build_source_candidates(
        unique_sources, profiles, framing, int(width), int(height), trim_ranges
    )
    ranked, semantic_segments, semantic_mode = _rank_source_candidates(
        candidates, target_duration, float(shot_duration), semantic_words,
        semantic_prompt, semantic_model_path, log, cancel_event,
        semantic_fallback=bool(semantic_fallback),
    )
    if semantic_mode and semantic_segments and not manual_order:
        semantic_plan = _semantic_scene_plan(
            candidates, semantic_segments, target_duration,
            bool(requested_transition), fps, log,
        )
        if semantic_plan is not None:
            plan, transition, actual_raw_total, footage_shortfall = semantic_plan
            transition = _log_plan_summary(
                plan, transition, actual_raw_total, semantic_mode, log,
            )
            return plan, transition, actual_raw_total, footage_shortfall

    chosen, transition, raw_target = _select_sources_for_duration(
        ranked, target_duration, bool(requested_transition), shot_duration, log
    )
    _log_omitted_sources(ranked, chosen, log)
    ordered = _order_selected_sources(
        candidates, chosen, semantic_segments, semantic_mode,
        bool(manual_order), int(width), int(height), log,
    )
    plan = _build_plan_entries(ordered, raw_target, fps, semantic_mode, log)
    actual_raw_total = sum(float(item["take"]) for item in plan)
    projected = actual_raw_total - transition * max(0, len(plan) - 1)
    footage_shortfall = max(0.0, target_duration - projected)
    transition = _log_plan_summary(
        plan, transition, actual_raw_total, semantic_mode, log,
    )
    return plan, transition, actual_raw_total, footage_shortfall


__all__ = ["plan_unique_montage"]
