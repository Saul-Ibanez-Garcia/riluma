#!/usr/bin/env python3
"""Asignación global de fuentes a escenas narrativas sin reutilización."""
from __future__ import annotations

from pathlib import Path

def _advance_assignment_search(column0, cost, u, v, matching, previous, min_values, used):
    row0 = matching[column0]
    delta = float("inf")
    next_column = 0
    for column in range(1, len(matching)):
        if used[column]:
            continue
        current = cost[row0 - 1][column - 1] - u[row0] - v[column]
        if current < min_values[column]:
            min_values[column] = current
            previous[column] = column0
        if min_values[column] < delta:
            delta, next_column = min_values[column], column
    for column in range(len(matching)):
        if used[column]:
            u[matching[column]] += delta
            v[column] -= delta
        else:
            min_values[column] -= delta
    return next_column


def _apply_assignment_path(column, matching, previous):
    while True:
        previous_column = previous[column]
        matching[column] = matching[previous_column]
        column = previous_column
        if column == 0:
            return


def _augment_assignment_row(row, cost, u, v, matching, previous):
    matching[0] = row
    column = 0
    minimums = [float("inf")] * len(matching)
    used = [False] * len(matching)
    while True:
        used[column] = True
        column = _advance_assignment_search(
            column, cost, u, v, matching, previous, minimums, used,
        )
        if matching[column] == 0:
            break
    _apply_assignment_path(column, matching, previous)


def _maximum_weight_assignment(weights: list[list[float]]) -> list[int]:
    """Asignación húngara O(n³): devuelve la columna elegida para cada fila."""
    size = len(weights)
    if size == 0:
        return []
    if any(len(row) != size for row in weights):
        raise ValueError("La matriz de asignación debe ser cuadrada.")
    maximum = max(float(value) for row in weights for value in row)
    costs = [[maximum - float(value) for value in row] for row in weights]
    row_potentials, column_potentials = [0.0] * (size + 1), [0.0] * (size + 1)
    matching, previous = [0] * (size + 1), [0] * (size + 1)
    for row in range(1, size + 1):
        _augment_assignment_row(row, costs, row_potentials, column_potentials, matching, previous)
    assignment = [0] * size
    for column in range(1, size + 1):
        assignment[matching[column] - 1] = column - 1
    return assignment

def _target_segments_for_sources(source_count, segment_count):
    return [
        min(segment_count - 1, int(((slot + 0.5) / source_count) * segment_count))
        for slot in range(source_count)
    ]


def _source_segment_score(item, segment_index):
    candidates = item.get("scene_candidates") or []
    segment_scores = item.get("semantic_scores") or []
    candidate_scores = [
        float(candidate["scores"][segment_index])
        for candidate in candidates
        if len(candidate.get("scores", [])) > segment_index
    ]
    if candidate_scores:
        semantic_score = max(candidate_scores)
    else:
        semantic_score = float(segment_scores[segment_index]) if len(segment_scores) > segment_index else 0.0
    quality = max(0.0, min(1.0, float(item.get("selection_score", item.get("score", 0.0)))))
    return semantic_score + 0.08 * quality


def _build_story_weights(items, target_segments):
    return [[_source_segment_score(item, segment) for segment in target_segments] for item in items]


def _apply_story_assignment(item, segment_index, all_items):
    candidates = item.get("scene_candidates") or []
    if not candidates:
        return item
    candidate = max(candidates, key=lambda entry: (
        float(entry.get("scores", [])[segment_index])
        if len(entry.get("scores", [])) > segment_index else -1.0,
        -abs(float(entry.get("offset", 0.0)) - float(item.get("duration", 0.0)) / 2.0),
    ))
    item["semantic_start_offset"] = float(candidate.get("offset", 0.0))
    item["semantic_assigned_segment"] = segment_index
    item["semantic_match_score"] = (
        float(candidate.get("scores", [])[segment_index])
        if len(candidate.get("scores", [])) > segment_index else 0.0
    )
    alternatives = [
        float(source.get("semantic_scores", [])[segment_index])
        for source in all_items
        if source is not item and len(source.get("semantic_scores", [])) > segment_index
    ]
    best_alternative = max(alternatives) if alternatives else None
    item["semantic_match_margin"] = (
        item["semantic_match_score"] - best_alternative if best_alternative is not None else 1.0
    )
    return item


def order_sources_for_story(items: list[dict[str, Any]], segments: list[dict[str, Any]], log) -> list[dict[str, Any]]:
    """Asigna cada fuente a una posición narrativa única usando puntuación global óptima."""
    remaining = list(items)
    if not remaining or not segments:
        return remaining
    target_segments = _target_segments_for_sources(len(remaining), len(segments))
    assignment = _maximum_weight_assignment(_build_story_weights(remaining, target_segments))
    ordered_pairs = sorted(
        ((slot, item, target_segments[slot]) for item, slot in zip(remaining, assignment)),
        key=lambda entry: entry[0],
    )
    ordered = [
        _apply_story_assignment(item, segment_index, remaining)
        for _slot, item, segment_index in ordered_pairs
    ]
    if len({str(item["path"]) for item in ordered}) != len(ordered):
        raise RuntimeError("El planificador semántico intentó reutilizar una fuente; se detuvo por seguridad.")
    _log_story_assignment(ordered, log)
    return ordered


def _log_story_assignment(ordered, log):
    log("Orden semántico por escenas: asignación global de fuentes únicas a los tramos de la narración; cada clip usa un fragmento pertinente y no se repite.")
    ambiguous = [item for item in ordered if float(item.get("semantic_match_margin", 0.0)) < 0.015]
    if ambiguous:
        names = ", ".join(Path(item["path"]).name for item in ambiguous[:5])
        log(f"Aviso de revisión semántica: {len(ambiguous)} selección(es) tienen poca separación frente a otra fuente ({names}). Revisa la vista previa antes de publicar.")

__all__ = ["order_sources_for_story", "_maximum_weight_assignment"]
