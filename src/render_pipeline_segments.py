#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Renderizado de segmentos individuales del montaje."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from media_runtime import _check_cancel, run
from cinematic_director import build_color_grade_filter
from render_helpers import _video_segment_filter
from render_pipeline_models import ExportProfile, MontagePreparation, RenderedSegments, SourceAnalysis
from transition_engine import build_clip_effect_filter
from editorial_scene_repair import (
    eligible_repair_alternatives, replacement_is_better, score_rendered_segment,
)
from editorial_improvement_loop import (
    rank_weak_scenes, resolve_max_iterations, summarize_montage_quality,
)
import os

MAX_REPORT_ITERATIONS = 8


def _build_segment_command(ffmpeg: str, selected: Path, piece: Path, start: float,
                           take: float, framing: str, effect: dict[str, Any],
                           profile: ExportProfile, intermediate_crf: int) -> list[str]:
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
        "-ss", f"{start:.3f}", "-i", str(selected), "-t", f"{take:.3f}", "-an",
    ]
    segment_filter = _video_segment_filter(
        framing, width=profile.width, height=profile.height, fps=profile.fps,
        focus_x=effect.get("focus_x", 0.5), focus_y=effect.get("focus_y", 0.5),
        focus_x_end=effect.get("focus_x_end", effect.get("focus_x", 0.5)),
        focus_y_end=effect.get("focus_y_end", effect.get("focus_y", 0.5)),
        duration=take, focus_keyframes=effect.get("focus_keyframes"),
    )
    motion_filter = build_clip_effect_filter(
        effect, take, profile.width, profile.height, profile.fps
    )
    color_filter = build_color_grade_filter(effect.get("color_grade"))
    if framing == "Fondo desenfocado":
        command += [
            "-filter_complex_threads", str(profile.effective_encoder_threads),
            "-filter_complex", f"{segment_filter};[vout]{motion_filter},{color_filter}[vfx]",
            "-map", "[vfx]",
        ]
    else:
        command += [
            "-filter_threads", str(profile.effective_encoder_threads),
            "-vf", f"{segment_filter},{motion_filter},{color_filter}",
        ]
    command += [
        "-c:v", "libx264", "-threads:v", str(profile.effective_encoder_threads),
        "-preset", "veryfast", "-crf", str(intermediate_crf),
        "-pix_fmt", "yuv420p", "-r", str(profile.fps), str(piece),
    ]
    return command


def _build_compatibility_command(ffmpeg: str, selected: Path, piece: Path, start: float,
                                 take: float, framing: str, effect: dict[str, Any],
                                 profile: ExportProfile, intermediate_crf: int) -> list[str]:
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
        "-ss", f"{start:.3f}", "-i", str(selected), "-t", f"{take:.3f}", "-an",
    ]
    safe_filter = _video_segment_filter(
        framing, width=profile.width, height=profile.height, fps=profile.fps,
        focus_x=effect.get("focus_x", 0.5), focus_y=effect.get("focus_y", 0.5),
        focus_x_end=effect.get("focus_x_end", effect.get("focus_x", 0.5)),
        focus_y_end=effect.get("focus_y_end", effect.get("focus_y", 0.5)),
        duration=take, focus_keyframes=effect.get("focus_keyframes"),
    )
    color_filter = build_color_grade_filter(effect.get("color_grade"))
    if framing == "Fondo desenfocado":
        command += [
            "-filter_complex_threads", str(profile.effective_encoder_threads),
            "-filter_complex", f"{safe_filter};[vout]{color_filter}[vgraded]",
            "-map", "[vgraded]",
        ]
    else:
        command += [
            "-filter_threads", str(profile.effective_encoder_threads),
            "-vf", f"{safe_filter},{color_filter}",
        ]
    command += [
        "-c:v", "libx264", "-threads:v", str(profile.effective_encoder_threads),
        "-preset", "veryfast", "-crf", str(intermediate_crf),
        "-pix_fmt", "yuv420p", "-r", str(profile.fps), str(piece),
    ]
    return command


