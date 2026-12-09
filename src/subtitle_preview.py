#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Renderizado de una muestra de subtítulos en un archivo multimedia."""
from pathlib import Path
import subprocess
import tempfile

from reel_constants import WIDTH, HEIGHT, FPS
from media_runtime import escape_filter_path, find_ffmpeg
from subtitle_rendering import create_ass_from_manual_lines
from render_helpers import _video_segment_filter


def render_subtitle_preview(output_path, source_video=None, style="Karaoke", font_scale=1.0,
                            position="Abajo", width=WIDTH, height=HEIGHT, fps=FPS,
                            framing="Rellenar y recortar", sample_text="ESTO CAMBIA TODO",
                            ffmpeg=None, timeout=40):
    """Renderiza un fotograma de muestra con el mismo generador ASS y filtro FFmpeg de la exportación.

    La imagen usa el perfil, el encuadre, la posición, el tamaño, los colores, el contorno,
    la sombra y los efectos de la exportación real. Si no hay video cargado, utiliza un
    fondo neutro; cuando hay video, muestra un fotograma de este detrás del subtítulo.
    """
    ffmpeg = ffmpeg or find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("No se encontró FFmpeg para renderizar la vista previa exacta de los subtítulos.")
    target = Path(output_path).expanduser().resolve(strict=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    width = max(2, int(width))
    height = max(2, int(height))
    fps = max(1, int(fps))
    source = Path(source_video).expanduser() if source_video else None
    if not source or not source.is_file():
        source = None

    with tempfile.TemporaryDirectory(prefix="riluma-subtitle-preview-") as temp_dir:
        ass_path = Path(temp_dir) / "sample.ass"
        create_ass_from_manual_lines(
            str(sample_text or "ESTO CAMBIA TODO"), duration=2.5, output=ass_path,
            width=width, height=height, font_scale=font_scale,
            position=position, style=style,
        )
        ass_filter_path = escape_filter_path(ass_path)
        subtitles_filter = f"subtitles=filename='{ass_filter_path}'"

        if source is not None:
            inputs = ["-i", str(source)]
        else:
            inputs = ["-f", "lavfi", "-i", f"color=c=0x273247:s={width}x{height}:r={fps}:d=2.5"]

        def render(select_first_frame=False):
            if source is not None:
                if framing == "Fondo desenfocado":
                    base_graph = _video_segment_filter(framing, width=width, height=height, fps=fps)
                    select_expr = "eq(n,0)" if select_first_frame else "gte(t,0.60)"
                    graph = base_graph + f";[vout]select='{select_expr}',{subtitles_filter}[subtitlepreview]"
                    local_filter_args = ["-filter_complex", graph, "-map", "[subtitlepreview]"]
                else:
                    base_filter = _video_segment_filter(framing, width=width, height=height, fps=fps)
                    select_expr = "eq(n,0)" if select_first_frame else "gte(t,0.60)"
                    local_filter_args = ["-vf", f"{base_filter},select='{select_expr}',{subtitles_filter}"]
            else:
                select_expr = "eq(n,0)" if select_first_frame else "gte(t,0.60)"
                local_filter_args = ["-vf", f"select='{select_expr}',{subtitles_filter}"]
            command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *inputs,
                       *local_filter_args, "-frames:v", "1", "-an", "-sn", "-dn", str(target)]
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            try:
                result = subprocess.run(
                    command, capture_output=True, text=True,
                    timeout=max(1, int(timeout)), check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RuntimeError(f"No se pudo renderizar la muestra de subtítulos: {exc}") from exc
            return result

        result = render(select_first_frame=False)
        if result.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
            # Un clip extremadamente corto puede no tener un fotograma a t>=0.60.
            result = render(select_first_frame=True)
        if result.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
            detail = (result.stderr or result.stdout or "FFmpeg no produjo la imagen de muestra.").strip()
            raise RuntimeError("No se pudo renderizar la vista previa de subtítulos: " + detail[-1200:])
    return str(target)
