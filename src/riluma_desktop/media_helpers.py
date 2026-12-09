#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Adaptadores de medios que necesita la interfaz de escritorio."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path
from threading import Event
from typing import Callable

from PIL import Image, ImageOps


class ImagePreparationCancelled(RuntimeError):
    """La preparación de una imagen se canceló antes de terminar."""


def prepare_image_clip(
    source: str | Path,
    work_dir: str | Path,
    *,
    ffmpeg: str,
    index: int,
    duration: float = 8.0,
    fps: int = 30,
    cancel_event: Event | None = None,
    on_log: Callable[[str], None] | None = None,
) -> Path:
    """Convierte una imagen en un clip MP4 temporal compatible con el motor actual.

    Se limita la imagen a 1920 px por lado para evitar intermedios enormes. El
    renderizador existente se ocupa después del encuadre y de la composición.
    """
    source_path = Path(source).expanduser().resolve(strict=True)
    work_path = Path(work_dir).expanduser().resolve(strict=False)
    work_path.mkdir(parents=True, exist_ok=True)
    frame_path = work_path / f"imagen_{index:04d}.png"
    output_path = work_path / f"imagen_{index:04d}.mp4"

    if cancel_event is not None and cancel_event.is_set():
        raise ImagePreparationCancelled("Preparación de imágenes cancelada.")

    with Image.open(source_path) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
        image.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
        if image.width < 2 or image.height < 2:
            raise ValueError(f"La imagen es demasiado pequeña para crear un clip: {source_path.name}")
        # FFmpeg/H.264 trabaja de forma más fiable con dimensiones pares.
        width = image.width - (image.width % 2)
        height = image.height - (image.height % 2)
        if (width, height) != image.size:
            image = image.crop((0, 0, width, height))
        image.save(frame_path, format="PNG", optimize=True)

    command = [
        str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-nostdin",
        "-loop", "1", "-framerate", str(int(fps)), "-i", str(frame_path),
        "-t", str(max(2.0, min(8.0, float(duration)))),
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-an", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage",
        "-pix_fmt", "yuv420p", "-r", str(int(fps)), "-movflags", "+faststart",
        str(output_path),
    ]
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    while process.poll() is None:
        if cancel_event is not None and cancel_event.is_set():
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
            raise ImagePreparationCancelled("Preparación de imágenes cancelada.")
        time.sleep(0.08)

    stderr = process.stderr.read() if process.stderr else ""
    if process.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError(
            f"No se pudo preparar la imagen {source_path.name}: {stderr.strip()[-1200:]}"
        )
    try:
        frame_path.unlink(missing_ok=True)
    except OSError:
        pass
    if on_log:
        on_log(f"Imagen preparada para el montaje: {source_path.name}")
    return output_path
