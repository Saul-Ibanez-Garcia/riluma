#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reparaciones editoriales conservadoras aplicadas antes de la composición final.

Solo modifica la representación temporal de subtítulos SRT que Riluma utiliza
para quemar el overlay. El archivo SRT del usuario nunca se sobrescribe y los
segmentos de video ya preparados no se vuelven a renderizar. Las correcciones
ambiguas (solapamientos grandes, cues demasiado breves o fuera de rango) se
conservan como advertencias para revisión humana.
"""
from __future__ import annotations

import re
import textwrap
from pathlib import Path
from typing import Any

try:
    from .subtitle_timing import (
        _format_srt_timestamp,
        _parse_srt_timestamp,
        analyze_srt_timing,
        validate_srt_text,
    )
except ImportError:
    from subtitle_timing import (
        _format_srt_timestamp,
        _parse_srt_timestamp,
        analyze_srt_timing,
        validate_srt_text,
    )

DEFAULT_WRAP_WIDTH = 44
SMALL_OVERLAP_MAX_SECONDS = 0.12
OVERLAP_SAFETY_GAP_SECONDS = 0.015
MIN_REMAINING_CUE_SECONDS = 0.08


def _split_srt_blocks(text: str) -> list[dict[str, Any]]:
    """Parsea bloques SRT conservando numeración, etiquetas y texto original."""
    blocks: list[dict[str, Any]] = []
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    for block_number, block in enumerate(re.split(r"\n\s*\n", normalized), start=1):
        rows = block.split("\n")
        timing_index = next((index for index, row in enumerate(rows) if "-->" in row), -1)
        if timing_index < 0:
            continue
        left, right = rows[timing_index].split("-->", 1)
        left_parts = left.strip().split()
        right_parts = right.strip().split()
        if not left_parts or not right_parts:
            continue
        start = _parse_srt_timestamp(left_parts[0])
        end = _parse_srt_timestamp(right_parts[0])
        if end <= start:
            continue
        blocks.append({
            "block_number": block_number,
            "rows": rows,
            "timing_index": timing_index,
            "start": start,
            "end": end,
            "left_suffix": " ".join(left_parts[1:]),
            "right_suffix": " ".join(right_parts[1:]),
        })
    return blocks


def _visible_length(line: str) -> int:
    return len(re.sub(r"<[^>]+>", "", str(line)))


def _wrap_caption_line(line: str, width: int) -> list[str]:
    """Envuelve en límites de palabra sin cambiar el contenido léxico."""
    source = str(line).strip()
    if not source or _visible_length(source) <= width:
        return [line]
    wrapped = textwrap.wrap(
        source,
        width=max(16, int(width)),
        break_long_words=False,
        break_on_hyphens=False,
        replace_whitespace=False,
        drop_whitespace=True,
    )
    if len(wrapped) <= 1:
        return [line]
    return wrapped


def repair_srt_text(
    text: str,
    duration: float,
    *,
    wrap_width: int = DEFAULT_WRAP_WIDTH,
    max_small_overlap: float = SMALL_OVERLAP_MAX_SECONDS,
) -> tuple[str, dict[str, Any]]:
    """Devuelve SRT corregido y un resumen seguro, sin incluir texto de captions.

    Correcciones permitidas:
    - reflujo de líneas largas en límites de palabra;
    - resolución de solapamientos cronológicos muy pequeños (<= 120 ms),
      dejando un hueco de 15 ms entre cues.

    No reescribe solapamientos grandes/simultáneos ni altera la duración de cues
    que podrían necesitar permanecer en pantalla más tiempo.
    """
    validate_srt_text(text)
    before_warnings = analyze_srt_timing(text)
    blocks = _split_srt_blocks(text)
    repairs: list[dict[str, Any]] = []
    manual_review: list[dict[str, Any]] = []

    # Primero ordena los índices por tiempo para que las reparaciones respeten la
    # cronología aun cuando el archivo SRT tenga los bloques en otro orden.
    chronological = sorted(blocks, key=lambda cue: (cue["start"], cue["end"], cue["block_number"]))
    for previous, current in zip(chronological, chronological[1:]):
        overlap = float(previous["end"]) - float(current["start"])
        if overlap <= 0.03:
            continue
        if overlap <= max(0.0, float(max_small_overlap)):
            candidate_end = float(current["start"]) - OVERLAP_SAFETY_GAP_SECONDS
            remaining = candidate_end - float(previous["start"])
            if remaining >= MIN_REMAINING_CUE_SECONDS:
                old_end = float(previous["end"])
                previous["end"] = candidate_end
                repairs.append({
                    "name": "small_subtitle_overlap",
                    "status": "applied",
                    "cue": int(previous["block_number"]),
                    "detail": (
                        f"Solapamiento de {overlap * 1000:.0f} ms reducido; "
                        f"el cue conserva {remaining:.2f} s de duración."
                    ),
                })
            else:
                manual_review.append({
                    "name": "subtitle_overlap",
                    "cue": int(previous["block_number"]),
                    "detail": "El solapamiento es pequeño, pero corregirlo dejaría el cue demasiado corto.",
                })
        else:
            manual_review.append({
                "name": "subtitle_overlap",
                "cue": int(previous["block_number"]),
                "detail": (
                    f"Solapamiento de {overlap:.2f} s conservado porque podría representar "
                    "diálogo simultáneo o una decisión intencional."
                ),
            })

    for cue in blocks:
        rows = cue["rows"]
        timing_index = int(cue["timing_index"])
        original_text_rows = rows[timing_index + 1:]
        wrapped_rows: list[str] = []
        for line in original_text_rows:
            wrapped_rows.extend(_wrap_caption_line(line, wrap_width))
        if wrapped_rows != original_text_rows:
            line_count_before = len(original_text_rows)
            line_count_after = len(wrapped_rows)
            rows[timing_index + 1:] = wrapped_rows
            repairs.append({
                "name": "subtitle_line_wrapping",
                "status": "applied",
                "cue": int(cue["block_number"]),
                "detail": f"Línea larga redistribuida en {line_count_after} líneas (antes: {line_count_before}).",
            })

    # Reescribe los tiempos solo de los cues que realmente fueron ajustados.
    for cue in blocks:
        rows = cue["rows"]
        timing_index = int(cue["timing_index"])
        start_text = _format_srt_timestamp(float(cue["start"]))
        end_text = _format_srt_timestamp(float(cue["end"]))
        left = start_text + (" " + cue["left_suffix"] if cue["left_suffix"] else "")
        right = end_text + (" " + cue["right_suffix"] if cue["right_suffix"] else "")
        rows[timing_index] = f"{left} --> {right}"

    # Conserva el orden original de los bloques y su numeración. El parser del
    # renderizador ya ordena los eventos por tiempo al crear el archivo ASS.
    output_text = "\n\n".join("\n".join(item["rows"]) for item in blocks).strip() + "\n"
    validate_srt_text(output_text)
    after_warnings = analyze_srt_timing(output_text)
    applied_names = sorted({str(item["name"]) for item in repairs})
    final_status = (
        "applied_with_warnings" if repairs and (after_warnings or manual_review)
        else "applied" if repairs
        else "manual_review" if manual_review or after_warnings
        else "not_needed"
    )
    report = {
        "schema_version": 1,
        "status": final_status,
        "repair_count": len(repairs),
        "repairs": repairs,
        "manual_review": manual_review,
        "warnings_before": before_warnings[:20],
        "warnings_after": after_warnings[:20],
        "remaining_warning_count": len(after_warnings),
        "applied_types": applied_names,
        "duration_seconds": round(max(0.0, float(duration)), 3),
        "source_preserved": True,
        "scope": "subtitle_overlay_only",
    }
    return output_text, report


def repair_srt_file(
    source: str | Path,
    destination: str | Path,
    duration: float,
    *,
    wrap_width: int = DEFAULT_WRAP_WIDTH,
    max_small_overlap: float = SMALL_OVERLAP_MAX_SECONDS,
) -> dict[str, Any]:
    """Genera una copia temporal reparada; nunca escribe sobre el SRT original."""
    source_path = Path(source).expanduser()
    target_path = Path(destination).expanduser()
    try:
        text = source_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = source_path.read_text(encoding="cp1252")
    repaired_text, report = repair_srt_text(
        text, duration, wrap_width=wrap_width, max_small_overlap=max_small_overlap,
    )
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(repaired_text, encoding="utf-8-sig", newline="\n")
    return report


__all__ = ["repair_srt_text", "repair_srt_file"]
