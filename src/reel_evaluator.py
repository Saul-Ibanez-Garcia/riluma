#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evaluación editorial heurística del Reel terminado.

Mide señales reproducibles (actividad visual, cambios de plano aproximados,
repetición perceptual y tiempos de subtítulos) y reutiliza el resumen semántico
producido durante el montaje. No pretende decidir si una historia es buena ni
elimina escenas: las métricas de atención y ritmo son indicadores orientativos.
No requiere modelos adicionales; FFmpeg y los metadatos de montaje existentes
son suficientes. El informe nunca incluye transcripciones ni rutas privadas.
"""
from __future__ import annotations

import math
import re
import statistics
import subprocess
from pathlib import Path
from typing import Any

FRAME_WIDTH = 64
FRAME_HEIGHT = 112
FRAME_BYTES = FRAME_WIDTH * FRAME_HEIGHT
MAX_SAMPLES = 240
MIN_SAMPLE_FPS = 0.25
MAX_SAMPLE_FPS = 2.0


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def _frame_hash(frame: bytes) -> int:
    """Hash perceptual de 64 bits a partir de medias de una cuadrícula 8x8."""
    cells = []
    cell_width = FRAME_WIDTH // 8
    cell_height = FRAME_HEIGHT // 8
    for row in range(8):
        for column in range(8):
            total = 0
            count = 0
            for y in range(row * cell_height, (row + 1) * cell_height):
                offset = y * FRAME_WIDTH + column * cell_width
                values = frame[offset:offset + cell_width]
                total += sum(values)
                count += len(values)
            cells.append(total / max(1, count))
    mean_value = sum(cells) / len(cells)
    result = 0
    for index, value in enumerate(cells):
        if value >= mean_value:
            result |= 1 << index
    return result


def _hamming_distance(first: int, second: int) -> int:
    return (int(first) ^ int(second)).bit_count()


def _frame_metrics(frame: bytes) -> dict[str, float | int]:
    values = list(frame)
    if not values:
        return {
            "brightness": 0.0, "contrast": 0.0, "detail": 0.0,
            "dark_ratio": 1.0, "laplacian_variance": 0.0, "hash": 0,
        }
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    contrast = math.sqrt(max(0.0, variance))
    dark_ratio = sum(value < 16 for value in values) / len(values)
    horizontal = 0
    vertical = 0
    samples = 0
    laplacian_sum = 0.0
    laplacian_square_sum = 0.0
    laplacian_count = 0
    for y in range(FRAME_HEIGHT):
        row_offset = y * FRAME_WIDTH
        for x in range(FRAME_WIDTH):
            current = values[row_offset + x]
            if x + 1 < FRAME_WIDTH:
                horizontal += abs(current - values[row_offset + x + 1])
                samples += 1
            if y + 1 < FRAME_HEIGHT:
                vertical += abs(current - values[row_offset + FRAME_WIDTH + x])
                samples += 1
            if 0 < x < FRAME_WIDTH - 1 and 0 < y < FRAME_HEIGHT - 1:
                laplacian = (
                    4 * current
                    - values[row_offset + x - 1]
                    - values[row_offset + x + 1]
                    - values[row_offset - FRAME_WIDTH + x]
                    - values[row_offset + FRAME_WIDTH + x]
                )
                laplacian_sum += laplacian
                laplacian_square_sum += laplacian * laplacian
                laplacian_count += 1
    detail = (horizontal + vertical) / max(1, samples)
    laplacian_mean = laplacian_sum / max(1, laplacian_count)
    laplacian_variance = max(
        0.0,
        laplacian_square_sum / max(1, laplacian_count) - laplacian_mean ** 2,
    )
    return {
        "brightness": mean,
        "contrast": contrast,
        "detail": detail,
        "dark_ratio": dark_ratio,
        "laplacian_variance": laplacian_variance,
        "hash": _frame_hash(frame),
    }


def _extract_frame_samples(path: Path, ffmpeg: str, duration: float) -> tuple[list[dict[str, Any]], float]:
    """Extrae hasta 240 fotogramas grises pequeños para mantener memoria acotada."""
    duration_value = max(0.0, float(duration))
    sample_fps = _clamp(MAX_SAMPLES / max(duration_value, 0.01), MIN_SAMPLE_FPS, MAX_SAMPLE_FPS)
    expected = max(1, min(MAX_SAMPLES, int(math.ceil(duration_value * sample_fps))))
    vf = (
        f"fps={sample_fps:.6f},scale={FRAME_WIDTH}:{FRAME_HEIGHT}:flags=area,format=gray"
    )
    timeout = max(30, min(240, int(duration_value * 1.5 + 25)))
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(path),
        "-map", "0:v:0", "-an", "-vf", vf, "-frames:v", str(expected),
        "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1",
    ]
    result = subprocess.run(
        command, capture_output=True, timeout=timeout, check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or b"").decode("utf-8", "replace")[-500:]
        raise RuntimeError("No se pudieron extraer muestras visuales: " + detail)
    frame_count = len(result.stdout) // FRAME_BYTES
    if frame_count < 1:
        raise RuntimeError("FFmpeg no devolvió fotogramas para la evaluación editorial.")
    frames = []
    for index in range(frame_count):
        raw = result.stdout[index * FRAME_BYTES:(index + 1) * FRAME_BYTES]
        metrics = _frame_metrics(raw)
        metrics["time"] = min(duration_value, index / sample_fps)
        frames.append(metrics)
    return frames, sample_fps


def _shot_boundaries(frames: list[dict[str, Any]], duration: float) -> list[float]:
    """Estima cambios visuales grandes; no es un detector de cortes exacto."""
    boundaries = [0.0]
    for index in range(1, len(frames)):
        left = int(frames[index - 1]["hash"])
        right = int(frames[index]["hash"])
        brightness_delta = abs(float(frames[index]["brightness"]) - float(frames[index - 1]["brightness"]))
        contrast_delta = abs(float(frames[index]["contrast"]) - float(frames[index - 1]["contrast"]))
        hash_delta = _hamming_distance(left, right) / 64.0
        if hash_delta >= 0.27 and (brightness_delta >= 13.0 or contrast_delta >= 10.0 or hash_delta >= 0.42):
            stamp = float(frames[index]["time"])
            if stamp - boundaries[-1] >= 0.65:
                boundaries.append(stamp)
    if duration > boundaries[-1] + 0.05:
        boundaries.append(float(duration))
    return boundaries


def _similar_moments(frames: list[dict[str, Any]], limit: int = 6) -> list[dict[str, float]]:
    """Busca fotogramas casi idénticos alejados en el tiempo; solo informa."""
    matches: list[dict[str, float]] = []
    for left_index, left in enumerate(frames):
        for right in frames[left_index + 1:]:
            delta_t = float(right["time"]) - float(left["time"])
            if delta_t < 3.0:
                continue
            if _hamming_distance(int(left["hash"]), int(right["hash"])) <= 1:
                brightness_delta = abs(float(left["brightness"]) - float(right["brightness"]))
                if brightness_delta <= 5.0:
                    matches.append({
                        "first_seconds": round(float(left["time"]), 2),
                        "second_seconds": round(float(right["time"]), 2),
                    })
                    if len(matches) >= limit:
                        return matches
    return matches


def _score_visual_window(frames: list[dict[str, Any]]) -> dict[str, float | int | None]:
    if not frames:
        return {
            "score": 0.0, "brightness": 0.0, "contrast": 0.0,
            "detail": 0.0, "activity": 0.0,
            "mean_laplacian_variance": None, "sharpness_score": None,
            "low_sharpness_ratio": None,
        }
    brightness = statistics.fmean(float(item["brightness"]) for item in frames)
    contrast = statistics.fmean(float(item["contrast"]) for item in frames)
    detail = statistics.fmean(float(item["detail"]) for item in frames)
    dark_ratio = statistics.fmean(float(item["dark_ratio"]) for item in frames)
    differences = []
    for previous, current in zip(frames, frames[1:]):
        differences.append(_hamming_distance(int(previous["hash"]), int(current["hash"])) / 64.0)
    activity = statistics.fmean(differences) if differences else 0.0
    exposure = 1.0 - min(1.0, abs(brightness - 118.0) / 145.0)
    contrast_score = _clamp(contrast / 62.0)
    detail_score = _clamp(detail / 34.0)
    activity_score = _clamp(activity / 0.32)

    sharpness_values = [
        max(0.0, float(item["laplacian_variance"]))
        for item in frames
        if _finite(item.get("laplacian_variance")) is not None
    ]
    mean_laplacian_variance = statistics.fmean(sharpness_values) if sharpness_values else None
    sharpness_score = None
    low_sharpness_ratio = None
    if mean_laplacian_variance is not None:
        mean_laplacian_std = math.sqrt(mean_laplacian_variance)
        sharpness_score = _clamp(math.log1p(mean_laplacian_std) / math.log1p(55.0))
        low_sharpness_ratio = sum(
            math.sqrt(max(0.0, float(item["laplacian_variance"]))) < 9.0
            for item in frames
            if _finite(item.get("laplacian_variance")) is not None
        ) / len(sharpness_values)
        score_components = (
            0.23 * exposure
            + 0.21 * contrast_score
            + 0.23 * detail_score
            + 0.17 * activity_score
            + 0.16 * sharpness_score
        )
    else:
        # Compatibilidad con muestras sintéticas o datos antiguos sin nitidez.
        score_components = (
            0.26 * exposure + 0.24 * contrast_score
            + 0.28 * detail_score + 0.22 * activity_score
        )
    score = 100.0 * score_components * (1.0 - 0.45 * _clamp(dark_ratio))
    return {
        "score": round(_clamp(score, 0.0, 100.0), 1),
        "brightness": round(brightness, 1),
        "contrast": round(contrast, 1),
        "detail": round(detail, 1),
        "activity": round(activity, 3),
        "mean_laplacian_variance": round(mean_laplacian_variance, 2)
            if mean_laplacian_variance is not None else None,
        "sharpness_score": round(sharpness_score * 100.0, 1)
            if sharpness_score is not None else None,
        "low_sharpness_ratio": round(low_sharpness_ratio, 3)
            if low_sharpness_ratio is not None else None,
    }


def _evaluate_subtitles(settings: dict[str, Any], duration: float) -> dict[str, Any]:
    profile = settings.get("_riluma_subtitle_profile")
    if not isinstance(profile, dict):
        profile = {
            "enabled": bool(settings.get("subtitles", True)),
            "mode": str(settings.get("subtitle_mode", "Automáticos (Whisper)")),
            "position": str(settings.get("subtitle_position", "Abajo")),
            "style": str(settings.get("subtitle_style", "Karaoke")),
            "font_scale": _finite(settings.get("subtitle_font_scale", 1.0)) or 1.0,
        }
    if not profile.get("enabled", True):
        return {"status": "not_applicable", "detail": "Los subtítulos están desactivados."}

    mode = str(profile.get("mode", "Automáticos (Whisper)"))
    position = str(profile.get("position", "Abajo"))
    font_scale = _finite(profile.get("font_scale")) or 1.0
    result: dict[str, Any] = {
        "status": "incomplete",
        "mode": mode,
        "position": position,
        "style": str(profile.get("style", "Karaoke")),
        "font_scale": round(font_scale, 2),
        "cue_count": None,
        "warnings": [],
        "speech_coverage_ratio": None,
    }
    cues: list[dict[str, Any]] = []
    warnings: list[str] = []
    if mode == "Archivo SRT":
        srt_path = Path(str(settings.get("subtitle_srt_path", "") or "")).expanduser()
        effective_text = settings.get("_riluma_effective_subtitle_text")
        if isinstance(effective_text, str) and effective_text.strip():
            text = effective_text
        elif srt_path.is_file():
            try:
                text = srt_path.read_text(encoding="utf-8-sig")
            except UnicodeDecodeError:
                text = srt_path.read_text(encoding="cp1252")
            except OSError:
                text = ""
        else:
            result["warnings"] = ["El archivo SRT ya no está disponible para la revisión posterior."]
            return result
        try:
            from subtitle_timing import analyze_srt_timing, _parse_srt_timestamp, validate_srt_text
            validate_srt_text(text)
            warnings = analyze_srt_timing(text)
            for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n").strip()):
                rows = [row.strip() for row in block.splitlines() if row.strip()]
                timing_index = next((index for index, row in enumerate(rows) if "-->" in row), -1)
                if timing_index < 0 or not rows[timing_index + 1:]:
                    continue
                left, right = rows[timing_index].split("-->", 1)
                start = _parse_srt_timestamp(left.strip().split()[0])
                end = _parse_srt_timestamp(right.strip().split()[0])
                cues.append({"start": start, "end": end, "text_length": len(" ".join(rows[timing_index + 1:]))})
        except Exception as exc:
            result.update({"status": "warning", "warnings": [f"No se pudo validar el SRT: {type(exc).__name__}."]})
            return result
    elif mode == "Automáticos (Whisper)":
        words = settings.get("_riluma_narration_timing")
        if isinstance(words, list) and words:
            try:
                from subtitle_timing import word_timestamps_to_srt, analyze_srt_timing, _parse_srt_timestamp
                srt = word_timestamps_to_srt(words, max_words=6, max_duration=2.8, max_chars=38)
                warnings = analyze_srt_timing(srt)
                for block in re.split(r"\n\s*\n", srt.strip()):
                    rows = [row.strip() for row in block.splitlines() if row.strip()]
                    timing_index = next((index for index, row in enumerate(rows) if "-->" in row), -1)
                    if timing_index < 0:
                        continue
                    left, right = rows[timing_index].split("-->", 1)
                    cues.append({"start": _parse_srt_timestamp(left.strip().split()[0]),
                                 "end": _parse_srt_timestamp(right.strip().split()[0]),
                                 "text_length": len(" ".join(rows[timing_index + 1:]))})
            except Exception as exc:
                result["warnings"] = [f"No se pudo evaluar la temporización de Whisper: {type(exc).__name__}."]
                return result
        else:
            result["warnings"] = ["No hay marcas temporales de Whisper disponibles para evaluar sincronía."]
            return result
    else:
        result["status"] = "not_checked"
        result["warnings"] = ["Los subtítulos manuales no tienen marcas temporales propias para medir sincronía palabra a palabra."]
        return result

    result["cue_count"] = len(cues)
    repair_report = settings.get("_riluma_subtitle_repair_report")
    if isinstance(repair_report, dict):
        result["automatic_repair"] = {
            "status": str(repair_report.get("status", "not_checked")),
            "repair_count": int(repair_report.get("repair_count", 0) or 0),
            "applied_types": list(repair_report.get("applied_types", []))[:8],
            "manual_review_count": len(repair_report.get("manual_review", []))
                if isinstance(repair_report.get("manual_review"), list) else 0,
            "source_preserved": bool(repair_report.get("source_preserved", True)),
            "scope": str(repair_report.get("scope", "subtitle_overlay_only")),
        }
    result["warnings"] = warnings[:12]
    for cue in cues:
        if cue["start"] < -0.05 or cue["end"] > duration + 0.15:
            result["warnings"].append("Hay subtítulos fuera de la duración del Reel.")
            break
    narration = settings.get("_riluma_narration_timing")
    if isinstance(narration, list) and narration and cues:
        covered = 0
        valid_words = 0
        for word in narration:
            start = _finite(word.get("start"))
            end = _finite(word.get("end"))
            if start is None or end is None or end <= start:
                continue
            valid_words += 1
            if any(cue["start"] <= end + 0.08 and cue["end"] >= start - 0.08 for cue in cues):
                covered += 1
        ratio = covered / valid_words if valid_words else 0.0
        result["speech_coverage_ratio"] = round(ratio, 3)
        if ratio < 0.92:
            result["warnings"].append(f"Los subtítulos se solapan con {ratio:.0%} de las palabras reconocidas; revisa la sincronización.")
    result["status"] = "warning" if result["warnings"] else "pass"
    if position == "Centro":
        result["position_note"] = "La posición centrada puede cubrir rostros u objetos; no se dispone de OCR/segmentación de texto para comprobar la oclusión real."
    else:
        result["position_note"] = "Se registra la posición elegida; la zona segura frente a controles de cada plataforma no se verifica visualmente."
    if font_scale >= 1.35:
        result["position_note"] += " El tamaño de fuente es grande y conviene revisar que no cubra el sujeto."
    return result


def _narrative_assessment(settings: dict[str, Any]) -> dict[str, Any]:
    summary = settings.get("_riluma_editorial_plan")
    if not isinstance(summary, dict):
        return {"status": "not_checked", "detail": "No se conservó un resumen del plan de escenas."}
    scene_count = int(summary.get("scene_count", 0) or 0)
    semantic_count = int(summary.get("semantic_scene_count", 0) or 0)
    if scene_count <= 0:
        return {"status": "not_checked", "detail": "No hay datos del plan de escenas."}
    insufficient_count = _safe_nonnegative_count(
        summary.get("insufficient_semantic_match_count", 0)
    )
    narrative_arc = summary.get("narrative_arc")
    narrative_arc = narrative_arc if isinstance(narrative_arc, dict) else {}
    ordering_warning_count = _safe_nonnegative_count(
        narrative_arc.get("ordering_warning_count", 0)
    )
    result = {
        "status": (
            "warning" if semantic_count and (insufficient_count or ordering_warning_count)
            else "pass" if semantic_count else "not_checked"
        ),
        "scene_count": scene_count,
        "semantic_scene_count": semantic_count,
        "mean_semantic_match": summary.get("mean_semantic_match"),
        "mean_best_available_semantic_match": summary.get("mean_best_available_semantic_match"),
        "semantic_match_threshold": _finite(summary.get("semantic_match_threshold")),
        "low_confidence_scene_count": int(summary.get("low_confidence_scene_count", 0) or 0),
        "insufficient_semantic_match_count": insufficient_count,
        "narrative_structure_status": str(narrative_arc.get("status", "not_available")),
        "narrative_role_counts": (
            dict(narrative_arc.get("role_counts", {}))
            if isinstance(narrative_arc.get("role_counts"), dict) else {}
        ),
        "narrative_ordering_warning_count": ordering_warning_count,
        "narrative_ordering_warnings": (
            list(narrative_arc.get("ordering_warnings", []))[:12]
            if isinstance(narrative_arc.get("ordering_warnings"), list) else []
        ),
        "narrative_structure_interpretation": str(
            narrative_arc.get("interpretation", "")
        )[:400],
        "mean_selection_score": summary.get("mean_selection_score"),
        "visual_tiebreak_scene_count": int(summary.get("visual_tiebreak_scene_count", 0) or 0),
        "opening_hook_tiebreak_scene_count": int(summary.get("opening_hook_tiebreak_scene_count", 0) or 0),
        "narrative_role_tiebreak_scene_count": int(summary.get("narrative_role_tiebreak_scene_count", 0) or 0),
        "reused_source_count": int(summary.get("reused_source_count", 0) or 0),
        "mean_shot_seconds": summary.get("mean_shot_seconds"),
        "detail": (
            (
                f"{insufficient_count} escena(s) quedaron por debajo del umbral semántico "
                f"{summary.get('semantic_match_threshold')}; las mejores opciones se conservaron "
                "como borradores revisables. "
                + (
                    f"Se detectaron {ordering_warning_count} posible(s) anomalía(s) de orden "
                    "narrativo. " if ordering_warning_count else ""
                )
                + "Las señales CLIP y de estructura son heurísticas, no una garantía de coherencia."
                if insufficient_count else
                (
                    f"Se detectaron {ordering_warning_count} posible(s) anomalía(s) de orden narrativo. "
                    "Revisa la progresión; los arcos no lineales pueden ser intencionales."
                    if ordering_warning_count else
                    "La planificación guardó señales de coincidencia CLIP entre escenas y narración; "
                    "son indicios del modelo, no una garantía de coherencia editorial."
                )
            )
            if semantic_count else
            "El montaje no utilizó puntuaciones semánticas CLIP; la correspondencia narrativa no puede medirse con fiabilidad."
        ),
    }
    return result


def _safe_nonnegative_count(value: Any) -> int:
    number = _finite(value)
    if number is None:
        return 0
    return max(0, min(1_000_000, int(number)))


def _safe_count_mapping(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    return {
        str(key)[:64]: _safe_nonnegative_count(count)
        for key, count in list(value.items())[:16]
        if str(key).strip()
    }


def _action_continuity_assessment(settings: dict[str, Any]) -> dict[str, Any]:
    summary = settings.get("_riluma_action_continuity")
    if not isinstance(summary, dict):
        return {
            "status": "not_checked",
            "detail": "No se conservó evidencia de continuidad direccional entre planos.",
        }
    integer_fields = (
        "transition_count", "measured_boundary_count", "matching_direction_count",
        "direction_change_count", "not_measurable_count", "action_progression_count",
        "review_recommended_count",
    )
    result = {name: _safe_nonnegative_count(summary.get(name, 0)) for name in integer_fields}
    coverage = _finite(summary.get("measurement_coverage_ratio"))
    matching_ratio = _finite(summary.get("matching_direction_ratio"))
    mean_score = _finite(summary.get("mean_continuity_score"))
    progression_score = _finite(summary.get("mean_action_progression_score"))
    result.update({
        "status": str(summary.get("status", "not_available")),
        "measurement_coverage_ratio": max(0.0, min(1.0, coverage)) if coverage is not None else 0.0,
        "matching_direction_ratio": max(0.0, min(1.0, matching_ratio)) if matching_ratio is not None else None,
        "mean_continuity_score": max(0.0, min(1.0, mean_score)) if mean_score is not None else None,
        "mean_action_progression_score": (
            max(0.0, min(1.0, progression_score)) if progression_score is not None else None
        ),
        "action_progression_coverage_ratio": (
            max(0.0, min(1.0, _finite(summary.get("action_progression_coverage_ratio"))))
            if _finite(summary.get("action_progression_coverage_ratio")) is not None else 0.0
        ),
        "action_progression_counts": _safe_count_mapping(
            summary.get("action_progression_counts")
        ),
        "visual_continuation_guidance_counts": _safe_count_mapping(
            summary.get("visual_continuation_guidance_counts")
        ),
        "interpretation": str(summary.get("interpretation", ""))[:400],
    })
    if result["status"] not in {"measured", "not_available"}:
        result["status"] = "not_available"
    return result


def _cinematic_coverage_assessment(settings: dict[str, Any]) -> dict[str, Any]:
    summary = settings.get("_riluma_cinematic_coverage")
    if not isinstance(summary, dict):
        return {
            "status": "not_checked",
            "detail": "No se conservó evidencia de variedad de escalas y cobertura cinematográfica.",
        }
    count_fields = (
        "scene_count", "measured_scene_count", "unmeasured_scene_count",
        "distinct_scale_count", "narrative_coverage_gap_count",
        "coverage_proposal_count", "coverage_candidate_count",
    )
    result = {
        name: _safe_nonnegative_count(summary.get(name, 0))
        for name in count_fields
    }
    diversity = _finite(summary.get("scale_diversity_ratio"))
    result.update({
        "status": str(summary.get("status", "not_available")),
        "scale_diversity_ratio": max(0.0, min(1.0, diversity)) if diversity is not None else 0.0,
        "shot_scale_distribution": _safe_count_mapping(summary.get("shot_scale_distribution")),
        "scale_transition_counts": _safe_count_mapping(summary.get("scale_transition_counts")),
        "interpretation": str(summary.get("interpretation", ""))[:400],
    })
    if result["status"] not in {"measured", "not_available"}:
        result["status"] = "not_available"
    safe_proposals = []
    raw_proposals = summary.get("proposals")
    if not isinstance(raw_proposals, list):
        raw_proposals = []
    for proposal in raw_proposals[:16]:
        if not isinstance(proposal, dict):
            continue
        safe_proposals.append({
            "scene_index": _safe_nonnegative_count(proposal.get("scene_index")),
            "story_role": str(proposal.get("story_role", "unknown"))[:32],
            "current_scale": str(proposal.get("current_scale", "unknown"))[:16],
            "proposed_scale": str(proposal.get("proposed_scale", "unknown"))[:16],
            "rank_score": max(0.0, min(1.0, _finite(proposal.get("rank_score")))),
            "review_required": True,
            "automatic_replacement": False,
            "decision": str(proposal.get("decision", "pending"))[:16],
            "explanation": str(proposal.get("explanation", ""))[:300],
        })
    result["reviewable_proposals"] = safe_proposals
    return result


def _action_sequence_assessment(settings: dict[str, Any]) -> dict[str, Any]:
    summary = settings.get("_riluma_action_sequence")
    if not isinstance(summary, dict):
        return {
            "status": "not_checked",
            "detail": "No se conservó evidencia de relaciones entre sujetos y perspectivas de la secuencia.",
        }
    count_fields = (
        "scene_count", "tracked_scene_count", "appearance_signature_scene_count",
        "sequence_subject_candidate_count", "recurring_subject_candidate_count", "subject_reappearance_count",
        "same_appearance_candidate_boundary_count", "different_appearance_candidate_boundary_count",
        "unmeasurable_subject_boundary_count", "perspective_measured_scene_count",
        "perspective_change_count", "repeated_scale_warning_count",
        "lead_room_conflict_count", "sequence_review_recommended_count",
    )
    result = {
        name: _safe_nonnegative_count(summary.get(name, 0))
        for name in count_fields
    }
    ratio_fields = ("subject_match_coverage_ratio", "perspective_coverage_ratio")
    for name in ratio_fields:
        value = _finite(summary.get(name))
        result[name] = max(0.0, min(1.0, value)) if value is not None else 0.0
    result.update({
        "status": str(summary.get("status", "not_available")),
        "shot_scale_distribution": _safe_count_mapping(summary.get("shot_scale_distribution")),
        "sequence_action_progression_counts": _safe_count_mapping(
            summary.get("sequence_action_progression_counts")
        ),
        "interpretation": str(summary.get("interpretation", ""))[:400],
    })
    if result["status"] not in {"measured", "not_available"}:
        result["status"] = "not_available"
    recommendations = []
    if result["repeated_scale_warning_count"]:
        recommendations.append(
            "Revisar si hay cobertura disponible para variar la escala de planos del sujeto recurrente."
        )
    if result["lead_room_conflict_count"]:
        recommendations.append(
            "Revisar el espacio de mirada y dirección de movimiento en los planos enlazados."
        )
    result["recommendations"] = recommendations
    return result


def _ending_assessment(settings: dict[str, Any], frames: list[dict[str, Any]], duration: float) -> dict[str, Any]:
    tail = [item for item in frames if float(item["time"]) >= max(0.0, duration - 2.5)]
    brightness_fade = False
    if len(tail) >= 3:
        first = statistics.fmean(float(item["brightness"]) for item in tail[:max(1, len(tail) // 2)])
        last = statistics.fmean(float(item["brightness"]) for item in tail[-max(1, len(tail) // 2):])
        brightness_fade = first - last >= 18.0
    timing = settings.get("_riluma_narration_timing")
    last_word_end = None
    last_word_closed = None
    if isinstance(timing, list) and timing:
        last = timing[-1]
        last_word_end = _finite(last.get("end")) if isinstance(last, dict) else None
        last_word_closed = bool(last.get("terminal", False)) if isinstance(last, dict) else None
    narration_duration = _finite(settings.get("_riluma_narration_duration"))
    if narration_duration is not None and last_word_end is not None:
        speech_tail = max(0.0, narration_duration - last_word_end)
    else:
        speech_tail = None
    notes = []
    if brightness_fade:
        notes.append("Se observa un descenso de luminosidad al final, compatible con un fundido visual.")
    elif tail:
        notes.append("No se detectó un fundido a negro claro; un corte directo también puede ser un cierre intencional.")
    if speech_tail is not None:
        if speech_tail < 0.12 and last_word_closed is False:
            notes.append("La última palabra termina muy cerca del final de la narración y sin puntuación terminal; podría sentirse cortada.")
        elif speech_tail >= 0.25:
            notes.append(f"La narración deja aproximadamente {speech_tail:.2f} s de cola para música o imagen final.")
        else:
            notes.append("El final de la narración está próximo al final del audio.")
    else:
        notes.append("No hay marcas temporales suficientes para evaluar el cierre hablado.")
    return {
        "visual_fade_detected": brightness_fade,
        "speech_tail_seconds": round(speech_tail, 3) if speech_tail is not None else None,
        "last_word_has_terminal_punctuation": last_word_closed,
        "notes": notes,
    }


def evaluate_editorial_quality(
    output: str | Path,
    settings: dict[str, Any] | None,
    duration: float,
    ffmpeg: str | None,
) -> dict[str, Any]:
    """Evalúa señales de atención, ritmo, narrativa, cierre y subtítulos.

    Las puntuaciones visuales son heurísticas explicables, no una evaluación
    humana de creatividad. Ningún hallazgo editorial provoca recortes ni cambios
    automáticos en el contenido.
    """
    path = Path(output).expanduser().resolve()
    config = dict(settings or {})
    result: dict[str, Any] = {
        "schema_version": 1,
        "status": "incomplete",
        "method": "heurísticas visuales + resumen semántico del plan + tiempos de subtítulos",
        "duration_seconds": round(max(0.0, float(duration)), 3),
        "visual_interest": {"status": "not_checked", "detail": "No se pudo analizar el muestreo visual."},
        "opening_hook": {"status": "not_checked", "detail": "No se pudo analizar el inicio."},
        "pacing": {"status": "not_checked", "detail": "No se pudo estimar el ritmo visual."},
        "repetition_candidates": [],
        "narrative": _narrative_assessment(config),
        "action_continuity": _action_continuity_assessment(config),
        "action_sequence": _action_sequence_assessment(config),
        "cinematic_coverage": _cinematic_coverage_assessment(config),
        "ending": {"notes": ["No se pudo evaluar el cierre."]},
        "subtitles": _evaluate_subtitles(config, float(duration)),
        "automatic_repairs": config.get("_riluma_subtitle_repair_report", {
            "status": "not_available", "repair_count": 0, "repairs": [],
            "manual_review": [], "source_preserved": True,
            "scope": "subtitle_overlay_only",
        }),
        "limitations": [
            "Las señales de atención y ritmo son heurísticas; no juzgan el valor creativo del contenido.",
            "La posición de subtítulos se registra, pero no se comprueba oclusión de rostros ni zonas de interfaz de cada plataforma.",
            "Los momentos repetidos se señalan para revisión y nunca se eliminan automáticamente.",
            "La continuidad direccional requiere seguimiento fiable; un cambio de dirección no es necesariamente un error narrativo.",
            "La relación de sujetos entre planos usa una firma cromática HSV temporal y categorías genéricas; no es reconocimiento de identidad ni garantiza que dos apariciones sean la misma persona.",
            "La perspectiva se resume mediante escala de plano y espacio de mirada; no se infieren ángulos de cámara no medidos.",
            "Las alternativas de cobertura son propuestas locales y revisables; no sustituyen planos ni garantizan la intención cinematográfica.",
        ],
    }
    if ffmpeg and duration > 0 and path.is_file():
        try:
            frames, sample_fps = _extract_frame_samples(path, ffmpeg, duration)
            overall = _score_visual_window(frames)
            opening_frames = [item for item in frames if float(item["time"]) <= min(3.0, duration)]
            opening = _score_visual_window(opening_frames)
            boundaries = _shot_boundaries(frames, duration)
            shot_durations = [right - left for left, right in zip(boundaries, boundaries[1:]) if right > left]
            median_shot = statistics.median(shot_durations) if shot_durations else None
            fast_ratio = (
                sum(value < 0.75 for value in shot_durations) / len(shot_durations)
                if shot_durations else 0.0
            )
            long_ratio = (
                sum(value > 6.0 for value in shot_durations) / len(shot_durations)
                if shot_durations else 0.0
            )
            result["visual_interest"] = {
                "status": "info",
                "heuristic_score_0_100": overall["score"],
                "mean_brightness": overall["brightness"],
                "mean_contrast": overall["contrast"],
                "mean_detail": overall["detail"],
                "frame_activity": overall["activity"],
                "mean_laplacian_variance": overall["mean_laplacian_variance"],
                "sharpness_indicator_0_100": overall["sharpness_score"],
                "low_sharpness_frame_ratio": overall["low_sharpness_ratio"],
                "sample_count": len(frames),
                "sample_fps": round(sample_fps, 3),
                "detail": (
                    "Índice heurístico basado en exposición, contraste, detalle, variación y "
                    "varianza del Laplaciano como indicador auxiliar de nitidez; no es una nota artística."
                ),
            }
            result["opening_hook"] = {
                "status": "info",
                "heuristic_score_0_100": opening["score"],
                "sample_count": len(opening_frames),
                "detail": "Indicador visual de los primeros 3 segundos; no mide por sí solo si el contenido resulta interesante para la audiencia.",
            }
            music_sync = config.get("_riluma_music_sync")
            music_sync = music_sync if isinstance(music_sync, dict) else {}
            music_rhythm = config.get("_riluma_music_rhythm")
            music_rhythm = music_rhythm if isinstance(music_rhythm, dict) else {}
            result["pacing"] = {
                "status": "info",
                "estimated_visual_changes": max(0, len(boundaries) - 2),
                "median_shot_seconds": round(median_shot, 2) if median_shot is not None else None,
                "fast_shot_ratio": round(fast_ratio, 3),
                "long_shot_ratio": round(long_ratio, 3),
                "music_rhythm": {
                    "status": str(music_rhythm.get("status", "not_available")),
                    "estimated_bpm": _finite(music_rhythm.get("estimated_bpm")),
                    "confidence": _finite(music_rhythm.get("confidence")),
                    "beat_count": int(music_rhythm.get("beat_count", 0) or 0),
                },
                "music_sync": {
                    "status": str(music_sync.get("status", "not_available")),
                    "measured_cut_count": int(music_sync.get("measured_cut_count", 0) or 0),
                    "mean_error_before_seconds": _finite(music_sync.get("mean_error_before_seconds")),
                    "mean_error_after_seconds": _finite(music_sync.get("mean_error_after_seconds")),
                    "aligned_cut_count": int(music_sync.get("aligned_cut_count", 0) or 0),
                },
                "detail": (
                    "Ritmo estimado a partir de cambios visuales grandes en muestras reducidas; "
                    "la sincronización musical se informa solo cuando hay suficientes ataques detectados."
                ),
            }
            result["repetition_candidates"] = _similar_moments(frames)
            if result["repetition_candidates"]:
                result["repetition_note"] = "Hay fotogramas parecidos separados en el tiempo; pueden ser repeticiones o planos estáticos intencionales."
            result["ending"] = _ending_assessment(config, frames, float(duration))
        except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
            result["visual_interest"] = {"status": "not_checked", "detail": f"Análisis visual no completado ({type(exc).__name__})."}
            result["opening_hook"] = {"status": "not_checked", "detail": "No hay muestras visuales suficientes."}
            result["pacing"] = {"status": "not_checked", "detail": "No hay muestras visuales suficientes."}
    else:
        result["limitations"].append("FFmpeg no estuvo disponible para extraer muestras del Reel final.")

    subtitle_status = result["subtitles"].get("status")
    has_semantic = result["narrative"].get("status") == "pass"
    visual_checked = result["visual_interest"].get("status") == "info"
    warnings = len(result["subtitles"].get("warnings", [])) if subtitle_status == "warning" else 0
    subtitle_complete = subtitle_status in {"pass", "not_applicable"}
    # Si no fue posible analizar el video final (p. ej. FFmpeg ausente),
    # los avisos de subtítulos siguen disponibles en su componente pero no
    # deben disfrazar una evaluación global incompleta como advertencia final.
    result["status"] = (
        "incomplete" if not visual_checked else
        "warning" if warnings else
        "pass" if has_semantic and subtitle_complete else
        "partial"
    )
    result["warnings_present"] = bool(warnings)
    return result


__all__ = ["evaluate_editorial_quality"]
