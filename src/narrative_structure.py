#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Análisis heurístico y explicable de la progresión narrativa de un montaje.

No es un modelo de comprensión del lenguaje. Detecta señales retóricas comunes
y las combina con la posición temporal para producir un diagnóstico editable.
Cuando no hay evidencia textual suficiente, informa 'unknown'.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any, Mapping, Sequence

ROLE_CUES = {
    "hook": (
        r"\b(sabias que|te has preguntado|alguna vez|imagina|imaginate|"
        r"el problema|el error|lo que nadie|por que|que pasaria si|"
        r"atencion|espera|did you know|have you ever|what if)\b",
        r"[?¡!]",
    ),
    "context": (
        r"\b(para entender|el contexto|resulta que|se trata de|consiste en|"
        r"la razon|esto ocurre|esto sucede|primero|en principio|"
        r"background|the reason|to understand|it turns out)\b",
    ),
    "development": (
        r"\b(despues|luego|ademas|mientras|por ejemplo|otro factor|"
        r"el siguiente paso|a continuacion|sin embargo|pero|entonces|"
        r"desarrollo|second|next|for example|however|meanwhile)\b",
    ),
    "payoff": (
        r"\b(por eso|por lo tanto|asi que|la respuesta|la solucion|"
        r"en realidad|finalmente|lo importante|esto significa|"
        r"la clave|el resultado|conclusion|therefore|the answer|"
        r"the result|the solution|this means)\b",
    ),
    "closing": (
        r"\b(en resumen|para terminar|en conclusion|recuerda|"
        r"hasta aqui|eso es todo|gracias por|fin|in short|to sum up|"
        r"to conclude|remember|that's all)\b",
    ),
    "call_to_action": (
        r"\b(sigueme|siguenos|suscribete|comenta|comparte|guardalo|"
        r"dale like|cuentame|escribeme|link en bio|pruebalo|"
        r"follow|subscribe|comment|share|save this|try it)\b",
    ),
}

ROLE_ORDER = {
    "hook": 0,
    "context": 1,
    "development": 2,
    "payoff": 3,
    "closing": 4,
    "call_to_action": 5,
}
CORE_ROLES = ("hook", "context", "development", "payoff", "closing")


