#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Utilidades puras para marcas de tiempo y validación de subtítulos SubRip (SRT).

Este módulo mantiene la lógica temporal independiente de herramientas externas. reel_core reexporta las
funciones públicas usadas históricamente para mantener compatibilidad con callers.
"""
import math
import re


def format_ass_timestamp(value):
    """Formatea segundos como H:MM:SS.cc, el formato de tiempo de eventos ASS."""
    value = max(0.0, float(value))
    hours = int(value // 3600)
    minutes = int((value % 3600) // 60)
    seconds = value % 60
    return f"{hours}:{minutes:02d}:{seconds:05.2f}"


def _parse_srt_timestamp(value):
    """Convierte HH:MM:SS,mmm o HH:MM:SS.mmm a segundos."""
    value = str(value or "").strip().replace(",", ".")
    match = re.fullmatch(r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?", value)
    if not match:
        raise ValueError(f"Marca de tiempo SRT no válida: {value}")
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2))
    seconds = int(match.group(3))
    fraction = match.group(4) or "0"
    milliseconds = int((fraction + "00")[:3])
    if minutes > 59 or seconds > 59:
        raise ValueError(f"Marca de tiempo fuera de rango: {value}")
    return hours * 3600 + minutes * 60 + seconds + milliseconds / 1000.0


def validate_srt_text(text):
    """Valida texto SubRip antes de escribirlo a disco o pasarlo al renderizador.

    Devuelve la cantidad de subtítulos válidos y señala tiempos mal formados,
    intervalos invertidos y bloques sin texto para que el usuario pueda corregirlos.
    """
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        raise RuntimeError("El archivo SRT está vacío.")
    blocks = re.split(r"\n\s*\n", normalized)
    valid = 0
    for block_number, block in enumerate(blocks, start=1):
        rows = [row.strip() for row in block.split("\n") if row.strip()]
        if not rows:
            continue
        timing_index = next((idx for idx, row in enumerate(rows) if "-->" in row), -1)
        # Los bloques de numeración aislados no se consideran cues.
        if timing_index < 0:
            if any(re.fullmatch(r"\d+", row) for row in rows):
                continue
            raise RuntimeError(f"El bloque {block_number} no contiene una línea de tiempo SRT válida.")
        try:
            left, right = rows[timing_index].split("-->", 1)
            start_text = left.strip().split()[0]
            end_text = right.strip().split()[0]
            start = _parse_srt_timestamp(start_text)
            end = _parse_srt_timestamp(end_text)
        except (ValueError, IndexError) as exc:
            raise RuntimeError(f"SRT con tiempo inválido en el bloque {block_number}: {exc}") from exc
        if end <= start:
            raise RuntimeError(f"El subtítulo {block_number} termina antes de comenzar o tiene duración nula.")
        cue_text = rows[timing_index + 1:]
        if not cue_text:
            raise RuntimeError(f"El subtítulo {block_number} no contiene texto.")
        valid += 1
    if valid == 0:
        raise RuntimeError("No se encontraron subtítulos SRT válidos.")
    return valid


def _format_srt_timestamp(seconds):
    """Convierte segundos a la marca de tiempo SubRip HH:MM:SS,mmm."""
    milliseconds = max(0, int(round(float(seconds) * 1000)))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"


def word_timestamps_to_srt(words, max_words=7, max_duration=2.8, max_chars=38):
    """Convierte palabras Whisper con tiempos reales en bloques SRT editables.

    Los bloques terminan al alcanzar un límite de palabras, duración o longitud,
    o después de una palabra que cierre una frase. Así se puede corregir la
    transcripción manteniendo una sincronización razonable con la narración.
    """
    normalized = []
    for item in words or []:
        if not isinstance(item, dict):
            continue
        token = str(item.get("word", "") or "").strip()
        try:
            start = float(item.get("start", 0.0))
            end = float(item.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        if not token or not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            continue
        normalized.append({"start": start, "end": end, "word": token})
    normalized.sort(key=lambda item: (item["start"], item["end"]))
    if not normalized:
        raise RuntimeError("No hay palabras con marcas temporales válidas para crear una transcripción editable.")

    cues = []
    group = []

    def flush_group():
        if not group:
            return
        phrase = " ".join(item["word"] for item in group).strip()
        start = group[0]["start"]
        end = max(group[-1]["end"], start + 0.06)
        cues.append((start, end, phrase))
        group.clear()

    for word in normalized:
        candidate = " ".join([item["word"] for item in group] + [word["word"]]).strip()
        group_duration = word["end"] - group[0]["start"] if group else 0.0
        if group and (
            len(group) >= max(1, int(max_words))
            or group_duration >= max(0.2, float(max_duration))
            or len(candidate) > max(12, int(max_chars))
        ):
            flush_group()
        group.append(word)
        if re.search(r"[.!?…。！？:;][\"'”’）)\]]*$", word["word"]):
            flush_group()
    flush_group()

    blocks = []
    for index, (start, end, phrase) in enumerate(cues, start=1):
        blocks.append(
            f"{index}\n{_format_srt_timestamp(start)} --> {_format_srt_timestamp(end)}\n{phrase}"
        )
    result = "\n\n".join(blocks) + "\n"
    validate_srt_text(result)
    return result


def analyze_srt_timing(
    text, long_line_chars=44, short_cue_chars=34, min_read_seconds=0.45,
    max_characters_per_second=20.0, max_lines=2,
):
    """Devuelve advertencias de legibilidad/solapamiento sin invalidar SRT legítimos.

    Los solapamientos son legales en algunos subtítulos (p. ej., rótulos simultáneos),
    por lo que se informan como advertencias y no se rechazan automáticamente.
    """
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []
    cues = []
    for block_index, block in enumerate(re.split(r"\n\s*\n", normalized), start=1):
        rows = [row.strip() for row in block.split("\n") if row.strip()]
        timing_index = next((index for index, row in enumerate(rows) if "-->" in row), -1)
        if timing_index < 0:
            continue
        try:
            left, right = rows[timing_index].split("-->", 1)
            start = _parse_srt_timestamp(left.strip().split()[0])
            end = _parse_srt_timestamp(right.strip().split()[0])
        except (ValueError, IndexError):
            continue  # La validación estricta informa los errores de formato por separado.
        text_rows = rows[timing_index + 1:]
        cue_lines = [line for line in text_rows if line.strip()]
        cue_text = " ".join(cue_lines).strip()
        if not cue_text or end <= start:
            continue
        cues.append({
            "index": block_index, "start": start, "end": end,
            "text": cue_text, "lines": cue_lines,
        })
    cues.sort(key=lambda cue: (cue["start"], cue["end"]))
    warnings = []
    previous = None
    for cue in cues:
        duration = cue["end"] - cue["start"]
        if previous is not None and cue["start"] < previous["end"] - 0.03:
            warnings.append(
                f"Los subtítulos {previous['index']} y {cue['index']} se solapan en el tiempo."
            )
        if duration < min_read_seconds and len(cue["text"]) >= short_cue_chars:
            warnings.append(
                f"El subtítulo {cue['index']} es largo para su duración ({duration:.2f} s); quizá no se lea a tiempo."
            )
        cue_lines = cue.get("lines", [cue["text"]])
        if max((len(line) for line in cue_lines), default=0) > long_line_chars:
            warnings.append(
                f"El subtítulo {cue['index']} contiene una línea larga; revisa el salto de línea en móvil."
            )
        if len(cue_lines) > max_lines:
            warnings.append(
                f"El subtítulo {cue['index']} ocupa más de {max_lines} líneas; puede tapar demasiado contenido vertical."
            )
        reading_speed = len(cue["text"]) / max(0.05, duration)
        if reading_speed > max(1.0, float(max_characters_per_second)):
            warnings.append(
                f"El subtítulo {cue['index']} exige leer {reading_speed:.1f} caracteres por segundo; puede ser difícil seguirlo en móvil."
            )
        if previous is None or cue["end"] > previous["end"]:
            previous = cue
    return warnings


