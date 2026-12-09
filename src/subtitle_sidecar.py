#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Helpers para evitar que los reproductores carguen un SRT externo duplicado."""
from pathlib import Path


def detach_matching_srt_sidecar(output_path, *, subtitles_enabled=True):
    """Renombra de forma no destructiva el SRT con el mismo nombre base del MP4.

    Riluma quema el estilo de subtítulos en los píxeles del vídeo. Muchos
    reproductores también cargan automáticamente ``video.srt`` cuando se abre
    ``video.mp4``; si se deja ese archivo junto al MP4, se ve una segunda capa
    de subtítulos blancos. La transcripción se conserva, pero con un nombre
    que no se carga automáticamente.

    Devuelve ``(ruta_anterior, ruta_nueva)`` o ``None`` si no hay colisión.
    """
    if not subtitles_enabled:
        return None
    output = Path(output_path).expanduser().resolve(strict=False)
    if output.suffix.lower() != ".mp4":
        return None
    sidecar = output.with_suffix(".srt")
    if not sidecar.is_file():
        return None

    base = output.with_name(f"{output.stem}_transcripcion_editada.srt")
    target = base
    index = 2
    while target.exists():
        target = base.with_name(f"{base.stem}_{index}{base.suffix}")
        index += 1

    # Path.rename conserva íntegro el contenido y opera dentro del mismo directorio.
    sidecar.rename(target)
    return str(sidecar), str(target)