def _normalize_text(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(character for character in text if not unicodedata.combining(character))
    return re.sub(r"\s+", " ", text).strip()


def _segment_text(segment: Mapping[str, Any]) -> str:
    text = str(segment.get("text", "") or "")
    marker = "Narración del video:"
    if marker in text:
        text = text.split(marker, 1)[1]
    return text.strip()


def _role_evidence(text: str) -> dict[str, int]:
    evidence = {}
    for role, patterns in ROLE_CUES.items():
        evidence[role] = sum(
            len(re.findall(pattern, text, flags=re.IGNORECASE))
            for pattern in patterns
        )
    return evidence


def _positional_role(index: int, total: int) -> str:
    if total == 1:
        return "single_beat"
    if index == 0:
        return "opening"
    if index == total - 1:
        return "final_beat"
    return "middle_beat"


def classify_narrative_segment(
    text: str,
    index: int,
    total: int,
) -> dict[str, Any]:
    """Clasifica una escena sin ocultar si la decisión procede solo de posición."""
    normalized = _normalize_text(text)
    evidence = _role_evidence(normalized)
    priority = {
        "call_to_action": 6,
        "closing": 5,
        "payoff": 4,
        "development": 3,
        "context": 2,
        "hook": 1,
    }
    cue_role, cue_count = max(
        evidence.items(),
        key=lambda item: (item[1], priority[item[0]]),
    )
    has_cue = cue_count > 0
    question_hook = "?" in normalized and not any(
        evidence[role] > 0 for role in ("call_to_action", "closing", "payoff")
    )

    if has_cue:
        role = cue_role
        confidence = min(0.95, 0.58 + 0.12 * (cue_count - 1))
        evidence_kind = "linguistic_cue"
    elif question_hook:
        role, confidence, evidence_kind = "hook", 0.42, "question_cue"
    elif total > 1 and index == 0:
        role, confidence, evidence_kind = "hook", 0.30, "position_only"
    elif total > 2 and index == total - 1:
        role, confidence, evidence_kind = "closing", 0.25, "position_only"
    elif total > 2 and 0 < index < total - 1:
        role, confidence, evidence_kind = "development", 0.20, "position_only"
    else:
        role, confidence, evidence_kind = "unknown", 0.0, "insufficient_evidence"

    return {
        "role": role,
        "role_confidence": round(confidence, 3),
        "role_evidence": evidence_kind,
        "position_hint": _positional_role(index, total),
        "cue_counts": evidence,
    }


def _ordering_warnings(classifications: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    warnings = []
    observed = [
        (index, item["role"])
        for index, item in enumerate(classifications)
        if item["role"] in ROLE_ORDER and item["role_confidence"] >= 0.55
    ]
    for previous, current in zip(observed, observed[1:]):
        previous_index, previous_role = previous
        current_index, current_role = current
        if ROLE_ORDER[current_role] < ROLE_ORDER[previous_role]:
            warnings.append({
                "code": "narrative_role_order",
                "scene": current_index + 1,
                "previous_scene": previous_index + 1,
                "detail": f"{current_role} aparece después de {previous_role}.",
            })
    strong_hooks = [index for index, item in enumerate(classifications)
                    if item["role"] == "hook" and item["role_confidence"] >= 0.55]
    if strong_hooks and strong_hooks[0] > 0:
        warnings.append({
            "code": "late_hook",
            "scene": strong_hooks[0] + 1,
            "previous_scene": 1,
            "detail": "La primera señal textual de gancho aparece después de la primera escena.",
        })
    strong_actions = [index for index, item in enumerate(classifications)
                      if item["role"] == "call_to_action" and item["role_confidence"] >= 0.55]
    if strong_actions and strong_actions[0] < len(classifications) - 1:
        warnings.append({
            "code": "early_call_to_action",
            "scene": strong_actions[0] + 1,
            "previous_scene": len(classifications),
            "detail": "La llamada a la acción aparece antes de la última escena.",
        })
    return warnings


def analyze_narrative_arc(
    segments: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Anota la progresión y devuelve cobertura y anomalías con evidencia."""
    items = [item for item in (segments or []) if isinstance(item, Mapping)]
    total = len(items)
    classifications = []
    for index, segment in enumerate(items):
        result = classify_narrative_segment(_segment_text(segment), index, total)
        classifications.append(result)
        if isinstance(segment, dict):
            segment["story_role"] = result["role"]
            segment["story_role_confidence"] = result["role_confidence"]
            segment["story_role_evidence"] = result["role_evidence"]
            segment["story_position_hint"] = result["position_hint"]

    counts = Counter(item["role"] for item in classifications)
    cues = sum(item["role_evidence"] == "linguistic_cue" for item in classifications)
    coverage = len([item for item in classifications if item["role"] != "unknown"])
    warnings = _ordering_warnings(classifications)
    evidence_roles = {
        item["role"] for item in classifications
        if item["role_evidence"] == "linguistic_cue"
        and item["role_confidence"] >= 0.55
    }
    missing_roles = [
        role for role in CORE_ROLES
        if role not in evidence_roles and total >= 4
    ]
    confidence_values = [
        item["role_confidence"] for item in classifications
        if item["role_evidence"] == "linguistic_cue"
    ]
    return {
        "status": "measured" if cues else "position_only" if total else "not_available",
        "scene_count": total,
        "linguistic_cue_scene_count": cues,
        "classified_scene_count": coverage,
        "coverage_ratio": round(coverage / total, 3) if total else 0.0,
        "mean_linguistic_confidence": (
            round(sum(confidence_values) / len(confidence_values), 3)
            if confidence_values else None
        ),
        "role_counts": dict(counts),
        "missing_core_roles": missing_roles,
        "ordering_warning_count": len(warnings),
        "ordering_warnings": warnings,
        "interpretation": (
            "Perfil retórico heurístico basado en señales textuales y posición; "
            "no representa una comprensión semántica profunda ni impone una estructura universal."
        ),
    }


def summarize_narrative_assignments(
    scenes: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Resume roles ya asignados al montaje sin almacenar texto ni rutas."""
    items = [
        item for item in (scenes or [])
        if isinstance(item, Mapping)
        and ("story_role" in item or "story_position_hint" in item)
    ]
    role_counts = Counter(
        str(item.get("story_role", "unknown"))
        for item in items
    )
    measured = [
        item for item in items
        if item.get("story_role_evidence") == "linguistic_cue"
        and float(item.get("story_role_confidence", 0.0) or 0.0) >= 0.55
    ]
    warnings = _ordering_warnings([
        {
            "role": str(item.get("story_role", "unknown")),
            "role_confidence": float(item.get("story_role_confidence", 0.0) or 0.0),
        }
        for item in items
    ])
    count = len(items)
    return {
        "status": "measured" if measured else "position_only" if count else "not_available",
        "scene_count": count,
        "linguistic_cue_scene_count": len(measured),
        "role_counts": dict(role_counts),
        "ordering_warning_count": len(warnings),
        "ordering_warnings": warnings,
        "interpretation": (
            "La secuencia de roles es una señal heurística; un arco no lineal puede ser intencional."
        ),
    }


__all__ = [
    "classify_narrative_segment",
    "analyze_narrative_arc",
    "summarize_narrative_assignments",
]
