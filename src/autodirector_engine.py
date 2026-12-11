#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Puntuación explicable de candidatos para AutoDirector.

Cuando CLIP distingue con claridad los candidatos, la relevancia narrativa
mantiene el mayor peso. Cuando las coincidencias son muy próximas, la calidad
visual y técnica ayudan a desempatar sin desplazar arbitrariamente la historia.
"""
from __future__ import annotations

import math
from typing import Any, Mapping

SEMANTIC_SPREAD_AMBIGUOUS = 0.025
DEFAULT_WEIGHTS = {"semantic": 0.74, "visual": 0.16, "technical": 0.10}
AMBIGUOUS_WEIGHTS = {"semantic": 0.62, "visual": 0.26, "technical": 0.12}
OPENING_AMBIGUOUS_WEIGHTS = {"semantic": 0.60, "visual": 0.30, "technical": 0.10}
MAX_REUSE_PENALTY = 0.16
REUSE_PENALTY_STEP = 0.055
ADJACENT_SOURCE_PENALTY = 0.11


def _finite(value: Any, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return number if math.isfinite(number) else fallback


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def score_scene_candidate(
    *,
    semantic_score: Any,
    semantic_center: Any,
    semantic_spread: Any,
    visual_quality: Any,
    technical_quality: Any,
    reuse_count: int = 0,
    adjacent_source: bool = False,
    opening_hook: bool = False,
    story_role: str = "unknown",
) -> dict[str, Any]:
    """Devuelve la puntuación y su desglose; no modifica el candidato original."""
    raw_semantic = _finite(semantic_score, 0.0)
    center = _finite(semantic_center, 0.0)
    spread = max(0.0, _finite(semantic_spread, 0.0))
    semantic = _clamp(0.5 + (raw_semantic - center) / 0.10)
    visual = _clamp(_finite(visual_quality, 0.5))
    technical = _clamp(_finite(technical_quality, 0.5))
    ambiguous = spread < SEMANTIC_SPREAD_AMBIGUOUS
    story_role_weights = {
        "hook": OPENING_AMBIGUOUS_WEIGHTS,
        "context": {"semantic": 0.70, "visual": 0.18, "technical": 0.12},
        "development": {"semantic": 0.64, "visual": 0.24, "technical": 0.12},
        "payoff": {"semantic": 0.68, "visual": 0.20, "technical": 0.12},
        "closing": {"semantic": 0.64, "visual": 0.24, "technical": 0.12},
        "call_to_action": {"semantic": 0.64, "visual": 0.26, "technical": 0.10},
    }
    if ambiguous and story_role in story_role_weights:
        weights = story_role_weights[story_role]
    elif ambiguous and opening_hook:
        weights = OPENING_AMBIGUOUS_WEIGHTS
    else:
        weights = AMBIGUOUS_WEIGHTS if ambiguous else DEFAULT_WEIGHTS
    base_score = sum(weights[name] * value for name, value in (
        ("semantic", semantic), ("visual", visual), ("technical", technical),
    ))
    safe_reuse_count = max(0, int(reuse_count))
    reuse_penalty = min(MAX_REUSE_PENALTY, safe_reuse_count * REUSE_PENALTY_STEP)
    adjacent_penalty = ADJACENT_SOURCE_PENALTY if adjacent_source else 0.0
    final_score = max(0.0, base_score - reuse_penalty - adjacent_penalty)
    return {
        "score": round(final_score, 6),
        "mode": (
            f"{story_role}_role_tiebreak"
            if ambiguous and story_role in {"hook", "context", "development", "payoff", "closing", "call_to_action"}
            else "opening_visual_hook_tiebreak" if ambiguous and opening_hook
            else "visual_quality_tiebreak" if ambiguous
            else "semantic_priority"
        ),
        "story_role": story_role,
        "components": {
            "semantic": round(semantic, 6),
            "visual": round(visual, 6),
            "technical": round(technical, 6),
        },
        "weights": dict(weights),
        "penalties": {
            "source_reuse": round(reuse_penalty, 6),
            "adjacent_source": round(adjacent_penalty, 6),
        },
    }


__all__ = [
    "SEMANTIC_SPREAD_AMBIGUOUS", "DEFAULT_WEIGHTS", "AMBIGUOUS_WEIGHTS",
    "OPENING_AMBIGUOUS_WEIGHTS",
    "score_scene_candidate",
]