def _replacement_effect(base_effect: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Recalcula los elementos ligados a la fuente para el fragmento alternativo."""
    effect = dict(base_effect)
    # La trayectoria YOLOS del clip sustituido no pertenece a la nueva fuente.
    effect.pop("focus_keyframes", None)
    effect.pop("tracked_subject", None)
    effect["subject_confidence"] = 0.0
    effect["camera_motion"] = "static"
    effect["speed_ramp"] = False
    effect["glitch_entry"] = False
    effect["motion_strength"] = 0.0
    effect["intensity"] = 0.22
    focus = candidate.get("semantic_focus")
    if isinstance(focus, dict):
        try:
            x = max(0.0, min(1.0, float(focus.get("x", 0.5))))
            y = max(0.0, min(1.0, float(focus.get("y", 0.5))))
        except (TypeError, ValueError, OverflowError):
            x, y = 0.5, 0.5
        effect.update({
            "focus_x": x, "focus_y": y,
            "focus_x_end": x, "focus_y_end": y,
            "focus_source": "clip_region_repair",
        })
    else:
        effect.update({
            "focus_x": 0.5, "focus_y": 0.5,
            "focus_x_end": 0.5, "focus_y_end": 0.5,
            "focus_source": "center_fallback",
        })
    # El grade existente se calculó para la toma original. Se deja neutro para
    # no aplicar al nuevo material una corrección que no fue medida para él.
    effect.pop("color_grade", None)
    return effect


def _render_one_segment(ffmpeg: str, selected: Path, piece: Path, start: float,
                        take: float, framing: str, effect: dict[str, Any],
                        profile: ExportProfile, log, cancel_event=None) -> None:
    command = _build_segment_command(
        ffmpeg, selected, piece, start, take, framing, effect, profile, profile.intermediate_crf,
    )
    try:
        run(command, log, cancel_event)
    except RuntimeError as exc:
        _check_cancel(cancel_event)
        log(
            f"Render de compatibilidad para {selected.name}: se conserva el encuadre seguro. "
            f"Detalle: {str(exc)[-250:]}"
        )
        safe_command = _build_compatibility_command(
            ffmpeg, selected, piece, start, take, framing, effect, profile, profile.intermediate_crf,
        )
        run(safe_command, log, cancel_event)


def _candidate_overlaps_current_plan(
    scene_index: int, candidate: dict[str, Any], montage_plan: list[dict[str, Any]],
    *, margin: float = 0.10,
) -> bool:
    """Rechaza un candidato que invada temporalmente otra toma ya seleccionada."""
    try:
        candidate_path = Path(candidate["path"]).expanduser().resolve(strict=False)
        candidate_start = float(candidate["start"])
        candidate_end = candidate_start + float(candidate["take"])
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        return True
    if candidate_end <= candidate_start:
        return True
    for other_index, other in enumerate(montage_plan):
        if other_index == scene_index or not isinstance(other, dict):
            continue
        try:
            other_path = Path(other["path"]).expanduser().resolve(strict=False)
            if other_path != candidate_path:
                continue
            other_start = float(other["start"])
            other_end = other_start + float(other["take"])
        except (KeyError, TypeError, ValueError, OSError, OverflowError):
            continue
        if candidate_start < other_end + margin and candidate_end > other_start - margin:
            return True
    return False


def _try_repair_segment(
    *, index: int, item: dict[str, Any], piece: Path, effect: dict[str, Any],
    tmpdir: Path, ffmpeg: str, framing: str, profile: ExportProfile,
    log, cancel_event=None, baseline_metrics: dict[str, Any] | None = None,
    montage_plan: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any], dict[str, Any] | None]:
    """Prueba alternativas de la escena y devuelve solo una mejora medida."""
    raw_alternatives = item.get("_repair_alternatives", [])
    alternatives = eligible_repair_alternatives(
        item, raw_alternatives if isinstance(raw_alternatives, list) else [],
        expected_take=float(item.get("take", 0.0)), fps=profile.fps,
    )
    if montage_plan is not None:
        alternatives = [
            candidate for candidate in alternatives
            if not _candidate_overlaps_current_plan(index, candidate, montage_plan)
        ]
    if not alternatives:
        return None, None, {
            "scene_index": index + 1, "status": "not_available",
            "reason": "No hay alternativas semánticas seguras que respeten las tomas seleccionadas.",
        }, None

    baseline = baseline_metrics or score_rendered_segment(piece, float(item["take"]), ffmpeg)
    if baseline is None:
        log(f"AutoRepair escena {index + 1}: no se pudo medir el segmento original; se conserva.")
        return None, None, {
            "scene_index": index + 1, "status": "not_checked",
            "reason": "No se pudo medir el segmento original con suficiente información.",
        }, None
    if float(baseline.get("score", 100.0)) >= 49.0:
        return None, None, {
            "scene_index": index + 1, "status": "not_needed",
            "before_score": round(float(baseline["score"]), 2),
            "reason": "La toma original supera el umbral mínimo de calidad visual.",
        }, None

    log(
        f"AutoRepair escena {index + 1}: calidad visual técnica {baseline['score']:.1f}/100; "
        f"probando {len(alternatives)} alternativa(s) narrativamente compatibles."
    )
    best: tuple[float, dict[str, Any], Path, dict[str, Any], dict[str, Any]] | None = None
    for candidate_index, candidate in enumerate(alternatives, start=1):
        _check_cancel(cancel_event)
        selected = Path(candidate["path"]).expanduser()
        candidate_piece = tmpdir / f"clip_{index:04d}_alternative_{candidate_index}.mp4"
        candidate_effect = _replacement_effect(effect, candidate)
        try:
            _render_one_segment(
                ffmpeg, selected, candidate_piece, float(candidate["start"]),
                float(item["take"]), framing, candidate_effect, profile, log, cancel_event,
            )
            candidate_metrics = score_rendered_segment(candidate_piece, float(item["take"]), ffmpeg)
            if candidate_metrics is None:
                log(f"AutoRepair escena {index + 1}: no se pudo evaluar una alternativa; se descarta.")
                candidate_piece.unlink(missing_ok=True)
                continue
            accepted, reason = replacement_is_better(baseline, candidate_metrics, item, candidate)
            log(
                f"AutoRepair escena {index + 1}: alternativa {candidate_index} "
                f"({selected.name}) {candidate_metrics['score']:.1f}/100 — {reason}"
            )
            if accepted and (best is None or float(candidate_metrics["score"]) > best[0]):
                if best is not None:
                    best[2].unlink(missing_ok=True)
                best = (
                    float(candidate_metrics["score"]), candidate, candidate_piece,
                    candidate_effect, candidate_metrics,
                )
            else:
                candidate_piece.unlink(missing_ok=True)
        except Exception as exc:
            _check_cancel(cancel_event)
            candidate_piece.unlink(missing_ok=True)
            log(
                f"AutoRepair escena {index + 1}: alternativa {candidate_index} no pudo renderizarse "
                f"({type(exc).__name__}); se conserva la toma original."
            )

    if best is None:
        log(f"AutoRepair escena {index + 1}: ninguna alternativa demostró una mejora suficiente; se conserva.")
        return None, None, {
            "scene_index": index + 1, "status": "kept_original",
            "before_score": round(float(baseline["score"]), 2),
            "reason": "Ninguna alternativa superó los controles conservadores de calidad y coincidencia narrativa.",
        }, None
    _score, candidate, candidate_piece, candidate_effect, candidate_metrics = best
    return candidate, candidate_effect, {
        "scene_index": index + 1,
        "status": "replaced",
        "before_score": round(float(baseline["score"]), 2),
        "after_score": round(float(candidate_metrics["score"]), 2),
        "semantic_before": round(float(item.get("semantic_match_score", 0.0)), 5),
        "semantic_after": round(float(candidate.get("semantic_match_score", 0.0)), 5),
        "improvement": round(float(candidate_metrics["score"]) - float(baseline["score"]), 2),
        "candidate_piece": candidate_piece,
        "reason": "Mejora visual verificada sin pérdida semántica superior al margen permitido.",
    }, candidate_metrics


def _apply_replacement(
    *, index: int, candidate: dict[str, Any], candidate_effect: dict[str, Any],
    candidate_piece: Path, piece: Path, montage: MontagePreparation,
    profile: ExportProfile,
) -> None:
    """Aplica una sustitución al temporal, al plan y a los límites vecinos."""
    os.replace(candidate_piece, piece)
    updated_item = dict(candidate)
    updated_item["take"] = float(montage.montage_plan[index]["take"])
    updated_item.pop("_repair_alternatives", None)
    updated_item.pop("_repair_ranked_options", None)
    montage.montage_plan[index] = updated_item
    if index < len(montage.clip_effects):
        montage.clip_effects[index] = candidate_effect
    # El movimiento y el color de la fuente anterior ya no describen esta toma.
    for boundary_index in (index - 1, index):
        if 0 <= boundary_index < len(montage.transition_plan):
            transition = montage.transition_plan[boundary_index]
            transition.update({
                "type": "match_cut", "ffmpeg_transition": "fade",
                "duration": min(0.06, max(1.0 / profile.fps, float(transition.get("duration", 0.05)))),
                "intensity": 0.22,
                "reason": "transición suavizada después de sustituir una toma y reevaluar su continuidad visual",
            })


def _run_iterative_scene_repair(
    *, pieces: list[Path], montage: MontagePreparation, tmpdir: Path,
    ffmpeg: str, framing: str, profile: ExportProfile, settings: dict[str, Any],
    log, cancel_event=None,
) -> dict[str, Any]:
    """Revisa todo el montaje, repara primero las tomas más débiles y vuelve a medir.

    Cada escena se intenta una sola vez y el ciclo está limitado a ocho iteraciones.
    El Reel de origen no se modifica: las sustituciones se aplican únicamente a los
    segmentos temporales creados para esta exportación.
    """
    plan = montage.montage_plan
    has_candidates = any(isinstance(item, dict) and item.get("_repair_alternatives") for item in plan)
    if not bool(settings.get("auto_repair_weak_scenes", True)):
        return {
            "schema_version": 2, "status": "disabled", "attempted_scene_count": 0,
            "replacement_count": 0, "replacements": [], "kept_original": [],
            "iteration_count": 0, "max_iterations": 0, "initial_montage_score": None,
            "final_montage_score": None, "score_improvement": None,
            "initial_weak_scene_count": 0, "final_weak_scene_count": 0,
            "stop_reason": "auto_repair_disabled", "iteration_history": [],
            "pending_weak_scenes": [], "source_preserved": True,
            "scope": "iterative_individual_segments_before_join", "re_evaluated": True,
            "details": "La reparación automática de escenas está desactivada.",
        }
    if not has_candidates:
        return {
            "schema_version": 2, "status": "not_available", "attempted_scene_count": 0,
            "replacement_count": 0, "replacements": [], "kept_original": [],
            "iteration_count": 0, "max_iterations": 0, "initial_montage_score": None,
            "final_montage_score": None, "score_improvement": None,
            "initial_weak_scene_count": 0, "final_weak_scene_count": 0,
            "stop_reason": "no_repair_candidates", "iteration_history": [],
            "pending_weak_scenes": [], "source_preserved": True,
            "scope": "iterative_individual_segments_before_join", "re_evaluated": True,
            "details": "No se prepararon alternativas semánticas para este montaje.",
        }

    max_iterations = resolve_max_iterations(settings.get("auto_repair_max_iterations", 6), len(plan))
    metrics_by_index: dict[int, dict[str, Any]] = {}
    for index, (piece, item) in enumerate(zip(pieces, plan)):
        _check_cancel(cancel_event)
        try:
            metrics = score_rendered_segment(piece, float(item.get("take", 0.0)), ffmpeg)
        except Exception as exc:
            _check_cancel(cancel_event)
            metrics = None
            log(f"Editorial loop: no se pudo medir la escena {index + 1} ({type(exc).__name__}).")
        if isinstance(metrics, dict):
            metrics_by_index[index] = metrics

    initial_summary = summarize_montage_quality(metrics_by_index)
    current_summary = dict(initial_summary)
    attempted: set[int] = set()
    replacements: list[dict[str, Any]] = []
    kept_original: list[dict[str, Any]] = []
    history: list[dict[str, Any]] = []
    iteration_count = 0
    stop_reason = "no_weak_repairable_scenes"

    if max_iterations == 0:
        stop_reason = "iterations_disabled"
    else:
        while iteration_count < max_iterations:
            _check_cancel(cancel_event)
            ranked = rank_weak_scenes(plan, metrics_by_index, attempted)
            if not ranked:
                stop_reason = "all_candidates_reviewed" if attempted else "no_weak_repairable_scenes"
                break
            selected_scene = ranked[0]
            index = int(selected_scene["scene_index"])
            item = plan[index]
            effect = montage.clip_effects[index] if index < len(montage.clip_effects) else {
                "camera_motion": "static", "focus_x": 0.5, "focus_y": 0.5,
                "speed_ramp": False, "glitch_entry": False, "intensity": 0.3,
            }
            before_scene_score = float(metrics_by_index[index]["score"])
            before_montage_score = current_summary.get("mean_score")
            attempted.add(index)
            iteration_count += 1
            log(
                f"Editorial Improvement Loop {iteration_count}/{max_iterations}: "
                f"revisando primero la escena {index + 1}, puntuación {before_scene_score:.1f}/100."
            )
            candidate, candidate_effect, record, candidate_metrics = _try_repair_segment(
                index=index, item=item, piece=pieces[index], effect=effect, tmpdir=tmpdir,
                ffmpeg=ffmpeg, framing=framing, profile=profile, log=log,
                cancel_event=cancel_event, baseline_metrics=metrics_by_index[index],
                montage_plan=plan,
            )
            if candidate is not None and candidate_effect is not None and candidate_metrics is not None:
                candidate_piece = Path(record.pop("candidate_piece"))
                _apply_replacement(
                    index=index, candidate=candidate, candidate_effect=candidate_effect,
                    candidate_piece=candidate_piece, piece=pieces[index], montage=montage,
                    profile=profile,
                )
                metrics_by_index[index] = candidate_metrics
                replacements.append(record)
                action = "replaced"
                after_scene_score = float(candidate_metrics["score"])
                log(
                    f"Editorial Improvement Loop: escena {index + 1} reemplazó la toma original "
                    f"y mejoró {before_scene_score:.1f} → {after_scene_score:.1f}/100."
                )
            else:
                record.pop("candidate_piece", None)
                kept_original.append(record)
                action = str(record.get("status", "kept_original"))
                after_scene_score = before_scene_score

            current_summary = summarize_montage_quality(metrics_by_index)
            after_montage_score = current_summary.get("mean_score")
            history.append({
                "iteration": iteration_count, "scene_index": index + 1,
                "action": action,
                "scene_score_before": round(before_scene_score, 2),
                "scene_score_after": round(after_scene_score, 2),
                "montage_score_before": before_montage_score,
                "montage_score_after": after_montage_score,
                "reason": str(record.get("reason", ""))[:300],
            })
        else:
            stop_reason = "iteration_limit_reached"

    pending = []
    for entry in rank_weak_scenes(plan, metrics_by_index, attempted):
        pending.append({
            "scene_index": int(entry["scene_index"]) + 1,
            "score": round(float(entry["score"]), 2),
            "alternative_count": int(entry["alternative_count"]),
        })
    if iteration_count >= max_iterations > 0:
        stop_reason = "iteration_limit_reached" if pending else "all_candidates_reviewed"

    final_summary = summarize_montage_quality(metrics_by_index)
    initial_score = initial_summary.get("mean_score")
    final_score = final_summary.get("mean_score")
    score_improvement = (
        round(float(final_score) - float(initial_score), 2)
        if initial_score is not None and final_score is not None else None
    )
    if replacements:
        status = "iteration_limit_reached" if stop_reason == "iteration_limit_reached" else "applied"
    elif attempted:
        status = "no_improvement"
    else:
        status = "not_needed"
    details = (
        f"Ciclo acotado: {iteration_count} de {max_iterations} iteración(es), "
        f"{len(replacements)} sustitución(es), motivo de parada: {stop_reason}. "
        "La puntuación global es la media de calidad visual técnica de los segmentos medidos; "
        "no representa una evaluación estética o de viralidad."
    )
    log(
        f"Editorial Improvement Loop finalizado: {len(replacements)} sustitución(es), "
        f"puntuación global {initial_score} → {final_score}, parada: {stop_reason}."
    )
    return {
        "schema_version": 2,
        "status": status,
        "attempted_scene_count": len(attempted),
        "replacement_count": len(replacements),
        "replacements": replacements[:40],
        "kept_original": kept_original[:40],
        "iteration_count": iteration_count,
        "max_iterations": max_iterations,
        "initial_montage_score": initial_score,
        "final_montage_score": final_score,
        "score_improvement": score_improvement,
        "initial_weak_scene_count": int(initial_summary.get("weak_scene_count", 0)),
        "final_weak_scene_count": int(final_summary.get("weak_scene_count", 0)),
        "measured_scene_count": int(final_summary.get("measured_scene_count", 0)),
        "stop_reason": stop_reason,
        "iteration_history": history[:MAX_REPORT_ITERATIONS],
        "pending_weak_scenes": pending[:40],
        "source_preserved": True,
        "scope": "iterative_individual_segments_before_join",
        "re_evaluated": True,
        "details": details,
    }


def render_clip_segments(tmpdir: Path, ffmpeg: str, source: SourceAnalysis,
                         montage: MontagePreparation, settings: dict[str, Any],
                         profile: ExportProfile, progress: Callable[[int, str], None],
                         log, cancel_event=None) -> RenderedSegments:
    pieces: list[Path] = []
    durations: list[float] = []
    raw_total = 0.0
    framing = settings.get("framing", "Rellenar y recortar")

    # Primero se renderiza el montaje completo. La auto-revisión necesita comparar
    # las escenas dentro del contexto global, no en el orden de entrada.
    for index, item in enumerate(montage.montage_plan):
        _check_cancel(cancel_event)
        selected = Path(item["path"])
        start = float(item["start"])
        take = float(item["take"])
        piece = tmpdir / f"clip_{index:04d}.mp4"
        log(f"Clip {index + 1}/{len(montage.montage_plan)}: {selected.name} · segmento de {take:.2f} s.")
        effect = montage.clip_effects[index] if index < len(montage.clip_effects) else {
            "camera_motion": "static", "focus_x": 0.5, "focus_y": 0.5,
            "speed_ramp": False, "glitch_entry": False, "intensity": 0.3,
        }
        segment_start = 12.0 + 38.0 * index / max(1, len(montage.montage_plan))
        segment_end = 12.0 + 38.0 * (index + 1) / max(1, len(montage.montage_plan))
        try:
            command = _build_segment_command(
                ffmpeg, selected, piece, start, take, framing, effect, profile, profile.intermediate_crf
            )
            run(
                command, log, cancel_event, progress_callback=progress,
                progress_duration=take, progress_start=segment_start, progress_end=segment_end,
            )
        except RuntimeError as exc:
            _check_cancel(cancel_event)
            log(
                f"Aviso: se omitió el movimiento avanzado de {selected.name} por compatibilidad; "
                f"se conserva el encuadre inteligente. Detalle: {str(exc)[-350:]}"
            )
            safe_command = _build_compatibility_command(
                ffmpeg, selected, piece, start, take, framing, effect, profile, profile.intermediate_crf
            )
            run(
                safe_command, log, cancel_event, progress_callback=progress,
                progress_duration=take, progress_start=segment_start, progress_end=segment_end,
            )
        pieces.append(piece)
        durations.append(take)
        raw_total += take
        if index > 600:
            raise RuntimeError("Se generaron más de 600 segmentos. Usa menos fuentes o una narración más corta.")

    settings["_riluma_scene_repair_report"] = _run_iterative_scene_repair(
        pieces=pieces, montage=montage, tmpdir=tmpdir, ffmpeg=ffmpeg,
        framing=framing, profile=profile, settings=settings, log=log,
        cancel_event=cancel_event,
    )
    return RenderedSegments(pieces=pieces, durations=durations, raw_total=raw_total)

