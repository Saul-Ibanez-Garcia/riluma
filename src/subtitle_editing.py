#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lectura, validación y guardado seguro de subtítulos SRT."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

try:
    from .subtitle_timing import analyze_srt_timing, validate_srt_text
except ImportError:
    from subtitle_timing import analyze_srt_timing, validate_srt_text


DEFAULT_SAMPLE_TEXT = {
    "Karaoke": "ESTO CAMBIA TODO",
    "NeoVerde": "ESTO CAMBIA TODO",
    "Clásico": "La historia comienza aquí",
    "Minimalista": "Un momento especial",
    "Caja sólida": "INFORMACIÓN IMPORTANTE",
    "Neón": "DESCUBRE ALGO NUEVO",
    "Impacto": "NUNCA HABÍAS VISTO ESTO",
    "Pastel": "Un pequeño gran momento",
    "Viral Pop": "ESTO CAMBIA TODO",
    "Palabra clave": "La PALABRA importa",
    "Punchline": "ESTO ES LO IMPORTANTE",
    "Reacción": "ESTO NO ES NORMAL",
}


def read_srt(path: str | Path) -> str:
    source = Path(path).expanduser()
    try:
        text = source.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = source.read_text(encoding="cp1252")
    validate_srt_text(text)
    return text


def _write_without_overwrite(target: Path, text: str) -> None:
    """Escribe a un temporal y publica el resultado sin reemplazar archivos existentes."""
    fd, temporary = tempfile.mkstemp(
        prefix=f".{target.stem}-", suffix=".srt.tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text.replace("\r\n", "\n").replace("\r", "\n").strip() + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError as exc:
            raise RuntimeError(
                "Ese archivo ya existe. Elige otro nombre para no sobrescribir subtítulos anteriores."
            ) from exc
        except OSError:
            # Algunos volúmenes extraíbles no admiten enlaces duros; O_EXCL conserva
            # la garantía de no sobrescribir incluso en ese caso.
            try:
                fallback_fd = os.open(str(target), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
            except FileExistsError as exc:
                raise RuntimeError(
                    "Ese archivo ya existe. Elige otro nombre para no sobrescribir subtítulos anteriores."
                ) from exc
            try:
                with os.fdopen(fallback_fd, "wb") as destination, open(temporary, "rb") as source:
                    shutil.copyfileobj(source, destination)
                    destination.flush()
                    os.fsync(destination.fileno())
            except Exception:
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass


def save_srt(text: str, destination: str | Path) -> tuple[Path, list[str]]:
    target = Path(destination).expanduser()
    if target.suffix.lower() != ".srt":
        target = target.with_suffix(".srt")
    normalized = str(text)
    validate_srt_text(normalized)
    warnings = analyze_srt_timing(normalized)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise RuntimeError(
            "Ese archivo ya existe. Elige otro nombre para no sobrescribir subtítulos anteriores."
        )
    _write_without_overwrite(target, normalized)
    return target, warnings


def sample_text(mode: str, manual_text: str, subtitle_path: str, style: str) -> str:
    if mode == "Texto manual":
        lines = [line.strip() for line in str(manual_text).splitlines() if line.strip()]
        if lines:
            return lines[0][:100]
    elif mode == "Archivo SRT":
        source = Path(str(subtitle_path or "").strip()).expanduser()
        if source.is_file():
            try:
                raw = source.read_text(encoding="utf-8-sig", errors="replace")
                for block in re.split(r"\n\s*\n", raw.replace("\r\n", "\n").replace("\r", "\n")):
                    rows = [row.strip() for row in block.splitlines() if row.strip()]
                    timing = next((idx for idx, row in enumerate(rows) if "-->" in row), -1)
                    if timing >= 0 and rows[timing + 1:]:
                        caption = " ".join(re.sub(r"<[^>]*>", "", row) for row in rows[timing + 1:])
                        if caption.strip():
                            return caption[:100]
            except OSError:
                pass
    return DEFAULT_SAMPLE_TEXT.get(str(style), "Así se verán los subtítulos")


__all__ = ["read_srt", "save_srt", "sample_text"]
